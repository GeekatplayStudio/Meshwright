"""What a second review of fur found (2.30.2): units as typed, strands near a rim, speed when
spacings differ, whole bristle grids, malformed colour limits and brush points off the model."""
import time

import numpy as np
import pytest
import trimesh

from engine import fur
from engine.service import MeshService, ServiceError

pytest.importorskip("manifold3d")


def service(tmp_path, mesh, name="m.stl"):
    path = tmp_path / name
    mesh.export(path)
    svc = MeshService(log=lambda *a, **k: None, autosave=False)
    svc.remember_saves = False
    svc.load(str(path))
    return svc


def standing_box(size=20.0):
    mesh = trimesh.creation.box((size, size, size))
    mesh.apply_translation((0, 0, size / 2))
    return mesh


@pytest.mark.parametrize("unit", ["MM", " cm", "Cm", None, ""])
def test_a_unit_written_any_way_is_kept_as_cost_and_print_check_read_it(tmp_path, unit):
    svc = service(tmp_path, standing_box())
    svc.add_fur({"side": "+z", "style": "porcupine", "density": 2}, unit)
    assert svc.current.fur["scale_unit"] in ("mm", "cm")
    assert svc.estimate_cost()["success"]
    assert svc.filament_changes()["success"]
    assert svc.printability()["success"]
    svc.add_fur({"side": "+x", "style": "bumps", "density": 2}, (unit or "mm").upper())


def test_strands_near_the_rim_of_a_sloping_side_stay_above_the_plate(tmp_path):
    cone = trimesh.creation.cone(radius=20, height=20, sections=96)
    cone.apply_translation((0, 0, -cone.bounds[0, 2]))
    svc = service(tmp_path, cone, "cone.stl")
    for root in (1.2, 6):
        svc.apply_fur([{"side": "+z", "angle": 80, "style": "porcupine", "density": 30, "root_mm": root,
                        "tip_mm": .4, "length_mm": 3, "seed": 3}])
        assert svc._fur_metrics(svc.current)["below_mm"] == pytest.approx(0, abs=1e-6)


def test_one_sparse_even_area_does_not_slow_a_dense_one(tmp_path):
    svc = service(tmp_path, standing_box(30))
    dense = {"side": "+x", "style": "bumps", "density": 500, "root_mm": .3, "tip_mm": .2, "length_mm": .5}
    sparse = {"side": "+z", "style": "porcupine", "density": .1, "spread": 0}
    start = time.perf_counter()
    counts = [a["count"] for a in svc.fur_preview([sparse, dense])["areas"]]
    assert counts[1] == 4500 and time.perf_counter() - start < 3


def test_long_bridge_hair_is_checked_quickly(tmp_path):
    svc = service(tmp_path, standing_box(60))
    hair = {"side": "+x", "style": "hair", "density": 120}
    start = time.perf_counter()
    count = svc.fur_preview([hair], shape=True)["areas"][0]["count"]
    assert count > 3000 and time.perf_counter() - start < 4        # was 12 s with Manifold's decompose


@pytest.mark.parametrize("radius", [9, 10, 13])
def test_a_bristle_grid_is_kept_whole_not_cut_at_one_edge(radius):
    top = trimesh.creation.cylinder(radius=radius, height=10, sections=64)
    top.apply_translation((0, 0, 5))
    owners = (top.face_normals[:, 2] > .99).astype(int)
    roots = fur.plan(top, owners, [{"id": 1, "style": "toothbrush", "density": 25, "root_mm": 1, "tip_mm": 1}])[0]["roots"]
    grid, _ = fur._grid(top.vertices[top.faces[owners == 1]], top.face_normals[owners == 1], 2.0, 5000)
    assert len(roots) == len(grid)
    assert np.allclose(roots[:, :2].mean(axis=0), 0, atol=.05)


@pytest.mark.parametrize("only, message", [
    ({"filament": 99}, "filament from 1 to"), ({"filament": True}, "filament from 1 to"),
    ({"swatches": 5}, "list of numbers"), ({"swatches": [None]}, "list of numbers"),
    ({"hue": {"a": 1}}, "start and an end"), ({"brightness": [float("nan"), 5]}, "start and an end")])
def test_a_malformed_colour_limit_is_refused_in_plain_words(tmp_path, only, message):
    mesh = standing_box()
    mesh.visual.face_colors = np.where(mesh.triangles_center[:, :1] > 0, [200, 30, 30, 255], [30, 30, 200, 255])
    svc = service(tmp_path, mesh, "painted.ply")
    svc.reduce_colours(2)
    with pytest.raises(ServiceError, match=message):
        svc.fur_preview([{"style": "porcupine", "density": 2, "only": only}])


def test_a_brush_point_off_the_model_selects_nothing(tmp_path):
    svc = service(tmp_path, standing_box())
    with pytest.raises(ServiceError, match="No faces matched"):
        svc.fur_preview([{"style": "porcupine", "points": [[1e9, 0, 0]], "radius_mm": .5}])
    # A point on a face bigger than its disc still takes that face.
    assert svc.fur_preview([{"style": "porcupine", "density": 2, "points": [[3, 3, 20]], "radius_mm": .5}])["success"]


def test_save_is_checked_as_far_as_it_builds_before_asking_for_a_name(tmp_path):
    svc = service(tmp_path, standing_box())
    assert svc.check_fur([{"side": "+z", "style": "porcupine", "density": 2}])["rows"][0]["count"] > 0
    with pytest.raises(ServiceError, match="No fur is applied"):
        svc.check_fur()


def test_a_paint_over_limit_that_leaves_nothing_says_so(tmp_path):
    mesh = standing_box()
    mesh.visual.face_colors = np.where(mesh.triangles_center[:, :1] > 0, [200, 30, 30, 255], [30, 30, 200, 255])
    svc = service(tmp_path, mesh, "painted.ply")
    svc.reduce_colours(2)
    right = svc.current.mesh.face_normals[:, 0] > .99
    other = 3 - int(np.bincount(svc.current.paint["slots"][right]).argmax())
    with pytest.raises(ServiceError, match="choose Any colour under On colour"):
        svc.fur_preview([{"side": "+x", "style": "porcupine", "density": 2, "only": {"filament": other}}])
