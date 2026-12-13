"""
Main Window Module
------------------
Contains the main application window ('Window') managing menus, toolbars,
tabbed page displays, actions, and file I/O operations (XML/gzip).

Author: Boris du Reau
"""
import sys
from pathlib import Path
from PyQt6 import sip
from ResizablePixmapItem import ResizablePixmapItem
import ClipboardPaste
from PageBorder import PageBorder
from SAAboutDlg import AboutDlg
from PyQt6.QtCore import Qt
from PyQt6 import QtCore, QtGui
from PyQt6.QtWidgets import (
    QCheckBox,
    QGridLayout, QMessageBox, QFileDialog, QComboBox,
    QLabel, QMainWindow, QMenu,
    QToolBar, QGraphicsTextItem, QPushButton,
    QTabWidget, QWidget, QApplication
)
from PyQt6.QtGui import QBrush, QPainter, QPixmap, QFont, QTextCursor, QTextBlockFormat
from PyQt6.QtPrintSupport import QPrintPreviewDialog, QPrinter
from Stamp import Stamp
from CustomStampDlg import CustomStampDlg
from AlbumEasyImporter import AlbumEasyImporter
from XlsAlbumImporter import XlsAlbumImporter

from Page import Page
from ConfigDlg import ConfigDlg
from CatalogRichTextStampDlg import CatalogRichTextStampDlg

import xml.etree.ElementTree as ET

from PageDlg import PageDlg

from GraphicsView import GraphicsView
import gzip
from TextDlg import TextDlg

from AppLanguage import get_language, set_language, translator
from StampOfficeCommon.SuiteIcons import suite_icon, TOOLBAR_SIZE
from StampOfficeCommon import CatalogueSync
from PyQt6.QtGui import QAction, QActionGroup, QIcon, QKeySequence, QDesktopServices
from PyQt6.QtCore import QUrl, QTimer

from AlbumFiles import (
    normalize_album_path, write_album_file, write_autosave, remove_autosave,
    list_autosaves, read_autosave_source, get_recent_albums, add_recent_album,
    remove_recent_album, clear_recent_albums, DEFAULT_AUTOSAVE_MINUTES,
)
from SAAppPaths import get_config_value

import platform
from datetime import datetime
from AlbumInfoDlg import AlbumInfoDlg

from RichTextStampDlg import RichTextStampDlg
import logging

log = logging.getLogger(__name__)

# Set up gettext localization
_ = translator('MainWindow')   # follows live language changes

FILE_FORMAT_VERSION = "1.0"   # unchanged: the optional additions below are ignored by older versions

# Clipboard format: the album XML of the copied items
CLIPBOARD_MIME_TYPE = "application/x-stampalbum-items"
PASTE_OFFSET = 20.0


def _to_int(text, default=0) -> int:
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return default


class Window(QMainWindow):
    """Main application window managing UI layout, actions, and user interactions."""

    def __init__(self, parent=None):
        """Initialize the main window and UI components."""
        super().__init__(parent)
        self.setWindowTitle("Stamp album")

        # Album metadata storage
        self.album_metadata = {
            "creation_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "author": "",
            "language": "fr",
            "os": f"{platform.system()} {platform.release()}",
            "page_count": 0,
            "stamp_count": 0
        }

        self.base_dir = self._get_app_dir()
        self.images_dir = self._get_resource_dir("Images")

        icon_path = self.images_dir / "stamp_book.png"
        if icon_path.exists():
            self.setWindowIcon(QtGui.QIcon(str(icon_path)))
        else:
            self.setWindowIcon(QtGui.QIcon('stamp_book.png'))

        # Set initial main window dimensions
        self.resize(900, 850)

        # Track page count and recent stamp dialog selections
        self.pageCount = 0
        self.lastStampObj = {}
        self.lastStampObj['country'] = None
        self.lastStampObj['type'] = None
        self.lastStampObj['nbr'] = None
        self.lastStampObj['year'] = None

        # Central tab widget containing album pages
        self.tabs = QTabWidget()
        palette = self.tabs.palette()
        palette.setColor(self.tabs.backgroundRole(), Qt.GlobalColor.lightGray)
        self.tabs.setPalette(palette)
        self.tabs.resize(300, 200)

        # Connect tab switching to update zoom display
        self.tabs.currentChanged.connect(self.onTabChanged)

        self.currentAlbumName = ""      # full path of the album, with its .sta extension
                                        # (without extension after an import, until saved)
        self._restored_unsaved = False  # True after restoring an autosave, until saved
        self._structure_modified = False  # pages added/removed/moved, page setup, album info

        # Translated texts of menus/actions, re-applied on a live language change
        self._i18n = []

        # Initialize UI elements and action bindings
        self._createActions()
        self._applySuiteIcons()
        self._createMenuBar()
        self._createToolBars()
        self._connectActions()

        # Create an initial default page
        self.newPage(None, True)

        self.tabs.setMovable(True)
        # Connect tab moving signal to properly rename "Page 1, Page 2..."
        self.tabs.tabBar().tabMoved.connect(self.renameTabs)
        self.tabs.tabBar().tabMoved.connect(lambda *_args: self._markModified())
        self.setCentralWidget(self.tabs)

        self.updatePageFormatStatus()   # format of the first page in the status bar

        # Periodic automatic recovery copy (see AlbumFiles.py)
        self.autosaveTimer = QTimer(self)
        self.autosaveTimer.timeout.connect(self.autosaveAlbum)
        self._setupAutosave()
        # Offer to restore a recovery copy once the window is displayed
        QTimer.singleShot(0, self._checkAutosaveRecovery)
        # .db and .mdb versions of a country that differ: said once the window is shown
        QTimer.singleShot(800, self._warnCatalogueVersions)

    def is_modified(self) -> bool:
        """
        Check if the currently active album has unsaved changes.
        Iterates over all tab scenes and checks if any QUndoStack is dirty.
        """
        if self._restored_unsaved or self._structure_modified:
            return True
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if hasattr(widget, 'view') and widget.view and widget.view.scene():
                scene = widget.view.scene()
                if hasattr(scene, 'undoStack') and not scene.undoStack.isClean():
                    return True
        return False

    def update_window_title(self):
        """
        Update the main window title using the Qt standard [*] placeholder
        to display the modified state indicator.
        """
        album_name = Path(self.currentAlbumName).name if self.currentAlbumName else _("Untitled Album")
        # The [*] marker is required by Qt to display the modification indicator
        self.setWindowTitle(f"Stamp Album - {album_name}[*]")
        self.setWindowModified(self.is_modified())

    def _tr(self, obj, setter: str, msgid: str):
        """Give a widget or action its translated text and remember it, so that
        retranslateUi() can switch it to another language while the program runs."""
        getattr(obj, setter)(_(msgid))
        self._i18n.append((obj, setter, msgid))
        return obj

    def retranslateUi(self):
        """Apply the current interface language to the whole main window."""
        alive = []
        for obj, setter, msgid in self._i18n:
            if sip.isdeleted(obj):
                continue           # e.g. the button of a deleted page
            getattr(obj, setter)(_(msgid))
            alive.append((obj, setter, msgid))
        self._i18n = alive
        self.updateStatusFile(self.currentAlbumName)
        self.updatePageFormatStatus()
        view = self.getCurrentPage()
        if view is not None and not sip.isdeleted(view) and hasattr(view, "getZoomFactor"):
            self.updateZoomStatus(int(round(view.getZoomFactor() * 100)))
        self.update_window_title()

    def applyLanguage(self, lang: str):
        """Switch the interface language immediately (called after the configuration)."""
        if set_language(lang):
            self.retranslateUi()
        self._checkLanguageAction()

    def _markModified(self):
        """Flag a change that is not recorded in a page undo stack
        (pages added, deleted or reordered, page setup, album information)."""
        self._structure_modified = True
        self.update_window_title()

    def on_modification_changed(self, clean: bool = False):
        """Slot invoked whenever any page's undo stack cleanliness changes."""
        self.renameTabs()
        self.update_window_title()

    def maybe_save(self) -> bool:
        """
        Prompt the user to save unsaved modifications before proceeding.
        Returns:
            bool: True if it is safe to proceed (saved or discarded),
                  False if the user cancelled the action.
        """
        if not self.is_modified():
            return True

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(_("Unsaved Changes"))
        album_label = Path(self.currentAlbumName).name if self.currentAlbumName else _("this album")

        box.setText(
            _("The album '{album}' has been modified.\nDo you want to save your changes before proceeding?").format(
                album=album_label
            )
        )
        box.setStandardButtons(
            QMessageBox.StandardButton.Save |
            QMessageBox.StandardButton.Discard |
            QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QMessageBox.StandardButton.Save)

        # Set localized button labels
        save_btn = box.button(QMessageBox.StandardButton.Save)
        if save_btn:
            save_btn.setText(_("&Save"))
        discard_btn = box.button(QMessageBox.StandardButton.Discard)
        if discard_btn:
            discard_btn.setText(_("&Don't Save"))
        cancel_btn = box.button(QMessageBox.StandardButton.Cancel)
        if cancel_btn:
            cancel_btn.setText(_("&Cancel"))

        choice = box.exec()

        if choice == QMessageBox.StandardButton.Save:
            # Perform save operation and check if the user completed it
            saved = self.saveAlbum()
            # If the user clicks 'Cancel' in the file save dialog
            return saved is not False and not self.is_modified()

        elif choice == QMessageBox.StandardButton.Discard:
            return True

        # User clicked Cancel or closed the message box
        return False

    def _get_app_dir(self) -> Path:
        """
            Determine the root application directory.

            - If running as an EXE: returns the directory containing the executable.
            - If running from Python (.py in a subfolder): traverses to parent directory
              if 'Databases', 'Images', 'Photos' or 'docs' is present, else returns script directory.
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
        """Resolve a resource directory (Images, docs, etc.) from application base or relative directory."""
        res_dir = self.base_dir / folder_name
        if res_dir.exists():
            return res_dir
        return Path(__file__).resolve().parent / folder_name

    # ------------------------------------------------------------------ suite icons
    ACTION_ICONS = {
        "newAction": "new", "openAction": "open", "saveAction": "save", "saveAsAction": "save_as",
        "importAlbumEasyAction": "album_import", "importExcelAlbumAction": "xlsx_import",
        "printPreviewCurrentPageAction": "preview", "printPreviewAllPagesAction": "preview_all",
        "printPDFAction": "pdf", "printAction": "pdf_all", "exitAction": "quit",
        "undoAction": "undo", "redoAction": "redo", "cutAction": "cut", "copyAction": "copy",
        "pasteAction": "paste", "selectAllAction": "select_all",
        "newStampAction": "stamp_db", "newCatalogRichTextStampAction": "stamp_rich_db",
        "newRichTextStampAction": "stamp_rich", "newCustomStampAction": "stamp_custom", "editStampAction": "stamp_edit",
        "alignLeftAction": "align_left", "alignRightAction": "align_right", "alignTopAction": "align_top",
        "alignBottomAction": "align_bottom", "centerHorizontallyAction": "center_h", "centerVerticallyAction": "center_v",
        "distributeHorizontallyAction": "distribute_h", "distributeVerticallyAction": "distribute_v",
        "autoArrangeAction": "auto_arrange",
        "newPageAction": "page_new", "changePageSetupAction": "page_setup", "changeBorderCurrentAction": "border",
        "changeBorderAllAction": "border_all", "drawGridAction": "grid", "reorderPagesAction": "thumbnails",
        "deletePageObjectsAction": "page_clear", "deletePageAction": "page_delete",
        "albumInfoAction": "album_info", "deleteAlbumAction": "album_delete",
        "newTextAction": "text", "newRichTextAction": "rich_text", "newImageAction": "image",
        "newCopyRightAction": "copyright", "newCopyRightAllPagesAction": "copyright_all",
        "newPageNbrAction": "page_number", "newPageNbrAllPagesAction": "page_number_all",
        "newYearToPageAction": "year", "newYearToAllPagesAction": "year_all",
        "setupAppAction": "settings", "helpContentAction": "manual", "aboutAction": "about",
    }
    ACTION_SHORTCUTS = {
        "newAction": QKeySequence.StandardKey.New, "printAction": QKeySequence.StandardKey.Print,
        "exitAction": "Ctrl+Q", "cutAction": QKeySequence.StandardKey.Cut, "copyAction": QKeySequence.StandardKey.Copy,
        "pasteAction": QKeySequence.StandardKey.Paste, "helpContentAction": QKeySequence.StandardKey.HelpContents,
    }

    def _icon(self, name: str) -> QIcon:
        """Icon of the StampOffice set (Images/icons)."""
        return suite_icon(name, self.images_dir)

    def _applySuiteIcons(self):
        """Same icons and shortcuts in every application of the suite."""
        for attr, name in self.ACTION_ICONS.items():
            getattr(self, attr).setIcon(self._icon(name))
        for attr, key in self.ACTION_SHORTCUTS.items():
            getattr(self, attr).setShortcut(QKeySequence(key))

    def _createLanguageMenu(self, parent_menu):
        """Configuration > Language: French / English, applied at once and saved."""
        self.languageMenu = self._tr(parent_menu.addMenu(""), "setTitle", "Language")
        self.languageMenu.setIcon(self._icon("language"))
        self.languageGroup = QActionGroup(self)
        self.languageGroup.setExclusive(True)
        self.languageActions = {}
        for code, label in (("fr", "Français"), ("en", "English")):
            act = QAction(label, self, checkable=True)
            act.triggered.connect(lambda _checked=False, c=code: self.changeLanguageFromMenu(c))
            self.languageGroup.addAction(act)
            self.languageMenu.addAction(act)
            self.languageActions[code] = act
        self._checkLanguageAction()

    def _checkLanguageAction(self):
        act = getattr(self, "languageActions", {}).get(get_language())
        if act is not None:
            act.setChecked(True)

    def changeLanguageFromMenu(self, lang: str):
        """Save the language chosen in the menu and apply it immediately."""
        from SAAppPaths import read_config, write_config
        from StampOfficeCommon import ConfigFile
        parser = read_config()
        if not parser.has_section(ConfigFile.SECTION):
            parser.add_section(ConfigFile.SECTION)
        parser.set(ConfigFile.SECTION, "language", lang)
        try:
            write_config(parser)
        except OSError as e:
            QMessageBox.warning(self, _("Settings"), _("The settings could not be saved:") + f"\n{e}")
        self.applyLanguage(lang)

    def _createMenuBar(self):
        """Construct the main menu bar: File, Edit, the menus of Stamp Album, Configuration, Help
        (the same order and endings in every application of the suite)."""
        menuBar = self.menuBar()

        # File
        fileMenu = self._tr(QMenu(self), "setTitle", "&File")
        menuBar.addMenu(fileMenu)
        fileMenu.addAction(self.newAction)
        fileMenu.addAction(self.openAction)
        self.recentMenu = self._tr(fileMenu.addMenu(""), "setTitle", "Recent albums")
        self.recentMenu.setIcon(self._icon("recent"))
        self.recentMenu.aboutToShow.connect(self._populateRecentMenu)
        fileMenu.addSeparator()
        fileMenu.addAction(self.importAlbumEasyAction)
        fileMenu.addAction(self.importExcelAlbumAction)
        fileMenu.addSeparator()
        fileMenu.addAction(self.saveAction)
        fileMenu.addAction(self.saveAsAction)
        fileMenu.addSeparator()
        fileMenu.addAction(self.printPreviewCurrentPageAction)
        fileMenu.addAction(self.printPreviewAllPagesAction)
        fileMenu.addAction(self.printPDFAction)
        fileMenu.addAction(self.printAction)
        fileMenu.addSeparator()
        fileMenu.addAction(self.exitAction)

        # Edit
        editMenu = self._tr(menuBar.addMenu(""), "setTitle", "&Edit")
        editMenu.addAction(self.undoAction)
        editMenu.addAction(self.redoAction)
        editMenu.addSeparator()
        editMenu.addAction(self.cutAction)
        editMenu.addAction(self.copyAction)
        editMenu.addAction(self.pasteAction)
        editMenu.addSeparator()
        editMenu.addAction(self.selectAllAction)

        # Stamp
        stampMenu = self._tr(menuBar.addMenu(""), "setTitle", "&Stamp")
        stampMenu.addAction(self.newStampAction)
        stampMenu.addAction(self.newCatalogRichTextStampAction)
        stampMenu.addSeparator()
        stampMenu.addAction(self.newRichTextStampAction)
        stampMenu.addAction(self.newCustomStampAction)
        stampMenu.addSeparator()
        stampMenu.addAction(self.editStampAction)

        # Align
        alignMenu = self._tr(menuBar.addMenu(""), "setTitle", "Align")
        alignMenu.addAction(self.alignLeftAction)
        alignMenu.addAction(self.alignRightAction)
        alignMenu.addAction(self.alignTopAction)
        alignMenu.addAction(self.alignBottomAction)
        alignMenu.addSeparator()
        alignMenu.addAction(self.centerHorizontallyAction)
        alignMenu.addAction(self.centerVerticallyAction)
        alignMenu.addSeparator()
        alignMenu.addAction(self.distributeHorizontallyAction)
        alignMenu.addAction(self.distributeVerticallyAction)
        alignMenu.addSeparator()
        alignMenu.addAction(self.autoArrangeAction)

        # Pages
        pageMenu = self._tr(menuBar.addMenu(""), "setTitle", "Pages")
        pageMenu.addAction(self.newPageAction)
        pageMenu.addAction(self.changePageSetupAction)
        pageMenu.addSeparator()
        pageMenu.addAction(self.changeBorderCurrentAction)
        pageMenu.addAction(self.changeBorderAllAction)
        pageMenu.addAction(self.drawGridAction)
        pageMenu.addAction(self.reorderPagesAction)
        pageMenu.addSeparator()
        pageMenu.addAction(self.deletePageObjectsAction)
        pageMenu.addAction(self.deletePageAction)
        pageMenu.addSeparator()
        pageMenu.addAction(self.albumInfoAction)
        pageMenu.addAction(self.deleteAlbumAction)

        # Objects
        objectMenu = self._tr(menuBar.addMenu(""), "setTitle", "Objects")
        objectMenu.addAction(self.newTextAction)
        objectMenu.addAction(self.newRichTextAction)
        objectMenu.addAction(self.newImageAction)
        objectMenu.addSeparator()
        objectMenu.addAction(self.newCopyRightAction)
        objectMenu.addAction(self.newCopyRightAllPagesAction)
        objectMenu.addAction(self.newPageNbrAction)
        objectMenu.addAction(self.newPageNbrAllPagesAction)
        objectMenu.addAction(self.newYearToPageAction)
        objectMenu.addAction(self.newYearToAllPagesAction)

        # Configuration
        configMenu = self._tr(menuBar.addMenu(""), "setTitle", "&Configuration")
        configMenu.addAction(self.setupAppAction)
        self._createLanguageMenu(configMenu)

        # Help
        helpMenu = self._tr(menuBar.addMenu(""), "setTitle", "&Help")
        helpMenu.addAction(self.helpContentAction)
        helpMenu.addSeparator()
        helpMenu.addAction(self.aboutAction)

        # Zoom selector combo box in menu bar
        self.zoomCombo = QComboBox(self)
        self.zoomCombo.addItems(["25%", "50%", "75%", "100%", "125%", "150%", "200%"])
        self.zoomCombo.setCurrentText("100%")
        self.zoomCombo.currentTextChanged.connect(self.onZoomComboChanged)

        # Status bar zoom display widget
        self.statusFileLabel = QLabel(_("No album loaded"), self)
        self.statusPageFormatLabel = QLabel("", self)
        self.statusZoomLabel = QLabel(_("Zoom: {percent}%").format(percent=100), self)

        # Bottom Left: addWidget() places items on the left side
        self.statusBar().addWidget(self.statusFileLabel, 1)

        # Bottom Right: addPermanentWidget() places items on the far right
        self.statusBar().addPermanentWidget(self.statusPageFormatLabel)
        self.statusBar().addPermanentWidget(self.statusZoomLabel)

    def updatePageFormatStatus(self):
        """Update the status bar label displaying the current page format and orientation."""
        scene = self.getCurrentPageScene()
        if hasattr(self, 'statusPageFormatLabel') and self.statusPageFormatLabel and not sip.isdeleted(
                self.statusPageFormatLabel):
            if scene:
                fmt = getattr(scene, 'paper_format', 'A4')
                fmt = _("Letter") if fmt == "Letter" else fmt
                orient = _("Portrait") if scene.pageType == "portrait" else _("Landscape")
                self.statusPageFormatLabel.setText(f"{fmt} - {orient}")
            else:
                self.statusPageFormatLabel.setText("")

    def changeCurrentPageSetup(self):
        """Open the setup dialog to modify orientation, paper size, and border of the active page."""
        scene = self.getCurrentPageScene()
        if not scene:
            return

        current_border_style = None
        for it in scene.items():
            if it.data(0) == "borderGroup":
                current_border_style = it.data(4)
                break

        dlg = PageDlg(
            pageType=scene.pageType,
            paperFormat=getattr(scene, 'paper_format', 'A4'),
            borderStyle=current_border_style,
            marginSize=getattr(scene, 'margin_size_mm', 19.0),
            marginPosition=getattr(scene, 'margin_position', 'left'),
            is_edit=True,
            parent=self
        )

        if dlg.exec() == 1:
            scene.changePageSetup(
                dlg.pageType, dlg.paperFormat, dlg.borderStyle,
                margin_size_mm=dlg.marginSize, margin_position=dlg.marginPosition
            )
            self._markModified()
            self.updatePageFormatStatus()

            # Refresh view rulers and viewport
            view = self.getCurrentPage()
            if view:
                view.viewport().update()

    def selectAll(self):
        """Select all movable elements on the active page."""
        scene = self.getCurrentPageScene()
        if scene:
            for item in scene.items():
                if item.parentItem() is None and str(item.data(0)) != "borderGroup":
                    item.setSelected(True)

    def onZoomComboChanged(self, text: str):
        """Handle zoom dropdown selection change and apply to active viewport."""
        if not text:
            return
        view = self.getCurrentPage()
        if view and not sip.isdeleted(view):
            val = int(text.replace("%", ""))
            factor = val / 100.0
            if abs(view.getZoomFactor() - factor) > 0.001:
                if hasattr(self, 'zoomCombo') and not sip.isdeleted(self.zoomCombo):
                    self.zoomCombo.blockSignals(True)
                view.setZoomFactor(factor)
                if hasattr(self, 'zoomCombo') and not sip.isdeleted(self.zoomCombo):
                    self.zoomCombo.blockSignals(False)

    def updateZoomStatus(self, percent_val: int):
        """Update status bar label and align zoom combo box text safely."""
        # Check if the C++ QLabel is still alive
        if hasattr(self, 'statusZoomLabel') and self.statusZoomLabel is not None:
            if not sip.isdeleted(self.statusZoomLabel):
                self.statusZoomLabel.setText(_("Zoom: {percent}%").format(percent=percent_val))

        # Check if the C++ QComboBox is still alive
        if hasattr(self, 'zoomCombo') and self.zoomCombo is not None:
            if not sip.isdeleted(self.zoomCombo):
                self.zoomCombo.blockSignals(True)
                self.zoomCombo.setCurrentText(f"{percent_val}%")
                self.zoomCombo.blockSignals(False)

    def onTabChanged(self, index: int):
        """Synchronize status bar and combo box display when switching tabs."""
        # QTimer.singleShot defers update to allow Qt to stabilize the UI
        QtCore.QTimer.singleShot(10, self._syncZoomUI)
        self.updatePageFormatStatus()

    def _syncZoomUI(self):
        """Helper to synchronize zoom UI after layout is stabilized."""
        view = self.getCurrentPage()
        if view:
            current_pct = int(view.getZoomFactor() * 100)
            self.updateZoomStatus(current_pct)

    def _createActions(self):
        """Define QAction instances for menus and toolbars."""
        self.newAction = QAction(self)
        self._tr(self.newAction, "setText", "&New Album")

        self.openAction = self._tr(QAction(self), "setText", "&Open...")
        self.openAction.setObjectName("actionOpen")

        self.saveAction = self._tr(QAction(self), "setText", "&Save")
        self.saveAction.setObjectName("actionSave")
        self.saveAction.setShortcut(QKeySequence.StandardKey.Save)

        self.saveAsAction = self._tr(QAction(self), "setText", "Save &As...")
        self.saveAsAction.setObjectName("actionSaveAs")
        self.saveAsAction.setShortcut(QKeySequence.StandardKey.SaveAs)

        self.openAction.setShortcut(QKeySequence.StandardKey.Open)

        self.printAction = self._tr(QAction(self), "setText", "All Pages to PDF...")
        self.printAction.setObjectName("printAction")

        self.printPreviewAllPagesAction = self._tr(QAction(self), "setText", "Preview of All Pages...")
        self.printPreviewAllPagesAction.setObjectName("printPreviewAllPagesAction")

        self.printPreviewCurrentPageAction = self._tr(QAction(self), "setText", "Preview of the Current Page...")
        self.printPreviewCurrentPageAction.setObjectName("printPreviewCurrentPageAction")

        self.printPDFAction = self._tr(QAction(self), "setText", "Current Page to PDF...")
        self.printPDFAction.setObjectName("printPDFAction")

        self.exitAction = self._tr(QAction(self), "setText", "&Quit")
        self.exitAction.setObjectName("exitAction")

        self.copyAction = self._tr(QAction(self), "setText", "&Copy")

        self.pasteAction = self._tr(QAction(self), "setText", "&Paste")

        self.cutAction = self._tr(QAction(self), "setText", "C&ut")

        self.newStampAction = self._tr(QAction(self), "setText", "New Stamp from the Catalogue...")
        self.newCustomStampAction = self._tr(QAction(self), "setText", "New Custom Stamp...")
        self.editStampAction = self._tr(QAction(self), "setText", "Edit the Stamp...")

        self.newRichTextStampAction = self._tr(QAction(self), "setText", "New Rich Text Stamp...")
        self.newRichTextStampAction.triggered.connect(self.createNewRichTextStamp)

        self.newCatalogRichTextStampAction = self._tr(QAction(self), "setText", "New Rich Text Stamp from the Catalogue...")
        self.newCatalogRichTextStampAction.triggered.connect(self.createNewCatalogRichTextStamp)

        self.newPageAction = self._tr(QAction(self), "setText", "New Page...")

        self.deletePageAction = self._tr(QAction(self), "setText", "Delete the Page...")

        self.deletePageObjectsAction = self._tr(QAction(self), "setText", "Clear the Page...")

        self.drawGridAction = self._tr(QAction(self), "setText", "Grid")

        self.deleteAlbumAction = self._tr(QAction(self), "setText", "Delete the Album...")

        self.newTextAction = self._tr(QAction(self), "setText", "New Text...")

        self.newRichTextAction = self._tr(QAction(self), "setText", "New Rich Text...")

        self.newImageAction = self._tr(QAction(self), "setText", "New Image...")

        self.newCopyRightAction = self._tr(QAction(self), "setText", "Copyright")

        self.newCopyRightAllPagesAction = self._tr(QAction(self), "setText", "Copyright on All Pages")

        self.albumInfoAction = self._tr(QAction(self), "setText", "Album Information...")
        self.albumInfoAction.triggered.connect(self.showAlbumInfo)

        self.newPageNbrAction = self._tr(QAction(self), "setText", "Page Number")

        self.newPageNbrAllPagesAction = self._tr(QAction(self), "setText", "Page Number on All Pages")

        self.newYearToPageAction = self._tr(QAction(self), "setText", "Year")

        self.newYearToAllPagesAction = self._tr(QAction(self), "setText", "Year on All Pages")

        self.alignLeftAction = self._tr(QAction(self), "setText", "Align Left")

        self.alignRightAction = self._tr(QAction(self), "setText", "Align Right")

        self.alignTopAction = self._tr(QAction(self), "setText", "Align Top")

        self.alignBottomAction = self._tr(QAction(self), "setText", "Align Bottom")

        self.distributeVerticallyAction = self._tr(QAction(self), "setText", "Distribute Vertically")

        self.distributeHorizontallyAction = self._tr(QAction(self), "setText", "Distribute Horizontally")

        self.centerHorizontallyAction = self._tr(QAction(self), "setText", "Center Horizontally")

        self.centerVerticallyAction = self._tr(QAction(self), "setText", "Center Vertically")

        self.setupAppAction = self._tr(QAction(self), "setText", "Settings...")

        self.helpContentAction = self._tr(QAction(self), "setText", "User Manual")

        self.aboutAction = self._tr(QAction(self), "setText", "About Stamp Album")

        self.undoAction = self._tr(QAction(self), "setText", "&Undo")
        self.undoAction.setShortcut(QKeySequence.StandardKey.Undo)
        self.undoAction.triggered.connect(self.undo)

        self.redoAction = self._tr(QAction(self), "setText", "&Redo")
        self.redoAction.setShortcut(QKeySequence.StandardKey.Redo)
        self.redoAction.triggered.connect(self.redo)

        self.autoArrangeAction = self._tr(QAction(self), "setText", "Automatic Layout")

        self.selectAllAction = self._tr(QAction(self), "setText", "Select &All")
        self.selectAllAction.setShortcut(QKeySequence.StandardKey.SelectAll)
        self.selectAllAction.triggered.connect(self.selectAll)

        self.reorderPagesAction = self._tr(QAction(self), "setText", "Page Thumbnails...")
        self.reorderPagesAction.triggered.connect(self.openThumbnails)

        self.changeBorderCurrentAction = self._tr(QAction(self), "setText", "Page Border...")

        self.changeBorderAllAction = self._tr(QAction(self), "setText", "Border of All Pages...")

        self.importAlbumEasyAction = self._tr(QAction(self), "setText", "Import an AlbumEasy Album...")

        self.importExcelAlbumAction = self._tr(QAction(self), "setText", "Import Excel album (.xls)...")

        self.changePageSetupAction = self._tr(QAction(self), "setText", "Page Setup...")
        self.changePageSetupAction.triggered.connect(self.changeCurrentPageSetup)



    def _addToolBar(self, name: str, msgid: str, actions):
        """One toolbar per menu, 24 px icons, in the order of the menus."""
        bar = QToolBar(self)
        bar.setObjectName(name)
        bar.setIconSize(TOOLBAR_SIZE)
        self._tr(bar, "setWindowTitle", msgid)
        for act in actions:
            if act is None:
                bar.addSeparator()
            else:
                bar.addAction(act)
        self.addToolBar(bar)
        return bar

    def _createToolBars(self):
        """Construct application toolbars (first row: File, Edit, Stamp; second row:
        Objects, Align, Pages, Help and the zoom)."""
        self._addToolBar("fileToolBar", "File", [
            self.newAction, self.openAction, self.saveAction, None,
            self.printPreviewCurrentPageAction, self.printPreviewAllPagesAction, self.printPDFAction, self.printAction,
            None, self.exitAction])
        self._addToolBar("editToolBar", "Edit", [
            self.undoAction, self.redoAction, None, self.cutAction, self.copyAction, self.pasteAction])
        self._addToolBar("stampToolBar", "Stamp", [
            self.newStampAction, self.newCatalogRichTextStampAction, self.newRichTextStampAction,
            self.newCustomStampAction, None, self.editStampAction])
        self.addToolBarBreak()
        self._addToolBar("objectToolBar", "Objects", [self.newTextAction, self.newRichTextAction, self.newImageAction])
        self._addToolBar("alignToolBar", "Align", [
            self.alignLeftAction, self.alignRightAction, self.alignTopAction, self.alignBottomAction, None,
            self.centerHorizontallyAction, self.centerVerticallyAction, None,
            self.distributeHorizontallyAction, self.distributeVerticallyAction, None, self.autoArrangeAction])
        # "Delete the Album" stays in the Pages menu only: too heavy for a toolbar button
        self._addToolBar("pageToolBar", "Pages", [
            self.newPageAction, None, self.changeBorderCurrentAction, self.changeBorderAllAction,
            self.drawGridAction, self.reorderPagesAction, None, self.deletePageObjectsAction, self.deletePageAction])
        self._addToolBar("helpToolBar", "Help", [self.setupAppAction, self.helpContentAction, self.aboutAction])

        zoomToolBar = QToolBar(self)
        zoomToolBar.setObjectName("zoomToolBar")
        self._tr(zoomToolBar, "setWindowTitle", "Zoom")
        zoomToolBar.addWidget(self.zoomCombo)
        self.addToolBar(zoomToolBar)

    def _connectActions(self):
        """Connect UI actions to their respective handler functions."""
        self.newAction.triggered.connect(self.newFile)
        self.openAction.triggered.connect(self.openAlbumFile)
        self.saveAction.triggered.connect(self.saveAlbum)
        self.saveAsAction.triggered.connect(self.saveAlbumAs)
        self.printAction.triggered.connect(self.printAllPagesPDF)
        self.printPDFAction.triggered.connect(self.printPagePDF)
        self.printPreviewAllPagesAction.triggered.connect(self.printPreviewAllPages)
        self.printPreviewCurrentPageAction.triggered.connect(self.printPreviewCurrentPage)
        self.exitAction.triggered.connect(self.exitApp)

        self.copyAction.triggered.connect(self.copy)
        self.cutAction.triggered.connect(self.cut)
        self.pasteAction.triggered.connect(self.paste)

        self.alignBottomAction.triggered.connect(self.alignBottom)
        self.alignTopAction.triggered.connect(self.alignTop)
        self.alignLeftAction.triggered.connect(self.alignLeft)
        self.alignRightAction.triggered.connect(self.alignRight)
        self.distributeHorizontallyAction.triggered.connect(self.distributeHorizontally)
        self.distributeVerticallyAction.triggered.connect(self.distributeVertically)
        self.centerVerticallyAction.triggered.connect(self.centerVertically)
        self.centerHorizontallyAction.triggered.connect(self.centerHorizontally)

        self.setupAppAction.triggered.connect(self.configApp)

        self.newStampAction.triggered.connect(self.createNewStamp)
        self.newCustomStampAction.triggered.connect(self.createNewCustomStamp)
        self.editStampAction.triggered.connect(self.editStamp)

        self.newPageAction.triggered.connect(self.newPageFromMenu)
        self.deletePageAction.triggered.connect(self.deleteCurrentPage)
        self.deletePageObjectsAction.triggered.connect(self.clearPageObjects)
        self.drawGridAction.triggered.connect(self.gridOnOff)
        self.deleteAlbumAction.triggered.connect(self.deleteAlbum)

        self.newTextAction.triggered.connect(self.createText)
        self.newRichTextAction.triggered.connect(self.createRichText)
        self.newCopyRightAction.triggered.connect(self.newCopyRight)
        self.newCopyRightAllPagesAction.triggered.connect(self.newCopyRightAllPages)
        self.newImageAction.triggered.connect(self.newImage)
        #self.newBorderAction.triggered.connect(self.newBorder)
        self.newPageNbrAction.triggered.connect(self.newPageNbr)
        self.newPageNbrAllPagesAction.triggered.connect(self.newPageNbrAllPages)
        self.newYearToPageAction.triggered.connect(self.addYearToPage)
        self.newYearToAllPagesAction.triggered.connect(self.addYearToAllPages)

        self.aboutAction.triggered.connect(self.about)
        self.helpContentAction.triggered.connect(self.help)
        self.autoArrangeAction.triggered.connect(self.autoArrangeStamps)

        self.changeBorderCurrentAction.triggered.connect(self.changeBorderCurrentPage)
        self.changeBorderAllAction.triggered.connect(self.changeBorderAllPages)
        self.importAlbumEasyAction.triggered.connect(self.importAlbumEasy)
        self.importExcelAlbumAction.triggered.connect(self.importExcelAlbum)


    def closeEvent(self, event: QtGui.QCloseEvent):
        """
        Intercept application close events.
        If dirty: prompt the user to Save, Discard, or Cancel.
        If clean: close immediately without prompting.
        """
        if self.maybe_save():
            self.autosaveTimer.stop()
            remove_autosave(self.currentAlbumName)
            event.accept()
        else:
            event.ignore()

    def updateStatusFile(self, file_path: str = ""):
        """Update the bottom-left status bar label with the active album file name."""
        if hasattr(self, 'statusFileLabel') and self.statusFileLabel and not sip.isdeleted(self.statusFileLabel):
            if file_path:
                display_name = Path(file_path).name
                self.statusFileLabel.setText(f"{_('Album:')} {display_name}")
                self.statusFileLabel.setToolTip(str(file_path))
            else:
                self.statusFileLabel.setText(_("No album loaded"))
                self.statusFileLabel.setToolTip("")

    def countTotalStamps(self) -> int:
        """Count the total number of stamps across all album pages."""
        total = 0
        for x in range(self.tabs.count()):
            widget = self.tabs.widget(x)
            if hasattr(widget, 'view') and widget.view and widget.view.scene():
                scene = widget.view.scene()
                for item in scene.items():
                    if item.parentItem() is None and item.data(0) in ("stampGroup", "richTextStampGroup"):
                        total += 1
        return total

    def showAlbumInfo(self):
        """Open the Album Info dialog to display and edit metadata."""
        self.album_metadata["page_count"] = self.tabs.count()
        self.album_metadata["stamp_count"] = self.countTotalStamps()
        self.album_metadata["os"] = f"{platform.system()} {platform.release()}"

        dlg = AlbumInfoDlg(self.album_metadata, self)
        if dlg.exec() == 1:
            previous = dict(self.album_metadata)
            self.album_metadata = dlg.get_metadata()
            if self.album_metadata != previous:
                self._markModified()
            new_lang = self.album_metadata.get("language", "fr")

            # Répercuter la langue sur toutes les scènes de l'album
            for i in range(self.tabs.count()):
                widget = self.tabs.widget(i)
                if hasattr(widget, 'view') and widget.view and widget.view.scene():
                    widget.view.scene().album_language = new_lang

    def undo(self):
        """Undo the last action on the active page."""
        scene = self.getCurrentPageScene()
        if scene and hasattr(scene, "undoStack"):
            scene.undoStack.undo()

    def redo(self):
        """Redo the last undone action on the active page."""
        scene = self.getCurrentPageScene()
        if scene and hasattr(scene, "undoStack"):
            scene.undoStack.redo()

    def exitApp(self):
        """Close the main window."""
        self.close()

    def newPage(self, _pageType=None, border=None, paper_format=None, margin_size=None, margin_position=None):
        """Create and append a new album page tab."""
        border_style = None

        if _pageType is not None and (_pageType == 'portrait' or _pageType == 'landscape'):
            self.pageType = _pageType
        else:
            self.pageType = "portrait"
            pDlg = PageDlg(parent=self)
            res = pDlg.exec()
            if res == 1:
                if pDlg.pageType == "portrait":
                    self.pageType = "portrait"
                    border = True
                else:
                    self.pageType = "landscape"
                    border = True
                border_style = pDlg.borderStyle
                paper_format = pDlg.paperFormat
                margin_size = pDlg.marginSize
                margin_position = pDlg.marginPosition
            else:
                return None

        # Safe instantiation with fallback default values
        page = Page(
            self.pageType,
            border=border,
            paper_format=paper_format,
            border_style=border_style,
            margin_size_mm=margin_size,
            margin_position=margin_position
        )
        page.album_language = self.album_metadata.get("language", "fr")

        # Track modifications whenever any command is pushed, undone, or redone
        page.undoStack.cleanChanged.connect(self.on_modification_changed)

        view = GraphicsView(page)
        view.copyHandler = self.copy      # Ctrl+C / Ctrl+V of the view use the album format
        view.pasteHandler = self.paste
        view.scrollContentsBy(0, 0)
        view.zoomChanged.connect(self.updateZoomStatus)

        tab1 = QWidget()
        tab1.view = view

        layout = QGridLayout(tab1)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        from GraphicsView import RulerWidget
        h_ruler = RulerWidget(view, Qt.Orientation.Horizontal)
        v_ruler = RulerWidget(view, Qt.Orientation.Vertical)

        view.zoomChanged.connect(lambda x: h_ruler.update())
        view.zoomChanged.connect(lambda x: v_ruler.update())

        btn_clear = QPushButton("×")
        btn_clear.setFixedSize(20, 20)
        self._tr(btn_clear, "setToolTip", "Clear guides")
        btn_clear.setStyleSheet("border: 1px solid #ccc; background: #e0e0e0; font-weight: bold; color: #555;")
        btn_clear.clicked.connect(page.clearGuides)

        layout.addWidget(btn_clear, 0, 0)
        layout.addWidget(h_ruler, 0, 1)
        layout.addWidget(v_ruler, 1, 0)
        layout.addWidget(view, 1, 1)

        tab1.setLayout(layout)
        palette = tab1.palette()
        palette.setColor(tab1.backgroundRole(), Qt.GlobalColor.lightGray)
        tab1.setPalette(palette)

        self.pageCount = self.pageCount + 1

        self.tabs.blockSignals(True)
        tab_title = f"Page {self.tabs.count() + 1}"
        currentPage = self.tabs.addTab(tab1, tab_title)
        self.tabs.setCurrentIndex(currentPage)
        self.tabs.blockSignals(False)

        self.zoomCombo.blockSignals(True)
        view.setZoomFactor(1.0)
        self.zoomCombo.setCurrentText("100%")
        self.zoomCombo.blockSignals(False)

        # Refresh the window title and dirty indicator for the new layout
        self.update_window_title()
        return page

    def newPageFromMenu(self):
        """'New Page' menu/toolbar action: ask for the page setup, flag the album as modified."""
        if self.newPage() is not None:
            self._markModified()

    def clearPageObjects(self):
        """Clear all graphic items on the current active page."""
        qm = QMessageBox(self)
        qm.setIcon(QMessageBox.Icon.Question)
        qm.setWindowTitle(_('Delete all objects'))
        qm.setText(_("Are you sure you want clear the current page?"))
        qm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)

        # Translate buttons
        yes_btn = qm.button(QMessageBox.StandardButton.Yes)
        if yes_btn:
            yes_btn.setText(_("&Yes"))

        no_btn = qm.button(QMessageBox.StandardButton.No)
        if no_btn:
            no_btn.setText(_("&No"))

        ret = qm.exec()

        if ret == QMessageBox.StandardButton.Yes:
            scene = self.getCurrentPageScene()
            if scene:
                scene.clearPage()

    def deleteCurrentPage(self):
        """Remove the active page tab from the album."""
        qm = QMessageBox(self)
        qm.setIcon(QMessageBox.Icon.Question)
        qm.setWindowTitle(_('Delete current page'))
        qm.setText(_("Are you sure you want to delete the current page?"))
        qm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)

        # Translate buttons
        yes_btn = qm.button(QMessageBox.StandardButton.Yes)
        if yes_btn:
            yes_btn.setText(_("&Yes"))

        no_btn = qm.button(QMessageBox.StandardButton.No)
        if no_btn:
            no_btn.setText(_("&No"))

        ret = qm.exec()

        if ret == QMessageBox.StandardButton.No:
            return
        if self.tabs.count() > 0:
            index = self.tabs.currentIndex()
            widget = self.tabs.widget(index)
            self.tabs.removeTab(index)
            self._disposePageWidget(widget)
            self._markModified()
            self.renameTabs()

    def deleteAllPages(self):
        """Remove all pages from the tab widget and free their memory."""
        while self.tabs.count() > 0:
            widget = self.tabs.widget(0)
            self.tabs.removeTab(0)
            self._disposePageWidget(widget)
        self.pageCount = 0
        self.currentAlbumName = ""
        self._structure_modified = False
        self.updateStatusFile("")

    def _disposePageWidget(self, widget):
        """Destroy a page tab that has been removed from the tab widget.

        QTabWidget.removeTab() only hides the page: the widget, its view, its scene,
        every picture and the undo history stayed in memory until the program closed.
        """
        if widget is None:
            return
        view = getattr(widget, "view", None)
        scene = view.scene() if view is not None and not sip.isdeleted(view) else None
        if scene is not None:
            if hasattr(scene, "undoStack"):
                try:
                    scene.undoStack.cleanChanged.disconnect(self.on_modification_changed)
                except TypeError:
                    pass
                scene.undoStack.clear()   # releases deleted/added items kept for undo
            scene.clear()                 # deletes the graphic items and their pictures
        widget.view = None
        widget.deleteLater()
        if scene is not None:
            scene.deleteLater()

    def deleteAlbum(self):
        """
        Delete the whole album: all the pages are removed and an empty album is
        started. When the album is saved on disk, its file can also be moved to the
        recycle bin (option, unchecked by default: the file can be recovered).
        """
        qm = QMessageBox(self)
        qm.setIcon(QMessageBox.Icon.Question)
        qm.setWindowTitle(_('Delete album'))
        qm.setText(_("Are you sure you want to delete the entire album?"))
        qm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        qm.setDefaultButton(QMessageBox.StandardButton.No)

        # Translate buttons
        yes_btn = qm.button(QMessageBox.StandardButton.Yes)
        if yes_btn:
            yes_btn.setText(_("&Yes"))

        no_btn = qm.button(QMessageBox.StandardButton.No)
        if no_btn:
            no_btn.setText(_("&No"))

        album_file = Path(self.currentAlbumName) if self.currentAlbumName else None
        trash_box = None
        if album_file is not None and self._hasAlbumExtension(str(album_file)) and album_file.is_file():
            trash_box = QCheckBox(_("Also move the file '{name}' to the recycle bin").format(name=album_file.name))
            qm.setCheckBox(trash_box)

        if qm.exec() != QMessageBox.StandardButton.Yes:
            return

        if trash_box is not None and trash_box.isChecked():
            # QFile.moveToTrash: recycle bin of Windows / trash of macOS and Linux
            result = QtCore.QFile.moveToTrash(str(album_file))
            moved = result[0] if isinstance(result, tuple) else bool(result)   # PyQt6: (ok, path)
            if not moved:
                QMessageBox.warning(self, _("Delete album"),
                                    _("The file could not be moved to the recycle bin:") + f"\n{album_file}")
                return
            remove_recent_album(str(album_file))

        # Empty album: no file name, nothing to save
        remove_autosave(self.currentAlbumName)
        self.deleteAllPages()
        self.newPage("portrait", True)
        self.currentAlbumName = ""
        self._restored_unsaved = False
        for x in range(self.tabs.count()):
            scene = self.tabs.widget(x).view.scene()
            scene.undoStack.clear()
        self.updateStatusFile("")
        self.update_window_title()
        self.renameTabs()


    def newFile(self):
        """Clear existing pages and start a fresh album file after confirming unsaved changes."""
        # Ensure unsaved modifications are resolved first
        if not self.maybe_save():
            return

        remove_autosave(self.currentAlbumName)
        self._restored_unsaved = False
        self.deleteAllPages()
        self.newPage(None, True)
        self.currentAlbumName = ""
        self.updateStatusFile("")
        self.setWindowModified(False)
        self.update_window_title()

    def createRichText(self):
        """Create a new rich text block on the current active page."""
        scene = self.getCurrentPageScene()
        if scene and hasattr(scene, "addRichText"):
            scene.addRichText()

    def createNewRichTextStamp(self):
        """Open the Rich Text Stamp dialog to insert a custom-styled stamp item."""
        scene = self.getCurrentPageScene()
        if scene:
            dlg = RichTextStampDlg(scene=scene, parent=self)
            dlg.exec()

    def createNewCatalogRichTextStamp(self):
        """Open catalog rich text stamp dialog to create formatted stamps from database."""
        scene = self.getCurrentPageScene()
        if scene:
            dlg = CatalogRichTextStampDlg(self.lastStampObj, scene, self)
            if dlg.exec() == 1:
                # Update lastStampObj for convenience on next insertion
                if dlg.yearsList.currentItem():
                    self.lastStampObj['year'] = dlg.yearsList.currentItem().text()
                self.lastStampObj['type'] = dlg.stampTypeCombo.currentText()
                self.lastStampObj['country'] = dlg.currentCountry
                self.lastStampObj['nbr'] = dlg.currentStampNbr

    def newPageNbr(self):
        """Add a page number to the current page."""
        scene = self.getCurrentPageScene()
        if scene:
            scene.newPageNbr()

    def newPageNbrAllPages(self):
        """Prompt user and apply page numbers across all album pages."""
        textLabel = QGraphicsTextItem("")
        textLabelFont = textLabel.font()
        textLabelFont.setPointSize(8)
        textLabel.setFont(textLabelFont)

        dlg = TextDlg(textLabel)
        res = dlg.exec()
        if res == 1:
            text = dlg.eTXT.toPlainText()
            font = dlg.eTXT.font()
            align = dlg.eTXT.alignment()

            for x in range(0, self.tabs.count().real):
                self.tabs.setCurrentIndex(x)
                scene = self.getCurrentPageScene()
                if scene:
                    scene.addPageNbr(text + " " + str(self.tabs.currentIndex() + 1), font, align)

    def addYearToPage(self):
        """Add a year header to the active page."""
        scene = self.getCurrentPageScene()
        if scene:
            scene.addPageYear()

    def addYearToAllPages(self):
        """Prompt user and apply a year header across all album pages."""
        textLabel = QGraphicsTextItem("")
        textLabelFont = textLabel.font()
        textLabelFont.setPointSize(10)
        textLabelFont.setBold(True)
        textLabel.setFont(textLabelFont)

        dlg = TextDlg(textLabel)
        res = dlg.exec()
        if res == 1:
            text = dlg.eTXT.toPlainText()
            font = dlg.eTXT.font()
            align = dlg.eTXT.alignment()

            for x in range(0, self.tabs.count().real):
                self.tabs.setCurrentIndex(x)
                scene = self.getCurrentPageScene()
                if scene:
                    scene.addYear(text, font, align)

    def openAlbumFile(self):
        """
        Open and deserialize a compressed (.sta) or plain XML album file.
        Safely prompts to save unsaved modifications first, clears the workspace,
        loads pages and metadata, and resets the dirty state across all undo stacks.
        """
        # 1. Prompt user to save current changes if any unsaved work exists
        if not self.maybe_save():
            return

        # 2. Select file before touching any existing album data
        options = QFileDialog.Option.DontUseNativeDialog
        fileName, _filter = QFileDialog.getOpenFileName(
            self, _("Open Album file"), "", _("Album Files (*.sta)"), options=options
        )
        if not fileName:
            return
        self.loadAlbumFromPath(fileName)

    def loadAlbumFromPath(self, fileName: str, album_name: str = None) -> bool:
        """
        Load an album file without asking anything (used by Open, Recent albums
        and autosave recovery). album_name is the name given to the loaded album
        (default: fileName); returns True on success.
        """
        # 3. Read and parse XML document using safe context management
        try:
            if fileName.lower().endswith(".sta"):
                with gzip.open(fileName, "rb") as f:
                    mytree = ET.parse(f)
            else:
                with open(fileName, "r", encoding="utf-8") as f:
                    mytree = ET.parse(f)
            myroot = mytree.getroot()
        except Exception as e:
            QMessageBox.critical(
                self,
                _("Error Opening File"),
                "{msg}\n{error}".format(
                    msg=_("Failed to open or parse album file:"),
                    error=str(e)
                )
            )
            return False

        # 4. Clear current workspace now that reading has succeeded
        remove_autosave(self.currentAlbumName)
        self.deleteAllPages()
        self.currentAlbumName = fileName if album_name is None else album_name
        self._restored_unsaved = False
        self.updateStatusFile(self.currentAlbumName)

        # 5-6. Metadata and pages. A damaged or unexpected file must not crash the
        # program: what could be read is kept, under no file name, so that the
        # damaged file cannot be overwritten by mistake.
        try:
            self._readAlbumContent(myroot)
            load_error = None
        except Exception as e:  # noqa: BLE001 - any error in a damaged file
            load_error = e

        # 7. Apply album language to all newly created scenes
        album_lang = self.album_metadata.get("language", "fr")
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if hasattr(widget, "view") and widget.view and widget.view.scene():
                widget.view.scene().album_language = album_lang

        # 8. Loaded content is the starting point: empty undo history (Ctrl+Z must
        #    not remove the items that were just read) and clean state
        for x in range(self.tabs.count()):
            widget = self.tabs.widget(x)
            if hasattr(widget, "view") and widget.view and widget.view.scene():
                scene = widget.view.scene()
                if hasattr(scene, "undoStack"):
                    scene.undoStack.clear()

        if load_error is not None:
            if self.tabs.count() == 0:
                self.newPage("portrait", True)
            self.currentAlbumName = ""
            self.updateStatusFile("")
            self._markModified()
            self.renameTabs()
            if self.tabs.count() > 0:
                self.tabs.setCurrentIndex(0)
            QMessageBox.warning(
                self, _("Error Opening File"),
                "{msg}\n{path}\n\n{error}\n\n{hint}".format(
                    msg=_("The album could not be read completely. It may be damaged:"),
                    path=fileName, error=f"{type(load_error).__name__}: {load_error}",
                    hint=_("The pages that could be read are displayed. Use 'Save As' to keep "
                           "them under another name: the original file has not been modified."))
            )
            return False

        # 9. Update UI titles, tab labels, and dirty flag indicators
        self.setWindowModified(False)
        self.update_window_title()
        self.renameTabs()

        # 10. Display the first page if pages were loaded
        if self.tabs.count() > 0:
            self.tabs.setCurrentIndex(0)

        if album_name is None:
            add_recent_album(fileName)
        return True

    def _readAlbumContent(self, myroot):
        """Read the metadata and rebuild the pages of a parsed album file."""
        meta_node = myroot.find("metadata")
        if meta_node is not None:
            self.album_metadata = {
                "creation_date": meta_node.findtext("creation_date", ""),
                "author": meta_node.findtext("author", ""),
                "language": meta_node.findtext("language", "fr"),
                "os": meta_node.findtext("os", f"{platform.system()} {platform.release()}"),
                "page_count": _to_int(meta_node.findtext("page_count", "0")),
                "stamp_count": _to_int(meta_node.findtext("stamp_count", "0"))
            }
        else:
            self.album_metadata = {
                "creation_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "author": "",
                "language": "fr",
                "os": f"{platform.system()} {platform.release()}",
                "page_count": 0,
                "stamp_count": 0
            }

        # Reconstruct pages and graphic items based on file version
        file_version = myroot.attrib.get("version", "0.9")
        if file_version == "0.9":
            self.openOldAlbumFileVersion(myroot)
        else:
            self.openNewAlbumFileVersion(myroot)

    def openOldAlbumFileVersion(self, myroot):
        for it in myroot.findall('page'):
            self.newPage(str(it.attrib.get("type")), False)
            currentPage = self.getCurrentPageScene()
            if not currentPage:
                continue

            textLabelsItems = it.findall('textLabel')
            for textLabel in textLabelsItems:
                label = textLabel.find('label').text
                font = textLabel.find('font')
                bold = font.find('bold').text
                underline = font.find('underline').text
                italic = font.find('italic').text
                strikeOut = font.find('strikeOut').text
                pointSize = font.find('pointSize').text

                myFont = QFont()
                myFont.setBold(self.str_to_bool(bold))
                myFont.setUnderline(self.str_to_bool(underline))
                myFont.setItalic(self.str_to_bool(italic))
                myFont.setStrikeOut(self.str_to_bool(strikeOut))
                myFont.setPointSize(int(pointSize))

                pos = textLabel.find('labelPos')
                x = pos.find('x').text
                y = pos.find('y').text

                currentPage.addTextLabel(label, float(x), float(y), myFont)

            richTextLabelsItems = it.findall('richTextLabel')
            for richLabel in richTextLabelsItems:
                html_element = richLabel.find('html_label')
                html_content = html_element.text if html_element is not None else ""

                pos = richLabel.find('labelPos')
                x = pos.find('x').text if pos is not None and pos.find('x') is not None else 50.0
                y = pos.find('y').text if pos is not None and pos.find('y') is not None else 50.0

                currentPage.addRichText(html_content, float(x), float(y))

            imageItems = it.findall('imageItem')
            for img_node in imageItems:
                pixmap_data = img_node.find('pixmapData')
                if pixmap_data is not None and pixmap_data.text:
                    pixmap = self.bytesToPixmap(pixmap_data.text)

                    if not pixmap.isNull():
                        pos = img_node.find('imagePos')
                        x = float(pos.find('x').text) if pos is not None and pos.find('x') is not None else 50.0
                        y = float(pos.find('y').text) if pos is not None and pos.find('y') is not None else 50.0
                        scale_val = float(img_node.find('scale').text) if img_node.find('scale') is not None else 1.0

                        pixmap_item = ResizablePixmapItem(pixmap)
                        pixmap_item.setPos(x, y)
                        pixmap_item.setScale(scale_val)

                        currentPage.addItem(pixmap_item)

            copyrightLabelsItems = it.findall('labelCopyRight')
            for copyrightLabel in copyrightLabelsItems:
                label = copyrightLabel.find('label').text
                font = copyrightLabel.find('font')
                myFont = QFont()
                myFont.setBold(self.str_to_bool(font.find('bold').text))
                myFont.setUnderline(self.str_to_bool(font.find('underline').text))
                myFont.setItalic(self.str_to_bool(font.find('italic').text))
                myFont.setStrikeOut(self.str_to_bool(font.find('strikeOut').text))
                myFont.setPointSize(int(font.find('pointSize').text))

                pos = copyrightLabel.find('labelPos')
                currentPage.addTextLabel(
                    label, float(pos.find('x').text), float(pos.find('y').text),
                    myFont, Qt.AlignmentFlag.AlignLeft, "labelCopyRight"
                )

            pageNbrLabelsItems = it.findall('labelPageNbr')
            for pageNbrLabel in pageNbrLabelsItems:
                label = pageNbrLabel.find('label').text
                font = pageNbrLabel.find('font')
                myFont = QFont()
                myFont.setBold(self.str_to_bool(font.find('bold').text))
                myFont.setUnderline(self.str_to_bool(font.find('underline').text))
                myFont.setItalic(self.str_to_bool(font.find('italic').text))
                myFont.setStrikeOut(self.str_to_bool(font.find('strikeOut').text))
                myFont.setPointSize(int(font.find('pointSize').text))

                pos = pageNbrLabel.find('labelPos')
                currentPage.addTextLabel(
                    label, float(pos.find('x').text), float(pos.find('y').text),
                    myFont, Qt.AlignmentFlag.AlignLeft, "labelPageNbr"
                )

            yearLabelsItems = it.findall('labelYear')
            for yearLabel in yearLabelsItems:
                label = yearLabel.find('label').text
                font = yearLabel.find('font')
                myFont = QFont()
                myFont.setBold(self.str_to_bool(font.find('bold').text))
                myFont.setUnderline(self.str_to_bool(font.find('underline').text))
                myFont.setItalic(self.str_to_bool(font.find('italic').text))
                myFont.setStrikeOut(self.str_to_bool(font.find('strikeOut').text))
                myFont.setPointSize(int(font.find('pointSize').text))

                pos = yearLabel.find('labelPos')
                currentPage.addTextLabel(
                    label, float(pos.find('x').text), float(pos.find('y').text),
                    myFont, Qt.AlignmentFlag.AlignCenter, "labelYear"
                )

            pageBorderItem = it.findall('borderGroup')
            for border in pageBorderItem:
                pos = border.find('borderPos')
                x = pos.find('x').text
                y = pos.find('y').text
                width1 = border.find('width1').text
                height1 = border.find('height1').text
                border_style = border.attrib.get("style", PageBorder.STYLE_TRIPLE)

                currentPage.addBorder(
                    float(width1), float(height1),
                    float(x), float(y), 0, 0, style=border_style
                )

            stampItems = it.findall('stampGroup')
            for stamp in stampItems:
                pos = stamp.find('stampPos')
                x = pos.find('x').text
                y = pos.find('y').text

                sizeBox = stamp.find('stampBox')
                width = sizeBox.find('width').text
                height = sizeBox.find('height').text
                try:
                    stampBox_width = sizeBox.find('stampBox_width').text
                    stampBox_height = sizeBox.find('stampBox_height').text
                    use_new = 1
                except:
                    use_new = 0

                stampDesc = stamp.find('stampDesc').text or ""
                stampNbr = stamp.find('stampNbr').text
                stampValue = stamp.find('stampValue').text
                pixmapItem = stamp.find('pixmapItem').text

                stamp_obj = Stamp()
                pixmap = self.bytesToPixmap(pixmapItem)

                if use_new == 1:
                    stamp_obj.createStampPixOldVersion(
                        currentPage, str(stampNbr), str(stampValue), str(stampDesc),
                        float(stampBox_width), float(stampBox_height),
                        float(x), float(y), pixmap
                    )
                else:
                    stamp_obj.createStampPixOldVersion(
                        currentPage, str(stampNbr), str(stampValue), str(stampDesc),
                        float(width) * (25.4 / 96.0), float(height) * (25.4 / 96.0),
                        float(x), float(y), pixmap
                    )

    def openNewAlbumFileVersion(self, myroot):
        """Deserialize and reconstruct a complete album structure from XML root element."""
        for it in myroot.findall('page'):
            page_type = str(it.attrib.get("type", "portrait"))
            paper_format = str(it.attrib.get("paper_format", "A4"))

            # Create new page tab without initial default border
            self.newPage(page_type, False, paper_format=paper_format)
            currentPage = self.getCurrentPageScene()
            if not currentPage:
                continue
            self._restorePageContent(it, currentPage)

    def _restorePageContent(self, it, currentPage) -> list:
        """
        Recreate on a scene the items described by one <page> element (also used
        for paste). Returns the created top-level items, from bottom to top.
        Optional data written by recent versions is used when present: font family
        and alignment of text labels, stacking order ('z' / 'zvalue' attributes).
        """
        created = []   # (saved stacking index or None, item)

        def remember(node, item):
            if item is None:
                return
            zvalue = node.get("zvalue")
            if zvalue:
                try:
                    item.setZValue(float(zvalue))
                except ValueError:
                    pass
            created.append((node.get("z"), item))

        # --- Internal helper to restore standard text items ---
        def restore_text_item(label_nodes, label_type, default_x, default_y, default_align, default_pt=10):
            for node in label_nodes:
                text_str = node.findtext('label') or ""
                font_node = node.find('font')

                myFont = QFont()
                if font_node is not None:
                    myFont.setBold(self.str_to_bool(font_node.findtext('bold')))
                    myFont.setUnderline(self.str_to_bool(font_node.findtext('underline')))
                    myFont.setItalic(self.str_to_bool(font_node.findtext('italic')))
                    myFont.setStrikeOut(self.str_to_bool(font_node.findtext('strikeOut')))
                    myFont.setPointSize(_to_int(font_node.findtext('pointSize'), default_pt) or default_pt)
                    family = font_node.findtext('family')
                    if family:
                        myFont.setFamily(family)
                else:
                    myFont.setPointSize(default_pt)

                align = default_align
                align_text = node.findtext('align')
                if align_text:
                    try:
                        align = Qt.AlignmentFlag(int(align_text))
                    except ValueError:
                        align = default_align

                pos_node = node.find('labelPos')
                x = float(pos_node.find('x').text) if pos_node is not None and pos_node.find(
                    'x') is not None and pos_node.find('x').text else default_x
                y = float(pos_node.find('y').text) if pos_node is not None and pos_node.find(
                    'y') is not None and pos_node.find('y').text else default_y

                item = QGraphicsTextItem(text_str)
                item.setFont(myFont)
                item.setData(0, label_type)

                item.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
                item.setFlags(
                    QGraphicsTextItem.GraphicsItemFlag.ItemIsMovable |
                    QGraphicsTextItem.GraphicsItemFlag.ItemIsSelectable
                )

                item.setTextWidth(item.boundingRect().size().width())

                cursor = item.textCursor()
                cursor.select(QTextCursor.SelectionType.Document)
                format = QTextBlockFormat()
                format.setAlignment(align)
                cursor.mergeBlockFormat(format)
                cursor.clearSelection()
                item.setTextCursor(cursor)

                item.setPos(x, y)
                currentPage.addItem(item)
                remember(node, item)

        # --- Restore all text categories ---
        restore_text_item(it.findall('textLabel'), "textLabel", 20.0, 20.0, Qt.AlignmentFlag.AlignCenter)
        restore_text_item(it.findall('labelCopyRight'), "labelCopyRight", 80.0, 1045.0, Qt.AlignmentFlag.AlignLeft,
                          6)
        restore_text_item(it.findall('labelPageNbr'), "labelPageNbr", 600.0, 1045.0, Qt.AlignmentFlag.AlignLeft, 8)
        restore_text_item(it.findall('labelYear'), "labelYear", 350.0, 80.0, Qt.AlignmentFlag.AlignCenter, 10)

        # --- Restore Rich Text Labels ---
        for richLabel in it.findall('richTextLabel'):
            html_element = richLabel.find('html_label')
            html_content = html_element.text if html_element is not None and html_element.text else ""

            pos = richLabel.find('labelPos')
            x = float(pos.find('x').text) if pos is not None and pos.find('x') is not None and pos.find(
                'x').text else 50.0
            y = float(pos.find('y').text) if pos is not None and pos.find('y') is not None and pos.find(
                'y').text else 50.0

            item = QGraphicsTextItem()
            item.setHtml(html_content)

            try:
                text_width = float(richLabel.findtext('text_width', '-1'))
            except ValueError:
                text_width = -1
            item.setTextWidth(text_width if text_width > 0 else -1)
            item.setPos(x, y)
            item.setData(0, "richTextLabel")
            item.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
            item.setFlags(
                QGraphicsTextItem.GraphicsItemFlag.ItemIsMovable |
                QGraphicsTextItem.GraphicsItemFlag.ItemIsSelectable
            )
            currentPage.addItem(item)
            remember(richLabel, item)

        # --- Restore Standalone Images ---
        for img_node in it.findall('imageItem'):
            pixmap_data = img_node.find('pixmapData')
            if pixmap_data is not None and pixmap_data.text:
                pixmap = self.bytesToPixmap(pixmap_data.text)
                if not pixmap.isNull():
                    pos = img_node.find('imagePos')
                    x = float(pos.find('x').text) if pos is not None and pos.find('x') is not None and pos.find(
                        'x').text else 50.0
                    y = float(pos.find('y').text) if pos is not None and pos.find('y') is not None and pos.find(
                        'y').text else 50.0
                    scale_node = img_node.find('scale')
                    scale_val = float(scale_node.text) if scale_node is not None and scale_node.text else 1.0

                    pixmap_item = ResizablePixmapItem(pixmap)
                    pixmap_item.setPos(x, y)
                    pixmap_item.setScale(scale_val)
                    currentPage.addItem(pixmap_item)
                    remember(img_node, pixmap_item)

        # --- Restore Page Borders ---
        for border in it.findall('borderGroup'):
            pos = border.find('borderPos')
            x = float(pos.find('x').text) if pos is not None and pos.find('x') is not None and pos.find(
                'x').text else 0.0
            y = float(pos.find('y').text) if pos is not None and pos.find('y') is not None and pos.find(
                'y').text else 0.0

            width_node = border.find('width1')
            height_node = border.find('height1')
            width1 = float(width_node.text) if width_node is not None and width_node.text else 0.0
            height1 = float(height_node.text) if height_node is not None and height_node.text else 0.0

            border_style = border.attrib.get("style", PageBorder.STYLE_TRIPLE)

            # Direct instantiation to preserve exact saved (x, y) coordinates
            border_item = PageBorder(width1, height1, style=border_style)
            border_item.setPos(x, y)
            currentPage.addItem(border_item)
            remember(border, border_item)

        # --- Restore Stamp Groups (INDENTED AT THE PAGE LEVEL) ---
        for stamp in it.findall('stampGroup'):
            pos = stamp.find('stampPos')
            x = float(pos.find('x').text) if pos is not None and pos.find('x') is not None and pos.find(
                'x').text else 0.0
            y = float(pos.find('y').text) if pos is not None and pos.find('y') is not None and pos.find(
                'y').text else 0.0

            sizeBox = stamp.find('stampBox')
            width = float(sizeBox.find('width').text) if sizeBox is not None and sizeBox.find(
                'width') is not None and sizeBox.find('width').text else 0.0
            height = float(sizeBox.find('height').text) if sizeBox is not None and sizeBox.find(
                'height') is not None and sizeBox.find('height').text else 0.0
            try:
                stampBox_width = float(sizeBox.find('stampBox_width').text)
                stampBox_height = float(sizeBox.find('stampBox_height').text)
                use_new = 1
            except Exception:
                use_new = 0

            desc_node = stamp.find('stampDesc')
            stampDesc = desc_node.text if desc_node is not None and desc_node.text else ""

            nbr_node = stamp.find('stampNbr')
            stampNbr = nbr_node.text if nbr_node is not None and nbr_node.text else ""

            val_node = stamp.find('stampValue')
            stampValue = val_node.text if val_node is not None and val_node.text else ""

            pix_node = stamp.find('pixmapItem')
            pixmapItem = pix_node.text if pix_node is not None and pix_node.text else ""

            stamp_obj = Stamp()
            pixmap = self.bytesToPixmap(pixmapItem)

            if use_new == 1:
                group = stamp_obj.createStampPix(
                    currentPage, str(stampNbr), str(stampValue), str(stampDesc),
                    stampBox_width, stampBox_height,
                    x, y, pixmap
                )
            else:
                group = stamp_obj.createStampPix(
                    currentPage, str(stampNbr), str(stampValue), str(stampDesc),
                    float(width) * (25.4 / 96.0), float(height) * (25.4 / 96.0),
                    x, y, pixmap
                )
            remember(stamp, group)

        # --- Restore Rich Text Stamp Groups ---
        for r_stamp in it.findall('richTextStampGroup'):
            pos = r_stamp.find('stampPos')
            x = float(pos.find('x').text) if pos is not None and pos.find('x') is not None and pos.find(
                'x').text else 50.0
            y = float(pos.find('y').text) if pos is not None and pos.find('y') is not None and pos.find(
                'y').text else 50.0

            desc_node = r_stamp.find('stampDesc')
            desc_html = desc_node.findtext('html', '') if desc_node is not None else ""

            nbr_node = r_stamp.find('stampNbr')
            nbr_html = nbr_node.findtext('html', '') if nbr_node is not None else ""

            val_node = r_stamp.find('stampValue')
            val_html = val_node.findtext('html', '') if val_node is not None else ""

            box_node = r_stamp.find('stampBox')
            width_mm = float(box_node.findtext('width_mm', '25.0')) if box_node is not None else 25.0
            height_mm = float(box_node.findtext('height_mm', '30.0')) if box_node is not None else 30.0

            pix_data = r_stamp.findtext('pixmapData', '')
            pixmap = self.bytesToPixmap(pix_data)

            from Stamp import RichTextStamp
            stamp_helper = RichTextStamp()
            group = stamp_helper.createRichStampPix(
                currentPage,
                nbr_html=nbr_html,
                value_html=val_html,
                desc_html=desc_html,
                boxWidth=width_mm,
                boxHeight=height_mm,
                x=x,
                y=y,
                pixmap=pixmap
            )
            remember(r_stamp, group)

        # Stacking order saved by recent versions (older files: unchanged behaviour)
        if created and all(z is not None for z, _item in created):
            try:
                ordered = [item for _z, item in sorted(created, key=lambda zi: int(zi[0]))]
            except ValueError:
                ordered = [item for _z, item in created]
            for lower, upper in zip(reversed(ordered[:-1]), reversed(ordered[1:])):
                lower.stackBefore(upper)
            return ordered
        return [item for _z, item in created]

    def saveAlbum(self) -> bool:
        """
        Save the album to its current file; asks for a file name only if the
        album has never been saved (or comes from an import / recovery copy).
        Returns True if the album was saved.
        """
        if self.currentAlbumName:
            if self._hasAlbumExtension(self.currentAlbumName):
                return self._writeAlbum(self.currentAlbumName)
            # Name coming from an import (e.g. 'France' from 'France.xls'), or a
            # file that is not a .sta: ask where to save, proposing '<name>.sta'
            return self.saveAlbumAs()
        return self.saveAlbumAs()

    # Kept for compatibility with code calling the former name
    saveAlbumToFile = saveAlbum

    @staticmethod
    def _hasAlbumExtension(path: str) -> bool:
        return bool(path) and Path(path).suffix.lower() == ".sta"

    def _setImportedAlbumName(self, source_file: str):
        """Name the current album after an imported file, without its original
        extension: 'C:/albums/France.xls' -> 'C:/albums/France'. The '.sta'
        extension is added when the album is saved (Save or Save As)."""
        src = Path(source_file)
        self.currentAlbumName = str(src.with_name(src.stem))
        self.updateStatusFile(self.currentAlbumName)

    def saveAlbumAs(self) -> bool:
        """Ask for a file name, then save the album (.sta). Returns True if saved."""
        options = QFileDialog.Option.DontUseNativeDialog
        start_dir = normalize_album_path(self.currentAlbumName) if self.currentAlbumName else ""
        fileName, _filter = QFileDialog.getSaveFileName(
            self, _("Save Album"), start_dir, _("Album Files (*.sta)"), options=options
        )
        if not fileName:
            return False  # User cancelled the file save dialog
        return self._writeAlbum(normalize_album_path(fileName))

    def _writeAlbum(self, fileName: str) -> bool:
        """
        Serialize the album and write it safely: temporary file, previous version
        kept as '<album>.sta.bak', then replacement. On error the existing album
        is left untouched and a message is shown.
        """
        root = self._buildAlbumXml()
        try:
            write_album_file(root, fileName, make_backup=True)
        except OSError as e:
            QMessageBox.critical(
                self, _("Save Error"),
                "{msg}\n{path}\n\n{error}".format(
                    msg=_("The album could not be saved. The previous version of the file is unchanged."),
                    path=fileName, error=str(e))
            )
            return False

        previous_name = self.currentAlbumName
        self.currentAlbumName = fileName
        self._restored_unsaved = False
        self._structure_modified = False
        self.updateStatusFile(fileName)
        remove_autosave(previous_name)
        remove_autosave(fileName)
        add_recent_album(fileName)

        # 1. Mark every page's undo stack as clean and synchronized with disk
        for x in range(self.tabs.count()):
            widget = self.tabs.widget(x)
            if hasattr(widget, 'view') and widget.view and widget.view.scene():
                widget.view.scene().undoStack.setClean()

        # 2. Reset the window dirty flag and update UI indicators
        self.setWindowModified(False)
        self.update_window_title()
        self.renameTabs()
        return True

    def _itemToXml(self, page, item, stack_index=None):
        """Append the XML element of one top-level item to a <page> element.
        stack_index (0 = bottom) and a non-zero Z value are stored as optional
        attributes, so that the stacking order is restored on loading."""
        elem = None
        if item.type().real == 8:
            par = item.parentItem()
            if par is None:
                item_type = item.data(0) or "textLabel"
                textLbl = elem = ET.SubElement(page, item_type)

                if item_type == "richTextLabel":
                    ET.SubElement(textLbl, "html_label").text = item.toHtml()
                    # Optional (ignored by older versions): wrapping width of the text
                    if item.textWidth() > 0:
                        ET.SubElement(textLbl, "text_width").text = str(item.textWidth())
                else:
                    ET.SubElement(textLbl, "label").text = item.toPlainText()

                    font = ET.SubElement(textLbl, "font")
                    ET.SubElement(font, "bold").text = str(item.font().bold())
                    ET.SubElement(font, "underline").text = str(item.font().underline())
                    ET.SubElement(font, "italic").text = str(item.font().italic())
                    ET.SubElement(font, "strikeOut").text = str(item.font().strikeOut())
                    ET.SubElement(font, "pointSize").text = str(item.font().pointSize())
                    # Optional additions (ignored by older versions)
                    ET.SubElement(font, "family").text = item.font().family()
                    alignment = item.document().firstBlock().blockFormat().alignment()
                    ET.SubElement(textLbl, "align").text = str(int(alignment.value))

                pos = ET.SubElement(textLbl, "labelPos")
                ET.SubElement(pos, "x").text = str(item.x())
                ET.SubElement(pos, "y").text = str(item.y())

        elif item.type().real == 7:
            par = item.parentItem()
            if par is None:
                img_node = elem = ET.SubElement(page, "imageItem")

                pix = item.pixmap()
                ET.SubElement(img_node, "pixmapData").text = str(self.pixmapToBytes(pix))

                pos = ET.SubElement(img_node, "imagePos")
                ET.SubElement(pos, "x").text = str(item.x())
                ET.SubElement(pos, "y").text = str(item.y())
                ET.SubElement(img_node, "scale").text = str(item.scale())

        elif item.type().real == 10 and item.data(0) == "borderGroup":
            border = elem = ET.SubElement(page, item.data(0))
            border_style = item.data(4) or PageBorder.STYLE_TRIPLE
            border.set("style", str(border_style))

            borderItems = item.childItems()
            pos = ET.SubElement(border, "borderPos")
            ET.SubElement(pos, "x").text = str(item.x())
            ET.SubElement(pos, "y").text = str(item.y())
            i = 0
            for borderItem in borderItems:
                if borderItem.type().real == 3:
                    i += 1
                    ET.SubElement(border, "width" + str(i)).text = str(borderItem.data(1))
                    ET.SubElement(border, "height" + str(i)).text = str(borderItem.data(2))

        elif item.type().real == 10 and item.data(0) == "stampGroup":
            stamp = elem = ET.SubElement(page, item.data(0))
            stampItems = item.childItems()

            pos = ET.SubElement(stamp, "stampPos")
            ET.SubElement(pos, "x").text = str(item.x())
            ET.SubElement(pos, "y").text = str(item.y())
            for stampItem in stampItems:
                if stampItem.type().real == 8:
                    ET.SubElement(stamp, stampItem.data(0)).text = stampItem.toPlainText()
                elif stampItem.type().real == 7:
                    pix = stampItem.pixmap()
                    ET.SubElement(stamp, stampItem.data(0)).text = str(self.pixmapToBytes(pix))
                elif stampItem.type().real == 3:
                    size = ET.SubElement(stamp, stampItem.data(0))
                    ET.SubElement(size, "width").text = str(stampItem.boundingRect().width())
                    ET.SubElement(size, "height").text = str(stampItem.boundingRect().height())
                    ET.SubElement(size, "stampBox_width").text = str(int(stampItem.data(1)))
                    ET.SubElement(size, "stampBox_height").text = str(int(stampItem.data(2)))

        elif item.type().real == 10 and item.data(0) == "richTextStampGroup":
            r_stamp = elem = ET.SubElement(page, "richTextStampGroup")
            pos = ET.SubElement(r_stamp, "stampPos")
            ET.SubElement(pos, "x").text = str(item.x())
            ET.SubElement(pos, "y").text = str(item.y())

            for child in item.childItems():
                child_key = str(child.data(0))
                if child_key in ["stampDesc", "stampNbr", "stampValue"]:
                    node = ET.SubElement(r_stamp, child_key)
                    ET.SubElement(node, "html").text = child.toHtml()
                elif child_key == "pixmapItem":
                    pix = child.pixmap()
                    ET.SubElement(r_stamp, "pixmapData").text = str(self.pixmapToBytes(pix))
                elif child_key == "stampBox":
                    box_elem = ET.SubElement(r_stamp, "stampBox")
                    ET.SubElement(box_elem, "width_mm").text = str(child.data(1))
                    ET.SubElement(box_elem, "height_mm").text = str(child.data(2))

        if elem is not None:
            if stack_index is not None:
                elem.set("z", str(stack_index))
            if item.zValue():
                elem.set("zvalue", str(item.zValue()))
        return elem

    def _buildAlbumXml(self) -> ET.Element:
        """Build the XML tree of the whole album (format FILE_FORMAT_VERSION)."""
        root = ET.Element("album", version=FILE_FORMAT_VERSION)

        # Calculate current counts and update active environment
        total_pages = self.tabs.count()
        total_stamps = self.countTotalStamps()
        current_os = f"{platform.system()} {platform.release()}"
        creation_date = self.album_metadata.get("creation_date") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        self.album_metadata["page_count"] = total_pages
        self.album_metadata["stamp_count"] = total_stamps
        self.album_metadata["os"] = current_os
        self.album_metadata["creation_date"] = creation_date

        # Write metadata block to XML root
        meta_elem = ET.SubElement(root, "metadata")
        ET.SubElement(meta_elem, "creation_date").text = str(creation_date)
        ET.SubElement(meta_elem, "author").text = str(self.album_metadata.get("author", ""))
        ET.SubElement(meta_elem, "os").text = str(current_os)
        ET.SubElement(meta_elem, "page_count").text = str(total_pages)
        ET.SubElement(meta_elem, "stamp_count").text = str(total_stamps)
        ET.SubElement(meta_elem, "language").text = str(self.album_metadata.get("language", "fr"))

        for x in range(self.tabs.count()):
            # Read each page directly: the visible tab must not change
            # (the autosave runs while the user is working)
            widget = self.tabs.widget(x)
            view = getattr(widget, "view", None) if widget is not None else None
            currentScene = view.scene() if view else None
            if not currentScene:
                continue

            # Save pageType and paper_format on page element
            paper_fmt = getattr(currentScene, "paper_format", "A4")
            page = ET.SubElement(
                root, "page", name="%s" % x, type="%s" % currentScene.pageType, paper_format="%s" % paper_fmt
            )
            # Bottom-to-top stacking order of the top-level items
            stack = [it for it in currentScene.items(Qt.SortOrder.AscendingOrder) if it.parentItem() is None]
            for index, item in enumerate(stack):
                self._itemToXml(page, item, index)

        return root

    # ------------------------------------------------------------------
    # Automatic recovery copy
    # ------------------------------------------------------------------
    def _autosaveMinutes(self) -> int:
        try:
            return max(0, int(get_config_value("autosave_minutes", str(DEFAULT_AUTOSAVE_MINUTES))))
        except ValueError:
            return DEFAULT_AUTOSAVE_MINUTES

    def _setupAutosave(self):
        """(Re)start the autosave timer from the configuration (0 = disabled)."""
        minutes = self._autosaveMinutes()
        self.autosaveTimer.stop()
        if minutes > 0:
            self.autosaveTimer.start(minutes * 60 * 1000)

    def autosaveAlbum(self):
        """Write a recovery copy of a modified album (the album itself is not touched)."""
        if not self.is_modified():
            return
        try:
            write_autosave(self._buildAlbumXml(), self.currentAlbumName)
            self.statusBar().showMessage(_("Recovery copy saved"), 3000)
        except OSError as e:
            self.statusBar().showMessage(_("Automatic save failed:") + f" {e}", 6000)

    def _warnCatalogueVersions(self):
        """The .db and .mdb versions of a country differ: say it (see CatalogueSync)."""
        from SAAppPaths import get_db_dir
        CatalogueSync.warn_at_start(self, get_db_dir(), _)

    def _checkAutosaveRecovery(self):
        """At startup, offer to restore the recovery copies left by a crash."""
        for autosave_file in list_autosaves():
            source = read_autosave_source(autosave_file)
            label = Path(source).name if source else _("Untitled Album")
            date = datetime.fromtimestamp(autosave_file.stat().st_mtime).strftime("%d/%m/%Y %H:%M")
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle(_("Album recovery"))
            box.setText(_("Stamp Album did not close normally.\n"
                          "A recovery copy of '{album}' dated {date} was found.\n\n"
                          "Do you want to restore it?").format(album=label, date=date))
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            yes_btn = box.button(QMessageBox.StandardButton.Yes)
            if yes_btn:
                yes_btn.setText(_("&Restore"))
            no_btn = box.button(QMessageBox.StandardButton.No)
            if no_btn:
                no_btn.setText(_("&Delete"))
            if box.exec() == QMessageBox.StandardButton.Yes:
                if self.loadAlbumFromPath(str(autosave_file), album_name=source):
                    # Keep the copy until the album is saved; flag the album as modified
                    self._restored_unsaved = True
                    self.update_window_title()
                    self.renameTabs()
                    return   # only one album at a time
            else:
                try:
                    autosave_file.unlink()
                except OSError:
                    pass

    # ------------------------------------------------------------------
    # Recent albums
    # ------------------------------------------------------------------
    def _populateRecentMenu(self):
        self.recentMenu.clear()
        recent = get_recent_albums()
        if not recent:
            empty = self.recentMenu.addAction(_("(empty)"))
            empty.setEnabled(False)
            return
        for i, path in enumerate(recent, start=1):
            action = self.recentMenu.addAction(f"&{i}  {Path(path).name}")
            action.setToolTip(path)
            action.setStatusTip(path)
            action.setEnabled(Path(path).is_file())
            action.triggered.connect(lambda _checked=False, p=path: self.openRecentAlbum(p))
        self.recentMenu.addSeparator()
        self.recentMenu.addAction(_("Clear list"), clear_recent_albums)

    def openRecentAlbum(self, path: str):
        if not Path(path).is_file():
            QMessageBox.warning(self, _("Recent albums"),
                                _("This album no longer exists:") + f"\n{path}")
            remove_recent_album(path)
            return
        if not self.maybe_save():
            return
        self.loadAlbumFromPath(path)

    def printAllPagesPDF(self):
        """Export all album pages into a single PDF document."""
        scenes = self._allScenes()
        if not scenes:
            return

        # Default name next to the album; the user confirms or changes it
        default_name = str(Path(self.currentAlbumName).with_suffix(".pdf")) if self.currentAlbumName else "album.pdf"
        options = QFileDialog.Option.DontUseNativeDialog
        pdf_name, _filter = QFileDialog.getSaveFileName(self, _("Save album as PDF"), default_name,
                                                        "(*.pdf)", options=options)
        if not pdf_name:
            return
        if not pdf_name.lower().endswith(".pdf"):
            pdf_name += ".pdf"
        # (the file dialog has already asked before replacing an existing file)

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(pdf_name)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self._renderScenes(printer, scenes)
        finally:
            QApplication.restoreOverrideCursor()

        if not Path(pdf_name).is_file():
            QMessageBox.critical(self, _("Save album as PDF"),
                                 _("The PDF file could not be written:") + f"\n{pdf_name}")
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(_("Save album as PDF"))
        box.setText(_("{n} page(s) saved in the PDF file:").format(n=len(scenes)) + f"\n{pdf_name}")
        open_btn = box.addButton(_("Open the PDF"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(pdf_name))

    def printPreviewAllPages(self):
        """Open print preview dialog for all pages."""
        # High-resolution printer, sent to the real printer chosen in the dialog
        # (formerly 2 dpi and output forced to PDF with no file name).
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        previewDialog = QPrintPreviewDialog(printer, self)
        previewDialog.paintRequested.connect(self.createPreview)
        previewDialog.exec()

    def createPreview(self, printer):
        """Paint target pages into the QPrintPreviewDialog context."""
        scenes = self._allScenes()
        if scenes:
            self._renderScenes(printer, scenes)

    def _allScenes(self):
        """List scenes of all album pages without changing active displayed tab."""
        scenes = []
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if hasattr(widget, 'view') and widget.view and widget.view.scene():
                scenes.append(widget.view.scene())
        return scenes

    def _renderScenes(self, printer, scenes):
        """
        Render multiple pages into a single document: each page receives its own
        format (A4/Letter) and orientation BEFORE being painted.
        """
        scenes[0].apply_page_layout(printer)
        p = QPainter(printer)
        for x, scene in enumerate(scenes):
            if x > 0:
                scene.apply_page_layout(printer)  # mise en page de la page suivante
                printer.newPage()
            scene.renderToPrinter(p, printer)
        p.end()

    def printPagePDF(self):
        """Export active page to a PDF file."""
        options = QFileDialog.Option.DontUseNativeDialog
        fileName2, _filter = QFileDialog.getSaveFileName(self, _("Save current page"), "album.pdf",
                                                         "(*.pdf)", options=options)
        if not fileName2:
            return
        scene = self.getCurrentPageScene()
        if scene:
            scene.printPagePDF(fileName2)

    def printPreviewCurrentPage(self):
        """Display print preview for the active page."""
        scene = self.getCurrentPageScene()
        if scene:
            scene.printPreview()

    def importFileFromExcel(self):
        pass

    def _copyableItems(self, scene):
        """Selected top-level items that can be copied (not the page frame or guides)."""
        return [it for it in scene.selectedItems()
                if it.parentItem() is None and str(it.data(0)) not in ("borderGroup", "guideLine")]

    def copy(self) -> bool:
        """Copy the selected items to the clipboard, in the album file format
        (every kind of item keeps its fonts, HTML formatting and pictures)."""
        scene = self.getCurrentPageScene()
        if not scene:
            return False
        selected = set(self._copyableItems(scene))
        if not selected:
            return False
        root = ET.Element("stampalbum_clipboard", version=FILE_FORMAT_VERSION)
        page = ET.SubElement(root, "page")
        stack = [it for it in scene.items(Qt.SortOrder.AscendingOrder) if it in selected]
        for index, item in enumerate(stack):
            self._itemToXml(page, item, index)
        mime = QtCore.QMimeData()
        mime.setData(CLIPBOARD_MIME_TYPE, QtCore.QByteArray(ET.tostring(root)))
        QApplication.clipboard().setMimeData(mime)
        # Successive pastes of this copy: 1st one offset by one step, then 2, 3...
        self._paste_state = {"data": None, "scene": None, "count": 0, "first_step": 1}
        return True

    def cut(self):
        """Cut selected scene items to clipboard."""
        scene = self.getCurrentPageScene()
        if scene and self.copy():
            scene.removeItems()
            # After a cut, the first paste on the same page goes back to the same place
            self._paste_state["first_step"] = 0

    def paste(self):
        """Paste the items of the clipboard on the current page (one Ctrl+Z undoes it).
        Objects copied in StampAlbum are pasted as they are; what comes from another
        application becomes an image, a text or a rich text object."""
        scene = self.getCurrentPageScene()
        mime = QApplication.clipboard().mimeData()
        if not scene or mime is None:
            return
        if not mime.hasFormat(CLIPBOARD_MIME_TYPE):
            self.pasteFromOtherApplication(scene, mime)
            return
        data = bytes(mime.data(CLIPBOARD_MIME_TYPE))
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            return

        # Each new paste of the same content on the same page is offset one step
        # further, so that the copies do not pile up on top of each other
        state = getattr(self, "_paste_state", None) or {"first_step": 1}
        if state.get("data") == data and state.get("scene") is scene:
            state["count"] += 1
        else:
            same_page_cut = state.get("data") is None and state.get("first_step") == 0
            state.update(data=data, scene=scene,
                         count=state.get("first_step", 1) if same_page_cut else 1)
        self._paste_state = state
        offset = PASTE_OFFSET * state["count"]
        page_elem = root.find("page")
        if page_elem is None:
            return

        # Rebuild the items on a temporary page, then move them to the real one
        staging = Page(scene.pageType, border=False, paper_format=getattr(scene, "paper_format", None))
        items = self._restorePageContent(page_elem, staging)
        if not items:
            return
        scene.clearSelection()
        scene.undoStack.beginMacro(_("Paste"))
        for item in items:
            staging.removeItem(item)
            item.moveBy(offset, offset)
            scene.addItemWithUndo(item, _("Paste"))
            item.setSelected(True)
        scene.undoStack.endMacro()
        staging.deleteLater()

    # ------------------------------------------------------------------ paste from
    # ------------------------------------------------------------------ other apps
    def _pageSizePx(self, scene):
        return (getattr(scene, "page_width_mm", 210.0) * ClipboardPaste.MM_TO_PX,
                getattr(scene, "page_height_mm", 297.0) * ClipboardPaste.MM_TO_PX)

    def _pastePosition(self, scene, width, height):
        """Top-left corner for a pasted object: centred in the visible part of the
        page, and moved one step further while another object is already there
        (several pastes in a row do not pile up on top of each other)."""
        view = self.getCurrentPage()
        if view is not None:
            center = view.mapToScene(view.viewport().rect().center())
        else:
            center = scene.sceneRect().center()
        page_w, page_h = self._pageSizePx(scene)
        x = min(max(0.0, center.x() - width / 2), max(0.0, page_w - width))
        y = min(max(0.0, center.y() - height / 2), max(0.0, page_h - height))
        taken = {(round(it.x()), round(it.y())) for it in scene.items() if it.parentItem() is None}
        while (round(x), round(y)) in taken:
            x += PASTE_OFFSET
            y += PASTE_OFFSET
        return x, y

    @staticmethod
    def _setMovableText(item, label_type):
        item.setData(0, label_type)
        item.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        item.setFlags(QGraphicsTextItem.GraphicsItemFlag.ItemIsMovable |
                      QGraphicsTextItem.GraphicsItemFlag.ItemIsSelectable)

    def _newPastedTextItem(self, scene, kind, content):
        """Text object (plain text) or rich text object (formatted text)."""
        item = QGraphicsTextItem()
        if kind == "rich":
            item.setHtml(content)
            item.setTextWidth(-1)
            item.setTextWidth(ClipboardPaste.rich_text_width(item, self._pageSizePx(scene)[0]))
            self._setMovableText(item, "richTextLabel")
        else:
            # Same look as a text created with the "Text" tool
            item.setPlainText(content.replace("\r\n", "\n").rstrip("\n"))
            item.setFont(QFont(get_config_value('default_font', 'Arial'), 10))
            item.setTextWidth(item.boundingRect().size().width())
            cursor = item.textCursor()
            cursor.select(QTextCursor.SelectionType.Document)
            block_format = QTextBlockFormat()
            block_format.setAlignment(Qt.AlignmentFlag.AlignLeft)
            cursor.mergeBlockFormat(block_format)
            cursor.clearSelection()
            item.setTextCursor(cursor)
            self._setMovableText(item, "textLabel")
        return item

    def pasteFromOtherApplication(self, scene, mime) -> bool:
        """Paste what another application copied: picture(s) -> image object(s),
        text without formatting -> text object, formatted text -> rich text object."""
        items = []
        page_w, page_h = self._pageSizePx(scene)
        for pixmap in ClipboardPaste.clipboard_pixmaps(mime):
            pixmap, scale = ClipboardPaste.fit_pixmap(pixmap, page_w, page_h)
            item = ResizablePixmapItem(pixmap)
            item.setScale(scale)
            items.append((item, pixmap.width() * scale, pixmap.height() * scale))
        if not items:
            kind, content = ClipboardPaste.clipboard_text(mime)
            if kind is None:
                return False
            item = self._newPastedTextItem(scene, kind, content)
            rect = item.boundingRect()
            items.append((item, rect.width(), rect.height()))

        scene.clearSelection()
        scene.undoStack.beginMacro(_("Paste"))
        for item, width, height in items:
            x, y = self._pastePosition(scene, width, height)
            item.setPos(x, y)
            scene.addItemWithUndo(item, _("Paste"))
            item.setSelected(True)
        scene.undoStack.endMacro()
        return True

    def createNewStamp(self):
        """Open creation dialog to insert a new stamp item."""
        scene = self.getCurrentPageScene()
        if scene:
            stamp = scene.newStamp(self.lastStampObj)
            if stamp is not None:
                self.lastStampObj['year'] = stamp['year']
                self.lastStampObj['type'] = stamp['type']
                self.lastStampObj['country'] = stamp['country']
                self.lastStampObj['nbr'] = stamp['nbr']

    def createNewCustomStamp(self):
        """Open custom stamp creation dialog and place item onto the active scene."""
        scene = self.getCurrentPageScene()
        if scene:
            dlg = CustomStampDlg(scene=scene, parent=self)
            dlg.exec()

    def editStamp(self):
        """Edit currently selected stamp item."""
        scene = self.getCurrentPageScene()
        if scene:
            scene.editObject()

    def about(self):
        """Display custom scrollable 'About' dialog."""
        dlg = AboutDlg(self)
        dlg.exec()

    def help(self):
        """Open user help PDF document in default system viewer."""
        lang = get_language()
        docs_dir = self._get_resource_dir("Help")

        if lang == "fr":
            help_file = docs_dir / "StampAlbum Manuel utilisateur.pdf"
        else:
            help_file = docs_dir / "Stamp Album User Manual.pdf"

        if not help_file.is_file():
            QMessageBox.warning(self, _("Help"), _("Help file not found:") + f"\n{help_file}")
            return
        # Open PDF using default system viewer across Windows, macOS, and Linux
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(help_file)))

    def alignBottom(self):
        scene = self.getCurrentPageScene()
        if scene:
            scene.alignBottom()

    def alignTop(self):
        scene = self.getCurrentPageScene()
        if scene:
            scene.alignTop()

    def alignLeft(self):
        scene = self.getCurrentPageScene()
        if scene:
            scene.alignLeft()

    def alignRight(self):
        scene = self.getCurrentPageScene()
        if scene:
            scene.alignRight()

    def distributeHorizontally(self):
        scene = self.getCurrentPageScene()
        if scene:
            scene.distributeHorizontally()

    def distributeVertically(self):
        scene = self.getCurrentPageScene()
        if scene:
            scene.distributeVertically()

    def centerHorizontally(self):
        scene = self.getCurrentPageScene()
        if scene:
            scene.centerHorizontally()

    def centerVertically(self):
        scene = self.getCurrentPageScene()
        if scene:
            scene.centerVertically()

    def createText(self):
        """Create a new floating text label."""
        scene = self.getCurrentPageScene()
        if scene:
            scene.newLabel()

    def gridOnOff(self):
        """Toggle grid pattern background in active scene."""
        child = self.getCurrentPageScene()
        if child:
            if child.gridOn:
                # Restore plain white background when disabling grid
                child.setBackgroundBrush(QBrush(Qt.GlobalColor.white))
                child.gridOn = False
            else:
                child.setBackgroundBrush(QBrush(self.drawGrid()))
                child.gridOn = True

    def drawGrid(self):
        """Generate grid texture pixmap."""
        self.pixmap = QPixmap(10, 10)
        pixmapWidth = self.pixmap.width() - 1
        painter = QPainter()
        self.pixmap.fill(Qt.GlobalColor.white)

        painter.begin(self.pixmap)
        painter.setPen(Qt.GlobalColor.gray)
        painter.drawLine(0, 0, pixmapWidth, 0)
        painter.drawLine(0, 0, 0, pixmapWidth)
        painter.end()
        return self.pixmap

    def deleteGrid(self):
        """Generate transparent texture pixmap to disable grid."""
        pixmap = QPixmap(10, 10)
        pixmap.fill(Qt.GlobalColor.transparent)
        return pixmap

    def pixmapToBytes(self, pixmap):
        """Encode QPixmap to Base64 PNG string."""
        # Empty pixmap (missing picture) must not cause serialization to fail
        if pixmap is None or pixmap.isNull():
            return ""
        ba = QtCore.QByteArray()
        buff = QtCore.QBuffer(ba)
        buff.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
        if not pixmap.save(buff, "PNG"):
            return ""
        return bytes(ba.toBase64()).decode()

    def bytesToPixmap(self, pixmap_bytes):
        """Decode Base64 PNG string back to QPixmap (QPixmap vide si absent ou illisible)."""
        pixmap = QtGui.QPixmap()
        if not pixmap_bytes:
            return pixmap
        ba = QtCore.QByteArray().fromBase64(pixmap_bytes.encode())
        # Format detected from the data: PNG (all albums written so far) and also
        # JPEG or other formats, so that a later version may store photos as JPEG
        # (3x smaller) without these files showing empty pictures here.
        if not pixmap.loadFromData(ba):
            log.warning("Unreadable image data in album file")
        return pixmap

    def getCurrentPageScene(self):
        """Return QGraphicsScene instance from the active tab widget safely."""
        view = self.getCurrentPage()
        if view:
            return view.scene()
        return None

    def getCurrentPage(self):
        """Return GraphicsView instance from the active tab widget safely."""
        curr_widget = self.tabs.currentWidget()
        if curr_widget and hasattr(curr_widget, "view"):
            return curr_widget.view
        return None

    def mousePressEvent(self, event):
        self._drawing = True
        self.last_point = event.pos()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.last_point = event.pos()

    def mouseDoubleClickEvent(self, event):
        scene = self.getCurrentPageScene()
        if scene:
            scene.editObject()

    def keyPressEvent(self, event):
        """Handle main keyboard shortcuts for deleting or editing items."""
        scene = self.getCurrentPageScene()
        if not scene:
            return

        if event.key() == Qt.Key.Key_Delete:
            qm = QMessageBox()
            ret = qm.question(self, _('Delete Object'), _("Are you sure you want to delete those objects?"),
                              qm.StandardButton.Yes | qm.StandardButton.No)

            if ret == qm.StandardButton.No:
                return
            scene.removeItems()
        elif event.key() == Qt.Key.Key_E:
            scene.editObject()

    def newCopyRight(self):
        """Add copyright text label to current page."""
        scene = self.getCurrentPageScene()
        if scene:
            scene.newCopyRight()

    def newCopyRightAllPages(self):
        """Add copyright text label across all pages."""
        for x in range(0, self.tabs.count().real):
            self.tabs.setCurrentIndex(x)
            scene = self.getCurrentPageScene()
            if scene:
                scene.newCopyRight()

    def newImage(self):
        """Prompt user for image file and add it to the scene."""
        options = QFileDialog.Option.DontUseNativeDialog
        fileName, _filter = QFileDialog.getOpenFileName(self, _("Select picture"), "",
                                                        ("all pictures (*.jpg *.jpeg *.png);;PNG (*.png)"),
                                                        options=options)
        if not fileName:
            return
        scene = self.getCurrentPageScene()
        if scene:
            scene.addImage(fileName)

    def str_to_bool(self, s):
        """Convert string boolean representations to Python bool ('True', 'true', '1'...).
        Unknown or missing values are read as False instead of stopping the loading."""
        return str(s).strip().lower() in ("true", "1", "yes", "oui")

    def configApp(self):
        """Open application configuration dialog."""
        dlg = ConfigDlg()
        if dlg.exec():
            self._setupAutosave()
            # New language: applied at once, no restart needed
            self.applyLanguage(get_config_value("language", get_language()))

    def autoArrangeStamps(self):
        """Trigger harmonious stamp layout distribution on the active page."""
        scene = self.getCurrentPageScene()
        if scene and hasattr(scene, "autoArrangeStamps"):
            scene.autoArrangeStamps()

    def openThumbnails(self):
        """Open contact sheet dialog to visually reorder album pages."""
        from ThumbnailsDlg import ThumbnailsDlg
        dlg = ThumbnailsDlg(self.tabs, self)

        if dlg.exec() == 1:
            new_order = dlg.get_new_order()

            # Check if order actually changed before rebuilding tabs
            if new_order == list(range(self.tabs.count())):
                return

            # Cache existing tab page widgets
            widgets = [self.tabs.widget(i) for i in range(self.tabs.count())]

            # Clear tabs and recreate them in the selected sequence
            self.tabs.blockSignals(True)
            self.tabs.clear()

            for original_index in new_order:
                self.tabs.addTab(widgets[original_index], "")  # Tab text set by renameTabs

            self.tabs.blockSignals(False)

            # Sequentially rename tabs cleanly
            self.renameTabs()
            self._markModified()

            # Display the first tab page after reordering
            if self.tabs.count() > 0:
                self.tabs.setCurrentIndex(0)

    def changeBorderCurrentPage(self):
        """Open border dialog and update border on the active page."""
        scene = self.getCurrentPageScene()
        if not scene: return

        current_style = None
        for item in scene.items():
            if item.data(0) == "borderGroup":
                current_style = item.data(4)
                break

        from BorderDlg import BorderDlg
        dlg = BorderDlg(current_style, self)
        if dlg.exec() == 1:
            new_style = dlg.get_style()
            scene.replaceBorder(new_style)

    def changeBorderAllPages(self):
        """Open border dialog and apply border across ALL pages in the album."""
        if self.tabs.count() == 0: return

        # Read style of active page by default
        current_scene = self.getCurrentPageScene()
        current_style = None
        if current_scene:
            for item in current_scene.items():
                if item.data(0) == "borderGroup":
                    current_style = item.data(4)
                    break

        from BorderDlg import BorderDlg
        dlg = BorderDlg(current_style, self)
        if dlg.exec() == 1:
            new_style = dlg.get_style()

            # Remember the currently displayed tab index to restore it afterwards
            current_index = self.tabs.currentIndex()

            # Apply change to each tab page
            for i in range(self.tabs.count()):
                self.tabs.setCurrentIndex(i)
                scene = self.getCurrentPageScene()
                if scene:
                    scene.replaceBorder(new_style)

            # Restore initially active tab page
            self.tabs.setCurrentIndex(current_index)

    def importAlbumEasy(self):
        """Import an AlbumEasy (.txt) description file, either replacing or appending to the album."""
        options = QFileDialog.Option.DontUseNativeDialog
        fileName, _filter = QFileDialog.getOpenFileName(
            self, _("Import from AlbumEasy"), "", _("AlbumEasy Files (*.txt);;All Files (*)"), options=options
        )
        if not fileName:
            return

        qm = QMessageBox(self)
        qm.setIcon(QMessageBox.Icon.Question)
        qm.setWindowTitle(_("Import AlbumEasy"))
        qm.setText(_("Do you want to replace the actual album ?\n(Choose 'No' to append it)"))
        qm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No |
                              QMessageBox.StandardButton.Cancel)
        for btn, label in ((QMessageBox.StandardButton.Yes, _("&Yes")),
                           (QMessageBox.StandardButton.No, _("&No")),
                           (QMessageBox.StandardButton.Cancel, _("&Cancel"))):
            b = qm.button(btn)
            if b:
                b.setText(label)
        ret = qm.exec()
        if ret == QMessageBox.StandardButton.Cancel:
            return

        replace = ret == QMessageBox.StandardButton.Yes
        if replace:
            if not self.maybe_save():
                return
            self.deleteAllPages()
        first_new_index = self.tabs.count()

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            report = AlbumEasyImporter(self, fileName).run()
        except Exception as e:
            import traceback
            traceback.print_exc()
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, _("Import Error"),
                                 "{msg}\n{error}".format(msg=_("An error occurred:"), error=str(e)))
            if self.tabs.count() == 0:
                self.newPage("portrait", True)
            return
        finally:
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()

        if self.tabs.count() == 0:
            self.newPage("portrait", True)

        # The album takes the name of the imported file (without '.txt')
        if replace or not self.currentAlbumName:
            self._setImportedAlbumName(fileName)
        self._markModified()   # imported pages are not saved yet

        # Apply album language to the new scenes
        album_lang = self.album_metadata.get("language", "fr")
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if hasattr(widget, "view") and widget.view and widget.view.scene():
                widget.view.scene().album_language = album_lang

        self.renameTabs()
        self.update_window_title()
        self.tabs.setCurrentIndex(min(first_new_index, self.tabs.count() - 1))

        # Import report
        lines = [_("{pages} page(s) and {stamps} stamp(s) imported.").format(
            pages=report["pages"], stamps=report["stamps"])]
        if report["missing_images"]:
            lines.append("")
            lines.append(_("Images not found:"))
            lines += ["  • " + p for p in report["missing_images"][:10]]
            if len(report["missing_images"]) > 10:
                lines.append("  …")
        if report["unsupported"]:
            lines.append("")
            lines.append(_("Ignored commands:"))
            lines += ["  • {0} ({1}x)".format(c, n) for c, n in sorted(report["unsupported"].items())]
        if report["notes"]:
            lines.append("")
            lines += ["  • " + str(n) for n in report["notes"]]
        QMessageBox.information(self, _("Import AlbumEasy"), "\n".join(lines))

    def importExcelAlbum(self):
        """Convert an old Excel/VBA stamp album (.xls, one chart sheet per page) into album pages."""
        options = QFileDialog.Option.DontUseNativeDialog
        fileName, _filter = QFileDialog.getOpenFileName(
            self, _("Import Excel album"), "", _("Excel albums (*.xls);;All Files (*)"), options=options
        )
        if not fileName:
            return

        qm = QMessageBox(self)
        qm.setIcon(QMessageBox.Icon.Question)
        qm.setWindowTitle(_("Import Excel album"))
        qm.setText(_("Do you want to replace the actual album ?\n(Choose 'No' to append it)"))
        qm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No |
                              QMessageBox.StandardButton.Cancel)
        for btn, label in ((QMessageBox.StandardButton.Yes, _("&Yes")),
                           (QMessageBox.StandardButton.No, _("&No")),
                           (QMessageBox.StandardButton.Cancel, _("&Cancel"))):
            b = qm.button(btn)
            if b:
                b.setText(label)
        ret = qm.exec()
        if ret == QMessageBox.StandardButton.Cancel:
            return

        replace = ret == QMessageBox.StandardButton.Yes
        if replace:
            if not self.maybe_save():
                return
            self.deleteAllPages()
        first_new_index = self.tabs.count()

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            report = XlsAlbumImporter(self, fileName).run()
        except ImportError:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, _("Import Error"),
                                 _("The 'olefile' module is required:\npip install olefile"))
            if self.tabs.count() == 0:
                self.newPage("portrait", True)
            return
        except Exception as e:
            import traceback
            traceback.print_exc()
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, _("Import Error"),
                                 "{msg}\n{error}".format(msg=_("An error occurred:"), error=str(e)))
            if self.tabs.count() == 0:
                self.newPage("portrait", True)
            return
        finally:
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()

        if self.tabs.count() == 0:
            self.newPage("portrait", True)

        # The album takes the name of the imported file (without '.xls')
        if replace or not self.currentAlbumName:
            self._setImportedAlbumName(fileName)
        self._markModified()   # imported pages are not saved yet

        album_lang = self.album_metadata.get("language", "fr")
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            if hasattr(widget, "view") and widget.view and widget.view.scene():
                widget.view.scene().album_language = album_lang

        self.renameTabs()
        self.update_window_title()
        self.tabs.setCurrentIndex(min(first_new_index, self.tabs.count() - 1))

        lines = [_("{pages} page(s) and {stamps} stamp(s) imported.").format(
            pages=report["pages"], stamps=report["stamps"])]
        if report["no_image"]:
            lines.append(_("{n} stamp(s) without image.").format(n=report["no_image"]))
        if report["warnings"]:
            lines.append("")
            lines += ["  • " + str(w).replace("\n", " ") for w in report["warnings"]]
        lines.append("")
        lines.append(_("Use File > Save to store the converted album as a .sta file."))
        QMessageBox.information(self, _("Import Excel album"), "\n".join(lines))

    def renameTabs(self, *args):
        """Sequentially rename all tabs, appending an asterisk indicator if modified."""
        self.tabs.blockSignals(True)
        for i in range(self.tabs.count()):
            widget = self.tabs.widget(i)
            prefix = ""

            # Check if the page has unsaved modifications
            if hasattr(widget, 'view') and widget.view and widget.view.scene():
                if not widget.view.scene().undoStack.isClean():
                    prefix = "*"

            self.tabs.setTabText(i, f"{prefix}Page {i + 1}")
        self.tabs.blockSignals(False)