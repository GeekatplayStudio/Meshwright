"""
The print group's engine words in Russian: fitting to the plate, the filament guide's reasons,
My printers, Compare printers, Cost and time, Make printable, the slicers, and fur and hair.
In Russian each message reads in Russian, with no placeholder or bare id left in it; in
English it is word for word what it was; and every id these modules ask for is in the
English catalogue (their own `_t` helpers hide the ids from tests/test_i18n.py's scan).
"""
import json
import os
import re

import pytest
import trimesh

from engine import compare, cost, filament_fit, fit_plate, flow, fur, fur_slicer, i18n, my_printers, printers, slicers
from engine.service import MeshService, ServiceError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
MODULES = ("flow", "filament_fit", "filament_fit_service", "my_printers", "cost", "compare", "fit_plate", "printers",
           "part_printers", "slicers", "fur", "fur_service", "fur_slicer", "fur_print", "bridge_hair")


@pytest.fixture
def russian():
    i18n.set_language("ru", export=False)
    try:
        yield
    finally:
        i18n.set_language("en", export=False)


def _russian(text):
    text = str(text)
    assert CYRILLIC.search(text), text
    assert "{" not in text and "engine." not in text, text
    return text


def _error(fn, *args, kind=Exception, **kwargs):
    with pytest.raises(kind) as caught:
        fn(*args, **kwargs)
    return caught.value


def _box(size=(500, 300, 100)):
    mesh = trimesh.creation.box(size)
    mesh.apply_translation([0, 0, size[2] / 2])
    svc = MeshService(autosave=False)
    svc._commit(mesh, "init", guard=False)
    return svc


# ---------------------------------------------------------------- fitting to the plate
def test_no_printer_is_told_by_its_code_in_either_language(russian):
    found = _error(fit_plate.plan, (10, 10, 10), None, kind=fit_plate.FitError)
    assert found.code == fit_plate.NO_PRINTER
    assert "«Проверке печати»" in _russian(found)
    # Through the service: the code the window tests (cut.js needsPrinter) beside Russian words.
    svc = _box()
    svc._panel_printer = ""
    error = _error(svc.fit_plan, kind=ServiceError)
    assert error.code == "engine.fit_plate.no_printer"
    _russian(error)
    assert "," in _russian(_error(fit_plate.plan, (10, 10, 10), (20.5, 20, 20), 30.5, kind=fit_plate.FitError))


def test_no_printer_in_english_is_the_old_sentence_with_its_code():
    svc = _box()
    svc._panel_printer = ""
    error = _error(svc.fit_plan, kind=ServiceError)
    assert str(error) == ("Choose your printer in Print check first, so Meshwright knows the size of its plate. "
                          "A printer not in the list: type its build size.")
    assert error.code == "engine.fit_plate.no_printer"
    assert str(_error(fit_plate.plan, (1, 1, 1), (20.5, 20, 20), 30.5)) == (
        "A margin of 30.5 mm leaves no room on a 20.5 × 20 mm plate. Choose a smaller margin.")


# ---------------------------------------------------------------- the filament guide's reasons
def test_the_printer_reasons_are_russian(russian):
    nozzle = filament_fit._hot_enough("nozzle", [{"min": 190, "max": 230}], {"value": 300})
    assert _russian(nozzle["why"]) == "Нужно сопло от 190 до 230 °C, а ваше нагревается до 300 °C."
    bed = filament_fit._hot_enough("bed", [{"min": 90, "max": 110}], {"value": 60})
    assert bed["level"] == "no" and "Ваш нагревается до 60 °C" in _russian(bed["why"])
    _russian(filament_fit._heat({"hdt_045": [{"value": 55.5}]}, 40)["why"])
    _russian(_error(filament_fit._limit, "nozzle_max", 9999))
    _russian(_error(filament_fit._limit, "enclosure", "glass"))


def test_the_printer_reasons_in_english_are_as_before():
    nozzle = filament_fit._hot_enough("nozzle", [{"min": 190, "max": 230}], {"value": 300})
    assert nozzle["why"] == "It asks for a nozzle at 190 to 230 °C, and yours reaches 300 °C."
    assert str(_error(filament_fit._limit, "wavelength", 9999)) == (
        "For the printer's UV light (wavelength), give a number from 340 to 470 nm, or leave it empty.")
    assert str(_error(filament_fit._limit, "enclosure", "glass")) == "enclosure is one of: enclosed, open, optional."


# ---------------------------------------------------------------- My printers and the catalogue
def test_my_printers_refuses_in_russian(russian):
    assert "0,1" in _russian(_error(my_printers.clean, {"printer_id": "", "nozzle_mm": 9, "build_mm": [200, 200, 200]},
                                    kind=my_printers.MyPrinterError))
    _russian(_error(my_printers.clean, {"printer_id": "nobody|nothing"}, kind=my_printers.MyPrinterError))
    profile = printers.profile(technology="resin")
    _russian(profile["name"]) and _russian(profile["basis"])


def test_my_printers_in_english_is_as_before():
    assert str(_error(my_printers.clean, {"printer_id": "", "nozzle_mm": 9, "build_mm": [200, 200, 200]})) == (
        "The nozzle must be from 0.1 to 2 mm.")
    assert printers.profile(nozzle_mm=0.6)["basis"] == "0.6 mm nozzle"
    # The maker My printers are listed under is a marker the window compares, in every language.
    i18n.set_language("ru", export=False)
    try:
        assert printers.MINE_MAKER == "My printers"
    finally:
        i18n.set_language("en", export=False)


# ---------------------------------------------------------------- Compare printers and Cost and time
ROWS = [{"id": "a", "name": "Bambu Lab P1S", "fit": {"fits": True}, "detail": {"lost_share": 0.0, "keeps_all": True},
         "estimate": {"seconds": 1440, "duration": "24 min"}},
        {"id": "b", "name": "Creality K1", "fit": {"fits": True}, "detail": {"lost_share": 0.0, "keeps_all": True},
         "estimate": {"seconds": 3000, "duration": "50 min"}}]


def test_the_recommendation_and_the_estimate_in_russian(russian):
    rows = [dict(r, estimate=dict(r["estimate"], duration=cost._duration(r["estimate"]["seconds"]))) for r in ROWS]
    assert _russian(compare.recommend(rows)["why"]) == (
        "Bambu Lab P1S: помещается, сохраняет все мелкие детали и печатает быстрее всех (24 мин).")
    assert cost._duration(3900) == "1 ч 05 мин"
    out = cost.estimate(trimesh.creation.box((20, 20, 20)))
    assert all(_russian(n) for n in out["notes"]) and out["duration"].endswith("мин")
    _russian(_error(cost.estimate, trimesh.creation.box((20, 20, 20)), material="WOOD", kind=cost.NotEstimable))


def test_the_recommendation_and_the_estimate_in_english_are_as_before():
    assert compare.recommend([dict(r) for r in ROWS])["why"] == (
        "Bambu Lab P1S: fits, keeps all its detail and is quickest (24 min).")
    assert cost._duration(3900) == "1 h 05 min" and cost._duration(2 * 86400 + 3 * 3600) == "2 d 3 h"
    assert "Supports are not counted: an overhanging model takes more." in cost.estimate(
        trimesh.creation.box((20, 20, 20)))["notes"]


# ---------------------------------------------------------------- Make printable
def test_make_printable_says_its_steps_in_russian(russian):
    svc = _box((0.05, 0.05, 0.05))
    res = svc.make_printable(printer_id="bambu lab|a1 mini", steps=["scale", "check", "cost", "slicer"])["flow"]
    titles = [s["title"] for s in res["steps"]]
    assert titles == ["Размер", "Проверка печати", "Цена и время", "Открыть в слайсере"]
    for step in res["steps"]:
        _russian(step["detail"])
    # The window tells "not measured" by this, not by the words.
    assert {s["id"] for s in res["steps"] if s.get("reason") == flow.SIZE_WRONG} == {"check", "cost"}
    assert flow._share(0.00005) == "меньше 0,01\u00a0%" and flow._share(0.123) == i18n.percent(12.3, 1) == "12,3\u00a0%"


def test_make_printable_in_english_is_as_before():
    svc = _box((0.05, 0.05, 0.05))
    res = svc.make_printable(printer_id="bambu lab|a1 mini", steps=["check"])["flow"]
    step = res["steps"][0]
    assert step["title"] == "Print check" and step["reason"] == "size_wrong"
    assert step["detail"] == ("Not measured: at 0.05 mm on its longest side the size is probably wrong, and the "
                              "answer would mean nothing. Put the size right first.")
    assert flow._share(0.00005) == "under 0.01%" and flow._share(0.123) == "12.3%"


# ---------------------------------------------------------------- slicers, fur and hair
def test_slicers_and_fur_in_russian(russian):
    _russian(_error(slicers.launch, {"name": "Bambu Studio", "exe": "C:/nowhere/x.exe"}, "x.3mf", kind=slicers.SlicerError))
    assert "0,2" in _russian(_error(fur._number, 99, "length", .2, 30, kind=ValueError))
    found = fur_slicer.settings([{"style": "hair", "layer_mm": .2, "first_layer_mm": .2, "line_mm": .45},
                                 {"style": "fuzzy", "fuzz": "shaggy"}], "orca")
    for row in found["rows"]:
        _russian(row["label"]) and _russian(row["why"])
        assert row["key"].isascii() and row["value"].isascii(), row        # written into the preset as they are
    assert all(_russian(n) for n in found["notes"])
    assert fur_slicer.preset_name("0.20mm Standard") == "0.20mm Standard - Meshwright fur"


def test_fur_in_english_is_as_before():
    assert str(_error(fur._number, 99, "length", .2, 30)) == "Length (mm) must be between 0.2 and 30."
    rows = fur_slicer.settings([{"style": "fuzzy", "fuzz": "shaggy"}])["rows"]
    assert rows[1] == {"key": "fuzzy_skin_thickness", "value": "1", "label": "Fuzzy skin thickness", "unit": "mm",
                       "why": "How far the wall shakes in and out: Shaggy."}
    assert rows[-1]["why"] == "A 1 mm shake needs walls at least that thick, or it opens holes."


# ---------------------------------------------------------------- every id is there
_HELPER = re.compile(r'_IDS = "([a-z_.]+)"')
_CALL = re.compile(r'(?<![\w.])_t\(\s*"([a-z_.]+)"')
_FULL = re.compile(r'i18n\.t\(\s*"([a-z_.]+)"')


def _catalogue(lang):
    with open(os.path.join(ROOT, "ui", "locales", f"{lang}.json"), encoding="utf-8") as f:
        return json.load(f)


def test_every_id_these_modules_ask_for_is_in_both_catalogues():
    en, ru = _catalogue("en"), _catalogue("ru")
    asked = set()
    for name in MODULES:
        with open(os.path.join(ROOT, "engine", f"{name}.py"), encoding="utf-8") as f:
            text = f.read()
        prefix = _HELPER.search(text)
        asked |= set(_FULL.findall(text))
        if prefix:
            asked |= {prefix.group(1) + key for key in _CALL.findall(text)}
    # Ids made up at run time: the nozzle and the bed, each fur setting, each strand left out, each step.
    asked |= {f"engine.filament_fit.{what}.{how}" for what in ("nozzle", "bed")
              for how in ("unknown", "not_known", "too_cold", "cool_end", "fits")}
    asked |= {"engine.fur.field." + f for f in ("scale", "length", "root", "tip", "density", "spread", "vary", "lift",
                                                "angle", "radius", "price", "hair_length", "layer", "first", "line")}
    asked |= {"engine.fur_service.w.left." + f for f in ("crossing", "body", "areas", "wall", "long", "flat")}
    asked |= {"engine.bridge_hair.none_left." + f for f in ("long", "body", "crossing", "wall", "areas")}
    asked |= set(flow.TITLES.values()) | {i for pair in filament_fit.CALLED.values() for i in pair}
    asked |= set(fur_slicer.FUZZ_WORDS.values())
    asked |= {f"engine.my_printers.what.{w}" for w in ("spool_price", "nozzle", "layer", "price_kg", "price_litre",
                                                         "build", "pixel", "clearance")}
    asked |= {"engine.flow.fit.way." + a for a in "xyz"} | {"engine.cost.far_weight", "engine.cost.far_time"}
    rows = fur_slicer.settings([{"style": "hair", "layer_mm": .2, "first_layer_mm": .2, "line_mm": .45},
                                {"style": "fuzzy", "fuzz": "shaggy"}], "orca")["rows"]
    asked |= {f"engine.fur_slicer.{part}.{r['key']}" for r in rows for part in ("label", "why")}
    asked = {i for i in asked if not i.endswith(".")}          # a prefix the code completes, as above
    missing = sorted(i for i in asked if i not in en or i not in ru)
    assert not missing, missing
    assert len(asked) > 300
