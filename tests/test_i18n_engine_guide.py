"""
The filament and resin guide in Russian (engine/knowledge.py, engine/data/knowledge/*.ru.json):
in Russian a person reads the kinds, the fields and the rules in Russian; the ids, figures,
lists of kinds and the makers' own words are the English ones, untouched; and in English
nothing has changed.
"""
import json
import os
import re

import pytest

from engine import i18n
from engine import knowledge as K

FOLDER = os.path.join(os.path.dirname(K.__file__), "data", "knowledge")
WORDS = ("types.json", "fields.json", "fit_rules.json", "makers.json")
CYRILLIC = re.compile(r"[А-Яа-яЁё]")
# The words a person reads. Everything else (ids, kinds, levels, figures, phrases matched
# against the makers' text) must come out of the overlay exactly as it is in English.
TEXT_KEYS = {"name", "family", "also", "summary", "good_for", "avoid_for", "benefits", "drawbacks", "how_to_print",
             "safety", "label", "hint", "unit", "why", "soft_why", "said_no", "said_yes", "silent"}
TEXT_MAPS = {"limits_why", "rules"}          # dicts whose values are words
# A figure in the Russian guide text: like FIGURE_IN_TEXT, in Russian units.
FIGURE_IN_RUSSIAN = re.compile(r"\d\s*(?:°|%|МПа|ГПа|кДж|мм\b|мкм|нм\b|ч\b|час|г/см)")


@pytest.fixture
def russian():
    i18n.set_language("ru", export=False)
    try:
        yield
    finally:
        i18n.set_language("en", export=False)


def _raw(name):
    with open(os.path.join(FOLDER, name), encoding="utf-8") as f:
        return json.load(f)


def _ru_name(name):
    return name.replace(".json", ".ru.json")


def _skeleton(x, key=None, pair=False):
    """`x` with every word a person reads replaced by a marker: what must not change."""
    if isinstance(x, str):
        return "<words>" if key in TEXT_KEYS or pair else x
    if isinstance(x, dict):
        if key in TEXT_MAPS and all(isinstance(v, str) for v in x.values()):
            return {k: "<words>" for k in x}
        return {k: _skeleton(v, k) for k, v in x.items()}
    if isinstance(x, list):
        if key == "groups" and all(isinstance(g, list) and len(g) == 2 for g in x):
            return [[g[0], "<words>"] for g in x]          # [id, its name]
        return [_skeleton(v, key) for v in x]
    return x


def _extra_keys(english, words, at=""):
    """Paths in `words` that the English file does not have."""
    out = []
    if isinstance(words, dict):
        if not isinstance(english, dict):
            return [at or "/"]
        for k, v in words.items():
            out += [f"{at}/{k}"] if k not in english else _extra_keys(english[k], v, f"{at}/{k}")
    elif isinstance(words, list):
        if not isinstance(english, list):
            return [at or "/"]
        key = next((k for k in ("id", "key") if english and all(isinstance(x, dict) and k in x for x in english)), None)
        if key:
            by_id = {x[key]: x for x in english}
            for w in words:
                wid = w.get(key) if isinstance(w, dict) else None
                out += [f"{at}[{wid}]"] if wid not in by_id else _extra_keys(by_id[wid], w, f"{at}[{wid}]")
        else:
            if len(words) != len(english):
                out.append(f"{at} has {len(words)} items, English {len(english)}")
            for i, (e, w) in enumerate(zip(english, words)):
                out += _extra_keys(e, w, f"{at}[{i}]")
    return out


# ------------------------------------------------------------------ the files
@pytest.mark.parametrize("name", WORDS)
def test_every_russian_file_has_only_what_english_has(name):
    assert os.path.exists(os.path.join(FOLDER, _ru_name(name)))
    assert _extra_keys(_raw(name), _raw(_ru_name(name))) == []


@pytest.mark.parametrize("name", WORDS)
def test_russian_changes_words_only(name):
    english = _raw(name)
    laid = K.localised_file(name, "ru")
    assert _skeleton(laid) == _skeleton(english)
    assert laid != english


def test_every_kind_is_written_in_russian():
    english = {t["id"]: t for t in _raw("types.json")["types"]}
    words = {t["id"]: t for t in _raw("types.ru.json")["types"]}
    assert set(words) == set(english)
    for tid, t in words.items():
        assert CYRILLIC.search(t["summary"]), tid
        for key in K.TYPE_LISTS:
            assert len(t.get(key, [])) == len(english[tid][key]), (tid, key)
            for line in t.get(key, []):
                assert CYRILLIC.search(line), (tid, key, line)
                assert not FIGURE_IN_RUSSIAN.search(line), (tid, line)
        assert not FIGURE_IN_RUSSIAN.search(t["summary"]), tid


def test_every_field_is_written_in_russian():
    for f in _raw("fields.ru.json")["fields"]:
        assert CYRILLIC.search(f["label"]) and CYRILLIC.search(f["hint"]), f["key"]


def test_the_russian_files_are_bundled():
    """packaging/meshwright.spec takes the whole folder, so a new file there ships with it."""
    with open(os.path.join(FOLDER, "..", "..", "..", "packaging", "meshwright.spec"), encoding="utf-8") as f:
        spec = f.read()
    assert 'tree(os.path.join(ROOT, "engine", "data", "knowledge")' in spec


# ------------------------------------------------------------------ what the window gets
def test_the_guide_reads_in_russian(russian):
    data = K.library()
    english = K.load()
    kinds = {t["id"]: t for t in data["types"]}
    assert kinds["pla"]["summary"].startswith("Самый простой пластик")
    assert {t["family"] for t in data["types"]} >= {"Смолы", "Гибкие", "Нейлоны"}
    assert all(CYRILLIC.search(t["summary"]) for t in data["types"])
    assert all(CYRILLIC.search(name) for _, name in data["groups"])
    assert {f["key"]: f["unit"] for f in data["fields"] if f.get("unit")}["dry_time"] == "ч"
    # The same kinds, products and figures as in English, in the same order.
    assert [t["id"] for t in data["types"]] == [t["id"] for t in english["types"]]
    assert [(t["form"], t.get("sources")) for t in data["types"]] == [(t["form"], t.get("sources")) for t in english["types"]]
    assert data["products"] is english["products"]
    assert data["guides"] == english["guides"]
    assert [m["id"] for m in data["makers"]] == [m["id"] for m in english["makers"]]
    for rows in data["typical"].values():
        for s in rows:
            assert not re.search(r"\b(printed|moulded|flat|upright|annealed|test not named)\b", s["test"]), s


def test_a_search_finds_russian_words(russian):
    """The window searches the words it is given (ui/js/knowledge.js families), so Russian ones are found."""
    data = K.library()
    hay = {t["id"]: " ".join([t["name"], t["family"], *t["also"], t["summary"], *t["good_for"]]).lower() for t in data["types"]}
    assert "нейлон" in hay["pa6"]
    assert "улиц" in hay["asa"]
    assert "pla" in hay["pla"]


def test_the_comparison_speaks_russian(russian):
    data = K.load()
    pla = [p["id"] for p in data["products"] if p["type"] == "pla"]
    result = K.compare(pla[:4])
    notes = [r["note"] for r in result["rows"] if r["note"]]
    assert notes and all(CYRILLIC.search(n) for n in notes)
    assert K.compare(["nothing-here"])["error"] == "Нет в списке материалов: nothing-here."
    assert K.compare(pla[:1])["error"] == "Чтобы сравнить, выберите хотя бы два товара."
    assert K.compare(pla[:K.MAX_COMPARED + 1])["error"] == "Сравнивать можно до 8 товаров за раз."
    for text in (result.get("error", ""), *notes):
        assert "{" not in text and "engine." not in text


def test_what_was_tested_is_said_in_russian(russian):
    words = K._wording(("ISO 527", "printed", "flat", "annealed", ""))
    assert words == "ISO 527, печатный образец, лёжа, после отжига"
    assert K._wording(("", "", "", "", "")) == "испытание не указано"


def test_the_rules_for_my_model_read_in_russian():
    english = _raw("fit_rules.json")
    words = K.localised_file("fit_rules.json", "ru")
    assert [n["label"] for n in words["needs"]][0] == "Улица"
    assert all(CYRILLIC.search(r["why"]) for n in words["needs"] for r in n["rules"])
    assert words["food"]["yes_phrases"] == english["food"]["yes_phrases"]       # matched against the makers' English
    assert [[r["kinds"] for r in n["rules"]] for n in words["needs"]] == [[r["kinds"] for r in n["rules"]] for n in english["needs"]]


# ------------------------------------------------------------------ English as it was
def test_english_is_unchanged():
    assert i18n.language() == "en"
    assert K.shown() is K.load()
    assert K.library()["types"] == _raw("types.json")["types"]
    assert K.localised_file("fit_rules.json") == _raw("fit_rules.json")
    assert K._wording(("ISO 527", "printed", "flat", "annealed", "")) == "ISO 527, printed, flat, annealed"
    assert K._wording(("", "", "", "", "")) == "test not named"
    assert K.compare(["nothing-here"])["error"] == "Not in the materials list: nothing-here."
    assert K.compare(["a"])["error"] == "Not in the materials list: a."
    pla = [p["id"] for p in K.load()["products"] if p["type"] == "pla"]
    assert K.compare(pla[:1])["error"] == "Choose at least two products to compare."
    assert K.compare(pla[:K.MAX_COMPARED + 1])["error"] == "Compare up to 8 products at a time."


def test_the_overlay_keeps_figures_and_ids():
    english = {"version": 1, "items": [{"id": "a", "name": "A", "min": 1, "kinds": ["x"]}, {"id": "b", "name": "B"}],
               "pair": [["k", "Words"]], "list": ["one", "two"]}
    words = {"version": 2, "items": [{"id": "b", "name": "Б"}, {"id": "zz", "name": "?"}, {"id": "a", "min": 9, "kinds": ["y"]}],
             "pair": [["k", "Слова"]], "list": ["один"]}
    laid = K.overlay(english, words)
    assert laid == {"version": 1, "items": [{"id": "a", "name": "A", "min": 1, "kinds": ["y"]}, {"id": "b", "name": "Б"}],
                    "pair": [["k", "Слова"]], "list": ["one", "two"]}


# ------------------------------------------------------------------ every id it uses is there
def test_every_message_id_is_in_the_catalogues():
    with open(K.__file__, encoding="utf-8") as f:
        source = f.read()
    ids = set(re.findall(r'i18n\.t\("([a-z0-9_.]+)"', source))
    for kind, words in (("specimen", K._SPECIMEN_WORDS), ("direction", K._DIRECTION_WORDS), ("state", K._STATE_WORDS)):
        ids |= {f"engine.knowledge.{kind}.{w}" for w in words.values()}
    with open(os.path.join(FOLDER, "..", "..", "..", "ui", "js", "knowledge.js"), encoding="utf-8") as f:
        ids |= set(re.findall(r"'(kn\.(?:specimen|state|choice)\.[a-z_]+)'", f.read()))
    english, russian = i18n.catalogue("en"), i18n.catalogue("ru")
    assert len(ids) > 30
    for key in sorted(ids):
        assert key in english, key
        assert key in russian, key
        text = russian[key] if isinstance(russian[key], str) else " ".join(russian[key].values())
        assert CYRILLIC.search(text), key
    # English says exactly the data's own word, so the English window is as it was.
    for value, word in K._SPECIMEN_WORDS.items():
        assert english[f"engine.knowledge.specimen.{word}"] == value
        assert english[f"kn.specimen.{word}"] == value
    for value, word in K._STATE_WORDS.items():
        assert english[f"engine.knowledge.state.{word}"] == value
        assert english[f"kn.state.{word}"] == value
    for value, word in K._DIRECTION_WORDS.items():
        assert english[f"engine.knowledge.direction.{word}"] == value
    for value in ("not needed", "recommended", "required", "works", "with limits", "not supported"):
        assert english[f"kn.choice.{value.replace(' ', '_')}"] == value
