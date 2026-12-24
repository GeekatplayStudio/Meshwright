"""
Putting a model's arrays on disk and getting them back: the undo spill, and the
model put away whole (docs/design/MODEL_TABS.md §4.1, §4.3, §4.4).

Two uses, one mechanism:

- **Undo spill.** Old undo steps hand their arrays to a folder and keep only a
  small description of where they went. Undo into one reads it back, which at
  1.3 M faces is a few hundredths of a second from an SSD.
- **Park.** Everything the model holds goes to the folder, `tab.json` is written
  last as the sign that the folder is complete, and the service lets go of its
  arrays. `MeshService.unpark()` reads `tab.json` back.

**Why raw `.npy`, one file per array.** It was the fastest format measured
(§2.3), any tool can read it, and `np.load(..., allow_pickle=False)` cannot run
code: a park folder sits in a user-writable place, and pickle would turn it into
something that executes whatever is put there. Files are never memory-mapped: on
Windows a mapped file cannot be deleted while it is open, and the folder has to
be emptied when the model is closed.

**Arrays are written once.** Undo steps share a great deal — a paint step has the
geometry of the step before it, a turn keeps its faces — so an array is recognised
by the memory it occupies (`_signature`), not by which step it came from. A paint
step therefore writes only its paint layers, and faces shared by ten steps are one
file. Reading it back the other way round gives every step the same object again,
so sharing survives a round trip and memory does not double.

**Arrays are written only when they would otherwise be lost.** A step that is
spilled does not write an array that a step still in memory holds (the faces
most edits share, the texture images): it keeps a reference to it instead, which
costs nothing because the array is in memory anyway. Only once nothing in memory
holds it any more is it written and let go (`ParkStore.materialise`). So a spill
writes what it actually frees, and an ordinary session writes far less than its
whole history.

Every write goes to `<name>.tmp` and is renamed into place, so a file that exists
is complete. `tab.json` is removed before a park starts writing and written last,
so a folder without it is never mistaken for a complete one.

**Older steps are compressed later, in the background** (§4.3, Phase 8). Raw files
are what makes undo fast, but a step far from the current one is rarely reached
again. One low-priority thread per process rewrites those files with the standard
library's zlib at level 1 (`<key>.npyz`), about a third of the size, once the model
has been left alone for a few seconds. The file's key does not change, so nothing
that names it (a step, a display copy, `tab.json`) changes either; a reader simply
takes whichever form is there (`ParkStore._load`). See `ParkMixin.compact`.
"""
import atexit
import base64
import contextlib
import glob
import itertools
import json
import os
import re
import shutil
import struct
import tempfile
import threading
import time
import weakref
import zlib
from collections import OrderedDict

import numpy as np

SCHEMA = 2
BUNDLE = "tab.json"
UI_PAYLOAD = "maps_ui.json"
TEMP_PREFIX = "meshwright-park-"
FIT_PREFIX = "meshwright-fit-"                         # the fit test strips' files (engine/fit_strip_service.py)
SWEPT = (TEMP_PREFIX, FIT_PREFIX)                      # what a process that is gone may have left behind
OWNER = "owner.pid"
STALE_AGE_S = 24 * 3600

GB = 1024 ** 3
# The owner's decision (§7, Q6/Q9): each model keeps its full undo history on disk,
# up to 4 GB; past that the oldest steps are dropped. And a word when the drive is
# getting full, before Windows itself starts complaining.
PARK_CAP_BYTES = 4 * GB
LOW_DISK_BYTES = 10 * GB

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def _affine_fit(a, b):
    """
    The 4x3 affine map taking corners `a` to `b` (b = a @ m[:3] + m[3]), or None when
    no such map holds for every corner to within a millionth of the piece's size.
    """
    sample = a if len(a) <= 4096 else a[np.linspace(0, len(a) - 1, 4096).astype(np.int64)]
    target = b if len(b) <= 4096 else b[np.linspace(0, len(b) - 1, 4096).astype(np.int64)]
    m, *_ = np.linalg.lstsq(np.hstack([sample, np.ones((len(sample), 1))]), target, rcond=None)
    scale = max(float(np.ptp(b, axis=0).max()) if len(b) else 0.0, 1.0)
    if not np.all(np.isfinite(m)) or np.abs(a @ m[:3] + m[3] - b).max() > 1e-6 * scale:
        return None
    return m


class Unspillable(Exception):
    """A value this format cannot hold exactly. It stays in memory instead."""


class BundleError(Exception):
    """A park folder that cannot be read back as it was written."""


# ====================================================================== the compressed form
# Measured on the 1.3 M-face sphere's arrays (one geometry step, its display copy
# and the UV channel, 99 MB raw), best of three, this machine:
#
#   zlib level 1, as is              36.0 MB   write 0.79 s   read 0.20 s
#   zlib level 1, bytes shuffled     38.4 MB   write 0.99 s   read 0.23 s
#   numpy.savez_compressed (zlib 6)  35.1 MB   write 2.58 s   read 0.18 s
#
# savez_compressed is barely smaller and over three times slower to write (its
# level cannot be chosen), so zlib level 1 it is. Shuffling the bytes (all the
# first bytes of each number together, then the second...) is a mixed blessing:
# float vertices shrink further (9.7 -> 7.7 MB) because their sign and exponent
# bytes line up, but UVs grow (9.3 -> 16.6 MB), because each corner's (u, v)
# repeats on the neighbouring faces and zlib finds those 8-byte repeats only in the
# original order. So each array is tried both ways on a 1 MB sample (`_shuffle_wins`).
PACKED = ".npyz"
_MAGIC = b"MWZ1"
_CHUNK = 4 << 20                 # bytes compressed between checks that the model is still idle
_SAMPLE = 1 << 20
# A rewrite has to be worth it: an array that will not come down to 80% of its size
# (noise, already compressed pixels) stays raw and is not tried again.
_WORTH = 0.8


def _shuffled(raw: np.ndarray, size: int) -> np.ndarray:
    return np.ascontiguousarray(raw.reshape(-1, size).T).reshape(-1)


def _shuffle_wins(raw: np.ndarray, size: int) -> bool:
    """Whether byte-shuffling compresses this array's middle megabyte by at least 10% more."""
    if size < 2 or raw.size < 2 * size:
        return False
    take = min(raw.size, _SAMPLE) // size * size
    start = (raw.size - take) // 2 // size * size
    sample = raw[start:start + take]
    plain = len(zlib.compress(sample, 1))
    return len(zlib.compress(_shuffled(sample, size), 1)) < 0.9 * plain


def _encode(data: np.ndarray, halted):
    """
    The compressed file's bytes, as a list of pieces, or None if `halted()` said
    to stop part way. Layout: magic, header length (u32), a JSON header (dtype,
    shape, shuffle) and one zlib stream, whose own checksum catches a damaged file.
    """
    flat = np.ascontiguousarray(data).reshape(-1)
    raw = flat.view(np.uint8)
    size = data.dtype.itemsize
    shuffle = size if _shuffle_wins(raw, size) else 0
    if shuffle:
        raw = _shuffled(raw, size)
    header = json.dumps({"dtype": data.dtype.str, "shape": list(data.shape), "shuffle": shuffle}).encode("ascii")
    pieces = [_MAGIC, struct.pack("<I", len(header)), header]
    z = zlib.compressobj(1)
    for start in range(0, raw.size, _CHUNK):
        if halted():
            return None
        pieces.append(z.compress(raw[start:start + _CHUNK]))
    pieces.append(z.flush())
    return pieces


def _decode(blob: bytes) -> np.ndarray:
    """An array from `_encode`'s bytes, or ValueError. Plain numbers only: nothing here can run code."""
    if blob[:4] != _MAGIC or len(blob) < 8:
        raise ValueError("not a compressed Meshwright array")
    (length,) = struct.unpack_from("<I", blob, 4)
    header = json.loads(blob[8:8 + length].decode("ascii"))
    dtype = np.dtype(header["dtype"])
    if dtype.kind not in "biuf" or dtype.fields is not None:
        raise ValueError(f"an array of {dtype} cannot be in this format")
    shape = tuple(int(n) for n in header["shape"])
    shuffle = int(header["shuffle"])
    if shuffle not in (0, dtype.itemsize):
        raise ValueError("its header does not describe it")
    nbytes = int(np.prod(shape, dtype=np.int64)) * dtype.itemsize
    raw = zlib.decompress(memoryview(blob)[8 + length:], bufsize=max(nbytes, 1))
    if len(raw) != nbytes:
        raise ValueError(f"it holds {len(raw)} bytes, not {nbytes}")
    flat = np.frombuffer(raw, np.uint8)
    # Either way a copy, so the array is writable as np.load's would be.
    flat = np.ascontiguousarray(flat.reshape(shuffle, -1).T) if shuffle else flat.copy()
    return flat.reshape(-1).view(dtype).reshape(shape)


# The compactor runs at the lowest thread priority, so it only ever uses a core
# nothing else wants. While it holds a model's file lock (`ParkStore._io`, a few
# milliseconds of reading or writing) it runs at normal priority: otherwise a busy
# machine could starve it while an undo on that model waits for the lock.
_LOWEST, _NORMAL = -2, 0
_background = threading.local()


def _set_priority(level: int) -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.SetThreadPriority(kernel.GetCurrentThread(), level)
    except Exception:                                  # noqa: BLE001, S110 - a hint, never a requirement
        pass


@contextlib.contextmanager
def _urgent():
    low = getattr(_background, "low", False)
    if low:
        _set_priority(_NORMAL)
    try:
        yield
    finally:
        if low:
            _set_priority(_LOWEST)


# ====================================================================== leaves
def _signature(array):
    """
    What identifies an array's contents without reading them: where its data
    starts, its shape, strides and type. Two arrays with the same signature that are
    both alive look at the same bytes, whichever object holds them — `np.asarray`
    of a mesh's vertices is a new object over the same memory, and must be written
    once, not twice. The outermost array that owns the memory is returned too, so
    the record can tell when that memory has been given back and reused.
    """
    root = array
    while isinstance(root.base, np.ndarray):
        root = root.base
    return (array.__array_interface__["data"][0], array.shape, array.strides, array.dtype.str), root


class ArrayRef:
    """An array in a spilled value: written (`key`) or still in memory (`obj`)."""
    __slots__ = ("key", "obj", "name", "dtype", "shape", "nbytes", "tracked", "sig")

    def __init__(self, key=None, obj=None, name="", dtype="", shape=(), nbytes=0, tracked=False):
        self.key, self.obj, self.name = key, obj, name
        self.dtype, self.shape, self.nbytes, self.tracked = dtype, tuple(shape), int(nbytes), bool(tracked)
        self.sig = _signature(obj)[0] if obj is not None else None

    def json(self):
        return {"$a": self.key, "dtype": self.dtype, "shape": list(self.shape),
                "nbytes": self.nbytes, "tracked": self.tracked}


class ImageRef:
    """A texture image in a spilled value, kept as its raw pixels."""
    __slots__ = ("key", "obj", "name", "mode", "format", "info", "nbytes")

    def __init__(self, key=None, obj=None, name="", mode="", fmt=None, info=None, nbytes=0):
        self.key, self.obj, self.name = key, obj, name
        self.mode, self.format, self.info, self.nbytes = mode, fmt, info, int(nbytes)

    def json(self):
        return {"$img": self.key, "mode": self.mode, "format": self.format,
                "info": to_json(self.info), "nbytes": self.nbytes}


class MeshRef:
    """
    A mesh in a spilled value: its two arrays, its metadata, and the per-face and
    per-vertex attribute arrays a loader left on it. A binary STL comes in with
    trimesh's 2-byte attribute word per face under face_attributes["stl"]; refusing
    such a mesh kept Revert's copy of every STL in memory for the life of the model.
    """
    __slots__ = ("key", "vertices", "faces", "metadata", "attributes", "__weakref__")

    def __init__(self, key, vertices, faces, metadata, attributes=None):
        self.key, self.vertices, self.faces, self.metadata = key, vertices, faces, metadata
        self.attributes = attributes or {}

    def json(self):
        doc = {"$mesh": self.key, "vertices": self.vertices.json(), "faces": self.faces.json(),
               "metadata": to_json(self.metadata)}
        if self.attributes:
            doc["attributes"] = to_json(self.attributes)
        return doc


class InlineRef:
    """
    A value that could not be written exactly, kept in memory by the store.

    Only parking uses it, so that a model whose one odd value cannot be written is
    still put away rather than refused; that value alone stays in memory. A
    folder that names one cannot be read by another process, and says so.
    """
    __slots__ = ("token",)

    def __init__(self, token):
        self.token = token

    def json(self):
        return {"$inline": self.token}


_LEAVES = (ArrayRef, ImageRef, MeshRef, InlineRef)


def _is_image(value) -> bool:
    return hasattr(value, "getbands") and hasattr(value, "mode") and hasattr(value, "size")


def _attributes(mesh) -> dict:
    """A mesh's non-empty attribute dicts, as plain dicts, keyed "face" / "vertex"."""
    out = {}
    for kind, held in (("face", mesh.face_attributes), ("vertex", mesh.vertex_attributes)):
        if len(held):
            out[kind] = dict(held)
    return out


# ====================================================================== values
def pack(value, store, name: str):
    """
    `value` as a tree of plain data whose arrays, images and meshes are references.

    Exact or not at all: every type here comes back as the same type with the same
    contents. Tuples stay tuples, an OrderedDict stays ordered, numpy scalars keep
    their dtype — a palette whose share is a numpy float would otherwise come back a
    Python float and print differently. Anything else raises Unspillable, and the
    caller keeps that value in memory.
    """
    kind = type(value)
    if value is None or kind in (bool, int, float, str):
        return value
    if isinstance(value, np.ndarray):
        return store.ref_array(value, name)
    if isinstance(value, np.generic):
        if value.dtype.kind not in "biuf":
            raise Unspillable(f"numpy {value.dtype}")
        return {"$np": value.dtype.str, "v": value.item()}
    if kind is dict:
        if all(type(k) is str and not k.startswith("$") for k in value):
            return {k: pack(v, store, f"{name}.{k}") for k, v in value.items()}
        return {"$d": [[pack(k, store, name), pack(v, store, f"{name}.{i}")]
                       for i, (k, v) in enumerate(value.items())]}
    if kind is OrderedDict:
        return {"$od": [[pack(k, store, name), pack(v, store, f"{name}.{i}")]
                        for i, (k, v) in enumerate(value.items())]}
    if kind is list:
        return [pack(v, store, f"{name}.{i}") for i, v in enumerate(value)]
    if kind is tuple:
        return {"$t": [pack(v, store, f"{name}.{i}") for i, v in enumerate(value)]}
    if kind is bytes:
        return {"$b": base64.b64encode(value).decode("ascii")}
    if _is_image(value):
        return store.ref_image(value, name)
    import trimesh
    if isinstance(value, trimesh.Trimesh):
        return store.ref_mesh(value, name)
    raise Unspillable(kind.__name__)


def unpack(tree, store):
    """The value `pack` was given, read back from memory or disk."""
    if tree is None or type(tree) in (bool, int, float, str):
        return tree
    if isinstance(tree, ArrayRef):
        return store.array(tree)
    if isinstance(tree, ImageRef):
        return store.image(tree)
    if isinstance(tree, MeshRef):
        return store.mesh(tree)
    if isinstance(tree, InlineRef):
        return store.inline_value(tree)
    if type(tree) is list:
        return [unpack(v, store) for v in tree]
    if type(tree) is dict:
        tag = _tag(tree)
        if tag is None:
            return {k: unpack(v, store) for k, v in tree.items()}
        if tag == "$t":
            return tuple(unpack(v, store) for v in tree["$t"])
        if tag == "$od":
            return OrderedDict((unpack(k, store), unpack(v, store)) for k, v in tree["$od"])
        if tag == "$d":
            return {unpack(k, store): unpack(v, store) for k, v in tree["$d"]}
        if tag == "$np":
            return np.dtype(tree["$np"]).type(tree["v"])
        if tag == "$b":
            return base64.b64decode(tree["$b"])
    raise BundleError(f"an entry of an unknown kind ({type(tree).__name__})")


def _tag(d: dict):
    for key in d:
        if type(key) is str and key.startswith("$"):
            return key
    return None


def leaves(tree):
    """Every reference in a tree, including the arrays inside a mesh."""
    if isinstance(tree, MeshRef):
        yield tree
        yield tree.vertices
        yield tree.faces
        yield from leaves(tree.metadata)
        yield from leaves(tree.attributes)
    elif isinstance(tree, ImageRef):
        yield tree
        yield from leaves(tree.info)
    elif isinstance(tree, _LEAVES):
        yield tree
    elif type(tree) is list:
        for v in tree:
            yield from leaves(v)
    elif type(tree) is dict:
        for v in tree.values():
            yield from leaves(v)


def to_json(tree):
    """A tree as it is written into tab.json. Every array must be on disk by now."""
    if isinstance(tree, (ArrayRef, ImageRef)):
        if tree.key is None:
            raise BundleError(f"{tree.name} was not written before the bundle")
        return tree.json()
    if isinstance(tree, _LEAVES):
        return tree.json()
    if type(tree) is list:
        return [to_json(v) for v in tree]
    if type(tree) is dict:
        return {k: to_json(v) for k, v in tree.items()}
    return tree


def from_json(doc):
    """The tree `to_json` wrote, with its references made into reference objects."""
    if type(doc) is list:
        return [from_json(v) for v in doc]
    if type(doc) is not dict:
        return doc
    tag = _tag(doc)
    if tag == "$a":
        return ArrayRef(key=doc["$a"], dtype=doc["dtype"], shape=doc["shape"], nbytes=doc.get("nbytes", 0),
                        tracked=doc.get("tracked", False), name=doc["$a"])
    if tag == "$img":
        return ImageRef(key=doc["$img"], mode=doc["mode"], fmt=doc.get("format"),
                        info=from_json(doc.get("info")), nbytes=doc.get("nbytes", 0), name=doc["$img"])
    if tag == "$mesh":
        return MeshRef(doc["$mesh"], from_json(doc["vertices"]), from_json(doc["faces"]),
                       from_json(doc["metadata"]), from_json(doc.get("attributes")))
    if tag == "$inline":
        return InlineRef(doc["$inline"])
    if tag in ("$t", "$od", "$d"):
        return {tag: from_json(doc[tag])}
    return {k: from_json(v) for k, v in doc.items()}


# ====================================================================== the folder
def _remove_tree(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


_swept = False


def sweep_stale(now=None, prefix: str = TEMP_PREFIX) -> list:
    """
    Remove temporary park folders a Meshwright that is no longer running left
    behind (a crash, a killed MCP server). Only folders older than a day whose
    owning process is gone: an assistant's session can sit idle for hours, and
    its undo history must not vanish under it. `prefix` names which kind of
    folder (the MCP server keeps all its models under one `meshwright-mcp-*`).
    """
    import psutil
    now = time.time() if now is None else now
    removed = []
    for path in glob.glob(os.path.join(tempfile.gettempdir(), prefix + "*")):
        try:
            if now - os.path.getmtime(path) < STALE_AGE_S:
                continue
            try:
                with open(os.path.join(path, OWNER), encoding="ascii") as fh:
                    pid = int(fh.read().strip() or 0)
            except (OSError, ValueError):
                pid = 0
            if pid == os.getpid():
                continue
            try:
                alive = bool(pid) and psutil.pid_exists(pid)
            except (OverflowError, ValueError):
                alive = False                    # a number no process can have
            if alive:
                continue
            shutil.rmtree(path, ignore_errors=True)
            removed.append(path)
        except OSError:
            continue
    return removed


def sweep_once() -> None:
    """`sweep_stale`, the first time any model in this process starts."""
    global _swept
    if _swept:
        return
    _swept = True
    for prefix in SWEPT:
        try:
            sweep_stale(prefix=prefix)
        except Exception:                              # noqa: BLE001 - tidying must never stop a model opening
            pass


def temporary_root(parent=None, prefix: str = TEMP_PREFIX) -> str:
    """
    A fresh temporary park folder, marked with the process that owns it. `parent`:
    where to make it (the system's temp folder if None).
    """
    sweep_once()
    root = tempfile.mkdtemp(prefix=prefix, dir=parent)
    with open(os.path.join(root, OWNER), "w", encoding="ascii") as fh:
        fh.write(str(os.getpid()))
    return root


class ParkStore:
    """
    One model's park folder: arrays written once, read back shared.

    `owned` folders (a temporary one, or `<session>/park`) are deleted with the
    store, and at exit. A folder the caller chose is emptied of what the store
    wrote but left in place.
    """

    def __init__(self, root: str, log=None, owned: bool = True):
        os.makedirs(root, exist_ok=True)
        self.root = root
        self.owned = owned
        self.log = log or (lambda m, level="info": None)
        self._sizes = {}                                  # key -> bytes on disk
        self._used = set()                                # every key ever handed out
        self._sigs = {}                                   # array signature -> (weakref to its memory, key)
        self._images = {}                                 # id(image) -> (weakref, key)
        self._live = weakref.WeakValueDictionary()        # key -> the array or image last read or written
        self._mesh_refs = {}                              # id(mesh) -> (weakref, MeshRef)
        self._meshes = weakref.WeakValueDictionary()      # mesh key -> Trimesh
        self._inline = {}                                 # token -> value kept in memory
        self._tokens = itertools.count(1)
        self._warned_low = False
        self._warned_write = False
        # The compactor (another thread) rewrites files here while the model is in
        # use. Every touch of a file — read, write, delete, move — holds `_io`, so
        # neither side ever sees the other's half-done work. The model's own lock is
        # not enough: the compactor must not hold that one, or the model looks busy.
        self._io = threading.RLock()
        self._packed = set()                              # keys whose file is the compressed form
        self._tried = set()                               # keys that would not compress enough
        self._leftover = {}                               # key -> bytes of a raw file that could not be deleted yet
        self._synced = set()                              # keys whose file is known to be on the disk itself
        self._closed = False
        # Bumped by anything that should cancel a compaction under way: the folder
        # deleted or moved, a park beginning. One that finds it changed gives up.
        self._epoch = 0
        # A folder another process wrote (a tab brought back after a restart, §5f):
        # values that one kept in memory instead of on disk are not here.
        self.foreign = False
        self._finalizer = weakref.finalize(self, _remove_tree, root) if owned else None

    def adopt_files(self) -> int:
        """
        Take the files already in the folder as this store's own: a folder written by
        an earlier run of Meshwright (§5f). Every key is reserved, so nothing new is
        ever written over a file its tab.json names; sizes are counted for the cap;
        half-written `.tmp` files from a stop mid-write go. Returns the files found.
        """
        forms = {}                                        # key -> {"raw": bytes, "packed": bytes}
        with self._io:
            try:
                entries = list(os.scandir(self.root))
            except OSError:
                return 0
            for entry in entries:
                name = entry.name
                if name.endswith(".tmp"):
                    try:
                        os.remove(entry.path)
                    except OSError:
                        pass
                    continue
                if name.endswith(PACKED):
                    key, form = name[:-len(PACKED)], "packed"
                elif name.endswith(".npy"):
                    key, form = name[:-4], "raw"
                else:
                    continue
                try:
                    forms.setdefault(key, {})[form] = entry.stat().st_size
                except OSError:
                    continue
            for key, sizes in forms.items():
                self._used.add(key)
                self._synced.add(key)                     # it outlived the run that wrote it
                if "packed" in sizes:
                    # Both forms: a compaction stopped between its rename and its delete.
                    # The compressed one counts; the raw one goes at the next tidy.
                    self._sizes[key] = sizes["packed"]
                    self._packed.add(key)
                    if "raw" in sizes:
                        self._leftover[key] = sizes["raw"]
                else:
                    self._sizes[key] = sizes["raw"]
        return len(forms)

    def cancel_compaction(self) -> None:
        """A compaction under way gives up (a park is beginning)."""
        with self._io:
            self._epoch += 1

    def freeze(self) -> None:
        """No more compaction here: Meshwright is closing and the folder stays as it is."""
        with self._io:
            self._closed = True
            self._epoch += 1

    def needed_bytes(self, trees) -> int:
        """What `collect(trees)` would leave on disk, without deleting anything."""
        named = {leaf.key for tree in trees for leaf in leaves(tree)
                 if isinstance(leaf, (ArrayRef, ImageRef)) and leaf.key}
        with self._io:
            return int(sum(size for key, size in self._sizes.items()
                           if key in named or self._live.get(key) is not None))

    # ------------------------------------------------------------ size
    @property
    def total_bytes(self) -> int:
        """Bytes on disk: compressed files at their compressed size (the cap counts those)."""
        with self._io:
            return int(sum(self._sizes.values()) + sum(self._leftover.values()))

    def keys(self) -> list:
        return sorted(self._sizes)

    def path(self, key: str) -> str:
        return os.path.join(self.root, key + ".npy")

    def zpath(self, key: str) -> str:
        """Where the compressed form of `key` lives (see `compact`)."""
        return os.path.join(self.root, key + PACKED)

    def _new_key(self, name: str) -> str:
        base = _SAFE_NAME.sub("_", name)[:80] or "a"
        key, n = base, 1
        while key in self._used:
            n += 1
            key = f"{base}-{n}"
        self._used.add(key)
        return key

    # ------------------------------------------------------------ references
    def key_of(self, value):
        """The key `value` was written or read under, if it is still that same memory."""
        if isinstance(value, np.ndarray):
            sig, _ = _signature(value)
            held = self._sigs.get(sig)
        else:
            held = self._images.get(id(value))
            if held is not None and held[0]() is not value:
                held = None
        if held is None or held[0]() is None or held[1] not in self._sizes:
            return None
        return held[1]

    def ref_array(self, array, name: str) -> ArrayRef:
        if array.dtype.hasobject:
            raise Unspillable("an array of Python objects")
        from trimesh.caching import TrackedArray
        meta = dict(dtype=array.dtype.str, shape=array.shape, nbytes=array.nbytes,
                    tracked=isinstance(array, TrackedArray), name=name)
        key = self.key_of(array)
        return ArrayRef(key=key, **meta) if key else ArrayRef(obj=array, **meta)

    def ref_image(self, image, name: str) -> ImageRef:
        # Raw pixels come back as the same image only for modes numpy represents
        # one to one; a palette image, say, would come back as its index numbers.
        try:
            probe = image.crop((0, 0, 1, 1))
            from PIL import Image
            same = Image.fromarray(np.asarray(probe)).mode == image.mode
        except Exception:                              # noqa: BLE001
            same = False
        if not same:
            raise Unspillable(f"a {image.mode} image")
        info = pack(dict(getattr(image, "info", {}) or {}), self, name + ".info")
        w, h = image.size
        meta = dict(mode=image.mode, fmt=getattr(image, "format", None), info=info,
                    nbytes=w * h * len(image.getbands()), name=name)
        key = self.key_of(image)
        return ImageRef(key=key, **meta) if key else ImageRef(obj=image, **meta)

    def ref_mesh(self, mesh, name: str) -> MeshRef:
        held = self._mesh_refs.get(id(mesh))
        if held is not None and held[0]() is mesh and self._describes(held[1], mesh):
            return held[1]
        # What a loaded model carries beyond its arrays is an empty colour visual
        # (the loaders move colour and UV off the mesh), plain metadata and loader
        # attribute arrays. A mesh with a colour visual stays in memory rather than
        # come back without it.
        if getattr(mesh.visual, "kind", None) is not None:
            raise Unspillable("a mesh with colours on it")
        data = mesh._data.data
        ref = MeshRef(self._new_key(name), self.ref_array(data["vertices"], name + ".vertices"),
                      self.ref_array(data["faces"], name + ".faces"),
                      pack(dict(mesh.metadata), self, name + ".meta"),
                      pack(_attributes(mesh), self, name + ".attr"))
        self._mesh_refs[id(mesh)] = (weakref.ref(mesh), ref)
        self._meshes[ref.key] = mesh
        return ref

    def _describes(self, ref: MeshRef, mesh) -> bool:
        """
        Whether a reference made for `mesh` earlier still names its arrays. Usually
        it does, but `share_arrays` may since have swapped one for an identical
        array another step holds (Revert's copy is shared with the first step right
        after loading), and a stale reference would keep the old one alive.
        """
        data = mesh._data.data
        for name, part in (("vertices", ref.vertices), ("faces", ref.faces)):
            array = data.get(name)
            if part.obj is not None:
                if part.obj is not array:
                    return False
            elif array is None or self.key_of(array) != part.key:
                return False
        # An attribute added or replaced since would be lost by the old reference.
        now = _attributes(mesh)
        if set(now) != set(ref.attributes):
            return False
        for kind, held in now.items():
            refs = ref.attributes[kind]
            if type(refs) is not dict or set(refs) != set(held):
                return False
            for key, value in held.items():
                part = refs[key]
                if not isinstance(part, ArrayRef):
                    return False
                if part.obj is not None:
                    if part.obj is not value:
                        return False
                elif self.key_of(value) != part.key:
                    return False
        return True

    def inline(self, value) -> InlineRef:
        token = f"i{next(self._tokens)}"
        self._inline[token] = value
        return InlineRef(token)

    def inline_value(self, ref: InlineRef):
        if ref.token not in self._inline:
            if self.foreign:
                # The rare value a park could not write (a texture in an unusual
                # format) went with the Meshwright that kept it in memory. The rest of
                # the model is still worth having.
                self.log("One value of this model was not saved with it and is missing "
                         "(most likely one texture map).", "warn")
                return None
            raise BundleError("it needs a value that was kept in memory by another session")
        return self._inline[ref.token]

    # ------------------------------------------------------------ writing
    def write(self, obj, name: str, sync: bool = False) -> str:
        """
        Write one array or image (once) and return its key. Raises OSError.

        `sync` makes sure the file is really on the disk, not only in the system's
        write cache, before this returns: the recovery copy needs that, or a power
        cut seconds after a change could leave a tab.json naming a file that never
        reached the disk. A file written earlier without it is flushed now.
        """
        key = self.key_of(obj)
        if key is not None:
            if sync and key not in self._synced:
                self._sync_existing(key)
            return key
        image = not isinstance(obj, np.ndarray)
        data = np.asarray(obj) if image else obj
        # Faces are int64 in memory and almost never need more than 32 bits; the
        # file says what the array was, so reading it back restores the type.
        if data.dtype == np.int64 and data.size and data.min() >= 0 and data.max() < 2 ** 32:
            data = data.astype(np.uint32)
        key = self._new_key(name)
        path = self.path(key)
        tmp = path + ".tmp"
        with self._io:
            try:
                with open(tmp, "wb") as fh:
                    np.save(fh, data, allow_pickle=False)
                    size = fh.tell()
                    if sync:
                        fh.flush()
                        os.fsync(fh.fileno())
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            self._sizes[key] = size
            if sync:
                self._synced.add(key)
        self._register(obj, key)
        return key

    def _sync_existing(self, key: str) -> None:
        """Flush a file written earlier without `sync` (an undo step spilled to disk)."""
        with self._io:
            path = self.zpath(key) if key in self._packed else self.path(key)
            try:
                # Flushing needs a handle that may write; nothing is written through it.
                with open(path, "r+b") as fh:
                    os.fsync(fh.fileno())
            except OSError:
                return                                    # tried again at the next save
            self._synced.add(key)

    def _register(self, obj, key: str) -> None:
        self._live[key] = obj
        if isinstance(obj, np.ndarray):
            sig, root = _signature(obj)
            self._sigs[sig] = (weakref.ref(root), key)
        else:
            self._images[id(obj)] = (weakref.ref(obj), key)

    def materialise(self, trees, keep=None, sync: bool = False) -> int:
        """
        Write the arrays and images in `trees` that are still only referenced, and
        let go of them. `keep` is what something in memory still holds (array
        signatures and image ids): those are left as they are, since writing them
        would free nothing. None writes everything (parking).

        A write that fails leaves that reference holding its array, so nothing is
        lost, and says so once. Returns the bytes written. `sync`: see `write`.
        """
        written = 0
        try:
            for tree in trees:
                for leaf in leaves(tree):
                    if not isinstance(leaf, (ArrayRef, ImageRef)):
                        continue
                    if leaf.obj is None:
                        # Already on disk (an undo step spilled earlier): flushed once.
                        if sync and leaf.key and leaf.key not in self._synced:
                            self._sync_existing(leaf.key)
                        continue
                    if keep is not None and self._held_in(leaf, keep):
                        continue
                    before = self.total_bytes
                    leaf.key = self.write(leaf.obj, leaf.name, sync=sync)
                    leaf.obj = None
                    written += self.total_bytes - before
        except OSError as why:
            if not self._warned_write:
                self._warned_write = True
                self.log(f"Undo steps could not be saved to {self.root} ({why}). "
                         "They stay in memory instead.", "warn")
            if keep is None:
                raise
        if written:
            self._check_free_space()
        return written

    @staticmethod
    def _held_in(leaf, keep) -> bool:
        if isinstance(leaf, ArrayRef):
            return leaf.sig in keep
        return id(leaf.obj) in keep

    def _check_free_space(self) -> None:
        try:
            free = shutil.disk_usage(self.root).free
        except OSError:
            return
        if free >= LOW_DISK_BYTES:
            self._warned_low = False
        elif not self._warned_low:
            self._warned_low = True
            self.log(f"The drive Meshwright keeps its undo steps on has only {free / GB:.1f} GB free. "
                     "Free some space, or close models you have finished with.", "warn")

    # ------------------------------------------------------------ reading
    def array(self, ref: ArrayRef):
        if ref.obj is not None:
            return ref.obj
        live = self._live.get(ref.key)
        if live is not None and isinstance(live, np.ndarray):
            return self._tracked(live) if ref.tracked else live
        data = self._load(ref.key)
        if data.dtype.str != ref.dtype:
            data = data.astype(np.dtype(ref.dtype))
        if tuple(data.shape) != tuple(ref.shape):
            raise BundleError(f"{ref.key} is not the shape it was written as")
        if ref.tracked:
            data = self._tracked(data)
        self._register(data, ref.key)
        return data

    def _load(self, key: str) -> np.ndarray:
        """
        The array under `key`, from whichever form is on disk. Both may be there for
        a moment (a compaction that stopped between writing the compressed file and
        deleting the raw one): each is complete, so either will do; the one this
        store last knew of is tried first.
        """
        raw, packed = self.path(key), self.zpath(key)
        order = (packed, raw) if key in self._packed else (raw, packed)
        with self._io:
            for i, path in enumerate(order):
                try:
                    if path == packed:
                        with open(path, "rb") as fh:
                            return _decode(fh.read())
                    return np.load(path, allow_pickle=False)
                except FileNotFoundError as why:
                    if i == 0:
                        continue
                    raise BundleError(f"{key} could not be read ({why})") from None
                except (OSError, ValueError, zlib.error) as why:
                    raise BundleError(f"{key} could not be read ({why})") from None

    @staticmethod
    def _tracked(array):
        from trimesh.caching import TrackedArray, tracked_array
        return array if isinstance(array, TrackedArray) else tracked_array(array)

    def image(self, ref: ImageRef):
        if ref.obj is not None:
            return ref.obj
        live = self._live.get(ref.key)
        if live is not None and not isinstance(live, np.ndarray):
            return live
        from PIL import Image
        pixels = self._load(ref.key)
        image = Image.fromarray(pixels)
        if image.mode != ref.mode:
            raise BundleError(f"{ref.key}.npy came back as a {image.mode} image, not {ref.mode}")
        image.info = unpack(ref.info, self) or {}
        if ref.format is not None:
            # trimesh writes a JPEG texture back as JPEG and everything else as PNG,
            # judging by this; without it a reloaded JPEG would export differently.
            image.format = ref.format
        self._register(image, ref.key)
        return image

    def mesh(self, ref: MeshRef):
        mesh = self._meshes.get(ref.key)
        if mesh is not None:
            return mesh
        import trimesh
        vertices, faces = self.array(ref.vertices), self.array(ref.faces)
        attributes = unpack(ref.attributes, self) if ref.attributes else {}
        mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False, validate=False,
                               metadata=unpack(ref.metadata, self),
                               face_attributes=attributes.get("face"),
                               vertex_attributes=attributes.get("vertex"))
        # The constructor wraps each array in a new view; put back the very objects
        # other steps hold, as `share_arrays` does, so shared stays shared.
        mesh._data.data["vertices"] = self._tracked(vertices)
        mesh._data.data["faces"] = self._tracked(faces)
        self._meshes[ref.key] = mesh
        self._mesh_refs[id(mesh)] = (weakref.ref(mesh), ref)
        return mesh

    def pending(self, tree):
        """The arrays and images in `tree` that are referenced but not yet written."""
        for leaf in leaves(tree):
            if isinstance(leaf, (ArrayRef, ImageRef)) and leaf.obj is not None:
                yield leaf.obj

    # ------------------------------------------------------------ tidying
    def collect(self, trees) -> int:
        """
        Delete the files nothing needs any more, and return the bytes freed.

        A file is needed if a tree still names it, or if the array it holds is
        alive in memory: that one would only be written again the next time its
        step is spilled.
        """
        named = {leaf.key for tree in trees for leaf in leaves(tree)
                 if isinstance(leaf, (ArrayRef, ImageRef)) and leaf.key}
        freed = 0
        with self._io:
            self._remove_leftovers()
            for key in list(self._sizes):
                if key in named or self._live.get(key) is not None:
                    continue
                try:
                    for path in (self.path(key), self.zpath(key)):
                        try:
                            os.remove(path)
                        except FileNotFoundError:
                            pass
                except OSError:
                    continue                     # a scanner may hold it for a moment; next time
                freed += self._sizes.pop(key) + self._leftover.pop(key, 0)
                self._packed.discard(key)
                self._tried.discard(key)
        self._sigs = {s: v for s, v in self._sigs.items() if v[0]() is not None and v[1] in self._sizes}
        self._images = {i: v for i, v in self._images.items() if v[0]() is not None and v[1] in self._sizes}
        self._mesh_refs = {i: v for i, v in self._mesh_refs.items() if v[0]() is not None}
        return freed

    def relocate(self, root: str) -> None:
        """Move every file to `root` (a caller's folder) and work there from now on."""
        root = os.path.abspath(root)
        if os.path.normcase(root) == os.path.normcase(os.path.abspath(self.root)):
            return
        os.makedirs(root, exist_ok=True)
        with self._io:
            self._epoch += 1
            for key in list(self._sizes):
                for suffix in (".npy", PACKED):
                    source = os.path.join(self.root, key + suffix)
                    if os.path.isfile(source):
                        shutil.move(source, os.path.join(root, key + suffix))
            # The description goes last, as it was written: a folder with a tab.json
            # must already hold every file the tab.json names.
            for name in (UI_PAYLOAD, BUNDLE):
                if os.path.isfile(os.path.join(self.root, name)):
                    shutil.move(os.path.join(self.root, name), os.path.join(root, name))
            old, owned = self.root, self.owned
            self.root, self.owned = root, False
        if self._finalizer is not None:
            self._finalizer.detach()
            self._finalizer = None
        if owned:
            _remove_tree(old)

    def destroy(self) -> None:
        """Delete everything this store wrote (and its folder, if it made it)."""
        self._live = weakref.WeakValueDictionary()
        self._meshes = weakref.WeakValueDictionary()
        self._sigs, self._images, self._mesh_refs, self._inline = {}, {}, {}, {}
        # Waits for a compaction's file work in hand (milliseconds), and stops the rest.
        with self._io:
            self._closed = True
            self._epoch += 1
            if self.owned:
                if self._finalizer is not None:
                    self._finalizer()
                else:
                    _remove_tree(self.root)
            else:
                for key in list(self._sizes):
                    for path in (self.path(key), self.zpath(key)):
                        try:
                            os.remove(path)
                        except OSError:
                            pass
                for name in (BUNDLE, UI_PAYLOAD):
                    try:
                        os.remove(os.path.join(self.root, name))
                    except OSError:
                        pass
            self._sizes, self._leftover = {}, {}
            self._packed, self._tried = set(), set()

    # ------------------------------------------------------------ compaction
    def keys_held(self, tokens: set) -> set:
        """The keys of files whose array (signature) or image (id) is among `tokens`."""
        out = set()
        for sig, (ref, key) in list(self._sigs.items()):
            if sig in tokens and ref() is not None:
                out.add(key)
        for ident, (ref, key) in list(self._images.items()):
            if ident in tokens and ref() is not None:
                out.add(key)
        return out

    def compactable(self, key: str, min_bytes: int) -> bool:
        """A raw file big enough to be worth compressing, not tried before."""
        size = self._sizes.get(key)
        return (size is not None and size >= min_bytes and key not in self._packed
                and key not in self._tried and not self._closed)

    def compact(self, key: str, halted=lambda: None):
        """
        Rewrite one raw file in the compressed form. Returns the bytes saved, 0 if
        it was not worth it or not possible, or None if `halted()` said to stop.

        Only the reading and the writing hold `_io`; the compressing (nearly all of
        the time) holds nothing, so undo on the model never waits for it. The order
        on disk is what makes a crash at any point harmless: the compressed file is
        written as `.tmp`, flushed to the disk, and renamed into place before the
        raw file is deleted. Until the rename only the raw file counts (a `.tmp` is
        never read); after it both are complete; after the delete, the compressed
        one. Nothing that names the file changes, since its key does not.
        """
        self.last_io_s = 0.0
        with self._io, _urgent():
            began = time.perf_counter()
            if not self.compactable(key, 0):
                return 0
            epoch, raw_path, raw_size = self._epoch, self.path(key), self._sizes[key]
            try:
                data = np.load(raw_path, allow_pickle=False)
            except (OSError, ValueError):
                return 0
            finally:
                self.last_io_s = time.perf_counter() - began
        if data.dtype.kind not in "biuf" or data.dtype.fields is not None:
            with self._io:
                self._tried.add(key)
            return 0
        pieces = _encode(data, halted)
        del data
        if pieces is None:
            return None
        size = sum(len(p) for p in pieces)
        with self._io, _urgent(), self._timing():
            if self._closed or self._epoch != epoch or key not in self._sizes or key in self._packed:
                return None if halted() else 0
            if size > _WORTH * raw_size:
                self._tried.add(key)
                return 0
            final = self.zpath(key)
            tmp = final + ".tmp"
            try:
                with open(tmp, "wb") as fh:
                    fh.writelines(pieces)
                    fh.flush()
                    # The raw file is about to go: the compressed one must really be
                    # on the disk first, not only in the system's write cache.
                    os.fsync(fh.fileno())
                os.replace(tmp, final)
            except Exception:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            self._packed.add(key)
            self._synced.add(key)
            self._sizes[key] = size
            try:
                os.remove(raw_path)
            except FileNotFoundError:
                pass
            except OSError:
                self._leftover[key] = raw_size          # a scanner holds it; counted until it goes
            return raw_size - size

    last_io_s = 0.0

    @contextlib.contextmanager
    def _timing(self):
        """Adds the time spent inside to `last_io_s`: how long `compact` held the files."""
        began = time.perf_counter()
        try:
            yield
        finally:
            self.last_io_s += time.perf_counter() - began

    def _remove_leftovers(self) -> None:
        """Raw files a compaction could not delete at the time (call with `_io` held)."""
        for key in list(self._leftover):
            try:
                os.remove(self.path(key))
            except FileNotFoundError:
                pass
            except OSError:
                continue
            del self._leftover[key]

    # ------------------------------------------------------------ the bundle
    def drop_bundle(self) -> None:
        """This folder no longer describes the model as a whole (a park begins, or ended)."""
        with self._io:
            # A park is beginning (or the model is open again): a compaction under way
            # gives up rather than finish while the folder is being described.
            self._epoch += 1
            for name in (BUNDLE, UI_PAYLOAD):
                try:
                    os.remove(os.path.join(self.root, name))
                except FileNotFoundError:
                    pass

    def write_json(self, name: str, doc, sync: bool = False) -> None:
        path = os.path.join(self.root, name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, separators=(",", ":"))
            if sync:
                fh.flush()
                os.fsync(fh.fileno())
        os.replace(tmp, path)


def read_bundle(root: str) -> dict:
    """
    The `tab.json` of a park folder, checked before anything is taken from it.

    A folder without it was never finished (or has been opened again since); one
    whose `tab.json` does not parse was cut off while being written; one written by
    another schema is not guessed at; and one that names a file that is not there
    is incomplete. Each of those is refused with the reason, never read in part.
    """
    path = os.path.join(root, BUNDLE)
    if not os.path.isfile(path):
        raise BundleError("it was not put away completely")
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as why:
        raise BundleError(f"its description is damaged ({why})") from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        found = doc.get("schema") if isinstance(doc, dict) else None
        raise BundleError(f"it was written in a different format ({found!r}, expected {SCHEMA})")
    # Either form will do: an older step may have been compressed since (`ParkStore.compact`).
    missing = sorted({key for key in _keys_in(doc)
                      if not any(os.path.isfile(os.path.join(root, key + suffix)) for suffix in (".npy", PACKED))})
    if missing:
        raise BundleError(f"{len(missing)} of its files are missing ({', '.join(missing[:3])})")
    return doc


def verify_bundle(root: str, doc: dict) -> None:
    """
    Every file a tab.json names is whole: a raw file is as long as its own header says,
    a compressed one begins as one should. One small read per file, so it is cheap
    enough for every tab at start (§5f); it finds a file a failing disk cut short or
    emptied before anything tries to build a model from it. Raises BundleError naming
    the first bad file.
    """
    for key in sorted(set(_keys_in(doc))):
        packed = os.path.join(root, key + PACKED)
        raw = os.path.join(root, key + ".npy")
        try:
            if os.path.isfile(packed):
                with open(packed, "rb") as fh:
                    head = fh.read(8)
                if head[:4] != _MAGIC or len(head) < 8:
                    raise BundleError(f"{key}{PACKED} is damaged")
                continue
            with open(raw, "rb") as fh:
                major, _minor = np.lib.format.read_magic(fh)
                read = np.lib.format.read_array_header_1_0 if major == 1 else np.lib.format.read_array_header_2_0
                shape, _fortran, dtype = read(fh)
                start = fh.tell()
            size = os.path.getsize(raw)
        except BundleError:
            raise
        except (OSError, ValueError) as why:
            raise BundleError(f"{key}.npy is damaged ({why})") from None
        if size < start + int(np.prod(shape, dtype=np.int64)) * dtype.itemsize:
            raise BundleError(f"{key}.npy is cut short")


def _keys_in(doc):
    if type(doc) is list:
        for v in doc:
            yield from _keys_in(v)
    elif type(doc) is dict:
        for tag in ("$a", "$img"):
            if tag in doc:
                yield doc[tag]
        for v in doc.values():
            yield from _keys_in(v)


# ====================================================================== the service side
def _pack_or_inline(value, store, name):
    try:
        return pack(value, store, name)
    except Unspillable:
        return store.inline(value)


def _pack_or_none(value, store, name):
    """For a recovery copy, read by another process: what cannot be written is left out."""
    try:
        return pack(value, store, name)
    except Unspillable:
        return None


def _array_signatures(value, out: set) -> None:
    """Signatures of the arrays (and ids of the images) a field holds in memory."""
    if value is None:
        return
    if isinstance(value, np.ndarray):
        out.add(_signature(value)[0])
    elif isinstance(value, dict):
        for v in list(value.values()):
            _array_signatures(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _array_signatures(v, out)
    elif _is_image(value):
        out.add(id(value))
    elif hasattr(value, "_data") and hasattr(value._data, "data"):        # a Trimesh
        for name in ("vertices", "faces"):
            array = value._data.data.get(name)
            if array is not None:
                out.add(_signature(array)[0])


class ParkMixin:
    """
    Undo history that spills to disk, display copies kept for undo, and putting a
    whole model away (`park`) and bringing it back (`unpark`). Mixed into
    MeshService; works on its `_states`, `_redo`, `_origin`, `_displays` and
    `materials`.

    **What stays in memory** (§4.4): the current step, whole; the two nearest
    geometry steps on each side of it (undo and redo), trimmed as Phase 0 left them;
    and paint steps on those geometries while their paint layers come to under
    64 MB. Everything older goes to the model's park folder and is read back when
    undo reaches it. Steps of models under `spill_from_faces` faces stay in memory:
    at that size thirty steps cost less than the files would.

    **Display copies.** The decimated copy the viewport draws is almost all of what
    a textured undo costs (§5a: 4 s of 4.4 s at 1.3 M faces). Each geometry's copy
    is kept, keyed by its gid and the display settings: in memory for the current
    geometry, on disk for the rest. Copies are never used under different settings.

    Keeping the nearest neighbour on each side in memory too (`display_neighbours
    = 1`) was measured on the 1.3 M-face spheres: it held 27 MB (STL) and 36 MB
    (textured GLB) more and made undo 0.01–0.03 s faster — reading a copy back takes
    about that long from an SSD. Not worth it, so it is off.
    """

    UNDO_KEEP_GEOMETRY = 2
    UNDO_PAINT_BUDGET = 64 * 1024 ** 2
    spill_from_faces = 100_000
    park_cap_bytes = PARK_CAP_BYTES
    display_neighbours = 0

    # Compaction (Phase 8, see `compact`). Steps within this many geometry steps of
    # the current one keep raw files, on both sides: the two held in memory and the
    # first one undo or redo reads from disk, so the undos people actually make stay
    # as fast as before. Files under a megabyte are not worth the work (a 100 k-face
    # step's vertices are 2.4 MB). It waits until the model has been left alone this
    # many seconds, so a run of edits never competes with it.
    compact_spare_geometry = UNDO_KEEP_GEOMETRY + 1
    compact_min_bytes = 1 << 20
    compact_idle_s = 5.0
    compact_in_background = True

    _park = None
    _parked = False
    _park_unavailable = False
    _park_generation = 0          # bumped each time the history is spilled (any change)
    _park_touched = 0.0           # time.monotonic() of that

    # The recovery copy (§4.3 "Crash recovery", §5f): with autosave the park folder is
    # the tab's own session folder, and its tab.json is kept up to date as the model
    # changes. `_autosave_doc` is the tree the tab.json on disk was written from: the
    # files it names are never tidied away until a newer tab.json has replaced it.
    # A change of paint alone is written once the model has been left alone this long.
    autosave_idle_s = 2.0
    _autosave_doc = None
    _autosave_sig = None          # what the model was when that tab.json was written
    _autosave_gid = None          # the geometry on screen then
    _autosave_warned = False
    _autosaving = False           # the autosave thread holds the lock, briefly
    # Where the temporary folder goes when there is no session folder: None is the
    # system's temp folder. The MCP server points every model's here at one folder
    # of its own, so a server its client killed leaves one thing to sweep, not many.
    park_home = None

    # ------------------------------------------------------------ the folder
    def _park_store(self, folder=None, required: bool = False):
        """
        The model's park folder, made when it is first needed. With autosave it is
        `park` inside this run's session folder; without it (the MCP server, tests,
        a batch) a temporary folder deleted when the model closes or Meshwright
        exits. None if no folder can be made, after saying so once; spilling then
        simply does not happen.
        """
        if folder is not None:
            folder = os.path.abspath(folder)
            if self._park is None:
                os.makedirs(folder, exist_ok=True)
                self._park = ParkStore(folder, self.log, owned=False)
            else:
                self._park.relocate(folder)
            return self._park
        if self._park is not None:
            return self._park
        if self._park_unavailable and not required:
            return None
        try:
            store = getattr(self, "store", None)
            if store is not None:
                # The tab's session folder itself (§5f): its undo files are the same
                # files its recovery copy names, and the folder is kept or deleted with
                # the tab (SessionStore), never by the park store.
                self._park = ParkStore(store.dir, self.log, owned=False)
            else:
                self._park = ParkStore(temporary_root(self.park_home), self.log, owned=True)
        except OSError as why:
            if required:
                from engine.service import ServiceError
                raise ServiceError(f"There is nowhere to put the model away: {why}")
            self._park_unavailable = True
            self.log(f"Undo steps will stay in memory: no folder could be made for them ({why}).", "warn")
            return None
        return self._park

    def _park_reset(self) -> None:
        """Forget every file and display copy of the model held until now."""
        COMPACTOR.forget(self)
        self._park_generation += 1
        store = getattr(self, "store", None)
        if store is not None:
            store.request_cancel()
        if self._park is not None:
            self._park.destroy()
        self._park = None
        self._parked = False
        self._park_unavailable = False
        self._displays.clear()
        self._autosave_doc = None
        self._autosave_sig = None
        self._autosave_gid = None

    def _park_trees(self, recovery: bool = True) -> list:
        """
        Everything that refers to the park folder: the history, the display copies,
        and (`recovery`) the tree the tab.json on disk was written from.
        """
        trees = []
        for st in list(self._states) + list(self._redo) + ([self._origin] if self._origin else []):
            trees.extend(st._away.values())
        for entry in self._displays.values():
            if entry.get("tree") is not None:
                trees.append(entry["tree"])
        if recovery and self._autosave_doc is not None:
            trees.append(self._autosave_doc)
        return trees

    # ------------------------------------------------------------ undo spill
    def _worth_spilling(self, st) -> bool:
        mesh = st.peek("mesh")
        if mesh is None:
            return st.spilled
        return len(mesh.faces) >= self.spill_from_faces

    @staticmethod
    def _paint_cost(st, seen: set):
        """
        Bytes a step's paint layers would add to those already kept (`seen`), and
        what identifies them. Paint steps share layers — a stroke changes `slots` and
        `hand` and keeps the rest — so only what is new to the kept set counts.
        """
        cost, mine = 0, set()
        paint = st.peek("paint")
        if paint is not None:
            for value in paint.values():
                if isinstance(value, np.ndarray):
                    sig = _signature(value)[0]
                    if sig not in seen and sig not in mine:
                        mine.add(sig)
                        cost += value.nbytes
        elif "paint" in st._away:
            for leaf in leaves(st._away["paint"]):
                if isinstance(leaf, ArrayRef):
                    token = leaf.key or leaf.sig
                    if token not in seen and token not in mine:
                        mine.add(token)
                        cost += leaf.nbytes
        return cost, mine

    def _resident_ids(self) -> set:
        """ids of the steps that stay in memory (see the class docstring)."""
        current = self.current
        keep = {id(current)}
        used, seen = 0, set()
        for side in (self._states[-2::-1], self._redo[::-1]):
            gids, geometry = {current.gid}, 0
            for st in side:
                if st.gid not in gids:
                    gids.add(st.gid)
                    geometry += 1
                    if geometry > self.UNDO_KEEP_GEOMETRY:
                        break
                    keep.add(id(st))
                    continue
                cost, layers = self._paint_cost(st, seen)
                if used + cost <= self.UNDO_PAINT_BUDGET:
                    used += cost
                    seen |= layers
                    keep.add(id(st))
        return keep

    def _spill_history(self) -> None:
        """Send the steps that need not be in memory to disk, then tidy the folder."""
        current = self.current
        if current is None or self._parked:
            return
        held = list(self._states) + list(self._redo)
        resident = self._resident_ids()
        store = self._park
        for st in held:
            if id(st) in resident or not self._worth_spilling(st):
                continue
            store = store or self._park_store()
            if store is None:
                break
            st.spill(store)
        origin = self._origin
        if origin is not None and self._worth_spilling(origin):
            store = store or self._park_store()
            if store is not None:
                origin.spill(store)
        # Pieces shared with a step still in memory keep its mesh; the rest let go.
        kept_shells = {id(st.shells) for st in held if id(st) in resident}
        for st in held + ([origin] if origin is not None else []):
            tree = st._away.get("mesh")
            if isinstance(tree, MeshRef) and id(st.shells) not in kept_shells \
                    and st.shells.held_mesh() is not None:
                st.shells.detach(lambda ref=tree, s=st._store: s.mesh(ref))
        store = self._evict_displays(store)
        if store is None:
            return
        keep = set()
        for st in held:
            if id(st) in resident:
                for name in st.FIELDS:
                    _array_signatures(st.peek(name), keep)
        if origin is not None:
            for name in origin.FIELDS:
                _array_signatures(origin.peek(name), keep)
        _array_signatures(self.materials.maps, keep)
        store.materialise(self._park_trees(), keep)
        if store.total_bytes > self.park_cap_bytes:
            self._prune_to_cap(store)
        store.collect(self._park_trees())
        # The history moved: what is old has changed, and the compactor waits for
        # the model to be left alone again before it looks.
        self._park_generation += 1
        self._park_touched = time.monotonic()
        if self.compact_in_background:
            COMPACTOR.notify(self)

    def _prune_to_cap(self, store) -> None:
        """The owner's cap: past it, the oldest undo steps go, with a plain word."""
        dropped = 0
        # Counted without the recovery copy: it still names the steps about to be
        # dropped until a new one is written, which happens straight after.
        while store.needed_bytes(self._park_trees(recovery=False)) > self.park_cap_bytes and len(self._states) > 1:
            self._states.pop(0)
            dropped += 1
        if dropped and self._autosave_doc is not None:
            self._checkpoint(self._autosave_signature())
        store.collect(self._park_trees())
        if dropped:
            self.log(f"Undo goes back {len(self._states) - 1} steps now: the oldest {dropped} were "
                     f"dropped to keep this model's undo files under {self.park_cap_bytes / GB:g} GB.", "warn")

    def _bring_back(self, st) -> None:
        """Read a spilled step back, or refuse in words if its files are gone."""
        try:
            st.load()
        except (BundleError, OSError) as why:
            from engine.service import ServiceError
            raise ServiceError(f"That undo step could not be read back from disk ({why}). "
                               "The steps after it are still there.") from None

    # ------------------------------------------------------------ compaction
    def _near_steps(self, reach: int) -> list:
        """The current step and every step within `reach` geometry steps of it, both sides."""
        current = self.current
        near = [current]
        for side in (self._states[-2::-1], self._redo[::-1]):
            gids, geometry = {current.gid}, 0
            for st in side:
                if st.gid not in gids:
                    geometry += 1
                    if geometry > reach:
                        break
                    gids.add(st.gid)
                near.append(st)
        return near

    def _compact_spared(self, store) -> set:
        """
        Keys whose files stay raw: anything the current step and its neighbours use,
        whether they hold it in memory (a file read back by undo stays while its
        array is alive, and is what the step goes back to when it spills again) or
        only refer to it; their display copies; and the texture maps in use.
        """
        near = self._near_steps(self.compact_spare_geometry)
        keys, tokens = set(), set()
        for st in near:
            for tree in list(st._away.values()):
                keys.update(leaf.key for leaf in leaves(tree) if isinstance(leaf, (ArrayRef, ImageRef)) and leaf.key)
            for name in st.FIELDS:
                _array_signatures(st.peek(name), tokens)
        gids = {st.gid for st in near}
        for (gid, _key), entry in list(self._displays.items()):
            if gid in gids:
                if entry.get("tree") is not None:
                    keys.update(leaf.key for leaf in leaves(entry["tree"])
                                if isinstance(leaf, (ArrayRef, ImageRef)) and leaf.key)
                _array_signatures(entry.get("base"), tokens)
        _array_signatures(self.materials.maps, tokens)
        return keys | store.keys_held(tokens)

    def _compact_plan(self):
        """The store, and the keys worth compressing, oldest step first. Call under the model's lock."""
        store = self._park
        if store is None or not self._states or store._closed:
            return store, []
        spared = self._compact_spared(store)
        if self._parked:
            # Put away, the model holds no texture maps: tab.json names the ones in use,
            # and they stay raw so that bringing the tab back reads them at full speed.
            try:
                spared |= set(_keys_in(read_bundle(store.root).get("materials") or {}))
            except (BundleError, OSError, ValueError):
                return store, []
        keys, seen = [], set()
        for tree in self._park_trees():
            for leaf in leaves(tree):
                key = getattr(leaf, "key", None)
                if not isinstance(leaf, (ArrayRef, ImageRef)) or not key or key in seen:
                    continue
                seen.add(key)
                if key not in spared and store.compactable(key, self.compact_min_bytes):
                    keys.append(key)
        return store, keys

    def compact(self, stop=None) -> dict:
        """
        Compress the files of older undo steps (§4.3, Phase 8): one pass, as far as
        it gets while the model stays idle. The background thread (`COMPACTOR`) calls
        this once the model has been left alone for `compact_idle_s`; tests and
        measurements call it directly.

        **Which files.** Those of steps more than `compact_spare_geometry` geometry
        steps from the current one, on either side, and Revert's copy; never one the
        current step or a neighbour also uses (faces most steps share, a UV channel,
        a display copy). Only files over `compact_min_bytes`. A parked model (a tab put
        away) is compressed by the same rule, its texture maps spared too, so bringing
        it back reads the current step raw; a pass stops if it is put away or brought
        back while it works.

        **Never in the way.** The model's lock is only tried, never waited for, and
        held just long enough to list the files (well under a millisecond). Between
        every 4 MB it compresses, the pass checks that the model is still idle,
        unchanged, not parked, cleared or closed, and gives up the file in hand if
        not. Undo into a compressed step reads it back like any other.

        Returns what it did: files compressed, bytes before and after, CPU seconds
        (this thread's), the longest wait it could have caused an undo (`io_max_s`),
        how many files it left, and why it stopped (None: it finished).
        """
        stop = stop or (lambda: False)
        out = {"files": 0, "bytes_before": 0, "bytes_after": 0, "cpu_s": 0.0, "seconds": 0.0,
               "io_max_s": 0.0, "remaining": 0, "stopped": None}
        t0, c0 = time.perf_counter(), time.thread_time()
        store = self._park
        # Nothing big enough on disk: do not so much as try the lock (the tabs'
        # thread reads a held lock as "busy" and skips putting the model away).
        if store is None or not any(store.compactable(k, self.compact_min_bytes) for k in list(store._sizes)):
            return out
        lock = self.lock
        if not lock.acquire(blocking=False):
            out["stopped"] = "busy"
            return out
        try:
            store, keys = self._compact_plan()
            generation = self._park_generation
            parked = self._parked
        finally:
            lock.release()

        def halted():
            if stop():
                return "stopped"
            if store._closed or self._park is not store:
                return "closed"
            if self._parked != parked:
                # Put away (a pass of its own follows) or brought back (planned again later).
                return "parked" if self._parked else "changed"
            if self._park_generation != generation:
                return "changed"
            if not lock.acquire(blocking=False):
                return "busy"
            lock.release()
            return None

        out["remaining"] = len(keys)
        for key in keys:
            why = halted()
            if why:
                out["stopped"] = why
                break
            before = store._sizes.get(key, 0)
            try:
                saved = store.compact(key, halted)
            except OSError:
                out["stopped"] = "disk"                # full, or the folder went: raw stays, nothing lost
                break
            if saved is None:
                out["stopped"] = halted() or "stopped"
                break
            out["remaining"] -= 1
            if saved:
                out["files"] += 1
                out["bytes_before"] += before
                out["bytes_after"] += before - saved
            # How long it held the files: the longest an undo could have waited for it.
            out["io_max_s"] = max(out["io_max_s"], round(store.last_io_s, 4))
        out["cpu_s"] = round(time.thread_time() - c0, 3)
        out["seconds"] = round(time.perf_counter() - t0, 3)
        return out

    # ------------------------------------------------------------ display copies
    def _display_gids_in_memory(self) -> set:
        current = self.current
        gids = {current.gid}
        if self.display_neighbours:
            for side in (self._states[-2::-1], self._redo[::-1]):
                for st in side:
                    if st.gid != current.gid:
                        gids.add(st.gid)
                        break
        return gids

    def _evict_displays(self, store):
        """Display copies of geometry still in the history but not near: to disk, or dropped."""
        if not self._displays:
            return store
        history = {st.gid for st in list(self._states) + list(self._redo)}
        near = self._display_gids_in_memory()
        settings = (self.preview_max_faces, self.preview_detail)
        for k, entry in list(self._displays.items()):
            gid, key = k
            if gid not in history:
                del self._displays[k]
                continue
            base = entry.get("base")
            if base is None or (gid in near and key[:2] == settings):
                continue
            if base.get("total_faces", 0) < self.spill_from_faces:
                del self._displays[k]            # cheap to build again; not worth a file
                continue
            store = store or self._park_store()
            if store is None:
                del self._displays[k]
                continue
            try:
                entry["tree"] = pack(base, store, f"pv{gid}")
            except Unspillable:
                del self._displays[k]
                continue
            entry["base"] = None
        return store

    def _show_display(self, st, key) -> None:
        """Put the stored display copy of `st` into the preview cache, if there is one."""
        cache = self._preview_cache
        if cache.get("base") is not None and cache.get("mesh") is st.mesh \
                and cache.get("uv") is st.uv and cache.get("key") == key:
            return
        entry = self._displays.get((st.gid, key))
        if entry is None:
            return
        base = entry.get("base")
        if base is None:
            try:
                base = unpack(entry["tree"], self._park)
            except (BundleError, OSError) as why:
                # Not worth refusing an undo over: the copy is built again instead.
                self.log(f"A stored display copy could not be read ({why}); building it again.", "warn")
                del self._displays[(st.gid, key)]
                return
            entry["base"] = base
        cache.clear()
        cache.update(mesh=st.mesh, uv=st.uv, key=key, base=base)

    def _turn_display(self, source, target, matrix) -> None:
        """
        A display copy for a turned step, made from the one before by turning it.

        A turn sends no geometry to the viewport: the viewer turns the copy it is
        already drawing (app.js `bakeGroupRotation`). So that turned copy is what the
        person saw for this step, and undoing back into it later should show the
        same — instead of decimating the turned mesh from scratch, which at 1.3 M
        textured faces took 4.6 s and gives a copy that differs in which triangles it
        kept. A rigid turn changes no face, UV or piece, only where the corners are.
        Only for decimated copies: a full-detail copy is the mesh itself, cheap to
        build again exactly.
        """
        if not self.lean_history:
            return
        from engine.preview import display_key
        counts = list(source.shells.counts) if source.shells else None
        key = display_key(self.preview_max_faces, counts, self.preview_detail)
        entry = self._displays.get((source.gid, key))
        base = entry.get("base") if entry else None
        if base is None or not base.get("reduce_now"):
            return
        import trimesh
        vertices = np.asarray(base["vertices"])
        turned = dict(base)
        turned["vertices"] = trimesh.transformations.transform_points(
            vertices.astype(np.float64), matrix).astype(vertices.dtype)
        self._displays[(target.gid, key)] = {"base": turned, "tree": None}

    def _carry_display(self, source, target) -> None:
        """
        A display copy for a step that kept every face and only moved corners (a move,
        a layout, a resize): the one before, with each piece's corners moved as that
        piece's own corners moved, instead of decimating the whole mesh again (several
        seconds at 1.3 M faces).

        How each piece moved is worked out from its corners, not told: an affine fit
        of the old corners to the new, checked against every one of them. A piece that
        did not move as one solid (part of the leftover run beyond the listed pieces,
        say) leaves the copy to be built again as before. Only for decimated copies; a
        full-detail copy is the mesh itself, built again exactly and cheaply.
        """
        if not self.lean_history or source is None or source is target:
            return
        from engine.preview import display_key
        counts = list(source.shells.counts) if source.shells else None
        if counts != (list(target.shells.counts) if target.shells else None):
            return
        if source.shells and source.shells._fixed:
            return
        key = display_key(self.preview_max_faces, counts, self.preview_detail)
        entry = self._displays.get((source.gid, key))
        base = entry.get("base") if entry else None
        if base is None or not base.get("reduce_now"):
            return
        old_mesh, new_mesh = source.peek("mesh"), target.peek("mesh")
        if old_mesh is None or new_mesh is None or len(old_mesh.vertices) != len(new_mesh.vertices) \
                or not np.array_equal(old_mesh.faces, new_mesh.faces):
            return
        old_uv, new_uv = source.peek("uv"), target.peek("uv")
        if old_uv is not new_uv and (old_uv is None or new_uv is None or not np.array_equal(old_uv, new_uv)):
            return                                       # the copy carries the texture layout too
        if (new_uv is None) != (base.get("split_uv") is None):
            return                                       # a copy with a texture layout for a model without one
        faces = np.asarray(new_mesh.faces)
        old_v = np.asarray(old_mesh.vertices, dtype=np.float64)
        new_v = np.asarray(new_mesh.vertices, dtype=np.float64)
        starts = source.shells.starts if counts else np.array([0, len(faces)], dtype=np.int64)
        shown_faces = np.asarray(base["faces"])
        shown = np.asarray(base["vertices"])
        runs = base.get("shell_face_counts") or [len(shown_faces)]
        if len(runs) != len(starts) - 1:
            return
        shown_starts = np.concatenate([[0], np.cumsum(runs)]).astype(np.int64)
        out = np.array(shown, copy=True)
        for i in range(len(starts) - 1):
            run = faces[starts[i]:starts[i + 1]]
            if not len(run):
                continue
            lo, hi = int(run.min()), int(run.max()) + 1        # a piece's corners are a block of their own
            a, b = old_v[lo:hi], new_v[lo:hi]
            if np.array_equal(a, b):
                continue
            fit = _affine_fit(a, b)
            if fit is None:
                return
            where = np.unique(shown_faces[shown_starts[i]:shown_starts[i + 1]])
            out[where] = (shown[where].astype(np.float64) @ fit[:3] + fit[3]).astype(shown.dtype)
        self._displays[(target.gid, key)] = {"base": dict(base, vertices=out), "tree": None}

    def _remember_display(self, st) -> None:
        cache = self._preview_cache
        base = cache.get("base")
        if base is not None and cache.get("mesh") is st.peek("mesh"):
            self._displays[(st.gid, cache["key"])] = {"base": base, "tree": None}

    # ------------------------------------------------------------ park and unpark
    def _unparked(self) -> None:
        """Bring a parked model back if it is parked; nothing otherwise."""
        if self._parked:
            with self.lock:
                if self._parked:
                    self._restore()

    def park(self, folder=None) -> dict:
        """
        Put the whole model away on disk and let go of its arrays.

        Every step of undo and redo, the original kept for Revert, the texture maps
        and the display copies go to `folder` (or the model's own park folder), and
        `tab.json` is written last to say the folder is complete. Afterwards the
        model holds almost nothing in memory (`resident_bytes()`). `unpark()` brings
        it back; so does anything that needs the model.
        """
        from engine.service import ServiceError
        with self.lock:
            try:
                if self._parked:
                    if folder is not None:
                        self._park.relocate(folder)
                    return self._park_summary(0.0)
            except OSError as why:
                raise ServiceError(f"The model could not be moved to {folder} ({why}). "
                                   "It is still put away where it was.") from None
            if not self._states:
                raise ServiceError("There is no model open to put away.")
            t0 = time.perf_counter()
            self._park_generation += 1           # a compaction under way stops (and see drop_bundle)
            # With autosave the folder's tab.json is the recovery copy: it stays until the
            # new one replaces it in one step, so a stop half-way through parking still
            # leaves the model as it was at its last change.
            recovery = self._recovery_folder(folder)
            try:
                store = self._park_store(folder, required=True)
                if recovery:
                    store.cancel_compaction()
                else:
                    store.drop_bundle()
            except OSError as why:
                raise ServiceError(f"There is nowhere to put the model away ({why}). It is still open.") from None
            held = list(self._states) + list(self._redo)
            try:
                for st in held:
                    st.spill(store, inline=True)
                if self._origin is not None:
                    self._origin.spill(store, inline=True)
                for (gid, _key), entry in list(self._displays.items()):
                    if entry.get("base") is not None:
                        try:
                            entry["tree"], entry["base"] = pack(entry["base"], store, f"pv{gid}"), None
                        except Unspillable:
                            del self._displays[(gid, _key)]
                maps = _pack_or_inline(dict(self.materials.maps), store, "m")
                doc = self._bundle_tree(store, maps)
                # As the recovery copy, everything it names reaches the disk first.
                store.materialise([doc], keep=None, sync=recovery)
                payload = self.materials.remembered_ui_payload()
                if payload is not None:
                    store.write_json(UI_PAYLOAD, payload)
                store.write_json(BUNDLE, to_json(doc), sync=True)
            except (OSError, BundleError) as why:
                if not recovery:
                    store.drop_bundle()
                # Nothing is lost: a reference that was not written still holds its array.
                raise ServiceError(f"The model could not be put away on disk ({why}). It is still open.") from None
            if recovery:
                self._autosave_doc = doc
                self._autosave_sig = self._autosave_signature()
                self._autosave_gid = self.current.gid
            for st in held + ([self._origin] if self._origin is not None else []):
                tree = st._away.get("mesh")
                if isinstance(tree, MeshRef):
                    st.shells.detach(lambda ref=tree, s=store: s.mesh(ref))
                else:
                    st.shells.release()
            self._drop_caches()
            self.materials.release_images()
            self._parked = True
            # Files from earlier spills that the bundle does not name (a step since
            # dropped from the history) go now; everything tab.json names stays.
            store.collect([doc])
            self._compact_later()
            return self._park_summary(time.perf_counter() - t0)

    def _compact_later(self) -> None:
        """Older steps' files may be compressed once the model has been left alone."""
        self._park_touched = time.monotonic()
        if self.compact_in_background:
            COMPACTOR.notify(self)

    def _recovery_folder(self, folder=None) -> bool:
        """Whether the park folder is (or will be) this tab's session folder, whose tab.json is the recovery copy."""
        store = getattr(self, "store", None)
        if store is None or getattr(store, "closed", False):
            return False
        if folder is None:
            return True
        return os.path.normcase(os.path.abspath(folder)) == os.path.normcase(os.path.abspath(store.dir))

    def _park_summary(self, seconds: float) -> dict:
        store = self._park
        return {"success": True, "parked": True, "folder": store.root, "files": len(store.keys()),
                "bytes": store.total_bytes, "seconds": round(seconds, 3)}

    def _live_fields(self, st, store) -> dict:
        """
        A step's fields for a recovery copy: those already on disk as they are, and
        those in memory packed afresh. Nothing about the step changes; its arrays
        stay where they are (the copy only names them, and `materialise` writes the
        ones not on disk yet).
        """
        fields = dict(st._away)
        for name in st.FIELDS:
            if name in fields:
                continue
            value = st._held.get(name)
            if value is None:
                continue
            tree = _pack_or_none(value, store, f"{st.PREFIX[name]}{st.id}")
            if tree is not None:
                fields[name] = tree
            elif not self._autosave_warned:
                self._autosave_warned = True
                self.log(f"The recovery copy of this model leaves out its {name}: it is in a form "
                         "that cannot be saved. Everything else is kept.", "warn")
        return fields

    def _bundle_tree(self, store, maps, live: bool = False) -> dict:
        """
        The contents of tab.json, still holding references (written by the caller).
        `live`: a recovery copy of a model that stays open (`_checkpoint`), rather
        than a park: in-memory steps and display copies are named without being let
        go, and nothing is kept in memory in place of a file (another process reads it).
        """
        shells, names = {}, {}
        keep = _pack_or_none if live else _pack_or_inline

        def shells_name(sh):
            if id(sh) not in names:
                name = f"s{len(names) + 1}"
                names[id(sh)] = name
                pieces = None
                if sh._fixed:
                    pieces = [keep(p, store, f"{name}.piece{i}") for i, p in enumerate(sh.built())]
                    if None in pieces:
                        pieces = None
                shells[name] = {"counts": list(sh.counts), "summary": keep(sh.summary, store, name),
                                "pieces": pieces}
            return names[id(sh)]

        def state(st):
            return {"id": st.id, "gid": st.gid, "operation": st.operation,
                    "analysis": keep(st.analysis, store, f"a{st.id}"),
                    "shells": shells_name(st.shells),
                    # Small, and lost with the step otherwise: the labels cut so far and
                    # where Lay out put the parts outlive the step that made them.
                    "letters": sorted(st.letters), "plates": st.plates, "place": st.place,
                    "fields": self._live_fields(st, store) if live else dict(st._away)}

        displays = [{"gid": gid, "key": pack(key, store, "key"), "base": entry["tree"]}
                    for (gid, key), entry in self._displays.items() if entry.get("tree") is not None]
        if live:
            # Display copies held in memory (the one on screen): named too, so a model
            # brought back after a restart is shown without decimating it again (§2.3).
            for (gid, key), entry in self._displays.items():
                base = entry.get("base")
                if entry.get("tree") is not None or base is None \
                        or base.get("total_faces", 0) < self.spill_from_faces:
                    continue
                tree = _pack_or_none(base, store, f"pv{gid}")
                if tree is not None:
                    displays.append({"gid": gid, "key": pack(key, store, "key"), "base": tree})

        origin = self._origin
        return {
            "schema": SCHEMA,
            "saved": time.strftime("%Y-%m-%d %H:%M:%S"),
            "file_path": self.file_path,
            "next_id": self._next_id,
            "preview_detail": self.preview_detail,
            "preview_max_faces": self.preview_max_faces,
            "history": keep(self.history, store, "history") if live else _pack_or_inline(self.history, store, "history"),
            "states": [state(st) for st in self._states],
            "redo": [state(st) for st in self._redo],
            "origin": ((self._live_fields(origin, store) if live else dict(origin._away))
                       if origin is not None else None),
            "shells": shells,
            "displays": displays,
            "materials": {"version": self.materials.version, "last_export_dir": self.materials.last_export_dir,
                          "maps": maps},
        }

    def _restore(self, load: bool = True) -> float:
        """
        Rebuild the model from its folder's tab.json. Returns the seconds it took.

        `load=False` (a tab brought back after a restart, `adopt_parked`) builds the
        history from tab.json alone and reads no array: the model stays put away until
        something needs it, which calls this again with `load=True`.
        """
        from engine.service import ServiceError, Shells, _State
        t0 = time.perf_counter()
        store = self._park
        try:
            doc = from_json(read_bundle(store.root))
            shells = {}
            for name, entry in doc["shells"].items():
                sh = Shells(None, entry["counts"])
                sh.summary = unpack(entry["summary"], store)
                if entry.get("pieces") is not None:
                    sh._built = dict(enumerate(unpack(entry["pieces"], store)))
                    sh._fixed = True
                shells[name] = sh

            def state(d):
                analysis = unpack(d["analysis"], store)
                if not isinstance(analysis, dict):
                    raise BundleError(f"step #{d['id']} was saved without its measurements")
                st = _State(d["id"], None, analysis, d["operation"], [], gid=d["gid"])
                st.shells = shells[d["shells"]]
                st.letters = frozenset(str(x) for x in d.get("letters") or ())
                st.plates = d.get("plates") if isinstance(d.get("plates"), dict) else None
                st.place = d.get("place") if type(d.get("place")) is int else None
                st._away, st._store = dict(d["fields"]), store
                tree = st._away.get("mesh")
                if isinstance(tree, MeshRef) and st.shells._source is None:
                    st.shells.detach(lambda ref=tree: store.mesh(ref))
                return st

            states = [state(d) for d in doc["states"]]
            redo = [state(d) for d in doc["redo"]]
            origin = None
            if doc.get("origin") is not None:
                origin = _State(0, None, None, "original", [], gid=0)
                origin._away, origin._store = dict(doc["origin"]), store
            displays = {(d["gid"], unpack(d["key"], store)): {"base": None, "tree": d["base"]}
                        for d in doc["displays"]}
            history = unpack(doc["history"], store) or []
            if not states:
                raise BundleError("it holds no steps")
            maps = None
            if load:
                maps = unpack(doc["materials"]["maps"], store) or {}
                states[-1].load()
        except (BundleError, KeyError, IndexError, TypeError, OSError) as why:
            raise ServiceError(f"This model could not be brought back from disk ({why}). "
                               "Open the file again.") from None
        self._states[:] = states
        self._redo[:] = redo
        self._origin = origin
        self._displays = displays
        self.history[:] = history
        self.file_path = doc["file_path"]
        self._next_id = doc["next_id"]
        self.preview_detail = doc["preview_detail"]
        self.preview_max_faces = doc["preview_max_faces"]
        self.materials.last_export_dir = doc["materials"]["last_export_dir"]
        recovery = self._recovery_folder()
        if recovery:
            # The tab.json on disk describes the model exactly as it now is: it stays,
            # and the files it names are kept until a newer one replaces it.
            self._autosave_doc = doc
        if not load:
            self._parked = True
            if recovery:
                self._autosave_sig = self._autosave_signature()
                self._autosave_gid = self.current.gid
            return time.perf_counter() - t0
        for name, image in maps.items():
            setattr(self.materials, name, image)
        saved_version = doc["materials"]["version"]
        try:
            with open(os.path.join(store.root, UI_PAYLOAD), encoding="utf-8") as fh:
                payload = json.load(fh)
        except (OSError, ValueError):
            payload = None
        if not isinstance(payload, dict) or payload.get("version") != saved_version:
            payload = None                     # encoded for maps from before a later change
        if store.foreign:
            # Version numbers come from a counter in each process: the one saved by an
            # earlier run could be handed out again here for different maps. The maps
            # get a new one; pictures encoded for exactly these maps come along under it,
            # so a textured tab brought back after a restart is not encoded again.
            self.materials._touch()
            if payload is not None:
                payload = dict(payload, version=self.materials.version)
        else:
            self.materials.version = saved_version
        if payload is not None:
            self.materials.remember_ui_payload(payload)
        store.foreign = False
        current = self.current
        counts = list(current.shells.counts) if current.shells else None
        from engine.preview import display_key
        self._show_display(current, display_key(self.preview_max_faces, counts, self.preview_detail))
        if recovery:
            self._autosave_sig = self._autosave_signature()
            self._autosave_gid = current.gid
        else:
            # From here the model is open again and will change; the folder no longer
            # describes it as a whole.
            store.drop_bundle()
        self._parked = False
        # Brought back: its older steps may be compressed once it is left alone.
        self._park_generation += 1
        self._park_touched = time.monotonic()
        if self.compact_in_background:
            COMPACTOR.notify(self)
        return time.perf_counter() - t0

    def unpark(self, preview: bool = True) -> dict:
        """
        Bring a parked model back: the current step and its display copy now, every
        other step when undo or redo reaches it. Returns the same result as any
        operation, so the viewport can draw it (without the geometry when `preview`
        is False: the window still has it, see `MeshService._result`).
        """
        with self.lock:
            seconds = self._restore() if self._parked else 0.0
            st = self._require()
            res = self._result(st, preview=preview)
            res["restored_in"] = round(seconds, 3)
            return res

    # ------------------------------------------------------------ the recovery copy (§5f)
    def adopt_parked(self) -> dict:
        """
        Take the model saved in this service's session folder (`store.dir`) by an
        earlier run of Meshwright as this service's model, put away: its history is
        read from tab.json, its arrays stay on disk until it is shown. Every file the
        tab.json names is checked first, so a damaged copy is refused here, in words
        naming the file, rather than when someone clicks its tab.
        """
        from engine.service import ServiceError
        with self.lock:
            store = getattr(self, "store", None)
            if store is None:
                raise ServiceError("There is no saved model to bring back.")
            if self._states:
                raise ServiceError("A model is already open here.")
            try:
                verify_bundle(store.dir, read_bundle(store.dir))
            except BundleError as why:
                raise ServiceError(f"its saved copy is incomplete or damaged ({why}).") from None
            park = ParkStore(store.dir, self.log, owned=False)
            park.adopt_files()
            park.foreign = True
            self._park = park
            try:
                seconds = self._restore(load=False)
            except ServiceError:
                self._park = None
                self._parked = False
                self._states.clear()
                self._redo.clear()
                raise
            self._compact_later()
            return {"success": True, "parked": True, "folder": store.dir, "files": len(park.keys()),
                    "bytes": park.total_bytes, "seconds": round(seconds, 3)}

    def _autosave_signature(self) -> tuple:
        """What a recovery copy depends on: the steps, the one on screen, the maps, the display setting."""
        current = self.current
        return (self.file_path, tuple(st.id for st in self._states), tuple(st.id for st in self._redo),
                id(current.analysis) if current is not None else None, self.materials.version,
                self.preview_detail, len(self.history))

    def _autosave_soon(self) -> None:
        """
        Ask for the recovery copy to be brought up to date (on the autosave thread):
        at once after a change of shape, or once the model has been left alone for
        `autosave_idle_s` after a change of paint, colour or texture alone.
        """
        store = getattr(self, "store", None)
        if store is None or store.closed or self._parked or not self._states:
            return
        if self._autosave_signature() == self._autosave_sig:
            return
        moved = self._autosave_gid != self.current.gid
        store.request(0.0 if moved else self.autosave_idle_s)

    def _autosave_write(self, timeout=None):
        """
        Bring the recovery copy up to date now, if the model changed since the last.
        Returns True when it is (or nothing was to do), False if writing failed, and
        None if the model's lock could not be had within `timeout` seconds (an
        operation running on it; the autosave thread tries again).
        """
        lock = self.lock
        got = lock.acquire() if timeout is None else lock.acquire(timeout=max(0.0, float(timeout)))
        if not got:
            return None
        # While it writes, the tabs read the held lock as "saving", not "busy": a
        # close or a switch waits the fraction of a second instead of refusing.
        self._autosaving = True
        try:
            store = getattr(self, "store", None)
            if store is None or store.closed or self._parked or not self._states:
                return True
            sig = self._autosave_signature()
            if sig == self._autosave_sig:
                return True
            return self._checkpoint(sig)
        finally:
            self._autosaving = False
            lock.release()

    def save_ui_payload(self) -> None:
        """
        Keep the maps as the page shows them (seconds to encode for a 2048px set)
        beside the recovery copy, once per set of maps, so a textured tab brought
        back after a restart shows at once. They are only ever taken back for the
        maps they were encoded from (see `_restore`); a failure costs only that wait.
        """
        if self._parked or not self._recovery_folder():
            return
        store = self._park_store()
        payload = self.materials.remembered_ui_payload()
        if store is None or payload is None:
            return
        mark = (store.root, payload.get("version"))
        if getattr(self, "_ui_payload_saved", None) == mark:
            return
        try:
            store.write_json(UI_PAYLOAD, payload)
        except OSError:
            return
        self._ui_payload_saved = mark

    def _checkpoint(self, sig) -> bool:
        """
        Write the recovery copy: the model's park bundle, without putting it away.

        Call with the model's lock held. Every step, the display copy on screen and
        the texture maps are named in a new tab.json; only arrays not already on disk
        are written (raw `.npy`, once each: a change of shape writes its vertices and
        display copy, a stroke of paint its paint layers). tab.json goes last, in one
        step, so a stop at any moment leaves the previous copy or this one, whole.
        Files only the previous copy named are deleted after, never before.
        """
        session = getattr(self, "store", None)
        store = self._park_store()
        if store is None or session is None:
            return False
        t0, c0 = time.perf_counter(), time.thread_time()
        before = store.total_bytes
        try:
            maps = {}
            for name, image in dict(self.materials.maps).items():
                maps[name] = None if image is None else _pack_or_none(image, store, f"m.{name}")
            doc = self._bundle_tree(store, maps, live=True)
            # Every file tab.json names must be on the disk before tab.json is: a
            # power cut otherwise leaves a copy naming files that never arrived.
            store.materialise([doc], keep=None, sync=True)
            store.write_json(BUNDLE, to_json(doc), sync=True)
        except (OSError, BundleError) as why:
            if not self._autosave_warned:
                self._autosave_warned = True
                self.log(f"Meshwright could not save a recovery copy of this model in {store.root} ({why}). "
                         "Your work is still open: export it if you want to be sure of keeping it.", "warn")
            return False
        self._autosave_doc = doc
        self._autosave_sig = sig
        self._autosave_gid = self.current.gid
        self.save_ui_payload()
        written = store.total_bytes - before
        store.collect(self._park_trees())
        session.last_write = {"seconds": round(time.perf_counter() - t0, 4),
                              "cpu_s": round(time.thread_time() - c0, 4),
                              "bytes": int(max(0, written)), "files": len(store.keys())}
        return True

    def trim(self) -> int:
        """
        The first step of putting a model aside (a tab switched away from, §4.4):
        let go of what is quick to work out again, keep what makes showing it again
        quick. Returns the bytes freed.

        Dropped: the brush's face-centre tree, the colour panel's hue table, the
        picture tool's light copy, every built piece, and all of trimesh's derived
        data for the current step, the ray scene included. Kept: the display copy
        (rebuilding it is most of the cost of showing a model again, §2.3) and the
        per-face colour table that copy was drawn from (`_own_cache`, which keys the
        display copy's colours). Nothing here changes any answer; the next result
        simply works a little out again (`face_normals`, `area_faces`: tens of ms at
        1.3 M faces).
        """
        from engine.service import trim_mesh_cache
        with self.lock:
            if self._parked or not self._states:
                return 0
            before = self.resident_bytes()
            self._centre_cache = None
            self._relief_cache = None          # found again in seconds; a click session keeps its own
            from engine import bridge_hair
            bridge_hair._KEPT.clear()          # hair slices, made again on the next preview
            self._hsv_cache = None
            self._snapshot_cache = None
            self._topo_cache = None
            for st in list(self._states) + list(self._redo):
                st.shells.release()
            mesh = self.current.peek("mesh")
            if mesh is not None:
                trim_mesh_cache(mesh)
            return max(0, before - self.resident_bytes())


# ====================================================================== the background compactor
class _Compactor:
    """
    The one background thread that compresses older undo files (`ParkMixin.compact`),
    for every model in the process.

    A model is put on its list each time its history spills, and looked at once it
    has been left alone for its `compact_idle_s`; a pass that finishes takes it off
    again until it next changes. The list holds models weakly, and a pass holds
    one only while working on it, so a model nobody holds any more is never kept
    alive (its temporary folder is deleted when it goes). The thread is a daemon at
    the lowest priority, and is asked to stop and waited for at exit, so it never
    writes while Python is tearing down.
    """

    def __init__(self):
        self._due = weakref.WeakKeyDictionary()     # model -> time.monotonic() it may be looked at
        self._guard = threading.Lock()
        self._wake = threading.Event()
        self._halt = threading.Event()
        self._thread = None
        self._at_exit = False

    def notify(self, model) -> None:
        if self._halt.is_set():
            return
        with self._guard:
            self._due[model] = model._park_touched + model.compact_idle_s
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="meshwright-compactor", daemon=True)
                self._thread.start()
                if not self._at_exit:
                    self._at_exit = True
                    atexit.register(self.stop)
        self._wake.set()

    def forget(self, model) -> None:
        with self._guard:
            self._due.pop(model, None)

    def stop(self, timeout: float = 5.0) -> None:
        """Stop the thread, after the file it is on gives up (at most one 4 MB piece)."""
        self._halt.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        _background.low = True
        _set_priority(_LOWEST)
        while not self._halt.is_set():
            self._wake.clear()
            wait = self._pass()
            if self._halt.is_set():
                return
            self._wake.wait(wait)

    def _pass(self):
        """Look at every model that is due. Returns how long to sleep (None: until notified)."""
        now = time.monotonic()
        with self._guard:
            due = list(self._due.items())
        wait = None
        for model, when in due:
            if self._halt.is_set():
                return None
            if when > now:
                wait = when - now if wait is None else min(wait, when - now)
                continue
            try:
                out = model.compact(stop=self._halt.is_set)
            except Exception:                          # noqa: BLE001 - never let one model stop the thread
                out = {"stopped": "error"}
            with self._guard:
                if self._due.get(model) != when:
                    continue                           # it changed meanwhile and was put back with a new time
                if out["stopped"] in ("busy", "changed"):
                    # In use: look again once it has been left alone for a while.
                    later = time.monotonic() + model.compact_idle_s
                    self._due[model] = later
                    wait = later - now if wait is None else min(wait, later - now)
                else:
                    self._due.pop(model, None)        # finished, closed, parked, or the disk refused
            now = time.monotonic()
        return wait


COMPACTOR = _Compactor()
