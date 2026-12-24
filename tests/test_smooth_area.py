"""
Smoothing only a painted area (engine/mesh_smooth.py `faces`, MeshService.smooth_area and
MeshService.smooth(faces=...)): the area is evened out, it fades out towards the area's edge
so no step shows there, the rest of the model does not move at all, and the faces can be
named by the brush in the window or by an assistant.
"""
from itertools import pairwise

import numpy as np
import pytest
import trimesh

from engine import mesh_smooth
from engine.mesh_smooth import area_weights, smooth_mesh
from engine.service import MeshService, ServiceError
from engine.validation import ValidationError


def _bumpy_sphere(noise=0.06, radius=10.0, seed=1):
    s = trimesh.creation.icosphere(subdivisions=4, radius=radius)
    v = np.asarray(s.vertices)
    s.vertices = v + v / radius * np.random.default_rng(seed).normal(0.0, noise, (len(v), 1))
    return s


def _cap(mesh, z=4.0):
    """The faces of the top of the ball: a round area some 12 triangles across."""
    return np.nonzero(mesh.triangles_center[:, 2] > z)[0]


def _corners(mesh, faces):
    inside = np.zeros(len(mesh.vertices), dtype=bool)
    inside[mesh.faces[faces].ravel()] = True
    return inside


def _rings(mesh, faces):
    """Each corner of the area by how many edges it is from the area's edge (0 on it), -1 outside."""
    inside = _corners(mesh, faces)
    out = np.zeros(len(mesh.faces), dtype=bool)
    out[faces] = True
    edge = np.zeros(len(mesh.vertices), dtype=bool)
    edge[mesh.faces[~out].ravel()] = True
    ring = np.full(len(mesh.vertices), -1)
    ring[edge & inside] = 0
    pairs = mesh.edges_unique
    step = 0
    while (ring[inside] < 0).any():
        here = ring == step
        near = np.zeros_like(here)
        near[pairs[here[pairs[:, 0]], 1]] = True
        near[pairs[here[pairs[:, 1]], 0]] = True
        step += 1
        ring[near & inside & (ring < 0)] = step
    return ring


def _height(mesh):
    return np.linalg.norm(mesh.vertices, axis=1)


def test_only_the_painted_area_moves_and_it_is_smoothed():
    bumpy = _bumpy_sphere()
    area = _cap(bumpy)
    out, info = smooth_mesh(bumpy, 0.8, faces=area)
    inside = _corners(bumpy, area)
    # The rest of the model, to the last bit: not a corner of it moved.
    assert np.array_equal(out.vertices[~inside], bumpy.vertices[~inside])
    assert np.array_equal(out.faces, bumpy.faces)
    # Well inside the area, the bumps are gone as they are when the whole ball is smoothed.
    ring = _rings(bumpy, area)
    core = ring >= 4
    assert core.sum() > 100
    assert _height(out)[core].std() < 0.4 * _height(bumpy)[core].std()
    assert info["area_faces"] == len(area) and info["area_vertices"] == int((ring > 0).sum())
    assert info["moved_vertices"] <= info["area_vertices"]


def _rise(bumpy, out, ring, most=6):
    """How much of the full smoothing each ring from the edge got: the bumps taken out there."""
    taken = np.abs(_height(out) - _height(bumpy))
    return [float(taken[ring == r].mean()) for r in range(most + 1)]


def test_it_fades_out_towards_the_edge_of_the_area_so_no_step_shows(monkeypatch):
    bumpy = _bumpy_sphere()
    area = _cap(bumpy)
    ring = _rings(bumpy, area)
    assert ring.max() == 15
    rise = _rise(bumpy, smooth_mesh(bumpy, 0.8, faces=area)[0], ring, 10)
    full = np.mean(rise[8:])
    # Nothing on the edge, a little next to it, more further in: it grows ring by ring, over
    # about half the way to the middle. Smoothing the passes less near the edge instead went
    # from bumpy to smooth within two rings (0.2 of the way at ring 2, 0.8 at ring 3).
    assert rise[0] == 0.0
    assert rise[1] < 0.15 * full and rise[3] < 0.5 * full and rise[5] < 0.85 * full
    assert all(a < b for a, b in pairwise(rise[:6]))
    # Without the fade, the first ring in would be smoothed in full beside an edge left bumpy.
    monkeypatch.setattr(mesh_smooth, "FADE", 1e-9)
    hard = _rise(bumpy, smooth_mesh(bumpy, 0.8, faces=area)[0], ring, 10)
    assert hard[1] > 0.8 * np.mean(hard[8:])


def test_the_weights_are_nought_outside_and_on_the_edge_and_one_in_the_middle():
    ball = _bumpy_sphere()
    area = _cap(ball)
    w = area_weights(ball, area)
    ring = _rings(ball, area)
    assert (w[ring <= 0] == 0).all() and (w[ring >= 1] > 0).all() and w.max() == 1.0
    assert (w[ring == ring.max()] == 1.0).all()
    # The whole of a closed ball has no edge: all of it in full, as when no area is given.
    everything = np.arange(len(ball.faces))
    assert (area_weights(ball, everything) == 1.0).all()
    whole, _ = smooth_mesh(ball, 0.5)
    painted, _ = smooth_mesh(ball, 0.5, faces=everything)
    assert np.allclose(whole.vertices, painted.vertices)


def test_the_area_does_not_shrink_and_a_closed_model_keeps_its_volume():
    bumpy = _bumpy_sphere()
    area = _cap(bumpy)
    out, info = smooth_mesh(bumpy, 1.0, faces=area)
    assert info["closed"] and abs(info["volume_change_pct"]) < 0.01
    inside = _corners(bumpy, area)
    # Put back inside the area itself: the cap still sits at the ball's radius on average.
    assert abs(_height(out)[inside].mean() - _height(bumpy)[inside].mean()) < 0.005


def test_on_an_open_model_the_area_stays_where_it_sat():
    cap = _bumpy_sphere()
    cap.update_faces(cap.triangles_center[:, 2] > -6)
    cap.remove_unreferenced_vertices()
    area = _cap(cap, z=2.0)
    out, info = smooth_mesh(cap, 1.0, faces=area)
    inside = _corners(cap, area)
    assert not info["closed"]
    assert np.array_equal(out.vertices[~inside], cap.vertices[~inside])
    assert abs(_height(out)[inside].mean() - _height(cap)[inside].mean()) < 0.005


def test_an_area_too_narrow_to_have_a_middle_is_refused():
    ball = _bumpy_sphere()
    with pytest.raises(ValueError):
        smooth_mesh(ball, 0.5, faces=[0])


def _service():
    mesh = _bumpy_sphere()
    rng = np.random.default_rng(3)
    uv = rng.random((len(mesh.faces), 3, 2)).astype(np.float32)
    rgb = rng.integers(0, 255, (len(mesh.faces), 3)).astype(np.uint8)
    svc = MeshService(autosave=False)
    assert svc._commit(mesh, "load", guard=False, uv=uv, rgb=rgb)["success"]
    return svc


def test_the_brush_paints_and_rubs_out_an_area_without_changing_the_model():
    svc = _service()
    before, steps = svc.current.id, len(svc.history)
    top = [0.0, 0.0, 10.0]
    painted = svc.smooth_area([top], 2.0)
    assert painted["success"] and painted["count"] == len(painted["faces"]) > 10
    centres = svc.current.mesh.triangles_center[painted["faces"]]
    assert np.linalg.norm(centres - top, axis=1).max() <= 2.0 + 1e-9
    assert painted["shape"]["count"] == painted["count"] and painted["shape"]["vertices"]
    # A second stroke adds to what is there; rubbing out takes its faces away again.
    more = svc.smooth_area([[2.0, 0.0, 9.8]], 2.0, faces=painted["faces"])
    assert set(painted["faces"]) < set(more["faces"])
    less = svc.smooth_area([[2.0, 0.0, 9.8]], 2.0, faces=more["faces"], erase=True)
    assert set(less["faces"]) < set(painted["faces"])
    # Asked for what is painted, with no stroke: the same faces and their outline.
    again = svc.smooth_area(faces=painted["faces"])
    assert again["faces"] == painted["faces"] and again["shape"] == painted["shape"]
    assert svc.smooth_area(faces=[])["shape"] is None
    assert svc.current.id == before and len(svc.history) == steps


def test_the_service_smooths_the_area_keeps_texture_and_colours_and_undo_takes_it_back():
    svc = _service()
    before = svc.current
    vertices, uv, rgb = np.array(before.mesh.vertices), np.array(before.uv), np.array(before.rgb)
    area = _cap(before.mesh)
    res = svc.smooth(0.7, faces=area.tolist())
    assert res["success"] and res["state_id"] == before.id + 1
    assert res["info"]["area_faces"] == len(area) and res["info"]["max_mm"] > 0
    inside = _corners(before.mesh, area)
    now = svc.current
    assert np.array_equal(now.mesh.vertices[~inside], vertices[~inside])
    assert not np.allclose(now.mesh.vertices[inside], vertices[inside])
    assert np.array_equal(now.uv, uv) and np.array_equal(now.rgb, rgb)
    assert svc.undo()["success"] and np.array_equal(svc.current.mesh.vertices, vertices)


def test_the_service_checks_the_faces_it_is_given():
    svc = _service()
    count = len(svc.current.mesh.faces)
    for bad in ([count], [-1], ["one"], "12", []):
        with pytest.raises(ValidationError):
            svc.smooth(0.5, faces=bad)
    with pytest.raises(ServiceError):
        svc.smooth(0.5, faces=[0])                 # one triangle: every corner on its edge
    with pytest.raises(ValidationError):
        svc.smooth_area([[0, 0, 10]], 1.0, faces=[count])
    # A face named twice, or out of order, is the same area.
    area = _cap(svc.current.mesh)
    res = svc.smooth(0.5, faces=[int(i) for i in area[::-1]] + [int(area[0])])
    assert res["success"] and res["info"]["area_faces"] == len(area)
