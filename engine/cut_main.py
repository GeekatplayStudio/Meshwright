"""
A cut through the whole model that leaves small bits on (docs/design/PART_CUTTING.md): a level
cut over a rough base also crosses every stone and crack that stands a little higher, and each
would come off as a crumb. Here an outline is cut only where both sides of it are parts worth
having; a bump stays on the base, and a tassel hanging below the cut stays on the figure.
"""
from __future__ import annotations

import numpy as np

from engine import cut as CUT
from engine import drawn_shells as DS

SMALL = 0.02                                     # of the model's volume: less than this is left on
BLOCK = 500_000                                  # faces measured at a time
NOTHING_LARGE = ("This cut only takes off small bits. To cut them off as well, choose Through the whole model; or move the "
                 "cut.")


def place(model, at_plane, s, d, n, at):
    """
    As cut._place, for every outline with a part worth having on both sides: (which of the faces `at_plane`
    to cut, which corners belong to it, how many outlines there are, which flat faces go above). None where
    the plane crosses nothing; raises cut.Misses where everything it would take off is small.
    """
    V, F = model.V, model.F
    sub = F[at_plane]
    lines = CUT._outlines(V, sub, s, d, n)
    if lines is None:
        return None
    whole = _whole(model, at_plane, sub, lines, s, d, n, at)
    cut = [k for k in range(lines.rings) if whole[k]]
    if not cut:
        raise CUT.Misses(NOTHING_LARGE)
    # What runs inside an outline that is cut is cut with it: the wall of a hollow, a piece pushed in.
    for k in np.flatnonzero(~whole):
        point = lines.p2[np.flatnonzero(lines.ring == k)[0]]
        whole[k] = any(lines.inside(point, c) for c in cut)
    pick = whole[lines.ring]
    only = np.zeros(len(sub), dtype=bool)
    only[lines.rows[pick]] = True
    corners = np.zeros(len(V), dtype=bool)
    corners[lines.f[pick].ravel()] = True
    return only, corners, int(np.count_nonzero(np.sign(lines.area) == lines.outer)), lines.raised


def _whole(model, at_plane, sub, lines, s, d, n, at) -> np.ndarray:
    """For each outline, whether what is on either side of it would be a part worth having."""
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    V, F, rings = model.V, model.F, lines.rings
    across = (s[sub] > 0).any(axis=1) & (s[sub] < 0).any(axis=1)
    crossed = np.zeros(len(F), dtype=bool)
    crossed[at_plane[across]] = True
    # The side each face is on. One lying in the plane goes as the cut itself puts it (cut._split).
    side_of = np.sign(s[F].sum(axis=1)).astype(np.int8)
    flat = np.flatnonzero((s[sub] == 0).all(axis=1))
    side_of[at_plane[flat]] = np.where(lines.raised[flat], 1, CUT._flat_sides(V, sub[flat], n))
    # The runs of faces a cut through everything would leave.
    a, b, lo, hi = model.pairs()
    keep = ~(crossed[a] | crossed[b]) & ~((s[lo] == 0) & (s[hi] == 0) & (side_of[a] != side_of[b]))
    graph = sparse.coo_matrix((np.ones(int(keep.sum()), dtype=np.int8), (a[keep], b[keep])), shape=(len(F),) * 2)
    runs, run = connected_components(graph, directed=False)

    # Either side of an outline is joined to the runs beside it: across an edge of a face that is cut, or at a
    # corner on the plane. Numbered after the runs: below and above, outline by outline.
    ring_of = np.full(len(F), -1, dtype=np.int64)
    ring_of[at_plane[lines.rows]] = lines.ring
    links = []
    for one, two in ((a, b), (b, a)):
        beside = np.flatnonzero(crossed[one] & ~crossed[two])
        links.append((two[beside], ring_of[one[beside]]))
    at_corner = np.full(len(V), -1, dtype=np.int64)
    own = lines.f.ravel()
    on = s[own] == 0
    at_corner[own[on]] = np.repeat(lines.ring, 3)[on]
    rest = np.flatnonzero(~across)
    for i in range(3):
        links.append((at_plane[rest], at_corner[sub[rest, i]]))
    face, ring = (np.concatenate(x) for x in zip(*links))
    side = side_of[face]
    sure = ring >= 0
    face, ring, side = face[sure], ring[sure], side[sure]
    pairs = [(run[face], runs + 2 * ring + (side > 0))]
    # The wall of a hollow belongs with the outline round it.
    for k in np.flatnonzero(np.sign(lines.area) != lines.outer):
        for out in lines.around(int(k))[:1]:
            pairs.append((runs + 2 * np.array([k, k]) + [0, 1], runs + 2 * np.array([out, out]) + [0, 1]))
    # Pieces pushed into each other are one part, so far as they touch on the same side.
    if model.shells()[0] > 1:
        touch, points = model.contacts(np.arange(model.shells()[0]))
        high = (points - at) @ n
        known = (np.abs(high) > 4 * DS.TOUCH * model.size) & (~crossed[touch] | (ring_of[touch] >= 0)).all(axis=1)
        touch, high = touch[known], high[known, None]
        ends = np.where(crossed[touch], runs + 2 * ring_of[touch] + (high > 0), run[touch])
        pairs.append((ends[:, 0], ends[:, 1]))
    i, j = (np.concatenate(x) for x in zip(*pairs))
    total = runs + 2 * rings
    _, part = connected_components(sparse.coo_matrix((np.ones(len(i), dtype=np.int8), (i, j)), shape=(total, total)),
                                   directed=False)

    # Volumes measured from a point of the plane: the cut faces, which lie in it, add nothing.
    size = np.zeros(int(part.max()) + 1)
    for k in range(0, len(F), BLOCK):
        rows = np.flatnonzero(~crossed[k:k + BLOCK]) + k
        size += np.bincount(part[run[rows]], weights=_volumes(V[F[rows]] - at), minlength=len(size))
    rows = at_plane[across]
    volume, above = _volumes(V[F[rows]] - at), _share_above(d[F[rows]])
    known = ring_of[rows] >= 0
    node = runs + 2 * ring_of[rows][known]
    size += np.bincount(part[node + 1], weights=(volume * above)[known], minlength=len(size))
    size += np.bincount(part[node], weights=(volume * (1 - above))[known], minlength=len(size))
    worth = np.abs(size) >= SMALL * abs(size.sum())
    sides = part[runs:].reshape(-1, 2)
    return worth[sides].all(axis=1)


def _volumes(t) -> np.ndarray:
    """The signed volume between the origin and each triangle."""
    return np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6


def _share_above(h) -> np.ndarray:
    """How much of each triangle is over the plane, its corners `h` from it, some over and some under."""
    lone = np.where((h > 0).sum(axis=1) == 1, 1.0, -1.0)         # one corner over it, or not
    k = np.argmax(h * lone[:, None], axis=1)
    r = np.arange(len(h))
    tip, one, two = h[r, k], h[r, (k + 1) % 3], h[r, (k + 2) % 3]
    share = tip / (tip - one) * (tip / (tip - two))
    return np.where(lone > 0, share, 1 - share)
