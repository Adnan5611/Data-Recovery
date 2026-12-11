"""Deep scan: raw file carving over a device, partition or disk image.

The scanner reads the source strictly read-only, looks for known file
headers (magic bytes) and reassembles each file by parsing its own size
structure (RIFF box, MP4 boxes, ZIP central directory, ID3 tag, PDF/JPEG
footer...) or by taking a bounded chunk when the format stores no size.

Nothing is ever written to the source; recovered bytes are copied out only
when the user explicitly asks to recover.
"""
from __future__ import annotations

import bisect
import os
import struct
import time
from dataclasses import dataclass
from typing import Callable, Optional

from . import signatures as S
from .models import FoundItem, PHOTO, VIDEO, AUDIO, DOCUMENT, ARCHIVE

CHUNK = 16 * 1024 * 1024
EOCD = b"PK\x05\x06"          # zip end-of-central-directory
_MAX_WALK_BOXES = 200_000

# Top-level ISO-BMFF atoms we accept while walking an MP4/MOV/HEIC file.
_MP4_ATOMS = {
    b"ftyp", b"mdat", b"moov", b"free", b"skip", b"wide", b"pnot",
    b"moof", b"mfra", b"sidx", b"ssix", b"prft", b"meta", b"udta",
    b"uuid", b"jp2h", b"jp2c", b"jP  ", b"xml ", b"emsg", b"styp",
    b"tfra", b"mfhd", b"traf", b"mvex", b"iods", b"iloc", b"iinf",
    b"infe", b"iprp", b"ipco", b"hdlr", b"pitm",
}

_FTYP_VIDEO = {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"avc1", b"mp41",
               b"mp42", b"qt  ", b"M4V ", b"3gp4", b"3g2a", b"msnv", b"mmp4",
               b"dash", b"m4v "}
_FTYP_AUDIO = {b"M4A ", b"M4B "}
_FTYP_IMAGE = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm",
               b"hevs", b"mif1", b"msf1", b"heif", b"miaf", b"avif"}


class ScanError(Exception):
    """User-facing scan error (permissions, missing source, ...)."""


class RawReader:
    """Sequential/random read-only access to files and block devices."""

    def __init__(self, path: str):
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDONLY)
        except PermissionError as e:
            raise ScanError(
                f"Permission denied reading '{path}'. "
                "Run the application as administrator/root to scan devices."
            ) from e
        except OSError as e:
            raise ScanError(f"Cannot open '{path}': {e}") from e

    def seek(self, off: int) -> None:
        os.lseek(self.fd, off, os.SEEK_SET)

    def read(self, n: int) -> bytes:
        return os.read(self.fd, n)

    def size(self) -> Optional[int]:
        try:
            cur = os.lseek(self.fd, 0, os.SEEK_CUR)
            end = os.lseek(self.fd, 0, os.SEEK_END)
            os.lseek(self.fd, cur, os.SEEK_SET)
            return end
        except OSError:
            return None

    def close(self) -> None:
        try:
            os.close(self.fd)
        except OSError:
            pass

    def __enter__(self) -> "RawReader":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class Intervals:
    """Sorted, merged list of carved byte ranges."""

    def __init__(self) -> None:
        self.starts: list[int] = []
        self.ends: list[int] = []

    def covers(self, pos: int) -> bool:
        i = bisect.bisect_right(self.starts, pos) - 1
        return i >= 0 and pos < self.ends[i]

    def add(self, s: int, e: int) -> None:
        if e <= s:
            return
        i = bisect.bisect_right(self.starts, s) - 1
        if i >= 0 and self.ends[i] >= s:
            s = self.starts[i]
            e = max(e, self.ends[i])
            start_i = i
        else:
            start_i = i + 1
        k = start_i
        while k < len(self.starts) and self.starts[k] <= e:
            e = max(e, self.ends[k])
            k += 1
        self.starts[start_i:k] = [s]
        self.ends[start_i:k] = [e]


@dataclass
class CarveHit:
    offset: int
    size: int
    ext: str
    category: str
    status: str


# --------------------------------------------------------------------------- #
# classification helpers (dynamic families: mp4 / zip / ole)
# --------------------------------------------------------------------------- #

def _classify_ftyp(box: bytes) -> Optional[tuple[str, str]]:
    """box starts at the ftyp atom: [size][ftyp][major brand]..."""
    if len(box) < 16 or box[4:8] != b"ftyp":
        return None
    brand = box[8:12]
    if brand in _FTYP_IMAGE:
        return ("avif" if brand == b"avif" else "heic"), PHOTO
    if brand in _FTYP_AUDIO:
        return "m4a", AUDIO
    if brand.startswith(b"3gp") or brand.startswith(b"3g2"):
        return "3gp", VIDEO
    if brand == b"qt  ":
        return "mov", VIDEO
    if brand in _FTYP_VIDEO or all(32 <= b < 127 for b in brand):
        return "mp4", VIDEO
    return None


def _classify_zip(peek: bytes) -> tuple[str, str]:
    if b"word/" in peek or b"Word/" in peek:
        return "docx", DOCUMENT
    if b"xl/" in peek or b"Excel/" in peek:
        return "xlsx", DOCUMENT
    if b"ppt/" in peek or b"PowerPoint" in peek:
        return "pptx", DOCUMENT
    if b"application/epub+zip" in peek:
        return "epub", DOCUMENT
    return "zip", ARCHIVE


def _classify_ole(peek: bytes) -> tuple[str, str]:
    if b"Word.Document" in peek or b"WordDocument" in peek:
        return "doc", DOCUMENT
    if b"Workbook" in peek or b"Excel.Sheet" in peek:
        return "xls", DOCUMENT
    if b"PowerPoint" in peek:
        return "ppt", DOCUMENT
    return "ole", DOCUMENT


# --------------------------------------------------------------------------- #
# per-strategy carvers - each returns (end_offset, status) or None (reject)
# `limit` is the maximum allowed END offset (absolute), `total` the source size.
# --------------------------------------------------------------------------- #

def _carve_footer(reader: RawReader, start: int, sig: S.Signature,
                  limit: int) -> Optional[tuple[int, str]]:
    assert sig.footer is not None
    need = sig.footer
    pos = start + len(sig.header)
    carry = b""
    while pos < limit:
        reader.seek(pos)            # reader must match `pos` exactly
        chunk = reader.read(min(CHUNK, limit - pos))
        if not chunk:
            break
        buf = carry + chunk
        base = pos - len(carry)
        idx = buf.find(need)
        if idx >= 0:
            end = base + idx + len(need)
            if sig.min_size <= end - start <= limit - start:
                return end, "complete"
        carry = buf[-(len(need) - 1):] if len(need) > 1 else b""
        pos += len(chunk)
    return None  # footer missing -> reject (never swallow the rest of the disk)


def _carve_riff(reader: RawReader, start: int, sig: S.Signature,
                total: Optional[int], limit: int) -> Optional[tuple[int, str]]:
    reader.seek(start)
    head = reader.read(12)
    if len(head) < 12 or head[8:12] != sig.riff_brand:
        return None
    size = struct.unpack("<I", head[4:8])[0]
    if size < 4:
        return None
    end = start + 8 + size
    if end > limit or (total is not None and end > total):
        return None
    if end - start < sig.min_size:
        return None
    return end, "complete"


def _carve_mp4(reader: RawReader, start: int, total: Optional[int],
               limit: int) -> Optional[tuple[int, str]]:
    pos = start
    saw_media = False
    truncated = False
    boxes = 0
    while boxes < _MAX_WALK_BOXES:
        if total is not None and pos + 8 > total:
            break
        reader.seek(pos)
        hb = reader.read(8)
        if len(hb) < 8:
            break
        size = struct.unpack(">I", hb[:4])[0]
        typ = hb[4:8]
        if not all(32 <= b < 127 for b in typ) or typ not in _MP4_ATOMS:
            break                      # end of the media file (or junk after)
        hdr = 8
        if size == 1:
            lb = reader.read(8)
            if len(lb) < 8:
                break
            size = struct.unpack(">Q", lb)[0]
            hdr = 16
        elif size == 0:
            if total is None:
                break
            size = total - pos          # atom extends to EOF
        if size < hdr:
            break
        if pos + size > limit:
            # exceeds the carve budget: keep what we have only if the
            # file body (mdat/moov) was already seen
            if saw_media:
                truncated = True
            else:
                return None
            break
        if typ in (b"mdat", b"moov"):
            saw_media = True
        pos += size
        boxes += 1
        if total is not None and pos >= total:
            break
    if not saw_media or pos <= start or pos - start < 16:
        return None
    return pos, "size-limited" if truncated else "complete"


def _carve_zip(reader: RawReader, start: int, total: Optional[int],
               limit: int) -> Optional[tuple[int, str]]:
    # Scan forward for EOCD records; the *last* valid one within the
    # 64 KB comment window after the first hit is the real end.
    pos = start + 4
    scan_limit = min(limit, total) if total is not None else limit
    carry = b""
    first_off: Optional[int] = None
    best_end: Optional[int] = None
    while pos < scan_limit:
        if first_off is not None and pos > first_off + 22 + 65535:
            break
        reader.seek(pos)            # reader must match `pos` exactly
        chunk = reader.read(min(4 * 1024 * 1024, scan_limit - pos))
        if not chunk:
            break
        buf = carry + chunk
        base = pos - len(carry)
        idx = 0
        while True:
            i = buf.find(EOCD, idx)
            if i < 0:
                break
            idx = i + 1
            if i + 22 > len(buf):
                continue                # straddles read boundary -> next round
            abs_off = base + i
            entries = struct.unpack("<H", buf[i + 10:i + 12])[0]
            cd_size = struct.unpack("<I", buf[i + 12:i + 16])[0]
            comment_len = struct.unpack("<H", buf[i + 20:i + 22])[0]
            if entries == 0 or cd_size == 0:
                continue                # junk false positive
            end = abs_off + 22 + comment_len
            if end <= limit and (total is None or end <= total):
                if first_off is None:
                    first_off = abs_off
                best_end = end
        carry = buf[-22:]
        pos += len(chunk)
    if best_end is None or best_end - start < 64:
        return None
    return best_end, "complete"


def _carve_id3(reader: RawReader, start: int, sig: S.Signature,
               total: Optional[int], limit: int) -> Optional[tuple[int, str]]:
    reader.seek(start)
    head = reader.read(10)
    if len(head) < 10 or head[0:3] != b"ID3" or head[3] not in (2, 3, 4):
        return None
    flags = head[5]
    b6, b7, b8, b9 = head[6], head[7], head[8], head[9]
    if b6 & 0x80 or b7 & 0x80 or b8 & 0x80 or b9 & 0x80:
        return None                     # invalid syncsafe size
    size = (b6 << 21) | (b7 << 14) | (b8 << 7) | b9
    end = start + 10 + size + (10 if flags & 0x10 else 0)
    if end > limit or (total is not None and end > total):
        return None
    if end - start < sig.min_size:
        return None
    return end, "complete"


def _carve_bmp(reader: RawReader, start: int, sig: S.Signature,
               total: Optional[int], limit: int) -> Optional[tuple[int, str]]:
    reader.seek(start)
    head = reader.read(54)
    if len(head) < 54 or head[0:2] != b"BM":
        return None
    size = struct.unpack("<I", head[2:6])[0]
    dib = struct.unpack("<I", head[14:18])[0]
    if dib not in (12, 40, 52, 56, 64, 108, 124):
        return None                     # not a real BMP
    if size < 54 or start + size > limit:
        return None
    if total is not None and start + size > total:
        return None
    if size < sig.min_size:
        return None
    return start + size, "complete"


def _carve_7z(reader: RawReader, start: int, sig: S.Signature,
              total: Optional[int], limit: int) -> Optional[tuple[int, str]]:
    reader.seek(start)
    head = reader.read(32)
    if len(head) < 32 or head[:6] != b"7z\xbc\xaf\x27\x1c":
        return None
    next_off = struct.unpack("<Q", head[12:20])[0]
    next_size = struct.unpack("<Q", head[20:28])[0]
    if next_size == 0 or next_off == 0:
        return None
    end = 32 + next_off + next_size
    if end > limit or (total is not None and end > total):
        return None
    if end - start < sig.min_size:
        return None
    return end, "complete"


def _carve_cap(reader: RawReader, start: int, sig: S.Signature,
               total: Optional[int], limit: int) -> Optional[tuple[int, str]]:
    end = limit
    if total is not None:
        end = min(limit, total)
    if end - start < sig.min_size:
        return None
    status = "size-limited" if end >= limit else "complete"
    return end, status


# --------------------------------------------------------------------------- #
# dispatch
# --------------------------------------------------------------------------- #

def _carve(reader: RawReader, sig: S.Signature, abs_off: int,
           total: Optional[int], max_carve: int,
           categories: Optional[set[str]]) -> Optional[CarveHit]:
    limit = abs_off + min(sig.max_size, max_carve)   # absolute end budget
    ext, category = sig.ext, sig.category
    carve_start = abs_off          # real start (mp4 begins 4 bytes earlier)

    try:
        if sig.key == "mp4":
            if abs_off < 4:
                return None
            carve_start = abs_off - 4
            reader.seek(carve_start)
            box = reader.read(64)
            cls = _classify_ftyp(box)
            if cls is None:
                return None
            ext, category = cls
            if categories and category not in categories:
                return None
            res = _carve_mp4(reader, carve_start, total, limit)
        elif sig.key == "zip":
            reader.seek(abs_off)
            peek = reader.read(65536)
            ext, category = _classify_zip(peek)
            if categories and category not in categories:
                return None
            res = _carve_zip(reader, abs_off, total, limit)
        elif sig.key == "ole":
            reader.seek(abs_off)
            peek = reader.read(65536)
            ext, category = _classify_ole(peek)
            if categories and category not in categories:
                return None
            res = _carve_cap(reader, abs_off, sig, total, limit)
        else:
            if categories and category not in categories:
                return None
            if sig.strategy == S.S_FOOTER:
                reader.seek(abs_off)
                res = _carve_footer(reader, abs_off, sig, limit)
            elif sig.strategy == S.S_RIFF:
                reader.seek(abs_off)
                res = _carve_riff(reader, abs_off, sig, total, limit)
            elif sig.strategy == S.S_ZIP:
                reader.seek(abs_off)
                res = _carve_zip(reader, abs_off, total, limit)
            elif sig.strategy == S.S_ID3:
                reader.seek(abs_off)
                res = _carve_id3(reader, abs_off, sig, total, limit)
            elif sig.strategy == S.S_BMP:
                reader.seek(abs_off)
                res = _carve_bmp(reader, abs_off, sig, total, limit)
            elif sig.strategy == S.S_7Z:
                reader.seek(abs_off)
                res = _carve_7z(reader, abs_off, sig, total, limit)
            else:  # S.S_CAP
                reader.seek(abs_off)
                res = _carve_cap(reader, abs_off, sig, total, limit)
    except OSError:
        return None

    if res is None:
        return None
    end, status = res
    size = end - carve_start
    if size < sig.min_size:
        return None
    return CarveHit(offset=carve_start, size=size, ext=ext, category=category,
                    status=status)


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #

def deep_scan(
    source: str,
    *,
    categories: Optional[set[str]] = None,
    on_item: Optional[Callable[[FoundItem], None]] = None,
    on_progress: Optional[Callable[[Optional[int], Optional[int], str], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    max_files: int = 20000,
    max_carve_size: Optional[int] = None,
    chunk_size: int = CHUNK,
) -> list[FoundItem]:
    """Carve every recognisable file out of `source` (device or image file).

    Returns the list of FoundItems (also streamed through `on_item`).
    """
    if os.path.isdir(source):
        raise ScanError(
            "Deep scan needs a drive/partition or a disk image file, "
            "not a folder. Use Quick Scan for folders."
        )
    if not os.path.exists(source) and not _looks_like_device(source):
        raise ScanError(f"Source not found: {source}")

    items: list[FoundItem] = []
    iv = Intervals()
    t0 = time.time()
    max_carve = max_carve_size if max_carve_size else (8 * 1024 ** 3)
    sigs = [s for s in S.REGISTRY
            if categories is None or s.category is None or s.category in categories]

    with RawReader(source) as reader:
        total = reader.size()
        if on_progress:
            on_progress(0, total, f"Deep scanning {source} ...")

        base = 0
        buf = reader.read(chunk_size)
        if not buf:
            raise ScanError(f"Cannot read from {source} (empty or inaccessible).")
        keep = S.MAX_HEADER_LEN - 1

        while buf:
            if should_cancel and should_cancel():
                break
            for sig in sigs:
                if should_cancel and should_cancel():
                    break
                H = len(sig.header)
                start_at = 0
                while True:
                    i = buf.find(sig.header, start_at)
                    if i < 0:
                        break
                    start_at = i + 1
                    if i + H > len(buf):
                        break  # header straddles the chunk boundary -> next round
                    abs_off = base + i
                    if iv.covers(abs_off):
                        continue
                    hit = _carve(reader, sig, abs_off, total, max_carve,
                                 categories)
                    if hit is None:
                        continue
                    iv.add(hit.offset, hit.offset + hit.size)
                    seq = len(items) + 1
                    item = FoundItem(
                        name=f"recovered_{seq:06d}.{hit.ext}",
                        ext=hit.ext,
                        category=hit.category,
                        size=hit.size,
                        location=f"{source} @ 0x{hit.offset:X}",
                        source_kind="carved",
                        source_path=source,
                        offset=hit.offset,
                        status=hit.status,
                    )
                    items.append(item)
                    if on_item:
                        on_item(item)
                    if len(items) >= max_files:
                        break
                if len(items) >= max_files:
                    break
            if len(items) >= max_files:
                break

            if on_progress:
                on_progress(base + len(buf), total, "")
            nxt = reader.read(chunk_size)
            if not nxt:
                break
            new_base = base + len(buf) - keep
            buf = buf[-keep:] + nxt
            base = new_base

        elapsed = time.time() - t0
        if on_progress:
            on_progress(total, total,
                        f"Deep scan finished: {len(items)} file(s) in "
                        f"{elapsed:.1f}s")
    return items


def _looks_like_device(path: str) -> bool:
    if os.name == "posix":
        try:
            import stat as stat_mod
            return stat_mod.S_ISBLK(os.stat(path).st_mode)
        except OSError:
            return False
    return path.startswith("\\\\.\\")


def quick_preview_bytes(item: FoundItem,
                        max_bytes: int = 16 * 1024 * 1024) -> Optional[bytes]:
    """Read up to max_bytes of a found item for GUI preview."""
    try:
        if item.source_kind == "carved":
            with RawReader(item.source_path) as r:
                r.seek(item.offset)
                return r.read(min(item.size, max_bytes))
        if item.source_kind in ("file", "ios"):
            with open(item.source_path, "rb") as f:
                return f.read(max_bytes)
    except OSError:
        return None
    return None
