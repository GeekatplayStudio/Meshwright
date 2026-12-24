"""
Fur's slicer settings (engine/fur_slicer.py): what hair needs the slicer to be told,
which of the slicer's own processes a settings file is built on, and the file itself.
The slicer is a fake install folder (MESHWRIGHT_SLICER_DIRS): no real slicer is read.
"""
import json
import os

import pytest
import trimesh

from engine import fur_slicer as F
from engine.service import MeshService, ServiceError

HAIR = {"style": "hair", "side": "+x", "density": 25, "line_mm": .45, "length_mm": 20,
        "layer_mm": .16, "first_layer_mm": .2}
P3C = "bambu lab|p3c"


def test_hair_fixes_layer_line_supports_and_travel():
    rows = {r["key"]: r["value"] for r in F.settings(
        [{"style": "hair", "layer_mm": .16, "first_layer_mm": .2, "line_mm": .45}], "bambu")["rows"]}
    assert rows == {"layer_height": "0.16", "initial_layer_print_height": "0.2", "outer_wall_line_width": "0.45",
                    "inner_wall_line_width": "0.45", "detect_thin_wall": "1", "enable_support": "0",
                    "reduce_crossing_wall": "1"}
    orca = {r["key"] for r in F.settings([{"style": "hair", "layer_mm": .2, "first_layer_mm": .2,
                                           "line_mm": .45}], "orca")["rows"]}
    assert "thick_bridges" in orca


def test_spikes_need_no_setting_only_checks():
    out = F.settings([{"style": "porcupine"}], "bambu")
    assert out["rows"] == [] and len(out["notes"]) == 2 and out["conflict"] is None


def test_fuzzy_turns_painted_fuzzy_skin_on_at_its_strength():
    rows = {r["key"]: r["value"] for r in F.settings([{"style": "fuzzy"}], "orca")["rows"]}
    # "none" is painted-only; OrcaSlicer's "disabled_fuzzy" would ignore the painting.
    assert rows == {"fuzzy_skin": "none", "fuzzy_skin_thickness": "0.6", "fuzzy_skin_point_distance": "0.4",
                    "fuzzy_skin_first_layer": "0"}
    shaggy = {r["key"]: r["value"] for r in F.settings([{"style": "fuzzy", "fuzz": "shaggy"}], "bambu")["rows"]}
    assert shaggy["fuzzy_skin_thickness"] == "1" and shaggy["wall_loops"] == "3"
    felt = {r["key"]: r["value"] for r in F.settings([{"style": "fuzzy", "fuzz": "felt"}])["rows"]}
    assert (felt["fuzzy_skin_thickness"], felt["fuzzy_skin_point_distance"]) == ("0.3", "0.8")


def test_fuzzy_areas_of_different_fuzz_are_a_conflict():
    out = F.settings([{"style": "fuzzy", "fuzz": "felt"}, {"style": "fuzzy", "fuzz": "shaggy"}])
    assert out["conflict"] and "same Fuzz" in out["conflict"]


def test_hair_areas_made_for_different_layers_are_a_conflict():
    out = F.settings([{"style": "hair", "layer_mm": .2, "first_layer_mm": .2, "line_mm": .45},
                      {"style": "hair", "layer_mm": .12, "first_layer_mm": .2, "line_mm": .45}])
    assert out["conflict"] and "same Line width" in out["conflict"]


@pytest.mark.parametrize("name, ok", [
    ("Bambu Lab P3C 0.4 nozzle", True), ("Bambu Lab P3C 0.6 nozzle", False), ("Bambu Lab P1S 0.4 nozzle", False),
])
def test_a_printer_name_is_this_model_and_nozzle_and_nothing_more(name, ok):
    assert F.printer_matches(name, "Bambu Lab", "P3C", 0.4) is ok


def test_k1_is_not_k1_max():
    assert F.printer_matches("Creality K1 (0.4 nozzle)", "Creality", "K1", 0.4)
    assert not F.printer_matches("Creality K1 Max (0.4 nozzle)", "Creality", "K1", 0.4)


def _slicer(tmp_path, monkeypatch, processes, vendor="BBL", folder="Bambu Studio", exe="bambu-studio.exe"):
    root = tmp_path / "Programs" / folder
    profiles = root / "resources" / "profiles"
    (profiles / vendor / "process").mkdir(parents=True)
    (root / exe).write_bytes(b"")
    (profiles / f"{vendor}.json").write_text(json.dumps({"version": "02.09.00.89"}), encoding="utf-8")
    for name, data in processes.items():
        (profiles / vendor / "process" / f"{name}.json").write_text(json.dumps(dict(data, name=name)), encoding="utf-8")
    monkeypatch.setenv("MESHWRIGHT_SLICER_DIRS", str(tmp_path / "Programs"))
    F._INDEX.clear()
    return str(root / exe)


BAMBU = {
    "0.20mm Standard @BBL P3C": {"layer_height": "0.2", "compatible_printers": ["Bambu Lab P3C 0.4 nozzle"]},
    "0.16mm High Quality @BBL P3C": {"compatible_printers": ["Bambu Lab P3C 0.4 nozzle"]},
    "0.16mm Standard @BBL P3C 0.6 nozzle": {"compatible_printers": ["Bambu Lab P3C 0.6 nozzle"]},
    "0.16mm Standard @BBL X1C": {"compatible_printers": ["Bambu Lab X1 Carbon 0.4 nozzle", "Bambu Lab P1S 0.4 nozzle"]},
    "fdm_process_common": {"instantiation": "false", "layer_height": "0.16",
                           "compatible_printers": ["Bambu Lab P3C 0.4 nozzle"]},
}


def test_the_base_is_the_slicers_own_process_nearest_the_layer(tmp_path, monkeypatch):
    exe = _slicer(tmp_path, monkeypatch, BAMBU)
    roots = F.profile_roots(exe)
    assert F.find_base(roots, "Bambu Lab", "P3C", 0.4, 0.16)["name"] == "0.16mm High Quality @BBL P3C"
    assert F.find_base(roots, "Bambu Lab", "P3C", 0.4, 0.2)["name"] == "0.20mm Standard @BBL P3C"
    # A process named for another printer but made for this one too (Bambu shares X1C's with the P1S).
    assert F.find_base(roots, "Bambu Lab", "P1S", 0.4, 0.2)["name"] == "0.16mm Standard @BBL X1C"
    assert F.find_base(roots, "Creality", "K1", 0.4, 0.2) is None


@pytest.fixture
def furry(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "la"))
    path = tmp_path / "body.stl"
    trimesh.creation.box((10, 10, 10)).export(path)
    svc = MeshService(autosave=False)
    svc.load(str(path))
    return svc


def test_the_settings_file_inherits_the_printers_process_and_changes_only_what_hair_needs(furry, tmp_path, monkeypatch):
    _slicer(tmp_path, monkeypatch, BAMBU)
    shown = furry.fur_slicer_settings([HAIR], "mm", "bambu")
    assert shown["success"] and shown["preset"] and shown["slicer"] == "Bambu Studio"
    out = furry.export_fur_settings(str(tmp_path / "fur settings"), [HAIR], "mm", "bambu", P3C)
    assert out["output_path"].endswith(".json") and "Import Configs" in out["steps"][0]
    with open(out["output_path"], encoding="utf-8") as handle:
        data = json.load(handle)
    assert data["inherits"] == "0.16mm High Quality @BBL P3C"
    assert data["name"] == data["print_settings_id"] == "0.16mm High Quality @BBL P3C - Meshwright fur"
    assert data["version"] == "02.09.00.89" and data["from"] == "User"
    assert data["layer_height"] == "0.16" and data["initial_layer_print_height"] == "0.2"
    assert data["enable_support"] == "0" and "thick_bridges" not in data
    assert not os.path.exists(out["output_path"] + ".part")


def test_what_cannot_be_done_is_said_in_words(furry, tmp_path, monkeypatch):
    _slicer(tmp_path, monkeypatch, BAMBU)
    with pytest.raises(ServiceError, match="Choose the slicer"):
        furry.fur_settings_preset([HAIR], "mm", "", P3C)
    with pytest.raises(ServiceError, match="Print check first"):
        furry.fur_settings_preset([HAIR], "mm", "bambu", "")
    with pytest.raises(ServiceError, match="no settings of its own for the Creality K1"):
        furry.fur_settings_preset([HAIR], "mm", "bambu", "creality|k1")
    with pytest.raises(ServiceError, match="need no special slicer settings"):
        furry.fur_settings_preset([{"style": "bumps", "side": "+z"}], "mm", "bambu", P3C)


def test_fuzz_reaches_the_settings_and_only_on_fuzzy_areas(furry):
    rows = {r["key"]: r["value"] for r in
            furry.fur_slicer_settings([{"style": "fuzzy", "side": "+x", "fuzz": "shaggy"}], "mm", "bambu")["rows"]}
    assert rows["fuzzy_skin_thickness"] == "1"
    with pytest.raises(ServiceError, match="Fuzz is for fuzzy areas"):
        furry.fur_preview([{"style": "porcupine", "side": "+z", "fuzz": "fur"}])
    with pytest.raises(ServiceError, match="felt, fur or shaggy"):
        furry.fur_preview([{"style": "fuzzy", "side": "+x", "fuzz": "wild"}])
