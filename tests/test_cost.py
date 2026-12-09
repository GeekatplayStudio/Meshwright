"""Cost and time: material, money and print time estimated from the model's volume and surface."""
import math

import numpy as np
import pytest
import trimesh

from engine import cost as C


def _cube(side=20.0):
    mesh = trimesh.creation.box((side, side, side))
    mesh.apply_translation((0, 0, side / 2))
    return mesh


# ---------------------------------------------------------------- filament
def test_a_cube_is_shell_plus_sparse_infill():
    out = C.estimate(_cube(), nozzle_mm=0.4, layer_mm=0.2, infill_percent=15)
    line = 0.4 * C.LINE_WIDTH_FACTOR
    shell = 4 * 400 * 2 * line + 400 * 5 * 0.2 + 400 * 3 * 0.2         # four sides, top, bottom (mm³)
    assert out["volume_cm3"] == 8.0
    assert out["shell_cm3"] == pytest.approx(shell / 1000, abs=0.01)
    assert out["infill_cm3"] == pytest.approx((8000 - shell) * 0.15 / 1000, abs=0.01)
    plastic = shell + (8000 - shell) * 0.15
    assert out["grams"] == pytest.approx(plastic / 1000 * 1.24, abs=0.06)
    assert out["metres"] == pytest.approx(plastic / (math.pi * 0.875 ** 2) / 1000, abs=0.01)
    assert out["layers"] == 100 and out["cost"] is None and not out["calibrated"]
    assert any("Supports" in n for n in out["notes"])


def test_more_infill_and_a_denser_material_weigh_more():
    light = C.estimate(_cube(), infill_percent=10)
    heavy = C.estimate(_cube(), infill_percent=40)
    petg = C.estimate(_cube(), infill_percent=10, material="petg")
    assert light["grams"] < heavy["grams"] and light["grams"] < petg["grams"]
    assert C.estimate(_cube(), infill_percent=100)["grams"] == pytest.approx(8.0 * 1.24, abs=0.06)


def test_a_thin_model_prints_solid():
    plate = trimesh.creation.box((40, 40, 1.0))
    out = C.estimate(plate)
    assert out["infill_cm3"] == 0 and any("solid" in n for n in out["notes"])


def test_price_gives_money_and_purge_counts_towards_it():
    out = C.estimate(_cube(), price_per_kg=25.0, changes=100, change="single_nozzle")
    assert out["purge_g"] == pytest.approx(100 * C.PURGE_G["single_nozzle"])
    assert out["total_g"] == pytest.approx(out["grams"] + out["purge_g"], abs=0.11)
    assert out["cost"] == pytest.approx(out["total_g"] / 1000 * 25.0, abs=0.01)
    assert out["swap_seconds"] == 100 * C.CHANGE_SECONDS["single_nozzle"]
    tool = C.estimate(_cube(), changes=100, change="toolchanger", purge_g=0.0)
    assert tool["purge_g"] == 0 and tool["seconds"] < out["seconds"]


def test_a_fast_printer_is_quicker_than_a_classic_one():
    assert C.estimate(_cube(), speed="fast")["seconds"] < C.estimate(_cube(), speed="classic")["seconds"]


def test_an_unknown_material_and_an_open_mesh_are_refused_with_what_to_do():
    with pytest.raises(C.NotEstimable, match="PLA"):
        C.estimate(_cube(), material="wood")
    open_box = _cube()
    open_box.update_faces(np.arange(len(open_box.faces)) > 0)
    with pytest.raises(C.NotEstimable, match="Repair"):
        C.estimate(open_box)


def test_the_model_unit_scales_everything():
    cm = trimesh.creation.box((2.0, 2.0, 2.0))                         # 2 cm, made in centimetres
    assert C.estimate(cm, mm_per_unit=10.0)["grams"] == pytest.approx(C.estimate(_cube())["grams"], abs=0.01)
    tiny = trimesh.creation.box((0.5, 0.5, 0.5))                       # half a millimetre: metres, likely
    assert any("metres or inches" in n for n in C.estimate(tiny)["notes"])


def test_a_flat_tag_in_millimetres_is_not_called_metres_or_inches():
    tag = trimesh.creation.box((40.0, 20.0, 0.6))                      # 3 layers, 40 mm across
    assert not any("metres or inches" in n for n in C.estimate(tag)["notes"])


# ---------------------------------------------------------------- resin
def test_resin_is_volume_plus_supports_and_time_is_per_layer():
    out = C.estimate(_cube(), technology="resin", layer_mm=0.05, price_per_litre=40.0)
    assert out["ml"] == pytest.approx(8.0 * (1 + C.RESIN_SUPPORT_SHARE), abs=0.05)
    assert out["layers"] == 400 and out["seconds"] == 400 * C.RESIN_SECONDS_PER_LAYER
    assert out["cost"] == pytest.approx(out["ml"] / 1000 * 40.0, abs=0.01)
    assert any("Hollowing" in n for n in out["notes"])


# ---------------------------------------------------------------- calibration
def test_calibrating_to_the_slicer_makes_the_next_estimate_match_it():
    first = C.estimate(_cube(), changes=10)
    factors = C.calibration_from(first, slicer_grams=first["grams"] * 1.3, slicer_minutes=first["seconds"] / 60 * 0.8)
    again = C.estimate(_cube(), changes=10, calibration=factors)
    assert again["grams"] == pytest.approx(first["grams"] * 1.3, rel=0.01)
    assert again["seconds"] == pytest.approx(first["seconds"] * 0.8, rel=0.01)
    assert again["calibrated"] and again["band"]["material"] < first["band"]["material"]
    # Calibrating a second time against the same slicer numbers changes nothing.
    same = C.calibration_from(again, slicer_grams=again["grams"], slicer_minutes=again["seconds"] / 60,
                              before=factors)
    assert same == pytest.approx(factors, rel=0.01)


def test_an_absurd_slicer_number_is_refused():
    first = C.estimate(_cube())
    with pytest.raises(C.NotEstimable, match="four times"):
        C.calibration_from(first, slicer_grams=first["grams"] * 10)


def test_a_slicer_time_shorter_than_the_swaps_says_so():
    painted = C.estimate(_cube(), changes=300)
    swaps = painted["swap_seconds"]
    with pytest.raises(C.NotEstimable, match="shorter than the filament changes"):
        C.calibration_from(painted, slicer_minutes=swaps / 60 * 0.5)


def test_speed_and_change_kind_follow_the_printer():
    assert C.speed_class({"maker": "Bambu Lab", "model": "A1 mini"}) == "fast"
    assert C.speed_class({"maker": "Creality", "model": "Ender 3 S1 Pro"}) == "classic"
    assert C.speed_class({"maker": "x", "model": "y", "speed": "classic"}) == "classic"
    assert C.change_kind({"colour_system": "7 toolheads"}) == "toolchanger"
    assert C.change_kind({"colour_system": "AMS lite"}) == "single_nozzle"


def test_a_long_print_reads_in_hours_and_days():
    assert C._duration(30) == "1 min" and C._duration(3 * 3600 + 5 * 60) == "3 h 05 min"
    assert C._duration(50 * 3600) == "2 d 2 h"


# ---------------------------------------------------------------- the service
def test_the_service_estimates_calibrates_and_forgets(tmp_path, monkeypatch):
    from engine.service import MeshService, ServiceError
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    _cube().export(tmp_path / "cube.stl")
    svc = MeshService(autosave=False)
    svc.load(str(tmp_path / "cube.stl"))
    a1 = svc.estimate_cost("bambu lab|a1 mini", price_per_kg=20)["estimate"]
    assert a1["printer"] == "Bambu Lab A1 mini" and a1["speed"] == "fast" and a1["cost"] > 0
    ender = svc.estimate_cost("creality|ender 3 s1 pro")["estimate"]
    assert ender["grams"] == a1["grams"] and ender["seconds"] > a1["seconds"]

    cal = svc.calibrate_cost(slicer_grams=a1["grams"] * 1.2, slicer_minutes=a1["seconds"] / 60,
                             printer_id="bambu lab|a1 mini")
    assert cal["estimate"]["calibrated"] and cal["estimate"]["grams"] == pytest.approx(a1["grams"] * 1.2, abs=0.1)
    # Kept for that printer, across a fresh start, and only for it.
    again = MeshService(autosave=False)
    again.load(str(tmp_path / "cube.stl"))
    assert again.estimate_cost("bambu lab|a1 mini")["estimate"]["calibrated"]
    assert not again.estimate_cost("creality|ender 3 s1 pro")["estimate"]["calibrated"]
    again.reset_cost_calibration("bambu lab|a1 mini")
    assert not again.estimate_cost("bambu lab|a1 mini")["estimate"]["calibrated"]
    assert "cost_estimate" in again.report()

    with pytest.raises(ServiceError, match="grams or the print time"):
        svc.calibrate_cost(printer_id="bambu lab|a1 mini")


def test_a_painted_model_adds_its_filament_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    from tests.test_filament_changes import _painted_service
    svc = _painted_service(tmp_path)
    svc.reduce_colours(4)
    out = svc.estimate_cost("bambu lab|a1 mini")["estimate"]
    plan = svc.filament_changes(holds=4)["plan"]
    assert out["changes"] == plan["changes"] > 0 and out["purge_g"] > 0 and out["swap_seconds"] > 0
    p3c = svc.estimate_cost("bambu lab|p3c")["estimate"]
    assert p3c["change_kind"] == "toolchanger" and p3c["purge_g"] < out["purge_g"]


def test_an_assistant_can_ask_what_a_print_costs():
    pytest.importorskip("mcp")
    from tests.test_mcp_server import _json, _session

    async def work(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["estimate_cost"].annotations.read_only_hint
        await _json(client, "load_demo")
        refused = await _json(client, "estimate_cost", {"printer_id": "bambu lab|a1 mini"})
        assert not refused["success"] and "Repair" in refused["error"]       # the demo is broken on purpose
        await _json(client, "repair")
        return await _json(client, "estimate_cost", {"printer_id": "bambu lab|a1 mini", "price_per_kg": 20})
    out = _session(work)
    assert out["success"] and out["estimate"]["grams"] > 0 and out["estimate"]["cost"] > 0
