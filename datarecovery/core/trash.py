"""Recycle Bin / Trash scanners.

Windows : C:\\$Recycle.Bin\\<SID>\\$I* (metadata) + $R* (data)
Linux   : ~/.local/share/Trash/files + .trashinfo metadata
macOS   : ~/.Trash
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Optional

from .models import FoundItem, category_for_ext, KIND_FILE

_EPOCH_1601 = 116_444_736_000_000_000  # FILETIME epochs -> unix seconds


def _filetime_to_unix(ft: int) -> Optional[float]:
    if ft <= 0 or ft > 2_650_467_744_000_000_000:
        return None
    return (ft - _EPOCH_1601) / 10_000_000.0


def _item(path: str, name: str, size: int, modified: Optional[float],
          original: str) -> FoundItem:
    ext = os.path.splitext(name)[1]
    return FoundItem(
        name=name,
        ext=ext.lstrip(".").lower(),
        category=category_for_ext(ext),
        size=size,
        location=os.path.dirname(path),
        source_kind=KIND_FILE,
        source_path=path,
        modified=modified,
        status="complete",
        original_path=original,
    )


# --------------------------------------------------------------------------- #
# Windows
# --------------------------------------------------------------------------- #

def _parse_i_file(i_path: Path) -> Optional[tuple[str, int, Optional[float]]]:
    """Parse a $I file -> (original path, size, deletion time)."""
    try:
        data = i_path.read_bytes()
    except OSError:
        return None
    if len(data) < 28:
        return None
    version = int.from_bytes(data[0:8], "little")
    if version not in (1, 2):
        return None
    size = int.from_bytes(data[8:16], "little")
    deleted = _filetime_to_unix(int.from_bytes(data[16:24], "little"))
    path_len = int.from_bytes(data[24:28], "little")
    if path_len <= 0 or path_len > 32_000:
        return None
    raw = data[28:28 + path_len * 2]
    try:
        original = raw.decode("utf-16-le", errors="replace").rstrip("\x00")
    except Exception:
        return None
    return original, size, deleted


def scan_windows_recycle_bin() -> list[FoundItem]:
    items: list[FoundItem] = []
    roots: list[Path] = []
    drive = os.environ.get("SystemDrive", "C:") or "C:"
    roots.append(Path(f"{drive}/$Recycle.Bin"))
    for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
        roots.append(Path(f"{letter}:/$Recycle.Bin"))
    seen_dirs: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        try:
            sid_dirs = [p for p in root.iterdir() if p.is_dir()]
        except OSError:
            continue
        for sid_dir in sid_dirs:
            if str(sid_dir).lower() in seen_dirs:
                continue
            seen_dirs.add(str(sid_dir).lower())
            try:
                entries = list(sid_dir.iterdir())
            except OSError:
                continue
            for i_file in entries:
                if not i_file.name.startswith("$I"):
                    continue
                parsed = _parse_i_file(i_file)
                if parsed is None:
                    continue
                original, size, deleted = parsed
                r_file = sid_dir / ("$R" + i_file.name[2:])
                if not r_file.is_file():
                    continue
                if size <= 0:
                    try:
                        size = r_file.stat().st_size
                    except OSError:
                        continue
                items.append(_item(str(r_file), r_file.name, size,
                                   deleted, original))
    return items


# --------------------------------------------------------------------------- #
# Linux (freedesktop trash)
# --------------------------------------------------------------------------- #

def _parse_trashinfo(info_path: Path) -> tuple[Optional[str], Optional[float]]:
    original: Optional[str] = None
    deleted: Optional[float] = None
    try:
        text = info_path.read_text(errors="replace")
    except OSError:
        return None, None
    for line in text.splitlines():
        if line.startswith("Path="):
            original = line[5:].strip() or None
        elif line.startswith("DeletionDate="):
            stamp = line[13:].strip()
            try:
                deleted = time.mktime(
                    time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))
            except ValueError:
                pass
    return original, deleted


def scan_linux_trash() -> list[FoundItem]:
    home = Path.home()
    trash = home / ".local" / "share" / "Trash"
    files_dir = trash / "files"
    info_dir = trash / "info"
    items: list[FoundItem] = []
    if not files_dir.is_dir():
        return items
    try:
        entries = list(files_dir.iterdir())
    except OSError:
        return items
    for entry in entries:
        if entry.name == ".DS_Store":
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        if not entry.is_file():
            continue
        original, deleted = None, None
        info = info_dir / (entry.name + ".trashinfo")
        if info.is_file():
            original, deleted = _parse_trashinfo(info)
        items.append(_item(str(entry), entry.name, st.st_size,
                           deleted or st.st_mtime, original or ""))
    return items


# --------------------------------------------------------------------------- #
# macOS
# --------------------------------------------------------------------------- #

def scan_mac_trash() -> list[FoundItem]:
    trash = Path.home() / ".Trash"
    items: list[FoundItem] = []
    if not trash.is_dir():
        return items
    try:
        entries = list(trash.iterdir())
    except OSError:
        return items
    for entry in entries:
        if entry.name == ".DS_Store":
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        if not entry.is_file():
            continue
        items.append(_item(str(entry), entry.name, st.st_size,
                           st.st_mtime, ""))
    return items


# --------------------------------------------------------------------------- #

def scan_trash() -> list[FoundItem]:
    """Scan the platform's Recycle Bin / Trash."""
    if sys.platform.startswith("win"):
        return scan_windows_recycle_bin()
    if sys.platform == "darwin":
        return scan_mac_trash()
    return scan_linux_trash()


def trash_location_label() -> str:
    if sys.platform.startswith("win"):
        return "Recycle Bin"
    if sys.platform == "darwin":
        return "macOS Trash"
    return "Linux Trash"
