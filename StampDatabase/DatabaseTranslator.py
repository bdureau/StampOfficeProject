"""
DatabaseTranslator Module
-------------------------
Translation of a country catalogue with the glossary of the master database,
then DeepL for what the glossary does not hold (no Qt here: tested alone).

    country, type     whole cell looked up in the glossary (sections Glossaire, Types);
                      not found: translated by DeepL and ADDED to the glossary
    valuecolor        values kept, colours translated word by word with the section
                      Couleurs and the word order of the target language; an unknown
                      colour word is translated by DeepL and ADDED to the glossary
    Serie             whole cell looked up in the glossary, else DeepL
    descriptions      DeepL (each different text once)

The glossary is French -> other languages: it is used only for a French catalogue.
Lines added to the glossary carry the source 'DeepL' and a note asking to check them.
"""

import re

from DatabaseAdapter import F_VALCOLOR, F_DESC1, F_DESC, F_COUNTRY, F_TYPE, F_SERIE

TRANSLATED_FIELDS = (F_VALCOLOR, F_DESC1, F_DESC, F_COUNTRY, F_TYPE, F_SERIE)

# Languages that put the colour modifier and the main colour last (deep blue, dunkelblau)
MODIFIER_BEFORE = {"en", "de", "nl", "sv", "da", "pl", "cs", "ja"}

ADDED_SOURCE = "DeepL"
ADDED_NOTE = "Ajouté automatiquement par DeepL : à vérifier"

# Value tokens of the value/colour column, kept as they are
VALUE = re.compile(r"^([\d.,/½¼¾+x×=€£$%*-]+|f\.?|fr\.?|frs?\.?|c\.?|cts?\.?|ct|F|p\.?|d\.?|s|m\.?|g|[A-E]|ECU"
                   r"|[a-z]{1,3}\.?[+=]|.*\d.*|\?+)$", re.IGNORECASE)
# Typing errors of the catalogues: '1 f.carmin-brun', '(large)multicolore'
_GLUED_VALUE = re.compile(r"(?<![\w.])([fcpdms])\.(?=[^\W\d_])", re.IGNORECASE)
_GLUED_PAREN = re.compile(r"\)(?=[^\W\d_])")
PUNCT = '."()«»\'“”;:!'
# Abbreviations sent to DeepL as the full French word
ABBREVIATIONS = {"s.": "sur"}

LINK_CATEGORIES = ("papier et liaison", "mention de tarif ou de valeur")


def has_letters(text: str) -> bool:
    return any(c.isalpha() for c in text or "")


def transfer_case(source: str, translation: str) -> str:
    """POSTE -> POSTAGE, Poste -> Postage (the case of the catalogue is kept)."""
    if not translation:
        return translation
    letters = [c for c in source if c.isalpha()]
    if len(letters) > 1 and all(c.isupper() for c in letters):
        return translation.upper()
    if source[:1].isupper():
        return translation[:1].upper() + translation[1:]
    return translation


class GlossaryIndex:
    """Glossary lines of one target language (with a translation), for fast lookups."""

    def __init__(self, rows, language):
        self.language = language
        self.sections = {}       # section -> {french lower: translation}
        self.colours = {}        # french lower -> (translation, kind: colour | modifier | link)
        self.any = {}            # french lower -> translation (all sections; Glossaire first)
        for row in rows:
            if row.get("language", "").lower() == language and row.get("translation", "").strip():
                self.add(row["category"], row.get("subcategory", ""), row["french"], row["translation"])

    def add(self, section, subcategory, french, translation):
        key = french.strip().lower()
        self.sections.setdefault(section, {}).setdefault(key, translation)
        if section == "Glossaire" or key not in self.any:
            self.any[key] = translation
        if section == "Couleurs":
            sub = (subcategory or "").lower()
            kind = "modifier" if sub.startswith("modificateur") else "link" if sub in LINK_CATEGORIES else "colour"
            self.colours.setdefault(key, (translation, kind))

    def cell(self, section, text):
        return self.sections.get(section, {}).get(text.strip().lower())


class ColourTranslator:
    """value/colour column: '3d. s. 30p. rouge et noir s. saumon' -> '3d. on 30p. red and black on salmon'."""

    def __init__(self, index: GlossaryIndex):
        self.index = index
        self.before = index.language in MODIFIER_BEFORE

    @staticmethod
    def _core(word):
        return word.strip(PUNCT) if word not in ABBREVIATIONS else word

    def _is_value(self, word):
        core = word.strip("()")
        if core.lower() in self.index.colours:
            return False
        return bool(VALUE.match(core) or VALUE.match(core.strip(PUNCT + "()")))

    def _compound(self, core):
        """Hyphenated colour absent of the glossary but made of known colours: brun-vert."""
        parts = core.lower().split("-")
        if len(parts) < 2:
            return None
        found = [self.index.colours.get(p) for p in parts]
        if not all(f and f[1] == "colour" for f in found):
            return None
        words = [f[0] for f in found]
        return "-".join(reversed(words) if self.before else words)

    def translate(self, text):
        """(translation, [unknown words or phrases, as written in French])."""
        text = _GLUED_PAREN.sub(") ", _GLUED_VALUE.sub(r"\1. ", text or ""))
        words = re.findall(r"[^\s,]+|,", text)
        out, unknown = [], []           # out: [text, kind]
        i = 0
        while i < len(words):
            w = words[i]
            if w == ",":
                out.append([",", "sep"])
                i += 1
                continue
            if self._is_value(w):
                out.append([w, "value"])
                i += 1
                continue
            matched = False
            for n in range(min(5, len(words) - i), 0, -1):
                span = words[i:i + n]
                if any(x == "," or self._is_value(x) for x in span[1:]):
                    continue
                phrase = " ".join(self._core(x) for x in span).lower()
                entry = self.index.colours.get(phrase)
                if entry is None:
                    continue
                translation, kind = entry
                first, last = span[0], span[-1]
                pre = first[:len(first) - len(first.lstrip(PUNCT))] if first not in ABBREVIATIONS else ""
                post = last[len(last.rstrip(PUNCT)):] if last not in ABBREVIATIONS else ""
                if kind == "modifier" and self.before and out and out[-1][1] == "colour":
                    out[-1][0] = f"{translation} {out[-1][0]}"
                else:
                    out.append([pre + translation + post, kind])
                i += n
                matched = True
                break
            if matched:
                continue
            core = self._core(w)
            compound = self._compound(core)
            if compound:
                out.append([w.replace(core, compound), "colour"])
            else:
                out.append([w, "unknown"])
                unknown.append(core)        # each word on its own: a glossary line per word
            i += 1
        result = " ".join(t for t, _k in out).replace(" ,", ",")
        return result, unknown


class TranslationPlan:
    """What a catalogue needs: glossary lookups first, then the texts for DeepL."""

    def __init__(self, records, glossary_rows, source, target, known=None):
        """known: {field: {original text: translation}} already in the translated database
        (synchronisation): used first, so corrections made by hand are reused."""
        self.source, self.target = source.lower(), target.lower()
        known = known or {}
        self.reused = 0
        self.use_glossary = self.source == "fr"
        self.index = GlossaryIndex(glossary_rows if self.use_glossary else [], self.target)
        self.colours = ColourTranslator(self.index)
        self.values = {f: {} for f in TRANSLATED_FIELDS}      # field -> {source text: translation}
        self.queries = {}            # text sent to DeepL -> translation (None until translated)
        self.new_terms = {}          # (section, subcategory, french) -> DeepL query
        self.unknown_colours = set()
        self.from_glossary = 0

        texts = {f: [] for f in TRANSLATED_FIELDS}
        for record in records:
            for f in TRANSLATED_FIELDS:
                value = record[f] if f < len(record) else ""
                if value and value.strip() and has_letters(value) and value not in self.values[f]:
                    if value in known.get(f, {}):
                        self.values[f][value] = known[f][value]
                        self.reused += 1
                        continue
                    self.values[f][value] = None
                    texts[f].append(value)

        for f, section, subcategory in ((F_COUNTRY, "Glossaire", "Pays et territoire"),
                                        (F_TYPE, "Types", "Type de timbre")):
            for value in texts[f]:
                found = self.index.cell(section, value) if self.use_glossary else None
                if found:
                    self.values[f][value] = transfer_case(value, found)
                    self.from_glossary += 1
                else:
                    self._ask(value.strip())
                    if self.use_glossary:
                        self.new_terms[(section, subcategory, value.strip())] = value.strip()
        for value in texts[F_SERIE]:
            found = self.index.any.get(value.strip().lower()) if self.use_glossary else None
            if found:
                self.values[F_SERIE][value] = transfer_case(value, found)
                self.from_glossary += 1
            else:
                self._ask(value.strip())
        for f in (F_DESC1, F_DESC):
            for value in texts[f]:
                self._ask(value.strip())
        for value in texts[F_VALCOLOR]:
            if not self.use_glossary:
                self._ask(value.strip())
                continue
            _result, unknown = self.colours.translate(value)
            for phrase in unknown:
                if phrase.lower() not in self.unknown_colours:
                    self.unknown_colours.add(phrase.lower())
                    query = ABBREVIATIONS.get(phrase, phrase)
                    self._ask(query)
                    self.new_terms[("Couleurs", "Couleur", phrase)] = query

    def _ask(self, text):
        if text and text not in self.queries:
            self.queries[text] = None

    # --- figures for the dialog ---
    def deepl_texts(self):
        return list(self.queries)

    def deepl_characters(self):
        return sum(len(t) for t in self.queries)

    def new_term_counts(self):
        counts = {"Glossaire": 0, "Types": 0, "Couleurs": 0}
        for section, _sub, _fr in self.new_terms:
            counts[section] += 1
        return counts

    # --- after DeepL ---
    def finish(self, translations):
        """translations: {DeepL query: translation}. Fills every value; returns the glossary
        lines to add [{category, subcategory, french, translation, language, notes, source}]."""
        for text, translation in translations.items():
            self.queries[text] = translation
        added = []
        for (section, subcategory, french), query in self.new_terms.items():
            translation = (self.queries.get(query) or "").strip()
            if not translation:
                continue
            if section == "Couleurs":
                translation = translation.rstrip(".")
                # a colour word is written in lower case, as in the glossary
                if not french[:1].isupper():
                    translation = translation[:1].lower() + translation[1:]
            self.index.add(section, subcategory, french, translation)
            added.append({"category": section, "subcategory": subcategory, "french": french,
                          "translation": translation, "language": self.target,
                          "notes": ADDED_NOTE, "source": ADDED_SOURCE})
        for f in (F_COUNTRY, F_TYPE, F_SERIE, F_DESC1, F_DESC):
            for value in self.values[f]:
                if self.values[f][value] is None:
                    self.values[f][value] = self.queries.get(value.strip()) or value
        for value in self.values[F_VALCOLOR]:
            if self.use_glossary:
                self.values[F_VALCOLOR][value] = self.colours.translate(value)[0]
            else:
                self.values[F_VALCOLOR][value] = self.queries.get(value.strip()) or value
        return added

    def translate_record(self, record):
        record = list(record)
        for f in TRANSLATED_FIELDS:
            if f < len(record) and record[f] in self.values[f]:
                record[f] = self.values[f][record[f]]
        return tuple(record)
