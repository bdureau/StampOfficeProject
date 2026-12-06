"""
Catalogue - Reading the country databases
-----------------------------------------
Single place where the applications of the suite open a country database
(Databases/<country>.db, or .mdb / .accdb with Microsoft Access) and agree on:

- the connection (SQLite, read-only or not; Access through pyodbc and the
  "Microsoft Access Driver (*.mdb, *.accdb)" ODBC driver);
- the names between brackets in the queries: key, type, year... are reserved
  words of Access ([key] is also accepted by SQLite);
- the catalogue order: the sequence computed by StampDatabase, then the
  number in natural order ("2" before "10"); records without a sequence come
  last, with SQLite and with Access alike (SQL puts NULL values first);
- the sub-number ("", "None" and spaces mean: no sub-number);
- the original of a database translated by StampDatabase (France_en -> France),
  read from its translation_info table, else from its name.

Author: Boris du Reau
Date: 2026-12-06
"""
import re
import sqlite3
from functools import lru_cache
from pathlib import Path

ACCESS_DRIVER = "Microsoft Access Driver (*.mdb, *.accdb)"
SQLITE_EXTENSIONS = (".db",)
ACCESS_EXTENSIONS = (".mdb", ".accdb")
# Files of the Databases folder that are not country catalogues
NOT_COUNTRIES = ("master", "collections")

# Columns of Stamp_List read by the applications (between brackets: reserved words of Access)
STAMP_COLUMNS = ("nbr", "sub_nbr", "sequence", "ascii_seq", "year", "valuecolor", "stampDescription1",
                 "stampDescription", "width", "height", "type", "key")


def q(name: str) -> str:
    """Name between brackets ([key]), accepted by Access and SQLite."""
    return f"[{name}]"


def columns(*names) -> str:
    return ", ".join(q(n) for n in names)


# ============================================================================
# Files and connections
# ============================================================================
def access_available() -> bool:
    """True when pyodbc and the Microsoft Access ODBC driver are installed."""
    try:
        import pyodbc
        return any("Microsoft Access Driver" in d for d in pyodbc.drivers())
    except Exception:   # noqa: BLE001 - pyodbc missing or broken
        return False


def is_access(path) -> bool:
    return Path(path).suffix.lower() in ACCESS_EXTENSIONS


def catalogue_extensions(db_type: str):
    return ACCESS_EXTENSIONS if str(db_type).lower() == "access" else SQLITE_EXTENSIONS


def catalogue_path(db_dir, country: str, db_type: str = "sqlite"):
    """File of a country catalogue for the database type, or None."""
    for ext in catalogue_extensions(db_type):
        path = Path(db_dir) / f"{country}{ext}"
        if path.is_file():
            return path
    return None


def list_countries(db_dir, db_type: str = "sqlite"):
    """Names of the country catalogues of the folder for the database type (sorted)."""
    db_dir = Path(db_dir)
    if not db_dir.is_dir():
        return []
    extensions = catalogue_extensions(db_type)
    return sorted({p.stem for p in db_dir.iterdir()
                   if p.is_file() and p.suffix.lower() in extensions and p.stem.lower() not in NOT_COUNTRIES},
                  key=str.lower)


def list_catalogue_files(db_dir, with_access=None):
    """Every country catalogue file of the folder (.db, and .mdb / .accdb when Access
    can be read), sorted by country then extension."""
    db_dir = Path(db_dir)
    if not db_dir.is_dir():
        return []
    if with_access is None:
        with_access = access_available()
    extensions = SQLITE_EXTENSIONS + (ACCESS_EXTENSIONS if with_access else ())
    return sorted((p for p in db_dir.iterdir()
                   if p.is_file() and p.suffix.lower() in extensions and p.stem.lower() not in NOT_COUNTRIES),
                  key=lambda p: (p.stem.lower(), p.suffix.lower()))


def connect(path, read_only: bool = True):
    """Connection to a catalogue: SQLite (read-only by default) or Access.
    FileNotFoundError when the file does not exist (sqlite3 would create it)."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Database not found: {path}")
    if is_access(path):
        import pyodbc
        return pyodbc.connect(f"Driver={{{ACCESS_DRIVER}}};DBQ={path};" + ("ReadOnly=1;" if read_only else ""))
    if read_only:
        return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    return sqlite3.connect(path)


def open_catalogue(db_dir, country: str, db_type: str = "sqlite", read_only: bool = True):
    path = catalogue_path(db_dir, country, db_type)
    if path is None:
        raise FileNotFoundError(f"{country}: " + ", ".join(catalogue_extensions(db_type)))
    return connect(path, read_only)


def table_names(conn) -> set:
    """Names (lower case) of the tables of a connection."""
    try:
        if isinstance(conn, sqlite3.Connection):
            return {r[0].lower() for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {r.table_name.lower() for r in conn.cursor().tables(tableType="TABLE")}
    except Exception:   # noqa: BLE001 - driver without the list of tables
        return set()


def read_db_info(conn) -> dict:
    """First row of db_info ({'Country': ..., 'Language': ...}), {} if none."""
    if "db_info" not in table_names(conn):
        return {}
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM {q('db_info')}")
        row = cur.fetchone()
        if not row:
            return {}
        return {d[0]: ("" if v is None else str(v)) for d, v in zip(cur.description, row)}
    except Exception:   # noqa: BLE001
        return {}


# ============================================================================
# Translated databases
# ============================================================================
_TRANSLATED = re.compile(r"(.+)_([A-Za-z]{2})")


def original_name(country):
    """'France' for 'France_en' (name rule of StampDatabase), else None."""
    m = _TRANSLATED.fullmatch(str(country or "").strip())
    return m.group(1) if m else None


def origin_of(conn, country: str, db_dir, db_type: str = "sqlite"):
    """Original catalogue of a translated one, when it exists in the folder:
    translation_info.origin first, then the name rule. None otherwise."""
    candidates = []
    if conn is not None and "translation_info" in table_names(conn):
        try:
            cur = conn.cursor()
            cur.execute(f"SELECT {q('origin')} FROM {q('translation_info')}")
            row = cur.fetchone()
            if row and row[0]:
                candidates.append(str(row[0]))
        except Exception:   # noqa: BLE001
            pass
    name = original_name(country)
    if name:
        candidates.append(name)
    for origin in candidates:
        if origin != country and catalogue_path(db_dir, origin, db_type) is not None:
            return origin
    return None


# ============================================================================
# Catalogue order
# ============================================================================
@lru_cache(maxsize=65536)
def _natural_key(text: str):
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part.lower())
                 for part in re.split(r"(\d+)", text) if part)


def natural_key(text):
    """'2' before '10', 'A 12' after 'A 2', upper and lower case alike."""
    return _natural_key(str(text if text is not None else ""))


def has_sub_number(sub_nbr) -> bool:
    return str(sub_nbr if sub_nbr is not None else "").strip() not in ("", "None")


def sub_text(sub_nbr) -> str:
    """Sub-number to display ('' when there is none)."""
    return str(sub_nbr).strip() if has_sub_number(sub_nbr) else ""


def _number_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def catalogue_order(sequence, ascii_seq, nbr, sub_nbr=None):
    """Sort key of the catalogue order (see the module documentation)."""
    seq = _number_or_none(sequence)
    return (seq is None, seq if seq is not None else 0.0, str(ascii_seq or ""),
            natural_key(nbr), natural_key(sub_text(sub_nbr)))


def read_stamps(conn, names=STAMP_COLUMNS, where: str = "", params=()):
    """Records of Stamp_List as dicts {column: value}, in the catalogue order.
    where: optional condition, written with bracketed names (e.g. "[type] = ?")."""
    wanted = list(names)
    for extra in ("sequence", "ascii_seq", "nbr", "sub_nbr"):
        if extra not in wanted:
            wanted.append(extra)
    cur = conn.cursor()
    cur.execute(f"SELECT {columns(*wanted)} FROM {q('Stamp_List')}" + (f" WHERE {where}" if where else ""),
                tuple(params))
    rows = [dict(zip(wanted, r)) for r in cur.fetchall()]
    rows.sort(key=lambda r: catalogue_order(r["sequence"], r["ascii_seq"], r["nbr"], r["sub_nbr"]))
    return rows
