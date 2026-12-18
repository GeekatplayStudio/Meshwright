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

Fine ratios (`ratios="fine"`, the Full colour path). A slicer that mixes filaments
itself (Bambu Studio's mixed filaments, PrusaSlicer's ColorMix) is not held to short repeats: it either
splits each layer into sublayers in proportion, or cycles the filaments layer by
layer with the shares rounded to tenths or simpler. So a recipe there is free
shares: each filament alone, every pair with the second at 10 % to 90 % in steps of
5 %, every triple in steps of 5 % with each at least 10 %. Parts are then
[(filament, percent)], percents adding up to 100. The layer cycle such a slicer
prints with sublayers off is `cycle(parts)`; the bands export cuts the same cycle,
so the two agree.
"""
from fractions import Fraction
from functools import lru_cache
from itertools import combinations
from math import comb, floor, lcm

import numpy as np

from engine import colour_math as CM
from engine.cmyk import model as MODEL

PAIRS = ((1, 3), (1, 1), (3, 1))
# Two recipes nearer than this look like one colour; only the simpler is kept.
MERGE_DE = 3.0

RATIOS = ("layers", "fine")
# Fine shares. Bambu Studio's own texture import searches two colours 20..80 % in
# fives and three each at least 20 %; that grid has no warm greys or browns (a brown
# fur of #76645A printed as neutral grey, DE2000 9). Triples in fives down to 10 % reach
# them (C25 M40 Y35, DE 3.7): on one 5M-face textured figure (a Tripo raccoon) the median
# error fell from 7.0 to 4.7 and the surface out of reach from 55 % to 24 %. 10 % is the floor: Bambu
# rounds a share to tenths when it cycles layers, so 5 % would print as nothing, and its
# guide warns that 1 : 9 sublayers are already at the edge (0.02 mm of 0.2).
FINE_PAIR = (10, 90, 5)              # second filament's share: from, to, step (percent)
FINE_TRIPLE_STEP, FINE_TRIPLE_MIN = 5, 10
# With free shares the grid is fine enough that DE2000 1 (about one just noticeable
# difference side by side) is the right line between "the same colour" and not;
# the layer recipes' 3 would throw away most of what the finer shares are for.
FINE_MERGE_DE = 1.0
# Bambu Studio, with Mixed color sublayer off, rounds every share to the nearest
# fraction with a denominator of at most ten before it cycles the filaments layer by
# layer (ToolOrdering.cpp, snap_to_simple_fraction; read, not copied).
SNAP_DENOMINATOR = 10
# A cycle longer than this is not a recipe Meshwright makes; refused rather than drawn.
MAX_CYCLE = 60
# The longest repeat a mix may have where it is printed as whole layers in turn (layer
# bands, PrusaSlicer's ColorMix, dithered patches): ten layers of 0.12 mm is 1.2 mm, already
# past what blends at arm's length (the report's 0.2 mm rule); Bambu's own rounding is to tenths.
SHORT_CYCLE = 10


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
def _build(inks: tuple, merge_de: float, params: MODEL.Params, printed_inks: tuple | None = None) -> tuple:
    # A calibration says what each ink really prints as; the recipes are mixed from
    # those colours. Without one the inks print as entered, exactly as before.
    source = printed_inks or inks
    found = []
    for recipe in candidates(len(inks)):
        printed = MODEL.mix([(source[i], layers) for i, layers in recipe], params)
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


def build(inks, merge_de: float | None = None, params: MODEL.Params = MODEL.PRUSA_V7, printed=None,
          ratios: str = "layers", max_cycle: int = MAX_CYCLE) -> dict:
    """
    The recipes `inks` (a list of filament hex colours) can print:
    {"candidates": N, "merged": how many look-alikes were dropped,
     "recipes": [{"parts": ((filament index, layers), ...), "hex", "lab"}, ...]}.

    `printed` (one hex per ink, from a calibration) is the colour each ink really
    prints as; the predictions are mixed from those. The cache keys on it.

    `ratios="fine"` gives the free-share recipes (see the module notes): parts are
    [(filament index, percent)], and look-alikes go at FINE_MERGE_DE unless
    `merge_de` says otherwise. "layers" (the default) is unchanged.
    """
    if ratios not in RATIOS:
        raise ValueError(f"ratios must be one of {RATIOS}")
    inks = tuple(CM.rgb_to_hex(CM.hex_to_rgb(h)) for h in inks)
    if printed is not None:
        printed = tuple(CM.rgb_to_hex(CM.hex_to_rgb(h)) for h in printed)
        if len(printed) != len(inks):
            raise ValueError("A calibration must give one printed colour for each filament.")
    if ratios == "fine":
        merge = FINE_MERGE_DE if merge_de is None else float(merge_de)
        recipes, dropped = _build_fine(inks, merge, params, printed, int(max_cycle))
        count = len(fine_candidates(len(inks), int(max_cycle)))
    else:
        recipes, dropped = _build(inks, float(MERGE_DE if merge_de is None else merge_de), params, printed)
        count = candidate_count(len(inks))
    return {"candidates": count, "merged": dropped,
            "recipes": [dict(r, parts=[list(p) for p in r["parts"]], lab=list(r["lab"])) for r in recipes]}


def label(parts, codes) -> str:
    """'C1 : Y3' for one layer of cyan to three of yellow; 'K' for black alone."""
    if len(parts) == 1:
        return codes[parts[0][0]]
    return " : ".join(f"{codes[i]}{layers}" for i, layers in parts)


# ---------------------------------------------------------------- fine ratios
def _pair_shares() -> list:
    start, stop, step = FINE_PAIR
    return [(100 - b, b) for b in range(start, stop + 1, step)]


def _triple_shares() -> list:
    step, low = FINE_TRIPLE_STEP, FINE_TRIPLE_MIN
    return [(a, b, 100 - a - b) for a in range(low, 101, step) for b in range(low, 101, step)
            if 100 - a - b >= low]


def fine_candidate_count(n: int) -> int:
    return len(fine_candidates(n))


def snap(share: float, max_denominator: int = SNAP_DENOMINATOR) -> Fraction:
    """
    The fraction Bambu Studio rounds a share to before it cycles layers: of p/q with q
    from 1 to `max_denominator` (p the nearest whole number, halves rounded up), the
    one nearest the share; on a tie the smaller q. 0.35 -> 1/3, 0.15 -> 1/7, 0.7 -> 7/10.
    """
    share = float(share)
    best, error = Fraction(0), 2.0
    for q in range(1, int(max_denominator) + 1):
        p = min(max(int(floor(share * q + 0.5)), 0), q)
        off = abs(p / q - share)
        if off < error:
            best, error = Fraction(p, q), off
    return best


def cycle(parts) -> list:
    """
    The filament of each layer in one repeat when a mix is cycled layer by layer, as
    Bambu Studio does with Mixed color sublayer off: every share is snapped (`snap`)
    and the snapped shares scaled to add up to one; then on each layer every filament
    adds its share to its own counter, the one with the most prints the layer and
    loses one (deficit round-robin; on a tie the first in `parts` order). The repeat
    is as long as it takes every counter to come back to nothing.

    [(C, 70), (Y, 30)] -> 7 layers of C and 3 of Y in ten, spread out:
    [C, Y, C, C, Y, C, C, Y, C, C]. One filament -> [it].

    Bambu weighs each layer by its height and starts a mix's counters on the first
    layer that mix appears; this cycle counts equal layers from the bed, as the bands
    export cuts them. The order inside the repeat is the same.
    """
    return list(_cycle(tuple((int(ink), float(share)) for ink, share in parts)))


# A plan asks for the cycle of every fine recipe (some 1,600 with nine inks), each a
# few dozen Fraction sums: worked out once per recipe, not on every plan.
@lru_cache(maxsize=16384)
def _cycle(parts: tuple) -> tuple:
    total = sum(share for _, share in parts)
    if not parts or total <= 0:
        raise ValueError("A recipe needs at least one filament with a share.")
    snapped = [(ink, snap(share / total)) for ink, share in parts]
    snapped = [(ink, s) for ink, s in snapped if s > 0]
    if len(snapped) <= 1:
        return (snapped[0][0] if snapped else max(parts, key=lambda p: p[1])[0],)
    whole = sum(s for _, s in snapped)
    shares = [s / whole for _, s in snapped]
    period = lcm(*(s.denominator for s in shares))
    if period > MAX_CYCLE:
        raise ValueError(f"The shares {[round(p[1], 4) for p in parts]} would repeat only every {period} layers.")
    counters = [Fraction(0)] * len(shares)
    out = []
    for _ in range(period):
        counters = [c + s for c, s in zip(counters, shares)]
        chosen = 0
        for k in range(1, len(counters)):
            if counters[k] > counters[chosen]:
                chosen = k
        counters[chosen] -= 1
        out.append(snapped[chosen][0])
    return tuple(out)


def sublayers(parts) -> list:
    """
    How a layer of the mix is split with Mixed color sublayer on: [[filament,
    fraction of the layer]], by ascending filament (tool) number, because Bambu Studio
    prints the sublayers in that order, the higher number on top.
    """
    parts = [(int(ink), float(share)) for ink, share in parts]
    total = sum(share for _, share in parts) or 1.0
    return [[ink, round(share / total, 4)] for ink, share in sorted(parts)]


def fine_label(parts, codes) -> str:
    """'C70 Y30' for 70 % cyan and 30 % yellow; 'K' for black alone."""
    if len(parts) == 1:
        return codes[parts[0][0]]
    return " ".join(f"{codes[i]}{int(round(share))}" for i, share in parts)


def words(parts, names) -> str:
    """'Cyan 70 % + Yellow 30 %'; 'Cyan' alone. `names` per filament index."""
    if len(parts) == 1:
        return str(names[parts[0][0]])
    return " + ".join(f"{names[i]} {int(round(share))} %" for i, share in parts)


def _cycle_or_none(parts: tuple):
    try:
        return _cycle(parts)
    except ValueError:
        return None


@lru_cache(maxsize=16)
def _fine_candidates(n: int) -> tuple:
    out = [((i, 100),) for i in range(n)]
    for i, j in combinations(range(n), 2):
        out += [((i, a), (j, b)) for a, b in _pair_shares()]
    for i, j, k in combinations(range(n), 3):
        out += [((i, a), (j, b), (k, c)) for a, b, c in _triple_shares()]
    lengths = {r: _cycle_or_none(tuple((ink, float(p)) for ink, p in r)) for r in out}
    # A triple whose rounded shares repeat only past MAX_CYCLE layers is not made (some
    # fives do: 10/45/45 rounds to 1/10, 4/9, 4/9, an 89-layer repeat).
    kept = [r for r in out if lengths[r] is not None]
    return tuple(sorted(kept, key=lambda r: (len(r), len(lengths[r]))))


def fine_candidates(n: int, max_cycle: int = MAX_CYCLE) -> list:
    """
    Every free-share recipe for n filaments as ((filament, percent), ...), simplest
    first: fewer filaments, then a shorter layer cycle (what stripes least with
    sublayers off), then the grid's own order. Recipes whose layer cycle (sublayers
    off) would run past `max_cycle` layers (at most MAX_CYCLE) are left out: SHORT_CYCLE
    for the exports that print a mix as whole layers in turn.
    """
    found = _fine_candidates(int(n))
    if max_cycle >= MAX_CYCLE:
        return list(found)
    return [r for r in found if len(_cycle(tuple((ink, float(p)) for ink, p in r))) <= int(max_cycle)]


@lru_cache(maxsize=32)
def _build_fine(inks: tuple, merge_de: float, params: MODEL.Params, printed_inks: tuple | None = None,
                max_cycle: int = MAX_CYCLE) -> tuple:
    source = printed_inks or inks
    found = fine_candidates(len(inks), max_cycle)
    shares = np.zeros((len(found), len(inks)), dtype=np.float64)
    for row, recipe in enumerate(found):
        for ink, percent in recipe:
            shares[row, ink] = percent
    # The vectorised model: the same answer as model.mix row by row (tests hold them to
    # 1e-9) for recipes with no zero share, which these never carry.
    labs = MODEL.mix_many(np.array([CM.hex_to_rgb(h) for h in source]), shares, params)
    rgb = np.clip(np.round(CM.lab_to_rgb(labs)), 0, 255).astype(int)

    kept, dropped = [], 0
    for index in range(len(found)):
        if kept and merge_de > 0 and float(np.min(CM.delta_e2000(labs[index], labs[kept]))) < merge_de:
            dropped += 1
            continue
        kept.append(index)
    recipes = tuple({"parts": tuple(found[i]), "hex": "#%02X%02X%02X" % tuple(rgb[i]),
                     "lab": tuple(float(v) for v in labs[i])} for i in kept)
    return recipes, dropped
