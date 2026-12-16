"""
Hollow for resin (roadmap 2.7.0, docs/design/HOLLOW.md): the model's inside taken out
down to a wall of a set thickness, with drain holes to let the resin out, plugs to
close them if you like, and how much resin that saves.

A resin printer cures the whole cross-section of every layer, so a solid figure is
mostly resin nobody sees. Hollowed, it keeps a skin a couple of millimetres thick and
uses a fraction of the resin; but the hollow fills with liquid resin as it prints, so
it needs holes to drain, and a hollow open towards the build plate pulls like a
suction cup on every peel.

How (measured in HOLLOW.md §1-3):

1. Points on every triangle no further apart than a quarter of the voxel go into a
   point tree.
2. The voxels holding a point are the shell; the grid's closed-in voxels inside it are
   the inside (what `binary_fill_holes` gives, by labelling the spaces).
3. A rough distance to the surface over the inside (`distance_transform_edt`), made
   exact near the wall level from the point tree.
4. The inner surface is the level set at the wall thickness (marching cubes). It comes
   out closed and facing into the hollow, and is added to the model as it is: the
   model's own faces, uv, colours and filaments are untouched, vertex for vertex.
5. The wall is the distance from the inner surface to the model, found over the whole
   surface and not only its corners (a triangle is cut finer only where a bound says it
   could be thinner); if the thinnest is more than 5 % under the wall asked for (a
   coarse grid on a big model), the level moves in by the shortfall and the shell is
   made again.
6. Each cavity's shell is simplified (2.17.0, HOLLOW.md §3.6): marching cubes makes two
   or three triangles, many of them slivers, in every voxel the wall passes through.
   The simplified surface is measured the same way, and a share that leaves the wall
   more than 1 % of it thinner, is not closed, faces the wrong way or crosses itself
   gives way to the next (15 %, 35 %, 60 % of the faces), and then to the shell as
   marching cubes made it. Without fast_simplification (an optional package) every
   shell is kept as made.

Each closed hollow (a cavity) gets drain holes: by default two, at its lowest and its
highest point in the way the model stands now, each drilled straight out through the
nearest wall (so the hole is as short as the wall is thick). One near the build plate
drains it; the second lets air in, so the hollow never pulls like a suction cup. The
holes are a boolean on a float64 mesh (manifold3d), and every face that comes out of it
takes back its own uv, colour and filament through manifold3d's face ids.

Everything here works on plain arrays and knows nothing of the service; lengths are in
the model's units, `unit_mm` says how many millimetres one is.
"""
from __future__ import annotations

import time

import numpy as np

# The wall asked for, in mm: a default and the range offered. 2 mm is the usual
# advice for a hollowed resin model (HOLLOW.md, the card's sources); under 1 mm a
# hollow model is fragile and the wall may not survive washing.
WALL_MM = 2.0
WALL_MIN_MM, WALL_MAX_MM = 1.0, 10.0
# Drain holes: the diameter (mm) by default and the range, and how many a cavity gets.
DRAIN_MM = 3.0
DRAIN_MIN_MM, DRAIN_MAX_MM = 1.5, 10.0
HOLES_PER_CAVITY = 2
# The voxel is a quarter of the wall (0.8 % thin at worst, HOLLOW.md §2.1), but the
# grid is held to about this many cells (about 20 s on the spike's machine).
VOXEL_SHARE = 0.25
MAX_CELLS = 40_000_000
# A cavity smaller than this (mm³) is not made: each would need a hole, and they save
# nothing (HOLLOW.md §3.2).
SPECK_MM3 = 1.0
# The thinnest wall may be this share under the wall asked for (the PRD's acceptance).
WALL_TOLERANCE = 0.05
# The thinnest wall is found over the whole inner shell, not only at its corners, to
# within this share of the wall (HOLLOW.md §3.6). 2.7.0 read the corners only, which reads
# up to 0.03 mm thick where the wall curves round a re-entrant edge.
WALL_SURE = 0.005
# The search for it looks into this many triangles at a time.
THIN_BATCH = 25_000
# A hollow open towards the build plate smaller than this (mm³) is not worth a warning.
CUP_MM3 = 20.0
# A plug is the hole less this gap all round (engine/connectors.py CLEARANCE_MM resin).
PLUG_CLEARANCE_MM = 0.1
# Plugs stand beside the model on the plate, this far from it and from each other (mm).
PLUG_GAP_MM = 3.0
# The segments of a hole's circle: smooth enough at 10 mm, cheap at 1.5 mm.
HOLE_SEGMENTS = 32
CLICK_SLACK_MM = 1.0       # a clicked hole's ray starts this far outside the click
# The simplified shell (HOLLOW.md §3.6): the shares of a cavity's faces tried, fewest
# first; the first that passes every check is kept, else the shell as it was made. 60 %
# is for creased shells (a rippled ball, hair, folds), where fewer faces cut the creases.
SHELL_KEEP = (0.15, 0.35, 0.6)
# A cavity with fewer faces than this is not simplified: there is little to save, and a
# small shell has little room to stay clear of the wall.
SHELL_MIN_FACES = 2000
# A simplified cavity may hold this share less than the one marching cubes made: it
# moves into the hollow where it cannot keep a crease, which only thickens the wall,
# but past this the saving shown would no longer be the saving asked for.
SHELL_VOLUME_SHARE = 0.02
# Simplifying may take at most this share of the wall off the thinnest wall of the shell
# as made, and never below the PRD's 5 %. The shell as made is within about 2 % at a
# quarter-wall voxel (HOLLOW.md §3.6): the 5 % is the acceptance line, not a budget to
# spend on fewer triangles.
SHELL_WALL_SHARE = 0.01


class HollowError(Exception):
    """
    The model cannot be hollowed (or drilled) as asked; the message says why, in words.
    `why` names the reasons another user of `plan` has words of its own for (material_areas):
    "open" (not a closed solid), "hollow" (hollow already), "inside-out", or "".
    """

    def __init__(self, message: str = "", why: str = ""):
        super().__init__(message)
        self.why = why


# ---------------------------------------------------------------------- the shell

def surface_points(vertices, faces, spacing: float) -> np.ndarray:
    """Points on every triangle no further apart than `spacing`, none twice: the corners,
    each edge's points once (an edge is shared by two triangles), and each triangle's
    inside in rows parallel to its longest edge (so no triangle is skipped however thin).

    The inside goes by the triangle's area, not its longest edge: rows `spacing` apart
    across its height, points `spacing` apart along each row. A grid sized by the longest
    edge alone gives a sliver as many points as a fat triangle that long: a plate with
    lumps (manifold3d's long slivers) made 18 M points where 0.8 M cover it as closely,
    and every query against them was 20 times slower (2.16.0, HOLLOW.md §3.6)."""
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    out = [v[_used(f, len(v))]]
    # Only edges long enough to need points between their ends, each once.
    edges = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    edges = edges[np.linalg.norm(v[edges[:, 1]] - v[edges[:, 0]], axis=1) > spacing]
    edges.sort(axis=1)
    key = np.sort(edges[:, 0] * np.int64(len(v)) + edges[:, 1])
    key = key[np.concatenate([[True], key[1:] != key[:-1]])] if len(key) else key    # each once
    a, b = v[key // len(v)], v[key % len(v)]
    m = np.maximum(1, np.ceil(np.linalg.norm(b - a, axis=1) / spacing).astype(np.int64))
    for k in np.unique(m):
        if k < 2:
            continue                                   # its ends are the corners
        sel = m == k
        t = (np.arange(1, k) / k)[None, :, None]
        out.append((a[sel][:, None] + t * (b[sel] - a[sel])[:, None]).reshape(-1, 3))
    del a, b, edges, key, m
    # Each triangle as base p -> q (its longest edge) and apex c.
    tri = v[f]
    side = np.linalg.norm(np.roll(tri, -1, axis=1) - tri, axis=2)         # edge i runs from corner i to i + 1
    k = np.argmax(side, axis=1)
    rows_f = np.arange(len(f))
    p, q, c = tri[rows_f, k], tri[rows_f, (k + 1) % 3], tri[rows_f, (k + 2) % 3]
    length = side[rows_f, k]
    height = np.linalg.norm(np.cross(q - p, c - p), axis=1) / np.maximum(length, 1e-300)
    rows = np.ceil(height / spacing).astype(np.int64)                     # row r of `rows` at r / rows up
    inner = np.nonzero(rows >= 2)[0]
    if len(inner):
        per = rows[inner] - 1
        face = np.repeat(inner, per)
        r = np.arange(len(face)) - np.repeat(np.cumsum(per) - per, per) + 1
        t = r / rows[face]
        count = np.ceil(length[face] * (1.0 - t) / spacing).astype(np.int64)   # gaps along the row
        keep = count >= 2
        face, t, count = face[keep], t[keep], count[keep]
        # Rows with the same number of points share their steps along the row: laid out
        # together, a batch at a time (a big triangle on a fine grid can be millions).
        for gaps in np.unique(count):
            rows_k = np.nonzero(count == gaps)[0]
            u = (np.arange(1, gaps) / gaps)[None, :, None]
            step = max(1, 4_000_000 // int(gaps))
            for s_ in range(0, len(rows_k), step):
                rk = rows_k[s_:s_ + step]
                fr, tr = face[rk], t[rk, None]
                ra = p[fr] + tr * (c[fr] - p[fr])
                rb = q[fr] + tr * (c[fr] - q[fr])
                out.append((ra[:, None] + u * (rb - ra)[:, None]).reshape(-1, 3))
    return np.concatenate(out)


def _used(faces: np.ndarray, count: int) -> np.ndarray:
    """The vertices `faces` use, in order: np.unique(faces), which numpy 2.5 answers by
    hashing, five to fifty times slower on a few million corners."""
    used = np.zeros(count, dtype=bool)
    used[np.asarray(faces).ravel()] = True
    return np.flatnonzero(used)


def voxel_for(extents_mm, wall_mm: float) -> float:
    """The voxel (mm): a quarter of the wall, coarser only to keep the grid to MAX_CELLS."""
    h = float(wall_mm) * VOXEL_SHARE
    box = float(np.prod(np.asarray(extents_mm, dtype=np.float64) + 5 * h))
    if box / h ** 3 > MAX_CELLS:
        h = (box / MAX_CELLS) ** (1.0 / 3.0)
    return h


def _components(faces: np.ndarray, count: int):
    """The connected pieces of a triangle mesh: a label per face, and how many."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    f = np.asarray(faces, dtype=np.int64)
    rows = np.concatenate([f[:, 0], f[:, 1], f[:, 2]])
    cols = np.concatenate([f[:, 1], f[:, 2], f[:, 0]])
    graph = coo_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)), shape=(count, count))
    n, label = connected_components(graph, directed=False)
    return label[f[:, 0]], n


def _signed_volumes(vertices, faces, label, n) -> np.ndarray:
    """The signed volume of each piece (positive when its faces point outwards)."""
    v = np.asarray(vertices, dtype=np.float64)
    if len(v):
        v = v - (v.min(axis=0) + v.max(axis=0)) / 2.0      # far from the origin the sum loses its small end
    tri = v[np.asarray(faces, dtype=np.int64)]
    each = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])) / 6.0
    return np.bincount(label, weights=each, minlength=n)


def _clean(verts: np.ndarray, faces: np.ndarray):
    """Marching cubes keeps degenerate triangles (so it closes, HOLLOW.md §2.3): merge the
    corners that coincide and drop the triangles that collapse to a line or a point."""
    key = np.round(verts / max(1e-9, float(np.ptp(verts, axis=0).max()) * 1e-9)).astype(np.int64)
    _, first, inverse = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inverse = inverse.reshape(-1)
    f = inverse[faces]
    keep = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])
    f = f[keep]
    used = _used(f, len(first))
    remap = np.full(len(first), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return verts[first][used], remap[f]


# ---------------------------------------------------------------------- the lighter shell

def _filled(mask: np.ndarray) -> np.ndarray:
    """`mask` with every space it closes in filled: what ndimage.binary_fill_holes gives
    (the same faces-touching neighbours), in half the time, by labelling the spaces once
    rather than growing the outside a cell at a time."""
    from scipy import ndimage

    label, _ = ndimage.label(~mask)
    outside = np.unique(np.concatenate([label[0].ravel(), label[-1].ravel(), label[:, 0].ravel(),
                                        label[:, -1].ravel(), label[:, :, 0].ravel(), label[:, :, -1].ravel()]))
    space = np.zeros(int(label.max()) + 1, dtype=bool)
    space[outside] = True
    space[0] = True                                                  # label 0 is the mask itself
    return ~space[label] | mask


def _distance_inside(inside: np.ndarray, h: float) -> np.ndarray:
    """ndimage.distance_transform_edt(inside) * h, in single precision. The nearest
    outside cell is found by scipy; the distance to it is worked out here an axis at a
    time, rather than through a grid of every cell's indices in double precision (the
    same numbers, an eighth less time on a 5.8 M-cell grid)."""
    from scipy import ndimage

    nearest = ndimage.distance_transform_edt(inside, return_distances=False, return_indices=True)
    out = np.zeros(inside.shape, dtype=np.float32)
    for k in range(3):
        shape = [1, 1, 1]
        shape[k] = inside.shape[k]
        step = (nearest[k] - np.arange(inside.shape[k], dtype=nearest.dtype).reshape(shape)).astype(np.float32)
        out += step * step
    np.sqrt(out, out=out)
    out *= np.float32(h)
    return out


def _simplifier():
    """fast_simplification, or None: it is an optional package (requirements-optional.txt),
    and without it every shell is kept as marching cubes made it."""
    try:
        import fast_simplification
    except ImportError:
        return None
    return fast_simplification


def _closed(faces: np.ndarray) -> bool:
    """Whether every edge is in exactly two faces, once each way round: closed, and
    wound the same way throughout. A simplifier can fold or double faces."""
    f = np.asarray(faces, dtype=np.int64)
    if not len(f) or ((f[:, 0] == f[:, 1]) | (f[:, 1] == f[:, 2]) | (f[:, 2] == f[:, 0])).any():
        return False
    n = np.int64(f.max() + 1)
    a = np.concatenate([f[:, 0], f[:, 1], f[:, 2]])
    b = np.concatenate([f[:, 1], f[:, 2], f[:, 0]])
    key = np.sort(a * n + b)
    if (np.diff(key) == 0).any():
        return False                                   # an edge twice the same way round
    back = b * n + a
    at = np.searchsorted(key, back)
    return bool((key[np.minimum(at, len(key) - 1)] == back).all())


def _drillable(vertices, faces) -> bool:
    """Whether manifold3d, which cuts the drain holes, takes the shell as a closed solid:
    the drill's own judge, asked before the shell is kept rather than after."""
    import manifold3d as M

    try:
        shell = M.Manifold(M.Mesh64(vert_properties=np.array(vertices, dtype=np.float64, order="C"),
                                    tri_verts=np.array(faces, dtype=np.uint64, order="C")))
        return shell.status() == M.Error.NoError and shell.num_tri() > 0
    except Exception:                                    # noqa: BLE001 - its own error type only exists in 4.0
        return False


def _crossings(vertices, faces) -> np.ndarray:
    """The faces of a surface that cross another of its faces: one per face, True where
    it does. Two triangles cross when an edge of one passes through the other, so every
    edge is followed by a ray from one end to the other, and a face it meets on the way
    that shares neither end is a crossing. Marching cubes never crosses itself; a
    simplifier can, where a hollow is thinner than the triangles it makes."""
    import trimesh

    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    edges = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    edges.sort(axis=1)
    _, first = np.unique(edges[:, 0] * np.int64(len(v)) + edges[:, 1], return_index=True)
    edges = edges[first]
    start, end = v[edges[:, 0]], v[edges[:, 1]]
    length = np.linalg.norm(end - start, axis=1)
    ok = length > 0
    edges, start, end, length = edges[ok], start[ok], end[ok], length[ok]
    way = (end - start) / length[:, None]
    mesh = trimesh.Trimesh(v, f, process=False)
    slack = 1e-6 * float(np.ptp(v, axis=0).max()) + 1e-9
    hair = np.minimum(np.maximum(1e-4 * length, 1e-6 * float(np.abs(v).max())), 0.5 * length)

    def meets(rays, multiple):
        """(triangle, ray, crossing?, settled?) for the hits of these rays."""
        # From a hair along the edge: from its very end the nearest hit is nearly always a
        # face round that corner. The hair is above single precision's error, and far
        # under any crossing a simplifier makes.
        tri, ray, where = mesh.ray.intersects_id(start[rays] + way[rays] * hair[rays, None], way[rays],
                                                 multiple_hits=multiple, max_hits=16, return_locations=True)
        ray = rays[ray]
        t = np.einsum("ij,ij->i", where - start[ray], way[ray])
        inside = (t > slack) & (t < length[ray] - slack)
        near = (f[tri] == edges[ray, 0][:, None]).any(axis=1) | (f[tri] == edges[ray, 1][:, None]).any(axis=1)
        hit = inside & ~near
        # Embree works in single precision: a vertex 40 mm out is good to about 4e-6 mm, so
        # a ray along a sliver's edge can report its neighbour's neighbour. Each hit is
        # asked again in double precision, segment against triangle, before it counts.
        cand = np.nonzero(hit)[0]
        hit[cand] = _segment_meets_triangle(start[ray[cand]], end[ray[cand]], v[f[tri[cand]]])
        # A first hit past the far end settles its edge; a hit before it that is not a
        # crossing may hide one behind it.
        unsure = ~hit & (t < length[ray] - slack)
        return tri, ray, hit, unsure

    # First the nearest hit of each edge (one cast); only the edges whose nearest hit is
    # short of the far end and not a crossing are followed further, every hit on the way.
    tri, ray, hit, unsure = meets(np.arange(len(edges)), False)
    again = np.unique(ray[unsure])
    if len(again):
        tri2, ray2, hit2, _ = meets(again, True)
        tri, ray, hit = np.concatenate([tri, tri2]), np.concatenate([ray, ray2]), np.concatenate([hit, hit2])
    out = np.zeros(len(f), dtype=bool)
    if hit.any():
        out[tri[hit]] = True
        # The faces on either side of a crossing edge cross too.
        crossing = np.zeros(len(edges), dtype=bool)
        crossing[ray[hit]] = True
        bad = edges[crossing]
        ends = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
        n = np.int64(len(v))
        out |= np.isin(ends[:, 0] * n + ends[:, 1], bad[:, 0] * n + bad[:, 1]).reshape(3, -1).any(axis=0)
    return out


def _segment_meets_triangle(p0, p1, tri) -> np.ndarray:
    """Whether each segment p0 -> p1 meets its triangle, in double precision (Moller-
    Trumbore). The segment's own ends do not count (they are corners of the shell); a
    triangle's edges do, so a crossing exactly through an edge is not missed."""
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    d = p1 - p0
    h = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, h)
    ok = np.abs(det) > 1e-30
    det = np.where(ok, det, 1.0)
    s_ = p0 - tri[:, 0]
    u = np.einsum("ij,ij->i", s_, h) / det
    q = np.cross(s_, e1)
    w = np.einsum("ij,ij->i", d, q) / det
    t = np.einsum("ij,ij->i", e2, q) / det
    eps = 1e-9
    return ok & (t > eps) & (t < 1 - eps) & (u >= -eps) & (w >= -eps) & (u + w <= 1 + eps)


def _thinnest(vertices, faces, tree, sure: float, enough: float = np.inf, corner=None, give_up=None):
    """
    The thinnest wall over the whole of a shell: (best, least, corner). `best` is the
    thinnest found (a real point of the shell, so the wall is no thicker there); no point
    of the shell is thinner than `least`. Distances are to `tree`, points on the model;
    `corner` is the wall at each corner (measured here unless given).

    Corners alone read thick where the wall curves (the middle of a triangle across a
    curve sits nearer the outside than its corners), and points all over the shell cost a
    query each: 1.8 M of them took 38 s on a plate. So a triangle is only looked into where
    it could be thinner than the thinnest found by more than `sure`, and (to answer only
    "is it under `enough`?") under `enough`: cut in four at its midpoints, which are
    measured, and asked again. With `enough` left out, best - least <= sure. With
    `give_up`, the search stops as soon as something thinner than that is found.
    """
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    if corner is None:
        corner = tree.query(v, workers=-1)[0]
    best = least = float(corner.min())
    # A batch at a time, those with the thinnest corners first: a flat wall has every
    # triangle near the mark, and all of them cut up at once took 4 GB. What the first find
    # spares the rest, and a batch settled against an earlier, thicker find still holds.
    order = np.argsort(corner[f].min(axis=1), kind="stable") if len(f) > THIN_BATCH else None
    for start in range(0, len(f), THIN_BATCH):
        some = f if order is None else f[order[start:start + THIN_BATCH]]
        used = _used(some, len(v))
        remap = np.zeros(len(v), dtype=np.int64)
        remap[used] = np.arange(len(used))
        best, low = _thinnest_of(v[used], remap[some], tree, sure, enough, np.asarray(corner, dtype=np.float64)[used],
                                 give_up, best)
        least = min(least, low)
        if give_up is not None and best < give_up:
            break
    return best, min(best, least), corner


def _thinnest_of(point, f, tree, sure: float, enough: float, dist, give_up, best: float):
    """_thinnest for one batch of triangles: (the thinnest found so far, the least any of
    these can be). `dist`: the wall at each of `point`; `best`: the thinnest found before."""
    settled = np.inf
    # The triangles still asked, as corners into `point` (and `dist`, the wall there). A
    # midpoint is shared by the triangles either side of its edge: measured once. Each of
    # the four a triangle is cut into is the same shape at half the size, so its longest
    # edge and the circle round it are halved, not measured again.
    edge, reach = _triangle_sizes(point[f[:, 0]], point[f[:, 1]], point[f[:, 2]])
    for _ in range(12):
        low = _least_on_triangle(dist[f].min(axis=1), edge, reach)
        ask = (low < best - sure) & (low < enough) & (low < give_up if give_up is not None else True)
        if (~ask).any():
            settled = min(settled, float(low[~ask].min()))
        if not ask.any() or (give_up is not None and best < give_up):
            return best, min(settled, float(low.min()))
        f, edge, reach = f[ask], np.tile(edge[ask] / 2, 4), np.tile(reach[ask] / 2, 4)
        pair = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
        key, mid = np.unique(pair[:, 0] * np.int64(len(point)) + pair[:, 1], return_inverse=True)
        new = (point[key // len(point)] + point[key % len(point)]) / 2
        d = tree.query(new, workers=-1)[0]
        best = min(best, float(d.min()))
        mid = mid.reshape(3, -1) + len(point)                         # the midpoints of edges 01, 12, 20
        point, dist = np.concatenate([point, new]), np.concatenate([dist, d])
        m01, m12, m20 = mid
        f = np.concatenate([np.stack([f[:, 0], m01, m20], 1), np.stack([m01, f[:, 1], m12], 1),
                            np.stack([m20, m12, f[:, 2]], 1), np.stack([m01, m12, m20], 1)])
    # Still asking after 12 halvings: something touches the outside. Say the least it can be.
    # (Within a four-thousandth of a triangle's edge of `best`, which is still a point found.)
    return best, min(settled, float(_least_on_triangle(dist[f].min(axis=1), edge, reach).min()))


def _triangle_sizes(a, b, c):
    """Each triangle's longest edge, and the radius of the smallest circle round it (half
    the longest edge where the triangle is right or obtuse, else the circle through its
    corners)."""
    ab, bc, ca = (np.einsum("ij,ij->i", q - p, q - p) for p, q in ((a, b), (b, c), (c, a)))
    longest = np.maximum(np.maximum(ab, bc), ca)
    rest = ab + bc + ca - longest
    area16 = 2 * (ab * bc + bc * ca + ca * ab) - (ab * ab + bc * bc + ca * ca)    # 16 x area squared
    acute = (longest < rest) & (area16 > 0)
    reach2 = np.where(acute, ab * bc * ca / np.where(acute, area16, 1.0), longest / 4)
    return np.sqrt(longest), np.sqrt(np.minimum(reach2, longest / 3))


def _least_on_triangle(least_corner, edge, reach):
    """For each triangle, a number its least distance to the model cannot be under, from
    the wall at its least corner, its longest edge and the radius `reach` of the smallest
    circle round it.

    The distance is 1-Lipschitz, so it is at least the least corner less the longest edge.
    Where that is above nought, it is also semiconcave on the triangle with constant 1 / m
    (m its least there): at any point, at least the corners' weighted mean less (1 / 2m)
    times the weighted spread of the corners about that point, which is at most reach²
    (L² / 3 for an even triangle, less for a long one). So m >= c - reach² / 2m, and m is
    at least the larger root of m² - c m + reach² / 2 = 0. Near the wall the triangle
    measures, that is the least corner less about reach² / 4."""
    lip = least_corner - edge
    disc = least_corner ** 2 - 2.0 * reach ** 2
    root = np.sqrt(np.maximum(disc, 0.0))
    small, large = (least_corner - root) / 2.0, (least_corner + root) / 2.0
    sound = (lip > 0) & (disc >= 0) & (lip > small)
    return np.where(sound, np.maximum(lip, large), lip)


def _simplified(fs, verts: np.ndarray, faces: np.ndarray, keep: float):
    """One cavity's shell simplified to `keep` of its faces, or None if that failed. The
    simplifier works in single precision with fixed tolerances (engine/mesh_reducer.py),
    so it is shown the shell about the origin at a working size, and the answer put back."""
    centre = (verts.min(axis=0) + verts.max(axis=0)) / 2.0
    size = float(np.ptp(verts, axis=0).max())
    if size <= 0:
        return None
    factor = 100.0 / size
    try:
        sv, sf = fs.simplify(np.ascontiguousarray((verts - centre) * factor, dtype=np.float64),
                             np.ascontiguousarray(faces, dtype=np.int32),
                             target_count=max(4, int(len(faces) * keep)))
    except Exception:                                  # noqa: BLE001 - a failure keeps the shell as made
        return None
    sv = np.asarray(sv, dtype=np.float64) / factor + centre
    sf = np.asarray(sf, dtype=np.int64)
    if not len(sf):
        return None
    used = _used(sf, len(sv))
    remap = np.full(len(sv), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return sv[used], remap[sf]


def _facing_into_hollow(verts, faces, made) -> bool:
    """Whether every face of a simplified shell faces the way the shell as made faces
    there (into the hollow): a face turned over by the simplifier faces back into the
    wall. Asked of the six nearest faces as made (`made`, from _made_faces), so a face in
    a crease, which has made faces either side of it, is judged by the side it lies on.

    Two other ways were tried and took sound faces in creases for turned ones: the grid
    gradient of the distance field, which points across the crease, and the direction
    from the nearest point of the model (19 sound faces flagged on a rippled ball)."""
    made_tree, made_normal = made
    tri = verts[faces]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    size = np.linalg.norm(normal, axis=1)
    big = size > 1e-12 * float(np.ptp(verts, axis=0).max()) ** 2                    # a speck of a face has no direction to ask
    _, near = made_tree.query(tri[big].mean(axis=1), k=min(6, len(made_normal)), workers=-1)
    near = near.reshape(len(near), -1)
    cos = np.einsum("ikj,ij->ik", made_normal[near], normal[big] / size[big][:, None])
    return bool((cos.max(axis=1) > 0).all())


def _made_faces(verts, faces):
    """The shell as made, for _facing_into_hollow: its face centres, searchable, and its
    faces' unit normals. Built once for every share tried."""
    from scipy.spatial import cKDTree

    tri = verts[faces]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-300)[:, None]
    return cKDTree(tri.mean(axis=1), leafsize=48, balanced_tree=False, compact_nodes=False), normal


def _lighter_shell(pieces, *, tree, solid, lo, h, wall_mm, sure, progress=None):
    """
    Each cavity's shell simplified where that keeps it sound, else as it was made.
    `pieces`: [(verts, faces, wall at each corner, thinnest found, least it can be)] as
    marching cubes made them; the thinnest wall of a shell as made is only found to
    within `sure` when it is needed (when a simplified shell comes close, or when the
    shell is kept as made).

    A simplified shell is kept only if it is closed and wound one way (and manifold3d,
    which cuts the holes, agrees), faces into the hollow, lies within the model, holds
    the cavity to SHELL_VOLUME_SHARE, does not cross itself, and its thinnest wall,
    found over its whole surface to within `sure`, is no more than SHELL_WALL_SHARE of `wall_mm` under the
    shell as made's and not under the PRD's floor (where the shell as made is under that
    already, no thinner than it). The shares in SHELL_KEEP are tried fewest first. Then no
    simplified shell may cross another; one that does is put back as made.

    Returns ([(verts, faces, wall at each corner, thinnest wall, simplified)], how many
    simplified). Every thinnest wall returned is found to within `sure`.
    """
    import trimesh.ray

    def made(i):
        """Cavity i as made, its thinnest wall found to within `sure`."""
        verts, faces, corner, best, least = pieces[i]
        if best - least > sure:
            best, least, _ = _thinnest(verts, faces, tree, sure, corner=corner)
            pieces[i] = (verts, faces, corner, best, least)
        return verts, faces, corner, best

    def made_as_thin(i, mark):
        """Whether cavity i as made is somewhere as thin as `mark`. Asked as a yes or no,
        this looks into far fewer triangles than finding its thinnest to within `sure`:
        only those that could reach `mark`, and it stops at the first point that does."""
        verts, faces, corner, best, least = pieces[i]
        if best <= mark or least > mark:
            return best <= mark
        # Where it is thin is most likely where its corners are: those triangles first.
        some = max(1000, len(faces) // 100)
        first = np.argpartition(corner[faces].min(axis=1), min(len(faces) - 1, some))[:some]
        found = _thinnest(verts, faces[first], tree, 0.02 * sure, enough=mark, corner=corner, give_up=mark)[0]
        if found <= mark:
            pieces[i] = (verts, faces, corner, found, least)
            return True
        found, low, _ = _thinnest(verts, faces, tree, 0.02 * sure, enough=mark, corner=corner, give_up=mark)
        if found <= mark:
            pieces[i] = (verts, faces, corner, found, least)
            return True
        # Nowhere under `mark`, or (found within a ten-thousandth of the wall over it) too
        # close to say: refused either way, which is the safe side.
        pieces[i] = (verts, faces, corner, min(best, found), max(least, low))
        return False

    pieces = list(pieces)
    out = [None] * len(pieces)
    fs = _simplifier()
    # Without embree the crossing check would take minutes in Python: keep the shells as made.
    if fs is None or not trimesh.ray.has_embree or not any(len(piece[1]) >= SHELL_MIN_FACES for piece in pieces):
        return [(*made(i), False) for i in range(len(pieces))], 0
    say = progress or (lambda *_: None)
    say("Simplifying the inner wall")
    dims = np.asarray(solid.shape)
    floor_mm = wall_mm * (1 - WALL_TOLERANCE)

    for i, (verts, faces, _, _, _) in enumerate(pieces):
        if len(faces) < SHELL_MIN_FACES:
            out[i] = (*made(i), False)
            continue
        made_vol = abs(_signed_volumes(verts, faces, np.zeros(len(faces), dtype=np.int64), 1)[0])
        facing = None
        # Each share is simplified from the next larger one where that is to hand: a
        # quarter of the time, and as thick a wall (HOLLOW.md §3.6). The larger is made
        # first, so when the fewest faces thin the wall too far it is ready to try.
        tried = {}
        for keep in SHELL_KEEP:
            if keep not in tried:
                larger = [k for k in SHELL_KEEP if k > keep]
                if larger and larger[0] not in tried:
                    tried[larger[0]] = _simplified(fs, verts, faces, larger[0])
                source = tried.get(larger[0]) if larger else None
                tried[keep] = (_simplified(fs, *source, keep / larger[0]) if source is not None
                               else _simplified(fs, verts, faces, keep))
            cand = tried[keep]
            if cand is None:
                continue
            sv, sf = cand
            if len(sf) >= len(faces) or not _closed(sf) or _components(sf, len(sv))[1] != 1:
                continue
            vol = -_signed_volumes(sv, sf, np.zeros(len(sf), dtype=np.int64), 1)[0]
            if abs(vol - made_vol) > SHELL_VOLUME_SHARE * made_vol:
                continue
            cell = np.floor((sv - lo) / h).astype(np.int64)
            if (cell < 0).any() or (cell >= dims).any() or not solid[cell[:, 0], cell[:, 1], cell[:, 2]].all():
                continue
            # No more than SHELL_WALL_SHARE of the wall thinner than the shell as made, and
            # not under the floor unless the shell as made is under it too, and then no
            # thinner: so the shell as made must be somewhere as thin as this mark.
            def mark(thinnest):
                return thinnest + SHELL_WALL_SHARE * wall_mm if thinnest >= floor_mm else thinnest

            # Its thinnest is no more than its thinnest corner: when the shell as made is
            # thicker than even that allows, it is refused before it is measured all over.
            corners = tree.query(sv, workers=-1)[0]
            if not made_as_thin(i, mark(float(corners.min()))):
                continue
            thinnest = _thinnest(sv, sf, tree, sure, corner=corners)[0]
            if not made_as_thin(i, mark(thinnest)):
                continue
            if facing is None:
                facing = _made_faces(verts, faces)
            if not _facing_into_hollow(sv, sf, facing) or not _drillable(sv, sf) or _crossings(sv, sf).any():
                continue
            out[i] = (sv, sf, corners, thinnest, True)
            break
        if out[i] is None:
            out[i] = (*made(i), False)
    # No simplified shell may cross another. A crossing found puts back every simplified
    # shell it touches, and the rest are asked again (a shell as made never crosses
    # another as made). Only shells whose boxes meet a simplified one's can reach it.
    while True:
        lighter = [i for i, piece in enumerate(out) if piece[4]]
        if len(out) < 2 or not lighter:
            return out, len(lighter)
        boxes = [(piece[0].min(axis=0) - h, piece[0].max(axis=0) + h) for piece in out]
        asked = [i for i in range(len(out)) if any(
            j != i and (boxes[i][0] <= boxes[j][1]).all() and (boxes[j][0] <= boxes[i][1]).all() for j in lighter)]
        if not asked:
            return out, len(lighter)
        verts, faces, owner, offset = [], [], [], 0
        for i in asked:
            v, f = out[i][0], out[i][1]
            verts.append(v)
            faces.append(f + offset)
            owner.append(np.full(len(f), i))
            offset += len(v)
        crossed = _crossings(np.concatenate(verts), np.concatenate(faces))
        bad = set(np.unique(np.concatenate(owner)[crossed]).tolist()) & set(lighter)
        if not bad:
            return out, len(lighter)
        for i in bad:
            out[i] = (*made(i), False)


def _grid(v, f, h, say) -> dict:
    """
    The model (mm) on a grid of `h`: {lo, shell (the cells its surface runs through), solid
    (those and all within), inside (solid less shell), pts (points on the surface a quarter of
    a cell apart), faces (the model's, without the parts wholly inside another), buried (the
    indices of those parts' faces), buried_parts}. A model that is not a solid, is hollow
    already or is partly inside out is refused in words.
    """
    from scipy import ndimage

    lo_mm, hi_mm = v.min(axis=0), v.max(axis=0)
    lo = lo_mm - 2 * h
    dims = np.ceil((hi_mm - lo_mm) / h).astype(np.int64) + 5
    part, parts = _components(f, len(v))
    buried, buried_parts = np.zeros(0, dtype=np.int64), 0
    while True:
        say("Finding the surface")
        pts = surface_points(v, f, h * 0.25)
        idx = np.floor((pts - lo) / h).astype(np.int32)
        shell = np.zeros(dims, dtype=bool)
        shell[idx[:, 0], idx[:, 1], idx[:, 2]] = True
        del idx
        solid = _filled(shell)
        inside = solid & ~shell
        if not inside.any():
            raise HollowError("This model is not a closed solid, so it has no inside to hollow. Press Repair first.",
                              why="open")
        if parts > 1:
            # A part with no corner near the outside is buried in another (an eye inside a
            # head): left in, it would lie loose in the hollow. Planned without it.
            near_out = ndimage.binary_dilation(~solid, iterations=2)
            cell = np.clip(np.floor((v - lo) / h).astype(np.int64), 0, dims - 1)
            open_vertex = near_out[cell[:, 0], cell[:, 1], cell[:, 2]]
            seen = np.ones(parts, dtype=bool)              # loose vertices (no faces) are no part
            seen[part] = False
            seen[part[open_vertex[f].any(axis=1)]] = True
            inward = _signed_volumes(v, f, part, parts) < -SPECK_MM3
            if (inward & ~seen).any():
                raise HollowError("This model is hollow inside already: it has a closed space within it. Rather than "
                                  "hollowing it again, press Add a drain hole and click on the model to let the resin "
                                  "out of that space.", why="hollow")
            if (inward & seen).any():
                raise HollowError("Part of this model is inside out (its faces point inwards), so its inside cannot be "
                                  "found. Press Repair first, then hollow it.", why="inside-out")
            if not seen.all():
                buried, buried_parts = np.nonzero(~seen[part])[0], int(np.count_nonzero(~seen))
                f, parts = np.delete(f, buried, axis=0), 1
                del pts, shell, solid, inside, near_out
                continue
        return {"lo": lo, "shell": shell, "solid": solid, "inside": inside, "pts": pts, "faces": f,
                "buried": buried, "buried_parts": buried_parts}


def sample_spacing(h: float, deep: float) -> float:
    """How far apart the points on a surface may be to measure `deep` from it, on a grid of
    `h`: a quarter of a cell, or more where that reads under 0.002 mm too far (points s apart
    read at most s * s / (4 * deep) too far). Every point nearer than the nearest by less
    than that is looked at by a query, so points much closer than the depth needs make it
    hundreds of times slower (0.06 mm apart and 10 mm deep: 341 us a query)."""
    return max(h * 0.25, float(np.sqrt(0.008 * deep)))


def thin_to(skin: float) -> float:
    """How closely (mm) a skin's thinnest place is found: as a 2 mm wall's is. Finer than a
    hundredth of a millimetre says nothing about a print, and costs a thin skin minutes."""
    return max(WALL_SURE * skin, 0.01)


def near_surface(field, known, shell, tree, lo, h, spacing) -> None:
    """
    `field` (the distance from the surface, right where `known`) made right in the cells the
    surface runs through (`shell`) too, less than nought on the other side of it. Left at
    nought, as a hollow's wall can afford, they push a surface less than two cells deep out
    of place by up to a fifth.

    How far such a cell's middle is comes from `tree` (points `spacing` apart, so to within
    a little); which side it is on, and where within that little, from the two cells next
    to it on the known side, carried on in a straight line.
    """
    cells = np.stack(np.nonzero(shell), 1)
    far = tree.query(lo + (cells + 0.5) * h, workers=-1)[0]
    near = np.sqrt(np.maximum(far ** 2 - spacing ** 2 / 2.0, 0.0))
    known = known.copy()
    size = np.asarray(field.shape)
    for _ in range(3):                                  # a slanted surface runs through cells two or three deep
        if not len(cells):
            return
        rise, value = np.full(len(cells), -np.inf), np.zeros(len(cells))
        for axis in range(3):
            for way in (-1, 1):
                one, two = cells.copy(), cells.copy()
                one[:, axis] += way
                two[:, axis] += 2 * way
                ok = (two[:, axis] >= 0) & (two[:, axis] < size[axis])
                at = np.nonzero(ok)[0]
                one, two = tuple(one[at].T), tuple(two[at].T)
                both = known[one] & known[two]
                d1, d2 = field[one].astype(np.float64), field[two].astype(np.float64)
                better = both & (d2 - d1 > rise[at])    # the way that leads most directly away
                at = at[better]
                rise[at], value[at] = (d2 - d1)[better], (2 * d1 - d2)[better]
        found = np.isfinite(rise)
        done = tuple(cells[found].T)
        field[done] = np.sign(value[found]) * np.clip(np.abs(value[found]), near[found], far[found])
        known[done] = True
        cells, far, near = cells[~found], far[~found], near[~found]


def plan(vertices, faces, *, wall_mm: float = WALL_MM, unit_mm: float = 1.0, voxel_mm: float = 0.0,
         limits=(WALL_MIN_MM, WALL_MAX_MM), progress=None, grids: dict | None = None) -> dict:
    """
    The inner shell for a wall `wall_mm` thick, and what it saves, without changing
    anything. Returns {inner_vertices, inner_faces (numbered from 0), cavities: [{volume_mm3,
    low, high (points, model units), faces: (start, stop) into inner_faces}], wall: {min_mm,
    p01_mm, mean_mm}, solid_mm3, cavity_mm3, voxel_mm, relevelled, cups: [{volume_mm3,
    point}], buried: indices of the faces of parts wholly inside another (they would lie
    loose in the hollow: the caller takes them out), buried_parts: how many, shell:
    {faces_made (by marching cubes), faces (kept), simplified (cavities whose shell was
    simplified), cavities}, seconds}. The thinnest wall is found over the whole inner shell,
    to within WALL_SURE of the wall; the 1st percentile and the mean are of its corners.
    No cavity (the model is nowhere thicker than two walls) is an answer, not an error:
    cavities is empty. A model with a
    closed space inside it already (a part facing inwards) is refused in words.

    For material_areas, whose skins are a thickness and not at least one: `limits`, the
    walls taken (thinner and deeper than a resin wall), and `grids`, a dict to keep the grid
    in from one depth of a model to the next. With it the wall is `wall_mm` everywhere, never
    made deeper all round to keep its thinnest place (an edge, on a coarse grid) up to it,
    and cups are not looked for.
    """
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from skimage.measure import marching_cubes

    began = time.perf_counter()
    say = progress or (lambda *_: None)
    unit = float(unit_mm)
    wall = float(wall_mm)
    skin = grids is not None
    sure = thin_to(wall) if skin else WALL_SURE * wall
    if not (limits[0] <= wall <= limits[1]):
        raise HollowError(f"Choose a wall from {limits[0]:g} to {limits[1]:g} mm thick.")
    v = np.asarray(vertices, dtype=np.float64) * unit
    f = np.asarray(faces, dtype=np.int64)
    if not len(f):
        raise HollowError("There is no model to hollow.")
    h = float(voxel_mm) or voxel_for(v.max(axis=0) - v.min(axis=0), wall)
    grid = grids.get(h) if skin else None
    if grid is None:
        if skin:
            grids.clear()                                  # one at a time: they are large
        grid = _grid(v, f, h, say)
        if skin:
            grids[h] = grid
    lo, shell, solid, inside, f = (grid[k] for k in ("lo", "shell", "solid", "inside", "faces"))
    spacing = sample_spacing(h, wall) if skin else h * 0.25
    tree = grid.get("tree")
    if tree is None or spacing > 1.5 * grid["spacing"]:
        pts = grid.pop("pts", None)
        if pts is None or spacing > h * 0.25:
            pts = surface_points(v, f, spacing)
        # Leaves of 48 points: queries a third faster than the default 16, and quicker to build.
        tree = cKDTree(pts, leafsize=48, balanced_tree=False, compact_nodes=False)
        grid["tree"], grid["spacing"] = tree, spacing
        del pts

    # A hollow open towards the plate (the lowest layer of the model and below) that
    # the model closes in: it pulls like a suction cup on every peel.
    cups = []
    cupped = plate = None
    if not skin:
        floor_k = int(np.floor((v[:, 2].min() - lo[2]) / h))
        plate = np.zeros_like(solid)
        plate[:, :, :floor_k + 1] = True
        cupped = _filled(solid | plate) & ~solid & ~plate
    if cupped is not None and cupped.any():
        lab, n = ndimage.label(cupped)
        sizes = ndimage.sum_labels(cupped, lab, index=np.arange(1, n + 1)) * h ** 3
        for k in np.nonzero(sizes >= CUP_MM3)[0]:
            mine = lab == k + 1
            where = np.argwhere(mine)
            top = where[np.argmax(where[:, 2])]
            # The surface's own cells straddle it: half of those round the hollow are air.
            rim = int(np.count_nonzero(ndimage.binary_dilation(mine) & shell))
            cups.append({"volume_mm3": round(float(sizes[k] + 0.5 * rim * h ** 3), 1),
                         "point": ((lo + (top + 0.5) * h) / unit).tolist()})
    del plate, cupped

    say("Measuring the inside")
    field = grid.get("field")
    if field is None:
        field = grid["field"] = _distance_inside(inside, h)
    band = inside & (np.abs(field - wall) < 3 * h)
    bi = np.nonzero(band)
    del band
    centres = lo + (np.stack(bi, 1) + 0.5) * h
    d, _ = tree.query(centres, workers=-1)
    field[bi] = d.astype(np.float32)
    del centres, d, bi
    if skin and wall < 2 * h and "near" not in grid:
        near_surface(field, inside, shell, tree, lo, h, grid["spacing"])
        grid["near"] = True

    def shell_at(level):
        if float(field.max()) <= level:
            return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
        verts, tris, _, _ = marching_cubes(field, level=level, spacing=(h, h, h), allow_degenerate=True)
        verts = verts.astype(np.float64) + lo + 0.5 * h
        return _clean(verts, tris.astype(np.int64))

    def cavities_at(level):
        """The cavities at this level, biggest first, specks dropped: [(verts, faces, the
        wall at each corner, the thinnest wall over the whole shell)]. The corners alone
        read thick: where the wall curves round a re-entrant edge, the middle of each
        triangle sits nearer the outside than its corners (1.955 mm where the corners said
        1.985, HOLLOW.md §3.6)."""
        iv, itri = shell_at(level)
        pieces = []
        if len(itri):
            label, n = _components(itri, len(iv))
            vol = -_signed_volumes(iv, itri, label, n)              # faces point into the hollow
            for k in np.argsort(-vol):
                if vol[k] < SPECK_MM3:
                    continue
                sel = itri[label == k]
                used = _used(sel, len(iv))
                remap = np.full(len(iv), -1, dtype=np.int64)
                remap[used] = np.arange(len(used))
                pv, pf = iv[used], remap[sel]
                # Only "is it under the floor?" is asked here; how thin, when it is needed.
                best, least, corner = _thinnest(pv, pf, tree, sure, enough=wall * (1 - WALL_TOLERANCE))
                pieces.append((pv, pf, corner, best, least))
        return pieces

    say("Making the inner wall")
    level = wall
    pieces = cavities_at(level)
    relevelled = False
    thinnest = min((p[3] for p in pieces), default=None)
    if not skin and thinnest is not None and thinnest < wall * (1 - WALL_TOLERANCE):
        level = wall + 1.1 * (wall - thinnest)
        pieces = cavities_at(level)
        relevelled = True
    solid_mm3 = float(_signed_volumes(v, f, np.zeros(len(f), dtype=np.int64), 1)[0])

    faces_made = int(sum(len(piece[1]) for piece in pieces))
    shells, simplified = _lighter_shell(pieces, tree=tree, solid=solid, lo=lo, h=h, wall_mm=wall, sure=sure,
                                        progress=progress)
    del pieces

    cavities = []
    kept_faces = []
    kept_verts = []
    walls = []
    thinnest = []
    offset = 0
    faces_so_far = 0
    for pts_k, f_k, wall_k, thin_k, _ in shells:
        cavities.append({
            "volume_mm3": round(float(-_signed_volumes(pts_k, f_k, np.zeros(len(f_k), dtype=np.int64), 1)[0]), 1),
            "low": (pts_k[np.argmin(pts_k[:, 2])] / unit).tolist(),
            "high": (pts_k[np.argmax(pts_k[:, 2])] / unit).tolist(),
            "faces": (faces_so_far, faces_so_far + len(f_k)),
        })
        faces_so_far += len(f_k)
        walls.append(wall_k)
        thinnest.append(thin_k)
        kept_verts.append(pts_k)
        kept_faces.append(f_k + offset)
        offset += len(pts_k)
    inner_v = np.concatenate(kept_verts) if kept_verts else np.zeros((0, 3))
    inner_f = np.concatenate(kept_faces) if kept_faces else np.zeros((0, 3), dtype=np.int64)
    wall_at = np.concatenate(walls) if walls else np.zeros(0)
    cavity_mm3 = float(sum(c["volume_mm3"] for c in cavities))
    return {
        "inner_vertices": inner_v / unit, "inner_faces": inner_f, "cavities": cavities,
        "wall": {"asked_mm": wall,
                 "min_mm": round(min(thinnest), 3) if thinnest else None,
                 "p01_mm": round(float(np.percentile(wall_at, 1)), 3) if len(wall_at) else None,
                 "mean_mm": round(float(wall_at.mean()), 3) if len(wall_at) else None},
        "solid_mm3": round(abs(solid_mm3), 1), "cavity_mm3": round(cavity_mm3, 1),
        "voxel_mm": round(h, 4), "relevelled": relevelled, "level_mm": round(level, 4),
        "shell": {"faces_made": faces_made, "faces": len(inner_f), "simplified": simplified,
                  "cavities": len(cavities)},
        "cups": cups, "buried": grid["buried"], "buried_parts": grid["buried_parts"],
        "seconds": round(time.perf_counter() - began, 2),
    }


# ---------------------------------------------------------------------- drain holes

def drain_points(plan_out: dict, holes_per_cavity: int = HOLES_PER_CAVITY) -> list:
    """Where the holes go, automatically: each cavity's lowest point (near the plate, to
    drain), and with two, its highest too (to let air in). [{cavity, point, kind}]."""
    out = []
    for i, c in enumerate(plan_out.get("cavities") or []):
        out.append({"cavity": i, "point": list(c["low"]), "kind": "low"})
        if int(holes_per_cavity) >= 2:
            out.append({"cavity": i, "point": list(c["high"]), "kind": "high"})
    return out


def drill(vertices, faces, holes, *, unit_mm: float = 1.0, drain_mm: float = DRAIN_MM,
          outer_faces: int | None = None, face_values: dict | None = None, corner_uv=None) -> dict:
    """
    Drill drain holes through the model (the inner shell already joined to it). Each hole
    is {point, way} in model units: `point` on (or in) the hollow, `way` the unit
    direction out through the wall; the hole runs from a little inside the hollow to a
    little outside the model. `outer_faces`: the first this many faces are the model's
    own surface (the holes are judged against it). `face_values` {name: array per face}
    and `corner_uv` (F, 3, 2) are carried over to the faces that come out.

    Returns {vertices, faces, face_values, corner_uv, holes: [{point, way, depth_mm}]}.
    """
    import manifold3d as M
    from scipy.spatial import cKDTree

    unit = float(unit_mm)
    r = float(drain_mm) / 2.0 / unit
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    n_outer = len(f) if outer_faces is None else int(outer_faces)
    if not holes:
        return {"vertices": v, "faces": f, "face_values": dict(face_values or {}), "corner_uv": corner_uv,
                "holes": []}
    # Fresh, writable copies: the binding refuses a read-only array (a committed mesh's).
    # Each face numbered as it comes in: the solid sorts its triangles when it is built, so
    # only these numbers lead back to the faces we were given.
    try:
        solid = M.Manifold(M.Mesh64(vert_properties=np.array(v, dtype=np.float64, order="C"),
                                    tri_verts=np.array(f, dtype=np.uint64, order="C"),
                                    face_id=np.arange(len(f), dtype=np.uint64)))
        clean = solid.status() == M.Error.NoError and solid.num_tri() > 0
    except Exception:                                    # noqa: BLE001 - its own error type only exists in 4.0
        clean = False
    if not clean:
        raise HollowError("The hollowed model is not a clean closed solid, so the drain holes cannot be cut. "
                          "Press Repair, then hollow again.")

    # The model's own surface, as dense points, to find how far out each hole must go.
    outer_pts = surface_points(v, f[:n_outer], r / 2)
    outer = cKDTree(outer_pts)
    tools = None
    made = []
    inner = None
    for hole in holes:
        p = np.asarray(hole["point"], dtype=np.float64)
        way = hole.get("way")
        if way is None:
            dist, k = outer.query(p)
            way = outer_pts[k] - p
            if float(np.linalg.norm(way)) < 1e-12:
                continue
            depth = float(dist)
        else:
            depth = float(hole.get("depth") or 0.0)
        way = np.asarray(way, dtype=np.float64)
        way = way / max(1e-12, float(np.linalg.norm(way)))
        if depth <= 0:
            # From a point on the outside, inwards: as deep as the wall there, found from
            # the hollow's own surface (the faces after the model's).
            if len(f) <= n_outer:
                raise HollowError("This model has no hollow to drain. Hollow it first.")
            if inner is None:
                inner = cKDTree(surface_points(v, f[n_outer:], r / 2))
            depth = float(inner.query(p)[0])
        # From a little inside the hollow to a little outside the model, wide enough
        # that the slope of a curved wall does not leave a lip.
        start = p - way * (r + 0.5 / unit)
        length = depth + r + 0.5 / unit + max(r, 1.0 / unit)
        cyl = M.Manifold.cylinder(length, r, r, HOLE_SEGMENTS)
        # The cylinder stands on z = 0 along +z: turned to `way`, moved to `start`.
        z = np.array([0.0, 0.0, 1.0])
        axis = np.cross(z, way)
        s, c = float(np.linalg.norm(axis)), float(np.dot(z, way))
        if s < 1e-12:
            rot = np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
        else:
            k_ = axis / s
            K = np.array([[0, -k_[2], k_[1]], [k_[2], 0, -k_[0]], [-k_[1], k_[0], 0]])
            rot = np.eye(3) + s * K + (1 - c) * K @ K
        affine = np.hstack([rot, start.reshape(3, 1)])
        cyl = cyl.transform(affine.tolist())
        tools = cyl if tools is None else tools + cyl
        made.append({"point": p.tolist(), "way": way.tolist(), "depth_mm": round(depth * unit, 3)})
    if tools is None:
        return {"vertices": v, "faces": f, "face_values": dict(face_values or {}), "corner_uv": corner_uv,
                "holes": []}
    tools = tools.as_original()
    tool_id = tools.original_id()
    try:
        result = solid - tools
        clean = result.status() == M.Error.NoError and result.num_tri() > 0
    except Exception:                                    # noqa: BLE001 - its own error type only exists in 4.0
        clean = False
    if not clean:
        raise HollowError("The drain holes could not be cut. Try a smaller hole, or Repair the model first.")
    mesh = result.to_mesh64()
    nv = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    nf = np.asarray(mesh.tri_verts, dtype=np.int64)
    face_id = np.asarray(mesh.face_id, dtype=np.int64)
    run_id = np.asarray(mesh.run_original_id, dtype=np.int64)
    run_at = np.asarray(mesh.run_index, dtype=np.int64) // 3
    source = np.full(len(nf), -1, dtype=np.int64)
    for k, rid in enumerate(run_id):
        if rid != tool_id:
            source[run_at[k]:run_at[k + 1]] = face_id[run_at[k]:run_at[k + 1]]
    # The hole's walls take the values of the model's face they were cut from: the
    # nearest face of the model to each.
    new = np.nonzero(source < 0)[0]
    if len(new):
        centres = v[f].mean(axis=1)
        _, near = cKDTree(centres).query(nv[nf[new]].mean(axis=1))
        source[new] = near
    values = {name: np.asarray(arr)[source] for name, arr in (face_values or {}).items()}
    uv = None
    if corner_uv is not None:
        uv_in = np.asarray(corner_uv, dtype=np.float64)
        uv = _carry_uv(v, f, uv_in, nv, nf, source, keep_flat=new)
    return {"vertices": nv, "faces": nf, "face_values": values, "corner_uv": uv, "holes": made}


def _carry_uv(v, f, uv, nv, nf, source, keep_flat):
    """Each new face's corner uv, from the face it came from: the corners placed by their
    barycentric position in that face (a face cut in two keeps its texture exactly). A
    hole's wall takes its source face's centre uv on all three corners."""
    src = f[source]
    a, b, c = v[src[:, 0]], v[src[:, 1]], v[src[:, 2]]
    out = np.empty((len(nf), 3, 2), dtype=np.float64)
    e0, e1 = b - a, c - a
    d00 = np.einsum("ij,ij->i", e0, e0)
    d01 = np.einsum("ij,ij->i", e0, e1)
    d11 = np.einsum("ij,ij->i", e1, e1)
    den = d00 * d11 - d01 * d01
    den = np.where(np.abs(den) < 1e-30, 1.0, den)
    for corner in range(3):
        p = nv[nf[:, corner]]
        e2 = p - a
        d20 = np.einsum("ij,ij->i", e2, e0)
        d21 = np.einsum("ij,ij->i", e2, e1)
        bv = (d11 * d20 - d01 * d21) / den
        bw = (d00 * d21 - d01 * d20) / den
        bu = 1.0 - bv - bw
        u = uv[source]
        out[:, corner] = bu[:, None] * u[:, 0] + bv[:, None] * u[:, 1] + bw[:, None] * u[:, 2]
    if len(keep_flat):
        centre = uv[source[keep_flat]].mean(axis=1)
        out[keep_flat] = centre[:, None, :]
    return out


def drain_at(vertices, faces, point, normal, *, unit_mm: float = 1.0) -> dict:
    """
    A drain hole where a person clicked: `point` on the model's outside, `normal` the
    outward normal there. A ray goes in along -normal to where the wall ends; behind it
    must be a closed hollow (rays from there, every way, meet the model), not the
    outside of a thin part. Returns the hole for `drill`: {point (on the hollow's
    surface), way (out), depth}. Refused in words when there is no hollow behind it.
    """
    import trimesh

    unit = float(unit_mm)
    n = np.asarray(normal, dtype=np.float64)
    p = np.asarray(point, dtype=np.float64)
    if n.shape != (3,) or p.shape != (3,) or not np.all(np.isfinite(n)) or not np.all(np.isfinite(p)) \
            or float(np.linalg.norm(n)) < 1e-9:
        raise HollowError("Click on the model's surface to place a drain hole.")
    n = n / float(np.linalg.norm(n))
    mesh = trimesh.Trimesh(np.asarray(vertices, dtype=np.float64), np.asarray(faces, dtype=np.int64), process=False)
    step = max(1e-4, float(mesh.scale) * 1e-5)
    nothing = HollowError("There is no hollow behind that spot. Click on the model where it is hollow inside "
                          "(Hollow it first).")
    # From a little outside, inwards: the first surface met is the outside (where the click
    # really is: on a big model the view shows a lighter copy, a hair off the real surface),
    # the next the hollow's own.
    start = p + n * (CLICK_SLACK_MM / unit)
    where, _, _ = mesh.ray.intersects_location([start], [-n], multiple_hits=True)
    if len(where) < 2:
        raise nothing
    where = np.asarray(where, dtype=np.float64)
    along = (where - start) @ (-n)
    where, along = where[np.argsort(along)], np.sort(along)
    keep = np.concatenate([[True], np.diff(along) > step])    # the same face met twice at an edge
    where = where[keep]
    if len(where) < 2:
        raise nothing
    p, hit = where[0], where[1]
    depth = float(np.linalg.norm(hit - p))
    if depth * unit > WALL_MAX_MM * 2:
        raise HollowError(f"The model is more than {WALL_MAX_MM * 2:g} mm thick there, too thick for a drain hole "
                          "(or solid there). Click where the wall is thinner, over the hollow.")
    # Behind the wall: a closed hollow meets the model whichever way a ray goes.
    probe = hit - n * max(step * 10, 0.05 / unit)
    ways = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1],
                     [1, 1, 1], [1, 1, -1], [1, -1, 1], [1, -1, -1], [-1, 1, 1], [-1, 1, -1],
                     [-1, -1, 1], [-1, -1, -1]], dtype=np.float64)
    ways /= np.linalg.norm(ways, axis=1, keepdims=True)
    met = mesh.ray.intersects_any(np.repeat(probe[None], len(ways), axis=0), ways)
    if int(np.count_nonzero(met)) < len(ways) - 2:
        raise nothing
    return {"point": hit.tolist(), "way": n.tolist(), "depth": depth}


# ---------------------------------------------------------------------- plugs

def plugs(holes, *, unit_mm: float = 1.0, drain_mm: float = DRAIN_MM, bounds=None) -> tuple:
    """
    One plug per hole: a cylinder the hole's size less PLUG_CLEARANCE_MM all round and as
    long as the hole is deep, standing on the plate beside the model (`bounds` its
    [[min], [max]] in model units), in a row along its +x side. Returns (vertices,
    faces) in model units, the plugs as separate closed pieces.
    """
    import trimesh

    unit = float(unit_mm)
    r = (float(drain_mm) / 2.0 - PLUG_CLEARANCE_MM) / unit
    if r <= 0 or not holes:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    lo, hi = np.asarray(bounds, dtype=np.float64)
    gap = PLUG_GAP_MM / unit
    verts, faces, count = [], [], 0
    for i, hole in enumerate(holes):
        depth = max(float(hole.get("depth_mm") or 0.0), 1.0) / unit
        c = trimesh.creation.cylinder(radius=r, height=depth, sections=HOLE_SEGMENTS)
        x = hi[0] + gap + r + i * (2 * r + gap)
        cv = np.asarray(c.vertices) + np.array([x, (lo[1] + hi[1]) / 2.0, lo[2] + depth / 2.0])
        verts.append(cv)
        faces.append(np.asarray(c.faces) + count)
        count += len(cv)
    return np.concatenate(verts), np.concatenate(faces)


# ---------------------------------------------------------------------- words

def saved_words(plan_out: dict, *, price_per_litre: float = 0.0) -> dict:
    """What hollowing saves, in ml (and money when a price is set): {solid_ml, hollow_ml,
    saved_ml, saved_share, saved_cost}. Volumes of the model alone, before supports."""
    solid = float(plan_out["solid_mm3"]) / 1000.0
    saved = float(plan_out["cavity_mm3"]) / 1000.0
    out = {"solid_ml": round(solid, 1), "hollow_ml": round(max(0.0, solid - saved), 1),
           "saved_ml": round(saved, 1), "saved_share": round(saved / solid, 3) if solid > 0 else 0.0,
           "saved_cost": round(saved / 1000.0 * float(price_per_litre), 2) if price_per_litre else None}
    return out


def cup_warning(cups) -> str:
    """The sentence for hollows open towards the plate, or ''."""
    if not cups:
        return ""
    biggest = max(float(c["volume_mm3"]) for c in cups)
    where = "one place" if len(cups) == 1 else f"{len(cups)} places"
    return (f"The model is hollow underneath, open towards the build plate, in {where} (the biggest "
            f"{biggest / 1000.0:.1f} ml). On a resin printer that pulls like a suction cup each time a layer peels "
            "and can tear the print off. Stand it another way up (Stand for printing), or add a drain hole into "
            "that hollow to let the air in.")


def thin_note(plan_out: dict) -> str:
    """Said when the model has no room for a hollow at this wall, or ''."""
    if plan_out["cavities"]:
        return ""
    return (f"The model is nowhere thicker than two {plan_out['wall']['asked_mm']:g} mm walls, so there is nothing "
            "to hollow (or it is hollow already). Try a thinner wall, or print it solid.")
