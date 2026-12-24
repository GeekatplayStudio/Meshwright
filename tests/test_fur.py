import numpy as np
import pytest
import trimesh

from engine.fur import plan


def fixture_mesh():
    mesh = trimesh.creation.box(extents=(10, 10, 10))
    owners = np.zeros(len(mesh.faces), dtype=int)
    # The two faces on the +Z side are one assigned region.
    owners[np.isclose(mesh.triangles_center[:, 2], 5)] = 1
    return mesh, owners


def area(density=1, **kw):
    return dict({"id": 1, "style": "porcupine", "length_mm": 2, "root_mm": 1, "tip_mm": .4,
                "density": density, "seed": 7}, **kw)


def test_deterministic_and_masked_to_assigned_faces():
    mesh, owners = fixture_mesh()
    a = plan(mesh, owners, [area()])
    b = plan(mesh, owners, [area()])
    assert len(a) == 1 and a[0]["id"] == 1
    np.testing.assert_array_equal(a[0]["roots"], b[0]["roots"])
    np.testing.assert_array_equal(a[0]["tips"], b[0]["tips"])
    assert len(a[0]["roots"]) == a[0]["requested"] > 0
    assert np.allclose(a[0]["roots"][:, 2], 5)


def test_density_scales_with_area():
    mesh, owners = fixture_mesh()
    low = plan(mesh, owners, [area(1)])[0]["requested"]
    high = plan(mesh, owners, [area(2)])[0]["requested"]
    assert high == 2 * low


@pytest.mark.parametrize("changes", [{"density": -1}, {"density": float("nan")},
                                      {"style": "invalid"}])
def test_invalid_area_rejected(changes):
    mesh, owners = fixture_mesh()
    with pytest.raises(ValueError):
        plan(mesh, owners, [area(**changes)])


def test_unknown_owner_and_cap_rejected():
    mesh, owners = fixture_mesh()
    with pytest.raises(ValueError):
        plan(mesh, owners, [dict(area(), id=2)])
    with pytest.raises(ValueError):
        plan(mesh, owners, [area(100)], max_strands=1)


def service(tmp_path):
    from engine.service import MeshService
    path = tmp_path / "box.stl"
    fixture_mesh()[0].export(path)
    svc = MeshService()
    svc.load(str(path))
    return svc


def test_preview_and_multipart_export(tmp_path):
    pytest.importorskip("manifold3d")
    from xml.etree import ElementTree
    from zipfile import ZipFile

    svc = service(tmp_path)
    areas = [{"side": "+z", "name": "Spikes"}, {"side": "+z", "style": "toothbrush", "density": 16, "name": "Brush"},
             {"side": "+x", "style": "bumps", "name": "Bumps"}]
    preview = svc.fur_preview(areas, shape=True)
    assert [a["name"] for a in preview["areas"]] == ["Brush", "Bumps"]
    assert preview["areas"][0]["count"] == 16
    assert len(np.unique(np.array(preview["shape"][0]["roots"])[:, 0])) == 4
    path = tmp_path / "fur.3mf"
    result = svc.export_fur(str(path), areas)
    assert result["areas"] == preview["areas"]
    assert result["state_id"] == preview["state_id"]
    with ZipFile(path) as archive:
        cfg = ElementTree.fromstring(archive.read("Metadata/model_settings.config"))
        rows = [{e.get("key"): e.get("value") for e in node} for node in cfg.iter("part")]
        assert [(r["name"], r["extruder"]) for r in rows] == [("Body", "1"), ("Brush", "2"), ("Bumps", "3")]


def test_brush_and_units(tmp_path):
    svc = service(tmp_path)
    a = {"points": [[0, 0, 5]], "radius_mm": 30, "density": .1, "length_mm": 5}
    p = svc.fur_preview([a], "cm", shape=True)["shape"][0]
    np.testing.assert_allclose(np.linalg.norm(np.array(p["tips"]) - p["roots"], axis=1), .5)


def test_solid_quills_meet_body_without_shared_volume():
    m = pytest.importorskip("manifold3d")
    from engine.fur import arrays, printable_parts
    mesh, owners = fixture_mesh()
    plans = plan(mesh, owners, [area(12)])
    [[quill]] = printable_parts(mesh, plans, 1).values()
    vertices, faces = arrays(quill)
    body = m.Manifold.cube((10, 10, 10), True)
    quills = m.Manifold(m.Mesh(vert_properties=vertices.copy(), tri_verts=faces.copy()))
    assert quills.volume() > 0
    assert abs((quills ^ body).volume()) < 1e-6
    assert len((quills + body).decompose()) == 1


def test_invalid_selection_does_not_write(tmp_path):
    from engine.service import ServiceError
    svc = service(tmp_path)
    path = tmp_path / "bad.3mf"
    for spec in [{"side": "back"}, {"style": "hair", "side": "+z"}, {"part": 0}, {"only": {"filament": 1}},
                 {"style": "toothbrush"}, {"root_mm": 0}, {"denisty": 3}]:
        with pytest.raises(ServiceError):
            svc.export_fur(str(path), [spec])
        assert not path.exists()


def test_apply_undo_park_restore_and_clear(tmp_path):
    from engine.service import ServiceError

    svc = service(tmp_path)
    original = svc.current
    areas = [{"name": "Mane", "side": "+z", "density": 1}]
    saved = svc.apply_fur(areas, "cm", original.id)
    areas[0]["name"] = "Not applied"
    assert svc.list_fur()["areas"][0]["name"] == "Mane"
    assert svc.current.mesh is original.mesh
    with pytest.raises(ServiceError):
        svc.apply_fur([], "mm", original.id)
    assert svc.current.id == saved["state_id"]
    assert "fur_recipe" not in svc.undo()
    assert svc.redo()["fur_recipe"]["scale_unit"] == "cm"
    svc.add_fur({"name": "Tail", "side": "+x", "density": 1})
    svc.park(str(tmp_path / "parked"))
    assert len(svc.unpark(preview=False)["fur_recipe"]["areas"]) == 2
    assert svc.fur_preview()["areas"][0]["requested"] == 100
    assert svc.remove_fur(1)["areas"][0]["name"] == "Tail"
    assert svc.remove_fur(1)["areas"] == []
    assert svc.undo()["fur_recipe"]["areas"][0]["name"] == "Tail"


def test_later_stroke_only_replaces_repainted_faces(tmp_path):
    svc = service(tmp_path)
    mesh = svc.current.mesh
    top = mesh.triangles_center[mesh.face_normals[:, 2] > .99].tolist()
    a = {"name": "A", "density": 10, "strokes": [{"points": top, "radius_mm": .1, "order": 1},
                                                 {"points": top[:1], "radius_mm": .1, "order": 3}]}
    b = {"name": "B", "side": "+z", "order": 2, "density": 10}
    svc.apply_fur([a, b])
    assert [row["requested"] for row in svc.fur_preview()["areas"]] == [5, 5]
    a["strokes"].pop()
    assert [row["name"] for row in svc.fur_preview([a, b])["areas"]] == ["B"]
    assert len(svc.fur_preview()["areas"]) == 2


def _nearest(points):
    from scipy.spatial import cKDTree
    return cKDTree(points).query(points, k=2)[0][:, 1]


def big_top():
    mesh = trimesh.creation.box(extents=(60, 60, 10))
    owners = np.zeros(len(mesh.faces), dtype=int)
    owners[np.isclose(mesh.triangles_center[:, 2], 5)] = 1
    return mesh, owners


def test_even_placement_keeps_strands_apart_and_still_places_them_all():
    mesh, owners = big_top()
    spec = area(4, root_mm=.6, tip_mm=.4)                  # 144 strands, 5 mm apart on an even grid
    even = plan(mesh, owners, [dict(spec, spread=0)])[0]
    loose = plan(mesh, owners, [dict(spec, spread=1)])[0]
    pitch = (100 / 4) ** .5
    assert len(even["roots"]) == even["requested"] == len(loose["roots"])
    assert _nearest(even["roots"]).min() >= .7 * pitch - 1e-6
    assert _nearest(loose["roots"]).min() < .5 * pitch     # random ones bunch up somewhere
    assert np.std(_nearest(even["roots"])) < np.std(_nearest(loose["roots"]))


def test_length_variation_shortens_without_moving_any_strand():
    mesh, owners = big_top()
    same = plan(mesh, owners, [area(2)])[0]
    varied = plan(mesh, owners, [area(2, vary=.5)])[0]
    np.testing.assert_array_equal(same["roots"], varied["roots"])
    lengths = np.linalg.norm(varied["tips"] - varied["roots"], axis=1)
    assert lengths.max() <= 2 + 1e-9 and lengths.min() >= 1 - 1e-9
    assert lengths.std() > .1
    np.testing.assert_allclose(np.linalg.norm(same["tips"] - same["roots"], axis=1), 2)
    again = plan(mesh, owners, [area(2, vary=.5)])[0]
    np.testing.assert_array_equal(again["tips"], varied["tips"])


def test_bristle_grid_jitters_off_the_grid_but_stays_on_the_patch():
    mesh, owners = big_top()
    spec = area(4, style="toothbrush", root_mm=1, tip_mm=1, length_mm=5)
    grid = plan(mesh, owners, [spec])[0]["roots"]
    loose = plan(mesh, owners, [dict(spec, spread=1)])[0]["roots"]
    assert np.ptp(_nearest(grid)) < 1e-6                    # an even grid: every neighbour equally near
    assert np.ptp(_nearest(loose)) > 1
    assert np.all(np.abs(loose[:, :2]) <= 30 + 1e-6) and np.allclose(loose[:, 2], 5)


@pytest.mark.parametrize("changes", [{"spread": -.1}, {"spread": 1.5}, {"vary": 2}, {"vary": "a"}])
def test_placement_and_variation_out_of_range_are_refused(changes):
    mesh, owners = fixture_mesh()
    with pytest.raises(ValueError, match="Placement|Length variation"):
        plan(mesh, owners, [area(**changes)])
