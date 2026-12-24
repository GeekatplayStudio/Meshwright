"""
Letter shapes for labels cut into a model (roadmap: part labels; later the name
plate). Text becomes flat outlines in millimetres, from the bundled font, ready to be
engraved by the cut code.

The font is Atkinson Hyperlegible Bold (SIL Open Font License 1.1, the licence beside
it in engine/data/fonts): made for legibility, so 1, l and I, and 0 and O, stay apart
when small, which is what a label on a print needs. fontTools reads it; nothing here
draws pixels.

Curves are cut into straight pieces no more than `tolerance` from the curve. Letters
that overlap (a font's accents, or touching letters) are merged, so the outlines never
cross: outer edges anticlockwise, holes (the inside of an O) clockwise. Letters are set a
little wider apart than the font's own spacing, and any wall still thinner than a
printer can make (AA, VV at small sizes) is filled in, so no sliver is left between
two engraved letters.
"""
from __future__ import annotations

import io
import os
from functools import lru_cache

import numpy as np

from engine import i18n

FONT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "fonts",
                         "AtkinsonHyperlegible-Bold.ttf")
MAX_CHARACTERS = 8
TOLERANCE_MM = 0.02             # how far a straight piece may stray from the curve
TRACKING_EM = 0.06              # extra room between letters, as a share of the font's size
CLOSE_MM = 0.2                  # a wall between letters thinner than twice this is filled in


class TextError(ValueError):
    """
    A refusal written for the person. `code` and `params`: which message it is, so a plinth
    can say the same of its name (plinth.name_words) in the person's language.
    """

    def __init__(self, message, code: str | None = None, params: dict | None = None):
        super().__init__(message)
        self.code, self.params = code, dict(params or {})


def _refusal(code: str, **params) -> TextError:
    return TextError(i18n.t(code, **params), code, params)


@lru_cache(maxsize=1)
def _font():
    try:
        from fontTools.ttLib import TTFont
    except ImportError as why:                                     # an install that missed it
        raise _refusal("engine.text_mesh.no_fonttools") from why
    try:
        # Read whole, so the file is not held open while Meshwright runs (an update or a
        # reinstall replaces it).
        with open(FONT_FILE, "rb") as handle:
            font = TTFont(io.BytesIO(handle.read()), lazy=True)
    except OSError as why:
        raise _refusal("engine.text_mesh.no_font") from why
    glyphs = font.getGlyphSet()
    cmap = font.getBestCmap()
    units = float(font["head"].unitsPerEm)
    cap = float(getattr(font["OS/2"], "sCapHeight", 0) or 0.7 * units)
    return font, glyphs, cmap, units, cap


def available() -> bool:
    """Whether labels can be made on this install."""
    try:
        _font()
        return True
    except TextError:
        return False


def clean(text, limit: int = MAX_CHARACTERS) -> str:
    """The label as it will be cut: trimmed, at most `limit` characters, every letter in the font."""
    text = " ".join(str(text or "").split())
    if not text:
        raise _refusal("engine.text_mesh.empty")
    if len(text) > limit:
        raise _refusal("engine.text_mesh.too_long", limit=limit)
    _, _, cmap, _, _ = _font()
    missing = sorted({ch for ch in text if ch != " " and ord(ch) not in cmap})
    if missing:
        raise _refusal("engine.text_mesh.no_glyph", missing=" ".join(missing))
    return text


class _Flatten:
    """A fontTools pen that keeps each contour as straight pieces (font units)."""

    def __init__(self, glyphs, step: float):
        from fontTools.pens.basePen import BasePen

        outer = self

        class Pen(BasePen):
            def _moveTo(self, p):
                outer.close()
                outer.current = [p]

            def _lineTo(self, p):
                outer.current.append(p)

            def _curveToOne(self, p1, p2, p3):
                p0 = np.array(self._getCurrentPoint())
                a, b, c = np.array(p1), np.array(p2), np.array(p3)
                n = outer.pieces(np.linalg.norm(a - p0) + np.linalg.norm(b - a) + np.linalg.norm(c - b))
                for t in np.arange(1, n + 1) / n:
                    s = 1 - t
                    outer.current.append(tuple(s ** 3 * p0 + 3 * s * s * t * a + 3 * s * t * t * b + t ** 3 * c))

            def _qCurveToOne(self, p1, p2):
                p0 = np.array(self._getCurrentPoint())
                a, b = np.array(p1), np.array(p2)
                n = outer.pieces(np.linalg.norm(a - p0) + np.linalg.norm(b - a))
                for t in np.arange(1, n + 1) / n:
                    s = 1 - t
                    outer.current.append(tuple(s * s * p0 + 2 * s * t * a + t * t * b))

            def _closePath(self):
                outer.close()

            _endPath = _closePath

        self.pen = Pen(glyphs)
        self.step = step
        self.contours, self.current = [], []

    def pieces(self, length: float) -> int:
        return int(np.clip(np.ceil(length / self.step), 2, 24))

    def close(self):
        if len(self.current) >= 3:
            self.contours.append(np.asarray(self.current, dtype=np.float64))
        self.current = []


@lru_cache(maxsize=512)
def _glyph(ch: str):
    """One letter's contours in font units, cut into pieces fine enough for 40 mm letters."""
    _, glyphs, cmap, units, cap = _font()
    glyph = glyphs[cmap[ord(ch)]]
    # Pieces about as long as a curve may stray TOLERANCE_MM over, at the largest size.
    scale = 40.0 / cap
    flat = _Flatten(glyphs, step=max(np.sqrt(8 * TOLERANCE_MM * 40.0) / scale, 1.0))
    glyph.draw(flat.pen)
    flat.close()
    return tuple(flat.contours), float(glyph.width)


def filled(contours, rule: str):
    """
    Outlines as one manifold3d shape. `rule` says what is inside where they overlap or
    nest: "non_zero" or "even_odd". manifold3d 4 took away FillRule and names each rule
    as its own constructor; older ones have only FillRule, so both are asked for here.
    """
    import manifold3d

    make = getattr(manifold3d.CrossSection, rule, None)
    if make is not None:
        return make(contours)
    return manifold3d.CrossSection(contours, {"non_zero": manifold3d.FillRule.NonZero,
                                              "even_odd": manifold3d.FillRule.EvenOdd}[rule])


@lru_cache(maxsize=1024)
def _shape(text: str, height_mm: float, tolerance: float):
    import manifold3d

    _, _, _, units, cap = _font()
    scale = float(height_mm) / cap
    contours, x = [], 0.0
    for ch in text:
        mine, width = _glyph(ch)
        contours += [(c + [x, 0.0]) * scale for c in mine]
        x += width + TRACKING_EM * units
    if not contours:
        raise _refusal("engine.text_mesh.no_letters")
    shape = filled(contours, "non_zero")
    # Fill walls between letters too thin to print: grow, then shrink back.
    shape = shape.offset(CLOSE_MM, manifold3d.JoinType.Round).offset(-CLOSE_MM, manifold3d.JoinType.Round)
    shape = shape.simplify(tolerance / 4)
    lo, hi = (np.asarray(b) for b in np.reshape(shape.bounds(), (2, 2)))
    shape = shape.translate(tuple(-(lo + hi) / 2))
    rings = tuple(np.asarray(p, dtype=np.float64) for p in shape.to_polygons() if len(p) >= 3)
    return rings, float(hi[0] - lo[0]), float(hi[1] - lo[1])


def outlines(text: str, height_mm: float, tolerance: float = TOLERANCE_MM, limit: int = MAX_CHARACTERS):
    """
    `text` as flat outlines `height_mm` tall (the height of its capitals), centred on
    (0, 0), reading left to right with up along +y. Returns (list of rings, width,
    height) in mm: outer edges anticlockwise, holes clockwise, none crossing.
    """
    text = clean(text, limit)
    rings, width, height = _shape(text, round(float(height_mm), 6), float(tolerance))
    return [r.copy() for r in rings], width, height
