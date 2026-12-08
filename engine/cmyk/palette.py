"""
Every colour a set of filaments can print by alternating layers on a wall.

A recipe is a short repeating stack of layers: one filament on its own, two in
1:3, 1:1 or 3:1, or three in 1:1:1. Those are the ratios that print cleanly; a
ratio like 3:7 needs a ten-layer repeat, tall enough to see as stripes. With n
filaments that is

    N = n + 3 * C(n, 2) + C(n, 3)

recipes: 26 from four filaments, 45 from five, 105 from seven. Recipes that come out
looking the same (within DE2000 3) are dropped, keeping the one with fewer
filaments and fewer layers to the repeat, since it prints faster and stripes less.
"""
from functools import lru_cache
from itertools import combinations
from math import comb

import numpy as np

from engine import colour_math as CM
from engine.cmyk import model as MODEL

PAIRS = ((1, 3), (1, 1), (3, 1))
# Two recipes nearer than this look like one colour; only the simpler is kept.
MERGE_DE = 3.0


def candidate_count(n: int) -> int:
    return n + 3 * comb(n, 2) + comb(n, 3)


def candidates(n: int) -> list:
    """Every recipe for n filaments as ((filament, layers), ...), simplest first."""
    out = [((i, 1),) for i in range(n)]
    for i, j in combinations(range(n), 2):
        out += [((i, a), (j, b)) for a, b in PAIRS]
    out += [((i, 1), (j, 1), (k, 1)) for i, j, k in combinations(range(n), 3)]
    # Fewer filaments first, then a shorter repeat; ties keep their order.
    return sorted(out, key=lambda r: (len(r), sum(layers for _, layers in r)))


@lru_cache(maxsize=32)
def _build(inks: tuple, merge_de: float, params: MODEL.Params) -> tuple:
    found = []
    for recipe in candidates(len(inks)):
        printed = MODEL.mix([(inks[i], layers) for i, layers in recipe], params)
        found.append((recipe, printed["hex"], printed["lab"]))
    labs = np.array([lab for _, _, lab in found])

    kept, dropped = [], 0
    for index, (recipe, hex_, lab) in enumerate(found):
        if kept and merge_de > 0 and float(np.min(CM.delta_e2000(lab, labs[kept]))) < merge_de:
            dropped += 1
            continue
        kept.append(index)
    recipes = tuple({"parts": tuple(found[i][0]), "hex": found[i][1], "lab": tuple(float(v) for v in found[i][2])}
                    for i in kept)
    return recipes, dropped


def build(inks, merge_de: float = MERGE_DE, params: MODEL.Params = MODEL.PRUSA_V7) -> dict:
    """
    The recipes `inks` (a list of filament hex colours) can print:
    {"candidates": N, "merged": how many look-alikes were dropped,
     "recipes": [{"parts": ((filament index, layers), ...), "hex", "lab"}, ...]}.
    """
    inks = tuple(CM.rgb_to_hex(CM.hex_to_rgb(h)) for h in inks)
    recipes, dropped = _build(inks, float(merge_de), params)
    return {"candidates": candidate_count(len(inks)), "merged": dropped,
            "recipes": [dict(r, parts=[list(p) for p in r["parts"]], lab=list(r["lab"])) for r in recipes]}


def label(parts, codes) -> str:
    """'C1 : Y3' for one layer of cyan to three of yellow; 'K' for black alone."""
    if len(parts) == 1:
        return codes[parts[0][0]]
    return " : ".join(f"{codes[i]}{layers}" for i, layers in parts)
