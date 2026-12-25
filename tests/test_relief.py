"""Raised and carved details, and colours that follow the shape (engine/relief.py)."""

import numpy as np
import pytest
import trimesh

from engine import relief as R
from engine.service import MeshService, ServiceError

CELL = 1.0
N = 90
RAISED = (20, 44, 20, 44)          # a block standing 3 up
ON_TOP = (28, 36, 28, 36)          # a smaller block 3 further up, on the first
CARVED = (56, 76, 22, 40)          # a pit 3 down
PURPLE, GREY = 1, 2


def _height(i, j):
    def inside(box):
        return box[0] <= i < box[1] and box[2] <= j < box[3]
    return 3.0 * inside(RAISED) + 3.0 * inside(ON_TOP) - 3.0 * inside(CARVED)


def relief_plate():
    """A square plate of 1 mm cells (a height field) with a raised block, a block on that, and a pit."""
    zs = np.array([[_height(min(i, N - 1), min(j, N - 1)) for j in range(N + 1)] for i in range(N + 1)])
    ii, jj = np.meshgrid(np.arange(N + 1), np.arange(N + 1), indexing="ij")
    vertices = np.column_stack([ii.ravel() * CELL, jj.ravel() * CELL, zs.ravel()])
    idx = lambda i, j: i * (N + 1) + j
    faces = []
    for i in range(N):
        for j in range(N):
            a, b, c, d = idx(i, j), idx(i + 1, j), idx(i + 1, j + 1), idx(i, j + 1)
            faces += [[a, b, c], [a, c, d]]
    return trimesh.Trimesh(vertices, np.array(faces), process=False)


def _face_at(mesh, x, y, top=True):
    centres = mesh.triangles_center
    near = np.hypot(centres[:, 0] - x, centres[:, 1] - y)
    if top:
        near = near + 100 * (np.abs(mesh.face_normals[:, 2]) < 0.9)
    return int(np.argmin(near))


@pytest.fixture(scope="module")
def plate():
    mesh = relief_plate()
    return mesh, R.analyse(mesh.vertices, mesh.faces, mesh.face_adjacency)


def test_the_block_is_raised_the_pit_carved_and_the_plate_is_neither(plate):
    mesh, found = plate
    body = found.segment[_face_at(mesh, 5, 5)]
    block = found.segment[_face_at(mesh, 22, 22)]
    pit = found.segment[_face_at(mesh, 66, 30)]
    assert found.kind[body] == 0 and found.parent[body] == -1
    assert found.kind[block] == 1 and found.parent[block] == body
    assert found.kind[pit] == -1 and found.parent[pit] == body
    assert found.step[block] == pytest.approx(3.0, abs=0.6)
    assert found.step[pit] == pytest.approx(-3.0, abs=0.6)


def test_a_detail_on_a_detail_is_measured_against_the_one_it_stands_on(plate):
    mesh, found = plate
    block = found.segment[_face_at(mesh, 22, 22)]
    on_top = found.segment[_face_at(mesh, 32, 32)]
    assert on_top != block
    assert found.kind[on_top] == 1 and found.parent[on_top] == block


def test_a_side_goes_with_the_detail_it_bounds(plate):
    mesh, found = plate
    centres = mesh.triangles_center
    steep = found.wall
    # The block's outer side (x = 20, half way up), and the pit's side (x = 56).
    block_side = steep & (np.abs(centres[:, 0] - 20) < 0.6) & (centres[:, 1] > 25) & (centres[:, 1] < 40)
    pit_side = steep & (np.abs(centres[:, 0] - 56) < 0.6) & (centres[:, 1] > 25) & (centres[:, 1] < 36)
    assert block_side.any() and pit_side.any()
    block = found.segment[_face_at(mesh, 22, 22)]
    pit = found.segment[_face_at(mesh, 66, 30)]
    assert (found.segment[block_side] == block).all()
    assert (found.segment[pit_side] == pit).all()


def _painted_plate(mesh, found):
    """Grey on the block's top, purple everywhere else — sides included, as a texture leaves them."""
    slots = np.full(len(mesh.faces), PURPLE, dtype=np.uint8)
    block = found.segment[_face_at(mesh, 22, 22)]
    on_top = found.segment[_face_at(mesh, 32, 32)]
    tops = ~found.wall & np.isin(found.segment, [block, on_top])
    slots[tops] = GREY
    return slots


def test_strays_take_the_colour_of_their_own_surface_and_sides_take_their_detail(plate):
    mesh, found = plate
    slots = _painted_plate(mesh, found)
    # Teeth: purple faces on the block's top, grey faces out on the plate by its side.
    purple_teeth = [_face_at(mesh, 21.5, 30), _face_at(mesh, 21.5, 31)]
    grey_teeth = [_face_at(mesh, 18.5, 30), _face_at(mesh, 18.5, 31)]
    slots[purple_teeth] = PURPLE
    slots[grey_teeth] = GREY
    fixed, stats = R.fix_strays(mesh.face_adjacency, slots, 20, found, sides=True)
    assert (fixed[purple_teeth] == GREY).all()
    assert (fixed[grey_teeth] == PURPLE).all()
    block = found.segment[_face_at(mesh, 22, 22)]
    block_sides = found.wall & (found.segment == block)
    assert (fixed[block_sides] == GREY).all() and stats["sides"] > 0
    # The plate and the pit keep their colour.
    assert fixed[_face_at(mesh, 5, 5)] == PURPLE and fixed[_face_at(mesh, 66, 30)] == PURPLE


def test_a_patch_bigger_than_the_limit_is_kept(plate):
    mesh, found = plate
    slots = _painted_plate(mesh, found)
    centres = mesh.triangles_center
    big = (~found.wall) & (centres[:, 0] > 2) & (centres[:, 0] < 10) & (centres[:, 1] > 2) & (centres[:, 1] < 10)
    slots[big] = GREY                                        # a 128-face grey square on the plate
    fixed, _ = R.fix_strays(mesh.face_adjacency, slots, 20, found, sides=False)
    assert (fixed[big] == GREY).all()
    fixed, _ = R.fix_strays(mesh.face_adjacency, slots, 500, found, sides=False)
    assert (fixed[big] == PURPLE).all()


def test_without_the_shape_a_small_patch_takes_the_colour_round_it():
    mesh = relief_plate()
    slots = np.full(len(mesh.faces), PURPLE, dtype=np.uint8)
    lone = _face_at(mesh, 80, 80)
    slots[lone] = GREY
    fixed, stats = R.fix_strays(mesh.face_adjacency, slots, 5, None)
    assert fixed[lone] == PURPLE and stats["faces"] == 1


def test_details_are_chosen_by_their_colour_now(plate):
    mesh, found = plate
    slots = _painted_plate(mesh, found)
    areas = mesh.area_faces
    block = found.segment[_face_at(mesh, 22, 22)]
    pit = found.segment[_face_at(mesh, 66, 30)]
    purple_ones = R.details(found, slots, areas, only_slot=PURPLE, largest_share=0.5)
    grey_ones = R.details(found, slots, areas, only_slot=GREY, largest_share=0.5)
    assert purple_ones[pit] and not purple_ones[block]
    assert grey_ones[block] and not grey_ones[pit]
    # The plate itself is never a detail.
    assert not R.details(found, largest_share=1.0)[found.segment[_face_at(mesh, 5, 5)]]


def test_an_empty_or_flat_model_does_not_fail():
    flat = trimesh.creation.box(extents=(10, 10, 10)).subdivide().subdivide()
    found = R.analyse(flat.vertices, flat.faces, flat.face_adjacency)
    assert len(found.segment) == len(flat.faces) and (found.kind != 0).sum() == 0
    empty = R.analyse(np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64), np.zeros((0, 2), dtype=np.int64))
    assert len(empty.segment) == 0


# ---------------------------------------------------------------------------- service
@pytest.fixture
def painted_plate(tmp_path):
    mesh = relief_plate()
    found = R.analyse(mesh.vertices, mesh.faces, mesh.face_adjacency)
    slots = _painted_plate(mesh, found)
    rgb = np.where((slots == GREY)[:, None], [138, 143, 152], [115, 0, 255]).astype(np.uint8)
    mesh.visual.face_colors = np.column_stack([rgb, np.full(len(rgb), 255, dtype=np.uint8)])
    path = str(tmp_path / "relief_plate.ply")
    mesh.export(path)
    svc = MeshService(autosave=False)
    svc.load(path)
    svc.reduce_colours(2)
    palette = svc.current.paint["palette"]
    grey = 1 + next(n for n, e in enumerate(palette) if e["hex"].upper() != "#7300FF"
                    and int(e["hex"][1:3], 16) > 100)
    purple = 3 - grey
    yield svc, purple, grey
    svc.close() if hasattr(svc, "close") else None


def test_find_details_counts_and_changes_nothing(painted_plate):
    svc, purple, grey = painted_plate
    before = svc.current.id
    found = svc.find_details(only_slot=purple)
    assert found["success"] and found["carved"]["details"] >= 1
    assert svc.current.id == before


def test_colour_details_then_click_one_to_leave_it_out_and_put_it_back(painted_plate):
    svc, purple, grey = painted_plate
    pit_point = [66.0, 30.0, -3.0]
    pit_face = int(svc._centres(svc.current).query([pit_point], k=1)[1][0])
    result = svc.colour_details(carved_slot=grey, only_slot=purple)
    assert result["success"] and result["repainted"] > 0
    assert svc.current.paint["slots"][pit_face] == grey
    out = svc.toggle_detail([pit_point])
    assert out["left_out"] and svc.current.paint["slots"][pit_face] == purple
    back = svc.toggle_detail([pit_point])
    assert not back["left_out"] and svc.current.paint["slots"][pit_face] == grey
    assert svc.toggle_detail([[5.0, 5.0, 0.0]]).get("unchanged")          # the plate is not a detail
    svc.undo()
    assert svc.current.paint["slots"][pit_face] == purple


def test_colour_details_needs_a_colour_and_a_painted_model(painted_plate):
    svc, purple, grey = painted_plate
    with pytest.raises(ServiceError):
        svc.colour_details()
    with pytest.raises(ServiceError):
        svc.toggle_detail([[66.0, 30.0, -3.0]])              # nothing coloured yet


def test_fix_stray_colours_is_one_undo_step(painted_plate):
    svc, purple, grey = painted_plate
    before = svc.current.paint["slots"].copy()
    result = svc.fix_stray_colours(max_faces=20)
    assert result["success"] and result["stray"]["moved"] > 0
    found = svc._relief(svc.current, R.STEEP_DEG)
    block = found.segment[_face_at(svc.current.mesh, 22, 22)]
    assert (svc.current.paint["slots"][found.segment == block] == grey).all()      # sides and all
    assert svc.fix_stray_colours(max_faces=20).get("unchanged")
    svc.undo()
    assert (svc.current.paint["slots"] == before).all()


# ---------------------------------------------------------------------------- shapes that are not details
def plate_with(n, boxes, cell=1.0):
    """A height field of n×n cells; `boxes` are (i0, i1, j0, j1, height) added where they cover."""
    def h(i, j):
        return sum(z for i0, i1, j0, j1, z in boxes if i0 <= i < i1 and j0 <= j < j1)
    zs = np.array([[h(min(i, n - 1), min(j, n - 1)) for j in range(n + 1)] for i in range(n + 1)])
    ii, jj = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
    vertices = np.column_stack([ii.ravel() * cell, jj.ravel() * cell, zs.ravel()])
    q = (np.arange(n)[:, None] * (n + 1) + np.arange(n)[None, :]).ravel()
    a, b, c, d = q, q + n + 1, q + n + 2, q + 1
    faces = np.concatenate([np.column_stack([a, b, c]), np.column_stack([a, c, d])])
    return trimesh.Trimesh(vertices, faces, process=False)


def _qualifying(mesh):
    found = R.analyse(mesh.vertices, mesh.faces, mesh.face_adjacency)
    return found, R.details(found)[found.segment]


@pytest.mark.parametrize("subdivisions", [4, 5, 6])
def test_a_plain_ball_has_no_details_whatever_its_size_in_triangles(subdivisions):
    ball = trimesh.creation.icosphere(subdivisions=subdivisions, radius=20.0)
    _, on_detail = _qualifying(ball)
    assert on_detail.mean() < 0.005


def test_a_plain_cylinder_has_no_details():
    tube = trimesh.creation.cylinder(radius=8.0, height=60.0, sections=160)
    tube = tube.subdivide().subdivide().subdivide()
    found, on_detail = _qualifying(tube)
    side = np.abs(tube.face_normals[:, 2]) < 0.5
    assert on_detail[side].mean() < 0.005


@pytest.mark.parametrize("width", [24, 40, 80])
def test_a_wide_block_is_one_raised_detail(width):
    n = width * 3 + 60                       # a detail, not half the model
    mesh = plate_with(n, [(30, 30 + width, 30, 30 + width, 3.0)])
    found, _ = _qualifying(mesh)
    centres = mesh.triangles_center
    tops = (~found.wall) & (centres[:, 2] > 2.9)
    pieces = np.unique(found.segment[tops])
    assert len(pieces) == 1 and found.kind[pieces[0]] == 1
    plate = (~found.wall) & (centres[:, 2] < 0.1) & ((centres[:, 0] > 34 + width) | (centres[:, 1] > 34 + width))
    assert (found.kind[found.segment[plate]] != 0).mean() < 0.01


def test_a_thin_sheet_has_no_raised_specks():
    for thickness in (0.5, 1.0, 2.0):
        sheet = trimesh.creation.box(extents=(60, 60, thickness))
        for _ in range(5):
            sheet = sheet.subdivide()
        _, on_detail = _qualifying(sheet)
        assert on_detail.mean() < 0.01, thickness


def test_broken_triangles_do_not_stop_it():
    mesh = relief_plate()
    vertices = mesh.vertices.copy()
    faces = mesh.faces.copy()
    faces[: len(faces) * 3 // 4, 1] = faces[: len(faces) * 3 // 4, 0]      # three quarters with no area
    found = R.analyse(vertices, faces, mesh.face_adjacency)
    assert len(found.segment) == len(faces) and len(found.kind) == len(found.faces) == len(found.parent)
    vertices[5] = np.nan
    found = R.analyse(vertices, mesh.faces, mesh.face_adjacency)
    assert len(found.segment) == len(mesh.faces)
    flat = np.zeros_like(mesh.vertices)
    found = R.analyse(flat, mesh.faces, mesh.face_adjacency)                # every face without area
    assert len(found.kind) == len(found.faces) == len(found.area) and found.segment.max() < max(found.count, 1)


# ---------------------------------------------------------------------------- strays
def test_small_patches_next_to_each_other_do_not_trade_colours():
    mesh = relief_plate()
    centres = mesh.triangles_center
    slots = np.full(len(mesh.faces), 1, dtype=np.uint8)
    square = (centres[:, 0] > 70) & (centres[:, 0] < 74) & (centres[:, 1] > 70) & (centres[:, 1] < 74)
    checker = ((np.floor(centres[:, 0]) + np.floor(centres[:, 1])) % 2).astype(int)
    slots[square] = np.where(checker[square], 2, 3)
    fixed, stats = R.fix_strays(mesh.face_adjacency, slots, 40, None)
    # Each little square went to the colour round it, not to its neighbour's colour.
    assert (fixed[square] == 1).mean() > 0.75
    assert stats["faces"] == int((fixed != slots).sum())


def test_sides_of_what_is_not_a_detail_keep_their_colour():
    # Half the plate stands 6 up: far too big to be a detail. Its cliff painted on purpose stays.
    mesh = plate_with(60, [(30, 60, 0, 60, 6.0)])
    found = R.analyse(mesh.vertices, mesh.faces, mesh.face_adjacency)
    slots = np.full(len(mesh.faces), PURPLE, dtype=np.uint8)
    cliff = found.wall
    assert cliff.sum() > 60
    slots[cliff] = 3
    fixed, stats = R.fix_strays(mesh.face_adjacency, slots, 5, found, sides=True, areas=mesh.area_faces)
    assert (fixed[cliff] == 3).mean() > 0.95


def test_sides_off_leaves_sides_alone(plate):
    mesh, found = plate
    slots = _painted_plate(mesh, found)
    fixed, stats = R.fix_strays(mesh.face_adjacency, slots, 20, found, sides=False)
    big_walls = found.wall & (slots == PURPLE)
    assert stats["sides"] == 0 and (fixed[big_walls] == PURPLE).mean() > 0.95


# ---------------------------------------------------------------------------- service, after other changes
def test_a_click_after_the_filaments_changed_is_refused(painted_plate):
    svc, purple, grey = painted_plate
    svc.colour_details(carved_slot=grey, only_slot=purple)
    svc.add_filament("#00C000")
    svc.merge_colours(3, 1)
    with pytest.raises(ServiceError):
        svc.toggle_detail([[66.0, 30.0, -3.0]])
    assert svc.current.paint["slots"].max() <= len(svc.current.paint["palette"])


def test_undo_and_redo_keep_clicks_working(painted_plate):
    svc, purple, grey = painted_plate
    pit = [66.0, 30.0, -3.0]
    face = int(svc._centres(svc.current).query([pit], k=1)[1][0])
    svc.colour_details(carved_slot=grey, only_slot=purple)
    svc.toggle_detail([pit])
    svc.undo()
    assert svc.current.paint["slots"][face] == grey
    svc.toggle_detail([pit])                                  # still the details' paint: accepted
    assert svc.current.paint["slots"][face] == purple
    svc.undo()
    svc.undo()                                                # back before Colour the details
    with pytest.raises(ServiceError):
        svc.toggle_detail([pit])


def test_opening_another_model_lets_the_old_one_go(painted_plate, tmp_path):
    import gc
    import weakref

    svc, purple, grey = painted_plate
    svc.colour_details(carved_slot=grey, only_slot=purple)
    old = weakref.ref(svc.current.mesh)
    other = trimesh.creation.box(extents=(10, 10, 10))
    path = str(tmp_path / "other.stl")
    other.export(path)
    svc.load(path)
    gc.collect()
    assert svc._relief_cache is None and svc._detail_session is None
    assert old() is None


def test_fix_stray_colours_does_not_mark_faces_as_painted_by_hand(painted_plate):
    svc, purple, grey = painted_plate
    before = svc.current.paint.get("hand")
    svc.fix_stray_colours(max_faces=20)
    after = svc.current.paint.get("hand")
    assert (before is None and (after is None or not after.any())) or (after == before).all()


def test_without_following_the_shape_through_the_service(painted_plate):
    svc, purple, grey = painted_plate
    result = svc.fix_stray_colours(max_faces=20, follow_shape=False)
    assert result["success"]


# ---------------------------------------------------------------------------- colour edges onto the shape's edges
def _shifted_paint(mesh, shift):
    """The block's grey as a texture lying `shift` mm off to +x: on the plate beside it, short of its other side."""
    centres = mesh.triangles_center
    slots = np.full(len(mesh.faces), PURPLE, dtype=np.uint8)
    grey = ((centres[:, 0] > RAISED[0] + shift) & (centres[:, 0] < RAISED[1] + shift)
            & (centres[:, 1] > RAISED[2]) & (centres[:, 1] < RAISED[3]))
    slots[grey] = GREY
    return slots


def test_a_colour_lying_off_its_detail_is_moved_onto_it(plate):
    mesh, found = plate
    slots = _shifted_paint(mesh, 2.0)
    centres = mesh.triangles_center
    fixed, stats = R.snap_to_shape(mesh.vertices, mesh.faces, mesh.face_adjacency, slots, found)
    block = np.isin(found.segment, [found.segment[_face_at(mesh, 22, 22)], found.segment[_face_at(mesh, 32, 32)]])
    assert (fixed[block] == GREY).all()                       # tops and sides, the strip that was purple too
    assert (fixed[~block & ~found.wall] == PURPLE).all()      # the strip of grey out on the plate is gone
    assert stats["moved"] == int((fixed != slots).sum()) > 0


def test_sides_off_leaves_a_side_to_what_the_texture_gave_it(plate):
    mesh, found = plate
    slots = _painted_plate(mesh, found)                       # grey tops, purple sides
    with_sides, _ = R.snap_to_shape(mesh.vertices, mesh.faces, mesh.face_adjacency, slots, found, sides=True)
    block = found.segment == found.segment[_face_at(mesh, 22, 22)]
    assert (with_sides[block] == GREY).all()
    without, _ = R.snap_to_shape(mesh.vertices, mesh.faces, mesh.face_adjacency, slots, found, sides=False)
    assert (without[block & found.wall] == PURPLE).all()


def test_a_colour_edge_with_no_crease_near_stays_where_it_is(plate):
    mesh, found = plate
    slots = np.full(len(mesh.faces), PURPLE, dtype=np.uint8)
    centres = mesh.triangles_center
    slots[centres[:, 1] > 60] = GREY                          # straight across the plate, far from block and pit
    slots[_face_at(mesh, 8, 70)] = PURPLE                     # and one face of the other colour out on the flat
    fixed, stats = R.snap_to_shape(mesh.vertices, mesh.faces, mesh.face_adjacency, slots, found)
    assert (fixed == slots).all() and stats["moved"] == 0


def test_a_thin_detail_does_not_lose_its_colour():
    mesh = plate_with(60, [(20, 40, 29, 31, 2.0)])            # a ridge two cells wide
    found = R.analyse(mesh.vertices, mesh.faces, mesh.face_adjacency)
    ridge = found.segment == found.segment[_face_at(mesh, 30, 30)]
    assert found.kind[found.segment[_face_at(mesh, 30, 30)]] == 1
    slots = np.full(len(mesh.faces), PURPLE, dtype=np.uint8)
    slots[ridge & ~found.wall] = GREY
    fixed, stats = R.snap_to_shape(mesh.vertices, mesh.faces, mesh.face_adjacency, slots, found, reach=30.0)
    assert (fixed[ridge & ~found.wall] == GREY).all()


def test_snapping_needs_neither_the_shape_nor_two_colours():
    mesh = relief_plate()
    slots = _shifted_paint(mesh, 2.0)
    fixed, stats = R.snap_to_shape(mesh.vertices, mesh.faces, mesh.face_adjacency, slots)
    assert stats["moved"] > 0 and fixed[_face_at(mesh, 45.5, 30)] == PURPLE and fixed[_face_at(mesh, 21.5, 30)] == GREY
    plain = np.full(len(mesh.faces), PURPLE, dtype=np.uint8)
    same, stats = R.snap_to_shape(mesh.vertices, mesh.faces, mesh.face_adjacency, plain)
    assert (same == plain).all() and stats == {"moved": 0, "kept": 0}
