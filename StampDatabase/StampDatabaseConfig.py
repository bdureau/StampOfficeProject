"""
StampDatabaseConfig Module
--------------------------
Handles configuration file management and the configuration dialog
for the StampDatabase application.
"""

import configparser
from pathlib import Path
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QComboBox, QDialogButtonBox, QLineEdit
)

from SDAppPaths import read_config_into
from StampOfficeCommon import ConfigFile
from SDAppLanguage import translator

_ = translator('StampDatabaseConfig')   # follows live language changes


class AppConfigManager:
    """Manages loading and persisting configuration settings in StampDatabase.cfg."""

    def __init__(self, config_path: Path):
        self.config_path = config_path
        self.config = configparser.RawConfigParser()
        self.language = "fr"
        self.db_type = "sqlite"
        self.last_country = ""
        self.last_type = ""         # type chosen in the Type filter, kept between sessions
        self.column_widths = []     # widths of the table columns, kept between sessions
        self.load_config()

    def load_config(self):
        # Common format (ConfigFile.py); files of earlier versions are converted
        read_config_into(self.config, self.config_path)
        general = self.config[ConfigFile.SECTION]
        self.language = general.get('language', 'fr')
        self.db_type = ConfigFile.normalize_db_type(general.get('db_type', 'sqlite'))
        self.last_country = general.get('last_country', '')
        self.last_type = general.get('last_type', '')
        self.column_widths = []
        for part in general.get('column_widths', '').split(','):
            try:
                self.column_widths.append(int(part))
            except ValueError:
                self.column_widths = []
                break

    def save_config(self, language=None, db_type=None, last_country=None, column_widths=None,
                    last_type=None):
        if language is not None:
            self.language = language
        if db_type is not None:
            self.db_type = db_type
        if last_country is not None:
            self.last_country = last_country
        if column_widths is not None:
            self.column_widths = [int(w) for w in column_widths]
        if last_type is not None:
            self.last_type = last_type

        if 'General' not in self.config:
            self.config['General'] = {}

        self.config['General']['language'] = self.language
        self.config['General']['db_type'] = self.db_type
        self.config['General']['last_country'] = self.last_country
        self.config['General']['last_type'] = self.last_type
        if self.column_widths:
            self.config['General']['column_widths'] = ",".join(str(w) for w in self.column_widths)

        ConfigFile.write(self.config, self.config_path)

    def get_setting(self, name, default=""):
        """Other remembered value of the [General] section (filters, widths of the tabs...)."""
        section = self.config[ConfigFile.SECTION] if ConfigFile.SECTION in self.config else {}
        return section.get(name, default)

    def save_setting(self, **values):
        """Remember other values in the [General] section; written only if something changed."""
        if ConfigFile.SECTION not in self.config:
            self.config[ConfigFile.SECTION] = {}
        section = self.config[ConfigFile.SECTION]
        changed = False
        for name, value in values.items():
            value = "" if value is None else str(value)
            if section.get(name) != value:
                section[name] = value
                changed = True
        if changed:
            ConfigFile.write(self.config, self.config_path)


class ConfigDialog(QDialog):
    """Configuration dialog for language and database preferences."""

    def __init__(self, config_manager: AppConfigManager, parent=None):
        super().__init__(parent)
        self.config_manager = config_manager
        self.setWindowTitle(_("Application Configuration"))
        self.resize(350, 150)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.combo_lang = QComboBox()
        self.combo_lang.addItem("English", "en")
        self.combo_lang.addItem("Français", "fr")

        idx_lang = self.combo_lang.findData(self.config_manager.language)
        if idx_lang != -1:
            self.combo_lang.setCurrentIndex(idx_lang)

        self.combo_db_type = QComboBox()
        self.combo_db_type.addItem("SQLite", "sqlite")
        if ConfigFile.access_supported():   # Windows only; SQLite alone on macOS / Linux
            self.combo_db_type.addItem("Microsoft Access", "access")
        self.combo_db_type.setEnabled(self.combo_db_type.count() > 1)

        idx_db = self.combo_db_type.findData(self.config_manager.db_type)
        if idx_db != -1:
            self.combo_db_type.setCurrentIndex(idx_db)

        form.addRow(_("Language:"), self.combo_lang)
        form.addRow(_("Database Type:"), self.combo_db_type)

        # Web site of the database packages (File > Database Packages)
        self.edit_packages_url = QLineEdit(self.config_manager.get_setting("packages_url", ""))
        self.edit_packages_url.setPlaceholderText("https://www.example.com/stampoffice/packages/")
        self.edit_packages_url.setMinimumWidth(320)
        form.addRow(_("Packages web site:"), self.edit_packages_url)

        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn:
            ok_btn.setText(_("OK"))
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn:
            cancel_btn.setText(_("Cancel"))

        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_selected_config(self):
        """Retourne les valeurs sélectionnées dans la boîte de dialogue."""
        return {
            "language": self.combo_lang.currentData(),
            "db_type": self.combo_db_type.currentData(),
            "packages_url": self.edit_packages_url.text().strip()
        }

def open_config(main_window):
    """Open Application Configuration Dialog and update StampDatabase.cfg upon acceptance."""
    dialog = ConfigDialog(main_window.config_manager, main_window)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        new_settings = dialog.get_selected_config()
        selected_db_type = new_settings["db_type"]
        selected_language = new_settings["language"]

        # Importer le test MS Access localisé pour éviter les imports circulaires
        from StampDatabase import test_ms_access_support

        if selected_db_type == "access" and not test_ms_access_support():
            main_window.show_access_warning_popup()
            selected_db_type = "sqlite"

        main_window.config_manager.save_config(
            language=selected_language,
            db_type=selected_db_type,
            last_country=main_window.current_country or ""
        )
        main_window.config_manager.save_setting(packages_url=new_settings["packages_url"])

        # New language: applied at once, no restart needed
        import SDAppLanguage
        if SDAppLanguage.set_language(selected_language):
            main_window.retranslate_ui()

        # New database type: the list of countries changes
        if selected_db_type != main_window.current_db_type:
            main_window.current_db_type = selected_db_type
            main_window._load_country_list()
            main_window.reload_master()        # glossary and mount boxes of the other master database