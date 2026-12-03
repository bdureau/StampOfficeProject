"""
Utility Helper Module
---------------------
Contains photo name resolution, case-insensitive file lookups, and Excel export logic.
The Excel headers are written in the language active at the time of the export.

Author: Boris du Reau
Date: 2026-10-31
"""

from pathlib import Path
from PhotoNames import photo_name
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
# Translation function of the current language (follows a change of language)
from SCAppLanguage import _


def get_photo_name(stamp_number: str, stamp_type: str, stamp_sub_nbr) -> str:
    """Picture file name of a stamp (shared rule, see PhotoNames.py)."""
    return photo_name(stamp_number, stamp_type, stamp_sub_nbr)

def find_file_case_insensitive(folder_path: Path, filename: str) -> Path:
    """Search for a file in a directory ignoring case differences."""
    if not folder_path.is_dir():
        return None

    # Fast direct check (Windows or exact match on Linux)
    exact_path = folder_path / filename
    if exact_path.exists():
        return exact_path

    # Fallback case-insensitive search for Linux systems
    target_lower = filename.lower()
    for item in folder_path.iterdir():
        if item.is_file() and item.name.lower() == target_lower:
            return item

    return None


def export_mancolist_to_excel(file_path: str, mancolist: list):
    """Write missing stamp records into a formatted Excel (.xlsx) file."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = _("Mancolist")

    header_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1D6F42", end_color="1D6F42", fill_type="solid")

    headers = [
        _("Yvert N°"),
        _("Year"),
        _("Type"),
        _("Value / Color"),
        _("Description"),
        _("Status"),
        _("Notes")
    ]
    ws.append(headers)

    for col_num in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row_data in mancolist:
        ws.append(list(row_data))

    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

    wb.save(file_path)