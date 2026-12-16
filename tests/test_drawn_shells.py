"""Cutting a model that is several shells pushed into each other: what belongs together stays together."""
import os
import sys

import manifold3d as M
import numpy as np
import pytest
import trimesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import drawn_cut as D  # noqa: E402
from engine import drawn_shells as DS  # noqa: E402
from engine import fit_plate as FP  # noqa: E402
from engine.draw_service import DrawCutError  # noqa: E402
from tests.test_draw_cuts import _figure, cut, from_manifold, load, svc  # noqa: E402, F401

LEFT = cut("Left shoulder", [-1, 0, 0], [-30, 0, 140], "pin")
RIGHT = cut("Right shoulder", [1, 0, 0], [30, 0, 140], "pin")


def shells(faces, count):
    e = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]]])
    return connected_components(coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(count, count)),
                                directed=False)[1][faces[:, 0]]


def joined(*solids, flipped=()):
    """The solids as one mesh, each a shell of its own; those in `flipped` facing inwards."""
    meshes = [from_manifold(s) for s in solids]
    return trimesh.util.concatenate([trimesh.Trimesh(m.vertices, m.faces[:, ::-1] if i in flipped else m.faces,
                                                     process=False) for i, m in enumerate(meshes)])


def capsule(a, b, r0, r1, n):
    a, b = np.array(a, float), np.array(b, float)
    length = np.linalg.norm(b - a)
    z = (b - a) / length
    x = np.cross(z, [0.3, 0.5, 0.8])
    x /= np.linalg.norm(x)
    m = M.Manifold.cylinder(length, r0, r1, n) + M.Manifold.sphere(r0, n) + M.Manifold.sphere(r1, n).translate((0, 0, length))
    return m.transform(np.column_stack([x, np.cross(z, x), z, a]))


def checked(svc, cuts):
    """
    The cuts made, and the rule held to: pieces of different shells that share space where they were
    never move apart. Returns how many parts there are, the same from the preview, the part numbers
    and what the rest of the app then finds.
    """
    shown = svc.preview_cuts(cuts)
    st, flat = svc.current, [dict(c, joint={"mode": "auto", "kind": "none"}) for c in cuts]
    planned = svc._planned(st, svc._drawn(flat), 1.0)
    before, after = (svc._assembled(st, planned, 5.0, apart=apart) for apart in (False, True))
    assert np.array_equal(before["faces"], after["faces"])
    F, V = before["faces"], before["vertices"]
    move, label = (after["vertices"] - V)[F[:, 0]], shells(F, len(V))
    of = shells(np.asarray(st.mesh.faces), len(st.mesh.vertices))
    pieces = []
    for k in np.unique(label):
        rows = np.flatnonzero(label == k)
        used, local = np.unique(F[rows], return_inverse=True)
        local = local.reshape(-1, 3)
        solid = M.Manifold(M.Mesh64(V[used], local.astype(np.uint64)))
        if solid.volume() < 0:
            solid = M.Manifold(M.Mesh64(V[used], np.ascontiguousarray(local[:, ::-1]).astype(np.uint64)))
        source = before["source"][rows]
        pieces.append((of[source[source >= 0][0]], solid, move[rows[0]], before["part"][rows[0]]))
    touching = 0
    for i, (shell, solid, went, part) in enumerate(pieces):
        for other, solid2, went2, part2 in pieces[:i]:
            if shell != other and (solid ^ solid2).volume() > 1e-3:
                touching += 1
                assert np.allclose(went, went2, atol=1e-9) and part == part2
    made = svc.make_cuts(cuts)
    found = len(svc._parts(svc.current)[0])
    assert shown["parts"] == made["made"]["parts"] == len(np.unique(after["part"])) == found
    return found, touching


def test_both_arms_cut_off_a_figure_in_shells_leave_the_rest_in_one_piece(svc):
    load(svc, _figure("T", shells=True))
    assert checked(svc, [LEFT, RIGHT]) == (3, 6)
    rows, lows, highs = svc._parts(svc.current)
    body = int(np.argmax(highs[:, 2] - lows[:, 2]))
    assert highs[body, 2] - lows[body, 2] == pytest.approx(188, abs=1), "the head, the body and both legs together"


def test_the_savings_of_a_figure_in_shells_are_those_of_the_same_figure_in_one(svc):
    """An arm's end inside the body is no overhang, and the legs are no parts of their own."""
    got = []
    for in_shells in (True, False):
        svc.clear()
        load(svc, _figure("T", shells=in_shells))
        got.append(svc.cuts_savings([LEFT, RIGHT]))
    assert got[0]["parts"] == got[1]["parts"] == 3
    for when in ("before", "after"):
        assert got[0][when]["support_cm3"] == pytest.approx(got[1][when]["support_cm3"], rel=0.03)


def random_figure(rng):
    n = int(rng.choice([12, 24, 40]))
    solids = [M.Manifold.cube((44, 28, 70), True) if rng.random() < 0.5 else M.Manifold.sphere(1, 48).scale((26, 18, 42))]
    limbs = []
    for _ in range(rng.integers(2, 6)):
        d = rng.normal(size=3)
        d /= np.linalg.norm(d)
        a, r = d * rng.uniform(5, 14), rng.uniform(5, 9)
        b = a + d * rng.uniform(55, 80)
        solids.append(capsule(a, b, r, r * rng.uniform(0.7, 1.2), n))
        limbs.append((b - d * rng.uniform(5, 22), d, r))
        if rng.random() < 0.6:
            d2 = d + rng.normal(size=3) * 0.35
            d2 /= np.linalg.norm(d2)
            e = b + d2 * rng.uniform(25, 50)
            solids.append(capsule(b, e, r * 0.9, r * 0.7, n))
            limbs.append(((b + e) / 2, d2, r))
    for _ in range(rng.integers(0, 4)):                  # eyes and buttons, some with a gap round them
        at, d, r = limbs[rng.integers(len(limbs))]
        s = rng.normal(size=3)
        s -= s @ d * d
        s /= np.linalg.norm(s)
        solids.append(M.Manifold.sphere(rng.uniform(1.5, 3), 12).translate(
            tuple(at + d * rng.uniform(-9, 9) + s * r * rng.uniform(0.5, 1.02))))
    order = rng.permutation(len(solids))
    return joined(*[solids[i] for i in order], flipped=set(np.flatnonzero(rng.random(len(solids)) < 0.15))), limbs


def test_shells_that_overlapped_with_no_cut_between_them_never_part_whatever_is_cut(svc):
    """Random figures of 3 to 14 shells, a few of them facing inwards, with 1 to 5 cuts."""
    rng = np.random.default_rng(8)
    made, touching = {}, 0
    for _ in range(60):
        svc.clear()
        figure, limbs = random_figure(rng)
        load(svc, figure)
        cuts = [cut(f"C{i}", limbs[i][1], limbs[i][0], str(rng.choice(["none", "pin", "tab"])))
                for i in rng.permutation(len(limbs))[:rng.integers(1, 6)]]
        while cuts:
            bad = {c["id"] for c in svc.preview_cuts(cuts)["cuts"] if not c["ok"]}
            if not bad:
                break
            cuts = [c for c in cuts if c["id"] not in bad]
        if cuts:
            touching += checked(svc, cuts)[1]
            made[len(cuts)] = made.get(len(cuts), 0) + 1
    assert sum(made.values()) >= 35 and max(made) >= 3 and touching > 150, "most of them were cut, and it was a test"


def test_a_shell_that_reaches_both_sides_of_a_cut_refuses_it_in_words(svc):
    """A forearm whose hand rests in the hip: cut at the elbow it would not come off, as if it were one surface."""
    body = M.Manifold.cube((40, 30, 100), True)
    arm = capsule((10, 0, 40), (50, 0, 40), 6, 6, 32)
    fore = capsule((50, 0, 40), (15, 0, -30), 6, 6, 32)
    load(svc, joined(body, arm, fore))
    elbow = cut("Elbow", [1, 0, 0], [34, 0, 40], "none")
    shown = svc.preview_cuts([elbow])
    (said,) = [p for p in shown["cuts"][0]["problems"] if p["level"] == "stop"]
    assert said["code"] == "still_joined" and "pieces that overlap" in said["message"] and "add another cut" in said["message"]
    with pytest.raises(DrawCutError, match="Elbow: This model is in pieces that overlap"):
        svc.make_cuts([elbow])
    wrist = cut("Wrist", [np.sqrt(0.2), 0, np.sqrt(0.8)], [32.5, 0, 5], "none")
    assert svc.preview_cuts([elbow, wrist])["parts"] == 2 == checked(svc, [elbow, wrist])[0]


def test_an_eye_facing_inwards_half_out_of_the_limb_refuses_the_cut_and_leaves_nothing_open(svc):
    """Its outline was taken for a hole in the cut face and crossed the limb's: the part came out open, unsaid."""
    load(svc, joined(M.Manifold.cylinder(80, 10, 10, 48), M.Manifold.sphere(3, 16).translate((10, 0, 40)), flipped={1}))
    shown = svc.preview_cuts([cut("Limb", [0, 0, 1], [0, 0, 41], "none")])["cuts"][0]
    assert not shown["ok"] and "run through each other" in shown["problems"][0]["message"]
    with pytest.raises(Exception, match="run through each other"):
        svc.split_figure([{"name": "Limb", "normal": [0, 0, 1], "at": [0, 0, 41], "joint": "none"}])
    svc.make_cuts([cut("Limb", [0, 0, 1], [0, 0, 55], "none")])
    assert svc.current.mesh.is_watertight and len(svc._parts(svc.current)[0]) == 2


@pytest.mark.parametrize("flipped", [(), (0,)])
def test_a_cut_through_the_end_of_a_limb_inside_the_body_is_refused_whichever_way_the_body_faces(svc, flipped):
    """The stub is inside the body and touches no skin of it, so it was moved out from where it was held."""
    body, arm = M.Manifold.cube((40, 40, 60), True), capsule((0, 0, 0), (60, 0, 0), 6, 6, 32)
    big = M.Manifold.cube((10, 90, 90), True).translate((0, 0, 100))          # an outline facing outwards, elsewhere
    load(svc, joined(body, arm, big, flipped=flipped))
    c = cut("Arm", [-1, 0, 0], [3, 0, 0], "none")
    said = svc.preview_cuts([c])["cuts"][0]["problems"]
    assert said and said[0]["level"] == "stop"
    with pytest.raises(Exception, match="overlap|inwards"):
        svc.split_figure([{"name": "Arm", "normal": c["normal"], "at": c["at"], "joint": "none"}])


def test_two_limbs_that_touch_between_their_cuts_are_not_torn_there(svc):
    """
    Two limbs leave the body side by side and share a sliver. One is cut above it and the other below: the
    seam crosses both cuts between two corners, and only its middle is on the halves that still touch.
    """
    a, b = M.Manifold.cube((20, 20, 100)), M.Manifold.cube((20, 20, 100)).translate((19.9, 0, 0))
    body = M.Manifold.cube((60, 20, 20)).translate((-5, 0, 95))
    load(svc, joined(a, b, body))
    one, two = cut("One", [0, 0, -1], [10, 10, 60], "none"), cut("Two", [0, 0, -1], [30, 10, 40], "none")
    for cuts in ([one, two], [two, one]):
        shown = svc.preview_cuts(cuts)
        assert all("pieces that overlap" in c["problems"][0]["message"] for c in shown["cuts"])
    with pytest.raises(DrawCutError, match="pieces that overlap"):
        svc.make_cuts([one, two])


def test_a_limb_that_faces_inwards_as_a_whole_is_told_to_be_repaired(svc):
    load(svc, joined(M.Manifold.cylinder(80, 10, 10, 48), M.Manifold.cube((90, 90, 6), True), flipped={0}))
    said = svc.preview_cuts([cut("Limb", [0, 0, 1], [0, 0, 41], "none")])["cuts"][0]["problems"]
    assert said and "faces inwards" in said[0]["message"] and "Run Repair" in said[0]["message"]


def test_blocks_that_only_stand_on_each_other_touch_wherever_their_corners_are():
    """Crossed planks: no corner of either is on the other. And one a tenth of a millimetre off does not touch."""
    for lift, touch in ((0.0, True), (0.1, False)):
        m = joined(M.Manifold.cube((60, 10, 5), True), M.Manifold.cube((10, 60, 5), True).translate((0, 0, 5 + lift)))
        shell = shells(m.faces, len(m.vertices))
        lows, highs = D.boxes_of(m.vertices, m.faces, shell, 2)
        pairs, points = DS.contacts(np.asarray(m.vertices), np.asarray(m.faces), shell, lows, highs, 60.0)
        assert (len(pairs) > 0) is touch
        assert np.allclose(points[:, 2], 2.5, atol=1e-3) and (shell[pairs[:, 0]] != shell[pairs[:, 1]]).all()


def test_an_eye_set_in_with_a_gap_goes_with_the_part_it_is_in(svc):
    limb = M.Manifold.cylinder(80, 10, 10, 48) - M.Manifold.sphere(4, 24).translate((10, 0, 60))
    eye = M.Manifold.sphere(3.8, 24).translate((10, 0, 60))
    load(svc, joined(limb, eye))
    svc.make_cuts([cut("Limb", [0, 0, 1], [0, 0, 40], "none")])
    _, lows, highs = svc._parts(svc.current)
    assert len(lows) == 2 and highs[:, 0].max() == pytest.approx(13.8, abs=0.1)
    assert lows[np.argmax(highs[:, 0]), 2] == pytest.approx(45, abs=1e-6), "the half that was moved"


def test_of_the_parts_left_standing_one_keeps_the_old_number(svc):
    """Both legs cut with the body going up: the two lower legs stay, and both were left with the number 0."""
    load(svc, _figure("T"))
    made = svc.make_cuts([cut("Left leg", [0, 0, 1], [-10.5, 0, 60]), cut("Right leg", [0, 0, 1], [10.5, 0, 60])])
    part = svc.current.part_of
    label = shells(np.asarray(svc.current.mesh.faces), len(svc.current.mesh.vertices))
    assert made["made"]["parts"] == 3 == len(np.unique(label)) == len(np.unique(part)) == len(svc._parts(svc.current)[0])
    assert (part == 0).any(), "and one of them has it"


def test_parts_are_told_apart_by_their_boxes_just_as_the_plate_tells_them():
    rng = np.random.default_rng(3)
    for _ in range(60):
        lows = rng.uniform(0, 100, (int(rng.integers(1, 60)), 3))
        highs = lows + rng.uniform(1, 25, lows.shape)
        assert [g.tolist() for g in DS.box_groups(lows, highs)] == FP.groups(lows, highs)
