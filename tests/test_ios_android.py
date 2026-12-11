"""Tests for iOS backup parsing and Android helpers."""
from __future__ import annotations

import datetime
import os
import plistlib
import sqlite3
import tempfile
import unittest

from datarecovery.core import iosbackup
from datarecovery.core import android


def _sha(n: int) -> str:
    return f"{n:040x}"


def make_backup(root: str, encrypted: bool = False) -> str:
    bdir = os.path.join(root, "00008030-001A2B3C4D5E6F70")
    os.makedirs(bdir, exist_ok=True)

    info = {
        "Device Name": "Test iPhone",
        "Product Type": "iPhone14,2",
        "Product Version": "17.5",
        "Last Backup Date": datetime.datetime(2026, 5, 1, 12, 0, 0),
    }
    with open(os.path.join(bdir, "Info.plist"), "wb") as f:
        plistlib.dump(info, f)

    with open(os.path.join(bdir, "Manifest.plist"), "wb") as f:
        plistlib.dump({"IsEncrypted": encrypted}, f)

    con = sqlite3.connect(os.path.join(bdir, "Manifest.db"))
    con.execute("CREATE TABLE File (fileID TEXT, domain TEXT, "
                "relativePath TEXT, flags INTEGER)")
    rows = [
        (_sha(1), "CameraRollDomain", "DCIM/100APPLE/IMG_0001.JPG", 2),
        (_sha(2), "CameraRollDomain", "DCIM/100APPLE/IMG_0002.MP4", 2),
        (_sha(3), "HomeDomain", "Library/Notes/notes.txt", 2),
        (_sha(4), "MediaDomain", "Recordings/voice.m4a", 2),
        (_sha(5), "HomeDomain", "Library/Notes", 4),  # directory, no blob
    ]
    con.executemany("INSERT INTO File VALUES (?,?,?,?)", rows)
    con.commit()
    con.close()

    blobs = {
        _sha(1): b"\xff\xd8\xff\xe0JFIF-fake-jpeg-bytes\xff\xd9",
        _sha(2): b"\x00\x00\x00\x18ftypisom-fake-mp4-bytes",
        _sha(3): b"hello from notes",
        _sha(4): b"\x00\x00\x00\x1ftypM4A fake-audio",
    }
    for fid, data in blobs.items():
        with open(os.path.join(bdir, fid), "wb") as f:
            f.write(data)
    return bdir


class TestIOSBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bdir = make_backup(self.tmp.name)

    def test_load_backup(self):
        info = iosbackup.load_backup(self.bdir)
        self.assertEqual(info.device, "Test iPhone")
        self.assertEqual(info.product, "iPhone14,2")
        self.assertEqual(info.ios_version, "17.5")
        self.assertFalse(info.encrypted)
        self.assertTrue(info.has_manifest_db)
        self.assertEqual(info.file_count, 5)
        self.assertIsNotNone(info.last_backup)

    def test_find_backups(self):
        # point a fake root at our temp dir
        backups = iosbackup.find_backups(extra_roots=[self.tmp.name])
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].device, "Test iPhone")

    def test_list_files(self):
        items = iosbackup.list_backup_files(self.bdir)
        self.assertEqual(len(items), 4)  # directory row skipped
        names = {i.name for i in items}
        self.assertIn("IMG_0001.JPG", names)
        self.assertIn("notes.txt", names)
        cats = {i.name: i.category for i in items}
        self.assertEqual(cats["IMG_0001.JPG"], "photo")
        self.assertEqual(cats["IMG_0002.MP4"], "video")
        self.assertEqual(cats["voice.m4a"], "audio")
        self.assertEqual(cats["notes.txt"], "document")

    def test_list_files_category_filter(self):
        items = iosbackup.list_backup_files(self.bdir, categories={"photo"})
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].name, "IMG_0001.JPG")

    def test_list_files_search(self):
        items = iosbackup.list_backup_files(self.bdir, search="IMG_000")
        self.assertEqual(len(items), 2)

    def test_domain_filter(self):
        items = iosbackup.list_backup_files(
            self.bdir, domains={"CameraRollDomain"})
        self.assertEqual(len(items), 2)

    def test_extract(self):
        from datarecovery.core.recovery import recover_items
        items = iosbackup.list_backup_files(self.bdir)
        out = os.path.join(self.tmp.name, "restored")
        res = recover_items(items, out)
        self.assertEqual(res.ok, 4)
        expected = os.path.join(out, "CameraRollDomain", "DCIM",
                                "100APPLE", "IMG_0001.JPG")
        self.assertTrue(os.path.exists(expected), expected)
        with open(expected, "rb") as f:
            self.assertTrue(f.read().startswith(b"\xff\xd8"))

    def test_encrypted_flag(self):
        bdir2 = make_backup(os.path.join(self.tmp.name, "enc"), encrypted=True)
        info = iosbackup.load_backup(bdir2)
        self.assertTrue(info.encrypted)


class TestAndroid(unittest.TestCase):
    def test_adb_path_no_crash(self):
        p = android.adb_path()
        self.assertTrue(p is None or isinstance(p, str))

    def test_adb_devices_without_adb(self):
        if android.adb_path():
            self.skipTest("adb present in this environment")
        self.assertEqual(android.adb_devices(), [])

    def test_find_android_storage_runs(self):
        result = android.find_android_storage()
        self.assertIsInstance(result, list)

    def test_marker_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "DCIM"))
            os.makedirs(os.path.join(tmp, "Pictures"))
            self.assertTrue(android._has_markers(tmp, need=2))
            os.makedirs(os.path.join(tmp, "empty"))
            self.assertFalse(android._has_markers(
                os.path.join(tmp, "empty"), need=2))


if __name__ == "__main__":
    unittest.main()
