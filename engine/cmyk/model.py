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
printer, brand or layer height can differ; a later release fits them to a
calibration card printed on your own printer.
"""
from dataclasses import dataclass, replace

import numpy as np

from engine import colour_math as CM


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


PRUSA_V7 = Params()
# A share this close to the whole is the filament on its own.
PURE = 0.9999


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


def mix(parts, params: Params = PRUSA_V7) -> dict:
    """
    The colour [(hex, share), ...] prints as: {"hex", "lab", "rgb"}.

    Shares need not add up to one; they are scaled. A filament with (nearly) all
    of the share prints as itself, exactly.
    """
    parts = _parts(parts)
    for hex_, share in parts:
        if share >= PURE:
            rgb = CM.hex_to_rgb(hex_)
            return {"hex": CM.rgb_to_hex(rgb), "lab": CM.rgb_to_lab(rgb), "rgb": rgb}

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
