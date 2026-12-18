"""
Full colour: the model's own colours, grouped into up to 64, each printed as a mix of
the colour filaments (cyan, magenta, yellow, white and black on most printers).

This is not Reduce colours followed by mixing. Reduce asks "which few filaments?" and
answers with the model's own average shades; mixing those few afterwards can only
print those few. Here the question is "which colours does this model really show?",
and each answer is printed by mixing, so a textured model keeps its gradients as
dozens of mixes instead of collapsing into four flat filaments.

How:

1. Every face's colour (texture or vertex colours, read the way Reduce reads them)
   is binned five bits a channel, and the bins are grouped by k-means in CIELAB,
   weighted by area. CIELAB because DE2000, the measure every badge in the panel uses,
   is defined there; area because a colour covering half the model matters more than
   one on a few triangles.
2. How many groups: given, or with Auto the smallest number up to FULL_MAX whose
   99th-percentile DE2000 radius (how far all but the rarest 1 % of the surface lies
   from its group's colour) is at most AUTO_DE. Bambu Studio's texture import asks the
   same question with 25; it makes filaments, where a group costs a spool, and here a
   group costs nothing but a mix, so the line is drawn much tighter.
3. Each group's colour is given the nearest free-share recipe (plan.plan with
   ratios="fine", T6 included, the calibration when one applies). Groups that end on
   the same recipe print identically, so they are joined into one.

The radius is measured on the faces' own colours (each distinct colour weighted by
its area), not on the bins: a bin is up to eight levels a channel wide, and measuring
on bin averages would quietly hide that spread.
"""
import numpy as np

from engine import colour_math as CM
from engine import filament_colours as FC
from engine.cmyk import gamut as GAMUT
from engine.cmyk import plan as MIX

# The most colours a full-colour paint has: Bambu Studio's mixed filaments
# (Model.hpp MAX_MIXED_FILAMENT_COUNT) and the panel's largest choice.
FULL_MAX = 64
CHOICES = (16, 32, 64)
# Auto: all but the rarest 1 % of the surface within this DE2000 of its group's colour.
# The contract's figure. DE 8 is "clearly a related shade" side by side, which a
# printed mix (itself within GAMUT.OUT_OF_GAMUT = 6 of the colour asked for at best,
# and within DE 2-3 of its prediction at best) cannot resolve much below anyway.
AUTO_DE = 8.0
PERCENTILE = 99.0
# Past this many faces nothing could be written anyway (bands.MAX_FACES_OUT, and the
# 3MF text a slicer can still open): refused before any work, with what to do.
MAX_FACES = 6_000_000
KMEANS_ROUNDS = 30
# Rescue. Auto's aim leaves out the rarest 1 % of the surface, and on a textured figure
# that 1 % is where the small accents are: on a Tripo raccoon, thin dark red lines went
# to the pink group (DE2000 23) and a teal patch to navy (22). A colour this far
# (DE2000 12, past "a clearly related shade" at AUTO_DE) from every group, whose own
# colours together cover at least RESCUE_SHARE of the surface, gets a group of its own
# while the slicer has room for its mix (FULL_MAX). RESCUE_SHARE, a hundredth of a
# percent, is about 2 mm square on an 80 mm figure: the size of an eye highlight, and
# above Make full colour's speck tidying (0.8 mm square), which would repaint it anyway.
RESCUE_DE = 12.0
RESCUE_SHARE = 0.0001
# Distances are worked this many colours at a time (about 30 MB at 64 groups).
CHUNK = 120_000


class FullColourError(ValueError):
    """Full colour cannot be made as asked; the message says what to change."""


# ---------------------------------------------------------------- the model's colours
class Colours:
    """
    The faces' colours, as (a) every distinct colour with its area and CIELAB, and
    (b) bins of five bits a channel, which the grouping works on. `face_colour[f]` is
    the distinct colour of face f; `colour_bin[u]` the bin of distinct colour u.
    """

    def __init__(self, face_rgb, face_area):
        rgb = np.asarray(face_rgb, dtype=np.uint8).reshape(-1, 3)
        area = np.asarray(face_area, dtype=np.float64).reshape(-1)
        if len(area) != len(rgb):
            raise FullColourError("There must be one colour for every face. Open the model again, then try again.")
        area = np.where(area > 0, area, 1e-12)
        packed = (rgb[:, 0].astype(np.int64) << 16) | (rgb[:, 1].astype(np.int64) << 8) | rgb[:, 2]
        unique, self.face_colour = np.unique(packed, return_inverse=True)
        self.face_colour = self.face_colour.reshape(-1)
        self.rgb = np.column_stack([(unique >> 16) & 255, (unique >> 8) & 255, unique & 255]).astype(np.float64)
        self.lab = CM.rgb_to_lab(self.rgb)
        self.weight = np.bincount(self.face_colour, weights=area, minlength=len(unique))
        key = ((self.rgb[:, 0].astype(np.int64) >> 3) << 10) | ((self.rgb[:, 1].astype(np.int64) >> 3) << 5) \
            | (self.rgb[:, 2].astype(np.int64) >> 3)
        _, self.colour_bin = np.unique(key, return_inverse=True)
        self.colour_bin = self.colour_bin.reshape(-1)
        self.bin_weight = np.bincount(self.colour_bin, weights=self.weight)
        self.bin_lab = np.column_stack([np.bincount(self.colour_bin, weights=self.lab[:, c] * self.weight)
                                        for c in range(3)]) / self.bin_weight[:, None]

    @property
    def bins(self) -> int:
        return len(self.bin_weight)


def _nearest(points, centres) -> np.ndarray:
    """The nearest centre (squared CIELAB distance) of every point, a block at a time."""
    centres = np.asarray(centres, dtype=np.float64)
    norms = (centres ** 2).sum(axis=1)
    out = np.empty(len(points), dtype=np.int64)
    for start in range(0, len(points), CHUNK):
        block = points[start:start + CHUNK]
        out[start:start + CHUNK] = np.argmin(norms[None, :] - 2.0 * block @ centres.T, axis=1)
    return out


def kmeans(points, weights, k: int, rounds: int = KMEANS_ROUNDS) -> np.ndarray:
    """
    k centres of weighted points by k-means, started the way filament_colours starts
    its own: the heaviest point, then each time the point whose squared distance to the
    nearest centre times its weight is largest. No dice, so the same model always
    groups the same way.
    """
    points = np.asarray(points, dtype=np.float64)
    weights = np.asarray(weights, dtype=np.float64)
    k = int(min(k, len(points)))
    chosen = [int(np.argmax(weights))]
    gap = ((points - points[chosen[0]]) ** 2).sum(axis=1)
    while len(chosen) < k:
        nxt = int(np.argmax(gap * weights))
        if gap[nxt] <= 0:
            break                                   # fewer different points than k
        chosen.append(nxt)
        gap = np.minimum(gap, ((points - points[nxt]) ** 2).sum(axis=1))
    centres = points[chosen].copy()
    label = None
    for _ in range(int(rounds)):
        new = _nearest(points, centres)
        if label is not None and np.array_equal(new, label):
            break
        label = new
        total = np.bincount(label, weights=weights, minlength=len(centres))
        sums = np.column_stack([np.bincount(label, weights=points[:, c] * weights, minlength=len(centres))
                                for c in range(3)])
        filled = total > 0
        # A centre that lost every point keeps where it was; the next round may refill it.
        centres[filled] = sums[filled] / total[filled, None]
    return centres


def _weighted_percentile(values, weights, percentile: float) -> float:
    if not len(values):
        return 0.0
    order = np.argsort(values, kind="stable")
    cumulative = np.cumsum(weights[order])
    at = np.searchsorted(cumulative, cumulative[-1] * percentile / 100.0)
    return float(values[order][min(at, len(order) - 1)])


def _grouping(colours: Colours, k: int) -> tuple:
    """
    (centres, distinct colour -> group, radius) for k groups. On the bins, which keeps
    a textured model's million colours fast; but when there are fewer bins than groups
    asked (a narrow gradient: skin, sky, a grey ramp), on the distinct colours, of
    which there are then at most 512 a bin, so a gradient can still have its 64.
    """
    if k > colours.bins:
        centres = kmeans(colours.lab, colours.weight, k)
    else:
        centres = kmeans(colours.bin_lab, colours.bin_weight, k)
    group = _nearest(colours.lab, centres)
    de = CM.delta_e2000(colours.lab, centres[group])
    return centres, group, _weighted_percentile(de, colours.weight, PERCENTILE)


def group(colours: Colours, count: int = 0) -> dict:
    """
    The model's colours in up to `count` groups (0 = Auto, see the module notes):
    {centres (k, 3) CIELAB, group of each distinct colour, radius (DE2000, 99th
    percentile), count k, auto, reached (Auto found a k within AUTO_DE)}.
    """
    count = int(count)
    most = int(min(FULL_MAX, len(colours.weight)))
    if count:
        k = int(min(count, most))
        centres, member, radius = _grouping(colours, k)
        return {"centres": centres, "group": member, "radius": radius, "count": len(centres),
                "auto": False, "reached": radius <= AUTO_DE}
    # Auto: the radius falls as k grows (not strictly, k-means being what it is), so a
    # halving search finds the smallest k that meets AUTO_DE in a handful of runs
    # rather than sixty-four. Whatever k it lands on meets AUTO_DE; with a radius that
    # wobbles, a smaller one might too, which costs a few colours, never accuracy.
    tried = {}

    def run(k):
        if k not in tried:
            tried[k] = _grouping(colours, k)
        return tried[k]

    if run(most)[2] > AUTO_DE:
        centres, member, radius = run(most)
        return {"centres": centres, "group": member, "radius": radius, "count": len(centres),
                "auto": True, "reached": False}
    low, high = 1, most
    while low < high:
        middle = (low + high) // 2
        if run(middle)[2] <= AUTO_DE:
            high = middle
        else:
            low = middle + 1
    centres, member, radius = run(high)
    return {"centres": centres, "group": member, "radius": radius, "count": len(centres),
            "auto": True, "reached": True}


def rescue(colours: Colours, centres, room: int) -> tuple:
    """
    Up to `room` more centres for colours that stand apart from every group (see
    RESCUE_DE): each time the heaviest bin of such colours, with every such bin within
    half RESCUE_DE of it, while those cover RESCUE_SHARE of the surface. Worked on the
    five-bit bins (at most 32,768, however big the model), each bin's DE2000 to its
    nearest centre kept and lowered only where a new centre comes nearer; the faces'
    own colours are given their groups once, at the end.
    Returns (centres, distinct colour -> group, how many were added).
    """
    centres = np.asarray(centres, dtype=np.float64)
    total = float(colours.weight.sum()) or 1.0
    bins, weight = colours.bin_lab, colours.bin_weight
    gap = CM.delta_e2000(bins, centres[_nearest(bins, centres)])
    added = 0
    while added < int(room):
        lost = np.flatnonzero(gap > RESCUE_DE)
        if weight[lost].sum() < RESCUE_SHARE * total:
            break
        seed = bins[lost[np.argmax(weight[lost])]]
        near = lost[CM.delta_e2000(bins[lost], seed[None, :]) <= RESCUE_DE / 2.0]
        w = weight[near]
        if w.sum() < RESCUE_SHARE * total:
            break                                   # what is left is scattered, no colour of its own
        new = (bins[near] * w[:, None]).sum(axis=0) / w.sum()
        centres = np.vstack([centres, new])
        gap = np.minimum(gap, CM.delta_e2000(bins, new[None, :]))
        added += 1
    return centres, _nearest(colours.lab, centres), added


# ---------------------------------------------------------------- the mixes
def recipe(colour: dict, asked_hex: str) -> dict:
    """A palette entry's `recipe` from one colour of plan.plan(ratios="fine")."""
    return {"parts": [list(p) for p in colour["parts"]], "label": colour["label"], "words": colour["words"],
            "printed_hex": colour["hex"], "cycle_hex": colour["cycle_hex"], "delta_e": colour["delta_e"],
            "out_of_gamut": bool(colour["out_of_gamut"]), "sublayers": colour["sublayers"],
            "pattern": colour["pattern"], "asked": asked_hex}


def recipes_for(hexes, inks, shares=None, model=None, max_cycle=None) -> tuple:
    """(plan answer, [recipe per colour]) for asked colours `hexes` from `inks`; `max_cycle`
    keeps to mixes that repeat within that many layers (palette.SHORT_CYCLE for the exports
    that print whole layers in turn)."""
    from engine.cmyk import palette as PALETTE
    found = MIX.plan(list(hexes), inks, shares=shares, model=model, ratios="fine",
                     max_cycle=PALETTE.MAX_CYCLE if max_cycle is None else int(max_cycle))
    # Each colour here is its own palette entry already, so there is no cap on new mixes.
    # Only the colours given are kept apart from each other: a caller re-planning some of a
    # paint's colours (one changed by hand, or the long cycles for layer bands) may still
    # land one on a mix another, kept colour prints with.
    MIX.keep_apart(found, model=model)
    return found, [recipe(c, c["asked"]) for c in found["colours"]]


def _mixes(found) -> int:
    """How many different mixes plan's answer prints with."""
    return len({c["recipe"] for c in found["colours"]})


def make(face_rgb, face_area, inks, count: int = 0, model=None) -> dict:
    """
    The full-colour grouping of a model, before any speck is tidied:
    {slots (F,) uint8 1-based, largest first; entries [{hex (asked), recipe}];
     inks (plan's, with printed_hex); clusters (groups before joining); joined;
     radius; auto; reached}.
    """
    rgb = np.asarray(face_rgb, dtype=np.uint8).reshape(-1, 3)
    if not len(rgb):
        raise FullColourError("There are no coloured faces to work from.")
    if len(rgb) > MAX_FACES:
        raise FullColourError(f"This model has {len(rgb):,} faces, more than the {MAX_FACES:,} Full colour works on. "
                              "Simplify it first, then make full colour again.")
    colours = Colours(rgb, face_area)
    grouped = group(colours, count)
    centres = grouped["centres"]
    weight = np.bincount(grouped["group"], weights=colours.weight, minlength=len(centres))
    total = float(weight.sum()) or 1.0
    hexes = [CM.lab_to_hex(c) for c in centres]
    found = MIX.plan(hexes, inks, shares=list(weight / total), model=model, ratios="fine")
    # The slicer's limit is on mixes, not groups: groups that share a mix share a slot.
    rescued = 0
    if not count:
        room = FULL_MAX - _mixes(found)
        if room > 0:
            centres, member, rescued = rescue(colours, centres, room)
            if rescued:
                grouped = dict(grouped, centres=centres, group=member)
                weight = np.bincount(member, weights=colours.weight, minlength=len(centres))
                hexes = [CM.lab_to_hex(c) for c in centres]
                found = MIX.plan(hexes, inks, shares=list(weight / total), model=model, ratios="fine")
    apart = MIX.keep_apart(found, weights=weight, room=FULL_MAX - _mixes(found), model=model)

    # Groups that print with the same recipe print the same colour: one entry each,
    # its asked colour the area-weighted mean of the groups it holds.
    by_recipe = {}
    for index, colour in enumerate(found["colours"]):
        by_recipe.setdefault(colour["recipe"], []).append(index)
    joined_lab, joined_weight, joined_colour, of_group = [], [], [], np.zeros(len(centres), dtype=np.int64)
    for members in by_recipe.values():
        w = weight[members]
        lab = (centres[members] * w[:, None]).sum(axis=0) / max(float(w.sum()), 1e-12)
        of_group[members] = len(joined_lab)
        joined_lab.append(lab)
        joined_weight.append(float(w.sum()))
        joined_colour.append(found["colours"][members[0]])
    order = np.argsort([-w for w in joined_weight], kind="stable")
    rank = np.empty(len(order), dtype=np.int64)
    rank[order] = np.arange(len(order))

    palette_lab = np.array([r["lab"] for r in found["palette"]], dtype=np.float64)
    entries = []
    for index in order:
        colour = dict(joined_colour[int(index)])
        asked = CM.lab_to_hex(joined_lab[int(index)])
        de = float(CM.delta_e2000(CM.hex_to_lab(asked), palette_lab[colour["recipe"]]))
        colour.update(asked=asked, delta_e=round(de, 1), out_of_gamut=de > found["limit"])
        entries.append({"hex": asked, "recipe": recipe(colour, asked), "weight": joined_weight[int(index)]})
    slot_of_group = (rank[of_group] + 1).astype(np.uint8)
    slots = slot_of_group[grouped["group"][colours.face_colour]]
    return {"slots": slots, "entries": entries, "inks": found["inks"], "clusters": len(centres),
            "joined": int(len(centres) - len(entries)), "radius": round(float(grouped["radius"]), 1),
            "auto": grouped["auto"], "reached": grouped["reached"], "limit": found["limit"],
            "candidates": found["candidates"], "rescued": int(rescued), "kept_apart": int(apart)}


def notes(made: dict, count: int, total_share_out: float, out_count: int) -> list:
    """Plain sentences about how the grouping went."""
    out = []
    # DE is a colour difference: about 2 is the least most people notice side by side,
    # 8 a clearly related shade. Said in words first, the figure after in brackets.
    if made["auto"] and made["reached"]:
        out.append(f"Auto found that {made['clusters']} colour{'s are' if made['clusters'] != 1 else ' is'} enough "
                   f"for this model: all but its rarest 1 % of colours are a close shade of one of "
                   f"{'them' if made['clusters'] != 1 else 'it'} (colour difference {made['radius']:g}; "
                   f"the aim is {AUTO_DE:g} or less).")
    elif made["auto"]:
        out.append(f"Even {made['clusters']} colours leave some of this model's colours a visibly different shade "
                   f"from all of them (colour difference {made['radius']:g} for all but the rarest 1 %; the aim is "
                   f"{AUTO_DE:g}). Small details may print in a nearby colour.")
    elif count and made["clusters"] < count:
        out.append(f"This model shows only {made['clusters']} different colours, so {made['clusters']} are used "
                   f"rather than {count}.")
    rescued = int(made.get("rescued") or 0)
    if rescued == 1:
        out.append("1 small colour unlike any other (a thin line or a small patch) was kept as a colour of its own "
                   "rather than printed in the nearest one.")
    elif rescued:
        out.append(f"{rescued} small colours unlike any other (a thin line or a small patch) were kept as colours "
                   "of their own rather than printed in the nearest one.")
    apart = int(made.get("kept_apart") or 0)
    if apart:
        out.append(f"{apart} colour{'s' if apart != 1 else ''} would have printed with the same mix as a visibly "
                   f"different colour, so {'they were' if apart != 1 else 'it was'} given the nearest mix of "
                   f"{'their' if apart != 1 else 'its'} own, to keep shading and nearby shades apart.")
    if made["joined"]:
        out.append(f"{made['joined']} of the {made['clusters']} colours came out with the same mix as another, so they "
                   "were joined.")
    if out_count:
        out.append(f"{out_count} colour{'s are' if out_count != 1 else ' is'} out of reach of these filaments "
                   f"({total_share_out:.0%} of the surface): {'they print' if out_count != 1 else 'it prints'} as the "
                   f"nearest mix, a visibly different shade (colour difference over {GAMUT.OUT_OF_GAMUT:g}).")
    return out


# A filament that lightens mixes into tints: light (CIE L* above this) and nearly
# without colour (C* below WHITE_CHROMA). Meshwright's own figures. The backing's rule
# (export.white_ink: the lightest above L* 80) takes a bright yellow, at L* 89, for
# the white; for "can this print a pastel" a yellow is not one.
WHITE_L, WHITE_CHROMA = 80.0, 20.0


def _has_white(inks) -> bool:
    for ink in inks:
        lab = CM.hex_to_lab(ink["hex"])
        if lab[0] > WHITE_L and (np.hypot(lab[1], lab[2]) < WHITE_CHROMA):
            return True
    return False


def missing_inks_note(inks) -> str | None:
    """A sentence when the colour filaments have no white or no black, else None."""
    white = 0 if _has_white(inks) else None
    black = MIX.black_ink(inks)
    if white is None and black is None:
        return ("No filament is white or black, so the colours will be weaker: no light tints and no deep darks. "
                "Load white and black on two of the tools for the full range.")
    if white is None:
        return ("No filament is white, so the colours will be weaker: no light tints or pastels. Load white on one "
                "of the tools for the full range.")
    if black is None:
        return ("No filament is black, so the colours will be weaker: no deep darks. Load black on one of the "
                "tools for the full range.")
    return None


def entry(number: int, made_entry: dict, family_of=FC.family_of) -> dict:
    """A palette entry of the paint for one joined group."""
    rgb = FC.hex_to_rgb(made_entry["hex"])
    lab = FC.srgb_to_oklab(rgb.reshape(1, 3))
    return {"slot": number, "hex": made_entry["hex"], "name": FC.name_of(rgb),
            "family": FC.FAMILIES[int(family_of(lab)[0])], "includes": [], "recipe": made_entry["recipe"]}
