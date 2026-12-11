"""Application entry point (GUI)."""
from __future__ import annotations

import sys


def main() -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print("PySide6 is not installed. Run:\n"
              "    pip install -r requirements.txt",
              file=sys.stderr)
        return 1

    from .ui.main_window import MainWindow
    from . import __app_name__

    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setOrganizationName("DataRecovery")
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
