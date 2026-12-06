"""
DatabaseConverter Module
------------------------
Copy of a country database between the two formats of StampOffice:
SQLite (Databases/<name>.db) and Microsoft Access (Databases/<name>.mdb).

- convert: the other format does not exist yet: it is created and every table
  is copied (Stamp_List, db_info, translation_source, translation_info...);
- synchronise: the other format exists: the records of Stamp_List are matched
  by their key; new records are added and changed records updated; records
  missing from the source are deleted only if asked. The small tables (db_info,
  translation tables) are copied again whole. Missing tables are created.

The Access file is created with the ODBC Access driver of Windows
(SQLConfigDataSource CREATE_DB), without any package to install.
"""

import sqlite3
from pathlib import Path

from DatabaseAdapter import column_kind

STAMP_TABLE = "stamp_list"
TEXT_LIMIT = 255           # Access Text field; longer texts go to a Memo field


class Side:
    """One database (connection + format)."""

    def __init__(self, conn, kind: str):
        self.conn, self.kind = conn, kind          # kind: 'sqlite' | 'access'

    def q(self, name):
        return f"[{name}]" if self.kind == "access" else '"' + name.replace('"', '""') + '"'

    def cursor(self):
        return self.conn.cursor()

    def tables(self):
        """{lower name: real name} of the user tables."""
        cur = self.cursor()
        if self.kind == "sqlite":
            names = [r[0] for r in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
        else:
            names = [r.table_name for r in cur.tables(tableType="TABLE").fetchall()
                     if not r.table_name.lower().startswith("msys")]
        return {n.lower(): n for n in names}

    def columns(self, table):
        """[(name, kind: int | float | text | other)]"""
        cur = self.cursor()
        if self.kind == "sqlite":
            return [(r[1], column_kind(r[2] or "TEXT")) for r in cur.execute(f"PRAGMA table_info({self.q(table)})").fetchall()]
        return [(r.column_name, column_kind(r.type_name or "TEXT")) for r in cur.columns(table=table).fetchall()]

    def rows(self, table, names):
        cur = self.cursor()
        cur.execute(f"SELECT {', '.join(self.q(n) for n in names)} FROM {self.q(table)}")
        return [tuple(r) for r in cur.fetchall()]


def open_side(path: Path, kind: str) -> Side:
    """Connection to a database file (replaced in the tests for Access)."""
    if kind == "sqlite":
        return Side(sqlite3.connect(path), "sqlite")
    import pyodbc
    return Side(pyodbc.connect(f"Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={path};"), "access")


def access_available() -> bool:
    from DatabaseAdapter import test_ms_access_support
    return test_ms_access_support()


def create_access_file(path: Path):
    """Empty Access database, created by the ODBC Access driver of Windows."""
    import ctypes
    if not hasattr(ctypes, "windll"):
        raise RuntimeError("An Access database can only be created on Windows.")
    driver = "Microsoft Access Driver (*.mdb, *.accdb)"
    attributes = f'CREATE_DB="{path}" General\0'
    ok = ctypes.windll.ODBCCP32.SQLConfigDataSourceW(None, 1, driver, attributes)   # 1: ODBC_ADD_DSN
    if not ok or not Path(path).exists():
        raise RuntimeError("The ODBC Access driver could not create the file. You can create an empty "
                           f"database named {Path(path).name} with Microsoft Access, then synchronise.")


# ----------------------------------------------------------------------
# Values and column types
# ----------------------------------------------------------------------
def _norm(value):
    """Value as compared between the two formats."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def target_type(kind, values, dst_kind):
    """Column type for the target: by the declared kind and the values really held."""
    present = [v for v in values if v is not None and v != ""]
    if kind in ("int", "float"):
        ints = all(isinstance(v, int) or (isinstance(v, str) and v.strip().lstrip("-").isdigit())
                   or (isinstance(v, float) and v.is_integer()) for v in present)
        if ints and all(-2 ** 31 <= int(float(v)) < 2 ** 31 for v in present):
            return "LONG" if dst_kind == "access" else "INTEGER"
        try:
            [float(v) for v in present]
            return "DOUBLE" if dst_kind == "access" else "REAL"
        except (TypeError, ValueError):
            pass
    if dst_kind == "access":
        longest = max((len(str(v)) for v in present), default=0)
        return "TEXT(255)" if longest <= TEXT_LIMIT else "MEMO"
    return "TEXT"


def _to_target(value, ctype, dst_kind):
    if value is None:
        return None
    if ctype in ("LONG", "INTEGER"):
        text = _norm(value).strip()
        return int(text) if text else None
    if ctype in ("DOUBLE", "REAL"):
        text = _norm(value).strip()
        return float(text) if text else None
    text = _norm(value)
    if text == "" and dst_kind == "access":
        return None            # Access Text fields may refuse zero-length strings
    return text


# ----------------------------------------------------------------------
# Plan
# ----------------------------------------------------------------------
class ConversionPlan:
    """What a convert or synchronise operation will do (computed without writing)."""

    def __init__(self, src: Side, dst: Side):
        self.src, self.dst = src, dst
        self.src_tables = src.tables()
        self.dst_tables = dst.tables()
        self.create = [t for k, t in self.src_tables.items() if k not in self.dst_tables]
        self.small = [t for k, t in self.src_tables.items() if k != STAMP_TABLE and k in self.dst_tables]
        self.stamp_src = self.src_tables.get(STAMP_TABLE)
        self.stamp_dst = self.dst_tables.get(STAMP_TABLE)
        self.new, self.changed, self.missing = [], [], []
        self.duplicates = False
        self.columns = []
        if self.stamp_src and self.stamp_dst:
            self._compare_stamps()

    def _compare_stamps(self):
        src_cols = self.src.columns(self.stamp_src)
        dst_cols = {n.lower(): n for n, _k in self.dst.columns(self.stamp_dst)}
        self.columns = [(n, dst_cols[n.lower()]) for n, _k in src_cols if n.lower() in dst_cols]
        key = next((i for i, (n, _d) in enumerate(self.columns) if n.lower() == "key"), None)
        if key is None:
            raise ValueError("Stamp_List has no key column.")
        self.key_index = key
        src_rows = self.src.rows(self.stamp_src, [s for s, _d in self.columns])
        dst_rows = self.dst.rows(self.stamp_dst, [d for _s, d in self.columns])
        src_keys = [_norm(r[key]) for r in src_rows]
        dst_keys = [_norm(r[key]) for r in dst_rows]
        self.duplicates = len(set(src_keys)) != len(src_keys) or len(set(dst_keys)) != len(dst_keys)
        dst_by_key = {k: r for k, r in zip(dst_keys, dst_rows)}
        src_set = set(src_keys)
        for k, row in zip(src_keys, src_rows):
            other = dst_by_key.get(k)
            if other is None:
                self.new.append(row)
            elif [_norm(v) for v in row] != [_norm(v) for v in other]:
                self.changed.append(row)
        self.missing = [k for k in dst_keys if k not in src_set]

    @property
    def is_conversion(self):
        return not self.dst_tables

    @property
    def empty(self):
        # records found only in the target count: their deletion can be asked for
        return (not self.create and not self.new and not self.changed and not self.missing
                and not self._small_differ())

    def _small_differ(self):
        for table in self.small:
            names = [n for n, _k in self.src.columns(table)]
            dst_names = {n.lower(): n for n, _k in self.dst.columns(self.dst_tables[table.lower()])}
            common = [n for n in names if n.lower() in dst_names]
            a = sorted(tuple(_norm(v) for v in r) for r in self.src.rows(table, common))
            b = sorted(tuple(_norm(v) for v in r) for r in self.dst.rows(self.dst_tables[table.lower()],
                                                                          [dst_names[n.lower()] for n in common]))
            if a != b:
                return True
        return False

    # ------------------------------------------------------------------
    def apply(self, delete_missing=False, progress=None):
        """Write in the target (one transaction, committed here; rolled back on error)."""
        dst = self.dst
        cur = dst.cursor()
        try:
            for table in self.create:
                self._create_and_copy(table, progress)
            if self.stamp_src and self.stamp_dst:
                if self.duplicates:
                    self._replace(self.stamp_src, self.stamp_dst, progress)     # keys not unique: copied whole
                else:
                    self._sync_stamps(cur, delete_missing, progress)
            for table in self.small:
                self._replace(table, self.dst_tables[table.lower()], progress)
            dst.conn.commit()
        except Exception:
            dst.conn.rollback()
            raise

    def _types(self, table, names, rows):
        kinds = dict(self.src.columns(table))
        return [target_type(kinds.get(n, "text"), [r[i] for r in rows], self.dst.kind) for i, n in enumerate(names)]

    def _create_and_copy(self, table, progress):
        names = [n for n, _k in self.src.columns(table)]
        rows = self.src.rows(table, names)
        types = self._types(table, names, rows)
        cur = self.dst.cursor()
        cur.execute(f"CREATE TABLE {self.dst.q(table)} ("
                    + ", ".join(f"{self.dst.q(n)} {t}" for n, t in zip(names, types)) + ")")
        self._insert(cur, table, names, types, rows, progress)

    def _insert(self, cur, table, names, types, rows, progress):
        sql = (f"INSERT INTO {self.dst.q(table)} ({', '.join(self.dst.q(n) for n in names)}) "
               f"VALUES ({', '.join('?' * len(names))})")
        for i, row in enumerate(rows):
            cur.execute(sql, tuple(_to_target(v, t, self.dst.kind) for v, t in zip(row, types)))
            if progress and i % 200 == 0:
                progress(table, i, len(rows))

    def _dst_types(self, table):
        types = []
        for _n, kind in self.dst.columns(table):
            types.append({"int": "LONG" if self.dst.kind == "access" else "INTEGER",
                          "float": "DOUBLE" if self.dst.kind == "access" else "REAL"}.get(kind, "TEXT"))
        return types

    def _replace(self, src_table, dst_table, progress):
        dst_cols = self.dst.columns(dst_table)
        src_names = {n.lower(): n for n, _k in self.src.columns(src_table)}
        common = [(src_names[n.lower()], n) for n, _k in dst_cols if n.lower() in src_names]
        types = dict(zip([n for n, _k in dst_cols], self._dst_types(dst_table)))
        rows = self.src.rows(src_table, [s for s, _d in common])
        cur = self.dst.cursor()
        cur.execute(f"DELETE FROM {self.dst.q(dst_table)}")
        self._insert(cur, dst_table, [d for _s, d in common], [types[d] for _s, d in common], rows, progress)

    def _sync_stamps(self, cur, delete_missing, progress):
        dst_types = dict(zip([n for n, _k in self.dst.columns(self.stamp_dst)], self._dst_types(self.stamp_dst)))
        names = [d for _s, d in self.columns]
        types = [dst_types[d] for d in names]
        key_name = names[self.key_index]
        key_type = types[self.key_index]
        self._insert(cur, self.stamp_dst, names, types, self.new, progress)
        others = [i for i in range(len(names)) if i != self.key_index]
        sql = (f"UPDATE {self.dst.q(self.stamp_dst)} SET "
               + ", ".join(f"{self.dst.q(names[i])} = ?" for i in others)
               + f" WHERE {self.dst.q(key_name)} = ?")
        for row in self.changed:
            cur.execute(sql, tuple(_to_target(row[i], types[i], self.dst.kind) for i in others)
                        + (_to_target(row[self.key_index], key_type, self.dst.kind),))
        if delete_missing:
            for k in self.missing:
                cur.execute(f"DELETE FROM {self.dst.q(self.stamp_dst)} WHERE {self.dst.q(key_name)} = ?",
                            (_to_target(k, key_type, self.dst.kind),))
