"""
AutoArrange Module
------------------
Automatic layout of an album page, in the style of classic album pages:

- the stamps are kept in the rows where the user put them, in the same order
  (stamps piled up at the same place are ordered by stamp number); a row that
  is too wide for the page goes on to the next line;
- in each row, the stamps are spread over the width of the page with the same
  space around each of them (descriptions included), and their mount boxes are
  aligned at the bottom, so that numbers and values are on the same line;
- a free text placed above a row (title of a series) is centred above it; a
  text placed above one stamp of a row stays above that stamp;
- the rows are spread over the height of the page, between the year at the top
  and the copyright / page number at the bottom, with equal spaces;
- the stamps never go below the frame: when the rows of the user do not fit,
  each series is laid out again with as many stamps per row as the width
  allows; if the page is still too full, the spaces are reduced to the minimum
  and the caller is told (stamps should then go to another page).

With two stamps or more selected, only the selection is arranged, inside the
height it already takes on the page.

Author: Boris du Reau
"""
import re

from PyQt6.QtCore import QRectF

MM = 96.0 / 25.4                    # scene units (pixels at 96 dpi) per mm

STAMP_TYPES = {"stampGroup", "richTextStampGroup"}
TEXT_TYPES = {"textLabel", "richTextLabel"}
HEADER_TYPES = {"labelYear"}
FOOTER_TYPES = {"labelCopyRight", "labelPageNbr"}

PAGE_PADDING = 4 * MM               # inside the border
HEADER_GAP = 3 * MM                 # below the year / above the footer
TITLE_GAP = 3 * MM                  # between a series title and its row
TITLE_LINE_GAP = 1 * MM             # between two titles of the same row
STAMP_TEXT_GAP = 1.5 * MM           # between a text and the stamp it is over
MIN_H_GAP = 3 * MM                  # smallest space between two stamps
MIN_V_GAP = 3 * MM                  # smallest space between two rows
MAX_TOP_GAP = 6 * MM                # first row close to the year


def _kind(item) -> str:
    return str(item.data(0)) if item.data(0) is not None else ""


def _number_key(stamp):
    nbr = next((c for c in stamp.childItems() if _kind(c) == "stampNbr"), None)
    text = nbr.toPlainText().strip() if nbr is not None and hasattr(nbr, "toPlainText") else ""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p.lower())
            for p in re.split(r'(\d+)', text) if p]


def _rect(item) -> QRectF:
    """Scene rectangle of an item. For a stamp group, the union of its parts:
    the bounding rectangle of a QGraphicsItemGroup is computed when the group is
    made and is not updated when its texts change afterwards."""
    children = item.childItems()
    if not children:
        return item.sceneBoundingRect()
    rect = QRectF()
    for child in children:
        if not child.isVisible():
            continue
        # an empty text (stamp without description) is not seen: it takes no room
        if hasattr(child, "toPlainText") and not child.toPlainText().strip():
            continue
        rect = rect.united(child.sceneBoundingRect())
    return rect if not rect.isNull() else item.sceneBoundingRect()


def _box(stamp) -> QRectF:
    """Scene rectangle of the mount box (the stamp itself, without its texts)."""
    box = next((c for c in stamp.childItems() if _kind(c) == "stampBox"), None)
    return box.sceneBoundingRect() if box is not None else _rect(stamp)


class _Stamp:
    """A stamp of a row, with the texts that stay above it."""

    def __init__(self, item):
        self.item = item
        self.box = _box(item)
        self.rect = _rect(item)
        self.labels = []

    @property
    def center_x(self):
        return self.box.center().x()

    def extent(self):
        """(left, right, above, below) around the box centre x / box bottom,
        texts of the stamp and texts placed above it included."""
        cx, base = self.box.center().x(), self.box.bottom()
        left = cx - self.rect.left()
        right = self.rect.right() - cx
        above = base - self.rect.top()
        below = self.rect.bottom() - base
        for label in self.labels:
            r = label.sceneBoundingRect()
            left = max(left, r.width() / 2)
            right = max(right, r.width() / 2)
            above += r.height() + STAMP_TEXT_GAP
        return left, right, above, below


class _Block:
    """A row of stamps with the series titles above it."""

    def __init__(self, stamps):
        self.stamps = stamps
        self.titles = []

    def row_top(self):
        return min(s.rect.top() for s in self.stamps)

    def heights(self):
        extents = [s.extent() for s in self.stamps]
        above = max(e[2] for e in extents)
        below = max(e[3] for e in extents)
        titles_h = sum(t.sceneBoundingRect().height() for t in self.titles)
        if self.titles:
            titles_h += TITLE_LINE_GAP * (len(self.titles) - 1) + TITLE_GAP
        return titles_h, above, below


def _page_area(scene, items):
    """Rectangle in which the stamps are laid out."""
    border = next((it for it in scene.items() if _kind(it) == "borderGroup"), None)
    page = border.sceneBoundingRect() if border is not None else scene.sceneRect().adjusted(
        15 * MM, 15 * MM, -15 * MM, -15 * MM)
    area = page.adjusted(PAGE_PADDING, PAGE_PADDING, -PAGE_PADDING, -PAGE_PADDING)
    middle = page.center().y()
    for it in scene.items():
        if it.parentItem() is not None or it in items:
            continue
        r = it.sceneBoundingRect()
        if _kind(it) in HEADER_TYPES and r.center().y() < middle:
            area.setTop(max(area.top(), r.bottom() + HEADER_GAP))
        elif _kind(it) in FOOTER_TYPES and r.center().y() > middle:
            area.setBottom(min(area.bottom(), r.top() - HEADER_GAP))
    return area


def _rows(stamps):
    """Rows of stamps as they are on the page (vertical overlap of the boxes),
    each row from left to right."""
    rows = []
    for s in sorted(stamps, key=lambda s: (s.box.center().y(), s.center_x)):
        if rows:
            row = rows[-1]
            top = min(o.box.top() for o in row)
            bottom = max(o.box.bottom() for o in row)
            overlap = min(bottom, s.box.bottom()) - max(top, s.box.top())
            smallest = min(s.box.height(), min(o.box.height() for o in row))
            if overlap >= 0.3 * smallest:
                row.append(s)
                continue
        rows.append([s])
    result = []
    for row in rows:
        # Left to right; stamps piled up on each other (boxes overlapping by
        # more than a third) are put in the order of their numbers
        row.sort(key=lambda s: s.center_x)
        ordered, pile = [], [row[0]]
        for s in row[1:]:
            right = max(o.box.right() for o in pile)
            smallest = min(s.box.width(), min(o.box.width() for o in pile))
            if right - s.box.left() > smallest / 3:
                pile.append(s)
            else:
                ordered += sorted(pile, key=lambda o: _number_key(o.item))
                pile = [s]
        ordered += sorted(pile, key=lambda o: _number_key(o.item))
        result.append(ordered)
    return result


def _split_wide_rows(rows, width):
    """A row too wide for the page goes on to the next line."""
    result = []
    for row in rows:
        current, used = [], 0.0
        for s in row:
            left, right, _, _ = s.extent()
            w = left + right
            if current and used + MIN_H_GAP + w > width:
                result.append(current)
                current, used = [], 0.0
            used += (MIN_H_GAP if current else 0.0) + w
            current.append(s)
        if current:
            result.append(current)
    return result


def _attach_texts(texts, blocks, area):
    """Give each free text to the row just below it: above one stamp of the row
    when it is clearly over that stamp, otherwise as a title of the row.
    Texts below the last row are left where they are."""
    page_cx = area.center().x()
    for text in sorted(texts, key=lambda t: t.sceneBoundingRect().top()):
        r = text.sceneBoundingRect()
        block = next((b for b in blocks if b.row_top() >= r.center().y()), None)
        if block is None:
            continue
        owner = None
        if len(block.stamps) > 1 and abs(r.center().x() - page_cx) > area.width() * 0.1:
            owner = next((s for s in block.stamps
                          if s.rect.left() <= r.center().x() <= s.rect.right()
                          and r.width() <= 1.5 * max(s.rect.width(), s.box.width())), None)
        if owner is not None:
            owner.labels.append(text)
        else:
            block.titles.append(text)
    return [t for b in blocks for t in b.titles] + \
           [t for b in blocks for s in b.stamps for t in s.labels]


def _row_centers(stamps, x0, width):
    """Centre x of each stamp: same space around each stamp (space-around)."""
    extents = [s.extent() for s in stamps]
    widths = [e[0] + e[1] for e in extents]
    free = width - sum(widths)
    n = len(stamps)
    gap = free / n
    if gap < MIN_H_GAP:                       # very full row: smallest gaps, centred
        gap = MIN_H_GAP
        x = x0 + (width - sum(widths) - gap * (n - 1)) / 2
        edge = 0.0
    else:
        x = x0
        edge = gap / 2
    centers = []
    x += edge
    for (left, right, _, _), w in zip(extents, widths):
        centers.append(x + left)
        x += w + gap
    return centers


def _blocks_height(blocks):
    return sum(t + a + b for t, a, b in (blk.heights() for blk in blocks)) \
        + MIN_V_GAP * max(0, len(blocks) - 1)


def _refill(blocks, width):
    """Rows of each series filled with as many stamps as the width allows.
    A series starts at a block with a title; the stamps keep their order."""
    series = []
    for block in blocks:
        if block.titles or not series:
            series.append((list(block.titles), list(block.stamps)))
        else:
            series[-1][1].extend(block.stamps)
    result = []
    for titles, stamps in series:
        rows = _split_wide_rows([stamps], width)
        for i, row in enumerate(rows):
            block = _Block(row)
            if i == 0:
                block.titles = titles
            result.append(block)
    return result


def auto_arrange(scene):
    """Arrange the stamps of the page (or of the selection). Returns
    (moved, fits): the list of (item, old position) of the items that were
    moved, and False when the page is too full for its frame."""
    selected = [it for it in scene.selectedItems()
                if it.parentItem() is None and _kind(it) in STAMP_TYPES]
    if len(selected) > 1:
        stamp_items = selected
        text_items = [it for it in scene.selectedItems()
                      if it.parentItem() is None and _kind(it) in TEXT_TYPES]
    else:
        stamp_items = [it for it in scene.items()
                       if it.parentItem() is None and _kind(it) in STAMP_TYPES]
        text_items = [it for it in scene.items()
                      if it.parentItem() is None and _kind(it) in TEXT_TYPES]
    if not stamp_items:
        return [], True

    area = _page_area(scene, set(stamp_items) | set(text_items))
    if len(selected) > 1:
        # only the selection: inside the height it already takes on the page
        used = QRectF()
        for it in stamp_items + text_items:
            used = used.united(_rect(it))
        area.setTop(max(area.top(), used.top()))
        area.setBottom(max(min(area.bottom(), used.bottom()), area.top() + 1))

    old_positions = {it: it.pos() for it in stamp_items + text_items}

    stamps = [_Stamp(it) for it in stamp_items]
    blocks = [_Block(row) for row in _split_wide_rows(_rows(stamps), area.width())]
    moved_texts = _attach_texts(text_items, blocks, area)

    if _blocks_height(blocks) > area.height():
        # The rows as the user made them do not fit: lay out each series again
        # (a series = the rows below one title) with full rows, same order
        blocks = _refill(blocks, area.width())

    # --- vertical distribution of the rows
    heights = [b.heights() for b in blocks]
    total = sum(t + a + b for t, a, b in heights)
    free = area.height() - total
    n = len(blocks)
    fits = free >= 0
    if free >= MIN_V_GAP * n:
        gap = free / (n + 1)
        top_gap = min(gap, MAX_TOP_GAP)
        gap = (free - top_gap) / n            # between rows, and below the last one
    elif fits:                                 # nearly full: share what is left
        top_gap, gap = 0.0, free / n
    else:                                      # too full: no space at all
        top_gap, gap = 0.0, 0.0

    y = area.top() + top_gap
    for block, (titles_h, above, below) in zip(blocks, heights):
        # series titles, centred on the page
        ty = y
        for title in block.titles:
            r = title.sceneBoundingRect()
            title.moveBy(area.center().x() - r.center().x(), ty - r.top())
            ty += r.height() + TITLE_LINE_GAP
        base = y + titles_h + above             # bottom of the mount boxes of the row

        centers = _row_centers(block.stamps, area.left(), area.width())
        for s, cx in zip(block.stamps, centers):
            s.item.moveBy(cx - s.box.center().x(), base - s.box.bottom())
            # texts placed above this stamp: centred over it
            box = _box(s.item)
            top = _rect(s.item).top()
            for label in reversed(s.labels):
                r = label.sceneBoundingRect()
                label.moveBy(box.center().x() - r.center().x(),
                             top - STAMP_TEXT_GAP - r.bottom())
                top = label.sceneBoundingRect().top()
        y = base + below + gap

    moved = []
    for it, old in old_positions.items():
        if it.pos() != old and (it in stamp_items or it in moved_texts):
            moved.append((it, old))
        elif it.pos() != old:
            it.setPos(old)
    return moved, fits
