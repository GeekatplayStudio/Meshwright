"""
The window's words in other languages (engine/i18n.py, ui/locales/*.json, ui/js/i18n.js).

The catalogues are checked against each other: the same ids in every language, the same
placeholders in each message, every plural form Russian needs, and every id the code asks
for present in English. A gap there would show the person an id, or a sentence with a
hole in it, only in the language nobody here reads every day.
"""
import json
import os
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from engine import i18n
from engine.service import ServiceError

ROOT = Path(__file__).resolve().parent.parent
LOCALES = ROOT / "ui" / "locales"
KEY = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
FORMS = {"en": {"one", "other"}, "ru": {"one", "few", "many", "other"}}
NBSP = "\u00a0"


def _load(lang):
    with open(LOCALES / f"{lang}.json", encoding="utf-8") as handle:
        return json.load(handle)


def _placeholders(entry):
    texts = entry.values() if isinstance(entry, dict) else [entry]
    return {name for text in texts for name in PLACEHOLDER.findall(text)}


# ---------------------------------------------------------------- the catalogues

def test_every_language_has_a_catalogue_and_english_is_the_default():
    assert i18n.DEFAULT == "en"
    for lang in i18n.LANGUAGES:
        assert (LOCALES / f"{lang}.json").is_file(), lang
        raw = (LOCALES / f"{lang}.json").read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{lang}.json: no byte-order mark"


def test_the_catalogues_have_the_same_ids_and_valid_ones():
    en = _load("en")
    for lang in i18n.LANGUAGES:
        found = _load(lang)
        assert set(found) == set(en), f"{lang}: missing {set(en) - set(found)}, extra {set(found) - set(en)}"
        for key, entry in found.items():
            assert KEY.match(key), f"{lang}: {key!r} is not a flat dotted id"
            assert isinstance(entry, (str, dict)), f"{lang}: {key}"
            assert isinstance(entry, dict) == isinstance(en[key], dict), f"{lang}: {key} is a plural in one only"


def test_each_message_has_the_same_placeholders_in_every_language():
    en = _load("en")
    for lang in i18n.LANGUAGES:
        for key, entry in _load(lang).items():
            assert _placeholders(entry) == _placeholders(en[key]), f"{lang}: {key}"


def test_every_plural_has_the_forms_its_language_needs():
    en = _load("en")
    for lang, forms in FORMS.items():
        for key, entry in _load(lang).items():
            if not isinstance(entry, dict):
                continue
            assert set(entry) == forms, f"{lang}: {key} has {sorted(entry)}, needs {sorted(forms)}"
            assert all(isinstance(text, str) and text for text in entry.values()), f"{lang}: {key}"
            # English "one" is only ever 1, so it may say "one model"; Russian "one" is also
            # 21, 31, 101: every Russian form needs what English "other" has.
            other = set(PLACEHOLDER.findall(en[key]["other"]))
            for form, text in entry.items():
                have = set(PLACEHOLDER.findall(text))
                if lang == "en" and form == "one":
                    assert have <= other, f"en: {key}.one"
                else:
                    assert have == other, f"{lang}: {key}.{form} has {sorted(have)}, needs {sorted(other)}"


def _sources():
    yield from (ROOT / "ui" / "js").glob("*.js")
    yield from (ROOT / "engine").rglob("*.py")
    yield ROOT / "app.py"
    yield ROOT / "mcp_server.py"


# t('id'), t("id"), i18n.t('id'), meshwrightI18n.t('id'), _i18n.t("id")
USED = re.compile(r"(?<![\w$])t\(\s*(['\"])([^'\"\n]+)\1")


def test_every_id_the_code_asks_for_is_in_english():
    en = _load("en")
    missing = []
    for path in _sources():
        for match in USED.finditer(path.read_text(encoding="utf-8")):
            if match.group(2) not in en:
                missing.append(f"{path.relative_to(ROOT)}: {match.group(2)}")
    assert not missing, missing


class _Tagged(HTMLParser):
    """Every element of index.html with a data-i18n* attribute, its own text, and whether it holds others."""
    VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found, self.open = [], []          # open: (tag, item or None), outermost first

    def handle_starttag(self, tag, attrs):
        for _, item in self.open:
            if item is not None:
                item["children"] = True
        attrs = dict(attrs)
        item = None
        if any(k.startswith("data-i18n") for k in attrs):
            item = {"attrs": attrs, "text": "", "children": False}
            self.found.append(item)
        if tag not in self.VOID:
            self.open.append((tag, item))

    def handle_endtag(self, tag):
        # Up to the element it closes: an end tag the page leaves out closes with its parent.
        for at in range(len(self.open) - 1, -1, -1):
            if self.open[at][0] == tag:
                del self.open[at:]
                return

    def handle_data(self, data):
        for _, item in self.open:
            if item is not None:
                item["text"] += data


def test_tagged_text_in_the_page_is_the_english_catalogue():
    """
    The page is left as written in English, so what is written there must be what
    en.json says, or English and the fallback would differ. data-i18n replaces an
    element's content whole, so it goes only on an element that holds nothing but text.
    """
    en = _load("en")
    page = _Tagged()
    page.feed((ROOT / "ui" / "index.html").read_text(encoding="utf-8"))
    wrong = []
    for item in page.found:
        attrs = item["attrs"]
        for attr, target in (("data-i18n", None), ("data-i18n-title", "title"),
                             ("data-i18n-placeholder", "placeholder"), ("data-i18n-aria-label", "aria-label")):
            key = attrs.get(attr)
            if key is None:
                continue
            if key not in en or not isinstance(en[key], str):
                wrong.append(f"{attr}={key!r}: not a plain message in en.json")
                continue
            if target is None:
                if item["children"]:
                    wrong.append(f"{attr}={key!r}: the element holds other elements")
                elif " ".join(item["text"].split()) != en[key]:
                    wrong.append(f"{attr}={key!r}: the page says {item['text'].strip()!r}")
            elif attrs.get(target) != en[key]:
                wrong.append(f"{attr}={key!r}: {target} is {attrs.get(target)!r}")
    assert not wrong, wrong


class _Untagged(HTMLParser):
    """
    The words in index.html's <body> that no data-i18n covers: each text node with a
    letter in it, outside scripts, styles and drawings, and each title, placeholder and
    aria-label with no data-i18n-* of its own. Text that only scripts replace counts as
    well: it is still English until the scripts that write it speak the language.
    """
    VOID = _Tagged.VOID
    SKIP = frozenset({"script", "style", "svg", "template", "noscript"})
    ATTRS = (("title", "data-i18n-title"), ("placeholder", "data-i18n-placeholder"), ("aria-label", "data-i18n-aria-label"))

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open, self.text, self.attrs, self.in_body = [], [], [], False   # open: (tag, tagged, skipped)

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.in_body = True
            return
        attrs = dict(attrs)
        if self.in_body and not any(skipped for _, _, skipped in self.open):
            for target, marker in self.ATTRS:
                value = attrs.get(target)
                if value and any(c.isalpha() for c in value) and marker not in attrs:
                    self.attrs.append(f"<{tag} {target}={value!r}>")
        if tag not in self.VOID:
            self.open.append((tag, "data-i18n" in attrs, tag in self.SKIP))

    def handle_endtag(self, tag):
        for at in range(len(self.open) - 1, -1, -1):
            if self.open[at][0] == tag:
                del self.open[at:]
                return

    def handle_data(self, data):
        if not self.in_body or not any(c.isalpha() for c in data):
            return
        if any(tagged or skipped for _, tagged, skipped in self.open):
            return
        self.text.append(" ".join(data.split()))


# The ratchet: how many of the page's words are not yet tagged for translation. Tag more
# and lower these to the new counts; they may never go up, so nothing new arrives in
# English only. (Phase 1a tagged the page's chrome, About, and every card's title; phase 1b
# the card bodies, the resource panel and the banners; phase 2 the dialogs. What is left is
# text the scripts write themselves, and names that stay as they are: Meshwright, the file
# formats, PLA and the like.)
UNTAGGED_TEXT = 65
UNTAGGED_ATTRS = 11


def test_the_untagged_words_in_the_page_only_ever_go_down():
    page = _Untagged()
    page.feed((ROOT / "ui" / "index.html").read_text(encoding="utf-8"))
    text, attrs = len(page.text), len(page.attrs)
    assert text <= UNTAGGED_TEXT, (
        f"{text - UNTAGGED_TEXT} more untagged text in index.html than before: give the new words a "
        f"data-i18n id, in en.json and ru.json. The last ones: {page.text[-5:]}")
    assert attrs <= UNTAGGED_ATTRS, (
        f"{attrs - UNTAGGED_ATTRS} more untagged tooltips or labels in index.html: give them a data-i18n-title "
        f"(or -placeholder, -aria-label) id. The last ones: {page.attrs[-5:]}")
    assert (text, attrs) == (UNTAGGED_TEXT, UNTAGGED_ATTRS), (
        f"fewer untagged words now, well done: lower UNTAGGED_TEXT to {text} and UNTAGGED_ATTRS to {attrs}")


# ---------------------------------------------------------------- plurals and numbers

# The same table as tests/test_i18n_logic.cjs, which checks Intl.PluralRules gives it.
RUSSIAN = [(0, "many"), (1, "one"), (2, "few"), (3, "few"), (4, "few"), (5, "many"), (10, "many"), (11, "many"),
           (12, "many"), (14, "many"), (15, "many"), (20, "many"), (21, "one"), (22, "few"), (25, "many"),
           (101, "one"), (111, "many"), (112, "many"), (122, "few"), (1001, "one"), (1.5, "other"), (0.5, "other"),
           (2.0, "few"), (-1, "one"), (-5, "many")]
ENGLISH = [(0, "other"), (1, "one"), (2, "other"), (11, "other"), (21, "other"), (1.0, "one"), (1.5, "other"), (-1, "one")]


def test_the_russian_plural_rule():
    for n, form in RUSSIAN:
        assert i18n.plural_form("ru", n) == form, n


def test_the_english_plural_rule():
    for n, form in ENGLISH:
        assert i18n.plural_form("en", n) == form, n
    assert i18n.plural_form("en", "many") == "other"


def test_numbers_in_english_are_pythons_own():
    for x, digits in ((1234.5, 1), (1234, 0), (0.4, 1), (1234567.891, 2), (-1234.5, 1), (0.125, 2), (2.5, 0)):
        assert i18n.number(x, digits, "en") == f"{x:,.{digits}f}"
    assert i18n.number(1234.5, 1, "en") == "1,234.5"


def test_numbers_in_russian():
    assert i18n.number(1234.5, 1, "ru") == f"1{NBSP}234,5"
    assert i18n.number(1234567.891, 1, "ru") == f"1{NBSP}234{NBSP}567,9"
    assert i18n.number(12, 0, "ru") == "12"
    assert i18n.number(0.4, 2, "ru") == "0,40"
    assert i18n.number(-1234.5, 1, "ru") == f"-1{NBSP}234,5"


def test_units_and_percent():
    assert i18n.mm(0.4) == "0.4 mm"
    assert i18n.percent(12.34, 1) == "12.3%"
    i18n.set_language("ru")
    assert i18n.mm(1234.5) == f"1{NBSP}234,5{NBSP}мм"
    assert i18n.percent(12.34, 1) == f"12,3{NBSP}%"


# ---------------------------------------------------------------- t()

def test_tests_run_in_english():
    assert i18n.language() == "en"
    assert os.environ.get("MESHWRIGHT_LANG") == "en"
    assert i18n.t("count.models", count=1) == "1 model"
    assert i18n.t("count.models", count=5) == "5 models"
    assert i18n.t("language.label") == "Language"


def test_russian_messages_and_plurals():
    i18n.set_language("ru")
    assert [i18n.t("count.models", count=n) for n in (1, 2, 5, 11, 21, 22, 1.5)] == [
        "1 модель", "2 модели", "5 моделей", "11 моделей", "21 модель", "22 модели", "1.5 модели"]
    assert i18n.t("count.models", count=1234) == "1234 модели"
    assert i18n.t("count.models", count=1235) == "1235 моделей"


def test_falls_back_to_english_then_to_the_id(monkeypatch):
    monkeypatch.setitem(i18n._catalogues, "ru", {"common.ok": "Хорошо"})
    i18n.set_language("ru")
    assert i18n.t("common.ok") == "Хорошо"
    assert i18n.t("common.cancel") == "Cancel"
    assert i18n.t("count.parts", count=3) == "3 parts", "English's own plural rule for an English message"
    assert i18n.t("no.such.message", name="x") == "no.such.message"


def test_placeholders():
    assert i18n.t("format.mm", value="0.4") == "0.4 mm"
    assert i18n.t("format.mm") == "{value} mm", "a placeholder not given stays, rather than vanishing"
    assert i18n.t("format.mm", value=3, extra="ignored") == "3 mm"
    assert i18n.t("count.models") == "{count} models", "no count: the general form"
    assert i18n.t("count.models", count=True) == "True models", "a yes/no is not a count"


def test_set_language_keeps_helpers_in_step():
    assert i18n.set_language("ru") == "ru"
    assert os.environ["MESHWRIGHT_LANG"] == "ru"
    assert i18n.set_language("ru-RU") == "ru"
    assert i18n.set_language("fr") == "en", "a language Meshwright does not speak: English"
    assert i18n.set_language(None) == "en"
    assert os.environ["MESHWRIGHT_LANG"] == "en"
    i18n.set_language("ru", export=False)
    assert os.environ["MESHWRIGHT_LANG"] == "en"


def test_a_missing_catalogue_still_says_something(monkeypatch):
    monkeypatch.setattr(i18n, "_catalogues", {})
    monkeypatch.setattr(i18n, "_read", lambda lang: {})
    assert i18n.t("count.models", count=2) == "count.models"


# ---------------------------------------------------------------- choosing the language

@pytest.fixture
def own_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path / "Meshwright" / "settings.json"


def test_the_choice_is_kept_and_wins_over_windows(own_settings, monkeypatch):
    monkeypatch.setattr(i18n, "system_language", lambda: "ru")
    assert i18n.saved_choice() == "" and i18n.startup_language() == "ru"
    assert i18n.save_choice("en") == "en"
    assert json.loads(own_settings.read_text(encoding="utf-8"))["language"] == "en"
    assert i18n.startup_language() == "en"
    assert i18n.save_choice("auto") == ""
    assert "language" not in json.loads(own_settings.read_text(encoding="utf-8"))
    assert i18n.startup_language() == "ru"
    own_settings.write_text(json.dumps({"language": "klingon"}), encoding="utf-8")
    assert i18n.saved_choice() == "", "a choice that is not a language: as Windows"


@pytest.mark.skipif(os.name != "nt", reason="the Windows display language")
def test_the_windows_display_language(monkeypatch):
    import ctypes
    kernel = ctypes.windll.kernel32
    for langid, lang in ((0x0419, "ru"), (0x0819, "ru"), (0x0409, "en"), (0x0407, "en"), (0x0422, "en")):
        monkeypatch.setattr(kernel, "GetUserDefaultUILanguage", lambda v=langid: v)
        assert i18n.system_language() == lang, hex(langid)


def test_the_bridge_reads_the_catalogue_and_keeps_a_choice(own_settings, monkeypatch):
    from app import AppApi
    from engine.service import MeshService
    monkeypatch.setattr(i18n, "system_language", lambda: "en")
    api = AppApi(MeshService(autosave=False))
    got = api.i18n()
    assert got["success"] and got["language"] == "en" and got["fallback"] == {}
    assert got["catalogue"]["count.models"]["one"] == "{count} model"
    assert got["choice"] == "" and got["next"] == "en"
    assert {"id": "ru", "name": "Русский"} in got["languages"]

    changed = api.set_language("ru")
    assert changed["success"] and changed["choice"] == "ru" and changed["next"] == "ru"
    assert changed["restart"] is True and changed["language"] == "en", "it waits for the next start"
    assert changed["message"] == "The new language is used the next time Meshwright starts."
    assert api.i18n()["language"] == "en" and api.i18n()["next"] == "ru"

    again = api.set_language("")
    assert again["choice"] == "" and again["restart"] is False and again["message"] == ""

    refused = api.set_language("fr")
    assert refused["success"] is False and "Русский" in refused["error"]

    i18n.set_language("ru")
    got = api.i18n()
    assert got["language"] == "ru" and got["catalogue"]["count.models"]["many"] == "{count} моделей"
    assert got["fallback"]["count.models"]["other"] == "{count} models"


# ---------------------------------------------------------------- errors

def test_a_service_error_can_say_which_message_it_is():
    plain = ServiceError("No model loaded.")
    assert str(plain) == "No model loaded." and plain.code is None and plain.params == {}
    coded = ServiceError("File not found: a.stl", code="error.file_not_found", params={"name": "a.stl"})
    assert str(coded) == "File not found: a.stl", "the words stay English for logs and the MCP server"
    assert coded.code == "error.file_not_found" and coded.params == {"name": "a.stl"}


def test_the_window_gets_the_code_beside_the_words():
    from app import _guarded

    class Fake:
        @_guarded
        def coded(self):
            raise ServiceError("Too big.", code="error.too_big", params={"size": 5})

        @_guarded
        def plain(self):
            raise ServiceError("Too big.")

    assert Fake().coded() == {"success": False, "error": "Too big.",
                              "error_code": "error.too_big", "error_params": {"size": 5}}
    assert Fake().plain() == {"success": False, "error": "Too big."}, "unchanged without a code"
