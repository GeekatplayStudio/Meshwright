"""
Smooth (engine/mesh_smooth.py, MeshService.smooth): a bumpy surface evened out with one
call and a strength, without the model shrinking, with its sharp edges and open borders
kept when asked, its texture and colours where they were, the distance the surface moved
in the answer, and Undo taking it back.
"""
import numpy as np
import pytest
import trimesh

from engine.mesh_smooth import passes_for, smooth_mesh
from engine.service import MeshService


def _bumpy_sphere(noise=0.06, radius=10.0, seed=1):
    """A sphere with a bump at every corner, about a sixth of a triangle's size high."""
    s = trimesh.creation.icosphere(subdivisions=4, radius=radius)
    v = np.asarray(s.vertices)
    rng = np.random.default_rng(seed)
    s.vertices = v + v / radius * rng.normal(0.0, noise, (len(v), 1))
    return s


def _bumpy_box(seed=2):
    box = trimesh.creation.box((20, 20, 20)).subdivide().subdivide().subdivide()
    rng = np.random.default_rng(seed)
    box.vertices = box.vertices + box.vertex_normals * rng.normal(0.0, 0.05, (len(box.vertices), 1))
    return box


def _bumpiness(mesh, radius=10.0):
    return float(np.linalg.norm(mesh.vertices, axis=1).std())


def test_it_takes_the_bumps_out_and_the_model_does_not_shrink():
    bumpy = _bumpy_sphere()
    out, info = smooth_mesh(bumpy, 0.5)
    assert _bumpiness(out) < 0.5 * _bumpiness(bumpy)
    assert info["roughness_after_mm"] < 0.3 * info["roughness_before_mm"]
    # The volume is put back, and the size with it: plain averaging would take ~1 % a pass.
    assert info["closed"] and abs(info["volume_change_pct"]) < 0.05
    assert abs(out.volume - bumpy.volume) / bumpy.volume < 0.0005
    assert abs(np.linalg.norm(out.vertices, axis=1).mean() - 10.0) < 0.01
    assert np.allclose(out.extents, bumpy.extents, rtol=0.02)


def test_a_model_turned_inside_out_does_not_shrink_either():
    bumpy = _bumpy_sphere()
    bumpy.faces = bumpy.faces[:, ::-1]
    assert bumpy.volume < 0
    out, info = smooth_mesh(bumpy, 0.5)
    assert abs(info["volume_change_pct"]) < 0.05
    assert abs(np.linalg.norm(out.vertices, axis=1).mean() - 10.0) < 0.01


def test_more_strength_smooths_more():
    bumpy = _bumpy_sphere()
    gentle, g = smooth_mesh(bumpy, 0.05)
    strong, s = smooth_mesh(bumpy, 1.0)
    assert g["passes"] < s["passes"] == passes_for(1.0)
    assert _bumpiness(strong) < _bumpiness(gentle) < _bumpiness(bumpy)
    assert passes_for(0.0) == 1 and passes_for(0.5) == 30


def test_it_reports_how_far_the_surface_moved():
    bumpy = _bumpy_sphere()
    out, info = smooth_mesh(bumpy, 0.5)
    moved = np.linalg.norm(out.vertices - bumpy.vertices, axis=1)
    assert info["max_mm"] == pytest.approx(moved.max(), abs=1e-4)
    assert info["mean_mm"] == pytest.approx(moved.mean(), abs=1e-4)
    assert info["relative_pct"] == pytest.approx(100 * moved.max() / bumpy.extents.max(), abs=1e-3)
    assert 0 < info["mean_mm"] < info["max_mm"] < 0.5


def test_only_corners_move_and_never_along_the_surface():
    bumpy = _bumpy_sphere()
    out, _ = smooth_mesh(bumpy, 1.0)
    assert np.array_equal(out.faces, bumpy.faces) and len(out.vertices) == len(bumpy.vertices)
    # Across the surface (out from the centre here), not along it: the texture stays put.
    shift = out.vertices - bumpy.vertices
    outward = bumpy.vertices / np.linalg.norm(bumpy.vertices, axis=1)[:, None]
    along = np.linalg.norm(shift - (shift * outward).sum(1)[:, None] * outward, axis=1)
    assert along.mean() < 0.25 * np.linalg.norm(shift, axis=1).mean()


def test_sharp_edges_are_kept_and_go_soft_when_not_asked_to_be():
    box = _bumpy_box()
    corners = np.abs(np.abs(box.vertices) - 10).max(axis=1) < 0.2
    kept, info = smooth_mesh(box, 0.5, keep_sharp=True)
    assert info["sharp_edges"] == 96                   # the twelve edges, eight segments each
    assert np.allclose(kept.vertices[corners], box.vertices[corners])
    # Each face is flat again, its edges still where they were.
    assert np.abs(np.abs(kept.vertices).max(axis=1) - 10).max() < 0.1
    soft, info = smooth_mesh(box, 0.5, keep_sharp=False)
    assert info["sharp_edges"] == 0
    assert not np.allclose(soft.vertices[corners], box.vertices[corners], atol=0.2)


def test_bumps_are_not_taken_for_sharp_edges():
    _, info = smooth_mesh(_bumpy_sphere(), 0.5)
    assert info["sharp_edges"] == 0 and info["held_vertices"] == 0


def test_open_borders_are_kept_or_evened_out():
    cap = _bumpy_sphere()
    keep = cap.vertices[:, 2] < 6
    cap.update_faces(np.all(keep[cap.faces], axis=1))
    cap.remove_unreferenced_vertices()
    rim = np.unique(cap.edges_sorted[trimesh.grouping.group_rows(cap.edges_sorted, require_count=1)])
    held, info = smooth_mesh(cap, 0.5, keep_borders=True)
    assert info["border_edges"] > 0 and not info["closed"] and info["volume_change_pct"] is None
    assert np.array_equal(held.vertices[rim], cap.vertices[rim])
    free, _ = smooth_mesh(cap, 0.5, keep_borders=False)
    assert not np.allclose(free.vertices[rim], cap.vertices[rim])
    # Open or not, the surface stays where it sat on average: no shrinking.
    for out in (held, free):
        assert abs(np.linalg.norm(out.vertices, axis=1).mean() - 10.0) < 0.01


def test_a_patch_turned_inside_out_is_held_not_pulled_in():
    """The built-in demo has ten faces turned inside out: their rim must not read as a crease."""
    from engine.demo_model import build_demo_mesh
    demo = build_demo_mesh()
    _, info = smooth_mesh(demo, 0.5)
    assert info["flipped_edges"] > 0
    # Pulled along that rim as a little loop, two corners moved 1.7 mm on this 40 mm ball.
    assert info["max_mm"] < 0.5


def _uneven_sphere(seed=1):
    """A bumpy sphere of uneven triangles, as an AI-made model reduced to a face count has."""
    s = trimesh.creation.icosphere(subdivisions=4, radius=10.0)
    edge = s.edges_unique_length.mean()
    rng = np.random.default_rng(seed)
    out = np.asarray(s.vertices) / 10.0
    slide = rng.normal(0.0, 0.2 * edge, out.shape)
    v = 10.0 * out + slide - (slide * out).sum(1)[:, None] * out
    v *= 10.0 / np.linalg.norm(v, axis=1)[:, None]
    s.vertices = v + v / 10.0 * rng.normal(0.0, 0.1 * edge, (len(v), 1))
    return s


def _folded(mesh):
    """The faces that face away from the faces round them (all that share a corner)."""
    faces = np.asarray(mesh.faces)
    weighted = mesh.face_normals * mesh.area_faces[:, None]
    corners = np.zeros((len(mesh.vertices), 3))
    np.add.at(corners, faces.ravel(), np.repeat(weighted, 3, axis=0))
    round_it = corners[faces].sum(axis=1) - 3 * weighted
    return np.einsum("ij,ij->i", weighted, round_it) < 0


@pytest.mark.parametrize("strength", (0.1, 0.5, 1.0))
def test_smoothing_folds_no_triangle_over(strength):
    """A Hunyuan3D figure of 40,000 faces came back with 17 newly folded over: dark specks."""
    bumpy = _uneven_sphere()
    out, info = smooth_mesh(bumpy, strength)
    assert not (_folded(out) & ~_folded(bumpy)).any()
    assert _bumpiness(out) < _bumpiness(bumpy) and abs(info["volume_change_pct"]) < 0.05


def test_no_corner_is_thrown_far_from_where_it_was():
    """On the same figure one corner, on a short false crease folded back on itself, was pulled
    across the fold: 47 times as far as the others moved."""
    bumpy = _uneven_sphere()
    _, info = smooth_mesh(bumpy, 0.5)
    assert info["max_mm"] < 8 * info["mean_mm"]


def _textured_service():
    mesh = _bumpy_sphere()
    rng = np.random.default_rng(3)
    uv = rng.random((len(mesh.faces), 3, 2)).astype(np.float32)
    rgb = rng.integers(0, 255, (len(mesh.faces), 3)).astype(np.uint8)
    svc = MeshService(autosave=False)
    assert svc._commit(mesh, "load", guard=False, uv=uv, rgb=rgb)["success"]
    return svc


def test_the_service_smooths_keeps_texture_and_colours_and_undo_takes_it_back():
    svc = _textured_service()
    before = svc.current
    vertices, faces = np.array(before.mesh.vertices), np.array(before.mesh.faces)
    uv, rgb = np.array(before.uv), np.array(before.rgb)
    res = svc.smooth(0.5)
    assert res["success"] and res["state_id"] == before.id + 1
    info = res["info"]
    assert info["max_mm"] > 0 and info["mean_mm"] > 0 and abs(info["volume_change_pct"]) < 0.05
    now = svc.current
    assert svc.history[-1]["operation"] == "smooth"
    assert np.array_equal(now.mesh.faces, faces) and not np.allclose(now.mesh.vertices, vertices)
    # Every face keeps its own texture corners and colour, exactly.
    assert np.array_equal(now.uv, uv) and np.array_equal(now.rgb, rgb)
    back = svc.undo()
    assert back["success"] and svc.current.id == before.id
    assert np.array_equal(svc.current.mesh.vertices, vertices)


def test_the_service_keeps_painted_filaments_where_they_were():
    svc = _textured_service()
    assert svc.reduce_colours(4)["success"]
    slots = np.array(svc.current.paint["slots"])
    assert svc.smooth(0.8)["success"]
    assert np.array_equal(svc.current.paint["slots"], slots)


def test_the_service_checks_what_it_is_given():
    svc = _textured_service()
    from engine.validation import ValidationError
    with pytest.raises(ValidationError):
        svc.smooth("lots")
    gentle = svc.smooth(0.0001)                       # clamped to the gentlest, one pass
    assert gentle["success"] and gentle["info"]["passes"] == 1
