"""
The full-motion ball joint (engine/joint_ball.py), checked against solids: the finished
parts are turned and tilted as manifold3d solids and their overlap measured, which shares
no code with how the engine finds its answer.
"""
import subprocess
import sys

import numpy as np
import pytest
import trimesh

M = pytest.importorskip("manifold3d")

from engine import cut as CUT  # noqa: E402
from engine import joint_ball as J  # noqa: E402
from engine.hollow import _closed  # noqa: E402

# The design's table: limb width, ball (docs/design/PART_CUTTING.md section 4).
TABLE = [(10, 5), (16, 8), (24, 12), (32, 16)]


# ------------------------------------------------------------------ models and measuring
def _mesh(solid):
    m = solid.to_mesh64()
    return trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts).astype(np.int64),
                           process=False)


def _solid_of(mesh):
    return M.Manifold(M.Mesh64(np.array(mesh.vertices, dtype=np.float64, order="C"),
                               np.array(mesh.faces, dtype=np.uint64, order="C")))


def _rod(r, h=60.0, n=96):
    return trimesh.creation.cylinder(radius=r, height=h, sections=n)


def _cone(h, r0, r1):
    return M.Manifold.cylinder(h, r0, r1, 96)


TORSO = M.Manifold.cube((80, 50, 30), True).translate((0, 0, -15))      # its top is the plane z = 0


# For a limb hanging under TORSO turned over. Not exactly on the torso's underside: there cut.py's
# `near` sees only outlines that go on above the plane, and would cut off something else.
_hanging_cut = {"origin": (0, 0, -0.01), "near": (0, 8, -0.01)}


def _lopsided():
    a = np.linspace(0, 2 * np.pi, 120, endpoint=False)
    r = 8 * (1 + 0.25 * np.cos(a) + 0.12 * np.cos(2 * a + 1) + 0.05 * np.sin(5 * a))
    ring = np.column_stack([r * np.cos(a), r * np.sin(a)])
    return trimesh.creation.extrude_triangulation(ring, np.column_stack([np.zeros(118, int), np.arange(1, 119),
                                                                         np.arange(2, 120)]), 60.0) \
        .apply_translation([0, 0, -30])


def _parts(mesh, origin=(0, 0, 0), normal=(0, 0, 1), near=None, uv=None, values=None):
    """A flat cut with no gap, as the cutting engine hands it over: (lower, upper, frame)."""
    out = CUT.cut(mesh.vertices, mesh.faces, origin, normal, keep="both", gap=0.0, corner_uv=uv, face_values=values,
                  near=near)
    parts = []
    for k in (0, 1):
        mine = out["part"] == k
        f = out["faces"][mine]
        used, inverse = np.unique(f, return_inverse=True)
        parts.append({"vertices": out["vertices"][used], "faces": inverse.reshape(f.shape),
                      "corner_uv": None if uv is None else out["corner_uv"][mine],
                      "face_values": {n: x[mine] for n, x in out["face_values"].items()}})
    n = np.asarray(normal, dtype=float) / np.linalg.norm(normal)
    u, v = CUT._basis(n)
    return parts[0], parts[1], {"origin": np.asarray(origin, dtype=float), "u": u, "v": v, "n": n}


def _planned(lower, upper, frame, mm=1.0, technology="fdm", fit="hold", **asked):
    return J.plan(*J.view(lower, upper, frame, mm), technology, fit, **asked)


def _made(mesh, cut=None, **asked):
    lower, upper, frame = _parts(mesh, **(cut or {}))
    joint = _planned(lower, upper, frame, **asked)
    a, b, info = J.shape(lower, upper, frame, joint)
    return a, b, frame, joint, info


def _as_solid(part, frame, joint, mm=1.0):
    """A part as a solid in mm, the ball's middle at 0, x y z along the frame's u v n."""
    turn = np.stack([frame["u"], frame["v"], frame["n"]])
    up = -1.0 if joint["flip"] else 1.0
    p = (part["vertices"] - frame["origin"]) @ turn.T * mm - [joint["u"], joint["v"], up * joint["height_mm"]]
    s = M.Manifold(M.Mesh64(np.array(p, dtype=np.float64, order="C"), np.array(part["faces"], dtype=np.uint64,
                                                                             order="C")))
    assert s.status() == M.Error.NoError and s.num_tri() > 0
    return s


def _leaned(solid, towards, by, turn=0.0):
    """Turned about its own axis, then tilted `by` degrees towards `towards`."""
    return solid.rotate((0, 0, turn - towards)).rotate((0, by, 0)).rotate((0, 0, towards))


def _overlap(low, up, towards=0.0, by=0.0, turn=0.0):
    return (low ^ _leaned(up, towards, by, turn)).volume()


def _solid_tilt(low, up, towards, turn=0.0, step=2.0):
    """The tilt at which the two solids first overlap: steps, then halving."""
    def clear(t):
        return _overlap(low, up, towards, t, turn) < 5e-4
    assert clear(0.0)
    t = 0.0
    while clear(t + step):
        t += step
        if t >= 90:
            return 90.0
    a, b = t, t + step
    while b - a > 0.1:
        m = (a + b) / 2
        a, b = (m, b) if clear(m) else (a, m)
    return a


def _sound(part, pieces=1):
    assert _closed(part["faces"]), "every edge in two faces, once each way"
    mesh = trimesh.Trimesh(part["vertices"], part["faces"], process=False)
    assert mesh.volume > 0 and len(np.unique(J._pieces(part["vertices"], part["faces"]))) == pieces


def _kept(part, sources):
    """Every face of the model that the joint left whole is there to the last bit, with everything on it."""
    for k, source in enumerate(sources):
        rows = np.flatnonzero(part["whole"] & (part["source_part"] == k))
        came = part["source"][rows]
        assert (part["vertices"][part["faces"][rows]] == source["vertices"][source["faces"][came]]).all()
        if part["corner_uv"] is not None:
            assert (part["corner_uv"][rows] == source["corner_uv"][came]).all()


# ------------------------------------------------------------------ the sizes in the design's table
@pytest.mark.parametrize("width,ball", TABLE)
def test_every_size_in_the_table_tilts_at_least_40_degrees_and_the_tilt_given_is_the_real_one(width, ball):
    low, up, frame, joint, info = _made(_rod(width / 2))
    assert joint["kind"] == "posable" and joint["diameter_mm"] == ball, "the table's ball, unasked"
    assert joint["neck_mm"] == pytest.approx(0.4 * ball)
    _sound(low), _sound(up)
    said = J.tilt(low, up, frame, joint)
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    for towards, turn in ((0, 0), (47, 0), (190, 120)):
        real = _solid_tilt(a, b, towards, turn)
        assert real >= 40.0
        assert said["smallest_deg"] == pytest.approx(real, abs=2.0)
    assert said["any_turn_deg"] == pytest.approx(said["smallest_deg"], abs=0.1) and said["message"] is None
    # Straight: nowhere nearer than the clearance, and the ball sits exactly that far from its socket.
    assert a.min_gap(b, 2.0) == pytest.approx(joint["clearance_mm"], abs=0.003)
    # The trial left 0.8 to 3.3 mm at the edge.
    assert 0.3 < info["edge_gap_mm"][0] <= info["edge_gap_mm"][1] < 0.6


@pytest.mark.parametrize("width,ball", TABLE)
def test_a_free_joint_is_looser_and_gives_up_some_tilt(width, ball):
    low, up, frame, joint, _ = _made(_rod(width / 2), fit="free")
    assert joint["clearance_mm"] == 0.35 and joint["diameter_mm"] == ball
    said = J.tilt(low, up, frame, joint)["smallest_deg"]
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    assert said == pytest.approx(_solid_tilt(a, b, 30), abs=2.0)
    assert a.min_gap(b, 2.0) == pytest.approx(0.35, abs=0.003)
    # The smallest falls short of 40: the mouth must still be narrower than the ball, and with
    # this clearance that leaves its neck less room. It says so rather than round it up.
    assert said >= 40.0 if width > 10 else 34.0 < said < 36.0


@pytest.mark.parametrize("technology,fit,clearance", [("fdm", "hold", 0.15), ("fdm", "free", 0.35),
                                                     ("resin", "hold", 0.10), ("resin", "free", 0.35)])
def test_the_clearance_comes_from_the_designs_table_unless_typed(technology, fit, clearance):
    lower, upper, frame = _parts(_rod(8))
    assert _planned(lower, upper, frame, technology=technology, fit=fit)["clearance_mm"] == clearance
    assert _planned(lower, upper, frame, technology=technology, fit=fit, clearance_mm=0.2)["clearance_mm"] == 0.2


def test_no_clearance_at_all_still_leaves_the_faces_apart():
    low, up, frame, joint, _ = _made(_rod(8), technology="resin", clearance_mm=0.0)
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    assert _overlap(a, b) < 1e-9
    assert joint["face_gap_mm"] == pytest.approx(0.1)
    assert J.tilt(low, up, frame, joint)["smallest_deg"] == pytest.approx(_solid_tilt(a, b, 10), abs=2.0)


def test_the_limb_turns_all_the_way_round():
    low, up, frame, joint, _ = _made(_rod(8))
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    assert max(_overlap(a, b, turn=t) for t in range(0, 360, 10)) < 1e-9
    assert max(_overlap(a, b, towards=t, by=39, turn=7 * t) for t in range(0, 360, 30)) < 1e-9
    assert J.tilt(low, up, frame, joint)["turns_all_round"]


def test_the_ball_cannot_leave_its_socket_without_passing_the_grip():
    low, up, frame, joint, _ = _made(_rod(8))
    b = _as_solid(up, frame, joint)
    R = joint["diameter_mm"] / 2
    ball = M.Manifold.sphere(R, 96)
    way_out = []
    ways = [np.array(w, float) for w in np.ndindex(3, 3, 3) if w != (1, 1, 1)]
    for w in ways:
        w = (w - 1) / np.linalg.norm(w - 1)
        # Moved by more than the clearance, the ball runs into the limb, whichever way.
        most = max((b ^ ball.translate(tuple(w * s))).volume() for s in (0.4, 0.8, 1.5, 2.5))
        assert most > 1e-3, w
        way_out.append(most)
    # The mouth on the finished mesh: its narrowest is narrower than the ball by the grip.
    socket, opening = (set(up["faces"][up["made"] == k].ravel()) for k in (J.SOCKET, J.OPENING))
    mouth = up["vertices"][sorted(socket & opening)]
    flats = np.linalg.norm(mouth[:, :2], axis=1).min() * np.cos(np.pi / joint["sections"])
    assert 2 * flats == pytest.approx(joint["diameter_mm"] - 0.3, abs=1e-6)


# ------------------------------------------------------------------ real limbs
def _scaled(mesh, by):
    mesh = mesh.copy()
    mesh.apply_scale(by)
    return mesh


LIMBS = {
    "oval": (lambda: _scaled(_rod(10), (1, 0.75, 1)), {}),
    "lopsided": (_lopsided, {}),
    "square": (lambda: trimesh.creation.box((14, 14, 60)), {}),
    "narrowing upwards": (lambda: _mesh(_cone(60, 12, 5).translate((0, 0, -20))), {}),
    "widening upwards": (lambda: _mesh(_cone(60, 5, 12).translate((0, 0, -40))), {}),
    "slanted 15 degrees": (lambda: _rod(8), {"normal": (np.sin(0.2618), 0, np.cos(0.2618))}),
    "slanted 30 degrees": (lambda: _rod(8), {"normal": (0.3, 0.4, 0.8660254)}),
}


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("name", list(LIMBS))
def test_oval_lopsided_tapering_and_slanted_limbs(name, flip):
    make, cut = LIMBS[name]
    lower, upper, frame = _parts(make(), **cut)
    joint = _planned(lower, upper, frame, flip=flip)
    low, up, _ = J.shape(lower, upper, frame, joint)
    for part in (low, up):
        _sound(part)
        _kept(part, (lower, upper))
    # The ball is where it was asked to be: on the upper part when flipped.
    assert (J.BALL in up["made"]) == flip and (J.BALL in low["made"]) != flip
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    assert a.min_gap(b, 2.0) >= joint["clearance_mm"] - 0.003
    said = J.tilt(low, up, frame, joint)
    assert len(said["directions"]) >= 12
    for row in said["directions"][::4]:
        assert row["tilt_deg"] == pytest.approx(_solid_tilt(a, b, row["direction_deg"]), abs=2.0), row
    # However the limb is turned first, nothing touches before the least tilt given.
    by = max(said["any_turn_deg"] - 0.3, 0)
    for towards, turn in np.random.default_rng(3).uniform(0, 360, (25, 2)):
        assert _overlap(a, b, towards, by, turn) < 1e-6
    if not name.startswith("slanted"):
        assert said["any_turn_deg"] >= 40.0


def test_a_leaning_limb_says_which_way_it_stops_early():
    """A limb that leans 30 degrees meets its own body on the side it leans to, and half turned sooner still."""
    low, up, frame, joint, _ = _made(_rod(8), cut={"normal": (0.5, 0, 0.8660254)})
    said = J.tilt(low, up, frame, joint)
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    assert said["smallest_deg"] < 33 < 40 < said["largest_deg"]
    assert said["any_turn_deg"] < said["smallest_deg"] - 10
    worst = min(_solid_tilt(a, b, t, turn) for t in range(0, 360, 90) for turn in (0, 180))
    assert said["any_turn_deg"] == pytest.approx(worst, abs=2.0)
    assert "depending on the direction" in said["message"]


def test_the_limb_keeps_the_models_own_surface_down_to_the_seam():
    """The rounded end is the body's own material: no part of the model is lost but the gap and the socket."""
    lower, upper, frame = _parts(_rod(8))
    joint = _planned(lower, upper, frame)
    low, up, info = J.shape(lower, upper, frame, joint)
    assert (up["source_part"] == 0).any() and info["faces_moved"] > 0
    skin = np.concatenate([p["vertices"][p["faces"][p["made"] == J.SKIN]].reshape(-1, 3) for p in (low, up)])
    side = skin[np.abs(skin[:, 2]) < 29.9]
    assert np.linalg.norm(side[:, :2], axis=1) == pytest.approx(8.0, abs=1e-2)


# ------------------------------------------------------------------ a limb on a wide body
def test_a_shoulder_on_a_wide_torso_loses_a_dimple_and_nothing_else():
    mesh = _mesh(TORSO + _cone(40, 8, 8))
    lower, upper, frame = _parts(mesh)
    joint = _planned(lower, upper, frame)
    low, up, _ = J.shape(lower, upper, frame, joint)
    _sound(low), _sound(up)
    said = J.tilt(low, up, frame, joint)
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    assert said["any_turn_deg"] >= 40.0
    assert said["smallest_deg"] == pytest.approx(_solid_tilt(a, b, 20), abs=2.0)
    # What the torso lost lies within the hollow's sphere, and does not come out of its far side.
    lost = _as_solid(lower, frame, joint) - a
    ends = np.reshape(lost.bounding_box(), (2, 3))
    assert np.abs(ends[:, :2]).max() < 8.5 and ends[0, 2] > -joint["hollow_radius_mm"] - 0.05
    bottom = low["vertices"][:, 2] == -30
    assert bottom.sum() == (lower["vertices"][:, 2] == -30).sum(), "the far side is as it was"


def test_the_ball_belongs_on_the_wider_part():
    mesh = _mesh(TORSO + _cone(40, 8, 8))
    for m, wide_above in ((mesh, False), (mesh.copy().apply_transform(np.diag([1.0, -1, -1, 1])), True)):
        lower, upper, frame = _parts(m)
        assert J.ball_on_upper(lower, upper, frame) == wide_above
        tilts = {}
        for flip in (False, True):
            joint = _planned(lower, upper, frame, flip=flip)
            low, up, _ = J.shape(lower, upper, frame, joint)
            tilts[flip] = J.tilt(low, up, frame, joint)
        assert tilts[wide_above]["smallest_deg"] > 40
        # The other way the limb's hollowed end meets the flat shoulder almost at once, and it says so.
        assert tilts[not wide_above]["smallest_deg"] < 5 and "other part" in tilts[not wide_above]["message"]


@pytest.mark.parametrize("flip", [False, True])
def test_something_beside_the_limb_stops_it_that_way_only(flip):
    wall = M.Manifold.cube((10, 50, 40), True).translate((20, 0, 0))     # its near face is x = 15
    mesh = _mesh(TORSO + _cone(40, 8, 8) + wall)
    if flip:                                                             # the same thing hanging upside down
        mesh.apply_transform(np.diag([1.0, -1, -1, 1]))
    low, up, frame, joint, _ = _made(mesh, cut=_hanging_cut if flip else {"near": (0, 8, 0)}, flip=flip)
    said = J.tilt(low, up, frame, joint)
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    real = [_solid_tilt(a, b, r["direction_deg"]) for r in said["directions"]]
    assert [r["tilt_deg"] for r in said["directions"]] == pytest.approx(real, abs=2.0)
    assert said["smallest_deg"] < 25 and said["largest_deg"] > 40
    hit = min(said["directions"], key=lambda r: r["tilt_deg"])
    assert hit["stops"] == "model"
    # `at` is on the lower part as it stands: the wall, or (hanging) the limb's end that met it.
    at = np.asarray(hit["at"])
    assert at[0] == pytest.approx(15.0, abs=1e-6) if not flip else np.linalg.norm(at[:2]) == pytest.approx(8, abs=0.01)


def test_a_limb_that_cannot_turn_full_circle_says_how_far_it_turns():
    foot = M.Manifold.cube((30, 6, 6), True).translate((15, 0, 30))      # a bent limb, and a post in its way
    post = M.Manifold.cube((6, 6, 60), True).translate((0, 20, 5))
    mesh = _mesh(TORSO + _cone(33, 8, 8) + foot + post)
    low, up, frame, joint, _ = _made(mesh, cut={"near": (8, 0, 0)})
    said = J.tilt(low, up, frame, joint)
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    assert not said["turns_all_round"] and said["any_turn_deg"] == 0
    for sign, far in zip((1, -1), said["turn_deg"]):
        # Turning counts from u towards v.
        assert _overlap(a, b, turn=sign * (far - 0.5)) < 1e-6 < 1e-3 < _overlap(a, b, turn=sign * (far + 2))
    assert abs(said["turn_deg"][0] - said["turn_deg"][1]) > 30, "one way is longer than the other"


# ------------------------------------------------------------------ leaving faces out, safely
def test_leaving_out_what_is_far_away_changes_nothing():
    """
    The tilt with only the faces that can be reached, against every face of both parts,
    and the bound on what was left out, against what those faces would really do.
    """
    wall = M.Manifold.cube((10, 50, 60), True).translate((24, 0, 0))
    mesh = _mesh((TORSO + _cone(120, 8, 8) + wall).refine_to_length(2.5))
    low, up, frame, joint, _ = _made(mesh, cut={"near": (0, 8, 0)})
    said = J.tilt(low, up, frame, joint)
    fr, _, sv, sf, smade, sloose, pv, pf, pmade, ploose = J._moving_parts(low, up, frame, joint, None, 1.0)
    limb, body = np.flatnonzero(np.isin(smade, (J.SKIN, J.OPENING))), np.flatnonzero(pmade == J.SKIN)
    assert said["faces_asked"][0] < len(limb) / 2 and said["faces_asked"][1] < len(body)
    A, B = (J._Set(*J._smaller(v[f[r]], r, J.CELL, lambda x: J._seen(x)[1]), loose)
            for v, f, r, loose in ((sv, sf, limb, sloose), (pv, pf, body, ploose)))
    for row in said["directions"]:
        a = np.radians(row["direction_deg"])
        e = fr.turn @ np.cross(frame["n"], np.cos(a) * frame["u"] + np.sin(a) * frame["v"])
        every, _, _, _ = J._first_touch(A, B, J._Turn(e), np.radians(said["neck_deg"]))
        assert np.degrees(every) == pytest.approx(row["tilt_deg"], abs=0.01)
    ka, kb, beyond = J._can_meet(J._bounds(sv, sf[limb]), J._bounds(pv, pf[body]), np.radians(20.0))
    far = J._worst_turn(sv[sf[limb[~ka]]], pv[pf[body]], np.zeros(0))
    assert beyond >= np.radians(20.0) and far[0] >= beyond - 1e-9, "nothing left out is nearer than it says"
    far = J._worst_turn(sv[sf[limb]], pv[pf[body[~kb]]], np.zeros(0))
    assert far is None or far[0] >= beyond - 1e-9


def test_the_answer_does_not_depend_on_how_the_faces_are_grouped(monkeypatch):
    low, up, frame, joint, _ = _made(_rod(8), cut={"normal": (0.5, 0, 0.8660254)})
    said = [r["tilt_deg"] for r in J.tilt(low, up, frame, joint)["directions"]]
    monkeypatch.setattr(J, "CELL", np.radians(2.5))
    assert [r["tilt_deg"] for r in J.tilt(low, up, frame, joint)["directions"]] == pytest.approx(said, abs=0.011)


def test_the_first_touch_of_two_boxes_is_where_a_hand_calculation_puts_it():
    """A 1 mm cube on a 10 mm arm swings down on to a plate: its lower far edge leads."""
    box = trimesh.creation.box((1, 1, 1)).apply_translation([10, 0, 3])
    plate = trimesh.creation.box((40, 40, 1)).apply_translation([0, 0, -0.5])       # its top is z = 0
    sets = [J._Set(*J._smaller(np.asarray(m.triangles), np.arange(12), J.CELL, lambda x: J._seen(x)[1]),
                   np.zeros(12, dtype=bool)) for m in (box, plate)]
    far, at, _, _ = J._first_touch(*sets, J._Turn([0, 1.0, 0]), np.pi)               # turning x towards -z
    assert far == pytest.approx(np.arctan2(2.5, 10.5), abs=1e-9)
    assert at[0] == pytest.approx(np.hypot(10.5, 2.5)) and at[2] == pytest.approx(0, abs=1e-9)


# ------------------------------------------------------------------ taking it apart
@pytest.mark.parametrize("hanging", [False, True])
def test_pulling_the_limb_off_says_what_is_in_the_way(hanging):
    def model(height):
        post = M.Manifold.cube((6, 50, height + 6), True).translate((20, 0, (height + 6) / 2 - 1))
        roof = M.Manifold.cube((20, 50, 5), True).translate((12, 0, height + 2.5))
        mesh = _mesh(TORSO + _cone(20, 8, 8) + post + roof)
        return mesh.apply_transform(np.diag([1.0, -1, -1, 1])) if hanging else mesh

    def pulled(height):
        low, up, frame, joint, _ = _made(model(height), cut=_hanging_cut if hanging else {"near": (0, 8, 0)},
                                         flip=hanging)
        return J.pull_out(low, up, frame, joint)

    said = pulled(24)                                    # 4 mm over the limb's top; the ball needs more
    assert not said["clear"] and said["free_mm"] == pytest.approx(4.0, abs=0.01) and said["needed_mm"] > 8
    assert abs(said["at"][2]) == pytest.approx(20.0 if hanging else 24.0, abs=1e-6), "on the lower part as it stands"
    assert "cannot be pulled straight off" in said["message"] and "4.0 mm" in said["message"]
    said = pulled(34)                                    # enough to free the ball: past that it can go any way
    assert said["clear"] and said["message"] is None and said["squeeze_mm"] == 0.3


def test_a_plain_limb_comes_straight_off_past_the_click():
    low, up, frame, joint, _ = _made(_rod(8))
    said = J.pull_out(low, up, frame, joint)
    assert said["clear"] and said["free_mm"] is None
    a, b = _as_solid(low, frame, joint), _as_solid(up, frame, joint)
    lifts = [(a ^ b.translate((0, 0, d))).volume() for d in np.arange(0, said["needed_mm"], 0.25)]
    assert max(lifts) > 0.5, "the ball has to pass the mouth"
    assert (a ^ b.translate((0, 0, said["needed_mm"]))).volume() < 1e-6, "and is out at the travel given"


# ------------------------------------------------------------------ texture, colour, units, loose pieces
def _painted(mesh):
    """A texture that is a straight function of the place, so it can be checked anywhere, and a colour by height."""
    lay = np.array([[0.011, 0.003], [0.002, 0.013], [0.007, -0.005]])
    uv = np.asarray(mesh.vertices)[mesh.faces] @ lay + 0.3
    z = mesh.triangles_center[:, 2]
    return lay, uv, {"rgb": np.column_stack([np.arange(len(z)) % 251, (z > 0) * 200, np.full(len(z), 9)])
                     .astype(np.uint8), "filament": (1 + (z > -3)).astype(np.int16)}


@pytest.mark.parametrize("flip", [False, True])
def test_texture_colour_and_filament_stay_on_every_face_the_joint_does_not_make(flip):
    mesh = _mesh(_solid_of(_rod(8)).refine_to_length(3.0))
    lay, uv, values = _painted(mesh)
    lower, upper, frame = _parts(mesh, uv=uv, values=values)
    joint = _planned(lower, upper, frame, flip=flip)
    low, up, _ = J.shape(lower, upper, frame, joint)
    for part in (low, up):
        _kept(part, (lower, upper))
        skin = part["made"] == J.SKIN
        assert (part["source"][skin] >= 0).all() and (part["source_part"][~skin] == -1).all()
        corners = part["vertices"][part["faces"][skin]]
        assert part["corner_uv"][skin] == pytest.approx(corners @ lay + 0.3, abs=1e-6), "cut faces too"
        for name in values:
            for k, source in enumerate((lower, upper)):
                rows = np.flatnonzero(part["source_part"] == k)
                assert (part["face_values"][name][rows] == source["face_values"][name][part["source"][rows]]).all()
            assert part["face_values"][name].dtype == values[name].dtype
    # What the joint made takes the cut face's own colour and one point of its texture.
    for part, source, way in ((low, lower, 1), (up, upper, -1)):
        cap = np.flatnonzero((np.abs(source["vertices"][source["faces"]][:, :, 2]) < 1e-9).all(axis=1))[0]
        made = part["made"] != J.SKIN
        for name in values:
            assert (part["face_values"][name][made] == source["face_values"][name][cap]).all()
        assert np.ptp(part["corner_uv"][made].reshape(-1, 2), axis=0) == pytest.approx(0, abs=1e-12)


@pytest.mark.parametrize("mm", [10.0, 25.4])
def test_centimetres_and_inches_give_the_same_joint(mm):
    mesh = _scaled(_rod(10), (1, 0.75, 1))
    lower, upper, frame = _parts(mesh)
    joint = _planned(lower, upper, frame)
    low, up, info = J.shape(lower, upper, frame, joint)
    other = trimesh.Trimesh(mesh.vertices / mm, mesh.faces, process=False)
    lower2, upper2, frame2 = _parts(other)
    joint2 = _planned(lower2, upper2, frame2, mm=mm)
    for key in ("diameter_mm", "height_mm", "hollow_radius_mm", "clearance_mm"):
        assert joint2[key] == pytest.approx(joint[key], abs=1e-6)
    low2, up2, info2 = J.shape(lower2, upper2, frame2, joint2, mm=mm)
    for a, b in ((low, low2), (up, up2)):
        va, vb = (trimesh.Trimesh(p["vertices"], p["faces"], process=False).volume for p in (a, b))
        assert vb * mm ** 3 == pytest.approx(va, rel=1e-6)
        _sound(b)
    assert info2["edge_gap_mm"] == pytest.approx(info["edge_gap_mm"], abs=0.01)
    assert J.tilt(low2, up2, frame2, joint2, mm=mm)["smallest_deg"] == \
        pytest.approx(J.tilt(low, up, frame, joint)["smallest_deg"], abs=0.1)
    assert J.pull_out(low2, up2, frame2, joint2, mm=mm)["needed_mm"] == \
        pytest.approx(J.pull_out(low, up, frame, joint)["needed_mm"], abs=0.02)


def test_a_model_far_from_the_origin_in_single_precision_is_still_sound():
    mesh = _rod(8)
    mesh.vertices = (np.asarray(mesh.vertices) + [731.0, -912.0, 455.0]).astype(np.float32).astype(np.float64)
    lower, upper, frame = _parts(mesh, origin=(731.0, -912.0, 455.1), normal=(0.1, -0.05, 1))
    joint = _planned(lower, upper, frame)
    low, up, _ = J.shape(lower, upper, frame, joint)
    for part in (low, up):
        _sound(part)
        _kept(part, (lower, upper))


def test_a_corner_the_cut_left_a_hair_off_its_plane_still_belongs_to_the_cut_face():
    """
    cut.py leaves a corner within a millionth of the whole model's size where it is. Judged by
    the small limb's own size, such corners fell out of the cut face, and dense models were
    refused as passing through "2 separate places".
    """
    mesh = _mesh((TORSO + _cone(20, 8, 8)).refine_to_length(3.0))
    z = np.asarray(mesh.vertices)[:, 2]
    z = z[(z > 2.5) & (z < 6)]
    at = float(z[len(z) // 2]) - 7e-5                    # 80 mm long: within 8e-5 counts as on the plane
    lower, upper, frame = _parts(mesh, origin=(0, 0, at))
    off = np.abs(upper["vertices"][:, 2] - at)
    assert ((off > 5e-5) & (off < 8e-5)).any(), "the case this test is about"
    joint = _planned(lower, upper, frame)
    assert joint["thickness_mm"] == pytest.approx(16.0, abs=0.05)
    low, up, _ = J.shape(lower, upper, frame, joint)
    _sound(low), _sound(up)


def test_separate_pieces_of_the_model_are_left_as_they_are():
    button = trimesh.creation.icosphere(2, radius=2.0).apply_translation([30, 0, 12])
    mesh = trimesh.util.concatenate([_rod(8), button])
    lower, upper, frame = _parts(mesh, near=(8, 0, 0))
    joint = _planned(lower, upper, frame)
    low, up, _ = J.shape(lower, upper, frame, joint)
    which = up if len(np.unique(J._pieces(up["vertices"], up["faces"]))) == 2 else low
    _sound(which, pieces=2)
    _kept(which, (lower, upper))
    assert which["loose"].sum() == len(button.faces)
    assert J.tilt(low, up, frame, joint)["smallest_deg"] > 20

    inside = trimesh.creation.icosphere(2, radius=1.0).apply_translation([6.0, 0, -2.0])    # within the hollow
    lower, upper, frame = _parts(trimesh.util.concatenate([_rod(8), inside]), near=(8, 0, 0))
    with pytest.raises(J.JointError, match="Another piece of the model lies where this joint goes"):
        J.shape(lower, upper, frame, joint)


def test_the_peg_for_drawing_is_closed_small_and_in_place():
    lower, upper, frame = _parts(_rod(8), origin=(0, 0, 5))
    for flip in (False, True):
        joint = _planned(lower, upper, frame, flip=flip)
        drawn = J.peg(joint, frame)
        v, f = np.reshape(drawn["vertices"], (-1, 3)), np.reshape(drawn["faces"], (-1, 3))
        assert _closed(f) and trimesh.Trimesh(v, f, process=False).volume > 0 and len(f) < 5000
        top = (v[:, 2] - 5).max() if not flip else (5 - v[:, 2]).max()
        assert top == pytest.approx(joint["height_mm"] + joint["diameter_mm"] / 2, abs=1e-6)


# ------------------------------------------------------------------ refusals
def _plate_model(below, above, r=20.0):
    """A wide flat piece: `below` and `above` mm of material each side of the cut."""
    return _mesh(M.Manifold.cylinder(below + above, r, r, 96).translate((0, 0, -below)))


@pytest.mark.parametrize("mesh,asked,words", [
    (lambda: _rod(2.5), {}, "too narrow for a posable ball"),
    (lambda: _rod(8), {"ball_mm": 3.0}, "between 4 and 16 mm"),
    (lambda: _rod(8), {"ball_mm": 15.0}, "largest that fits is 13"),
    (lambda: _rod(40), {}, "too wide for a 16 mm ball"),
    (lambda: _rod(8), {"clearance_mm": 0.9}, "clearance from 0 to 0.6 mm"),
    (lambda: _rod(8), {"fit": "stiff"}, "Poseable or Free"),
    (lambda: _rod(8), {"technology": "wood"}, "filament or resin"),
    (lambda: _rod(8), {"at": (20.0, 0.0)}, "outside the cut face"),
    (lambda: _plate_model(30, 4), {}, "not enough material for the socket.*upper part"),
    (lambda: _plate_model(4, 30, r=8), {}, "not enough material behind the ball.*lower part"),
    (lambda: _plate_model(4, 30, r=8), {"flip": True}, "not enough material for the socket.*lower part"),
    (lambda: trimesh.util.concatenate([_rod(8), _rod(8).apply_translation([30, 0, 0])]), {}, "2 separate places"),
    (lambda: _mesh(_cone(60, 12, 12).translate((0, 0, -30)) - _cone(60, 5, 5).translate((0, 0, -25))), {},
     "hollow where this cut goes"),
])
def test_what_cannot_be_planned_is_refused_in_words(mesh, asked, words):
    lower, upper, frame = _parts(mesh())
    with pytest.raises(J.JointError, match=words):
        _planned(lower, upper, frame, **asked)


def test_a_smaller_ball_is_taken_where_the_first_choice_does_not_fit():
    lower, upper, frame = _parts(_plate_model(30, 8.5, r=10))
    joint = _planned(lower, upper, frame)
    assert 4 <= joint["diameter_mm"] < 10
    low, up, info = J.shape(lower, upper, frame, joint)
    _sound(low), _sound(up)
    assert info["socket_wall_mm"] >= 1.2 - 0.02


def test_a_thin_wall_behind_the_hollow_is_refused_even_away_from_the_middle():
    """Deep enough under the ball, but a slot under one side of the hollow leaves half a millimetre."""
    slot = M.Manifold.cube((4, 30, 20), True).translate((6, 0, -13.2))
    lower, upper, frame = _parts(_mesh(_cone(60, 12, 12).translate((0, 0, -30)) - slot))
    joint = _planned(lower, upper, frame)
    with pytest.raises(J.JointError, match="not enough material behind this joint: the hollow in the lower part"):
        J.shape(lower, upper, frame, joint)


def test_a_limb_too_thin_round_the_socket_is_refused_or_avoided():
    """A groove round the limb where the socket goes."""
    groove = _cone(1.5, 12, 12) - _cone(1.5, 4.2, 4.2)
    lower, upper, frame = _parts(_mesh(_cone(60, 8, 8).translate((0, 0, -30)) - groove.translate((0, 0, 4.0))))
    joint = {**_planned(*_parts(_rod(8))), "notes": []}              # planned without seeing the groove
    with pytest.raises(J.JointError, match="surface of the upper part|side of the upper part"):
        J.shape(lower, upper, frame, joint)
    with pytest.raises(J.JointError, match="for the socket"):
        _planned(lower, upper, frame, ball_mm=8.0)


def test_parts_that_do_not_meet_or_do_not_match_are_refused():
    lower, upper, frame = _parts(_rod(8))
    joint = _planned(lower, upper, frame)
    moved = {**upper, "vertices": upper["vertices"] + [0, 0, 5.0]}
    with pytest.raises(J.JointError, match="do not meet on a flat cut"):
        J.shape(lower, moved, frame, joint)
    with pytest.raises(J.JointError, match="same texture and colours"):
        J.shape({**lower, "face_values": {"rgb": np.zeros((len(lower["faces"]), 3))}}, upper, frame, joint)
    with pytest.raises(J.JointError, match="not a clean closed solid"):
        far = np.argmax(upper["vertices"][upper["faces"]][:, :, 2].min(axis=1))
        J.shape(lower, {**upper, "faces": np.delete(upper["faces"], far, axis=0)}, frame, joint)
    with pytest.raises(J.JointError, match="square to each other"):
        J.shape(lower, upper, {**frame, "v": frame["u"]}, joint)
    with pytest.raises(J.JointError, match="Make the joint first"):
        J.tilt(lower, upper, frame, joint)


def test_nothing_says_the_joint_holds_or_clicks_in_real_material():
    """Nothing has been printed: the words the person sees may say what was measured, and no more."""
    joint = _planned(*_parts(_rod(5)))
    words = " ".join(joint["notes"]).lower()
    assert "first to check the fit" in words
    assert not any(w in words for w in ("will hold", "holds", "clicks", "strong", "tested"))


def test_the_module_stands_alone():
    """The cutting modules must not import the window or the service (they may be published on their own)."""
    code = ("import sys, engine.joint_ball; "
            "bad = [m for m in sys.modules if m.split('.')[0] in ('app', 'webview') or m == 'engine.service']; "
            "sys.exit(str(bad) if bad else 0)")
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


@pytest.mark.parametrize("a, b", [(16, 16), (26, 16), (40, 18)])
def test_the_place_kept_for_the_ball_gives_the_very_joint_plan_finds(a, b):
    """`middle` is worked out once for a cut and handed back as `at`: nothing may change by it."""
    for count in (60, 700):                              # past 400 corners only the hull is looked at
        t = np.linspace(0, 2 * np.pi, count, endpoint=False)
        ring = np.column_stack([a / 2 * np.cos(t) + 0.8 * np.cos(2 * t), b / 2 * np.sin(t)])
        at = J.middle([ring])
        assert J.plan([ring], lambda p, r: 60.0, at=at) == J.plan([ring], lambda p, r: 60.0)
    assert J.middle([ring, ring + 100]) is None
