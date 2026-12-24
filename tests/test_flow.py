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
    assert _statuses(flow) == {"repair": "done", "scale": "skipped", "walls": "skipped", "base": "done",
                               "colours": "skipped", "check": "done", "cost": "done"}
    assert flow["after"]["watertight"] and flow["after"]["score"] > flow["before"]["score"]
    # The demo's round underside touches the plate on a few mm²: a sliver comes off.
    assert flow["changed"] == ["Repair", "Flat base"] and flow["printer"] == "Bambu Lab A1 mini"
    assert flow["steps"][-1]["estimate"]["cost"] > 0
    assert out["success"] and out["can_undo"] and "preview" in out
    # One undo for each change.
    svc.undo()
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
    assert out["success"] and out["flow"]["changed"] == ["Repair", "Flat base"]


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


# ---------------------------------------------------------------- 2.14: cut to fit, colours, open in slicer
def _coloured_box(tmp_path, colours=6, size=(30, 30, 30)):
    box = trimesh.creation.box(size).subdivide()
    palette = np.array([[220, 30, 30, 255], [30, 200, 40, 255], [30, 60, 220, 255], [240, 220, 20, 255],
                        [240, 240, 240, 255], [20, 20, 20, 255], [200, 40, 200, 255]], dtype=np.uint8)[:colours]
    normals = np.round(box.face_normals).astype(int)
    side = (np.argmax(np.abs(normals), axis=1) * 2 + (normals.sum(axis=1) > 0)) % colours
    box.visual.face_colors = palette[side]
    path = tmp_path / "coloured.ply"
    box.export(path)
    return str(path)


def test_the_new_steps_run_in_order_and_the_judgements_only_when_ticked():
    assert FLOW.STEPS.index("orient") < FLOW.STEPS.index("fit") < FLOW.STEPS.index("hollow") \
        < FLOW.STEPS.index("colours") < FLOW.STEPS.index("check") < FLOW.STEPS.index("slicer")
    assert set(FLOW.OPT_IN) == {"orient", "fit", "hollow", "slicer"}
    assert "colours" in FLOW.DEFAULT_STEPS and "fit" not in FLOW.DEFAULT_STEPS


def test_a_coloured_model_is_painted_with_as_many_filaments_as_the_printer_holds(svc, tmp_path):
    svc.load(_coloured_box(tmp_path))
    assert svc.current.rgb is not None and svc.current.paint is None
    first = svc.current.id
    flow = svc.make_printable("bambu lab|a1 mini", steps=["colours"])["flow"]
    step = flow["steps"][0]
    assert step["status"] == "done", step
    assert 2 <= len(svc.current.paint["palette"]) <= 4 and "A1 mini" in step["detail"]
    assert svc.current.rgb is not None, "the model's own colours are kept"
    # Run again: already painted with what the printer holds, so nothing changes.
    again = svc.make_printable("bambu lab|a1 mini", steps=["colours"])["flow"]
    assert again["steps"][0]["status"] == "skipped" and again["changed"] == []
    while svc.current.id != first:
        svc.undo()
    assert svc.current.paint is None


def test_colours_are_left_alone_for_a_one_filament_or_resin_printer(svc, tmp_path):
    svc.load(_coloured_box(tmp_path))
    for printer in ("creality|k1", "elegoo|mars 5 ultra"):
        step = svc.make_printable(printer, steps=["colours"])["flow"]["steps"][0]
        assert step["status"] == "skipped" and svc.current.paint is None, (printer, step)


def test_a_model_without_colours_skips_the_colour_step(svc, tmp_path):
    trimesh.creation.box((30, 30, 30)).export(tmp_path / "cube.stl")
    svc.load(str(tmp_path / "cube.stl"))
    step = svc.make_printable("bambu lab|a1 mini", steps=["colours"])["flow"]["steps"][0]
    assert step["status"] == "skipped" and "no colours" in step["detail"]


def test_a_model_too_big_is_cut_to_fit_and_laid_out_only_when_ticked(svc, tmp_path):
    trimesh.creation.box((300, 40, 40)).export(tmp_path / "long.stl")
    svc.load(str(tmp_path / "long.stl"))
    plain = svc.make_printable("bambu lab|a1 mini")["flow"]
    assert "fit" not in _statuses(plain), "not cut unless ticked"
    flow = svc.make_printable("bambu lab|a1 mini", steps=["fit", "check"])["flow"]
    step = flow["steps"][0]
    assert step["status"] == "done" and "2 parts" in step["detail"], step
    assert len(svc._parts(svc.current)[0]) == 2
    assert step["changes"] == 2, "cut, then laid out: two presses of Undo"
    check = flow["steps"][1]["report"]
    assert check["printable"] and "Larger than the build volume" not in check["issues"], check
    # Each part now fits the 180 mm plate.
    lows, highs = svc._parts(svc.current)[1:]
    assert all(float(np.max(np.asarray(h) - np.asarray(lo))) <= 180 for lo, h in zip(lows, highs))
    # Ticked again: everything fits, nothing to cut.
    again = svc.make_printable("bambu lab|a1 mini", steps=["fit"])["flow"]["steps"][0]
    assert again["status"] == "skipped"


def test_a_model_already_in_parts_has_only_those_too_big_cut(svc, tmp_path):
    long, small = trimesh.creation.box((300, 40, 40)), trimesh.creation.box((50, 50, 50))
    small.apply_translation([0, 100, 0])
    trimesh.util.concatenate([long, small]).export(tmp_path / "two.stl")
    svc.load(str(tmp_path / "two.stl"))
    first = svc.current.id
    step = svc.make_printable("bambu lab|a1 mini", steps=["fit"])["flow"]["steps"][0]
    assert step["status"] == "done" and step["changes"] == 2, step
    assert "Cut 1 of its 2 parts" in step["detail"] and "in 3 parts now" in step["detail"], step
    _, lows, highs = svc._parts(svc.current)
    assert len(lows) == 3 and (highs - lows).max() <= 180
    svc.undo()
    svc.undo()
    assert svc.current.id == first


def test_parts_that_would_make_a_great_many_more_are_left_for_a_smaller_size(svc, tmp_path):
    long, small = trimesh.creation.box((900, 400, 40)), trimesh.creation.box((50, 50, 50))
    small.apply_translation([0, 300, 0])
    trimesh.util.concatenate([long, small]).export(tmp_path / "two.stl")
    svc.load(str(tmp_path / "two.stl"))
    first = svc.current.id
    step = svc.make_printable("bambu lab|a1 mini", steps=["fit"])["flow"]["steps"][0]
    assert step["status"] == "advice" and "1 of its 2 parts is too big" in step["detail"], step
    assert svc.current.id == first


def test_a_model_that_fits_is_not_cut(svc, tmp_path):
    trimesh.creation.box((30, 30, 30)).export(tmp_path / "cube.stl")
    svc.load(str(tmp_path / "cube.stl"))
    first = svc.current.id
    step = svc.make_printable("bambu lab|a1 mini", steps=["fit"])["flow"]["steps"][0]
    assert step["status"] == "skipped" and svc.current.id == first


def _fake_slicer(root, folder, exe):
    import os
    path = os.path.join(root, folder, exe)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"MZ")


def test_open_in_slicer_picks_a_slicer_of_the_printers_kind(svc, tmp_path, monkeypatch):
    root = str(tmp_path / "programs")
    _fake_slicer(root, "Bambu Studio", "bambu-studio.exe")
    _fake_slicer(root, "CHITUBOX", "CHITUBOX.exe")
    monkeypatch.setenv("MESHWRIGHT_SLICER_DIRS", root)
    monkeypatch.setenv("MESHWRIGHT_SLICER_DRY_RUN", "1")
    trimesh.creation.box((30, 30, 30)).export(tmp_path / "cube.stl")
    svc.load(str(tmp_path / "cube.stl"))
    fdm = svc.make_printable("bambu lab|a1 mini", steps=["slicer"])["flow"]["steps"][0]
    assert fdm["status"] == "done" and "Bambu Studio" in fdm["detail"] and fdm["path"].endswith(".3mf")
    resin = svc.make_printable("elegoo|mars 5 ultra", steps=["slicer"])["flow"]["steps"][0]
    assert resin["status"] == "done" and "CHITUBOX" in resin["detail"] and resin["path"].endswith(".stl")
    # A slicer asked for by id is used when it is the right kind, and passed over when not.
    asked = svc.make_printable("elegoo|mars 5 ultra", steps=["slicer"], slicer_id="bambu")["flow"]["steps"][0]
    assert "CHITUBOX" in asked["detail"]


def test_with_no_slicer_found_the_last_step_says_how_to_go_on(svc, tmp_path, monkeypatch):
    monkeypatch.setenv("MESHWRIGHT_SLICER_DIRS", str(tmp_path / "nothing"))
    monkeypatch.setenv("MESHWRIGHT_SLICER_DRY_RUN", "1")
    trimesh.creation.box((30, 30, 30)).export(tmp_path / "cube.stl")
    svc.load(str(tmp_path / "cube.stl"))
    step = svc.make_printable("bambu lab|a1 mini", steps=["slicer"])["flow"]["steps"][0]
    assert step["status"] == "advice" and "Export file" in step["detail"]


# ---------------------------------------------------------------- 2.14 review: a paint chosen stays
def test_a_full_colour_paint_is_left_as_it_is(svc, tmp_path):
    svc.load(_coloured_box(tmp_path))
    svc.full_colour(printer_id="bambu lab|a1 mini")
    assert svc.current.paint["mode"] == "full"
    first = svc.current.id
    step = svc.make_printable("bambu lab|a1 mini", steps=["colours"])["flow"]["steps"][0]
    assert step["status"] == "skipped" and "full colour" in step["detail"], step
    assert svc.current.id == first and svc.current.paint["mode"] == "full"


def test_a_paint_with_more_filaments_than_the_printer_holds_is_advice_not_redone(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, colours=6))
    spools = ["#FFFFFF", "#FF0000", "#FFFF00", "#0000FF", "#000000", "#00FF00"]
    svc.reduce_colours(count=6, mode="closest", filaments=spools)
    first, palette = svc.current.id, [e["hex"] for e in svc.current.paint["palette"]]
    step = svc.make_printable("bambu lab|a1 mini", steps=["colours"])["flow"]["steps"][0]
    assert step["status"] == "advice" and "swapped by hand" in step["detail"], step
    assert svc.current.id == first and [e["hex"] for e in svc.current.paint["palette"]] == palette


def test_colours_follow_how_many_filaments_the_owner_says_it_holds(svc, tmp_path):
    svc.load(_coloured_box(tmp_path))
    step = svc.make_printable("creality|k1", steps=["colours"], holds=4)["flow"]["steps"][0]
    assert step["status"] == "done" and 2 <= len(svc.current.paint["palette"]) <= 4, step


def test_colours_with_no_printer_known_asks_for_one(svc, tmp_path):
    svc.load(_coloured_box(tmp_path))
    step = svc.make_printable("", steps=["colours"])["flow"]["steps"][0]
    assert step["status"] == "advice" and step["need"] == "printer" and "Print check" in step["detail"]
    assert svc.current.paint is None


def test_colours_say_what_was_made_and_what_was_kept(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, colours=2))
    step = svc.make_printable("bambu lab|a1 mini", steps=["colours"])["flow"]["steps"][0]
    assert step["status"] == "done", step
    assert "Painted with 2 filaments (the Bambu Lab A1 mini holds 4)" in step["detail"], step["detail"]
    assert "its own colours are kept" in step["detail"] and "texture" not in step["detail"]


# ---------------------------------------------------------------- 2.14 review: fit and the slicer
def test_cut_to_fit_stops_short_of_a_great_many_parts(svc, tmp_path):
    # 90 × 40 × 40 cm: under a metre, so a size people print, but dozens of A1 mini plates.
    trimesh.creation.box((90, 40, 40)).export(tmp_path / "long.stl")
    svc.load(str(tmp_path / "long.stl"))
    first = svc.current.id
    step = svc.make_printable("bambu lab|a1 mini", steps=["fit"], scale_unit="cm")["flow"]["steps"][0]
    assert step["status"] == "advice" and "smaller size" in step["detail"] and svc.current.id == first, step


def test_cut_to_fit_with_no_printer_size_asks_for_the_printer(svc, tmp_path):
    trimesh.creation.box((300, 40, 40)).export(tmp_path / "long.stl")
    svc.load(str(tmp_path / "long.stl"))
    step = svc.make_printable("", steps=["fit"])["flow"]["steps"][0]
    assert step["status"] == "advice" and step["need"] == "printer", step


def test_a_resin_model_cut_to_fit_is_not_a_failed_check(svc, tmp_path):
    trimesh.creation.box((400, 60, 60)).export(tmp_path / "long.stl")
    svc.load(str(tmp_path / "long.stl"))
    flow = svc.make_printable("elegoo|mars 5 ultra", steps=["fit", "check"])["flow"]
    statuses = _statuses(flow)
    assert statuses["fit"] == "done" and statuses["check"] in ("done", "advice"), flow["steps"]


def _slicers(tmp_path, monkeypatch):
    root = str(tmp_path / "programs")
    _fake_slicer(root, "Bambu Studio", "bambu-studio.exe")
    _fake_slicer(root, "CHITUBOX", "CHITUBOX.exe")
    monkeypatch.setenv("MESHWRIGHT_SLICER_DIRS", root)
    monkeypatch.setenv("MESHWRIGHT_SLICER_DRY_RUN", "1")


def test_the_slicer_is_not_opened_for_a_model_that_is_not_ready(svc, tmp_path, monkeypatch):
    _slicers(tmp_path, monkeypatch)
    trimesh.creation.icosphere(3, radius=0.03).export(tmp_path / "metres.stl")
    svc.load(str(tmp_path / "metres.stl"))
    step = svc.make_printable("bambu lab|a1 mini", steps=["scale", "slicer"])["flow"]["steps"][-1]
    assert step["status"] == "advice" and step["detail"].startswith("Not opened in the slicer"), step
    trimesh.creation.box((300, 40, 40)).export(tmp_path / "long.stl")
    svc.load(str(tmp_path / "long.stl"))
    step = svc.make_printable("bambu lab|a1 mini", steps=["check", "slicer"])["flow"]["steps"][-1]
    assert step["status"] == "advice" and "Cut to fit" in step["detail"], step


def test_a_slicer_of_the_wrong_kind_is_said_to_be_passed_over(svc, tmp_path, monkeypatch):
    _slicers(tmp_path, monkeypatch)
    trimesh.creation.box((30, 30, 30)).export(tmp_path / "cube.stl")
    svc.load(str(tmp_path / "cube.stl"))
    step = svc.make_printable("elegoo|mars 5 ultra", steps=["slicer"], slicer_id="bambu")["flow"]["steps"][0]
    assert "CHITUBOX" in step["detail"] and "Bambu Studio is for filament printers" in step["detail"], step


def _fake_walls(svc, monkeypatch, check, passes):
    """wall_check answers `check`; each thicken_walls call answers the next of `passes`."""
    calls = []
    monkeypatch.setattr(svc, "wall_check", lambda **_: {"walls": {"available": True, "min_wall_mm": 0.8, **check}})

    def thicken(**_):
        calls.append(1)
        after = passes[min(len(calls), len(passes)) - 1]
        return {"success": True, "walls": {"after": after}}
    monkeypatch.setattr(svc, "thicken_walls", thicken)
    return calls


def test_a_trace_of_thin_wall_is_left_and_said(svc, monkeypatch):
    # 0.02% of a 5M-face figure: two passes took eight minutes and moved nothing.
    calls = _fake_walls(svc, monkeypatch, {"thin_share": 0.000222, "thinnest_mm": 0.01}, [])
    out = svc._flow_walls({"technology": "fdm", "unit_mm": 0.4})
    # Your call rather than "nothing needed": a few spots can be a prong that snaps.
    assert out["status"] == "advice" and not calls
    assert "0.02%" in out["detail"] and "Open Wall thickness" in out["detail"]


def test_walls_stop_when_a_pass_does_not_help(svc, monkeypatch):
    same = {"thin_share": 0.05, "thinnest_mm": 0.3}
    calls = _fake_walls(svc, monkeypatch, same, [dict(same), dict(same), dict(same)])
    out = svc._flow_walls({"technology": "fdm", "unit_mm": 0.4})
    assert len(calls) == 1 and out["status"] == "done"
    # A hair better is not worth another pass of minutes.
    calls = _fake_walls(svc, monkeypatch, same, [{"thin_share": 0.0499, "thinnest_mm": 0.305}] * 3)
    svc._flow_walls({"technology": "fdm", "unit_mm": 0.4})
    assert len(calls) == 1
    # Passes that help go on.
    calls = _fake_walls(svc, monkeypatch, same, [{"thin_share": 0.03, "thinnest_mm": 0.4},
                                                 {"thin_share": 0.01, "thinnest_mm": 0.5},
                                                 {"thin_share": 0.0, "thinnest_mm": 0.8}])
    assert svc._flow_walls({"technology": "fdm", "unit_mm": 0.4})["status"] == "done" and len(calls) == 3


def test_the_ends_of_sharp_edges_send_nobody_to_look_at_walls(svc, monkeypatch):
    """Under a ten-thousandth of the surface: the walls are fine, and it says what the rest is."""
    svc.load_demo()
    monkeypatch.setattr(svc, "wall_check", lambda **_: {"walls": {
        "available": True, "min_wall_mm": 0.8, "thinnest_mm": 0.0, "thin_share": 0.00006}})
    step = svc.make_printable("bambu lab|a1 mini", steps=["walls"])["flow"]["steps"][0]
    assert step["status"] == "skipped" and "sharp edges" in step["detail"] and "0.00" not in step["detail"]
