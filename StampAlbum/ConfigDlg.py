from PageBorder import PageBorder
from PyQt6 import QtGui
from pathlib import Path
from PyQt6.QtWidgets import (
    QComboBox, QDialog,
    QLineEdit, QFormLayout, QDialogButtonBox, QFontComboBox, QSpinBox
)
from PyQt6.QtGui import QFont
import configparser
import sys
from AppLanguage import translator
from SAAppPaths import get_app_dir, get_config_path, list_countries, read_config_into, write_config
from StampOfficeCommon import ConfigFile

_ = translator('ConfigDlg')   # follows live language changes


class ConfigDlg(QDialog):
    PAPER_A4 = "A4"
    PAPER_LETTER = "Letter"

    def __init__(self, parent=None):
        super(ConfigDlg, self).__init__(parent)
        self.setWindowTitle(_("Application configuration"))
        self.configParser = configparser.RawConfigParser()

        self.base_dir = get_app_dir()
        self.images_dir = self._get_resource_dir("Images")

        icon_path = self.images_dir / "stamp_book.png"
        if icon_path.exists():
            self.setWindowIcon(QtGui.QIcon(str(icon_path)))
        else:
            self.setWindowIcon(QtGui.QIcon('stamp_book.png'))

        self.configFilePath = get_config_path()

        read_config_into(self.configParser, self.configFilePath)
        self.createDlg()

    def get_app_dir(self) -> Path:
        """Return the base directory path, compatible with PyInstaller frozen executables."""
        return get_app_dir()

    def _get_app_dir(self) -> Path:
        """
        Détermine le répertoire racine de l'application.

        - Si exécuté en EXE : renvoie le répertoire contenant l'exécutable.
        - Si exécuté depuis Python (.py dans un sous-dossier) : remonte au dossier parent
          si 'Databases', 'Images', 'Photos' ou 'docs' s'y trouve, sinon renvoie le dossier du script.
        """
        if getattr(sys, 'frozen', False):
            return Path(sys.executable).resolve().parent
        else:
            script_dir = Path(__file__).resolve().parent
            parent_dir = script_dir.parent

            if any((parent_dir / folder).exists() for folder in ["Databases", "Images", "Photos", "docs", "Help", "locale"]):
                return parent_dir

            return script_dir

    def _get_resource_dir(self, folder_name: str) -> Path:
        """Résout un dossier de ressources (Images, docs, etc.) depuis le dossier applicatif ou relatif."""
        res_dir = self.base_dir / folder_name
        if res_dir.exists():
            return res_dir
        return Path(__file__).resolve().parent / folder_name

    def createDlg(self):
        # Default Copyright
        self.eCopyRight = QLineEdit()
        self.eCopyRight.setFixedWidth(400)

        # Language Selection
        self.selectedLanguageCombo = QComboBox()
        self.selectedLanguageCombo.setMaximumWidth(200)
        self.selectedLanguageCombo.addItem("Français", "fr")
        self.selectedLanguageCombo.addItem("English", "en")

        # Default Paper Size
        self.selectedPaperCombo = QComboBox()
        self.selectedPaperCombo.setMaximumWidth(200)
        self.selectedPaperCombo.addItem("A4 (210 x 297 mm)", self.PAPER_A4)
        self.selectedPaperCombo.addItem(_("US Letter (215.9 x 279.4 mm)"), self.PAPER_LETTER)

        # Default Border Type
        self.selectedBorderCombo = QComboBox()
        self.selectedBorderCombo.setMaximumWidth(200)
        self.selectedBorderCombo.addItem(_("Triple (Classic)"), PageBorder.STYLE_TRIPLE)
        self.selectedBorderCombo.addItem(_("Simple (Frame)"), PageBorder.STYLE_SIMPLE)
        self.selectedBorderCombo.addItem(_("Greek (Notched)"), PageBorder.STYLE_GREEK)
        self.selectedBorderCombo.addItem(_("Dentelle (Philately)"), PageBorder.STYLE_DENTELLE)

        # Binding Margin Size in mm
        self.marginSizeSpin = QSpinBox()
        self.marginSizeSpin.setRange(0, 100)
        self.marginSizeSpin.setValue(19)
        self.marginSizeSpin.setSuffix(" mm")
        self.marginSizeSpin.setMaximumWidth(100)

        # Automatic recovery copy interval (0 = disabled)
        self.autosaveSpin = QSpinBox()
        self.autosaveSpin.setRange(0, 120)
        self.autosaveSpin.setValue(5)
        self.autosaveSpin.setSuffix(" min")
        self.autosaveSpin.setSpecialValueText(_("Disabled"))
        self.autosaveSpin.setMaximumWidth(100)

        # Binding Margin Position
        self.marginPositionCombo = QComboBox()
        self.marginPositionCombo.setMaximumWidth(200)
        self.marginPositionCombo.addItem(_("Left"), "left")
        self.marginPositionCombo.addItem(_("Right"), "right")

        # Default Font Selection
        self.selectedFontCombo = QFontComboBox()
        self.selectedFontCombo.setMaximumWidth(250)

        # Default Country
        self.selectedCountryCombo = QComboBox()
        self.selectedCountryCombo.setMaximumWidth(200)

        # Default Database
        self.selectedDatabaseCombo = QComboBox()
        self.selectedDatabaseCombo.setMaximumWidth(100)

        # OK / Cancel Buttons
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)

        ok_button = bb.button(QDialogButtonBox.StandardButton.Ok)
        if ok_button:
            ok_button.setText(_("OK"))

        cancel_button = bb.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_button:
            cancel_button.setText(_("Cancel"))

        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)

        flo = QFormLayout()
        flo.addRow(_("Default Copyright:"), self.eCopyRight)
        flo.addRow(_("Language:"), self.selectedLanguageCombo)
        flo.addRow(_("Paper format:"), self.selectedPaperCombo)
        flo.addRow(_("Border type:"), self.selectedBorderCombo)
        flo.addRow(_("Margin size:"), self.marginSizeSpin)
        flo.addRow(_("Margin position:"), self.marginPositionCombo)
        flo.addRow(_("Default Font:"), self.selectedFontCombo)
        flo.addRow(_("Default Country:"), self.selectedCountryCombo)
        flo.addRow(_("Default Database:"), self.selectedDatabaseCombo)
        flo.addRow(_("Automatic save:"), self.autosaveSpin)
        flo.addRow(bb)

        self.setLayout(flo)
        self.readConfig()

    # Default values of the [General] section of stamp_album.cfg
    DEFAULTS = {
        "copyright": "CopyRight © Boris du Reau 2003-2026",
        "language": "fr",
        "paper_format": "A4",
        "default_country": "France",
        "border_style": PageBorder.STYLE_TRIPLE,
        "margin_size": "19",
        "margin_position": "left",
        "default_font": "Arial",
        "db_type": "sqlite",
        "autosave_minutes": "5",
    }

    def readConfig(self):
        conf = {**self.DEFAULTS, **dict(self.configParser.items(ConfigFile.SECTION))}

        self.selectedDatabaseCombo.addItem("SQLite", "sqlite")
        if ConfigFile.access_supported():   # Windows only; SQLite alone on macOS / Linux
            self.selectedDatabaseCombo.addItem("Microsoft Access", "access")
        self.selectedDatabaseCombo.setEnabled(self.selectedDatabaseCombo.count() > 1)
        db_type = ConfigFile.normalize_db_type(conf["db_type"])
        self.selectedDatabaseCombo.setCurrentIndex(max(0, self.selectedDatabaseCombo.findData(db_type)))
        self.selectedDatabaseCombo.currentIndexChanged.connect(
            lambda _i: self.refreshCountries(self.selectedDatabaseCombo.currentData()))
        self.refreshCountries(db_type)

        self.eCopyRight.setText(conf["copyright"])
        for combo, value in ((self.selectedLanguageCombo, conf["language"]),
                             (self.selectedPaperCombo, conf["paper_format"]),
                             (self.marginPositionCombo, conf["margin_position"].lower())):
            idx = combo.findData(value)
            if idx != -1:
                combo.setCurrentIndex(idx)
        self.selectedCountryCombo.setCurrentText(str(conf["default_country"]))
        index = self.selectedBorderCombo.findData(conf["border_style"])
        if index != -1:
            self.selectedBorderCombo.setCurrentIndex(index)
        else:
            self.selectedBorderCombo.setCurrentText(conf["border_style"])
        try:
            self.marginSizeSpin.setValue(int(float(conf["margin_size"])))
        except ValueError:
            self.marginSizeSpin.setValue(19)
        self.selectedFontCombo.setCurrentFont(QFont(conf["default_font"]))
        try:
            self.autosaveSpin.setValue(int(conf["autosave_minutes"]))
        except ValueError:
            self.autosaveSpin.setValue(5)

    def refreshCountries(self, db_type):
        """Reload the list of countries based on the selected database engine."""
        current = self.selectedCountryCombo.currentText()
        self.stampCountries = list_countries(db_type)
        self.selectedCountryCombo.clear()
        self.selectedCountryCombo.addItems(self.stampCountries)
        if current:
            self.selectedCountryCombo.setCurrentText(current)

    def saveConfig(self):
        values = {
            "language": self.selectedLanguageCombo.currentData() or "fr",
            "db_type": self.selectedDatabaseCombo.currentData() or "sqlite",
            "copyright": self.eCopyRight.text(),
            "paper_format": self.selectedPaperCombo.currentData() or self.PAPER_A4,
            "default_country": self.selectedCountryCombo.currentText(),
            "border_style": self.selectedBorderCombo.currentData() or self.selectedBorderCombo.currentText(),
            "margin_size": str(self.marginSizeSpin.value()),
            "margin_position": self.marginPositionCombo.currentData() or "left",
            "default_font": self.selectedFontCombo.currentText(),
            "autosave_minutes": str(self.autosaveSpin.value()),
        }
        for key, value in values.items():
            self.configParser.set(ConfigFile.SECTION, key, value)
        # Common format; other sections ([Recent]) are kept
        write_config(self.configParser)

    def accept(self):
        self.saveConfig()
        super().accept()