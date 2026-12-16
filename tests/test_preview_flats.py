"""The reduced copy on screen shows a flat cut face in even triangles, as the model has it, and stays closed."""
import numpy as np
import pytest
import trimesh

from engine import cut as CUT
from engine import preview as P

if not P.HAS_FAST_SIMPLIFY:
    pytest.skip("fast_simplification is not installed", allow_module_level=True)


def rough_half(seed=1):
    """A ball with a rough skin, cut in two: the skin is dear to reduce, so the flat face goes first."""
    ball = trimesh.creation.icosphere(subdivisions=6, radius=20)
    v = np.asarray(ball.vertices) * (1 + np.random.default_rng(seed).normal(0, 0.002, (len(ball.vertices), 1)))
    out = CUT.cut(v, ball.faces, [0, 0, 3.3], [0.1, 0.2, 1], keep="below")
    return trimesh.Trimesh(out["vertices"], out["faces"], process=False)


def angles(v, f):
    v = np.asarray(v, dtype=np.float64)
    n = np.array([0.1, 0.2, 1]) / np.linalg.norm([0.1, 0.2, 1])
    c = P._normals(v, f)
    area = np.linalg.norm(c, axis=1)
    e = np.linalg.norm(v[f] - np.roll(v[f], -1, axis=1), axis=2)
    on = (np.abs(v @ n - 3.3 * n[2]) < 1e-3)[f].all(axis=1) & (c @ n > 0.99 * area)
    return np.degrees(np.arcsin(np.clip(area * e.min(axis=1) / np.maximum(e.prod(axis=1), 1e-300), 0, 1)))[on]


@pytest.mark.parametrize("keep", [0.9, 0.5])
def test_a_cut_face_is_even_on_screen_too(monkeypatch, keep):
    mesh = rough_half()
    shown = P._display_geometry(mesh, None, None, None, keep)
    f = shown["faces"]
    assert np.median(angles(shown["vertices"], f)) > 40 and (angles(shown["vertices"], f) < 5).mean() < 0.03
    _, count = np.unique(np.sort(f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1), axis=0, return_counts=True)
    assert (count == 2).all(), "still closed"
    monkeypatch.setattr(P, "_even_flats", lambda v, f, flats: (v, f))
    plain = P._display_geometry(mesh, None, None, None, keep)
    assert np.median(angles(plain["vertices"], plain["faces"])) < np.median(angles(shown["vertices"], f))


def test_a_rounded_model_has_no_flat_places():
    ball = trimesh.creation.icosphere(subdivisions=6, radius=20)
    assert P._flat_places(ball.vertices, ball.faces) == []


def test_the_sides_of_a_box_are_found_each_with_its_own_direction():
    box = trimesh.creation.box((10, 10, 10))
    for _ in range(5):
        box = box.subdivide()
    found = P._flat_places(box.vertices, box.faces)
    assert len(found) == 6
    assert sorted(tuple(np.round(n).astype(int)) for n, _ in found) == sorted(
        tuple(s * np.eye(3, dtype=int)[k]) for k in range(3) for s in (-1, 1))
    assert all(level == pytest.approx(5) for _, level in found)
