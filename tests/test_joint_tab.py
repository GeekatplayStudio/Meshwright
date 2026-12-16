"""
The locking tab (engine/joint_tab.py): it goes into its slot at any angle and one way round only,
with exactly the clearance asked for, clicks or does not, and is as big as the cut face allows.
The fit is checked on the solids themselves (manifold3d), not on the numbers they were drawn from.
"""
import numpy as np
import pytest
import trimesh

manifold3d = pytest.importorskip("manifold3d")

from engine import connectors as CON  # noqa: E402
from engine import drawn_cut as D  # noqa: E402
from engine import joint_tab as TAB  # noqa: E402

SETTINGS = D.Settings("fdm", 1.2, {"tab": 0.2, "pin": 0.2, "dowel": 0.2, "snap": 0.2, "ball": 0.2})


def solid(points, faces, move=(0, 0, 0)):
    m = manifold3d.Manifold(manifold3d.Mesh64(np.asarray(points, np.float64) + np.asarray(move, np.float64),
                                              np.asarray(faces, np.uint64)))
    assert m.status() == manifold3d.Error.NoError
    return m


def tab_and_slot(angle=0.0, clearance=0.2, ridge=True, width=10.0, thick=6.0, depth=9.0, technology="fdm"):
    """The tab, and the hole it goes into, as closed solids on the plane z = 0."""
    tab, slot, facts = TAB.levels(width, thick, depth, clearance, ridge, technology)
    u, v, n = np.eye(3)
    out = []
    for shape in (tab, slot):
        points, faces, ring = TAB.lofted(shape, (0.0, 0.0), np.radians(angle), np.zeros(3), u, v, n, 1.0, 0, False)
        foot = np.column_stack([np.full(3, ring[0]), ring[2:], ring[1:-1]])
        mesh = trimesh.Trimesh(points, np.vstack([faces, foot]), process=False)
        assert mesh.is_watertight and mesh.is_winding_consistent and mesh.volume > 0
        out.append((points, mesh.faces))
    return out[0], out[1], facts


def left_over(tab, slot):
    """How much of the tab (mm3) would be inside the other part's material, above the cut face."""
    return float((tab - slot).trim_by_plane((0.0, 0.0, 1.0), 1e-9).volume())


def turned(points, degrees):
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    return points @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])


# ------------------------------------------------------------------ the shape
@pytest.mark.parametrize("ridge", [True, False])
@pytest.mark.parametrize("angle", [0, 90, 37])
def test_the_tab_goes_into_its_slot_and_not_turned_round(angle, ridge):
    (p, f), (q, g), facts = tab_and_slot(angle, ridge=ridge)
    slot = solid(q, g)
    assert left_over(solid(p, f), slot) == pytest.approx(0.0, abs=1e-9)
    assert facts["one_way"]
    for turn in (90, 180, 270):
        assert left_over(solid(turned(p, turn), f), slot) > 1.0, f"turned {turn} degrees it must not go in"


@pytest.mark.parametrize("size", [(10, 6, 9), (5.5, 3, 4.5), (4, 2, 3), (25, 10, 15), (8, 8, 8)])
@pytest.mark.parametrize("clearance, technology", [(0.2, "fdm"), (0.1, "resin"), (0.3, "fdm")])
def test_turned_round_it_stays_out_wherever_it_is_pushed_in_the_slot(size, clearance, technology):
    """The slot is wider than the tab, so a turned tab can shift: it must be stopped at every shift it has."""
    width, thick, depth = size
    (p, f), (q, g), facts = tab_and_slot(0, clearance, False, width, thick, depth, technology)
    if not facts["one_way"]:
        pytest.skip("too small for its clearance, and the preview says so")
    slot = solid(q, g)
    play = clearance + np.tan(np.radians(TAB.TAPER_DEG)) * depth
    worst = min(left_over(solid(turned(p, 180), f, (x * play, y * play, 0)), slot)
                for x in (-1, -0.5, 0, 0.5, 1) for y in (-1, -0.5, 0, 0.5, 1))
    assert worst > 0.01


@pytest.mark.parametrize("clearance", [0.0, 0.1, 0.2, 0.5])
def test_the_clearance_is_exact_on_the_flat_sides_and_nowhere_less(clearance):
    tab, slot, _ = TAB.levels(10, 6, 9, clearance, True, "fdm")
    tilt = np.radians(TAB.TAPER_DEG)
    # Beside the ridge, each side of the tab is a plane tipped in by the taper: the slot's side, square to it.
    outs = [np.interp(3.5, [lv[0] for lv in shape], [lv[1][0] for lv in shape]) for shape in (tab, slot)]
    assert (outs[1] - outs[0]) * np.cos(tilt) == pytest.approx(clearance, abs=1e-9)
    (p, f), (q, g), _ = tab_and_slot(0, clearance)
    if clearance:
        # The whole tab against the whole slot's walls, measured: corner to face both ways. The foot ring is
        # left out: there the tab runs into its own part, and the two cut faces meet.
        walls = trimesh.Trimesh(q, g, process=False)
        walls.update_faces(np.abs(walls.triangles[:, :, 2]).max(axis=1) > 1e-9)
        points = trimesh.Trimesh(p, f, process=False)
        points.update_faces(np.abs(points.triangles[:, :, 2]).max(axis=1) > 1e-9)
        samples, _ = trimesh.sample.sample_surface(points, 4000, seed=1)
        _, far, _ = trimesh.proximity.closest_point(walls, np.vstack([samples, p]))
        assert far.min() >= clearance - 1e-6
        assert far.min() == pytest.approx(clearance, abs=2e-3)


def test_the_slots_roof_clears_the_tabs_end():
    for c in (0.0, 0.1, 0.2):
        tab, slot, _ = TAB.levels(10, 6, 9, c)
        assert tab[-1][0] == 9 and slot[-1][0] == pytest.approx(9 + c + TAB.ROOF_MM)


def test_the_ridge_clicks_and_without_it_the_tab_slides_free():
    for ridge in (True, False):
        (p, f), (q, g), facts = tab_and_slot(ridge=ridge)
        slot = solid(q, g)
        # Drawn out of the slot step by step, as it is pushed in.
        catches = [left_over(solid(p, f, (0, 0, -out)), slot) for out in np.linspace(0, 9, 37)]
        assert catches[0] == pytest.approx(0, abs=1e-9), "home: nothing touches"
        assert (max(catches) > 0.5) == ridge
        assert facts["ridge"] == pytest.approx(0.5 if ridge else 0.0)
        if ridge:
            # On the wide sides only: the slot's narrow sides never have to give.
            crest = next(lv for lv in TAB.levels(10, 6, 9, 0.2)[0] if lv[0] == facts["crest"])
            moved = crest[1] + np.tan(np.radians(TAB.TAPER_DEG)) * crest[0]
            np.testing.assert_allclose(moved, [0, 0, 0.5, 0, 0.5], atol=1e-12)


def test_the_tab_tapers_and_its_base_is_rounded():
    tab, _, _ = TAB.levels(10, 6, 9, 0.2, ridge=False)
    spans = [np.ptp(corners, axis=0) for _, _, corners in tab]
    assert spans[0][0] == pytest.approx(10 + 2 * TAB.base_radius(6)), "wider at the foot"
    assert spans[-1][0] == pytest.approx(10 - 2 * 9 * np.tan(np.radians(TAB.TAPER_DEG)))
    widths = [s[0] for s in spans]
    assert all(a > b for a, b in zip(widths, widths[1:])), "narrower all the way up"


def test_a_tab_too_short_for_its_ridge_is_refused_in_words():
    with pytest.raises(CON.ConnectorError, match="no room for its click ridge.*turn the click off"):
        TAB.levels(10, 6, 2.0, 0.5, True)


# ------------------------------------------------------------------ on a cut face
def section(mesh, at=(0, 0, 0), normal=(0, 0, 1), scope="limb", unit=1.0):
    return D.Section(D.Model(mesh.vertices, mesh.faces), normal, at, scope, unit)


def auto(mesh, **kw):
    s = section(mesh, **kw)
    return s, D.plan(s, {"mode": "auto", "kind": "tab"}, [], SETTINGS)


def test_a_20_mm_limb_gets_the_trials_tab():
    _, plan = auto(trimesh.creation.cylinder(radius=10, height=60, sections=96))
    (tab,) = plan.joints
    assert not plan.said and (tab.width, tab.thick, tab.depth) == (10, 6, 9)
    assert abs(tab.x) < 0.1 and abs(tab.y) < 0.1


@pytest.mark.parametrize("turn", [0, 25, 90, 140])
def test_the_tab_turns_to_suit_a_long_face(turn):
    box = trimesh.creation.box([40, 12, 40])
    box.apply_transform(trimesh.transformations.rotation_matrix(np.radians(turn), [0, 0, 1]))
    s, plan = auto(box)
    (tab,) = plan.joints
    along = np.cos(tab.angle) * s.u + np.sin(tab.angle) * s.v
    wide = np.array([np.cos(np.radians(turn)), np.sin(np.radians(turn)), 0])
    assert abs(along @ wide) > 0.999, "its width along the face's length"
    assert tab.width >= 2 * tab.thick and tab.ok


@pytest.mark.parametrize("mesh", [trimesh.creation.cylinder(radius=r, height=60, sections=64) for r in (5, 8, 15, 40)]
                         + [trimesh.creation.box([14, 60, 50]), trimesh.creation.icosphere(subdivisions=3, radius=25),
                            trimesh.creation.cone(radius=25, height=60, sections=64)])
def test_an_auto_tab_passes_its_own_checks_wherever_it_goes(mesh):
    at = [0, 0, mesh.bounds.mean(axis=0)[2] + 0.01]
    _, plan = auto(mesh, at=at)
    assert len(plan.joints) == 1 and plan.joints[0].ok, plan.said
    tab = plan.joints[0]
    assert tab.limits["width_mm"][0] <= tab.width <= tab.limits["width_mm"][1]
    assert tab.limits["thick_mm"][0] <= tab.thick <= tab.limits["thick_mm"][1]
    assert tab.limits["depth_mm"][0] <= tab.depth <= tab.limits["depth_mm"][1]


def test_a_limb_too_thin_for_a_tab_says_so():
    _, plan = auto(trimesh.creation.cylinder(radius=3, height=40, sections=48))
    assert not plan.joints and [p["code"] for p in plan.said] == ["tab_narrow"]
    assert "too narrow for a locking tab. Use a pin" in plan.said[0]["message"]


def test_a_part_too_shallow_for_a_tab_says_so():
    _, plan = auto(trimesh.creation.box([30, 30, 6]), at=[0, 0, 0])
    assert [p["code"] for p in plan.said] == ["pin_deep"] and "thicker place" in plan.said[0]["message"]


def test_the_tab_goes_where_the_part_behind_is_deep_enough():
    """A slab with a tower off to one side: the face's middle has nothing behind it."""
    slab = manifold3d.Manifold.cube((60, 20, 12)).translate((-30, -10, -10))
    tower = manifold3d.Manifold.cube((20, 20, 40)).translate((10, -10, -1))
    m = (slab + tower).to_mesh64()
    mesh = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts, np.int64), process=False)
    s, plan = auto(mesh, at=[0, 0, 0])
    (tab,) = plan.joints
    assert tab.ok and 10 < s.point((tab.x, tab.y))[0] < 30 and tab.depth >= tab.thick, "under the tower"


@pytest.mark.parametrize("technology", ["fdm", "resin"])
def test_the_depth_on_auto_is_never_under_the_shortest_tab_nor_past_the_material(technology):
    """Over every thickness and clearance: it was rounded under the shortest, and the material blamed."""
    for clearance in np.arange(0, 1.01, 0.05):
        for thick in np.arange(TAB.THICK_MM[0], TAB.THICK_MM[1] + 0.01, 0.1):
            for ridge in (True, False):
                least = TAB.least_depth(thick, clearance, ridge, technology)
                for fits in (least, least + 0.1, least + 0.3, least + 0.7, 50.0):
                    assert least - 1e-9 <= TAB.auto_depth(thick, fits, least) <= fits + 1e-9
