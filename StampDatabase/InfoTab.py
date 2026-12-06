"""
InfoTab Module
--------------
Tab "Database Information" of StampDatabase: the table db_info of the open
country database (author, country, description, version, catalogue, language,
and any other column the table has), and the state of its translations.

Changes go through the undo history of the stamps (same database) and are
written with File > Save, like the stamps.
"""

from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QFormLayout, QLineEdit, QComboBox, QPushButton, QLabel,
                             QGroupBox, QHBoxLayout)

from DeepLClient import LANGUAGES, normalize_language, language_value
from SDAppLanguage import translator

_ = translator('StampDatabase')   # follows live language changes


def _labels():
    return {"author": _("Author:"), "country": _("Country:"), "description": _("Description:"),
            "version": _("Version:"), "catalogue": _("Catalogue:"), "language": _("Language:")}


class InfoTab(QWidget):

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.main = main
        self.fields = {}           # column -> widget
        self.values = {}           # column -> text read from the database
        layout = QVBoxLayout(self)

        self.group_info = QGroupBox(_("Database Information"))
        self.form = QFormLayout(self.group_info)
        layout.addWidget(self.group_info)
        row = QHBoxLayout()
        self.btn_apply = QPushButton(_("Apply the Changes"))
        self.btn_apply.setStyleSheet("background-color: #2f855a; color: white; font-weight: bold; padding: 6px;")
        self.btn_apply.clicked.connect(self.apply)
        self.lbl_hint = QLabel(_("The changes are written with File > Save, like the stamps (Ctrl+Z cancels them)."))
        self.lbl_hint.setStyleSheet("color: #4a5568;")
        row.addWidget(self.btn_apply)
        row.addWidget(self.lbl_hint, stretch=1)
        layout.addLayout(row)

        self.group_tr = QGroupBox(_("Translations"))
        tr_layout = QVBoxLayout(self.group_tr)
        self.lbl_translation = QLabel()
        self.lbl_translation.setWordWrap(True)
        tr_layout.addWidget(self.lbl_translation)
        buttons = QHBoxLayout()
        self.btn_sync = QPushButton(_("Synchronise a Translation..."))
        self.btn_sync.clicked.connect(lambda: main.synchronise_translation())
        self.btn_translate = QPushButton(_("Translate the Current Database..."))
        self.btn_translate.clicked.connect(lambda: main.translate_database())
        buttons.addWidget(self.btn_sync)
        buttons.addWidget(self.btn_translate)
        buttons.addStretch(1)
        tr_layout.addLayout(buttons)
        layout.addWidget(self.group_tr)
        layout.addStretch(1)

    # ------------------------------------------------------------------
    def refresh(self):
        """Read db_info and the translation state of the open database again."""
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields, self.values = {}, {}
        adapter = self.main.db_adapter
        self.setEnabled(adapter is not None)
        if adapter is None:
            self.lbl_translation.setText("")
            return
        try:
            columns, rows = adapter.get_db_info_rows()
        except Exception:  # noqa: BLE001 - no db_info table
            columns, rows = list(adapter.DB_INFO_COLUMNS), []
        values = rows[0] if rows else [None] * len(columns)
        labels = _labels()
        for column, value in zip(columns, values):
            text = "" if value is None else str(value)
            self.values[column] = text
            if column.lower() == "language":
                widget = QComboBox()
                for code, name in LANGUAGES:
                    widget.addItem(f"{name} ({code})", code)
                code = normalize_language(text)
                index = widget.findData(code) if code else -1
                if index < 0 and text:
                    widget.addItem(text, text)            # unknown value: kept as it is
                    index = widget.count() - 1
                widget.setCurrentIndex(max(index, 0) if text else -1)
            else:
                widget = QLineEdit(text)
            self.fields[column] = widget
            self.form.addRow(labels.get(column.lower(), column + ":"), widget)
        self._refresh_translation()

    def _refresh_translation(self):
        import TranslationSync
        main = self.main
        info = TranslationSync.read_info(main.db_adapter)
        origin = TranslationSync.origin_of(main, main.current_country, main.db_adapter)
        lines = []
        if origin:
            if info:
                lines.append(_("Translated from '{origin}' ({source} -> {target}). Last synchronisation: {date}.").format(
                    origin=origin, source=info.get("source_language") or "?", target=info.get("target_language") or "?",
                    date=info.get("last_sync") or "?"))
            else:
                lines.append(_("Translation of '{origin}' (made before the synchronisation was available).").format(
                    origin=origin))
        translations = TranslationSync.translations_of(main, main.current_country)
        if translations:
            lines.append(_("Translated databases: {names}.").format(names=", ".join(n for n, _c in translations)))
        if not lines:
            lines.append(_("This database has no translation yet."))
        self.lbl_translation.setText("\n".join(lines))
        self.btn_sync.setEnabled(bool(origin or translations))

    # ------------------------------------------------------------------
    def _value(self, column, widget):
        if isinstance(widget, QComboBox):
            code = widget.currentData() or ""
            old = self.values.get(column, "")
            if normalize_language(old) == code or old == code:
                return old                      # unchanged: written exactly as before
            return language_value(code, old)
        return widget.text().strip()

    def apply(self):
        """Changes of the form -> one undoable step of the stamps history."""
        new = {c: self._value(c, w) for c, w in self.fields.items()}
        changed = {c: v for c, v in new.items() if v != self.values.get(c, "")}
        if not changed or self.main.db_adapter is None:
            self.main.statusBar().showMessage(_("No change to apply."), 5000)
            return
        from UndoCommands import UpdateDbInfoCommand
        self.main.undo_stack.push(UpdateDbInfoCommand(self.main, changed, _("Database Information")))
        self.main.statusBar().showMessage(_("Database information changed (File > Save writes it)."), 8000)
