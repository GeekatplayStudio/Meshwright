"""
Open in slicer with a model painted in full colour: the copy is saved for mixing, the
way Export full colour saves it, never as a plain 3MF with one filament per colour
(or in one filament, as a model whose colours were never painted would go).
"""
import json
import zipfile

import numpy as np
import pytest

from engine import colour_export as CE
from engine import printers
from tests.test_full_colour import P3C, _coloured_box, _fine_hex, _states_in_file
from tests.test_slicers import _fake


@pytest.fixture
def svc(tmp_path, monkeypatch):
    from engine.service import MeshService
    root = tmp_path / "programs"
    for folder, exe in (("Bambu Studio", "bambu-studio.exe"), ("PrusaSlicer", "prusa-slicer.exe"),
                        ("OrcaSlicer", "orca-slicer.exe")):
        _fake(str(root), folder, exe)
    monkeypatch.setenv("MESHWRIGHT_SLICER_DIRS", str(root))
    monkeypatch.setenv("MESHWRIGHT_SLICER_DRY_RUN", "1")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(printers, "_installed", list)
    service = MeshService(autosave=False)
    yield service
    service.close()


def _full_box(svc, tmp_path):
    mix = _fine_hex([(0, 70), (2, 30)])
    svc.load(_coloured_box(tmp_path, [(10, _fine_hex([(4, 100)])), (5, mix)]))
    assert svc.full_colour(0, 0, P3C)["success"]
    return mix


def _project(path):
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        project = json.loads(archive.read(CE.PROJECT_SETTINGS)) if CE.PROJECT_SETTINGS in names else {}
        saved = json.loads(archive.read(CE.PALETTE_ENTRY))
    return project, saved


def test_bambu_studio_gets_the_mixed_filaments_not_a_plain_3mf(svc, tmp_path):
    _full_box(svc, tmp_path)
    out = svc.open_in_slicer("bambu", full={"printer_id": P3C, "method": "mixed", "backing": "auto"})
    assert out["success"] and out["path"].endswith(".3mf") and "colour_note" not in out
    full = out["full_colour"]
    assert full["method"] == "mixed" and full["slicer_steps"] and full["mixes"]
    project, saved = _project(out["path"])
    # What Bambu Studio needs to open the mixes: the definitions in the project settings.
    assert project["mixed_filament_definitions"] == "1,3,1,1,30"
    assert saved["mixed"]["mode"] == "full" and saved["mixed"]["method"] == "mixed"
    states, _ = _states_in_file(out["path"])
    assert 8 in set(states.tolist())            # the mix, painted as the first mixed filament
    assert svc.history[-1]["operation"] == "open_in_slicer"


def test_with_no_settings_bambu_gets_white_or_black_under_each_colour(svc, tmp_path):
    _full_box(svc, tmp_path)
    out = svc.open_in_slicer("bambu")
    full = out["full_colour"]
    assert full["method"] == "mixed" and full["skins"] is not None
    assert full["backing_asked"] == "matched"


def test_without_white_and_black_tools_one_backing_is_used_and_said(svc, tmp_path):
    _full_box(svc, tmp_path)
    out = svc.open_in_slicer("bambu", full={"inks": ["#00FFFF", "#FF00FF", "#FFFF00", "#FFFFFF"]})
    full = out["full_colour"]
    assert full["method"] == "mixed" and full["skins"] is None
    assert any("one backing was used" in n for n in full["notes"])


def test_prusaslicer_gets_its_own_mixed_extruders_whatever_the_panel_chose(svc, tmp_path):
    _full_box(svc, tmp_path)
    out = svc.open_in_slicer("prusa", full={"printer_id": P3C, "method": "mixed", "backing": "matched"})
    full = out["full_colour"]
    assert full["method"] == "prusa"
    assert any("the way PrusaSlicer mixes colours" in n for n in full["notes"])
    _, saved = _project(out["path"])
    assert saved["mixed"]["method"] == "prusa"


def test_a_slicer_without_mixing_gets_layer_bands_or_the_patches_chosen(svc, tmp_path):
    _full_box(svc, tmp_path)
    bands = svc.open_in_slicer("orca", full={"printer_id": P3C})
    assert bands["full_colour"]["method"] == "bands"
    patches = svc.open_in_slicer("orca", full={"printer_id": P3C, "method": "dither", "segment_mm": 4})
    assert patches["full_colour"]["method"] == "dither"


def test_colours_never_painted_are_said_to_go_in_one_filament(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, [(10, "#202020"), (5, "#E02020")]))
    assert svc.current.paint is None
    out = svc.open_in_slicer("bambu")
    assert out["success"] and "full_colour" not in out
    assert "one filament" in out["colour_note"] and "Make full colour" in out["colour_note"]


def test_a_plain_paint_still_opens_as_a_plain_3mf(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, [(10, "#202020"), (5, "#E02020")]))
    svc.reduce_colours(2)
    out = svc.open_in_slicer("bambu")
    assert out["success"] and "full_colour" not in out and "colour_note" not in out
    states, _ = _states_in_file(out["path"])
    assert len(np.unique(states)) == 2


def test_spools_loaded_in_another_order_are_mixed_from_the_tools_that_hold_them(svc, tmp_path):
    # Cyan 1, black 2, magenta 3, yellow 4, white 5: the mix of cyan and yellow is tools 1 and 4.
    slots = svc.cmyk_tools(P3C)["tools"]["slots"]
    order = [0, 4, 1, 2, 3, 5, 6]
    moved = [dict(slots[i], nozzle_mm=slots[k].get("nozzle_mm")) for k, i in enumerate(order)]
    assert svc.set_cmyk_tools(P3C, {"slots": moved})["custom"]
    _full_box(svc, tmp_path)
    out = svc.open_in_slicer("bambu", full={"printer_id": P3C, "backing": "auto"})
    full = out["full_colour"]
    assert [f["name"] for f in full["filaments"][:5]] == ["Cyan", "Black", "Magenta", "Yellow", "White"]
    assert full["mixes"][0]["tools"] == [1, 4] and full["mixes"][0]["label"] == "C70 Y30"
    project, _ = _project(out["path"])
    assert project["mixed_filament_definitions"] == "1,4,1,1,30"


# ---------------------------------------------------------------- a full-colour 3MF opened again
def _reopen(tmp_path, path):
    from engine.service import MeshService
    again = MeshService(autosave=False)
    assert again.load(str(path))["success"]
    return again


@pytest.mark.parametrize("backing", ["auto", "matched"])
def test_a_full_colour_3mf_opened_again_keeps_its_mixes_all_the_way_to_the_slicer(svc, tmp_path, backing):
    _full_box(svc, tmp_path)
    saved = svc.export_full_colour(str(tmp_path / "full.3mf"), P3C, backing=backing)
    before = {r["label"] for r in saved["colours"]}
    again = _reopen(tmp_path, saved["path"])
    try:
        paint = again.current.paint
        assert paint is not None and paint["mode"] == "full"
        assert {e["recipe"]["label"] for e in paint["palette"]} == before
        assert [i["code"] for i in paint["inks"]] == ["C", "M", "Y", "W", "K"]
        # Each face back in its own mix.
        def labels(p):
            return [p["palette"][s - 1]["recipe"]["label"] for s in p["slots"]]
        if backing == "auto":
            assert labels(paint) == labels(svc.current.paint)
        else:
            # White or black under each colour cuts the surface again: the same mixes over the same areas.
            def shares(st, p):
                area = st.mesh.area_faces
                return {k: sum(a for a, x in zip(area, labels(p)) if x == k) / area.sum() for k in set(labels(p))}
            ours, theirs = shares(again.current, paint), shares(svc.current, svc.current.paint)
            assert ours.keys() == theirs.keys() and all(abs(ours[k] - theirs[k]) < 0.02 for k in ours)
        out = again.open_in_slicer("bambu", full={"printer_id": P3C, "backing": "auto"})
        project, _ = _project(out["path"])
        assert project["mixed_filament_definitions"] == "1,3,1,1,30" and "colour_note" not in out
    finally:
        again.close()


def test_a_full_colour_3mf_from_before_its_inks_were_listed_opens_painted_too(svc, tmp_path):
    _full_box(svc, tmp_path)
    saved = svc.export_full_colour(str(tmp_path / "full.3mf"), P3C, backing="auto")
    old = tmp_path / "old.3mf"
    with zipfile.ZipFile(saved["path"]) as src, zipfile.ZipFile(old, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == CE.PALETTE_ENTRY:
                said = json.loads(data)
                del said["mixed"]["inks"], said["mixed"]["printer_id"]
                data = json.dumps(said).encode("utf-8")
            dst.writestr(item, data)
    again = _reopen(tmp_path, old)
    try:
        paint = again.current.paint
        assert paint is not None and paint["mode"] == "full"
        assert [i["code"] for i in paint["inks"]][:3] == ["C", "M", "Y"] and len(paint["inks"]) == 5
        assert "C70 Y30" in {e["recipe"]["label"] for e in paint["palette"]}
    finally:
        again.close()


def test_a_plain_painted_3mf_opens_as_before(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, [(10, "#202020"), (5, "#E02020")]))
    svc.reduce_colours(2)
    out = svc.export_model(str(tmp_path / "plain.3mf"), "3mf")
    again = _reopen(tmp_path, out["path"] if "path" in out else tmp_path / "plain.3mf")
    try:
        assert again.current.paint is None and again.current.rgb is not None
    finally:
        again.close()


def test_revert_on_a_full_colour_3mf_keeps_its_paint(svc, tmp_path):
    _full_box(svc, tmp_path)
    saved = svc.export_full_colour(str(tmp_path / "full.3mf"), P3C, backing="auto")
    again = _reopen(tmp_path, saved["path"])
    try:
        again.revert()
        assert again.current.paint is not None and again.current.paint["mode"] == "full"
    finally:
        again.close()


def test_the_viewport_of_a_reopened_full_colour_3mf_draws_its_mixes(svc, tmp_path):
    # The copy for the viewport was made before the paint came back: its faces must be
    # numbered by the paint (each face its mix), not by the model's own colours, or the
    # window draws every face in another mix's colour (black eyes in an orange mix).
    _full_box(svc, tmp_path)
    saved = svc.export_full_colour(str(tmp_path / "full.3mf"), P3C, backing="auto")
    from engine.service import MeshService
    again = MeshService(autosave=False)
    try:
        res = again.load(saved["path"])
        assert again.current.paint is not None
        fresh = again._build_preview(again.current)
        assert "paint_slots" in fresh
        assert res["preview"]["paint_slots"] == fresh["paint_slots"]
        assert res["colours"]["paint"]["mode"] == "full"
    finally:
        again.close()
