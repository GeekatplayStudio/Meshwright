r"""
How much of the computer Meshwright is using: processor, memory, graphics card.

Meshwright is more than this Python process. The window is a WebView2 control, and
WebView2 runs as a family of msedgewebview2.exe processes started underneath us; one
of them draws the 3D view on the graphics card. Helper processes (retopology, UV
unwrapping, a batch fix) are underneath us too. All of them count, so every number
here is for this process plus every process below it.

Where the numbers come from:

    processor, memory        psutil, per process, summed over the tree
    graphics card busy       PDH  \GPU Engine(*)\Utilization Percentage
    graphics memory (ours)   PDH  \GPU Process Memory(*)\Dedicated Usage
    graphics memory (card)   PDH  \GPU Adapter Memory(*)\Dedicated Usage
    graphics memory size     DXGI IDXGIAdapter1::GetDesc1 -> DedicatedVideoMemory

PDH and DXGI are reached through ctypes. Nothing is started per reading: running
typeperf or PowerShell once a second would cost far more than everything it measured.

Cost. One background thread takes the readings; the interface asks for the latest one,
which costs nothing but a dictionary copy. While the panel is open it reads once a
second; while only the closed tab needs a colour, every five seconds; and when nothing
has asked for half a minute the thread ends. On the machine this was written on a
reading takes about 2-4 ms of wall time (see `cost` in each reading, which reports the
measured figure on the user's own machine rather than a promise).

When the graphics counters are missing (an old Windows, an old driver, some Remote
Desktop sessions) the graphics numbers say "not available" with the reason, never 0.
"""
from __future__ import annotations

import collections
import contextlib
import dataclasses
import os
import re
import threading
import time

from engine import i18n

GIB = 1024 ** 3

# A card with less dedicated memory than this is integrated graphics that borrows
# system memory: its "dedicated" figure is a small carve-out and a share of it says
# nothing about whether the machine is short of anything. RAM covers that case.
SHARED_MEMORY_CARD_BELOW = 1 * GIB

PATHS = {
    "engine": r"\GPU Engine(*)\Utilization Percentage",
    "process_memory": r"\GPU Process Memory(*)\Dedicated Usage",
    "adapter_memory": r"\GPU Adapter Memory(*)\Dedicated Usage",
}

# The instance names those counters use, e.g.
#   pid_17596_luid_0x00000000_0x00019BB8_phys_0_eng_0_engtype_3D   (engine)
#   pid_17596_luid_0x00000000_0x00019BB8_phys_0                    (process memory)
#   luid_0x00000000_0x00019BB8_phys_0                              (adapter memory)
_PROCESS_INSTANCE = re.compile(
    r"^pid_(\d+)_luid_(0x[0-9a-f]+)_(0x[0-9a-f]+)_phys_(\d+)(?:_eng_(\d+)_engtype_(.*))?$", re.IGNORECASE)
_ADAPTER_INSTANCE = re.compile(r"^luid_(0x[0-9a-f]+)_(0x[0-9a-f]+)_phys_(\d+)$", re.IGNORECASE)

# The reasons a measurement is not available: NO_GPU_COUNTERS, NOT_WINDOWS, NO_PSUTIL.
# Looked up when used (module __getattr__), so they are in the language of that moment,
# not of whenever this module happened to be imported.
_REASONS = {"NO_GPU_COUNTERS": "engine.resources.no_gpu_counters", "NOT_WINDOWS": "engine.resources.not_windows",
            "NO_PSUTIL": "engine.resources.no_psutil"}


def _reason(name: str) -> str:
    return i18n.t(_REASONS[name])


def __getattr__(name):
    if name in _REASONS:
        return _reason(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class Unavailable(Exception):
    """A measurement this computer cannot give; the message is the reason, in plain words."""


def luid_key(high: int, low: int) -> str:
    """One spelling for an adapter's LUID, whichever source it came from."""
    return f"{int(high) & 0xFFFFFFFF:08X}_{int(low) & 0xFFFFFFFF:08X}"


# ============================================================== graphics: PDH
class PdhReader:
    """The three graphics counters, read through pdh.dll.

    `read()` collects once and returns, for each counter, a list of
    (instance name, value). Utilisation is a rate, so it needs two collections:
    `open()` makes the first, and every `read()` after it has a valid rate.
    """

    PDH_FMT_DOUBLE = 0x00000200
    PDH_FMT_NOCAP100 = 0x00008000
    PDH_MORE_DATA = 0x800007D2
    PDH_NO_DATA = 0x800007D5
    PDH_CSTATUS_NO_OBJECT = 0xC0000BB8
    PDH_CSTATUS_NO_COUNTER = 0xC0000BB9

    def __init__(self):
        if os.name != "nt":
            raise Unavailable(_reason("NOT_WINDOWS"))
        import ctypes
        from ctypes import wintypes
        self._ct, self._wt = ctypes, wintypes
        try:
            self._pdh = ctypes.WinDLL("pdh.dll")
        except OSError as exc:
            raise Unavailable(i18n.t("engine.resources.no_counters")) from exc

        class _Fmt(ctypes.Structure):
            _fields_ = [("CStatus", wintypes.DWORD), ("doubleValue", ctypes.c_double)]

        class _Item(ctypes.Structure):
            _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", _Fmt)]

        self._Item = _Item
        pdh = self._pdh
        pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)]
        pdh.PdhAddEnglishCounterW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_size_t,
                                              ctypes.POINTER(ctypes.c_void_p)]
        pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
        pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
        pdh.PdhGetFormattedCounterArrayW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                                     ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        for fn in (pdh.PdhOpenQueryW, pdh.PdhAddEnglishCounterW, pdh.PdhCollectQueryData,
                   pdh.PdhCloseQuery, pdh.PdhGetFormattedCounterArrayW):
            fn.restype = wintypes.DWORD
        self._query = None
        self._counters = {}
        self.open()

    def open(self) -> None:
        """(Re)build the query and take its first collection.

        Rebuilt now and then by GpuSampler as well: a wildcard query is expanded when
        it is built, and a WebView2 process started later must not be missed.
        """
        self.close()
        ct = self._ct
        query = ct.c_void_p()
        status = self._pdh.PdhOpenQueryW(None, 0, ct.byref(query))
        if status:
            raise Unavailable(i18n.t("engine.resources.no_counters"))
        counters = {}
        for key, path in PATHS.items():
            handle = ct.c_void_p()
            status = self._pdh.PdhAddEnglishCounterW(query, path, 0, ct.byref(handle))
            if status:
                self._pdh.PdhCloseQuery(query)
                raise Unavailable(_reason("NO_GPU_COUNTERS"))
            counters[key] = handle
        self._query, self._counters = query, counters
        self._pdh.PdhCollectQueryData(query)

    def read(self) -> dict:
        if self._query is None:
            raise Unavailable(_reason("NO_GPU_COUNTERS"))
        status = self._pdh.PdhCollectQueryData(self._query)
        if status and status != self.PDH_NO_DATA:
            raise Unavailable(_reason("NO_GPU_COUNTERS"))
        return {key: self._array(handle) for key, handle in self._counters.items()}

    def _array(self, handle) -> list:
        ct, wt = self._ct, self._wt
        fmt = self.PDH_FMT_DOUBLE | self.PDH_FMT_NOCAP100
        for _ in range(3):                      # instances can appear between the two calls
            size, count = wt.DWORD(0), wt.DWORD(0)
            status = self._pdh.PdhGetFormattedCounterArrayW(handle, fmt, ct.byref(size), ct.byref(count), None)
            if status != self.PDH_MORE_DATA:
                return []                       # no instances right now, or no valid data yet
            buf = (ct.c_byte * size.value)()
            status = self._pdh.PdhGetFormattedCounterArrayW(handle, fmt, ct.byref(size), ct.byref(count), buf)
            if status == self.PDH_MORE_DATA:
                continue
            if status:
                return []
            items = ct.cast(buf, ct.POINTER(self._Item))
            # CStatus 0 is valid data, 1 is new data; anything else is not a number yet.
            return [(items[i].szName, items[i].FmtValue.doubleValue)
                    for i in range(count.value) if items[i].FmtValue.CStatus in (0, 1)]
        return []

    def close(self) -> None:
        if self._query is not None:
            with contextlib.suppress(Exception):
                self._pdh.PdhCloseQuery(self._query)
        self._query, self._counters = None, {}


# ============================================================== graphics: DXGI
def video_adapters() -> list:
    """Every graphics adapter Windows knows: name, LUID and dedicated memory size.

    Through DXGI (CreateDXGIFactory1, IDXGIFactory1::EnumAdapters1,
    IDXGIAdapter1::GetDesc1), which is what Task Manager's "Dedicated GPU memory"
    total is. An empty list when DXGI is not there; nothing raises.
    """
    if os.name != "nt":
        return []
    try:
        return _dxgi_adapters()
    except Exception:
        return []


def _dxgi_adapters() -> list:
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class DESC1(ctypes.Structure):
        _fields_ = [("Description", ctypes.c_wchar * 128), ("VendorId", ctypes.c_uint),
                    ("DeviceId", ctypes.c_uint), ("SubSysId", ctypes.c_uint), ("Revision", ctypes.c_uint),
                    ("DedicatedVideoMemory", ctypes.c_size_t), ("DedicatedSystemMemory", ctypes.c_size_t),
                    ("SharedSystemMemory", ctypes.c_size_t), ("AdapterLuid", LUID), ("Flags", ctypes.c_uint)]

    def method(obj, index, *argtypes):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(table[index])

    iid_factory1 = GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
    factory = ctypes.c_void_p()
    if ctypes.WinDLL("dxgi.dll").CreateDXGIFactory1(ctypes.byref(iid_factory1), ctypes.byref(factory)) != 0:
        return []
    found = []
    try:
        for index in range(16):
            adapter = ctypes.c_void_p()
            # IDXGIFactory1::EnumAdapters1 is slot 12; DXGI_ERROR_NOT_FOUND ends the list.
            if method(factory, 12, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))(
                    factory, index, ctypes.byref(adapter)) != 0:
                break
            try:
                desc = DESC1()
                # IDXGIAdapter1::GetDesc1 is slot 10.
                if method(adapter, 10, ctypes.POINTER(DESC1))(adapter, ctypes.byref(desc)) == 0:
                    found.append({
                        "luid": luid_key(desc.AdapterLuid.HighPart, desc.AdapterLuid.LowPart),
                        "name": desc.Description.strip(),
                        "dedicated": int(desc.DedicatedVideoMemory),
                        "software": bool(desc.Flags & 2),          # DXGI_ADAPTER_FLAG_SOFTWARE
                    })
            finally:
                method(adapter, 2)(adapter)                       # IUnknown::Release
    finally:
        method(factory, 2)(factory)
    return found


def gpu_summary(raw: dict, ours, adapters: list) -> dict:
    """Turn raw counter readings into what the monitor shows. Pure, so it is tested alone.

    `raw` is PdhReader.read()'s answer; `ours` the process ids that are Meshwright.

    Busy: Windows reports each engine of each card (3D, copy, video decode...) per
    process. Like Task Manager, the figure for a set of processes is the busiest
    single engine with their shares of it added together; adding different engines
    together would pass 100% on a card that still had room.

    Memory: the card Meshwright draws on is the one holding most of its memory (else
    the one it keeps busiest, else the biggest real card), and the share is of that
    card's dedicated memory.
    """
    ours = set(ours)
    engine_ours, engine_all, engine_type = collections.Counter(), collections.Counter(), {}
    luid_busy_ours = collections.Counter()
    seen_ours = False
    for name, value in raw.get("engine") or []:
        m = _PROCESS_INSTANCE.match(name or "")
        if not m or m.group(5) is None:
            continue
        pid, luid = int(m.group(1)), luid_key(int(m.group(2), 16), int(m.group(3), 16))
        engine = (luid, m.group(4), m.group(5))
        engine_type[engine] = m.group(6) or ""
        engine_all[engine] += value
        if pid in ours:
            seen_ours = True
            engine_ours[engine] += value
            luid_busy_ours[luid] += value

    memory_ours = collections.Counter()
    for name, value in raw.get("process_memory") or []:
        m = _PROCESS_INSTANCE.match(name or "")
        if m and int(m.group(1)) in ours:
            seen_ours = True
            memory_ours[luid_key(int(m.group(2), 16), int(m.group(3), 16))] += value

    card_used = collections.Counter()
    for name, value in raw.get("adapter_memory") or []:
        m = _ADAPTER_INSTANCE.match(name or "")
        if m:
            card_used[luid_key(int(m.group(1), 16), int(m.group(2), 16))] += value

    if not engine_all and not card_used and not memory_ours:
        return {"available": False, "reason": _reason("NO_GPU_COUNTERS")}

    by_luid = {a["luid"]: a for a in adapters or []}
    hardware = [a for a in adapters or [] if not a.get("software")]
    if memory_ours and max(memory_ours.values()) > 0:
        luid = max(memory_ours, key=memory_ours.get)
    elif luid_busy_ours and max(luid_busy_ours.values()) > 0:
        luid = max(luid_busy_ours, key=luid_busy_ours.get)
    elif hardware:
        luid = max(hardware, key=lambda a: a["dedicated"])["luid"]
    else:
        luid = max(card_used, key=card_used.get) if card_used else None
    card = by_luid.get(luid)

    busiest = max(engine_ours, key=engine_ours.get) if engine_ours else None
    total = int(card["dedicated"]) if card and card.get("dedicated") else None
    mine = int(memory_ours.get(luid, 0))
    return {
        "available": True,
        "reason": None,
        "in_use": seen_ours,
        "adapter": card["name"] if card else None,
        "percent": round(min(100.0, engine_ours[busiest]), 1) if busiest else 0.0,
        "engine": engine_type.get(busiest) if busiest and engine_ours[busiest] > 0 else None,
        "system_percent": round(min(100.0, max(engine_all.values())), 1) if engine_all else 0.0,
        "vram_bytes": mine,
        "vram_total": total,
        "vram_share": (mine / total) if total else None,
        "system_vram_bytes": int(card_used[luid]) if luid in card_used else None,
        "shared_memory_card": bool(total is not None and total < SHARED_MEMORY_CARD_BELOW),
    }


class GpuSampler:
    """The graphics half of a reading, and what to say when there is none."""

    REOPEN_S = 30.0
    GIVE_UP_AFTER = 3                           # consecutive failed reads

    def __init__(self, reader_factory=PdhReader, adapters=video_adapters, clock=time.monotonic):
        self._clock = clock
        self._adapters_fn = adapters
        self._adapters = None
        self._failures = 0
        self.reason = None
        self.reader = None
        try:
            self.reader = reader_factory()
        except Unavailable as exc:
            self.reason = str(exc)
        except Exception:
            self.reason = _reason("NO_GPU_COUNTERS")
        self._opened = clock()

    def adapters(self) -> list:
        if self._adapters is None:
            try:
                self._adapters = list(self._adapters_fn() or [])
            except Exception:
                self._adapters = []
        return self._adapters

    def sample(self, pids, tree_changed: bool = False) -> dict:
        if self.reader is None:
            return {"available": False, "reason": self.reason or _reason("NO_GPU_COUNTERS")}
        try:
            raw = self.reader.read()
            self._failures = 0
        except Exception as exc:
            self._failures += 1
            reason = str(exc) if isinstance(exc, Unavailable) else _reason("NO_GPU_COUNTERS")
            if self._failures >= self.GIVE_UP_AFTER:
                self.close()
                self.reason = reason
            return {"available": False, "reason": reason}
        summary = gpu_summary(raw, pids, self.adapters())
        # Rebuilt after the read, so the next read already has a rate to give.
        if tree_changed or self._clock() - self._opened >= self.REOPEN_S:
            with contextlib.suppress(Exception):
                self.reader.open()
            self._opened = self._clock()
        return summary

    def close(self) -> None:
        if self.reader is not None:
            with contextlib.suppress(Exception):
                self.reader.close()
        self.reader = None


# ============================================================== processor and memory
class ProcessTree:
    """This process and everything under it, measured with psutil.

    Listing the tree costs more than measuring it (about 13 ms against 1 ms here:
    psutil has to snapshot every process on the machine to find our children), so
    the list is refreshed every REFRESH_S seconds, or at once when a member has gone.
    The same psutil.Process objects are kept between readings because cpu_percent()
    measures from the previous call on that object.
    """

    REFRESH_S = 10.0

    def __init__(self, psutil_module=None, root_pid: int | None = None, clock=time.monotonic):
        if psutil_module is None:
            try:
                import psutil as psutil_module
            except ImportError as exc:
                raise Unavailable(_reason("NO_PSUTIL")) from exc
        self.ps = psutil_module
        self._clock = clock
        self.root = psutil_module.Process(root_pid or os.getpid())
        self.cores = psutil_module.cpu_count() or 1
        self.procs = {}
        self._refreshed = None
        with contextlib.suppress(Exception):
            psutil_module.cpu_percent(None)     # the machine-wide figure needs a start too

    def refresh(self) -> bool:
        """Re-list the tree. True when it gained a process it did not have."""
        found = {self.root.pid: self.root}
        try:
            children = self.root.children(recursive=True)
        except (self.ps.NoSuchProcess, self.ps.AccessDenied):
            children = []
        for p in children:
            old = self.procs.get(p.pid)
            found[p.pid] = old if old is not None and old == p else p     # == checks it is the same process
        gained = bool(set(found) - set(self.procs))
        self.procs = found
        self._refreshed = self._clock()
        return gained

    def sample(self) -> dict:
        now = self._clock()
        gained = False
        if self._refreshed is None or now - self._refreshed >= self.REFRESH_S:
            gained = self.refresh()
        cpu = ram = 0.0
        lost = False
        for pid, p in list(self.procs.items()):
            try:
                with p.oneshot():
                    cpu += p.cpu_percent(None)
                    info = p.memory_info()
                # Private bytes: what this process alone has claimed. The working set
                # (rss) would count shared Windows libraries once per process, and
                # every WebView2 process maps the same large ones.
                ram += getattr(info, "private", None) or info.rss
            except (self.ps.NoSuchProcess, self.ps.ZombieProcess):
                self.procs.pop(pid, None)
                lost = True
            except self.ps.AccessDenied:
                pass
        if lost:
            self._refreshed = None              # list it again next time
        vm = self.ps.virtual_memory()
        try:
            system_cpu = float(self.ps.cpu_percent(None))
        except Exception:
            system_cpu = None
        return {
            # psutil gives a share of one core; divided by the cores it is a share of
            # the whole processor, which is how Task Manager shows it.
            "cpu_percent": round(min(100.0, cpu / self.cores), 1),
            "ram_bytes": int(ram),
            "processes": len(self.procs),
            "pids": set(self.procs),
            "gained": gained,
            "system_cpu_percent": system_cpu,
            "system_ram_total": int(vm.total),
            "system_ram_available": int(vm.available),
        }


# ============================================================== the model
def _array_bytes(value, seen: set) -> int:
    """Bytes held by an array or image, each underlying buffer counted once."""
    try:
        import numpy as np
    except ImportError:                          # pragma: no cover - numpy is required
        return 0
    if isinstance(value, np.ndarray):
        base = value
        while isinstance(base.base, np.ndarray):
            base = base.base
        if id(base) in seen:
            return 0
        seen.add(id(base))
        return int(base.nbytes)
    if hasattr(value, "getbands") and hasattr(value, "size"):          # a PIL image
        if id(value) in seen:
            return 0
        seen.add(id(value))
        w, h = value.size
        return int(w * h * len(value.getbands()))
    return 0


def held_bytes(service) -> int:
    """Bytes of arrays and images the engine holds for the open model, each buffer once.

    This is the one place the counting is done; `MeshService.resident_bytes()` and
    `model_footprint()` both come here. It adds up every version on the undo and
    redo lists, what trimesh has worked out from each (normals, adjacency...), the
    pieces that are built right now, the per-face texture coordinates, colours and
    every paint layer, the texture images, the original kept for Revert, and the
    copies the 3D view, the colour panel, the brush and the picture tool keep.

    Steps share a great deal — a paint step has the mesh of the one before, an edit
    that only moved vertices has the faces of the one before — so every array is
    traced to the buffer it views and each buffer is counted once. Pieces are counted
    only as they exist: asking for the rest would build them. Python's own overheads,
    and what native libraries hold (the ray-casting scene), are left out, so the true
    figure is somewhat higher; the interface says "about".
    """
    seen, total = set(), 0

    def loose_bytes(value) -> int:
        """Arrays inside a dict, list or tree (the colour caches are all three)."""
        if isinstance(value, dict):
            return sum(loose_bytes(v) for v in list(value.values()))
        if isinstance(value, (list, tuple)):
            return sum(loose_bytes(v) for v in value)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return loose_bytes(vars(value))            # engine/relief.py's Relief: its arrays
        held = _array_bytes(value, seen)
        if not held:              # a cKDTree keeps its points and index; a sparse matrix its three arrays
            for name in ("data", "indices", "indptr"):
                held += _array_bytes(getattr(value, name, None), seen)
        return held

    def mesh_bytes(m) -> int:
        """A mesh's own arrays plus everything trimesh has worked out from them."""
        if m is None:
            return 0
        held = 0
        for name in ("vertices", "faces"):
            held += _array_bytes(getattr(m, name, None), seen)
        cache = getattr(getattr(m, "_cache", None), "cache", None)
        if isinstance(cache, dict):
            held += loose_bytes(dict(cache))
        return held

    def field(st, name):
        # Only what is in memory: a step spilled to disk (engine/park.py) costs
        # nothing here, and asking it for its mesh would read it back — from the
        # monitor's thread, without the engine's lock.
        peek = getattr(st, "peek", None)
        return peek(name) if callable(peek) else getattr(st, name, None)

    def state_bytes(st) -> int:
        held = mesh_bytes(field(st, "mesh"))
        shells = getattr(st, "shells", None)
        built = getattr(shells, "built", None)
        for shell in (built() if callable(built) else list(shells or [])):
            held += mesh_bytes(shell)
        for name in ("uv", "rgb"):
            held += _array_bytes(field(st, name), seen)
        paint = field(st, "paint")
        if isinstance(paint, dict):
            held += loose_bytes(paint)          # every paint layer, not only the filament per face
        for image in list((field(st, "maps") or {}).values()):
            held += _array_bytes(image, seen)
        pending = getattr(st, "pending", None)
        if callable(pending):
            # Spilled, but still holding an array something else in memory shares.
            for value in list(pending()):
                held += _array_bytes(value, seen)
        return held

    states = list(getattr(service, "_states", []) or [])
    redo = list(getattr(service, "_redo", []) or [])
    for st in states + redo:
        total += state_bytes(st)
    origin = getattr(service, "_origin", None)
    if origin is not None:
        total += state_bytes(origin)            # the file as opened, kept for Revert
    elif not hasattr(service, "_origin"):
        total += mesh_bytes(getattr(service, "original", None))
        for name in ("_original_uv", "_original_rgb", "_original_maps"):
            total += loose_bytes(getattr(service, name, None))
    for name in ("_preview_cache", "_own_cache", "_hsv_cache", "_centre_cache", "_snapshot_cache", "_topo_cache",
                 "_material_cache", "_relief_cache", "_detail_session"):
        total += loose_bytes(getattr(service, name, None))
    drawn = getattr(service, "_draw_arrays", None)
    if callable(drawn):
        total += loose_bytes(drawn())                  # what the drawn cuts' preview keeps
    for entry in list((getattr(service, "_displays", None) or {}).values()):
        total += loose_bytes(entry.get("base"))        # display copies kept for undo and redo
    materials = getattr(service, "materials", None)
    if materials is not None:
        # Usually the same images as the current step's; a texture loaded by hand
        # since the last step is not on any step yet.
        total += loose_bytes(getattr(materials, "maps", None))
    return int(total)


def model_footprint(service) -> dict | None:
    """Faces and vertices of the open model, and roughly the memory it holds.

    The bytes come from `MeshService.resident_bytes()` (see `held_bytes`). Read
    without the engine's lock: an operation can hold that for minutes, and a figure
    that is a moment stale is fine here.
    """
    try:
        states = list(getattr(service, "_states", []) or [])
        if not states:
            return None
        redo = list(getattr(service, "_redo", []) or [])
        top = states[-1]
        peek = getattr(top, "peek", None)
        mesh = peek("mesh") if callable(peek) else top.mesh
        count = getattr(service, "resident_bytes", None)
        total = count() if callable(count) else held_bytes(service)
        if mesh is not None:
            faces, vertices = len(mesh.faces), len(mesh.vertices)
        else:
            # A model put away on disk: its analysis says how big it is.
            stats = top.analysis["stats"]
            faces, vertices = int(stats["face_count"]), int(stats["vertex_count"])
        return {
            "faces": faces,
            "vertices": vertices,
            "versions": len(states) + len(redo),
            "bytes": int(total),
        }
    except Exception:
        return None


# ============================================================== the monitor
class ResourceMonitor:
    """Takes readings in one background thread; `latest()` hands over the newest.

    The thread starts on the first request and paces itself by who is asking: once a
    second while the panel is open, every SLOW_S seconds while only the closed tab
    wants a colour, and not at all once nobody has asked for IDLE_STOP_S.
    """

    FAST_S = 1.0
    SLOW_S = 5.0
    OPEN_GRACE_S = 4.0       # the open panel asks every 1.5 s; quieter than this, it closed
    IDLE_STOP_S = 30.0       # the closed tab asks every 5 s; quieter than this, nobody is looking
    FIRST_S = 0.5            # rates need two readings; the first comes this soon after starting
    HISTORY_S = 60.0         # the sparklines
    SUSTAIN_S = 15.0         # "sustained" processor use is the average over this long

    def __init__(self, model=None, tree_factory=ProcessTree, gpu_factory=GpuSampler,
                 clock=time.monotonic, on_reading=None, **timing):
        self._model = model or (lambda: None)
        # Told the machine's memory figures after every reading (the workspace puts
        # tabs away when memory runs low, engine/workspace.py). The thread is already
        # reading them; asking psutil again elsewhere would be a second poll.
        self._on_reading = on_reading
        self._tree_factory = tree_factory
        self._gpu_factory = gpu_factory
        self._clock = clock
        for key, value in timing.items():
            if not hasattr(self, key.upper()):
                raise TypeError(f"unknown timing {key}")
            setattr(self, key.upper(), float(value))
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._latest = None
        self._history = collections.deque()
        self._costs = collections.deque(maxlen=30)
        self._asked = self._asked_open = -1e18
        self.samples = 0

    # ---------------------------------------------------------- asking
    def latest(self, panel_open: bool = True) -> dict:
        """The newest reading. Asking is what keeps the readings coming."""
        now = self._clock()
        with self._lock:
            was_open = now - self._asked_open < self.OPEN_GRACE_S
            self._asked = now
            if panel_open:
                self._asked_open = now
            if self._thread is None and not self._stop.is_set():
                self._history.clear()
                self._latest = None
                self._thread = threading.Thread(target=self._run, name="meshwright-resources", daemon=True)
                self._thread.start()
            elif panel_open and not was_open:
                self._wake.set()                # just opened: do not wait out a slow interval
            reading = dict(self._latest) if self._latest else None
            history = self._history_lists() if panel_open else None
        if reading is None:
            return {"success": True, "ready": False}
        reading["age_s"] = round(max(0.0, now - reading.pop("_t")), 1)
        if history is not None:
            reading["history"] = history
        return reading

    @property
    def running(self) -> bool:
        t = self._thread
        return bool(t and t.is_alive())

    def stop(self, timeout: float = 2.0) -> None:
        """End the thread for good (the window is closing)."""
        self._stop.set()
        self._wake.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout)

    # ---------------------------------------------------------- the thread
    def _run(self) -> None:
        tree = gpu = None
        try:
            try:
                tree = self._tree_factory()
                tree.sample()                   # starts the processor counters
            except Unavailable as exc:
                tree = None
                self._publish_error(str(exc))
            except Exception:
                tree = None
                self._publish_error(i18n.t("engine.resources.no_processes"))
            gpu = self._gpu_factory()
            self._wake.wait(self.FIRST_S)
            self._wake.clear()
            while not self._stop.is_set():
                with self._lock:
                    now = self._clock()
                    if now - self._asked >= self.IDLE_STOP_S:
                        self._thread = None
                        return
                    fast = now - self._asked_open < self.OPEN_GRACE_S
                interval = self.FAST_S if fast else self.SLOW_S
                if tree is not None:
                    self._tick(tree, gpu, interval)
                self._wake.wait(interval)
                self._wake.clear()
        finally:
            if gpu is not None:
                gpu.close()
            with self._lock:
                if self._thread is threading.current_thread():
                    self._thread = None

    def _publish_error(self, reason: str) -> None:
        with self._lock:
            self._latest = {"success": True, "ready": True, "available": False, "reason": reason,
                            "_t": self._clock()}

    def _tick(self, tree, gpu, interval: float) -> None:
        wall, cpu_time = time.perf_counter(), time.thread_time()
        try:
            procs = tree.sample()
            graphics = gpu.sample(procs["pids"], procs.get("gained", False))
            model = self._model()
        except Exception:
            return                              # one bad reading; the next one may be fine
        if self._on_reading is not None:
            with contextlib.suppress(Exception):
                self._on_reading(total=procs["system_ram_total"], available=procs["system_ram_available"])
        now = self._clock()
        ms = (time.perf_counter() - wall) * 1000.0
        cpu_ms = (time.thread_time() - cpu_time) * 1000.0
        self._costs.append((ms, cpu_ms))
        self.samples += 1

        total = procs["system_ram_total"] or 1
        gpu_ok = bool(graphics.get("available"))
        point = (now, procs["cpu_percent"], procs["ram_bytes"],
                 graphics.get("percent") if gpu_ok else None,
                 graphics.get("vram_bytes") if gpu_ok else None)
        avg_ms = sum(c[0] for c in self._costs) / len(self._costs)
        avg_cpu_ms = sum(c[1] for c in self._costs) / len(self._costs)
        with self._lock:
            self._history.append(point)
            while self._history and now - self._history[0][0] > self.HISTORY_S:
                self._history.popleft()
            recent = [p[1] for p in self._history if now - p[0] <= self.SUSTAIN_S]
            self._latest = {
                "success": True,
                "ready": True,
                "available": True,
                "_t": now,
                "interval_s": interval,
                "processes": procs["processes"],
                "cpu": {
                    "percent": procs["cpu_percent"],
                    "sustained": round(sum(recent) / len(recent), 1) if recent else procs["cpu_percent"],
                    "system_percent": procs["system_cpu_percent"],
                    "cores": tree.cores,
                },
                "ram": {
                    "bytes": procs["ram_bytes"],
                    "share": procs["ram_bytes"] / total,
                    "system_total": procs["system_ram_total"],
                    "system_available": procs["system_ram_available"],
                    "system_used": procs["system_ram_total"] - procs["system_ram_available"],
                },
                "gpu": {
                    "available": gpu_ok,
                    "reason": graphics.get("reason"),
                    "in_use": graphics.get("in_use"),
                    "adapter": graphics.get("adapter"),
                    "percent": graphics.get("percent"),
                    "engine": graphics.get("engine"),
                    "system_percent": graphics.get("system_percent"),
                },
                "vram": {
                    "available": gpu_ok,
                    "reason": graphics.get("reason"),
                    "bytes": graphics.get("vram_bytes"),
                    "total": graphics.get("vram_total"),
                    "share": graphics.get("vram_share"),
                    "system_bytes": graphics.get("system_vram_bytes"),
                    "shared_memory_card": graphics.get("shared_memory_card", False),
                },
                "model": model,
                "cost": {
                    "ms": round(avg_ms, 2),
                    "cpu_ms": round(avg_cpu_ms, 2),
                    # Of one processor core, at the pace it is running now.
                    "cpu_percent": round(avg_cpu_ms / (interval * 1000.0) * 100.0, 2),
                    "samples": self.samples,
                },
            }

    def _history_lists(self) -> dict:
        h = list(self._history)
        t0 = h[-1][0] if h else 0.0
        return {
            "t": [round(p[0] - t0, 1) for p in h],          # seconds before the newest, <= 0
            "cpu": [p[1] for p in h],
            "ram": [p[2] for p in h],
            "gpu": [p[3] for p in h],
            "vram": [p[4] for p in h],
        }


# ============================================================== one per window
_create_lock = threading.Lock()


def monitor_for(owner, model=None, on_reading=None) -> ResourceMonitor:
    """The monitor that belongs to `owner` (the AppApi), made on first use."""
    with _create_lock:
        monitor = getattr(owner, "_resources", None)
        if monitor is None:
            monitor = ResourceMonitor(model=model, on_reading=on_reading)
            owner._resources = monitor
        return monitor


def stop_for(owner) -> None:
    """Stop `owner`'s monitor if it has one. Never raises: it runs while the window closes."""
    with contextlib.suppress(Exception):
        monitor = getattr(owner, "_resources", None)
        if monitor is not None:
            monitor.stop()
