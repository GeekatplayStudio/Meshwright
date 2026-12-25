"""Quads found in a triangle mesh and written to OBJ; a texture baked onto a reduced model."""
import os

import numpy as np
import pytest
import trimesh
from PIL import Image

from engine import quads as Q
from engine.mesh_retopo import _triangulate_quads
from engine.service import MeshService
from engine.texture import rebake as RB
from engine.texture import unwrap_corner_uv
from engine.texture.uv_channel import _barycentric, closest_surface_point


def _grid(n=20, jitter=0.08, seed=0):
    """An n x n sheet of slightly uneven quads, and the same sheet as triangles."""
    xs, ys = np.meshgrid(np.arange(n + 1), np.arange(n + 1))
    rng = np.random.default_rng(seed)
    count = (n + 1) ** 2
    v = np.c_[xs.ravel() + rng.normal(0, jitter, count), ys.ravel() + rng.normal(0, jitter, count), np.zeros(count)]
    at = lambda x, y: y * (n + 1) + x
    quads = np.array([[at(x, y), at(x + 1, y), at(x + 1, y + 1), at(x, y + 1)] for y in range(n) for x in range(n)])
    return quads, _triangulate_quads(v, quads)


def test_the_quads_a_mesh_was_built_from_are_found_again():
    quads, mesh = _grid()
    found = Q.pair(mesh)
    assert len(found["triangles"]) == 0
    assert {tuple(sorted(q)) for q in found["quads"].tolist()} == {tuple(sorted(q)) for q in quads.tolist()}


def test_every_triangle_ends_up_in_exactly_one_face():
    mesh = trimesh.creation.icosphere(subdivisions=3)
    found = Q.pair(mesh)
    used = np.concatenate([found["quad_faces"].ravel(), found["triangles"]])
    assert np.array_equal(np.sort(used), np.arange(len(mesh.faces)))


def test_a_quad_is_wound_the_way_its_triangles_were():
    _, mesh = _grid(6)
    found = Q.pair(mesh)
    p = mesh.vertices[found["quads"]]
    normal = np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 1])
    assert np.all(np.einsum("ij,ij->i", normal, mesh.face_normals[found["quad_faces"][:, 0]]) > 0)


def test_triangles_are_not_joined_across_a_sharp_edge():
    box = trimesh.creation.box(extents=(10, 10, 10))
    found = Q.pair(box)
    assert len(found["quads"]) == 6 and len(found["triangles"]) == 0
    normals = box.face_normals[found["quad_faces"]]
    assert np.allclose(normals[:, 0], normals[:, 1])


def test_triangles_are_not_joined_across_a_texture_seam():
    _, mesh = _grid(4, jitter=0.0)
    uv = (mesh.vertices[mesh.faces][:, :, :2] / 4.0).astype(np.float32)
    whole = Q.pair(mesh, uv)
    assert len(whole["quads"]) == 16
    cut = uv.copy()
    cut[whole["quad_faces"][0, 1]] += 0.3            # one half of one quad, moved elsewhere on the sheet
    assert len(Q.pair(mesh, cut)["quads"]) < 16


def test_a_quad_obj_reads_back_as_the_same_solid(tmp_path):
    mesh = trimesh.creation.box(extents=(10, 20, 30))
    path = str(tmp_path / "box.obj")
    written = Q.write_obj(mesh, path)
    assert written == {"quads": 6, "triangles": 0, "quad_share": 1.0, "has_uv": False, "texture_written": False}
    lines = [line for line in open(path, encoding="ascii") if line.startswith("f ")]
    assert len(lines) == 6 and all(len(line.split()) == 5 for line in lines)
    back = trimesh.load(path, process=True)
    assert back.is_watertight and np.isclose(back.volume, mesh.volume)


def test_a_textured_quad_obj_carries_its_coordinates_and_its_picture(tmp_path):
    _, mesh = _grid(4, jitter=0.0)
    uv = (mesh.vertices[mesh.faces][:, :, :2] / 4.0).astype(np.float32)
    material = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.new("RGB", (8, 8), (200, 10, 10)))
    path = str(tmp_path / "sheet.obj")
    written = Q.write_obj(mesh, path, uv, material)
    assert written["quads"] == 16 and written["has_uv"] and written["texture_written"]
    text = open(path, encoding="ascii").read()
    assert "mtllib sheet.mtl" in text and text.count("\nvt ") == 25
    assert all("/" in part for line in text.splitlines() if line.startswith("f ") for part in line.split()[1:])
    assert os.path.exists(tmp_path / "sheet.png") and "map_Kd sheet.png" in open(tmp_path / "sheet.mtl").read()


def test_the_service_exports_quads_and_says_how_many(tmp_path):
    svc = MeshService(autosave=False)
    svc._commit(trimesh.creation.box(extents=(10, 10, 10)), "init", guard=False)
    res = svc.export_model(str(tmp_path / "out.obj"), "obj_quads")
    assert res["success"] and res["result"]["quads"]["quads"] == 6
    assert res["result"]["format"] == "OBJ (quads)"


# ----------------------------------------------------------------------- re-bake
def _painted_sphere():
    """A dense sphere with a layout and a texture whose colour says where on the sphere it is."""
    mesh = trimesh.creation.icosphere(subdivisions=5, radius=20.0)
    uv, _ = unwrap_corner_uv(mesh)
    size = 512
    owner = RB._face_map(uv, size)
    ys, xs = np.nonzero(owner >= 0)
    f = owner[ys, xs]
    flat = np.zeros((len(f), 3, 3))
    flat[:, :, :2] = uv[f]
    here = np.c_[xs / (size - 1.0), 1.0 - ys / (size - 1.0), np.zeros(len(f))]
    bary = _barycentric(flat, here)
    point = np.einsum("nk,nkj->nj", bary, mesh.vertices[mesh.faces][f])
    sheet = np.zeros((size, size, 3), dtype=np.uint8)
    sheet[ys, xs] = np.clip((point / 20.0 * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    return mesh, uv, Image.fromarray(sheet)


def _colour_at(mesh, uv, image, points):
    """What the texture shows at 3D points on `mesh`."""
    on, face = closest_surface_point(mesh, points)
    bary = np.clip(_barycentric(mesh.vertices[mesh.faces][face], on), 0, 1)
    at = np.einsum("nk,nkj->nj", bary, np.asarray(uv, dtype=np.float64)[face])
    pixels = np.asarray(image, dtype=np.float64)
    h, w = pixels.shape[:2]
    x = np.clip(np.round(at[:, 0] * (w - 1)).astype(int), 0, w - 1)
    y = np.clip(np.round((1 - at[:, 1]) * (h - 1)).astype(int), 0, h - 1)
    return pixels[y, x]


def test_a_baked_texture_shows_the_same_colours_in_the_same_places():
    source, source_uv, albedo = _painted_sphere()
    target = trimesh.creation.icosphere(subdivisions=2, radius=20.0)
    target_uv, _ = unwrap_corner_uv(target)
    maps, info = RB.bake(source, source_uv, {"albedo": albedo, "normal": albedo}, target, target_uv, size=512)

    # The old normal map is no longer dropped: it is baked in, with the shape, as a new one.
    assert info["channels"] == ["albedo", "normal"] and not info["dropped_normal"] and info["old_normal_baked_in"]
    assert maps["normal"].size == (512, 512) and maps["albedo"].size == (512, 512)
    points = target.triangles_center
    expected = np.clip((source.vertices[0] * 0 + points / 20.0 * 0.5 + 0.5) * 255.0, 0, 255)
    got = _colour_at(target, target_uv, maps["albedo"], points)
    assert np.abs(got - expected).mean() < 12.0


def test_baking_needs_something_to_bake_from():
    source = trimesh.creation.icosphere(subdivisions=2)
    with pytest.raises(RB.BakeError):
        RB.bake(source, None, {"albedo": Image.new("RGB", (8, 8))}, source, None)


def test_simplify_with_a_bake_gives_new_maps_and_undo_gives_the_old_ones_back():
    source, source_uv, albedo = _painted_sphere()
    svc = MeshService(autosave=False)
    svc.materials.set_material_maps({"albedo": albedo, "normal": albedo})
    svc._commit(source, "init", guard=False, uv=source_uv)
    before = svc.materials.albedo

    old_normal = svc.materials.normal
    res = svc.simplify(0.05, rebake=True)
    assert res["success"] and res["info"]["rebake"]["channels"] == ["albedo", "normal"]
    assert svc.materials.albedo is not before and svc.materials.normal is not None
    assert svc.materials.normal is not old_normal
    assert svc.current.uv is not None and len(svc.current.uv) == len(svc.mesh.faces)
    version = res["textures"]["texture_version"]

    baked_normal = svc.materials.normal
    back = svc.undo()
    assert svc.materials.albedo is before and svc.materials.normal is old_normal
    assert back["textures"]["texture_version"] != version
    svc.redo()
    assert svc.materials.albedo is not before and svc.materials.normal is baked_normal


def test_a_model_with_no_texture_is_baked_a_normal_map_and_told_so():
    # It used to be skipped ("no texture to bake"); the shape alone is now something to bake.
    said = []
    svc = MeshService(autosave=False, log=lambda m, level="info": said.append(m))
    svc._commit(trimesh.creation.icosphere(subdivisions=4, radius=10.0), "init", guard=False)
    res = svc.simplify(0.2, rebake=True)
    assert res["success"] and res["info"]["rebake"]["channels"] == ["normal"]
    assert svc.materials.normal is not None and svc.materials.albedo is None
    assert any("Normal map baked from the shape" in line for line in said)
    assert not any("no texture to bake" in line for line in said)
