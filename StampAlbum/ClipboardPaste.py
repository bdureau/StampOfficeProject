"""
ClipboardPaste Module
---------------------
Turns what another application put in the clipboard into album objects:

- a picture (screenshot, image copied in a browser or an image editor, image
  files copied in the file manager)        -> image object
- text without formatting (Notepad, a terminal, text of uniform style)
                                           -> text object
- formatted text (Word, LibreOffice, a web page with bold, colours, lists,
  tables, several fonts or sizes...)      -> rich text object

Author: Boris du Reau
"""
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import (QTextDocument, QTextCharFormat, QTextFormat, QFont, QImage,
                         QPixmap, QTextTable)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp"}

MM_TO_PX = 96.0 / 25.4          # scene unit = pixel at 96 dpi
PRINT_DPI = 300                 # pictures are kept at print resolution at most
MAX_PAGE_FRACTION = 0.8         # a pasted picture takes at most 80 % of the page
TEXT_PAGE_MARGIN_MM = 20.0      # pasted rich text wraps inside the page minus margins


# --------------------------------------------------------------------------- pictures
def clipboard_pixmaps(mime) -> list:
    """Pictures of the clipboard: image files copied in the file manager, or the
    copied image itself. A copy that also holds text (cells of a spreadsheet,
    a part of a document...) is treated as text, not as a picture."""
    pixmaps = []
    if mime.hasUrls():
        for url in mime.urls():
            if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in IMAGE_EXTENSIONS:
                pixmap = QPixmap(url.toLocalFile())
                if not pixmap.isNull():
                    pixmaps.append(pixmap)
        if pixmaps:
            return pixmaps

    text = mime.text() if mime.hasText() else ""
    if mime.hasImage() and not text.strip():
        data = mime.imageData()
        if isinstance(data, QImage):
            pixmap = QPixmap.fromImage(data)
        elif isinstance(data, QPixmap):
            pixmap = data
        else:
            pixmap = QPixmap()
        if not pixmap.isNull():
            pixmaps.append(pixmap)
    return pixmaps


def fit_pixmap(pixmap: QPixmap, page_w_px: float, page_h_px: float):
    """(pixmap, scale) for a pasted picture: it is shown at its natural size
    (96 dpi) but at most 80 % of the page, and its pixels are reduced to print
    resolution, so that a large screenshot does not make the album heavy."""
    scale = min(1.0,
                MAX_PAGE_FRACTION * page_w_px / max(1, pixmap.width()),
                MAX_PAGE_FRACTION * page_h_px / max(1, pixmap.height()))
    shown_w = pixmap.width() * scale
    max_pixels_w = shown_w * PRINT_DPI / 96.0
    if pixmap.width() > max_pixels_w * 1.01:
        pixmap = pixmap.scaledToWidth(max(1, round(max_pixels_w)),
                                      Qt.TransformationMode.SmoothTransformation)
        scale = shown_w / pixmap.width()
    return pixmap, scale


# --------------------------------------------------------------------------- text
def _is_dark(color) -> bool:
    """Black or nearly black (#333 of many web pages counts as plain text)."""
    return color.alpha() == 0 or max(color.red(), color.green(), color.blue()) <= 0x40


def _is_light(color) -> bool:
    """No background, or a white / nearly white one."""
    return color.alpha() == 0 or min(color.red(), color.green(), color.blue()) >= 0xF0


def is_formatted(doc: QTextDocument) -> bool:
    """True when the text has real formatting: bold, italic, underline, colours,
    a highlight, links, pictures, lists, tables, headings, centred or right
    alignment, or more than one font / size. A text in a single ordinary font
    is plain text."""
    for frame in doc.rootFrame().childFrames():
        if isinstance(frame, QTextTable):
            return True

    fonts = set()
    block = doc.begin()
    while block.isValid():
        if block.textList() is not None:
            return True
        block_format = block.blockFormat()
        if block_format.headingLevel() > 0:
            return True
        align = block_format.alignment() & Qt.AlignmentFlag.AlignHorizontal_Mask
        if align & (Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignRight
                    | Qt.AlignmentFlag.AlignJustify):
            return True

        it = block.begin()
        while not it.atEnd():
            fragment = it.fragment()
            if fragment.isValid():
                cf = fragment.charFormat()
                if cf.isImageFormat():
                    return True
                if fragment.text().strip():
                    font = cf.font()
                    if (font.weight() > QFont.Weight.Medium.value or font.italic()
                            or font.underline() or font.strikeOut() or cf.isAnchor()):
                        return True
                    if (cf.verticalAlignment()
                            != QTextCharFormat.VerticalAlignment.AlignNormal):
                        return True
                    if (cf.hasProperty(QTextFormat.Property.ForegroundBrush)
                            and not _is_dark(cf.foreground().color())):
                        return True
                    if (cf.hasProperty(QTextFormat.Property.BackgroundBrush)
                            and not _is_light(cf.background().color())):
                        return True
                    size = font.pointSizeF() if font.pointSizeF() > 0 else font.pixelSize()
                    fonts.add((font.family(), round(size, 1)))
            it += 1
        block = block.next()
    return len(fonts) > 1


def clipboard_text(mime):
    """('rich', html), ('plain', text) or (None, None) for the clipboard text."""
    if mime.hasHtml():
        doc = QTextDocument()
        doc.setHtml(mime.html())
        if doc.toPlainText().strip() or doc.rootFrame().childFrames():
            if is_formatted(doc):
                return "rich", doc.toHtml()
            return "plain", (mime.text() if mime.hasText() else doc.toPlainText())
    if mime.hasText() and mime.text().strip():
        return "plain", mime.text()
    return None, None


def rich_text_width(item, page_w_px: float) -> float:
    """Width for a pasted rich text: its natural width, but wrapped inside the
    page (a paragraph copied from a web page is often one very long line)."""
    max_w = page_w_px - 2 * TEXT_PAGE_MARGIN_MM * MM_TO_PX
    ideal = item.document().idealWidth()
    return max_w if ideal > max_w else -1
