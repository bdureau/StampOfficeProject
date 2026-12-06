"""
ImportExport Module
-------------------
Handles CSV and XLSX import/export logic for stamp catalogues.
"""

import csv
import io
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QRadioButton, QDialogButtonBox,
    QFileDialog, QMessageBox
)

from SDAppLanguage import translator

_ = translator('ImportExport')   # follows live language changes

from DatabaseAdapter import FIELDS

# Columns of the CSV/Excel files: every field of a record, country and Serie included
HEADERS = list(FIELDS)


class CsvDelimiterDialog(QDialog):
    """Dialog to select delimiter for CSV Import/Export (Comma selected by default)."""

    def __init__(self, parent=None, title="CSV Delimiter"):
        super().__init__(parent)
        self.setWindowTitle(_(title))
        self.resize(300, 120)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(_("Select CSV Delimiter:")))

        self.radio_comma = QRadioButton(_("Comma ( , )"))
        self.radio_semicolon = QRadioButton(_("Semicolon ( ; )"))
        self.radio_comma.setChecked(True)

        layout.addWidget(self.radio_comma)
        layout.addWidget(self.radio_semicolon)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn:
            ok_btn.setText(_("OK"))
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn:
            cancel_btn.setText(_("Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def set_delimiter(self, delimiter: str):
        (self.radio_semicolon if delimiter == ";" else self.radio_comma).setChecked(True)

    def get_delimiter(self) -> str:
        return "," if self.radio_comma.isChecked() else ";"


# --------------------------------------------------------------------------
# Reading files
# --------------------------------------------------------------------------
# UTF-8 (with or without BOM) first, then the Windows code page used by Excel
# on a French/Western Windows when it saves "CSV (separator: semicolon)".
CSV_ENCODINGS = ("utf-8-sig", "cp1252")


def read_text_file(file_path: str):
    """Return (text, encoding) of a CSV file, whatever Excel or another tool used."""
    raw = open(file_path, "rb").read()
    for encoding in CSV_ENCODINGS:
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1"     # never fails


def detect_delimiter(text: str) -> str:
    """';' (Excel in French) or ',' according to the header line."""
    first_line = text.splitlines()[0] if text else ""
    return ";" if first_line.count(";") > first_line.count(",") else ","


def _clean(value):
    return str(value).strip() if value is not None else ""


# --------------------------------------------------------------------------
# Import: new records are added, existing records are updated (no duplicates)
# --------------------------------------------------------------------------
FIELD_DEFAULTS = {
    "nbr": "0", "year": "", "type": "Poste", "valuecolor": "", "stampDescription1": "",
    "stampDescription": "", "width": "0", "height": "0", "sequence": "1000",
    "ascii_seq": "1000", "sub_nbr": "", "country": "", "Serie": "",
}


def import_records(parent_window, rows, source_label: str):
    """
    Add or update catalogue records from rows (dicts keyed by the HEADERS names).

    A row is an existing record when its 'key' exists in the database or, for
    files without keys, when a record has the same number, type and sub-number.
    The user chooses to update or to skip existing records; the whole import is
    a single undoable step (Ctrl+Z) and marks the database as modified.
    """
    adapter = parent_window.db_adapter

    # Column names compared without case: NBR, Type, SUB_NBR (Access) are nbr, type, sub_nbr
    by_lower = {name.lower(): name for name in HEADERS}
    rows = [{by_lower.get(str(k).strip().lower(), str(k).strip()): v for k, v in row.items() if k}
            for row in rows]
    found = {k for row in rows for k in row if k in HEADERS}
    if not found:
        QMessageBox.warning(
            parent_window, _("Import Error"),
            _("No column of the file is a catalogue column. The first line must hold the "
              "column names, for example: {names}").format(names=", ".join(HEADERS)))
        return

    # Values of the database itself for new records (its type spelling, its country)
    defaults = dict(FIELD_DEFAULTS, type=adapter.most_common_value("type") or FIELD_DEFAULTS["type"],
                    country=adapter.default_country())
    existing = {str(r[0]): r for r in adapter.get_stamps()}
    by_identity = {(_clean(r[1]), _clean(r[3]), _clean(r[11])): r for r in existing.values()}

    inserts, updates, unchanged = [], [], 0
    next_key = adapter.get_max_key() + 1
    used_keys = set(existing)
    for row in rows:
        row = {k.strip(): v for k, v in row.items() if k}
        if not any(_clean(v) for v in row.values()):
            continue
        raw_key = _clean(row.get("key"))
        old = existing.get(raw_key) if raw_key else None
        if old is None and not raw_key and _clean(row.get("nbr")):
            old = by_identity.get((_clean(row.get("nbr")), _clean(row.get("type", defaults["type"])),
                                   _clean(row.get("sub_nbr"))))
        if old is not None:
            # Existing record: columns absent from the file keep their current value
            new = [str(old[0])]
            for index, name in enumerate(HEADERS[1:], start=1):
                new.append(_clean(row[name]) if name in row else _clean(old[index]))
            new = tuple(new)
            if tuple(_clean(v) for v in old) == new:
                unchanged += 1
            else:
                updates.append((tuple(_clean(v) for v in old), new))
            continue
        key = raw_key if raw_key and raw_key not in used_keys else None
        if key is None:
            while str(next_key) in used_keys:
                next_key += 1
            key = str(next_key)
        used_keys.add(key)
        # New record: sequence and ascii_seq computed from the number (Access GenerateSequence)
        from ClipboardPaste import with_sequence
        inserts.append(with_sequence([key] + [_clean(row[n]) if n in row and row[n] is not None
                                              else defaults[n] for n in HEADERS[1:]]))

    if updates:
        box = QMessageBox(parent_window)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(_("Import"))
        box.setText(_("{new} new record(s) and {existing} record(s) already in the database "
                      "with different values.").format(new=len(inserts), existing=len(updates)))
        box.setInformativeText(_("Do you want to update the existing records with the values of the file?"))
        btn_update = box.addButton(_("Update"), QMessageBox.ButtonRole.AcceptRole)
        btn_skip = box.addButton(_("Add new records only"), QMessageBox.ButtonRole.ActionRole)
        btn_cancel = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_update)
        box.setEscapeButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_cancel or clicked is None:
            return
        if clicked is btn_skip:
            unchanged += len(updates)
            updates = []

    if not inserts and not updates:
        QMessageBox.information(parent_window, _("Import"),
                                _("Nothing to import: all the records are already in the database."))
        return

    # Values that the database would refuse (Access): nothing is imported
    if not parent_window.records_are_valid(inserts + [new for _old, new in updates]):
        return

    from UndoCommands import ImportStampsCommand
    parent_window.undo_stack.push(ImportStampsCommand(parent_window, inserts, updates, _("Import")))
    QMessageBox.information(
        parent_window, _("Import Success"),
        _("{source}: {added} record(s) added, {updated} updated, {skipped} unchanged.").format(
            source=source_label, added=len(inserts), updated=len(updates), skipped=unchanged))


def import_csv(parent_window):
    """Import a CSV file (UTF-8 or Excel/Windows encoding, ';' or ',' separator)."""
    if not parent_window.db_adapter:
        return

    file_path, _filter = QFileDialog.getOpenFileName(
        parent_window, _("Import CSV File"), "", "CSV Files (*.csv);;All Files (*)"
    )
    if not file_path:
        return

    try:
        text, _encoding = read_text_file(file_path)
    except OSError as e:
        QMessageBox.critical(parent_window, _("Import Error"), f"{_('Error importing CSV:')}\n{e}")
        return

    # Separator: detected from the file, confirmed by the user
    dialog = CsvDelimiterDialog(parent_window, title="Import CSV Delimiter")
    dialog.set_delimiter(detect_delimiter(text))
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    delimiter = dialog.get_delimiter()

    try:
        rows = list(csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter))
        import_records(parent_window, rows, "CSV")
    except Exception as e:  # noqa: BLE001 - malformed file
        QMessageBox.critical(parent_window, _("Import Error"), f"{_('Error importing CSV:')}\n{str(e)}")


def export_csv(parent_window):
    """Export current catalogue to CSV file."""
    if not parent_window.db_adapter:
        return

    dialog = CsvDelimiterDialog(parent_window, title="Export CSV Delimiter")
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return

    delimiter = dialog.get_delimiter()

    default_filename = f"{parent_window.current_country}_Catalogue.csv"
    file_path, _filter = QFileDialog.getSaveFileName(
        parent_window, _("Export CSV File"), default_filename, "CSV Files (*.csv)"
    )
    if not file_path:
        return

    stamps = parent_window.db_adapter.get_stamps()

    try:
        # UTF-8 with BOM: Excel opens it with the accents displayed correctly
        with open(file_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=delimiter)
            writer.writerow(HEADERS)
            for row in stamps:
                writer.writerow(list(row))

        QMessageBox.information(parent_window, _("Export Success"), _("Catalogue exported to CSV successfully."))
    except Exception as e:
        QMessageBox.critical(parent_window, _("Export Error"), f"{_('Error exporting CSV:')}\n{str(e)}")


def import_xlsx(parent_window):
    """Import an Excel file: new records are added, existing ones updated."""
    if not parent_window.db_adapter:
        return

    try:
        import openpyxl
    except ImportError:
        QMessageBox.critical(
            parent_window,
            _("Missing Dependency"),
            _("The 'openpyxl' package is required for Excel files.<br>Install it using: <code>pip install openpyxl</code>")
        )
        return

    file_path, _filter = QFileDialog.getOpenFileName(
        parent_window, _("Import Excel File"), "", "Excel Files (*.xlsx);;All Files (*)"
    )
    if not file_path:
        return

    try:
        workbook = openpyxl.load_workbook(file_path, data_only=True)
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))

        if not rows:
            QMessageBox.warning(parent_window, _("Import Error"), _("The selected Excel file is empty."))
            return

        headers = [str(cell).strip() if cell is not None else "" for cell in rows[0]]
        records = []
        for row in rows[1:]:
            if not any(cell is not None and str(cell).strip() for cell in row):
                continue
            records.append({name: row[idx] for idx, name in enumerate(headers) if name and idx < len(row)})
        import_records(parent_window, records, "Excel")
    except Exception as e:  # noqa: BLE001 - malformed file
        QMessageBox.critical(parent_window, _("Import Error"), f"{_('Error importing Excel file:')}\n{str(e)}")


def export_xlsx(parent_window):
    """Export current catalogue to XLSX file."""
    if not parent_window.db_adapter:
        return

    try:
        import openpyxl
    except ImportError:
        QMessageBox.critical(
            parent_window,
            _("Missing Dependency"),
            _("The 'openpyxl' package is required for Excel files.<br>Install it using: <code>pip install openpyxl</code>")
        )
        return

    default_filename = f"{parent_window.current_country}_Catalogue.xlsx"
    file_path, _filter = QFileDialog.getSaveFileName(
        parent_window, _("Export Excel File"), default_filename, "Excel Files (*.xlsx)"
    )
    if not file_path:
        return

    stamps = parent_window.db_adapter.get_stamps()

    try:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = parent_window.current_country or "Catalogue"

        ws.append(HEADERS)
        for row in stamps:
            ws.append(list(row))

        wb.save(file_path)
        QMessageBox.information(parent_window, _("Export Success"), _("Catalogue exported to Excel successfully."))
    except Exception as e:
        QMessageBox.critical(parent_window, _("Export Error"), f"{_('Error exporting Excel file:')}\n{str(e)}")