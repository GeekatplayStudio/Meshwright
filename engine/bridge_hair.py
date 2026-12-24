"""Hair printed the "Hairy Lion" way (printables.com/model/119009): strands one line wide and
one layer tall, laid flat on printed layers as bridges from the body out to a thin wall that
stands on the bed round the shape. After printing the wall is cut away and the hair brushed.

Everything after `plan` reads the model is in print millimetres. The plan decides in 2D, from
exact slices of the model at each row and a picture of the model seen from above; `build`
confirms in 3D with real booleans. A strand the solid disagrees with is left out and counted,
and an area is refused only when no strand is left: one crumb of uneven skin must not cost a
whole mane, and a strand the check cannot confirm must not be printed.
"""
import math

import numpy as np

from engine.fur import MAX_STRANDS, TooManyStrands, _number

# Skin whose normal points up or down by more than this share is a top or an underside: a bar
# laid flat on a layer would run along it instead of away from it.
UPRIGHT = .7
# The longest bridge kept. It is the longest hair the settings allow: longer spans happen where
# the wall has to go round something wider below the hair, and they sag.
MAX_SPAN_MM = 60
# Each strand points out along the skin's average direction this far round, so a faceted model
# does not get strands that fan out at every edge between two flat faces.
SMOOTH_MM = 2
# Room kept beyond the exact line width when deciding a bar is clear, for rounding and for skin
# that curves a little across the width of the bar.
MARGIN_MM = .05
# How far a strand reaches into the wall, so the slicer joins them.
INTO_WALL = .5
# Skin this close above or below a bar counts as touching it: a surface exactly on the bar's top
# or bottom has no volume in common with it, but the slicer prints the two as one.
TOUCH_MM = .01
# The slicer prints each layer from its middle, so model at the middle of the layer above or below
# a bar is printed onto it: a bar keeps one empty layer above and below, as rows do. Within this
# many line widths of where the bar leaves its skin, that is the strand's own root (sloping or
# uneven skin a layer up or down), which only thickens it: on a noisy model, checking there
# turns away strands that print well.
ROOT_LINES = 1
# The lowest bar's underside stays this far above the plate. A bridge sags, and one laid a layer
# or two above the first lands on the plate or on a brim and is welded there. A judgement (several
# layers of sag, and more than a brim is tall), not a measured or published figure.
MIN_ROW_MM = 2
# The wall. The whole ring is printed when the hair goes nearly all the way round (PAINTED_SHARE of
# the model's outline at the hair rows is painted). Otherwise stretches the strands need are joined
# across a gap no longer than the stretches beside it (filling it costs no more plastic than they
# use already), and the whole ring is printed when the stretches then cover CLOSE_SHARE of it (at
# most twice the plastic, and a ring cannot topple) or when one would stand more than TALL times as
# high as it is long: a thin panel that tall wobbles under the nozzle and the bridges laid on it
# sag. Judgements, not published figures.
PAINTED_SHARE = .75
CLOSE_SHARE = .5
TALL = 2
# A stretch shorter than this does not stand on its own: its strands are left out.
MIN_WALL_MM = 5
# A stretch that is not a closed ring gets a leg at each end, straight out from the shape and this
# share of the wall's height long, so it stands on a U-shaped footprint a quarter as deep as it is
# tall instead of on a line two lines wide. A judgement, not a published figure.
LEG_SHARE = .25
# Pieces a bar's embedded start leaves outside uneven skin are not a strand: below this volume, or
# this share of a whole bar, a piece is dropped from the solid instead of being matched to a bar.
CRUMB_MM3 = .01
CRUMB_SHARE = .05

# Slices and pictures from above of the last few models, kept by what the model holds (trimesh
# hashes its arrays once and again only after a change): a preview after each brush stroke at the
# same heights does not slice a 5-million-face model again. Two models at most; a memory trim
# (engine/park.py) empties it.
_KEPT = {}
_KEEP = 2

NO_SIDES = ("Hair grows sideways from upright sides of the model, and only tops or undersides are painted "
            "here. Paint the sides of the shape, not its top.")


def _kept(key, make):
    """`make()`, or what it gave last time for the same `key` (None: not kept)."""
    if key is None:
        return make()
    if key in _KEPT:
        _KEPT[key] = _KEPT.pop(key)
        return _KEPT[key]
    value = _KEPT[key] = make()
    while len(_KEPT) > _KEEP:
        _KEPT.pop(next(iter(_KEPT)))
    return value


def _model_key(mesh, unit):
    """What identifies the model's shape for _kept, or None when its arrays cannot say."""
    try:
        return hash(mesh.vertices), hash(mesh.faces), len(mesh.vertices), len(mesh.faces), float(unit)
    except TypeError:
        return None


def plan(mesh, indices, area, unit, budget, limit=MAX_STRANDS):
    """Rows of bars on printed layers, rooted all round the painted skin, and the wall they reach.
    What `share` needs to plan this area again beside another is kept under "_draft": fur.plan
    passes every hair plan through `share`, which takes it out."""
    d = _draft(mesh, indices, area, unit, budget, limit)
    s = _strands(d, d["inner"])
    if len(s["at"]) > budget:
        raise TooManyStrands(area, len(s["at"]), budget, d["cm2"], limit)
    return _walled([(d, s)], d["inner"])[0]


def _draft(mesh, indices, area, unit, budget, limit, schedule=None):
    """Everything about an area that does not depend on where its wall stands: the rows, the roots,
    which way each strand points, and the region its own wall would have to stay outside.
    `schedule` (step, phase) puts the rows on the layers another area uses, every `step` layers
    from `phase`: areas sharing a wall must not lay rows one layer apart."""
    # The shortest strand: strands run further where the wall has to go round something below.
    length = _number(area.get("length_mm", 20), "Hair length (mm)", 10, 60)
    density = _number(area.get("density", 150), "Strands per square cm", .01, 1000)
    height = _number(area.get("layer_mm", .2), "Layer height (mm)", .05, .6)
    first = _number(area.get("first_layer_mm", height), "First layer (mm)", .05, .8)
    width = _number(area.get("line_mm", .45), "Line width (mm)", .2, 1.5)
    if width <= height:
        raise ValueError("Hair line width must exceed the layer height.")
    vertices = np.asarray(mesh.vertices, dtype=np.float64) * unit
    faces = np.asarray(mesh.faces, dtype=np.int64)
    normals = np.asarray(mesh.face_normals, dtype=np.float64)
    painted = np.zeros(len(faces), dtype=bool)
    painted[indices] = True
    areas = np.asarray(mesh.area_faces, dtype=np.float64) * unit**2
    # A face with no area has no normal (trimesh gives it zeros): it is neither a side nor a top,
    # and a strand rooted on it would point nowhere.
    sides = (painted & (areas > 0) & (np.linalg.norm(normals, axis=1) > .5)
             & (np.abs(normals[:, 2]) <= UPRIGHT))
    cm2 = float(areas[sides].sum()) / 100
    if cm2 <= 0:
        raise ValueError(NO_SIDES)
    # One empty layer at least between rows, and one line of air at least between bars.
    pitch = math.sqrt(100 / density)
    step = schedule[0] if schedule else max(2, round(pitch / height))
    gap = max(2 * width, 100 / (density * step * height))
    # Strands per cm² of upright skin this spacing gives. Below the density asked for when the
    # line of air between bars is what limits it: the limit counts the strands actually made.
    each = 100 / (step * height * gap)
    requested = max(1, round(cm2 * each))
    if requested > budget:
        raise TooManyStrands(area, requested, budget, cm2, limit)

    corner_z = vertices[:, 2][faces]
    zmin, zmax = corner_z.min(axis=1), corner_z.max(axis=1)
    bed = float(mesh.bounds[0, 2]) * unit
    low, high = zmin[sides].min(), zmax[sides].max()
    # Rows count from the bed and the first layer, as the slicer will. The lowest keeps MIN_ROW_MM
    # clear of the plate; the top row keeps a layer clear of the top of the painted skin, even
    # after snapping to layers.
    start = max(0, math.ceil((MIN_ROW_MM - first) / height - 1e-7),
                math.ceil((low - bed - first) / height - 1e-7))
    stop = math.floor((high - bed - first) / height + 1e-7) - 2
    if stop < start:
        if high - bed < MIN_ROW_MM + 3 * height:
            raise ValueError(f"Hair starts {MIN_ROW_MM:g} mm above the plate, so a bridge cannot sag onto it, "
                             "and this area is lower than that. Paint higher up the sides.")
        raise ValueError("The hair area needs more room for one complete bridge line above the first layer. "
                         "Paint a taller area.")
    if schedule:
        layers = np.arange(start + (schedule[1] - start) % step, stop + 1, step)
        if not len(layers):
            raise ValueError("The hair area needs more room for one complete bridge line above the first layer. "
                             "Paint a taller area.")
    else:
        # Centred in the room the area has.
        count = 1 + (stop - start) // step
        layers = start + (stop - start - (count - 1) * step) // 2 + np.arange(count) * step
    z = bed + first + (layers + .5) * height

    model = _model_key(mesh, unit)
    cut = _kept(model and (model, "cut", z.tobytes()), lambda: _slice(vertices, faces, zmin, zmax, z))
    own = np.flatnonzero(sides[cut["face"]])
    roots, face, level = _place(cut, own, gap, width)
    if not len(roots):
        raise ValueError("No bridge line fits on the painted skin. Paint a larger area of the sides.")
    out = normals[face, :2] / np.linalg.norm(normals[face, :2], axis=1)[:, None]
    direction = _smooth(roots, level, out)
    # A bar leaves the skin at an angle where the direction is smoothed, and sloping skin reaches
    # further out at the top or bottom of the bar: it is only clear of the skin from here on. The
    # layers above and below are checked from ROOT_LINES further on: skin there only
    # thickens the root, and that line is more than sloping skin reaches out in half a layer.
    cos = np.clip(np.sum(direction * out, axis=1), -1, 1)
    slope = np.abs(normals[face, 2]) / np.sqrt(1 - normals[face, 2] ** 2)
    clear = ((width / 2 + MARGIN_MM) * np.sqrt(1 - cos**2) / np.maximum(cos, 1e-9)
             + height / 2 * slope + MARGIN_MM)

    # Where the wall's inside is: the hair band offset by the hair length, and everything from the
    # bed to the top of the wall offset by a little room, so the wall never runs through the model.
    top = float(z.max()) + 1.5 * height
    inner = _inner(vertices, faces, zmin, zmax, cut, z, height, bed, top, length, 2 * width, model)
    return {"area": area, "length": length, "width": width, "height": height, "first": first,
            "args": (mesh, indices, area, unit, budget, limit), "step": step, "layers": layers,
            "vertices": vertices, "faces": faces, "zmin": zmin, "zmax": zmax, "bed": bed,
            "cut": cut, "z": z, "roots": roots, "level": level, "direction": direction, "cos": cos,
            "clear": clear, "inner": inner, "cm2": cm2, "requested": requested, "skin": None,
            "flat": round(areas[painted & ~sides].sum() / 100 * each),
            "outline": _outline(cut, sides)}


def _outline(cut, sides):
    """The model's outline at the hair rows: each segment's middle, its length, and whether it is
    painted (upright skin of this area)."""
    return ((cut["start"] + cut["end"]) / 2, np.linalg.norm(cut["end"] - cut["start"], axis=1),
            sides[cut["face"]])


def _strands(d, inner):
    """The strands kept when the wall's inside is `inner`, and how far each runs to it."""
    span = _rays(inner, d["roots"], d["direction"], MAX_SPAN_MM + 1e-6)
    dropped = {"crossing": 0, "body": 0, "long": 0, "flat": d["flat"], "wall": 0, "areas": 0}
    keep = d["cos"] >= .5                # Strands that would graze the skin at a steep angle.
    dropped["body"] += int(np.sum(~keep))
    long = keep & ~(span <= MAX_SPAN_MM)
    dropped["long"] += int(np.sum(long))
    keep &= ~long
    at = np.flatnonzero(keep)
    hit = _into_body(d, at, span[at])
    dropped["body"] += int(hit.sum())
    keep[at[hit]] = False
    at = np.flatnonzero(keep)
    crossed = _crossings(d["roots"][at], d["direction"][at], span[at], d["level"][at], 1.5 * d["width"])
    dropped["crossing"] += int(crossed.sum())
    keep[at[crossed]] = False
    at = np.flatnonzero(keep)
    if not len(at):
        raise ValueError(_nothing_left(dropped))
    return {"at": at, "span": span, "dropped": dropped}


def _walled(group, inner):
    """Finished plans for areas that share one wall round `inner` (usually one area alone). The
    wall is decided from all their strands together, then shared out between them."""
    first = group[0][0]
    width, height, bed = first["width"], first["height"], first["bed"]
    ends = []
    for d, s in group:
        at = s["at"]
        xyz = np.column_stack([d["roots"][at], d["z"][d["level"][at]]])
        ends.append(xyz[:, :2] + d["direction"][at] * s["span"][at, None])
    owner = np.repeat(np.arange(len(group)), [len(e) for e in ends])
    tips = np.concatenate(ends)
    top = max(float(d["z"][d["level"][s["at"]]].max()) for d, s in group) + 1.5 * height
    outline = tuple(np.concatenate(part) for part in zip(*(d["outline"] for d, _ in group)))
    region, closed, on_wall = _wall(inner, tips, 2 * width, top - bed, outline)
    for k, (d, s) in enumerate(group):
        lost = ~on_wall[owner == k]
        s["dropped"]["wall"] += int(lost.sum())
        s["at"] = s["at"][~lost]
        if not len(s["at"]):
            raise ValueError(_nothing_left(s["dropped"]))
    # One wall, printed by the first area (in its filament); the others' strands end in it. Shared
    # out by area seen from above it would not work: strands of each run round to where the
    # other's end, at other heights, and a wall standing from the plate is one piece all the way up.
    lo_x, lo_y, hi_x, hi_y = region.bounds
    plans = []
    for k, (d, s) in enumerate(group):
        at, span = s["at"], s["span"]
        xyz = np.column_stack([d["roots"][at], d["z"][d["level"][at]]])
        ahead = np.column_stack([d["direction"][at], np.zeros(len(at))])
        d["wall_region"] = region
        plans.append({"id": d["area"]["id"], "style": "hair", "roots": xyz, "tips": xyz + ahead * span[at, None],
                      "requested": d["requested"], "line_mm": width, "layer_mm": height, "first_layer_mm": d["first"],
                      "clear_mm": d["clear"][at], "span_mm": [float(span[at].min()), float(span[at].max())],
                      "wall": np.array([[lo_x, lo_y, bed], [hi_x, hi_y, top]]),
                      "wall_area_mm2": float(region.area) if k == 0 else 0.0,
                      "wall_rings": _contours(region) if k == 0 else [], "wall_closed": bool(closed),
                      "wall_with": [g[0]["area"]["id"] for g in group if g[0] is not d],
                      "rows": len(np.unique(d["level"][at])), "cm2": d["cm2"], "per_cm2": float(len(at) / d["cm2"]),
                      "dropped": s["dropped"], "_draft": d})
    return plans


def share(plans):
    """Hair areas whose walls meet, or whose strands run through another's wall, print one wall:
    two walls at a seam would overlap. They are planned again on one schedule of rows (two areas'
    rows one layer apart would print onto each other where strands cross) and against one inside
    region (the union of theirs), so every strand of every one ends on the same wall, which the
    first of them prints. Takes the plans' drafts out; returns the plans in the same order."""
    import shapely

    drafts = [p.pop("_draft") for p in plans]
    n = len(plans)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if _meet(plans[i], drafts[i], plans[j], drafts[j]):
                parent[find(j)] = find(i)
    out = list(plans)
    for root in sorted({find(i) for i in range(n)}):
        members = [i for i in range(n) if find(i) == root]
        if len(members) < 2:
            continue
        a = drafts[members[0]]
        for i in members[1:]:
            b = drafts[i]
            if (b["length"], b["width"], b["height"], b["first"]) != (a["length"], a["width"], a["height"], a["first"]):
                names = " and ".join(_name(drafts[k]["area"]) for k in (members[0], i))
                raise ValueError(f"{names} are hair areas next to each other, so they share one cut-away wall, and "
                                 "that needs the same hair length, line width and layers in both. Give them the "
                                 "same settings, make them one area, or leave a gap between them.")
        schedule = (a["step"], int(a["layers"][0]) % a["step"])
        for i in members[1:]:
            d = drafts[i]
            if d["step"] != schedule[0] or np.any((d["layers"] - schedule[1]) % schedule[0]):
                drafts[i] = _draft(*d["args"], schedule=schedule)
        group = [drafts[i] for i in members]
        inner = _filled(shapely.union_all([d["inner"] for d in group]))
        strands = [_strands(d, inner) for d in group]
        _cross_between(group, strands)
        made = _walled(list(zip(group, strands)), inner)
        for i, p in zip(members, made):
            p.pop("_draft")
            out[i] = p
    return out


def _cross_between(group, strands):
    """Leave out strands that cross or crowd another area's in the same row, as _crossings does
    within one area; the earlier area keeps its own."""
    if len(group) < 2:
        return
    height = group[0]["height"]
    roots, ahead, span, row, owner = [], [], [], [], []
    for k, (d, s) in enumerate(zip(group, strands)):
        at = s["at"]
        roots.append(d["roots"][at])
        ahead.append(d["direction"][at])
        span.append(s["span"][at])
        row.append(np.round(d["z"][d["level"][at]] / height).astype(np.int64))
        owner.append(np.full(len(at), k))
    roots, ahead, span, row, owner = (np.concatenate(x) for x in (roots, ahead, span, row, owner))
    lost = _crossings(roots, ahead, span, row - row.min(), 1.5 * group[0]["width"])
    # Only crossings between areas: each area's own were settled already.
    for k, s in enumerate(strands):
        mine = lost[owner == k]
        if k and mine.any():
            s["dropped"]["crossing"] += int(mine.sum())
            s["at"] = s["at"][~mine]
            if not len(s["at"]):
                raise ValueError(_nothing_left(s["dropped"]))


def _name(area):
    return area.get("name") or f"Hair area {area['id']}"


def _meet(p, dp, q, dq):
    """Whether two hair areas' walls come within a line of each other, or one's strands cross the
    other's wall: printed apart, either would fail."""
    import shapely

    a, b = dp["wall_region"], dq["wall_region"]
    if a.distance(b) < dp["width"]:
        return True
    for plan_, wall in ((p, b), (q, a)):
        lines = shapely.linestrings(np.stack([plan_["roots"][:, :2], plan_["tips"][:, :2]], axis=1))
        if shapely.intersects(lines, wall).any():
            return True
    return False


def _filled(region):
    """A region with any holes filled."""
    import shapely

    parts = [g for g in shapely.get_parts(region) if g.geom_type == "Polygon" and not g.is_empty]
    return shapely.union_all([shapely.Polygon(g.exterior) for g in parts])


def _nothing_left(dropped):
    reasons = ("long", "body", "crossing", "wall", "areas")
    if not any(dropped.get(k) for k in reasons):
        return "No bridge line fits on the painted skin. Paint a larger area of the sides."
    reason = max(reasons, key=lambda k: dropped.get(k, 0))
    return {
        "long": "Every strand here would reach more than 60 mm to its wall. The wall stands on the bed, so it "
                "has to go round everything below the hair as well. Paint hair where the model below it is "
                "no wider, or cut the hairy part off and print it on its own.",
        "body": "Every strand here would run into another part of the model, or lie a layer above or below it "
                "and be printed onto it. Paint skin that faces open space, or make the hair shorter.",
        "crossing": "The strands here would cross each other, where the skin curves inwards. Paint a larger, "
                    "more rounded area, or lower How dense.",
        "wall": "The cut-away wall for these strands would be too short to stand on its own. Paint a larger "
                "area, so the wall is longer.",
        "areas": "Every strand here is blocked on its way to the wall by another fur area (spikes or hair in "
                 "front of it). Leave a gap between the areas, make the spikes shorter, or paint the hair "
                 "where nothing stands in front of it.",
    }[reason]


def _slice(vertices, faces, zmin, zmax, heights):
    """Where the triangles cross each of the ascending `heights`. Each face is visited only at the
    heights between its lowest and highest corner (found by a sorted search, not by testing every
    face at every height), so a 5-million-face model is sliced at once.

    Segments run consistently round each cut: from the edge the face's winding crosses going
    down to the one it crosses going up. The neighbour shares that edge the other way round, so
    one segment's end is the next one's start. Ends are keyed by the edge's two corners, and the
    point on an edge is worked out from its lower-numbered corner by both faces, so the two agree
    exactly."""
    heights = np.asarray(heights, dtype=np.float64)
    lo = np.searchsorted(heights, zmin, "left")
    hi = np.searchsorted(heights, zmax, "left")
    count = hi - lo
    crossing = np.flatnonzero(count > 0)
    count = count[crossing]
    face = np.repeat(crossing, count)
    level = np.repeat(lo[crossing], count) + np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count)
    h = heights[level]
    corner = faces[face]
    above = vertices[corner, 2] > h[:, None]
    then = above[:, [1, 2, 0]]
    rows = np.arange(len(face))

    def point(edge):
        a, b = corner[rows, edge], corner[rows, (edge + 1) % 3]
        a, b = np.minimum(a, b), np.maximum(a, b)
        pa, pb = vertices[a], vertices[b]
        t = (h - pa[:, 2]) / (pb[:, 2] - pa[:, 2])
        return pa[:, :2] + t[:, None] * (pb[:, :2] - pa[:, :2]), a * len(vertices) + b

    start, start_key = point((above & ~then).argmax(axis=1))
    end, end_key = point((~above & then).argmax(axis=1))
    return {"face": face, "level": level, "start": start, "end": end,
            "start_key": start_key, "end_key": end_key}


def _order(level, start_key, end_key, lengths):
    """Link segments into chains round each cut. For each segment: its chain, the distance along
    the chain to where it starts, and per chain its length and whether it closes on itself.
    Pointer jumping keeps this to a few dozen array passes instead of a walk segment by segment."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(start_key)
    if not n:
        empty = np.zeros(0, dtype=np.int64)
        return empty, np.zeros(0), np.zeros(0), np.zeros(0, dtype=bool)
    # One key per (height, edge): a level times the largest edge key, which still fits in 64 bits.
    scale = int(max(start_key.max(), end_key.max())) + 1
    starts, ends = level * scale + start_key, level * scale + end_key
    order = np.argsort(starts, kind="stable")
    found = np.minimum(np.searchsorted(starts[order], ends), n - 1)
    after = np.where(starts[order][found] == ends, order[found], -1)
    # A model that is not a closed solid can give two segments the same successor: keep one.
    linked = np.flatnonzero(after >= 0)
    _, first = np.unique(after[linked], return_index=True)
    single = np.full(n, -1)
    single[linked[first]] = after[linked[first]]
    after = single
    before = np.full(n, -1)
    before[after[after >= 0]] = np.flatnonzero(after >= 0)
    linked = after >= 0
    graph = coo_matrix((np.ones(int(linked.sum())), (np.flatnonzero(linked), after[linked])), shape=(n, n))
    count, chain = connected_components(graph, directed=False)
    # A chain starts at a segment nothing leads to; a closed loop is cut at its lowest index.
    head = np.full(count, n)
    np.minimum.at(head, chain, np.where(before < 0, np.arange(n), n))
    closed = head == n
    lowest = np.full(count, n)
    np.minimum.at(lowest, chain, np.arange(n))
    head[closed] = lowest[closed]
    cut = before[head[closed]]
    after[cut] = -1
    rest = lengths.astype(np.float64).copy()
    jump = after.copy()
    while True:
        go = np.flatnonzero(jump >= 0)
        if not len(go):
            break
        rest[go] = rest[go] + rest[jump[go]]
        jump[go] = jump[jump[go]]
    total = rest[head]
    return chain, total[chain] - rest, total, closed


def _place(cut, own, gap, width):
    """Roots every `gap` along the painted, upright runs of each row. An open run is centred and
    keeps half a line from its ends, so a whole bar sits on painted skin; alternate rows have one
    fewer, which staggers them by half a gap. A run that closes on itself (hair all the way round)
    is shared out evenly, alternate rows shifted by half a space."""
    start, end = cut["start"][own], cut["end"][own]
    lengths = np.linalg.norm(end - start, axis=1)
    level = cut["level"][own]
    chain, position, total, closed = _order(level, cut["start_key"][own], cut["end_key"][own], lengths)
    if not len(chain):
        return np.zeros((0, 2)), np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    chain_level = np.zeros(len(total), dtype=np.int64)
    chain_level[chain] = level
    odd = chain_level % 2 == 1
    fit = np.where(total >= width, np.floor((total - width) / gap + 1e-9) + 1, 0).astype(np.int64)
    many = np.where(closed, np.maximum(1, np.floor(total / gap + 1e-9)), np.where(odd & (fit > 1), fit - 1, fit))
    many = many.astype(np.int64)
    spacing = np.where(closed, total / np.maximum(many, 1), gap)
    offset = np.where(closed, np.where(odd, .5, 0) * spacing, (total - (many - 1) * spacing) / 2)
    which = np.repeat(np.arange(len(total)), many)
    along = offset[which] + (np.arange(many.sum()) - np.repeat(np.cumsum(many) - many, many)) * spacing[which]
    # Find the segment each root falls on, chain by chain laid end to end.
    base = np.concatenate([[0], np.cumsum(total)[:-1]])
    placed = np.lexsort((position, chain))
    reach = (base[chain] + position)[placed]
    goal = base[which] + along
    at = placed[np.clip(np.searchsorted(reach, goal, "right") - 1, 0, len(placed) - 1)]
    t = np.clip((goal - base[chain[at]] - position[at]) / np.maximum(lengths[at], 1e-12), 0, 1)
    points = start[at] + t[:, None] * (end[at] - start[at])
    return points, cut["face"][own][at], level[at]


def _smooth(points, level, out):
    """The average outward direction of the skin within SMOOTH_MM in the same row. Only skin
    facing the same way joins in, so both sides of a thin ear keep their own direction."""
    from scipy.spatial import cKDTree

    # Rows are kept apart by spreading them far apart along a third axis.
    tree = cKDTree(np.column_stack([points, level * 1e6]))
    pairs = tree.query_pairs(SMOOTH_MM, output_type="ndarray")
    total = out.copy()
    if len(pairs):
        i, j = pairs.T
        same = np.sum(out[i] * out[j], axis=1) > 0
        np.add.at(total, i[same], out[j[same]])
        np.add.at(total, j[same], out[i[same]])
    size = np.linalg.norm(total, axis=1)
    return np.where(size[:, None] > 1e-9, total / np.maximum(size, 1e-12)[:, None], out)


def _sections(cut):
    """Each row's cut as polygons, holes filled: a loop round a hole is a polygon inside the
    outer one, and the union swallows it."""
    import shapely

    start, end = cut["start"], cut["end"]
    lengths = np.linalg.norm(end - start, axis=1)
    chain, position, total, _ = _order(cut["level"], cut["start_key"], cut["end_key"], lengths)
    if not len(chain):
        return shapely.Polygon()
    size = np.bincount(chain, minlength=len(total))
    good = np.flatnonzero(size >= 3)
    if not len(good):
        return shapely.Polygon()
    pick = np.flatnonzero(np.isin(chain, good))
    pick = pick[np.lexsort((position[pick], chain[pick]))]
    _, ring = np.unique(chain[pick], return_inverse=True)
    polygons = shapely.polygons(shapely.linearrings(start[pick], indices=ring))
    bad = ~shapely.is_valid(polygons)
    if bad.any():
        polygons[bad] = shapely.make_valid(polygons[bad])
    return shapely.union_all(polygons)


def _inner(vertices, faces, zmin, zmax, cut, z, height, bed, top, length, room, model=None):
    """The region inside the wall, seen from above, holes filled. It is the union of
    - each hair row's exact cut, offset by the hair length (where the wall stands in a plain case),
    - the whole band of hair rows seen from above, offset by a little less than the hair length,
      for anything sticking out between the rows,
    - everything from the bed to the top of the wall seen from above, offset by `room` and a
      little more, because the wall stands on the bed and must not run through the model below.
    The pictures from above are worked out in pixels, so they are offset by a pixel or two more
    or less, whichever keeps the wall clear of the model."""
    import cv2
    import shapely

    exact = _sections(cut).buffer(length, quad_segs=32)
    xy_lo, xy_hi = vertices[:, :2].min(axis=0), vertices[:, :2].max(axis=0)
    margin = length + room + 5
    size = float((xy_hi - xy_lo).max()) + 2 * margin
    res = max(.1, size / 3000)
    origin = xy_lo - margin
    shape = tuple(np.ceil((xy_hi - xy_lo + 2 * margin) / res).astype(int)[::-1] + 1)
    band, below = (_kept(model and (model, "shadow", slab, tuple(origin), res, shape),
                         lambda slab=slab: _shadows(vertices, faces, zmin, zmax, [slab], origin, res, shape)[0])
                   for slab in [(float(z.min()) - height / 2, float(z.max()) + height / 2), (bed, top)])

    def distance(mask):
        return cv2.distanceTransform((~mask).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)

    region = (distance(band) <= length / res - 1.5) | (distance(below) <= room / res + 1.5)
    loose = _polygons(region, origin, res)
    inner = shapely.union_all([exact, loose.buffer(res), shapely.Polygon()])
    parts = getattr(inner, "geoms", [inner])
    return shapely.union_all([shapely.Polygon(p.exterior) for p in parts if p.geom_type == "Polygon" and not p.is_empty])


def _shadows(vertices, faces, zmin, zmax, slabs, origin, res, shape):
    """For each (low, high), the pixels the model covers between those heights seen from above,
    holes filled. Every edge, cut to the heights, and the cuts at both heights are drawn; whatever
    the outside cannot reach without crossing a line is covered. Drawn lines are 8-connected and
    the outside spreads 4-connected, so it cannot slip through a line."""
    import cv2

    # Each edge of a closed model appears once with its corners in increasing order.
    a = np.concatenate([faces[:, i][faces[:, i] < faces[:, (i + 1) % 3]] for i in range(3)])
    b = np.concatenate([faces[:, (i + 1) % 3][faces[:, i] < faces[:, (i + 1) % 3]] for i in range(3)])
    za, zb = vertices[a, 2], vertices[b, 2]
    pa, pb = vertices[a, :2], vertices[b, :2]
    # An edge no longer than a pixel each way is drawn by its two corners' pixels alone.
    short = np.abs(pb - pa).max(axis=1) <= res
    cell = np.rint((vertices[:, :2] - origin) / res).astype(np.int64)
    masks = []
    for low, high in slabs:
        image = np.zeros(shape, dtype=np.uint8)
        inside = (vertices[:, 2] >= low) & (vertices[:, 2] <= high)
        image[np.clip(cell[inside, 1], 0, shape[0] - 1), np.clip(cell[inside, 0], 0, shape[1] - 1)] = 1
        touch = (np.maximum(za, zb) >= low) & (np.minimum(za, zb) <= high)
        whole = (za >= low) & (za <= high) & (zb >= low) & (zb <= high)
        pick = np.flatnonzero(touch & ~(whole & short))
        rise = zb[pick] - za[pick]
        flat = np.abs(rise) < 1e-12
        safe = np.where(flat, 1, rise)
        t0, t1 = (low - za[pick]) / safe, (high - za[pick]) / safe
        t_lo = np.where(flat, 0, np.clip(np.minimum(t0, t1), 0, 1))
        t_hi = np.where(flat, 1, np.clip(np.maximum(t0, t1), 0, 1))
        d = pb[pick] - pa[pick]
        _draw(image, pa[pick] + t_lo[:, None] * d, pa[pick] + t_hi[:, None] * d, origin, res)
        for h in (low, high):
            cut = _slice(vertices, faces, zmin, zmax, np.array([h]))
            _draw(image, cut["start"], cut["end"], origin, res)
        mask = np.zeros((shape[0] + 2, shape[1] + 2), dtype=np.uint8)
        cv2.floodFill(image, mask, (0, 0), 2, flags=4)
        masks.append(image != 2)
    return masks


def _draw(image, p, q, origin, res, chunk=2_000_000):
    """Mark the pixels along each segment, sampled no more than a pixel apart."""
    for s in range(0, len(p), chunk):
        a = (p[s:s + chunk] - origin) / res
        b = (q[s:s + chunk] - origin) / res
        many = np.ceil(np.abs(b - a).max(axis=1)).astype(np.int64) + 1
        which = np.repeat(np.arange(len(a)), many)
        t = (np.arange(many.sum()) - np.repeat(np.cumsum(many) - many, many)) / np.maximum(many - 1, 1)[which]
        points = np.rint(a[which] + t[:, None] * (b[which] - a[which])).astype(np.int64)
        image[np.clip(points[:, 1], 0, image.shape[0] - 1), np.clip(points[:, 0], 0, image.shape[1] - 1)] = 1


def _polygons(mask, origin, res):
    """The outlines of a pixel mask as polygons, through the outer pixels' centres."""
    import cv2
    import shapely

    found, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    shapes = []
    for c in found:
        xy = c[:, 0, :].astype(np.float64) * res + origin
        if len(xy) >= 3:
            shapes.append(shapely.make_valid(shapely.Polygon(xy)))
        else:
            shapes.append(shapely.MultiPoint(xy).buffer(res))
    return shapely.union_all(shapes) if shapes else shapely.Polygon()


def _boundary(region):
    """The outline of a region as an (M, 2, 2) array of segments."""
    import shapely

    lines = []
    for ring in shapely.get_rings(shapely.get_parts(region)):
        xy = np.asarray(ring.coords)[:, :2]
        lines.append(np.stack([xy[:-1], xy[1:]], axis=1))
    return np.concatenate(lines) if lines else np.zeros((0, 2, 2))


def _rays(region, origin, direction, reach):
    """How far each ray goes before it first meets the region's outline (inf when not within reach).
    Each ray is looked up in pieces a few millimetres long: a whole diagonal ray's box would take
    in most of the outline. The hit itself is worked out exactly for every edge a piece's box meets."""
    import shapely

    edges = _boundary(region)
    out = np.full(len(origin), np.inf)
    if not len(edges) or not len(origin):
        return out
    cuts = max(1, math.ceil(reach / 5))
    t = np.linspace(0, reach, cuts + 1)
    a = origin[:, None, :] + direction[:, None, :] * t[None, :-1, None]
    b = origin[:, None, :] + direction[:, None, :] * t[None, 1:, None]
    pieces = shapely.linestrings(np.stack([a.reshape(-1, 2), b.reshape(-1, 2)], axis=1))
    piece, edge = shapely.STRtree(shapely.linestrings(edges)).query(pieces)
    ray = piece // cuts
    pair = np.unique(ray * len(edges) + edge)
    ray, edge = pair // len(edges), pair % len(edges)
    p, e = edges[edge, 0], edges[edge, 1] - edges[edge, 0]
    d, r = direction[ray], origin[ray]

    def cross(u, v):
        return u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]

    below = cross(d, e)
    ok = np.abs(below) > 1e-12
    below = np.where(ok, below, 1)
    along = cross(p - r, e) / below
    at = cross(p - r, d) / below
    hit = ok & (along > 1e-9) & (along <= reach) & (at >= -1e-9) & (at <= 1 + 1e-9)
    np.minimum.at(out, ray[hit], along[hit])
    return out


def _into_body(d, at, span):
    """Which strands `at`, from where they clear their own skin to the wall, would touch the model
    in their row: the cut at the row, a quarter layer up and down and just beyond the bar's top
    and bottom; and from ROOT_LINES further on, the middle of the layer above and the layer below.
    Each against a strip a margin wider than the bar, looked up in pieces a few millimetres long
    (a long diagonal strip's box would take in most of its row). Rows are moved far apart
    sideways so one tree answers for all of them; the skin is kept in the draft, so planning an
    area again beside another does not slice again."""
    import shapely

    if not len(at):
        return np.zeros(0, dtype=bool)
    vertices, z, height, width = d["vertices"], d["z"], d["height"], d["width"]
    apart = float(np.ptp(vertices[:, 0]) + 4 * MAX_SPAN_MM + 10)
    shift = np.zeros((len(z), 2))
    shift[:, 0] = np.arange(len(z)) * apart
    if d["skin"] is None:
        def skin(offsets, cuts):
            cuts = cuts + [_slice(vertices, d["faces"], d["zmin"], d["zmax"], z + dz) for dz in offsets]
            starts, ends, levels = (np.concatenate([c[k] for c in cuts]) for k in ("start", "end", "level"))
            return shapely.STRtree(shapely.linestrings(np.stack([starts + shift[levels], ends + shift[levels]], axis=1)))

        d["skin"] = (skin((-height / 2 - TOUCH_MM, -height / 4, height / 4, height / 2 + TOUCH_MM), [d["cut"]]),
                     skin((-height, height), []))
    roots, direction, clear, level = d["roots"][at], d["direction"][at], d["clear"][at], d["level"][at]
    side = np.column_stack([-direction[:, 1], direction[:, 0]]) * (width / 2 + MARGIN_MM)
    hit = clear >= span
    for tree, start in zip(d["skin"], (clear, clear + ROOT_LINES * width)):
        near, far = roots + direction * start[:, None], roots + direction * span[:, None]
        near, far = near + shift[level], far + shift[level]
        cuts = np.maximum(1, np.ceil(np.linalg.norm(far - near, axis=1) / 5)).astype(np.int64)
        which = np.repeat(np.arange(len(near)), cuts)
        k = (np.arange(cuts.sum()) - np.repeat(np.cumsum(cuts) - cuts, cuts)) / cuts[which]
        a = near[which] + (far - near)[which] * k[:, None]
        b = a + ((far - near) / cuts[:, None])[which]
        edge = side[which]
        strips = shapely.polygons(np.stack([a - edge, b - edge, b + edge, a + edge, a - edge], axis=1))
        if len(tree.geometries):
            hit[which[tree.query(strips, predicate="intersects")[0]]] = True
    return hit


def _crossings(roots, direction, span, level, apart):
    """Strands that come closer than `apart` (centre to centre) to one kept before them in the
    same row: where the skin curves inwards, strands converge and would print as one blob or
    cross with no clear bridge. Kept in order round the row, so every other one survives."""
    import shapely

    lost = np.zeros(len(roots), dtype=bool)
    if len(roots) < 2:
        return lost
    shift = np.zeros((len(roots), 2))
    shift[:, 0] = level * float(np.ptp(roots[:, 0]) + 4 * MAX_SPAN_MM + 10)
    lines = shapely.linestrings(np.stack([roots + shift, roots + shift + direction * span[:, None]], axis=1))
    i, j = shapely.STRtree(lines).query(lines, predicate="dwithin", distance=apart - 1e-6)
    pair = i < j
    i, j = i[pair], j[pair]
    if not len(i):
        return lost
    later = {}
    for a, b in zip(i.tolist(), j.tolist()):
        later.setdefault(b, []).append(a)
    for b in sorted(later):
        if any(not lost[a] for a in later[b]):
            lost[b] = True
    return lost


def _parts(region):
    """The polygons a region is made of, in a fixed order."""
    import shapely

    return [g for g in shapely.get_parts(region) if g.geom_type == "Polygon" and not g.is_empty and g.area > 0]


def _wall(inner, tips, thickness, height, outline=None):
    """The wall round the inside region, whether it is a closed ring, and which strands' ends
    are on it. It starts as a band `thickness` wide round the inside, kept where the strands end
    (a beard needs only the stretch in front of the chin); then each ring of it is either printed
    whole or as stretches with legs, as PAINTED_SHARE, CLOSE_SHARE, TALL and LEG_SHARE say.
    `outline` is the model's outline at the hair rows (_outline), or None."""
    import shapely
    from scipy.spatial import cKDTree

    full = inner.buffer(thickness) - inner
    if len(tips) > 1:
        apart = cKDTree(tips).query(tips, k=2)[0][:, 1]
        reach = max(3.0, 1.5 * float(np.percentile(apart, 90)))
    else:
        reach = 3.0
    # One end per small square is enough to say where the wall is needed; tens of thousands of
    # circles would take seconds to join. The squares' size is added to the reach.
    cell = reach / 4
    _, one = np.unique(np.floor(tips / cell).astype(np.int64), axis=0, return_index=True)
    near = full & shapely.MultiPoint(tips[one]).buffer(reach + cell * 1.5)
    rings, pieces = _parts(full), _parts(near)
    points = shapely.points(tips)
    # Each strand ends on the inside edge of the stretch round its own end; a stretch no strand
    # ends on (a corner of a circle reaching round onto another side) is not needed.
    tipped = np.zeros(len(pieces), dtype=bool)
    if pieces:
        _, hit = shapely.STRtree(pieces).query(points, predicate="dwithin", distance=1e-6)
        tipped[hit] = True
    ring_of = np.full(len(pieces), -1)
    if pieces and rings:
        piece, ring = shapely.STRtree(rings).query([p.representative_point() for p in pieces], predicate="intersects")
        ring_of[piece] = ring
    out, closed = [], True
    for r, ring in enumerate(rings):
        mine = [pieces[k] for k in np.flatnonzero(tipped & (ring_of == r))]
        if not mine:
            continue
        stretch = shapely.union_all(mine)
        gaps = _parts(ring - stretch)
        fill = []
        if gaps:
            tree = shapely.STRtree(mine)
            for g in gaps:
                beside = tree.query(g, predicate="dwithin", distance=1e-6)
                if len(beside) and g.area <= min(mine[k].area for k in beside):
                    fill.append(g)
        joined = shapely.union_all([stretch, *fill])
        lengths = [q.area / thickness for q in _parts(joined)]
        whole = (_painted(ring, outline) >= PAINTED_SHARE
                 or joined.area >= CLOSE_SHARE * ring.area or ring.area - joined.area < 1e-6
                 or any(MIN_WALL_MM <= length < height / TALL for length in lengths))
        if whole:
            out.append(ring)
            continue
        closed = False
        for q, length in zip(_parts(joined), lengths):
            if length >= MIN_WALL_MM:
                out.append(shapely.union_all([q, *_legs(q, ring, inner, thickness, LEG_SHARE * height)]))
    if not out:
        return shapely.Polygon(), False, np.zeros(len(tips), dtype=bool)
    region = shapely.union_all(out) - inner
    return region, closed, shapely.dwithin(points, region, 1e-6)


def _painted(ring, outline):
    """The share of the model's outline inside a ring of wall that is painted."""
    import shapely

    if outline is None:
        return 0.0
    middle, length, painted = outline
    inside = shapely.contains_xy(shapely.Polygon(ring.exterior), middle[:, 0], middle[:, 1])
    total = float(length[inside].sum())
    return float(length[inside & painted].sum()) / total if total > 0 else 0.0


def _legs(piece, ring, inner, thickness, length):
    """A leg at each end of a stretch of wall: as thick as the wall, from its middle straight out
    away from the shape, `length` beyond its outside face. The ends are where the stretch's
    outline leaves the ring's own edges."""
    import shapely

    if length <= 0:
        return []
    caps = shapely.line_merge(shapely.difference(piece.exterior, ring.boundary.buffer(thickness / 20)))
    legs = []
    for cap in shapely.get_parts(caps):
        if cap.geom_type != "LineString" or cap.length < thickness / 4:
            continue
        xy = np.asarray(cap.coords)[:, :2]
        a, b = xy[0], xy[-1]
        if inner.distance(shapely.Point(a)) > inner.distance(shapely.Point(b)):
            a, b = b, a
        out = b - a
        size = float(np.linalg.norm(out))
        if size < 1e-9:
            continue
        out /= size
        mid = np.asarray(cap.interpolate(.5, normalized=True).coords)[0, :2]
        line = shapely.LineString([mid - out * thickness / 2, mid + out * (thickness / 2 + length)])
        legs.append(line.buffer(thickness / 2, cap_style="flat"))
    return legs


def _contours(region):
    """Every outline of a region (outer edges and holes) as plain lists of [x, y]."""
    import shapely

    return [np.asarray(r.coords)[:-1, :2].tolist() for r in shapely.get_rings(shapely.get_parts(region))]


def wall_solid(p):
    """The wall as a solid: its outline from above, standing on the bed up to above the top row."""
    from engine.text_mesh import filled        # manifold3d 3 and 4 name the fill rule differently

    low, high = p["wall"]
    contours = [np.asarray(c, dtype=np.float64) for c in p["wall_rings"]]
    return filled(contours, "even_odd").extrude(float(high[2] - low[2])).translate([0, 0, float(low[2])])


def _boxes(starts, axes, lengths, half, height, tall=None):
    """Thin boxes as one solid, each from its start along its horizontal axis, `half` to each side
    and a layer tall. Boxes that are apart go straight into one mesh: joining twenty thousand of
    them one by one takes far longer than everything else. Only boxes that come near another in
    their row (inside the body, at a sharp corner) are joined by a real union, so the solid is
    never one that overlaps itself. `tall` makes them taller than a layer, centred the same."""
    import manifold3d as m
    import shapely

    row_height, height = height, tall or height
    n = len(starts)
    side = np.column_stack([-axes[:, 1], axes[:, 0], np.zeros(n)])
    # Boxes in different rows are a layer or more apart. In one row a box lies within `half` of
    # its centre line, so two whose centre lines are more than twice that apart cannot touch.
    row = np.unique(np.round(starts[:, 2] / row_height).astype(np.int64), return_inverse=True)[1]
    shift = np.zeros((n, 2))
    shift[:, 0] = row * float(np.ptp(starts[:, 0]) + 2 * lengths.max() + 10)
    lines = shapely.linestrings(np.stack([starts[:, :2] + shift,
                                          starts[:, :2] + shift + axes[:, :2] * lengths[:, None]], axis=1))
    i, j = shapely.STRtree(lines).query(lines, predicate="dwithin", distance=2 * half + 1e-4)
    near = np.zeros(n, dtype=bool)
    near[i[i != j]] = True
    unit = m.Manifold.cube([1, 1, 1]).to_mesh()
    corner, tri = np.asarray(unit.vert_properties, dtype=np.float64)[:, :3], np.asarray(unit.tri_verts)
    alone = np.flatnonzero(~near)
    v = (starts[alone, None, :]
         + axes[alone, None, :] * (corner[None, :, 0:1] * lengths[alone, None, None])
         + side[alone, None, :] * ((corner[None, :, 1:2] - .5) * 2 * half)
         + np.array([0, 0, 1.0]) * ((corner[None, :, 2:3] - .5) * height))
    f = tri[None] + (np.arange(len(alone)) * len(corner))[:, None, None]
    solids = []
    if len(alone):
        solids.append(m.Manifold(m.Mesh(vert_properties=np.ascontiguousarray(v.reshape(-1, 3), dtype=np.float32),
                                        tri_verts=np.ascontiguousarray(f.reshape(-1, 3), dtype=np.uint32))))
    together = []
    for k in np.flatnonzero(near):
        box = m.Manifold.cube([float(lengths[k]), 2 * half, height]).translate([0, -half, -height / 2])
        together.append(box.transform(np.column_stack((axes[k], side[k], [0, 0, 1.0], starts[k]))))
    if together:
        solids.append(m.Manifold.batch_boolean(together, m.OpType.Add))
    if len(solids) == 1:
        return solids[0]
    # The bars standing alone never touch the ones joined together, so they can be put side by side;
    # manifold3d 4 took compose away, and a union gives the same solid there.
    compose = getattr(m.Manifold, "compose", None)
    return compose(solids) if compose else m.Manifold.batch_boolean(solids, m.OpType.Add)


def _split(solid):
    """A Manifold solid's mesh, which separate piece each triangle is in, and each piece's bounds
    (2, 3) and volume, from the triangles' connections (as fur.pieces)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    out = solid.to_mesh()
    vertices = np.asarray(out.vert_properties)[:, :3].astype(np.float64)
    tri = np.asarray(out.tri_verts, dtype=np.int64)
    if not len(tri):
        return vertices, tri, np.zeros(0, dtype=np.int64), np.zeros((0, 2, 3)), np.zeros(0)
    edges = (np.r_[tri[:, 0], tri[:, 1]], np.r_[tri[:, 1], tri[:, 2]])
    graph = coo_matrix((np.ones(len(edges[0]), dtype=bool), edges), shape=(len(vertices),) * 2)
    _, label = connected_components(graph, directed=False)
    _, piece = np.unique(label[tri[:, 0]], return_inverse=True)
    count = piece.max() + 1
    corners = vertices[tri]
    low, high = np.full((count, 3), np.inf), np.full((count, 3), -np.inf)
    np.minimum.at(low, piece, corners.min(axis=1))
    np.maximum.at(high, piece, corners.max(axis=1))
    volume = np.bincount(piece, np.einsum("ij,ij->i", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])) / 6,
                         minlength=count)
    return vertices, tri, piece, np.stack([low, high], axis=1), volume


def _solid(vertices, tri):
    """A Manifold from some of another's triangles: whole pieces of it, so still closed."""
    import manifold3d as m

    used, tri = np.unique(tri, return_inverse=True)
    return m.Manifold(m.Mesh(vert_properties=np.ascontiguousarray(vertices[used], dtype=np.float32),
                             tri_verts=np.ascontiguousarray(tri.reshape(-1, 3), dtype=np.uint32)))


def _touched(common, starts, axes, lengths, half, tall, volumes=False):
    """Which boxes (as `_boxes` makes them, `tall` high) a solid that overlaps them has volume in,
    or with `volumes`, how much of its volume each has. Every corner of that solid lies on or in
    the box it came from, so each piece is put down to the boxes its corners are in. Boxes in
    different rows must be apart in height."""
    import shapely

    total = np.zeros(len(starts))
    vertices, tri, piece, _, volume = _split(common)
    real = np.flatnonzero(volume > (0 if volumes else 1e-7))
    if not len(real):
        return total if volumes else total > 0
    corner = np.zeros(len(vertices), dtype=np.int64) - 1
    keep = np.isin(piece, real)
    corner[tri[keep].ravel()] = np.repeat(piece[keep], 3)
    at_vertex = np.flatnonzero(corner >= 0)
    points = vertices[at_vertex]
    rows, row = np.unique(np.round(starts[:, 2], 6), return_inverse=True)
    if len(rows) > 1:
        at = np.clip(np.searchsorted(rows, points[:, 2]), 1, len(rows) - 1)
        at = np.where(np.abs(points[:, 2] - rows[at - 1]) <= np.abs(points[:, 2] - rows[at]), at - 1, at)
    else:
        at = np.zeros(len(points), dtype=np.int64)
    inside = np.abs(points[:, 2] - rows[at]) <= tall / 2 + 1e-4
    apart = float(np.ptp(starts[:, 0]) + 2 * lengths.max() + 10)
    side = np.column_stack([-axes[:, 1], axes[:, 0]]) * half
    a = starts[:, :2] + row[:, None] * [apart, 0]
    b = a + axes[:, :2] * lengths[:, None]
    strips = shapely.polygons(np.stack([a - side, b - side, b + side, a + side, a - side], axis=1))
    shifted = points[inside, :2] + at[inside, None] * [apart, 0]
    found, which = shapely.STRtree(strips).query(shapely.points(shifted), predicate="dwithin", distance=1e-3)
    # Each piece once per box it is in.
    pair = np.unique(np.column_stack([corner[at_vertex[inside][found]], which]), axis=0)
    np.add.at(total, pair[:, 1], volume[pair[:, 0]])
    return total if volumes else total > 1e-7


def _drop(p, keep, reason):
    """Leave out of the plan the strands `keep` turns away, and count them under `reason`."""
    lost = int(np.sum(~keep))
    if not lost:
        return
    p["dropped"][reason] += lost
    for key in ("roots", "tips", "clear_mm"):
        p[key] = np.asarray(p[key])[keep]
    if len(p["roots"]):
        span = np.linalg.norm(p["tips"] - p["roots"], axis=1)
        p["span_mm"] = [float(span.min()), float(span.max())]
        p["rows"] = len(np.unique(p["roots"][:, 2]))
        p["per_cm2"] = float(len(p["roots"]) / p["cm2"])


def build(p, body, occupied, wall=None):
    """Bars and the wall as solids. The plan decided in 2D; this checks in 3D that the wall is clear,
    that each bridge's path is clear with an empty layer above and below, and that each bar is one
    piece from the skin to the wall. A strand that fails is left out of the plan itself (`p` is
    changed, and the strands are counted in its `dropped`); the area is refused only when none is
    left, in words that say what is in the way. `wall` is the wall another area built, when this
    one shares it (p["wall_with"]): `occupied` must not hold it, as these strands end in it."""
    import manifold3d as m
    from scipy.spatial import cKDTree

    def common(a, b):
        both = a ^ b
        if both.status() != m.Error.NoError:
            raise ValueError("Could not check the hair path. Repair the model first.")
        return both

    if wall is None:
        wall = wall_solid(p)
        if wall.status() != m.Error.NoError or wall.is_empty():
            raise ValueError("Could not make the hair wall. Paint a larger area or change the hair length.")
        if common(wall, occupied).volume() > 1e-7:
            raise ValueError("The removable wall runs into the model or another fur area. Make the hair longer "
                             "or shorter, or leave more room between this area and the others.")
    width, height = p["line_mm"], p["layer_mm"]
    others = occupied is not body

    def axes_of():
        axes = p["tips"] - p["roots"]
        span = np.linalg.norm(axes, axis=1)
        return axes / span[:, None], span

    # A partial obstruction can notch a line without splitting it: check the bar's whole
    # cross-section from where it clears its own skin to the wall, a touch above and below; and
    # from ROOT_LINES further on, up to the middle of the layer above and below, which the slicer
    # would print onto it. Rows are two layers apart or more, so paths that tall meet the next
    # row's: alternate rows are checked apart.
    axes, span = axes_of()
    clear = np.asarray(p["clear_mm"], dtype=np.float64)
    row = np.unique(np.round(p["roots"][:, 2], 6), return_inverse=True)[1]
    by_body = np.zeros(len(span), dtype=bool)
    by_area = np.zeros(len(span), dtype=bool)
    every = np.arange(len(span))
    for pick, start, tall in ((every, clear, height + 2 * TOUCH_MM),
                              (every[row % 2 == 0], clear + ROOT_LINES * width, 2 * height + 2 * TOUCH_MM),
                              (every[row % 2 == 1], clear + ROOT_LINES * width, 2 * height + 2 * TOUCH_MM)):
        if not len(pick):
            continue
        args = (p["roots"][pick] + axes[pick] * start[pick, None], axes[pick], span[pick] - start[pick])
        paths = _boxes(*args, width / 2, height, tall)
        by_body[pick] |= _touched(common(paths, body), *args, width / 2, tall)
        if others:
            by_area[pick] |= _touched(common(paths, occupied), *args, width / 2, tall)
    by_area &= ~by_body
    _drop(p, ~by_body, "body")
    _drop(p, ~by_area[~by_body], "areas")
    if not len(p["roots"]):
        raise ValueError(_nothing_left(p["dropped"]))

    axes, span = axes_of()
    roots, tips = p["roots"], p["tips"]
    clear = np.asarray(p["clear_mm"], dtype=np.float64)
    embed = width
    bars = _boxes(roots - axes * embed, axes, span + embed + INTO_WALL * width, width / 2, height)
    exposed = bars - body
    if exposed.status() != m.Error.NoError or exposed.is_empty():
        raise ValueError("Could not attach the hair to this body.")
    # Each strand must be one piece from the skin all the way into the wall: a second surface in
    # the gap splits it or cuts one of its ends short, and two bars that meet outside the body are
    # one piece. Crumbs, where a bar's embedded start pokes out through uneven skin, are no strand
    # and are left off the solid.
    vertices, tri, piece, boxes, volumes = _split(exposed)
    ends = tips + axes * INTO_WALL * width
    expected = (roots + ends) / 2
    full = span + INTO_WALL * width
    # Rows are a layer or more apart: weigh height heavily so a piece only matches its own row.
    scale = np.array([1, 1, 10.0])
    gap, which = cKDTree(expected * scale).query(boxes.mean(axis=1) * scale)
    crumb = volumes < np.maximum(CRUMB_MM3, CRUMB_SHARE * width * height * full[which])
    # The exposed bar starts where it leaves the skin, which is within `clear` of the root.
    good = (~crumb & (gap <= .75 * width + clear[which] / 2)
            & (np.abs(volumes / (width * height) - full[which]) <= .5 * width + clear[which]))
    pieces_of = np.bincount(which[~crumb], minlength=len(roots))
    sound = np.zeros(len(roots), dtype=bool)
    sound[which[good]] = True
    sound &= pieces_of == 1
    kept_piece = ~crumb & sound[which]
    _drop(p, sound, "body")
    if not len(p["roots"]):
        raise ValueError(_nothing_left(p["dropped"]))
    if not kept_piece.all():
        exposed = _solid(vertices, tri[kept_piece[piece]])
        if exposed.status() != m.Error.NoError or exposed.is_empty():
            raise ValueError("Could not attach the hair to this body.")
    if others:
        # Near its root a bar is not covered by the path check: another area's spike rooted
        # beside it would run into it there.
        axes, span = axes_of()
        starts = p["roots"] - axes * embed
        lengths = span + embed + INTO_WALL * width
        # The bars meet the body where they leave the skin, and rounding leaves slivers there: what
        # counts is volume in another area, beyond what is in the body.
        args = (starts, axes, lengths, width / 2, height)
        hit = (_touched(common(exposed, occupied), *args, volumes=True)
               - _touched(common(exposed, body), *args, volumes=True)) > 1e-7
        if hit.any():
            vertices, tri, piece, boxes, _ = _split(exposed)
            owner = _touched_pieces(boxes, starts, axes, lengths)
            _drop(p, ~hit, "areas")
            if not len(p["roots"]):
                raise ValueError(_nothing_left(p["dropped"]))
            exposed = _solid(vertices, tri[~hit[owner][piece]])
    return exposed, wall


def _touched_pieces(boxes, starts, axes, lengths):
    """The bar each separate piece of the bars belongs to: the one whose middle is nearest its own."""
    from scipy.spatial import cKDTree

    scale = np.array([1, 1, 10.0])
    middle = starts + axes * (lengths / 2)[:, None]
    return cKDTree(middle * scale).query(boxes.mean(axis=1) * scale)[1]
