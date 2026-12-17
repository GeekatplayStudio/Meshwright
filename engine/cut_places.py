"""
Where a model comes apart naturally: its narrow places, for **Suggest cuts** in Draw cuts
(docs/design/PART_CUTTING.md, stage 4). It knows nothing about figures, so it works as well
on a scene, an animal or a machine as on a person standing straight.

How:
1. The model is filled in on a grid of small cubes (engine/split_auto.py's).
2. A base is looked for first: wide low slices, then much less above them. One level cut
   goes on top of it, through everything that stands on it.
3. The rest is sliced from 21 directions. In each, every slice's separate pieces are linked
   to those they touch in the next slice, and a link whose removal parts the model is a
   place where one flat cut takes one part off. All of them are found in one walk
   (the bridges of that graph), with how much is on either side.
4. The best are those narrow for the size of the part they take off. They are chosen one at
   a time, leaving out any that would cross one already chosen, lie on top of it, or leave a
   scrap. Then the model is looked at again with those cuts made: a leg that was held by the
   base, or an arm by a bag, can come off now.

Nothing here reads a printer, and nothing is cut. The grid only proposes: whether a cut works
is settled on the model itself (engine/draw_service.py, suggest_cuts).
"""
from __future__ import annotations

import numpy as np

MOST = 12                     # places looked for
ROUNDS = 3                    # times the model is looked at again with the cuts so far made
LEAST_SHARE = 0.006           # a part is at least this share of the model, a base left out
BODY = 0.15                   # a part this big is a body: small parts come off it
OWN = 0.05                    # two parts cut from one another, neither of them a body, are each at least this big,
NARROW = 0.3                  # and the place between them this narrow for the smaller: a wrist, not the middle of a leg
SLANTED = 1.15                # a slanted cut is taken only where it is this much better than a level or upright one
WORST = 0.5                   # the cut's area over the part's volume to the power 2/3: a ball cut in half is 1.9, a
#                               cube off a bar 1, a leg three times as long as it is wide 0.7, a head on a neck 0.3
THIN = 12                     # cubes across the cut's face: fewer is a thread, with no room for any joint
BASE_HIGH = 0.3               # a base is within this share of the height
NEXT_TO = 1.2                 # two cuts stand at least this many of their own radii apart
WIDER = 1.6                   # a cut that crosses this many times what was counted on goes through something else too
TRIES = 400                   # places looked at closely in one round, best first
OTHERS = 5                    # other planes kept for each place, for where the first does not work on the model itself
_FLAT = np.zeros((3, 3, 3), dtype=bool)          # joined within a slice, never between two
_FLAT[1] = [[0, 1, 0], [1, 1, 1], [0, 1, 0]]


def _directions() -> list:
    """Along the three axes, the six ways between two of them, the four between all three, and eight leaning 24 degrees."""
    out = list(np.eye(3)[[2, 0, 1]])
    for i, j in ((0, 2), (1, 2), (0, 1)):
        for sign in (1.0, -1.0):
            d = np.zeros(3)
            d[i], d[j] = sign, 1.0
            out.append(d / np.sqrt(2))
    out += [np.array([a, b, 1.0]) / np.sqrt(3) for a in (1.0, -1.0) for b in (1.0, -1.0)]
    lean = np.radians(24)
    out += [np.array([np.sin(lean) * np.cos(t), np.sin(lean) * np.sin(t), np.cos(lean)])
            for t in np.radians(np.arange(0, 360, 45))]
    return out


def _level(n) -> tuple:
    """Two directions square to `n` and to each other."""
    u = np.cross(n, np.eye(3)[int(np.argmin(np.abs(n)))])
    u /= np.linalg.norm(u)
    return u, np.cross(n, u)


class _Sweep:
    """The grid sliced across one direction: its slices' pieces, the links between them, and where parting one parts the model."""

    def __init__(self, inside, ids, n):
        from scipy import ndimage

        self.n, self.turn = n, np.array([n, *_level(n)])
        ends = np.array([[i, j, k] for i in (0, inside.shape[0]) for j in (0, inside.shape[1])
                         for k in (0, inside.shape[2])]) @ self.turn.T
        self.low = np.floor(ends.min(axis=0)) - 1
        shape = tuple((np.ceil(ends.max(axis=0)) + 1 - self.low).astype(int))
        turned = ndimage.affine_transform(inside.astype(np.uint8), self.turn.T, order=0, output_shape=shape,
                                          offset=self.turn.T @ (self.low + 0.5) - 0.5)
        self.labels, self.count = ndimage.label(turned, _FLAT)
        self.area = np.bincount(self.labels.ravel(), minlength=self.count + 1).astype(np.int64)
        self.area[0] = 0
        # Labels are given slice by slice, so the last in each says which slice a label is in.
        last = np.maximum.accumulate(self.labels.reshape(len(self.labels), -1).max(axis=1))
        self.level = np.searchsorted(last, np.arange(self.count + 1))
        a, b = self.labels[:-1].ravel(), self.labels[1:].ravel()
        both = (a > 0) & (b > 0)
        key, self.over = np.unique(a[both].astype(np.int64) * (self.count + 1) + b[both], return_counts=True)
        self.links = np.column_stack([key // (self.count + 1), key % (self.count + 1)])
        self._walk()
        self.ids, self._of = ids, None

    def _walk(self):
        """
        One walk over the pieces, depth first, from each part of the model in turn. `bridges`: (link, the piece
        on its far side); `first`, `last`: the walk's numbers of the pieces past it, which are the part it holds.
        """
        near = [[] for _ in range(self.count + 1)]
        for i, (a, b) in enumerate(self.links.tolist()):
            near[a].append((b, i))
            near[b].append((a, i))
        seen, low = [0] * (self.count + 1), [0] * (self.count + 1)
        last, held = [0] * (self.count + 1), self.area.tolist()
        self.bridges, step, roots = [], 0, []
        for root in range(1, self.count + 1):
            if seen[root]:
                continue
            step += 1
            seen[root] = low[root] = step
            roots.append((step, root))
            stack = [(root, -1, iter(near[root]))]
            while stack:
                x, came, rest = stack[-1]
                for y, i in rest:
                    if i == came:
                        continue
                    if seen[y]:
                        low[x] = min(low[x], seen[y])
                        continue
                    step += 1
                    seen[y] = low[y] = step
                    stack.append((y, i, iter(near[y])))
                    break
                else:
                    stack.pop()
                    last[x] = step
                    if stack:
                        p = stack[-1][0]
                        low[p] = min(low[p], low[x])
                        held[p] += held[x]
                        if low[x] > seen[p]:
                            self.bridges.append((came, x))
        self.first, self.last, self.held = np.array(seen), np.array(last), np.array(held)
        # Each part of the model is walked in one go: which one a piece is in, and how big that one is.
        starts = np.array([s for s, _ in roots] or [0])
        self.piece = np.searchsorted(starts, self.first, side="right") - 1
        self.whole = np.array([held[r] for _, r in roots] or [0])[self.piece]

    def places(self, least) -> list:
        """The places where a cut parts something worth having: (worth, this sweep, the link, the piece past it, size)."""
        out = []
        for link, x in self.bridges:
            small = int(min(self.held[x], self.whole[x] - self.held[x]))
            if small < least or self.over[link] < THIN:
                continue
            ratio = float(self.over[link]) / small ** (2 / 3)
            if ratio < WORST:
                out.append((ratio, self, link, x, small))
        return out

    def _seat(self):
        """Where each of the grid's cubes is in the slices, and the piece there."""
        if self._of is None:
            at = np.floor((self.ids + 0.5) @ self.turn.T - self.low).astype(int)
            self._at = tuple(np.clip(at, 0, np.array(self.labels.shape) - 1).T)
            self._of = self.labels[self._at]

    def part(self, x) -> tuple:
        """(which of the grid's cubes are on the smaller side of the link to piece `x`, whether that is x's own side)."""
        self._seat()
        walk = self.first[self._of]
        past = (walk >= self.first[x]) & (walk <= self.last[x]) & (self._of > 0)
        if self.held[x] <= self.whole[x] - self.held[x]:
            return past, True
        return (self.piece[self._of] == self.piece[x]) & (self._of > 0) & ~past, False

    def spot(self, link) -> np.ndarray:
        """The middle of where the two pieces of a link meet, on the plane between them, in cubes."""
        a, b = self.links[link]
        k = self.level[a]
        middle = np.argwhere((self.labels[k] == a) & (self.labels[k + 1] == b)).mean(axis=0) + 0.5
        return self.turn.T @ (np.array([k + 1.0, *middle]) + self.low)

    def really(self, link, grid) -> int:
        """How much of the model as it came (`grid`) the cut goes through there, in cubes, whatever has been cut since."""
        from scipy import ndimage

        a, b = self.links[link]
        k = int(self.level[a])
        there = (self.labels[k] == a) & (self.labels[k + 1] == b)
        across = np.indices(there.shape).reshape(2, -1).T + 0.5
        areas = []
        for level in (k, k + 1):
            at = np.floor((np.column_stack([np.full(len(across), level + 0.5), across]) + self.low) @ self.turn).astype(int)
            ok = ((at >= 0) & (at < grid.shape)).all(axis=1)
            full = np.zeros(len(at), dtype=bool)
            full[ok] = grid[tuple(at[ok].T)]
            labels, _ = ndimage.label(full.reshape(there.shape))
            areas.append(int(np.isin(labels, np.setdiff1d(labels[there], [0])).sum()))
        return min(areas)

    def beside(self, link, live) -> tuple:
        """
        The grid's cubes in the two pieces the cut goes between, one slice on either side of it. A cube at the edge
        of a piece can land just outside it when the grid is turned, and with one left the model would still hold
        together there: so those beside the piece count too, unless they are another's.
        """
        from scipy import ndimage

        self._seat()
        out = []
        for piece in self.links[link]:
            k = int(self.level[piece])
            slice_ = self.labels[k]
            wide = ndimage.binary_dilation(slice_ == piece, iterations=2) & ((slice_ == 0) | (slice_ == piece))
            mine = self._at[0] == k
            mine[mine] = wide[self._at[1][mine], self._at[2][mine]]
            out.append(mine & live)
        return tuple(out)


def base_top(inside) -> int | None:
    """The first level above a base, or None: wide slices low down, and within three of them much less."""
    area = inside.sum(axis=(0, 1)).astype(float)
    used = np.flatnonzero(area)
    if len(used) < 10:
        return None
    low = area[used[0]: used[0] + max(6, int(BASE_HIGH * len(used)))]
    widest = float(low.max())
    for j in range(1, len(low) - 1):
        if low[j] < 0.65 * widest and low[max(0, j - 3):j].max() > 0.8 * widest:
            while j + 1 < len(low) and low[j] - low[j + 1] > 0.1 * widest:
                j += 1                                   # still falling: on to where it stands clear
            return int(used[0] + j)
    return None


class Place:
    """One place chosen: `part`, the cubes on its smaller side; `sides`, the cubes of the slice on either side of it."""

    def __init__(self, n, at, area, ratio, scope, part, sides):
        self.n, self.at, self.area, self.ratio, self.scope = n, at, int(area), float(ratio), scope
        self.part, self.sides, self.share = part, sides, float(part.mean())
        self.radius = float(np.sqrt(area / np.pi))
        self.others = []                                 # other planes that take off the same part: (n, at, area)


def _smooth(S, inside, ids) -> np.ndarray:
    """`S` with stray cubes put right: each goes with most of those round it (a turned grid misses a cube here and there)."""
    from scipy import ndimage

    grid = np.zeros(inside.shape, dtype=np.float32)
    grid[tuple(ids[S].T)] = 1.0
    around = ndimage.uniform_filter(grid, 3, mode="constant")
    full = ndimage.uniform_filter(inside.astype(np.float32), 3, mode="constant")
    at = tuple(ids.T)
    return around[at] > 0.5 * full[at]


def _apart(S, others, spare=0.03) -> bool:
    """Whether the part `S` and each of those chosen hold one another or have nothing in common, as cuts that never cross give."""
    for T in others:
        both = int((S & T).sum())
        a, b = int(S.sum()), int(T.sum())
        if min(both, a - both, b - both) > spare * min(a, b):
            return False
    return True


def _parts(cuts, total) -> np.ndarray:
    """Which part each cube is in once `cuts` are made."""
    which = np.zeros(total, dtype=np.int64)
    for c in cuts:
        which = np.unique(2 * which + c.part, return_inverse=True)[1]
    return which


def _worth(which, sides, area, live) -> bool:
    """
    Whether a cut is worth making, the parts being `which`: a part comes off the body, or off another part where
    both are big enough to stand as their own. A foot off a leg that is cut off already is not.
    """
    size = np.bincount(which)
    a, b = sorted(int(size[np.bincount(which[side]).argmax()]) if side.any() else 0 for side in sides)
    if a < LEAST_SHARE * live or area > WORST * a ** (2 / 3):
        return False
    return b >= BODY * live or (a >= OWN * live and area < NARROW * a ** (2 / 3))


def find(inside, most: int = MOST) -> list:
    """
    The natural cuts of the model filled in as `inside`, a base's first, then the best first: each with `n` (unit,
    toward the smaller part), `at` (on the cut's plane, in cubes from the grid's corner), `area` (cubes), `ratio`,
    `share` (of the model, the part it takes off), `scope` ("all" for a base: through everything that stands on it)
    and `part` (which cubes of argwhere(inside)).
    """
    ids = np.argwhere(inside)
    total = len(ids)
    cuts, start = [], inside.copy()
    live = np.ones(total, dtype=bool)                    # the cubes looked at: all but a base
    top = base_top(inside)
    if top is not None:
        under, above = ids[:, 2] < top, ids[:, 2] == top
        if above.any() and LEAST_SHARE * total < under.sum() < (1 - LEAST_SHARE) * total:
            cuts.append(Place(np.array([0.0, 0.0, -1.0]), np.array([*(ids[above][:, :2].mean(axis=0) + 0.5), float(top)]),
                             above.sum(), 0.0, "all", under, (ids[:, 2] == top - 1, above)))
            live = ~under
            start[:, :, :top] = False
    body = int(live.sum())
    least = max(30.0, LEAST_SHARE * body)
    for _ in range(ROUNDS):
        grid = start.copy()
        for c in cuts:
            if c.scope == "limb":
                grid[tuple(ids[c.sides[0]].T)] = False
        rows = []
        for n in _directions():
            rows += _Sweep(grid, ids, n).places(least)
        # Narrow for its size first; of two as narrow, the one that takes off more.
        rows.sort(key=lambda r: r[0] * (r[4] / body + 0.02) ** -0.35 * (1.0 if r[1].n.max() > 0.999 else SLANTED))
        before, which = len(cuts), _parts(cuts, total)
        for ratio, sweep, link, x, small in rows[:TRIES]:
            if len(cuts) >= most:
                break
            area = int(sweep.over[link])
            at, r = sweep.spot(link), np.sqrt(area / np.pi)
            limbs = [c for c in cuts if c.scope == "limb"]
            if any(np.linalg.norm(at - c.at) < NEXT_TO * max(r, min(c.radius, 2 * r)) + 2 for c in limbs):
                continue
            S, own = sweep.part(x)
            if not _apart(S & live, [c.part for c in limbs], 0.1):
                continue
            # Beside a cut already chosen the place can look narrow only for what that one takes away.
            if sweep.really(link, start) > WIDER * area + 10:
                continue
            sides = sweep.beside(link, live)
            if not _worth(2 * which + (S & live), sides, area, body):
                continue
            S = _smooth(S, inside, ids) & live
            if not _apart(S, [c.part for c in limbs]):
                continue
            below = x == sweep.links[link][0]            # the piece x is in the slice before the cut, along the sweep
            new = Place(sweep.n * (-1.0 if below == own else 1.0), at, area, ratio, "limb", S, sides)
            made = _parts(cuts + [new], total)
            if _worth(made, sides, area, body):
                # One chosen before may have nothing left to it now: a foot, once its leg comes off too.
                cuts = [c for c in cuts if c.scope == "all" or _worth(made, c.sides, c.area, body)] + [new]
                new.others = _others(new, rows[:TRIES], live)
                which = _parts(cuts, total)
        if len(cuts) <= before:
            break
    return cuts


def _others(new, rows, live) -> list:
    """Other planes near the cut `new` that take off much the same part, unlike it and each other, best first."""
    out = []
    for _, sweep, link, x, _ in rows:
        at = sweep.spot(link)
        if np.linalg.norm(at - new.at) > 1.5 * new.radius + 3:
            continue
        if any(abs(sweep.n @ n) > 0.96 and abs((at - there) @ n) < 1.5 for n, there, _ in [(new.n, new.at, 0)] + out):
            continue
        S, own = sweep.part(x)
        S &= live
        if (S & new.part).sum() < 0.75 * (S | new.part).sum():
            continue
        below = x == sweep.links[link][0]
        out.append((sweep.n * (-1.0 if below == own else 1.0), at, int(sweep.over[link])))
        if len(out) == OTHERS:
            break
    return out


def names(cuts, inside) -> list:
    """
    A plain name for each cut, by what it takes off and where that is: Base, Head, Leg, Arm, Waist, and where none of
    those is sure, only where it is (Left side, Back, Top). Left is as seen from the front, as in Split a figure.
    """
    ids = np.argwhere(inside)
    live = np.ones(len(ids), dtype=bool)
    for c in cuts:
        if c.scope == "all":
            live = ~c.part
    if not cuts or not live.any():
        return []
    lo, hi = ids[live].min(axis=0), ids[live].max(axis=0)
    tall, centre, body = max(float(hi[2] - lo[2]), 1.0), ids[live].mean(axis=0), int(live.sum())
    said = []
    for c in cuts:
        if c.scope == "all":
            said.append(("Base", ""))
            continue
        mine = ids[c.part]
        middle, share = mine.mean(axis=0), len(mine) / body
        spread = np.sqrt(np.maximum(np.linalg.eigvalsh(np.cov((mine - middle).T)), 1e-9))
        long, high = float(spread[2] / spread[1]), (c.at[2] - lo[2]) / tall
        side = "left" if middle[0] < centre[0] else "right"
        ball = long < 1.25                               # a large head is as wide as it is high, an upper body is not
        if share > 0.3 and abs(c.n[2]) > 0.6 and 0.3 < high < 0.75 and not (ball and c.n[2] > 0):
            said.append(("Waist", ""))
        elif c.n[2] > 0.6 and mine[:, 2].max() >= hi[2] - 0.15 * tall and high > 0.4 and not (
                long > 1.8 and abs(middle[0] - centre[0]) > 0.08 * tall):
            said.append(("Head" if 0.02 < share < (0.6 if ball else 0.45) and long < 2.0 and abs(middle[0] - centre[0]) < 0.25 * tall else "Top", ""))
        elif c.n[2] < -0.5 and mine[:, 2].min() <= lo[2] + 0.1 * tall and long > 1.3:
            said.append(("Leg", side))
        else:
            off = middle - centre
            if abs(off[0]) >= abs(off[1]):
                said.append(("Arm" if long > 1.8 and high > 0.45 and share < 0.2 else "Side", side))
            else:
                said.append(("Front" if off[1] < 0 else "Back", ""))
    if not any(kind == "Head" for kind, _ in said):      # no head, no arms: a machine, or a scene
        said = [("Side" if kind == "Arm" else kind, side) for kind, side in said]
    plain = [f"{side.capitalize()} side" if kind == "Side" else f"{kind} ({side})" if side else kind for kind, side in said]
    out = []
    for k, name in enumerate(plain):
        out.append(f"{name} {plain[:k + 1].count(name)}" if plain.count(name) > 1 else name)
    return out
