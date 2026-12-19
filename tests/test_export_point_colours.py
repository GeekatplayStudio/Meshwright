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


@pytest.mark.parametrize("kind", ["obj", "obj_colours"])
def test_an_obj_keeps_the_colours_it_came_with(coloured, tmp_path, kind):
    """A coloured OBJ from Tripo, opened, repaired and saved as OBJ, used to come out grey."""
    service, path = coloured
    service.load(path)
    before = service.current.rgb.copy()
    out = tmp_path / "saved.obj"
    saved = service.export_model(str(out), kind)["result"]
    assert saved["is_watertight"] and saved["face_count"] == len(before)
    assert [f.name for f in tmp_path.iterdir() if f.name.startswith("saved")] == ["saved.obj"]
    again = service.load(str(out))
    assert again["analysis"]["stats"]["is_watertight"]
    assert np.array_equal(service.current.rgb, before), "two flat colours keep their edge"


def test_an_obj_of_many_shades_stays_one_closed_surface(tmp_path):
    ball = trimesh.creation.icosphere(subdivisions=4, radius=10)
    shade = np.clip(ball.vertices / 20 + 0.5, 0, 1)
    ball.visual.vertex_colors = np.column_stack([shade * 255, np.full(len(shade), 255)]).astype(np.uint8)
    ball.export(str(tmp_path / "in.ply"))
    service = MeshService(autosave=False)
    try:
        service.load(str(tmp_path / "in.ply"))
        service.export_model(str(tmp_path / "out.obj"), "obj")
        lines = (tmp_path / "out.obj").read_text().splitlines()
        assert sum(line.startswith("v ") for line in lines) == len(ball.vertices), "points shared, not torn apart"
        before, at = service.current.rgb.astype(int), service.current.mesh.triangles_center
        service.load(str(tmp_path / "out.obj"))
        assert np.abs(service.current.mesh.triangles_center - at - [0, 0, 10]).max() < 1e-3
        assert np.abs(service.current.rgb.astype(int) - before).mean() < 6
    finally:
        service.close()


def _textured_box(tmp_path, scale=1.0):
    """A box of 12 triangles with one picture, half red and half blue, on every side."""
    from PIL import Image
    picture = np.zeros((64, 64, 3), np.uint8)
    picture[:, :32] = [220, 30, 30]
    picture[:, 32:] = [30, 60, 220]
    box = trimesh.creation.box((20 * scale,) * 3)
    box.unmerge_vertices()
    normal = np.abs(np.repeat(box.face_normals, 3, axis=0)).argmax(axis=1)
    p = box.vertices / (20 * scale) + 0.5
    uv = np.where((normal == 0)[:, None], p[:, [1, 2]], np.where((normal == 1)[:, None], p[:, [0, 2]], p[:, [0, 1]]))
    box.visual = trimesh.visual.TextureVisuals(uv=uv, image=Image.fromarray(picture))
    path = str(tmp_path / "box.glb")
    box.export(path)
    return path


def test_a_texture_goes_into_the_points_and_large_triangles_are_split_for_it(tmp_path):
    service = MeshService(autosave=False)
    try:
        service.load(_textured_box(tmp_path))
        faces = len(service.current.mesh.faces)
        saved = service.export_model(str(tmp_path / "out.obj"), "obj_colours")["result"]
        assert saved["is_watertight"] and saved["face_count"] > 1000 and len(service.current.mesh.faces) == faces
        assert not (tmp_path / "out.mtl").exists()
        rows = np.array([line.split()[1:] for line in (tmp_path / "out.obj").read_text().splitlines()
                         if line.startswith("v ")], dtype=float)
        red, blue = (np.abs(rows[:, 3:] * 255 - c).max(axis=1) < 3 for c in ([220, 30, 30], [30, 60, 220]))
        assert (red | blue).mean() > 0.97 and 0.3 < red.mean() < 0.7
        assert service.load(str(tmp_path / "out.obj"))["analysis"]["stats"]["is_watertight"]
    finally:
        service.close()


def test_a_model_in_metres_keeps_its_shape_in_the_file(tmp_path):
    from engine import colour_export
    ball = trimesh.creation.icosphere(subdivisions=3, radius=0.002)
    colour_export.write_obj_points(ball, np.full((len(ball.vertices), 3), 90, np.uint8), str(tmp_path / "s.obj"))
    back = trimesh.load(str(tmp_path / "s.obj"), process=False, force="mesh")
    assert np.abs(back.vertices - ball.vertices).max() < 1e-8


def test_painted_and_colourless_models(coloured, tmp_path):
    from engine.service import ServiceError
    service, path = coloured
    service.load(path)
    service.reduce_colours(2)
    assert service.export_model(str(tmp_path / "p.obj"), "obj_colours")["result"]["filaments"] == 2
    service.load_demo()
    with pytest.raises(ServiceError, match="no colours to put in the file.*Choose OBJ"):
        service.export_model(str(tmp_path / "n.obj"), "obj_colours")
    assert not (tmp_path / "n.obj").exists()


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
