"""
Album Files
-----------
File-level helpers for Stamp Album projects (.sta), independent of the GUI:

  * write_album_file()   - safe save: the album is written to a temporary file
                           next to the target, the previous version is kept as
                           "<album>.sta.bak", then the temporary file replaces the
                           album. An interrupted or failed save never damages the
                           existing album.
  * autosave helpers     - location and naming of the automatic recovery copies.
  * recent albums        - the "Recent albums" list stored in stamp_album.cfg,
                           section [Recent].

Author: Boris du Reau
"""
import configparser
import gzip
import hashlib
import os
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from SAAppPaths import read_config_into, write_config

ALBUM_SUFFIX = ".sta"
BACKUP_SUFFIX = ".bak"
AUTOSAVE_SOURCE_TAG = "autosave_source"   # XML element holding the original album path
RECENT_SECTION = "Recent"
MAX_RECENT = 8
DEFAULT_AUTOSAVE_MINUTES = 5


# --------------------------------------------------------------------------
# Safe save + backup
# --------------------------------------------------------------------------
def normalize_album_path(path: str) -> str:
    """Return the path with exactly one '.sta' extension."""
    if not path:
        return path
    p = Path(path)
    if p.suffix.lower() != ALBUM_SUFFIX:
        p = p.with_name(p.name + ALBUM_SUFFIX)
    return str(p)


def backup_path(album_path: str) -> str:
    """'C:/albums/France.sta' -> 'C:/albums/France.sta.bak'."""
    return album_path + BACKUP_SUFFIX


def write_album_file(root: ET.Element, album_path: str, make_backup: bool = True) -> None:
    """Write the album XML as a gzip-compressed .sta file, safely.

    1. the XML is written to '<album>.sta.part' in the same folder;
    2. if an album already exists, it is copied to '<album>.sta.bak';
    3. the temporary file atomically replaces the album (os.replace).

    Raises OSError (disk full, read-only folder, file locked...) without touching
    the existing album; the temporary file is always removed.
    """
    tmp_path = album_path + ".part"
    try:
        with gzip.open(tmp_path, "wb") as f:
            ET.ElementTree(root).write(f)   # same encoding as earlier versions
        if make_backup and os.path.isfile(album_path):
            shutil.copy2(album_path, backup_path(album_path))
        os.replace(tmp_path, album_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


# --------------------------------------------------------------------------
# Autosave
# --------------------------------------------------------------------------
def get_autosave_dir() -> Path:
    """Per-user folder for recovery copies (never the application folder, which
    may be write-protected under C:\\Program Files)."""
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or Path.home())
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "StampAlbum" / "autosave"


def autosave_path_for(album_path: str) -> Path:
    """Recovery file used for an album ('' = album never saved)."""
    if album_path:
        digest = hashlib.sha1(os.path.abspath(album_path).lower().encode("utf-8")).hexdigest()[:10]
        name = f"{Path(album_path).stem}-{digest}{ALBUM_SUFFIX}"
    else:
        name = f"untitled{ALBUM_SUFFIX}"
    return get_autosave_dir() / name


def write_autosave(root: ET.Element, album_path: str) -> Path:
    """Write a recovery copy of the album; the original path is stored inside it."""
    target = autosave_path_for(album_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    source = ET.SubElement(root, AUTOSAVE_SOURCE_TAG)
    source.text = album_path or ""
    try:
        write_album_file(root, str(target), make_backup=False)
    finally:
        root.remove(source)
    return target


def remove_autosave(album_path: str) -> None:
    """Delete the recovery copy of an album (after a save, or a normal close)."""
    try:
        autosave_path_for(album_path).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def list_autosaves() -> list:
    """Recovery files left behind (the program did not close normally), newest first."""
    folder = get_autosave_dir()
    if not folder.is_dir():
        return []
    files = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() == ALBUM_SUFFIX]
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)


def read_autosave_source(autosave_file: Path) -> str:
    """Original album path stored in a recovery file ('' if never saved / unreadable)."""
    try:
        with gzip.open(autosave_file, "rb") as f:
            root = ET.parse(f).getroot()
        return root.findtext(AUTOSAVE_SOURCE_TAG, "") or ""
    except (OSError, ET.ParseError, EOFError):
        return ""


# --------------------------------------------------------------------------
# Recent albums
# --------------------------------------------------------------------------
def _read_cfg() -> configparser.RawConfigParser:
    return read_config_into(configparser.RawConfigParser())


def get_recent_albums() -> list:
    """Most recent first; entries are kept even if the file is missing (the
    menu shows them disabled, e.g. an album on an unplugged USB drive)."""
    parser = _read_cfg()
    if not parser.has_section(RECENT_SECTION):
        return []
    items = []
    for i in range(1, MAX_RECENT + 1):
        value = parser.get(RECENT_SECTION, f"file{i}", fallback="").strip()
        if value and value not in items:
            items.append(value)
    return items


def _write_recent(items: list) -> None:
    parser = _read_cfg()
    if parser.has_section(RECENT_SECTION):
        parser.remove_section(RECENT_SECTION)
    parser.add_section(RECENT_SECTION)
    for i, value in enumerate(items[:MAX_RECENT], start=1):
        parser.set(RECENT_SECTION, f"file{i}", value)
    try:
        write_config(parser)
    except OSError:
        pass   # read-only application folder: the list is simply not remembered


def add_recent_album(album_path: str) -> None:
    album_path = os.path.normpath(os.path.abspath(album_path))
    items = [p for p in get_recent_albums() if os.path.normcase(p) != os.path.normcase(album_path)]
    _write_recent([album_path] + items)


def remove_recent_album(album_path: str) -> None:
    items = [p for p in get_recent_albums() if os.path.normcase(p) != os.path.normcase(album_path)]
    _write_recent(items)


def clear_recent_albums() -> None:
    _write_recent([])
