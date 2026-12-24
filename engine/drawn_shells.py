"""
Which pieces of a model in overlapping shells go together when it is cut (engine/drawn_cut.py).

Many figures are not one surface: the arm is a shell of its own, pushed into the body. A cut
through the arm says nothing about the body, so what stays with what has to be found from where
the shells touch or run into each other, before anything moves.

Two shells that overlap have surfaces that cross, and two surfaces cross where an edge of one goes
through a face of the other. So every edge is followed by a ray through the other shells, which
needs no closed shells, no volume and no normals facing outwards. Each such place is a contact: a
face of either shell and the point they share, so when one of them is cut the contact says which of
its halves it is on. What leaves no crossing (a shell wholly inside another, or resting near it)
is asked by distance, last.
"""
from __future__ import annotations

import numpy as np

from engine import memory as MEM

# Nearer than this share of the model's size is touching: 1 micron in 100 mm, well over what the
# rays' single precision gets wrong and far under any gap a printer leaves.
TOUCH = 1e-5
SAMPLES = 40_000                   # points spread over the faces, for faces that only lie on each other
NEAR_BOXES = 24                    # more neighbours than this, and the box round them all is asked instead


def samples(triangles, spacing: float, most: int = 24):
    """Points over each triangle about `spacing` apart, its corners not included: (points, which triangle)."""
    long = np.linalg.norm(triangles - np.roll(triangles, -1, axis=1), axis=2).max(axis=1)
    steps = np.clip(np.ceil(long / max(spacing, 1e-300)), 1, most).astype(np.int64)
    points, of = [], []
    for n in np.unique(steps).tolist():
        rows = np.flatnonzero(steps == n)
        i, j = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
        keep = i + j < n
        a, b = (i[keep] + 1 / 3) / n, (j[keep] + 1 / 3) / n
        w = np.column_stack([1 - a - b, a, b])
        points.append(np.einsum("kc,rcx->rkx", w, triangles[rows]).reshape(-1, 3))
        of.append(np.repeat(rows, len(w)))
    return (np.concatenate(points), np.concatenate(of)) if points else (np.zeros((0, 3)), np.zeros(0, np.int64))


def _first_shell_hits(points, faces, start, way, length, step):
    """
    Every face of a mesh that each segment meets, its ends included: (which segment, face, point).
    `step`: how far past one hit the next is looked for.
    """
    import trimesh

    whole = trimesh.Trimesh(points, faces, process=False)
    MEM.need_rays(whole)
    scene = whole.ray
    rays, at = np.arange(len(start)), np.zeros(len(start))
    seg, tri, where = [], [], []
    for _ in range(200):                                 # a segment through a hundred walls is no model part
        if not len(rays):
            break
        f, r, p = scene.intersects_id(start[rays] + at[rays, None] * way[rays], way[rays], multiple_hits=False,
                                      return_locations=True)
        if not len(r):
            break
        r = rays[r]
        t = np.einsum("ij,ij->i", p - start[r], way[r])
        ok = t <= length[r]
        r, f, t = r[ok], f[ok], t[ok]
        seg.append(r)
        tri.append(f)
        where.append(start[r] + t[:, None] * way[r])
        at[r] = np.maximum(t, at[r]) + step
        rays = r[at[r] <= length[r]]
    if not seg:
        return np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros((0, 3))
    return np.concatenate(seg), np.concatenate(tri), np.concatenate(where)


def contacts(V, F, shell, lows, highs, size: float):
    """
    Where shells touch or cross: (face, face of another shell, point). `F`: the faces looked at and
    `shell` which shell each is of (0, 1, ...); `lows`, `highs`: each shell's box.
    """
    none = np.zeros((0, 2), dtype=np.int64), np.zeros((0, 3))
    n, tol = len(lows), TOUCH * size
    # Only faces inside the box of another shell can meet it.
    tri_lo, tri_hi = V[F].min(axis=1), V[F].max(axis=1)
    order = np.argsort(shell, kind="stable")
    bounds = np.searchsorted(shell[order], np.arange(n + 1))
    near = np.zeros(len(F), dtype=bool)
    for s in range(n):
        touch = (lows <= highs[s] + 2 * tol).all(axis=1) & (highs >= lows[s] - 2 * tol).all(axis=1)
        touch[s] = False
        if not touch.any():
            continue
        lo, hi = lows[touch], highs[touch]
        if len(lo) > NEAR_BOXES:
            lo, hi = lo.min(axis=0)[None], hi.max(axis=0)[None]
        mine = order[bounds[s]:bounds[s + 1]]
        for a, b in zip(lo - 2 * tol, hi + 2 * tol):
            near[mine] |= ((tri_lo[mine] <= b) & (tri_hi[mine] >= a)).all(axis=1)
    rows = np.flatnonzero(near)
    if not len(rows):
        return none
    f, own = F[rows], shell[rows]
    # The rays: each edge once, a hair longer at both ends, so a corner resting on a face meets it.
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, first, again = np.unique(e[:, 0] * np.int64(len(V)) + e[:, 1], return_index=True, return_inverse=True)
    a, b = V[e[first, 0]], V[e[first, 1]]
    of = first % len(rows)
    last = np.empty(len(first), dtype=np.int64)          # the face on the other side of each edge (itself at a rim)
    last[again.ravel()] = np.arange(len(e)) % len(rows)
    # And a short one through points over the faces, for two that lie on each other with every corner
    # of both outside the other.
    t = V[f]
    cross = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    area = np.linalg.norm(cross, axis=1)
    p, at = samples(t, max(np.sqrt(area.sum() / SAMPLES), size / 400))
    good = area[at] > 0
    p, at = p[good], at[good]
    nrm = cross[at] / area[at, None]
    start, end = np.vstack([a, p - nrm * tol]), np.vstack([b, p + nrm * tol])
    of, last = np.concatenate([of, at]), np.concatenate([last, at])
    length = np.linalg.norm(end - start, axis=1)
    ok = length > 0
    start, of, last, length, way = start[ok], of[ok], last[ok], length[ok], (end - start)[ok] / length[ok, None]
    start, length = start - way * tol, length + 2 * tol
    pairs, points = [], []
    # A ray must not meet its own shell, which is there at both its ends. Any two shells have numbers that
    # differ in some binary digit: so, digit by digit, those with a 0 against those with a 1.
    for bit in range(max(1, int(n - 1).bit_length())):
        one = (own >> bit) & 1
        for which in (0, 1):
            scene, rays = np.flatnonzero(one == which), np.flatnonzero(one[of] != which)
            if not len(scene) or not len(rays):
                continue
            used, local = np.unique(f[scene], return_inverse=True)
            seg, tri, where = _first_shell_hits(V[used], local.reshape(-1, 3), start[rays], way[rays], length[rays],
                                                2e-6 * size)
            for side in (of, last):                      # an edge's hit is on both its faces
                pairs.append(np.column_stack([rows[side[rays[seg]]], rows[scene[tri]]]))
                points.append(where)
    if not pairs:
        return none
    pairs, points = np.sort(np.vstack(pairs), axis=1), np.vstack(points)
    return pairs, points


def stretches(pairs, points, cuts):
    """
    More contacts for faces that meet along a line: the middle of each stretch of it between two cuts. Two
    cuts can cross the line between its ends, and what is between them is on halves that neither end is on.
    `cuts`: for each, (which contacts it matters to, how far each point is from it, with its sign).
    """
    order = np.lexsort((pairs[:, 1], pairs[:, 0]))
    sorted_ = pairs[order]
    new = np.flatnonzero(np.r_[True, (np.diff(sorted_, axis=0) != 0).any(axis=1), True]) if len(pairs) else np.zeros(1, int)
    more, where = [], []
    for a, b in zip(new[:-1], new[1:]):
        rows = order[a:b]
        if b - a < 2 or not any(mine[rows].any() for mine, _ in cuts):
            continue
        p = points[rows]
        one = rows[np.argmax(np.linalg.norm(p - p[0], axis=1))]          # the two ends, the furthest apart
        two = rows[np.argmax(np.linalg.norm(p - points[one], axis=1))]
        at = [0.0, 1.0]
        for mine, d in cuts:
            if mine[rows].any() and (d[one] > 0) != (d[two] > 0):
                at.append(float(d[one] / (d[one] - d[two])))
        at = np.sort(at)
        for t in (at[:-1] + at[1:]) / 2:
            more.append(pairs[one])
            where.append(points[one] + t * (points[two] - points[one]))
    return (np.array(more).reshape(-1, 2), np.array(where).reshape(-1, 3)) if more else (pairs[:0], points[:0])


def box_groups(lows, highs) -> list:
    """
    Boxes that touch or overlap, directly or through others, as lists of their numbers, by first number:
    what MeshService._parts calls one part. Worked out here because cutting by hand takes nothing from
    the modules that fit a model to a printer (tests/test_cutting_stays_by_hand.py); a test holds the
    two to the same answer.
    """
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    n = len(lows)
    if not n:
        return []
    hair = 1e-6 * max(1.0, float((highs.max(axis=0) - lows.min(axis=0)).max()))
    i, j = [], []
    for a in range(n):
        near = np.flatnonzero((lows[a:] <= highs[a] + hair).all(axis=1) & (highs[a:] >= lows[a] - hair).all(axis=1)) + a
        i.append(np.full(len(near), a))
        j.append(near)
    i, j = np.concatenate(i), np.concatenate(j)
    of = connected_components(sparse.coo_matrix((np.ones(len(i), np.int8), (i, j)), shape=(n, n)), directed=False)[1]
    return [np.flatnonzero(of == k) for k in range(int(of.max()) + 1)]


def welded(points, faces):
    """
    (corners, faces, whether it is sure) of a part with its overlapping shells made one, for measuring
    only: where an arm is pushed into a body, the end of it inside is no overhang. As it is where its
    shells do not touch; as it is and not sure where they cannot be joined (open, or facing inwards,
    which a cavity's wall does too).
    """
    import manifold3d
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    links = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]]])
    n = len(points)
    of = connected_components(sparse.coo_matrix((np.ones(len(links), np.int8), (links[:, 0], links[:, 1])),
                                                shape=(n, n)), directed=False)[1][faces[:, 0]]
    _, of = np.unique(of, return_inverse=True)
    count = int(of.max()) + 1 if len(of) else 0
    if count < 2:
        return points, faces, True
    t = points[faces]
    lows = np.array([np.full(3, np.inf)] * count)
    highs = -lows
    np.minimum.at(lows, of, t.min(axis=1))
    np.maximum.at(highs, of, t.max(axis=1))
    if len(box_groups(lows, highs)) == count:
        return points, faces, True
    try:
        solids = []
        for i in range(count):
            used, local = np.unique(faces[of == i], return_inverse=True)
            m = manifold3d.Manifold(manifold3d.Mesh64(np.array(points[used], np.float64, order="C"),
                                                      np.array(local.reshape(-1, 3), np.uint64, order="C")))
            if m.status() != manifold3d.Error.NoError or m.volume() <= 0:
                return points, faces, False
            solids.append(m)
        whole = manifold3d.Manifold.batch_boolean(solids, manifold3d.OpType.Add).to_mesh64()
    except Exception:                                    # noqa: BLE001 - 4.0 raises where 3.5 returns a status
        return points, faces, False
    return (np.asarray(whole.vert_properties, dtype=np.float64)[:, :3],
            np.asarray(whole.tri_verts, dtype=np.int64).reshape(-1, 3), True)
