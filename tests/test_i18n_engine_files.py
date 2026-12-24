"""
The files group's engine words in Russian: opening, browsing, downloading, sending,
watching, batches, tabs coming back, putting models away, updating, joins, drops.

Each test asks a real code path in Russian and checks the words came back Russian (no
English left, no {placeholder} unfilled, no bare id), then in English and checks they
are exactly what they always were: the MCP server, the logs and every other test read
the English, so it may not move by a byte.
"""
import json
import os
import re
import sys
import urllib.error
from pathlib import Path

import pytest

from engine import i18n

ROOT = Path(__file__).resolve().parents[1]
CYRILLIC = re.compile(r"[А-Яа-яЁё]")

FILES = ["workspace.py", "park.py", "session_store.py", "model_loader.py", "blend_import.py", "_fbx_worker.py",
         "threemf.py", "browse.py", "fetch.py", "inbox.py", "watch.py", "batch.py", "_batch_worker.py",
         "updater.py", "update_helper.py", "resources.py", "quicklook.py", "connectors.py", "mcp_setup.py",
         "selftest.py", "dropped.py", "demo_model.py", "scene_parts.py", "preview.py", "preview_server.py",
         "runtime.py", "mp4_mux.py", "window_place.py", "settings.py", "atomic_file.py", "version.py",
         "texture/_xatlas_worker.py", "_quadriflow_worker.py", "__init__.py"]


# The id prefixes of these files (engine.<module>.), and nothing else that looks like one.
OURS = {"workspace", "park", "model_loader", "blend_import", "threemf", "browse", "fetch", "inbox", "watch",
        "batch", "batch_worker", "updater", "update_helper", "resources", "quicklook", "connectors",
        "mcp_setup", "dropped", "scene_parts", "mp4_mux", "preview_server"}


@pytest.fixture
def ru():
    i18n.set_language("ru")
    try:
        yield
    finally:
        i18n.set_language("en")


def russian(text: str) -> str:
    text = str(text)
    assert CYRILLIC.search(text), f"not Russian: {text!r}"
    assert "{" not in text, f"a placeholder left unfilled: {text!r}"
    assert "engine." not in text, f"a bare id instead of words: {text!r}"
    return text


# ---------------------------------------------------------------- the catalogue itself
def _catalogue(lang):
    with open(ROOT / "ui" / "locales" / f"{lang}.json", encoding="utf-8") as fh:
        return json.load(fh)


def _ids_used():
    """Every id these files ask for: the literal ones, and the ones built from a known set."""
    found = set()
    for name in FILES:
        text = (ROOT / "engine" / name).read_text(encoding="utf-8")
        found |= set(re.findall(r'i18n\.t\(\s*"(engine\.[A-Za-z0-9_.]+)"', text))
        # Ids handed on before they are looked up (_doing's fallback, the reasons' table).
        found |= {k for k in re.findall(r'"(engine\.[a-z_]+\.[A-Za-z0-9_.]+)"', text)
                  if k.split(".")[1] in OURS}
    from engine import update_helper, workspace
    found |= {f"engine.workspace.doing.{op}" for op in workspace._DOING}
    found |= {f"engine.update_helper.{key}" for key in update_helper.WORDS}
    found |= {f"engine.blend_import.{a}_{b}" for a in ("slow", "failed") for b in ("read", "open")}
    found |= {f"engine.updater.{a}_{b}" for a in ("timeout", "unreachable") for b in ("check", "download")}
    found |= {f"engine.threemf.where_{w}" for w in ("project", "meshwright")}
    found |= {f"engine.browse.place.{p}" for p in ("desktop", "documents", "downloads", "objects", "pictures")}
    found |= {f"engine.connectors.word.{w}.{f}" for w in ("pin", "dowel", "snap_pin", "ball_joint", "ball")
              for f in ("acc", "gen", "gen_pl", "nom")}
    return found


def test_every_id_these_files_use_is_in_both_catalogues():
    en, ru_ = _catalogue("en"), _catalogue("ru")
    used = _ids_used()
    assert len(used) > 400, "the scan found the ids"
    missing = sorted(k for k in used if k not in en or k not in ru_)
    assert not missing, missing


def test_every_russian_message_is_russian_and_fills_the_same_placeholders():
    en, ru_ = _catalogue("en"), _catalogue("ru")
    for key in _ids_used():
        a, b = en[key], ru_[key]
        forms_a = a.values() if isinstance(a, dict) else [a]
        forms_b = b.values() if isinstance(b, dict) else [b]
        wanted = set(re.findall(r"\{(\w+)\}", " ".join(forms_a)))
        words = re.search(r"[A-Za-z]", re.sub(r"\{\w+\}", "", " ".join(forms_a)))
        for text in forms_b:
            # "{what} on {name}" is "{what} ({name})" in Russian: no word of its own to say.
            assert CYRILLIC.search(text) or not words or key == "engine.workspace.job_on", (key, text)
            assert set(re.findall(r"\{(\w+)\}", text)) <= wanted | {"count"}, (key, text)
        if isinstance(b, dict):
            assert {"one", "few", "many", "other"} <= set(b), key


# ---------------------------------------------------------------- opening a model
def test_an_empty_model_file_is_refused_in_russian_and_in_the_old_english(tmp_path, ru):
    from engine.model_loader import UnreadableModel, load_model
    empty = tmp_path / "head.stl"
    empty.write_bytes(b"")
    with pytest.raises(UnreadableModel) as caught:
        load_model(str(empty))
    assert "head.stl" in russian(caught.value)
    i18n.set_language("en")
    with pytest.raises(UnreadableModel) as caught:
        load_model(str(empty))
    assert str(caught.value) == "head.stl is empty: it holds no model at all. Download or export it again."


def test_the_activity_log_reads_the_model_in_russian(tmp_path, ru):
    import trimesh

    from engine.model_loader import load_model
    path = tmp_path / "box.stl"
    trimesh.creation.box((10, 10, 10)).export(str(path))
    lines = []
    load_model(str(path), log=lambda text, *a, **k: lines.append(text))
    assert lines[0].startswith("Чтение box.stl (") and lines[0].endswith(" МБ)")
    assert any(line.startswith("Геометрия: треугольников — 12") for line in lines)
    for line in lines:
        russian(line)
    i18n.set_language("en")
    lines.clear()
    load_model(str(path), log=lambda text, *a, **k: lines.append(text))
    assert lines[0] == f"Reading box.stl ({os.path.getsize(path) / 1e6:.1f} MB)"
    assert any(line.startswith("Geometry: 12 faces, ") for line in lines)


def test_an_fbx_helper_message_is_passed_on_by_its_kind_not_its_english_words(ru):
    from engine.model_loader import FbxReaderCrashed, _fbx_failure
    said = _fbx_failure("C:/m/dragon.fbx", FbxReaderCrashed(i18n.t("engine.model_loader.fbx_crashed")))
    assert said.startswith("Не удалось открыть «dragon.fbx»: Модуль чтения FBX")
    assert said.count("Экспортируйте") == 1, "the helper's advice is not given twice"


# ---------------------------------------------------------------- the file browser
def test_sizes_read_in_russian_units_and_the_english_never_groups_thousands(ru):
    from engine.quicklook import size_text
    assert size_text(918 * 1024) == "918 КБ"
    assert size_text(int(2.5 * 1024 ** 2)) == "2,5 МБ"
    assert size_text(3 * 1024 ** 3) == "3,00 ГБ"
    assert size_text(2) == "2 байта" and size_text(5) == "5 байт"
    i18n.set_language("en")
    assert size_text(918 * 1024) == "918 KB"
    assert size_text(1500 * 1024 ** 2) == "1.46 GB"
    assert size_text(1023 * 1024 ** 2) == "1023.0 MB", "no thousands comma, as always"


def test_the_browser_says_a_missing_file_and_a_file_given_as_a_folder_in_russian(tmp_path, ru):
    from engine import browse, quicklook
    assert russian(quicklook.look(str(tmp_path / "gone.stl"))["note"]) == "Этого файла больше нет."
    a_file = tmp_path / "model.stl"
    a_file.write_text("solid x\nendsolid x\n")
    assert russian(browse.listing(str(a_file))["error"]) == "Это файл, а не папка."


def test_the_places_down_the_side_are_called_what_windows_calls_them(ru):
    from engine import browse
    labels = {f["label"] for f in browse.places()["folders"]}
    assert labels <= {"Рабочий стол", "Документы", "Загрузки", "Объемные объекты", "Изображения"}
    i18n.set_language("en")
    assert {f["label"] for f in browse.places()["folders"]} <= {"Desktop", "Documents", "Downloads",
                                                                "3D Objects", "Pictures"}


# ---------------------------------------------------------------- ZIPs, links, sending, watching
def test_a_zip_of_several_models_asks_which_in_russian_with_the_right_plural(ru):
    from engine.fetch import ChooseModel, pick
    found = {"models": [{"name": f"m{i}.stl", "path": f"C:/z/m{i}.stl"} for i in range(5)]}
    with pytest.raises(ChooseModel) as caught:
        pick(found)
    assert russian(caught.value).startswith("В ZIP 5 моделей: m0.stl")
    found["models"] = found["models"][:2]
    with pytest.raises(ChooseModel) as caught:
        pick(found)
    assert str(caught.value).startswith("В ZIP 2 модели:")
    i18n.set_language("en")
    with pytest.raises(ChooseModel) as caught:
        pick(found)
    assert str(caught.value) == "The ZIP holds 2 models: m0.stl, m1.stl. Say which one to open."


def test_a_link_that_is_not_the_web_is_refused_in_russian(ru):
    from engine.fetch import FetchError, download
    with pytest.raises(FetchError) as caught:
        download("ftp://example.com/model.stl")
    assert "«Открыть»" in russian(caught.value)


def test_sending_a_missing_or_empty_file_is_explained_in_russian(tmp_path, ru):
    from engine import inbox
    from engine.validation import ValidationError
    with pytest.raises(ValidationError) as caught:
        inbox.check_model("")
    russian(caught.value)
    empty = tmp_path / "empty.glb"
    empty.write_bytes(b"")
    with pytest.raises(ValidationError) as caught:
        inbox.check_model(str(empty))
    assert russian(caught.value).startswith("empty.glb пустой (0 байт).")
    assert "«Следить за папкой…»" in russian(inbox.off_message())


def test_watching_a_folder_that_is_not_there_is_refused_in_russian(tmp_path, ru):
    from engine import watch
    from engine.validation import ValidationError
    with pytest.raises(ValidationError) as caught:
        watch.check_folder(str(tmp_path / "nowhere"))
    assert russian(caught.value).startswith("Папки ")
    assert "«Открыть», затем «Следить за папкой…»" in russian(watch.elsewhere_message("D:/models"))


def test_models_left_out_of_a_drop_are_counted_in_russian(ru):
    from engine.dropped import MAX_OPEN, sort_dropped
    paths = [f"C:/m/{i}.stl" for i in range(MAX_OPEN + 3)]
    note = sort_dropped(paths)["note"]
    assert russian(note["title"]) == "Ещё 3 модели не открыты"
    russian(note["body"])
    note = sort_dropped(["C:/m/a.stl"], without_path=["b.glb"])["note"]
    assert russian(note["body"]).endswith("Откройте его через «Открыть».")
    i18n.set_language("en")
    note = sort_dropped(["C:/m/a.stl"], without_path=["b.glb"])["note"]
    assert note == {"title": "Could not open b.glb",
                    "body": "Windows did not say where it is saved, so only the other model opens. "
                            "Use Open model for it."}


# ---------------------------------------------------------------- tabs, putting away, coming back
def test_models_that_came_back_are_counted_with_russian_plurals(ru):
    from engine.workspace import _restored_words
    assert _restored_words({"restored": 1, "reason": "quit"}) == "1 модель вернулась с прошлого раза."
    assert _restored_words({"restored": 3, "reason": "update"}) == "3 модели вернулись после обновления."
    assert _restored_words({"restored": 5, "reason": "quit"}).startswith("5 моделей вернулись")
    crash = _restored_words({"restored": 2, "reason": "crash",
                             "skipped": [{"name": "a.stl", "why": i18n.t("engine.workspace.copy_missing")}]})
    russian(crash)
    i18n.set_language("en")
    assert _restored_words({"restored": 1, "reason": "quit"}) == "1 model came back from last time."
    assert _restored_words({"restored": 2, "reason": "crash",
                            "skipped": [{"name": "a.stl", "why": "its saved copy is missing."}]}) == (
        "Meshwright did not close properly last time: 2 models came back as they were when it stopped. "
        "a.stl could not be brought back: its saved copy is missing.")


def test_the_queued_notice_names_the_cards_in_russian(ru):
    from engine.workspace import _doing, queued_words
    title, body = queued_words(_doing("repair", "engine.workspace.this_job"), "b.stl",
                               _doing("retopo", "engine.workspace.another_job"), "a.stl")
    assert title == "В очереди: Починка — b.stl"
    assert body == "Начнётся само, как только закончится Упрощение (a.stl)."
    assert _doing("no_such_job", "engine.workspace.another_job") == "другая задача"


def test_a_folder_that_was_never_put_away_says_so_in_russian(tmp_path, ru):
    from engine.park import BundleError, read_bundle
    with pytest.raises(BundleError) as caught:
        read_bundle(str(tmp_path))
    assert russian(caught.value) == "её не успели убрать на диск полностью"


# ---------------------------------------------------------------- batches
def test_a_batch_describes_its_work_in_russian():
    from engine.batch import BatchRunner
    options = {"slivers": True, "reduce": "percent", "reduce_value": 12.5, "quads": False, "format": "same"}
    assert BatchRunner._describe(options) == "repair, small triangles, keep 12.5% of triangles, save in the same format"
    i18n.set_language("ru")
    try:
        said = BatchRunner._describe(options)
    finally:
        i18n.set_language("en")
    assert said == "починка, мелкие треугольники, оставить 12,5 % треугольников, сохранить в том же формате"


def test_the_batch_helper_finds_the_state_line_and_the_repair_advice_whatever_the_language(ru):
    from engine import _batch_worker as W
    assert W._STATE_LINE.match("State #3 (repair): Ready (score 92), 1,204 faces")
    assert W._STATE_LINE.match("Состояние №3 (repair): готово")
    assert not W._STATE_LINE.match("Модель не замкнута (3 открытых ребра)")
    advice = W._repair_advice()
    assert advice[0] == "Run Repair before exporting."


# ---------------------------------------------------------------- updating
def test_closing_to_update_is_explained_in_russian_with_plurals(ru):
    from engine import updater as U
    russian(U.closing_words("9.9.9", True))
    assert "Ваши 3 открытые модели" in U.closing_words("9.9.9", 3)
    assert "Ваши 5 открытых моделей" in U.closing_words("9.9.9", 5)
    i18n.set_language("en")
    assert U.closing_words("9.9.9", 3) == (
        "Meshwright will close to install version 9.9.9, and start again by itself. Your 3 open models are kept "
        "as they are, with their colours, textures and undo history, and come back in their tabs when "
        "Meshwright starts again.")


def test_a_network_failure_is_explained_in_russian_and_in_the_old_english(ru):
    from engine import updater as U
    exc = urllib.error.URLError(TimeoutError("timed out"))
    said = U.explain_network_error(exc, "download")
    assert "скачать обновление" in russian(said) and U.RELEASES_PAGE in said
    i18n.set_language("en")
    assert U.explain_network_error(exc) == (
        "GitHub did not answer in time, so Meshwright could not check for updates. Try again in a minute. "
        f"You can also look yourself: {U.RELEASES_PAGE}")


def test_the_update_helper_speaks_the_words_it_is_handed_and_english_without_them(tmp_path):
    from engine import update_helper as H
    i18n.set_language("ru")
    try:
        words = {key: i18n.t(f"engine.update_helper.{key}") for key in H.WORDS}
    finally:
        i18n.set_language("en")
    root, new = tmp_path / "app", tmp_path / "new"
    root.mkdir()
    new.mkdir()
    plan = {"root": str(root), "new_dir": str(new), "backup_dir": str(tmp_path / "backup"), "pid": 0,
            "version": "9.9.9", "from_version": "1.0.0", "log": None, "result": None,
            "package": False, "relaunch": False, "words": words}
    said = H.run(plan, wait=lambda pid: True)
    assert not said["ok"]
    assert russian(said["message"]).startswith("Обновление до версии 9.9.9 не завершилось. Скачанное обновление пустое.")
    del plan["words"]
    said = H.run(plan, wait=lambda pid: True)
    assert said["message"] == ("The update to 9.9.9 did not finish. The downloaded update is empty. Nothing was "
                               "changed. Meshwright was put back to 1.0.0.")


# ---------------------------------------------------------------- joins and the machine
def test_a_join_that_does_not_fit_names_the_join_in_the_right_russian_case(ru):
    from engine import connectors as CON
    assert russian(CON.too_narrow(1.2, "snap pin")).endswith("или режьте без штифтов-защёлок.")
    assert "для шара 4 мм" in CON.too_narrow(1.2, "ball joint")
    russian(CON.NO_KEY)
    i18n.set_language("en")
    assert CON.too_narrow(1.2, "pin") == ("The cut face is too narrow for a pin of 2 mm with 1.2 mm of wall round "
                                          "it. Move the cut to a thicker place, or cut without pins.")
    assert CON.NO_KEY.startswith("There is no room for a second, smaller key pin")


def test_a_measurement_this_computer_cannot_give_says_why_in_russian(ru):
    from engine import resources as R
    assert russian(R.NO_GPU_COUNTERS).startswith("Windows не сообщает")
    i18n.set_language("en")
    assert R.NO_GPU_COUNTERS.startswith("Windows is not reporting graphics card use")


def test_the_update_helper_carries_no_word_the_catalogue_lacks():
    from engine import update_helper as H
    en = _catalogue("en")
    for key, text in H.WORDS.items():
        assert en[f"engine.update_helper.{key}"] == text, key


def test_these_files_are_importable_in_a_fresh_russian_process(tmp_path):
    """A helper process inherits MESHWRIGHT_LANG: its words must come out Russian from the start."""
    import subprocess
    code = ("from engine import inbox, watch\n"
            "from engine.validation import ValidationError\n"
            "try:\n    inbox.check_model('')\nexcept ValidationError as e:\n    print(e)\n")
    env = dict(os.environ, MESHWRIGHT_LANG="ru", PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True,
                         text=True, encoding="utf-8", timeout=120)
    assert russian(out.stdout.strip()) == "Файл не указан. Пришлите путь к файлу модели."


def test_no_message_is_filled_with_a_value_called_key():
    """i18n.t's own first argument is `key`: a placeholder of that name ends in a TypeError, not words."""
    for name in FILES:
        text = (ROOT / "engine" / name).read_text(encoding="utf-8")
        assert not re.search(r"i18n\.t\([^()]*\bkey=", text), name


def test_a_step_whose_files_are_gone_is_refused_in_russian(tmp_path, ru):
    from engine.park import BundleError, ParkStore
    store = ParkStore(str(tmp_path), lambda *a, **k: None, owned=False)
    with pytest.raises(BundleError) as caught:
        store._load("g9.vertices")
    assert russian(caught.value).startswith("не удалось прочитать g9.vertices (")
