"""
Error Handler
-------------
Global handler for unexpected Python errors, shared by all the applications of
the suite (the same file is present in each application folder).

Without it, PyQt6 stops the whole program (qFatal) as soon as an exception is
not caught inside a menu action or a button: the user loses the unsaved work and
never sees why. With it:

  * the error and its traceback are appended to error.log in the user folder
    of the application (%LOCALAPPDATA%\\<application> on Windows);
  * an emergency recovery copy is written when the main window offers one
    (Stamp Album: autosaveAlbum);
  * a message explains what happened, with the details on demand;
  * the program keeps running.

Usage, right after creating the QApplication:
    ErrorHandler.install("StampDatabase", locale_dir, get_language)
    ...
    ErrorHandler.set_window(main_window)

Author: Boris du Reau
"""
import gettext
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

_state = {"installed": False, "busy": False, "window": None, "app_name": "StampOffice",
          "log_dir": None, "locale_dir": None, "get_language": None}


def user_data_dir(app_name: str) -> Path:
    """Per-user folder of an application (writable, unlike C:\\Program Files)."""
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or Path.home())
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / app_name


def get_log_path() -> Path:
    log_dir = _state["log_dir"] or user_data_dir(_state["app_name"])
    return Path(log_dir) / "error.log"


def _(message: str) -> str:
    """Messages of the handler, in the current language of the application."""
    try:
        lang = _state["get_language"]() if _state["get_language"] else "fr"
        locale_dir = str(_state["locale_dir"]) if _state["locale_dir"] else None
        return gettext.translation("ErrorHandler", localedir=locale_dir, languages=[lang],
                                   fallback=True).gettext(message)
    except Exception:   # noqa: BLE001 - never fail while reporting an error
        return message


def _write_log(text: str):
    try:
        path = get_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"===== {datetime.now():%Y-%m-%d %H:%M:%S} - {_state['app_name']} =====\n{text}\n")
        return path
    except OSError:
        return None


def _excepthook(exc_type, exc_value, exc_tb):
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    details = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    try:
        sys.__stderr__.write(details)
    except (AttributeError, OSError):
        pass   # no console in the compiled (windowed) program
    log_path = _write_log(details)

    if _state["busy"]:      # an error while reporting an error: log only
        return
    _state["busy"] = True
    try:
        # Emergency recovery copy when the main window offers one
        recovery_saved = False
        window = _state["window"]
        if window is not None and hasattr(window, "autosaveAlbum"):
            try:
                if window.is_modified():
                    window.autosaveAlbum()
                    recovery_saved = True
            except Exception:   # noqa: BLE001 - the document itself may be the problem
                recovery_saved = False

        from PyQt6.QtWidgets import QApplication, QMessageBox
        if QApplication.instance() is None:
            return
        lines = [_("An unexpected error occurred. The program keeps running, "
                   "but it is safer to save your work and restart it."),
                 "", f"{exc_type.__name__}: {exc_value}"]
        if recovery_saved:
            lines += ["", _("A recovery copy of the album has been saved.")]
        if log_path is not None:
            lines += ["", _("Details were written to:") + f"\n{log_path}"]
        box = QMessageBox(window if window is not None else None)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(_("Unexpected error"))
        box.setText("\n".join(lines))
        box.setDetailedText(details)
        box.exec()
    except Exception:   # noqa: BLE001 - never raise from the error handler
        pass
    finally:
        _state["busy"] = False


def install(app_name: str, locale_dir=None, get_language=None, log_dir=None, window=None):
    """Install the handler (call once, after the QApplication is created).

    locale_dir / get_language: where the 'ErrorHandler' catalogue is and how to
    know the current language (the message follows live language changes).
    log_dir: folder of error.log (default: the user folder of the application).
    """
    _state.update(app_name=app_name, locale_dir=locale_dir, get_language=get_language,
                  log_dir=log_dir)
    if window is not None:
        _state["window"] = window
    if not _state["installed"]:
        sys.excepthook = _excepthook
        _state["installed"] = True


def set_window(window):
    """Main window used for the emergency recovery copy and as dialog parent."""
    _state["window"] = window
