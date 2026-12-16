"""engine/cut.py: a plane cut closes both parts and leaves every uncut face as it was."""
import numpy as np
import pytest
import trimesh

from engine import cut as CUT


def _parts(out):
    """Each kept part as its own trimesh."""
    meshes = []
    for p in np.unique(out["part"]):
        rows = out["part"] == p
        m = trimesh.Trimesh(out["vertices"], out["faces"][rows], process=False)
        m.remove_unreferenced_vertices()
        meshes.append(m)
    return meshes


@pytest.fixture
def ball():
    return trimesh.creation.icosphere(subdivisions=3, radius=10.0)


def test_both_parts_are_closed_and_hold_the_whole_volume(ball):
    out = CUT.cut(ball.vertices, ball.faces, [0, 0, 2.5], [0, 0, 1], gap=5.0)
    lower, upper = _parts(out)
    assert lower.is_watertight and upper.is_watertight
    assert lower.is_winding_consistent and upper.is_winding_consistent
    assert lower.volume > 0 and upper.volume > 0, "both face outwards"
    assert lower.volume + upper.volume == pytest.approx(ball.volume, rel=1e-9)
    # The upper part is moved 5 mm up: nothing of it below the plane + 5.
    assert upper.bounds[0, 2] == pytest.approx(7.5, abs=1e-9)
    assert lower.bounds[1, 2] == pytest.approx(2.5, abs=1e-9)
    # The cap is the circle the plane cuts: r^2 = 100 - 2.5^2, as a polygon a little under it.
    circle = np.pi * (100 - 2.5 ** 2)
    below, above = out["info"]["cap_area"]
    assert below == pytest.approx(above, rel=1e-12)
    assert 0.97 * circle < below < circle
    assert CUT.section_area(ball.vertices, ball.faces, [0, 0, 2.5], [0, 0, 1]) == pytest.approx(below, rel=1e-9)
    assert out["info"]["loops"] == 1


def test_faces_the_plane_misses_are_kept_exactly(ball):
    rng = np.random.default_rng(1)
    uv = rng.random((len(ball.faces), 3, 2)).astype(np.float32)
    rgb = rng.integers(0, 255, (len(ball.faces), 3)).astype(np.uint8)
    slots = rng.integers(1, 5, len(ball.faces)).astype(np.uint8)
    out = CUT.cut(ball.vertices, ball.faces, [0, 0, -1.0], [0, 0, 1], keep="below", corner_uv=uv,
                  face_values={"rgb": rgb, "slots": slots})
    src = out["source"]
    d = ball.vertices[ball.faces][:, :, 2] + 1.0
    untouched = np.flatnonzero((d < 0).all(axis=1))
    kept = np.isin(src, untouched)
    # Each untouched face below appears once, with its own corners, uv, colour and slot.
    assert np.array_equal(np.sort(src[kept]), untouched)
    np.testing.assert_array_equal(out["vertices"][out["faces"][kept]], ball.vertices[ball.faces[src[kept]]])
    np.testing.assert_array_equal(out["corner_uv"][kept], uv[src[kept]])
    np.testing.assert_array_equal(out["face_values"]["rgb"][kept], rgb[src[kept]])
    np.testing.assert_array_equal(out["face_values"]["slots"][kept], slots[src[kept]])
    assert out["corner_uv"].dtype == np.float32 and out["face_values"]["slots"].dtype == np.uint8
    # A split face keeps its parent's colour; its new corners' uv lie on the parent's edges.
    split = (src >= 0) & ~kept
    assert split.any()
    np.testing.assert_array_equal(out["face_values"]["rgb"][split], rgb[src[split]])
    # The cap: one colour, one filament, all three corners at one texture point.
    cap = src == -1
    assert cap.any()
    assert len(np.unique(out["face_values"]["slots"][cap])) == 1
    assert np.ptp(out["corner_uv"][cap], axis=1).max() == 0
    # Only the lower part was kept, and it is closed.
    (lower,) = _parts(out)
    assert lower.is_watertight and lower.volume > 0
    assert set(np.unique(out["part"])) == {0}


def test_a_new_corner_takes_the_same_blend_of_texture_as_of_position():
    tri = trimesh.Trimesh([[0, 0, -1], [2, 0, 1], [0, 2, 1], [0, 0, 3]], [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
                          process=False)
    assert tri.volume > 0, "faces outwards"
    uv = np.array([[[0, 0], [0, 1], [1, 0]]] * 4, dtype=np.float64)   # vertex 0 at (0, 0), vertex 1 at (1, 0)
    out = CUT.cut(tri.vertices, tri.faces, [0, 0, 0], [0, 0, 1], keep="below", corner_uv=uv)
    # Face 0's edge 0-1 meets z = 0 halfway: (1, 0, 0), with uv halfway: (0.5, 0).
    rows = np.flatnonzero(out["source"] == 0)
    corners = out["vertices"][out["faces"][rows]].reshape(-1, 3)
    uvs = out["corner_uv"][rows].reshape(-1, 2)
    at = np.flatnonzero(np.all(np.isclose(corners, [1, 0, 0]), axis=1))
    assert len(at) and np.allclose(uvs[at], [0.5, 0])


def test_a_flat_bottom_cut_reports_its_contact_area_and_keeps_the_top():
    box = trimesh.creation.box([20, 10, 6])
    box.apply_translation([0, 0, 3])
    out = CUT.cut(box.vertices, box.faces, [0, 0, 1.0], [0, 0, 1], keep="above")
    (top,) = _parts(out)
    assert top.is_watertight and top.volume == pytest.approx(20 * 10 * 5)
    assert out["info"]["cap_area"][1] == pytest.approx(200.0)
    assert CUT.section_area(box.vertices, box.faces, [0, 0, 1.0], [0, 0, 1]) == pytest.approx(200.0)
    assert set(np.unique(out["part"])) == {1}


def test_a_ring_cut_across_gives_two_loops_and_a_washer_cut_across_a_hole():
    ring = trimesh.creation.annulus(r_min=4, r_max=8, height=4)   # a washer with a hole, z -2..2
    out = CUT.cut(ring.vertices, ring.faces, [0, 0, 0], [0, 0, 1], gap=3)
    lower, upper = _parts(out)
    assert lower.is_watertight and upper.is_watertight
    assert lower.volume + upper.volume == pytest.approx(ring.volume, rel=1e-9)
    # The cap is a washer: one outline with one hole.
    assert out["info"]["loops"] == 2
    assert lower.volume > 0 and upper.volume > 0
    # Across it, through the hole: two separate rings of outline, each closed.
    side = CUT.cut(ring.vertices, ring.faces, [0, 0, 0], [1, 0, 0], gap=3)
    a, b = _parts(side)
    assert a.is_watertight and b.is_watertight
    assert side["info"]["loops"] == 2
    assert a.volume + b.volume == pytest.approx(ring.volume, rel=1e-9)


def test_a_cut_through_corners_and_along_edges_makes_no_slivers():
    box = trimesh.creation.box([10, 10, 10])          # corners at +-5, a cut at z = 0 meets no corner
    diag = CUT.cut(box.vertices, box.faces, [0, 0, 0], [1, 1, 0], gap=2)   # through two vertical edges
    for part in _parts(diag):
        assert part.is_watertight and part.volume == pytest.approx(500.0)
        assert part.area_faces.min() > 1e-9
    # Subdivided, the box has corners and edges lying exactly in z = 0.
    fine = box.subdivide()
    assert (np.abs(fine.vertices[:, 2]) < 1e-12).any()
    level = CUT.cut(fine.vertices, fine.faces, [0, 0, 0], [0, 0, 1], gap=2)
    for part in _parts(level):
        assert part.is_watertight and part.volume == pytest.approx(500.0)
        assert part.area_faces.min() > 1e-9
    assert level["info"]["cap_area"] == pytest.approx([100.0, 100.0])
    # A plane lying on a face touches the model but does not pass through it.
    with pytest.raises(CUT.CutError, match="misses the model"):
        CUT.cut(box.vertices, box.faces, [0, 0, 5], [0, 0, 1])


def test_corners_stored_as_float32_at_a_round_height_are_cut_cleanly():
    """Model files store float32 corners: a level "exactly" 5 mm up is a few 1e-7 mm off a
    plane asked for there. It must be taken as on the plane, not split a hair from its end."""
    box = trimesh.creation.box([20, 20, 10]).subdivide().subdivide().subdivide()
    box.apply_translation([0.3, 0.7, -3.7])
    vertices = box.vertices.astype(np.float32).astype(np.float64)
    low = vertices[:, 2].min()
    out = CUT.cut(vertices, box.faces, [0, 0, low + 5.0], [0, 0, 1], gap=2)
    areas = np.linalg.norm(np.cross(*(out["vertices"][out["faces"][:, i]] - out["vertices"][out["faces"][:, 0]]
                                      for i in (1, 2))), axis=1) / 2
    assert areas.min() > 1e-9, "no sliver faces"
    assert out["info"]["faces_cut"] == 0, "the level lies in the plane: nothing to split"
    for part in _parts(out):
        assert part.is_watertight


def test_the_section_area_is_right_when_the_plane_passes_through_corners(ball):
    """The default place is the middle, where a symmetric model has corners and edges
    lying in the plane: the preview must say what the cut makes."""
    assert (np.abs(ball.vertices[:, 2]) < 1e-12).any()
    for normal in ([0, 0, 1], [1, 0, 0], [0, 1, 0], [0, 0, -1]):
        out = CUT.cut(ball.vertices, ball.faces, [0, 0, 0], normal, gap=2)
        area = CUT.section_area(ball.vertices, ball.faces, [0, 0, 0], normal)
        assert area == pytest.approx(out["info"]["cap_area"][0], rel=1e-9), normal
    fine = trimesh.creation.box([10, 10, 10]).subdivide()
    assert CUT.section_area(fine.vertices, fine.faces, [0, 0, 0], [0, 0, 1]) == pytest.approx(100.0)
    assert CUT.section_area(fine.vertices, fine.faces, [0, 0, 0], [1, 0, 0]) == pytest.approx(100.0)


def test_refusals_say_what_to_do(ball):
    with pytest.raises(CUT.CutError, match="misses the model"):
        CUT.cut(ball.vertices, ball.faces, [0, 0, 50], [0, 0, 1])
    with pytest.raises(CUT.CutError, match="needs a direction"):
        CUT.cut(ball.vertices, ball.faces, [0, 0, 0], [0, 0, 0])
    with pytest.raises(CUT.CutError, match="which part to keep"):
        CUT.cut(ball.vertices, ball.faces, [0, 0, 0], [0, 0, 1], keep="middle")
    holed = ball.copy()
    holed.update_faces(np.abs(holed.triangles_center[:, 2]) > 0.8)   # a band of faces round the middle gone
    with pytest.raises(CUT.CutError, match="open where the cut goes"):
        CUT.cut(holed.vertices, holed.faces, [0, 0, 0.3], [0, 0, 1])
    inside_out = ball.copy()
    inside_out.invert()
    with pytest.raises(CUT.CutError, match="faces inwards"):
        CUT.cut(inside_out.vertices, inside_out.faces, [0, 0, 0], [0, 0, 1])


# ------------------------------------------------------------------ a plane flush with a flat face
def _flush(limb_height=50):
    """A body, a limb hanging from its flat underside (z = 0), and a wall beside them crossing the same plane."""
    M = pytest.importorskip("manifold3d").Manifold
    solid = (M.cube((80, 50, 30), True).translate((0, 0, 15)) + M.cylinder(limb_height + 10, 8, 8, 48).translate((0, 0, -limb_height))
             + M.cube((8, 60, 80), True).translate((44, 0, 0)))
    return solid


def _as_mesh(solid):
    got = solid.to_mesh64()
    return trimesh.Trimesh(np.asarray(got.vert_properties)[:, :3], np.asarray(got.tri_verts, np.int64), process=False)


@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize("normal", [1, -1])
def test_the_limb_named_is_cut_where_the_plane_lies_on_the_face_it_hangs_from(turned, normal):
    """Before: with the normal from the limb into the body, the wall was cut off instead."""
    m = _as_mesh(_flush().rotate((180, 0, 0)) if turned else _flush())
    out = CUT.cut(m.vertices, m.faces, (0, 0, 0), (0, 0, normal), near=(0, 0, 0))
    parts = [trimesh.Trimesh(out["vertices"], out["faces"][out["part"] == k], process=False) for k in (0, 1)]
    assert all(p.is_watertight and p.is_winding_consistent for p in parts)
    limb = min(parts, key=lambda p: p.volume)
    assert limb.volume == pytest.approx(48 / 2 * np.sin(2 * np.pi / 48) * 64 * 50, rel=1e-9)
    assert np.abs(limb.bounds[:, :2]).max() == pytest.approx(8) and out["info"]["places"] == 2
    assert sum(p.volume for p in parts) == pytest.approx(m.volume, rel=1e-9)


@pytest.mark.parametrize("normal", [1, -1])
def test_a_place_the_plane_only_touches_is_refused_rather_than_another_part_cut(normal):
    """The plane lies on the end of one post and passes through the other: `near` on the first names nothing to cut."""
    M = pytest.importorskip("manifold3d").Manifold
    posts = M.cube((60, 20, 10)) + M.cube((20, 20, 40)) + M.cube((20, 20, 70)).translate((40, 0, 0))
    m = _as_mesh(posts)
    with pytest.raises(CUT.Misses, match="only touches the model here"):
        CUT.cut(m.vertices, m.faces, (0, 0, 40), (0, 0, normal), near=(10, 10, 40))
    out = CUT.cut(m.vertices, m.faces, (0, 0, 40), (0, 0, normal), near=(50, 10, 40))
    off = trimesh.Trimesh(out["vertices"], out["faces"][out["part"] == (normal > 0)], process=False)
    assert off.volume == pytest.approx(20 * 20 * 30)


def test_flush_cuts_through_blocks_match_a_count_of_the_blocks():
    """Random models of unit blocks, cut on and between their faces, against a flood fill over the blocks."""
    M = pytest.importorskip("manifold3d").Manifold
    from scipy import ndimage

    rng = np.random.default_rng(4)
    tried = 0
    while tried < 60:
        blocks = np.zeros((7, 7, 7), dtype=bool)
        solid = M()
        for _ in range(4):
            lo = rng.integers(0, 6, 3)
            hi = np.minimum(lo + rng.integers(1, 5, 3), 7)
            blocks[tuple(slice(a, b) for a, b in zip(lo, hi))] = True
            solid += M.cube(tuple((hi - lo).astype(float))).translate(tuple(lo.astype(float)))
        level = int(rng.integers(1, 7))
        through = blocks[:, :, level - 1] & blocks[:, :, level]
        places, count = ndimage.label(through, structure=np.ones((3, 3)))     # meeting at a corner: one outline
        if not count or len(solid.decompose()) != 1 or not _clean(blocks):
            continue
        x, y = np.argwhere(through)[rng.integers(through.sum())]
        mine = places == places[x, y]
        m, at = _as_mesh(solid), (x + 0.5, y + 0.5, float(level))
        cut = np.full((7, 7, 15), False)                 # every second layer is the passage between two
        cut[:, :, 1::2] = blocks
        cut[:, :, 2:14:2] = blocks[:, :, :-1] & blocks[:, :, 1:]
        cut[:, :, 2 * level][mine] = False
        spread = np.zeros((13, 13, 15), dtype=bool)      # and between two columns only within a layer
        spread[::2, ::2] = cut
        spread[1::2, ::2, 1::2] = blocks[:-1] & blocks[1:]
        spread[::2, 1::2, 1::2] = blocks[:, :-1] & blocks[:, 1:]
        bits, _ = ndimage.label(spread)
        low, up = bits[2 * x, 2 * y, 2 * level - 1], bits[2 * x, 2 * y, 2 * level + 1]
        tried += 1
        for normal in (1, -1):
            if low == up:
                with pytest.raises(CUT.CutError):
                    CUT.cut(m.vertices, m.faces, at, (0, 0, normal), near=at)
                continue
            out = CUT.cut(m.vertices, m.faces, at, (0, 0, normal), near=at)
            sizes = [trimesh.Trimesh(out["vertices"], out["faces"][out["part"] == k], process=False) for k in (0, 1)]
            assert all(p.is_watertight for p in sizes)
            cells = bits[::2, ::2, 1::2]
            assert sorted(round(p.volume, 6) for p in sizes) == sorted([(cells == low).sum(), (cells == up).sum()])
            assert out["info"]["cap_area"][0] == pytest.approx(mine.sum())


def _clean(blocks) -> bool:
    """No two blocks meet only along an edge or at a corner: which side they are joined on would be a guess."""
    p = np.pad(blocks, 1)
    for axis in range(3):
        q = np.moveaxis(p, axis, 0)
        a, b, c, d = q[:, :-1, :-1], q[:, 1:, 1:], q[:, 1:, :-1], q[:, :-1, 1:]
        if ((a & b & ~c & ~d) | (c & d & ~a & ~b)).any():
            return False
    filled = sum(p[i:8 + i, j:8 + j, k:8 + k].astype(int) for i in (0, 1) for j in (0, 1) for k in (0, 1))
    corners = [p[i:8 + i, j:8 + j, k:8 + k] & p[1 - i:9 - i, 1 - j:9 - j, 1 - k:9 - k]
               for i, j, k in ((0, 0, 0), (0, 0, 1), (0, 1, 0), (1, 0, 0))]
    return not any((c & (filled == 2)).any() for c in corners)


def test_a_piece_loose_in_a_hollow_is_not_called_an_overlap():
    """It touches nothing, so joining the pieces is no way out; cutting both is."""
    pytest.importorskip("manifold3d")
    box, hollow, loose = (trimesh.creation.icosphere(subdivisions=3, radius=r) for r in (20, 14, 6))
    hollow.invert()

    def said(*pieces, near):
        m = trimesh.util.concatenate(pieces)
        with pytest.raises(CUT.CutError) as why:
            CUT.cut(m.vertices, m.faces, (0, 0, 1), (0, 0, 1), near=near)
        return str(why.value)
    for near in ((0, 0, 1), (6, 0, 1), (14, 0, 1), (20, 0, 1)):
        assert "loose inside the hollow" in said(box, hollow, loose, near=near), near
        assert "through the whole model" in said(box, hollow, loose, near=near)
        assert "pieces of the model overlap" in said(box, loose, near=near), "one solid in another"
    # One that comes through the hollow's wall does overlap.
    loose.apply_translation((10, 0, 0))
    assert "pieces of the model overlap" in said(box, hollow, loose, near=(20, 0, 1))
    m = trimesh.util.concatenate([box, hollow, trimesh.creation.icosphere(subdivisions=3, radius=6)])
    out = CUT.cut(m.vertices, m.faces, (0, 0, 1), (0, 0, 1))
    assert all(p.is_watertight for p in _parts(out)), "the way out the message gives"
