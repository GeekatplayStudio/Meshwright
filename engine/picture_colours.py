"""
Colours from a picture: give a model the few colours of a picture of it, in the same places.

The case this is for: an AI picture of a character (one view, flat toy colours, a plain
light background) and the 3D model made from it, whose texture came out muddy. The
picture has five clean colours; the model has dozens of murky ones. What the person wants
is the model in the picture's five, each where the picture puts it.

Reading colour off a picture by place needs to know where each face of the model lands in
it, so the work is in five steps, each one measured and each one able to say no:

1. **The figure is cut out of the picture.** The background is modelled from the
   picture's border as a smooth gradient, and everything clearly unlike it is the figure.
   A busy background, or a figure that fills the frame, is refused: there is nothing to
   measure an outline against.
2. **The picture's colours are found.** Shades of one paint (a cyan suit in shadow, a
   yellow lit almost white) are one colour; black and white are told apart by lightness.
3. **The model is posed like the picture.** Its outline is compared with the figure's
   for many turns and tilts, then the best few are refined, last with a little
   perspective. How well the outlines agree (intersection over union) is the measure of
   the fit, and it is reported.
4. **Each face that the camera sees reads the picture's colour where it lands.** Faces
   behind others are found with a depth buffer; faces seen nearly edge-on are not
   trusted, since a pixel of the picture there spans a long strip of the model.
5. **Everything the picture does not show is given the colour of the part it belongs
   to.** The model's own colours, poor as they are, still say which faces belong
   together: the back of a sleeve is the same paint as its front. Each such region
   votes with its seen faces; a region nobody can see takes what its own colour got
   elsewhere, or else its neighbour's.

Whether the picture is of this model, seen this way, is measured twice: the outlines must
agree, and the model's own colours must line up with the picture's (an outline alone also
fits other figures on a round base, and the same figure flipped left to right). When either
fails, the colours are not placed at all: each of the model's own colours is matched to the
most alike colour of the picture instead, and the person is told so and why. A model with
no colours of its own, or too few to line up with anything (a grey figure on a dark base),
has only the outline to go on, and the outline must then agree more closely.

Everything here is plain numpy, scipy and OpenCV: no ray casting, so nothing depends on
Embree being present.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass

import numpy as np
from scipy import ndimage as ndi
from scipy import sparse
from scipy.optimize import minimize
from scipy.sparse import csgraph

from engine import colour_math as CM
from engine import filament_colours as FC

PICTURE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
# The picture is read at most this many pixels on its longest side: the raccoon's 1728 x 2304
# picture read at 1024 x 768 is cut out and its colours found in under half a second, and
# the model, 500 mm tall, is then still 1.4 pixels a millimetre.
WORK_SIDE = 1024
# Smaller than this and the figure is a few dozen pixels tall: too few to place colours by.
MIN_SIDE = 96

# ------------------------------------------------------------------ cutting out the figure
# The band around the picture's edge taken to be background, as a share of its longest side.
BORDER_SHARE = 0.017
# A background whose border varies by more than this (CIELAB distance, 90th percentile, after
# its smooth gradient is taken away) is not plain: a room, a scene, a pattern.
BUSY_BACKGROUND = 9.0
# A pixel this far from the background (CIELAB) is the figure...
SUBJECT_DE = 6.0
# ...and so is one only this far, if it is also lighter than the background. White on
# light grey is the weak spot: half the raccoon's white pixels are within 6 of its backdrop,
# a quarter within 3.3.
FAINT_DE = 3.0
FAINT_LIGHTER = 1.5
# A hole inside the figure (between an arm and the body) is background when it is plain
# and larger than this share of the figure; a smaller one, or one whose lightness varies
# (std of L above HOLE_TEXTURE), is part of the figure that happens to match the backdrop.
HOLE_SHARE = 0.0015
HOLE_TEXTURE = 1.5
# When the border is not plain, but this share of it is once what stands out is left out of
# the backdrop's fit, the rest of the border is the figure running off the edge. Chosen, not
# measured: a figure touching one side of a portrait picture covers well under a fifth of the border.
TOUCHING_PLAIN = 0.8
# The figure must cover between these shares of the picture.
MIN_SUBJECT, MAX_SUBJECT = 0.01, 0.92

# ------------------------------------------------------------------ the picture's colours
# k-means first finds this many colours in the figure (CIELAB), then shades of one paint are joined.
KMEANS = 14
# ...from this many of its pixels, picked at random; every pixel is then given its nearest.
KMEANS_SAMPLE = 120_000
# Below this CIELAB chroma a colour has no hue worth the name: black, grey or white.
NEUTRAL_CHROMA = 14.0
# Neutrals are one colour unless their lightness is this far apart with nothing between:
# the raccoon's black (L 7, 18 and 35) and white (L 72 and 90) split at the 37 gap.
NEUTRAL_GAP = 25.0
# ...or when, between them, the figure has fewer pixels of a lightness than this share of
# what it has at the lighter or darker of the two (CIELAB L in bins of 2, smoothed over 3).
# Measured: discrete greys leave nothing between (0), the raccoon's black and white 0.04, the
# test figure's shaded white ball 0.55 at its sparsest.
VALLEY_SHARE = 0.15
# Nor does one paint of neutral shades span more lightness than this, darkest to lightest:
# a greyscale photograph has every lightness from black to white, and is not one grey.
# The widest shading measured on one paint is the test figure's white ball, 38.
NEUTRAL_SPAN = 45.0
# A colour joins another of like hue (degrees, CIELAB) when within HUE_JOIN of any of its
# shades and within HUE_LEAD of its main one. The second keeps shades from walking round the
# wheel; the first is why a shadowed cyan (hue 243) joins the lit one (210) through its
# mid shade (221), which a single threshold to the main shade alone would have refused.
HUE_JOIN = 30.0
HUE_LEAD = 45.0
# The paint of a colour is the shade most of the figure shows; only a shade covering nearly
# as much (this share of it) can take its place, by having more colour. Not more freely:
# cyan is most saturated when light, and at 0.5 the raccoon's suit became its highlight.
LEAD_SHARE = 0.9
# A colour covering less of the figure than this is a highlight or an edge, not a paint.
MIN_COLOUR_SHARE = 0.003
# A colour under THIN_SHARE of the figure of which less than THIN_CORE is left once RIM_PX
# is taken off all its edges is the blend between two paints, not a paint. Measured: the
# blends of a resized JPEG raccoon (1.3-1.5 % of the figure) keep 10-15 %, its real colours
# 65-86 %; on busy pictures real colours under 2 % kept 23 % or more.
THIN_SHARE = 0.02
THIN_CORE = 0.2
# The figure's rim, this many pixels deep at the working size, is left out when its colours
# are found: two pixels is the blend a resized or JPEG picture leaves at an edge.
RIM_PX = 2.0
# Shades of one paint are parted, when more colours are asked for, only this far apart
# (CIEDE2000). Chosen, not measured: two colours 10 apart are plainly different side by side.
SPLIT_DE = 10.0
# Most colours the picture can be said to have.
MAX_COLOURS = 16

# ------------------------------------------------------------------ posing the model
# The outline is compared at three sizes: the figure this many pixels tall.
COARSE_PX, REFINE_PX, FINAL_PX = 96, 160, 400
# Surface points per pixel side when drawing an outline: at 2 a pixel square-on gets four
# on average and a gap is left in 1 pixel in 55 (Poisson), which a closing of one pixel fills.
POINTS_PER_PIXEL = 2.0
MAX_OUTLINE_POINTS = 3_000_000
# Turns tried before refining: all the way round, and from a little below to well above.
COARSE_YAWS = tuple(range(-180, 180, 10))
COARSE_PITCHES = (-10, 0, 10, 20, 30, 40)
# Perspective is the model's radius over the camera's distance: 0 is a camera infinitely far,
# 0.25 one four radii away. The raccoon picture fits best at 0.23.
MAX_PERSPECTIVE = 0.8
# Poses whose outlines agree within NEAR_FIT of the best (at REFINE_PX) are refined with
# perspective; those then within NEAR_FIT_FINAL (at FINAL_PX) are told apart by colour.
NEAR_FIT = 0.03
NEAR_FIT_FINAL = 0.02
# Colours are placed by where they are only when the outlines agree this well (IoU)...
MIN_FIT = 0.8
# ...and the model's own colours line up with the picture's at least this well (consistency).
# Measured on the raccoon: 0.69-0.74 for its own picture over its two best poses, 0.31-0.41 for
# it flipped left to right (0.41 for a lossless flip, 0.32 for a JPEG one), 0.00 for four other
# figures; the test figure 0.95. Halfway between the flip and its own picture. Otherwise
# each model colour is matched to the most alike picture colour instead.
MIN_CONSISTENT = 0.55
# Own colours can confirm a picture only when there are enough of them in what it shows:
# at least this many over 1 % of the seen surface, none covering more than this share. The
# raccoon's own colours: 15 groups, the largest 15 %; reduced to two (figure and base), 2
# groups with 92 % in one and a consistency of 0.12 against its own picture. Other figures
# put its largest at 27-57 %, so they are still confirmed (and refused) by colour.
CONFIRM_GROUPS = 3
CONFIRM_DOMINANT = 0.6
# A model with no colours of its own has only the outline to go on, and other figures on a
# round base agreed with the raccoon's up to 0.90 (its own picture: 0.95).
MIN_FIT_ALONE = 0.93

# ------------------------------------------------------------------ reading colour off faces
# Model points per cell of the depth buffer on a surface facing the camera: a cell no front
# point lands in shows the back of the model through it, and at 10 that is 1 cell in 20,000
# (Poisson). The slack, in cells, within which a face still counts as in front, plus its
# slope across one and a half cells. Checked against ray casting: on the raccoon 38 % of its
# surface is seen by depth where the prototype's Embree rays to every face centre found 40 %;
# on the test figure the two agree on 97 % of the surface facing the camera.
DEPTH_POINTS = 10.0
DEPTH_SLACK = 1.0
# Faces turned further from the camera than this (cosine) read their colour from a pixel
# spanning a long strip of the model: the region's vote decides for them instead.
GRAZING_COS = 0.3
# A region votes when at least this share of it, and this share of the model's surface, is seen.
REGION_SEEN = 0.05
REGION_SEEN_OF_MODEL = 2e-6
# A model colour whose seen parts agree this well on one picture colour hands that colour
# to its unseen parts too (the far side of a tail striped like the near side)...
COLOUR_AGREES = 0.6
# ...when they are at least this share of the model's surface. A smaller one is more likely a
# fleck of noise in the model's texture than a part of it, and follows what surrounds it.
OWN_COLOUR_MIN = 1e-4
# A patch read off the picture smaller than this many of its pixels, where the part of the
# model it lies on votes for another colour, takes the vote. Measured on the raccoon after
# the usual 0.8 mm tidy: islands of 0.64-4 mm2 went from 172 to 39 at 9 pixels (no fewer at
# 16 or 36), those of 4-25 mm2 from 89 to 83 (48 at 16, 28 at 36). Not more: at 16 and 36
# the thin black line of its smile, broken into short pieces inside the white muzzle, was
# partly erased; at 9 it stays, as do its eyes, the stars on its chest and back and its gun's tips.
ISLAND_PX = 9.0


# ------------------------------------------------------------------ matching by likeness
# Colours are compared by hue in full once their CIELAB chroma reaches FULL_HUE_CHROMA, and
# less below it; HUE_WEIGHT is how far apart opposite hues are against LIGHTNESS_UNIT of
# lightness. Opposite hues count as 3 units and L 50 as one, so a hue 30 degrees off costs as
# much as L 39 darker. Chosen so that a dull teal is cyan and a mid grey still grey (tests).
FULL_HUE_CHROMA = 25.0
HUE_WEIGHT = 1.5
LIGHTNESS_UNIT = 50.0


class PictureNotUsable(ValueError):
    """The picture cannot be used — carries the sentence shown to the person."""


# ------------------------------------------------------------------ reading the picture
def read_picture(path: str, side: int = WORK_SIDE):
    """
    The picture as RGB (H, W, 3) uint8 with its longest side at most `side`, and its
    alpha as a bool mask of the figure when it has a real transparent background, else None.
    """
    import os

    from PIL import Image, ImageOps, UnidentifiedImageError

    name = os.path.basename(path)
    try:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image)
            image.load()
            original = image.size
            if image.mode.startswith("I"):
                # 16-bit greyscale: Pillow's convert to RGB clips it rather than scaling, and
                # the whole picture comes out white.
                deep = np.asarray(image, dtype=np.float64)
                image = Image.fromarray(np.clip(deep / (257.0 if deep.max() > 255 else 1.0), 0, 255)
                                        .astype(np.uint8))
            alpha = None
            if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
                rgba = image.convert("RGBA")
                a = np.asarray(rgba)[..., 3]
                # A transparent background is the best cut-out there is; an alpha channel
                # that is all opaque (many PNG savers write one) says nothing.
                if (a < 128).mean() > 0.02:
                    alpha = a
                image = rgba
            rgb = image.convert("RGB")
            scale = side / max(rgb.size)
            if scale < 1.0:
                size = (max(1, round(rgb.size[0] * scale)), max(1, round(rgb.size[1] * scale)))
                rgb = rgb.resize(size, Image.Resampling.BOX)
                if alpha is not None:
                    alpha = np.asarray(Image.fromarray(alpha).resize(size, Image.Resampling.BOX))
            out = np.array(rgb, dtype=np.uint8)
    # Pillow says a file is broken in several ways: some of its readers raise ValueError or
    # even SyntaxError on a damaged header.
    except (UnidentifiedImageError, Image.DecompressionBombError, ValueError, SyntaxError):
        raise PictureNotUsable(f"{name} could not be opened as a picture. It may be damaged, or not really a "
                               "picture. Open it in a picture viewer and save it again as PNG or JPG, then try again.")
    except OSError:
        raise PictureNotUsable(f"{name} could not be read. It may be damaged or still downloading. Save it again "
                               "as PNG or JPG, then try again.")
    if min(out.shape[:2]) < MIN_SIDE:
        # Said of the picture as it is, not as it was read: a 4000 x 300 strip is not small,
        # it is too narrow, and "only 1024 x 77" would send the person looking for a bigger file.
        wide, tall = original
        if min(wide, tall) >= MIN_SIDE:
            shape = "short" if wide > tall else "narrow"
            raise PictureNotUsable(f"{name} ({wide} x {tall} pixels) is too {shape} for its size: the figure in it "
                                   "is too small to see where its colours are. Use a picture about as tall as it "
                                   "is wide, or taller, with the figure filling most of it.")
        raise PictureNotUsable(f"{name} is only {wide} x {tall} pixels: too small to see where its colours are. "
                               "Use a picture at least 400 pixels tall.")
    return out, (alpha >= 128 if alpha is not None else None)


def lab_image(rgb) -> np.ndarray:
    """CIELAB (L 0-100) of every pixel, float32."""
    return CM.rgb_to_lab(np.asarray(rgb, dtype=np.float32)).astype(np.float32)


def _largest(mask: np.ndarray) -> np.ndarray:
    label, n = ndi.label(mask)
    if n <= 1:
        return mask
    sizes = np.bincount(label.ravel(), minlength=n + 1)
    sizes[0] = 0
    return label == int(np.argmax(sizes))


def subject_mask(rgb, alpha=None, lab=None) -> np.ndarray:
    """
    Which pixels are the figure, as a bool (H, W) mask.

    The background is taken from the picture's border: a smooth surface (quadratic in x
    and y) is fitted to its lightness and colour, so a backdrop that fades from light to
    lighter is still one backdrop. The figure is what stands clearly apart from it.
    Raises PictureNotUsable when the border is not a plain backdrop, or when what is left
    is too small or fills the whole picture.
    """
    rgb = np.asarray(rgb, dtype=np.uint8)
    h, w = rgb.shape[:2]
    lab = lab_image(rgb) if lab is None else lab
    scale = max(h, w) / 1000.0
    if alpha is not None:
        mask = _largest(ndi.binary_opening(alpha, iterations=1))
        return _checked(_fill_small_holes(mask, lab))

    band = max(4, round(BORDER_SHARE * max(h, w)))
    border = np.zeros((h, w), dtype=bool)
    border[:band] = border[-band:] = True
    border[:, :band] = border[:, -band:] = True
    ys, xs = np.nonzero(border)
    step = max(1, len(ys) // 40_000)
    ys, xs = ys[::step], xs[::step]

    def terms(x, y):
        x, y = x / w, y / h
        return np.stack([np.ones_like(x), x, y, x * x, y * y, x * y], axis=1)

    fit, *_ = np.linalg.lstsq(terms(xs.astype(np.float64), ys.astype(np.float64)), lab[ys, xs].astype(np.float64),
                              rcond=None)
    gy, gx = np.mgrid[0:h, 0:w]
    background = (terms(gx.ravel().astype(np.float64), gy.ravel().astype(np.float64)) @ fit).reshape(h, w, 3)
    distance = np.linalg.norm(lab - background, axis=2)
    if float(np.percentile(distance[ys, xs], 90)) > BUSY_BACKGROUND:
        raise PictureNotUsable(_busy_reason(lab, ys, xs, terms))
    mask = (distance > SUBJECT_DE) | ((distance > FAINT_DE) & (lab[..., 0] > background[..., 0] + FAINT_LIGHTER))
    mask = ndi.binary_opening(mask, iterations=max(1, round(2 * scale)))
    mask = _largest(mask)
    mask = ndi.binary_closing(mask, iterations=max(1, round(3 * scale)))
    return _checked(_fill_small_holes(mask, lab))


def _busy_reason(lab, ys, xs, terms) -> str:
    """
    Why the border is not one plain backdrop: a figure running off the edge of the picture,
    or a background that is not plain. Told apart by fitting the backdrop again to the
    border without what stood out of it: if most of the border is then plain, the rest is
    the figure, cut off by the frame.
    """
    values = lab[ys, xs].astype(np.float64)
    basis = terms(xs.astype(np.float64), ys.astype(np.float64))
    # Started from the border's commonest colour rather than from a fit to all of it, which
    # the figure's pixels drag off the backdrop everywhere.
    keep = np.linalg.norm(values - np.median(values, axis=0), axis=1) <= BUSY_BACKGROUND
    for _ in range(3):
        if keep.sum() < 0.5 * len(keep):
            break
        fit, *_ = np.linalg.lstsq(basis[keep], values[keep], rcond=None)
        keep = np.linalg.norm(values - basis @ fit, axis=1) <= SUBJECT_DE
    plain = float(keep.mean())
    if plain >= TOUCHING_PLAIN:
        return ("The figure runs off the edge of the picture, so its outline is cut off there and cannot be "
                "matched to the model. Use a picture with some plain background all round the figure.")
    return ("The picture's background is not plain, or the figure touches the edge of the picture, so Meshwright "
            "cannot tell the figure from the background. Use a picture of the figure alone on a plain light "
            "background, with some background left all round it, or a PNG with the background removed.")


def _fill_small_holes(mask, lab):
    """Holes in the figure: kept as background only when large and as plain as the backdrop."""
    holes = ndi.binary_fill_holes(mask) & ~mask
    label, n = ndi.label(holes)
    if not n:
        return mask
    index = np.arange(1, n + 1)
    size = ndi.sum(holes, label, index)
    texture = ndi.standard_deviation(lab[..., 0], label, index)
    small = (size < HOLE_SHARE * max(1, int(mask.sum()))) | (texture > HOLE_TEXTURE)
    return mask | np.isin(label, index[small])


def _checked(mask):
    share = float(mask.mean())
    if share < MIN_SUBJECT:
        raise PictureNotUsable("Meshwright could not find the figure in the picture: it is too small, or too like "
                               "the background. Use a picture where the figure fills most of the frame, on a plain "
                               "background of another colour.")
    if share > MAX_SUBJECT:
        raise PictureNotUsable("The figure fills the whole picture, so its outline cannot be seen. Use a picture "
                               "with some plain background all round the figure.")
    return mask


# ------------------------------------------------------------------ the picture's colours
@dataclass
class Palette:
    lab: np.ndarray              # (G, 3) CIELAB of each colour
    rgb: np.ndarray              # (G, 3) uint8
    share: np.ndarray            # (G,) share of the figure's pixels
    labels: np.ndarray           # (H, W) int: colour of each pixel, -1 off the figure
    natural: int                 # how many colours the picture has before any count was asked
    notes: list

    def entries(self) -> list:
        names = distinct_names(self.rgb)
        return [{"hex": FC.rgb_to_hex(self.rgb[g]), "name": names[g],
                 "share_of_picture": round(float(self.share[g]), 4)} for g in range(len(self.rgb))]


def distinct_names(rgbs) -> list:
    """
    A name for each colour that no other in the list shares: two spools both called "cyan"
    send someone to load the wrong one. Two of one name become the darker and the lighter;
    more are numbered from dark to light. FC.name_of never says "darker" or a number, so
    these cannot meet one of its own names.
    """
    rgbs = np.asarray(rgbs, dtype=np.uint8).reshape(-1, 3)
    names = [FC.name_of(c) for c in rgbs]
    light = CM.rgb_to_lab(rgbs.astype(np.float64))[:, 0] if len(rgbs) else np.zeros(0)
    out = list(names)
    for name in set(names):
        same = sorted((i for i, n in enumerate(names) if n == name), key=lambda i: light[i])
        if len(same) == 2:
            out[same[0]], out[same[1]] = f"darker {name}", f"lighter {name}"
        elif len(same) > 2:
            for k, i in enumerate(same, start=1):
                out[i] = f"{name} {k}"
    return out


def _hue(lab):
    return np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360.0


def _angle_gap(a, b):
    return np.abs((np.asarray(a) - np.asarray(b) + 180.0) % 360.0 - 180.0)


def _join_shades(centres, counts, lightness=None) -> list:
    """
    The k-means colours grouped into paints: a list of lists of centre indices, the
    first of each list its main shade (the one covering most of the figure). `lightness`
    is the CIELAB L of the figure's neutral pixels, for telling greys apart.
    """
    chroma = np.hypot(centres[:, 1], centres[:, 2])
    hue = _hue(centres)
    groups = []
    for i in np.argsort(-counts, kind="stable"):
        if chroma[i] < NEUTRAL_CHROMA:
            continue
        best, gap = None, HUE_JOIN
        for g in groups:
            near = float(min(_angle_gap(hue[i], hue[j]) for j in g))
            if near < gap and _angle_gap(hue[i], hue[g[0]]) < HUE_LEAD:
                best, gap = g, near
        if best is None:
            groups.append([int(i)])
        else:
            best.append(int(i))
    # Neutrals by lightness: shading slides a white down towards grey, so they are one
    # paint unless a clear gap of lightness parts them, or a valley: the figure has almost no
    # pixels of the lightness between. The valley is what tells paints from shading when the
    # centres are evenly spaced either way: black, grey, light grey and white 23 apart chained
    # into "one colour", while the test figure's white ball, shaded from L 89 to 51 in steps
    # of 11-14, has its lightness all the way down.
    neutral = [int(i) for i in np.nonzero(chroma < NEUTRAL_CHROMA)[0]]
    neutral.sort(key=lambda i: centres[i, 0])
    density = None
    if lightness is not None and len(lightness):
        bins, _ = np.histogram(lightness, bins=50, range=(0.0, 100.0))
        density = ndi.uniform_filter1d(bins.astype(np.float64), 3)

    def valley(low, high) -> bool:
        if density is None:
            return False
        a, b = (min(49, max(0, int(centres[i, 0] // 2))) for i in (low, high))
        if b - a < 2:
            return False
        return float(density[a + 1:b].min()) < VALLEY_SHARE * min(density[a], density[b])

    runs = []
    for i in neutral:
        if (runs and centres[i, 0] - centres[runs[-1][-1], 0] < NEUTRAL_GAP and not valley(runs[-1][-1], i)
                and centres[i, 0] - centres[runs[-1][0], 0] <= NEUTRAL_SPAN):
            runs[-1].append(i)
        else:
            runs.append([i])
    for run in runs:
        groups.append(sorted(run, key=lambda i: -counts[i]))
    return groups


def _lead(group, centres, counts) -> np.ndarray:
    """
    The paint of a group of shades: the one covering most of the figure, or of those that
    cover nearly as much (LEAD_SHARE), the one with most colour, since shadow darkens a
    paint and soft light washes it out. For a neutral, simply the largest.
    """
    sizes = counts[group]
    chroma = np.hypot(centres[group, 1], centres[group, 2])
    if chroma.max() < NEUTRAL_CHROMA:
        return centres[group[int(np.argmax(sizes))]]
    large = sizes >= LEAD_SHARE * sizes.max()
    return centres[group[int(np.argmax(np.where(large, chroma, -1.0)))]]


def _group_lab(groups, centres, counts) -> np.ndarray:
    """
    Each paint's colour for comparing paints: the mean of its shades, by how much of the figure
    each covers. Not its main shade: once white has taken in yellow, comparing by white alone
    let the pair go on into the light cyan, and asked for three colours the raccoon came out
    56 % cyan.
    """
    return np.array([np.average(centres[g], axis=0, weights=np.maximum(counts[g], 1e-12)) for g in groups])


def _merge_closest(groups, centres, counts):
    """Join the two paints most alike (CIEDE2000 between their mean colours); the smaller joins the larger."""
    lead = _group_lab(groups, centres, counts)
    de = np.asarray(CM.delta_e2000(lead[:, None, :], lead[None, :, :]), dtype=np.float64)
    np.fill_diagonal(de, np.inf)
    a, b = np.unravel_index(int(np.argmin(de)), de.shape)
    weight = [counts[g].sum() for g in groups]
    keep, gone = (a, b) if weight[a] >= weight[b] else (b, a)
    groups[keep] = groups[keep] + groups[gone]
    del groups[gone]


def _split_widest(groups, centres, counts) -> bool:
    """
    Part the paint whose shades are furthest apart into two by lightness. False if none can
    be, or if the two would be less than SPLIT_DE apart: asked for three colours of a
    picture in one, the answer is one, not three names for the same pink.
    """
    best = None
    for gi, g in enumerate(groups):
        if len(g) < 2:
            continue
        order = sorted(g, key=lambda i: centres[i, 0])
        for cut in range(1, len(order)):
            low, high = order[:cut], order[cut:]
            gap = float(np.asarray(CM.delta_e2000(centres[max(low, key=lambda i: counts[i])],
                                                  centres[max(high, key=lambda i: counts[i])])))
            if best is None or gap > best[0]:
                best = (gap, gi, low, high)
    if best is None or best[0] < SPLIT_DE:
        return False
    _, gi, low, high = best
    groups[gi] = sorted(low, key=lambda i: -counts[i])
    groups.append(sorted(high, key=lambda i: -counts[i]))
    return True


def picture_palette(rgb, mask, count: int = 0, lab=None, seed: int = 0) -> Palette:
    """
    The picture's colours: as many as it has (count 0), or exactly `count`, by joining
    the most alike or parting the shades of one paint. Each colour is its paint (_lead):
    the lit colour of a suit, not the average of its light and shadow.
    """
    import cv2

    lab = lab_image(rgb) if lab is None else lab
    # The colours are found from inside the figure: its rim is a blend of paint and backdrop,
    # and on a small or compressed picture the blend covered 1 % of the figure, enough to be
    # a pale "colour" of its own. Every pixel of the figure is then given its nearest.
    inner = ndi.binary_erosion(mask, iterations=max(1, round(RIM_PX * max(mask.shape) / WORK_SIDE)))
    figure = lab[inner] if inner.sum() >= 0.3 * mask.sum() else lab[mask]
    rng = np.random.default_rng(seed)
    sample = figure if len(figure) <= KMEANS_SAMPLE else figure[rng.choice(len(figure), KMEANS_SAMPLE,
                                                                           replace=False)]
    cv2.setRNGSeed(seed)
    k = int(min(KMEANS, len(np.unique(np.round(sample), axis=0))))
    notes = []
    if k < 2:
        centres = sample[:1].astype(np.float32)
    else:
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.2)
        _, _, centres = cv2.kmeans(np.ascontiguousarray(sample, dtype=np.float32), k, None, criteria, 3,
                                   cv2.KMEANS_PP_CENTERS)
    nearest = _nearest(figure, centres)
    counts = np.bincount(nearest, minlength=len(centres)).astype(np.float64)
    used = counts > 0
    centres, counts = centres[used].astype(np.float64), counts[used]
    nearest = np.cumsum(used)[nearest] - 1 if not used.all() else nearest

    grey = np.hypot(figure[:, 1], figure[:, 2]) < NEUTRAL_CHROMA
    groups = _join_shades(centres, counts, figure[grey, 0])
    total = counts.sum()
    every = np.full(mask.shape, -1, dtype=np.int64)
    every[mask] = _nearest(lab[mask], centres)

    def fold(small):
        lead = _group_lab(groups, centres, counts)
        de = np.asarray(CM.delta_e2000(lead[small], lead), dtype=np.float64)
        de[small] = np.inf
        into = int(np.argmin(de))
        groups[into] = groups[into] + groups[small]
        del groups[small]

    # Highlights and edges first: too little of the figure to be a paint of their own.
    while len(groups) > 1:
        weights = [counts[g].sum() / total for g in groups]
        small = int(np.argmin(weights))
        if weights[small] >= MIN_COLOUR_SHARE:
            break
        fold(small)
    # Then the blends where two paints meet: a colour found only in thin lines between others.
    depth = max(1, round(RIM_PX * max(mask.shape) / WORK_SIDE))
    looked = set()
    while len(groups) > 1:
        thin = None
        for gi, members in enumerate(groups):
            key = tuple(sorted(members))
            if key in looked or counts[members].sum() / total >= THIN_SHARE:
                continue
            looked.add(key)
            where = np.isin(every, members)
            if ndi.binary_erosion(where, iterations=depth).sum() < THIN_CORE * where.sum():
                thin = gi
                break
        if thin is None:
            break
        fold(thin)
    while len(groups) > MAX_COLOURS:
        _merge_closest(groups, centres, counts)
    natural = len(groups)
    if count:
        while len(groups) > count:
            _merge_closest(groups, centres, counts)
        while len(groups) < count and _split_widest(groups, centres, counts):
            pass
        if len(groups) < count:
            notes.append(f"The picture has only {len(groups)} distinct colours, so {len(groups)} were used "
                         f"rather than {count}.")

    group_of = np.zeros(len(centres), dtype=np.int64)
    for g, members in enumerate(groups):
        group_of[members] = g
    share = np.array([counts[g].sum() / total for g in groups])
    order = np.argsort(-share, kind="stable")
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    labels = np.full(mask.shape, -1, dtype=np.int64)
    labels[mask] = rank[group_of[every[mask]]]
    labels = _mode_filter(labels, mask, len(groups))
    lead_lab = np.array([_lead(np.asarray(groups[g]), centres, counts) for g in order])
    colours = np.clip(np.round(CM.lab_to_rgb(lead_lab)), 0, 255).astype(np.uint8)
    return Palette(lab=lead_lab, rgb=colours, share=share[order], labels=labels, natural=natural, notes=notes)


def _nearest(points, centres, block: int = 200_000) -> np.ndarray:
    points = np.asarray(points, dtype=np.float32)
    centres = np.asarray(centres, dtype=np.float32)
    out = np.empty(len(points), dtype=np.int64)
    for i in range(0, len(points), block):
        d = ((points[i:i + block, None, :] - centres[None]) ** 2).sum(-1)
        out[i:i + block] = np.argmin(d, axis=1)
    return out


def _mode_filter(labels, mask, count: int) -> np.ndarray:
    """Each pixel takes the colour most common around it: a fleck of highlight is not a paint."""
    import cv2

    size = max(3, round(labels.shape[0] / 400) | 1)
    votes = np.stack([cv2.boxFilter((labels == g).astype(np.float32), -1, (size, size)) for g in range(count)], -1)
    return np.where(mask, votes.argmax(-1), -1)


# ------------------------------------------------------------------ posing the model
@dataclass
class Pose:
    """
    A camera: turn (`yaw`, about the model's up axis), tilt (`pitch`, positive looks down
    on it), `roll` in the picture's plane, all in degrees; `scale` pixels of the working
    picture per millimetre at the model's centre; `x`, `y` where that centre lands;
    `perspective` the model's radius over the camera's distance (0 for none).
    """
    yaw: float
    pitch: float
    roll: float
    scale: float
    x: float
    y: float
    perspective: float = 0.0

    def vector(self):
        return np.array([self.yaw, self.pitch, self.roll, self.scale, self.x, self.y, self.perspective])

    def as_dict(self, picture_scale: float = 1.0) -> dict:
        return {"yaw": round(float(self.yaw), 1), "pitch": round(float(self.pitch), 1),
                "roll": round(float(self.roll), 1), "perspective": round(float(self.perspective), 3),
                "pixels_per_mm": round(float(self.scale) / picture_scale, 4)}


def rotation(yaw, pitch, roll) -> np.ndarray:
    """World (Z up) to camera: the camera looks along +Y', the picture's x is X' and its up is Z'."""
    y, p, r = np.radians([yaw, pitch, roll])
    turn = np.array([[np.cos(y), -np.sin(y), 0], [np.sin(y), np.cos(y), 0], [0, 0, 1]])
    tilt = np.array([[1, 0, 0], [0, np.cos(p), -np.sin(p)], [0, np.sin(p), np.cos(p)]])
    spin = np.array([[np.cos(r), 0, np.sin(r)], [0, 1, 0], [-np.sin(r), 0, np.cos(r)]])
    return spin @ tilt @ turn


class Frame:
    """Where the model sits: its centre and radius, which the pose is measured about."""

    def __init__(self, vertices, area: float = 0.0):
        v = np.asarray(vertices, dtype=np.float64)
        self.area = float(area)
        low, high = v.min(axis=0), v.max(axis=0)
        self.centre = (low + high) / 2.0
        self.radius = max(float(np.linalg.norm(high - low)) / 2.0, 1e-9)
        self.height = max(float(high[2] - low[2]), 1e-9)

    def project(self, points, pose: Pose, zoom: float = 1.0):
        """(u, v, depth): pixel position in a picture `zoom` times the working one, and distance along the view."""
        c = (np.asarray(points, dtype=np.float64) - self.centre) @ rotation(pose.yaw, pose.pitch, pose.roll).T
        w = 1.0 / np.maximum(1.0 + pose.perspective * c[:, 1] / self.radius, 0.05)
        u = (pose.x + pose.scale * c[:, 0] * w) * zoom
        v = (pose.y - pose.scale * c[:, 2] * w) * zoom
        return u, v, c[:, 1]


def surface_points(vertices, faces, face_area, count: int, seed: int = 0) -> np.ndarray:
    """`count` points spread evenly (by area) over the surface, in random order."""
    rng = np.random.default_rng(seed)
    cumulative = np.cumsum(np.asarray(face_area, dtype=np.float64))
    pick = np.searchsorted(cumulative, rng.random(count) * cumulative[-1], side="right")
    pick = np.minimum(pick, len(faces) - 1)
    a, b = rng.random((2, count))
    flip = a + b > 1.0
    a[flip], b[flip] = 1.0 - a[flip], 1.0 - b[flip]
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces)[pick]
    p0 = v[f[:, 0]]
    return p0 + a[:, None] * (v[f[:, 1]] - p0) + b[:, None] * (v[f[:, 2]] - p0)


def outline(frame: Frame, points, pose: Pose, shape, zoom: float = 1.0) -> np.ndarray:
    """The model's outline in a picture of `shape` (H, W): a bool mask. `points` from surface_points."""
    return _draw(np.asarray(points - frame.centre, dtype=np.float32), frame, pose, shape, zoom)


def _draw(centred, frame: Frame, pose: Pose, shape, zoom: float) -> np.ndarray:
    """
    outline() for points already less the model's centre, in float32: the pose search draws
    the outline some six hundred times, and in float64 the projection alone was 21 ms for
    the 576,000 points of a figure 192 pixels tall, three quarters of each try.
    """
    import cv2

    h, w = shape
    c = centred @ rotation(pose.yaw, pose.pitch, pose.roll).T.astype(np.float32)
    scale = np.float32(pose.scale * zoom)
    if pose.perspective:
        near = np.float32(pose.perspective / frame.radius)
        factor = scale / np.maximum(np.float32(1.0) + near * c[:, 1], np.float32(0.05))
    else:
        factor = scale
    # +1 then -1 floors every value above -1; anything further left is off the picture anyway.
    iu = (c[:, 0] * factor + np.float32(pose.x * zoom + 1.0)).astype(np.int32) - 1
    iv = (np.float32(pose.y * zoom + 1.0) - c[:, 2] * factor).astype(np.int32) - 1
    inside = (iu >= 0) & (iu < w) & (iv >= 0) & (iv < h)
    # Points off the picture all land in one spare pixel past its end: cheaper than leaving them out.
    image = np.zeros(h * w + 1, dtype=np.uint8)
    image[np.where(inside, iv * w + iu, h * w)] = 1
    image = cv2.morphologyEx(image[:-1].reshape(h, w), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    return image.astype(bool)


def overlap(a, b) -> float:
    union = int((a | b).sum())
    return float((a & b).sum()) / union if union else 0.0


class _Level:
    """The figure's mask at one size, and enough surface points to draw the model's outline at it."""

    def __init__(self, mask, frame, points, figure_px, figure_height_px):
        import cv2

        self.zoom = min(1.0, figure_px / max(figure_height_px, 1.0))
        h, w = mask.shape
        self.shape = (max(8, round(h * self.zoom)), max(8, round(w * self.zoom)))
        self.zoom = self.shape[0] / h
        self.mask = cv2.resize(mask.astype(np.uint8), self.shape[::-1], interpolation=cv2.INTER_AREA) > 0
        # A pixel here is about this many millimetres of the model's height.
        pixel_mm = frame.height / max(figure_height_px * self.zoom, 1.0)
        self.points = points[:min(len(points), _points_for(frame, pixel_mm))]
        self.centred = np.asarray(self.points - frame.centre, dtype=np.float32)


def _points_for(frame, pixel_mm) -> int:
    return int(min(MAX_OUTLINE_POINTS, frame.area * (POINTS_PER_PIXEL / pixel_mm) ** 2))


def fit_pose(vertices, faces, face_area, mask) -> tuple:
    """
    The cameras that make the model's outline agree best with the figure's.

    Returns ([(Pose, agreement), ...] best first, the Frame, and the _Level FINAL_PX tall
    whose points draw the outline for the overlay). Agreement is measured there.

    Turns and tilts are tried on a coarse grid; the best three that are not one another
    seen again are refined (Nelder-Mead on six numbers), and the best two, if within
    NEAR_FIT of each other, once more with perspective, which a picture made by an AI
    nearly always has: the prototype measured the raccoon's outline at 0.93 without it and
    0.97 with it.

    More than one pose is returned when they agree nearly as well, because an outline
    cannot always tell them apart: a figure that is the same left and right has the same
    outline seen from the front and from behind and below. So the view opposite the best
    is always among those refined, and colour_model decides between them by colour.
    """
    frame = Frame(vertices, float(np.sum(face_area)))
    rows = np.nonzero(mask.any(axis=1))[0]
    cols = np.nonzero(mask.any(axis=0))[0]
    top, bottom, left, right = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    figure_h = float(bottom - top)
    final_pixel = frame.height / max(figure_h * min(1.0, FINAL_PX / figure_h), 1.0)
    points = surface_points(vertices, faces, face_area, _points_for(frame, final_pixel))
    levels = [_Level(mask, frame, points, px, figure_h) for px in (COARSE_PX, REFINE_PX, FINAL_PX)]
    # Hull points place and size the model for each turn: its outline's box against the figure's.
    from scipy.spatial import ConvexHull, QhullError
    try:
        hull = levels[0].points[ConvexHull(levels[0].points).vertices]
    except (QhullError, ValueError):
        hull = levels[0].points                     # flat: every point is on its own hull

    def placed(yaw, pitch, roll, perspective=0.0):
        u, v, _ = frame.project(hull, Pose(yaw, pitch, roll, 1.0, 0.0, 0.0, perspective))
        scale = figure_h / max(float(v.max() - v.min()), 1e-9)
        x = (left + right) / 2.0 - scale * (u.max() + u.min()) / 2.0
        y = (top + bottom) / 2.0 - scale * (v.max() + v.min()) / 2.0
        return Pose(yaw, pitch, roll, scale, x, y, perspective)

    def score(pose, level):
        return overlap(_draw(level.centred, frame, pose, level.shape, level.zoom), level.mask)

    tried = []
    for yaw in COARSE_YAWS:
        for pitch in COARSE_PITCHES:
            pose = placed(yaw, pitch, 0.0)
            tried.append((score(pose, levels[0]), pose))
    tried.sort(key=lambda t: -t[0])

    def refine(pose, level, with_perspective, evaluations):
        start = pose.vector() if with_perspective else pose.vector()[:6]
        steps = np.array([5.0, 4.0, 3.0, pose.scale * 0.04, figure_h * 0.02, figure_h * 0.02, 0.15])
        steps = steps[:len(start)]

        def cost(x):
            p = Pose(*x[:6], x[6] if with_perspective else pose.perspective)
            if not 0.0 <= p.perspective <= MAX_PERSPECTIVE or p.scale <= 0:
                return 1.0
            return -score(p, level)

        simplex = np.vstack([start] + [start + np.eye(len(start))[i] * steps[i] for i in range(len(start))])
        found = minimize(cost, start, method="Nelder-Mead",
                         options={"initial_simplex": simplex, "maxfev": evaluations, "xatol": 0.05, "fatol": 1e-5})
        x = found.x
        return Pose(*x[:6], x[6] if with_perspective else pose.perspective), -float(found.fun)

    def distinct(pose, chosen):
        return not any(_angle_gap(pose.yaw, s.yaw) < 25 and abs(pose.pitch - s.pitch) < 12 for s in chosen)

    starts = []
    for _, pose in tried:
        if distinct(pose, starts):
            starts.append(pose)
        if len(starts) == 3:
            break
    best = starts[0]
    opposite = placed(180.0 - best.yaw, -best.pitch, 0.0)
    if distinct(opposite, starts):
        starts.append(opposite)
    def turn(pose, level, with_perspective, evaluations):
        """Only the angles (and perspective): where and how large follow from the outline's box."""
        start = pose.vector()[[0, 1, 2, 6]] if with_perspective else pose.vector()[:3]
        steps = np.array([8.0, 6.0, 3.0, 0.15])[:len(start)]

        def cost(x):
            perspective = x[3] if with_perspective else pose.perspective
            if not 0.0 <= perspective <= MAX_PERSPECTIVE:
                return 1.0
            return -score(placed(x[0], x[1], x[2], perspective), level)

        simplex = np.vstack([start] + [start + np.eye(len(start))[i] * steps[i] for i in range(len(start))])
        found = minimize(cost, start, method="Nelder-Mead",
                         options={"initial_simplex": simplex, "maxfev": evaluations, "xatol": 0.05, "fatol": 1e-5})
        x = found.x
        return placed(x[0], x[1], x[2], x[3] if with_perspective else pose.perspective), -float(found.fun)

    # Nelder-Mead in seven numbers at once took hundreds of tries and still stopped 7 degrees
    # short on the test figure; in the three or four angles alone it settles in sixty.
    refined = sorted((turn(pose, levels[1], False, 60) for pose in starts), key=lambda r: -r[1])
    found = []
    # The best two at most: the ambiguity met in practice is front against back.
    for pose, agreement in refined[:2]:
        if agreement < refined[0][1] - NEAR_FIT:
            continue
        deeper = turn(Pose(*pose.vector()[:6], 0.25), levels[1], True, 70)
        pose = deeper[0] if deeper[1] > agreement else pose
        pose = refine(pose, levels[1], True, 70)[0]
        found.append((pose, score(pose, levels[2])))
    found.sort(key=lambda t: -t[1])
    return found, frame, levels[2]


def consistency(groups, face_colour, face_area, colours: int) -> float:
    """
    How much knowing a seen face's own model colour cuts the mistakes in guessing its
    picture colour: 1 when each model colour is one picture colour, 0 when knowing it does
    not help at all (Goodman and Kruskal's lambda, weighed by area).

    This is the second measurement of whether the picture is of this model, seen this way:
    an outline can agree with a different figure of much the same shape, colours that line
    up with the model's own cannot. Measured on the raccoon: 0.69-0.74 against its own
    picture, 0.31-0.41 against that picture flipped left to right, 0.00 against four other
    figures whose outlines agreed with it to 0.72-0.90. Raw purity (each model colour's share of its
    commonest picture colour) did not tell them apart: a picture of fewer colours scores
    high by chance.
    """
    seen = face_colour >= 0
    if not seen.any():
        return 0.0
    count = int(groups.max()) + 1
    table = np.bincount(groups[seen] * colours + face_colour[seen], np.asarray(face_area)[seen],
                        count * colours).reshape(count, colours)
    total = max(float(table.sum()), 1e-12)
    guess_blind = float(table.sum(axis=0).max()) / total
    guess_knowing = float(table.max(axis=1).sum()) / total
    return (guess_knowing - guess_blind) / max(1.0 - guess_blind, 1e-12)


# ------------------------------------------------------------------ reading colour off faces
def _can_confirm(groups, face_colour, facing, face_area) -> bool:
    """
    Whether the model's own colours can confirm a picture: at least CONFIRM_GROUPS of them
    each over 1 % of what the picture shows, none over CONFIRM_DOMINANT of it.
    """
    seen = (face_colour >= 0) & (facing >= GRAZING_COS)
    share = np.bincount(groups[seen], np.asarray(face_area)[seen], int(groups.max()) + 1)
    share = share / max(float(share.sum()), 1e-12)
    return bool((share > 0.01).sum() >= CONFIRM_GROUPS and share.max() <= CONFIRM_DOMINANT)


def read_faces(vertices, faces, face_area, frame: Frame, pose: Pose, labels, block: int = 1_000_000) -> tuple:
    """
    For each face: the picture colour where the camera sees it (-1 where it does not),
    and how squarely it faces the camera (|cosine|, 0 edge-on).

    Seen is decided by depth, not by surface normals, which a generated model does not
    always have the right way round: every face drops points into a depth buffer the size
    of the picture, and a face is seen where most of its points are within a
    little of the nearest thing there. Faces larger than a pixel drop several
    points, so a big face that is half hidden reads only its seen half. The squareness
    comes from the same projection, the face's area on the picture over its area facing
    the camera, so it needs no normals either.
    """
    h, w = labels.shape
    f = np.asarray(faces, dtype=np.int64)
    area = np.asarray(face_area, dtype=np.float64)
    u_, v_, depth = frame.project(vertices, pose)
    screen = np.stack([u_, v_, depth], axis=1)
    count = len(f)
    facing = np.empty(count, dtype=np.float32)
    sample_face, sample_pixel, sample_depth, sample_inside = [], [], [], []
    # In blocks: the corners of five million faces at once are several arrays of 360 MB.
    for start in range(0, count, block):
        index = np.arange(start, min(count, start + block))
        corner = screen[f[index]]                                   # (n, 3, 3): u, v, depth per corner
        e1, e2 = corner[:, 1, :2] - corner[:, 0, :2], corner[:, 2, :2] - corner[:, 0, :2]
        on_screen = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 2.0
        # Its area seen square-on at the scale where it is (perspective draws near faces larger).
        square = area[index] * pose.scale ** 2
        if pose.perspective:
            mid = corner[:, :, 2].mean(axis=1)
            square = square / np.maximum(1.0 + pose.perspective * mid / frame.radius, 0.05) ** 2
        facing[index] = np.clip(on_screen / np.maximum(square, 1e-12), 0.0, 1.0)

        longest = np.maximum(np.maximum(np.hypot(*e1.T), np.hypot(*e2.T)), np.hypot(*(e1 - e2).T))
        # A point a pixel apart: on a detailed model, one a face (its centre).
        steps = np.clip(np.ceil(longest), 1, 64).astype(np.int64)
        faces_here, points_here = [index], [corner.mean(axis=1)]
        for m in np.unique(steps[steps > 1]):
            which = np.nonzero(steps == m)[0]
            i, j = np.meshgrid(np.arange(m), np.arange(m), indexing="ij")
            # The centres of the m x m small triangles a face divides into, pointing up and down.
            upward, downward = i + j < m, i + j <= m - 2
            a = np.concatenate([(i[upward] + 1.0 / 3.0) / m, (i[downward] + 2.0 / 3.0) / m])
            b = np.concatenate([(j[upward] + 1.0 / 3.0) / m, (j[downward] + 2.0 / 3.0) / m])
            c = corner[which]
            pos = c[:, None, 0, :] + a[None, :, None] * (c[:, 1] - c[:, 0])[:, None, :] \
                + b[None, :, None] * (c[:, 2] - c[:, 0])[:, None, :]
            faces_here.append(index[np.repeat(which, len(a))])
            points_here.append(pos.reshape(-1, 3))
        pos = np.concatenate(points_here)
        iu, iv = np.floor(pos[:, 0]).astype(np.int64), np.floor(pos[:, 1]).astype(np.int64)
        inside = (iu >= 0) & (iu < w) & (iv >= 0) & (iv < h)
        sample_face.append(np.concatenate(faces_here))
        sample_pixel.append(np.where(inside, iv * w + iu, 0))
        sample_depth.append(pos[:, 2].astype(np.float32))
        sample_inside.append(inside)
    face_of = np.concatenate(sample_face)
    pixel = np.concatenate(sample_pixel)
    depth = np.concatenate(sample_depth)
    inside = np.concatenate(sample_inside)

    # The depth buffer is coarser than the picture where the model's points are sparse.
    per_mm2 = len(depth) / max(float(area.sum()), 1e-12)
    zoom = float(min(1.0, np.sqrt(per_mm2 / DEPTH_POINTS) / max(pose.scale, 1e-12)))
    dh, dw = max(1, int(np.ceil(h * zoom))), max(1, int(np.ceil(w * zoom)))
    du = np.minimum((pixel % w * zoom).astype(np.int64), dw - 1)
    dv = np.minimum((pixel // w * zoom).astype(np.int64), dh - 1)
    cell = dv * dw + du
    nearest = np.full(dh * dw, np.float32(1e30), dtype=np.float32)
    np.minimum.at(nearest, cell[inside], depth[inside])
    # Within one cell a sloping surface spans depth: a cell across at its slope, and more.
    slope = np.sqrt(1.0 - np.maximum(facing, GRAZING_COS) ** 2) / np.maximum(facing, GRAZING_COS)
    slack = (DEPTH_SLACK + 1.5 * slope[face_of]) / max(pose.scale * zoom, 1e-12)
    colour = labels.ravel()[pixel]
    seen = inside & (depth <= nearest[cell] + slack) & (colour >= 0)

    groups = int(labels.max()) + 1
    face_colour = np.full(count, -1, dtype=np.int64)
    if groups <= 0 or not seen.any():
        return face_colour, facing
    total = np.bincount(face_of, minlength=count)
    seen_count = np.bincount(face_of[seen], minlength=count)
    if len(face_of) == count:
        # One point a face, the usual case on a detailed model: its colour is that point's.
        face_colour[face_of[seen]] = colour[seen]
        return face_colour, facing
    half = (seen_count * 2 >= total) & (seen_count > 0)
    single = half & (total == 1)
    face_colour[face_of[seen & single[face_of]]] = colour[seen & single[face_of]]
    # Only faces of several points vote, numbered among themselves: a table of every face by
    # every colour is 640 MB at five million faces and sixteen colours.
    several = np.nonzero(half & (total > 1))[0]
    if len(several):
        number = np.full(count, -1, dtype=np.int64)
        number[several] = np.arange(len(several))
        voting = seen & (number[face_of] >= 0)
        votes = np.bincount(number[face_of[voting]] * groups + colour[voting],
                            minlength=len(several) * groups).reshape(len(several), groups)
        face_colour[several] = votes.argmax(axis=1)
    return face_colour, facing


# ------------------------------------------------------------------ painting
def neighbour_table(adjacency, count: int) -> np.ndarray:
    """Up to three neighbours of each face, -1 where an edge is open (as FC.smooth_boundaries)."""
    both = np.concatenate([adjacency, adjacency[:, ::-1]])
    both = both[np.argsort(both[:, 0], kind="stable")]
    rank = np.arange(len(both)) - np.searchsorted(both[:, 0], both[:, 0])
    keep = rank < 3
    table = np.full((count, 3), -1, dtype=np.int64)
    table[both[keep, 0], rank[keep]] = both[keep, 1]
    return table


def _majority(labels, table, where, passes: int = 2):
    """Each face in `where` takes the label most of itself and its neighbours have; a tie keeps its own."""
    labels = labels.copy()
    for _ in range(passes):
        around = np.where(table >= 0, labels[np.clip(table, 0, None)], -1)
        values = np.column_stack([labels, around])                      # (F, 4), own first
        agree = (values[:, :, None] == values[:, None, :]).sum(axis=2)
        agree[values < 0] = 0
        pick = values[np.arange(len(values)), np.argmax(agree, axis=1)]
        labels = np.where(where & (pick >= 0), pick, labels)
    return labels


def place(adjacency, border, groups, face_area, face_colour, facing, colours: int,
          fallback=None, island_area: float = 0.0) -> dict:
    """
    One picture colour for every face, by place.

    `groups` is the model's own colour of each face (any integers): faces of one colour
    that touch make a region. Seen faces facing the camera keep what the picture shows
    there (two passes of majority take the single-face speckle out); every other face takes
    its region's vote. A region the camera hardly sees takes the colour its own model colour
    was given wherever that was seen and agreed on (unless it is a speck), else its neighbour's across the longest
    shared border, else `fallback` (one picture colour per group), else the commonest.

    Returns {colour: (F,) 0..colours-1, seen_share, voted_share, inherited_share}.
    """
    count = len(groups)
    area = np.asarray(face_area, dtype=np.float64)
    total = float(area.sum()) or 1.0
    groups = np.unique(np.asarray(groups), return_inverse=True)[1].reshape(-1)
    group_count = int(groups.max()) + 1 if count else 0
    a, b = adjacency[:, 0], adjacency[:, 1]
    same = groups[a] == groups[b]
    graph = sparse.coo_matrix((np.ones(int(same.sum()), dtype=np.int8), (a[same], b[same])), shape=(count, count))
    regions, region = csgraph.connected_components(graph, directed=False)
    region_area = np.bincount(region, area, regions)

    seen = face_colour >= 0
    weight = area * np.maximum(facing, 0.05)
    votes = np.bincount(region[seen] * colours + face_colour[seen], weight[seen],
                        regions * colours).reshape(regions, colours)
    seen_area = np.bincount(region[seen], area[seen], regions)
    voted = (seen_area >= REGION_SEEN * region_area) & (seen_area > REGION_SEEN_OF_MODEL * total)
    label = np.where(voted, votes.argmax(axis=1), -1)

    # Each model colour's verdict, from all its seen parts together.
    region_group = np.zeros(regions, dtype=np.int64)
    region_group[region] = groups
    by_group = np.zeros((group_count, colours))
    np.add.at(by_group, region_group[voted], votes[voted])          # a few thousand rows at most
    group_sum = by_group.sum(axis=1)
    group_pick = by_group.argmax(axis=1)
    agrees = (group_sum > 0) & (by_group.max(axis=1) >= COLOUR_AGREES * np.maximum(group_sum, 1e-12))
    unseen = label < 0
    from_colour = unseen & agrees[region_group] & (region_area >= OWN_COLOUR_MIN * total)
    label[from_colour] = group_pick[region_group[from_colour]]

    # The rest from neighbours, the longest shared border first, a ring at a time.
    cross = region[a] != region[b]
    ra, rb, length = region[a][cross], region[b][cross], np.asarray(border, dtype=np.float64)[cross]
    for _ in range(500):
        need = label < 0
        if not need.any():
            break
        m1, m2 = need[ra] & (label[rb] >= 0), need[rb] & (label[ra] >= 0)
        to = np.concatenate([ra[m1], rb[m2]])
        if not len(to):
            break
        given = np.concatenate([label[rb[m1]], label[ra[m2]]])
        key = to.astype(np.int64) * colours + given
        keys, inverse = np.unique(key, return_inverse=True)
        sums = np.bincount(inverse, np.concatenate([length[m1], length[m2]]))
        target, value = keys // colours, keys % colours
        order = np.lexsort((-sums, target))
        first = np.r_[True, target[order][1:] != target[order][:-1]]
        label[target[order][first]] = value[order][first]
    left = label < 0
    if left.any():
        if fallback is not None:
            label[left] = np.asarray(fallback)[region_group[left]]
        else:
            commonest = int(np.argmax(np.bincount(face_colour[seen], weight[seen], colours))) if seen.any() else 0
            label[left] = commonest

    per_face = label[region]
    trusted = seen & (facing >= GRAZING_COS)
    out = np.where(trusted, face_colour, per_face)
    table = neighbour_table(adjacency, count)
    out = _majority(out, table, trusted)
    islands = 0
    if island_area > 0:
        # A patch read off the picture that its region votes against, and that is smaller
        # than `island_area`, goes back to the vote: a highlight, or a pixel or two of the
        # neighbouring colour where the pose is a pixel off at an edge. Real small details
        # that are regions of the model's own colours (the raccoon's eyes, the star on its
        # chest) vote for themselves and stay; ISLAND_PX is kept small for those that are not.
        keep = out[a] == out[b]
        graph = sparse.coo_matrix((np.ones(int(keep.sum()), dtype=np.int8), (a[keep], b[keep])), shape=(count, count))
        patches, patch = csgraph.connected_components(graph, directed=False)
        patch_area = np.bincount(patch, area, patches)
        against = np.bincount(patch, area * (per_face != out), patches)
        stray = (patch_area < island_area) & (against > 0.5 * patch_area)
        islands = int(stray.sum())
        out = np.where(stray[patch], per_face, out)
    return {"colour": out.astype(np.int64), "islands": islands,
            "seen_share": float(area[seen].sum() / total),
            "voted_share": float(region_area[voted].sum() / total),
            "inherited_share": float(region_area[unseen].sum() / total),
            "from_own_colour_share": float(region_area[from_colour].sum() / total)}


def spread(adjacency, face_colour) -> np.ndarray:
    """
    Every face the colour of the nearest seen face, counted in steps across the surface —
    for a model with no colours of its own to group it by. Faces on a piece that no seen
    face reaches stay -1.

    One breadth-first search from a node joined to every seen face; the root of each face
    is then found by pointer jumping, a few dozen vector passes rather than a walk.
    """
    count = len(face_colour)
    seeds = np.nonzero(face_colour >= 0)[0]
    if not len(seeds):
        return np.asarray(face_colour).copy()
    source = count
    rows = np.concatenate([adjacency[:, 0], adjacency[:, 1], np.full(len(seeds), source)])
    cols = np.concatenate([adjacency[:, 1], adjacency[:, 0], seeds])
    graph = sparse.csr_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)), shape=(count + 1, count + 1))
    _, parent = csgraph.breadth_first_order(graph, source, directed=True, return_predecessors=True)
    parent = parent[:count].astype(np.int64)
    parent[seeds] = seeds
    reached = parent >= 0
    pointer = np.where(reached, parent, np.arange(count))
    for _ in range(64):
        nxt = pointer[pointer]
        if np.array_equal(nxt, pointer):
            break
        pointer = nxt
    out = np.where(reached, np.asarray(face_colour)[pointer], -1)
    return out.astype(np.int64)


def _likeness_space(lab) -> np.ndarray:
    lab = np.asarray(lab, dtype=np.float64).reshape(-1, 3)
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    reach = HUE_WEIGHT * np.minimum(1.0, chroma / FULL_HUE_CHROMA) / np.maximum(chroma, 1e-9)
    return np.column_stack([lab[:, 0] / LIGHTNESS_UNIT, lab[:, 1] * reach, lab[:, 2] * reach])


def likeness(group_lab, palette_lab) -> np.ndarray:
    """
    The most alike picture colour for each model colour (CIELAB).

    A muddy model colour is the picture's clean one gone dull and darker: it keeps its hue
    and loses its chroma. So past a little chroma, how much a colour has stops counting
    and only which way it points does. By plain CIELAB distance a dull teal (L 48, chroma
    25) is nearer a mid grey than the picture's cyan (L 75, chroma 37), and that is the
    mistake this is here to avoid; here it is the cyan, while a true grey still goes to grey.
    """
    model = _likeness_space(group_lab)
    picture = _likeness_space(palette_lab)
    return np.argmin(((model[:, None, :] - picture[None, :, :]) ** 2).sum(-1), axis=1)


# ------------------------------------------------------------------ showing the fit
def overlay_png(rgb, model_outline, mask, side: int = 400) -> str:
    """
    The picture with the model's outline drawn over it, as a PNG data URL, at most `side`
    pixels on its longest side: where the figure has no model under it shaded red, where the
    model has no figure shaded blue.
    """
    import cv2

    h, w = rgb.shape[:2]
    zoom = side / max(h, w)
    size = (max(1, round(w * zoom)), max(1, round(h * zoom)))
    picture = cv2.resize(np.asarray(rgb, dtype=np.uint8), size, interpolation=cv2.INTER_AREA).astype(np.float32)
    model = cv2.resize(model_outline.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST) > 0
    figure = cv2.resize(mask.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST) > 0
    picture[figure & ~model] = picture[figure & ~model] * 0.45 + np.array([235, 40, 40]) * 0.55
    picture[model & ~figure] = picture[model & ~figure] * 0.45 + np.array([40, 110, 235]) * 0.55
    rim = cv2.morphologyEx(model.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
    halo = cv2.dilate(rim.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    picture[halo] = (20, 20, 20)
    picture[rim] = (255, 140, 0)
    ok, data = cv2.imencode(".png", np.clip(picture, 0, 255).astype(np.uint8)[:, :, ::-1])
    return "data:image/png;base64," + base64.b64encode(data.tobytes()).decode("ascii") if ok else ""


# ------------------------------------------------------------------ the whole of it
def mean_lab(face_rgb, face_area, groups) -> np.ndarray:
    """Each group's colour (CIELAB), averaged over its surface."""
    lab = CM.rgb_to_lab(np.asarray(face_rgb, dtype=np.float64))
    area = np.asarray(face_area, dtype=np.float64)
    count = int(groups.max()) + 1
    weight = np.maximum(np.bincount(groups, area, count), 1e-12)
    return np.stack([np.bincount(groups, area * lab[:, k], count) / weight for k in range(3)], axis=1)


def colour_model(vertices, faces, face_area, adjacency, border, rgb, alpha, groups=None, face_rgb=None,
                 count: int = 0) -> dict:
    """
    One picture colour for every face of the model.

    `groups` is the model's own colour of each face (any integers; None for a model with no
    colours of its own) and `face_rgb` the colour itself (for matching by likeness; may
    be None). Raises PictureNotUsable with the reason when the picture cannot be used, or
    when it cannot be fitted and the model has no colours to match by likeness instead.

    Returns {colour: (F,) indices into palette, palette: Palette, method: "place" or
    "likeness", fit, consistency (None without own colours, or too few to measure it), seen_share, pose: Pose,
    overlay: PNG data URL, notes}.
    """
    lab = lab_image(rgb)
    mask = subject_mask(rgb, alpha, lab)
    palette = picture_palette(rgb, mask, count, lab)
    if len(palette.rgb) < 2:
        raise PictureNotUsable("The picture shows only one colour, so there is nothing to place. Use a picture "
                               "with the colours you want the model to have.")
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64)
    area = np.asarray(face_area, dtype=np.float64)
    adjacency = np.asarray(adjacency, dtype=np.int64).reshape(-1, 2)
    groups = None if groups is None else np.unique(np.asarray(groups), return_inverse=True)[1].reshape(-1)
    candidates, frame, final = fit_pose(vertices, faces, area, mask)
    colours = len(palette.rgb)
    fit = candidates[0][1]
    pose, read, agree = candidates[0][0], None, None
    notes = list(palette.notes)
    near = [c for c in candidates if c[1] >= fit - NEAR_FIT_FINAL]
    # Whether the model's own colours can say anything: a figure all one grey on a dark base
    # has two, and one of them is most of what the picture shows, so its colours cannot line
    # up with the picture's five whatever the picture is (consistency 0.04 against its own).
    # Such a model is treated as one without colours: the outline alone has to be sure.
    few = False
    if fit >= MIN_FIT and groups is not None:
        read = read_faces(vertices, faces, area, frame, pose, palette.labels)
        few = not _can_confirm(groups, read[0], read[1], area)
    confirm = groups is not None and not few
    if fit >= MIN_FIT and confirm:
        # Among outlines that agree nearly as well (front and back of a figure that is the same
        # left and right), the side under which the model's own colours line up with the
        # picture's is the side the picture shows.
        tries = []
        for pose_, fit_ in near:
            seen_ = read if pose_ is pose else read_faces(vertices, faces, area, frame, pose_, palette.labels)
            trusted = np.where(seen_[1] >= GRAZING_COS, seen_[0], -1)
            tries.append((consistency(groups, trusted, area, colours), pose_, fit_, seen_))
        agree, pose, fit, read = max(tries, key=lambda t: t[0])
    elif len(near) > 1 and not confirm:
        notes.append("The figure's outline is much the same from the front and from behind, and this model's own "
                     "colours cannot tell which side the picture shows. Check that the front came out in front; if "
                     "not, paint it by hand or use a picture from a little to one side.")
    model_outline = outline(frame, final.points, pose, final.shape, final.zoom)
    out = {"palette": palette, "fit": float(fit), "pose": pose, "notes": notes, "consistency": agree,
           "overlay": overlay_png(rgb, model_outline, final.mask), "seen_share": 0.0}
    alike = None
    if groups is not None and face_rgb is not None:
        alike = likeness(mean_lab(face_rgb, area, groups), palette.lab)

    advice = "Use a picture of this very figure, whole, on a plain background, seen from the front or a little to the side."
    if fit < MIN_FIT:
        why = (f"The model and the picture are not the same shape, or not seen the same way round (their outlines "
               f"agree only {fit:.0%})")
    elif confirm and agree < MIN_CONSISTENT:
        why = (f"The model's outline agrees with the picture's ({fit:.0%}), but its own colours do not line up with "
               "the picture's: where the model has one colour, the picture shows several. It may be another figure "
               "of much the same shape, or this one flipped left to right")
        advice = ("If the picture is of this very figure, check the outline in the overlay, and flip a mirrored "
                  "picture back before trying again.")
    elif not confirm and fit < MIN_FIT_ALONE:
        unsure = ("This model's own colours are too few, or one of them covers most of it, so they cannot"
                  if few else "This model has no colours of its own, so it cannot")
        why = (f"The model's outline agrees with the picture's {fit:.0%}, and other figures of much the same shape "
               f"reach that too. {unsure} confirm the picture is of it, and Meshwright needs the outlines to agree "
               f"{MIN_FIT_ALONE:.0%} before placing colours by where they are")
        if groups is None:
            raise PictureNotUsable(f"{why}. {advice}")
    else:
        why = None
    if why is not None:
        if alike is None:
            raise PictureNotUsable(f"{why}, and this model has no colours of its own to match by likeness "
                                   f"instead. {advice}")
        out.update(method="likeness", colour=alike[groups])
        out["notes"].insert(0, f"{why}, so each of the model's colours was given the most alike colour of the "
                               f"picture, not the colour in the same place. {advice}")
        return out

    face_colour, facing = read if read is not None else read_faces(vertices, faces, area, frame, pose,
                                                                   palette.labels)
    total = float(area.sum()) or 1.0
    out["seen_share"] = float(area[face_colour >= 0].sum() / total)
    out["method"] = "place"
    if confirm:
        placed = place(adjacency, border, groups, area, face_colour, facing, colours, fallback=alike,
                       island_area=ISLAND_PX / max(pose.scale, 1e-12) ** 2)
        out["colour"] = placed["colour"]
        hidden = 1.0 - out["seen_share"]
        out["notes"].insert(0, f"Colours were placed from the picture: the model's outline agrees with the figure's "
                               f"to {fit:.0%}, and the picture shows {out['seen_share']:.0%} of its surface. The rest "
                               f"({hidden:.0%}: its back and whatever is hidden) took the colour of the part of the "
                               "model it belongs to.")
    else:
        trusted = (face_colour >= 0) & (facing >= GRAZING_COS)
        start = _majority(np.where(trusted, face_colour, -1), neighbour_table(adjacency, len(faces)), trusted)
        reached = np.where(trusted, start, -1)
        if groups is not None:
            # Few own colours still part what they part: the hidden back of a grey figure
            # takes the figure's colours, not its dark base's.
            inside = groups[adjacency[:, 0]] == groups[adjacency[:, 1]]
            reached = spread(adjacency[inside], reached)
        reached = spread(adjacency, reached)
        if (reached < 0).any():
            seen = reached >= 0
            reached[~seen] = int(np.argmax(np.bincount(reached[seen], area[seen], colours))) if seen.any() else 0
        out["colour"] = reached
        out["notes"].insert(0, f"Colours were placed from the picture: the model's outline agrees with the figure's "
                               f"to {fit:.0%}, and the picture shows {out['seen_share']:.0%} of its surface. This "
                               "model has " + ("too few colours of its own" if few else "no colours of its own")
                               + " to say which parts belong together, so what the picture does not show took the "
                               "colour of the nearest part it does. Check the back.")
    return out
