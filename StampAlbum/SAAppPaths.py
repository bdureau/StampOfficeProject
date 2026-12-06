"""
App Paths Module
----------------
Single entry point for application file paths, configuration loading,
and listing available country database files.

Compatible with PyInstaller/cx_Freeze frozen executables (sys.frozen).

Author: Boris du Reau
"""
import configparser

from StampOfficeCommon import ConfigFile
import sys
from pathlib import Path

CONFIG_FILE_NAME = "stamp_album.cfg"


def get_app_dir() -> Path:
    """
        Root application directory.

        - In frozen executable mode (sys.frozen): returns the directory containing the binary.
        - In Python script mode (.py in a subfolder like StampAlbum/):
          traverses up to the parent directory if it contains any of the resource folders.
    """
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent

    script_dir = Path(__file__).resolve().parent
    parent_dir = script_dir.parent

    # Check if any of the primary resource folders exist in the parent directory
    if any((parent_dir / folder).exists() for folder in ["Databases", "Images", "Photos", "docs", "Help"]):
        return parent_dir

    return script_dir

def get_config_path() -> Path:
    """stamp_album.cfg: application folder, or user settings folder if write-protected."""
    return ConfigFile.config_path(get_app_dir(), CONFIG_FILE_NAME, "StampAlbum")


def get_db_dir() -> Path:
    return get_app_dir() / "Databases"


def get_photos_dir() -> Path:
    return get_app_dir() / "Photos"


def get_images_dir() -> Path:
    return get_app_dir() / "Images"


def get_help_dir() -> Path:
    return get_app_dir() / "Help"


def get_locale_dir() -> Path:
    """Folder holding the gettext catalogues (locale/<lang>/LC_MESSAGES/*.mo).

    Resolved from the application folder, never from the current working
    directory, so translations load whatever folder the program is started from.
    """
    for candidate in (get_app_dir() / "locale", Path(__file__).resolve().parent / "locale"):
        if candidate.is_dir():
            return candidate
    return get_app_dir() / "locale"


# Earlier format of stamp_album.cfg ([CONF] section, keys with spaces) -> common format
LEGACY_KEYS = {("CONF", old): new for old, new in {
    "language": "language",
    "database type": "db_type",
    "copyright": "copyright",
    "paper format": "paper_format",
    "default country": "default_country",
    "type encadrement": "border_style",
    "default font": "default_font",
    "margin size": "margin_size",
    "margin position": "margin_position",
    "autosave minutes": "autosave_minutes",
}.items()}
LEGACY_SECTIONS = {"RECENT": "Recent"}
# Old option names still accepted by get_config_value()
_OPTION_ALIASES = {old: new for (_section, old), new in LEGACY_KEYS.items()}


def read_config_into(parser: configparser.RawConfigParser, path: Path = None) -> configparser.RawConfigParser:
    """Load stamp_album.cfg into parser, in the common format (see ConfigFile.py);
    files of earlier versions (UTF-8 or cp1252, [CONF] section) are converted in memory."""
    return ConfigFile.read_into(parser, path or get_config_path(), LEGACY_KEYS, LEGACY_SECTIONS)


def read_config() -> configparser.RawConfigParser:
    """Read stamp_album.cfg (returns an empty parser if file does not exist)."""
    return read_config_into(configparser.RawConfigParser())


def write_config(parser: configparser.RawConfigParser):
    """Write stamp_album.cfg in the common format."""
    ConfigFile.write(parser, get_config_path())


def get_config_value(option: str, default: str = "") -> str:
    """Value of a setting of the [General] section (old option names are accepted)."""
    option = _OPTION_ALIASES.get(option, option)
    parser = read_config()
    if parser.has_option(ConfigFile.SECTION, option):
        return parser.get(ConfigFile.SECTION, option)
    return default


def get_db_type() -> str:
    """'sqlite' (default) or 'access'."""
    return ConfigFile.normalize_db_type(get_config_value("db_type", "sqlite"))


def get_db_extension(db_type: str = None) -> str:
    """Return database file extension based on configured engine."""
    db_type = db_type or get_db_type()
    return ".db" if db_type.lower() == "sqlite" else ".mdb"


def list_countries(db_type: str = None) -> list:
    """
        Sorted list of available country databases found in the Databases/ directory,
        filtering only files matching the configured engine (.db or .mdb).
    """
    db_dir = get_db_dir()
    if not db_dir.is_dir():
        return []

    ext = get_db_extension(db_type)
    countries = [
        f.stem for f in db_dir.iterdir()
        if f.is_file() and f.suffix.lower() == ext and f.stem.lower() != "master"
    ]
    return sorted(countries, key=str.lower)
