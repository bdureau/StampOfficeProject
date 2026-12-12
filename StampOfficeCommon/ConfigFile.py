"""
Config File
-----------
Common format of the configuration files of the suite (single copy, in
StampOfficeCommon):

  * INI text file, UTF-8, one file per application (stamp_album.cfg,
    StampDatabase.cfg, StampCatalogue.cfg, StampPhoto.cfg, AlbumConverter.cfg);
  * settings in the [General] section, keys in lower case with underscores
    (language, db_type, paper_format...), other sections only for lists
    ([Recent], [Resolutions]);
  * shared values written the same way everywhere: language = fr | en,
    db_type = sqlite | access;
  * the file is kept in the application folder; when that folder is
    write-protected (C:\\Program Files...), it is kept in the user's settings
    folder (%LOCALAPPDATA%\\<application> on Windows), like StampPhoto and
    AlbumConverter already did.

Files written by earlier versions ([CONF] section, keys with spaces, "Access",
"SQLite"...) are read transparently and rewritten in this format at the next save.

Settings shared by the whole suite (SHARED_KEYS: language, db_type) are kept in
StampOffice.cfg, in the folder of the suite (next to Databases, Photos...; in
the user's settings folder when that folder is write-protected):

  * read_into() puts the shared values over those of the application file,
    so every application uses the same language and the same database type;
  * write() saves into StampOffice.cfg the shared values that the application
    has changed (a value merely read at start-up never overwrites a change
    made meanwhile by another application);
  * the first application started after the update creates StampOffice.cfg
    with its own values.

Author: Boris du Reau
"""
import configparser
import os
import shutil
import sys
from pathlib import Path

SECTION = "General"
ENCODINGS = ("utf-8", "cp1252")   # cp1252: files written by the oldest versions
SUITE_FILE = "StampOffice.cfg"
SHARED_KEYS = ("language", "db_type")


def access_supported() -> bool:
    """Microsoft Access databases (.mdb / .accdb) need the Microsoft Access ODBC
    driver, which only exists on Windows: on macOS and Linux only SQLite is offered."""
    return sys.platform.startswith("win")


def normalize_db_type(value) -> str:
    """'Access', 'MS Access', 'access' -> 'access'; anything else -> 'sqlite'.
    Always 'sqlite' on macOS / Linux (a config file copied from Windows may say Access)."""
    if not access_supported():
        return "sqlite"
    return "access" if "access" in str(value or "").lower() else "sqlite"


def normalize_language(value, default="fr") -> str:
    value = str(value or "").strip().lower()[:2]
    return value if value else default


def user_config_dir(app_name: str) -> Path:
    from PyQt6.QtCore import QStandardPaths
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericConfigLocation)
    return Path(base) / app_name


def _writable(path: Path) -> bool:
    return os.access(str(path if path.exists() else path.parent), os.W_OK)


def config_path(app_dir: Path, filename: str, app_name: str) -> Path:
    """Where the configuration file of an application is read and written."""
    path = Path(app_dir) / filename
    try:
        user_path = user_config_dir(app_name) / filename
    except Exception:   # noqa: BLE001 - Qt not available: application folder only
        return path
    if user_path.exists():
        return user_path               # an earlier fallback copy is the current one
    if _writable(path):
        return path
    user_path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():                  # start from the settings shipped with the program
        try:
            shutil.copy2(path, user_path)
        except OSError:
            pass
    return user_path


def read_into(parser: configparser.RawConfigParser, path: Path,
              legacy_keys: dict = None, legacy_sections: dict = None):
    """Read the file into parser and convert an earlier format in memory.

    legacy_keys: {(old section, old key): new key in [General]}
    legacy_sections: {old section: new section} for list sections ([RECENT] -> [Recent])
    """
    path = Path(path)
    if path.exists():
        for encoding in ENCODINGS:
            try:
                with open(path, "r", encoding=encoding) as f:
                    parser.read_file(f, source=str(path))
                break
            except UnicodeDecodeError:
                parser.clear()
        else:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                parser.read_file(f, source=str(path))
    migrate(parser, legacy_keys or {}, legacy_sections or {})
    apply_shared(parser)
    return parser


# ----------------------------------------------------------------------------
# Settings shared by the suite (StampOffice.cfg)
# ----------------------------------------------------------------------------
def suite_dir() -> Path:
    """Folder of the suite: the one that holds Databases, Photos, Images..."""
    import sys
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        for candidate in (exe_dir.parent, exe_dir):
            if any((candidate / d).is_dir() for d in ("Databases", "Photos", "Images")):
                return candidate
        return exe_dir
    return Path(__file__).resolve().parent.parent


def suite_config_path() -> Path:
    return config_path(suite_dir(), SUITE_FILE, "StampOffice")


def _read_plain(path: Path) -> configparser.RawConfigParser:
    parser = configparser.RawConfigParser()
    if path.exists():
        for encoding in ENCODINGS:
            try:
                with open(path, "r", encoding=encoding) as f:
                    parser.read_file(f, source=str(path))
                break
            except (UnicodeDecodeError, configparser.Error):
                parser = configparser.RawConfigParser()
    return parser


def read_shared() -> dict:
    """{key: value} of StampOffice.cfg (normalised); {} when the file does not exist."""
    try:
        parser = _read_plain(suite_config_path())
    except Exception:   # noqa: BLE001 - unreadable: no shared values
        return {}
    values = {}
    for key in SHARED_KEYS:
        if parser.has_option(SECTION, key):
            value = parser.get(SECTION, key)
            values[key] = normalize_db_type(value) if key == "db_type" else normalize_language(value)
    return values


def write_shared(values: dict):
    """Change shared values in StampOffice.cfg (other keys of the file are kept)."""
    values = {k: v for k, v in values.items() if k in SHARED_KEYS and v not in (None, "")}
    if not values:
        return
    try:
        path = suite_config_path()
        parser = _read_plain(path)
        if not parser.has_section(SECTION):
            parser.add_section(SECTION)
        changed = False
        for key, value in values.items():
            value = normalize_db_type(value) if key == "db_type" else normalize_language(value)
            if not parser.has_option(SECTION, key) or parser.get(SECTION, key) != value:
                parser.set(SECTION, key, value)
                changed = True
        if changed:
            _write_parser(parser, path)
    except OSError:
        pass


def apply_shared(parser):
    """Shared values over those of the application; remembered to know, at the next
    write(), which ones the application changed."""
    shared = read_shared()
    if not shared:
        # First application started after the update: its values become the shared ones
        write_shared({k: parser.get(SECTION, k) for k in SHARED_KEYS if parser.has_option(SECTION, k)})
        shared = read_shared()
    for key, value in shared.items():
        parser.set(SECTION, key, value)
    parser._stampoffice_shared = dict(shared)


def migrate(parser, legacy_keys: dict, legacy_sections: dict):
    """Earlier format -> common format (in memory). Returns True if something changed."""
    changed = False
    if not parser.has_section(SECTION):
        parser.add_section(SECTION)
    for (old_section, old_key), new_key in legacy_keys.items():
        if parser.has_option(old_section, old_key):
            if not parser.has_option(SECTION, new_key):
                parser.set(SECTION, new_key, parser.get(old_section, old_key))
            if (old_section, old_key) != (SECTION, new_key):
                parser.remove_option(old_section, old_key)
            changed = True
    for old_section, new_section in legacy_sections.items():
        if parser.has_section(old_section) and old_section != new_section:
            if not parser.has_section(new_section):
                parser.add_section(new_section)
                for key, value in parser.items(old_section):
                    parser.set(new_section, key, value)
            parser.remove_section(old_section)
            changed = True
    # Empty legacy sections left after the conversion
    for section in [s for s in parser.sections() if s != SECTION and not parser.items(s)]:
        if any(section == old for old, _key in legacy_keys):
            parser.remove_section(section)
    # Shared values written the same way in every application
    if parser.has_option(SECTION, "db_type"):
        parser.set(SECTION, "db_type", normalize_db_type(parser.get(SECTION, "db_type")))
    if parser.has_option(SECTION, "language"):
        parser.set(SECTION, "language", normalize_language(parser.get(SECTION, "language")))
    return changed


def write(parser, path: Path):
    """Write the file in the common format (UTF-8), and the shared values that the
    application changed into StampOffice.cfg."""
    if parser.has_section(SECTION) and getattr(parser, "_stampoffice_shared", None) is None:
        # Settings never read (first start, default values): the shared values win,
        # the application only fills those that StampOffice.cfg does not have yet
        current = read_shared()
        write_shared({k: parser.get(SECTION, k) for k in SHARED_KEYS
                      if parser.has_option(SECTION, k) and k not in current})
        apply_shared(parser)
    _write_parser(parser, path)
    if parser.has_section(SECTION):
        read_at_start = getattr(parser, "_stampoffice_shared", None)
        current = read_shared()
        changes = {}
        for key in SHARED_KEYS:
            if not parser.has_option(SECTION, key):
                continue
            value = parser.get(SECTION, key)
            if read_at_start is None:
                if key not in current:          # never read: only fills a missing value
                    changes[key] = value
            elif value != read_at_start.get(key):
                changes[key] = value
        write_shared(changes)
        if read_at_start is not None:
            read_at_start.update(changes)


def _write_parser(parser, path: Path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        parser.write(f)
    os.replace(tmp, path)
