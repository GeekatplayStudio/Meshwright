"""The triangles of a flat cut face (engine/cap_mesh.py): closed on the outline as given, and near even-sided."""
import numpy as np
import pytest

from engine import cap_mesh as M
from engine import cut as CUT

BOX = np.array([[0, 0], [50, 0], [50, 30], [0, 30.0]])


def outline(count, radius, centre=(0, 0), wave=0.08, seed=None):
    a = np.linspace(0, 2 * np.pi, count, endpoint=False)
    if seed is not None:                                 # long and tiny edges in turn, as a plane through a fine mesh gives
        a = np.sort(np.random.default_rng(seed).uniform(0, 2 * np.pi, count))
    r = radius * (1 + wave * np.sin(3 * a) + wave / 2 * np.cos(7 * a))
    return np.column_stack([np.cos(a), np.sin(a)]) * r[:, None] + centre


def smallest_angles(points, faces):
    t = points[faces]
    long = np.stack([np.linalg.norm(t[:, i] - t[:, (i + 1) % 3], axis=1) for i in range(3)], axis=1)
    twice = np.abs(M._cross(t[:, 0], t[:, 1], t[:, 2]))
    return np.degrees(np.arcsin(np.clip(twice * long.min(axis=1) / np.maximum(long.prod(axis=1), 1e-300), 0, 1)))


def filled(rings):
    added, beside, faces = M.fill(rings)
    points = np.vstack([*rings, added])
    assert M.closes(faces, M._edges_of(rings), len(points))
    t = points[faces]
    area = M._cross(t[:, 0], t[:, 1], t[:, 2])
    assert area.sum() == pytest.approx(sum(M._area2(r) for r in rings), rel=1e-9)
    assert np.abs(area).sum() == pytest.approx(area.sum(), rel=1e-6)                # nothing folded over
    assert len(beside) == len(added) and (not len(beside) or beside.max() < sum(len(r) for r in rings))
    return points, faces


def test_a_face_with_only_long_edges_keeps_the_few_triangles_it_needs():
    points, faces = filled([BOX])
    assert len(points) == 4 and len(faces) == 2


@pytest.mark.parametrize("rings", [
    [outline(3000, 40, seed=1)],
    [outline(3000, 40, seed=2), outline(64, 9, (-5, 3), 0)[::-1]],
    [outline(1500, 40, seed=3), outline(900, 12, (18, 0), 0.02, seed=4)[::-1], outline(64, 5, (-15, 0), 0)[::-1]],
    [BOX, outline(64, 5, (25, 15), 0)[::-1]],
], ids=["bare", "pin", "hollow and pin", "box and pin"])
def test_the_triangles_are_even_where_they_were_slivers(rings):
    points, faces = filled(rings)
    angles = smallest_angles(points, faces)
    assert np.median(angles) > 40
    assert (angles < 5).mean() < 0.03
    corners = np.bincount(faces.ravel())
    assert corners.max() < 60                            # and no corner has thousands of them round it


def test_the_triangles_grow_inwards_so_a_fine_outline_does_not_cost_a_fine_face():
    ring = outline(6000, 40, seed=5)
    _, faces = filled([ring])
    assert len(faces) < 8 * len(ring)


def test_overlapping_pieces_are_each_closed_on_their_own():
    body, strap, pin = outline(1200, 40, seed=6), outline(200, 4, (40, 0), 0.02, seed=7), outline(64, 8, (-5, 0), 0)[::-1]
    rings = [body, strap, pin]
    points, faces = filled(rings)
    strap_ids = np.zeros(len(points), dtype=bool)
    strap_ids[len(body):len(body) + len(strap)] = True
    added, beside, _ = M.fill(rings)
    strap_ids[sum(map(len, rings)):] = beside == len(body)
    mixed = strap_ids[faces]
    assert (mixed.all(axis=1) | ~mixed.any(axis=1)).all()


def test_a_solid_island_inside_a_hollow_is_filled_and_the_hollow_left_open():
    rings = [outline(600, 40, wave=0), outline(400, 25, wave=0)[::-1], outline(200, 10, wave=0)]
    points, faces = filled(rings)
    r = np.linalg.norm(points[faces].mean(axis=1), axis=1)
    assert not ((r > 10.1) & (r < 24.5)).any()


def test_corners_all_but_on_top_of_one_another_are_kept():
    ring = outline(400, 40)
    near = ring[[7, 7, 100]] + [[1e-9, 0], [2e-9, 1e-9], [0, -1e-9]]
    ring = np.vstack([ring[:8], near[:2], ring[8:101], near[2:], ring[101:]])
    points, faces = filled([ring])
    assert len(np.unique(faces)) == len(points)


def test_one_small_fold_does_not_cost_the_whole_face_its_triangles():
    """The skin of a generated model often folds over itself: the outline crosses itself for a corner or two."""
    ring = outline(1500, 40)
    ring[[50, 53]] = ring[[53, 50]]
    ring[[700, 701]] = ring[[701, 700]]
    added, _, faces = M.fill([ring])
    points = np.vstack([ring, added])
    assert M.closes(faces, M._edges_of([ring]), len(points)) and len(np.unique(faces)) == len(points)
    assert len(added) > 500 and np.median(smallest_angles(points, faces)) > 40


def lobe(cx, count, r=20.0):
    """A circle through the origin, anticlockwise, from the origin round."""
    a = np.pi * (cx > 0) + np.linspace(0, 2 * np.pi, count, endpoint=False)
    return np.column_stack([cx + r * np.cos(a), r * np.sin(a)])


@pytest.mark.parametrize("second", ["side by side", "a hole"])
def test_an_outline_through_one_corner_twice_is_closed_without_folding_over(second):
    """Where two parts of a cut face touch at one corner, the outline goes through it twice. Read as two
    corners in one place, the face was thinned and then folded over: a tourist figure's leg came out with
    an edge of four faces (2026-12-17)."""
    a = lobe(-20, 400)
    if second == "side by side":
        b = lobe(20, 300)
        b[0] = a[0]                                      # (20 cos 180°, 20 sin 180°) + (20, 0) is not quite (0, 0)
    else:                                                # clockwise, from the corner it shares round to just before it
        h = lobe(-8, 150, 8)
        b = np.vstack([h[:1], h[1:][::-1]])
    ring = np.vstack([a, b])
    assert M._unpinched([ring]) is not None
    added, beside, faces = M.fill([ring])
    points = np.vstack([ring, added])
    t = points[faces]
    area = M._cross(t[:, 0], t[:, 1], t[:, 2])
    assert (area >= 0).all(), "nothing folded over"
    assert area.sum() == pytest.approx(M._area2(ring), rel=1e-9)
    # The corner gone through twice is one corner: so numbered, the face closes the outline.
    one = np.arange(len(points))
    one[len(a)] = 0
    assert M.closes(one[faces], one[M._edges_of([ring])], len(points))
    assert (beside < len(ring)).all()
    if second == "side by side":
        assert len(added) > 500 and np.median(smallest_angles(points, faces)) > 40, "each part gets even triangles"


def test_a_hole_touching_its_outline_gets_no_face_from_their_corner_to_itself():
    """Without corners inside, the corner a hole shares with its outline used to get a triangle of no size from
    one of its copies to the other: in the model, a face with one corner twice, and edges of four faces."""
    a, h = lobe(-20, 400), lobe(-8, 150, 8)
    hole = np.vstack([h[:1], h[1:][::-1]])
    rings = [a, hole]
    added, _, faces = M.fill(rings)
    points = np.vstack([*rings, added])
    one = np.arange(len(points))
    one[len(a)] = 0                                      # the corner they share is one corner
    assert not (one[faces] == np.roll(one[faces], 1, axis=1)).any()
    assert M.closes(one[faces], one[M._edges_of(rings)], len(points))
    t = points[faces]
    assert (M._cross(t[:, 0], t[:, 1], t[:, 2]) > 0).all()


def test_outlines_that_cross_each_other_are_still_closed():
    body, pin = outline(300, 40), outline(64, 8, (39, 0), 0)[::-1]
    added, _, faces = M.fill([body, pin])
    assert M.closes(faces, M._edges_of([body, pin]), len(body) + len(pin) + len(added))


def test_size_and_place_make_no_difference():
    ring = outline(500, 40, seed=8)
    _, faces = filled([ring])
    for scale, move in ((1e-3, 0), (1e3, 0), (1, 500)):
        assert len(M.fill([ring * scale + move])[2]) == pytest.approx(len(faces), rel=0.02)


def ball(radius=20.0):
    import trimesh

    b = trimesh.creation.icosphere(subdivisions=5, radius=radius)
    return np.asarray(b.vertices), np.asarray(b.faces)


@pytest.mark.parametrize("pins", [None, {"kind": "pin", "clearance": 0.2, "wall": 1.2, "unit": 1.0, "count": 1}])
def test_both_parts_of_a_cut_are_closed_and_their_faces_even(pins):
    import trimesh

    v, f = ball()
    out = CUT.cut(v, f, [0, 0, 3.3], [0.1, 0.2, 1], gap=10, connectors=pins)
    volumes = 0
    for part in (0, 1):
        mesh = trimesh.Trimesh(out["vertices"], out["faces"][out["part"] == part], process=False)
        mesh.remove_unreferenced_vertices()
        assert mesh.is_watertight and mesh.is_winding_consistent
        volumes += mesh.volume
    assert volumes == pytest.approx(trimesh.Trimesh(v, f).volume, rel=0.02)
    n = np.array([0.1, 0.2, 1]) / np.linalg.norm([0.1, 0.2, 1])
    t = out["vertices"][out["faces"]]
    cross = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    level = np.abs((t[:, 0] - [0, 0, 3.3]) @ n) < 1e-6
    face = (out["source"] < 0) & (out["part"] == 0) & level & (cross @ n > 0.999 * np.linalg.norm(cross, axis=1))
    long = np.stack([np.linalg.norm(t[:, i] - t[:, (i + 1) % 3], axis=1) for i in range(3)], axis=1)[face]
    angles = np.degrees(np.arcsin(np.clip(np.linalg.norm(cross[face], axis=1) * long.min(axis=1) / long.prod(axis=1), 0, 1)))
    assert np.median(angles) > 40


def test_without_pins_both_faces_have_the_same_corners():
    v, f = ball()
    out = CUT.cut(v, f, [0, 0, 3.3], [0, 0, 1], gap=0)
    low, up = (out["vertices"][np.unique(out["faces"][(out["source"] < 0) & (out["part"] == p)])] for p in (0, 1))
    assert len(low) > 100
    assert {tuple(p) for p in low.tolist()} == {tuple(p) for p in up.tolist()}
