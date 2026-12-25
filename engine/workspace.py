"""
Several models open at once: one `MeshService` per tab, under a `Workspace`.

docs/design/MODEL_TABS.md §4 is the design; this is Phase 2 of it, the engine side.
The window still shows one model (the tab strip is Phase 3), so everything here is
written to behave exactly like the single service it replaces when only one tab is
ever used: `AppApi.svc` is `Workspace.active_service()`, loading with
`target="replace"` reuses the open model's service, and closing the last tab clears
that service and keeps it, as `MeshService.clear()` always did.

**Why one service per tab.** Every mixin (texture, colour, pack, park) works
against `self` and keeps working unchanged. Only the batch runner, which never
touched the open model, moves up here: it is one per window, not one per model.

**Memory** (§4.4). A tab switched away from is *trimmed* (`MeshService.trim`):
caches that are quick to rebuild go, the display copy stays, so showing it again
is quick. A tab is *parked* (`MeshService.park`, engine/park.py) only when the
`MemoryPolicy` says the inactive tabs are holding more than the machine can
spare. Parking happens on one background thread, under the tab's own lock, and
never on a tab that is busy, has a model pack in progress, or is on screen
(except when a batch starts, see `batch_start`).

**Heavy operations** (§4.7). pywebview runs every call from the page on a thread
of its own, so two repairs on two tabs would run at once with two peaks of
several GB. `heavy` lets one heavy operation run at a time across all tabs; the
rest wait their turn, in order, and each is told it is queued.
"""
from __future__ import annotations

import collections
import contextlib
import inspect
import itertools
import os
import queue
import threading
import time

from engine import fetch
from engine import i18n
from engine import memory as MEM
from engine import validation as V
from engine.demo_model import DEMO_NAME
from engine.service import MeshService, ServiceError

GIB = 1024 ** 3


# ====================================================================== memory policy
class MemoryPolicy:
    """
    How much memory inactive tabs may keep, and which tabs to park to keep to it.

    The numbers are §4.4's, measured on the machines described in §2:

        hot_budget = clamp(0.20 x total RAM - 0.25 GB, 0.75 GB, 12 GB)

    is what the inactive tabs may hold in memory together, and

        total RAM      max tabs in memory (the active one included)
        about 8 GB     2
        about 16 GB    3
        32 GB and up   5

    caps how many. "Low memory" is the machine's own available figure falling
    under max(1 GB, 12 % of total): then every inactive tab that can be parked is,
    because whatever is about to be asked of the machine (a load, a repair, the
    batch helper) needs it more than switching back quickly does.

    Every input can be given instead of measured, so tests can run a policy of a
    few kilobytes and a machine that is always short of memory.
    """

    MIN_BUDGET = int(0.75 * GIB)
    MAX_BUDGET = 12 * GIB
    LOW_FLOOR = 1 * GIB
    LOW_SHARE = 0.12
    # Starting a batch parks the model on screen too past this many faces: the batch
    # cover hides it, and the helper process needs the room more (§4.4).
    BATCH_ACTIVE_FACES = 1_000_000

    def __init__(self, total: int | None = None, available=None, hot_budget: int | None = None,
                 max_hot: int | None = None):
        self._total = total
        self._available = available             # a number, a callable, or None (psutil)
        self._hot_budget = hot_budget
        self._max_hot = max_hot

    def memory(self):
        """(total, available) bytes. available is None if it cannot be read."""
        total = self._total
        available = self._available() if callable(self._available) else self._available
        if total is None or available is None:
            try:
                import psutil
                vm = psutil.virtual_memory()
                total = int(vm.total) if total is None else total
                available = int(vm.available) if available is None else available
            except Exception:                    # noqa: BLE001 - no figure: no low-memory signal
                total = total or 8 * GIB
        return int(total), (None if available is None else int(available))

    def hot_budget(self, total: int) -> int:
        if self._hot_budget is not None:
            return int(self._hot_budget)
        return int(min(self.MAX_BUDGET, max(self.MIN_BUDGET, 0.20 * total - 0.25 * GIB)))

    def max_hot(self, total: int) -> int:
        """Tabs held in memory, the active one included (§4.4's table)."""
        if self._max_hot is not None:
            return int(self._max_hot)
        # Windows reports a little under the installed size (7.8 GB for "8 GB"), so
        # the rows are told apart halfway between them.
        if total < 12 * GIB:
            return 2
        if total < 24 * GIB:
            return 3
        return 5

    def is_low(self, total: int, available) -> bool:
        if available is None:
            return False
        return available < max(self.LOW_FLOOR, self.LOW_SHARE * total)

    def choose(self, inactive_hot: list, candidates: list, active_hot: bool, total: int, available) -> list:
        """
        Which of `candidates` (inactive, in memory, free to park; least recently
        used first) to park. `inactive_hot` is every inactive tab in memory,
        including the ones that cannot be parked right now, since they hold memory
        all the same.
        """
        if self.is_low(total, available):
            return list(candidates)
        count = len(inactive_hot) + (1 if active_hot else 0)
        held = sum(t.resident_bytes for t in inactive_hot)
        limit, budget = self.max_hot(total), self.hot_budget(total)
        victims = []
        for tab in candidates:
            if count <= limit and held <= budget:
                break
            victims.append(tab)
            count -= 1
            held -= tab.resident_bytes
        return victims

    def describe(self) -> dict:
        total, available = self.memory()
        return {"total": total, "available": available, "hot_budget": self.hot_budget(total),
                "max_hot": self.max_hot(total), "low": self.is_low(total, available)}


# ====================================================================== one heavy operation
class HeavyGate:
    """
    One heavy operation at a time, across every tab, served in the order asked.

    Re-entrant for the thread that holds it, so an operation that runs another
    inside it (Fix ring repairs first; an API method that calls another) goes
    straight through instead of waiting for itself.

    Why this cannot deadlock: the gate is only ever taken *outside* every other
    lock. AppApi takes it at the top of the call, before the tab's lock
    (`_heavy` in app.py), and the workspace takes it before it calls into a
    service (`open`, `recover`). Nothing takes it while holding a tab's lock, so
    no thread can hold a tab and wait for the gate while the gate's holder waits
    for that tab. The workspace's own lock is only ever held for bookkeeping,
    never across a wait. The parking thread never takes the gate at all.
    """

    def __init__(self):
        self._cond = threading.Condition()
        self._owner = None
        self._depth = 0
        self._waiting = collections.deque()
        self.holder = None                       # {"operation", "tab_id", "since"} while held

    @property
    def busy(self) -> bool:
        return self._owner is not None

    @property
    def queued(self) -> int:
        return len(self._waiting)

    def held_by_me(self) -> bool:
        return self._owner == threading.get_ident()

    def _take(self, me, operation, tab_id):
        self._owner, self._depth = me, 1
        self.holder = {"operation": operation, "tab_id": tab_id, "since": time.time()}

    @contextlib.contextmanager
    def hold(self, operation: str, tab_id=None, on_queued=None):
        """Hold the gate for the block. Yields True for the outermost hold on this thread."""
        me = threading.get_ident()
        wait_for = None
        with self._cond:
            if self._owner == me:
                self._depth += 1
                outer = False
            elif self._owner is None and not self._waiting:
                self._take(me, operation, tab_id)
                outer = True
            else:
                wait_for = dict(self.holder or {})
                self._waiting.append(me)
                outer = True
        if wait_for is not None:
            if on_queued is not None:
                with contextlib.suppress(Exception):
                    on_queued(wait_for)
            with self._cond:
                try:
                    while self._owner is not None or self._waiting[0] != me:
                        self._cond.wait()
                except BaseException:
                    self._waiting.remove(me)
                    self._cond.notify_all()
                    raise
                self._waiting.popleft()
                self._take(me, operation, tab_id)
        try:
            yield outer
        finally:
            with self._cond:
                self._depth -= 1
                if self._depth == 0:
                    self._owner = None
                    self.holder = None
                    self._cond.notify_all()


# The heavy operations by the names the window gives them (its buttons and cards), for
# the notice a queued request gets: "Queued: Simplify on b.stl". Decimate, Smart
# retopology and Reduce by % are all the Simplify card. The English here is the key
# set; what the person reads is engine.workspace.doing.<operation> (see _doing).
_DOING = {
    "load": "Opening", "repair": "Repair", "fix_slivers": "Fix slivers", "smooth": "Smooth",
    "simplify": "Simplify", "retopo": "Simplify", "optimize_pieces": "Simplify pieces",
    "merge_pieces": "Merge pieces", "thicken_walls": "Thicken walls", "wall_check": "Wall check",
    "printability": "Print check", "reduce_colours": "Colour reduction", "colours_from_picture": "Colours from a picture",
    "picture_colours": "Colours from a picture", "full_colour": "Full colour",
    "tidy_colours": "Tidy colours", "colour_details": "Colour the details",
    "fix_stray_colours": "Fix stray colours", "find_details": "Find details", "unwrap": "UV unwrap", "pbr_gen": "Make texture maps",
    "bake_glb": "Save textured GLB", "fix_ring": "Ring fix", "pack": "Model pack",
    "recover": "Recovery", "make_printable": "Make printable",
    "cut_plane": "Cut", "cut_flat_bottom": "Cut flat bottom", "cut_to_fit": "Cut to fit",
    "figure_cuts": "Find the parts", "split_figure": "Split the figure",
    "suggest_cuts": "Suggest cuts", "make_cuts": "Make the cuts", "cuts_savings": "What the cuts save", "check_motion": "Check the motion",
    "fit_strip": "Fit test strip",
    "lay_out": "Lay out", "weld_pieces": "Weld pieces",
    "overhang": "Show overhangs", "orient": "Stand for printing", "add_plinth": "Plinth",
    "hollow": "Hollow", "add_drain": "Drain hole", "materials": "Skins and inside",
    "fur": "Fur and hair",
}


def _doing(operation, otherwise: str) -> str:
    """An operation by its card's name in the person's language; `otherwise` (an id) if it has none."""
    return i18n.t(f"engine.workspace.doing.{operation}" if operation in _DOING else otherwise)


def queued_words(mine: str, mine_on, theirs: str, theirs_on) -> tuple:
    """
    Title and body of the notice for a request that waits its turn: what it is and which
    model it is for, then what it waits for and on which model (`*_on` a file name, or None).
    """
    title = (i18n.t("engine.workspace.queued_on", what=mine, name=mine_on) if mine_on
             else i18n.t("engine.workspace.queued", what=mine))
    other = i18n.t("engine.workspace.job_on", what=theirs, name=theirs_on) if theirs_on else theirs
    return title, i18n.t("engine.workspace.queued_body", other=other)


def _whole(x) -> str:
    """A whole number as the English has always written it ("1234"); grouped in other languages."""
    return f"{x:.0f}" if i18n.language() == "en" else i18n.number(x, 0)


def _accepts(fn, name: str) -> bool:
    """Whether `fn` takes a keyword `name` (or any keyword)."""
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == name or p.kind is p.VAR_KEYWORD for p in params)


def _same_file(path) -> str | None:
    if not path:
        return None
    if path == DEMO_NAME:
        return DEMO_NAME
    try:
        return os.path.normcase(os.path.abspath(str(path)))
    except (TypeError, ValueError):
        return None


def _file_stamp(path) -> tuple | None:
    """(size, time) of a model file as it is now; None when it cannot be read."""
    if not path or path == DEMO_NAME:
        return None
    try:
        info = os.stat(path)
    except (OSError, TypeError, ValueError):
        return None
    return (info.st_size, info.st_mtime_ns)


def _tab_name(path) -> str:
    if not path:
        return i18n.t("engine.workspace.untitled")
    if path == DEMO_NAME:
        return i18n.t("engine.workspace.demo")
    return os.path.basename(str(path))


def _changed(svc) -> bool:
    """
    Anything done to a model since it was opened: a step of history after the load, or
    one to redo. A recovered model counts as changed (closing it loses the recovered work).
    """
    if svc is None:
        return False
    states = list(svc._states)
    if not states:
        return False
    return len(states) > 1 or bool(svc._redo) or states[0].operation != "load"


def _undone(svc) -> bool:
    """
    Changed, but every change undone: back as the model was opened, with steps to redo.
    Closing still loses those, so it still asks; it just says so in those words.
    """
    if svc is None:
        return False
    states = list(svc._states)
    return len(states) == 1 and states[0].operation == "load" and bool(svc._redo)


def _never_saved(folder: str) -> bool:
    """A tab folder with no tab.json and no finished array: its first save never completed."""
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    return "tab.json" not in names and not any(n.endswith((".npy", ".npyz", ".json")) for n in names)


def _restored_words(out: dict) -> str:
    """The console line after tabs came back at start."""
    n = out.get("restored") or 0
    parts = []
    if n:
        if out.get("reason") == "crash":
            parts.append(i18n.t("engine.workspace.restored_crash", count=n))
        elif out.get("reason") == "update":
            parts.append(i18n.t("engine.workspace.restored_update", count=n))
        else:
            parts.append(i18n.t("engine.workspace.restored", count=n))
    for s in out.get("skipped") or []:
        parts.append(i18n.t("engine.workspace.not_back", name=s["name"], why=str(s["why"]).rstrip(".")))
    return ". ".join(parts) + "."


# ====================================================================== a tab
class Tab:
    """One open model. See §4.1."""

    def __init__(self, tab_id: str, svc: MeshService):
        self.id = tab_id
        self.svc = svc
        self.name = _tab_name(svc.file_path)
        self.keep = None                    # the objects chosen from the file, if not all
        self.file_stamp = None              # the file's (size, time) when it was opened here
        self.last_used = time.monotonic()
        self.resident_bytes = 0
        self.thumb = None                   # a small picture from the window (P4)
        self.pins = 0                       # a heavy operation on this tab is running or queued
        self.park_dir = None                # None: the service's own park folder
        self._transient = None              # "parking" | "restoring" while that is happening
        self.detached = False               # on screen in a window of its own (never parked)

    @property
    def status(self) -> str:
        if self._transient:
            return self._transient
        return "parked" if self.svc._parked else "hot"

    @property
    def busy(self) -> bool:
        """Something holds the model right now (an operation, or parking it)."""
        lock = self.svc.lock
        if lock.acquire(blocking=False):
            lock.release()
            return False
        return not self.svc._autosaving          # its recovery copy being written is not "busy"

    @property
    def pinned(self) -> bool:
        """Must not be parked: busy, an operation queued for it, or a model pack being made."""
        return self.pins > 0 or self.svc._pack is not None or self.busy or self.detached

    def has_model(self) -> bool:
        return bool(self.svc._states)

    def pristine(self) -> bool:
        """Still exactly as opened: one step, nothing to redo. §7 lets an open replace it."""
        states = list(self.svc._states)
        return (len(states) == 1 and not self.svc._redo
                and states[0].operation == "load" and self.svc._pack is None)

    def info(self, active: str | None) -> dict:
        states = list(self.svc._states)
        top = states[-1] if states else None
        stats = top.analysis["stats"] if top is not None and top.analysis else {}
        return {
            "id": self.id, "name": self.name, "file_path": self.svc.file_path,
            "faces": int(stats.get("face_count", 0)), "state_id": top.id if top is not None else None,
            "modified": _changed(self.svc), "undone": _undone(self.svc),
            "status": self.status, "busy": self.busy, "pinned": self.pinned,
            "active": self.id == active, "bytes": int(self.resident_bytes),
            "has_thumb": self.thumb is not None, "detached": self.detached,
        }


# ====================================================================== the workspace
class Workspace:
    """
    Every open model, which one is on screen, the memory they may use, and the
    batch runner.

    `service`: an existing MeshService to start from (what `AppApi(service)` was
    always given). Until a model is opened it is the empty service
    `active_service()` hands out, so every "No model loaded." answer stays as it
    was; opening into it makes it the first tab.

    `push(event)` is told {tab_id, status, name, active} whenever a tab opens,
    closes, parks, comes back or becomes active (the window's `tabEvent`).

    `background=False` runs parking and trimming on the calling thread, for
    tests that want to look at the result straight away.

    `park_root`: with autosave off, the folder every tab's undo and park files go
    under (each in a folder of its own inside it) instead of the system's temp
    folder. The MCP server gives one it deletes when it ends.
    """

    # pywebview walks every public attribute of the window's API object and offers
    # what it finds to the page, reading each property as it goes (`batch` would
    # make a runner). The page talks to AppApi's own methods; it has no business
    # reaching in here. pywebview skips anything marked like this.
    _serializable = False

    def __init__(self, log=None, progress=None, autosave: bool = True, service: MeshService | None = None,
                 policy: MemoryPolicy | None = None, push=None, background: bool = True,
                 park_root: str | None = None):
        self.park_root = park_root
        self._raw_log = log or (lambda message, level="info": None)
        self._log_takes_tab = _accepts(self._raw_log, "tab_id")
        self._raw_progress = progress or (lambda **event: None)
        self._push = push or (lambda event: None)
        # Bring a tab's own window forward (set by the window: app.py); None in scripts.
        self.on_focus_window = None
        self.policy = policy or MemoryPolicy()
        self.heavy = HeavyGate()
        self.background = background
        self.tabs: dict[str, Tab] = {}
        self.order: list[str] = []
        self.active: str | None = None
        self._lock = threading.RLock()
        self._ids = itertools.count(1)
        self._batch = None
        self._jobs: queue.Queue = queue.Queue()
        self._pending = set()
        self._worker = None
        self._closed = False
        self._low_at = -1e18
        # This window's session folder (engine/session_store.py SessionRun): every
        # tab's recovery copy is a folder in it, and workspace.json lists them.
        self.run = None
        self.restored = None                     # what restore_previous brought back, for the window
        if service is not None:
            self.autosave = getattr(service, "store", None) is not None
            if self.autosave:
                # A service made on its own made a run of its own: it is this window's now.
                self.run = service.store.run
                service.store._owns_run = False
            self._blank = service
        else:
            self.autosave = bool(autosave)
            self._blank = self._make_service(None)

    # ------------------------------------------------------------ services and callbacks
    def _make_service(self, tab_id) -> MeshService:
        """
        A new service. Its own session folder: the default name is to the second, and
        two tabs opened in the same second would have shared one, each deleting the
        other's snapshots on close. The first service keeps the default name, so a
        window used with one model writes exactly what it always did.
        """
        svc = MeshService(log=self._raw_log, progress=self._raw_progress, autosave=False)
        if self.park_root:
            svc.park_home = self.park_root
        if self.autosave:
            from engine.session_store import SessionStore
            svc.store = SessionStore(run=self._session_run())
        return svc

    def _session_run(self):
        """This window's session folder, made when the first model needs it."""
        if self.run is None:
            from engine.session_store import SessionRun
            with self._lock:
                if self.run is None:
                    self.run = SessionRun.create()
        return self.run

    def _save_workspace(self, state: str = "open", reason=None) -> None:
        """
        workspace.json: the tabs in order, the one on screen, each one's folder, name
        and file (§5f). Written whenever they change; tiny, and replaced in one step.
        A failure to write it is said once and never stops anything: the tab folders
        themselves are found at the next start even without it.
        """
        run = self.run
        if run is None:
            return
        with self._lock:
            entries = []
            for tid in self.order:
                tab = self.tabs.get(tid)
                store = getattr(tab.svc, "store", None) if tab is not None else None
                if store is None or not tab.has_model() or store.run is not run:
                    continue
                entries.append({"id": tab.id, "folder": os.path.basename(store.dir), "name": tab.name,
                                "file_path": tab.svc.file_path, "keep": tab.keep,
                                "stamp": list(tab.file_stamp) if tab.file_stamp else None})
            active = self.active if any(e["id"] == self.active for e in entries) else None
        if state == "restore":
            entries += [{"id": None, "folder": t, "name": None, "file_path": None, "keep": None}
                        for t in self._orphans(entries)]
        try:
            run.write(entries, active, state, reason)
        except OSError as why:
            if not getattr(self, "_run_warned", False):
                self._run_warned = True
                self._say(i18n.t("engine.workspace.list_not_saved", folder=run.dir, why=why), "warn")

    def _orphans(self, entries) -> list:
        """Tab folders of this run with a whole copy that no entry, closed tab or damaged one names."""
        from engine import session_store as SS
        run = self.run
        if run is None:
            return []
        named = {e["folder"] for e in entries} | set(run.closed) | {d.get("folder") for d in run.damaged}
        try:
            return [t for t in SS.tab_folders(run.dir)
                    if t not in named and SS._has_bundle(os.path.join(run.dir, t))]
        except OSError:
            return []

    def _bind(self, svc: MeshService, tab: Tab) -> None:
        """Make the service's log lines and progress events say which tab they are about."""
        raw = getattr(svc, "_ws_raw", None)
        if raw is None:
            raw = svc._ws_raw = (svc.log, svc._progress)
        raw_log, raw_progress = raw
        takes_tab = _accepts(raw_log, "tab_id")

        def log(message, level="info"):
            if takes_tab:
                raw_log(message, level, tab_id=tab.id)
            else:
                raw_log(message, level)

        def progress(**event):
            event["tab_id"] = tab.id
            # A tab not on screen says whose progress it is (§4.6). A tab still
            # being opened is not listed yet and is about to be on screen.
            if event.get("label") and tab.id in self.tabs and tab.id != self.active:
                event["label"] = f"{tab.name}: {event['label']}"
            raw_progress(**event)

        svc.log, svc._progress = log, progress

    @staticmethod
    def _unbind(svc: MeshService) -> None:
        raw = getattr(svc, "_ws_raw", None)
        if raw is not None:
            svc.log, svc._progress = raw
            svc._ws_raw = None

    def _say(self, message: str, level: str = "info", tab_id=None) -> None:
        with contextlib.suppress(Exception):
            if self._log_takes_tab and tab_id is not None:
                self._raw_log(message, level, tab_id=tab_id)
            else:
                self._raw_log(message, level)

    def _emit(self, tab: Tab, status: str | None = None) -> None:
        with contextlib.suppress(Exception):
            self._push({"tab_id": tab.id, "status": status or tab.status, "name": tab.name,
                        "active": tab.id == self.active})

    # ------------------------------------------------------------ which service
    def active_service(self) -> MeshService:
        """The service on screen; with no tab open, the empty one (never None)."""
        tab = self.tabs.get(self.active) if self.active else None
        if tab is not None:
            return tab.svc
        blank = self._blank
        if blank is None:
            with self._lock:
                if self._blank is None:
                    self._blank = self._make_service(None)
                blank = self._blank
        return blank

    @property
    def active_id(self) -> str | None:
        return self.active

    def _tab(self, tab_id) -> Tab:
        tab = self.tabs.get(str(tab_id)) if tab_id is not None else None
        if tab is None:
            raise ServiceError(i18n.t("engine.workspace.not_open"))
        return tab

    def _sync(self) -> None:
        """
        A model loaded straight into the empty service (a script, a test, the
        self-test) becomes a tab the first time the workspace is asked anything,
        so the workspace never loses sight of it.
        """
        with self._lock:
            if not self.tabs and self._blank is not None and self._blank._states:
                self._adopt_blank()

    def _adopt_blank(self) -> Tab:
        with self._lock:
            svc, self._blank = self._blank, None
            tab = Tab(f"t{next(self._ids)}", svc)
            self._bind(svc, tab)
            self.tabs[tab.id] = tab
            self.order.append(tab.id)
            self.active = tab.id
            return tab

    def _unadopt(self, tab: Tab) -> None:
        """Undo `_adopt_blank` after a first open that failed: back to no tabs."""
        with self._lock:
            self.tabs.pop(tab.id, None)
            if tab.id in self.order:
                self.order.remove(tab.id)
            self.active = None
            self._unbind(tab.svc)
            self._blank = tab.svc

    def has_model(self) -> bool:
        """Whether closing Meshwright would put any model away (the updater asks)."""
        if any(t.has_model() for t in list(self.tabs.values())):
            return True
        return self._blank is not None and bool(self._blank._states)

    def model_count(self) -> int:
        """How many models closing Meshwright would put away (0 when none; the updater asks)."""
        count = sum(1 for t in list(self.tabs.values()) if t.has_model())
        if not count and self._blank is not None and self._blank._states:
            count = 1
        return count

    def modified(self, tab_id) -> bool:
        """
        Whether a tab's model has been changed since it was opened: any step of history
        after the load, or one to redo. Read from the history, never from the state
        number, which keeps counting when a new file replaces an untouched tab.
        """
        tab = self.tabs.get(tab_id) if tab_id else None
        return _changed(tab.svc if tab is not None else self._blank)

    def undone(self, tab_id) -> bool:
        """Whether every change to a tab's model has been undone, leaving steps to redo."""
        tab = self.tabs.get(tab_id) if tab_id else None
        return _undone(tab.svc if tab is not None else self._blank)

    def live_sessions(self) -> set:
        """Session folders this window is writing to (never offered back as a crash)."""
        services = [t.svc for t in list(self.tabs.values())] + ([self._blank] if self._blank else [])
        out = {s.store.session_id for s in services if getattr(s, "store", None) is not None}
        if self.run is not None:
            out.add(self.run.name)
        return out

    # ------------------------------------------------------------ heavy operations
    @contextlib.contextmanager
    def heavy_op(self, operation: str, tab_id=None):
        """
        Hold `heavy` for one heavy operation on `tab_id` (the active tab if None).
        A request that has to wait is told so with a progress event of state
        "queued", carrying the tab it is for and what it waits for. When the
        wait is over one of state "begun" follows, for the notice to go: quick looks
        send nothing else. Before the operation starts, the memory budget is enforced with its tab excluded: an
        operation on a tab other than the one on screen needs room too (§4.4).
        """
        tab_id = tab_id if tab_id is not None else self.active
        tab = self.tabs.get(tab_id) if tab_id else None

        told = []

        def begun():
            if told:
                told.clear()
                self._raw_progress(state="begun", operation=operation, tab_id=tab_id)

        def queued(holder):
            told.append(True)
            other = self.tabs.get(holder.get("tab_id"))
            what = _doing(holder.get("operation"), "engine.workspace.another_job")
            mine = _doing(operation, "engine.workspace.this_job")
            title, body = queued_words(mine, tab.name if tab is not None else None,
                                       what, other.name if other is not None else None)
            self._raw_progress(state="queued", operation=operation, tab_id=tab_id,
                               label=f"{title}. {body}", title=title, body=body,
                               waiting_for=holder)
            self._say(f"{title}. {body}", "info", tab_id)

        if tab is not None:
            with self._lock:                     # several request threads may pin one tab
                tab.pins += 1
        try:
            with self.heavy.hold(operation, tab_id, on_queued=queued) as outer:
                begun()
                if outer:
                    with contextlib.suppress(Exception):
                        # English has always named the operation as the engine does; other
                        # languages name its card, which is what the person knows it by.
                        before = operation if i18n.language() == "en" else _doing(operation, "engine.workspace.this_job")
                        self.enforce_budget(i18n.t("engine.workspace.reason_before", what=before),
                                            exclude={tab_id})
                yield
        finally:
            begun()
            if tab is not None:
                with self._lock:
                    tab.pins -= 1

    # ------------------------------------------------------------ opening
    def _find_open(self, key, keep, unchanged: bool = False) -> Tab | None:
        """The tab that has this file (and these objects of it) open. `unchanged`: only
        if the file is still as it was when that tab opened it."""
        if key is None:
            return None
        wanted = None if keep is None else sorted(str(k) for k in keep)
        for tid in self.order:
            tab = self.tabs[tid]
            have = None if tab.keep is None else sorted(tab.keep)
            if _same_file(tab.svc.file_path) == key and have == wanted:
                if unchanged and (tab.file_stamp is None or tab.file_stamp != _file_stamp(tab.svc.file_path)):
                    continue
                return tab
        return None

    def _target(self, target: str, key, keep):
        """
        Where an open goes. "replace": the model on screen (today's behaviour).
        "new" (§7, the owner's decision): a file already open is switched to; a tab
        still exactly as opened is reused; otherwise a new tab.
        "new_tab" (New, Ctrl+N, the strip's "+"): the person asked for a tab of
        their own, so an untouched one is not reused; a file already open is still
        switched to rather than opened twice.
        "incoming" (a watched folder, Send to Meshwright): a tab of its own, as the
        person did not choose it here. A tab whose file has been saved over since it
        opened it is not switched to: the new version opens beside it, and the old tab
        keeps whatever was done in it. Only a tab still exactly as it opened that same
        file is reused, for its newer version.
        Returns ("focus", tab) | ("into", tab) | ("blank", None) | ("fresh", None).
        """
        with self._lock:
            self._sync()
            active = self.tabs.get(self.active) if self.active else None
            if target == "replace":
                return ("into", active) if active is not None else ("blank", None)
            found = self._find_open(key, keep, unchanged=(target == "incoming"))
            if found is not None:
                return ("focus", found)
            if active is None:
                # Every model open is in a window of its own: a new tab, not the empty service.
                return ("fresh", None) if self.tabs else ("blank", None)
            if target == "incoming":
                same = _same_file(active.svc.file_path) == key and active.keep is None and keep is None
                return ("into", active) if same and active.pristine() and not active.busy else ("fresh", None)
            if target == "new" and active.pristine() and not active.busy:
                return ("into", active)
            return ("fresh", None)

    def _load(self, target: str, key, keep, operation: str, loader, name_hint: str) -> dict:
        target = V.choice(target, "target", ("new", "new_tab", "replace", "incoming"), "new")
        how, tab = self._target(target, key, keep)
        if how == "focus" and tab.detached:
            if self.on_focus_window is not None:
                with contextlib.suppress(Exception):
                    self.on_focus_window(tab.id)
            raise ServiceError(i18n.t("engine.workspace.open_elsewhere", name=tab.name))
        if how == "focus":
            res = self.switch(tab.id)
            res["focused_existing"] = True
            return res
        previous = self.active
        # A newer version of a file already open goes right after the tab of the old one.
        beside = None
        if how == "fresh" and target == "incoming":
            with self._lock:
                beside = next((tid for tid in reversed(self.order)
                               if _same_file(self.tabs[tid].svc.file_path) == key), None)
        if how == "fresh":
            # Not listed until it has loaded: a file that cannot be opened leaves no
            # empty tab behind, and the tab on screen stays on screen meanwhile.
            tab_id = f"t{next(self._ids)}"
            tab = Tab(tab_id, self._make_service(tab_id))
            tab.name = name_hint
            self._bind(tab.svc, tab)
        elif how == "blank":
            tab = self._adopt_blank()
            tab.name = name_hint
        # Before reading it: a file saved over during a long load must not seem unchanged.
        stamp = _file_stamp(key) if key and key != DEMO_NAME else None
        with self.heavy_op(operation, tab.id):
            try:
                res = loader(tab.svc)
            except BaseException:
                if how == "fresh":
                    with contextlib.suppress(Exception):
                        tab.svc.close()
                elif how == "blank":
                    self._unadopt(tab)
                raise
        with self._lock:
            if how == "fresh":
                self.tabs[tab.id] = tab
                after = beside if beside in self.order else previous
                at = self.order.index(after) + 1 if after in self.order else len(self.order)
                self.order.insert(at, tab.id)
            self.active = tab.id
            tab.name = _tab_name(tab.svc.file_path)
            tab.keep = None if keep is None else [str(k) for k in keep]
            tab.file_stamp = stamp if _same_file(tab.svc.file_path) == key else _file_stamp(tab.svc.file_path)
            tab.last_used = time.monotonic()
            tab.thumb = None
        tab.resident_bytes = tab.svc.resident_bytes()
        if previous and previous != tab.id and previous in self.tabs:
            self._submit("trim", previous)
            self._emit(self.tabs[previous])
        self._emit(tab, "opened")
        self._save_workspace()
        self.enforce_budget("open")
        res["tab_id"] = tab.id
        return res

    def open(self, path: str, keep=None, target: str = "new", model: str | None = None) -> dict:
        """
        Open a model file. See `_target` for where it goes. A ZIP is unpacked first
        (engine/fetch.py) and the model in it opened: `model` names which one when it
        holds several (else fetch.ChooseModel says what is in it).
        """
        path = fetch.resolve(path, model)

        def loader(svc):
            return svc.load(path, keep=keep)
        return self._load(target, _same_file(path), keep, "load", loader, _tab_name(path))

    def open_demo(self, target: str = "new") -> dict:
        def loader(svc):
            return svc.load_demo()
        return self._load(target, DEMO_NAME, None, "load", loader, "demo")

    def recover(self, session: str, target: str = "replace") -> dict:
        """
        Recovery of one session left by version 2.2.0 (its last shape only). "replace"
        (as before): into the model on screen. "new_tab": a tab of its own, so the
        several models a 2.2.0 update restart kept can each come back. Sessions of this
        version come back whole at start instead (restore_previous).
        """
        def loader(svc):
            return svc.recover(session)
        target = "new_tab" if target == "new_tab" else "replace"
        return self._load(target, None, None, "recover", loader, "recovered")

    # ------------------------------------------------------------ switching
    @staticmethod
    def _gpu_matches(gpu_key, svc: MeshService) -> bool:
        """Whether the window still holds this tab's current state at this detail (P4)."""
        if not isinstance(gpu_key, (list, tuple)) or len(gpu_key) != 2:
            return False
        states = list(svc._states)
        if not states:
            return False
        try:
            if int(gpu_key[0]) != states[-1].id:
                return False
        except (TypeError, ValueError):
            return False
        mine, theirs = svc.preview_detail, gpu_key[1]
        if mine is None or theirs is None:
            return mine is None and theirs is None
        try:
            return abs(float(mine) - float(theirs)) < 1e-9
        except (TypeError, ValueError):
            return False

    def switch(self, tab_id, gpu_key=None) -> dict:
        """
        Put `tab_id` on screen and return its result, bringing it back from disk if
        it was parked. The tab left is trimmed in the background. If the tab is in
        the middle of an operation, this does not wait for it: the answer says
        `busy`, and the operation's own result (which carries the tab id) follows.
        """
        with self._lock:
            self._sync()
            tab = self._tab(tab_id)
            if tab.detached:
                raise ServiceError(i18n.t("engine.workspace.in_window", name=tab.name))
            previous, self.active = self.active, tab.id
            tab.last_used = time.monotonic()
        if previous and previous != tab.id and previous in self.tabs:
            self._submit("trim", previous)
            self._emit(self.tabs[previous])
        svc = tab.svc
        lock = svc.lock
        if not lock.acquire(timeout=0.05):
            if tab._transient != "parking" and not svc._autosaving:
                self._emit(tab)
                top = svc._states[-1] if svc._states else None
                return {"success": True, "tab_id": tab.id, "busy": True, "status": tab.status,
                        "state_id": top.id if top is not None else None, "switched_from": previous}
            lock.acquire()                       # being parked or saved: a fraction of a second
        try:
            if svc._parked:
                tab._transient = "restoring"
                self._emit(tab)
            res = svc.unpark(preview=not self._gpu_matches(gpu_key, svc))
        finally:
            tab._transient = None
            lock.release()
        tab.resident_bytes = svc.resident_bytes()
        self._emit(tab)
        if previous != tab.id:
            self._save_workspace()
        res["tab_id"] = tab.id
        res["switched_from"] = previous
        self.enforce_budget("switch")
        return res

    # ------------------------------------------------------------ closing
    def close_tab(self, tab_id=None) -> dict:
        """
        Close one tab (the active one if None). Its undo files and session folder go.
        Closing the last one leaves its service as the empty one, cleared, exactly as
        closing the model always did. With no tab open this is that service's clear().
        """
        with self._lock:
            self._sync()
            if not self.tabs:
                tab = None
            else:
                tab = self._tab(tab_id if tab_id is not None else self.active)
                if tab.busy and tab._transient != "parking":
                    raise ServiceError(i18n.t("engine.workspace.still_busy", name=tab.name))
                at = self.order.index(tab.id)
                del self.tabs[tab.id]
                self.order.remove(tab.id)
                if self.active == tab.id:
                    self.active = self._nearest_docked(at)
                last = not self.tabs
        if tab is None:
            return self.active_service().clear()
        # The list first: if Meshwright stops before the folder is gone, what is left
        # of it is older than the list that no longer names it, and is not brought back.
        self._save_workspace()
        svc = tab.svc
        if svc._pack is not None:
            with contextlib.suppress(Exception):
                svc.pack_cancel()
        res = svc.clear()
        if last:
            self._unbind(svc)
            with self._lock:
                self._blank = svc
        else:
            svc.close()
        MEM.let_go(tab.resident_bytes)
        self._emit(tab, "closed")
        if not last:
            res = dict(res, active=self.active)
            if self.active in self.tabs:
                self._emit(self.tabs[self.active])
        return res

    # ------------------------------------------------------------ windows of their own
    def _nearest_docked(self, at: int) -> str | None:
        """The tab to put on screen in the main window near position `at`: never one
        that is in a window of its own. Under the lock."""
        docked = [i for i in self.order if not self.tabs[i].detached]
        if not docked:
            return None
        return min(docked, key=lambda i: (abs(self.order.index(i) - at), self.order.index(i) < at))

    def detach(self, tab_id) -> dict:
        """
        Move a tab into a window of its own. It stays open, in the strip, and is never
        put away on disk while it has its own window. If it was on screen in the main
        window, the main window shows its nearest neighbour instead (`active`, or None).
        """
        with self._lock:
            self._sync()
            tab = self._tab(tab_id)
            if tab.detached:
                return {"success": True, "tab_id": tab.id, "active": self.active, "already": True}
            if not tab.has_model():
                raise ServiceError(i18n.t("engine.workspace.open_first"))
            tab.detached = True
            if self.active == tab.id:
                self.active = self._nearest_docked(self.order.index(tab.id))
            active = self.active
        self._emit(tab)
        self._save_workspace()
        return {"success": True, "tab_id": tab.id, "active": active}

    def dock(self, tab_id) -> dict:
        """Its own window closed: the tab is back in the main window's strip only."""
        with self._lock:
            tab = self.tabs.get(str(tab_id))
            if tab is None:
                return {"success": True, "closed": True}
            tab.detached = False
            tab.last_used = time.monotonic()
        self._emit(tab, "docked")
        return {"success": True, "tab_id": tab.id}

    def view(self, tab_id, gpu_key=None) -> dict:
        """
        A tab's result for the window of its own it is in, as `switch` gives it to the
        main window, without changing which tab the main window shows.
        """
        tab = self._tab(tab_id)
        svc = tab.svc
        lock = svc.lock
        if not lock.acquire(timeout=0.05):
            if tab._transient != "parking" and not svc._autosaving:
                top = svc._states[-1] if svc._states else None
                return {"success": True, "tab_id": tab.id, "busy": True, "status": tab.status,
                        "state_id": top.id if top is not None else None}
            lock.acquire()
        try:
            if svc._parked:
                tab._transient = "restoring"
                self._emit(tab)
            res = svc.unpark(preview=not self._gpu_matches(gpu_key, svc))
        finally:
            tab._transient = None
            lock.release()
        tab.resident_bytes = svc.resident_bytes()
        self._emit(tab)
        res["tab_id"] = tab.id
        return res

    def reorder(self, ids) -> list:
        with self._lock:
            self._sync()
            wanted = [str(i) for i in (ids or [])]
            if sorted(wanted) != sorted(self.order):
                raise ServiceError(i18n.t("engine.workspace.tabs_changed"))
            self.order = wanted
        self._save_workspace()
        return list(self.order)

    def list(self) -> list:
        with self._lock:
            self._sync()
            return [self.tabs[i].info(self.active) for i in self.order]

    def set_thumbnail(self, tab_id, data: str) -> dict:
        tab = self._tab(tab_id)
        if not isinstance(data, str) or not data.startswith("data:image/") or len(data) > 2_000_000:
            raise ServiceError(i18n.t("engine.workspace.bad_thumb"))
        tab.thumb = data
        return {"success": True, "tab_id": tab.id}

    def close(self, keep_recovery: bool = False, reason: str | None = None) -> None:
        """
        End the session for every tab.

        `keep_recovery` (the window closing: `reason` "quit" for a normal close,
        "update" to install an update) writes each tab's last change and keeps every
        tab's folder; workspace.json is then marked to restore, so the next start
        brings every tab back, put away, with the one on screen shown (§5f). Without
        it (scripts, tests) every tab's files go.
        """
        self._closed = True
        if self._batch is not None:
            # A batch helper outliving the window would go on working where no one can stop it.
            self._batch.stop()
            self._batch.wait(10)
        worker = self._worker
        if worker is not None:
            self._jobs.put(None)
            worker.join(10)
        with self._lock:
            tabs = [self.tabs[i] for i in self.order]
            blank = self._blank
        keep = bool(keep_recovery) and self.run is not None
        reason = reason or "update"
        kept = 0
        for tab in tabs:
            try:
                tab.svc.close(keep_recovery=keep and tab.has_model(), reason=reason)
                kept += 1 if keep and tab.has_model() else 0
            except Exception as why:                # noqa: BLE001 - every other tab must still be closed
                self._say(i18n.t("engine.workspace.close_failed", name=tab.name, why=why), "warn", tab.id)
                kept += 1 if keep else 0
        if blank is not None:
            with contextlib.suppress(Exception):
                blank.close(keep_recovery=keep and bool(blank._states), reason=reason)
        if self.run is None:
            return
        if keep and (kept or self._orphans([])):
            # (A tab folder no tab stood for, e.g. a restore that stopped half way, is
            # kept and listed too: never lose a whole copy on a quit.)
            self._save_workspace("restore", reason)
        elif not self.run.damaged:
            # Nothing to bring back, nothing to keep.
            with contextlib.suppress(Exception):
                self._save_workspace("closed")
            self.run.delete()
        else:
            with contextlib.suppress(Exception):
                self._save_workspace("closed")

    # ------------------------------------------------------------ after a restart (§5f)
    def restore_previous(self) -> dict:
        """
        Bring back the tabs of the last run that ended: closed normally or to update,
        or stopped without closing (a crash). Every tab comes back put away on disk,
        with its undo history, so this reads only each tab's tab.json; the tab that was
        on screen is active, and the window draws it (and only it) as soon as it asks.

        The newest such run is taken over: its folder becomes this window's, so nothing
        is moved or copied. Tabs of any older ones are moved in after it. A tab whose
        copy is damaged or incomplete is left out with a plain message naming the file;
        its files are kept for a while. Only for a window with autosave, and only before
        any model is open. Returns what the window should say: {success, restored,
        reason ("quit" | "update" | "crash"), names, skipped: [{name, folder, why, kept}], active}.
        """
        from engine import session_store as SS
        out = {"success": True, "restored": 0, "reason": None, "names": [], "skipped": [], "active": None}
        if not self.autosave or self.tabs or (self._blank is not None and self._blank._states):
            return out
        mine = self.run.name if self.run is not None else None
        runs = SS.restorable_runs(exclude={mine} if mine else ())
        if not runs:
            self._tidy(mine)
            return out
        target = None
        for info in runs:
            target = SS.take_over(info)
            if target is not None:
                break
        if target is None:
            return out
        primary = info
        others = [r for r in runs if r["session"] != primary["session"]]
        old = self.run
        self.run = target
        # The empty folder this window made for itself is not needed: its first model
        # (the empty service's) goes into the run taken over instead.
        blank = self._blank
        if blank is not None and getattr(blank, "store", None) is not None and blank.store.run is old:
            blank.store.close(delete=True)
            blank.store = SS.SessionStore(run=target)
        if old is not None and old is not target and not any(
                SS._has_bundle(os.path.join(old.dir, t)) for t in SS.tab_folders(old.dir)):
            old.delete()
        entries = SS.tabs_to_restore(dict(primary, dir=target.dir))
        # A run that stopped without closing leaves the empty folder its blank model had
        # (one per crash); nothing lists it and nothing is in it. os.rmdir removes only an
        # empty folder, so a tab with any file in it is never touched here.
        listed = {os.path.normcase(os.path.normpath(e["folder"])) for e in entries}
        if blank is not None and getattr(blank, "store", None) is not None:
            listed.add(os.path.normcase(os.path.normpath(blank.store.dir)))
        for name in SS.tab_folders(target.dir):
            path = os.path.join(target.dir, name)
            if os.path.normcase(os.path.normpath(path)) not in listed:
                with contextlib.suppress(OSError):
                    os.rmdir(path)
        for info2 in others:
            entries += self._move_tabs_from(info2, target)
        reasons = [primary.get("reason")] + [r.get("reason") for r in others]
        out["reason"] = "crash" if "crash" in reasons else ("update" if "update" in reasons else "quit")
        old_active = (primary.get("doc") or {}).get("active")
        active = None
        try:
            for entry in entries:
                tab = self._restore_tab(entry, out)
                if tab is not None and entry.get("id") and entry.get("id") == old_active and active is None:
                    active = tab.id
        finally:
            # Whatever stopped it, the tabs that did come back are a working window
            # (the rest stay on disk: Workspace.close keeps them on the next quit).
            if self.order:
                self.active = active or self.order[0]
        if self.order:
            self.active = active or self.order[0]
            out["active"] = self.active
        out["restored"] = len(self.order)
        out["names"] = [self.tabs[i].name for i in self.order]
        target.forget_old_damaged()
        self._save_workspace()
        self._tidy(target.name)
        for tid in self.order:
            self._emit(self.tabs[tid], "opened")
        self.restored = out
        if out["restored"] or out["skipped"]:
            self._say(_restored_words(out), "ok" if not out["skipped"] else "warn")
        return out

    def _move_tabs_from(self, info: dict, target) -> list:
        """An older run's tabs, moved into the run taken over. A tab that cannot be moved stays for next time."""
        from engine import session_store as SS
        moved = []
        left = False
        # Claimed while its tabs move, so a window starting at the same moment cannot
        # take the same run and bring the same tabs back twice.
        claim = SS.RunClaim(info["dir"])
        if claim.acquire() is False:
            return moved                             # another window is bringing that one back
        try:
            again = SS.describe_run(info["dir"])
            if again is None or again["status"] not in ("restore", "crash"):
                return moved                         # taken (and let go) by another window meanwhile
            for entry in SS.tabs_to_restore(dict(info, doc=again["doc"], tabs=again["tabs"])):
                source = entry["folder"]
                if not os.path.isdir(source):
                    continue
                dest = target.new_tab_folder()
                try:
                    os.rmdir(dest)
                    os.replace(source, dest)
                except OSError as why:
                    left = True
                    with contextlib.suppress(OSError):
                        os.makedirs(dest, exist_ok=True)
                        os.rmdir(dest)
                    self._say(i18n.t("engine.workspace.move_failed", why=why), "warn")
                    continue
                moved.append(dict(entry, folder=dest, id=None))
        finally:
            claim.release()                          # before the folder goes: an open file would keep it
        if not left:
            path = SS._session_path(info["session"])
            if path is not None and not any(SS._has_bundle(os.path.join(path, t)) for t in SS.tab_folders(path)):
                SS.SessionStore.discard(info["session"])
        return moved

    def _restore_tab(self, entry: dict, out: dict):
        """One saved tab, as a parked tab of this workspace; None (and a message in `out`) if it cannot be."""
        from engine.session_store import SessionStore
        folder = entry["folder"]
        name = entry.get("name") or (os.path.basename(entry["file_path"]) if entry.get("file_path") else None)
        svc = MeshService(log=self._raw_log, progress=self._raw_progress, autosave=False)
        if self.park_root:
            svc.park_home = self.park_root
        if os.path.isdir(folder) and _never_saved(folder):
            # Opened, listed, and Meshwright stopped before its first copy was whole: there
            # is nothing of it to keep but the file it came from.
            name = name or i18n.t("engine.workspace.a_model")
            where = entry.get("file_path")
            text = (i18n.t("engine.workspace.never_saved_file", file=where) if where
                    else i18n.t("engine.workspace.never_saved"))
            out["skipped"].append({"name": name, "folder": folder, "why": text, "kept": False})
            self._say(i18n.t("engine.workspace.not_back", name=name, why=text), "warn")
            self.run.remove_tab_folder(folder)
            return None
        try:
            if not os.path.isdir(folder):
                raise ServiceError(i18n.t("engine.workspace.copy_missing"))
            svc.store = SessionStore(run=self.run, folder=folder)
            svc.adopt_parked()
        except Exception as why:                    # noqa: BLE001 - one damaged tab must not stop the others
            text = str(why)
            if entry.get("file_path"):
                text += i18n.t("engine.workspace.file_again", file=entry["file_path"])
            name = name or i18n.t("engine.workspace.a_model")
            out["skipped"].append({"name": name, "folder": folder, "why": text, "kept": True})
            self.run.mark_damaged(os.path.basename(folder), name, text)
            self._say(i18n.t("engine.workspace.not_back_kept", name=name, why=text, folder=folder), "warn")
            svc.store = None                         # its folder is kept as it is
            return None
        tab = Tab(f"t{next(self._ids)}", svc)
        tab.name = _tab_name(svc.file_path) if svc.file_path else (name or tab.name)
        keep = entry.get("keep")
        tab.keep = [str(k) for k in keep] if isinstance(keep, list) else None
        # The file as it was when first opened, so a model sent again unchanged finds this tab
        # (and one saved over while Meshwright was closed does not).
        stamp = entry.get("stamp")
        if isinstance(stamp, list) and len(stamp) == 2 and all(isinstance(v, int) for v in stamp):
            tab.file_stamp = (stamp[0], stamp[1])
        tab.last_used = time.monotonic() - 1.0
        self._bind(svc, tab)
        with self._lock:
            self.tabs[tab.id] = tab
            self.order.append(tab.id)
        return tab

    def _tidy(self, keep) -> None:
        """Old and finished session folders go (engine/session_store.py `tidy` says which: never a live or waiting one)."""
        from engine import session_store as SS
        try:
            SS.tidy(exclude={keep} if keep else ())
        except Exception:                            # noqa: BLE001 - tidying must never stop Meshwright starting
            pass

    # ------------------------------------------------------------ memory
    def touched(self, tab_id) -> None:
        """A tab's model changed (a commit): it may hold more now (§4.4)."""
        tab = self.tabs.get(tab_id) if tab_id else None
        if tab is None:
            return
        tab.last_used = time.monotonic() if tab_id == self.active else tab.last_used
        if tab.status == "hot":
            tab.resident_bytes = tab.svc.resident_bytes()
        self.enforce_budget("commit")

    def enforce_budget(self, reason: str, memory=None, everything: bool = False,
                       include_active: bool = False, exclude=()) -> list:
        """
        Park what the policy says must go (or with `everything`, every inactive tab
        that can be). Returns the ids queued for parking. Parking itself happens on
        the background thread, under each tab's lock.
        """
        with self._lock:
            tabs = [self.tabs[i] for i in self.order]
            active = self.active
        if not tabs:
            return []
        exclude = set(exclude or ())
        for tab in tabs:
            if tab.status == "hot":
                with contextlib.suppress(Exception):
                    tab.resident_bytes = tab.svc.resident_bytes()
        inactive_hot = [t for t in tabs if t.id != active and t.status == "hot" and t.has_model()]
        candidates = sorted((t for t in inactive_hot if not t.pinned and t.id not in exclude),
                            key=lambda t: t.last_used)
        if everything:
            victims = list(candidates)
        else:
            total, available = memory if memory is not None else self.policy.memory()
            active_tab = self.tabs.get(active)
            victims = self.policy.choose(inactive_hot, candidates,
                                         bool(active_tab and active_tab.status == "hot"), total, available)
        allow = set()
        if include_active and active in self.tabs:
            tab = self.tabs[active]
            if tab.status == "hot" and tab.has_model() and not tab.pinned and tab.id not in exclude:
                victims.append(tab)
                allow.add(tab.id)
        for tab in victims:
            self._submit("park", tab.id, reason, allow_active=tab.id in allow)
        return [t.id for t in victims]

    def memory_signal(self, total: int, available: int) -> None:
        """
        The resource monitor's reading (engine/resources.py `on_reading`). Cheap: a
        comparison, and at most one enforcement every ten seconds while memory is low.
        """
        if self._closed or not self.policy.is_low(total, available):
            return
        now = time.monotonic()
        if now - self._low_at < 10.0:
            return
        self._low_at = now
        self.enforce_budget(i18n.t("engine.workspace.reason_low"), memory=(total, available))

    def footprint(self) -> dict | None:
        """The resource monitor's model figures: the tab on screen, plus all tabs together."""
        from engine.resources import model_footprint
        out = model_footprint(self.active_service())
        tabs = list(self.tabs.values())
        if out is not None and len(tabs) > 1:
            out["tabs"] = len(tabs)
            out["parked_tabs"] = sum(1 for t in tabs if t.status == "parked")
            out["workspace_bytes"] = int(sum(t.resident_bytes for t in tabs if t.id != self.active)
                                         + out["bytes"])
        return out

    def memory(self) -> dict:
        """The budget, what the tabs hold, and each tab's figure (for the resource panel)."""
        policy = self.policy.describe()
        tabs = self.list()
        hot = sum(t["bytes"] for t in tabs if t["status"] == "hot" and not t["active"])
        return {"success": True, **policy, "inactive_hot_bytes": int(hot),
                "hot_tabs": sum(1 for t in tabs if t["status"] == "hot"),
                "parked_tabs": sum(1 for t in tabs if t["status"] == "parked"), "tabs": tabs}

    # ------------------------------------------------------------ the parking thread
    def _submit(self, kind: str, tab_id: str, reason: str = "", allow_active: bool = False) -> None:
        if self._closed:
            return
        if not self.background:
            self._run_job(kind, tab_id, reason, allow_active)
            return
        with self._lock:
            if (kind, tab_id) in self._pending:
                return
            self._pending.add((kind, tab_id))
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._work, name="meshwright-tabs", daemon=True)
                self._worker.start()
        self._jobs.put((kind, tab_id, reason, allow_active))

    def _work(self) -> None:
        while True:
            job = self._jobs.get()
            try:
                if job is None:
                    return
                kind, tab_id, reason, allow_active = job
                with self._lock:
                    self._pending.discard((kind, tab_id))
                self._run_job(kind, tab_id, reason, allow_active)
            except Exception as why:              # noqa: BLE001 - the thread must outlive one bad job
                self._say(i18n.t("engine.workspace.aside_failed", why=why), "warn")
            finally:
                self._jobs.task_done()

    def settle(self, timeout: float = 30.0) -> bool:
        """Wait until queued parking and trimming are done (tests, measurements)."""
        end = time.monotonic() + timeout
        while self._jobs.unfinished_tasks:
            if time.monotonic() > end:
                return False
            time.sleep(0.005)
        return True

    def _run_job(self, kind: str, tab_id: str, reason: str, allow_active: bool) -> None:
        tab = self.tabs.get(tab_id)
        if tab is None:
            return
        svc = tab.svc
        # Never wait on a tab that is busy: it is pinned while it works, and the next
        # enforcement (after its commit) looks again.
        if not svc.lock.acquire(blocking=False):
            return
        try:
            if tab.id not in self.tabs:
                return
            if kind == "trim":
                if tab.id != self.active and not svc._parked and svc._states:
                    svc.trim()
                    tab.resident_bytes = svc.resident_bytes()
                return
            if (tab.id == self.active and not allow_active) or tab.pins or svc._pack is not None \
                    or svc._parked or not svc._states:
                return
            before = tab.resident_bytes or svc.resident_bytes()
            tab._transient = "parking"
            self._emit(tab)
            try:
                out = svc.park(tab.park_dir)
            except ServiceError as why:
                self._say(i18n.t("engine.workspace.park_failed", name=tab.name, why=why), "warn", tab.id)
            else:
                tab.resident_bytes = 0
                self._say(i18n.t("engine.workspace.parked", name=tab.name, mb=_whole(before / 1048576),
                                 reason=reason), "info", tab.id)
                tab.parked_info = out
                MEM.let_go(before)
            finally:
                tab._transient = None
        finally:
            svc.lock.release()
        self._emit(tab)

    # ------------------------------------------------------------ batch (one per window)
    @property
    def batch(self):
        """The batch runner, made on first use. Every batch model runs in its own process."""
        if self._batch is None:
            from engine.batch import BatchRunner
            with self._lock:
                if self._batch is None:
                    self._batch = BatchRunner(log=self._batch_log)
        return self._batch

    def _batch_log(self, message, level="info"):
        self._say(message, level)

    def batch_running(self) -> bool:
        batch = self._batch
        return batch is not None and batch.state in ("running", "paused", "stopping")

    def batch_scan(self, folder: str) -> dict:
        from engine.batch import scan
        return scan(folder)

    def batch_start(self, folder: str, subfolders: bool = False, options=None) -> dict:
        """
        Start a batch, then make room for it (§4.4): every inactive tab is parked,
        and the one on screen too if it is over a million faces, since the batch
        cover hides it and the helper process needs the memory more.
        """
        res = self.batch.start(folder, subfolders, options or {})
        active = self.tabs.get(self.active) if self.active else None
        big = False
        if active is not None and active.has_model():
            stats = active.svc._states[-1].analysis["stats"]
            big = int(stats.get("face_count", 0)) > self.policy.BATCH_ACTIVE_FACES
        self.enforce_budget(i18n.t("engine.workspace.reason_batch"), everything=True, include_active=big)
        return res

    def batch_status(self) -> dict:
        return self.batch.status()

    def batch_pause(self) -> dict:
        return self.batch.pause()

    def batch_resume(self) -> dict:
        return self.batch.resume()

    def batch_stop(self) -> dict:
        return self.batch.stop()
