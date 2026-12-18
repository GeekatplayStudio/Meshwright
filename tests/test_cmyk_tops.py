"""The flat-tops order (engine/cmyk/tops.py): which filament ends each mix's layers with
Bambu's sublayers, and the order of the spools that puts the nearest one on top."""
from __future__ import annotations

import time

import numpy as np

from engine.cmyk import tops as TOPS

C = {"hex": "#009bc3", "name": "cyan", "code": "C"}
M = {"hex": "#c9378c", "name": "magenta", "code": "M"}
Y = {"hex": "#f6b921", "name": "yellow", "code": "Y"}
W = {"hex": "#e4e4e5", "name": "white", "code": "W"}
K = {"hex": "#252e2e", "name": "black", "code": "K"}
CMYWK = [C, M, Y, W, K]


def _hex(rng) -> str:
    r, g, b = (int(v) for v in rng.integers(0, 256, 3))
    return f"#{r:02x}{g:02x}{b:02x}"


def test_up_weights_count_only_faces_up():
    normals_z = np.array([1.0, 0.0, -1.0, np.sqrt(0.5)])
    areas = np.array([2.0, 5.0, 7.0, 4.0])
    slots = np.array([1, 1, 2, 2])
    got = TOPS.up_weights(normals_z, areas, slots, 2)
    # A level top counts whole, a wall and an underside not at all, 45 degrees half.
    assert np.allclose(got, [2.0, 2.0])


def test_the_highest_number_tops_a_mix_now():
    # A mix of cyan and black, wanted cyan-ish: black (tool 5) tops it now.
    found = TOPS.advice([[[0, 0.8], [4, 0.2]]], ["#0a7fa0"], CMYWK, [1.0])
    assert found["tops_now"] == {4: 1.0}
    # In the best order cyan is after black, so cyan tops it.
    assert found["order"].index(0) > found["order"].index(4)
    assert found["tops_best"] == {0: 1.0}
    assert found["best"] < found["now"]
    assert found["offer"] is True


def test_already_best_offers_nothing_and_moves_nothing():
    # Black tops a dark mix, which is what is wanted.
    found = TOPS.advice([[[0, 0.2], [4, 0.8]]], ["#1c3236"], CMYWK, [1.0])
    assert found["order"] == [0, 1, 2, 3, 4]
    assert found["offer"] is False
    assert found["now"] == found["best"]


def test_small_gain_is_not_offered():
    # Two mixes pulling opposite ways, one barely facing up: not worth reloading spools.
    recipes = [[[0, 0.5], [1, 0.5]], [[0, 0.5], [1, 0.5]]]
    found = TOPS.advice(recipes, ["#c9378c", "#009bc3"], [C, M], [1.0, 0.95])
    assert found["offer"] is False


def test_order_is_a_permutation_and_recipes_unchanged():
    rng = np.random.default_rng(3)
    recipes = []
    asked = []
    for _ in range(30):
        picked = rng.choice(5, size=3, replace=False)
        recipes.append([[int(i), 1 / 3] for i in picked])
        asked.append(_hex(rng))
    before = [list(map(list, r)) for r in recipes]
    found = TOPS.advice(recipes, asked, CMYWK, rng.random(30))
    assert sorted(found["order"]) == [0, 1, 2, 3, 4]
    assert found["best"] <= found["now"]
    assert recipes == before
    assert abs(sum(found["tops_best"].values()) - 1.0) < 1e-3


def test_nothing_to_say_without_tops():
    assert TOPS.advice([[[0, 1.0]]], ["#009bc3"], CMYWK, [0.0])["offer"] is False
    assert TOPS.advice([], [], CMYWK, [])["order"] == [0, 1, 2, 3, 4]
    assert TOPS.advice([[[0, 1.0]]], ["#009bc3"], [C], [1.0])["order"] == [0]


def test_many_filaments_stay_quick():
    rng = np.random.default_rng(5)
    inks = [{"hex": _hex(rng), "name": "", "code": ""} for _ in range(10)]
    recipes = [[[int(i), 0.5] for i in rng.choice(10, size=2, replace=False)] for _ in range(64)]
    asked = [_hex(rng) for _ in range(64)]
    for n in (8, 10):
        start = time.perf_counter()
        found = TOPS.advice([[p for p in r if p[0] < n] or [[0, 1.0]] for r in recipes], asked, inks[:n],
                            rng.random(64))
        assert time.perf_counter() - start < 5.0
        assert sorted(found["order"]) == list(range(n))
        assert found["best"] <= found["now"] + 1e-9
