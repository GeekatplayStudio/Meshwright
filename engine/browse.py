"""
Somewhere to look for a model, and somewhere to start looking.

This is the plumbing behind Meshwright's own Open dialog: the folders down the
left, what is in the folder in the middle, and the memory of where you were last
time. Nothing here reads a model — engine.quicklook does that.

The rules it follows are the ones a file dialog is judged by:

* Nothing blocks. A disconnected network drive can take half a minute to answer,
  so drives are read from the bitmask Windows already holds and only the local
  ones are offered. A folder that will not open says so instead of hanging.
* Nothing is silently empty. A folder with no models says whether it has other
  files in it, so "empty" is never mistaken for "broken".
* What you did last time is remembered — the last folder and the last files —
  because the whole point is not having to navigate there again.

The history the dialog opens on lives here too: the models worked on, the files
saved from Meshwright, and a small picture of each taken from the 3D view. It
is kept in the same browser.json as before. The old flat `recent` list is still
written, so an older Meshwright reading the file finds what it expects, and is
read when there is nothing newer, so nobody loses their list on upgrading.
"""
import base64
import hashlib
import json
import os
import tempfile
import threading
import time

from engine import i18n
from engine.quicklook import READERS, size_text
from engine.validation import LOAD_EXTENSIONS

MAX_RECENT = 24
MAX_ENTRIES = 5000          # a folder larger than this is listed in part, and says so
MAX_ZIP_LOOKS = 200         # ZIPs looked inside per folder listed, to leave out ones with no model
# Kept in the cloud (OneDrive "online only"): reading one would download it.
_CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000

MAX_OPENED = 50             # models worked on, kept in the history
MAX_SAVED = 50              # files saved from Meshwright, kept in the history
THUMB_LIMIT_BYTES = 8 * 1024 ** 2     # all the history pictures together; about 400 of them
THUMB_MAX_ONE = 512 * 1024            # one picture larger than this is not a thumbnail
REMOTE_WAIT = 0.4           # seconds a network drive gets to say whether a file is there

GROUPS = ("opened", "saved")

# What the person chose in the Export card, in the words they chose it by. The key is
# what browser.json keeps; the words with a comma in them are said in the person's
# language when shown (_SAVE_WORDS).
SAVE_KINDS = {"stl": "STL", "obj": "OBJ", "obj_quads": "OBJ, quads", "obj_colours": "OBJ, colours inside", "ply": "PLY", "off": "OFF",
              "glb": "GLB", "gltf": "glTF", "3mf": "3MF", "glb_baked": "GLB, textures baked in"}

_SAVE_WORDS = {"obj_quads": "engine.browse.kind_obj_quads", "obj_colours": "engine.browse.kind_obj_colours",
               "glb_baked": "engine.browse.kind_glb_baked"}

_FILE_ATTRIBUTE_HIDDEN = 0x2
_FILE_ATTRIBUTE_SYSTEM = 0x4

_DRIVE_REMOVABLE, _DRIVE_FIXED, _DRIVE_REMOTE, _DRIVE_CDROM = 2, 3, 4, 5

# The window's threads and the engine's export both write browser.json. Each change
# is read, altered and written back whole, so two at once would lose one of them.
_lock = threading.RLock()
_UNREACHABLE = object()


def state_file() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "Meshwright")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "browser.json")


class _Unreadable(dict):
    """
    An empty state standing in for a browser.json that exists but could not be read.

    The window and the AI assistant's server are two processes that both write the
    file, so a read can land on one being replaced. Read as "no history", writing it
    back would erase the history and sweeping the pictures would delete every one; so
    neither is done from this.
    """


def _read_state() -> dict:
    try:
        path = state_file()
    except OSError:
        return {}                  # no folder for it at all, so no history to protect
    for attempt in range(4):
        try:
            with open(path, "r", encoding="utf-8") as f:
                state = json.load(f)
            return state if isinstance(state, dict) else _Unreadable()
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            if attempt < 3:
                time.sleep(0.05)       # another process is replacing it; give it a moment
    return _Unreadable()


def _write_state(state: dict):
    if isinstance(state, _Unreadable):
        return
    try:
        target = state_file()
    except OSError:
        return                     # remembering is a convenience, never a reason to fail
    # Written beside it and swapped in whole, so nobody ever reads half a file.
    temp = f"{target}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=1)
        for attempt in range(4):
            try:
                os.replace(temp, target)
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.05)   # the other process has it open for a moment
    except OSError:
        pass                       # remembering is a convenience, never a reason to fail
    try:
        os.remove(temp)
    except OSError:
        pass


# --------------------------------------------------------------------------- remembering
def _full(path) -> str | None:
    try:
        return os.path.abspath(str(path)) if path else None
    except (OSError, ValueError, TypeError):
        return None


def _same(a: str, b: str) -> bool:
    return os.path.normcase(a) == os.path.normcase(b)


def _entries(state: dict, group: str) -> list[dict]:
    """
    One group of the history, as a list of entries that can be trusted.

    Before there was a history there was only `recent`, a list of paths. When no
    `opened` list has been written yet, that is where the models worked on come
    from — with no time, because none was ever recorded.
    """
    raw = state.get(group)
    if group == "opened" and not isinstance(raw, list):
        raw = state.get("recent", [])
    out = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str):
            item = {"path": item}
        if isinstance(item, dict) and isinstance(item.get("path"), str) and item["path"]:
            out.append(dict(item))
    return out


def _push(items: list[dict], entry: dict, cap: int) -> list[dict]:
    """Put `entry` first, dropping any older entry for the same file."""
    return ([entry] + [e for e in items if not _same(e["path"], entry["path"])])[:cap]


def _is_scratch(path: str) -> bool:
    """
    True for a file Meshwright writes for its own use: a batch fix's working copy,
    the self-test, a Blender conversion, a fit test strip. They all live in a "meshwright-" folder in
    the temporary folder, and none of them is something the person saved.
    """
    try:
        temp = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
    except OSError:
        return False
    here = os.path.normcase(path)
    if not here.startswith(temp + os.sep):
        return False
    folders = here[len(temp) + 1:].split(os.sep)[:-1]
    return any(part.startswith("meshwright-") for part in folders)


def remember(path: str, model: str | None = None):
    """
    Record a file that was actually opened, and the folder it came from. `model`: for a
    ZIP, the name inside it of the model opened, so History opens that one again.
    A file Meshwright wrote for its own use (a fit test strip) is not remembered, and
    its folder does not become the one the Open dialog starts in.
    """
    full = _full(path)
    if not full or _is_scratch(full):
        return
    with _lock:
        state = _read_state()
        recent = [r for r in state.get("recent", [])
                  if isinstance(r, str) and not _same(r, full)]
        state["recent"] = ([full] + recent)[:MAX_RECENT]
        opened = _entries(state, "opened")
        entry = {"path": full, "when": time.time()}
        if model and full.lower().endswith(".zip"):
            entry["model"] = str(model)
        earlier = next((e for e in opened if _same(e["path"], full)), None)
        # The picture is the model's: kept only while it is the same model out of a ZIP.
        if earlier and earlier.get("thumb") and earlier.get("model") == entry.get("model"):
            entry["thumb"] = earlier["thumb"]          # still right if the file has not changed
        state["opened"] = _push(opened, entry, MAX_OPENED)
        state["folder"] = os.path.dirname(full)
        _write_state(state)
        _tidy_thumbs(state)


def remember_save(path: str, fmt: str = "", source: str | None = None, source_name: str | None = None):
    """
    Record a file Meshwright has just written for the person: its format, and the
    model it was made from. Never raises — a history that cannot be written must
    not turn a successful save into a failed one.
    """
    full = _full(path)
    if not full or _is_scratch(full):
        return
    try:
        with _lock:
            state = _read_state()
            entry = {"path": full, "when": time.time(), "format": str(fmt or "")}
            if source:
                entry["source"] = str(source)
            if source_name or source:
                entry["source_name"] = str(source_name or os.path.basename(str(source)))
            state["saved"] = _push(_entries(state, "saved"), entry, MAX_SAVED)
            _write_state(state)
            _tidy_thumbs(state)
    except Exception:                                    # noqa: BLE001 - see above
        pass


def recent_files() -> list[dict]:
    """The files opened before, newest first, with the ones since deleted left out."""
    out = []
    for path in _read_state().get("recent", []):
        try:
            stat = os.stat(path)
        except (OSError, ValueError):
            continue
        out.append({"name": os.path.basename(path), "path": path, "is_dir": False,
                    "ext": os.path.splitext(path)[1].lower(), "size": stat.st_size,
                    "size_text": size_text(stat.st_size), "modified": stat.st_mtime,
                    "folder": os.path.dirname(path)})
    return out


def forget_all():
    """Clear history: every model worked on, every file saved, and their pictures."""
    with _lock:
        state = _read_state()
        state["recent"] = []
        for group in GROUPS:
            state[group] = []
        _write_state(state)
        _tidy_thumbs(state)


def forget(path: str, group: str = "") -> int:
    """
    Take one file out of the history — out of `group` only, or out of both when no
    group is named. The file itself is not touched. Returns how many entries went.
    """
    full = _full(path)
    if not full:
        return 0
    groups = (group,) if group in GROUPS else GROUPS
    gone = 0
    with _lock:
        state = _read_state()
        for name in groups:
            items = _entries(state, name)
            kept = [e for e in items if not _same(e["path"], full)]
            gone += len(items) - len(kept)
            state[name] = kept
        if "opened" in groups:
            state["recent"] = [r for r in state.get("recent", [])
                               if isinstance(r, str) and not _same(r, full)]
        _write_state(state)
        _tidy_thumbs(state)
    return gone


# --------------------------------------------------------------------------- the history
def _remote(path: str, kinds: dict) -> bool:
    """
    True for a file on a network drive. Asking whether one of those is there can
    take half a minute when the server has gone, so they are asked separately.
    """
    if path.startswith(("\\\\", "//")):
        return True
    if os.name != "nt" or len(path) < 2 or path[1] != ":":
        return False
    letter = path[0].upper()
    if letter not in kinds:
        try:
            import ctypes
            kinds[letter] = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(f"{letter}:\\"))
        except (OSError, AttributeError):
            kinds[letter] = 0
    return kinds[letter] == _DRIVE_REMOTE


def _quick_stats(paths) -> dict:
    """
    path -> os.stat result, None for a file that is not there, or _UNREACHABLE for
    one on a network drive that did not answer in time.

    Files on this computer are asked directly: that costs microseconds even for a
    hundred of them. Files on network drives are asked in threads of their own
    and given REMOTE_WAIT between them, so one dead share cannot hold the Open
    dialog shut. A thread still waiting is left to finish by itself; it is a
    daemon, so it never keeps Meshwright from closing.
    """
    out, slow, kinds = {}, [], {}
    for path in paths:
        if _remote(path, kinds):
            slow.append(path)
            continue
        try:
            out[path] = os.stat(path)
        except (OSError, ValueError):
            out[path] = None
    if slow:
        answers = {}

        def ask(p):
            try:
                answers[p] = os.stat(p)
            except (OSError, ValueError):
                answers[p] = None

        threads = [threading.Thread(target=ask, args=(p,), daemon=True) for p in slow]
        for t in threads:
            t.start()
        deadline = time.monotonic() + REMOTE_WAIT
        for t in threads:
            t.join(max(0.0, deadline - time.monotonic()))
        for p in slow:
            out[p] = answers.get(p, _UNREACHABLE)
    return out


def _describe(entry: dict, group: str, stats: dict, thumbs: set) -> dict:
    """One history entry, as the Open dialog draws it."""
    path = entry["path"]
    stat = stats.get(path)
    unreachable = stat is _UNREACHABLE
    missing = stat is None
    ext = os.path.splitext(path)[1].lower()
    thumb = entry.get("thumb") if entry.get("thumb") in thumbs else None
    if thumb and not missing and not unreachable and thumb.split(".")[0] != thumb_key(path, stat):
        thumb = None                     # the file has changed since its picture was taken
    when = entry.get("when")
    out = {"group": group, "path": path, "name": os.path.basename(path), "folder": os.path.dirname(path),
           "ext": ext, "when": float(when) if isinstance(when, (int, float)) else None,
           "missing": missing, "unreachable": unreachable,
           "size": None, "size_text": "", "modified": None, "picture": ""}
    if not missing and not unreachable:
        out.update(size=stat.st_size, size_text=size_text(stat.st_size), modified=stat.st_mtime)
    # A token for the picture, so the window can keep one it already has and ask
    # again only when there is a different one to be had.
    if thumb:
        out["picture"] = "c:" + thumb
    elif not missing and not unreachable and ext in READERS:
        out["picture"] = f"l:{stat.st_size}:{int(stat.st_mtime)}"
    if group == "opened" and ext == ".zip" and isinstance(entry.get("model"), str) and entry["model"]:
        out["model"] = entry["model"]
    if group == "saved":
        fmt = str(entry.get("format") or "")
        out["format"] = i18n.t(_SAVE_WORDS[fmt]) if fmt in _SAVE_WORDS else SAVE_KINDS.get(fmt, ext[1:].upper())
        out["source_name"] = entry.get("source_name") or (
            os.path.basename(entry["source"]) if entry.get("source") else "")
    return out


def history() -> dict:
    """
    What the Open dialog shows first: the models worked on and the files saved,
    newest first, including the ones since moved or deleted (marked so). Fast by
    construction — one read of browser.json, one look at each file's size and
    date, no file is opened.
    """
    state = _read_state()
    groups = {g: _entries(state, g) for g in GROUPS}
    paths = {e["path"] for items in groups.values() for e in items}
    stats = _quick_stats(paths)
    thumbs = _thumb_names()
    return {g: [_describe(e, g, stats, thumbs) for e in items] for g, items in groups.items()}


# --------------------------------------------------------------------------- history pictures
def thumbs_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "Meshwright", "thumbs")
    os.makedirs(folder, exist_ok=True)
    return folder


def thumb_key(path: str, stat) -> str:
    """
    The name a picture of this file is kept under. The size and the time it was
    last written are part of it, so a file changed by another program no longer
    matches its old picture, and the dialog draws it afresh instead.
    """
    raw = f"{os.path.normcase(os.path.abspath(path))}|{stat.st_size}|{int(stat.st_mtime)}"
    return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:24]


def _thumb_names() -> set:
    try:
        with os.scandir(thumbs_dir()) as found:
            return {f.name for f in found if f.is_file()}
    except OSError:
        return set()


def _image_kind(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def _decode_picture(picture) -> bytes | None:
    """A data URL (what a canvas gives) or plain bytes; None if it is neither."""
    if isinstance(picture, (bytes, bytearray)):
        return bytes(picture)
    if not isinstance(picture, str) or "," not in picture or len(picture) > THUMB_MAX_ONE * 2:
        return None
    try:
        return base64.b64decode(picture.split(",", 1)[1], validate=True)
    except (ValueError, TypeError):
        return None


def keep_thumbnail(path: str, picture) -> str | None:
    """
    Keep a picture of a file in the history, taken from the 3D view while the model
    was on screen. Returns the name it was kept under, or None when it was not kept:
    the picture is not one, the file is not in the history, or it cannot be written.
    """
    full = _full(path)
    data = _decode_picture(picture)
    if not full or not data or len(data) > THUMB_MAX_ONE:
        return None
    kind = _image_kind(data)
    if not kind:
        return None
    try:
        name = thumb_key(full, os.stat(full)) + kind
    except OSError:
        return None
    with _lock:
        state = _read_state()
        touched = False
        for group in GROUPS:
            items = _entries(state, group)
            for e in items:
                if _same(e["path"], full):
                    e["thumb"] = name
                    touched = True
            state[group] = items
        if not touched:
            return None                  # a picture nothing points at would only be swept up again
        try:
            target = os.path.join(thumbs_dir(), name)
            with open(target + ".tmp", "wb") as f:
                f.write(data)
            os.replace(target + ".tmp", target)
        except OSError:
            return None
        _write_state(state)
        _tidy_thumbs(state)
    return name


def _tidy_thumbs(state: dict):
    """
    Remove pictures nothing in the history points at any more — of a file
    forgotten, pushed off the end, or changed since — and then, if what is left is
    still more than THUMB_LIMIT_BYTES, the oldest of those too.
    """
    if isinstance(state, _Unreadable):
        return                     # not knowing what is wanted is no reason to delete it
    try:
        folder = thumbs_dir()
        with os.scandir(folder) as found:
            files = [f for f in found if f.is_file()]
    except OSError:
        return
    wanted = {e.get("thumb") for g in GROUPS for e in _entries(state, g)}
    kept = []
    for f in files:
        try:
            if f.name not in wanted:
                os.remove(f.path)
            else:
                s = f.stat()
                kept.append((s.st_mtime, s.st_size, f.path))
        except OSError:
            continue
    total = sum(size for _, size, _ in kept)
    for _, size, path in sorted(kept):
        if total <= THUMB_LIMIT_BYTES:
            break
        try:
            os.remove(path)
            total -= size
        except OSError:
            continue


def history_picture(path: str) -> dict:
    """
    The picture for one history entry: the one taken from the 3D view if it still
    fits the file, otherwise the quick look engine.quicklook draws (and keeps on
    disk). A file that has gone keeps the picture taken of it, so it can still be
    recognised before it is forgotten.
    """
    full = _full(path)
    if not full:
        return {"picture": None, "from": None}
    state = _read_state()
    thumbs = [e["thumb"] for g in GROUPS for e in _entries(state, g)
              if e.get("thumb") and _same(e["path"], full)]
    try:
        stat = os.stat(full)
    except OSError:
        stat = None
    for name in thumbs:
        if stat is not None and name.split(".")[0] != thumb_key(full, stat):
            continue
        try:
            with open(os.path.join(thumbs_dir(), name), "rb") as f:
                data = f.read()
        except OSError:
            continue
        kind = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(
            os.path.splitext(name)[1], "image/jpeg")
        return {"picture": f"data:{kind};base64," + base64.b64encode(data).decode("ascii"), "from": "viewport"}
    if stat is None:
        return {"picture": None, "from": None}
    from engine import quicklook
    looked = quicklook.look(full)
    return {"picture": looked.get("picture"), "from": "look" if looked.get("picture") else None}


# --------------------------------------------------------------------------- where to look
def _drives() -> list[dict]:
    """
    The drives on this machine, without touching any of them.

    os.path.exists on a mapped drive whose server is gone blocks until it times
    out, which would freeze the dialog on open. The bitmask and the drive type
    both come out of memory Windows already has.
    """
    if os.name != "nt":
        return [{"label": "/", "path": "/", "kind": "drive"}]
    import ctypes
    out = []
    try:
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for bit in range(26):
            if not mask & (1 << bit):
                continue
            letter = f"{chr(ord('A') + bit)}:\\"
            kind = ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(letter))
            if kind in (_DRIVE_FIXED, _DRIVE_REMOVABLE):
                out.append({"label": letter[:2], "path": letter, "kind": "drive"})
    except (OSError, AttributeError):
        pass
    return out


def places() -> dict:
    """The shortcuts down the left-hand side, and where the dialog should open."""
    home = os.path.expanduser("~")
    # (label, folder name): the folder is named in English on every Windows; the label
    # is what Windows itself calls it in the person's language.
    wanted = [("desktop", "Desktop"), ("documents", "Documents"), ("downloads", "Downloads"),
              ("objects", "3D Objects"), ("pictures", "Pictures")]
    folders = []
    for label, name in wanted:
        path = os.path.join(home, name)
        if os.path.isdir(path):
            folders.append({"label": i18n.t(f"engine.browse.place.{label}"), "path": path, "kind": "folder"})
    state = _read_state()
    last = state.get("folder")
    if last and os.path.isdir(last):
        start = last
    elif folders:
        start = folders[0]["path"]
    else:
        start = home
    return {"folders": folders, "drives": _drives(), "home": home,
            "start": start, "recent_count": len(state.get("recent", [])),
            "history_count": sum(len(_entries(state, g)) for g in GROUPS)}


def crumbs(path: str) -> list[dict]:
    """The path broken into clickable pieces, root first."""
    path = os.path.abspath(path)
    out = []
    while True:
        head, tail = os.path.split(path)
        if not tail:
            out.append({"label": path, "path": path})
            break
        out.append({"label": tail, "path": path})
        path = head
    return list(reversed(out))


def _hidden(entry) -> bool:
    if entry.name.startswith("."):
        return True
    try:
        return bool(entry.stat(follow_symlinks=False).st_file_attributes
                    & (_FILE_ATTRIBUTE_HIDDEN | _FILE_ATTRIBUTE_SYSTEM))
    except (OSError, AttributeError):
        return False


def listing(path: str, show_all: bool = False) -> dict:
    """
    What is in one folder: its sub-folders, and the model files in it.

    `show_all` adds the files Meshwright cannot open, so that a model with an
    unexpected extension can still be found and tried.
    """
    if not path:
        path = places()["start"]
    path = os.path.abspath(path)
    result = {"path": path, "crumbs": crumbs(path), "folders": [], "files": [],
              "parent": os.path.dirname(path) if os.path.dirname(path) != path else None,
              "error": None, "other_files": 0, "truncated": False}
    from engine import fetch
    folders, files, others, seen, looked = [], [], 0, 0, 0
    remote = _remote(path, {})
    try:
        # Opening it is the test. Asking first whether it exists gives the wrong
        # answer for a folder that is there but closed to you: the check fails the
        # same way a missing one does, and the person is told it was deleted.
        with os.scandir(path) as entries:
            for entry in entries:
                seen += 1
                if seen > MAX_ENTRIES:
                    result["truncated"] = True
                    break
                try:
                    if _hidden(entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        folders.append({"name": entry.name, "path": entry.path, "is_dir": True})
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    ext = os.path.splitext(entry.name)[1].lower()
                    known = ext in LOAD_EXTENSIONS
                    stat = None
                    if ext == ".zip":
                        # Only a ZIP with a model in it is one to offer (a folder of
                        # Downloads holds plenty that are not). Read on this computer only,
                        # never one kept online only (reading would download it), and only
                        # so many new ones per listing: past that it is offered as it is.
                        stat = entry.stat()
                        known = fetch.known_models(entry.path, stat)
                        if known is None:
                            cloud = getattr(stat, "st_file_attributes", 0) & _CLOUD_ONLY
                            if looked < MAX_ZIP_LOOKS and not remote and not cloud:
                                looked += 1
                                known = fetch.has_models(entry.path, stat)
                            else:
                                known = True
                    if not known:
                        others += 1
                        if not show_all:
                            continue
                    stat = stat or entry.stat()
                    files.append({"name": entry.name, "path": entry.path, "is_dir": False,
                                  "ext": ext, "known": known, "size": stat.st_size,
                                  "size_text": size_text(stat.st_size), "modified": stat.st_mtime})
                except OSError:
                    continue                     # one unreadable entry is not a broken folder
    except PermissionError:
        result["error"] = i18n.t("engine.browse.no_access")
        return result
    except FileNotFoundError:
        result["error"] = i18n.t("engine.browse.gone")
        return result
    except NotADirectoryError:
        result["error"] = i18n.t("engine.browse.a_file")
        return result
    except OSError as trouble:
        # A drive that is not ready (an empty card reader, a disconnected share)
        # lands here, and the reason is worth showing rather than swallowing.
        result["error"] = i18n.t("engine.browse.unopened", why=trouble.strerror or i18n.t("engine.browse.unknown_reason"))
        return result

    folders.sort(key=lambda e: e["name"].lower())
    files.sort(key=lambda e: e["name"].lower())
    result["folders"], result["files"], result["other_files"] = folders, files, others
    return result


def note_folder(path: str):
    """Remember where the user was, so the next Open starts there."""
    if path and os.path.isdir(path):
        # Read, changed and written back under the lock like every other change to the
        # history: without it, a file opened while a folder listing was being noted
        # could be written over and lost. (isdir stays outside: a dead network drive
        # can keep it waiting, and nothing else should wait with it.)
        with _lock:
            state = _read_state()
            state["folder"] = os.path.abspath(path)
            _write_state(state)
