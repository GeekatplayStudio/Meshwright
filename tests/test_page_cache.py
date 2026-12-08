"""
After an update the window runs the new page files, not cached copies of the old ones.

The web view's profile is kept between runs so the panels remember their choices, and
the HTTP cache is kept with it. The local server sends no caching instructions, so a
script seen last week could be treated as fresh: a test window ran the new index.html
with the old colour.js, and the new controls did nothing.
"""
import os
import time

import app


def _profile(tmp_path):
    storage = tmp_path / "webview"
    for parts in app._PAGE_CACHES:
        folder = storage.joinpath(*parts)
        folder.mkdir(parents=True)
        (folder / "old-colour.js").write_text("stale")
    keep = storage / "EBWebView" / "Default" / "Local Storage"
    keep.mkdir(parents=True)
    (keep / "choices").write_text("the panels' choices")
    return storage, keep


def _ui(tmp_path):
    ui = tmp_path / "ui"
    (ui / "js").mkdir(parents=True)
    (ui / "index.html").write_text("<html>")
    (ui / "js" / "colour.js").write_text("new")
    return ui


def test_changed_page_files_clear_the_cache_and_keep_the_choices(tmp_path):
    storage, keep = _profile(tmp_path)
    ui = _ui(tmp_path)

    assert app._forget_stale_page_cache(str(storage), str(ui)) is True

    for parts in app._PAGE_CACHES:
        assert not storage.joinpath(*parts).exists(), parts
    assert (keep / "choices").read_text() == "the panels' choices", "remembered choices must survive"


def test_the_same_files_leave_the_cache_alone(tmp_path):
    storage, _ = _profile(tmp_path)
    ui = _ui(tmp_path)
    app._forget_stale_page_cache(str(storage), str(ui))
    cache = storage.joinpath(*app._PAGE_CACHES[0])
    cache.mkdir(parents=True)
    (cache / "fresh.js").write_text("cached this run")

    assert app._forget_stale_page_cache(str(storage), str(ui)) is False
    assert (cache / "fresh.js").exists(), "an unchanged page keeps its cache, so starting stays quick"


def test_an_edited_file_or_a_new_version_counts_as_changed(tmp_path, monkeypatch):
    storage, _ = _profile(tmp_path)
    ui = _ui(tmp_path)
    app._forget_stale_page_cache(str(storage), str(ui))
    before = app._page_files_stamp(str(ui))

    later = time.time() + 120
    os.utime(ui / "js" / "colour.js", (later, later))
    assert app._page_files_stamp(str(ui)) != before

    monkeypatch.setattr(app, "__version__", "99.0.0")
    assert app._page_files_stamp(str(ui)).startswith("99.0.0 ")


def test_a_missing_profile_is_not_an_error(tmp_path):
    ui = _ui(tmp_path)
    assert app._forget_stale_page_cache(str(tmp_path / "nothing-yet"), str(ui)) is True
