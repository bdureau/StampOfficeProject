"""
ClipboardPaste Module
---------------------
Reading of cells copied in Excel or Access (text of the clipboard: one line per
row, cells separated by tabs) and their conversion into new stamp records.

- Excel puts between quotes the cells that contain a line break or a tab;
  Access copies the field names as first line.
- A first line made of field names (NBR, SUB_NBR, Type...) or of the table
  headers gives the column of each cell; otherwise the cells fill the table
  columns in their order, from the column where the cursor is.
"""

import csv
import io

from DatabaseAdapter import FIELDS, F_KEY, F_NBR, F_TYPE, F_SEQUENCE, F_ASCII_SEQ, F_COUNTRY
from StampSequence import sequence_fields


def parse_clipboard_text(text: str):
    """Rows (lists of cells) of a tab-separated text; empty rows are dropped."""
    if not text:
        return []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    rows = None
    if '"' in text:
        # Excel quotes the cells that hold a line break: read them as Excel writes them.
        # Kept only if a cell really spans several lines, so that a plain quote
        # in a cell (10" rouge) is not taken for a quoted cell.
        try:
            quoted = list(csv.reader(io.StringIO(text), delimiter="\t", quotechar='"', strict=True))
            if any("\n" in cell for row in quoted for cell in row):
                rows = quoted
        except csv.Error:
            rows = None
    if rows is None:
        rows = [line.split("\t") for line in text.split("\n")]
    return [row for row in rows if any(cell.strip() for cell in row)]


def header_mapping(first_row, known_names):
    """
    Field index of each cell when the first row is a header line, else None.
    known_names: {lower-case name: field index} (field names and table headers).
    """
    cells = [cell.strip().lower() for cell in first_row]
    non_empty = [c for c in cells if c]
    if not non_empty:
        return None
    matches = [c for c in non_empty if c in known_names]
    if not matches or len(matches) * 2 < len(non_empty):
        return None
    return [known_names.get(c) for c in cells]


def rows_to_field_values(rows, column_fields, start_column, known_names):
    """
    Values to write for each pasted row: list of {field index: value}.
    Returns (values, ignored_cells) - cells beyond the last column, and the
    key column of an Access copy (new keys are always given), are ignored.
    """
    if not rows:
        return [], 0
    mapping = header_mapping(rows[0], known_names)
    if mapping is not None:
        rows = rows[1:]
    else:
        mapping = list(column_fields[start_column:])

    values, ignored = [], 0
    for row in rows:
        record = {}
        for index, cell in enumerate(row):
            field = mapping[index] if index < len(mapping) else None
            if field is None or field == F_KEY:
                if cell.strip():
                    ignored += 1
                continue
            record[field] = cell.strip()
        if any(record.values()):
            values.append(record)
    return values, ignored


def with_sequence(record):
    """Record whose sequence and ascii_seq are computed from its number, as the
    Access function GenerateSequence does. Without a number, they are kept."""
    computed = sequence_fields(record[F_NBR])
    if computed is None:
        return tuple(record)
    record = list(record)
    record[F_SEQUENCE], record[F_ASCII_SEQ] = computed
    return tuple(record)


def build_records(field_values, first_key: int, defaults: dict):
    """
    New records (FIELDS order) from the pasted values: new keys; sequence and
    ascii_seq computed from the number; an empty type or country gets the
    values of the database.
    """
    records = []
    key = first_key
    for values in field_values:
        record = [""] * len(FIELDS)
        for field, value in values.items():
            record[field] = value
        record[F_KEY] = str(key)
        key += 1
        record = list(with_sequence(record))
        for field in (F_TYPE, F_COUNTRY):
            if not record[field]:
                record[field] = defaults.get(field, "")
        records.append(tuple(record))
    return records
