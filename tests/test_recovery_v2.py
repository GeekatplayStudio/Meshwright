"""
Phase 5 of model tabs: crash recovery v2, and tabs that come back after a restart
(docs/design/MODEL_TABS.md §4.3 "Crash recovery", §5f, §7 Q4).

Every tab's model is kept on disk as it changes, in the park format (tab.json last),
in the window's session folder, with workspace.json listing the tabs. Closing the
window keeps them all; the next start brings every tab back put away, with its undo
history, and shows the one that was on screen. A crash is brought back the same way.

What is pinned here:
- after a normal quit, everything comes back: tab order, the tab on screen, names,
  paths, every step of undo and redo, UV, colours, paint and texture maps;
- a stop at any point of a write (mid-write, before tab.json, before workspace.json)
  never loses a committed change and never gives half a model;
- a 2.2.0 session (journal.json + state_NNNN.npz) is still offered and restored;
- closing to update, then starting again, brings back every tab;
- closing a tab deletes its files; quitting keeps them;
- tidying never deletes a live session, ours, or one waiting to be restored;
- a damaged tab is left out with a message naming the file, and the others come back;
- the assistant's (MCP) workspace never restores anything.

Every test runs in its own LOCALAPPDATA (and conftest.py's sandbox around that).
"""
import json
import os
import time

import numpy as np
import pytest
import trimesh

import test_memory_diet as MD
import test_park as TP
from engine import park as P
from engine import session_store as SS
from engine.service import MeshService
from engine.session_store import SessionStore
from engine.workspace import Workspace
from test_workspace import ROOMY, _stl
from engine.workspace import MemoryPolicy

textured = MD.textured
coloured = MD.coloured

DEAD_PID = 4_000_000_003          # a number no process can have


@pytest.fixture(autouse=True)
def appdata(tmp_path, monkeypatch):
    folder = tmp_path / "appdata"
    folder.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(folder))
    root = SS.sessions_root()
    assert root.startswith(str(folder)), "the test must never touch a real profile"
    return folder


def _ws(**kw) -> Workspace:
    return Workspace(log=kw.pop("log", None), progress=None, autosave=True,
                     policy=MemoryPolicy(**ROOMY), background=False, **kw)


def _flush(ws):
    for tab in ws.tabs.values():
        assert tab.svc.store.flush(timeout=30), f"{tab.name} was not saved"


def _print(svc) -> dict:
    """Everything a model holds (test_park.everything), less the texture version number,
    which a new process hands out afresh on purpose."""
    out = TP.everything(svc)
    out.pop("version")
    return out


def _crash(ws):
    """Meshwright stops dead: nothing more is written, and its process is gone."""
    from engine.park import COMPACTOR
    for tab in list(ws.tabs.values()) + ([] if ws._blank is None else [type("B", (), {"svc": ws._blank})]):
        svc = tab.svc
        store = getattr(svc, "store", None)
        if store is not None:
            store.closed = True
            SS.AUTOSAVER.cancel(store)
        COMPACTOR.forget(svc)
        if svc._park is not None:
            svc._park.freeze()
    ws.run.claim.release()                         # the system lets go of a dead process's locks
    path = os.path.join(ws.run.dir, SS.RUN_FILE)
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    doc["pid"], doc["created"] = DEAD_PID, 1.0
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def _three(ws, textured, coloured, stl):
    """Three tabs with work in them: a textured model with paint and something to redo,
    a coloured one, and a plain one. The second is left on screen."""
    ws.open(textured)
    svc = ws.active_service()
    svc.spill_from_faces = 0                       # old steps really go to disk
    svc.remember_saves = False
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    svc.set_size(80.0)
    svc.move_pieces([1], [3.0, 0.0, 0.0])
    svc.reduce_colours(3, min_detail_mm=0)
    svc.brush_colours([np.asarray(svc.mesh.vertices[0]).tolist()], 4.0, 2)
    svc.set_filament_colour(1, "#ff00ff")
    svc.set_size(60.0)
    svc.undo()                                     # something to redo
    ws.open(coloured)
    svc = ws.active_service()
    svc.remember_saves = False
    svc.set_size(50.0)
    svc.reduce_colours(2, min_detail_mm=0)
    ws.open(stl)
    ws.active_service().set_size(33.0)
    ws.switch(ws.order[1])
    _flush(ws)


def _snapshot(ws) -> dict:
    return {"order": [ws.tabs[i].name for i in ws.order],
            "active": ws.tabs[ws.active].name,
            "paths": [ws.tabs[i].svc.file_path for i in ws.order],
            "models": [_print(ws.tabs[i].svc) for i in ws.order]}


# ====================================================================== a normal quit
def test_after_a_normal_quit_every_tab_comes_back_exactly_put_away(textured, coloured, tmp_path):
    stl = _stl(tmp_path, "plain.stl")
    ws = _ws()
    _three(ws, textured, coloured, stl)
    before = _snapshot(ws)
    ws.close(keep_recovery=True, reason="quit")
    doc = SS.read_run(ws.run.dir)
    assert doc["state"] == "restore" and doc["reason"] == "quit" and len(doc["tabs"]) == 3

    back = _ws()
    try:
        out = back.restore_previous()
        assert out["restored"] == 3 and out["reason"] == "quit" and out["skipped"] == []
        assert back.run.name == ws.run.name, "the old session folder is taken over, not copied"
        # Put away: nothing of any model is in memory until it is shown.
        for tab in back.tabs.values():
            assert tab.status == "parked" and tab.svc.resident_bytes() == 0
        assert [back.tabs[i].name for i in back.order] == before["order"]
        assert back.tabs[back.active].name == before["active"] == out["names"][1]
        listed = back.list()
        assert [t["file_path"] for t in listed] == before["paths"]
        assert [t["modified"] for t in listed] == [True, True, True]
        assert all(t["faces"] > 0 for t in listed)
        # Everything: every step of undo and redo, UV, colours, paint, maps, the history.
        for i in back.order:
            back.tabs[i].svc.unpark()                  # what showing it does
        after = [_print(back.tabs[i].svc) for i in back.order]
        for name, x, y in zip(before["order"], before["models"], after):
            assert x == y, f"{name} did not come back as it was"
        first = back.tabs[back.order[0]].svc
        assert first.materials.has_textures() and first.current.uv is not None
        assert first.current.paint is not None and first._redo
        # And it still works: redo, undo, a new edit.
        assert first.redo()["success"] and first.undo()["success"]
        assert first.set_size(70.0)["success"]
    finally:
        back.close()


@pytest.mark.parametrize("stale", [False, True])
def test_texture_pictures_encoded_before_a_quit_are_not_encoded_again(textured, monkeypatch, stale):
    """The maps as the page shows them (seconds to encode) come back with the tab,
    but only if they were encoded for exactly the maps the tab comes back with."""
    ws = _ws()
    ws.open(textured)
    svc = ws.active_service()
    shown = svc.materials.get_ui_payload()
    assert shown["albedo"]
    folder = svc.store.dir
    ws.close(keep_recovery=True, reason="quit")
    path = os.path.join(folder, P.UI_PAYLOAD)
    assert os.path.isfile(path), "a quit keeps the encoded pictures"
    if stale:
        saved = json.load(open(path, encoding="utf-8"))
        json.dump(dict(saved, version=saved["version"] - 1), open(path, "w", encoding="utf-8"))
    back = _ws()
    try:
        back.restore_previous()
        got = back.tabs[back.order[0]].svc
        got.unpark()
        remembered = got.materials.remembered_ui_payload()
        if stale:
            assert remembered is None, "pictures of other maps are never shown"
            return
        assert remembered is not None
        assert remembered["version"] == got.materials.version
        assert {k: v for k, v in remembered.items() if k != "version"} == \
               {k: v for k, v in shown.items() if k != "version"}
        from PIL import Image
        monkeypatch.setattr(Image.Image, "save", lambda *a, **k: pytest.fail("encoded again"))
        assert got.materials.get_ui_payload() is remembered
    finally:
        back.close()


def test_after_a_crash_the_pictures_saved_with_the_last_change_come_back(textured):
    ws = _ws()
    ws.open(textured)
    svc = ws.active_service()
    shown = svc.materials.get_ui_payload()
    svc.set_size(40.0)                             # the autosave of this change keeps them too
    _flush(ws)
    _crash(ws)
    back = _ws()
    try:
        assert back.restore_previous()["reason"] == "crash"
        got = back.tabs[back.order[0]].svc
        got.unpark()
        remembered = got.materials.remembered_ui_payload()
        assert remembered is not None and remembered["albedo"] == shown["albedo"]
    finally:
        back.close()


def test_the_tab_on_screen_is_shown_and_the_others_stay_on_disk(textured, coloured, tmp_path):
    stl = _stl(tmp_path, "plain.stl")
    ws = _ws()
    _three(ws, textured, coloured, stl)
    ws.close(keep_recovery=True, reason="quit")
    back = _ws()
    try:
        out = back.restore_previous()
        res = back.switch(out["active"])
        assert res["success"] and "preview" in res and res["tab_id"] == out["active"]
        statuses = {back.tabs[i].name: back.tabs[i].status for i in back.order}
        assert statuses == {"pieces.glb": "parked", "pieces.ply": "hot", "plain.stl": "parked"}
    finally:
        back.close()


def test_closing_a_tab_deletes_its_files_and_quitting_keeps_the_others(tmp_path):
    a, b = _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)
    ws = _ws()
    ws.open(a)
    ws.active_service().set_size(30.0)
    ws.open(b)
    _flush(ws)
    folder_a = ws.tabs["t1"].svc.store.dir
    folder_b = ws.tabs["t2"].svc.store.dir
    assert os.path.isfile(os.path.join(folder_a, P.BUNDLE))
    ws.close_tab("t1")
    assert not os.path.exists(folder_a), "closing a tab deletes its files"
    assert [t["folder"] for t in SS.read_run(ws.run.dir)["tabs"]] == [os.path.basename(folder_b)]
    ws.close(keep_recovery=True, reason="quit")
    assert os.path.isfile(os.path.join(folder_b, P.BUNDLE)), "quitting keeps them"
    back = _ws()
    try:
        out = back.restore_previous()
        assert out["names"] == ["b.stl"]
    finally:
        back.close()


def test_a_closed_tab_whose_folder_could_not_be_deleted_never_comes_back(tmp_path, monkeypatch):
    a, b = _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)
    ws = _ws()
    ws.open(a)
    ws.active_service().set_size(30.0)                 # not as opened: b gets a tab of its own
    ws.open(b)
    _flush(ws)
    folder_a = ws.tabs["t1"].svc.store.dir
    # A virus scanner holds the files: neither the marker nor the folder can be deleted.
    real_remove = os.remove
    with monkeypatch.context() as m:
        m.setattr(SS, "_remove_folder", lambda path: None)
        m.setattr(P, "_remove_tree", lambda path: None)
        m.setattr(os, "remove", lambda path: (_ for _ in ()).throw(PermissionError(path))
                            if os.path.dirname(path) == folder_a else real_remove(path))
        ws.close_tab("t1")
    assert os.path.isfile(os.path.join(folder_a, P.BUNDLE))
    assert os.path.basename(folder_a) in SS.read_run(ws.run.dir)["closed"]
    ws.close(keep_recovery=True, reason="quit")
    back = _ws()
    try:
        assert back.restore_previous()["names"] == ["b.stl"]
        assert not os.path.exists(folder_a), "deleted once it could be"
    finally:
        back.close()


def test_a_quit_with_nothing_open_leaves_nothing_behind(tmp_path):
    ws = _ws()
    ws.open(_stl(tmp_path, "a.stl"))
    ws.close_tab()
    run = ws.run.dir
    ws.close(keep_recovery=True, reason="quit")
    assert not os.path.exists(run)


def test_without_keep_recovery_everything_goes(tmp_path):
    ws = _ws()
    ws.open(_stl(tmp_path, "a.stl"))
    _flush(ws)
    run = ws.run.dir
    ws.close()
    assert not os.path.exists(run)
    assert SS.find_runs() == []


# ====================================================================== the autosave itself
def test_paint_waits_until_left_alone_and_a_change_of_shape_is_written_at_once(textured):
    ws = _ws()
    try:
        ws.open(textured)
        svc = ws.active_service()
        store = svc.store
        assert store.flush(timeout=30)
        svc.reduce_colours(3, min_detail_mm=0)
        assert store.flush(timeout=30)
        vertices = np.asarray(svc.mesh.vertices).nbytes
        svc.autosave_idle_s = 0.6
        svc.brush_colours([np.asarray(svc.mesh.vertices[0]).tolist()], 4.0, 2)
        stroke = svc.current.id
        doc = json.load(open(os.path.join(store.dir, P.BUNDLE), encoding="utf-8"))
        assert doc["states"][-1]["id"] != stroke, "a stroke of paint is not written straight away"
        assert SS.AUTOSAVER.pending(store)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            doc = json.load(open(os.path.join(store.dir, P.BUNDLE), encoding="utf-8"))
            if doc["states"][-1]["id"] == stroke:
                break
            time.sleep(0.05)
        assert doc["states"][-1]["id"] == stroke, "written once the model was left alone"
        # Only what the stroke changed was written: its paint layers, not the shape.
        assert 0 < store.last_write["bytes"] < vertices
        svc.set_size(40.0)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and json.load(open(os.path.join(store.dir, P.BUNDLE),
                                                             encoding="utf-8"))["states"][-1]["id"] != svc.current.id:
            time.sleep(0.02)
        assert json.load(open(os.path.join(store.dir, P.BUNDLE), encoding="utf-8"))["states"][-1]["id"] == svc.current.id
    finally:
        ws.close()


def test_the_undo_files_and_the_recovery_copy_are_one_set_of_files(textured):
    ws = _ws()
    try:
        ws.open(textured)
        svc = ws.active_service()
        svc.spill_from_faces = 0
        for size in (50, 60, 70, 80, 90):
            svc.set_size(float(size))
        assert svc.store.flush(timeout=30)
        assert svc._park.root == svc.store.dir
        doc = P.read_bundle(svc.store.dir)
        named = set(P._keys_in(doc))
        on_disk = {n[:-4] for n in os.listdir(svc.store.dir) if n.endswith(".npy")}
        assert named <= on_disk
        assert on_disk - named == set(), "no file is left that the copy does not name"
    finally:
        ws.close()


def test_every_file_the_recovery_copy_names_is_on_the_disk_before_the_copy(textured, monkeypatch):
    """A power cut must never leave a tab.json naming a file still in the write cache."""
    events = []
    real_fsync, real_json = os.fsync, P.ParkStore.write_json
    monkeypatch.setattr(P.os, "fsync", lambda fd: (events.append("fsync"), real_fsync(fd))[1])

    def json_spy(self, name, doc, sync=False):
        events.append(("json", name, sync))
        return real_json(self, name, doc, sync=sync)

    monkeypatch.setattr(P.ParkStore, "write_json", json_spy)
    ws = _ws()
    try:
        ws.open(textured)
        svc = ws.active_service()
        svc.spill_from_faces = 0                       # undo steps go to disk unflushed first
        for size in (50, 60, 70):
            svc.set_size(float(size))
        assert svc.store.flush(timeout=30)
        store = svc._park
        named = set(P._keys_in(P.read_bundle(store.root)))
        assert named and named <= store._synced, f"not flushed: {sorted(named - store._synced)}"
        last = max(i for i, e in enumerate(events) if isinstance(e, tuple) and e[1] == P.BUNDLE)
        assert events[last][2] is True and "fsync" in events[:last]
    finally:
        ws.close()


def test_an_undo_step_spilled_to_disk_is_not_flushed(tmp_path, monkeypatch):
    """Only the recovery copy pays for the flush; spilling undo steps stays as fast as before."""
    calls = []
    monkeypatch.setattr(P.os, "fsync", lambda fd: calls.append(fd))
    store = P.ParkStore(str(tmp_path / "park"))
    key = store.write(np.arange(1000, dtype=np.float32), "v")
    assert calls == [] and key not in store._synced
    assert store.write(np.zeros(10), "w", sync=True) and len(calls) == 1


# ====================================================================== a crash
def _restored_current(ws) -> MeshService:
    svc = ws.tabs[ws.order[0]].svc
    svc.unpark()
    # Never half a model: every step reads back whole and matches its own measurements.
    for st in svc._states + svc._redo:
        assert len(st.mesh.faces) == st.analysis["stats"]["face_count"]
    return svc


def test_a_crash_brings_every_tab_back_with_a_word_that_it_was_a_crash(tmp_path):
    a, b = _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)
    ws = _ws()
    ws.open(a)
    ws.active_service().set_size(30.0)
    ws.open(b)
    _flush(ws)
    _crash(ws)
    back = _ws()
    try:
        out = back.restore_previous()
        assert out["reason"] == "crash" and out["names"] == ["a.stl", "b.stl"]
        assert back.tabs[back.active].name == "b.stl"
        assert _restored_current(back).current.operation == "set_size"
    finally:
        back.close()


def test_crash_after_crash_leaves_no_pile_of_empty_folders(tmp_path):
    """Each window makes an empty folder for its blank model; a crash leaves it behind.
    The next start clears such empty, unlisted folders, and touches nothing with a file in it."""
    a = _stl(tmp_path, "a.stl")
    ws = _ws()
    ws.open(a)
    ws.active_service().set_size(30.0)
    _flush(ws)
    _crash(ws)
    for _ in range(3):
        back = _ws()
        assert back.restore_previous()["names"] == ["a.stl"]
        _crash(back)
    last = _ws()
    try:
        out = last.restore_previous()
        assert out["names"] == ["a.stl"] and out["reason"] == "crash"
        run = last.run.dir
        empty = [f for f in SS.tab_folders(run) if not os.listdir(os.path.join(run, f))]
        assert len(empty) <= 1, f"empty folders piled up: {empty}"     # only this window's own blank
        assert _restored_current(last).current.operation == "set_size"
    finally:
        last.close()


def test_a_crash_while_arrays_are_being_written_keeps_the_last_committed_change(tmp_path, monkeypatch):
    ws = _ws()
    ws.open(_stl(tmp_path, "a.stl", size=10.0))
    svc = ws.active_service()
    svc.set_size(30.0)
    _flush(ws)
    good = [st.id for st in svc._states]
    real_write = P.ParkStore.write
    calls = {"n": 0}

    def dies(self, obj, name, sync=False):
        calls["n"] += 1
        if calls["n"] > 0:
            # Half an array on disk under its temporary name, then the end.
            with open(self.path("half") + ".tmp", "wb") as fh:
                fh.write(b"\x93NUMPY")
            raise OSError("the process stopped here")
        return real_write(self, obj, name, sync=sync)

    with monkeypatch.context() as m:
        m.setattr(P.ParkStore, "write", dies)
        svc.set_size(50.0)
        assert svc.store.flush(timeout=30) is False
    _crash(ws)
    back = _ws()
    try:
        out = back.restore_previous()
        assert out["restored"] == 1, (out, SS.find_runs())
        got = _restored_current(back)
        assert [st.id for st in got._states] == good
        assert max(np.asarray(got.mesh.extents)) == pytest.approx(30.0)
        assert not [n for n in os.listdir(got.store.dir) if n.endswith(".tmp")], "half-written files are tidied"
    finally:
        back.close()


def test_a_crash_before_tab_json_keeps_the_last_committed_change(tmp_path, monkeypatch):
    ws = _ws()
    ws.open(_stl(tmp_path, "a.stl", size=10.0))
    svc = ws.active_service()
    svc.set_size(30.0)
    _flush(ws)
    good = [st.id for st in svc._states]
    real = P.ParkStore.write_json

    def dies(self, name, doc, sync=False):
        if name == P.BUNDLE:
            with open(os.path.join(self.root, name + ".tmp"), "w") as fh:
                fh.write('{"schema": 2, "sta')                     # cut off mid-write
            raise OSError("the process stopped here")
        return real(self, name, doc, sync)

    with monkeypatch.context() as m:
        m.setattr(P.ParkStore, "write_json", dies)
        svc.set_size(50.0)
        assert svc.store.flush(timeout=30) is False
    _crash(ws)
    back = _ws()
    try:
        assert back.restore_previous()["restored"] == 1
        got = _restored_current(back)
        assert [st.id for st in got._states] == good
        assert max(np.asarray(got.mesh.extents)) == pytest.approx(30.0)
    finally:
        back.close()


def test_a_crash_before_workspace_json_still_brings_the_new_tab_back(tmp_path, monkeypatch):
    a, b = _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)
    ws = _ws()
    ws.open(a)
    ws.active_service().set_size(30.0)
    _flush(ws)
    with monkeypatch.context() as m:
        m.setattr(SS.SessionRun, "write", lambda self, *a, **k: (_ for _ in ()).throw(OSError("stopped")))
        ws.open(b)                                       # its model is saved; the list is not
        ws.active_service().set_size(40.0)
        _flush(ws)
    assert [t["name"] for t in SS.read_run(ws.run.dir)["tabs"]] == ["a.stl"]
    _crash(ws)
    back = _ws()
    try:
        out = back.restore_previous()
        assert out["names"] == ["a.stl", "b.stl"]
        b_svc = back.tabs[back.order[1]].svc
        b_svc.unpark()
        assert max(np.asarray(b_svc.mesh.extents)) == pytest.approx(40.0)
    finally:
        back.close()


def test_a_tab_whose_first_save_never_finished_is_named_and_the_others_come_back(tmp_path, monkeypatch):
    a, b = _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)
    ws = _ws()
    ws.open(a)
    ws.active_service().set_size(30.0)
    _flush(ws)
    with monkeypatch.context() as m:
        m.setattr(P.ParkStore, "write_json",
                            lambda self, name, doc, sync=False: (_ for _ in ()).throw(OSError("stopped")))
        ws.open(b)
        ws.active_service().store.flush(timeout=30)
    _crash(ws)
    back = _ws()
    try:
        out = back.restore_previous()
        assert out["names"] == ["a.stl"]
        [gone] = out["skipped"]
        assert gone["name"] == "b.stl"
        assert b in gone["why"], "says which file to open again"
    finally:
        back.close()


def test_a_tab_stopped_before_any_of_it_was_written_is_named_and_its_empty_folder_goes(tmp_path, monkeypatch):
    a, b = _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)
    ws = _ws()
    ws.open(a)
    ws.active_service().set_size(30.0)
    _flush(ws)
    with monkeypatch.context() as m:
        m.setattr(P.ParkStore, "write", lambda self, obj, name, sync=False: (_ for _ in ()).throw(OSError("stopped")))
        ws.open(b)
        ws.active_service().store.flush(timeout=30)
    folder_b = ws.active_service().store.dir
    assert not [n for n in os.listdir(folder_b) if not n.endswith(".tmp")]
    _crash(ws)
    back = _ws()
    try:
        out = back.restore_previous()
        assert out["names"] == ["a.stl"]
        [gone] = out["skipped"]
        assert gone["name"] == "b.stl" and "not been saved yet" in gone["why"] and b in gone["why"]
        assert not os.path.exists(folder_b), "nothing in it was worth keeping"
    finally:
        back.close()


def test_a_restore_that_stopped_half_way_loses_nothing_on_the_next_quit(tmp_path, monkeypatch):
    a, b = _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)
    ws = _ws()
    ws.open(a)
    ws.active_service().set_size(30.0)
    ws.open(b)
    ws.close(keep_recovery=True, reason="quit")
    back = _ws()
    real = Workspace._restore_tab
    calls = {"n": 0}

    def once(self, entry, out):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("something unexpected")
        return real(self, entry, out)

    with monkeypatch.context() as m:
        m.setattr(Workspace, "_restore_tab", once)
        with pytest.raises(RuntimeError):
            back.restore_previous()
    assert len(back.order) == 1
    back.close_tab()                                  # the person closes the one that came back
    back.close(keep_recovery=True, reason="quit")
    again = _ws()
    try:
        out = again.restore_previous()
        assert out["names"] == ["b.stl"], "the tab never brought back is still there"
    finally:
        again.close()


# ====================================================================== damaged
@pytest.mark.parametrize("damage", ["missing", "cut short", "no tab.json"])
def test_a_damaged_tab_is_left_out_with_its_file_named_and_the_others_come_back(tmp_path, damage):
    paths = [_stl(tmp_path, f"{n}.stl", size=s) for n, s in (("a", 10.0), ("b", 20.0), ("c", 30.0))]
    ws = _ws()
    for p in paths:
        ws.open(p)
        ws.active_service().set_size(44.0)
    ws.close(keep_recovery=True, reason="quit")
    folder = os.path.join(ws.run.dir, SS.read_run(ws.run.dir)["tabs"][1]["folder"])
    victim = sorted((n for n in os.listdir(folder) if n.endswith(".npy")),
                    key=lambda n: -os.path.getsize(os.path.join(folder, n)))[0]
    if damage == "missing":
        os.remove(os.path.join(folder, victim))
    elif damage == "cut short":
        with open(os.path.join(folder, victim), "r+b") as fh:
            fh.truncate(200)
    else:
        os.remove(os.path.join(folder, P.BUNDLE))
    back = _ws()
    try:
        out = back.restore_previous()
        assert out["names"] == ["a.stl", "c.stl"]
        assert len(out["skipped"]) == 1 and out["skipped"][0]["name"] == "b.stl"
        why = out["skipped"][0]["why"]
        if damage != "no tab.json":
            assert victim[:-4] in why, "the message names the file"
        assert os.path.isdir(folder), "its files are kept"
        assert os.path.basename(folder) in [d["folder"] for d in SS.read_run(back.run.dir)["damaged"]]
    finally:
        back.close(keep_recovery=True, reason="quit")
    again = _ws()
    try:
        out = again.restore_previous()
        assert out["names"] == ["a.stl", "c.stl"] and out["skipped"] == [], "a damaged tab is not tried every time"
    finally:
        again.close()


# ====================================================================== version 1 (2.2.0)
def _v1_session(name, mesh, operation="repair", closed=False, reason=None, source="C:/models/old.stl"):
    folder = os.path.join(SS.sessions_root(), name)
    os.makedirs(folder)
    entry = {"id": 3, "operation": operation, "time": "10:00:00", "faces": len(mesh.faces),
             "vertices": len(mesh.vertices), "summary": {"verdict": "Printable", "score": 90},
             "file": "state_0003.npz"}
    with open(os.path.join(folder, "state_0003.npz"), "wb") as fh:
        np.savez_compressed(fh, vertices=np.asarray(mesh.vertices), faces=np.asarray(mesh.faces, np.int64))
    journal = {"session": name, "source_file": source, "states": [entry], "closed": closed}
    if reason:
        journal["reason"] = reason
    with open(os.path.join(folder, "journal.json"), "w", encoding="utf-8") as fh:
        json.dump(journal, fh)
    return folder


def test_a_session_left_by_2_2_0_is_still_offered_and_restored():
    from app import AppApi
    box = trimesh.creation.box(extents=[12, 12, 12])
    folder = _v1_session(f"20261201-101010-{DEAD_PID}", box, reason="update")
    old = time.time() - 30 * 24 * 3600
    os.utime(folder, (old, old))
    api = AppApi(workspace=_ws())
    try:
        assert api.ws.restore_previous()["restored"] == 0, "v1 is not restored silently"
        assert os.path.isdir(folder), "nor tidied away"
        offered = api.recoverable_sessions()["sessions"]
        assert [s["session"] for s in offered] == [os.path.basename(folder)]
        assert offered[0]["reason"] == "update" and offered[0]["source_file"] == "C:/models/old.stl"
        res = api.recover_session(offered[0]["session"], "new_tab")
        assert res["success"] and res["stats"]["face_count"] == 12 and res["operation"] == "recover"
        assert not os.path.exists(folder), "a recovered session is consumed"
    finally:
        api.ws.close()


def test_restored_and_recovered_tabs_come_over_the_binary_preview_transport(tmp_path, textured):
    """Phase 7: what the window draws first after a restart goes by the loopback server too."""
    import test_preview_transport as PT

    from app import AppApi
    ws = _ws()
    ws.open(textured)
    ws.active_service().set_size(30.0)
    ws.open(_stl(tmp_path, "b.stl", size=20.0))
    ws.switch(ws.order[0])
    ws.close(keep_recovery=True, reason="quit")
    box = trimesh.creation.box(extents=[12, 12, 12])
    _v1_session(f"20261201-101010-{DEAD_PID}", box, reason="update")
    api = AppApi(workspace=_ws())
    try:
        out = api.ws.restore_previous()             # main(), before the window
        assert out["restored"] == 2
        assert api.preview_transport(True, PT.ORIGIN)["binary"]
        listed = api.tabs_list()
        res = api.tab_switch(listed["active"])      # tabs.js greet() -> fetchTab()
        assert res["success"] and "preview_url" in res and "preview" not in res
        status, _, body = PT._get(res["preview_url"])
        assert status == 200
        shown = PT._decode(body, res["preview_layout"])
        assert shown["face_count"] == len(api.ws.active_service().mesh.faces), "the whole small model"
        session = api.recoverable_sessions()["sessions"][0]["session"]
        back = api.recover_session(session, "new_tab")
        assert back["success"] and "preview_url" in back and "preview" not in back
        assert PT._get(back["preview_url"])[0] == 200
    finally:
        api._stop_preview()
        api.ws.close()


def test_v1_folders_that_hold_nothing_are_tidied_but_never_one_with_a_snapshot():
    box = trimesh.creation.box()
    keep = _v1_session(f"20261201-101010-{DEAD_PID}", box)
    done = _v1_session(f"20261201-101011-{DEAD_PID}", box, closed=True)
    empty = os.path.join(SS.sessions_root(), f"20261201-101012-{DEAD_PID}")
    os.makedirs(empty)
    young = os.path.join(SS.sessions_root(), f"20261207-101013-{DEAD_PID}")
    os.makedirs(young)
    old = time.time() - 3 * 24 * 3600
    for f in (keep, done, empty):
        os.utime(f, (old, old))
    removed = SS.tidy()
    assert sorted(removed) == sorted([os.path.basename(done), os.path.basename(empty)])
    assert os.path.isdir(keep) and os.path.isdir(young)


# ====================================================================== updating
def test_closing_to_update_and_starting_again_brings_back_every_tab_with_undo(tmp_path):
    from app import AppApi
    a, b = _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)
    api = AppApi(workspace=_ws())
    api.load_model_file(a, target="new")
    api.set_size(30.0)
    api.set_size(31.0)
    api.load_model_file(b, target="new")
    api.set_size(40.0)
    # What on_closing does when the updater closed the window (app.py main).
    api._closing_for_update = True
    api.ws.close(keep_recovery=True, reason="update" if api._closing_for_update else "quit")
    again = AppApi(workspace=_ws())
    try:
        out = again.ws.restore_previous()
        assert out["reason"] == "update" and out["names"] == ["a.stl", "b.stl"]
        listed = again.tabs_list()["tabs"]
        assert [t["state_id"] for t in listed] == [3, 2] and listed[1]["active"]
        first = again.tab_switch(listed[0]["id"])
        assert first["success"] and first["can_undo"]
        assert again.undo()["success"] and again.undo()["success"]
        assert not again.undo()["success"], "the whole history, no more"
    finally:
        again.ws.close()


def test_a_service_on_its_own_closing_to_update_comes_back_in_a_window(tmp_path):
    svc = MeshService(log=lambda m, level="info": None, autosave=True)
    svc.load(_stl(tmp_path, "solo.stl"))
    svc.set_size(25.0)
    svc.close(keep_recovery=True)
    runs = SS.restorable_runs()
    assert len(runs) == 1 and runs[0]["reason"] == "update"
    ws = _ws()
    try:
        out = ws.restore_previous()
        assert out["names"] == ["solo.stl"]
        assert ws.tabs[ws.active].svc.unpark()["can_undo"]
    finally:
        ws.close()


def test_the_update_question_says_the_models_come_back_whole():
    from engine import updater as U
    one = U.closing_words("9.9.9", True)
    many = U.closing_words("9.9.9", 3)
    for text in (one, many):
        assert "undo history" in text and "colours" in text
        assert "recovery copy" not in text and "export" not in text.lower()
    assert "3 open models" in many and "tabs" in many


# ====================================================================== tidying
def _fake_run(name, state, pid, created=None, tabs=0, saved=None):
    folder = os.path.join(SS.sessions_root(), name)
    os.makedirs(folder)
    entries = []
    for i in range(1, tabs + 1):
        os.makedirs(os.path.join(folder, f"tab-{i}"))
        with open(os.path.join(folder, f"tab-{i}", P.BUNDLE), "w") as fh:
            json.dump({"schema": P.SCHEMA}, fh)
        entries.append({"id": f"t{i}", "folder": f"tab-{i}", "name": f"m{i}.stl"})
    doc = {"schema": 1, "kind": SS.RUN_KIND, "pid": pid, "created": created, "state": state,
           "saved": time.time() if saved is None else saved, "tabs": entries, "active": None}
    with open(os.path.join(folder, SS.RUN_FILE), "w") as fh:
        json.dump(doc, fh)
    return folder


def test_tidying_never_deletes_ours_a_live_one_or_one_waiting_to_be_restored():
    import psutil
    parent = psutil.Process(os.getppid())
    ws = _ws()
    try:
        ws._session_run()
        ours = ws.run.dir
        live = _fake_run("20261207-090000-1", "open", parent.pid, parent.create_time(), tabs=1)
        waiting = _fake_run("20261207-090001-2", "restore", DEAD_PID, tabs=1)
        crashed = _fake_run("20261207-090002-3", "open", DEAD_PID, tabs=1)
        closed = _fake_run("20261207-090003-4", "closed", DEAD_PID, tabs=1)
        empty = _fake_run("20261207-090004-5", "restore", DEAD_PID, tabs=0)
        reused = _fake_run("20261207-090005-6", "open", os.getppid(), 12345.0, tabs=1)   # pid reused since
        stranger = os.path.join(SS.sessions_root(), "my own folder")
        os.makedirs(stranger)
        removed = SS.tidy(exclude={ws.run.name})
        assert sorted(removed) == sorted(os.path.basename(p) for p in (closed, empty))
        for kept in (ours, live, waiting, crashed, reused, stranger):
            assert os.path.isdir(kept)
        statuses = {r["session"]: r["status"] for r in SS.find_runs()}
        assert statuses[os.path.basename(live)] == "live"
        assert statuses[os.path.basename(reused)] == "crash", "a pid given to another program is not its owner"
        assert statuses[ws.run.name] == "ours"
        assert os.path.basename(live) not in {r["session"] for r in SS.restorable_runs()}
    finally:
        ws.close()


def test_discarding_takes_only_a_session_folder():
    root = SS.sessions_root()
    run = _fake_run("20261207-090000-7", "restore", DEAD_PID, tabs=1)
    for name in ("", ".", "..", "/", "\\", "..\\..", "my own folder", os.path.dirname(root)):
        SessionStore.discard(name)
    assert os.path.isdir(run) and os.path.isdir(root)
    SessionStore.discard(os.path.basename(run))
    assert not os.path.exists(run)


def test_a_window_already_running_is_never_taken_over(tmp_path):
    first = _ws()
    try:
        first.open(_stl(tmp_path, "a.stl"))
        _flush(first)
        second = _ws()
        try:
            assert second.restore_previous()["restored"] == 0
            assert first.run.name not in {r["session"] for r in SS.restorable_runs()}
        finally:
            second.close()
        assert os.path.isfile(os.path.join(first.tabs["t1"].svc.store.dir, P.BUNDLE))
    finally:
        first.close()


def _crashed_run(tmp_path, name="a.stl", size=10.0) -> str:
    ws = _ws()
    ws.open(_stl(tmp_path, name, size=size))
    ws.active_service().set_size(size * 2)
    _flush(ws)
    _crash(ws)
    return ws.run.name


def test_two_windows_starting_together_bring_a_run_back_once(tmp_path, monkeypatch):
    """Both saw the same run waiting at the same instant; only one may take it."""
    _crashed_run(tmp_path)
    seen = SS.restorable_runs()
    assert len(seen) == 1
    first, second = _ws(), _ws()
    try:
        assert first.restore_previous()["restored"] == 1
        # The second window looked before the first wrote anything.
        monkeypatch.setattr(SS, "restorable_runs", lambda exclude=(): [dict(r) for r in seen])
        out = second.restore_previous()
        assert out["restored"] == 0 and second.run.name != first.run.name
        assert os.path.isfile(os.path.join(first.tabs[first.order[0]].svc.store.dir, P.BUNDLE))
    finally:
        second.close()
        first.close()


def test_a_run_is_claimed_by_one_holder_until_it_lets_go(tmp_path):
    _crashed_run(tmp_path)
    info = SS.restorable_runs()[0]
    # Another window got the claim a moment ago and has not written yet: the run
    # still reads as waiting, and is still not taken.
    other = SS.RunClaim(info["dir"])
    assert other.acquire() is True
    assert SS.describe_run(info["dir"])["status"] == "crash"
    assert SS.take_over(info) is None
    other.release()
    a = SS.take_over(info)
    assert a is not None and a.claim.held
    assert SS.take_over(info) is None, "the same run is never taken twice"
    assert SS.claimed_elsewhere(info["dir"])
    SessionStore.discard(info["session"])
    assert os.path.isdir(info["dir"]), "a claimed run is never discarded"
    assert info["session"] not in SS.tidy()
    # Ending normally lets go at once: the next window (an update's) may take it.
    a.write(a.last.get("tabs") or [], None, "restore", "update")
    assert not a.claim.held and not SS.claimed_elsewhere(info["dir"])
    again = SS.take_over(SS.restorable_runs()[0])
    assert again is not None
    again.claim.release()


def test_a_claim_held_by_another_process_blocks_it_and_goes_when_that_process_dies(tmp_path):
    import subprocess
    import sys
    _crashed_run(tmp_path)
    info = SS.restorable_runs()[0]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from engine.session_store import RunClaim; "
            "c = RunClaim(sys.argv[2]); print(c.acquire(), flush=True); sys.stdin.read()")
    holder = subprocess.Popen([sys.executable, "-c", code, root, info["dir"]],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "True"
        assert SS.claimed_elsewhere(info["dir"])
        assert SS.take_over(info) is None
        # No release, no tidy: the process just ends. (A venv's python.exe is a launcher
        # whose child is the real interpreter, so the whole tree goes, as in a crash.)
        import psutil
        tree = psutil.Process(holder.pid)
        procs = tree.children(recursive=True) + [tree]
        for p in procs:
            p.kill()
        psutil.wait_procs(procs, timeout=10)
        holder.wait(10)
        deadline = time.monotonic() + 5            # the system may take a moment to let go
        while SS.claimed_elsewhere(info["dir"]) and time.monotonic() < deadline:
            time.sleep(0.05)
        taken = SS.take_over(info)
        assert taken is not None, "a dead window's claim never blocks the next start"
        taken.claim.release()
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(10)


def test_an_older_run_another_window_is_taking_is_left_to_it(tmp_path):
    older = _crashed_run(tmp_path, "old.stl", size=12.0)
    time.sleep(0.05)
    newer = _crashed_run(tmp_path, "new.stl", size=14.0)
    other = SS.RunClaim(os.path.join(SS.sessions_root(), older))
    assert other.acquire() is True                 # another window is bringing it back
    back = _ws()
    try:
        out = back.restore_previous()
        assert out["names"] == ["new.stl"] and back.run.name == newer
        old_dir = os.path.join(SS.sessions_root(), older)
        assert any(SS._has_bundle(os.path.join(old_dir, t)) for t in SS.tab_folders(old_dir)), \
            "its tabs stay where they are"
    finally:
        back.close()
        other.release()


# ====================================================================== the assistant
def test_the_assistants_workspace_never_restores_anything(tmp_path):
    import mcp_server
    a = _stl(tmp_path, "a.stl")
    ws = _ws()
    ws.open(a)
    ws.close(keep_recovery=True, reason="quit")
    before = SS.read_run(ws.run.dir)
    assistant = mcp_server.make_workspace()
    try:
        assert assistant.autosave is False and assistant.run is None
        assert assistant.restore_previous()["restored"] == 0
        assert assistant.list() == []
        assistant.open_model(a) if hasattr(assistant, "open_model") else assistant.open(a)
        assert assistant.active_service().store is None
    finally:
        assistant.close()
    after = SS.read_run(ws.run.dir)
    assert after["state"] == "restore" and after["pid"] == before["pid"], "left for the window"
