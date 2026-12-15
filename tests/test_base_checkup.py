"""The base check (engine/base.py), Make printable's Flat base step, and the checkup report
(engine/checkup.py): measured on shapes whose answers are known, and the report read back."""
import json
import re

import numpy as np
import pytest
import trimesh

from engine import base as BASE
from engine import checkup as CK

A1 = "bambu lab|a1 mini"


@pytest.fixture
def svc(tmp_path, monkeypatch):
    from engine.service import MeshService
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    return MeshService(autosave=False)


def _ball(radius=10.0, subdivisions=4):
    ball = trimesh.creation.icosphere(subdivisions=subdivisions, radius=radius)
    ball.apply_translation((0, 0, radius))
    return ball


def _load(svc, tmp_path, mesh, name="m.stl"):
    mesh.export(tmp_path / name)
    assert svc.load(str(tmp_path / name))["success"]


# ---------------------------------------------------------------------------- measuring the base
def test_a_cube_stands_on_its_whole_bottom():
    cube = trimesh.creation.box((20, 20, 20))
    cube.apply_translation((0, 0, 10))
    base = BASE.measure(cube)
    assert base["contact_mm2"] == pytest.approx(400, rel=1e-3)
    assert base["footprint_mm2"] == pytest.approx(400, rel=1e-3)
    assert not base["uneven"] and base["flatten_mm"] is None
    assert BASE.words(base) == "It stands on 400 mm² of the plate, enough to hold it."


def test_a_ball_touches_on_a_speck_and_a_thin_slice_gives_it_a_base():
    base = BASE.measure(_ball())
    # A sphere's cap 0.1 mm up is 2πrh = 6.3 mm²; the mesh is a little flatter there.
    assert 3.0 < base["contact_mm2"] < 9.0
    assert base["needed_mm2"] == 25.0
    assert base["uneven"] and base["max_cut_mm"] == 1.0                 # 5 % of 20 mm
    assert 0.2 <= base["flatten_mm"] <= 1.0 and base["contact_after_mm2"] >= base["needed_mm2"]
    assert BASE.words(base).startswith("It touches the plate on only ")
    assert f"Cutting {base['flatten_mm']:g} mm off the bottom" in BASE.words(base)
    assert base["location"]["total"] >= 1


def test_a_cube_on_its_corner_cannot_be_flattened_by_a_sliver():
    cube = trimesh.creation.box((20, 20, 20))
    cube.apply_transform(trimesh.transformations.rotation_matrix(0.6, (1, 1, 0)))
    base = BASE.measure(cube)
    assert base["uneven"] and base["flatten_mm"] is None and base["needed_mm2"] == 25.0
    assert "Stand it another way (Stand for printing), or give it a plinth." in BASE.words(base)


def test_the_unit_is_counted_a_ball_made_in_centimetres():
    in_cm = BASE.measure(_ball(radius=1.0))                             # 2 cm across: tiny if read as mm
    as_mm = BASE.measure(_ball(radius=1.0), unit_mm=10.0)
    assert as_mm["height_mm"] == pytest.approx(20.0, rel=1e-6) and in_cm["height_mm"] == pytest.approx(2.0, rel=1e-6)
    assert as_mm["footprint_mm2"] == pytest.approx(in_cm["footprint_mm2"] * 100, rel=0.02)     # rounded to 0.1 mm²


def test_check_base_changes_nothing_and_will_not_guess_at_a_wrong_size(svc, tmp_path):
    _load(svc, tmp_path, _ball())
    first = svc.current.id
    out = svc.check_base("mm")
    assert out["success"] and out["base"]["uneven"] and out["base"]["words"]
    assert svc.current.id == first
    _load(svc, tmp_path, _ball(radius=0.2), "tiny.stl")                 # 0.4 mm: made in metres
    out = svc.check_base("mm")
    assert out["base"] is None and out["why"].startswith("Not measured: at 0.4 mm")


# ---------------------------------------------------------------------------- the Flat base step
def test_flat_base_cuts_a_sliver_off_a_ball_and_undo_puts_it_back(svc, tmp_path):
    _load(svc, tmp_path, _ball())
    before = svc.current.id
    flow = svc.make_printable(A1, ["base"])["flow"]
    step = flow["steps"][0]
    assert step["status"] == "done" and step["changes"] == 1
    assert re.match(r"Cut 0\.\d+ mm off the bottom, so it stands on a flat base of \d+ mm² instead of touching "
                    r"the plate on \d+\.\d mm²\. Undo puts the bottom back\.$", step["detail"])
    assert not BASE.measure(svc.current.mesh)["uneven"]
    assert svc.current.mesh.bounds[0][2] == pytest.approx(0.0, abs=1e-6) or svc.current.mesh.extents[2] < 20.0
    svc.undo()
    assert svc.current.id == before


def test_flat_base_leaves_a_flat_bottom_alone_resin_alone_and_a_corner_to_the_person(svc, tmp_path):
    cube = trimesh.creation.box((20, 20, 20))
    cube.apply_translation((0, 0, 10))
    _load(svc, tmp_path, cube)
    step = svc.make_printable(A1, ["base"])["flow"]["steps"][0]
    assert step["status"] == "skipped" and step["detail"].startswith("It stands on 400 mm²")

    _load(svc, tmp_path, _ball(), "ball.stl")
    step = svc.make_printable("elegoo|mars 5 ultra", ["base"])["flow"]["steps"][0]
    assert step["status"] == "skipped" and "Resin prints stand on supports" in step["detail"]

    tilted = trimesh.creation.box((20, 20, 20))
    tilted.apply_transform(trimesh.transformations.rotation_matrix(0.6, (1, 1, 0)))
    _load(svc, tmp_path, tilted, "tilted.stl")
    first = svc.current.id
    step = svc.make_printable(A1, ["base"])["flow"]["steps"][0]
    assert step["status"] == "advice" and step["need"] == "stand" and svc.current.id == first


def test_without_a_printer_repair_and_flat_base_still_run(svc, tmp_path):
    """The alert's Fix it: no printer chosen yet."""
    ball = _ball()
    ball.update_faces(np.arange(len(ball.faces)) > 5)                    # a hole near the top
    _load(svc, tmp_path, ball)
    flow = svc.make_printable("", ["repair", "base"])["flow"]
    assert [s["status"] for s in flow["steps"]] == ["done", "done"]
    assert flow["after"]["watertight"] and flow["changed"] == ["Repair", "Flat base"]


# ---------------------------------------------------------------------------- the checkup report
def test_the_checkup_report_is_a_page_with_everything_in_words(svc, tmp_path):
    ball = _ball(radius=15.0, subdivisions=3)
    ball.update_faces(np.arange(len(ball.faces)) > 3)
    _load(svc, tmp_path, ball, "holed ball.stl")
    first = svc.current.id
    out = svc.export_checkup(str(tmp_path / "report"), A1, price_per_kg=20, currency="$")
    assert out["success"] and out["path"].endswith("report.html") and svc.current.id == first
    page = open(out["path"], encoding="utf-8").read()
    assert page.startswith("<!DOCTYPE html>") and "<title>Checkup: holed ball.stl</title>" in page
    assert page.count('src="data:image/png;base64,') == 2
    for said in ("30 × 30 × 30 mm", "Not measurable: the surface is open", "Must fix", "open hole",
                 "It touches the plate on only", "Bambu Lab A1 mini", "Prints as modelled",
                 "Not estimated: This model is not a closed solid", "None: this is the model as it was opened."):
        assert said in page, said
    assert "<script" not in page.lower(), "a page to keep, with nothing that runs"


def test_after_a_fix_the_report_has_the_cost_and_the_changes(svc, tmp_path):
    ball = _ball(radius=15.0, subdivisions=3)
    ball.update_faces(np.arange(len(ball.faces)) > 3)
    _load(svc, tmp_path, ball)
    svc.make_printable("", ["repair", "base"])
    doc = svc.checkup(A1, price_per_kg=20, currency="€", pictures=False)["checkup"]
    assert doc["model"]["watertight"] and doc["base"]["ok"] and not doc["base"]["uneven"]
    assert doc["cost"]["ok"] and doc["cost"]["cost"].startswith("€") and "min" in doc["cost"]["time"]
    assert [c["words"] for c in doc["changes"]] == ["Opened", "Repaired", "Cut a flat base"]
    assert doc["pictures"] == []
    # Undo, Redo and a save are not changes to the model: the list is the states that lead to it.
    svc.undo()
    svc.redo()
    svc.undo()
    svc.export_stl(str(tmp_path / "saved.stl"))
    doc = svc.checkup(pictures=False)["checkup"]
    assert [c["words"] for c in doc["changes"]] == ["Opened", "Repaired"]


def test_the_checkup_without_a_printer_and_as_json(svc, tmp_path):
    cube = trimesh.creation.box((2, 2, 2))
    cube.apply_translation((0, 0, 1))
    _load(svc, tmp_path, cube)
    out = svc.export_checkup(str(tmp_path / "plain.json"), scale_unit="cm")
    doc = json.load(open(out["path"], encoding="utf-8"))
    assert out["path"].endswith("plain.json") and "pictures" not in doc
    assert doc["model"]["size_mm"] == [20.0, 20.0, 20.0] and doc["model"]["unit_words"] == "centimetres"
    assert doc["model"]["volume_cm3"] == pytest.approx(8.0, rel=1e-3)
    assert doc["printer"] == {"ok": False, "why": "No printer chosen. Choose yours in Print check to see whether it "
                                                  "fits and prints, and what it costs."}
    assert doc["summary"] == "A closed solid, every face the right way: ready for the slicer."


def test_a_wrong_size_is_said_once_not_measured_as_if_right(svc, tmp_path):
    _load(svc, tmp_path, _ball(radius=0.3))
    doc = svc.checkup(A1, pictures=False)["checkup"]
    for key in ("base", "overhangs", "printer", "cost"):
        assert not doc[key]["ok"] and doc[key]["why"].startswith("Not measured: at 0.6 mm"), key


def test_the_page_escapes_what_came_from_the_file():
    doc = {"file": "<b>x</b>.stl", "generated": "now", "version": "1", "score": 40, "verdict": "Repair required",
           "summary": "", "pictures": [], "issues": [{"severity": "critical", "title": "<i>t</i>", "detail": "d"}],
           "model": {"size_mm": [1, 2, 3], "unit_words": "millimetres", "volume_cm3": 0, "area_cm2": 1, "faces": 12,
                     "pieces": 1, "watertight": False, "colours": "None"},
           "base": {"ok": False, "why": "w"}, "overhangs": {"ok": False, "why": "w"},
           "printer": {"ok": False, "why": "w"}, "cost": {"ok": False, "why": "w"}, "changes": []}
    page = CK.render_html(doc)
    assert "<b>x</b>" not in page and "&lt;b&gt;x&lt;/b&gt;.stl" in page and "<i>t</i>" not in page
    with pytest.raises(ValueError):
        CK.png_b64("aGVsbG8=")                                           # "hello" is no picture


# ---------------------------------------------------------------------------- the review's shapes
def _rod(radius=3.0, length=20.0):
    rod = trimesh.creation.capsule(height=length, radius=radius)
    rod.apply_translation((0, 0, -rod.bounds[0][2]))
    return rod


def test_a_thin_rod_on_its_round_end_is_not_enough_however_small_its_outline():
    base = BASE.measure(_rod())                                          # 6 mm across, 26 mm tall
    assert base["uneven"] and base["needed_mm2"] == pytest.approx(0.3 * base["footprint_mm2"], rel=0.01)
    assert base["flatten_mm"] is not None and base["contact_after_mm2"] >= base["needed_mm2"]


def test_parts_side_by_side_are_each_judged_by_their_own_base(svc, tmp_path):
    box = trimesh.creation.box((30, 30, 10))
    box.apply_translation((0, 0, 5))
    ball = _ball()
    ball.apply_translation((40, 0, 0))
    _load(svc, tmp_path, trimesh.util.concatenate([box, ball]))
    base = svc.check_base()["base"]
    assert base["parts"] == 2 and base["uneven"] and base["contact_mm2"] < 10
    assert base["words"].startswith("One of its parts touches the plate on only")
    step = svc.make_printable(A1, ["base"])["flow"]["steps"][0]
    assert step["status"] == "done"


def test_a_part_floating_above_the_plate_is_not_on_it(svc, tmp_path):
    box = trimesh.creation.box((30, 30, 10))
    box.apply_translation((0, 0, 5))
    ball = _ball(radius=3)
    ball.apply_translation((0, 0, 30))
    _load(svc, tmp_path, trimesh.util.concatenate([box, ball]))
    base = svc.check_base()["base"]
    assert not base["uneven"] and base["parts"] == 1


def test_a_loose_speck_below_the_model_is_said_as_that(svc, tmp_path):
    box = trimesh.creation.box((30, 30, 30))
    box.apply_translation((0, 0, 20))
    speck = trimesh.creation.box((1, 1, 1))
    speck.apply_translation((50, 0, 0.5))
    _load(svc, tmp_path, trimesh.util.concatenate([box, speck]))
    base = svc.check_base()["base"]
    assert base["loose"] and base["flatten_mm"] is None
    assert base["words"].startswith("Its lowest point is a small loose piece, 1 mm tall") and "Pieces" in base["words"]
    first = svc.current.id
    step = svc.make_printable(A1, ["base"])["flow"]["steps"][0]
    assert step["status"] == "advice" and "need" not in step and svc.current.id == first


def test_a_model_too_small_for_a_sliver_is_told_so():
    base = BASE.measure(_ball(radius=1.5))                               # 3 mm: a cut of 0.15 mm at most
    assert base["uneven"] and base["flatten_mm"] is None
    assert "too small to cut a flat base off" in BASE.words(base)


def test_the_checkup_measures_a_model_made_in_centimetres_on_the_printer(svc, tmp_path):
    cube = trimesh.creation.box((3, 3, 3))                               # 3 cm
    cube.apply_translation((0, 0, 1.5))
    _load(svc, tmp_path, cube)
    doc = svc.checkup(A1, scale_unit="cm", pictures=False)["checkup"]
    assert doc["printer"]["ok"] and doc["printer"]["verdict"] == "Prints as modelled"
    assert doc["printer"]["fits"].startswith("Yes") and doc["cost"]["ok"]


def test_for_a_resin_printer_the_report_does_not_ask_for_a_flat_base(svc, tmp_path):
    _load(svc, tmp_path, _ball())
    doc = svc.checkup("elegoo|mars 5 ultra", pictures=False)["checkup"]
    assert doc["base"]["words"].startswith("Resin prints stand on supports")


# ---------------------------------------------------------------------------- a flat base, tilted
def _tilted_box(degrees, size=(50, 50, 20)):
    box = trimesh.creation.box(size)
    box.apply_transform(trimesh.transformations.rotation_matrix(np.radians(degrees), (1, 0, 0)))
    box.apply_translation((0, 0, -box.bounds[0][2]))
    return box


def test_a_flat_base_tilted_a_little_is_levelled_by_a_cut():
    # 1° across 50 mm: one edge 0.87 mm up, within the 1 mm a 20 mm tall box may lose.
    base = BASE.measure(_tilted_box(1.0))
    assert base["uneven"] and base["tilt_deg"] == pytest.approx(1.0, abs=0.05)
    assert base["contact_mm2"] < 0.5 * 2500 and base["base_mm2"] == pytest.approx(2500, rel=1e-3)
    assert base["flatten_mm"] == pytest.approx(0.9) and base["level_matrix"] is None
    assert base["contact_after_mm2"] == pytest.approx(2500, rel=0.01)
    assert "tilted by 1°" in BASE.words(base) and "Cutting 0.9 mm off the bottom would level it" in BASE.words(base)


def test_a_flat_base_tilted_more_than_a_cut_allows_is_turned_level(svc, tmp_path):
    # 3°: 2.6 mm up, more than may be cut off; the model is turned 3° instead, nothing cut.
    box = _tilted_box(3.0)
    base = BASE.measure(box)
    assert base["uneven"] and base["flatten_mm"] is None and base["level_matrix"] is not None
    assert "Turning it 3° would set the whole base down" in BASE.words(base)
    _load(svc, tmp_path, box)
    faces = len(svc.current.mesh.faces)
    step = svc.make_printable(A1, ["base"])["flow"]["steps"][0]
    assert step["status"] == "done" and step["detail"].startswith("Turned it 3° so its flat base of 2500 mm²")
    after = BASE.measure(svc.current.mesh)
    assert not after["uneven"] and after["contact_mm2"] == pytest.approx(2500, rel=1e-3)
    assert len(svc.current.mesh.faces) == faces                         # turned, not cut
    svc.undo()
    assert BASE.measure(svc.current.mesh)["tilt_deg"] == pytest.approx(3.0, abs=0.05)


def test_a_base_tilted_too_far_to_turn_unseen_is_left_to_the_person():
    # The review's case: 50 × 50 mm, one edge 5 mm up. It touched on 50 mm² and was "enough to hold it".
    base = BASE.measure(_tilted_box(np.degrees(np.arcsin(5 / 50))))
    assert base["uneven"] and base["tilt_deg"] == pytest.approx(5.7, abs=0.1)
    assert base["flatten_mm"] is None and base["level_matrix"] is None
    assert BASE.words(base).endswith("Stand it on that face (Stand for printing), or give it a plinth.")


def test_a_level_flat_base_and_a_round_one_are_not_called_tilted():
    assert BASE.measure(_tilted_box(0.2))["tilt_deg"] is None            # within MIN_TILT_DEG: level
    assert not BASE.measure(_tilted_box(0.2))["uneven"]
    big = _ball(radius=100.0, subdivisions=6)                            # many near-flat faces at the bottom
    assert BASE.measure(big)["tilt_deg"] is None


def _v_hull(side_deg, keel=(10.0, 40.0), width=60.0, height=10.0):
    """A boat hull upside down: a level keel on the plate, two side faces rising at `side_deg`."""
    kx, ky = keel[0] / 2, keel[1] / 2
    rise = (width / 2 - kx) * np.tan(np.radians(side_deg))
    w = width / 2
    v = np.array([[-kx, -ky, 0], [kx, -ky, 0], [kx, ky, 0], [-kx, ky, 0],
                  [w, -ky, rise], [w, ky, rise], [-w, -ky, rise], [-w, ky, rise]], float)
    top = v[4:].copy()
    top[:, 2] = rise + height
    pts = np.vstack([v, top])
    return trimesh.convex.convex_hull(pts)


def test_a_model_on_a_level_base_is_not_tipped_onto_a_bigger_shallow_side():
    # The review's case: a level 400 mm² keel with 4° sides of 1200 mm² each is standing, not tilted.
    for side in (4.0, 12.0):
        base = BASE.measure(_v_hull(side))
        assert not base["uneven"] and base["tilt_deg"] is None and base["contact_mm2"] >= 400
    # A many-sided cylinder lying on an edge, and low-poly balls and a cone, are not "a flat base".
    lying = trimesh.creation.cylinder(radius=20, height=60, sections=24)
    lying.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (1, 0, 0)))
    assert BASE.measure(lying)["tilt_deg"] is None
    for sub in (2, 3):
        assert BASE.measure(_ball(50.0, sub))["tilt_deg"] is None


def test_a_finely_meshed_slightly_uneven_tilted_plinth_is_found():
    # Generated plinths are many small triangles and never quite flat: 1 mm triangles, 0.01 mm noise.
    plinth = trimesh.creation.cylinder(radius=30, height=8, sections=96).subdivide().subdivide()
    plinth.apply_translation((0, 0, 4))
    body = trimesh.creation.box((10, 10, 40))
    body.apply_translation((0, 0, 28))
    model = trimesh.util.concatenate([plinth, body])
    rng = np.random.default_rng(3)
    model.vertices = model.vertices + rng.normal(scale=0.01, size=model.vertices.shape)
    model.apply_transform(trimesh.transformations.rotation_matrix(np.radians(3.0), (1, 1, 0)))
    model.apply_translation((0, 0, -model.bounds[0][2]))
    base = BASE.measure(model)
    assert base["uneven"] and base["tilt_deg"] == pytest.approx(3.0, abs=0.1)
    assert base["base_mm2"] == pytest.approx(np.pi * 30 ** 2, rel=0.03)
    assert base["level_matrix"] is not None
