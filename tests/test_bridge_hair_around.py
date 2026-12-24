"""Bridge hair all round a shape: rows of bars on printed layers, rooted all round the painted
skin, each running out square to it to a wall that follows the shape and stands on the bed."""
import time

import numpy as np
import pytest
import shapely
import trimesh

from engine import bridge_hair, fur

pytest.importorskip("manifold3d")

LINE, LAYER = .45, .2


def standing(mesh):
    return mesh.apply_translation([0, 0, -mesh.bounds[0, 2]])


def cylinder(radius=10, height=20, sections=96):
    return standing(trimesh.creation.cylinder(radius=radius, height=height, sections=sections))


def sides(mesh, where=None):
    owners = np.abs(mesh.face_normals[:, 2]) < .5
    if where is not None:
        owners &= where(mesh.triangles_center)
    return owners.astype(int)


def hair(mesh, owners, limit=100000, **settings):
    return fur.plan(mesh, owners, [{"id": 1, "style": "hair", **settings}], max_strands=limit)[0]


def rowed_cm2(radius, height):
    """A standing cylinder's side where rows can go: not the bottom MIN_ROW_MM."""
    return 2 * np.pi * radius * (height - bridge_hair.MIN_ROW_MM) / 100


def rows(p):
    """The plan's strands as 2D segments, one list per row."""
    z = p["roots"][:, 2]
    return [np.stack([p["roots"][z == h, :2], p["tips"][z == h, :2]], axis=1) for h in np.unique(z)]


def test_a_cylinder_painted_all_round_gets_hair_on_every_side_pointing_straight_out():
    mesh = cylinder()
    p = hair(mesh, sides(mesh))
    angle = np.degrees(np.arctan2(p["roots"][:, 1], p["roots"][:, 0]))
    assert np.all(np.histogram(angle, bins=12, range=(-180, 180))[0] > 0)
    out = p["tips"][:, :2] - p["roots"][:, :2]
    radial = p["roots"][:, :2] / np.linalg.norm(p["roots"][:, :2], axis=1)[:, None]
    np.testing.assert_allclose(np.sum(out * radial, axis=1) / np.linalg.norm(out, axis=1), 1, atol=1e-3)
    np.testing.assert_allclose(p["tips"][:, 2], p["roots"][:, 2])
    assert p["span_mm"] == pytest.approx([20, 20], abs=.02)
    # A full mane gets a full ring: 2 lines thick, 20 mm out from the side all the way round.
    ring = shapely.Polygon(p["wall_rings"][0])
    assert len(p["wall_rings"]) == 2 and ring.area == pytest.approx(np.pi * 30.9**2, rel=.01)
    assert p["wall_area_mm2"] == pytest.approx(np.pi * (30.9**2 - 30**2), rel=.02)
    assert p["wall"][0, 2] == 0


def test_each_bar_is_one_piece_from_the_skin_into_the_wall_and_the_wall_clears_the_body():
    mesh = cylinder()
    p = hair(mesh, sides(mesh))
    bars, wall = fur.printable_parts(mesh, [p], 1)[1]
    body = fur.body_solid(mesh, 1)
    assert len(fur.pieces(bars)[0]) == len(p["roots"])
    assert (body ^ wall).volume() == 0
    assert abs((body ^ bars).volume()) < 1e-6
    # Every strand ends on the wall's inside and reaches half a line into it.
    inside = shapely.Polygon(p["wall_rings"][1])
    assert shapely.distance(shapely.points(p["tips"][:, :2]), inside.exterior).max() < 1e-6
    assert (wall ^ bars).volume() == pytest.approx(len(p["roots"]) * LINE * LAYER * LINE / 2, rel=.05)
    assert len((body + bars + wall).decompose()) == 1


def test_the_wall_clears_wider_shoulders_below_the_head():
    head = trimesh.creation.icosphere(subdivisions=4, radius=8).apply_translation([0, 0, 30])
    shoulders = trimesh.creation.box((70, 24, 24)).apply_translation([0, 0, 12])
    mesh = standing(trimesh.boolean.union([head, shoulders]))
    p = hair(mesh, sides(mesh, lambda c: c[:, 2] > 25))
    assert p["roots"][:, 2].min() > 24
    # The wall stands on the bed, so it goes round the shoulders with room to spare: the strands
    # towards them are longer than the hair length.
    assert len(p["wall_rings"]) == 2                     # hair all round the head: a full ring
    inside = shapely.Polygon(p["wall_rings"][1])
    assert inside.contains(shapely.box(-35, -12, 35, 12).buffer(2 * LINE))
    assert p["span_mm"][0] == pytest.approx(20, abs=.05) and p["span_mm"][1] > 27
    fur.printable_parts(mesh, [p], 1)        # the 3D check agrees: wall and bridges are clear


def test_strands_that_would_cross_in_a_concave_spot_are_left_out_and_said():
    # Two overlapping cylinders: where they meet, the skin curves inwards and strands converge.
    a = cylinder(10, 20).apply_translation([-7, 0, 0])
    b = cylinder(10, 20).apply_translation([7, 0, 0])
    mesh = trimesh.boolean.union([a, b])
    p = hair(mesh, sides(mesh))
    assert p["dropped"]["crossing"] > 0
    for row in rows(p):
        lines = shapely.linestrings(row)
        i, j = shapely.STRtree(lines).query(lines, predicate="dwithin", distance=1.5 * LINE - 1e-3)
        assert np.all(i == j), "two strands in a row come closer than one and a half lines"
    fur.printable_parts(mesh, [p], 1)


def test_one_painted_side_gets_only_its_own_stretch_of_wall():
    mesh = cylinder()
    whole = hair(mesh, sides(mesh))
    half = hair(mesh, sides(mesh, lambda c: c[:, 0] > 3))
    assert np.all(half["roots"][:, 0] > 2)
    assert half["wall_area_mm2"] < .6 * whole["wall_area_mm2"]
    assert half["wall"][0, 0] > -15
    fur.printable_parts(mesh, [half], 1)


def test_painting_only_the_top_is_refused_with_what_to_do():
    mesh = cylinder()
    with pytest.raises(ValueError, match="upright.*Paint the sides of the shape, not its top"):
        hair(mesh, (mesh.face_normals[:, 2] > .9).astype(int))


def test_strands_that_would_reach_past_60_mm_are_left_out_and_said():
    head = trimesh.creation.icosphere(subdivisions=3, radius=5).apply_translation([0, 0, 22])
    base = trimesh.creation.box((160, 160, 18)).apply_translation([0, 0, 9])
    mesh = standing(trimesh.boolean.union([head, base]))
    with pytest.raises(ValueError, match="more than 60 mm.*stands on the bed"):
        hair(mesh, sides(mesh, lambda c: c[:, 2] > 19))


def test_a_sloping_side_still_gets_rows_on_layers_and_skips_what_is_too_flat():
    ball = standing(trimesh.creation.icosphere(subdivisions=4, radius=15))
    p = hair(ball, np.ones(len(ball.faces), dtype=int), first_layer_mm=.3)
    levels = (p["roots"][:, 2] - .3) / LAYER - .5
    np.testing.assert_allclose(levels, np.round(levels), atol=1e-9)
    # Only skin that faces sideways enough carries roots, and the rest is counted.
    assert p["dropped"]["flat"] > 0
    assert np.abs(p["roots"][:, 2] - 15).max() <= 15 * .75
    fur.printable_parts(ball, [p], 1)


def test_about_250_strands_per_cm2_fit_at_rows_two_layers_apart():
    mesh = cylinder(10, 20, 128)
    p = hair(mesh, sides(mesh), density=1000)
    z = np.unique(p["roots"][:, 2])
    assert np.diff(z) == pytest.approx(2 * LAYER)
    assert len(p["roots"]) / rowed_cm2(10, 20) >= 250
    # Neighbours in a row keep one line of air between them at the root.
    for row in rows(p):
        root = row[:, 0]
        nearest = np.sort(np.linalg.norm(root[:, None] - root[None], axis=2), axis=1)[:, 1]
        assert nearest.min() >= 2 * LINE - 1e-6


def test_the_limit_counts_the_strands_made():
    mesh = cylinder()
    owners = sides(mesh)
    with pytest.raises(fur.TooManyStrands) as err:
        hair(mesh, owners, limit=100)
    assert round(err.value.density * mesh.area_faces[owners == 1].sum() / 100) <= 100


@pytest.mark.parametrize("radius, height", [(15, 40), (30, 60)])
def test_thousands_of_bars_are_planned_and_built_in_seconds(radius, height):
    mesh = cylinder(radius, height, 128)
    start = time.perf_counter()
    p = hair(mesh, sides(mesh))
    planned = time.perf_counter()
    bars, _ = fur.printable_parts(mesh, [p], 1)[1]
    built = time.perf_counter()
    print(f"{len(p['roots'])} bars: plan {planned - start:.2f} s, build {built - planned:.2f} s")
    assert 4500 <= len(p["roots"]) <= 20000
    assert len(fur.pieces(bars)[0]) == len(p["roots"])
    assert built - start < 20


def test_the_default_density_is_150_and_settles_at_what_the_line_of_air_allows():
    mesh = cylinder()
    p = hair(mesh, sides(mesh))
    # 150 asked: rows 4 layers apart, bars two lines apart, 139 per cm² of upright skin where
    # rows go. The plan's own figure counts all the painted side, the bottom 2 mm too.
    assert np.diff(np.unique(p["roots"][:, 2])) == pytest.approx(4 * LAYER)
    assert len(p["roots"]) / rowed_cm2(10, 20) == pytest.approx(100 / (4 * LAYER * 2 * LINE), rel=.03)
    assert p["per_cm2"] == pytest.approx(len(p["roots"]) / (mesh.area_faces[sides(mesh) == 1].sum() / 100))
    assert bridge_hair.MAX_SPAN_MM == 60


def noisy_sphere(amp, subdivisions=6, radius=15, seed=1):
    ball = trimesh.creation.icosphere(subdivisions=subdivisions, radius=radius)
    grow = 1 + amp / radius * np.random.default_rng(seed).standard_normal(len(ball.vertices))
    return standing(trimesh.Trimesh(ball.vertices * grow[:, None], ball.faces, process=False))


def fused(mesh, p):
    """Strands with model at the middle of the layer above or below, from a line beyond where they
    clear their own skin to the wall: the slicer would print it onto them."""
    v, f = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    zmin, zmax = v[:, 2][f].min(axis=1), v[:, 2][f].max(axis=1)
    z, level = np.unique(p["roots"][:, 2], return_inverse=True)
    d = p["tips"][:, :2] - p["roots"][:, :2]
    span = np.linalg.norm(d, axis=1)
    d /= span[:, None]
    hit = np.zeros(len(level), dtype=bool)
    for dz in (-LAYER, LAYER):
        cut = bridge_hair._slice(v, f, zmin, zmax, z + dz)
        for k in range(len(z)):
            row = np.flatnonzero(level == k)
            skin = shapely.linestrings(np.stack([cut["start"], cut["end"]], axis=1)[cut["level"] == k])
            side = np.column_stack([-d[row, 1], d[row, 0]]) * LINE / 2
            near = p["roots"][row, :2] + d[row] * (p["clear_mm"][row] + LINE)[:, None]
            far = p["roots"][row, :2] + d[row] * span[row, None]
            strips = shapely.polygons(np.stack([near - side, far - side, far + side, near + side, near - side], axis=1))
            if len(skin):
                hit[row[np.unique(shapely.STRtree(strips).query(skin, predicate="intersects")[1])]] = True
    return hit


@pytest.mark.parametrize("amp", [.1, .3])
def test_a_noisy_sphere_builds_and_crumbs_of_skin_cost_no_strand(amp):
    # Uneven skin leaves crumbs of a bar's embedded start outside the body. They used to make
    # the piece count disagree and refuse the whole area.
    mesh = noisy_sphere(amp)
    p = hair(mesh, np.ones(len(mesh.faces), dtype=int))
    planned = len(p["roots"])
    bars, wall = fur.printable_parts(mesh, [p], 1)[1]
    boxes, volumes = fur.pieces(bars)
    assert len(boxes) == len(p["roots"]) > 100
    # Whatever the build left out is counted, and every piece left is a whole bar.
    assert planned - len(p["roots"]) <= p["dropped"]["body"]
    assert volumes.min() > .9 * LINE * LAYER * 20
    assert abs((fur.body_solid(mesh, 1) ^ wall).volume()) == 0


def test_a_box_painted_all_round_gets_one_closed_ring_not_four_panels():
    mesh = standing(trimesh.creation.box((20, 20, 20)))
    p = hair(mesh, sides(mesh))
    assert p["wall_closed"] and len(p["wall_rings"]) == 2
    # The ring round the box at the hair length, two lines thick: its inside is the box grown by
    # 20 mm with rounded corners.
    inside = shapely.Polygon(p["wall_rings"][1])
    assert inside.area == pytest.approx(20 * 20 + 4 * 20 * 20 + np.pi * 20**2, rel=.01)
    _, wall = fur.printable_parts(mesh, [p], 1)[1]
    assert len(wall.decompose()) == 1


def test_a_wall_on_one_side_stands_on_a_leg_at_each_end():
    mesh = standing(trimesh.creation.box((20, 20, 20)))
    p = hair(mesh, (mesh.face_normals[:, 0] > .9).astype(int))
    assert not p["wall_closed"]
    wall = shapely.union_all([shapely.Polygon(r) for r in p["wall_rings"]])
    height = p["wall"][1, 2] - p["wall"][0, 2]
    # In front of the strands the wall is two lines thick, 20 mm out; at each end a leg runs out
    # a quarter of the wall's height beyond that.
    front = wall & shapely.box(0, -9, 60, 9)
    assert front.bounds[0] == pytest.approx(30) and front.bounds[2] == pytest.approx(30 + 2 * LINE)
    for end in (wall & shapely.box(0, 9, 60, 60), wall & shapely.box(0, -60, 60, -9)):
        assert end.bounds[2] - (30 + 2 * LINE) > .9 * bridge_hair.LEG_SHARE * height
    bars, solid = fur.printable_parts(mesh, [p], 1)[1]
    assert len(solid.decompose()) == 1 and len(fur.pieces(bars)[0]) == len(p["roots"])


def test_a_small_box_painted_all_round_still_gets_a_closed_ring():
    # 20 mm hair round a 10 mm box: the strands' own stretches cover under half the ring, but the
    # hair goes all the way round.
    mesh = standing(trimesh.creation.box((10, 10, 10)))
    p = hair(mesh, sides(mesh))
    assert p["wall_closed"] and len(p["wall_rings"]) == 2


def test_a_partial_wall_much_taller_than_it_is_long_is_printed_as_a_closed_ring():
    # Painted near the top of a tall column: a stretch about 30 mm long would stand 80 mm high.
    mesh = standing(trimesh.creation.box((20, 20, 80)).subdivide().subdivide().subdivide())
    p = hair(mesh, ((mesh.face_normals[:, 0] > .9) & (mesh.triangles_center[:, 2] > 60)).astype(int))
    assert p["wall"][1, 2] > bridge_hair.TALL * 30
    assert p["wall_closed"] and len(p["wall_rings"]) == 2


def test_strands_whose_stretch_of_wall_is_too_short_to_stand_are_left_out(monkeypatch):
    # One strand's stretch of wall is about 8 mm long; called too short, it and its strand go.
    monkeypatch.setattr(bridge_hair, "MIN_WALL_MM", 20)
    inner = shapely.box(-30, -30, 30, 30)
    region, closed, on_wall = bridge_hair._wall(inner, np.array([[30.0, 0]]), 2 * LINE, 5)
    assert not closed and region.is_empty and not on_wall.any()
    monkeypatch.setattr(bridge_hair, "MIN_WALL_MM", 5)
    region, closed, on_wall = bridge_hair._wall(inner, np.array([[30.0, 0]]), 2 * LINE, 5)
    assert not closed and on_wall.all() and region.area > 5 * 2 * LINE


def test_two_hair_areas_side_by_side_share_one_wall_between_them():
    # A two-colour mane: each half of the side its own area. Two walls at the seam would overlap.
    mesh = cylinder()
    owners = sides(mesh)
    owners[(owners == 1) & (mesh.triangles_center[:, 0] <= 0)] = 2
    plans = fur.plan(mesh, owners, [{"id": 1, "style": "hair"}, {"id": 2, "style": "hair"}], max_strands=100000)
    parts = fur.printable_parts(mesh, plans, 1)
    first, second = plans
    # One closed ring, printed by the first area; the second has no wall of its own.
    assert first["wall_closed"] and second["wall_closed"]
    assert [p["wall_with"] for p in plans] == [[2], [1]]
    assert len(parts[1]) == 2 and len(parts[2]) == 1 and second["wall_rings"] == []
    assert first["wall_area_mm2"] == pytest.approx(np.pi * (30.9**2 - 30**2), rel=.02)
    # Both areas' rows are on the same layers, and both reach the same wall, 20 mm out.
    np.testing.assert_allclose(np.unique(first["roots"][:, 2]), np.unique(second["roots"][:, 2]))
    wall = parts[1][1]
    for p in plans:
        assert p["span_mm"] == pytest.approx([20, 20], abs=.05)
        bars = parts[p["id"]][0]
        assert len(fur.pieces(bars)[0]) == len(p["roots"]) > 300
        assert (wall ^ bars).volume() == pytest.approx(len(p["roots"]) * LINE * LAYER * LINE / 2, rel=.05)
    # At the seam, strands of the two areas keep apart as strands of one do.
    every = [np.concatenate([p[k] for p in plans]) for k in ("roots", "tips")]
    for h in np.unique(every[0][:, 2]):
        row = every[0][:, 2] == h
        lines = shapely.linestrings(np.stack([every[0][row, :2], every[1][row, :2]], axis=1))
        i, j = shapely.STRtree(lines).query(lines, predicate="dwithin", distance=1.5 * LINE - 1e-3)
        assert np.all(i == j)
    assert (parts[1][0] ^ parts[2][0]).volume() == 0


def test_two_hair_areas_side_by_side_with_different_lengths_are_refused_in_words():
    mesh = cylinder()
    owners = sides(mesh)
    owners[(owners == 1) & (mesh.triangles_center[:, 0] <= 0)] = 2
    with pytest.raises(ValueError, match="share one cut-away wall.*same hair length.*leave a gap"):
        fur.plan(mesh, owners, [{"id": 1, "style": "hair", "name": "Mane"},
                                {"id": 2, "style": "hair", "name": "Tail", "length_mm": 30}], max_strands=100000)


def test_no_bar_lies_one_layer_above_a_ledge():
    # A post on a wide base whose top is at 10.15: a bar whose underside is at 10.2 has the base's
    # top layer (10.0 to 10.2, sliced at 10.1) printed right under it.
    base = trimesh.creation.cylinder(radius=25, height=10.15, sections=96).apply_translation([0, 0, 10.15 / 2])
    post = trimesh.creation.cylinder(radius=10, height=24.7, sections=96).apply_translation([0, 0, 10 + 12.35])
    mesh = standing(trimesh.boolean.union([base, post]))
    p = hair(mesh, sides(mesh, lambda c: (c[:, 2] > 10.16) & (np.hypot(c[:, 0], c[:, 1]) < 11)))
    assert p["dropped"]["body"] > 0
    assert p["roots"][:, 2].min() - LAYER / 2 > 10.2 + 1e-6
    assert not fused(mesh, p).any()
    fur.printable_parts(mesh, [p], 1)
    assert not fused(mesh, p).any()


def test_the_build_leaves_out_a_bar_with_a_ledge_in_the_layer_below_its_path():
    mesh = cylinder()
    p = hair(mesh, sides(mesh))
    made = len(p["roots"])
    # A thin flat plate added after planning, under the lowest row, 0.05 mm below its bars.
    z = p["roots"][:, 2].min()
    ledge = trimesh.creation.box((4, 4, .1)).apply_translation([22, 0, z - LAYER / 2 - .1])
    bars, _ = fur.printable_parts(trimesh.util.concatenate([mesh, ledge]), [p], 1)[1]
    assert 1 <= p["dropped"]["body"] <= 10 and len(p["roots"]) == made - p["dropped"]["body"]
    assert len(fur.pieces(bars)[0]) == len(p["roots"])


def test_rows_start_at_least_2_mm_above_the_plate():
    mesh = cylinder()
    p = hair(mesh, sides(mesh), first_layer_mm=.28)
    assert p["roots"][:, 2].min() - LAYER / 2 >= bridge_hair.MIN_ROW_MM - 1e-9
    # Rows are centred in the room they have, so the lowest is within one row step of that.
    step = np.diff(np.unique(p["roots"][:, 2]))[0]
    assert p["roots"][:, 2].min() - LAYER / 2 < bridge_hair.MIN_ROW_MM + step
    low = cylinder(10, 2.2)
    with pytest.raises(ValueError, match="2 mm above the plate.*Paint higher up"):
        hair(low, sides(low))


def test_faces_with_no_area_are_not_sides_and_give_no_lost_strands():
    mesh = cylinder()
    # The same cylinder with a zero-area sliver in every side face's place, all painted.
    v = np.asarray(mesh.vertices)
    sliver = np.column_stack([mesh.faces[:, 0], mesh.faces[:, 0], mesh.faces[:, 1]])
    degenerate = trimesh.Trimesh(v, np.concatenate([mesh.faces, sliver]), process=False)
    assert np.sum(degenerate.area_faces == 0) == len(mesh.faces)
    a = hair(mesh, sides(mesh))
    b = hair(degenerate, np.ones(len(degenerate.faces), dtype=int) * (np.arange(len(degenerate.faces)) >= 0)
             * np.r_[sides(mesh), np.ones(len(mesh.faces), dtype=int)])
    assert np.isfinite(b["tips"]).all()
    np.testing.assert_allclose(b["roots"], a["roots"])
    np.testing.assert_allclose(b["tips"], a["tips"])


def test_hair_above_lifted_spikes_keeps_the_rows_the_spikes_do_not_reach():
    # Subdivided, so the side is painted by height: a plain cylinder's side triangles span all of it.
    mesh = standing(trimesh.creation.cylinder(radius=10, height=30, sections=96).subdivide().subdivide().subdivide())
    owners = np.zeros(len(mesh.faces), dtype=int)
    upright, centre = np.abs(mesh.face_normals[:, 2]) < .5, mesh.triangles_center
    owners[upright & (centre[:, 2] > 15)] = 1
    owners[upright & (centre[:, 2] <= 15)] = 2
    plans = fur.plan(mesh, owners, [{"id": 1, "style": "hair"}, {"id": 2, "style": "porcupine", "lift": 1}],
                     max_strands=100000)
    planned = len(plans[0]["roots"])
    parts = fur.printable_parts(mesh, plans, 1)
    p = plans[0]
    assert p["dropped"]["areas"] > 0 and len(p["roots"]) == planned - p["dropped"]["areas"] - p["dropped"]["body"]
    # The spikes reach about 5 mm up from 15 mm: rows above them are all there.
    top = np.max(plans[1]["tips"][:, 2]) + 1
    assert np.sum(p["roots"][:, 2] > top) > 100
    assert (parts[1][0] ^ parts[2][0]).volume() < 1e-7


def test_later_areas_get_the_strands_hair_does_not_make():
    # Two columns far apart, so their walls do not meet. Hair makes fewer strands than it asks.
    a = cylinder(10, 20).apply_translation([-60, 0, 0])
    b = cylinder(10, 20).apply_translation([60, 0, 0])
    mesh = trimesh.util.concatenate([a, b])
    owners = sides(mesh)
    owners[(owners == 1) & (mesh.triangles_center[:, 0] > 0)] = 2
    alone = [fur.plan(mesh, np.where(owners == k, 1, 0), [{"id": 1, "style": "hair"}], max_strands=100000)[0]
             for k in (1, 2)]
    asked, made = alone[0]["requested"], len(alone[0]["roots"])
    assert made < asked
    limit = made + alone[1]["requested"]
    plans = fur.plan(mesh, owners, [{"id": 1, "style": "hair"}, {"id": 2, "style": "hair"}], max_strands=limit)
    assert [len(p["roots"]) for p in plans] == [made, len(alone[1]["roots"])]
    with pytest.raises(fur.TooManyStrands):
        fur.plan(mesh, owners, [{"id": 1, "style": "hair"}, {"id": 2, "style": "hair"}], max_strands=limit - 1)


def test_the_hair_length_setting_is_named_for_what_it_is():
    mesh = cylinder()
    with pytest.raises(ValueError, match=r"^Hair length \(mm\) must be between 10 and 60"):
        hair(mesh, sides(mesh), length_mm=5)


def test_a_second_plan_of_the_same_model_reuses_its_slices_and_follows_a_change():
    mesh = cylinder()
    first = hair(mesh, sides(mesh))
    again = hair(mesh, sides(mesh))
    np.testing.assert_array_equal(first["tips"], again["tips"])
    assert first["wall_rings"] == again["wall_rings"]
    mesh.apply_translation([5, 0, 0])
    moved = hair(mesh, sides(mesh))
    np.testing.assert_allclose(moved["tips"], first["tips"] + [5, 0, 0], atol=1e-9)
