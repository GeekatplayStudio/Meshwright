"""Load plan (which filament in which slot) and purge per colour pair: engine/slots.py."""
import numpy as np
import pytest
import trimesh

from engine import filament_changes as FCH
from engine import printers as P
from engine import slots as S

RED, GREEN, BLUE, WHITE, BLACK = "#D02020", "#20A040", "#2040D0", "#F4F4F4", "#151515"


def pal(*hexes):
    return [{"slot": i + 1, "hex": h, "name": f"f{i + 1}"} for i, h in enumerate(hexes)]


def machine(model):
    m = next((m for m in P.catalogue()["machines"] if m["model"] == model and not m.get("mine")), None)
    assert m is not None, model
    return m


# ------------------------------------------------------------------ layout and labels
def test_layouts_follow_the_slots_type():
    assert S.layout(machine("X1 Carbon")) == "ams_chain"
    assert S.layout(machine("MK4S")) == "mmu"
    assert S.layout(machine("XL")) == "toolchanger"
    assert S.layout(machine("P3C")) == "toolchanger"         # heads that each carry a filament
    assert S.layout(machine("H2D")) == "ams_chain"           # two nozzles fed from AMS units
    assert S.layout(None) == "single"


def test_labels_read_like_the_printer():
    assert S.slot_label(0, "ams_chain", "AMS") == "AMS 1, slot 1"
    assert S.slot_label(5, "ams_chain", "AMS") == "AMS 2, slot 2"
    assert S.slot_label(2, "mmu", "MMU3") == "MMU3 slot 3"
    assert S.slot_label(3, "toolchanger") == "Tool 4"
    assert S.unit_name(machine("K2 Plus")) == "CFS"
    assert S.unit_name(machine("X1 Carbon")) == "AMS"


# ------------------------------------------------------------------ load plan
def test_no_spools_known_fills_slots_in_order():
    plan = S.load_plan(pal(RED, GREEN, BLUE), [1, 2, 3], 4, machine("X1 Carbon"), None)
    assert [r["filament"] for r in plan["rows"]] == [1, 2, 3]
    assert [r["slot"] for r in plan["rows"]] == [1, 2, 3]
    assert {r["action"] for r in plan["rows"]} == {"load"}
    assert plan["slicer"] == {1: "AMS 1, slot 1", 2: "AMS 1, slot 2", 3: "AMS 1, slot 3"}
    assert plan["spools_known"] is False


def test_filaments_go_where_their_spool_is_loaded():
    spools = [{"hex": BLUE}, {"hex": "#202020"}, {"hex": RED}]     # blue, near-black, red
    plan = S.load_plan(pal(RED, GREEN, BLUE), [1, 2, 3], 4, machine("X1 Carbon"), spools)
    by_filament = {r["filament"]: r for r in plan["rows"]}
    assert by_filament[1]["slot"] == 3 and by_filament[1]["action"] == "ready"
    assert by_filament[3]["slot"] == 1 and by_filament[3]["action"] == "ready"
    # Green matches nothing: the empty slot 4 before unloading the black in slot 2.
    assert by_filament[2]["slot"] == 4 and by_filament[2]["action"] == "load"
    assert plan["counts"] == {"ready": 2, "close": 0, "load": 1, "replace": 0}


def test_a_near_shade_is_close_not_ready():
    plan = S.load_plan(pal("#D02020"), [1], 4, machine("X1 Carbon"), [{"hex": "#B03838"}])
    assert plan["rows"][0]["action"] == "close"
    assert S.SAME < plan["rows"][0]["distance"] <= S.CLOSE


def test_a_full_printer_replaces_the_spool_nobody_wants():
    spools = [{"hex": RED}, {"hex": "#FFD000"}]
    plan = S.load_plan(pal(RED, BLUE), [1, 2], 2, machine("X1 Carbon"), spools)
    by_filament = {r["filament"]: r for r in plan["rows"]}
    assert by_filament[1]["action"] == "ready" and by_filament[1]["slot"] == 1
    assert by_filament[2]["action"] == "replace" and by_filament[2]["slot"] == 2
    assert by_filament[2]["spool"]["hex"] == "#FFD000"


def test_each_spool_serves_one_filament():
    plan = S.load_plan(pal(RED, "#C82828"), [1, 2], 4, machine("X1 Carbon"), [{"hex": RED}])
    slots = [r["slot"] for r in plan["rows"]]
    assert len(set(slots)) == 2
    assert sum(r["action"] in ("ready", "close") for r in plan["rows"]) == 1


def test_only_what_fits_is_planned_and_numbers_outside_the_palette_dropped():
    plan = S.load_plan(pal(RED, GREEN, BLUE, WHITE, BLACK), [1, 2, 3, 4, 9], 4, machine("X1 Carbon"))
    assert [r["filament"] for r in plan["rows"]] == [1, 2, 3, 4]


def test_one_filament_printer_has_one_holder():
    plan = S.load_plan(pal(RED, GREEN), [1], 1, machine("X1 Carbon"))
    assert plan["kind"] == "single" and plan["rows"][0]["label"] == "The spool holder"


def test_units_needed_for_a_chain():
    plan = S.load_plan(pal(*[RED, GREEN, BLUE, WHITE, BLACK, "#FFD000"]), [1, 2, 3, 4, 5, 6], 8,
                       machine("X1 Carbon"))
    assert plan["units_needed"] == 2
    assert plan["rows"][5]["label"] == "AMS 2, slot 2"


# ------------------------------------------------------------------ planner additions
def _two_colour_tower():
    """A box whose lower half is filament 1 and upper half 2, with a 3 on the sides of the middle."""
    mesh = trimesh.creation.box(extents=(10, 10, 10))
    mesh.apply_translation((0, 0, 5))
    z = mesh.triangles_center[:, 2]
    slots = np.where(z < 5, 1, 2).astype(np.uint8)
    return mesh, slots


def test_plan_lists_transitions_and_tower_layers():
    mesh, slots = _two_colour_tower()
    out = FCH.plan(mesh, slots, 0.2, 4)
    total = sum(n for _, _, n in out["transitions"])
    assert total == out["changes"]
    assert all(a != b for a, b, _ in out["transitions"])
    if out["changes"]:
        assert 0 < out["tower_layers"] <= out["layers"]
    else:
        assert out["tower_layers"] == 0


# ------------------------------------------------------------------ purge
def test_pale_after_dark_flushes_most():
    up = S.flush_mm3(BLACK, WHITE)
    down = S.flush_mm3(WHITE, BLACK)
    hue = S.flush_mm3(RED, GREEN)
    same = S.flush_mm3(RED, "#D02424")
    assert up > hue > down >= same
    assert S.NOZZLE_MM3 < same and up <= S.FLUSH_MAX_MM3
    # Within the range Bambu Studio flushes on X1/P1 (about 167 to 900 mm³).
    for v in (up, down, hue, same):
        assert 160 <= v <= 900


def test_small_nozzle_flushes_less():
    assert S.flush_mm3(RED, GREEN, 92.0) < S.flush_mm3(RED, GREEN)


def test_purge_sums_its_pairs_and_lists_the_costliest():
    palette = pal(BLACK, WHITE, RED)
    out = S.purge(palette, [[1, 2, 10], [2, 1, 10], [2, 3, 4]], machine("X1 Carbon"), 30, 0.2)["purge"]
    assert out["kind"] == "flush" and out["changes"] == 24
    expected = (10 * (S.flush_mm3(BLACK, WHITE) + S.PRIME_MM3) + 10 * (S.flush_mm3(WHITE, BLACK) + S.PRIME_MM3)
                + 4 * (S.flush_mm3(WHITE, RED) + S.PRIME_MM3))
    assert out["mm3"] == pytest.approx(expected, abs=0.1)
    assert out["pairs"][0]["from"] == 1 and out["pairs"][0]["to"] == 2
    assert out["tower_mm"] == 6.0
    # Bambu's worked example lands about 0.54 g a change with the tower: same order here.
    assert 0.2 < out["each_g"] < 1.2


def test_tool_changers_and_mmu3_purge_a_set_amount():
    tc = S.purge(pal(BLACK, WHITE), [[1, 2, 5]], machine("XL"))["purge"]
    assert tc["kind"] == "toolchanger" and tc["mm3"] == 5 * S.TOOLCHANGER_MM3
    mmu = S.purge(pal(BLACK, WHITE), [[1, 2, 5]], machine("MK4S"))["purge"]
    assert mmu["kind"] == "mmu3" and mmu["mm3"] == 5 * S.MMU3_MM3


def test_purge_ignores_unknown_filaments_and_nothing_is_nothing():
    out = S.purge(pal(RED), [[1, 7, 3], [1, 1, 0]], machine("X1 Carbon"))["purge"]
    assert out["changes"] == 0 and out["grams"] == 0 and out["each_g"] == 0 and out["notes"] == []


# ------------------------------------------------------------------ through the service
def test_service_plan_carries_load_and_purge_and_cost_uses_it(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    from tests.test_filament_changes import _painted_service
    svc = _painted_service(tmp_path)
    svc.reduce_colours(4)
    plan = svc.filament_changes(printer_id="bambu lab|x1 carbon")["plan"]
    load, flushed = plan["load"], plan["purge"]
    assert load["kind"] == "ams_chain" and load["spools_known"] is False
    assert sorted(load["slicer"]) == sorted(plan["used"]) and load["later"] == []
    assert flushed["kind"] == "flush" and flushed["changes"] == plan["changes"] > 0
    cost = svc.estimate_cost("bambu lab|x1 carbon")["estimate"]
    assert cost["purge_g"] == pytest.approx(flushed["grams"], abs=0.2)
    # A purge typed in the box still wins.
    typed = svc.estimate_cost("bambu lab|x1 carbon", purge_g=0.1)["estimate"]
    assert typed["purge_g"] == pytest.approx(0.1 * plan["changes"], abs=0.1)
    # PETG weighs more than PLA: the same purge in mm³ weighs more.
    petg = svc.estimate_cost("bambu lab|x1 carbon", material="PETG")["estimate"]
    assert petg["purge_g"] >= cost["purge_g"]

    # One of My printers with its spools loaded: filaments go where their colour is.
    first = plan["load"]["rows"][0]
    saved = svc.save_my_printer({"printer_id": "bambu lab|x1 carbon", "nickname": "Shelf X1",
                                 "spools": [{"hex": "#123456"}, {"hex": "#654321"}, {"hex": first["hex"]}]})
    mine = svc.filament_changes(printer_id="my|" + saved["printer"]["id"])["plan"]
    row = next(r for r in mine["load"]["rows"] if r["filament"] == first["filament"])
    assert mine["load"]["spools_known"] is True
    assert row["slot"] == 3 and row["action"] == "ready" and row["label"] == "AMS 1, slot 3"


def test_more_filaments_than_slots_lists_the_later_ones(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    from tests.test_filament_changes import _painted_service
    svc = _painted_service(tmp_path)
    svc.reduce_colours(6)
    plan = svc.filament_changes(holds=4, printer_id="bambu lab|x1 carbon")["plan"]
    assert not plan["fits"]
    assert len(plan["load"]["rows"]) == 4
    assert sorted(plan["load"]["later"] + list(plan["load"]["slicer"])) == sorted(plan["used"])


# ------------------------------------------------------------------ review fixes
def test_a_spool_without_a_usable_colour_is_an_empty_slot():
    plan = S.load_plan(pal(RED, BLUE), [1, 2], 4, machine("X1 Carbon"),
                       [{"material": "PLA"}, {"hex": "not a colour"}, {"hex": RED}])
    by_filament = {r["filament"]: r for r in plan["rows"]}
    assert by_filament[1]["slot"] == 3 and by_filament[1]["action"] == "ready"
    assert by_filament[2]["slot"] == 1 and by_filament[2]["action"] == "load"


def test_two_nozzles_and_two_filaments_switch_rather_than_flush():
    two = S.purge(pal(BLACK, WHITE), [[1, 2, 5], [2, 1, 5]], machine("H2D"))["purge"]
    assert two["kind"] == "toolchanger"
    three = S.purge(pal(BLACK, WHITE, RED), [[1, 2, 5], [2, 3, 5]], machine("H2D"))["purge"]
    assert three["kind"] == "flush"


def test_pauses_by_hand_have_no_tower_note():
    out = S.purge(pal(BLACK, WHITE), [[1, 2, 3]], machine("X1 Carbon"), by_hand=3)["purge"]
    assert not any("prime tower" in n for n in out["notes"])


def test_more_spools_than_the_machine_holds_means_units_were_added(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    from engine import my_printers as MY
    saved = MY.save({"printer_id": "bambu lab|x1 carbon", "nickname": "Two AMS",
                     "spools": [{"hex": h} for h in (RED, GREEN, BLUE, WHITE, BLACK, "#FFD000")]})
    m = P.find("my|" + saved["printer"]["id"])
    assert P.filament_slots(m) == 6 and len(m["spools"]) == 6
    plan = S.load_plan(pal(RED, "#FFD000"), [1, 2], P.filament_slots(m), m, m["spools"])
    yellow = next(r for r in plan["rows"] if r["filament"] == 2)
    assert yellow["slot"] == 6 and yellow["label"] == "AMS 2, slot 2" and yellow["action"] == "ready"
