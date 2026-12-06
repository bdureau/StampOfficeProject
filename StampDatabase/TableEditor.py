"""
TableEditor Module
------------------
Editable table of a master database table (glossary, mount boxes), used by the
tabs of StampDatabase. Same handling as the stamp table:

- a row * at the end: typing in it, or pasting cells copied in Excel or Access
  on it (Ctrl+V), adds rows;
- Del deletes the selected rows after confirmation;
- every change goes through an undo stack (Ctrl+Z); nothing is written before
  the tab is saved, then the whole table is written in one transaction.

Subclasses give the columns and may override the hooks new_row_defaults,
extra_edits, duplicate_key, validate and paste_rows_ready.
"""

import re

from PyQt6.QtCore import Qt, QAbstractTableModel, QModelIndex, QSortFilterProxyModel, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QKeySequence, QUndoCommand, QUndoStack, QAction
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QTableView, QHeaderView, QAbstractItemView,
                             QMessageBox, QStyledItemDelegate, QComboBox, QApplication)

import ClipboardPaste
from SDAppLanguage import translator

_ = translator('StampDatabase')   # follows live language changes

UID = "_uid"


class Column:
    """A column of the table: database name, header (function: follows the language)."""

    def __init__(self, name, header, kind="text", required=False, max_len=None, choices=None,
                 choices_editable=True, width=120):
        self.name, self.header, self.kind = name, header, kind
        self.required, self.max_len = required, max_len
        self.choices, self.choices_editable, self.width = choices, choices_editable, width


# Natural sort shared by the suite ('2' before '10'): StampOfficeCommon/Catalogue.py
from StampOfficeCommon.Catalogue import natural_key  # noqa: E402


# ----------------------------------------------------------------------
# Model and proxy
# ----------------------------------------------------------------------
class RecordModel(QAbstractTableModel):
    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.columns = columns
        self.rows = []
        self._next_uid = 1
        self.active = False            # a row * once the table is loaded
        self.edit_handler = None       # (uid, column name, value)
        self.new_row_handler = None    # (column name, value)

    def make_row(self, values: dict) -> dict:
        row = {c.name: str(values.get(c.name, "") or "") for c in self.columns}
        for key, value in values.items():          # hidden values (glossary key...)
            if key not in row and key != UID:
                row[key] = value
        row[UID] = self._next_uid
        self._next_uid += 1
        return row

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = [self.make_row(r) for r in rows]
        self.active = True
        self.endResetModel()

    def is_new_row(self, row: int) -> bool:
        return self.active and row == len(self.rows)

    def position(self, uid):
        for i, row in enumerate(self.rows):
            if row[UID] == uid:
                return i
        return -1

    def row_of(self, uid):
        i = self.position(uid)
        return self.rows[i] if i >= 0 else None

    def set_value(self, uid, column, value):
        i = self.position(uid)
        if i < 0:
            return
        self.rows[i][column] = value
        col = next((n for n, c in enumerate(self.columns) if c.name == column), None)
        if col is not None:
            self.dataChanged.emit(self.index(i, col), self.index(i, col))

    def insert_rows(self, rows, positions=None):
        """Insert rows (already made) at the given positions, else at the end."""
        positions = positions or [None] * len(rows)
        for row, pos in sorted(zip(rows, positions), key=lambda x: (x[1] is None, x[1] or 0)):
            pos = len(self.rows) if pos is None else min(pos, len(self.rows))
            self.beginInsertRows(QModelIndex(), pos, pos)
            self.rows.insert(pos, row)
            self.endInsertRows()

    def remove_uids(self, uids):
        """Remove rows; returns [(position, row)] in ascending positions."""
        removed = []
        for i in sorted((self.position(u) for u in uids), reverse=True):
            if i < 0:
                continue
            self.beginRemoveRows(QModelIndex(), i, i)
            removed.append((i, self.rows.pop(i)))
            self.endRemoveRows()
        return sorted(removed, key=lambda x: x[0])

    # --- Qt interface ---
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows) + (1 if self.active else 0)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self.columns[section].header() if 0 <= section < len(self.columns) else None
        return "*" if self.is_new_row(section) else ""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if self.is_new_row(index.row()):
            if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
                return ""
            if role == Qt.ItemDataRole.BackgroundRole:
                return QColor("#f0f4f8")
            return None
        row = self.rows[index.row()]
        column = self.columns[index.column()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return row.get(column.name, "")
        if role == Qt.ItemDataRole.TextAlignmentRole and column.kind == "int":
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.UserRole:
            return row
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid() or role != Qt.ItemDataRole.EditRole:
            return False
        column = self.columns[index.column()].name
        value = str(value if value is not None else "").strip()
        if self.is_new_row(index.row()):
            if value and self.new_row_handler:
                self.new_row_handler(column, value)
            return bool(value)
        row = self.rows[index.row()]
        if row.get(column, "") == value:
            return False
        if self.edit_handler:
            self.edit_handler(row[UID], column, value)
        return True


class RecordProxy(QSortFilterProxyModel):
    """Filter given by the tab (function row -> bool); natural sorting; row * last."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.accept = None

    def refilter(self):
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row, source_parent):
        model = self.sourceModel()
        if model.is_new_row(source_row):
            return True
        return self.accept is None or self.accept(model.rows[source_row])

    def lessThan(self, left, right):
        model = self.sourceModel()
        ascending = self.sortOrder() == Qt.SortOrder.AscendingOrder
        if model.is_new_row(left.row()):
            return not ascending
        if model.is_new_row(right.row()):
            return ascending
        return natural_key(model.data(left) or "") < natural_key(model.data(right) or "")


class ChoiceDelegate(QStyledItemDelegate):
    """Drop-down list for a column with choices (section, language...)."""

    def __init__(self, column, view):
        super().__init__(view)
        self.column = column
        self.view = view

    def createEditor(self, parent, option, index):
        combo = QComboBox(parent)
        combo.setEditable(self.column.choices_editable)
        row = index.data(Qt.ItemDataRole.UserRole) or {}
        combo.addItems([c for c in self.column.choices(row) if c])
        return combo

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data(Qt.ItemDataRole.EditRole) or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.ItemDataRole.EditRole)


# ----------------------------------------------------------------------
# Undo commands (rows are found by their uid: valid whatever the sort or filter)
# ----------------------------------------------------------------------
class EditCommand(QUndoCommand):
    def __init__(self, model, uid, column, old, new, parent=None):
        super().__init__(parent)
        self.model, self.uid, self.column, self.old, self.new = model, uid, column, old, new

    def redo(self):
        self.model.set_value(self.uid, self.column, self.new)

    def undo(self):
        self.model.set_value(self.uid, self.column, self.old)


class InsertCommand(QUndoCommand):
    def __init__(self, model, rows, text="", parent=None):
        super().__init__(text, parent)
        self.model, self.rows = model, rows
        self.positions = None

    def redo(self):
        self.model.insert_rows(self.rows, self.positions)

    def undo(self):
        removed = self.model.remove_uids([r[UID] for r in self.rows])
        position = {row[UID]: pos for pos, row in removed}
        self.positions = [position.get(r[UID]) for r in self.rows]


class DeleteCommand(QUndoCommand):
    def __init__(self, model, uids, text="", parent=None):
        super().__init__(text, parent)
        self.model, self.uids = model, uids
        self.removed = []

    def redo(self):
        self.removed = self.model.remove_uids(self.uids)

    def undo(self):
        self.model.insert_rows([row for _pos, row in self.removed], [pos for pos, _row in self.removed])


# ----------------------------------------------------------------------
# Widget
# ----------------------------------------------------------------------
class TableEditor(QWidget):
    dirtyChanged = pyqtSignal(bool)
    message = pyqtSignal(str)

    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.columns = columns
        self.undo_stack = QUndoStack(self)
        self.undo_stack.cleanChanged.connect(self._on_clean_changed)

        self.layout_ = QVBoxLayout(self)
        self.top_layout = QVBoxLayout()           # filters of the subclass
        self.layout_.addLayout(self.top_layout)

        self.model = RecordModel(columns, self)
        self.model.edit_handler = self._on_edit
        self.model.new_row_handler = self._on_new_row
        self.proxy = RecordProxy(self)
        self.proxy.setSourceModel(self.model)
        self.view = QTableView()
        self.view.setModel(self.proxy)
        for i, column in enumerate(columns):
            if column.choices:
                self.view.setItemDelegateForColumn(i, ChoiceDelegate(column, self.view))
        header = self.view.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(30)
        for i, column in enumerate(columns):
            self.view.setColumnWidth(i, column.width)
        self.view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.view.setSortingEnabled(True)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.layout_.addWidget(self.view)
        self._init_actions()

    def _on_clean_changed(self, clean):
        self.dirtyChanged.emit(not clean)

    def _init_actions(self):
        """Del (table only) and right-click menu; Ctrl+V comes from the Edit menu of the window."""
        for act in self.view.actions():
            self.view.removeAction(act)
        self.act_paste = QAction(_("&Paste Rows"), self)
        self.act_paste.triggered.connect(self.paste)
        self.act_delete = QAction(_("&Delete Selected Rows"), self)
        self.act_delete.setShortcut(QKeySequence(QKeySequence.StandardKey.Delete))
        self.act_delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.act_delete.triggered.connect(self.delete_selected)
        self.view.addAction(self.act_paste)
        self.view.addAction(self.act_delete)

    def retranslate(self):
        self._init_actions()
        self.model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(self.columns) - 1)

    # --- hooks -------------------------------------------------------------
    def new_row_defaults(self) -> dict:
        return {}

    def extra_edits(self, row: dict, column: str, value: str):
        """Other cells changed with this one: [(column, value)]."""
        return []

    def duplicate_key(self, row: dict):
        """Value identifying a row (two rows may not have the same), or None."""
        return None

    def validate(self, rows):
        """Problems preventing the save: list of texts."""
        return []

    # --- content -------------------------------------------------------------
    def load(self, rows):
        self.model.set_rows(rows)
        self.undo_stack.clear()

    def rows(self):
        return [{k: v for k, v in row.items() if k != UID} for row in self.model.rows]

    @property
    def is_dirty(self):
        return not self.undo_stack.isClean()

    def current_row(self):
        index = self.view.currentIndex()
        if not index.isValid():
            return None
        return index.data(Qt.ItemDataRole.UserRole)

    def current_is_new_row(self):
        index = self.view.currentIndex()
        return index.isValid() and self.model.is_new_row(self.proxy.mapToSource(index).row())

    def select_uid(self, uid):
        pos = self.model.position(uid)
        if pos < 0:
            return
        index = self.proxy.mapFromSource(self.model.index(pos, 0))
        if index.isValid():
            self.view.selectRow(index.row())
            self.view.scrollTo(index)

    def find_duplicate(self, key, exclude_uid=None):
        if key is None:
            return None
        for row in self.model.rows:
            if row[UID] != exclude_uid and self.duplicate_key(row) == key:
                return row
        return None

    # --- editing ---------------------------------------------------------------
    def _on_edit(self, uid, column, value):
        row = self.model.row_of(uid)
        if row is None:
            return
        changed = dict(row)
        changed[column] = value
        extras = self.extra_edits(row, column, value)
        for col, val in extras:
            changed[col] = val
        other = self.find_duplicate(self.duplicate_key(changed), exclude_uid=uid)
        if other is not None:
            QTimer.singleShot(0, lambda: QMessageBox.warning(
                self, _("Duplicate"), _("This line already exists:") + "\n" + self.describe(other)))
            return
        def push():
            macro = QUndoCommand(_("Edit"))
            EditCommand(self.model, uid, column, row.get(column, ""), value, macro)
            for col, val in extras:
                EditCommand(self.model, uid, col, row.get(col, ""), val, macro)
            self.undo_stack.push(macro)
        QTimer.singleShot(0, push)      # not inside the commit of the cell editor

    def describe(self, row):
        return " | ".join(row.get(c.name, "") for c in self.columns if row.get(c.name, ""))

    def _on_new_row(self, column, value):
        values = self.new_row_defaults()
        values[column] = value
        for col, val in self.extra_edits(values, column, value):
            values[col] = val
        other = self.find_duplicate(self.duplicate_key(values))
        if other is not None:
            QTimer.singleShot(0, lambda: QMessageBox.warning(
                self, _("Duplicate"), _("This line already exists:") + "\n" + self.describe(other)))
            return
        row = self.model.make_row(values)
        def push():
            self.undo_stack.push(InsertCommand(self.model, [row], _("Add")))
            self.select_uid(row[UID])
        QTimer.singleShot(0, push)

    def add_rows(self, values_list, text):
        """Insert rows (dicts of values) as one undo step; returns the rows made."""
        rows = [self.model.make_row(v) for v in values_list]
        if rows:
            self.undo_stack.push(InsertCommand(self.model, rows, text))
            self.select_uid(rows[0][UID])
        return rows

    def apply_changes(self, new_values, updates, text):
        """One undo step: insert new rows, change existing ones (uid -> {column: value})."""
        macro = QUndoCommand(text)
        rows = [self.model.make_row(v) for v in new_values]
        if rows:
            InsertCommand(self.model, rows, "", macro)
        for uid, values in updates:
            old = self.model.row_of(uid)
            for col, val in values.items():
                if old is not None and old.get(col, "") != val:
                    EditCommand(self.model, uid, col, old.get(col, ""), val, macro)
        if macro.childCount():
            self.undo_stack.push(macro)
        return rows

    def known_names(self):
        """Names recognised in the header line of a paste: column names and headers."""
        names = {}
        for i, c in enumerate(self.columns):
            names[c.name.lower()] = i
            names[c.header().strip().lower()] = i
        return names

    def paste(self):
        """Ctrl+V on the row *: the copied rows become new rows (one undo step)."""
        if not self.current_is_new_row():
            self.message.emit(_("To add the copied rows, select the row * at the end of the table, then paste."))
            return
        rows = ClipboardPaste.parse_clipboard_text(QApplication.clipboard().text())
        if not rows:
            self.message.emit(_("The clipboard holds no cells to paste."))
            return
        mapping = ClipboardPaste.header_mapping(rows[0], self.known_names())
        if mapping is not None:
            rows = rows[1:]
        else:
            start = self.view.currentIndex().column()
            mapping = list(range(start, len(self.columns)))
        values_list = []
        for cells in rows:
            values = self.new_row_defaults()
            for i, cell in enumerate(cells):
                if i < len(mapping) and mapping[i] is not None and cell.strip():
                    column = self.columns[mapping[i]].name
                    values[column] = cell.strip()
                    for col, val in self.extra_edits(values, column, cell.strip()):
                        values[col] = val
            values_list.append(values)
        self.paste_rows_ready(values_list)

    def paste_rows_ready(self, values_list):
        """Pasted rows, before they are added (subclasses check duplicates)."""
        rows = self.add_rows(values_list, _("Paste"))
        self.message.emit(_("{count} record(s) added (Ctrl+Z to cancel).").format(count=len(rows)))

    def delete_selected(self):
        uids = []
        for index in self.view.selectionModel().selectedRows():
            row = index.data(Qt.ItemDataRole.UserRole)
            if row:
                uids.append(row[UID])
        if not uids:
            return
        reply = QMessageBox.question(
            self, _("Confirm Delete"),
            _("Delete the {count} selected line(s)?").format(count=len(uids)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self.undo_stack.push(DeleteCommand(self.model, uids, _("Delete")))

    def select_all(self):
        self.view.selectAll()

    # --- checks before saving --------------------------------------------------
    def check_rows(self):
        """Common checks (required, length, whole numbers, duplicates) + the subclass ones."""
        problems, seen = [], {}
        for number, row in enumerate(self.model.rows, start=1):
            for c in self.columns:
                value = row.get(c.name, "")
                if c.required and not value:
                    problems.append(_("Line {row}: {column} is required.").format(row=number, column=c.header()))
                if c.max_len and len(value) > c.max_len:
                    problems.append(_("Line {row}: {column} has more than {size} characters.").format(
                        row=number, column=c.header(), size=c.max_len))
                if c.kind == "int" and value and not re.fullmatch(r"-?\d+", value):
                    problems.append(_("Line {row}: {column} must be a whole number ('{value}').").format(
                        row=number, column=c.header(), value=value))
            key = self.duplicate_key(row)
            if key is not None:
                if key in seen:
                    problems.append(_("Lines {first} and {row} are the same: {line}").format(
                        first=seen[key], row=number, line=self.describe(row)))
                else:
                    seen[key] = number
        return problems + self.validate(self.model.rows)

    # --- save ------------------------------------------------------------------
    table_name = None          # table of the master database
    table_columns = ()         # its columns, in order
    backed_up = None           # set shared with the window: databases already copied in this session

    def before_save(self, rows):
        """Last changes before writing (keys of new lines...); may update self.model.rows."""
        return rows

    def confirm_save(self, rows) -> bool:
        return True

    def ensure_table(self):
        """Create the table if needed (called inside the save transaction)."""

    def save(self) -> bool:
        """Write the whole table in one transaction. False: nothing written (message shown)."""
        if not self.is_dirty:
            return True
        if self.master is None:
            return False
        problems = self.check_rows()
        if problems:
            shown = problems[:15] + ([_("... and {count} other problem(s).").format(count=len(problems) - 15)]
                                     if len(problems) > 15 else [])
            QMessageBox.warning(self, _("Values refused by the database"),
                                _("Nothing was written. Correct these values and try again:") + "\n\n"
                                + "\n".join(shown))
            return False
        if not self.confirm_save(self.model.rows):
            return False
        backup_note = ""
        path = str(self.master.path)
        if self.backed_up is not None and path not in self.backed_up:
            try:
                target = self.master.backup()
                self.backed_up.add(path)
                backup_note = "\n\n" + _("Copy of the previous version: {name}").format(name=f"Backup/{target.name}")
            except Exception as e:  # noqa: BLE001 - disk full, locked file...
                reply = QMessageBox.question(
                    self, _("Backup"),
                    _("The backup copy of the database could not be made:") + f"\n{e}\n\n"
                    + _("Save the changes anyway?"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                if reply != QMessageBox.StandardButton.Yes:
                    return False
        rows = self.before_save(self.rows())
        try:
            self.ensure_table()
            self.master.replace_all(self.table_name, self.table_columns, rows)
        except Exception as e:  # noqa: BLE001 - locked file, constraint...
            try:
                self.master.conn.rollback()
            except Exception:
                pass
            QMessageBox.critical(
                self, _("Save Error"),
                _("The changes could not be saved:") + f"\n{e}\n\n"
                + _("They are still pending: close the other programs using this database, then save again."))
            return False
        self.undo_stack.setClean()
        QMessageBox.information(self, _("Saved"), _("Database changes saved successfully.") + backup_note)
        return True

    def column_widths(self):
        return [self.view.columnWidth(i) for i in range(len(self.columns))]

    def set_column_widths(self, widths):
        if len(widths) == len(self.columns):
            for i, w in enumerate(widths):
                self.view.setColumnWidth(i, max(30, w))
