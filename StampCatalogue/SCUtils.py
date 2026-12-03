"""
Utility Helper Module
---------------------
Contains photo name resolution, case-insensitive file lookups, and the mancolist
exports (Excel and PDF). Headers are written in the language active at the time
of the export.

Author: Boris du Reau
Date: 2026-10-31
"""

import html
from datetime import date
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

def mancolist_headers():
    """Column titles of a mancolist, in the current language."""
    return [_("Yvert N°"), _("Year"), _("Type"), _("Value / Color"), _("Description"), _("Status"), _("Notes")]


def mancolist_html(mancolist: list, title: str, subtitle: str = "") -> str:
    """Printable HTML of a mancolist: title, date, number of stamps and the table."""
    esc = lambda v: html.escape(str(v if v is not None else ""))
    head = "".join(f"<th>{esc(h)}</th>" for h in mancolist_headers())
    rows = []
    for i, row in enumerate(mancolist):
        bg = ' bgcolor="#EEF5F0"' if i % 2 else ""
        rows.append(f"<tr{bg}>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>")
    count = _("{count} stamp(s)").format(count=len(mancolist))
    today = date.today().strftime("%d/%m/%Y")
    sep = " \u2014 "
    lead = esc(subtitle) + sep if subtitle else ""
    return (
        "<html><body style=\"font-family:Arial, sans-serif; font-size:9pt\">"
        f"<h2 style=\"color:#1D6F42; margin:0\">{esc(title)}</h2>"
        f"<p style=\"margin:2pt 0 8pt 0; color:#555555\">{lead}{esc(count)}{sep}{esc(today)}</p>"
        "<table width=\"100%\" cellspacing=\"0\" cellpadding=\"3\" border=\"1\" "
        "style=\"border-collapse:collapse; border-color:#BBBBBB\">"
        f"<thead><tr bgcolor=\"#1D6F42\" style=\"color:#FFFFFF\">{head}</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></body></html>"
    )


def export_mancolist_to_pdf(file_path: str, mancolist: list, title: str, subtitle: str = ""):
    """Write the mancolist as a printable A4 PDF (page numbers at the foot of each page).

    Raises PermissionError when the file is open in another program (PDF reader),
    OSError when it cannot be written.
    """
    from PyQt6.QtCore import QMarginsF
    from PyQt6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

    path = Path(file_path)
    # A PDF open in a reader is locked on Windows: say so instead of writing nothing
    with open(path, "ab"):
        pass

    writer = QPdfWriter(str(path))
    writer.setResolution(300)
    writer.setTitle(title)
    writer.setCreator("StampCatalogue")
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Landscape,
                                     QMarginsF(12, 12, 12, 12), QPageLayout.Unit.Millimeter))
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    doc.setHtml(mancolist_html(mancolist, title, subtitle))
    doc.print(writer)   # no page size set: Qt lays the pages out and numbers them
    del writer   # the file is completed when the writer is released
    if not path.exists() or path.stat().st_size == 0:
        raise OSError(_("The PDF file is empty."))
