"""
How thick are the walls, and does making the thin ones thicker leave a printable model?

Every shape here has a wall whose true thickness is known before it is measured — a
30 mm cube, a 0.4 mm plate, a sphere shell with a 0.3 mm wall, an off-centre shell whose
wall at every angle follows from two circles — because a measurement checked against
itself proves nothing. The refusals are tested as carefully as the answers: a model
that cannot be measured must say so in a sentence, not return a plausible number.
"""
import json
import time

import numpy as np
import pytest
import trimesh
from shapely.geometry import Polygon

from engine import wall_thickness as W

LIMIT = 0.8                  # two lines of a 0.4 mm nozzle — printers.profile()'s fragile_below_mm


def _turned_over(before, after):
    """How many faces point the other way, or have all but vanished, worked out apart from the engine."""
    dot = np.einsum("ij,ij->i", before.triangles_cross, after.triangles_cross)
    return int(((dot <= 0) & (before.area_faces > 0)).sum())


def _without_array(report):
    return {k: v for k, v in report.items() if k != "thickness"}


@pytest.fixture
def plate():
    """20 x 20 mm and 0.4 mm thick: one nozzle width, half what holds together."""
    return trimesh.creation.box(extents=(20, 20, 0.4))


@pytest.fixture
def shell():
    """A hollow ball, 20 mm across, with a 0.3 mm wall."""
    return trimesh.boolean.difference([
        trimesh.creation.icosphere(subdivisions=4, radius=10.0),
        trimesh.creation.icosphere(subdivisions=4, radius=9.7)])


@pytest.fixture
def off_centre_shell():
    """
    A ball with its hollow pushed 1.2 mm towards +X: the wall is 0.3 mm on that side
    and 2.7 mm on the other, varying smoothly between — so only part of it is thin.
    """
    inner = trimesh.creation.icosphere(subdivisions=5, radius=8.5)
    inner.apply_translation([1.2, 0, 0])
    return trimesh.boolean.difference([trimesh.creation.icosphere(subdivisions=5, radius=10.0), inner])


# ------------------------------------------------------------------ measuring: known answers
def test_a_solid_cube_measures_its_real_thickness():
    report = W.measure(trimesh.creation.box(extents=(30, 30, 30)), LIMIT)
    assert report["available"] is True
    assert report["thinnest_mm"] == pytest.approx(30.0, abs=1e-6)
    assert report["typical_mm"] == pytest.approx(30.0, abs=1e-6)
    assert report["thin_share"] == 0.0 and report["thin_faces"] == 0
    assert report["points"] == []


def test_a_thin_plate_is_thin_across_both_broad_faces_and_nowhere_else(plate):
    report = W.measure(plate, LIMIT)
    assert report["thinnest_mm"] == pytest.approx(0.4, abs=1e-6)
    # The two 20 x 20 faces are thin; the four 20 x 0.4 edges look across 20 mm of plate.
    assert report["thin_share"] == pytest.approx(800.0 / 832.0, abs=1e-5)
    assert report["thin_faces"] == 4
    broad = np.abs(plate.face_normals[:, 2]) > 0.9
    assert np.allclose(report["thickness"][broad], 0.4, atol=1e-6)
    assert np.allclose(report["thickness"][~broad], 20.0, atol=1e-6)
    assert 1 <= len(report["points"]) <= W.REPRESENTATIVE_POINTS


def test_a_hollow_shell_reads_its_wall_whichever_way_it_was_built(shell):
    """A boolean difference, and an outer ball plus an inside-out inner one, are the same solid."""
    inner = trimesh.creation.icosphere(subdivisions=4, radius=9.7)
    inner.invert()
    stacked = trimesh.util.concatenate([trimesh.creation.icosphere(subdivisions=4, radius=10.0), inner])
    for model in (shell, stacked):
        report = W.measure(model, LIMIT)
        assert report["available"] is True
        # Faceting moves a flat face's centre slightly inside the true sphere: 0.3 mm to within 3 µm.
        assert report["thinnest_mm"] == pytest.approx(0.3, abs=0.003)
        assert report["thin_share"] == pytest.approx(1.0)


def test_every_face_of_an_off_centre_shell_reads_the_wall_behind_it(off_centre_shell):
    """
    The wall under each outer face is known exactly: a ray from the outer ball's surface
    towards its centre meets the hollow (radius 8.5, centre +1.2 X) where geometry says.
    """
    report = W.measure(off_centre_shell, LIMIT)
    centres = off_centre_shell.triangles_center
    outer = np.linalg.norm(centres, axis=1) > 9.9
    toward = centres[outer] / np.linalg.norm(centres[outer], axis=1)[:, None]
    along = toward @ np.array([1.2, 0, 0])
    far_root = along + np.sqrt(along ** 2 - 1.2 ** 2 + 8.5 ** 2)
    expected = np.linalg.norm(centres[outer], axis=1) - far_root
    measured = report["thickness"][outer]
    assert np.isfinite(measured).all()
    assert np.max(np.abs(measured - expected)) < 0.02, "facets of a 20 mm ball stray by under 20 µm"


def test_curved_surfaces_do_not_read_as_thin_walls():
    """
    A ray leaving one facet of a sphere can clip its neighbour; counted, that is a
    0.001 mm wall on every ball ever made. A UV sphere's slivers at the poles are the
    hardest case for it. A torus's tube is 10 mm across everywhere.
    """
    ball = trimesh.creation.uv_sphere(radius=10, count=[160, 160])
    report = W.measure(ball, LIMIT)
    assert report["thinnest_mm"] > 19.9 and report["thin_share"] == 0.0
    tube = W.measure(trimesh.creation.torus(20, 5, 128, 64), LIMIT)
    assert tube["thinnest_mm"] == pytest.approx(10.0, abs=0.02)
    assert tube["thin_share"] == 0.0


def test_a_far_side_met_at_a_glancing_angle_is_left_unmeasured_rather_than_guessed():
    """
    A 50° wedge, each sloping side split into two triangles. From the triangle nearer
    the point, the ray crosses to the other sloping side, met 50° off straight-back:
    measured, and it must read s * tan 50° for a centre s from the point. From the
    triangle nearer the back, the ray reaches the flat back 65° off straight-back,
    where the distance travelled overstates the wall by more than double: withheld,
    and the report says how much of the surface that leaves unmeasured.
    """
    t = np.tan(np.radians(25))
    wedge = trimesh.creation.extrude_polygon(Polygon([[0, 0], [10, -10 * t], [10, 10 * t]]), 10)
    report = W.measure(wedge, LIMIT)
    assert report["available"] is True
    thickness = report["thickness"]
    sloping = np.flatnonzero(np.abs(wedge.face_normals[:, 1]) > 0.3)
    centre = wedge.triangles_center[sloping]
    from_point = np.hypot(centre[:, 0], centre[:, 1])
    near, far = sloping[from_point < 5.0], sloping[from_point >= 5.0]
    assert len(near) == 2 and len(far) == 2
    assert np.allclose(thickness[near], from_point[from_point < 5.0] * np.tan(np.radians(50)), atol=1e-4)
    back = np.flatnonzero(wedge.face_normals[:, 0] > 0.99)      # meets the sides at 65° too
    withheld = np.concatenate([far, back])
    assert np.isnan(thickness[withheld]).all()
    assert report["measured_share"] == pytest.approx(
        1 - wedge.area_faces[withheld].sum() / wedge.area_faces.sum(), abs=1e-5)


# ------------------------------------------------------------------ measuring: refusals and limits
def test_an_open_mesh_is_refused_with_a_sentence_saying_what_to_do():
    box = trimesh.creation.box(extents=(10, 10, 10))
    box.update_faces(np.arange(1, len(box.faces)))
    report = W.measure(box, LIMIT)
    assert report["available"] is False
    assert "open edges" in report["reason"] and "Repair" in report["reason"]
    with pytest.raises(ValueError, match="Repair"):
        W.thicken(box, LIMIT)


def test_an_inside_out_mesh_is_refused():
    box = trimesh.creation.box(extents=(10, 10, 10))
    box.invert()
    report = W.measure(box, LIMIT)
    assert report["available"] is False and "inside out" in report["reason"]


def test_mixed_winding_is_refused_because_inward_is_undefined():
    box = trimesh.creation.box(extents=(10, 10, 10))
    faces = box.faces.copy()
    faces[0] = faces[0][::-1]
    mixed = trimesh.Trimesh(box.vertices, faces, process=False)
    report = W.measure(mixed, LIMIT)
    assert report["available"] is False and "Repair" in report["reason"]


def test_an_empty_model_is_refused():
    report = W.measure(trimesh.Trimesh(), LIMIT)
    assert report["available"] is False and report["reason"]


def test_a_limit_of_zero_or_less_is_a_mistake_not_a_measurement(plate):
    with pytest.raises(ValueError):
        W.measure(plate, 0)
    with pytest.raises(ValueError):
        W.thicken(plate, -1)


def test_split_texture_seams_neither_block_the_measurement_nor_tear_when_thickened(shell):
    """Every face with its own three corners, as a model unpacked for its UVs arrives."""
    corners = shell.vertices[shell.faces].reshape(-1, 3)
    split = trimesh.Trimesh(corners, np.arange(len(corners)).reshape(-1, 3), process=False)
    assert not split.is_watertight

    report = W.measure(split, LIMIT)
    assert report["available"] is True
    assert report["thinnest_mm"] == pytest.approx(0.3, abs=0.003)

    thicker, info = W.thicken(split, LIMIT, most_mm=0)
    assert info["changed"] is True
    assert np.array_equal(thicker.faces, split.faces)
    assert len(thicker.vertices) == len(split.vertices)
    # Copies of one corner must still be in one place, or the seam has opened.
    joined = trimesh.Trimesh(thicker.vertices, thicker.faces)          # processed: merges
    assert joined.is_watertight
    assert W.measure(thicker, LIMIT)["thinnest_mm"] >= LIMIT


def test_a_large_model_is_sampled_and_says_so():
    ball = trimesh.creation.icosphere(subdivisions=5, radius=10)      # 20,480 faces
    report = W.measure(ball, LIMIT, max_samples=5000)
    assert report["sampled"] is True
    assert report["faces_measured"] == 5000
    assert int(np.isfinite(report["thickness"]).sum()) == 5000
    assert report["thickness"].shape == (len(ball.faces),)
    assert report["thinnest_mm"] > 19.9


def test_a_sampled_thin_count_stands_for_the_whole_model(shell):
    report = W.measure(shell, LIMIT, max_samples=2000)
    assert report["sampled"] is True
    assert report["thin_faces"] == len(shell.faces), "every face is thin; 2,000 of them were asked"


def test_measuring_two_hundred_thousand_faces_takes_seconds():
    ball = trimesh.creation.uv_sphere(radius=10, count=[317, 317])
    assert len(ball.faces) >= 200_000
    started = time.perf_counter()
    report = W.measure(ball, LIMIT)
    assert time.perf_counter() - started < 5.0
    assert report["thinnest_mm"] > 19.9


def test_the_report_is_json_safe_apart_from_the_per_face_array(plate):
    report = W.measure(plate, LIMIT)
    assert report["thickness"].dtype == np.float32
    assert report["thickness"].shape == (len(plate.faces),)
    json.dumps(_without_array(report))
    for point in report["points"]:
        assert len(point) == 3 and all(round(v, 3) == v for v in point)


def test_the_places_pointed_at_cover_separate_problems():
    """Two thin fins at opposite ends of a block: the arrows must find both."""
    block = trimesh.creation.box(extents=(60, 10, 10))
    fins = []
    for x in (-25, 25):
        fin = trimesh.creation.box(extents=(4, 0.4, 8))
        fin.apply_translation([x, 0, 9])
        fins.append(fin)
    model = trimesh.boolean.union([block] + fins)
    points = np.array(W.measure(model, LIMIT)["points"])
    assert (points[:, 0] < -20).any() and (points[:, 0] > 20).any()


# ------------------------------------------------------------------ thickening
def test_a_thin_plate_is_thickened_to_the_limit_with_its_faces_untouched(plate):
    thicker, info = W.thicken(plate, LIMIT, most_mm=0)
    assert info["changed"] is True
    assert np.array_equal(thicker.faces, plate.faces), "per-face colours ride on this array"
    assert thicker.is_watertight and thicker.volume > plate.volume
    after = W.measure(thicker, LIMIT)
    assert after["thinnest_mm"] >= LIMIT - 1e-6
    assert after["thin_share"] == 0.0
    assert info["before"] == {"thinnest_mm": 0.4, "thin_share": pytest.approx(800 / 832, abs=1e-5)}
    assert info["after"]["thinnest_mm"] == pytest.approx(after["thinnest_mm"])
    assert info["vertices_moved"] == 8 and info["passes"] >= 1
    # Grown equally from both sides: the plate is still centred where it was modelled.
    assert np.allclose(thicker.bounds.mean(axis=0), plate.bounds.mean(axis=0), atol=1e-9)
    json.dumps(info)


def test_one_thicken_adds_a_step_not_everything_and_says_how_to_add_more():
    """A 0.1 mm sheet: one Thicken takes it to about 0.5 mm (printable), not straight to 0.8."""
    sheet = trimesh.creation.box(extents=(20, 20, 0.1))
    once, info = W.thicken(sheet, LIMIT)
    assert info["changed"] and info["stepped"] and info["step_mm"] == pytest.approx(LIMIT / 2)
    first = W.measure(once, LIMIT)["thinnest_mm"]
    assert 0.1 + LIMIT / 2 - 0.005 <= first < LIMIT
    assert any("Thicken again" in note for note in info["notes"])
    assert info["largest_move_mm"] <= LIMIT / 2 * W.TOTAL_MOVE_SHARE + 1e-9

    twice, info = W.thicken(once, LIMIT)
    assert info["changed"] and not info["stepped"]
    assert W.measure(twice, LIMIT)["thinnest_mm"] >= LIMIT


def test_a_wall_close_to_the_limit_reaches_it_in_one_step(plate):
    """0.4 mm needs 0.4 mm more: exactly one step, so one press is enough."""
    thicker, info = W.thicken(plate, LIMIT)
    assert info["changed"] and not info["stepped"]
    assert W.measure(thicker, LIMIT)["thinnest_mm"] >= LIMIT - 1e-6


def test_an_uneven_thin_shell_is_thickened_smoothly():
    """A sculpted-looking shell, its wall varying from 0.2 to 0.5 mm: the surface must not crumple."""
    rng = np.random.default_rng(3)
    outer = trimesh.creation.icosphere(subdivisions=4, radius=10)
    inner = outer.copy()
    inner.vertices *= 1.0 - (0.2 + 0.3 * rng.random(len(inner.vertices)))[:, None] / 10.0
    inner.invert()
    shell = trimesh.util.concatenate([outer, inner])

    thicker, info = W.thicken(shell, LIMIT)
    assert info["changed"] and _turned_over(shell, thicker) == 0
    shift = thicker.vertices - shell.vertices
    edges = outer.edges_unique                                   # the outer surface, as seen
    step = np.linalg.norm(shift[edges[:, 0]] - shift[edges[:, 1]], axis=1)
    moved = np.linalg.norm(shift[:len(outer.vertices)], axis=1)
    assert moved.max() > 0
    # Neighbours move nearly together: no point stands proud of the ones around it.
    assert np.percentile(step, 99) < 0.35 * moved.max()


def test_a_thick_sphere_is_returned_exactly_as_it_was():
    ball = trimesh.creation.icosphere(subdivisions=4, radius=10)
    same, info = W.thicken(ball, LIMIT)
    assert info["changed"] is False
    assert same is not ball
    assert np.array_equal(same.vertices, ball.vertices)
    assert np.array_equal(same.faces, ball.faces)
    assert info["vertices_moved"] == 0 and info["largest_move_mm"] == 0.0
    assert any("nothing was changed" in note for note in info["notes"])


def test_a_hollow_shell_with_a_0_3_mm_wall_is_thickened_and_stays_closed(shell):
    thicker, info = W.thicken(shell, LIMIT, most_mm=0)
    assert info["changed"] is True
    assert np.array_equal(thicker.faces, shell.faces)
    assert thicker.is_watertight and thicker.is_winding_consistent
    assert thicker.volume > shell.volume
    assert _turned_over(shell, thicker) == 0
    after = W.measure(thicker, LIMIT)
    assert after["thinnest_mm"] >= LIMIT
    # Half the growth outward, half into the hollow.
    radii = np.linalg.norm(thicker.vertices, axis=1)
    assert radii.max() == pytest.approx(10.0 + (LIMIT * (1 + W.TARGET_MARGIN) - 0.3) / 2, abs=0.01)


def test_only_the_thin_side_of_an_off_centre_shell_moves_and_without_a_ledge(off_centre_shell):
    thicker, info = W.thicken(off_centre_shell, LIMIT, most_mm=0)
    assert info["changed"] is True and info["after"]["thin_share"] == 0.0
    moved = np.linalg.norm(thicker.vertices - off_centre_shell.vertices, axis=1)
    # The wall is 0.8 mm where cos(angle) * 1.2 mm of offset makes it so; the far half is 1.5 mm and up.
    assert moved[off_centre_shell.vertices[:, 0] < 0].max() == 0.0
    # No step where the thickened patch meets the rest: neighbours move almost together.
    edges = off_centre_shell.edges_unique
    shift = thicker.vertices - off_centre_shell.vertices
    assert np.linalg.norm(shift[edges[:, 0]] - shift[edges[:, 1]], axis=1).max() < 0.25 * moved.max()
    assert _turned_over(off_centre_shell, thicker) == 0


def test_a_slot_between_two_thin_walls_is_left_open():
    """
    Two 0.4 mm plates 0.2 mm apart, joined at one end. Growing into the slot would
    close it; the plates must grow outward instead, and the slot stay as modelled.
    """
    lower = trimesh.creation.box(extents=(20, 20, 0.4))
    upper = lower.copy()
    upper.apply_translation([0, 0, 0.6])
    spine = trimesh.creation.box(extents=(2, 20, 1.0))
    spine.apply_translation([-10.5, 0, 0.3])
    comb = trimesh.boolean.union([lower, upper, spine])

    thicker, info = W.thicken(comb, LIMIT, most_mm=0)
    assert info["changed"] is True
    assert info["after"]["thinnest_mm"] >= LIMIT
    assert _turned_over(comb, thicker) == 0
    slot_side = np.isclose(comb.vertices[:, 2], 0.2) | np.isclose(comb.vertices[:, 2], 0.4)
    assert np.array_equal(thicker.vertices[slot_side], comb.vertices[slot_side])


def test_a_wall_with_no_room_on_either_side_is_left_alone_and_the_reason_given():
    """A 0.4 mm plate sealed in a cavity with 0.2 mm of air above it and below it."""
    cavity = trimesh.creation.box(extents=(20, 20, 0.8))
    cavity.invert()
    model = trimesh.util.concatenate([trimesh.creation.box(extents=(30, 30, 30)), cavity,
                                      trimesh.creation.box(extents=(19, 19, 0.4))])
    assert W.measure(model, LIMIT)["thinnest_mm"] == pytest.approx(0.4)

    same, info = W.thicken(model, LIMIT)
    assert info["changed"] is False
    assert np.array_equal(same.vertices, model.vertices)
    assert any("no room" in note for note in info["notes"])


def test_a_thin_fin_grows_without_dragging_the_block_it_stands_on():
    block = trimesh.creation.box(extents=(30, 30, 30))
    fin = trimesh.creation.box(extents=(10, 0.4, 18))
    fin.apply_translation([20, 0, 0])
    model = trimesh.boolean.union([block, fin])

    thicker, info = W.thicken(model, LIMIT, most_mm=0)
    assert info["changed"] is True and info["after"]["thinnest_mm"] >= LIMIT
    away = model.vertices[:, 0] < 14
    assert np.array_equal(thicker.vertices[away], model.vertices[away])


def test_a_wall_still_thin_after_the_last_pass_is_reported():
    """A 10° knife edge needs several passes; given one, it must say what is left."""
    t = np.tan(np.radians(5))
    wedge = trimesh.creation.extrude_polygon(Polygon([[0, 0], [10, -10 * t], [10, 10 * t]]), 10)
    wedge = wedge.subdivide().subdivide().subdivide()
    thicker, info = W.thicken(wedge, LIMIT, max_passes=1, most_mm=0)
    assert info["changed"] is True and info["passes"] == 1
    assert info["after"]["thin_share"] > 0
    assert any("still thinner" in note for note in info["notes"])
    assert info["after"]["thinnest_mm"] > info["before"]["thinnest_mm"]


def test_a_pass_that_would_turn_faces_over_is_refused_and_the_original_kept(plate, monkeypatch):
    monkeypatch.setattr(W, "_turned_faces", lambda faces, before, after: np.ones(len(faces), bool))
    same, info = W.thicken(plate, LIMIT)
    assert info["changed"] is False
    assert np.array_equal(same.vertices, plate.vertices)
    assert info["notes"], "the person is told why nothing happened"
    assert info["after"] == info["before"]


def test_thickening_keeps_per_face_colours_where_they_were(plate):
    colours = np.tile([200, 30, 30, 255], (len(plate.faces), 1)).astype(np.uint8)
    colours[0] = [10, 200, 10, 255]
    plate.visual.face_colors = colours
    thicker, _ = W.thicken(plate, LIMIT)
    assert np.array_equal(thicker.visual.face_colors, colours)


def test_faces_are_settled_by_looking_only_beside_what_was_held():
    """Points pushed past their neighbours are held still, the rest keep their move, and the look narrows."""
    flat = trimesh.creation.box((40, 40, 1)).subdivide_to_size(1.2)
    vertices, faces = np.asarray(flat.vertices), np.asarray(flat.faces, np.int64)
    move = np.tile([0.0, 0.0, 0.05], (len(vertices), 1))
    rogue = np.flatnonzero((np.abs(vertices[:, :2]) < 15).all(axis=1) & (vertices[:, 2] > 0.4))[::25]
    move[rogue, 0] = 4.0                                   # over the top of the points beside it
    looked, whole = [], W._turned_faces

    def watched(some, before, after):
        looked.append(len(some))
        return whole(some, before, after)

    W._turned_faces = watched
    try:
        held = W._settle(faces, vertices, move, 1.0)
    finally:
        W._turned_faces = whole
    after = trimesh.Trimesh(vertices + move, faces, process=False)
    assert _turned_over(flat, after) == 0
    assert held[rogue].all() and not move[held].any()
    assert (move[~held] != 0).any(axis=1).all() and held.mean() < 0.5
    assert looked[0] == len(faces) and all(n < len(faces) for n in looked[1:])


def test_a_rough_shell_is_thickened_without_one_fold():
    """Points a little out of line with their neighbours, as sculpted figures have them everywhere."""
    ball = trimesh.creation.icosphere(subdivisions=4, radius=30.0)
    rng = np.random.default_rng(3)
    size = ball.edges_unique_length.mean()
    v = np.vstack([ball.vertices, ball.vertices * (29.5 / 30.0)]) + rng.normal(0, 0.03 * size, (2 * len(ball.vertices), 3))
    shell = trimesh.Trimesh(v, np.vstack([ball.faces, ball.faces[:, ::-1] + len(ball.vertices)]), process=False)
    thicker, info = W.thicken(shell, LIMIT)
    assert info["changed"] and info["after"]["thin_share"] < info["before"]["thin_share"]
    assert _turned_over(shell, thicker) == 0 and thicker.is_watertight
