"""
Pins and dowels across a cut (2.5.5): every part closed, the faces the cut does not
make kept exactly, the fit never tighter than the clearance asked for, keyed, each
outline pinned, and refusals in words where there is not enough material.
"""
import numpy as np
import pytest
import trimesh

from engine import connectors as CON
from engine import cut as CUT
from engine.service import MeshService, ServiceError

SPEC = {"clearance": 0.2, "wall": 1.2, "count": 2}


def _cut(mesh, kind, height=0.0, **kw):
    spec = dict(SPEC, kind=kind, **kw)
    return CUT.cut(mesh.vertices, mesh.faces, [0, 0, height], [0, 0, 1], keep="both", gap=5.0, connectors=spec)


def _cylinder(r=20.0, h=60.0):
    return trimesh.creation.cylinder(radius=r, height=h, sections=96)


@pytest.mark.parametrize("kind", ["pin", "dowel"])
def test_every_part_is_closed_and_the_untouched_faces_are_kept(kind):
    mesh = _cylinder()
    out = _cut(mesh, kind)
    whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
    assert whole.is_watertight and whole.is_winding_consistent and whole.volume > 0
    pieces = whole.split(only_watertight=False)
    assert all(p.is_watertight and p.volume > 0 for p in pieces)
    assert len(pieces) == (2 if kind == "pin" else 4)            # two parts, plus two dowels
    # A face the plane did not cross comes out with its very corners (the upper part moved by the gap).
    gap = out["info"]["connectors"]["gap_mm"]
    kept = np.flatnonzero(out["source"] >= 0)
    corners = whole.vertices[whole.faces[kept]]
    original = mesh.vertices[mesh.faces[out["source"][kept]]]
    upper = out["part"][kept] == 1
    original[upper] = original[upper] + [0, 0, gap]
    crossed = np.abs(np.sign(mesh.vertices[mesh.faces[out["source"][kept]]][:, :, 2]).sum(axis=1)) < 3
    np.testing.assert_allclose(corners[~crossed], original[~crossed], atol=1e-9)


def test_two_pins_of_different_sizes_key_the_parts():
    made = _cut(_cylinder(), "pin")["info"]["connectors"]
    assert made["count"] == 2 and made["keyed"]
    assert made["key_diameter_mm"] < made["diameter_mm"]


def test_the_gap_is_exactly_the_clearance_all_round():
    """Pin and hole are polygons with flat sides on their circles, turned alike: side faces side."""
    c = 0.2
    u, v = np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
    for r in (1.0, 5.0, 10.0):
        peg = CON.ring(np.zeros(3), u, v, CON.hole_radius(r))[:, :2]
        hole = CON.ring(np.zeros(3), u, v, CON.hole_radius(r + c))[:, :2]
        a, b = hole, np.roll(hole, -1, axis=0)
        gaps = CON._segment_distance(peg, a, b)
        np.testing.assert_allclose(gaps, c, atol=1e-9)
        round_pin = CON.ring(np.zeros(3), u, v, r, 4096)[:, :2]
        assert CON._segment_distance(round_pin, a, b).min() >= c - 1e-9


def test_a_printed_pin_meets_its_hole_with_the_clearance():
    """Measured on the cut model itself: the pin's corners against the hole's walls."""
    out = _cut(_cylinder(), "pin")
    made = out["info"]["connectors"]
    v, f, part = out["vertices"], out["faces"], out["part"]
    gap = made["gap_mm"]
    pin = v[np.unique(f[part == 0])]
    pin = pin[pin[:, 2] > 1e-6]                                   # what stands above the cut
    hole = v[np.unique(f[part == 1])]
    hole = hole[np.abs(hole[:, 2] - gap) < 1e-6]                   # the upper cut face, holes' mouths included
    from scipy.spatial import cKDTree
    d, _ = cKDTree(hole[:, :2]).query(pin[:, :2])
    assert d.min() == pytest.approx(made["clearance_mm"] / np.cos(np.pi / CON.SEGMENTS), abs=1e-6)


def test_pins_stand_clear_of_the_other_part():
    out = _cut(_cylinder(), "pin")
    made = out["info"]["connectors"]
    whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
    top_of_lower = whole.vertices[np.unique(whole.faces[out["part"] == 0])][:, 2].max()
    bottom_of_upper = whole.vertices[np.unique(whole.faces[out["part"] == 1])][:, 2].min()
    assert top_of_lower == pytest.approx(made["depth_mm"]) and bottom_of_upper > top_of_lower


def test_dowels_lie_beside_the_model_and_fit_both_holes():
    out = _cut(_cylinder(), "dowel")
    made = out["info"]["connectors"]
    v, f = out["vertices"], out["faces"]
    dowel = v[np.unique(f[out["part"] == 2])]
    model = v[np.unique(f[out["part"] < 2])]
    assert dowel[:, 0].min() > model[:, 0].max()
    assert np.ptp(dowel[:, 2]) == pytest.approx(made["dowel_length_mm"])
    assert made["dowel_length_mm"] == pytest.approx(2 * made["depth_mm"])


def _closed(out):
    whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
    return all(p.is_watertight and p.is_winding_consistent and p.volume > 0 for p in whole.split(only_watertight=False))


def test_each_leg_cut_through_gets_its_own_pin():
    legs = trimesh.util.concatenate([trimesh.creation.cylinder(radius=8, height=40, sections=64)
                                     .apply_translation([x, 0, 0]) for x in (-15, 15)])
    made = _cut(legs, "pin", count=1)["info"]["connectors"]
    assert made["count"] == 2 and made["outlines_without"] == 0
    assert [p["role"] for p in made["pins"]] == ["main", "extra"]


def test_a_small_outline_gets_a_pin_its_own_size():
    """A torso and an arm: the arm's pin is sized from the arm, not left out."""
    body = trimesh.util.concatenate([_cylinder(20), trimesh.creation.cylinder(radius=4, height=60, sections=48)
                                     .apply_translation([30, 0, 0])])
    out = _cut(body, "pin")
    made = out["info"]["connectors"]
    assert made["outlines_without"] == 0 and _closed(out)
    extra = [p for p in made["pins"] if p["role"] == "extra"]
    assert len(extra) == 1 and extra[0]["diameter_mm"] < made["diameter_mm"]


@pytest.mark.parametrize("kind", ["pin", "dowel"])
@pytest.mark.parametrize("shape", ["ball", "ball low", "cone", "slanted box"])
def test_sloping_sides_still_take_a_keyed_pair(kind, shape):
    """The key pin goes where the part behind is deep enough, not only where it is far."""
    if shape.startswith("ball"):
        mesh, height, normal = trimesh.creation.icosphere(subdivisions=4, radius=30), (-15 if "low" in shape else 0.01), [0, 0, 1]
    elif shape == "cone":
        mesh, height, normal = trimesh.creation.cone(radius=25, height=60, sections=96), 10, [0, 0, 1]
    else:
        mesh, height, normal = trimesh.creation.box([40, 30, 50]), 0, [0.3, 0.2, 1]
    spec = dict(SPEC, kind=kind)
    out = CUT.cut(mesh.vertices, mesh.faces, [0, 0, height], normal, keep="both", gap=5.0, connectors=spec)
    made = out["info"]["connectors"]
    assert made["keyed"] and made["count"] == 2 and _closed(out)
    assert all(p["depth_mm"] >= max(2, p["diameter_mm"] / 2) for p in made["pins"])


def test_a_hole_never_breaks_into_a_thin_feature_behind_the_cut():
    """A 2 mm bore starting 3 mm above the cut, off the pin's middle: the depth stops short of it."""
    box = trimesh.creation.box([40, 40, 50])
    bore = trimesh.creation.cylinder(radius=1, height=40, sections=24).apply_translation([2.5, 1.0, 3 + 20])
    import manifold3d
    m = manifold3d.Manifold(manifold3d.Mesh(np.asarray(box.vertices, np.float32), np.asarray(box.faces, np.uint32))) \
        - manifold3d.Manifold(manifold3d.Mesh(np.asarray(bore.vertices, np.float32), np.asarray(bore.faces, np.uint32)))
    got = m.to_mesh()
    mesh = trimesh.Trimesh(np.asarray(got.vert_properties)[:, :3], np.asarray(got.tri_verts), process=False)
    # A 10 mm pin's hole would reach the bore 3 mm up: refused, where nine rays once missed it.
    with pytest.raises(CUT.CutError, match="too thin for holes"):
        _cut(mesh, "pin", count=1)
    # Without the bore the same pin goes in: the bore was what stopped it.
    assert _cut(box, "pin", count=1)["info"]["connectors"]["diameter_mm"] == 10


def test_a_diameter_that_just_fits_is_taken():
    """What the size check calls the largest that fits is what the placing takes (hole corners counted)."""
    mesh = trimesh.creation.box([8.81, 8.81, 40])                # room 4.405 from the middle
    with pytest.raises(CUT.CutError, match="The largest that fits is 5.5 mm"):
        _cut(mesh, "pin", count=1, diameter=6)                   # fits by the circle, not by the corners
    assert _cut(mesh, "pin", count=1, diameter=5.5)["info"]["connectors"]["diameter_mm"] == 5.5


def test_no_key_pin_is_said_not_hidden():
    made = _cut(trimesh.creation.box([6, 30, 40]), "pin", diameter=2)["info"]["connectors"]
    assert not made["keyed"] and made["count"] == 1
    assert any("smallest size" in note for note in made["notes"])
    made = _cut(trimesh.creation.cylinder(radius=5, height=40, sections=64), "pin")["info"]["connectors"]
    assert not made["keyed"] and any("no room for a second" in note for note in made["notes"])


def test_a_typed_depth_has_a_floor():
    with pytest.raises(CUT.CutError, match="at least 5 mm deep"):
        _cut(_cylinder(), "pin", diameter=10, depth=0.3)


def test_a_model_made_in_centimetres_gets_millimetre_pins():
    mesh = _cylinder(2.0, 6.0)                                   # 4 cm across, in cm
    out = CUT.cut(mesh.vertices, mesh.faces, [0, 0, 0], [0, 0, 1], keep="both", gap=0.5,
                  connectors=dict(SPEC, kind="pin", unit=10.0, count=1))
    made = out["info"]["connectors"]
    assert made["diameter_mm"] == 10                             # 1 cm, not 10 cm
    whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
    top_of_lower = whole.vertices[np.unique(whole.faces[out["part"] == 0])][:, 2].max()
    assert top_of_lower == pytest.approx(made["depth_mm"] / 10)
    dowel = CUT.cut(mesh.vertices, mesh.faces, [0, 0, 0], [0, 0, 1], keep="both", gap=0.5,
                    connectors=dict(SPEC, kind="dowel", unit=10.0, count=1))
    v, f, part = dowel["vertices"], dowel["faces"], dowel["part"]
    beside = v[np.unique(f[part == 2])][:, 0].min() - v[np.unique(f[part < 2])][:, 0].max()
    assert beside == pytest.approx(1.0)                          # 10 mm, as one centimetre


def test_many_outlines_are_quick():
    import time
    posts = trimesh.util.concatenate([trimesh.creation.cylinder(radius=3, height=20, sections=32)
                                      .apply_translation([x * 10, y * 10, 0]) for x in range(7) for y in range(7)])
    began = time.perf_counter()
    made = _cut(posts, "pin", count=1)["info"]["connectors"]
    assert made["count"] == CON.MAX_PINS and made["outlines_without"] == 49 - CON.MAX_PINS
    assert time.perf_counter() - began < 5


def test_too_narrow_or_too_shallow_is_refused_in_words():
    with pytest.raises(CUT.CutError, match="too narrow for a pin"):
        _cut(trimesh.creation.cylinder(radius=2, height=30), "pin")
    with pytest.raises(CUT.CutError, match="only room for"):
        _cut(_cylinder(), "pin", depth=40, count=1)
    with pytest.raises(CUT.CutError, match="does not fit this cut face"):
        _cut(_cylinder(r=6), "pin", diameter=10)


# ------------------------------------------------------------------ the service
@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    s = MeshService(log=lambda m, level="info": None, autosave=False)
    yield s
    s.close()


def test_the_service_cuts_with_pins_colours_them_and_undo_puts_it_back(svc):
    mesh = _cylinder()
    svc.file_path = "post.stl"
    rgb = np.tile(np.array([[200, 30, 30]], np.uint8), (len(mesh.faces), 1))
    svc._commit(mesh, "load", guard=False, rgb=rgb)
    faces = len(svc.current.mesh.faces)
    res = svc.cut_plane([0, 0, 1], 30.0, "both", 5.0, {"kind": "dowel", "count": 2})
    made = res["cut"]["connectors"]
    assert res["success"] and made["kind"] == "dowel" and made["count"] == 2 and made["wall_mm"] == 1.2, made
    assert len(svc.current.shells) == 4
    assert (svc.current.rgb == [200, 30, 30]).all(), "the holes and dowels take the cut face's colour"
    svc.undo()
    assert len(svc.current.mesh.faces) == faces


def test_pins_need_both_parts(svc):
    svc.file_path = "post.stl"
    svc._commit(_cylinder(), "load", guard=False)
    with pytest.raises(ServiceError, match="Keep both parts"):
        svc.cut_plane([0, 0, 1], 30.0, "above", None, {"kind": "pin"})
    assert svc.cut_plane([0, 0, 1], 30.0, "both", None, {"kind": "none"})["success"]


# ------------------------------------------------------------------ snap pins and ball joints (2.12.0)
@pytest.mark.parametrize("kind", ["snap", "ball"])
def test_snap_pins_and_ball_joints_leave_every_part_closed(kind):
    out = _cut(_cylinder(), kind)
    whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
    assert whole.is_watertight and whole.is_winding_consistent
    pieces = whole.split(only_watertight=False)
    assert len(pieces) == 2 and all(p.is_watertight and p.volume > 0 for p in pieces)
    made = out["info"]["connectors"]
    lower_top = whole.vertices[np.unique(whole.faces[out["part"] == 0])][:, 2].max()
    upper_bottom = whole.vertices[np.unique(whole.faces[out["part"] == 1])][:, 2].min()
    assert upper_bottom > lower_top, "shown apart: the ball or pins stand clear of the other part"
    assert made["kind"] == kind


def test_a_snap_pins_ridge_clicks_into_its_groove_with_the_clearance():
    d, depth, c = 6.0, 9.0, 0.2
    peg, hole, proud = CON.snap_profiles(d, depth, c, "fdm")
    crest = max(peg[:-1], key=lambda p: p[0])
    groove = max(hole[:-1], key=lambda p: p[0])
    assert crest[1] == pytest.approx(groove[1]), "the ridge sits in the groove"
    assert groove[0] - crest[0] == pytest.approx(c), "once in, the clearance all round"
    assert crest[0] - hole[0][0] == pytest.approx(proud), "what has to give on the way in"
    assert 0 < crest[1] < depth and peg[-1] == (0.0, depth)


def test_a_ball_clicks_past_the_mouth_turns_and_sits_with_the_clearance():
    D, c = 10.0, 0.2
    ball, socket, facts = CON.ball_profiles(D, c, "fdm")
    R = D / 2
    mouth = socket[0][0]
    assert mouth < R, "narrower than the ball: it clicks in and stays"
    assert R - mouth == pytest.approx(CON.BALL_GRIP_MM["fdm"] / 2)
    assert ball[0][0] + c < mouth, "the neck turns in the mouth"
    # Joined, the upper face sits `gap` above the lower one: every socket point is R + c
    # from the ball's centre, and every ball point R.
    centre = facts["gap"] + np.sqrt((R + c) ** 2 - mouth ** 2)
    for r, h in socket:
        assert np.hypot(r, h + facts["gap"] - centre) == pytest.approx(R + c, abs=1e-9)
    for r, h in ball[1:]:
        assert np.hypot(r, h - centre) == pytest.approx(R, abs=1e-9)
    assert facts["gap"] >= CON.BALL_GAP_MM and 10 < facts["tilt"] < 80


def test_the_ball_joint_on_the_model_says_how_it_moves():
    made = _cut(_cylinder(), "ball")["info"]["connectors"]
    assert made["count"] == 1 and made["keyed"] is False
    assert made["ball_diameter_mm"] == made["diameter_mm"] >= CON.BALL_MIN_MM
    assert made["apart_mm"] >= CON.BALL_GAP_MM and made["tilt_deg"] > 0
    assert made["socket_depth_mm"] == made["depth_mm"]


def test_a_ball_joint_is_for_one_limb_and_needs_room():
    legs = trimesh.util.concatenate([trimesh.creation.cylinder(radius=8, height=40, sections=64)
                                     .apply_translation([x, 0, 0]) for x in (-15, 15)])
    with pytest.raises(CUT.CutError, match="joins one limb"):
        _cut(legs, "ball")
    with pytest.raises(CUT.CutError, match="too narrow for a ball of 4 mm"):
        _cut(_cylinder(r=3.0), "ball")
    with pytest.raises(CUT.CutError, match="Choose a ball between 4 and 16 mm"):
        _cut(_cylinder(), "ball", diameter=3.0)
    with pytest.raises(CUT.CutError, match="Choose a ball between 4 and 16 mm"):
        _cut(_cylinder(), "ball", diameter=18.0)
    with pytest.raises(CUT.CutError, match="socket for a 5 mm ball"):
        flat = trimesh.creation.box(extents=[60, 60, 8])
        _cut(flat, "ball", diameter=5.0)


@pytest.mark.parametrize("r", [4.0, 5.0, 6.0, 7.4])
def test_a_ball_joint_on_auto_fits_an_arm_or_a_neck(r):
    """Limbs 8 to 15 mm across take a ball on Auto: at least 4 mm, closed, and it fits."""
    out = _cut(_cylinder(r=r), "ball")
    made = out["info"]["connectors"]
    assert CON.BALL_MIN_MM <= made["ball_diameter_mm"] <= CON.BALL_MAX_MM
    whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
    assert whole.is_watertight and whole.is_winding_consistent


def test_a_ball_on_auto_stays_within_16_mm_and_the_tilt_is_where_the_faces_meet():
    made = _cut(_cylinder(r=60.0), "ball")["info"]["connectors"]
    assert made["ball_diameter_mm"] <= CON.BALL_MAX_MM
    # On a 40 mm limb the flat faces, a few mm apart, meet long before the neck does.
    made = _cut(_cylinder(r=20.0), "ball", diameter=10.0)["info"]["connectors"]
    edge = 20.0
    assert made["tilt_deg"] == pytest.approx(np.degrees(np.arcsin(made["apart_mm"] / edge)), abs=1.0)


@pytest.mark.parametrize("clearance,depth", [(0.6, 2.0), (1.0, 2.5)])
def test_a_snap_pin_too_short_for_its_ridge_is_refused(clearance, depth):
    with pytest.raises(CUT.CutError, match="no room for its ridge"):
        _cut(_cylinder(), "snap", diameter=3.0, depth=depth, clearance=clearance)


@pytest.mark.parametrize("d,depth,c", [(3, 2.6, 0.2), (6, 9, 0.2), (4, 4, 0.5), (3, 5, 1.0)])
def test_a_snap_pins_outline_never_turns_back_through_the_cut_face(d, depth, c):
    for outline in CON.snap_profiles(d, depth, c, "fdm")[:2]:
        heights = [h for _, h in outline]
        assert heights[1] > 0 and all(b >= a for a, b in zip(heights, heights[1:]))


def test_the_service_offers_snap_pins_and_ball_joints(svc):
    svc.file_path = "post.stl"
    svc._commit(_cylinder(), "load", guard=False)
    for kind in ("snap", "ball"):
        res = svc.cut_plane([0, 0, 1], 30.0, "both", 5.0, {"kind": kind})
        assert res["success"], res
        assert res["cut"]["connectors"]["kind"] == kind
        svc.undo()


# ------------------------------------------------------------------ the wall round a hole (2.25.1)
def test_the_wall_round_a_hole_is_its_thickness_all_round_not_a_floor_under_the_side_wall_too():
    """Material that slopes away behind the cut face (a wrist cut on a slant): over the hole the
    floor and a wall, at the outside of the side wall only the hole's depth, the corner rounded."""
    height, slope, hole, c, wall = 6.0, 1.0, 1.2, 0.2, 1.2

    def depth_room(point, radius):                       # the lowest point of a plane sloping down along x
        return height - slope * (float(point[0]) + radius)

    worked = min(depth_room((0, 0), hole + t * (wall - 1e-4)) - c - wall * np.sqrt(1 - t * t) for t in CON.WALL_RINGS)
    assert CON.hole_room(depth_room, (0, 0), hole, c, wall) == pytest.approx(worked)
    assert worked > height - slope * (hole + wall) - c - wall + 0.6, "a floor under the side wall asked a lot more"
    # Level material: the floor and a wall under the hole is all there is to it.
    assert CON.hole_room(lambda p, r: 6.0, (0, 0), hole, c, wall) == pytest.approx(6.0 - c - wall)


def test_a_thin_limb_cut_on_a_slant_takes_a_narrower_pin_with_its_wall_all_round():
    """The raccoon's wrist: 7 mm across, cut 20 degrees off square. A 3.5 mm pin's hole reached the shallow
    edge of the slant and the cut was left for glue; a 2 mm one fits, its wall whole."""
    limb = trimesh.creation.cylinder(radius=3.5, height=60, sections=64)
    limb.apply_transform(trimesh.transformations.rotation_matrix(np.radians(20), [1, 0, 0]))
    svc = MeshService(log=lambda *a, **k: None)
    svc.file_path = "limb.stl"
    svc._commit(limb.copy(), "load", guard=False)
    shown = svc.preview_cuts([{"id": "wrist", "name": "Wrist", "normal": [0, 0, 1], "at": [0, 0, 0], "scope": "limb",
                               "joint": {"mode": "auto", "kind": "pin"}}])["cuts"][0]
    assert shown["ok"], shown["problems"]
    (pin,) = [j for j in shown["joints"] if j["ok"]]
    assert pin["diameter_mm"] < 3.5 and pin["depth_mm"] >= CON.MIN_DEPTH_MM
    # Every point of the pin, inside its hole, keeps the clearance and nearly a whole wall from the skin.
    peg = np.reshape(pin["shape"]["vertices"], (-1, 3))
    inside = trimesh.proximity.signed_distance(limb, peg)
    assert inside.min() >= 1.2 + pin["clearance_mm"] - 0.25, inside.min()
