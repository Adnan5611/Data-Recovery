"""Computer tab: quick scan, trash, deep scan of drives/images."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from ..core import trash as trash_mod
from ..core.carve import deep_scan
from ..core.drives import list_partitions
from ..core.models import CATEGORIES, CATEGORY_LABELS
from ..core.quickscan import quick_scan
from .results import ResultsWidget
from .workers import Worker


def _trash_worker(categories):
    def run(on_item, on_progress, should_cancel):
        on_progress(None, None, "Scanning Recycle Bin / Trash ...")
        items = [i for i in trash_mod.scan_trash()
                 if not categories or i.category in categories]
        if should_cancel():
            return []
        for it in items:
            on_item(it)
        on_progress(len(items), len(items),
                    f"{len(items)} item(s) in {trash_mod.trash_location_label()}")
        return items
    return run


class ComputerTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._worker: Worker | None = None

        # ---------- source row ----------
        src_row = QHBoxLayout()
        src_row.addWidget(QLabel("Source:"))
        self.source_combo = QComboBox()
        self.source_combo.setEditable(True)
        self.source_combo.setMinimumWidth(320)
        self.source_combo.setToolTip(
            "Pick a drive to scan, or type a path to a disk image file.")
        src_row.addWidget(self.source_combo, 1)

        self.refresh_btn = QPushButton("Refresh drives")
        self.refresh_btn.clicked.connect(self.refresh_drives)
        src_row.addWidget(self.refresh_btn)

        self.folder_btn = QPushButton("Scan folder ...")
        self.folder_btn.clicked.connect(self._pick_folder)
        src_row.addWidget(self.folder_btn)

        self.image_btn = QPushButton("Disk image / file ...")
        self.image_btn.setToolTip("Carve deleted data out of a disk image "
                                  "(.img, .dd, .iso, .vhd ...) or any file")
        self.image_btn.clicked.connect(self._pick_image)
        src_row.addWidget(self.image_btn)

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
        self.quick_btn = QPushButton("▶ Quick Scan")
        self.quick_btn.setToolTip("List files still visible to the file system")
        self.deep_btn = QPushButton("▶ Deep Scan")
        self.deep_btn.setToolTip("Raw scan of a drive: recovers deleted data "
                                 "by file signature (needs admin/root)")
        self.trash_btn = QPushButton("Recycle Bin / Trash")
        self.stop_btn = QPushButton("■ Stop")
        self.stop_btn.setEnabled(False)
        for b in (self.quick_btn, self.deep_btn, self.trash_btn, self.stop_btn):
            act_row.addWidget(b)
        act_row.addStretch(1)

        self.quick_btn.clicked.connect(self._quick_scan)
        self.deep_btn.clicked.connect(self._deep_scan)
        self.trash_btn.clicked.connect(self._trash_scan)
        self.stop_btn.clicked.connect(self._stop)

        # ---------- progress ----------
        prog_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.stats = QLabel("Ready.")
        self.stats.setMinimumWidth(360)
        prog_row.addWidget(self.progress, 1)
        prog_row.addWidget(self.stats)

        # ---------- results ----------
        self.results = ResultsWidget(recover_title="Recover Selected ...")
        self.results.scan_state_changed.connect(self._scan_state)

        layout = QVBoxLayout(self)
        layout.addLayout(src_row)
        layout.addLayout(cat_row)
        layout.addLayout(act_row)
        layout.addLayout(prog_row)
        layout.addWidget(self.results, 1)

        self.refresh_drives()

    # ------------------------------------------------------------------ #
    def _selected_categories(self) -> set[str]:
        return {c for c, cb in self.cat_boxes.items() if cb.isChecked()}

    def refresh_drives(self) -> None:
        current = self.source_combo.currentText()
        self.source_combo.clear()
        for p in list_partitions():
            self.source_combo.addItem(p.display, userData=p.device)
        if current:
            self.source_combo.setCurrentText(current)

    def _pick_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to scan:")
        if path:
            self.source_combo.setCurrentText(path)
            self._quick_scan()

    def _pick_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a disk image or file to deep scan:", "",
            "Disk images (*.img *.dd *.iso *.vhd *.vhdx *.raw *.bin);;"
            "All files (*)")
        if path:
            self.source_combo.setCurrentText(path)
            self._deep_scan()

    # ------------------------------------------------------------------ #
    def _start(self, fn, kwargs: dict, label: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(self, "Busy", "A scan is already running.")
            return
        self.results.begin_scan()
        self.stats.setText(label)
        self.progress.setRange(0, 0)  # busy until we know the total
        self._worker = Worker(fn, kwargs)
        self._worker.item_found.connect(self.results.add_item)
        self._worker.progressed.connect(self._on_progress)
        self._worker.succeeded.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _quick_scan(self) -> None:
        text = self.source_combo.currentText().strip().strip('"')
        data = self.source_combo.currentData()
        path = None
        if data and os.path.isdir(str(data)):
            path = str(data)
        elif os.path.isdir(text):
            path = text
        if not path:
            QMessageBox.information(
                self, "Quick Scan",
                "Pick a folder first (Refresh drives, or use "
                "'Scan folder ...').")
            return
        cats = self._selected_categories()
        self._start(quick_scan, {"root": path, "categories": cats},
                    f"Quick scanning {path} ...")

    def _deep_scan(self) -> None:
        data = self.source_combo.currentData()
        text = self.source_combo.currentText().strip().strip('"')
        source = str(data) if data and os.path.exists(str(data)) else text
        if not source:
            QMessageBox.information(self, "Deep Scan",
                                    "Choose a drive or disk image first.")
            return
        if os.path.isdir(source):
            QMessageBox.information(
                self, "Deep Scan",
                "Deep scan works on drives / partitions / disk images, "
                "not folders.\nUse Quick Scan for folders.")
            return
        cats = self._selected_categories()
        self._start(deep_scan, {"source": source, "categories": cats},
                    f"Deep scanning {source} ...")

    def _trash_scan(self) -> None:
        cats = self._selected_categories()
        self._start(_trash_worker(cats), {},
                    f"Scanning {trash_mod.trash_location_label()} ...")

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
        self.stop_btn.setEnabled(running)
        self.quick_btn.setEnabled(not running)
        self.deep_btn.setEnabled(not running)
        self.trash_btn.setEnabled(not running)
        self.refresh_btn.setEnabled(not running)
        self.folder_btn.setEnabled(not running)
        self.image_btn.setEnabled(not running)
