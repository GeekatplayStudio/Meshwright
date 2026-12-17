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
     (engine/cap_mesh.py: no corner is added on the outline, so the cap meets the side
     exactly, and the new ones inside keep the triangles near even-sided). A loop that does not close means the model was already open where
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


class StillJoined(CutError):
    """A cut through one place that frees nothing: the part is joined to the rest elsewhere."""


class Misses(CutError):
    """The plane does not pass through the model."""


class OpenAtCut(CutError):
    """The model's surface is open, or inside out, where the cut goes, so no face can close it."""


ONLY_TOUCHES = ("The cut plane only touches the model here, so it would cut nothing off: move it a little along the limb, "
                "so it passes through, then cut again.")


def _unit(normal) -> np.ndarray:
    n = np.asarray(normal, dtype=np.float64).reshape(3)
    length = float(np.linalg.norm(n))
    if not np.isfinite(length) or length < 1e-12:
        raise CutError("The cut needs a direction: choose an axis, or turn the plane.")
    return n / length


def _distances(vertices, origin, n, size=None) -> np.ndarray:
    """`size`: the model's, when `vertices` are only some of it (so the same corners count as on the plane)."""
    v = np.asarray(vertices, dtype=np.float64)
    d = (v - np.asarray(origin, dtype=np.float64).reshape(3)) @ n
    if size is None:
        size = float(np.ptp(v, axis=0).max()) if len(v) else 0.0
    d[np.abs(d) <= SNAP * max(size, 1.0)] = 0.0
    return d


def _crossing(faces, s):
    """The faces with a corner on each side, and those with none on either (on the plane)."""
    fs = s[faces]
    cross = (fs > 0).any(axis=1) & (fs < 0).any(axis=1)
    flat = (fs == 0).all(axis=1)
    return cross, flat


def _flat_sides(vertices, faces, n) -> np.ndarray:
    """
    The side of faces lying in the plane: the underside of what is above (+1), or the top of
    what is below (-1).
    """
    normals = np.cross(vertices[faces[:, 1]] - vertices[faces[:, 0]], vertices[faces[:, 2]] - vertices[faces[:, 0]])
    return np.where(normals @ n < 0, 1, -1)


def _lying_edges(vertices, faces, s, n):
    """
    The edges lying in the plane, where no face is cut but the outline may still run: a limb
    hanging from a flat underside, with the plane on that underside. An edge is on the outline
    where the faces either side of it go to different parts, and a flat face goes by the way it
    faces (`_flat_sides`), not by the plane.

    Returns (touching, more, start, end, raised): `touching`, True for each face whose edge in the plane
    has the same part on both sides, so the plane only touches the model there (a body's outer
    edge, a foot's sole); `more`, the faces below that carry an outline no face above does, with
    its ends, the way round `_segments` runs it; `raised`, see `_with_neighbours`.

    A flat face with no area (a boolean leaves them along an edge) faces nowhere: it goes with
    what is beside it, or a body's outer edge would be taken for an outline at each of them.
    """
    fs = s[faces]
    zeros = (fs == 0).sum(axis=1)
    rows = np.flatnonzero(zeros == 2)
    touching, raised = np.zeros(len(faces), dtype=bool), np.zeros(len(faces), dtype=bool)
    if not len(rows):
        return touching, rows, np.zeros((0, 3)), np.zeros((0, 3)), raised
    f = faces[rows]
    off = np.argmax(s[f] != 0, axis=1)
    k = np.arange(len(rows))
    a, b = f[k, (off + 1) % 3], f[k, (off + 2) % 3]
    up = s[f[k, off]] > 0
    flat = faces[zeros == 3]
    flat_up = np.tile(_flat_sides(vertices, flat, n) > 0, 3)
    ends = np.concatenate([flat[:, [0, 1]], flat[:, [1, 2]], flat[:, [2, 0]], np.column_stack([a, b])])
    key = np.minimum(ends[:, 0], ends[:, 1]).astype(np.int64) * len(vertices) + np.maximum(ends[:, 0], ends[:, 1])
    _, edge = np.unique(key, return_inverse=True)
    size = int(edge.max()) + 1
    flat_up, raised[zeros == 3] = _with_neighbours(vertices, flat, flat_up, edge, up, size)
    above = np.concatenate([flat_up, up])
    ups, downs = np.bincount(edge[above], minlength=size), np.bincount(edge[~above], minlength=size)
    standing = np.bincount(edge[len(flat_up):][up], minlength=size)     # faces above, not flat: counted already
    mine = edge[len(flat_up):]
    # An open edge with its face above has always been counted, and the cut then says it is open.
    touching[rows] = np.where(up, (downs[mine] == 0) & (ups[mine] > 1), ups[mine] == 0)
    add = ~up & (ups[mine] > 0) & (standing[mine] == 0)
    return touching, rows[add], np.asarray(vertices)[b[add]], np.asarray(vertices)[a[add]], raised


def _with_neighbours(vertices, flat, flat_up, edge, up, size) -> tuple:
    """
    `flat_up` with the flat faces that have no area put on the side of their neighbours (runs of
    them together): above where an underside or nothing from below meets them. Also which of them
    lie between an underside and the limb that hangs from it: `_split` has to put those above too,
    or they would go with the limb and double an edge of its cut face.
    """
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    t = vertices[flat]
    sides = t[:, [1, 2, 0]] - t
    area = np.linalg.norm(np.cross(sides[:, 0], -sides[:, 2]), axis=1)
    thin = area <= 1e-9 * np.einsum("ijk,ijk->ij", sides, sides).max(axis=1, initial=0.0)
    if not thin.any():
        return flat_up, np.zeros(len(flat), dtype=bool)
    count = len(flat)
    rows = np.tile(np.arange(count), 3)
    of_thin = thin[rows]
    graph = sparse.coo_matrix((np.ones(int(of_thin.sum()), dtype=np.int8), (rows[of_thin], count + edge[:3 * count][of_thin])),
                              shape=(count + size,) * 2)
    _, run = connected_components(graph, directed=False)
    runs = int(run.max()) + 1
    below, over = np.zeros(runs, dtype=bool), np.zeros(runs, dtype=bool)
    solid = ~of_thin
    below[run[count + edge[:3 * count][solid & ~flat_up]]] = True
    over[run[count + edge[:3 * count][solid & flat_up]]] = True
    below[run[count + edge[3 * count:][~up]]] = True
    return np.where(of_thin, (over | ~below)[run[rows]], flat_up), thin & (below & over)[run[:count]]


def _from_segments(point, p, q) -> float:
    """How far `point` is from the nearest of the segments p-q."""
    along = q - p
    t = np.einsum("ij,ij->i", point - p, along) / np.maximum(np.einsum("ij,ij->i", along, along), 1e-300)
    return float(np.linalg.norm(p + np.clip(t, 0.0, 1.0)[:, None] * along - point, axis=1).min())


def _segments(vertices, faces, s, d):
    """
    Where each face meets the plane, as a segment (2 points), for faces with corners on
    both sides or one corner on the plane and the others on either side. Returns (rows
    of `faces` that have one, start points, end points), each segment running the same
    way round its outline (the way the face's own outline runs).
    """
    v = np.asarray(vertices, dtype=np.float64)
    fs = s[faces]
    # Faces across the plane, and faces with an edge lying in it (above it, so each edge once).
    edge_on = ((fs == 0).sum(axis=1) == 2) & (fs > 0).any(axis=1)
    rows = np.flatnonzero(((fs > 0).any(axis=1) & (fs < 0).any(axis=1)) | edge_on)
    if not len(rows):
        return rows, np.zeros((0, 3)), np.zeros((0, 3))
    f = faces[rows]
    pts = np.full((len(rows), 2, 3), np.nan)
    got = np.zeros(len(rows), dtype=np.int64)
    for i in range(3):
        a, b = f[:, i], f[:, (i + 1) % 3]
        # The edge leaving the + side and the one entering it, in the face's own order.
        for want, slot in ((s[a] > 0) & (s[b] < 0), 0), ((s[a] < 0) & (s[b] > 0), 1):
            t = np.where(want, d[a] / np.where(want, d[a] - d[b], 1.0), 0.0)[:, None]
            pts[want, slot] = (v[a] + t * (v[b] - v[a]))[want]
            got[want] += 1
        on = s[a] == 0
        # A corner on the plane, after a + corner, is where the outline leaves the + side
        # (as a +- edge would); after a - corner, where it comes back.
        prev = f[:, (i + 2) % 3]
        leave = on & (s[prev] > 0) & np.isnan(pts[:, 0, 0])
        enter = on & (s[prev] < 0) & np.isnan(pts[:, 1, 0])
        pts[leave, 0] = v[a][leave]
        pts[enter, 1] = v[a][enter]
    flat_edge = edge_on[rows]
    if flat_edge.any():
        # Two corners on the plane, one above: from the corner after it to the one before it.
        top = np.argmax(s[f[flat_edge]] > 0, axis=1)
        k = np.arange(len(top))
        pts[flat_edge, 0] = v[f[flat_edge][k, (top + 1) % 3]]
        pts[flat_edge, 1] = v[f[flat_edge][k, (top + 2) % 3]]
    ok = ~np.isnan(pts).any(axis=(1, 2))
    return rows[ok], pts[ok, 0], pts[ok, 1]


class _Outlines:
    """
    The separate outlines the plane cuts, joined only where it crosses an edge or passes through a corner:
    `rows` the faces (of those given) with a piece `p`-`q` of one, `f` their corners, `ring` which outline it
    is of, out of `rings`; `p2`, `q2` the pieces flat, `area` each outline's, signed, and `outer` the sign of
    those that go round material. `skirt`: faces the plane only touches. `raised`: see _lying_edges.
    """

    def __init__(self, rows, p, q, f, ring, n, skirt, raised):
        self.rows, self.p, self.q, self.f, self.ring, self.skirt, self.raised = rows, p, q, f, ring, skirt, raised
        self.rings = int(ring.max()) + 1
        # Each outline flat: its signed area (outlines one way, the walls of hollows the other).
        u, w = _basis(n)
        self.p2 = np.column_stack([p @ u, p @ w])
        self.q2 = np.column_stack([q @ u, q @ w])
        self.area = np.bincount(ring, weights=(self.p2[:, 0] * self.q2[:, 1] - self.q2[:, 0] * self.p2[:, 1]) / 2,
                                minlength=self.rings)
        self.outer = np.sign(self.area[int(np.argmax(np.abs(self.area)))]) or 1.0

    def inside(self, point, which) -> bool:
        """Whether `point` (2D) is inside outline `which`: a ray along +u crosses it an odd number of times."""
        m = self.ring == which
        a, b = self.p2[m], self.q2[m]
        straddle = (a[:, 1] > point[1]) != (b[:, 1] > point[1])
        t = (point[1] - a[straddle, 1]) / (b[straddle, 1] - a[straddle, 1])
        x = a[straddle, 0] + t * (b[straddle, 0] - a[straddle, 0])
        return int(np.count_nonzero(x > point[0])) % 2 == 1

    def around(self, which) -> list:
        """The outlines round outline `which`, the nearest first."""
        at = self.p2[np.flatnonzero(self.ring == which)[0]]
        return sorted((k for k in range(self.rings) if k != which and self.inside(at, k)), key=lambda k: abs(self.area[k]))


def _outlines(vertices, faces, s, d, n, fixed=None) -> "_Outlines | None":
    """The outlines of the cut (see _Outlines); None when the plane crosses nothing. `fixed`: see _place."""
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    rows, p, q = _segments(vertices, faces, s, d)
    touching, more, start, end, raised = _lying_edges(vertices, faces, s, n)
    rows, p, q = np.concatenate([rows, more]), np.concatenate([p, start]), np.concatenate([q, end])
    skirt = np.flatnonzero(touching)                     # where the plane only touches: never cut there
    if fixed is not None:
        fixed = np.asarray(fixed, dtype=bool)
        keep = ~fixed[rows]
        rows, p, q = rows[keep], p[keep], q[keep]
        skirt = skirt[~fixed[skirt]]
    keep = ~touching[rows]
    rows, p, q = rows[keep], p[keep], q[keep]
    if not len(rows):
        if len(skirt):
            raise Misses(ONLY_TOUCHES)
        return None
    f = faces[rows]
    # Faces are joined through the edges the plane crosses and the corners on it.
    links = []
    count = len(vertices)
    for i in range(3):
        a, b = f[:, i], f[:, (i + 1) % 3]
        cross = (s[a] * s[b]) < 0
        key = np.minimum(a, b).astype(np.int64) * count + np.maximum(a, b)
        links.append(np.where(cross, key, -1))
        links.append(np.where(s[a] == 0, count * count + a, -1))
    links = np.stack(links, axis=1)
    keys, inverse = np.unique(links[links >= 0], return_inverse=True)
    owner = np.repeat(np.arange(len(rows)), (links >= 0).sum(axis=1))
    graph = sparse.coo_matrix((np.ones(len(owner), dtype=np.int8), (owner, len(rows) + inverse)),
                              shape=(len(rows) + len(keys),) * 2)
    _, label = connected_components(graph, directed=False)
    ring = np.unique(label[: len(rows)], return_inverse=True)[1]
    return _Outlines(rows, p, q, f, ring, n, skirt, raised)


def _place(vertices, faces, s, d, n, near, fixed=None):
    """
    For a cut through one place only: the faces the plane crosses fall into separate
    outlines (an arm, the body, the other arm), joined only where the plane crosses an
    edge or passes through a corner, so a coarse armpit does not join arm and body. The
    outline nearest `near` is cut, with every outline inside it (the inner wall of a
    hollow limb). `fixed` (one per face): parts already cut off, never cut again.
    Returns (which faces to cut, which corners belong to it, how many outlines there
    are, which flat faces go above the cut though they face nowhere), or None when the plane crosses nothing. Raises CutError where shells overlap.
    """
    lines = _outlines(vertices, faces, s, d, n, fixed)
    if lines is None:
        return None
    rows, p, q, f, ring, rings = lines.rows, lines.p, lines.q, lines.f, lines.ring, lines.rings
    p2, q2, area, outer, inside, skirt = lines.p2, lines.q2, lines.area, lines.outer, lines.inside, lines.skirt
    u, w = _basis(n)

    # The outline nearest `near` (measured where it is, not at its faces' middles), an outer one.
    mid = (p + q) / 2
    gap = np.linalg.norm(mid - np.asarray(near, dtype=np.float64).reshape(3), axis=1)
    best = ring[int(np.argmin(np.where(np.sign(area[ring]) == outer, gap, np.inf)))] \
        if np.any(np.sign(area[ring]) == outer) else ring[int(np.argmin(gap))]
    if len(skirt):
        # `near` on something the plane only touches (the top of a head, the sole of a foot): the
        # nearest outline then belongs to another part, and that one was not asked for.
        near = np.asarray(near, dtype=np.float64).reshape(3)
        f_on = faces[skirt]
        off = np.argmax(s[f_on] != 0, axis=1)
        k = np.arange(len(skirt))
        away = _from_segments(near, vertices[f_on[k, (off + 1) % 3]], vertices[f_on[k, (off + 2) % 3]])
        if away < _from_segments(near, p, q) * (1 - 1e-9) and not inside((near @ u, near @ w), best):
            raise Misses(ONLY_TOUCHES)

    def loose(which):
        """Whether it is in the hollow of another piece, clear of its wall: the two do not touch, and cannot be joined."""
        round_it = lines.around(which)
        if not round_it or np.sign(area[round_it[0]]) == np.sign(area[which]) or not lines.around(round_it[0]):
            return False
        mine, wall = ring == which, ring == round_it[0]
        return not _cross(p2[mine], q2[mine], p2[wall], q2[wall])

    chosen = [best]
    for other in range(rings):
        if other == best:
            continue
        probe = p2[np.flatnonzero(ring == other)[0]]
        within = inside(probe, best)
        around = inside(p2[np.flatnonzero(ring == best)[0]], other)
        same_way = np.sign(area[other]) == np.sign(area[best])
        # A piece round the one being cut counts whichever way it faces: one facing inwards is no hollow (the
        # wall of a hollow has its own outline round it, the same way as this one), and holds the limb's end.
        if around or (within and same_way):
            if loose(best if around else other):
                raise CutError(LOOSE_INSIDE)
            raise CutError("Two separate pieces of the model overlap where this cut goes, so it cannot cut just "
                           "one of them. Join the pieces into one first (Weld pieces, or Make printable), then "
                           "cut again.")
        if not same_way and _cross(p2[ring == other], q2[ring == other], p2[ring == best], q2[ring == best]):
            raise CutError(RUN_THROUGH)                  # no hollow: half of it is outside
        if within:
            chosen.append(other)                         # the inner wall of a hollow
    pick = np.isin(ring, chosen)
    only = np.zeros(len(faces), dtype=bool)
    only[rows[pick]] = True
    corners = np.zeros(len(vertices), dtype=bool)
    corners[f[pick].ravel()] = True
    return only, corners, int(np.count_nonzero(np.sign(area) == outer)), lines.raised


LOOSE_INSIDE = ("One piece of the model lies loose inside the hollow of another where this cut goes, so it cannot cut just "
                "one of them. Cut through the whole model here instead, which cuts both.")

RUN_THROUGH = ("Two pieces of the model run through each other where this cut goes, one of them facing inwards, so the "
               "cut face cannot be closed. Move the cut clear of them, or join the pieces into one first (Make "
               "printable), then cut again.")


def _cross(a, b, c, d) -> bool:
    """Whether any flat segment a-b properly crosses any c-d; only those in the box both share are looked at."""
    lo = np.maximum(np.minimum(a, b).min(axis=0), np.minimum(c, d).min(axis=0))
    hi = np.minimum(np.maximum(a, b).max(axis=0), np.maximum(c, d).max(axis=0))
    if (lo > hi).any():
        return False
    one = ((np.maximum(a, b) >= lo) & (np.minimum(a, b) <= hi)).all(axis=1)
    two = ((np.maximum(c, d) >= lo) & (np.minimum(c, d) <= hi)).all(axis=1)
    a, b, c, d = a[one], b[one], c[two], d[two]

    def side(p, q, r):
        return (q[:, 0] - p[:, 0]) * (r[:, 1] - p[:, 1]) - (q[:, 1] - p[:, 1]) * (r[:, 0] - p[:, 0])

    for start in range(0, len(a), 256):                  # a block at a time: outlines can have thousands of corners
        i, j = np.meshgrid(np.arange(start, min(start + 256, len(a))), np.arange(len(c)), indexing="ij")
        i, j = i.ravel(), j.ravel()
        p, q, r, s = a[i], b[i], c[j], d[j]
        if ((side(p, q, r) * side(p, q, s) < 0) & (side(r, s, p) * side(r, s, q) < 0)).any():
            return True
    return False


def _sides_by_connection(V, Fo, side, on_loop, pinned=None):
    """
    For a cut through one place: each face goes with the side of the cut it is joined to
    (the arm with the arm, the rest of the figure with the body), not with the side of
    the plane it lies on. Pieces the cut does not touch (an eye, a separate button) go
    with the side nearest them; `pinned` pieces (parts already cut off) stay below.
    Raises CutError when a piece is joined to both sides.
    """
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    F = len(Fo)
    e = np.concatenate([Fo[:, [0, 1]], Fo[:, [1, 2]], Fo[:, [2, 0]]])
    owner = np.tile(np.arange(F), 3)
    keep = ~(on_loop[e[:, 0]] & on_loop[e[:, 1]])          # the cut's own outline joins nothing
    e, owner = e[keep], owner[keep]
    key = np.minimum(e[:, 0], e[:, 1]).astype(np.int64) * len(V) + np.maximum(e[:, 0], e[:, 1])
    order = np.argsort(key, kind="stable")
    key, owner = key[order], owner[order]
    same = np.flatnonzero(key[1:] == key[:-1])
    graph = sparse.coo_matrix((np.ones(len(same), dtype=np.int8), (owner[same], owner[same + 1])), shape=(F, F))
    count, piece = connected_components(graph, directed=False)
    touching = on_loop[Fo].any(axis=1)                    # sure of their side: they meet the cut
    below = np.bincount(piece[touching & (side < 0)], minlength=count)
    above = np.bincount(piece[touching & (side > 0)], minlength=count)
    if np.any((below > 0) & (above > 0)):
        raise StillJoined("Cutting only here does not free this part: it is still joined to the rest somewhere "
                          "else (a hand resting on a hip, say). Move the cut, or cut through every place the "
                          "plane crosses.")
    out = np.where(above[piece] > 0, 1, np.where(below[piece] > 0, -1, 0)).astype(np.int8)
    if pinned is not None:
        held = np.zeros(count, dtype=bool)
        held[piece[np.asarray(pinned, dtype=bool)]] = True
        out[held[piece] & (out == 0)] = -1
    free = np.flatnonzero(out == 0)
    if len(free):
        trees = {}
        for which in (-1, 1):
            corners = np.unique(Fo[out == which].ravel())
            if len(corners) > 200_000:
                corners = corners[:: len(corners) // 200_000 + 1]
            trees[which] = cKDTree(V[corners]) if len(corners) else None
        by_piece = free[np.argsort(piece[free], kind="stable")]
        bounds = np.flatnonzero(np.r_[True, np.diff(piece[by_piece]) != 0, True])
        for start, end in zip(bounds[:-1], bounds[1:]):
            rows = by_piece[start:end]
            corners = np.unique(Fo[rows].ravel())
            sample = corners[:: max(1, len(corners) // 200)]
            dist = {w: (t.query(V[sample])[0].min() if t is not None else np.inf) for w, t in trees.items()}
            out[rows] = -1 if dist[-1] <= dist[1] else 1
    return out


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


def _split(vertices, faces, n, d, s, corner_uv, only=None, raised=None):
    """
    Steps 2 and 3: the faces the plane crosses replaced by pieces wholly on one side.
    Returns (vertices, faces, side of each face (+1 above, -1 below), source face of
    each, corner uv or None, how many faces were cut). Kept faces come first, in
    their order. `only`: the faces that may be cut, and `raised`: flat ones that go above (one
    place, see _place).
    """
    cross, flat = _crossing(faces, s)
    if only is not None:
        cross &= only
    keep_rows = np.flatnonzero(~cross)
    fs = s[faces[keep_rows]]
    side = np.where(fs.max(axis=1) > 0, 1, -1).astype(np.int8)
    on = flat[keep_rows]
    if on.any():
        # A face lying in the plane: the underside of what is above, or the top of what is below.
        side[on] = _flat_sides(vertices, faces[keep_rows[on]], n)
        if raised is not None:
            side[raised[keep_rows]] = 1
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
                raise OpenAtCut("The model is open where the cut goes, so the cut face cannot be closed. "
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


def _basis(outward):
    """Two directions across the plane, so that (u, v, outward) is right-handed."""
    helper = np.array([1.0, 0.0, 0.0]) if abs(outward[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(helper, outward)
    u /= np.linalg.norm(u)
    return u, np.cross(outward, u)


def _cap(vertices, loops, outward, holes=(), islands=()):
    """
    Flat faces closing `loops` (each run the way its side's faces run it), facing
    `outward`. `holes`: rings of corner ids on the plane left open (a pin's hole or
    its foot, a letter of a label), whatever way round they were given; `islands`:
    rings closed again inside a hole (the middle of an engraved O).

    In as few triangles as there can be, without a corner of their own: for measuring and
    for previews. The faces a model is given come from `_cap_meshed`.
    """
    if not loops:
        return np.zeros((0, 3), dtype=np.int64)
    rings, flat, _, _ = _cap_rings(vertices, loops, outward, holes, islands)
    import manifold3d

    tris = np.asarray(manifold3d.triangulate(flat), dtype=np.int64).reshape(-1, 3)
    return np.concatenate(rings)[tris]


def _cap_meshed(vertices, loops, outward, holes=(), islands=()):
    """
    The same area in even triangles (engine/cap_mesh.py). Returns (faces, corners added, the
    corner on the outline each of those belongs with); the first one added is number len(vertices).
    """
    from engine import cap_mesh

    if not loops:
        return np.zeros((0, 3), dtype=np.int64), np.zeros((0, 3)), np.zeros(0, dtype=np.int64)
    rings, flat, u, v = _cap_rings(vertices, loops, outward, holes, islands)
    ids = np.concatenate(rings)
    added, beside, tris = cap_mesh.fill(flat)
    level = float(np.median(vertices[ids] @ outward))
    corners = added[:, :1] * u + added[:, 1:] * v + level * outward
    return np.concatenate([ids, np.arange(len(added)) + len(vertices)])[tris], corners, ids[beside]


def _mirrored(lower, upper, twin=None) -> bool:
    """
    Whether the loops of the two sides run along the same edges, so that one side's faces turned
    over close the other. `twin`: the upper side's number of each lower corner, where they differ.
    """
    def edges(loops):
        a = np.concatenate([np.asarray(lp, dtype=np.int64) for lp in loops])
        return a, np.concatenate([np.roll(np.asarray(lp, dtype=np.int64), -1) for lp in loops])

    if not lower or not upper:
        return False
    (a, b), (c, d) = edges(lower), edges(upper)
    if twin is not None:
        a, b = twin[a], twin[b]
    big = int(max(a.max(), c.max())) + 1
    return len(a) == len(c) and np.array_equal(np.sort(b * big + a), np.sort(c * big + d))


def _cap_rings(vertices, loops, outward, holes, islands):
    """The outline of a cut face seen from outside: (the corners of each ring, their places, the view's two directions)."""
    try:
        import manifold3d  # noqa: F401
    except ImportError as why:
        # Optional (requirements-optional.txt); the full installer carries it.
        raise CutError("Closing the cut face needs Manifold (manifold3d), which is not part of this copy of "
                       "Meshwright. Install Meshwright with the full installer (Meshwright-Setup) to get it.") from why

    # A 2D view with `outward` toward the viewer: the side's edges, reversed, then go
    # round an outline anticlockwise and round a hole clockwise, as triangulate wants.
    u, v = _basis(outward)
    rings = [np.asarray(loop[::-1], dtype=np.int64) for loop in loops]
    flat = [np.column_stack([vertices[r] @ u, vertices[r] @ v]) for r in rings]
    area = sum(float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])) for p in flat) / 2
    for ids, clockwise in [(h, True) for h in holes] + [(i, False) for i in islands]:
        ids = np.asarray(ids, dtype=np.int64)
        p = np.column_stack([vertices[ids] @ u, vertices[ids] @ v])
        if (float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])) > 0) == clockwise:
            ids, p = ids[::-1], p[::-1]                  # a hole clockwise, an island anticlockwise
        rings.append(ids)
        flat.append(p)
    if area <= 0:
        raise OpenAtCut("The model's surface faces inwards where the cut goes, so the cut face cannot be "
                        "closed the right way round. Run Repair first, then cut again.")
    return rings, flat, u, v


class _FaceView:
    """
    The cut face as pins and labels plan on it, worked out once per cut: the flat
    view (u, v, mm), each corner's height from the plane, the lower side's outlines,
    and what lies behind each side (built when first asked).
    """

    def __init__(self, V, Fo, side, on_plane, n, origin, unit):
        from engine import connectors as CON

        self.CON = CON
        self.loops = _loops(Fo[side == -1], on_plane)
        self.u, self.v = _basis(n)
        self.h0 = float(np.dot(np.asarray(origin, dtype=np.float64), n))
        self.unit = unit
        self.flat = np.column_stack([V @ self.u, V @ self.v]) * unit
        self.height = (V @ n - self.h0) * unit
        self.rings = [self.flat[np.asarray(lp[::-1])] for lp in self.loops]
        self.eps = 1e-6 * float(np.ptp(self.flat, axis=0).max() or 1.0)
        self._Fo, self._side, self._behind = Fo, side, {}
        self.grids = {}                                  # points tried per outline, pins then labels

    def behind(self, which):
        if which not in self._behind:
            self._behind[which] = self.CON.Behind(self.flat, self.height * which,
                                                  self._Fo[self._side == which], self.eps)
        return self._behind[which]


def _dowels(pins, unit):
    """
    The dowels for `pins` (each "d" across, in holes "depth" deep, mm): closed round rods
    standing in a row along y from the origin, c of room left at each end of the two holes.
    Returns (corners, faces) in model units.
    """
    from engine import connectors as CON

    z = np.array([0.0, 0.0, 1.0])
    x, y = np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0])
    dv, df, along = [], [], 0.0
    for p in pins:
        peg_r = CON.hole_radius(p["d"] / 2) / unit
        length = 2 * p["depth"] / unit                 # c of room left at each end
        at = np.array([0.0, along + peg_r, 0.0])
        along += 2 * peg_r + CON.DOWEL_SPACING_MM / unit
        bottom, top = CON.ring(at, x, y, peg_r), CON.ring(at + z * length, x, y, peg_r)
        start = sum(len(q) for q in dv)
        dv.append(np.vstack([bottom, top, at[None], (at + z * length)[None]]))
        b_ids = np.arange(start, start + CON.SEGMENTS)
        t_ids = b_ids + CON.SEGMENTS
        cb, ct = start + 2 * CON.SEGMENTS, start + 2 * CON.SEGMENTS + 1
        allp = np.vstack(dv)
        side_faces = CON.tube(b_ids, t_ids)
        mid = allp[side_faces].mean(axis=1) - at
        mid[:, 2] = 0
        df += [CON.orient(allp, side_faces, mid),
               CON.orient(allp, CON.fan(b_ids, cb), np.broadcast_to(-z, (CON.SEGMENTS, 3))),
               CON.orient(allp, CON.fan(t_ids, ct), np.broadcast_to(z, (CON.SEGMENTS, 3)))]
    return np.vstack(dv), np.vstack(df)


def _connectors(V, Fo, side, on_plane, n, origin, spec, view=None):
    """
    Pins or dowels across this cut (engine/connectors.py): where they go, how big and
    how deep, and the corners and faces that make them. Returns (new corners, the
    rings each side's cap leaves open, each side's new faces, the dowels as
    (corners, faces) or None, what was made, the gap the pins need in model units).

    `spec`: kind ("pin", "dowel", "snap" or "ball"), diameter (0: worked out), depth (0: worked out),
    clearance, wall, count (1, or 2 for a key pin), technology, all in mm; unit: mm in
    one unit of the model.
    """
    from engine import connectors as CON

    kind = spec.get("kind")
    if kind not in CON.KINDS:
        raise CutError("Choose pins, dowels, snap pins or a ball joint.")
    unit = float(spec.get("unit") or 1.0)
    c, wall = float(spec.get("clearance", 0.2)), float(spec.get("wall", 1.2))
    technology = spec.get("technology", "fdm")
    word = {"snap": "snap pin", "ball": "ball joint"}.get(kind, kind)
    # The room a pin is planned with: a snap pin's hole has a groove round it (a ball
    # joint's socket is the ball and its clearance, as a hole is).
    proud = CON.SNAP_PROUD_MM.get(technology, 0.3)
    plan_c = 2 * c + proud if kind == "snap" else c
    # Planned in millimetres, in the cut's flat view: across the plane, and how far from it.
    view = view or _FaceView(V, Fo, side, on_plane, n, origin, unit)
    if not view.loops:
        raise CutError("The cut has no face to put pins on. Move the plane so it passes through the model.")
    u, v, h0, rings = view.u, view.v, view.h0, view.rings
    behind = [view.behind(which) for which in ((-1, 1) if kind == "dowel" else (1,))]

    def depth_room(point, radius):
        return min(b.within(point, radius) for b in behind)

    try:
        pins, skipped, notes = CON.plan(rings, clearance=plan_c, wall=wall, depth_room=depth_room,
                                        diameter=spec.get("diameter") or None,
                                        depth=(spec.get("depth") or None) if kind != "ball" else None,
                                        keyed=int(spec.get("count", 2)) >= 2 and kind != "ball",
                                        technology=technology, word=word, grids=view.grids)
    except CON.ConnectorError as why:
        raise CutError(str(why)) from why
    ball = None
    if kind == "ball":
        if len(pins) > 1 or skipped:
            raise CutError(f"A ball joint joins one limb, and this cut passes through {len(pins) + skipped} separate "
                           "places. Move the cut so it crosses one arm, leg or neck only, or use pins.")
        p = pins[0]
        _, _, ball = CON.ball_profiles(p["d"], c, technology)
        need = CON.hole_radius(p["d"] / 2 + c) + wall
        room_for = depth_room(np.array([p["x"], p["y"]]), need) - wall
        if room_for < ball["socket_depth"] - 1e-9:
            raise CutError(f"The socket for a {p['d']:g} mm ball needs {ball['socket_depth']:.1f} mm of material "
                           f"behind the cut face with {wall:g} mm of wall, and there is {max(room_for, 0):.1f} mm. "
                           "Move the cut to a thicker place, choose a smaller ball, or use pins.")
        p["depth"] = ball["socket_depth"]
        # The flat cut faces meet when the upper part has turned far enough to close the gap
        # at the face's edge nearest the axis: that, not the neck, usually stops it first.
        edge = float(CON.room(rings, np.array([[p["x"], p["y"]]]))[0])
        if edge > 0:
            ball["tilt"] = min(ball["tilt"], float(np.degrees(np.arcsin(min(1.0, ball["gap"] / edge)))))
    profiles = {}
    try:
        for p in pins:
            if kind == "snap":
                profiles[id(p)] = CON.snap_profiles(p["d"], p["depth"], c, technology)[:2]
            elif kind == "ball":
                profiles[id(p)] = CON.ball_profiles(p["d"], c, technology)[:2]
    except CON.ConnectorError as why:
        raise CutError(str(why)) from why

    new, holes, faces = [], {-1: [], 1: []}, {-1: [], 1: []}
    base = [len(V)]

    def add(points):
        ids = np.arange(base[0], base[0] + len(points))
        new.append(points)
        base[0] += len(points)
        return ids

    def solid_end(centre, r, into, length, on_plane_ids, toward_axis, which, end_normal):
        """A wall from the ring on the plane to one `length` along `into`, and its end."""
        far = add(CON.ring(centre + into * length, u, v, r))
        middle = add((centre + into * length)[None])[0]
        wall_faces = CON.tube(on_plane_ids, far)
        end = CON.fan(far, middle)
        # Only new corners are used here: orient them on their own, then number them back.
        local = np.vstack(new)
        first = len(V)
        mid = local[wall_faces - first].mean(axis=1) - centre
        radial = mid - np.outer(mid @ n, n)
        faces[which].append(CON.orient(local, wall_faces - first, -radial if toward_axis else radial) + first)
        faces[which].append(CON.orient(local, end - first, np.broadcast_to(end_normal, (len(end), 3))) + first)

    cu = c / unit
    for p in pins:
        centre = (p["x"] * u + p["y"] * v) / unit + h0 * n
        if kind in ("snap", "ball"):
            male, female = profiles[id(p)]
            for shape, which, cavity in ((male, -1, False), (female, 1, True)):
                pts, made_faces, on_face = CON.revolved([(a / unit, b / unit) for a, b in shape], centre, n, u, v,
                                                        base[0], cavity)
                add(pts)
                holes[which].append(on_face)
                faces[which].append(made_faces)
            continue
        r, depth = p["d"] / 2 / unit, p["depth"] / unit
        hole_r = CON.hole_radius(r + cu)
        if kind == "dowel":
            plane_ring = add(CON.ring(centre, u, v, hole_r))
            for which in (-1, 1):
                into = -n if which < 0 else n
                holes[which].append(plane_ring)
                solid_end(centre, hole_r, into, depth + cu, plane_ring, True, which, -into)
        else:
            peg_r = CON.hole_radius(r)               # flat sides on the pin's circle, like the hole's
            foot = add(CON.ring(centre, u, v, peg_r))
            holes[-1].append(foot)
            solid_end(centre, peg_r, n, depth, foot, False, -1, n)
            mouth = add(CON.ring(centre, u, v, hole_r))
            holes[1].append(mouth)
            solid_end(centre, hole_r, n, depth + cu, mouth, True, 1, -n)

    dowels = _dowels(pins, unit) if kind == "dowel" else None

    main = pins[0]
    key = next((p for p in pins if p["role"] == "key"), None)
    if kind == "snap":
        notes = notes + ["Snap pins are made to hold without glue: press the parts together until they click. "
                         "Print one pair first to check the fit on your printer. "
                         + ("Resin is brittle, so press gently and straight; if one cracks, glue it."
                            if technology == "resin" else
                            "In your slicer, lay the part with the holes on its cut face, and stand the part with "
                            "the pins on another flat face, pins pointing up.")]
    made = {"kind": kind, "count": len(pins), "keyed": key is not None,
            "diameter_mm": round(main["d"], 3), "key_diameter_mm": round(key["d"], 3) if key else None,
            "depth_mm": round(main["depth"], 3), "clearance_mm": round(c, 3), "wall_mm": round(wall, 3),
            "outlines_without": int(skipped),
            "pin_length_mm": round(main["depth"], 3) if kind == "pin" else None,
            "dowel_length_mm": round(2 * main["depth"], 3) if kind == "dowel" else None,
            "pins": [{"role": p["role"], "diameter_mm": round(p["d"], 3), "depth_mm": round(p["depth"], 3)}
                     for p in pins],
            "notes": notes,
            # For labels (taken out by cut): the circles to keep clear of, flat view, mm.
            "_clear": [(p["x"], p["y"], CON.hole_radius(p["d"] / 2 + plan_c)) for p in pins]}
    if kind == "snap":
        made["pin_length_mm"] = round(main["depth"], 3)
        made["ridge_mm"] = round(proud, 3)
    if ball is not None:
        made.update({"ball_diameter_mm": round(main["d"], 3), "neck_mm": round(ball["neck"], 3),
                     "apart_mm": round(ball["gap"], 3), "tilt_deg": round(ball["tilt"]),
                     "socket_depth_mm": round(ball["socket_depth"], 3), "height_mm": round(ball["height"], 3),
                     "keyed": False, "pin_length_mm": None})
    if kind == "pin" or kind == "snap":
        gap_needed = (max(p["depth"] for p in pins) + 2.0) / unit
    elif ball is not None:
        gap_needed = (ball["height"] + 2.0) / unit
    else:
        gap_needed = 0.0
    return (np.vstack(new) if new else np.zeros((0, 3))), holes, \
        {k: (np.vstack(v) if v else np.zeros((0, 3), dtype=np.int64)) for k, v in faces.items()}, dowels, made, \
        gap_needed


def _labels(V, Fo, side, on_plane, n, origin, spec, clear=(), view=None):
    """
    The same label engraved in both cut faces (engine/labels.py). Returns (new
    corners, each side's letter rings left open in its cap, each side's islands (the
    middles of letters) closed again, each side's new faces, what was made).

    `spec`: text (the label; outlines after the first numbered), height (0: worked
    out), depth (0: by technology), wall (material kept round and under the letters),
    technology, unit (mm in one model unit), lines ([(normal, origin)] of cuts still to
    come, kept clear of). `clear`: (x, y, radius) in mm in the flat view, the pins.
    """
    import manifold3d

    from engine import connectors as CON
    from engine import labels as LB
    from engine import text_mesh as TM

    unit = float(spec.get("unit") or 1.0)
    wall = float(spec.get("wall", 1.2))
    view = view or _FaceView(V, Fo, side, on_plane, n, origin, unit)
    if not view.loops:
        raise CutError("The cut has no face to label. Move the plane so it passes through the model.")
    u, v, h0, rings = view.u, view.v, view.h0, view.rings
    behind = [view.behind(which) for which in (-1, 1)]

    def depth_box(point, half_w, half_h, angle):
        return min(b.within_box(point, half_w, half_h, angle) for b in behind)

    # Up for the letters: the model's up where the cut stands on edge, its back on a level cut.
    up = np.array([0.0, 0.0, 1.0]) - n[2] * n
    if np.linalg.norm(up) < 0.3:
        up = np.array([0.0, 1.0, 0.0]) - n[1] * n
    up_angle = float(np.arctan2(up @ v, up @ u))
    lines = []
    for other_n, other_o in spec.get("lines") or ():
        other_n = _unit(other_n)
        along = np.cross(n, other_n)
        if np.linalg.norm(along) < 1e-6:
            continue                                     # parallel: it never crosses this face
        along /= np.linalg.norm(along)
        # The point on both planes nearest the origin of this one.
        A = np.array([n, other_n, along])
        point = np.linalg.solve(A, np.array([h0, float(np.dot(other_n, other_o)), 0.0]))
        e = np.array([along @ u, along @ v])
        lines.append((np.array([point @ u, point @ v]) * unit, e / np.linalg.norm(e)))
    try:
        base = TM.clean(spec.get("text") or "A")
    except TM.TextError as why:
        raise CutError(str(why)) from why

    def numbered(count):
        if count == 1:
            return [base]
        room = TM.MAX_CHARACTERS - len(str(count))
        if len(base) > room:
            raise TM.TextError(f"This cut makes {count} joints, so its label is numbered ({base[:room]}1, "
                               f"{base[:room]}2...): use up to {room} characters.")
        return [f"{base}{k + 1}" for k in range(count)]

    try:
        placed, notes = LB.plan(rings, numbered,
                                margin=wall, depth_box=depth_box, up_angle=up_angle, pins=clear, lines=lines,
                                height=spec.get("height") or None, depth=spec.get("depth") or None,
                                technology=spec.get("technology", "fdm"), grids=view.grids)
    except TM.TextError as why:
        raise CutError(str(why)) from why

    new, holes, islands, faces = [], {-1: [], 1: []}, {-1: [], 1: []}, {-1: [], 1: []}
    next_id = len(V)

    def area2(p):
        return float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])) / 2

    for label in placed:
        centre = np.array([label["x"], label["y"]])
        turn = up_angle + label["turn"] * np.pi / 2       # the letters' up, in this view
        d_up = np.array([np.cos(turn), np.sin(turn)])
        depth = label["depth"] / unit
        for which in (-1, 1):
            outward = n if which < 0 else -n
            into = -outward
            ou, ov = _basis(outward)
            floor2d, floor_ids = [], []
            for ring in label["rings"]:
                letter_edge = area2(ring) > 0              # an outer edge of a letter (else a hole in it)
                if which > 0:                             # seen from the other side: the mirror image
                    rel = ring - centre
                    ring = centre + 2 * np.outer(rel @ d_up, d_up) - rel
                    if label["turn"] == 1:                # and turned round, so both read upward
                        ring = 2 * centre - ring
                pts = (ring[:, 0:1] * u + ring[:, 1:2] * v) / unit + h0 * n
                flat2 = np.column_stack([pts @ ou, pts @ ov])
                if area2(flat2) < 0:
                    pts, flat2 = pts[::-1], flat2[::-1]    # anticlockwise seen from outside
                k = len(pts)
                corners = np.vstack([pts, pts + into * depth])
                top = np.arange(next_id, next_id + k)
                bottom = top + k
                new.append(corners)
                next_id += 2 * k
                (holes if letter_edge else islands)[which].append(top)
                left = np.cross(outward, np.roll(pts, -1, axis=0) - pts)    # toward the inside of the ring
                want = left if letter_edge else -left      # the engraved side
                wall_faces = CON.tube(np.arange(k), np.arange(k) + k)      # this ring's own corners
                faces[which].append(CON.orient(corners, wall_faces, np.vstack([want, want])) + top[0])
                floor_ids.append(bottom if letter_edge else bottom[::-1])
                floor2d.append(flat2 if letter_edge else flat2[::-1])
            tris = np.asarray(manifold3d.triangulate(floor2d), dtype=np.int64).reshape(-1, 3)
            floor = np.concatenate(floor_ids)[tris]
            # Anticlockwise in the view from outside is facing out, toward the opening.
            p2 = np.concatenate(floor2d)[tris]
            e1, e2 = p2[:, 1] - p2[:, 0], p2[:, 2] - p2[:, 0]
            inward = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0] < 0
            floor[inward] = floor[inward][:, ::-1]
            faces[which].append(floor)

    made = {"text": base, "labels": [{"text": p["text"], "height_mm": p["height"], "depth_mm": round(p["depth"], 3),
                                      "turned": bool(p["turn"])} for p in placed],
            "notes": notes}
    return (np.vstack(new) if new else np.zeros((0, 3))), holes, islands, \
        {k: (np.vstack(f) if f else np.zeros((0, 3), dtype=np.int64)) for k, f in faces.items()}, made


def _commonest(values, weights):
    """The row of `values` with the most weight."""
    rows, inverse = np.unique(np.asarray(values).reshape(len(values), -1), axis=0, return_inverse=True)
    return rows[np.argmax(np.bincount(inverse.ravel(), weights=weights, minlength=len(rows)))]


def cut(vertices, faces, origin, normal, *, keep: str = "both", gap: float = 0.0, corner_uv=None,
        face_values=None, connectors=None, labels=None, near=None, fixed=None) -> dict:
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

    `connectors` (both parts kept): pins or dowels across the cut, see `_connectors`;
    info then has "connectors", what was made. Their faces follow each part's cap, and
    dowels come last as parts of their own (part 2), standing beside the model.

    `labels` (both parts kept): the same letters engraved in both cut faces, clear of
    any pins, see `_labels`; info then has "labels".

    `near` (a point): cut only where the plane crosses the model nearest it (one arm,
    not the arm, the body and the other arm), and give each face to the side it is
    joined to; info then has "places", how many places the plane crosses. `fixed` (one
    per face, with `near`): parts already cut off, left where they are and never cut.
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
        raise Misses("The cut plane misses the model: move it so it passes through the model, then cut again.")
    place = _place(vertices, faces, s, d, n, near, fixed) if near is not None else None
    only = place[0] if place is not None else None
    V, Fo, side, source, uv, faces_cut = _split(vertices, faces, n, d, s, corner_uv, only,
                                               place[3] if place is not None else None)
    on_plane = np.zeros(len(V), dtype=bool)
    on_plane[: len(vertices)] = d == 0 if place is None else (d == 0) & place[1]
    on_plane[len(vertices):] = True
    if place is not None:
        pinned = np.asarray(fixed, dtype=bool)[source] if fixed is not None else None
        side = _sides_by_connection(V, Fo, side, on_plane, pinned)
    holes, extra_faces, dowels, made = {-1: [], 1: []}, None, None, None
    islands, labelled = {-1: [], 1: []}, None
    view = None
    if connectors or labels:
        unit = float((connectors or labels).get("unit") or 1.0)
        if labels and connectors and float(labels.get("unit") or 1.0) != unit:
            raise CutError("Pins and labels must be measured in the same unit.")
        view = _FaceView(V, Fo, side, on_plane, n, origin, unit)
    if connectors:
        if keep != "both":
            raise CutError("Pins and dowels join two parts: keep both parts to add them.")
        added, holes, extra_faces, dowels, made, gap_needed = _connectors(V, Fo, side, on_plane, n, origin,
                                                                          connectors, view)
        gap = max(float(gap), gap_needed)                # each pin clear of the other part
        made["gap_mm"] = round(float(gap), 3)
        V = np.vstack([V, added])
    if labels:
        if keep != "both":
            raise CutError("Labels mark the two faces that go together: keep both parts to add them.")
        clear = made.pop("_clear") if made else ()
        added, label_holes, islands, label_faces, labelled = _labels(V, Fo, side, on_plane, n, origin, labels, clear,
                                                                     view)
        V = np.vstack([V, added])
        for which in (-1, 1):
            holes[which] = list(holes[which]) + label_holes[which]
        extra_faces = {which: np.vstack([extra_faces[which], label_faces[which]]) if extra_faces is not None
                       else label_faces[which] for which in (-1, 1)}
    elif made:
        made.pop("_clear", None)

    parts_wanted = {"both": (-1, 1), "above": (1,), "below": (-1,)}[keep]
    out_v, out_f, out_src, out_part, out_uv = [], [], [], [], []
    out_vals = {k: [] for k, v in (face_values or {}).items() if v is not None}
    cap_area = [0.0, 0.0]
    loops_total, offset = 0, 0
    fills = {}                                       # the lower cap's colour, for the dowels
    lower = [], None                                 # the lower side's loops and cap
    for which in (-1, 1):
        rows = np.flatnonzero(side == which)
        if not len(rows):
            raise Misses("The cut plane only touches the model: move it so it passes through, then cut again.")
        f = Fo[rows]
        loops = _loops(f, on_plane)
        outward = n if which < 0 else -n
        bare = not (holes[-1] or holes[1] or islands[-1] or islands[1])
        if which > 0 and bare and _mirrored(lower[0], loops):
            cap = lower[1][:, ::-1]                      # the same corners on both sides, as a ball joint needs them
        else:
            cap, corners, _ = _cap_meshed(V, loops, outward, holes[which], islands[which])
            V = np.vstack([V, corners])
        if which < 0:
            lower = loops, cap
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
        if extra_faces is not None and len(extra_faces[which]):
            cap = np.vstack([cap, extra_faces[which]])  # the pins' walls and ends, coloured as the cap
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
            fills.setdefault("uv", point)
        for name in out_vals:
            values = np.asarray(face_values[name])
            per = values[source[rows]]
            fill = _commonest(values[source[along]], weights).astype(values.dtype)
            out_vals[name] += [per, np.broadcast_to(fill.reshape(values.shape[1:]), (len(cap),) + values.shape[1:])]
            fills.setdefault(name, fill)
        offset += len(used)

    if dowels is not None:
        # Beside the model, to the right of everything, standing on its lowest level.
        dv, df = dowels
        everything = np.concatenate(out_v)
        lo, hi = everything.min(axis=0), everything.max(axis=0)
        first = dv.min(axis=0)
        away = 2 * GAP_MM / float(connectors.get("unit") or 1.0)    # 10 mm, whatever the model's unit
        dv = dv + np.array([hi[0] + away - first[0], lo[1] - first[1], lo[2] - first[2]])
        out_v.append(dv)
        out_f.append(df + offset)
        out_src.append(np.full(len(df), -1, dtype=np.int64))
        out_part.append(np.full(len(df), 2, dtype=np.int8))
        if uv is not None:
            out_uv.append(np.broadcast_to(fills["uv"], (len(df), 3, 2)).astype(uv.dtype))
        for name in out_vals:
            values = np.asarray(face_values[name])
            out_vals[name].append(np.broadcast_to(np.asarray(fills[name]).reshape(values.shape[1:]),
                                                  (len(df),) + values.shape[1:]))
        offset += len(dv)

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
            **({"connectors": made} if made else {}),
            **({"labels": labelled} if labelled else {}),
            **({"places": place[2]} if place is not None else {}),
        },
    }
