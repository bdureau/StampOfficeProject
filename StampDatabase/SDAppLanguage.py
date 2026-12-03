from SDAppPaths import get_config_value

_cached_lang = None


def get_language(force_reload=False):
    """Language of StampDatabase.cfg ([General] language; earlier formats are converted)."""
    global _cached_lang
    if _cached_lang is not None and not force_reload:
        return _cached_lang

    try:
        lang = get_config_value("language", "fr") or "fr"
    except Exception:   # noqa: BLE001 - unreadable file: default language
        lang = "fr"

    _cached_lang = lang
    return _cached_lang

# ---------------------------------------------------------------------------
# Live language change (no restart): every module gets its translation function
# with translator('Domain'); the function follows the current language.
# ---------------------------------------------------------------------------
import gettext as _gettext

_catalogs = {}
_qt_translator = None


def set_language(lang: str) -> bool:
    """Switch the interface language. Returns True if it actually changed."""
    global _cached_lang
    lang = (lang or "fr").strip() or "fr"
    if lang == get_language():
        return False
    _cached_lang = lang
    install_qt_translator(lang)
    return True


def translator(domain: str):
    """Translation function of a gettext domain, following the current language."""
    from SDAppPaths import get_locale_dir

    def _(message: str) -> str:
        key = (domain, get_language())
        catalog = _catalogs.get(key)
        if catalog is None:
            catalog = _gettext.translation(domain, localedir=str(get_locale_dir()),
                                           languages=[key[1]], fallback=True)
            _catalogs[key] = catalog
        return catalog.gettext(message)
    _.domain = domain
    return _


def install_qt_translator(lang: str = None):
    """Qt's own texts (OK, Cancel, Yes, No, file dialogs) in the interface language."""
    global _qt_translator
    from PyQt6.QtCore import QCoreApplication, QLibraryInfo, QTranslator
    app = QCoreApplication.instance()
    if app is None:
        return
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    qt_translator = QTranslator()
    if qt_translator.load(f"qtbase_{lang or get_language()}",
                          QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(qt_translator)
        _qt_translator = qt_translator
