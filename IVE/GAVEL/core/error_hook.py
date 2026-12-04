"""Keep the app open when a slot raises.

PyQt6 aborts the whole process when an exception escapes a slot and
``sys.excepthook`` is the default one. Installing this hook logs the error
and shows it in a dialog instead, so one bad click does not close the app.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from types import TracebackType

from PyQt6.QtWidgets import QApplication, QMessageBox

log = logging.getLogger("GAVEL")

ExceptHook = Callable[[type[BaseException], BaseException, TracebackType | None], None]


def _show_dialog(message: str) -> None:
    app = QApplication.instance()
    if app is None:
        return
    QMessageBox.critical(app.activeWindow(), "Unexpected error", message)


def build_error_hook(show: Callable[[str], None] = _show_dialog) -> ExceptHook:
    showing = False

    def hook(exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None) -> None:
        nonlocal showing
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        log.error("Unhandled error", exc_info=(exc_type, exc, tb))
        # An error raised while the dialog is open is logged but not stacked
        # on top of it.
        if showing:
            return
        showing = True
        try:
            show(
                f"Something went wrong: {exc_type.__name__}: {exc}\n\n"
                "The app is still running. The full error was written to the log."
            )
        except Exception:  # noqa: BLE001 - the hook itself must never raise
            log.exception("Could not show the error dialog")
        finally:
            showing = False

    return hook


def install_error_hook() -> None:
    sys.excepthook = build_error_hook()
