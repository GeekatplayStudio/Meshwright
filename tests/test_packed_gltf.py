"""
GLB files whose geometry is packed, as Tripo's website saves them.

Such a file used to be called damaged. The tests make packed files here, in the plainest way the
format allows, and check that they open as the same model as the ordinary file. Two lists made by
the format's own program (meshoptimizer 1.2, MIT) check the ways to pack that these files don't use.
"""
import base64
import io
import json
import struct
import time

import numpy as np
import pytest
from PIL import Image

from engine import packed_gltf, scene_parts
from engine.model_loader import UnreadableModel, load_model

MESHOPT, SMALL = packed_gltf.MESHOPT, packed_gltf.SMALL_NUMBERS

# 270 points of four bytes: one full block and a part of the next, with every way to store a group.
REFERENCE_POINTS = base64.b64decode(
    "oBARERGAAAAAgAAAAIAAAACAAAAAgAAAAIAAAACAAAAApaqq/wAAiCKKiqquBCJCJCRCQkRERERERERkZEZGZGZkZmZmZoZmhmhohoaIiIiI"
    "iIiIqKiKiqiqqKqqqqrKqsqsrMrKzMzMzMzMzOzszs7s7uzu7u7u/u7+7+/+EBAQEBAQDhAQEBAQEBAQEBAQEBAQEhASEBASEBISEBISEhAS"
    "EhISEhISEhQSEhIUEhIUEhQUEhQSFBQUFBQUFBQUFBQU/////wBKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpK"
    "SkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpK"
    "SkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpK"
    "SkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpKSkpVVVVVMgg8gnBzdg8gg8h5fH+CIPIIPIWIi46CDyCD"
    "kZSXyCDyCJqdoDyCDyCjpqmsg8gg8q+ytbgIPIIPu77BxCCDyCDHyvIIPILN0NPWDyCDyNnc3+Ig8gg85ejr7oIPIIPx9PfIIPII+v3/PIIP"
    "IPz59vODyCDy8O3q5wGAAAAAAxQUFhQWFBQWFBYWFBYWAAADSkpKSkpKSkpKSkpKSkoAAAEIPIIA5OEAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAyA==")

# Triangles that use every kind of code.
REFERENCE_TRIANGLES = base64.b64decode(
    "4f4eEA4QDhAOzh4WDhUOFA7/Hg8cMP4QP/8dHf4PCp+sAcAMAwDatwj/z8IIxwHITAAAdodWZ3iphmWJaJgBaQAA")


# --------------------------------------------------------------------------- the plainest way to pack
def zigzag(n: int) -> int:
    return n << 1 if n >= 0 else (-n << 1) - 1


def varint(n: int) -> bytes:
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    return bytes(out) + bytes([n])


def pack_points(points: np.ndarray) -> bytes:
    """Every difference as a whole byte."""
    raw = np.ascontiguousarray(points)
    raw = raw.view(np.uint8).reshape(len(raw), -1)
    count, stride = raw.shape
    per_block = min(8192 // stride // 16 * 16, 256)
    steps = np.diff(np.vstack([np.zeros((1, stride), np.uint8), raw]), axis=0).astype(np.int8).astype(int)
    steps = np.where(steps >= 0, steps * 2, -steps * 2 - 1).astype(np.uint8)
    out = [b"\xa0"]
    for start in range(0, count, per_block):
        block = steps[start:start + per_block]
        groups = (len(block) + 15) // 16
        padded = np.vstack([block, np.zeros((groups * 16 - len(block), stride), np.uint8)])
        for column in padded.T:
            out += [b"\xff" * ((groups + 3) // 4), column.tobytes()]
    return b"".join(out) + bytes(max(stride, 32))


def pack_triangles(faces: np.ndarray) -> bytes:
    """Every corner written out."""
    last, more = 0, bytearray()
    for face in faces.tolist():
        more.append(0xFF)
        for corner in face:
            more += varint(zigzag(corner - last))
            last = corner
    return b"\xe1" + b"\xff" * len(faces) + bytes(more) + bytes(16)


def pack_corners(corners: np.ndarray) -> bytes:
    last, out = 0, bytearray(b"\xd1")
    for corner in corners.tolist():
        out += varint(zigzag(corner - last) << 1)
        last = corner
    return bytes(out) + bytes(4)


def exponential(values: np.ndarray) -> np.ndarray:
    """Numbers as a whole number of up to 24 bits times a power of two."""
    fraction, power = np.frexp(values.astype(np.float64))
    return (np.rint(np.ldexp(fraction, 23)).astype(np.int64) & 0xFFFFFF | (power - 23 & 0xFF) << 24).astype("<u4")


def octahedral(normals: np.ndarray) -> np.ndarray:
    x, y, z = normals.T / np.abs(normals).sum(axis=1)
    under = z < 0
    x, y = (np.where(under, (1 - np.abs(b)) * np.where(a < 0, -1, 1), a) for a, b in ((x, y), (y, x)))
    return np.rint(np.stack([x, y, np.ones_like(x), np.zeros_like(x)], axis=1) * 127).astype(np.int8)


# --------------------------------------------------------------------------- one model, written three ways
class Model:
    """A bent sheet with a picture on it."""

    def __init__(self, n: int = 24):
        u, v = (a.reshape(-1) for a in np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n)))
        self.uv = np.stack([u, v], axis=1).astype("<f4")
        self.points = np.stack([u - 0.5, np.sin(u * 3) * 0.2, v * 2], axis=1).astype("<f4")
        slope = np.stack([-np.cos(u * 3) * 0.6, np.ones_like(u), np.zeros_like(u)], axis=1)
        self.normals = slope / np.linalg.norm(slope, axis=1, keepdims=True)
        i = np.arange(n * n).reshape(n, n)[:-1, :-1].reshape(-1)
        self.faces = np.concatenate([np.stack([i, i + n, i + 1], axis=1), np.stack([i + 1, i + n, i + n + 1], axis=1)])
        picture = io.BytesIO()
        Image.fromarray(np.arange(8 * 8 * 3, dtype=np.uint8).reshape(8, 8, 3)).save(picture, "PNG")
        self.picture = picture.getvalue()

    def file(self, lists: list, extensions: list, node: dict | None = None) -> tuple[dict, bytes]:
        """`lists` are positions, normals, places on the picture and corners: (accessor, packing or None, bytes, size unpacked)."""
        views, accessors, data, spare = [{"buffer": 0, "byteOffset": 0, "byteLength": len(self.picture)}], [], bytearray(self.picture), 0
        for accessor, packing, content, unpacked in lists:
            data += b"\0" * (-len(data) % 4)
            here = {"buffer": 0, "byteOffset": len(data), "byteLength": len(content)}
            data += content
            if packing:
                here = {"buffer": 1, "byteOffset": spare, "byteLength": unpacked, "extensions": {MESHOPT: {**here, **packing}}}
                if packing["mode"] == "ATTRIBUTES":
                    here["byteStride"] = packing["byteStride"]      # as Tripo and gltfpack write it
                spare += unpacked
            accessors.append({"bufferView": len(views), **accessor})
            views.append(here)
        doc = {
            "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": "Sheet", "mesh": 0, **(node or {})}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 0}]}],
            "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}], "textures": [{"source": 0}],
            "images": [{"bufferView": 0, "mimeType": "image/png"}], "accessors": accessors, "bufferViews": views,
            "buffers": [{"byteLength": len(data)}],
        }
        if extensions:
            doc |= {"extensionsUsed": extensions, "extensionsRequired": extensions}
        if spare:
            doc["buffers"].append({"byteLength": spare, "extensions": {MESHOPT: {"fallback": True}}})
        return doc, bytes(data)

    def plain(self) -> tuple[dict, bytes]:
        n, corners = len(self.points), self.faces.astype("<u4").tobytes()
        return self.file([
            ({"componentType": 5126, "count": n, "type": "VEC3"}, None, self.points.tobytes(), 0),
            ({"componentType": 5126, "count": n, "type": "VEC3"}, None, self.normals.astype("<f4").tobytes(), 0),
            ({"componentType": 5126, "count": n, "type": "VEC2"}, None, self.uv.tobytes(), 0),
            ({"componentType": 5125, "count": self.faces.size, "type": "SCALAR"}, None, corners, 0)], [])

    def like_tripo(self) -> tuple[dict, bytes]:
        n = len(self.points)
        small = np.hstack([np.rint(self.normals * 127), np.zeros((n, 1))]).astype(np.int8)

        def points(stride, **more):
            return {"byteStride": stride, "count": n, "mode": "ATTRIBUTES", **more}
        return self.file([
            ({"componentType": 5126, "count": n, "type": "VEC3"}, points(12, filter="EXPONENTIAL"), pack_points(exponential(self.points)), n * 12),
            ({"componentType": 5120, "count": n, "type": "VEC3", "normalized": True}, points(4), pack_points(small), n * 4),
            ({"componentType": 5126, "count": n, "type": "VEC2"}, points(8, filter="EXPONENTIAL"), pack_points(exponential(self.uv)), n * 8),
            ({"componentType": 5123, "count": self.faces.size, "type": "SCALAR"},
             {"byteStride": 2, "count": self.faces.size, "mode": "TRIANGLES"}, pack_triangles(self.faces), self.faces.size * 2)], [MESHOPT, SMALL])

    def like_gltfpack(self) -> tuple[dict, bytes]:
        """Places as parts of 65,535, and the object made as large again as it was."""
        n, low, size = len(self.points), self.points.min(axis=0), 2.0
        places = np.hstack([np.rint((self.points - low) / size * 65535), np.zeros((n, 1))]).astype("<u2")

        def points(stride, **more):
            return {"byteStride": stride, "count": n, "mode": "ATTRIBUTES", **more}
        return self.file([
            ({"componentType": 5123, "count": n, "type": "VEC3", "normalized": True}, points(8), pack_points(places), n * 8),
            ({"componentType": 5120, "count": n, "type": "VEC3", "normalized": True}, points(4, filter="OCTAHEDRAL"), pack_points(octahedral(self.normals)), n * 4),
            ({"componentType": 5123, "count": n, "type": "VEC2", "normalized": True}, points(4), pack_points(np.rint(self.uv * 65535).astype("<u2")), n * 4),
            ({"componentType": 5125, "count": self.faces.size, "type": "SCALAR"},
             {"byteStride": 4, "count": self.faces.size, "mode": "INDICES"}, pack_corners(self.faces.reshape(-1)), self.faces.size * 4)],
            [MESHOPT, SMALL], {"scale": [size] * 3, "translation": low.tolist()})


def save_glb(path, doc: dict, data: bytes) -> str:
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    data += b"\0" * (-len(data) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(data)) + struct.pack("<I4s", len(text), b"JSON") + text
                     + struct.pack("<I4s", len(data), b"BIN\0") + data)
    return str(path)


def save_gltf(path, doc: dict, data: bytes) -> str:
    """The same as a .gltf with its data in a file beside it."""
    (path.parent / "sheet.bin").write_bytes(data)
    doc["buffers"][0]["uri"] = "sheet.bin"
    path.write_text(json.dumps(doc))
    return str(path)


@pytest.fixture(scope="module")
def model():
    return Model()


def same_model(found, wanted, within: float):
    """The same triangles in the same order, with the same places on the picture."""
    assert len(found.faces) == len(wanted.faces)
    np.testing.assert_allclose(found.triangles, wanted.triangles, atol=within)


# --------------------------------------------------------------------------- they open
@pytest.mark.parametrize("way, save, name", [("like_tripo", save_glb, "a.glb"), ("like_gltfpack", save_glb, "b.glb"), ("like_gltfpack", save_gltf, "c.gltf")])
def test_a_packed_file_opens_as_the_same_model(model, tmp_path, way, save, name):
    wanted, _ = load_model(save_glb(tmp_path / "plain.glb", *model.plain()))
    said = []
    found, stats = load_model(save(tmp_path / name, *getattr(model, way)()), log=lambda text, *_: said.append(text))
    same_model(found, wanted, 1e-4)
    assert stats["face_count"] == len(model.faces)
    assert "Unpacking the compressed geometry" in said


@pytest.mark.parametrize("way", ["like_tripo", "like_gltfpack"])
def test_the_picture_and_its_places_and_the_directions_come_along(model, tmp_path, way):
    opened = packed_gltf.load(save_glb(tmp_path / "a.glb", *getattr(model, way)()), process=False)
    (part,) = opened.geometry.values()
    # trimesh counts the places on a picture from the bottom, glTF from the top
    np.testing.assert_allclose(part.visual.uv, np.stack([model.uv[:, 0], 1 - model.uv[:, 1]], axis=1), atol=1e-4)
    assert part.visual.material.baseColorTexture.size == (8, 8)
    np.testing.assert_allclose(part.vertex_normals, model.normals, atol=0.02)


def test_one_object_of_a_packed_file_can_be_opened_alone(model, tmp_path):
    doc, data = model.like_tripo()
    doc["nodes"].append({"name": "Second", "mesh": 0, "translation": [5, 0, 0]})
    doc["scenes"][0]["nodes"] = [0, 1]
    path = save_glb(tmp_path / "two.glb", doc, data)
    assert [part["name"] for part in scene_parts.list_parts(path)["parts"]] == ["Sheet", "Second"]
    second = scene_parts.assemble(path, ["Second"])
    assert len(second.faces) == len(model.faces)
    np.testing.assert_allclose(second.bounds[:, 0], [4.5, 5.5], atol=1e-4)


def test_a_list_packed_two_points_at_a_time_keeps_its_own_spacing(model, tmp_path):
    """How the bytes were grouped to pack them says nothing about where the next point begins."""
    doc, data = model.like_tripo()
    n = len(model.points)
    assert n % 2 == 0
    two = pack_points(exponential(model.points).reshape(n // 2, 6))
    view = doc["bufferViews"][1]
    del view["byteStride"]                                          # so a point begins where the last one ends
    view["extensions"][MESHOPT] |= {"byteOffset": len(data), "byteLength": len(two), "count": n // 2, "byteStride": 24}
    wanted, _ = load_model(save_glb(tmp_path / "plain.glb", *model.plain()))
    found, _ = load_model(save_glb(tmp_path / "two.glb", doc, data + two))
    same_model(found, wanted, 1e-4)


def test_an_ordinary_file_is_left_to_the_usual_reader(model, tmp_path):
    assert packed_gltf.as_plain_glb(save_glb(tmp_path / "plain.glb", *model.plain())) is None


# --------------------------------------------------------------------------- against the format's own program
def test_points_that_use_every_way_to_store_a_group():
    i = np.arange(270)
    wanted = np.stack([i >> 5, i * i // 50, i * 37, np.where(i % 9 == 0, 200, i // 3)], axis=1).astype(np.uint8)
    found = packed_gltf._attributes(np.frombuffer(REFERENCE_POINTS, np.uint8), 270, 4)
    np.testing.assert_array_equal(found, wanted)


def test_triangles_that_use_every_kind_of_code():
    grid = [t for i in range(8) for o in [i // 4 * 5 + i % 4] for t in ([o, o + 1, o + 5], [o + 5, o + 1, o + 6])]
    wanted = grid + [[100, 3, 900], [900, 3, 901], [900, 901, 899], [899, 901, 3], [5, 899, 901], [0, 1, 2], [2, 1, 3],
                     [70_000, 2, 1], [200, 100, 5000], [5000, 100, 4999], [4999, 100, 4998], [0, 1, 2]]
    found = np.array(packed_gltf._triangles(REFERENCE_TRIANGLES, 3 * len(wanted))).reshape(-1, 3).tolist()

    def turned(t):                     # a triangle may begin at another of its corners
        first = t.index(min(t))
        return t[first:] + t[:first]
    assert [turned(t) for t in found] == [turned(t) for t in wanted]


def test_directions_and_turns_come_back_from_their_short_forms():
    values = np.random.default_rng(1).normal(size=(500, 4))
    normals = values[:, :3] / np.linalg.norm(values[:, :3], axis=1, keepdims=True)
    found = packed_gltf._filtered(octahedral(normals).view(np.uint8), "OCTAHEDRAL").view(np.int8)[:, :3] / 127
    np.testing.assert_allclose(found, normals, atol=0.02)

    turns = values / np.linalg.norm(values, axis=1, keepdims=True)
    largest = np.abs(turns).argmax(axis=1)
    turns *= np.sign(turns[np.arange(500), largest])[:, None]
    rest = np.stack([turns[np.arange(500), (largest + i) % 4] for i in (1, 2, 3)], axis=1)
    one = 2 ** 11 - 1
    short = np.hstack([np.rint(rest * np.sqrt(2) * one), (one & ~3 | largest)[:, None]]).astype("<i2")
    found = packed_gltf._filtered(short.view(np.uint8), "QUATERNION").view("<i2") / 32767
    np.testing.assert_allclose(found, turns, atol=0.002)


# --------------------------------------------------------------------------- damaged files
def test_a_file_whose_lists_do_not_hold_what_it_says_is_refused(model, tmp_path):
    def change(name, value):
        doc, data = model.like_tripo()
        for view in doc["bufferViews"][1:]:
            view["extensions"][MESHOPT][name] = value
        return doc, data

    begun = time.perf_counter()
    for i, (doc, data) in enumerate([change("count", 577), change("count", 2 ** 40), change("byteStride", 6), change("byteLength", 40), change("byteOffset", 10 ** 9),
                                     change("buffer", 7), change("filter", "SOMETHING"), change("mode", "SOMETHING"), change("count", -3)]):
        path = save_glb(tmp_path / f"{i}.glb", doc, data)
        with pytest.raises(packed_gltf.Damaged):
            packed_gltf.as_plain_glb(path)
        with pytest.raises(UnreadableModel):
            load_model(path)
    assert time.perf_counter() - begun < 20, "a length nobody checked was believed"


def test_broken_bytes_never_do_more_than_fail(model, tmp_path):
    doc, data = model.like_tripo()
    chance = np.random.default_rng(2)
    for _ in range(60):
        broken = bytearray(data)
        for at in chance.integers(len(model.picture), len(data), 4):
            broken[at] = chance.integers(256)
        try:
            packed_gltf.as_plain_glb(save_glb(tmp_path / "broken.glb", doc, bytes(broken)))
        except packed_gltf.Damaged:
            pass
