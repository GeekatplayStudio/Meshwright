"""Connecting an AI assistant: the right command, and Claude Desktop's settings changed safely.

Every test works on settings files in a temporary folder; the real Claude Desktop settings are never read.
"""
import json
import os
import sys

from engine import mcp_setup as M

CMD = {"command": r"C:\Program Files\Meshwright\Meshwright.exe", "args": ["--mcp"], "ready": True, "problem": None}


def _claude_folder(tmp_path):
    folder = tmp_path / "Roaming" / "Claude"
    folder.mkdir(parents=True)
    return folder / M.CONFIG_NAME


def test_the_installed_program_starts_itself_as_the_server(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Users\x\AppData\Local\Programs\Meshwright\Meshwright.exe")
    cmd = M.server_command()
    assert cmd == {"command": sys.executable, "args": ["--mcp"], "ready": True, "problem": None}


def test_from_source_the_server_runs_on_the_projects_python():
    cmd = M.server_command()
    assert cmd["args"] == [os.path.join(M.ROOT, "mcp_server.py")]
    assert os.path.isfile(cmd["command"])
    if os.name == "nt":
        assert os.path.basename(cmd["command"]).lower() == "python.exe"
    else:
        # The project's own environment (.venv\\Scripts\\python.exe) is the Windows install's;
        # anywhere else the Python running this is what the server runs on.
        assert os.path.realpath(cmd["command"]) == os.path.realpath(sys.executable)


def test_the_lines_to_paste_quote_paths_with_spaces():
    lines = M.snippets(CMD)
    assert json.loads(lines["json"]) == {"mcpServers": {"meshwright": {"command": CMD["command"], "args": ["--mcp"]}}}
    assert lines["claude_code"] == r'claude mcp add meshwright -- "C:\Program Files\Meshwright\Meshwright.exe" --mcp'


def test_both_kinds_of_claude_desktop_install_are_found(tmp_path):
    roaming, local = tmp_path / "Roaming", tmp_path / "Local"
    assert M.desktop_config_paths(str(roaming), str(local)) == []
    (roaming / "Claude").mkdir(parents=True)
    store = local / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming" / "Claude"
    store.mkdir(parents=True)
    assert M.desktop_config_paths(str(roaming), str(local)) == [
        str(roaming / "Claude" / M.CONFIG_NAME), str(store / M.CONFIG_NAME)]


def test_meshwright_is_added_and_everything_else_is_kept(tmp_path):
    config = _claude_folder(tmp_path)
    before = {"mcpServers": {"blender": {"command": "uvx", "args": ["blender-mcp"]}},
              "preferences": {"quickEntry": True}}
    config.write_text(json.dumps(before), encoding="utf-8")
    res = M.add_to_claude_desktop([str(config)], CMD)
    assert res["success"] and res["written"] == [str(config)]
    after = json.loads(config.read_text(encoding="utf-8"))
    assert after["mcpServers"]["blender"] == before["mcpServers"]["blender"]
    assert after["preferences"] == before["preferences"]
    assert after["mcpServers"]["meshwright"] == {"command": CMD["command"], "args": ["--mcp"]}
    backup = json.loads((config.parent / (M.CONFIG_NAME + ".before-meshwright")).read_text(encoding="utf-8"))
    assert backup == before
    again = M.add_to_claude_desktop([str(config)], CMD)
    assert again["success"] and again["unchanged"] == [str(config)] and not again["written"]


def test_a_missing_settings_file_is_created(tmp_path):
    config = _claude_folder(tmp_path)
    res = M.add_to_claude_desktop([str(config)], CMD)
    assert res["success"]
    assert json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["meshwright"]["args"] == ["--mcp"]


def test_settings_that_cannot_be_read_are_left_exactly_as_they_were(tmp_path):
    config = _claude_folder(tmp_path)
    broken = '{"mcpServers": {"blender": {"command": "uvx",}}'          # a stray comma
    config.write_text(broken, encoding="utf-8")
    res = M.add_to_claude_desktop([str(config)], CMD)
    assert res["success"] is False and "left exactly as they were" in res["error"]
    assert config.read_text(encoding="utf-8") == broken
    assert not (config.parent / (M.CONFIG_NAME + ".before-meshwright")).exists()


def test_without_claude_desktop_the_answer_says_what_to_do(tmp_path):
    res = M.add_to_claude_desktop([], CMD)
    assert res["success"] is False and "claude.ai/download" in res["error"]


def test_without_the_mcp_package_nothing_is_written(tmp_path):
    config = _claude_folder(tmp_path)
    res = M.add_to_claude_desktop([str(config)], dict(CMD, ready=False, problem="Install the MCP package"))
    assert res == {"success": False, "error": "Install the MCP package"}
    assert not config.exists()
