"""
Application Language
--------------------
Language of the Stamp Album interface, changeable while the program runs.

Every module gets its translation function with translator('Domain'). The
returned function looks up the message in the catalogue of the *current*
language each time it is called, so after set_language() every text built
from then on (dialogs, messages, menus rebuilt by MainWindow.retranslateUi)
appears in the new language without restarting the program.

Author: Boris du Reau
"""
import gettext

from SAAppPaths import get_config_value, get_locale_dir

_cached_lang = None
_catalogs = {}          # (domain, language) -> gettext translations
_qt_translator = None   # Qt's own texts (standard buttons, file dialogs...)


def get_language():
    """Current interface language (read from the configuration the first time)."""
    global _cached_lang
    if _cached_lang is not None:
        return _cached_lang

    # Default language: "fr" (fault-tolerant reading UTF-8 / cp1252 via AppPaths)
    _cached_lang = get_config_value('language', "fr")
    return _cached_lang


def set_language(lang: str) -> bool:
    """Switch the interface language. Returns True if it actually changed."""
    global _cached_lang
    lang = (lang or "fr").strip()
    if lang == get_language():
        return False
    _cached_lang = lang
    install_qt_translator(lang)
    return True


def _catalog(domain: str, lang: str):
    key = (domain, lang)
    catalog = _catalogs.get(key)
    if catalog is None:
        catalog = gettext.translation(domain, localedir=str(get_locale_dir()),
                                      languages=[lang], fallback=True)
        _catalogs[key] = catalog
    return catalog


def translator(domain: str):
    """Translation function for a gettext domain, following the current language."""
    def _(message: str) -> str:
        return _catalog(domain, get_language()).gettext(message)
    _.domain = domain
    return _


def install_qt_translator(lang: str = None):
    """Translate Qt's own texts (OK, Cancel, Yes, No, file dialogs) into the
    interface language; called at startup and on every language change."""
    global _qt_translator
    from PyQt6.QtCore import QCoreApplication, QLibraryInfo, QTranslator
    app = QCoreApplication.instance()
    if app is None:
        return
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    lang = lang or get_language()
    translator_obj = QTranslator()
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator_obj.load(f"qtbase_{lang}", path):
        app.installTranslator(translator_obj)
        _qt_translator = translator_obj
