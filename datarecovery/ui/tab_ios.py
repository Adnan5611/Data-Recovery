"""iOS tab: recover data from iTunes / Finder backups."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QProgressBar, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from ..core import iosbackup
from ..core.models import CATEGORIES, CATEGORY_LABELS
from .results import ResultsWidget
from .workers import Worker


class IosTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: Worker | None = None
        self._backups: list[iosbackup.BackupInfo] = []

        hint = QLabel(
            "Apple does not allow raw disk access on a normal (non-jailbroken) "
            "iPhone, so recovery works from the backup that iTunes (Windows) "
            "or Finder (macOS) made. Encrypted backups must be decrypted in "
            "iTunes/Finder first.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#666;")

        # ---------- backup list ----------
        top_row = QHBoxLayout()
        self.refresh_btn = QPushButton("Refresh backups")
        self.refresh_btn.clicked.connect(self.refresh_backups)
        top_row.addWidget(self.refresh_btn)
        self.backup_label = QLabel("No backups loaded.")
        top_row.addWidget(self.backup_label, 1)

        self.backup_table = QTableWidget(0, 5)
        self.backup_table.setHorizontalHeaderLabels(
            ["Backup", "Device", "iOS", "Last backup", "Files"])
        self.backup_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.backup_table.setSelectionMode(QTableWidget.SingleSelection)
        self.backup_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.backup_table.verticalHeader().setVisible(False)
        self.backup_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        self.backup_table.itemSelectionChanged.connect(self._backup_selected)
        self.backup_table.setMaximumHeight(150)

        # ---------- load controls ----------
        load_row = QHBoxLayout()
        load_row.addWidget(QLabel("Show:"))
        self.domain_combo = QComboBox()
        self.domain_combo.addItem("All files", userData=None)
        self.domain_combo.addItem("Photos & videos (camera/media)",
                                  userData=sorted(iosbackup.PHOTO_DOMAINS))
        self.domain_combo.addItem("Documents & other",
                                  userData=sorted(iosbackup.DOCUMENT_DOMAINS))
        load_row.addWidget(self.domain_combo)

        self.search_edit = QComboBox()
        self.search_edit.setEditable(True)
        self.search_edit.setEditText("")
        self.search_edit.lineEdit().setPlaceholderText(
            "optional path contains ...")
        self.search_edit.setMinimumWidth(220)
        load_row.addWidget(QLabel("Path contains:"))
        load_row.addWidget(self.search_edit, 1)

        load_row.addWidget(QLabel("Include:"))
        self.cat_boxes: dict[str, QCheckBox] = {}
        for cat in CATEGORIES:
            cb = QCheckBox(CATEGORY_LABELS[cat])
            cb.setChecked(True)
            self.cat_boxes[cat] = cb
            load_row.addWidget(cb)

        self.load_btn = QPushButton("▶ Load files")
        self.load_btn.setEnabled(False)
        self.load_btn.clicked.connect(self._load_files)
        load_row.addWidget(self.load_btn)
        load_row.addStretch(1)

        # ---------- progress ----------
        prog_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.stats = QLabel("Select a backup above.")
        self.stats.setMinimumWidth(360)
        prog_row.addWidget(self.progress, 1)
        prog_row.addWidget(self.stats)

        self.results = ResultsWidget(recover_title="Extract Selected ...")
        self.results.scan_state_changed.connect(self._scan_state)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(top_row)
        layout.addWidget(self.backup_table)
        layout.addLayout(load_row)
        layout.addLayout(prog_row)
        layout.addWidget(self.results, 1)

        self.refresh_backups()

    # ------------------------------------------------------------------ #
    def _selected_categories(self) -> set[str]:
        return {c for c, cb in self.cat_boxes.items() if cb.isChecked()}

    def refresh_backups(self) -> None:
        try:
            self._backups = iosbackup.find_backups()
        except Exception as e:
            self._backups = []
            QMessageBox.warning(self, "iTunes backups", str(e))
        self.backup_table.setRowCount(0)
        for b in self._backups:
            row = self.backup_table.rowCount()
            self.backup_table.insertRow(row)
            name = b.name + ("  [ENCRYPTED]" if b.encrypted else "")
            it = QTableWidgetItem(name)
            it.setData(Qt.UserRole, b)
            self.backup_table.setItem(row, 0, it)
            self.backup_table.setItem(row, 1, QTableWidgetItem(
                f"{b.device} {b.product}"))
            self.backup_table.setItem(row, 2, QTableWidgetItem(b.ios_version))
            self.backup_table.setItem(row, 3, QTableWidgetItem(
                b.last_backup or "?"))
            self.backup_table.setItem(row, 4, QTableWidgetItem(
                str(b.file_count) if b.file_count else "?"))
        n = len(self._backups)
        self.backup_label.setText(
            f"{n} backup(s) found." if n else
            "No backups found - connect the phone and make a backup first.")

    def _current_backup(self) -> iosbackup.BackupInfo | None:
        row = self.backup_table.currentRow()
        if row < 0:
            return None
        it = self.backup_table.item(row, 0)
        return it.data(Qt.UserRole) if it else None

    def _backup_selected(self) -> None:
        b = self._current_backup()
        self.load_btn.setEnabled(b is not None)
        if b is None:
            return
        if b.encrypted:
            self.stats.setText(
                "This backup is encrypted - decrypt it in iTunes/Finder "
                "before extracting.")
        elif not b.has_manifest_db:
            self.stats.setText("Backup has no Manifest.db (unsupported/old).")
        else:
            self.stats.setText(
                f"Ready to list {b.file_count} file(s) from {b.device or b.name}.")

    def _load_files(self) -> None:
        b = self._current_backup()
        if b is None:
            QMessageBox.information(self, "iOS", "Select a backup first.")
            return
        if b.encrypted:
            QMessageBox.warning(
                self, "Encrypted backup",
                "This backup is encrypted.\nDecrypt it first "
                "(Finder/iTunes: Manage Backups > right-click > Delete "
                "Encryption Settings / or uncheck 'Encrypt local backup').")
            return
        domains = self.domain_combo.currentData()
        search = self.search_edit.currentText().strip() or None
        cats = self._selected_categories()
        self._start(iosbackup.list_backup_files,
                    {"backup": b, "categories": cats,
                     "domains": set(domains) if domains else None,
                     "search": search},
                    f"Reading Manifest.db of {b.name} ...")

    # ------------------------------------------------------------------ #
    def _start(self, fn, kwargs: dict, label: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(self, "Busy", "A job is already running.")
            return
        self.results.begin_scan()
        self.stats.setText(label)
        self.progress.setRange(0, 0)
        self._worker = Worker(fn, kwargs)
        self._worker.item_found.connect(self.results.add_item)
        self._worker.progressed.connect(self._on_progress)
        self._worker.succeeded.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _stop(self) -> None:  # kept for symmetry with other tabs
        if self._worker is not None:
            self._worker.stop()

    def _on_progress(self, done, total, msg: str) -> None:
        if total:
            self.progress.setRange(0, 100)
            self.progress.setValue(min(100, int((done or 0) * 100 / total)))
        else:
            self.progress.setRange(0, 0)
        if msg:
            self.stats.setText(msg)

    def _on_done(self, items) -> None:
        self.results.finish_scan()
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        n = len(items) if items is not None else 0
        self.stats.setText(f"Done - {n} file(s) listed.")

    def _on_failed(self, msg: str) -> None:
        self.results.finish_scan()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        if msg == "Stopped by user.":
            self.stats.setText("Stopped.")
            return
        self.stats.setText(f"Error: {msg}")
        QMessageBox.warning(self, "Loading failed", msg)

    def _scan_state(self, running: bool) -> None:
        self.load_btn.setEnabled(not running and self._current_backup() is not None)
        self.refresh_btn.setEnabled(not running)
