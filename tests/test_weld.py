"""
Welding a loose detail onto the piece it belongs to.

What has to stay true, each measured here independently of the weld's own bookkeeping:
the result is one closed, outward-facing piece when both inputs were closed; the tube
is about as thick as was asked for — read back by slicing straight through it; nothing
the weld did not need to touch moved, changed order or lost its texture; every new face
takes its texture and colour from the side it joins; a detail moved closer ends up near
the body and never inside it; and every refusal says what to do next.
"""
import numpy as np
import pytest
import trimesh

from engine import weld as W
from engine.weld import WeldError, default_diameter, min_diameter, weld


# ------------------------------------------------------------------ building test models
def pieces(*meshes):
    """The meshes as one model, as the service holds it: pieces as runs of faces."""
    model = trimesh.util.concatenate(list(meshes))
    starts = np.cumsum([0] + [len(m.faces) for m in meshes])
    return model, [np.arange(starts[i], starts[i + 1]) for i in range(len(meshes))]


def ball(subdivisions, radius, centre=(0, 0, 0)):
    m = trimesh.creation.icosphere(subdivisions, radius=radius)
    m.apply_translation(centre)
    return m


def body_and_bead(gap, body=4, bead=4, bead_radius=2.0):
    """A 5 mm body with a bead above it, `gap` apart along +Z."""
    return pieces(ball(body, 5.0), ball(bead, bead_radius, (0, 0, 5.0 + bead_radius + gap)))


def bodies(mesh):
    """Connected pieces counted by shared vertices, as trimesh's body_count does."""
    return int(mesh.body_count)


def tube_width(mesh, z):
    """
    The tube's width measured by slicing straight through it: the diameter of a circle
    with the same area as the cross-section at height `z`. Nothing of the weld's own
    measurement is used.
    """
    section = mesh.section(plane_origin=(0, 0, z), plane_normal=(0, 0, 1))
    assert section is not None, "nothing crosses the gap"
    planar, _ = section.to_2D()
    return 2.0 * np.sqrt(planar.area / np.pi)


def assert_one_closed_piece(mesh):
    assert mesh.is_watertight
    assert mesh.is_winding_consistent
    assert bodies(mesh) == 1
    assert mesh.volume > 0                          # normals point outwards
    used = np.zeros(len(mesh.vertices), bool)
    used[np.asarray(mesh.faces).ravel()] = True
    assert used.all(), "a vertex nothing uses would count as a piece of its own"


# ------------------------------------------------------------------ sizes
def test_the_thinnest_weld_is_two_nozzle_widths_and_the_default_half_as_much_again():
    assert min_diameter() == pytest.approx(0.8)
    assert default_diameter() == pytest.approx(1.2)
    assert min_diameter(0.6) == pytest.approx(1.2)
    assert default_diameter(0.6) == pytest.approx(1.8)


# ------------------------------------------------------------------ the measurements underneath
def test_a_surface_normal_asked_for_twice_comes_back_twice():
    # Many points of a detail share one nearest vertex of the body. With repeats only
    # the last copy used to get its normal, the rest came back as zero, and on a real
    # figure almost nothing of the detail counted as facing the body.
    sphere = ball(3, 5.0)
    geo = W._Geo(np.asarray(sphere.vertices), np.asarray(sphere.faces))
    piece = W._Piece(geo, np.arange(len(sphere.faces)), spacing=0.2)
    top = int(np.argmax(sphere.vertices[:, 2]))
    normals = piece.normals_at([top, top, top, 0])
    assert np.allclose(normals[:3], [0, 0, 1], atol=0.05)
    assert np.allclose(np.linalg.norm(normals, axis=1), 1.0)


def test_the_gap_is_measured_between_surfaces_not_between_corners():
    # A bead whose lowest point sits over the middle of one of the body's 6 mm faces:
    # the nearest *corner* of the body is millimetres away, the surface 0.3 mm.
    body = trimesh.creation.box((12, 12, 4))
    model, (a, b) = pieces(body, ball(4, 1.0, (0.7, -0.4, 2 + 1 + 0.3)))
    assert weld(model, a, b)["info"]["gap_mm"] == pytest.approx(0.3, abs=0.005)


# ------------------------------------------------------------------ the weld itself
def test_a_dense_bead_across_a_half_millimetre_gap_becomes_one_closed_piece():
    model, (a, b) = body_and_bead(0.5)
    before = model.volume
    result = weld(model, a, b)
    out = result["mesh"]
    assert_one_closed_piece(out)
    assert result["info"]["watertight"] is True
    assert result["info"]["gap_mm"] == pytest.approx(0.5, abs=0.01)
    assert result["info"]["moved_mm"] == 0
    # The tube adds a little solid and takes none away.
    assert before < out.volume < before + 1.0


def test_the_bridge_is_about_as_thick_as_asked_for_on_a_dense_mesh():
    model, (a, b) = body_and_bead(0.5)
    out = weld(model, a, b, diameter_mm=1.2)["mesh"]
    assert tube_width(out, 5.25) == pytest.approx(1.2, rel=0.15)


@pytest.mark.parametrize("body, bead", [(1, 1), (1, 5), (5, 1)])
def test_a_coarse_mesh_is_split_locally_so_the_bridge_still_has_about_the_size_asked_for(body, bead):
    # An 80-face sphere has 3 mm triangles: a 0.6 mm hole would contain no face at all.
    model, (a, b) = body_and_bead(0.5, body=body, bead=bead)
    result = weld(model, a, b, diameter_mm=1.2)
    out = result["mesh"]
    assert_one_closed_piece(out)
    assert tube_width(out, 5.25) == pytest.approx(1.2, rel=0.2)
    assert result["info"]["spots"][0]["width_mm"] == pytest.approx(1.2, rel=0.2)


def test_the_surface_of_a_coarse_mesh_stays_exactly_where_it_was_when_split():
    model, (a, b) = body_and_bead(0.5, body=1, bead=1)
    out = weld(model, a, b)["mesh"]
    # Every vertex of the result lies on the original surface or on the tube between
    # them: splitting a face only adds points on it.
    sphere_body = trimesh.creation.icosphere(1, radius=5.0)
    on_body = np.asarray(out.vertices)[np.asarray(out.vertices)[:, 2] < 4.99]
    _, distance, _ = trimesh.proximity.closest_point(sphere_body, on_body)
    assert distance.max() < 1e-9


def test_pieces_touching_but_not_joined_are_welded():
    # The case the feature is for: 0.02 mm apart, close enough that the nearest
    # vertices say nothing reliable about which way the bridge should run.
    model, (a, b) = body_and_bead(0.02, body=5, bead=5)
    result = weld(model, a, b)
    out = result["mesh"]
    assert_one_closed_piece(out)
    assert result["info"]["gap_mm"] == pytest.approx(0.02, abs=0.005)
    assert result["info"]["spots"][0]["width_mm"] == pytest.approx(1.2, rel=0.15)


def test_a_flat_base_on_a_flat_surface_is_welded_in_its_middle_not_at_a_corner():
    body = trimesh.creation.box((10, 10, 4))
    block = trimesh.creation.box((3, 3, 2))
    block.apply_translation([0, 0, 2 + 1 + 0.02])
    model, (a, b) = pieces(body, block)
    result = weld(model, a, b)
    assert_one_closed_piece(result["mesh"])
    x, y, _ = result["info"]["spots"][0]["at"]
    assert np.hypot(x, y) < 0.5
    assert result["info"]["spots"][0]["width_mm"] == pytest.approx(1.2, rel=0.15)


def test_untouched_faces_stay_exactly_as_they_were_in_their_original_order():
    model, (a, b) = body_and_bead(0.5)
    result = weld(model, a, b)
    out, kept, removed = result["mesh"], result["kept"], result["removed"]
    assert np.all(np.diff(kept) > 0)
    assert np.array_equal(np.sort(np.concatenate([kept, removed])), np.arange(len(model.faces)))
    assert result["info"]["faces_removed"] == len(removed)
    assert result["info"]["faces_added"] == len(out.faces) - len(kept)
    before = np.asarray(model.vertices)[np.asarray(model.faces)[kept]]
    after = np.asarray(out.vertices)[np.asarray(out.faces)[:len(kept)]]
    assert np.array_equal(before, after)


def test_a_third_piece_nobody_chose_is_left_alone():
    model, (a, b, c) = pieces(ball(4, 5.0), ball(4, 2.0, (0, 0, 7.5)), ball(2, 1.0, (20, 0, 0)))
    result = weld(model, a, b)
    out = result["mesh"]
    assert bodies(out) == 2
    third = np.asarray(model.vertices)[np.asarray(model.faces)[c]]
    tail = np.searchsorted(result["kept"], c)
    assert np.array_equal(np.asarray(out.vertices)[np.asarray(out.faces)[tail]], third)


# ------------------------------------------------------------------ move closer
def test_move_closer_brings_the_detail_to_a_tenth_of_a_millimetre_and_never_inside():
    model, (a, b) = body_and_bead(3.0)
    result = weld(model, a, b, mode="move")
    info = result["info"]
    assert info["gap_mm"] == pytest.approx(3.0, abs=0.01)
    assert info["moved_mm"] == pytest.approx(2.9, abs=0.02)
    out = result["mesh"]
    assert_one_closed_piece(out)

    # Measured against the body itself, not with the weld's own tools. The move is read
    # back from a face of the bead the weld left alone, and the whole bead as it was —
    # including the part cut away for the hole, which was nearest — is moved by it: it
    # sits about 0.1 mm off the body, and no part of it is inside.
    kept = result["kept"]
    row = int(np.flatnonzero(np.isin(kept, b))[0])
    shift = (np.asarray(out.vertices)[np.asarray(out.faces)[row]]
             - np.asarray(model.vertices)[np.asarray(model.faces)[kept[row]]])[0]
    body = trimesh.Trimesh(model.vertices, np.asarray(model.faces)[a], process=False)
    points = np.asarray(model.vertices)[np.unique(np.asarray(model.faces)[b])] + shift
    _, distance, _ = trimesh.proximity.closest_point(body, points)
    assert distance.min() == pytest.approx(W.CLEARANCE_MM, abs=0.01)
    assert not body.contains(points).any()


def test_move_closer_slides_the_detail_rigidly():
    model, (a, b) = body_and_bead(3.0)
    result = weld(model, a, b, mode="move")
    out, kept = result["mesh"], result["kept"]
    rows = np.flatnonzero(np.isin(kept, b))
    before = np.asarray(model.vertices)[np.asarray(model.faces)[kept[rows]]]
    after = np.asarray(out.vertices)[np.asarray(out.faces)[rows]]
    shift = (after - before).reshape(-1, 3)
    assert np.allclose(shift, shift[0], atol=1e-9)
    assert np.linalg.norm(shift[0]) == pytest.approx(result["info"]["moved_mm"], abs=1e-3)


# ------------------------------------------------------------------ several spots
def long_block_on_a_slab(gap=0.02):
    slab = trimesh.creation.box((10, 10, 4))
    block = trimesh.creation.box((8, 2, 2))
    block.apply_translation([0, 0, 2 + 1 + gap])
    return pieces(slab, block)


@pytest.mark.parametrize("count", [2, 3])
def test_several_spots_are_spread_along_a_long_contact(count):
    model, (a, b) = long_block_on_a_slab()
    result = weld(model, a, b, spots=count)
    assert_one_closed_piece(result["mesh"])
    placed = [np.array(s["at"]) for s in result["info"]["spots"]]
    assert len(placed) == count
    for i in range(count):
        for j in range(i + 1, count):
            assert np.linalg.norm(placed[i] - placed[j]) >= W.SPOT_SPACING * 0.6 * 0.9
    for spot in result["info"]["spots"]:
        assert spot["width_mm"] == pytest.approx(1.2, rel=0.2)


def test_spots_that_do_not_fit_are_left_out_and_the_reason_given():
    model, (a, b) = body_and_bead(0.3)
    result = weld(model, a, b, spots=3)
    assert len(result["info"]["spots"]) == 1
    assert result["info"]["skipped"] and "room" in result["info"]["skipped"][0]
    assert_one_closed_piece(result["mesh"])


def test_a_cylinder_lying_on_a_slab_takes_three_welds_along_its_length():
    slab = trimesh.creation.box((10, 10, 4))
    rod = trimesh.creation.cylinder(radius=1, height=8, sections=32)
    rod.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))
    rod.apply_translation([0, 0, 2 + 1 + 0.3])
    model, (a, b) = pieces(slab, rod)
    result = weld(model, a, b, spots=3)
    xs = sorted(s["at"][0] for s in result["info"]["spots"])
    assert len(xs) == 3
    assert xs[0] < -2 and abs(xs[1]) < 1 and xs[2] > 2
    assert_one_closed_piece(result["mesh"])


# ------------------------------------------------------------------ texture and colours
def textured(model, a, b):
    """Per-corner UVs: the body's in the left half of the atlas, the bead's in the right."""
    rng = np.random.default_rng(7)
    uv = rng.random((len(model.faces), 3, 2))
    uv[a, :, 0] *= 0.5
    uv[b, :, 0] = 0.5 + uv[b, :, 0] * 0.5
    return uv


def sides_of(result, a, b, model):
    slots = np.zeros(len(model.faces), np.uint8)
    slots[a], slots[b] = 1, 2
    return slots


@pytest.mark.parametrize("subdivisions", [4, 1])
def test_each_new_face_takes_its_texture_from_the_side_it_joins(subdivisions):
    model, (a, b) = body_and_bead(0.5, body=subdivisions, bead=subdivisions)
    uv = textured(model, a, b)
    slots = sides_of(None, a, b, model)
    result = weld(model, a, b, corner_uv=uv, face_values={"slots": slots})
    n = len(result["kept"])
    new_uv = result["corner_uv"][n:]
    new_side = result["face_values"]["slots"][n:]
    assert len(new_uv) == result["info"]["faces_added"]
    assert set(np.unique(new_side)) == {1, 2}
    # No new face stretches across the atlas between the body's half and the bead's.
    assert np.all(new_uv[new_side == 1][:, :, 0] < 0.5)
    assert np.all(new_uv[new_side == 2][:, :, 0] >= 0.5)


def test_on_a_dense_mesh_every_new_corner_reuses_a_coordinate_its_side_already_had():
    # Edges of 0.11 mm and less, under the 0.2 mm the weld refines to: nothing is split,
    # so every new face is part of a tube and copies its coordinates outright.
    model, (a, b) = pieces(ball(5, 3.0), ball(5, 2.0, (0, 0, 5.5)))
    uv = textured(model, a, b)
    slots = sides_of(None, a, b, model)
    result = weld(model, a, b, corner_uv=uv, face_values={"slots": slots})
    n = len(result["kept"])
    assert result["info"]["faces_added"] < result["info"]["faces_removed"]    # nothing split
    known = {1: {tuple(p) for p in uv[a].reshape(-1, 2)}, 2: {tuple(p) for p in uv[b].reshape(-1, 2)}}
    for face_uv, side in zip(result["corner_uv"][n:], result["face_values"]["slots"][n:]):
        for corner in face_uv:
            assert tuple(corner) in known[int(side)]


def test_untouched_faces_keep_their_texture_and_values():
    model, (a, b) = body_and_bead(0.5, body=1, bead=4)
    uv = textured(model, a, b)
    rgb = np.random.default_rng(3).random((len(model.faces), 3))
    result = weld(model, a, b, corner_uv=uv, face_values={"rgb": rgb, "none": None})
    kept, n = result["kept"], len(result["kept"])
    assert np.array_equal(result["corner_uv"][:n], uv[kept])
    assert np.array_equal(result["face_values"]["rgb"][:n], rgb[kept])
    assert result["face_values"]["none"] is None
    assert result["face_values"]["rgb"].shape == (len(result["mesh"].faces), 3)


def test_new_faces_take_the_commonest_colour_of_their_side():
    model, (a, b) = body_and_bead(0.5)
    rgb = np.zeros((len(model.faces), 3))
    rgb[a] = (0.1, 0.2, 0.9)
    rgb[b] = (0.9, 0.1, 0.1)
    slots = sides_of(None, a, b, model)
    result = weld(model, a, b, face_values={"rgb": rgb, "slots": slots})
    n = len(result["kept"])
    new_rgb, new_side = result["face_values"]["rgb"][n:], result["face_values"]["slots"][n:]
    assert np.all(new_rgb[new_side == 1] == (0.1, 0.2, 0.9))
    assert np.all(new_rgb[new_side == 2] == (0.9, 0.1, 0.1))


def test_without_texture_or_values_none_are_returned():
    model, (a, b) = body_and_bead(0.5)
    result = weld(model, a, b)
    assert result["corner_uv"] is None and result["face_values"] is None


# ------------------------------------------------------------------ honesty about the result
def test_watertight_is_not_claimed_when_a_piece_was_open_to_begin_with():
    body = ball(4, 5.0)
    far_away = np.flatnonzero(body.triangles_center[:, 2] < -4.5)[:3]
    open_body = trimesh.Trimesh(body.vertices, np.delete(body.faces, far_away, axis=0), process=False)
    model, (a, b) = pieces(open_body, ball(4, 2.0, (0, 0, 7.5)))
    result = weld(model, a, b)
    assert result["info"]["seam_closed"] is True
    assert result["info"]["watertight"] is False
    assert bodies(result["mesh"]) == 1


# ------------------------------------------------------------------ refusals
def test_a_detail_too_far_for_a_bridge_is_told_to_move_closer():
    model, (a, b) = body_and_bead(25.0)
    with pytest.raises(WeldError, match="Move it closer"):
        weld(model, a, b)
    assert weld(model, a, b, mode="move")["info"]["moved_mm"] == pytest.approx(24.9, abs=0.02)


def test_a_detail_smaller_than_the_weld_is_offered_a_size_that_works():
    model, (a, b) = pieces(ball(4, 5.0), ball(3, 0.4, (0, 0, 5.7)))
    with pytest.raises(WeldError, match=r"too small .* Try a ([0-9.]+) mm weld") as caught:
        weld(model, a, b, diameter_mm=1.2)
    offered = float(caught.value.args[0].split("Try a ")[1].split(" mm")[0])
    assert min_diameter() <= offered < 1.2
    assert_one_closed_piece(weld(model, a, b, diameter_mm=offered)["mesh"])


def test_a_detail_too_small_for_even_the_thinnest_printable_weld_says_so():
    model, (a, b) = pieces(ball(4, 5.0), ball(3, 0.2, (0, 0, 5.5)))
    with pytest.raises(WeldError, match="thinnest weld that prints reliably"):
        weld(model, a, b, diameter_mm=1.2)


def test_a_bridge_that_would_pass_through_another_part_is_refused():
    model, (a, b, _) = pieces(ball(4, 5.0), ball(4, 2.0, (0, 0, 11.0)), ball(2, 0.3, (0, 0, 7.0)))
    with pytest.raises(WeldError, match="pass through another part"):
        weld(model, a, b)


def test_pieces_that_already_pass_deep_into_each_other_are_not_welded():
    model, (a, b) = pieces(ball(4, 5.0), ball(4, 2.0, (0, 0, 5.5)))
    with pytest.raises(WeldError, match="pass .*into each other"):
        weld(model, a, b)


def test_a_detail_dipping_slightly_into_the_body_is_welded_and_the_dip_cut_away():
    model, (a, b) = body_and_bead(-0.01, body=4, bead=4)
    result = weld(model, a, b)
    assert_one_closed_piece(result["mesh"])
    assert result["info"]["overlap_mm"] > 0


def test_two_halves_of_one_piece_are_already_joined():
    sphere = ball(3, 5.0)
    rows = np.arange(len(sphere.faces))
    with pytest.raises(WeldError, match="already one piece"):
        weld(sphere, rows[:100], rows[100:])


@pytest.mark.parametrize("kwargs, words", [
    ({"spots": 4}, "between 1 and 3"),
    ({"mode": "glue"}, "Choose how to weld"),
    ({"diameter_mm": 0}, "number of millimetres"),
    ({"diameter_mm": "thick"}, "number of millimetres"),
])
def test_impossible_requests_are_refused_in_words(kwargs, words):
    model, (a, b) = body_and_bead(0.5, body=2, bead=2)
    with pytest.raises(WeldError, match=words):
        weld(model, a, b, **kwargs)


def test_every_refusal_is_a_value_error_a_caller_can_catch_plainly():
    assert issubclass(WeldError, ValueError)


def test_a_face_that_names_a_corner_twice_does_not_stop_the_weld():
    # Such a face is listed twice on its edge; taking it out a second time used to fail
    # with Python's own "list.remove(x): x not in list", shown to the person as it was.
    body = trimesh.creation.box((40, 40, 10))
    v, f = np.asarray(body.vertices), np.asarray(body.faces)
    top = [i for i, face in enumerate(f) if np.all(v[face][:, 2] > 4.9)]
    a, b, _ = f[top[0]]
    body = trimesh.Trimesh(v, np.vstack([f, [[a, a, b]]]), process=False)
    bead = trimesh.creation.icosphere(3, radius=3.0)
    bead.apply_translation((3.0, 2.0, 5 + 3.0 + 0.4))
    model, (ra, rb) = pieces(body, bead)
    out = weld(model, ra, rb)
    assert out["info"]["spots"] and out["info"]["spots"][0]["width_mm"] > 1.0
