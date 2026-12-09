"""
How a model's colours would print if they were mixed from a few filaments.

Given the filaments loaded (the inks) and the colours wanted, this finds the
recipe for each colour, the colour that recipe really prints as, and how far that
is from the colour asked for. It changes nothing; the preview and the mixed export
(engine/cmyk/export.py) both ask it, so what is shown is what is written.

Fewer swaps (PRD technique T6, black replacement). The nearest recipe is not always
the one to print: a three-ink mix that lands 0.4 DE2000 nearer than a two-ink one
costs a tool change on every layer of its repeat for a difference nobody can see.
So among the recipes within T6_TOLERANCE of the nearest, the one with the fewest
inks wins; then one that uses the black filament (grey-component replacement: a
dark made with K rather than C + M + Y is truer and cheaper); then the nearest.
"""
import numpy as np

from engine import colour_math as CM
from engine import filament_colours as FC
from engine.cmyk import gamut as GAMUT
from engine.cmyk import palette as PALETTE

# Two filaments are the fewest that mix; nine is the biggest tool changer planned for.
MIN_INKS, MAX_INKS = 2, 9
# T6: a recipe this much further off (DE2000) than the nearest may still be taken
# for fewer inks or for using the black. The roadmap's figure: DE2000 1 is commonly
# taken as a just-noticeable difference side by side, and it is far below what layer
# stripes and filament batches already move a printed colour.
T6_TOLERANCE = 1.0
# With no ink lettered K, the darkest counts as the black only below this lightness
# (CIE L*, 0 black to 100 white). The roadmap's figure: a forest green or a mid blue
# sits above it, and putting one of those in place of C + M + Y would change the hue.
BLACK_L = 35.0
# T6 swaps one recipe for another only when the two print as neighbours: no further
# apart than this (DE2000 between the two printed colours). Recipes in the palette are
# never closer than palette.MERGE_DE (3); 10 is still the same colour family, where 25
# is white for green or grey for violet.
T6_SAME_LOOK = 10.0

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


def black_ink(inks) -> int | None:
    """
    Which of `inks` is the black (its index), or None: the one lettered K, else the
    darkest when it is darker than BLACK_L. A forest green or a mid blue is dark, but
    not a black to put in place of C + M + Y.
    """
    inks = list(inks)
    for index, ink in enumerate(inks):
        if str(ink.get("code", "")).upper() == "K":
            return index
    if not inks:
        return None
    lightness = [float(CM.hex_to_lab(i["hex"])[0]) for i in inks]
    darkest = int(np.argmin(lightness))
    return darkest if lightness[darkest] < BLACK_L else None


def _choose(de, recipes, black, limit: float = GAMUT.OUT_OF_GAMUT) -> np.ndarray:
    """
    T6: for each row of `de` (target x recipe DE2000), the recipe with the fewest inks
    among those within T6_TOLERANCE of the nearest; then one with the black ink in it;
    then the nearest of those.

    Two things a simpler recipe may not do. It may not take a colour that can be matched
    (within `limit`) out of reach: the person would be told it cannot be printed when it
    can. And it may not look like another colour altogether than the nearest recipe
    (T6_SAME_LOOK): far from the target, "one DE further off" says nothing about hue,
    and a pale green would print white because white is one filament.
    """
    nearest = de.min(axis=1, keepdims=True)
    near = de <= nearest + T6_TOLERANCE
    near &= (de <= limit) | (nearest > limit)
    labs = np.array([r["lab"] for r in recipes], dtype=np.float64)
    near &= GAMUT.distances(labs, labs)[de.argmin(axis=1)] <= T6_SAME_LOOK
    inks = np.array([len(r["parts"]) for r in recipes], dtype=np.float64)
    no_black = np.array([0.0 if black is not None and any(i == black for i, _ in r["parts"]) else 1.0
                         for r in recipes])
    # One number orders all three: a DE2000 between real colours stays far below 1000.
    score = inks[None, :] * 1e7 + no_black[None, :] * 1e4 + de
    return np.argmin(np.where(near, score, np.inf), axis=1)


def plan(colours, inks=None, shares=None, limit: float = GAMUT.OUT_OF_GAMUT, fewer_swaps: bool = True) -> dict:
    """
    For each colour in `colours` (hex), the recipe from `inks` that comes closest.

    `inks` is a list of hex colours or {hex, name, code}; None loads cyan, magenta,
    yellow, white and black. `shares` (one per colour, optional) is how much of the
    model each colour covers, used to say how much of it cannot be matched.
    `fewer_swaps` (T6, on by default) takes a simpler recipe, or one with black,
    over one at most T6_TOLERANCE nearer; off, the nearest recipe always wins.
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
    targets = [CM.hex_to_lab(c) for c in asked]
    if fewer_swaps and asked:
        table = GAMUT.distances(targets, [r["lab"] for r in recipes])
        best = _choose(table, recipes, black_ink(inks), limit)
        de = table[np.arange(len(asked)), best]
    else:
        best, de = GAMUT.nearest(targets, [r["lab"] for r in recipes])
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
            "palette": recipes, "colours": out, "limit": limit, "fewer_swaps": bool(fewer_swaps),
            "out_of_gamut": sum(1 for c in out if c["out_of_gamut"]),
            "out_of_gamut_share": round(missed, 4) if shares is not None else None,
            "worst": round(max((c["delta_e"] for c in out), default=0.0), 1)}
