"""Background threads so scans never freeze the UI."""
from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QThread, Signal


class Worker(QThread):
    """Runs a core function (quick_scan/deep_scan/...) off the UI thread.

    The core function is called with on_item / on_progress / should_cancel
    keyword arguments wired to Qt signals.
    """
    progressed = Signal(object, object, str)   # done, total, message (None allowed)
    item_found = Signal(object)                # FoundItem
    succeeded = Signal(object)                 # return value of fn
    failed = Signal(str)

    def __init__(self, fn: Callable[..., Any], kwargs: dict | None = None,
                 parent=None):
        super().__init__(parent)
        self._fn = fn
        self._kwargs = dict(kwargs or {})
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    @property
    def stopped(self) -> bool:
        return self._stop

    def run(self) -> None:  # noqa: A003 - Qt naming
        try:
            kw = dict(self._kwargs)
            kw["on_item"] = self.item_found.emit
            kw["on_progress"] = self.progressed.emit
            kw["should_cancel"] = lambda: self._stop
            result = self._fn(**kw)
            if self._stop:
                self.failed.emit("Stopped by user.")
            else:
                self.succeeded.emit(result)
        except Exception as e:  # surface anything to the UI
            self.failed.emit(str(e) or e.__class__.__name__)
