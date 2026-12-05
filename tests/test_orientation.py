"""Faces turned the wrong way and pieces inside out: found by the model check, put right by Repair."""
import numpy as np
import trimesh

from engine import orientation as O
from engine.mesh_analysis import analyze_mesh
from engine.mesh_repair import repair_mesh


def _issue(analysis, iid):
    return next((i for i in analysis["issues"] if i["id"] == iid), None)


def _two_boxes(flip_second=True):
    a = trimesh.creation.box(extents=(10, 10, 10))
    b = trimesh.creation.box(extents=(4, 4, 4))
    b.apply_translation((20, 0, 0))
    if flip_second:
        b.invert()
    return trimesh.util.concatenate([a, b])


def _hollow_box():
    """A box with a cavity: the inner wall points into the cavity, as it should."""
    outer = trimesh.creation.box(extents=(20, 20, 20))
    inner = trimesh.creation.box(extents=(10, 10, 10))
    inner.invert()
    return trimesh.util.concatenate([outer, inner])


def test_one_inside_out_piece_among_several_is_found_and_pointed_at():
    mesh = _two_boxes()
    assert mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0   # the total hides it
    a = analyze_mesh(mesh)
    issue = _issue(a, "inside_out")
    assert issue and issue["count"] == 1 and issue["severity"] == "warning"
    assert issue["location"] and np.allclose(issue["location"]["center"][0], 20, atol=2.5)
    assert a["stats"]["inside_out_shells"] == 1 and a["stats"]["inverted_normals"] is False
    assert _issue(a, "inverted") is None


def test_repair_turns_the_inside_out_piece_the_right_way_out():
    fixed, report = repair_mesh(_two_boxes())
    assert _issue(report["after"], "inside_out") is None
    assert np.isclose(fixed.volume, 1000 + 64)
    assert any("inside-out piece" in f["description"] for f in report["fixes"])


def test_the_inner_wall_of_a_hollow_part_is_not_called_inside_out():
    mesh = _hollow_box()
    a = analyze_mesh(mesh)
    assert _issue(a, "inside_out") is None and _issue(a, "inverted") is None
    fixed, _ = repair_mesh(mesh)
    assert np.isclose(fixed.volume, 8000 - 1000)                # the cavity is still a cavity


def test_a_patch_of_reversed_faces_is_counted_and_located():
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=10)
    up = np.flatnonzero(mesh.triangles_center[:, 2] > 8.5)       # a cap on top
    faces = mesh.faces.copy()
    faces[up] = faces[up][:, ::-1]
    mesh = trimesh.Trimesh(mesh.vertices, faces, process=False)
    assert not mesh.is_winding_consistent

    a = analyze_mesh(mesh)
    issue = _issue(a, "winding")
    assert issue["count"] == len(up)
    assert issue["location"]["center"][2] > 8
    assert np.array_equal(np.flatnonzero(O.wrong_way_faces(mesh)), up)

    fixed, report = repair_mesh(mesh)
    assert fixed.is_winding_consistent and fixed.volume > 0
    assert any(f"Turned {len(up):,} wrong-way faces" in f["description"] for f in report["fixes"])


def test_an_open_model_turned_inside_out_is_reported():
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=10)
    keep = np.ones(len(mesh.faces), bool)
    keep[0] = False                                              # one small hole
    mesh = trimesh.Trimesh(mesh.vertices, mesh.faces[keep][:, ::-1], process=False)
    assert not mesh.is_watertight
    a = analyze_mesh(mesh)
    assert _issue(a, "inverted") is not None
    assert _issue(a, "inside_out") is None                        # said once, not twice


def test_a_sound_model_has_no_orientation_findings():
    a = analyze_mesh(_two_boxes(flip_second=False))
    for iid in ("winding", "inverted", "inside_out"):
        assert _issue(a, iid) is None
    assert a["stats"]["body_count"] == 2
