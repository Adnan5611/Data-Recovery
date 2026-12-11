# Data Recovery Toolkit

A cross-platform desktop application (Python + PySide6) to recover **deleted
photos, videos, audio/music and documents** from:

| Platform | What is supported |
|---|---|
| **Computer** (Windows / macOS / Linux) | Quick scan of folders, Recycle Bin / Trash restore, and **Deep Scan** (raw file carving of drives, partitions and disk images) |
| **Android** | Mounted phone storage / SD card (quick + deep scan) and **ADB** access (list & pull files with USB debugging) |
| **iPhone / iOS** | Recovery from **iTunes / Finder backups** (photos, videos, voice memos, documents, notes ...) |

> ⚠️ Use this tool only on devices and data you own or are authorized to
> recover. As soon as data is lost, **stop writing to that drive** — new data
> overwrites deleted data.

---

## Features

### Computer
- **Quick Scan** – lists files still visible to the file system (keeps original names).
- **Recycle Bin / Trash** – parses Windows `$I/$R` entries, Linux `.trashinfo`, macOS `~/.Trash`.
- **Deep Scan (file carving)** – reads a drive/partition/disk image **read-only** and
  rebuilds deleted files from their signatures:
  - Photos: JPEG, PNG, GIF, BMP, TIFF, WebP, HEIC/HEIF, AVIF
  - Videos: MP4 / MOV / 3GP (ISO-BMFF box walking), AVI, MKV/WebM
  - Audio / Music: MP3 (ID3), WAV, FLAC, OGG, M4A
  - Documents: PDF, DOCX / XLSX / PPTX / EPUB (ZIP), legacy DOC/XLS/PPT (OLE), RTF
  - Archives: ZIP, RAR, 7-Zip, GZIP
- Category filters, live progress, image preview, and **Recover Selected...**
  which copies results safely to a folder of your choice.

### Android
- Auto-detects mounted phone storage (MTP / "File transfer" mode) and SD cards.
- **ADB mode**: list files on the device and pull them with one click
  (requires Android platform-tools + USB debugging).
- Full raw recovery of a phone's storage requires a **rooted** phone or a
  raw image of the SD card (which the Deep Scan can then process).

### iPhone / iOS
- Finds iTunes (Windows) / Finder (macOS) backups automatically.
- Reads `Manifest.db` + `Info.plist` to list every file in the backup.
- Filters by domain (camera roll / media / documents), path search and category.
- **Extract Selected...** restores files with their original folder structure.
- Encrypted backups are detected and reported (decrypt in iTunes/Finder first).

---

## Installation

Requires **Python 3.10+**.

### Quickest way (no terminal knowledge needed)

- **Windows:** double-click **`start.bat`**
- **Linux / macOS:** run **`./start.sh`**

Both create an isolated environment, install dependencies and launch the GUI.

### Manual

```bash
git clone https://github.com/Adnan5611/Data-Recovery.git
cd Data-Recovery
pip install -r requirements.txt
python run.py        #  (Linux/macOS: python3 run.py)
```

## Building a portable app / installer

PyInstaller bundles Python + Qt into a self-contained folder that runs
**without Python installed**:

| Where you build | Command | You get |
|---|---|---|
| **Windows** | `scripts\build_windows.bat` | portable folder `dist\DataRecovery\` (`DataRecovery.exe`) |
| **Windows installer** | install [Inno Setup 6](https://jrsoftware.org/isinfo.php), then `ISCC installer\DataRecovery.iss` | `installer\Output\DataRecovery-Setup.exe` ✅ proper installer with Start-menu + desktop shortcut |
| **Linux** | `scripts/build_linux.sh` | portable folder `dist/DataRecovery/` |
| **macOS** | `scripts/build_mac.sh` | app bundle `dist/DataRecovery.app` (zip it to share) |

Notes:
- Builds always target the machine they run on (build the Windows `.exe`
  on Windows, the `.app` on a Mac).
- **Debian/Ubuntu:** if PyInstaller complains about a missing
  `libpython3.X.so`, run `sudo apt install libpython3.11` (adjust version),
  or set `DR_EXTRA_DYNLOAD` to a directory of matching extension modules —
  see the comment at the top of `DataRecovery.spec`.

## Usage

### GUI

```bash
python run.py
```

1. **Computer tab** – pick a drive → *Quick Scan* or *Deep Scan* → select files →
   *Recover Selected ...* → choose an output folder.
2. **Android tab** – connect the phone in *File transfer* mode → *Detect* →
   *Quick Scan folder*, or use *Scan via ADB*.
3. **iPhone / iOS tab** – *Refresh backups* → select a backup → *Load files* →
   *Extract Selected ...*.

> Deep Scan of raw devices needs elevated rights: run the terminal as
> administrator (Windows) or use `sudo python run.py` (Linux/macOS).

### Command line

```bash
python -m datarecovery.cli list-drives
python -m datarecovery.cli quick /path/to/folder
python -m datarecovery.cli trash
python -m datarecovery.cli deep /dev/sdb1 --types photo,video --out ./recovered
python -m datarecovery.cli deep disk_image.img --out ./recovered
python -m datarecovery.cli ios-backups
python -m datarecovery.cli ios-extract "/path/to/backup" --out ./restored
python -m datarecovery.cli android-mounts
python -m datarecovery.cli adb-devices
python -m datarecovery.cli adb-scan --remote /sdcard/DCIM --out ./pulled
```

---

## Recovery tips

1. **Stop using** the drive/phone the moment you notice data loss.
2. Recover **to a different drive** than the one you are recovering from.
3. Deep scan works best on drives that have not been written to since deletion.
4. Original file names are only kept for Quick Scan / Trash / iOS / ADB results —
   carved files are named `recovered_000001.jpg` etc. (the *Where* column shows
   the byte offset they were found at).
5. On iPhone: make a backup first (Finder/iTunes), then extract from it.

## Platform limitations (honest notes)

- **iOS**: Apple's sandbox blocks raw disk access on non-jailbroken devices,
  therefore recovery is performed from iTunes/Finder backups. This is the
  standard, supported approach.
- **Android**: without root, only user-accessible storage (Downloads, gallery,
  SD card, MTP) can be scanned. With root (or a raw SD-card image) the full
  Deep Scan works.
- **Windows/Linux**: Deep Scan can read any drive or disk image the process
  has permission for (run as admin/root for physical devices).

## Development

```bash
python -m unittest discover -s tests        # 39 tests: core + GUI smoke
```

Project layout:

```
datarecovery/
├── core/            # platform-independent engine (no Qt dependency)
│   ├── signatures.py   # magic-byte registry of supported formats
│   ├── carve.py        # deep scan / file carving engine
│   ├── quickscan.py    # folder walker
│   ├── trash.py        # Recycle Bin / Trash parsers
│   ├── recovery.py     # safe copy-out of found items
│   ├── drives.py       # partition detection
│   ├── android.py      # mounted storage detection + ADB
│   └── iosbackup.py    # iTunes/Finder backup reader (Manifest.db)
├── ui/              # PySide6 GUI (tabs, results table, preview, workers)
└── cli.py           # command line interface
```
