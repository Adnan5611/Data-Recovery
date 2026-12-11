"""Unit tests for the file carving (deep scan) engine."""
from __future__ import annotations

import base64
import os
import struct
import tempfile
import unittest

from datarecovery.core.carve import Intervals, deep_scan, ScanError

# 1x1 red pixel PNG
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQG"
    "AhKmMIQAAAABJRU5ErkJggg=="
)


def make_jpeg(payload: bytes = b"JPEGDATA" * 20) -> bytes:
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" + payload + b"\xff\xd9"


def make_pdf(payload: bytes = b"some pdf body") -> bytes:
    return b"%PDF-1.4\n1 0 obj\n" + payload + b"\nendobj\n%%EOF"


def make_wav(payload: bytes = b"fmt data" + b"\x00" * 500) -> bytes:
    body = b"WAVE" + payload
    return b"RIFF" + struct.pack("<I", len(body)) + body


def make_mp3(tag_size: int = 700) -> bytes:
    # ID3v2.3 header with syncsafe size
    ss = bytes([(tag_size >> 21) & 0x7F, (tag_size >> 14) & 0x7F,
                (tag_size >> 7) & 0x7F, tag_size & 0x7F])
    return b"ID3\x03\x00\x00" + ss + b"\x00" * tag_size


def make_mp4(ftyp_brand: bytes = b"isom", mdat_size: int = 4000) -> bytes:
    # ftyp box: size(4) + 'ftyp'(4) + major(4) + minor(4) + compat(4) + compat(4) = 24
    ftyp = (struct.pack(">I", 24) + b"ftyp" + ftyp_brand +
            b"\x00\x00\x02\x00" + ftyp_brand + ftyp_brand)
    mdat = struct.pack(">I", 8 + mdat_size) + b"mdat" + b"A" * mdat_size
    return ftyp + mdat


def make_zip(payload: bytes = b"zipped-content" * 100) -> bytes:
    local = b"PK\x03\x04" + b"\x14\x00\x00\x00\x00\x00" + b"\x00" * 20 + payload
    eocd = b"PK\x05\x06" + b"\x00\x00" + b"\x00\x00" + b"\x01\x00" + b"\x01\x00"
    cd_size = struct.pack("<I", 46)
    cd_off = struct.pack("<I", len(local))
    eocd += cd_size + cd_off + b"\x00\x00"
    return local + eocd


def make_png_footer_ok() -> bytes:
    return PNG_1PX


class TestIntervals(unittest.TestCase):
    def test_add_and_cover(self):
        iv = Intervals()
        iv.add(100, 200)
        self.assertTrue(iv.covers(150))
        self.assertFalse(iv.covers(99))
        self.assertFalse(iv.covers(200))
        iv.add(200, 300)          # adjacent merges
        self.assertTrue(iv.covers(200))
        self.assertTrue(iv.covers(299))
        iv.add(50, 120)           # overlaps left
        self.assertTrue(iv.covers(60))
        self.assertTrue(iv.covers(150))
        self.assertEqual(len(iv.starts), 1)

    def test_disjoint(self):
        iv = Intervals()
        iv.add(0, 10)
        iv.add(20, 30)
        self.assertFalse(iv.covers(15))
        self.assertTrue(iv.covers(25))
        iv.add(8, 22)             # bridges both
        self.assertTrue(iv.covers(15))
        self.assertEqual(len(iv.starts), 1)


class TestDeepScan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _write(self, data: bytes) -> str:
        path = os.path.join(self.tmp.name, "disk.img")
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_recovers_jpeg_png_pdf(self):
        junk = b"\x00" * 1000
        jpeg = make_jpeg()
        png = make_png_footer_ok()
        pdf = make_pdf()
        blob = junk + jpeg + junk + png + junk + pdf + junk
        path = self._write(blob)
        items = deep_scan(path)
        exts = sorted(i.ext for i in items)
        self.assertIn("jpg", exts)
        self.assertIn("png", exts)
        self.assertIn("pdf", exts)
        jpg_item = next(i for i in items if i.ext == "jpg")
        self.assertEqual(jpg_item.size, len(jpeg))
        self.assertEqual(jpg_item.offset, len(junk))
        self.assertEqual(jpg_item.status, "complete")

    def test_recovers_wav_mp3_zip(self):
        wav = make_wav()
        mp3 = make_mp3()
        zipf = make_zip()
        blob = b"\x11" * 500 + wav + b"\x22" * 500 + mp3 + b"\x33" * 500 + zipf
        path = self._write(blob)
        items = deep_scan(path)
        exts = {i.ext for i in items}
        self.assertIn("wav", exts)
        self.assertIn("mp3", exts)
        self.assertIn("zip", exts)
        wav_item = next(i for i in items if i.ext == "wav")
        self.assertEqual(wav_item.size, len(wav))

    def test_mp4_carve_and_hides_embedded_jpeg(self):
        embedded = make_jpeg(b"thumb" * 10)
        mp4 = make_mp4(mdat_size=4000)
        # embed the jpeg inside the mdat payload
        mdat_payload_off = 32  # 24 (ftyp) + 8 (mdat header)
        mp4 = mp4[:mdat_payload_off] + embedded + mp4[mdat_payload_off + len(embedded):]
        blob = b"\x00" * 300 + mp4 + b"\x00" * 300
        path = self._write(blob)
        items = deep_scan(path)
        mp4_items = [i for i in items if i.ext == "mp4"]
        self.assertEqual(len(mp4_items), 1)
        self.assertEqual(mp4_items[0].size, len(mp4))
        # embedded jpeg must NOT be listed separately (inside mp4 range)
        self.assertEqual([i for i in items if i.ext == "jpg"], [])

    def test_category_filter(self):
        blob = make_jpeg() + b"\x00" * 200 + make_pdf() + b"\x00" * 200
        path = self._write(blob)
        items = deep_scan(path, categories={"photo"})
        self.assertTrue(all(i.category == "photo" for i in items))
        self.assertTrue(any(i.ext == "jpg" for i in items))
        self.assertFalse(any(i.ext == "pdf" for i in items))

    def test_offset_and_recovery_bytes(self):
        prefix = b"Z" * 1234
        jpeg = make_jpeg(b"unique-payload-42" * 5)
        path = self._write(prefix + jpeg)
        items = deep_scan(path)
        jpg = next(i for i in items if i.ext == "jpg")
        with open(path, "rb") as f:
            f.seek(jpg.offset)
            data = f.read(jpg.size)
        self.assertEqual(data, jpeg)

    def test_dir_rejected(self):
        with self.assertRaises(ScanError):
            deep_scan(self.tmp.name)

    def test_missing_source_rejected(self):
        with self.assertRaises(ScanError):
            deep_scan(os.path.join(self.tmp.name, "nope.img"))

    def test_progress_and_cancel(self):
        blob = b"\x00" * (4 * 1024 * 1024) + make_jpeg() + b"\x00" * 100
        path = self._write(blob)
        calls = []
        items = deep_scan(path, on_progress=lambda a, b, m: calls.append((a, b)),
                          should_cancel=lambda: False, chunk_size=1024 * 1024)
        self.assertTrue(calls)
        self.assertTrue(any(i.ext == "jpg" for i in items))
        # immediate cancel -> no items
        items2 = deep_scan(path, should_cancel=lambda: True)
        self.assertEqual(items2, [])

    def test_max_files(self):
        blob = b"".join(make_jpeg(b"x" * 50) + b"\x00" * 100 for _ in range(10))
        path = self._write(blob)
        items = deep_scan(path, max_files=3)
        self.assertEqual(len(items), 3)


if __name__ == "__main__":
    unittest.main()
