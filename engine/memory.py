"""
Giving back the memory of models that are finished with, and saying plainly when there is none.

A trimesh mesh and its own helpers point at each other, so a mesh nothing uses any more is
not freed when the last name for it goes: it waits for Python's garbage collector, which
counts objects and not megabytes. A model of five million faces is a few dozen objects, so
the collector sees nothing to do while each dropped copy holds a gigabyte. `let_go()` is
called where big meshes are dropped, and collects once the program has grown enough for it
to be worth the moment it takes.
"""
import gc

import numpy as np

GROWN = 256 * 2**20             # bytes gained since the last look that make a collection worth it
RAY_BYTES = 300                 # per face, measured
_level = 0                      # what the program held after the last look


def held() -> int:
    """Bytes this process has asked the system for, or 0 when that cannot be read."""
    try:
        import psutil

        info = psutil.Process().memory_info()
        return int(getattr(info, "private", None) or info.rss)
    except Exception:           # noqa: BLE001 - no figure: Python's own collector still runs
        return 0


def let_go(dropped: int = 0) -> bool:
    """
    Collect meshes nothing uses any more, if there may be enough of them to matter.

    `dropped`: bytes the caller knows it has just let go of (a closed model), which do not
    show as growth. Returns whether it collected.
    """
    global _level
    now = held()
    if now + int(dropped) - _level < GROWN:
        _level = min(_level, now)
        return False
    gc.collect()
    _level = held()
    return True


def need(size: int) -> None:
    """
    Raise MemoryError now if `size` bytes cannot be had, before work that would need them.

    The ray-caster (Embree) does not raise when it runs out: it takes the whole program down
    with it. So the memory is really asked for, which also makes Windows grow its page file if
    it is allowed to, and handed straight back untouched, which costs next to nothing.
    """
    size = int(size)
    if size >= GROWN:
        let_go()
        try:
            np.empty(size, np.uint8)
        except MemoryError:
            gc.collect()
            np.empty(size, np.uint8)


def need_rays(mesh) -> None:
    """`need` for casting rays at this mesh: the ray-caster's own copy of it and trimesh's."""
    need(len(mesh.faces) * RAY_BYTES)


def ran_out(why: BaseException) -> bool:
    """Whether an error means there was not enough memory, whichever library raised it."""
    if isinstance(why, MemoryError):
        return True
    said = str(why).lower()
    return any(words in said for words in ("bad allocation", "bad_alloc", "insufficient memory", "unable to allocate"))
