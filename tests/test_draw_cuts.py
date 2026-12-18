"""
Draw cuts (engine/drawn_cut.py, engine/draw_service.py): several cuts planned on the model as it is
and made together, whatever order they are listed in, with joints placed by the engine or by hand.
Every part is closed and nothing but the cut changes; what the preview shows is what is made; and
whatever cannot be made is said first, in words.
"""
import copy
import sys
import types

import numpy as np
import pytest
import trimesh

manifold3d = pytest.importorskip("manifold3d")

from engine import connectors as CON  # noqa: E402
from engine import cut as CUT  # noqa: E402
from engine import drawn_cut as D  # noqa: E402
from engine import joint_ball as J  # noqa: E402
from engine import my_printers  # noqa: E402
from engine import posable as POSE  # noqa: E402
from engine.draw_service import DrawCutError  # noqa: E402
from engine.service import MeshService  # noqa: E402
from tests.test_split_figure import _figure, _hugging  # noqa: E402

M = manifold3d


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    s = MeshService(log=lambda m, level="info": s.said.append(m) if hasattr(s, "said") else None, autosave=False)
    s.said = []
    yield s
    s.close()


def load(svc, mesh, **kw):
    svc.file_path = "model.stl"
    svc._commit(mesh.copy(), "load", guard=False, **kw)
    return svc


def cylinder(r=10.0, h=60.0, sections=96):
    return trimesh.creation.cylinder(radius=r, height=h, sections=sections)


def from_manifold(m):
    got = m.to_mesh64()
    return trimesh.Trimesh(np.asarray(got.vert_properties)[:, :3], np.asarray(got.tri_verts, np.int64), process=False)


def cut(name, normal, at, kind="none", items=None, scope="limb"):
    joint = {"mode": "hand", "items": items} if items is not None else {"mode": "auto", "kind": kind}
    return {"id": name.lower(), "name": name, "normal": list(normal), "at": list(at), "scope": scope, "joint": joint}


def joint(kind, u=0.0, v=0.0, **kw):
    return {"id": kw.pop("id", f"{kind}{u:g}{v:g}"), "kind": kind, "u": u, "v": v, **kw}


# The figure standing with its arms out (tests/test_split_figure.py): x along the arms, z up.
WRIST = cut("Wrist", [1, 0, 0], [60, 0, 140], "tab")
SHOULDER = cut("Shoulder", [1, 0, 0], [28, 0, 140], "tab")
NECK = cut("Neck", [0, 0, 1], [0, 0, 155], "tab")
WAIST = cut("Waist", [0, 0, 1], [0, 0, 105], "tab", scope="all")


def parts_of(svc):
    """The model's parts as solids, checked: every one closed, the right way round, with a volume."""
    mesh = svc.current.mesh
    assert mesh.is_watertight and mesh.is_winding_consistent
    pieces = mesh.split(only_watertight=False)
    assert all(p.is_watertight and p.is_winding_consistent and p.volume > 0 for p in pieces)
    return pieces


def solid(mesh, move=(0, 0, 0)):
    m = M.Manifold(M.Mesh64(np.asarray(mesh.vertices, np.float64) + np.asarray(move, np.float64),
                            np.asarray(mesh.faces, np.uint64)))
    assert m.status() == M.Error.NoError
    return m


def overlap(a, b):
    return float((a ^ b).volume())


def joint_volumes(cuts_shown):
    """What the pegs add and the holes take away, from their own solids."""
    return sum(abs(D_volume(j["shape"])) for c in cuts_shown for j in c["joints"])


def D_volume(shape):
    return trimesh.Trimesh(np.reshape(shape["vertices"], (-1, 3)), np.reshape(shape["faces"], (-1, 3)),
                           process=False).volume


def planned(svc, cuts, unit=1.0):
    return svc._planned(svc.current, svc._drawn(cuts), unit)


def expected_change(svc, cuts, unit=1.0):
    """The volume the joints change the model by: pegs added, holes taken out (dowels left out)."""
    change = 0.0
    for row in planned(svc, cuts, unit)["rows"]:
        for j in row["plan"].joints:
            if j.kind != "dowel":
                change += trimesh.Trimesh(*j.solid(), process=False).volume
            for side in j.sides():
                change -= trimesh.Trimesh(*j.solid(hole=side), process=False).volume
    return change


# ------------------------------------------------------------------ several cuts together
@pytest.mark.parametrize("order", [(WRIST, SHOULDER), (SHOULDER, WRIST)], ids=["wrist first", "shoulder first"])
def test_a_hand_moves_out_with_its_arm_whichever_is_listed_first(svc, order):
    fig = _figure("T")
    res = load(svc, fig).make_cuts(list(order))
    assert res["success"] and res["operation"] == "make_cuts" and res["made"]["parts"] == 3
    pieces = sorted(parts_of(svc), key=lambda p: p.bounds[1][0])
    assert len(pieces) == 3
    body, arm, hand = pieces
    gaps = {c["name"]: c["gap_mm"] for c in res["made"]["cuts"]}
    np.testing.assert_allclose(body.bounds[0], fig.bounds[0], atol=1e-9)
    assert hand.bounds[1][0] == pytest.approx(fig.bounds[1][0] + gaps["Wrist"] + gaps["Shoulder"]), "moved by both"
    assert arm.bounds[0][0] == pytest.approx(28 + gaps["Shoulder"], abs=1e-3)
    for one, two in ((body, arm), (arm, hand), (body, hand)):
        assert overlap(solid(one), solid(two)) == 0
    assert arm.bounds[1][0] < hand.bounds[0][0], "the arm's peg stands clear of the hand"


def test_the_order_of_the_list_changes_nothing_to_the_last_bit(svc):
    load(svc, _figure("T"))
    cuts = [WRIST, NECK, WAIST, SHOULDER]
    made = []
    for order in ([0, 1, 2, 3], [3, 2, 1, 0], [2, 0, 3, 1]):
        svc.make_cuts([cuts[i] for i in order])
        st = svc.current
        made.append((st.mesh.vertices.copy(), st.mesh.faces.copy(), st.part_of.copy()))
        svc.undo()
    for other in made[1:]:
        for a, b in zip(made[0], other):
            assert np.array_equal(a, b)


def test_neck_waist_and_wrist_in_one_go_and_one_undo(svc):
    fig = _figure("T")
    load(svc, fig)
    before = svc.current
    change = expected_change(svc, [NECK, WAIST, WRIST])
    shown = svc.preview_cuts([NECK, WAIST, WRIST])
    assert shown["parts"] == 4 and all(c["ok"] for c in shown["cuts"])
    res = svc.make_cuts([NECK, WAIST, WRIST])
    pieces = parts_of(svc)
    assert len(pieces) == 4 == res["made"]["parts"] == svc.parts_overview()["count"]
    assert sum(p.volume for p in pieces) == pytest.approx(fig.volume + change, rel=1e-9), "less the joints' gaps"
    assert change < 0
    assert [h["operation"] for h in svc.history if h.get("state_id")].count("make_cuts") == 1
    assert len(np.unique(svc.current.part_of)) == 4
    svc.undo()
    assert svc.current is before and np.array_equal(svc.current.mesh.vertices, fig.vertices)
    assert np.array_equal(svc.current.mesh.faces, fig.faces)


def test_a_cut_made_alone_is_the_cut_the_cut_card_makes(svc):
    """The same plane and the same pins as cut_plane: the new way of making them is checked against the old."""
    fig = _figure("T")
    load(svc, fig)
    for kind in ("none", "pin", "dowel", "snap", "ball"):
        svc.make_cuts([dict(SHOULDER, joint={"mode": "auto", "kind": kind})])
        mine = sorted(round(p.volume, 6) for p in parts_of(svc))
        svc.undo()
        low = fig.vertices[:, 0].min()
        svc.cut_plane([1, 0, 0], 28 - low, "both", None, {"kind": kind}, None, [28, 0, 140])
        theirs = sorted(round(p.volume, 6) for p in parts_of(svc))
        svc.undo()
        np.testing.assert_allclose(mine, theirs, rtol=1e-6, err_msg=kind)


def test_faces_away_from_the_cuts_are_kept_exactly(svc):
    fig = _figure("T")
    load(svc, fig)
    made = svc._assembled(svc.current, planned(svc, [NECK, WAIST, WRIST]), 5.0, apart=False)
    kept = made["source"] >= 0
    was = fig.vertices[fig.faces[made["source"][kept]]]
    now = made["vertices"][made["faces"][kept]]
    same = np.all(was == now, axis=(1, 2))
    assert same.sum() > 0.9 * len(fig.faces)
    # Those that differ are the pieces of faces a plane crosses: none is anywhere else.
    sides = [np.sign((was[~same] - c["at"]) @ np.array(c["normal"])) for c in (NECK, WAIST, WRIST)]
    assert np.all([np.ptp(s, axis=1) == 2 for s in sides], axis=0).sum() == 0
    assert np.any([np.ptp(s, axis=1) > 0 for s in sides], axis=0).all()


@pytest.mark.parametrize("unit, scale", [("mm", 1.0), ("cm", 10.0), ("in", 25.4)])
def test_every_unit_makes_the_same_millimetres(svc, unit, scale):
    post = cylinder()
    post.apply_scale(1 / scale)
    load(svc, post)
    one = cut("Middle", [0, 0, 1], [0, 0, 0], "tab")
    shown = svc.preview_cuts([one], unit)["cuts"][0]
    assert shown["area_mm2"] == pytest.approx(np.pi * 100, rel=1e-2) and shown["thickness_mm"] == pytest.approx(20, abs=0.1)
    tab = shown["joints"][0]
    assert (tab["width_mm"], tab["thick_mm"], tab["depth_mm"]) == (10, 6, 9)
    res = svc.make_cuts([one], gap_mm=5, scale_unit=unit)
    assert res["made"]["cuts"][0]["gap_mm"] == 11, "the tab's 9 mm and 2 to spare"
    upper = max(parts_of(svc), key=lambda p: p.bounds[0][2])
    assert upper.bounds[0][2] * scale == pytest.approx(11)


def test_a_cut_taken_from_an_earlier_cuts_part_leaves_the_others_alone(svc):
    fig = _figure("T")
    load(svc, fig).make_cuts([SHOULDER])
    first = svc.current.part_of.copy()
    gap = 6.5
    wrist = dict(WRIST, at=[60 + gap, 0, 140])
    res = svc.make_cuts([wrist])
    assert res["made"]["parts"] == 3 and len(parts_of(svc)) == 3
    assert sorted(np.unique(svc.current.part_of)) == [0, 1, 2] and sorted(np.unique(first)) == [0, 1]


# ------------------------------------------------------------------ joints that fit
def seated(svc, cuts):
    """The parts where they were drawn, not yet moved apart."""
    st = svc.current
    made = svc._assembled(st, planned(svc, cuts), 5.0, apart=False)
    return [trimesh.Trimesh(v, f, process=False) for v, f in D.pieces(made)]


@pytest.mark.parametrize("angle", [0, 90, 37])
@pytest.mark.parametrize("ridge", [True, False])
@pytest.mark.parametrize("flip", [True, False])
def test_the_parts_go_together_one_way_round(svc, angle, ridge, flip):
    load(svc, cylinder())
    tab = joint("tab", angle_deg=angle, width_mm=10, thick_mm=6, depth_mm=9, ridge=ridge, flip=flip)
    cuts = [cut("Middle", [0, 0, 1], [0, 0, 0], items=[tab])]
    assert svc.preview_cuts(cuts)["cuts"][0]["problems"] == []
    low, up = sorted(seated(svc, cuts), key=lambda p: p.centroid[2])
    assert (low.bounds[1][2] > 8) == (not flip) and (up.bounds[0][2] < -8) == flip, "the peg is on the part asked for"
    assert overlap(solid(low), solid(up)) == pytest.approx(0, abs=1e-9)
    round_ = up.copy()
    round_.apply_transform(trimesh.transformations.rotation_matrix(np.pi, [0, 0, 1]))
    assert overlap(solid(low), solid(round_)) > 5
    # Pulled straight apart: the ridge has to pass the slot's walls, and without it nothing touches.
    pulled = max(overlap(solid(low), solid(up, (0, 0, z))) for z in np.linspace(0.5, 9, 18))
    assert (pulled > 0.5) if ridge else (pulled == pytest.approx(0, abs=1e-9))


def test_hand_placed_joints_of_every_kind_in_one_cut(svc):
    slab = trimesh.creation.box([80, 50, 60])
    load(svc, slab)
    items = [joint("tab", -15, 0, width_mm=12, thick_mm=6, depth_mm=10, angle_deg=20),
             joint("pin", 15, 25, diameter_mm=5, depth_mm=8, flip=True),
             joint("snap", 15, -25, diameter_mm=6, depth_mm=9),
             joint("dowel", 5, 10, diameter_mm=4, depth_mm=7)]
    cuts = [cut("Middle", [0, 0, 1], [0, 0, 0], items=items)]
    shown = svc.preview_cuts(cuts)["cuts"][0]
    assert shown["ok"] and [p for p in shown["problems"] if p["level"] == "stop"] == []
    assert [(j["kind"], j["u"], j["v"], j["flip"]) for j in shown["joints"]] == \
        [(i["kind"], i["u"], i["v"], i.get("flip", False)) for i in items]
    low, up = sorted(seated(svc, cuts), key=lambda p: p.centroid[2])
    assert overlap(solid(low), solid(up)) == pytest.approx(0, abs=1e-6)
    assert low.bounds[1][2] == pytest.approx(10) and up.bounds[0][2] == pytest.approx(-8), "a peg each way"
    change = expected_change(svc, cuts)
    res = svc.make_cuts(cuts)
    assert res["made"]["cuts"][0]["joint"] == "mixed" and res["made"]["dowels"] == 1 and res["made"]["parts"] == 2
    pieces = parts_of(svc)
    assert len(pieces) == 3, "two parts and the dowel beside them"
    rod = min(pieces, key=lambda p: p.volume)
    assert np.ptp(rod.bounds, axis=0)[2] == pytest.approx(14) and rod.bounds[0][0] > slab.bounds[1][0] + 9
    assert sum(p.volume for p in pieces if p is not rod) == pytest.approx(slab.volume + change, rel=1e-9)


@pytest.mark.parametrize("flip", [True, False])
def test_a_ball_can_stand_on_either_part(svc, flip):
    load(svc, cylinder(r=12))
    cuts = [cut("Neck", [0, 0, 1], [0, 0, 0], items=[joint("ball", diameter_mm=8, flip=flip)])]
    shown = svc.preview_cuts(cuts)["cuts"][0]
    ball = shown["joints"][0]
    assert ball["ok"] and ball["depth_mm"] > 0 and any("tilt about" in p["message"] for p in shown["problems"])
    high = np.reshape(ball["shape"]["vertices"], (-1, 3))[:, 2]
    assert (high.max() < 1e-6) if flip else (high.min() > -1e-6)
    svc.make_cuts(cuts)
    low, up = sorted(parts_of(svc), key=lambda p: p.bounds[0][2])
    assert overlap(solid(low), solid(up)) == 0


@pytest.mark.parametrize("diameter", [4, 6, 10])
@pytest.mark.parametrize("flip", [True, False])
def test_a_ball_sits_free_in_its_socket_with_the_parts_a_little_apart(svc, flip, diameter):
    """A ball joint leaves room to tilt, so its parts are not face to face: it is checked where it sits."""
    load(svc, cylinder(r=12))
    cuts = [cut("Neck", [0, 0, 1], [0, 0, 0], items=[joint("ball", diameter_mm=diameter, flip=flip)])]
    sits = CON.ball_profiles(diameter, 0.2)[2]["gap"]
    assert sits >= CON.BALL_GAP_MM
    low, up = sorted(seated(svc, cuts), key=lambda p: p.centroid[2])
    assert overlap(solid(low), solid(up, (0, 0, sits))) == pytest.approx(0, abs=1e-6)
    assert overlap(solid(low), solid(up, (0, 0, sits + 1.2))) > 0, "held by the mouth, which is narrower than the ball"


def test_sizes_left_empty_are_worked_out_for_the_place_they_are_in(svc):
    load(svc, trimesh.creation.box([80, 50, 60]))
    items = [joint("tab", 0, -20), joint("pin", 0, 15), joint("pin", 10, 37, id="edge")]
    tab, pin, edge = svc.preview_cuts([cut("Middle", [0, 0, 1], [0, 0, 0], items=items)])["cuts"][0]["joints"]
    assert tab["ok"] and pin["ok"] and edge["ok"]
    assert tab["width_mm"] > tab["thick_mm"] >= 2 and pin["diameter_mm"] > edge["diameter_mm"] >= 2
    assert all(j["clearance_mm"] == 0.2 and j["depth_mm"] > 0 for j in (tab, pin, edge))


def test_a_remembered_clearance_is_used_and_a_typed_one_wins(svc, monkeypatch):
    load(svc, cylinder())
    asked = []
    monkeypatch.setattr(my_printers, "joint_clearance", lambda printer, kind: asked.append(kind) or
                        (0.35 if kind == "tab" else None), raising=False)
    shown = svc.preview_cuts([cut("Middle", [0, 0, 1], [0, 0, 0], "tab")])["cuts"][0]["joints"][0]
    assert shown["clearance_mm"] == 0.35 and "tab" in asked
    typed = svc.preview_cuts([cut("Middle", [0, 0, 1], [0, 0, 0], items=[joint("tab", clearance_mm=0.1)])])
    assert typed["cuts"][0]["joints"][0]["clearance_mm"] == 0.1
    pin = svc.preview_cuts([cut("Middle", [0, 0, 1], [0, 0, 0], items=[joint("pin")])])["cuts"][0]["joints"][0]
    assert pin["clearance_mm"] == 0.2, "none remembered: the usual one"


@pytest.fixture
def two_printers(svc):
    """The same filament printer twice, as two of My printers, each with its own tested clearances; and a resin one."""
    from engine import printers as P

    machines = P.catalogue()["machines"]
    fdm = next(m["id"] for m in machines if m["technology"] == "fdm" and m["nozzle_mm"] == 0.4)
    resin = next(m["id"] for m in machines if m["technology"] == "resin")
    ids = []
    for name, tab, hold in (("Tight", 0.1, 0.1), ("Loose", 0.35, 0.3)):
        mine = "my|" + my_printers.save({"printer_id": fdm, "nickname": name})["printer"]["id"]
        my_printers.remember_clearance(mine, "tab", tab)
        my_printers.remember_clearance(mine, "posable_hold", hold)
        ids.append(mine)
    return ids[0], ids[1], resin


def test_the_printer_given_decides_the_clearances_whatever_the_model_was_last_used_with(svc, two_printers):
    """A printer just picked in the list: what its fit strip settled is in the preview, the motion and the parts."""
    tight, loose, resin = two_printers
    load(svc, cylinder())
    tab, ball = cut("Tab", [0, 0, 1], [0, 0, -20], "tab"), posable(cut("Ball", [0, 0, 1], [0, 0, 12]))
    cuts, seen = [tab, ball], {}
    for panel in ("", tight, loose, resin):
        svc._panel_printer = panel
        for printer, wanted in ((tight, [0.1, 0.1]), (loose, [0.35, 0.3])):
            shown = svc.preview_cuts(cuts, printer_id=printer)
            assert [c["joints"][0]["clearance_mm"] for c in shown["cuts"]] == wanted
            res = svc.make_cuts(cuts, printer_id=printer)
            assert res["made"]["parts"] == 3
            got = svc.current.mesh.vertices.copy(), [c["tilt"] for c in res["made"]["cuts"] if "tilt" in c]
            svc.undo()
            motion = svc.check_motion(cuts, "ball", printer_id=printer)
            assert got[1] == [{k: motion["tilt"][k] for k in ("smallest_deg", "largest_deg")}]
            first = seen.setdefault(printer, (got[0], motion))
            assert np.array_equal(first[0], got[0]) and first[1]["tilt"] == motion["tilt"] \
                and first[1]["gap_mm"] == motion["gap_mm"]
            assert svc._panel_printer == panel, "asking with a printer is not choosing it"
    assert not np.array_equal(seen[tight][0], seen[loose][0])
    # Empty is the printer last used with this model, as it was before there was anything to give.
    svc._panel_printer = loose
    assert svc.preview_cuts(cuts) == svc.preview_cuts(cuts, printer_id=loose) != svc.preview_cuts(cuts, printer_id=tight)
    svc.make_cuts(cuts)
    assert np.array_equal(svc.current.mesh.vertices, seen[loose][0])


def test_the_clearance_of_the_printer_given_is_the_gap_in_the_parts(svc, two_printers, monkeypatch):
    """Measured on the finished solids, not read back from the plan."""
    load(svc, torso())
    plan = svc._planned
    for printer, wanted in zip(two_printers, (0.1, 0.3)):
        monkeypatch.setattr(svc, "_planned", lambda st, cuts, unit, _id="", p=printer: plan(st, cuts, unit, p))
        low, up = seated(svc, [by_hand(dict(TOP, at=[0, 0, 34]))])
        assert solid(low).min_gap(solid(up), 2.0) == pytest.approx(wanted, abs=0.004)


def test_letters_are_sized_for_the_printer_given_too(svc, two_printers):
    """Resin prints smaller letters than filament: the size allowed goes with the printer given."""
    from engine import labels as LB

    tight, _, resin = two_printers
    load(svc, _figure("T"))
    small = {"height_mm": (LB.MIN_HEIGHT_MM["resin"] + LB.MIN_HEIGHT_MM["fdm"]) / 2}
    svc._panel_printer = resin
    before = svc.current
    with pytest.raises(Exception, match="or leave the size on Auto"):
        svc.make_cuts([WAIST], labels=small, printer_id=tight)
    assert svc.current is before
    svc._panel_printer = tight
    assert svc.make_cuts([WAIST], labels=small, printer_id=resin)["made"]["cuts"][0]["labels"]


def test_the_kind_of_the_printer_given_is_used(svc, two_printers):
    tight, _, resin = two_printers
    load(svc, cylinder())
    one = [cut("Pin", [0, 0, 1], [0, 0, 0], "pin")]
    svc._panel_printer = tight
    shown = [svc.preview_cuts(one, printer_id=p)["cuts"][0]["joints"][0]["clearance_mm"] for p in (tight, resin)]
    assert shown == [CON.CLEARANCE_MM["fdm"], CON.CLEARANCE_MM["resin"]] and shown[0] != shown[1]
    saved = [svc.cuts_savings(one, printer_id=p) for p in (tight, resin)]
    svc._panel_printer = resin
    assert svc.cuts_savings(one) == saved[1] and svc.cuts_savings(one, printer_id=tight) == saved[0]


@pytest.mark.parametrize("printer, words", [("nobody|nothing", "not in Meshwright's list"), ("my|gone", None)])
def test_a_printer_that_is_not_known_is_refused_as_everywhere_else(svc, printer, words):
    load(svc, cylinder())
    one = [posable(cut("Elbow", [0, 0, 1], [0, 0, 0]))]
    with pytest.raises(Exception) as elsewhere:          # noqa: B017 - whatever it is, it is to be the same
        svc.orient_options(printer_id=printer)
    before, said = svc.current, list(svc.said)
    for call in (svc.preview_cuts, svc.cuts_savings, svc.make_cuts, lambda c, **k: svc.check_motion(c, "elbow", **k)):
        with pytest.raises(Exception, match=words) as why:          # noqa: B017
            call(one, printer_id=printer)
        assert str(why.value) == str(elsewhere.value)
    assert svc.current is before and svc.said == said


def test_a_thin_limb_takes_a_small_tab_and_a_thinner_one_is_refused(svc):
    load(svc, cylinder(r=5))
    cuts = [cut("Wrist", [0, 0, 1], [0, 0, 0], "tab")]
    shown = svc.preview_cuts(cuts)["cuts"][0]
    assert shown["ok"] and shown["joints"][0]["thick_mm"] < 3
    assert any(p["level"] == "note" and "under 3 mm thick" in p["message"] for p in shown["problems"])
    svc.make_cuts(cuts)
    assert len(parts_of(svc)) == 2
    svc.clear()
    load(svc, cylinder(r=3))
    assert codes(svc, cuts) == ["tab_narrow"]


def test_a_face_with_a_hole_in_it(svc):
    """A bored post: the joint goes in the ring of material, never over the bore."""
    post = from_manifold(M.Manifold.cylinder(60, 20, 20, 96) - M.Manifold.cylinder(80, 6, 6, 64).translate((0, 0, -10)))
    load(svc, post)
    cuts = [cut("Middle", [0, 0, 1], [20, 0, 30], "tab")]
    shown = svc.preview_cuts(cuts)["cuts"][0]
    assert shown["ok"] and len(shown["outline"]) == 2
    assert shown["area_mm2"] == pytest.approx(np.pi * (400 - 36), rel=2e-3)
    corners = np.reshape(shown["joints"][0]["shape"]["vertices"], (-1, 3))
    reach = np.hypot(corners[:, 0], corners[:, 1])
    assert reach.min() > 6 + 1.2 and reach.max() < 20 - 1.2
    svc.make_cuts(cuts)
    pieces = parts_of(svc)
    assert len(pieces) == 2
    over_the_bore = cut("Middle", [0, 0, 1], [0, 0, 30], items=[joint("pin", 0, 0, diameter_mm=5)])
    svc.undo()
    assert "not on the cut face" in problems(svc, [over_the_bore])[0]["message"]


def test_a_tab_is_not_put_over_a_small_bore(svc):
    """A 2 mm bore wholly under the tab touches none of its sides: it must be seen all the same."""
    load(svc, from_manifold(M.Manifold.cube((60, 40, 40)).translate((-30, -20, -20))
                            - M.Manifold.cylinder(60, 1, 1, 24).translate((3, 2, -30))))
    tab = joint("tab", width_mm=16, thick_mm=12, depth_mm=10)
    assert codes(svc, [cut("Middle", items=[tab], **MIDDLE)]) == ["pin_edge"]
    auto = svc.preview_cuts([cut("Middle", kind="tab", **MIDDLE)])["cuts"][0]
    assert auto["ok"], auto["problems"]


# ------------------------------------------------------------------ what is wrong, said first
def problems(svc, cuts, unit="mm"):
    return [p for c in svc.preview_cuts(cuts, unit)["cuts"] for p in c["problems"] if p["level"] == "stop"]


def codes(svc, cuts):
    return sorted({p["code"] for p in problems(svc, cuts)})


MIDDLE = dict(normal=[0, 0, 1], at=[0, 0, 0])


@pytest.mark.parametrize("items, code, words", [
    ([joint("pin", 9, 0, diameter_mm=4)], "pin_edge", "This pin is too close to the edge. Move it in, or make it narrower."),
    ([joint("pin", 14, 0, diameter_mm=4)], "pin_edge", "not on the cut face"),
    ([joint("tab", 5, 0, width_mm=8, thick_mm=5, depth_mm=6)], "pin_edge", "This tab is too close to the edge"),
    ([joint("pin", diameter_mm=5, depth_mm=29)], "pin_deep", "There is not enough material behind this pin. Make it shorter"),
    ([joint("tab", width_mm=8, thick_mm=5, depth_mm=30)], "pin_deep", "up to 28.4 mm fits"),
    ([joint("pin", -2, 0, diameter_mm=4), joint("pin", 2, 0, diameter_mm=4)], "joint_overlap", "Move them apart"),
    ([joint("tab", width_mm=2, thick_mm=5, depth_mm=6)], "joint_size", "from 4 to 60 mm wide"),
    ([joint("tab", width_mm=8, thick_mm=5, depth_mm=1)], "joint_size", "from 3 to 40 mm deep"),
    ([joint("pin", diameter_mm=25)], "joint_size", "from 2 to 20 mm across"),
    ([joint("pin", diameter_mm=5, depth_mm=1)], "joint_size", "Choose a depth from 2.5"),
    ([joint("pin", clearance_mm=3)], "joint_size", "clearance from 0 to 1 mm"),
    ([joint("ball", -4, 0, diameter_mm=4), joint("pin", 4, 0, diameter_mm=3)], "ball_alone", "only joint on its cut"),
])
def test_each_problem_with_a_joint_has_its_code_and_says_what_to_do(svc, items, code, words):
    load(svc, cylinder())
    cuts = [cut("Elbow", items=items, **MIDDLE)]
    found = [p for p in problems(svc, cuts) if p["code"] == code]
    assert found and words in found[0]["message"], problems(svc, cuts)
    assert found[0]["joint_id"] in {i["id"] for i in items}
    before, said = svc.current, list(svc.said)
    shown = svc.preview_cuts(cuts)["cuts"][0]
    assert not shown["ok"] and any(not j["ok"] for j in shown["joints"])
    with pytest.raises(DrawCutError, match=r"^Elbow: .* Nothing was changed\.$"):
        svc.make_cuts(cuts)
    assert svc.current is before and svc.said == said


def test_a_ball_needs_a_cut_through_one_limb(svc):
    load(svc, cylinder())
    for c in (cut("Neck", kind="ball", scope="all", **MIDDLE),
              cut("Neck", items=[joint("ball", diameter_mm=6)], scope="all", **MIDDLE)):
        assert codes(svc, [c]) == ["ball_alone"]


def test_a_hand_placed_tab_where_no_tab_fits_at_all_says_the_cut_is_too_narrow(svc):
    load(svc, cylinder(r=3.2))
    cuts = [cut("Finger", items=[joint("tab")], **MIDDLE)]
    assert codes(svc, cuts) == ["tab_narrow"]


def test_a_plane_past_the_model_misses(svc):
    load(svc, cylinder())
    shown = svc.preview_cuts([cut("Top", [0, 0, 1], [0, 0, 50], "tab"), cut("Elbow", kind="tab", **MIDDLE)])
    miss, good = shown["cuts"]
    assert [p["code"] for p in miss["problems"]] == ["misses"] and not miss["ok"]
    assert miss["outline"] == [] and miss["joints"] == [] and miss["frame"]["n"] == [0, 0, 1]
    assert good["ok"] and shown["parts"] == 2, "the other is previewed, and counted"


def test_an_open_model_is_refused_where_it_is_open_and_not_elsewhere(svc):
    post = cylinder().subdivide().subdivide()
    middle = post.triangles_center
    hole = (np.abs(middle[:, 2] - 10) < 4) & (middle[:, 0] > 8)
    post.update_faces(~hole)
    load(svc, post)
    at_hole = cut("Elbow", [0, 0, 1], [0, 0, 10], "tab")
    (found,) = problems(svc, [at_hole])
    assert found["code"] == "open" and "Run Repair first" in found["message"]
    with pytest.raises(DrawCutError, match="Elbow: The model is open where the cut goes"):
        svc.make_cuts([at_hole])
    below = cut("Elbow", [0, 0, 1], [0, 0, -15], "pin")
    assert problems(svc, [below]) == []


def arch():
    """A body with an arm joined to it at both ends: the shoulder, and the hand on the hip."""
    body = M.Manifold.cube((30, 20, 100)).translate((-30, -10, 0))
    arm = (M.Manifold.cube((40, 10, 10)).translate((-5, -5, 80)) + M.Manifold.cube((10, 10, 70)).translate((25, -5, 15))
           + M.Manifold.cube((40, 10, 10)).translate((-5, -5, 10)))
    return from_manifold(body + arm)


def test_a_part_held_elsewhere_needs_the_other_cut_too(svc):
    load(svc, arch())
    shoulder = cut("Shoulder", [1, 0, 0], [10, 0, 85])
    hip = cut("Hip", [1, 0, 0], [10, 0, 15])
    (found,) = problems(svc, [shoulder])
    assert found["code"] == "still_joined" and found["message"] == \
        "This part is still joined somewhere else. Add another cut there."
    assert svc.preview_cuts([shoulder])["parts"] == 1
    shown = svc.preview_cuts([shoulder, hip])
    assert problems(svc, [shoulder, hip]) == [] and shown["parts"] == 2
    svc.make_cuts([shoulder, dict(hip, joint={"mode": "auto", "kind": "tab"})])
    body, arm = sorted(parts_of(svc), key=lambda p: p.bounds[1][0])
    assert overlap(solid(body), solid(arm)) == 0


def test_a_part_trapped_between_two_cuts_is_refused_naming_both(svc):
    """A rung between two posts, cut at both ends: there is no way to take it out along the cuts."""
    frame = from_manifold(M.Manifold.cube((10, 10, 60)) + M.Manifold.cube((10, 10, 60)).translate((50, 0, 0))
                          + M.Manifold.cube((60, 10, 10)).translate((0, 0, 0))
                          + M.Manifold.cube((60, 10, 10)).translate((0, 0, 45)))
    load(svc, frame)
    cuts = [cut("Left", [1, 0, 0], [20, 5, 50]), cut("Right", [1, 0, 0], [40, 5, 50])]
    found = problems(svc, cuts)
    assert {p["code"] for p in found} == {"other"} and "Left and Right" in found[0]["message"]
    with pytest.raises(DrawCutError, match="no way to take it out"):
        svc.make_cuts(cuts)


def test_cuts_that_cross_inside_the_model_are_refused(svc):
    load(svc, _figure("T"))
    slanted = cut("Slant", [0.6, 0, 0.8], [0, 0, 105], scope="all")
    shown = svc.preview_cuts([WAIST, slanted, NECK])
    assert [c["ok"] for c in shown["cuts"]] == [False, False, True]
    assert "crosses Slant" in shown["cuts"][0]["problems"][0]["message"]
    assert "crosses Waist" in shown["cuts"][1]["problems"][0]["message"]
    assert shown["cuts"][0]["problems"][0]["code"] == "cuts_cross" and shown["parts"] == 2
    with pytest.raises(DrawCutError, match="Waist: This cut crosses Slant"):
        svc.make_cuts([WAIST, slanted])
    twice = svc.preview_cuts([WAIST, dict(WAIST, id="again", name="Again", at=[0, 0, 105.2])])
    assert all(c["problems"][0]["code"] == "cuts_cross" and "too close" in c["problems"][0]["message"]
               for c in twice["cuts"])


def test_planes_that_cross_only_outside_the_model_are_fine(svc):
    """The wrist's plane and the neck's meet in the air above the arm."""
    load(svc, _figure("T"))
    assert problems(svc, [WRIST, NECK, WAIST, SHOULDER]) == []


def test_a_peg_never_reaches_into_the_next_cut(svc):
    """Two cuts 8 mm apart: a joint on the first has the second's face behind it, not the rest of the post."""
    load(svc, cylinder())
    low, high = cut("Low", [0, 0, 1], [0, 0, 0], "pin"), cut("High", [0, 0, 1], [0, 0, 8], "pin")
    alone = svc.preview_cuts([low])["cuts"][0]["joints"][0]
    both = svc.preview_cuts([low, high])["cuts"][0]["joints"][0]
    assert alone["depth_mm"] > 7 and both["depth_mm"] <= 8 - 1.2 - 0.2
    svc.make_cuts([low, high])
    assert len(parts_of(svc)) == 3
    svc.undo()
    deep = cut("Low", [0, 0, 1], [0, 0, 0], items=[joint("pin", diameter_mm=5, depth_mm=7.5)])
    assert codes(svc, [deep]) == [] and codes(svc, [deep, high]) == ["pin_deep"]


def test_two_holes_that_run_into_each_other_inside_a_part_are_refused(svc):
    load(svc, cylinder())
    cuts = [cut("Low", [0, 0, 1], [0, 0, 0], items=[joint("pin", diameter_mm=5, depth_mm=9, id="a")]),
            cut("High", [0, 0, 1], [0, 0, 15], items=[joint("pin", diameter_mm=5, depth_mm=9, flip=True, id="b")])]
    found = problems(svc, cuts)
    assert [(p["code"], p["joint_id"]) for p in found] == [("joint_overlap", "a"), ("joint_overlap", "b")]
    assert "a hole of High" in found[0]["message"]
    cuts[1]["joint"]["items"][0]["flip"] = False
    assert problems(svc, cuts) == []


def test_what_is_not_a_cut_is_refused_in_words(svc):
    load(svc, cylinder())
    good = cut("Elbow", kind="tab", **MIDDLE)
    for bad, words in [({**good, "normal": [0, 0, 0]}, "needs a direction"), ({**good, "at": None}, "needs a point"),
                       ({**good, "at": [0, "x", 0]}, "three numbers"), ({**good, "scope": "half"}, "this limb only"),
                       ({**good, "joint": {"mode": "auto", "kind": "glue"}}, "choose no join, a locking tab"),
                       ({**good, "joint": {"mode": "hand", "items": [{"kind": "nail"}]}}, "each joint is a locking tab"),
                       ({**good, "joint": {"mode": "hand", "items": [joint("pin", u=float("nan"))]}}, "need to be numbers")]:
        with pytest.raises(Exception, match=words):
            svc.preview_cuts([bad])
    with pytest.raises(DrawCutError, match="same id"):
        svc.preview_cuts([good, good])
    with pytest.raises(DrawCutError, match="Draw at least one cut"):
        svc.make_cuts([])
    with pytest.raises(DrawCutError, match="at most 24 cuts"):
        svc.preview_cuts([dict(good, id=str(k)) for k in range(25)])
    assert svc.preview_cuts([]) == {"success": True, "state_id": svc.current.id, "parts": 1, "cuts": []}


# ------------------------------------------------------------------ the preview
def test_the_preview_changes_nothing_and_says_nothing(svc):
    load(svc, _figure("T"))
    st, said, history = svc.current, list(svc.said), list(svc.history)
    held = st.mesh.vertices.copy(), st.mesh.faces.copy()
    sent = [WRIST, NECK, WAIST]
    kept = copy.deepcopy(sent)
    svc.preview_cuts(sent)
    assert svc.current is st and svc.said == said and svc.history == history and sent == kept
    assert np.array_equal(st.mesh.vertices, held[0]) and np.array_equal(st.mesh.faces, held[1])


def test_the_preview_is_what_is_made(svc):
    fig = _figure("T")
    load(svc, fig)
    cuts = [WRIST, NECK, WAIST, SHOULDER]
    shown = svc.preview_cuts(cuts)
    assert shown["state_id"] == svc.current.id
    whole = [trimesh.Trimesh(v, f, process=False) for v, f in D.pieces(
        svc._assembled(svc.current, planned(svc, cuts), 5.0, apart=False))]
    corners = np.vstack([p.vertices for p in whole])
    from scipy.spatial import cKDTree
    tree = cKDTree(corners)
    for c in shown["cuts"]:
        n, o = np.array(c["frame"]["n"]), np.array(c["frame"]["origin"])
        u, v = np.array(c["frame"]["u"]), np.array(c["frame"]["v"])
        np.testing.assert_allclose(np.cross(u, v), n, atol=1e-12)
        for loop in c["outline"]:
            assert np.abs((np.array(loop) - o) @ n).max() < 1e-4, "the outline lies on the plane"
            assert tree.query(np.array(loop))[0].max() < 1e-4
        for j in c["joints"]:
            peg = trimesh.Trimesh(np.reshape(j["shape"]["vertices"], (-1, 3)), np.reshape(j["shape"]["faces"], (-1, 3)),
                                  process=False)
            assert peg.is_watertight and peg.is_winding_consistent and peg.volume > 0
            assert tree.query(peg.vertices)[0].max() < 1e-4, "every corner of the peg drawn is on a part"
            at = (peg.vertices[:5] - o) @ np.column_stack([u, v])
            assert np.abs(at.mean(axis=0) - [j["u"], j["v"]]).max() < j["thick_mm"], "where its u and v say"
    res = svc.make_cuts(cuts)
    assert res["made"]["parts"] == shown["parts"] == 5 == len(parts_of(svc))


def test_hand_placed_joints_sent_back_as_shown_are_the_same_joints(svc):
    """Auto turned into By hand: what the preview gave, sent back, gives itself."""
    load(svc, _figure("T"))
    for kind in ("tab", "pin", "snap", "dowel", "ball"):
        auto = dict(SHOULDER, joint={"mode": "auto", "kind": kind})
        first = svc.preview_cuts([auto])["cuts"][0]
        items = [{k: v for k, v in j.items() if k not in ("shape", "limits", "ok")} for j in first["joints"]]
        again = svc.preview_cuts([dict(SHOULDER, joint={"mode": "hand", "items": items})])["cuts"][0]
        assert again["ok"], again["problems"]
        for a, b in zip(first["joints"], again["joints"]):
            assert {k: v for k, v in a.items() if k not in ("shape", "limits")} == \
                pytest.approx({k: v for k, v in b.items() if k not in ("shape", "limits")})
            np.testing.assert_allclose(a["shape"]["vertices"], b["shape"]["vertices"], atol=2e-4)


def test_a_size_at_its_limit_fits_and_one_past_it_does_not(svc):
    load(svc, trimesh.creation.box([50, 30, 40]))
    def shown(**kw):
        return svc.preview_cuts([cut("Middle", items=[joint("tab", 2, 3, **{**dict(
            width_mm=10, thick_mm=6, depth_mm=8, angle_deg=105), **kw})], **MIDDLE)])["cuts"][0]
    limits = shown()["joints"][0]["limits"]
    for key, code in (("width_mm", "pin_edge"), ("thick_mm", "pin_edge"), ("depth_mm", "pin_deep")):
        assert shown(**{key: limits[key][1]})["ok"], key
        past = shown(**{key: limits[key][1] + 0.2})
        assert [p["code"] for p in past["problems"]] == [code], key


def test_dragging_a_joint_through_a_bad_place_does_not_shrink_its_limits(svc):
    """The window keeps sizes within the limits: past the edge, where nothing fits, they must still hold them."""
    load(svc, trimesh.creation.box([50, 30, 40]))
    for item in (joint("tab", 0, 60, width_mm=12, thick_mm=7, depth_mm=9), joint("pin", 0, 60, diameter_mm=6, depth_mm=9)):
        j = svc.preview_cuts([cut("Middle", items=[item], **MIDDLE)])["cuts"][0]["joints"][0]
        assert not j["ok"]
        for key, (low, high) in j["limits"].items():
            assert low <= item[key] <= high, key


def test_only_what_changed_is_worked_out_again(svc, monkeypatch):
    load(svc, _figure("T"))
    done = []
    real = D.Section.__init__
    monkeypatch.setattr(D.Section, "__init__", lambda self, *a, **k: done.append(a[2]) or real(self, *a, **k))
    cuts = copy.deepcopy([WRIST, NECK, WAIST])
    svc.preview_cuts(cuts)
    assert len(done) == 3
    cuts[0]["at"][0] += 1
    svc.preview_cuts(cuts)
    assert len(done) == 4, "one plane moved: one section"
    cuts[2]["joint"]["kind"] = "pin"
    svc.preview_cuts(cuts)
    assert len(done) == 4, "another joint: no section at all"
    svc.make_cuts(cuts)
    assert len(done) == 4 and svc._draw_cache is None, "made from what was shown, and then let go"


def test_the_kept_preview_belongs_to_the_step_on_screen(svc):
    load(svc, cylinder())
    one = cut("Elbow", kind="tab", **MIDDLE)
    assert svc.preview_cuts([one])["cuts"][0]["thickness_mm"] == pytest.approx(20, abs=0.1)
    assert svc.resident_bytes() > 0
    svc.set_size(120)
    assert svc.preview_cuts([one])["cuts"][0]["thickness_mm"] == pytest.approx(40, abs=0.1)
    svc.undo()
    assert svc.preview_cuts([one])["cuts"][0]["thickness_mm"] == pytest.approx(20, abs=0.1)


def test_the_quick_way_of_looking_behind_a_face_gives_the_whole_answer(svc):
    """Measured two ways: the lowest faces first, and every face there is (connectors.Behind)."""
    blob = trimesh.creation.icosphere(subdivisions=6, radius=20)
    blob.vertices *= 1 + 0.2 * np.sin(blob.vertices[:, :1] / 2) * np.cos(blob.vertices[:, 1:2] / 2)
    s = D.Section(D.Model(blob.vertices, blob.faces), [0.2, 0.1, 1], [0, 0, 1], "all", 1.0)
    rng = np.random.default_rng(3)
    for which in (-1, 1):
        quick = D._Behinds([s.behind(which)])
        every = s.behind(which).all
        assert len(every.faces) > 2 * D._Behind.FIRST
        for _ in range(40):
            at, r, w, a = rng.uniform(-9, 9, 2), rng.uniform(1, 9), rng.uniform(1, 8), rng.uniform(0, 3)
            assert quick.within(at, r) == every.within(at, r)
            assert quick.within_box(at, r, w, a) == every.within_box(at, r, w, a)


def test_the_sides_found_for_all_cuts_at_once_are_those_found_for_one(svc):
    """Which faces go with which part, against cut.cut's own answer for a single cut through one limb."""
    for fig, at, n in ((_figure("down"), [-28.0, 0, 100], [0, 0, -1]), (_figure("T"), [28.0, 0, 140], [1, 0, 0]),
                       (_hugging(1.5)[0], [0, 0, 310], [0, 0, 1])):
        out = CUT.cut(fig.vertices, fig.faces, at, n, keep="both", gap=5.0, near=at)
        model = D.Model(fig.vertices, fig.faces)
        sep = D.Separated(model, [D.Section(model, n, at, "limb", 1.0)])
        made = D.assemble(sep, [D.Plan()], 5.0)
        def side(source, part):
            rows = source >= 0
            return set(zip(source[rows].tolist(), part[rows].tolist()))
        assert side(made["source"], made["part"]) == side(out["source"], out["part"])


# ------------------------------------------------------------------ texture, colour and filament
def painted(svc):
    fig = _figure("T")
    c = fig.triangles_center
    uv = np.stack([(fig.vertices[fig.faces][:, :, [0, 2]] + 100) / 300], axis=0)[0].astype(np.float32)
    rgb = np.where(c[:, 2:3] > 130, [[200, 30, 30]], [[30, 30, 200]]).astype(np.uint8)
    load(svc, fig, uv=uv, rgb=rgb)
    svc.reduce_colours(2)
    return svc.current


def test_texture_colour_and_filament_are_kept_away_from_the_cuts(svc):
    st = painted(svc)
    mesh = st.mesh
    made = svc._assembled(st, planned(svc, [WRIST, NECK, WAIST]), 5.0, apart=False)
    kept = made["source"] >= 0
    source = made["source"][kept]
    same = np.all(mesh.vertices[mesh.faces[source]] == made["vertices"][made["faces"][kept]], axis=(1, 2))
    assert np.array_equal(made["corner_uv"][kept][same], st.uv[source][same])
    assert np.array_equal(made["face_values"]["rgb"][kept], st.rgb[source])
    assert np.array_equal(made["face_values"]["paint"][kept][:, 0], st.paint["slots"][source])
    # This texture is laid out by position, so even a piece of a cut face can be checked against its place.
    place = (made["vertices"][made["faces"][kept]][:, :, [0, 2]] + 100) / 300
    np.testing.assert_allclose(made["corner_uv"][kept], place, atol=1e-6)


def test_the_cut_faces_and_their_joints_take_the_colour_round_them(svc):
    st = painted(svc)
    load_slots = {tuple(np.unique(st.paint["slots"][st.mesh.triangles_center[:, 2] > 135])): "top"}
    svc.make_cuts([dict(WRIST, joint={"mode": "auto", "kind": "dowel"}), WAIST])
    now = svc.current
    assert now.uv is not None and len(now.uv) == len(now.rgb) == len(now.paint["slots"]) == len(now.mesh.faces)
    # The wrist is all red, so its cut face, its holes and its dowels are too; the waist is blue.
    hand = now.mesh.triangles_center[:, 0] > 60
    assert (now.rgb[hand] == [200, 30, 30]).all()
    assert (tuple(np.unique(now.paint["slots"][hand])) in load_slots)
    legs = now.mesh.triangles_center[:, 2] < 106
    assert (now.rgb[legs & (now.mesh.triangles_center[:, 0] < 50)] == [30, 30, 200]).all()


def test_one_undo_gives_everything_back_exactly(svc):
    st = painted(svc)
    held = [st.mesh.vertices.copy(), st.mesh.faces.copy(), st.uv.copy(), st.rgb.copy(), st.paint["slots"].copy()]
    svc.make_cuts([WRIST, NECK, WAIST])
    svc.undo()
    now = svc.current
    assert now.id == st.id
    for a, b in zip(held, [now.mesh.vertices, now.mesh.faces, now.uv, now.rgb, now.paint["slots"]]):
        assert np.array_equal(a, b)
    svc.redo()
    assert len(parts_of(svc)) == 4


# ------------------------------------------------------------------ shapes that go wrong
def test_pieces_no_cut_touches_go_with_the_part_they_are_on(svc):
    """Buttons on the hand and on the body, each a shell of its own: each stays on its part."""
    fig = _figure("T")
    hand = trimesh.creation.icosphere(subdivisions=2, radius=2).apply_translation([75, 0, 146.5])
    chest = trimesh.creation.icosphere(subdivisions=2, radius=2).apply_translation([0, -13.5, 120])
    load(svc, trimesh.util.concatenate([fig, hand, chest]))
    res = svc.make_cuts([WRIST, SHOULDER])
    gaps = {c["name"]: c["gap_mm"] for c in res["made"]["cuts"]}
    balls = sorted((p for p in parts_of(svc) if len(p.faces) == len(hand.faces)), key=lambda p: p.centroid[0])
    np.testing.assert_allclose(balls[0].centroid, chest.centroid, atol=1e-9)
    np.testing.assert_allclose(balls[1].centroid, hand.centroid + [gaps["Wrist"] + gaps["Shoulder"], 0, 0], atol=1e-9)
    assert res["made"]["parts"] == 3 == svc.parts_overview()["count"]


def test_a_hollow_limb_is_cut_with_its_inner_wall(svc):
    tube = from_manifold(M.Manifold.cylinder(60, 12, 12, 64) - M.Manifold.cylinder(50, 7, 7, 64).translate((0, 0, 5)))
    load(svc, tube)
    res = svc.make_cuts([cut("Elbow", [0, 0, 1], [12, 0, 30])])
    pieces = parts_of(svc)
    assert res["made"]["parts"] == 2 == len(pieces)
    assert sum(p.volume for p in pieces) == pytest.approx(tube.volume, rel=1e-9)


def test_a_coarse_post_cut_three_times_through_the_same_faces(svc):
    """Each side of the box is two triangles, and all three planes cross both."""
    box = trimesh.creation.box([30, 24, 100])
    load(svc, box)
    cuts = [cut(name, [0, 0.1, 1], [0, 0, z], "tab") for name, z in (("A", -25), ("B", 0), ("C", 25))]
    change = expected_change(svc, cuts)
    svc.make_cuts(cuts)
    pieces = parts_of(svc)
    assert len(pieces) == 4 and sum(p.volume for p in pieces) == pytest.approx(box.volume + change, rel=1e-9)


def test_a_cut_through_corners_of_the_model(svc):
    """A plane exactly on a ring of corners makes no slivers, and the parts still close."""
    ball = trimesh.creation.icosphere(subdivisions=4, radius=25)
    load(svc, ball)
    svc.make_cuts([cut("Middle", [0, 0, 1], [0, 0, 0], "tab", scope="all")])
    pieces = parts_of(svc)
    assert len(pieces) == 2
    assert pieces[0].volume + pieces[1].volume < ball.volume


def test_the_whole_model_cut_through_every_limb_gives_each_its_tab(svc):
    """Arms hanging beside the body: a level plane crosses three places, and frees three parts below or above."""
    fig = _figure("down")
    load(svc, fig)
    everywhere = cut("Waist", [0, 0, 1], [0, 0, 100], "tab", scope="all")
    shown = svc.preview_cuts([everywhere])
    assert shown["parts"] == 4 and len(shown["cuts"][0]["joints"]) == 3
    res = svc.make_cuts([everywhere])
    pieces = parts_of(svc)
    assert len(pieces) == 4 == res["made"]["parts"]
    one = svc.undo() and svc.preview_cuts([dict(everywhere, scope="limb", at=[-28, 0, 100])])
    assert one["parts"] == 2 and one["cuts"][0]["thickness_mm"] < 13, "the arm only"


def test_parts_that_would_run_into_each_other_are_set_further_apart(svc):
    """A bent arm: its hand, cut free towards the body, is in the way at 5 mm."""
    load(svc, from_manifold(M.Manifold.cube((30, 20, 100)).translate((-30, -10, 0))
                            + M.Manifold.cube((30, 10, 10)).translate((-5, -5, 80))
                            + M.Manifold.cube((10, 10, 50)).translate((15, -5, 40))))
    res = svc.make_cuts([cut("Elbow", [0, 0, -1], [20, 0, 70]), cut("Shoulder", [1, 0, 0], [7, 0, 85])])
    pieces = parts_of(svc)
    assert len(pieces) == 3 and res["made"]["notes"] == []
    for i in range(3):
        for k in range(i + 1, 3):
            assert overlap(solid(pieces[i]), solid(pieces[k])) == 0


def test_arms_close_to_the_body_come_off_clear_of_it(svc):
    fig, _ = _hugging(1.0, k=2.0)
    load(svc, fig)
    found = svc.figure_cuts()["cuts"]
    cuts = [cut(c["name"], c["normal"], c["at"], "pin") for c in found]
    change = expected_change(svc, cuts)
    res = svc.make_cuts(cuts)
    pieces = parts_of(svc)
    assert len(pieces) == 6 == res["made"]["parts"] and res["made"]["notes"] == []
    assert sum(p.volume for p in pieces) == pytest.approx(fig.volume + change, rel=1e-6)


def test_every_joint_at_every_turn_of_the_plane_leaves_closed_parts(svc):
    """Planes at odd angles through an uneven shape, with each kind of joint."""
    blob = trimesh.creation.icosphere(subdivisions=4, radius=20)
    blob.vertices *= 1 + 0.12 * np.sin(blob.vertices[:, :1] / 4) * np.cos(blob.vertices[:, 1:2] / 5)
    load(svc, blob)
    rng = np.random.default_rng(7)
    for k in range(15):
        n = rng.normal(size=3)
        one = cut("Any", n / np.linalg.norm(n), rng.uniform(-4, 4, 3), ("tab", "pin", "snap", "dowel", "ball")[k % 5])
        change = expected_change(svc, [one])
        res = svc.make_cuts([one])
        pieces = parts_of(svc)
        assert len(pieces) == 2 + res["made"]["dowels"], one
        rods = sorted(p.volume for p in pieces)[: res["made"]["dowels"]]
        assert sum(p.volume for p in pieces) - sum(rods) == pytest.approx(blob.volume + change, rel=1e-9)
        svc.undo()


# ------------------------------------------------------------------ the posable ball
def posable(c, **kw):
    return dict(c, joint={"mode": "auto", "kind": "posable", "fit": "hold", **kw})


def by_hand(c, **kw):
    return dict(c, joint={"mode": "hand", "items": [joint("posable", id="p", **kw)]})


def torso(limb=8.0):
    """A wide body with a limb standing on it; the limb's foot is the plane z = 30."""
    return from_manifold(M.Manifold.cube((80, 50, 60), True) + M.Manifold.cylinder(60, limb, limb, 64).translate((0, 0, 20)))


TOP = cut("Shoulder", [0, 0, 1], [0, 0, 30])


def finished(svc, cuts, k):
    """The two finished parts of cut `k` (as listed), in place, with what joint_ball measures them by."""
    plan = planned(svc, cuts)
    made = svc._assembled(svc.current, plan, 5.0, apart=False)
    at = plan["order"].index(k)
    from engine import posable as POSE
    lower, upper, _ = POSE.moving(made, at)
    return lower, upper, made["posable"][at]


def leaned(lower, upper, ball, towards, by, turn=0.0):
    """The overlap of the two parts with the upper one turned, then leaned over the ball's middle, as solids."""
    j, f = ball["joint"], ball["frame"]
    turn_to = np.stack([f["u"], f["v"], f["n"]])
    middle = [j["u"], j["v"], (-1 if j["flip"] else 1) * j["height_mm"]]
    one, two = (solid(trimesh.Trimesh((p["vertices"] - f["origin"]) @ turn_to.T - middle, p["faces"], process=False))
                for p in (lower, upper))
    two = two.rotate((0, 0, turn - towards)).rotate((0, by, 0)).rotate((0, 0, towards))
    return overlap(one, two)


def test_a_posable_neck_shoulder_and_wrist_in_one_call_in_any_order(svc):
    import itertools

    fig = _figure("T")
    load(svc, fig)
    cuts = [posable(NECK), posable(SHOULDER), posable(WRIST, fit="free")]
    shown = svc.preview_cuts(cuts)
    assert shown["parts"] == 4 and all(c["ok"] for c in shown["cuts"])
    first = None
    for order in itertools.permutations(cuts):
        res = svc.make_cuts(list(order))
        now = svc.current.mesh.vertices.copy(), svc.current.mesh.faces.copy(), svc.current.part_of.copy()
        first = first or now
        assert all(np.array_equal(a, b) for a, b in zip(first, now))
        assert res["made"]["parts"] == 4 and res["made"]["notes"] == []
        pieces = parts_of(svc)
        assert len(pieces) == 4 == svc.parts_overview()["count"]
        assert max(overlap(solid(a), solid(b)) for a, b in itertools.combinations(pieces, 2)) == 0, "set apart clear"
        svc.undo()
    assert np.array_equal(svc.current.mesh.vertices, fig.vertices)
    for a, b in itertools.combinations(seated(svc, cuts), 2):
        assert overlap(solid(a), solid(b)) == pytest.approx(0, abs=1e-6)


def test_the_parts_come_apart_past_the_ball(svc):
    """The ball's top has to clear the limb's rounded end, which hangs into the hollow: not just its own height."""
    load(svc, cylinder())
    one = posable(cut("Elbow", **MIDDLE))
    res = svc.make_cuts([one], gap_mm=1)
    low, up = sorted(parts_of(svc), key=lambda p: p.centroid[2])
    assert up.bounds[0][2] - low.bounds[1][2] == pytest.approx(D.PEG_SPARE_MM, abs=0.02)
    ball_top = low.bounds[1][2]
    assert res["made"]["cuts"][0]["gap_mm"] > ball_top + D.PEG_SPARE_MM, "more than a pin that tall would need"


@pytest.mark.parametrize("sign", [1, -1], ids=["limb above", "limb below"])
def test_on_a_wide_torso_the_ball_goes_on_the_torso_whichever_way_the_cut_faces(svc, sign):
    load(svc, torso())
    limb = dict(TOP, normal=[0, 0, sign], at=[0, 0, 31])
    auto = posable(limb)
    assert svc.preview_cuts([auto])["cuts"][0]["joints"][0]["flip"] is (sign < 0)
    tilt = {flip: svc.check_motion([by_hand(limb, flip=flip)], "shoulder")["tilt"]["smallest_deg"]
            for flip in (None, False, True)}
    assert tilt[None] == tilt[sign < 0] >= 40 and tilt[sign > 0] < 20, "the side that tilts further"


@pytest.mark.parametrize("fit, usual", [("hold", 0.15), ("free", 0.35)])
def test_each_fit_has_its_own_clearance_and_its_own_memory(svc, monkeypatch, fit, usual):
    load(svc, torso())
    def shown(**kw):
        return svc.preview_cuts([by_hand(dict(TOP, at=[0, 0, 34]), fit=fit, **kw)])["cuts"][0]["joints"][0]
    assert shown()["clearance_mm"] == usual and shown()["fit"] == fit
    assert shown(clearance_mm=0.22)["clearance_mm"] == 0.22
    monkeypatch.setattr(my_printers, "joint_clearance", lambda printer, kind: 0.27 if kind == f"posable_{fit}" else None)
    assert shown()["clearance_mm"] == 0.27 and shown(clearance_mm=0.22)["clearance_mm"] == 0.22
    # And in the parts: the ball in its socket, nowhere nearer than that.
    made = seated(svc, [by_hand(dict(TOP, at=[0, 0, 34]), fit=fit)])
    assert solid(made[0]).min_gap(solid(made[1]), 2.0) == pytest.approx(0.27, abs=0.004)


def test_a_posable_shoulder_beside_a_waist_with_a_tab_and_a_wrist_with_a_dowel(svc):
    """Three kinds in one call, two of them on the body the shoulder's hollow is in."""
    import itertools

    load(svc, _figure("T"))
    wrist = dict(WRIST, joint={"mode": "auto", "kind": "dowel"})
    cuts = [posable(SHOULDER), WAIST, wrist]
    res = svc.make_cuts(cuts)
    first = svc.current.mesh.vertices.copy()
    assert [c["joint"] for c in res["made"]["cuts"]] == ["posable", "tab", "dowel"] and res["made"]["dowels"] == 1
    pieces = parts_of(svc)
    assert len(pieces) == 5
    assert max(overlap(solid(a), solid(b)) for a, b in itertools.combinations(pieces, 2)) == 0
    svc.undo()
    svc.make_cuts(cuts[::-1])
    assert np.array_equal(first, svc.current.mesh.vertices)


@pytest.mark.parametrize("c, code, words", [
    (by_hand(TOP, diameter_mm=15), "posable_size", "does not fit this limb"),
    (by_hand(TOP, diameter_mm=30), "posable_size", "between 4 and 16 mm"),
    (by_hand(TOP, clearance_mm=0.9), "posable_size", "clearance from 0 to 0.6"),
    (by_hand(TOP, u=20.0), "posable_room", "outside the cut face"),
    (posable(dict(TOP, at=[0, 0, 78])), "posable_room", "not enough material"),
    (posable(dict(TOP, scope="all")), "ball_alone", "one limb only"),
    (dict(TOP, joint={"mode": "hand", "items": [joint("posable", id="p"), joint("pin", 5, 0, id="q")]}),
     "ball_alone", "only joint on its cut"),
])
def test_what_is_wrong_with_a_posable_ball_is_said_first_and_changes_nothing(svc, c, code, words):
    load(svc, torso())
    c = by_hand(dict(TOP, at=c["at"]), flip=False) if c["at"][2] == 78 else c
    found = [p for p in problems(svc, [c]) if p["code"] == code]
    assert found and words in found[0]["message"], problems(svc, [c])
    before, said = svc.current, list(svc.said)
    for call in (lambda: svc.make_cuts([c]), lambda: svc.check_motion([c], "shoulder")):
        with pytest.raises(DrawCutError, match="^Shoulder: "):
            call()
    assert svc.current is before and svc.said == said


def test_a_narrow_limb_takes_no_posable_ball(svc):
    load(svc, cylinder(r=3))
    shown = svc.preview_cuts([posable(cut("Finger", **MIDDLE))])["cuts"][0]
    assert [p["code"] for p in shown["problems"]] == ["posable_size"] and shown["joints"] == []
    with pytest.raises(DrawCutError, match="choose no join"):
        svc.preview_cuts([dict(WRIST, joint={"mode": "auto", "kind": "hinge"})])
    with pytest.raises(DrawCutError, match="Poseable, to hold a pose, or Free"):
        svc.preview_cuts([posable(WRIST, fit="tight")])


def test_what_only_the_finished_parts_show_refuses_the_whole_call(svc):
    """A thin shelf on a post: there is depth under the neck, but the hollow comes out under the shelf."""
    shelf = M.Manifold.cube((60, 60, 2.2), True).translate((0, 0, -1.1)) + M.Manifold.cylinder(40, 4, 4, 48).translate((0, 0, -41))
    load(svc, from_manifold(shelf + M.Manifold.cylinder(60, 9, 9, 64).translate((0, 0, -1))))
    ball = by_hand(cut("Stem", [0, 0, 1], [0, 0, 0.5]), flip=False)
    other = cut("Top", [0, 0, 1], [0, 0, 35], "tab")
    assert problems(svc, [other, ball]) == [], "the plan cannot see it"
    before, said = svc.current, list(svc.said)
    with pytest.raises(DrawCutError, match=r"^Stem: There is not enough material behind this joint.*Nothing was changed\.$"):
        svc.make_cuts([other, ball])
    with pytest.raises(DrawCutError, match="^Stem: .*then check the motion"):
        svc.check_motion([other, ball], "stem")
    assert svc.current is before and [m for m in svc.said if "cut, with" in m] == [m for m in said if "cut, with" in m]


def test_a_ball_whose_hollow_meets_the_next_cut_is_refused_before_it_is_made(svc):
    """The other cut passes beside the neck, where nothing under the neck itself shows it."""
    load(svc, torso())
    side = cut("Corner", [0.8, 0, 0.6], [9, 0, 28.5], scope="all")
    found = problems(svc, [by_hand(dict(TOP, at=[0, 0, 31]), flip=False), side])
    assert {p["code"] for p in found} & {"posable_room", "cuts_cross"}
    two = [posable(cut("Low", [0, 0, 1], [0, 0, 0])), posable(cut("High", [0, 0, 1], [0, 0, 10]))]
    svc.clear()
    load(svc, cylinder())
    assert "posable_room" in codes(svc, two)


def test_check_motion_is_what_joint_ball_measures_and_what_the_solids_do(svc):
    """Three ways: the call, joint_ball.tilt on the parts make_cuts makes, and the parts leaned as solids."""
    load(svc, _figure("down"))
    arm = next(c for c in svc.figure_cuts()["cuts"] if c["name"] == "Arm (left)")
    cuts = [posable(cut("Arm", arm["normal"], arm["at"])), posable(NECK)]
    before, said, history = svc.current, list(svc.said), list(svc.history)
    got = svc.check_motion(cuts, "arm")
    assert svc.current is before and svc.said == said and svc.history == history
    assert got["state_id"] == before.id and got["cut_id"] == "arm"
    lower, upper, ball = finished(svc, cuts, 0)
    direct = J.tilt(lower, upper, ball["frame"], ball["joint"])
    assert got["tilt"]["smallest_deg"] == int(direct["smallest_deg"]) and got["tilt"]["largest_deg"] == int(direct["largest_deg"])
    assert [r["deg"] for r in got["tilt"]["rows"]] == [int(r["tilt_deg"]) for r in direct["directions"]]
    assert got["tilt"]["largest_deg"] > got["tilt"]["smallest_deg"], "the body is in the way on one side"
    f = ball["frame"]
    for row in got["tilt"]["rows"][::3]:
        towards = np.degrees(np.arctan2(np.dot(row["toward"], f["v"]), np.dot(row["toward"], f["u"])))
        assert np.linalg.norm(row["toward"]) == pytest.approx(1, abs=1e-5)
        assert leaned(lower, upper, ball, towards, row["deg"] - 0.3) < 1e-3, "clear that far"
        assert leaned(lower, upper, ball, towards, row["deg"] + 2.5) > 1e-3, "and not much further"
    made = {c["id"]: c for c in svc.make_cuts(cuts)["made"]["cuts"]}
    assert made["arm"]["tilt"] == {k: got["tilt"][k] for k in ("smallest_deg", "largest_deg")}
    assert made["arm"]["gap_edge_mm"] == got["gap_mm"] == ball["info"]["edge_gap_mm"][1]


def test_the_words_of_check_motion(svc):
    load(svc, cylinder())
    got = svc.check_motion([posable(cut("Elbow", **MIDDLE))], "elbow")
    n = got["tilt"]["smallest_deg"]
    assert got["message"] == f"Tilts {n} degrees every way and turns all the way round." and n >= 40
    assert got["tilt"]["turns_all_round"] and got["tilt"]["turn_deg"] == 360 and len(got["tilt"]["rows"]) == 12
    assert got["pull"]["clear"] and got["pull"]["squeeze_mm"] == 0.3 and got["pull"]["needed_mm"] > 5
    with pytest.raises(DrawCutError, match="no posable ball"):
        svc.check_motion([cut("Elbow", kind="tab", **MIDDLE)], "elbow")
    with pytest.raises(DrawCutError, match="not in the list any more"):
        svc.check_motion([cut("Elbow", kind="tab", **MIDDLE)], "wrist")


def test_a_hand_cut_off_an_arm_still_counts_when_the_arm_moves(svc):
    """A long hand reaches a post the arm alone would miss: cutting it off at the wrist changes nothing about that."""
    post = M.Manifold.cube((10, 40, 60)).translate((16, -20, 34))
    body = M.Manifold.cube((90, 40, 20), True) + post.translate((0, 0, -30)) + M.Manifold.cylinder(70, 8, 8, 64)
    load(svc, from_manifold(body))
    arm, hand = posable(cut("Arm", [0, 0, 1], [0, 0, 20])), cut("Hand", [0, 0, 1], [0, 0, 45], "tab")
    alone, both = svc.check_motion([arm], "arm"), svc.check_motion([arm, hand], "arm")
    assert both["tilt"]["rows"] == alone["tilt"]["rows"]
    assert both["tilt"]["smallest_deg"] < both["tilt"]["largest_deg"]


@pytest.mark.parametrize("unit, scale", [("cm", 10.0), ("in", 25.4)])
def test_a_posable_ball_is_the_same_in_every_unit(svc, unit, scale):
    load(svc, cylinder())
    one = posable(cut("Elbow", **MIDDLE))
    mm = svc.preview_cuts([one])["cuts"][0]["joints"][0], svc.check_motion([one], "elbow"), svc.make_cuts([one])
    size = np.ptp(svc.current.mesh.bounds, axis=0)
    svc.clear()
    small = cylinder()
    small.apply_scale(1 / scale)
    load(svc, small)
    got = svc.preview_cuts([one], unit)["cuts"][0]["joints"][0]
    for key in ("diameter_mm", "depth_mm", "clearance_mm"):
        assert got[key] == pytest.approx(mm[0][key], abs=2e-3)
    assert svc.check_motion([one], "elbow", unit)["tilt"] == mm[1]["tilt"]
    res = svc.make_cuts([one], scale_unit=unit)
    assert res["made"]["cuts"][0]["gap_mm"] == pytest.approx(mm[2]["made"]["cuts"][0]["gap_mm"], abs=2e-3)
    np.testing.assert_allclose(np.ptp(svc.current.mesh.bounds, axis=0) * scale, size, atol=5e-3)
    assert len(parts_of(svc)) == 2


def test_colours_and_texture_stay_where_they_were_with_posable_balls(svc):
    """The limb takes a piece of the body's surface with it: that piece keeps its own colour and texture."""
    st = painted(svc)
    mesh = st.mesh
    plan = planned(svc, [posable(SHOULDER), posable(NECK), posable(WRIST)])
    made = svc._assembled(st, plan, 5.0, apart=False)
    source = made["source"]
    kept = source >= 0
    assert np.array_equal(made["face_values"]["rgb"][kept], st.rgb[source[kept]])
    assert np.array_equal(made["face_values"]["paint"][kept][:, 0], st.paint["slots"][source[kept]])
    now = made["vertices"][made["faces"][kept]]
    same = np.all(mesh.vertices[mesh.faces[source[kept]]] == now, axis=(1, 2))
    assert same.sum() > 0.85 * len(mesh.faces)
    assert np.array_equal(made["corner_uv"][kept][same], st.uv[source[kept]][same])
    place = (now[:, :, [0, 2]] + 100) / 300              # this texture is laid out by position
    np.testing.assert_allclose(made["corner_uv"][kept], place, atol=1e-5)
    held = [st.mesh.vertices.copy(), st.uv.copy(), st.rgb.copy(), st.paint["slots"].copy()]
    svc.make_cuts([posable(SHOULDER), posable(NECK)])
    assert len(svc.current.uv) == len(svc.current.rgb) == len(svc.current.paint["slots"]) == len(svc.current.mesh.faces)
    parts_of(svc)
    svc.undo()
    for a, b in zip(held, [svc.current.mesh.vertices, svc.current.uv, svc.current.rgb, svc.current.paint["slots"]]):
        assert np.array_equal(a, b)


def test_the_preview_of_a_posable_ball_only_plans_it(svc, monkeypatch):
    load(svc, _figure("T"))
    monkeypatch.setattr(J, "shape", lambda *a, **k: pytest.fail("shaped for a preview"))
    shown = svc.preview_cuts([posable(SHOULDER)])["cuts"][0]
    j = shown["joints"][0]
    assert j["ok"] and j["fit"] == "hold" and j["flip"] is False and j["limits"]["diameter_mm"][1] >= j["diameter_mm"]
    peg = trimesh.Trimesh(np.reshape(j["shape"]["vertices"], (-1, 3)), np.reshape(j["shape"]["faces"], (-1, 3)),
                          process=False)
    assert peg.is_watertight and peg.volume > 4 / 3 * np.pi * 27 * 0.9
    assert peg.bounds[1][0] - 28 == pytest.approx(j["depth_mm"] - j["clearance_mm"], abs=0.01), "the ball's top"
    # Sent back as it was shown, it is the same joint.
    again = svc.preview_cuts([dict(SHOULDER, joint={"mode": "hand", "items": [dict(j, flip=None)]})])["cuts"][0]["joints"][0]
    assert {k: v for k, v in again.items() if k != "shape"} == {k: v for k, v in j.items() if k != "shape"}


def test_a_label_is_left_off_a_posable_cut_and_the_others_keep_theirs(svc):
    load(svc, _figure("T"))
    res = svc.make_cuts([WAIST, posable(NECK)], labels=True)
    told = {c["name"]: c for c in res["made"]["cuts"]}
    assert told["Waist"]["labels"] == ["A"] and told["Neck"]["labels"] == [], "no letter is used up unseen"
    assert any("No label" in note for note in told["Neck"]["notes"])
    assert len(parts_of(svc)) == 3


# ------------------------------------------------------------------ flush with a flat face, and no way out
def hanging(up=1):
    """A body with a limb hanging from its flat underside, and a wall beside them that the same plane crosses."""
    whole = (M.Manifold.cube((80, 50, 30), True).translate((0, 0, 15)) + M.Manifold.cylinder(60, 8, 8, 48).translate((0, 0, -50))
             + M.Manifold.cube((8, 60, 80), True).translate((44, 0, 0)))
    return from_manifold(whole if up > 0 else whole.rotate((180, 0, 0)))


@pytest.mark.parametrize("up", [1, -1])
@pytest.mark.parametrize("normal", [1, -1])
def test_a_plane_flush_with_the_body_cuts_the_limb_named(svc, up, normal):
    load(svc, hanging(up))
    one = cut("Limb", [0, 0, normal], [0, 0, 0], "tab")
    shown = svc.preview_cuts([one])["cuts"][0]
    assert shown["ok"] and shown["area_mm2"] == pytest.approx(np.pi * 64, rel=0.01)
    plain = svc.make_cuts([dict(one, joint={"mode": "auto", "kind": "none"})])
    assert plain["made"]["parts"] == 2
    limb = min(parts_of(svc), key=lambda p: p.volume)
    assert limb.volume == pytest.approx(np.pi * 64 * 50, rel=0.01) and np.ptp(limb.bounds[:, 0]) == pytest.approx(16)


def test_a_posable_limb_hanging_exactly_from_the_body(svc):
    load(svc, hanging())
    got = svc.check_motion([posable(cut("Limb", [0, 0, 1], [0, 0, 0]))], "limb")
    assert got["tilt"]["smallest_deg"] >= 30


def test_parts_no_gap_can_clear_are_set_further_along_one_line(svc):
    """
    A cut across a raised arm that faces back into the body: the wider the gap, the deeper the part
    is pushed in. It was left overlapping by 107 mm3, with a note to use the plate instead.
    """
    fig = _figure("up")
    load(svc, fig)
    n = np.array([0.682, -0.078, -0.727]) / np.linalg.norm([0.682, -0.078, -0.727])
    one = cut("Arm", n.tolist(), [21.5, 0, 161.81], "dowel")
    in_place = sorted(p.volume for p in seated(svc, [one]))[-2:]
    res = svc.make_cuts([one])
    pieces = parts_of(svc)
    assert len(pieces) == 3 and res["made"]["dowels"] == 1
    solids = [solid(p) for p in pieces]
    assert max(overlap(solids[i], solids[k]) for i in range(3) for k in range(i)) == 0
    assert res["made"]["notes"] == []
    moved = sorted(p.volume for p in pieces)[1:]         # and only moved: the same two parts as in place
    np.testing.assert_allclose(moved, in_place, rtol=1e-9)


# ------------------------------------------------------------------ the line, the savings and the labels
def test_a_line_drawn_across_a_limb_gives_its_plane(svc):
    load(svc, _figure("T"))
    res = svc.cut_from_line([60, -5.9, 135], [60, -5.9, 145], [0, 1, 0])
    n, at = np.array(res["normal"]), np.array(res["at"])
    np.testing.assert_allclose(n, [1, 0, 0], atol=1e-9, err_msg="faces the hand, the smaller part")
    np.testing.assert_allclose(at, [60, 0, 140], atol=0.05, err_msg="the middle of the arm, not the point clicked")
    left = svc.cut_from_line([-60, -5.9, 135], [-60, -5.9, 145], [0, 1, 0])
    np.testing.assert_allclose(left["normal"], [-1, 0, 0], atol=1e-9)
    slanted = svc.cut_from_line([50, -5, 135], [56, -5, 145], [0, 1, 0.2])
    n = np.array(slanted["normal"])
    assert abs(n @ np.array([6, 0, 10])) < 1e-6 and abs(n @ np.array([0, 1, 0.2])) < 1e-6
    shown = svc.preview_cuts([cut("Arm", slanted["normal"], slanted["at"], "tab")])
    assert shown["parts"] == 2 and shown["cuts"][0]["ok"]


def test_a_line_that_gives_no_plane_is_refused_in_words(svc):
    load(svc, _figure("T"))
    with pytest.raises(DrawCutError, match="same place"):
        svc.cut_from_line([60, 0, 140], [60, 0, 140], [0, 1, 0])
    with pytest.raises(DrawCutError, match="straight away from you"):
        svc.cut_from_line([60, -6, 140], [60, 6, 140], [0, 1, 0])
    with pytest.raises(DrawCutError, match="Click two points"):
        svc.cut_from_line([60, -6, 140], None, [0, 1, 0])


def test_the_savings_are_measured_on_the_parts_that_would_be_made(svc, monkeypatch):
    fig = _figure("T")
    load(svc, fig)
    seen = {}

    def measure(whole, parts, mm, technology, progress=None, stop=None):
        seen.update(whole=whole, parts=parts, mm=mm, technology=technology)
        return {"technology": technology, "before": {"support_cm3": 39.8, "height_mm": 169.0},
                "after": {"support_cm3": 6.7, "tallest_mm": 76.0}, "saved_percent": 83, "note": "Not a slicer's figure."}

    stand_in = types.ModuleType("engine.cut_savings")
    stand_in.measure = measure
    monkeypatch.setitem(sys.modules, "engine.cut_savings", stand_in)
    import engine
    monkeypatch.setattr(engine, "cut_savings", stand_in, raising=False)
    st = svc.current
    cuts = [WRIST, NECK, dict(WAIST, joint={"mode": "auto", "kind": "dowel"})]
    res = svc.cuts_savings(cuts, "cm")
    assert res["success"] and res["parts"] == 4 == len(seen["parts"]) and res["saved_percent"] == 83
    assert seen["mm"] == 10.0 and seen["technology"] == "fdm" and len(seen["whole"][1]) == len(fig.faces)
    for v, f in seen["parts"]:
        part = trimesh.Trimesh(v, f, process=False)
        assert part.is_watertight and len(v) == f.max() + 1
    assert svc.current is st
    with pytest.raises(DrawCutError, match="Nowhere: The cut plane misses"):
        svc.cuts_savings([cut("Nowhere", [0, 0, 1], [0, 0, 500])])


def test_labels_are_cut_into_both_faces_and_given_back_by_undo(svc):
    load(svc, _figure("T"))
    plain = svc.make_cuts([WAIST, NECK])
    svc.undo()
    res = svc.make_cuts([WAIST, NECK], labels=True)
    assert len(parts_of(svc)) == 3 and res["stats"]["face_count"] > plain["stats"]["face_count"]
    told = {c["name"]: c["labels"] for c in res["made"]["cuts"]}
    assert told["Waist"] == ["B"], "lettered from the top down, whatever the list's order"
    assert "A" in svc.current.letters or told["Neck"] == []
    svc.undo()
    assert not svc.current.letters


def test_the_cutting_modules_do_not_know_the_window():
    import ast
    import inspect

    from engine import joint_tab
    for module in (D, joint_tab, CUT):
        names = {a.name for node in ast.walk(ast.parse(inspect.getsource(module))) if isinstance(node, ast.Import)
                 for a in node.names} | {node.module for node in ast.walk(ast.parse(inspect.getsource(module)))
                                         if isinstance(node, ast.ImportFrom)}
        assert not {n for n in names if n and n.split(".")[0] in ("app", "ui", "webview", "mcp_server")}
        assert not {n for n in names if n and ("service" in n or "printers" in n)}, module.__name__


# ------------------------------------------------------------------ found by a review
def sloped(rng):
    """A slab leaning under or over a post, one surface: its far side dips through the cut's own plane."""
    a, thick, r = np.radians(rng.uniform(15, 40)), rng.uniform(3, 12), rng.uniform(7, 13)
    lean = np.array([[np.cos(a), 0, -np.sin(a), 0], [0, 1, 0, 0], [np.sin(a), 0, np.cos(a), -rng.uniform(0, 12)]])
    slab = M.Manifold.cube((90, 50, thick)).translate((-rng.uniform(20, 60), -25, -thick)).transform(lean)
    over = M.Manifold.cube((400, 400, 400)).translate((-200, -200, -thick / 2)).transform(lean)
    whole = slab + (M.Manifold.cylinder(120, r, r, 48).translate((0, 0, -60)) ^ over)
    return from_manifold(whole.mirror((0, 0, 1)) if rng.random() < 0.5 else whole)


def test_every_hole_keeps_its_wall_where_the_far_side_slopes_through_the_cuts_plane(svc):
    """
    Measured from the finished holes against the model as it was: from each hole's bottom on through the
    material. The faces that lean through the plane beside the cut were left out, and pegs came out of them.
    """
    rng = np.random.default_rng(1)
    seen = {}
    for _ in range(30):
        tri = sloped(rng)
        svc.clear()
        load(svc, tri)
        for kind in ("tab", "pin", "dowel", "snap", "ball", "posable"):
            for flip in ((False, True) if kind == "posable" else (None,)):
                c = cut("Post", [0, 0, 1], [0, 0, 0], kind)
                c = posable(c, flip=flip) if kind == "posable" else c
                plan = svc._planned(svc.current, svc._drawn([c]), 1.0)["rows"][0]
                if any(p["level"] == "stop" for p in plan["problems"]):
                    continue
                for j in plan["plan"].joints:
                    wall = j.settings.wall
                    if kind == "posable":
                        fr = J._Frame(POSE.frame_of(j.section), j.joint, j.joint["flip"], 1.0)
                        k = np.arange(1500) + 0.5
                        z, turn = 1 - k / 750, k * 2.399963
                        ball = np.column_stack([np.sqrt(1 - z * z) * np.cos(turn), np.sqrt(1 - z * z) * np.sin(turn), z])
                        ball = ball * j.joint["hollow_radius_mm"]
                        ball = ball[(ball[:, 2] < -j.joint["height_mm"] - 0.05)
                                    & (np.hypot(ball[:, 0], ball[:, 1]) < 0.48 * j.joint["thickness_mm"])]
                        rays = [(fr.back(ball), 1.0 if j.joint["flip"] else -1.0)]
                        rays = [(p[tri.contains(p)], way) for p, way in rays]
                    else:
                        rays = []
                        for side in (-1, 1):
                            p = j.solid(hole=side)[0]
                            h = p[:, 2] * side
                            rays.append((p[h > h.max() - 1e-6] if h.max() > 1e-6 else p[:0], float(side)))
                    for p, way in rays:
                        if not len(p):
                            continue
                        hit, ray, _ = tri.ray.intersects_location(p, np.tile([0, 0, way], (len(p), 1)), multiple_hits=False)
                        assert len(set(ray.tolist())) == len(p), f"{kind}: a hole comes out of the far side"
                        assert np.abs(hit[:, 2] - p[ray, 2]).min() >= wall - 0.02, kind
                        seen[kind] = seen.get(kind, 0) + 1
    assert set(seen) == {"tab", "pin", "dowel", "snap", "ball", "posable"} and min(seen.values()) >= 5, seen


def test_a_model_the_solid_library_will_not_take_is_still_cut_and_the_doubt_said(svc):
    """manifold3d 4 raises where 3.5 returned a status: a small hole far from the cut failed it all, "Not manifold"."""
    fig = _figure("down")
    foot = np.argmin(fig.triangles_center[:, 2])
    load(svc, trimesh.Trimesh(fig.vertices, np.delete(fig.faces, foot, axis=0), process=False))
    for kind in ("none", "tab", "pin"):
        res = svc.make_cuts([dict(c, joint={"mode": "auto", "kind": kind}) for c in
                             (cut("Arm", [-0.14, 0, -0.99], [-27, 0, 105]), NECK)])
        assert res["made"]["parts"] == 3
        svc.undo()
    assert D.closed_solid(fig.vertices, fig.faces[1:]) is None and D.closed_solid(fig.vertices, fig.faces) is not None


def test_every_size_offered_for_a_posable_ball_is_taken_there(svc):
    """Both ends of `limits` are asked for themselves, and the next half millimetre past them is refused."""
    load(svc, _figure("T"))
    places = [SHOULDER, WRIST, NECK, cut("Near", [1, 0, 0], [24, 0, 140]), cut("Lean", [0.9, 0.3, 0.2], [34, 0, 140])]
    ends = 0
    for place in places:
        for clearance in (0.15, 0.3):
            for flip in (False, True):
                kw = dict(clearance_mm=clearance, flip=flip)
                shown = svc.preview_cuts([by_hand(place, diameter_mm=5, **kw)])["cuts"][0]["joints"][0]
                low, high = shown["limits"]["diameter_mm"]
                for d, fits in ((low, True), (high, True), (low - 0.5, False), (high + 0.5, False)):
                    again = svc.preview_cuts([by_hand(place, diameter_mm=d, **kw)])["cuts"][0]
                    if low == high and not again["ok"]:
                        break                            # no size fits here at all
                    assert again["ok"] is fits, (place["name"], clearance, flip, d, shown["limits"], again["problems"])
                    ends += 1
    assert ends >= 40


def test_the_sizes_offered_beside_another_cut_are_taken_there_too(svc):
    """A leaning cut near the ball's hollow leaves less room than the material does, and the sizes say so."""
    load(svc, _figure("T"))

    def asked(d, lean):
        return svc.preview_cuts([cut("Near", [1, 0, lean], [31.5, 0, 140]),
                                 by_hand(cut("Arm", [1, 0, 0], [40, 0, 140]), flip=False, diameter_mm=d)])["cuts"][1]
    assert asked(5, 0.3)["joints"][0]["limits"]["diameter_mm"] == [4.0, 9.0]
    assert asked(5, 1)["joints"][0]["limits"]["diameter_mm"] == [4.0, 7.5]
    assert asked(4, 1)["ok"] and asked(7.5, 1)["ok"] and not asked(8, 1)["ok"]


def test_a_clearance_that_is_refused_still_shows_the_sizes_to_go_back_to(svc):
    load(svc, _figure("T"))
    right = svc.preview_cuts([by_hand(SHOULDER, diameter_mm=6)])["cuts"][0]["joints"][0]["limits"]
    shown = svc.preview_cuts([by_hand(SHOULDER, diameter_mm=6, clearance_mm=3)])["cuts"][0]
    assert not shown["ok"] and shown["joints"][0]["limits"] == right and right["diameter_mm"][1] > 5


def test_the_gap_the_preview_tells_is_the_gap_the_joint_has(svc):
    """Round, oval and leaning limbs: within a millimetre of what is measured on the finished parts."""
    told = {}
    for a, b, lean in ((12, 12, 0), (16, 12, 0), (24, 12, 0), (40, 20, 0), (20, 20, 35), (26, 18, 20)):
        limb = M.Manifold.cylinder(80, 1, 1, 96).scale((a / 2, b / 2, 1)).translate((0, 0, -40)).transform(
            np.array([[1, 0, np.tan(np.radians(lean)), 0], [0, 1, 0, 0], [0, 0, 1, 0]]))
        svc.clear()
        load(svc, from_manifold(limb))
        c = posable(cut("Limb", [0, 0, 1], [0, 0, 0]))
        notes = [p["message"] for p in svc.preview_cuts([c])["cuts"][0]["problems"] if "A gap of up to" in p["message"]]
        real = svc.check_motion([c], "limb")["gap_mm"]
        assert bool(notes) is (real >= 1.5), (a, b, lean, real)
        if notes:
            assert float(notes[0].split("about ")[1].split(" mm")[0]) == pytest.approx(real, abs=1.0)
            assert "locking tab" in notes[0] and ("wider one way" in notes[0]) is (a != b)
        told[a, b, lean] = real
    assert told[24, 12, 0] == pytest.approx(8.85, abs=0.1) and told[40, 20, 0] == pytest.approx(16, abs=0.1)


def test_the_two_balls_are_each_called_by_their_own_name(svc):
    load(svc, _figure("T"))
    for c, name in ((posable(dict(WAIST)), "posable ball"), (dict(WAIST, joint={"mode": "auto", "kind": "ball"}), "ball joint")):
        (said,) = [p["message"] for p in svc.preview_cuts([c])["cuts"][0]["problems"] if p["code"] == "ball_alone"]
        assert said.startswith(f"A {name} joins one limb")


def test_labels_go_in_order_to_the_cuts_that_can_have_one(svc):
    load(svc, _figure("T"))
    res = svc.make_cuts([WRIST, posable(NECK), WAIST, posable(SHOULDER)], labels=True)
    told = {c["name"]: c["labels"] for c in res["made"]["cuts"]}
    assert told == {"Neck": [], "Shoulder": [], "Wrist": [], "Waist": ["B"]}
    notes = {c["name"]: " ".join(c["notes"]) for c in res["made"]["cuts"]}
    assert "No room for the label A" in notes["Wrist"], "to be written on by hand, so no other cut may have it"
    assert "No label: both faces" in notes["Neck"] and "No label: both faces" in notes["Shoulder"]
    svc.undo()
    res = svc.make_cuts([posable(NECK), *(dict(c, joint={"mode": "auto", "kind": "none"}) for c in (WAIST, SHOULDER))],
                        labels=True)
    assert [c["labels"] for c in res["made"]["cuts"]] == [[], ["B"], ["A"]], "from the top down, whatever the list's order"


def test_a_part_in_the_way_goes_no_further_than_it_takes(svc):
    """An arm that leaves toward the hip is set aside and is clear. Widening its gap in steps took it 98 mm."""
    load(svc, _figure("down"))
    n = np.array([0.97, 0, -0.9])
    res = svc.make_cuts([cut("Arm", (n / np.linalg.norm(n)).tolist(), [-28.5, 0, 95])], gap_mm=15)
    a, b = [M.Manifold(M.Mesh64(np.array(p.vertices), np.array(p.faces, np.uint64))) for p in parts_of(svc)]
    assert (a ^ b).volume() == 0 and res["made"]["notes"] == [] and res["made"]["cuts"][0]["gap_mm"] < 60


# ------------------------------------------------------------------ skin that folds over itself
def rough(levels, noise, seed):
    """The figure with finer faces, each corner moved at random: slivers at its seams then fold over."""
    m = _figure("T")
    for _ in range(levels):
        m = m.subdivide()
    m.vertices += np.random.default_rng(seed).normal(0, noise, m.vertices.shape)
    return m


ROUGH_NECK = cut("Neck", [0, 0, 1], [0, 0, 155.03], "tab")


@pytest.mark.parametrize("seed", [1, 3], ids=["the two faces do not match", "triangles are left over"])
def test_a_posable_ball_that_folded_skin_does_not_allow_is_refused_in_the_preview(svc, seed):
    load(svc, rough(2, 0.01, seed))
    ball = posable(ROUGH_NECK)
    shown = svc.preview_cuts([ball])["cuts"][0]
    (said,) = [p["message"] for p in shown["problems"] if p["level"] == "stop"]
    assert not shown["ok"] and said == J.FOLDED and shown["joints"], "the ball is still drawn, to see where it was"
    assert "Move the cut a little along the limb, or use a locking tab or pins" in said and "Repair" not in said
    with pytest.raises(DrawCutError, match="^Neck: The model's surface folds over itself"):
        svc.make_cuts([ball])
    # It is what making it would have said, and both ways out of it work.
    with pytest.raises(CUT.CutError, match="folds over itself"):
        svc._assembled(svc.current, planned(svc, [ball]), 5.0)
    # Which heights are folded depends on how the neck was divided into triangles, so several are tried.
    near = [posable(cut("Neck", [0, 0, 1], [0, 0, z])) for z in np.arange(147.0, 156.5, 0.5)]
    assert any(svc.preview_cuts([moved])["cuts"][0]["ok"] for moved in near), "moved a little, it can be made"
    assert svc.make_cuts([ROUGH_NECK])["made"]["parts"] == 2


def test_a_fold_that_does_not_stop_the_ball_is_not_refused(svc):
    """An outline that crosses itself is only where to look closer: some of these joints can be made."""
    load(svc, rough(0, 0.03, 1))
    ball = posable(ROUGH_NECK)
    assert svc.preview_cuts([ball])["cuts"][0]["ok"]
    assert next(iter(svc._draw_cache["sections"].values())).folded
    assert svc.make_cuts([ball])["made"]["parts"] == 2


def test_a_folded_cut_is_tried_once_and_a_clean_one_never(svc, monkeypatch):
    tried = []
    real = J.shape
    monkeypatch.setattr(J, "shape", lambda *a, **k: tried.append(1) or real(*a, **k))
    load(svc, rough(1, 0.001, 1))
    svc.preview_cuts([posable(ROUGH_NECK)])
    assert not next(iter(svc._draw_cache["sections"].values())).folded and tried == []
    svc.clear()
    load(svc, rough(2, 0.01, 1))
    for x in (60, 61, 62):
        svc.preview_cuts([posable(ROUGH_NECK), cut("Wrist", [1, 0, 0], [x, 0, 140], "tab")])
    assert len(tried) == 1, "another cut moved: this one is as it was"


def test_a_folded_cut_that_frees_nothing_alone_says_the_ball_may_be_refused(svc, monkeypatch):
    load(svc, arch())
    monkeypatch.setattr(D.Section, "folded", property(lambda self: True))
    one = svc.preview_cuts([posable(cut("Upper", [1, 0, 0], [12, 0, 85]))])["cuts"][0]
    assert any(p["message"] == D.MAY_BE_FOLDED and p["level"] == "note" for p in one["problems"])


# ------------------------------------------------------------------ what a preview does again
def test_what_lies_near_one_centre_is_looked_up_once(svc, monkeypatch):
    """The answers are those of every face measured (connectors.Behind), whatever was asked before."""
    blob = trimesh.creation.icosphere(subdivisions=6, radius=20)
    blob.vertices *= 1 + 0.2 * np.sin(blob.vertices[:, :1] / 2) * np.cos(blob.vertices[:, 1:2] / 2)
    s = D.Section(D.Model(blob.vertices, blob.faces), [0.2, 0.1, 1], [0, 0, 1], "all", 1.0)
    whole = []
    real = D._Behind._touching
    monkeypatch.setattr(D._Behind, "_touching",
                        lambda self, *a: (whole.append(1) if len(a) < 4 else None) or real(self, *a))
    rng = np.random.default_rng(5)
    quick = D._Behinds([s.behind(1)])
    every = s.behind(1).all
    for centre in (*rng.uniform(-9, 9, (6, 2)), np.zeros(2)):
        whole.clear()
        for r in np.concatenate([np.linspace(0.3, 9, 30), rng.uniform(0.3, 9, 10), [4.0, 4.0]]):
            assert quick.within(centre, r) == every.within(centre, r)
            assert quick.within_box(centre, r, 2, 0.3) == every.within_box(centre, r, 2, 0.3)
        assert len(whole) <= 7, "the faces of the whole part, only where the reach doubles"


def test_a_posable_ball_is_not_measured_again_when_another_cut_moves(svc, monkeypatch):
    load(svc, _figure("T"))
    asked = {"within": 0, "place": 0, "gap": 0}

    def counted(where, name, what):
        real = getattr(where, name)

        def wrapped(*a, **k):
            asked[what] += 1
            return real(*a, **k)
        monkeypatch.setattr(where, name, wrapped)
    counted(CON.Behind, "within", "within")
    counted(J, "middle", "place")
    counted(J, "rim_gap", "gap")
    first = svc.preview_cuts([posable(SHOULDER), WRIST])["cuts"][0]
    assert asked["place"] == asked["gap"] == 1 and asked["within"] > 20
    asked["within"] = 0
    second = svc.preview_cuts([posable(SHOULDER), dict(WRIST, at=[61, 0, 140])])["cuts"][0]
    assert second == first and asked["place"] == asked["gap"] == 1
    few = asked["within"]
    svc._draw_cache = None
    asked["within"] = 0
    assert svc.preview_cuts([posable(SHOULDER), dict(WRIST, at=[61, 0, 140])])["cuts"][0] == first
    assert few < asked["within"], "only the other cut's face is new; the model's own was kept"


def test_a_cut_too_far_along_to_matter_is_not_looked_behind(svc):
    """Past the deepest joint there can be; and up to there it counts, so no pin reaches into it."""
    rod = cylinder(r=10.0, h=400.0)
    model = D.Model(rod.vertices, rod.faces)

    def at(z, normal=(0, 0, 1)):
        return D.Section(model, normal, [0, 0, z], "limb", 1.0)
    here = at(-150)
    assert here.over(at(-120).cap) and here.over(at(-150 + D.DEPTH_MOST_MM).cap)
    assert not here.over(at(0).cap) and not at(0).over(here.cap)
    load(svc, rod)
    deep = cut("Deep", [0, 0, 1], [0, 0, -150], items=[joint("pin", diameter_mm=6, depth_mm=100)])
    for gap, ok in ((100.5, False), (101.0, False), (102, True), (130, True)):
        shown = svc.preview_cuts([deep, cut("Next", [0, 0, 1], [0, 0, -150 + gap])])["cuts"][0]
        assert shown["ok"] is ok, (gap, shown["problems"])


# ------------------------------------------------------------------ on Auto, the other way round
@pytest.mark.parametrize("kind", ["tab", "snap", "ball"])
def test_where_the_upper_part_is_too_thin_the_hole_goes_into_the_lower_one(svc, kind):
    """The top of a ball, cut with the normal facing out: 5 mm on one side of the cut and 15 on the other."""
    load(svc, trimesh.creation.icosphere(subdivisions=4, radius=10))
    out, back = (cut("Top", [0, 0, way], [0, 0, 5], kind) for way in (1, -1))
    shown = svc.preview_cuts([out])["cuts"][0]
    (j,) = shown["joints"]
    assert shown["ok"] and j["ok"] and j["flip"] is True, shown["problems"]
    (other,) = svc.preview_cuts([back])["cuts"][0]["joints"]
    size = ("width_mm", "thick_mm", "diameter_mm", "depth_mm")
    assert other["flip"] is False and [j[k] for k in size] == [other[k] for k in size], "the same joint, the cut turned round"
    pegs = np.reshape(j["shape"]["vertices"], (-1, 3))
    assert pegs[:, 2].max() == pytest.approx(5) and pegs[:, 2].min() < 2, "it stands on the thin part, down into the thick one"
    (low, up), (low2, up2) = seated(svc, [out]), seated(svc, [back])
    assert low.is_watertight and up.is_watertight
    # (A ball's socket grips it, so those two overlap a little however they are cut.)
    assert overlap(solid(low), solid(up)) == pytest.approx(overlap(solid(low2), solid(up2)), abs=1e-3)
    assert kind == "ball" or overlap(solid(low), solid(up)) == pytest.approx(0, abs=1e-6)
    # Sent back as it was shown, it is the same joint.
    again = svc.preview_cuts([dict(out, joint={"mode": "hand", "items": [j]})])["cuts"][0]["joints"][0]
    assert again["flip"] is True and again["ok"]


def test_where_the_upper_part_has_room_the_hole_stays_there(svc):
    load(svc, _figure("T"))
    for kind in ("tab", "pin", "snap", "ball"):
        for c in (WRIST, SHOULDER, NECK):
            joints = svc.preview_cuts([dict(c, joint={"mode": "auto", "kind": kind})])["cuts"][0]["joints"]
            assert joints and not any(j["flip"] for j in joints), (kind, c["name"])
    # A short pin that fits is a pin that fits, though a longer one would go the other way.
    svc.clear()
    load(svc, trimesh.creation.icosphere(subdivisions=4, radius=10))
    (pin,) = svc.preview_cuts([cut("Top", [0, 0, 1], [0, 0, 5], "pin")])["cuts"][0]["joints"]
    assert pin["flip"] is False and pin["depth_mm"] == 2.5


def test_where_neither_part_has_room_the_refusal_is_the_upper_parts(svc):
    plate = trimesh.creation.box([40, 40, 6])
    load(svc, plate)
    shown = svc.preview_cuts([cut("Thin", [0, 0, 1], [0, 0, 0.5], "tab")])["cuts"][0]
    assert shown["joints"] == [] and codes(svc, [cut("Thin", [0, 0, 1], [0, 0, 0.5], "tab")]) == ["pin_deep"]
    assert "it needs 3 mm or more" in shown["problems"][0]["message"]


def test_a_hollow_wall_with_room_for_neither_is_named_once(svc):
    """A wall that curves away: the tab said to use a pin, and the pin was then refused too."""
    ball = M.Manifold.sphere(30, 128) - M.Manifold.sphere(25.5, 128)
    load(svc, from_manifold(ball))
    said = set()
    for kind in ("tab", "pin", "dowel"):
        (one,) = [p for p in svc.preview_cuts([cut("Dome", [0, 0, 1], [0, 0, 18], kind)])["cuts"][0]["problems"]
                  if p["level"] == "stop"]
        said.add(one["message"])
    (words,) = said
    assert "hollow where this cut goes" in words and "no room for a tab or a pin" in words and "No join" in words
    by_hand_ = svc.preview_cuts([cut("Dome", [0, 0, 1], [0, 0, 18], items=[joint("tab", 27, 0)])])["cuts"][0]
    assert all("Use a pin" not in p["message"] for p in by_hand_["problems"])


def test_a_hollow_wall_with_room_for_a_pin_still_says_to_use_one(svc):
    load(svc, from_manifold(M.Manifold.cylinder(80, 15, 15, 96, True) - M.Manifold.cylinder(90, 9.8, 9.8, 96, True)))
    assert svc.preview_cuts([cut("Tube", [0, 0, 1], [0, 0, 0], "pin")])["cuts"][0]["ok"]
    shown = svc.preview_cuts([cut("Tube", [0, 0, 1], [0, 0, 0], "tab")])["cuts"][0]
    assert [p["message"] for p in shown["problems"]] == [D.TAB_NARROW]


def test_a_thick_hollow_wall_is_not_blamed_for_what_lies_behind_it(svc):
    """A ring 20 mm wide and 4 mm high: there is wall enough, and nothing behind the cut either way."""
    load(svc, from_manifold(M.Manifold.cylinder(4, 30, 30, 96, True) - M.Manifold.cylinder(10, 10, 10, 96, True)))
    (said,) = svc.preview_cuts([cut("Ring", [0, 0, 1], [0, 0, 0], "tab")])["cuts"][0]["problems"]
    assert said["code"] == "pin_deep" and said["message"].startswith("There is not enough material behind this cut")


# ------------------------------------------------------------------ pieces inside one another
@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("kind", ["tab", "pin", "dowel"])
def test_a_joint_through_two_overlapping_pieces_goes_through_both(svc, kind, flip):
    """Clothes over a body: the slot was cut in one of them only, which left that part open and the slot filled."""
    def capsule(radius, height, at):
        c = trimesh.creation.capsule(radius=radius, height=height, count=[48, 48])
        c.apply_translation(at)
        return c

    load(svc, trimesh.util.concatenate([capsule(9, 60, (0, 0, 0)), capsule(5, 50, (1, 0, 15))]))
    size = {"width_mm": 4, "thick_mm": 2} if kind == "tab" else {"diameter_mm": 2}
    c = cut("Cut", [0, 0, 1], [0, 0, 10.3], items=[joint(kind, 0.0, 0.0, flip=flip, **size)], scope="all")
    shown = svc.preview_cuts([c])["cuts"][0]
    assert shown["ok"], shown["problems"]
    bare = svc.make_cuts([dict(c, joint={"mode": "auto", "kind": "none"})]) and sorted(p.volume for p in parts_of(svc))
    svc.undo()
    svc.make_cuts([c])
    pieces = sorted(p.volume for p in parts_of(svc))
    if kind == "dowel":
        pieces = pieces[1:]                              # the dowel itself, the smallest
    assert len(pieces) == len(bare) == 4
    smaller = [a < b - 1 for a, b in zip(pieces, bare)]
    assert sum(smaller) == (4 if kind == "dowel" else 2), "a hole in both pieces on its side"
    # Saved as an STL its corners are welded by place: no wall of one piece may lie on another's.
    tri = np.asarray(svc.current.mesh.vertices, np.float32)[svc.current.mesh.faces].reshape(-1, 3)
    f = np.unique(tri, axis=0, return_inverse=True)[1].reshape(-1, 3)
    edges = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    assert (np.unique(edges, axis=0, return_counts=True)[1] == 2).all()


@pytest.mark.parametrize("kind", ["tab", "pin", "dowel", "snap"])
def test_one_joint_serves_the_pieces_it_goes_through(svc, kind):
    """A pin in the middle of the inner piece was refused as too close to the edge, wherever it was put."""
    load(svc, trimesh.util.concatenate([cylinder(9, 60), cylinder(5, 50)]))
    c = cut("Cut", [0, 0, 1], [0, 0, 3.3], kind, scope="all")
    shown = svc.preview_cuts([c])["cuts"][0]
    assert shown["ok"] and len(shown["joints"]) == 1, shown["problems"]
    assert not any("glue" in p["message"] for p in shown["problems"])
    svc.make_cuts([c])
    assert len(parts_of(svc)) == 4 + (kind == "dowel")


def test_pieces_side_by_side_that_overlap_get_a_pin_where_there_is_room(svc):
    beside = cylinder(5, 50)
    beside.apply_translation([8, 0, 0])
    load(svc, trimesh.util.concatenate([cylinder(9, 60), beside]))
    shown = svc.preview_cuts([cut("Cut", [0, 0, 1], [0, 0, 3.3], "pin", scope="all")])["cuts"][0]
    assert shown["ok"] and shown["joints"], shown["problems"]
    svc.make_cuts([cut("Cut", [0, 0, 1], [0, 0, 3.3], "pin", scope="all")])
    parts_of(svc)


# ------------------------------------------------------------------ points a file in single precision makes one
def _sliver_sphere(off):
    """A closed ball with one triangle split at a point `off` from its first corner."""
    from engine import drawn_cut as D

    m = trimesh.creation.icosphere(2, 10.0)
    V, F = np.asarray(m.vertices), np.asarray(m.faces)
    a, b, c = F[0]
    p = V[a] + off * (V[b] + V[c] - 2 * V[a])
    k = len(V)
    return D, np.vstack([V, p]), np.vstack([F[1:], [[a, b, k], [b, c, k], [c, a, k]]]), len(F)


def test_points_a_millionth_of_the_size_apart_are_made_one_and_the_model_stays_closed():
    D, V, F, faces = _sliver_sphere(1e-9)
    points, out, keep = D.without_slivers(V, F)
    assert len(out) == faces and keep.sum() == faces and len(points) == len(V) - 1
    assert trimesh.Trimesh(points, out, process=False).is_watertight
    assert trimesh.Trimesh(points.astype(np.float32), out, process=False).is_winding_consistent


def test_points_further_apart_or_an_open_model_are_left_as_they_are():
    D, V, F, _ = _sliver_sphere(1e-3)
    assert D.without_slivers(V, F) is None
    D, V, F, _ = _sliver_sphere(1e-9)
    assert D.without_slivers(V, np.delete(F, -2, axis=0)) is None      # open where it would merge
