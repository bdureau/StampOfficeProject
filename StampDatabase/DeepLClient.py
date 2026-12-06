"""
DeepLClient Module
------------------
Minimal client of the DeepL API (text translation), with the Python standard
library only (no package to install).

- The key decides the server: a key ending with ':fx' is a DeepL API Free key
  (api-free.deepl.com), any other key a Pro key (api.deepl.com).
- Texts are sent by batches of at most 50 texts and about 100 KiB (DeepL
  accepts 50 texts and 128 KiB per request).
- 429 (too many requests) and 5xx answers are retried with a growing pause.
"""

import json
import time
import urllib.error
import urllib.request

from SDAppLanguage import translator

_ = translator('StampDatabase')   # follows live language changes

MAX_TEXTS = 50
MAX_BYTES = 100 * 1024

# Language of the application (ISO 639-1) -> DeepL target code
TARGET_CODES = {"en": "EN-GB", "pt": "PT-PT"}

# Languages offered (code, name in the language itself)
LANGUAGES = (("fr", "Français"), ("en", "English"), ("de", "Deutsch"), ("es", "Español"),
             ("it", "Italiano"), ("nl", "Nederlands"), ("pt", "Português"), ("pl", "Polski"),
             ("sv", "Svenska"), ("da", "Dansk"), ("cs", "Čeština"), ("ja", "日本語"))


# Names found in db_info.Language -> code (catalogues write "French", "fr", "Français"...)
ENGLISH_NAMES = {"fr": "French", "en": "English", "de": "German", "es": "Spanish", "it": "Italian",
                 "nl": "Dutch", "pt": "Portuguese", "pl": "Polish", "sv": "Swedish", "da": "Danish",
                 "cs": "Czech", "ja": "Japanese"}
_ALIASES = {"français": "fr", "francais": "fr", "anglais": "en", "allemand": "de", "deutsch": "de",
            "espagnol": "es", "español": "es", "espanol": "es", "italien": "it", "italiano": "it",
            "néerlandais": "nl", "nederlands": "nl", "portugais": "pt", "português": "pt", "polonais": "pl",
            "polski": "pl", "suédois": "sv", "svenska": "sv", "danois": "da", "dansk": "da",
            "tchèque": "cs", "čeština": "cs", "japonais": "ja"}
_ALIASES.update({name.lower(): code for code, name in ENGLISH_NAMES.items()})


def normalize_language(value) -> str:
    """'French', 'Français', 'fr', 'FR' -> 'fr'; '' if unknown or empty."""
    text = str(value or "").strip().lower()
    if not text:
        return ""
    if text in ENGLISH_NAMES:
        return text
    return _ALIASES.get(text, text if len(text) == 2 and text.isalpha() else "")


def language_value(code: str, like) -> str:
    """Value to write in db_info.Language in the style of an existing one: 'English' next to
    'French', 'en' next to 'fr'."""
    like = str(like or "").strip()
    if len(like) > 2 and code in ENGLISH_NAMES:
        return ENGLISH_NAMES[code]
    return code


class DeepLError(Exception):
    """Error of the DeepL service, with a message for the user (status: HTTP code or None)."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class Cancelled(Exception):
    pass


def target_code(language: str) -> str:
    return TARGET_CODES.get(language.lower(), language.upper())


class DeepLClient:

    def __init__(self, key: str, timeout: float = 60, retries: int = 5):
        self.key = (key or "").strip()
        self.timeout = timeout
        self.retries = retries
        free = self.key.endswith(":fx")
        self.base = "https://api-free.deepl.com" if free else "https://api.deepl.com"

    # --- transport (replaced in the tests) ---------------------------------
    def _post(self, path: str, payload):
        """(HTTP status, decoded JSON or None)."""
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.base + path, data=data, method="POST" if data is not None else "GET",
            headers={"Authorization": f"DeepL-Auth-Key {self.key}", "Content-Type": "application/json",
                     "User-Agent": "StampDatabase"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, json.loads(response.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read().decode("utf-8") or "null")
            except Exception:
                body = None
            return e.code, body
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise DeepLError(_("The DeepL service could not be reached:") + f" {getattr(e, 'reason', e)}") from e

    def _call(self, path, payload):
        pause = 1.0
        for attempt in range(self.retries + 1):
            status, body = self._post(path, payload)
            if status == 200:
                return body
            if status in (429, 500, 502, 503, 504) and attempt < self.retries:
                time.sleep(pause)
                pause = min(pause * 2, 30)
                continue
            detail = (body or {}).get("message", "") if isinstance(body, dict) else ""
            messages = {
                403: _("The DeepL key is refused (wrong key, or a Free key used with the Pro service)."),
                456: _("The DeepL character quota is used up for this month."),
                413: _("The request sent to DeepL is too large."),
                429: _("DeepL is receiving too many requests: try again in a few minutes."),
            }
            raise DeepLError(messages.get(status, _("DeepL answered with the error {status}.").format(status=status))
                             + (f" ({detail})" if detail else ""), status)
        raise DeepLError(_("DeepL did not answer."))

    # --- API ------------------------------------------------------------------
    def usage(self):
        """(characters used, character limit) of the current billing period."""
        body = self._call("/v2/usage", None)
        return int(body.get("character_count", 0)), int(body.get("character_limit", 0))

    @staticmethod
    def batches(texts):
        """Groups of indexes of at most MAX_TEXTS texts and about MAX_BYTES."""
        group, size = [], 0
        for i, text in enumerate(texts):
            length = len(json.dumps(text)) + 2
            if group and (len(group) >= MAX_TEXTS or size + length > MAX_BYTES):
                yield group
                group, size = [], 0
            group.append(i)
            size += length
        if group:
            yield group

    def translate(self, texts, source: str, target: str, progress=None, cancelled=None):
        """Translations of the texts, in the same order.
        progress(done, total) is called after each batch; cancelled() -> True stops (Cancelled)."""
        texts = list(texts)
        result = [None] * len(texts)
        done = 0
        for group in self.batches(texts):
            if cancelled and cancelled():
                raise Cancelled()
            payload = {"text": [texts[i] for i in group], "target_lang": target_code(target),
                       "source_lang": source.upper(), "preserve_formatting": True}
            body = self._call("/v2/translate", payload)
            translations = (body or {}).get("translations", [])
            if len(translations) != len(group):
                raise DeepLError(_("DeepL returned an unexpected number of translations."))
            for i, item in zip(group, translations):
                result[i] = item.get("text", "")
            done += len(group)
            if progress:
                progress(done, len(texts))
        return result
