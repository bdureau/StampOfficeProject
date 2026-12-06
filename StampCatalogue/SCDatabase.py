"""
Database Access Module
----------------------
Manages the central database of user collections (collections.db, in the user
folder) and reads the country catalogue databases (SQLite, or Microsoft Access
when this database type is chosen in the settings).

The status and the condition of a stamp are stored as language-neutral codes
('owned', 'mnh'...), and translated only when they are displayed. Albums
recorded by earlier versions, which stored the translated text of the moment
('Possédé', 'Owned'...), are converted to these codes when the database is
opened, so the collection stays correct whatever the language chosen.

Author: Boris du Reau
Date: 2026-10-31
"""

import re
import sqlite3
from functools import lru_cache
from pathlib import Path

from SCAppLanguage import _, translations_in_all_languages

# ----------------------------------------------------------------------------
# Status and condition codes (stored in collection_items) and their labels.
# The labels are English gettext message ids, translated when displayed.
# ----------------------------------------------------------------------------
STATUS_NOT_OWNED = "not_owned"
STATUS_OWNED = "owned"
STATUS_WANTED = "wanted"
STATUS_ORDERED = "ordered"
STATUS_MISSING = "missing"          # not stored: stamp absent from the collection

STATUS_LABELS = [
    (STATUS_NOT_OWNED, "Not Owned"),
    (STATUS_OWNED, "Owned"),
    (STATUS_WANTED, "Manco (Wanted)"),
    (STATUS_ORDERED, "Ordered"),
]
CONDITION_LABELS = [
    ("mnh", "Mint Never Hinged (** MNH)"),
    ("mh", "Mint Hinged (* MH)"),
    ("used", "Used (Cancelled)"),
    ("cover", "On Cover"),
]
_ALL_STATUS_LABELS = dict(STATUS_LABELS + [(STATUS_MISSING, "Missing")])
_ALL_CONDITION_LABELS = dict(CONDITION_LABELS)


def status_label(code: str) -> str:
    """Text shown for a status code, in the current language."""
    msgid = _ALL_STATUS_LABELS.get(code)
    return _(msgid) if msgid else (code or "")


def condition_label(code: str) -> str:
    """Text shown for a condition code, in the current language."""
    msgid = _ALL_CONDITION_LABELS.get(code)
    return _(msgid) if msgid else (code or "")


def _legacy_map(labels) -> dict:
    """Translated text (any language) -> code, for values saved by earlier versions."""
    mapping = {}
    for code, msgid in labels:
        for text in translations_in_all_languages(msgid):
            mapping[text] = code
    return mapping


# ----------------------------------------------------------------------------
# Country catalogues: SQLite (.db) or Microsoft Access (.mdb / .accdb)
# ----------------------------------------------------------------------------
ACCESS_EXTENSIONS = (".mdb", ".accdb")


def catalogue_extensions(db_type: str):
    return ACCESS_EXTENSIONS if str(db_type).lower() == "access" else (".db",)


def catalogue_path(db_dir: Path, country: str, db_type: str = "sqlite"):
    """File of a country catalogue for the database type, or None."""
    for ext in catalogue_extensions(db_type):
        path = Path(db_dir) / f"{country}{ext}"
        if path.is_file():
            return path
    return None


def access_available() -> bool:
    """True when pyodbc and the Microsoft Access ODBC driver are installed."""
    try:
        import pyodbc
        return any("Microsoft Access Driver" in d for d in pyodbc.drivers())
    except Exception:   # noqa: BLE001 - pyodbc missing or broken
        return False


def open_catalogue(db_dir: Path, country: str, db_type: str = "sqlite"):
    """Read-only connection to a country catalogue (SQLite or Access)."""
    path = catalogue_path(db_dir, country, db_type)
    if path is None:
        raise FileNotFoundError(f"{country}: " + ", ".join(catalogue_extensions(db_type)))
    if path.suffix.lower() in ACCESS_EXTENSIONS:
        import pyodbc
        return pyodbc.connect(f"Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};"
                              f"DBQ={path};ReadOnly=1;")
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


@lru_cache(maxsize=65536)
def _natural_key(text: str):
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part.lower())
                 for part in re.split(r"(\d+)", text) if part)


def natural_key(text):
    """'2' before '10', 'A 12' after 'A 2' when sorting catalogue numbers."""
    return _natural_key(str(text if text is not None else ""))


def _number_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def catalogue_order(sequence, ascii_seq, nbr, sub_nbr=None):
    """Sort key of the catalogue order: the sequence computed by StampDatabase,
    then the number in natural order. Records without a sequence come last
    (instead of first, as SQL sorts NULL values), and the same order is
    obtained with SQLite and with Access."""
    seq = _number_or_none(sequence)
    return (seq is None, seq if seq is not None else 0.0, str(ascii_seq or ""),
            natural_key(nbr), natural_key("" if sub_nbr in (None, "None") else sub_nbr))


def has_sub_number(sub_nbr) -> bool:
    return str(sub_nbr if sub_nbr is not None else "").strip() not in ("", "None")


def number_to_key_map(conn) -> dict:
    """Catalogue number -> record key. For a number shared by several records
    (sub-numbers, variants) the main record is chosen: no sub-number first,
    then the catalogue order."""
    cur = conn.cursor()
    # Names between brackets: key, type, year... are reserved words of Access
    cur.execute("SELECT [nbr], [key], [sub_nbr], [sequence], [ascii_seq] FROM [Stamp_List]")
    rows = sorted(cur.fetchall(), key=lambda r: catalogue_order(r[3], r[4], r[0], r[2]))
    best = {}
    for nbr, key, sub_nbr, _seq, _ascii in rows:
        if nbr is None or key is None:
            continue
        nbr, key = str(nbr), str(key)
        has_sub = has_sub_number(sub_nbr)
        if nbr not in best or (best[nbr][1] and not has_sub):
            best[nbr] = (key, has_sub)
    return {nbr: key for nbr, (key, _has_sub) in best.items()}


ORPHAN_PREFIX = "nbr:"   # stamp_key of an item whose number is not (yet) in the catalogue


class CollectionManagerDB:
    """Manages the central 'collections.db' storing user collections and owned stamps.

    Since version 2 of the file (PRAGMA user_version = 2) a stamp of a collection
    is identified by the key of its catalogue record (stamp_key), no longer by
    its catalogue number: two variants that share a number are distinct, and
    correcting a number in StampDatabase no longer breaks the link. The number
    is still stored (stamp_nbr) for information and for older files.
    """

    SCHEMA_VERSION = 2

    def __init__(self, db_path: Path, catalogue_dir: Path = None, db_type: str = "sqlite"):
        self.db_path = Path(db_path)
        self.catalogue_dir = Path(catalogue_dir) if catalogue_dir else self.db_path.parent
        self.db_type = db_type
        self.conn = sqlite3.connect(self.db_path)
        self.cursor = self.conn.cursor()
        self._init_db()
        self._convert_translated_values()
        self._migrate_to_keys()
        self._link_orphans()

    def _init_db(self):
        """Initialize central tables if they do not exist."""
        self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS collections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                country TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        self.cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='collection_items'")
        if self.cursor.fetchone() is None:
            self._create_items_table("collection_items")
            self.cursor.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
        self.conn.commit()

    def _create_items_table(self, name: str):
        self.cursor.execute(f"""
            CREATE TABLE {name} (
                collection_id INTEGER NOT NULL,
                stamp_key TEXT NOT NULL,
                stamp_nbr TEXT,
                status TEXT NOT NULL,
                condition TEXT,
                quantity INTEGER DEFAULT 1,
                purchase_price REAL DEFAULT 0.0,
                notes TEXT,
                PRIMARY KEY (collection_id, stamp_key),
                FOREIGN KEY (collection_id) REFERENCES collections(id) ON DELETE CASCADE
            );
        """)

    def _item_columns(self):
        self.cursor.execute("PRAGMA table_info(collection_items)")
        return [row[1] for row in self.cursor.fetchall()]

    def _catalogue_maps(self) -> dict:
        """collection id -> (number -> key map of its country catalogue, or None)."""
        maps, by_country = {}, {}
        for coll_id, _name, country in self.get_collections():
            if country not in by_country:
                try:
                    conn = open_catalogue(self.catalogue_dir, country, self.db_type)
                    try:
                        by_country[country] = number_to_key_map(conn)
                    finally:
                        conn.close()
                except Exception:   # noqa: BLE001 - catalogue missing or unreadable
                    by_country[country] = None
            maps[coll_id] = by_country[country]
        return maps

    def _migrate_to_keys(self):
        """Version 1 (items identified by number) -> version 2 (by record key).
        A copy of the file is kept next to it before the conversion."""
        if "stamp_key" in self._item_columns():
            return
        self.conn.commit()
        backup = self.db_path.with_name(self.db_path.stem + "-before-v2.db")
        if not backup.exists():
            self.backup_to(backup)
        maps = self._catalogue_maps()
        self.cursor.execute("SELECT collection_id, stamp_nbr, status, condition, quantity, "
                            "purchase_price, notes FROM collection_items")
        rows = self.cursor.fetchall()
        self._create_items_table("collection_items_v2")
        for coll_id, nbr, status, condition, qty, price, notes in rows:
            mapping = maps.get(coll_id) or {}
            key = mapping.get(str(nbr)) or ORPHAN_PREFIX + str(nbr)
            self.cursor.execute("INSERT OR IGNORE INTO collection_items_v2 VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (coll_id, key, str(nbr), status, condition, qty, price, notes))
        self.cursor.execute("DROP TABLE collection_items")
        self.cursor.execute("ALTER TABLE collection_items_v2 RENAME TO collection_items")
        self.cursor.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
        self.conn.commit()

    def _link_orphans(self):
        """Items whose number was not found during the conversion (catalogue missing
        at that time...) are linked to their record as soon as it can be found."""
        self.cursor.execute(f"SELECT collection_id, stamp_key, stamp_nbr FROM collection_items "
                            f"WHERE stamp_key LIKE '{ORPHAN_PREFIX}%'")
        orphans = self.cursor.fetchall()
        if not orphans:
            return
        maps = self._catalogue_maps()
        for coll_id, old_key, nbr in orphans:
            key = (maps.get(coll_id) or {}).get(str(nbr))
            if key:
                self.cursor.execute("UPDATE OR IGNORE collection_items SET stamp_key = ? "
                                    "WHERE collection_id = ? AND stamp_key = ?", (key, coll_id, old_key))
        self.conn.commit()

    def backup_to(self, target: Path):
        """Consistent copy of the whole file (SQLite backup API)."""
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        dest = sqlite3.connect(target)
        try:
            self.conn.backup(dest)
        finally:
            dest.close()

    def _convert_translated_values(self):
        """Replace the translated statuses/conditions saved by earlier versions
        ('Possédé', 'Owned', 'Neuf **'...) with their language-neutral codes.
        Values that are not recognised are left unchanged."""
        status_codes = {code for code, _msgid in STATUS_LABELS}
        condition_codes = {code for code, _msgid in CONDITION_LABELS}
        changed = 0
        for column, codes, mapping in (("status", status_codes, _legacy_map(STATUS_LABELS)),
                                       ("condition", condition_codes, _legacy_map(CONDITION_LABELS))):
            self.cursor.execute(f"SELECT DISTINCT {column} FROM collection_items WHERE {column} IS NOT NULL")
            for (value,) in self.cursor.fetchall():
                if value not in codes and value in mapping:
                    self.cursor.execute(f"UPDATE collection_items SET {column} = ? WHERE {column} = ?",
                                        (mapping[value], value))
                    changed += self.cursor.rowcount
        if changed:
            self.conn.commit()
        return changed

    def get_collections(self):
        """Fetch all user collections."""
        self.cursor.execute("SELECT id, name, country FROM collections ORDER BY name ASC")
        return self.cursor.fetchall()

    def create_collection(self, name: str, country: str) -> int:
        """Create a new collection linked to a specific country."""
        self.cursor.execute("INSERT INTO collections (name, country) VALUES (?, ?)", (name, country))
        self.conn.commit()
        return self.cursor.lastrowid

    def rename_collection(self, collection_id: int, name: str):
        """Rename a collection (sqlite3.IntegrityError if the name is already used)."""
        self.cursor.execute("UPDATE collections SET name = ? WHERE id = ?", (name, collection_id))
        self.conn.commit()

    def delete_collection(self, collection_id: int):
        """Delete a collection and all associated stamp items."""
        self.cursor.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
        self.cursor.execute("DELETE FROM collection_items WHERE collection_id = ?", (collection_id,))
        self.conn.commit()

    def save_item(self, collection_id: int, stamp_key: str, stamp_nbr: str, status: str,
                  condition: str, quantity: int, price: float, notes: str):
        """Insert or update a stamp of a collection, identified by its record key.
        status and condition are codes (see STATUS_LABELS and CONDITION_LABELS)."""
        query = """
            INSERT INTO collection_items (collection_id, stamp_key, stamp_nbr, status, condition,
                                          quantity, purchase_price, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(collection_id, stamp_key) DO UPDATE SET
                stamp_nbr = excluded.stamp_nbr,
                status = excluded.status,
                condition = excluded.condition,
                quantity = excluded.quantity,
                purchase_price = excluded.purchase_price,
                notes = excluded.notes;
        """
        self.cursor.execute(query, (collection_id, str(stamp_key), str(stamp_nbr), status, condition,
                                    quantity, price, notes))
        self.conn.commit()

    def remove_item(self, collection_id: int, stamp_key: str):
        """Remove a stamp (record key) from a collection."""
        self.cursor.execute("DELETE FROM collection_items WHERE collection_id = ? AND stamp_key = ?",
                            (collection_id, str(stamp_key)))
        self.conn.commit()

    def apply_items(self, collection_id: int, changes: dict):
        """Several stamps at once, in one transaction (used by Save, the changes of
        status of a selection, Undo and Redo).
        changes: {record key: (number, item)}; item is (status, condition, quantity,
        price, notes), or None to remove the stamp from the collection."""
        try:
            for key, (nbr, item) in changes.items():
                if item is None:
                    self.cursor.execute("DELETE FROM collection_items WHERE collection_id = ? AND stamp_key = ?",
                                        (collection_id, str(key)))
                else:
                    status, condition, quantity, price, notes = item
                    self.cursor.execute("""
                        INSERT INTO collection_items (collection_id, stamp_key, stamp_nbr, status, condition,
                                                      quantity, purchase_price, notes)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(collection_id, stamp_key) DO UPDATE SET
                            stamp_nbr = excluded.stamp_nbr, status = excluded.status,
                            condition = excluded.condition, quantity = excluded.quantity,
                            purchase_price = excluded.purchase_price, notes = excluded.notes
                    """, (collection_id, str(key), str(nbr), status, condition, quantity, price, notes))
            self.conn.commit()
        except sqlite3.Error:
            self.conn.rollback()
            raise

    def get_collection_items(self, collection_id: int):
        """Saved items of a collection: {record key: (status, condition, quantity, price, notes)}."""
        self.cursor.execute("""
            SELECT stamp_key, status, condition, quantity, purchase_price, notes
            FROM collection_items WHERE collection_id = ?
        """, (collection_id,))
        return {row[0]: row[1:] for row in self.cursor.fetchall()}

    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()


class CountryCatalogueDB:
    """Read-only database manager for country-specific stamp catalogues.

    Records returned by get_stamps():
        (nbr, year, type, valuecolor, stampDescription, key, sub_nbr, stampDescription1)
    in the catalogue order (see catalogue_order)."""

    # Column names between brackets: key, type, year... are reserved words of Access
    _COLUMNS = ("[nbr], [year], [type], [valuecolor], [stampDescription], [key], [sub_nbr], "
                "[stampDescription1], [sequence], [ascii_seq]")

    def __init__(self, country: str, db_dir: Path, db_type: str = "sqlite"):
        self.country = country
        self.db_dir = Path(db_dir)
        self.db_type = db_type
        # Read-only: SQLite (.db) or Microsoft Access (.mdb / .accdb) as configured
        self.conn = open_catalogue(db_dir, country, db_type)
        self.db_path = catalogue_path(db_dir, country, db_type)
        self.cursor = self.conn.cursor()
        self.info = self._read_info()
        self.origin = self._find_origin()

    # --- description of the catalogue ------------------------------------
    def _table_names(self):
        try:
            if isinstance(self.conn, sqlite3.Connection):
                return {r[0].lower() for r in
                        self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return {r.table_name.lower() for r in self.conn.cursor().tables(tableType="TABLE")}
        except Exception:   # noqa: BLE001 - driver without the list of tables
            return set()

    def _read_info(self) -> dict:
        """First row of db_info ({'Country': ..., 'Language': ...}), {} if none."""
        if "db_info" not in self._table_names():
            return {}
        try:
            cur = self.conn.cursor()
            cur.execute("SELECT * FROM [db_info]")
            row = cur.fetchone()
            if not row:
                return {}
            return {d[0]: ("" if v is None else str(v)) for d, v in zip(cur.description, row)}
        except Exception:   # noqa: BLE001
            return {}

    def _find_origin(self):
        """Original catalogue of a catalogue translated by StampDatabase
        (France_en -> France), or None. Taken from translation_info, else from the name."""
        candidates = []
        if "translation_info" in self._table_names():
            try:
                cur = self.conn.cursor()
                cur.execute("SELECT [origin] FROM [translation_info]")
                row = cur.fetchone()
                if row and row[0]:
                    candidates.append(str(row[0]))
            except Exception:   # noqa: BLE001
                pass
        m = re.fullmatch(r"(.+)_([a-z]{2})", self.country)
        if m:
            candidates.append(m.group(1))
        for origin in candidates:
            if origin != self.country and catalogue_path(self.db_dir, origin, self.db_type) is not None:
                return origin
        return None

    def display_country(self) -> str:
        """Country shown for the collection: db_info.Country, else the catalogue name."""
        return (self.info.get("Country") or "").strip() or self.country

    def language(self) -> str:
        return (self.info.get("Language") or "").strip()

    # --- records -----------------------------------------------------------
    def load_types(self):
        """Load unique categories/types for the current country."""
        self.cursor.execute("SELECT DISTINCT [type] FROM [Stamp_List] WHERE [type] IS NOT NULL")
        return sorted((row[0] for row in self.cursor.fetchall()), key=lambda t: str(t).lower())

    def load_years(self):
        """Load unique issue years for the current country."""
        self.cursor.execute("SELECT DISTINCT [year] FROM [Stamp_List] WHERE [year] IS NOT NULL")
        return sorted((row[0] for row in self.cursor.fetchall()), key=natural_key)

    def get_stamps(self, stamp_type=None, year=None, search_nbr=None):
        """Query stamps from catalogue with optional filters, in the catalogue order.
        None (or the translated "All" text, for older callers) means no filter.
        search_nbr is looked for in the number and in both descriptions."""
        query = f"SELECT {self._COLUMNS} FROM [Stamp_List] WHERE 1=1"
        params = []

        if stamp_type not in (None, "") and stamp_type != _("All"):
            query += " AND [type] = ?"
            params.append(stamp_type)

        if year not in (None, "") and year != _("All"):
            query += " AND [year] = ?"
            params.append(year)

        if search_nbr:
            query += " AND ([nbr] LIKE ? OR [stampDescription1] LIKE ? OR [stampDescription] LIKE ?)"
            params += [f"%{search_nbr}%"] * 3

        self.cursor.execute(query, params)
        rows = sorted(self.cursor.fetchall(), key=lambda r: catalogue_order(r[8], r[9], r[0], r[6]))
        return [tuple(r[:8]) for r in rows]

    def close(self):
        """Close database connection."""
        if self.conn:
            self.conn.close()
