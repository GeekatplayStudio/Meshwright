"""Painting starts from a density that fits the strand limit, and the person raises it from there."""
import numpy as np
import pytest
import trimesh

from engine import fur
from engine.service import MeshService, ServiceError

pytest.importorskip("manifold3d")


@pytest.fixture(autouse=True)
def five_thousand(monkeypatch):
    """These tests were measured against a 5,000-strand limit; the rule is the same at any limit."""
    monkeypatch.setattr(fur, "MAX_STRANDS", 5000)

DENSE = {"style": "bumps", "root_mm": .3, "tip_mm": .2, "length_mm": .5}


def service(tmp_path, size=60.0):
    mesh = trimesh.creation.box((size, size, size))
    mesh.apply_translation((0, 0, size / 2))
    path = tmp_path / "box.stl"
    mesh.export(path)
    svc = MeshService(log=lambda *a, **k: None, autosave=False)
    svc.remember_saves = False
    svc.load(str(path))
    return svc


@pytest.mark.parametrize("remaining, cm2, density", [
    (5000, 100, 50), (5000, 793.7, 6.2), (1400, 36, 38), (5000, 36, 130), (3, 1000, None),
    (0, 10, None), (-5, 10, None), (5, 0, None)])
def test_the_density_that_fits_is_rounded_down_to_two_figures(remaining, cm2, density):
    got = fur.fitting_density(remaining, cm2)
    assert got == density
    if got is not None:
        assert round(cm2 * got) <= remaining


def test_too_many_strands_names_the_area_and_the_density_that_fits():
    mesh = trimesh.creation.box((100, 100, 100))
    owners = (mesh.face_normals[:, 2] > .9).astype(int)
    with pytest.raises(fur.TooManyStrands, match="Too many strands: Top would have 10,000.*Lower How dense to 50") as err:
        fur.plan(mesh, owners, [{"id": 1, "name": "Top", "density": 100}])
    assert (err.value.area_id, err.value.density) == (1, 50)


def test_hair_over_the_limit_says_the_density_that_fits_too():
    mesh = trimesh.creation.box((20, 20, 20))
    owners = (mesh.face_normals[:, 0] > .9).astype(int)
    with pytest.raises(fur.TooManyStrands) as err:
        fur.plan(mesh, owners, [{"id": 1, "style": "hair"}], max_strands=2)
    assert err.value.density == pytest.approx(.5)          # 4 cm², 2 strands


def test_the_window_preview_lowers_an_area_to_what_fits_and_says_so(tmp_path):
    svc = service(tmp_path)
    area = dict(DENSE, side="+z", density=200)              # 36 cm² at 200: 7,200 strands
    with pytest.raises(ServiceError, match="Lower How dense to 130"):
        svc.fur_preview([area])
    res = svc.fur_preview([area], fit=True)
    assert res["success"] and res["fitted"] == [{"index": 0, "density": 130}]
    assert res["limit"] == 5000 and 0 < res["strands"] <= 5000
    assert "set to 130 strands per cm" in res["warnings"][0]


def test_only_the_area_that_overflows_is_lowered(tmp_path):
    svc = service(tmp_path)
    first = dict(DENSE, side="+z", density=100)             # 3,600 of 5,000
    second = dict(DENSE, side="+x", density=100)            # 3,600 more, 1,400 left
    res = svc.fur_preview([first, second], fit=True)
    assert res["fitted"] == [{"index": 1, "density": 38}]
    assert res["strands"] <= 5000


def test_a_fitting_draft_is_not_changed(tmp_path):
    svc = service(tmp_path)
    res = svc.fur_preview([dict(DENSE, side="+z", density=10)], fit=True)
    assert "fitted" not in res and res["strands"] == res["areas"][0]["count"] == 360


def test_when_earlier_areas_use_every_strand_it_says_lower_those(tmp_path):
    svc = service(tmp_path, size=120)
    full = dict(DENSE, side="+z", density=float(np.ceil(5000 / 144)))      # 144 cm²: just over 5,000
    with pytest.raises(ServiceError, match="Lower How dense to 34"):
        svc.fur_preview([full])
    with pytest.raises(fur.TooManyStrands, match="before it use them all"):
        fur.plan(svc.current.mesh, np.where(svc.current.mesh.face_normals[:, 2] > .9, 1,
                                             np.where(svc.current.mesh.face_normals[:, 0] > .9, 2, 0)),
                 [{"id": 1, "density": 5000 / 144}, {"id": 2, "density": 1}])
