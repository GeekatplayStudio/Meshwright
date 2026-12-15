"""
The memory diet: undo steps that give back what trimesh worked out, pieces held as
runs of faces, faces shared between steps that did not change them.

All of it must be invisible. The way these tests know that is by doing the same
session twice — once lean, once with `lean_history` off, which is how every step
used to be held — and requiring every result, every undo, redo and revert, every
measurement and every exported file to come out byte for byte the same. (That is
how a read-only guard on shared arrays was caught: fast_simplification refuses a
read-only buffer, and Simplify quietly switched to another simplifier.) Then they
check the memory actually went, and that what is shared is counted once.
"""
import inspect
import json
import re
import types
import zipfile

import numpy as np
import pytest
import trimesh
from PIL import Image

from engine import resources as R
from engine import service as S
from engine.service import KEEP_CACHE, MeshService, Shells, trim_mesh_cache


# ====================================================================== models
def _parts():
    """Three pieces of different sizes: a ball, a smaller ball and a box."""
    big = trimesh.creation.icosphere(subdivisions=3, radius=12.0)
    small = trimesh.creation.icosphere(subdivisions=2, radius=4.0)
    small.apply_translation([30, 0, 0])
    box = trimesh.creation.box(extents=(6, 6, 6))
    box.apply_translation([-30, 0, 0])
    return [big, small, box]


def _sphere_uv(part):
    d = part.vertices - part.vertices.mean(axis=0)
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    return np.column_stack([0.5 + np.arctan2(d[:, 1], d[:, 0]) / (2 * np.pi),
                            0.5 + np.arcsin(np.clip(d[:, 2], -1, 1)) / np.pi])


@pytest.fixture
def textured(tmp_path):
    """A GLB of three pieces wearing a four-colour texture through their UVs."""
    parts = _parts()
    mesh = trimesh.util.concatenate(parts)
    uv = np.vstack([_sphere_uv(p) for p in parts])
    image = np.zeros((64, 64, 3), np.uint8)
    image[:32, :32], image[:32, 32:] = (220, 30, 30), (30, 160, 40)
    image[32:, :32], image[32:, 32:] = (30, 60, 220), (240, 240, 230)
    mesh = trimesh.Trimesh(mesh.vertices, mesh.faces, process=False,
                           visual=trimesh.visual.TextureVisuals(uv=uv, image=Image.fromarray(image)))
    path = tmp_path / "pieces.glb"
    mesh.export(path)
    return str(path)


@pytest.fixture
def coloured(tmp_path):
    """A PLY of the same three pieces with colours on its vertices."""
    mesh = trimesh.util.concatenate(_parts())
    colours = np.full((len(mesh.vertices), 4), 255, np.uint8)
    colours[:, :3] = (30, 90, 220)
    colours[mesh.vertices[:, 2] > 4, :3] = (250, 250, 250)
    colours[mesh.vertices[:, 0] > 20, :3] = (220, 30, 30)
    mesh.visual.vertex_colors = colours
    path = tmp_path / "pieces.ply"
    mesh.export(path)
    return str(path)


def _service(trim: bool) -> MeshService:
    svc = MeshService(log=lambda m, level="info": None, autosave=False)
    svc.lean_history = trim
    svc.remember_saves = False
    return svc


# ====================================================================== what is compared
def _bytes(a):
    return None if a is None else (np.asarray(a).dtype.str, np.asarray(a).shape, np.ascontiguousarray(a).tobytes())


def _paint(paint):
    if paint is None:
        return None
    layers = {k: _bytes(v) for k, v in paint.items() if isinstance(v, np.ndarray)}
    rest = json.dumps({k: v for k, v in paint.items() if not isinstance(v, np.ndarray)},
                      sort_keys=True, default=str)
    return layers, rest


def fingerprint(svc) -> dict:
    """Everything a person could see or get out of the current state, as bytes."""
    st = svc.current
    mesh = st.mesh
    return {
        "id": st.id, "operation": st.operation,
        "vertices": _bytes(mesh.vertices), "faces": _bytes(mesh.faces),
        "uv": _bytes(st.uv), "rgb": _bytes(st.rgb), "paint": _paint(st.paint),
        "analysis": json.dumps(st.analysis, sort_keys=True),
        "maps": {name: (img.mode, img.size, img.tobytes()) if img is not None else None
                 for name, img in (st.maps or {}).items()},
        # Measured again now, so a trimmed cache has to be rebuilt to answer.
        "volume": float(mesh.volume), "area": float(mesh.area),
        "normals": _bytes(mesh.face_normals), "watertight": bool(mesh.is_watertight),
        "adjacency": _bytes(mesh.face_adjacency), "adjacency_edges": _bytes(mesh.face_adjacency_edges),
        "pieces": [(_bytes(p.vertices), _bytes(p.faces), float(p.volume)) for p in st.shells],
        "scale": svc.scale_info(),
    }


def _result(res, versions=None) -> str:
    """
    A result as text. Texture versions come from one counter for the whole process
    (so two models never share one), so two runs never see the same numbers; what
    must match is *when* the version moves. `versions` numbers them in the order a
    run first sees them.
    """
    textures = res.get("textures") if isinstance(res, dict) else None
    if versions is not None and isinstance(textures, dict) and "texture_version" in textures:
        number = versions.setdefault(textures["texture_version"], len(versions))
        res = dict(res, textures=dict(textures, texture_version=number))
    return json.dumps(res, sort_keys=True, default=str)


def session(svc, path) -> list:
    """Edit, paint, then walk the whole history back and forth, noting everything."""
    seen, versions = [], {}

    def note(res):
        seen.append(_result(res, versions))
        seen.append(fingerprint(svc))

    note(svc.load(path))
    note(svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]]))
    note(svc.set_size(80.0))
    note(svc.move_pieces([1], [3.0, 0.0, 0.0]))
    if svc.current.uv is not None or svc.current.rgb is not None:
        note(svc.reduce_colours(3, min_detail_mm=0))
        note(svc.brush_colours([np.asarray(svc.mesh.vertices[0]).tolist()], 4.0, 2))
        note(svc.set_filament_colour(1, "#ff00ff"))
    note(svc.simplify(0.6))
    while len(svc._states) > 1:
        note(svc.undo())
    while svc._redo:
        note(svc.redo())
    note(svc.undo())
    note(svc.undo())
    note(svc.remove_shells([2]))          # a pieces edit from a step that was trimmed
    note(svc.undo())
    note(svc.optimize_pieces([0], 0.5))
    note(svc.revert())
    note(svc.undo())
    return seen


# ====================================================================== nothing changes
def _steady_deviation(source, result):
    """
    Simplify reports how far the result strays from the original by sampling random
    points on both, so two runs never agree on it, trimmed or not. This stand-in reads
    the same two meshes but always gives the same answer for the same input.
    """
    from scipy.spatial import cKDTree
    d, _ = cKDTree(np.asarray(source.vertices)).query(np.asarray(result.vertices))
    return {"max_mm": round(float(d.max()), 6), "mean_mm": round(float(d.mean()), 6), "relative_pct": 0.0}


@pytest.mark.parametrize("model", ["textured", "coloured"])
def test_a_lean_history_gives_exactly_what_the_old_one_does(model, request, monkeypatch):
    """Undo, redo, revert, UV, colours, paint, pieces and measurements: byte for byte."""
    monkeypatch.setattr(S, "deviation", _steady_deviation)
    path = request.getfixturevalue(model)
    kept, trimmed = _service(False), _service(True)
    a, b = session(kept, path), session(trimmed, path)
    assert len(a) == len(b)
    for step, (x, y) in enumerate(zip(a, b)):
        assert x == y, f"step {step // 2} differs after trimming"


def _exported(path):
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            return {name: z.read(name) for name in sorted(z.namelist())}
    with open(path, "rb") as fh:
        return fh.read()


@pytest.mark.parametrize("model", ["textured", "coloured"])
def test_every_export_from_an_undone_step_is_the_same_file(model, request, tmp_path, monkeypatch):
    monkeypatch.setattr(S, "deviation", _steady_deviation)
    path = request.getfixturevalue(model)
    files = {}
    for trim in (False, True):
        svc = _service(trim)
        svc.load(path)
        svc.rotate([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
        svc.move_pieces([2], [0.0, 4.0, 0.0])
        svc.reduce_colours(3, min_detail_mm=0)
        svc.simplify(0.7)
        svc.undo()                                     # the painted step, whose mesh was trimmed
        out = tmp_path / ("trimmed" if trim else "kept")
        out.mkdir()
        for fmt in ("stl", "obj", "ply", "off", "glb", "3mf", "obj_quads"):
            target = out / f"model.{'obj' if fmt == 'obj_quads' else fmt}"
            if fmt == "obj_quads":
                target = out / "quads.obj"
            svc.export_model(str(target), fmt)
        files[trim] = {p.name: _exported(p) for p in sorted(out.iterdir())}
    assert files[True].keys() == files[False].keys()
    for name in files[False]:
        assert files[True][name] == files[False][name], f"{name} differs after trimming"


# ====================================================================== pieces
def _many_pieces(count=4):
    parts = []
    for i in range(count):
        p = trimesh.creation.icosphere(subdivisions=1 + i % 2, radius=3.0 + i)
        p.apply_translation([i * 20.0, 0, 0])
        parts.append(p)
    mesh = trimesh.util.concatenate(parts)
    # Shuffle the faces so the pieces are not already in runs: _prepare has to sort them.
    order = np.random.default_rng(3).permutation(len(mesh.faces))
    mesh = trimesh.Trimesh(mesh.vertices, mesh.faces[order], process=False)
    colours = np.full((len(mesh.vertices), 4), 255, np.uint8)
    colours[:, 0] = np.arange(len(mesh.vertices)) % 251
    mesh.visual.vertex_colors = colours
    return mesh


def _same_piece(stored, built):
    assert np.ascontiguousarray(built.vertices).tobytes() == np.ascontiguousarray(stored.vertices).tobytes()
    assert np.ascontiguousarray(built.faces).tobytes() == np.ascontiguousarray(stored.faces).tobytes()
    assert np.asarray(built.face_normals).tobytes() == np.asarray(stored.face_normals).tobytes()
    assert built.visual.kind == stored.visual.kind
    if stored.visual.kind == "vertex":
        assert np.array_equal(built.visual.vertex_colors, stored.visual.vertex_colors)
    assert built.metadata == stored.metadata


@pytest.mark.parametrize("limit", [S.MAX_SHELLS, 2])
def test_a_piece_built_on_demand_is_the_piece_that_used_to_be_stored(limit, monkeypatch):
    """
    What `_prepare` cuts out is what the runs of faces give back, vertices, faces,
    normals and colours alike — including the last "piece" when there are more than
    MAX_SHELLS and the small ones are lumped together.
    """
    monkeypatch.setattr(S, "MAX_SHELLS", limit)
    svc = _service(True)
    joined, _analysis, stored, _order = svc._prepare(_many_pieces())
    lazy = Shells(joined, [len(p.faces) for p in stored])
    assert len(lazy) == len(stored) == min(4, limit + (1 if limit < 4 else 0))
    for i, piece in enumerate(stored):
        _same_piece(piece, lazy[i])
    assert len(lazy.built()) == len(stored)
    lazy.release()
    assert lazy.built() == []


def test_turned_pieces_are_the_pieces_of_the_turned_model(tmp_path):
    """A turn no longer copies each piece; the pieces come from the turned mesh, and
    land where a copy turned by the same matrix lands."""
    path = tmp_path / "many.stl"
    _many_pieces().export(path)
    svc = _service(True)
    svc.load(str(path))
    before = [p.copy() for p in svc.shells]
    centre = svc.mesh.bounds.mean(axis=0)
    turn = np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float)
    svc.rotate(turn)
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = turn, centre - turn @ centre
    for old, new in zip(before, svc.shells):
        old.apply_transform(m)
        assert np.array_equal(old.faces, new.faces)
        assert np.allclose(old.vertices, new.vertices, rtol=0, atol=1e-12)


def _boxes(offsets, tmp_path):
    parts = []
    for x in offsets:
        box = trimesh.creation.box(extents=(10, 10, 10))
        box.apply_translation([x, 0, 0])
        parts.append(box)
    path = tmp_path / "boxes.stl"
    trimesh.util.concatenate(parts).export(str(path))
    return str(path)


@pytest.mark.parametrize("model", ["textured", "coloured"])
def test_the_pieces_panel_after_a_turn_reads_what_the_turned_pieces_measure(model, request):
    """After a turn the summary is carried and only the sizes re-measured; it must be
    exactly what building every turned piece and asking it would say."""
    svc = _service(True)
    svc.load(request.getfixturevalue(model))
    for turn in ([[0, -1, 0], [1, 0, 0], [0, 0, 1]], [[1, 0, 0], [0, 0.6, -0.8], [0, 0.8, 0.6]]):
        svc.rotate(turn)
        carried = svc.current.shells.summary
        assert carried is not None
        rebuilt = Shells(svc.mesh, svc.current.shells.counts)
        assert carried == MeshService._shell_summary(types.SimpleNamespace(shells=rebuilt))


def test_piece_operations_work_on_a_trimmed_history(tmp_path):
    svc = _service(True)
    svc.load(_boxes((0, 6, 60), tmp_path))            # two overlapping boxes and one apart
    svc.move_pieces([2], [0, 0, 5])
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    svc.undo()
    svc.undo()                                         # both steps above are now trimmed
    assert svc.current.shells.built() == []
    res = svc.merge_pieces([0, 1])
    assert res["success"] and svc.history[-1]["bodies_after"] == 1
    assert len(svc.shells) == 2
    svc.undo()
    assert len(svc.shells) == 3 and svc.current.shells.built() == []
    assert svc.isolate_pieces([0])["success"] and len(svc.shells) == 0
    svc.undo()
    res = svc.optimize_pieces([0], 0.5)
    assert res["success"] and len(svc.shells) == 3


def test_the_pieces_panel_is_worked_out_once_per_geometry(textured):
    svc = _service(True)
    loaded = svc.load(textured)["shells"]
    summary = svc.current.shells.summary
    assert summary is not None and [e["faces"] for e in summary] == list(svc.current.shells.counts)
    assert [e["faces"] for e in loaded] == list(svc.current.shells.counts)
    # Reducing may first split large triangles (a geometry step of its own); the paint
    # step after it shares that step's pieces and so its summary, unchanged.
    painted = svc.reduce_colours(3, min_detail_mm=0)
    before = svc._states[-2]
    assert svc.current.shells is before.shells
    assert painted["shells"] == before.shells.summary
    painted["shells"][0]["faces"] = -1                 # a caller changing its copy changes nothing kept
    assert svc.current.shells.summary[0]["faces"] == before.shells.counts[0]


# ====================================================================== repeated cycles
def test_undo_and_redo_again_and_again_neither_drift_nor_grow(textured):
    svc = _service(True)
    svc.load(textured)
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    svc.set_size(60.0)
    svc.move_pieces([1], [2.0, 0.0, 0.0])
    svc.reduce_colours(3, min_detail_mm=0)
    svc.fill_colours([np.asarray(svc.mesh.vertices[5]).tolist()], 1)
    walks, sizes = [], []
    for _ in range(4):
        walk = []
        while len(svc._states) > 1:
            svc.undo()
            walk.append(fingerprint(svc))
        while svc._redo:
            svc.redo()
            walk.append(fingerprint(svc))
        walks.append(walk)
        sizes.append(svc.resident_bytes())
    assert all(w == walks[0] for w in walks[1:])
    assert all(s == sizes[0] for s in sizes[1:]), f"memory moved between identical cycles: {sizes}"


# ====================================================================== sharing
def test_paint_steps_still_share_the_geometry_they_paint(textured):
    svc = _service(True)
    svc.load(textured)
    svc.reduce_colours(3, min_detail_mm=0)
    svc.brush_colours([np.asarray(svc.mesh.vertices[0]).tolist()], 4.0, 2)
    svc.set_filament_colour(1, "#00ff00")
    paint = svc._states[-3:]
    base = svc._states[-4]
    for st in paint:
        assert st.mesh is base.mesh and st.shells is base.shells and st.uv is base.uv


def test_steps_that_leave_the_faces_alone_hold_one_copy_of_them(textured):
    svc = _service(True)
    svc.load(textured)
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    svc.set_size(50.0)
    svc.move_pieces([1], [1.0, 0.0, 0.0])
    svc.fix_scale(factor=2.0)
    faces = [st.mesh._data.data["faces"] for st in svc._states]
    assert all(f is faces[0] for f in faces), "an edit that kept the faces kept its own copy"
    assert svc.original._data.data["faces"] is faces[0]
    # Not made read-only: fast_simplification refuses a read-only buffer, and Simplify
    # would quietly fall back to another simplifier with a different result.
    assert svc.mesh.faces.flags.writeable
    from engine.mesh_reducer import reduce_mesh
    alone = trimesh.Trimesh(np.array(svc.mesh.vertices), np.array(svc.mesh.faces), process=False)
    expected = reduce_mesh(alone, target_factor=0.5)[1]["method_used"]
    assert svc.simplify(0.5)["info"]["method_used"] == expected == "fast_simplification"
    assert svc.mesh._data.data["faces"] is not faces[0]
    # ...and each step still has its own vertices where they moved.
    assert len({id(st.mesh._data.data["vertices"]) for st in svc._states}) == len(svc._states)


def test_separating_pieces_keeps_the_faces_of_each_in_order(monkeypatch):
    """Whatever order the groups' faces are listed in: trimesh's sort promises none, and
    which one comes out depends on the numpy build and the processor."""
    whole = trimesh.util.concatenate(_parts())
    real = trimesh.graph.connected_components
    for shuffle in (lambda g: np.asarray(g), lambda g: np.sort(g)[::-1], lambda g: np.roll(np.sort(g), 7)):
        monkeypatch.setattr(trimesh.graph, "connected_components",
                            lambda *a, **k: [shuffle(g) for g in real(*a, **k)])
        mesh, _, shells, order = _service(True)._prepare(whole.copy())
        assert np.array_equal(order, np.arange(len(whole.faces)))      # biggest first already
        assert _bytes(mesh.faces) == _bytes(whole.faces)
        assert [len(s.faces) for s in shells] == [len(p.faces) for p in _parts()]


def test_faces_separated_again_after_an_undo_are_still_one_copy(textured):
    """Simplify makes other faces the last ones prepared, so the resize after its undo
    separates the first ones afresh, and must come to the same order."""
    svc = _service(True)
    svc.load(textured)
    svc.simplify(0.5)
    svc.undo()
    svc.set_size(50.0)
    first, resized = svc._states
    assert resized.mesh._data.data["faces"] is first.mesh._data.data["faces"]
    assert resized.uv is first.uv
    svc.revert()
    assert svc.mesh._data.data["faces"] is first.mesh._data.data["faces"]


def test_sharing_is_by_bytes_not_by_value():
    """Sharing is by bytes, not by value: an array that merely compares equal is not
    handed to another step."""
    a = trimesh.Trimesh([[0.0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]], process=False)
    b = trimesh.Trimesh([[-0.0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]], process=False)
    assert S.share_arrays(b, a) == b.faces.nbytes                     # faces are the same bytes
    assert b._data.data["faces"] is a._data.data["faces"]
    assert b._data.data["vertices"] is not a._data.data["vertices"]   # -0.0 is not 0.0 here
    assert np.signbit(b.vertices[0, 0])


# ====================================================================== what is held
def test_old_steps_hold_only_their_arrays_and_the_current_one_only_the_small_answers(textured):
    svc = _service(True)
    svc.load(textured)
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    svc.move_pieces([1], [1.0, 0.0, 0.0])
    svc.reduce_colours(3, min_detail_mm=0)
    svc.fill_colours([np.asarray(svc.mesh.vertices[5]).tolist()], 1)
    svc.undo()
    current = svc.current
    for st in svc._states + svc._redo:
        assert st.shells.built() == []
        if st.mesh is not current.mesh:
            assert st.mesh._cache.cache == {}
            assert st.mesh.ray._cache.cache == {}
    allowed = set(KEEP_CACHE) | {c for k in KEEP_CACHE for c in S.CACHE_COMPANIONS.get(k, ())}
    assert set(current.mesh._cache.cache) <= allowed
    assert svc.original._cache.cache == {}


def test_held_memory_drops_and_is_the_figure_the_resource_monitor_shows(textured):
    sizes = {}
    for trim in (False, True):
        svc = _service(trim)
        svc.load(textured)
        svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
        svc.set_size(60.0)
        svc.move_pieces([1], [2.0, 0.0, 0.0])
        svc.reduce_colours(3, min_detail_mm=0)
        sizes[trim] = svc.resident_bytes()
        assert R.model_footprint(svc)["bytes"] == sizes[trim]
    assert sizes[True] < sizes[False] / 3, sizes


def test_an_array_two_steps_share_is_counted_once(textured):
    svc = _service(True)
    svc.load(textured)
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    shared = svc.mesh._data.data["faces"]
    assert svc._states[0].mesh._data.data["faces"] is shared
    together = svc.resident_bytes()
    svc.current.mesh._data.data["faces"] = trimesh.caching.tracked_array(np.array(shared))
    assert svc.resident_bytes() - together == shared.nbytes


def test_every_paint_layer_and_the_pieces_built_right_now_are_counted(textured):
    svc = _service(True)
    svc.load(textured)
    svc.reduce_colours(3, min_detail_mm=0)
    svc.brush_colours([np.asarray(svc.mesh.vertices[0]).tolist()], 4.0, 2)
    without = svc.resident_bytes()
    pieces = list(svc.shells)                                     # build them
    assert svc.resident_bytes() > without + sum(p.vertices.nbytes + p.faces.nbytes for p in pieces) - 1
    layers = svc.current.paint
    assert all(key in layers for key in ("slots", "swatch", "auto", "hand"))


# ====================================================================== closing
def test_closing_lets_go_of_every_cache(textured):
    svc = _service(True)
    svc.load(textured)
    svc.reduce_colours(3, min_detail_mm=0)
    svc.brush_colours([np.asarray(svc.mesh.vertices[0]).tolist()], 4.0, 2,
                      only={"hue": [0, 360]})                   # the brush tree and the hue table
    svc.snapshot("iso", 256)
    assert svc._centre_cache is not None and svc._hsv_cache is not None and svc._snapshot_cache is not None
    svc.clear()
    assert svc._preview_cache == {}
    for name in ("_own_cache", "_hsv_cache", "_centre_cache", "_snapshot_cache", "_original_maps"):
        assert getattr(svc, name) is None, name
    assert svc.resident_bytes() == 0


def test_the_demo_does_not_inherit_the_last_files_textures_for_revert(textured):
    svc = _service(True)
    svc.load(textured)
    assert svc.materials.has_textures()
    svc.load_demo()
    svc.revert()
    assert not svc.materials.has_textures()
    assert all(v is None for v in svc._original_maps.values())


# ====================================================================== trimesh's cache
PROPERTIES = ("face_adjacency", "face_adjacency_edges", "face_adjacency_angles", "face_adjacency_span",
              "is_winding_consistent", "is_watertight", "edges_face", "edges_unique",
              "edges_unique_inverse", "faces_unique_edges", "body_count", "area_faces", "face_normals",
              "volume", "center_mass", "extents", "bounds", "euler_number", "triangles_center",
              "vertex_normals", "principal_inertia_vectors", "facets_origin", "symmetry_axis")


def _value(mesh, name):
    v = getattr(mesh, name)
    return v.tobytes() if isinstance(v, np.ndarray) else repr(v)


@pytest.mark.parametrize("keep", [KEEP_CACHE, frozenset()] + [frozenset({k}) for k in S.CACHE_COMPANIONS])
def test_every_answer_after_a_trim_is_the_answer_before_it(keep):
    """Trimming to any kept set, then asking every question again, answers as a fresh mesh does."""
    fresh = trimesh.creation.icosphere(subdivisions=2, radius=5.0)
    work = fresh.copy()
    expected = {name: _value(fresh, name) for name in PROPERTIES}
    for name in PROPERTIES:
        getattr(work, name)
    trim_mesh_cache(work, keep)
    assert {name: _value(work, name) for name in PROPERTIES} == expected


def test_every_cache_entry_trimesh_writes_on_the_side_has_its_companion_listed():
    """
    A property that leaves a second answer in the cache, read back without being
    recomputed, must be listed in CACHE_COMPANIONS — read here from the trimesh
    actually installed, so an upgrade that adds one fails this test, not a stroke.
    """
    source = inspect.getsource(trimesh.base)
    missing = []
    for match in re.finditer(r"def (\w+)\(self[^\n]*\n((?:[ \t]{8}.*\n|[ \t]*\n)*)", source):
        name, body = match.group(1), match.group(2)
        if not isinstance(getattr(trimesh.Trimesh, name, None), property):
            continue
        for side in re.findall(r'self\._cache\[\s*"(\w+)"\s*\]\s*=', body):
            if side != name and side not in S.CACHE_COMPANIONS.get(name, ()):
                missing.append(f"{name} -> {side}")
    assert not missing, missing


@pytest.mark.parametrize("ext", ["stl", "obj", "glb", "ply"])
def test_no_loader_leaves_anything_in_the_cache_that_cannot_be_worked_out_again(ext, tmp_path):
    """
    Trimming relies on trimesh's cache holding only derived data. A file's own normals
    would be the exception, so: whatever a loaded single-piece model carries there must
    be exactly what the mesh's own triangles give.
    """
    mesh = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
    path = tmp_path / f"ball.{ext}"
    mesh.export(path)
    svc = MeshService(log=lambda m, level="info": None, autosave=False)
    svc.lean_history = False
    svc.load(str(path))
    held = dict(svc.mesh._cache.cache)
    fresh = trimesh.Trimesh(np.array(svc.mesh.vertices), np.array(svc.mesh.faces), process=False)
    for key, value in held.items():
        if isinstance(getattr(trimesh.Trimesh, key, None), property):
            again = getattr(fresh, key)
        else:                       # written on the side by another property; ask that one
            parent = next(p for p, sides in S.CACHE_COMPANIONS.items() if key in sides)
            getattr(fresh, parent)
            again = fresh._cache.cache[key]
        assert _same(value, again), key


def _same(a, b) -> bool:
    """Exactly equal, for anything trimesh keeps in its cache."""
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        a, b = np.asarray(a), np.asarray(b)
        return a.shape == b.shape and a.dtype == b.dtype and a.tobytes() == b.tobytes()
    if hasattr(a, "nnz"):                                       # a sparse matrix
        return a.shape == b.shape and (a != b).nnz == 0
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if hasattr(a, "__dict__") and type(a) is type(b):          # mass properties and the like
        return _same(vars(a), vars(b))
    return a == b


def _arrays(svc) -> dict:
    """The bytes of every array every step holds, by step and name."""
    out = {}
    for st in svc._states + svc._redo + [types.SimpleNamespace(id="original", mesh=svc.original, uv=None,
                                                                 rgb=None, paint=None)]:
        out[(st.id, "vertices")] = _bytes(st.mesh.vertices)
        out[(st.id, "faces")] = _bytes(st.mesh.faces)
        out[(st.id, "uv")] = _bytes(st.uv)
        out[(st.id, "rgb")] = _bytes(st.rgb)
        out[(st.id, "paint")] = _paint(st.paint)
    return out


def test_no_operation_writes_into_an_array_an_earlier_step_shares(textured, tmp_path):
    """
    Sharing is only safe because nothing edits a committed step's arrays in place.
    Run every kind of operation from a step whose faces are shared with three others
    and with the original, and check no earlier step's bytes moved.
    """
    svc = _service(True)
    svc.load(textured)
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    svc.set_size(70.0)
    svc.move_pieces([1], [2.0, 0.0, 0.0])
    before = _arrays(svc)
    tip = svc.current.id
    point = np.asarray(svc.mesh.vertices[3]).tolist()
    calls = (lambda: svc.repair(), lambda: svc.fix_slivers(), lambda: svc.thicken_walls(3.0),
             lambda: svc.simplify(0.6), lambda: svc.retopo(500, "quadric"), lambda: svc.wall_check(),
             lambda: svc.printability("", "fdm"), lambda: svc.measure_ring(), lambda: svc.snapshot("top", 256),
             lambda: svc.reduce_colours(3, min_detail_mm=0), lambda: svc.brush_colours([point], 3.0, 1),
             lambda: svc.fill_colours([point], 2), lambda: svc.tidy_colours(0.5),
             lambda: svc.merge_pieces([0, 1]), lambda: svc.optimize_pieces([2], 0.5),
             lambda: svc.remove_shells([2]), lambda: svc.fix_scale("cm"),
             lambda: svc.export_model(str(tmp_path / "x.3mf"), "3mf"),
             lambda: svc.export_model(str(tmp_path / "x.glb"), "glb"),
             lambda: svc.export_model(str(tmp_path / "q.obj"), "obj_quads"),
             lambda: svc.analyze(), lambda: svc.revert())
    for call in calls:
        try:
            call()
        except S.ServiceError:
            pass                    # a refusal in words is fine
        while svc.current.id != tip and len(svc._states) > 1 and svc.current.id > tip:
            svc.undo()
        after = _arrays(svc)
        moved = [key for key, value in before.items() if key in after and after[key] != value]
        assert not moved, f"{moved} changed in place"
