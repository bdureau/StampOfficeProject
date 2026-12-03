"""
Import messages
---------------
Notes and warnings produced by the album importers (AlbumEasyImporter,
XlsAlbumImporter). They are written in English (gettext message ids) and
translated when they are displayed, in the domain "Importers":

- in Stamp Album, in the interface language (AppLanguage), so they follow a
  change of language;
- in AlbumConverter, which has its own language menu, in the language it sets
  with set_language().

An ImportMsg behaves like the text it displays: str(), "  • " + msg,
msg.replace(...), sorting and comparisons all work, so the code that shows
the import report needs no change.

Author: Boris du Reau
Date: 2026-12-03
"""
import gettext

DOMAIN = "Importers"

_override = None      # translation chosen by a program with its own language


def set_language(lang: str, localedir) -> None:
    """Translate the messages into `lang` (AlbumConverter); None goes back to AppLanguage."""
    global _override
    _override = None if lang is None else gettext.translation(
        DOMAIN, localedir=str(localedir), languages=[lang], fallback=True)


def _tr(msgid: str) -> str:
    if _override is not None:
        return _override.gettext(msgid)
    try:
        from AppLanguage import translator
    except Exception:          # used outside Stamp Album: untranslated
        return msgid
    return translator(DOMAIN)(msgid)


class ImportMsg:
    """A note or warning of an import, translated when it is displayed."""

    __slots__ = ("msgid", "kwargs")

    def __init__(self, msgid: str, **kwargs):
        self.msgid = msgid
        self.kwargs = kwargs

    def __str__(self):
        text = _tr(self.msgid)
        if self.kwargs:
            text = text.format(**self.kwargs)
        return text.replace("\n", " ")

    def __repr__(self):
        return f"ImportMsg({self.msgid!r}, {self.kwargs!r})"

    def _key(self):
        return self.msgid, tuple(sorted((k, str(v)) for k, v in self.kwargs.items()))

    def __eq__(self, other):
        if isinstance(other, ImportMsg):
            return self._key() == other._key()
        return str(self) == other

    def __hash__(self):
        return hash(self._key())

    def __lt__(self, other):
        return str(self) < str(other)

    # Text-like helpers, for the code that displays the reports
    def __add__(self, other):
        return str(self) + str(other)

    def __radd__(self, other):
        return str(other) + str(self)

    def __format__(self, spec):
        return format(str(self), spec)

    def __len__(self):
        return len(str(self))

    def replace(self, old, new, count=-1):
        return str(self).replace(old, new, count)
