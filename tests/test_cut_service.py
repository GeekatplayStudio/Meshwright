"""
Cut and flat bottom, as the window and MCP use them: the model cut by a plane into
closed parts, texture, colours and filament paint carried, one Undo step each.
"""
import numpy as np
import pytest
import trimesh
from PIL import Image

from engine.service import MeshService, ServiceError


def _ball(textured=True):
    mesh = trimesh.creation.icosphere(subdivisions=4, radius=10.0)
    mesh.apply_translation([0, 0, 10])          # standing on z = 0
    svc = MeshService(autosave=False)
    uv = None
    if textured:
        from engine.texture import unwrap_corner_uv
        uv, _ = unwrap_corner_uv(mesh)
        svc.materials.set_material_maps({"albedo": Image.new("RGB", (256, 256), (180, 60, 40))})
    svc._commit(mesh, "init", guard=False, uv=uv)
    return svc


def test_a_cut_makes_two_closed_pieces_and_undo_puts_it_back():
    svc = _ball()
    volume = svc.current.mesh.volume
    preview = svc.cut_preview((0, 0, 1), 12.0)
    assert preview["length_mm"] == pytest.approx(20.0) and preview["offset_mm"] == 12.0
    res = svc.cut_plane((0, 0, 1), 12.0)
    assert res["success"], res
    st = svc.current
    assert len(st.shells) == 2
    assert all(shell.is_watertight for shell in st.shells)
    assert st.mesh.volume == pytest.approx(volume, rel=1e-9)
    assert st.uv is not None and len(st.uv) == len(st.mesh.faces)
    cut = res["cut"]
    assert cut["keep"] == "both" and cut["gap_mm"] == 5.0 and cut["outlines"] == 1
    assert cut["area_mm2"] == pytest.approx(preview["area_mm2"], rel=1e-6)
    # The upper piece moved 5 mm up: a gap between the two.
    tops = sorted(shell.bounds[:, 2].tolist() for shell in st.shells)
    assert tops[0][1] == pytest.approx(12.0) and tops[1][0] == pytest.approx(17.0)
    svc.undo()
    assert not svc.current.shells or len(svc.current.shells) <= 1
    assert svc.current.mesh.volume == pytest.approx(volume)


def test_a_flat_bottom_stands_on_its_contact_area():
    svc = _ball(textured=False)
    res = svc.cut_flat_bottom(2.0)
    assert res["success"], res
    mesh = svc.current.mesh
    assert mesh.is_watertight and mesh.body_count == 1
    assert mesh.bounds[0, 2] == pytest.approx(2.0)
    # A circle through a sphere 8 mm from its centre: r^2 = 100 - 64.
    assert 0.95 * np.pi * 36 < res["cut"]["area_mm2"] < np.pi * 36
    assert res["cut"]["height_mm"] == 2.0
    flat = mesh.face_normals[:, 2] < -0.999
    assert mesh.area_faces[flat].sum() == pytest.approx(res["cut"]["area_mm2"], abs=1e-3)   # said to 3 places


def test_filament_paint_and_colours_follow_the_cut():
    svc = _ball(textured=False)
    mesh = svc.current.mesh
    svc.current.rgb = np.where((mesh.triangles_center[:, 0] > 0)[:, None], [220, 30, 30], [30, 30, 220]).astype(np.uint8)
    assert svc.reduce_colours(2, min_detail_mm=0)["success"]
    res = svc.cut_plane((1, 0, 0), 15.0, keep="below")
    assert res["success"]
    st = svc.current
    paint = st.paint
    assert paint is not None and len(paint["slots"]) == len(st.mesh.faces)
    assert set(np.unique(paint["slots"])) <= {1, 2} and len(paint["palette"]) == 2
    assert st.rgb is not None and len(st.rgb) == len(st.mesh.faces)
    assert st.mesh.bounds[1, 0] == pytest.approx(5.0)


def test_cut_refusals_are_plain():
    svc = _ball()
    with pytest.raises(ServiceError, match="must pass through the model"):
        svc.cut_plane((0, 0, 1), 0.0)
    with pytest.raises(ServiceError, match="needs a direction"):
        svc.cut_plane((0, 0, 0), 5.0)
    with pytest.raises(ServiceError, match="height between 0 and"):
        svc.cut_flat_bottom(25.0)
    holed = MeshService(autosave=False)
    ball = trimesh.creation.icosphere(subdivisions=3, radius=10.0)
    ball.update_faces(np.abs(ball.triangles_center[:, 2]) > 0.8)
    holed._commit(ball, "init", guard=False, uv=None)
    with pytest.raises(ServiceError, match="open where the cut goes.*Nothing was changed"):
        holed.cut_plane((0, 0, 1), 10.3)


def test_the_window_and_mcp_offer_it():
    import json
    pytest.importorskip("mcp")
    from tests.test_mcp_server import _session

    tools = _session(lambda c: c.list_tools())
    names = {t.name for t in tools.tools}
    assert {"cut_plane", "cut_flat_bottom", "cut_preview"} <= names
    from app import AppApi
    for name in ("cut_plane", "cut_flat_bottom", "cut_preview"):
        assert callable(getattr(AppApi, name))
    json.dumps(_ball().cut_plane((0, 0, 1), 10.0)["cut"])     # plain JSON, nothing numpy
