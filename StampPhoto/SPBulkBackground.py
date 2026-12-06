"""
SPBulkBackground - Same colour of support for every picture
-----------------------------------------------------------
Conversion > Colour of the Support of All the Pictures...

Replaces the support of the stamps (black or greyish card, scanner lid) by the
same colour in every picture of the source folder, or in the selected ones.
The pictures keep their size (no reduction); the straightening and the crop
at the edge of the teeth of the Retouching panel can be applied at the same
time. The files are written into the destination folder, with the same name,
in their own format (TIFF stays TIFF) or as JPG; resolution (dpi) and colour
profile are kept. The originals are never replaced.

Author: Boris du Reau
Date: 2026-12-06
"""
import os

from PIL import Image
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QHBoxLayout, QLabel, QCheckBox, QSpinBox, QRadioButton,
    QToolButton, QDialogButtonBox, QColorDialog, QGroupBox
)

# Formats written as they are; the other ones are written as JPG
KEEP_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".tif": "TIFF", ".tiff": "TIFF", ".png": "PNG",
                ".bmp": "BMP", ".webp": "WEBP"}


def output_path(dest_dir: str, src_path: str, keep_format: bool) -> str:
    stem, ext = os.path.splitext(os.path.basename(src_path))
    if keep_format and ext.lower() in KEEP_FORMATS:
        return os.path.join(dest_dir, stem + ext)
    return os.path.join(dest_dir, stem + ".jpg")


def save_picture(im: Image.Image, path: str, dpi=None, icc=None, quality: int = 90):
    """Save in the format of the file name, with resolution and colour profile."""
    fmt = KEEP_FORMATS.get(os.path.splitext(path)[1].lower(), "JPEG")
    options = {}
    if dpi:
        options["dpi"] = dpi
    if icc and fmt in ("JPEG", "TIFF", "PNG", "WEBP"):
        options["icc_profile"] = icc
    if fmt == "JPEG":
        options["quality"] = quality
    elif fmt == "TIFF":
        options["compression"] = "tiff_lzw"
    elif fmt == "WEBP":
        options["quality"] = quality
    im.save(path, fmt, **options)


class BulkBackgroundDialog(QDialog):
    """Options of the conversion: colour, straightening and crop, pictures, format."""

    def __init__(self, tr, colour: QColor, straighten: bool, crop: bool, margin: int,
                 n_all: int, n_selected: int, dest_dir: str, parent=None):
        super().__init__(parent)
        self._ = tr
        self.colour = QColor(colour)
        self.setWindowTitle(self._("Colour of the Support of All the Pictures"))
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)

        intro = QLabel(self._("The support of the stamps (black or greyish card...) is replaced by the same "
                              "colour in every picture. The pictures keep their size; the originals are "
                              "not modified."))
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.btn_colour = QToolButton()
        self.btn_colour.setFixedSize(60, 24)
        self.btn_colour.clicked.connect(self._choose)
        self._show_colour()
        form.addRow(self._("New colour of the support:"), self.btn_colour)

        self.chk_straighten = QCheckBox(self._("Straighten automatically"))
        self.chk_straighten.setChecked(straighten)
        form.addRow(self.chk_straighten)
        crop_row = QHBoxLayout()
        self.chk_crop = QCheckBox(self._("Crop at the edge of the teeth"))
        self.chk_crop.setChecked(crop)
        self.spin_margin = QSpinBox()
        self.spin_margin.setRange(0, 500)
        self.spin_margin.setSuffix(" px")
        self.spin_margin.setValue(margin)
        self.spin_margin.setEnabled(crop)
        self.chk_crop.toggled.connect(self.spin_margin.setEnabled)
        crop_row.addWidget(self.chk_crop, 1)
        crop_row.addWidget(QLabel(self._("Margin:")))
        crop_row.addWidget(self.spin_margin)
        form.addRow(crop_row)
        layout.addLayout(form)

        scope = QGroupBox(self._("Pictures"))
        scope_layout = QVBoxLayout(scope)
        self.radio_all = QRadioButton(self._("All the pictures of the folder ({n})").format(n=n_all))
        self.radio_sel = QRadioButton(self._("The selected pictures ({n})").format(n=n_selected))
        self.radio_sel.setEnabled(n_selected > 0)
        (self.radio_sel if n_selected > 1 else self.radio_all).setChecked(True)
        scope_layout.addWidget(self.radio_all)
        scope_layout.addWidget(self.radio_sel)
        layout.addWidget(scope)

        fmt = QGroupBox(self._("Files written"))
        fmt_layout = QVBoxLayout(fmt)
        self.radio_keep = QRadioButton(self._("Same name and same format as the original (TIFF stays TIFF)"))
        self.radio_jpg = QRadioButton(self._("Same name, JPG format"))
        self.radio_keep.setChecked(True)
        fmt_layout.addWidget(self.radio_keep)
        fmt_layout.addWidget(self.radio_jpg)
        dest = QLabel(self._("Destination folder:") + f" {dest_dir}")
        dest.setWordWrap(True)
        dest.setStyleSheet("color: #555;")
        fmt_layout.addWidget(dest)
        layout.addWidget(fmt)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(self._("Convert"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(self._("Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _show_colour(self):
        self.btn_colour.setStyleSheet(f"background-color: {self.colour.name()}; border: 1px solid #888; "
                                      "border-radius: 3px;")
        self.btn_colour.setToolTip(self.colour.name())

    def _choose(self):
        colour = QColorDialog.getColor(self.colour, self, self._("Colour of the support"))
        if colour.isValid():
            self.colour = colour
            self._show_colour()

    def values(self) -> dict:
        return {"colour": QColor(self.colour), "straighten": self.chk_straighten.isChecked(),
                "crop": self.chk_crop.isChecked(), "margin": self.spin_margin.value(),
                "selection": self.radio_sel.isChecked(), "keep_format": self.radio_keep.isChecked()}
