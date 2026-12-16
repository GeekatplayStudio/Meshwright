"""
A cut drawn as a loop of points round a limb (docs/design/PART_CUTTING.md, stage 3): the points brought
onto the full model, and what only a curved cut needs to know about the model round it: whether the two
parts can be pulled apart. The face itself is engine/curved_face.py; the cut is engine/drawn_cut.py.
"""
from __future__ import annotations

import numpy as np

from engine import curved_face as FACE

OFF_MODEL = 0.05                 # a point further from the model than this share of its size was not clicked on it
WAY_MM = 0.15                    # the least between the lines looked along for something in the way
NARROW_MM = 0.3                  # a strip this narrow (half its width) gives; a wider one holds


# ------------------------------------------------------------------ the points
def settled(V, F, points, size: float) -> np.ndarray:
    """
    Each point moved to the nearest place on the model's surface. The window draws a large model in reduced
    detail, so what was clicked lies a little off the real one. A point already on it stays exactly as it is.
    """
    from trimesh.triangles import closest_point

    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    out, todo = points.copy(), np.arange(len(points))
    for reach in (0.004 * size, 0.015 * size, OFF_MODEL * size):      # most are near, and few faces are then looked at
        if not len(todo):
            break
        low, high = points[todo].min(axis=0) - reach, points[todo].max(axis=0) + reach
        side = np.zeros(len(V), dtype=np.uint8)
        for axis in range(3):
            side |= ((V[:, axis] < low[axis]) * (1 << 2 * axis)).astype(np.uint8)
            side |= ((V[:, axis] > high[axis]) * (2 << 2 * axis)).astype(np.uint8)
        rows = np.flatnonzero((side[F[:, 0]] & side[F[:, 1]] & side[F[:, 2]]) == 0)
        tri = V[F[rows]]
        lows, highs = tri.min(axis=1), tri.max(axis=1)
        left = []
        for i in todo.tolist():
            p = points[i]
            near = np.flatnonzero(((lows <= p + reach) & (highs >= p - reach)).all(axis=1))
            if len(near):
                at = closest_point(tri[near], np.broadcast_to(p, (len(near), 3)))
                far = np.linalg.norm(at - p, axis=1)
                k = int(np.argmin(far))
                if far[k] <= reach:                      # anything nearer would have been in the box too
                    if far[k] > 1e-7 * size:
                        out[i] = at[k]
                    continue
            left.append(i)
        todo = np.array(left, dtype=np.int64)
    if len(todo):
        raise FACE.LoopError(f"Point {todo[0] + 1} of this loop is not on the model. Click on the model itself.",
                             "loop_points")
    return out


# ------------------------------------------------------------------ pulling the parts apart
def _columns(tri, low, step):
    """
    Where lines along the pull direction meet triangles: (which line, how high). `tri`: (n, 3, 3), flat view and
    height; the lines stand `step` apart from `low`.
    """
    lo = np.ceil((tri[:, :, :2].min(axis=1) - low) / step).astype(np.int64)
    hi = np.floor((tri[:, :, :2].max(axis=1) - low) / step).astype(np.int64)
    many = np.maximum(hi - lo + 1, 0)
    total = many[:, 0] * many[:, 1]
    lines, heights = [], []
    rows = np.flatnonzero(total)
    for start in _in_lots(total[rows], 4_000_000):
        mine = rows[start]
        n = total[mine]
        of = np.repeat(np.arange(len(mine)), n)
        k = np.arange(len(of)) - np.repeat(np.cumsum(n) - n, n)
        i, j = lo[mine][of, 0] + k // many[mine][of, 1], lo[mine][of, 1] + k % many[mine][of, 1]
        t = tri[mine]
        a, e1, e2 = t[:, 0], t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
        det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
        x, y = low[0] + i * step - a[of, 0], low[1] + j * step - a[of, 1]
        s = (x * e2[of, 1] - y * e2[of, 0]) / det[of]
        r = (e1[of, 0] * y - e1[of, 1] * x) / det[of]
        on = (s >= 0) & (r >= 0) & (s + r <= 1)
        lines.append(np.column_stack([i[on], j[on]]))
        heights.append((a[of, 2] + s * e1[of, 2] + r * e2[of, 2])[on])
    if not lines:
        return np.zeros((0, 2), dtype=np.int64), np.zeros(0)
    return np.vstack(lines), np.concatenate(heights)


def _in_lots(sizes, most):
    """Slices of things of these sizes, each no more than `most` together."""
    ends = np.cumsum(sizes)
    start = 0
    while start < len(sizes):
        stop = max(start + 1, int(np.searchsorted(ends, (ends[start - 1] if start else 0) + most, side="right")))
        yield slice(start, stop)
        start = stop


def in_the_way(upper, lower, travel: float) -> float:
    """
    Whether pulling `upper` straight up by `travel` (mm) runs it into `lower`: half the width of the widest place
    that does, 0 where nothing does. Both: triangles, flat view and height over the cut's base.

    The first thing to touch is always a top side of what moves and an underside of what stays, one over the
    other. So both are looked for along lines, and only the two nearest on each line matter.
    """
    def facing(t, up):
        e1, e2 = t[:, 1, :2] - t[:, 0, :2], t[:, 2, :2] - t[:, 0, :2]
        area = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
        long = np.maximum((e1 * e1).sum(axis=1), (e2 * e2).sum(axis=1))
        return t[(area if up else -area) > 1e-12 * long]

    top, under = facing(upper, True), facing(lower, False)
    for _ in range(2):                                   # only where the two can be over one another
        if not len(top) or not len(under):
            return 0.0
        low = np.maximum(top.min(axis=(0, 1)), under.min(axis=(0, 1)) - [0, 0, travel])
        high = np.minimum(top.max(axis=(0, 1)), under.max(axis=(0, 1)))
        if (low > high).any():
            return 0.0
        top = top[((top.max(axis=1) >= low) & (top.min(axis=1) <= high)).all(axis=1)]
        lift = [0, 0, travel]
        under = under[((under.max(axis=1) >= low) & (under.min(axis=1) <= high + lift)).all(axis=1)]
    if not len(top) or not len(under):
        return 0.0
    step = max(WAY_MM, float((high - low)[:2].max()) / 500)
    low = low[:2] - 0.5 * step
    a, za = _columns(top, low, step)
    b, zb = _columns(under, low, step)
    if not len(a) or not len(b):
        return 0.0
    ij = np.vstack([a, b])
    first = ij.min(axis=0)
    shape = ij.max(axis=0) - first + 1
    line = (ij[:, 0] - first[0]) * shape[1] + ij[:, 1] - first[1]
    z, stays = np.concatenate([za, zb]), np.r_[np.zeros(len(za), bool), np.ones(len(zb), bool)]
    order = np.lexsort((z, line))
    line, z, stays = line[order], z[order], stays[order]
    last = np.maximum.accumulate(np.where(~stays, np.arange(len(line)), -1))
    hit = stays & (last >= 0)
    hit[hit] = line[last[hit]] == line[hit]
    hit[hit] = z[hit] - z[last[hit]] <= travel
    if not hit.any():
        return 0.0
    from scipy import ndimage

    blocked = np.zeros(shape + 2, dtype=bool)
    blocked.ravel()[(line[hit] // shape[1] + 1) * (shape[1] + 2) + line[hit] % shape[1] + 1] = True
    return float(ndimage.distance_transform_edt(blocked).max()) * step
