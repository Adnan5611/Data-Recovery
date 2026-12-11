"""iPhone / iPad recovery via iTunes / Finder backups.

Apple's sandbox blocks raw disk access from a non-jailbroken device, so the
practical recovery path is the backup that iTunes (Windows) or Finder
(macOS) already made. A modern backup stores every file under its SHA-1
fileID with the mapping in Manifest.db.
"""
from __future__ import annotations

import os
import plistlib
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .models import FoundItem, category_for_ext, KIND_IOS
from .recovery import sanitize_relative


@dataclass
class BackupInfo:
    path: str
    name: str
    device: str = ""
    product: str = ""
    ios_version: str = ""
    last_backup: Optional[str] = None
    encrypted: bool = False
    file_count: int = 0
    has_manifest_db: bool = False


def default_backup_roots() -> list[Path]:
    roots: list[Path] = []
    home = Path.home()
    if sys.platform == "darwin":
        roots.append(home / "Library" / "Application Support" / "MobileSync" / "Backup")
    elif os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        userprofile = os.environ.get("USERPROFILE", str(home))
        if appdata:
            roots.append(Path(appdata) / "Apple Computer" / "MobileSync" / "Backup")
        roots.append(Path(userprofile) / "Apple" / "MobileSync" / "Backup")
        localappdata = os.environ.get("LOCALAPPDATA", "")
        if localappdata:
            roots.append(Path(localappdata) / "Apple Computer" / "MobileSync" / "Backup")
    else:
        # iTunes for Linux is rare, but users may copy backups over.
        roots.append(home / "MobileSync" / "Backup")
    return roots


def find_backups(extra_roots: Optional[list[str]] = None) -> list[BackupInfo]:
    backups: list[BackupInfo] = []
    roots = default_backup_roots()
    if extra_roots:
        roots += [Path(p) for p in extra_roots]
    for root in roots:
        if not root.is_dir():
            continue
        try:
            children = sorted(root.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_dir() and (child / "Info.plist").exists() or (
                    child.is_dir() and (child / "Manifest.db").exists()):
                try:
                    backups.append(load_backup(str(child)))
                except Exception:
                    backups.append(BackupInfo(path=str(child), name=child.name))
    return backups


def load_backup(path: str) -> BackupInfo:
    bdir = Path(path)
    info = BackupInfo(path=str(bdir), name=bdir.name)

    info_plist = bdir / "Info.plist"
    if info_plist.is_file():
        try:
            with open(info_plist, "rb") as f:
                plist = plistlib.load(f)
            info.device = str(plist.get("Device Name") or plist.get("Display Name") or "")
            info.product = str(plist.get("Product Type") or "")
            info.ios_version = str(plist.get("Product Version") or "")
            lb = plist.get("Last Backup Date")
            if isinstance(lb, time.struct_time):
                info.last_backup = time.strftime("%Y-%m-%d %H:%M:%S", lb)
            elif hasattr(lb, "strftime"):
                info.last_backup = lb.strftime("%Y-%m-%d %H:%M:%S")
            elif lb:
                info.last_backup = str(lb)
        except Exception:
            pass

    manifest_plist = bdir / "Manifest.plist"
    if manifest_plist.is_file():
        try:
            with open(manifest_plist, "rb") as f:
                mp = plistlib.load(f)
            info.encrypted = bool(mp.get("IsEncrypted"))
        except Exception:
            pass

    db = bdir / "Manifest.db"
    if db.is_file():
        info.has_manifest_db = True
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                cur = con.execute("SELECT COUNT(*) FROM File")
                info.file_count = int(cur.fetchone()[0])
            finally:
                con.close()
        except sqlite3.Error:
            info.file_count = 0
    return info


def _open_manifest(bdir: Path) -> sqlite3.Connection:
    db = bdir / "Manifest.db"
    if not db.is_file():
        raise ValueError("This backup has no Manifest.db (too old or incomplete).")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    # sanity check: encrypted backups may not open cleanly
    con.execute("SELECT COUNT(*) FROM File").fetchone()
    return con


def list_backup_files(
    backup: BackupInfo | str,
    *,
    categories: Optional[set[str]] = None,
    domains: Optional[set[str]] = None,
    search: Optional[str] = None,
    on_item: Optional[Callable[[FoundItem], None]] = None,
    on_progress: Optional[Callable[[Optional[int], Optional[int], str], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    max_files: int = 200_000,
) -> list[FoundItem]:
    bdir = Path(backup.path if isinstance(backup, BackupInfo) else backup)
    if on_progress:
        on_progress(None, None, f"Reading {bdir / 'Manifest.db'} ...")
    con = _open_manifest(bdir)
    try:
        rows = con.execute(
            "SELECT fileID, domain, relativePath, flags FROM File "
            "WHERE relativePath IS NOT NULL AND relativePath != ''"
        )
        items: list[FoundItem] = []
        search_cf = search.casefold() if search else None
        total_hint = None
        for row in rows:
            if should_cancel and should_cancel():
                break
            rel = row["relativePath"] or ""
            domain = row["domain"] or ""
            file_id = row["fileID"] or ""
            if domains and domain not in domains:
                continue
            if search_cf and search_cf not in rel.casefold():
                continue
            name = rel.rstrip("/").split("/")[-1]
            if not name or name.startswith("."):
                continue
            ext = os.path.splitext(name)[1]
            cat = category_for_ext(ext)
            if categories and cat not in categories:
                continue
            src = bdir / file_id
            try:
                st = src.stat()
            except OSError:
                continue  # directory entries / missing blobs
            item = FoundItem(
                name=name,
                ext=ext.lstrip(".").lower(),
                category=cat,
                size=st.st_size,
                location=f"{domain}/{rel}",
                source_kind=KIND_IOS,
                source_path=str(src),
                modified=st.st_mtime,
                status="complete",
            )
            items.append(item)
            if on_item:
                on_item(item)
            if len(items) >= max_files:
                break
            if on_progress and len(items) % 500 == 0:
                on_progress(len(items), total_hint,
                            f"{len(items)} file(s) listed ...")
        if on_progress:
            on_progress(len(items), len(items),
                        f"{len(items)} file(s) in backup")
        return items
    finally:
        con.close()


# Domains most relevant for data recovery.
PHOTO_DOMAINS = {"CameraRollDomain", "MediaDomain"}
DOCUMENT_DOMAINS = {"HomeDomain", "DatabaseDomain", "TonesDomain",
                    "WirelessDomain", "SystemPreferencesDomain"}
