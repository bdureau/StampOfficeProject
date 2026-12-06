"""
TranslateDatabase Module
------------------------
Tools > Translate the Current Database: the open country catalogue is
translated with the glossary of the master database, then DeepL, into a new
database named '<database>_<language code>' (France -> France_en).

Columns translated: value/colour, Description 1, Description, country, type, Serie.
Every new country, type or colour translated by DeepL is added to the glossary
(tab Glossary, source 'DeepL', to be checked).
"""

import shutil
import sqlite3

from PyQt6.QtCore import Qt, QThread, pyqtSignal, QEventLoop
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QComboBox, QLineEdit, QCheckBox, QLabel,
                             QDialogButtonBox, QPushButton, QHBoxLayout, QMessageBox, QProgressDialog,
                             QApplication)

from DatabaseAdapter import CountryDatabaseAdapter
from DatabaseTranslator import TranslationPlan
from DeepLClient import DeepLClient, DeepLError, Cancelled, LANGUAGES, normalize_language, language_value
from SDAppLanguage import translator

_ = translator('StampDatabase')   # follows live language changes

LANGUAGE_NAMES = dict(LANGUAGES)


def language_label(value) -> str:
    """'French' or 'fr' -> 'Français (fr)'."""
    code = normalize_language(value)
    if code in LANGUAGE_NAMES:
        return f"{LANGUAGE_NAMES[code]} ({code})"
    return str(value or "").strip() or "?"


class TranslateDialog(QDialog):
    """Choice of the target language and of the DeepL key, with what will be done."""

    def __init__(self, country, source, records, glossary_rows, key, parent=None, existing=None):
        super().__init__(parent)
        self.existing = existing           # names of the databases present
        self.country, self.source = country, source
        self.records, self.glossary_rows = records, glossary_rows
        self.setWindowTitle(_("Translate the Current Database"))
        self.resize(560, 360)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.addRow(_("Database:"), QLabel(country))
        form.addRow(_("Language of the database:"), QLabel(language_label(source)))
        self.combo_target = QComboBox()
        for code, name in LANGUAGES:
            if code != source:
                self.combo_target.addItem(f"{name} ({code})", code)
        form.addRow(_("Translate into:"), self.combo_target)
        self.lbl_output = QLabel()
        form.addRow(_("Database created:"), self.lbl_output)
        key_row = QHBoxLayout()
        self.edit_key = QLineEdit(key)
        self.edit_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_key.setPlaceholderText(_("Key of your DeepL API account (Free keys end with :fx)"))
        self.btn_quota = QPushButton(_("Check the Quota"))
        key_row.addWidget(self.edit_key, stretch=1)
        key_row.addWidget(self.btn_quota)
        form.addRow(_("DeepL key:"), key_row)
        self.chk_remember = QCheckBox(_("Remember the key on this computer"))
        self.chk_remember.setChecked(True)
        form.addRow("", self.chk_remember)
        layout.addLayout(form)
        self.lbl_summary = QLabel()
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.lbl_summary)
        self.lbl_quota = QLabel()
        self.lbl_quota.setWordWrap(True)
        layout.addWidget(self.lbl_quota)
        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_("Translate"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_("Cancel"))
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.combo_target.currentIndexChanged.connect(self._update_plan)
        self.btn_quota.clicked.connect(self.check_quota)
        self.plan = None
        self._update_plan()

    @property
    def target(self):
        return self.combo_target.currentData()

    @property
    def key(self):
        return self.edit_key.text().strip()

    def _update_plan(self):
        self.plan = TranslationPlan(self.records, self.glossary_rows, self.source, self.target)
        name = f"{self.country}_{self.target}"
        exists = self.existing is not None and name in self.existing
        self.lbl_output.setText(name + ("   " + _("(already exists: it can be synchronised)") if exists else ""))
        counts = self.plan.new_term_counts()
        lines = [
            _("{count} record(s); {texts} different text(s) to translate by DeepL (about {chars} characters).").format(
                count=len(self.records), texts=len(self.plan.deepl_texts()),
                chars=f"{self.plan.deepl_characters():,}".replace(",", " ")),
        ]
        if self.plan.use_glossary:
            lines.append(_("Glossary: {hits} country, type or series value(s) found; colours translated with the "
                           "glossary.").format(hits=self.plan.from_glossary))
            lines.append(_("New terms added to the glossary (to be checked): {countries} country(ies), "
                           "{types} type(s), {colours} colour word(s).").format(
                countries=counts["Glossaire"], types=counts["Types"], colours=counts["Couleurs"]))
        else:
            lines.append("<b>" + _("The glossary is in French: it is not used for a database in another "
                                   "language. Everything is translated by DeepL.") + "</b>")
        self.lbl_summary.setText("<br>".join(lines))

    def check_quota(self):
        if not self.key:
            self.lbl_quota.setText(_("Type the DeepL key first."))
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            used, limit = DeepLClient(self.key).usage()
        except DeepLError as e:
            self.lbl_quota.setText(str(e))
            return
        finally:
            QApplication.restoreOverrideCursor()
        left = max(limit - used, 0)
        needed = self.plan.deepl_characters()
        text = _("DeepL quota: {left} character(s) left out of {limit} this month; this translation needs about {needed}.").format(
            left=f"{left:,}".replace(",", " "), limit=f"{limit:,}".replace(",", " "), needed=f"{needed:,}".replace(",", " "))
        if needed > left:
            text = "⚠ " + text + " " + _("The quota is not enough.")
        self.lbl_quota.setText(text)

    def _accept(self):
        if self.plan.deepl_texts() and not self.key:
            QMessageBox.warning(self, self.windowTitle(), _("A DeepL key is needed to translate the texts that "
                                                            "the glossary does not hold."))
            return
        self.accept()


class DeepLWorker(QThread):
    """DeepL calls out of the interface thread."""
    progress = pyqtSignal(int, int)

    def __init__(self, key, texts, source, target):
        super().__init__()
        self.key, self.texts, self.source, self.target = key, texts, source, target
        self.result = None
        self.error = None
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            self.result = DeepLClient(self.key).translate(
                self.texts, self.source, self.target,
                progress=lambda done, total: self.progress.emit(done, total),
                cancelled=lambda: self._cancel)
        except Cancelled:
            self.error = "cancelled"
        except DeepLError as e:
            self.error = str(e)
        except Exception as e:  # noqa: BLE001 - unexpected answer
            self.error = f"{type(e).__name__}: {e}"


def run_deepl(parent, key, texts, source, target):
    """Translations {text: translation}, or None (cancelled or error, message shown)."""
    if not texts:
        return {}
    progress = QProgressDialog(_("Translation by DeepL..."), _("Cancel"), 0, len(texts), parent)
    progress.setWindowTitle(_("Translate the Current Database"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.setMinimumDuration(0)
    progress.setAutoClose(False)
    progress.setAutoReset(False)
    worker = DeepLWorker(key, texts, source, target)
    loop = QEventLoop()
    worker.progress.connect(lambda done, total: progress.setValue(done))
    worker.finished.connect(loop.quit)
    progress.canceled.connect(worker.cancel)
    worker.start()
    progress.show()
    loop.exec()
    worker.wait()
    progress.close()
    if worker.error == "cancelled":
        return None
    if worker.error:
        QMessageBox.critical(parent, _("Translate the Current Database"),
                             _("The translation by DeepL failed:") + f"\n{worker.error}\n\n" + _("Nothing was written."))
        return None
    return dict(zip(texts, worker.result))


def create_translated_database(main, plan, target, language_like=""):
    import TranslationSync
    """Copy of the current database as '<country>_<target>', with the translated values and
    db_info.Language = target. Returns the name of the new database (raises on error)."""
    adapter = main.db_adapter
    name = f"{main.current_country}_{target}"
    source_path = adapter.path
    target_path = source_path.with_name(name + source_path.suffix)
    if main.current_db_type == "sqlite":
        src = sqlite3.connect(source_path, timeout=5)
        dst = sqlite3.connect(target_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    else:
        shutil.copy2(source_path, target_path)
    new = None
    try:
        new = CountryDatabaseAdapter(name, main.db_dir, main.current_db_type)
        records = new.get_stamps()
        translated = [plan.translate_record(r) for r in records]
        problems = []
        for record in translated:
            for _f, column, value, reason in new.check_record(record):
                problems.append(f"N° {record[1]}, {column}: '{value[:40]}' ({reason})")
        if problems:
            raise ValueError(_("Translated values refused by the database:") + "\n" + "\n".join(problems[:10]))
        for old, record in zip(records, translated):
            if record != old:
                new.update_record(record)
        new.update_db_info({"Language": language_value(target, language_like)})
        # Memory of the original texts, for the synchronisations to come
        TranslationSync.write_sources(new, TranslationSync.source_entries(records), replace_all=True)
        TranslationSync.write_info(new, main.current_country, plan.source, target)
        new.commit()
    except BaseException:
        if new is not None:
            new.close()
            new = None
        try:
            target_path.unlink()
        except OSError:
            pass
        raise
    finally:
        if new is not None:
            new.close()
    return name


def ask_existing(main, name):
    """'sync', 'replace' or None, when the translated database already exists."""
    box = QMessageBox(main)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(_("Translate the Current Database"))
    box.setText(_("The database '{name}' already exists.").format(name=name))
    box.setInformativeText(_("Synchronise it: only the new records and the texts changed in the original are "
                             "translated, your corrections are kept. Replace it: everything is translated again."))
    btn_sync = box.addButton(_("Synchronise"), QMessageBox.ButtonRole.AcceptRole)
    btn_replace = box.addButton(_("Replace"), QMessageBox.ButtonRole.DestructiveRole)
    btn_cancel = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_sync)
    box.setEscapeButton(btn_cancel)
    box.exec()
    clicked = box.clickedButton()
    return "sync" if clicked is btn_sync else "replace" if clicked is btn_replace else None


def translate_current_database(main):
    """Tools > Translate the Current Database (glossary + DeepL)."""
    if not main.db_adapter:
        return
    title = _("Translate the Current Database")
    if main.is_dirty:
        reply = QMessageBox.question(main, title, _("The database has unsaved changes: they must be saved "
                                                    "before the translation. Save them now?"),
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes or not main.save_changes():
            return
    info, _missing = main.db_adapter.get_db_info()
    stored_language = info.get("Language") or ""
    source = normalize_language(stored_language) or "fr"

    glossary = main.glossary_tab
    glossary_ok = glossary.master is not None and glossary.isEnabled()
    if source == "fr" and not glossary_ok:
        reply = QMessageBox.question(main, title, _("The glossary is not available: everything will be translated "
                                                    "by DeepL and nothing will be added to the glossary. Continue?"),
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
    rows = glossary.rows() if glossary_ok else []
    records = main.db_adapter.get_stamps()

    key = main.config_manager.get_setting("deepl_api_key")
    dialog = TranslateDialog(main.current_country, source, records, rows, key, main,
                             existing=set(main._detect_available_countries()))
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    target, key = dialog.target, dialog.key
    main.config_manager.save_setting(deepl_api_key=key if dialog.chk_remember.isChecked() else "")

    name = f"{main.current_country}_{target}"
    target_path = main.db_adapter.path.with_name(name + main.db_adapter.path.suffix)
    if target_path.exists():
        # Already translated: synchronise it (recommended), or translate everything again
        choice = ask_existing(main, name)
        if choice == "sync":
            import TranslationSync
            TranslationSync.synchronise(main, main.current_country, name)
            return
        if choice != "replace" or main.current_country == name:
            return

    plan = TranslationPlan(records, rows, source, target)
    translations = run_deepl(main, key, plan.deepl_texts(), source, target)
    if translations is None:
        return
    added = plan.finish(translations)

    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        created = create_translated_database(main, plan, target, stored_language)
    except Exception as e:  # noqa: BLE001 - locked file, refused value...
        QApplication.restoreOverrideCursor()
        QMessageBox.critical(main, title, _("The translated database could not be created:") + f"\n{e}")
        return
    QApplication.restoreOverrideCursor()

    # New countries, types and colours: into the glossary (one undo step, saved with the Glossary tab)
    added = [a for a in added if glossary.find_duplicate(glossary.duplicate_key(a)) is None] if glossary_ok else []
    if added:
        glossary.add_rows(added, _("Translation DeepL"))

    main.refresh_country_list()
    main.refresh_db_info_views()          # the new translation is listed in the Information tab
    counts = {"Glossaire": 0, "Types": 0, "Couleurs": 0}
    for a in added:
        counts[a["category"]] += 1
    text = _("The database '{name}' was created ({count} record(s)).").format(name=created, count=len(records))
    if translations:
        text += "\n" + _("{texts} text(s) translated by DeepL.").format(texts=len(translations))
    if added:
        text += "\n\n" + _("Added to the glossary, to be checked (source DeepL): {countries} country(ies), "
                           "{types} type(s), {colours} colour word(s).").format(
            countries=counts["Glossaire"], types=counts["Types"], colours=counts["Couleurs"])
        text += "\n\n" + _("Save the glossary now?")
        reply = QMessageBox.question(main, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            glossary.save()
    else:
        QMessageBox.information(main, title, text)
    reply = QMessageBox.question(main, title, _("Open the database '{name}' now?").format(name=created),
                                 QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    if reply == QMessageBox.StandardButton.Yes:
        main.combo_country.setCurrentText(created)
