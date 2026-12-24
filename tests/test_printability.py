"""
Will it print on that machine?

These tests are built around one rule: **never be confidently wrong**. A number
here sends someone to a six-hour print, so the tests use objects whose true
dimensions are known exactly, and they check the refusals as carefully as the
answers — a model that cannot be measured must say so rather than produce a
plausible figure.
"""
import numpy as np
import pytest
import trimesh

from engine import printability as P
from engine import printers


@pytest.fixture
def cube():
    """A 30 mm cube: every wall is 30 mm, and there is nothing fine about it."""
    return trimesh.creation.box(extents=(30, 30, 30))


@pytest.fixture
def cube_with_blade(cube):
    """The same cube with a 0.6 mm blade standing 10 mm out of one face."""
    blade = trimesh.creation.box(extents=(10, 0.6, 18))
    blade.apply_translation([20, 0, 0])
    return trimesh.boolean.union([cube, blade])


RESIN = "elegoo|mars 4 ultra"            # 18 µm pixel -> 0.036 mm finest feature
FDM = "creality|ender 3 v3"              # 0.4 mm nozzle


# ------------------------------------------------------------------ the catalogue
def test_the_table_covers_both_kinds_of_printer_and_many_makers():
    listed = printers.catalogue()
    kinds = {m["technology"] for m in listed["machines"]}
    assert kinds == {"resin", "fdm"}
    assert len(listed["makers"]) >= 20
    assert len(listed["machines"]) >= 150


def test_a_machine_is_listed_once_however_its_maker_spells_it():
    """A slicer writes "ELEGOO Mars 4 Ultra"; the table says Elegoo / Mars 4 Ultra."""
    assert printers.machine_id({"maker": "ELEGOO", "model": "ELEGOO Mars 4 Ultra"}) == \
           printers.machine_id({"maker": "Elegoo", "model": "Mars 4 Ultra"})
    ids = [m["id"] for m in printers.catalogue()["machines"]]
    assert len(ids) == len(set(ids)), "the same printer is offered twice"


def test_a_machine_is_named_with_its_maker_said_once():
    """"Measured against AnyCubic Anycubic Photon P1" reads as a typo."""
    assert printers.display_name({"maker": "AnyCubic", "model": "Anycubic Photon P1"}) == "Anycubic Photon P1"
    assert printers.display_name({"maker": "Elegoo", "model": "Mars 4 Ultra"}) == "Elegoo Mars 4 Ultra"
    assert printers.display_name({"maker": "", "model": "Saturn"}) == "Saturn"


def test_a_resin_printers_finest_feature_comes_from_its_screen():
    mars = printers.profile(RESIN)
    assert mars["technology"] == "resin"
    assert mars["unit_mm"] == pytest.approx(0.018, abs=0.001), "153.4 mm across 8520 pixels"
    assert mars["min_feature_mm"] == pytest.approx(0.036, abs=0.001), "two pixels"


def test_a_filament_printers_finest_feature_is_its_nozzle():
    ender = printers.profile(FDM)
    assert ender["technology"] == "fdm"
    assert ender["min_feature_mm"] == pytest.approx(0.4, abs=0.001)


def test_a_printer_that_is_not_in_the_table_is_not_a_dead_end():
    """Everything can be typed in, so an unlisted machine still works."""
    mine = printers.profile(technology="resin", pixel_um=22.0, layer_mm=0.03)
    assert mine["min_feature_mm"] == pytest.approx(0.044, abs=0.0005)
    assert mine["layer_mm"] == 0.03


# ------------------------------------------------------------------ measuring what is known
def test_a_solid_block_is_reported_as_printable_on_anything(cube):
    for machine in (RESIN, FDM):
        result = P.check(cube, printers.profile(machine), with_scale=False)
        assert result["printable"], machine
        assert result["issues"] == [], machine


def test_the_wall_of_a_30mm_cube_measures_30mm(cube):
    """
    Measured over the faces, not at the corners. Every vertex of a cube is a
    corner, and a ray along a corner's normal runs down the body diagonal: sampling
    vertices would report this cube as 52 mm thick.
    """
    result = P.check(cube, printers.profile(FDM), with_scale=False)
    assert result["wall"]["median_mm"] == pytest.approx(30.0, abs=0.5)
    assert result["confirmed"] is True


def test_a_thin_blade_is_found_and_measured(cube_with_blade):
    result = P.check(cube_with_blade, printers.profile(FDM), with_scale=False)
    assert result["wall"]["thinnest_mm"] == pytest.approx(0.6, abs=0.05)


@pytest.mark.parametrize("nozzle,expect", [(0.2, "clear"), (0.4, "fragile"), (0.8, "missing")])
def test_the_same_blade_is_judged_by_the_machine_it_is_going_to(cube_with_blade, nozzle, expect):
    """
    0.6 mm of blade: a 0.2 mm nozzle makes it, a 0.4 mm nozzle makes it as one
    fragile line, a 0.8 mm nozzle cannot make it at all.
    """
    result = P.check(cube_with_blade, printers.profile(technology="fdm", nozzle_mm=nozzle),
                     with_scale=False)
    found = {issue["id"] for issue in result["issues"]}
    if expect == "clear":
        assert not found
    elif expect == "fragile":
        assert found == {"fragile_detail"}
    else:
        assert "unprintable_detail" in found
        assert not result["printable"]


def test_a_model_fine_for_resin_can_still_be_too_fine_for_filament(cube_with_blade):
    assert P.check(cube_with_blade, printers.profile(RESIN), with_scale=False)["printable"]
    assert not P.check(cube_with_blade, printers.profile(technology="fdm", nozzle_mm=0.8),
                       with_scale=False)["printable"]


def test_every_flagged_place_can_be_shown_on_the_model(cube_with_blade):
    """A fault the viewport cannot point at is not much use."""
    result = P.check(cube_with_blade, printers.profile(technology="fdm", nozzle_mm=0.8),
                     with_scale=False)
    issue = next(i for i in result["issues"] if i["id"] == "unprintable_detail")
    assert issue["location"] and issue["location"]["points"]
    spots = np.asarray(issue["location"]["points"])
    inside = np.logical_and(spots >= cube_with_blade.bounds[0] - 1,
                            spots <= cube_with_blade.bounds[1] + 1).all(axis=1)
    assert inside.all(), "a highlight was placed off the model"


def test_printing_it_bigger_is_offered_and_the_size_offered_really_works(cube_with_blade):
    printer = printers.profile(technology="fdm", nozzle_mm=0.8)
    result = P.check(cube_with_blade, printer)
    scale = result["suggested_scale"]
    assert scale and scale > 1.0
    bigger = cube_with_blade.copy()
    bigger.apply_scale(scale)
    assert P.check(bigger, printer, with_scale=False)["missing_share"] <= 0.001, (
        f"{scale}x was offered but still loses detail")


def test_a_model_far_too_small_for_the_machine_is_never_called_printable():
    """
    The noise floor that hides rastering artefacts must not hide the model itself.
    A 1 mm figure on a 0.4 mm nozzle is two extrusions wide: almost none of it can
    be made, and saying "prints as modelled" would send someone to a wasted print.
    """
    speck = trimesh.creation.icosphere(subdivisions=3, radius=0.5)      # 1 mm across
    result = P.check(speck, printers.profile(FDM), with_scale=False)
    assert not result["printable"], result["verdict"]
    assert any(i["id"] == "unprintable_detail" for i in result["issues"])


def test_the_same_speck_is_fine_on_a_machine_fine_enough_for_it():
    speck = trimesh.creation.icosphere(subdivisions=3, radius=0.5)
    assert P.check(speck, printers.profile(RESIN), with_scale=False)["printable"]


def test_a_model_too_big_for_the_plate_is_told_so_and_by_how_much():
    slab = trimesh.creation.box(extents=(400, 400, 400))
    result = P.check(slab, printers.profile(RESIN), with_scale=False)
    fit = next(i for i in result["issues"] if i["id"] == "too_big")
    assert "153.4" in fit["detail"]
    assert result["fit"]["largest_scale"] < 1.0


# ------------------------------------------------------------------ refusing to be wrong
def test_wall_thickness_is_refused_on_a_mesh_that_cannot_be_trusted(cube):
    """
    A ray needs a surface that faces outwards. On a model with inconsistent winding
    it fires the wrong way and returns the gap to the neighbouring surface: one real
    694,000-face model measured a uniform 0.24 mm wall throughout a solid figure.
    That number must never reach anyone.
    """
    torn = cube.copy()
    torn.faces = np.vstack([torn.faces[:6], torn.faces[6:][:, ::-1]])    # flip half the faces
    assert not torn.is_winding_consistent
    result = P.check(torn, printers.profile(FDM), with_scale=False)
    assert result["wall"] is None
    assert result["confirmed"] is False
    assert any("consistently wound" in d for d in result["doubts"])


def test_an_open_model_still_gets_an_answer_but_an_unconfirmed_one(cube):
    """Slicing needs no normals, so the useful half of the check survives a hole."""
    holed = cube.copy()
    holed.update_faces(np.arange(len(holed.faces)) > 1)
    assert not holed.is_watertight
    result = P.check(holed, printers.profile(FDM), with_scale=False)
    assert result["confirmed"] is False and result["doubts"]
    assert result["layers_read"] > 0, "the measurement that needs no normals should still run"


def test_a_model_that_cannot_be_sliced_at_all_refuses_rather_than_guesses():
    rubbish = trimesh.Trimesh(vertices=np.zeros((3, 3)), faces=np.array([[0, 1, 2]]))
    with pytest.raises(P.NotMeasurable):
        P.check(rubbish, printers.profile(FDM), with_scale=False)


def test_an_empty_workspace_refuses():
    with pytest.raises(P.NotMeasurable):
        P.check(None, printers.profile(FDM))


def test_a_disagreement_between_the_two_measurements_is_reported(cube, monkeypatch):
    """When they do not tell the same story, that is the finding."""
    def pretend_thin(mesh):
        return {"points": np.asarray(mesh.vertices, float),
                "thickness": np.full(len(mesh.vertices), 0.01)}
    monkeypatch.setattr(P, "_wall_thickness", pretend_thin)
    result = P.check(cube, printers.profile(FDM), with_scale=False)
    assert result["confirmed"] is False
    assert any("disagree" in d for d in result["doubts"])


def test_the_check_never_changes_the_model(cube_with_blade):
    """It reports; the person decides whether anything is altered."""
    before = cube_with_blade.vertices.copy(), cube_with_blade.faces.copy()
    P.check(cube_with_blade, printers.profile(technology="fdm", nozzle_mm=0.8))
    assert np.array_equal(cube_with_blade.vertices, before[0])
    assert np.array_equal(cube_with_blade.faces, before[1])


# ------------------------------------------------------------ what is lost, and what only comes out softer
def _on_block(shape, *where):
    block = trimesh.creation.box((60, 60, 60))
    shape.apply_translation(where)
    return trimesh.util.concatenate([block, shape])


def _ids(mesh, **options):
    result = P.check(mesh, printers.profile(FDM), with_scale=False, **options)
    return result, {i["id"]: i for i in result["issues"]}


def test_a_hair_is_lost_however_small_a_share_of_the_model_it_is():
    """0.26 mm across and 18 mm tall: a thousandth of a percent of the model, and it will not be there."""
    result, issues = _ids(_on_block(trimesh.creation.cylinder(0.13, 20), 0, 0, 38))
    assert result["missing_share"] < 0.0001
    assert not result["printable"]
    assert "less than 0.1%" in issues["unprintable_detail"]["detail"]          # never "0.0% of the model"


def test_the_end_of_a_sharp_edge_is_softer_and_not_lost():
    """A wedge 24 degrees sharp ends finer than the nozzle for its last millimetre or so."""
    half = 30 * np.tan(np.radians(12))
    wedge = trimesh.creation.extrude_triangulation([[0, -half], [30, 0], [0, half]], [[0, 1, 2]], 60)
    wedge.apply_translation((29.9, 0, -30))
    result, issues = _ids(trimesh.util.concatenate([trimesh.creation.box((60, 60, 60)), wedge]))
    assert result["printable"] and set(issues) >= {"small_detail"} and "unprintable_detail" not in issues
    assert 0.5 < result["small_mm"] <= P.small_detail_mm(trimesh.creation.box((90, 60, 60)), result["printer"])
    assert issues["small_detail"]["location"]["points"]
    assert "blunter" in issues["small_detail"]["detail"] and "finest detail" in result["verdict"]


def test_a_fin_that_stands_well_clear_is_lost():
    result, issues = _ids(_on_block(trimesh.creation.box((0.15, 20, 30)), 0, 39, 0))
    assert not result["printable"] and "unprintable_detail" in issues and "small_detail" not in issues


def test_what_counts_as_small_follows_the_model_and_the_printer():
    fdm, resin = printers.profile(FDM), printers.profile(RESIN)
    assert P.small_detail_mm(trimesh.creation.box((20, 20, 20)), resin) == pytest.approx(0.4)      # a ring's prong counts
    assert P.small_detail_mm(trimesh.creation.box((20, 20, 20)), fdm) == pytest.approx(0.8)        # two lines of the nozzle
    assert P.small_detail_mm(trimesh.creation.box((400, 20, 20)), fdm) == P.SMALL_MAX_MM
    assert P.small_detail_mm(trimesh.creation.box((2, 2, 2)), fdm) == pytest.approx(0.2)           # a speck is not all "small"


def test_fine_relief_all_over_is_a_loss():
    """A plate of thin raised lines 1 mm tall: each is small, together they are what it shows."""
    lines = [trimesh.creation.box((0.25, 1.4, 58)) for _ in range(29)]
    for k, line in enumerate(lines):
        line.apply_translation((-28 + 2 * k, 1.6, 0))
    plate = trimesh.util.concatenate([trimesh.creation.box((60, 2, 60)), *lines])
    result, issues = _ids(plate)
    assert not result["printable"] and "unprintable_detail" in issues


def test_no_size_is_offered_when_none_would_do():
    """A 0.01 mm hair needs forty times the size: saying "8x" would be a wrong promise."""
    mesh = _on_block(trimesh.creation.cylinder(0.005, 20), 0, 0, 38)
    result = P.check(mesh, printers.profile(FDM))
    if not result["printable"]:
        assert result["suggested_scale"] is None
