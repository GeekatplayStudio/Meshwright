"""
"For my model" (engine/filament_fit.py): the rules are sound and agree with the guide, an
unknown is never a yes, the three groups come out in alphabetical order with no score, the
window and the assistant get the same answer, and nothing is changed by asking.
"""
import json
import re

import pytest
import trimesh

from engine import filament_fit as FF
from engine import knowledge
from engine.service import MeshService

ENDER = "creality|ender 3 v3"
RESIN = "elegoo|saturn 4 ultra"
OPEN = {"nozzle_max": 260, "bed_max": 100, "enclosure": "open", "hardened_nozzle": "not fitted", "extruder": "bowden"}
CLOSED = {"nozzle_max": 350, "bed_max": 120, "enclosure": "enclosed", "hardened_nozzle": "fitted", "extruder": "direct drive"}


@pytest.fixture
def bare(monkeypatch):
    """No printer facts held, so a test knows exactly what is known."""
    monkeypatch.setattr(FF, "printer_facts", dict)


def where(result) -> dict:
    return {k["id"]: g["id"] for g in result["groups"] for k in g["kinds"]}


def kind(result, name) -> dict:
    return next(k for g in result["groups"] for k in g["kinds"] if k["id"] == name)


def whys(rows) -> str:
    return " ".join(x["why"] for x in rows)


# ------------------------------------------------------------------ the files
def test_the_rules_and_the_printer_facts_are_sound():
    assert FF.problems() == []


def test_a_wrong_fact_is_reported(monkeypatch):
    src = {"spec": {"url": "https://example.com", "title": "x", "kind": "maker page", "checked": "2026-12-16"}}
    monkeypatch.setattr(FF, "printer_facts", lambda: {
        "nobody|x": {"sources": src, "nozzle_max": {"value": 300, "source": "spec"}},
        ENDER: {"sources": src, "nozzle_max": {"value": 3000, "source": "spec"}, "bed_max": {"value": 100, "source": "?"},
                "enclosure": {"text": "maybe", "source": "spec"}, "speed": {"value": 1, "source": "spec"}}})
    said = "\n".join(FF.problems())
    for words in ("not in printers.json", "(nozzle_max), give a number from 150 to 600 °C", "names no source", "enclosure is one of", "no fact called speed"):
        assert words in said


def test_the_rules_agree_with_what_the_guide_tells_readers():
    """A few plain sentences of the guide, against the group the rules give."""
    types = {t["id"]: t for t in knowledge.load()["types"]}
    needs = {n["id"]: n for n in FF.rules()["needs"]}
    level = lambda need, k: FF._by_kind(need, needs[need], k)["level"]
    for t in types.values():
        good, bad = " ".join(t["good_for"]).lower(), " ".join(t["avoid_for"]).lower()
        if "get dropped" in bad or "get knocked" in bad:
            assert level("knocks", t["id"]) != "fits", t["id"]
        if "get dropped" in good or "hard knocks" in good:
            assert level("knocks", t["id"]) != "no", t["id"]
        if "under load" in bad or "carry a load" in bad or "strong parts" in bad:
            assert level("load", t["id"]) != "fits", t["id"]
        if "outdoor" in bad or "in the sun" in bad or "summer sun" in bad:
            assert level("outdoors", t["id"]) != "fits", t["id"]
        if "outdoor" in good or "garden, balcony" in good:
            assert level("outdoors", t["id"]) != "no" or "outdoor" in bad, t["id"]
        if "beginners" in bad or "home printer" in bad:
            assert level("easy", t["id"]) != "fits", t["id"]
        if "must bend" in bad:
            assert FF._by_kind("feel", FF.rules()["feel"]["rubber"], t["id"])["level"] == "no", t["id"]


def test_every_food_statement_held_has_been_read():
    """A maker's no, in whatever words, is never shown as a maybe."""
    no, care = set(), set()
    for p in knowledge.load()["products"]:
        for f in p["figures"]:
            if f["field"] == "food":
                (no if FF._food({"food": [f]})["level"] == "no" else care).add(f["text"])
    says_no = re.compile(r"not recommend|non-?suitable|not suitable|unsuitable|not food|not for food|not FDA|: no\b|must not|never|not certified|not meant|not to use", re.IGNORECASE)
    assert no and care
    assert not [t for t in care if says_no.search(t)], "The maker says no: add its words to no_phrases"
    assert all(says_no.search(t) for t in no)
    assert FF._food({"food": [{"text": "Maker says: ask us."}]})["level"] == "no", "words nobody has read are no yes"


def test_a_highest_bed_alone_asks_for_no_heat():
    assert FF._hot_enough("bed", [{"max": 50}], {"value": 45}) is None
    assert FF._hot_enough("bed", [{"max": 50}], None) is None
    assert FF._hot_enough("bed", [{"min": 60, "max": 80}], {"value": 45})["level"] == "no"
    assert FF._hot_enough("nozzle", [], {"value": 250})["level"] == "care"


def test_a_limit_that_cannot_be_is_refused_in_words():
    for raw in (9999, -5, "hot", True, float("nan"), 10 ** 400):
        with pytest.raises(FF.FitError, match="the hottest the nozzle gets .* from 150 to 600 °C, or leave it empty"):
            FF._limit("nozzle_max", raw)


# ------------------------------------------------------------------ the groups
def test_every_kind_is_in_one_group_from_a_to_z_and_nothing_is_scored(bare):
    r = FF.check(ENDER, ["knocks"], limits=CLOSED)
    names = [[k["name"].lower() for k in g["kinds"]] for g in r["groups"]]
    assert [g["id"] for g in r["groups"]] == ["fits", "care", "no"]
    assert all(n == sorted(n) for n in names)
    assert sum(map(len, names)) == sum(t["form"] == "filament" for t in knowledge.load()["types"])
    words = json.dumps(r).lower()
    assert not any(f'"{w}"' in words for w in ("score", "rank", "best", "weight", "recommended", "confidence"))


def test_the_same_question_gives_the_same_answer(bare):
    ask = lambda: FF.check(ENDER, ["outdoors", "load"], "stiff", 60, CLOSED)
    assert ask() == ask()


def test_fits_is_said_only_when_every_fact_is_known(bare):
    unknown = FF.check(ENDER)
    assert not unknown["groups"][0]["kinds"]
    assert "We do not know how hot yours gets" in whys(kind(unknown, "pla")["reasons"]) + json.dumps(kind(unknown, "pla"))
    assert where(FF.check(ENDER, limits=CLOSED))["pla"] == "fits"


def test_a_product_fits_only_when_each_of_its_reasons_does(bare):
    for g in FF.check(ENDER, ["outdoors", "knocks"], "stiff", 60, OPEN)["groups"]:
        for k in g["kinds"]:
            for p in k["products"]:
                assert p["level"] == max((x["level"] for x in p["reasons"]), key=FF.LEVELS.index, default="fits")
            if k["products"]:
                assert g["id"] == min((p["level"] for p in k["products"]), key=FF.LEVELS.index)


def test_the_printer_decides(bare):
    poor, good = where(FF.check(ENDER, limits=OPEN)), where(FF.check(ENDER, limits=CLOSED))
    assert poor["tpu-75a"] == "no" and good["tpu-75a"] == "fits"                      # a long tube
    assert poor["pla-cf"] == "care" and good["pla-cf"] == "fits"                      # a soft nozzle
    assert poor["abs"] == "care" and good["abs"] == "fits"                            # an open printer
    assert poor["peek"] == good["peek"] == "no"                                       # no heated chamber
    cool = FF.check(ENDER, limits={**CLOSED, "nozzle_max": 200})
    pc = [p for p in kind(cool, "pc")["products"] if p["level"] == "no"]
    assert pc and all("Yours reaches 200 °C" in whys(p["reasons"]) for p in pc)


def test_the_heat_typed_is_held_against_the_products_own_figure(bare):
    cold, hot = FF.check(ENDER, limits=CLOSED), FF.check(ENDER, hottest_c=100, limits=CLOSED)
    assert where(cold)["pla"] == "fits"
    pla = kind(hot, "pla")
    assert pla["counts"]["fits"] == 0 and pla["counts"]["no"] > 10
    assert all("heating the part in an oven" in whys(p["reasons"]) for p in pla["products"] if p["level"] == "care")
    assert where(hot)["tpu-95a"] == "care"                  # a soft plastic bends in that test at any heat
    spare = FF.rules()["limits"]["heat_spare_c"]
    fig = lambda v, **k: {"hdt_045": [{"value": v, **k}]}
    assert FF._heat(fig(60 + spare), 60)["level"] == "fits"
    assert FF._heat(fig(60 + spare - 1), 60)["level"] == "care"
    assert FF._heat(fig(59), 60)["level"] == "no"
    assert FF._heat(fig(120, state="annealed"), 60)["level"] == "care"
    assert FF._heat({}, 60)["level"] == "care"
    assert FF._heat({}, 60, [50, 55, 59])["level"] == "no"                  # all its kin soften sooner
    assert FF._heat({}, 60, [50, 55, 80])["level"] == FF._heat({}, 60, [50])["level"] == "care"
    assert FF._heat({}, 20, [50, 55, 59])["level"] == "care"                # and they never say yes for it


def test_what_the_part_is_for_decides(bare):
    rubber = where(FF.check(ENDER, feel="rubber", limits=CLOSED))
    assert rubber["tpu-95a"] == "fits" and rubber["pla"] == "no"
    stiff = where(FF.check(ENDER, feel="stiff", limits=CLOSED))
    assert stiff["tpu-95a"] == "no" and stiff["pla"] == "fits"
    out = where(FF.check(ENDER, ["outdoors"], limits=CLOSED))
    assert out["asa"] == "fits" and out["pla"] == "no" and out["pc"] == "care"
    assert "fits" not in where(FF.check(ENDER, ["food"], limits=CLOSED)).values()     # never more than "with care"
    assert where(FF.check(ENDER, limits=CLOSED))["pva"] == "no"                       # a support is not a part


def test_a_resin_printer_gets_resins_and_its_light_decides(bare):
    ok, wrong = FF.check(RESIN, limits={"wavelength": 405}), FF.check(RESIN, limits={"wavelength": 460})
    assert where(ok)["resin-standard"] == "fits" and set(where(ok)) == {t["id"] for t in knowledge.load()["types"] if t["form"] == "resin"}
    assert "your printer has 460 nm" in json.dumps(wrong, ensure_ascii=False) and not wrong["groups"][0]["kinds"]


def test_the_models_facts_only_add_care(bare):
    facts = {"thin": True, "large": True}
    plain, with_model = FF.check(ENDER, limits=CLOSED), FF.check(ENDER, limits=CLOSED, model=facts)
    assert "thin walls" in whys(kind(with_model, "pla")["reasons"]) and "warps" in whys(kind(with_model, "abs")["reasons"])
    worse = FF.LEVELS.index
    before, after = where(plain), where(with_model)
    assert all(worse(after[k]) >= worse(before[k]) and (after[k] != "no" or before[k] == "no") for k in before)


# ------------------------------------------------------------------ what is asked
def test_the_persons_own_figure_goes_before_the_makers(monkeypatch):
    src = {"spec": {"url": "https://example.com/a", "title": "x", "kind": "maker page", "checked": "2026-12-16"}}
    monkeypatch.setattr(FF, "printer_facts", lambda: {ENDER: {"sources": src, "nozzle_max": {"value": 300, "source": "spec"}}})
    held = FF.printer(ENDER)
    assert held["facts"]["nozzle_max"]["value"] == 300 and held["facts"]["nozzle_max"]["url"] == "https://example.com/a"
    assert "bed_max" in held["unknown"] and "nozzle_max" not in held["unknown"]
    assert FF.printer(ENDER, {"nozzle_max": 250})["facts"]["nozzle_max"] == {"value": 250.0, "from": "you"}


@pytest.mark.parametrize("ask, words", [
    ({"printer_id": ""}, "Choose your printer"),
    ({"needs": ["pretty"]}, "Not a need this guide knows"),
    ({"feel": "soft"}, "feel is one of"),
    ({"hottest_c": "warm"}, "must be a number"),
    ({"hottest_c": 9000}, "must be from"),
    ({"limits": {"nozzle_max": 9000}}, "give a number from 150 to 600 °C"),
    ({"limits": {"speed": 3}}, "no limit called"),
    ({"limits": {"enclosure": "ajar"}}, "is one of"),
])
def test_a_wrong_question_is_answered_in_words(ask, words):
    with pytest.raises(FF.FitError, match=words):
        FF.check(**{"printer_id": ENDER, **ask})


# ------------------------------------------------------------------ the open model
def test_the_model_gives_plain_facts_and_is_not_changed(tmp_path):
    svc = MeshService()
    assert svc.filament_fit(ENDER)["model"] is None
    outer, inner = trimesh.creation.box((160, 80, 40)), trimesh.creation.box((159, 79, 39))
    inner.invert()
    path = tmp_path / "shell.stl"
    trimesh.util.concatenate([outer, inner]).export(path)
    svc.load(str(path))
    before = svc._require().id
    m = svc.filament_fit(ENDER, ["knocks"])["model"]
    assert m["size_mm"] == [160.0, 80.0, 40.0] and m["fits_plate"] and m["large"] and m["thin"]
    assert svc.filament_fit(ENDER, scale_unit="in")["model"]["fits_plate"] is False
    assert svc._require().id == before


def test_the_assistant_gets_the_windows_answer():
    full = MeshService().filament_fit(ENDER, ["outdoors"], "stiff", 60)
    short = FF.brief(full)
    assert {g["id"]: [k["id"] for k in g["kinds"]] for g in full["groups"]} == {
        g: [k["kind"] for k in rows] for g, rows in short["groups"].items()}
    assert "not a ranking" in short["how_to_tell_it"]
    assert all(k["why"] or k["differs_by_product"] for k in short["groups"]["no"] + short["groups"]["care"])
