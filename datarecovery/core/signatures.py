"""File type signatures (magic bytes) used by the deep scan / file carver.

Registry order matters: container formats (MP4, ZIP, OLE, RIFF...) come first
so that their carved byte ranges are registered before signatures that may
appear *inside* them (e.g. a JPEG thumbnail embedded in an MP4).
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import PHOTO, VIDEO, AUDIO, DOCUMENT, ARCHIVE

# Carve strategies
S_FOOTER = "footer"   # header ... search for footer bytes
S_RIFF = "riff"       # RIFF-style: size field at offset 4 + brand check
S_MP4 = "mp4"         # ISO-BMFF box walking
S_ZIP = "zip"         # search for end-of-central-directory record
S_7Z = "7z"           # exact size from 7z start header
S_ID3 = "id3"         # exact size from ID3v2 syncsafe size field
S_BMP = "bmp"         # exact size from BMP file-size field + DIB check
S_CAP = "cap"         # take a bounded chunk (size unknown by format)


@dataclass(frozen=True)
class Signature:
    key: str
    label: str
    header: bytes
    category: str | None      # None => classified while carving (zip/mp4/ole)
    strategy: str = S_CAP
    ext: str = ""
    footer: bytes | None = None
    riff_brand: bytes | None = None
    min_size: int = 32
    max_size: int = 64 * 1024 * 1024   # per-type carve cap


_GB = 1024 ** 3
_MB = 1024 ** 2

# Ordered: containers first, then distinctive formats, finally short/ambiguous
# headers (BMP "BM", TIFF...) that benefit from being carved last.
REGISTRY: tuple[Signature, ...] = (
    Signature("mp4", "MP4 / MOV / HEIC / M4A", b"ftyp", None, S_MP4,
              min_size=16, max_size=8 * _GB),
    Signature("zip", "ZIP / DOCX / XLSX / PPTX / EPUB", b"PK\x03\x04", None,
              S_ZIP, min_size=64, max_size=4 * _GB),
    Signature("ole", "Legacy Office (DOC / XLS / PPT)", b"\xd0\xcf\x11\xe1\xa1\xb1\x1a\xe1",
              None, S_CAP, min_size=512, max_size=512 * _MB),
    Signature("avi", "AVI video", b"RIFF", VIDEO, S_RIFF, ext="avi",
              riff_brand=b"AVI ", min_size=64, max_size=8 * _GB),
    Signature("wav", "WAV audio", b"RIFF", AUDIO, S_RIFF, ext="wav",
              riff_brand=b"WAVE", min_size=64, max_size=4 * _GB),
    Signature("webp", "WebP image", b"RIFF", PHOTO, S_RIFF, ext="webp",
              riff_brand=b"WEBP", min_size=64, max_size=100 * _MB),
    Signature("pdf", "PDF document", b"%PDF-", DOCUMENT, S_FOOTER, ext="pdf",
              footer=b"%%EOF", min_size=16, max_size=500 * _MB),
    Signature("7z", "7-Zip archive", b"7z\xbc\xaf\x27\x1c", ARCHIVE, S_7Z,
              ext="7z", min_size=64, max_size=4 * _GB),
    Signature("rar", "RAR archive", b"Rar!\x1a\x07", ARCHIVE, S_CAP,
              ext="rar", min_size=64, max_size=2 * _GB),
    Signature("gzip", "GZIP archive", b"\x1f\x8b\x08", ARCHIVE,
              S_CAP, ext="gz", min_size=64, max_size=512 * _MB),
    Signature("mkv", "MKV / WebM video", b"\x1aE\xdf\xa3", VIDEO, S_CAP,
              ext="mkv", min_size=128, max_size=8 * _GB),
    Signature("ogg", "OGG audio", b"OggS", AUDIO, S_CAP, ext="ogg",
              min_size=64, max_size=512 * _MB),
    Signature("flac", "FLAC audio", b"fLaC", AUDIO, S_CAP, ext="flac",
              min_size=64, max_size=2 * _GB),
    Signature("mp3", "MP3 audio", b"ID3", AUDIO, S_ID3, ext="mp3",
              min_size=64, max_size=512 * _MB),
    Signature("jpeg", "JPEG image", b"\xff\xd8\xff", PHOTO, S_FOOTER, ext="jpg",
              footer=b"\xff\xd9", min_size=64, max_size=100 * _MB),
    Signature("png", "PNG image", b"\x89PNG\r\n\x1a\n", PHOTO, S_FOOTER,
              ext="png", footer=b"IEND\xaeB`\x82", min_size=64, max_size=100 * _MB),
    Signature("gif", "GIF image", b"GIF8", PHOTO, S_FOOTER, ext="gif",
              footer=b";", min_size=16, max_size=50 * _MB),
    Signature("bmp", "BMP image", b"BM", PHOTO, S_BMP, ext="bmp",
              min_size=64, max_size=100 * _MB),
    Signature("tiff_le", "TIFF image (little endian)", b"II*\x00", PHOTO,
              S_CAP, ext="tif", min_size=128, max_size=500 * _MB),
    Signature("tiff_be", "TIFF image (big endian)", b"MM\x00*", PHOTO,
              S_CAP, ext="tif", min_size=128, max_size=500 * _MB),
    Signature("rtf", "RTF document", b"{\\rtf", DOCUMENT, S_CAP, ext="rtf",
              min_size=32, max_size=50 * _MB),
)

# Max header length, used as read-overlap while scanning chunk boundaries.
MAX_HEADER_LEN = max(len(s.header) for s in REGISTRY)
