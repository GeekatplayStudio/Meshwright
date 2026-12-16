"""Hollowing for resin (engine/hollow.py, engine/hollow_service.py)."""
import numpy as np
import pytest
import trimesh
from scipy.spatial import cKDTree

pytest.importorskip("manifold3d")
pytest.importorskip("skimage")

from engine import hollow as H  # noqa: E402


def _box(x=30.0, y=20.0, z=40.0):
    b = trimesh.creation.box((x, y, z))
    b.apply_translation([0, 0, z / 2])
    return b


def _ball(r=15.0, level=4):
    b = trimesh.creation.icosphere(level, radius=r)
    b.apply_translation([0, 0, r])
    return b


def _joined(mesh, out):
    v = np.vstack([mesh.vertices, out["inner_vertices"]])
    f = np.vstack([mesh.faces, out["inner_faces"] + len(mesh.vertices)])
    return v, f


# ---------------------------------------------------------------- the shell
def test_a_box_keeps_a_wall_of_the_thickness_asked_and_saves_the_rest():
    b = _box()
    out = H.plan(b.vertices, b.faces, wall_mm=2.0)
    assert len(out["cavities"]) == 1
    assert out["wall"]["min_mm"] >= 2.0 * (1 - H.WALL_TOLERANCE)
    assert out["wall"]["mean_mm"] == pytest.approx(2.0, abs=0.05)
    assert out["solid_mm3"] == pytest.approx(30 * 20 * 40)
    # The hollow is the box less 2 mm all round (its corners a little rounded by the grid).
    assert out["cavity_mm3"] == pytest.approx(26 * 16 * 36, rel=0.03)
    inner = trimesh.Trimesh(out["inner_vertices"], out["inner_faces"], process=False)
    assert inner.is_watertight and inner.volume < 0, "closed, facing into the hollow"
    assert out["cups"] == [] and not out["relevelled"]


def test_the_wall_holds_on_a_coarse_grid_by_moving_the_shell_in():
    b = _ball()
    out = H.plan(b.vertices, b.faces, wall_mm=2.0, voxel_mm=2.0)
    assert out["wall"]["min_mm"] >= 2.0 * (1 - H.WALL_TOLERANCE)


def test_the_voxel_is_a_quarter_of_the_wall_until_the_grid_gets_too_big():
    assert H.voxel_for([50, 50, 50], 2.0) == pytest.approx(0.5)
    big = H.voxel_for([400, 400, 400], 1.0)
    assert big > 0.25 and (405 / big) ** 3 == pytest.approx(H.MAX_CELLS, rel=0.05)


def test_it_works_in_the_models_own_units():
    b = _box(3.0, 2.0, 4.0)                                   # centimetres
    out = H.plan(b.vertices, b.faces, wall_mm=2.0, unit_mm=10.0)
    assert out["solid_mm3"] == pytest.approx(30 * 20 * 40)
    assert np.ptp(out["inner_vertices"][:, 0]) == pytest.approx(2.6, abs=0.05), "the shell in centimetres too"


def test_a_model_too_thin_to_hollow_says_so():
    plate = _box(40, 40, 3)
    out = H.plan(plate.vertices, plate.faces, wall_mm=2.0)
    assert out["cavities"] == [] and "nowhere thicker than two 2 mm walls" in H.thin_note(out)


def test_an_open_model_and_a_wall_out_of_range_are_refused_in_words():
    b = _box()
    with pytest.raises(H.HollowError, match="not a closed solid"):
        H.plan(b.vertices, b.faces[:-2], wall_mm=2.0)
    with pytest.raises(H.HollowError, match="from 1 to 10 mm"):
        H.plan(b.vertices, b.faces, wall_mm=0.5)


def test_two_parts_make_two_hollows():
    two = trimesh.util.concatenate([_box(20, 20, 20).apply_translation([-20, 0, 0]),
                                    _box(20, 20, 20).apply_translation([20, 0, 0])])
    out = H.plan(two.vertices, two.faces, wall_mm=2.0)
    assert len(out["cavities"]) == 2
    assert len(H.drain_points(out, 2)) == 4 and len(H.drain_points(out, 1)) == 2


def test_a_hollow_open_towards_the_plate_is_a_suction_cup():
    # A box with a pocket cut up into it from underneath: a cup upside down on the plate.
    shell = _box(30, 30, 20).difference(_box(20, 20, 15))
    out = H.plan(shell.vertices, shell.faces, wall_mm=2.0)
    assert len(out["cups"]) == 1 and out["cups"][0]["volume_mm3"] == pytest.approx(20 * 20 * 15, rel=0.1)
    assert "suction cup" in H.cup_warning(out["cups"]) and H.cup_warning([]) == ""
    # Stood the other way up it is a bowl, open upwards: no cup.
    bowl = shell.copy()
    bowl.apply_transform(trimesh.transformations.rotation_matrix(np.pi, [1, 0, 0]))
    bowl.apply_translation([0, 0, -bowl.bounds[0][2]])
    assert H.plan(bowl.vertices, bowl.faces, wall_mm=2.0)["cups"] == []


# ---------------------------------------------------------------- the lighter shell (2.17.0)
def _ell():
    """An L: a re-entrant edge, round which the inner wall curves towards the outside.
    There a long flat triangle across the curve comes nearer the outside than its corners."""
    import manifold3d as M

    ell = M.Manifold.cube([40, 16, 12]) + M.Manifold.cube([16, 16, 36])
    mesh = ell.to_mesh()
    return trimesh.Trimesh(np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts), process=False)


def _exact_wall(model, out, spacing=0.1):
    """The wall measured another way: points on the inner shell every `spacing` mm, each to
    the nearest point on the model's own triangles (not to points sampled on them)."""
    pts = H.surface_points(out["inner_vertices"], out["inner_faces"], spacing)
    # Only the thinnest need the exact (slow) answer: found first by points on the model
    # 0.25 mm apart, which read at most about 0.006 mm thick at a 2 mm wall.
    rough = cKDTree(H.surface_points(model.vertices, model.faces, 0.25)).query(pts, workers=-1)[0]
    near = np.nonzero(rough <= rough.min() + 0.02)[0]
    near = near[np.argsort(rough[near])[:20_000]]
    _, dist, _ = trimesh.proximity.closest_point(model, pts[near])
    return dist


@pytest.mark.parametrize("model", [_box(), _ball(), _ell()], ids=["box", "ball", "ell"])
def test_the_inner_shell_is_simplified_and_its_wall_measured_another_way_still_holds(model):
    pytest.importorskip("fast_simplification")
    out = H.plan(model.vertices, model.faces, wall_mm=2.0)
    shell = out["shell"]
    assert shell["simplified"] == 1 and shell["faces"] <= 0.4 * shell["faces_made"]
    inner = trimesh.Trimesh(out["inner_vertices"], out["inner_faces"], process=False)
    assert inner.is_watertight and inner.is_winding_consistent and inner.volume < 0, "closed, facing into the hollow"
    # Measured on the model's triangles at 0.1 mm, the thinnest wall is what the plan says
    # (it measures against points on them, so it may read a hair thick), and it holds.
    exact = _exact_wall(model, out)
    assert exact.min() >= 2.0 * (1 - H.WALL_TOLERANCE)
    assert exact.min() == pytest.approx(out["wall"]["min_mm"], abs=0.01)
    assert out["cavity_mm3"] == pytest.approx(sum(c["volume_mm3"] for c in out["cavities"]))


def test_simplifying_costs_at_most_a_hundredth_of_the_wall(monkeypatch):
    pytest.importorskip("fast_simplification")
    model = _ell()
    lighter = H.plan(model.vertices, model.faces, wall_mm=2.0)
    assert lighter["shell"]["simplified"] == 1
    # The same model with the shell as made: at most 1 % of the wall thicker.
    monkeypatch.setattr(H, "_simplifier", lambda: None)
    made = H.plan(model.vertices, model.faces, wall_mm=2.0)
    assert lighter["wall"]["min_mm"] >= made["wall"]["min_mm"] - H.SHELL_WALL_SHARE * 2.0 - 1e-3
    assert lighter["cavity_mm3"] == pytest.approx(made["cavity_mm3"], rel=H.SHELL_VOLUME_SHARE)


def test_without_fast_simplification_the_shell_is_kept_as_marching_cubes_made_it(monkeypatch):
    monkeypatch.setattr(H, "_simplifier", lambda: None)
    b = _ball()
    out = H.plan(b.vertices, b.faces, wall_mm=2.0)
    assert out["shell"]["simplified"] == 0 and out["shell"]["faces"] == out["shell"]["faces_made"] > 10_000
    assert out["wall"]["min_mm"] >= 2.0 * (1 - H.WALL_TOLERANCE)
    v, f = _joined(b, out)
    made = H.drill(v, f, H.drain_points(out), outer_faces=len(b.faces))
    assert trimesh.Trimesh(made["vertices"], made["faces"], process=False).is_watertight


def test_the_wall_as_made_is_measured_over_its_faces_not_only_its_corners(monkeypatch):
    # Round the L's re-entrant edge each marching-cubes triangle is a chord whose middle
    # sits nearer the outside than its corners: 2.7.0 read the corners, and read thick.
    monkeypatch.setattr(H, "_simplifier", lambda: None)
    ell = _ell()
    out = H.plan(ell.vertices, ell.faces, wall_mm=2.0)
    corners = cKDTree(H.surface_points(ell.vertices, ell.faces, 0.05)).query(out["inner_vertices"])[0]
    exact = _exact_wall(ell, out)
    assert corners.min() > exact.min() + 0.004, "the corners alone miss the thinnest wall"
    assert out["wall"]["min_mm"] == pytest.approx(exact.min(), abs=0.005)


class _Thinning:
    """A simplifier that pushes the shell towards the outside: it must be refused."""

    def __init__(self, grow):
        import fast_simplification

        self.real, self.grow = fast_simplification, grow

    def simplify(self, verts, faces, **kw):
        sv, sf = self.real.simplify(verts, faces, **kw)
        return sv * self.grow, sf                       # handed over about the origin


def test_a_simplified_shell_that_would_thin_the_wall_is_put_back_as_made(monkeypatch):
    pytest.importorskip("fast_simplification")
    b = _ball()
    # 0.4 % bigger about the hollow's middle (13 mm out): the wall 0.05 mm thinner. That
    # is above the 5 % line (1.9 mm), so only the 1 % rule refuses it.
    monkeypatch.setattr(H, "_simplifier", lambda: _Thinning(1.004))
    out = H.plan(b.vertices, b.faces, wall_mm=2.0)
    assert out["shell"]["simplified"] == 0 and out["shell"]["faces"] == out["shell"]["faces_made"]
    assert out["wall"]["min_mm"] >= 1.99

    class Broken:
        @staticmethod
        def simplify(*_, **__):
            raise RuntimeError("no")
    monkeypatch.setattr(H, "_simplifier", lambda: Broken)
    assert H.plan(b.vertices, b.faces, wall_mm=2.0)["shell"]["simplified"] == 0


def test_a_surface_that_crosses_itself_is_found_and_a_closed_one_is_known():
    a = _box(10, 10, 10)
    apart = trimesh.util.concatenate([a, a.copy().apply_translation([20, 0, 0])])
    through = trimesh.util.concatenate([a, a.copy().apply_translation([5, 5, 5])])
    assert not H._crossings(apart.vertices, apart.faces).any()
    assert not H._crossings(_ball().vertices, _ball().faces).any()
    crossed = H._crossings(through.vertices, through.faces)
    assert crossed[:12].any() and crossed[12:].any(), "both boxes are told"
    assert H._closed(a.faces)
    assert not H._closed(a.faces[:-1]), "a hole"
    flipped = a.faces.copy()
    flipped[0] = flipped[0][::-1]
    assert not H._closed(flipped), "a face wound the other way"


def test_a_ray_hit_that_double_precision_does_not_confirm_is_no_crossing(monkeypatch):
    # Embree works in single precision and reported crossings on a sound torus shell
    # (along sliver edges, 40 mm out). Here it is made to report one on two boxes apart.
    a = _box(10, 10, 10)
    apart = trimesh.util.concatenate([a, a.copy().apply_translation([20, 0, 0])])
    caster = type(trimesh.Trimesh(apart.vertices, apart.faces, process=False).ray)
    real = caster.intersects_id

    def with_a_false_hit(self, origins, directions, **kw):
        tri, ray, where = real(self, origins, directions, **kw)
        # Every edge of the first box "meets" a face of the second, 1 mm along.
        mine = np.nonzero(np.asarray(origins)[:, 0] < 10)[0]
        return (np.concatenate([tri, np.full(len(mine), 12)]), np.concatenate([ray, mine]),
                np.concatenate([where, np.asarray(origins)[mine] + np.asarray(directions)[mine]]))

    monkeypatch.setattr(caster, "intersects_id", with_a_false_hit)
    assert not H._crossings(apart.vertices, apart.faces).any()
    # Without the double-precision question the false hit would have counted.
    monkeypatch.setattr(H, "_segment_meets_triangle", lambda p0, p1, tri: np.ones(len(p0), dtype=bool))
    assert H._crossings(apart.vertices, apart.faces).any()


def test_a_segment_is_asked_against_a_triangle_in_double_precision():
    tri = np.array([[[40.0, 40.0, 40.0], [40.003, 40.0, 40.0], [40.0, 40.003, 40.0]]])  # a sliver's size, 40 mm out
    def meets(p0, p1):
        return bool(H._segment_meets_triangle(np.array([p0]), np.array([p1]), tri)[0])
    assert meets([40.001, 40.001, 39.0], [40.001, 40.001, 41.0]), "through it"
    assert not meets([40.0, 39.999999, 39.0], [40.0, 39.999999, 41.0]), "a millionth of a mm beside it"
    assert meets([40.0015, 40.0, 39.0], [40.0015, 40.0, 41.0]), "through an edge counts"
    assert not meets([40.001, 40.001, 40.0], [40.001, 40.001, 41.0]), "ending on it does not (a corner of the shell)"


def test_a_share_that_crosses_itself_gives_way_to_the_next_not_to_the_shell_as_made(monkeypatch):
    pytest.importorskip("fast_simplification")
    b = _ball()
    real = H._crossings
    calls = []

    def first_crosses(v, f):
        calls.append(len(f))
        return np.ones(len(f), dtype=bool) if len(calls) == 1 else real(v, f)

    monkeypatch.setattr(H, "_crossings", first_crosses)
    out = H.plan(b.vertices, b.faces, wall_mm=2.0)
    shell = out["shell"]
    assert shell["simplified"] == 1 and len(calls) == 2
    assert shell["faces"] == calls[1] and calls[0] < shell["faces"] <= 0.4 * shell["faces_made"]


def _rippled(r=30.0, level=5):
    """A ball with ripples about 1 mm round under a 2 mm wall: the inner shell is creased,
    as under hair, cloth folds and fingers. Its fewest-faces share thins the wall too far."""
    s = trimesh.creation.icosphere(level, radius=r)
    d = s.vertices / np.linalg.norm(s.vertices, axis=1)[:, None]
    bump = (1 + 0.12 * np.sin(9 * d[:, 0]) * np.sin(7 * d[:, 1]) * np.sin(8 * d[:, 2])
            + 0.04 * np.sin(31 * d[:, 0] + 3) * np.sin(27 * d[:, 2]))
    return trimesh.Trimesh(s.vertices * bump[:, None], s.faces, process=False)


def test_a_creased_shell_is_simplified_and_its_wall_still_holds(monkeypatch):
    pytest.importorskip("fast_simplification")
    model = _rippled()
    out = H.plan(model.vertices, model.faces, wall_mm=2.0)
    shell = out["shell"]
    # 2.17.0 as first written threw it all away: 15 % thinned the wall, and 35 % was taken
    # for turned over in the creases.
    assert shell["simplified"] == 1 and shell["faces"] <= 0.4 * shell["faces_made"]
    exact = _exact_wall(model, out)
    assert exact.min() >= 2.0 * (1 - H.WALL_TOLERANCE)
    assert exact.min() == pytest.approx(out["wall"]["min_mm"], abs=0.01)
    # Sound faces in the creases face the way the shell as made does; one turned over does not.
    monkeypatch.setattr(H, "_simplifier", lambda: None)
    made = H.plan(model.vertices, model.faces, wall_mm=2.0)
    facing = H._made_faces(made["inner_vertices"], made["inner_faces"])
    assert H._facing_into_hollow(out["inner_vertices"], out["inner_faces"], facing)
    turned = out["inner_faces"].copy()
    turned[100] = turned[100][::-1]
    assert not H._facing_into_hollow(out["inner_vertices"], turned, facing)


def _plate_with_lumps():
    """A plate with three balls joined on: manifold3d leaves it long thin triangles, up to
    240 times longer than wide."""
    import manifold3d as M

    plate = M.Manifold.cube((62, 24, 4.5))
    for i in range(3):
        plate = plate + M.Manifold.sphere(7, 48).translate((10 + i * 14, 12, 5))
    mesh = plate.to_mesh()
    return trimesh.Trimesh(np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts), process=False)


def test_long_thin_triangles_are_covered_by_points_for_their_area_not_their_length():
    # 2.7.0 laid a square grid the size of each triangle's longest edge over it: 16 points
    # for every one needed here, 18 million on a 120 mm plate, and a hollow 8 times slower.
    model = _plate_with_lumps()
    spacing = 0.125
    pts = H.surface_points(model.vertices, model.faces, spacing)
    assert len(pts) <= 1.5 * model.area / spacing ** 2
    # And still no gap: every point of the surface within the spacing of one.
    rng = np.random.default_rng(3)
    probe, _ = trimesh.sample.sample_surface(model, 50_000, seed=rng)
    assert cKDTree(pts).query(probe)[0].max() <= 0.75 * spacing


def test_drain_holes_find_the_simplified_inner_wall():
    pytest.importorskip("fast_simplification")
    b = _ball()
    out = H.plan(b.vertices, b.faces, wall_mm=2.0)
    assert out["shell"]["simplified"] == 1
    v, f = _joined(b, out)
    # Clicked from the outside: the ray meets the simplified wall 2 mm in.
    hole = H.drain_at(v, f, [15.0, 0.0, 15.0], [1.0, 0.0, 0.0])
    assert hole["depth"] == pytest.approx(2.0, abs=0.05)
    made = H.drill(v, f, H.drain_points(out) + [hole], outer_faces=len(b.faces))
    m = trimesh.Trimesh(made["vertices"], made["faces"], process=False)
    assert m.is_watertight and m.body_count == 1 and len(made["holes"]) == 3


# ---------------------------------------------------------------- drain holes and plugs
def test_drain_holes_open_the_hollow_and_leave_the_outside_alone():
    b = _ball()
    out = H.plan(b.vertices, b.faces, wall_mm=2.0)
    v, f = _joined(b, out)
    holes = H.drain_points(out)
    assert [h["kind"] for h in holes] == ["low", "high"]
    rgb = np.tile(np.array([[10, 20, 30]], dtype=np.uint8), (len(f), 1))
    uv = np.random.default_rng(1).random((len(f), 3, 2))
    made = H.drill(v, f, holes, outer_faces=len(b.faces), drain_mm=3.0, face_values={"rgb": rgb}, corner_uv=uv)
    m = trimesh.Trimesh(made["vertices"], made["faces"], process=False)
    assert m.is_watertight and m.is_winding_consistent and m.body_count == 1, "the hollow is open to the outside"
    assert len(made["face_values"]["rgb"]) == len(m.faces) and (made["face_values"]["rgb"] == [10, 20, 30]).all()
    assert made["corner_uv"].shape == (len(m.faces), 3, 2)
    assert [h["depth_mm"] for h in made["holes"]] == pytest.approx([2.0, 2.0], abs=0.1)
    # The low hole goes out through the bottom, the high one through the top.
    assert made["holes"][0]["way"][2] < -0.9 and made["holes"][1]["way"][2] > 0.9
    # Every vertex of the model further than a hole's size from both holes is where it was, exactly.
    moved, _ = cKDTree(made["vertices"]).query(b.vertices)
    far = cKDTree([h["point"] for h in made["holes"]]).query(b.vertices)[0] > 4.0
    assert (moved[far] == 0).all()
    # Volume: the solid less the hollow less two holes through the wall.
    expected = out["solid_mm3"] - out["cavity_mm3"] - 2 * np.pi * 1.5 ** 2 * 2.0
    assert m.volume == pytest.approx(expected, rel=0.02)


def test_a_face_cut_by_a_hole_keeps_its_own_texture():
    b = _ball()
    out = H.plan(b.vertices, b.faces, wall_mm=2.0)
    v, f = _joined(b, out)
    # uv = the corner's own x and y: a face cut in two must keep that exactly.
    uv = v[f][:, :, :2].copy()
    made = H.drill(v, f, H.drain_points(out, 1), outer_faces=len(b.faces), corner_uv=uv)
    corners = made["vertices"][made["faces"]][:, :, :2]
    on_walls = np.isclose(made["corner_uv"], corners, atol=1e-6).all(axis=(1, 2))
    assert on_walls.mean() > 0.95, "every face but the hole's own walls"


def test_a_clicked_hole_goes_in_where_the_model_is_hollow_and_nowhere_else():
    b = _ball()
    out = H.plan(b.vertices, b.faces, wall_mm=2.0)
    v, f = _joined(b, out)
    hole = H.drain_at(v, f, [15.0, 0.0, 15.0], [1.0, 0.0, 0.0])
    assert hole["depth"] == pytest.approx(2.0, abs=0.1) and hole["way"] == pytest.approx([1, 0, 0])
    made = H.drill(v, f, [hole], drain_mm=2.0, outer_faces=len(b.faces))
    assert trimesh.Trimesh(made["vertices"], made["faces"], process=False).is_watertight
    # A click a hair off the real surface (the view shows a lighter copy of a big model)
    # still finds the whole wall, from the outside in.
    for off in (0.3, -0.3):
        near = H.drain_at(v, f, [15.0 + off, 0.0, 15.0], [1.0, 0.0, 0.0])
        assert near["depth"] == pytest.approx(2.0, abs=0.1) and near["point"][0] == pytest.approx(13.0, abs=0.1)
    # A solid model has no hollow behind any spot.
    with pytest.raises(H.HollowError, match="too thick for a drain hole"):
        H.drain_at(b.vertices, b.faces, [15.0, 0.0, 15.0], [1.0, 0.0, 0.0])
    with pytest.raises(H.HollowError, match="Click on the model"):
        H.drain_at(v, f, [15.0, 0.0, 15.0], [0.0, 0.0, 0.0])


def test_plugs_stand_beside_the_model_a_little_smaller_than_the_holes():
    holes = [{"depth_mm": 2.0}, {"depth_mm": 3.0}]
    pv, pf = H.plugs(holes, drain_mm=3.0, bounds=[[-10, -10, 0], [10, 10, 30]])
    m = trimesh.Trimesh(pv, pf, process=False)
    parts = m.split(only_watertight=True)
    assert len(parts) == 2 and all(p.is_watertight for p in parts)
    assert pv[:, 0].min() >= 10 + H.PLUG_GAP_MM - 1e-9 and pv[:, 2].min() == pytest.approx(0)
    widths = sorted(np.ptp(p.vertices[:, 1]) for p in parts)
    assert widths[0] == pytest.approx(3.0 - 2 * H.PLUG_CLEARANCE_MM, abs=0.01)
    assert sorted(np.ptp(p.vertices[:, 2]) for p in parts) == pytest.approx([2.0, 3.0])


def test_the_saving_in_words():
    out = {"solid_mm3": 100_000.0, "cavity_mm3": 60_000.0}
    s = H.saved_words(out, price_per_litre=40)
    assert s == {"solid_ml": 100.0, "hollow_ml": 40.0, "saved_ml": 60.0, "saved_share": 0.6, "saved_cost": 2.4}
    assert H.saved_words(out)["saved_cost"] is None


# ---------------------------------------------------------------- the service
def _service(mesh=None, paint=False):
    from engine.service import MeshService

    svc = MeshService(autosave=False)
    mesh = mesh or _ball()
    p = None
    if paint:
        F = len(mesh.faces)
        p = {"slots": np.full(F, 2, dtype=np.uint8), "swatch": np.ones(F, dtype=np.uint8),
             "auto": np.ones(F, dtype=np.uint8), "hand": np.zeros(F, dtype=np.uint8),
             "palette": [{"slot": 1, "hex": "#FF0000"}, {"slot": 2, "hex": "#FFFFFF"}]}
    svc._commit(mesh, "init", guard=False, rgb=None, paint=p)
    return svc


def test_the_preview_changes_nothing_and_the_hollow_is_one_undo_step():
    svc = _service(paint=True)
    before = svc.current.id
    pre = svc.hollow_preview(wall_mm=2, price_per_litre=30)["hollow"]
    assert svc.current.id == before
    assert pre["cavities"] == 1 and pre["holes"] == 2 and pre["saved_ml"] > 0 and pre["saved_cost"] > 0
    assert pre["thinnest_mm"] >= 1.9 and pre["cup_warning"] == "" and pre["note"] == ""
    assert 0 < pre["inner_faces"] <= pre["inner_faces_made"]
    res = svc.hollow_model(wall_mm=2, plugs=True)
    st = svc.current
    assert res["success"] and st.operation == "hollow" and res["hollow"]["holes"] == 2 and res["hollow"]["plugs"] == 2
    assert st.mesh.is_watertight
    assert len(st.paint["slots"]) == len(st.mesh.faces) and set(np.unique(st.paint["slots"])) == {2}
    assert res["hollow"]["saved_ml"] == pre["saved_ml"], "worked out once, the same answer"
    svc.undo()
    assert svc.current.id == before


def test_the_outside_keeps_its_faces_texture_colours_and_paint_byte_for_byte_away_from_the_holes():
    b = _ball()
    F = len(b.faces)
    rng = np.random.default_rng(7)
    uv = rng.random((F, 3, 2))
    rgb = rng.integers(0, 255, (F, 3), dtype=np.uint8)
    svc = _service(b, paint=True)
    paint = dict(svc.current.paint, slots=rng.integers(1, 3, F, dtype=np.uint8))
    svc._commit(b, "paint", guard=False, uv=uv, rgb=rgb, paint=paint)
    svc.hollow_model(wall_mm=2)
    st = svc.current
    # Each face of the result whose corners are all the model's own, away from the holes,
    # is the model's face: same corners, same uv, colour and paint, to the bit.
    key = {tuple(sorted(map(bytes, b.vertices[f]))): i for i, f in enumerate(b.faces)}
    out_v = np.asarray(st.mesh.vertices)
    matched = 0
    for j, f in enumerate(np.asarray(st.mesh.faces)):
        i = key.get(tuple(sorted(map(bytes, out_v[f]))))
        if i is None:
            continue
        matched += 1
        corners = [bytes(x) for x in out_v[f]]
        order = [corners.index(bytes(x)) for x in b.vertices[b.faces[i]]]
        assert np.array_equal(st.uv[j][order], uv[i]) and np.array_equal(st.rgb[j], rgb[i])
        assert st.paint["slots"][j] == paint["slots"][i]
    assert matched >= F - 200, "all but the faces the two holes went through"


def test_a_hollow_model_is_not_hollowed_again_but_takes_more_holes():
    svc = _service()
    svc.hollow_model(wall_mm=2, holes_per_cavity=1)
    from engine.service import ServiceError
    with pytest.raises(ServiceError, match="hollow already"):
        svc.hollow_model(wall_mm=3)
    faces = len(svc.current.mesh.faces)
    res = svc.add_drain_hole(15.0, 0.0, 15.0, 1.0, 0.0, 0.0, drain_mm=2.5, plug=True)
    assert res["success"] and svc.current.operation == "add_drain" and res["drain"]["plug"]
    assert len(svc.current.mesh.faces) > faces and svc.current.mesh.is_watertight is not None
    with pytest.raises(ServiceError, match="no hollow behind"):
        # Straight down through the first hole: the ray runs on through the hollow and out the top.
        svc.add_drain_hole(0.0, 0.0, 0.0, 0.0, 0.0, -1.0)
    svc.undo()
    svc.undo()
    with pytest.raises(ServiceError, match="too thick for a drain hole"):
        svc.add_drain_hole(15.0, 0.0, 15.0, 1.0, 0.0, 0.0)


def test_a_model_saved_hollow_and_opened_again_still_takes_drain_holes():
    svc = _service()
    svc.hollow_model(holes_per_cavity=1)
    reopened = svc.current.mesh.copy()
    svc = _service(reopened)                     # no hollow in its history
    res = svc.add_drain_hole(15.0, 0.0, 15.0, 1.0, 0.0, 0.0)
    assert res["success"] and res["drain"]["depth_mm"] == pytest.approx(2.0, abs=0.15)


def test_the_saving_worked_out_is_for_this_model_not_the_last_one_opened():
    # State ids start at 1 again for each model: the saving must not carry over.
    svc = _service(_ball(20))
    ball = svc.hollow_preview()["hollow"]
    svc.clear()
    svc._commit(_box(60, 40, 30), "init", guard=False, rgb=None, paint=None)
    box = svc.hollow_preview()["hollow"]
    assert box["solid_ml"] == pytest.approx(72.0) and box["solid_ml"] != ball["solid_ml"]
    svc.hollow_model()
    assert svc.current.mesh.bounds[1][2] == pytest.approx(30.0)


def test_a_model_with_a_closed_space_inside_is_hollow_already():
    void = _ball(10)
    void.apply_translation([0, 0, 10])
    void.invert()
    model = trimesh.util.concatenate([_ball(20), void])
    with pytest.raises(H.HollowError, match="hollow inside already.*Add a drain hole"):
        H.plan(model.vertices, model.faces, wall_mm=2.0)
    # A part inside out on the outside is a case for Repair, not "hollow already".
    flipped = _box(10, 10, 10).apply_translation([40, 0, 0])
    flipped.invert()
    model = trimesh.util.concatenate([_ball(20), flipped])
    with pytest.raises(H.HollowError, match="inside out.*Repair"):
        H.plan(model.vertices, model.faces, wall_mm=2.0)


def test_a_part_buried_inside_another_is_taken_out_not_left_loose():
    eye = _ball(3)
    eye.apply_translation([0, 0, 17])
    model = trimesh.util.concatenate([_ball(20), eye])
    alone = H.plan(_ball(20).vertices, _ball(20).faces, wall_mm=2.0)
    out = H.plan(model.vertices, model.faces, wall_mm=2.0)
    assert out["buried_parts"] == 1 and len(out["buried"]) == len(eye.faces)
    assert out["cavity_mm3"] == pytest.approx(alone["cavity_mm3"], rel=1e-3)
    assert out["solid_mm3"] == pytest.approx(alone["solid_mm3"], rel=1e-6)
    svc = _service(model)
    assert svc.hollow_preview()["hollow"]["buried"] == 1
    svc.hollow_model()
    m = svc.current.mesh
    assert m.is_watertight and m.body_count == 1, "one shell, nothing loose inside"
    # A part only touching the outside, such as a nose half in the head, stays.
    nose = _ball(3)
    nose.apply_translation([0, -20, 20])
    out = H.plan(*_joined_parts(_ball(20), nose), wall_mm=2.0)
    assert out["buried_parts"] == 0


def _joined_parts(*meshes):
    m = trimesh.util.concatenate(list(meshes))
    return m.vertices, m.faces


def test_nothing_to_hollow_and_an_open_model_are_refused_in_words():
    from engine.service import ServiceError

    svc = _service(_box(40, 40, 3))
    assert svc.hollow_preview()["hollow"]["note"]
    with pytest.raises(ServiceError, match="nothing to hollow.*Nothing was changed"):
        svc.hollow_model()
    open_box = _box()
    open_box = trimesh.Trimesh(open_box.vertices, open_box.faces[:-2], process=False)
    svc = _service(open_box)
    with pytest.raises(ServiceError, match="Repair"):
        svc.hollow_preview()


def test_make_printable_hollows_for_resin_only_when_asked():
    from engine import printers

    resin = next(m for m in printers.catalogue()["machines"] if m["technology"] == "resin")
    svc = _service(_box())
    flow = svc.make_printable(resin["id"], steps=["hollow", "cost"])["flow"]
    step = flow["steps"][0]
    assert step["id"] == "hollow" and step["status"] == "done" and "drain holes" in step["detail"]
    svc = _service(_box())
    fdm = next(m for m in printers.catalogue()["machines"] if m["technology"] != "resin")
    flow = svc.make_printable(fdm["id"], steps=["hollow"])["flow"]
    assert flow["steps"][0]["status"] == "skipped" and "resin printers" in flow["steps"][0]["detail"]
    from engine import flow as FLOW
    assert "hollow" not in FLOW.DEFAULT_STEPS


def test_a_shell_that_is_not_closed_is_answered_in_words_on_every_manifold3d():
    """3 gives a status for such a shell and 4 raises its own error: neither reaches the person raw."""
    box = trimesh.creation.box(extents=(20, 20, 20))
    v, f = np.asarray(box.vertices), np.asarray(box.faces)
    assert H._drillable(v, f)
    assert not H._drillable(v, f[:-1])
    with pytest.raises(H.HollowError, match="Press Repair"):
        H.drill(v, f[:-1], [{"point": [0, 0, -10], "direction": [0, 0, -1]}], outer_faces=len(f) - 1)


def test_the_thinnest_wall_is_the_same_found_in_batches(monkeypatch):
    b = trimesh.creation.box((30, 20, 12))
    once = H.plan(b.vertices, b.faces, wall_mm=2.0)["wall"]["min_mm"]
    monkeypatch.setattr(H, "THIN_BATCH", 500)
    assert H.plan(b.vertices, b.faces, wall_mm=2.0)["wall"]["min_mm"] == pytest.approx(once, abs=H.WALL_SURE * 2.0)


def test_volumes_are_right_far_from_the_origin():
    b = _ball(20)
    out = H.plan(b.vertices + 1e6, b.faces, wall_mm=2.0)
    near = H.plan(b.vertices, b.faces, wall_mm=2.0)
    assert out["solid_mm3"] == pytest.approx(near["solid_mm3"], rel=1e-4)
    assert out["cavity_mm3"] == pytest.approx(near["cavity_mm3"], rel=1e-3)
