"""
The filament and resin guide (engine/knowledge.py): the data that ships is sound, every
figure has a source, and two figures are only ever compared when they were measured the
same way.
"""
import copy
import datetime
import json
import os

import pytest

from engine import knowledge as K

TODAY = "2026-12-16"


def _data(*products, **extra):
    """A small knowledge base with the real fields and kinds and these products."""
    real = K.load()
    kinds = {t["id"]: t for t in real["types"]}
    made = [dict({"maker": "prusa", "form": kinds[p["type"]]["form"]}, **p) for p in products]
    return dict(real, products=made, **extra)


def _product(pid, figures, type="pla", **more):
    return dict({"id": pid, "name": pid, "type": type, "figures": figures,
                 "sources": {"tds": {"url": "https://example.test/a.pdf", "kind": "maker sheet", "checked": TODAY}}}, **more)


def _fig(field, value, **more):
    return dict({"field": field, "value": value, "source": "tds"}, **more)


# ------------------------------------------------------------------ the data that ships
def test_the_data_is_sound():
    assert K.problems() == []


def test_every_figure_names_a_source_with_an_address_and_a_date():
    products = K.load()["products"]
    assert products
    for p in products:
        for f in p["figures"]:
            s = p["sources"][f["source"]]
            assert s["url"].startswith("http"), (p["id"], f)
            assert datetime.date.fromisoformat(s["checked"]), (p["id"], f)


def test_a_product_file_is_named_after_its_maker():
    folder = os.path.join(os.path.dirname(K.__file__), "data", "knowledge", "products")
    for name in os.listdir(folder):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            maker = json.load(f)["maker"]
        assert name in (f"{maker}.json", f"{maker}-resin.json")


def test_coverage_counts_what_is_there():
    c = K.coverage()
    assert c["products"] == len(K.load()["products"]) == c["filaments"] + c["resins"]
    assert c["figures"] == sum(len(p["figures"]) for p in K.load()["products"])


# ------------------------------------------------------------------ what the check refuses
@pytest.mark.parametrize("figure, words", [
    ({"field": "density", "value": 1.2}, "no source"),
    ({"field": "colour", "value": 1.2, "source": "tds"}, "unknown field"),
    (_fig("density", 1200), "outside"),
    (_fig("density", "1.2"), "not a number"),
    ({"field": "density", "source": "tds"}, "needs a value"),
    ({"field": "nozzle_temp", "min": 230, "max": 200, "source": "tds"}, "min is not below max"),
    (_fig("nozzle_temp", 210, min=200), "both a value and a range"),
    (_fig("tensile_max", 50, specimen="melted"), "specimen"),
    (_fig("tensile_max", 50, unit="MPa"), "unknown keys"),
    ({"field": "enclosure", "text": "maybe", "source": "tds"}, "is not one of"),
    ({"field": "uv", "value": 3, "source": "tds"}, "needs text"),
    (_fig("viscosity", 300), "not for a filament"),
])
def test_a_bad_figure_is_reported(figure, words):
    found = K.problems(_data(_product("a", [figure])))
    assert any(words in line for line in found), found


def test_a_light_given_with_one_end_only_is_reported():
    """ "Up to 420 nm" read as 420 alone would turn a 405 nm printer down."""
    sources, fields = {"tds": {}}, {f["key"]: f for f in K.load()["fields"]}
    one = {"field": "wavelength", "max": 420, "source": "tds"}
    assert any("both ends" in w for w in K._figure_problems(one, fields, sources, "resin"))
    assert not K._figure_problems(dict(one, min=365), fields, sources, "resin")


def test_steel_may_be_stronger_than_any_plastic():
    strong = _fig("tensile_max", 1276)
    assert any("outside" in w for w in K.problems(_data(_product("a", [strong]))))
    baked = K.problems(_data(_product("a", [strong], type="metal-sinter")))
    assert not any("outside" in w for w in baked)


def test_a_source_needs_an_address_a_kind_and_a_date():
    bad = _product("a", [_fig("density", 1.2)])
    bad["sources"] = {"tds": {"url": "a sheet I saw", "kind": "forum", "checked": "soon"}}
    found = " ".join(K.problems(_data(bad)))
    assert "no address" in found and "'forum'" in found and "no date checked" in found


def test_the_same_figure_twice_is_reported_but_another_direction_is_not():
    flat, up = _fig("tensile_max", 50, test="ISO 527", direction="flat"), _fig("tensile_max", 30, test="ISO 527", direction="upright")
    assert not [x for x in K.problems(_data(_product("a", [flat, up]))) if x.startswith("prusa")]
    assert any("given twice" in x for x in K.problems(_data(_product("a", [flat, dict(flat, value=51)]))))


def test_tpu_is_filed_by_its_hardness():
    soft = _product("a", [_fig("shore_a", 85, test="ISO 868")], type="tpu-95a")
    assert any("does not belong" in x for x in K.problems(_data(soft)))
    assert not [x for x in K.problems(_data(dict(soft, type="tpu-85a"))) if x.startswith("prusa")]


def test_a_measured_figure_in_the_guide_text_is_reported():
    data = _data(_product("a", [_fig("density", 1.2)]))
    data["types"] = copy.deepcopy(data["types"])
    data["types"][0]["summary"] = "Softens at 60 °C."
    assert any("a figure in the text" in x for x in K.problems(data))


# ------------------------------------------------------------------ tests and conditions
@pytest.mark.parametrize("given, family", [
    ("ISO 527-2/1A/50", "ISO 527"), ("iso527", "ISO 527"), ("ISO 527, GB/T 1040", "ISO 527"),
    ("ASTM D638-14", "ASTM D638"), ("D638", "ASTM D638"), ("ASTM D 648", "ASTM D648"), ("DSC", "DSC"),
    ("GB/T 1040", "GB/T 1040"), ("", ""), (None, ""),
])
def test_test_family(given, family):
    assert K.test_family(given) == family


# ------------------------------------------------------------------ comparing
def _row(result, field):
    return next(r for r in result["rows"] if r["field"] == field)


def test_the_same_test_is_compared_and_the_highest_marked():
    data = _data(_product("a", [_fig("hdt_045", 55, test="ISO 75")]), _product("b", [_fig("hdt_045", 70, test="ISO 75-2")]))
    row = _row(K.compare(["a", "b"], data), "hdt_045")
    assert [c["state"] for c in row["cells"]] == ["ok", "ok"]
    assert [bool(c.get("highest")) for c in row["cells"]] == [False, True]
    assert row["note"] == ""


@pytest.mark.parametrize("other", [
    {"test": "ASTM D638"}, {"test": "ISO 527", "specimen": "moulded"}, {"test": "ISO 527", "direction": "upright"},
    {"test": "ISO 527", "state": "annealed"}, {},
])
def test_another_test_piece_or_condition_is_never_compared(other):
    data = _data(_product("a", [_fig("tensile_max", 50, test="ISO 527", specimen="printed", direction="flat")]),
                 _product("b", [_fig("tensile_max", 70, **other)]))
    row = _row(K.compare(["a", "b"], data), "tensile_max")
    assert {c["state"] for c in row["cells"]} == {"different"}
    assert not any(c.get("highest") for c in row["cells"])
    assert "cannot be compared" in row["note"]


def test_the_test_most_products_share_is_the_one_compared():
    iso, astm = {"test": "ISO 527"}, {"test": "ASTM D638"}
    data = _data(_product("a", [_fig("tensile_max", 50, **iso)]), _product("b", [_fig("tensile_max", 99, **astm)]),
                 _product("c", [_fig("tensile_max", 60, **astm), _fig("tensile_max", 40, **iso)]))
    row = _row(K.compare(["a", "b", "c"], data), "tensile_max")
    assert sorted(c["state"] for c in row["cells"]) == ["different", "ok", "ok"]
    assert row["cells"][2]["state"] == "ok" and "Do not compare" in row["note"]


def test_two_figures_without_a_named_test_are_not_compared():
    data = _data(_product("a", [_fig("tensile_max", 50)]), _product("b", [_fig("tensile_max", 60)]))
    assert {c["state"] for c in _row(K.compare(["a", "b"], data), "tensile_max")["cells"]} == {"different"}


def test_a_missing_figure_is_unknown_and_printing_settings_need_no_test():
    data = _data(_product("a", [{"field": "nozzle_temp", "min": 200, "max": 220, "source": "tds"}]),
                 _product("b", [_fig("nozzle_temp", 240), _fig("density", 1.2, test="ISO 1183")]))
    result = K.compare(["a", "b"], data)
    assert [c["state"] for c in _row(result, "nozzle_temp")["cells"]] == ["ok", "ok"]
    assert _row(result, "density")["cells"][0] == {"state": "unknown", "figures": []}
    assert not any(r["field"] == "shore_a" for r in result["rows"])


def test_what_cannot_be_compared_is_refused_in_words():
    ids = [p["id"] for p in K.load()["products"]]
    assert "at least two" in K.compare(ids[:1])["error"]
    assert "nope" in K.compare([ids[0], "nope"])["error"]
    assert str(K.MAX_COMPARED) in K.compare(ids[:K.MAX_COMPARED + 1])["error"]


def test_typical_figures_never_mix_tests():
    data = _data(_product("a", [_fig("hdt_045", 55, test="ISO 75")]), _product("b", [_fig("hdt_045", 60, test="ISO 75")]),
                 _product("c", [_fig("hdt_045", 99, test="ASTM D648")]))
    assert K.typical("pla", data) == [{"field": "hdt_045", "test": "ISO 75", "low": 55, "high": 60, "products": 2}]


# ------------------------------------------------------------------ finding
def test_search_knows_the_other_names_of_a_kind():
    data = _data(_product("a", [_fig("density", 1.2)], type="pei"), _product("b", [_fig("density", 1.2)]))
    assert [p["id"] for p in K.search("ultem", data=data)] == ["a"]
    assert [p["id"] for p in K.search("prusa", form="filament", type_id="pla", data=data)] == ["b"]


def test_an_assistant_finds_kinds_and_products_by_id():
    everything = K.find()
    assert len(everything["kinds"]) == len(K.load()["types"]) and everything["products"] == [] and everything["makers"]
    tpu = K.find("tpu 85a")
    assert any(line.startswith("tpu-85a = ") for line in tpu["kinds"]) and tpu["products_found"] == len(tpu["products"])
    assert "No maker" in K.find(maker="nobody")["error"] and "form is" in K.find(form="metal")["error"]
    few = K.find(form="filament", most=2)
    assert len(few["products"]) == 2 and "more" in few


def test_the_details_of_a_kind_and_of_a_product():
    kind = K.details("TPU-85A")
    assert kind["kind"]["name"] == "TPU 85A" and all(s["url"].startswith("http") for s in kind["kind"]["sources"])
    first = K.load()["products"][0]
    got = K.details(first["id"])
    assert got["product"]["figures"] == first["figures"] and set(got["units"]) <= {f["field"] for f in first["figures"]}
    assert "find_materials" in K.details("nope")["error"]


# ------------------------------------------------------------------ the window's side
def test_the_window_gets_everything_and_its_links_may_open():
    from app import AppApi
    api = AppApi.__new__(AppApi)
    got = api.knowledge_library()
    assert got["success"] and len(got["typical"]) == len(got["types"])
    json.dumps(got)                                     # it has to cross to the page
    ids = [p["id"] for p in got["products"][:2]]
    assert api.knowledge_compare(ids)["success"]
    assert "https://help.prusa3d.com/article/pla_2062" in K.source_urls()
    assert not api.open_url("https://example.test/anything")["success"]


def test_every_source_link_is_one_the_window_may_open(monkeypatch):
    import webbrowser

    from app import AppApi
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: opened.append(url) or True)
    api = AppApi.__new__(AppApi)
    url = next(iter(K.load()["products"][0]["sources"].values()))["url"]
    assert api.open_url(url)["success"] and opened == [url]


def test_the_packaged_program_carries_the_data():
    root = os.path.dirname(os.path.dirname(K.__file__))
    with open(os.path.join(root, "packaging", "meshwright.spec"), encoding="utf-8") as f:
        assert '"data", "knowledge"' in f.read()
