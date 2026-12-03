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