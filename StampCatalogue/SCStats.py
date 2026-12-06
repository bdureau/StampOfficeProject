"""
Collection Statistics
---------------------
Figures of one collection against its country catalogue, and the dialog that
shows them (menu Tools > Statistics...).

- compute_statistics() is pure: it takes the catalogue records and the saved
  items of the collection and returns the figures, so it can be tested alone.
- StatisticsDialog displays them in the current language.

Author: Boris du Reau
Date: 2026-12-03
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QLabel, QProgressBar, QTableWidget,
    QTableWidgetItem, QHeaderView, QDialogButtonBox, QGroupBox, QAbstractItemView
)

from SCAppLanguage import _
from SCDatabase import (STATUS_OWNED, STATUS_WANTED, STATUS_ORDERED, CONDITION_LABELS,
                        condition_label)


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def compute_statistics(stamps, user_items) -> dict:
    """Figures of a collection.

    stamps: catalogue records (nbr, year, type, valuecolor, description, key, sub_nbr).
    user_items: {record key: (status, condition, quantity, price, notes)}.
    """
    total = len(stamps)
    keys = set()
    by_type = {}
    owned = wanted = ordered = copies = 0
    spent = 0.0
    conditions = {code: 0 for code, _msgid in CONDITION_LABELS}

    for stamp in stamps:
        stype, key = stamp[2], str(stamp[5])
        keys.add(key)
        row = by_type.setdefault(str(stype or ""), [0, 0])
        row[0] += 1
        item = user_items.get(key)
        if not item:
            continue
        status, condition, quantity, price = item[0], item[1], item[2], item[3]
        spent += _number(price)
        if status == STATUS_OWNED:
            owned += 1
            row[1] += 1
            copies += int(_number(quantity, 1)) if quantity not in (None, "") else 1
            if condition in conditions:
                conditions[condition] += 1
        elif status == STATUS_WANTED:
            wanted += 1
        elif status == STATUS_ORDERED:
            ordered += 1

    # Items saved in the collection whose record is no longer in the catalogue
    outside = [k for k in user_items if str(k) not in keys]
    for k in outside:
        spent += _number(user_items[k][3])

    return {
        "total": total,
        "owned": owned,
        "missing": total - owned,
        "wanted": wanted,
        "ordered": ordered,
        "copies": copies,
        "spent": round(spent, 2),
        "percent": (100.0 * owned / total) if total else 0.0,
        "conditions": conditions,
        "by_type": sorted((t, n, o) for t, (n, o) in by_type.items()),
        "outside": len(outside),
    }


def format_amount(value: float) -> str:
    """Amount with two decimals, in the French or English way."""
    from SCAppLanguage import get_language
    text = f"{value:,.2f}"
    if get_language() == "fr":
        text = text.replace(",", " ").replace(".", ",")
    return text


def format_percent(value: float) -> str:
    from SCAppLanguage import get_language
    text = f"{value:.1f}"
    return (text.replace(".", ",") + " %") if get_language() == "fr" else text + "%"


class StatisticsDialog(QDialog):
    """Statistics of one collection: progress, figures and progress by type."""

    def __init__(self, collection_name: str, country: str, stats: dict, parent=None, currency: str = ""):
        super().__init__(parent)
        self.setWindowTitle(_("Collection Statistics"))
        self.resize(560, 620)
        layout = QVBoxLayout(self)

        title = QLabel(f"<b>{collection_name}</b> — {country}")
        title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(title)

        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(int(round(stats["percent"] * 10)))
        bar.setFormat(_("{percent} of the catalogue").format(percent=format_percent(stats["percent"])))
        bar.setTextVisible(True)
        layout.addWidget(bar)
        self.progress = bar

        figures = QGroupBox(_("Figures"))
        form = QFormLayout(figures)
        rows = [
            (_("Stamps in the catalogue:"), str(stats["total"])),
            (_("Owned:"), str(stats["owned"])),
            (_("Missing:"), str(stats["missing"])),
            (_("Manco (Wanted):"), str(stats["wanted"])),
            (_("Ordered:"), str(stats["ordered"])),
            (_("Copies owned (quantity):"), str(stats["copies"])),
            (_("Total purchase price:"), (format_amount(stats["spent"]) + " " + currency).strip()),
        ]
        for code, _msgid in CONDITION_LABELS:
            rows.append((_("{condition}:").format(condition=condition_label(code)),
                         str(stats["conditions"].get(code, 0))))
        if stats["outside"]:
            rows.append((_("Saved stamps no longer in the catalogue:"), str(stats["outside"])))
        self.values = {}
        for label, value in rows:
            value_label = QLabel(value)
            value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            form.addRow(label, value_label)
            self.values[label] = value
        layout.addWidget(figures)

        types_box = QGroupBox(_("Progress by type"))
        types_layout = QVBoxLayout(types_box)
        table = QTableWidget(len(stats["by_type"]), 4)
        table.setHorizontalHeaderLabels([_("Type"), _("Catalogue"), _("Owned"), _("Progress")])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        for r, (stype, n, o) in enumerate(stats["by_type"]):
            cells = [stype or _("(no type)"), str(n), str(o), format_percent(100.0 * o / n if n else 0.0)]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                table.setItem(r, c, item)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        types_layout.addWidget(table)
        layout.addWidget(types_box, 1)
        self.table = table

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
