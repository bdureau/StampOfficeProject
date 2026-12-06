"""
PochettesTab Module
-------------------
Tab "Mount boxes" of StampDatabase: table StampBox of the master database,
used by Stamp Album to choose the box of a stamp from its size.

    id           number of the box (the next free one for a new box)
    pochette     name, "Pochette <width>x<height>" by default
    designation  label, "Etiq-<width>x<height>" by default
    LX, LY       width and height in millimetres (whole numbers)

The name and the label follow the size while they are the automatic ones.
"""

import re

from PyQt6.QtWidgets import QLabel, QMessageBox

from MasterDatabase import STAMPBOX_COLUMNS, STAMPBOX_SIZES
from TableEditor import TableEditor, Column
from SDAppLanguage import translator

_ = translator('StampDatabase')   # follows live language changes


def default_name(width, height):
    return f"Pochette {width}x{height}"


def default_designation(width, height):
    return f"Etiq-{width}x{height}"


def _size(text):
    text = (text or "").strip()
    return int(text) if re.fullmatch(r"\d+", text) and int(text) > 0 else None


class PochettesTab(TableEditor):
    table_name = "StampBox"
    table_columns = STAMPBOX_COLUMNS

    def __init__(self, config_manager, parent=None):
        columns = [
            Column("id", lambda: _("Id"), kind="int", width=60),
            Column("pochette", lambda: _("Name"), required=True, max_len=STAMPBOX_SIZES["pochette"], width=200),
            Column("designation", lambda: _("Designation"), max_len=STAMPBOX_SIZES["designation"], width=200),
            Column("LX", lambda: _("Width (mm)"), kind="int", required=True, width=90),
            Column("LY", lambda: _("Height (mm)"), kind="int", required=True, width=90),
        ]
        super().__init__(columns, parent)
        self.view.horizontalHeader().setStretchLastSection(False)   # short columns: no stretched last one
        self.config = config_manager
        self.master = None
        self.lbl_help = QLabel()
        self.lbl_help.setWordWrap(True)
        self.top_layout.addWidget(self.lbl_help)
        self.lbl_info = QLabel()
        self.lbl_info.setStyleSheet("color: #975a16;")
        self.lbl_info.hide()
        self.top_layout.addWidget(self.lbl_info)
        self.retranslate()
        widths = self.config.get_setting("pochettes_column_widths")
        try:
            self.set_column_widths([int(x) for x in widths.split(",") if x.strip()])
        except ValueError:
            pass

    def retranslate(self):
        super().retranslate()
        self.lbl_help.setText(_("Mount boxes offered by Stamp Album. Sizes in millimetres; the name and the "
                                "designation follow the size unless you type other ones."))
        self.view.verticalHeader().setToolTip(
            _("Row *: type a value or paste rows copied in Excel or Access (Ctrl+V) to add lines."))

    def set_master(self, master, message=""):
        self.master = master
        rows = [] if master is None else master.load("StampBox", STAMPBOX_COLUMNS, ("LX", "LY"))
        self.load(rows)
        self.setEnabled(master is not None)
        self.lbl_info.setText(message)
        self.lbl_info.setVisible(bool(message))

    def remember_filters(self):
        self.config.save_setting(pochettes_column_widths=",".join(str(w) for w in self.column_widths()))

    # ------------------------------------------------------------------ hooks
    def new_row_defaults(self):
        used = [int(r["id"]) for r in self.model.rows if r["id"].isdigit()]
        return {"id": str(max(used, default=0) + 1)}

    def extra_edits(self, row, column, value):
        """New width or height: the name and the designation follow if they were automatic."""
        if column not in ("LX", "LY"):
            return []
        old_w, old_h = _size(row.get("LX")), _size(row.get("LY"))
        new_w = _size(value) if column == "LX" else old_w
        new_h = _size(value) if column == "LY" else old_h
        if new_w is None or new_h is None:
            return []
        edits = []
        name = row.get("pochette", "").strip()
        if not name or (old_w and old_h and name == default_name(old_w, old_h)):
            edits.append(("pochette", default_name(new_w, new_h)))
        designation = row.get("designation", "").strip()
        if not designation or (old_w and old_h and designation == default_designation(old_w, old_h)):
            edits.append(("designation", default_designation(new_w, new_h)))
        return edits

    def validate(self, rows):
        problems = []
        for number, row in enumerate(rows, start=1):
            for column in ("LX", "LY"):
                if row[column] and _size(row[column]) is None:
                    problems.append(_("Line {row}: the sizes must be whole numbers greater than 0.").format(row=number))
                    break
        return problems

    def confirm_save(self, rows):
        """Two boxes with the same name: allowed (the database already has some), after a warning."""
        seen, doubles = set(), []
        for row in rows:
            name = row["pochette"].strip().lower()
            if name in seen and row["pochette"] not in doubles:
                doubles.append(row["pochette"])
            seen.add(name)
        if not doubles:
            return True
        reply = QMessageBox.question(
            self, _("Mount boxes (pochettes)"),
            _("These names are used by several boxes: {names}. Save anyway?").format(names=", ".join(doubles)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        return reply == QMessageBox.StandardButton.Yes
