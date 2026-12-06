"""
TranslationSync Module
----------------------
Keeps a translated catalogue ('France_en') in step with its original ('France').

The translated database holds two small tables written by the translation:
    translation_source (key, field, source)   French text each translated value comes from
    translation_info   (origin, source_language, target_language, last_sync)

Synchronisation, original -> translated:
    - records of the original missing in the translation: translated and added;
    - translated columns whose original text changed since the last translation:
      translated again (the other values, corrected by hand, are kept);
    - columns that are not translated (number, year, sizes, sequence...): copied;
    - records found only in the translation: never deleted (counted in the summary).
"""

import datetime
import re

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QLineEdit, QDialogButtonBox, QMessageBox,
                             QApplication, QInputDialog, QFormLayout)

from DatabaseAdapter import CountryDatabaseAdapter, FIELDS, F_KEY
from DatabaseTranslator import TranslationPlan, TRANSLATED_FIELDS
from DeepLClient import LANGUAGES, normalize_language
from SDAppLanguage import translator

_ = translator('StampDatabase')   # follows live language changes

COPIED_FIELDS = tuple(i for i in range(1, len(FIELDS)) if i not in TRANSLATED_FIELDS)
LANGUAGE_CODES = {code for code, _name in LANGUAGES}


# ----------------------------------------------------------------------
# Memory of the original texts, in the translated database
# ----------------------------------------------------------------------
def _table_exists(adapter, table):
    try:
        adapter.execute_query(f"SELECT COUNT(*) FROM {adapter.q(table)}").fetchone()
        return True
    except Exception:
        return False


def ensure_tables(adapter):
    if adapter.db_type == "sqlite":
        adapter.execute_query("CREATE TABLE IF NOT EXISTS translation_source (key INTEGER, field TEXT, source TEXT)")
        adapter.execute_query("CREATE INDEX IF NOT EXISTS translation_source_key ON translation_source (key, field)")
        adapter.execute_query("CREATE TABLE IF NOT EXISTS translation_info "
                              "(origin TEXT, source_language TEXT, target_language TEXT, last_sync TEXT)")
        return
    if not _table_exists(adapter, "translation_source"):
        adapter.execute_query("CREATE TABLE [translation_source] ([key] LONG, [field] TEXT(30), [source] MEMO)")
        adapter.execute_query("CREATE INDEX idx_translation_source ON [translation_source] ([key], [field])")
    if not _table_exists(adapter, "translation_info"):
        adapter.execute_query("CREATE TABLE [translation_info] ([origin] TEXT(255), [source_language] TEXT(10), "
                              "[target_language] TEXT(10), [last_sync] TEXT(30))")


def _db_key(key):
    text = str(key).strip()
    return int(text) if text.lstrip("-").isdigit() else text


def read_sources(adapter):
    """{(key, field name): original text}, or None when the table does not exist."""
    if not _table_exists(adapter, "translation_source"):
        return None
    q = adapter.q
    rows = adapter.execute_query(f"SELECT {q('key')}, {q('field')}, {q('source')} FROM {q('translation_source')}").fetchall()
    return {(str(k), f): (s or "") for k, f, s in rows}


def write_sources(adapter, entries, replace_all=False):
    """entries: {(key, field name): original text}."""
    ensure_tables(adapter)
    q = adapter.q
    if replace_all:
        adapter.execute_query(f"DELETE FROM {q('translation_source')}")
    for (key, field), source in entries.items():
        if not replace_all:
            adapter.execute_query(f"DELETE FROM {q('translation_source')} WHERE {q('key')} = ? AND {q('field')} = ?",
                                  (_db_key(key), field))
        adapter.execute_query(f"INSERT INTO {q('translation_source')} ({q('key')}, {q('field')}, {q('source')}) "
                              "VALUES (?, ?, ?)", (_db_key(key), field, source if source != "" or adapter.db_type == "sqlite" else None))


def read_info(adapter):
    """{'origin', 'source_language', 'target_language', 'last_sync'} or None."""
    if not _table_exists(adapter, "translation_info"):
        return None
    row = adapter.execute_query("SELECT origin, source_language, target_language, last_sync FROM translation_info").fetchone()
    if not row:
        return None
    return dict(zip(("origin", "source_language", "target_language", "last_sync"), [r or "" for r in row]))


def write_info(adapter, origin, source_language, target_language):
    ensure_tables(adapter)
    adapter.execute_query(f"DELETE FROM {adapter.q('translation_info')}")
    adapter.execute_query("INSERT INTO translation_info (origin, source_language, target_language, last_sync) "
                          "VALUES (?, ?, ?, ?)", (origin, source_language, target_language,
                                                  datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))


def source_entries(records):
    """Memory of every translated value of these records (original records)."""
    return {(r[F_KEY], FIELDS[f]): r[f] for r in records for f in TRANSLATED_FIELDS}


# ----------------------------------------------------------------------
# Which databases go together
# ----------------------------------------------------------------------
def translations_of(main, name):
    """Translated databases of 'name' present in the Databases folder: [(name_xx, xx)]."""
    found = []
    for country in main._detect_available_countries():
        m = re.fullmatch(re.escape(name) + r"_([a-z]{2})", country)
        if m and m.group(1) in LANGUAGE_CODES:
            found.append((country, m.group(1)))
    return found


def origin_of(main, name, adapter=None):
    """Original database of a translated one (from translation_info, else from the name)."""
    if adapter is not None:
        info = read_info(adapter)
        if info and info.get("origin") and info["origin"] in main._detect_available_countries():
            return info["origin"]
    m = re.fullmatch(r"(.+)_([a-z]{2})", name)
    if m and m.group(2) in LANGUAGE_CODES and m.group(1) in main._detect_available_countries():
        return m.group(1)
    return None


# ----------------------------------------------------------------------
# Plan
# ----------------------------------------------------------------------
class SyncPlan:

    def __init__(self, origin_records, target_records, sources, glossary_rows, source_language, target_language):
        origin = {r[F_KEY]: r for r in origin_records}
        target = {r[F_KEY]: r for r in target_records}
        self.memory_missing = sources is None
        self.new = [r for k, r in origin.items() if k not in target]
        self.only_target = [k for k in target if k not in origin]
        self.copies = {}           # key -> {field: value}
        self.retranslate = {}      # key -> [fields]
        for key, o in origin.items():
            t = target.get(key)
            if t is None:
                continue
            copies = {f: o[f] for f in COPIED_FIELDS if o[f] != t[f]}
            if copies:
                self.copies[key] = copies
            if sources is not None:
                changed = [f for f in TRANSLATED_FIELDS if o[f] != sources.get((key, FIELDS[f]), o[f])]
                if changed:
                    self.retranslate[key] = changed
        self.origin = origin
        # Texts already translated in this database (corrections by hand included): reused
        known = {f: {} for f in TRANSLATED_FIELDS}
        for key, t in target.items():
            for f in TRANSLATED_FIELDS:
                original = sources.get((key, FIELDS[f])) if sources is not None else (
                    origin[key][f] if key in origin else None)
                if original and t[f]:
                    known[f].setdefault(original, t[f])
        to_translate = self.new + [origin[k] for k in self.retranslate]
        self.plan = TranslationPlan(to_translate, glossary_rows, source_language, target_language, known=known)
        self.fields_to_translate = sum(len(v) for v in self.retranslate.values())

    @property
    def empty(self):
        return not self.new and not self.copies and not self.retranslate and not self.memory_missing

    def summary(self):
        lines = [_("{new} new record(s) to translate and add.").format(new=len(self.new)),
                 _("{records} record(s) whose French text changed: {fields} value(s) to translate again.").format(
                     records=len(self.retranslate), fields=self.fields_to_translate),
                 _("{records} record(s) with other changes (number, year, sizes, sequence...): copied.").format(
                     records=len(self.copies))]
        if self.only_target:
            lines.append(_("{count} record(s) exist only in the translated database: they are kept.").format(
                count=len(self.only_target)))
        if self.memory_missing:
            lines.append(_("This translated database has no memory of the original texts yet (translated before "
                           "this version): its translations are considered up to date, and the memory is created now."))
        texts = len(self.plan.deepl_texts())
        lines.append(_("{texts} text(s) to translate by DeepL (about {chars} characters).").format(
            texts=texts, chars=f"{self.plan.deepl_characters():,}".replace(",", " ")))
        return lines

    def apply(self, origin_adapter, target_adapter):
        """Write the changes in the translated database (not committed). Raises ValueError on refused values."""
        writes = []          # (kind, key, record)
        for o in self.new:
            writes.append(("new", o[F_KEY], self.plan.translate_record(o)))
        target_records = {r[F_KEY]: r for r in target_adapter.get_stamps()}
        for key in set(self.copies) | set(self.retranslate):
            record = list(target_records[key])
            for f, value in self.copies.get(key, {}).items():
                record[f] = value
            if key in self.retranslate:
                translated = self.plan.translate_record(self.origin[key])
                for f in self.retranslate[key]:
                    record[f] = translated[f]
            writes.append(("update", key, tuple(record)))
        problems = []
        for _kind, _key, record in writes:
            for _f, column, value, reason in target_adapter.check_record(record):
                problems.append(f"N° {record[1]}, {column}: '{str(value)[:40]}' ({reason})")
        if problems:
            raise ValueError(_("Translated values refused by the database:") + "\n" + "\n".join(problems[:10]))
        for kind, key, record in writes:
            if kind == "new":
                raws = origin_adapter.get_raw_rows(key)
                try:
                    for raw in raws:                 # every column of the original (StampValue...)
                        target_adapter.insert_raw_row(raw)
                except Exception:
                    target_adapter.insert_stamp(record)
                    continue
            target_adapter.update_record(record)
        # memory of the original texts
        if self.memory_missing:
            write_sources(target_adapter, source_entries(self.origin.values()), replace_all=True)
        else:
            entries = source_entries(self.new)
            for key, fields in self.retranslate.items():
                for f in fields:
                    entries[(key, FIELDS[f])] = self.origin[key][f]
            write_sources(target_adapter, entries)


# ----------------------------------------------------------------------
# Command
# ----------------------------------------------------------------------
class SyncDialog(QDialog):
    def __init__(self, origin, target, lines, need_key, key, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_("Synchronise a Translation"))
        self.resize(560, 300)
        layout = QVBoxLayout(self)
        head = QLabel(_("Original: {origin}   ->   Translation: {target}").format(origin=origin, target=target))
        head.setStyleSheet("font-weight: bold;")
        layout.addWidget(head)
        body = QLabel("\n".join("• " + line for line in lines))
        body.setWordWrap(True)
        layout.addWidget(body)
        self.edit_key = QLineEdit(key)
        self.edit_key.setEchoMode(QLineEdit.EchoMode.Password)
        if need_key:
            form = QFormLayout()
            form.addRow(_("DeepL key:"), self.edit_key)
            layout.addLayout(form)
        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(_("Synchronise"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(_("Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def key(self):
        return self.edit_key.text().strip()


def _adapter_for(main, name):
    """(adapter, opened here): the open database is used as it is."""
    if name == main.current_country and main.db_adapter is not None:
        return main.db_adapter, False
    return CountryDatabaseAdapter(name, main.db_dir, main.current_db_type), True


def synchronise(main, origin_name, target_name):
    """Synchronise target_name with origin_name (asks before writing). True if something was written."""
    import TranslateDatabase
    title = _("Synchronise a Translation")
    if main.is_dirty:
        reply = QMessageBox.question(main, title, _("The database has unsaved changes: they must be saved "
                                                    "before the synchronisation. Save them now?"),
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes or not main.save_changes():
            return False
    opened = []
    try:
        origin, mine = _adapter_for(main, origin_name)
        if mine:
            opened.append(origin)
        target, mine = _adapter_for(main, target_name)
        if mine:
            opened.append(target)
    except Exception as e:  # noqa: BLE001
        for a in opened:
            a.close()
        QMessageBox.critical(main, title, _("The database could not be opened:") + f"\n{e}")
        return False
    try:
        info, _missing = origin.get_db_info()
        source = normalize_language(info.get("Language")) or "fr"
        tinfo = read_info(target)
        tdb, _m = target.get_db_info()
        target_language = (tinfo or {}).get("target_language") or normalize_language(tdb.get("Language")) \
            or target_name.rsplit("_", 1)[-1]
        glossary = main.glossary_tab
        glossary_ok = glossary.master is not None and glossary.isEnabled()
        rows = glossary.rows() if glossary_ok else []
        plan = SyncPlan(origin.get_stamps(), target.get_stamps(), read_sources(target), rows, source, target_language)
        if plan.empty:
            text = _("The translation '{target}' is up to date.").format(target=target_name)
            if plan.only_target:
                text += "\n" + _("{count} record(s) exist only in the translated database: they are kept.").format(
                    count=len(plan.only_target))
            QMessageBox.information(main, title, text)
            return False
        texts = plan.plan.deepl_texts()
        key = main.config_manager.get_setting("deepl_api_key")
        dialog = SyncDialog(origin_name, target_name, plan.summary(), bool(texts), key, main)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        if texts and not dialog.key:
            QMessageBox.warning(main, title, _("A DeepL key is needed to translate the texts that the glossary does not hold."))
            return False
        if texts and dialog.key != key and key:          # a remembered key replaced by another one
            main.config_manager.save_setting(deepl_api_key=dialog.key)
        translations = TranslateDatabase.run_deepl(main, dialog.key, texts, source, target_language)
        if translations is None:
            return False
        added = plan.plan.finish(translations)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            backup = target.backup()
            plan.apply(origin, target)
            write_info(target, origin_name, source, target_language)
            target.commit()
        except Exception as e:  # noqa: BLE001
            try:
                target.conn.rollback()
            except Exception:
                pass
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(main, title, _("The synchronisation failed; nothing was written:") + f"\n{e}")
            return False
        QApplication.restoreOverrideCursor()
    finally:
        for a in opened:
            a.close()

    if target_name == main.current_country:
        main.reload_filters_and_table()
    added = [a for a in added if glossary.find_duplicate(glossary.duplicate_key(a)) is None] if glossary_ok else []
    if added:
        glossary.add_rows(added, _("Translation DeepL"))
    main.refresh_db_info_views()
    text = _("The translation '{target}' is synchronised.").format(target=target_name) + "\n\n" + "\n".join(plan.summary()[:3])
    text += "\n\n" + _("Copy of the previous version: {name}").format(name=f"Backup/{backup.name}")
    if added:
        text += "\n\n" + _("{count} term(s) added to the glossary, to be checked (source DeepL).").format(count=len(added))
        text += "\n" + _("Save the glossary now?")
        if QMessageBox.question(main, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) \
                == QMessageBox.StandardButton.Yes:
            glossary.save()
    else:
        QMessageBox.information(main, title, text)
    return True


def synchronise_current(main):
    """Tools > Synchronise a Translation: the open database with its translation(s), or with its original."""
    if not main.db_adapter:
        return
    title = _("Synchronise a Translation")
    pairs = []
    origin = origin_of(main, main.current_country, main.db_adapter)
    if origin:
        pairs.append((origin, main.current_country))
    pairs += [(main.current_country, name) for name, _code in translations_of(main, main.current_country)]
    if not pairs:
        QMessageBox.information(main, title, _("No translated database of '{name}' was found (a translation is "
                                               "named '{name}_en', '{name}_de'...).").format(name=main.current_country))
        return
    if len(pairs) > 1:
        labels = [f"{o}  →  {t}" for o, t in pairs]
        choice, ok = QInputDialog.getItem(main, title, _("Translation to synchronise:"), labels, 0, False)
        if not ok:
            return
        pairs = [pairs[labels.index(choice)]]
    synchronise(main, *pairs[0])
