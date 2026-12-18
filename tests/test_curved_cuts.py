"""
Curved cuts (engine/curved_face.py, engine/drawn_loop.py, and the loop of a cut in engine/draw_service.py):
points clicked round a limb, a smooth face through them all, the same on both parts, with the joints on small
flat pads. It is listed, previewed, refused in words and made together with straight cuts, as they are.

The measuring is done from outside: volumes against the model's own, the parts' fit by solid booleans, and
the cut's edge against the points that were clicked.
"""
import ast
import inspect

import numpy as np
import pytest
import trimesh

manifold3d = pytest.importorskip("manifold3d")

from engine import curved_face as FACE  # noqa: E402
from engine import cut as CUT  # noqa: E402
from engine import drawn_cut as D  # noqa: E402
from engine import drawn_loop as LOOP  # noqa: E402
from engine.draw_service import DrawCutError  # noqa: E402
from tests.test_draw_cuts import (NECK, WAIST, WRIST, cut, expected_change, from_manifold, joint, load, overlap,  # noqa: E402
                                  parts_of, planned, posable, solid, svc)  # noqa: F401
from tests.test_split_figure import _figure  # noqa: E402

M = manifold3d
KINDS = ("none", "tab", "pin", "snap", "dowel")


def limb(radius=10.0, length=70.0, subdivisions=6):
    """A rounded limb standing on z, fine enough for its skin to count as smooth."""
    m = trimesh.creation.icosphere(subdivisions=subdivisions)
    return trimesh.Trimesh(m.vertices * [radius, radius, length / 2], m.faces, process=False)


def round_loop(mesh, centre, axis, wave, count=12, turn=0.1):
    """Points on the skin round a limb: straight out from its middle, `wave(angle)` along it."""
    axis = np.asarray(axis, float)
    u, v = CUT._basis(axis)
    a = turn + np.arange(count) * 2 * np.pi / count
    way = np.cos(a)[:, None] * u + np.sin(a)[:, None] * v
    start = np.asarray(centre, float) + np.array([wave(x) for x in a])[:, None] * axis
    place, ray, _ = mesh.ray.intersects_location(start, way, multiple_hits=False)
    assert len(ray) == count
    return place[np.argsort(ray)]


def saddle(height, lean=0.0):
    return lambda a: height * np.cos(2 * a) + lean * np.cos(a)


def curved(svc, points, kind="tab", name="Curve", items=None, unit="mm"):
    got = svc.cut_from_loop(np.asarray(points).tolist(), False, unit)
    assert got["success"]
    return dict(cut(name, got["normal"], got["at"], kind, items), loop=got["loop"])


def stops(svc, cuts, unit="mm"):
    return [p for c in svc.preview_cuts(cuts, unit)["cuts"] for p in c["problems"] if p["level"] == "stop"]


def edge_off(shown, points):
    """How far the points lie from the edge the cut leaves, at most."""
    sides = np.vstack([np.hstack([np.array(o), np.roll(np.array(o), -1, axis=0)]) for o in shown["outline"]])
    return max(CUT._from_segments(np.asarray(p, float), sides[:, :3], sides[:, 3:]) for p in points)


def halves(svc, cuts, unit=1.0):
    """The two parts of one cut, still in their places: the part that stays, and the one that moves away."""
    made = svc._assembled(svc.current, planned(svc, cuts, unit), 5.0, apart=False)
    a, b = [trimesh.Trimesh(v, f, process=False) for v, f in D.pieces(made)]
    return (a, b) if (b.centroid - a.centroid) @ np.array(cuts[0]["normal"]) > 0 else (b, a)


# ------------------------------------------------------------------ what is made
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("height, lean", [(0.0, 0.0), (2.0, 3.0), (4.5, 0.0)], ids=["level", "leaning", "deep"])
def test_a_curved_cut_leaves_closed_parts_that_add_up_to_the_model(svc, kind, height, lean):
    mesh = limb()
    load(svc, mesh)
    points = round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(height, lean))
    one = curved(svc, points, kind)
    shown = svc.preview_cuts([one])["cuts"][0]
    if not shown["ok"]:                                  # too deep for a tab: said, with what to do about it
        assert (kind, height) == ("tab", 4.5) and "too curved" in shown["problems"][0]["message"]
        return
    assert edge_off(shown, points) < 0.1, "the edge goes through every point"
    change = expected_change(svc, [one])
    res = svc.make_cuts([one])
    pieces = parts_of(svc)
    rods = res["made"]["dowels"]
    assert res["made"]["parts"] == 2 and len(pieces) == 2 + rods
    volumes = sorted(p.volume for p in pieces)[rods:]
    assert sum(volumes) == pytest.approx(mesh.volume + change, rel=1e-9)


@pytest.mark.parametrize("kind", ["none", "pin"])
def test_the_two_faces_are_one_face(svc, kind):
    """Not near one another: the same corners, so there is neither a gap nor an overlap along the cut."""
    mesh = limb()
    load(svc, mesh)
    one = curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(3.0, 1.0)), kind)
    lower, upper = halves(svc, [one])
    assert overlap(solid(lower), solid(upper)) < 1e-6
    tree = {tuple(v) for v in np.round(lower.vertices, 9)}
    face = np.array(svc.preview_cuts([one])["cuts"][0]["outline"][0])
    assert len(face) > 100
    both = [v for v in np.round(upper.vertices, 9) if tuple(v) in tree]
    assert len(both) > len(face), "the edge and the face inside it are shared"


@pytest.mark.parametrize("kind", ["none", "pin", "dowel"])
def test_the_parts_slide_apart_along_the_pull(svc, kind):
    mesh = limb()
    load(svc, mesh)
    one = curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(4.0, 2.0)), kind)
    lower, upper = [solid(p) for p in halves(svc, [one])]
    n = np.array(one["normal"])
    for far in (0.0, 0.2, 1.0, 3.0, 8.0, 20.0):
        assert overlap(lower, upper.translate(tuple(n * far))) < 1e-3, far


def test_joints_stand_along_the_pull_on_a_flat_pad(svc):
    mesh = limb(14)
    load(svc, mesh)
    one = curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(3.0)), "pin")
    shown = svc.preview_cuts([one])["cuts"][0]
    n, u, v = (np.array(shown["frame"][k]) for k in "nuv")
    origin = np.array(shown["frame"]["origin"])
    face = trimesh.Trimesh(shown["face"]["vertices"], shown["face"]["faces"], process=False)
    assert shown["joints"]
    spread = trimesh.sample.sample_surface(face, 40000, seed=1)[0]
    for j in shown["joints"]:
        at = np.array(j["at"])
        np.testing.assert_allclose([(at - origin) @ u, (at - origin) @ v], [j["u"], j["v"]], atol=1e-6)
        flat = (spread - at) @ np.column_stack([u, v, n])
        near = np.hypot(flat[:, 0], flat[:, 1]) < j["diameter_mm"] / 2 + 0.3
        assert near.sum() > 100 and np.abs(flat[near, 2]).max() < 1e-4, "level all the way round the pin"
        pin = np.reshape(j["shape"]["vertices"], (-1, 3)) - at
        assert np.hypot(pin @ u, pin @ v).max() <= j["diameter_mm"] / 2 + 0.02, "and square on it"


def test_the_face_shown_is_small_and_is_the_face_made(svc):
    mesh = limb(20, 140, 7)
    load(svc, mesh)
    one = curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(8.0, 4.0), 30), "none")
    shown = svc.preview_cuts([one])["cuts"][0]
    assert 100 < len(svc.preview_cuts([dict(one, joint={"mode": "auto", "kind": "pin"})])["cuts"][0]["face"]["faces"]) <= 4000
    face = trimesh.Trimesh(shown["face"]["vertices"], shown["face"]["faces"], process=False)
    assert 100 < len(face.faces) <= 4000
    assert (face.face_normals @ np.array(one["normal"]) > 0.3).all(), "no triangle of it is turned over"
    lower, _ = halves(svc, [one])
    _, off, _ = trimesh.proximity.closest_point(lower, face.triangles_center)
    assert off.max() < 0.1


def test_the_face_is_made_of_near_even_triangles_not_slivers(svc):
    """
    Joining the outline's corners straight across is closed and exact and still a bad mesh: it lights in streaks and
    cannot be worked on afterwards. Half of its triangles had an angle under 15 degrees.
    """
    mesh = limb(16, 100)
    load(svc, mesh)
    one = curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(5.0, 2.0), 16), "none")
    made = svc._assembled(svc.current, planned(svc, [one]), 5.0, apart=False)
    new = made["source"] < 0
    shown = svc.preview_cuts([one])["cuts"][0]["face"]
    for tri in (made["vertices"][made["faces"][new]], np.array(shown["vertices"])[np.array(shown["faces"])]):
        angles = np.degrees(trimesh.triangles.angles(tri)).min(axis=1)
        assert np.median(angles) > 35 and np.mean(angles < 10) < 0.03


def test_the_face_shown_stays_small_however_many_joints_stand_on_it(svc):
    mesh = limb(30, 160, 7)
    load(svc, mesh)
    one = curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(6.0, 2.0), 30), "none")
    items = [joint("pin", 8.0 * i, 8.0 * k, diameter_mm=2.5, depth_mm=5) for i in range(-2, 3) for k in range(-2, 3)][:24]
    for count in (1, 8, 24):
        shown = svc.preview_cuts([dict(one, joint={"mode": "hand", "items": items[:count]})])["cuts"][0]
        assert len(shown["joints"]) == count and 100 < len(shown["face"]["faces"]) <= 4000


@pytest.mark.parametrize("seed", range(6))
def test_uneven_loops_on_rough_skin_anywhere_in_space(svc, seed):
    rng = np.random.default_rng(seed)
    mesh = limb(subdivisions=7)
    mesh.vertices += mesh.vertex_normals * rng.normal(0, 0.05, (len(mesh.vertices), 1))
    points = round_loop(mesh, [0, 0, 3], [0, 0, 1], saddle(rng.uniform(0, 4), rng.uniform(-2, 2)), 24, rng.uniform(0, 6))
    points = points[np.sort(rng.choice(24, 13, replace=False))][::rng.choice([1, -1])]
    place = trimesh.transformations.random_rotation_matrix(rng.random(3))
    place[:3, 3] = rng.uniform(-900, 900, 3)
    mesh.apply_transform(place)
    points = trimesh.transform_points(points, place)
    load(svc, mesh)
    one = curved(svc, points, "pin")
    assert edge_off(svc.preview_cuts([one])["cuts"][0], points) < 0.1
    change = expected_change(svc, [one])
    svc.make_cuts([one])
    pieces = parts_of(svc)
    assert len(pieces) == 2 and sum(p.volume for p in pieces) == pytest.approx(mesh.volume + change, rel=1e-9)


@pytest.mark.parametrize("unit, scale", [("cm", 10.0), ("in", 25.4)])
def test_every_unit_makes_the_same_curved_millimetres(svc, unit, scale):
    mesh = limb()
    points = round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(3.0, 1.0))
    load(svc, mesh)
    one = svc.preview_cuts([curved(svc, points, "pin")])["cuts"][0]
    small = mesh.copy()
    small.apply_scale(1 / scale)
    load(svc, small)
    two = svc.preview_cuts([curved(svc, points / scale, "pin", unit=unit)], unit)["cuts"][0]
    assert two["ok"] and two["area_mm2"] == pytest.approx(one["area_mm2"], rel=1e-5)
    for a, b in zip(one["joints"], two["joints"]):
        for key in ("u", "v", "diameter_mm", "depth_mm", "clearance_mm"):
            assert a[key] == pytest.approx(b[key], abs=1e-3)
        np.testing.assert_allclose(np.array(b["at"]) * scale, a["at"], atol=1e-3)


def test_a_coarse_model_follows_the_loop_too(svc):
    """A post of twelve triangles has no corners where the line runs: its sides are divided there, and stay flat."""
    post = trimesh.creation.box([20, 20, 80])
    load(svc, post)
    points = round_loop(post, [0, 0, 0], [0, 0, 1], saddle(3.0), 16)
    one = curved(svc, points, "pin")
    assert edge_off(svc.preview_cuts([one])["cuts"][0], points) < 0.1
    change = expected_change(svc, [one])
    lower, upper = halves(svc, [one])
    both = np.vstack([lower.bounds, upper.bounds])
    np.testing.assert_allclose([both.min(axis=0), both.max(axis=0)], post.bounds, atol=1e-9)
    svc.make_cuts([one])
    pieces = parts_of(svc)
    assert len(pieces) == 2 and sum(p.volume for p in pieces) == pytest.approx(post.volume + change, rel=1e-9)


# ------------------------------------------------------------------ together with the others
def figure_loops(fig):
    """A collar and a shoulder of the figure in tests/test_split_figure.py, both curved."""
    return (round_loop(fig, [0, 0, 155], [0, 0, 1], saddle(2.0, 1.0)),
            round_loop(fig, [30, 0, 140], [1, 0, 0], saddle(1.5, 1.0)))


def test_curved_and_straight_cuts_are_made_together_in_one_step(svc):
    fig = _figure("T")
    load(svc, fig)
    collar, shoulder = figure_loops(fig)
    cuts = [curved(svc, collar, "pin", "Collar"), WRIST, curved(svc, shoulder, "pin", "Shoulder"), WAIST]
    shown = svc.preview_cuts(cuts)
    assert [c["ok"] for c in shown["cuts"]] == [True] * 4, [c["problems"] for c in shown["cuts"]]
    assert ["face" in c for c in shown["cuts"]] == [True, False, True, False]
    assert [all("at" in j for j in c["joints"]) for c in shown["cuts"]] == [True, False, True, False]
    change = expected_change(svc, cuts)
    before = svc.current
    res = svc.make_cuts(cuts)
    pieces = parts_of(svc)
    assert res["made"]["parts"] == shown["parts"] == len(pieces)
    assert sum(p.volume for p in pieces) == pytest.approx(fig.volume + change, rel=1e-9)
    svc.undo()
    assert svc.current is before or svc.current.id == before.id
    np.testing.assert_array_equal(svc.current.mesh.vertices, fig.vertices)
    np.testing.assert_array_equal(svc.current.mesh.faces, fig.faces)


def test_the_order_of_curved_cuts_changes_nothing(svc):
    fig = _figure("T")
    load(svc, fig)
    collar, shoulder = figure_loops(fig)
    cuts = [curved(svc, collar, "pin", "Collar"), curved(svc, shoulder, "dowel", "Shoulder"), WRIST]
    got = []
    for order in ([0, 1, 2], [2, 1, 0]):
        svc.make_cuts([cuts[k] for k in order])
        got.append(sorted((round(p.volume, 6), *np.round(p.bounds.ravel(), 4)) for p in parts_of(svc)))
        svc.undo()
    np.testing.assert_allclose(got[0], got[1], atol=1e-4)


def test_a_straight_cut_is_untouched_by_a_curved_one_beside_it(svc):
    fig = _figure("T")
    load(svc, fig)
    alone = svc.preview_cuts([WRIST])["cuts"][0]
    collar, _ = figure_loops(fig)
    beside = svc.preview_cuts([curved(svc, collar, "pin", "Collar"), WRIST])["cuts"][1]
    assert beside["joints"][0]["shape"] == alone["joints"][0]["shape"] and beside["frame"] == alone["frame"]
    assert beside["area_mm2"] == alone["area_mm2"]


def test_a_posable_ball_on_a_straight_cut_is_measured_beside_a_curved_one(svc):
    fig = _figure("T")
    load(svc, fig)
    _, shoulder = figure_loops(fig)
    neck, arm = posable(NECK), curved(svc, shoulder, "pin", "Shoulder")
    alone = svc.check_motion([neck], "neck")["tilt"]["smallest_deg"]
    assert svc.check_motion([neck, arm], "neck")["tilt"]["smallest_deg"] == pytest.approx(alone, abs=5)
    res = svc.make_cuts([neck, arm])
    assert res["made"]["parts"] == 3 == len(parts_of(svc))


def test_the_savings_count_curved_cuts(svc):
    fig = _figure("T")
    load(svc, fig)
    _, shoulder = figure_loops(fig)
    assert svc.cuts_savings([curved(svc, shoulder, "pin")])["parts"] == 2


def test_colours_paint_and_texture_stay_where_they_were(svc):
    """On a coarse figure too, whose faces are divided for the line: every piece keeps its own face's."""
    fig = _figure("T")
    for mesh in (fig, trimesh.creation.box([20, 20, 80])):
        tri = mesh.triangles
        rgb = (np.arange(len(mesh.faces) * 3).reshape(-1, 3) * 7 % 255).astype(np.uint8)
        uv = (tri[:, :, [0, 2]] + 100) / 300
        load(svc, mesh, uv=uv.astype(np.float64), rgb=rgb)
        svc.reduce_colours(2)
        centre, axis = ([0, 0, 155], [0, 0, 1]) if mesh is fig else ([0, 0, 0], [0, 0, 1])
        one = curved(svc, round_loop(mesh, centre, axis, saddle(2.0)), "pin")
        st = svc.current
        made = svc._assembled(st, planned(svc, [one]), 5.0, apart=False)
        kept = made["source"] >= 0
        source = made["source"][kept]
        np.testing.assert_array_equal(made["face_values"]["rgb"][kept], st.rgb[source])
        assert len(np.unique(st.paint["slots"])) == 2
        np.testing.assert_array_equal(made["face_values"]["paint"][kept][:, 0], st.paint["slots"][source])
        placed = (made["vertices"][made["faces"][kept]][:, :, [0, 2]] + 100) / 300
        np.testing.assert_allclose(made["corner_uv"][kept], placed, atol=1e-6)
        far = np.abs(tri[:, :, 2] - centre[2]).min(axis=1) > 10
        whole = np.flatnonzero(far & (np.sign(tri[:, 0, 2] - centre[2]) == np.sign(tri[:, 2, 2] - centre[2])))
        assert set(whole) <= set(source), "what is away from the cut is all there"
        svc.make_cuts([one])
        assert len(svc.current.rgb) == len(svc.current.uv) == len(svc.current.paint["slots"]) == len(svc.current.mesh.faces)
        svc.undo()
        assert np.array_equal(svc.current.uv, st.uv) and np.array_equal(svc.current.rgb, st.rgb)


# ------------------------------------------------------------------ joints placed by hand
def test_joints_sent_back_as_shown_are_the_same_joints_on_a_curve(svc):
    mesh = limb(14)
    load(svc, mesh)
    points = round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(2.0, 1.0))
    for kind in KINDS[1:]:
        one = curved(svc, points, kind)
        first = svc.preview_cuts([one])["cuts"][0]
        assert first["ok"], first["problems"]
        items = [{k: v for k, v in j.items() if k not in ("shape", "limits", "ok", "at")} for j in first["joints"]]
        again = svc.preview_cuts([dict(one, joint={"mode": "hand", "items": items})])["cuts"][0]
        assert again["ok"], again["problems"]
        for a, b in zip(first["joints"], again["joints"]):
            np.testing.assert_allclose(a["shape"]["vertices"], b["shape"]["vertices"], atol=2e-4)
            np.testing.assert_allclose(a["at"], b["at"], atol=1e-4)
        with_at = [dict(i, at=j["at"]) for i, j in zip(items, first["joints"])]
        assert svc.preview_cuts([dict(one, joint={"mode": "hand", "items": with_at})])["cuts"][0] == again


def test_a_size_at_its_limit_fits_on_a_curve_and_one_past_it_does_not(svc):
    mesh = limb(16, 100)
    load(svc, mesh)
    one = curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(2.0)))

    def shown(kind, **kw):
        return svc.preview_cuts([dict(one, joint={"mode": "hand", "items": [joint(kind, 2, 1, **kw)]})])["cuts"][0]
    for kind, sizes in (("tab", dict(width_mm=8, thick_mm=5, depth_mm=6, angle_deg=20)),
                        ("pin", dict(diameter_mm=5, depth_mm=12))):
        first = shown(kind, **sizes)
        assert first["ok"], first["problems"]
        for key, (_, most) in first["joints"][0]["limits"].items():
            assert shown(kind, **{**sizes, key: most})["ok"], (kind, key)
            assert not shown(kind, **{**sizes, key: most + 0.3})["ok"], (kind, key)


# ------------------------------------------------------------------ cut_from_loop
def test_the_points_come_back_as_many_and_in_order_on_the_model(svc):
    mesh = limb()
    load(svc, mesh)
    points = round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(2.0), 14)
    clicked = points * [1.01, 1.01, 1]                   # as on a lighter drawing of it: a little off the skin
    got = svc.cut_from_loop(clicked.tolist())
    assert set(got) == {"success", "normal", "at", "loop", "notes"} and got["notes"] == []
    assert len(got["loop"]) == 14 and np.linalg.norm(np.array(got["loop"]) - clicked, axis=1).max() < 0.12
    _, off, _ = trimesh.proximity.closest_point(mesh, got["loop"])
    assert off.max() < 1e-9
    assert svc.cut_from_loop(got["loop"])["loop"] == got["loop"], "settled points stay where they are"


@pytest.mark.parametrize("backwards", [False, True])
def test_it_pulls_the_smaller_part_whichever_way_the_points_run(svc, backwards):
    mesh = limb()
    load(svc, mesh)
    points = round_loop(mesh, [0, 0, 15], [0, 0, 1], saddle(1.0))
    got = svc.cut_from_loop((points[::-1] if backwards else points).tolist())
    assert got["normal"][2] > 0.99 and abs(np.array(got["at"])[:2]).max() < 0.5 and 13 < got["at"][2] < 17


def test_an_assistant_can_give_the_loop_alone(svc):
    mesh = limb()
    load(svc, mesh)
    points = round_loop(mesh, [0, 0, 15], [0, 0, 1], saddle(1.0)).tolist()
    full, bare = curved(svc, points), {"id": "curve", "name": "Curve", "loop": points, "joint": {"mode": "auto", "kind": "tab"}}
    assert svc.preview_cuts([bare])["cuts"] == svc.preview_cuts([full])["cuts"]


def test_follow_the_crease_is_not_offered_and_asking_for_it_says_so(svc):
    """It was not reliable on soft seams, and a cut that is quietly in the wrong place is worse than none."""
    mesh = limb()
    load(svc, mesh)
    points = round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(2.0)).tolist()
    assert svc.loop_features() == {"success": True, "follow_crease": False}
    asked, plain = svc.cut_from_loop(points, True), svc.cut_from_loop(points)
    assert asked["loop"] == plain["loop"] and "not available" in asked["notes"][0]


def test_looking_at_a_loop_changes_nothing(svc):
    mesh = limb()
    load(svc, mesh)
    before, steps = svc.current, len(svc.history)
    one = curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(2.0)))
    svc.preview_cuts([one])
    assert svc.current is before and len(svc.history) == steps
    np.testing.assert_array_equal(svc.current.mesh.vertices, mesh.vertices)


# ------------------------------------------------------------------ refused, in words
@pytest.mark.parametrize("change, words", [
    (lambda p: p[:3], "at least 4 points"),
    (lambda p: np.repeat(p, 6, axis=0), "at most 60 points"),
    (lambda p: np.insert(p, 1, p[0] + [0, 0, 0.001], axis=0), "almost in the same place"),
    (lambda p: p + [0, 0, 60], "not on the model"),
    (lambda p: p * [1, 1, 8] - [0, 0, 28], "try two cuts"),
], ids=["few", "many", "close", "off the model", "steep"])
def test_a_loop_that_gives_no_cut_is_refused_in_words(svc, change, words):
    mesh = limb()
    load(svc, mesh)
    points = change(round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(2.0), 12))
    with pytest.raises(DrawCutError, match=words):
        svc.cut_from_loop(points.tolist())


@pytest.mark.parametrize("loop, words", [("round", "list of points"), ([[0, 0, 0], None, [0, 1, 0], [1, 1, 0]], "Point 2"),
                                         ([[0, 0, 0], [True, 0, 0], [0, 1, 0], [1, 1, 0]], "Point 2")])
def test_what_is_not_a_loop_is_refused_by_the_cuts_name(svc, loop, words):
    load(svc, limb(subdivisions=4))
    with pytest.raises(DrawCutError, match=words):
        svc.preview_cuts([dict(cut("Arm", [0, 0, 1], [0, 0, 0]), loop=loop)])


def test_a_loop_that_folds_back_says_try_two_cuts(svc):
    mesh = limb()
    load(svc, mesh)
    points = round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(0.5), 12)
    points[[3, 4]] = points[[4, 3]]
    with pytest.raises(DrawCutError, match="[Tt]ry two cuts"):
        svc.cut_from_loop(points.tolist())


def test_a_loop_that_goes_round_nothing_is_refused(svc):
    mesh = limb(20, 60)
    load(svc, mesh)
    a = np.arange(8) * np.pi / 4
    side = np.column_stack([np.full(8, 30.0), 4 * np.cos(a), 4 * np.sin(a)])
    place, ray, _ = mesh.ray.intersects_location(side, np.tile([-1.0, 0, 0], (8, 1)), multiple_hits=False)
    with pytest.raises(DrawCutError, match="round"):
        svc.cut_from_loop(place[np.argsort(ray)].tolist())


def test_a_part_held_elsewhere_is_said_and_the_second_loop_frees_it(svc):
    ring = trimesh.creation.torus(30, 6, major_sections=160, minor_sections=64)
    load(svc, ring)
    one, two = [curved(svc, round_loop(ring, [x, 0, 0], [0, 1, 0], saddle(1.0)), "none", name)
                for x, name in ((30, "Left"), (-30, "Right"))]
    assert [p["code"] for p in stops(svc, [one])] == ["still_joined"]
    with pytest.raises(DrawCutError, match="still joined"):
        svc.make_cuts([one])
    assert stops(svc, [one, two]) == []
    assert svc.make_cuts([one, two])["made"]["parts"] == 2 == len(parts_of(svc))


def test_a_model_open_at_the_loop_is_refused(svc):
    mesh = limb()
    centre = mesh.triangles_center
    gone = (np.abs(centre[:, 2] - 4) < 2) & (centre[:, 0] > 8)
    open_ = trimesh.Trimesh(mesh.vertices, mesh.faces[~gone], process=False)
    load(svc, open_)
    points = round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(0.5), 12)
    one = dict(cut("Arm", [0, 0, 1], [0, 0, 4]), loop=points.tolist())
    assert [p["code"] for p in stops(svc, [one])] == ["open"]


def test_a_curve_that_meets_another_cut_is_refused_on_both(svc):
    mesh = limb()
    load(svc, mesh)
    one = curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(4.0)), "none")
    flat = cut("Flat", [0, 0, 1], [0, 0, 6])
    other = curved(svc, round_loop(mesh, [0, 0, 5], [0, 0, 1], lambda a: -4.0 * np.cos(2 * a)), "none", "Other")
    for second in (flat, other):
        assert [p["code"] for p in stops(svc, [one, second])] == ["cuts_cross"] * 2
    clear = cut("Flat", [0, 0, 1], [0, 0, 20])
    assert stops(svc, [one, clear]) == []


def test_a_part_that_cannot_be_pulled_out_is_refused(svc):
    """A post under a lid that the same model holds over it: cut loose, it has nowhere to go."""
    post = M.Manifold.cylinder(40, 6, 6, 96)
    frame = (M.Manifold.cube((60, 20, 4)).translate((-30, -10, 42)) + M.Manifold.cube((4, 20, 50)).translate((-30, -10, -4))
             + M.Manifold.cube((60, 20, 4)).translate((-30, -10, -4)))
    mesh = from_manifold(post + frame)
    load(svc, mesh)
    points = round_loop(mesh, [0, 0, 25], [0, 0, 1], saddle(1.5))
    found = stops(svc, [curved(svc, points, "pin")])
    assert [p["code"] for p in found] == ["no_way_out"] and "pulling this part straight out" in found[0]["message"]


@pytest.mark.parametrize("radius, words", [(2.3, "with 1.2 mm of wall"), (3.6, "curves too much")])
def test_no_room_for_a_pin_is_said_by_what_takes_the_room(svc, radius, words):
    """The room a pad needs for its slope is never told as a wall the pin has to have."""
    mesh = limb(radius, 40)
    load(svc, mesh)
    for kind in ("pin", "snap"):
        found = stops(svc, [curved(svc, round_loop(mesh, [0, 0, 2], [0, 0, 1], saddle(radius * 0.5)), kind)])
        assert [p["code"] for p in found] == ["pin_edge"] and (words in found[0]["message"] or kind == "snap"), found
        assert not any(len(word.split(".")[-1]) > 2 for word in found[0]["message"].split() if word[0].isdigit())


@pytest.mark.parametrize("kind", ["ball", "posable"])
def test_a_ball_needs_a_flat_cut_and_says_so(svc, kind):
    mesh = limb()
    load(svc, mesh)
    found = stops(svc, [curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(2.0)), kind)])
    assert len(found) == 1 and "flat cut" in found[0]["message"] or "straight cut" in found[0]["message"]


def test_a_loop_is_never_for_the_whole_model(svc):
    mesh = limb()
    load(svc, mesh)
    one = dict(curved(svc, round_loop(mesh, [0, 0, 4], [0, 0, 1], saddle(2.0))), scope="all")
    with pytest.raises(DrawCutError, match="one limb"):
        svc.preview_cuts([one])


def test_letters_are_left_off_a_curved_cut_and_the_straight_ones_keep_theirs(svc):
    fig = _figure("T")
    load(svc, fig)
    collar, _ = figure_loops(fig)
    res = svc.make_cuts([curved(svc, collar, "pin", "Collar"), WAIST], labels=True)
    told = {c["name"]: c["labels"] for c in res["made"]["cuts"]}
    assert told == {"Collar": [], "Waist": ["A"]}, "no letter is used up unseen"
    assert len(parts_of(svc)) == 3


def test_the_curved_modules_do_not_know_the_window():
    for module in (FACE, LOOP):
        tree = list(ast.walk(ast.parse(inspect.getsource(module))))
        names = {a.name for n in tree if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module for n in tree if isinstance(n, ast.ImportFrom)}
        assert not {n for n in names if n and (n.split(".")[0] in ("app", "ui", "webview", "mcp_server") or "service" in n)}
