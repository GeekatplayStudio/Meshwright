"""
Smart retopology tells the truth about what it lost, and picks its best attempt.

Three things went wrong together before 2.4.6:

- The deviation figure only asked how far the new surface strayed from the old one.
  A low-poly shell that melts the fingers off a hand strays very little, so the figure
  read like a safe result while whole fingers were gone.
- QuadriFlow always started from seed 0, and the seed decides a great deal: the same
  model and target can lose two or three times as much with one seed as another.
- QuadriFlow was reported as installed whether it was or not, so a copy without it
  started a doomed helper for every piece and the log blamed the mesh.
"""
import importlib
import threading
import time

import numpy as np
import pytest
import trimesh

import engine.mesh_retopo as R


def _hand():
    """A ball with five thin fingers: detail a low-poly shell can melt away."""
    parts = [trimesh.creation.icosphere(subdivisions=4, radius=20)]
    for k in range(5):
        finger = trimesh.creation.capsule(height=18, radius=1.6, count=[16, 16])
        finger.apply_translation([0, 0, 9])
        finger.apply_transform(trimesh.transformations.rotation_matrix(k * 0.5 - 1.0, [0, 1, 0]))
        finger.apply_translation([0, 0, 17])
        parts.append(finger)
    return trimesh.util.concatenate(parts)


# ------------------------------------------------------------------ deviation, both ways
def test_lost_fingers_show_in_the_deviation():
    hand = _hand()
    ball = trimesh.creation.icosphere(subdivisions=4, radius=20)     # the fingers melted away

    dev = R.deviation(hand, ball)

    assert dev["strayed_pct"] < 3.0, "the ball is nowhere far from the hand"
    assert dev["lost_pct"] > 15.0, "but the fingers are far from the ball"
    assert dev["relative_pct"] == dev["lost_pct"], "the headline is the worse direction"
    assert dev["max_mm"] == dev["lost_max_mm"]
    assert dev["lost_pct"] >= R.LOST_DETAIL_PCT


def test_new_surface_where_there_was_none_shows_too():
    ball = trimesh.creation.icosphere(subdivisions=4, radius=20)
    dev = R.deviation(ball, _hand())
    assert dev["strayed_pct"] > 15.0 and dev["lost_pct"] < 3.0
    assert dev["relative_pct"] == dev["strayed_pct"]


def test_deviation_is_repeatable():
    """The best layout is chosen on this number; a coin toss must not decide it."""
    a, b = _hand(), trimesh.creation.icosphere(subdivisions=3, radius=21)
    assert R.deviation(a, b) == R.deviation(a, b)


def test_identical_surfaces_are_close_both_ways():
    m = trimesh.creation.icosphere(subdivisions=3, radius=10)
    dev = R.deviation(m, m)
    # Measured to the surface, not point to point: the old reading's floor of about 1.6%
    # (a surface against itself) is gone.
    assert dev["lost_pct"] < 0.5 and dev["strayed_pct"] < 0.5


def test_service_warns_when_detail_was_lost(tmp_path):
    from engine.service import MeshService
    svc = MeshService(autosave=False)
    messages = []
    svc.log = lambda m, level="info": messages.append((m, level))
    path = str(tmp_path / "hand.stl")
    _hand().export(path)
    svc.load(path)

    res = svc.retopo(300, method="quadric")

    dev = res["info"]["deviation"]
    if dev["lost_pct"] >= R.LOST_DETAIL_PCT:
        assert any("Detail was lost" in m and level == "warn" for m, level in messages), messages
    assert "lost_pct" in dev and "strayed_pct" in dev


# ------------------------------------------------------------------ best of several seeds
def test_the_closest_layout_is_kept(monkeypatch):
    hand = _hand()
    near = hand.copy()
    far = trimesh.creation.icosphere(subdivisions=4, radius=20)
    middle = trimesh.creation.icosphere(subdivisions=4, radius=26)
    monkeypatch.setattr(R, "_quadriflow_layouts", lambda *a, **k: [(0, far), (1, near), (2, middle)])
    monkeypatch.setattr(R, "_finalize", lambda source, cand, log: cand)
    messages = []

    best = R._best_quadriflow(hand, 2000, True, True, [0, 1, 2], 1, lambda m, level="info": messages.append(m))

    assert best is near
    assert any("tried 3 quad layouts" in m for m in messages), messages


def test_a_layout_that_cannot_be_finished_is_skipped(monkeypatch):
    hand = _hand()
    good = hand.copy()
    bad = trimesh.creation.icosphere(subdivisions=2, radius=5)
    monkeypatch.setattr(R, "_quadriflow_layouts", lambda *a, **k: [(0, bad), (1, good)])
    monkeypatch.setattr(R, "_finalize", lambda source, cand, log: None if cand is bad else cand)
    assert R._best_quadriflow(hand, 2000, True, True, [0, 1], 1, lambda *a, **k: None) is good


def _box_quads():
    box = trimesh.creation.box(extents=[10, 10, 10])
    v = np.asarray(box.vertices)
    quads = np.array([[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]])
    return v, quads


def test_seeds_run_side_by_side_and_a_straggler_is_stopped(monkeypatch):
    """One seed is in; another would run for minutes. It is stopped after the grace period."""
    stopped = []

    def fake(mesh, quads, seed, sharp, adaptive, log, stop=None):
        if seed == 1:
            while not stop.is_set():
                time.sleep(0.02)
            stopped.append(seed)
            return None
        return _box_quads()

    monkeypatch.setattr(R, "_run_quadriflow", fake)
    monkeypatch.setattr(R, "SEED_GRACE_MIN_S", 0.2)
    monkeypatch.setattr(R, "SEED_GRACE_FACTOR", 0.0)
    started = time.monotonic()

    got = R._quadriflow_layouts(trimesh.creation.icosphere(3), 500, True, True, [0, 1, 2], None)

    assert time.monotonic() - started < 5, "a straggler held the piece"
    assert stopped == [1]
    assert [seed for seed, _ in got] == [0, 2]


def test_when_every_seed_fails_the_log_says_so_once(monkeypatch):
    def fake(mesh, quads, seed, sharp, adaptive, log, stop=None):
        log("Smart retopology could not handle it", "warn")
        return None

    monkeypatch.setattr(R, "_run_quadriflow", fake)
    messages = []
    got = R._quadriflow_layouts(trimesh.creation.icosphere(3), 500, True, True, [0, 1, 2],
                                lambda m, level="info": messages.append(m))
    assert got == []
    assert messages == ["Smart retopology could not handle it"]


def test_each_piece_gets_its_own_seeds(monkeypatch):
    asked = []
    monkeypatch.setattr(R, "_seed_count", lambda faces=0, target=0: 3)
    monkeypatch.setattr(R, "HAS_QUADRIFLOW", True)
    monkeypatch.setattr(R, "_best_quadriflow",
                        lambda part, share, sharp, adaptive, seeds, piece, log: asked.append(seeds))
    a = trimesh.creation.icosphere(subdivisions=5, radius=20)
    b = a.copy().apply_translation([60, 0, 0])
    R.retopologize(trimesh.util.concatenate([a, b]), 2000, method="quadriflow")
    assert asked == [[0, 1, 2], [3, 4, 5]]


def test_a_two_core_machine_keeps_a_core_for_the_window(monkeypatch):
    monkeypatch.setattr(R.os, "cpu_count", lambda: 2)
    assert R._seed_count() == 1
    monkeypatch.setattr(R.os, "cpu_count", lambda: 16)
    assert R._seed_count() == R.QUADRIFLOW_SEEDS


def test_helpers_never_take_more_than_half_the_free_memory(monkeypatch):
    """Three helpers on a dense piece is 2.4 GB; a laptop with little free gets fewer."""
    monkeypatch.setattr(R.os, "cpu_count", lambda: 16)
    gb = 1024 ** 3
    monkeypatch.setattr(R, "_available_memory", lambda: 2 * gb)          # 1 GB to spend
    assert R._seed_count(2_000_000, 20_000) == 1, "a dense piece gets one helper"
    assert R._seed_count(20_000, 2_000) == R.QUADRIFLOW_SEEDS, "a light one still gets all three"
    monkeypatch.setattr(R, "_available_memory", lambda: 16 * gb)
    assert R._seed_count(2_000_000, 20_000) == R.QUADRIFLOW_SEEDS
    monkeypatch.setattr(R, "_available_memory", lambda: None)            # cannot tell: cores decide
    assert R._seed_count(2_000_000, 20_000) == R.QUADRIFLOW_SEEDS


# ------------------------------------------------------------------ is QuadriFlow really here
def test_quadriflow_is_detected_not_assumed(monkeypatch):
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a, **k: None if name == "pyQuadriFlow" else real(name, *a, **k))
    try:
        importlib.reload(R)
        assert R.HAS_QUADRIFLOW is False
    finally:
        monkeypatch.undo()
        importlib.reload(R)
    assert R.HAS_QUADRIFLOW == (importlib.util.find_spec("pyQuadriFlow") is not None)


def test_without_quadriflow_the_log_says_why_once_and_another_engine_works(monkeypatch):
    if not R.HAS_PYMESHLAB:
        pytest.skip("needs a fallback engine")
    monkeypatch.setattr(R, "HAS_QUADRIFLOW", False)
    started = []
    monkeypatch.setattr(R, "_best_quadriflow", lambda *a, **k: started.append(1))
    messages = []
    a = trimesh.creation.icosphere(subdivisions=5, radius=20)
    b = a.copy().apply_translation([60, 0, 0])

    out, info = R.retopologize(trimesh.util.concatenate([a, b]), 2000, method="quadriflow",
                               log=lambda m, level="info": messages.append(m))

    assert started == [], "no helper should be started for an engine that is not installed"
    assert sum("needs QuadriFlow" in m for m in messages) == 1, messages
    assert not any("could not match" in m for m in messages), messages
    assert info["method_used"] != "none" and "quadriflow" not in info["method_used"]


def test_without_quadriflow_or_meshlab_retopology_is_refused_with_a_reason(monkeypatch):
    monkeypatch.setattr(R, "HAS_QUADRIFLOW", False)
    monkeypatch.setattr(R, "HAS_PYMESHLAB", False)
    text = R.missing_engine_message("quadriflow")
    assert text and "QuadriFlow" in text and "MeshLab" in text and "Meshwright-Setup" in text
    # and Decimate no longer points at an engine that is not there either
    assert "Smart retopology" not in R.missing_engine_message("quadric")
