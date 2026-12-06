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
from StampOfficeCommon.PhotoNames import photo_name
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


def mancolist_headers():
    """Column titles of a mancolist, in the current language."""
    return [_("Yvert N°"), _("Sub-N°"), _("Year"), _("Type"), _("Value / Color"),
            _("Description 1"), _("Description"), _("Status"), _("Notes")]


def mancolist_summary(mancolist: list, subtitle: str = "") -> str:
    """'France - 1 234 stamp(s) - 06/12/2026' line under the title of the exports."""
    parts = [subtitle] if subtitle else []
    parts.append(_("{count} stamp(s)").format(count=len(mancolist)))
    parts.append(date.today().strftime("%d/%m/%Y"))
    return " \u2014 ".join(parts)


def export_mancolist_to_excel(file_path: str, mancolist: list, title: str = "", subtitle: str = ""):
    """Write missing stamp records into a formatted Excel (.xlsx) file:
    title, collection / country / count / date, then the table with an automatic
    filter and the header row frozen."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = _("Mancolist")

    base_font = Font(name="Arial", size=10)
    header_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1D6F42", end_color="1D6F42", fill_type="solid")
    headers = mancolist_headers()

    ws.cell(row=1, column=1, value=title or _("Mancolist")).font = Font(name="Arial", size=14, bold=True,
                                                                       color="1D6F42")
    ws.cell(row=2, column=1, value=mancolist_summary(mancolist, subtitle)).font = Font(name="Arial", size=10,
                                                                                       color="555555")
    header_row = 4
    for col, text in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col, value=text)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for r, row_data in enumerate(mancolist, start=header_row + 1):
        for c, value in enumerate(row_data, start=1):
            cell = ws.cell(row=r, column=c, value=value if value not in (None, "None") else "")
            cell.font = base_font

    last_row = header_row + max(len(mancolist), 1)
    last_col = get_column_letter(len(headers))
    ws.auto_filter.ref = f"A{header_row}:{last_col}{last_row}"
    ws.freeze_panes = f"A{header_row + 1}"
    ws.print_title_rows = f"{header_row}:{header_row}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    for c in range(1, len(headers) + 1):
        values = [headers[c - 1]] + [row[c - 1] for row in mancolist if len(row) >= c]
        max_len = max(len(str(v if v is not None else "")) for v in values)
        ws.column_dimensions[get_column_letter(c)].width = min(max(max_len + 3, 10), 60)

    wb.save(file_path)


def mancolist_html(mancolist: list, title: str, subtitle: str = "") -> str:
    """Printable HTML of a mancolist: title, date, number of stamps and the table."""
    esc = lambda v: html.escape(str(v if v is not None else ""))
    head = "".join(f"<th>{esc(h)}</th>" for h in mancolist_headers())
    rows = []
    for i, row in enumerate(mancolist):
        bg = ' bgcolor="#EEF5F0"' if i % 2 else ""
        rows.append(f"<tr{bg}>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>")
    return (
        "<html><body style=\"font-family:Arial, sans-serif; font-size:9pt\">"
        f"<h2 style=\"color:#1D6F42; margin:0\">{esc(title)}</h2>"
        f"<p style=\"margin:2pt 0 8pt 0; color:#555555\">{esc(mancolist_summary(mancolist, subtitle))}</p>"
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
