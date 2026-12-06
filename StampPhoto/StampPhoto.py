"""
StampPhoto - Main Application Window
------------------------------------
Photo and stamp viewer and batch resolution converter designed for
collectors and philatelists. Part of the stampOffice suite.

Browses the pictures of a source folder and converts the current picture,
the selected pictures or all of them, to JPG at a low, medium or high
resolution (or all three), into a destination folder. The interface language
(French / English) can be changed while the application runs.

Browsing:
  - the pictures are listed in alphabetical order (natural order: "timbre2"
    before "timbre10", upper/lower case and accents ignored);
  - the name of the current picture is shown under the preview;
  - typing the beginning of a name (pattern) selects every picture whose name
    starts with it; * and ? wildcards may be used ("France_18*_ceres");
  - a panel on the right of the picture shows its file size (KB), format,
    width and height in pixels, resolution (dpi) and estimated size in mm.

Conversion rules:
  - the configured size (low/medium/high) limits the longest side of the
    picture, so portrait and landscape pictures are reduced alike;
  - custom resolutions in pixels can be typed directly into the combo box;
  - the EXIF orientation of camera and phone pictures is applied;
  - transparent areas are filled with white (JPG has no transparency);
  - a picture that cannot be read or written is reported, the others are
    still converted;
  - existing files in the destination are only replaced after confirmation,
    and two pictures with the same name (timbre.png, timbre.jpg) produce
    different files;
  - 16-bit scans are reduced to 8 bits (not clipped to white); the resolution
    (dpi) is written in the JPG, recalculated for the new size so that the
    size in mm stays right; the colour profile (ICC) is kept;
  - retouching (see SPRetouch): rotation by quarter turns, automatic
    straightening, crop at the edge of the perforation teeth with a margin,
    new colour for the support of the stamp.

Viewing: zoom with the mouse wheel, 100 % (Ctrl+1), fit (Ctrl+0); Page Up /
Page Down: previous / next picture; F5: read the folder again.
Tools > Stamps Without Photo: stamps of a country database whose photo is
missing in Photos/<country> (see SPCatalogue).

Compiled version: the icons (Images), translations (locale) and manuals (Help)
are found next to the executable, in its parent folder, or inside the
executable when they were bundled (see SPAppPaths and StampPhoto.spec).
"StampPhoto --diag" shows where they are looked for.

Author: Boris du Reau
Date: 2026-11-01
"""

# Modules shared by the suite (StampOfficeCommon, in the parent folder of this program)
import os as _os
import sys as _sys
_SUITE_DIR = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _SUITE_DIR not in _sys.path:
    _sys.path.insert(0, _SUITE_DIR)

import os
import re
import sys
import fnmatch
import gettext
import configparser
import unicodedata
from typing import Optional
from collections import Counter
from pathlib import Path
from PIL import Image, ImageOps, UnidentifiedImageError

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QFileDialog, QMessageBox, QComboBox,
    QProgressBar, QStatusBar, QToolBar, QListWidget, QListWidgetItem, QLineEdit,
    QSplitter, QAbstractItemView, QGroupBox, QFormLayout, QCheckBox, QSpinBox,
    QDoubleSpinBox, QColorDialog, QToolButton, QGridLayout, QScrollArea
)
from PyQt6.QtGui import (QAction, QActionGroup, QPixmap, QIcon, QCloseEvent, QImageReader, QDesktopServices,
                         QIntValidator, QKeySequence, QImage, QColor)
from PyQt6.QtCore import Qt, QLibraryInfo, QLocale, QTranslator, QUrl, QItemSelectionModel, QTimer

import SPRetouch
from SPRetouch import RetouchSettings, to_rgb8, retouch, output_dpi
from SPZoomView import ZoomView

from SPAbout import SPAboutDlg
from StampOfficeCommon.SuiteIcons import suite_icon, TOOLBAR_SIZE
from SPConfig import SPConfigDialog

from SPAppIcon import embedded_app_icon
from StampOfficeCommon import ConfigFile
from SPAppPaths import (get_config_path as _config_path_in_app, get_images_dir, get_app_dir,
                        get_locale_dir, find_resource, find_program_file, diagnostic_report)

CONFIG_FILE = "StampPhoto.cfg"
APP_ICON_PNG = "StampPhoto.png"     # in the Images folder (../Images)
APP_ICON_ICO = "StampPhoto.ico"     # next to StampPhoto.py / StampPhoto.exe (also used to build the .exe)
APP_USER_MODEL_ID = "stampOffice.StampPhoto"
GETTEXT_DOMAIN = "StampPhoto"

# Resolution assumed to estimate the size in mm when the file has none, or only
# the 72/96 dpi that cameras and screens write by default (not a scan resolution)
ASSUMED_SCAN_DPI = 300
MIN_REAL_DPI = 100

# User manuals, in the Help folder (../Help)
MANUALS = {
    "fr": "StampPhoto Manuel utilisateur.pdf",
    "en": "StampPhoto User Manual.pdf",
}
VALID_EXTENSIONS = ('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp')

# Conversion targets: key, configuration option, default size (px), file name suffix
RESOLUTIONS = [
    ("low", "low_width", "800", "_low"),
    ("med", "medium_width", "1600", "_med"),
    ("high", "high_width", "2400", "_high"),
]

# Icon files used by the window (all in the Images folder)
ICON_FILES = ("exit.png", "config.png", "manual.svg.png", "about.png", "folder_source.svg.png",
              "folder_dest.svg.png", "convert_single.svg.png", "convert_all.svg.png", APP_ICON_PNG)


# ============================================================================
# Application paths (see SPAppPaths: works from the sources and compiled)
# ============================================================================

def get_config_path() -> Path:
    """StampPhoto.cfg in the application folder (never in the temporary folder
    of a one-file executable, which is deleted on exit)."""
    return _config_path_in_app(CONFIG_FILE)


IMAGES_DIR = get_images_dir()


def get_app_icon() -> QIcon:
    """Application icon of the title bars and the taskbar."""
    icon = QIcon()
    for path in (find_program_file(APP_ICON_ICO), find_resource("Images", APP_ICON_PNG)):
        if path is not None:
            icon.addFile(str(path))
    if icon.pixmap(32, 32).isNull():
        icon = embedded_app_icon()
    return icon


def app_icon_source() -> str:
    """Where the application icon comes from (for StampPhoto --diag)."""
    for path in (find_program_file(APP_ICON_ICO), find_resource("Images", APP_ICON_PNG)):
        if path is not None and not QIcon(str(path)).pixmap(32, 32).isNull():
            return str(path)
    return "icon embedded in the program (SPAppIcon)"


def set_windows_app_id():
    """On Windows, give the process its own identity so that the taskbar shows
    the StampPhoto icon instead of the Python icon."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except (AttributeError, OSError):
            pass


_qt_translator = None


def install_qt_translator(lang: str):
    """Load Qt's own translations (Yes / No buttons of the message boxes...)."""
    global _qt_translator
    app = QApplication.instance()
    if app is None:
        return
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    translator = QTranslator(app)
    if translator.load(QLocale(lang), "qtbase", "_",
                       QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
        _qt_translator = translator


# ============================================================================
# Picture conversion
# ============================================================================

def prepare_rgb(im: Image.Image) -> Image.Image:
    """Picture ready to be saved as JPG: EXIF orientation applied, 16-bit scans
    reduced to 8 bits and transparent areas filled with white (see SPRetouch)."""
    return to_rgb8(im)


def load_for_output(im: Image.Image):
    """(8-bit RGB picture, ICC profile to write or None).
    The colour profile of an RGB picture is kept; a CMYK picture with a profile
    is converted to sRGB with it; a grey profile is not valid in an RGB JPG."""
    icc = im.info.get("icc_profile")
    if im.mode == "CMYK" and icc:
        try:
            from io import BytesIO
            from PIL import ImageCms
            im = ImageOps.exif_transpose(im)
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(BytesIO(icc)),
                                           ImageCms.createProfile("sRGB"), outputMode="RGB")
            return to_rgb8(im), None
        except Exception:   # noqa: BLE001 - damaged profile: plain conversion
            return to_rgb8(im), None
    keep = icc if im.mode in ("RGB", "RGBA", "P", "RGBX") else None
    return to_rgb8(im), keep


def pil_to_qpixmap(im: Image.Image) -> QPixmap:
    rgb = im.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimage = QImage(data, rgb.width, rgb.height, 3 * rgb.width, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimage.copy())


PREVIEW_SIZE = 1600      # longest side of the retouched preview


def resize_longest_side(im: Image.Image, max_side: int) -> Image.Image:
    """Reduce the picture so that its longest side is at most max_side
    (smaller pictures are not enlarged)."""
    width, height = im.size
    longest = max(width, height)
    if longest <= max_side:
        return im.copy()
    scale = max_side / longest
    new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return im.resize(new_size, Image.Resampling.LANCZOS)


# ============================================================================
# Picture information (size, pixels, resolution, size in mm)
# ============================================================================

def _as_float(value):
    try:
        if isinstance(value, tuple):
            return float(value[0]) / float(value[1]) if value[1] else None
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def read_picture_info(path: str) -> dict:
    """File size, format, size in pixels (as displayed, EXIF orientation applied)
    and resolution in dpi (None when the file does not record one).
    Only the header of the file is read, not the whole picture."""
    info = {"bytes": os.path.getsize(path), "format": "", "width": 0, "height": 0, "dpi": None}
    with Image.open(path) as im:
        info["format"] = im.format or os.path.splitext(path)[1].lstrip(".").upper()
        width, height = im.size
        exif = im.getexif()
        if exif.get(0x0112) in (5, 6, 7, 8):
            width, height = height, width
        info["width"], info["height"] = width, height

        dpi = None
        raw = im.info.get("dpi")
        if raw:
            dpi = (_as_float(raw[0]), _as_float(raw[1]))
        elif 0x011A in exif:
            x, y = _as_float(exif.get(0x011A)), _as_float(exif.get(0x011B, exif.get(0x011A)))
            unit = exif.get(0x0128, 2)
            if x and y:
                dpi = (x * 2.54, y * 2.54) if unit == 3 else (x, y)
        if dpi and dpi[0] and dpi[1] and dpi[0] > 1 and dpi[1] > 1:
            if exif.get(0x0112) in (5, 6, 7, 8):
                dpi = (dpi[1], dpi[0])
            info["dpi"] = (round(dpi[0], 1), round(dpi[1], 1))
    return info


def estimated_size_mm(info: dict, override_dpi: float = None):
    """(width mm, height mm, dpi used, assumed?, forced?) from pixels and resolution.
    If override_dpi is provided (>0), it overrides both file DPI and default assumed values."""
    if override_dpi and override_dpi > 0:
        return (info["width"] / override_dpi * 25.4,
                info["height"] / override_dpi * 25.4,
                (override_dpi, override_dpi),
                False,
                True)

    dpi = info.get("dpi")
    assumed = not dpi or min(dpi) < MIN_REAL_DPI
    dpi_x, dpi_y = (ASSUMED_SCAN_DPI, ASSUMED_SCAN_DPI) if assumed else dpi
    return info["width"] / dpi_x * 25.4, info["height"] / dpi_y * 25.4, (dpi_x, dpi_y), assumed, False


# ============================================================================
# Names: alphabetical order and pattern search
# ============================================================================

def fold_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def natural_key(name: str):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", fold_text(name))]


def name_starts_with(name: str, pattern: str) -> bool:
    pattern = fold_text(pattern.strip())
    if not pattern:
        return False
    name = fold_text(name)
    if any(c in pattern for c in "*?["):
        return fnmatch.fnmatchcase(name, pattern + "*")
    return name.startswith(pattern)


class StampPhotoApp(QMainWindow):
    """Main application window for the StampPhoto tool."""

    def __init__(self):
        super().__init__()
        self.setWindowIcon(get_app_icon())

        self.images = []
        self.current_index = -1
        self.source_dir = ""
        self.dest_dir = ""

        self._pixmap_cache = (None, QPixmap())
        self._picture_info = None
        # Retouching: per picture {path: [quarter turns, manual angle]}, preview caches
        self.edits = {}
        self._preview_base = (None, None, 1.0)
        self._preview_cache = (None, None, None)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(200)
        self._preview_timer.timeout.connect(lambda: self._update_image_display(keep_view=True))

        self._busy = False
        self._stop_requested = False
        self._close_after_batch = False

        self.config_path = get_config_path()
        # RawConfigParser: a folder name may contain "%" (no interpolation)
        self.config = configparser.RawConfigParser()
        self._load_config()
        self._setup_translation()

        self._init_ui()
        self.retranslate_ui()

        if self.source_dir and os.path.isdir(self.source_dir):
            self._load_images_from_source()

        self._warn_missing_resources()

    def _warn_missing_resources(self):
        missing = []
        if find_resource("Images", "exit.png") is None:
            missing.append("Images")
        mo = Path(GETTEXT_DOMAIN + ".mo")
        if self.current_lang != "en" and not (
                get_locale_dir(GETTEXT_DOMAIN, self.current_lang) / self.current_lang / "LC_MESSAGES" / mo).is_file():
            missing.append("locale")
        if missing:
            self.status.showMessage(
                self._("Folder(s) not found: {folders}. Start StampPhoto with --diag for details.")
                .format(folders=", ".join(missing)), 15000)

    # ------------------------------------------------------------------ configuration
    def _load_config(self):
        self.config["General"] = {
            "language": "fr",
            "last_source_dir": "",
            "last_dest_dir": "",
            "jpeg_quality": "85",
            "forced_dpi": "auto"
        }
        self.config["Retouch"] = {
            "straighten": "no",
            "crop": "no",
            "margin": "10",
            "change_background": "no",
            "background": "#ffffff",
            "tolerance": "0",
            "preview": "yes"
        }
        self.config["Resolutions"] = {
            "low_width": "800",
            "medium_width": "1600",
            "high_width": "2400"
        }

        source = None
        legacy = Path.cwd() / CONFIG_FILE
        if self.config_path.exists():
            source = self.config_path
        elif legacy.exists():
            source = legacy

        if source is not None:
            self._read_config_file(source)
        else:
            ConfigFile.apply_shared(self.config)     # language shared by the suite

        self.current_lang = self.config.get("General", "language", fallback="fr")
        self.source_dir = self.config.get("General", "last_source_dir", fallback="")
        self.dest_dir = self.config.get("General", "last_dest_dir", fallback="")

        if source != self.config_path:
            self._save_config()

    def _read_config_file(self, path: Path):
        """Common format of the suite (UTF-8, or cp1252 for old files); the language
        shared by the suite (StampOffice.cfg) is applied."""
        try:
            ConfigFile.read_into(self.config, path)
        except configparser.Error:
            pass

    def _save_config(self):
        if not self.config.has_section("General"):
            self.config.add_section("General")

        self.config["General"]["language"] = getattr(self, "current_lang", "fr")
        self.config["General"]["last_source_dir"] = getattr(self, "source_dir", "")
        self.config["General"]["last_dest_dir"] = getattr(self, "dest_dir", "")
        if hasattr(self, "combo_force_dpi"):
            self.config["General"]["forced_dpi"] = self._current_forced_dpi_str()
        if hasattr(self, "chk_straighten"):
            if not self.config.has_section("Retouch"):
                self.config.add_section("Retouch")
            r = self.config["Retouch"]
            r["straighten"] = "yes" if self.chk_straighten.isChecked() else "no"
            r["crop"] = "yes" if self.chk_crop.isChecked() else "no"
            r["margin"] = str(self.spin_margin.value())
            r["change_background"] = "yes" if self.chk_background.isChecked() else "no"
            r["background"] = self.background_colour.name()
            r["tolerance"] = str(self.spin_tolerance.value())
            r["preview"] = "yes" if self.chk_preview.isChecked() else "no"

        try:
            ConfigFile.write(self.config, self.config_path)      # also StampOffice.cfg (language)
        except OSError as e:
            if hasattr(self, "status"):
                self.status.showMessage(f"{self._('Settings could not be saved:')} {e}", 6000)

    # ------------------------------------------------------------------ language
    def _setup_translation(self):
        try:
            translation = gettext.translation(
                domain=GETTEXT_DOMAIN,
                localedir=str(get_locale_dir(GETTEXT_DOMAIN, self.current_lang)),
                languages=[self.current_lang],
                fallback=True
            )
            self._ = translation.gettext
        except Exception:
            self._ = lambda s: s
        install_qt_translator(self.current_lang)

    def set_language(self, lang_code: str):
        if self.current_lang != lang_code:
            self.current_lang = lang_code
            self._save_config()
            self._setup_translation()
            self.retranslate_ui()
        else:
            self._update_language_checks()

    def _update_language_checks(self):
        self.action_lang_fr.setChecked(self.current_lang == "fr")
        self.action_lang_en.setChecked(self.current_lang == "en")

    # ------------------------------------------------------------------ user interface
    def _init_ui(self):
        """Initialize widgets, layouts, menus, and separate toolbars."""
        self.setMinimumSize(880, 680)

        # ------------------------------------------------------------------ Menus and toolbars
        # Same order as every application of the suite: File, Conversion, Configuration, Help,
        # and one toolbar per menu, as in Stamp Album (texts: retranslate_ui).
        def action(icon, slot, shortcut=None):
            act = QAction(suite_icon(icon, IMAGES_DIR), "", self)
            if shortcut is not None:
                act.setShortcut(QKeySequence(shortcut))
            act.triggered.connect(slot)
            return act

        self.act_source = action("folder_source", self._choose_source_dir, QKeySequence.StandardKey.Open)
        self.act_dest = action("folder_dest", self._choose_dest_dir)
        self.action_exit = action("quit", self.close, "Ctrl+Q")
        self.act_tb_convert = action("convert_one", self._convert_current_or_selection)
        self.act_tb_convert_all = action("convert_all", self._convert_all)
        self.act_stop = action("stop", self._request_stop, "Esc")
        self.act_bulk_background = action("image", self._bulk_background)
        self.act_stop.setEnabled(False)
        self.action_preferences = action("settings", self._open_config_dialog)
        # View: zoom and navigation
        self.act_zoom_in = action("zoom", lambda: self.view.zoom_in(), QKeySequence.StandardKey.ZoomIn)
        self.act_zoom_out = action("", lambda: self.view.zoom_out(), QKeySequence.StandardKey.ZoomOut)
        self.act_zoom_100 = action("", lambda: self.view.actual_size(), "Ctrl+1")
        self.act_zoom_fit = action("", lambda: self.view.fit(), "Ctrl+0")
        self.act_prev = action("", self._prev_image, QKeySequence.StandardKey.MoveToPreviousPage)
        self.act_next = action("", self._next_image, QKeySequence.StandardKey.MoveToNextPage)
        self.act_first = action("", self._first_image, "Ctrl+Home")
        self.act_last = action("", self._last_image, "Ctrl+End")
        self.act_refresh = action("", self._refresh_folder, QKeySequence.StandardKey.Refresh)
        # Tools
        self.act_missing = action("report", self._show_missing_photos)
        self.action_manual = action("manual", self._show_manual, QKeySequence.StandardKey.HelpContents)
        self.action_about = action("about", self._show_about)

        menubar = self.menuBar()
        self.menu_file = menubar.addMenu("")
        for act in (self.act_source, self.act_dest, None, self.action_exit):
            self.menu_file.addSeparator() if act is None else self.menu_file.addAction(act)
        self.menu_view = menubar.addMenu("")
        for act in (self.act_zoom_in, self.act_zoom_out, self.act_zoom_100, self.act_zoom_fit, None,
                    self.act_prev, self.act_next, self.act_first, self.act_last, None, self.act_refresh):
            self.menu_view.addSeparator() if act is None else self.menu_view.addAction(act)
        self.menu_conversion = menubar.addMenu("")
        for act in (self.act_tb_convert, self.act_tb_convert_all, None, self.act_bulk_background, None,
                    self.act_stop):
            self.menu_conversion.addSeparator() if act is None else self.menu_conversion.addAction(act)
        self.menu_tools = menubar.addMenu("")
        self.menu_tools.addAction(self.act_missing)
        self.menu_config = menubar.addMenu("")
        self.menu_config.addAction(self.action_preferences)
        self.menu_lang = self.menu_config.addMenu(suite_icon("language", IMAGES_DIR), "")
        self.lang_group = QActionGroup(self)
        self.lang_group.setExclusive(True)
        self.action_lang_fr = QAction("Français", self, checkable=True)
        self.action_lang_fr.triggered.connect(lambda: self.set_language("fr"))
        self.action_lang_en = QAction("English", self, checkable=True)
        self.action_lang_en.triggered.connect(lambda: self.set_language("en"))
        for act in (self.action_lang_fr, self.action_lang_en):
            self.lang_group.addAction(act)
            self.menu_lang.addAction(act)
        self.menu_help = menubar.addMenu("")
        self.menu_help.addAction(self.action_manual)
        self.menu_help.addSeparator()
        self.menu_help.addAction(self.action_about)

        def toolbar(name, actions):
            bar = QToolBar(self)
            bar.setObjectName(name)
            bar.setIconSize(TOOLBAR_SIZE)
            for act in actions:
                bar.addSeparator() if act is None else bar.addAction(act)
            self.addToolBar(bar)
            return bar

        self.tb_folders = toolbar("tbFile", [self.act_source, self.act_dest, None, self.action_exit])
        self.tb_conversion = toolbar("tbConversion", [self.act_tb_convert, self.act_tb_convert_all,
                                                      self.act_bulk_background, self.act_stop,
                                                      None, self.act_missing])
        self.tb_tools = toolbar("tbHelp", [self.action_preferences, self.action_manual, self.action_about])

        # ------------------------------------------------------------------ Central widget & splitter
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        main_layout.addWidget(splitter, stretch=1)

        # Left panel: Pattern search and alphabetical file list
        list_panel = QWidget()
        list_layout = QVBoxLayout(list_panel)
        list_layout.setContentsMargins(0, 0, 0, 0)

        self.edit_search = QLineEdit()
        self.edit_search.setClearButtonEnabled(True)
        self.edit_search.textChanged.connect(self._on_search_changed)
        self.edit_search.returnPressed.connect(self._on_search_changed)
        list_layout.addWidget(self.edit_search)

        self.lbl_matches = QLabel()
        self.lbl_matches.setWordWrap(True)
        self.lbl_matches.setStyleSheet("color: #555;")
        list_layout.addWidget(self.lbl_matches)

        self.list_images = QListWidget()
        self.list_images.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_images.currentRowChanged.connect(self._on_list_current_changed)
        self.list_images.itemSelectionChanged.connect(self._update_selection_state)
        list_layout.addWidget(self.list_images, stretch=1)

        # Right panel: Preview, info panel, and navigation
        view_panel = QWidget()
        view_layout = QVBoxLayout(view_panel)
        view_layout.setContentsMargins(0, 0, 0, 0)

        # Preview area
        # Preview with zoom (wheel, Ctrl+1 = 100 %, Ctrl+0 = fit, drag to move)
        self.view = ZoomView()
        self.view.zoomChanged.connect(self._on_zoom_changed)

        # Information panel
        self.info_box = QGroupBox()
        self.info_box.setFixedWidth(240)
        info_form = QFormLayout(self.info_box)
        info_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        info_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.info_titles = {}
        self.info_values = {}
        for key in ("size", "format", "width", "height", "dpi"):
            title, value = QLabel(), QLabel("-")
            title.setStyleSheet("color: #555;")
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value_font = value.font()
            value_font.setBold(True)
            value.setFont(value_font)
            info_form.addRow(title, value)
            self.info_titles[key], self.info_values[key] = title, value

        # Force resolution input (DPI override for mm estimation)
        self.lbl_force_dpi = QLabel()
        self.lbl_force_dpi.setStyleSheet("color: #555;")
        self.combo_force_dpi = QComboBox()
        self.combo_force_dpi.setEditable(True)
        self.combo_force_dpi.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo_force_dpi.lineEdit().setValidator(QIntValidator(10, 10000, self))
        self.combo_force_dpi.addItem("", "auto")
        for dpi_val in ("150", "300", "600", "1200", "2400"):
            self.combo_force_dpi.addItem(f"{dpi_val} dpi", dpi_val)

        saved_dpi = self.config.get("General", "forced_dpi", fallback="auto")
        if saved_dpi == "auto":
            self.combo_force_dpi.setCurrentIndex(0)
        else:
            idx = self.combo_force_dpi.findData(saved_dpi)
            if idx >= 0:
                self.combo_force_dpi.setCurrentIndex(idx)
            else:
                self.combo_force_dpi.setEditText(saved_dpi)

        self.combo_force_dpi.currentIndexChanged.connect(self._on_forced_dpi_changed)
        self.combo_force_dpi.lineEdit().editingFinished.connect(self._on_forced_dpi_changed)
        info_form.addRow(self.lbl_force_dpi, self.combo_force_dpi)

        # Estimated physical size (mm)
        title_mm, value_mm = QLabel(), QLabel("-")
        title_mm.setStyleSheet("color: #555;")
        value_mm.setWordWrap(True)
        value_mm.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v_font = value_mm.font()
        v_font.setBold(True)
        value_mm.setFont(v_font)
        info_form.addRow(title_mm, value_mm)
        self.info_titles["mm"], self.info_values["mm"] = title_mm, value_mm

        self.lbl_mm_note = QLabel()
        self.lbl_mm_note.setWordWrap(True)
        self.lbl_mm_note.setStyleSheet("color: #8a5a00;")
        info_form.addRow(self.lbl_mm_note)

        self._build_retouch_box()

        # Right column (information + retouching), with a scroll bar on small screens
        side_widget = QWidget()
        side_inner = QVBoxLayout(side_widget)
        side_inner.setContentsMargins(0, 0, 0, 0)
        side_inner.addWidget(self.info_box)
        side_inner.addWidget(self.retouch_box)
        side_inner.addStretch(1)
        self.side_scroll = QScrollArea()
        self.side_scroll.setWidget(side_widget)
        self.side_scroll.setWidgetResizable(True)
        self.side_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side_scroll.setFixedWidth(262)
        side = QVBoxLayout()
        side.addWidget(self.side_scroll)

        preview_col = QVBoxLayout()
        preview_col.addWidget(self.view, stretch=1)
        zoom_row = QHBoxLayout()
        zoom_row.addStretch(1)
        self.btn_zoom_out = QToolButton(); self.btn_zoom_out.setText("\u2212")
        self.btn_zoom_out.clicked.connect(self.view.zoom_out)
        self.btn_zoom_in = QToolButton(); self.btn_zoom_in.setText("+")
        self.btn_zoom_in.clicked.connect(self.view.zoom_in)
        self.btn_zoom_100 = QToolButton(); self.btn_zoom_100.setText("100 %")
        self.btn_zoom_100.clicked.connect(self.view.actual_size)
        self.btn_zoom_fit = QToolButton()
        self.btn_zoom_fit.clicked.connect(self.view.fit)
        self.lbl_zoom = QLabel()
        self.lbl_zoom.setMinimumWidth(60)
        for wdg in (self.btn_zoom_out, self.lbl_zoom, self.btn_zoom_in, self.btn_zoom_100, self.btn_zoom_fit):
            zoom_row.addWidget(wdg)
        preview_col.addLayout(zoom_row)

        picture_row = QHBoxLayout()
        picture_row.addLayout(preview_col, stretch=1)
        picture_row.addLayout(side)
        view_layout.addLayout(picture_row, stretch=1)

        # Name of current picture
        self.lbl_name = QLabel()
        self.lbl_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        name_font = self.lbl_name.font()
        name_font.setBold(True)
        name_font.setPointSize(name_font.pointSize() + 1)
        self.lbl_name.setFont(name_font)
        view_layout.addWidget(self.lbl_name)

        splitter.addWidget(list_panel)
        splitter.addWidget(view_panel)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([240, 760])

        # Previous and next navigation buttons
        nav_layout = QHBoxLayout()
        self.btn_prev = QPushButton()
        self.btn_prev.setFixedHeight(36)
        self.btn_prev.clicked.connect(self._prev_image)
        nav_layout.addWidget(self.btn_prev)

        self.lbl_counter = QLabel("- / -")
        self.lbl_counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nav_layout.addWidget(self.lbl_counter)

        self.btn_next = QPushButton()
        self.btn_next.setFixedHeight(36)
        self.btn_next.clicked.connect(self._next_image)
        nav_layout.addWidget(self.btn_next)
        view_layout.addLayout(nav_layout)

        # ------------------------------------------------------------------ Conversion options bar
        conv_layout = QHBoxLayout()
        self.lbl_res = QLabel()
        conv_layout.addWidget(self.lbl_res)

        # Editable target conversion resolution combo
        self.combo_res = QComboBox()
        self.combo_res.setEditable(True)
        self.combo_res.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo_res.lineEdit().setValidator(QIntValidator(50, 10000, self))
        for key in ("low", "med", "high", "all"):
            self.combo_res.addItem("", key)
        conv_layout.addWidget(self.combo_res)

        self.btn_convert = QPushButton()
        self.btn_convert.setIcon(suite_icon("convert_one", IMAGES_DIR))
        self.btn_convert.clicked.connect(self._convert_current)
        conv_layout.addWidget(self.btn_convert)

        self.btn_convert_all = QPushButton()
        self.btn_convert_all.setIcon(suite_icon("convert_all", IMAGES_DIR))
        self.btn_convert_all.clicked.connect(self._convert_all)
        conv_layout.addWidget(self.btn_convert_all)

        self.btn_convert_sel = QPushButton()
        self.btn_convert_sel.setIcon(suite_icon("convert_all", IMAGES_DIR))
        self.btn_convert_sel.clicked.connect(self._convert_selection)
        self.btn_convert_sel.setEnabled(False)
        conv_layout.addWidget(self.btn_convert_sel)
        main_layout.addLayout(conv_layout)

        # Progress bar and stop button
        progress_layout = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        progress_layout.addWidget(self.progress_bar, stretch=1)
        self.btn_stop = QPushButton()
        self.btn_stop.setVisible(False)
        self.btn_stop.clicked.connect(self._request_stop)
        progress_layout.addWidget(self.btn_stop)
        main_layout.addLayout(progress_layout)

        # Status bar
        self.status = QStatusBar()
        self.setStatusBar(self.status)

    def _current_forced_dpi_str(self) -> str:
        """Raw string value or key of the forced DPI selector."""
        text = self.combo_force_dpi.currentText().strip()
        data = self.combo_force_dpi.currentData()
        if data == "auto" or text == self._("Auto (from file)"):
            return "auto"
        num = re.sub(r"[^\d]", "", text)
        return num if num else "auto"

    def _get_forced_dpi(self) -> Optional[float]:
        """Return forced DPI as float, or None if in Auto mode."""
        val = self._current_forced_dpi_str()
        if val == "auto":
            return None
        try:
            dpi = float(val)
            return dpi if dpi > 0 else None
        except ValueError:
            return None

    def _on_forced_dpi_changed(self):
        """Triggered when the user changes or enters a forced DPI."""
        self._save_config()
        self._show_picture_info(self._picture_info)

    # ------------------------------------------------------------------ retouching panel
    def _build_retouch_box(self):
        """Retouching: rotation and manual angle are kept per picture; the other
        options apply to every picture (saved in StampPhoto.cfg)."""
        cfg = lambda key, default: self.config.get("Retouch", key, fallback=default)
        yes = lambda key: cfg(key, "no").lower() in ("yes", "1", "true", "on")

        self.retouch_box = QGroupBox()
        self.retouch_box.setFixedWidth(240)
        grid = QGridLayout(self.retouch_box)
        grid.setColumnStretch(1, 1)
        row = 0

        # Quarter turns (this picture)
        self.lbl_rotate = QLabel()
        self.btn_rot_left = QToolButton(); self.btn_rot_left.setText("\u21ba")
        self.btn_rot_right = QToolButton(); self.btn_rot_right.setText("\u21bb")
        self.btn_rot_left.clicked.connect(lambda: self._turn(-1))
        self.btn_rot_right.clicked.connect(lambda: self._turn(1))
        rot = QHBoxLayout()
        rot.addWidget(self.btn_rot_left); rot.addWidget(self.btn_rot_right); rot.addStretch(1)
        grid.addWidget(self.lbl_rotate, row, 0); grid.addLayout(rot, row, 1); row += 1

        self.chk_straighten = QCheckBox()
        self.chk_straighten.setChecked(yes("straighten"))
        grid.addWidget(self.chk_straighten, row, 0, 1, 2); row += 1

        # Manual correction of the angle (this picture), added to the automatic one
        self.lbl_angle = QLabel()
        self.spin_angle = QDoubleSpinBox()
        self.spin_angle.setRange(-45.0, 45.0)
        self.spin_angle.setSingleStep(0.1)
        self.spin_angle.setDecimals(1)
        self.spin_angle.setSuffix(" \u00b0")
        grid.addWidget(self.lbl_angle, row, 0); grid.addWidget(self.spin_angle, row, 1); row += 1

        self.chk_crop = QCheckBox()
        self.chk_crop.setChecked(yes("crop"))
        grid.addWidget(self.chk_crop, row, 0, 1, 2); row += 1
        self.lbl_margin = QLabel()
        self.spin_margin = QSpinBox()
        self.spin_margin.setRange(0, 500)
        self.spin_margin.setSuffix(" px")
        self.spin_margin.setValue(int(cfg("margin", "10") or 10))
        grid.addWidget(self.lbl_margin, row, 0); grid.addWidget(self.spin_margin, row, 1); row += 1

        self.chk_background = QCheckBox()
        self.chk_background.setChecked(yes("change_background"))
        self.background_colour = QColor(cfg("background", "#ffffff"))
        if not self.background_colour.isValid():
            self.background_colour = QColor("#ffffff")
        self.btn_colour = QToolButton()
        self.btn_colour.setFixedWidth(46)
        self.btn_colour.clicked.connect(self._choose_background)
        bg = QHBoxLayout()
        bg.addWidget(self.chk_background, 1); bg.addWidget(self.btn_colour)
        grid.addLayout(bg, row, 0, 1, 2); row += 1

        # Distance to the support colour above which a pixel belongs to the stamp (0 = automatic)
        self.lbl_tolerance = QLabel()
        self.spin_tolerance = QSpinBox()
        self.spin_tolerance.setRange(0, 254)
        self.spin_tolerance.setValue(int(cfg("tolerance", "0") or 0))
        grid.addWidget(self.lbl_tolerance, row, 0); grid.addWidget(self.spin_tolerance, row, 1); row += 1

        self.chk_preview = QCheckBox()
        self.chk_preview.setChecked(yes("preview") if self.config.has_option("Retouch", "preview") else True)
        grid.addWidget(self.chk_preview, row, 0, 1, 2); row += 1

        self.lbl_retouch_info = QLabel()
        self.lbl_retouch_info.setWordWrap(True)
        self.lbl_retouch_info.setStyleSheet("color: #2b6cb0;")
        grid.addWidget(self.lbl_retouch_info, row, 0, 1, 2); row += 1

        self.btn_reset_picture = QPushButton()
        self.btn_reset_picture.clicked.connect(self._reset_picture_edits)
        grid.addWidget(self.btn_reset_picture, row, 0, 1, 2)

        self._update_colour_button()
        for chk in (self.chk_straighten, self.chk_crop, self.chk_background, self.chk_preview):
            chk.toggled.connect(self._on_retouch_option_changed)
        for spin in (self.spin_margin, self.spin_tolerance):
            spin.valueChanged.connect(self._on_retouch_option_changed)
        self.spin_angle.valueChanged.connect(self._on_angle_changed)

    def _update_colour_button(self):
        self.btn_colour.setStyleSheet(f"background-color: {self.background_colour.name()}; "
                                      "border: 1px solid #888; border-radius: 3px;")

    def _choose_background(self):
        colour = QColorDialog.getColor(self.background_colour, self, self._("Colour of the support"))
        if colour.isValid():
            self.background_colour = colour
            self._update_colour_button()
            if not self.chk_background.isChecked():
                self.chk_background.setChecked(True)     # also refreshes the preview
            else:
                self._on_retouch_option_changed()

    def _on_retouch_option_changed(self, *args):
        self._save_config()
        self._preview_timer.start()

    def _current_path(self):
        if self.images and 0 <= self.current_index < len(self.images):
            return self.images[self.current_index]
        return None

    def _edit_of(self, path):
        return self.edits.get(path, [0, 0.0])

    def _turn(self, direction: int):
        path = self._current_path()
        if path is None:
            return
        turns, angle = self._edit_of(path)
        self.edits[path] = [(turns + direction) % 4, angle]
        self._update_image_display()

    def _on_angle_changed(self, value):
        path = self._current_path()
        if path is None or getattr(self, "_loading_edit", False):
            return
        turns, _angle = self._edit_of(path)
        self.edits[path] = [turns, round(value, 1)]
        self._preview_timer.start()

    def _reset_picture_edits(self):
        path = self._current_path()
        if path is not None and path in self.edits:
            del self.edits[path]
            self._update_image_display()

    def retouch_settings(self, path, scale: float = 1.0) -> RetouchSettings:
        """Retouching of a picture. scale < 1 for a reduced copy (preview): the margin,
        given in pixels of the full picture, is reduced alike."""
        turns, angle = self._edit_of(path)
        c = self.background_colour
        return RetouchSettings(
            quarter_turns=turns, straighten=self.chk_straighten.isChecked(), angle_offset=angle,
            crop=self.chk_crop.isChecked(), margin=int(round(self.spin_margin.value() * scale)),
            change_background=self.chk_background.isChecked(), background=(c.red(), c.green(), c.blue()),
            tolerance=self.spin_tolerance.value())

    def _retouched_preview(self, path):
        """(QPixmap, pixel scale, analysis) of the retouched picture, on a reduced copy."""
        if self._preview_base[0] != path:
            with Image.open(path) as im:
                rgb = to_rgb8(im)
            scale = min(1.0, PREVIEW_SIZE / max(rgb.size))
            if scale < 1.0:
                rgb = rgb.resize((max(1, round(rgb.width * scale)), max(1, round(rgb.height * scale))),
                                 Image.Resampling.LANCZOS)
            self._preview_base = (path, rgb, scale)
        _path, base, scale = self._preview_base
        settings = self.retouch_settings(path, scale)
        key = (path, repr(settings))
        if self._preview_cache[0] != key:
            picture, analysis = retouch(base, settings)
            self._preview_cache = (key, pil_to_qpixmap(picture), analysis)
        return self._preview_cache[1], 1.0 / scale, self._preview_cache[2]

    def _show_retouch_info(self, path, analysis):
        turns, angle = self._edit_of(path)
        parts = []
        if turns:
            parts.append(self._("Turned by {deg} degrees").format(deg=turns * 90))
        settings = self.retouch_settings(path)
        if settings.needs_analysis() and analysis is not None:
            if not analysis.found:
                if analysis.message == "no dark support":
                    parts.append(self._("No dark support around the stamp (photo already cropped?): "
                                        "the picture is left as it is."))
                elif analysis.message == "several objects":
                    parts.append(self._("Several stamps or a booklet pane, not one stamp on a support: "
                                        "the picture is left as it is."))
                else:
                    parts.append(self._("Stamp not found on its support: straightening, crop and colour "
                                        "of the support are not applied. Try another tolerance."))
            elif settings.straighten:
                parts.append(self._("Angle found: {angle} degrees").format(angle=self._number(analysis.angle, 1)))
        self.lbl_retouch_info.setText("\n".join(parts))
        self.lbl_retouch_info.setVisible(bool(parts))

    def _on_zoom_changed(self, zoom):
        self.lbl_zoom.setText(f"{zoom * 100:.0f} %")

    def retranslate_ui(self):
        """Update all interface labels immediately when language changes."""
        self.setWindowTitle(self._("StampPhoto - stampOffice Suite"))

        # Menus, actions and toolbars
        self.menu_file.setTitle(self._("&File"))
        self.menu_conversion.setTitle(self._("C&onversion"))
        self.menu_config.setTitle(self._("&Configuration"))
        self.menu_lang.setTitle(self._("Language"))
        self.menu_help.setTitle(self._("&Help"))
        self._update_language_checks()
        for act, text in ((self.act_source, "Source Folder..."), (self.act_dest, "Destination Folder..."),
                          (self.action_exit, "&Quit"),
                          (self.act_tb_convert, "Convert the Picture (or the Selection)"),
                          (self.act_tb_convert_all, "Convert All"), (self.act_stop, "Stop"),
                          (self.act_bulk_background, "Colour of the Support of All the Pictures..."),
                          (self.action_preferences, "Settings..."), (self.action_manual, "User Manual"),
                          (self.action_about, "About StampPhoto")):
            act.setText(self._(text))
            act.setToolTip(self._(text).replace("&", ""))
        self.tb_folders.setWindowTitle(self._("File"))
        self.tb_conversion.setWindowTitle(self._("Conversion"))
        self.tb_tools.setWindowTitle(self._("Help"))

        self.btn_prev.setText(self._("◀ Previous"))
        self.btn_next.setText(self._("Next ▶"))
        self.lbl_res.setText(self._("Resolution:"))
        self.btn_convert.setText(self._("Convert Current"))
        self.btn_convert_all.setText(self._("Convert All"))
        self.btn_stop.setText(self._("Stop"))
        self.edit_search.setPlaceholderText(self._("Search: beginning of the name..."))
        self.edit_search.setToolTip(self._("Selects every picture whose name starts with this text "
                                           "(* and ? wildcards allowed)"))
        self.list_images.setToolTip(self._("Ctrl+click or Shift+click to select several pictures"))


        self.info_box.setTitle(self._("Picture information"))
        for key, text in (("size", self._("File size:")), ("format", self._("Format:")),
                          ("width", self._("Width:")), ("height", self._("Height:")),
                          ("dpi", self._("Resolution:")), ("mm", self._("Estimated size:"))):
            self.info_titles[key].setText(text)
        self.lbl_force_dpi.setText(self._("Force resolution:"))

        # View, tools, retouching
        self.menu_view.setTitle(self._("&View"))
        self.menu_tools.setTitle(self._("&Tools"))
        for act, text in ((self.act_zoom_in, "Zoom In"), (self.act_zoom_out, "Zoom Out"),
                          (self.act_zoom_100, "Actual Size (100 %)"), (self.act_zoom_fit, "Fit to Window"),
                          (self.act_prev, "Previous Picture"), (self.act_next, "Next Picture"),
                          (self.act_first, "First Picture"), (self.act_last, "Last Picture"),
                          (self.act_refresh, "Read the Folder Again"),
                          (self.act_missing, "Stamps Without Photo...")):
            act.setText(self._(text))
            act.setToolTip(self._(text))
        self.btn_zoom_fit.setText(self._("Fit"))
        self.btn_zoom_in.setToolTip(self._("Zoom In") + " (Ctrl++)")
        self.btn_zoom_out.setToolTip(self._("Zoom Out") + " (Ctrl+-)")
        self.btn_zoom_100.setToolTip(self._("Actual Size (100 %)") + " (Ctrl+1)")
        self.btn_zoom_fit.setToolTip(self._("Fit to Window") + " (Ctrl+0)")
        self.view.setToolTip(self._("Wheel: zoom. Drag: move. Double click: 100 % / fit."))
        self.retouch_box.setTitle(self._("Retouching"))
        self.lbl_rotate.setText(self._("Rotate:"))
        self.btn_rot_left.setToolTip(self._("Turn this picture to the left"))
        self.btn_rot_right.setToolTip(self._("Turn this picture to the right"))
        self.chk_straighten.setText(self._("Straighten automatically"))
        self.lbl_angle.setText(self._("Correction:"))
        self.spin_angle.setToolTip(self._("Angle added to the automatic straightening, for this picture"))
        self.chk_crop.setText(self._("Crop at the edge of the teeth"))
        self.lbl_margin.setText(self._("Margin:"))
        self.spin_margin.setToolTip(self._("Pixels of the original picture kept around the teeth"))
        self.chk_background.setText(self._("Colour of the support:"))
        self.btn_colour.setToolTip(self._("Choose the new colour of the support"))
        self.lbl_tolerance.setText(self._("Tolerance:"))
        self.spin_tolerance.setSpecialValueText(self._("Auto"))
        self.spin_tolerance.setToolTip(self._("Difference with the colour of the support above which a pixel "
                                              "belongs to the stamp (Auto: computed for each picture)"))
        self.chk_preview.setText(self._("Show the retouching in the preview"))
        self.btn_reset_picture.setText(self._("Reset this picture"))
        self.btn_reset_picture.setToolTip(self._("Cancel the rotation and the angle correction of this picture"))
        self.combo_force_dpi.setItemText(0, self._("Auto (from file)"))

        self._update_selection_state()
        self._update_match_label()

        current_idx = self.combo_res.currentIndex()
        for i, text in enumerate((self._("Low Resolution"), self._("Medium Resolution"),
                                  self._("High Resolution"), self._("All Resolutions"))):
            self.combo_res.setItemText(i, text)
        if current_idx >= 0:
            self.combo_res.setCurrentIndex(current_idx)

        self._update_image_display()

    def closeEvent(self, event: QCloseEvent):
        """Prompt confirmation dialog before closing the application."""
        if self._busy:
            reply = QMessageBox.question(
                self,
                self._("Confirm Exit"),
                self._("A conversion is in progress. Stop it and exit StampPhoto?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._close_after_batch = True
                self._stop_requested = True
            event.ignore()
            return
        if self._close_after_batch:
            event.accept()
            return
        reply = QMessageBox.question(
            self,
            self._("Confirm Exit"),
            self._("Are you sure you want to exit StampPhoto?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            event.accept()
        else:
            event.ignore()

    # ------------------------------------------------------------------ folders and preview
    def _choose_source_dir(self):
        """Prompt user for photo directory."""
        directory = QFileDialog.getExistingDirectory(
            self, self._("Select Source Folder"), self.source_dir
        )
        if directory:
            self.source_dir = directory
            self._save_config()
            self._load_images_from_source()

    def _choose_dest_dir(self):
        """Prompt user for target export directory."""
        directory = QFileDialog.getExistingDirectory(
            self, self._("Select Destination Folder"), self.dest_dir
        )
        if directory:
            self.dest_dir = directory
            self._save_config()
            self.status.showMessage(f"{self._('Destination:')} {self.dest_dir}", 4000)

    def _load_images_from_source(self):
        """Scan source directory for valid image files."""
        try:
            names = sorted(os.listdir(self.source_dir), key=str.lower)
        except OSError as e:
            names = []
            self.status.showMessage(f"{self._('The folder cannot be read:')} {e}", 6000)
        names = [f for f in names
                 if f.lower().endswith(VALID_EXTENSIONS) and os.path.isfile(os.path.join(self.source_dir, f))]
        names.sort(key=natural_key)
        self.images = [os.path.join(self.source_dir, f) for f in names]

        self.list_images.blockSignals(True)
        self.list_images.clear()
        for name in names:
            item = QListWidgetItem(name)
            item.setToolTip(name)
            self.list_images.addItem(item)
        self.list_images.blockSignals(False)

        self.current_index = 0 if self.images else -1
        self._pixmap_cache = (None, QPixmap())
        self._preview_base = (None, None, 1.0)
        self._preview_cache = (None, None, None)
        self._update_image_display()
        self._on_search_changed()

    def _current_pixmap(self) -> QPixmap:
        """Picture shown in preview, cached in memory."""
        path = self.images[self.current_index]
        if self._pixmap_cache[0] != path:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            self._pixmap_cache = (path, QPixmap.fromImage(reader.read()))
            try:
                self._picture_info = read_picture_info(path)
            except Exception:
                self._picture_info = None
        return self._pixmap_cache[1]

    def _update_image_display(self, keep_view: bool = False):
        """Render the current image inside the central preview widget
        (retouched when retouching is active and shown in the preview)."""
        if not self.images or self.current_index < 0:
            self.view.show_message(self._("No images found in the selected folder."))
            self.lbl_counter.setText("- / -")
            self.lbl_name.setText("")
            self._show_picture_info(None)
            self.lbl_retouch_info.setVisible(False)
            return

        self.lbl_name.setText(os.path.basename(self.images[self.current_index]))
        if self.list_images.currentRow() != self.current_index:
            self.list_images.blockSignals(True)
            self.list_images.setCurrentRow(self.current_index, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.list_images.blockSignals(False)
        self.list_images.scrollToItem(self.list_images.item(self.current_index))

        path = self.images[self.current_index]
        self._loading_edit = True
        self.spin_angle.setValue(self._edit_of(path)[1])
        self._loading_edit = False

        pixmap = self._current_pixmap()
        settings = self.retouch_settings(path)
        analysis = None
        if pixmap.isNull():
            self.view.show_message(self._("Failed to load image."))
        elif self.chk_preview.isChecked() and not settings.is_identity():
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                preview, pixel_scale, analysis = self._retouched_preview(path)
                self.view.set_pixmap(preview, pixel_scale, keep_view)
            except Exception:   # noqa: BLE001 - unreadable by Pillow: plain preview
                self.view.set_pixmap(pixmap, 1.0, keep_view)
            finally:
                QApplication.restoreOverrideCursor()
        else:
            self.view.set_pixmap(pixmap, 1.0, keep_view)
        self._show_retouch_info(path, analysis)

        self._show_picture_info(self._picture_info)

        counter_pattern = self._("Image {current} / {total}")
        self.lbl_counter.setText(
            counter_pattern.format(current=self.current_index + 1, total=len(self.images))
        )

    def _number(self, value: float, decimals: int = 0) -> str:
        """Localized number display string."""
        return QLocale(self.current_lang).toString(float(value), 'f', decimals)

    def _show_picture_info(self, info):
        """Fill the information panel with recalculation support."""
        values = self.info_values
        if not info:
            for label in values.values():
                label.setText("-")
            self.lbl_mm_note.setText("")
            self.lbl_mm_note.setVisible(False)
            return
        size_kb = info["bytes"] / 1024
        values["size"].setText(self._("{size} KB").format(size=self._number(size_kb, 1)))
        values["format"].setText(info["format"])
        values["width"].setText(self._("{n} pixels").format(n=self._number(info["width"])))
        values["height"].setText(self._("{n} pixels").format(n=self._number(info["height"])))

        dpi = info["dpi"]
        if dpi is None:
            values["dpi"].setText(self._("not recorded in the file"))
        elif abs(dpi[0] - dpi[1]) < 0.5:
            values["dpi"].setText(self._("{dpi} dpi").format(dpi=self._number(dpi[0])))
        else:
            values["dpi"].setText(self._("{x} × {y} dpi").format(x=self._number(dpi[0]), y=self._number(dpi[1])))

        forced_dpi = self._get_forced_dpi()
        width_mm, height_mm, used_dpi, assumed, forced = estimated_size_mm(info, override_dpi=forced_dpi)
        values["mm"].setText(self._("{w} × {h} mm").format(w=self._number(width_mm, 1), h=self._number(height_mm, 1)))

        if forced:
            self.lbl_mm_note.setText(self._("Size recalculated with forced resolution ({dpi} dpi).")
                                     .format(dpi=self._number(forced_dpi)))
            self.lbl_mm_note.setVisible(True)
        elif assumed:
            reason = (self._("The file records no resolution.") if dpi is None else
                      self._("{dpi} dpi is the default value of cameras and screens, not a scan resolution.")
                      .format(dpi=self._number(min(dpi))))
            self.lbl_mm_note.setText(reason + " " + self._("Size estimated for a scan at {dpi} dpi.")
                                     .format(dpi=ASSUMED_SCAN_DPI))
            self.lbl_mm_note.setVisible(True)
        else:
            self.lbl_mm_note.setText("")
            self.lbl_mm_note.setVisible(False)

    def _on_list_current_changed(self, row: int):
        """List selection change handler."""
        if 0 <= row < len(self.images) and row != self.current_index:
            self.current_index = row
            self._update_image_display()

    def _matching_rows(self):
        pattern = self.edit_search.text()
        return [i for i, path in enumerate(self.images) if name_starts_with(os.path.basename(path), pattern)]

    def _on_search_changed(self, *args):
        """Select every picture whose name starts with the pattern."""
        if not self.edit_search.text().strip():
            self._update_match_label()
            return
        rows = self._matching_rows()
        self.list_images.blockSignals(True)
        self.list_images.clearSelection()
        for row in rows:
            self.list_images.item(row).setSelected(True)
        self.list_images.blockSignals(False)
        if rows:
            self.current_index = rows[0]
            self._update_image_display()
        self._update_selection_state()
        self._update_match_label()

    def _update_match_label(self):
        """Update match status or selected items count."""
        pattern = self.edit_search.text().strip()
        if pattern:
            n = len(self._matching_rows())
            if n:
                text = self._("{n} picture(s) starting with \"{pattern}\"").format(n=n, pattern=pattern)
            else:
                text = self._("No picture starts with \"{pattern}\"").format(pattern=pattern)
        else:
            n = len(self.list_images.selectedItems())
            text = self._("{n} picture(s) selected").format(n=n) if n > 1 else ""
        self.lbl_matches.setText(text)
        self.lbl_matches.setVisible(bool(text))

    def _selected_paths(self):
        rows = sorted(self.list_images.row(item) for item in self.list_images.selectedItems())
        return [self.images[r] for r in rows if 0 <= r < len(self.images)]

    def _convert_current_or_selection(self):
        """Menu / toolbar: the selected pictures when several are selected, else the current one."""
        if len(self.list_images.selectedItems()) > 1:
            self._convert_selection()
        else:
            self._convert_current()

    def _update_selection_state(self):
        """Enable or disable 'Convert Selection' based on current selection."""
        n = len(self.list_images.selectedItems())
        self.btn_convert_sel.setText(self._("Convert Selection ({n})").format(n=n) if n
                                     else self._("Convert Selection"))
        self.btn_convert_sel.setEnabled(n > 0 and not self._busy)
        if not self.edit_search.text().strip():
            self._update_match_label()

    def _prev_image(self):
        """Navigate to previous image."""
        if self.images and self.current_index > 0:
            self.current_index -= 1
            self._update_image_display()

    def _next_image(self):
        """Navigate to next image."""
        if self.images and self.current_index < len(self.images) - 1:
            self.current_index += 1
            self._update_image_display()

    def _first_image(self):
        if self.images:
            self.current_index = 0
            self._update_image_display()

    def _last_image(self):
        if self.images:
            self.current_index = len(self.images) - 1
            self._update_image_display()

    def _refresh_folder(self):
        """F5: read the source folder again (new scans), staying on the same picture."""
        if not self.source_dir or self._busy:
            return
        current = self._current_path()
        self._preview_base = (None, None, 1.0)
        self._preview_cache = (None, None, None)
        self._load_images_from_source()
        if current in self.images:
            self.current_index = self.images.index(current)
            self._update_image_display()
        self.status.showMessage(self._("{n} picture(s) in the folder.").format(n=len(self.images)), 4000)

    def _show_missing_photos(self):
        from SPCatalogue import MissingPhotosDialog
        dlg = MissingPhotosDialog(get_app_dir() / "Databases", get_app_dir() / "Photos", self.config, self._, self)
        dlg.exec()
        self._save_config()

    # ------------------------------------------------------------------ conversion
    def _target_sizes(self, target_choice: str):
        """[(longest side in px, file suffix)] for selected preset or typed pixel size."""
        sizes = []
        # Standard presets
        if target_choice in ("low", "med", "high", "all"):
            for key, option, default, suffix in RESOLUTIONS:
                if target_choice in (key, "all"):
                    try:
                        value = int(self.config.get("Resolutions", option, fallback=default))
                    except ValueError:
                        value = int(default)
                    sizes.append((max(1, value), suffix))
            return sizes

        # Custom value entered by user (e.g. '1200' or '1200 px')
        num_match = re.search(r"\d+", str(target_choice))
        if num_match:
            try:
                custom_px = int(num_match.group(0))
                if custom_px > 0:
                    sizes.append((custom_px, f"_{custom_px}px"))
            except ValueError:
                pass

        # Fallback if parsing fails
        if not sizes:
            sizes.append((800, "_low"))
        return sizes

    def _current_resolution_choice(self) -> str:
        """Return preset key if selected, otherwise the custom text input."""
        text = self.combo_res.currentText().strip()
        idx = self.combo_res.findText(text)
        if idx >= 0:
            data = self.combo_res.itemData(idx)
            if data:
                return data
        return text

    def _same_name_counts(self):
        return Counter(os.path.splitext(os.path.basename(p))[0].lower() for p in self.images)

    def _output_base_name(self, img_path: str, same_name=None) -> str:
        stem, ext = os.path.splitext(os.path.basename(img_path))
        if same_name is None:
            same_name = self._same_name_counts()
        if same_name[stem.lower()] > 1:
            return f"{stem}_{ext.lstrip('.').lower()}"
        return stem

    def _plan_conversion(self, img_paths, target_key):
        sizes = self._target_sizes(target_key)
        # Counted once (counting for each picture took minutes for thousands of pictures)
        same_name = self._same_name_counts()
        plan = []
        for img_path in img_paths:
            base = self._output_base_name(img_path, same_name)
            outputs = [(size, os.path.join(self.dest_dir, f"{base}{suffix}.jpg")) for size, suffix in sizes]
            plan.append((img_path, outputs))
        return plan

    def _source_dpi(self, img_path: str):
        """Resolution written in the converted files: the forced resolution, else the one
        of the file when it is a real scan resolution, else None."""
        forced = self._get_forced_dpi()
        if forced:
            return (forced, forced)
        try:
            dpi = read_picture_info(img_path)["dpi"]
        except Exception:   # noqa: BLE001
            return None
        if dpi and min(dpi) >= MIN_REAL_DPI:
            return dpi
        return None

    def _resize_and_save_jpg(self, img_path: str, outputs) -> bool:
        """Convert one picture to every size of outputs. False when retouching was asked
        but the stamp could not be found on its support (picture converted without it)."""
        try:
            quality = int(self.config.get("General", "jpeg_quality", fallback="85"))
        except ValueError:
            quality = 85
        quality = min(95, max(1, quality))

        dpi = self._source_dpi(img_path)
        settings = self.retouch_settings(img_path)
        with Image.open(img_path) as im:
            rgb_im, icc = load_for_output(im)
        found = True
        if not settings.is_identity():
            rgb_im, analysis = retouch(rgb_im, settings)
            if settings.needs_analysis() and analysis is not None and not analysis.found:
                found = False
            if dpi and settings.quarter_turns % 2:
                dpi = (dpi[1], dpi[0])
        for max_side, dest_path in outputs:
            out = resize_longest_side(rgb_im, max_side)
            options = {"quality": quality}
            new_dpi = output_dpi(dpi, max(rgb_im.size), max(out.size))
            if new_dpi:
                options["dpi"] = new_dpi
            if icc:
                options["icc_profile"] = icc
            out.save(dest_path, "JPEG", **options)
        return found

    def _check_paths_configured(self) -> bool:
        if not self.images:
            QMessageBox.warning(self, self._("Warning"), self._("Please select a source folder with images first."))
            return False
        if not self.dest_dir or not os.path.isdir(self.dest_dir):
            QMessageBox.warning(self, self._("Warning"), self._("Please select a destination directory."))
            return False
        return True

    @staticmethod
    def _existing_outputs(plan):
        return [dest for _src, outputs in plan for _size, dest in outputs if os.path.exists(dest)]

    def _confirm_same_folder(self) -> bool:
        """The destination is the source folder: the converted files will appear among
        the pictures, and would be converted again (timbre_low_low.jpg)."""
        same = os.path.normcase(os.path.abspath(self.source_dir)) == os.path.normcase(os.path.abspath(self.dest_dir))
        if not same:
            return True
        reply = QMessageBox.question(
            self, self._("Destination Folder"),
            self._("The destination folder is the source folder.\n\n"
                   "The converted files will be added to your pictures, and a later conversion "
                   "of all the pictures would convert them again (names ending with _low_low...).\n\n"
                   "Convert into the source folder anyway?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        return reply == QMessageBox.StandardButton.Yes

    def _ask_existing(self, plan, existing=None):
        if existing is None:
            existing = self._existing_outputs(plan)
        if not existing:
            return "replace"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self._("Files already exist"))
        box.setText(self._("{n} file(s) already exist in the destination folder.").format(n=len(existing)))
        box.setInformativeText("\n".join(os.path.basename(p) for p in existing[:8])
                               + ("\n…" if len(existing) > 8 else ""))
        btn_replace = box.addButton(self._("Replace"), QMessageBox.ButtonRole.AcceptRole)
        btn_skip = box.addButton(self._("Keep existing files"), QMessageBox.ButtonRole.ActionRole)
        btn_cancel = box.addButton(self._("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_skip)
        box.setEscapeButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_replace:
            return "replace"
        if clicked is btn_skip:
            return "skip"
        return None

    def _set_busy(self, busy: bool, batch: bool):
        """Lock or unlock controls during batch conversion."""
        self._busy = busy
        for act in (self.act_source, self.act_dest, self.act_tb_convert, self.act_tb_convert_all,
                    self.act_bulk_background):
            act.setEnabled(not busy)
        self.act_stop.setEnabled(busy and batch)

        for widget in (self.btn_convert, self.btn_convert_all, self.combo_res,
                       self.action_preferences, self.menu_lang, self.edit_search,
                       self.list_images, self.combo_force_dpi, self.retouch_box, self.act_refresh,
                       self.act_missing, self.act_prev, self.act_next, self.act_first, self.act_last):
            widget.setEnabled(not busy)

        self.btn_convert_sel.setEnabled(not busy and bool(self.list_images.selectedItems()))
        self.progress_bar.setVisible(busy and batch)
        self.btn_stop.setVisible(busy and batch)
        self.btn_stop.setEnabled(True)
        if busy:
            QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
        else:
            QApplication.restoreOverrideCursor()

    def _request_stop(self):
        self._stop_requested = True
        self.btn_stop.setEnabled(False)
        self.status.showMessage(self._("Stopping after the current picture..."))

    def _run_conversion(self, img_paths, batch: bool):
        if self._busy or not self._check_paths_configured():
            return
        if not self._confirm_same_folder():
            return
        # Preparation (names, files already present): can take a moment for thousands of pictures
        self.status.showMessage(self._("Preparing the conversion of {n} picture(s)...").format(n=len(img_paths)))
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat(self._("Preparing the conversion..."))
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setVisible(True)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            plan = self._plan_conversion(img_paths, self._current_resolution_choice())
            existing = self._existing_outputs(plan)
        finally:
            QApplication.restoreOverrideCursor()
            self.progress_bar.setVisible(False)
            self.progress_bar.setFormat("%p %")
            self.status.clearMessage()
        decision = self._ask_existing(plan, existing)
        if decision is None:
            return

        total = len(plan)
        converted, skipped, failures = 0, 0, []
        not_found = []
        already_done = 0
        self._stop_requested = False
        self._set_busy(True, batch)
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(0)
        try:
            for i, (img_path, outputs) in enumerate(plan):
                if self._stop_requested:
                    break
                if decision == "skip":
                    kept = [o for o in outputs if not os.path.exists(o[1])]
                    skipped += len(outputs) - len(kept)
                    if not kept:
                        already_done += 1
                    outputs = kept
                name = os.path.basename(img_path)
                self.status.showMessage(self._("Converting {name}...").format(name=name))
                if outputs:
                    try:
                        if not self._resize_and_save_jpg(img_path, outputs):
                            not_found.append(name)
                        converted += 1
                    except Exception as e:
                        failures.append(f"{name}: {self._failure_reason(e)}")
                self.progress_bar.setValue(i + 1)
                QApplication.processEvents()
        finally:
            stopped = self._stop_requested
            self._set_busy(False, batch)
            self.status.clearMessage()

        if self._close_after_batch:
            self.close()
            return
        self._report(total - already_done, converted, skipped, failures, stopped, batch, not_found)

    def _failure_reason(self, error: Exception) -> str:
        if isinstance(error, UnidentifiedImageError):
            return self._("unreadable or damaged picture")
        if isinstance(error, PermissionError):
            return self._("permission denied in the destination folder")
        if isinstance(error, OSError) and error.strerror:
            return error.strerror
        return str(error) or error.__class__.__name__

    def _report(self, total, converted, skipped, failures, stopped, batch, not_found=()):
        lines = []
        if stopped:
            lines.append(self._("Conversion stopped: {done} of {total} picture(s) converted.")
                         .format(done=converted, total=total))
        elif not failures:
            lines.append(self._("Batch conversion completed successfully!") if batch
                         else self._("Conversion completed successfully!"))
        if skipped:
            lines.append(self._("{n} existing file(s) kept.").format(n=skipped))
        if not_found:
            lines.append("")
            lines.append(self._("Stamp not found on its support in {n} picture(s): converted without "
                                "straightening, crop or new colour of the support:").format(n=len(not_found)))
            lines += ["\u2022 " + n for n in not_found[:10]]
            if len(not_found) > 10:
                lines.append("\u2026")
        if failures:
            if not stopped:
                lines.append(self._("{done} of {total} picture(s) converted.").format(done=converted, total=total))
            lines.append("")
            lines.append(self._("{n} picture(s) could not be converted:").format(n=len(failures)))
            lines += ["• " + f for f in failures[:10]]
            if len(failures) > 10:
                lines.append("…")
            QMessageBox.warning(self, self._("Warning"), "\n".join(lines))
        else:
            QMessageBox.information(self, self._("Success") if not stopped else self._("Stop"),
                                    "\n".join(lines))

    def _convert_current(self):
        if self.images and self.current_index >= 0:
            self._run_conversion([self.images[self.current_index]], batch=False)
        else:
            self._check_paths_configured()

    def _convert_all(self):
        self._run_conversion(list(self.images), batch=True)

    def _convert_selection(self):
        paths = self._selected_paths()
        if paths:
            self._run_conversion(paths, batch=True)

    # ------------------------------------------------------------------ same colour of support for all
    def _bulk_background(self):
        """Conversion > Colour of the Support of All the Pictures: the same colour of
        support in every picture (or the selection), at full size (see SPBulkBackground)."""
        from SPBulkBackground import BulkBackgroundDialog, output_path, save_picture
        if self._busy or not self._check_paths_configured():
            return
        if os.path.normcase(os.path.abspath(self.source_dir)) == os.path.normcase(os.path.abspath(self.dest_dir)):
            QMessageBox.warning(self, self._("Colour of the Support of All the Pictures"),
                                self._("Choose a destination folder other than the source folder: "
                                       "the original pictures must not be replaced."))
            return
        dlg = BulkBackgroundDialog(self._, self.background_colour, self.chk_straighten.isChecked(),
                                   self.chk_crop.isChecked(), self.spin_margin.value(), len(self.images),
                                   len(self._selected_paths()), self.dest_dir, self)
        if not dlg.exec():
            return
        v = dlg.values()
        # The colour and the options chosen become those of the Retouching panel
        self.background_colour = v["colour"]
        self._update_colour_button()
        for widget, value in ((self.chk_background, True), (self.chk_straighten, v["straighten"]),
                              (self.chk_crop, v["crop"])):
            widget.blockSignals(True); widget.setChecked(value); widget.blockSignals(False)
        self.spin_margin.blockSignals(True); self.spin_margin.setValue(v["margin"]); self.spin_margin.blockSignals(False)
        self._save_config()
        self._preview_cache = (None, None, None)
        self._update_image_display(keep_view=True)

        paths = self._selected_paths() if v["selection"] else list(self.images)
        plan = [(p, [(0, output_path(self.dest_dir, p, v["keep_format"]))]) for p in paths]
        decision = self._ask_existing(plan)
        if decision is None:
            return
        try:
            quality = min(95, max(1, int(self.config.get("General", "jpeg_quality", fallback="85"))))
        except ValueError:
            quality = 85

        total = len(plan)
        done, skipped, failures, not_found = 0, 0, [], []
        self._stop_requested = False
        self._set_busy(True, True)
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(0)
        try:
            for i, (src, outputs) in enumerate(plan):
                if self._stop_requested:
                    break
                dest = outputs[0][1]
                name = os.path.basename(src)
                if decision == "skip" and os.path.exists(dest):
                    skipped += 1
                else:
                    self.status.showMessage(self._("Converting {name}...").format(name=name))
                    try:
                        settings = self.retouch_settings(src)
                        settings.change_background = True
                        dpi = self._source_dpi(src)
                        with Image.open(src) as im:
                            rgb, icc = load_for_output(im)
                        picture, analysis = retouch(rgb, settings)
                        if analysis is not None and not analysis.found:
                            not_found.append(name)
                        if dpi and settings.quarter_turns % 2:
                            dpi = (dpi[1], dpi[0])
                        save_picture(picture, dest, dpi, icc, quality)
                        done += 1
                    except Exception as e:   # noqa: BLE001 - one bad picture does not stop the others
                        failures.append(f"{name}: {self._failure_reason(e)}")
                self.progress_bar.setValue(i + 1)
                QApplication.processEvents()
        finally:
            stopped = self._stop_requested
            self._set_busy(False, True)
            self.status.clearMessage()
        if self._close_after_batch:
            self.close()
            return
        self._report(total, done, skipped, failures, stopped, True, not_found)

    # ------------------------------------------------------------------ dialogs
    def _open_config_dialog(self):
        dlg = SPConfigDialog(self.config, parent=self, tr_func=self._)
        if dlg.exec():
            new_lang = self.config.get("General", "language", fallback="fr")
            self._save_config()
            if new_lang != self.current_lang:
                self.set_language(new_lang)

    def _show_about(self):
        dlg = SPAboutDlg(parent=self, lang=self.current_lang, tr_func=self._)
        dlg.exec()

    def _manual_path(self):
        names = [MANUALS.get(self.current_lang)] + [n for lang, n in MANUALS.items() if lang != self.current_lang]
        for name in names:
            path = find_resource("Help", name) if name else None
            if path is not None:
                return path
        return None

    def _show_manual(self):
        path = self._manual_path()
        if path is not None and QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            return
        manual_text = self._(
            "1. Click 'Select Source Folder' to browse your photo directory.\n"
            "2. Navigate between stamps using Previous and Next buttons.\n"
            "3. Choose a destination folder.\n"
            "4. Choose resolution (Low, Medium, High, or All) and click Convert.\n"
            "All converted files are exported in JPG format with resolution suffixes."
        )
        QMessageBox.information(self, self._("StampPhoto Manual"), manual_text)


def show_diagnostic(app):
    config = configparser.RawConfigParser()
    try:
        config.read(get_config_path(), encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError):
        pass
    lang = config.get("General", "language", fallback="fr")
    report = diagnostic_report(GETTEXT_DOMAIN, lang,
                               [("Images", f) for f in ICON_FILES] + [("", APP_ICON_ICO)]
                               + [("Help", f) for f in MANUALS.values()])
    report += f"\nConfiguration file: {get_config_path()}"
    report += f"\nWindow icon: {app_icon_source()}"
    print(report, flush=True)
    box = QMessageBox(QMessageBox.Icon.Information, "StampPhoto --diag", "StampPhoto resources")
    box.setDetailedText(report)
    box.setInformativeText(report.split("\n\n")[0])
    box.exec()


if __name__ == "__main__":
    set_windows_app_id()
    app = QApplication(sys.argv)
    app.setWindowIcon(get_app_icon())
    if "--diag" in sys.argv:
        show_diagnostic(app)
        sys.exit(0)
    # Unexpected errors: message + log (…/StampPhoto/error.log) instead of closing
    from StampOfficeCommon import ErrorHandler
    ErrorHandler.install("StampPhoto", get_locale_dir("ErrorHandler", "fr"))
    window = StampPhotoApp()
    ErrorHandler.install("StampPhoto", get_locale_dir("ErrorHandler", window.current_lang),
                         lambda: window.current_lang, window=window)
    window.show()
    sys.exit(app.exec())