"""
A printer's tools for colour mixing (2.4.8, PRD milestone M2b): the default loadout for
each number of tools, the two machines whose tools the table knows, the person's own
changes kept per printer, and what mixing costs in tool changes, counted on models
whose answer can be worked out by hand.
"""
import json
import os

import numpy as np
import pytest
import trimesh

from engine import cost as COST
from engine import printers
from engine.cmyk import palette as PALETTE
from engine.cmyk import plan as MIX
from engine.cmyk import tools as TOOLS

P3C, XL, A1_MINI, MK4S, ENDER = ("bambu lab|p3c", "prusa|xl", "bambu lab|a1 mini", "prusa|mk4s",
                                 "creality|ender 3 v3")
CMYWK = ["C", "M", "Y", "W", "K"]


@pytest.fixture(autouse=True)
def scratch_settings(tmp_path, monkeypatch):
    """Every test keeps its settings.json in its own folder, never the real one."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(printers, "_installed", list)          # this PC's slicer is not the point


@pytest.fixture
def svc():
    from engine.service import MeshService
    service = MeshService(autosave=False)
    yield service
    service.close()


def _codes(tools, role="colour"):
    return [s.get("code") for s in tools["slots"] if s["role"] == role]


def _roles(tools):
    return [s["role"] for s in tools["slots"]]


def _settings():
    path = os.path.join(os.environ["LOCALAPPDATA"], "Meshwright", "settings.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# ---------------------------------------------------------------- default loadouts
def test_four_five_seven_and_nine_tools_get_the_loadouts_of_the_profile_table():
    four, five, seven, nine = (TOOLS.default_slots(n) for n in (4, 5, 7, 9))
    assert [s["code"] for s in four] == ["C", "M", "Y", "W"] and _roles({"slots": four}) == ["colour"] * 4
    assert [s["code"] for s in five] == CMYWK and _roles({"slots": five}) == ["colour"] * 5
    assert _roles({"slots": seven}) == ["colour"] * 5 + ["support", "spare"]
    assert [s.get("code") for s in seven[:5]] == CMYWK
    assert _roles({"slots": nine}) == ["colour"] * 7 + ["support", "spare"]
    assert [s["code"] for s in nine[:7]] == CMYWK + ["O", "G"]
    # The colours are the ones the mixing model was fitted on, and the two spot colours.
    assert [s["hex"] for s in five] == [i["hex"] for i in MIX.DEFAULT_INKS]
    assert [s["hex"] for s in nine[5:7]] == ["#FF6133", "#6A9139"]


@pytest.mark.parametrize("count, colours", [(1, 1), (2, 2), (3, 3), (6, 5), (8, 5), (12, 5)])
def test_any_other_number_of_tools_mixes_from_as_much_of_cmywk_as_fits_and_the_rest_are_spare(count, colours):
    slots = TOOLS.default_slots(count)
    assert len(slots) == count
    assert [s["code"] for s in slots[:colours]] == CMYWK[:colours]
    assert _roles({"slots": slots}) == ["colour"] * colours + ["spare"] * (count - colours)


def test_the_spot_colours_lie_outside_what_cmywk_can_mix():
    """Why orange and green: a spot colour that CMYWK can already mix adds nothing."""
    from engine import colour_math as CM
    labs = np.array([r["lab"] for r in PALETTE.build([i["hex"] for i in MIX.DEFAULT_INKS])["recipes"]])
    for ink in TOOLS.SPOT_INKS:
        assert float(np.min(CM.delta_e2000(CM.hex_to_lab(ink["hex"]), labs))) > 6.0, ink["name"]


# ---------------------------------------------------------------- the table
def test_only_the_p3c_and_the_xl_carry_tools_in_the_table_and_they_match_their_filaments():
    machines = {m["id"]: m for m in printers.catalogue()["machines"]}
    assert {i for i, m in machines.items() if "tools" in m} == {P3C, XL}
    for printer_id in (P3C, XL):
        tools = TOOLS.default_tools(machines[printer_id])
        assert tools["count"] == machines[printer_id]["filaments"] == len(tools["slots"])


def test_the_p3c_is_seven_tools_on_a_toolchanger_with_the_quoted_six_second_swap(svc):
    out = svc.cmyk_tools(P3C)
    tools = out["tools"]
    assert out["success"] and out["printer"] == {"id": P3C, "maker": "Bambu Lab", "model": "P3C"}
    assert tools["count"] == 7 and tools["change"] == {"kind": "toolchanger", "seconds": 6.0, "purge_g": 0.0}
    assert _roles(tools) == ["colour"] * 5 + ["support", "spare"]
    assert _codes(tools) == CMYWK and [s["hex"] for s in tools["slots"][:5]] == [i["hex"] for i in MIX.DEFAULT_INKS]
    assert tools["slots"][6] == {"role": "spare", "filament": "tpu"}
    assert all(s["nozzle_mm"] == 0.4 for s in tools["slots"][:6])
    assert out["colour_slots"] == 5 and not out["custom"] and out["warnings"] == []


def test_the_xl_is_five_toolheads_timed_like_any_tool_changer_since_no_swap_time_is_published(svc):
    tools = svc.cmyk_tools(XL)["tools"]
    assert tools["count"] == 5 and _codes(tools) == CMYWK
    assert tools["change"] == {"kind": "toolchanger", "seconds": COST.CHANGE_SECONDS["toolchanger"],
                               "purge_g": COST.PURGE_G["toolchanger"]}


# ---------------------------------------------------------------- worked out from the colour system
def test_a_single_nozzle_printer_gets_its_tools_from_its_colour_system_and_a_warning(svc):
    a1 = svc.cmyk_tools(A1_MINI)
    assert a1["tools"]["count"] == 4 and _codes(a1["tools"]) == ["C", "M", "Y", "W"]
    assert a1["tools"]["change"] == {"kind": "single_nozzle", "seconds": COST.CHANGE_SECONDS["single_nozzle"],
                                     "purge_g": COST.PURGE_G["single_nozzle"]}
    assert a1["warnings"] == [TOOLS.SINGLE_NOZZLE_WARNING]
    assert "one nozzle" in a1["warnings"][0] and "purges" in a1["warnings"][0]

    mk4s = svc.cmyk_tools(MK4S)["tools"]                   # an MMU3: five filaments, one nozzle
    assert mk4s["count"] == 5 and _codes(mk4s) == CMYWK and mk4s["change"]["kind"] == "single_nozzle"


def test_a_printer_without_a_colour_system_has_one_tool_and_is_told_mixing_needs_two(svc):
    out = svc.cmyk_tools(ENDER)
    assert out["tools"]["count"] == 1 and out["colour_slots"] == 1
    assert TOOLS.ONE_FILAMENT_WARNING in out["warnings"]


def test_no_printer_is_five_tools_on_one_nozzle_and_says_so(svc):
    out = svc.cmyk_tools()
    assert out["printer"] is None and out["tools"]["count"] == 5 and _codes(out["tools"]) == CMYWK
    assert out["tools"]["change"]["kind"] == "single_nozzle"
    assert out["warnings"] == [TOOLS.GENERIC_WARNING, TOOLS.SINGLE_NOZZLE_WARNING]


def test_an_empty_printer_means_the_one_last_chosen(svc):
    svc.cmyk_tools(P3C)
    assert svc.cmyk_tools()["printer"]["id"] == P3C
    svc.cmyk_tools(A1_MINI)
    assert svc.cmyk_tools("")["printer"]["id"] == A1_MINI


def test_unknown_and_resin_printers_are_refused_in_words(svc):
    from engine.service import ServiceError
    with pytest.raises(ServiceError, match="does not know the printer 'acme|x'"):
        svc.cmyk_tools("acme|x")
    resin = next(m["id"] for m in printers.catalogue()["machines"] if m["technology"] == "resin")
    with pytest.raises(ServiceError, match="resin printer.*Choose a filament printer"):
        svc.cmyk_tools(resin)


# ---------------------------------------------------------------- the person's own tools
def _p3c_with_orange_in_the_support_slot(svc):
    slots = [dict(s) for s in svc.cmyk_tools(P3C)["tools"]["slots"]]
    slots[5] = {"role": "colour", "hex": "#ff6133"}
    return svc.set_cmyk_tools(P3C, {"slots": slots})


def test_own_tools_are_kept_per_printer_between_runs_and_a_reset_puts_the_printers_own_back(svc):
    from engine.service import MeshService
    out = _p3c_with_orange_in_the_support_slot(svc)
    assert out["custom"] and out["colour_slots"] == 6 and _codes(out["tools"]) == CMYWK + ["O"]
    assert out["tools"]["slots"][5]["hex"] == "#FF6133"
    assert out["tools"]["change"]["seconds"] == 6.0                # how it changes stays the machine's
    assert P3C in _settings()["cmyk_tools"]

    again = MeshService(autosave=False)                             # the next run
    kept = again.cmyk_tools(P3C)
    assert kept["custom"] and kept["tools"] == out["tools"]
    assert not again.cmyk_tools(XL)["custom"]                       # other printers are their own
    again.close()

    back = svc.set_cmyk_tools(P3C, None)
    assert not back["custom"] and back["colour_slots"] == 5 and _roles(back["tools"])[5] == "support"
    assert "cmyk_tools" not in _settings()


def test_tools_set_back_by_hand_to_the_printers_own_are_not_kept_as_custom(svc):
    _p3c_with_orange_in_the_support_slot(svc)
    own = [dict(s) for s in svc.set_cmyk_tools(P3C, None)["tools"]["slots"]]
    _p3c_with_orange_in_the_support_slot(svc)
    out = svc.set_cmyk_tools(P3C, {"slots": own})
    assert not out["custom"] and _roles(out["tools"])[5] == "support"
    assert "cmyk_tools" not in _settings()


def test_a_recoloured_tool_takes_the_name_and_letter_of_its_new_colour(svc):
    slots = [dict(s) for s in svc.cmyk_tools(P3C)["tools"]["slots"]]
    slots[0]["hex"] = "#D02020"                    # still says filament "cyan", code "C"
    out = svc.set_cmyk_tools(P3C, {"slots": slots})["tools"]
    assert out["slots"][0]["code"] == "R" and "red" in out["slots"][0]["filament"]


def test_a_tool_switched_to_colour_without_one_gets_the_first_default_not_in_use(svc):
    slots = [dict(s) for s in svc.cmyk_tools(P3C)["tools"]["slots"]]
    slots[5] = {"role": "colour"}
    slots[6] = {"role": "Color"}                   # spelled either way
    out = svc.set_cmyk_tools(P3C, {"slots": slots})["tools"]
    assert _codes(out) == CMYWK + ["O", "G"] and out["slots"][6]["hex"] == "#6A9139"


def test_a_printer_not_in_the_table_may_have_any_number_of_tools(svc):
    out = svc.set_cmyk_tools("", {"slots": [{"role": "colour", "hex": "#FFFFFF"}, {"role": "colour",
                                            "hex": "#000000"}, {"role": "off"}]})
    assert out["printer"] is None and out["custom"] and out["tools"]["count"] == 3


@pytest.mark.parametrize("tools, says", [
    ({"slots": [{"role": "colour"}] * 5}, "Bambu Lab P3C has 7 tools, but 5 were given"),
    ({"count": 6, "slots": [{"role": "colour"}] * 7}, "says 6 tools but describes 7"),
    ({"slots": [{"role": "paint"}] + [{"role": "spare"}] * 6}, "Tool 1's role must be Colour, Support, Spare or Off"),
    ({"slots": [{"role": "colour", "hex": "blue"}] + [{"role": "spare"}] * 6}, "Tool 1's colour 'blue' is not a colour"),
    ({"slots": [{"role": "spare"}] * 7}, "At least one tool must be a colour tool"),
    ({"slots": [{"role": "colour", "nozzle_mm": 40}] + [{"role": "spare"}] * 6}, "nozzle must be between"),
    ({"slots": "all colour"}, "was not understood"),
    ("seven", "was not understood"),
])
def test_bad_tools_are_refused_with_a_sentence_that_says_what_to_change(svc, tools, says):
    from engine.service import ServiceError
    with pytest.raises(ServiceError, match=says.replace("(", r"\(")):
        svc.set_cmyk_tools(P3C, tools)
    assert "cmyk_tools" not in _settings()


def test_more_than_nine_colour_tools_are_refused(svc):
    from engine.service import ServiceError
    many = [{"role": "colour", "hex": f"#{v:02X}{v:02X}{v:02X}"} for v in range(0, 250, 25)]
    with pytest.raises(ServiceError, match="at most 9 colour tools; 10 are marked Colour"):
        svc.set_cmyk_tools("", {"slots": many})


def test_saved_tools_that_no_longer_fit_the_printer_are_not_used_and_it_says_so(svc):
    from engine import settings as SETTINGS
    SETTINGS.put("cmyk_tools", {P3C: {"slots": [{"role": "colour", "hex": "#FFFFFF"}] * 3}})
    out = svc.cmyk_tools(P3C)
    assert not out["custom"] and out["tools"]["count"] == 7 and out["warnings"] == [TOOLS.STALE_WARNING]


# ---------------------------------------------------------------- layer alternation
@pytest.mark.parametrize("parts, pattern", [
    ([[0, 1], [2, 3]], [0, 2, 2, 2]),               # 1:3 is C, Y, Y, Y
    ([[0, 3], [2, 1]], [0, 0, 0, 2]),
    ([[0, 1], [2, 1]], [0, 2]),                     # 1:1 is C, Y
    ([[0, 1], [1, 1], [2, 1]], [0, 1, 2]),          # 1:1:1 is C, M, Y
    ([[4, 1]], [4]),                                # a pure colour is itself every layer
])
def test_a_recipe_repeats_its_layers_in_order(parts, pattern):
    assert TOOLS.layer_pattern(parts) == pattern


def _present(rows):
    """A layer table: row s (1-based) is True on the layers listed for filament s."""
    layers = 1 + max(max(r) for r in rows)
    table = np.zeros((len(rows) + 1, layers), dtype=bool)
    for number, row in enumerate(rows, start=1):
        table[number, list(row)] = True
    return table


P3C_CHANGE = {"kind": "toolchanger", "seconds": 6.0, "purge_g": 0.0}


def test_one_recipe_of_one_to_three_changes_tool_twice_every_four_layers():
    # Layers 0-7 of C1 : Y3 print C Y Y Y C Y Y Y: C->Y at 1, Y->C at 4, C->Y at 5.
    found = TOOLS.stats(_present([range(8)]), [[[0, 1], [2, 3]]], P3C_CHANGE, 0.2)
    assert found["changes"] == 3 and found["layers"] == 8 and found["colours_used"] == 2
    assert found["max_swaps_per_layer"] == 1 and found["mean_swaps_per_layer"] == pytest.approx(3 / 8, abs=0.01)
    assert found["extra_minutes"] == pytest.approx(0.3) and found["purge_g"] == 0.0
    assert found["change_kind"] == "toolchanger" and found["layer_mm"] == 0.2


def test_a_tool_visits_each_layer_once_however_many_faces_use_it():
    # Two recipes sharing yellow on the same four layers: C1:Y1 and M1:Y1 put C+M on
    # even layers and Y on odd ones. Layer 0: C, M (1 change, loading C is free);
    # layer 1: Y (1); layer 2: C, M (2); layer 3: Y (1). Yellow is one visit, not two.
    found = TOOLS.stats(_present([range(4), range(4)]), [[[0, 1], [2, 1]], [[1, 1], [2, 1]]], P3C_CHANGE, 0.2)
    assert found["changes"] == 5 and found["max_swaps_per_layer"] == 2 and found["colours_used"] == 3


def test_a_layer_that_starts_on_the_tool_the_last_one_ended_on_does_not_change_for_it():
    # Pure cyan beside pure black on three layers. Each layer ends on a tool the next
    # one has: K C | C K | K C, so after the first load every layer costs one change.
    found = TOOLS.stats(_present([range(3), range(3)]), [[[0, 1]], [[4, 1]]], P3C_CHANGE, 0.2)
    assert found["changes"] == 3 and found["max_swaps_per_layer"] == 1


def test_minutes_and_purge_follow_the_way_the_printer_changes():
    single = {"kind": "single_nozzle", "seconds": 60.0, "purge_g": 0.3}
    found = TOOLS.stats(_present([range(8)]), [[[0, 1], [2, 3]]], single, 0.2)
    assert found["extra_minutes"] == pytest.approx(3.0) and found["purge_g"] == pytest.approx(0.9)
    assert found["change_kind"] == "single_nozzle"


# ---------------------------------------------------------------- on a painted model
def _box_service(svc, tmp_path, paint):
    """A 10 mm box, its faces in rows 1.25 mm tall, painted by `paint(mesh) -> (slots, hexes)`."""
    mesh = trimesh.creation.box((10.0, 10.0, 10.0))
    mesh.apply_translation((0, 0, 5.0))
    for _ in range(3):
        mesh = mesh.subdivide()
    path = tmp_path / "box.stl"
    mesh.export(path)
    assert svc.load(str(path))["success"]
    st = svc.current
    slots, hexes = paint(st.mesh)
    palette = [{"slot": n, "hex": h, "name": h, "share": 1.0 / len(hexes)} for n, h in enumerate(hexes, start=1)]
    svc._push_paint(st, {"slots": np.asarray(slots, dtype=np.uint8), "palette": palette}, "test_paint")
    return svc


def _recipe_hex(parts):
    recipes = PALETTE.build([i["hex"] for i in MIX.DEFAULT_INKS])["recipes"]
    return next(r["hex"] for r in recipes if r["parts"] == parts)


def _two_bands(mesh):
    # Below 5 mm: C1 : Y3. Above: pure magenta. 5 mm is a row boundary of the box.
    slots = np.where(mesh.triangles_center[:, 2] < 5.0, 1, 2)
    return slots, [_recipe_hex([[0, 1], [2, 3]]), _recipe_hex([[1, 1]])]


def test_the_stats_of_a_box_painted_in_two_bands_match_a_count_by_hand(svc, tmp_path):
    """
    0.2 mm layers: the lower band is layers 0-24, the upper 25-49. The lower band prints
    C on layers 0, 4, ..., 24 and Y between: a change into Y at 1, 5, ..., 21 (6) and
    back into C at 4, 8, ..., 24 (6). Layer 25 changes from C to M, and M stays to the
    top. 13 changes, never more than one a layer; three tools used. No backing: the
    colours' own changes (a backing is counted in the tests above).
    """
    _box_service(svc, tmp_path, _two_bands)
    out = svc.mix_preview(printer_id=P3C, backing="none")
    assert [c["label"] for c in out["mix"]["colours"]] == ["C1 : Y3", "M"]
    assert out["stats"] == {"colours_used": 3, "max_swaps_per_layer": 1, "mean_swaps_per_layer": 0.26,
                            "changes": 13, "layers": 50, "extra_minutes": 1.3, "purge_g": 0.0,
                            "change_kind": "toolchanger", "layer_mm": 0.2, "first_layer_mm": 0.2}
    assert out["tools"] == svc.cmyk_tools(P3C)["tools"]

    # The same paint on one nozzle: a minute and 0.3 g a change.
    slow = svc.mix_preview(printer_id=A1_MINI, backing="none")["stats"]
    assert slow["changes"] == 13 and slow["extra_minutes"] == 13.0 and slow["purge_g"] == 3.9

    # 0.1 mm: layers 0-49 and 50-99. Into Y at 1, 5, ..., 49 (13), back into C at
    # 4, ..., 48 (12), and from Y into M at 50: 26 changes.
    fine = svc.mix_preview(printer_id=P3C, layer_mm=0.1, backing="none")["stats"]
    assert fine["layers"] == 100 and fine["layer_mm"] == 0.1 and fine["changes"] == 26


def test_the_stats_count_the_layers_of_the_models_own_unit(svc, tmp_path):
    """The same box in centimetres is 100 mm tall: ten times the layers, as Filament changes counts them."""
    _box_service(svc, tmp_path, _two_bands)
    in_cm = svc.mix_preview(printer_id=P3C, scale_unit="cm")["stats"]
    assert in_cm["layers"] == 500
    assert in_cm["layers"] == svc.filament_changes(layer_mm=0.2, scale_unit="cm", printer_id=P3C)["plan"]["layers"]
    assert svc.mix_preview(printer_id=P3C)["stats"]["layers"] == 50      # mm stays the default


@pytest.mark.parametrize("call, says", [
    (dict(inks=5), "must be a list of colours"),
    (dict(inks=[5, 6]), "must be a list of colours"),
    (dict(colours=7), "must be a list of colours"),
    (dict(inks=["#ffffff"]), "only one was given"),
])
def test_mixing_input_of_the_wrong_shape_is_refused_in_words(svc, call, says):
    from engine.service import ServiceError
    with pytest.raises(ServiceError, match=says):
        svc.mix_preview(**{"colours": ["#336699"], **call})


def test_a_tool_count_given_as_text_is_read_and_nan_is_refused_in_words(svc):
    slots = [{"role": s["role"], "hex": s.get("hex")} for s in svc.cmyk_tools(P3C)["tools"]["slots"]]
    slots[6] = {"role": "colour", "hex": "#FF6133"}
    assert svc.set_cmyk_tools(P3C, {"count": "7", "slots": slots})["custom"]
    with pytest.raises(Exception, match="says nan tools"):
        svc.set_cmyk_tools(P3C, {"count": float("nan"), "slots": slots})


def test_colours_side_by_side_change_up_to_twice_a_layer(svc, tmp_path):
    """
    Left half C1 : Y1, right half pure black, on all 50 layers. Layer 0 is C then K (1);
    every odd layer starts on K and adds Y (1); every even layer after it starts on Y,
    which it does not have, so C and K are both changes (2). 1 + 25 + 24 x 2 = 74.
    """
    def halves(mesh):
        return np.where(mesh.triangles_center[:, 0] < 0, 1, 2), [_recipe_hex([[0, 1], [2, 1]]),
                                                                 _recipe_hex([[4, 1]])]
    _box_service(svc, tmp_path, halves)
    stats = svc.mix_preview(printer_id=P3C)["stats"]
    assert stats["changes"] == 74 and stats["max_swaps_per_layer"] == 2 and stats["colours_used"] == 3


def test_the_printers_own_colour_tools_are_the_inks(svc, tmp_path):
    _box_service(svc, tmp_path, _two_bands)
    _p3c_with_orange_in_the_support_slot(svc)
    out = svc.mix_preview(printer_id=P3C)
    assert [i["code"] for i in out["mix"]["inks"]] == CMYWK + ["O"]
    assert out["mix"]["candidates"] == PALETTE.candidate_count(6)
    four = svc.mix_preview(printer_id=A1_MINI)
    assert [i["code"] for i in four["mix"]["inks"]] == ["C", "M", "Y", "W"]


def test_a_printer_with_one_colour_tool_cannot_preview_mixing(svc, tmp_path):
    from engine.service import ServiceError
    _box_service(svc, tmp_path, _two_bands)
    # A printer that holds one filament has no other tool to mark: it is told so, and
    # where to go instead, not sent looking for a second tool.
    with pytest.raises(ServiceError, match="holds one filament.*choose a printer with several tools"):
        svc.mix_preview(printer_id=ENDER)
    warnings = svc.cmyk_tools(ENDER)["warnings"]
    assert warnings == [TOOLS.ONE_FILAMENT_WARNING], "no purge warning for a printer that never changes"

    # A printer with several tools cannot be left with one colour tool: refused in words,
    # not with the mixer's "1 were given", and nothing is kept.
    tools = svc.cmyk_tools(A1_MINI)["tools"]
    for slot in tools["slots"][1:]:
        slot["role"] = "off"
    with pytest.raises(ServiceError, match="Keep at least two colour tools") as refused:
        svc.set_cmyk_tools(A1_MINI, tools)
    assert "were given" not in str(refused.value)
    assert svc.cmyk_tools(A1_MINI)["custom"] is False


def test_mix_preview_called_as_before_answers_as_before(svc, tmp_path):
    _box_service(svc, tmp_path, _two_bands)
    svc.cmyk_tools(A1_MINI)                         # a printer remembered must not change the inks
    out = svc.mix_preview()
    expected = MIX.plan([e["hex"] for e in svc.current.paint["palette"]],
                        shares=[e["share"] for e in svc.current.paint["palette"]])
    assert [i["code"] for i in out["mix"]["inks"]] == CMYWK
    assert [c["label"] for c in out["mix"]["colours"]] == [c["label"] for c in expected["colours"]]
    assert out["tools"] == TOOLS.default_tools(None) and out["stats"]["change_kind"] == "single_nozzle"

    # Inks of its own: the tools are those inks.
    two = svc.mix_preview(inks=["#FFFFFF", "#000000"])
    assert two["tools"]["count"] == 2 and [s["hex"] for s in two["tools"]["slots"]] == ["#FFFFFF", "#000000"]
    assert [s["code"] for s in two["tools"]["slots"]] == [i["code"] for i in two["mix"]["inks"]]

    # Colours asked about directly have no faces, so no stats.
    loose = svc.mix_preview(colours=["#808080"], printer_id=P3C)
    assert "stats" not in loose and "state_id" not in loose and loose["tools"]["count"] == 7


def test_the_preview_changes_nothing_and_keeps_no_settings(svc, tmp_path):
    _box_service(svc, tmp_path, _two_bands)
    before = (svc.current.id, len(svc.history))
    svc.mix_preview(printer_id=P3C)
    svc.cmyk_tools(P3C)
    assert (svc.current.id, len(svc.history)) == before
    assert "cmyk_tools" not in _settings()


# ---------------------------------------------------------------- the window's bridge
def test_the_window_reaches_the_tools_and_gets_mistakes_back_as_words():
    from test_workspace import _ws

    from app import AppApi
    api = AppApi(workspace=_ws())
    try:
        out = api.cmyk_tools(P3C)
        assert out["success"] and out["tools"]["count"] == 7
        bad = api.set_cmyk_tools(P3C, {"slots": []})
        assert bad["success"] is False and "has 7 tools" in bad["error"]
        assert api.set_cmyk_tools(P3C, None)["success"]
        loose = api.mix_preview(colours=["#808080"], printer_id=P3C, layer_mm=0.12)
        assert loose["success"] and loose["tools"]["change"]["seconds"] == 6.0
    finally:
        api.ws.close()


# ------------------------------------------------------------------ the backing is counted (2.26.0)
def test_one_backing_prints_on_every_layer_and_is_counted_like_a_colour():
    present = _present([range(6)])                         # cyan alone, six layers
    alone = TOOLS.stats(present, [[[0, 1]]], P3C_CHANGE, 0.2)
    assert alone["changes"] == 0
    behind = TOOLS.backing_layers(present, [1, 2, 3, 4, 5], single=4)   # white is tool 4, ink 3
    assert [ink for ink, _ in behind] == [3] and behind[0][1].all()
    counted = TOOLS.stats(present, [[[0, 1]]], P3C_CHANGE, 0.2, backing=behind)
    # C then W, then W then C on the next layer: one change in each of the six, none between.
    assert counted["changes"] == 6 and counted["max_swaps_per_layer"] == 1, counted
    # A backing that is already one of the layer's colours is no extra visit.
    same = TOOLS.stats(present, [[[3, 1]]], P3C_CHANGE, 0.2, backing=behind)
    assert same["changes"] == 0


def test_white_and_black_behind_count_the_second_only_where_a_colour_wants_it():
    # A light colour on layers 0-7, a dark one on layers 4-5 only.
    present = _present([range(8), range(4, 6)])
    matched = {"white": {"tool": 4}, "black": {"tool": 5}}
    behind = TOOLS.backing_layers(present, [1, 2, 3, 4, 5], matched=matched, light=[True, False],
                                  shares=[0.9, 0.1])
    (inside, every), (zone, some) = behind
    assert (inside, zone) == (3, 4) and every.all()
    assert list(np.flatnonzero(some)) == [4, 5]
    # A dark colour close enough to the line to suit either asks for no black.
    either = TOOLS.backing_layers(present, [1, 2, 3, 4, 5], matched=matched, light=[True, False],
                                  either=[False, True], shares=[0.9, 0.1])
    assert len(either) == 1
    # A backing tool that is not a colour ink counts as one of its own, after them.
    assert TOOLS.backing_layers(present, [1, 2, 3], single=6)[0][0] == 3 + 6
