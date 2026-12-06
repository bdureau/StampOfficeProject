"""
StampCatalogue Application
--------------------------
Main application window, menus, toolbar, actions, and user interface.

Every visible text is set in retranslate_ui(): it runs when the window is
built and again after each change of language (SCAppLanguage.set_language),
so the whole interface switches language immediately, without restarting.

Author: Boris du Reau
Date: 2026-10-31 (corrections 2026-12-06)
"""

# Modules shared by the suite (StampOfficeCommon, in the parent folder of this program)
import os as _os
import sys as _sys
_SUITE_DIR = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _SUITE_DIR not in _sys.path:
    _sys.path.insert(0, _SUITE_DIR)

import sys
import os
import sqlite3
import subprocess
from datetime import date
from pathlib import Path

from PyQt6 import QtGui
from PyQt6.QtCore import Qt, QTimer, QUrl, QItemSelectionModel
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QComboBox, QLabel, QTableWidget, QTableWidgetItem, QPushButton,
    QHeaderView, QLineEdit, QSpinBox, QDoubleSpinBox, QMessageBox,
    QFileDialog, QGroupBox, QFormLayout, QTextEdit, QSplitter,
    QDialog, QToolBar, QInputDialog, QMenu, QAbstractItemView
)
from PyQt6.QtGui import (QPixmap, QIcon, QAction, QActionGroup, QDesktopServices, QKeySequence,
                         QUndoStack, QUndoCommand)

# Internal module imports
import SCAppLanguage
from SCAppLanguage import _, get_language
from StampOfficeCommon.SuiteIcons import suite_icon, TOOLBAR_SIZE
from StampOfficeCommon import CatalogueSync
from SCAppPaths import get_app_dir, get_config_path
from SCAboutDlg import SCAboutDlg
from SCConfig import ConfigManager
from SCCollectionFiles import (get_collection_path, get_backup_dir, daily_backup, list_backups,
                               is_collection_file, restore_backup)
from SCDatabase import (CollectionManagerDB, CountryCatalogueDB, STATUS_LABELS, CONDITION_LABELS,
                        access_available, catalogue_extensions, natural_key, has_sub_number,
                        STATUS_NOT_OWNED, STATUS_OWNED, STATUS_WANTED, STATUS_ORDERED, STATUS_MISSING,
                        status_label)
from SCDialogs import ConfigurationDialog, CreateCollectionDialog
from SCUtils import get_photo_name, find_file_case_insensitive, export_mancolist_to_excel, export_mancolist_to_pdf
from SCStats import compute_statistics, StatisticsDialog


# Columns of the catalogue table
COL_NBR, COL_SUB, COL_YEAR, COL_TYPE, COL_VALCOLOR, COL_DESC1, COL_DESC, COL_STATUS = range(8)
COLUMN_TITLES = ("Yvert N°", "Sub-N°", "Year", "Type", "Value / Color", "Description 1", "Description", "Status")

RANK_ROLE = Qt.ItemDataRole.UserRole          # index of the record in MainWindow.stamps (column 0)

# Status filter: (code, message id); "missing" = every stamp that is not owned
STATUS_FILTERS = [
    (None, "All"),
    (STATUS_OWNED, "Owned"),
    (STATUS_MISSING, "Missing"),
    (STATUS_WANTED, "Manco (Wanted)"),
    (STATUS_ORDERED, "Ordered"),
]
STATUS_ORDER = {STATUS_OWNED: 0, STATUS_ORDERED: 1, STATUS_WANTED: 2, STATUS_NOT_OWNED: 3}


class ChangeItemsCommand(QUndoCommand):
    """Change of one or several stamps of a collection (Save, Mark as...).
    before / after: {record key: (number, item or None)}."""

    def __init__(self, window, collection_id, before: dict, after: dict, text: str):
        super().__init__(text)
        self.window = window
        self.collection_id = collection_id
        self.before = before
        self.after = after

    def redo(self):
        self.window._apply_items(self.collection_id, self.after)

    def undo(self):
        self.window._apply_items(self.collection_id, self.before)


class MainWindow(QMainWindow):
    """Main Application Window for StampCatalogue."""

    def __init__(self):
        super().__init__()
        self.resize(1200, 750)

        self.base_dir = get_app_dir()
        self.db_dir = self.base_dir / "Databases"
        self.icons_dir = self.base_dir / "Images"

        icon_path = self.icons_dir / "StampCatalogue.png"
        if icon_path.exists():
            self.setWindowIcon(QtGui.QIcon(str(icon_path)))
        else:
            self.setWindowIcon(QtGui.QIcon('StampCatalogue.png'))

        # Load Configuration
        self.config_manager = ConfigManager(get_config_path())

        # Catalogues: SQLite, or Microsoft Access when chosen in the settings
        self.db_type = self.config_manager.get_db_type()
        if self.db_type == "access" and not access_available():
            self.db_type = "sqlite"
            QTimer.singleShot(0, self._warn_access_unavailable)

        # Personal collection: user folder (moved from Databases once), daily backup
        self.collection_path = get_collection_path(self.db_dir)
        self.central_db = CollectionManagerDB(self.collection_path, self.db_dir, self.db_type)
        try:
            daily_backup(self.central_db)
        except (OSError, sqlite3.Error):
            pass
        self.country_db = None

        self.current_collection_id = None
        self.current_country = None
        self.selected_nbr = None
        self.selected_key = None
        self.has_photo = False
        self.currency = self.config_manager.get_currency()

        # Records shown in the table, saved items of the collection
        self.stamps = []
        self.user_items = {}
        # Stamps the form refers to: [(key, nbr)] (several when a selection is edited)
        self.form_targets = []
        self.form_dirty = False
        self._loading_form = False
        self._previous_selection = []

        # Undo / Redo of the changes made to the collection (Ctrl+Z / Ctrl+Y)
        self.undo_stack = QUndoStack(self)

        # Search: the table is refreshed when the typing pauses
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(250)
        self.search_timer.timeout.connect(self._refresh_table)

        self.available_countries = self._detect_available_countries()

        self._create_actions()
        self._create_menu_and_toolbar()
        self._init_ui()
        self.retranslate_ui()
        self._load_collections()

        # Re-apply every text when the language changes
        SCAppLanguage.add_language_listener(self.retranslate_ui)

        # .db and .mdb versions of a country that differ: said once the window is shown
        QTimer.singleShot(600, lambda: CatalogueSync.warn_at_start(self, self.db_dir, _))

    def _detect_available_countries(self):
        """Detect country database files in the Databases folder."""
        if not self.db_dir.exists():
            return []
        extensions = catalogue_extensions(getattr(self, "db_type", "sqlite"))
        return sorted({f.stem for f in self.db_dir.iterdir()
                       if f.suffix.lower() in extensions and f.stem.lower() not in ("master", "collections")})

    def _warn_access_unavailable(self):
        QMessageBox.warning(self, _("Database Type"),
                            _("Microsoft Access databases cannot be opened on this computer "
                              "(pyodbc or the Access ODBC driver is missing). SQLite is used."))

    # ------------------------------------------------------------------ building the window
    def _icon(self, name: str) -> QIcon:
        """Icon of the StampOffice set (Images/icons)."""
        return suite_icon(name, self.icons_dir)

    def _create_actions(self):
        """Create shared QActions for menus and toolbars (texts: see retranslate_ui)."""
        def action(icon, slot, shortcut=None):
            act = QAction(self._icon(icon), "", self)
            if shortcut is not None:
                act.setShortcut(QKeySequence(shortcut))
            act.triggered.connect(slot)
            return act

        # File
        self.action_new_coll = action("collection_new", self._create_collection, QKeySequence.StandardKey.New)
        self.action_del_coll = action("collection_delete", self._delete_collection)
        self.action_rename_coll = action("stamp_edit", self._rename_collection, "F2")
        self.action_backup = action("backup", self._backup_collection)
        self.action_restore = action("restore", self._restore_collection)
        self.action_backup_dir = action("backup_folder",
                                        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(get_backup_dir()))))
        self.action_exit = action("quit", self.close, "Ctrl+Q")
        # Edit: undo / redo of the changes of the collection
        # (own actions, so that their texts follow a change of language)
        self.action_undo = action("undo", self._undo, QKeySequence.StandardKey.Undo)
        self.action_redo = action("redo", self._redo)
        self.action_redo.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence(QKeySequence.StandardKey.Redo)])
        self.action_undo.setEnabled(False)
        self.action_redo.setEnabled(False)
        self.undo_stack.indexChanged.connect(self._update_undo_texts)
        self.action_select_all = action("select_all", self._select_all, QKeySequence.StandardKey.SelectAll)
        # Tools
        self.action_stats = action("stats", self._show_statistics)
        self.action_export_mancolist = action("mancolist_xlsx", self._export_mancolist)
        self.action_export_pdf = action("mancolist_pdf", self._export_mancolist_pdf)
        # Configuration, Help
        self.action_config = action("settings", self._open_settings)
        self.action_manual = action("manual", self._open_manual, QKeySequence.StandardKey.HelpContents)
        self.action_about = action("about", self._show_about)
        # Configuration > Language: French / English, saved and applied at once
        self.language_group = QActionGroup(self)
        self.language_group.setExclusive(True)
        self.language_actions = {}
        for code, label in (("fr", "Français"), ("en", "English")):
            act = QAction(label, self, checkable=True)
            act.setChecked(code == get_language())
            act.triggered.connect(lambda _checked=False, c=code: self._set_language(c))
            self.language_group.addAction(act)
            self.language_actions[code] = act

    def _set_language(self, lang: str):
        """Language chosen in the Configuration menu."""
        self.config_manager.set_settings(lang, self.config_manager.get_db_type())
        if lang != get_language():
            SCAppLanguage.set_language(lang)

    def _create_menu_and_toolbar(self):
        """Menus in the order shared by the suite (File, Tools, Configuration, Help)
        and one toolbar per menu, as in Stamp Album."""
        menu_bar = self.menuBar()

        def fill(target, actions):
            for act in actions:
                target.addSeparator() if act is None else target.addAction(act)

        self.collection_menu = menu_bar.addMenu("")      # File
        fill(self.collection_menu, [self.action_new_coll, self.action_rename_coll, self.action_del_coll, None,
                                    self.action_backup, self.action_restore, self.action_backup_dir, None,
                                    self.action_exit])
        self.edit_menu = menu_bar.addMenu("")
        fill(self.edit_menu, [self.action_undo, self.action_redo, None, self.action_select_all])
        # Edit > Mark the Selection as: Owned, Manco (Wanted), Ordered, Not Owned
        self.mark_menu = self.edit_menu.addMenu("")
        self.mark_actions = {}
        for code, _msgid in STATUS_LABELS:
            act = QAction("", self)
            act.triggered.connect(lambda _checked=False, c=code: self._mark_selection(c))
            self.mark_menu.addAction(act)
            self.mark_actions[code] = act
        self.tools_menu = menu_bar.addMenu("")
        fill(self.tools_menu, [self.action_stats, None, self.action_export_mancolist, self.action_export_pdf])
        self.config_menu = menu_bar.addMenu("")
        self.config_menu.addAction(self.action_config)
        self.language_menu = self.config_menu.addMenu(self._icon("language"), "")
        for code in ("fr", "en"):
            self.language_menu.addAction(self.language_actions[code])
        self.help_menu = menu_bar.addMenu("")
        fill(self.help_menu, [self.action_manual, None, self.action_about])

        self.toolbars = {}
        for key, actions in (
                ("file", [self.action_new_coll, self.action_del_coll, None, self.action_backup, self.action_restore,
                          None, self.action_exit]),
                ("edit", [self.action_undo, self.action_redo]),
                ("tools", [self.action_stats, self.action_export_mancolist, self.action_export_pdf]),
                ("help", [self.action_config, self.action_manual, self.action_about])):
            bar = QToolBar(self)
            bar.setObjectName(f"{key}ToolBar")
            bar.setIconSize(TOOLBAR_SIZE)
            bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            fill(bar, actions)
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
            self.toolbars[key] = bar
        self.toolbar = self.toolbars["file"]

    def _init_ui(self):
        """Initialize main layout and child widgets (texts: see retranslate_ui)."""
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        main_layout = QVBoxLayout(main_widget)

        # Labels whose text is set in retranslate_ui: {QLabel: message id}
        self.labels = {}

        def label(msgid):
            lbl = QLabel()
            self.labels[lbl] = msgid
            return lbl

        # Collection Selection Header
        self.coll_box = QGroupBox()
        coll_layout = QHBoxLayout()

        coll_layout.addWidget(label("Active Collection:"))
        self.combo_collections = QComboBox()
        self.combo_collections.currentIndexChanged.connect(self._on_collection_changed)
        coll_layout.addWidget(self.combo_collections, stretch=1)

        # Country (and language) of the catalogue of the selected collection
        coll_layout.addSpacing(16)
        coll_layout.addWidget(label("Country:"))
        self.lbl_country = QLabel("-")
        self.lbl_country.setStyleSheet("font-weight: bold;")
        coll_layout.addWidget(self.lbl_country, stretch=1)

        self.coll_box.setLayout(coll_layout)
        main_layout.addWidget(self.coll_box)

        # Filter Bar
        self.filter_box = QGroupBox()
        filter_layout = QHBoxLayout()

        filter_layout.addWidget(label("Type:"))
        self.combo_type = QComboBox()
        self.combo_type.currentIndexChanged.connect(self._refresh_table)
        filter_layout.addWidget(self.combo_type)

        filter_layout.addWidget(label("Year:"))
        self.combo_year = QComboBox()
        self.combo_year.currentIndexChanged.connect(self._refresh_table)
        filter_layout.addWidget(self.combo_year)

        filter_layout.addWidget(label("Status:"))
        self.combo_status_filter = QComboBox()
        for code, _msgid in STATUS_FILTERS:
            self.combo_status_filter.addItem("", code)
        self.combo_status_filter.currentIndexChanged.connect(self._refresh_table)
        filter_layout.addWidget(self.combo_status_filter)

        # Number or text of the descriptions
        filter_layout.addWidget(label("Search:"))
        self.edit_search_nbr = QLineEdit()
        self.edit_search_nbr.setClearButtonEnabled(True)
        self.edit_search_nbr.textChanged.connect(self.search_timer.start)
        filter_layout.addWidget(self.edit_search_nbr, stretch=1)

        self.lbl_count = QLabel()
        filter_layout.addWidget(self.lbl_count)

        self.filter_box.setLayout(filter_layout)
        main_layout.addWidget(self.filter_box)

        # Main Splitter
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Stamps Table
        self.table = QTableWidget()
        self.table.setColumnCount(len(COLUMN_TITLES))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(COL_DESC1, QHeaderView.ResizeMode.Stretch)
        for col, width in ((COL_NBR, 80), (COL_SUB, 55), (COL_YEAR, 55), (COL_TYPE, 110),
                           (COL_VALCOLOR, 150), (COL_DESC, 180), (COL_STATUS, 100)):
            self.table.setColumnWidth(col, width)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        # Several stamps can be selected (Ctrl / Shift) and changed at once
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setWordWrap(False)
        # Sorting done here (header click): catalogue order for the numbers, natural
        # order ('2' before '10') for the other columns; catalogue order by default
        self.table.setSortingEnabled(False)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        header.setSortIndicator(COL_NBR, Qt.SortOrder.AscendingOrder)
        header.sectionClicked.connect(self._on_header_clicked)
        self.sort_column, self.sort_order = COL_NBR, Qt.SortOrder.AscendingOrder
        self.table.itemSelectionChanged.connect(self._on_stamp_selected)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_context_menu)
        splitter.addWidget(self.table)

        # Right Panel (Details + Collection Form)
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)

        # Image Viewer
        self.img_label = QLabel()
        self.img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_label.setFixedSize(220, 220)
        self.img_label.setStyleSheet("border: 1px solid #cbd5e0; background: #f7fafc;")
        right_layout.addWidget(self.img_label, alignment=Qt.AlignmentFlag.AlignCenter)

        # Details Box
        self.detail_box = QGroupBox()
        detail_form = QFormLayout()

        self.lbl_year = QLabel("-")
        self.lbl_yvert = QLabel("-")
        self.lbl_sub = QLabel("-")
        self.lbl_valeur = QLabel("-")
        self.lbl_desc1 = QLabel("-")
        self.lbl_desc1.setWordWrap(True)
        self.lbl_desc = QLabel("-")
        self.lbl_desc.setWordWrap(True)
        for lbl in (self.lbl_valeur, self.lbl_desc1, self.lbl_desc):
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        detail_form.addRow(label("Year:"), self.lbl_year)
        detail_form.addRow(label("Yvert N°:"), self.lbl_yvert)
        detail_form.addRow(label("Sub-N°:"), self.lbl_sub)
        detail_form.addRow(label("Value / Color:"), self.lbl_valeur)
        detail_form.addRow(label("Description 1:"), self.lbl_desc1)
        detail_form.addRow(label("Description:"), self.lbl_desc)
        self.detail_box.setLayout(detail_form)
        right_layout.addWidget(self.detail_box)

        # Ownership Form
        self.form_box = QGroupBox()
        form = QFormLayout()

        # Items carry a language-neutral code (stored in the database) and a translated text
        self.combo_status = QComboBox()
        for code, _msgid in STATUS_LABELS:
            self.combo_status.addItem("", code)

        self.combo_condition = QComboBox()
        for code, _msgid in CONDITION_LABELS:
            self.combo_condition.addItem("", code)

        self.spin_qty = QSpinBox()
        self.spin_qty.setRange(1, 9999)

        self.spin_price = QDoubleSpinBox()
        self.spin_price.setRange(0, 10000000)
        self.spin_price.setDecimals(2)
        self.spin_price.setSuffix(f" {self.currency}")

        self.txt_notes = QTextEdit()
        self.txt_notes.setMaximumHeight(60)
        self.txt_notes.setTabChangesFocus(True)

        # Any change of the form marks it as not saved (see _confirm_unsaved)
        self.combo_status.currentIndexChanged.connect(self._mark_form_dirty)
        self.combo_condition.currentIndexChanged.connect(self._mark_form_dirty)
        self.spin_qty.valueChanged.connect(self._mark_form_dirty)
        self.spin_price.valueChanged.connect(self._mark_form_dirty)
        self.txt_notes.textChanged.connect(self._mark_form_dirty)

        form.addRow(label("Status:"), self.combo_status)
        form.addRow(label("Condition:"), self.combo_condition)
        form.addRow(label("Quantity:"), self.spin_qty)
        form.addRow(label("Purchase Price:"), self.spin_price)
        form.addRow(label("Notes:"), self.txt_notes)

        # "3 stamps selected: ..." when several stamps are edited at once
        self.lbl_selection = QLabel()
        self.lbl_selection.setWordWrap(True)
        self.lbl_selection.setStyleSheet("color: #2b6cb0;")
        self.lbl_selection.hide()
        form.addRow(self.lbl_selection)

        self.btn_save = QPushButton()
        self.btn_save.setStyleSheet("background-color: #2b6cb0; color: white; font-weight: bold;")
        self.btn_save.clicked.connect(self._save_stamp_status)
        form.addRow(self.btn_save)

        self.form_box.setLayout(form)
        right_layout.addWidget(self.form_box)

        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setSizes([850, 350])

        main_layout.addWidget(splitter)

    # ------------------------------------------------------------------ translation
    def retranslate_ui(self):
        """Set every visible text in the current language.
        Called when the window is built and after each change of language."""
        self.setWindowTitle(_("StampCatalogue - Stamp Collection Manager"))

        # Actions (menus and toolbars)
        for action, text, tip in (
                (self.action_new_coll, "New Collection...", "Create a new collection"),
                (self.action_rename_coll, "Rename the Collection...", "Change the name of the current collection"),
                (self.action_del_coll, "Delete the Collection...", "Delete current collection"),
                (self.action_select_all, "Select All", "Select every stamp of the table"),
                (self.action_backup, "Back Up the Collections...", "Save a copy of all your collections"),
                (self.action_restore, "Restore a Backup...", "Replace your collections by a backup"),
                (self.action_backup_dir, "Open the Backups Folder", "Automatic daily backups of your collections"),
                (self.action_exit, "&Quit", "Quit application"),
                (self.action_stats, "Statistics...", "Figures and progress of the current collection"),
                (self.action_export_mancolist, "Export the Mancolist to Excel...", "Export missing stamps to Excel"),
                (self.action_export_pdf, "Export the Mancolist to PDF...", "Export missing stamps to a printable PDF file"),
                (self.action_config, "Settings...", "Configure application settings"),
                (self.action_manual, "User Manual", "Open user manual"),
                (self.action_about, "About StampCatalogue", "About StampCatalogue")):
            action.setText(_(text))
            action.setToolTip(_(tip))

        self.collection_menu.setTitle(_("&File"))
        self.edit_menu.setTitle(_("&Edit"))
        self.mark_menu.setTitle(_("Mark the Selection as"))
        for code, msgid in STATUS_LABELS:
            self.mark_actions[code].setText(_(msgid))
        self._update_undo_texts()
        self.tools_menu.setTitle(_("&Tools"))
        self.config_menu.setTitle(_("&Configuration"))
        self.language_menu.setTitle(_("Language"))
        self.help_menu.setTitle(_("&Help"))
        for key, title in (("file", "File"), ("edit", "Edit"), ("tools", "Tools"), ("help", "Help")):
            self.toolbars[key].setWindowTitle(_(title))
        act = self.language_actions.get(get_language())
        if act is not None:
            act.setChecked(True)

        # Group boxes, labels, fields
        self.coll_box.setTitle(_("Collection Selection"))
        self.filter_box.setTitle(_("Catalogue Filters"))
        self.detail_box.setTitle(_("Stamp Details"))
        self.form_box.setTitle(_("Collection Status"))
        for lbl, msgid in self.labels.items():
            lbl.setText(_(msgid))
        self.edit_search_nbr.setPlaceholderText(_("N° or text of the descriptions..."))
        self.btn_save.setText(_("Save to Collection"))
        if not self.has_photo:
            self.img_label.setText(_("No Photo Available"))

        # Combo boxes: only the texts change, the selected item is kept
        for combo, labels in ((self.combo_status, STATUS_LABELS), (self.combo_condition, CONDITION_LABELS)):
            for i, (_code, msgid) in enumerate(labels):
                combo.setItemText(i, _(msgid))
        for i, (_code, msgid) in enumerate(STATUS_FILTERS):
            self.combo_status_filter.setItemText(i, _(msgid))
        for combo in (self.combo_type, self.combo_year):
            if combo.count() and combo.itemData(0) is None:
                combo.blockSignals(True)
                combo.setItemText(0, _("All"))
                combo.blockSignals(False)

        # Table: headers and the translated status column
        self.table.setHorizontalHeaderLabels([_(t) for t in COLUMN_TITLES])
        self._update_country_label()
        self._update_selection_label()
        self._refresh_table()

    # ------------------------------------------------------------------ settings, help
    def _open_settings(self):
        """Open settings dialog, save the INI configuration and apply the language at once."""
        old_db_type = self.config_manager.get_db_type()
        dialog = ConfigurationDialog(
            current_lang=self.config_manager.get_language(),
            current_db_type=old_db_type,
            parent=self,
            currency=self.currency
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            new_lang, new_db_type = dialog.get_settings()
            self.config_manager.set_settings(new_lang, new_db_type)
            self.currency = dialog.get_currency()
            self.config_manager.set_currency(self.currency)
            self.spin_price.setSuffix(f" {self.currency}")

            # Switch the whole interface to the new language (retranslate_ui is notified)
            if new_lang != get_language():
                SCAppLanguage.set_language(new_lang)

            # New database type: applied at once (catalogues .db or .mdb / .accdb)
            if new_db_type != old_db_type:
                self._apply_db_type(new_db_type)

    def _apply_db_type(self, db_type: str):
        """Read the catalogues with another database type, without restarting."""
        self._confirm_unsaved(allow_cancel=False)
        if db_type == "access" and not access_available():
            self._warn_access_unavailable()
            db_type = "sqlite"
        self.db_type = db_type
        self.central_db.db_type = db_type
        self.available_countries = self._detect_available_countries()
        index = self.combo_collections.currentIndex()
        if index >= 0:
            self._on_collection_changed(index)

    # ------------------------------------------------------------------ backups
    def _backup_collection(self):
        """Save a copy of the collection file where the user wants."""
        default = str(Path.home() / f"collections-{date.today():%Y-%m-%d}.db")
        path, _filter = QFileDialog.getSaveFileName(self, _("Back Up the Collection"), default,
                                                    f"{_('Collection')} (*.db)")
        if not path:
            return
        try:
            self.central_db.backup_to(Path(path))
        except (OSError, sqlite3.Error) as e:
            QMessageBox.critical(self, _("Back Up the Collection"),
                                 _("The file could not be written:") + f"\n{path}\n\n{e}")
            return
        QMessageBox.information(self, _("Back Up the Collection"),
                                _("Your collections were saved in:") + f"\n{path}")

    def _restore_collection(self):
        """Replace the collection by a backup (automatic one or a saved copy)."""
        backups = list_backups()
        start = str(backups[0]) if backups else str(get_backup_dir())
        path, _filter = QFileDialog.getOpenFileName(self, _("Restore a Backup"), start,
                                                    f"{_('Collection')} (*.db)")
        if not path:
            return
        if not is_collection_file(Path(path)):
            QMessageBox.warning(self, _("Restore a Backup"),
                                _("This file is not a StampCatalogue collection."))
            return
        if QMessageBox.question(
                self, _("Restore a Backup"),
                _("Replace all your current collections by this backup?\n{path}\n\n"
                  "The current collections are backed up first.").format(path=path)
        ) != QMessageBox.StandardButton.Yes:
            return
        self._confirm_unsaved(allow_cancel=False)
        self.form_dirty = False
        self.undo_stack.clear()
        self.central_db.close()
        try:
            restore_backup(Path(path), self.collection_path)
        finally:
            # Reopen (the restored file is converted if it comes from an earlier version)
            self.central_db = CollectionManagerDB(self.collection_path, self.db_dir, self.db_type)
        self._load_collections()
        QMessageBox.information(self, _("Restore a Backup"), _("The backup has been restored."))

    def _show_about(self):
        """Display about dialog."""
        dialog = SCAboutDlg(self)
        dialog.exec()

    def _open_manual(self):
        """Open language-specific manual file."""
        lang = get_language()
        doc_dir = self.base_dir / "Help"

        if lang == "fr":
            help_file = doc_dir / "StampCatalogue Documentation utilisateur.pdf"
        else:
            help_file = doc_dir / "StampCatalogue User Guide.pdf"

        if help_file.exists():
            try:
                if sys.platform == 'win32':
                    os.startfile(help_file)
                elif sys.platform == 'darwin':
                    subprocess.run(["open", str(help_file)])
                else:
                    subprocess.run(["xdg-open", str(help_file)])
            except Exception as e:
                QMessageBox.critical(self, _("Error"), f"{_('Could not open manual:')}\n{str(e)}")
        else:
            QMessageBox.warning(
                self,
                _("Manual Not Found"),
                f"{_('User manual file not found:')}\n{help_file}"
            )

    # ------------------------------------------------------------------ collections
    def _load_collections(self, select_id=None):
        """Populate the collections dropdown (and select collection select_id)."""
        self.combo_collections.blockSignals(True)
        self.combo_collections.clear()

        collections = self.central_db.get_collections()
        index = 0
        for i, (coll_id, name, country) in enumerate(collections):
            self.combo_collections.addItem(f"{name} ({country})",
                                           userData={"id": coll_id, "country": country, "name": name})
            if coll_id == select_id:
                index = i
        self.combo_collections.setCurrentIndex(index if collections else -1)
        self._combo_index = self.combo_collections.currentIndex()
        self.combo_collections.blockSignals(False)

        if collections:
            self._on_collection_changed(index, check_unsaved=False)
        else:
            self.current_collection_id = None
            self.current_country = None
            if self.country_db:
                self.country_db.close()
                self.country_db = None
            self._clear_ui()

    def _create_collection(self):
        """Open dialog to create a new collection."""
        if not self.available_countries:
            QMessageBox.warning(self, _("Warning"), _("No country Databases found in 'Databases/'."))
            return
        if not self._confirm_unsaved():
            return

        dialog = CreateCollectionDialog(self.available_countries, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            name, country = dialog.get_data()
            if not name:
                QMessageBox.warning(self, _("Error"), _("Collection name cannot be empty."))
                return
            try:
                coll_id = self.central_db.create_collection(name, country)
            except sqlite3.IntegrityError:
                QMessageBox.critical(self, _("Error"), _("A collection with this name already exists."))
                return
            self.form_dirty = False
            self._load_collections(select_id=coll_id)

    def _rename_collection(self):
        """Give another name to the current collection."""
        if self.current_collection_id is None:
            return
        old_name = self._collection_name()
        name, ok = QInputDialog.getText(self, _("Rename the Collection"), _("New name of the collection:"),
                                        QLineEdit.EchoMode.Normal, old_name)
        name = (name or "").strip()
        if not ok or not name or name == old_name:
            return
        try:
            self.central_db.rename_collection(self.current_collection_id, name)
        except sqlite3.IntegrityError:
            QMessageBox.critical(self, _("Error"), _("A collection with this name already exists."))
            return
        index = self.combo_collections.currentIndex()
        data = dict(self.combo_collections.itemData(index))
        data["name"] = name
        self.combo_collections.blockSignals(True)
        self.combo_collections.setItemText(index, f"{name} ({data['country']})")
        self.combo_collections.setItemData(index, data)
        self.combo_collections.blockSignals(False)

    def _delete_collection(self):
        """Delete current selected collection."""
        if self.current_collection_id is None:
            return

        reply = QMessageBox.question(
            self,
            _("Delete Collection"),
            _("Are you sure you want to delete the collection \"{name}\" ({country}) "
              "and all its tracked stamps?").format(name=self._collection_name(), country=self.current_country),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            self.central_db.delete_collection(self.current_collection_id)
            self.form_dirty = False
            self.undo_stack.clear()
            self._load_collections()

    def _on_collection_changed(self, index, check_unsaved=True):
        """Handle collection dropdown selection change."""
        if check_unsaved and not self._confirm_unsaved():
            # Back to the collection being edited
            self.combo_collections.blockSignals(True)
            self.combo_collections.setCurrentIndex(getattr(self, "_combo_index", -1))
            self.combo_collections.blockSignals(False)
            return
        self._combo_index = self.combo_collections.currentIndex()

        data = self.combo_collections.currentData()
        if not data:
            self._clear_ui()
            return

        if data["id"] != self.current_collection_id:
            # The changes of another collection are no longer undone from here
            self.undo_stack.clear()
            self.selected_key = None
            self.form_targets = []
            self._previous_selection = []
        self.current_collection_id = data["id"]
        self.current_country = data["country"]

        if self.country_db:
            self.country_db.close()
            self.country_db = None
        try:
            self.country_db = CountryCatalogueDB(self.current_country, self.db_dir, self.db_type)
        except Exception as e:  # noqa: BLE001 - catalogue missing, Access driver error...
            self._clear_ui()
            self._update_country_label()
            QMessageBox.warning(self, _("Catalogue"),
                                _("The catalogue of '{country}' could not be opened:").format(
                                    country=self.current_country) + f"\n{e}")
            return
        self._update_country_label()

        # First item "All" carries no data (None = no filter), whatever its translated text
        self.combo_type.blockSignals(True)
        self.combo_type.clear()
        self.combo_type.addItem(_("All"), None)
        for stamp_type in self.country_db.load_types():
            self.combo_type.addItem(str(stamp_type), stamp_type)
        self.combo_type.blockSignals(False)

        self.combo_year.blockSignals(True)
        self.combo_year.clear()
        self.combo_year.addItem(_("All"), None)
        for year in self.country_db.load_years():
            self.combo_year.addItem(str(year), year)
        self.combo_year.blockSignals(False)

        self._refresh_table()
        if not self.table.selectedItems():
            self._clear_details()

    def _update_country_label(self):
        """Country of the selected collection, with the language of its catalogue."""
        if self.current_country is None:
            self.lbl_country.setText("-")
            self.lbl_country.setToolTip("")
            return
        if self.country_db is None or self.country_db.country != self.current_country:
            self.lbl_country.setText(str(self.current_country))
            self.lbl_country.setToolTip("")
            return
        text = self.country_db.display_country()
        details = []
        if self.country_db.language():
            details.append(self.country_db.language())
        if self.country_db.origin:
            details.append(_("translation of {origin}").format(origin=self.country_db.origin))
        if details:
            text += f" ({', '.join(details)})"
        self.lbl_country.setText(text)
        self.lbl_country.setToolTip(_("Catalogue: {name}").format(name=self.current_country))

    # ------------------------------------------------------------------ table
    def _refresh_table(self, *args):
        """Refresh catalogue table records based on active filters."""
        if not self.country_db or self.current_collection_id is None:
            return
        self.search_timer.stop()

        stamps = self.country_db.get_stamps(
            stamp_type=self.combo_type.currentData(),
            year=self.combo_year.currentData(),
            search_nbr=self.edit_search_nbr.text().strip()
        )
        self.user_items = self.central_db.get_collection_items(self.current_collection_id)

        status_filter = self.combo_status_filter.currentData()
        if status_filter is not None:
            def status_of(stamp):
                item = self.user_items.get(str(stamp[5]))
                return item[0] if item else STATUS_NOT_OWNED
            if status_filter == STATUS_MISSING:
                stamps = [st for st in stamps if status_of(st) != STATUS_OWNED]
            else:
                stamps = [st for st in stamps if status_of(st) == status_filter]
        self.stamps = stamps

        keep = {str(k) for k, _nbr in self.form_targets} or (
            {str(self.selected_key)} if self.selected_key is not None else set())

        self.table.setUpdatesEnabled(False)
        self.table.blockSignals(True)
        self.table.clearContents()
        self.table.setRowCount(len(stamps))

        selected_rows = []
        for row_idx, rank in enumerate(self._sorted_ranks()):
            nbr, year, stype, valcolor, desc, key, sub_nbr, desc1 = stamps[rank]
            texts = [str(nbr or ""), self._sub_text(sub_nbr), str(year or ""), str(stype or ""),
                     str(valcolor or ""), str(desc1 or ""), str(desc or "")]
            for col, text in enumerate(texts):
                self.table.setItem(row_idx, col, QTableWidgetItem(text))
            self.table.item(row_idx, COL_NBR).setData(RANK_ROLE, rank)
            self.table.setItem(row_idx, COL_STATUS, self._status_item(key))
            if str(key) in keep:
                selected_rows.append(row_idx)

        # Keep the selected stamps selected (without reloading the form being edited)
        self.table.clearSelection()
        if selected_rows:
            mode = self.table.selectionMode()
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
            for row in selected_rows:
                self.table.selectRow(row)
            self.table.setSelectionMode(mode)
            self.table.setCurrentItem(self.table.item(selected_rows[0], COL_NBR),
                                      QItemSelectionModel.SelectionFlag.NoUpdate)
        self._previous_selection = self._selected_keys()
        self.table.blockSignals(False)
        self.table.setUpdatesEnabled(True)
        self._update_count_label()

    @staticmethod
    def _sub_text(sub_nbr) -> str:
        return str(sub_nbr).strip() if has_sub_number(sub_nbr) else ""

    def _status_of(self, key) -> str:
        item = self.user_items.get(str(key))
        return item[0] if item else STATUS_NOT_OWNED

    def _sorted_ranks(self):
        """Indexes of self.stamps in the order of the sorted column
        (equal values stay in the catalogue order, also in descending order)."""
        ranks = range(len(self.stamps))
        descending = self.sort_order == Qt.SortOrder.DescendingOrder
        if self.sort_column == COL_NBR:
            # records are already in the catalogue order
            return list(reversed(ranks)) if descending else list(ranks)
        if self.sort_column == COL_STATUS:
            def key(r):
                return STATUS_ORDER.get(self._status_of(self.stamps[r][5]), 9)
        else:
            field = {COL_SUB: 6, COL_YEAR: 1, COL_TYPE: 2, COL_VALCOLOR: 3, COL_DESC1: 7, COL_DESC: 4}[self.sort_column]

            def key(r):
                return natural_key(self.stamps[r][field])
        return sorted(ranks, key=key, reverse=descending)

    def _on_header_clicked(self, col):
        """Click on a column title: sort on it (again: reverse the order)."""
        if col == self.sort_column:
            self.sort_order = (Qt.SortOrder.DescendingOrder if self.sort_order == Qt.SortOrder.AscendingOrder
                               else Qt.SortOrder.AscendingOrder)
        else:
            self.sort_column, self.sort_order = col, Qt.SortOrder.AscendingOrder
        self.table.horizontalHeader().setSortIndicator(self.sort_column, self.sort_order)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._refresh_table()
        finally:
            QApplication.restoreOverrideCursor()

    def _status_item(self, key):
        status_code = self._status_of(key)
        item = QTableWidgetItem(status_label(status_code))
        if status_code == STATUS_OWNED:
            item.setForeground(Qt.GlobalColor.darkGreen)
        elif status_code == STATUS_WANTED:
            item.setForeground(Qt.GlobalColor.red)
        elif status_code == STATUS_ORDERED:
            item.setForeground(Qt.GlobalColor.darkYellow)
        return item

    def _update_count_label(self):
        if not self.stamps:
            self.lbl_count.setText(_("{count} stamp(s)").format(count=0) if self.country_db else "")
            return
        owned = sum(1 for st in self.stamps
                    if (self.user_items.get(str(st[5])) or (None,))[0] == STATUS_OWNED)
        self.lbl_count.setText(_("{count} stamp(s), {owned} owned").format(count=len(self.stamps), owned=owned))

    def _row_stamp(self, row):
        """Catalogue record shown on a row of the table."""
        return self.stamps[self.table.item(row, COL_NBR).data(RANK_ROLE)]

    def _selected_rows(self):
        return sorted({index.row() for index in self.table.selectionModel().selectedRows()})

    def _selected_keys(self):
        """[(key, nbr)] of the selected stamps, in the order of the table."""
        return [(self._row_stamp(r)[5], self._row_stamp(r)[0]) for r in self._selected_rows()]

    def _select_all(self):
        if self.table.hasFocus() or not (self.txt_notes.hasFocus() or self.edit_search_nbr.hasFocus()):
            self.table.selectAll()
        elif self.txt_notes.hasFocus():
            self.txt_notes.selectAll()
        else:
            self.edit_search_nbr.selectAll()

    def _table_context_menu(self, pos):
        if not self._selected_rows():
            return
        menu = QMenu(self)
        menu.addMenu(self.mark_menu)
        menu.addSeparator()
        menu.addAction(self.action_undo)
        menu.addAction(self.action_redo)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ selection and form
    def _on_stamp_selected(self):
        """Handle row selection inside the catalogue table (one or several stamps)."""
        targets = self._selected_keys()
        if not targets:
            return
        if [k for k, _n in targets] == [k for k, _n in self.form_targets]:
            return
        if not self._confirm_unsaved():
            self._restore_selection(self._previous_selection)
            return
        self._previous_selection = targets
        self.form_targets = targets
        self._fill_form()

    def _restore_selection(self, targets):
        """Select again the stamps of the form (the user cancelled the change of selection)."""
        keys = {str(k) for k, _n in targets}
        self.table.blockSignals(True)
        self.table.clearSelection()
        mode = self.table.selectionMode()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for row in range(self.table.rowCount()):
            if str(self._row_stamp(row)[5]) in keys:
                self.table.selectRow(row)
        self.table.setSelectionMode(mode)
        self.table.blockSignals(False)

    def _fill_form(self):
        """Details and form of the stamps of form_targets."""
        by_key = {str(st[5]): st for st in self.stamps}
        stamps = [by_key[str(k)] for k, _n in self.form_targets if str(k) in by_key]
        if not stamps:
            return
        first = stamps[0]
        nbr, year, stype, valcolor, desc, key, sub_nbr, desc1 = first
        self.selected_nbr = nbr
        self.selected_key = key

        self.lbl_year.setText(str(year or "-"))
        self.lbl_yvert.setText(str(nbr or "-"))
        self.lbl_sub.setText(str(sub_nbr).strip() if has_sub_number(sub_nbr) else "-")
        self.lbl_valeur.setText(str(valcolor or "-"))
        self.lbl_desc1.setText(str(desc1 or "-"))
        self.lbl_desc.setText(str(desc or "-"))

        multiple = len(self.form_targets) > 1
        self._loading_form = True
        try:
            user_data = self.user_items.get(str(key))
            if multiple:
                # Common status / condition of the selection, else the first item ("Not Owned"...)
                statuses = {(self.user_items.get(str(k)) or (STATUS_NOT_OWNED,))[0] for k, _n in self.form_targets}
                conditions = {(self.user_items.get(str(k)) or (None, None))[1] for k, _n in self.form_targets}
                self._select_code(self.combo_status, statuses.pop() if len(statuses) == 1 else STATUS_OWNED)
                self._select_code(self.combo_condition, conditions.pop() if len(conditions) == 1 else None)
                self.spin_qty.setValue(1)
                self.spin_price.setValue(0.0)
                self.txt_notes.clear()
            elif user_data:
                status, cond, qty, price, notes = user_data
                self._select_code(self.combo_status, status)
                self._select_code(self.combo_condition, cond)
                self.spin_qty.setValue(int(qty) if qty else 1)
                self.spin_price.setValue(float(price) if price else 0.0)
                self.txt_notes.setPlainText(notes if notes else "")
            else:
                self._select_code(self.combo_status, STATUS_NOT_OWNED)
                self.combo_condition.setCurrentIndex(0)
                self.spin_qty.setValue(1)
                self.spin_price.setValue(0.0)
                self.txt_notes.clear()
        finally:
            self._loading_form = False
        self.form_dirty = False
        for widget in (self.spin_qty, self.spin_price, self.txt_notes):
            widget.setEnabled(not multiple)
        self._update_selection_label()

        self._load_stamp_image(nbr, stype, sub_nbr)

    def _update_selection_label(self):
        count = len(self.form_targets)
        if count > 1:
            self.lbl_selection.setText(
                _("{count} stamps selected: the status and the condition are saved for each of them "
                  "(quantity, price and notes are kept).").format(count=count))
            self.lbl_selection.show()
            self.btn_save.setText(_("Save to the {count} Selected Stamps").format(count=count))
        else:
            self.lbl_selection.hide()
            self.btn_save.setText(_("Save to Collection"))

    def _mark_form_dirty(self, *args):
        if not self._loading_form and self.form_targets:
            self.form_dirty = True

    def _confirm_unsaved(self, allow_cancel=True) -> bool:
        """The form has changes not saved: save them, discard them or (allow_cancel) stay.
        True when the action can go on."""
        if not self.form_dirty or not self.form_targets:
            return True
        buttons = QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
        if allow_cancel:
            buttons |= QMessageBox.StandardButton.Cancel
        if len(self.form_targets) > 1:
            what = _("{count} selected stamps").format(count=len(self.form_targets))
        else:
            what = _("stamp {nbr}").format(nbr=self.form_targets[0][1])
        reply = QMessageBox.question(
            self, _("Unsaved Changes"),
            _("The changes made to {what} have not been saved to the collection.\n"
              "Do you want to save them?").format(what=what),
            buttons, QMessageBox.StandardButton.Save)
        if reply == QMessageBox.StandardButton.Save:
            self._save_stamp_status(refresh=False)
            return True
        if reply == QMessageBox.StandardButton.Discard:
            self.form_dirty = False
            return True
        return False

    @staticmethod
    def _select_code(combo, code):
        """Select the combo item that carries the given code (first item if unknown)."""
        idx = combo.findData(code)
        combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _photo_folders(self):
        """Folders where the photos of the current catalogue are looked for. A catalogue
        translated by StampDatabase (France_en) uses the photos of its original (France)."""
        countries = [str(self.current_country)]
        origin = getattr(self.country_db, "origin", None)
        if origin:
            countries.append(origin)
        folders = []
        for country in countries:
            folders += [self.base_dir / "Images" / country, self.base_dir / "Photos" / country]
        return folders + [self.base_dir / "Images", self.base_dir / "Photos", self.base_dir]

    def _load_stamp_image(self, stamp_nbr, stamp_type, stamp_sub_nbr=""):
        """Display stamp photo using case-insensitive lookup."""
        rel_filename = get_photo_name(stamp_nbr, stamp_type, stamp_sub_nbr)

        found_path = None
        for folder in self._photo_folders():
            found_path = find_file_case_insensitive(folder, rel_filename)
            if found_path:
                break

        if found_path:
            pixmap = QPixmap(str(found_path))
            if not pixmap.isNull():
                if pixmap.width() > pixmap.height():
                    scaled_pixmap = pixmap.scaledToWidth(200)
                else:
                    scaled_pixmap = pixmap.scaledToHeight(200)

                self.img_label.setPixmap(scaled_pixmap)
                self.has_photo = True
                return

        self.has_photo = False
        self.img_label.setText(_("No Photo Available"))

    # ------------------------------------------------------------------ saving, undo
    def _item_change(self, key):
        """(number, current item or None) of a stamp of the collection."""
        nbr = next((n for k, n in self.form_targets if str(k) == str(key)), None)
        if nbr is None:
            nbr = next((st[0] for st in self.stamps if str(st[5]) == str(key)), "")
        item = self.user_items.get(str(key))
        return nbr, (tuple(item) if item else None)

    def _save_stamp_status(self, refresh=True):
        """Save the form to the collection, for the stamp or the stamps selected."""
        if not self.form_targets or self.current_collection_id is None:
            return
        self.user_items = self.central_db.get_collection_items(self.current_collection_id)
        status = self.combo_status.currentData()
        condition = self.combo_condition.currentData()
        before, after = {}, {}
        for key, nbr in self.form_targets:
            nbr, old = self._item_change(key)
            before[str(key)] = (nbr, old)
            if status == STATUS_NOT_OWNED:
                new = None
            elif len(self.form_targets) > 1:
                # Selection: status and condition; quantity, price and notes are kept
                qty, price, notes = (old[2], old[3], old[4]) if old else (1, 0.0, "")
                new = (status, condition, qty, price, notes)
            else:
                new = (status, condition, self.spin_qty.value(), self.spin_price.value(),
                       self.txt_notes.toPlainText().strip())
            after[str(key)] = (nbr, new)
        self.form_dirty = False
        self._push_change(before, after, _("Save"), refresh)

    def _mark_selection(self, status):
        """Edit > Mark the Selection as...: status of every selected stamp at once."""
        targets = self._selected_keys()
        if not targets or self.current_collection_id is None:
            return
        if not self._confirm_unsaved():
            return
        self.user_items = self.central_db.get_collection_items(self.current_collection_id)
        before, after = {}, {}
        for key, nbr in targets:
            old = self.user_items.get(str(key))
            before[str(key)] = (nbr, tuple(old) if old else None)
            if status == STATUS_NOT_OWNED:
                new = None
            elif old:
                new = (status,) + tuple(old[1:])
            else:
                new = (status, None, 1, 0.0, "")
            after[str(key)] = (nbr, new)
        self._push_change(before, after, _("Mark as {status}").format(status=status_label(status)))

    def _push_change(self, before, after, text, refresh=True):
        changed = {k for k in after if before.get(k, (None, None))[1] != after[k][1]}
        if not changed:
            if refresh:
                self._refresh_table()
            return
        before = {k: before[k] for k in changed}
        after = {k: after[k] for k in changed}
        if len(changed) > 1:
            text = _("{action} ({count} stamps)").format(action=text, count=len(changed))
        else:
            text = _("{action} (stamp {nbr})").format(action=text, nbr=next(iter(after.values()))[0])
        self._refresh_after_apply = refresh
        try:
            self.undo_stack.push(ChangeItemsCommand(self, self.current_collection_id, before, after, text))
        finally:
            self._refresh_after_apply = True

    def _apply_items(self, collection_id, changes):
        """Write changes to the collection (command of the undo stack) and show them."""
        try:
            self.central_db.apply_items(collection_id, changes)
        except sqlite3.Error as e:
            QMessageBox.critical(self, _("Error"), _("The collection could not be saved:") + f"\n{e}")
            return
        if collection_id != self.current_collection_id:
            return
        if getattr(self, "_refresh_after_apply", True):
            self.form_dirty = False
            self._refresh_table()
            if self.form_targets:
                self._fill_form()
        else:
            # Saved while the selection changes: only the status cells are updated
            self.user_items = self.central_db.get_collection_items(self.current_collection_id)
            self._update_status_cells(set(changes))

    def _update_status_cells(self, keys):
        for row in range(self.table.rowCount()):
            stamp = self._row_stamp(row)
            if str(stamp[5]) in keys:
                self.table.setItem(row, COL_STATUS, self._status_item(stamp[5]))
        self._update_count_label()

    def _undo(self):
        if self._confirm_unsaved():
            self.undo_stack.undo()

    def _redo(self):
        if self._confirm_unsaved():
            self.undo_stack.redo()

    def _update_undo_texts(self, *args):
        for act, can, text, prefix, tip in (
                (self.action_undo, self.undo_stack.canUndo(), self.undo_stack.undoText(), "Undo",
                 "Undo the last change of the collection"),
                (self.action_redo, self.undo_stack.canRedo(), self.undo_stack.redoText(), "Redo",
                 "Redo the change undone")):
            act.setEnabled(can)
            act.setText(f"{_(prefix)} {text}".strip() if can else _(prefix))
            act.setToolTip(act.text() if can else _(tip))

    # ------------------------------------------------------------------ exports, statistics
    def _collection_name(self) -> str:
        data = self.combo_collections.currentData()
        return data.get("name", "") if data else ""

    def _build_mancolist(self):
        """Missing and wanted stamps of the active collection, as rows to export.
        None (after a message) when there is no collection or nothing missing."""
        if not self.country_db or self.current_collection_id is None:
            QMessageBox.information(self, _("Information"), _("Select a collection first."))
            return None
        if not self._confirm_unsaved():
            return None

        stamps = self.country_db.get_stamps()
        user_items = self.central_db.get_collection_items(self.current_collection_id)

        mancolist = []
        for stamp in stamps:
            nbr, year, stype, valcolor, desc, key, sub_nbr, desc1 = stamp
            user_data = user_items.get(str(key))
            status = user_data[0] if user_data else STATUS_MISSING

            if not user_data or status in (STATUS_WANTED, STATUS_MISSING):
                notes = user_data[4] if user_data else ""
                sub_text = self._sub_text(sub_nbr)
                mancolist.append((nbr, sub_text, year, stype, valcolor, desc1, desc, status_label(status),
                                  notes))

        if not mancolist:
            QMessageBox.information(self, _("Information"), _("No missing stamps found for this collection."))
            return None
        return mancolist

    def _export_subtitle(self) -> str:
        country = self.country_db.display_country() if self.country_db else (self.current_country or "")
        return f"{self._collection_name()} \u2014 {country}"

    @staticmethod
    def _file_safe(name: str) -> str:
        return "".join(c if c.isalnum() or c in " ._-" else "_" for c in name).strip() or "collection"

    def _show_statistics(self):
        """Figures of the active collection against its whole catalogue."""
        if not self.country_db or self.current_collection_id is None:
            QMessageBox.information(self, _("Information"), _("Select a collection first."))
            return
        if not self._confirm_unsaved():
            return
        stats = compute_statistics(self.country_db.get_stamps(),
                                   self.central_db.get_collection_items(self.current_collection_id))
        StatisticsDialog(self._collection_name(), self.country_db.display_country(), stats, self,
                         currency=self.currency).exec()

    def _export_mancolist_pdf(self):
        """Export missing stamps for the active collection to a printable PDF file."""
        mancolist = self._build_mancolist()
        if mancolist is None:
            return
        coll_name = self._collection_name()
        file_path, _filter = QFileDialog.getSaveFileName(
            self, _("Save Mancolist"), f"Mancolist_{self._file_safe(coll_name)}.pdf", f"{_('PDF Files')} (*.pdf)")
        if not file_path:
            return
        if not file_path.lower().endswith(".pdf"):
            file_path += ".pdf"
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            export_mancolist_to_pdf(file_path, mancolist, _("Mancolist: {name}").format(name=coll_name),
                                    self.country_db.display_country())
        except PermissionError:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(
                self, _("Save Mancolist"),
                _("The file could not be written: it is probably open in another program. "
                  "Close it and try again, or choose another name.") + f"\n{file_path}")
            return
        except OSError as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, _("Save Mancolist"),
                                 _("The file could not be written:") + f"\n{file_path}\n\n{e}")
            return
        QApplication.restoreOverrideCursor()
        box = QMessageBox(QMessageBox.Icon.Information, _("Success"),
                          f"{_('Mancolist exported successfully:')}\n{file_path}", parent=self)
        open_btn = box.addButton(_("Open the PDF"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(file_path))

    def _export_mancolist(self):
        """Export missing stamps for the active collection to an Excel file."""
        mancolist = self._build_mancolist()
        if mancolist is None:
            return

        coll_name = self._collection_name()
        default_filename = f"Mancolist_{self._file_safe(coll_name)}.xlsx"

        file_path, _filter = QFileDialog.getSaveFileName(
            self,
            _("Save Mancolist"),
            default_filename,
            f"{_('Excel Files')} (*.xlsx)"
        )
        if not file_path:
            return
        if not file_path.lower().endswith(".xlsx"):
            file_path += ".xlsx"

        try:
            export_mancolist_to_excel(file_path, mancolist, _("Mancolist: {name}").format(name=coll_name),
                                      self.country_db.display_country())
        except PermissionError:
            QMessageBox.warning(
                self, _("Save Mancolist"),
                _("The file could not be written: it is probably open in Excel. "
                  "Close it and try again, or choose another name.") + f"\n{file_path}")
            return
        except OSError as e:
            QMessageBox.critical(self, _("Save Mancolist"),
                                 _("The file could not be written:") + f"\n{file_path}\n\n{e}")
            return
        QMessageBox.information(self, _("Success"), f"{_('Mancolist exported successfully:')}\n{file_path}")

    def _clear_details(self):
        for lbl in (self.lbl_year, self.lbl_yvert, self.lbl_sub, self.lbl_valeur, self.lbl_desc1, self.lbl_desc):
            lbl.setText("-")
        self.form_targets = []
        self.form_dirty = False
        self.selected_key = None
        self.selected_nbr = None
        self._update_selection_label()
        self.has_photo = False
        self.img_label.setText(_("No Photo Available"))

    def _clear_ui(self):
        """Reset table and details view when no collection is selected."""
        self.table.setRowCount(0)
        self.stamps = []
        self.user_items = {}
        self.lbl_count.setText("")
        self._update_country_label()
        self._clear_details()

    def closeEvent(self, event):
        """Clean up active database handles upon exit."""
        if not self._confirm_unsaved():
            event.ignore()
            return
        SCAppLanguage.remove_language_listener(self.retranslate_ui)
        if self.central_db:
            self.central_db.close()
        if self.country_db:
            self.country_db.close()
        event.accept()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    # Qt's own texts (Yes / No buttons of the message boxes...) in the configured language
    SCAppLanguage.install_qt_translator()
    # Unexpected errors: message + log (…/StampCatalogue/error.log) instead of closing
    from StampOfficeCommon import ErrorHandler
    from SCAppPaths import get_locale_dir
    ErrorHandler.install("StampCatalogue", get_locale_dir(), get_language)
    window = MainWindow()
    ErrorHandler.set_window(window)
    window.show()
    sys.exit(app.exec())
