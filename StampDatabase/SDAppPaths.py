"""
App Paths Module
----------------
Point unique pour les chemins de l'application, la lecture de la
configuration et la liste des bases pays disponibles.

Compatible avec un exécutable PyInstaller/cx_Freeze (sys.frozen).

Author: Boris du Reau
"""
import configparser

from StampOfficeCommon import ConfigFile
import sys
from pathlib import Path

CONFIG_FILE_NAME = "StampDatabase.cfg"


def get_app_dir() -> Path:
    """
    Dossier racine de l'application.

    - En mode EXE (sys.frozen) : renvoie le dossier où se trouve l'exécutable.
    - En mode script Python (.py dans un sous-dossier comme StampAlbum/) :
      remonte au dossier parent s'il contient l'un des répertoires de ressources.
    """
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent

    script_dir = Path(__file__).resolve().parent
    parent_dir = script_dir.parent

    # Vérifie si l'un des dossiers principaux existe dans le répertoire parent
    if any((parent_dir / folder).exists() for folder in ["Databases", "Images", "Photos", "docs", "Help"]):
        return parent_dir

    return script_dir

def get_config_path() -> Path:
    """StampDatabase.cfg: application folder, or user settings folder if write-protected."""
    return ConfigFile.config_path(get_app_dir(), CONFIG_FILE_NAME, "StampDatabase")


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


# Earlier format ([CONF] section, "database type" key...) -> common format
LEGACY_KEYS = {
    ("CONF", "language"): "language",
    ("CONF", "database type"): "db_type",
    ("CONF", "db_type"): "db_type",
}


def read_config_into(parser: configparser.RawConfigParser, path: Path = None) -> configparser.RawConfigParser:
    """Load StampDatabase.cfg into parser, in the common format (see ConfigFile.py)."""
    return ConfigFile.read_into(parser, path or get_config_path(), LEGACY_KEYS)


def read_config() -> configparser.RawConfigParser:
    """Read StampDatabase.cfg (returns an empty [General] section if the file does not exist)."""
    return read_config_into(configparser.RawConfigParser())


def write_config(parser: configparser.RawConfigParser):
    """Write StampDatabase.cfg in the common format."""
    ConfigFile.write(parser, get_config_path())


def get_config_value(option: str, default: str = "") -> str:
    """Value of a setting of the [General] section, or the default value."""
    parser = read_config()
    if parser.has_option(ConfigFile.SECTION, option):
        return parser.get(ConfigFile.SECTION, option)
    return default


def get_db_type() -> str:
    """'sqlite' (par défaut) ou 'Access'."""
    return ConfigFile.normalize_db_type(get_config_value("db_type", "sqlite"))


def get_db_extension(db_type: str = None) -> str:
    """Extension des fichiers de base selon le moteur configuré."""
    db_type = db_type or get_db_type()
    return ".db" if db_type.lower() == "sqlite" else ".mdb"


def list_countries(db_type: str = None) -> list:
    """
    Liste triée des pays disponibles dans le dossier Databases/,
    en ne gardant que les fichiers du moteur configuré (.db ou .mdb).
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
