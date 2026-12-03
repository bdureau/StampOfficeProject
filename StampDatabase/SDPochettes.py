"""
Mount Boxes (Pochettes) Module
------------------------------
Management of the stamp mount boxes used by Stamp Album: table StampBox of the
master database (Databases/master.db, or master.mdb in Microsoft Access mode).

    StampBox(pochette TEXT, lx REAL, ly REAL)   - name, width and height in mm

Stamp Album finds the box of a stamp by its size (lx = width, ly = height) and
recognises a box by its name "Pochette <width>x<height>": the name is therefore
generated from the size by default (it can still be typed freely).

Changes are made in the dialog and written in one transaction when the user
clicks OK; Cancel leaves the database untouched.

Author: Boris du Reau
"""
import sqlite3
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem, QPushButton,
    QDialogButtonBox, QMessageBox, QHeaderView, QLabel, QAbstractItemView
)

from SDAppLanguage import translator

_ = translator('StampDatabase')   # follows live language changes

COL_NAME, COL_WIDTH, COL_HEIGHT = range(3)
ORIGINAL_ROLE = Qt.ItemDataRole.UserRole   # original name of a row read from the database


def format_mm(value: float) -> str:
    """25.0 -> '25', 25.5 -> '25.5' (format used in the box names)."""
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def default_box_name(width: float, height: float) -> str:
    return f"Pochette {format_mm(width)}x{format_mm(height)}"


def parse_mm(text: str):
    """Size typed by the user ('25', '25,5', '25.5 mm') -> float, or None."""
    text = (text or "").lower().replace("mm", "").replace(",", ".").strip()
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value > 0 else None


class MasterDatabase:
    """Access to the StampBox table of the master database (SQLite or Access)."""

    def __init__(self, db_dir: Path, db_type: str = "sqlite"):
        self.db_type = (db_type or "sqlite").lower()
        if self.db_type == "access":
            import pyodbc
            self.path = db_dir / "master.mdb"
            if not self.path.is_file():
                raise FileNotFoundError(str(self.path))
            self.conn = pyodbc.connect(
                f"Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={self.path};")
        else:
            self.path = db_dir / "master.db"
            # First use on a new installation: the Databases folder may not exist yet
            db_dir.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(self.path)
            self.conn.execute("CREATE TABLE IF NOT EXISTS StampBox "
                              "(pochette TEXT PRIMARY KEY, lx REAL, ly REAL)")
            self.conn.commit()

    def load(self):
        cur = self.conn.cursor()
        cur.execute("SELECT pochette, lx, ly FROM StampBox ORDER BY lx, ly")
        return [(str(name), float(lx or 0), float(ly or 0)) for name, lx, ly in cur.fetchall()
                if name is not None]

    def apply(self, deleted, updated, inserted):
        """Write all the changes in one transaction (rolled back on error)."""
        cur = self.conn.cursor()
        try:
            for name in deleted:
                cur.execute("DELETE FROM StampBox WHERE pochette = ?", (name,))
            for original, name, lx, ly in updated:
                cur.execute("UPDATE StampBox SET pochette = ?, lx = ?, ly = ? WHERE pochette = ?",
                            (name, lx, ly, original))
            for name, lx, ly in inserted:
                cur.execute("INSERT INTO StampBox (pochette, lx, ly) VALUES (?, ?, ?)", (name, lx, ly))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    def close(self):
        self.conn.close()


class PochettesDialog(QDialog):
    """List, add, modify and delete the mount boxes."""

    def __init__(self, db_dir: Path, db_type: str = "sqlite", parent=None):
        super().__init__(parent)
        self.setWindowTitle(_("Mount boxes (pochettes)"))
        self.resize(520, 560)
        self.master = None
        self._loading = False

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(_("Mount boxes offered by Stamp Album. Sizes in millimetres; "
                                  "the name follows the size unless you type another one.")))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([_("Name"), _("Width (mm)"), _("Height (mm)")])
        self.table.horizontalHeader().setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table)

        buttons_row = QHBoxLayout()
        self.btn_add = QPushButton(_("Add"))
        self.btn_add.clicked.connect(self._add_row)
        self.btn_delete = QPushButton(_("Delete"))
        self.btn_delete.clicked.connect(self._delete_rows)
        buttons_row.addWidget(self.btn_add)
        buttons_row.addWidget(self.btn_delete)
        buttons_row.addStretch()
        layout.addLayout(buttons_row)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        layout.addWidget(bb)

        self.deleted = []   # original names of rows removed from the table
        try:
            self.master = MasterDatabase(Path(db_dir), db_type)
            rows = self.master.load()
        except Exception as e:  # noqa: BLE001 - missing file, driver, unexpected schema
            QMessageBox.critical(parent, _("Mount boxes (pochettes)"),
                                 _("The master database could not be opened:") + f"\n{e}")
            rows = []
            for widget in (self.table, self.btn_add, self.btn_delete):
                widget.setEnabled(False)
            bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self._loading = True
        for name, lx, ly in rows:
            self._insert_row(name, lx, ly, original=name)
        self._loading = False

    # -------------------------------------------------------------- table
    def _insert_row(self, name, lx, ly, original=None):
        row = self.table.rowCount()
        self.table.insertRow(row)
        name_item = QTableWidgetItem(name)
        name_item.setData(ORIGINAL_ROLE, original)
        self.table.setItem(row, COL_NAME, name_item)
        for col, value in ((COL_WIDTH, lx), (COL_HEIGHT, ly)):
            item = QTableWidgetItem(format_mm(value))
            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, col, item)
        return row

    def _add_row(self):
        self._loading = True
        row = self._insert_row(default_box_name(25, 30), 25, 30)
        self._loading = False
        self.table.setCurrentCell(row, COL_WIDTH)
        self.table.editItem(self.table.item(row, COL_WIDTH))

    def _delete_rows(self):
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            return
        if QMessageBox.question(
                self, _("Delete"),
                _("Delete {n} mount box(es)? Albums already created keep their stamps "
                  "and sizes.").format(n=len(rows))) != QMessageBox.StandardButton.Yes:
            return
        for row in rows:
            original = self.table.item(row, COL_NAME).data(ORIGINAL_ROLE)
            if original:
                self.deleted.append(original)
            self.table.removeRow(row)

    def _on_item_changed(self, item):
        """Size changed: the name follows if it was the automatic one."""
        if self._loading or item.column() == COL_NAME:
            return
        row = item.row()
        name_item = self.table.item(row, COL_NAME)
        width = parse_mm(self.table.item(row, COL_WIDTH).text())
        height = parse_mm(self.table.item(row, COL_HEIGHT).text())
        if name_item is None or width is None or height is None:
            return
        current = name_item.text().strip()
        if not current or current.lower().startswith("pochette "):
            self._loading = True
            name_item.setText(default_box_name(width, height))
            self._loading = False

    # -------------------------------------------------------------- save
    def _collect(self):
        """Validated rows [(original, name, lx, ly)], or None after an error message."""
        rows, names = [], set()
        for row in range(self.table.rowCount()):
            name = self.table.item(row, COL_NAME).text().strip()
            width = parse_mm(self.table.item(row, COL_WIDTH).text())
            height = parse_mm(self.table.item(row, COL_HEIGHT).text())
            if not name or width is None or height is None:
                self.table.setCurrentCell(row, COL_NAME if not name else COL_WIDTH)
                QMessageBox.warning(self, _("Mount boxes (pochettes)"),
                                    _("Line {n}: a name and sizes greater than 0 are required.").format(n=row + 1))
                return None
            if name.lower() in names:
                self.table.setCurrentCell(row, COL_NAME)
                QMessageBox.warning(self, _("Mount boxes (pochettes)"),
                                    _("The name '{name}' is used twice.").format(name=name))
                return None
            names.add(name.lower())
            rows.append((self.table.item(row, COL_NAME).data(ORIGINAL_ROLE), name, width, height))
        return rows

    def accept(self):
        if self.master is None:
            return super().reject()
        rows = self._collect()
        if rows is None:
            return
        original = {name: (lx, ly) for name, lx, ly in self.master.load()}
        # Renamed rows are written as delete + insert to avoid name swaps colliding
        updated, inserted, deleted = [], [], list(self.deleted)
        for orig, name, lx, ly in rows:
            if orig is None:
                inserted.append((name, lx, ly))
            elif orig != name:
                deleted.append(orig)
                inserted.append((name, lx, ly))
            elif original.get(orig) != (lx, ly):
                updated.append((orig, name, lx, ly))
        try:
            self.master.apply(deleted, updated, inserted)
        except Exception as e:  # noqa: BLE001 - constraint, locked file...
            QMessageBox.critical(self, _("Mount boxes (pochettes)"),
                                 _("The changes could not be saved:") + f"\n{e}")
            return
        self.master.close()
        super().accept()

    def reject(self):
        if self.master is not None:
            self.master.close()
        super().reject()
