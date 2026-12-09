"""
The 2.5.3 review fixes in the engine: texture maps follow Undo and Redo, a model too
small to simplify is refused plainly, an empty file is refused without losing the
model open, removing pieces keeps texture rows as they were, a turn is an exact
rotation, and the model analysis counts edges correctly.
"""
import numpy as np
import pytest
import trimesh
from PIL import Image

from engine.service import MeshService, ServiceError
from engine.texture.uv_unwrapper import unwrap_corner_uv
from engine.validation import rotation_matrix


def _quiet():
    return MeshService(log=lambda m, level="info": None, autosave=False)


def _textured(svc, mesh, colour=(200, 40, 40)):
    corner_uv, _ = unwrap_corner_uv(mesh)
    svc.file_path = "model.stl"
    svc._commit(mesh, "load", guard=False, uv=corner_uv)
    svc.generate_pbr_textures(Image.new("RGB", (64, 64), colour))
    return svc.materials.maps["albedo"]


@pytest.fixture
def svc():
    s = _quiet()
    yield s
    s.close()


# ------------------------------------------------------------------ maps and undo
def test_undo_after_a_turn_and_a_rebake_puts_the_maps_back(svc):
    """A turn records the maps in use, so Undo past a later re-bake restores them."""
    first = _textured(svc, trimesh.creation.icosphere(subdivisions=3, radius=30.0))
    turn = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]], dtype=float)
    svc.rotate(turn.tolist())
    svc.simplify(0.5, rebake=True)
    assert svc.materials.maps["albedo"] is not first, "the re-bake should make new maps"

    svc.undo()
    assert svc.materials.maps["albedo"] is first


def test_generated_maps_survive_undo_of_an_unrelated_edit(svc):
    """Generate PBR replaces the maps in place: Undo of an earlier edit keeps the new set."""
    _textured(svc, trimesh.creation.icosphere(subdivisions=3, radius=30.0))
    svc.repair()
    svc.generate_pbr_textures(Image.new("RGB", (64, 64), (10, 200, 10)))
    generated = svc.materials.maps["albedo"]

    svc.undo()
    assert svc.materials.maps["albedo"] is generated
    svc.redo()
    assert svc.materials.maps["albedo"] is generated


# ------------------------------------------------------------------ simplify
def test_simplify_refuses_a_model_too_small_to_reduce(svc):
    svc.file_path = "tet.stl"
    svc._commit(trimesh.creation.box(extents=(10, 10, 10)), "load", guard=False)
    steps = len(svc._states)
    svc.current.mesh = trimesh.Trimesh(
        vertices=[[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]],
        faces=[[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    with pytest.raises(ServiceError, match="too few faces"):
        svc.simplify(0.5)
    assert len(svc._states) == steps, "a refused simplify must not add a step"


# ------------------------------------------------------------------ empty files
def test_an_empty_file_is_refused_and_the_open_model_stays(svc, tmp_path):
    good = tmp_path / "cube.stl"
    trimesh.creation.box(extents=(20, 20, 20)).export(good)
    svc.load(str(good))
    faces = len(svc.current.mesh.faces)

    empty = tmp_path / "empty.obj"
    empty.write_text("# nothing here\nv 0 0 0\nv 1 0 0\n")
    with pytest.raises(ServiceError, match="no triangles"):
        svc.load(str(empty))
    assert len(svc.current.mesh.faces) == faces


# ------------------------------------------------------------------ remove pieces
def test_removing_a_piece_keeps_each_kept_face_with_its_own_uv(svc):
    a = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
    b = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
    b.apply_translation([40, 0, 0])
    c = trimesh.creation.box(extents=(8, 8, 8))
    c.apply_translation([0, 40, 0])
    mesh = trimesh.util.concatenate([a, b, c])
    corner_uv, _ = unwrap_corner_uv(mesh)
    svc.file_path = "three.stl"
    svc._commit(mesh, "load", guard=False, uv=corner_uv)
    st = svc.current
    assert len(st.shells) == 3

    old_uv = np.asarray(st.uv).reshape(len(st.mesh.faces), -1)
    old_centres = np.round(st.mesh.triangles_center, 6)
    by_centre = {tuple(c): old_uv[i] for i, c in enumerate(old_centres)}

    svc.remove_shells([1])
    new = svc.current
    new_uv = np.asarray(new.uv).reshape(len(new.mesh.faces), -1)
    for i, centre in enumerate(np.round(new.mesh.triangles_center, 6)):
        np.testing.assert_array_equal(new_uv[i], by_centre[tuple(centre)])


# ------------------------------------------------------------------ rotation
def test_a_turn_is_an_exact_rotation():
    """A matrix a hair off (as typed in, or rounded in JSON) becomes the nearest rotation."""
    a = np.radians(30)
    r = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    r = np.round(r, 5) * 1.00002
    out = rotation_matrix(r.tolist())
    np.testing.assert_allclose(out @ out.T, np.eye(3), atol=1e-12)
    assert abs(np.linalg.det(out) - 1.0) < 1e-12
    np.testing.assert_allclose(out, r, atol=1e-4)


# ------------------------------------------------------------------ analysis
def test_edge_count_and_euler_match_trimesh():
    from engine.mesh_analysis import analyze_mesh
    mesh = trimesh.creation.torus(major_radius=20, minor_radius=5)
    stats = analyze_mesh(mesh)["stats"]
    assert stats["edge_count"] == len(mesh.edges_unique)
    assert stats["euler_number"] == mesh.euler_number == 0


# ------------------------------------------------------------------ plain errors
def test_a_report_that_cannot_be_written_says_so_plainly(svc, tmp_path):
    svc.file_path = "cube.stl"
    svc._commit(trimesh.creation.box(extents=(10, 10, 10)), "load", guard=False)
    import os, stat
    blocked = tmp_path / "report.json"
    blocked.write_text("{}")
    os.chmod(blocked, stat.S_IREAD)     # read-only: Windows refuses the write
    try:
        with pytest.raises(ServiceError, match="could not save report.json"):
            svc.export_report(str(blocked))
    finally:
        os.chmod(blocked, stat.S_IREAD | stat.S_IWRITE)


def test_the_window_words_a_file_error_without_errno():
    import app
    msg = app._plain_os_error(PermissionError(13, "Permission denied", "C:/x/model.stl"))
    assert "model.stl" in msg and "Errno" not in msg
    msg = app._plain_os_error(FileNotFoundError(2, "No such file", "C:/x/gone.obj"))
    assert "could not find gone.obj" in msg


# ------------------------------------------------------------------ colour review
def test_a_colour_range_reads_the_new_picture(svc):
    """Generate PBR replaces the picture without a step: hue ranges must see the new one."""
    _textured(svc, trimesh.creation.icosphere(subdivisions=3, radius=30.0), colour=(220, 30, 30))
    red_hue = float(np.median(svc._hsv(svc.current)[:, 0]))
    svc.generate_pbr_textures(Image.new("RGB", (64, 64), (30, 30, 220)))
    blue_hue = float(np.median(svc._hsv(svc.current)[:, 0]))
    assert abs(blue_hue - red_hue) > 60


@pytest.mark.parametrize("count", [7, 8, 16, 32])
def test_a_coloured_stl_reopens_in_its_own_colours(tmp_path, count):
    """The header holds seven colours; with more, none may be cut short or pull others to it."""
    from engine import colour_export as CE
    mesh = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
    rng = np.random.default_rng(count)
    palette = rng.integers(0, 256, (count, 3)).astype(np.uint8)
    slots = np.arange(len(mesh.faces)) % count
    path = str(tmp_path / f"c{count}.stl")
    CE.write_stl(mesh, palette[slots], path, palette_rgb=palette)
    back = CE.read_stl_colours(path)
    error = np.abs(back.astype(int) - palette[slots].astype(int)).max(axis=1)
    assert error.max() <= 7, "a colour was pulled to another filament"
    assert len(np.unique(back, axis=0)) == len(np.unique(palette, axis=0))
    listed = np.isin(slots, np.arange(min(count, 7)))
    assert (error[listed] == 0).all(), "the colours in the header come back exactly"


def test_a_step_whose_answer_fails_is_taken_back_out(svc, monkeypatch):
    svc.file_path = "cube.stl"
    svc._commit(trimesh.creation.box(extents=(10, 10, 10)), "load", guard=False)
    before, history = svc.current, len(svc.history)

    def broken(*a, **k):
        raise RuntimeError("preview failed")
    monkeypatch.setattr(svc, "_result", broken)
    with pytest.raises(RuntimeError):
        svc._commit(trimesh.creation.box(extents=(20, 10, 10)), "set_size", guard=False)
    assert svc.current is before and len(svc.history) == history
