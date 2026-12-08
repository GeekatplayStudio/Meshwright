"""
How a model's colours would print if they were mixed from a few filaments.

Given the filaments loaded (the inks) and the colours wanted, this finds the
recipe for each colour, the colour that recipe really prints as, and how far that
is from the colour asked for. It changes nothing: in this release mixing is a
preview, and an export still prints each colour as its own filament.
"""
import numpy as np

from engine import colour_math as CM
from engine import filament_colours as FC
from engine.cmyk import gamut as GAMUT
from engine.cmyk import palette as PALETTE

# Two filaments are the fewest that mix; nine is the biggest tool changer planned for.
MIN_INKS, MAX_INKS = 2, 9

# Cyan, magenta, yellow, white and black, the five a seven-tool printer such as the
# Bambu Lab H2C or P3C holds for colour (the other two go to support and a spare).
# The colours are Fiberlogy Easy PLA and Prusament Jet Black as measured by Prusa
# Research, the filaments the mixing model was fitted on.
DEFAULT_INKS = (
    {"hex": "#009BC3", "name": "Cyan", "code": "C"},
    {"hex": "#C9378C", "name": "Magenta", "code": "M"},
    {"hex": "#F6B921", "name": "Yellow", "code": "Y"},
    {"hex": "#E4E4E5", "name": "White", "code": "W"},
    {"hex": "#252E2E", "name": "Black", "code": "K"},
)


def _inks(inks) -> list:
    """The inks as [{hex, name, code}], each code short and different from the others."""
    if inks is None:
        return [dict(i) for i in DEFAULT_INKS]
    inks = list(inks)
    if not MIN_INKS <= len(inks) <= MAX_INKS:
        raise ValueError(f"Mixing needs between {MIN_INKS} and {MAX_INKS} filaments; {len(inks)} were given.")
    out, used = [], set()
    for number, ink in enumerate(inks, start=1):
        ink = {"hex": ink} if isinstance(ink, str) else dict(ink or {})
        rgb = CM.hex_to_rgb(ink.get("hex", ""))
        name = str(ink.get("name") or FC.name_of(rgb.astype(np.uint8))).strip()[:40]
        code = "".join(ch for ch in str(ink.get("code") or "") if ch.isalnum())[:3].upper()
        if not code:
            # The first letter of the colour's own word: "light blue" is B.
            code = (name.split()[-1][:1] if name else "").upper() or "T"
        if code in used:
            code = next(f"{code}{n}" for n in range(2, 99) if f"{code}{n}" not in used)
        used.add(code)
        out.append({"hex": CM.rgb_to_hex(rgb), "name": name, "code": code})
    return out


def plan(colours, inks=None, shares=None, limit: float = GAMUT.OUT_OF_GAMUT) -> dict:
    """
    For each colour in `colours` (hex), the recipe from `inks` that comes closest.

    `inks` is a list of hex colours or {hex, name, code}; None loads cyan, magenta,
    yellow, white and black. `shares` (one per colour, optional) is how much of the
    model each colour covers, used to say how much of it cannot be matched.
    """
    inks = _inks(inks)
    codes = [i["code"] for i in inks]
    built = PALETTE.build([i["hex"] for i in inks])
    recipes = built["recipes"]
    for r in recipes:
        r["label"] = PALETTE.label(r["parts"], codes)
        r["layers"] = sum(layers for _, layers in r["parts"])
        r["lab"] = [round(v, 2) for v in r["lab"]]

    asked = [CM.rgb_to_hex(CM.hex_to_rgb(c)) for c in colours]
    if shares is not None and len(shares) != len(asked):
        raise ValueError("There must be one share for each colour.")
    best, de = GAMUT.nearest([CM.hex_to_lab(c) for c in asked], [r["lab"] for r in recipes])
    out, missed = [], 0.0
    for index, colour in enumerate(asked):
        recipe = recipes[int(best[index])]
        off = float(de[index])
        share = float(shares[index]) if shares is not None else None
        far = off > limit
        if far and share is not None:
            missed += share
        out.append({"asked": colour, "recipe": int(best[index]), "label": recipe["label"],
                    "parts": recipe["parts"], "hex": recipe["hex"], "delta_e": round(off, 1),
                    "out_of_gamut": far, "share": share})
    return {"inks": inks, "candidates": built["candidates"], "merged": built["merged"],
            "palette": recipes, "colours": out, "limit": limit,
            "out_of_gamut": sum(1 for c in out if c["out_of_gamut"]),
            "out_of_gamut_share": round(missed, 4) if shares is not None else None,
            "worst": round(max((c["delta_e"] for c in out), default=0.0), 1)}
