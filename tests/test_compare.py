"""Compare printers: one model on several printers, and which to use (engine/compare.py)."""
import time

import numpy as np
import pytest
import trimesh

from engine import compare as CMP


# ------------------------------------------------------------------ pure parts
def test_fit_turns_the_part_and_names_the_scale():
    out = CMP.fit([[200, 100, 50]], [120, 220, 250])
    assert out["fits"] and out["largest_scale"] == 1.1
    too_big = CMP.fit([[300, 100, 50]], [256, 256, 256])
    assert not too_big["fits"] and too_big["largest_scale"] == pytest.approx(0.85, abs=0.01)
    # Parts fit one by one: two halves that fit each fit, together or not.
    assert CMP.fit([[200, 100, 50], [200, 100, 50]], [220, 220, 250])["fits"]
    assert CMP.fit([[10, 10, 10]], [0, 0, 0]) is None


def test_detail_shares():
    t = np.array([0.1] * 10 + [0.3] * 10 + [2.0] * 80)
    out = CMP.detail(t, {"min_feature_mm": 0.2, "fragile_below_mm": 0.5})
    assert out["lost_share"] == 0.1 and out["fragile_share"] == 0.1 and not out["keeps_all"]
    assert CMP.detail(None, {"min_feature_mm": 0.2}) is None


def _row(id_, fits=True, lost=0.0, by_hand=0, cost=None, seconds=3600, used=1):
    return {"id": id_, "name": id_.upper(), "fit": {"fits": fits},
            "detail": {"lost_share": lost, "keeps_all": lost < CMP.LOST_NOISE},
            "colours": {"used": used, "by_hand": by_hand},
            "estimate": {"cost": cost, "seconds": seconds, "duration": f"{seconds // 60} min"}}


def test_recommend_order_of_reasons():
    # Fitting beats speed; keeping detail beats speed; fewer swaps beat speed.
    assert CMP.recommend([_row("a", fits=False, seconds=10), _row("b")])["best"] == "b"
    assert CMP.recommend([_row("a", lost=0.05, seconds=10), _row("b")])["best"] == "b"
    assert CMP.recommend([_row("a", by_hand=4, seconds=10, used=6), _row("b", used=6)])["best"] == "b"
    # Then money when every printer has a price, else time.
    out = CMP.recommend([_row("a", cost=3.0, seconds=100), _row("b", cost=2.0, seconds=500)])
    assert out["best"] == "b" and "costs least" in out["why"]
    out = CMP.recommend([_row("a", cost=3.0, seconds=100), _row("b", seconds=500)])
    assert out["best"] == "a" and "quickest" in out["why"]


def test_recommend_never_claims_what_is_not_true():
    # b keeps detail so it wins, but a is quicker: b must not be called quickest.
    out = CMP.recommend([_row("a", lost=0.05, seconds=10), _row("b", seconds=500)])
    assert out["best"] == "b" and "quickest" not in out["why"] and "keeps all its detail" in out["why"]


def test_recommend_when_nothing_fits_or_nothing_measured():
    out = CMP.recommend([_row("a", fits=False), _row("b", fits=False)])
    assert out["best"] is None and "Cut" in out["why"]
    out = CMP.recommend([{"id": "x", "name": "x", "error": "gone"}])
    assert out["best"] is None


# ------------------------------------------------------------------ through the service
def _service(tmp_path, mesh):
    from engine.service import MeshService
    path = tmp_path / "m.stl"
    mesh.export(path)
    svc = MeshService(autosave=False)
    assert svc.load(str(path))["success"]
    return svc


def test_service_compares_given_printers(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    svc = _service(tmp_path, trimesh.creation.box(extents=(240, 60, 40)))
    out = svc.compare_printers(["bambu lab|a1 mini", "bambu lab|x1 carbon", "elegoo|mars 5 ultra"])
    rows = {r["id"]: r for r in out["rows"]}
    assert not rows["bambu lab|a1 mini"]["fit"]["fits"]          # 180 mm plate
    assert rows["bambu lab|x1 carbon"]["fit"]["fits"]
    assert out["best"] == "bambu lab|x1 carbon"
    assert rows["elegoo|mars 5 ultra"]["estimate"]["ml"] > 0
    assert rows["bambu lab|x1 carbon"]["detail"]["keeps_all"]
    # Comparing is not choosing: the printer last chosen stays the one the tools use.
    assert svc._panel_printer == ""


def test_service_defaults_to_my_printers_and_refuses_none(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    from engine.service import ServiceError
    svc = _service(tmp_path, trimesh.creation.box(extents=(20, 20, 20)))
    with pytest.raises(ServiceError, match="My printers"):
        svc.compare_printers()
    svc.save_my_printer({"printer_id": "creality|k1", "nickname": "Bench K1", "price_per_kg": 20})
    out = svc.compare_printers()
    assert [r["name"] for r in out["rows"]] == ["Bench K1"]
    assert out["rows"][0]["estimate"]["cost"] is not None
    with pytest.raises(ServiceError, match="up to 8"):
        svc.compare_printers([f"x{i}" for i in range(9)])


def test_unknown_or_removed_printer_is_a_row_not_a_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    svc = _service(tmp_path, trimesh.creation.box(extents=(20, 20, 20)))
    out = svc.compare_printers(["my|gone", "bambu lab|x1 carbon"])
    rows = {r["id"]: r for r in out["rows"]}
    assert "error" in rows["my|gone"] and out["best"] == "bambu lab|x1 carbon"


def test_painted_model_compares_colours(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    from tests.test_filament_changes import _painted_service
    svc = _painted_service(tmp_path)
    svc.reduce_colours(6)
    out = svc.compare_printers(["bambu lab|x1 carbon", "bambu lab|p3c", "elegoo|mars 5 ultra"], scale_unit="mm")
    rows = {r["id"]: r for r in out["rows"]}
    assert rows["bambu lab|x1 carbon"]["colours"]["by_hand"] > 0           # 6 colours, one AMS
    assert rows["bambu lab|p3c"]["colours"]["by_hand"] == 0                 # seven slots
    assert "one colour" in rows["elegoo|mars 5 ultra"]["colours"]["note"]


def test_three_printers_are_quick_after_the_first(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    mesh = trimesh.creation.icosphere(subdivisions=8, radius=40)      # about 1.3M faces
    svc = _service(tmp_path, mesh)
    ids = ["bambu lab|x1 carbon", "creality|k1", "elegoo|mars 5 ultra"]
    svc.compare_printers(ids)
    start = time.perf_counter()
    svc.compare_printers(ids)
    assert time.perf_counter() - start < 1.5      # the plan says < 1 s; slack for a busy test machine


def test_an_assistant_can_compare_printers():
    pytest.importorskip("mcp")
    from tests.test_mcp_server import _json, _session

    async def work(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        assert tools["compare_printers"].annotations.read_only_hint
        await _json(client, "load_demo")
        await _json(client, "repair")
        return await _json(client, "compare_printers",
                           {"printer_ids": ["bambu lab|x1 carbon", "elegoo|mars 5 ultra"]})
    out = _session(work)
    assert out["success"] and len(out["rows"]) == 2 and out["why"]


def test_a_typed_price_prices_printers_without_their_own(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    svc = _service(tmp_path, trimesh.creation.box(extents=(20, 20, 20)))
    saved = svc.save_my_printer({"printer_id": "creality|k1", "nickname": "Dear K1", "price_per_kg": 40})
    mine = "my|" + saved["printer"]["id"]
    out = svc.compare_printers([mine, "creality|k1"], price_per_kg=20)
    rows = {r["id"]: r for r in out["rows"]}
    # Same printer, same grams: its own price is kept, the other takes the typed one.
    assert rows[mine]["estimate"]["cost"] == pytest.approx(2 * rows["creality|k1"]["estimate"]["cost"], rel=0.01)
    assert "costs least" in out["why"] and out["best"] == "creality|k1"


# ------------------------------------------------------------------ review fixes (2.9.0)
def test_detail_follows_a_change_of_unit(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    svc = _service(tmp_path, trimesh.creation.box(extents=(2, 2, 0.05)))
    in_mm = svc.compare_printers(["creality|k1"], scale_unit="mm")["rows"][0]["detail"]
    in_cm = svc.compare_printers(["creality|k1"], scale_unit="cm")["rows"][0]["detail"]
    fresh = _service(tmp_path, trimesh.creation.box(extents=(2, 2, 0.05)))
    assert in_cm == fresh.compare_printers(["creality|k1"], scale_unit="cm")["rows"][0]["detail"]
    assert not in_mm["keeps_all"] and in_cm["keeps_all"]


def test_why_never_says_least_or_fewest_when_it_is_not():
    a = _row("a", lost=0.30, cost=1.0)
    b = _row("b", lost=0.02, cost=2.0)
    out = CMP.recommend([a, b])
    assert out["best"] == "b" and "loses the least detail (2 %" in out["why"]
    keep = _row("a", by_hand=3, used=6, seconds=100)
    lose = _row("b", lost=0.05, by_hand=0, used=6, seconds=100)
    out = CMP.recommend([keep, lose])
    assert out["best"] == "a" and "fewest" not in out["why"] and "needs 3 spool swaps by hand" in out["why"]


def test_unknown_time_or_cost_ranks_last():
    unknown = _row("n")
    unknown["estimate"] = None
    out = CMP.recommend([unknown, _row("k", seconds=600)])
    assert out["best"] == "k"


def test_nothing_weighed_or_measured_means_no_choice():
    rows = [{"id": "a", "name": "A", "fit": {"fits": True}, "detail": None, "estimate": None}]
    out = CMP.recommend(rows)
    assert out["best"] is None and "Repair" in out["why"]


def test_ids_are_tidied(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    svc = _service(tmp_path, trimesh.creation.box(extents=(20, 20, 20)))
    assert len(svc.compare_printers(["Creality|K1", "creality|k1"])["rows"]) == 1
    assert len(svc.compare_printers("creality|k1")["rows"]) == 1
