"""A model coloured on its points, with no texture, keeps its colours in the files that can hold them."""
import numpy as np
import pytest
import trimesh

from engine.service import MeshService


@pytest.fixture
def coloured(tmp_path):
    ball = trimesh.creation.icosphere(subdivisions=2, radius=10)
    ball.visual.vertex_colors = np.where(ball.vertices[:, 2:] > 0, [[220, 30, 30, 255]], [[30, 60, 220, 255]]).astype(np.uint8)
    path = str(tmp_path / "ball.glb")
    ball.export(path)
    service = MeshService(autosave=False)
    yield service, path
    service.close()


@pytest.mark.parametrize("kind", ["glb", "gltf", "ply"])
def test_the_colours_come_back_exactly(coloured, tmp_path, kind):
    service, path = coloured
    assert service.load(path)["colours"]["available"]
    before = service.current.rgb.copy()
    saved = service.export_model(str(tmp_path / f"saved.{kind}"), kind)["result"]
    assert saved["is_watertight"] and saved["face_count"] == len(before)

    again = service.load(str(tmp_path / f"saved.{kind}"))
    assert again["analysis"]["stats"]["is_watertight"] and again["colours"]["available"]
    assert np.array_equal(service.current.rgb, before)


def test_a_model_with_no_colours_is_saved_as_before(tmp_path):
    service = MeshService(autosave=False)
    try:
        service.load_demo()
        service.export_model(str(tmp_path / "plain.glb"), "glb")
        assert trimesh.load(str(tmp_path / "plain.glb"), force="mesh").visual.kind != "vertex"
    finally:
        service.close()


@pytest.mark.parametrize("numbers", ["<f4", "<u2"])
def test_point_colours_beside_a_material_are_read(tmp_path, numbers):
    """Blender and ComfyUI name a material in a GLB whose colours are on its points."""
    import json
    import struct
    ball = trimesh.creation.icosphere(subdivisions=1, radius=10)
    red = np.where(ball.vertices[:, 2:] > 0, [[1.0, 0.0, 0.0]], [[0.0, 0.0, 1.0]])
    colours = (red * (1 if numbers == "<f4" else 65535)).astype(numbers)
    if numbers == "<u2":
        colours = np.pad(colours, ((0, 0), (0, 1)), constant_values=65535)
    parts = [ball.vertices.astype("<f4").tobytes(), ball.faces.astype("<u4").tobytes(), colours.tobytes()]
    starts = np.cumsum([0] + [len(p) for p in parts]).tolist()
    document = json.dumps({
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "COLOR_0": 2}, "indices": 1, "material": 0}]}],
        "materials": [{"pbrMetallicRoughness": {"metallicFactor": 0.0}}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(ball.vertices), "type": "VEC3",
             "min": ball.vertices.min(0).tolist(), "max": ball.vertices.max(0).tolist()},
            {"bufferView": 1, "componentType": 5125, "count": ball.faces.size, "type": "SCALAR"},
            {"bufferView": 2, "componentType": 5126 if numbers == "<f4" else 5123, "count": len(colours),
             "type": f"VEC{colours.shape[1]}", "normalized": numbers != "<f4"}],
        "bufferViews": [{"buffer": 0, "byteOffset": starts[n], "byteLength": len(p)} for n, p in enumerate(parts)],
        "buffers": [{"byteLength": starts[-1]}]}).encode()
    document += b" " * (-len(document) % 4)
    blob = b"".join(parts) + b"\0" * (-starts[-1] % 4)
    path = tmp_path / "coloured.glb"
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(document) + len(blob))
                     + struct.pack("<I4s", len(document), b"JSON") + document
                     + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
    service = MeshService(autosave=False)
    try:
        assert service.load(str(path))["colours"]["source"] == "model"
        assert {tuple(c) for c in service.current.rgb.tolist()} == {(255, 0, 0), (0, 0, 255)}
    finally:
        service.close()
