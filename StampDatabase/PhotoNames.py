"""
Photo Names
-----------
Name of the picture file of a stamp, shared by Stamp Album, StampDatabase and
StampCatalogue (the same file is present in each application folder).

    photo_name("A 12", "Poste aérienne", "")  ->  "T01-030-12.jpg"
    photo_name("12", "Poste", "a")            ->  "T01-000-12-a.jpg"

The prefix of the stamp number (first two characters: "A ", "BF", "S "...) gives
the code of the series; some series are recognised by their type instead. The
sub-number, when there is one, is added after a dash. An empty sub-number ("",
"None", spaces) means "no sub-number": the four former copies of this rule did
not agree on that point, so that Stamp Album looked for "T01-000-12-.jpg" for
the records created or imported with StampDatabase.

Author: Boris du Reau
"""


def _sub_suffix(sub_nbr) -> str:
    """'-a' for sub-number 'a'; '' when there is no sub-number."""
    if sub_nbr is None:
        return ""
    text = str(sub_nbr).strip()
    return "" if text in ("", "None") else "-" + text


def photo_name(stamp_number, stamp_type=None, sub_nbr=None) -> str:
    """File name (without folder) of the picture of a stamp."""
    number = str(stamp_number)
    sub = _sub_suffix(sub_nbr)
    type_prefix = number[0:2]

    prefix_map = {
        "A ": f"T01-030-{number[2:]}{sub}.jpg",
        "BF": f"T01-080-{number[3:]}{sub}.jpg",
        "S ": f"T01-170-{number[2:]}{sub}.jpg",
        "BC": f"T01-000-BC{number[3:]}{sub}.jpg",
        "B ": f"T01-000-B{number[2:]}{sub}.jpg",
        "P ": f"T01-000-P{number[2:]}{sub}.jpg",
        "PR": f"T01-420-{number[3:]}{sub}.jpg",
        "FM": f"T01-190-{number[3:]}{sub}.jpg",
        "TA": f"T01-270-{number[3:]}{sub}.jpg",
        "CR": f"T01-565-{number[3:]}{sub}.jpg",
        "GU": f"T01-150-{number[3:]}{sub}.jpg",
        "AL": f"T01-110-{number[3:]}{sub}.jpg",
        "JN": f"T01-160-{number[3:]}{sub}.jpg",
        "PC": f"T01-120-{number[3:]}{sub}.jpg",
        "CP": f"T01-130-{number[3:]}{sub}.jpg",
        "FP": f"T01-140-{number[3:]}{sub}.jpg",
        "CF": f"T01-180-CF-{number[3:]}{sub}.jpg",
        "CO": f"T01-200-{number[3:]}{sub}.jpg",
        "TL": f"T01-210-{number[3:]}{sub}.jpg",
        "MT": f"T01-211-{number[3:]}{sub}.jpg",
        "TE": f"T01-215-{number[3:]}{sub}.jpg",
        "GR": f"T01-220-{number[3:]}{sub}.jpg",
        "PM": f"T01-230-{number[3:]}{sub}.jpg",
        "F ": f"T01-240-{number[2:]}{sub}.jpg",
        "F-": f"T01-000-F{number[2:]}{sub}.jpg",
        "BI": f"T01-250-{number[2:]}{sub}.jpg",
        "MA": f"T01-251-{number[2:]}{sub}.jpg",
        "DI": f"T01-260-{number[2:]}{sub}.jpg"
    }
    if type_prefix in prefix_map:
        return prefix_map[type_prefix]

    type_text = str(stamp_type).strip() if stamp_type else ""
    type_str_map = {
        "COURS INSTRUCTION": f"T01-252-{number}{sub}.jpg",
        "Préoblitéré COURS INSTRUCTION": f"T01-253-{number}{sub}.jpg",
        "RECOUVREMENT COURS INSTRUCTION": f"T01-254-{number}{sub}.jpg",
        "TAXES COURS INSTRUCTION": f"T01-255-{number}{sub}.jpg",
        "POSTE AERIENNE MILITAIRE": f"T01-256-{number}{sub}.jpg"
    }
    return type_str_map.get(type_text, f"T01-000-{number}{sub}.jpg")
