"""
Fix scale: a model made in centimetres, metres or inches, read as millimetres.

The guess has to be the same one the wall check makes, the fix has to change only the
size (faces, colours and texture coordinates exactly as they were), and Undo has to put
it back.
"""
import numpy as np
import pytest
import trimesh

from engine import units as U
from engine.service import MeshService, ServiceError


@pytest.fixture
def service():
    svc = MeshService(autosave=False)
    yield svc
    svc.close()


def _write(tmp_path, extents, name="model.ply", colours=True):
    box = trimesh.creation.box(extents=extents)
    for _ in range(2):
        box = box.subdivide()
    if colours:
        rgba = np.tile(np.array([30, 60, 200, 255], dtype=np.uint8), (len(box.vertices), 1))
        rgba[box.vertices[:, 0] > 0] = [220, 30, 30, 255]
        box.visual.vertex_colors = rgba
    path = str(tmp_path / name)
    box.export(path)
    return path


# ------------------------------------------------------------------ the guess
@pytest.mark.parametrize("largest, best, after", [
    (0.15, "m", 150.0),          # a metres file
    (1.8, "in", 45.7),           # inches first when both inches and cm would do, as the wall check always said
    (4.0, "in", 101.6),
    (2500.0, "mm-from-cm", 250.0),
    (150000.0, "mm-from-m", 150.0),
])
def test_the_likely_fix_makes_a_printable_size(largest, best, after):
    # 1.8 and 4 mm are small but possible, so the card does not call them wrong (the
    # same line Diagnostics draws); the likely fix is still the one offered first.
    found = U.suggestions(largest)
    assert found and found[0]["key"] == best and found[0]["largest_mm"] == pytest.approx(after, abs=0.05)


def test_sizes_that_are_millimetres_are_not_called_wrong():
    for mm in (5.0, 20.0, 180.0, 999.0):
        assert not U.looks_wrong(mm)
    for mm in (0.0005, 1.0, 1.5, 1000.5, 50000.0):
        assert U.looks_wrong(mm)


def test_nothing_is_guessed_when_no_unit_gives_a_printable_size():
    assert U.suggestions(0.00001) == []          # even metres leaves it 0.01 mm
    assert U.suggestions(0) == []


def test_factors_read_the_way_people_say_them():
    assert U.describe_factor(10) == "×10"
    assert U.describe_factor(25.4) == "×25.4"
    assert U.describe_factor(0.1) == "÷10"
    assert U.describe_factor(1 / 25.4) == "÷25.4"
    assert U.describe_factor(0.001) == "÷1000"


def test_the_wall_check_and_fix_scale_give_the_same_guess(service, tmp_path):
    service.load(_write(tmp_path, [0.15, 0.08, 0.002]))
    small = service.wall_check()["walls"]["too_small"]
    info = service.scale_info()
    assert small["suggested_unit"] == "metres" and small["suggested_fix"] == "m"
    assert info["suggestions"][0]["key"] == "m"
    assert info["looks_wrong"] is True


# ------------------------------------------------------------------ the fix
def test_fixing_the_scale_changes_only_the_size_and_undo_puts_it_back(service, tmp_path):
    service.load(_write(tmp_path, [1.8, 1.2, 0.6]))
    service.reduce_colours(2, min_detail_mm=0)
    faces = service.mesh.faces.copy()
    slots = service.current.paint["slots"].copy()
    before = service.mesh.vertices.copy()

    info = service.scale_info()
    assert info["dimensions_mm"] == pytest.approx([1.8, 1.2, 0.6])
    result = service.fix_scale("in")
    assert result["success"]
    assert service.mesh.extents == pytest.approx([1.8 * 25.4, 1.2 * 25.4, 0.6 * 25.4])
    assert np.array_equal(service.mesh.faces, faces)
    assert np.array_equal(service.current.paint["slots"], slots)
    assert np.allclose(service.mesh.vertices, before * 25.4)
    assert service.scale_info()["looks_wrong"] is False

    service.undo()
    assert service.mesh.extents == pytest.approx([1.8, 1.2, 0.6])


def test_a_model_that_came_in_too_large_is_made_smaller(service, tmp_path):
    service.load(_write(tmp_path, [1800.0, 900.0, 300.0], colours=False))
    assert service.scale_info()["suggestions"][0]["key"] == "mm-from-cm"
    service.fix_scale("mm-from-cm")
    assert service.mesh.extents == pytest.approx([180.0, 90.0, 30.0])


def test_any_factor_can_be_given_instead(service, tmp_path):
    service.load(_write(tmp_path, [10.0, 10.0, 10.0], colours=False))
    service.fix_scale(factor=2.5)
    assert service.mesh.extents == pytest.approx([25.0, 25.0, 25.0])
    assert service.fix_scale(factor=1).get("unchanged") is True


def test_a_wrong_choice_is_refused_with_a_reason(service, tmp_path):
    service.load(_write(tmp_path, [20.0, 20.0, 20.0], colours=False))
    with pytest.raises(ServiceError, match="not one Meshwright knows"):
        service.fix_scale("furlongs")
    with pytest.raises(ServiceError, match="how many times"):
        service.fix_scale(factor=0)
    with pytest.raises(ServiceError, match="no printer can make"):
        service.fix_scale(factor=10000)          # 20 mm x 10000 = 200 m
    assert service.mesh.extents == pytest.approx([20.0, 20.0, 20.0])
    assert service.scale_info()["looks_wrong"] is False


def test_fix_scale_needs_a_model(service):
    with pytest.raises(ServiceError):
        service.fix_scale("cm")
    with pytest.raises(ServiceError):
        service.scale_info()
