"""
SPCatalogue - Stamps without photo
----------------------------------
Lists the stamps of a country database (Databases/<country>.db, or .mdb /
.accdb when pyodbc and the Access driver are installed) whose photo is not in
Photos/<country>, with the name the photo must have (rule shared by the suite,
see PhotoNames.py). A translated database (France_en) uses the photos of its
original (Photos/France).

The list can be filtered by type and exported to Excel, so that you know
which stamps remain to be scanned. A double click copies the expected file
name, to rename a scan.

Author: Boris du Reau
Date: 2026-12-06
"""
from datetime import date
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QGuiApplication
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QPushButton, QFileDialog, QMessageBox, QAbstractItemView, QApplication
)

from StampOfficeCommon.PhotoNames import photo_name, find_photo, photo_target_dir
from StampOfficeCommon.Catalogue import (list_catalogue_files, connect, has_sub_number,
                                         read_stamps as read_catalogue)



# ============================================================================
# Reading the country databases (shared by the suite: StampOfficeCommon/Catalogue.py)
# ============================================================================
def list_databases(db_dir: Path):
    """[(display name, path)] of the country databases of the Databases folder
    ("France", or "France (db)" / "France (mdb)" when both exist)."""
    found = list_catalogue_files(db_dir)
    stems = {}
    for p in found:
        stems.setdefault(p.stem.lower(), []).append(p)
    return [(p.stem if len(stems[p.stem.lower()]) == 1 else f"{p.stem} ({p.suffix.lstrip('.').lower()})", p)
            for p in found]


def read_stamps(path: Path):
    """Records (nbr, sub_nbr, year, type, valuecolor, description1, description),
    in the catalogue order."""
    conn = connect(path)
    try:
        rows = read_catalogue(conn, ("nbr", "sub_nbr", "year", "type", "valuecolor",
                                     "stampDescription1", "stampDescription"))
    finally:
        conn.close()
    return [(r["nbr"], r["sub_nbr"], r["year"], r["type"], r["valuecolor"], r["stampDescription1"],
             r["stampDescription"]) for r in rows]


def missing_photos(stamps, photos_dir: Path, country: str):
    """(missing records + expected file name, number of stamps with a photo)."""
    missing, with_photo = [], 0
    names_in = {}
    for nbr, sub, year, stype, val, desc1, desc in stamps:
        if nbr in (None, ""):
            continue
        name = photo_name(str(nbr), stype, sub)
        if name not in names_in:
            names_in[name] = find_photo(photos_dir, country, name) is not None
        if names_in[name]:
            with_photo += 1
        else:
            missing.append((nbr, sub if has_sub_number(sub) else "", year, stype, val, desc1, desc, name))
    return missing, with_photo


# ============================================================================
# Dialog
# ============================================================================
class MissingPhotosDialog(QDialog):
    """Stamps of a country database that have no photo yet."""

    COLUMNS = ("Yvert N°", "Sub-N°", "Year", "Type", "Value / Color", "Description 1", "Description",
               "Expected file name")

    def __init__(self, db_dir: Path, photos_dir: Path, config, tr, parent=None):
        super().__init__(parent)
        self._ = tr
        self.db_dir, self.photos_dir, self.config = Path(db_dir), Path(photos_dir), config
        self.stamps, self.missing, self.with_photo = [], [], 0
        self.setWindowTitle(self._("Stamps Without Photo"))
        self.resize(1050, 640)

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel(self._("Country database:")))
        self.combo_db = QComboBox()
        for label, path in list_databases(self.db_dir):
            self.combo_db.addItem(label, str(path))
        top.addWidget(self.combo_db, 1)
        top.addWidget(QLabel(self._("Type:")))
        self.combo_type = QComboBox()
        top.addWidget(self.combo_type, 1)
        layout.addLayout(top)

        self.lbl_summary = QLabel()
        self.lbl_summary.setStyleSheet("font-weight: bold;")
        layout.addWidget(self.lbl_summary)
        self.lbl_folder = QLabel()
        self.lbl_folder.setStyleSheet("color: #555;")
        self.lbl_folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.lbl_folder)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels([self._(c) for c in self.COLUMNS])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 80), (1, 60), (2, 55), (3, 120), (4, 150), (6, 160), (7, 170)):
            self.table.setColumnWidth(col, width)
        self.table.setToolTip(self._("Double click: copy the expected file name"))
        self.table.cellDoubleClicked.connect(self._copy_name)
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.lbl_info = QLabel()
        self.lbl_info.setStyleSheet("color: #2b6cb0;")
        buttons.addWidget(self.lbl_info, 1)
        self.btn_folder = QPushButton(self._("Open the Photos Folder"))
        self.btn_folder.clicked.connect(self._open_folder)
        buttons.addWidget(self.btn_folder)
        self.btn_export = QPushButton(self._("Export to Excel..."))
        self.btn_export.clicked.connect(self._export)
        buttons.addWidget(self.btn_export)
        btn_close = QPushButton(self._("Close"))
        btn_close.clicked.connect(self.accept)
        buttons.addWidget(btn_close)
        layout.addLayout(buttons)

        last = config.get("General", "missing_photos_db", fallback="") if config is not None else ""
        idx = self.combo_db.findText(last)
        if idx >= 0:
            self.combo_db.setCurrentIndex(idx)
        self.combo_db.currentIndexChanged.connect(self._load_database)
        self.combo_type.currentIndexChanged.connect(self._fill_table)
        if self.combo_db.count():
            self._load_database()
        else:
            self.lbl_summary.setText(self._("No country database found in:") + f" {self.db_dir}")
            self.btn_export.setEnabled(False)

    def country(self) -> str:
        path = self.combo_db.currentData()
        return Path(path).stem if path else ""

    def _load_database(self):
        path = self.combo_db.currentData()
        if not path:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.stamps = read_stamps(Path(path))
        except Exception as e:  # noqa: BLE001 - locked, damaged, driver missing...
            QApplication.restoreOverrideCursor()
            self.stamps = []
            QMessageBox.warning(self, self._("Stamps Without Photo"),
                                self._("The database could not be read:") + f"\n{path}\n\n{e}")
        else:
            QApplication.restoreOverrideCursor()
        if self.config is not None:
            if not self.config.has_section("General"):
                self.config.add_section("General")
            self.config.set("General", "missing_photos_db", self.combo_db.currentText())
        types = sorted({str(r[3]) for r in self.stamps if r[3] not in (None, "")}, key=str.lower)
        self.combo_type.blockSignals(True)
        self.combo_type.clear()
        self.combo_type.addItem(self._("All"), None)
        for t in types:
            self.combo_type.addItem(t, t)
        self.combo_type.blockSignals(False)
        folder = photo_target_dir(self.photos_dir, self.country())
        self.lbl_folder.setText(self._("Photos looked for in:") + f" {folder}")
        self._fill_table()

    def _fill_table(self):
        stype = self.combo_type.currentData()
        stamps = [r for r in self.stamps if stype is None or str(r[3]) == stype]
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.missing, self.with_photo = missing_photos(stamps, self.photos_dir, self.country())
        finally:
            QApplication.restoreOverrideCursor()
        total = len(self.missing) + self.with_photo
        percent = (100.0 * len(self.missing) / total) if total else 0.0
        self.lbl_summary.setText(self._("{missing} stamp(s) without photo out of {total} ({percent:.1f} %)")
                                 .format(missing=len(self.missing), total=total, percent=percent))
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(self.missing))
        for r, row in enumerate(self.missing):
            for c, value in enumerate(row):
                self.table.setItem(r, c, QTableWidgetItem("" if value is None else str(value)))
        self.table.setUpdatesEnabled(True)
        self.btn_export.setEnabled(bool(self.missing))

    def _copy_name(self, row, _col):
        name = self.missing[row][7]
        QGuiApplication.clipboard().setText(name)
        self.lbl_info.setText(self._("Copied: {name}").format(name=name))

    def _open_folder(self):
        folder = photo_target_dir(self.photos_dir, self.country())
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _export(self):
        country = self.country()
        default = str(Path.home() / f"{self._('Without photo')} {country}.xlsx")
        path, _f = QFileDialog.getSaveFileName(self, self._("Export to Excel..."), default,
                                               f"{self._('Excel Files')} (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            export_missing_to_excel(path, self.missing, [self._(c) for c in self.COLUMNS],
                                    self._("Stamps without photo: {country}").format(country=country),
                                    self.lbl_summary.text() + " — " + date.today().strftime("%d/%m/%Y"),
                                    self._("Stamps without photo"))
        except ImportError:
            QMessageBox.warning(self, self._("Export to Excel..."),
                                self._("The openpyxl module is needed to write Excel files."))
            return
        except PermissionError:
            QMessageBox.warning(self, self._("Export to Excel..."),
                                self._("The file could not be written: it is probably open in Excel.") + f"\n{path}")
            return
        except OSError as e:
            QMessageBox.critical(self, self._("Export to Excel..."), f"{path}\n\n{e}")
            return
        self.lbl_info.setText(self._("Exported: {path}").format(path=path))


def export_missing_to_excel(path, rows, headers, title, subtitle, sheet_title="Sheet"):
    """Title, summary line, then the table with an automatic filter and a frozen header."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]
    ws.cell(row=1, column=1, value=title).font = Font(name="Arial", size=14, bold=True, color="1D6F42")
    ws.cell(row=2, column=1, value=subtitle).font = Font(name="Arial", size=10, color="555555")
    header_row = 4
    for c, text in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=c, value=text)
        cell.font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
        cell.fill = PatternFill(start_color="1D6F42", end_color="1D6F42", fill_type="solid")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    body = Font(name="Arial", size=10)
    for r, row in enumerate(rows, start=header_row + 1):
        for c, value in enumerate(row, start=1):
            ws.cell(row=r, column=c, value="" if value is None else value).font = body
    last = get_column_letter(len(headers))
    ws.auto_filter.ref = f"A{header_row}:{last}{header_row + max(1, len(rows))}"
    ws.freeze_panes = f"A{header_row + 1}"
    for c in range(1, len(headers) + 1):
        values = [headers[c - 1]] + [row[c - 1] for row in rows]
        ws.column_dimensions[get_column_letter(c)].width = min(60, max(10, max(len(str(v or "")) for v in values) + 3))
    wb.save(path)
