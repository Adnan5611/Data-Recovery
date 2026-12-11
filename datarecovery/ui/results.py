"""Shared results table with preview pane and recover button."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QFileDialog,
)

from ..core.carve import quick_preview_bytes
from ..core.models import (
    CATEGORY_LABELS, FoundItem, KIND_ADB, human_size,
)
from ..core.recovery import RecoveryResult, recover_items
from .workers import Worker

_PREVIEW_CAP = 16 * 1024 * 1024


class ResultsWidget(QWidget):
    """Table of found files + live preview + recover-to-folder action."""

    scan_state_changed = Signal(bool)   # True while a scan feeds us

    def __init__(self, recover_title: str = "Recover Selected ...",
                 parent=None):
        super().__init__(parent)
        self._pending: list[FoundItem] = []
        self._recover_worker: Worker | None = None
        self._recover_title = recover_title

        # --- top bar: filter ---
        top = QHBoxLayout()
        top.addWidget(QLabel("Filter:"))
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("file name or location ...")
        self.filter_edit.textChanged.connect(self._apply_filter)
        top.addWidget(self.filter_edit, 1)
        self.count_label = QLabel("0 files")
        top.addWidget(self.count_label)

        # --- table ---
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["", "Name", "Type", "Size", "Where", "Status"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.Stretch)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        hdr.setSectionsClickable(True)
        self.table.itemSelectionChanged.connect(self._preview_current)
        self.table.itemChanged.connect(self._count_checked)

        # header checkbox = select all
        self._select_all_cb = QTableWidgetItem()
        self._select_all_cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        self._select_all_cb.setCheckState(Qt.Unchecked)
        self._select_all_cb.setToolTip("Select / deselect all")
        self.table.setHorizontalHeaderItem(0, self._select_all_cb)

        # --- preview ---
        self.preview = QLabel("Select a file to preview it here.")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setWordWrap(True)
        self.preview.setMinimumWidth(240)
        self.preview.setStyleSheet("QLabel { color: #555; padding: 8px; }")

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.table)
        split.addWidget(self.preview)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)

        # --- bottom bar ---
        bottom = QHBoxLayout()
        self.select_btn = QPushButton("Select all")
        self.clear_sel_btn = QPushButton("Clear selection")
        self.recover_btn = QPushButton(self._recover_title)
        self.recover_btn.setStyleSheet("font-weight: bold;")
        self.select_btn.clicked.connect(lambda: self._set_all_checks(True))
        self.clear_sel_btn.clicked.connect(lambda: self._set_all_checks(False))
        self.recover_btn.clicked.connect(self._recover)
        bottom.addWidget(self.select_btn)
        bottom.addWidget(self.clear_sel_btn)
        bottom.addStretch(1)
        bottom.addWidget(self.recover_btn)

        # real layout
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        top_widget = QWidget()
        top_widget.setLayout(top)
        root.addWidget(top_widget)
        root.addWidget(split, 1)
        root.addLayout(bottom)

        # progress ticker for batched inserts
        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(200)
        self._flush_timer.timeout.connect(self._flush)
        self._items: list[FoundItem] = []

    # ------------------------------------------------------------------ #
    # feeding results
    # ------------------------------------------------------------------ #
    def begin_scan(self) -> None:
        self.clear()
        self._flush_timer.start()
        self.scan_state_changed.emit(True)

    def add_item(self, item: FoundItem) -> None:
        self._pending.append(item)
        if len(self._pending) >= 400:
            self._flush()

    def finish_scan(self) -> None:
        self._flush()
        self._flush_timer.stop()
        self.scan_state_changed.emit(False)

    def clear(self) -> None:
        self._pending.clear()
        self._items.clear()
        self.table.setRowCount(0)
        self.preview.setText("Select a file to preview it here.")
        self.preview.setPixmap(QPixmap())
        self.count_label.setText("0 files")
        self._select_all_cb.setCheckState(Qt.Unchecked)

    def set_items(self, items: list[FoundItem]) -> None:
        """Replace everything at once (used for small result sets)."""
        self.clear()
        self._pending.extend(items)
        self.finish_scan()

    @property
    def items(self) -> list[FoundItem]:
        return list(self._items)

    def _flush(self) -> None:
        if not self._pending:
            return
        batch, self._pending = self._pending, []
        sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.setUpdatesEnabled(False)
        row = self.table.rowCount()
        for item in batch:
            self._items.append(item)
            self.table.insertRow(row)

            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            cb.setCheckState(Qt.Unchecked)
            self.table.setItem(row, 0, cb)

            name = QTableWidgetItem(item.name)
            name.setData(Qt.UserRole, item)
            self.table.setItem(row, 1, name)

            self.table.setItem(row, 2, QTableWidgetItem(
                CATEGORY_LABELS.get(item.category, item.category)))
            self.table.setItem(row, 3, QTableWidgetItem(item.size_display))
            where = item.location
            if item.original_path:
                where = f"{where}  (was: {item.original_path})"
            self.table.setItem(row, 4, QTableWidgetItem(where))
            self.table.setItem(row, 5, QTableWidgetItem(item.status))
            row += 1
        self.table.setUpdatesEnabled(True)
        self.table.setSortingEnabled(sorting)
        self._update_count()

    def _update_count(self) -> None:
        counts: dict[str, int] = {}
        for it in self._items:
            counts[it.category] = counts.get(it.category, 0) + 1
        bits = [f"{n} {CATEGORY_LABELS.get(c, c).lower()}"
                for c, n in sorted(counts.items())]
        total = len(self._items)
        self.count_label.setText(
            f"{total} file(s)" + (": " + ", ".join(bits) if bits else ""))

    # ------------------------------------------------------------------ #
    # filtering / selection
    # ------------------------------------------------------------------ #
    def _apply_filter(self, text: str) -> None:
        needle = text.strip().casefold()
        for row in range(self.table.rowCount()):
            if not needle:
                self.table.setRowHidden(row, False)
                continue
            name_item = self.table.item(row, 1)
            where_item = self.table.item(row, 4)
            hay = ""
            if name_item:
                hay += (name_item.text() or "").casefold()
            if where_item:
                hay += " " + (where_item.text() or "").casefold()
            self.table.setRowHidden(row, needle not in hay)

    def _set_all_checks(self, checked: bool) -> None:
        state = Qt.Checked if checked else Qt.Unchecked
        for row in range(self.table.rowCount()):
            it = self.table.item(row, 0)
            if it is not None:
                it.setCheckState(state)

    def _count_checked(self, _item) -> None:
        pass  # hook kept for future status display

    def checked_items(self) -> list[FoundItem]:
        out = []
        for row in range(self.table.rowCount()):
            cb = self.table.item(row, 0)
            name = self.table.item(row, 1)
            if cb is not None and cb.checkState() == Qt.Checked and name:
                item = name.data(Qt.UserRole)
                if item is not None:
                    out.append(item)
        return out

    def all_visible_items(self) -> list[FoundItem]:
        out = []
        for row in range(self.table.rowCount()):
            if self.table.isRowHidden(row):
                continue
            name = self.table.item(row, 1)
            if name:
                item = name.data(Qt.UserRole)
                if item is not None:
                    out.append(item)
        return out

    # ------------------------------------------------------------------ #
    # preview
    # ------------------------------------------------------------------ #
    def _preview_current(self) -> None:
        name = self.table.currentItem()
        if name is None or name.column() != 1:
            # allow clicking anywhere in the row
            row = self.table.currentRow()
            if row < 0:
                return
            name = self.table.item(row, 1)
        if name is None:
            return
        item = name.data(Qt.UserRole)
        if item is None:
            return

        info = (f"<b>{item.name}</b><br>"
                f"Type: {CATEGORY_LABELS.get(item.category, item.category)}<br>"
                f"Size: {human_size(item.size)}<br>"
                f"Status: {item.status}<br>"
                f"Where: {item.location}")
        if item.original_path:
            info += f"<br>Original path: {item.original_path}"
        if item.source_kind == KIND_ADB:
            info += "<br><i>Preview unavailable for ADB files "
            info += "(recover first).</i>"
            self.preview.setText(info)
            self.preview.setPixmap(QPixmap())
            return

        data = quick_preview_bytes(item, _PREVIEW_CAP)
        if data:
            img = QImage()
            if img.loadFromData(data):
                pix = QPixmap.fromImage(img)
                w = max(self.preview.width() - 16, 120)
                h = max(self.preview.height() - 16, 120)
                scaled = pix.scaled(w, h, Qt.KeepAspectRatio,
                                    Qt.SmoothTransformation)
                self.preview.setPixmap(scaled)
                self.preview.setText("")
                return
        self.preview.setPixmap(QPixmap())
        self.preview.setText(info + "<br><i>No image preview.</i>")

    # ------------------------------------------------------------------ #
    # recovery
    # ------------------------------------------------------------------ #
    def _recover(self) -> None:
        selected = self.checked_items()
        if selected:
            use = selected
        else:
            use = self.all_visible_items()
        if not use:
            QMessageBox.information(self, "Recover",
                                    "No files to recover - run a scan first.")
            return
        out_dir = QFileDialog.getExistingDirectory(
            self, "Choose a folder to save the recovered files to:")
        if not out_dir:
            return

        # never write into the source we are recovering from
        for it in use:
            src_dir = os.path.dirname(it.source_path) if it.source_path else ""
            if src_dir and os.path.abspath(out_dir) == os.path.abspath(src_dir):
                QMessageBox.warning(
                    self, "Recover",
                    "Please choose a different folder - recovering into the "
                    "same folder can overwrite data.")
                return

        self.recover_btn.setEnabled(False)
        self.recover_btn.setText("Recovering ...")

        def job(on_item, on_progress, should_cancel):
            return recover_items(use, out_dir, on_progress=on_progress,
                                 should_cancel=should_cancel)

        self._recover_worker = Worker(job)
        self._recover_worker.succeeded.connect(
            lambda res: self._recover_done(res, out_dir))
        self._recover_worker.failed.connect(
            lambda msg: self._recover_failed(msg))
        self._recover_worker.start()

    def _recover_done(self, res: RecoveryResult, out_dir: str) -> None:
        self.recover_btn.setEnabled(True)
        self.recover_btn.setText(self._recover_title)
        msg = f"Recovered {res.ok} file(s) to:\n{out_dir}"
        if res.failed:
            msg += f"\n\n{res.failed} file(s) failed."
            if res.errors:
                msg += "\n" + "\n".join(res.errors[:8])
        QMessageBox.information(self, "Recovery finished", msg)

    def _recover_failed(self, msg: str) -> None:
        self.recover_btn.setEnabled(True)
        self.recover_btn.setText(self._recover_title)
        QMessageBox.warning(self, "Recovery failed", msg)
