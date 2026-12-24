"""
How thick are this model's walls, and making the ones that are too thin thick enough
to print.

A filament printer lays down lines one nozzle wide. A wall thinner than that is not
printed at all — the slicer quietly drops it — and one thinner than two lines is a
single strand that snaps when the part is picked off the bed. Models made for
rendering never had to care, so a downloaded figure arrives with paper-thin cloaks,
hollow shells a few tenths of a millimetre thick and fins that will simply vanish.

**Measuring.** From the centre of every face a ray is fired straight into the solid,
and the distance to where it comes out the other side is the wall there. Two things
make that honest rather than merely fast:

* The distance is taken to the *plane* of the face that was struck, in double
  precision. Embree finds the face in single precision, and its own hit location
  carries that rounding; a 0.3 mm wall should not read 0.2997 or 0.3004 depending
  on where it sits in the model.
* Only a hit on a surface that faces roughly back the way the ray came counts as the
  far side of a wall. A ray leaving a curved surface can clip a neighbouring facet of
  that same surface on its way in, and reporting that as a 0.001 mm wall would mark
  every sphere in the world as unprintable. Such hits face the same way as the start
  and are stepped past. A far side met at a glancing angle (more than 60 degrees off
  facing straight back) is not measured at all: the ray has left the solid through a
  sloping face, the distance it travelled overstates the wall by more than double,
  and anything beyond that point is air.

It needs a closed surface whose faces all point outwards: on a mesh with holes or
mixed winding "inward" is undefined, and the rays come back with the gap to a
neighbouring surface, read confidently as a wall. Such a mesh is refused with a
sentence saying what to do, not measured.

**Thickening.** Only vertices move — the faces array, and so every per-face colour
and the face order, is exactly what it was. Each thin face, and the face its ray
struck on the far side, is pushed outward along its own normal by half the shortfall,
so the wall grows equally from both sides and stays centred where it was modelled.
One Thicken adds at most one step (half the limit, one nozzle line) to any wall, so a
spike stays a spike rather than becoming a stub; pressing it again adds the next.
The push is evened out between neighbouring points, because faces side by side on a
sculpted surface measure quite differently and following each one crumples it, and
around the moved patch it eases out over a few times its own size, so there is no
ledge where the thickened part meets the rest. Before a vertex is moved, a ray is
fired along its path; if another surface is in the way, the move is cut short rather
than driven through it, because two walls pushed into one another is a
self-intersecting mesh no slicer will trust.

After every pass the result is re-measured and checked: no face may have turned over,
the volume may only grow, and nothing may be thinner than before. A pass that fails is
retried at half the step, and if that fails too the work stops and says why — the
model is never handed back worse than it came in.
"""
import contextlib

import numpy as np
import trimesh

from engine import cut as CUT
from engine import i18n
from engine import memory as MEM

# A struck surface counts as the far side of the wall only when it faces within 60
# degrees of straight back along the ray. Beyond that the ray length overstates the
# true wall by more than 2x (1 / cos 60), which is too wrong to report as a number.
OPPOSED_COS = 0.5
MAX_RECASTS = 6                 # same-facing hits stepped past before a ray gives up
TARGET_MARGIN = 0.03            # aim 3 % past the limit, so rounding lands on the right side
REPRESENTATIVE_POINTS = 12
TAPER_RINGS = 6                 # neighbour rings the displacement is spread over
TAPER_REACH = 6.0               # the fade runs this many times the largest move from the patch
SMOOTH_ROUNDS = 6               # rounds of evening out the move between neighbours
# One Thicken adds at most this share of the limit to any wall. Half the limit is one
# nozzle line: enough for a wall to print at all, without turning every spike and claw
# into a blunt stub in one step. Pressing Thicken again adds the next step.
GENTLE_SHARE = 0.5
# ...and no point travels further than this many steps in one Thicken: a whole step
# when the other side of the wall has no room, plus the corner correction.
TOTAL_MOVE_SHARE = 1.5
EDGE_ON_COS = 0.05              # a surface met within 3 degrees of edge-on is not in the way
MAX_HALVINGS = 3
MAX_HOLDS = 6                   # rounds of holding objecting places still before shrinking a pass
# A pass may leave this much newly thin surface for every part it fixes. On a sculpted
# model of millions of faces a handful of rays always land differently after a move;
# demanding none at all meant such a model was never thickened.
HARM_SHARE = 0.02
# Rays, and faces compared, this many at a time: the answers are the same, and five million
# at once held a gigabyte of working arrays for the whole of the step.
BLOCK = 500_000
# What the work holds at its fullest, per face, over what was held when it began (measured on
# models of 0.6 to 5 million faces, and rounded up).
MEASURE_BYTES, THICKEN_BYTES = 350, 850


# --------------------------------------------------------------------------- preparing
def _prepare(mesh):
    """
    The mesh as the measurement needs to see it, or the reason it cannot.

    Vertices that sit at the same place are joined first. A model loaded with its
    texture seams split has two copies of every seam vertex; it is closed in every
    sense that matters for a wall, but counted as open, and when thickening it the
    two copies would move apart and tear the seam open. Joining them keeps the face
    order intact — only the vertex numbering changes — so everything maps straight back.
    """
    if mesh is None or len(getattr(mesh, "faces", ())) == 0 or len(mesh.vertices) == 0:
        return None, None, i18n.t("engine.wall_thickness.no_model")
    vertices = np.asarray(mesh.vertices, np.float64)
    faces = np.asarray(mesh.faces, np.int64)
    digits = trimesh.util.decimal_to_digits(trimesh.tol.merge)
    unique, inverse = trimesh.grouping.unique_rows(vertices, digits=digits)
    joined = trimesh.Trimesh(vertices=vertices[unique], faces=inverse[faces], process=False)

    closed, consistent = joined.is_watertight, joined.is_winding_consistent
    _lighten(joined)                                   # the edge tables were only for that question
    if not closed:
        return None, None, i18n.t("engine.wall_thickness.open")
    if not consistent:
        return None, None, i18n.t("engine.wall_thickness.mixed")
    if not _volume(joined) > 0:
        return None, None, i18n.t("engine.wall_thickness.inside_out")
    return joined, inverse, None


def _lighten(mesh):
    """Drop what trimesh and the ray-caster worked out about a mesh. Either is worked out again if asked for."""
    mesh._cache.clear()
    with contextlib.suppress(AttributeError):          # trimesh's own ray-caster keeps none
        mesh.ray._cache.clear()


def _step(mesh):
    # Rays leave a little inside the surface. Too little and single-precision rounding
    # lets one strike the triangle it left; the offset scales with the model so it
    # means the same thing on a 5 mm part and a 500 mm one.
    return max(1e-4, float(mesh.scale) * 1e-5)


def _face_geometry(mesh):
    return _triangles(np.asarray(mesh.vertices, np.float64)[np.asarray(mesh.faces, np.int64)])


def _triangles(corners):
    """(corners, unit normals, areas, which have an area) of triangles given by their corners."""
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    length = np.linalg.norm(cross, axis=1)
    usable = length > 1e-14
    normals = np.zeros_like(cross)
    normals[usable] = cross[usable] / length[usable, None]
    return corners, normals, length * 0.5, usable


def _volume(mesh):
    """`mesh.volume` to the last bit, without the ten arrays trimesh fills to work it out."""
    corners = np.asarray(mesh.vertices, np.float64)[np.asarray(mesh.faces, np.int64)]
    a, b = corners[:, 1, 1:] - corners[:, 0, 1:], corners[:, 2, 1:] - corners[:, 1, 1:]
    return float((corners[:, :, 0].sum(axis=1) * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])).sum() / 6.0)


# --------------------------------------------------------------------------- measuring
def _survey(mesh, rows=None):
    """
    Wall thickness under each face in `rows` (all faces when None).

    Returns (thickness, far_face, area), each of length F; thickness is NaN, and
    far_face -1, wherever a face was not measured.
    """
    corners, normals, area, usable = _face_geometry(mesh)
    count = len(corners)
    thickness = np.full(count, np.nan)
    far_face = np.full(count, -1, np.int64)
    rows = np.arange(count) if rows is None else np.asarray(rows, np.int64)
    rows = rows[usable[rows]]                          # a face with no area has no direction
    if not len(rows):
        return thickness, far_face, area

    for at in range(0, len(rows), BLOCK):
        _survey_rows(mesh, rows[at:at + BLOCK], corners, normals, thickness, far_face)
    return thickness, far_face, area


def _survey_rows(mesh, rows, corners, normals, thickness, far_face):
    """`_survey` for these faces, written into `thickness` and `far_face`."""
    step = _step(mesh)
    centre = corners[rows].mean(axis=1)
    direction = -normals[rows]
    origin = centre + direction * step
    first_corner = corners[:, 0]
    pending = np.arange(len(rows))

    for _ in range(MAX_RECASTS):
        if not len(pending):
            break
        struck = np.asarray(mesh.ray.intersects_first(origin[pending], direction[pending]), np.int64)
        hit = struck >= 0                              # a miss leaves the face unmeasured
        pending, struck = pending[hit], struck[hit]
        far_normal = normals[struck]
        facing = np.einsum("ij,ij->i", far_normal, direction[pending])
        # Distance to the struck face's plane, in double precision, measured from the
        # face centre rather than from wherever this ray was last restarted.
        safe = np.where(np.abs(facing) > 1e-9, facing, np.nan)
        along = np.einsum("ij,ij->i", first_corner[struck] - centre[pending], far_normal) / safe
        leaving = (facing > 1e-9) & (along > step)
        counted = leaving & (facing >= OPPOSED_COS)
        thickness[rows[pending[counted]]] = along[counted]
        far_face[rows[pending[counted]]] = struck[counted]
        # A glancing exit is the ray leaving through a sloping face: past it is air, so
        # the face stays unmeasured rather than borrowing a wall from elsewhere.
        # Everything else faced the same way as the start — a neighbouring facet, or
        # rounding at the start — and the ray carries on from just past it.
        again = ~leaving & np.isfinite(along)
        pending = pending[again]
        origin[pending] = centre[pending] + direction[pending] * (np.maximum(along[again], 0.0) + step)[:, None]


def _weighted_median(values, weights):
    order = np.argsort(values)
    cumulative = np.cumsum(weights[order])
    return float(values[order][np.searchsorted(cumulative, cumulative[-1] * 0.5)])


def _representative(mesh, thickness, thin, limit):
    """
    Up to a dozen places worth pointing at, thinnest first and spread apart.

    The thinnest dozen faces are usually neighbours on one patch, and twelve arrows
    at one spot say less than one arrow at each of twelve problems.
    """
    candidates = np.flatnonzero(thin)
    if not len(candidates):
        return []
    candidates = candidates[np.argsort(thickness[candidates])][:5000]
    centres = np.asarray(mesh.triangles_center)[candidates]
    apart = max(2.0 * limit, float(mesh.scale) * 0.04)
    picked = []
    for point in centres:
        if all(np.linalg.norm(point - p) >= apart for p in picked):
            picked.append(point)
            if len(picked) == REPRESENTATIVE_POINTS:
                break
    return [[round(float(v), 3) for v in p] for p in picked]


def _summary(thickness, area, limit):
    measured = np.isfinite(thickness)
    if not measured.any():
        return None
    values, weights = thickness[measured], area[measured]
    thin = measured & (np.nan_to_num(thickness, nan=np.inf) < limit)
    total = float(weights.sum())
    return {
        "thinnest_mm": round(float(values.min()), 4),
        "typical_mm": round(_weighted_median(values, weights), 4),
        "thin_share": round(float(area[thin].sum()) / total, 6) if total > 0 else 0.0,
        "thin": thin,
    }


def _check_limit(min_wall_mm):
    limit = float(min_wall_mm)
    if not np.isfinite(limit) or limit <= 0:
        raise ValueError(i18n.t("engine.wall_thickness.bad_limit"))
    return limit


def measure(mesh, min_wall_mm: float, max_samples: int = 200_000) -> dict:
    """
    Wall thickness over the whole surface, against the thinnest wall the printer can make.

    On a model with more faces than `max_samples`, that many faces are measured,
    picked at random with a fixed seed so the same model gives the same answer twice;
    the shares are by surface area, so how densely a region happens to be meshed does
    not tip the result.
    """
    limit = _check_limit(min_wall_mm)
    MEM.need(len(getattr(mesh, "faces", ())) * MEASURE_BYTES)
    joined, _, reason = _prepare(mesh)
    if reason:
        return {"available": False, "reason": reason, "min_wall_mm": limit}

    count = len(joined.faces)
    sampled = count > max_samples > 0
    rows = None
    if sampled:
        rows = np.sort(np.random.default_rng(0).choice(count, int(max_samples), replace=False))
    thickness, _, area = _survey(joined, rows)
    found = _summary(thickness, area, limit)
    if found is None:
        return {"available": False, "min_wall_mm": limit,
                "reason": i18n.t("engine.wall_thickness.none_measured")}

    asked = count if rows is None else len(rows)
    measured = np.isfinite(thickness)
    asked_area = float(area.sum() if rows is None else area[rows].sum())
    thin = found["thin"]
    return {
        "available": True,
        "min_wall_mm": limit,
        "thinnest_mm": found["thinnest_mm"],
        "typical_mm": found["typical_mm"],
        "thin_share": found["thin_share"],
        "thin_faces": int(round(int(thin.sum()) * count / asked)),
        "sampled": bool(sampled),
        "faces_measured": int(measured.sum()),
        # The surface that could not be measured at all — glancing far sides, faces
        # with no area. Shares above are of the measured surface only, and saying how
        # much that leaves out is part of the answer.
        "measured_share": round(float(area[measured].sum()) / asked_area, 6) if asked_area > 0 else 0.0,
        "points": _representative(joined, thickness, thin, limit),
        "thickness": thickness.astype(np.float32),
    }


# --------------------------------------------------------------------------- thickening
def _adjacency(mesh):
    from scipy import sparse

    edges = np.asarray(mesh.edges_unique, np.int64)
    n = len(mesh.vertices)
    ones = np.ones(len(edges) * 2)
    both = np.concatenate([edges, edges[:, ::-1]])
    graph = sparse.csr_matrix((ones, (both[:, 0], both[:, 1])), shape=(n, n))
    degree = np.maximum(np.asarray(graph.sum(axis=1)).ravel(), 1.0)
    return graph, degree


def _open_distance(mesh, starts, directions, owners=None, geometry=None):
    """
    How far each ray travels from `starts` before meeting a surface; inf if none.

    Hits on faces that contain the ray's own vertex (`owners`) are stepped past: at a
    concave corner a vertex's own neighbours can be clipped by its ray, and they are
    not in the way. So are surfaces met almost edge-on — a vertex sliding along the
    face beside it is not moving into it, and the distance to a plane the ray nearly
    lies in is whatever the rounding says. `geometry` is `_face_geometry(mesh)`, when the
    caller has it already.
    """
    geometry = _face_geometry(mesh) if geometry is None else geometry
    if len(starts) > BLOCK:
        return np.concatenate([
            _open_distance(mesh, starts[at:at + BLOCK], directions[at:at + BLOCK],
                           None if owners is None else owners[at:at + BLOCK], geometry)
            for at in range(0, len(starts), BLOCK)])
    faces = np.asarray(mesh.faces, np.int64)
    corners, normals, _, _ = geometry
    step = _step(mesh)
    room = np.full(len(starts), np.inf)
    travelled = np.full(len(starts), step)
    pending = np.arange(len(starts))
    for _ in range(MAX_RECASTS):
        if not len(pending):
            break
        struck = np.asarray(mesh.ray.intersects_first(
            starts[pending] + directions[pending] * travelled[pending, None], directions[pending]), np.int64)
        hit = struck >= 0
        pending, struck = pending[hit], struck[hit]
        facing = np.einsum("ij,ij->i", normals[struck], directions[pending])
        safe = np.where(np.abs(facing) > EDGE_ON_COS, facing, np.nan)
        along = np.einsum("ij,ij->i", corners[struck, 0] - starts[pending], normals[struck]) / safe
        skip = ~np.isfinite(along) | (along <= step)
        if owners is not None:
            skip |= (faces[struck] == owners[pending, None]).any(axis=1)
        room[pending[~skip]] = along[~skip]
        pending = pending[skip]
        # Past an edge-on face the plane distance means nothing, so step a fixed amount.
        travelled[pending] = np.maximum(np.nan_to_num(along[skip], nan=0.0), travelled[pending]) + step
    return room


def _share_of_gap(gap, keep):
    """
    How much of an air gap one side may grow into.

    Both surfaces facing across a gap may be thickened at once, so each takes at most
    half of what lies beyond `keep`. A gap is never narrowed below `keep`, and one that
    is already narrower is not touched: a slot that is open now should not be closed
    by making the walls either side of it thicker.
    """
    return np.maximum(0.0, (gap - keep) * 0.5)


def _room(mesh, moving, heading, keep, geometry):
    """
    How far each moving vertex may travel without closing a gap below `keep`.

    Measured two ways and the smaller believed. A ray from the vertex itself is the
    direct question, but a vertex lies on edges by definition, and a ray starting on
    the outline of a plate runs exactly along the edge of a plate stacked above it —
    where the ray-caster may report a miss, and a 0.2 mm gap read as open sky let two
    plates be pushed through each other. A ray from the centre of each face the vertex
    belongs to never starts on an edge; it measures the air in front of that face, and
    the vertex may close only its share of that, scaled by how squarely it moves toward it.
    """
    faces = np.asarray(mesh.faces, np.int64)
    vertices = np.asarray(mesh.vertices, np.float64)
    corners, normals, _, usable = geometry
    room = _share_of_gap(_open_distance(mesh, vertices[moving], heading, moving, geometry), keep)

    where = np.full(len(vertices), -1, np.int64)
    where[moving] = np.arange(len(moving))
    touched = np.flatnonzero((where[faces] >= 0).any(axis=1) & usable)
    if len(touched):
        allowed = _share_of_gap(_open_distance(mesh, corners[touched].mean(axis=1), normals[touched],
                                               geometry=geometry), keep)
        corner_of = where[faces[touched]]                  # (k, 3) position in `moving`, or -1
        for c in range(3):
            slot = corner_of[:, c]
            ok = slot >= 0
            squarely = np.einsum("ij,ij->i", normals[touched[ok]], heading[slot[ok]])
            facing = squarely > 0.1
            np.minimum.at(room, slot[ok][facing], allowed[ok][facing] / squarely[facing])
    return room


def _evened(mesh, move, patch):
    """
    The move evened out between neighbouring points, so the thickened surface is as
    smooth as the one it came from.

    Only neighbours moving the same way are mixed. The two sides of a thin wall move
    apart, and averaging across the wall would cancel the very growth being asked for;
    a point that is not moving (a knife edge, or the surface beyond the patch) is left
    to the fade, which eases the patch out to it.
    """
    from scipy import sparse

    edges = np.asarray(mesh.edges_unique, np.int64)
    a, b = edges[:, 0], edges[:, 1]
    both = patch[a] & patch[b]
    a, b = a[both], b[both]
    if not len(a):
        return move
    heading = np.zeros_like(move)
    size = np.linalg.norm(move, axis=1)
    heading[patch] = move[patch] / size[patch, None]
    weight = np.clip(np.einsum("ij,ij->i", heading[a], heading[b]), 0.0, 1.0) ** 2
    keep = weight > 0
    a, b, weight = a[keep], b[keep], weight[keep]
    n = len(move)
    w = sparse.csr_matrix((np.concatenate([weight, weight]), (np.concatenate([a, b]), np.concatenate([b, a]))),
                          shape=(n, n))
    total = np.asarray(w.sum(axis=1)).ravel()
    rows = patch & (total > 0)
    move = move.copy()
    for _ in range(SMOOTH_ROUNDS):
        mean = (w @ move)[rows] / total[rows, None]
        move[rows] = 0.5 * move[rows] + 0.5 * mean
    return move


def _displacement(mesh, thickness, far_face, thin, target, limit):
    """
    How far, and which way, every vertex should move this pass.

    `target` is the thickness to aim at: one number, or one per face.
    Returns (displacement, knife_vertices, cramped_walls).
    """
    faces = np.asarray(mesh.faces, np.int64)
    vertices = np.asarray(mesh.vertices, np.float64)
    geometry = corners, normals, area, _ = _face_geometry(mesh)
    n = len(vertices)
    keep = limit

    own = np.flatnonzero(thin)
    far = far_face[own]
    has_far = far >= 0
    goal = np.broadcast_to(np.asarray(target, np.float64), thickness.shape)
    shortfall = np.maximum(goal[own] - thickness[own], 0.0)

    # Each side of the wall would ideally grow by half, so the wall stays centred where
    # it was modelled. But a side facing a narrow gap has little or no room, and then
    # the side facing open air takes the rest — decided here, from the air in front of
    # each face, rather than discovered later by a pass that fails.
    sides = np.unique(np.concatenate([own, far[has_far]]))
    room = np.full(len(faces), np.inf)
    room[sides] = _share_of_gap(_open_distance(mesh, corners[sides].mean(axis=1), normals[sides],
                                               geometry=geometry), keep)
    own_room = room[own]
    far_room = np.where(has_far, room[np.maximum(far, 0)], 0.0)
    own_amount = np.minimum(shortfall * 0.5, own_room)
    far_amount = np.minimum(shortfall - own_amount, far_room)
    own_amount = np.minimum(shortfall - far_amount, own_room)
    cramped = int((own_amount + far_amount < shortfall * 0.999).sum())

    # The far face is pushed even when its own ray happened to find a thicker path, or a
    # one-sided wall would only ever be half corrected and take many passes to get there.
    which = np.concatenate([own, far[has_far]])
    amount = np.concatenate([own_amount, far_amount[has_far]])
    useful = amount > 0
    which, amount = which[useful], amount[useful]
    move = np.zeros((n, 3))
    knife = np.zeros(n, bool)
    if not len(which):
        return move, knife, cramped

    vid = faces[which].ravel()
    push = np.repeat(amount, 3)
    normal = np.repeat(normals[which], 3, axis=0)
    weight = np.repeat(area[which], 3)

    summed = np.zeros((n, 3))
    np.add.at(summed, vid, normal * weight[:, None])
    total = np.zeros(n)
    np.add.at(total, vid, weight)
    length = np.linalg.norm(summed, axis=1)
    involved = total > 0
    direction = np.zeros((n, 3))
    direction[involved] = summed[involved] / np.maximum(length[involved], 1e-300)[:, None]

    # A vertex whose faces want to go opposite ways sits on a knife edge where both
    # sides of the wall meet. Moving it along either side's normal thins the other,
    # so it is left where it is and reported.
    agree = np.einsum("ij,ij->i", direction[vid], normal)
    knife = involved & (length < 0.25 * np.maximum(total, 1e-300))
    worst = np.full(n, np.inf)
    np.minimum.at(worst, vid, agree)
    knife |= involved & (worst < 0.2)

    # A corner where two thin faces meet at an angle must move further than either
    # face asks, along the average, for each face to get its full share: the classic
    # offset-surface correction, capped so a sharp corner does not shoot off. Each
    # vertex takes the area-weighted mean of what its faces ask, not the largest: on a
    # sculpted surface neighbouring faces measure quite differently, and following the
    # largest of them made every vertex a little peak.
    needed = push / np.maximum(agree, 0.6)
    asked = np.zeros(n)
    np.add.at(asked, vid, needed * weight)
    magnitude = np.where(involved, asked / np.maximum(total, 1e-300), 0.0)
    magnitude[knife] = 0.0
    move = direction * magnitude[:, None]
    patch = magnitude > 0
    del vid, push, normal, weight, agree, needed, summed, asked

    graph = degree = None
    if patch.any():
        graph, degree = _adjacency(mesh)
        move = _evened(mesh, move, patch)
        mesh._cache.clear()                            # the edge tables; the ray-caster's copy stays

    # Fade the move out around the patch so the thickened area does not end in a ledge.
    # The fade is spread along the mesh, then limited by real distance: a vertex joined
    # to the patch by one long edge should not be dragged along with it.
    if patch.any() and (~patch).any():
        spread = move.copy()
        for _ in range(TAPER_RINGS):
            mean = (graph @ spread) / degree[:, None]
            spread[~patch] = mean[~patch]
        reach = max(TAPER_REACH * float(np.linalg.norm(move, axis=1).max()), limit)
        fringe = np.flatnonzero(~patch & ~knife & (np.linalg.norm(spread, axis=1) > 0))
        if len(fringe):
            from scipy.spatial import cKDTree
            distance, _ = cKDTree(vertices[patch]).query(vertices[fringe])
            x = np.clip(1.0 - distance / reach, 0.0, 1.0)
            fade = x * x * (3.0 - 2.0 * x)              # eases in and out: no crease at either end
            outward = np.einsum("ij,ij->i", spread[fringe], np.asarray(mesh.vertex_normals)[fringe]) > 0
            # Only ever outward: a fringe vertex pulled inward would carve material out
            # of the wall it is part of.
            move[fringe] = spread[fringe] * (fade * outward)[:, None]

    # The per-face allowance above is the plan; this is the check on every vertex that
    # actually moves, fringe included, before anything is committed.
    moving = np.flatnonzero(np.linalg.norm(move, axis=1) > 0)
    if len(moving):
        size = np.linalg.norm(move[moving], axis=1)
        heading = move[moving] / size[:, None]
        allowed = _room(mesh, moving, heading, keep, geometry)
        short = size > allowed
        move[moving[short]] = heading[short] * allowed[short, None]
    return move, knife, cramped


def _turned_faces(faces, before, after):
    """Which of `faces` reversed, or collapsed to nothing, between two sets of corner positions."""
    turned = np.zeros(len(faces), bool)
    for at in range(0, len(faces), BLOCK):
        block = faces[at:at + BLOCK]
        _, n0, a0, _ = _triangles(before[block])
        _, n1, a1, _ = _triangles(after[block])
        dot = np.einsum("ij,ij->i", n0, n1)
        turned[at:at + BLOCK] = (dot <= 0) & (a0 > 0) | (a1 < a0 * 1e-6)
    return turned


def _with_neighbours(faces, hold):
    """Those vertices and every one an edge joins to them, which lean on them."""
    wider = hold.copy()
    wider[faces[hold[faces].any(axis=1)].ravel()] = True
    return wider


def _settle(faces, vertices, move, scale):
    """
    Hold still, in `move`, the corners of every face the move would turn over, and their
    neighbours, until none is turned. Returns the vertices held.

    Holding one place can turn a face beside it, so it takes a few rounds, but only the
    faces next to what was just held can have changed: on five million faces the first
    look takes seconds and the rest next to nothing. A face whose corners all stay is as
    it was, so this always ends.
    """
    held = np.zeros(len(vertices), bool)
    look = faces
    while len(look):
        turned = look[_turned_faces(look, vertices, vertices + move * scale)]
        if not len(turned):
            break
        hold = np.zeros(len(vertices), bool)
        hold[turned.ravel()] = True
        hold = _with_neighbours(faces, hold) & (move != 0).any(axis=1)
        move[hold] = 0.0
        held |= hold
        look = faces[hold[faces].any(axis=1)]
    return held


def _harmed(current, new, old, tolerance):
    """
    Vertices to hold still so the rest of a pass can be kept: those of every face the
    trial made thin when it was not, or made thinner than it was — and of the face on
    the far side of each such wall, which is as likely to be the culprit.

    On a sculpted model of millions of faces some corner always objects. Throwing the
    whole pass away for it meant that such a model was never thickened at all.
    """
    if new["summary"] is None:
        return np.zeros(0, np.int64)
    was, now = old["thickness"], new["thickness"]
    with np.errstate(invalid="ignore"):
        bad = new["summary"]["thin"] & (~old["summary"]["thin"] | (now < was - tolerance))
    rows = np.flatnonzero(bad)
    if not len(rows):
        return np.zeros(0, np.int64)
    far = new["far"][rows]
    rows = np.unique(np.concatenate([rows, far[far >= 0]]))
    hold = np.zeros(len(current.vertices), bool)
    faces = np.asarray(current.faces, np.int64)
    hold[faces[rows].ravel()] = True
    return np.flatnonzero(_with_neighbours(faces, hold))


def _state(mesh, limit):
    thickness, far_face, area = _survey(mesh)
    return {"thickness": thickness, "far": far_face, "area": area,
            "summary": _summary(thickness, area, limit), "volume": _volume(mesh)}


def _public(summary):
    if summary is None:
        return {"thinnest_mm": None, "thin_share": None}
    return {"thinnest_mm": summary["thinnest_mm"], "thin_share": summary["thin_share"]}


def _no_worse(new, old, tolerance):
    """
    Judged face by face, not by the thin share.

    The share is of the *measured* surface, and that set moves: thickening a plate
    tilts the faces it meets, a long ray that used to cross the whole part now leaves
    through one of them at a glancing angle and goes unmeasured, and the share of what
    is left rises although no wall anywhere got thinner. Using the share as the guard
    rejected exactly the passes that were working.
    """
    if new["summary"] is None or not new["volume"] > 0:
        return False
    if new["volume"] < old["volume"] * (1.0 - 1e-9):
        return False                                   # thickening only ever adds material
    a, b = new["summary"], old["summary"]
    if a["thinnest_mm"] < b["thinnest_mm"] - tolerance:
        return False
    # Next to nothing that was fine may be thin now: none at all on a simple part, and
    # no more than a sliver of what the pass put right on a model of millions of faces.
    # A thin wall made clearly thicker counts as put right, even if it is not yet at the
    # limit: Thicken goes a step at a time, and a step that helps is not a failure.
    area = new["area"]
    harmed = float(area[a["thin"] & ~b["thin"]].sum())
    with np.errstate(invalid="ignore"):
        grown = new["thickness"] > old["thickness"] + tolerance
    mended = float(area[b["thin"] & (~a["thin"] | grown)].sum())
    return harmed <= HARM_SHARE * mended


def thicken(mesh, min_wall_mm: float, max_passes: int = 6, most_mm=None) -> tuple:
    """
    A copy of the model with its walls thinner than `min_wall_mm` grown toward that.

    No wall grows by more than `most_mm` (half the limit when None, one nozzle line;
    0 or less means no cap): a wall of 0.6 mm reaches a 0.8 mm limit in one go, while a
    spike tip of 0.05 mm grows to 0.45 mm — printable, and still a spike. Calling it
    again adds the next step.

    The faces array of the result is the input's, untouched; only vertices move.
    Raises ValueError, with the same sentence `measure` would give, when the model
    cannot be measured.
    """
    limit = _check_limit(min_wall_mm)
    MEM.need(len(getattr(mesh, "faces", ())) * THICKEN_BYTES)
    joined, inverse, reason = _prepare(mesh)
    if reason:
        raise ValueError(reason)

    most = limit * GENTLE_SHARE if most_mm is None else float(most_mm)
    if not np.isfinite(most) or most <= 0:
        most = np.inf
    tolerance = _step(joined)
    start = np.asarray(joined.vertices, np.float64).copy()
    faces = np.asarray(joined.faces, np.int64)
    current = joined
    original = state = _state(joined, limit)
    del joined                                         # `current` moves on; the first one need not stay
    if original["summary"] is None:
        raise ValueError(i18n.t("engine.wall_thickness.none_measured"))

    # Each face's own goal: the limit, or its starting thickness plus one step, whichever
    # is less. `enough` is what counts as done; `aim` is a little past it, so rounding
    # lands on the right side. A face that could not be measured at the start aims at
    # the limit, as before.
    t0 = original["thickness"]
    with np.errstate(invalid="ignore"):
        enough = np.where(np.isfinite(t0), np.minimum(limit, t0 + most), limit)
    aim = np.minimum(enough + limit * TARGET_MARGIN, limit * (1.0 + TARGET_MARGIN))

    def wanting(st):
        with np.errstate(invalid="ignore"):
            return st["summary"]["thin"] & (np.nan_to_num(st["thickness"], nan=np.inf) < enough)

    notes, passes = [], 0
    knife_seen = np.zeros(len(start), bool)
    held = np.zeros(len(start), bool)
    cramped_seen = 0
    for _ in range(max(0, int(max_passes))):
        thin = wanting(state)
        if not thin.any():
            break
        move, knife, cramped = _displacement(current, state["thickness"], state["far"], thin, aim, limit)
        if np.isfinite(most):
            # However many passes it takes, no point travels further in one Thicken than
            # a step, with room for the corner correction. A place whose measurement
            # does not move as planned would otherwise be pushed again on every pass.
            so_far = np.asarray(current.vertices, np.float64) - start
            total = so_far + move
            length = np.linalg.norm(total, axis=1)
            cap = most * TOTAL_MOVE_SHARE
            over = length > cap
            if over.any():
                move[over] = total[over] * (cap / length[over])[:, None] - so_far[over]
        knife_seen |= knife
        cramped_seen = max(cramped_seen, cramped)
        if not np.any(move):
            if passes == 0 and cramped:
                notes.append(i18n.t("engine.wall_thickness.cramped", limit=CUT.num(limit)))
            break
        accepted = None
        scale = 1.0
        for attempt in range(MAX_HOLDS + MAX_HALVINGS + 1):
            # The attempt before this one, and the pass before that, are finished with. At five
            # million faces each held over a gigabyte until Python got round to it.
            trial = trial_state = None
            _lighten(current)
            MEM.let_go()
            held |= _settle(faces, np.asarray(current.vertices, np.float64), move, scale)
            if not np.any(move):
                break
            trial = trimesh.Trimesh(vertices=np.asarray(current.vertices) + move * scale,
                                    faces=faces, process=False)
            trial_state = _state(trial, limit)
            if _no_worse(trial_state, state, tolerance):
                accepted = (trial, trial_state)
                break
            # First hold still the places that object and keep the rest; only when that
            # has not been enough is the whole pass made smaller.
            hold = _harmed(current, trial_state, state, tolerance) if attempt < MAX_HOLDS else ()
            if len(hold) and np.any(move[hold]):
                move[hold] = 0.0
                held[hold] = True
                if not np.any(move):
                    break
            else:
                scale *= 0.5
        if accepted is None:
            notes.append(i18n.t("engine.wall_thickness.stopped"))
            break
        before_wanting = int(wanting(state).sum())
        before_thinnest = state["summary"]["thinnest_mm"]
        current, state = accepted
        passes += 1
        if (int(wanting(state).sum()) >= before_wanting
                and state["summary"]["thinnest_mm"] <= before_thinnest + tolerance):
            break                                       # moving, but no longer helping

    final = np.asarray(current.vertices, np.float64)
    shift = final - start
    changed = passes > 0 and bool(np.any(shift))
    if changed:
        # The last word is a check of the whole result against what came in, not of
        # the last pass against the one before it.
        trial = trial_state = accepted = current = None
        MEM.let_go()
        whole = trimesh.Trimesh(vertices=final, faces=faces, process=False)
        if not (whole.is_watertight and whole.is_winding_consistent and _no_worse(state, original, tolerance)):
            notes.append(i18n.t("engine.wall_thickness.failed_check"))
            changed = False

    if not changed:
        if original["summary"]["thin"].any() and not notes:
            notes.append(i18n.t("engine.wall_thickness.cannot_move"))
        if not original["summary"]["thin"].any():
            notes.append(i18n.t("engine.wall_thickness.none_thin", limit=CUT.num(limit)))
        result = mesh.copy()
        state = original
        moved_count, largest = 0, 0.0
    else:
        result = mesh.copy()
        # Add the movement rather than overwrite positions, so a vertex that did not
        # move is bit-for-bit what it was, even where joining rounded it.
        per_vertex = shift[inverse]
        result.vertices = np.asarray(mesh.vertices, np.float64) + per_vertex
        distance = np.linalg.norm(per_vertex, axis=1)
        moved_count = int((distance > 0).sum())
        largest = round(float(distance.max()), 4)

    remaining = state["summary"]["thin_share"]
    # Walls that stopped short only because one Thicken adds at most one step.
    stepped = bool(changed and np.isfinite(most) and (state["summary"]["thin"] & (enough < limit)).any())
    if stepped:
        notes.append(i18n.t("engine.wall_thickness.stepped", most=CUT.num(most), limit=CUT.num(limit)))
    elif changed and remaining > 0:
        share = f"{remaining:.1%}" if i18n.language() == "en" else i18n.percent(remaining * 100, 1)
        notes.append(i18n.t("engine.wall_thickness.remaining", count=passes, share=share, limit=CUT.num(limit)))
    if changed and remaining > 0:
        if cramped_seen:
            notes.append(i18n.t("engine.wall_thickness.cramped_some", limit=CUT.num(limit)))
    if changed and held.any() and state["summary"]["thin"].any():
        notes.append(i18n.t("engine.wall_thickness.held"))
    if knife_seen.any() and state["summary"]["thin"].any():
        notes.append(i18n.t("engine.wall_thickness.knife", count=int(knife_seen.sum())))

    return result, {
        "changed": bool(changed),
        "before": _public(original["summary"]),
        "after": _public(state["summary"]),
        "vertices_moved": moved_count,
        "largest_move_mm": largest,
        "passes": passes if changed else 0,
        "step_mm": round(float(most), 4) if np.isfinite(most) else None,
        "stepped": stepped,
        "notes": notes,
    }
