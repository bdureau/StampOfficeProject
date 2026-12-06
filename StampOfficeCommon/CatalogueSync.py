"""
CatalogueSync - Do the .db and .mdb versions of a country agree?
----------------------------------------------------------------
Each country may exist twice in Databases: France.db (SQLite) and France.mdb
(Access). StampDatabase converts or synchronises one into the other; this
module tells, when an application starts, that the two versions of a country
no longer agree (one was modified after the last synchronisation).

How: Databases/catalogue_sync.json keeps, for each country, the date and size
of both files when they were last known to agree (after a conversion or a
synchronisation in StampDatabase, after a comparison, or when the user chose
"Do not warn again for these versions").

- Both files unchanged since then: nothing to say, nothing is read.
- One of them changed, or no record yet: when Access can be read (pyodbc and
  the Access driver), the records of both files are compared; identical ->
  recorded, different -> reported. Without the Access driver, a change made
  after a recorded synchronisation is reported from the dates of the files.

Author: Boris du Reau
Date: 2026-12-06
"""
import datetime
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from StampOfficeCommon.Catalogue import (ACCESS_EXTENSIONS, NOT_COUNTRIES, access_available, connect,
                                         columns, q)

STATE_FILE = "catalogue_sync.json"
COMPARED_COLUMNS = ("key", "nbr", "sub_nbr", "sequence", "year", "valuecolor", "stampDescription1",
                    "stampDescription", "width", "height", "type")


@dataclass
class Difference:
    country: str
    sqlite_path: Path
    access_path: Path
    newer: Path          # the file modified last
    known: bool          # True: the records were compared; False: from the dates only

    def newer_date(self) -> str:
        return datetime.datetime.fromtimestamp(self.newer.stat().st_mtime).strftime("%d/%m/%Y %H:%M")

    def older(self) -> Path:
        return self.access_path if self.newer == self.sqlite_path else self.sqlite_path


# ----------------------------------------------------------------------------
def pairs(db_dir):
    """{country: (path.db, path.mdb or .accdb)} for the countries present in both formats."""
    db_dir = Path(db_dir)
    if not db_dir.is_dir():
        return {}
    files = {}
    for p in db_dir.iterdir():
        if p.is_file() and p.stem.lower() not in NOT_COUNTRIES:
            files.setdefault(p.stem, {})[p.suffix.lower()] = p
    result = {}
    for country, by_ext in files.items():
        access = next((by_ext[e] for e in ACCESS_EXTENSIONS if e in by_ext), None)
        if ".db" in by_ext and access is not None:
            result[country] = (by_ext[".db"], access)
    return dict(sorted(result.items(), key=lambda kv: kv[0].lower()))


def _file_state(path: Path):
    st = path.stat()
    return [int(st.st_mtime), st.st_size]


def _load(db_dir) -> dict:
    try:
        with open(Path(db_dir) / STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(db_dir, data: dict):
    path = Path(db_dir) / STATE_FILE
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        pass       # read-only folder: the comparison will simply be made again


def record(db_dir, countries=None):
    """The two versions of these countries (all by default) agree as they are now."""
    data = _load(db_dir)
    for country, (sqlite_path, access_path) in pairs(db_dir).items():
        if countries is None or country in countries:
            data[country] = {"db": _file_state(sqlite_path), "access": _file_state(access_path)}
    _save(db_dir, data)


# ----------------------------------------------------------------------------
def _norm(value) -> str:
    """Same text for the same value read from SQLite and from Access
    (12 / 12.0 / Decimal('12'), None / '')."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    try:
        from decimal import Decimal
        if isinstance(value, Decimal) and value == value.to_integral_value():
            return str(int(value))
    except Exception:   # noqa: BLE001
        pass
    return str(value).strip()


def fingerprint(path: Path):
    """Digest of the records of Stamp_List, or None when the file cannot be read."""
    try:
        conn = connect(path)
    except Exception:   # noqa: BLE001 - driver missing, locked file...
        return None
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT {columns(*COMPARED_COLUMNS)} FROM {q('Stamp_List')}")
        rows = sorted("\x1f".join(_norm(v) for v in row) for row in cur.fetchall())
    except Exception:   # noqa: BLE001
        return None
    finally:
        conn.close()
    digest = hashlib.sha1()
    for row in rows:
        digest.update(row.encode("utf-8", "replace"))
        digest.update(b"\x1e")
    return digest.hexdigest()


def check(db_dir, can_read_access=None):
    """[Difference] of the countries whose two versions do not agree."""
    if can_read_access is None:
        can_read_access = access_available()
    data = _load(db_dir)
    differences, agreed = [], []
    for country, (sqlite_path, access_path) in pairs(db_dir).items():
        now = {"db": _file_state(sqlite_path), "access": _file_state(access_path)}
        known = data.get(country)
        if known == now:
            continue
        newer = sqlite_path if sqlite_path.stat().st_mtime >= access_path.stat().st_mtime else access_path
        if can_read_access:
            a, b = fingerprint(sqlite_path), fingerprint(access_path)
            if a is not None and a == b:
                agreed.append(country)
            elif a is not None and b is not None:
                differences.append(Difference(country, sqlite_path, access_path, newer, True))
        elif known:
            # Changed since a recorded agreement; the records cannot be compared here
            changed = sqlite_path if known.get("db") != now["db"] else access_path
            differences.append(Difference(country, sqlite_path, access_path, changed, False))
    if agreed:
        record(db_dir, agreed)
    return differences


# ----------------------------------------------------------------------------
def warn_at_start(parent, db_dir, tr):
    """Message listing the countries whose .db and .mdb versions differ (nothing when
    they all agree). tr: translation function of the calling application."""
    try:
        differences = check(db_dir)
    except Exception:   # noqa: BLE001 - never prevent an application from starting
        return []
    if not differences:
        return differences
    from PyQt6.QtWidgets import QMessageBox, QCheckBox
    lines = []
    for d in differences[:12]:
        lines.append(tr("{country}: {newer} modified on {date}, {older} not updated").format(
            country=d.country, newer=d.newer.name, date=d.newer_date(), older=d.older().name))
    if len(differences) > 12:
        lines.append("…")
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr("SQLite and Access Versions"))
    box.setText(tr("The SQLite (.db) and Access (.mdb) versions of these countries are different:"))
    box.setInformativeText("\n".join(lines) + "\n\n" + tr(
        "In StampDatabase, open the most recent version and use File > Convert to SQLite / Synchronise "
        "(or Convert to Access / Synchronise) to update the other one."))
    chk = QCheckBox(tr("Do not warn again for these versions"))
    box.setCheckBox(chk)
    box.addButton(QMessageBox.StandardButton.Ok)
    box.exec()
    if chk.isChecked():
        record(db_dir, [d.country for d in differences])
    return differences
