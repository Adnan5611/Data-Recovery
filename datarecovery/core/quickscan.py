"""Quick scan: walk an accessible folder and list (potentially deleted) files.

Quick scan covers the files that are still reachable through the file
system - including files sitting in the Recycle Bin / Trash - while the
deep scan (carve.py) recovers data that the file system no longer points to.
"""
from __future__ import annotations

import os
import time
from typing import Callable, Optional

from .models import FoundItem, category_for_ext, KIND_FILE

# Directories that are rarely interesting when scanning a whole drive.
SYSTEM_DIRS = {
    "$recycle.bin", "system volume information", "windows", "program files",
    "program files (x86)", "programdata", "apps", "usr", "bin", "sbin",
    "lib", "lib64", "etc", "var", "proc", "sys", "dev", "snap",
    ".git", "node_modules", "__pycache__", ".venv", "venv",
    ".trash",  # handled separately by trash.py
}

DEFAULT_MAX_FILES = 500_000


def quick_scan(
    root: str,
    *,
    categories: Optional[set[str]] = None,
    include_hidden: bool = True,
    skip_system: bool = True,
    on_item: Optional[Callable[[FoundItem], None]] = None,
    on_progress: Optional[Callable[[Optional[int], Optional[int], str], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    max_files: int = DEFAULT_MAX_FILES,
) -> list[FoundItem]:
    """Walk `root` and return every regular file as a FoundItem."""
    if not os.path.isdir(root):
        raise ValueError(f"Not a folder: {root}")

    items: list[FoundItem] = []
    seen = 0
    t0 = time.time()

    for dirpath, dirnames, filenames in os.walk(root, topdown=True,
                                                onerror=lambda _e: None,
                                                followlinks=False):
        if should_cancel and should_cancel():
            break
        if skip_system:
            dirnames[:] = [d for d in dirnames
                           if d.lower() not in SYSTEM_DIRS]
        else:
            dirnames[:] = [d for d in dirnames if include_hidden or not d.startswith(".")]
        if not include_hidden:
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            filenames = [f for f in filenames if not f.startswith(".")]

        for fname in filenames:
            if should_cancel and should_cancel():
                break
            path = os.path.join(dirpath, fname)
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if not os.path.isfile(path) or os.path.islink(path):
                continue
            ext = os.path.splitext(fname)[1]
            cat = category_for_ext(ext)
            if categories and cat not in categories:
                continue
            item = FoundItem(
                name=fname,
                ext=ext.lstrip(".").lower(),
                category=cat,
                size=st.st_size,
                location=dirpath,
                source_kind=KIND_FILE,
                source_path=path,
                modified=st.st_mtime,
                status="complete",
            )
            items.append(item)
            if on_item:
                on_item(item)
            seen += 1
            if seen % 200 == 0 and on_progress:
                on_progress(seen, None, f"Scanned {seen} files ...")
            if len(items) >= max_files:
                break
        if len(items) >= max_files:
            break

    if on_progress:
        on_progress(len(items), len(items),
                    f"Quick scan finished: {len(items)} file(s) in "
                    f"{time.time() - t0:.1f}s")
    return items
