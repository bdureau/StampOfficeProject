"""
App Paths Module
----------------
Single place for the application paths (root folder, databases, photos,
images, help, translations), for reading the configuration file and for
listing the available country databases.

Works both from the Python sources and from an executable built with
PyInstaller/cx_Freeze (sys.frozen).

Author: Boris du Reau
Date: 2026-10-31
"""
import configparser

from StampOfficeCommon import ConfigFile
import sys
from pathlib import Path

CONFIG_FILE_NAME = "StampCatalogue.cfg"

# Folders whose presence identifies the application root folder
_RESOURCE_FOLDERS = ["Databases", "Images", "Photos", "docs", "Help", "locale"]


def get_app_dir() -> Path:
    """
    Root folder of the application.

    - Executable (sys.frozen): the folder that contains the executable.
    - Python script (.py in a sub-folder such as StampCatalogue/): the parent
      folder when it contains one of the resource folders, otherwise the
      script folder.
    """
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent

    script_dir = Path(__file__).resolve().parent
    parent_dir = script_dir.parent

    # Go up one level if one of the main resource folders lives there
    if any((parent_dir / folder).exists() for folder in _RESOURCE_FOLDERS):
        return parent_dir

    return script_dir


def get_config_path() -> Path:
    """StampCatalogue.cfg: application folder, or user settings folder if write-protected."""
    return ConfigFile.config_path(get_app_dir(), CONFIG_FILE_NAME, "StampCatalogue")


def get_db_dir() -> Path:
    return get_app_dir() / "Databases"


def get_photos_dir() -> Path:
    return get_app_dir() / "Photos"


def get_images_dir() -> Path:
    return get_app_dir() / "Images"


def get_help_dir() -> Path:
    return get_app_dir() / "Help"


def get_locale_dir() -> Path:
    """Folder of the gettext catalogues (locale/<lang>/LC_MESSAGES/StampCatalogue.mo).

    Looked up in the application root folder first, then next to the sources,
    then in the current folder (previous behaviour)."""
    for candidate in (get_app_dir() / "locale", Path(__file__).resolve().parent / "locale"):
        if candidate.is_dir():
            return candidate
    return Path("locale")


# Earlier format ([CONF] section, "database type" key...) -> common format
LEGACY_KEYS = {
    ("CONF", "language"): "language",
    ("CONF", "database type"): "db_type",
    ("CONF", "db_type"): "db_type",
}


def read_config_into(parser: configparser.RawConfigParser, path: Path = None) -> configparser.RawConfigParser:
    """Load StampCatalogue.cfg into parser, in the common format (see ConfigFile.py)."""
    return ConfigFile.read_into(parser, path or get_config_path(), LEGACY_KEYS)


def read_config() -> configparser.RawConfigParser:
    """Read StampCatalogue.cfg (returns an empty [General] section if the file does not exist)."""
    return read_config_into(configparser.RawConfigParser())


def write_config(parser: configparser.RawConfigParser):
    """Write StampCatalogue.cfg in the common format."""
    ConfigFile.write(parser, get_config_path())


def get_config_value(option: str, default: str = "") -> str:
    """Value of a setting of the [General] section, or the default value."""
    parser = read_config()
    if parser.has_option(ConfigFile.SECTION, option):
        return parser.get(ConfigFile.SECTION, option)
    return default
