"""
StampTableModel Module
----------------------
Model of the stamp table (QAbstractTableModel) and its filter/sort proxy.

The model holds every record of the open country once; filters (type, year,
catalogue number) and sorting are done by the proxy, without reading the
database again. A modified, added or deleted record only updates its own row.

As in Access, an empty row marked * is always shown at the end of the table:
typing in one of its cells, or pasting cells copied in Excel or Access on it,
adds new records.
"""

import re

from PyQt6.QtCore import Qt, QAbstractTableModel, QModelIndex, QSortFilterProxyModel
from PyQt6.QtGui import QColor

from DatabaseAdapter import (F_KEY, F_NBR, F_SUB_NBR, F_SEQUENCE, F_YEAR, F_VALCOLOR,
                             F_DESC1, F_DESC, F_WIDTH, F_HEIGHT, F_COUNTRY, F_TYPE, F_SERIE)

# Displayed columns, in this order -> field of the record tuple
# (NBR, SUB_NBR, SEQUENCE, year, valuecolor, stampDescription1, stampDescription,
#  width, height, country, type, Serie)
COLUMN_FIELDS = (F_NBR, F_SUB_NBR, F_SEQUENCE, F_YEAR, F_VALCOLOR, F_DESC1, F_DESC,
                 F_WIDTH, F_HEIGHT, F_COUNTRY, F_TYPE, F_SERIE)
TYPE_COLUMN = COLUMN_FIELDS.index(F_TYPE)

RecordRole = Qt.ItemDataRole.UserRole


def natural_key(text: str):
    """'2' before '10', '12a' after '12' when sorting a column."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.lower())
            for part in re.split(r"(\d+)", text or "") if part]


class StampTableModel(QAbstractTableModel):

    def __init__(self, headers, parent=None):
        super().__init__(parent)
        self._headers = list(headers)
        self._records = []
        self._new_row = False      # the empty row * at the end (once a database is open)
        # Called with (old_record, field, new_value) when a cell is edited
        self.edit_handler = None
        # Called with (field, value) when a cell of the new row * is typed in
        self.new_row_handler = None

    # --- content -------------------------------------------------------
    def set_records(self, records):
        self.beginResetModel()
        self._records = list(records)
        self._new_row = True
        self.endResetModel()

    def is_new_row(self, row: int) -> bool:
        return self._new_row and row == len(self._records)

    def records(self):
        return list(self._records)

    def record(self, row: int):
        return self._records[row] if 0 <= row < len(self._records) else None

    def rows_of_key(self, key):
        key = str(key)
        return [row for row, rec in enumerate(self._records) if rec[F_KEY] == key]

    def update_record(self, record):
        """Replace the record(s) of the same key."""
        for row in self.rows_of_key(record[F_KEY]):
            self._records[row] = tuple(record)
            self.dataChanged.emit(self.index(row, 0), self.index(row, self.columnCount() - 1))

    def add_record(self, record):
        row = len(self._records)
        self.beginInsertRows(QModelIndex(), row, row)
        self._records.append(tuple(record))
        self.endInsertRows()

    def remove_key(self, key):
        for row in reversed(self.rows_of_key(key)):
            self.beginRemoveRows(QModelIndex(), row, row)
            del self._records[row]
            self.endRemoveRows()

    # --- Qt model interface ---------------------------------------------
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._records) + (1 if self._new_row else 0)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMN_FIELDS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal
                and 0 <= section < len(self._headers)):
            return self._headers[section]
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Vertical:
            return "*" if self.is_new_row(section) else ""
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if self.is_new_row(index.row()):
            if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
                return ""
            if role == Qt.ItemDataRole.BackgroundRole:
                return QColor("#f0f4f8")
            return None
        record = self._records[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return record[COLUMN_FIELDS[index.column()]]
        if role == RecordRole:
            return record
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsEditable)

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        """A cell edited in the table: the change goes through the undo stack."""
        if not index.isValid() or role != Qt.ItemDataRole.EditRole:
            return False
        field = COLUMN_FIELDS[index.column()]
        new_value = str(value if value is not None else "").strip()
        if self.is_new_row(index.row()):
            if new_value and self.new_row_handler:
                self.new_row_handler(field, new_value)
            return bool(new_value)
        record = self._records[index.row()]
        if record[field] == new_value:
            return False
        if self.edit_handler:
            self.edit_handler(record, field, new_value)
        return True


class StampFilterProxy(QSortFilterProxyModel):
    """Type / year / catalogue number filters and natural sorting."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._type = None
        self._year = None
        self._nbr = ""

    def set_filters(self, stamp_type=None, year=None, nbr_text=""):
        self._type = stamp_type
        self._year = year
        self._nbr = (nbr_text or "").strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row, source_parent):
        if self.sourceModel().is_new_row(source_row):
            return True          # the new row * is always shown
        record = self.sourceModel().record(source_row)
        if record is None:
            return False
        if self._type is not None and record[F_TYPE] != self._type:
            return False
        if self._year is not None and record[F_YEAR] != self._year:
            return False
        if self._nbr and self._nbr not in record[F_NBR].lower():
            return False
        return True

    def lessThan(self, left, right):
        model = self.sourceModel()
        # The new row * stays at the end, whatever the sort order
        ascending = self.sortOrder() == Qt.SortOrder.AscendingOrder
        if model.is_new_row(left.row()):
            return not ascending
        if model.is_new_row(right.row()):
            return ascending
        left_text = model.data(left) or ""
        right_text = model.data(right) or ""
        return natural_key(left_text) < natural_key(right_text)
