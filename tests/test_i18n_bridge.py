"""The window's language through the bridge: choosing one brings its words with it, so the
page can keep them and write its first text in that language at the next start."""
import json
from pathlib import Path

from app import AppApi
from engine import i18n
from engine.service import MeshService

ROOT = Path(__file__).resolve().parents[1]


def test_choosing_russian_brings_its_words_for_the_next_start():
    api = AppApi(MeshService(autosave=False))
    try:
        res = api.set_language("ru")
        assert res["success"] is True and res["next"] == "ru"
        russian = json.loads((ROOT / "ui" / "locales" / "ru.json").read_text(encoding="utf-8"))
        assert res["catalogue"] == russian, "the whole Russian catalogue, for the page to keep"
        back = api.set_language("en")
        assert back["next"] == "en" and back["catalogue"] == {}, "English: the page has it already"
    finally:
        i18n.save_choice("")
        i18n.set_language("en")


def test_the_page_keeps_the_words_and_uses_them_before_the_engine_answers():
    page = (ROOT / "ui" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "localStorage.getItem(KEPT)" in page and "remember(res.language, res.catalogue)" in page
    app = (ROOT / "ui" / "js" / "app.js").read_text(encoding="utf-8")
    assert "remember(res.next, res.catalogue)" in app, "About's Language box keeps the chosen words"
