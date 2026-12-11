"""Copy found items out to a destination folder (the actual 'recovery')."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Optional

from .models import FoundItem, KIND_CARVED, KIND_FILE, KIND_IOS, KIND_ADB

CHUNK = 4 * 1024 * 1024
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class RecoveryResult:
    ok: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


def sanitize_relative(rel: str) -> str:
    """Make a backup-relative path safe to write on any OS."""
    rel = rel.replace("\\", "/").lstrip("/")
    parts = []
    for part in rel.split("/"):
        if part in ("", ".", ".."):
            continue
        parts.append(_ILLEGAL.sub("_", part))
    return "/".join(parts)


def unique_path(path: str) -> str:
    """Return `path`, appending ' (2)', ' (3)'... if it already exists."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while True:
        candidate = f"{base} ({n}){ext}"
        if not os.path.exists(candidate):
            return candidate
        n += 1


def recover_items(
    items: list[FoundItem],
    out_dir: str,
    *,
    on_progress: Optional[Callable[[int, int, str], None]] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> RecoveryResult:
    """Copy every item into out_dir, preserving structure where possible."""
    res = RecoveryResult()
    os.makedirs(out_dir, exist_ok=True)
    total = len(items)

    for idx, item in enumerate(items, start=1):
        if should_cancel and should_cancel():
            break
        try:
            dest = _recover_one(item, out_dir)
            res.ok += 1
        except Exception as e:  # keep going on individual failures
            res.failed += 1
            res.errors.append(f"{item.name}: {e}")
            dest = item.name
        if on_progress:
            on_progress(idx, total, dest)
    return res


def _recover_one(item: FoundItem, out_dir: str) -> str:
    if item.source_kind == KIND_FILE:
        dest = unique_path(os.path.join(out_dir, _safe_name(item.name)))
        shutil.copy2(item.source_path, dest)
        return dest

    if item.source_kind == KIND_CARVED:
        dest = unique_path(os.path.join(out_dir, _safe_name(item.name)))
        remaining = item.size
        with open(item.source_path, "rb") as src, open(dest, "wb") as out:
            src.seek(item.offset)
            while remaining > 0:
                chunk = src.read(min(CHUNK, remaining))
                if not chunk:
                    break
                out.write(chunk)
                remaining -= len(chunk)
        return dest

    if item.source_kind == KIND_IOS:
        rel = sanitize_relative(item.location)
        if not rel:
            rel = _safe_name(item.name)
        dest = unique_path(os.path.join(out_dir, *rel.split("/")))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(item.source_path, dest)
        return dest

    if item.source_kind == KIND_ADB:
        dest_dir = os.path.join(out_dir, "android")
        os.makedirs(dest_dir, exist_ok=True)
        dest = unique_path(os.path.join(dest_dir, _safe_name(item.name)))
        _adb_pull(item.adb_serial, item.adb_remote, dest)
        return dest

    raise ValueError(f"Unknown source kind: {item.source_kind}")


def _safe_name(name: str) -> str:
    name = _ILLEGAL.sub("_", name).strip().strip(".")
    return name or "recovered_file"


def _adb_pull(serial: str, remote: str, local: str) -> None:
    import shutil as _sh
    adb = _sh.which("adb")
    if not adb:
        raise RuntimeError("adb not found on this system")
    cmd = [adb]
    if serial:
        cmd += ["-s", serial]
    cmd += ["pull", remote, local]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "adb pull failed")
