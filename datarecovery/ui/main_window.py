"""Main application window."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QLabel, QMainWindow, QMessageBox, QTabWidget, QVBoxLayout,
    QWidget,
)

from .. import __app_name__, __version__
from .tab_android import AndroidTab
from .tab_computer import ComputerTab
from .tab_ios import IosTab


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{__app_name__}  v{__version__}")
        self.resize(1150, 760)

        tabs = QTabWidget()
        self.computer_tab = ComputerTab()
        self.android_tab = AndroidTab()
        self.ios_tab = IosTab()
        tabs.addTab(self.computer_tab, "Computer")
        tabs.addTab(self.android_tab, "Android")
        tabs.addTab(self.ios_tab, "iPhone / iOS")
        self.setCentralWidget(tabs)

        self._build_menu()
        self.statusBar().showMessage(
            "Ready - recover your own deleted data. Stop writing to a drive "
            "as soon as data is lost!")

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")

        quit_action = QAction("&Quit", self)
        quit_action.setShortcut(QKeySequence.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("&About", self)
        about_action.triggered.connect(self._about)
        help_menu.addAction(about_action)
        tips_action = QAction("&Recovery tips", self)
        tips_action.triggered.connect(self._tips)
        help_menu.addAction(tips_action)

    def _about(self) -> None:
        QMessageBox.about(
            self, f"About {__app_name__}",
            f"<b>{__app_name__} v{__version__}</b><br><br>"
            "Cross-platform recovery of deleted photos, videos, audio/music "
            "and documents from:<br>"
            "• <b>Computers</b> - quick scan, Recycle Bin/Trash, and raw "
            "deep scan (file carving)<br>"
            "• <b>Android</b> - mounted storage + ADB<br>"
            "• <b>iPhone/iOS</b> - iTunes / Finder backups<br><br>"
            "Use it only on devices and data you own or are authorized "
            "to recover.")

    def _tips(self) -> None:
        QMessageBox.information(
            self, "Recovery tips",
            "<b>For the best chance of recovery:</b><br>"
            "1. As soon as data is lost, <b>stop writing</b> to that "
            "drive/phone - every new file can overwrite deleted data.<br>"
            "2. Prefer recovering <b>to a different drive</b> than the one "
            "you are recovering from.<br>"
            "3. Run the app as <b>administrator / root</b> for deep scans of "
            "raw devices.<br>"
            "4. On Android, connect in <i>File transfer</i> mode; rooted "
            "phones allow deeper recovery.<br>"
            "5. On iPhone, make a backup first (Finder/iTunes) - this tool "
            "reads that backup.<br>"
            "6. Deep scan finds files by signature (no original names); "
            "Quick scan keeps original names.")


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setOrganizationName("DataRecovery")
    win = MainWindow()
    win.show()
    return app.exec()
