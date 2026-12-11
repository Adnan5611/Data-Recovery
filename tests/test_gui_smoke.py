"""GUI smoke test - constructs the main window headlessly (offscreen Qt)."""
from __future__ import annotations

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "minimal")

try:
    import PySide6  # noqa: F401
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestGuiSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_main_window_constructs(self):
        from datarecovery.ui.main_window import MainWindow
        win = MainWindow()
        win.show()
        self.app.processEvents()
        self.assertIn("Data Recovery", win.windowTitle())
        # all three tabs exist
        tabs = win.findChildren(__import__("PySide6.QtWidgets",
                                            fromlist=["QTabWidget"]).QTabWidget)
        self.assertTrue(tabs)
        self.assertEqual(tabs[0].count(), 3)
        win.close()

    def test_results_widget_feed_and_filter(self):
        from datarecovery.core.models import FoundItem, KIND_FILE
        from datarecovery.ui.results import ResultsWidget
        w = ResultsWidget()
        w.begin_scan()
        for i in range(5):
            w.add_item(FoundItem(
                name=f"photo_{i}.jpg", ext="jpg", category="photo",
                size=1024, location="/tmp", source_kind=KIND_FILE,
                source_path="/tmp/photo.jpg"))
        w.finish_scan()
        self.app.processEvents()
        self.assertEqual(w.table.rowCount(), 5)
        self.assertEqual(len(w.items), 5)
        # filtering hides rows
        w.filter_edit.setText("photo_3")
        hidden = sum(1 for r in range(w.table.rowCount())
                     if w.table.isRowHidden(r))
        self.assertEqual(hidden, 4)
        w.filter_edit.setText("")
        hidden = sum(1 for r in range(w.table.rowCount())
                     if w.table.isRowHidden(r))
        self.assertEqual(hidden, 0)


if __name__ == "__main__":
    unittest.main()
