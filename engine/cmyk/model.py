"""
The colour a mix of filaments prints as, when layers of each alternate on a wall.

A re-implementation, in Meshwright's own code, of the prusa-fdm-mixer model
(calibration v7) by Ondrej Bartas, Prusa Research, MIT licence:
https://github.com/prusa3d/prusa-fdm-mixer (read at commit 9db42ca). No Prusa code is
included or imported; the measurements it was fitted on are this module's test data
(tests/fixtures/prusa_fdm_mixer).

How it works:

1. Yule-Nielsen base. Each filament's colour in linear light, raised to 1/n
   (n = 3), averaged by share, raised back to n: the halftone printing formula.
2. Lightness. Printed mixes are darker than that, the more so the further apart
   the filaments' lightness: dL = -0.0477 * gap - 2.112, and a further
   -0.060 * (gap - 15) past a gap of 15.
3. Chroma. Light mixes lose more colour than dark ones: dC = 0.278 * L - 15.58.
4. Hue. Mixes in the cyan band (hue 210, +-30 degrees) come out warm; they are
   turned back by up to 10.38 degrees.
5. Weight. Every correction is scaled by w = N^N * product(shares) * 1.375, which is
   zero for a pure filament (it prints as itself) and greatest for an even mix.

The constants were fitted to Prusament and Fiberlogy PLA on a Prusa XL. Another
printer, brand or layer height can differ; engine/cmyk/calibrate.py fits them to a
calibration card printed on the person's own printer.
"""
import math
from dataclasses import dataclass, fields, replace

import numpy as np

from engine import colour_math as CM
from engine import colour_words as CW
from engine import i18n


@dataclass(frozen=True)
class Params:
    yn_n: float = 3.0
    l_slope: float = -0.0477
    l_intercept: float = -2.112
    l_knee: float = 15.0
    l_knee_slope: float = -0.06
    c_slope: float = 0.278
    c_intercept: float = -15.58
    hue_centre: float = 210.0
    hue_falloff: float = 30.0
    hue_peak: float = 10.38
    peak_strength: float = 1.375

    def with_(self, **changes) -> "Params":
        return replace(self, **changes)

    def to_dict(self) -> dict:
        return {f.name: float(getattr(self, f.name)) for f in fields(self)}

    @classmethod
    def from_dict(cls, data) -> "Params":
        """
        Params from a dict such as to_dict gives (a kept calibration, a card's JSON).
        Unknown keys are ignored and missing ones are PRUSA_V7's. A value that is not
        a finite number, or lies outside FIT_BOUNDS / FIXED_BOUNDS, is refused: a
        calibration file edited by hand must not send every prediction somewhere odd.
        """
        if not isinstance(data, dict):
            raise ValueError(i18n.t("engine.cmyk.model.unknown"))
        out = {}
        for f in fields(cls):
            if f.name not in data:
                continue
            value = data[f.name]
            try:
                value = float(value)
            except (TypeError, ValueError):
                value = math.nan
            low, high = FIT_BOUNDS.get(f.name) or FIXED_BOUNDS[f.name]
            if isinstance(data[f.name], bool) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError(i18n.t("engine.cmyk.model.out_of_range", name=f.name, value=str(data[f.name])[:20],
                                        low=CW.num(low, "g"), high=CW.num(high, "g")))
            out[f.name] = value
        return cls(**out)


PRUSA_V7 = Params()
# A share this close to the whole is the filament on its own.
PURE = 0.9999

# What a calibration may change, and how far. These are Meshwright's own limits, not
# published figures: each is several times wider than PRUSA_V7's value either way, so
# a printer that really mixes differently is reached, but a handful of mistyped tiles
# cannot drive the model into nonsense (calibrate.py also pulls every value back
# toward PRUSA_V7). PRUSA_V7 lies well inside every one (tests check it).
FIT_BOUNDS = {
    # Yule-Nielsen n. 1 is the plain average of linear light (no optical spread at
    # all); past about 8 the curve hardly changes any more.
    "yn_n": (1.0, 8.0),
    # Darkening per L* of lightness gap: from four times Prusa's darkening to a slight
    # lightening, which a translucent white over a dark ink can give.
    "l_slope": (-0.2, 0.05),
    # Darkening of every mix whatever the gap, in L*.
    "l_intercept": (-8.0, 4.0),
    # Chroma change per L* of the mix's lightness, and its offset (C* units).
    "c_slope": (-0.2, 0.8),
    "c_intercept": (-50.0, 20.0),
    # Hue turn in the cyan band, in degrees, either way.
    "hue_peak": (-30.0, 30.0),
    # How strongly every correction applies to an even mix (1.375 in v7). Above 0, so
    # the corrections never vanish or turn round; below 3, so a 1 : 3 mix is not
    # corrected harder than an even one is in v7.
    "peak_strength": (0.25, 3.0),
}
# The parameters a calibration keeps at PRUSA_V7's values (too few tiles on one card
# to fit them apart from the ones above). Only checked when read back: wide enough for
# any sane value, narrow enough that the arithmetic stays meaningful.
FIXED_BOUNDS = {
    "l_knee": (0.0, 100.0),
    "l_knee_slope": (-0.5, 0.5),
    "hue_centre": (0.0, 360.0),
    "hue_falloff": (1.0, 180.0),
}


@dataclass(frozen=True)
class Fitted:
    """
    A calibration as the palette and the plan use it: the model's parameters and the
    colour each ink really prints as (in the inks' order). Hashable, so the palette's
    cache can key on it.
    """
    params: Params
    printed: tuple


def _parts(parts):
    """[(hex, share)] checked and scaled to add up to one."""
    parts = [(str(hex_), float(share)) for hex_, share in parts]
    if not parts:
        raise ValueError("A mix needs at least one filament.")
    for hex_, share in parts:
        if not np.isfinite(share) or share < 0:
            raise ValueError(f"The share of {hex_} in a mix cannot be {share:g}.")
    total = sum(share for _, share in parts)
    if total <= 0:
        raise ValueError("The shares in a mix add up to nothing.")
    return [(hex_, share / total) for hex_, share in parts]


def yule_nielsen(parts, n: float = 3.0) -> np.ndarray:
    """The plain halftone average of [(hex, share)] as 0-255 sRGB floats."""
    rgb = np.array([CM.hex_to_rgb(h) for h, _ in parts])
    share = np.array([s for _, s in parts])[:, None]
    mixed = (CM.srgb_to_linear(rgb) ** (1.0 / n) * share).sum(axis=0)
    return CM.linear_to_srgb(np.maximum(mixed, 0.0) ** n)


def mix(parts, params: Params = PRUSA_V7, exact: bool = False) -> dict:
    """
    The colour [(hex, share), ...] prints as: {"hex", "lab", "rgb"}.

    Shares need not add up to one; they are scaled. A filament with (nearly) all
    of the share prints as itself, exactly.

    `exact` skips reading the halftone base back through its rounded hex. The
    published model rounds there, so predictions keep doing it; a fit must not, since
    rounding makes the answer jump in steps the optimiser cannot follow.
    """
    parts = _parts(parts)
    for hex_, share in parts:
        if share >= PURE:
            rgb = CM.hex_to_rgb(hex_)
            return {"hex": CM.rgb_to_hex(rgb), "lab": CM.rgb_to_lab(rgb), "rgb": rgb}

    if exact:
        base = CM.rgb_to_lab(yule_nielsen(parts, params.yn_n))
    else:
        # The base is read back through its rounded hex, as the published model does.
        base = CM.hex_to_lab(CM.rgb_to_hex(yule_nielsen(parts, params.yn_n)))
    lightness = [float(CM.hex_to_lab(h)[0]) for h, _ in parts]
    gap = max(lightness) - min(lightness)

    count = len(parts)
    w = min(1.0, max(0.0, count ** count * float(np.prod([s for _, s in parts])))) * params.peak_strength

    dl = params.l_slope * gap + params.l_intercept
    if gap > params.l_knee:
        dl += params.l_knee_slope * (gap - params.l_knee)
    light = float(base[0]) + dl * w

    a, b = float(base[1]), float(base[2])
    c = float(np.hypot(a, b))
    if c >= 0.01:
        scale = max(0.0, c + (params.c_slope * light + params.c_intercept) * w) / c
        a, b = a * scale, b * scale

    c = float(np.hypot(a, b))
    if c >= 1.0:
        hue = float(np.degrees(np.arctan2(b, a)) % 360.0)
        off = abs(hue - params.hue_centre)
        if off < params.hue_falloff:
            hue = np.radians((hue + params.hue_peak * (1 - off / params.hue_falloff) * w) % 360.0)
            a, b = c * float(np.cos(hue)), c * float(np.sin(hue))

    lab = np.array([light, a, b])
    hex_ = CM.lab_to_hex(lab)
    return {"hex": hex_, "lab": lab, "rgb": CM.hex_to_rgb(hex_)}


def mix_many(ink_rgb, shares, params: Params = PRUSA_V7, exact: bool = False) -> np.ndarray:
    """
    The CIELAB colour of many recipes over the same inks at once: what `mix` gives,
    row by row, for fitting a calibration (hundreds of model runs a second) without a
    Python loop per tile.

    `ink_rgb` is (n, 3) 0-255 sRGB, `shares` (R, n) with zero for an ink not in that
    recipe. Unlike `mix`, an ink with a zero share is not counted as part of the
    recipe (`mix` counts it in the weight and the lightness gap); palette and card
    recipes never carry a zero share, so for them the two agree (tests hold them to
    it, in both rounding modes).
    """
    rgb = np.asarray(ink_rgb, dtype=np.float64).reshape(-1, 3)
    shares = np.atleast_2d(np.asarray(shares, dtype=np.float64))
    if shares.shape[1] != len(rgb):
        raise ValueError("There must be one share for each filament in every mix.")
    if not np.isfinite(shares).all() or (shares < 0).any():
        raise ValueError("The shares in a mix must be numbers of zero or more.")
    total = shares.sum(axis=1, keepdims=True)
    if (total <= 0).any():
        raise ValueError("The shares in a mix add up to nothing.")
    s = shares / total
    present = s > 0

    ink_lab = CM.rgb_to_lab(rgb)
    n = params.yn_n
    mixed = (s[:, :, None] * (CM.srgb_to_linear(rgb) ** (1.0 / n))[None]).sum(axis=1)
    base_rgb = CM.linear_to_srgb(np.maximum(mixed, 0.0) ** n)
    if not exact:
        base_rgb = np.clip(np.round(base_rgb), 0, 255)
    base = CM.rgb_to_lab(base_rgb)

    lightness = np.broadcast_to(ink_lab[:, 0], s.shape)
    gap = np.where(present, lightness, -np.inf).max(axis=1) - np.where(present, lightness, np.inf).min(axis=1)
    count = present.sum(axis=1).astype(np.float64)
    product = np.where(present, s, 1.0).prod(axis=1)
    w = np.clip(count ** count * product, 0.0, 1.0) * params.peak_strength

    dl = params.l_slope * gap + params.l_intercept
    dl = dl + np.where(gap > params.l_knee, params.l_knee_slope * (gap - params.l_knee), 0.0)
    light = base[:, 0] + dl * w

    a, b = base[:, 1], base[:, 2]
    c = np.hypot(a, b)
    safe = np.where(c >= 0.01, c, 1.0)
    scale = np.where(c >= 0.01, np.maximum(0.0, c + (params.c_slope * light + params.c_intercept) * w) / safe, 1.0)
    a, b = a * scale, b * scale

    c = np.hypot(a, b)
    hue = np.degrees(np.arctan2(b, a)) % 360.0
    off = np.abs(hue - params.hue_centre)
    turn = (c >= 1.0) & (off < params.hue_falloff)
    turned = np.radians((hue + params.hue_peak * (1 - off / params.hue_falloff) * w) % 360.0)
    a = np.where(turn, c * np.cos(turned), a)
    b = np.where(turn, c * np.sin(turned), b)

    lab = np.stack([light, a, b], axis=-1)
    pure = (s >= PURE).any(axis=1)
    if pure.any():
        lab[pure] = ink_lab[np.argmax(s[pure] >= PURE, axis=1)]
    return lab
