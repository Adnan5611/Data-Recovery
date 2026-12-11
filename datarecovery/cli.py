"""Command line interface for the Data Recovery Toolkit.

Examples
--------
    python -m datarecovery.cli list-drives
    python -m datarecovery.cli quick /path/to/folder
    python -m datarecovery.cli deep /dev/sdb1 --types photo,video
    python -m datarecovery.cli ios-backups
    python -m datarecovery.cli ios-list /path/to/backup
    python -m datarecovery.cli ios-extract /path/to/backup --out ./restored
    python -m datarecovery.cli android-mounts
    python -m datarecovery.cli adb-devices
"""
from __future__ import annotations

import argparse
import sys

from .core import android, iosbackup, trash
from .core.carve import ScanError, deep_scan
from .core.drives import list_partitions
from .core.models import CATEGORY_LABELS, FoundItem, human_size
from .core.quickscan import quick_scan
from .core.recovery import recover_items


def _parse_types(value: str | None) -> set[str] | None:
    if not value:
        return None
    return {v.strip().lower() for v in value.split(",") if v.strip()}


def _print_items(items: list[FoundItem], limit: int = 200) -> None:
    if not items:
        print("No files found.")
        return
    print(f"{'TYPE':<10} {'SIZE':>10}  {'NAME':<40} WHERE")
    print("-" * 100)
    for it in items[:limit]:
        print(f"{it.category:<10} {human_size(it.size):>10}  "
              f"{it.name[:40]:<40} {it.location}")
    if len(items) > limit:
        print(f"... and {len(items) - limit} more "
              f"(use --limit to see more, total {len(items)})")


def _progress(done, total, msg):
    if msg:
        print(msg)
    elif total:
        pct = min(100, int(done * 100 / total))
        print(f"\r{pct:3d}%  ({human_size(done or 0)} / {human_size(total)})",
              end="", flush=True)
        if done >= total:
            print()


def cmd_list_drives(_args) -> int:
    parts = list_partitions()
    print(f"{'DEVICE':<28} {'MOUNT':<22} {'FSTYPE':<12} SIZE")
    print("-" * 90)
    for p in parts:
        print(f"{p.device:<28} {p.mountpoint:<22} {p.fstype:<12} "
              f"{human_size(p.total) if p.total else '?'}")
    print("\nTip: raw devices (e.g. /dev/sdb, \\\\.\\PhysicalDrive1) can be "
          "scanned with:  deep <device>  (run as admin/root)")
    return 0


def cmd_quick(args) -> int:
    items = quick_scan(args.path, categories=_parse_types(args.types),
                       on_progress=_progress if not args.quiet else None)
    _print_items(items, args.limit)
    if args.out:
        res = recover_items(items, args.out)
        print(f"\nRecovered {res.ok} file(s) to {args.out}"
              + (f", {res.failed} failed" if res.failed else ""))
    return 0


def cmd_deep(args) -> int:
    try:
        items = deep_scan(args.path, categories=_parse_types(args.types),
                          on_progress=_progress if not args.quiet else None,
                          max_files=args.max_files)
    except ScanError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    _print_items(items, args.limit)
    if args.out:
        res = recover_items(items, args.out)
        print(f"\nRecovered {res.ok} file(s) to {args.out}"
              + (f", {res.failed} failed" if res.failed else ""))
        for err in res.errors[:10]:
            print(f"  ! {err}")
    return 0


def cmd_trash(_args) -> int:
    items = trash.scan_trash()
    print(f"Trash location: {trash.trash_location_label()}")
    _print_items(items, 500)
    return 0


def cmd_ios_backups(_args) -> int:
    backups = iosbackup.find_backups()
    if not backups:
        print("No iTunes/Finder backups found in the default locations.")
        print("You can point directly at one with: ios-list <folder>")
        return 0
    for b in backups:
        enc = " [ENCRYPTED]" if b.encrypted else ""
        print(f"- {b.name}{enc}")
        print(f"    device : {b.device or '?'} {b.product} (iOS {b.ios_version or '?'})")
        print(f"    backup : {b.last_backup or '?'}")
        print(f"    files  : {b.file_count}   path: {b.path}")
    return 0


def cmd_ios_list(args) -> int:
    items = iosbackup.list_backup_files(
        args.backup, categories=_parse_types(args.types),
        search=args.search, on_progress=_progress if not args.quiet else None)
    _print_items(items, args.limit)
    if args.out:
        res = recover_items(items, args.out)
        print(f"\nExtracted {res.ok} file(s) to {args.out}")
    return 0


def cmd_android_mounts(_args) -> int:
    found = android.find_android_storage()
    if not found:
        print("No mounted Android storage detected.")
        print("Connect the phone in 'File transfer' mode, or use adb-devices.")
        return 0
    print("Mounted storages that look like an Android device:")
    for p in found:
        print(f"  - {p}")
    print(f"\nScan one with: quick \"<path>\"")
    return 0


def cmd_adb_devices(_args) -> int:
    if not android.adb_path():
        print("adb not found on PATH. Install Android platform-tools first.")
        return 1
    devices = android.adb_devices()
    if not devices:
        print("No devices connected (enable USB debugging and plug in).")
        return 0
    for d in devices:
        print(f"  {d['serial']:<24} {d['state']:<10} {d.get('model', '')}")
    return 0


def cmd_adb_scan(args) -> int:
    devices = android.adb_devices()
    if not devices:
        print("No ADB devices connected.", file=sys.stderr)
        return 1
    serial = args.serial or devices[0]["serial"]
    try:
        items = android.scan_adb_folder(
            serial, args.remote, categories=_parse_types(args.types),
            on_progress=_progress if not args.quiet else None)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    _print_items(items, args.limit)
    if args.out:
        res = recover_items(items, args.out)
        print(f"\nPulled {res.ok} file(s) to {args.out}"
              + (f", {res.failed} failed" if res.failed else ""))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="datarecovery",
        description="Recover deleted photos, videos, audio and documents "
                    "from computers, Android phones and iPhone backups.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("list-drives", help="List detected drives/partitions")
    sp.set_defaults(func=cmd_list_drives)

    sp = sub.add_parser("quick", help="Quick scan a folder")
    sp.add_argument("path")
    sp.add_argument("--types", help="comma list: photo,video,audio,document,archive,other")
    sp.add_argument("--out", help="recover everything into this folder")
    sp.add_argument("--limit", type=int, default=200)
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_quick)

    sp = sub.add_parser("deep", help="Deep scan (carve) a device or disk image")
    sp.add_argument("path", help="device (/dev/sdb, \\\\.\\PhysicalDrive1) or image file")
    sp.add_argument("--types", help="comma list of categories")
    sp.add_argument("--out", help="recover everything into this folder")
    sp.add_argument("--limit", type=int, default=200)
    sp.add_argument("--max-files", type=int, default=20000)
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_deep)

    sp = sub.add_parser("trash", help="List files in Recycle Bin / Trash")
    sp.set_defaults(func=cmd_trash)

    sp = sub.add_parser("ios-backups", help="List iTunes/Finder backups")
    sp.set_defaults(func=cmd_ios_backups)

    sp = sub.add_parser("ios-list", help="List files inside an iPhone backup")
    sp.add_argument("backup", help="path to a backup folder")
    sp.add_argument("--types")
    sp.add_argument("--search", help="substring filter on the path")
    sp.add_argument("--out", help="extract into this folder")
    sp.add_argument("--limit", type=int, default=200)
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_ios_list)

    sp = sub.add_parser("ios-extract", help="Extract files from an iPhone backup")
    sp.add_argument("backup")
    sp.add_argument("--out", required=True)
    sp.add_argument("--types")
    sp.add_argument("--search")
    sp.add_argument("--limit", type=int, default=200)
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_ios_list)

    sp = sub.add_parser("android-mounts", help="Detect mounted phone storages")
    sp.set_defaults(func=cmd_android_mounts)

    sp = sub.add_parser("adb-devices", help="List ADB-connected devices")
    sp.set_defaults(func=cmd_adb_devices)

    sp = sub.add_parser("adb-scan", help="List files on the phone via ADB")
    sp.add_argument("--serial")
    sp.add_argument("--remote", default="/sdcard")
    sp.add_argument("--types")
    sp.add_argument("--out", help="pull recovered files here")
    sp.add_argument("--limit", type=int, default=200)
    sp.add_argument("--quiet", action="store_true")
    sp.set_defaults(func=cmd_adb_scan)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 130
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
