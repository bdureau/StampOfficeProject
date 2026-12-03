"""
Config File
-----------
Common format of the configuration files of the suite (the same file is present
in each application folder that needs it):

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

Author: Boris du Reau
"""
import configparser
import os
import shutil
from pathlib import Path

SECTION = "General"
ENCODINGS = ("utf-8", "cp1252")   # cp1252: files written by the oldest versions


def normalize_db_type(value) -> str:
    """'Access', 'MS Access', 'access' -> 'access'; anything else -> 'sqlite'."""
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
    return parser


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
    """Write the file in the common format (UTF-8)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        parser.write(f)
    os.replace(tmp, path)
