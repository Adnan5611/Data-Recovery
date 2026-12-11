"""Android tab: mounted phone storage + ADB access."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
    QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from ..core import android
from ..core.carve import deep_scan
from ..core.models import CATEGORIES, CATEGORY_LABELS
from ..core.quickscan import quick_scan
from .results import ResultsWidget
from .workers import Worker


class AndroidTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: Worker | None = None

        hint = QLabel(
            "Connect the phone in \"File transfer\" mode (or use an SD card "
            "reader). For full raw recovery the phone must be rooted; "
            "ADB needs USB debugging enabled.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#666;")

        # ---------- mounted storage ----------
        m_row = QHBoxLayout()
        m_row.addWidget(QLabel("Mounted storage:"))
        self.storage_combo = QComboBox()
        self.storage_combo.setEditable(True)
        self.storage_combo.setMinimumWidth(300)
        m_row.addWidget(self.storage_combo, 1)

        self.refresh_btn = QPushButton("Detect")
        self.refresh_btn.clicked.connect(self.refresh_storage)
        m_row.addWidget(self.refresh_btn)

        self.browse_btn = QPushButton("Browse ...")
        self.browse_btn.clicked.connect(self._browse)
        m_row.addWidget(self.browse_btn)

        # ---------- ADB row ----------
        a_row = QHBoxLayout()
        self.adb_label = QLabel("ADB: checking ...")
        a_row.addWidget(self.adb_label)
        self.adb_combo = QComboBox()
        self.adb_combo.setMinimumWidth(200)
        a_row.addWidget(QLabel("Device:"))
        a_row.addWidget(self.adb_combo, 1)
        self.adb_refresh_btn = QPushButton("Refresh devices")
        self.adb_refresh_btn.clicked.connect(self.refresh_adb)
        a_row.addWidget(self.adb_refresh_btn)

        self.remote_combo = QComboBox()
        self.remote_combo.setEditable(True)
        self.remote_combo.addItems(["/sdcard", "/sdcard/DCIM",
                                    "/sdcard/Pictures", "/sdcard/Download",
                                    "/sdcard/Android/data"])
        self.remote_combo.setMinimumWidth(220)
        a_row.addWidget(QLabel("Folder on phone:"))
        a_row.addWidget(self.remote_combo, 1)

        self.adb_scan_btn = QPushButton("Scan via ADB")
        self.adb_scan_btn.clicked.connect(self._adb_scan)
        a_row.addWidget(self.adb_scan_btn)

        # ---------- categories ----------
        cat_row = QHBoxLayout()
        cat_row.addWidget(QLabel("Include:"))
        self.cat_boxes: dict[str, QCheckBox] = {}
        for cat in CATEGORIES:
            cb = QCheckBox(CATEGORY_LABELS[cat])
            cb.setChecked(True)
            self.cat_boxes[cat] = cb
            cat_row.addWidget(cb)
        cat_row.addStretch(1)

        # ---------- actions ----------
        act_row = QHBoxLayout()
        self.quick_btn = QPushButton("▶ Quick Scan folder")
        self.deep_btn = QPushButton("▶ Deep Scan (partition / image)")
        self.stop_btn = QPushButton("■ Stop")
        self.stop_btn.setEnabled(False)
        for b in (self.quick_btn, self.deep_btn, self.stop_btn):
            act_row.addWidget(b)
        act_row.addStretch(1)
        self.quick_btn.clicked.connect(self._quick_scan)
        self.deep_btn.clicked.connect(self._deep_scan)
        self.stop_btn.clicked.connect(self._stop)

        # ---------- progress ----------
        prog_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.stats = QLabel("Ready.")
        self.stats.setMinimumWidth(360)
        prog_row.addWidget(self.progress, 1)
        prog_row.addWidget(self.stats)

        self.results = ResultsWidget(recover_title="Recover Selected (pull) ...")
        self.results.scan_state_changed.connect(self._scan_state)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(m_row)
        layout.addLayout(a_row)
        layout.addLayout(cat_row)
        layout.addLayout(act_row)
        layout.addLayout(prog_row)
        layout.addWidget(self.results, 1)

        self.refresh_storage()
        self.refresh_adb()

    # ------------------------------------------------------------------ #
    def _selected_categories(self) -> set[str]:
        return {c for c, cb in self.cat_boxes.items() if cb.isChecked()}

    def refresh_storage(self) -> None:
        current = self.storage_combo.currentText()
        self.storage_combo.clear()
        for path in android.find_android_storage():
            self.storage_combo.addItem(path, userData=path)
        if current:
            self.storage_combo.setCurrentText(current)
        if not self.storage_combo.count():
            self.storage_combo.setCurrentText("")

    def refresh_adb(self) -> None:
        if not android.adb_path():
            self.adb_label.setText(
                "ADB: not found (install Android platform-tools)")
            self.adb_scan_btn.setEnabled(False)
            self.adb_refresh_btn.setEnabled(False)
            return
        self.adb_label.setText("ADB: found")
        self.adb_combo.clear()
        devices = android.adb_devices()
        for d in devices:
            label = f"{d['serial']}  ({d.get('model') or d['state']})"
            self.adb_combo.addItem(label, userData=d["serial"])
        if not devices:
            self.adb_combo.addItem("No device - enable USB debugging", userData=None)
        self.adb_scan_btn.setEnabled(bool(devices))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Choose the phone's storage folder:")
        if path:
            self.storage_combo.setCurrentText(path)

    # ------------------------------------------------------------------ #
    def _start(self, fn, kwargs: dict, label: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(self, "Busy", "A scan is already running.")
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

    def _quick_scan(self) -> None:
        path = self.storage_combo.currentText().strip().strip('"')
        if not path or not os.path.isdir(path):
            QMessageBox.information(
                self, "Quick Scan",
                "Select the mounted phone storage first "
                "(Detect or Browse ...).")
            return
        cats = self._selected_categories()
        self._start(quick_scan, {"root": path, "categories": cats},
                    f"Quick scanning {path} ...")

    def _deep_scan(self) -> None:
        path = self.storage_combo.currentText().strip().strip('"')
        if not path:
            QMessageBox.information(self, "Deep Scan",
                                    "Select a partition or image first.")
            return
        if os.path.isdir(path):
            QMessageBox.information(
                self, "Deep Scan",
                "A mounted phone folder cannot be deep scanned directly.\n"
                "Tip: copy the SD card image (or use a rooted phone's "
                "partition dump) and scan that file instead.")
            return
        cats = self._selected_categories()
        self._start(deep_scan, {"source": path, "categories": cats},
                    f"Deep scanning {path} ...")

    def _adb_scan(self) -> None:
        serial = self.adb_combo.currentData()
        if not serial:
            QMessageBox.information(self, "ADB",
                                    "No ADB device connected.")
            return
        remote = self.remote_combo.currentText().strip() or "/sdcard"
        cats = self._selected_categories()
        self._start(android.scan_adb_folder,
                    {"serial": serial, "remote_root": remote,
                     "categories": cats},
                    f"Scanning {remote} on {serial} ...")

    def _stop(self) -> None:
        if self._worker is not None:
            self._worker.stop()
            self.stats.setText("Stopping ...")

    # ------------------------------------------------------------------ #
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
        self.stats.setText(f"Done - {n} file(s) found.")

    def _on_failed(self, msg: str) -> None:
        self.results.finish_scan()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        if msg == "Stopped by user.":
            self.stats.setText("Stopped.")
            return
        self.stats.setText(f"Error: {msg}")
        QMessageBox.warning(self, "Scan failed", msg)

    def _scan_state(self, running: bool) -> None:
        for b in (self.quick_btn, self.deep_btn, self.refresh_btn,
                  self.browse_btn, self.adb_refresh_btn, self.adb_scan_btn):
            b.setEnabled(not running)
        self.stop_btn.setEnabled(running)
