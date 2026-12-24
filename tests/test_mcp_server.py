"""The MCP server, driven the way an AI assistant drives it: through a real MCP client session."""
import asyncio
import json
import os

import pytest

pytest.importorskip("mcp")
from mcp import Client

import mcp_server


def _session(work):
    """Run `work(client)` against the server in-process, on a fresh model session."""
    async def go():
        mcp_server.service.clear()
        async with Client(mcp_server.mcp) as client:
            return await work(client)
    return asyncio.run(go())


async def _json(client, tool, args=None, **kw):
    result = await client.call_tool(tool, args or {}, **kw)
    texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
    assert texts, f"{tool} returned no text"
    return json.loads(texts[-1])


def test_every_engine_feature_an_assistant_needs_is_a_tool():
    tools = _session(lambda c: c.list_tools())
    names = {t.name for t in tools.tools}
    assert names >= {
        "inspect_file", "load_model", "load_demo", "close_model", "analyze", "snapshot", "list_printers",
        "check_printer", "check_walls", "measure_ring", "colour_info", "states", "repair", "fix_slivers", "smooth", "smooth_area",
        "simplify", "retopologize", "remove_shells", "keep_shells", "merge_shells", "simplify_shells",
        "move_shells", "rotate", "set_size", "thicken_walls", "fix_ring", "unwrap_uvs", "make_textures",
        "reload_textures", "reduce_colours", "colours_from_picture", "recolour", "set_filament_colour", "add_filament",
        "merge_colours", "tidy_colours", "clear_colours", "mix_preview", "cmyk_tools", "set_cmyk_tools",
        "export_mixed_3mf", "make_mixing_card", "read_mixing_card", "fit_mixing_calibration",
        "mixing_calibration", "forget_mixing_calibration", "make_full_colour", "export_full_colour",
        "undo", "redo", "revert", "export_stl",
        "export_model", "export_textures", "make_model_pack", "export_report", "export_checkup", "check_base",
        "batch_fix_folder", "batch_status", "batch_control",
        "preview_cuts", "cuts_savings", "check_motion", "make_cuts", "fit_strip", "fit_strip_current",
        "fit_strip_answer", "find_materials", "material_details", "compare_materials", "materials_for_model",
        "material_preview", "export_materials", "fur_preview", "export_fur", "add_fur", "list_fur", "remove_fur",
        "fur_slicer_settings", "export_fur_settings",
        "find_details", "colour_details", "fix_stray_colours"}
    for tool in tools.tools:
        assert tool.description and tool.annotations is not None, tool.name
    # docs/MCP.md and the README give this count; change them with it.
    assert len(tools.tools) == 125
    looks = {t.name for t in tools.tools if t.annotations.read_only_hint}
    assert {"analyze", "snapshot", "check_printer", "check_walls", "colour_info", "states"} <= looks
    assert "list_fur" in looks and not looks & {"add_fur", "remove_fur"}
    assert "find_details" in looks and not looks & {"colour_details", "fix_stray_colours"}
    assert "fur_preview" in looks and "export_fur" not in looks
    assert "material_preview" in looks and "export_materials" not in looks
    assert not looks & {"repair", "export_model", "thicken_walls", "close_model", "smooth"}
    assert "smooth_area" in looks


def test_an_assistant_can_show_a_saved_model_in_the_persons_window(tmp_path):
    """show_in_window hands a file to the open Meshwright window (engine/inbox.py)."""
    from engine.inbox import InboxServer
    model = tmp_path / "for you.stl"
    import trimesh
    trimesh.creation.box().export(str(model))

    async def work(client):
        closed = await _json(client, "show_in_window", {"path": str(model)})
        assert closed["success"] is False and "not open" in closed["error"]
        opened = []
        server = InboxServer(lambda p, s: opened.append((p, s)))
        server.start()
        try:
            shown = await _json(client, "show_in_window", {"path": str(model)})
        finally:
            server.stop()
        assert shown["success"] and shown["sent"] == str(model) and "for you.stl" in shown["message"]
        assert opened == [(str(model), "assistant")]
        wrong = await _json(client, "show_in_window", {"path": str(tmp_path / "notes.txt")})
        assert wrong["success"] is False and "not a model" in wrong["error"]
    _session(work)


def test_an_assistant_can_open_look_fix_and_save(tmp_path):
    async def work(client):
        opened = await _json(client, "load_demo")
        assert opened["success"] and len(opened["shells"]) == 2 and opened["log"]

        picture = await client.call_tool("snapshot", {"view": "front", "size": 256,
                                                      "save_to": str(tmp_path / "front.png")})
        kinds = [c.type for c in picture.content]
        assert kinds == ["image", "text"]
        assert picture.content[0].mime_type == "image/png" and len(picture.content[0].data) > 1000
        assert os.path.getsize(tmp_path / "front.png") > 1000

        beats = []
        repaired = await _json(client, "repair", progress_callback=lambda *a: beats.append(a))
        assert repaired["success"] and repaired["analysis"]["stats"]["is_watertight"]
        assert len(json.dumps(repaired)) < 20_000                     # small enough for a context window

        kept = await _json(client, "keep_shells", {"indices": [0]})
        assert kept["success"] and kept["state_id"] > repaired["state_id"]
        sized = await _json(client, "set_size", {"longest_mm": 50})
        assert sized["success"]

        saved = await _json(client, "export_model", {"path": str(tmp_path / "demo.3mf")})
        assert saved["success"] and os.path.getsize(tmp_path / "demo.3mf") > 0
        glb = await _json(client, "export_model", {"path": str(tmp_path / "demo.out"), "format": "glb"})
        assert glb["success"]

        back = await _json(client, "undo")
        assert back["success"] and back["state_id"] == kept["state_id"]
        listed = await _json(client, "states")
        assert listed["success"] and len(listed["states"]) >= 3

    _session(work)


def test_an_assistant_can_smooth_a_bumpy_surface_and_undo_it(tmp_path):
    import numpy as np
    import trimesh
    ball = trimesh.creation.icosphere(subdivisions=3, radius=10)
    v = np.asarray(ball.vertices)
    ball.vertices = v + v / 10 * np.random.default_rng(4).normal(0, 0.1, (len(v), 1))
    ball.export(str(tmp_path / "bumpy.stl"))

    async def work(client):
        opened = await _json(client, "load_model", {"path": str(tmp_path / "bumpy.stl")})
        assert opened["success"]
        smoothed = await _json(client, "smooth", {"strength": 0.6})
        assert smoothed["success"] and smoothed["state_id"] == opened["state_id"] + 1
        info = smoothed["info"]
        assert 0 < info["mean_mm"] < info["max_mm"] and abs(info["volume_change_pct"]) < 0.1
        assert info["roughness_after_mm"] < info["roughness_before_mm"]
        back = await _json(client, "undo")
        assert back["success"] and back["state_id"] == opened["state_id"]
        strongest = await _json(client, "smooth", {"strength": 5})        # clamped to 1, as every number is
        assert strongest["success"] and strongest["info"]["strength"] == 1.0

    _session(work)


def test_an_assistant_can_name_faces_and_smooth_only_them(tmp_path):
    import numpy as np
    import trimesh
    ball = trimesh.creation.icosphere(subdivisions=4, radius=10)
    v = np.asarray(ball.vertices)
    ball.vertices = v + v / 10 * np.random.default_rng(4).normal(0, 0.06, (len(v), 1))
    ball.export(str(tmp_path / "bumpy.stl"))

    async def work(client):
        opened = await _json(client, "load_model", {"path": str(tmp_path / "bumpy.stl")})
        assert opened["success"]
        area = await _json(client, "smooth_area", {"points": [[0, 0, 10]], "radius": 4})
        assert area["success"] and area["count"] == len(area["faces"]) > 50
        assert "shape" not in area and area["state_id"] == opened["state_id"]
        smoothed = await _json(client, "smooth", {"strength": 0.8, "faces": area["faces"]})
        assert smoothed["success"] and smoothed["state_id"] == opened["state_id"] + 1
        assert smoothed["info"]["area_faces"] == area["count"] and smoothed["info"]["max_mm"] > 0
        assert smoothed["info"]["moved_vertices"] <= smoothed["info"]["area_vertices"] < len(ball.vertices) / 4
        refused = await _json(client, "smooth", {"faces": [10 ** 6]})
        assert not refused["success"] and "faces" in refused["error"]

    _session(work)


def test_a_pack_made_by_an_assistant_has_the_models_and_the_web_preview(tmp_path):
    async def work(client):
        await _json(client, "load_demo")
        made = await _json(client, "make_model_pack", {"folder": str(tmp_path), "zip": True})
        assert made["success"], made
        assert os.path.isdir(made["folder"]) and made["folder"].startswith(str(tmp_path))
        assert {m["label"] for m in made["models"]} >= {"STL", "3MF"}
        assert made["zip"] and os.path.exists(made["zip"])

    _session(work)


def test_mistakes_come_back_as_plain_answers_not_crashes(tmp_path):
    async def work(client):
        nothing = await _json(client, "repair")
        assert nothing["success"] is False and nothing["error"]
        missing = await _json(client, "load_model", {"path": str(tmp_path / "nope.stl")})
        assert missing["success"] is False and missing["error"]
        print(missing["error"])
        await _json(client, "load_demo")
        wrong = await _json(client, "rotate", {"axis": "w", "degrees": 90})
        assert wrong["success"] is False
        view = await _json(client, "snapshot", {"view": "sideways"})
        assert view["success"] is False and "front" in view["error"]
        pack = await _json(client, "make_model_pack", {"folder": str(tmp_path / "missing")})
        assert pack["success"] is False and "does not exist" in pack["error"]
        assert not os.path.exists(tmp_path / "missing")

    _session(work)


def test_an_assistant_can_read_set_and_reset_a_printers_mixing_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))

    async def work(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["cmyk_tools"].annotations.read_only_hint
        assert not tools["set_cmyk_tools"].annotations.read_only_hint
        assert not tools["set_cmyk_tools"].annotations.destructive_hint
        assert {"printer_id", "layer_mm"} <= set(tools["mix_preview"].input_schema["properties"])

        p3c = await _json(client, "cmyk_tools", {"printer_id": "bambu lab|p3c"})
        assert p3c["success"] and p3c["tools"]["count"] == 7 and p3c["colour_slots"] == 5
        slots = p3c["tools"]["slots"]
        slots[5] = {"role": "colour", "hex": "#FF6133"}
        mine = await _json(client, "set_cmyk_tools", {"printer_id": "bambu lab|p3c", "tools": {"slots": slots}})
        assert mine["success"] and mine["custom"] and mine["colour_slots"] == 6
        mixed = await _json(client, "mix_preview", {"colours": ["#808080"], "printer_id": "bambu lab|p3c"})
        assert [i["code"] for i in mixed["mix"]["inks"]] == ["C", "M", "Y", "W", "K", "O"]
        wrong = await _json(client, "set_cmyk_tools", {"printer_id": "bambu lab|p3c", "tools": {"slots": []}})
        assert wrong["success"] is False and "has 7 tools" in wrong["error"]
        back = await _json(client, "set_cmyk_tools", {"printer_id": "bambu lab|p3c"})
        assert back["success"] and not back["custom"]

    _session(work)


def test_an_assistant_can_export_a_mixed_3mf_and_make_a_calibration_card(tmp_path, monkeypatch):
    import numpy as np
    import trimesh
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    ball = trimesh.creation.icosphere(subdivisions=3, radius=20)
    rgba = np.full((len(ball.faces), 4), 255, np.uint8)
    rgba[:, :3] = np.where(ball.triangles_center[:, 2:3] > 0, [60, 160, 90], [200, 90, 60])
    ball.visual.face_colors = rgba
    ball.export(tmp_path / "ball.ply")

    async def work(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert {"path", "printer_id", "layer_mm", "first_layer_mm", "backing", "scale_unit"} <= \
            set(tools["export_mixed_3mf"].input_schema["properties"])
        assert not tools["make_mixing_card"].annotations.read_only_hint
        assert "first_layer_mm" in tools["mix_preview"].input_schema["properties"]

        card = await _json(client, "make_mixing_card", {"path": str(tmp_path / "card.3mf"),
                                                        "printer_id": "bambu lab|p3c"})
        assert card["success"] and card["tiles"] > 20 and os.path.exists(card["legend"])

        await _json(client, "load_model", {"path": str(tmp_path / "ball.ply")})
        unpainted = await _json(client, "export_mixed_3mf", {"path": str(tmp_path / "ball.3mf")})
        assert unpainted["success"] is False and "reduced to filaments" in unpainted["error"]
        await _json(client, "reduce_colours", {"count": 2})
        mixed = await _json(client, "export_mixed_3mf", {"path": str(tmp_path / "ball.3mf"),
                                                         "printer_id": "bambu lab|p3c"})
        assert mixed["success"] and mixed["slicer_steps"] and os.path.exists(mixed["readme"])
        preview = await _json(client, "mix_preview", {"printer_id": "bambu lab|p3c", "layer_mm": 0.12,
                                                      "first_layer_mm": 0.2})
        assert preview["stats"] == mixed["stats"]

    _session(work)


def test_an_assistant_can_make_a_model_full_colour_and_save_it_mixed(tmp_path, monkeypatch):
    import numpy as np
    import trimesh
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    ball = trimesh.creation.icosphere(subdivisions=3, radius=20)
    rgba = np.full((len(ball.faces), 4), 255, np.uint8)
    rgba[:, :3] = np.where(ball.triangles_center[:, 2:3] > 0, [60, 160, 90], [200, 90, 60])
    ball.visual.face_colors = rgba
    ball.export(tmp_path / "ball.ply")

    async def work(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert not tools["make_full_colour"].annotations.read_only_hint
        assert {"path", "printer_id", "method", "layer_mm", "first_layer_mm", "backing", "scale_unit"} <= \
            set(tools["export_full_colour"].input_schema["properties"])

        await _json(client, "load_model", {"path": str(tmp_path / "ball.ply")})
        early = await _json(client, "export_full_colour", {"path": str(tmp_path / "ball.3mf")})
        assert early["success"] is False and "Make full colour" in early["error"]
        made = await _json(client, "make_full_colour", {"printer_id": "bambu lab|p3c"})
        assert made["success"] and made["full_colour"]["colours"] == 2
        preview = await _json(client, "mix_preview", {"printer_id": "bambu lab|p3c"})
        assert preview["ratios"] == "fine" and len(preview["mix"]["colours"]) == 2
        saved = await _json(client, "export_full_colour", {"path": str(tmp_path / "ball.3mf"),
                                                           "printer_id": "bambu lab|p3c"})
        assert saved["success"] and saved["method"] == "mixed" and os.path.exists(saved["readme"])
        assert saved["slicer_steps"] and len(saved["colours"]) == 2

    _session(work)


def test_an_assistant_can_calibrate_the_mixing_to_a_measured_card(tmp_path, monkeypatch):
    import numpy as np

    from engine import colour_math as CM
    from engine.cmyk import calibrate as CAL
    from engine.cmyk import model as MODEL
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    darker = MODEL.PRUSA_V7.with_(yn_n=2.4, l_intercept=-3.5)

    async def work(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["read_mixing_card"].annotations.read_only_hint
        assert tools["mixing_calibration"].annotations.read_only_hint
        assert not tools["fit_mixing_calibration"].annotations.read_only_hint
        assert tools["forget_mixing_calibration"].annotations.destructive_hint
        assert {"card_path", "measured", "printer_id", "save"} <= \
            set(tools["fit_mixing_calibration"].input_schema["properties"])

        card = await _json(client, "make_mixing_card", {"path": str(tmp_path / "card.3mf"),
                                                        "printer_id": "bambu lab|p3c"})
        read = await _json(client, "read_mixing_card", {"path": card["data"], "printer_id": "bambu lab|p3c"})
        assert read["success"] and read["matches"] and len(read["tiles"]) == card["tiles"]
        tiles = CAL.read_card(card["data"])["tiles"]
        rgb = np.array([CM.hex_to_rgb(i["hex"]) for i in read["inks"]])
        lab = MODEL.mix_many(rgb, CAL._shares([t["parts"] for t in tiles], len(rgb)), darker)
        text = "\n".join(f"{t['pos']} {CM.lab_to_hex(v)}" for t, v in zip(tiles, lab))
        fitted = await _json(client, "fit_mixing_calibration", {"card_path": card["data"], "measured": text,
                                                                "printer_id": "bambu lab|p3c", "save": True})
        assert fitted["success"] and fitted["saved"] and fitted["after"]["median"] < fitted["before"]["median"]
        status = await _json(client, "mixing_calibration", {"printer_id": "bambu lab|p3c"})
        assert status["calibration"]["applies"]
        table = await _json(client, "fit_mixing_calibration", {"card_path": card["data"], "printer_id": "bambu lab|p3c",
                                                               "measured": {"A1": "#zz0000"}})
        assert table["success"] is False and "A1" in table["error"]
        gone = await _json(client, "forget_mixing_calibration", {"printer_id": "bambu lab|p3c"})
        assert gone["success"] and gone["calibration"]["kept"] is False

    _session(work)


def test_a_slow_step_reports_progress_so_the_client_does_not_give_up(monkeypatch):
    import time
    monkeypatch.setattr(mcp_server, "HEARTBEAT_S", 0.05)

    def slow():
        mcp_server._progress(state="start", label="Repairing", eta_text="a moment")
        time.sleep(0.4)
        mcp_server._progress(state="done")
        return {"success": True}

    async def work(client):
        heard = []

        async def on_progress(progress, total, message):
            heard.append(message)

        monkeypatch.setattr(mcp_server.service, "analyze", slow)
        out = await _json(client, "analyze", progress_callback=on_progress)
        assert out["success"]
        return heard

    heard = _session(work)
    assert heard and all(m.startswith("Repairing (") for m in heard)


def test_the_server_keeps_no_crash_recovery_snapshots():
    """An assistant's session is not unsaved work, and its client ends it without warning."""
    assert mcp_server.service.store is None


def test_an_assistant_can_fix_a_whole_folder(tmp_path):
    import trimesh
    for name in ("a", "b"):
        trimesh.creation.icosphere(subdivisions=2).export(tmp_path / f"{name}.stl")

    async def work(client):
        started = await _json(client, "batch_fix_folder", {"folder": str(tmp_path), "format": "3mf"})
        assert started["success"] and started["total"] == 2
        for _ in range(600):
            status = await _json(client, "batch_status")
            if status["state"] in ("done", "stopped"):
                break
            await asyncio.sleep(0.2)
        assert status["state"] == "done" and status["counts"]["fixed"] == 2
        assert all(it["output_rel"].endswith(".3mf") for it in status["items"])
        wrong = await _json(client, "batch_control", {"action": "rewind"})
        assert wrong["success"] is False

    _session(work)


# ====================================================================== several models (MODEL_TABS.md P6)
def _models(tmp_path):
    import trimesh
    paths = {}
    for name, mesh in (("cube", trimesh.creation.box(extents=(30, 30, 30))),
                       ("ball", trimesh.creation.icosphere(subdivisions=2, radius=10)),
                       ("bar", trimesh.creation.box(extents=(60, 10, 10)))):
        paths[name] = str(tmp_path / f"{name}.stl")
        mesh.export(paths[name])
    return paths


def test_the_tools_for_several_models_are_offered_and_marked_for_what_they_do():
    tools = {t.name: t for t in _session(lambda c: c.list_tools()).tools}
    assert {"list_models", "open_model", "use_model", "close_model"} <= set(tools)
    assert tools["list_models"].annotations.read_only_hint
    assert not tools["use_model"].annotations.read_only_hint           # it changes what every tool acts on
    assert tools["close_model"].annotations.destructive_hint
    assert not tools["close_model"].annotations.idempotent_hint         # twice closes two models
    assert "model_id" in tools["close_model"].input_schema["properties"]
    assert "several models" in mcp_server.INSTRUCTIONS


def test_an_assistant_can_hold_two_models_and_move_between_them(tmp_path):
    paths = _models(tmp_path)

    async def work(client):
        cube = await _json(client, "open_model", {"path": paths["cube"]})
        assert cube["success"] and cube["model_name"] == "cube.stl"
        # Changed, so the next open is kept beside it rather than replacing it (§7).
        sized = await _json(client, "set_size", {"longest_mm": 40})
        assert sized["model_id"] == cube["model_id"] and sized["model_name"] == "cube.stl"

        ball = await _json(client, "open_model", {"path": paths["ball"]})
        assert ball["success"] and ball["model_name"] == "ball.stl" and ball["model_id"] != cube["model_id"]
        assert "replaced" not in ball

        listed = await _json(client, "list_models")
        assert listed["count"] == 2 and listed["active"] == ball["model_id"]
        by_id = {m["model_id"]: m for m in listed["models"]}
        assert by_id[cube["model_id"]]["changed"] and not by_id[ball["model_id"]]["changed"]
        assert by_id[cube["model_id"]]["faces"] == 12 and by_id[ball["model_id"]]["faces"] == 320

        # Every tool acts on the active model, and says which one that is.
        looked = await _json(client, "analyze")
        assert looked["model_id"] == ball["model_id"] and looked["analysis"]["stats"]["face_count"] == 320

        back = await _json(client, "use_model", {"model_id": cube["model_id"]})
        assert back["success"] and back["model_id"] == cube["model_id"] and back["model_name"] == "cube.stl"
        size = await _json(client, "scale_info")
        assert size["model_id"] == cube["model_id"]
        assert size["largest_mm"] == pytest.approx(40, abs=1e-3), "the cube came back without its change"
        undone = await _json(client, "undo")
        assert undone["success"] and undone["model_id"] == cube["model_id"]

        # Opening a file that is already open makes it active instead of opening it twice.
        again = await _json(client, "open_model", {"path": paths["ball"]})
        assert again["focused_existing"] and again["model_id"] == ball["model_id"]
        assert (await _json(client, "list_models"))["count"] == 2

        unknown = await _json(client, "use_model", {"model_id": "t999"})
        assert unknown["success"] is False and "t999" in unknown["error"] and "list_models" in unknown["error"]

        closed = await _json(client, "close_model", {"model_id": cube["model_id"]})
        assert closed["success"] and closed["closed_model_id"] == cube["model_id"]
        assert closed["closed_model_name"] == "cube.stl" and closed["open_models"] == 1
        assert closed["model_id"] == ball["model_id"]                 # what is active now
        left = await _json(client, "list_models")
        assert [m["model_id"] for m in left["models"]] == [ball["model_id"]]

        last = await _json(client, "close_model")
        assert last["success"] and last["closed_model_id"] == ball["model_id"] and last["open_models"] == 0
        assert "model_id" not in last
        nothing = await _json(client, "analyze")
        assert nothing["success"] is False and "model_id" not in nothing

    _session(work)


def test_an_untouched_model_is_replaced_by_the_next_open_and_the_result_says_so(tmp_path):
    paths = _models(tmp_path)

    async def work(client):
        cube = await _json(client, "open_model", {"path": paths["cube"]})
        ball = await _json(client, "open_model", {"path": paths["ball"]})
        assert ball["model_id"] == cube["model_id"] and ball["replaced"] == "cube.stl"
        assert (await _json(client, "list_models"))["count"] == 1

    _session(work)


def test_load_model_still_replaces_the_active_model_and_leaves_the_others(tmp_path):
    paths = _models(tmp_path)

    async def work(client):
        cube = await _json(client, "load_model", {"path": paths["cube"]})
        assert cube["success"] and cube["model_name"] == "cube.stl"
        await _json(client, "set_size", {"longest_mm": 40})
        ball = await _json(client, "open_model", {"path": paths["ball"]})
        await _json(client, "set_size", {"longest_mm": 25})

        bar = await _json(client, "load_model", {"path": paths["bar"]})
        assert bar["success"] and bar["model_id"] == ball["model_id"] and bar["model_name"] == "bar.stl"
        history = await _json(client, "states")
        assert [s["operation"] for s in history["states"]] == ["load"], \
            "the replaced model's history should have gone with it"
        listed = await _json(client, "list_models")
        assert sorted(m["name"] for m in listed["models"]) == ["bar.stl", "cube.stl"]

        demo = await _json(client, "load_demo")
        assert demo["success"] and demo["model_id"] == ball["model_id"] and demo["model_name"] == "demo"
        assert (await _json(client, "list_models"))["count"] == 2

    _session(work)


def test_a_method_held_across_a_switch_acts_on_the_model_active_when_it_runs(tmp_path):
    """Scripts and tests hold `service.analyze`; it must not stay bound to the model it was taken from."""
    paths = _models(tmp_path)
    ws = mcp_server.service
    ws.clear()
    first = ws.open(paths["cube"], None, "new")
    ws.set_size(40.0)
    second = ws.open(paths["ball"], None, "new")
    held = ws.analyze
    assert held()["analysis"]["stats"]["face_count"] == 320
    ws.switch(first["tab_id"])
    assert held()["analysis"]["stats"]["face_count"] == 12
    assert second["tab_id"] != first["tab_id"]
    ws.clear()
    assert ws.list() == []


def test_heavy_steps_hold_the_workspace_gate_and_light_ones_do_not(monkeypatch):
    seen = {}

    def fake_repair(*args):
        seen["repair"] = (mcp_server.service.heavy.busy, (mcp_server.service.heavy.holder or {}).get("operation"))
        return {"success": True}

    def fake_info():
        seen["scale_info"] = mcp_server.service.heavy.busy
        return {"success": True}

    async def work(client):
        monkeypatch.setattr(mcp_server.service, "repair", fake_repair)
        monkeypatch.setattr(mcp_server.service, "scale_info", fake_info)
        await _json(client, "repair")
        await _json(client, "scale_info")

    _session(work)
    assert seen == {"repair": (True, "repair"), "scale_info": False}
    assert not mcp_server.service.heavy.busy


def test_models_put_away_on_disk_live_in_the_servers_own_folder_which_goes_when_it_ends(tmp_path):
    from engine.workspace import MemoryPolicy
    paths = _models(tmp_path)
    # A machine where only the active model may stay in memory.
    ws = mcp_server.make_workspace(policy=MemoryPolicy(total=8 << 30, available=8 << 30, max_hot=1),
                                   background=False)
    root = ws.park_root
    try:
        assert os.path.basename(root).startswith(mcp_server.MCP_PREFIX) and os.path.isdir(root)
        with open(os.path.join(root, "owner.pid"), encoding="ascii") as fh:
            assert int(fh.read()) == os.getpid()
        first = ws.open(paths["cube"], None, "new")
        ws.set_size(40.0)
        ws.open(paths["ball"], None, "new")
        parked = ws.tabs[first["tab_id"]]
        assert parked.status == "parked"
        folder = parked.svc._park.root
        assert os.path.commonpath([folder, root]) == root and os.listdir(folder)
        # It comes back whole when used.
        back = ws.switch(first["tab_id"])
        assert back["success"] and ws.tabs[first["tab_id"]].status == "hot"
        assert ws.scale_info()["largest_mm"] == pytest.approx(40, abs=1e-3)
    finally:
        ws.close()
    assert not os.path.exists(root)


def test_the_folder_goes_at_exit_even_when_the_server_is_never_closed():
    """Imported by the self-test or a script, the server is never run; its folder must still go."""
    import subprocess
    import sys
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run([sys.executable, "-c", "import mcp_server; print(mcp_server.service.park_root)"],
                         cwd=here, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr
    root = out.stdout.strip().splitlines()[-1]
    assert os.path.basename(root).startswith(mcp_server.MCP_PREFIX)
    assert not os.path.exists(root)


def test_a_folder_left_by_a_server_that_is_gone_is_swept_at_start_and_live_ones_are_left(tmp_path, monkeypatch):
    import time

    from engine import park
    monkeypatch.setattr(park.tempfile, "gettempdir", lambda: str(tmp_path))
    old = time.time() - 2 * park.STALE_AGE_S

    def folder(name, pid, mtime):
        path = tmp_path / (mcp_server.MCP_PREFIX + name)
        (path / "meshwright-park-x").mkdir(parents=True)
        (path / "meshwright-park-x" / "a.npy").write_bytes(b"x")
        if pid is not None:
            (path / park.OWNER).write_text(str(pid), encoding="ascii")
        os.utime(path, (mtime, mtime))
        return path

    dead = folder("dead", 2_000_000_001, old)
    young = folder("young", 2_000_000_001, time.time())       # an idle session's undo must survive
    alive = folder("alive", os.getppid(), old)
    window = tmp_path / (park.TEMP_PREFIX + "window")           # not ours to judge here
    window.mkdir()
    (window / park.OWNER).write_text(str(os.getppid()), encoding="ascii")
    os.utime(window, (old, old))

    ws = mcp_server.make_workspace()
    try:
        assert not dead.exists()
        assert young.exists() and alive.exists() and window.exists()
        assert os.path.dirname(ws.park_root) == str(tmp_path)
    finally:
        ws.close()
    assert not os.path.exists(ws.park_root)


def test_an_assistant_can_look_up_and_compare_materials():
    async def work(client):
        found = await _json(client, "find_materials", {"search": "ninjatek"})
        ids = [line.split(" = ")[0] for line in found["products"]][:2]
        one = await _json(client, "material_details", {"material_id": ids[0]})
        assert one["product"]["id"] == ids[0] and one["product"]["sources"]
        both = await _json(client, "compare_materials", {"product_ids": ids})
        assert both["success"] and [p["id"] for p in both["products"]] == ids
        alone = await _json(client, "compare_materials", {"product_ids": ids[:1]})
        assert alone["success"] is False and "at least two" in alone["error"]
    _session(work)


def test_an_assistant_gets_the_three_groups_and_no_best_one():
    async def work(client):
        ask = {"printer_id": "creality|ender 3 v3", "needs": ["outdoors"], "feel": "stiff",
               "printer_limits": {"enclosure": "enclosed", "nozzle_max": 300, "bed_max": 110}}
        got = await _json(client, "materials_for_model", ask)
        assert got["success"] and list(got["groups"]) == ["fits", "care", "no"] and "best" not in got
        assert "asa" in [k["kind"] for k in got["groups"]["fits"]] and "pla" in [k["kind"] for k in got["groups"]["no"]]
        wrong = await _json(client, "materials_for_model", {**ask, "needs": ["pretty"]})
        assert wrong["success"] is False and "outdoors" in wrong["error"]
        none = await _json(client, "materials_for_model", {"needs": ["outdoors"]})
        assert none["success"] is False and "printer" in none["error"]
    _session(work)


def test_the_picture_fit_comes_back_without_its_image():
    """The outline drawn over the picture is for the window; an assistant gets the numbers."""
    out = mcp_server._strip({"picture": {"fit_iou": 0.95, "method": "place", "overlay_png": "data:image/png;base64,AAAA"}})
    assert out["picture"] == {"fit_iou": 0.95, "method": "place"}


def test_repair_passes_its_voxel_size_and_passes_on(monkeypatch):
    seen = []

    async def work(client):
        monkeypatch.setattr(mcp_server.service, "repair", lambda *a, **k: seen.append((a, k)) or {"success": True})
        await _json(client, "repair", {"voxel_pitch": 0.4, "max_passes": 5})

    _session(work)
    args, kwargs = seen[0]
    assert 0.4 in (*args, *kwargs.values()) and 5 in (*args, *kwargs.values())


def test_mcp_fur_history_and_saved_export(tmp_path):
    pytest.importorskip("manifold3d")
    import trimesh

    model = tmp_path / "body.stl"
    trimesh.creation.box(extents=(10, 10, 10)).export(model)

    async def work(client):
        assert (await _json(client, "load_model", {"path": str(model)}))["success"]
        for side, name in [("+z", "Mane"), ("+x", "Tail")]:
            added = await _json(client, "add_fur", {"area": {"name": name, "side": side}})
            assert added["success"], added
        assert len((await _json(client, "list_fur"))["areas"]) == 2
        removed = await _json(client, "remove_fur", {"index": 1})
        assert removed["areas"][0]["name"] == "Tail"
        assert (await _json(client, "undo"))["success"]
        preview = await _json(client, "fur_preview")
        assert [r["name"] for r in preview["areas"]] == ["Mane", "Tail"]
        path = tmp_path / "fur.3mf"
        saved = await _json(client, "export_fur", {"path": str(path)})
        assert saved["success"] and path.is_file()
        assert saved["areas"] == preview["areas"]

    _session(work)
