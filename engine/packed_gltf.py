"""
glTF files whose geometry is packed with meshopt, as Tripo's website and gltfpack save them.

Such a file keeps every list of points and triangles compressed (EXT_meshopt_compression) and
may keep directions and texture places as small whole numbers (KHR_mesh_quantization). trimesh
knows neither, so the file is unpacked here into a plain GLB, in memory, which every reader
opens. Only the lists are touched: pictures, materials, names and places stay as they are.

The three ways to pack a list and the filters are described at
https://github.com/KhronosGroup/glTF/tree/main/extensions/2.0/Vendor/EXT_meshopt_compression
A list does not say how long it is. The file does, so a length the packed bytes cannot hold is
refused before anything of that size is made.
"""
from __future__ import annotations

import base64
import io
import json
import os
import struct
from array import array

import numpy as np
import trimesh

from engine import i18n

MESHOPT = "EXT_meshopt_compression"
SMALL_NUMBERS = "KHR_mesh_quantization"

GROUP = 16                    # differences are packed sixteen at a time
WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
WHOLE_NUMBERS = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16}


class Damaged(ValueError):
    """The packed lists are not what the file says they are."""

    def __init__(self):
        super().__init__(i18n.t("engine.packed_gltf.damaged"))


def load(path: str, log=None, **options):
    """What trimesh.load makes of a GLB or glTF file, packed or not."""
    plain = as_plain_glb(path, log)
    if plain is None:
        return trimesh.load(path, **options)
    return trimesh.load(io.BytesIO(plain), file_type="glb", resolver=trimesh.resolvers.FilePathResolver(path), **options)


def as_plain_glb(path: str, log=None) -> bytes | None:
    """The file as a GLB without packing, or None when it is an ordinary file already."""
    doc, inside = _open(path)
    if not {MESHOPT, SMALL_NUMBERS} & set(doc.get("extensionsUsed") or []):
        return None
    if log:
        log(i18n.t("engine.packed_gltf.unpacking"))
    try:
        return _write(*_unpack(doc, _Buffers(path, doc, inside)))
    except (IndexError, KeyError, TypeError, OverflowError) as trouble:
        raise Damaged() from trouble


def _open(path: str) -> tuple[dict, bytes]:
    """What the file describes, and the bytes a GLB carries behind that."""
    with open(path, "rb") as handle:
        if os.path.splitext(path)[1].lower() == ".gltf":
            return json.loads(handle.read()), b""
        header = handle.read(20)
        if len(header) < 20 or header[:4] != b"glTF":
            raise ValueError(i18n.t("engine.quicklook.not_glb"))
        doc = json.loads(handle.read(struct.unpack("<I", header[12:16])[0]))
        if not {MESHOPT, SMALL_NUMBERS} & set(doc.get("extensionsUsed") or []):
            return doc, b""                            # the rest is not needed: it can be large
        chunk = handle.read(8)
        return doc, handle.read(struct.unpack("<I", chunk[:4])[0]) if len(chunk) == 8 else b""


class _Buffers:
    """The file's buffers, read when they are first asked for."""

    def __init__(self, path: str, doc: dict, inside: bytes):
        self.path, self.declared, self.inside = path, doc.get("buffers") or [], inside
        self.read: dict[int, bytes] = {}

    def part(self, index: int, at: int, size: int) -> np.ndarray:
        if index not in self.read:
            self.read[index] = self._bytes(self.declared[index].get("uri"))
        data = self.read[index]
        if min(index, at, size) < 0 or at + size > len(data):
            raise Damaged()
        return np.frombuffer(data, np.uint8, size, at)

    def _bytes(self, uri: str | None) -> bytes:
        if uri is None:
            return self.inside
        if uri.startswith("data:"):
            return base64.b64decode(uri.partition(",")[2])
        return trimesh.resolvers.FilePathResolver(self.path).get(uri)


def _unpack(doc: dict, buffers: _Buffers) -> tuple[dict, list]:
    """The description of the plain file, and what each of its lists holds."""
    views, contents = [], []
    for view in doc.get("bufferViews") or []:
        packed = (view.get("extensions") or {}).get(MESHOPT)
        plain = {k: v for k, v in view.items() if k in ("name", "target", "byteStride")}
        if packed:
            content = _read_list(packed, buffers)
            if packed["mode"] == "ATTRIBUTES":
                plain["byteStride"] = packed["byteStride"]
        else:
            content = buffers.part(view["buffer"], view.get("byteOffset", 0), view["byteLength"])
        views.append(plain)
        contents.append(content.reshape(-1))

    doc = {**doc, "bufferViews": views, "accessors": [dict(a) for a in doc.get("accessors") or []]}
    placed = {index for mesh in doc.get("meshes") or [] for prim in mesh.get("primitives") or []
              for name, index in (prim.get("attributes") or {}).items()
              if name in ("POSITION", "NORMAL", "TANGENT") or name.startswith("TEXCOORD_")}
    for index in sorted(placed):
        accessor = doc["accessors"][index]
        if accessor.get("componentType") in WHOLE_NUMBERS and "bufferView" in accessor and "sparse" not in accessor:
            contents.append(_as_floats(accessor, views, contents))
            views.append({})
            for gone in ("byteOffset", "normalized", "min", "max"):
                accessor.pop(gone, None)
            accessor.update(bufferView=len(views) - 1, componentType=5126)

    for key in ("extensionsUsed", "extensionsRequired"):
        left = [name for name in doc.get(key) or [] if name not in (MESHOPT, SMALL_NUMBERS)]
        doc.pop(key, None)
        if left:
            doc[key] = left
    return doc, contents


def _as_floats(accessor: dict, views: list, contents: list) -> np.ndarray:
    """A list of small whole numbers as the numbers they stand for."""
    kind = np.dtype(WHOLE_NUMBERS[accessor["componentType"]])
    data, view = contents[accessor["bufferView"]], views[accessor["bufferView"]]
    count, width = accessor["count"], WIDTHS[accessor["type"]]
    stride, at = view.get("byteStride") or kind.itemsize * width, accessor.get("byteOffset", 0)
    if min(count, stride, at) < 0 or (count and at + stride * (count - 1) + kind.itemsize * width > len(data)):
        raise Damaged()
    values = np.ndarray((count, width), kind.newbyteorder("<"), data, at, (stride, kind.itemsize)).astype(np.float32)
    if accessor.get("normalized"):
        values = np.maximum(values / np.iinfo(kind).max, -1.0)
    return np.frombuffer(values.astype("<f4").tobytes(), np.uint8)


def _write(doc: dict, contents: list) -> bytes:
    """A GLB with these lists one after the other in its only buffer."""
    chunks, at = [], 0
    for view, content in zip(doc["bufferViews"], contents, strict=True):
        view.update(buffer=0, byteOffset=at, byteLength=len(content))
        room = -len(content) % 4
        chunks += [content.tobytes(), b"\0" * room]
        at += len(content) + room
    doc["buffers"] = [{"byteLength": at}]
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    head = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(text) + 8 + at)
    return b"".join([head, struct.pack("<I4s", len(text), b"JSON"), text, struct.pack("<I4s", at, b"BIN\0"), *chunks])


# --------------------------------------------------------------------------- one packed list
def _read_list(packed: dict, buffers: _Buffers) -> np.ndarray:
    data = buffers.part(packed["buffer"], packed.get("byteOffset", 0), packed["byteLength"])
    mode, name, count, stride = packed["mode"], packed.get("filter", "NONE"), packed["count"], packed["byteStride"]
    if not (isinstance(count, int) and isinstance(stride, int) and count >= 0):
        raise Damaged()
    if mode == "ATTRIBUTES" and 4 <= stride <= 256 and stride % 4 == 0:
        return _filtered(_attributes(data, count, stride), name)
    if mode in ("TRIANGLES", "INDICES") and stride in (2, 4) and name == "NONE":
        read = _triangles if mode == "TRIANGLES" else _indices
        numbers = np.frombuffer(read(data.tobytes(), count), np.uint32)
        if stride == 2 and numbers.max(initial=0) > 0xFFFF:
            raise Damaged()
        return np.frombuffer(numbers.astype(f"<u{stride}").tobytes(), np.uint8)
    raise Damaged()


def _attributes(data: np.ndarray, count: int, stride: int) -> np.ndarray:
    """
    Points, directions and the like: (count, stride) bytes.

    They come in blocks. In a block each byte of a point has a stream of its own, of
    differences to the same byte of the point before, in groups of sixteen. Two bits for each
    group say how it is stored: not at all (all the same), in two or four bits a difference,
    where the highest number means that a whole byte follows after the group, or in bytes.
    How long a group is depends on what is in it, so finding the groups is a walk, but
    reading them is not.
    """
    tail = max(stride, 32)
    end = len(data) - tail
    if end < 1 or data[0] != 0xA0:
        raise Damaged()
    per_block = min(8192 // stride // GROUP * GROUP, 256)
    blocks, rest = divmod(count, per_block)
    marks = [((elements + GROUP - 1) // GROUP + 3) // 4 for elements in (per_block, rest)]
    if (blocks * marks[0] + marks[1]) * stride > end - 1:
        raise Damaged()

    # How long a group would be if it began here, for every place and every way.
    byte = np.arange(256)
    full = [sum((byte >> s & 3) == 3 for s in (0, 2, 4, 6)), (byte >> 4 == 15).astype(int) + (byte & 15 == 15)]
    sizes = [bytes(len(data))]
    for width, escapes in zip((4, 8), full, strict=True):
        before = np.concatenate([[0], np.cumsum(escapes[data])])
        size = np.zeros(len(data), np.uint8)
        size[:end] = width + before[width:end + width] - before[:end]
        sizes.append(size.tobytes())
    sizes.append(bytes([GROUP]) * len(data))

    raw, at = data.tobytes(), 1
    starts, ways = array("q"), bytearray()
    for block in range(blocks + (rest > 0)):
        groups = ((per_block if block < blocks else rest) + GROUP - 1) // GROUP
        for _ in range(stride):
            here = at + (groups + 3) // 4
            for g in range(groups):
                way = raw[at + (g >> 2)] >> ((g & 3) << 1) & 3
                starts.append(here)
                ways.append(way)
                here += sizes[way][here]
            at = here
    if at != end:
        raise Damaged()

    differences = _groups(data, np.frombuffer(starts, np.int64), np.frombuffer(ways, np.uint8))
    # From block by block to one row for each byte of a point.
    whole = blocks * stride * (per_block // GROUP)
    rows = np.concatenate([
        differences[:whole].reshape(blocks, stride, per_block).transpose(1, 0, 2).reshape(stride, -1),
        differences[whole:].reshape(stride, -1)], axis=1)[:, :count]
    signed = (rows >> 1) ^ (0 - (rows & 1)).astype(np.uint8)
    first = data[len(data) - stride:, None]
    return (np.cumsum(signed, axis=1, dtype=np.uint8) + first).T.copy()


def _groups(data: np.ndarray, starts: np.ndarray, ways: np.ndarray) -> np.ndarray:
    out = np.zeros((len(starts), GROUP), np.uint8)
    data = np.concatenate([data, np.zeros(GROUP, np.uint8)])
    for way, bits in ((1, 2), (2, 4)):
        chosen = np.flatnonzero(ways == way)
        at, width = starts[chosen], GROUP * bits // 8
        packed = np.lib.stride_tricks.sliding_window_view(data, width)[at]
        shifts = np.arange(8 - bits, -1, -bits, dtype=np.uint8)            # the highest bits come first
        values = (packed[:, :, None] >> shifts & (1 << bits) - 1).reshape(-1, GROUP).astype(np.uint8)
        escaped = values == (1 << bits) - 1
        follows = at[:, None] + width - 1 + np.cumsum(escaped, axis=1)
        values[escaped] = data[follows[escaped]]
        out[chosen] = values
    chosen = np.flatnonzero(ways == 3)
    out[chosen] = np.lib.stride_tricks.sliding_window_view(data, GROUP)[starts[chosen]]
    return out


def _number(data: bytes, at: int) -> tuple[int, int]:
    """A difference of up to 32 bits, seven to a byte, and where the next thing begins."""
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value & 0xFFFFFFFF, at
        shift += 7
        if shift > 28:
            raise Damaged()


def _triangles(data: bytes, count: int) -> array:
    """
    Triangles, a byte for each: which of the last edges it goes on from, and its third corner.

    That corner is the next one nobody used yet, one of the last sixteen, or written out as a
    difference in the bytes after the triangles. What the byte cannot say is in those bytes
    too, or in a table of sixteen common cases at the end.
    """
    end = len(data) - 16
    at = 1 + count // 3
    if count % 3 or at > end or data[0] != 0xE1:
        raise Damaged()
    table = data[end:]
    out = array("I", bytes(4 * count))
    edges, corners = [(0, 0)] * 16, [0] * 16
    e = v = fresh = last = 0                          # the places after the newest edge and corner
    write = 0
    for code in data[1:at]:
        how, low = code >> 4, code & 15
        if how < 15:
            a, b = edges[(e - 1 - how) & 15]
            if 0 < low < 13:
                c = corners[(v - 1 - low) & 15]
            else:
                if low == 0:
                    c = fresh
                    fresh += 1
                elif low == 15:
                    step, at = _number(data, at)
                    c = last = (last + ((step >> 1) ^ -(step & 1))) & 0xFFFFFFFF
                else:
                    c = last = (last + (1 if low == 14 else -1)) & 0xFFFFFFFF
                corners[v & 15] = c
                v += 1
            edges[e & 15] = (c, b)
            edges[(e + 1) & 15] = (a, c)
            e += 2
        else:
            written = low >= 14
            if written:
                more = data[at]
                at += 1
                if more == 0:
                    fresh = 0
            else:
                more = table[low]
            if low == 15:
                step, at = _number(data, at)
                a = last = (last + ((step >> 1) ^ -(step & 1))) & 0xFFFFFFFF
            else:
                a = fresh
                fresh += 1
            new = [a]
            pair = []
            for how in (more >> 4, more & 15):
                if how == 0:
                    c = fresh
                    fresh += 1
                    new.append(c)
                elif how == 15 and written:
                    step, at = _number(data, at)
                    c = last = (last + ((step >> 1) ^ -(step & 1))) & 0xFFFFFFFF
                    new.append(c)
                else:
                    c = corners[(v - how) & 15]
                pair.append(c)
            b, c = pair
            for edge in ((b, a), (c, b), (a, c)):
                edges[e & 15] = edge
                e += 1
            for corner in new:
                corners[v & 15] = corner
                v += 1
        out[write] = a
        out[write + 1] = b
        out[write + 2] = c
        write += 3
    if at != end:
        raise Damaged()
    return out


def _indices(data: bytes, count: int) -> array:
    """Corners one by one, each a difference to one of two that came before."""
    end = len(data) - 4
    if count > end - 1 or data[0] != 0xD1:
        raise Damaged()
    out, last, at = array("I", bytes(4 * count)), [0, 0], 1
    for i in range(count):
        value, at = _number(data, at)
        step = value >> 1
        base = last[value & 1] = (last[value & 1] + ((step >> 1) ^ -(step & 1))) & 0xFFFFFFFF
        out[i] = base
    if at != end:
        raise Damaged()
    return out


# --------------------------------------------------------------------------- what was done to the numbers before
def _filtered(raw: np.ndarray, name: str) -> np.ndarray:
    stride = raw.shape[1]
    if name == "NONE":
        return raw
    if name == "EXPONENTIAL":
        packed = raw.view("<i4")
        with np.errstate(over="ignore"):
            values = np.ldexp(((packed << 8) >> 8).astype(np.float64), packed >> 24).astype("<f4")
        if not np.isfinite(values).all():
            raise Damaged()
        return values.view(np.uint8)
    if name == "OCTAHEDRAL" and stride in (4, 8):
        values = raw.view(f"<i{stride // 4}").copy()
        x, y, one = values[:, :3].T.astype(np.float64)
        z = one - np.abs(x) - np.abs(y)
        fold = np.minimum(z, 0.0)
        out = np.stack([x + np.where(x < 0, -fold, fold), y + np.where(y < 0, -fold, fold), z], axis=1)
        length = np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-30)
        values[:, :3] = _rounded(out / length * np.iinfo(values.dtype).max)
        return values.view(np.uint8)
    if name == "QUATERNION" and stride == 8:
        values = raw.view("<i2")
        three = values[:, :3] * (np.sqrt(0.5) / (values[:, 3:] | 3))
        largest = np.sqrt(np.maximum(1.0 - (three ** 2).sum(axis=1), 0.0))
        out = np.empty_like(values)
        rows = np.arange(len(values))
        for i, part in enumerate([largest, *three.T]):
            out[rows, ((values[:, 3] & 3) + i) % 4] = _rounded(part * 32767.0)
        return out.view(np.uint8)
    raise Damaged()


def _rounded(values: np.ndarray) -> np.ndarray:
    return np.trunc(values + np.copysign(0.5, values))
