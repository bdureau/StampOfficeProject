"""
SPRetouch - Picture preparation and retouching of stamp scans
-------------------------------------------------------------
Pure Pillow functions (no Qt, no numpy), used by the preview and by the
conversion of StampPhoto:

- to_rgb8(): any picture -> 8-bit RGB. 16-bit scans (TIFF / PNG, modes I;16,
  I, F) are scaled down to 8 bits instead of being clipped to white; the EXIF
  orientation is applied and transparent areas are filled with white.
- analyse(): finds the stamp on its support (scanner lid, black or greyish
  card): colour of the support, angle of the stamp, box of the stamp including
  its perforation teeth.
- retouch(): rotation by quarter turns, automatic straightening (plus a manual
  correction), crop at the edge of the teeth leaving a margin of a few
  pixels, and replacement of the colour of the support (between the teeth and
  in the margin) by the colour chosen.

How the stamp is found: the colour of the support is the median colour of the
border of the picture; every pixel far enough from it (threshold computed
with Otsu's method on the distance to the support colour) belongs to the
stamp. The support is what can be reached from the border through
support-coloured pixels: the dark inks inside the stamp are therefore never
taken for the support. The work is done on a reduced copy (ANALYSIS_SIZE) and
applied to the full picture.

Author: Boris du Reau
Date: 2026-12-06
"""
from dataclasses import dataclass
from typing import Optional, Tuple

from PIL import Image, ImageChops, ImageFilter, ImageOps

ANALYSIS_SIZE = 420          # longest side of the copy used to find the stamp
MAX_AUTO_ANGLE = 15.0        # automatic straightening: -15..+15 degrees
MIN_STAMP_FRACTION = 0.03    # the stamp covers 3% .. 98% of the picture, else "not found"
MAX_STAMP_FRACTION = 0.98
# Checks that there is a real support around ONE stamp (a photo already cropped, a booklet
# pane or a sheet must be left as they are):
MIN_FILL = 0.70              # the stamp fills at least 70% of its box (teeth included)
MIN_DARKER = 30              # Auto tolerance: support darker than the edge of the stamp by 30 levels

Color = Tuple[int, int, int]


# ============================================================================
# Any picture -> 8-bit RGB
# ============================================================================
def _to_8bit_grey(im: Image.Image) -> Image.Image:
    """16-bit / 32-bit grey picture -> 8-bit 'L', scaled on the range used by
    the picture (a 16-bit scan uses 0..65535, a picture saved as 'I' may use 0..255)."""
    if im.mode.startswith("I;16"):
        im = im.convert("I")
    if im.mode == "F":
        low, high = im.getextrema()
    else:
        low, high = 0, im.getextrema()[1]
        if high <= 255:
            return im.point(lambda v: v).convert("L") if im.mode != "L" else im
        high = 65535 if high <= 65535 else high
    if high <= low:
        return Image.new("L", im.size, 0)
    scale = 255.0 / (high - low)
    return im.point(lambda v: (v - low) * scale).convert("L")


def to_rgb8(im: Image.Image) -> Image.Image:
    """Picture ready to be processed and saved as JPG: EXIF orientation applied,
    16-bit scans reduced to 8 bits (not clipped), transparent areas filled with white."""
    im = ImageOps.exif_transpose(im)
    if im.mode in ("I", "F") or im.mode.startswith("I;16"):
        im = _to_8bit_grey(im)
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        background = Image.new("RGB", im.size, (255, 255, 255))
        background.paste(im, mask=im.getchannel("A"))
        return background
    return im.convert("RGB")


# ============================================================================
# Settings and analysis
# ============================================================================
@dataclass
class RetouchSettings:
    """What to do with a picture. quarter_turns and angle_offset are per picture,
    the others are the options of the Retouching panel."""
    quarter_turns: int = 0            # 1 = 90 degrees clockwise
    straighten: bool = False          # automatic straightening
    angle_offset: float = 0.0         # manual correction, degrees (clockwise > 0)
    crop: bool = False                # crop at the edge of the perforation teeth
    margin: int = 10                  # pixels of the full picture kept around the teeth
    change_background: bool = False
    background: Color = (255, 255, 255)
    tolerance: int = 0                # 0 = automatic threshold, else 1..255

    def is_identity(self) -> bool:
        return (self.quarter_turns % 4 == 0 and not self.straighten and abs(self.angle_offset) < 0.01
                and not self.crop and not self.change_background)

    def needs_analysis(self) -> bool:
        return self.straighten or self.crop or self.change_background


@dataclass
class Analysis:
    """Result of analyse(), in coordinates of the picture analysed."""
    found: bool = False
    support: Color = (0, 0, 0)        # colour of the support
    threshold: int = 40               # distance to the support colour above which a pixel is "stamp"
    angle: float = 0.0                # rotation (degrees, clockwise) that straightens the stamp
    box: Optional[Tuple[int, int, int, int]] = None   # stamp after straightening (full-size coords)
    box_precision: int = 0            # uncertainty of box (pixels of the full picture)
    message: str = ""


def _pixels(im: Image.Image):
    """Pixel values (get_flattened_data from Pillow 12, getdata before)."""
    getter = getattr(im, "get_flattened_data", None)
    return list(getter() if getter else im.getdata())


def _median(values):
    values = sorted(values)
    return values[len(values) // 2] if values else 0


def _border_pixels(im: Image.Image, width_fraction=0.03):
    """Pixels of a frame along the four sides of the picture."""
    w, h = im.size
    b = max(1, int(min(w, h) * width_fraction))
    parts = [im.crop((0, 0, w, b)), im.crop((0, h - b, w, h)),
             im.crop((0, b, b, h - b)), im.crop((w - b, b, w, h - b))]
    pixels = []
    for part in parts:
        if part.width > 0 and part.height > 0:
            pixels.extend(_pixels(part))
    return pixels


def support_colour(im: Image.Image) -> Color:
    pixels = _border_pixels(im)
    return tuple(_median([p[c] for p in pixels]) for c in range(3))


def distance_map(im: Image.Image, colour: Color) -> Image.Image:
    """'L' picture: largest difference of the three channels with the colour."""
    diff = ImageChops.difference(im, Image.new("RGB", im.size, colour))
    r, g, b = diff.split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b)


def otsu_threshold(grey: Image.Image) -> int:
    hist = grey.histogram()[:256]
    total = sum(hist)
    if not total:
        return 40
    sum_all = sum(i * h for i, h in enumerate(hist))
    best, best_t, w_b, sum_b = -1.0, 40, 0, 0.0
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b, m_f = sum_b / w_b, (sum_all - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best:
            best, best_t = between, t
    return best_t


def _threshold(dist: Image.Image, tolerance: int) -> int:
    if tolerance:
        return max(1, min(254, int(tolerance)))
    # Otsu, but never below the noise of the support
    border = _border_pixels(dist.convert("RGB"))
    noise = sorted(p[0] for p in border)
    noise_98 = noise[int(len(noise) * 0.98)] if noise else 0
    return max(otsu_threshold(dist), noise_98 + 8, 18)


def dilate(mask: Image.Image, radius: int = 1) -> Image.Image:
    """Binary dilation (255 / 0 mask) by `radius` pixels; a box blur is much faster
    than a rank filter."""
    return mask.filter(ImageFilter.BoxBlur(radius)).point(lambda v: 255 if v > 0 else 0)


def erode(mask: Image.Image, radius: int = 1) -> Image.Image:
    return ImageChops.invert(dilate(ImageChops.invert(mask), radius))


def opening(mask: Image.Image, radius: int = 1) -> Image.Image:
    """Removes the specks smaller than about 2 x radius pixels."""
    return dilate(erode(mask, radius), radius)


def stamp_mask(im: Image.Image, support: Color, threshold: int) -> Image.Image:
    """'L' mask (255 = stamp) of a reduced picture: everything that cannot be reached
    from the border through support-coloured pixels. Specks of dust are removed."""
    dist = distance_map(im, support)
    support_like = dist.point(lambda v: 255 if v <= threshold else 0)
    # Specks of dust on the support: opening of the "stamp" pixels
    stamp_px = ImageChops.invert(support_like)
    stamp_px = opening(stamp_px, 1)
    support_like = ImageChops.invert(stamp_px)
    # Support reachable from the border (geodesic dilation, done by Pillow in C)
    w, h = im.size
    frame = Image.new("L", (w, h), 255)
    frame.paste(0, (1, 1, w - 1, h - 1))
    reach = ImageChops.multiply(frame, support_like)
    for _ in range(2 * (w + h)):
        grown = ImageChops.multiply(dilate(reach, 2), support_like)
        if ImageChops.difference(grown, reach).getbbox() is None:
            break
        reach = grown
    return ImageChops.invert(reach)


def robust_box(mask: Image.Image, min_fraction=0.01):
    """Box of the mask ignoring rows / columns that hold almost nothing."""
    w, h = mask.size
    cols = _pixels(mask.resize((w, 1), Image.Resampling.BOX))
    rows = _pixels(mask.resize((1, h), Image.Resampling.BOX))
    limit = 255 * min_fraction
    xs = [i for i, v in enumerate(cols) if v > limit]
    ys = [i for i, v in enumerate(rows) if v > limit]
    if not xs or not ys:
        return None
    return xs[0], ys[0], xs[-1] + 1, ys[-1] + 1


def _box_area(mask: Image.Image, angle: float) -> float:
    rotated = mask.rotate(-angle, resample=Image.Resampling.NEAREST, expand=True, fillcolor=0)
    box = robust_box(rotated)
    if box is None:
        return float("inf")
    return (box[2] - box[0]) * (box[3] - box[1])


def find_angle(mask: Image.Image) -> float:
    """Clockwise rotation (degrees) that makes the box of the stamp smallest:
    the stamp is then square with the picture."""
    small = mask
    if max(mask.size) > 400:
        small = mask.copy()
        small.thumbnail((400, 400), Image.Resampling.NEAREST)
    best = min((_box_area(small, a / 2.0), a / 2.0)
               for a in range(int(-MAX_AUTO_ANGLE * 2), int(MAX_AUTO_ANGLE * 2) + 1))[1]
    fine = min((_box_area(mask, best + d / 10.0), best + d / 10.0) for d in range(-6, 7))[1]
    return round(fine, 1)


def _reduced(im: Image.Image, size=ANALYSIS_SIZE):
    """Reduced copy and its scale (reduced / full)."""
    scale = min(1.0, size / max(im.size))
    if scale >= 1.0:
        return im, 1.0
    small = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))),
                      Image.Resampling.BILINEAR)
    return small, small.width / im.width


def _rotate(im: Image.Image, angle: float, fill) -> Image.Image:
    if abs(angle) < 0.01:
        return im
    return im.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=fill)


def analyse(im: Image.Image, settings: RetouchSettings) -> Analysis:
    """Find the stamp on a picture already turned by quarter turns (8-bit RGB)."""
    small, scale = _reduced(im)
    support = support_colour(small)
    threshold = _threshold(distance_map(small, support), settings.tolerance)
    mask = stamp_mask(small, support, threshold)
    box = robust_box(mask)
    result = Analysis(support=support, threshold=threshold)
    if box is None:
        result.message = "no stamp"
        return result
    fraction = (box[2] - box[0]) * (box[3] - box[1]) / float(small.width * small.height)
    if not MIN_STAMP_FRACTION <= fraction <= MAX_STAMP_FRACTION:
        result.message = "no support" if fraction > MAX_STAMP_FRACTION else "no stamp"
        return result
    # A real support: one compact object, and (Auto tolerance) a support darker than the
    # edge of the stamp (paper, teeth). Otherwise the picture is left as it is.
    fill = _fill_ratio(mask, box)
    if fill < MIN_FILL:
        result.message = "several objects"
        return result
    if not settings.tolerance:
        support_level = _luminance(support)
        edge_level = _edge_level(small, mask, box)
        if edge_level is None or support_level > edge_level - MIN_DARKER:
            result.message = "no dark support"
            return result
    result.found = True
    if settings.straighten:
        result.angle = find_angle(mask)
    angle = result.angle + settings.angle_offset
    if abs(angle) >= 0.01:
        mask = mask.rotate(-angle, resample=Image.Resampling.NEAREST, expand=True, fillcolor=0)
        box = robust_box(mask) or box
    # Box in coordinates of the full picture rotated by `angle` (refined at full size by retouch)
    result.box = tuple(int(round(v / scale)) for v in box)
    result.box_precision = int(round(2.0 / scale)) + 2
    return result


def _luminance(colour) -> float:
    return 0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]


def _fill_ratio(mask: Image.Image, box) -> float:
    """Part of the box covered by the stamp (1.0 = full rectangle)."""
    part = mask.crop(box)
    hist = part.histogram()
    total = part.width * part.height
    return (hist[255] / float(total)) if total else 0.0


def _edge_level(im: Image.Image, mask: Image.Image, box):
    """Median luminance of the outer band of the stamp (paper and teeth), or None."""
    x0, y0, x1, y1 = box
    band = max(2, int(min(x1 - x0, y1 - y0) * 0.06))
    ring = mask.crop(box)
    if ring.width <= 2 * band or ring.height <= 2 * band:
        return None
    ring.paste(0, (band, band, ring.width - band, ring.height - band))
    hist = im.crop(box).convert("L").histogram(mask=ring)
    total = sum(hist)
    if not total:
        return None
    count = 0
    for level, n in enumerate(hist):
        count += n
        if count >= total / 2:
            return level
    return 255


def refine_box(im: Image.Image, box, precision: int, support: Color, threshold: int):
    """Exact box of the stamp (tips of the teeth) at full size, looked for around
    the box found on the reduced copy."""
    x0, y0, x1, y1 = box
    p = max(2, precision)
    area = (max(0, x0 - p), max(0, y0 - p), min(im.width, x1 + p), min(im.height, y1 + p))
    part = im.crop(area)
    stamp_px = distance_map(part, support).point(lambda v: 255 if v > threshold else 0)
    stamp_px = opening(stamp_px, 1)
    exact = robust_box(stamp_px, min_fraction=0.02)
    if exact is None:
        return box
    return (area[0] + exact[0], area[1] + exact[1], area[0] + exact[2], area[1] + exact[3])


# ============================================================================
# Retouching
# ============================================================================
def retouch(im: Image.Image, settings: RetouchSettings, analysis: Analysis = None):
    """Apply the settings to an 8-bit RGB picture. Returns (picture, analysis).
    When the stamp cannot be found, only the rotations are applied."""
    if settings.quarter_turns % 4:
        im = im.transpose({1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180,
                           3: Image.Transpose.ROTATE_90}[settings.quarter_turns % 4])
    if not settings.needs_analysis():
        if abs(settings.angle_offset) >= 0.01:
            im = _rotate(im, settings.angle_offset, support_colour(im))
        return im, analysis
    if analysis is None:
        analysis = analyse(im, settings)
    if not analysis.found:
        if abs(settings.angle_offset) >= 0.01:
            im = _rotate(im, settings.angle_offset, analysis.support)
        return im, analysis

    support = analysis.support
    angle = analysis.angle + settings.angle_offset
    im = _rotate(im, angle, support)

    if settings.crop and analysis.box:
        m = max(0, int(settings.margin))
        x0, y0, x1, y1 = refine_box(im, analysis.box, analysis.box_precision, support, analysis.threshold)
        # The margin may go beyond the picture: the missing part is filled with the support colour
        crop_box = (x0 - m, y0 - m, x1 + m, y1 + m)
        canvas = Image.new("RGB", (crop_box[2] - crop_box[0], crop_box[3] - crop_box[1]), support)
        canvas.paste(im.crop((max(0, crop_box[0]), max(0, crop_box[1]),
                              min(im.width, crop_box[2]), min(im.height, crop_box[3]))),
                     (max(0, -crop_box[0]), max(0, -crop_box[1])))
        im = canvas

    if settings.change_background:
        im = replace_support(im, support, analysis.threshold, settings.background)
    return im, analysis


def replace_support(im: Image.Image, support: Color, threshold: int, colour: Color) -> Image.Image:
    """Replace the support (between the teeth, around the stamp) by `colour`.
    The support is found on a reduced copy, then followed at full size along the
    edge of the teeth, with a soft edge of one pixel."""
    small, scale = _reduced(im)
    reach_small = ImageChops.invert(stamp_mask(small, support, threshold))
    # Slightly larger than the support found, then cut exactly at full size
    reach_small = dilate(reach_small, 1)
    reach = reach_small.resize(im.size, Image.Resampling.BILINEAR).point(lambda v: 255 if v > 0 else 0)
    support_like = distance_map(im, support).point(lambda v: 255 if v <= threshold else 0)
    mask = ImageChops.multiply(reach, support_like)
    mask = dilate(mask, 1).filter(ImageFilter.GaussianBlur(0.8))
    return Image.composite(Image.new("RGB", im.size, colour), im, mask)


def output_dpi(source_dpi, source_long_side: int, output_long_side: int):
    """Resolution of a reduced picture, so that its size in mm stays right
    (1200 dpi reduced to a third -> 400 dpi). None when the source has none."""
    if not source_dpi or not source_long_side:
        return None
    ratio = output_long_side / float(source_long_side)
    return (round(source_dpi[0] * ratio, 1), round(source_dpi[1] * ratio, 1))
