"""My printers (engine/my_printers.py) and printer profile v2 (engine/printers.py upgrade)."""
import json

import pytest

from engine import my_printers as MY
from engine import printers as P
from engine.runtime import resource_path


@pytest.fixture(autouse=True)
def scratch_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))


def _raw():
    with open(resource_path("engine", "data", "printers.json"), encoding="utf-8") as f:
        return json.load(f)["machines"]


# ---------------------------------------------------------------- profile v2
def test_every_v1_field_reads_as_it_did_so_every_check_answers_the_same():
    raw = {P.machine_id(m): m for m in _raw()}
    cat = {m["id"]: m for m in P.catalogue()["machines"]}
    for key, m in raw.items():
        for field, value in m.items():
            assert cat[key][field] == value, f"{key}: {field} changed"


def test_every_machine_has_the_v2_fields_in_range():
    for m in P.catalogue()["machines"]:
        s = m["slots"]
        assert s["type"] in P.SLOT_TYPES and 1 <= s["kit"] <= s["max_filaments"] <= 64, m["id"]
        assert m["dialect"] in P.DIALECTS and m["status"] in P.STATUSES, m["id"]
        if m["technology"] == "fdm":
            assert m["nozzles"] and all(0.1 <= n["mm"] <= 2.0 for n in m["nozzles"]), m["id"]
            assert m["nozzles"][0]["mm"] == m.get("nozzle_mm", 0.4)
        if m["status"] in ("verified", "secondary", "community"):
            assert str(m.get("source", "")).startswith("https://") and m.get("checked"), m["id"]


def test_an_old_entry_is_upgraded_from_what_it_says():
    tool = P.upgrade({"maker": "Prusa", "model": "XL", "technology": "fdm", "nozzle_mm": 0.6,
                      "tools": {"count": 5}, "filaments": 5})
    assert tool["slots"] == {"type": "toolchanger", "tools": 5, "kit": 5, "max_filaments": 5}
    assert tool["nozzles"][0]["mm"] == 0.6 and tool["dialect"] == "prusa" and tool["status"] == "db-unsourced"
    ams = P.upgrade({"maker": "Bambu Lab", "model": "X", "technology": "fdm", "filaments": 4, "filaments_max": 16})
    assert ams["slots"]["max_filaments"] == 16 and ams["dialect"] == "bambu"
    resin = P.upgrade({"maker": "Elegoo", "model": "Mars", "technology": "resin", "installed": True})
    assert resin["slots"]["type"] == "single" and resin["dialect"] == "core" and resin["status"] == "installed"
    assert "nozzles" not in resin
    kept = P.upgrade({"maker": "A", "model": "B", "technology": "fdm", "slots": {"type": "mmu", "kit": 5,
                                                                                  "max_filaments": 5}})
    assert kept["slots"]["type"] == "mmu", "v2 fields given are kept"


# ---------------------------------------------------------------- my printers
def _k1():
    return next(m for m in P.catalogue()["machines"] if m["id"] == "creality|k1")


def test_keep_change_and_forget_a_printer():
    assert MY.listing() == []
    out = MY.save({"printer_id": _k1()["id"], "nickname": "Bench K1", "nozzle_mm": 0.6,
                   "spools": [{"hex": "ff8800", "material": "PLA", "price": 21}]})
    p = out["printer"]
    assert p["nickname"] == "Bench K1" and p["nozzle_mm"] == 0.6 and p["spools"] == [
        {"hex": "#FF8800", "material": "PLA", "price": 21.0}]
    listed = MY.listing()
    assert len(listed) == 1 and listed[0]["machine"] == "Creality K1" and listed[0]["build_mm"] == [220, 220, 250]
    MY.save({**p, "nickname": "K1 by the window"})
    assert [e["nickname"] for e in MY.listing()] == ["K1 by the window"], "same id: changed, not added"
    assert MY.get("k1 by the window")["id"] == p["id"]
    MY.remove("K1 by the window")
    assert MY.listing() == []
    with pytest.raises(MY.MyPrinterError, match="no printer by that name in My printers"):
        MY.remove("nothing")


def test_a_printer_not_in_the_list_needs_its_sizes():
    with pytest.raises(MY.MyPrinterError, match="build size"):
        MY.save({"nickname": "Home made", "technology": "fdm"})
    p = MY.save({"nickname": "Home made", "technology": "fdm", "build_mm": [200, 200, 180]})["printer"]
    assert p["nozzle_mm"] == 0.4 and p["printer_id"] == ""
    with pytest.raises(MY.MyPrinterError, match="pixel size"):
        MY.save({"nickname": "Resin", "technology": "resin", "build_mm": [100, 60, 100]})


@pytest.mark.parametrize("bad, words", [
    ({"printer_id": "nobody|nothing"}, "not in the list"),
    ({"printer_id": "creality|k1", "nozzle_mm": 40}, "nozzle must be from"),
    ({"printer_id": "creality|k1", "spools": [{"hex": "orange"}]}, "hex colour"),
    ({"printer_id": "creality|k1", "nozzle_mm": True}, "must be a number"),
    ({"nickname": "x", "technology": "fdm", "build_mm": [None, 200, 200]}, "all three build sizes"),
    ({"printer_id": "creality|k1", "spools": [{"hex": "#000000"}] * 33}, "Up to 32 spools"),
])
def test_wrong_fields_are_refused_in_words(bad, words):
    with pytest.raises(MY.MyPrinterError, match=words):
        MY.save(bad)


def test_a_hand_edited_bad_entry_costs_only_itself():
    from engine import settings
    MY.save({"printer_id": "creality|k1"})
    settings.put(MY.KEY, settings.get(MY.KEY) + [{"printer_id": "creality|k1", "nozzle_mm": "lots"}])
    assert len(MY.listing()) == 1


def test_resin_printers_keep_no_spools_or_nozzle():
    mars = next(m for m in P.catalogue()["machines"] if m["id"] == "elegoo|mars 5 ultra")
    p = MY.save({"printer_id": mars["id"], "nozzle_mm": 0.4, "spools": [{"hex": "#FFFFFF"}],
                 "price_per_litre": 30})["printer"]
    assert "nozzle_mm" not in p and p["spools"] == [] and p["technology"] == "resin" and p["price_per_litre"] == 30


def test_the_service_and_its_words():
    from engine.service import MeshService, ServiceError

    svc = MeshService(autosave=False)
    assert svc.list_my_printers() == {"success": True, "printers": []}
    out = svc.save_my_printer({"printer_id": "creality|k1", "nickname": "K1"})
    assert out["success"] and out["printers"][0]["nickname"] == "K1"
    with pytest.raises(ServiceError, match="nozzle"):
        svc.save_my_printer({"printer_id": "creality|k1", "nozzle_mm": -1})
    assert svc.remove_my_printer("K1")["printers"] == []


def test_my_printers_come_first_and_work_as_any_printer():
    k1 = MY.save({"printer_id": "creality|k1", "nickname": "Bench K1", "nozzle_mm": 0.6})["printer"]
    own = MY.save({"nickname": "Home made", "technology": "fdm", "build_mm": [180, 170, 160],
                   "nozzle_mm": 0.8})["printer"]
    cat = P.catalogue()
    assert cat["mine"] == ["my|" + k1["id"], "my|" + own["id"]]
    assert [m["id"] for m in cat["machines"][:2]] == cat["mine"], "at the top of the list"
    assert "creality|k1" in {m["id"] for m in cat["machines"]}, "the catalogue machine is still there"
    assert P.MINE_MAKER not in cat["makers"]
    m = P.find("MY|" + k1["id"])
    assert m["model"] == "Bench K1" and m["nozzle_mm"] == 0.6 and m["build_mm"] == [220, 220, 250]
    assert m["based_on"] == "creality|k1" and m["mine"]
    prof = P.profile("my|" + own["id"])
    assert prof["build_mm"] == [180, 170, 160] and prof["min_feature_mm"] == 0.8 and prof["name"] == "Home made"
    assert P.find("my|nothing") is None


def test_two_of_the_same_printer_are_told_apart():
    MY.save({"printer_id": "creality|k1"})
    second = MY.save({"printer_id": "creality|k1"})["printer"]
    assert second["nickname"] == "Creality K1 (2)"
    assert MY.get("my|" + second["id"])["nickname"] == "Creality K1 (2)"
    assert MY.remove("my|" + second["id"])["removed"] == 1


def test_a_print_check_against_one_of_my_printers():
    import trimesh
    from engine.service import MeshService

    own = MY.save({"nickname": "Tiny", "technology": "fdm", "build_mm": [50, 50, 50]})["printer"]
    svc = MeshService(autosave=False)
    box = trimesh.creation.box((80, 20, 20))
    svc._commit(box, "init", guard=False, rgb=None, paint=None)
    res = svc.printability(printer_id="my|" + own["id"])
    report = res["report"]
    assert report["printer"]["name"] == "Tiny" and report["printer"]["build_mm"] == [50.0, 50.0, 50.0]
    assert report["fit"]["fits"] is False, "80 mm does not fit its own 50 mm build"


def test_my_printer_prints_as_fast_and_costs_as_it_was_kept():
    from engine import cost as C

    a1 = MY.save({"printer_id": "bambu lab|a1", "nickname": "Bench A1", "price_per_kg": 25})["printer"]
    mine = P.find("my|" + a1["id"])
    assert C.speed_class(mine) == C.speed_class(P.find("bambu lab|a1")) == "fast"
    assert mine["price_per_kg"] == 25


def test_tool_changers_are_known_by_their_slots():
    from engine import cost as C

    kinds = {m["id"]: C.change_kind(m) for m in P.catalogue()["machines"]}
    assert kinds["snapmaker|u1"] == kinds["prusa|core one+ indx"] == kinds["bambu lab|h2c"] == "toolchanger"
    assert kinds["bambu lab|p3c"] == kinds["prusa|xl"] == "toolchanger"
    assert kinds["bambu lab|h2d"] == kinds["bambu lab|a1"] == kinds["creality|k2"] == "single_nozzle"


def test_a_printer_removed_from_my_printers_is_refused_in_words():
    p = MY.save({"printer_id": "creality|k1"})["printer"]
    MY.remove(p["id"])
    with pytest.raises(P.PrinterGone, match="no longer in My printers"):
        P.profile("my|" + p["id"])
    assert P.profile("nobody|nothing")["name"] == "Filament printer", "an unknown catalogue id as before"


def test_an_assistant_changing_one_field_keeps_the_rest():
    p = MY.save({"printer_id": "creality|k1", "nickname": "K1", "nozzle_mm": 0.6,
                 "spools": [{"hex": "#112233"}]})["printer"]
    MY.save({"id": p["id"], "nickname": "Kitchen K1"}, merge=True)
    kept = MY.get(p["id"])
    assert kept["nickname"] == "Kitchen K1" and kept["nozzle_mm"] == 0.6 and kept["spools"] == [{"hex": "#112233"}]


def test_saving_at_once_loses_nothing():
    import threading

    threads = [threading.Thread(target=MY.save, args=({"printer_id": "creality|k1"},)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(MY.listing()) == 8 and len({e["nickname"] for e in MY.listing()}) == 8


def test_names_are_plain_text_and_twins_stay_apart():
    long = "K" * 40
    names = [MY.save({"printer_id": "creality|k1", "nickname": long})["printer"]["nickname"] for _ in range(3)]
    assert len(set(names)) == 3 and all(len(n) <= MY.NAME_MAX for n in names)
    odd = MY.save({"printer_id": "creality|k1", "nickname": "<img src=x>\nK1"})["printer"]["nickname"]
    assert "<" not in odd and "\n" not in odd
    assert MY.save({"printer_id": "creality|k1", "nickname": {"a": 1}})["printer"]["nickname"].startswith("Creality K1")
    assert MY.remove("MY|" + MY.listing()[0]["id"].upper())["removed"] == 1


def test_a_slicers_maker_spelling_does_not_make_a_second_maker(monkeypatch):
    monkeypatch.setattr(P, "_installed", lambda: [
        {"maker": "CREALITY", "model": "HALOT-ONE", "technology": "resin", "pixel_um": 50.0,
         "resolution": [2560, 1620], "build_mm": [127, 80, 160], "layer_mm": 0.05, "installed": True}])
    cat = P.catalogue()
    assert "CREALITY" not in cat["makers"] and "Creality" in cat["makers"]
    m = next(m for m in cat["machines"] if m["model"] == "HALOT-ONE")
    assert m["maker"] == "Creality" and m["id"] == "creality|halot-one" and m.get("installed")
