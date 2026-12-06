"""
Stamp Album Creator
-------------------
An application designed to create and assemble custom stamp album pages from
database files and image assets.

Originally written in VBA (Excel) in the early 2000s, this application has been
modernized and re-engineered in Python 3 using PyQt6.

Author: Boris du Reau
Year: 2022-2026
"""

# Modules shared by the suite (StampOfficeCommon, in the parent folder of this program)
import os as _os
import sys as _sys
_SUITE_DIR = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _SUITE_DIR not in _sys.path:
    _sys.path.insert(0, _SUITE_DIR)
import sys
from pathlib import Path
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon
from MainWindow import Window
from SAAppPaths import get_images_dir, get_locale_dir
from AlbumFiles import get_autosave_dir
from StampOfficeCommon import ErrorHandler
from AppLanguage import get_language, install_qt_translator


def main():
    """Application entry point."""
    app = QApplication(sys.argv)
    # Unexpected errors: message + log + recovery copy instead of closing the program
    ErrorHandler.install("Stamp Album", get_locale_dir(), get_language,
                         log_dir=get_autosave_dir().parent)   # …/StampAlbum/error.log
    QApplication.setWindowIcon(QIcon(str(get_images_dir() / "stamp_book.png")))
    # Qt's own texts (OK, Cancel, Yes, No, file dialogs) in the interface language;
    # switched again when the language is changed in the configuration
    install_qt_translator(get_language())

    # Set standard Windows widget styling for a consistent desktop layout
    app.setStyle('Windows')

    # Initialize and display the main GUI window
    win = Window()
    ErrorHandler.set_window(win)
    win.show()

    # Album given on the command line (double-click on a .sta file once the
    # installer has associated the extension): opened after the recovery check
    albums = [arg for arg in sys.argv[1:] if arg.lower().endswith(".sta") and Path(arg).is_file()]
    if albums:
        QTimer.singleShot(0, lambda: win.loadAlbumFromPath(str(Path(albums[0]).resolve())))

    # Start the Qt event loop
    sys.exit(app.exec())


if __name__ == '__main__':
    main()