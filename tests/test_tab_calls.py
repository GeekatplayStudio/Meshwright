"""
Phase 3 of model tabs: what the tab strip needs from the window's API
(docs/design/MODEL_TABS.md §4.5, §7).

- A call from the page is about the model that was on screen when it was made. A
  Repair that runs for a minute, or waits in the queue behind another model's, must
  still repair that model after the person has switched to another tab; the result
  says which tab it belongs to, so the window can keep it out of the wrong view.
- New (Ctrl+N, the strip's "+") always makes a tab of its own; Open and drop may
  reuse one that is still as opened. Neither opens the same file twice.
- After an update restart every kept model can come back, each in its own tab.
- The update question counts the open models.
"""
import threading
import time

import numpy as np
import pytest

from engine import service as S
from engine import updater as U
from engine.service import MeshService
from engine.session_store import SessionStore
from test_workspace import _edit, _stl, _ws


@pytest.fixture
def two(tmp_path):
    return _stl(tmp_path, "a.stl"), _stl(tmp_path, "b.stl", size=20.0)


def _api(ws=None):
    from app import AppApi
    return AppApi(workspace=ws or _ws())


def _faces(ws, tab_id):
    return len(ws.tabs[tab_id].svc.mesh.faces)


# ====================================================================== New makes a tab
def test_new_tab_target_never_reuses_an_untouched_tab_but_never_opens_a_file_twice(two):
    a, b = two
    api = _api()
    try:
        assert api.load_model_file(a, None, "new_tab")["tab_id"] == "t1"
        # t1 is exactly as opened: Open would put b into it, New gives b a tab of its own.
        res = api.load_model_file(b, None, "new_tab")
        assert res["success"] and res["tab_id"] == "t2"
        assert [t["id"] for t in api.tabs_list()["tabs"]] == ["t1", "t2"]
        again = api.load_model_file(a, None, "new_tab")
        assert again["focused_existing"] and again["tab_id"] == "t1" and len(api.tabs_list()["tabs"]) == 2
        demo = api.load_demo_model("new_tab")
        assert demo["tab_id"] == "t3" and api.tabs_list()["active"] == "t3"
        # Anything else is refused in words, not by opening somewhere unexpected.
        bad = api.load_model_file(b, None, "sideways")
        assert bad["success"] is False and "target" in bad["error"]
    finally:
        api.ws.close()


# ====================================================================== calls stay with their tab
def test_a_slow_operation_keeps_working_on_its_own_model_after_a_switch(two, monkeypatch):
    a, b = two
    api = _api()
    started, release = threading.Event(), threading.Event()
    real = S.repair_mesh

    def slow_repair(mesh, **kw):
        started.set()
        release.wait(10)
        return real(mesh, **kw)
    monkeypatch.setattr(S, "repair_mesh", slow_repair)
    try:
        api.tab_open(a)
        _edit(api.ws)
        api.tab_open(b)
        api.tab_switch("t1")
        before_b = api.ws.tabs["t2"].svc._states[-1].id
        out = {}
        worker = threading.Thread(target=lambda: out.setdefault("res", api.auto_fix_mesh()))
        worker.start()
        assert started.wait(10)
        # The person switches to b while a is being repaired.
        switched = api.tab_switch("t2")
        assert switched["tab_id"] == "t2" and api.ws.active_id == "t2"
        release.set()
        worker.join(30)
        res = out["res"]
        assert res["success"] and res["tab_id"] == "t1", "the result names the model it was about"
        assert api.ws.tabs["t1"].svc._states[-1].operation == "repair"
        assert api.ws.tabs["t2"].svc._states[-1].id == before_b, "the model on screen was not touched"
    finally:
        release.set()
        api.ws.close()


def test_an_operation_queued_behind_another_model_still_runs_on_its_own(two):
    a, b = two
    events = []
    api = _api(_ws(progress=lambda **ev: events.append(ev)))
    try:
        api.tab_open(a)
        _edit(api.ws)
        api.tab_open(b)                     # t2 on screen
        holding, release = threading.Event(), threading.Event()

        def other_model_busy():
            with api.ws.heavy_op("repair", "t2"):
                holding.set()
                release.wait(10)
        blocker = threading.Thread(target=other_model_busy)
        blocker.start()
        assert holding.wait(5)
        api.tab_switch("t1")
        before = api.ws.tabs["t1"].svc._states[-1].id
        out = {}
        worker = threading.Thread(target=lambda: out.setdefault("res", api.auto_fix_mesh()))
        worker.start()
        deadline = time.monotonic() + 5
        while not any(e.get("state") == "queued" for e in events) and time.monotonic() < deadline:
            time.sleep(0.02)
        queued = [e for e in events if e.get("state") == "queued"]
        assert queued and queued[-1]["tab_id"] == "t1", "the queued notice names the model it waits for"
        api.tab_switch("t2")                 # back to b before the gate opens
        release.set()
        worker.join(30)
        blocker.join(5)
        res = out["res"]
        assert res["success"] and res["tab_id"] == "t1"
        assert api.ws.tabs["t1"].svc._states[-1].id != before
        assert api.ws.tabs["t2"].svc._states[-1].operation != "repair"
    finally:
        release.set()
        api.ws.close()


def test_a_call_about_a_model_closed_meanwhile_says_so(two):
    a, b = two
    api = _api()
    try:
        api.tab_open(a)
        _edit(api.ws)
        api.tab_open(b)
        from app import _call
        # As if a call had begun on t1, and t1 was closed before it reached the model.
        _call.bound, _call.tab_id = True, "t1"
        try:
            api.ws.close_tab("t1")
            with pytest.raises(S.ServiceError, match="closed before this could finish"):
                api.svc
        finally:
            _call.bound, _call.tab_id = False, None
        assert api.svc is api.ws.tabs["t2"].svc, "outside a call, svc is the model on screen"
    finally:
        api.ws.close()


def test_nested_calls_keep_the_outer_calls_tab_and_the_binding_ends_with_it(two):
    a, b = two
    api = _api()
    try:
        opened = api.tab_open(a)             # tab_open calls load_model_file inside it
        assert opened["success"] and opened["tab_id"] == "t1"
        from app import _bound_tab
        assert _bound_tab() is None, "nothing stays bound once the call has returned"
        res = api.set_size(40.0)
        assert res["tab_id"] == "t1" and _bound_tab() is None
    finally:
        api.ws.close()


# ====================================================================== recovery into tabs
def test_every_model_kept_by_an_update_comes_back_in_a_tab_of_its_own(two, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    a, b = two
    first = _ws(autosave=True)
    try:
        first.open(a)
        _edit(first)
        first.open(b)
        _edit(first)
        sizes = {t.svc.file_path: float(np.asarray(t.svc.mesh.extents).max()) for t in first.tabs.values()}
        undo = {t.svc.file_path: [st.id for st in t.svc._states] for t in first.tabs.values()}
    finally:
        first.close(keep_recovery=True, reason="update")
    assert SessionStore.find_recoverable() == [], "not a 2.2.0 offer: the tabs come back by themselves"
    # The next start, as app.py's main() does it before the window opens.
    api = _api(_ws(autosave=True))
    try:
        out = api.ws.restore_previous()
        assert out["reason"] == "update" and out["restored"] == 2
        listed = api.tabs_list()
        assert [t["id"] for t in listed["tabs"]] == ["t1", "t2"]
        back, steps = {}, {}
        for t in api.ws.tabs.values():
            t.svc.unpark()
            back[t.svc.file_path] = float(np.asarray(t.svc.mesh.extents).max())
            steps[t.svc.file_path] = [st.id for st in t.svc._states]
        assert back == pytest.approx(sizes)
        assert steps == undo, "with their undo history"
    finally:
        api.ws.close()


# ====================================================================== the update question
def test_the_update_question_counts_the_open_models(two):
    a, b = two
    one = U.closing_words("9.9.9", True)
    assert "Your model is kept as it is" in one and "undo history" in one and "comes back in its tab" in one
    assert U.closing_words("9.9.9", 1) == one
    three = U.closing_words("9.9.9", 3)
    assert "Your 3 open models are kept as they are" in three and "come back in their tabs" in three
    api = _api()
    try:
        assert api.ws.model_count() == 0
        api.tab_open(a)
        _edit(api.ws)
        api.tab_open(b)
        assert api.ws.model_count() == 2
        assert api._update_manager()._has_model() == 2
    finally:
        api.ws.close()
    blank = MeshService(log=lambda m, level="info": None, autosave=False)
    from engine.workspace import Workspace
    ws = Workspace(service=blank, autosave=False)
    try:
        blank.load(a)
        assert ws.model_count() == 1, "a model loaded behind the workspace's back still counts"
    finally:
        ws.close()


# ====================================================================== "changed" is the history's word
def test_a_file_opened_in_place_of_an_untouched_tab_is_not_changed(two):
    """Open a.stl, open b.stl: b takes the untouched tab at state #2 and is still 'as opened'."""
    a, b = two
    api = _api()
    try:
        first = api.load_model_file(a, None, "new")
        assert first["tab_id"] == "t1" and first["modified"] is False
        second = api.load_model_file(b, None, "new")
        assert second["tab_id"] == "t1", "an untouched tab is replaced"
        assert second["state_id"] > 1, "state numbers keep counting in a tab"
        assert second["modified"] is False
        row = api.tabs_list()["tabs"][0]
        assert row["name"] == "b.stl" and row["modified"] is False
        # A real change is a change; undoing it still leaves a redo to lose.
        changed = api.set_size(55.0)
        assert changed["success"] and changed["modified"] is True
        assert api.tabs_list()["tabs"][0]["modified"] is True
        assert changed["undone"] is False
        back = api.undo()
        assert back["success"] and back["modified"] is True
        # ...and is said as it is: back as opened, with the change still to redo.
        assert back["undone"] is True and api.tabs_list()["tabs"][0]["undone"] is True
        again = api.redo()
        assert again["modified"] is True and again["undone"] is False
        api.undo()
        # Opening into a tab that has been changed makes a new tab, which is unchanged.
        third = api.load_model_file(a, None, "new")
        assert third["tab_id"] == "t2" and third["modified"] is False
        assert api.ws.modified("t1") is True and api.ws.modified("t2") is False
        assert api.ws.modified("nope") is False
    finally:
        api.ws.close()


def test_a_recovered_model_counts_as_changed(two, tmp_path):
    """Closing a recovered model loses the recovered work, so it asks first."""
    from engine.workspace import _changed
    a, _ = two
    svc = MeshService(autosave=False)
    assert _changed(svc) is False                  # nothing open
    svc.load(a)
    assert _changed(svc) is False
    svc._states[0].operation = "recover"           # as SessionStore recovery leaves it
    assert _changed(svc) is True


# ====================================================================== the queued notice
def test_the_queued_notice_names_both_jobs_and_both_models_in_plain_words(two):
    from engine.workspace import queued_words
    a, b = two
    events = []
    ws = _ws(progress=lambda **e: events.append(e))
    try:
        ws.open(a)
        _edit(ws)                                  # so b gets a tab of its own
        ws.open(b)
        go, inside = threading.Event(), threading.Event()

        def first():
            with ws.heavy_op("retopo", "t1"):      # Simplify (Decimate) on a.stl
                inside.set()
                go.wait(10)

        def second():
            with ws.heavy_op("repair", "t2"):
                pass
        t1 = threading.Thread(target=first)
        t1.start()
        assert inside.wait(5)
        t2 = threading.Thread(target=second)
        t2.start()
        deadline = time.monotonic() + 5
        while not any(e.get("state") == "queued" for e in events) and time.monotonic() < deadline:
            time.sleep(0.01)
        go.set()
        t1.join(5)
        t2.join(5)
        queued = [e for e in events if e.get("state") == "queued"]
        assert queued, "the waiting request was told"
        q = queued[0]
        assert q["title"] == "Queued: Repair on b.stl"
        assert q["body"] == "It starts by itself as soon as Simplify on a.stl has finished."
        assert "retopology" not in q["label"].lower()
        after = events[events.index(q) + 1:]
        assert [(e["operation"], e["tab_id"]) for e in after if e.get("state") == "begun"] == [("repair", "t2")], \
            "a job that says nothing more must still take its notice away"
    finally:
        ws.close()
    assert queued_words("Simplify", None, "another job", None) == (
        "Queued: Simplify", "It starts by itself as soon as another job has finished.")


# ====================================================================== the graphics card's copy (P4)
def test_a_switch_back_to_the_copy_the_window_holds_sends_no_geometry(two):
    """The window names the copy it kept ([state id, detail]); the same copy: no mesh."""
    a, b = two
    api = _api()
    try:
        first = api.load_model_file(a, None, "new_tab")
        key = first["gpu_key"]
        assert key == [first["state_id"], None], "every result with geometry says which copy it is"
        api.load_model_file(b, None, "new_tab")
        back = api.tab_switch("t1", key)
        assert back["success"] and back["tab_id"] == "t1"
        assert "preview" not in back and back["preview_omitted"], "the window still has it"
        assert "gpu_key" not in back
        assert back["state_id"] == key[0] and back["analysis"], "everything else still comes"
        api.tab_switch("t2", None)
        # A key as it comes back through JSON (a list) or as a tuple: the same.
        assert api.tab_switch("t1", tuple(key))["preview_omitted"]
    finally:
        api.ws.close()


def test_a_copy_that_is_not_the_models_state_gets_the_geometry(two):
    a, b = two
    api = _api()
    try:
        first = api.load_model_file(a, None, "new_tab")
        old = first["gpu_key"]
        changed = api.set_size(55.0)                      # a new state while on screen
        assert changed["gpu_key"] == [changed["state_id"], None] and changed["gpu_key"] != old
        api.load_model_file(b, None, "new_tab")
        stale = api.tab_switch("t1", old)
        assert "preview" in stale and not stale.get("preview_omitted"), "an older state: the geometry"
        assert stale["gpu_key"] == changed["gpu_key"], "and the key of the copy it now is"
        api.tab_switch("t2", None)
        # The same state at another detail is another copy.
        detail = api.set_preview_detail(0.5)
        assert detail["gpu_key"] == [detail["state_id"], 0.5]
        api.tab_switch("t1", None)
        assert "preview" in api.tab_switch("t2", [detail["state_id"], None])
        api.tab_switch("t1", None)
        assert api.tab_switch("t2", [detail["state_id"], 0.5])["preview_omitted"]
        # Nothing kept, or a key that is not one: the geometry, as before tabs.
        for nonsense in (None, [], ["x", None], [detail["state_id"]], "4,0.5"):
            api.tab_switch("t1", None)
            assert "preview" in api.tab_switch("t2", nonsense), nonsense
    finally:
        api.ws.close()


def test_undo_back_to_a_kept_state_reuses_its_copy(two):
    """Undo lands on the state the window kept: the same triangles, so no geometry."""
    a, b = two
    api = _api()
    try:
        first = api.load_model_file(a, None, "new_tab")
        api.set_size(55.0)
        api.undo()                                         # back on the first state
        api.load_model_file(b, None, "new_tab")
        assert api.tab_switch("t1", first["gpu_key"])["preview_omitted"]
    finally:
        api.ws.close()


def test_a_parked_tab_brought_back_still_honours_the_key(two):
    a, b = two
    api = _api()
    try:
        first = api.load_model_file(a, None, "new_tab")
        api.load_model_file(b, None, "new_tab")
        api.ws.tabs["t1"].svc.park()
        assert api.ws.tabs["t1"].status == "parked"
        back = api.tab_switch("t1", first["gpu_key"])
        assert back["success"] and back["preview_omitted"] and back.get("restored_in", 0) >= 0
        assert api.ws.tabs["t1"].status == "hot"
    finally:
        api.ws.close()
