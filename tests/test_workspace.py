"""
Phase 2 of model tabs: several models open at once in a Workspace, one MeshService
each, with a memory budget that parks the ones not on screen, and one heavy
operation at a time across all of them (docs/design/MODEL_TABS.md §4.1, §4.4, §4.7).

The window still shows one model, so the first rule is that a workspace used the way
the window uses it (open with target="replace", close the model) behaves exactly as
the single service did. The rest pins what Phase 3 will build on: where an open goes
(§7), that a parked tab comes back exactly, that busy and pinned tabs are left alone,
that heavy operations queue instead of running side by side, and that every result
and event says which tab it is about.
"""
import os
import threading
import time

import numpy as np
import pytest
import trimesh

import test_memory_diet as MD
import test_park as TP
from engine import service as S
from engine.service import MeshService, ServiceError
from engine.session_store import SessionStore
from engine.validation import ValidationError
from engine.workspace import GIB, HeavyGate, MemoryPolicy, Workspace

textured = MD.textured
coloured = MD.coloured

ROOMY = dict(total=96 * GIB, available=80 * GIB)


def _ws(policy=None, background=False, **kw) -> Workspace:
    ws = Workspace(log=kw.pop("log", None), progress=kw.pop("progress", None), autosave=kw.pop("autosave", False),
                   policy=policy or MemoryPolicy(**ROOMY), background=background, **kw)
    return ws


def _stl(tmp_path, name, size=10.0, pieces=1) -> str:
    parts = []
    for i in range(pieces):
        box = trimesh.creation.box(extents=[size, size, size])
        box.apply_translation([i * size * 3, 0, 0])
        parts.append(box)
    path = str(tmp_path / name)
    trimesh.util.concatenate(parts).export(path)
    return path


def _edit(ws):
    """Change the model on screen, so it is no longer 'as opened'."""
    svc = ws.active_service()
    res = svc.set_size(float(np.asarray(svc.mesh.extents).max()) * 2)
    assert res["success"]


@pytest.fixture
def two(tmp_path):
    return _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)


# ====================================================================== nothing open
def test_with_no_model_open_the_empty_service_answers_as_it_always_did():
    ws = _ws()
    try:
        assert ws.list() == [] and ws.active_id is None
        with pytest.raises(ServiceError, match="No model loaded."):
            ws.active_service().repair()
        assert ws.footprint() is None
        assert ws.close_tab() == {"success": True, "cleared": False, "closed_file": None}
    finally:
        ws.close()


# ====================================================================== open / switch / close / reorder
def test_tabs_open_switch_reorder_and_close(two):
    a, b = two
    ws = _ws()
    try:
        first = ws.open(a)
        assert first["success"] and first["tab_id"] == "t1"
        _edit(ws)
        second = ws.open(b)
        assert second["tab_id"] == "t2" and ws.active_id == "t2"
        assert [t["id"] for t in ws.list()] == ["t1", "t2"]
        assert [t["name"] for t in ws.list()] == ["a.stl", "b.stl"]
        assert [t["modified"] for t in ws.list()] == [True, False]

        back = ws.switch("t1")
        assert back["tab_id"] == "t1" and back["switched_from"] == "t2"
        assert back["state_id"] == ws.active_service().current.id
        assert back["stats"]["dimensions_mm"] == [20.0, 20.0, 20.0]
        assert ws.active_service().file_path.endswith("a.stl")

        assert ws.reorder(["t2", "t1"]) == ["t2", "t1"]
        with pytest.raises(ServiceError):
            ws.reorder(["t1"])
        with pytest.raises(ServiceError):
            ws.switch("t9")

        t2_service = ws.tabs["t2"].svc
        closed = ws.close_tab("t1")
        assert closed["closed_file"] == "a.stl" and closed["active"] == "t2"
        assert ws.active_id == "t2" and [t["id"] for t in ws.list()] == ["t2"]
        last = ws.close_tab()
        assert last == {"success": True, "cleared": True, "closed_file": "b.stl"}
        # The last tab's service stays as the empty one, cleared: today's close.
        assert ws.list() == [] and ws.active_service() is t2_service and not t2_service._states
    finally:
        ws.close()


def test_the_default_replace_target_is_todays_single_model(two):
    """What the window does until the tab strip: one service, its model replaced."""
    a, b = two
    svc = MeshService(log=lambda m, level="info": None, autosave=False)
    ws = _ws(service=svc)
    try:
        assert ws.active_service() is svc
        ws.open(a, target="replace")
        _edit(ws)
        res = ws.open(b, target="replace")
        assert res["success"] and len(ws.list()) == 1 and ws.active_service() is svc
        assert svc.file_path.endswith("b.stl") and len(svc._states) == 1 and not svc.history[1:]
        ws.open_demo(target="replace")
        assert len(ws.list()) == 1 and ws.list()[0]["name"] == "demo"
    finally:
        ws.close()


def test_new_target_focuses_an_open_file_reuses_an_untouched_tab_otherwise_opens_a_tab(two):
    """§7: no duplicates; a tab still as opened is replaced; anything else gets a new tab."""
    a, b = two
    ws = _ws()
    try:
        ws.open(a)
        again = ws.open(a)
        assert again["focused_existing"] and again["tab_id"] == "t1" and len(ws.list()) == 1
        # t1 is still exactly as opened, so b goes into it.
        ws.open(b)
        assert len(ws.list()) == 1 and ws.active_service().file_path.endswith("b.stl")
        _edit(ws)
        ws.open(a)
        assert [t["id"] for t in ws.list()] == ["t1", "t2"] and ws.active_id == "t2"
        # b is open (and edited) in t1: opening it again switches there, nothing reloads.
        steps = len(ws.tabs["t1"].svc._states)
        focus = ws.open(b)
        assert focus["focused_existing"] and ws.active_id == "t1"
        assert len(ws.tabs["t1"].svc._states) == steps and len(ws.list()) == 2
        # The same file with a different choice of objects is a different model.
        from engine.workspace import _same_file
        assert ws._find_open(_same_file(b), ["Cube"]) is None
        assert ws._find_open(_same_file(b), None).id == "t1"
    finally:
        ws.close()


def test_a_file_that_cannot_be_opened_leaves_no_tab_behind(tmp_path, two):
    a, _ = two
    ws = _ws()
    try:
        with pytest.raises(ValidationError):
            ws.open(str(tmp_path / "missing.stl"))
        assert ws.list() == [] and ws.active_id is None
        with pytest.raises(ServiceError):
            ws.active_service().repair()
        first = ws.open(a)["tab_id"]
        _edit(ws)
        broken = tmp_path / "broken.glb"
        broken.write_bytes(b"glTF but nothing a reader can use")
        with pytest.raises(Exception, match="could not read broken.glb"):
            ws.open(str(broken))
        assert [t["id"] for t in ws.list()] == [first] and ws.active_id == first
        assert ws.active_service().file_path.endswith("a.stl")
    finally:
        ws.close()


# ====================================================================== memory
@pytest.mark.parametrize("gib, budget, hot", [(8, 1.35, 2), (16, 2.95, 3), (32, 6.15, 5), (96, 12.0, 5)])
def test_the_budget_table_is_the_designs(gib, budget, hot):
    p = MemoryPolicy(total=gib * GIB, available=gib * GIB)
    assert p.hot_budget(gib * GIB) == pytest.approx(budget * GIB, rel=1e-6)
    assert p.max_hot(gib * GIB) == hot
    # Low memory: under max(1 GB, 12 % of total).
    assert p.is_low(gib * GIB, int(max(GIB, 0.12 * gib * GIB)) - 1)
    assert not p.is_low(gib * GIB, int(max(GIB, 0.12 * gib * GIB)) + 1)
    assert MemoryPolicy(total=4 * GIB).hot_budget(4 * GIB) == MemoryPolicy.MIN_BUDGET


def test_switching_away_trims_and_keeps_the_display_copy(two):
    a, b = two
    ws = _ws()
    try:
        ws.open(a)
        _edit(ws)
        svc = ws.active_service()
        svc._centre_cache = ("x", "y")
        ws.open(b)
        assert ws.tabs["t1"].status == "hot"
        assert svc._centre_cache is None
        assert svc.current.peek("mesh")._cache.cache == {}
        assert svc._preview_cache.get("base") is not None
    finally:
        ws.close()


def test_least_recently_used_tabs_are_parked_beyond_the_tab_limit(tmp_path):
    ws = _ws(MemoryPolicy(max_hot=2, **ROOMY))
    try:
        for name in "abc":
            ws.open(_stl(tmp_path, f"{name}.stl"))
            _edit(ws)
        status = {t["id"]: t["status"] for t in ws.list()}
        assert status == {"t1": "parked", "t2": "hot", "t3": "hot"}
        back = ws.switch("t1")
        assert back["success"] and ws.tabs["t1"].status == "hot"
        # t2 is now the one least recently used.
        assert {t["id"]: t["status"] for t in ws.list()} == {"t1": "hot", "t2": "parked", "t3": "hot"}
    finally:
        ws.close()


@pytest.mark.parametrize("model", ["textured", "coloured"])
def test_a_tab_parked_for_the_budget_comes_back_exactly_with_its_undo(model, request, monkeypatch, tmp_path):
    monkeypatch.setattr(S, "deviation", MD._steady_deviation)
    path = request.getfixturevalue(model)
    ws = _ws(MemoryPolicy(hot_budget=1, **ROOMY), background=True)
    try:
        ws.open(path)
        svc = ws.active_service()
        svc.remember_saves = False
        svc.spill_from_faces = 0
        TP._history_with_redo(svc, path)          # loads again into the same tab
        before = TP.everything(svc)
        shown = MD._result(svc._result(svc.current))
        ws.open(_stl(tmp_path, "other.stl"))
        assert ws.settle()
        assert ws.tabs["t1"].status == "parked" and svc._parked and svc.resident_bytes() == 0
        res = ws.switch("t1")
        assert res["tab_id"] == "t1" and res.pop("restored_in") >= 0
        for key in ("tab_id", "switched_from"):
            res.pop(key)
        assert MD._result(res) == shown
        assert TP.everything(svc) == before
        state = svc.current.id
        assert svc.undo()["state_id"] < state
        assert svc.redo()["state_id"] == state
        assert svc.redo()["success"]
    finally:
        ws.close()


def test_pinned_and_busy_tabs_are_never_parked_and_low_memory_parks_the_rest(tmp_path):
    ws = _ws(MemoryPolicy(hot_budget=1, **ROOMY))
    try:
        for name in "abcd":
            ws.open(_stl(tmp_path, f"{name}.stl"))
            _edit(ws)
        for tid in ("t1", "t2", "t3"):
            ws.switch(tid)                        # brings each back; the budget parks the others again
        ws.switch("t4")
        for tid in ("t1", "t2", "t3"):
            ws.tabs[tid].svc.unpark()             # all in memory, behind the policy's back
        ws.tabs["t1"].svc._pack = object()        # a model pack in progress
        held, release = threading.Event(), threading.Event()

        def hold():
            with ws.tabs["t2"].svc.lock:          # an operation running on t2
                held.set()
                release.wait(10)
        worker = threading.Thread(target=hold)
        worker.start()
        held.wait(5)
        try:
            ws.enforce_budget("test")
            assert {t["id"]: t["status"] for t in ws.list()} == {"t1": "hot", "t2": "hot", "t3": "parked",
                                                                 "t4": "hot"}
            assert ws.tabs["t1"].pinned and ws.tabs["t2"].pinned and ws.tabs["t2"].busy
        finally:
            release.set()
            worker.join()
        ws.tabs["t1"].svc._pack = None
        ws.memory_signal(total=8 * GIB, available=GIB // 2)
        # Low memory: every inactive tab that may be parked is; never the one on screen.
        assert {t["id"]: t["status"] for t in ws.list()} == {"t1": "parked", "t2": "parked", "t3": "parked",
                                                             "t4": "hot"}
    finally:
        ws.close()


def test_batch_start_parks_every_inactive_tab_and_a_big_one_on_screen(tmp_path, monkeypatch):
    ws = _ws()
    monkeypatch.setattr(type(ws.batch), "start", lambda self, folder, subfolders, options: {"success": True})
    try:
        ws.open(_stl(tmp_path, "a.stl"))
        _edit(ws)
        ws.open(_stl(tmp_path, "b.stl"))
        assert ws.batch_start(str(tmp_path))["success"]
        assert {t["id"]: t["status"] for t in ws.list()} == {"t1": "parked", "t2": "hot"}
        ws.policy.BATCH_ACTIVE_FACES = 0          # the one on screen counts as big now
        ws.batch_start(str(tmp_path))
        assert ws.tabs["t2"].status == "parked"
        # It comes back the moment anything needs it.
        assert ws.active_service().analyze()["success"] and ws.tabs["t2"].status == "hot"
    finally:
        ws.close()


# ====================================================================== one heavy operation at a time
def test_heavy_operations_queue_across_tabs_and_nested_ones_pass(two):
    a, b = two
    events = []
    ws = _ws(progress=lambda **ev: events.append(ev))
    try:
        ws.open(a)
        _edit(ws)
        ws.open(b)
        order, inside = [], threading.Event()
        go = threading.Event()

        def first():
            with ws.heavy_op("repair", "t1"):
                with ws.heavy_op("repair", "t1"):     # e.g. Fix ring repairing first
                    order.append("t1 start")
                    inside.set()
                    go.wait(10)
                    order.append("t1 end")

        def second():
            with ws.heavy_op("simplify", "t2"):
                order.append("t2 start")
        t1 = threading.Thread(target=first)
        t1.start()
        inside.wait(5)
        t2 = threading.Thread(target=second)
        t2.start()
        deadline = time.monotonic() + 5
        while not any(e.get("state") == "queued" for e in events) and time.monotonic() < deadline:
            time.sleep(0.01)
        queued = [e for e in events if e.get("state") == "queued"]
        assert queued and queued[0]["tab_id"] == "t2" and queued[0]["operation"] == "simplify"
        assert queued[0]["waiting_for"]["tab_id"] == "t1" and "a.stl" in queued[0]["label"]
        assert ws.tabs["t2"].pinned                    # queued work pins its tab
        go.set()
        t1.join(5)
        t2.join(5)
        assert not t1.is_alive() and not t2.is_alive()
        assert order == ["t1 start", "t1 end", "t2 start"]
        assert not ws.heavy.busy and not ws.tabs["t2"].pinned
    finally:
        ws.close()


def test_the_gate_serves_waiters_in_order_and_survives_an_error():
    gate = HeavyGate()
    served = []
    release = threading.Event()

    def holder():
        with gate.hold("a"):
            release.wait(10)

    def waiter(name):
        with gate.hold(name):
            served.append(name)
    first = threading.Thread(target=holder)
    first.start()
    while not gate.busy:
        time.sleep(0.001)
    threads = []
    for name in ("b", "c", "d"):
        t = threading.Thread(target=waiter, args=(name,))
        t.start()
        while gate.queued < len(threads) + 1:
            time.sleep(0.001)
        threads.append(t)
    release.set()
    for t in [first] + threads:
        t.join(5)
    assert served == ["b", "c", "d"]
    with pytest.raises(RuntimeError):
        with gate.hold("boom"):
            raise RuntimeError("an operation failed")
    assert not gate.busy


def test_two_repairs_through_the_window_never_run_at_once(two, monkeypatch):
    from app import AppApi
    a, b = two
    events = []
    ws = _ws(progress=lambda **ev: events.append(ev))
    api = AppApi(workspace=ws)
    running, peak = [0], [0]
    lock = threading.Lock()
    real = S.repair_mesh

    def slow_repair(mesh, **kw):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        time.sleep(0.3)
        with lock:
            running[0] -= 1
        return real(mesh, **kw)
    monkeypatch.setattr(S, "repair_mesh", slow_repair)
    try:
        api.tab_open(a)
        _edit(ws)
        api.tab_open(b)
        results = {}

        def run(tab):
            # Each request is for the tab on screen when it was made; here each
            # thread works on its own service directly through the gate, as the
            # window will once a request names its tab.
            with ws.heavy_op("repair", tab):
                results[tab] = ws.tabs[tab].svc.repair()
        threads = [threading.Thread(target=run, args=(t,)) for t in ("t1", "t2")]
        threads.append(threading.Thread(target=lambda: results.setdefault("api", api.auto_fix_mesh())))
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert peak[0] == 1
        assert all(r["success"] for r in results.values())
        assert results["api"]["tab_id"] == "t2"
        assert any(e.get("state") == "queued" for e in events)
    finally:
        ws.close()


# ====================================================================== which tab
def test_results_progress_and_log_lines_name_their_tab(two):
    a, b = two
    events, lines = [], []
    ws = _ws(progress=lambda **ev: events.append(ev),
             log=lambda message, level="info", tab_id=None: lines.append((tab_id, message)))
    try:
        assert ws.open(a)["tab_id"] == "t1"
        assert {e["tab_id"] for e in events if e["operation"] == "load"} == {"t1"}
        assert any(tid == "t1" for tid, _ in lines)
        _edit(ws)
        ws.open(b)
        events.clear()
        # A tab not on screen says whose progress it is.
        ws.tabs["t1"].svc.repair()
        labels = [e["label"] for e in events if e.get("tab_id") == "t1" and e.get("label")]
        assert labels and all(label.startswith("a.stl: ") for label in labels)
    finally:
        ws.close()


def test_the_window_api_stamps_results_and_keeps_todays_single_model(two):
    from app import AppApi
    a, b = two
    svc = MeshService(log=lambda m, level="info": None, autosave=False)
    api = AppApi(svc)
    try:
        assert api.load_model_file(a)["tab_id"] == "t1"
        assert api.auto_fix_mesh()["tab_id"] == "t1"
        assert api.load_model_file(b)["success"]
        assert api.svc is svc and [t["id"] for t in api.tabs_list()["tabs"]] == ["t1"]
        # b is still as opened, so a new-tab open would reuse it (§7); change it first.
        assert api.set_size(55.0)["tab_id"] == "t1"
        opened = api.tab_open(a)
        assert opened["tab_id"] == "t2" and api.svc is not svc
        switched = api.tab_switch("t1")
        assert switched["tab_id"] == "t1" and "preview" in switched and api.svc is svc
        light = api.tab_switch("t1", [switched["state_id"], None])
        assert "preview" not in light and light["preview_omitted"]
        assert api.tab_switch("t1", [switched["state_id"], 0.5])["preview"]
        assert api.tab_reorder(["t2", "t1"])["order"] == ["t2", "t1"]
        assert api.tab_thumbnail("t2", "data:image/jpeg;base64,AAAA")["success"]
        assert api.tab_thumbnail("t2", "C:/not/a/picture")["success"] is False
        memory = api.workspace_memory()
        assert memory["success"] and {t["id"] for t in memory["tabs"]} == {"t1", "t2"}
        assert api._update_manager()._has_model()
        assert api.close_model()["active"] == "t2"
        assert api.tab_close("t2") == {"success": True, "cleared": True, "closed_file": "a.stl"}
        assert not api._update_manager()._has_model()
        assert api.analyze_current() == {"success": False, "error": "No model loaded."}
    finally:
        api.ws.close()


def test_a_tab_busy_with_an_operation_is_switched_to_without_waiting(two):
    a, b = two
    ws = _ws()
    try:
        ws.open(a)
        _edit(ws)
        ws.open(b)
        held, release = threading.Event(), threading.Event()

        def hold():
            with ws.tabs["t1"].svc.lock:
                held.set()
                release.wait(10)
        t = threading.Thread(target=hold)
        t.start()
        held.wait(5)
        try:
            started = time.monotonic()
            res = ws.switch("t1")
            assert time.monotonic() - started < 1.0
            assert res["busy"] and res["tab_id"] == "t1" and ws.active_id == "t1"
            with pytest.raises(ServiceError, match="still being worked on"):
                ws.close_tab("t1")
        finally:
            release.set()
            t.join()
    finally:
        ws.close()


# ====================================================================== closing the workspace
@pytest.mark.parametrize("keep", [True, False])
def test_closing_the_workspace_keeps_every_tab_for_recovery_only_when_asked(two, tmp_path, monkeypatch, keep):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    a, b = two
    ws = _ws(autosave=True)
    try:
        ws.open(a)
        _edit(ws)
        ws.open(b)
        folders = {t.svc.store.dir for t in ws.tabs.values()}
        assert len(folders) == 2, "each tab writes its own folder"
        run = ws.run.name
        assert run in ws.live_sessions()
    finally:
        ws.close(keep_recovery=keep, reason="quit")
    from engine import session_store as SS
    runs = SS.find_runs()
    if keep:
        assert [r["session"] for r in runs] == [run] and runs[0]["status"] == "restore"
        assert {e["folder"] for e in SS.tabs_to_restore(runs[0])} == folders
    else:
        assert runs == [] and not any(os.path.exists(f) for f in folders)
    for r in runs:
        SessionStore.discard(r["session"])


def test_the_window_does_not_offer_its_own_open_tabs_as_crashes(two, tmp_path, monkeypatch):
    from app import AppApi
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    a, b = two
    api = AppApi(workspace=_ws(autosave=True))
    try:
        api.load_model_file(a)
        api.ws.active_service().store.flush()
        from engine import session_store as SS
        assert [r["status"] for r in SS.find_runs()] == ["ours"], "the open model is on disk, as this window's"
        assert SS.restorable_runs() == [], "and never taken for a crash"
        assert SessionStore.find_recoverable() == []
        assert api.recoverable_sessions()["sessions"] == []
    finally:
        api.ws.close()


def test_the_resource_monitor_reading_tells_the_workspace_when_memory_is_low(tmp_path):
    """The low-memory signal rides on the monitor's own reading: no second poll."""
    import test_resources as TR
    from engine import resources as R
    readings = []
    m = R.ResourceMonitor(tree_factory=TR.FakeTree, gpu_factory=TR.FakeGpu,
                          on_reading=lambda **mem: readings.append(mem))
    m._tick(TR.FakeTree(), TR.FakeGpu(), 1.0)
    assert readings == [{"total": 16 * GIB, "available": 9 * GIB}]

    ws = _ws()
    try:
        ws.open(_stl(tmp_path, "a.stl"))
        _edit(ws)
        ws.open(_stl(tmp_path, "b.stl"))
        ws.memory_signal(total=16 * GIB, available=9 * GIB)        # plenty: nothing happens
        assert ws.tabs["t1"].status == "hot"
        ws.memory_signal(total=16 * GIB, available=GIB)            # under max(1 GB, 12 %)
        assert ws.tabs["t1"].status == "parked" and ws.tabs["t2"].status == "hot"
    finally:
        ws.close()
