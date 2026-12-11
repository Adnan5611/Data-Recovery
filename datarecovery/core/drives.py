"""Detect drives/partitions on the current platform."""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from typing import Optional

from .models import human_size


@dataclass
class Partition:
    device: str       # e.g. /dev/sda1, C:, \\.\PhysicalDrive0
    mountpoint: str   # e.g. /, C:\\  ("" for unmounted devices)
    fstype: str
    total: Optional[int] = None
    free: Optional[int] = None
    label: str = ""

    @property
    def display(self) -> str:
        bits = []
        if self.label:
            bits.append(self.label)
        if self.mountpoint:
            bits.append(f"mounted at {self.mountpoint}")
        if self.fstype:
            bits.append(self.fstype)
        if self.total:
            if self.free is not None:
                bits.append(f"{human_size(self.free)} free of {human_size(self.total)}")
            else:
                bits.append(human_size(self.total))
        return f"{self.device}  ({', '.join(bits)})" if bits else self.device


def list_partitions(all_: bool = False) -> list[Partition]:
    try:
        import psutil
    except ImportError:
        return _fallback_partitions()
    out: list[Partition] = []
    seen = set()
    for p in psutil.disk_partitions(all=all_):
        key = (p.device, p.mountpoint)
        if key in seen:
            continue
        seen.add(key)
        total = free = None
        if p.mountpoint:
            try:
                usage = shutil.disk_usage(p.mountpoint)
                total, free = usage.total, usage.free
            except OSError:
                pass
        label = ""
        if p.mountpoint and os.name == "nt":
            label = p.mountpoint.rstrip("\\/").split("\\")[-1].split("/")[-1]
        elif p.mountpoint:
            label = os.path.basename(p.mountpoint) or p.mountpoint
        out.append(Partition(device=p.device, mountpoint=p.mountpoint,
                             fstype=p.fstype, total=total, free=free,
                             label=label))
    return out


def _fallback_partitions() -> list[Partition]:
    out: list[Partition] = []
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) < 3:
                        continue
                    dev, mnt, fstype = parts[0], parts[1], parts[2]
                    if not dev.startswith("/dev/"):
                        continue
                    mnt = mnt.encode().decode("unicode_escape", errors="replace")
                    total = free = None
                    try:
                        usage = shutil.disk_usage(mnt)
                        total, free = usage.total, usage.free
                    except OSError:
                        pass
                    out.append(Partition(dev, mnt, fstype, total, free,
                                         os.path.basename(mnt) or mnt))
        except OSError:
            pass
    elif sys.platform == "darwin":
        import subprocess
        try:
            res = subprocess.run(["mount"], capture_output=True, text=True,
                                 timeout=10)
            for line in res.stdout.splitlines():
                if " on " not in line:
                    continue
                dev, rest = line.split(" on ", 1)
                mnt = rest.split(" (")[0]
                if not dev.startswith("/dev/"):
                    continue
                out.append(Partition(dev, mnt, "", None, None,
                                     os.path.basename(mnt) or mnt))
        except (OSError, subprocess.TimeoutExpired):
            pass
    elif os.name == "nt":
        import ctypes
        import ctypes.wintypes as wt
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if not bitmask & (1 << i):
                continue
            letter = chr(ord("A") + i)
            root = f"{letter}:\\"
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
            if drive_type == 0:  # DRIVE_UNKNOWN
                continue
            total = free = None
            try:
                free_bytes = ctypes.c_ulonglong(0)
                total_bytes = ctypes.c_ulonglong(0)
                ctypes.windll.kernel32.GetDiskFreeSpaceExW(
                    ctypes.c_wchar_p(root), None, ctypes.byref(total_bytes),
                    ctypes.byref(free_bytes))
                total, free = total_bytes.value, free_bytes.value
            except Exception:
                pass
            out.append(Partition(root, root, "ntfs" if drive_type == 3 else "",
                                 total, free, letter))
    return out


def is_device_path(path: str) -> bool:
    """True when path looks like a raw device rather than a normal file."""
    if os.name == "posix":
        import stat as stat_mod
        try:
            return stat_mod.S_ISBLK(os.stat(path).st_mode)
        except OSError:
            return False
    return path.startswith("\\\\.\\")


def human(n: Optional[int]) -> str:
    return human_size(n) if n is not None else "?"
