"""
Weld a loose detail onto the piece it belongs to.

An AI-generated figure often arrives with its small parts — an ear, a tassel, the tip
of a sword — as separate pieces of mesh that sit against the body without being joined
to it, sometimes 0.02 mm away, sometimes a few millimetres. A slicer prints each piece
as it is, so the detail is at best printed touching the body, and comes away in the
hand. A weld joins the two with a short tube of solid, like a spot of hot glue: thick
enough to print and to hold, small enough not to show.

**Why a stitch and not a boolean union.** A cylinder merely *placed* across the gap
joins nothing: in the file it is a third piece, overlapping the other two, and the
detail is exactly as loose as before. A boolean union of all three would join them,
but on a five-million-face figure it rebuilds every face it touches, insists that both
pieces are perfectly closed, and throws away the per-corner texture coordinates the
moment a face is rebuilt. So the weld cuts a small round hole in each piece where they
face each other and joins the two rims with a tube. Every face except the few thousand
around the holes stays exactly as it was, in the same order, and if both pieces were
closed the result is one closed piece. The work is local: the faces around each spot
are copied into a small editable patch; the whole mesh is only ever read in chunks
(never given adjacency or a hash) and written once, by the splice at the end. On the
4.8 M-face figure this was built for, one weld takes about seven seconds.

On a coarse mesh a hole the size of the weld would contain no face at all, so the faces
around the spot are first split — each edge at its midpoint, on both sides at once —
until they are a third of the weld's radius; the surface does not move.

**What is checked rather than assumed.**

* The gap is measured surface to surface, not vertex to vertex. At a 0.02 mm gap
  between meshes whose edges are 0.025 mm long, the nearest *vertices* can be further
  apart than the surfaces are, so every candidate vertex is projected onto the other
  piece's nearby triangles, both ways round, and nearby edges are measured against
  each other for the case where two edges cross closest. Faces much larger than the
  weld are scattered with extra points so the search sees their surface, not only
  their corners.
* A detail moved closer cannot end up inside the body: distance to a surface changes
  by at most the distance moved, so a detail moved by less than its gap cannot reach
  it. The clearance is measured again afterwards all the same.
* Each hole must be a true disc — one rim, no handle — or the tube could not close it.
* The tube's width is read back from what was built, and the holes are widened (up to
  half as much again) when a wrinkled surface has notched them below the width asked.
  What was actually built is what is reported.
* The seam is checked edge by edge after the tube is built: every new edge must be
  used exactly once each way. Only then is the result called watertight, and only if
  both pieces were closed to begin with.
* A tube that would pass through another part of the model is refused, not built; so
  is one between pieces that pass into each other over more than the weld.

The face order of the result is a contract the caller relies on to carry its own
per-face data across; see `weld`.
"""
import math

import numpy as np
import trimesh
from scipy.spatial import cKDTree

from engine.printers import FDM_MIN_NOZZLES, FRAGILE_MULTIPLE

CLEARANCE_MM = 0.1          # where "move closer" leaves the detail: near, never inside
MAX_SPOTS = 3
MAX_WIDEN = 1.5             # a hole may be widened to this many radii to reach the width asked
WIDE_ENOUGH = 0.92          # ...until the tube measures at least this share of it
REFINE_REACH = 1.6          # faces within this many radii of a spot are refined (covers MAX_WIDEN)...
REFINE_EDGE = 1.0 / 3.0     # ...until none of their edges is longer than this many radii
MAX_SPLITS = 20_000         # far more than a coarse mesh needs; a runaway is refused
# A hole may not take more than this share of a piece's surface. Only faces turned
# towards the other piece are ever cut, which on any rounded detail is at most half of
# it, so a limit of one half let a 1.2 mm weld swallow the whole underside of a 0.8 mm
# bead. At three tenths that bead is refused and offered the 0.8 mm weld, which fits;
# the 13 mm^2 flake this was built for gives up about a tenth of its surface per weld.
MAX_SHARE = 0.3
FACING = 0.1                # cos of the steepest face still counted as facing the other piece
SPOT_SPACING = 2.5          # extra spots at least this many radii from each other
CANDIDATES = 64             # vertices refined against triangles when measuring the gap
_PAIR_CHUNK = 400_000       # point-triangle pairs handled at once (memory, not speed)
_ROW_CHUNK = 1_000_000      # faces handled at once when splicing a large mesh


class WeldError(ValueError):
    """A weld that cannot be made — carries the sentence shown to the person."""


class _Refused(Exception):
    """One spot could not be welded; `kind` picks the sentence, chosen by the caller."""

    def __init__(self, kind, side=None, where=None):
        super().__init__(kind)
        self.kind = kind
        self.side = side
        self.where = where


# --------------------------------------------------------------------------- sizes
def min_diameter(nozzle_mm: float = 0.4) -> float:
    """
    The thinnest weld a filament printer can be trusted with: two nozzle widths.

    A filament printer cannot lay a line narrower than its nozzle, so a feature thinner
    than one nozzle is not printed at all (`FDM_MIN_NOZZLES` in engine/printers.py). One
    exactly a line wide prints, but as a single unsupported line that snaps — which is
    why the printability check calls anything below twice that fragile
    (`FRAGILE_MULTIPLE`). A weld exists to hold, so its floor is the fragile line, not the
    printable one: 0.8 mm on the common 0.4 mm nozzle.
    """
    nozzle = float(nozzle_mm) if nozzle_mm and float(nozzle_mm) > 0 else 0.4
    return round(nozzle * FDM_MIN_NOZZLES * FRAGILE_MULTIPLE, 3)


def default_diameter(nozzle_mm: float = 0.4) -> float:
    """
    The weld offered first: half as thick again as the floor, 1.2 mm on a 0.4 mm nozzle.

    At the floor the slicer has room for exactly two perimeter lines and nothing between
    them, so the slightest under-extrusion, or the slicer placing the outline a few
    hundredths differently, leaves one line — the fragile case the floor exists to
    avoid. Half as much again gives that margin while staying small enough to hide or
    sand off. The 1.5 is a judgement about margin, not a published figure.
    """
    return round(min_diameter(nozzle_mm) * 1.5, 3)


# --------------------------------------------------------------------------- distance
def _dot(a, b):
    return np.einsum("ij,ij->i", a, b)


def _closest_on_triangles(p, a, b, c):
    """
    Closest point on each triangle (a, b, c) to each point p, pairwise.

    Ericson, *Real-Time Collision Detection*, §5.1.5, vectorised: the region tests run
    in his order of precedence by being applied in reverse, so a later (higher
    precedence) region overwrites an earlier one. Also returns whether the closest point
    is strictly inside its triangle — only there does the face normal give an exact
    inside/outside sign; on an edge or a corner either neighbour's normal could be the
    one that answers.
    """
    ab, ac = b - a, c - a
    ap, bp, cp = p - a, p - b, p - c
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    with np.errstate(divide="ignore", invalid="ignore"):
        denom = va + vb + vc
        q = a + ab * (vb / denom)[:, None] + ac * (vc / denom)[:, None]
        inside = np.ones(len(p), bool)

        def put(mask, value):
            q[mask] = value[mask] if value.ndim == 2 else value
            inside[mask] = False

        m = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
        t = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        put(m, b + (c - b) * t[:, None])
        m = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
        put(m, a + ac * (d2 / (d2 - d6))[:, None])
        put((d6 >= 0) & (d5 <= d6), c)
        m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
        put(m, a + ab * (d1 / (d1 - d3))[:, None])
        put((d3 >= 0) & (d4 <= d3), b)
        put((d1 <= 0) & (d2 <= 0), a)
    bad = ~np.isfinite(q).all(axis=1)
    if bad.any():
        # A triangle with no area: its nearest corner is as good an answer as any.
        corners = np.stack([a[bad], b[bad], c[bad]], axis=1)
        pick = np.argmin(np.linalg.norm(corners - p[bad][:, None], axis=2), axis=1)
        q[bad] = corners[np.arange(len(pick)), pick]
        inside[bad] = False
    return q, inside


def _tri_dist(tris, points):
    """Distance from each triangle to the nearest of `points`."""
    best = np.full(len(tris), np.inf)
    for point in np.atleast_2d(points):
        p = np.broadcast_to(point, (len(tris), 3))
        q, _ = _closest_on_triangles(p, tris[:, 0], tris[:, 1], tris[:, 2])
        best = np.minimum(best, np.linalg.norm(p - q, axis=1))
    return best


def _nearest(points, tris):
    """For each point: distance to the nearest triangle, the foot, which one, and whether inside it."""
    points = np.atleast_2d(points)
    k, t = len(points), len(tris)
    dist = np.full(k, np.inf)
    foot = np.zeros((k, 3))
    which = np.zeros(k, np.int64)
    inside = np.zeros(k, bool)
    if t == 0:
        return dist, foot, which, inside
    step = max(1, _PAIR_CHUNK // t)
    for s in range(0, k, step):
        pp = points[s:s + step]
        n = len(pp)
        P = np.repeat(pp, t, axis=0)
        T = np.tile(tris, (n, 1, 1))
        q, ins = _closest_on_triangles(P, T[:, 0], T[:, 1], T[:, 2])
        d = np.linalg.norm(P - q, axis=1).reshape(n, t)
        j = np.argmin(d, axis=1)
        flat = np.arange(n) * t + j
        dist[s:s + n] = d[np.arange(n), j]
        foot[s:s + n] = q[flat]
        which[s:s + n] = j
        inside[s:s + n] = ins[flat]
    return dist, foot, which, inside


def _segment_pairs(p1, q1, p2, q2):
    """Closest points between segments p1-q1 and p2-q2, pairwise (Ericson §5.1.9)."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a = np.maximum(_dot(d1, d1), 1e-30)
    e = np.maximum(_dot(d2, d2), 1e-30)
    f, c, b = _dot(d2, r), _dot(d1, r), _dot(d1, d2)
    denom = a * e - b * b
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.where(denom > 1e-30, np.clip((b * f - c * e) / denom, 0, 1), 0.0)
        t = (b * s + f) / e
        low, high = t < 0, t > 1
        s = np.where(low, np.clip(-c / a, 0, 1), np.where(high, np.clip((b - c) / a, 0, 1), s))
        t = np.clip(t, 0, 1)
    return p1 + d1 * s[:, None], p2 + d2 * t[:, None]


def _segment_hits(tris, p0, p1):
    """Whether the segment p0-p1 passes through any of `tris` (Möller–Trumbore)."""
    if len(tris) == 0:
        return False
    d = p1 - p0
    e1, e2 = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    h = np.cross(np.broadcast_to(d, e2.shape), e2)
    a = _dot(e1, h)
    ok = np.abs(a) > 1e-14
    with np.errstate(divide="ignore", invalid="ignore"):
        f = 1.0 / a
        s = p0 - tris[:, 0]
        u = f * _dot(s, h)
        q = np.cross(s, e1)
        v = f * (q @ d)
        t = f * _dot(e2, q)
        hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0) & (t < 1)
    return bool(hit.any())


def _unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def _basis(axis):
    """Two unit vectors at right angles to `axis` and to each other."""
    helper = np.array([1.0, 0, 0]) if abs(axis[0]) < 0.9 else np.array([0, 1.0, 0])
    e1 = _unit(np.cross(axis, helper))
    return e1, np.cross(axis, e1)


# --------------------------------------------------------------------------- the mesh, read lightly
class _Geo:
    """
    The vertices as the weld sees them: the originals, the detail's shifted by a move,
    and the new ones made here — without copying the original array to move a piece.
    """

    def __init__(self, vertices, faces):
        self.V = vertices
        self.faces = faces
        self.n = len(vertices)
        self.delta = None
        self.moving = None
        self._new = np.empty((256, 3))
        self.n_new = 0

    def move(self, mask, delta):
        self.moving, self.delta = mask, np.asarray(delta, float)

    def pos(self, ids):
        ids = np.asarray(ids, np.int64).ravel()
        old = ids < self.n
        out = np.empty((len(ids), 3))
        out[old] = self.V[ids[old]]
        if not old.all():
            out[~old] = self._new[ids[~old] - self.n]
        if self.delta is not None:
            shift = np.zeros(len(ids), bool)
            shift[old] = self.moving[ids[old]]
            out[shift] += self.delta
        return out

    def add(self, point) -> int:
        if self.n_new == len(self._new):
            self._new = np.concatenate([self._new, np.empty_like(self._new)])
        self._new[self.n_new] = point
        self.n_new += 1
        return self.n + self.n_new - 1

    def new_positions(self, ids):
        return self._new[np.asarray(ids, np.int64) - self.n]


class _Piece:
    """One piece: its faces (a view when they are a consecutive run), its vertices, a tree."""

    def __init__(self, geo, rows, spacing):
        self.geo = geo
        self.rows = rows
        faces = geo.faces
        if len(rows) and int(rows[-1]) - int(rows[0]) + 1 == len(rows) and bool(np.all(rows[1:] > rows[:-1])):
            # The service keeps each piece as a run of faces; a slice of a 4.8 M-face
            # piece costs nothing, where `faces[rows]` would copy 115 MB.
            self.block = faces[int(rows[0]):int(rows[-1]) + 1]
        else:
            self.block = faces[rows]
        self.vmask = np.zeros(geo.n, bool)
        self.vmask[np.asarray(self.block).ravel()] = True
        self.vids = np.flatnonzero(self.vmask)
        self.nv = len(self.vids)
        self.offset = np.zeros(3)
        self._area = None
        self.samples, self.sample_face = self._sample(spacing)
        # Unbalanced, uncompacted: about twice as fast to build, and only a handful of
        # queries are made against it.
        self.tree = cKDTree(np.concatenate([geo.V[self.vids], self.samples]),
                            balanced_tree=False, compact_nodes=False)

    def _sample(self, spacing):
        """
        Extra points on every face much larger than the weld, `spacing` apart.

        The search for the nearest point is made over vertices, which is exact enough
        while the faces are small. On a low-poly body a face can be ten millimetres
        across, and the detail's nearest *vertex* of the body is then a corner nowhere
        near where they actually meet. Points scattered over the large faces let the
        same search see the surface rather than its corners.
        """
        geo = self.geo
        picked, sizes, heights, firsts = [], [], [], []
        step = _ROW_CHUNK // 4               # 72 MB of corners per million faces otherwise
        for s in range(0, len(self.block), step):
            t = geo.V[self.block[s:s + step]]
            edges = np.linalg.norm(t - t[:, [1, 2, 0]], axis=2)
            longest = edges.max(axis=1)
            big = np.flatnonzero(longest > 2 * spacing)
            t = t[big]
            twice_area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
            del t
            picked.append(big + s)
            sizes.append(longest[big])
            heights.append(twice_area / longest[big])
            firsts.append(edges[big].argmax(axis=1))
        picked = np.concatenate(picked) if picked else np.zeros(0, np.int64)
        if not len(picked):
            return np.zeros((0, 3)), np.zeros(0, np.int64)
        # Rows of points along the longest edge, `spacing` apart, the rows a little closer
        # than that (no point of the face is then further from one than the spacing). A grid as fine as the longest edge in *both* directions put 5,151
        # points on a 20 x 0.2 mm sliver that 200 cover, and on the side of a tall
        # low-poly cylinder ran to gigabytes.
        along = np.ceil(np.concatenate(sizes) / spacing).astype(np.int64)
        across = np.maximum(np.ceil(np.concatenate(heights) / (0.8 * spacing)), 1).astype(np.int64)
        # Above sixteen rows, rounded up to four significant bits: at most an eighth
        # more rows than needed, and a bounded number of different layouts to build.
        shift = np.maximum(np.floor(np.log2(across)).astype(np.int64) - 3, 0)
        across = ((across + (1 << shift) - 1) >> shift) << shift
        first = np.concatenate(firsts)
        key = along * (int(across.max()) + 1) + across
        order = np.argsort(key, kind="stable")
        cuts = np.flatnonzero(np.diff(key[order])) + 1
        points, owners = [], []
        for group in np.split(order, cuts):
            n, m = int(along[group[0]]), int(across[group[0]])
            j = np.arange(m + 1)
            per = np.ceil(n * (1 - j / m)).astype(np.int64)             # steps along each row; the last is the far corner
            row = np.repeat(j, per + 1)
            k = np.arange(len(row)) - np.repeat(np.cumsum(per + 1) - (per + 1), per + 1)
            u, v = k / np.maximum(per[row], 1), row / m
            bary = np.stack([(1 - v) * (1 - u), (1 - v) * u, v], axis=1)   # (k, 3), from the longest edge
            for s in range(0, len(group), max(1, _ROW_CHUNK // len(bary))):
                part = group[s:s + max(1, _ROW_CHUNK // len(bary))]
                corners = self.block[picked[part]]
                turn = (first[part][:, None] + np.arange(3)) % 3       # the longest edge first
                tri = geo.V[np.take_along_axis(np.asarray(corners), turn, axis=1)]   # (m, 3, 3)
                points.append(np.einsum("kc,mcd->mkd", bary, tri).reshape(-1, 3))
                owners.append(np.repeat(picked[part], len(bary)))
        return np.concatenate(points), np.concatenate(owners)

    def points(self, idx):
        """Positions of tree points (vertices first, then samples), as they are now."""
        idx = np.asarray(idx, np.int64).ravel()
        out = np.empty((len(idx), 3))
        vert = idx < self.nv
        out[vert] = self.geo.pos(self.vids[idx[vert]])
        out[~vert] = self.samples[idx[~vert] - self.nv] + self.offset
        return out

    def all_points(self):
        return self.points(np.arange(self.nv + len(self.samples)))

    def query(self, points, k=1):
        """Distance to, and index of, the nearest tree points."""
        return self.tree.query(np.atleast_2d(points) - self.offset, k=k, workers=-1)

    def ball(self, centre, radius):
        """Tree points within `radius` of `centre`."""
        return np.asarray(self.tree.query_ball_point(np.asarray(centre) - self.offset, radius), np.int64)

    def normals_at(self, idx):
        """Surface normal at tree points: area-weighted over a vertex's faces, or the sample's face."""
        idx = np.asarray(idx, np.int64).ravel()
        out = np.zeros((len(idx), 3))
        vert = np.flatnonzero(idx < self.nv)
        samp = np.flatnonzero(idx >= self.nv)
        if len(samp):
            t = self.triangles(self.sample_face[idx[samp] - self.nv])
            out[samp] = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        if len(vert):
            # Unique first: many points of the other piece share one nearest vertex here,
            # and with repeats only the last copy got its normal — the rest came back as
            # zero, and on the figure almost nothing counted as facing.
            ids, back = np.unique(self.vids[idx[vert]], return_inverse=True)
            local = self.touching(ids)
            t = self.triangles(local)
            n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
            slot = np.full(self.geo.n, -1, np.int64)
            slot[ids] = np.arange(len(ids))
            acc = np.zeros((len(ids), 3))
            for c in range(3):
                s = slot[self.block[local][:, c]]
                ok = s >= 0
                np.add.at(acc, s[ok], n[ok])
            out[vert] = acc[back.ravel()]
        return out / np.maximum(np.linalg.norm(out, axis=1), 1e-30)[:, None]

    def faces_near(self, idx):
        """Positions in `block` of the faces under the tree points `idx`."""
        idx = np.asarray(idx, np.int64).ravel()
        vert = idx[idx < self.nv]
        found = [self.sample_face[idx[idx >= self.nv] - self.nv]]
        if len(vert):
            found.append(self.touching(self.vids[vert]))
        return np.unique(np.concatenate(found))

    def touching(self, ids):
        """Positions in `block` of the faces that use any of `ids`."""
        mask = np.zeros(self.geo.n, bool)
        mask[np.asarray(ids, np.int64)] = True
        found = []
        for s in range(0, len(self.block), _ROW_CHUNK):
            part = self.block[s:s + _ROW_CHUNK]
            found.append(np.flatnonzero(mask[part].any(axis=1)) + s)
        return np.concatenate(found) if found else np.zeros(0, np.int64)

    def triangles(self, local):
        return self.geo.pos(self.block[local].ravel()).reshape(-1, 3, 3)

    def area(self):
        if self._area is None:
            total = 0.0
            step = _ROW_CHUNK // 4
            for s in range(0, len(self.block), step):
                t = self.triangles(np.arange(s, min(s + step, len(self.block))))
                total += float(np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum()) / 2
            self._area = total
        return self._area


def _contact(geo, A, B, cand_b, within=None):
    """
    The closest pair of points between A and B, searched around B's tree points `cand_b`.

    `within`, when given, keeps the answer within that distance of the candidates'
    middle — a weld placed at a chosen spot must be measured there, and the long edges of
    a coarse mesh otherwise carry the closest pair off to wherever two of them cross.

    Returns gap, the two points, the face of each they lie on (as positions in the
    piece's block) and how far either piece pokes into the other, measured only where
    the sign is exact.
    """
    cand_b = np.asarray(cand_b, np.int64)
    pb = B.points(cand_b)
    k = int(min(8, A.tree.n))
    _, near_a = A.query(pb, k=k)
    cand_a = np.unique(np.asarray(near_a).ravel())
    pa = A.points(cand_a)
    fa, fb = A.faces_near(cand_a), B.faces_near(cand_b)
    ta, tb = A.triangles(fa), B.triangles(fb)

    d1, q1, i1, in1 = _nearest(pb, ta)      # B's vertices onto A
    d2, q2, i2, in2 = _nearest(pa, tb)      # A's vertices onto B
    j1, j2 = int(np.argmin(d1)), int(np.argmin(d2))
    if d1[j1] <= d2[j2]:
        gap, point_a, point_b = float(d1[j1]), q1[j1], pb[j1]
    else:
        gap, point_a, point_b = float(d2[j2]), pa[j2], q2[j2]

    # Two edges crossing closest are invisible to vertex-onto-face: try the edges of
    # the triangles that came nearest, against each other.
    near_ta = ta[np.unique(i1[np.argsort(d1)[:16]])]
    near_tb = tb[np.unique(i2[np.argsort(d2)[:16]])]
    ea = np.concatenate([near_ta[:, [0, 1]], near_ta[:, [1, 2]], near_ta[:, [2, 0]]])
    eb = np.concatenate([near_tb[:, [0, 1]], near_tb[:, [1, 2]], near_tb[:, [2, 0]]])
    if len(ea) and len(eb):
        ia, ib = np.repeat(np.arange(len(ea)), len(eb)), np.tile(np.arange(len(eb)), len(ea))
        ca, cb = _segment_pairs(ea[ia, 0], ea[ia, 1], eb[ib, 0], eb[ib, 1])
        de = np.linalg.norm(ca - cb, axis=1)
        if within is not None:
            de[np.linalg.norm(cb - pb.mean(axis=0), axis=1) > within] = np.inf
        j = int(np.argmin(de))
        # Only when truly nearer: along a cylinder's 8 mm edge lying on a plane every point
        # ties, and a win by rounding moved a weld from one end of it to the other.
        if de[j] < gap - 1e-7:
            gap, point_a, point_b = float(de[j]), ca[j], cb[j]

    def normals(t):
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        return n / np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]

    depth = 0.0
    if len(ta):
        s1 = _dot(pb - q1, normals(ta[i1]))
        if (in1 & (s1 < 0)).any():
            depth = max(depth, float(-s1[in1 & (s1 < 0)].min()))
    if len(tb):
        s2 = _dot(pa - q2, normals(tb[i2]))
        if (in2 & (s2 < 0)).any():
            depth = max(depth, float(-s2[in2 & (s2 < 0)].min()))

    seed_a = fa[int(_nearest(point_a, ta)[2][0])]
    seed_b = fb[int(_nearest(point_b, tb)[2][0])]
    return {"gap": gap, "a": np.asarray(point_a, float), "b": np.asarray(point_b, float),
            "seed_a": int(seed_a), "seed_b": int(seed_b), "overlap": depth}


# --------------------------------------------------------------------------- the patch around a spot
class _Patch:
    """
    The faces of one piece around the weld spots, held so they can be cut and split.

    A vertex is *complete* when every face that uses it is in the patch, which is true of
    every vertex within the gathering radius. The radius is grown until every face near
    a spot has only complete corners; then splitting those faces, cutting the hole and
    finding its rim can never touch an edge whose other face is outside the patch, and
    the seam can be checked from the patch alone.
    """

    def __init__(self, geo, piece, centres, reach, seeds, corner_uv):
        self.geo, self.piece, self.uvsrc = geo, piece, corner_uv
        self.centres = np.atleast_2d(np.asarray(centres, float))
        local, ids = self._gather(reach, np.asarray(seeds, np.int64))
        self.complete = set(ids.tolist())
        tri_ids = np.asarray(piece.block[local])
        verts = np.unique(tri_ids)
        self.xyz = dict(zip(verts.tolist(), geo.pos(verts)))
        self.f = [tuple(t) for t in tri_ids.tolist()]
        self.row = piece.rows[local].tolist()
        n = len(self.f)
        self.orig = [True] * n
        self.alive = [True] * n
        self.uv = [None] * n
        self.emap = {}
        for fid, face in enumerate(self.f):
            self._link(fid, face)
        # Where each face is, how far it reaches from its middle, and its area, as arrays:
        # with several candidate spots a patch can hold a hundred thousand faces, and
        # every question asked of it is about the few thousand near one spot.
        tris = geo.pos(tri_ids.ravel()).reshape(-1, 3, 3)
        self._tri = np.zeros((2 * n + 64, 3, 3))
        self._cent = np.zeros((2 * n + 64, 3))
        self._size = np.zeros(2 * n + 64)
        self._area = np.zeros(2 * n + 64)
        self._live = np.zeros(2 * n + 64, bool)
        self._unmeasured = []
        self._measure(np.arange(n), tris)
        self._live[:n] = True
        self.whole = len(self.complete) == len(piece.vids)   # the patch is the entire piece
        self.frozen = set()                                   # corners of holes already cut

    # ---- bookkeeping
    def _gather(self, reach, seeds):
        piece, geo = self.piece, self.geo
        rb = 1.3 * reach
        for _ in range(24):
            # Marked off in two arrays of flags, not sorted and merged: on a face longer
            # than the weld the ball grows to take in millions of sample points.
            hit = np.zeros(piece.nv + len(piece.samples), bool)
            for c in self.centres:
                hit[piece.ball(c, rb)] = True
            ids = piece.vids[np.flatnonzero(hit[:piece.nv])]
            wanted = np.zeros(len(piece.block), bool)
            wanted[seeds] = True
            wanted[piece.sample_face[hit[piece.nv:]]] = True
            if len(ids):
                wanted[piece.touching(ids)] = True
            local = np.flatnonzero(wanted)
            tris = piece.triangles(local)
            near = _tri_dist(tris, self.centres) <= reach
            corners = geo.pos(piece.block[local[near]].ravel())
            if len(corners):
                need = np.min(np.linalg.norm(corners[:, None, :] - self.centres[None], axis=2), axis=1).max()
            else:
                need = 0.0
            if need < rb:
                return local, ids
            rb = float(need) * 1.05 + 1e-9
        raise _Refused("tangled")

    def _link(self, fid, face):
        a, b, c = face
        for x, y in ((a, b), (b, c), (c, a)):
            self.emap.setdefault((x, y) if x < y else (y, x), []).append(fid)

    def _unlink(self, fid):
        a, b, c = self.f[fid]
        for x, y in ((a, b), (b, c), (c, a)):
            self.emap[(x, y) if x < y else (y, x)].remove(fid)

    def _measure(self, fids, tris):
        self._tri[fids] = tris
        cent = tris.mean(axis=1)
        self._cent[fids] = cent
        self._size[fids] = np.linalg.norm(tris - cent[:, None], axis=2).max(axis=1)
        self._area[fids] = np.linalg.norm(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1) / 2

    def _add(self, face, row, uv):
        fid = len(self.f)
        self.f.append(face)
        self.row.append(row)
        self.orig.append(False)
        self.alive.append(True)
        self.uv.append(uv)
        self._link(fid, face)
        if fid >= len(self._live):
            grow = len(self._live)
            self._tri = np.concatenate([self._tri, np.zeros((grow, 3, 3))])
            self._cent = np.concatenate([self._cent, np.zeros((grow, 3))])
            self._size = np.concatenate([self._size, np.zeros(grow)])
            self._area = np.concatenate([self._area, np.zeros(grow)])
            self._live = np.concatenate([self._live, np.zeros(grow, bool)])
        a, b, c = face
        # Where it is, now; its middle, reach and area with the rest, in `_settle`: one
        # face at a time that was a third of the time spent splitting a coarse surface.
        corners = self._tri[fid]
        corners[0], corners[1], corners[2] = self.xyz[a], self.xyz[b], self.xyz[c]
        self._unmeasured.append(fid)
        self._live[fid] = True
        return fid

    def _settle(self):
        if self._unmeasured:
            fids = np.array(self._unmeasured, np.int64)
            self._unmeasured = []
            self._measure(fids, self._tri[fids])

    def _kill(self, fid):
        self._unlink(fid)
        self.alive[fid] = False
        self._live[fid] = False

    def is_complete(self, v):
        return v >= self.geo.n or v in self.complete

    def face_uv(self, fid):
        if self.uvsrc is None:
            return None
        if self.uv[fid] is None and self.orig[fid]:
            return np.asarray(self.uvsrc[self.row[fid]], float)
        return self.uv[fid]

    def corner_uv(self, fid, vertex):
        uv = self.face_uv(fid)
        return None if uv is None else uv[self.f[fid].index(vertex)]

    def tri(self, fid):
        return self._tri[fid].copy()

    def live(self, points=None, radius=None):
        """
        The faces still in place — or only those that may come within `radius` of any of
        `points` (judged by each face's middle and reach, so none is missed) — and their
        corners.
        """
        self._settle()
        n = len(self.f)
        keep = self._live[:n].copy()
        if points is not None:
            pts = np.atleast_2d(np.asarray(points, float))
            gap = np.min(np.linalg.norm(self._cent[:n, None, :] - pts[None], axis=2), axis=1)
            keep &= gap - self._size[:n] <= radius
        idx = np.flatnonzero(keep)
        return idx.tolist(), self._tri[idx]

    def neighbours(self, fid):
        a, b, c = self.f[fid]
        for x, y in ((a, b), (b, c), (c, a)):
            for g in self.emap[(x, y) if x < y else (y, x)]:
                if g != fid:
                    yield g

    # ---- refining a coarse surface
    def refine(self, reach, target, centres):
        """
        Split faces near the spots until no edge there is longer than `target`.

        On a coarse mesh a hole the size of the weld would contain no face at all, and the
        bridge would be as wide as whatever triangle happened to be there. Each split cuts
        one edge at its midpoint and both faces that share it, so the surface stays exactly
        where it was and no crack or T-junction is made.
        """
        centres = np.atleast_2d(np.asarray(centres, float))
        fids, tris = self.live(centres, reach)
        if not fids:
            return 0
        edges = np.linalg.norm(tris - np.roll(tris, -1, axis=1), axis=2).max(axis=1)
        near = _tri_dist(tris, centres) <= reach
        stack = [fids[i] for i in np.flatnonzero(near & (edges > target))]
        splits = 0
        try:
            while stack:
                fid = stack.pop()
                if not self.alive[fid]:
                    continue
                (u, v), length = self._longest(fid)
                if length <= target or not self._reaches(fid, centres, reach):
                    continue
                # Rivara's longest-edge propagation: walk to the neighbour across the longest
                # edge until that edge is the longest of both faces sharing it, and split
                # there. Splitting the neighbour along whatever edge it happens to share
                # instead makes slivers whose longest edge never gets shorter, and the
                # refinement runs away (it did, on an 80-face sphere).
                here, edge = fid, (u, v)
                for _ in range(64):
                    sharing = self.emap[(min(edge), max(edge))]
                    if len(sharing) != 2:
                        break                   # an open or non-manifold edge: split it as it is
                    g = sharing[0] if sharing[1] == here else sharing[1]
                    (gu, gv), glen = self._longest(g)
                    if glen <= length * (1 + 1e-9) or not (self.is_complete(gu) and self.is_complete(gv)):
                        break
                    here, edge, length = g, (gu, gv), glen
                stack.extend(self._split(*edge))
                stack.append(fid)               # still too coarse if the split was further along
                splits += 1
                if splits > MAX_SPLITS:
                    raise _Refused("tangled")
        finally:
            self._settle()
        return splits

    def _reaches(self, fid, centres, reach):
        """Whether face `fid` comes within `reach` of any of `centres`."""
        t = self._tri[fid]
        d = t[:, None, :] - centres[None]
        if np.einsum("ijk,ijk->ij", d, d).min() <= reach * reach:
            return True                     # a corner does, so the face does: no need to project
        return _tri_dist(t[None], centres)[0] <= reach

    def _longest(self, fid):
        t = self._tri[fid]
        d = t - t[[1, 2, 0]]                # as np.linalg.norm of the same rows, without np.roll
        lengths = np.sqrt((d * d).sum(axis=1))
        i = int(np.argmax(lengths))
        face = self.f[fid]
        return (face[i], face[(i + 1) % 3]), float(lengths[i])

    def _split(self, u, v):
        if not (self.is_complete(u) and self.is_complete(v)):
            raise _Refused("tangled")          # cannot happen with a correctly gathered patch
        if u in self.frozen and v in self.frozen:
            # On the rim of a hole already welded: the tube on its other side is not in
            # this patch, and splitting here would leave a crack against it.
            raise _Refused("crowded")
        key = (u, v) if u < v else (v, u)
        m = self.geo.add((self.xyz[u] + self.xyz[v]) / 2)
        self.xyz[m] = (self.xyz[u] + self.xyz[v]) / 2
        kids = []
        # Each face once: one that names a corner twice is listed twice on its edge,
        # and taking it out a second time failed with 'list.remove(x): x not in list'.
        for g in dict.fromkeys(self.emap[key]):
            face = self.f[g]
            i = next(k for k in range(3) if {face[k], face[(k + 1) % 3]} == {u, v})
            x, y, z = face[i], face[(i + 1) % 3], face[(i + 2) % 3]
            uv = self.face_uv(g)
            if uv is not None:
                ux, uy, uz = uv[i], uv[(i + 1) % 3], uv[(i + 2) % 3]
                um = (ux + uy) / 2
                uv1, uv2 = np.array([ux, um, uz]), np.array([um, uy, uz])
            else:
                uv1 = uv2 = None
            row = self.row[g]
            self._kill(g)
            kids.append(self._add((x, m, z), row, uv1))
            kids.append(self._add((m, y, z), row, uv2))
        return kids

    # ---- the hole
    def normal_near(self, point, radius):
        """Area-weighted normal of the surface within `radius` of `point`."""
        fids, tris = self.live(point, radius)
        if not fids:
            return None
        cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        d = _tri_dist(tris, point)
        pick = d <= radius
        if not pick.any():
            return None
        n = cross[pick].sum(axis=0)       # |cross| is twice the area: area-weighted for free
        return _unit(n) if np.linalg.norm(n) > 0 else None

    def disc(self, centre, towards, radius, taken):
        """
        The faces to cut away for a hole of `radius` around `centre`, facing `towards`.

        Grown face by face from the face under the spot, so the distance is measured along
        the surface: on a thin detail a straight-line radius would jump the edge and take a
        bite out of the far side as well. Only faces turned towards the other piece are
        taken. The result is made a true disc — enclosed gaps filled, pinches where the rim
        would touch itself removed — or refused.

        Returns (faces, rim vertices in order, the face each rim edge came from).
        """
        fids, tris = self.live(centre, radius)
        if not fids:
            raise _Refused("faces_away")
        cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        double_area = np.linalg.norm(cross, axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            normals = cross / double_area[:, None]
        # A margin above zero: a wall standing at right angles to the other piece reads
        # as either side of zero by rounding, and would be taken in stripes.
        facing = np.nan_to_num(normals @ towards) > FACING
        centroid = tris.mean(axis=1)
        dist = _tri_dist(tris, centre)
        ok = facing & (dist <= radius)
        if not ok.any():
            raise _Refused("faces_away")
        index = {fid: k for k, fid in enumerate(fids)}
        start = int(np.flatnonzero(ok)[np.argmin(dist[ok])])
        # Which faces are in is decided by straight-line distance from the spot to their
        # middle; which faces can be *reached* is decided by walking across shared edges
        # over faces turned towards the other piece. Measuring the radius along the walk
        # instead overstates it — a path through face middles zig-zags — and on a sphere
        # cut the hole to two-thirds of the size asked for (0.39 mm for 0.6, read back).
        within = facing & (np.linalg.norm(centroid - centre, axis=1) <= radius)
        region, todo = {start}, [start]
        while todo:
            k = todo.pop()
            for g in self.neighbours(fids[k]):
                j = index.get(g)
                if j is not None and within[j] and j not in region:
                    region.add(j)
                    todo.append(j)
        region = {fids[k] for k in region}
        region = self._make_disc(region, centre, radius)

        taken_area = float(self._area[list(region)].sum())
        if taken_area > MAX_SHARE * self._piece_area(taken_area):
            raise _Refused("small")
        verts = {v for f in region for v in self.f[f]}
        if not all(self.is_complete(v) for v in verts):
            raise _Refused("tangled")
        if verts & taken:
            raise _Refused("crowded")
        edges = {(x, y) if x < y else (y, x) for f in region
                 for x, y in zip(self.f[f], self.f[f][1:] + self.f[f][:1])}
        if len(verts) - len(edges) + len(region) != 1:
            raise _Refused("tangled")      # a ring or a handle, not a disc
        rim, rim_faces = self._rim(region)
        return region, rim, rim_faces

    def _piece_area(self, needed):
        """
        The piece's whole surface area, worked out only if `needed` could exceed the
        share allowed: the patch alone is a lower bound, and summing every face of a
        4.8 M-face body costs a second and a quarter of a gigabyte for nothing.
        """
        alive_area = float(self._area[:len(self.f)][self._live[:len(self.f)]].sum())
        if self.whole or needed <= MAX_SHARE * alive_area:
            return alive_area
        return max(alive_area, self.piece.area())

    def _make_disc(self, region, centre, radius):
        far = 2.0 * radius
        for _ in range(8):
            # Gaps enclosed by the region (faces turned a little away, inside the circle)
            # are filled. A component of what is left is outside once it reaches a face
            # too far from the spot to be inside the hole, or the edge of the patch — the
            # search stops there, so the rest of a large patch is never walked — or, if
            # the whole piece is in the patch and nothing reaches out, the largest one is.
            owner, parts = {}, []
            for f in region:
                for g in self.neighbours(f):
                    if g in region or g in owner:
                        continue
                    me = len(parts)
                    part, outside, todo = [], False, [g]
                    owner[g] = me
                    while todo and not outside:
                        h = todo.pop()
                        part.append(h)
                        if (np.linalg.norm(self._cent[h] - centre) > far
                                or not all(self.is_complete(v) for v in self.f[h])):
                            outside = True
                            break
                        for x in self.neighbours(h):
                            if x in region:
                                continue
                            if x in owner:
                                if owner[x] != me and parts[owner[x]][1]:
                                    outside = True
                                continue
                            owner[x] = me
                            todo.append(x)
                    parts.append([part, outside, float(self._area[part].sum())])
            if parts and not any(p[1] for p in parts):
                max(parts, key=lambda p: p[2])[1] = True
            region_area = float(self._area[list(region)].sum())
            for part, outside, part_area in parts:
                if outside:
                    continue
                if part_area > region_area:
                    # Not a gap in the hole but a whole other side of the piece: the hole
                    # would cut the piece in two.
                    raise _Refused("small")
                region |= set(part)

            # A rim that touches itself at a corner cannot be walked as one loop: take in
            # the faces around that corner.
            out = {}
            pinch = set()
            for f in region:
                face = self.f[f]
                for x, y in zip(face, face[1:] + face[:1]):
                    if any(g in region for g in self.emap[(x, y) if x < y else (y, x)] if g != f):
                        continue
                    if x in out:
                        pinch.add(x)
                    out[x] = y
            if not pinch:
                return region
            for v in pinch:
                if not self.is_complete(v):
                    raise _Refused("tangled")
                region |= self._fan(v, [f for f in region if v in self.f[f]])
        raise _Refused("tangled")

    def _fan(self, v, start):
        """Every face around vertex `v`, found by turning across the edges that meet at it."""
        fan, todo = set(start), list(start)
        while todo:
            f = todo.pop()
            for w in self.f[f]:
                if w == v:
                    continue
                for g in self.emap[(v, w) if v < w else (w, v)]:
                    if g not in fan:
                        fan.add(g)
                        todo.append(g)
        return fan

    def _rim(self, region):
        nxt = {}
        for f in region:
            face = self.f[f]
            for x, y in zip(face, face[1:] + face[:1]):
                others = [g for g in self.emap[(x, y) if x < y else (y, x)] if g != f]
                if any(g in region for g in others):
                    continue
                if len(others) > 1 or x in nxt:
                    raise _Refused("tangled")
                nxt[x] = (y, f)
        if len(nxt) < 3:
            raise _Refused("tangled")
        start = min(nxt)
        rim, rim_faces, v = [], [], start
        while True:
            rim.append(v)
            v, f = nxt[v]
            rim_faces.append(f)
            if v == start or len(rim) > len(nxt):
                break
        if len(rim) != len(nxt) or v != start:
            raise _Refused("tangled")      # more than one rim
        return rim, rim_faces

    def cut(self, region):
        for f in region:
            self.frozen.update(self.f[f])
            self._kill(f)

    def removed_rows(self):
        return [self.row[f] for f in range(len(self.f)) if self.orig[f] and not self.alive[f]]

    def removed_corners(self):
        return {v for f in range(len(self.f)) if self.orig[f] and not self.alive[f] for v in self.f[f]}

    def made(self):
        return [f for f in range(len(self.f)) if self.alive[f] and not self.orig[f]]


# --------------------------------------------------------------------------- the bridge
def _bridge(geo, PA, PB, a_rim, a_faces, b_rim, b_faces, axis):
    """
    The tube between the two rims, in two halves meeting at a ring of new vertices.

    The A rim runs as the cut faces of A ran, which seen from B is anticlockwise; the B
    rim, run backwards, is anticlockwise from the same side. With both running the same
    way round, each triangle takes two corners from one ring and one from the other and
    faces outwards. The A half is a strip of equal counts; the B half joins rings of
    different lengths by always advancing whichever ring is further behind around the
    circle, which cannot cross itself.

    Texture: every new triangle takes all of its coordinates from one face of its own
    side — the cut face that the rim edge it hangs from belonged to — so none of them
    stretches across the atlas between two unrelated places.
    """
    n, m = len(a_rim), len(b_rim)
    Q = [b_rim[(-j) % m] for j in range(m)]
    Qf = [b_faces[(-j - 1) % m] for j in range(m)]
    XP = np.array([PA.xyz[v] for v in a_rim])
    XQ = np.array([PB.xyz[v] for v in Q])
    cP, cQ = XP.mean(axis=0), XQ.mean(axis=0)
    e1, e2 = _basis(axis)

    def plane(X, c):
        return np.stack([(X - c) @ e1, (X - c) @ e2], axis=1)

    def turning(xy):
        return 0.5 * float(np.sum(xy[:, 0] * np.roll(xy[:, 1], -1) - np.roll(xy[:, 0], -1) * xy[:, 1]))

    xyP, xyQ = plane(XP, cP), plane(XQ, cQ)
    if turning(xyP) <= 0 or turning(xyQ) <= 0:
        raise _Refused("faces_away")
    if float((cQ - cP) @ axis) < -1e-6:
        raise _Refused("overlap")

    angle_p = math.atan2(xyP[0, 1], xyP[0, 0])
    angles_q = np.arctan2(xyQ[:, 1], xyQ[:, 0])
    shift = int(np.argmin(np.abs(np.angle(np.exp(1j * (angles_q - angle_p))))))
    Q, Qf, XQ = Q[shift:] + Q[:shift], Qf[shift:] + Qf[:shift], np.roll(XQ, -shift, axis=0)

    def params(X):
        step = np.linalg.norm(np.roll(X, -1, axis=0) - X, axis=1)
        total = step.sum()
        return np.concatenate([[0.0], np.cumsum(step)[:-1]]) / (total if total > 0 else 1.0)

    s, t = params(XP), params(XQ)
    closed_t = np.concatenate([t, [1.0]])
    opposite = np.stack([np.interp(s, closed_t, np.concatenate([XQ[:, k], XQ[:1, k]])) for k in range(3)], axis=1)
    XM = (XP + opposite) / 2
    M = [geo.add(p) for p in XM]
    for v, p in zip(M, XM):
        PA.xyz[v] = p
        PB.xyz[v] = p

    faces, uvs, side = [], [], []
    for i in range(n):
        i1 = (i + 1) % n
        f = a_faces[i]
        ua, ub = PA.corner_uv(f, a_rim[i]), PA.corner_uv(f, a_rim[i1])
        faces += [(a_rim[i], a_rim[i1], M[i1]), (a_rim[i], M[i1], M[i])]
        uvs += [None if ua is None else np.array([ua, ub, ub]),
                None if ua is None else np.array([ua, ub, ua])]
        side += [0, 0]
    i = j = 0
    while i < n or j < m:
        s_next = s[i + 1] if i + 1 < n else 1.0
        t_next = t[j + 1] if j + 1 < m else 1.0
        if j >= m or (i < n and s_next <= t_next):
            q, g = Q[j % m], Qf[j % m]
            uq = PB.corner_uv(g, q)
            faces.append((M[i % n], M[(i + 1) % n], q))
            uvs.append(None if uq is None else np.array([uq, uq, uq]))
            i += 1
        else:
            q0, q1, g = Q[j], Q[(j + 1) % m], Qf[j]
            u0, u1 = PB.corner_uv(g, q0), PB.corner_uv(g, q1)
            faces.append((M[i % n], q1, q0))
            uvs.append(None if u0 is None else np.array([u0, u1, u0]))
            j += 1
        side.append(1)
    xyM = plane(XM, XM.mean(axis=0))
    return {"faces": faces, "uv": uvs, "side": side, "ring": XM, "cP": cP, "cQ": cQ, "XP": XP, "XQ": XQ,
            "areas": (turning(xyP), turning(xyQ)),
            # Read back, not assumed: the width the tube was actually built at, as the
            # diameter of a circle of the same area as its middle ring.
            "width": 2.0 * math.sqrt(max(turning(xyM), 0.0) / math.pi),
            "radius": float(min(np.linalg.norm(xyP, axis=1).mean(), np.linalg.norm(xyQ, axis=1).mean()))}


def _facing(A, B, idx, where_b):
    """
    How squarely each of B's tree points `idx` faces A: 1 turned straight towards it,
    0 standing side-on, -1 turned away.

    Judged by the two surfaces' normals, not by the line to the nearest point of A:
    across a 0.02 mm gap that line runs mostly sideways to the next point of A, and on
    two boxes it threw out two thirds of a flat base.
    """
    _, ja = A.query(where_b[idx])
    return _dot(B.normals_at(idx), -A.normals_at(np.ravel(ja)))


def _inset(A, B, inner, where_b, radius):
    """
    How far each point of `inner` (B's facing, close points) is from the edge of that
    region, measured to the nearest point of B around it that is not in it.

    The back of a sheet does not count as an edge. A detail can be a curved flake
    0.08 mm thick — the figure's is — and then every point of its near side is 0.08 mm
    from its far side; measured to that, the middle of the flake is no deeper than its
    rim, and the weld went wherever.
    """
    pts = where_b[inner]
    lo, hi = pts.min(axis=0) - 2 * radius, pts.max(axis=0) + 2 * radius
    around = np.all((where_b >= lo) & (where_b <= hi), axis=1)
    around[inner] = False
    rest = np.flatnonzero(around)
    if len(rest):
        rest = rest[_facing(A, B, rest, where_b) > -0.5]
    if not len(rest):
        return None
    return cKDTree(where_b[rest]).query(pts)[0]


def _middle(geo, A, B, where_b, dist_b, first, radius):
    """
    The first weld goes in the middle of where the two come close, not at whichever point
    happens to be nearest.

    Where a flat base sits on a flat surface every point of it is equally near, and the
    nearest by a hair is as likely to be a corner as anywhere — a weld there is cut in
    half by the edge (it was, on two boxes 0.02 mm apart). So the close region is every
    point within a quarter of the weld radius of the smallest gap, and the weld goes at
    the point of it furthest from anything that is not close.
    """
    tol = 0.25 * radius
    close = np.flatnonzero(dist_b <= dist_b.min() + tol)
    if len(close) < 2:
        return first
    # Only where the detail's surface is turned towards the body. On the figure this was
    # built for, the nearest point is where the detail's surface turns a corner: a
    # quarter of the faces around it face away, half a hole fits, and the weld read back
    # 0.84 mm wide for 1.2 asked.
    facing = _facing(A, B, close, where_b) > 0.5
    if facing.any():
        close = close[facing]
    pts = where_b[close]
    depth = _inset(A, B, close, where_b, radius)
    if depth is not None:
        # Along a strip (a cylinder lying on a surface) every point is about as deep as
        # the next: of the deepest, take the one nearest their middle.
        deep = np.flatnonzero(depth >= 0.9 * depth.max())
        middle = pts[deep].mean(axis=0)
        centre = close[deep[int(np.argmin(np.linalg.norm(pts[deep] - middle, axis=1)))]]
    else:                                   # the whole detail is close: take its middle
        centre = close[int(np.argmin(np.linalg.norm(pts - pts.mean(axis=0), axis=1)))]
    cand = B.ball(where_b[centre], radius / 4)
    c = _contact(geo, A, B, cand if len(cand) else [centre], within=radius / 2)
    return c if c["gap"] <= first["gap"] + tol else first


def _more_spots(geo, A, B, where_b, dist_b, contacts, spots, radius, diameter):
    """
    Further welds, spread along where the pieces come within a weld's width of each other.

    Farthest-point sampling on its own picks the ends of that region — the rim of a flat
    base, the side wall just above it — exactly where a hole would be cut in half by an
    edge. So the candidates are the points whose surface is turned towards the other
    piece, preferring those well inside that region.

    These are only candidates, up to three for each weld wanted: whether a weld really
    fits is decided by cutting its holes, which the caller does, taking them in order
    until it has enough. Judging it here from the points alone was too strict on a real
    figure — its normals are noisy enough that no point of its detail was more than
    0.24 mm inside the facing region, and every further weld was refused.
    """
    near = np.flatnonzero(dist_b <= dist_b.min() + diameter)
    pts = where_b[near]
    facing = _facing(A, B, near, where_b) > 0.5
    pts = pts[facing]
    depth = _inset(A, B, near[facing], where_b, radius) if len(pts) else None
    if depth is None:
        depth = np.full(len(pts), np.inf)
    wanted = 3 * (spots - 1)
    # Points a whole weld inside the region first; points nearer its edge only if those
    # do not give enough — on a long block the centre line, not the rim of its base.
    for tier in (pts[depth >= radius], pts[(depth >= radius / 4) & (depth < radius)]):
        if not len(tier):
            continue
        spread = np.min([np.linalg.norm(tier - c["b"], axis=1) for c in contacts], axis=0)
        for _ in range(4 * wanted):
            if len(contacts) > wanted or spread.max() < SPOT_SPACING * radius:
                break
            p = tier[int(np.argmax(spread))]
            spread = np.minimum(spread, np.linalg.norm(tier - p, axis=1))
            cand = B.ball(p, radius / 4)
            if not len(cand):
                continue
            c = _contact(geo, A, B, cand, within=radius / 2)
            if c["gap"] > dist_b.min() + diameter:
                continue
            if all(np.linalg.norm(c["a"] - o["a"]) >= SPOT_SPACING * radius
                   and np.linalg.norm(c["b"] - o["b"]) >= SPOT_SPACING * radius for o in contacts):
                contacts.append(c)
                spread = np.minimum(spread, np.linalg.norm(tier - c["b"], axis=1))
    return contacts


def _poking(src, src_cut, dst, centre, reach):
    """
    Whether what is left of `src` near `centre`, once its hole is cut, lies inside `dst`
    as `dst` was before its own hole.

    A detail that dips a little into the body is fine to weld when the dip is inside the
    holes, which take it away. If what is left after cutting still passes into the other
    piece, the two overlap over more than the weld, and the tube would be built through
    solid. Signed only where the foot of the perpendicular is inside a face, where the
    sign is exact; a micron of tolerance so surfaces that merely touch are not called
    crossing.

    `dst` is taken whole on purpose. Measured against what is left of it, the body's
    surface beside its hole read as 0.39 mm inside a detail it never touched: next to
    a hole a surface is open, and "inside" means nothing there.
    """
    near, _ = src.live(centre, reach)
    verts = {v for f in near if f not in src_cut for v in src.f[f]}
    fids, tris = dst.live(centre, 3 * reach)
    if not fids or not verts:
        return False
    pts = np.array([src.xyz[v] for v in verts])
    pts = pts[np.linalg.norm(pts - centre, axis=1) <= reach]
    if not len(pts):
        return False
    k = int(min(16, len(tris)))
    _, nearest = cKDTree(tris.mean(axis=1)).query(pts, k=k)
    nearest = np.asarray(nearest).reshape(len(pts), k)
    P = np.repeat(pts, k, axis=0)
    T = tris[nearest.ravel()]
    q, inside = _closest_on_triangles(P, T[:, 0], T[:, 1], T[:, 2])
    d = np.linalg.norm(P - q, axis=1).reshape(len(pts), k)
    pick = np.argmin(d, axis=1)
    flat = np.arange(len(pts)) * k + pick
    normal = np.cross(T[flat, 1] - T[flat, 0], T[flat, 2] - T[flat, 0])
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-30)[:, None]
    signed = _dot(P[flat] - q[flat], normal)
    return bool(np.any(inside[flat] & (signed < -1e-3)))


def _blocked(geo, A, B, other_mask, PA, PB, tube, cut_a, cut_b, cut_verts):
    """
    Whether the tube's core passes through any part of the model. Returns where, or None.

    Two checks, because neither covers everything: any vertex of any piece inside the
    core (catches a part between the two, however it is meshed), and the core's centre
    line against every remaining face near the two holes (catches a triangle far larger
    than the bridge crossing it with all its corners outside).
    """
    cP, cQ = tube["cP"], tube["cQ"]
    seg = cQ - cP
    length2 = float(seg @ seg)
    if length2 < 1e-12:
        return None
    core = 0.75 * tube["radius"]
    lo, hi = np.minimum(cP, cQ) - core, np.maximum(cP, cQ) + core
    V = geo.V
    box = np.ones(len(V), bool)
    for k in range(3):
        box &= (V[:, k] >= lo[k]) & (V[:, k] <= hi[k])
    ids = np.flatnonzero(box)
    ids = ids[~B.vmask[ids] & (A.vmask[ids] | (other_mask[ids] if other_mask is not None else False))]
    ids = np.concatenate([ids, B.vids])
    ids = np.array([v for v in ids.tolist() if v not in cut_verts], np.int64)
    # Only what lies strictly between the two rims counts. A rim is not flat — on a body
    # with a crease it rises and falls by more than a short tube is long — and the
    # surface just beside it is the piece itself, not another part: counted, the body's
    # own surface beside its hole stopped a weld on the figure this was built for.
    top_of_a = float(((tube["XP"] - cP) @ seg / length2).max())
    foot_of_b = float(((tube["XQ"] - cP) @ seg / length2).min())
    if len(ids) and foot_of_b > top_of_a:
        p = geo.pos(ids)
        along = (p - cP) @ seg / length2
        radial = np.linalg.norm((p - cP) - along[:, None] * seg, axis=1)
        hit = (along > top_of_a) & (along < foot_of_b) & (radial < core)
        if hit.any():
            return p[np.flatnonzero(hit)[0]]
    for patch, cut in ((PA, cut_a), (PB, cut_b)):
        fids, tris = patch.live((cP + cQ) / 2, math.sqrt(length2) / 2 + 1e-9)
        keep = [i for i, f in enumerate(fids) if f not in cut]
        if keep and _segment_hits(tris[keep], cP, cQ):
            return (cP + cQ) / 2
    return None


# --------------------------------------------------------------------------- watertightness
def _known_watertight(mesh):
    """trimesh's own answer if it is already worked out (the service analyses every state)."""
    try:
        cache = mesh._cache
        if "is_watertight" in cache and cache.cache.get("is_watertight"):
            return True
    except Exception:
        pass
    return None


def _watertight_block(block):
    """
    Every edge used by exactly two faces — trimesh's definition — without trimesh's
    hashing, which on a five-million-face piece has run out of memory on this machine:
    one array of edge keys, sorted in place.
    """
    block = np.asarray(block)
    if len(block) == 0:
        return False
    n = int(block.max()) + 1
    keys = np.empty(len(block) * 3, np.int64)
    pos = 0
    for s in range(0, len(block), _ROW_CHUNK):
        part = block[s:s + _ROW_CHUNK]
        for k in range(3):
            u, v = part[:, k], part[:, (k + 1) % 3]
            keys[pos:pos + len(part)] = np.minimum(u, v) * n + np.maximum(u, v)
            pos += len(part)
    keys.sort()
    if len(keys) % 2:
        return False
    return bool(np.array_equal(keys[0::2], keys[1::2]) and not np.any(keys[1:-1:2] == keys[2::2]))


def _seam_closed(PA, PB, tubes):
    """Every edge of every new face used exactly once in each direction."""
    count = {}
    new = []
    for patch in (PA, PB):
        made = set(patch.made())
        for f, alive in enumerate(patch.alive):
            if not alive:
                continue
            face = patch.f[f]
            for x, y in zip(face, face[1:] + face[:1]):
                count[(x, y)] = count.get((x, y), 0) + 1
            if f in made:
                new.append(face)
    for tube in tubes:
        for face in tube["faces"]:
            for x, y in zip(face, face[1:] + face[:1]):
                count[(x, y)] = count.get((x, y), 0) + 1
            new.append(face)
    for face in new:
        for x, y in zip(face, face[1:] + face[:1]):
            if count.get((x, y), 0) != 1 or count.get((y, x), 0) != 1:
                return False
    return True


# --------------------------------------------------------------------------- messages
def _mm(value):
    return f"{value:.2f}" if value < 1 else f"{value:.1f}"


def _say(refusal, diameter, suggestion, floor):
    side = "the detail" if refusal.side == "B" else "the piece it joins"
    if refusal.kind == "faces_away":
        return ("The detail and the piece it should join do not face each other where they come "
                "closest, so there is nowhere to start a bridge. Turn or move the detail so it faces "
                "the surface it belongs on, then weld again.")
    if refusal.kind == "overlap":
        return ("These two pieces pass into each other here, over an area wider than the weld. A "
                "slicer prints them joined where they overlap; if that join looks too small to hold, "
                "try a larger weld.")
    if refusal.kind == "through":
        x, y, z = refusal.where
        return (f"A bridge here would pass through another part of the model, near ({x:.1f}, {y:.1f}, "
                f"{z:.1f}) mm. Use 'Move it closer, then weld' so the bridge is short, or move the detail nearer to "
                "where it belongs and weld again.")
    if suggestion is not None:
        return (f"{side.capitalize()} is too small where they meet for a {_mm(diameter)} mm weld - the "
                f"bridge would take up most of it. Try a {_mm(suggestion)} mm weld instead.")
    if refusal.kind == "small":
        return (f"{side.capitalize()} is too small where they meet for even the thinnest weld that "
                f"prints reliably ({_mm(floor)} mm). Scale the model up, or remove the detail if the "
                "model does not need it.")
    return (f"The surface of {side} is too tangled where they meet to cut a clean hole in (it folds "
            "over itself or has gaps there). Run Repair first, or try a different weld size.")


# --------------------------------------------------------------------------- the weld
def weld(mesh, target_rows, piece_rows, *, mode="bridge", diameter_mm=1.2, spots=1,
         corner_uv=None, face_values=None, max_bridge_mm=20.0, min_mm=None) -> dict:
    """
    Join the piece made of faces `piece_rows` (the detail, B) to the piece made of faces
    `target_rows` (A) with a small tube of solid.

    mode: "bridge" leaves the detail where it is and builds the tube across the gap
        (refused beyond `max_bridge_mm`); "move" first slides the detail straight towards
        A until its nearest point is `CLEARANCE_MM` away (not at all if it is already
        nearer), then welds with a short tube.
    diameter_mm: how thick the tube is (see `min_diameter`, `default_diameter`).
    spots: 1 to 3 separate welds, spread along where the pieces come close. Fewer may be
        placed; `info["skipped"]` then says why.
    corner_uv: optional (F, 3, 2) texture coordinates per face corner. A new face takes
        all its coordinates from one face of the side it joins, never a blend of both.
    face_values: optional {name: array with one row per face (or None)}, e.g. filament
        slots or colours. A tube face takes the commonest value of the faces cut from its
        side for that weld; a split face keeps its parent's.
    min_mm: the thinnest weld ever suggested when a detail is too small (default
        `min_diameter()`).

    info: gap_mm (before anything moved), moved_mm, diameter_mm (asked), spots (each
    {"at": middle of the tube, "length_mm": between the two rims' middles, "width_mm":
    as built, read back from its middle ring, "gap_mm": at that spot}), skipped (plain
    sentences), overlap_mm (how far the pieces were measured passing into each other),
    faces_removed, faces_added, seam_closed (every new edge used once each way) and
    watertight (the seam closed and both pieces were closed to begin with).

    The result's faces are, in this order:
      1. every face of the input that was not removed, in its original order —
         `result["kept"]` holds their old indices (ascending);
      2. the new faces: the replacements for faces split on a coarse mesh (A's, then
         B's), then for each spot in `info["spots"]` order the A half of its tube
         followed by the B half.
    `result["removed"]` holds the old indices of the faces that were taken away.
    Vertices keep their order too, less the ones only the removed faces used, with the
    new ones after them. In "move" mode the detail's vertices are shifted, its faces not.

    Returns {"mesh", "corner_uv", "face_values", "kept", "removed", "info"}.
    """
    faces = np.asarray(mesh.faces)
    vertices = np.asarray(mesh.vertices)
    F = len(faces)
    target_rows = np.asarray(target_rows, np.int64).ravel()
    piece_rows = np.asarray(piece_rows, np.int64).ravel()
    floor = float(min_mm) if min_mm else min_diameter()

    if mode not in ("bridge", "move"):
        raise WeldError("Choose how to weld: 'bridge' (leave the detail where it is) or 'move' "
                        "(bring it up against the surface first).")
    try:
        diameter = float(diameter_mm)
    except (TypeError, ValueError):
        diameter = float("nan")
    if not math.isfinite(diameter) or diameter <= 0:
        raise WeldError(f"The weld size must be a number of millimetres, such as {_mm(default_diameter())}.")
    if not isinstance(spots, (int, np.integer)) or not 1 <= int(spots) <= MAX_SPOTS:
        raise WeldError(f"Choose between 1 and {MAX_SPOTS} weld spots.")
    spots = int(spots)
    if len(target_rows) == 0 or len(piece_rows) == 0:
        raise WeldError("Choose two pieces: the detail, and the piece it should be attached to.")
    if (min(target_rows.min(), piece_rows.min()) < 0
            or max(target_rows.max(), piece_rows.max()) >= F):
        raise WeldError("Those pieces are not part of this model any more. Choose them again.")
    if corner_uv is not None and np.shape(corner_uv)[:2] != (F, 3):
        raise WeldError("The texture coordinates do not match this model. Reload it, then weld again.")
    for name, values in (face_values or {}).items():
        if values is not None and len(values) != F:
            raise WeldError(f"The {name} data does not match this model. Reload it, then weld again.")

    radius = diameter / 2
    spacing = REFINE_EDGE * radius
    geo = _Geo(vertices, faces)
    A, B = _Piece(geo, target_rows, spacing), _Piece(geo, piece_rows, spacing)
    # A face in both lists puts its corners in both pieces, so this one test covers it.
    if A.vmask[B.vids].any():
        raise WeldError("These are already one piece, so there is nothing to weld. Choose the loose "
                        "detail and the piece it should be attached to.")

    # ---- where they come closest
    def measure():
        where = B.all_points()
        d, _ = A.query(where)
        return where, d, _contact(geo, A, B, np.argsort(d)[:CANDIDATES])

    where_b, dist_b, first = measure()
    gap0 = first["gap"]
    if first["overlap"] >= radius:
        raise WeldError("These two pieces already pass well into each other, so a slicer will print "
                        "them joined where they overlap - there is no gap to weld.")
    moved = 0.0
    if mode == "move":
        if gap0 > CLEARANCE_MM:
            # Distance to a surface changes by no more than the distance moved, so a detail
            # moved by less than its gap cannot reach the body. Measured again regardless.
            direction = (first["a"] - first["b"]) / gap0
            step = gap0 - CLEARANCE_MM
            for _ in range(6):
                geo.move(B.vmask, direction * step)
                B.offset = direction * step
                where_b, dist_b, again = measure()
                if again["gap"] >= CLEARANCE_MM * 0.5 and again["overlap"] == 0:
                    break
                step = max(0.0, step - (CLEARANCE_MM - again["gap"]) - CLEARANCE_MM * 0.25)
            else:
                raise WeldError("The detail could not be moved up to the surface without going into it. "
                                "Use 'bridge' to weld it where it is.")
            moved, first = step, again
    elif gap0 > max_bridge_mm:
        raise WeldError(f"The detail is {_mm(gap0)} mm from the piece it should join - too far for a "
                        f"bridge, which is limited to {_mm(max_bridge_mm)} mm. Use 'Move it closer, then weld' to bring "
                        "it up against the surface first, then weld.")

    # ---- where the welds go
    contacts = [_middle(geo, A, B, where_b, dist_b, first, radius)]
    skipped, last_refusal = [], None
    if spots > 1:
        contacts = _more_spots(geo, A, B, where_b, dist_b, contacts, spots, radius, diameter)

    # ---- the two neighbourhoods around every candidate spot
    reach = REFINE_REACH * radius
    try:
        PA = _Patch(geo, A, [c["a"] for c in contacts], reach, [c["seed_a"] for c in contacts], corner_uv)
        PB = _Patch(geo, B, [c["b"] for c in contacts], reach, [c["seed_b"] for c in contacts], corner_uv)
    except _Refused as refusal:
        raise WeldError(_say(refusal, diameter, None, floor)) from None

    other_mask = None
    if len(target_rows) + len(piece_rows) < F:
        rest = np.ones(F, bool)
        rest[target_rows] = False
        rest[piece_rows] = False
        other_mask = np.zeros(geo.n, bool)
        for s in range(0, F, _ROW_CHUNK):
            other_mask[faces[s:s + _ROW_CHUNK][rest[s:s + _ROW_CHUNK]].ravel()] = True

    taken_a, taken_b = set(), set()
    tubes, spot_info, cut_rows = [], [], []
    for k, c in enumerate(contacts):
        if len(tubes) == spots:
            break
        axis = None
        try:
            # Refined here, one spot at a time, so a candidate that is not used leaves the
            # surface as it was — and a hole already cut is never split along its rim.
            PA.refine(reach, REFINE_EDGE * radius, [c["a"]])
            PB.refine(reach, REFINE_EDGE * radius, [c["b"]])
            axis = _axis(PA, PB, c, radius)
            # The tube's width is measured, not assumed, so it can be acted on: where the
            # surface around a hole is wrinkled, faces turned away notch the hole and the
            # tube comes out thinner than asked (0.88 mm for 1.2 on the figure). Then the
            # holes are widened — never past MAX_WIDEN — and what was built is reported.
            hole, made = radius, None
            while True:
                try:
                    made = _holes(geo, PA, PB, c, axis, hole, taken_a, taken_b)
                except _Refused:
                    if made is None:
                        raise
                    break                   # the wider hole would not cut cleanly: keep the last
                if made[-1]["width"] >= WIDE_ENOUGH * diameter or hole >= MAX_WIDEN * radius - 1e-12:
                    break
                hole = min(MAX_WIDEN * radius, hole * diameter / max(made[-1]["width"], 1e-9) * 1.02)
            cut_a, cut_b, tube = made
            if k > 0 and min(tube["areas"]) < 0.5 * math.pi * radius ** 2:
                raise _Refused("edge")      # a further weld would sit across an edge, half a weld
            if _poking(PB, cut_b, PA, c["b"], reach) or _poking(PA, cut_a, PB, c["a"], reach):
                raise _Refused("overlap")
            cut_verts = {v for f in cut_a for v in PA.f[f]} | {v for f in cut_b for v in PB.f[f]}
            where = _blocked(geo, A, B, other_mask, PA, PB, tube, cut_a, cut_b, cut_verts)
            if where is not None:
                raise _Refused("through", where=where)
            if mode == "bridge" and float(np.linalg.norm(tube["cQ"] - tube["cP"])) > max_bridge_mm + diameter:
                raise _Refused("through", where=(tube["cP"] + tube["cQ"]) / 2)
        except _Refused as refusal:
            if k == 0:
                suggestion = None
                if refusal.kind in ("small", "tangled") and refusal.side in ("A", "B") and axis is not None:
                    suggestion = _smaller(PA if refusal.side == "A" else PB,
                                          c["a"] if refusal.side == "A" else c["b"],
                                          axis if refusal.side == "A" else -axis,
                                          diameter, floor)
                raise WeldError(_say(refusal, diameter, suggestion, floor)) from None
            last_refusal = refusal
            continue
        cut_rows.append(([PA.row[f] for f in cut_a], [PB.row[f] for f in cut_b]))
        PA.cut(cut_a)
        PB.cut(cut_b)
        taken_a |= {v for f in cut_a for v in PA.f[f]}
        taken_b |= {v for f in cut_b for v in PB.f[f]}
        tubes.append(tube)
        spot_info.append({"at": [round(float(x), 3) for x in tube["ring"].mean(axis=0)],
                          "length_mm": round(float(np.linalg.norm(tube["cQ"] - tube["cP"])), 3),
                          "width_mm": round(float(tube["width"]), 3),
                          "gap_mm": round(float(c["gap"]), 4)})
    if len(tubes) < spots:
        skipped.append(_spot_skip(last_refusal) if last_refusal is not None
                       else "There is not room for another weld along where these pieces meet.")

    seam = _seam_closed(PA, PB, tubes)
    known = _known_watertight(mesh)
    pieces_closed = True if known else (_watertight_block(A.block) and _watertight_block(B.block))

    # The splice writes the whole mesh out again; the search trees are not needed for
    # it, and on the figure they are a hundred megabytes of the peak.
    A.tree = B.tree = None
    out = _splice(geo, A, B, PA, PB, tubes, cut_rows, corner_uv, face_values, mesh)
    out["info"] = {
        "gap_mm": round(float(gap0), 4),
        "moved_mm": round(float(moved), 4),
        "diameter_mm": round(diameter, 3),
        "spots": spot_info,
        "skipped": skipped,
        "overlap_mm": round(float(first["overlap"]), 4),
        "faces_removed": int(len(out["removed"])),
        "faces_added": int(len(out["mesh"].faces) - len(out["kept"])),
        "seam_closed": bool(seam),
        "watertight": bool(seam and pieces_closed),
    }
    return out


def _axis(PA, PB, c, radius):
    """
    Which way the bridge runs at contact `c`.

    Across a tiny gap the line between the two nearest points is noise — at 0.02 mm it
    can point anywhere — so there the two surfaces' own facing decides; across a wide gap
    the line between them is the bridge; in between, a blend by how wide the gap is
    against the weld.
    """
    normal = None
    na, nb = PA.normal_near(c["a"], radius / 2), PB.normal_near(c["b"], radius / 2)
    if na is not None and nb is not None:
        normal = _unit(na - nb)
    elif na is not None:
        normal = na
    elif nb is not None:
        normal = -nb
    gap_dir = _unit(c["b"] - c["a"])
    if normal is None:
        return gap_dir if np.linalg.norm(gap_dir) > 0 else np.array([0, 0, 1.0])
    weight = min(1.0, c["gap"] / radius)
    axis = _unit(weight * gap_dir + (1 - weight) * normal)
    return axis if np.linalg.norm(axis) > 0 else normal


def _holes(geo, PA, PB, c, axis, hole, taken_a, taken_b):
    """Both holes of `hole` radius for contact `c`, and the tube between them."""
    try:
        cut_a, rim_a, faces_a = PA.disc(c["a"], axis, hole, taken_a)
    except _Refused as refusal:
        refusal.side = "A"
        raise
    try:
        cut_b, rim_b, faces_b = PB.disc(c["b"], -axis, hole, taken_b)
    except _Refused as refusal:
        refusal.side = "B"
        raise
    return cut_a, cut_b, _bridge(geo, PA, PB, rim_a, faces_a, rim_b, faces_b, axis)


def _spot_skip(refusal):
    if refusal.kind == "crowded":
        return "A further weld would overlap one already placed, so it was left out."
    if refusal.kind == "through":
        return "A further weld would have passed through another part of the model, so it was left out."
    if refusal.kind == "edge":
        return "A further weld would have sat across an edge of the detail, so it was left out."
    return "A further weld could not be placed cleanly where these pieces meet, so it was left out."


def _smaller(patch, centre, towards, diameter, floor):
    """The largest smaller weld, down to `floor`, whose hole can actually be cut — or None."""
    tries = []
    d = diameter
    while True:
        d = math.floor(d * 0.8 * 10) / 10
        if d < floor - 1e-9:
            break
        tries.append(d)
    if not tries or tries[-1] > floor + 1e-9:
        if floor < diameter - 1e-9:
            tries.append(floor)
    for d in tries:
        try:
            patch.disc(centre, towards, d / 2, set())
            return d
        except _Refused:
            continue
    return None


def _mode(values):
    if values.ndim == 1:
        uniq, counts = np.unique(values, return_counts=True)
    else:
        uniq, counts = np.unique(values, axis=0, return_counts=True)
    return uniq[int(np.argmax(counts))]


def _splice(geo, A, B, PA, PB, tubes, cut_rows, corner_uv, face_values, mesh):
    """Put the result together: kept faces in order, then the new ones (see `weld`)."""
    faces = geo.faces
    n, F = geo.n, len(faces)

    new_faces, new_uv, new_src = [], [], []     # src: an old row, or ("mode", spot, side)
    for patch in (PA, PB):
        for f in patch.made():
            new_faces.append(patch.f[f])
            new_uv.append(patch.face_uv(f))
            new_src.append(patch.row[f])
    for k, tube in enumerate(tubes):
        for face, uv, side in zip(tube["faces"], tube["uv"], tube["side"]):
            new_faces.append(face)
            new_uv.append(uv)
            new_src.append(("mode", k, side))

    removed = np.array(sorted(PA.removed_rows() + PB.removed_rows()), np.int64)
    used = {v for face in new_faces for v in face}
    for patch in (PA, PB):
        used.update(v for f, alive in enumerate(patch.alive) if alive for v in patch.f[f])
    corners = PA.removed_corners() | PB.removed_corners()
    orphans = np.array(sorted(v for v in corners
                              if v < n and v not in used and (v in PA.complete or v in PB.complete)), np.int64)
    fresh = sorted(v for v in used if v >= n)

    keep = np.ones(F, bool)
    keep[removed] = False
    kept = np.flatnonzero(keep)
    kept_v = n - len(orphans)
    if len(orphans):
        orphan = np.zeros(n, bool)
        orphan[orphans] = True
        remap = np.arange(n, dtype=np.int64) - np.cumsum(orphan)
    else:
        orphan, remap = None, None
    fresh_index = {v: kept_v + i for i, v in enumerate(fresh)}

    out_faces = np.empty((len(kept) + len(new_faces), 3), faces.dtype)
    pos = 0
    for s in range(0, F, _ROW_CHUNK):
        part = faces[s:s + _ROW_CHUNK][keep[s:s + _ROW_CHUNK]]
        if remap is not None:
            part = remap[part]
        out_faces[pos:pos + len(part)] = part
        pos += len(part)
    if new_faces:
        tail = np.array(new_faces, np.int64)
        flat = tail.ravel()
        mapped = np.empty_like(flat)
        old = flat < n
        mapped[old] = remap[flat[old]] if remap is not None else flat[old]
        mapped[~old] = [fresh_index[v] for v in flat[~old].tolist()]
        out_faces[pos:] = mapped.reshape(-1, 3)

    out_vertices = np.empty((kept_v + len(fresh), 3), geo.V.dtype)
    out_vertices[:kept_v] = geo.V[~orphan] if orphan is not None else geo.V
    if geo.delta is not None:
        moving = B.vids if orphan is None else B.vids[~orphan[B.vids]]
        out_vertices[moving if remap is None else remap[moving]] += geo.delta
    if fresh:
        out_vertices[kept_v:] = geo.new_positions(fresh)

    result_mesh = trimesh.Trimesh(vertices=out_vertices, faces=out_faces, process=False, validate=False)
    try:
        result_mesh.metadata.update(dict(mesh.metadata))
    except Exception:
        pass

    def rows_then_new(values, fill_new):
        values = np.asarray(values)
        out = np.empty((len(kept) + len(new_faces),) + values.shape[1:], values.dtype)
        p = 0
        for s in range(0, F, _ROW_CHUNK):
            part = values[s:s + _ROW_CHUNK][keep[s:s + _ROW_CHUNK]]
            out[p:p + len(part)] = part
            p += len(part)
        for i in range(len(new_faces)):
            out[p + i] = fill_new(values, i)
        return out

    uv_out = None
    if corner_uv is not None:
        uv_out = rows_then_new(corner_uv, lambda values, i: new_uv[i])

    values_out = None
    if face_values is not None:
        values_out = {}
        for name, values in face_values.items():
            if values is None:
                values_out[name] = None
                continue
            values = np.asarray(values)
            modes = {}
            for k, (rows_a, rows_b) in enumerate(cut_rows):
                modes[(k, 0)] = _mode(values[np.asarray(rows_a, np.int64)])
                modes[(k, 1)] = _mode(values[np.asarray(rows_b, np.int64)])

            def fill(vals, i, modes=modes):
                src = new_src[i]
                return modes[(src[1], src[2])] if isinstance(src, tuple) else vals[src]

            values_out[name] = rows_then_new(values, fill)

    return {"mesh": result_mesh, "corner_uv": uv_out, "face_values": values_out,
            "kept": kept, "removed": removed}
