"""
An edit that keeps every face and only moves corners (a move, a resize, a layout, a
turn) reuses what the step before worked out from the faces alone: the pieces, the
faces-only half of the analysis, and the display copy. These tests hold the shortcut
to giving exactly what the long way gives (2.5.4).
"""
import json

import numpy as np
import pytest
import trimesh

from engine import mesh_analysis as MA
from engine import preview as PV
from engine.service import MeshService


def _quiet(**kw):
    return MeshService(log=lambda m, level="info": None, autosave=False, **kw)


def _four(sub=3):
    parts = []
    for sx, r in ((0, 30), (90, 20), (150, 12), (190, 12)):
        p = trimesh.creation.icosphere(sub, r)
        p.apply_translation([sx, 0, r])
        parts.append(p)
    return trimesh.util.concatenate(parts)


def _broken_models():
    yield trimesh.creation.icosphere(3, 20.0)
    b = trimesh.creation.box(extents=(10, 20, 30))
    b2 = b.copy()
    b2.apply_translation([40, 0, 0])
    b2.invert()
    yield trimesh.util.concatenate([b, trimesh.creation.icosphere(2, 8.0), b2])          # a piece inside out
    m = trimesh.creation.icosphere(3, 10.0)
    yield trimesh.Trimesh(m.vertices, m.faces[5:], process=False)                       # holes
    f = m.faces.copy()
    f[:40] = f[:40, ::-1]
    yield trimesh.Trimesh(m.vertices, f, process=False)                                 # faces turned
    box = trimesh.creation.box()
    yield trimesh.Trimesh(np.vstack([box.vertices, [[5, 5, 5]], box.vertices[:2]]),
                          np.vstack([box.faces, box.faces[:2], [[0, 1, 2]]]), process=False)   # duplicates, stray corners


def _dump(x):
    return json.dumps(x, sort_keys=True, default=str)


# ------------------------------------------------------------------ the analysis
@pytest.mark.parametrize("index", range(5))
def test_the_analysis_with_the_faces_only_half_reused_is_the_same(index):
    mesh = list(_broken_models())[index]
    topo = MA.topology(mesh.copy())
    moved = mesh.copy()
    turn = trimesh.transformations.rotation_matrix(0.7, [0.3, 1, 0.2])
    turn[:3, 3] = [12, -4, 30]
    moved.apply_transform(turn)
    scaled = mesh.copy()
    scaled.apply_scale(2.5)
    for m in (mesh, moved, scaled):
        assert _dump(MA.analyze_mesh(m.copy(), "x.stl", topo=topo)) == _dump(MA.analyze_mesh(m.copy(), "x.stl"))


def test_the_fingerprint_follows_the_faces_not_the_corners():
    mesh = trimesh.creation.icosphere(2, 10.0)
    moved = mesh.copy()
    moved.apply_translation([5, 0, 0])
    assert MA.faces_print(mesh) == MA.faces_print(moved)
    turned = trimesh.Trimesh(mesh.vertices, mesh.faces[:, ::-1], process=False)
    assert MA.faces_print(mesh) != MA.faces_print(turned)
    extra = trimesh.Trimesh(np.vstack([mesh.vertices, [[0, 0, 0]]]), mesh.faces, process=False)
    assert MA.faces_print(mesh) != MA.faces_print(extra)


# ------------------------------------------------------------------ the service
def _steps(svc):
    return [lambda: svc.move_pieces([1], [5, 3, 0]), lambda: svc.set_size(300),
            lambda: svc.fix_scale("", 0.5), lambda: svc.lay_out("", [256, 256, 256], 5),
            lambda: svc.undo(), lambda: svc.redo()]


def _run(fast: bool):
    svc = _quiet()
    try:
        svc.file_path = "four.stl"
        svc._commit(_four(), "load", guard=False)
        seen = []
        for step in _steps(svc):
            if not fast:
                svc._topo_cache = None
            assert step()["success"]
            st = svc.current
            seen.append(_dump({"analysis": st.analysis, "shells": svc._shell_summary(st),
                               "counts": list(st.shells.counts),
                               "v": np.round(np.asarray(st.mesh.vertices), 6).tolist()}))
        return seen
    finally:
        svc.close()


def test_moves_resizes_and_layouts_give_what_the_long_way_gives():
    assert _run(fast=True) == _run(fast=False)


def test_the_pieces_panel_without_building_a_piece_is_the_built_one():
    svc = _quiet()
    try:
        svc.file_path = "four.stl"
        svc._commit(_four(), "load", guard=False)
        st = svc.current
        quick = svc._summary_of(st.mesh, st.shells, MA.topology(st.mesh))
        st.shells.summary = None
        assert quick == svc._shell_summary(st)
    finally:
        svc.close()


def test_a_new_file_or_a_dropped_cache_starts_again():
    svc = _quiet()
    try:
        svc.file_path = "four.stl"
        svc._commit(_four(), "load", guard=False)
        assert svc._topo_cache is not None and svc._topo_for(svc.current.mesh) is not None
        assert svc._topo_for(trimesh.creation.box()) is None
        svc._drop_caches()
        assert svc._topo_cache is None
    finally:
        svc.close()


# ------------------------------------------------------------------ the display copy
def _decimating(svc):
    svc.preview_max_faces = 4000                       # so the display copy is a reduced one
    svc.file_path = "four.stl"
    svc._commit(_four(4), "load", guard=False)
    svc._build_preview(svc.current)
    counts = list(svc.current.shells.counts)
    key = PV.display_key(svc.preview_max_faces, counts, svc.preview_detail)
    base = svc._displays[(svc.current.gid, key)]["base"]
    if not base["reduce_now"]:
        pytest.skip("display decimation is not available here")
    return key, base


def test_a_moved_piece_moves_in_the_display_copy_and_nothing_else_does():
    svc = _quiet()
    try:
        key, before = _decimating(svc)
        svc.move_pieces([1], [5, 3, 0])
        after = svc._displays[(svc.current.gid, key)]["base"]
        assert after["faces"] is before["faces"]
        runs = np.concatenate([[0], np.cumsum(before["shell_face_counts"])])
        moved = np.unique(np.asarray(before["faces"])[runs[1]:runs[2]])
        old_v = np.asarray(before["vertices"], np.float64)
        new_v = np.asarray(after["vertices"], np.float64)
        np.testing.assert_allclose(new_v[moved], old_v[moved] + [5, 3, 0], atol=1e-4)
        rest = np.setdiff1d(np.arange(len(old_v)), moved)
        np.testing.assert_array_equal(new_v[rest], old_v[rest])
    finally:
        svc.close()


def test_corners_that_did_not_move_as_one_solid_get_a_new_display_copy():
    svc = _quiet()
    try:
        key, _ = _decimating(svc)
        source = svc.current
        v = np.array(source.mesh.vertices)
        v[:, 2] += np.sin(v[:, 0])                    # a bend, not a move: same faces
        svc._commit(trimesh.Trimesh(v, source.mesh.faces, process=False), "bend", guard=False, uv=source.uv)
        target = svc.current
        svc._displays.pop((target.gid, key), None)    # the one built for the window just now
        svc._carry_display(source, target)
        assert (target.gid, key) not in svc._displays, "a bend must not reuse the old copy"
    finally:
        svc.close()


# ------------------------------------------------------------------ 2.5.4 review
def test_after_a_move_the_exporter_still_knows_the_model_is_closed():
    """The analysis leaves watertight and winding on the mesh for the exporter and the weld."""
    from engine import mesh_exporter as ME
    svc = _quiet()
    try:
        svc.file_path = "four.stl"
        svc._commit(_four(), "load", guard=False)
        svc.move_pieces([1], [5, 3, 0])
        known = ME._known(svc.current.mesh)
        assert known is not None and known["watertight"] is True and known["consistent"] is True
    finally:
        svc.close()


def test_the_quick_duplicate_corners_are_the_exact_ones():
    from engine.indexing import duplicate_mask, quantise
    rng = np.random.default_rng(3)
    for vertices in (trimesh.creation.icosphere(4, 25.0).vertices,
                     trimesh.creation.icosphere(4, 25.0).triangles.reshape(-1, 3),       # every corner three times or more
                     rng.normal(size=(5000, 3)) * 1e3 + 4e6):                          # far from the origin
        rows = quantise(np.asarray(vertices), 6)
        if rows is None:
            continue
        from engine.mesh_analysis import _duplicate_rows
        np.testing.assert_array_equal(_duplicate_rows(rows), duplicate_mask(rows))


def test_the_quick_sliver_test_is_trimeshs():
    from engine.mesh_analysis import _sliver_mask
    m = trimesh.creation.icosphere(3, 10.0)
    v = np.vstack([m.vertices, [[0, 0, 0], [10, 0, 0], [5, 0.08, 0], [5, 0.0873, 0], [5, 0.0, 0], [0, 0, 0]]])
    n = len(m.vertices)
    extra = [[n, n + 1, n + 2], [n, n + 1, n + 3], [n, n + 1, n + 4], [n, n + 5, n + 1]]   # thin, at the edge, flat, zero-length
    mesh = trimesh.Trimesh(v, np.vstack([m.faces, extra]), process=False)
    with np.errstate(all="ignore"):
        expected = mesh.face_angles.min(axis=1) < np.radians(1.0)
    np.testing.assert_array_equal(_sliver_mask(mesh), expected)


def test_more_than_two_hundred_pieces_give_what_the_long_way_gives():
    def run(fast):
        svc = _quiet()
        try:
            balls = []
            for i in range(230):
                b = trimesh.creation.icosphere(1, 2.0 + (i % 7) * 0.1)
                b.apply_translation([(i % 20) * 10, (i // 20) * 10, 3])
                balls.append(b)
            svc.file_path = "many.stl"
            svc._commit(trimesh.util.concatenate(balls), "load", guard=False)
            seen = []
            for step in (lambda: svc.move_pieces([3], [0, 0, 5]), lambda: svc.set_size(250)):
                if not fast:
                    svc._topo_cache = None
                assert step()["success"]
                st = svc.current
                seen.append(_dump({"a": st.analysis, "s": svc._shell_summary(st), "c": list(st.shells.counts)}))
            return seen
        finally:
            svc.close()
    assert run(True) == run(False)


def test_a_textured_model_carries_its_display_copy_with_its_texture_layout():
    from engine.texture.uv_unwrapper import unwrap_corner_uv
    svc = _quiet()
    try:
        svc.preview_max_faces = 4000
        mesh = _four(4)
        svc.file_path = "four.stl"
        svc._commit(mesh, "load", guard=False, uv=unwrap_corner_uv(mesh)[0])
        svc._build_preview(svc.current)
        key = PV.display_key(svc.preview_max_faces, list(svc.current.shells.counts), svc.preview_detail)
        before = svc._displays[(svc.current.gid, key)]["base"]
        if not before["reduce_now"] or before["split_uv"] is None:
            pytest.skip("display decimation with texture is not available here")
        svc.set_size(300)
        after = svc._displays[(svc.current.gid, key)]["base"]
        assert after["split_uv"] is before["split_uv"] and after["faces"] is before["faces"]
        factor = 300 / float(np.asarray(mesh.extents).max())
        np.testing.assert_allclose(np.asarray(after["vertices"]), np.asarray(before["vertices"]) * factor,
                                   rtol=1e-5, atol=1e-4)
    finally:
        svc.close()
