"""
Drawn cuts, the posable ball and the fit test strip, as an assistant reaches them: through a real MCP
client session (mcp_server.py). Each tool is listed and marked for what it does, passes its arguments to
the engine as given, and one real run goes through the whole way: look, make, undo; a strip, the answer.

Everything the engine keeps for the person (the clearance settled on after a strip) is written to a
temporary folder, never to the person's own.
"""
import asyncio
import json
import os

import pytest

pytest.importorskip("mcp")
pytest.importorskip("manifold3d")
from mcp import Client

import mcp_server
from tests.test_split_figure import _figure

NEW = ("preview_cuts", "cuts_savings", "check_motion", "make_cuts", "fit_strip", "fit_strip_current",
       "fit_strip_answer")
PRINTER = "anycubic|kobra 2"          # a filament printer of the bundled list
NECK = {"id": "neck", "name": "Neck", "normal": [0, 0, 1], "at": [0, 0, 155],
        "joint": {"mode": "auto", "kind": "posable"}}
WRIST = {"id": "wrist", "name": "Wrist", "normal": [1, 0, 0], "at": [60, 0, 140],
         "joint": {"mode": "auto", "kind": "tab"}}


@pytest.fixture(autouse=True)
def own_settings(tmp_path, monkeypatch):
    """The settings file the clearances are kept in: this test's own folder."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))


def _session(work):
    async def go():
        mcp_server.service.clear()
        async with Client(mcp_server.mcp) as client:
            return await work(client)
    return asyncio.run(go())


async def _json(client, tool, args=None):
    result = await client.call_tool(tool, args or {})
    texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
    assert texts, f"{tool} returned no text"
    return json.loads(texts[-1])


def test_the_new_tools_are_offered_and_marked_for_what_they_do():
    tools = {t.name: t for t in _session(lambda c: c.list_tools()).tools}
    assert set(NEW) <= set(tools)
    for name in ("preview_cuts", "cuts_savings", "check_motion", "fit_strip_current"):
        assert tools[name].annotations.read_only_hint, name
    for name in ("make_cuts", "fit_strip", "fit_strip_answer"):
        assert not tools[name].annotations.read_only_hint and not tools[name].annotations.destructive_hint, name
    assert tools["fit_strip_answer"].annotations.idempotent_hint
    # The arguments an assistant is told about are the ones the engine takes.
    assert set(tools["preview_cuts"].input_schema["properties"]) == {"cuts", "scale_unit", "printer_id"}
    assert set(tools["check_motion"].input_schema["properties"]) == {"cuts", "cut_id", "scale_unit", "printer_id"}
    assert set(tools["make_cuts"].input_schema["properties"]) == {
        "cuts", "gap_mm", "labels", "label_height_mm", "scale_unit", "printer_id"}
    assert set(tools["fit_strip"].input_schema["properties"]) == {"kind", "printer_id", "centre_mm", "folder"}
    assert set(tools["fit_strip_answer"].input_schema["properties"]) == {"kind", "steps", "answer", "printer_id"}
    # What an assistant reads: the cut's fields, the rules of the app, and that nothing is promised.
    for name in ("preview_cuts", "cuts_savings", "check_motion", "make_cuts"):
        text = tools[name].description
        for word in ('"normal"', '"scope"', "loop (optional)", '"mode": "hand"', '"posable"', "clearance_mm", "printer_id"):
            assert word in text, (name, word)
        assert "{CUTS}" not in text and "{RULES}" not in text
    for name in ("preview_cuts", "make_cuts"):
        text = tools[name].description
        assert "cut_to_fit" in text and "agree" in text and "test-printed" in text
    assert "does not open it" in tools["fit_strip"].description
    assert "never guess" in tools["fit_strip_answer"].description
    for name in NEW:
        text = tools[name].description.lower()
        assert "guarantee" not in text


def test_each_tool_passes_its_arguments_through_and_the_long_ones_are_held(monkeypatch):
    seen = {}

    def spy(name, **extra):
        def fake(*args):
            seen[name] = (args, mcp_server.service.heavy.busy)
            return {"success": True, **extra}
        return fake

    quick = {"cuts": [{"id": "c1", "outline": [[[0, 0, 0]]], "joints": [{"id": "j", "kind": "tab", "shape": {"vertices": [1]},
                                                                    "ok": True}]}]}
    for name in NEW:
        monkeypatch.setattr(mcp_server.service, name, spy(name, **(quick if name == "preview_cuts" else {})))

    async def work(client):
        shown = await _json(client, "preview_cuts", {"cuts": [NECK], "scale_unit": "cm", "printer_id": PRINTER})
        await _json(client, "cuts_savings", {"cuts": [NECK, WRIST], "printer_id": PRINTER})
        await _json(client, "check_motion", {"cuts": [NECK], "cut_id": "neck", "scale_unit": "in"})
        await _json(client, "make_cuts", {"cuts": [WRIST], "gap_mm": 8, "labels": True, "label_height_mm": 6,
                                          "printer_id": PRINTER})
        await _json(client, "make_cuts", {"cuts": [WRIST]})
        await _json(client, "fit_strip", {"kind": "pin", "printer_id": PRINTER, "centre_mm": 0.25})
        await _json(client, "fit_strip_current", {"printer_id": PRINTER})
        await _json(client, "fit_strip_answer", {"kind": "pin", "steps": [0.1, 0.15, 0.2, 0.25, 0.3],
                                                 "answer": "all loose", "printer_id": PRINTER})
        return shown

    shown = _session(work)
    assert seen["preview_cuts"][0] == ([NECK], "cm", PRINTER)
    assert seen["cuts_savings"][0] == ([NECK, WRIST], "mm", PRINTER)
    assert seen["check_motion"][0] == ([NECK], "neck", "in", "")
    assert seen["make_cuts"][0] == ([WRIST], None, None, "mm", "")          # the second call; defaults
    assert seen["fit_strip"][0] == ("pin", PRINTER, 0.25, "")
    assert seen["fit_strip_current"][0] == (PRINTER,)
    assert seen["fit_strip_answer"][0] == ("pin", PRINTER, [0.1, 0.15, 0.2, 0.25, 0.3], "all loose")
    # The drawing data is the window's: an assistant gets sizes and problems, not corners.
    assert "shape" not in shown["cuts"][0]["joints"][0] and "outline" not in shown["cuts"][0]
    assert shown["cuts"][0]["outline_loops"] == 1
    # Long steps hold the workspace's gate, as split_figure does; looking does not.
    assert {n: seen[n][1] for n in NEW} == {
        "preview_cuts": False, "cuts_savings": True, "check_motion": True, "make_cuts": True, "fit_strip": True,
        "fit_strip_current": False, "fit_strip_answer": False}
    assert not mcp_server.service.heavy.busy


def test_labels_are_passed_as_the_size_asked_for(monkeypatch):
    got = []
    monkeypatch.setattr(mcp_server.service, "make_cuts", lambda *a: got.append(a) or {"success": True})

    async def work(client):
        await _json(client, "make_cuts", {"cuts": [WRIST], "labels": True})
        await _json(client, "make_cuts", {"cuts": [WRIST], "labels": True, "label_height_mm": 7})
        await _json(client, "make_cuts", {"cuts": [WRIST], "label_height_mm": 7})

    _session(work)
    assert [a[2] for a in got] == [{"height_mm": 0.0}, {"height_mm": 7.0}, None]


def test_an_assistant_can_preview_make_and_undo_cuts_and_the_parts_come_back(tmp_path):
    figure = _figure("T")
    path = tmp_path / "figure.stl"
    figure.export(str(path))
    cuts = [NECK, WRIST]

    async def work(client):
        assert (await _json(client, "load_model", {"path": str(path)}))["success"]
        shown = await _json(client, "preview_cuts", {"cuts": cuts, "printer_id": PRINTER})
        assert shown["success"] and shown["parts"] == 3 and [c["id"] for c in shown["cuts"]] == ["neck", "wrist"]
        assert all(c["ok"] for c in shown["cuts"])
        assert len(json.dumps(shown)) < 20_000                                  # small enough for a context window
        ball, tab = (c["joints"][0] for c in shown["cuts"])
        assert ball["kind"] == "posable" and ball["fit"] == "hold" and ball["limits"]["diameter_mm"][0] == 4.0
        assert tab["kind"] == "tab" and tab["width_mm"] > 0 and "shape" not in tab

        saved = await _json(client, "cuts_savings", {"cuts": cuts, "printer_id": PRINTER})
        assert saved["success"] and saved["parts"] == 3 and "not what a slicer will use" in saved["note"]
        assert saved["before"]["support_cm3"] > saved["after"]["support_cm3"] >= 0

        moved = await _json(client, "check_motion", {"cuts": cuts, "cut_id": "neck", "printer_id": PRINTER})
        assert moved["success"] and 0 < moved["tilt"]["smallest_deg"] <= moved["tilt"]["largest_deg"] <= 90
        assert moved["pull"]["clear"] is True and moved["gap_mm"] > 0
        wrong = await _json(client, "check_motion", {"cuts": cuts, "cut_id": "wrist", "printer_id": PRINTER})
        assert wrong["success"] is False and "no posable ball" in wrong["error"]
        missing = await _json(client, "check_motion", {"cuts": cuts, "cut_id": "knee"})
        assert missing["success"] is False and "not in the list" in missing["error"]

        before = await _json(client, "list_parts")
        made = await _json(client, "make_cuts", {"cuts": cuts, "printer_id": PRINTER})
        assert made["success"] and made["can_undo"] and made["made"]["parts"] == 3
        by_id = {c["id"]: c for c in made["made"]["cuts"]}
        assert by_id["neck"]["joint"] == "posable" and by_id["wrist"]["joint"] == "tab"
        # The tilt told after Make is the one measured before it.
        assert by_id["neck"]["tilt"]["smallest_deg"] == moved["tilt"]["smallest_deg"]
        parts = await _json(client, "list_parts")
        assert parts["count"] == 3 and before["count"] == 1

        undone = await _json(client, "undo")
        assert undone["success"] and (await _json(client, "list_parts"))["count"] == 1

    _session(work)


def test_a_cut_that_cannot_be_made_is_refused_by_name_and_nothing_changes(tmp_path):
    path = tmp_path / "figure.stl"
    _figure("T").export(str(path))
    narrow = dict(WRIST, id="finger", name="Finger", at=[300, 0, 140])       # a plane past the model

    async def work(client):
        await _json(client, "load_model", {"path": str(path)})
        shown = await _json(client, "preview_cuts", {"cuts": [narrow]})
        assert shown["success"] and shown["cuts"][0]["ok"] is False
        stop = [p for p in shown["cuts"][0]["problems"] if p["level"] == "stop"]
        assert stop and stop[0]["message"]
        refused = await _json(client, "make_cuts", {"cuts": [WRIST, narrow]})
        assert refused["success"] is False and refused["error"].startswith("Finger: ")
        assert (await _json(client, "list_parts"))["count"] == 1
        not_a_list = await _json(client, "preview_cuts", {"cuts": [{"name": "No normal"}]})
        assert not_a_list["success"] is False and "needs a direction" in not_a_list["error"]

    _session(work)


def test_an_assistant_can_make_a_fit_strip_and_keep_the_answer_without_a_model_open(tmp_path):
    async def work(client):
        before = await _json(client, "fit_strip_current", {"printer_id": PRINTER})
        assert before["success"] and before["technology"] == "fdm"
        assert not any(row["remembered"] for row in before["clearances"].values())
        assert set(before["clearances"]) == {"tab", "pin", "dowel", "snap", "ball", "posable_hold", "posable_free"}

        strip = await _json(client, "fit_strip", {"kind": "tab", "printer_id": PRINTER})
        assert strip["success"] and len(strip["steps"]) == 5 and strip["steps"] == sorted(strip["steps"])
        assert strip["current_mm"] == before["clearances"]["tab"]["mm"]
        assert strip["file"].endswith(".stl") and os.path.isfile(strip["file"])
        assert "model_id" not in strip                                       # about the printer, not a model
        assert "tell Meshwright which number fits best" in strip["message"]

        assert strip["temporary"] is True and "deleted when the assistant is closed" in strip["message"]
        mine = await _json(client, "fit_strip", {"kind": "tab", "printer_id": PRINTER, "folder": str(tmp_path)})
        assert os.path.dirname(mine["file"]) == str(tmp_path) and "temporary" not in mine["message"]

        # Not an answer the strip allows: nothing is kept.
        bad = await _json(client, "fit_strip_answer", {"kind": "tab", "printer_id": PRINTER, "steps": strip["steps"],
                                                       "answer": 9})
        assert bad["success"] is False and "from 1 to 5" in bad["error"]
        loose = await _json(client, "fit_strip_answer", {"kind": "tab", "printer_id": PRINTER, "steps": strip["steps"],
                                                         "answer": "all loose"})
        assert loose["success"] and loose["remembered"] is False and loose["clearance_mm"] is None
        assert loose["next_steps"] and loose["next_steps"][0] < strip["steps"][0]      # a further strip, tighter
        assert not (await _json(client, "fit_strip_current", {"printer_id": PRINTER}))["clearances"]["tab"]["remembered"]

        said = await _json(client, "fit_strip_answer", {"kind": "tab", "printer_id": PRINTER, "steps": strip["steps"],
                                                        "answer": 4})
        assert said["success"] and said["remembered"] is True and said["clearance_mm"] == strip["steps"][3]
        after = await _json(client, "fit_strip_current", {"printer_id": PRINTER})
        assert after["clearances"]["tab"] == {"mm": strip["steps"][3], "remembered": True}
        assert after["clearances"]["pin"]["remembered"] is False             # kept per joint
        other = await _json(client, "fit_strip_current", {"printer_id": "anycubic|photon"})
        assert other["clearances"]["tab"]["remembered"] is False             # and per printer

        nothing = await _json(client, "fit_strip", {"kind": "hinge", "printer_id": PRINTER})
        assert nothing["success"] is False and "Choose the joint to test" in nothing["error"]
        unknown = await _json(client, "fit_strip", {"kind": "tab", "printer_id": "nobody|nothing"})
        assert unknown["success"] is False and "not in the list" in unknown["error"]

    _session(work)
    kept = os.path.join(str(tmp_path / "appdata"), "Meshwright")
    assert os.path.isdir(kept), "the answer was written to this test's own folder"


def test_the_clearance_kept_after_a_strip_is_the_one_the_next_preview_uses(tmp_path):
    path = tmp_path / "figure.stl"
    _figure("T").export(str(path))

    async def work(client):
        await _json(client, "load_model", {"path": str(path)})
        usual = (await _json(client, "preview_cuts", {"cuts": [WRIST], "printer_id": PRINTER}))["cuts"][0]["joints"][0]
        strip = await _json(client, "fit_strip", {"kind": "tab", "printer_id": PRINTER})
        await _json(client, "fit_strip_answer", {"kind": "tab", "printer_id": PRINTER, "steps": strip["steps"],
                                                 "answer": 4})
        now = (await _json(client, "preview_cuts", {"cuts": [WRIST], "printer_id": PRINTER}))["cuts"][0]["joints"][0]
        assert usual["clearance_mm"] == 0.2 and now["clearance_mm"] == strip["steps"][3] == 0.25

    _session(work)


def test_split_figure_takes_a_posable_ball_through_the_assistant_too(tmp_path):
    path = tmp_path / "figure.stl"
    _figure("T").export(str(path))

    async def work(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert '"posable"' in tools["split_figure"].description
        await _json(client, "load_model", {"path": str(path)})
        found = await _json(client, "figure_cuts")
        head = next(c for c in found["cuts"] if c["name"] == "Head")
        done = await _json(client, "split_figure", {"cuts": [{**{k: head[k] for k in ("name", "normal", "at")},
                                                              "joint": "posable"}]})
        assert done["success"], done
        row = done["split"]["cuts"][0]
        assert row["joint"] == "posable" and row["tilt_deg"] > 0 and row["gap_edge_mm"] >= 0
        wrong = await _json(client, "split_figure", {"cuts": [{**{k: head[k] for k in ("name", "normal", "at")},
                                                               "joint": "hinge"}]})
        assert wrong["success"] is False and "posable ball" in wrong["error"]

    _session(work)


def test_an_assistant_can_make_a_curved_cut_from_its_loop_alone(tmp_path):
    """No normal and no point: both come from the loop, and are told. The drawing data stays with the window."""
    import numpy as np

    figure = _figure("T")
    path = tmp_path / "figure.stl"
    figure.export(str(path))
    turn = np.arange(12) * np.pi / 6
    out = np.column_stack([np.cos(turn), np.sin(turn), np.zeros(12)])
    start = np.column_stack([np.zeros((12, 2)), 155 + 2 * np.cos(2 * turn)])
    place, ray, _ = figure.ray.intersects_location(start, out, multiple_hits=False)
    collar = {"name": "Collar", "loop": np.round(place[np.argsort(ray)], 3).tolist(), "joint": {"mode": "auto", "kind": "pin"}}

    async def work(client):
        assert (await _json(client, "load_model", {"path": str(path)}))["success"]
        shown = await _json(client, "preview_cuts", {"cuts": [collar, WRIST], "printer_id": PRINTER})
        made = await _json(client, "make_cuts", {"cuts": [collar, WRIST], "printer_id": PRINTER})
        refused = await _json(client, "preview_cuts", {"cuts": [dict(collar, loop=collar["loop"][:3])]})
        return shown, made, refused

    shown, made, refused = _session(work)
    row = shown["cuts"][0]
    assert row["ok"] and row["frame"]["n"][2] > 0.9 and abs(row["frame"]["origin"][2] - 155) < 3
    assert "face" not in row and "outline" not in row and len(row["joints"][0]["at"]) == 3
    assert made["made"]["parts"] == 3
    assert "at least 4 points" in json.dumps(refused)


def test_cuts_saved_on_one_model_are_opened_on_one_twice_as_large(tmp_path):
    figure = _figure("T")
    figure.export(str(tmp_path / "figure.stl"))
    figure.apply_scale(2)
    figure.export(str(tmp_path / "large.stl"))
    keep = str(tmp_path / "keep.json")

    async def work(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["open_cuts"].annotations.read_only_hint and tools["save_cuts"].annotations.destructive_hint
        await _json(client, "load_model", {"path": str(tmp_path / "figure.stl")})
        nothing = await _json(client, "save_cuts", {"path": keep})
        wrote = await _json(client, "save_cuts", {"path": keep, "cuts": [WRIST, NECK]})
        await _json(client, "load_model", {"path": str(tmp_path / "large.stl")})
        got = await _json(client, "open_cuts", {"path": keep})
        made = await _json(client, "make_cuts", {"cuts": got["cuts"], "printer_id": PRINTER})
        return nothing, wrote, got, made

    nothing, wrote, got, made = _session(work)
    assert "no cuts to save" in json.dumps(nothing)
    assert wrote["cuts"] == 2 and got["fit"] == "scaled" and abs(got["scale"] - 2) < 0.01 and got["saved_on"] == "figure.stl"
    assert abs(got["cuts"][1]["at"][2] - 310) < 0.5
    assert made["made"]["parts"] == 3


def test_suggested_cuts_are_made_as_they_come(tmp_path):
    _figure("T", base=True).export(str(tmp_path / "figure.stl"))

    async def work(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["suggest_cuts"].annotations.read_only_hint
        await _json(client, "load_model", {"path": str(tmp_path / "figure.stl")})
        got = await _json(client, "suggest_cuts", {"printer_id": PRINTER})
        return got, await _json(client, "make_cuts", {"cuts": got["cuts"], "printer_id": PRINTER})

    got, made = _session(work)
    assert {c["name"] for c in got["cuts"]} == {"Base", "Head", "Arm (left)", "Arm (right)", "Leg (left)", "Leg (right)"}
    assert made["made"]["parts"] == got["parts"] == 7
