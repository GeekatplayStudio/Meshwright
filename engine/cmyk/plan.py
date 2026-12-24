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
from engine import i18n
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
# A share below this (percent) is a sliver of each layer with sublayers on; see _choose.
THIN_SHARE = 15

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
        raise ValueError(i18n.t("engine.cmyk.plan.ink_count", low=MIN_INKS, high=MAX_INKS, count=len(inks)))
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
    # Only the rows of each target's nearest recipe: the whole recipe x recipe table is
    # millions of DE2000s with nine inks, and the same rows of it.
    near &= GAMUT.distances(labs[de.argmin(axis=1)], labs) <= T6_SAME_LOOK
    inks = np.array([len(r["parts"]) for r in recipes], dtype=np.float64)
    no_black = np.array([0.0 if black is not None and any(i == black for i, _ in r["parts"]) else 1.0
                         for r in recipes])
    # A free-share mix with a filament under THIN_SHARE % prints it as a sliver of a layer
    # (0.02 mm of 0.2 at 10 %), which Bambu's guide warns is at the edge: where a mix without
    # one is as near, that one is taken.
    thin = np.array([1.0 if len(r["parts"]) > 1 and sum(p for _, p in r["parts"]) == 100
                     and min(p for _, p in r["parts"]) < THIN_SHARE else 0.0 for r in recipes])
    # One number orders them all: a DE2000 between real colours stays far below 1000.
    score = inks[None, :] * 1e7 + thin[None, :] * 1e5 + no_black[None, :] * 1e4 + de
    return np.argmin(np.where(near, score, np.inf), axis=1)


# A colour out of reach (nearest recipe further than `limit` DE2000) is matched by keeping
# its hue: OKLCh distance with the hue difference counted HUE_WEIGHT times. DE2000 is made
# for small differences (under about 5); far outside what the inks can make, its blue-region
# terms rank a dark teal-grey nearer to a vivid violet than a duller violet is. Lightness and
# chroma keep their own weight, so a lime stays a yellow-green rather than turning cream.
# Engine's own figure, chosen on screen colours far out of reach (violet, lime, yellow, red).
HUE_WEIGHT = 2.0


def _keep_hue(asked, recipes) -> np.ndarray:
    """For each asked hex, the recipe nearest in OKLCh with hue weighted HUE_WEIGHT times."""
    from engine import filament_colours as FC

    t = FC.srgb_to_oklab(np.array([CM.hex_to_rgb(c) for c in asked]))
    r = FC.srgb_to_oklab(np.array([CM.hex_to_rgb(x["hex"]) for x in recipes]))
    tl, tc, th = t[:, 0:1], np.hypot(t[:, 1:2], t[:, 2:3]), np.arctan2(t[:, 2:3], t[:, 1:2])
    rl, rc, rh = r[None, :, 0], np.hypot(r[None, :, 1], r[None, :, 2]), np.arctan2(r[None, :, 2], r[None, :, 1])
    # The chord between the two hues on the circle of their chroma (CIE's hue difference).
    dh = 2.0 * np.sqrt(tc * rc) * np.sin((rh - th) / 2.0)
    return np.argmin((rl - tl) ** 2 + (rc - tc) ** 2 + (HUE_WEIGHT * dh) ** 2, axis=1)


def _cycle_hex(recipe, inks, model) -> str:
    """
    The colour a fine recipe prints as when it is cycled layer by layer (the bands
    export, or Bambu Studio with Mixed color sublayer off): the cycle prints the
    snapped shares (palette.snap), which can be up to about DE2000 2 from the shares
    asked for (85 % white with 15 % black cycles as 6 : 1). Sublayers print the shares
    themselves, which is the recipe's own `hex`.
    """
    from engine.cmyk import model as MODEL

    pattern = recipe["pattern"]
    if len(set(pattern)) <= 1:
        return recipe["hex"]
    source = list(model.printed) if model is not None else [i["hex"] for i in inks]
    counts = {}
    for ink in pattern:
        counts[ink] = counts.get(ink, 0) + 1
    return MODEL.mix([(source[ink], n) for ink, n in counts.items()],
                     model.params if model is not None else MODEL.PRUSA_V7)["hex"]


def plan(colours, inks=None, shares=None, limit: float = GAMUT.OUT_OF_GAMUT, fewer_swaps: bool = True,
         model=None, ratios: str = "layers", max_cycle: int = PALETTE.MAX_CYCLE) -> dict:
    """
    For each colour in `colours` (hex), the recipe from `inks` that comes closest.

    `inks` is a list of hex colours or {hex, name, code}; None loads cyan, magenta,
    yellow, white and black. `shares` (one per colour, optional) is how much of the
    model each colour covers, used to say how much of it cannot be matched.
    `fewer_swaps` (T6, on by default) takes a simpler recipe, or one with black,
    over one at most T6_TOLERANCE nearer; off, the nearest recipe always wins.
    `model` (a model.Fitted, from a calibration that applies to these inks) predicts
    with its parameters and printed ink colours; None is the published model.
    Each ink in the answer carries `printed_hex`: the calibration's, else its own hex.

    `ratios="fine"` chooses from the free-share recipes (palette.py): parts are
    [ink, percent], each colour also carries `words` ("Cyan 70 % + Yellow 30 %"),
    `pattern` (palette.cycle, ink indices) and `sublayers` (palette.sublayers), and
    the answer says `ratios: "fine"`. The default is the layer recipes, unchanged.
    """
    fine = ratios == "fine"
    inks = _inks(inks)
    codes = [i["code"] for i in inks]
    if model is not None:
        if len(model.printed) != len(inks):
            raise ValueError("The calibration is for a different number of filaments")
        built = (PALETTE.build([i["hex"] for i in inks], params=model.params, printed=model.printed, ratios="fine",
                               max_cycle=max_cycle)
                 if fine else PALETTE.build([i["hex"] for i in inks], params=model.params, printed=model.printed))
        for ink, printed in zip(inks, model.printed):
            ink["printed_hex"] = CM.rgb_to_hex(CM.hex_to_rgb(printed))
    else:
        built = (PALETTE.build([i["hex"] for i in inks], ratios="fine", max_cycle=max_cycle) if fine
                 else PALETTE.build([i["hex"] for i in inks]))
        for ink in inks:
            ink["printed_hex"] = ink["hex"]
    recipes = built["recipes"]
    names = _names(inks)
    for r in recipes:
        if fine:
            r["label"] = PALETTE.fine_label(r["parts"], codes)
            r["pattern"] = PALETTE.cycle(r["parts"])
            r["layers"] = len(r["pattern"])
        else:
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
    if fine and asked:
        # Out of reach in Full colour: keep the hue (see HUE_WEIGHT). Within reach the
        # nearest (with T6) stands. The layer recipes keep their old answers.
        far = np.asarray(de) > limit
        if far.any():
            best = np.array(best, dtype=np.int64)
            de = np.array(de, dtype=np.float64)
            picks = _keep_hue([asked[i] for i in np.flatnonzero(far)], recipes)
            labs = np.array([r["lab"] for r in recipes], dtype=np.float64)
            for i, pick in zip(np.flatnonzero(far), picks):
                best[i] = int(pick)
                de[i] = float(CM.delta_e2000(targets[i], labs[int(pick)]))
    out = []
    for index, colour in enumerate(asked):
        share = float(shares[index]) if shares is not None else None
        out.append(_colour(recipes, int(best[index]), colour, float(de[index]), share, limit, fine, names,
                           inks, model))
    answer = {"inks": inks, "candidates": built["candidates"], "merged": built["merged"],
              "palette": recipes, "colours": out, "limit": limit, "fewer_swaps": bool(fewer_swaps)}
    _totals(answer, shares is not None)
    if fine:
        answer["ratios"] = "fine"
    return answer


def _names(inks) -> list:
    return [i["name"].capitalize() if i["name"] and i["name"][0].islower() else i["name"] for i in inks]


def _colour(recipes, index: int, asked: str, off: float, share, limit: float, fine: bool, names, inks,
            model) -> dict:
    """One colour of plan's answer: `asked` printed with recipe `index`, `off` DE2000 from it."""
    recipe = recipes[index]
    out = {"asked": asked, "recipe": index, "label": recipe["label"], "parts": recipe["parts"],
           "hex": recipe["hex"], "delta_e": round(off, 1), "out_of_gamut": off > limit, "share": share}
    if fine:
        out.update(words=PALETTE.words(recipe["parts"], names), pattern=list(recipe["pattern"]),
                   sublayers=PALETTE.sublayers(recipe["parts"]), cycle_hex=_cycle_hex(recipe, inks, model))
    return out


def _totals(answer: dict, with_shares: bool) -> None:
    out = answer["colours"]
    answer["out_of_gamut"] = sum(1 for c in out if c["out_of_gamut"])
    answer["out_of_gamut_share"] = (round(sum(c["share"] or 0.0 for c in out if c["out_of_gamut"]), 4)
                                    if with_shares else None)
    answer["worst"] = round(max((c["delta_e"] for c in out), default=0.0), 1)


# Keep apart. Two colours of a model that differ visibly must not print as one mix: that
# is a colour lost, the shading of a fur or a light blue beside a mid blue gone flat. The
# nearest-mix rule does exactly that wherever the mixes are sparse (a warm brown needs
# four inks, a Bambu mix holds three) or the colours are out of reach (both land on the
# same edge mix). The moved colour must still look like itself, so a move is taken only
# within these lines:
# - APART_DE: DE2000 3, the side-by-side "visibly different" line the palette already
#   merges recipes at (palette.MERGE_DE). Closer colours share a mix.
# - APART_SLACK: at most this much further from its own colour than its nearest mix, the
#   out-of-reach line (GAMUT.OUT_OF_GAMUT).
# - APART_FAR: and not further than DE2000 8 from its own colour (fullcolour's AUTO_DE, "a
#   clearly related shade"): on a Tripo raccoon a beige would otherwise have printed as a
#   peach (DE 10.7), another colour, not another shade.
# - APART_ALIGN: the step from the other colour's mix to the new one points the way the
#   step between the two colours does (CIELAB, cosine 0.5: within 60 degrees), so a
#   lighter shade prints lighter, not cooler or greener (the raccoon's light fur would
#   have gone grey-green beside the brown).
# - APART_STEP: and that step is at most 2.5 times the colours' own difference, so two
#   near shades do not print as two far-apart colours.
# - A colour out of reach was matched by its hue (_keep_hue), not by DE2000, which far out
#   of reach can rank another hue nearer (a violet moved by DE2000 alone went dark teal).
#   It moves only to a mix no further off in DE2000 and within APART_HUE degrees of the
#   hue error it already has (OKLab hue; not checked for near-greys, whose hue means little).
APART_DE = 3.0
APART_SLACK = GAMUT.OUT_OF_GAMUT
APART_FAR = 8.0
APART_ALIGN = 0.5
APART_STEP = 2.5
APART_HUE = 10.0
# Below this OKLab chroma a colour is a near-grey and its hue is not compared.
GREY_CHROMA = 0.03


def _same_way(asked_step, printed_step) -> bool:
    """Whether two CIELAB steps point within APART_ALIGN (cosine) of each other."""
    size = float(np.linalg.norm(asked_step) * np.linalg.norm(printed_step))
    return size > 0 and float(np.dot(asked_step, printed_step)) / size >= APART_ALIGN


def _hue_error(asked_lch, recipe_lch) -> np.ndarray:
    """Degrees between the asked colour's OKLab hue and each recipe's."""
    gap = np.abs(recipe_lch[:, 2] - asked_lch[2]) % 360.0
    return np.minimum(gap, 360.0 - gap)


def _lch(hexes) -> np.ndarray:
    lab = FC.srgb_to_oklab(np.array([CM.hex_to_rgb(h) for h in hexes], dtype=np.float64))
    return np.column_stack([lab[:, 0], np.hypot(lab[:, 1], lab[:, 2]),
                            np.degrees(np.arctan2(lab[:, 2], lab[:, 1])) % 360.0])


def keep_apart(found: dict, weights=None, room=None, model=None) -> int:
    """
    In plan's answer, give colours that differ by more than APART_DE but were planned
    onto the same recipe recipes of their own.

    - The heavier colour (by `weights`, else share) keeps its mix; the lighter one moves.
    - It takes the nearest recipe that no visibly different colour prints with (any
      colour's current recipe counts, not only those already looked at), within the
      lines above the constants.
    - It must stay nearer its own colour than the one it clashed with.
    - `room` caps how many recipes may be added (a slicer holds so many mixes); None, no
      cap. A move onto a recipe already printing a look-alike costs no room.

    `model` is the calibration plan was given. Changes `found` in place and returns how
    many colours moved.
    """
    colours = found["colours"]
    if len(colours) < 2:
        return 0
    recipes = found["palette"]
    targets = np.array([CM.hex_to_lab(c["asked"]) for c in colours], dtype=np.float64)
    labs = np.array([r["lab"] for r in recipes], dtype=np.float64)
    table = GAMUT.distances(targets, labs)
    asked_de = GAMUT.distances(targets, targets)
    apart = asked_de > APART_DE
    asked_lch = _lch([c["asked"] for c in colours])
    recipe_lch = None
    if weights is None:
        weights = [c.get("share") or 0.0 for c in colours]
    order = np.argsort(-np.asarray(weights, dtype=np.float64), kind="stable")
    names = _names(found["inks"])
    current = [int(c["recipe"]) for c in colours]
    done = np.zeros(len(colours), dtype=bool)
    left, moved = None if room is None else int(room), 0
    for g in (int(i) for i in order):
        done[g] = True
        mine = current[g]
        rivals = [h for h in range(len(colours)) if h != g and done[h] and current[h] == mine and apart[g, h]]
        if not rivals:
            continue
        limit = min(table[g, mine] + APART_SLACK, max(table[g, mine], APART_FAR))
        hue_ok = None
        if colours[g]["out_of_gamut"]:
            limit = min(limit, table[g, mine])
            if asked_lch[g, 1] >= GREY_CHROMA:
                if recipe_lch is None:
                    recipe_lch = _lch([r["hex"] for r in recipes])
                errors = _hue_error(asked_lch[g], recipe_lch)
                hue_ok = errors <= errors[mine] + APART_HUE
        pick = None
        for r in (int(i) for i in np.argsort(table[g], kind="stable")):
            if table[g, r] > limit:
                break
            if r == mine or (hue_ok is not None and not hue_ok[r]):
                continue
            users = [h for h in range(len(colours)) if h != g and current[h] == r]
            if any(apart[g, h] for h in users):
                continue
            if not users and left is not None and left <= 0:
                continue
            step = float(CM.delta_e2000(labs[r], labs[mine]))
            if any(table[h, r] <= table[g, r] or step > APART_STEP * asked_de[g, h]
                   or not _same_way(targets[g] - targets[h], labs[r] - labs[mine]) for h in rivals):
                continue
            pick = r
            if not users and left is not None:
                left -= 1
            break
        if pick is None:
            continue
        current[g] = pick
        old = colours[g]
        colours[g] = _colour(recipes, pick, old["asked"], float(table[g, pick]), old["share"], found["limit"],
                             found.get("ratios") == "fine", names, found["inks"], model)
        moved += 1
    if moved:
        _totals(found, any(c["share"] is not None for c in colours))
    return moved
