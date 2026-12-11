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

Nothing here changes the model: it only suggests planes, each with a point on the limb,
for engine/cut.py to cut that limb only (the plane may pass through other parts of the
model too, such as a hand hanging beside the hip).
"""
from __future__ import annotations

import numpy as np

GRID = 112                    # cubes along the model's longest side
MIN_SHARE = 0.004             # a limb is at least this share of the model's volume
MAX_CUTS = 12
HEAD_REACH = 0.45            # the neck is within this share of the figure's height from the top
STUB_SLICES = 4               # pieces this few slices long that meet (fingers) start a limb


class SplitError(ValueError):
    """Why a figure cannot be split, said so a person can act on it."""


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
    # Crossings closer than a hundredth of a cube are one crossing (an edge hit twice).
    keep = np.ones(len(z), dtype=bool)
    keep[1:] = ~((ray[1:] == ray[:-1]) & (np.diff(z) < pitch * 0.01))
    ray, z, tri = ray[keep], z[keep], tri[keep]
    step = np.where(mesh.face_normals[tri, 2] < 0, 1, -1)       # facing down: going in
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
    return _fill(mesh, lo, pitch, shape), lo, pitch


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
    one above (a head) and a wider one below (the shoulders). (nodes above it, the
    neck's node) or None.
    """
    succ = {}
    for k in range(1, len(counts)):
        for a, b in _links(labels, k).tolist():
            succ.setdefault((k - 1, a), []).append((k, b))
    occupied = [k for k, c in enumerate(counts) if c]
    if not occupied:
        return None
    # The neck is high on the figure: the first narrowing from the top, in its upper part
    # (lower down, following the biggest piece reaches a leg, and an ankle is narrow too).
    reach = max(6, int(HEAD_REACH * len(occupied)))
    has_pred = {node for nodes in succ.values() for node in nodes}
    # Each piece that begins high up could be the head; raised hands begin above it.
    starts = [(k, l) for k in occupied[:reach] for l in range(1, counts[k] + 1) if (k, l) not in has_pred]
    best = None
    for start in starts:
        found = _neck_from(labels, succ, start, occupied[0] + reach)
        if found is not None and (best is None or found[0] > best[0]):
            best = found                                # a head is bigger than a hand
    return None if best is None else best[1]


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
    # The narrowest stretch can be several slices long: cut at its lower end, on the body side.
    while best + 1 < len(areas) - 1 and areas[best + 1] <= areas[best] * 1.08:
        best += 1
    return float(areas[:best].sum()), (chain[:best], chain[best])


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
    inside, lo, pitch = _grid(vertices, faces)
    total = int(inside.sum())
    if total < 50:
        raise SplitError("This model is too thin or too open to tell its parts apart. Run Repair first, "
                         "then try again, or cut it by hand on the Cut card.")
    least = max(8, int(MIN_SHARE * total))
    floor = float(vertices[:, 2].min())
    shape = np.array(inside.shape)
    found = []                  # (kind hint, normal, at, cubes (flat ids), diameter, lowest z)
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
                cubes = _cubes(lab, chain[:pick + 1], axis, flip)
                k, l = chain[pick]
                point = np.insert(np.argwhere(lab[k] == l).mean(axis=0), axis,
                                  (n - 1 - k) if flip else k).astype(np.float64)
                # The plane goes on the body side of that slice, between it and the next.
                point[axis] += 0.5 if flip else -0.5
                at = lo + (point + 0.5) * pitch
                flat = np.ravel_multi_index(cubes.T, tuple(shape))
                found.append(("limb", normal.copy(), at,
                              flat, float(2 * np.sqrt(areas[pick] / np.pi) * pitch),
                              float(lo[2] + (cubes[:, 2].min() + 0.5) * pitch)))
        if axis == 2:
            neck = _neck(labels[::-1], counts[::-1])
            if neck is not None:
                head, (k, l) = neck
                lab = labels[::-1]
                n = len(counts)
                cubes = _cubes(lab, head + [(k, l)], 2, True)
                centre2 = np.argwhere(lab[k] == l).mean(axis=0)
                point = np.array([centre2[0], centre2[1], n - 1 - k - 0.5])
                at = lo + (point + 0.5) * pitch
                area = (lab[k] == l).sum()
                found.append(("head", np.array([0.0, 0.0, 1.0]), at,
                              np.ravel_multi_index(cubes.T, tuple(shape)), float(2 * np.sqrt(area / np.pi) * pitch),
                              float(lo[2] + (cubes[:, 2].min() + 0.5) * pitch)))

    # The same limb found sweeping two ways: keep the bigger find (cut nearer the body).
    # The head found at the neck comes first: a limb find over it would cut it at the shoulders.
    found.sort(key=lambda f: (f[0] != "head", -len(f[3])))
    kept = []
    for f in found:
        if any(len(np.intersect1d(f[3], g[3], assume_unique=False)) > 0.3 * min(len(f[3]), len(g[3]))
               for g in kept):
            continue
        kept.append(f)
    kept = kept[:MAX_CUTS]

    taken = np.zeros(inside.size, dtype=bool)
    for f in kept:
        taken[f[3]] = True
    body_idx = np.argwhere(inside & ~taken.reshape(inside.shape))
    if not len(body_idx):
        body_idx = np.argwhere(inside)
    body_centre = lo + (body_idx.mean(axis=0) + 0.5) * pitch
    body_lo = lo + (body_idx.min(axis=0) + 0.5) * pitch
    body_hi = lo + (body_idx.max(axis=0) + 0.5) * pitch
    height = max(float(body_hi[2] - body_lo[2]), pitch)
    out = []
    tall = float(vertices[:, 2].max()) - floor
    for hint, normal, at, cubes, diameter, lowest in kept:
        up = normal[2]
        if hint == "head":
            kind = "Head"
        elif up < -0.7 and lowest <= floor + 0.12 * tall:
            kind = "Leg"                                # reaches the floor
        elif at[2] > body_lo[2] + 0.2 * height:
            kind = "Arm"                                # out to the side, hanging, or raised
        else:
            kind = "Part"
        side = "" if kind == "Head" else ("left" if at[0] < body_centre[0] else "right")
        out.append({"kind": kind, "side": side, "normal": [round(float(v), 6) for v in normal],
                    "at": [round(float(v), 6) for v in at], "diameter": round(diameter, 4),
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
    if not out:
        note = ("No head, arms or legs were found to cut off: the figure may be one solid shape, or its limbs may "
                "touch its body. Cut it by hand on the Cut card.")
    elif not any(c["kind"] in ("Head", "Leg") for c in out):
        note = ("No head or legs were found, so the figure may be lying down. Stand it upright first (Stand for "
                "printing), then find the parts again.")
    else:
        note = ""
    return {"cuts": out, "parts": len(out) + 1, "note": note}
