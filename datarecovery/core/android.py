"""Android helpers: mounted-storage detection and ADB based access.

Two ways to reach a phone's data:
  1. Mounted storage  - phone connected in "File transfer" mode (MTP), or an
     SD card in a reader. Works like any folder: quick scan + deep scan.
  2. ADB              - if the Android platform-tools (`adb`) are installed
     and USB debugging is on, we can list and pull files directly.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from typing import Callable, Optional

from .models import FoundItem, category_for_ext, KIND_ADB

# Folder names that indicate "this looks like an Android device storage"
_MARKERS = ("DCIM", "Pictures", "Movies", "Music", "Download", "Android")

_ADB_TIMEOUT = 60


# --------------------------------------------------------------------------- #
# Mounted storage
# --------------------------------------------------------------------------- #

def _candidate_roots() -> list[str]:
    roots: list[str] = []
    user = os.environ.get("USER") or os.environ.get("USERNAME") or ""
    home = os.path.expanduser("~")
    if sys.platform.startswith("linux"):
        roots += [
            "/media", "/mnt", "/run/media",
            f"/run/user/{os.getuid()}/gvfs",
            os.path.join(home, ".android"),
        ]
        if user:
            roots += [f"/media/{user}", f"/run/media/{user}"]
    elif sys.platform == "darwin":
        roots += ["/Volumes", os.path.join(home, "Library/Android")]
    elif os.name == "nt":
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            roots.append(f"{letter}:\\")
    return roots


def _has_markers(path: str, need: int = 2) -> bool:
    hits = 0
    for m in _MARKERS:
        if os.path.isdir(os.path.join(path, m)):
            hits += 1
            if hits >= need:
                return True
    return False


def find_android_storage(max_depth: int = 3) -> list[str]:
    """Return mounted paths that look like an Android device storage."""
    found: list[str] = []
    seen: set[str] = set()

    def visit(path: str, depth: int) -> None:
        if depth > max_depth or len(found) >= 30:
            return
        try:
            if not os.path.isdir(path):
                return
        except OSError:
            return
        try:
            entries = sorted(os.listdir(path))
        except OSError:
            return
        # the folder itself may be the storage root
        if _has_markers(path, need=2) and path not in seen:
            seen.add(path)
            found.append(path)
            return
        for name in entries:
            if name.startswith("."):
                continue
            child = os.path.join(path, name)
            if not os.path.isdir(child):
                continue
            # look for storage-like sub folders: "Internal shared storage" etc.
            if _has_markers(child, need=2):
                if child not in seen:
                    seen.add(child)
                    found.append(child)
            else:
                visit(child, depth + 1)

    for root in _candidate_roots():
        visit(root, 0)
    return found


# --------------------------------------------------------------------------- #
# ADB
# --------------------------------------------------------------------------- #

def adb_path() -> Optional[str]:
    return shutil.which("adb")


def _run(cmd: list[str], timeout: int = _ADB_TIMEOUT) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def adb_devices() -> list[dict]:
    """Return [{'serial': ..., 'state': ..., 'model': ...}, ...]."""
    adb = adb_path()
    if not adb:
        return []
    try:
        proc = _run([adb, "devices", "-l"])
    except (OSError, subprocess.TimeoutExpired):
        return []
    devices = []
    for line in proc.stdout.splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        model = ""
        for extra in parts[2:]:
            if extra.startswith("model:"):
                model = extra.split(":", 1)[1].replace("_", " ")
        devices.append({"serial": serial, "state": state, "model": model})
    return devices


def adb_list_dirs(serial: str, path: str = "/sdcard") -> list[str]:
    adb = adb_path()
    if not adb:
        raise RuntimeError("adb not found")
    proc = _run([adb, "-s", serial, "shell", "ls", "-1", path])
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "ls failed")
    dirs = []
    for line in proc.stdout.splitlines():
        name = line.strip()
        if not name or name.startswith("ls:"):
            continue
        dirs.append(name)
    return dirs


def adb_is_dir(serial: str, path: str) -> bool:
    adb = adb_path()
    if not adb:
        return False
    proc = _run([adb, "-s", serial, "shell", f'[ -d "{path}" ] && echo D || echo F'])
    return "D" in proc.stdout


def adb_find_files(serial: str, root: str,
                   should_cancel: Optional[Callable[[], bool]] = None) -> list[str]:
    adb = adb_path()
    if not adb:
        raise RuntimeError("adb not found")
    proc = _run([adb, "-s", serial, "shell", "find", root, "-type", "f"],
                timeout=600)
    if proc.returncode != 0 and not proc.stdout:
        raise RuntimeError(proc.stderr.strip() or "find failed")
    paths = []
    for line in proc.stdout.splitlines():
        p = line.strip()
        if p and not p.startswith("find:"):
            paths.append(p)
        if should_cancel and should_cancel():
            break
    return paths


def adb_stat_batch(serial: str, paths: list[str]) -> dict[str, tuple[int, float]]:
    """Return {path: (size, mtime)} using a single shell call when possible."""
    adb = adb_path()
    result: dict[str, tuple[int, float]] = {}
    if not adb or not paths:
        return result
    # Try a batched stat first (toybox supports -c and xargs on most devices).
    quoted = " ".join('"%s"' % p.replace('"', '\\"') for p in paths[:500])
    try:
        proc = _run([adb, "-s", serial, "shell",
                     f"stat -c '%s|%Y|%n' {quoted}"], timeout=120)
        for line in proc.stdout.splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3:
                try:
                    result[parts[2]] = (int(parts[0]), float(parts[1]))
                except ValueError:
                    continue
    except (OSError, subprocess.TimeoutExpired):
        pass
    return result


def scan_adb_folder(
    serial: str,
    remote_root: str,
    *,
    categories: Optional[set[str]] = None,
    on_item: Optional[Callable[[FoundItem], None]] = None,
    on_progress: Optional[Callable[[Optional[int], Optional[int], str], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    max_files: int = 100_000,
) -> list[FoundItem]:
    """List files under remote_root on the device via ADB."""
    if on_progress:
        on_progress(None, None, f"Listing files under {remote_root} ...")
    paths = adb_find_files(serial, remote_root, should_cancel)
    if on_progress:
        on_progress(len(paths), len(paths), f"{len(paths)} file(s) found, collecting info ...")

    stats = adb_stat_batch(serial, paths)
    items: list[FoundItem] = []
    for idx, remote in enumerate(paths, start=1):
        if should_cancel and should_cancel():
            break
        name = os.path.basename(remote)
        ext = os.path.splitext(name)[1]
        cat = category_for_ext(ext)
        if categories and cat not in categories:
            continue
        size, mtime = stats.get(remote, (0, 0.0))
        item = FoundItem(
            name=name,
            ext=ext.lstrip(".").lower(),
            category=cat,
            size=size,
            location=f"android:{os.path.dirname(remote)}",
            source_kind=KIND_ADB,
            source_path="",
            modified=mtime or None,
            status="complete" if size else "unknown",
            adb_serial=serial,
            adb_remote=remote,
        )
        items.append(item)
        if on_item:
            on_item(item)
        if idx % 100 == 0 and on_progress:
            on_progress(idx, len(paths), f"Collected {idx}/{len(paths)}")
    if on_progress:
        on_progress(len(items), len(items),
                    f"ADB scan finished: {len(items)} file(s)")
    return items
