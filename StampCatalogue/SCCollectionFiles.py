"""
Collection Files
----------------
Where the personal collection (collections.db) is kept, and its backups.

The collection used to be stored in the Databases folder, next to the country
catalogues: it could be replaced when the catalogues were updated, it could not
be written when the program was installed in C:\\Program Files, and it had no
backup. It is now kept in the user folder of StampCatalogue:

    %LOCALAPPDATA%\\StampCatalogue\\collections.db             (Windows)
    %LOCALAPPDATA%\\StampCatalogue\\backups\\collections-<date>.db

  * at the first start of this version, Databases\\collections.db is copied
    there and the old file is renamed collections.db.moved (kept, not deleted);
  * a backup is made automatically once a day (the last 10 are kept);
  * the user can also save a copy anywhere, or restore a backup.

Author: Boris du Reau
"""
import shutil
import sqlite3
from datetime import date
from pathlib import Path

from StampOfficeCommon.ErrorHandler import user_data_dir

COLLECTION_FILE = "collections.db"
BACKUP_PREFIX = "collections-"
KEEP_BACKUPS = 10


def get_collection_dir() -> Path:
    return user_data_dir("StampCatalogue")


def get_backup_dir() -> Path:
    return get_collection_dir() / "backups"


def get_collection_path(legacy_dir: Path) -> Path:
    """collections.db in the user folder; moved there from legacy_dir (Databases) once."""
    target = get_collection_dir() / COLLECTION_FILE
    legacy = Path(legacy_dir) / COLLECTION_FILE
    if not target.exists() and legacy.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        copy_database(legacy, target)
        try:
            legacy.rename(legacy.with_name(COLLECTION_FILE + ".moved"))
        except OSError:
            pass   # read-only folder: the old file simply stays where it was
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def copy_database(source: Path, target: Path):
    """Consistent copy of an SQLite file (works even while it is open)."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{Path(source).as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def list_backups():
    """Backups, newest first."""
    folder = get_backup_dir()
    if not folder.is_dir():
        return []
    return sorted(folder.glob(BACKUP_PREFIX + "*.db"), reverse=True)


def daily_backup(manager) -> Path:
    """Back up the collection once a day (manager: CollectionManagerDB); keep the last ones."""
    target = get_backup_dir() / f"{BACKUP_PREFIX}{date.today():%Y-%m-%d}.db"
    if not target.exists():
        manager.backup_to(target)
    for old in list_backups()[KEEP_BACKUPS:]:
        try:
            old.unlink()
        except OSError:
            pass
    return target


def is_collection_file(path: Path) -> bool:
    """True if the file is a StampCatalogue collection database."""
    try:
        conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
        try:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            conn.close()
        return {"collections", "collection_items"} <= tables
    except sqlite3.Error:
        return False


def restore_backup(source: Path, target: Path):
    """Replace the collection by a backup (the current file is backed up first)."""
    target = Path(target)
    if target.exists():
        safety = get_backup_dir() / f"{BACKUP_PREFIX}before-restore-{date.today():%Y-%m-%d}.db"
        safety.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, safety)
    copy_database(source, target)
