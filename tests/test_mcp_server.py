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
        "check_printer", "check_walls", "measure_ring", "colour_info", "states", "repair", "fix_slivers",
        "simplify", "retopologize", "remove_shells", "keep_shells", "merge_shells", "simplify_shells",
        "move_shells", "rotate", "set_size", "thicken_walls", "fix_ring", "unwrap_uvs", "make_textures",
        "reload_textures", "reduce_colours", "recolour", "set_filament_colour", "add_filament",
        "merge_colours", "tidy_colours", "clear_colours", "undo", "redo", "revert", "export_stl",
        "export_model", "export_textures", "make_model_pack", "export_report",
        "batch_fix_folder", "batch_status", "batch_control"}
    for tool in tools.tools:
        assert tool.description and tool.annotations is not None, tool.name
    looks = {t.name for t in tools.tools if t.annotations.read_only_hint}
    assert {"analyze", "snapshot", "check_printer", "check_walls", "colour_info", "states"} <= looks
    assert not looks & {"repair", "export_model", "thicken_walls", "close_model"}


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
