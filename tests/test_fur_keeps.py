"""Fur on real-shaped models: an open model is refused at once, fur survives the fixes that
leave the model in place, strands never go under the plate, and big counts stay quick."""
import numpy as np
import pytest
import trimesh

from engine.service import MeshService, ServiceError

pytest.importorskip("manifold3d")


def sphere_service(tmp_path, mesh=None):
    lines = []
    path = tmp_path / "ball.stl"
    (mesh if mesh is not None else trimesh.creation.icosphere(subdivisions=4, radius=20)).export(path)
    svc = MeshService(log=lambda m, level="info": lines.append((level, m)), autosave=False)
    svc.load(str(path))
    return svc, lines


def open_ball():
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=20)
    mesh.update_faces(np.arange(len(mesh.faces)) > 5)       # a hole of six faces
    mesh.remove_unreferenced_vertices()
    assert not mesh.is_watertight
    return mesh


TOP = {"side": "+z", "angle": 60, "style": "porcupine", "density": 2, "length_mm": 4}


def test_open_model_is_refused_at_preview_and_apply_in_plain_words(tmp_path):
    svc, _ = sphere_service(tmp_path, open_ball())
    for call in (lambda: svc.fur_preview([TOP]), lambda: svc.apply_fur([TOP])):
        with pytest.raises(ServiceError, match="not a closed solid yet.*Press Repair first"):
            call()
    assert svc.list_fur()["areas"] == []


def test_fuzzy_skin_needs_no_closed_body(tmp_path):
    svc, _ = sphere_service(tmp_path, open_ball())
    assert svc.fur_preview([{"side": "+x", "style": "fuzzy"}])["success"]


def test_manifold_that_raises_on_an_open_model_reads_as_repair_first(monkeypatch):
    # Manifold 4 raises from the constructor where Manifold 3 returned a status.
    import manifold3d

    from engine import fur

    class Refused(Exception):
        pass

    def refuse(*a, **k):
        raise Refused("Not manifold")

    monkeypatch.setattr(manifold3d, "Manifold", refuse)
    with pytest.raises(ValueError, match="not a closed solid yet"):
        fur.body_solid(trimesh.creation.box(), 1.0)


def test_apply_with_no_list_is_a_plain_refusal(tmp_path):
    svc, _ = sphere_service(tmp_path)
    with pytest.raises(ServiceError, match="fur areas"):
        svc.apply_fur(None)


def test_fur_is_kept_through_simplify_and_still_costs(tmp_path):
    svc, lines = sphere_service(tmp_path)
    svc.apply_fur([TOP])
    before = svc.estimate_cost()["estimate"]["fur"]["volume_mm3"]
    result = svc.simplify(0.5)
    assert result["success"] and result.get("fur_recipe")
    assert [a["side"] for a in svc.list_fur()["areas"]] == ["+z"]
    after = svc.estimate_cost()["estimate"]["fur"]["volume_mm3"]
    assert after == pytest.approx(before, rel=0.25)          # the same strands on a coarser ball
    assert not any("were removed" in m for _, m in lines)


@pytest.mark.parametrize("edit", ["rotate", "fix_scale"])
def test_an_edit_that_moves_the_model_removes_fur_says_so_and_undo_brings_it_back(tmp_path, edit):
    svc, lines = sphere_service(tmp_path)
    svc.apply_fur([TOP])
    if edit == "rotate":
        svc.rotate([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
    else:
        svc.fix_scale(factor=2.0)
    assert svc.list_fur()["areas"] == []
    assert any(level == "warn" and "were removed" in m and "Undo" in m for level, m in lines)
    svc.undo()
    assert len(svc.list_fur()["areas"]) == 1


def test_the_place_says_whether_a_fur_draft_still_fits(tmp_path):
    # The Fur and hair panel keeps an unapplied draft while the model stays where it was.
    svc, _ = sphere_service(tmp_path)
    loaded = svc.list_fur()  # nothing applied
    assert loaded["areas"] == []
    first = svc.simplify(0.8)["place"]
    assert svc.apply_fur([TOP])["place"] == first             # fur and paint steps leave it in place
    assert svc.repair(force=True)["place"] == first
    turned = svc.rotate([[1, 0, 0], [0, 0, -1], [0, 1, 0]])["place"]
    assert turned != first
    assert svc.undo()["place"] == first                       # back where the draft was made


def test_whole_model_fur_leaves_the_underside_bare(tmp_path):
    svc, _ = sphere_service(tmp_path)
    res = svc.fur_preview([{"style": "porcupine", "density": 3, "length_mm": 6}], shape=True)
    lowest = min(min(r[2], t[2]) for s in res["shape"] for r, t in zip(s["roots"], s["tips"]))
    assert lowest >= -20 - 1e-6                              # not below the ball's own bottom
    assert any("below the plate were left off" in w for w in res["warnings"])
    svc.apply_fur([{"style": "porcupine", "density": 3, "length_mm": 6}])
    report = svc.printability()["report"]
    assert "fur_bed" not in {i["id"] for i in report["issues"]}


def test_quill_heights_match_manifold_pieces_and_stay_quick():
    import time

    import manifold3d as m

    from engine.fur_print import _heights

    quills = [m.Manifold.cylinder(2 + i % 5, .6, .2, 8).translate((i % 40 * 2.0, i // 40 * 2.0, i % 7))
              for i in range(1200)]
    solid = m.Manifold.batch_boolean(quills, m.OpType.Add)
    started = time.perf_counter()
    heights = sorted(_heights(solid))
    took = time.perf_counter() - started
    expected = sorted((p.bounding_box()[2], p.bounding_box()[5]) for p in solid.decompose())
    assert len(heights) == len(expected) == 1200
    np.testing.assert_allclose(heights, expected, atol=1e-5)
    assert took < 2.0
