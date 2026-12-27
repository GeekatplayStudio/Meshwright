"""
Re-bake keeps the detail of a heavy model as a normal map on the light one.

What is measured is what a renderer draws: the light model's normals, its layout and
its map are read here the way three.js reads them (a port of its getTangentFrame and
normal-map shader lines, written out again below rather than borrowed from the code
under test), and the direction that comes out is compared with the way the detailed
surface faces at the same place.
"""
import io
import json
import os
import re
import shutil
import struct
import subprocess

import numpy as np
import pytest
import trimesh
from PIL import Image
from scipy.spatial import cKDTree

from engine import axes
from engine.service import MeshService
from engine.texture import rebake as RB
from engine.texture import shading as SH
from engine.texture import unwrap_corner_uv
from engine.texture.uv_channel import _barycentric, split_for_gpu

HERE = os.path.dirname(os.path.abspath(__file__))
VIEWER = os.path.join(HERE, "..", "ui", "js", "viewer.js")


# ------------------------------------------------------------------ what a renderer draws
def _sample(image, uv):
    """Bilinear read of `image` at texture coordinates `uv` (v up, as Meshwright and three.js hold them)."""
    px = np.asarray(image, dtype=np.float64)
    h, w = px.shape[:2]
    x = np.clip(uv[:, 0], 0, 1) * (w - 1)
    y = (1.0 - np.clip(uv[:, 1], 0, 1)) * (h - 1)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    x1, y1 = np.minimum(x0 + 1, w - 1), np.minimum(y0 + 1, h - 1)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    return (px[y0, x0] * (1 - fx) * (1 - fy) + px[y0, x1] * fx * (1 - fy)
            + px[y1, x0] * (1 - fx) * fy + px[y1, x1] * fx * fy)


def _norm(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def _drawn(tris, uvs, corner_n, bary, image=None):
    """
    The normal three.js shades with at points `bary` of faces `tris`: the vertex normals
    interpolated, then (with a normal map) bent by the map in getTangentFrame's frame.
    """
    n = _norm(np.einsum("nk,nkj->nj", bary, corner_n))
    if image is None:
        return n
    q0, q1 = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]             # dFdx, dFdy of the position
    st0, st1 = uvs[:, 1] - uvs[:, 0], uvs[:, 2] - uvs[:, 0]                # ... and of the uv
    q1perp, q0perp = np.cross(q1, n), np.cross(n, q0)
    t = q1perp * st0[:, [0]] + q0perp * st1[:, [0]]
    b = q1perp * st0[:, [1]] + q0perp * st1[:, [1]]
    det = np.maximum((t * t).sum(1), (b * b).sum(1))
    scale = (1.0 / np.sqrt(det))[:, None]
    here = np.einsum("nk,nkj->nj", bary, uvs)
    map_n = _sample(image, here)[:, :3] / 255.0 * 2.0 - 1.0
    return _norm(t * scale * map_n[:, [0]] + b * scale * map_n[:, [1]] + n * map_n[:, [2]])


def _facing(dense, points):
    """Which way the detailed surface faces at its point nearest each of `points`."""
    _, _, face = trimesh.proximity.closest_point(dense, points)
    return dense.face_normals[face]


def _degrees(a, b):
    return np.degrees(np.arccos(np.clip((a * b).sum(1), -1.0, 1.0)))


def _points(mesh, count=4000, seed=3):
    rng = np.random.default_rng(seed)
    face = rng.integers(0, len(mesh.faces), count)
    bary = rng.dirichlet([2.0, 2.0, 2.0], count)          # away from the very edges of a face
    return face, bary


def _bumpy(subdivisions=5, radius=20.0, height=1.2, waves=0.45):
    """A dense ball with bumps all over it: the detail a heavy reduction melts away."""
    ball = trimesh.creation.icosphere(subdivisions=subdivisions, radius=radius)
    v = ball.vertices
    r = radius + height * np.sin(waves * v[:, 0]) * np.sin(waves * v[:, 1]) * np.sin(waves * v[:, 2])
    return trimesh.Trimesh(v / np.linalg.norm(v, axis=1, keepdims=True) * r[:, None], ball.faces, process=False)


def _error(light, uv, image, dense):
    """Mean angle (degrees) between the light model as drawn and the detailed one, with and without the map."""
    lit_v, lit_f, _, _ = split_for_gpu(light, uv)
    corner_n = SH.corner_normals(lit_v, lit_f)
    face, bary = _points(light)
    tris = np.asarray(light.vertices)[np.asarray(light.faces)][face]
    truth = _facing(dense, np.einsum("nk,nkj->nj", bary, tris))
    plain = _drawn(tris, uv[face], corner_n[face], bary)
    mapped = _drawn(tris, uv[face], corner_n[face], bary, image)
    return _degrees(mapped, truth).mean(), _degrees(plain, truth).mean()


def _quiet():
    return MeshService(autosave=False, log=lambda m, level="info": None)


# ------------------------------------------------------------------ the frame and the light
def test_the_crease_angle_is_the_windows():
    with open(VIEWER, encoding="utf-8") as page:
        shown = re.search(r"static CREASE = (\d+(?:\.\d+)?)", page.read())
    assert shown and float(shown.group(1)) == SH.CREASE_DEG


def _mixed_shapes():
    """Rounded and sharp at once: a box, an eight-sided post (45° between sides) and a coarse ball."""
    post = trimesh.creation.cylinder(radius=3.0, height=8.0, sections=8)
    post.apply_translation([12, 0, 0])
    ball = trimesh.creation.icosphere(subdivisions=1, radius=4.0)
    ball.apply_translation([-12, 0, 0])
    sheet = _bumpy(subdivisions=2, radius=6.0, height=0.8, waves=1.3)
    sheet.apply_translation([0, 14, 0])
    return trimesh.util.concatenate([trimesh.creation.box(extents=(6, 6, 6)), post, ball, sheet])


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is needed to run the window's own code")
def test_the_corner_normals_are_the_ones_the_window_lights_the_model_by():
    mesh = _mixed_shapes()
    script = (
        "const fs=require('fs'),vm=require('vm'),path=require('path');"
        "const shipped={window:{}};shipped.self=shipped.window;"
        f"vm.runInNewContext(fs.readFileSync({json.dumps(os.path.join(HERE, '..', 'ui', 'vendor', 'three.bundle.min.js'))},'utf8'),shipped);"
        "const ctx=vm.createContext({THREE:shipped.window.THREE,console:{warn(){}},window:{},document:{addEventListener(){}}});"
        f"vm.runInContext(fs.readFileSync({json.dumps(VIEWER)},'utf8')+'\\nglobalThis.Viewer=ModelViewer;',ctx);"
        "const d=JSON.parse(fs.readFileSync(0,'utf8'));"
        "const r=ctx.Viewer.creased(new Float32Array(d.v),new Uint32Array(d.f));"
        "const out=[];for(let c=0;c<r.faces.length;c++){const i=r.faces[c]*3;out.push(r.normals[i],r.normals[i+1],r.normals[i+2]);}"
        "process.stdout.write(JSON.stringify(out));"
    )
    given = json.dumps({"v": np.asarray(mesh.vertices).ravel().tolist(), "f": np.asarray(mesh.faces).ravel().tolist()})
    done = subprocess.run(["node", "-e", script], input=given, capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    window = np.asarray(json.loads(done.stdout)).reshape(-1, 3)
    ours = SH.corner_normals(mesh.vertices, mesh.faces).reshape(-1, 3)
    apart = _degrees(_norm(window), ours)
    assert apart.max() < 0.05, f"the window lights {int((apart > 0.05).sum())} corners differently"
    # ...and the box really is lit flat on each side, not rounded over its edges.
    box = SH.corner_normals(mesh.vertices, mesh.faces)[:12]
    assert np.allclose(box, trimesh.creation.box(extents=(6, 6, 6)).face_normals[:, None, :], atol=1e-6)


def test_a_lean_towards_u_is_red_and_towards_v_is_green():
    """The map is written the way glTF and three.js read one: +x along u, +y along v (up the picture)."""
    flat = trimesh.Trimesh([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], [[0, 1, 2], [0, 2, 3]], process=False)
    uv = (np.asarray(flat.vertices)[np.asarray(flat.faces)][:, :, :2] / 10.0)
    for tilt, channel in (((-0.3, 0.0), 0), ((0.0, -0.3), 1)):
        slope = flat.copy()
        slope.vertices[:, 2] = slope.vertices[:, 0] * tilt[0] + slope.vertices[:, 1] * tilt[1]
        dense = slope.subdivide().subdivide().subdivide()
        maps, _ = RB.bake(dense, None, {}, flat, uv, size=256)
        middle = np.asarray(maps["normal"])[96:160, 96:160].reshape(-1, 3).mean(axis=0)
        lean = middle / 255.0 * 2 - 1
        expected = _norm(np.array([[-tilt[0], -tilt[1], 1.0]]))[0]
        assert np.allclose(lean, expected, atol=0.02), (tilt, lean, expected)
        assert lean[channel] > 0.25 and abs(lean[1 - channel]) < 0.02


# ------------------------------------------------------------------ the bake
def test_a_model_with_no_texture_gets_a_normal_map_that_brings_its_detail_back():
    dense = _bumpy()
    svc = _quiet()
    svc._commit(dense, "init", guard=False)
    assert not svc.materials.has_textures()

    res = svc.simplify(0.05, rebake=True)
    info = res["info"]["rebake"]
    assert res["success"] and info["channels"] == ["normal"] and info["normal_from_shape"]
    assert res["textures"]["has_textures"] and res["textures"]["channels"] == ["normal"]
    assert svc.materials.albedo is None and svc.materials.normal.size == (RB.SHAPE_SIZE, RB.SHAPE_SIZE)
    light, uv = svc.mesh, svc.current.uv
    assert uv is not None and len(uv) == len(light.faces)

    mapped, plain = _error(light, uv, svc.materials.normal, dense)
    assert plain > 6.0, "the reduction should have melted the bumps away"
    assert mapped < plain / 4, f"with the map {mapped:.2f}°, without {plain:.2f}°"
    assert info["detail_deg"] > 3.0


def test_undo_takes_the_baked_normal_map_away_and_redo_brings_it_back():
    svc = _quiet()
    svc._commit(_bumpy(subdivisions=4), "init", guard=False)
    svc.simplify(0.1, rebake=True)
    baked = svc.materials.normal
    assert baked is not None
    back = svc.undo()
    assert svc.materials.normal is None and not back["textures"]["has_textures"]
    assert svc.current.uv is None
    svc.redo()
    assert svc.materials.normal is baked


def test_a_normal_map_the_detailed_model_already_had_is_baked_in():
    """Fine grooves that live only in the old map, not in the shape, still show on the light model."""
    ball = trimesh.creation.icosphere(subdivisions=4, radius=20.0)
    ball_uv, _ = unwrap_corner_uv(ball)
    # Stripes across the old layout: each leans 25° one way along u, then the other.
    size = 512
    stripe = (np.arange(size) // 16) % 2
    lean = np.where(stripe, 1.0, -1.0) * np.sin(np.radians(25))
    pixels = np.zeros((size, size, 3))
    pixels[:, :, 0] = lean[None, :]
    pixels[:, :, 2] = np.cos(np.radians(25))
    grooves = Image.fromarray(np.round((pixels * 0.5 + 0.5) * 255).astype(np.uint8))
    flat = Image.new("RGB", (size, size), (128, 128, 255))
    albedo = Image.new("RGB", (size, size), (180, 120, 60))

    light = trimesh.creation.icosphere(subdivisions=2, radius=20.0)
    light_uv, _ = unwrap_corner_uv(light)
    with_grooves, info = RB.bake(ball, ball_uv, {"albedo": albedo, "normal": grooves}, light, light_uv, size=1024)
    without, _ = RB.bake(ball, ball_uv, {"albedo": albedo, "normal": flat}, light, light_uv, size=1024)
    assert info["old_normal_baked_in"] and info["channels"] == ["albedo", "normal"]

    # What the detailed model showed: its own normals bent by its own map, read as three.js reads it.
    lit_v, lit_f, _, _ = split_for_gpu(ball, ball_uv)
    ball_n = SH.corner_normals(lit_v, lit_f)
    face, bary = _points(light, seed=5)
    tris = np.asarray(light.vertices)[np.asarray(light.faces)][face]
    on, _, near = trimesh.proximity.closest_point(ball, np.einsum("nk,nkj->nj", bary, tris))
    near_bary = np.clip(_barycentric(ball.triangles[near], on), 0, 1)
    near_bary /= near_bary.sum(1, keepdims=True)
    truth = _drawn(ball.triangles[near], ball_uv[near], ball_n[near], near_bary, grooves)

    light_v, light_f, _, _ = split_for_gpu(light, light_uv)
    light_n = SH.corner_normals(light_v, light_f)[face]
    kept = _drawn(tris, light_uv[face], light_n, bary, with_grooves["normal"])
    lost = _drawn(tris, light_uv[face], light_n, bary, without["normal"])
    # Points on a stripe's edge are answered by either stripe; the middle of the spread is what counts.
    assert np.median(_degrees(kept, truth)) < 4.0
    assert np.median(_degrees(lost, truth)) > 20.0


def test_a_model_with_colours_and_no_texture_keeps_them_in_the_colour_map():
    dense = _bumpy(subdivisions=4)
    rgb = np.where((dense.triangles_center[:, 2] > 0)[:, None], [[220, 30, 30]], [[30, 30, 220]]).astype(np.uint8)
    svc = _quiet()
    svc._commit(dense, "init", guard=False, rgb=rgb)
    res = svc.simplify(0.1, rebake=True)
    assert res["info"]["rebake"]["channels"] == ["albedo", "normal"] and res["info"]["rebake"]["colours_painted"]
    light, uv = svc.mesh, svc.current.uv
    centre = light.triangles_center
    clear = np.abs(centre[:, 2]) > 3.0                          # well away from where the colours meet
    seen = _sample(svc.materials.albedo, uv.mean(axis=1)[clear])
    expected = np.where((centre[clear, 2] > 0)[:, None], [[220, 30, 30]], [[30, 30, 220]])
    assert np.abs(seen - expected).max() < 40


# ------------------------------------------------------------------ the saved file
def _read_glb(path):
    """The first primitive of a GLB, as arrays, and its normal map: read from the bytes, not through trimesh."""
    with open(path, "rb") as file:
        data = file.read()
    length = struct.unpack_from("<I", data, 12)[0]
    gltf = json.loads(data[20:20 + length])
    body = data[20 + length + 8:]

    def view(index):
        bv = gltf["bufferViews"][index]
        return body[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]

    def accessor(index):
        acc = gltf["accessors"][index]
        dtype = {5126: np.float32, 5125: np.uint32, 5123: np.uint16}[acc["componentType"]]
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[acc["type"]]
        raw = view(acc["bufferView"])[acc.get("byteOffset", 0):]
        return np.frombuffer(raw, dtype=dtype, count=acc["count"] * width).reshape(acc["count"], width)

    prim = gltf["meshes"][0]["primitives"][0]
    attrs = prim["attributes"]
    material = gltf["materials"][prim["material"]]
    image = None
    if "normalTexture" in material:
        source = gltf["textures"][material["normalTexture"]["index"]]["source"]
        image = Image.open(io.BytesIO(view(gltf["images"][source]["bufferView"]))).convert("RGB")
    return {"position": accessor(attrs["POSITION"]).astype(np.float64),
            "normal": accessor(attrs["NORMAL"]).astype(np.float64) if "NORMAL" in attrs else None,
            "uv": accessor(attrs["TEXCOORD_0"]).astype(np.float64) if "TEXCOORD_0" in attrs else None,
            "faces": accessor(prim["indices"]).reshape(-1, 3).astype(np.int64),
            "normal_map": image, "material": material}


def _check_glb(path, light, dense):
    glb = _read_glb(path)
    assert glb["normal_map"] is not None, "the GLB has no normal map"
    assert glb["normal"] is not None, "the GLB has no normals, so it would be drawn faceted"
    # Not a point of the model moved: every point in the file is one of the model's (laid down Y-up).
    model = axes.to_y_up(light.copy()).vertices
    gap, _ = cKDTree(model).query(glb["position"])
    assert gap.max() < 1e-4 and len(glb["faces"]) == len(light.faces)
    # Drawn from the file alone (glTF stores v downwards; three.js flips it back), the light model
    # shows the detailed one's surface.
    tris = glb["position"][glb["faces"]]
    uvs = glb["uv"][glb["faces"]].copy()
    uvs[..., 1] = 1.0 - uvs[..., 1]
    corner_n = _norm(glb["normal"])[glb["faces"]]
    face, bary = _points(trimesh.Trimesh(glb["position"], glb["faces"], process=False))
    truth = _facing(axes.to_y_up(dense.copy()), np.einsum("nk,nkj->nj", bary, tris[face]))
    mapped = _degrees(_drawn(tris[face], uvs[face], corner_n[face], bary, glb["normal_map"]), truth).mean()
    plain = _degrees(_drawn(tris[face], uvs[face], corner_n[face], bary), truth).mean()
    assert mapped < plain / 4, f"from the file: with the map {mapped:.2f}°, without {plain:.2f}°"
    return glb


def test_a_saved_glb_carries_the_normal_map_and_the_normals_it_was_baked_for(tmp_path):
    dense = _bumpy()
    svc = _quiet()
    svc._commit(dense, "init", guard=False)
    svc.simplify(0.05, rebake=True)
    path = str(tmp_path / "light.glb")
    res = svc.export_model(path, "glb", align_origin=False)
    assert res["success"]
    _check_glb(path, svc.mesh, dense)


def test_the_baked_glb_button_carries_them_too(tmp_path):
    dense = _bumpy()
    svc = _quiet()
    svc._commit(dense, "init", guard=False)
    svc.simplify(0.05, rebake=True)
    path = str(tmp_path / "baked.glb")
    assert svc.bake_and_export_glb(path)["success"]
    glb = _check_glb(path, svc.mesh, dense)
    assert "baseColorTexture" not in glb["material"].get("pbrMetallicRoughness", {})


def test_a_glb_without_a_normal_map_is_written_as_before(tmp_path):
    ball = trimesh.creation.icosphere(subdivisions=3, radius=10.0)
    uv, _ = unwrap_corner_uv(ball)
    svc = _quiet()
    svc._commit(ball, "init", guard=False, uv=uv)
    svc.materials.set_material_maps({"albedo": Image.new("RGB", (64, 64), (200, 10, 10))})
    path = str(tmp_path / "plain.glb")
    assert svc.export_model(path, "glb", align_origin=False)["success"]
    glb = _read_glb(path)
    assert glb["normal_map"] is None and glb["normal"] is None


def test_the_web_copy_of_a_model_pack_bakes_no_normal_map():
    """The pack's web copy carries the colour map alone, so it is spared the cost of one."""
    ball = trimesh.creation.icosphere(subdivisions=3, radius=10.0)
    uv, _ = unwrap_corner_uv(ball)
    light = trimesh.creation.icosphere(subdivisions=1, radius=10.0)
    light_uv, _ = unwrap_corner_uv(light)
    maps, info = RB.bake(ball, uv, {"albedo": Image.new("RGB", (64, 64), (1, 2, 3))}, light, light_uv,
                         size=256, shape=False)
    assert maps["normal"] is None and info["channels"] == ["albedo"] and not info["normal_from_shape"]


def _thin_wavy_plate(thickness=0.4, n=110, side=30.0):
    """A thin wall that waves more than it is thick: reduced, one side comes nearer to the other than to itself."""
    g = np.linspace(-side / 2, side / 2, n)
    x, y = np.meshgrid(g, g, indexing="ij")
    z = np.sin(1.1 * x) * np.sin(1.1 * y)
    top, under = (np.stack([x, y, z + s * thickness / 2], -1).reshape(-1, 3) for s in (1, -1))
    i = np.arange(n * n).reshape(n, n)
    a, b, c, d = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
    up = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])
    rim = np.concatenate([i[:, 0], i[-1, 1:], i[-2::-1, -1], i[0, -2:0:-1]])
    on = np.roll(rim, -1)
    low = n * n
    edge = np.concatenate([np.stack([rim, on + low, on], 1), np.stack([rim, rim + low, on + low], 1)])
    plate = trimesh.Trimesh(np.concatenate([top, under]), np.concatenate([up, up[:, ::-1] + low, edge]), process=False)
    plate.fix_normals()
    return plate


def test_a_thin_wall_is_read_from_its_own_side():
    """The nearest point of a thin wall can be on its other side, whose detail and colour belong to that side."""
    dense = _thin_wavy_plate()
    above = dense.face_normals[:, 2] > 0
    rgb = np.where(above[:, None], [[220, 30, 30]], [[30, 30, 220]]).astype(np.uint8)
    svc = _quiet()
    svc._commit(dense, "init", guard=False, rgb=rgb)
    assert svc.simplify(0.02, rebake=True, force=True)["info"]["rebake"]["channels"] == ["albedo", "normal"]
    light, uv = svc.mesh, svc.current.uv

    face, bary = _points(light, count=20000)
    here = np.einsum("nk,nkj->nj", bary, light.triangles[face])
    flat = np.abs(here[:, :2]).max(axis=1) < 14.0                        # the two sides, not the rim round them
    at = np.einsum("nk,nkj->nj", bary, uv[face])[flat]
    lean = _norm(_sample(svc.materials.normal, at) / 255.0 * 2.0 - 1.0)
    assert (lean[:, 2] < 0.2).mean() < 0.0005, "the map leans the light round to the other side"
    red = _sample(svc.materials.albedo, at)[:, 0] > 125
    assert (red != (light.face_normals[face][flat][:, 2] > 0)).mean() < 0.0005, "the other side's colour shows"


def _grooved_plate(wide=1.0, deep=1.6, side=20.0, n=160):
    """A plate with a narrow groove whose floor is purple, and the flat plate it is reduced to."""
    half = wide / 2
    x = np.concatenate([np.linspace(-side / 2, -half, n), np.linspace(-half, half, 24), np.linspace(half, side / 2, n)])
    z = np.concatenate([np.zeros(n), np.full(24, -deep), np.zeros(n)])
    y = np.linspace(-side / 2, side / 2, n)
    points = np.stack([np.repeat(x, n), np.tile(y, len(x)), np.repeat(z, n)], 1)
    i = np.arange(len(x) * n).reshape(len(x), n)
    a, b, c, d = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[1:, 1:].ravel(), i[:-1, 1:].ravel()
    dense = trimesh.Trimesh(points, np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)]), process=False)
    dense.update_faces(dense.nondegenerate_faces())
    s = side / 2
    light = trimesh.Trimesh([[-s, -s, 0], [s, -s, 0], [s, s, 0], [-s, s, 0]], [[0, 1, 2], [0, 2, 3]], process=False)
    floor = dense.triangles_center[:, 2] < -deep * 0.99
    return dense, light, np.where(floor[:, None], [[150, 90, 230]], [[60, 60, 60]]).astype(np.uint8)


def test_the_floor_of_a_narrow_groove_shows_where_the_reduction_closed_it():
    """The rim of a groove is nearer to the closed surface than its floor, but it is the floor one looks at."""
    dense, light, rgb = _grooved_plate()
    assert dense.face_normals[:, 2].min() > -1e-6 and light.face_normals[:, 2].min() > 0.99
    uv = light.vertices[light.faces][:, :, :2] / 20.0 + 0.5
    maps, info = RB.bake(dense, None, {}, light, uv, size=1024, face_rgb=rgb)
    purple = np.asarray(maps["albedo"].convert("RGB")).astype(int)[20:-20, :, 2] > 160
    where = (np.arange(1024) + 0.5) / 1024 * 20.0 - 10.0
    assert purple[:, np.abs(where) < 0.45].mean() > 0.999, "the rim's colour covers the floor"
    assert not purple[:, np.abs(where) > 0.6].any(), "the floor's colour runs over the rim"
    # The floor lies as flat as the plate, so nothing there leans the light.
    normal = np.asarray(maps["normal"].convert("RGB")).astype(int)[20:-20][:, np.abs(where) < 0.45]
    assert np.abs(normal - SH.FLAT).max() <= 1
    assert info["straight_pct"] > 99.0


def test_a_pixel_with_nothing_straight_ahead_takes_the_nearest_face():
    """A hole in the detailed model: a ray goes through it, and the colour beside it is still the best answer."""
    dense, light, rgb = _grooved_plate(deep=0.0)
    middle = np.abs(dense.triangles_center[:, :2]).max(axis=1) < 2.0
    dense.update_faces(~middle)
    rgb = rgb[~middle]
    rgb[:] = (200, 40, 40)
    uv = light.vertices[light.faces][:, :, :2] / 20.0 + 0.5
    maps, info = RB.bake(dense, None, {}, light, uv, size=256, face_rgb=rgb)
    assert (np.asarray(maps["albedo"].convert("RGB"))[4:-4, 4:-4] == (200, 40, 40)).all()
    assert info["straight_pct"] < 98.0
