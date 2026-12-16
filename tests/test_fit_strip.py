"""
The fit test strip (engine/fit_strip.py, engine/fit_strip_service.py): a bar with the same joint at several
clearances and the peg to try in them. What matters here is that the joint on the strip is the real one,
that peg and hole clear each other by the clearance asked for, and that every message is a plain sentence
that does not promise what nothing has proved: nothing has been printed.

The measuring shares no code with the building: the real joint is made by a real cut (drawn_cut.assemble,
joint_ball.shape) and compared with the strip's own corners; the clearance is the distance two sections of
solids are apart (manifold3d, a section grown by an amount until it touches the other).
"""
import functools
import os
import re
import types

import numpy as np
import pytest
import trimesh
from scipy.spatial import cKDTree

M = pytest.importorskip("manifold3d")

from engine import connectors as CON  # noqa: E402
from engine import cut as CUT  # noqa: E402
from engine import drawn_cut as D  # noqa: E402
from engine import fit_strip as FS  # noqa: E402
from engine import joint_ball as JB  # noqa: E402
from engine import labels as LAB  # noqa: E402
from engine import my_printers as MY  # noqa: E402
from engine import overhang  # noqa: E402
from engine import printers as P  # noqa: E402
from engine import settings as SETTINGS  # noqa: E402
from engine import text_mesh as TM  # noqa: E402
from engine.draw_service import DrawCutMixin  # noqa: E402
from engine.fit_strip_service import FitStripError, FitStripMixin  # noqa: E402

TECHS = ("fdm", "resin")
WALL = {"fdm": 1.2, "resin": 1.0}
FILAMENT_PRINTER, RESIN_PRINTER = "anycubic|kobra 2", "anycubic|photon"
PLAIN = ("tab", "pin", "dowel", "snap", "ball")
EVERY = [(k, t) for k in FS.KINDS for t in TECHS]


@functools.lru_cache(maxsize=None)
def strip(kind, tech, wall=None):
    wall = WALL[tech] if wall is None else wall
    return FS.build(kind, tech, FS.steps(kind, tech), wall=wall)


@pytest.fixture(autouse=True)
def scratch_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))


def solid(vertices, faces):
    out = M.Manifold(M.Mesh64(np.array(vertices, dtype=np.float64, order="C"), np.array(faces, dtype=np.uint64,
                                                                                      order="C")))
    assert out.status() == M.Error.NoError and out.num_tri() > 0
    return out


def mesh_of(piece):
    return trimesh.Trimesh(piece["vertices"], piece["faces"], process=False)


# ====================================================================== the clearances to try
@pytest.mark.parametrize("kind,tech", EVERY)
def test_steps_rise_evenly_and_sit_round_the_usual_clearance(kind, tech):
    s = FS.steps(kind, tech)
    assert len(s) == 5 and all(b > a for a, b in zip(s, s[1:]))
    assert np.ptp(np.diff(s)) < 1e-9
    assert s[2] == pytest.approx(FS.usual_mm(kind, tech))
    assert 0.0 <= s[0] and s[-1] <= FS.top_mm(kind) <= 1.0


def test_the_usual_clearances_are_the_ones_the_design_and_the_cuts_use():
    assert FS.usual_mm("tab", "fdm") == 0.2 and FS.usual_mm("tab", "resin") == 0.1
    assert FS.usual_mm("pin", "fdm") == CON.CLEARANCE_MM["fdm"] and FS.usual_mm("snap", "resin") == 0.1
    assert FS.usual_mm("posable_hold", "fdm") == 0.15 and FS.usual_mm("posable_free", "fdm") == 0.35
    assert FS.usual_mm("posable_hold", "resin") == 0.10


def test_resin_steps_are_closer_together_than_filament_steps():
    assert FS.STEP_MM["resin"] < FS.STEP_MM["fdm"]
    assert np.diff(FS.steps("pin", "resin"))[0] < np.diff(FS.steps("pin", "fdm"))[0]


def test_a_second_strip_can_be_centred_elsewhere_with_more_or_fewer_holes():
    s = FS.steps("tab", "fdm", centre=0.35, count=7)
    assert len(s) == 7 and s[3] == pytest.approx(0.35) and s[0] == pytest.approx(0.2)


@pytest.mark.parametrize("centre", [0.0, 0.02, 0.99, 1.0])
def test_a_strip_that_would_go_past_either_end_is_moved_and_keeps_its_count(centre):
    s = FS.steps("pin", "fdm", centre=centre)
    assert len(s) == 5 and min(s) >= 0.0 and max(s) <= 1.0
    assert np.ptp(np.diff(s)) < 1e-9 and np.diff(s)[0] == pytest.approx(FS.STEP_MM["fdm"])


def test_a_posable_ball_never_goes_past_the_most_the_joint_takes():
    s = FS.steps("posable_free", "fdm", centre=0.6)
    assert max(s) <= JB.CLEARANCE_MAX_MM + 1e-12 and len(s) == 5
    with pytest.raises(FitStripError):
        FS.steps("posable_free", "fdm", centre=0.7)


@pytest.mark.parametrize("args", [dict(kind="hinge", technology="fdm"), dict(kind="tab", technology="sls"),
                                  dict(kind="tab", technology="fdm", count=2), dict(kind="tab", technology="fdm", count=True),
                                  dict(kind="tab", technology="fdm", centre=-0.1),
                                  dict(kind="tab", technology="fdm", centre=1.5),
                                  dict(kind="tab", technology="fdm", centre="wide"),
                                  dict(kind="tab", technology="fdm", centre=float("nan"))])
def test_a_strip_that_cannot_be_made_is_refused_in_a_sentence(args):
    with pytest.raises(FitStripError) as why:
        FS.steps(**args)
    text = str(why.value)
    assert text[0].isupper() and text.endswith(".") and "Traceback" not in text and "Error" not in text


# ====================================================================== what to do with the answer
@pytest.mark.parametrize("kind", FS.KINDS)
def test_a_best_in_the_middle_is_kept_and_no_other_strip_is_asked_for(kind):
    s = FS.steps(kind, "fdm")
    for k in (2, 3, 4):
        out = FS.advice(kind, "fdm", s, k)
        assert out["clearance_mm"] == pytest.approx(s[k - 1]) and out["next_steps"] is None


@pytest.mark.parametrize("kind", FS.KINDS)
def test_all_loose_asks_for_a_tighter_strip_that_repeats_the_tightest_clearance(kind):
    s = FS.steps(kind, "fdm", centre=FS.usual_mm(kind, "fdm") + 0.1)
    out = FS.advice(kind, "fdm", s, "all loose")
    nxt = out["next_steps"]
    assert out["clearance_mm"] is None and len(nxt) == len(s)
    assert nxt[0] < s[0] and s[0] in [round(x, 4) for x in nxt] and nxt[-1] <= s[-1]
    assert np.ptp(np.diff(nxt)) < 1e-9 and np.diff(nxt)[0] == pytest.approx(np.diff(s)[0])


@pytest.mark.parametrize("kind", FS.KINDS)
def test_all_tight_asks_for_a_looser_strip_that_repeats_the_loosest_clearance(kind):
    s = FS.steps(kind, "fdm")
    out = FS.advice(kind, "fdm", s, "all tight")
    nxt = out["next_steps"]
    assert out["clearance_mm"] is None and nxt[-1] > s[-1] and s[-1] in [round(x, 4) for x in nxt]
    assert max(nxt) <= FS.top_mm(kind) + 1e-12


def test_the_best_at_the_tight_end_is_kept_and_a_strip_that_goes_further_is_offered():
    s = FS.steps("snap", "fdm")
    out = FS.advice("snap", "fdm", s, 1)
    assert out["clearance_mm"] == s[0] and out["next_steps"][0] < s[0] and "lower clearance" in out["message"]
    assert "kept for now" in out["message"] and s[0] in out["next_steps"] and s[1] in out["next_steps"]


def test_the_best_at_the_loose_end_is_kept_and_a_strip_that_goes_further_is_offered():
    s = FS.steps("snap", "fdm")
    out = FS.advice("snap", "fdm", s, 5)
    assert out["clearance_mm"] == s[-1] and out["next_steps"][-1] > s[-1] and "higher clearance" in out["message"]
    assert "kept for now" in out["message"] and s[-1] in out["next_steps"] and s[-2] in out["next_steps"]


def test_at_the_limit_of_what_can_be_made_the_end_one_is_kept_and_the_message_says_so():
    low = FS.steps("pin", "fdm", centre=0.0)
    assert low[0] == 0.0
    out = FS.advice("pin", "fdm", low, 1)
    assert out["clearance_mm"] == 0.0 and out["next_steps"] is None and "nothing tighter" in out["message"]
    high = FS.steps("pin", "fdm", centre=1.0)
    out = FS.advice("pin", "fdm", high, 5)
    assert out["clearance_mm"] == 1.0 and out["next_steps"] is None and "nothing looser" in out["message"]
    out = FS.advice("pin", "fdm", low, "all loose")
    assert out["clearance_mm"] is None and out["next_steps"] is None and "tight as Meshwright" in out["message"]
    out = FS.advice("pin", "fdm", high, "all tight")
    assert out["clearance_mm"] is None and out["next_steps"] is None and "no pin" in out["message"].lower()


def test_a_strip_nudged_by_the_edge_still_asks_for_new_ground():
    s = FS.steps("tab", "fdm", centre=0.1)               # 0 .. 0.2
    nxt = FS.advice("tab", "fdm", s, "all loose")["next_steps"]
    assert nxt is None                                    # it starts at 0: nothing tighter exists
    s = FS.steps("tab", "fdm", centre=0.15)               # 0.05 .. 0.25
    nxt = FS.advice("tab", "fdm", s, "all loose")["next_steps"]
    assert nxt[0] == 0.0 and len(nxt) == 5


@pytest.mark.parametrize("kind,words", [("tab", ("by hand", "wobble", "click")),
                                        ("snap", ("firm push", "click", "rattle")),
                                        ("ball", ("socket", "tilts", "falling out")),
                                        ("posable_hold", ("stays where you put it",)),
                                        ("posable_free", ("swings freely",))])
def test_the_message_says_what_fits_best_means_for_the_joint(kind, words):
    s = FS.steps(kind, "fdm")
    for answer in (3, 1, 5, "all loose", "all tight"):
        text = FS.advice(kind, "fdm", s, answer)["message"]
        assert all(w in text for w in words), (answer, text)


def test_no_message_says_that_a_joint_will_hold_click_or_fit():
    promises = re.compile(r"\b(will|would|should|is going to|guarantee\w*)\b[^.]*\b(hold|click|fit|work|snap|stay|swing)",
                          re.I)
    for kind in FS.KINDS:
        for tech in TECHS:
            s = FS.steps(kind, tech)
            for answer in (1, 3, 5, "all loose", "all tight"):
                text = FS.advice(kind, tech, s, answer)["message"]
                assert not promises.search(text.replace("Fits best means", "")), text
    for text in FS.FITS_BEST.values():
        assert not promises.search(text)


@pytest.mark.parametrize("answer", [0, 6, 2.5, "three", None, "", "all wobbly", True])
def test_an_answer_that_is_not_on_the_strip_is_refused(answer):
    with pytest.raises(FitStripError) as why:
        FS.advice("tab", "fdm", FS.steps("tab", "fdm"), answer)
    assert "from 1 to 5" in str(why.value)


@pytest.mark.parametrize("steps", [[0.1], [0.3, 0.2, 0.1], [0.1, 0.2, 0.4], [0.1, "x", 0.3], [-0.1, 0.0, 0.1], [0.9, 1.0, 1.1]])
def test_steps_that_are_not_a_strip_are_refused(steps):
    with pytest.raises(FitStripError):
        FS.advice("tab", "fdm", steps, 2)


def test_the_answer_may_be_a_number_as_text_or_a_whole_float():
    s = FS.steps("pin", "fdm")
    assert FS.advice("pin", "fdm", s, "3")["clearance_mm"] == FS.advice("pin", "fdm", s, 3.0)["clearance_mm"] == s[2]


# ====================================================================== the pieces
@pytest.mark.parametrize("kind,tech", EVERY)
def test_every_piece_is_closed_wound_one_way_outward_and_one_solid(kind, tech):
    for piece in strip(kind, tech):
        m = mesh_of(piece)
        assert m.is_watertight and m.is_winding_consistent and m.volume > 0
        assert len(m.split(only_watertight=False)) == 1, piece["name"]
        assert np.isfinite(piece["vertices"]).all() and piece["faces"].shape[1] == 3
        assert 0 <= piece["faces"].min() and piece["faces"].max() < len(piece["vertices"])


@pytest.mark.parametrize("kind,tech", EVERY)
def test_every_piece_lies_flat_on_the_bed_and_apart_from_the_others(kind, tech):
    s = strip(kind, tech)
    boxes = [np.array([p["vertices"].min(axis=0), p["vertices"].max(axis=0)]) for p in s]
    for b in boxes:
        assert b[0][2] == pytest.approx(0.0, abs=1e-9)
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            gap = np.maximum(b[0][:2] - a[1][:2], a[0][:2] - b[1][:2]).max()
            assert gap >= FS.GAP_MM - 1e-6, "pieces must not touch or share a first layer"


@pytest.mark.parametrize("kind,tech", EVERY)
def test_the_strip_has_a_hole_for_each_step_and_the_pegs_to_try(kind, tech):
    s = strip(kind, tech)
    values = FS.steps(kind, tech)
    assert [h["number"] for h in s.facts["holes"]] == [1, 2, 3, 4, 5]
    assert [h["clearance_mm"] for h in s.facts["holes"]] == pytest.approx(values)
    names = [p["name"] for p in s]
    assert names[0] == "Holes 1 to 5"
    if kind in ("tab", "snap"):                  # the ridge or the taper depends on the clearance: one peg each
        assert names[1:] == [f"Peg {i}" for i in range(1, 6)]
    else:
        assert len(names) == 2 and names[1] in ("Peg", "Dowel")


@pytest.mark.parametrize("kind", PLAIN)
def test_there_is_one_peg_exactly_where_the_real_peg_is_the_same_at_every_clearance(kind):
    s = strip(kind, "fdm")
    _, pegs, joints, _ = FS._plain_holes(kind, "fdm", FS.steps(kind, "fdm"), FS.SIZE_MM[kind], WALL["fdm"])
    alike = all(np.array_equal(pegs[0][0], p[0]) for p in pegs[1:])
    if kind == "ball":                           # the ball and neck are alike; only how far it stands from the face differs
        alike = True
    assert (len(s.facts["pegs"]) == 1) == alike


@pytest.mark.parametrize("kind,tech", EVERY)
def test_the_strip_is_small(kind, tech):
    info = FS.summary(strip(kind, tech), tech)
    assert info["volume_cm3"] < 25 and max(info["size_mm"][:2]) < 90 and info["size_mm"][2] < 25
    assert info["estimate"] is not None and info["estimate"]["seconds"] > 0
    assert info["volume_cm3"] == pytest.approx(sum(mesh_of(p).volume for p in strip(kind, tech)) / 1000, abs=1e-3)


def test_the_same_strip_is_made_every_time():
    a = FS.build("tab", "fdm", FS.steps("tab", "fdm"), wall=1.2)
    b = FS.build("tab", "fdm", FS.steps("tab", "fdm"), wall=1.2)
    assert all(np.array_equal(x["vertices"], y["vertices"]) and np.array_equal(x["faces"], y["faces"])
               for x, y in zip(a, b))


@pytest.mark.parametrize("kind,size", [("tab", 14.0), ("pin", 4.0), ("snap", 8.0), ("ball", 6.0), ("posable_hold", 10.0)])
def test_another_size_makes_another_strip_all_the_same(kind, size):
    s = FS.build(kind, "fdm", FS.steps(kind, "fdm"), wall=1.2, size=size)
    assert s.facts["size_mm"] == size
    assert all(mesh_of(p).is_watertight for p in s)


@pytest.mark.parametrize("kind,size", [("pin", 1.0), ("tab", 3.0), ("ball", 3.0), ("posable_hold", 30.0), ("pin", "wide")])
def test_a_size_the_joint_cannot_have_is_refused_in_words(kind, size):
    with pytest.raises(FitStripError) as why:
        FS.build(kind, "fdm", FS.steps(kind, "fdm"), wall=1.2, size=size)
    assert str(why.value)[0].isupper() and str(why.value).endswith(".")


# ====================================================================== the joint is the real one
def _real_cut(kind, tech, c, size, wall, joint):
    """A real cut through a box with this joint placed by hand: the lower and the upper part, and the cut's section."""
    mesh = trimesh.creation.box(extents=(60, 60, 80))
    model = D.Model(mesh.vertices, mesh.faces)
    section = D.Section(model, [0, 0, 1], [0, 0, 0], "limb", 1.0)
    item = {"id": "j", "kind": kind, "u": 0.0, "v": 0.0, "angle_deg": 0.0, "width_mm": joint.width,
            "thick_mm": joint.thick, "diameter_mm": 0.0 if kind == "tab" else size, "depth_mm": joint.depth,
            "clearance_mm": c, "ridge": True, "flip": False}
    plan = D.plan(section, {"mode": "hand", "items": [item]}, [], D.Settings(tech, wall, {kind: c}))
    assert not [p for p in plan.said if p["level"] == "stop"], plan.said
    sep = D.Separated(model, [section])
    parts = D.pieces(D.assemble(sep, [plan], 5.0, apart=False))
    lower = next(p for p in parts if p[0][:, 2].min() < -1.0)
    upper = next(p for p in parts if p[0][:, 2].min() > -1.0)
    return _framed(lower, section), _framed(upper, section), section


def _framed(part, section):
    """(vertices, faces) of a real part in the joint's own frame: the cut face at z = 0, the part's side above it if it is the upper."""
    v, f = part
    return np.column_stack([v @ section.u, v @ section.v, v @ section.n]), f


def _off(points, vertices, faces):
    """
    The most any of `points` is from the SURFACE of the mesh. Not from its nearest corner: a boolean may add
    corners along an edge (manifold3d 4 does) and the same surface is then drawn with other triangles.
    """
    if not len(points):
        return 0.0
    mesh = trimesh.Trimesh(vertices, faces, process=False)
    return float(np.abs(trimesh.proximity.closest_point(mesh, points)[1]).max())


def _near(a, b):
    """The most any corner of `a` is from the nearest of `b`."""
    return float(cKDTree(b).query(a)[0].max()) if len(a) else 0.0


def _bar_in_the_joints_frame(s, row):
    """The bar as the joint sees it: its own axis at the origin, the cut face at z = 0 and the hole above it."""
    v = s[0]["vertices"]
    top = s.facts["bar_mm"][2]
    return np.column_stack([v[:, 0] - row["seat"][0], row["seat"][1] - v[:, 1], top - v[:, 2]]), s[0]["faces"]


@pytest.mark.parametrize("kind", ("tab", "pin", "snap", "ball", "dowel"))
@pytest.mark.parametrize("tech", TECHS)
def test_a_hole_of_the_strip_is_the_hole_a_real_cut_makes_at_that_size_and_clearance(kind, tech):
    s = strip(kind, tech)
    for k in (0, 2, 4):
        row = s.facts["holes"][k]
        c = row["clearance_mm"]
        joint, _ = FS._real_joint(kind, tech, c, FS.SIZE_MM[kind], WALL[tech])
        _, (rv, rf), _ = _real_cut(kind, tech, c, FS.SIZE_MM[kind], WALL[tech], joint)
        (bv, bf) = _bar_in_the_joints_frame(s, row)
        # Only inside the hole's own span, not the number beside it, which the real cut does not have.
        reach = np.array(row["span_mm"]) / 2 + 1e-6
        mine = bv[(bv[:, 2] > 1e-9) & (np.abs(bv[:, :2]) <= reach).all(axis=1)]
        real = rv[(rv[:, 2] > 1e-9) & (rv[:, 2] < joint.depth + 1.0) & (np.abs(rv[:, :2]) <= reach).all(axis=1)]
        # Corners of the hole in each, below the cut face, lie on the other one's surface.
        assert len(mine) > 20 and len(real) > 20
        assert _off(real, bv, bf) < 1e-6 and _off(mine, rv, rf) < 1e-6, (k, c)


@pytest.mark.parametrize("kind", ("tab", "pin", "snap"))
@pytest.mark.parametrize("tech", TECHS)
def test_a_peg_of_the_strip_is_the_peg_a_real_cut_makes_at_that_size_and_clearance(kind, tech):
    s = strip(kind, tech)
    numbered = len(s.facts["pegs"]) > 1
    for k in (0, 2, 4):
        c = s.facts["holes"][k]["clearance_mm"]
        peg = s.facts["pegs"][k if numbered else 0]
        joint, _ = FS._real_joint(kind, tech, c, FS.SIZE_MM[kind], WALL[tech])
        (lv, lf), _, _ = _real_cut(kind, tech, c, FS.SIZE_MM[kind], WALL[tech], joint)
        v = s[peg["piece"]]["vertices"] - np.array(peg["seat"])
        real, mine = lv[lv[:, 2] > 1e-9], v[v[:, 2] > 1e-9]
        assert len(real) > 20 and len(mine) > 20
        assert _off(real, v, s[peg["piece"]]["faces"]) < 1e-6 and _off(mine, lv, lf) < 1e-6, (k, c)


@pytest.mark.parametrize("tech", TECHS)
def test_the_dowel_of_the_strip_is_the_dowel_a_real_cut_prints(tech):
    s = strip("dowel", tech)
    joint, _ = FS._real_joint("dowel", tech, 0.2, FS.SIZE_MM["dowel"], WALL[tech])
    real, _ = CUT._dowels([{"d": joint.diameter, "depth": joint.depth}], 1.0)
    real = real[np.linalg.norm(real[:, :2] - real[:, :2].mean(axis=0), axis=1) > 1e-6]     # the corners, not the middles
    mine = s[1]["vertices"]
    mine = mine[np.linalg.norm(mine[:, :2] - mine[:, :2].mean(axis=0), axis=1) > 1e-6]
    real = real - real.min(axis=0)
    mine = mine - mine.min(axis=0)
    assert np.ptp(mine[:, 2]) == pytest.approx(2 * joint.depth) and _near(real, mine) < 1e-9 and _near(mine, real) < 1e-9


@pytest.mark.parametrize("tech", TECHS)
def test_the_ball_of_the_strip_is_the_ball_of_a_real_ball_joint(tech):
    s = strip("ball", tech)
    peg = s.facts["pegs"][0]
    v = s[1]["vertices"] - np.array(peg["seat"])
    R = FS.SIZE_MM["ball"] / 2
    for k in (0, 4):
        c = s.facts["holes"][k]["clearance_mm"]
        joint, _ = FS._real_joint("ball", tech, c, FS.SIZE_MM["ball"], WALL[tech])
        (lv, lf), _, _ = _real_cut("ball", tech, c, FS.SIZE_MM["ball"], WALL[tech], joint)
        centre = joint.ball["height"] - R
        rel = lv[lv[:, 2] > 1e-9] - np.array([0, 0, centre])
        # The ball and its neck down to the neck's end (the strip's neck goes on, to its handle), turned: the
        # strip's ball stands on its far pole, which the bed flattens, so that is left out.
        ball = rel[rel[:, 2] >= -np.sqrt(R * R - (CON.BALL_NECK * R) ** 2) - 1e-9] * np.array([1, -1, -1])
        ball = ball[ball[:, 2] > -R * np.cos(np.radians(FS._flat_deg(tech))) + 1e-6]
        assert len(ball) > 100
        assert _off(ball, v, s[1]["faces"]) < 1e-9
    assert v[:, 2].min() == pytest.approx(-R * np.cos(np.radians(FS._flat_deg(tech))), abs=1e-6)


def _rod_cut(fit, tech, c):
    rod = trimesh.creation.cylinder(radius=FS.SIZE_MM["posable_" + fit], height=60, sections=96)
    out = CUT.cut(rod.vertices, rod.faces, (0, 0, 0), (0, 0, 1), keep="both", gap=0.0, near=None)
    parts = []
    for k in (0, 1):
        f = out["faces"][out["part"] == k]
        used, inverse = np.unique(f, return_inverse=True)
        parts.append({"vertices": out["vertices"][used], "faces": inverse.reshape(f.shape), "corner_uv": None,
                      "face_values": {}})
    n = np.array([0.0, 0.0, 1.0])
    u, v = CUT._basis(n)
    frame = {"origin": np.zeros(3), "u": u, "v": v, "n": n}
    rings, rooms = JB.view(parts[0], parts[1], frame, 1.0)
    joint = JB.plan(rings, rooms, tech, fit, ball_mm=FS.SIZE_MM["posable_" + fit], clearance_mm=c, wall=WALL[tech])
    return JB.shape(parts[0], parts[1], frame, joint)[:2], joint


@pytest.mark.parametrize("fit", JB.FITS)
@pytest.mark.parametrize("tech", TECHS)
def test_the_sockets_and_ball_of_the_strip_are_those_of_a_real_full_motion_joint(fit, tech):
    kind = "posable_" + fit
    s = strip(kind, tech)
    for k in (0, 2, 4):
        row, peg = s.facts["holes"][k], s.facts["pegs"][0]
        c = row["clearance_mm"]
        (lower, upper), real = _rod_cut(fit, tech, c)
        # The same joint is planned, so the same sizes come out ...
        mine = FS._posable_holes(kind, tech, [c], FS.SIZE_MM[kind], WALL[tech])[1][0]
        keys = [x for x in real if x != "notes"]
        assert keys == [x for x in mine if x != "notes"]
        for x in keys:                       # a centre is found to a rounding error, so numbers are compared, not bits
            if isinstance(real[x], (int, float)) and not isinstance(real[x], bool):
                assert mine[x] == pytest.approx(real[x], abs=1e-9), x
            else:
                assert mine[x] == real[x], x
        # ... and the real socket's corners are the strip's, on the strip's own bar.
        h = real["height_mm"]
        face = upper["faces"][upper["made"] == JB.SOCKET]
        socket = upper["vertices"][face.ravel()] - np.array([0, 0, h])
        bar = s[0]["vertices"] - np.array(row["seat"])
        bar = bar * np.array([1, -1, -1])                       # the bar's holes open upwards: the real socket opens up
        # Only the sphere itself is compared (its corners lie a hair outside the nominal radius: the facets are
        # drawn round the circle), not the funnel and the floor, which the bar and the limb shape differently.
        Rs = real["socket_radius_mm"]
        around = bar[np.abs(np.linalg.norm(bar, axis=1) - Rs) < 0.05]
        socket = socket[np.abs(np.linalg.norm(socket, axis=1) - Rs) < 0.05]
        assert len(socket) > 1000 and len(around) > 1000
        centred = upper["vertices"] - np.array([0, 0, h])
        assert _off(socket, bar, s[0]["faces"]) < 1e-6 and _off(around, centred, upper["faces"]) < 1e-6
        # The ball: the real ball's corners (its made faces), turned, are on the strip's peg.
        ball = lower["vertices"][lower["faces"][lower["made"] == JB.BALL].ravel()] - np.array([0, 0, h])
        ball = ball * np.array([1, -1, -1])
        peg_v = s[peg["piece"]]["vertices"] - np.array(peg["seat"])
        keep = ball[ball[:, 2] > -(FS.SIZE_MM[kind] / 2) * np.cos(np.radians(FS._flat_deg(tech))) + 1e-6]
        assert len(keep) > 500 and _off(keep, peg_v, s[peg["piece"]]["faces"]) < 1e-6


# ====================================================================== peg and hole clear each other by the clearance
def _seated(s, number):
    v, f = FS.seated(s, number)
    return solid(s[0]["vertices"], s[0]["faces"]), solid(v, f)


def _gap(bar, peg, z, most):
    """How far apart the peg and the bar are at height z: the largest amount the peg's section can grow before it touches."""
    a, b = bar.slice(z), peg.slice(z)
    assert a.area() > 0 and b.area() > 0
    low, high = 0.0, most
    for _ in range(18):
        mid = (low + high) / 2
        if (b.offset(mid, M.JoinType.Round, 2.0, 96) ^ a).area() > 1e-5:
            high = mid
        else:
            low = mid
    return low


def _heights(s, row, kind):
    top = s.facts["bar_mm"][2]
    if kind in ("ball", "posable_hold", "posable_free"):
        return [row["seat"][2]]                                  # across the ball's middle
    depth = row["depth_mm"]
    return [top - d for d in np.linspace(1.5, depth - 1.0, 7)]


@pytest.mark.parametrize("kind,tech", EVERY)
def test_peg_and_hole_never_touch_and_are_apart_by_the_clearance_at_every_height(kind, tech):
    s = strip(kind, tech)
    for number in (1, 3, 5):
        bar, peg = _seated(s, number)
        assert (bar ^ peg).volume() < 1e-6, "the peg is inside the bar"
        row = s.facts["holes"][number - 1]
        c = row["clearance_mm"]
        gaps = [_gap(bar, peg, z, c + 1.0) for z in _heights(s, row, kind)]
        # Never nearer than the clearance (a hair for the flats of the polygons) ...
        assert min(gaps) >= c - 0.02, (kind, number, c, gaps)
        # ... and, somewhere, exactly that: the real joint leaves no more than it was asked to.
        assert min(gaps) <= c + 0.02, (kind, number, c, gaps)


def test_a_looser_hole_leaves_a_larger_gap_by_just_the_step():
    s = strip("pin", "fdm")
    gaps = []
    for number in (1, 5):
        bar, peg = _seated(s, number)
        gaps.append(_gap(bar, peg, s.facts["bar_mm"][2] - 4.0, 1.0))
    assert gaps[1] - gaps[0] == pytest.approx(4 * FS.STEP_MM["fdm"], abs=0.02)


# ====================================================================== the numbers
def _outline_length(rings):
    return sum(float(np.linalg.norm(np.roll(r, -1, axis=0) - r, axis=1).sum()) for r in rings)


@pytest.mark.parametrize("tech,printer", [("fdm", FILAMENT_PRINTER), ("resin", RESIN_PRINTER)])
def test_numbers_are_readable_at_the_printers_smallest_feature(tech, printer):
    profile = P.profile(printer_id=printer)
    wall = round(max(1.0, profile["min_feature_mm"] * 3), 3)
    for number in range(1, 10):
        height = FS.text_height(tech, wall)
        rings, w, h = TM.outlines(str(number), height)
        area = TM.filled(rings, "even_odd").area()
        stroke = 2 * area / _outline_length(rings)               # mean width of the strokes
        assert height >= LAB.MIN_HEIGHT_MM[tech]
        assert stroke >= 2 * profile["min_feature_mm"], (number, stroke)
    assert FS.text_height("fdm", 1.8) > FS.text_height("fdm", 1.2)          # a 0.6 mm nozzle gets bigger numbers


@pytest.mark.parametrize("kind,tech", EVERY)
def test_every_hole_carries_its_number_cut_in_at_the_depth_labels_use(kind, tech):
    s = strip(kind, tech)
    f = s.facts
    assert f["number_depth_mm"] == LAB.DEPTH_MM[tech] and f["number_height_mm"] >= LAB.MIN_HEIGHT_MM[tech]
    top = f["bar_mm"][2]
    bar = mesh_of(s[0])
    for row in f["holes"]:
        x, y = row["number_at"]
        # Looked at from above, the number's own box holds engraved floor, one depth below the top face.
        floor = bar.vertices[np.isclose(bar.vertices[:, 2], top - f["number_depth_mm"])]
        inside = floor[(np.abs(floor[:, 0] - x) < 6) & (np.abs(floor[:, 1] - y) < f["number_height_mm"])]
        assert len(inside) >= 8, row["number"]
    assert top - f["number_depth_mm"] >= f["wall_mm"], "a wall of bar is left under the numbers"


@pytest.mark.parametrize("kind,tech", EVERY)
def test_the_numbers_are_a_wall_clear_of_every_joint_and_cut_nothing_but_themselves(kind, tech):
    s = strip(kind, tech)
    f = s.facts
    wall, th = f["wall_mm"], f["number_height_mm"]
    boxes = []
    for row in f["holes"]:
        w = TM.outlines(str(row["number"]), th)[1]
        x, y = row["number_at"]
        number = np.array([[x - w / 2, y - th / 2], [x + w / 2, y + th / 2]])
        hole = np.array([row["seat"][:2]]) + np.array([[-1], [1]]) * np.array(row["span_mm"]) / 2
        gap = np.maximum(number[0] - hole[1], hole[0] - number[1]).max()
        assert gap >= wall - 1e-6, (row["number"], gap)
        boxes.append(number)
    for a, b in zip(boxes, boxes[1:]):
        assert np.maximum(b[0] - a[1], a[0] - b[1]).max() > 0
    # Nothing more is removed than the numbers: the bar is its box less the holes less the numbers, by volume.
    length, width, top = f["bar_mm"]
    numbers = sum(TM.filled(TM.outlines(str(r["number"]), th)[0], "even_odd").area() for r in f["holes"]) \
        * f["number_depth_mm"]
    box = solid(*_cube(length, width, top))
    if kind.startswith("posable"):
        holes = 0.0
        for row in f["holes"]:
            tool = JB._tools(JB.plan(*_circle(FS.SIZE_MM[kind]), tech, kind.split("_")[1], ball_mm=FS.SIZE_MM[kind],
                                      clearance_mm=row["clearance_mm"], wall=WALL[tech]))["socket"]
            v = tool[0] * np.array([1, -1, -1]) + np.array(row["seat"])
            holes += (box ^ solid(v, tool[1])).volume()
    else:
        holes = sum(abs(trimesh.Trimesh(*FS._real_joint(kind, tech, r["clearance_mm"], FS.SIZE_MM[kind],
                                                         WALL[tech])[0].solid(hole=1), process=False).volume)
                    for r in f["holes"])
    assert mesh_of(s[0]).volume == pytest.approx(length * width * top - holes - numbers, rel=2e-4)


def _cube(x, y, z):
    cube = trimesh.creation.box(extents=(x, y, z)).apply_translation((x / 2, y / 2, z / 2))
    return cube.vertices, cube.faces


def _circle(size):
    a = np.linspace(0, 2 * np.pi, 96, endpoint=False)
    ring = np.column_stack([size * np.cos(a), size * np.sin(a)])
    roomy = lambda point, radius: 1000.0                           # noqa: E731
    return [ring], (roomy, roomy)


@pytest.mark.parametrize("kind,tech", [(k, t) for k, t in EVERY if k in ("tab", "snap")])
def test_each_numbered_peg_carries_its_number_clear_of_its_foot_and_over_a_floor_of_plate(kind, tech):
    s = strip(kind, tech)
    f = s.facts
    wall = f["wall_mm"]
    for peg in f["pegs"]:
        v = s[peg["piece"]]["vertices"]
        plate_top = peg["seat"][2]
        floor = v[np.isclose(v[:, 2], plate_top - f["number_depth_mm"])]
        body = v[v[:, 2] > plate_top + 1e-9]
        assert len(floor) > 8 and len(body) > 8
        # The number's box and the peg's box, seen from above, are a wall apart.
        n_lo, n_hi = floor[:, :2].min(axis=0), floor[:, :2].max(axis=0)
        b_lo, b_hi = body[:, :2].min(axis=0), body[:, :2].max(axis=0)
        assert np.maximum(n_lo - b_hi, b_lo - n_hi).max() >= wall - 1e-6, peg["name"]
        assert plate_top - f["number_depth_mm"] >= wall, "a wall of plate is left under the number"
        assert peg["number"] == int(peg["name"].split()[-1])
        assert (n_hi - n_lo)[1] >= f["number_height_mm"] * 0.6          # it is the glyph, not a speck


# ====================================================================== printing
@pytest.mark.parametrize("kind,tech", EVERY)
def test_no_piece_needs_supports_anywhere_as_it_lies_on_the_bed(kind, tech):
    # Exactly the printer's limit counts as needing support (the app's own tie rule). The click ridge of a real snap pin
    # is cut at exactly that angle, whichever way it stands, so it is checked just under it.
    limit = overhang.THRESHOLD_DEG[tech] - (0.5 if kind == "snap" else 0.0)
    for piece in strip(kind, tech):
        found = overhang.measure(mesh_of(piece), (0, 0, 1), limit, 1.0, islands=False, on_plate_mm=0.2)
        assert found["faces"] == 0, (piece["name"], found["area_mm2"])


@pytest.mark.parametrize("kind,tech", EVERY)
def test_the_holes_open_upwards_and_the_bar_is_solid_at_the_bed(kind, tech):
    s = strip(kind, tech)
    bar = solid(s[0]["vertices"], s[0]["faces"])
    length, width, top = s.facts["bar_mm"]
    assert bar.slice(0.05).area() == pytest.approx(length * width, rel=1e-6)
    assert bar.slice(top - 0.05).area() < length * width - 20
    # The face a hole opens in is the bar's highest, flat, level one.
    assert s[0]["vertices"][:, 2].max() == pytest.approx(top)


def test_a_ball_is_printed_ball_down_with_the_flat_the_printer_can_build_on():
    for tech in TECHS:
        for kind in ("ball", "posable_hold"):
            s = strip(kind, tech)
            v = s[1]["vertices"]
            low = v[np.isclose(v[:, 2], 0.0)]
            R = FS.SIZE_MM[kind] / 2
            expected = R * np.sin(np.radians(FS._flat_deg(tech)))
            assert np.linalg.norm(low[:, :2] - low[:, :2].mean(axis=0), axis=1).max() == pytest.approx(expected, rel=0.02)
            assert FS._flat_deg(tech) > overhang.THRESHOLD_DEG[tech]
            assert any("flat" in n for n in s.notes)


def test_the_flat_of_the_ball_is_further_round_than_the_rim_reaches_at_the_most_it_tilts():
    for tech in TECHS:
        for kind in ("ball", "posable_hold", "posable_free"):
            s = strip(kind, tech)
            assert not any("comes near the socket's rim" in n for n in s.notes), (kind, tech)


# ====================================================================== the service
@pytest.fixture
def host():
    class Host(FitStripMixin):
        _panel_printer = ""

        def __init__(self):
            self.said = []

        def log(self, message, level="info"):
            self.said.append(message)
    return Host()


def test_a_strip_is_built_for_a_printer_and_saved_as_an_stl_with_a_plain_name(host):
    out = host.fit_strip("tab", FILAMENT_PRINTER)
    assert out["success"] and out["kind"] == "tab" and out["technology"] == "fdm"
    assert out["steps"] == FS.steps("tab", "fdm") and out["current_mm"] == 0.2
    assert out["printer"] == "Anycubic Kobra 2"
    assert os.path.basename(out["file"]) == "Fit test - locking tab 0.1 to 0.3 mm.stl" and os.path.isfile(out["file"])
    assert os.path.basename(os.path.dirname(os.path.dirname(out["file"]))).startswith("meshwright-fit-")
    loaded = trimesh.load(out["file"])
    bodies = loaded.split(only_watertight=False)
    assert len(bodies) == 6 and all(b.is_watertight for b in bodies)
    assert out["size_mm"] == [round(float(x), 1) for x in np.ptp(loaded.vertices, axis=0)]
    assert out["volume_cm3"] == pytest.approx(loaded.volume / 1000, abs=2e-3)
    assert "choose the lowest number" in out["message"] and out["warnings"] == []
    assert os.path.basename(out["file"]) in out["message"]


def test_a_resin_printer_gets_resin_steps_and_a_file_for_each_kind(host):
    for kind in FS.KINDS:
        out = host.fit_strip(kind, RESIN_PRINTER)
        assert out["technology"] == "resin" and out["steps"] == FS.steps(kind, "resin")
        assert os.path.isfile(out["file"]) and out["file"].endswith(".stl")
        assert os.path.basename(out["file"]).startswith("Fit test - ")


def test_two_strips_of_one_joint_have_names_of_their_own_that_windows_takes(host):
    """The name is the tab's too: two tabs called the same could not be told apart."""
    for kind in FS.KINDS:
        for printer in (FILAMENT_PRINTER, RESIN_PRINTER):
            first, second = host.fit_strip(kind, printer), host.fit_strip(kind, printer, centre=0.41)
            names = [os.path.basename(r["file"]) for r in (first, second)]
            assert names[0] != names[1]
            for name, r in zip(names, (first, second)):
                assert not set(name) & set('<>:"/\\|?*') and name.isascii() and len(name) < 80
                assert name.endswith(f" {r['steps'][0]:g} to {r['steps'][-1]:g} mm.stl") and name in r["message"]


def test_the_same_kind_saved_twice_does_not_replace_a_file_a_slicer_may_have_open(host):
    a = host.fit_strip("pin", FILAMENT_PRINTER)["file"]
    b = host.fit_strip("pin", FILAMENT_PRINTER)["file"]
    assert a != b and os.path.isfile(a) and os.path.isfile(b) and os.path.basename(a) == os.path.basename(b)


def test_a_strip_kept_in_the_persons_own_folder_stays_there_and_replaces_nothing(host, tmp_path):
    first = host.fit_strip("pin", FILAMENT_PRINTER, folder=str(tmp_path))
    second = host.fit_strip("pin", FILAMENT_PRINTER, folder=str(tmp_path))
    assert os.path.dirname(first["file"]) == str(tmp_path) and first["temporary"] is False
    assert second["file"] != first["file"] and os.path.isfile(first["file"]) and os.path.isfile(second["file"])
    assert host.fit_strip("pin", FILAMENT_PRINTER)["temporary"] is True
    with pytest.raises(FS.FitStripError, match="There is no folder"):
        host.fit_strip("pin", FILAMENT_PRINTER, folder=str(tmp_path / "gone"))


def test_the_usual_clearance_can_be_gone_back_to(host):
    steps = host.fit_strip("tab", FILAMENT_PRINTER)["steps"]
    host.fit_strip_answer("tab", FILAMENT_PRINTER, steps, 4)
    assert MY.joint_clearance(FILAMENT_PRINTER, "tab") == steps[3]
    out = host.fit_strip_answer("tab", FILAMENT_PRINTER, [], "usual")
    assert out["success"] and out["remembered"] is False and out["clearance_mm"] == 0.2
    assert MY.joint_clearance(FILAMENT_PRINTER, "tab") is None and "usual 0.2 mm" in out["message"]


@pytest.mark.parametrize("centre", [True, False])
def test_a_yes_or_no_is_not_a_clearance(centre):
    with pytest.raises(FS.FitStripError, match="number"):
        FS.steps("pin", "fdm", centre)


def test_the_last_chosen_printer_is_used_when_none_is_given(host):
    host._panel_printer = RESIN_PRINTER
    assert host.fit_strip("pin")["technology"] == "resin"
    assert host.fit_strip("pin", FILAMENT_PRINTER)["technology"] == "fdm"
    host._panel_printer = ""
    assert host.fit_strip("pin")["technology"] == "fdm"           # no printer chosen: a filament printer


def test_a_printer_that_is_not_known_is_refused_in_words(host):
    with pytest.raises(FitStripError) as why:
        host.fit_strip("pin", "nobody|nothing")
    assert "not in the list" in str(why.value)
    with pytest.raises(FitStripError):
        host.fit_strip("hinge", FILAMENT_PRINTER)


def test_a_strip_larger_than_the_plate_says_so_in_words_and_is_still_made(host):
    MY.save({"nickname": "Tiny", "technology": "fdm", "nozzle_mm": 0.4, "build_mm": [40, 40, 40]})
    mine = MY.listing()[0]["machine_id"]
    out = host.fit_strip("tab", mine)
    assert os.path.isfile(out["file"]) and len(out["warnings"]) == 1
    assert "does not fit" in out["warnings"][0] and "40 by 40 mm" in out["warnings"][0]
    big = host.fit_strip("tab", "anycubic|kobra 3 max")
    assert big["warnings"] == []


def test_the_printers_size_changes_nothing_about_the_joint(host):
    a = host.fit_strip("tab", "anycubic|kobra 3 max")
    b = host.fit_strip("tab", FILAMENT_PRINTER)
    assert trimesh.load(a["file"]).volume == pytest.approx(trimesh.load(b["file"]).volume)


def test_the_number_that_fits_best_is_kept_for_that_printer_and_used_by_the_cuts(host):
    out = host.fit_strip("tab", FILAMENT_PRINTER)
    ans = host.fit_strip_answer("tab", FILAMENT_PRINTER, out["steps"], 4)
    assert ans["success"] and ans["remembered"] and ans["clearance_mm"] == out["steps"][3] == 0.25
    assert ans["next_steps"] is None and "0.25 mm" in ans["message"] and "from now on" in ans["message"]
    assert MY.joint_clearance(FILAMENT_PRINTER, "tab") == 0.25
    assert MY.joint_clearance(FILAMENT_PRINTER, "pin") is None
    assert MY.joint_clearance(RESIN_PRINTER, "tab") is None
    # What the real cuts use: the settings of a drawn cut for that printer carry it, and a joint made on them has it.
    asking = types.SimpleNamespace(_panel_printer=FILAMENT_PRINTER)
    settings = DrawCutMixin._joint_settings(asking)
    assert settings.clearance["tab"] == 0.25 and settings.clearance["pin"] == CON.CLEARANCE_MM["fdm"]
    other = DrawCutMixin._joint_settings(types.SimpleNamespace(_panel_printer=RESIN_PRINTER))
    assert other.clearance["tab"] == 0.1
    mesh = trimesh.creation.box(extents=(60, 60, 80))
    section = D.Section(D.Model(mesh.vertices, mesh.faces), [0, 0, 1], [0, 0, 0], "limb", 1.0)
    plan = D.plan(section, {"mode": "auto", "kind": "tab"}, [], settings)
    assert plan.joints and plan.joints[0].clearance == 0.25
    # And the next strip says what is in use now.
    assert host.fit_strip("tab", FILAMENT_PRINTER)["current_mm"] == 0.25


def test_every_remembered_kind_reaches_the_cut_settings_of_its_own_printer(host):
    for kind in PLAIN:
        s = FS.steps(kind, "fdm")
        host.fit_strip_answer(kind, FILAMENT_PRINTER, s, 4)
        got = DrawCutMixin._joint_settings(types.SimpleNamespace(_panel_printer=FILAMENT_PRINTER)).clearance[kind]
        assert got == s[3]


def test_all_loose_and_all_tight_keep_nothing_and_leave_what_was_kept_before_as_it_was(host):
    out = host.fit_strip("snap", FILAMENT_PRINTER)
    assert MY.joint_clearance(FILAMENT_PRINTER, "snap") is None
    for answer in ("all tight", "all loose"):
        ans = host.fit_strip_answer("snap", FILAMENT_PRINTER, out["steps"], answer)
        assert ans["success"] and not ans["remembered"] and ans["clearance_mm"] is None
        assert ans["next_steps"] is not None and "Nothing was kept" in ans["message"]
        assert MY.joint_clearance(FILAMENT_PRINTER, "snap") is None
    host.fit_strip_answer("snap", FILAMENT_PRINTER, out["steps"], 3)
    kept = MY.joint_clearance(FILAMENT_PRINTER, "snap")
    assert kept == out["steps"][2]
    for answer in ("all tight", "all loose"):
        host.fit_strip_answer("snap", FILAMENT_PRINTER, out["steps"], answer)
        assert MY.joint_clearance(FILAMENT_PRINTER, "snap") == kept, "a kept clearance must stay as it was"
    ans = host.fit_strip_answer("snap", FILAMENT_PRINTER, out["steps"], "all tight")
    assert host.fit_strip("snap", FILAMENT_PRINTER, centre=ans["next_centre_mm"])["steps"] == ans["next_steps"]


def test_an_end_number_is_kept_at_once_even_though_a_further_strip_is_offered(host):
    out = host.fit_strip("snap", FILAMENT_PRINTER)
    for number in (1, 5):
        ans = host.fit_strip_answer("snap", FILAMENT_PRINTER, out["steps"], number)
        assert ans["remembered"] and ans["clearance_mm"] == out["steps"][number - 1]
        assert ans["next_steps"] is not None and "until you keep another" in ans["message"]
        assert MY.joint_clearance(FILAMENT_PRINTER, "snap") == out["steps"][number - 1]
        assert DrawCutMixin._joint_settings(types.SimpleNamespace(_panel_printer=FILAMENT_PRINTER)) \
            .clearance["snap"] == out["steps"][number - 1]


def test_the_clearance_in_use_is_shown_for_all_seven_kinds_before_any_strip_is_made(host):
    now = host.fit_strip_current(FILAMENT_PRINTER)
    assert now["success"] and now["printer"] == "Anycubic Kobra 2" and now["technology"] == "fdm"
    assert list(now["clearances"]) == list(FS.KINDS)
    assert all(row == {"mm": FS.usual_mm(k, "fdm"), "remembered": False} for k, row in now["clearances"].items())
    host.fit_strip_answer("tab", FILAMENT_PRINTER, FS.steps("tab", "fdm"), 4)
    now = host.fit_strip_current(FILAMENT_PRINTER)
    assert now["clearances"]["tab"] == {"mm": 0.25, "remembered": True}
    assert now["clearances"]["pin"]["remembered"] is False
    other = host.fit_strip_current(RESIN_PRINTER)
    assert other["technology"] == "resin" and other["clearances"]["tab"] == {"mm": 0.1, "remembered": False}
    assert host._fit_root is None, "nothing was built, so no folder was made"


def test_the_clearance_in_use_reads_and_writes_nothing_and_leaves_the_open_model_alone(host, monkeypatch):
    monkeypatch.setattr(SETTINGS, "put", lambda *a, **k: (_ for _ in ()).throw(AssertionError("wrote settings")))
    host._panel_printer = RESIN_PRINTER
    assert host.fit_strip_current()["technology"] == "resin"
    with pytest.raises(FitStripError):
        host.fit_strip_current("nobody|nothing")


def test_a_posable_clearance_is_kept_and_shown_once_my_printers_names_the_two_posable_kinds(host, monkeypatch):
    # The shared my_printers is getting these two names; here they are put in for the test, in memory only.
    monkeypatch.setattr(MY, "JOINT_KINDS", tuple(MY.JOINT_KINDS) + tuple(k for k in ("posable_hold", "posable_free")
                                                                        if k not in MY.JOINT_KINDS))
    steps = FS.steps("posable_free", "fdm")
    ans = host.fit_strip_answer("posable_free", FILAMENT_PRINTER, steps, 4)
    assert ans["remembered"] and MY.joint_clearance(FILAMENT_PRINTER, "posable_free") == steps[3]
    assert MY.joint_clearance(FILAMENT_PRINTER, "posable_hold") is None and MY.joint_clearance(FILAMENT_PRINTER, "ball") is None
    now = host.fit_strip_current(FILAMENT_PRINTER)["clearances"]
    assert now["posable_free"] == {"mm": steps[3], "remembered": True}
    assert now["posable_hold"] == {"mm": 0.15, "remembered": False}


def test_an_answer_for_a_printer_that_is_not_chosen_is_refused_and_keeps_nothing(host):
    steps = FS.steps("pin", "fdm")
    with pytest.raises(FitStripError) as why:
        host.fit_strip_answer("pin", "", steps, 3)
    assert "Choose your printer" in str(why.value)
    with pytest.raises(FitStripError):
        host.fit_strip_answer("pin", "nobody|nothing", steps, 3)
    with pytest.raises(FitStripError):
        host.fit_strip_answer("pin", FILAMENT_PRINTER, steps, 9)
    assert SETTINGS.get(MY.CLEARANCE_KEY) is None


def test_a_posable_clearance_is_kept_only_if_my_printers_has_a_place_for_it(host):
    steps = FS.steps("posable_hold", "fdm")
    ans = host.fit_strip_answer("posable_hold", FILAMENT_PRINTER, steps, 3)
    assert ans["clearance_mm"] == steps[2]
    if "posable_hold" in MY.JOINT_KINDS:
        assert ans["remembered"] and MY.joint_clearance(FILAMENT_PRINTER, "posable_hold") == steps[2]
    else:
        # Never kept under another joint's name: today's ball is a different joint with a different clearance.
        assert not ans["remembered"] and "cannot keep" in ans["message"]
        assert MY.joint_clearance(FILAMENT_PRINTER, "ball") is None and SETTINGS.get(MY.CLEARANCE_KEY) is None


def test_the_strip_and_the_advice_read_and_write_no_settings_at_all(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("settings were touched")
    for name in ("get", "put", "read"):
        monkeypatch.setattr(SETTINGS, name, refuse)
    s = FS.steps("tab", "fdm")
    FS.build("tab", "fdm", s, wall=1.2)
    FS.advice("tab", "fdm", s, 3)
    FS.advice("tab", "fdm", s, "all loose")


def test_making_a_strip_never_writes_settings_and_the_real_settings_file_is_not_the_one_used(host, monkeypatch):
    assert os.path.abspath(SETTINGS.settings_file()).startswith(os.path.abspath(os.environ["LOCALAPPDATA"]))
    monkeypatch.setattr(SETTINGS, "put", lambda *a, **k: (_ for _ in ()).throw(AssertionError("wrote settings")))
    host.fit_strip("tab", FILAMENT_PRINTER)
    host.fit_strip("ball", RESIN_PRINTER)
    assert not os.path.exists(SETTINGS.settings_file())


def test_the_open_model_is_not_touched(tmp_path):
    from engine.service import MeshService

    class Service(MeshService):
        pass

    svc = Service(log=lambda m, level="info": None, autosave=False)
    try:
        svc.file_path = "model.stl"
        svc._commit(trimesh.creation.box(extents=(20, 20, 20)), "load", guard=False)
        before = (svc.current.id, svc.current.mesh.vertices.copy(), svc.current.mesh.faces.copy(), len(svc.history))
        svc.fit_strip("tab", FILAMENT_PRINTER)
        svc.fit_strip_answer("tab", FILAMENT_PRINTER, FS.steps("tab", "fdm"), 2)
        after = (svc.current.id, svc.current.mesh.vertices, svc.current.mesh.faces, len(svc.history))
        assert before[0] == after[0] and before[3] == after[3]
        assert np.array_equal(before[1], after[1]) and np.array_equal(before[2], after[2])
    finally:
        svc.close()


@pytest.mark.parametrize("kind", ["tab", "snap"])
def test_all_tight_says_the_ridge_may_be_what_stops_it(kind):
    assert "ridge and no further" in FS.advice(kind, "fdm", FS.steps(kind, "fdm"), "all tight")["message"]
    assert "ridge and no further" not in FS.advice("pin", "fdm", FS.steps("pin", "fdm"), "all tight")["message"]
