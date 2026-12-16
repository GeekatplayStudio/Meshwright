"""
Splitting a figure (engine/split_auto.py, engine/split_service.py, cut.cut(near=...)):
the head, arms and legs found on simple capsule figures, each cut through its own limb
only, every part closed, one Undo for the whole split.
"""
import numpy as np
import pytest
import trimesh

manifold3d = pytest.importorskip("manifold3d")

from engine import cut as CUT  # noqa: E402
from engine import split_auto as S  # noqa: E402
from engine.service import MeshService  # noqa: E402
from engine.split_service import SplitServiceError  # noqa: E402

M = manifold3d


def _capsule(p, q, r, n=32):
    p, q = np.asarray(p, float), np.asarray(q, float)
    d = q - p
    length = float(np.linalg.norm(d))
    z = d / length
    a = np.cross([0, 0, 1], z)
    s, co = float(np.linalg.norm(a)), float(z[2])
    if s < 1e-9:
        R = np.eye(3) if co > 0 else np.diag([1.0, -1.0, -1.0])
    else:
        a /= s
        K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
        R = np.eye(3) + s * K + (1 - co) * K @ K
    body = M.Manifold.cylinder(length, r, r, n).transform(np.column_stack([R, p]))
    return body + M.Manifold.sphere(r, n).translate(p) + M.Manifold.sphere(r, n).translate(q)


def _figure(pose="down", segments=32, base=False, shells=False):
    """
    About 186 mm tall: a body, a head on a neck, two arms (hanging, out to the sides, or
    raised beside the head), two legs. `segments`: how coarse; `base`: standing on a disc;
    `shells`: the pieces overlapping as separate shells rather than joined into one.
    """
    n = segments
    parts = [M.Manifold.sphere(1, max(n, 12) * 3 // 2).scale((22, 13, 38)).translate((0, 0, 115)),
             M.Manifold.sphere(15, max(n, 12) * 3 // 2).translate((0, 0, 172)),
             _capsule((0, 0, 145), (0, 0, 160), 6, n)]
    if pose == "down":
        parts += [_capsule((-22, 0, 140), (-30, 0, 85), 6, n), _capsule((22, 0, 140), (30, 0, 85), 6, n)]
    elif pose == "up":
        parts += [_capsule((-18, 0, 140), (-24, 0, 192), 5, n), _capsule((18, 0, 140), (24, 0, 192), 5, n)]
    else:
        parts += [_capsule((-18, 0, 140), (-75, 0, 140), 6, n), _capsule((18, 0, 140), (75, 0, 140), 6, n)]
    parts += [_capsule((-10, 0, 90), (-12, 0, 8), 9, n), _capsule((10, 0, 90), (12, 0, 8), 9, n)]
    if base:
        parts = [p.translate((0, 0, 4)) for p in parts] + [M.Manifold.cylinder(4, 40, 40, 64)]
    if shells:
        meshes = [p.to_mesh() for p in parts]
        return trimesh.util.concatenate([trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3],
                                                         np.asarray(m.tri_verts), process=False) for m in meshes])
    whole = parts[0]
    for p in parts[1:]:
        whole = whole + p
    mesh = whole.to_mesh()
    return trimesh.Trimesh(np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts), process=False)


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    s = MeshService(log=lambda m, level="info": None, autosave=False)
    yield s
    s.close()


@pytest.mark.parametrize("pose", ["down", "T"])
def test_the_head_arms_and_legs_are_found(pose):
    fig = _figure(pose)
    found = S.suggest(fig.vertices, fig.faces)
    names = sorted(c["name"] for c in found["cuts"])
    assert names == ["Arm (left)", "Arm (right)", "Head", "Leg (left)", "Leg (right)"]
    assert found["parts"] == 6 and found["note"] == ""
    by = {c["name"]: c for c in found["cuts"]}
    assert by["Head"]["normal"] == [0, 0, 1] and 145 < by["Head"]["at"][2] < 160, "through the neck"
    assert by["Leg (left)"]["joint"] == "pin" and by["Head"]["joint"] == "ball"
    assert by["Arm (left)"]["at"][0] < 0 < by["Arm (right)"]["at"][0]
    for leg in ("Leg (left)", "Leg (right)"):
        assert by[leg]["normal"] == [0, 0, -1] and 60 < by[leg]["at"][2] < 90, "below the hips"


@pytest.mark.parametrize("pose", ["down", "T"])
def test_each_cut_goes_through_its_own_limb_only_and_leaves_two_closed_parts(pose):
    fig = _figure(pose)
    for c in S.suggest(fig.vertices, fig.faces)["cuts"]:
        at = np.array(c["at"])
        out = CUT.cut(fig.vertices, fig.faces, at, c["normal"], keep="both", gap=5.0, near=at)
        whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
        pieces = whole.split(only_watertight=False)
        assert whole.is_watertight and whole.is_winding_consistent, c["name"]
        assert len(pieces) == 2 and out["info"]["loops"] == 1, c["name"]
        assert sum(p.volume for p in pieces) == pytest.approx(fig.volume, rel=1e-6)


def test_a_plane_through_three_places_cuts_only_the_one_nearest_the_point():
    fig = _figure("down")
    at = np.array([-28.0, 0.0, 100.0])                     # on the left arm, beside the body
    out = CUT.cut(fig.vertices, fig.faces, at, [0, 0, -1], keep="both", gap=5.0, near=at)
    assert out["info"]["places"] == 3, "the arm, the body and the other arm"
    pieces = sorted(trimesh.Trimesh(out["vertices"], out["faces"], process=False).split(only_watertight=False),
                    key=lambda p: p.volume)
    assert len(pieces) == 2 and pieces[0].bounds[1][0] < -20, "only the left forearm comes off"
    everywhere = CUT.cut(fig.vertices, fig.faces, at, [0, 0, -1], keep="both", gap=5.0)
    assert everywhere["info"]["loops"] == 3


def test_a_part_joined_to_both_sides_is_refused():
    ring = trimesh.creation.torus(major_radius=30, minor_radius=6)
    with pytest.raises(CUT.CutError, match="does not free this part"):
        CUT.cut(ring.vertices, ring.faces, [30, 0, 0], [0, 1, 0], keep="both", gap=5.0, near=[30, 0, 0])


def test_a_ball_with_nothing_to_split_says_so():
    ball = trimesh.creation.icosphere(subdivisions=3, radius=30)
    found = S.suggest(ball.vertices, ball.faces)
    assert found["cuts"] == [] and "Cut it by hand" in found["note"]


def test_the_service_splits_the_figure_with_joints_in_one_undo(svc):
    fig = _figure("T")
    svc.file_path = "figure.stl"
    svc._commit(fig, "load", guard=False)
    found = svc.figure_cuts()
    assert found["success"] and found["parts"] == 6
    assert all(c["offset_mm"] > 0 and c["diameter_mm"] > 0 for c in found["cuts"])
    res = svc.split_figure(found["cuts"])
    assert res["success"] and res["split"]["parts"] == 6
    joints = {c["name"]: c["joint"] for c in res["split"]["cuts"]}
    assert joints["Head"] == "ball" and joints["Leg (left)"] == "pin"
    assert all(c.get("count", 0) >= 1 for c in res["split"]["cuts"]), "every cut got its join"
    mesh = svc.current.mesh
    pieces = mesh.split(only_watertight=False)
    assert len(pieces) == 6 and all(p.is_watertight and p.volume > 0 for p in pieces)
    assert len(svc.parts_overview()["parts"]) == 6, "each part can get its own printer"
    svc.undo()
    assert len(svc.current.mesh.faces) == len(fig.faces)


def test_the_service_cuts_one_limb_with_at_and_names_a_failed_cut(svc):
    fig = _figure("down")
    svc.file_path = "figure.stl"
    svc._commit(fig, "load", guard=False)
    arm = next(c for c in svc.figure_cuts()["cuts"] if c["name"] == "Arm (left)")
    res = svc.cut_plane(arm["normal"], arm["offset_mm"], "both", 5.0, {"kind": "ball"}, None, arm["at"])
    assert res["success"] and res["cut"]["places"] == 3 and res["cut"]["outlines"] == 1
    svc.undo()
    bad = dict(arm, name="Arm (left)", at=[0, 0, 300], joint="none")
    with pytest.raises(SplitServiceError):
        svc.split_figure([dict(arm, normal=[0, 0, 0])])
    with pytest.raises(SplitServiceError, match="choose no join"):
        svc.split_figure([dict(arm, joint="glue")])
    with pytest.raises(SplitServiceError, match=r"^Arm \(left\): The cut plane misses the model"):
        svc.split_figure([bad])                       # the plane goes through `at`: above the head


# ------------------------------------------------------------------ the second engineer's cases
def _load(svc, mesh):
    svc.file_path = "figure.stl"
    svc._commit(mesh, "load", guard=False)


def test_arms_hanging_beside_the_body_are_parts_of_their_own(svc):
    """A forearm cut off beside the body sits inside the body's box, and is still its own part."""
    _load(svc, _figure("down"))
    res = svc.split_figure(svc.figure_cuts()["cuts"])
    assert len(svc.current.mesh.split(only_watertight=False)) == 6
    assert svc.parts_overview()["count"] == 6 == res["split"]["parts"]


def test_a_hollow_limb_is_cut_with_its_inner_wall():
    outer = _capsule((0, 0, 0), (0, 0, 100), 10)
    inner = M.Manifold.cylinder(90, 7, 7, 32).translate((0, 0, 5))
    m = (outer - inner).to_mesh()
    tube = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), process=False)
    out = CUT.cut(tube.vertices, tube.faces, [0, 0, 50], [0, 0, 1], keep="both", gap=5.0, near=[10, 0, 50])
    ring = np.pi * (10 ** 2 - 7 ** 2)
    assert out["info"]["cap_area"][0] == pytest.approx(ring, rel=0.03), "a ring, not a disc over the hollow"
    whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
    assert whole.is_watertight and whole.volume == pytest.approx(tube.volume, rel=1e-6)


def test_overlapping_shells_are_refused_in_words(svc):
    _load(svc, _figure("T", shells=True))
    cuts = svc.figure_cuts()["cuts"]
    assert cuts, "the shells fill as one figure"
    neck = {"name": "Neck", "normal": [0, 0, 1], "at": [0, 0, 150], "joint": "none"}      # where neck and body overlap
    with pytest.raises(SplitServiceError, match="overlap"):
        svc.split_figure([neck])


@pytest.mark.parametrize("segments", [8, 12])
def test_a_coarse_figure_is_cut_through_each_limb_only(segments):
    fig = _figure("T", segments=segments)
    for c in S.suggest(fig.vertices, fig.faces)["cuts"]:
        at = np.array(c["at"])
        out = CUT.cut(fig.vertices, fig.faces, at, c["normal"], keep="both", gap=5.0, near=at)
        pieces = trimesh.Trimesh(out["vertices"], out["faces"], process=False).split(only_watertight=False)
        assert len(pieces) == 2 and out["info"]["loops"] == 1, (segments, c["name"])


def test_raised_arms_are_arms_and_do_not_drag_the_head_along(svc):
    fig = _figure("up")
    _load(svc, fig)
    found = svc.figure_cuts()
    names = sorted(c["name"] for c in found["cuts"])
    assert names.count("Head") <= 1 and "Arm (left)" in names and "Arm (right)" in names
    head = next(c for c in found["cuts"] if c["name"] == "Head")
    v = np.asarray(fig.vertices)
    top = v[np.abs(v[:, 0]) < 5][:, 2].max()          # the head's own top: the hands reach higher
    svc.split_figure([dict(c, joint="none") for c in found["cuts"]])
    pieces = svc.current.mesh.split(only_watertight=False)
    head_piece = max(pieces, key=lambda p: p.bounds[1][2] if abs(p.centroid[0]) < 5 else -1)
    assert head_piece.bounds[1][2] == pytest.approx(top + 5.0, abs=0.01), "the head moved once, by the gap"
    assert head["normal"] == [0, 0, 1]


def test_a_figure_on_a_base_gets_its_head_at_the_neck():
    fig = _figure("down", base=True)
    cuts = S.suggest(fig.vertices, fig.faces)["cuts"]
    head = [c for c in cuts if c["kind"] == "Head"]
    assert len(head) == 1 and 145 < head[0]["at"][2] < 165


def test_a_figure_lying_down_is_told_to_stand_up():
    fig = _figure("T")
    fig.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    found = S.suggest(fig.vertices, fig.faces)
    names = [c["name"] for c in found["cuts"]]
    assert len(names) == len(set(names)), "each cut has a name of its own"
    if not any(c["kind"] in ("Head", "Leg") for c in found["cuts"]):
        assert "lying down" in found["note"]


# ------------------------------------------------------------------ arms hanging close to the body
def _hugging(gap, angle=0.0, turn=0.0, bridge=None, k=2.0, n=32, fist=None, feet=12, hip=10, leg=9, hips=None):
    """
    A figure 372 mm tall (at k=2) whose arms hang `gap` mm from the torso where it is
    widest, from a bar across the shoulders. Its grid cubes are about 3.3 mm, so the grid
    cannot see a 1-3 mm gap. `angle`: arms held that many degrees out from the body;
    `turn`: the figure turned that many degrees about the vertical; `bridge`: a lump
    joining arm and torso at that height (as at k=1), like an elbow resting on the waist;
    `fist`: a ball that wide (radius, as at k=1) for a hand, its inner side in line with the arm's;
    `feet`, `hip`: how far out from the middle the feet and the tops of the legs are, and `leg`
    how thick the legs are (radius); `hips`: a wide pelvis, that far out to each side; all as at k=1.
    Returns (mesh, the torso's half sizes and centre).
    """
    x = 27 * k + gap                  # the arm's centre: the torso's side (22k), the gap, its radius (5k)
    parts = [M.Manifold.sphere(1, n * 3 // 2).scale((22 * k, 13 * k, 38 * k)).translate((0, 0, 115 * k)),
             M.Manifold.sphere(15 * k, n * 3 // 2).translate((0, 0, 172 * k)),
             _capsule((0, 0, 145 * k), (0, 0, 160 * k), 6 * k, n),
             _capsule((-hip * k, 0, 90 * k), (-feet * k, 0, 8 * k), leg * k, n),
             _capsule((hip * k, 0, 90 * k), (feet * k, 0, 8 * k), leg * k, n)]
    if hips is not None:
        parts.append(M.Manifold.sphere(1, n * 3 // 2).scale((hips * k, 14 * k, 14 * k)).translate((0, 0, 70 * k)))
    tilt = np.radians(angle)
    for sx in (-1, 1):
        top = np.array([sx * x, 0.0, 140 * k])
        hand = top + 60 * k * np.array([sx * np.sin(tilt), 0.0, -np.cos(tilt)])
        parts += [_capsule((0, 0, 140 * k), top, 5.5 * k, n), _capsule(top, hand, 5 * k, n)]
        if bridge is not None:
            parts.append(M.Manifold.sphere(3.5 * k, n).translate((sx * (22 * k + gap / 2), 0, bridge * k)))
        if fist is not None:
            parts.append(M.Manifold.sphere(fist * k, n).translate(hand + [sx * (fist - 5) * k, 0, 0]))
    whole = parts[0]
    for p in parts[1:]:
        whole = whole + p
    m = whole.to_mesh()
    mesh = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), process=False)
    if turn:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(np.radians(turn), [0, 0, 1]))
    return mesh, (np.array([22 * k, 13 * k, 38 * k]), np.array([0.0, 0.0, 115 * k]))


def _arms(fig):
    return [c for c in S.suggest(fig.vertices, fig.faces)["cuts"] if c["kind"] == "Arm"]


def _level_only(monkeypatch, fig):
    """The arm cuts as 2.16 made them: level, where the grid sees the arm join the body."""
    with monkeypatch.context() as m:
        m.setattr(S, "_slanted", lambda *a, **kw: None)
        return _arms(fig)


# (scale, gap): figures from 372 to 450 mm tall, arms 1-2 mm from the chest. On each, the
# grid misses the gap on one side, where its cube centres happen to fall either side of it,
# and sees it on the other. A 2.5-3 mm gap it sees at these sizes.
MISSED = [(2.0, 1.0), (2.0, 1.5), (2.5, 1.0), (2.5, 2.0), (3.0, 2.0)]


def _paired(monkeypatch, fig):
    """Each arm's cut as 2.16 made it (level) beside the cut made now, by name."""
    level = {c["name"]: c for c in _level_only(monkeypatch, fig)}
    now = {c["name"]: c for c in _arms(fig)}
    assert sorted(level) == sorted(now)
    return [(level[name], now[name]) for name in sorted(now)]


def _missed(level, k):
    """Whether the level cut is more than an arm's width (10k) below the bar under the shoulders."""
    return level["at"][2] < (140 - 5.5) * k - 10 * k


@pytest.mark.parametrize("k, gap", MISSED)
def test_with_level_cuts_only_an_arm_close_to_the_body_is_cut_well_below_the_shoulder(monkeypatch, k, gap):
    """What the slanted cut fixes: the grid runs the arm into the chest, 60-110 mm below the shoulder."""
    lows = [lv for lv, _ in _paired(monkeypatch, _hugging(gap, k=k)[0]) if _missed(lv, k)]
    assert lows and all(lv["at"][2] < 140 * k - 60 for lv in lows)


@pytest.mark.parametrize("k, gap", MISSED)
def test_an_arm_the_grid_runs_into_the_chest_is_cut_at_the_shoulder_and_the_rest_as_before(monkeypatch, k, gap):
    for level, now in _paired(monkeypatch, _hugging(gap, k=k)[0]):
        if not _missed(level, k):
            assert now == level, "the grid saw the gap: the level cut at the armpit stays"
            continue
        n, at = np.array(now["normal"]), np.array(now["at"])
        out = np.sign(at[0])
        assert n[0] * out > 0.99 and abs(n[2]) < 0.05, "along the hanging arm, facing out toward it"
        assert 22 * k < abs(at[0]) < 22 * k + gap, "in the gap: beside the torso, short of the arm"
        assert at[2] == pytest.approx(140 * k, abs=3.0), "at the shoulder, where the arm meets the body"


@pytest.mark.parametrize("k, gap", MISSED)
def test_a_slanted_cut_takes_the_whole_arm_in_one_closed_part_and_leaves_the_torso_whole(k, gap):
    fig, (half, centre) = _hugging(gap, k=k)
    v = np.asarray(fig.vertices)
    on_torso = np.abs((((v - centre) / half) ** 2).sum(axis=1) - 1) < 1e-6
    torso_faces = np.flatnonzero(on_torso[fig.faces].all(axis=1))
    assert len(torso_faces) > 100
    slanted = [c for c in _arms(fig) if abs(c["normal"][2]) < 0.5]
    assert slanted
    for c in slanted:
        at = np.array(c["at"])
        out = CUT.cut(fig.vertices, fig.faces, at, c["normal"], keep="both", gap=5.0, near=at)
        whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
        assert whole.is_watertight and whole.is_winding_consistent, c["name"]
        assert out["info"]["loops"] == 1 and len(whole.split(only_watertight=False)) == 2, c["name"]
        assert sum(p.volume for p in whole.split(only_watertight=False)) == pytest.approx(fig.volume, rel=1e-6)
        part, source = out["part"], out["source"]
        moved = np.isin(source, torso_faces) & (part == 1)
        assert not moved.any(), f"{c['name']}: every torso face stays with the body"
        arm = trimesh.Trimesh(out["vertices"], out["faces"][part == 1], process=False)
        arm.remove_unreferenced_vertices()
        assert len(arm.split(only_watertight=False)) == 1, "the arm is one part"
        assert arm.bounds[0][2] < 80 * k and arm.bounds[1][2] > 142 * k, "from the hand to over the shoulder"


def test_legs_standing_wider_than_the_shoulders_are_still_found():
    """
    The slanted plane runs the model's whole height and reaches the leg, and the hanging hand
    joins the thigh in the grid: dropping every find beyond the plane joined to the arm lost a
    leg here. Only finds lying along the arm itself go.
    """
    fig, _ = _hugging(1.5, k=2.0, feet=50, hip=8, leg=8)     # feet 100 mm out, shoulders 66 mm
    cuts = S.suggest(fig.vertices, fig.faces)["cuts"]
    assert any(c["kind"] == "Arm" and abs(c["normal"][2]) < 0.5 for c in cuts), "a slanted arm"
    assert sorted(c["name"] for c in cuts if c["kind"] == "Leg") == ["Leg (left)", "Leg (right)"]


@pytest.mark.parametrize("case", [dict(gap=0.0), dict(gap=-2.0), dict(gap=3.0, bridge=110)],
                         ids=["touching", "pressed in", "elbow resting on the waist"])
def test_an_arm_touching_the_body_is_cut_as_before(monkeypatch, case):
    fig, _ = _hugging(**case)
    assert _arms(fig) == _level_only(monkeypatch, fig)


def test_the_figures_that_split_well_before_are_cut_exactly_as_before(monkeypatch):
    """Including arms 3-16 mm from the body, which the grid sees: their level cut is at the armpit."""
    hugging = [_hugging(gap)[0] for gap in (3.0, 5.0, 8.0, 12.0, 16.0)]
    for fig in [_figure("down"), _figure("T"), _figure("up"), _figure("down", base=True)] + hugging:
        before = _level_only(monkeypatch, fig)
        with monkeypatch.context() as m:
            m.setattr(S, "_slanted", lambda *a, **kw: None)
            level = S.suggest(fig.vertices, fig.faces)
        assert _arms(fig) == before and S.suggest(fig.vertices, fig.faces) == level


def test_an_arm_held_out_a_little_gets_a_plane_tilted_along_it():
    fig, _ = _hugging(1.0, angle=8, k=1.0)
    for c in _arms(fig):
        n = np.array(c["normal"])
        arm = np.array([np.sign(c["at"][0]) * np.sin(np.radians(8)), 0, -np.cos(np.radians(8))])
        assert abs(n @ arm) < 0.03 and n[2] > 0.1, "square to the arm, so tipped up 8 degrees"
        at = np.array(c["at"])
        out = CUT.cut(fig.vertices, fig.faces, at, n, keep="both", gap=5.0, near=at)
        assert len(trimesh.Trimesh(out["vertices"], out["faces"], process=False).split(only_watertight=False)) == 2


def test_an_arm_found_twice_is_cut_once_when_a_slanted_cut_takes_it_whole():
    """Turned 35 degrees, the grid sees the right arm as two pieces either side of the chest."""
    fig, _ = _hugging(1.0, turn=35, k=1.0)
    cuts = S.suggest(fig.vertices, fig.faces)["cuts"]
    assert sorted(c["name"] for c in cuts) == ["Arm (left)", "Arm (right)", "Head", "Leg (left)", "Leg (right)"]
    for c in cuts:
        at = np.array(c["at"])
        out = CUT.cut(fig.vertices, fig.faces, at, c["normal"], keep="both", gap=5.0, near=at)
        assert len(trimesh.Trimesh(out["vertices"], out["faces"], process=False).split(only_watertight=False)) == 2


def test_the_service_splits_a_figure_with_hugging_arms_at_the_shoulders_in_one_undo(svc):
    fig, _ = _hugging(1.0, k=2.5)
    _load(svc, fig)
    found = svc.figure_cuts()
    arms = [c for c in found["cuts"] if c["kind"] == "Arm"]
    assert len(arms) == 2 and any(abs(c["normal"][2]) < 0.05 for c in arms), "one slanted"
    res = svc.split_figure(found["cuts"])
    assert res["split"]["parts"] == 6
    assert {c["name"]: c["joint"] for c in res["split"]["cuts"]}["Arm (left)"] == "ball"
    pieces = svc.current.mesh.split(only_watertight=False)
    assert len(pieces) == 6 and all(p.is_watertight and p.volume > 0 for p in pieces)
    svc.undo()
    assert len(svc.current.mesh.faces) == len(fig.faces)


def test_a_fist_wider_than_the_arm_is_not_taken_for_the_shoulder(monkeypatch):
    fig, _ = _hugging(1.0, k=2.5, fist=7.0)
    pairs = _paired(monkeypatch, fig)
    assert any(_missed(level, 2.5) for level, _ in pairs)
    for level, now in pairs:
        if _missed(level, 2.5):
            assert abs(now["normal"][2]) < 0.05 and now["at"][2] == pytest.approx(350.0, abs=3.0), now["name"]


# ------------------------------------------------------------------ posable balls
def test_a_figure_split_with_posable_balls(svc):
    svc.file_path = "figure.stl"
    fig = _figure("T")
    svc._commit(fig, "load", guard=False)
    found = svc.figure_cuts()["cuts"]
    assert all(c["joint"] != "posable" for c in found), "what is suggested is what was suggested before"
    cuts = [dict(c, joint="posable" if c["kind"] in ("head", "arm") else "pin") for c in found]
    res = svc.split_figure(cuts)
    assert res["split"]["parts"] == 6 == svc.parts_overview()["count"]
    pieces = svc.current.mesh.split(only_watertight=False)
    assert len(pieces) == 6 and all(p.is_watertight and p.is_winding_consistent and p.volume > 0 for p in pieces)
    solids = [_solid(p) for p in pieces]
    assert max((solids[i] ^ solids[k]).volume() for i in range(6) for k in range(i + 1, 6)) == 0
    for row, asked in zip(res["split"]["cuts"], cuts):
        assert row["joint"] == asked["joint"]
        if row["joint"] == "posable":
            assert 4 <= row["ball_diameter_mm"] <= 16 and row["clearance_mm"] == 0.15 and row["tilt_deg"] > 0
    svc.undo()
    assert np.array_equal(svc.current.mesh.vertices, fig.vertices)


def _solid(p):
    return M.Manifold(M.Mesh64(np.asarray(p.vertices, np.float64), np.asarray(p.faces, np.uint64)))


def test_a_posable_split_is_the_joint_a_drawn_cut_makes(svc):
    """Two ways to the same joint: the flat cut of cut.py, and the several-cuts-at-once of drawn_cut.py."""
    svc.file_path = "figure.stl"
    svc._commit(_figure("T"), "load", guard=False)
    n, at = [1.0, 0.0, 0.0], [30.0, 0.0, 140.0]
    svc.split_figure([{"name": "Arm", "normal": n, "at": at, "joint": "posable"}])
    split = sorted(p.volume for p in svc.current.mesh.split(only_watertight=False))
    svc.undo()
    svc.make_cuts([{"id": "a", "name": "Arm", "normal": n, "at": at, "scope": "limb",
                    "joint": {"mode": "auto", "kind": "posable", "fit": "hold"}}])
    drawn = sorted(p.volume for p in svc.current.mesh.split(only_watertight=False))
    np.testing.assert_allclose(split, drawn, rtol=1e-6)


def test_a_posable_ball_that_does_not_fit_refuses_the_split_naming_the_limb(svc):
    svc.file_path = "figure.stl"
    thin = _figure("T")
    thin.apply_scale(0.4)
    svc._commit(thin, "load", guard=False)
    before = svc.current
    with pytest.raises(SplitServiceError, match=r"^Arm: This cut is too narrow for a posable ball.*Nothing was changed\.$"):
        svc.split_figure([{"name": "Arm", "normal": [1, 0, 0], "at": [12.0, 0, 56.0], "joint": "posable"}])
    assert svc.current is before


def test_a_posable_split_keeps_texture_and_colour_where_they_were(svc):
    svc.file_path = "figure.stl"
    fig = _figure("T")
    uv = ((fig.vertices[fig.faces][:, :, [0, 2]] + 100) / 300).astype(np.float32)
    rgb = np.random.default_rng(0).integers(0, 255, (len(fig.faces), 3)).astype(np.uint8)
    svc._commit(fig, "load", guard=False, uv=uv, rgb=rgb)
    svc.split_figure([{"name": "Arm", "normal": [1, 0, 0], "at": [30.0, 0, 140.0], "joint": "posable"},
                      {"name": "Head", "normal": [0, 0, 1], "at": [0, 0, 155.0], "joint": "posable"}])
    st = svc.current
    body = np.flatnonzero(st.part_of == 0)               # the one part that has not been moved
    t = st.mesh.vertices[st.mesh.faces[body]]
    # Only faces still on the figure's own surface can be judged: the hollow's and the ball's are
    # new, many, and never had a place in the texture.
    _, off, face = trimesh.proximity.closest_point(fig, t.mean(axis=1))
    corners = trimesh.proximity.closest_point(fig, t.reshape(-1, 3))[1].reshape(-1, 3).max(axis=1)
    normal = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    size = np.linalg.norm(normal, axis=1)
    facing = (normal * fig.face_normals[face]).sum(axis=1) > 0.999 * size
    old = (off < 1e-5) & (corners < 1e-5) & facing & (size > 1e-9)
    assert old.sum() > 0.5 * len(fig.faces)
    assert np.abs(st.uv[body][old] - (t[old][:, :, [0, 2]] + 100) / 300).max() < 1e-5
    assert np.array_equal(st.rgb[body][old], rgb[face[old]])
    assert len(st.rgb) == len(st.uv) == len(st.mesh.faces)


def test_twin_legs_are_told_the_same_tilt_whichever_was_cut_off_first(svc):
    """Measured with every limb off: the second leg used to be measured with the first already out of its way."""
    svc.file_path = "figure.stl"
    svc._commit(_figure("T"), "load", guard=False)
    found = svc.figure_cuts()["cuts"]
    split = svc.split_figure([dict(c, joint="posable") for c in found])["split"]["cuts"]
    svc.undo()
    made = svc.make_cuts([{"id": c["name"], "name": c["name"], "normal": c["normal"], "at": c["at"], "scope": "limb",
                           "joint": {"mode": "auto", "kind": "posable", "fit": "hold"}} for c in found])["made"]["cuts"]
    legs = [r["tilt"] for r in split if r["name"].startswith("Leg")]
    assert len(legs) == 2 and legs[0] == legs[1] and legs[0]["smallest_deg"] < 10 < 40 < legs[0]["largest_deg"]
    for a, b in zip(split, made):
        assert a["tilt"] == b["tilt"] and a["tilt_deg"] == a["tilt"]["smallest_deg"], "and as Draw cuts measures it"


def test_a_gap_kept_from_a_test_strip_is_used_by_the_cut_card_and_a_split_figure(svc, monkeypatch):
    from engine import my_printers

    monkeypatch.setattr(my_printers, "joint_clearance", lambda printer, kind:
                        {"pin": 0.4, "ball": 0.35}.get(kind) if printer == "creality|k1" else None)
    svc._panel_printer = "creality|k1"

    def clearance(**given):
        return svc._connector_spec(given)["clearance"]
    assert clearance(kind="pin") == 0.4
    assert clearance(kind="dowel") == 0.2, "none kept: the usual"
    assert clearance(kind="pin", clearance_mm=0.1) == 0.1 and clearance(kind="pin", clearance_mm=0) == 0.0
    svc._panel_printer = ""
    assert clearance(kind="pin") == 0.2
    assert clearance(kind="pin", printer_id="creality|k1") == 0.4, "the printer chosen in the window"


# ------------------------------------------------------------------ every cut offered works
def _share(fig, c):
    """How much of the figure the cut `c` takes off, made for real; None when it is refused."""
    at = np.array(c["at"])
    try:
        out = CUT.cut(fig.vertices, fig.faces, at, c["normal"], keep="both", gap=0.0, near=at)
    except CUT.CutError:
        return None
    t = out["vertices"][out["faces"]] - at
    each = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2]))
    return float(each[out["part"] == 1].sum() / each.sum())


def _with_strut(z, r, k=1.0):
    """Arms 8 mm clear of the body, the left one held to it by a strut thinner than the grid can see."""
    fig = _hugging(8.0, k=k)[0]
    m = _capsule((-(27 * k + 8), 0, z), (0, 0, z), r, 12).to_mesh()
    rod = trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), process=False)
    return trimesh.boolean.union([fig, rod])


WORKS = {
    "a lump from arm to waist": lambda: _hugging(3.0, k=2.0, bridge=100)[0],
    "a lump, the gap too narrow to see": lambda: _hugging(1.0, k=2.5, bridge=100)[0],
    "hands resting on the thighs": lambda: _hugging(3.0, k=2.5, bridge=85)[0],
    "hips as wide as the hands": lambda: _wide_hips(),
    "hips wider than the hands": lambda: _wide_hips(33),
    "arms out, on a base": lambda: _figure("T", base=True),
    "arms down, on a base": lambda: _figure("down", base=True),
    "arms up, on a base": lambda: _figure("up", base=True),
    "separate pieces, arms out": lambda: _figure("T", shells=True),
    "separate pieces, arms down": lambda: _figure("down", shells=True),
    "a strut": lambda: _with_strut(110.37, 0.7),
    "a strut the cut would run along": lambda: _with_strut(100.37, 0.7),
}


@pytest.mark.parametrize("which", WORKS)
def test_every_cut_offered_works_and_takes_off_a_limb_not_the_body(which):
    fig = WORKS[which]()
    found = S.suggest(fig.vertices, fig.faces)
    assert found["cuts"]
    shares = {c["name"]: _share(fig, c) for c in found["cuts"]}
    assert all(v is not None and 0 < v < 0.2 for v in shares.values()), shares


@pytest.mark.parametrize("which", WORKS)
def test_the_cuts_offered_can_all_be_made_together(svc, which):
    fig = WORKS[which]()
    _load(svc, fig)
    before = len(fig.split(only_watertight=False))
    cuts = [dict(c, joint="none") for c in svc.figure_cuts()["cuts"]]
    svc.split_figure(cuts)
    assert len(svc.current.mesh.split(only_watertight=False)) == before + len(cuts)


def _wide_hips(hips=27):
    """Hips that reach out under the hanging hands (27), or past them, holding them (33)."""
    return _hugging(2.0, k=2.0, hip=8, hips=hips)[0]


def _names(found):
    return [c["name"] for c in found["cuts"]]


def test_an_arm_joined_to_the_waist_by_a_lump_is_cut_below_the_lump():
    fig = _hugging(3.0, k=2.0, bridge=100)[0]
    found = S.suggest(fig.vertices, fig.faces)
    arms = [c for c in found["cuts"] if c["kind"] == "Arm"]
    assert [c["name"] for c in arms] == ["Arm (left)", "Arm (right)"] and found["note"] == ""
    assert all(c["at"][2] < 200 for c in arms), "the lump is at 200"


@pytest.mark.parametrize("z", [90.37, 110.37])
def test_an_arm_held_by_a_strut_is_cut_just_below_the_strut(z):
    fig = _with_strut(z, 0.4)
    by = {c["name"]: c for c in S.suggest(fig.vertices, fig.faces)["cuts"]}
    assert z - 5 < by["Arm (left)"]["at"][2] < z, "as much of the arm as one cut can free"
    assert by["Arm (right)"]["at"][2] > 125, "the free arm is still cut at the shoulder"


def test_a_cut_that_takes_the_body_does_not_push_out_the_one_that_works():
    """With hips this wide the biggest 'arm' found is everything but the hand; the arm's own cut came second."""
    fig = _wide_hips()
    by = {c["name"]: c for c in S.suggest(fig.vertices, fig.faces)["cuts"]}
    assert {"Arm (left)", "Arm (right)"} <= set(by)
    for arm in ("Arm (left)", "Arm (right)"):
        assert _share(fig, by[arm]) < 0.05, arm


def test_a_figure_with_arms_out_on_a_base_has_its_head_cut_at_the_neck_not_the_ankle():
    fig = _figure("T", base=True)
    by = {c["name"]: c for c in S.suggest(fig.vertices, fig.faces)["cuts"]}
    assert 145 < by["Head"]["at"][2] < 165
    assert by["Arm (left)"]["at"][0] < 0 < by["Arm (right)"]["at"][0]


def test_each_leg_is_cut_off_alone_where_the_legs_run_together_higher_up():
    """With a hole in the head the grid's finds shift, and the 'left leg' cut took both legs off."""
    fig = _hugging(1.0, k=2.5)[0]
    v = np.asarray(fig.vertices)
    f = np.asarray(fig.faces)
    f = f[v[f][:, :, 2].max(axis=1) < v[:, 2].max() - 6]
    legs = [c for c in S.suggest(v, f)["cuts"] if c["kind"] == "Leg"]
    assert len(legs) == 2
    for c in legs:
        out = CUT.cut(v, f, c["at"], c["normal"], keep="both", near=c["at"])
        part = trimesh.Trimesh(out["vertices"], out["faces"][out["part"] == 1], process=True)
        assert part.bounds[0][0] * part.bounds[1][0] > 0, "all of it on one side of the middle"


def test_a_limb_no_cut_can_free_is_left_out_and_named():
    fig = _hugging(3.0, k=2.5, bridge=85)[0]               # each hand rests on its thigh
    found = S.suggest(fig.vertices, fig.faces)
    assert _names(found) == ["Head", "Leg (left)", "Leg (right)"]
    assert "left arm" in found["note"] and "right arm" in found["note"] and "Draw cuts" in found["note"]


def test_a_hand_on_the_hip_comes_off_by_hand_as_the_note_says(svc):
    """Draw cuts, a cut at every place where it is joined: at the shoulder, and between hand and thigh."""
    fig = _hugging(3.0, k=2.5, bridge=85)[0]
    _load(svc, fig)
    svc.make_cuts([{"name": "shoulder", "normal": [0, 0, -1], "at": [-70, 0, 329]},
                   {"name": "hand", "normal": [-1, 0, 0], "at": [-56.5, 0, 212.5]}])
    assert len(svc.current.mesh.split(only_watertight=False)) == 2


def test_legs_on_a_base_are_found_once_the_base_is_cut_off_as_the_note_says():
    fig = _figure("down", base=True)
    note = S.suggest(fig.vertices, fig.faces)["note"]
    assert "left leg" in note and "cut the base off first" in note
    out = CUT.cut(fig.vertices, fig.faces, [0, 0, 8], [0, 0, 1], keep="above")
    assert {"Leg (left)", "Leg (right)"} <= set(_names(S.suggest(out["vertices"], out["faces"])))


def test_overlapping_pieces_are_said_to_need_joining_first():
    fig = _figure("down", shells=True)
    found = S.suggest(fig.vertices, fig.faces)
    assert "Head" not in _names(found)
    assert "The head is left on" in found["note"] and "Weld pieces" in found["note"]


def test_a_separate_body_nearest_the_cut_itself_stays_with_the_rest():
    """
    The cut's outline belongs to both sides, so a separate piece nearest to it is a tie, and the
    cut leaves it below. The proof looked past the outline to the limb's ends, and said "body".
    """
    limb = trimesh.creation.box((10, 10, 100))
    limb.apply_translation((0, 0, 50))
    body = trimesh.creation.icosphere(subdivisions=3, radius=25)
    body.apply_translation((32, 0, 58))                    # beside the cut at 50, and nearer the limb's top than its foot
    fig = trimesh.util.concatenate([limb, body])
    V, F = np.asarray(fig.vertices, dtype=np.float64), np.asarray(fig.faces, dtype=np.int64)
    assert _share(fig, {"at": [0, 0, 50], "normal": [0, 0, 1]}) < 0.1, "the cut takes the limb's top half only"
    assert S._Proof(V, F, fig.volume)(np.array([0.0, 0.0, 1.0]), np.array([0.0, 0.0, 50.0]), 0.06, np.inf) == ""


def test_the_proof_gives_the_answer_the_cut_gives():
    """Planes through random places on figures that fail in every way: the proof, then the cut itself."""
    seen = set()
    for fig in (_hugging(3.0, k=2.0, bridge=100, n=16)[0], _figure("up", segments=12, base=True),
                _figure("up", segments=12, shells=True), _figure("T", segments=8, shells=True)):
        rng = np.random.default_rng(5)
        V, F = np.asarray(fig.vertices, dtype=np.float64), np.asarray(fig.faces, dtype=np.int64)
        inside, _, pitch, _ = S._grid(V, F)
        for _ in range(300):
            n = rng.normal(size=3)
            n = np.round(n / np.linalg.norm(n), 6)
            at = np.round(rng.dirichlet([1, 1, 1]) @ V[F[rng.integers(len(F))]], 6)
            got = S._Proof(V, F, inside.sum() * pitch ** 3)(n, at, 0.05, np.inf)     # any width
            try:
                out = CUT.cut(V, F, at, n, near=at)
                t = out["vertices"][out["faces"]] - at
                each = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2]))
                want = "body" if 1 - each[out["part"] == 1].sum() / each.sum() < 0.5 * 0.95 else ""
            except CUT.StillJoined:
                want = "joined"
            except CUT.Misses:
                want = "misses"
            except CUT.CutError:
                want = "overlap"
            assert got == want, (n, at)
            seen.add(got)
    assert {"", "joined", "body", "overlap"} <= seen, "every answer was asked for"


@pytest.mark.parametrize("pose", ["down", "T", "up"])
@pytest.mark.parametrize("extra", [{}, {"base": True}])
def test_the_head_is_cut_clear_of_the_shoulders(pose, extra):
    """A slice too low and the head took a thin rim of shoulder with it, too thin to print."""
    fig = _figure(pose, segments=48, **extra)
    head = next(c for c in S.suggest(fig.vertices, fig.faces)["cuts"] if c["name"] == "Head")
    section = fig.section([0, 0, 1], head["at"])
    loops = sorted((np.ptp(loop, axis=0).max() for loop in section.discrete), reverse=True)
    assert loops[0] < 12.6                               # the neck is 12 mm across


def test_the_head_is_still_found_where_only_the_lower_cut_works():
    fig = _figure("up", segments=48, shells=True)
    assert "Head" in [c["name"] for c in S.suggest(fig.vertices, fig.faces)["cuts"]]
