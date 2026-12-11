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
    with pytest.raises(SplitServiceError, match="overlap"):
        svc.split_figure(cuts)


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
