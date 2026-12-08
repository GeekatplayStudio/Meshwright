"""
Weld selected, as the window and MCP use it: loose pieces become one, carrying their
texture, colours and filament paint, as one Undo step.
"""
import numpy as np
import pytest
import trimesh
from PIL import Image

from engine.service import MeshService, ServiceError


def _two_pieces(gap=0.3, textured=True):
    """A body and a small loose detail `gap` mm off its side, as one textured model."""
    body = trimesh.creation.icosphere(subdivisions=4, radius=10.0)
    detail = trimesh.creation.icosphere(subdivisions=3, radius=2.0)
    detail.apply_translation([12.0 + gap, 0, 0])
    mesh = trimesh.util.concatenate([body, detail])
    svc = MeshService(autosave=False)
    uv = None
    if textured:
        from engine.texture import unwrap_corner_uv
        uv, _ = unwrap_corner_uv(mesh)
        svc.materials.set_material_maps({"albedo": Image.new("RGB", (256, 256), (180, 60, 40))})
    svc._commit(mesh, "init", guard=False, uv=uv)
    return svc


def test_a_loose_detail_is_welded_on_and_undo_takes_it_off():
    svc = _two_pieces()
    assert len(svc.current.shells) == 2
    big = int(np.argmax(svc.current.shells.counts))
    res = svc.weld_pieces([0, 1])
    assert res["success"], res
    st = svc.current
    assert not st.shells or len(st.shells) <= 1            # one piece now
    assert st.mesh.is_watertight and st.mesh.body_count == 1
    assert st.uv is not None and len(st.uv) == len(st.mesh.faces)
    weld = res["weld"]
    assert weld["into"] == big and weld["diameter_mm"] == pytest.approx(1.2)
    spot = weld["pieces"][0]["spots"][0]
    assert 0.9 < spot["width_mm"] < 1.5
    svc.undo()
    assert len(svc.current.shells) == 2


def test_move_closer_and_more_spots():
    svc = _two_pieces(gap=3.0)
    res = svc.weld_pieces([0, 1], mode="move", spots=2)
    entry = res["weld"]["pieces"][0]
    assert entry["moved_mm"] > 2.5 and 1 <= len(entry["spots"]) <= 2
    assert svc.current.mesh.body_count == 1


def test_filament_paint_follows_the_weld():
    svc = _two_pieces(textured=False)
    mesh = svc.current.mesh
    rgba = np.full((len(mesh.faces), 4), 255, np.uint8)
    rgba[:, :3] = np.where((mesh.triangles_center[:, 0] > 11)[:, None], [220, 30, 30], [30, 30, 220])
    svc.current.rgb = rgba[:, :3].copy()
    assert svc.reduce_colours(2, min_detail_mm=0)["success"]
    res = svc.weld_pieces([0, 1])
    assert res["success"]
    paint = svc.current.paint
    assert paint is not None and len(paint["slots"]) == len(svc.current.mesh.faces)
    assert set(np.unique(paint["slots"])) <= {1, 2} and len(paint["palette"]) == 2


def test_weld_refusals_are_plain():
    svc = _two_pieces()
    with pytest.raises(ServiceError, match="two pieces"):
        svc.weld_pieces([0])
    with pytest.raises(ServiceError, match="would not print"):
        svc.weld_pieces([0, 1], diameter_mm=0.3)
    far = _two_pieces(gap=30.0)
    with pytest.raises(ServiceError, match="Nothing was changed"):
        far.weld_pieces([0, 1])
    assert len(far.current.shells) == 2


def test_a_wafer_thin_detail_is_attached_but_called_out():
    body = trimesh.creation.box(extents=[20, 20, 20])
    flake = trimesh.creation.box(extents=[4, 4, 0.1])
    flake.apply_translation([0, 0, 10.05 + 0.02])
    svc = MeshService(autosave=False)
    svc._commit(trimesh.util.concatenate([body, flake]), "init", guard=False, uv=None)
    res = svc.weld_pieces([0, 1], diameter_mm=0.8)
    assert res["success"], res
    assert any("thinner than a 0.4 mm nozzle" in n for n in res["weld"]["notes"])


def test_the_window_and_mcp_offer_it():
    import json
    pytest.importorskip("mcp")
    from tests.test_mcp_server import _session

    tools = _session(lambda c: c.list_tools())
    assert "weld_pieces" in {t.name for t in tools.tools}
    from app import AppApi
    assert callable(getattr(AppApi, "weld_pieces"))
    json.dumps(_two_pieces().weld_pieces([0, 1])["weld"])     # plain JSON, nothing numpy


def test_the_biggest_piece_is_the_largest_not_the_densest():
    slab = trimesh.creation.box(extents=[50, 30, 8])                     # 12 triangles
    pin = trimesh.creation.cylinder(radius=1.0, height=24, sections=48)  # many more
    pin.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))
    pin.apply_translation([0, 0, 4 + 1.0 + 0.3])
    svc = MeshService(autosave=False)
    svc._commit(trimesh.util.concatenate([pin, slab]), "init", guard=False, uv=None)
    slab_index = int(np.argmin(svc.current.shells.counts))
    res = svc.weld_pieces([0, 1])
    assert res["success"] and res["weld"]["into"] == slab_index
