"""
DatabaseAdapter Module
----------------------
Handles read/write operations and schema management for country Databases (SQLite or MS Access).

A stamp record is a tuple of strings in the order of FIELDS. The adapter maps
these fields onto the columns that really exist in the Stamp_List table
(names compared case-insensitively: NBR, Type, SEQUENCE...), so databases
created by other tools of the suite keep all their columns (country, Serie...).
"""

import datetime
import decimal
import shutil
import sqlite3
from collections import Counter
from pathlib import Path

try:
    import pyodbc
    HAS_PYODBC = True
except ImportError:
    HAS_PYODBC = False

from SDAppLanguage import translator

_ = translator('DatabaseAdapter')   # follows live language changes

# Fields of a stamp record, in the order of the record tuples used by the application
FIELDS = (
    "key", "nbr", "year", "type", "valuecolor",
    "stampDescription1", "stampDescription", "width", "height",
    "sequence", "ascii_seq", "sub_nbr", "country", "Serie",
)
(F_KEY, F_NBR, F_YEAR, F_TYPE, F_VALCOLOR, F_DESC1, F_DESC, F_WIDTH, F_HEIGHT,
 F_SEQUENCE, F_ASCII_SEQ, F_SUB_NBR, F_COUNTRY, F_SERIE) = range(len(FIELDS))

# Schema of the databases created by StampDatabase (same columns as the existing catalogues)
STAMP_LIST_SQL = """
    CREATE TABLE IF NOT EXISTS Stamp_List (
        key INTEGER UNIQUE,
        nbr TEXT, sub_nbr TEXT, sequence INTEGER, year TEXT, valuecolor TEXT,
        stampDescription1 TEXT, stampDescription TEXT, width TEXT, height TEXT,
        country TEXT, type TEXT, Serie TEXT, ascii_seq TEXT
    )
"""
DB_INFO_SQL = """
    CREATE TABLE IF NOT EXISTS db_info (
        Author TEXT, Country TEXT, Description TEXT, Version TEXT, Catalogue TEXT, Language TEXT
    )
"""

_INTEGER_TYPES = ("INT", "COUNTER", "LONG", "SHORT", "BYTE")
_FLOAT_TYPES = ("REAL", "DOUBLE", "FLOAT", "SINGLE", "DECIMAL", "NUMERIC", "CURRENCY", "MONEY")


def integer_range(type_name: str, db_type: str):
    """Smallest and largest whole number a column can hold. Access: Byte, Integer,
    Long Integer (the ODBC driver cannot even receive a larger number: error HYC00)."""
    type_name = (type_name or "").upper()
    if db_type == "sqlite":
        return -2 ** 63, 2 ** 63 - 1
    if "BYTE" in type_name or "TINYINT" in type_name:
        return 0, 255
    if "SMALLINT" in type_name or "SHORT" in type_name:
        return -32768, 32767
    return -2 ** 31, 2 ** 31 - 1


def column_kind(type_name: str) -> str:
    """int, float, bool, date or text, from the type name of a SQLite or Access column."""
    type_name = (type_name or "").upper()
    if any(t in type_name for t in _INTEGER_TYPES):
        return "int"
    if any(t in type_name for t in _FLOAT_TYPES):
        return "float"
    if type_name in ("BIT", "YESNO", "BOOLEAN", "LOGICAL"):
        return "bool"
    if "DATE" in type_name or "TIME" in type_name:
        return "date"
    return "text"


class ValueTypeError(ValueError):
    """A value that the column of a field cannot hold (Access refuses it)."""

    def __init__(self, field, column, value, reason):
        super().__init__(f"{column}: {value!r} - {reason}")
        self.field, self.column, self.value, self.reason = field, column, value, reason


def test_ms_access_support() -> bool:
    """Check if pyodbc module is loaded and MS Access ODBC drivers are functional."""
    if not HAS_PYODBC:
        return False
    try:
        drivers = pyodbc.drivers()
        return any("Microsoft Access Driver" in driver for driver in drivers)
    except Exception:
        return False


def to_text(value) -> str:
    """Value read from a database, as shown and edited in the application."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


class CountryDatabaseAdapter:
    """Handles read/write operations for country Databases (SQLite or MS Access)."""

    DB_INFO_COLUMNS = ["Author", "Country", "Description", "Version", "Catalogue", "Language"]

    def __init__(self, country: str, db_dir: Path, db_type: str = "sqlite"):
        self.country = country
        self.db_dir = db_dir
        self.db_type = db_type.lower()
        self.conn = None
        self.cursor = None
        self.columns = {}        # field of FIELDS -> real column name
        self.int_columns = set()  # real column names of integer type

        self._connect()
        try:
            self.ensure_db_schema()
            self._load_stamp_columns()
            # A catalogue needs at least the key and the number of each stamp
            missing = [f for f in ("key", "nbr") if f not in self.columns]
            if missing:
                raise ValueError(_("The Stamp_List table has no column {names}.").format(
                    names=", ".join(missing)))
            self.execute_query("SELECT COUNT(*) FROM Stamp_List").fetchone()
        except Exception:
            self.close()
            raise

    def _connect(self):
        """Establish database connection based on type."""
        if self.db_type == "sqlite":
            db_path = self.db_dir / f"{self.country}.db"
            if not db_path.is_file():   # sqlite3 would silently create an empty file
                raise FileNotFoundError(str(db_path))
            self.conn = sqlite3.connect(db_path)
            self.cursor = self.conn.cursor()
        else:
            if not test_ms_access_support():
                raise RuntimeError("MS Access support is unavailable or drivers are missing.")
            db_path = self.db_dir / f"{self.country}.mdb"
            conn_str = f"Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={db_path};"
            self.conn = pyodbc.connect(conn_str)
            self.cursor = self.conn.cursor()

    def execute_query(self, query: str, params: tuple = ()):
        """Execute parameterized query."""
        self.cursor.execute(query, params)
        return self.cursor

    def q(self, name: str) -> str:
        """Quoted column or table name."""
        return f"[{name}]" if self.db_type != "sqlite" else '"' + name.replace('"', '""') + '"'

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------
    def ensure_db_schema(self):
        """Ensure Stamp_List and db_info tables exist for a functional database."""
        if self.db_type == "sqlite":
            self.execute_query(STAMP_LIST_SQL)

        existing_cols = self.get_db_info_existing_columns()
        if existing_cols is None:
            if self.db_type == "sqlite":
                self.execute_query(DB_INFO_SQL)
                self.execute_query("""
                    INSERT INTO db_info (Author, Country, Description, Version, Catalogue, Language)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, ("Boris du Reau", self.country, f"{self.country} Stamp Catalogue", "1.0", "Yvert", "fr"))
                self.commit()

    def _load_stamp_columns(self):
        """Real columns of Stamp_List, their kind (int, float, bool, date, text) and text size."""
        found = []   # (name, type name, size)
        required = set()
        if self.db_type == "sqlite":
            found = [(row[1], (row[2] or "").upper(), None)
                     for row in self.execute_query("PRAGMA table_info(Stamp_List)").fetchall()]
        else:
            try:
                rows = self.cursor.columns(table="Stamp_List").fetchall()
                found = [(row.column_name, (row.type_name or "").upper(), row.column_size) for row in rows]
                # Fields with "Required = Yes" (no NULL allowed)
                required = {row.column_name for row in rows if getattr(row, "nullable", 1) == 0}
            except Exception:
                found = []
            if not found:
                res = self.execute_query("SELECT * FROM Stamp_List WHERE 1=0")
                found = [(col[0], {int: "INTEGER", float: "DOUBLE", bool: "BIT"}.get(col[1], "TEXT"),
                          col[3] if col[1] is str else None) for col in res.description]

        by_lower = {name.lower(): (name, ctype, size) for name, ctype, size in found}
        self.columns = {}
        self.int_columns = set()
        self.column_kinds = {}   # real column name -> int | float | bool | date | text
        self.text_sizes = {}     # real column name -> maximum length (Access Text fields)
        self.int_ranges = {}     # real column name -> (smallest, largest) whole number
        self.required_columns = {n for n in required}   # Access: empty value refused
        for field in FIELDS:
            if field.lower() in by_lower:
                name, ctype, size = by_lower[field.lower()]
                self.columns[field] = name
                kind = column_kind(ctype)
                self.column_kinds[name] = kind
                if kind == "int":
                    self.int_columns.add(name)
                    self.int_ranges[name] = integer_range(ctype, self.db_type)
                if kind == "text" and size and ctype in ("VARCHAR", "CHAR", "TEXT", "WVARCHAR", "WCHAR") \
                        and self.db_type != "sqlite" and 0 < int(size) < 65536:
                    self.text_sizes[name] = int(size)

    def col(self, field: str) -> str:
        """Quoted real column of a field (the field must exist)."""
        return self.q(self.columns[field])

    def _to_db(self, field: str, value):
        """
        Value written in the column of a field, of the type of the column: an
        empty cell gives NULL in a number column, "20,5" gives 20.5.
        Access refuses a value of another type ("Data type mismatch"): a value
        that cannot be converted raises ValueTypeError, which names the column.
        SQLite accepts it: the text is kept as before.
        """
        name = self.columns.get(field)
        kind = self.column_kinds.get(name, "text")
        text = "" if value is None else str(value)
        if kind == "text":
            size = self.text_sizes.get(name)
            if size and len(text) > size:
                raise ValueTypeError(field, name, text, _("more than {size} characters").format(size=size))
            if text == "" and self.db_type != "sqlite":
                # Access: a Text field with "Allow Zero Length = No" refuses "", accepts NULL
                return self._empty(field, name)
            return text
        text = text.strip()
        if text == "":
            return self._empty(field, name) if self.db_type != "sqlite" else None
        try:
            if kind == "int":
                number = float(text.replace(",", ".").replace("\u00a0", "").replace(" ", ""))
                if not number.is_integer():
                    raise ValueError(text)
                smallest, largest = self.int_ranges.get(name, (-2 ** 63, 2 ** 63 - 1))
                if not smallest <= number <= largest:
                    raise ValueTypeError(field, name, text, _("number too large for this column, maximum {max}").format(
                        max=f"{largest:,}".replace(",", " ")))
                return int(number)
            if kind == "float":
                return float(text.replace(",", ".").replace("\u00a0", "").replace(" ", ""))
            if kind == "bool":
                lowered = text.lower()
                if lowered in ("1", "-1", "true", "vrai", "yes", "oui", "x"):
                    return True
                if lowered in ("0", "false", "faux", "no", "non"):
                    return False
                raise ValueError(text)
        except ValueTypeError:
            raise                     # already explained (number too large)
        except ValueError:
            if self.db_type == "sqlite":
                return text
            expected = {"int": _("a whole number"), "float": _("a number"),
                        "bool": _("yes / no")}[kind]
            raise ValueTypeError(field, name, text, _("{expected} expected").format(expected=expected))
        return text      # date: written as typed, Access reads it

    def _empty(self, field, name):
        """NULL for an empty value; refused before writing in a Required Access field."""
        if name in self.required_columns:
            raise ValueTypeError(field, name, "", _("value required"))
        return None

    def check_record(self, record):
        """Problems of a record for this database: [(field, column, value, reason)]."""
        problems = []
        for index, field in enumerate(FIELDS):
            if field in self.columns and index < len(record):
                try:
                    self._to_db(field, record[index])
                except ValueTypeError as error:
                    problems.append((error.field, error.column, error.value, error.reason))
        return problems

    def _record(self, row, fields):
        """Record tuple (FIELDS order, strings) from a row of the given fields."""
        values = dict(zip(fields, row))
        return tuple(to_text(values.get(field)) for field in FIELDS)

    # ------------------------------------------------------------------
    # db_info
    # ------------------------------------------------------------------
    def get_db_info_existing_columns(self):
        """Return existing column names for db_info, or None if table does not exist."""
        try:
            if self.db_type == "sqlite":
                res = self.execute_query("PRAGMA table_info(db_info)")
                rows = res.fetchall()
                if not rows:
                    return None
                return [row[1] for row in rows]
            else:
                res = self.execute_query("SELECT * FROM db_info WHERE 1=0")
                return [column[0] for column in res.description]
        except Exception:
            return None

    def get_db_info(self):
        """Fetch metadata dictionary and missing column list for db_info."""
        existing_cols = self.get_db_info_existing_columns()
        if not existing_cols:
            return {}, list(self.DB_INFO_COLUMNS)

        missing_cols = [c for c in self.DB_INFO_COLUMNS if c not in existing_cols]
        valid_cols = [c for c in self.DB_INFO_COLUMNS if c in existing_cols]

        if not valid_cols:
            return {}, list(self.DB_INFO_COLUMNS)

        query = f"SELECT {', '.join(valid_cols)} FROM db_info"
        try:
            res = self.execute_query(query)
            row = res.fetchone()
            if row:
                info_data = dict(zip(valid_cols, row))
            else:
                info_data = {}
        except Exception:
            info_data = {}

        return info_data, missing_cols

    def update_db_info(self, info_dict):
        """Update existing db_info columns. Not committed: saved with the other changes."""
        existing_cols = self.get_db_info_existing_columns()
        if not existing_cols:
            return

        valid_updates = {k: v for k, v in info_dict.items() if k in existing_cols}
        if not valid_updates:
            return

        res = self.execute_query("SELECT COUNT(*) FROM db_info")
        count = res.fetchone()[0]

        if count == 0:
            cols = list(valid_updates.keys())
            vals = list(valid_updates.values())
            placeholders = ", ".join(["?"] * len(vals))
            query = f"INSERT INTO db_info ({', '.join(cols)}) VALUES ({placeholders})"
            self.execute_query(query, tuple(vals))
        else:
            set_clause = ", ".join([f"{k} = ?" for k in valid_updates.keys()])
            vals = list(valid_updates.values())
            query = f"UPDATE db_info SET {set_clause}"
            self.execute_query(query, tuple(vals))

    def get_db_info_rows(self):
        """Complete content of db_info (columns, rows), to be restored by an undo."""
        res = self.execute_query("SELECT * FROM db_info")
        return [c[0] for c in res.description], [tuple(r) for r in res.fetchall()]

    def restore_db_info_rows(self, columns, rows):
        self.execute_query("DELETE FROM db_info")
        cols = ", ".join(self.q(c) for c in columns)
        marks = ", ".join("?" * len(columns))
        for row in rows:
            self.execute_query(f"INSERT INTO db_info ({cols}) VALUES ({marks})", tuple(row))

    # ------------------------------------------------------------------
    # Stamp records
    # ------------------------------------------------------------------
    def _distinct(self, field):
        if field not in self.columns:
            return []
        c = self.col(field)
        res = self.execute_query(f"SELECT DISTINCT {c} FROM Stamp_List WHERE {c} IS NOT NULL ORDER BY {c} ASC")
        values = []
        for row in res.fetchall():
            text = to_text(row[0])
            if text and text not in values:
                values.append(text)
        return values

    def load_types(self):
        """Fetch distinct stamp categories."""
        return self._distinct("type")

    def load_years(self):
        """Fetch distinct issue years."""
        return self._distinct("year")

    def get_stamps(self, stamp_type=None, year=None, search_nbr=None):
        """Query catalogue stamps (record tuples, FIELDS order) based on filters."""
        fields = [f for f in FIELDS if f in self.columns]
        query = f"SELECT {', '.join(self.col(f) for f in fields)} FROM Stamp_List WHERE 1=1"
        params = []

        if stamp_type and stamp_type != _("All") and "type" in self.columns:
            query += f" AND {self.col('type')} = ?"
            params.append(stamp_type)

        if year and year != _("All") and "year" in self.columns:
            query += f" AND {self.col('year')} = ?"
            params.append(str(year))

        if search_nbr and "nbr" in self.columns:
            query += f" AND {self.col('nbr')} LIKE ?"
            params.append(f"%{search_nbr}%")

        order = [self.col(f) for f in ("sequence", "ascii_seq", "nbr") if f in self.columns]
        if order:
            query += " ORDER BY " + ", ".join(order)
        res = self.execute_query(query, tuple(params))
        return [self._record(row, fields) for row in res.fetchall()]

    def update_record(self, record):
        """Write a record (FIELDS order) over the stored record of the same key."""
        fields = [f for f in FIELDS[1:] if f in self.columns]
        set_clause = ", ".join(f"{self.col(f)} = ?" for f in fields)
        params = [self._to_db(f, record[FIELDS.index(f)]) for f in fields]
        params.append(self._to_db("key", record[F_KEY]))
        self.execute_query(f"UPDATE Stamp_List SET {set_clause} WHERE {self.col('key')} = ?", tuple(params))

    def insert_stamp(self, record):
        """Insert a new stamp record (FIELDS order; a shorter tuple leaves the last fields empty)."""
        record = tuple(record) + ("",) * (len(FIELDS) - len(record))
        fields = [f for f in FIELDS if f in self.columns]
        cols = ", ".join(self.col(f) for f in fields)
        marks = ", ".join("?" * len(fields))
        params = tuple(self._to_db(f, record[FIELDS.index(f)]) for f in fields)
        self.execute_query(f"INSERT INTO Stamp_List ({cols}) VALUES ({marks})", params)

    def delete_stamp(self, key):
        """Delete a stamp record by key."""
        self.execute_query(f"DELETE FROM Stamp_List WHERE {self.col('key')} = ?", (self._to_db("key", key),))

    def get_raw_rows(self, key):
        """Complete rows of a key (every column, values as stored), for an undoable delete."""
        res = self.execute_query(f"SELECT * FROM Stamp_List WHERE {self.col('key')} = ?",
                                 (self._to_db("key", key),))
        names = [c[0] for c in res.description]
        return [dict(zip(names, row)) for row in res.fetchall()]

    def insert_raw_row(self, row: dict):
        """Insert back a row returned by get_raw_rows."""
        cols = ", ".join(self.q(c) for c in row)
        marks = ", ".join("?" * len(row))
        self.execute_query(f"INSERT INTO Stamp_List ({cols}) VALUES ({marks})", tuple(row.values()))

    def key_exists(self, key):
        """Check if a primary key already exists in Stamp_List."""
        res = self.execute_query(f"SELECT COUNT(*) FROM Stamp_List WHERE {self.col('key')} = ?",
                                 (self._to_db("key", key),))
        return res.fetchone()[0] > 0

    def _max_int(self, field):
        if field not in self.columns:
            return 0
        best = 0
        for (value,) in self.execute_query(f"SELECT {self.col(field)} FROM Stamp_List").fetchall():
            try:
                best = max(best, int(str(value).strip()))
            except (TypeError, ValueError):
                continue
        return best

    def get_max_key(self):
        """Get max integer key from Stamp_List to generate new unique key."""
        return self._max_int("key")

    def get_max_sequence(self):
        """Largest sequence number, to put a new record at the end of the catalogue."""
        return self._max_int("sequence")

    def most_common_value(self, field):
        """Most frequent non-empty value of a field (e.g. the country written in the records)."""
        if field not in self.columns:
            return ""
        counts = Counter()
        for (value,) in self.execute_query(f"SELECT {self.col(field)} FROM Stamp_List").fetchall():
            text = to_text(value).strip()
            if text:
                counts[text] += 1
        return counts.most_common(1)[0][0] if counts else ""

    def default_country(self):
        """Country written in new records: the one of the existing records, else db_info."""
        country = self.most_common_value("country")
        if not country:
            info, _missing = self.get_db_info()
            country = to_text(info.get("Country")).upper() or self.country.upper()
        return country

    @property
    def path(self) -> Path:
        return self.db_dir / f"{self.country}{'.db' if self.db_type == 'sqlite' else '.mdb'}"

    def backup(self, keep: int = 10) -> Path:
        """
        Copy of the database as last saved, in Databases/Backup, named
        '<country> <date> <time>.db'; only the 'keep' most recent copies of
        this database are kept. Pending (unsaved) changes are not in the copy.
        """
        folder = self.db_dir / "Backup"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H-%M-%S")
        target = folder / f"{self.country} {stamp}{self.path.suffix}"
        if self.db_type == "sqlite":
            # A second connection reads the saved state, not the pending changes
            source = sqlite3.connect(self.path, timeout=5)
            destination = sqlite3.connect(target)
            try:
                source.backup(destination)
            finally:
                destination.close()
                source.close()
        else:
            shutil.copy2(self.path, target)   # Access writes the changes at commit only
        olds = sorted(folder.glob(f"{self.country} ????-??-?? ??-??-??{self.path.suffix}"))
        for old in olds[:-keep]:
            try:
                old.unlink()
            except OSError:
                pass
        return target

    def commit(self):
        """Commit changes to database."""
        if self.conn:
            self.conn.commit()

    def close(self):
        """Close connection."""
        if self.conn:
            self.conn.close()


# ----------------------------------------------------------------------
# Copy of an Access database into a new SQLite file
# ----------------------------------------------------------------------
def _sqlite_type(type_code, values):
    """SQLite column type from the source column type (or its values when unknown)."""
    if type_code in (int, bool):
        return "INTEGER"
    if type_code in (float, decimal.Decimal):
        return "REAL"
    if type_code in (bytes, bytearray):
        return "BLOB"
    if type_code is None:
        present = [v for v in values if v is not None]
        if present and all(isinstance(v, int) for v in present):
            return "INTEGER"
    return "TEXT"


def _sqlite_value(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, bytearray):
        return bytes(value)
    return value


def copy_table(src_cursor, table: str, dst_conn) -> bool:
    """Copy a table with all its columns, types and values. False if the source has no such table."""
    try:
        src_cursor.execute(f"SELECT * FROM [{table}]")
    except Exception:
        return False
    description = src_cursor.description
    rows = src_cursor.fetchall()
    names = [d[0] for d in description]
    types = [_sqlite_type(d[1], [r[i] for r in rows]) for i, d in enumerate(description)]
    quoted = ['"' + n.replace('"', '""') + '"' for n in names]
    dst_conn.execute(f'CREATE TABLE "{table}" ({", ".join(f"{q} {t}" for q, t in zip(quoted, types))})')
    dst_conn.executemany(
        f'INSERT INTO "{table}" ({", ".join(quoted)}) VALUES ({", ".join("?" * len(names))})',
        [tuple(_sqlite_value(v) for v in row) for row in rows])
    return True


def copy_access_to_sqlite(src_conn, out_path: Path, country: str) -> int:
    """
    Write in out_path a SQLite copy of the Stamp_List and db_info tables of an
    Access database (every column kept, numbers stay numbers). The file is built
    under a temporary name and replaces out_path only when complete.
    Returns the number of stamp records. Raises LookupError without Stamp_List.
    """
    tmp_path = out_path.with_name(out_path.name + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    dst = sqlite3.connect(tmp_path)
    try:
        cur = src_conn.cursor()
        if not copy_table(cur, "Stamp_List", dst):
            raise LookupError("Stamp_List")
        count = dst.execute('SELECT COUNT(*) FROM "Stamp_List"').fetchone()[0]
        if not copy_table(cur, "db_info", dst):
            dst.execute(DB_INFO_SQL)
            dst.execute("INSERT INTO db_info VALUES (?, ?, ?, ?, ?, ?)",
                        ("Boris du Reau", country, f"{country} Stamp Catalogue", "1.0", "Yvert", "fr"))
        dst.commit()
    except BaseException:
        dst.close()
        tmp_path.unlink(missing_ok=True)
        raise
    dst.close()
    tmp_path.replace(out_path)
    return count
