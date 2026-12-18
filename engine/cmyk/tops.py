"""
What the flat tops of a mix show, and the order of the filaments that shows them best.

With Bambu Studio's Mixed color sublayer on, every layer of a mix is printed as one thin
sublayer of each of its filaments, in ascending filament number: the highest number prints
last, on top (BAMBU-MIXING-FINDINGS, from Bambu Studio's source). On a wall that does not
matter: the side of a layer shows every sublayer, and they blend. On a flat top, and on the
step of each layer up a gentle slope, only the last one shows. So a warm brown mixed from
cyan, magenta and yellow on tools 1, 2 and 3 has yellow tops, and a dark mix whose black is
on tool 5 has black ones: which filament is on top is decided by the order the filaments
are loaded in, not by the mix.

This finds the order of the colour filaments that puts, under each mix, the filament nearest
the colour wanted on top, weighed by how much of that colour faces up. It changes nothing;
the window offers it, and the person loads (or numbers) the filaments that way if they can.
The recipes stay the same: a mix is the same shares whatever numbers its filaments have.
"""
from __future__ import annotations

from itertools import permutations

import numpy as np

from engine import colour_math as CM

# Every order is tried up to this many colour filaments (8! = 40,320 orders); past it, one
# filament at a time is moved to where it helps most.
MAX_EVERY_ORDER = 8
# An order is offered only when the tops come this much nearer on average (DE2000, weighed
# by area facing up) and by at least this share of how far they are now: small gains are
# not worth reloading spools for.
BLOCK = 2048
OFFER_GAIN = 3.0
OFFER_SHARE = 0.2
# The tops share of a colour's surface: a face up at angle a off level shows the step of each
# layer over cos(a)^2 of it (the Layers view draws the same). Down-facing faces show none.


def up_weights(normals_z, areas, slots, count: int) -> np.ndarray:
    """How much of each colour (slot 1..count) faces up: area times nz squared, nz > 0 only."""
    nz = np.clip(np.asarray(normals_z, dtype=np.float64), 0.0, 1.0)
    weight = np.asarray(areas, dtype=np.float64) * nz * nz
    slots = np.asarray(slots, dtype=np.int64)
    known = (slots >= 1) & (slots <= count)         # a slot the palette does not have counts for none
    return np.bincount(slots[known], weights=weight[known], minlength=count + 1)[1:count + 1]


def _tops(member: np.ndarray, ranks: np.ndarray) -> np.ndarray:
    """For each order (row of `ranks`, a rank per ink) the ink on top of each recipe: (orders, recipes)."""
    # member (recipes, inks) bool; ranks (orders, inks), 0 is the lowest number.
    score = (ranks[:, None, :] + 1) * member[None, :, :]
    return score.argmax(axis=2)


def _mean(de: np.ndarray, tops: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Weighed mean DE of the tops, one per order."""
    picked = np.take_along_axis(np.broadcast_to(de, (len(tops),) + de.shape), tops[:, :, None], axis=2)[:, :, 0]
    return (picked * weights[None, :]).sum(axis=1) / max(float(weights.sum()), 1e-12)


def advice(recipes, asked, inks, weights) -> dict:
    """
    `recipes`: each colour's parts [[ink, share], ...] (ink indices into `inks`, in tool
    order); `asked`: the colour wanted for each (hex); `inks`: [{hex, name, code}];
    `weights`: how much of each colour faces up (up_weights).

    Returns {now, best, order, offer, tops_now, tops_best}: the weighed mean DE2000 between
    the top filament and the colour wanted, now and in the best order; `order` the inks by
    their new position (order[k] is the ink to put k-th); `offer` true when it is worth
    changing; tops_* the share of the facing-up surface each filament tops, by ink.
    """
    n = len(inks)
    weights = np.asarray(weights, dtype=np.float64).reshape(-1)
    out = {"now": 0.0, "best": 0.0, "order": list(range(n)), "offer": False,
           "tops_now": {}, "tops_best": {}}
    if n < 2 or not len(recipes) or weights.sum() <= 0:
        return out
    member = np.zeros((len(recipes), n), dtype=bool)
    for r, parts in enumerate(recipes):
        for ink, share in parts:
            if float(share) > 0:
                member[r, int(ink)] = True
    asked_lab = np.array([CM.hex_to_lab(h) for h in asked], dtype=np.float64)
    ink_lab = np.array([CM.hex_to_lab(i["hex"]) for i in inks], dtype=np.float64)
    de = np.asarray(CM.delta_e2000(asked_lab[:, None, :], ink_lab[None, :, :]), dtype=np.float64)

    current = np.arange(n)[None, :]
    if n <= MAX_EVERY_ORDER:
        orders = np.array(list(permutations(range(n))), dtype=np.int64)      # orders[p][k]: ink at k
        ranks = np.argsort(orders, axis=1)                                   # ranks[p][ink]: position
    else:
        orders, ranks = _one_at_a_time(member, de, weights, n)
    # In blocks: 40,320 orders of 8 filaments over 64 mixes at once would be some 160 MB.
    means = np.concatenate([_mean(de, _tops(member, ranks[i:i + BLOCK]), weights)
                            for i in range(0, len(ranks), BLOCK)])
    now = float(_mean(de, _tops(member, current), weights)[0])
    # Among the best (to a hundredth), the one that moves the fewest filaments.
    moved = (orders != np.arange(n)[None, :]).sum(axis=1)
    best_at = int(np.lexsort((moved, np.round(means, 2)))[0])
    best = float(means[best_at])
    order = [int(i) for i in orders[best_at]]

    def shares(rank_row):
        tops = _tops(member, rank_row[None, :])[0]
        got = np.bincount(tops, weights=weights, minlength=n) / max(float(weights.sum()), 1e-12)
        return {int(i): round(float(got[i]), 4) for i in range(n) if got[i] > 0}

    out.update(now=round(now, 2), best=round(best, 2), order=order,
               offer=bool(now - best >= OFFER_GAIN and now - best >= OFFER_SHARE * now),
               tops_now=shares(np.arange(n)), tops_best=shares(np.asarray(ranks[best_at])))
    return out


def _one_at_a_time(member, de, weights, n):
    """Past MAX_EVERY_ORDER filaments: moves of one filament at a time while one helps."""
    order = list(range(n))

    def mean_of(o):
        ranks = np.argsort(np.asarray(o))[None, :]
        return float(_mean(de, _tops(member, ranks), weights)[0])

    best = mean_of(order)
    improved = True
    while improved:
        improved = False
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                trial = order[:]
                trial.insert(j, trial.pop(i))
                value = mean_of(trial)
                if value < best - 1e-9:
                    best, order, improved = value, trial, True
    orders = np.array([list(range(n)), order], dtype=np.int64)
    return orders, np.argsort(orders, axis=1)
