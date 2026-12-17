"""
Where to cut a figure into parts that print well: the head, the arms and the legs off
the body, each with one flat cut through a narrow place near where it joins.

How (docs/design/SPLIT.md):
1. The model is filled in on a grid of small cubes (one ray up each column, inside
   between each pair of crossings), so a model that is not quite closed still fills.
2. The grid is swept slice by slice along each axis, both ways, and each slice's separate
   pieces are followed from one slice to the next. A piece that starts on its own (a
   hand, a foot), runs on as one piece, then runs into something bigger than itself is a
   limb: it is cut a little short of where it joins, where it is narrowest. Legs reach
   the floor; arms do not.
3. Sweeping down from the top, the narrowest slice of the top piece between a wider one
   above (the head) and a wider one below (the shoulders) is the neck.
4. A limb found sweeping two ways (an arm held out at an angle) is kept once, cut
   nearer the body.
5. An arm hanging beside the body, where the grid runs it into the chest below the
   shoulder, gets a slanted plane instead: rays measure the gap between arm and body,
   the plane goes along it, and it is checked on the model before it is offered.
6. Every other cut is proved on the model too before it is offered (`_Proof`): it must free
   that limb, and not take off the body instead. One that does not free it is tried lower
   down the same limb, then left out, and the note says which limb that was.

Nothing here changes the model: it only suggests planes, each with a point on the limb,
for engine/cut.py to cut that limb only (the plane may pass through other parts of the
model too, such as a hand hanging beside the hip).
"""
from __future__ import annotations

import numpy as np

MOST_UNSURE = 0.2             # of the rays that meet the model, those that may miss a surface and be put right
GRID = 112                    # cubes along the model's longest side
MIN_SHARE = 0.004             # a limb is at least this share of the model's volume
MAX_CUTS = 12
HEAD_REACH = 0.45            # the neck is within this share of the figure's height from the top
STUB_SLICES = 4               # pieces this few slices long that meet (fingers) start a limb
# A slanted plane must clear the arm and the body by this share of the arm's radius where the
# rays measured them (0.1 mm on a 10 mm arm). The rays sample; the check on the model decides.
SLANT_MARGIN = 0.02
MAX_PROOFS = 40               # cuts proved at most, so a model of many scraps stays quick
LOWER_TRIES = 5               # halvings when looking for a place lower down a limb
# A cut this many times the area the grid saw of the limb goes through more than the limb. On
# the test figures cuts that work are at 0.6 to 1.3 times; through two legs where they join, 2.6;
# along a strut and into the body, 10.
WIDER = 1.8


class SplitError(ValueError):
    """Why a figure cannot be split, said so a person can act on it."""


def _facing(vertices, faces, tri):
    """
    Which way the triangles `tri` face (not of unit length; only the sign is wanted). Only
    the triangles a ray hit, a few thousand: all of a million-face model's normals take a
    third of a second.
    """
    v = vertices[faces[tri]]
    return np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])


def _fill(mesh, lo, pitch, shape):
    """
    The grid's cubes inside the model: one ray up each column, counting the surface it
    goes in through (+1) and out through (-1); inside wherever the count is above 0, so
    pieces that overlap (an arm pushed into the body) fill as one.
    """
    nx, ny, nz = shape
    xs = lo[0] + (np.arange(nx) + 0.5) * pitch
    ys = lo[1] + (np.arange(ny) + 0.5) * pitch
    gx, gy = np.meshgrid(xs, ys, indexing="ij")
    origins = np.column_stack([gx.ravel(), gy.ravel(), np.full(gx.size, lo[2] - pitch)])
    dirs = np.tile([0.0, 0.0, 1.0], (len(origins), 1))
    locations, ray, tri = mesh.ray.intersects_location(origins, dirs, multiple_hits=True)
    inside = np.zeros(shape, dtype=bool)
    if not len(ray):
        return inside
    order = np.lexsort((locations[:, 2], ray))
    ray, z, tri = ray[order], locations[order, 2], tri[order]
    step = np.where(_facing(mesh.vertices.view(np.ndarray), mesh.faces.view(np.ndarray), tri)[:, 2] < 0,
                    1, -1)                                      # facing down: going in
    # Crossings the same way closer than a hundredth of a cube are one crossing (an edge hit twice). In and
    # straight out again is two: a ray that only just touches a ridge.
    keep = np.ones(len(z), dtype=bool)
    keep[1:] = ~((ray[1:] == ray[:-1]) & (step[1:] == step[:-1]) & (np.diff(z) < pitch * 0.01))
    ray, z, step = ray[keep], z[keep], step[keep]
    starts = np.flatnonzero(np.r_[True, ray[1:] != ray[:-1]])
    count = np.cumsum(step)
    count -= np.repeat(count[starts] - step[starts], np.diff(np.r_[starts, len(ray)]))
    # From each crossing to the next on the same ray, inside where the count is above 0.
    nxt = np.r_[ray[1:] == ray[:-1], False]
    rows = np.flatnonzero((count > 0) & nxt)
    k_in = np.clip(np.ceil((z[rows] - lo[2]) / pitch - 0.5).astype(int), 0, nz)
    k_out = np.clip(np.floor((z[rows + 1] - lo[2]) / pitch - 0.5).astype(int) + 1, 0, nz)
    flat = inside.reshape(nx * ny, nz)
    for c, a, b in zip(ray[rows].tolist(), k_in.tolist(), k_out.tolist()):
        if b > a:
            flat[c, a:b] = True
    # A ray that went in as often as it came out is sure. One that did not slipped between two faces, or met a
    # hole: it would fill the empty space between an arm and the head, say, and join them. Such a column is as the
    # nearest sure one is, unless the model is so open that few are.
    ends = np.r_[starts[1:], len(ray)] - 1
    unsure = np.zeros(nx * ny, dtype=bool)
    unsure[ray[starts[count[ends] != 0]]] = True
    if 0 < unsure.sum() < MOST_UNSURE * len(starts):
        from scipy import ndimage

        near = ndimage.distance_transform_edt(unsure.reshape(nx, ny), return_distances=False, return_indices=True)
        inside = inside[near[0], near[1]]
    return inside


def _grid(vertices, faces):
    import trimesh

    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    lo, hi = mesh.bounds
    pitch = float((hi - lo).max()) / GRID
    if pitch <= 0:
        raise SplitError("The model has no size to split. Open a figure first.")
    lo = lo - pitch
    shape = tuple(int(v) for v in np.ceil((hi - lo) / pitch) + 2)
    return _fill(mesh, lo, pitch, shape), lo, pitch, mesh


def _slices(inside, axis):
    """Each slice across `axis` labelled into its separate pieces: (labels moved so axis is first, counts)."""
    from scipy import ndimage

    grid = np.moveaxis(inside, axis, 0)
    labels = np.zeros(grid.shape, dtype=np.int32)
    counts = []
    for k in range(grid.shape[0]):
        labels[k], c = ndimage.label(grid[k])
        counts.append(c)
    return labels, counts


def _links(labels, k):
    """Which pieces of slice k-1 touch which of slice k: pairs (a, b), 1-based."""
    a, b = labels[k - 1], labels[k]
    both = (a > 0) & (b > 0)
    if not both.any():
        return np.zeros((0, 2), dtype=np.int64)
    return np.unique(np.column_stack([a[both], b[both]]), axis=0)


def _cubes(labels, nodes, axis, flip):
    """The grid positions (i, j, k) of the slices' pieces `nodes` [(slice, label)], swept along `axis`."""
    n = labels.shape[0]
    out = []
    for k, lab in nodes:
        across = np.argwhere(labels[k] == lab)
        out.append(np.insert(across, axis, (n - 1 - k) if flip else k, axis=1))
    return np.concatenate(out)


def _branches(labels, counts):
    """
    Limbs found sweeping one way along the slices: a piece that starts on its own (a
    hand, a foot), runs through the slices as one piece, then joins a bigger one. Each:
    (slices [(k, label)], the slice where it joins).
    """
    n = len(counts)
    succ, pred = {}, {}
    for k in range(1, n):
        for a, b in _links(labels, k).tolist():
            succ.setdefault((k - 1, a), []).append((k, b))
            pred.setdefault((k, b), []).append((k - 1, a))
    # How many slices each piece reaches back: fingers that meet in a hand reach back only a few.
    depth = {}
    for k in range(n):
        for lab in range(1, counts[k] + 1):
            depth[(k, lab)] = 1 + max((depth[p] for p in pred.get((k, lab), [])), default=0)
    found = []
    for k in range(n):
        for lab in range(1, counts[k] + 1):
            node = (k, lab)
            before = pred.get(node, [])
            # A start: nothing before it, what is before it splits (feet off a base), or only
            # short stubs meet in it (fingers in a hand).
            stubs = len(before) > 1 and max(depth[p] for p in before) <= STUB_SLICES
            if before and not stubs and not (len(before) == 1 and len(succ.get(before[0], [])) > 1):
                continue
            chain, sizes = [node], [_area(labels, node)]
            while True:
                after = succ.get(chain[-1], [])
                if not after:
                    break
                here = sizes[-1]
                limb = float(np.median(sizes))
                main = max(after, key=lambda a: _area(labels, a))
                big = _area(labels, main)
                # Small bits that branch off or join on the way (a strap, a fold) do not end it.
                aside = all(_area(labels, a) < 0.3 * big for a in after if a != main)
                joining = all(_area(labels, p) < 0.3 * here for p in pred.get(main, []) if p != chain[-1])
                others = len(after) > 1 or len(pred.get(main, [])) > 1
                # On its own it follows its own shape (a rounded tip widening); where other bits
                # meet it, it may not grow past twice its usual size (that is the body).
                if not others or (aside and joining and big <= 1.5 * here and big <= 2.0 * limb):
                    chain.append(main)
                    sizes.append(big)
                    continue
                # A limb runs into something bigger than itself.
                if sum(_area(labels, a) for a in after) > 1.5 * here or (others and big > 2.0 * limb):
                    found.append((chain, main))
                break
    return found


def _area(labels, node):
    k, lab = node
    return int(np.count_nonzero(labels[k] == lab))


def _neck(labels, counts):
    """
    Sweeping down from the top: the narrowest slice of the top piece between a wider
    one above (a head) and a wider one below (the shoulders). [(nodes above it, the
    neck's node)], the biggest head first, none twice.
    """
    succ = {}
    for k in range(1, len(counts)):
        for a, b in _links(labels, k).tolist():
            succ.setdefault((k - 1, a), []).append((k, b))
    occupied = [k for k, c in enumerate(counts) if c]
    if not occupied:
        return []
    # The neck is high on the figure: the first narrowing from the top, in its upper part
    # (lower down, following the biggest piece reaches a leg, and an ankle is narrow too).
    reach = max(6, int(HEAD_REACH * len(occupied)))
    has_pred = {node for nodes in succ.values() for node in nodes}
    # Each piece that begins high up could be the head; raised hands begin above it.
    starts = [(k, l) for k in occupied[:reach] for l in range(1, counts[k] + 1) if (k, l) not in has_pred]
    necks = {}
    for start in starts:
        found = _neck_from(labels, succ, start, occupied[0] + reach)
        if found is not None and (found[1][1] not in necks or found[0] > necks[found[1][1]][0]):
            necks[found[1][1]] = found
    # A head is bigger than a hand.
    return [neck for _, neck in sorted(necks.values(), key=lambda n: -n[0])]


def _neck_from(labels, succ, start, limit):
    """
    (volume above, (nodes above, the neck's node)) following the biggest piece down from
    start, with the neck above slice limit, or None.
    """
    chain = [start]
    while True:
        after = succ.get(chain[-1], [])
        if not after:
            break
        # Down past the shoulders, where the arms branch off: follow the body, the biggest piece.
        chain.append(max(after, key=lambda node: _area(labels, node)))
    areas = np.array([_area(labels, node) for node in chain], dtype=np.float64)
    if len(areas) < 6:
        return None
    best = None
    for i in range(2, len(areas) - 2):
        if chain[i][0] >= limit:
            break
        widest = int(np.argmax(areas[:i]))             # the head's widest slice, above
        above, below = areas[widest], areas[i + 1:].max()
        if areas[i] <= areas[widest:i + 1].min() and areas[i] * 2.0 <= above and areas[i] * 2.0 <= below:
            best = i
            break
    if best is None:
        return None
    # The narrowest stretch can be several slices long: cut at its lower end, on the body side,
    # but a slice clear of where it widens, or the head takes a thin rim of shoulder with it.
    first = best
    while best + 1 < len(areas) - 1 and areas[best + 1] <= areas[best] * 1.08:
        best += 1
    if best > first:
        best -= 1
    return float(areas[:best].sum()), (chain[:best], chain[best])


def _rays(mesh, model, origins, direction, pitch):
    """
    Where rays from `origins` along `direction` cross the surface, nearest first, an edge
    hit twice counted once: per ray, (distances, +1 leaving the inside / -1 going in, points).
    `model`: (corners, faces) of `mesh` as arrays.
    """
    dirs = np.tile(direction, (len(origins), 1))
    locations, ray, tri = mesh.ray.intersects_location(origins, dirs, multiple_hits=True)
    out = [(np.zeros(0), np.zeros(0, dtype=np.int8), np.zeros((0, 3))) for _ in range(len(origins))]
    if not len(ray):
        return out
    t = np.einsum("ij,j->i", locations - origins[ray], direction)
    order = np.lexsort((t, ray))
    ray, t, tri, locations = ray[order], t[order], tri[order], locations[order]
    keep = np.ones(len(t), dtype=bool)
    keep[1:] = ~((ray[1:] == ray[:-1]) & (np.diff(t) < pitch * 0.01))
    ray, t, tri, locations = ray[keep], t[keep], tri[keep], locations[keep]
    way = np.where(_facing(model[0], model[1], tri) @ direction > 0, 1, -1).astype(np.int8)
    bounds = np.flatnonzero(np.r_[True, ray[1:] != ray[:-1], True])
    for a, b in zip(bounds[:-1], bounds[1:]):
        out[int(ray[a])] = (t[a:b], way[a:b], locations[a:b])
    return out


def _slanted(mesh, model, cubes, shape, lo, pitch, centre, level_at):
    """
    A slanted plane that takes a hanging arm off at the shoulder, where the level cut
    has to go lower: {"normal", "at", "diameter"}, or None to keep the level cut.

    The grid cannot see a gap narrower than one of its cubes, so an arm hanging a
    millimetre or two from the chest joins the body there, and the level cut lands
    mid upper arm. Rays from the arm's own centre line toward the body measure that gap
    exactly. Where the arm runs beside the body with a gap all the way up to where it
    meets it, a plane lying in the gap, along the arm, crosses the model at the shoulder
    only (and, apart, wherever else it passes), so the local cut takes the whole arm.

    Every plane is checked on the model itself before it is offered: the place it cuts
    must be about the arm's size (a plane that slices into the chest crosses far more),
    and the arm's side must be joined to the rest through that place only. If anything
    is in doubt the level cut stays; it is never worse than before.

    `model`: (corners, faces) of `mesh` as arrays.

    Also returns, under "arm", the arm's own stretch: (a point on its centre line, the line's
    direction, its radius, from where to where along the line), for telling other finds on
    the same arm apart from a leg the plane happens to reach.
    """
    from engine import cut as CUT

    idx = np.column_stack(np.unravel_index(cubes, shape))
    pts = lo + (idx + 0.5) * pitch
    levels, inverse, counts = np.unique(idx[:, 2], return_inverse=True, return_counts=True)
    if len(levels) < 6:
        return None
    # The arm's centre line: the middle of each slice, fitted straight (a hanging arm).
    z = lo[2] + (levels + 0.5) * pitch
    middle = np.column_stack([np.bincount(inverse, pts[:, i]) / counts for i in (0, 1)])
    w = np.sqrt(counts.astype(np.float64))
    sx = np.polyfit(z, middle[:, 0], 1, w=w)[0]
    sy = np.polyfit(z, middle[:, 1], 1, w=w)[0]
    a = np.array([sx, sy, 1.0])
    a /= np.linalg.norm(a)                                  # up the arm, toward the shoulder
    if a[2] < 0.8:
        return None                                         # not hanging: the level cut suits it
    r = float(np.sqrt(np.median(counts) / np.pi) * pitch)   # the arm's radius
    m = pts.mean(axis=0)
    out = m - np.asarray(centre, dtype=np.float64)
    out[2] = 0.0
    if np.linalg.norm(out) < r:
        return None                                         # in front of the body: no side to cut along
    out /= np.linalg.norm(out)
    across = out - (out @ a) * a                            # from the body toward the arm, square to it
    across /= np.linalg.norm(across)
    side = np.cross(a, across)

    # Up the arm in half cubes, from the hand to the top of the model: five rays across it
    # at each step, each cast both ways, toward the body and away from it.
    lowest = float(((pts - m) @ a).min()) + pitch
    V, F = model
    top = (float(V[:, 2].max()) - m[2]) / a[2]
    heights = np.arange(lowest, top, pitch / 2)
    if len(heights) < 4:
        return None
    offsets = np.array([-0.6, -0.3, 0.0, 0.3, 0.6]) * r
    centre_ray = len(offsets) // 2
    origins = (m + heights[:, None, None] * a + offsets[None, :, None] * side).reshape(-1, 3)
    inward = _rays(mesh, model, origins, -across, pitch)
    outward = _rays(mesh, model, origins, across, pitch)
    reach = 2.0 * r                    # the body is "close" within one arm's width of it
    arm_side, body_side, rows = [], [], []
    before = [[] for _ in offsets]                          # each ray's way out on the body side so far
    joined_at = None
    for i, h in enumerate(heights):
        status = "gap"
        for j in range(len(offsets)):
            t, way, hit = inward[i * len(offsets) + j]
            t_out, way_out, _ = outward[i * len(offsets) + j]
            if not len(t) or way[0] < 0 or not len(t_out) or way_out[0] < 0:
                if j == centre_ray:
                    status = "outside"                      # the centre line has left the arm
                continue
            # Still the arm while its surface on the body side carries on as it was. At the
            # shoulder the way out toward the body runs on through the shoulder itself (and
            # out under it, or not at all): suddenly much longer than a step or two before,
            # and longer than the way out on the other side. A fist or a biceps grows over
            # several steps and on both sides, so it is not taken for the shoulder. (Comparing
            # the two sides alone is not enough: the fitted line can sit a millimetre off the
            # arm's middle.)
            recent = before[j][-6:]
            if t[0] > t_out[0] + 0.5 * pitch and (
                    not recent or t[0] > 1.3 * float(np.median(recent)) + 0.5 * pitch):
                if j == centre_ray:
                    status = "joined"
                continue
            before[j].append(float(t[0]))
            arm_side.append(hit[0])
            rows.append(i)
            if len(t) > 1 and way[1] < 0 and t[1] - t[0] <= reach:
                body_side.append((hit[1], i))
        if status == "outside":
            return None                                     # the arm ends, or bends away, before it meets the body
        if status == "joined":
            joined_at = float(h)
            break
    if joined_at is None or not body_side:
        return None
    level_h = float((np.asarray(level_at) - m) @ a)
    if joined_at - level_h < 2 * r:
        # The grid saw the gap: the level cut is already within an arm's width of where the
        # arm meets the body. It stays, as in 2.16, so both arms of a figure are cut alike
        # (on a mirror image one arm was slanted and the other not, either side of this line).
        return None
    if not any(heights[i] > level_h for _, i in body_side):
        return None                     # the body is not close above the level cut: that cut is at the shoulder

    # The plane in the gap: tipped a little along the arm, it keeps the widest margin from both.
    below = heights[np.asarray(rows)] < joined_at             # the shoulder's own row is not the gap
    E, E_h = np.asarray(arm_side)[below], heights[np.asarray(rows)][below]
    T = np.array([p for p, i in body_side if heights[i] < joined_at])
    T_h = np.array([heights[i] for _, i in body_side if heights[i] < joined_at])
    if not len(T):
        return None
    # Clear of the whole arm if it can be (the hand too), else of the stretch just below the
    # shoulder only: the check on the model then decides whether that still frees the arm.
    best = None
    for window in (np.inf, 4.0 * r):
        e, t_ = E[E_h >= joined_at - window], T[T_h >= joined_at - window]
        if not len(e) or not len(t_):
            continue
        tries = []
        for k in np.linspace(-0.25, 0.25, 51):               # up to 14 degrees either way
            n = across + k * a
            n /= np.linalg.norm(n)
            arm_at, body_at = float((e @ n).min()), float((t_ @ n).max())
            tries.append(((arm_at - body_at) / 2, k, n, (arm_at + body_at) / 2))
        margin, _, n, c = max(tries, key=lambda x: (x[0], -abs(x[1])))
        if margin >= SLANT_MARGIN * r:
            best = (n, c)
            break
    if best is None:
        return None                                         # arm and body touch: no plane between them
    n, c = best

    # Checked on the model, with the cut's own code: the place the plane crosses at the
    # shoulder, how big it is, and what cutting it frees. Only faces that reach the plane
    # can be crossed, so only those are handed over (a large model has a million).
    shoulder = m + joined_at * a
    shoulder = shoulder - (shoulder @ n - c) * n
    d = CUT._distances(V, shoulder, n)
    s = np.sign(d).astype(np.int8)
    fs = s[F]
    reaching = np.flatnonzero((fs.max(axis=1) >= 0) & (fs.min(axis=1) <= 0))
    near = F[reaching]
    try:
        place = CUT._place(V, near, s, d, n, shoulder)
    except CUT.CutError:
        return None                                         # overlapping shells: the level cut says so
    if place is None:
        return None
    rows_cut, p, q = CUT._segments(V, near, s, d)
    mine = place[0][rows_cut]
    p, q = p[mine], q[mine]
    length = np.linalg.norm(q - p, axis=1)
    if not len(p) or length.sum() <= 0:
        return None
    at = (((p + q) / 2) * length[:, None]).sum(axis=0) / length.sum()
    u, v = CUT._basis(n)
    area = abs(float(((p @ u) * (q @ v) - (q @ u) * (p @ v)).sum() / 2))
    extent = float(np.linalg.norm(np.vstack([p, q]) - at, axis=1).max()) * 2
    # A shoulder is thicker than the arm below it, but a plane that has slid into the chest
    # crosses a long stretch of it: far more than a few arm widths.
    if area > 4.0 * np.pi * r * r or extent > 3.0 * 2 * r:
        return None
    if float((at - m) @ a) < joined_at - r:
        return None                                         # not at the shoulder
    again = CUT._place(V, near, s, d, n, at)
    if again is None or not np.array_equal(again[0], place[0]):
        return None                                         # the cut, aimed at `at`, would pick another place
    only = np.zeros(len(F), dtype=bool)
    only[reaching[place[0]]] = True
    hand = m + lowest * a
    if not _frees(F, fs, only, int(np.argmin(np.einsum("ij,ij->i", V - hand, V - hand)))):
        return None
    return {"normal": n, "at": at, "diameter": float(2 * np.sqrt(area / np.pi)),
            "arm": (m, a, r, lowest - pitch, joined_at + r)}


def _on_arm(shape, lo, pitch, arm, cubes):
    """
    The share of `cubes` (flat ids) that lie on the arm's own stretch: within two radii of
    its centre line, from the hand to the shoulder. Asking only which cubes lie beyond the
    plane and join the arm in the grid would take in a leg: the plane runs the model's whole
    height, and a hand hanging by the thigh joins it in the grid.
    """
    m, a, r, start, end = arm
    p = lo + (np.column_stack(np.unravel_index(cubes, shape)) + 0.5) * pitch - m
    along = p @ a
    off = np.linalg.norm(p - along[:, None] * a, axis=1)
    return float(np.mean((along >= start) & (along <= end) & (off <= 2 * r)))


def _frees(F, fs, only, hand):
    """
    Whether cutting faces `only` frees the arm (the corner `hand` on it): its faces on the
    arm's side of the plane are joined to the rest through the cut place only, never
    crossing the plane anywhere else (a hand on a hip). `fs`: each face's corners, -1, 0
    or +1 for their side of the plane. Only the arm's side is looked at, so this costs
    little on a model of a million faces.
    """
    from scipy import sparse
    from scipy.sparse.csgraph import connected_components

    rows = np.flatnonzero((fs > 0).any(axis=1) & ~only)
    sub = F[rows]
    holding = np.flatnonzero((sub == hand).any(axis=1))
    if not len(holding):
        return False                                        # the hand is not on the arm's side
    crossing = (fs[rows] < 0).any(axis=1)                   # crosses the plane somewhere else
    e = np.concatenate([sub[:, [0, 1]], sub[:, [1, 2]], sub[:, [2, 0]]])
    owner = np.tile(np.arange(len(sub)), 3)
    key = np.minimum(e[:, 0], e[:, 1]).astype(np.int64) * (int(F.max()) + 1) + np.maximum(e[:, 0], e[:, 1])
    order = np.argsort(key, kind="stable")
    key, owner = key[order], owner[order]
    same = np.flatnonzero(key[1:] == key[:-1])
    graph = sparse.coo_matrix((np.ones(len(same), dtype=np.int8), (owner[same], owner[same + 1])),
                              shape=(len(sub),) * 2)
    _, piece = connected_components(graph, directed=False)
    arm = piece == piece[holding[0]]
    touches = np.isin(sub[arm].ravel(), F[only].ravel()).any()
    return bool(touches) and not crossing[arm].any()


class _Proof:
    """
    Whether a cut through one place does what it says, asked of the model itself and not of
    the grid: the answer engine/cut.py gives when the cut is made, without making it. The
    grid cannot tell: an arm that touches the waist looks free of it one cube lower, and the
    outline nearest the middle of an arm's slice can be the hip's.

    Called with a plane it gives "" when the cut takes the limb off, or why not: "joined"
    (the limb is joined to the rest somewhere else too, or right there), "body" (what it takes off is the
    body, and the limb's end stays), "overlap" (pieces overlap there), or "misses".
    """

    def __init__(self, vertices, faces, volume):
        """`volume`: the model's, as the grid sees it."""
        from scipy import sparse

        self.V, self.F, self.volume = vertices, faces, volume
        self.size = float(np.ptp(vertices, axis=0).max())
        self.tried = 0
        # Each face linked to its three corners. One row per face, so nothing needs sorting,
        # and a face is taken out of it by pointing its links back at itself.
        f = len(faces)
        count = f + len(vertices)
        kind = np.int32 if 3 * f < 2 ** 31 and count < 2 ** 31 else np.int64
        ends = np.full(count + 1, 3 * f, dtype=kind)
        ends[: f + 1] = np.arange(0, 3 * f + 1, 3)
        self.graph = sparse.csr_matrix((np.ones(3 * f), (faces.ravel() + f).astype(kind), ends), shape=(count,) * 2)
        self.edges = None                                    # made only if a cut seems joined
        self.whole = None
        self.each = None                                     # each face's share of the volume, when wanted

    def __call__(self, normal, at, share, diameter) -> str:
        """`share`: how much of the model the grid saw as this limb, 0 to 1; `diameter`: how wide it is at the cut."""
        from engine import cut as CUT

        self.tried += 1
        if self.tried > MAX_PROOFS:
            return "misses"                                  # not proved, so not offered
        V, F = self.V, self.F
        n, at = CUT._unit(np.round(normal, 6)), np.round(at, 6)     # as the suggestion is given
        d = CUT._distances(V, at, n, self.size)
        s = np.sign(d).astype(np.int8)
        a, b, c = s[F[:, 0]], s[F[:, 1]], s[F[:, 2]]
        # Only faces that reach the plane can be crossed, so only those are handed over.
        near = np.flatnonzero((np.maximum(np.maximum(a, b), c) >= 0) & (np.minimum(np.minimum(a, b), c) <= 0))
        try:
            place = CUT._place(V, F[near], s, d, n, at)
        except CUT.Misses:
            return "misses"
        except CUT.CutError:
            return "overlap"
        if place is None:
            return "misses"
        ring = near[place[0]]
        if self._area(near, place[0], s, d, n, at) > WIDER * np.pi / 4 * diameter ** 2:
            return "joined"                                  # limb and body in one outline: joined right there
        on = place[1] & (s == 0)                             # corners on the cut's own outline: they join nothing
        beside = near[on[F[near]].any(axis=1)]
        if (s[F[beside]] == 0).all(axis=1).any():
            return self._made(n, at, share)                  # flat faces on the plane: the cut decides their side
        piece = self._pieces(ring, beside, on)
        f = len(F)
        corners = np.concatenate([F[ring].ravel(), F[beside].ravel()])
        above = np.unique(piece[f + corners[s[corners] > 0]])
        below = np.unique(piece[f + corners[s[corners] < 0]])
        # Pieces joined at a corner take in all that are joined along an edge, so apart here is
        # apart in the cut. Together here may be at a single corner only, which joins nothing
        # in the cut, so then the edges are asked.
        if len(np.intersect1d(above, below)):
            piece, above, below = self._by_edges(ring, beside, on, s)
            if len(np.intersect1d(above, below)):
                return "joined"
        taken = np.zeros(int(piece.max()) + 1, dtype=bool)
        taken[above] = True
        self._loose(piece[:f], taken, above, below, ring, beside, on, s, d)
        limb = taken[piece[:f]]
        limb[ring] = False
        volume = self._volume(F[limb], at) + self._volume(F[ring], at, d)
        if not self._takes_the_body(volume / self.volume, share):
            return ""
        if self.whole is None:
            # Overlapping pieces are counted twice here and once in the grid: ask against the
            # model measured the same way before a cut is turned down for it.
            self.whole = self._volume(F, at)
        return "body" if self._takes_the_body(volume / (self.whole or self.volume), share) else ""

    def _area(self, near, mine, s, d, n, at) -> float:
        """The area of the cut through the faces `near[mine]`, less any hollow in it."""
        from engine import cut as CUT

        rows, p, q = CUT._segments(self.V, self.F[near], s, d)
        p, q = p[mine[rows]] - at, q[mine[rows]] - at
        return abs(float((np.cross(p, q) @ n).sum())) / 2

    def _loose(self, piece, taken, above, below, ring, beside, on, s, d):
        """
        Pieces the cut does not touch go with the side nearest them, as in the cut: a body
        that is a separate piece can go with the arm. Marks in `taken` those that go with
        the limb. The smallest (eyes, buttons) are left out while all of them together are
        under a fiftieth of the model: they cannot turn a limb into the body.

        The cut's own outline belongs to both sides. A piece nearest to it is as near to one
        side as to the other, and the cut then leaves it below: without the outline here such
        a piece (a whole body, on a figure of separate pieces) went with the limb.
        """
        sides = np.zeros(len(taken), dtype=np.int8)
        sides[below], sides[above] = -1, 1
        side = sides[piece]
        loose = side == 0
        loose[ring] = loose[beside] = False
        rows = np.flatnonzero(loose)
        if len(rows) < 4:
            return
        if self.each is None:
            t = self.V[self.F] - self.V.mean(axis=0)
            self.each = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6
        size = np.abs(np.bincount(piece[rows], weights=self.each[rows], minlength=len(taken)))
        order = np.argsort(size)
        big = np.zeros(len(taken), dtype=bool)
        big[order[np.cumsum(size[order]) > 0.02 * self.volume]] = True
        rows = rows[big[piece[rows]]]
        if not len(rows):
            return
        from scipy.spatial import cKDTree

        trees = []
        own = self.F[ring].ravel()
        outline = self._outline(ring, s, d)
        for way in (1, -1):
            mine = on.copy()                                   # marked, not sorted: there can be millions
            mine[self.F[side == way]] = True
            mine[own[s[own] == way]] = True
            corners = np.concatenate([self.V[mine], outline])
            # Thinned as the cut thins them, past 200,000.
            trees.append(cKDTree(corners[:: len(corners) // 200_000 + 1] if len(corners) > 200_000 else corners))
        rows = rows[np.argsort(piece[rows], kind="stable")]
        for part in np.split(rows, np.flatnonzero(np.diff(piece[rows])) + 1):
            corners = np.unique(self.F[part])
            sample = self.V[corners[:: max(1, len(corners) // 200)]]
            up, down = (tree.query(sample)[0].min() for tree in trees)
            taken[piece[part[0]]] = up < down

    def _outline(self, ring, s, d):
        """The new points the cut puts on the edges of the faces `ring`, in the cut's own order."""
        f = self.F[ring]
        ends = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
        ends = np.sort(ends[s[ends[:, 0]] * s[ends[:, 1]] < 0], axis=1)
        key = np.unique(ends[:, 0] * len(self.V) + ends[:, 1])
        lo, hi = key // len(self.V), key % len(self.V)
        return self.V[lo] + (d[lo] / (d[lo] - d[hi]))[:, None] * (self.V[hi] - self.V[lo])

    def _pieces(self, ring, beside, on):
        """Which piece each face, then each corner, is in once the faces `ring` are cut."""
        from scipy.sparse.csgraph import connected_components

        rows, which = np.nonzero(on[self.F[beside]])
        out = np.concatenate([(ring[:, None] * 3 + np.arange(3)).ravel(), beside[rows] * 3 + which])
        links = self.graph.indices
        links[out] = out // 3
        try:
            return connected_components(self.graph, directed=False)[1]
        finally:
            links[out] = self.F.ravel()[out] + len(self.F)

    def _by_edges(self, ring, beside, on, s):
        """As `_pieces`, joined along shared edges only: (piece of each face, those above the cut, those below)."""
        from scipy import sparse
        from scipy.sparse.csgraph import connected_components

        F, f = self.F, len(self.F)
        if self.edges is None:
            a = np.concatenate([F[:, 0], F[:, 1], F[:, 2]])
            b = np.concatenate([F[:, 1], F[:, 2], F[:, 0]])
            key = np.minimum(a, b) * len(self.V) + np.maximum(a, b)
            order = np.argsort(key, kind="stable")
            same = np.flatnonzero(key[order[1:]] == key[order[:-1]])
            first, second = order[same], order[same + 1]
            self.edges = (first % f, second % f, a[first], b[first])
        one, two, a, b = self.edges
        cut = np.zeros(f, dtype=bool)
        cut[ring] = True
        joins = ~(on[a] & on[b])
        whole = joins & ~cut[one] & ~cut[two]
        graph = sparse.coo_matrix((np.ones(int(whole.sum()), dtype=np.int8), (one[whole], two[whole])), shape=(f, f))
        piece = connected_components(graph, directed=False)[1]
        # The faces along the cut, by the side of it they are on.
        rim = np.flatnonzero(joins & (cut[one] != cut[two]))
        side = s[a[rim]] + s[b[rim]]
        outer = np.where(cut[one[rim]], two[rim], one[rim])
        beside = beside[~cut[beside]]
        lean = s[F[beside]].sum(axis=1)
        above, below = (np.unique(piece[np.concatenate([outer[side * way > 0], beside[lean * way > 0]])])
                        for way in (1, -1))
        return piece, above, below

    def _volume(self, faces, at, d=None) -> float:
        """
        The volume between `faces` and `at`, a point on the cut, so the cut's own flat face
        adds nothing. With `d` (each corner's distance from the cut) only the part of each
        face above it.
        """
        t = self.V[faces] - at
        each = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6
        if d is not None:
            h = d[faces]
            up, down = (h > 0).sum(axis=1), (h < 0).sum(axis=1)
            flip = np.where(up == 1, 1.0, -1.0)              # the corner alone on its side, made positive
            h = h * flip[:, None]
            k, row = np.argmax(h, axis=1), np.arange(len(h))
            lone, b, c = h[row, k], h[row, (k + 1) % 3], h[row, (k + 2) % 3]
            with np.errstate(divide="ignore", invalid="ignore"):
                tip = lone * lone / ((lone - b) * (lone - c))
            each = each * np.where(down == 0, 1.0, np.where(up == 0, 0.0, np.where(up == 1, tip, 1.0 - tip)))
        return float(each.sum())

    @staticmethod
    def _takes_the_body(taken, share) -> bool:
        """
        Whether a cut that takes `taken` of the model, for a limb the grid saw as `share` of
        it, has the body on the limb's side: less than half is left of what the grid saw
        outside the limb. A cut that works leaves nearly all of it, even on a figure with a
        big head or an arm holding something bigger than itself.
        """
        return 1.0 - taken < 0.5 * (1.0 - share)

    def _made(self, n, at, share) -> str:
        """The same, by making the cut."""
        from engine import cut as CUT

        try:
            out = CUT.cut(self.V, self.F, at, n, near=at)
        except CUT.StillJoined:
            return "joined"
        except (CUT.Misses, CUT.OpenAtCut):
            return "misses"
        except CUT.CutError:
            return "overlap"
        t = out["vertices"][out["faces"]] - at
        each = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2]))
        return "body" if self._takes_the_body(each[out["part"] == 1].sum() / (each.sum() or 1.0), share) else ""


def _same_limb(a, b) -> bool:
    """Whether two finds are one limb: they share a good part of the smaller one's cubes."""
    return len(np.intersect1d(a["cubes"], b["cubes"])) > 0.3 * min(len(a["cubes"]), len(b["cubes"]))


def _lower(find, proof, total):
    """
    A cut lower down the same limb that works, as near the body as one can be, for a limb
    joined to the body further down as well (a strut or a lace from arm to waist, too thin
    to end the limb in the grid); or None. Where a cut frees the limb's end, so does every
    cut nearer that end: the lowest is tried first, and if it fails no other can work.
    """
    areas, lowest = find["areas"], find["lowest_pick"]
    if lowest is None or lowest >= find["pick"]:
        return None

    def works(pick):
        cut = find["cut_at"](pick)
        return None if proof(cut["normal"], cut["at"], len(cut["cubes"]) / total, cut["diameter"]) else cut

    best = works(lowest)
    if best is None:
        return None
    lo, hi = lowest, find["pick"]
    for _ in range(LOWER_TRIES):
        if hi - lo < 2:
            break
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if works(mid) is not None else (lo, mid)
    # The narrowest place just below that, nearest the body, as for any other limb.
    window = max(2, int(round(2 * np.sqrt(areas.mean() / np.pi))))
    picks = np.arange(max(lowest, lo - window), lo + 1)
    picks = picks[areas[picks] >= 7]
    if len(picks):
        best = works(int(picks[areas[picks] <= areas[picks].min() * 1.05].max())) or best
    return best


def suggest(vertices, faces) -> dict:
    """
    Planes that cut a figure into its body, head, arms and legs. Returns {"cuts":
    [{"kind" ("Head", "Arm", "Leg" or "Part"), "side", "name", "normal" (unit, pointing
    out toward the limb), "at" (the middle of the limb where the plane cuts it), "diameter"
    (about, model units), "joint" (the suggested join)}], "parts", "note"}.
    """
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    if not len(faces):
        raise SplitError("There is no model to split. Open a figure first.")
    inside, lo, pitch, mesh = _grid(vertices, faces)
    total = int(inside.sum())
    if total < 50:
        raise SplitError("This model is too thin or too open to tell its parts apart. Run Repair first, "
                         "then try again, or cut it by hand on the Cut card.")
    least = max(8, int(MIN_SHARE * total))
    floor = float(vertices[:, 2].min())
    shape = np.array(inside.shape)
    # Each find: normal, at, cubes (flat ids), diameter and lowest (z); and for a limb, how to
    # cut it at another of its slices (see _lower).
    found, heads = [], []
    for axis in (2, 0, 1):
        labels, counts = _slices(inside, axis)
        for flip in (False, True):
            lab = labels[::-1] if flip else labels
            cnt = counts[::-1] if flip else counts
            n = len(cnt)
            # The limb lies on the side the sweep came from: the normal points back that way.
            normal = np.zeros(3)
            normal[axis] = 1.0 if flip else -1.0
            for chain, _ in _branches(lab, cnt):
                areas = np.array([_area(lab, node) for node in chain], dtype=np.float64)
                volume = areas.sum()
                if volume < least:
                    continue
                across = 2 * np.sqrt(areas.mean() / np.pi)          # in cubes
                if len(chain) < 1.5 * across:
                    continue                                # a stub, not a limb
                # Cut a little short of the join, where the limb is narrowest near it.
                window = max(2, int(round(across)))
                last = len(chain) - 2
                first = max(0, last - window)
                pick = first + int(np.argmin(areas[first:last + 1]))
                ties = np.flatnonzero(areas[first:last + 1] <= areas[pick] * 1.05) + first
                pick = int(ties.max())                     # the narrow place nearest the body
                if areas[pick] < 7:
                    continue                                # under 3 cubes across: too thin to tell

                def cut_at(pick, chain=chain, areas=areas, lab=lab, axis=axis, flip=flip, n=n, normal=normal):
                    """This limb cut at slice `pick` of its chain."""
                    cubes = _cubes(lab, chain[:pick + 1], axis, flip)
                    k, l = chain[pick]
                    point = np.insert(np.argwhere(lab[k] == l).mean(axis=0), axis,
                                      (n - 1 - k) if flip else k).astype(np.float64)
                    # The plane goes on the body side of that slice, between it and the next.
                    point[axis] += 0.5 if flip else -0.5
                    return {"normal": normal, "at": lo + (point + 0.5) * pitch,
                            "cubes": np.ravel_multi_index(cubes.T, tuple(shape)),
                            "diameter": float(2 * np.sqrt(areas[pick] / np.pi) * pitch),
                            "lowest": float(lo[2] + (cubes[:, 2].min() + 0.5) * pitch)}

                # The lowest slice that still takes off a limb and not a stub, by the rules above.
                enough = np.flatnonzero((np.cumsum(areas) >= least) & (areas >= 7)
                                        & (np.arange(1, len(chain) + 1) >= 1.5 * across))
                found.append({**cut_at(pick), "cut_at": cut_at, "pick": pick, "areas": areas,
                              "lowest_pick": int(enough[0]) if len(enough) else None})
        if axis == 2:
            lab, n = labels[::-1], len(counts)
            for head, (k, l) in _neck(lab, counts[::-1]):
                cubes = _cubes(lab, head + [(k, l)], 2, True)
                centre2 = np.argwhere(lab[k] == l).mean(axis=0)
                point = np.array([centre2[0], centre2[1], n - 1 - k - 0.5])
                area = (lab[k] == l).sum()
                heads.append({"kind": "Head", "side": "", "normal": np.array([0.0, 0.0, 1.0]),
                              "at": lo + (point + 0.5) * pitch,
                              "cubes": np.ravel_multi_index(cubes.T, tuple(shape)),
                              "diameter": float(2 * np.sqrt(area / np.pi) * pitch),
                              "lowest": float(lo[2] + (cubes[:, 2].min() + 0.5) * pitch)})

    proof = _Proof(vertices, faces, total * pitch ** 3)

    def why_not(find):
        return proof(find["normal"], find["at"], len(find["cubes"]) / total, find["diameter"])

    # The head: the biggest neck find that is not the body. (On a figure with its arms straight
    # out, standing on a base, an ankle passes for a neck, and all above it is "the head".) A
    # head whose cut fails for another reason is still the head: the next find would be a raised
    # hand, cut at the wrist.
    head = None
    for f in heads:
        f["why"] = why_not(f)
        if f["why"]:                                     # a slice lower, where pieces of the neck may not overlap
            below = {**f, "at": f["at"] - [0, 0, pitch]}
            if not why_not(below):
                f = {**below, "why": ""}
        if not f["why"] or (f["why"] != "body" and len(f["cubes"]) < 0.5 * total):
            head = f
            break

    # The same limb found sweeping two ways: the bigger find goes first (cut nearer the body).
    # The head comes before them: a limb find over it would cut it at the shoulders.
    found.sort(key=lambda f: -len(f["cubes"]))
    kept = [head] if head else []
    for f in found:
        if not any(_same_limb(f, g) for g in kept):
            kept.append(f)
    kept = kept[:MAX_CUTS]

    # What is left is the body, to tell the sides and an arm from a lower part by. Whether the
    # cuts work does not matter for this, so it is worked out from all of them.
    taken = np.zeros(inside.size, dtype=bool)
    for f in kept:
        taken[f["cubes"]] = True
    body_idx = np.argwhere(inside & ~taken.reshape(inside.shape))
    if not len(body_idx):
        body_idx = np.argwhere(inside)
    body_centre = lo + (body_idx.mean(axis=0) + 0.5) * pitch
    body_lo = lo + (body_idx.min(axis=0) + 0.5) * pitch
    body_hi = lo + (body_idx.max(axis=0) + 0.5) * pitch
    height = max(float(body_hi[2] - body_lo[2]), pitch)
    tall = float(vertices[:, 2].max()) - floor
    lost = head if head and head["why"] else None       # seen at the neck, but its cut does not work

    def named(f):
        """The find with the kind of limb it is, and its side as seen from the front."""
        if lost and f["normal"][2] > 0.7 and _same_limb(f, lost):
            return {**f, "kind": "Head", "side": ""}    # the head, cut clear of where the neck's cut fails
        if f["normal"][2] < -0.7 and f["lowest"] <= floor + 0.12 * tall:
            kind = "Leg"                                # reaches the floor
        elif f["at"][2] > body_lo[2] + 0.2 * height:
            kind = "Arm"                                # out to the side, hanging, or raised
        else:
            kind = "Part"
        return {**f, "kind": kind, "side": "left" if f["at"][0] < body_centre[0] else "right"}

    # Each cut is proved before it rules out the other finds of the same limb: one that does
    # not work must not push out one that does.
    rows, failed, arms = [], [], []
    if head:
        (failed if head["why"] else rows).append(head)
    model = (vertices, faces)
    for f in found:
        if len(rows) == MAX_CUTS:
            break
        if any(_same_limb(f, g) for g in rows):
            continue
        f = named(f)
        # An arm taken off whole at the shoulder (below) leaves nothing else on it to cut. The
        # grid can see one arm as two, either side of where it touches the body, and a cut
        # through one place skips parts already cut off: the second would land on whatever
        # else the plane crosses, the body. An arm or a part that lies mostly along it goes.
        if f["kind"] in ("Arm", "Part") and any(_on_arm(shape, lo, pitch, arm, f["cubes"]) >= 0.5 for arm in arms):
            continue
        # A hanging arm: the level cut goes where the grid first sees it join the body, which
        # can be the chest, well below the shoulder. A slanted plane in the gap beside the
        # body takes it off at the shoulder, when one fits.
        if f["kind"] == "Arm" and f["normal"][2] <= -0.99:
            slant = _slanted(mesh, model, f["cubes"], shape, lo, pitch, body_centre, f["at"])
            if slant is not None:
                arm = slant.pop("arm")
                arms.append(arm)
                rows = [g for g in rows if g["kind"] not in ("Arm", "Part")
                        or _on_arm(shape, lo, pitch, arm, g["cubes"]) < 0.5]
                rows.append({**f, **slant})
                continue
        f["why"] = why_not(f)
        if f["why"] == "joined":
            lower = _lower(f, proof, total)
            if lower is not None:
                f.update(lower, why="")
        (failed if f["why"] else rows).append(f)

    out = []
    for row in rows:
        kind, side = row["kind"], row["side"]
        out.append({"kind": kind, "side": side, "normal": [round(float(v), 6) for v in row["normal"]],
                    "at": [round(float(v), 6) for v in row["at"]], "diameter": round(row["diameter"], 4),
                    "joint": "pin" if kind == "Leg" else "ball",
                    "name": kind + (f" ({side})" if side else "")})
    order = ("Head", "Arm", "Leg", "Part")
    out.sort(key=lambda c: (order.index(c["kind"]), c["side"]))
    seen = {}
    for c in out:                                       # two of one name: numbered, so each can be named
        seen[c["name"]] = seen.get(c["name"], 0) + 1
    again = {}
    for c in out:
        if seen[c["name"]] > 1:
            again[c["name"]] = again.get(c["name"], 0) + 1
            c["name"] = f"{c['name']} {again[c['name']]}"
    left = _left_on(failed, rows, total)
    limbs = {f["kind"] for f in rows + failed if f.get("why") != "body"}
    if not out and left:
        note = ""
    elif not out:
        note = ("No head, arms or legs were found to cut off: the figure may be one solid shape, or its limbs may "
                "touch its body. Try Suggest cuts under Draw cuts, which looks for narrow places on any shape. Or cut it by "
                "hand on the Cut card.")
    elif not limbs & {"Head", "Leg"}:
        note = ("No head or legs were found, so the figure may be lying down. Stand it upright first (Stand for "
                "printing), then find the parts again.")
    else:
        note = ""
    return {"cuts": out, "parts": len(out) + 1, "note": " ".join(filter(None, (left, note)))}


def _left_on(failed, rows, total) -> str:
    """
    Which limbs were seen but have no cut that works, and what to do about each, or "". A
    limb with a cut somewhere else on it is not left on, a find that is much of the figure
    is no limb, and a "part" has no name a person could find it by.
    """
    have = {(row["kind"], row["side"]) for row in rows}
    groups = {"arm": [], "leg": [], "overlap": []}
    for f in failed:
        limb = (f["kind"], f["side"])
        if f["why"] not in ("joined", "overlap") or f["kind"] == "Part" or limb in have or len(f["cubes"]) >= 0.3 * total:
            continue
        have.add(limb)
        group = "overlap" if f["why"] == "overlap" else "leg" if f["kind"] == "Leg" else "arm"
        groups[group].append(" ".join(filter(None, (f["side"], f["kind"].lower()))))
    said = []
    for group, names in groups.items():
        if not names:
            continue
        names.sort()
        many = len(names) > 1
        listed = " and the ".join(filter(None, (", the ".join(names[:-1]), names[-1])))
        who = "The " + listed + (" are" if many else " is") + " left on: "
        it = "each one" if many else "it"
        if group == "overlap":
            said.append(f"{who}separate pieces of the model overlap where the cut would go. Join the pieces into one "
                        "first (Weld pieces, or Make printable), then find the parts again.")
        elif group == "leg":
            said.append(f"{who}{it} is joined to the figure in more than one place, so one cut cannot take it off. If "
                        "the figure stands on a base, cut the base off first (Cut into parts on the Cut card), then "
                        "find the parts again.")
        else:
            such = "long hair resting on the shoulders" if names == ["head"] else "a hand resting on a hip"
            said.append(f"{who}{it} is joined to the figure in more than one place ({such}, say), so "
                        f"one cut cannot take it off. Cut {it} off by hand with Draw cuts on the Cut card: draw a cut "
                        "at every place where it is joined.")
    return " ".join(said)
