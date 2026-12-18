"""
The triangles of a flat cut face.

Closing a cut with nothing but the corners of its outline gives thousands of slivers
running from one side of the face to the other: hard to light, to paint, to carve a
joint into or to mend afterwards. Here the face also gets corners of its own: as close
together as the outline's are beside it, and further apart the further in they lie, so
the triangles are near even-sided and grow evenly away from the edge. A face whose
outline has only long edges (a cut box) is left with the few triangles it needs.

The outline's corners and edges are never moved, split or left out: the side of the
model, the walls of a pin's hole and the letters of a label all meet them. Everything
made is checked against that, and a face that fails the check gets its slivers instead,
which are ugly but closed.

How: corners from a quadtree whose cells are as large as the spacing wanted there;
Delaunay triangles (scipy) over them and the outline; the few outline edges that those
miss put back by clearing the triangles each one crosses; what lies outside dropped. The
corners of a small fold, where the outline crosses itself, are put in last.
"""
import numpy as np

GROWTH = 0.5          # how much longer an edge may be for each step away from the outline
FIRST = 1.2           # the spacing right beside the outline, in its own edge lengths
CLEAR = 0.75          # a corner inside keeps this many edge lengths away from the outline
SMOOTH = 2            # rounds of evening out (one, for an outline of many corners)
MOST = 25_000         # corners inside one face; past this they grow faster
NEAR = 2e-6           # corners of an outline nearer than this to the one before (shares of its size) are put in last


class _Cannot(Exception):
    """This outline cannot be meshed this way (it touches or crosses itself)."""


class _TooNear(_Cannot):
    """Two corners were too near to be told apart."""


def _area2(p) -> float:
    q = np.roll(p, -1, axis=0)
    return float(np.sum(p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]))


def _cross(a, b, c):
    return (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0])


def _inside(rings, points) -> np.ndarray:
    """Which points lie inside `rings` taken together (inside an outline and in none of its holes)."""
    a = np.vstack(rings)
    b = np.vstack([np.roll(r, -1, axis=0) for r in rings])
    out = np.zeros(len(points), dtype=bool)
    lo, hi = float(a[:, 1].min()), float(a[:, 1].max())
    rows = np.flatnonzero((points[:, 1] > lo) & (points[:, 1] < hi))
    if not len(rows):
        return out
    # Only edges at a point's own height matter: they are kept by level.
    levels = int(np.clip(len(a), 1, 4096))
    per = levels / (hi - lo)

    def level(y):
        return np.clip(((y - lo) * per).astype(np.int64), 0, levels - 1)

    first, last = level(np.minimum(a[:, 1], b[:, 1])), level(np.maximum(a[:, 1], b[:, 1]))
    many = last - first + 1
    edge = np.repeat(np.arange(len(a)), many)
    at = np.repeat(first, many) + np.arange(len(edge)) - np.repeat(np.cumsum(many) - many, many)
    edge = edge[np.argsort(at, kind="stable")]
    start = np.r_[0, np.cumsum(np.bincount(at, minlength=levels))]
    for s in range(0, len(rows), 4096):
        row = rows[s:s + 4096]
        own = level(points[row, 1])
        many = start[own + 1] - start[own]
        who = np.repeat(np.arange(len(row)), many)
        e = edge[np.repeat(start[own], many) + np.arange(len(who)) - np.repeat(np.cumsum(many) - many, many)]
        x, y = points[row[who], 0], points[row[who], 1]
        over = (a[e, 1] > y) != (b[e, 1] > y)
        e, x, y, who = e[over], x[over], y[over], who[over]
        t = (y - a[e, 1]) / (b[e, 1] - a[e, 1])
        right = a[e, 0] + t * (b[e, 0] - a[e, 0]) > x
        out[row] = np.bincount(who[right], minlength=len(row)) % 2 == 1
    return out


def _groups(rings) -> list:
    """
    Each outline (anticlockwise) with the holes (clockwise) straight inside it, as lists
    of ring numbers. Two pieces of a model that overlap where they are cut each have an
    outline of their own, and each is closed on its own.
    """
    areas = [_area2(r) for r in rings]
    outer = sorted((i for i, a in enumerate(areas) if a > 0), key=lambda i: areas[i])
    group = {i: [i] for i in outer}
    for i, a in enumerate(areas):
        if a > 0:
            continue
        # By most of its corners: one may be on the outline, where a hole touches it at a corner.
        home = next((o for o in outer if areas[o] >= -a and _inside([rings[o]], rings[i]).mean() > 0.5), None)
        if home is None:
            raise _Cannot
        group[home].append(i)
    return list(group.values())


class _Spacing:
    """How far apart corners should be at a place, from the outline's own edges nearby."""

    def __init__(self, rings):
        from scipy.spatial import cKDTree

        at, long = [], []
        for p in rings:
            q = np.roll(p, -1, axis=0)
            edge = np.linalg.norm(q - p, axis=1)
            # A plane through a fine mesh gives long and tiny edges in turn: go by a few together,
            # but never let a long edge be called short because its neighbours are.
            w = min(4, (len(p) - 1) // 2)
            even = np.mean([np.roll(edge, k) for k in range(-w, w + 1)], axis=0)
            even = np.maximum(even, edge * 0.8)
            many = np.clip(np.ceil(edge / np.maximum(edge.mean(), 1e-300)), 1, 64).astype(np.int64)
            of = np.repeat(np.arange(len(p)), many)
            step = np.arange(len(of)) - np.repeat(np.cumsum(many) - many, many)
            t = ((step + 0.5) / many[of])[:, None]
            at += [p[of] * (1 - t) + q[of] * t]
            long += [even[of]]
        self.at, self.long = np.vstack(at), np.concatenate(long)
        self.tree = cKDTree(self.at)
        self.growth = GROWTH

    def __call__(self, places):
        """(the spacing wanted, how far the outline is, the spacing at the outline there)"""
        off, near = self.tree.query(places, k=min(4, len(self.at)))
        off, near = off.reshape(len(places), -1), near.reshape(len(places), -1)
        here = self.long[near]
        return (FIRST * here + self.growth * off).min(axis=1), off[:, 0], here[:, 0]


def _corners_inside(rings, spacing: _Spacing) -> np.ndarray:
    """Places for corners inside, from a quadtree: cells no larger than the spacing wanted at their middle."""
    lo, hi = rings[0].min(axis=0), rings[0].max(axis=0)
    side = float((hi - lo).max())
    middle, out, held = ((lo + hi) / 2)[None], [], 0
    # Turned a little, so that rows of corners do not run along a straight outline.
    turn = np.array([[np.cos(0.3), np.sin(0.3)], [-np.sin(0.3), np.cos(0.3)]])
    side *= 1.3
    quarter = np.array([[-1, -1], [1, -1], [-1, 1], [1, 1]], dtype=np.float64) / 4 @ turn
    while len(middle):
        want, off, _ = spacing(middle)
        leaf = side <= want
        # Nothing of a cell this far out of reach of the outline, and outside it, is needed.
        out.append(middle[leaf])
        held += int(leaf.sum())
        if held > 4 * MOST:
            raise OverflowError
        go = middle[~leaf]
        go = go[(off[~leaf] < side) | _inside(rings, go)]
        middle = (go[:, None] + quarter[None] * side).reshape(-1, 2)
        side /= 2
    p = np.vstack(out) if out else np.zeros((0, 2))
    if not len(p):
        return p
    _, off, here = spacing(p)
    p = p[off > CLEAR * here]
    return p[_inside(rings, p)]


def _filling(chain, a, b, at, out):
    """Triangles (anticlockwise) between the edge a-b and the corners `chain` on its left, in order from a to b."""
    todo = [(chain, a, b)]
    while todo:
        chain, a, b = todo.pop()
        if not chain:
            continue
        best, (ax, ay), (bx, by) = 0, at[a], at[b]
        for i in range(1, len(chain)):                   # the one whose circle through a and b holds no other
            (cx, cy), (dx, dy) = at[chain[best]], at[chain[i]]
            px, py, qx, qy, rx, ry = ax - dx, ay - dy, bx - dx, by - dy, cx - dx, cy - dy
            if ((px * px + py * py) * (qx * ry - rx * qy) - (qx * qx + qy * qy) * (px * ry - rx * py)
                    + (rx * rx + ry * ry) * (px * qy - qx * py)) > 0:
                best = i
        c = chain[best]
        out.append((a, b, c))
        todo += [(chain[:best], a, c), (chain[best + 1:], c, b)]


def _put_back(tris, missing, sealed, points) -> np.ndarray:
    """`tris` with each `missing` edge among them: the triangles it crosses are cleared and their place filled again."""
    at = points.tolist()
    faces = [tuple(t) for t in tris.tolist()]
    of, round_ = {}, {}
    for i, (a, b, c) in enumerate(faces):
        of[a, b], of[b, c], of[c, a] = i, i, i
        for v in (a, b, c):
            round_.setdefault(v, set()).add(i)

    def side(p, q, r):
        return (at[q][0] - at[p][0]) * (at[r][1] - at[p][1]) - (at[q][1] - at[p][1]) * (at[r][0] - at[p][0])

    for a, b in missing:
        if (a, b) in of or (b, a) in of:
            continue
        for i in round_[a]:
            t = faces[i]
            k = t.index(a)
            x, y = t[(k + 1) % 3], t[(k + 2) % 3]
            if side(a, b, x) < 0 < side(a, b, y):
                break
        else:
            raise _Cannot                                # it runs along another corner
        gone, right, left = [i], [x], [y]
        while True:
            if (x, y) in sealed or (y, x) in sealed:
                raise _Cannot                            # two edges of the outline cross
            i = of[y, x]
            gone.append(i)
            t = faces[i]
            w = t[(t.index(x) + 1) % 3]
            if w == b:
                break
            s = side(a, b, w)
            if s > 0:
                y = w
                left.append(w)
            elif s < 0:
                x = w
                right.append(w)
            else:
                raise _Cannot
        new = []
        _filling(left, a, b, at, new)
        _filling(right[::-1], b, a, at, new)
        if len(new) != len(gone):
            raise _Cannot
        for i in gone:
            t = faces[i]
            for k in range(3):
                of.pop((t[k], t[(k + 1) % 3]), None)
                round_[t[k]].discard(i)
        for i, t in zip(gone, new):
            faces[i] = t
            for k in range(3):
                of[t[k], t[(k + 1) % 3]] = i
                round_[t[k]].add(i)
    return np.array(faces, dtype=np.int64)


def _triangles(points, edges) -> np.ndarray:
    """
    The triangles over `points` inside the outline `edges` (directed, the inside on their
    left), with every one of those edges among them.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import Delaunay, QhullError

    n = len(points)
    frame = np.array([[-1.5, -1.3], [1.3, -1.5], [1.5, 1.3], [-1.3, 1.5]])
    every = np.vstack([points, frame])
    try:
        made = Delaunay(every)
    except (QhullError, ValueError) as why:
        raise _Cannot from why
    if len(made.coplanar):
        raise _TooNear
    tris = made.simplices.astype(np.int64)
    t = every[tris]
    turned = _cross(t[:, 0], t[:, 1], t[:, 2]) < 0
    tris[turned] = tris[turned][:, ::-1]
    width = np.int64(n + 4)

    def directed(tris):
        return tris * width + np.roll(tris, -1, axis=1)

    ahead, back = edges[:, 0] * width + edges[:, 1], edges[:, 1] * width + edges[:, 0]
    have = directed(tris).ravel()
    missing = ~(np.isin(ahead, have) | np.isin(back, have))
    if missing.any():
        tris = _put_back(tris, edges[missing].tolist(), {tuple(e) for e in edges.tolist()}, every)
    key = directed(tris).ravel()
    order = np.argsort(key)
    sorted_ = key[order]

    def of(keys):
        """The triangle each directed edge is of, or -1."""
        i = np.minimum(np.searchsorted(sorted_, keys), len(sorted_) - 1)
        return np.where(sorted_[i] == keys, order[i] // 3, -1)

    inner, outer = of(ahead), of(back)
    if (inner < 0).any() or (outer < 0).any():
        raise _Cannot
    open_ = ~(np.isin(key, ahead) | np.isin(key, back))
    other = of((key % width) * width + key // width)
    link = open_ & (other >= 0)
    mine = np.flatnonzero(link) // 3
    label = connected_components(coo_matrix((np.ones(len(mine), np.int8), (mine, other[link])),
                                            shape=(len(tris), len(tris))), directed=False)[1]
    keep = np.zeros(int(label.max()) + 1, dtype=bool)
    keep[label[inner]] = True
    if keep[label[outer]].any():
        raise _Cannot
    tris = tris[keep[label]]
    if (tris >= n).any():
        raise _Cannot
    return tris


def closes(tris, edges, count) -> bool:
    """Whether `tris` have `edges` (directed) along their edge, once each, and nothing else open."""
    width = np.int64(count)
    key = (tris * width + np.roll(tris, -1, axis=1)).ravel()
    key.sort()
    if len(key) > 1 and (key[1:] == key[:-1]).any():
        return False
    other = np.sort((key % width) * width + key // width)
    return np.array_equal(np.setdiff1d(key, other, assume_unique=True),
                          np.unique(edges[:, 0] * width + edges[:, 1]))


def _evened(points, fixed, tris, spacing) -> np.ndarray:
    """The corners inside moved halfway to the middle of those round them, where that folds nothing."""
    n = len(points)
    e = np.unique(np.sort(np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1), axis=0)
    i, j = np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]]
    many = np.maximum(np.bincount(i, minlength=n), 1)
    middle = np.column_stack([np.bincount(i, points[j, k], minlength=n) / many for k in (0, 1)])
    out = points.copy()
    out[fixed:] += (middle[fixed:] - points[fixed:]) * 0.5
    _, off, here = spacing(out[fixed:])
    near = np.flatnonzero(off < CLEAR * here) + fixed
    out[near] = points[near]
    for _ in range(4):
        t = out[tris]
        bad = np.unique(tris[_cross(t[:, 0], t[:, 1], t[:, 2]) <= 0])
        bad = bad[bad >= fixed]
        if not len(bad):
            return out
        out[bad] = points[bad]
    return points


def _edges_of(rings) -> np.ndarray:
    out, start = [], 0
    for r in rings:
        ids = np.arange(start, start + len(r))
        out.append(np.column_stack([ids, np.roll(ids, -1)]))
        start += len(r)
    return np.vstack(out)


def _folds(rings) -> np.ndarray:
    """
    Which corners (numbered through all the rings) lie in a small fold: where an outline crosses
    itself and comes straight back, as it does where the model's skin folds over itself.
    """
    import shapely

    start = np.cumsum([0] + [len(r) for r in rings])
    left = np.arange(start[-1])
    out = np.zeros(len(left), dtype=bool)
    for _ in range(8):
        own = [left[(left >= a) & (left < b)] for a, b in zip(start, start[1:])]
        if min(len(o) for o in own) < 3:
            raise _Cannot
        every = np.vstack(rings)
        a, b = np.concatenate(own), np.concatenate([np.roll(o, -1) for o in own])
        ring = np.repeat(np.arange(len(own)), [len(o) for o in own])
        first = np.cumsum([0] + [len(o) for o in own])
        lines = shapely.linestrings(np.stack([every[a], every[b]], axis=1))
        i, j = shapely.STRtree(lines).query(lines, predicate="intersects")
        i, j = i[i < j], j[i < j]
        apart = (a[i] != b[j]) & (b[i] != a[j])
        i, j = i[apart], j[apart]
        if not len(i):
            return out
        if (ring[i] != ring[j]).any():
            raise _Cannot
        gone = np.zeros(len(a), dtype=bool)
        for p, q in zip(i.tolist(), j.tolist()):
            size, at = len(own[ring[p]]), first[ring[p]]
            p, q = p - at, q - at
            if q - p > size - (q - p):                   # the short way round from one edge to the other
                p, q = q, p + size
            if q - p > max(8, size // 20):
                raise _Cannot                            # no small fold: two stretches of the outline cross
            gone[at + np.arange(p + 1, q + 1) % size] = True
        out[a[gone]] = True
        left = np.flatnonzero(~out)
    raise _Cannot


def _thinned(rings, near, drop=None):
    """
    The rings without corners that all but coincide with the one before, and without those of
    `drop`: (rings, the place each corner kept had, {place: the corners left out straight after it}).
    """
    out, kept, after, start = [], [], {}, 0
    for r in rings:
        step = np.linalg.norm(np.roll(r, -1, axis=0) - r, axis=1)
        bad = np.zeros(len(r), dtype=bool) if drop is None else drop[start:start + len(r)]
        if step.min() >= near and not bad.any():
            out.append(r)
            kept.append(np.arange(len(r)) + start)
            start += len(r)
            continue
        # It begins at a corner that is kept: the one past the longest edge between two of those.
        first = int(np.argmax(np.where(bad | np.roll(bad, -1), -1.0, step)))
        order = (np.arange(len(r)) + first + 1) % len(r)
        mine = []
        for i in order.tolist():
            if mine and (bad[i] or float(np.hypot(*(r[i] - r[mine[-1]]))) < near):
                after.setdefault(mine[-1] + start, []).append(i + start)
            else:
                mine.append(i)
        if len(mine) < 3:
            raise _Cannot
        out.append(r[mine])
        kept.append(np.array(mine) + start)
        start += len(r)
    return out, np.concatenate(kept), after


def _graded(rings):
    """(corners inside, triangles) for one outline and its holes; _Cannot when it has to be done another way."""
    # A corner two rings share (a hole touching its outline) is two in one place whatever is thinned.
    keys = [{p.tobytes() for p in r + 0.0} for r in rings]
    if sum(len(k) for k in keys) > len(set().union(*keys)):
        raise _Cannot
    near, drop = NEAR, None
    for _ in range(5):
        thin, kept, after = _thinned(rings, near, drop)
        try:
            inner, tris = _meshed(thin)
            break
        except _TooNear:
            near *= 10
        except _Cannot:
            if drop is not None:
                raise
            drop = _folds(rings)
            if not drop.any():
                raise
    else:
        raise _Cannot
    if not after:
        return inner, tris
    count = sum(len(r) for r in rings)
    tris = np.concatenate([kept, np.arange(len(inner)) + count])[tris]
    ahead = dict(zip(kept.tolist(), np.concatenate([np.roll(k, -1) for k in np.split(
        kept, np.cumsum([len(r) for r in thin])[:-1])]).tolist()))
    rows = np.flatnonzero(np.isin(tris, list(after)).any(axis=1))
    gone, new = [], []
    for i in rows.tolist():
        # A triangle can have two such edges: each is opened in turn.
        mine, split = [tuple(tris[i].tolist())], False
        for k in range(3):
            a, b = int(tris[i, k]), int(tris[i, (k + 1) % 3])
            if a not in after or ahead[a] != b:
                continue
            split = True
            at = next(m for m, t in enumerate(mine) if any(t[q] == a and t[(q + 1) % 3] == b for q in range(3)))
            t = mine.pop(at)
            w = next(v for v in t if v not in (a, b))
            run = [a, *after[a], b]
            mine += [(p, q, w) for p, q in zip(run, run[1:])]
        if split:
            gone.append(i)
            new += mine
    new = np.array(new, dtype=np.int64).reshape(-1, 3)
    tris = np.vstack([np.delete(tris, gone, axis=0), new])
    if not closes(tris, _edges_of(rings), count + len(inner)):
        raise _Cannot
    # Corners put back for being too near the one before can lie well off the edge they were left out
    # of, once `near` has grown: their triangles then fold over. (Those of a fold of the outline do anyway.)
    if drop is not None:
        new = new[~((new < count) & drop[np.minimum(new, count - 1)]).any(axis=1)]
    t = np.vstack([*rings, inner])[new]
    if (_cross(t[:, 0], t[:, 1], t[:, 2]) < -1e-12 * sum(_area2(r) for r in rings)).any():
        raise _Cannot
    return inner, tris


def _meshed(rings):
    """_graded, for rings whose corners are all apart."""
    outline = np.vstack(rings)
    edges = _edges_of(rings)
    spacing = _Spacing(rings)
    while True:
        try:
            inner = _corners_inside(rings, spacing)
        except OverflowError:
            inner = None
        if inner is not None and len(inner) <= MOST:
            break
        spacing.growth *= 1.6
        if spacing.growth > 50:
            raise _Cannot
    points = np.vstack([outline, inner])
    tris = _triangles(points, edges)
    for _ in range(0 if not len(inner) else SMOOTH if len(outline) < 4000 else 1):
        points = _evened(points, len(outline), tris, spacing)
        tris = _triangles(points, edges)
    t = points[tris]
    area = _cross(t[:, 0], t[:, 1], t[:, 2])
    whole = sum(_area2(r) for r in rings)
    if not closes(tris, edges, len(points)) or abs(float(np.abs(area).sum()) - whole) > 1e-6 * max(whole, 1e-12):
        raise _Cannot
    return points[len(outline):], tris


def _plain(rings):
    """The same for outlines that touch or cross: closed, without corners inside."""
    import manifold3d

    return np.zeros((0, 2)), np.asarray(manifold3d.triangulate(rings), dtype=np.int64).reshape(-1, 3)


def _unpinched(rings):
    """
    The rings, each that passes the same place twice (where two parts of a cut face touch at one
    corner) split there into two, as the numbers of their corners through all of `rings`; None when
    none does. A part that would have fewer than three corners leaves its ring as it was.
    """
    every = np.vstack(rings) + 0.0                        # -0.0 is 0.0
    start = np.cumsum([0] + [len(r) for r in rings])
    out, split = [], False
    for a, b in zip(start, start[1:]):
        todo = [list(range(a, b))]
        while todo:
            ids, seen = todo.pop(), {}
            for k, i in enumerate(ids):
                key = every[i].tobytes()
                j = seen.get(key)
                if j is not None and k - j >= 3 and len(ids) - (k - j) >= 3:
                    todo += [ids[j:k], ids[k:] + ids[:j]]
                    split = True
                    break
                seen[key] = k
            else:
                out.append(np.array(ids, dtype=np.int64))
    return out if split else None


def fill(rings):
    """
    The area inside `rings` ((n, 2) each: outlines anticlockwise, holes clockwise, no closing
    corner) in triangles. Returns (corners added, the number of an outline corner each one
    belongs with, faces, anticlockwise); in the faces the rings' corners come first, in order.
    """
    rings = [np.asarray(r, dtype=np.float64) for r in rings]
    parts = _unpinched(rings)
    if parts is None:
        added, beside, faces = _filled(rings)
        return added, beside, _without_twice(rings, faces)
    # Filled as two: a ring through the same corner twice is read as two corners in one place, and
    # those cannot be told apart, so the face was thinned and folded over (tourist figure, 2026-12-17).
    every, old = np.vstack(rings), np.concatenate(parts)
    added, beside, faces = _filled([every[p] for p in parts])
    faces = np.concatenate([old, np.arange(len(added)) + len(every)])[faces]
    return added, old[beside], _without_twice(rings, faces)


def _without_twice(rings, faces):
    """
    `faces` without those joining a corner to itself. Filled without corners inside, a hole that touches its
    outline gets a triangle of no size from the corner they share, there once in each: in the model, a face
    with one corner twice. Two corners next to one another in a ring are left be, place or no place.
    """
    every = np.vstack(rings) + 0.0
    ring = np.repeat(np.arange(len(rings)), [len(r) for r in rings])
    first = np.cumsum([0] + [len(r) for r in rings])[ring]
    size = np.array([len(r) for r in rings])[ring]
    twice = np.zeros(len(faces), dtype=bool)
    for p, q in ((0, 1), (1, 2), (2, 0)):
        a, b = faces[:, p], faces[:, q]
        both = (a < len(every)) & (b < len(every))
        a, b = np.where(both, a, 0), np.where(both, b, 0)
        step = (b - a) % size[a]
        beside = (ring[a] == ring[b]) & ((step == 1) | (step == size[a] - 1))
        twice |= both & ~beside & (every[a] == every[b]).all(axis=1)
    return faces[~twice]


def _filled(rings):
    every = np.vstack(rings)
    lo, hi = every.min(axis=0), every.max(axis=0)
    middle, scale = (lo + hi) / 2, max(float((hi - lo).max()), 1e-300)
    small = [(r - middle) / scale for r in rings]
    start = np.cumsum([0] + [len(r) for r in rings])
    try:
        groups = _groups(small)
    except _Cannot:
        groups = [list(range(len(rings)))]
    added, beside, faces, count = [], [], [], int(start[-1])
    for group in groups:
        mine = [small[i] for i in group]
        try:
            inner, tris = _graded(mine)
        except _Cannot:
            inner, tris = _plain(mine)
        ids = np.concatenate([np.arange(start[i], start[i + 1]) for i in group] + [np.arange(len(inner)) + count])
        faces.append(ids[tris])
        added.append(inner)
        beside.append(np.full(len(inner), start[group[0]], dtype=np.int64))
        count += len(inner)
    return np.vstack(added) * scale + middle, np.concatenate(beside), np.vstack(faces)
