"""Bridge hair must survive as separate, attached, layer-aligned 3MF parts."""
import json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import pytest
import trimesh

from engine import fur
from engine.service import MeshService, ServiceError


def box():
    return trimesh.creation.box(extents=(10, 10, 10))


def patch(mesh, axis=0, sign=1, **settings):
    owners = (mesh.face_normals[:, axis] * sign > .72).astype(int)
    return fur.plan(mesh, owners, [{"id": 1, "style": "hair", **settings}])[0]


def load(tmp_path, mesh):
    path = tmp_path / "hair.stl"
    mesh.export(path)
    svc = MeshService()
    svc.load(str(path))
    return svc


@pytest.mark.parametrize(("axis", "sign"), [(0, 1), (0, -1), (1, 1), (1, -1)])
def test_horizontal_lines_at_layer_centres(axis, sign):
    mesh = box().apply_translation([7, 3, 22])
    p = patch(mesh, axis, sign, first_layer_mm=.28, layer_mm=.16, length_mm=35)
    assert len(p["roots"]) == 25
    np.testing.assert_allclose(p["tips"] - p["roots"], np.tile(np.eye(3)[axis] * sign * 35, (25, 1)))
    levels = (p["roots"][:, 2] - 17 - .28) / .16 - .5
    np.testing.assert_allclose(levels, np.round(levels))
    assert np.diff(np.unique(levels)).min() >= 2
    assert p["wall"][0, 2] == 17
    assert p["wall"][1, 2] > p["tips"][:, 2].max()
    assert np.allclose(p["tips"][:, axis], p["wall"][int(sign < 0), axis])


def test_curved_patch_is_attached_and_the_wall_is_separate():
    pytest.importorskip("manifold3d")
    mesh = trimesh.creation.cylinder(radius=10, height=15, sections=48)
    p = patch(mesh)
    assert 0 < p["span_mm"][0] < p["span_mm"][1] == 20
    bars, wall = fur.printable_parts(mesh, [p], 1)[1]
    body = fur.body_solid(mesh, 1)
    assert len(bars.decompose()) == len(p["roots"])
    assert abs((body ^ bars).volume()) < 1e-6
    assert abs((wall ^ bars).volume()) < 1e-6
    assert len((body + bars + wall).decompose()) == 1
    # A boolean union of exactly coplanar triangles is sensitive to rounding.
    # Check all roots after float32 conversion, independently of the connecting wall.
    import manifold3d as m
    v, f = fur.arrays(bars)
    printed = m.Manifold(m.Mesh(vert_properties=v.copy(), tri_verts=f.copy()))
    assert len((body + printed.translate([-.00001, 0, 0])).decompose()) == 1
    assert len((body + printed.translate([.001, 0, 0])).decompose()) == len(p["roots"]) + 1


@pytest.mark.parametrize("settings", [{"layer_mm": 0}, {"line_mm": .2, "layer_mm": .2},
                                      {"length_mm": 61}, {"first_layer_mm": -.2}])
def test_invalid_profile_rejected(settings):
    with pytest.raises(ValueError):
        patch(box(), **settings)


def test_bad_patch_layer_mismatch_and_density_cap():
    mesh = box()
    with pytest.raises(ValueError, match="upright"):
        patch(mesh, axis=2)
    with pytest.raises(ValueError, match="Too many"):
        fur.plan(mesh, (mesh.face_normals[:, 0] > .9).astype(int), [{"id": 1, "style": "hair"}], max_strands=2)
    owners = np.where(mesh.face_normals[:, 0] > .9, 1, np.where(mesh.face_normals[:, 0] < -.9, 2, 0))
    with pytest.raises(ValueError, match="same layer"):
        fur.plan(mesh, owners, [{"id": 1, "style": "hair"}, {"id": 2, "style": "hair", "layer_mm": .16}])


@pytest.mark.parametrize(("x", "message"), [(15, "blocked"), (25.5, "wall")])
def test_obstacle_rejected_in_preview_and_export(tmp_path, x, message):
    pytest.importorskip("manifold3d")
    obstacle = trimesh.creation.box(extents=(1, 8, 8)).apply_translation([x, 0, 0])
    svc = load(tmp_path, trimesh.util.concatenate([box(), obstacle]))
    areas = [{"side": "+x", "style": "hair", "points": [[5, 0, 0]], "radius_mm": 5}]
    path = tmp_path / "blocked.3mf"
    with pytest.raises(ServiceError, match=message):
        svc.fur_preview(areas)
    with pytest.raises(ServiceError, match=message):
        svc.export_fur(str(path), areas)
    assert not path.exists()


def test_mixed_3mf_names_slots_layer_height_and_volume(tmp_path):
    pytest.importorskip("manifold3d")
    svc = load(tmp_path, box().apply_scale(.1))
    areas = [{"side": "+x", "style": "hair", "name": "Mane", "line_mm": .48, "length_mm": 15},
             {"side": "+z", "style": "bumps", "name": "Crown"}]
    svc.apply_fur(areas, "cm")
    preview = svc.fur_preview(shape=True)
    hair = preview["shape"][0]
    assert hair["height"] == pytest.approx(.02)
    assert hair["width"] == pytest.approx(.048)
    assert hair["wall"][0][0] == pytest.approx(2)
    path = tmp_path / "hair.3mf"
    saved = svc.export_fur(str(path))
    assert saved["areas"] == preview["areas"]
    with ZipFile(path) as archive:
        cfg = ET.fromstring(archive.read("Metadata/model_settings.config"))
        rows = [{e.get("key"): e.get("value") for e in part} for part in cfg.iter("part")]
        assert [(r["name"], r["extruder"]) for r in rows] == [
            ("Body", "1"), ("Mane", "2"), ("Mane - Cut away wall", "2"), ("Crown", "3")]
        model = ET.fromstring(archive.read("3D/3dmodel.model"))
        assert model.find("./{*}metadata[@name='Application']").text.startswith("Meshwright-")
        settings = json.loads(archive.read("Metadata/project_settings.config"))
        assert settings == {"filament_colour": ["#B9BEC6", "#975D3B", "#975D3B"]}
        for part in model.findall(".//{*}mesh")[1:3]:
            assert {t.get("paint_color") for t in part.findall(".//{*}triangle")} == {"8"}

        def read_part(index):
            obj = model.findall(".//{*}mesh")[index]
            v = [[float(e.get(k)) for k in "xyz"] for e in obj.findall(".//{*}vertex")]
            f = [[int(e.get(k)) for k in ("v1", "v2", "v3")] for e in obj.findall(".//{*}triangle")]
            return trimesh.Trimesh(v, f, process=False)
        bars, wall = read_part(1), read_part(2)
        assert bars.is_volume and wall.is_volume
        assert bars.volume == pytest.approx(len(hair["roots"]) * .48 * .2 * 15, rel=1e-5)
        assert wall.volume == pytest.approx(saved["areas"][0]["wall_mm3"], rel=1e-5)
        assert wall.bounds[0, 2] == pytest.approx(-5)
        assert bars.bounds[1, 0] == pytest.approx(wall.bounds[0, 0])


def test_narrow_obstacle_cannot_notch_a_single_line():
    pytest.importorskip("manifold3d")
    mesh = box()
    p = patch(mesh)
    root = p["roots"][0]
    chip = trimesh.creation.box(extents=(.3, .1, .1)).apply_translation(root + [5, .17, 0])
    with pytest.raises(ValueError, match="blocked"):
        fur.printable_parts(trimesh.util.concatenate([mesh, chip]), [p], 1)


def test_two_hair_areas_share_layer_schedule_and_keep_independent_walls(tmp_path):
    pytest.importorskip("manifold3d")
    svc = load(tmp_path, box())
    svc.add_fur({"side": "+x", "name": "Mane", "style": "hair", "length_mm": 10})
    svc.add_fur({"side": "-x", "name": "Tail", "style": "hair", "length_mm": 35})
    preview = svc.fur_preview(shape=True)
    assert [a["filament"] for a in preview["areas"]] == [2, 3]
    assert preview["shape"][0]["wall"][0][0] == 15
    assert preview["shape"][1]["wall"][1][0] == -40
    assert len(svc.undo()["fur_recipe"]["areas"]) == 1
    svc.redo()
    assert svc.fur_preview(shape=True)["shape"] == preview["shape"]
