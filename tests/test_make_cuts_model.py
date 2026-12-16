"""
Cuts drawn on one model are never made in another. A call from the window is about the tab that
is active when it arrives, and a tab being switched or closed at that moment changes which one
that is, so Make names the tab and the step its cuts were shown on (app.AppApi.make_cuts).
"""
import pytest

pytest.importorskip("manifold3d")

from test_workspace import _stl, _ws  # noqa: E402

CUTS = [{"id": "c1", "name": "Waist", "normal": [0, 0, 1], "at": [0, 0, 0], "scope": "limb",
         "joint": {"mode": "auto", "kind": "none", "items": []}}]


@pytest.fixture
def api(tmp_path, monkeypatch):
    from app import AppApi
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    api = AppApi(workspace=_ws())
    for name, size in (("a.stl", 10.0), ("b.stl", 20.0)):
        assert api.load_model_file(_stl(tmp_path, name, size=size), None, "new_tab")["success"]
    yield api
    api.ws.close()


def middle(api):
    """A level cut through the middle of the model on screen, and the step it is at."""
    svc = api.ws.tabs[api.ws.active_id].svc
    return [dict(CUTS[0], at=[float(v) for v in svc.mesh.bounds.mean(axis=0)])], svc._states[-1].id


def test_cuts_of_a_model_no_longer_active_are_refused_and_nothing_is_cut(api):
    cuts, step = middle(api)
    api.tab_switch("t1")
    got = api.make_cuts(cuts, None, None, "mm", "", "t2", step)
    assert got["success"] is False and "Nothing was cut" in got["error"]
    assert [len(t.svc._states) for t in api.ws.tabs.values()] == [1, 1]


def test_cuts_of_another_step_of_the_model_are_refused(api):
    cuts, step = middle(api)
    assert api.make_cuts(cuts, None, None, "mm", "", "t2", step + 1)["success"] is False
    assert len(api.ws.tabs["t2"].svc._states) == 1


@pytest.mark.parametrize("gap", [0, 0.5, -3, 500, True])
def test_a_gap_out_of_range_is_refused_not_changed_without_a_word(api, gap):
    cuts, step = middle(api)
    out = api.make_cuts(cuts, gap)
    assert not out["success"] and "1 to 200 mm" in out["error"]
    assert api.make_cuts(cuts, 8)["success"]


def test_what_the_cuts_save_says_which_step_it_was_measured_on(api):
    cuts, step = middle(api)
    assert api.cuts_savings(cuts)["state_id"] == step


def test_cuts_of_the_model_on_screen_are_made_with_or_without_naming_it(api):
    cuts, step = middle(api)
    made = api.make_cuts(cuts, None, None, "mm", "", "t2", step)
    assert made["success"], made.get("error")
    assert made["tab_id"] == "t2" and made["made"]["parts"] == 2
    api.undo()
    assert api.make_cuts(cuts)["success"], "a caller that does not say is served as before"
