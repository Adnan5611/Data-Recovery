"""Shared data models for the recovery toolkit."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

# Category keys
PHOTO = "photo"
VIDEO = "video"
AUDIO = "audio"
DOCUMENT = "document"
ARCHIVE = "archive"
OTHER = "other"

CATEGORIES = (PHOTO, VIDEO, AUDIO, DOCUMENT, ARCHIVE, OTHER)
CATEGORY_LABELS = {
    PHOTO: "Photos",
    VIDEO: "Videos",
    AUDIO: "Audio / Music",
    DOCUMENT: "Documents",
    ARCHIVE: "Archives",
    OTHER: "Other",
}

# Where a found item physically lives.
KIND_FILE = "file"        # normal file on disk (quick scan / trash)
KIND_CARVED = "carved"    # raw bytes carved from a device / image
KIND_IOS = "ios"          # file inside an iTunes / Finder backup
KIND_ADB = "adb"          # file on an Android device accessed via ADB

# Extension -> category map used by quick scan, ADB listing and iOS extraction.
EXT_CATEGORY: dict[str, str] = {
    # photos
    "jpg": PHOTO, "jpeg": PHOTO, "jpe": PHOTO, "png": PHOTO, "gif": PHOTO,
    "bmp": PHOTO, "webp": PHOTO, "tif": PHOTO, "tiff": PHOTO, "heic": PHOTO,
    "heif": PHOTO, "raw": PHOTO, "cr2": PHOTO, "cr3": PHOTO, "nef": PHOTO,
    "arw": PHOTO, "dng": PHOTO, "orf": PHOTO, "rw2": PHOTO,
    # videos
    "mp4": VIDEO, "m4v": VIDEO, "mov": VIDEO, "avi": VIDEO, "mkv": VIDEO,
    "webm": VIDEO, "3gp": VIDEO, "3g2": VIDEO, "wmv": VIDEO, "flv": VIDEO,
    "mpg": VIDEO, "mpeg": VIDEO, "mts": VIDEO, "m2ts": VIDEO, "ts": VIDEO,
    # audio / music
    "mp3": AUDIO, "wav": AUDIO, "flac": AUDIO, "ogg": AUDIO, "oga": AUDIO,
    "m4a": AUDIO, "aac": AUDIO, "wma": AUDIO, "opus": AUDIO, "ape": AUDIO,
    "mid": AUDIO, "midi": AUDIO,
    # documents
    "pdf": DOCUMENT, "doc": DOCUMENT, "docx": DOCUMENT, "xls": DOCUMENT,
    "xlsx": DOCUMENT, "ppt": DOCUMENT, "pptx": DOCUMENT, "rtf": DOCUMENT,
    "txt": DOCUMENT, "odt": DOCUMENT, "ods": DOCUMENT, "odp": DOCUMENT,
    "csv": DOCUMENT, "epub": DOCUMENT, "md": DOCUMENT, "pub": DOCUMENT,
    # archives
    "zip": ARCHIVE, "rar": ARCHIVE, "7z": ARCHIVE, "gz": ARCHIVE,
    "tar": ARCHIVE, "bz2": ARCHIVE, "xz": ARCHIVE,
}


def category_for_ext(ext: str) -> str:
    """Return the category key for a file extension (with or without dot)."""
    if not ext:
        return OTHER
    return EXT_CATEGORY.get(ext.lower().lstrip("."), OTHER)


@dataclass
class FoundItem:
    """One recovered/recoverable file discovered by a scan."""
    name: str
    ext: str
    category: str
    size: int
    location: str          # human readable origin (path, offset, domain...)
    source_kind: str       # KIND_* constant
    source_path: str       # file path / device path / backup dir ("" for adb)
    offset: int = 0        # byte offset for carved items
    modified: Optional[float] = None
    status: str = "complete"   # complete | size-limited | unknown
    adb_serial: str = ""
    adb_remote: str = ""       # remote path on device (adb items)
    original_path: str = ""    # pre-deletion path (trash items), if known

    @property
    def size_display(self) -> str:
        return human_size(self.size)


def human_size(n: int) -> str:
    """Format a byte count as a human readable string."""
    if n < 0:
        return "?"
    size = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"
