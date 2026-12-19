"""
Numbers written as text, read in time that grows with the file and no faster.

np.fromstring(text, sep=" ") makes room for 4,096 more numbers at a time and, on Windows,
copies everything read so far each time it does. Eight million numbers took 12 seconds and
the 44 million in a 380 MB OBJ never finished; and because it holds Python's lock all the
while, the window could not answer either, so the next file dropped on it did not open.
Read a block at a time, the same numbers take a few seconds and the window keeps working.

trimesh reads OBJ, text STL and some 3MF with that same call, so its readers are given this
one in its place (`teach_trimesh`). Nothing else about how they read a file changes.
"""
import importlib
import types

import numpy as np

# Characters read at once: long enough that the joins cost nothing, short enough that a
# block is done in a few hundredths of a second.
BLOCK = 1 << 20

_fromstring = np.fromstring

# The trimesh readers that call np.fromstring on a whole file.
READERS = ("trimesh.exchange.obj", "trimesh.exchange.stl", "trimesh.exchange.threemf")


def _blocks(text):
    """`text` (str or bytes) in pieces of about BLOCK, each ending where a number ends."""
    blanks = (" ", "\n", "\t", "\r") if isinstance(text, str) else (b" ", b"\n", b"\t", b"\r")
    at, size = 0, len(text)
    while at < size:
        end = at + BLOCK
        if end < size:
            # The last blank in the block, so no number is cut in two. A block without one
            # (nothing written by any program) is left whole, however long.
            last = max(text.rfind(b, at, end) for b in blanks)
            if last <= at:
                after = [i for i in (text.find(b, end) for b in blanks) if i >= 0]
                last = min(after) if after else size
            end = last
        yield text[at:end]
        at = end


def _written(block) -> int:
    """How many numbers a block should hold: its words, counted."""
    raw = np.frombuffer(block.encode("utf-8", "replace") if isinstance(block, str) else block, dtype=np.uint8)
    blank = raw <= 32
    return int(np.count_nonzero(blank[:-1] & ~blank[1:])) + int(len(raw) > 0 and not blank[0])


def parse(text, dtype=float, count=-1, sep="", **kw):
    """np.fromstring, in the same words and with the same answer, but quick on a large text."""
    if not sep or sep.strip() or count >= 0 or len(text) <= BLOCK:
        return _fromstring(text, dtype=dtype, count=count, sep=sep, **kw)
    got = []
    for block in _blocks(text):
        words = _written(block)
        if not words:
            continue
        got.append(_fromstring(block, dtype=dtype, sep=sep, **kw))
        if len(got[-1]) != words:               # not a number: np.fromstring stops there too
            break
    return np.concatenate(got) if got else np.zeros(0, dtype=dtype)


class _Numpy(types.ModuleType):
    """numpy as a trimesh reader sees it: numpy itself in everything but `fromstring`."""

    fromstring = staticmethod(parse)

    def __getattr__(self, name):
        return getattr(np, name)


def teach_trimesh() -> list:
    """Give trimesh's text readers `parse`. Returns the readers that have it; safe to call again."""
    taught = []
    for name in READERS:
        try:
            module = importlib.import_module(name)
        except ImportError:                     # another trimesh, without this reader
            continue
        if getattr(module, "np", None) is np:
            module.np = _Numpy("numpy")
        if isinstance(getattr(module, "np", None), _Numpy):
            taught.append(name)
    return taught
