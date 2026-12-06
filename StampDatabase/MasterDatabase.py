"""
MasterDatabase Module
---------------------
Access to the master database of StampOffice (Databases/master.db, or
master.mdb in Microsoft Access mode), shared by the Glossary and Mount boxes
tabs of StampDatabase:

    glossary  (key, category, subcategory, french, translation, language, notes, source)
              French -> other languages; category = section (Glossaire, Types, Couleurs),
              language = ISO 639-1 code of the translation (en, de, es...)
    StampBox  (id, pochette, designation, LX, LY)   mount boxes used by Stamp Album

The tabs keep their changes in memory; a save writes the whole table again in
one transaction (rolled back on error), so the two tabs stay independent.
"""

import datetime
import shutil
import sqlite3
from pathlib import Path

GLOSSARY_COLUMNS = ["key", "category", "subcategory", "french", "translation", "language", "notes", "source"]
STAMPBOX_COLUMNS = ["id", "pochette", "designation", "LX", "LY"]
INT_COLUMNS = {"key", "id", "lx", "ly"}

# Maximum lengths (Access Text fields; also checked for SQLite to keep both alike)
GLOSSARY_SIZES = {"category": 50, "subcategory": 50, "french": 255, "translation": 255,
                  "language": 10, "notes": 255, "source": 50}
STAMPBOX_SIZES = {"pochette": 50, "designation": 50}

SECTIONS = ("Glossaire", "Types", "Couleurs")

_SQLITE_GLOSSARY = """
    CREATE TABLE glossary (
        key INTEGER PRIMARY KEY,
        category TEXT NOT NULL,      -- section: Glossaire, Types, Couleurs
        subcategory TEXT,            -- category inside the section
        french TEXT NOT NULL,        -- base language
        translation TEXT,            -- empty while not translated yet
        language TEXT NOT NULL,      -- ISO 639-1 code of the translation
        notes TEXT,
        source TEXT)
"""
_SQLITE_GLOSSARY_INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS glossary_unique ON glossary "
    "(category COLLATE NOCASE, french COLLATE NOCASE, language COLLATE NOCASE)",
    "CREATE INDEX IF NOT EXISTS glossary_language ON glossary (language, category)",
)
_ACCESS_GLOSSARY = (
    "CREATE TABLE [glossary] ([key] LONG CONSTRAINT pk_glossary PRIMARY KEY, "
    "[category] TEXT(50) NOT NULL, [subcategory] TEXT(50), [french] TEXT(255) NOT NULL, "
    "[translation] TEXT(255), [language] TEXT(10) NOT NULL, [notes] TEXT(255), [source] TEXT(50))"
)
_ACCESS_GLOSSARY_INDEXES = (
    "CREATE UNIQUE INDEX idx_glossary_unique ON [glossary] ([category], [french], [language])",
    "CREATE INDEX idx_glossary_language ON [glossary] ([language], [category])",
)


class MasterDatabase:
    """Connection to the master database (SQLite or Access)."""

    def __init__(self, db_dir: Path, db_type: str = "sqlite"):
        self.db_dir = Path(db_dir)
        self.db_type = (db_type or "sqlite").lower()
        if self.db_type == "access":
            import pyodbc
            self.path = self.db_dir / "master.mdb"
            if not self.path.is_file():
                raise FileNotFoundError(str(self.path))
            self.conn = pyodbc.connect(
                f"Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={self.path};")
        else:
            self.path = self.db_dir / "master.db"
            # First use on a new installation: the Databases folder may not exist yet
            self.db_dir.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(self.path)
            self.conn.execute("CREATE TABLE IF NOT EXISTS StampBox "
                              "(id INTEGER, pochette TEXT, designation TEXT, LX INTEGER, LY INTEGER)")
            self.conn.commit()

    # ------------------------------------------------------------------
    def q(self, name: str) -> str:
        return f"[{name}]" if self.db_type == "access" else '"' + name.replace('"', '""') + '"'

    def columns(self, table: str):
        """Real column names of a table, or None if it does not exist."""
        cur = self.conn.cursor()
        try:
            if self.db_type == "sqlite":
                names = [row[1] for row in cur.execute(f"PRAGMA table_info({self.q(table)})").fetchall()]
                return names or None
            cur.execute(f"SELECT * FROM {self.q(table)} WHERE 1=0")
            return [c[0] for c in cur.description]
        except Exception:
            return None

    def glossary_state(self) -> str:
        """'missing', 'old' (column english of the first version) or 'ok'."""
        names = self.columns("glossary")
        if names is None:
            return "missing"
        lower = {n.lower() for n in names}
        if "language" in lower and "translation" in lower:
            return "ok"
        if "english" in lower:
            return "old"
        raise ValueError("The table glossary has unexpected columns: " + ", ".join(names))

    def create_glossary(self):
        """Empty glossary table (committed by the next save)."""
        cur = self.conn.cursor()
        if self.db_type == "sqlite":
            cur.execute(_SQLITE_GLOSSARY)
            for sql in _SQLITE_GLOSSARY_INDEXES:
                cur.execute(sql)
        else:
            cur.execute(_ACCESS_GLOSSARY)
            for sql in _ACCESS_GLOSSARY_INDEXES:
                cur.execute(sql)

    def migrate_glossary(self):
        """First version (column english) -> translation + language = 'en'. Committed here."""
        cur = self.conn.cursor()
        try:
            if self.db_type == "sqlite":
                cur.execute("ALTER TABLE glossary RENAME TO glossary_v1")
                for (name,) in cur.execute(
                        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='glossary_v1' "
                        "AND sql IS NOT NULL").fetchall():
                    cur.execute(f"DROP INDEX {self.q(name)}")
                cur.execute(_SQLITE_GLOSSARY)
                cur.execute("INSERT INTO glossary (key, category, subcategory, french, translation, language, "
                            "notes, source) SELECT key, category, subcategory, french, english, 'en', notes, "
                            "source FROM glossary_v1")
                cur.execute("DROP TABLE glossary_v1")
                for sql in _SQLITE_GLOSSARY_INDEXES:
                    cur.execute(sql)
            else:
                cur.execute("ALTER TABLE [glossary] ADD COLUMN [translation] TEXT(255)")
                cur.execute("ALTER TABLE [glossary] ADD COLUMN [language] TEXT(10)")
                cur.execute("UPDATE [glossary] SET [translation] = [english], [language] = 'en'")
                cur.execute("ALTER TABLE [glossary] DROP COLUMN [english]")
                try:
                    cur.execute(_ACCESS_GLOSSARY_INDEXES[0])
                    cur.execute(_ACCESS_GLOSSARY_INDEXES[1])
                except Exception:
                    pass        # an index that already exists
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    # ------------------------------------------------------------------
    def load(self, table: str, wanted, order_by=()):
        """Rows of a table as dicts {wanted column: text} ('' for NULL or a missing column)."""
        present = {n.lower(): n for n in (self.columns(table) or [])}
        if not present:
            return []
        selected = [present[w.lower()] for w in wanted if w.lower() in present]
        order = [self.q(present[o.lower()]) for o in order_by if o.lower() in present]
        sql = f"SELECT {', '.join(self.q(c) for c in selected)} FROM {self.q(table)}"
        if order:
            sql += " ORDER BY " + ", ".join(order)
        cur = self.conn.cursor()
        cur.execute(sql)
        rows = []
        for values in cur.fetchall():
            record = {w: "" for w in wanted}
            for name, value in zip(selected, values):
                key = next(w for w in wanted if w.lower() == name.lower())
                if value is None:
                    text = ""
                elif isinstance(value, float) and value.is_integer():
                    text = str(int(value))
                else:
                    text = str(value)
                record[key] = text
            rows.append(record)
        return rows

    def _value(self, column: str, text):
        if column.lower() in INT_COLUMNS:
            text = "" if text is None else str(text).strip()
            return int(text) if text else None
        text = "" if text is None else str(text)
        if text == "" and self.db_type == "access":
            return None          # Access Text fields may refuse zero-length strings
        return text

    def replace_all(self, table: str, wanted, rows):
        """Write the whole table again (delete + insert) in one transaction."""
        present = {n.lower(): n for n in (self.columns(table) or [])}
        columns = [present[w.lower()] for w in wanted if w.lower() in present]
        keys = [w for w in wanted if w.lower() in present]
        cur = self.conn.cursor()
        try:
            cur.execute(f"DELETE FROM {self.q(table)}")
            sql = (f"INSERT INTO {self.q(table)} ({', '.join(self.q(c) for c in columns)}) "
                   f"VALUES ({', '.join('?' * len(columns))})")
            for row in rows:
                cur.execute(sql, tuple(self._value(k, row.get(k, "")) for k in keys))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def backup(self, keep: int = 10) -> Path:
        """Copy of the database as last saved, in Databases/Backup ('master <date> <time>')."""
        folder = self.db_dir / "Backup"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H-%M-%S")
        target = folder / f"master {stamp}{self.path.suffix}"
        if self.db_type == "sqlite":
            source = sqlite3.connect(self.path, timeout=5)
            destination = sqlite3.connect(target)
            try:
                source.backup(destination)
            finally:
                destination.close()
                source.close()
        else:
            shutil.copy2(self.path, target)
        olds = sorted(folder.glob(f"master ????-??-?? ??-??-??{self.path.suffix}"))
        for old in olds[:-keep]:
            try:
                old.unlink()
            except OSError:
                pass
        return target

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass
