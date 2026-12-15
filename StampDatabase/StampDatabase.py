"""
StampDatabase Application
-------------------------
A standalone desktop database administration application for managing
country-specific stamp catalogues used by StampAlbum and StampCatalogue.

Author: Boris du Reau
Year: 2026
"""

# Modules shared by the suite (StampOfficeCommon, in the parent folder of this program)
import os as _os
import sys as _sys
_SUITE_DIR = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _SUITE_DIR not in _sys.path:
    _sys.path.insert(0, _SUITE_DIR)

import sys
from StampOfficeCommon.PhotoNames import photo_name, find_photo, photo_target_dir
import sqlite3
from pathlib import Path
import shutil  # Requis pour la méthode handle_dropped_image
from DropImageLabel import DropImageLabel

from PyQt6 import QtGui
from PyQt6.QtCore import Qt, QUrl, QTimer
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QComboBox, QLabel, QTableView, QAbstractItemView, QPushButton,
    QHeaderView, QLineEdit, QMessageBox, QFileDialog, QGroupBox,
    QFormLayout, QTextEdit, QSplitter, QDialog, QToolBar, QTabWidget, QProgressDialog
)
from PyQt6.QtGui import (QPixmap, QKeySequence, QDesktopServices, QUndoStack, QUndoGroup, QIcon, QAction,
                         QActionGroup)

# Modules de support découpés
from DatabaseAdapter import (CountryDatabaseAdapter, test_ms_access_support, copy_access_to_sqlite,
                             STAMP_LIST_SQL, DB_INFO_SQL, FIELDS, F_KEY, F_NBR, F_YEAR, F_TYPE,
                             F_VALCOLOR, F_DESC1, F_DESC, F_WIDTH, F_HEIGHT, F_SEQUENCE,
                             F_ASCII_SEQ, F_SUB_NBR, F_COUNTRY, F_SERIE)
from UndoCommands import UpdateStampCommand, AddStampCommand, DeleteStampsCommand
from StampTableModel import StampTableModel, StampFilterProxy, TYPE_COLUMN, RecordRole, COLUMN_FIELDS
import ClipboardPaste
from SDDialogs import CreateDatabaseDialog
from Delegates import TypeDelegate
from SDAboutDlg import SDAboutDlg
import ImportExport
import StampDatabaseConfig
from MasterDatabase import MasterDatabase
from GlossaryTab import GlossaryTab
from PochettesTab import PochettesTab
import TranslateDatabase
import TranslationSync
import DatabaseConverter
from InfoTab import InfoTab

# Localization setup
from SDAppPaths import get_locale_dir, get_config_path
from SDAppLanguage import get_language, translator
from StampOfficeCommon.SuiteIcons import suite_icon, TOOLBAR_SIZE
from StampOfficeCommon import CatalogueSync
from StampOfficeCommon import ConfigFile

_ = translator('StampDatabase')   # follows live language changes


class MainWindow(QMainWindow):
    """Main Window for StampDatabase administration tool."""

    # Initial widths of the table columns (NBR ... Serie), adjustable with the mouse
    COLUMN_WIDTHS = (70, 60, 75, 55, 140, 220, 220, 85, 85, 140, 90, 90)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(self._base_title())
        self.resize(1300, 850)

        self.base_dir = self._get_app_dir()
        self.db_dir = self.base_dir / "Databases"
        self.config_manager = StampDatabaseConfig.AppConfigManager(get_config_path())
        self.current_db_type = self.config_manager.db_type
        self.db_adapter = None
        self.current_country = None
        self.is_dirty = False

        self.images_dir = self.base_dir / "Images"

        icon_path = self.images_dir / "StampDB.png"
        if icon_path.exists():
            self.setWindowIcon(QtGui.QIcon(str(icon_path)))
        else:
            self.setWindowIcon(QtGui.QIcon('StampDB.png'))

        self._backed_up = set()     # databases already copied to Backup in this session
        self.undo_stack = QUndoStack(self)
        self.undo_stack.cleanChanged.connect(self._update_dirty_state)
        # One undo history per tab: Ctrl+Z and the Edit menu follow the active tab
        self.undo_group = QUndoGroup(self)
        self.undo_group.addStack(self.undo_stack)
        self.undo_group.setActiveStack(self.undo_stack)

        # Tabs of the master database (glossary, mount boxes): kept when the language changes
        self.master = None
        self.glossary_tab = GlossaryTab(self.config_manager)
        self.pochettes_tab = PochettesTab(self.config_manager)
        for tab in (self.glossary_tab, self.pochettes_tab):
            tab.backed_up = self._backed_up
            self.undo_group.addStack(tab.undo_stack)
            tab.dirtyChanged.connect(self._on_tab_dirty)
            tab.message.connect(self._show_status)

        self.available_countries = self._detect_available_countries()

        self._init_ui()
        self._init_menubar()
        self._init_toolbar()
        self._load_country_list()
        self._open_master()
        self._on_tab_changed()
        # .db and .mdb versions of a country that differ: said once the window is shown
        QTimer.singleShot(600, lambda: CatalogueSync.warn_at_start(self, self.db_dir, _))

    def handle_dropped_image(self, source_image_path: Path):
        """Prend en charge l'image glissée-déposée, la renomme et la copie."""
        stamp_nbr = self.edit_nbr.text().strip()
        if not stamp_nbr:
            QMessageBox.warning(
                self,
                _("Warning"),
                _("Please select or specify a stamp record number before dropping an image.")
            )
            return

        if not self.current_country:
            QMessageBox.warning(
                self,
                _("Warning"),
                _("No active country database selected.")
            )
            return

        stamp_type = self.edit_type.currentText().strip()
        stamp_sub_nbr = self.edit_sub_nbr.text().strip()

        # 1. Générer le nom cible normalisé T01-...
        target_filename = self.getPhotoName(stamp_nbr, stamp_type, stamp_sub_nbr)

        # 2. Déterminer le dossier de destination (dossier du pays dans Images/)
        # (a translated database, France_en, shares the photos of France)
        target_dir = photo_target_dir(self.base_dir / "Photos", self.current_country)
        target_dir.mkdir(parents=True, exist_ok=True)
        target_file_path = target_dir / target_filename

        # 3. Vérifier si le fichier existe déjà (ou sous une casse différente)
        existing_file = self._find_file_case_insensitive(target_dir, target_filename)

        if existing_file and existing_file.exists():
            reply = QMessageBox.question(
                self,
                _("Confirm Overwrite"),
                _("An image for this stamp already exists ({name}).\nDo you want to overwrite it?").format(name=existing_file.name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            destination_path = existing_file
        else:
            destination_path = target_file_path

        # 4. Copier et convertir si nécessaire en JPG
        try:
            pixmap = QPixmap(str(source_image_path))
            if pixmap.isNull():
                # En cas de format non chargeable par Qt, simple copie brute
                shutil.copy2(source_image_path, destination_path)
            else:
                # Sauvegarde au format standard JPEG haute qualité
                pixmap.save(str(destination_path), "JPG", quality=95)

            # 5. Recharger immédiatement l'affichage
            self._load_stamp_image(stamp_nbr, stamp_type, stamp_sub_nbr)

            QMessageBox.information(
                self,
                _("Success"),
                _("Image saved successfully as:\n{name}").format(name=target_filename)
            )
        except Exception as e:
            QMessageBox.critical(
                self,
                _("Error"),
                f"{_('Failed to save image:')}\n{str(e)}"
            )

    def _get_app_dir(self) -> Path:
        """Détermine le répertoire racine de l'application."""
        if getattr(sys, 'frozen', False):
            return Path(sys.executable).resolve().parent
        else:
            script_dir = Path(__file__).resolve().parent
            parent_dir = script_dir.parent
            if any((parent_dir / folder).exists() for folder in ["Databases", "Images", "Photos"]):
                return parent_dir
            return script_dir

    def _detect_available_countries(self):
        """Detect country Databases in Databases/ folder."""
        if not self.db_dir.exists():
            return []
        ext = ".db" if self.current_db_type == "sqlite" else ".mdb"
        return sorted([f.stem for f in self.db_dir.glob(f"*{ext}") if f.stem not in ["master", "collections"]])

    def show_access_warning_popup(self):
        """Display warning popup when MS Access is not configured or drivers are missing."""
        QMessageBox.warning(
            self,
            _("MS Access Configuration Error"),
            _("<b>Microsoft Access is not configured properly or drivers are missing.</b><br><br>"
              "Please refer to the application documentation to install the required "
              "64-bit ODBC Access drivers (<code>accessdatabaseengine_X64.exe /quiet</code>).<br><br>"
              "MS Access features have been disabled. The application will revert to SQLite mode.")
        )

    def _init_ui(self):
        # One tab per table maintained: stamps of a country, glossary, mount boxes
        main_widget = QWidget()
        self.tabs = QTabWidget()
        self.tabs.addTab(main_widget, _("Stamps"))
        self.info_tab = InfoTab(self)                 # db_info of the open database
        self.tabs.addTab(self.info_tab, _("Database Information"))
        self.tabs.addTab(self.glossary_tab, _("Glossary"))
        self.tabs.addTab(self.pochettes_tab, _("Mount Boxes"))
        self.setCentralWidget(self.tabs)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        main_layout = QVBoxLayout(main_widget)

        # Country Header Bar
        country_box = QGroupBox(_("Database Selection"))
        country_layout = QHBoxLayout()
        country_layout.addWidget(QLabel(_("Active Country Database:")))
        self.combo_country = QComboBox()
        self.combo_country.currentIndexChanged.connect(self._on_country_changed)
        country_layout.addWidget(self.combo_country, stretch=1)
        country_layout.addSpacing(20)
        country_layout.addWidget(QLabel(_("Language of the database:")))
        self.lbl_db_language = QLabel()
        self.lbl_db_language.setStyleSheet("font-weight: bold;")
        country_layout.addWidget(self.lbl_db_language)
        country_layout.addStretch(2)
        country_box.setLayout(country_layout)
        main_layout.addWidget(country_box)

        # Filter Bar
        filter_box = QGroupBox(_("Catalogue Filters"))
        filter_layout = QHBoxLayout()

        filter_layout.addWidget(QLabel(_("Type:")))
        self.combo_type = QComboBox()
        self.combo_type.setMinimumWidth(250)
        self.combo_type.currentTextChanged.connect(self._apply_filters)
        # Chosen by the user (not by a refresh): remembered for the next start / country
        self.combo_type.activated.connect(self._remember_type)
        filter_layout.addWidget(self.combo_type, stretch=3)

        filter_layout.addWidget(QLabel(_("Year:")))
        self.combo_year = QComboBox()
        self.combo_year.currentTextChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.combo_year, stretch=1)

        filter_layout.addWidget(QLabel(_("Catalog N°:")))
        self.edit_search_nbr = QLineEdit()
        self.edit_search_nbr.setPlaceholderText(_("e.g. 154..."))
        self.edit_search_nbr.setMaxLength(10)
        self.edit_search_nbr.setMaximumWidth(100)
        self.edit_search_nbr.textChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.edit_search_nbr, stretch=1)

        filter_box.setLayout(filter_layout)
        main_layout.addWidget(filter_box)

        # Main Splitter
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Table: model (all the records of the country) + proxy (filters, sorting)
        self.model = StampTableModel([
            _("Yvert N°"), _("Sub N°"), _("Sequence"), _("Year"), _("Value / Color"),
            _("Description 1"), _("Description"), _("Width (mm)"), _("Height (mm)"),
            _("Country"), _("Type"), _("Serie")
        ], self)
        self.model.edit_handler = self._on_table_cell_edited
        self.model.new_row_handler = self._on_new_row_typed
        self.proxy = StampFilterProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setItemDelegateForColumn(TYPE_COLUMN, TypeDelegate(self.table, main_window=self))
        # Every column can be widened or narrowed with the mouse
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(30)
        for column, width in enumerate(self._saved_column_widths()):
            self.table.setColumnWidth(column, width)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setToolTip(_("Row *: type a value or paste rows copied in Excel or Access (Ctrl+V) to add records."))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        # Catalogue order (sequence) until a column header is clicked
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.selectionModel().currentRowChanged.connect(lambda *_args: self._on_stamp_selected())
        splitter.addWidget(self.table)

        # Right Panel
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)

        self.img_label = DropImageLabel(self)
        self.img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_label.setFixedSize(200, 200)
        self.img_label.setStyleSheet(
            "border: 2px dashed #a0aec0; background: #f7fafc; border-radius: 6px;"
        )
        self.img_label.setToolTip(_("Drag and drop an image file here to assign it to the current stamp."))
        right_layout.addWidget(self.img_label, alignment=Qt.AlignmentFlag.AlignCenter)

        editor_box = QGroupBox(_("Stamp Catalogue Record Editor"))
        form = QFormLayout()

        self.edit_nbr = QLineEdit()
        self.edit_sub_nbr = QLineEdit()
        self.edit_year = QLineEdit()
        self.edit_type = QComboBox()
        self.edit_type.setEditable(True)
        self.edit_valcolor = QLineEdit()

        self.edit_desc1 = QTextEdit()
        self.edit_desc1.setMaximumHeight(50)
        self.edit_desc = QTextEdit()
        self.edit_desc.setMaximumHeight(50)

        self.edit_width = QLineEdit()
        self.edit_height = QLineEdit()

        self.edit_sequence = QLineEdit()
        self.edit_sequence.setReadOnly(True)
        self.edit_sequence.setStyleSheet("background-color: #edf2f7; color: #718096;")

        self.edit_ascii_seq = QLineEdit()
        self.edit_ascii_seq.setReadOnly(True)
        self.edit_ascii_seq.setStyleSheet("background-color: #edf2f7; color: #718096;")

        form.addRow(_("Yvert N°:"), self.edit_nbr)
        form.addRow(_("Sub N° / Variant:"), self.edit_sub_nbr)
        form.addRow(_("Year:"), self.edit_year)
        form.addRow(_("Category / Type:"), self.edit_type)
        form.addRow(_("Value / Color:"), self.edit_valcolor)
        form.addRow(_("Description 1:"), self.edit_desc1)
        form.addRow(_("Description:"), self.edit_desc)
        form.addRow(_("Width (mm):"), self.edit_width)
        form.addRow(_("Height (mm):"), self.edit_height)
        form.addRow(_("Sequence:"), self.edit_sequence)
        form.addRow(_("ASCII Sequence:"), self.edit_ascii_seq)

        btn_apply = QPushButton(_("Apply Record Modification"))
        btn_apply.setStyleSheet("background-color: #1d6f42; color: white; font-weight: bold;")
        btn_apply.clicked.connect(self._on_apply_record_edit)
        form.addRow(btn_apply)

        editor_box.setLayout(form)
        right_layout.addWidget(editor_box)

        btn_layout = QHBoxLayout()
        btn_add = QPushButton(_("Add Stamp Record"))
        btn_add.setStyleSheet("background-color: #2b6cb0; color: white; font-weight: bold;")
        btn_add.clicked.connect(self._on_add_stamp_record)
        btn_layout.addWidget(btn_add)

        btn_delete = QPushButton(_("Delete Stamp Record(s)"))
        btn_delete.setStyleSheet("background-color: #c53030; color: white; font-weight: bold;")
        btn_delete.clicked.connect(self._on_delete_stamp_record)
        btn_layout.addWidget(btn_delete)

        right_layout.addLayout(btn_layout)
        splitter.addWidget(right_panel)
        splitter.setSizes([900, 400])
        main_layout.addWidget(splitter)

    def _saved_column_widths(self):
        """Widths of the last session (StampDatabase.cfg), else the initial widths."""
        saved = self.config_manager.column_widths
        if len(saved) != len(self.COLUMN_WIDTHS):
            return self.COLUMN_WIDTHS
        return [max(30, width) for width in saved]

    def _save_column_widths(self):
        widths = [self.table.columnWidth(c) for c in range(self.model.columnCount())]
        if widths and widths != self.config_manager.column_widths:
            self.config_manager.save_config(column_widths=widths)

    def _icon(self, name: str) -> QIcon:
        """Icon of the StampOffice set (Images/icons)."""
        return suite_icon(name, self.images_dir)

    def _action(self, text: str, icon: str, slot, shortcut=None) -> QAction:
        act = QAction(self._icon(icon), text, self)
        if shortcut is not None:
            act.setShortcut(QKeySequence(shortcut))
        act.triggered.connect(slot)
        return act

    def _init_menubar(self):
        """Menus in the order shared by the suite: File, Edit, Tools, Configuration, Help."""
        menubar = self.menuBar()

        # File
        file_menu = menubar.addMenu(_("&File"))
        self.act_create_db = self._action(_("New SQLite Database..."), "db_new", self.create_new_sqlite_db,
                                          QKeySequence.StandardKey.New)
        self.act_save_db = self._action(_("Save the Changes"), "save", self.save_current, QKeySequence.StandardKey.Save)
        self.act_import_csv = self._action(_("Import a CSV File..."), "csv_import", self.import_csv)
        self.act_import_xlsx = self._action(_("Import an Excel File (.xlsx)..."), "xlsx_import", self.import_xlsx)
        self.act_convert_access = self._action(_("Import an Access Database..."), "db_import_access",
                                               self.import_ms_access_to_sqlite)
        # Text set by the current mode: Convert to SQLite / to Access
        self.act_convert_format = self._action("", "convert_one", self.convert_other_format)
        self._update_convert_action()
        # Microsoft Access cannot be opened on macOS / Linux: SQLite only there
        if not ConfigFile.access_supported():
            self.act_convert_access.setVisible(False)
            self.act_convert_format.setVisible(False)
        self.act_export_csv = self._action(_("Export to CSV..."), "csv_export", self.export_csv)
        self.act_export_xlsx = self._action(_("Export to Excel (.xlsx)..."), "xlsx_export", self.export_xlsx)
        self.act_db_info = self._action(_("Database Information..."), "db_info", self.open_db_info)
        self.act_packages = self._action(_("Database Packages..."), "import", self.open_packages)
        self.act_exit_app = self._action(_("&Quit"), "quit", self.close, "Ctrl+Q")
        for act in (self.act_create_db, self.act_save_db, None, self.act_packages, None,
                    self.act_import_csv, self.act_import_xlsx, self.act_convert_access, self.act_convert_format, None,
                    self.act_export_csv, self.act_export_xlsx, None, self.act_db_info, None, self.act_exit_app):
            file_menu.addSeparator() if act is None else file_menu.addAction(act)

        # Edit
        edit_menu = menubar.addMenu(_("&Edit"))
        self.act_undo = self._action(_("&Undo"), "undo", self.undo_group.undo, QKeySequence.StandardKey.Undo)
        self.act_undo.setEnabled(self.undo_group.canUndo())
        self.undo_group.canUndoChanged.connect(self.act_undo.setEnabled)
        self.act_redo = self._action(_("&Redo"), "redo", self.undo_group.redo, QKeySequence.StandardKey.Redo)
        self.act_redo.setEnabled(self.undo_group.canRedo())
        self.undo_group.canRedoChanged.connect(self.act_redo.setEnabled)
        self.act_select_all = self._action(_("Select &All"), "select_all", self._select_all,
                                           QKeySequence.StandardKey.SelectAll)
        # Ctrl+V on the row * of the table: rows copied in Excel or Access become new records.
        # A text field that has the focus keeps its own Ctrl+V.
        self.act_paste_rows = self._action(_("&Paste Rows"), "paste", self._paste_rows_current,
                                           QKeySequence.StandardKey.Paste)
        self.table.addAction(self.act_paste_rows)      # right-click menu of the table
        # Del key in the table: delete the selected records (after confirmation).
        # Table only: in a text field, Del keeps erasing characters.
        self.act_delete_rows = self._action(_("&Delete Selected Records"), "trash",
                                            self._delete_rows_current, QKeySequence.StandardKey.Delete)
        self.act_delete_rows.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.table.addAction(self.act_delete_rows)
        edit_menu.addAction(self.act_undo)
        edit_menu.addAction(self.act_redo)
        edit_menu.addSeparator()
        edit_menu.addAction(self.act_paste_rows)
        edit_menu.addAction(self.act_delete_rows)
        edit_menu.addAction(self.act_select_all)

        # Tools
        tools_menu = menubar.addMenu(_("&Tools"))
        self.act_translate_db = self._action(_("Translate the Current Database..."), "translate", self.translate_database)
        self.act_sync_translation = self._action(_("Synchronise a Translation..."), "convert_all", self.synchronise_translation)
        self.act_recalc_seq = self._action(_("Recalculate All Sequences..."), "page_number_all",
                                           self.recalculate_sequences)
        tools_menu.addAction(self.act_recalc_seq)
        tools_menu.addSeparator()
        tools_menu.addAction(self.act_translate_db)
        tools_menu.addAction(self.act_sync_translation)
        tools_menu.addSeparator()
        self.act_create_package = self._action(_("Create a Package..."), "export", self.create_package)
        tools_menu.addAction(self.act_create_package)

        # Configuration
        config_menu = menubar.addMenu(_("&Configuration"))
        self.act_config = self._action(_("Settings..."), "settings", self.open_config)
        config_menu.addAction(self.act_config)
        lang_menu = config_menu.addMenu(self._icon("language"), _("Language"))
        group = QActionGroup(lang_menu)
        group.setExclusive(True)
        for code, label in (("fr", "Français"), ("en", "English")):
            act = QAction(label, lang_menu, checkable=True)
            act.setChecked(code == get_language())
            act.triggered.connect(lambda _checked=False, c=code: self.change_language(c))
            group.addAction(act)
            lang_menu.addAction(act)

        # Help
        help_menu = menubar.addMenu(_("&Help"))
        self.act_help = self._action(_("User Manual"), "manual", self.open_manual, QKeySequence.StandardKey.HelpContents)
        self.act_about = self._action(_("About StampDatabase"), "about", self.open_about)
        help_menu.addAction(self.act_help)
        help_menu.addSeparator()
        help_menu.addAction(self.act_about)

    def _add_toolbar(self, name: str, title: str, actions):
        bar = QToolBar(title, self)
        bar.setObjectName(name)
        bar.setIconSize(TOOLBAR_SIZE)
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        for act in actions:
            bar.addSeparator() if act is None else bar.addAction(act)
        self.addToolBar(bar)
        return bar

    def _init_toolbar(self):
        """One toolbar per menu, as in Stamp Album."""
        self._add_toolbar("fileToolBar", _("File"), [
            self.act_create_db, self.act_save_db, None, self.act_import_csv, self.act_import_xlsx, None,
            self.act_export_csv, self.act_export_xlsx, None, self.act_exit_app])
        self._add_toolbar("editToolBar", _("Edit"), [self.act_undo, self.act_redo])
        self._add_toolbar("toolsToolBar", _("Tools"), [self.act_translate_db])
        self._add_toolbar("helpToolBar", _("Help"), [self.act_config, self.act_help, self.act_about])

    def change_language(self, lang: str):
        """Language chosen in the Configuration menu: saved, then applied at once."""
        import SDAppLanguage
        self.config_manager.save_config(language=lang)
        if SDAppLanguage.set_language(lang):
            # after the click: the menu that sent it is rebuilt in the new language
            QTimer.singleShot(0, self.retranslate_ui)

    def import_ms_access_to_sqlite(self):
        if not test_ms_access_support():
            self.show_access_warning_popup()
            return

        file_path, _filter = QFileDialog.getOpenFileName(
            self, _("Select MS Access Database"), "", "MS Access Database (*.mdb *.accdb)"
        )
        if not file_path:
            return

        import pyodbc
        access_path = Path(file_path)
        country_name = access_path.stem
        problem = self._country_name_problem(country_name)
        if problem:   # e.g. master.mdb would replace the mount boxes database
            QMessageBox.warning(self, _("Error"), problem)
            return
        out_path = self.db_dir / f"{country_name}.db"

        if out_path.exists():
            reply = QMessageBox.question(
                self, _("File Exists"),
                _("SQLite database '{name}.db' already exists. Do you want to overwrite it?").format(name=country_name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        # Pending changes first: the converted database is opened at the end
        if not self._check_unsaved_changes():
            return
        # The database to replace may be the open one
        replacing_open = (out_path.exists() and self.db_adapter is not None
                          and self.current_db_type == "sqlite" and self.current_country == country_name)

        access_conn = None
        try:
            conn_str = f"Driver={{Microsoft Access Driver (*.mdb, *.accdb)}};DBQ={access_path};"
            access_conn = pyodbc.connect(conn_str)
            if replacing_open:
                # Windows cannot replace a file that is still open
                self.db_adapter.close()
                self.db_adapter = None
                self.undo_stack.clear()
            # Built under a temporary name: the existing file is kept if the copy fails
            count = copy_access_to_sqlite(access_conn, out_path, country_name)
        except LookupError:
            QMessageBox.critical(self, _("Conversion Error"),
                                 _("The Access database has no Stamp_List table."))
            if replacing_open:
                self._reopen_current_country()
            return
        except Exception as e:
            QMessageBox.critical(self, _("Conversion Error"), f"{_('Error importing Access database:')}\n{str(e)}")
            if replacing_open:
                self._reopen_current_country()
            return
        finally:
            if access_conn is not None:
                access_conn.close()

        self.current_db_type = "sqlite"
        self.undo_stack.clear()
        self._load_country_list(select=country_name)
        QMessageBox.information(
            self, _("Import Success"),
            _("MS Access database '{name}' successfully imported and converted to SQLite!").format(name=country_name)
            + "\n" + _("{count} stamp record(s).").format(count=count))

    def _reopen_current_country(self):
        """Open again the database closed for a replacement that failed."""
        self._load_country_list(select=self.combo_country.currentText())

    # Characters refused by Windows in file names, and names used by the suite itself
    _FORBIDDEN_CHARS = '\\/:*?"<>|'
    _RESERVED_NAMES = {"con", "prn", "aux", "nul", "master", "collections",
                       *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}

    def _country_name_problem(self, name: str):
        """Message explaining why a country name cannot be a database file name, or None."""
        bad = sorted({c for c in name if c in self._FORBIDDEN_CHARS or ord(c) < 32})
        if bad:
            return _("The country name cannot contain these characters: {chars}").format(
                chars=" ".join(bad))
        if name.endswith((".", " ")):
            return _("The country name cannot end with a dot or a space.")
        if name.lower() in self._RESERVED_NAMES:
            return _("'{name}' is reserved and cannot be used as a country name.").format(name=name)
        return None

    def create_new_sqlite_db(self):
        if self.current_db_type != "sqlite":
            QMessageBox.warning(self, _("SQLite Only"), _("Creating a new database is only supported for SQLite."))
            return

        dialog = CreateDatabaseDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            data = dialog.get_data()
            country = (data["country"] or "").strip()
            if not country:
                QMessageBox.warning(self, _("Error"), _("Country name cannot be empty."))
                return

            problem = self._country_name_problem(country)
            if problem:
                QMessageBox.warning(self, _("Error"), problem)
                return

            db_path = self.db_dir / f"{country}.db"
            if db_path.exists():
                QMessageBox.critical(self, _("Error"), _("A database for this country already exists."))
                return

            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute(STAMP_LIST_SQL)   # same columns as the existing catalogues
            cur.execute(DB_INFO_SQL)
            cur.execute("""
                INSERT INTO db_info VALUES (?, ?, ?, ?, ?, ?)
            """, (data["author"], country, data["description"], "1.0", data["catalogue"], data["language"]))
            conn.commit()
            conn.close()

            self._load_country_list(select=country)
            QMessageBox.information(self, _("Success"), _("New SQLite database '{name}.db' created successfully.").format(name=country))

    def open_db_info(self):
        """File > Database Information: the tab of the same name."""
        self.tabs.setCurrentWidget(self.info_tab)

    # ------------------------------------------------------------------
    # SQLite <-> Access
    # ------------------------------------------------------------------
    def _update_convert_action(self):
        if hasattr(self, "act_convert_format"):
            self.act_convert_format.setText(_("Convert to SQLite / Synchronise...") if self.current_db_type == "access"
                                            else _("Convert to Access / Synchronise..."))

    def convert_other_format(self):
        """The open database copied to the other format (SQLite <-> Access), or synchronised with it."""
        if not self.db_adapter:
            return
        title = self.act_convert_format.text().rstrip(".")
        if self.is_dirty:
            reply = QMessageBox.question(self, title, _("The database has unsaved changes: they must be saved first. "
                                                        "Save them now?"),
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes or not self.save_changes():
                return
        src_kind = self.current_db_type
        dst_kind = "access" if src_kind == "sqlite" else "sqlite"
        fmt = "Microsoft Access" if dst_kind == "access" else "SQLite"
        name = self.current_country
        dst_path = self.db_dir / (name + (".mdb" if dst_kind == "access" else ".db"))
        if dst_kind == "access" and not DatabaseConverter.access_available():
            self.show_access_warning_popup()
            return
        existed = dst_path.exists()
        if not existed:
            reply = QMessageBox.question(
                self, title, _("Convert the database '{name}' to the {format} format? The file {file} is created in "
                               "the Databases folder; the current database is not changed.").format(
                    name=name, format=fmt, file=dst_path.name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return
        dst = None
        try:
            if not existed and dst_kind == "access":
                DatabaseConverter.create_access_file(dst_path)
            dst = DatabaseConverter.open_side(dst_path, dst_kind)
            plan = DatabaseConverter.ConversionPlan(DatabaseConverter.Side(self.db_adapter.conn, src_kind), dst)
            delete_missing = False
            if existed:
                if plan.empty:
                    CatalogueSync.record(self.db_dir, [name])     # both versions agree
                    QMessageBox.information(self, title, _("The {format} version of '{name}' is already identical.").format(
                        format=fmt, name=name))
                    return
                delete_missing = self._ask_format_sync(title, fmt, name, plan)
                if delete_missing is None:
                    return
                backup = self._copy_to_backup(dst_path)
            progress = QProgressDialog(_("Copying..."), "", 0, 0, self)
            progress.setCancelButton(None)
            progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.setMinimumDuration(300)
            def step(table, done, total):
                progress.setLabelText(f"{table}: {done} / {total}")
                QApplication.processEvents()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                plan.apply(delete_missing, step)
            finally:
                QApplication.restoreOverrideCursor()
                progress.close()
        except Exception as e:  # noqa: BLE001 - driver, locked file, refused value
            if dst is not None:
                dst.conn.close()
                dst = None
            if not existed:
                try:
                    dst_path.unlink()
                except OSError:
                    pass
            QMessageBox.critical(self, title, _("The operation failed; nothing was written:") + f"\n{e}")
            return
        finally:
            if dst is not None:
                dst.conn.close()
        # Both versions of the country agree: no warning at the next start (CatalogueSync)
        CatalogueSync.record(self.db_dir, [name])
        if existed:
            QMessageBox.information(self, title, _("The {format} version of '{name}' is synchronised: {new} record(s) "
                                                   "added, {changed} updated.").format(
                format=fmt, name=name, new=len(plan.new), changed=len(plan.changed))
                + "\n" + _("Copy of the previous version: {name}").format(name=f"Backup/{backup.name}"))
            return
        reply = QMessageBox.question(
            self, title, _("The database '{name}' was created in the {format} format. Switch to the {format} mode "
                           "now?").format(name=name, format=fmt),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self.switch_db_type(dst_kind, name)

    def _ask_format_sync(self, title, fmt, name, plan):
        """True / False: delete the records missing from the source; None: cancelled."""
        from PyQt6.QtWidgets import QCheckBox
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setText(_("The {format} version of '{name}' already exists. Synchronise it with the open database?").format(
            format=fmt, name=name))
        lines = [_("{count} new record(s) to add.").format(count=len(plan.new)),
                 _("{count} record(s) to update.").format(count=len(plan.changed))]
        if plan.create:
            lines.append(_("Tables to create: {names}.").format(names=", ".join(plan.create)))
        if plan.small:
            lines.append(_("Copied again whole: {names}.").format(names=", ".join(plan.small)))
        if plan.duplicates:
            lines.append(_("Some keys are used by several records: the table of the stamps is copied again whole."))
        box.setInformativeText("\n".join("• " + line for line in lines))
        check = None
        if plan.missing and not plan.duplicates:
            check = QCheckBox(_("Also delete the {count} record(s) missing from the open database").format(
                count=len(plan.missing)))
            box.setCheckBox(check)
        btn_ok = box.addButton(_("Synchronise"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_ok)
        box.exec()
        if box.clickedButton() is not btn_ok:
            return None
        return bool(check and check.isChecked())

    def _copy_to_backup(self, path):
        import datetime as _dt
        import shutil as _shutil
        folder = self.db_dir / "Backup"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{path.stem} {_dt.datetime.now():%Y-%m-%d %H-%M-%S}{path.suffix}"
        _shutil.copy2(path, target)
        return target

    def switch_db_type(self, db_type, select=None):
        """SQLite <-> Access mode, as in the settings (remembered)."""
        if not self._check_master_unsaved():
            return
        self.config_manager.save_config(db_type=db_type)
        self.current_db_type = db_type
        self._update_convert_action()
        self._load_country_list(select=select)
        self._open_master()

    def refresh_db_info_views(self):
        """Language next to the country, and the Database Information tab."""
        self.update_language_label()
        if hasattr(self, "info_tab"):
            self.info_tab.refresh()

    def synchronise_translation(self):
        """Tools > Synchronise a Translation."""
        TranslationSync.synchronise_current(self)

    def _load_country_list(self, select=None):
        self._update_convert_action()
        """Fill the country list and open a database: 'select', else the last one used."""
        self.combo_country.blockSignals(True)
        self.combo_country.clear()
        self.available_countries = self._detect_available_countries()
        self.combo_country.addItems(self.available_countries)
        wanted = select or self.config_manager.last_country
        index = self.combo_country.findText(wanted) if wanted else -1
        self.combo_country.setCurrentIndex(max(index, 0))
        self.combo_country.blockSignals(False)
        self.act_create_db.setEnabled(self.current_db_type == "sqlite")
        if self.available_countries:
            first = self.combo_country.currentIndex()
            self._on_country_changed(first)
            # Nothing open (e.g. the last database is damaged): the next one that opens
            for other in range(self.combo_country.count()):
                if self.db_adapter is not None:
                    break
                if other == first:
                    continue
                self.combo_country.blockSignals(True)
                self.combo_country.setCurrentIndex(other)
                self.combo_country.blockSignals(False)
                self._on_country_changed(other)

    def _on_country_changed(self, index):
        if not self._check_unsaved_changes():
            # Cancelled: the list shows the database that is really still open
            if self.current_country:
                self.combo_country.blockSignals(True)
                self.combo_country.setCurrentText(self.current_country)
                self.combo_country.blockSignals(False)
            return

        country_name = self.combo_country.currentText()
        if not country_name:
            return

        if self.current_db_type == "access" and not test_ms_access_support():
            self.show_access_warning_popup()
            self.current_db_type = "sqlite"

        # The new database is opened first: if it cannot be, the current one stays open
        db_type = self.current_db_type
        try:
            try:
                new_adapter = CountryDatabaseAdapter(country_name, self.db_dir, db_type)
            except RuntimeError:     # Access drivers missing
                self.show_access_warning_popup()
                db_type = "sqlite"
                new_adapter = CountryDatabaseAdapter(country_name, self.db_dir, db_type)
        except Exception as e:  # noqa: BLE001 - locked, damaged or not a catalogue
            QMessageBox.critical(
                self, _("Database Error"),
                _("The database '{name}' could not be opened:").format(name=country_name) + f"\n{e}")
            self.combo_country.blockSignals(True)
            if self.current_country:
                self.combo_country.setCurrentText(self.current_country)
            self.combo_country.blockSignals(False)
            return

        self.current_db_type = db_type
        self.current_country = country_name
        if self.db_adapter:
            self.db_adapter.close()
        self.db_adapter = new_adapter

        self.undo_stack.clear()
        self.is_dirty = False

        # Opened again at the next start
        if self.config_manager.last_country != country_name:
            self.config_manager.save_config(last_country=country_name)

        for combo in (self.combo_type, self.combo_year):
            combo.blockSignals(True)
            combo.clear()
            combo.blockSignals(False)
        self.reload_filters_and_table()
        self._restore_last_type()
        self.refresh_db_info_views()
        self._update_dirty_state(True)

    # ------------------------------------------------------------------
    # Table
    # ------------------------------------------------------------------
    def _refresh_table(self):
        """Read the records of the database again (opening, import, undo of a delete)."""
        if not self.db_adapter:
            return
        current = self._current_record()
        self.model.set_records(self.db_adapter.get_stamps())
        self._apply_filters(keep_key=current[F_KEY] if current else None)

    def _apply_filters(self, *_args, keep_key=None):
        """Filters of the bar applied to the table (no database access)."""
        if keep_key is None:
            current = self._current_record()
            keep_key = current[F_KEY] if current else None
        self.proxy.set_filters(
            stamp_type=self.combo_type.currentText() if self.combo_type.currentIndex() > 0 else None,
            year=self.combo_year.currentText() if self.combo_year.currentIndex() > 0 else None,
            nbr_text=self.edit_search_nbr.text())
        if not (keep_key and self.select_stamp(keep_key)):
            if self.proxy.rowCount() > 0:
                self.table.selectRow(0)     # first record, or the row * if nothing is shown
            self._on_stamp_selected()

    def _record_at(self, view_row: int):
        """Record shown at a row of the table (after filters and sorting)."""
        index = self.proxy.index(view_row, 0)
        return index.data(RecordRole) if index.isValid() else None

    def _current_record(self):
        if not hasattr(self, "table"):
            return None
        index = self.table.currentIndex()
        return self._record_at(index.row()) if index.isValid() else None

    def _selected_records(self):
        rows = sorted({index.row() for index in self.table.selectionModel().selectedRows()})
        return [rec for rec in (self._record_at(r) for r in rows) if rec]

    def select_stamp(self, key, show_hidden=False) -> bool:
        """Select the record of a key; show_hidden clears the filters if they hide it."""
        rows = self.model.rows_of_key(key)
        if not rows:
            return False
        index = self.proxy.mapFromSource(self.model.index(rows[0], 0))
        if not index.isValid():
            if not show_hidden:
                return False
            for combo in (self.combo_type, self.combo_year):
                combo.blockSignals(True)
                combo.setCurrentIndex(0)
                combo.blockSignals(False)
            self.edit_search_nbr.blockSignals(True)
            self.edit_search_nbr.clear()
            self.edit_search_nbr.blockSignals(False)
            self.proxy.set_filters()
            index = self.proxy.mapFromSource(self.model.index(rows[0], 0))
        self.table.selectRow(index.row())
        self.table.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)
        self._on_stamp_selected()
        return True

    def _clear_record_form(self):
        for widget in (self.edit_nbr, self.edit_sub_nbr, self.edit_year, self.edit_valcolor,
                       self.edit_desc1, self.edit_desc, self.edit_width, self.edit_height,
                       self.edit_sequence, self.edit_ascii_seq):
            widget.clear()
        self.edit_type.setCurrentText("")
        self.img_label.setText(_("No Photo Available"))

    def _on_stamp_selected(self):
        stamp_data = self._current_record()
        if not stamp_data:      # new row *, or no current row: empty form
            self._clear_record_form()
            return

        self.edit_nbr.setText(stamp_data[F_NBR])
        self.edit_sub_nbr.setText(stamp_data[F_SUB_NBR])
        self.edit_year.setText(stamp_data[F_YEAR])
        self.edit_type.setCurrentText(stamp_data[F_TYPE])
        self.edit_valcolor.setText(stamp_data[F_VALCOLOR])
        self.edit_desc1.setPlainText(stamp_data[F_DESC1])
        self.edit_desc.setPlainText(stamp_data[F_DESC])
        self.edit_width.setText(stamp_data[F_WIDTH])
        self.edit_height.setText(stamp_data[F_HEIGHT])
        self.edit_sequence.setText(stamp_data[F_SEQUENCE])
        self.edit_ascii_seq.setText(stamp_data[F_ASCII_SEQ])
        self._load_stamp_image(stamp_data[F_NBR], stamp_data[F_TYPE], stamp_data[F_SUB_NBR])

    def _on_table_cell_edited(self, old_data, field, new_value):
        """A cell was edited in the table: record the change like the form does."""
        if not self.db_adapter:
            return
        new_data = list(old_data)
        new_data[field] = new_value
        new_data = tuple(new_data)
        if field == F_NBR:
            # New number: new sequence, as the Access function GenerateSequence computes it
            new_data = ClipboardPaste.with_sequence(new_data)
        # Deferred: the row is updated by the command, not inside the editor's commit
        def update():
            if self.records_are_valid([new_data]):
                self.undo_stack.push(UpdateStampCommand(self, old_data[F_KEY], old_data, new_data))
        QTimer.singleShot(0, update)

    # ------------------------------------------------------------------
    # New row * : typed value or rows pasted from Excel / Access
    # ------------------------------------------------------------------
    def _remember_type(self, index):
        last_type = self.combo_type.itemText(index) if index > 0 else ""   # "" = All
        if last_type != self.config_manager.last_type:
            self.config_manager.save_config(last_type=last_type)

    def _restore_last_type(self):
        """Type filter of the last session, if this database has that type."""
        index = self.combo_type.findText(self.config_manager.last_type) if self.config_manager.last_type else -1
        if index > 0 and index != self.combo_type.currentIndex():
            self.combo_type.blockSignals(True)
            self.combo_type.setCurrentIndex(index)
            self.combo_type.blockSignals(False)
            self._apply_filters()

    def _paste_defaults(self):
        """Type and country of new rows that do not give them: the type of the
        type filter if one is chosen (the rows stay visible), else the most used one."""
        adapter = self.db_adapter
        filter_type = self.combo_type.currentText() if self.combo_type.currentIndex() > 0 else ""
        return {F_TYPE: filter_type or adapter.most_common_value("type") or "POSTE",
                F_COUNTRY: adapter.default_country()}

    def records_are_valid(self, records, first_row_number=1) -> bool:
        """Check the records against the column types of the database before writing
        anything (Access refuses e.g. an empty or text value in a Number field).
        Shows the problems and returns False if there are some."""
        lines = []
        for number, record in enumerate(records, start=first_row_number):
            for _field, column, value, reason in self.db_adapter.check_record(record):
                lines.append(_("Row {row} (N° {nbr}), column {column}: '{value}' ({reason})").format(
                    row=number, nbr=record[F_NBR], column=column, value=value, reason=reason))
        if not lines:
            return True
        shown = lines[:15]
        if len(lines) > 15:
            shown.append(_("... and {count} other problem(s).").format(count=len(lines) - 15))
        QMessageBox.warning(self, _("Values refused by the database"),
                            _("Nothing was written. Correct these values and try again:") + "\n\n"
                            + "\n".join(shown))
        return False

    def _on_new_row_typed(self, field, value):
        """A value typed in a cell of the row *: a new record with this value."""
        if not self.db_adapter:
            return
        record = ClipboardPaste.build_records(
            [{field: value}], self.db_adapter.get_max_key() + 1, self._paste_defaults())[0]
        # Deferred: the record is added by the command, not inside the editor's commit
        def add():
            if self.records_are_valid([record]):
                self.undo_stack.push(AddStampCommand(self, record, _("Add Stamp Record")))
        QTimer.singleShot(0, add)

    def _paste_known_names(self):
        """Names recognised in a header line: field names and table headers."""
        names = {}
        for column, field in enumerate(COLUMN_FIELDS):
            label = str(self.model.headerData(column, Qt.Orientation.Horizontal) or "").strip().lower()
            if label:
                names[label] = field
        for field, name in enumerate(FIELDS):
            names[name.lower()] = field
        names["key"] = F_KEY
        return names

    def paste_rows(self):
        """Ctrl+V on the row * : the copied rows become new records (one undo step)."""
        if not self.db_adapter or not self.table.hasFocus():
            return
        index = self.table.currentIndex()
        source = self.proxy.mapToSource(index) if index.isValid() else index
        if not source.isValid() or not self.model.is_new_row(source.row()):
            self.statusBar().showMessage(
                _("To add the copied rows, select the row * at the end of the table, then paste."), 8000)
            return

        rows = ClipboardPaste.parse_clipboard_text(QApplication.clipboard().text())
        values, ignored = ClipboardPaste.rows_to_field_values(
            rows, COLUMN_FIELDS, index.column(), self._paste_known_names())
        if not values:
            self.statusBar().showMessage(_("The clipboard holds no cells to paste."), 8000)
            return

        records = ClipboardPaste.build_records(
            values, self.db_adapter.get_max_key() + 1, self._paste_defaults())
        if not self.records_are_valid(records):
            return

        # Rows already in the catalogue (same number, type and sub-number)
        duplicates = self._pasted_duplicates(records)
        if duplicates:
            choice = self._ask_duplicates(records, duplicates)
            if choice is None:
                return
            if choice == "skip":
                values = [v for i, v in enumerate(values) if i not in duplicates]
                if not values:
                    self.statusBar().showMessage(_("Nothing pasted: every row is already in the catalogue."), 8000)
                    return
                records = ClipboardPaste.build_records(
                    values, self.db_adapter.get_max_key() + 1, self._paste_defaults())
        from UndoCommands import ImportStampsCommand
        self.undo_stack.push(ImportStampsCommand(self, records, [], _("Paste")))
        self.select_stamp(records[0][F_KEY], show_hidden=True)
        message = _("{count} record(s) added (Ctrl+Z to cancel).").format(count=len(records))
        if ignored:
            message += " " + _("{count} cell(s) outside the table columns ignored.").format(count=ignored)
        self.statusBar().showMessage(message, 10000)

    @staticmethod
    def _identity(record):
        return tuple(record[f].strip().casefold() for f in (F_NBR, F_TYPE, F_SUB_NBR))

    def _pasted_duplicates(self, records):
        """Indexes of the pasted records whose number, type and sub-number are already
        in the catalogue or in an earlier pasted row (rows without number are not checked)."""
        seen = {self._identity(r) for r in self.model.records() if r[F_NBR].strip()}
        duplicates = set()
        for index, record in enumerate(records):
            if not record[F_NBR].strip():
                continue
            identity = self._identity(record)
            if identity in seen:
                duplicates.add(index)
            seen.add(identity)
        return duplicates

    def _ask_duplicates(self, records, duplicates):
        """'add', 'skip' or None (cancel)."""
        lines = []
        for index in sorted(duplicates)[:10]:
            record = records[index]
            label = " ".join(p for p in (record[F_NBR], record[F_SUB_NBR]) if p)
            lines.append(_("Row {row}: N° {nbr} ({type})").format(row=index + 1, nbr=label, type=record[F_TYPE]))
        if len(duplicates) > 10:
            lines.append(_("... and {count} other row(s).").format(count=len(duplicates) - 10))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(_("Paste"))
        box.setText(_("{count} pasted row(s) have the same number, type and sub-number as a record "
                      "already in the catalogue:").format(count=len(duplicates)))
        box.setInformativeText("\n".join(lines))
        btn_add = box.addButton(_("Add them anyway"), QMessageBox.ButtonRole.AcceptRole)
        btn_skip = box.addButton(_("Skip these rows"), QMessageBox.ButtonRole.ActionRole)
        btn_cancel = box.addButton(_("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_skip)
        box.setEscapeButton(btn_cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_add:
            return "add"
        if clicked is btn_skip:
            return "skip"
        return None

    def refresh_filter_lists(self):
        """Type and year lists after a change (a new type or year may appear or disappear).
        The table itself is not read again."""
        if not self.db_adapter:
            return
        current_type, current_year = self.combo_type.currentText(), self.combo_year.currentText()
        type_all, year_all = self.combo_type.currentIndex() <= 0, self.combo_year.currentIndex() <= 0
        types = self.db_adapter.load_types()
        for combo, values, text, is_all in ((self.combo_type, types, current_type, type_all),
                                            (self.combo_year, self.db_adapter.load_years(), current_year, year_all)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(_("All"))
            combo.addItems(values)
            index = 0 if is_all else combo.findText(text)
            combo.setCurrentIndex(max(index, 0))     # a value that no longer exists: "All"
            combo.blockSignals(False)
        self.edit_type.blockSignals(True)
        current_edit_type = self.edit_type.currentText()
        self.edit_type.clear()
        self.edit_type.addItems(types)
        self.edit_type.setCurrentText(current_edit_type)
        self.edit_type.blockSignals(False)
        self._apply_filters()

    def reload_filters_and_table(self):
        """Refresh the type/year filters (an import may add new ones) and the table."""
        if not self.db_adapter:
            return
        current = self._current_record()
        self.model.set_records(self.db_adapter.get_stamps())
        self.refresh_filter_lists()
        if current:
            self.select_stamp(current[F_KEY])

    def _on_apply_record_edit(self):
        old_stamp_data = self._current_record()
        if not old_stamp_data or not self.db_adapter:
            return

        new_stamp_data = list(old_stamp_data)     # country, Serie... are kept
        for field, value in ((F_NBR, self.edit_nbr.text()), (F_YEAR, self.edit_year.text()),
                             (F_TYPE, self.edit_type.currentText()), (F_VALCOLOR, self.edit_valcolor.text()),
                             (F_DESC1, self.edit_desc1.toPlainText()), (F_DESC, self.edit_desc.toPlainText()),
                             (F_WIDTH, self.edit_width.text()), (F_HEIGHT, self.edit_height.text()),
                             (F_SEQUENCE, self.edit_sequence.text()), (F_ASCII_SEQ, self.edit_ascii_seq.text()),
                             (F_SUB_NBR, self.edit_sub_nbr.text())):
            new_stamp_data[field] = value.strip()
        new_stamp_data = tuple(new_stamp_data)
        if new_stamp_data[F_NBR] != old_stamp_data[F_NBR]:
            # New number: new sequence, as the Access function GenerateSequence computes it
            new_stamp_data = ClipboardPaste.with_sequence(new_stamp_data)
        if new_stamp_data != old_stamp_data and self.records_are_valid([new_stamp_data]):
            self.undo_stack.push(UpdateStampCommand(self, old_stamp_data[F_KEY], old_stamp_data, new_stamp_data))

    def _new_record(self):
        """New record: copy of the series of the selected stamp, with the next number;
        its sequence is computed from the number (Access function GenerateSequence)."""
        adapter = self.db_adapter
        record = [""] * len(FIELDS)
        record[F_KEY] = str(adapter.get_max_key() + 1)
        base = self._current_record()
        if base:
            for field in (F_YEAR, F_TYPE, F_DESC1, F_WIDTH, F_HEIGHT, F_COUNTRY, F_SERIE):
                record[field] = base[field]
        else:
            record[F_TYPE] = adapter.most_common_value("type") or "POSTE"
            record[F_COUNTRY] = adapter.default_country()
            record[F_DESC] = _("New Stamp Description")
        # Next catalogue number of the same type
        numbers = [int(rec[F_NBR]) for rec in self.model.records()
                   if rec[F_TYPE] == record[F_TYPE] and rec[F_NBR].strip().isdigit()]
        record[F_NBR] = str(max(numbers) + 1) if numbers else "1"
        return ClipboardPaste.with_sequence(record)

    def _on_add_stamp_record(self):
        if not self.db_adapter:
            return
        record = self._new_record()
        if self.records_are_valid([record]):
            self.undo_stack.push(AddStampCommand(self, record))

    def _on_delete_stamp_record(self):
        if not self.db_adapter:
            return

        stamps_to_delete = self._selected_records()
        count = len(stamps_to_delete)
        if count == 0:
            return

        msg = _("Are you sure you want to delete 1 selected stamp record?") if count == 1 else _("Are you sure you want to delete {count} selected stamp records?").format(count=count)
        reply = QMessageBox.question(self, _("Confirm Delete"), msg, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            cmd = DeleteStampsCommand(self, stamps_to_delete)
            self.undo_stack.push(cmd)

    def apply_stamp_data(self, key, stamp_data):
        """Write a record (update or undo of an update): only its row is refreshed."""
        if not self.db_adapter:
            return
        self.db_adapter.update_record(stamp_data)
        self.model.update_record(stamp_data)
        self.refresh_filter_lists()
        self.select_stamp(key)   # keep the edited record selected (if the filters show it)

    @staticmethod
    def _base_title():
        return _("StampDatabase - Stamp Catalogue Administrator")

    def _update_dirty_state(self, is_clean):
        self.is_dirty = not is_clean
        if hasattr(self, "tabs"):
            self._update_titles()
        else:
            self.setWindowTitle(self._base_title())

    def save_changes(self) -> bool:
        """Write the pending changes. The first save of a database in a session
        first keeps a copy of its previous version in Databases/Backup.
        Returns False if nothing could be written (the changes stay pending)."""
        if not (self.db_adapter and self.is_dirty):
            return True
        backup_note = ""
        path = str(self.db_adapter.path)
        if path not in self._backed_up:
            try:
                target = self.db_adapter.backup()
                self._backed_up.add(path)
                backup_note = "\n\n" + _("Copy of the previous version: {name}").format(
                    name=f"Backup/{target.name}")
            except Exception as e:  # noqa: BLE001 - disk full, locked file...
                reply = QMessageBox.question(
                    self, _("Backup"),
                    _("The backup copy of the database could not be made:") + f"\n{e}\n\n"
                    + _("Save the changes anyway?"),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if reply != QMessageBox.StandardButton.Yes:
                    return False
        try:
            self.db_adapter.commit()
        except Exception as e:  # noqa: BLE001 - Access file locked, read-only file...
            QMessageBox.critical(
                self, _("Save Error"),
                _("The changes could not be saved:") + f"\n{e}\n\n"
                + _("They are still pending: close the other programs using this database, then save again."))
            return False
        self.undo_stack.setClean()
        QMessageBox.information(self, _("Saved"), _("Database changes saved successfully.") + backup_note)
        return True

    def _check_unsaved_changes(self) -> bool:
        if self.is_dirty:
            reply = QMessageBox.question(
                self, _("Unsaved Changes"),
                _("You have unsaved database changes. Do you want to save them now?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel
            )
            if reply == QMessageBox.StandardButton.Yes:
                return self.save_changes()      # not saved: stay on this database
            elif reply == QMessageBox.StandardButton.Cancel:
                return False
        return True

    def getPhotoName(self, stampNumber, stampType, stampSubNbr):
        """Picture file name of a stamp (shared rule, see PhotoNames.py)."""
        return photo_name(stampNumber, stampType, stampSubNbr)

    def _find_file_case_insensitive(self, folder_path: Path, filename: str) -> Path:
        if not folder_path.is_dir():
            return None
        exact_path = folder_path / filename
        if exact_path.exists():
            return exact_path
        target_lower = filename.lower()
        for item in folder_path.iterdir():
            if item.is_file() and item.name.lower() == target_lower:
                return item
        return None

    def _load_stamp_image(self, stamp_nbr, stamp_type, stamp_sub_nbr=""):
        rel_filename = self.getPhotoName(stamp_nbr, stamp_type, stamp_sub_nbr)
        # Photos/<country>, then Photos/<original> for a translated database (France_en -> France)
        found_path = find_photo(self.base_dir / "Photos", self.current_country, rel_filename)
        if found_path:
            pixmap = QPixmap(str(found_path))
            if not pixmap.isNull():
                scaled_pixmap = pixmap.scaledToWidth(200) if pixmap.width() > pixmap.height() else pixmap.scaledToHeight(200)
                self.img_label.setPixmap(scaled_pixmap)
                return
        self.img_label.setText(_("No Photo Available"))

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------
    def _on_tab_dirty(self, _dirty):
        self._update_titles()

    def _show_status(self, text):
        self.statusBar().showMessage(text, 10000)

    def _master_tabs(self):
        return (self.glossary_tab, self.pochettes_tab)

    def _current_master_tab(self):
        widget = self.tabs.currentWidget() if hasattr(self, "tabs") else None
        return widget if widget in self._master_tabs() else None

    def _on_tab_changed(self, _index=None):
        if not hasattr(self, "act_convert_access"):     # tabs built before the menus
            return
        tab = self._current_master_tab()
        self.undo_group.setActiveStack(tab.undo_stack if tab else self.undo_stack)
        on_stamps = tab is None
        # Actions of the stamp catalogue only
        for act in (self.act_convert_access, self.act_convert_format, self.act_db_info, self.act_recalc_seq,
                    self.act_translate_db,
                    self.act_sync_translation):
            act.setEnabled(on_stamps)
        self.act_create_db.setEnabled(on_stamps and self.current_db_type == "sqlite")
        # Import / export: stamps, or the glossary; nothing for the mount boxes
        for act in (self.act_import_csv, self.act_import_xlsx, self.act_export_csv, self.act_export_xlsx):
            act.setEnabled(tab is not self.pochettes_tab)
        self._update_titles()

    def _update_titles(self):
        """'*' on the tabs with unsaved changes, and in the title for the active one."""
        if not hasattr(self, "tabs"):
            return
        labels = ((self.tabs.widget(0), _("Stamps"), self.is_dirty),
                  (getattr(self, "info_tab", None), _("Database Information"), self.is_dirty),   # same database
                  (self.glossary_tab, _("Glossary"), self.glossary_tab.is_dirty),
                  (self.pochettes_tab, _("Mount Boxes"), self.pochettes_tab.is_dirty))
        for widget, label, dirty in labels:
            index = self.tabs.indexOf(widget) if widget is not None else -1
            if index >= 0:
                self.tabs.setTabText(index, f"{label} *" if dirty else label)
        tab = self._current_master_tab()
        if tab is None:
            subject, dirty = self.current_country or "", self.is_dirty
        else:
            subject, dirty = self.tabs.tabText(self.tabs.currentIndex()).rstrip(" *"), tab.is_dirty
        prefix = "*" if dirty else ""
        self.setWindowTitle(f"{prefix}{self._base_title()}" + (f" - {subject}" if subject else ""))

    def save_current(self):
        """File > Save: the changes of the active tab."""
        tab = self._current_master_tab()
        return tab.save() if tab else self.save_changes()

    def _paste_rows_current(self):
        tab = self._current_master_tab()
        if tab is None:
            self.paste_rows()
        elif tab.view.hasFocus():
            tab.paste()

    def _delete_rows_current(self):
        tab = self._current_master_tab()
        if tab is None:
            self._on_delete_stamp_record()
        else:
            tab.delete_selected()

    def _select_all(self):
        tab = self._current_master_tab()
        (tab.view if tab else self.table).selectAll()

    def _open_master(self):
        """Open the master database of the current type for the Glossary and Mount boxes tabs.
        A glossary of the first version (column english) is converted after confirmation."""
        if self.master is not None:
            self.master.close()
            self.master = None
        try:
            master = MasterDatabase(self.db_dir, self.current_db_type)
        except Exception as e:  # noqa: BLE001 - missing master.mdb, driver...
            text = _("The master database could not be opened:") + f" {e}"
            self.glossary_tab.set_master(None, message=text)
            self.pochettes_tab.set_master(None, message=text)
            self._update_titles()
            return
        self.master = master
        self.pochettes_tab.set_master(master)
        try:
            state = master.glossary_state()
        except Exception as e:  # noqa: BLE001 - unexpected columns
            self.glossary_tab.set_master(None, message=str(e))
            self._update_titles()
            return
        if state == "old":
            reply = QMessageBox.question(
                self, _("Glossary"),
                _("The table glossary of the master database has the first layout (column english). "
                  "It must be converted: the column english becomes translation, with the language 'en'. "
                  "A copy of the database is made first. Convert it now?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                self.glossary_tab.set_master(None, message=_("The glossary is not available until the table is converted."))
                self._update_titles()
                return
            try:
                target = master.backup()
                self._backed_up.add(str(master.path))
                master.migrate_glossary()
            except Exception as e:  # noqa: BLE001
                QMessageBox.critical(self, _("Glossary"), _("The table could not be converted:") + f"\n{e}")
                self.glossary_tab.set_master(None, message=str(e))
                self._update_titles()
                return
            self.statusBar().showMessage(
                _("Glossary converted. Copy of the previous version: {name}").format(name=f"Backup/{target.name}"), 15000)
        if state == "missing":
            self.glossary_tab.set_master(master, table_missing=True, message=_(
                "The master database has no glossary yet: it is created at the first save. "
                "Use Import... to load the Excel glossary."))
        else:
            self.glossary_tab.set_master(master)
        self._update_titles()

    def reload_master(self) -> bool:
        """New database type: the master database changes (pending changes first)."""
        if not self._check_master_unsaved():
            return False
        self._open_master()
        return True

    def _check_master_unsaved(self) -> bool:
        for tab in (self.glossary_tab, self.pochettes_tab):
            if not tab.is_dirty:
                continue
            index = self.tabs.indexOf(tab)
            self.tabs.setCurrentIndex(index)
            reply = QMessageBox.question(
                self, _("Unsaved Changes"),
                _("The tab {name} has unsaved changes. Do you want to save them now?").format(
                    name=self.tabs.tabText(index).rstrip(" *")),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel)
            if reply == QMessageBox.StandardButton.Cancel:
                return False
            if reply == QMessageBox.StandardButton.Yes and not tab.save():
                return False
        return True

    def import_csv(self):
        if self._current_master_tab() is self.glossary_tab:
            return self.glossary_tab.import_file()
        ImportExport.import_csv(self)

    def export_csv(self):
        if self._current_master_tab() is self.glossary_tab:
            return self.glossary_tab.export_file()
        ImportExport.export_csv(self)

    def import_xlsx(self):
        if self._current_master_tab() is self.glossary_tab:
            return self.glossary_tab.import_file()
        ImportExport.import_xlsx(self)

    def export_xlsx(self):
        if self._current_master_tab() is self.glossary_tab:
            return self.glossary_tab.export_file()
        ImportExport.export_xlsx(self)

    def translate_database(self):
        """Tools > Translate the Current Database: glossary + DeepL, into '<database>_<language>'."""
        TranslateDatabase.translate_current_database(self)

    # ------------------------------------------------------------------ packages
    def open_packages(self):
        """File > Database Packages: download and install databases and photos."""
        from PackagesDialog import PackagesDialog
        PackagesDialog(self).exec()

    def create_package(self):
        """Tools > Create a Package: zip + index.json for the web site."""
        from CreatePackageDialog import CreatePackageDialog
        CreatePackageDialog(self).exec()

    def release_database_for_package(self, country) -> bool:
        """A package is about to replace the database of 'country': if it is the one
        open here, its changes are saved first (or the user cancels), then it is
        closed (Windows cannot replace an open file). Reopened by packages_installed."""
        if (self.db_adapter is None or self.current_db_type != "sqlite"
                or (self.current_country or "").lower() != country.lower()):
            return True
        if not self._check_unsaved_changes():
            return False
        self.db_adapter.close()
        self.db_adapter = None
        self.undo_stack.clear()
        self._closed_for_package = True
        return True

    def packages_installed(self, countries):
        """After installing packages: new countries in the list; the database closed
        for a replacement is opened again (with its new name, France for france)."""
        if getattr(self, "_closed_for_package", False):
            self._closed_for_package = False
            current = (self.current_country or "").lower()
            select = next((c for c in countries if c.lower() == current), self.current_country)
            self._load_country_list(select=select)
        else:
            self.refresh_country_list()

    def refresh_country_list(self):
        """New database file (translation...): the list is filled again, the open database stays."""
        self.available_countries = self._detect_available_countries()
        self.combo_country.blockSignals(True)
        self.combo_country.clear()
        self.combo_country.addItems(self.available_countries)
        if self.current_country:
            self.combo_country.setCurrentText(self.current_country)
        self.combo_country.blockSignals(False)

    def update_language_label(self):
        """Language of the open database (db_info.Language), shown next to the country."""
        if not hasattr(self, "lbl_db_language"):
            return
        code = ""
        if self.db_adapter:
            try:
                info, _missing = self.db_adapter.get_db_info()
                code = str(info.get("Language") or "").strip()
            except Exception:  # noqa: BLE001
                code = ""
        self.lbl_db_language.setText(TranslateDatabase.language_label(code) if code else _("not set"))

    def recalculate_sequences(self):
        """Sequence and ascii_seq of every record computed again from its number,
        as the Access function GenerateSequence does. One undoable step."""
        if not self.db_adapter:
            return
        updates = []
        for record in self.model.records():
            new = ClipboardPaste.with_sequence(record)
            if new != record:
                updates.append((record, new))
        if not updates:
            QMessageBox.information(self, _("Recalculate All Sequences"),
                                    _("All the sequences already match the catalogue numbers."))
            return
        reply = QMessageBox.question(
            self, _("Recalculate All Sequences"),
            _("{count} record(s) will get the sequence computed from their number "
              "(as the Access function GenerateSequence). Continue?").format(count=len(updates))
            + "\n" + _("Ctrl+Z cancels it; nothing is written before you save."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return

        # Sequences that the database cannot hold (e.g. digits of '123-124-125-126' put
        # together, too large for a Long Integer column): these records are left as they are
        refused = []
        for old, new in updates:
            for _field, column, value, reason in self.db_adapter.check_record(new):
                refused.append((old, _("N° {nbr}, column {column}: '{value}' ({reason})").format(
                    nbr=old[F_NBR], column=column, value=value, reason=reason)))
        if refused:
            refused_keys = {old[F_KEY] for old, _line in refused}
            updates = [(old, new) for old, new in updates if old[F_KEY] not in refused_keys]
            lines = [line for _old, line in refused[:15]]
            if len(refused) > 15:
                lines.append(_("... and {count} other problem(s).").format(count=len(refused) - 15))
            text = (_("These records cannot get the computed sequence and are left unchanged:")
                    + "\n\n" + "\n".join(lines))
            if not updates:
                QMessageBox.warning(self, _("Recalculate All Sequences"), text)
                return
            reply = QMessageBox.question(
                self, _("Recalculate All Sequences"),
                text + "\n\n" + _("Recalculate the {count} other record(s)?").format(count=len(updates)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return

        from UndoCommands import ImportStampsCommand
        self.undo_stack.push(ImportStampsCommand(self, [], updates, _("Recalculate All Sequences")))
        self.statusBar().showMessage(
            _("{count} sequence(s) recalculated (Ctrl+Z to cancel).").format(count=len(updates)), 10000)

    def retranslate_ui(self):
        """Rebuild the window in the current language, without closing the database:
        the open country, the pending (unsaved) changes, the undo history, the
        filters and the selected record are kept."""
        type_index, type_text = self.combo_type.currentIndex(), self.combo_type.currentText()
        year_index, year_text = self.combo_year.currentIndex(), self.combo_year.currentText()
        search_text = self.edit_search_nbr.text()
        selected = self._current_record()
        records = self.model.records()     # the new table shows the same records
        old_models = (self.model, self.proxy)
        widths = [self.table.columnWidth(c) for c in range(self.model.columnCount())]

        self.menuBar().clear()
        for toolbar in self.findChildren(QToolBar):
            self.removeToolBar(toolbar)
            toolbar.deleteLater()
        old_central = self.centralWidget()
        current_tab = self.tabs.currentIndex()
        for tab in self._master_tabs():          # kept: their data and undo history survive
            self.tabs.removeTab(self.tabs.indexOf(tab))
            tab.setParent(None)
        self._init_ui()
        self._init_menubar()
        self._init_toolbar()
        if old_central is not None:
            old_central.deleteLater()
        for old in old_models:
            old.deleteLater()
        for column, width in enumerate(widths):
            self.table.setColumnWidth(column, width)

        self.combo_country.blockSignals(True)
        self.combo_country.addItems(self.available_countries)
        if self.current_country:
            self.combo_country.setCurrentText(self.current_country)
        self.combo_country.blockSignals(False)
        self.act_create_db.setEnabled(self.current_db_type == "sqlite")

        if self.db_adapter:
            self.model.set_records(records)
            self.refresh_filter_lists()
            for combo, index, text in ((self.combo_type, type_index, type_text),
                                       (self.combo_year, year_index, year_text)):
                combo.blockSignals(True)
                if index <= 0:
                    combo.setCurrentIndex(0)         # "All", in the new language
                else:
                    combo.setCurrentText(text)
                combo.blockSignals(False)
            self.edit_search_nbr.blockSignals(True)
            self.edit_search_nbr.setText(search_text)
            self.edit_search_nbr.blockSignals(False)
            self._apply_filters(keep_key=selected[F_KEY] if selected else None)
        for tab in self._master_tabs():
            tab.retranslate()
        self.refresh_db_info_views()
        self.tabs.setCurrentIndex(current_tab)
        self._on_tab_changed()
        self._update_dirty_state(self.undo_stack.isClean())

    def open_config(self):
        StampDatabaseConfig.open_config(self)

    def open_manual(self):
        doc_dir = self.base_dir / "Help"
        manual_filename = "StampDatabase Manuel utilisateur.pdf" if get_language() == "fr" else "StampDatabase User Manual.pdf"
        manual_path = doc_dir / manual_filename
        if manual_path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(manual_path)))
        else:
            QMessageBox.warning(self, _("Manual Error"), _("User manual file not found."))

    def open_about(self):
        dialog = SDAboutDlg(self)
        dialog.exec()

    def closeEvent(self, event):
        if self._check_unsaved_changes() and self._check_master_unsaved():
            self._save_column_widths()      # same widths at the next start
            for tab in self._master_tabs():
                tab.remember_filters()
            if self.db_adapter:
                self.db_adapter.close()
            if self.master is not None:
                self.master.close()
            event.accept()
        else:
            event.ignore()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    # Unexpected errors: message + log (…/StampDatabase/error.log) instead of closing
    from StampOfficeCommon import ErrorHandler
    ErrorHandler.install("StampDatabase", get_locale_dir(), get_language)
    import SDAppLanguage
    SDAppLanguage.install_qt_translator()   # OK, Cancel, Yes, No in the interface language
    window = MainWindow()
    ErrorHandler.set_window(window)
    window.show()
    sys.exit(app.exec())