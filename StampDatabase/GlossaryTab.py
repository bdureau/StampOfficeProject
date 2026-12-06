"""
GlossaryTab Module
------------------
Tab "Glossary" of StampDatabase: maintenance of the table glossary of the
master database (French terms and their translations).

    section (category)   Glossaire, Types or Couleurs
    category (subcategory) inside the section (Pays et territoire, Nuance...)
    french               term in French, the base language
    translation          translation (may stay empty while being prepared)
    language             ISO 639-1 code of the translation (en, de, es...)

One translation per section + French term + language.
"""

import csv
import re
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QComboBox, QLineEdit, QCheckBox, QPushButton,
                             QMessageBox, QFileDialog)

from MasterDatabase import GLOSSARY_COLUMNS, GLOSSARY_SIZES, SECTIONS
from TableEditor import TableEditor, Column, UID
from SDAppLanguage import translator

_ = translator('StampDatabase')   # follows live language changes

COMMON_LANGUAGES = ("en", "de", "es", "it", "nl", "pt")
# Column of a translation in the Excel glossary workbook -> language code
LANGUAGE_HEADERS = {"english": "en", "anglais": "en", "deutsch": "de", "german": "de", "allemand": "de",
                    "español": "es", "espanol": "es", "spanish": "es", "espagnol": "es",
                    "italiano": "it", "italian": "it", "italien": "it", "nederlands": "nl", "dutch": "nl",
                    "néerlandais": "nl", "português": "pt", "portuguese": "pt", "portugais": "pt"}
# Header names recognised in an imported file -> column
HEADER_NAMES = {
    "category": "category", "section": "category",
    "subcategory": "subcategory", "catégorie": "subcategory", "categorie": "subcategory",
    "french": "french", "français": "french", "francais": "french",
    "translation": "translation", "traduction": "translation",
    "language": "language", "langue": "language",
    "notes": "notes", "note": "notes", "source": "source",
}


class GlossaryTab(TableEditor):
    table_name = "glossary"
    table_columns = GLOSSARY_COLUMNS

    def __init__(self, config_manager, parent=None):
        columns = [
            Column("category", lambda: _("Section"), required=True, max_len=GLOSSARY_SIZES["category"],
                   choices=lambda row: list(SECTIONS), choices_editable=False, width=95),
            Column("subcategory", lambda: _("Category"), max_len=GLOSSARY_SIZES["subcategory"],
                   choices=self._subcategories_for, width=190),
            Column("french", lambda: _("French"), required=True, max_len=GLOSSARY_SIZES["french"], width=220),
            Column("translation", lambda: _("Translation"), max_len=GLOSSARY_SIZES["translation"], width=220),
            Column("language", lambda: _("Language"), required=True, max_len=GLOSSARY_SIZES["language"],
                   choices=lambda row: self._languages(), width=70),
            Column("notes", lambda: _("Notes"), max_len=GLOSSARY_SIZES["notes"], width=260),
            Column("source", lambda: _("Source"), max_len=GLOSSARY_SIZES["source"], width=150),
        ]
        super().__init__(columns, parent)
        self.config = config_manager
        self.master = None
        self.table_missing = False

        # --- filter bar ---
        bar = QHBoxLayout()
        self.lbl_section = QLabel()
        self.combo_section = QComboBox()
        self.lbl_category = QLabel()
        self.combo_category = QComboBox()
        self.combo_category.setMinimumWidth(180)
        self.lbl_language = QLabel()
        self.combo_language = QComboBox()
        self.lbl_search = QLabel()
        self.edit_search = QLineEdit()
        self.edit_search.setClearButtonEnabled(True)
        for widget in (self.lbl_section, self.combo_section, self.lbl_category, self.combo_category,
                       self.lbl_language, self.combo_language, self.lbl_search):
            bar.addWidget(widget)
        bar.addWidget(self.edit_search, stretch=1)
        self.top_layout.addLayout(bar)

        bar2 = QHBoxLayout()
        self.chk_untranslated = QCheckBox()
        self.lbl_count = QLabel()
        self.btn_prepare = QPushButton()
        self.btn_import = QPushButton()
        self.btn_export = QPushButton()
        bar2.addWidget(self.chk_untranslated)
        bar2.addWidget(self.lbl_count)
        bar2.addStretch(1)
        for b in (self.btn_prepare, self.btn_import, self.btn_export):
            bar2.addWidget(b)
        self.top_layout.addLayout(bar2)
        self.lbl_info = QLabel()
        self.lbl_info.setStyleSheet("color: #975a16;")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.hide()
        self.top_layout.addWidget(self.lbl_info)

        self.combo_section.currentIndexChanged.connect(self._on_section_changed)
        self.combo_category.currentIndexChanged.connect(self._apply_filters)
        self.combo_language.currentIndexChanged.connect(self._apply_filters)
        self.edit_search.textChanged.connect(self._apply_filters)
        self.chk_untranslated.toggled.connect(self._apply_filters)
        self.btn_prepare.clicked.connect(self.prepare_language)
        self.btn_import.clicked.connect(self.import_file)
        self.btn_export.clicked.connect(self.export_file)
        self.model.rowsInserted.connect(self._update_count)
        self.model.rowsRemoved.connect(self._update_count)
        self.model.modelReset.connect(self._update_count)
        self.model.dataChanged.connect(lambda *a: self._refresh_lists())
        self.proxy.accept = self._accept
        self.retranslate()
        self.set_column_widths(self._int_list(self.config.get_setting("glossary_column_widths")))

    @staticmethod
    def _int_list(text):
        try:
            return [int(x) for x in (text or "").split(",") if x.strip()]
        except ValueError:
            return []

    # ------------------------------------------------------------------ texts
    def retranslate(self):
        super().retranslate()
        self.lbl_section.setText(_("Section:"))
        self.lbl_category.setText(_("Category:"))
        self.lbl_language.setText(_("Language:"))
        self.lbl_search.setText(_("Search:"))
        self.edit_search.setPlaceholderText(_("French term or translation"))
        self.chk_untranslated.setText(_("Only the terms without translation"))
        self.btn_prepare.setText(_("Prepare a Language..."))
        self.btn_prepare.setToolTip(_("Adds, for every French term, a line to translate in the chosen language."))
        self.btn_import.setText(_("Import..."))
        self.btn_export.setText(_("Export..."))
        self.view.verticalHeader().setToolTip(
            _("Row *: type a value or paste rows copied in Excel or Access (Ctrl+V) to add lines."))
        self._refresh_lists()
        self._update_count()

    # ------------------------------------------------------------------ data
    def set_master(self, master, table_missing=False, message=""):
        """Rows of the master database (None: tab unavailable, with the message)."""
        self.master = master
        self.table_missing = table_missing
        rows = [] if master is None or table_missing else master.load("glossary", GLOSSARY_COLUMNS, ("key",))
        self.load(rows)
        self.setEnabled(master is not None)
        if message:
            self.lbl_info.setText(message)
            self.lbl_info.show()
        else:
            self.lbl_info.hide()
        self._restore_filters()

    def _restore_filters(self):
        self._refresh_lists()
        for combo, key in ((self.combo_section, "glossary_section"), (self.combo_language, "glossary_language")):
            value = self.config.get_setting(key)
            index = combo.findData(value) if value else 0
            combo.setCurrentIndex(max(index, 0))
        self._apply_filters()

    def remember_filters(self):
        self.config.save_setting(glossary_section=self.combo_section.currentData() or "",
                                 glossary_language=self.combo_language.currentData() or "",
                                 glossary_column_widths=",".join(str(w) for w in self.column_widths()))

    # ------------------------------------------------------------------ lists
    def _languages(self):
        present = sorted({r["language"] for r in self.model.rows if r["language"]})
        return present + [c for c in COMMON_LANGUAGES if c not in present]

    def _subcategories_for(self, row):
        section = (row or {}).get("category", "")
        return sorted({r["subcategory"] for r in self.model.rows
                       if r["subcategory"] and (not section or r["category"] == section)})

    def _refill(self, combo, items):
        """items: [(text, data)] after 'All'; keeps the current choice."""
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(_("All"), "")
        for text, data in items:
            combo.addItem(text, data)
        index = combo.findData(current) if current else 0
        combo.setCurrentIndex(max(index, 0))
        combo.blockSignals(False)

    def _refresh_lists(self):
        self._refill(self.combo_section, [(s, s) for s in SECTIONS])
        self._refill(self.combo_language, [(c, c) for c in self._languages()])
        self._refill(self.combo_category, [(s, s) for s in self._subcategories_for(
            {"category": self.combo_section.currentData() or ""})])
        self.btn_prepare.setEnabled(bool(self.combo_language.currentData()))

    def _on_section_changed(self):
        self._refill(self.combo_category, [(s, s) for s in self._subcategories_for(
            {"category": self.combo_section.currentData() or ""})])
        self._apply_filters()

    # ------------------------------------------------------------------ filters
    def _accept(self, row):
        section = self.combo_section.currentData()
        category = self.combo_category.currentData()
        language = self.combo_language.currentData()
        if section and row["category"] != section:
            return False
        if category and row["subcategory"] != category:
            return False
        if language and row["language"] != language:
            return False
        if self.chk_untranslated.isChecked() and row["translation"].strip():
            return False
        text = self.edit_search.text().strip().lower()
        if text and text not in row["french"].lower() and text not in row["translation"].lower():
            return False
        return True

    def _apply_filters(self, *_args):
        self.btn_prepare.setEnabled(bool(self.combo_language.currentData()))
        self.proxy.refilter()
        self._update_count()

    def _update_count(self, *_args):
        shown = max(self.proxy.rowCount() - (1 if self.model.active else 0), 0)
        self.lbl_count.setText(_("{shown} line(s) shown out of {total}").format(
            shown=shown, total=len(self.model.rows)))

    # ------------------------------------------------------------------ hooks
    def new_row_defaults(self):
        return {"category": self.combo_section.currentData() or "Glossaire",
                "subcategory": self.combo_category.currentData() or "",
                "language": self.combo_language.currentData() or "en"}

    def duplicate_key(self, row):
        if not row.get("french"):
            return None
        return (row.get("category", "").strip().lower(), row["french"].strip().lower(),
                row.get("language", "").strip().lower())

    def validate(self, rows):
        problems = []
        for number, row in enumerate(rows, start=1):
            if row["language"] and not re.fullmatch(r"[a-z]{2}", row["language"]):
                problems.append(_("Line {row}: the language must be a two-letter code such as en or de ('{value}').").format(
                    row=number, value=row["language"]))
        return problems

    # ------------------------------------------------------------------ save
    def ensure_table(self):
        if self.table_missing:
            self.master.create_glossary()
            self.table_missing = False

    def before_save(self, rows):
        """New lines get the next free keys (kept in the table for the next saves)."""
        used = [int(r["key"]) for r in self.model.rows if str(r.get("key", "")).isdigit()]
        next_key = max(used, default=0) + 1
        for model_row in self.model.rows:
            if not str(model_row.get("key", "")).isdigit():
                model_row["key"] = str(next_key)
                next_key += 1
        return self.rows()

    # ------------------------------------------------------------------ merging
    def merge(self, values_list, text, ask=True):
        """New lines are added; a line whose section + French term + language already exists
        updates the existing one (after confirmation). One undo step."""
        by_key = {self.duplicate_key(r): r for r in self.model.rows}
        new, updates, unchanged, seen = [], [], 0, set()
        for values in values_list:
            values = {k: (v or "").strip() for k, v in values.items()}
            if values.get("language"):
                values["language"] = values["language"].lower()
            key = self.duplicate_key(values)
            if key is None or key in seen:
                continue
            seen.add(key)
            existing = by_key.get(key)
            if existing is None:
                new.append(values)
                continue
            changes = {c: values[c] for c in ("subcategory", "translation", "notes", "source")
                       if values.get(c) and values[c] != existing.get(c, "")}
            if changes:
                updates.append((existing[UID], changes))
            else:
                unchanged += 1
        if not new and not updates:
            QMessageBox.information(self, _("Glossary"), _("Nothing new: every line is already in the glossary."))
            return
        if ask or updates:
            choice = self.ask_merge(len(new), len(updates), unchanged)
            if choice is None:
                return
            if choice == "new":
                updates = []
        self.apply_changes(new, updates, text)
        self.message.emit(_("{new} line(s) added, {updated} updated (Ctrl+Z to cancel).").format(
            new=len(new), updated=len(updates)))

    def ask_merge(self, new, updated, same):
        """'all' (add and update), 'new' (add only) or None (cancel)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(_("Glossary"))
        box.setText(_("{new} new line(s), {updated} existing line(s) with another translation, "
                      "{same} line(s) already identical.").format(new=new, updated=updated, same=same))
        btn_all = box.addButton(_("Add and update"), QMessageBox.ButtonRole.AcceptRole)
        btn_new = box.addButton(_("Add the new lines only"), QMessageBox.ButtonRole.ActionRole) if updated else None
        btn_cancel = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_all)
        box.setEscapeButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_all:
            return "all"
        if btn_new is not None and clicked is btn_new:
            return "new"
        return None

    def paste_rows_ready(self, values_list):
        self.merge(values_list, _("Paste"), ask=False)

    # ------------------------------------------------------------------ language
    def prepare_language(self):
        """A line to translate, in the chosen language, for every French term that has none."""
        language = self.combo_language.currentData()
        if not language:
            return
        have = {(r["category"].lower(), r["french"].lower()) for r in self.model.rows if r["language"] == language}
        missing, seen = [], set()
        for r in self.model.rows:
            key = (r["category"].lower(), r["french"].lower())
            if key in have or key in seen:
                continue
            seen.add(key)
            missing.append({"category": r["category"], "subcategory": r["subcategory"], "french": r["french"],
                            "translation": "", "language": language, "notes": "", "source": r["source"]})
        if not missing:
            QMessageBox.information(self, _("Prepare a Language..."),
                                    _("Every French term already has a line in this language."))
            return
        reply = QMessageBox.question(
            self, _("Prepare a Language..."),
            _("{count} line(s) to translate will be added in the language '{language}'. Continue?").format(
                count=len(missing), language=language),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.add_rows(missing, _("Prepare a Language..."))
        self.chk_untranslated.setChecked(True)

    # ------------------------------------------------------------------ import / export
    def import_file(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, _("Import a Glossary"), "", _("Excel or CSV files (*.xlsx *.xls *.csv)"))
        if not path:
            return
        try:
            values_list = read_glossary_file(Path(path))
        except ImportError as e:
            QMessageBox.critical(self, _("Import a Glossary"),
                                 _("Reading .xls files needs the package xlrd: pip install xlrd") + f"\n{e}")
            return
        except Exception as e:  # noqa: BLE001 - unreadable file
            QMessageBox.critical(self, _("Import a Glossary"), _("The file could not be read:") + f"\n{e}")
            return
        if not values_list:
            QMessageBox.warning(self, _("Import a Glossary"),
                                _("No glossary line found. The file needs at least the columns Section (or one "
                                  "sheet per section), Français and Traduction + Langue (or English)."))
            return
        self.merge(values_list, _("Import a Glossary"))

    def export_file(self):
        path, _filter = QFileDialog.getSaveFileName(
            self, _("Export the Glossary"), "glossary.xlsx", _("Excel files (*.xlsx);;CSV files (*.csv)"))
        if not path:
            return
        rows = []
        for r in range(self.proxy.rowCount()):
            row = self.proxy.index(r, 0).data(Qt.ItemDataRole.UserRole)
            if row:
                rows.append(row)
        headers = [c.header() for c in self.columns]
        names = [c.name for c in self.columns]
        try:
            if path.lower().endswith(".csv"):
                with open(path, "w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f, delimiter=";")
                    writer.writerow(headers)
                    for row in rows:
                        writer.writerow([row.get(n, "") for n in names])
            else:
                from openpyxl import Workbook
                from openpyxl.styles import Font
                wb = Workbook()
                ws = wb.active
                ws.title = "glossary"
                ws.append(headers)
                for row in rows:
                    ws.append([row.get(n, "") for n in names])
                for cell in ws[1]:
                    cell.font = Font(bold=True)
                ws.freeze_panes = "A2"
                for i, c in enumerate(self.columns, start=1):
                    ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = max(10, c.width // 7)
                wb.save(path)
        except Exception as e:  # noqa: BLE001 - file open in Excel...
            QMessageBox.critical(self, _("Export the Glossary"), _("The file could not be written:") + f"\n{e}")
            return
        self.message.emit(_("{count} line(s) exported to {name}.").format(count=len(rows), name=Path(path).name))


# ----------------------------------------------------------------------
# Reading of a glossary file
# ----------------------------------------------------------------------
def _sheets(path: Path):
    """[(sheet name, rows of cells as texts)]"""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        text = path.read_text(encoding="utf-8-sig")
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,\t")
        return [(path.stem, [list(r) for r in csv.reader(text.splitlines(), dialect)])]
    if suffix == ".xls":
        import xlrd
        book = xlrd.open_workbook(str(path))
        return [(s.name, [[str(v) if v != "" else "" for v in s.row_values(i)] for i in range(s.nrows)])
                for s in book.sheets()]
    from openpyxl import load_workbook
    book = load_workbook(path, read_only=True, data_only=True)
    result = []
    for ws in book.worksheets:
        rows = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]
        result.append((ws.title, rows))
    return result


def read_glossary_file(path: Path):
    """Lines of a glossary file, as dicts of the glossary columns. Two layouts:
    - one sheet with the columns Section, Catégorie, Français, Traduction, Langue... (export);
    - the Excel glossary workbook: one sheet per section, columns Français + English..."""
    lines = []
    for sheet, rows in _sheets(path):
        if not rows:
            continue
        header = [h.strip().lower() for h in rows[0]]
        columns, language_columns = {}, {}
        for i, h in enumerate(header):
            if h in HEADER_NAMES and HEADER_NAMES[h] not in columns:
                columns[HEADER_NAMES[h]] = i
            elif h in LANGUAGE_HEADERS:
                language_columns[i] = LANGUAGE_HEADERS[h]
        if "french" not in columns:
            continue
        section = next((s for s in SECTIONS if s.lower() == sheet.strip().lower()), None)
        if "category" not in columns and section is None:
            continue
        for cells in rows[1:]:
            def cell(name):
                i = columns.get(name)
                return cells[i].strip() if i is not None and i < len(cells) else ""
            french = cell("french")
            if not french:
                continue
            category = cell("category") or section
            base = {"category": category,
                    "subcategory": cell("subcategory") or ("Type de timbre" if category == "Types" else ""),
                    "french": french, "notes": cell("notes"), "source": cell("source")}
            if "translation" in columns or "language" in columns:
                lines.append(dict(base, translation=cell("translation"), language=cell("language").lower() or "en"))
            for i, code in language_columns.items():
                value = cells[i].strip() if i < len(cells) else ""
                lines.append(dict(base, translation=value, language=code))
    return lines
