"""
Watch a folder (engine/watch.py): a model saved there while Meshwright is open opens by
itself; what was there already, files still being written, and things that are not
models are left alone, and a flood opens only a few.
"""
import os
import time

import pytest

from engine import watch as W
from engine.validation import ValidationError


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "ComfyUI output"
    f.mkdir()
    return f


def _watcher(clock):
    found, notes = [], []
    w = W.FolderWatch(on_found=lambda paths: found.extend(paths), on_note=lambda t, k: notes.append((k, t)),
                      clock=clock)
    return w, found, notes


def _settle(w, clock):
    """Two looks, SETTLE apart: what a real watch does over a couple of seconds."""
    first = w.poll()
    clock.now += W.SETTLE + 0.1
    return first + w.poll()


def _write(path, data=b"glTF0000"):
    path.write_bytes(data)
    return str(path)


def test_what_is_there_already_is_left_alone_and_a_new_model_opens(folder):
    clock = Clock()
    _write(folder / "old.glb")
    w, found, _ = _watcher(clock)
    w.start(str(folder), thread=False)
    assert _settle(w, clock) == [] and found == []
    new = _write(folder / "ComfyUI_00001_.glb")
    assert w.poll() == []                                  # seen once: not yet known to be finished
    clock.now += W.SETTLE + 0.1
    assert w.poll() == [new] and found == [new]
    clock.now += 5
    assert w.poll() == []                                  # opened once only
    assert w.status()["opened"] == 1 and w.status()["watching"]


def test_a_file_still_being_written_waits_until_it_stops_growing(folder):
    clock = Clock()
    w, found, _ = _watcher(clock)
    w.start(str(folder), thread=False)
    path = folder / "big.obj"
    for size in (10, 200, 5000):
        path.write_bytes(b"v" * size)
        os.utime(path, ns=(size * 10**9, size * 10**9))
        clock.now += W.SETTLE + 0.1
        assert w.poll() == []
    clock.now += W.SETTLE + 0.1
    assert w.poll() == [str(path)]


def test_an_empty_file_is_not_opened(folder):
    clock = Clock()
    w, found, _ = _watcher(clock)
    w.start(str(folder), thread=False)
    _write(folder / "zero.stl", b"")
    assert _settle(w, clock) == []


@pytest.mark.parametrize("name", ["notes.txt", "render.png", "model.glb.part", "model.tmp", "~$model.glb",
                                  ".hidden.glb", "model.glb.crdownload", "setup.exe"])
def test_what_is_not_a_finished_model_is_skipped(folder, name):
    clock = Clock()
    w, found, _ = _watcher(clock)
    w.start(str(folder), thread=False)
    _write(folder / name)
    assert _settle(w, clock) == []


@pytest.mark.parametrize("name", ["a.glb", "a.GLB", "a.obj", "a.stl", "a.3mf", "a.fbx", "a.zip", "a.ply"])
def test_models_and_zips_are_opened(folder, name):
    clock = Clock()
    w, found, _ = _watcher(clock)
    w.start(str(folder), thread=False)
    _write(folder / name)
    assert _settle(w, clock) == [str(folder / name)]


def test_a_flood_opens_the_newest_few_and_says_how_many_more(folder):
    clock = Clock()
    w, found, notes = _watcher(clock)
    w.start(str(folder), thread=False)
    for i in range(7):
        p = folder / f"m{i}.stl"
        p.write_bytes(b"solid")
        os.utime(p, ns=((2_000_000 + i) * 10**9, (2_000_000 + i) * 10**9))
    taken = _settle(w, clock)
    assert taken == [str(folder / f"m{i}.stl") for i in (6, 5, 4)]
    assert notes and notes[0][0] == "info" and notes[0][1].startswith("4 more new models")
    assert "m3.stl, m2.stl, m1.stl, m0.stl" in notes[0][1] and "Open them from Open model" in notes[0][1]
    clock.now += 5
    assert w.poll() == []                                  # the rest are not opened later either


def test_a_model_saved_over_opens_again(folder):
    clock = Clock()
    w, found, _ = _watcher(clock)
    p = folder / "export.glb"
    _write(p)
    os.utime(p, ns=(10**18, 10**18))
    w.start(str(folder), thread=False)
    p.write_bytes(b"glTF-second-version")
    assert _settle(w, clock) == [str(p)]
    # Deleted and saved again under the same name: new again.
    p.unlink()
    clock.now += 2
    w.poll()
    _write(p, b"glTF-third")
    clock.now += 2
    assert _settle(w, clock) == [str(p)]


def test_subfolders_only_when_asked_and_only_three_deep(folder):
    clock = Clock()
    deep = folder / "a" / "b" / "c" / "d"
    deep.mkdir(parents=True)
    w, found, _ = _watcher(clock)
    w.start(str(folder), subfolders=False, thread=False)
    _write(folder / "a" / "one.glb")
    assert _settle(w, clock) == []
    w.start(str(folder), subfolders=True, thread=False)
    three = _write(folder / "a" / "b" / "c" / "three.glb")
    _write(deep / "four.glb")
    assert _settle(w, clock) == [three]
    assert w.status()["subfolders"] is True


def test_meshwrights_own_folder_cannot_be_watched(monkeypatch, tmp_path):
    app = tmp_path / "Local" / "Meshwright"
    (app / "imports").mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    for target, sub in ((app, False), (app / "imports", False), (tmp_path / "Local", True)):
        with pytest.raises(ValidationError, match="Meshwright's own working files"):
            W.check_folder(str(target), sub)
    assert W.check_folder(str(tmp_path / "Local"), False)          # without subfolders it is fine


def test_a_missing_folder_or_none_is_explained(tmp_path):
    with pytest.raises(ValidationError, match="There is no folder"):
        W.check_folder(str(tmp_path / "gone"))
    with pytest.raises(ValidationError, match="Choose a folder"):
        W.check_folder("")
    f = tmp_path / "file.glb"
    f.write_bytes(b"x")
    with pytest.raises(ValidationError, match="There is no folder"):
        W.check_folder(str(f))


def test_a_folder_with_too_much_in_it_is_refused_and_one_that_grows_too_big_stops(folder, monkeypatch):
    for i in range(6):
        _write(folder / f"{i}.txt")
    monkeypatch.setattr(W, "MAX_ENTRIES", 5)
    clock = Clock()
    w, found, notes = _watcher(clock)
    with pytest.raises(ValidationError, match="more than 5 files"):
        w.start(str(folder), thread=False)
    monkeypatch.setattr(W, "MAX_ENTRIES", 8)
    w.start(str(folder), thread=False)
    for i in range(6, 9):
        _write(folder / f"{i}.txt")
    w.poll()
    assert not w.watching and notes[-1][0] == "error" and "too many to watch" in notes[-1][1]
    assert "Watching stopped" in w.status()["stopped_because"]


def test_a_folder_that_goes_away_stops_the_watch_and_says_why(folder):
    clock = Clock()
    w, found, notes = _watcher(clock)
    w.start(str(folder), thread=False)
    folder.rmdir()
    assert w.poll() == []
    assert not w.watching and notes == [("error", notes[0][1])] and "no longer there" in notes[0][1]


def test_stopping_and_watching_another_folder(folder, tmp_path):
    clock = Clock()
    w, found, _ = _watcher(clock)
    w.start(str(folder), thread=False)
    _write(folder / "a.glb")
    w.stop()
    assert _settle(w, clock) == [] and not w.watching and w.status()["folder"] == ""
    other = tmp_path / "other"
    other.mkdir()
    w.start(str(other), thread=False)
    _write(folder / "b.glb")
    assert _settle(w, clock) == []


def test_the_watch_runs_by_itself_and_stops(folder):
    found = []
    w = W.FolderWatch(on_found=lambda paths: found.extend(paths), interval=0.05, settle=0.0)
    w.start(str(folder))
    try:
        path = _write(folder / "live.glb")
        deadline = time.monotonic() + 5
        while not found and time.monotonic() < deadline:
            time.sleep(0.05)
        assert found == [path]
    finally:
        w.stop()
    _write(folder / "after.glb")
    time.sleep(0.3)
    assert found == [path]


def test_what_meshwright_saves_into_the_folder_is_not_opened_again(folder):
    clock = Clock()
    w, found, _ = _watcher(clock)
    w.start(str(folder), thread=False)
    export = folder / "dragon_fixed.stl"
    # However the path is spelt: Windows ignores capitals (and the file system here may not,
    # so only there is one used), and a ".." in the middle gives it a second spelling anywhere.
    spelt = os.path.join(str(folder), "..", folder.name, "dragon_fixed.stl")
    W.note_written(spelt.upper() if os.name == "nt" else spelt)
    _write(export)
    _write(folder / "from comfy.glb")
    assert _settle(w, clock) == [str(folder / "from comfy.glb")]


def test_what_meshwright_saves_through_a_linked_folder_is_not_opened_again(folder, tmp_path):
    # A junction (Windows) or link to the watched folder is another spelling of it: an
    # export saved by way of the link is still Meshwright's own file.
    link = tmp_path / "link to the watch"
    try:
        os.symlink(str(folder), str(link), target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this account may not make links")
    clock = Clock()
    w, found, _ = _watcher(clock)
    w.start(str(folder), thread=False)
    W.note_written(str(link / "dragon_fixed.stl"))
    _write(folder / "dragon_fixed.stl")
    _write(folder / "from comfy.glb")
    assert _settle(w, clock) == [str(folder / "from comfy.glb")]


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing modes")
def test_a_file_held_open_by_its_writer_waits(folder):
    clock = Clock()
    w, found, _ = _watcher(clock)
    w.start(str(folder), thread=False)
    path = folder / "writing.glb"
    with open(path, "wb") as writer:
        writer.write(b"glTF" * 100)
        writer.flush()
        os.fsync(writer.fileno())
        assert _settle(w, clock) == []
        clock.now += 5
        assert w.poll() == []
    clock.now += 5
    assert w.poll() == [str(path)]                         # closed: opened at the next look


def test_meshwrights_folder_through_another_spelling_is_still_refused(monkeypatch, tmp_path):
    app = tmp_path / "Local" / "Meshwright"
    app.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(W.os.path, "realpath", lambda p: str(app) if "alias" in str(p) else os.path.abspath(p))
    alias = tmp_path / "alias"
    alias.mkdir()
    with pytest.raises(ValidationError, match="Meshwright's own working files"):
        W.check_folder(str(alias))


# ------------------------------------------------------------------ one window per folder
def test_a_folder_watched_by_another_window_is_not_watched_twice(folder):
    held = set()

    def claimer(path):
        key = W._claim_key(path)
        if key in held:
            return None
        held.add(key)
        return W._Claim(key)

    first = W.FolderWatch(on_found=lambda p: None, claimer=claimer)
    first.start(str(folder), thread=False)
    second = W.FolderWatch(on_found=lambda p: None, claimer=claimer)
    with pytest.raises(W.WatchedElsewhere) as err:
        second.start(str(folder), thread=False)
    assert "Another Meshwright window is already watching" in str(err.value)
    assert isinstance(err.value, ValidationError)
    assert not second.watching
    # The same window watching the same folder again keeps its hold.
    first.start(str(folder), subfolders=True, thread=False)
    assert first.watching


def test_the_hold_is_let_go_on_stop_and_on_a_new_folder(folder, tmp_path):
    released = []

    class Hold(W._Claim):
        def release(self):
            released.append(self.key)

    w = W.FolderWatch(on_found=lambda p: None, claimer=lambda p: Hold(W._claim_key(p)))
    w.start(str(folder), thread=False)
    other = tmp_path / "other"
    other.mkdir()
    w.start(str(other), thread=False)
    assert released == [W._claim_key(str(folder))]
    w.stop()
    assert released[-1] == W._claim_key(str(other))


@pytest.mark.skipif(os.name != "nt", reason="a named Windows mutex")
def test_the_real_hold_is_one_per_folder_and_goes_with_its_window(folder):
    a = W.claim(str(folder))
    try:
        assert a is not None
        assert W.claim(str(folder)) is None, "a second hold on the same folder is refused"
    finally:
        a.release()
    again = W.claim(str(folder))
    assert again is not None, "let go: the folder can be watched again"
    again.release()


@pytest.mark.skipif(os.name != "nt", reason="a named Windows mutex")
def test_a_window_that_crashed_holds_nothing(folder):
    import subprocess
    import sys
    import signal
    code = ("import os, sys; from engine import watch; h = watch.claim(sys.argv[1]); "
            "print('held' if h else 'refused', os.getpid(), flush=True); sys.stdin.read()")
    child = subprocess.Popen([sys.executable, "-c", code, str(folder)], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True, cwd=os.path.dirname(os.path.dirname(__file__)))
    try:
        said, pid = child.stdout.readline().split()
        assert said == "held"
        assert W.claim(str(folder)) is None, "the other process has it"
        # Ended the hard way, as a crash would (a venv's python.exe starts the real one
        # as its own child, so that one is ended by its own id).
        os.kill(int(pid), signal.SIGTERM)
    finally:
        child.kill()
        child.wait(10)
    for _ in range(50):
        mine = W.claim(str(folder))
        if mine is not None:
            break
        time.sleep(0.1)
    assert mine is not None, "gone with the process that held it"
    mine.release()
