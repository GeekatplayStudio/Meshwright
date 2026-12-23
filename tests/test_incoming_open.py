"""
Models that arrive by themselves (a watched folder, Send to Meshwright, "Open with"):
where they open in the workspace, and the window's bridge for watching and receiving.
"""
import json
import os
import sys

import numpy as np
import pytest
import trimesh

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app
from app import AppApi
from engine import inbox, settings
from engine.service import MeshService
from engine.workspace import MemoryPolicy, Workspace

GIB = 1024 ** 3


def _ws():
    return Workspace(autosave=False, background=False, policy=MemoryPolicy(total=96 * GIB, available=80 * GIB))


def _box(path, size):
    trimesh.creation.box(extents=[size] * 3).export(str(path))
    return str(path)


def _resave(path, size):
    """Save over the file, as Blender or ComfyUI does, so it is a later file than before."""
    before = os.stat(path).st_mtime_ns
    _box(path, size)
    os.utime(path, ns=(before + 10**9, before + 10**9))


def _size(ws):
    return float(np.asarray(ws.active_service().mesh.extents).max())


def test_a_model_saved_over_opens_beside_the_edited_tab_of_its_old_version(tmp_path):
    a = _box(tmp_path / "export.stl", 10)
    ws = _ws()
    try:
        ws.open(a)
        ws.active_service().set_size(40.0)              # worked on: not "as opened"
        same = ws.open(a, target="incoming")             # unchanged on disk: its tab comes forward
        assert same["focused_existing"] and len(ws.list()) == 1
        _resave(a, 20)
        res = ws.open(a, target="incoming")
        assert not res.get("focused_existing") and len(ws.list()) == 2 and ws.active_id == "t2"
        assert _size(ws) == pytest.approx(20.0)
        assert float(np.asarray(ws.tabs["t1"].svc.mesh.extents).max()) == pytest.approx(40.0)   # kept
    finally:
        ws.close()


def test_an_untouched_tab_of_the_old_version_is_simply_reloaded(tmp_path):
    a = _box(tmp_path / "export.stl", 10)
    ws = _ws()
    try:
        ws.open(a)
        _resave(a, 25)
        ws.open(a, target="incoming")
        assert len(ws.list()) == 1 and _size(ws) == pytest.approx(25.0)
    finally:
        ws.close()


def test_each_model_that_arrives_gets_a_tab_of_its_own(tmp_path):
    """An untouched tab of another file is not replaced by what arrives (only "new" reuses it)."""
    a, b = _box(tmp_path / "a.stl", 10), _box(tmp_path / "b.stl", 20)
    ws = _ws()
    try:
        ws.open(a, target="incoming")
        ws.open(b, target="incoming")
        assert [t["id"] for t in ws.list()] == ["t1", "t2"] and ws.active_id == "t2"
        assert ws.tabs["t1"].svc.file_path.endswith("a.stl")
        ws.open(a, target="incoming")                     # unchanged: its tab comes forward
        assert ws.active_id == "t1" and len(ws.list()) == 2
    finally:
        ws.close()


def test_the_new_version_opens_right_after_the_tab_of_the_old_one(tmp_path):
    a, b, c = (_box(tmp_path / f"{n}.stl", s) for n, s in (("a", 10), ("b", 12), ("c", 14)))
    ws = _ws()
    try:
        for path in (a, b, c):
            ws.open(path, target="incoming")
        ws.tabs["t1"].svc.set_size(40.0)
        _resave(a, 20)
        ws.open(a, target="incoming")
        assert [ws.tabs[t].name for t in ws.order] == ["a.stl", "a.stl", "b.stl", "c.stl"]
        assert ws.order[1] == ws.active_id
    finally:
        ws.close()


def test_opening_by_hand_still_switches_to_the_tab_already_open(tmp_path):
    """Unchanged behaviour: Open model on a file already open shows its tab."""
    a = _box(tmp_path / "export.stl", 10)
    ws = _ws()
    try:
        ws.open(a)
        ws.active_service().set_size(40.0)
        _resave(a, 20)
        assert ws.open(a)["focused_existing"] and len(ws.list()) == 1
    finally:
        ws.close()


# ---------------------------------------------------------------------- the bridge
@pytest.fixture
def api(monkeypatch):
    pushed = []
    monkeypatch.setattr(app, "_bring_forward", lambda: None)
    monkeypatch.setattr(app._eval_queue, "put", pushed.append)
    a = AppApi(MeshService(autosave=False))
    a.pushed = pushed
    settings.put("watch_folder", None)
    settings.put("send_to_window", None)
    try:
        yield a
    finally:
        a._stop_watching_all()
        settings.put("watch_folder", None)
        settings.put("send_to_window", None)


def _calls(pushed, name):
    out = []
    for item in pushed:
        script = item[0] if isinstance(item, tuple) else item      # (script, the tab it is about)
        if f"window.meshwright.{name}(" in script:
            out.append(json.loads(script.split(f"window.meshwright.{name}(", 1)[1][:-1]))
    return out


def test_watching_is_remembered_and_comes_back_at_the_next_start(api, tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    res = api.watch_start(str(folder), True)
    assert res["success"] and res["watching"] and res["folder"] == str(folder) and res["subfolders"]
    assert settings.get("watch_folder") == {"folder": str(folder), "subfolders": True, "on": True}
    status = api.watch_status()
    assert status["watching"] and status["remembered"] == str(folder)
    # This window closed, then Meshwright started again: watching comes back.
    api._watcher().stop()
    again = AppApi(MeshService(autosave=False))
    try:
        again._resume_watch()
        assert again._watcher().status()["folder"] == str(folder)
    finally:
        again._stop_watching_all()
    api.watch_start(str(folder), True)
    stopped = api.watch_stop()
    assert stopped["success"] and not stopped["watching"]
    assert settings.get("watch_folder")["on"] is False and api.watch_status()["remembered"] == str(folder)


@pytest.mark.skipif(os.name != "nt", reason="one window per folder is a named Windows mutex (watch.claim); "
                    "elsewhere a second window may watch the same folder")
def test_a_second_window_does_not_watch_what_the_first_one_watches(api, tmp_path):
    folder = tmp_path / "out"
    folder.mkdir()
    assert api.watch_start(str(folder), True)["success"]
    # It says so, and leaves the setting as it is.
    second = AppApi(MeshService(autosave=False))
    try:
        second._resume_watch()
        assert not second._watcher().watching
        assert settings.get("watch_folder")["on"] is True
    finally:
        second._stop_watching_all()


def test_a_folder_that_cannot_be_watched_is_an_error_in_words(api, tmp_path):
    res = api.watch_start(str(tmp_path / "gone"), False)
    assert res["success"] is False and "There is no folder" in res["error"]


def test_a_remembered_folder_that_is_gone_is_said_once_and_not_tried_again(api, tmp_path):
    settings.put("watch_folder", {"folder": str(tmp_path / "unplugged"), "subfolders": False, "on": True})
    api._resume_watch()
    notes = _calls(api.pushed, "incomingNote")
    assert notes and notes[0]["kind"] == "error" and "could not be watched again" in notes[0]["text"]
    assert settings.get("watch_folder")["on"] is False


def test_what_the_watch_finds_goes_to_the_page_to_open(api, tmp_path):
    api._watch_found([str(tmp_path / "a.glb")])
    assert _calls(api.pushed, "incoming") == [{"paths": [str(tmp_path / "a.glb")], "source": "watch"}]


def test_send_to_meshwright_listens_unless_turned_off(api, tmp_path):
    model = _box(tmp_path / "sent.stl", 5)
    api._start_inbox()
    try:
        assert api.watch_status()["receiving"] and api.watch_status()["receive_on"]
        inbox.send(model, source="comfyui")
        assert _calls(api.pushed, "incoming")[-1] == {"paths": [os.path.abspath(model)], "source": "comfyui"}
        off = api.receive_set(False)
        assert off["receiving"] is False and off["receive_on"] is False and settings.get("send_to_window") is False
        with pytest.raises(inbox.InboxError, match="Meshwright is open, but it is not taking models") as caught:
            inbox.send(model)
        assert not caught.value.not_open                 # not "start Meshwright": it is open
        api._stop_watching_all()                         # closing takes the "off" note away
        with pytest.raises(inbox.InboxError, match="not open") as caught:
            inbox.send(model)
        assert caught.value.not_open
        api._start_inbox()                               # at the next start: stays off
        assert not api.watch_status()["receiving"]
        assert api.receive_set(True)["receiving"]
    finally:
        api._stop_inbox()


def test_the_new_calls_are_offered_to_the_page():
    offered = dir(AppApi(MeshService(autosave=False)))
    for name in ("watch_status", "watch_start", "watch_stop", "receive_set"):
        assert name in offered
    for name in ("_watch_found", "_start_inbox", "_resume_watch"):
        assert name not in offered


def test_a_tab_brought_back_at_start_still_knows_its_file(tmp_path):
    """After a restart, the same model sent again unchanged comes forward; saved over, it opens beside."""
    a = _box(tmp_path / "kept.stl", 10)

    def ws_saved():
        return Workspace(autosave=True, background=False, policy=MemoryPolicy(total=96 * GIB, available=80 * GIB))
    first = ws_saved()
    first.open(a)
    first.active_service().set_size(30.0)
    for tab in first.tabs.values():
        assert tab.svc.store.flush(timeout=30)
    first.close(keep_recovery=True, reason="quit")
    back = ws_saved()
    try:
        back.restore_previous()
        assert len(back.list()) == 1
        tid = back.order[0]
        assert back.tabs[tid].file_stamp is not None
        assert back.open(a, target="incoming")["focused_existing"]
        _resave(a, 20)
        assert not back.open(a, target="incoming").get("focused_existing") and len(back.list()) == 2
    finally:
        back.close()


def test_watching_a_folder_another_window_watches_says_so(api, tmp_path, monkeypatch):
    from engine import watch
    folder = tmp_path / "shared"
    folder.mkdir()
    monkeypatch.setattr(api._watcher(), "_claimer", lambda path: None)
    res = api.watch_start(str(folder), False)
    assert res["success"] is False
    assert "Another Meshwright window is already watching" in res["error"]
    assert not api._watcher().watching
    assert isinstance(watch.WatchedElsewhere(""), Exception)
