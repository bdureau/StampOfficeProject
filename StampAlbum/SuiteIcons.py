"""
Suite icons
-----------
The icon set shared by every application of the StampOffice suite
(Images/icons, built by packaging/icons/make_icons.py). An identical copy of
this file is kept in each application folder, like ErrorHandler.py.

    from SuiteIcons import suite_icon
    action.setIcon(suite_icon("save", images_dir))

Each icon is drawn on the same 24 px grid; the 16, 24, 32 and 48 px files are
all given to Qt, which picks the sharpest one for the screen.

Author: Boris du Reau
Date: 2026-12-03
"""
from pathlib import Path

from PyQt6.QtCore import QSize
from PyQt6.QtGui import QIcon

SIZES = (16, 24, 32, 48)
TOOLBAR_SIZE = QSize(24, 24)
_cache = {}


def icons_dir(images_dir) -> Path:
    return Path(images_dir) / "icons"


def suite_icon(name: str, images_dir) -> QIcon:
    """Icon `name` of the suite set (an empty icon if it is missing)."""
    key = (name, str(images_dir))
    if key in _cache:
        return _cache[key]
    folder = icons_dir(images_dir)
    icon = QIcon()
    for size in SIZES:
        path = folder / f"{name}_{size}.png"
        if path.is_file():
            icon.addFile(str(path), QSize(size, size))
    if icon.isNull():
        svg = folder / f"{name}.svg"
        if svg.is_file():
            icon = QIcon(str(svg))
    _cache[key] = icon
    return icon
