"""
Connecting Meshwright to AI assistants.

An assistant such as Claude Desktop starts Meshwright's MCP server itself, from a
command written in its settings. Getting that command right by hand means finding
the installed exe or the project's Python, escaping backslashes in JSON, and not
breaking the other servers already in the file. This works the command out for
this installation and, if asked, adds it to Claude Desktop's settings: merged with
what is there, with a backup, and never over a file it cannot read.
"""
import glob
import importlib.util
import json
import os
import shutil
import subprocess
import sys

SERVER_NAME = "meshwright"
CONFIG_NAME = "claude_desktop_config.json"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def server_command() -> dict:
    """How to start this installation's MCP server: {command, args, ready, problem}."""
    if getattr(sys, "frozen", False):
        return {"command": sys.executable, "args": ["--mcp"], "ready": True, "problem": None}
    python = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
    if not os.path.isfile(python):
        python = sys.executable
        windowless = os.path.join(os.path.dirname(python), "python.exe")
        if os.path.basename(python).lower() == "pythonw.exe" and os.path.isfile(windowless):
            python = windowless
    ready = importlib.util.find_spec("mcp") is not None
    problem = None if ready else (
        "The MCP package is not installed, so assistants cannot start Meshwright yet. "
        f'Run install.bat again, or run:  "{python}" -m pip install "mcp>=2"')
    return {"command": python, "args": [os.path.join(ROOT, "mcp_server.py")], "ready": ready, "problem": problem}


def desktop_config_paths(appdata: str | None = None, localappdata: str | None = None) -> list[str]:
    """Claude Desktop's settings files on this PC: the ordinary install, and the Microsoft Store one."""
    appdata = appdata if appdata is not None else os.environ.get("APPDATA", "")
    localappdata = localappdata if localappdata is not None else os.environ.get("LOCALAPPDATA", "")
    found = []
    if appdata and os.path.isdir(os.path.join(appdata, "Claude")):
        found.append(os.path.join(appdata, "Claude", CONFIG_NAME))
    if localappdata:
        pattern = os.path.join(localappdata, "Packages", "Claude_*", "LocalCache", "Roaming", "Claude")
        found += [os.path.join(folder, CONFIG_NAME) for folder in sorted(glob.glob(pattern))]
    return found


def _quote(part: str) -> str:
    return subprocess.list2cmdline([part])


def snippets(cmd: dict | None = None) -> dict:
    """The lines to paste: JSON for Claude Desktop, Cursor and most other apps; a command for Claude Code."""
    cmd = cmd or server_command()
    entry = {"command": cmd["command"], "args": list(cmd["args"])}
    return {
        "json": json.dumps({"mcpServers": {SERVER_NAME: entry}}, indent=2),
        "claude_code": " ".join(["claude", "mcp", "add", SERVER_NAME, "--"]
                                + [_quote(cmd["command"])] + [_quote(a) for a in cmd["args"]]),
    }


def add_to_claude_desktop(paths: list[str] | None = None, cmd: dict | None = None) -> dict:
    """Write Meshwright into Claude Desktop's settings, keeping everything else in them."""
    cmd = cmd or server_command()
    if not cmd["ready"]:
        return {"success": False, "error": cmd["problem"]}
    paths = desktop_config_paths() if paths is None else paths
    if not paths:
        return {"success": False, "error": (
            "Claude Desktop was not found on this PC. Install it from claude.ai/download and open it once, "
            "then try again. For another AI app, copy the lines shown here into its MCP settings.")}
    entry = {"command": cmd["command"], "args": list(cmd["args"])}
    written, unchanged, failed = [], [], []
    for path in paths:
        try:
            data = {}
            if os.path.isfile(path):
                with open(path, encoding="utf-8-sig") as fh:
                    text = fh.read()
                data = json.loads(text) if text.strip() else {}
                if not isinstance(data, dict):
                    raise ValueError("it does not hold settings")
            servers = data.get("mcpServers")
            if servers is None:
                servers = data["mcpServers"] = {}
            elif not isinstance(servers, dict):
                raise ValueError("its list of MCP servers is not in the expected form")
            if servers.get(SERVER_NAME) == entry:
                unchanged.append(path)
                continue
            servers[SERVER_NAME] = entry
            if os.path.isfile(path):
                shutil.copy2(path, path + ".before-meshwright")
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
                fh.write("\n")
            os.replace(tmp, path)
            written.append(path)
        except (OSError, ValueError) as why:
            failed.append(f"{path}: {why}")
    if failed and not (written or unchanged):
        return {"success": False, "error": (
            "Claude Desktop's settings could not be changed, so they were left exactly as they were ("
            + "; ".join(failed) + "). Open Claude Desktop > Settings > Developer > Edit Config and paste "
            "the lines shown here instead.")}
    return {"success": True, "written": written, "unchanged": unchanged, "failed": failed,
            "next": "Quit Claude Desktop completely (right-click its icon by the clock > Quit) and open it again. "
                    "Meshwright then appears in its list of connectors."}
