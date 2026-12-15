"""
Watch a folder: a model that appears in it while Meshwright is open is opened, in a
tab of its own, as if it had been dropped in. Point it at ComfyUI's output folder,
or the folder Blender exports to, and every new model shows up by itself.

How it decides:
- Only what is new. The folder is read once when watching starts; what is already
  there is left alone. A file saved over again later counts as new (the window then
  opens the new version, not the tab of the old one).
- Only finished files. A file is opened once its size and time have stayed the same
  for SETTLE seconds and it can be read, so a model still being written is never
  opened half-way. Names that say "not finished" (.part, .tmp, .crdownload, ~ or .
  at the start) are skipped.
- Only models and ZIPs (validation.LOAD_EXTENSIONS + .zip). Nothing is run.
- At most PER_SCAN files at once: a whole folder copied in opens the newest few and
  says how many more there are, rather than filling the window with tabs.
- Subfolders only when asked for, MAX_DEPTH deep, and never Meshwright's own folder
  (opening a ZIP puts files there, which would then be "new").
- Never what Meshwright itself saves: an export into the watched folder, a batch fix's
  copies, a model pack (`note_written`, called by the code that writes them).
- It reads names and sizes, no file contents, every INTERVAL seconds, and stops by
  itself, saying why, when the folder goes away or holds more than MAX_ENTRIES.
- One window per folder. With two Meshwright windows open, the first to watch a
  folder keeps it (`claim`, a named Windows mutex that goes when that window does);
  the other says so instead of opening every model a second time. Only the same
  folder counts: one window watching a folder with its subfolders and another
  watching a folder inside it both open what arrives there (rare, and left so).

Polling rather than Windows change notifications: no new library, and it works the
same on a network drive, where notifications often do not arrive.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import threading
import time

from engine.validation import LOAD_EXTENSIONS, ValidationError

INTERVAL = 1.5
SETTLE = 1.0
PER_SCAN = 3
MAX_DEPTH = 3
MAX_ENTRIES = 20000
EXTENSIONS = frozenset(LOAD_EXTENSIONS) | {".zip"}
_UNFINISHED = (".part", ".tmp", ".crdownload", ".download", ".partial", ".!ut")
WRITTEN_KEEP = 600.0            # seconds a file Meshwright wrote is remembered as its own

_written: dict[str, float] = {}
_written_lock = threading.Lock()


def note_written(path) -> None:
    """Meshwright is about to write (or has just written) this file: a watch leaves it alone."""
    try:
        key = _norm(str(path))
    except (TypeError, ValueError):
        return
    now = time.monotonic()
    with _written_lock:
        for old in [k for k, t in _written.items() if now - t > WRITTEN_KEEP]:
            del _written[old]
        _written[key] = now


def _ours(path: str) -> bool:
    with _written_lock:
        when = _written.get(_norm(path))
    return when is not None and time.monotonic() - when <= WRITTEN_KEEP


def _app_folder() -> str:
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(root, "Meshwright")


def _norm(path: str) -> str:
    # realpath, so one file has one spelling however it was reached: through a linked
    # folder or junction, a Windows short (8.3) name, or another capitalisation.
    return os.path.normcase(os.path.realpath(path))


def _inside(child: str, parent: str) -> bool:
    child, parent = _norm(child), _norm(parent)
    return child == parent or child.startswith(parent.rstrip("\\/") + os.sep)


def check_folder(folder, subfolders: bool = False) -> str:
    """The folder to watch, as a full path, or ValidationError saying why not."""
    if not isinstance(folder, str) or not folder.strip():
        raise ValidationError("Choose a folder to watch.")
    full = os.path.abspath(os.path.expanduser(folder.strip().strip('"')))
    if not os.path.isdir(full):
        raise ValidationError(f"There is no folder at {full}.")
    # Through a junction or a short (8.3) name the same folder has another spelling.
    real, app = os.path.realpath(full), os.path.realpath(_app_folder())
    if _inside(real, app) or (subfolders and _inside(app, real)):
        raise ValidationError(
            "That folder holds Meshwright's own working files, which change whenever a model is "
            "opened. Choose the folder your models are saved in instead.")
    return full


def _wanted(name: str) -> bool:
    low = name.lower()
    if low.startswith((".", "~")) or low.endswith(_UNFINISHED):
        return False
    return os.path.splitext(low)[1] in EXTENSIONS


class TooMany(Exception):
    pass


class WatchedElsewhere(ValidationError):
    """Another Meshwright window is watching this folder already."""


def elsewhere_message(folder: str) -> str:
    return (f"Another Meshwright window is already watching {folder}, so new models open there. "
            "To watch it here instead, stop watching in that window (or close it), then choose it here "
            "(Open model, then Watch a folder…).")


_kernel = None


def _k32():
    """kernel32 with the types of the two calls used here (a handle is 64 bits wide)."""
    global _kernel
    if _kernel is None:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = wintypes.HANDLE
        k.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
        k.CloseHandle.restype = wintypes.BOOL
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        _kernel = k
    return _kernel


class _Claim:
    """This process's hold on one folder (a mutex handle; None where there is no such thing)."""

    def __init__(self, key: str, handle=None):
        self.key, self._handle = key, handle
        self.alive = True

    def release(self) -> None:
        handle, self._handle, self.alive = self._handle, None, False
        if handle:
            _k32().CloseHandle(handle)


def _claim_key(folder: str) -> str:
    real = _norm(os.path.realpath(folder))
    return hashlib.blake2b(real.encode("utf-8", "surrogatepass"), digest_size=10).hexdigest()


def claim(folder: str):
    """
    A hold on watching `folder` for this window, or None when another Meshwright window
    holds it. Windows ends the hold when the process ends, however it ends, so a window
    that crashed never keeps a folder from being watched. Where it cannot be told (not
    Windows, or Windows refused), the hold is given: watching twice beats not at all.
    """
    key = _claim_key(folder)
    if os.name != "nt":
        return _Claim(key)
    import ctypes
    kernel = _k32()
    ctypes.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, f"Local\\Meshwright-watch-{key}")
    already = ctypes.get_last_error() == 183                   # ERROR_ALREADY_EXISTS
    if not handle:
        return _Claim(key)
    if already:
        kernel.CloseHandle(handle)
        return None
    return _Claim(key, handle)


def scan(folder: str, subfolders: bool, limit: int | None = None) -> dict:
    """{path: (size, mtime_ns)} of the model files in `folder`. TooMany past `limit` entries."""
    limit = MAX_ENTRIES if limit is None else limit
    found: dict[str, tuple[int, int]] = {}
    seen = 0
    pending = [(folder, 0)]
    while pending:
        where, depth = pending.pop()
        try:
            with os.scandir(where) as entries:
                for entry in entries:
                    seen += 1
                    if seen > limit:
                        raise TooMany
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if subfolders and depth < MAX_DEPTH and not entry.name.startswith("."):
                                pending.append((entry.path, depth + 1))
                            continue
                        if not _wanted(entry.name) or not entry.is_file(follow_symlinks=False):
                            continue
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    found[entry.path] = (info.st_size, info.st_mtime_ns)
        except OSError:
            if where == folder:
                raise
    return found


def _finished(path: str, stamp) -> bool:
    """
    Whether the file is complete: its real size and time (a folder listing can show
    old ones while it is written) are what the listing said, and, on Windows, nobody
    has it open for writing (an open that shares nothing is refused until the writer
    has closed it).
    """
    try:
        info = os.stat(path)
    except OSError:
        return False
    if (info.st_size, info.st_mtime_ns) != tuple(stamp):
        return False
    if os.name != "nt":
        try:
            with open(path, "rb") as handle:
                handle.read(1)
            return True
        except OSError:
            return False
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32
    kernel.CreateFileW.restype = wintypes.HANDLE
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80, None)   # GENERIC_READ, no sharing, OPEN_EXISTING
    if handle in (None, wintypes.HANDLE(-1).value):
        return False
    kernel.CloseHandle(handle)
    return True


class FolderWatch:
    """
    `on_found(paths)` gets the new, finished model files of one scan (newest first, at
    most PER_SCAN); `on_note(text, kind)` gets anything the person should be told
    ("info" or "error"). Both are called on the watching thread.
    """

    def __init__(self, on_found, on_note=None, interval: float = INTERVAL, settle: float = SETTLE,
                 clock=time.monotonic, claimer=None):
        self.on_found = on_found
        self.on_note = on_note or (lambda text, kind: None)
        self.interval = interval
        self.settle = settle
        self.clock = clock
        self.folder: str | None = None
        self.subfolders = False
        self.opened = 0
        self.stopped_because = ""
        self._known: dict[str, tuple[int, int]] = {}
        self._pending: dict[str, tuple[tuple[int, int], float]] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._generation = 0
        self._claimer = claimer or claim
        self._claim = None                 # this window's hold on the folder watched

    @property
    def watching(self) -> bool:
        return self.folder is not None

    def status(self) -> dict:
        return {"watching": self.watching, "folder": self.folder or "", "subfolders": self.subfolders,
                "opened": self.opened, "stopped_because": self.stopped_because}

    def start(self, folder: str, subfolders: bool = False, thread: bool = True) -> dict:
        full = check_folder(folder, bool(subfolders))
        try:
            known = scan(full, bool(subfolders))
        except TooMany:
            raise ValidationError(
                f"{full} holds more than {MAX_ENTRIES:,} files{' with its subfolders' if subfolders else ''}, "
                "too many to watch. Choose the folder your models are saved in.") from None
        except OSError as exc:
            raise ValidationError(f"{full} cannot be read ({exc.strerror or exc}).") from None
        with self._lock:
            # Decided and swapped under the lock: a stop on the watching thread (the folder
            # gone) cannot let go of the hold between the look and the swap.
            held = self._claim
            if held is not None and held.alive and held.key == _claim_key(full):
                mine = held                              # watching it again here: still ours
            else:
                mine = self._claimer(full)
                if mine is None:
                    raise WatchedElsewhere(elsewhere_message(full))
            old, self._claim = self._claim, mine
            self._generation += 1
            self.folder, self.subfolders = full, bool(subfolders)
            self._known, self._pending = known, {}
            self.opened, self.stopped_because = 0, ""
            generation = self._generation
        if old is not None and old is not mine:
            old.release()
        if thread:
            self._wake.set()                       # an older loop notices and ends
            self._wake = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(generation, self._wake),
                                            name="meshwright-watch", daemon=True)
            self._thread.start()
        return self.status()

    def stop(self, because: str = "") -> dict:
        with self._lock:
            self._generation += 1
            self.folder = None
            self._known, self._pending = {}, {}
            self.stopped_because = because
            held, self._claim = self._claim, None
        if held is not None:
            held.release()
        self._wake.set()
        return self.status()

    def _run(self, generation: int, wake: threading.Event) -> None:
        while not wake.wait(self.interval):
            if generation != self._generation:
                return
            with contextlib.suppress(Exception):    # noqa: BLE001 - one bad scan must not end the watch
                self.poll(generation)

    def poll(self, generation: int | None = None) -> list[str]:
        """One look at the folder. Returns the files handed to on_found."""
        with self._lock:
            if self.folder is None or (generation is not None and generation != self._generation):
                return []
            folder, subfolders = self.folder, self.subfolders
        try:
            now_seen = scan(folder, subfolders)
        except TooMany:
            self._give_up(generation, f"{folder} now holds more than {MAX_ENTRIES:,} files, too many to "
                                      "watch. Watching stopped.")
            return []
        except OSError:
            if not os.path.isdir(folder):
                self._give_up(generation, f"{folder} is no longer there (renamed, deleted, or a drive "
                                          "taken out). Watching stopped.")
            return []
        now = self.clock()
        candidates: list[str] = []
        with self._lock:
            if self.folder != folder or (generation is not None and generation != self._generation):
                return []
            for path, stamp in now_seen.items():
                if self._known.get(path) == stamp:
                    continue
                if _ours(path):
                    self._known[path] = stamp                    # Meshwright wrote it
                    self._pending.pop(path, None)
                    continue
                waiting = self._pending.get(path)
                if waiting is None or waiting[0] != stamp:
                    self._pending[path] = (stamp, now)          # new, or still changing
                    continue
                if stamp[0] > 0 and now - waiting[1] >= self.settle:
                    candidates.append(path)
            for path in list(self._pending):
                if path not in now_seen:
                    del self._pending[path]                      # gone before it finished
        # Opening files can be slow on a network drive: not while holding the lock.
        done = [p for p in candidates if _finished(p, now_seen[p])]
        ready: list[tuple[int, str]] = []
        with self._lock:
            if self.folder != folder or (generation is not None and generation != self._generation):
                return []
            ready = sorted(((now_seen[p][1], p) for p in done if p in self._pending), reverse=True)
            for _, path in ready:
                self._known[path] = now_seen[path]
                self._pending.pop(path, None)
            # Gone files are forgotten, so the same name saved again is new again.
            self._known = {p: s for p, s in self._known.items() if p in now_seen}
            taken = [p for _, p in ready[:PER_SCAN]]
            self.opened += len(taken)
        if taken:
            self.on_found(taken)
        rest = [os.path.basename(p) for _, p in ready[PER_SCAN:]]
        if rest:
            named = ", ".join(rest[:5]) + (f" and {len(rest) - 5} more" if len(rest) > 5 else "")
            self.on_note(f"{len(rest)} more new model{'s' if len(rest) != 1 else ''} arrived in {folder} at once "
                         f"and {'were' if len(rest) != 1 else 'was'} not opened, so the window does not fill with "
                         f"tabs: {named}. Open {'them' if len(rest) != 1 else 'it'} from Open model.", "info")
        return taken

    def _give_up(self, generation, because: str) -> None:
        with self._lock:
            if generation is not None and generation != self._generation:
                return
        self.stop(because)
        self.on_note(because, "error")
