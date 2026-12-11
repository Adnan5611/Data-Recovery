"""Tests for quick scan, trash parsing, recovery copy-out and drive listing."""
from __future__ import annotations

import os
import struct
import tempfile
import unittest

from datarecovery.core import trash as trash_mod
from datarecovery.core.drives import list_partitions, is_device_path
from datarecovery.core.quickscan import quick_scan
from datarecovery.core.recovery import recover_items, sanitize_relative, unique_path
from datarecovery.core.carve import deep_scan


class TestQuickScan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_finds_files_and_categories(self):
        root = self.tmp.name
        for name in ("a.jpg", "b.mp3", "c.pdf", "d.xyz"):
            with open(os.path.join(root, name), "wb") as f:
                f.write(b"data")
        items = quick_scan(root)
        names = {i.name for i in items}
        self.assertEqual(names, {"a.jpg", "b.mp3", "c.pdf", "d.xyz"})
        cats = {i.name: i.category for i in items}
        self.assertEqual(cats["a.jpg"], "photo")
        self.assertEqual(cats["b.mp3"], "audio")
        self.assertEqual(cats["c.pdf"], "document")
        self.assertEqual(cats["d.xyz"], "other")

    def test_category_filter(self):
        root = self.tmp.name
        for name in ("a.jpg", "b.pdf"):
            with open(os.path.join(root, name), "wb") as f:
                f.write(b"data")
        items = quick_scan(root, categories={"photo"})
        self.assertEqual([i.name for i in items], ["a.jpg"])

    def test_skips_system_dirs(self):
        root = self.tmp.name
        os.makedirs(os.path.join(root, "Windows", "System32"))
        with open(os.path.join(root, "Windows", "System32", "kernel.dll"), "wb") as f:
            f.write(b"x")
        with open(os.path.join(root, "photo.jpg"), "wb") as f:
            f.write(b"x")
        items = quick_scan(root, skip_system=True)
        names = {i.name for i in items}
        self.assertIn("photo.jpg", names)
        self.assertNotIn("kernel.dll", names)

    def test_cancel(self):
        items = quick_scan(self.tmp.name, should_cancel=lambda: True)
        self.assertEqual(items, [])


class TestTrash(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_linux_trashinfo(self):
        # only meaningful on linux; parse function itself is platform free
        info = os.path.join(self.tmp.name, "old.txt.trashinfo")
        with open(info, "w") as f:
            f.write("[Trash Info]\nPath=/home/user/old.txt\n"
                    "DeletionDate=2026-01-15T10:30:00\n")
        original, deleted = trash_mod._parse_trashinfo(
            __import__("pathlib").Path(info))
        self.assertEqual(original, "/home/user/old.txt")
        self.assertIsNotNone(deleted)

    def test_parse_i_file(self):
        # Build a synthetic Windows $I file (version 2)
        original = "C:\\Users\\test\\photo.jpg"
        path_utf16 = original.encode("utf-16-le") + b"\x00\x00"
        payload = (struct.pack("<Q", 2) +          # version
                   struct.pack("<Q", 12345) +       # size
                   struct.pack("<Q", 133000000000000000) +  # FILETIME
                   struct.pack("<I", len(original)) +
                   path_utf16)
        i_path = __import__("pathlib").Path(self.tmp.name) / "$Ifotest"
        i_path.write_bytes(payload)
        parsed = trash_mod._parse_i_file(i_path)
        self.assertIsNotNone(parsed)
        original_out, size, deleted = parsed
        self.assertEqual(original_out, original)
        self.assertEqual(size, 12345)
        self.assertIsNotNone(deleted)

    @unittest.skipUnless(__import__("sys").platform.startswith("linux")
                         and os.path.expanduser("~").startswith("/home")
                         or __import__("sys").platform.startswith("linux"),
                         "linux trash layout")
    def test_scan_trash_runs(self):
        items = trash_mod.scan_trash()
        self.assertIsInstance(items, list)


class TestRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_sanitize_relative(self):
        self.assertEqual(sanitize_relative("/DCIM/100APPLE/IMG_1.JPG"),
                         "DCIM/100APPLE/IMG_1.JPG")
        self.assertEqual(sanitize_relative("../../etc/passwd"), "etc/passwd")
        self.assertEqual(sanitize_relative("a/b<c>d.txt"), "a/b_c_d.txt")

    def test_unique_path(self):
        p = os.path.join(self.tmp.name, "f.txt")
        open(p, "w").close()
        p2 = unique_path(p)
        self.assertNotEqual(p, p2)
        self.assertTrue(p2.endswith("(2).txt") or "(2)" in p2)

    def test_recover_carved_item(self):
        from datarecovery.core.models import FoundItem, KIND_CARVED
        jpeg = (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" +
                b"payload" * 20 + b"\xff\xd9")
        src = os.path.join(self.tmp.name, "img.bin")
        with open(src, "wb") as f:
            f.write(b"Q" * 64 + jpeg)
        item = FoundItem(name="photo.jpg", ext="jpg", category="photo",
                         size=len(jpeg), location="img.bin @ 0x40",
                         source_kind=KIND_CARVED, source_path=src, offset=64)
        out = os.path.join(self.tmp.name, "out")
        res = recover_items([item], out)
        self.assertEqual(res.ok, 1)
        self.assertEqual(res.failed, 0)
        dest = os.path.join(out, "photo.jpg")
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), jpeg)

    def test_recover_regular_file(self):
        from datarecovery.core.models import FoundItem, KIND_FILE
        src = os.path.join(self.tmp.name, "doc.pdf")
        with open(src, "wb") as f:
            f.write(b"%PDF-1.4 test %%EOF")
        item = FoundItem(name="doc.pdf", ext="pdf", category="document",
                         size=20, location=self.tmp.name,
                         source_kind=KIND_FILE, source_path=src)
        out = os.path.join(self.tmp.name, "out2")
        res = recover_items([item], out)
        self.assertEqual(res.ok, 1)
        self.assertTrue(os.path.exists(os.path.join(out, "doc.pdf")))

    def test_roundtrip_carve_recover(self):
        from datarecovery.core.models import KIND_CARVED
        jpeg = (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" +
                b"unique123" * 30 + b"\xff\xd9")
        src = os.path.join(self.tmp.name, "disk.img")
        with open(src, "wb") as f:
            f.write(b"\x00" * 100 + jpeg + b"\x00" * 50)
        items = deep_scan(src, categories={"photo"})
        self.assertEqual(len(items), 1)
        out = os.path.join(self.tmp.name, "out3")
        res = recover_items(items, out)
        self.assertEqual(res.ok, 1)
        with open(os.path.join(out, items[0].name), "rb") as f:
            self.assertEqual(f.read(), jpeg)


class TestDrives(unittest.TestCase):
    def test_list_partitions(self):
        parts = list_partitions()
        self.assertIsInstance(parts, list)
        self.assertGreaterEqual(len(parts), 1)

    def test_is_device_path(self):
        self.assertFalse(is_device_path("/tmp/definitely-not-a-device"))
        self.assertFalse(is_device_path("C:\\Users\\x\\file.txt"))


if __name__ == "__main__":
    unittest.main()
