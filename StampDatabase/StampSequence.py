"""
StampSequence Module
--------------------
Sequence and ASCII sequence of a stamp, computed from its catalogue number
exactly as the Access function GenerateSequence does (ConvertToNumber and
GetAsciiSequence):

    "12"     -> sequence 12,   ascii_seq ""
    "12a"    -> sequence 12,   ascii_seq "a"
    "5A bis" -> sequence 5,    ascii_seq "A bis"
    "A12"    -> sequence 12,   ascii_seq ""
    "12-14"  -> sequence 1214, ascii_seq "14"   (digits put together, as in Access)

A number without any digit has no sequence (Access stops with an error on it);
its ascii_seq is the number itself.
"""

DIGITS = "0123456789"


def is_numeric(text: str) -> bool:
    """VBA IsNumeric for a catalogue number: '12', ' 12 ', '1.5', '1,5', '-3'."""
    value = (text or "").strip()
    if not value:
        return False
    try:
        number = float(value.replace(",", "."))
    except ValueError:
        return False
    return number == number and number not in (float("inf"), float("-inf"))


def _digits(text: str) -> str:
    return "".join(c for c in text if c in DIGITS)


def convert_to_number(nbr: str):
    """ConvertToNumber: the number itself (rounded like CLng), else its digits put
    together. None if there is no digit."""
    if is_numeric(nbr):
        return int(round(float(nbr.strip().replace(",", "."))))   # CLng: round half to even
    digits = _digits(nbr)
    return int(digits) if digits else None


def get_ascii_sequence(nbr: str) -> str:
    """GetAsciiSequence: what follows the digits of the number ('' for a plain number)."""
    if is_numeric(nbr):
        return ""
    digits = _digits(nbr)
    # InStr(1, inval, retVal): 1-based position, 0 if not found, 1 for an empty string
    found = nbr.lower().find(digits.lower()) if digits else 0
    position = found + 1 if found >= 0 else 0
    # Mid(inval, MyPos + Len(retVal), ...): the rest of the text from that position
    start = position + len(digits)
    return nbr[start - 1:] if start >= 1 else nbr


def sequence_fields(nbr: str):
    """(sequence, ascii_seq) as texts for a record, or None when the number is empty
    (GenerateSequence leaves such records unchanged)."""
    if nbr is None or str(nbr) == "":
        return None
    nbr = str(nbr)
    number = convert_to_number(nbr)
    return ("" if number is None else str(number)), get_ascii_sequence(nbr)
