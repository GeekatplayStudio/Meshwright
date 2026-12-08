import time

import trimesh

from engine.service import MeshService
from engine.session_store import SessionStore


def test_autosave_and_recovery_roundtrip(tmp_path, monkeypatch):
    """Version 2: the tab's folder holds its park bundle; a crash brings it back in a new window."""
    import json
    import os

    from engine import session_store as SS
    from engine.workspace import Workspace
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    svc = MeshService(autosave=True)
    p = str(tmp_path / "c.stl")
    cube = trimesh.creation.box(extents=[20, 20, 20])
    broken = trimesh.Trimesh(cube.vertices, cube.faces[:-2], process=False)
    broken.export(p)
    svc.load(p)
    svc.repair()
    assert svc.store.flush(timeout=30)
    doc = json.load(open(os.path.join(svc.store.dir, "tab.json"), encoding="utf-8"))
    assert [st["operation"] for st in doc["states"]] == ["load", "repair"]
    assert SessionStore.find_recoverable() == [], "version 2 folders are not offered as 2.2.0 snapshots"
    # A crash: the process that wrote it is gone, nothing was closed.
    run = svc.store.run
    info = SS.read_run(run.dir)
    info.update(pid=4_000_000_003, created=1.0)
    run.claim.release()                            # the system lets go of a dead process's locks
    SS._write_json(os.path.join(run.dir, SS.RUN_FILE), info)
    svc.store.closed = True
    SS.AUTOSAVER.cancel(svc.store)

    ws = Workspace(autosave=True, background=False)
    try:
        out = ws.restore_previous()
        assert out["reason"] == "crash" and out["restored"] == 1
        back = ws.active_service()
        back.unpark()
        assert back.current.operation == "repair"
        assert back.current.analysis["stats"]["is_watertight"]
        assert back.file_path == p
    finally:
        ws.close()
    assert SS.find_runs() == []


def test_clean_close_leaves_nothing(tmp_path, monkeypatch):
    from engine import session_store as SS
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    svc = MeshService(autosave=True)
    p = str(tmp_path / "c.stl")
    trimesh.creation.box().export(p)
    svc.load(p)
    svc.close()
    assert SessionStore.find_recoverable() == []
    assert SS.find_runs() == []


def test_snapshot_writes_are_non_blocking(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    svc = MeshService(autosave=True)
    p = str(tmp_path / "big.stl")
    trimesh.creation.icosphere(subdivisions=6).export(p)   # ~80k faces
    svc.load(p)
    t = time.perf_counter()
    svc.fix_slivers()
    elapsed = time.perf_counter() - t
    svc.store.flush()
    assert elapsed < 2.0
    svc.close()


def test_the_test_run_is_sandboxed_away_from_the_real_profile():
    """
    conftest.py points LOCALAPPDATA at a temporary folder. If this fails, running the tests is
    writing crash-recovery stubs into someone's real profile again.
    """
    import os
    import tempfile

    from engine.session_store import sessions_root
    root = os.path.realpath(sessions_root())
    assert root.startswith(os.path.realpath(tempfile.gettempdir())), root
    assert "meshwright-tests-" in root, root
