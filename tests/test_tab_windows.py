"""
A model in a window of its own: the tab stays open and listed, is never put away on
disk while it has its own window, and the main window never shows it meanwhile.
Every call from that window is about its own model, whatever the main window shows,
and the main window's own jobs (opening files, the batch, the folder watch) are not
done from it. No real window is opened here: the one that would be is recorded.
"""
import pytest

import app
from app import AppApi, _TabWindowApi
from engine.service import MeshService, ServiceError
from engine.workspace import MemoryPolicy
from test_workspace import ROOMY, _edit, _stl, _ws


@pytest.fixture
def three(tmp_path):
    return [_stl(tmp_path, f"{n}.stl", size=s) for n, s in (("a", 10.0), ("b", 20.0), ("c", 30.0))]


def _open_all(ws, paths):
    for p in paths:
        ws.open(p)
        _edit(ws)                       # so the next open does not reuse it


def test_detaching_the_tab_on_screen_shows_its_neighbour_and_never_parks_it(three):
    ws = _ws(MemoryPolicy(max_hot=1, **ROOMY))
    try:
        _open_all(ws, three)
        ws.switch("t2")
        res = ws.detach("t2")
        assert res["active"] == "t3"                 # the one to its right, as closing would
        info = {t["id"]: t for t in ws.list()}
        assert info["t2"]["detached"] and info["t2"]["pinned"]
        # Over the budget, everything inactive is put away, but not the one in its own window.
        ws.enforce_budget("test", everything=True)
        assert ws.tabs["t2"].status == "hot"
        with pytest.raises(ServiceError, match="window of its own"):
            ws.switch("t2")
        seen = ws.view("t2")
        assert seen["success"] and seen["tab_id"] == "t2" and "preview" in seen
        assert ws.active_id == "t3"                  # its window looked: the main one did not change
        assert ws.detach("t2")["already"]
        ws.dock("t2")
        assert not ws.tabs["t2"].detached and ws.switch("t2")["tab_id"] == "t2"
    finally:
        ws.close()


def test_with_every_model_in_its_own_window_an_open_makes_a_new_tab(three, tmp_path):
    ws = _ws()
    try:
        _open_all(ws, three[:2])
        ws.detach("t1")
        assert ws.detach("t2")["active"] is None
        assert ws.active_id is None
        res = ws.open(three[2])
        assert res["success"] and res["tab_id"] == "t3" and ws.active_id == "t3"
        assert [t["id"] for t in ws.list()] == ["t1", "t2", "t3"]
    finally:
        ws.close()


def test_opening_a_file_already_in_its_own_window_brings_that_window_forward(three):
    ws = _ws()
    focused = []
    ws.on_focus_window = focused.append
    try:
        _open_all(ws, three[:2])
        ws.detach("t1")
        with pytest.raises(ServiceError, match="already open, in a window of its own"):
            ws.open(three[0])
        assert focused == ["t1"]
    finally:
        ws.close()


def test_closing_the_tab_on_screen_never_lands_on_one_in_its_own_window(three):
    ws = _ws()
    try:
        _open_all(ws, three)
        ws.detach("t3")
        ws.switch("t2")
        assert ws.close_tab("t2")["active"] == "t1"          # not t3, to its right
        ws.detach("t1")
        assert ws.active_id is None
    finally:
        ws.close()


# ---------------------------------------------------------------------- the window's side
@pytest.fixture
def api(three, monkeypatch):
    opened = []

    def fake_open(a, tab_id, at=None):
        opened.append((tab_id, at))
        app._tab_windows[tab_id] = object()
    monkeypatch.setattr(app, "_open_tab_window", fake_open)
    monkeypatch.setattr(app, "_focus_tab_window", lambda tab_id: opened.append(("focus", tab_id)))
    a = AppApi(MeshService(log=lambda m, level="info": None, autosave=False))
    a.opened = opened
    try:
        yield a
    finally:
        app._tab_windows.clear()
        a.ws.close()


def test_undock_then_every_call_from_that_window_is_about_its_model(api, three):
    for p in three[:2]:
        assert api.tab_open(p)["success"]
        api.set_size(77.0)
    assert api.tabs_list()["active"] == "t2"
    res = api.tab_undock("t2", 400, 300)
    assert res["success"] and res["active"] == "t1" and api.opened == [("t2", (400, 300))]
    assert api.tab_undock("t2")["already"] and ("focus", "t2") in api.opened
    own = _TabWindowApi(api, "t2")
    assert own.window_role()["detached"] == "t2" and api.window_role()["detached"] is None
    listed = own.tabs_list()
    assert [t["id"] for t in listed["tabs"]] == ["t2"] and listed["active"] == "t2"
    # A change made there is made to t2, though the main window shows t1.
    before = api.ws.tabs["t1"].svc._states[-1].id
    changed = own.set_size(40.0)
    assert changed["success"] and changed["tab_id"] == "t2"
    assert api.ws.tabs["t1"].svc._states[-1].id == before
    assert own.undo()["tab_id"] == "t2"
    shown = own.tab_switch("t2")
    assert shown["success"] and shown["tab_id"] == "t2" and api.ws.active_id == "t1"
    assert own.tab_switch("t1")["success"] is False
    # The main window's jobs are not done from there.
    for refused in (own.load_model_file(three[2]), own.tab_open(three[2]), own.tab_undock("t1"),
                    own.batch_scan("C:/"), own.watch_stop()):
        assert refused["success"] is False and "main window" in refused["error"]
    # A call from the main window meanwhile still means the model on screen there.
    assert api.set_size(90.0)["tab_id"] == "t1"


def test_closing_a_tab_from_the_strip_closes_its_own_window(api, three, monkeypatch):
    class Win:
        destroyed = False

        def destroy(self):
            Win.destroyed = True
    for p in three[:2]:
        api.tab_open(p)
        api.set_size(77.0)
    api.tab_undock("t1")
    app._tab_windows["t1"] = Win()
    assert api.tab_close("t1")["success"]
    assert Win.destroyed and "t1" not in app._tab_windows and [t["id"] for t in api.tabs_list()["tabs"]] == ["t2"]


def test_messages_about_a_model_go_to_its_own_window():
    main, own = object(), object()
    app._tab_windows["t9"] = own
    try:
        assert app._window_for("t9") is own
        assert app._window_for("t1") is None and app._window_for(None) is None
    finally:
        app._tab_windows.clear()
