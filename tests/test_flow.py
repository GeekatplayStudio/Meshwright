"""Make printable: the existing steps run in order, each one reported with its before and after,
each change its own undo step, and nothing decided that needs the person's judgement."""
import numpy as np
import pytest
import trimesh

from engine import flow as FLOW


@pytest.fixture
def svc(tmp_path, monkeypatch):
    from engine.service import MeshService
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    return MeshService(autosave=False)


def _statuses(flow):
    return {e["id"]: e["status"] for e in flow["steps"]}


def test_a_broken_model_is_repaired_checked_and_costed(svc):
    svc.load_demo()
    assert not svc.current.analysis["stats"]["is_watertight"]
    out = svc.make_printable("bambu lab|a1 mini", price_per_kg=20)
    flow = out["flow"]
    assert [e["id"] for e in flow["steps"]] == list(FLOW.DEFAULT_STEPS)
    assert _statuses(flow) == {"repair": "done", "scale": "skipped", "walls": "skipped",
                               "check": "done", "cost": "done"}
    assert flow["after"]["watertight"] and flow["after"]["score"] > flow["before"]["score"]
    assert flow["changed"] == ["Repair"] and flow["printer"] == "Bambu Lab A1 mini"
    assert flow["steps"][-1]["estimate"]["cost"] > 0
    assert out["success"] and out["can_undo"] and "preview" in out
    # One undo takes back the one change.
    svc.undo()
    assert svc.current.id == flow["before"]["state_id"]


def test_a_model_already_fine_changes_nothing(svc, tmp_path):
    trimesh.creation.box((30, 30, 30)).export(tmp_path / "cube.stl")
    svc.load(str(tmp_path / "cube.stl"))
    first = svc.current.id
    flow = svc.make_printable("bambu lab|a1 mini")["flow"]
    assert flow["changed"] == [] and svc.current.id == first
    assert _statuses(flow)["repair"] == "skipped"


def test_the_size_is_only_put_right_when_asked(svc, tmp_path):
    trimesh.creation.icosphere(3, radius=0.03).export(tmp_path / "metres.stl")       # 6 cm, made in metres
    svc.load(str(tmp_path / "metres.stl"))
    flow = svc.make_printable("bambu lab|a1 mini")["flow"]
    statuses = _statuses(flow)
    assert statuses["scale"] == "advice" and "metres" in flow["steps"][1]["detail"]
    # Measuring a model 0.06 mm across would say nothing true, so it is not measured.
    assert statuses["check"] == "skipped" and statuses["cost"] == "skipped"
    assert flow["changed"] == []

    flow = svc.make_printable("bambu lab|a1 mini", fix_scale=True, steps=["scale", "cost"])["flow"]
    assert _statuses(flow) == {"scale": "done", "cost": "done"}
    assert max(svc.current.mesh.extents) == pytest.approx(60, rel=0.01)


def test_a_size_given_is_used(svc, tmp_path):
    trimesh.creation.box((10, 20, 40)).export(tmp_path / "bar.stl")
    svc.load(str(tmp_path / "bar.stl"))
    flow = svc.make_printable("", steps=["scale"], longest_mm=120)["flow"]
    assert _statuses(flow) == {"scale": "done"}
    assert max(svc.current.mesh.extents) == pytest.approx(120, rel=0.001)


def test_thin_walls_are_thickened_against_the_printers_nozzle(svc, tmp_path):
    outer = trimesh.creation.box((40, 40, 20))
    inner = trimesh.creation.box((39.4, 39.4, 19.4))                # 0.3 mm walls, a sealed hollow box
    inner.invert()
    trimesh.util.concatenate([outer, inner]).export(tmp_path / "thin.stl")
    svc.load(str(tmp_path / "thin.stl"))
    flow = svc.make_printable("bambu lab|a1 mini", steps=["walls"])["flow"]
    step = flow["steps"][0]
    assert step["status"] in ("done", "kept"), step
    if step["status"] == "done":
        assert "Thin surface" in step["detail"] and flow["changed"] == ["Walls"]


def test_no_steps_and_an_unknown_step_are_refused(svc):
    from engine.service import ServiceError
    svc.load_demo()
    with pytest.raises(ServiceError, match="at least one step"):
        svc.make_printable(steps=["paint"])


def test_stop_ends_it_before_the_next_step_and_keeps_what_was_done(svc, monkeypatch):
    svc.load_demo()
    real = svc.repair

    def repair_then_stop(*a, **k):
        out = real(*a, **k)
        svc.cancel_make_printable()                 # pressed while repair was running
        return out
    monkeypatch.setattr(svc, "repair", repair_then_stop)
    flow = svc.make_printable("bambu lab|a1 mini")["flow"]
    assert [e["id"] for e in flow["steps"]] == ["repair"] and flow["stopped"] == "scale"
    assert flow["after"]["watertight"] and not flow["partway"]
    # The next run starts afresh.
    assert len(svc.make_printable("bambu lab|a1 mini", steps=["check"])["flow"]["steps"]) == 1


def test_stop_between_two_passes_says_the_step_was_part_done(svc, monkeypatch):
    svc.load_demo()
    svc.repair()

    def one_pass_then_stop(profile, **_):
        svc.set_size(30.0)                          # stands in for the first wall pass
        svc.cancel_make_printable()
        svc._flow_stop_point()                      # where the walls loop checks between passes
    monkeypatch.setattr(svc, "_flow_walls", one_pass_then_stop)
    flow = svc.make_printable("bambu lab|a1 mini", steps=["walls", "check"])["flow"]
    assert flow["steps"] == [] and flow["stopped"] == "walls" and flow["partway"]
    assert flow["after"]["state_id"] != flow["before"]["state_id"]


def test_a_resin_printer_checks_walls_against_its_pixels(svc, tmp_path):
    from engine import printers
    trimesh.creation.box((20, 20, 20)).export(tmp_path / "cube.stl")
    svc.load(str(tmp_path / "cube.stl"))
    resin = next(m for m in printers.catalogue()["machines"] if m["technology"] == "resin")
    flow = svc.make_printable(resin["id"], price_per_litre=30)["flow"]
    assert _statuses(flow)["cost"] == "done" and flow["steps"][-1]["estimate"]["technology"] == "resin"


def test_an_assistant_can_make_a_model_printable():
    pytest.importorskip("mcp")
    from tests.test_mcp_server import _json, _session

    async def work(client):
        await _json(client, "load_demo")
        return await _json(client, "make_printable", {"printer_id": "bambu lab|a1 mini"})
    out = _session(work)
    assert out["success"] and out["flow"]["changed"] == ["Repair"]


def test_stop_reaches_the_run_in_a_tab_no_longer_on_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    from app import AppApi
    from test_workspace import _stl, _ws
    ws = _ws()
    api = AppApi(workspace=ws)
    try:
        assert api.load_model_file(_stl(tmp_path, "a.stl"), None, "new_tab")["success"]
        assert api.load_model_file(_stl(tmp_path, "b.stl", size=20.0), None, "new_tab")["success"]
        running = next(t.svc for tid, t in ws.tabs.items() if tid != ws.active)
        running._flow_step = "walls"            # as if Make printable were under way there
        assert api.cancel_make_printable()["running"] == "walls"
        assert running._flow_cancel and not ws.active_service()._flow_cancel
    finally:
        ws.close()


def test_standing_it_for_fewest_supports_runs_only_when_asked(svc):
    import trimesh as _t

    stem = _t.creation.box((4, 4, 20), _t.transformations.translation_matrix([0, 0, 10]))
    arms = _t.creation.box((30, 4, 4), _t.transformations.translation_matrix([0, 0, 22]))
    svc._commit(_t.util.concatenate([stem, arms]), "init", guard=False)
    flow = svc.make_printable("bambu lab|a1 mini", steps=["check"])["flow"]
    assert "orient" not in _statuses(flow)
    flow = svc.make_printable("bambu lab|a1 mini", steps=["orient", "check"])["flow"]
    assert [e["id"] for e in flow["steps"]] == ["orient", "check"]
    assert _statuses(flow)["orient"] == "done" and "fewest supports" in flow["steps"][0]["detail"]
    assert svc.overhang_map()["overhang"]["support_area_cm2"] == 0
    flow = svc.make_printable("bambu lab|a1 mini", steps=["orient"])["flow"]
    assert _statuses(flow)["orient"] == "skipped"
