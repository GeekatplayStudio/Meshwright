"""
Send to Meshwright (engine/inbox.py): the open window takes a model from ComfyUI's node,
an AI assistant or "Open with", over the loopback, with a token only this Windows user
can read. What it must refuse matters as much as what it opens.
"""
import http.client
import importlib
import importlib.util
import json
import os
import sys

import pytest

from engine import inbox
from engine.inbox import InboxError, InboxServer, check_model
from engine.validation import ValidationError

send_node = importlib.import_module("comfyui_nodes.Geekatplay-3D-MeshFix.send_node")


@pytest.fixture
def model(tmp_path):
    path = tmp_path / "made by comfy.glb"
    path.write_bytes(b"glTF" + b"\0" * 64)
    return str(path)


@pytest.fixture
def window(tmp_path):
    """A listening window, its hand-off file in tmp_path; `opened` records what it was given."""
    opened = []
    server = InboxServer(lambda path, source: opened.append((path, source)), version="9.9.9",
                         folder=str(tmp_path))
    server.start()
    server.opened = opened
    try:
        yield server
    finally:
        server.stop()


def _raw(server, method, route, body=b"", headers=None, token=True, host=True):
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    sent = {}
    if token:
        sent["X-Meshwright-Token"] = server.token
    sent.update(headers or {})
    conn.putrequest(method, route, skip_host=True, skip_accept_encoding=True)
    conn.putheader("Host", f"127.0.0.1:{server.port}" if host is True else host)
    for key, value in sent.items():
        conn.putheader(key, value)
    if body or method == "POST":
        conn.putheader("Content-Length", str(len(body)))
    conn.endheaders(body or None)
    reply = conn.getresponse()
    answer = json.loads(reply.read() or b"{}")
    conn.close()
    return reply.status, answer


# ---------------------------------------------------------------------- the happy path
def test_the_window_writes_where_it_listens_and_takes_it_away_when_it_closes(tmp_path):
    server = InboxServer(lambda p, s: None, version="1.2.3", folder=str(tmp_path))
    server.start()
    handoff = tmp_path / "inbox.json"
    found = json.loads(handoff.read_text(encoding="utf-8"))
    assert found["port"] == server.port and found["token"] == server.token and found["pid"] == os.getpid()
    assert len(found["token"]) >= 40
    assert inbox.ping(folder=str(tmp_path)) == {"ok": True, "app": "Meshwright", "version": "1.2.3"}
    server.stop()
    assert not handoff.exists()


def test_a_model_sent_is_handed_to_the_window_with_where_it_came_from(window, tmp_path, model):
    answer = inbox.send(model, source="comfyui", folder=str(tmp_path))
    assert answer["ok"] and answer["path"] == os.path.abspath(model)
    assert "made by comfy.glb" in answer["message"]
    assert window.opened == [(os.path.abspath(model), "comfyui")]
    inbox.send(f'"{model}"', source="made-up", folder=str(tmp_path))     # quotes from a copied path
    assert window.opened[-1] == (os.path.abspath(model), "other")


def test_a_zip_is_accepted(window, tmp_path):
    z = tmp_path / "pack.zip"
    z.write_bytes(b"PK\x03\x04" + b"\0" * 30)
    inbox.send(str(z), folder=str(tmp_path))
    assert window.opened[-1][0].endswith("pack.zip")


# ---------------------------------------------------------------------- what is refused
@pytest.mark.parametrize("name, words", [
    ("notes.txt", "not a model"), ("script.py", "not a model"), ("model.exe", "not a model")])
def test_only_models_are_opened(tmp_path, name, words):
    path = tmp_path / name
    path.write_text("x")
    with pytest.raises(ValidationError, match=words):
        check_model(str(path))


def test_missing_and_empty_files_are_explained(tmp_path):
    with pytest.raises(ValidationError, match="There is no file"):
        check_model(str(tmp_path / "gone.glb"))
    empty = tmp_path / "empty.stl"
    empty.write_bytes(b"")
    with pytest.raises(ValidationError, match="still be being saved"):
        check_model(str(empty))
    with pytest.raises(ValidationError, match="No file was named"):
        check_model("  ")
    with pytest.raises(ValidationError):
        check_model(None)


@pytest.mark.skipif(os.name != "nt", reason="a network path (\\\\server\\share) is only a network path on Windows; "
                    "elsewhere check_model deliberately leaves it to the file system")
def test_network_files_are_explained():
    for unc in (r"\\server\share\model.glb", "//server/share/model.glb"):
        with pytest.raises(ValidationError, match="another computer on the network"):
            check_model(unc)


def test_a_refused_file_is_answered_in_words_and_never_reaches_the_window(window, tmp_path):
    other = tmp_path / "virus.bat"
    other.write_text("echo")
    status, answer = _raw(window, "POST", "/open", json.dumps({"path": str(other)}).encode(),
                          {"Content-Type": "application/json"})
    assert status == 400 and "not a model" in answer["error"] and window.opened == []


def test_without_the_token_nothing_is_opened(window, model):
    body = json.dumps({"path": model}).encode()
    for token in (False, "wrong"):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Meshwright-Token"] = token
        status, answer = _raw(window, "POST", "/open", body, headers, token=False)
        assert status == 403 and "token" in answer["error"]
    status, _ = _raw(window, "GET", "/ping", token=False)
    assert status == 403
    assert window.opened == []


def test_a_web_page_cannot_send_even_with_the_token(window, model):
    body = json.dumps({"path": model}).encode()
    for extra in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
        status, answer = _raw(window, "POST", "/open", body, {"Content-Type": "application/json", **extra})
        assert status == 403 and "Web pages" in answer["error"]
    status, _ = _raw(window, "OPTIONS", "/open")
    assert status == 403
    # A page that rebinds its own name to 127.0.0.1 sends its own name as Host.
    status, _ = _raw(window, "POST", "/open", body, {"Content-Type": "application/json"},
                     host=f"evil.example:{window.port}")
    assert status == 403
    # A form post (the one kind a page may send without asking first) is not JSON.
    status, _ = _raw(window, "POST", "/open", b"path=x", {"Content-Type": "application/x-www-form-urlencoded"})
    assert status == 415
    status, _ = _raw(window, "POST", "/open", body, {"Content-Type": "text/plain"})
    assert status == 415
    assert window.opened == []


def test_other_routes_long_bodies_and_bad_json_are_refused(window, model):
    assert _raw(window, "GET", "/open")[0] == 404
    assert _raw(window, "POST", "/ping", b"{}", {"Content-Type": "application/json"})[0] == 404
    assert _raw(window, "GET", "/../inbox.json")[0] == 404
    status, _ = _raw(window, "POST", "/open", b"x" * (inbox.MAX_BODY + 1), {"Content-Type": "application/json"})
    assert status == 413
    assert _raw(window, "POST", "/open", b"{not json", {"Content-Type": "application/json"})[0] == 400
    assert _raw(window, "POST", "/open", b"[1]", {"Content-Type": "application/json"})[0] == 400
    assert window.opened == []


def test_a_loop_in_a_workflow_cannot_fill_the_window_with_tabs(tmp_path, model):
    now = [100.0]
    opened = []
    server = InboxServer(lambda p, s: opened.append(p), clock=lambda: now[0], folder=str(tmp_path))
    for _ in range(inbox.OPEN_LIMIT):
        assert server.receive(model, "comfyui")[0] == 200
    code, answer = server.receive(model, "comfyui")
    assert code == 429 and "Wait a minute" in answer["error"] and len(opened) == inbox.OPEN_LIMIT
    now[0] += 61
    assert server.receive(model, "comfyui")[0] == 200


def test_a_window_that_cannot_take_it_says_so_plainly(tmp_path, model):
    def broken(path, source):
        raise RuntimeError("C:\\internal\\trace")
    server = InboxServer(broken, folder=str(tmp_path))
    code, answer = server.receive(model, "comfyui")
    assert code == 500 and "internal" not in answer["error"] and "Try again" in answer["error"]


# ---------------------------------------------------------------------- several windows, none
def test_no_window_open_is_said_plainly(tmp_path, model):
    with pytest.raises(InboxError, match="not open") as caught:
        inbox.send(model, folder=str(tmp_path))
    assert caught.value.not_open
    # A file left by a window that crashed: nobody answers on its port.
    (tmp_path / "inbox.json").write_text(json.dumps({"port": 9, "token": "x"}), encoding="utf-8")
    with pytest.raises(InboxError, match="not answering") as caught:
        inbox.send(model, folder=str(tmp_path), timeout=1)
    assert caught.value.not_open
    (tmp_path / "inbox.json").write_text("{damaged", encoding="utf-8")
    with pytest.raises(InboxError, match="Restart Meshwright"):
        inbox.send(model, folder=str(tmp_path))


def test_a_mistake_is_explained_even_with_no_window_open(tmp_path):
    with pytest.raises(ValidationError, match="There is no file"):
        inbox.send(str(tmp_path / "nothing.glb"), folder=str(tmp_path))


def test_the_last_window_opened_answers_and_one_still_open_takes_over_when_it_closes(tmp_path):
    now = [0.0]
    first = InboxServer(lambda p, s: None, clock=lambda: now[0], folder=str(tmp_path))
    second = InboxServer(lambda p, s: None, folder=str(tmp_path))
    first.start()
    second.start()
    try:
        assert json.loads((tmp_path / "inbox.json").read_text())["port"] == second.port
        first._remove_handoff(first.port)          # not its file: left alone
        assert json.loads((tmp_path / "inbox.json").read_text())["port"] == second.port
        second.stop()
        assert not (tmp_path / "inbox.json").exists()
        now[0] += inbox.REWRITE_EVERY + 1
        first._keep_handoff()
        assert json.loads((tmp_path / "inbox.json").read_text())["port"] == first.port
    finally:
        first.stop()
        second.stop()


# ---------------------------------------------------------------------- the ComfyUI node
def test_the_comfyui_node_speaks_the_same_language_as_the_window(model):
    """The node cannot import the engine (frozen installs), so it has its own client."""
    opened = []
    server = InboxServer(lambda p, s: opened.append((p, s)))     # the sandbox's own inbox.json
    server.start()
    try:
        status = send_node.MeshwrightSendToApp().send(file_path=model)
        assert opened == [(os.path.abspath(model), "comfyui")]
        assert "Sent to Meshwright" in status["result"][0] and status["ui"]["text"]
    finally:
        server.stop()


def test_the_node_saves_a_mesh_first_and_sends_that(tmp_path, monkeypatch):
    import trimesh
    monkeypatch.setattr(send_node, "_output_dir", lambda: str(tmp_path))
    opened = []
    server = InboxServer(lambda p, s: opened.append(p))
    server.start()
    try:
        send_node.MeshwrightSendToApp().send(mesh=trimesh.creation.box(), name="my bust!")
        send_node.MeshwrightSendToApp().send(mesh={"vertices": [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                                                   "faces": [[0, 1, 2]]}, name="my bust!")
    finally:
        server.stop()
    assert [os.path.basename(p) for p in opened] == ["my bust_00001.glb", "my bust_00002.glb"]
    assert all(os.path.dirname(p) == str(tmp_path / "meshwright") for p in opened)


def test_the_node_finds_a_save_nodes_relative_path_in_the_output_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(send_node, "_output_dir", lambda: str(tmp_path))
    (tmp_path / "3D").mkdir()
    (tmp_path / "3D" / "Hy3D_00001_.glb").write_bytes(b"glTF")
    assert send_node.resolve_path("3D/Hy3D_00001_.glb") == str(tmp_path / "3D" / "Hy3D_00001_.glb")
    assert send_node.resolve_path("") == ""


def test_the_node_with_no_window_starts_meshwright_or_says_to(tmp_path, model, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "no window here"))
    monkeypatch.setattr(send_node, "_started", {"at": 0.0})
    node = send_node.MeshwrightSendToApp()
    monkeypatch.setattr(send_node, "_launch_command", lambda: None)
    with pytest.raises(send_node.SendError, match="Start Meshwright"):
        node.send(file_path=model)
    started = []
    monkeypatch.setattr(send_node, "_launch_command", lambda: [sys.executable])
    monkeypatch.setattr(send_node.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    status = node.send(file_path=model)
    assert started == [[sys.executable, model]] and "starting" in status["result"][0]
    # Run again moments later: it waits for the Meshwright it started instead of starting another.
    monkeypatch.setattr(send_node, "START_WAIT", 0.6)
    status = node.send(file_path=model)
    assert len(started) == 2 and "starting" in status["result"][0]     # none came up in time
    monkeypatch.setitem(send_node._started, "at", 0.0)
    with pytest.raises(send_node.SendError, match="Start Meshwright"):
        node.send(file_path=model, start_meshwright=False)


def test_the_node_refuses_what_meshwright_would_not_open(tmp_path):
    txt = tmp_path / "a.txt"
    txt.write_text("x")
    node = send_node.MeshwrightSendToApp()
    with pytest.raises(send_node.SendError, match="not a model"):
        node.send(file_path=str(txt))
    with pytest.raises(send_node.SendError, match="Connect a mesh"):
        node.send()
    with pytest.raises(send_node.SendError, match="There is no file"):
        node.send(file_path=str(tmp_path / "gone.glb"))
    assert node.IS_CHANGED() != node.IS_CHANGED()               # runs every time


def test_the_node_is_registered_even_when_the_mesh_nodes_cannot_load():
    package = importlib.import_module("comfyui_nodes.Geekatplay-3D-MeshFix")
    assert package.NODE_CLASS_MAPPINGS["MeshwrightSendToApp"] is send_node.MeshwrightSendToApp
    assert "Send to Meshwright" in package.NODE_DISPLAY_NAME_MAPPINGS["MeshwrightSendToApp"]
    assert len(package.NODE_CLASS_MAPPINGS) == len(package.NODE_DISPLAY_NAME_MAPPINGS)
    source = open(send_node.__file__, encoding="utf-8").read()
    assert "from engine" not in source and "import engine" not in source


def test_installing_the_nodes_records_how_to_start_meshwright(tmp_path):
    from scripts import install_comfyui_nodes as I
    exe = tmp_path / "Meshwright.exe"
    exe.write_bytes(b"MZ")
    assert I.meshwright_launch_command(frozen=True, executable=str(exe)) == [str(exe)]
    assert I.meshwright_launch_command(frozen=True, executable=str(tmp_path / "gone.exe")) is None
    from_source = I.meshwright_launch_command(frozen=False)
    assert from_source and from_source[-1].endswith(os.path.join("packaging", "launcher.py"))
    assert os.path.isfile(from_source[0])
    (tmp_path / "ComfyUI" / "custom_nodes").mkdir(parents=True)
    res = I.install_nodes(str(tmp_path / "ComfyUI"))
    cfg = json.loads((tmp_path / "ComfyUI" / "custom_nodes" / "Geekatplay-3D-MeshFix" / "meshwright_config.json")
                     .read_text(encoding="utf-8"))
    assert res["success"] and cfg["meshwright_launch"] == from_source
    assert (tmp_path / "ComfyUI" / "custom_nodes" / "Geekatplay-3D-MeshFix" / "send_node.py").is_file()


# ---------------------------------------------------------------------- Meshwright.exe model.glb
def _launcher():
    spec = importlib.util.spec_from_file_location(
        "mw_launcher", os.path.join(os.path.dirname(os.path.dirname(__file__)), "packaging", "launcher.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_open_with_hands_the_model_to_the_window_already_open(model, monkeypatch):
    launcher = _launcher()
    told = []
    monkeypatch.setattr(launcher, "_tell", told.append)                  # never a real message box
    monkeypatch.setattr(launcher, "_another_is_starting", lambda: False)
    assert launcher._sent_to_open_window(model) is False                 # none open: start one
    opened = []
    server = InboxServer(lambda p, s: opened.append((p, s)))
    server.start()
    try:
        assert launcher._sent_to_open_window(model) is True
        assert opened == [(os.path.abspath(model), "open-with")]
        assert launcher._sent_to_open_window(model + ".txt") is True     # said here, no second window
        assert told and "not a model" in told[-1]
    finally:
        server.stop()


# ---------------------------------------------------------------------- after review (2.11.0)
@pytest.mark.skipif(os.name != "nt", reason="Windows paths")
@pytest.mark.parametrize("path", [r"/\server\share\m.glb", r"\/server/share/m.glb", r"\\?\UNC\server\share\m.glb",
                                  r"\\.\C:\m.glb", r"\\?\C:\m.glb"])
def test_a_network_path_written_any_way_is_refused_before_windows_is_asked(path, monkeypatch):
    asked = []
    monkeypatch.setattr(inbox.os.path, "isfile", lambda p: asked.append(p) or False)
    with pytest.raises(ValidationError, match="another computer on the network"):
        check_model(path)
    assert asked == []


def test_a_crashed_windows_file_is_replaced_by_a_window_still_open(tmp_path):
    now = [0.0]
    live = InboxServer(lambda p, s: None, clock=lambda: now[0], folder=str(tmp_path))
    live.start()
    try:
        handoff = tmp_path / "inbox.json"
        handoff.write_text(json.dumps({"port": 9, "token": "x", "pid": 2_000_000_000}), encoding="utf-8")
        now[0] += inbox.REWRITE_EVERY + 0.5
        live._keep_handoff()
        assert json.loads(handoff.read_text())["port"] == live.port
        # Another window that is still running keeps its file.
        handoff.write_text(json.dumps({"port": 9, "token": "x", "pid": os.getppid()}), encoding="utf-8")
        now[0] += inbox.REWRITE_EVERY + 0.5
        live._keep_handoff()
        assert json.loads(handoff.read_text())["port"] == 9
    finally:
        live.stop()


def test_a_sender_finding_a_dead_windows_file_waits_for_the_live_one(tmp_path, model):
    import threading
    (tmp_path / "inbox.json").write_text(json.dumps({"port": 9, "token": "x", "pid": 2_000_000_000}),
                                         encoding="utf-8")
    opened = []
    live = InboxServer(lambda p, s: opened.append(p), folder=str(tmp_path))
    live._write_handoff = lambda: None                    # starts without writing its file...
    live.start()
    try:
        del live._write_handoff
        timer = threading.Timer(0.6, live._write_handoff)  # ...and puts it in place a moment later
        timer.start()
        assert inbox.send(model, folder=str(tmp_path))["ok"] and opened
    finally:
        live.stop()


def test_open_with_a_window_that_refuses_says_so_instead_of_a_second_window(model, monkeypatch, tmp_path):
    launcher = _launcher()
    told = []
    monkeypatch.setattr(launcher, "_tell", told.append)
    monkeypatch.setattr(launcher, "_another_is_starting", lambda: False)
    server = InboxServer(lambda p, s: None)
    server.start()
    try:
        monkeypatch.setattr(inbox, "OPEN_LIMIT", 0)
        assert launcher._sent_to_open_window(model) is True and "Wait a minute" in told[-1]
        bad = tmp_path / "notes.txt"
        bad.write_text("x")
        assert launcher._sent_to_open_window(str(bad)) is True and "not a model" in told[-1]
    finally:
        server.stop()
    assert launcher._sent_to_open_window(str(bad)) is False             # none open: the new one explains


def test_open_with_several_files_at_once_shares_one_new_window(model, monkeypatch):
    launcher = _launcher()
    monkeypatch.setattr(launcher, "_another_is_starting", lambda: True)
    monkeypatch.setattr(launcher, "_tell", lambda text: None)
    opened = []
    server = InboxServer(lambda p, s: opened.append(p))
    import threading
    timer = threading.Timer(0.7, server.start)            # the first one's window comes up
    timer.start()
    try:
        assert launcher._sent_to_open_window(model, wait=10) is True and opened
    finally:
        timer.join()
        server.stop()
    monkeypatch.setattr(launcher, "_another_is_starting", lambda: False)
    assert launcher._sent_to_open_window(model) is False


def test_the_start_up_mutex_is_held_by_the_first_only():
    if os.name != "nt":
        pytest.skip("Windows")
    first, second = _launcher(), _launcher()
    try:
        assert first._another_is_starting() is False
        assert second._another_is_starting() is True
    finally:
        import ctypes
        if first._STARTING["mutex"]:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(first._STARTING["mutex"]))


def test_a_node_refusal_without_words_still_says_something(monkeypatch, tmp_path):
    class Reply:
        def read(self, n):
            return b'{"ok": false}'

    class Conn:
        def __init__(self, *a, **k): pass
        def request(self, *a, **k): pass
        def getresponse(self): return Reply()
        def close(self): pass
    monkeypatch.setattr(send_node, "_handoff_soon", lambda: {"port": 1, "token": "t"})
    monkeypatch.setattr(send_node.http.client, "HTTPConnection", Conn)
    with pytest.raises(send_node.SendError, match="refused the model"):
        send_node.send_to_window(str(tmp_path / "x.glb"))


def test_a_window_with_sending_turned_off_says_so_rather_than_not_open(tmp_path, model):
    inbox.mark_off(folder=str(tmp_path))
    with pytest.raises(InboxError, match="tick 'Let ComfyUI") as caught:
        inbox.send(model, folder=str(tmp_path))
    assert not caught.value.not_open
    # Left behind by a Meshwright that has gone: just not open.
    (tmp_path / "inbox.json").write_text(json.dumps({"off": True, "pid": 2_000_000_000}), encoding="utf-8")
    with pytest.raises(InboxError, match="not open") as caught:
        inbox.send(model, folder=str(tmp_path))
    assert caught.value.not_open
    # A window that is listening takes the place of one that is not.
    inbox.mark_off(folder=str(tmp_path))
    now = [0.0]
    live = InboxServer(lambda p, s: None, clock=lambda: now[0], folder=str(tmp_path))
    live.start()
    try:
        (tmp_path / "inbox.json").write_text(json.dumps({"off": True, "pid": os.getppid()}), encoding="utf-8")
        now[0] += inbox.REWRITE_EVERY + 0.5
        live._keep_handoff()
        assert json.loads((tmp_path / "inbox.json").read_text())["port"] == live.port
    finally:
        live.stop()
    inbox.mark_off(folder=str(tmp_path))
    inbox.unmark_off(folder=str(tmp_path))
    assert not (tmp_path / "inbox.json").exists()


def test_the_node_says_turned_off_and_starts_no_second_window(model, monkeypatch):
    monkeypatch.setattr(send_node, "_started", {"at": 0.0})
    started = []
    monkeypatch.setattr(send_node, "_launch_command", lambda: [sys.executable])
    monkeypatch.setattr(send_node.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    inbox.mark_off()
    try:
        with pytest.raises(send_node.SendError, match="Meshwright is open, but"):
            send_node.MeshwrightSendToApp().send(file_path=model)
        assert started == []
    finally:
        inbox.unmark_off()
