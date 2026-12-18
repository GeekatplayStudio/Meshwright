"""
The curved cut at a place Suggest cuts found (engine/cut_places.py), for where one flat cut is not the
narrowest way through: a chin over the neck, an arm that meets the shoulder at a slant, a waist
under a jacket's hem. docs/design/PART_CUTTING.md, stage 4.

How:
1. Round the flat cut, in a slab as thick as the limb is wide, the cubes of the grid may go to
   either part. Everywhere else, and wherever the slab meets the rest of the model, they stay on
   the side the flat cut gave them.
2. The two parts are then parted where that costs least: the smallest surface between them (a
   minimum cut of the cubes, each pair of 26 neighbours weighted so that a surface costs its area
   whichever way it faces). The flat cut is one of the ways, so this is never larger.
3. Where that surface meets the outside of the model is the loop a curved cut goes through: the
   same as a loop drawn by hand, worked out on the model itself by engine/curved_face.py.

Only a surface with one edge is a loop. Two (a neck and a lock of hair beside it) is two cuts, and
is left to the flat ones. Nothing here is cut: the planner settles whether a cut works.
"""
from __future__ import annotations

import itertools

import numpy as np

from engine.curved_face import LoopError  # noqa: F401  (what settling a loop on the model raises)

# Each pair of neighbours costs this, by how many of the three directions it steps in: fitted so that a flat surface
# of any slant costs its area, to within 8%.
_STEPS = [np.array(d) for d in itertools.product((-1, 0, 1), repeat=3) if d > (0, 0, 0)]
_COST = {1: 0.18443, 2: 0.10666, 3: 0.07806}
SCALE = 1000                     # the costs as whole numbers, as the flow needs
STRAY = 0.05                     # a surface costs this much more at the slab's faces than at the flat cut: of two as small,
#                                  the one nearer the flat cut
THIN = 12                        # cubes across: fewer is a thread (cut_places.THIN)
MOVED = 0.3                      # of the part, at most this share goes to the other side: it is the same place
BETTER = 0.7                     # a curved cut this much smaller than the flat one is suggested in its place
SLAB = (3, 12)                   # cubes either side of the flat cut the curve may go, at least and at most
POINTS = (12, 40)                # points in the loop


class Bent:
    """
    The curved cut at a place: `loop` (points round it, in cubes from the grid's corner), `area` (the cubes across it),
    `flat` (across the flat cut there, measured the same way), `part`.
    """

    def __init__(self, loop, area, flat, part):
        self.loop, self.area, self.flat, self.part = loop, float(area), float(flat), part


def smallest(inside, ids, place) -> Bent | None:
    """
    The curved cut at `place` (a cut_places.Place through `inside`, whose cubes are `ids`), or None where it has
    no single loop, would be a thread, or takes off something else.
    """
    from scipy import ndimage, sparse
    from scipy.sparse.csgraph import breadth_first_order, maximum_flow

    x = ids + 0.5 - place.at
    d = x @ place.n
    across = np.linalg.norm(x - np.outer(d, place.n), axis=1)
    # How wide the limb is where the flat cut goes through it: the finder counts only what two slices have in common,
    # which is far less where the narrow place leans or bends.
    # The limb's own piece of the slice two cubes thick round the flat cut, whatever its slant: not what lies beside it.
    near = np.abs(d) < 1
    grid = np.zeros(inside.shape, dtype=bool)
    grid[tuple(ids[near].T)] = True
    labels, _ = ndimage.label(grid, np.ones((3, 3, 3), dtype=bool))
    mine = labels[tuple(ids.T)]
    near &= mine == mine[np.flatnonzero(near)[np.argmin(np.linalg.norm(x[near], axis=1))]] if near.any() else near
    r = max(place.radius, float(np.sqrt(near.sum() / 2 / np.pi)))
    slab = int(np.clip(round(r), *SLAB))
    box = np.flatnonzero((np.abs(d) <= slab + 1) & (across <= max(2.5 * r, r + 8)))
    if not len(box):
        return None
    cells = ids[box]
    where = np.full(inside.shape, -1, dtype=np.int64)
    where[tuple(cells.T)] = np.arange(len(box))
    rest = inside.copy()
    rest[tuple(cells.T)] = False
    # Held on their side: past the slab, and wherever the rest of the model comes up to it.
    held = (np.abs(d[box]) > slab) | ndimage.binary_dilation(rest, np.ones((3, 3, 3), dtype=bool))[tuple(cells.T)]
    part = place.part[box]
    if not (held & part).any() or not (held & ~part).any():
        return None
    rows, cols, cost, sizes = [], [], [], []
    off = np.abs(d[box]) / slab
    for step in _STEPS:
        q = cells + step
        ok = ((q >= 0) & (q < inside.shape)).all(axis=1)
        to = np.full(len(box), -1, dtype=np.int64)
        to[ok] = where[tuple(q[ok].T)]
        a = np.flatnonzero(to >= 0)
        size = _COST[int(np.abs(step).sum())]
        w = np.round(size * SCALE * (1 + STRAY * (off[a] + off[to[a]]) / 2)).astype(np.int64)
        rows += [a, to[a]]
        cols += [to[a], a]
        cost += [w, w]
        sizes += [np.full(len(a), size)] * 2
    pairs = sum(len(r) for r in rows)
    n = len(box)
    source, sink = n, n + 1
    one, two = np.flatnonzero(held & part), np.flatnonzero(held & ~part)
    rows += [np.full(len(one), source), two]
    cols += [one, np.full(len(two), sink)]
    cost += [np.full(len(one) + len(two), 2 ** 30)]
    graph = sparse.csr_matrix((np.concatenate(cost).astype(np.int32), (np.concatenate(rows), np.concatenate(cols))),
                              shape=(n + 2, n + 2))
    flow = maximum_flow(graph, source, sink)
    left = graph - flow.flow
    left.data[left.data < 0] = 0
    left.eliminate_zeros()
    mine = np.zeros(n + 2, dtype=bool)
    mine[breadth_first_order(left, source, directed=True, return_predecessors=False)] = True
    a, b = np.concatenate(rows)[:pairs], np.concatenate(cols)[:pairs]
    sizes = np.concatenate(sizes)
    # The flat cut is the part's cubes past the plane, not the part itself, which follows the pieces of the finder's
    # slices and may bend already. (The finder's own count of a place, what two slices have in common, reads far low
    # where the place leans: on real heads a quarter of the cut as made.)
    plane = part & (d[box] > 0)
    area = _cubes(float(sizes[mine[a] & ~mine[b]].sum()))
    flat = _cubes(float(sizes[plane[a] & ~plane[b]].sum()))
    if area < THIN:
        return None
    new = place.part.copy()
    new[box] = mine[:n]
    if (new != place.part).sum() > MOVED * place.part.sum():
        return None
    loop = _loop(inside, new, cells, place)
    return None if loop is None else Bent(loop, min(area, flat), flat, new)


def _cubes(cost: float) -> float:
    """
    How many cubes across a cut that costs `cost` is. A surface costs 0.923 a cube, less 0.27 for each cube along its
    edge, where pairs reach outside the model: 0.68 a cube across a disc of 16 cubes, 0.89 across one of 716.
    """
    side = (0.957 + np.sqrt(0.916 + 3.692 * max(cost, 0.0))) / 1.846
    return float(side * side)


def _loop(inside, part, cells, place) -> np.ndarray | None:
    """
    Where the surface between the two sides meets the outside of the model, as points in order round it, or None
    where that is not one loop. Only the slab is looked at: elsewhere the sides are the flat cut's.
    """
    from scipy import ndimage

    side = np.zeros(inside.shape, dtype=np.int8)         # 0 outside, 1 the part, 2 the rest
    ids = np.argwhere(inside)
    side[tuple(ids.T)] = np.where(part, 1, 2)
    open_ = ndimage.binary_dilation(~inside)            # cubes with a face on the outside
    edge = []
    for axis in range(3):
        step = np.eye(3, dtype=np.int64)[axis]
        q = cells + step
        ok = (q < inside.shape).all(axis=1)
        a, b = cells[ok], q[ok]
        sa, sb = side[tuple(a.T)], side[tuple(b.T)]
        meet = (sa > 0) & (sb > 0) & (sa != sb) & (open_[tuple(a.T)] | open_[tuple(b.T)])
        edge.append((a[meet] + b[meet]) / 2.0 + 0.5)
    edge = np.concatenate(edge)
    if len(edge) < POINTS[0]:
        return None
    # One loop: the cubes along it hold together.
    mark = np.zeros(inside.shape, dtype=bool)
    mark[tuple(np.floor(edge).astype(np.int64).T)] = True
    labels, count = ndimage.label(mark, np.ones((3, 3, 3), dtype=bool))
    sizes = np.bincount(labels[mark])[1:]
    if count != 1 and np.sort(sizes)[-2] > 0.1 * sizes.sum():
        return None
    # A small second edge (a thread beside the limb) would pull its directions of the loop out into the air.
    edge = edge[labels[tuple(np.floor(edge).astype(np.int64).T)] == 1 + int(np.argmax(sizes))]
    from engine.cut_places import _level

    u, v = _level(place.n)
    middle = edge.mean(axis=0)
    flat = np.column_stack([(edge - middle) @ u, (edge - middle) @ v])
    angle, far = np.arctan2(flat[:, 1], flat[:, 0]), np.linalg.norm(flat, axis=1)
    around = float(far.max()) * 2 * np.pi
    k = int(np.clip(round(around / 1.5), *POINTS))
    sector = np.floor((angle + np.pi) / (2 * np.pi) * k).astype(np.int64) % k
    out = []
    for s in range(k):
        mine = np.flatnonzero(sector == s)
        if not len(mine):
            continue
        # Seen along the cut, the loop is its outer edge. In a thin limb nearly every cube is by the outside, so the
        # pairs near the middle of the cut are there too, and are left out.
        out.append(edge[mine[far[mine] >= far[mine].max() - 1.0]].mean(axis=0))
    if len(out) < POINTS[0]:
        return None
    out = np.array(out)
    # The cubes are coarse: each point with half of those either side, which keeps the loop where it is on the whole.
    return (2 * out + np.roll(out, 1, axis=0) + np.roll(out, -1, axis=0)) / 4
