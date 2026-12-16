"""
The history the Open dialog lands on: the models worked on, the files saved from
Meshwright, and a picture of each.

What is held to here is what a person would notice going wrong: a file opened
twice listed twice, a list that grows for ever, a moved file that breaks the
dialog instead of saying where it went, a save made by a batch fix appearing as
if they had made it, a picture of one model on the card of another, and an
upgrade that loses the list they had.
"""
import base64
import io
import json
import os
import tempfile
import time

import pytest
from PIL import Image

from engine import browse


@pytest.fixture(autouse=True)
def own_appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "models"
    root.mkdir()
    for name in ("a.stl", "b.glb", "c.obj"):
        (root / name).write_bytes(b"x" * 10)
    return root


def jpeg(colour=(200, 120, 40)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (32, 24), colour).save(buf, format="JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def names(group):
    return [e["name"] for e in browse.history()[group]]


def thumbs_on_disk():
    return sorted(os.listdir(browse.thumbs_dir()))


# ------------------------------------------------------------------ opened
def test_opened_models_come_back_newest_first_with_when_and_size(folder):
    browse.remember(str(folder / "a.stl"))
    browse.remember(str(folder / "b.glb"))
    opened = browse.history()["opened"]
    assert [e["name"] for e in opened] == ["b.glb", "a.stl"]
    assert all(abs(e["when"] - time.time()) < 60 for e in opened)
    assert opened[0]["size"] == 10 and opened[0]["size_text"] == "10 bytes"
    assert opened[0]["folder"] == str(folder)
    assert opened[0]["missing"] is False


def test_opening_the_same_model_again_moves_it_to_the_top_once(folder):
    for name in ("a.stl", "b.glb", "c.obj", "a.stl"):
        browse.remember(str(folder / name))
    assert names("opened") == ["a.stl", "c.obj", "b.glb"]


def test_the_same_file_named_differently_is_still_one_entry(folder):
    browse.remember(str(folder / "a.stl"))
    browse.remember(str(folder / "sub" / ".." / "a.stl"))
    if os.name == "nt":
        browse.remember(str(folder / "A.STL"))
    assert len(browse.history()["opened"]) == 1


def test_the_history_of_opened_models_is_capped(folder, monkeypatch):
    monkeypatch.setattr(browse, "MAX_OPENED", 3)
    for n in range(6):
        path = folder / f"m{n}.stl"
        path.write_bytes(b"x")
        browse.remember(str(path))
    assert names("opened") == ["m5.stl", "m4.stl", "m3.stl"]


def test_a_moved_model_stays_listed_and_says_so(folder):
    browse.remember(str(folder / "a.stl"))
    browse.remember(str(folder / "b.glb"))
    (folder / "a.stl").unlink()
    opened = {e["name"]: e for e in browse.history()["opened"]}
    assert opened["a.stl"]["missing"] is True
    assert opened["a.stl"]["size"] is None and opened["a.stl"]["picture"] == ""
    assert opened["b.glb"]["missing"] is False


def test_the_old_recent_list_still_works_where_it_did(folder):
    """recent_files() and its own cap are unchanged: older code paths rely on them."""
    browse.remember(str(folder / "a.stl"))
    browse.remember(str(folder / "b.glb"))
    assert [f["name"] for f in browse.recent_files()] == ["b.glb", "a.stl"]
    with open(browse.state_file(), encoding="utf-8") as f:
        state = json.load(f)
    assert state["recent"] == [str(folder / "b.glb"), str(folder / "a.stl")], \
        "an older Meshwright reading this file must still find its list"


def test_a_file_meshwright_wrote_for_itself_is_not_in_the_history_nor_the_folder_to_start_in(folder, monkeypatch, tmp_path):
    """A fit test strip is opened from a scratch folder, which is gone one day."""
    temp = tmp_path / "temp"
    scratch = temp / "meshwright-fit-ab12" / "1"
    scratch.mkdir(parents=True)
    (scratch / "Fit test - pin.stl").write_bytes(b"x")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(temp))
    browse.remember(str(folder / "a.stl"))
    browse.remember(str(scratch / "Fit test - pin.stl"))
    assert names("opened") == ["a.stl"]
    assert [f["name"] for f in browse.recent_files()] == ["a.stl"]
    assert browse.places()["start"] == str(folder)
    # Their own file in the temporary folder is theirs, whatever it is called.
    (temp / "meshwright-model.stl").write_bytes(b"x")
    browse.remember(str(temp / "meshwright-model.stl"))
    assert names("opened") == ["meshwright-model.stl", "a.stl"]


def test_models_out_of_a_zip_or_from_a_link_are_still_remembered(folder):
    """They are kept in Meshwright's own folders, which are not scratch: the ZIP, or the download itself."""
    import zipfile

    from engine import fetch
    zipped = folder / "pack.zip"
    with zipfile.ZipFile(zipped, "w") as z:
        z.writestr("figure/bust.stl", b"solid x\nendsolid x\n" * 10)
    inside = fetch.unpack(str(zipped))["models"][0]["path"]
    browse.remember(*fetch.source_of(inside))
    linked = os.path.join(fetch.downloads_folder(), "one", "robot.stl")
    os.makedirs(os.path.dirname(linked))
    with open(linked, "wb") as f:
        f.write(b"x")
    browse.remember(*fetch.source_of(linked))
    assert names("opened") == ["robot.stl", "pack.zip"]


# ------------------------------------------------------------------ upgrading
def test_a_browser_json_from_before_the_history_is_read_as_the_history(folder):
    with open(browse.state_file(), "w", encoding="utf-8") as f:
        json.dump({"recent": [str(folder / "c.obj"), str(folder / "a.stl")], "folder": str(folder)}, f)
    opened = browse.history()["opened"]
    assert [e["name"] for e in opened] == ["c.obj", "a.stl"]
    assert all(e["when"] is None for e in opened), "no time was ever recorded; none is invented"
    assert browse.history()["saved"] == []
    assert browse.places()["history_count"] == 2


def test_opening_after_an_upgrade_keeps_the_older_entries(folder):
    with open(browse.state_file(), "w", encoding="utf-8") as f:
        json.dump({"recent": [str(folder / "c.obj"), str(folder / "a.stl")]}, f)
    browse.remember(str(folder / "b.glb"))
    opened = browse.history()["opened"]
    assert [e["name"] for e in opened] == ["b.glb", "c.obj", "a.stl"]
    assert opened[0]["when"] is not None and opened[1]["when"] is None


def test_damaged_entries_are_skipped_not_fatal(folder):
    with open(browse.state_file(), "w", encoding="utf-8") as f:
        json.dump({"opened": [42, {"no": "path"}, {"path": str(folder / "a.stl"), "when": "soon"}],
                   "saved": "not a list"}, f)
    got = browse.history()
    assert [e["name"] for e in got["opened"]] == ["a.stl"]
    assert got["opened"][0]["when"] is None
    assert got["saved"] == []


# ------------------------------------------------------------------ saved
def test_a_save_is_remembered_with_its_format_and_where_it_came_from(folder):
    browse.remember_save(str(folder / "out.3mf"), "3mf", source=str(folder / "a.stl"))
    (folder / "out.3mf").write_bytes(b"y" * 20)
    saved = browse.history()["saved"]
    assert len(saved) == 1
    assert saved[0]["name"] == "out.3mf" and saved[0]["format"] == "3MF"
    assert saved[0]["source_name"] == "a.stl"
    assert saved[0]["size"] == 20


def test_saves_are_newest_first_without_repeats_and_capped(folder, monkeypatch):
    monkeypatch.setattr(browse, "MAX_SAVED", 2)
    for name in ("one.stl", "two.stl", "one.stl", "three.stl"):
        browse.remember_save(str(folder / name), "stl")
    assert names("saved") == ["three.stl", "one.stl"]


def test_meshwrights_own_scratch_files_are_not_remembered(folder):
    scratch = os.path.join(tempfile.gettempdir(), "meshwright-batch-abc", "out", "fixed.stl")
    browse.remember_save(scratch, "stl")
    assert browse.history()["saved"] == []
    browse.remember_save(str(folder / "kept.stl"), "stl")
    assert names("saved") == ["kept.stl"]


def test_a_save_that_cannot_be_written_down_does_not_raise(folder, tmp_path, monkeypatch):
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("a file standing where the folder should be")
    monkeypatch.setenv("LOCALAPPDATA", str(blocked))
    browse.remember_save(str(folder / "x.stl"), "stl")          # must not raise
    assert browse.history() == {"opened": [], "saved": []}


# ------------------------------------------------------------------ forgetting
def test_forgetting_one_entry_leaves_the_rest_and_the_file(folder):
    browse.remember(str(folder / "a.stl"))
    browse.remember(str(folder / "b.glb"))
    browse.remember_save(str(folder / "a.stl"), "stl")
    assert browse.forget(str(folder / "a.stl"), "opened") == 1
    assert names("opened") == ["b.glb"]
    assert names("saved") == ["a.stl"], "forgetting the opened card leaves the saved one"
    assert (folder / "a.stl").exists(), "forgetting must never touch the file"
    assert [f["name"] for f in browse.recent_files()] == ["b.glb"]


def test_forgetting_without_a_group_takes_it_out_of_both(folder):
    browse.remember(str(folder / "a.stl"))
    browse.remember_save(str(folder / "a.stl"), "stl")
    assert browse.forget(str(folder / "a.stl")) == 2
    assert browse.history() == {"opened": [], "saved": []}


def test_a_missing_file_can_be_forgotten(folder):
    browse.remember(str(folder / "a.stl"))
    (folder / "a.stl").unlink()
    assert browse.forget(str(folder / "a.stl"), "opened") == 1
    assert browse.history()["opened"] == []


def test_clear_history_forgets_everything_and_its_pictures(folder):
    browse.remember(str(folder / "a.stl"))
    browse.remember_save(str(folder / "b.glb"), "glb")
    (folder / "b.glb").write_bytes(b"z" * 5)
    browse.keep_thumbnail(str(folder / "a.stl"), jpeg())
    assert thumbs_on_disk()
    browse.forget_all()
    assert browse.history() == {"opened": [], "saved": []}
    assert browse.recent_files() == []
    assert thumbs_on_disk() == []
    assert browse.places()["history_count"] == 0


# ------------------------------------------------------------------ pictures
def test_a_picture_is_kept_under_a_key_of_path_size_and_date(folder):
    path = str(folder / "a.stl")
    browse.remember(path)
    name = browse.keep_thumbnail(path, jpeg())
    assert name == browse.thumb_key(path, os.stat(path)) + ".jpg"
    assert thumbs_on_disk() == [name]
    entry = browse.history()["opened"][0]
    assert entry["picture"] == "c:" + name
    got = browse.history_picture(path)
    assert got["from"] == "viewport" and got["picture"].startswith("data:image/jpeg;base64,")


def test_the_key_tells_files_apart_and_notices_a_change(folder):
    a, b = str(folder / "a.stl"), str(folder / "b.glb")
    assert browse.thumb_key(a, os.stat(a)) != browse.thumb_key(b, os.stat(b))
    before = browse.thumb_key(a, os.stat(a))
    (folder / "a.stl").write_bytes(b"x" * 99)
    assert browse.thumb_key(a, os.stat(a)) != before


def test_a_file_changed_since_its_picture_falls_back_to_the_quick_look(folder):
    path = str(folder / "a.stl")
    browse.remember(path)
    browse.keep_thumbnail(path, jpeg())
    (folder / "a.stl").write_bytes(b"x" * 99)                    # another program saved over it
    entry = browse.history()["opened"][0]
    assert entry["picture"].startswith("l:"), "the old picture no longer shows this file"
    assert browse.history_picture(path)["from"] != "viewport"


def test_a_moved_file_keeps_its_picture_so_it_can_be_recognised(folder):
    path = str(folder / "a.stl")
    browse.remember(path)
    browse.keep_thumbnail(path, jpeg())
    (folder / "a.stl").unlink()
    entry = browse.history()["opened"][0]
    assert entry["missing"] and entry["picture"].startswith("c:")
    assert browse.history_picture(path)["from"] == "viewport"


def test_a_picture_for_a_file_not_in_the_history_is_not_kept(folder):
    assert browse.keep_thumbnail(str(folder / "a.stl"), jpeg()) is None
    assert thumbs_on_disk() == []


def test_something_that_is_not_a_picture_is_refused(folder):
    path = str(folder / "a.stl")
    browse.remember(path)
    assert browse.keep_thumbnail(path, "data:image/jpeg;base64,bm90IGEgcGljdHVyZQ==") is None
    assert browse.keep_thumbnail(path, "not even a data url") is None
    assert browse.keep_thumbnail(path, b"\xff\xd8\xff" + b"0" * (browse.THUMB_MAX_ONE + 1)) is None
    assert thumbs_on_disk() == []


def test_one_picture_serves_the_opened_and_the_saved_card_of_the_same_file(folder):
    path = str(folder / "a.stl")
    browse.remember(path)
    browse.remember_save(path, "stl")
    name = browse.keep_thumbnail(path, jpeg())
    got = browse.history()
    assert got["opened"][0]["picture"] == got["saved"][0]["picture"] == "c:" + name


def test_pictures_nothing_points_at_are_swept_up(folder):
    a, b = str(folder / "a.stl"), str(folder / "b.glb")
    browse.remember(a)
    browse.remember(b)
    kept_a = browse.keep_thumbnail(a, jpeg())
    kept_b = browse.keep_thumbnail(b, jpeg((10, 200, 10)))
    with open(os.path.join(browse.thumbs_dir(), "stray.jpg"), "wb") as f:
        f.write(b"left over from something")
    browse.forget(a)
    assert thumbs_on_disk() == [kept_b], "the forgotten file's picture and the stray one go"
    assert kept_a not in thumbs_on_disk()


def test_a_history_file_that_cannot_be_read_is_never_overwritten_or_swept(folder, monkeypatch):
    """
    The window and the AI assistant's server both write browser.json. A read that lands
    while the other is writing must not be taken for "no history": writing that back
    would erase the list, and sweeping the pictures by it would delete every one.
    """
    a = str(folder / "a.stl")
    browse.remember(a)
    kept = browse.keep_thumbnail(a, jpeg())
    with open(browse.state_file(), encoding="utf-8") as f:
        good = f.read()
    with open(browse.state_file(), "w", encoding="utf-8") as f:
        f.write(good[: len(good) // 2])            # half written, as another process left it
    monkeypatch.setattr(browse.time, "sleep", lambda s: None)
    browse.remember_save(str(folder / "b.glb"), "glb")
    browse.remember(str(folder / "c.obj"))
    with open(browse.state_file(), encoding="utf-8") as f:
        assert f.read() == good[: len(good) // 2], "nothing was written from a state it could not read"
    assert thumbs_on_disk() == [kept], "no picture was deleted"
    with open(browse.state_file(), "w", encoding="utf-8") as f:
        f.write(good)                               # the other process finishes
    assert names("opened") == ["a.stl"]
    assert browse.history()["opened"][0]["picture"] == "c:" + kept


def test_the_history_file_is_replaced_whole_never_rewritten_in_place(folder, monkeypatch):
    seen = []
    real_replace = os.replace
    monkeypatch.setattr(browse.os, "replace", lambda src, dst: (seen.append((src, dst)), real_replace(src, dst))[1])
    browse.remember(str(folder / "a.stl"))
    assert any(dst == browse.state_file() and src != dst for src, dst in seen)
    assert not [n for n in os.listdir(os.path.dirname(browse.state_file())) if n.endswith(".tmp")]


def test_a_newer_picture_of_a_changed_file_replaces_the_old_one(folder):
    path = str(folder / "a.stl")
    browse.remember(path)
    first = browse.keep_thumbnail(path, jpeg())
    (folder / "a.stl").write_bytes(b"x" * 99)
    second = browse.keep_thumbnail(path, jpeg((0, 0, 255)))
    assert first != second
    assert thumbs_on_disk() == [second]


def test_a_picture_pushed_off_the_end_of_the_history_goes_with_it(folder, monkeypatch):
    monkeypatch.setattr(browse, "MAX_OPENED", 2)
    first = str(folder / "a.stl")
    browse.remember(first)
    browse.keep_thumbnail(first, jpeg())
    browse.remember(str(folder / "b.glb"))
    browse.remember(str(folder / "c.obj"))
    assert thumbs_on_disk() == []


def test_the_pictures_together_are_capped_oldest_first(folder, monkeypatch):
    paths = [str(folder / n) for n in ("a.stl", "b.glb", "c.obj")]
    for p in paths:
        browse.remember(p)
    one = len(base64.b64decode(jpeg().split(",", 1)[1]))
    monkeypatch.setattr(browse, "THUMB_LIMIT_BYTES", one * 2 + one // 2)
    kept = []
    for n, p in enumerate(paths):
        kept.append(browse.keep_thumbnail(p, jpeg((n * 80, 50, 50))))
        stamp = time.time() - 100 + n * 10                     # make the order unmistakable
        os.utime(os.path.join(browse.thumbs_dir(), kept[-1]), (stamp, stamp))
    browse.remember(paths[2])                                     # any change tidies
    assert thumbs_on_disk() == sorted(kept[1:]), "the oldest picture goes first"


# ------------------------------------------------------------------ speed
def test_a_network_drive_that_does_not_answer_cannot_hold_the_dialog(folder, monkeypatch):
    slow = str(folder / "on-the-nas.stl")
    browse.remember(str(folder / "a.stl"))
    browse.remember(slow)
    real_stat = os.stat

    def stat(path, *a, **kw):
        if str(path) == slow:
            time.sleep(1.5)
        return real_stat(path, *a, **kw)

    monkeypatch.setattr(browse, "_remote", lambda path, kinds: path == slow)
    monkeypatch.setattr(browse, "REMOTE_WAIT", 0.1)
    monkeypatch.setattr(os, "stat", stat)
    t0 = time.perf_counter()
    opened = {e["name"]: e for e in browse.history()["opened"]}
    assert time.perf_counter() - t0 < 1.0
    assert opened["on-the-nas.stl"]["unreachable"] is True
    assert opened["on-the-nas.stl"]["missing"] is False, "not answering is not the same as gone"
    assert opened["a.stl"]["unreachable"] is False


def test_a_hundred_entries_are_listed_in_a_moment(folder, monkeypatch):
    for n in range(browse.MAX_OPENED):
        p = folder / f"m{n}.stl"
        p.write_bytes(b"x")
        browse.remember(str(p))
    for n in range(browse.MAX_SAVED):
        browse.remember_save(str(folder / f"s{n}.stl"), "stl")
    t0 = time.perf_counter()
    got = browse.history()
    assert len(got["opened"]) == browse.MAX_OPENED and len(got["saved"]) == browse.MAX_SAVED
    assert time.perf_counter() - t0 < 0.5


# ------------------------------------------------------------------ the engine records saves
@pytest.fixture
def svc():
    from engine.service import MeshService
    service = MeshService(autosave=False)
    yield service
    service.close()


def test_an_export_is_recorded_where_it_is_written(svc, tmp_path):
    svc.load_demo()
    out = tmp_path / "saved" / "demo-fixed.stl"
    out.parent.mkdir()
    svc.export_model(str(out), "stl")
    saved = browse.history()["saved"]
    assert [e["name"] for e in saved] == ["demo-fixed.stl"]
    assert saved[0]["format"] == "STL" and saved[0]["source_name"] == "the demo model"
    assert saved[0]["missing"] is False and saved[0]["size"] > 0


def test_an_export_names_the_file_it_was_made_from(svc, tmp_path):
    svc.load_demo()
    first = tmp_path / "first.stl"
    svc.export_model(str(first), "stl")
    svc.load(str(first))
    svc.export_model(str(tmp_path / "second.3mf"), "3mf")
    svc.export_model(str(tmp_path / "quads.obj"), "obj_quads")
    saved = browse.history()["saved"]
    assert [e["name"] for e in saved] == ["quads.obj", "second.3mf", "first.stl"]
    assert saved[0]["format"] == "OBJ, quads" and saved[0]["source_name"] == "first.stl"
    assert saved[1]["format"] == "3MF"


def test_a_service_told_not_to_remember_does_not(svc, tmp_path):
    svc.remember_saves = False
    svc.load_demo()
    svc.export_model(str(tmp_path / "quiet.stl"), "stl")
    assert browse.history()["saved"] == []


def test_a_model_pack_does_not_list_the_copies_inside_it(svc, tmp_path):
    svc.load_demo()
    res = svc.pack_start(str(tmp_path), models=True, web=False)
    assert res["success"] and res["pack"]["models"], "the pack wrote its model copies"
    svc.pack_cancel()
    assert browse.history()["saved"] == []
    assert svc.remember_saves is True, "switched back on once the pack's copies are written"
    svc.export_model(str(tmp_path / "after.stl"), "stl")
    assert [e["name"] for e in browse.history()["saved"]] == ["after.stl"]


def test_a_batch_fix_does_not_list_its_outputs(svc, tmp_path):
    from engine import _batch_worker
    svc.load_demo()
    source = tmp_path / "in.stl"
    svc.export_model(str(source), "stl")
    browse.forget_all()
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    result = _batch_worker.run({"path": str(source), "out_dir": str(out_dir), "out_name": "in-fixed.stl",
                                "format": "stl", "options": {"slivers": False}})
    assert result["success"], result.get("error")
    assert browse.history()["saved"] == []


# ------------------------------------------------------------------ the bridge
def test_the_window_cannot_put_one_models_picture_on_anothers_card(svc, tmp_path):
    """A picture taken a moment late, after another model was opened, is refused."""
    import app
    api = app.AppApi(service=svc)
    svc.load_demo()
    first = tmp_path / "first.stl"
    svc.export_model(str(first), "stl")
    other = tmp_path / "other.stl"
    other.write_bytes(first.read_bytes())
    browse.remember(str(other))
    assert api.browse_keep_picture(str(first), jpeg())["kept"], "saved from the model on screen"
    assert api.browse_keep_picture(str(other), jpeg())["kept"] is None, "not the model on screen"
    svc.load(str(other))
    assert api.browse_keep_picture(str(other), jpeg())["kept"]
    assert api.browse_keep_picture(str(first), jpeg())["kept"] is None, "a different model is open now"


def test_the_bridge_answers_with_both_groups(svc, tmp_path, folder):
    import app
    api = app.AppApi(service=svc)
    browse.remember(str(folder / "a.stl"))
    got = api.browse_history()
    assert got["success"] and [e["name"] for e in got["opened"]] == ["a.stl"] and got["saved"] == []
    assert api.browse_forget(str(folder / "a.stl"), "opened")["forgotten"] == 1
    assert api.browse_history()["opened"] == []
