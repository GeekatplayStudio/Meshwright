"""
Cutting a model in two with a flat plane, the cut faces closed, so each part is a
solid of its own (roadmap 2.5.0: plane cut and flat bottom).

The plane is a point and a normal. "Above" is the side the normal points to.

How it cuts, so nothing else moves:
  1. Each corner's signed distance to the plane; one within a hair of it counts as on
     it (it is not moved).
  2. Every edge that passes through the plane gets one new point there, keyed by the
     edge and worked out from its lower-numbered end, so the two faces sharing the
     edge share the point to the last bit and the surface stays closed.
  3. A face the plane crosses becomes two or three faces, each wholly on one side; a
     new corner's texture coordinate is the same blend of the edge's two corners.
     Every face the plane does not cross is kept exactly as it was: its corners, its
     texture coordinates, its colour and its filament.
  4. The cut leaves each side with holes along the plane. Their edges are chained
     into closed loops and each side's loops are filled with a flat cap
     (manifold3d's triangulate: it adds no corners, so the cap meets the side
     exactly). A loop that does not close means the model was already open where
     the cut goes; that is refused rather than left open.
  5. The two parts get their own corners and, when both are kept, the upper one is
     moved `gap` along the normal so they are separate pieces.

A cap face takes the commonest colour and filament of the faces along its edge (by
area), and one texture point from the largest of them for all three corners, so it
shows that one colour of the texture. A proper texture island on the cap is later
work (roadmap 2.5.1).
"""
from __future__ import annotations

import numpy as np

# How far the upper part is moved from the lower one when both are kept, in
# millimetres: far enough apart to be two pieces, near enough to see they fit.
GAP_MM = 5.0
# A corner nearer the plane than this share of the model's size counts as on the
# plane (it is not moved), so a cut through a corner or along a flat face makes no
# sliver faces. Model files store corners as float32 (about 6e-8 of their size), so
# this is well above that: a level of corners "exactly" 5 mm up is a few 1e-7 mm off
# a plane asked for at 5 mm. 1e-6 is 0.1 micron on a 100 mm model.
SNAP = 1e-6
KEEPS = ("both", "above", "below")


class CutError(ValueError):
    """The cut cannot be made as asked; the message says what to change."""


def _unit(normal) -> np.ndarray:
    n = np.asarray(normal, dtype=np.float64).reshape(3)
    length = float(np.linalg.norm(n))
    if not np.isfinite(length) or length < 1e-12:
        raise CutError("The cut needs a direction: choose an axis, or turn the plane.")
    return n / length


def _distances(vertices, origin, n) -> np.ndarray:
    v = np.asarray(vertices, dtype=np.float64)
    d = (v - np.asarray(origin, dtype=np.float64).reshape(3)) @ n
    size = float(np.ptp(v, axis=0).max()) if len(v) else 0.0
    d[np.abs(d) <= SNAP * max(size, 1.0)] = 0.0
    return d


def _crossing(faces, s):
    """The faces with a corner on each side, and those with none on either (on the plane)."""
    fs = s[faces]
    cross = (fs > 0).any(axis=1) & (fs < 0).any(axis=1)
    flat = (fs == 0).all(axis=1)
    return cross, flat


def _roll(faces, s, rows):
    """
    The crossing faces turned (keeping their winding) so the corner that is on its own
    comes first: the one on the plane when there is one (`on`), else the one alone on
    its side. Returns (order, on): order[i] the three corner positions 0..2.
    """
    fs = s[faces[rows]]
    on = (fs == 0).any(axis=1)
    total = fs.sum(axis=1)
    lone = np.where(on, np.argmax(fs == 0, axis=1), np.argmax(fs != np.sign(total)[:, None], axis=1))
    order = (lone[:, None] + np.arange(3)[None, :]) % 3
    return order, on


def section_area(vertices, faces, origin, normal) -> float:
    """
    The area of the model's cross-section in the plane, in square model units: the
    contact area of a flat bottom cut there. Worked from the crossing faces alone (the
    shoelace sum over each one's piece of the outline), so it is quick enough to show
    while the plane is dragged.
    """
    n = _unit(normal)
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    if not len(faces):
        return 0.0
    d = _distances(vertices, origin, n)
    s = np.sign(d).astype(np.int8)
    cross, flat = _crossing(faces, s)
    origin = np.asarray(origin, dtype=np.float64).reshape(3)
    # Edges lying in the plane (a plane through corners: the middle of a symmetric
    # model) belong to faces the plane does not cross. Each lower-side face's such
    # edges are added the way it runs them; an edge between two lower faces is run
    # both ways and cancels, leaving only the outline.
    fs = s[faces]
    lower = ~cross & (fs.min(axis=1) < 0)
    if flat.any():
        f = faces[flat]
        up = np.cross(vertices[f[:, 1]] - vertices[f[:, 0]], vertices[f[:, 2]] - vertices[f[:, 0]]) @ n
        lower[np.flatnonzero(flat)[up >= 0]] = True         # the top of what is below, as `cut`
    twice_on = 0.0
    for i, j in ((0, 1), (1, 2), (2, 0)):
        edge = lower & (fs[:, i] == 0) & (fs[:, j] == 0)
        if edge.any():
            p, q = vertices[faces[edge, i]] - origin, vertices[faces[edge, j]] - origin
            twice_on += float((np.cross(p, q) @ n).sum())
    rows = np.flatnonzero(cross)
    if not len(rows):
        return abs(twice_on) / 2.0
    order, on = _roll(faces, s, rows)
    f = np.take_along_axis(faces[rows], order, axis=1)
    a, b, c = f[:, 0], f[:, 1], f[:, 2]

    def point(p, q):
        t = (d[p] / (d[p] - d[q]))[:, None]
        return vertices[p] + t * (vertices[q] - vertices[p])

    # The piece of outline each face leaves on the lower side, in that side's direction
    # (see `cut`): alone below, ab -> ac; alone above, ac -> ab; a corner on the plane,
    # p(bc) -> a when b is below, a -> p(bc) when c is.
    start = np.empty((len(rows), 3))
    end = np.empty((len(rows), 3))
    off = ~on
    if off.any():
        pab, pac = point(a[off], b[off]), point(a[off], c[off])
        below = (s[a[off]] < 0)[:, None]
        start[off] = np.where(below, pab, pac)
        end[off] = np.where(below, pac, pab)
    if on.any():
        pbc = point(b[on], c[on])
        b_below = (s[b[on]] < 0)[:, None]
        start[on] = np.where(b_below, pbc, vertices[a[on]])
        end[on] = np.where(b_below, vertices[a[on]], pbc)
    twice = np.cross(start - origin, end - origin) @ n
    return float(abs(twice.sum() + twice_on) / 2.0)


def _split(vertices, faces, n, d, s, corner_uv):
    """
    Steps 2 and 3: the faces the plane crosses replaced by pieces wholly on one side.
    Returns (vertices, faces, side of each face (+1 above, -1 below), source face of
    each, corner uv or None, how many faces were cut). Kept faces come first, in
    their order.
    """
    cross, flat = _crossing(faces, s)
    keep_rows = np.flatnonzero(~cross)
    fs = s[faces[keep_rows]]
    side = np.where(fs.max(axis=1) > 0, 1, -1).astype(np.int8)
    on = flat[keep_rows]
    if on.any():
        # A face lying in the plane: the underside of what is above, or the top of what is below.
        f = faces[keep_rows[on]]
        normals = np.cross(vertices[f[:, 1]] - vertices[f[:, 0]], vertices[f[:, 2]] - vertices[f[:, 0]])
        side[on] = np.where(normals @ n < 0, 1, -1)
    rows = np.flatnonzero(cross)
    new_v = [vertices]
    if not len(rows):
        uv = None if corner_uv is None else np.asarray(corner_uv)[keep_rows]
        return vertices, faces[keep_rows], side, keep_rows, uv, 0

    order, on = _roll(faces, s, rows)
    f = np.take_along_axis(faces[rows], order, axis=1)
    a, b, c = f[:, 0], f[:, 1], f[:, 2]
    if corner_uv is not None:
        cu = np.take_along_axis(np.asarray(corner_uv)[rows], order[:, :, None], axis=1)

    # One point per crossing edge, worked out from its lower-numbered end.
    ends = np.concatenate([np.stack([a[~on], b[~on]], 1), np.stack([a[~on], c[~on]], 1),
                           np.stack([b[on], c[on]], 1)])
    lo, hi = ends.min(axis=1), ends.max(axis=1)
    keys, inverse = np.unique(lo * (len(vertices) + 1) + hi, return_inverse=True)
    klo, khi = keys // (len(vertices) + 1), keys % (len(vertices) + 1)
    t = (d[klo] / (d[klo] - d[khi]))[:, None]
    points = vertices[klo] + t * (vertices[khi] - vertices[klo])
    point_id = len(vertices) + inverse
    new_v.append(points)
    m = int((~on).sum())
    pab, pac, pbc = point_id[:m], point_id[m:2 * m], point_id[2 * m:]

    def blend(p, q, which):
        """The texture coordinate where edge p-q meets the plane, for the rows `which`."""
        tt = (d[p] / (d[p] - d[q]))[:, None]
        return which[0] + tt * (which[1] - which[0])

    out_faces, out_side, out_src, out_uv = [faces[keep_rows]], [side], [keep_rows], []
    if corner_uv is not None:
        out_uv.append(np.asarray(corner_uv)[keep_rows])
    if m:
        A, B, C = a[~on], b[~on], c[~on]
        src = rows[~on]
        lone = s[A].astype(np.int8)
        out_faces += [np.stack([A, pab, pac], 1), np.stack([pab, B, C], 1), np.stack([pab, C, pac], 1)]
        out_side += [lone, -lone, -lone]
        out_src += [src, src, src]
        if corner_uv is not None:
            u = cu[~on]
            uab = blend(A, B, (u[:, 0], u[:, 1]))
            uac = blend(A, C, (u[:, 0], u[:, 2]))
            out_uv += [np.stack([u[:, 0], uab, uac], 1), np.stack([uab, u[:, 1], u[:, 2]], 1),
                       np.stack([uab, u[:, 2], uac], 1)]
    if on.any():
        A, B, C = a[on], b[on], c[on]
        src = rows[on]
        out_faces += [np.stack([A, B, pbc], 1), np.stack([A, pbc, C], 1)]
        out_side += [s[B].astype(np.int8), s[C].astype(np.int8)]
        out_src += [src, src]
        if corner_uv is not None:
            u = cu[on]
            ubc = blend(B, C, (u[:, 1], u[:, 2]))
            out_uv += [np.stack([u[:, 0], u[:, 1], ubc], 1), np.stack([u[:, 0], ubc, u[:, 2]], 1)]
    uv = np.concatenate(out_uv).astype(np.asarray(corner_uv).dtype) if corner_uv is not None else None
    return (np.concatenate(new_v), np.concatenate(out_faces), np.concatenate(out_side),
            np.concatenate(out_src), uv, len(rows))


def _loops(faces, on_plane):
    """
    Step 4: the edges of `faces` used by no other of them and lying in the plane,
    chained into closed loops, each in the direction its own face runs it. Raises
    CutError when one does not close.
    """
    # Only edges lying in the plane can be on the outline, and every face using such an
    # edge has it among its own edges in the plane: count among those alone.
    on = on_plane[faces]
    e = np.concatenate([faces[on[:, i] & on[:, j]][:, [i, j]] for i, j in ((0, 1), (1, 2), (2, 0))])
    if not len(e):
        return []
    lo, hi = e.min(axis=1), e.max(axis=1)
    key = lo.astype(np.int64) * (int(e.max()) + 1) + hi
    _, inverse, counts = np.unique(key, return_inverse=True, return_counts=True)
    boundary = e[counts[inverse] == 1]
    if not len(boundary):
        return []
    following = {}
    for start, end in boundary.tolist():
        following.setdefault(start, []).append(end)
    loops = []
    while following:
        first = next(iter(following))
        loop = [first]
        at = first
        while True:
            nexts = following.get(at)
            if not nexts:
                raise CutError("The model is open where the cut goes, so the cut face cannot be closed. "
                               "Run Repair first, then cut again.")
            nxt = nexts.pop()
            if not nexts:
                del following[at]
            if nxt == first:
                break
            loop.append(nxt)
            at = nxt
            if len(loop) > len(boundary):
                raise CutError("The cut outline crosses itself, so it cannot be closed. Move the plane "
                               "a little, then cut again.")
        if len(loop) >= 3:
            loops.append(loop)
    return loops


def _cap(vertices, loops, outward):
    """Flat faces closing `loops` (each run the way its side's faces run it), facing `outward`."""
    try:
        import manifold3d
    except ImportError as why:
        # Optional (requirements-optional.txt); the full installer carries it.
        raise CutError("Closing the cut face needs Manifold (manifold3d), which is not part of this copy of "
                       "Meshwright. Install Meshwright with the full installer (Meshwright-Setup) to get it.") from why

    if not loops:
        return np.zeros((0, 3), dtype=np.int64)
    # A 2D view with `outward` toward the viewer: the side's edges, reversed, then go
    # round an outline anticlockwise and round a hole clockwise, as triangulate wants.
    helper = np.array([1.0, 0.0, 0.0]) if abs(outward[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(helper, outward)
    u /= np.linalg.norm(u)
    v = np.cross(outward, u)
    rings = [np.asarray(loop[::-1], dtype=np.int64) for loop in loops]
    flat = [np.column_stack([vertices[r] @ u, vertices[r] @ v]) for r in rings]
    area = sum(float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])) for p in flat) / 2
    if area <= 0:
        raise CutError("The model's surface faces inwards where the cut goes, so the cut face cannot be "
                       "closed the right way round. Run Repair first, then cut again.")
    tris = np.asarray(manifold3d.triangulate(flat), dtype=np.int64).reshape(-1, 3)
    ids = np.concatenate(rings)
    return ids[tris]


def _commonest(values, weights):
    """The row of `values` with the most weight."""
    rows, inverse = np.unique(np.asarray(values).reshape(len(values), -1), axis=0, return_inverse=True)
    return rows[np.argmax(np.bincount(inverse.ravel(), weights=weights, minlength=len(rows)))]


def cut(vertices, faces, origin, normal, *, keep: str = "both", gap: float = 0.0, corner_uv=None,
        face_values=None) -> dict:
    """
    Cut the model (`vertices`, `faces`) with the plane through `origin` facing `normal`
    and close both cuts. `keep`: "both" parts (the upper moved `gap` along the normal),
    or only the part "above" or "below". `corner_uv`: optional (F, 3, 2) texture
    coordinates per face corner. `face_values`: optional {name: one row per face}, such
    as colours or filament slots.

    Returns {"vertices", "faces", "corner_uv", "face_values", "source" (the input face
    of each face; -1 for a cap face), "part" (0 below, 1 above), "info"}: info has
    "faces_cut", "loops", "cap_area" ([below, above] in square model units) and "parts"
    (faces in each part kept). The lower part comes first, each part its cut faces
    then its cap.
    """
    if keep not in KEEPS:
        raise CutError("Choose which part to keep: both, the one above the cut, or the one below.")
    n = _unit(normal)
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    F = len(faces)
    if not F:
        raise CutError("There is no model to cut. Open one first.")
    if corner_uv is not None and np.shape(corner_uv)[:2] != (F, 3):
        raise CutError("The texture coordinates do not match this model. Reload it, then cut again.")
    for name, values in (face_values or {}).items():
        if values is not None and len(values) != F:
            raise CutError(f"The {name} data does not match this model. Reload it, then cut again.")

    d = _distances(vertices, origin, n)
    s = np.sign(d).astype(np.int8)
    if not (s > 0).any() or not (s < 0).any():
        raise CutError("The cut plane misses the model: move it so it passes through the model, then cut again.")
    V, Fo, side, source, uv, faces_cut = _split(vertices, faces, n, d, s, corner_uv)
    on_plane = np.zeros(len(V), dtype=bool)
    on_plane[: len(vertices)] = d == 0
    on_plane[len(vertices):] = True

    parts_wanted = {"both": (-1, 1), "above": (1,), "below": (-1,)}[keep]
    out_v, out_f, out_src, out_part, out_uv = [], [], [], [], []
    out_vals = {k: [] for k, v in (face_values or {}).items() if v is not None}
    cap_area = [0.0, 0.0]
    loops_total, offset = 0, 0
    for which in (-1, 1):
        rows = np.flatnonzero(side == which)
        if not len(rows):
            raise CutError("The cut plane only touches the model: move it so it passes through, then cut again.")
        f = Fo[rows]
        loops = _loops(f, on_plane)
        outward = n if which < 0 else -n
        cap = _cap(V, loops, outward)
        loops_total += len(loops) if which < 0 else 0
        # The faces along the cut decide the cap's colour, filament and texture point.
        along_mask = np.zeros(len(V), dtype=bool)
        for loop in loops:
            along_mask[loop] = True
        along = rows[along_mask[f].sum(axis=1) >= 2]
        if not len(along):
            along = rows
        fa = Fo[along]
        weights = np.linalg.norm(np.cross(V[fa[:, 1]] - V[fa[:, 0]], V[fa[:, 2]] - V[fa[:, 0]]), axis=1) / 2
        if len(cap):
            ca = np.linalg.norm(np.cross(V[cap[:, 1]] - V[cap[:, 0]], V[cap[:, 2]] - V[cap[:, 0]]), axis=1) / 2
            cap_area[0 if which < 0 else 1] = float(ca.sum())
        if which not in parts_wanted:
            continue
        # This part's own corners, renumbered from 0.
        seen = np.zeros(len(V), dtype=bool)
        seen[f] = True
        seen[cap] = True
        used = np.flatnonzero(seen)
        remap = np.full(len(V), -1, dtype=np.int64)
        remap[used] = np.arange(len(used)) + offset
        pv = V[used].copy()
        if which > 0 and keep == "both" and gap:
            pv = pv + n * float(gap)
        out_v.append(pv)
        out_f += [remap[f], remap[cap]]
        out_src += [source[rows], np.full(len(cap), -1, dtype=np.int64)]
        out_part.append(np.full(len(f) + len(cap), 0 if which < 0 else 1, dtype=np.int8))
        if uv is not None:
            biggest = along[np.argmax(weights)]
            point = uv[biggest].mean(axis=0)
            out_uv += [uv[rows], np.broadcast_to(point, (len(cap), 3, 2)).astype(uv.dtype)]
        for name in out_vals:
            values = np.asarray(face_values[name])
            per = values[source[rows]]
            fill = _commonest(values[source[along]], weights).astype(values.dtype)
            out_vals[name] += [per, np.broadcast_to(fill.reshape(values.shape[1:]), (len(cap),) + values.shape[1:])]
        offset += len(used)

    part = np.concatenate(out_part)
    return {
        "vertices": np.concatenate(out_v),
        "faces": np.concatenate(out_f),
        "corner_uv": np.ascontiguousarray(np.concatenate(out_uv)) if uv is not None else None,
        "face_values": {k: np.ascontiguousarray(np.concatenate(v)) for k, v in out_vals.items()},
        "source": np.concatenate(out_src),
        "part": part,
        "info": {
            "faces_cut": int(faces_cut),
            "loops": loops_total,
            "cap_area": cap_area,
            "parts": [int((part == p).sum()) for p in (0, 1)],
        },
    }
