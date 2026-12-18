"""Suggest cuts (engine/cut_places.py, engine/suggested.py): the natural places, settled on the model itself."""
import numpy as np
import pytest
import trimesh

from engine import cut_places, split_auto
from engine import suggested as G
from engine.draw_service import DrawCutError
from engine.service import MeshService
from tests.test_draw_cuts import load
from tests.test_split_figure import _capsule, _figure, _hugging


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return MeshService()


def solid(m):
    m = m.to_mesh()
    return trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), process=False)


def suggest(svc, mesh, **how):
    load(svc, mesh)
    return svc.suggest_cuts(**how)


def named(found):
    return sorted(c["name"] for c in found["cuts"])


# ------------------------------------------------------------------ what is found
@pytest.mark.parametrize("pose, arms", [("T", ["Arm (left)", "Arm (right)"]), ("up", ["Arm (left)", "Arm (right)"]),
                                        ("down", [])])
@pytest.mark.parametrize("base", [False, True])
def test_a_figure_gets_its_head_arms_and_legs_and_its_base_and_no_more(svc, pose, arms, base):
    found = suggest(svc, _figure(pose, base=base))
    assert named(found) == sorted(arms + ["Head", "Leg (left)", "Leg (right)"] + ["Base"] * base)
    assert found["parts"] == len(found["cuts"]) + 1


def test_the_legs_of_a_figure_on_a_base_come_off_because_the_base_does(svc):
    """Each leg is held at both ends until the base is cut: the finder looks at the model without it."""
    found = {c["name"]: c for c in suggest(svc, _figure("T", base=True))["cuts"]}
    assert found["Base"]["scope"] == "main" and found["Base"]["normal"] == [0.0, 0.0, -1.0]
    assert 4.0 < found["Base"]["at"][2] < 6.0                   # the disc is 4 mm thick: over it, not through it
    assert found["Leg (left)"]["scope"] == "limb" and found["Leg (left)"]["at"][0] < 0
    made = svc.make_cuts(list(found.values()))["made"]
    assert made["parts"] == 7 and svc.current.mesh.is_watertight


def test_arms_that_hang_against_the_body_are_found(svc):
    assert {"Arm (left)", "Arm (right)"} <= set(named(suggest(svc, _hugging(1.0)[0])))


def test_what_is_not_a_figure_is_named_by_where_it_is(svc):
    """A body with eight legs and a tail: nothing on it is called a head or an arm."""
    import manifold3d as M

    body = M.Manifold.sphere(30, 64).scale((1, 1, 0.7)).translate((0, 0, 50))
    for k in range(8):
        a = np.radians(22.5 + 45 * k)
        out = np.array([np.cos(a), np.sin(a), 0.0])
        body += _capsule(24 * out + [0, 0, 45], 70 * out + [0, 0, 5], 5)
    found = suggest(svc, solid(body))
    assert len(found["cuts"]) == 8
    assert not any(c["name"].startswith(("Head", "Arm", "Waist")) for c in found["cuts"])
    assert len(set(named(found))) == 8                          # every name its own


@pytest.mark.parametrize("shape", [trimesh.creation.icosphere(4, 30), trimesh.creation.box([60, 40, 30])])
def test_a_shape_with_nothing_narrow_gets_none_and_is_told_what_to_do(svc, shape):
    found = suggest(svc, shape)
    assert found["success"] and found["cuts"] == [] and found["parts"] == 1
    assert "Use Draw a cut or Draw a curved cut" in found["notes"][0]


def test_a_plate_with_something_clear_above_it(svc):
    """Nothing stands on the plate, so there is no middle of it to cut at: it was not a number, and all was refused."""
    plate = trimesh.creation.cylinder(30, 4).apply_translation([0, 0, 2])
    ball = trimesh.creation.icosphere(3, 12).apply_translation([0, 0, 30])
    found = suggest(svc, trimesh.util.concatenate([plate, ball]))
    assert found["success"] and "Base" not in named(found)


def test_a_large_head_is_a_head_and_not_a_waist(svc):
    import manifold3d as M

    toy = M.Manifold.cylinder(4, 40, 40, 96) + M.Manifold.sphere(1, 64).scale((24, 18, 30)).translate((0, 0, 46))
    toy += M.Manifold.sphere(22, 64).translate((0, 0, 96)) + _capsule((0, 0, 69), (0, 0, 84), 6)
    for x in (-11, 11):
        toy += _capsule((x, 0, 3), (x, 0, 24), 6)
    found = {c["name"]: c for c in suggest(svc, solid(toy), posable=True)["cuts"]}
    assert found["Head"]["joint"]["kind"] == "posable"


def test_a_leg_is_not_cut_again_at_the_knee():
    inside = split_auto._grid(np.asarray(_figure("T").vertices, float), _figure("T").faces)[0]
    legs = [c for c in cut_places.find(inside) if c.n[2] < -0.7]
    assert len(legs) == 2


def test_a_straight_cut_is_taken_where_a_slanted_one_is_no_better():
    figure = _figure("T")
    head = next(c for c in cut_places.find(split_auto._grid(np.asarray(figure.vertices, float), figure.faces)[0])
                if c.n[2] > 0.5)
    assert np.allclose(head.n, [0, 0, 1])


def test_a_base_is_wide_and_low_and_stops_at_once():
    flat = np.zeros((40, 40, 60), bool)
    flat[:, :, 1:6] = True
    flat[15:25, 15:25, 6:58] = True
    assert cut_places.base_top(flat) == 6
    cone = np.zeros((40, 40, 60), bool)                         # a mound, with no top to cut along
    for z in range(1, 50):
        r = (50 - z) * 0.4
        x, y = np.ogrid[:40, :40]
        cone[:, :, z] = (x - 20) ** 2 + (y - 20) ** 2 < r * r
    assert cut_places.base_top(cone) is None


# ------------------------------------------------------------------ settled on the model
@pytest.mark.parametrize("posable", [False, True])
def test_what_is_suggested_can_all_be_made_as_it_is(svc, posable):
    figure = _figure("T", base=True)
    found = suggest(svc, figure, posable=posable)
    shown = svc.preview_cuts(found["cuts"])
    assert all(c["ok"] for c in shown["cuts"]) and shown["parts"] == found["parts"]
    made = svc.make_cuts(found["cuts"])["made"]
    assert made["parts"] == found["parts"] and svc.current.mesh.is_watertight
    svc.undo()
    assert np.array_equal(svc.current.mesh.faces, figure.faces)


def test_the_joint_is_the_one_that_fits(svc):
    kinds = {c["name"]: c["joint"]["kind"] for c in suggest(svc, _figure("T"))["cuts"]}
    assert set(kinds.values()) == {"tab"}
    small = _figure("T")
    small.apply_scale(0.25)                                     # 46 mm tall: arms 3 mm thick
    found = suggest(svc, small)
    kinds = {c["name"]: c["joint"]["kind"] for c in found["cuts"]}
    assert kinds["Arm (left)"] == kinds["Arm (right)"] == "none"
    assert "Arm (left)" in found["notes"][0] and "gluing" in found["notes"][0]


def test_posable_balls_only_where_asked_for_and_where_they_fit(svc):
    found = {c["name"]: c["joint"] for c in suggest(svc, _figure("T", base=True), posable=True)["cuts"]}
    assert found["Arm (left)"] == {"mode": "auto", "kind": "posable", "fit": "hold"}
    assert found["Base"]["kind"] != "posable"


def test_the_unit_changes_the_joints_and_not_the_places(svc):
    small = _figure("T")
    small.apply_scale(0.1)                                      # the same figure, in centimetres
    cm = suggest(svc, small, scale_unit="cm")["cuts"]
    mm = suggest(svc, _figure("T"))["cuts"]
    assert [(c["name"], c["joint"]) for c in cm] == [(c["name"], c["joint"]) for c in mm]
    assert np.allclose([c["at"] for c in cm], np.array([c["at"] for c in mm]) / 10, atol=0.02)


def fake(problems):
    """A planner that finds `problems`(cut) wrong: [(code, joint_id)]."""
    class Face:
        area = 10.0

    def planned(asked):
        return {"rows": [{"cut": c, "section": Face(), "problems": [
            {"code": code, "joint_id": joint, "level": "stop", "message": ""} for code, joint in problems(c)]} for c in asked],
            "parts": len(asked) + 1}
    return planned


def places(*names, others=0):
    up = np.array([0.0, 0.0, 1.0])
    return {"pitch": 1.0, "rows": [{"name": n, "share": 0.1, "scope": "limb", "planes": [
        (up, np.array([0.0, 0.0, 10.0 * k + j]), 10.0) for j in range(1 + others)]} for k, n in enumerate(names)]}


def test_a_place_that_does_not_work_is_moved_and_then_left_out():
    tried = []

    def problems(c):
        if c["name"] == "Head":
            tried.append((c["at"][2], c["scope"]))
            return [("still_joined", None)]
        return []
    cuts, parts, notes = G.fitted(places("Head", "Tail", others=1), fake(problems))
    assert [c["name"] for c in cuts] == ["Tail"] and parts == 2
    assert tried == [(0.0, "limb"), (1.0, "limb"), (0.8, "limb"), (-0.8, "limb"), (0.0, "main"),
                     (0.0, "all")]
    assert notes == ["Head: no single cut worked there. Draw one cut at each place it is joined, or a curved cut of your own."]


def test_a_cut_through_the_hair_as_well_is_not_refused_for_being_wider_than_the_neck():
    """A head held by its hair too: a cut through everything there is wider than the neck the grid saw, as it has
    to be. Three of 63 real figures lost their head cut so (decora girl, old gardener; 2026-12-17)."""
    class Face:
        def __init__(self, area):
            self.area = area

    def planned(asked):
        told = fake(lambda c: [("still_joined", None)] if c["scope"] == "limb" else [])(asked)
        for row in told["rows"]:
            row["section"] = Face(10.0 if row["cut"]["scope"] == "limb" else 60.0)
        return told
    cuts, parts, notes = G.fitted(places("Head"), planned)
    assert [(c["name"], c["scope"]) for c in cuts] == [("Head", "main")] and parts == 2 and notes == []

    def wide(asked):                                     # the way it goes through the neck alone, too wide, still is
        told = fake(lambda c: [])(asked)
        for row in told["rows"]:
            row["section"] = Face(60.0)
        return told
    assert G.fitted(places("Head"), wide)[0][0]["scope"] == "main"

    # Lower down, a cut through everything as wide slices through a coat or a bag; above a raised arm, the head.
    low = places("Leg")
    low["rows"][0]["planes"] = [(-n, at, area) for n, at, area in low["rows"][0]["planes"]]
    assert G.fitted(low, planned)[0] == []
    assert G.fitted(places("Arm (left)"), planned)[0] == []


def test_of_two_that_cross_the_better_one_stays():
    def planned(asked):
        return fake(lambda c: [("cuts_cross", None)] if len(asked) == 2 else [])(asked)
    cuts, _, _ = G.fitted(places("Head", "Tail"), planned)
    assert [c["name"] for c in cuts] == ["Head"]


def test_numbers_only_where_several_are_left_and_crumbs_are_said():
    def planned(asked):
        told = fake(lambda c: [("still_joined", None)] if c["id"] == "s02" else [])(asked)
        return dict(told, parts=told["parts"] + 3 * bool(asked))
    cuts, parts, notes = G.fitted(places("Leg (left) 1", "Leg (left) 2", "Side"), planned)
    assert [c["name"] for c in cuts] == ["Leg (left)", "Side"] and parts == 6
    assert len(notes) == 1 and notes[0].startswith("3 small bits come off as well. If")


def test_a_ball_that_cannot_be_made_gives_way_to_a_tab():
    """What only making it tells: a suggestion that Make then refuses is worse than a plain tab."""
    found = {"pitch": 1.0, "rows": places("Head", "Tail")["rows"]}
    cuts, _, _ = G.fitted(found, fake(lambda c: []), 1.0, True, lambda told: told["cut"]["name"] == "Head")
    assert [c["joint"]["kind"] for c in cuts] == ["tab", "tab"]


def test_a_base_never_gives_way_to_what_stands_on_it():
    def planned(asked):
        both = len(asked) == 3
        return fake(lambda c: [("cuts_cross", None)] * (2 if c["name"] == "Base" else 1) if both else [])(asked)
    found = places("Base", "Leg (left)", "Leg (right)")
    found["rows"][0]["scope"] = "all"
    cuts, _, _ = G.fitted(found, planned)
    assert [c["name"] for c in cuts] == ["Base", "Leg (left)"]


def test_the_one_that_crosses_most_gives_way_not_all_it_crosses():
    def planned(asked):
        names = [c["name"] for c in asked]
        meets = {"Bag": ["Arm", "Leg"], "Arm": ["Bag"], "Leg": ["Bag"]}
        return fake(lambda c: [("cuts_cross", None) for other in meets.get(c["name"], []) if other in names])(asked)
    cuts, _, _ = G.fitted(places("Bag", "Arm", "Leg"), planned)
    assert [c["name"] for c in cuts] == ["Arm", "Leg"]


def test_where_some_never_work_the_others_are_still_given():
    """Many places that fail at every try used up the turns, and then nothing at all was suggested."""
    def planned(asked):
        bad = [c["name"] for c in asked if c["name"].startswith("Bad")]
        return fake(lambda c: [("cuts_cross", None)] if c["name"] in bad and len(bad) > 1 else
                    [("still_joined", None)] if c["name"] in bad else
                    [("tab_narrow", None)] if c["joint"]["kind"] == "tab" else [])(asked)
    cuts, _, _ = G.fitted(places("Head", *(f"Bad {k}" for k in range(8)), "Tail", others=5), planned)
    assert [(c["name"], c["joint"]["kind"]) for c in cuts] == [("Head", "pin"), ("Tail", "pin")]


def test_a_part_held_between_two_joints_loses_one_of_them():
    def planned(asked):
        held = asked and all(c["joint"]["kind"] != "none" for c in asked) and asked[0]["joint"]["kind"] == "tab"
        return fake(lambda c: [("other", None)] if held and c["joint"]["kind"] != "none" else [])(asked)
    cuts, _, _ = G.fitted(places("Head", "Leg"), planned)
    assert [c["joint"]["kind"] for c in cuts] == ["tab", "none"]


def test_a_joint_that_does_not_fit_gives_way_to_the_next_and_the_place_stays():
    wrong = {"tab": [("tab_narrow", None)], "pin": [("pin_deep", "j1")]}
    cuts, _, notes = G.fitted(places("Head"), fake(lambda c: wrong.get(c["joint"]["kind"], [])))
    assert cuts[0]["joint"]["kind"] == "none" and cuts[0]["at"] == [0.0, 0.0, 0.0]
    assert notes == ["Head: no joint fits there, so it is for gluing. A larger model leaves room for one."]


def test_a_cut_far_wider_than_the_grid_saw_goes_through_something_else():
    cuts, _, _ = G.fitted(places("Head"), fake(lambda c: []), unit=0.1)         # 10 mm², where 0.1 was expected
    assert cuts == []


# ------------------------------------------------------------------ small bits stay on
def rough(hollow=False):
    """A figure on a base with twelve stones that stand higher than where the base is cut, and a tassel hanging low."""
    import manifold3d as M

    base = M.Manifold.cylinder(4, 30, 30, 96).translate((0, 0, 0))
    body = M.Manifold.sphere(14, 64).translate((0, 0, 40))
    legs = [M.Manifold.cylinder(34, 4, 4, 48).translate((x, 0, 3.5)) for x in (-7, 7)]
    tassel = M.Manifold.cylinder(30, 0.8, 0.8, 24).translate((0, 11, 5.0))
    out = base + body + legs[0] + legs[1] + tassel
    if hollow:
        for x in (-7, 7):
            out -= M.Manifold.cylinder(20, 2.5, 2.5, 32).translate((x, 0, 2))
    for k in range(12):
        a = np.radians(30 * k + 10)
        out += M.Manifold.sphere(1.5, 16).translate((24 * np.cos(a), 24 * np.sin(a), 4.5))
    return solid(out)


def across(scope, z=5.2):
    return {"id": "b", "name": "Base", "normal": [0, 0, -1], "at": [7, 0, z], "scope": scope,
            "joint": {"mode": "auto", "kind": "none"}}


@pytest.mark.parametrize("hollow", [False, True])
def test_a_cut_over_a_rough_base_leaves_the_stones_on_it(svc, hollow):
    load(svc, rough(hollow))
    whole = svc.current.mesh.volume
    assert svc.preview_cuts([across("all")])["parts"] > 12
    told = svc.preview_cuts([across("main")])
    assert told["parts"] == 2 and told["cuts"][0]["ok"], told
    assert len(told["cuts"][0]["outline"]) == (4 if hollow else 2)          # both legs, and their hollows
    assert svc.make_cuts([across("main")])["made"]["parts"] == 2
    pieces = svc.current.mesh.split(only_watertight=False)
    assert svc.current.mesh.is_watertight and abs(svc.current.mesh.volume - whole) < 1e-3 * whole
    assert len(pieces) == 2
    low = min(pieces, key=lambda p: p.bounds[0][2])
    assert np.ptp(low.bounds[:, 2]) > 5.9                                   # the stones are whole, on the base


@pytest.mark.parametrize("way", [1, -1])
def test_a_cut_in_a_flat_top_parts_what_stands_on_it(svc, way):
    """The faces of the top lie in the plane: the block below them was taken for nothing, and the cut refused."""
    import manifold3d as M

    tower = M.Manifold.cube((60, 60, 8), True).translate((0, 0, 4)) + M.Manifold.cube((30, 30, 60), True).translate((0, 0, 38))
    for x in (-24, 24):
        tower += M.Manifold.cylinder(3, 1.5, 1.5, 24).translate((x, 24, 8))
    load(svc, solid(tower))
    cut = dict(across("main", 8.0), at=[0, 0, 8.0], normal=[0, 0, way])
    told = svc.preview_cuts([cut])
    assert told["parts"] == 2 and told["cuts"][0]["ok"], told["cuts"][0]["problems"]
    assert told["cuts"][0]["area_mm2"] == pytest.approx(900)
    assert svc.preview_cuts([dict(cut, scope="all")])["parts"] == 4


def test_pieces_pushed_into_each_other_count_as_one_part(svc):
    """A figure, its base and its stones as shells of their own: each foot inside the base is small alone."""
    pieces = [trimesh.creation.cylinder(30, 4, sections=64).apply_translation([0, 0, 2]),
              trimesh.creation.icosphere(3, 14).apply_translation([0, 0, 40])]
    pieces += [trimesh.creation.cylinder(4, 34, sections=32).apply_translation([x, 0, 19.5]) for x in (-7, 7)]
    for k in range(12):
        a = np.radians(30 * k + 10)
        pieces.append(trimesh.creation.icosphere(2, 1.5).apply_translation([24 * np.cos(a), 24 * np.sin(a), 4.4]))
    load(svc, trimesh.util.concatenate(pieces))
    told = svc.preview_cuts([across("main")])
    assert told["parts"] == 2 and told["cuts"][0]["ok"], told["cuts"][0]["problems"]
    assert svc.preview_cuts([across("all")])["parts"] > 12
    found = svc.suggest_cuts()
    assert found["parts"] == len(found["cuts"]) + 1 and "Base" in named(found)


def test_a_base_that_only_comes_off_in_bits_is_not_suggested():
    found = places("Base", "Tail")
    found["rows"][0]["scope"] = "all"
    cuts, _, _ = G.fitted(found, fake(lambda c: [("misses", None)] if c["scope"] == "main" else []))
    assert [c["name"] for c in cuts] == ["Tail"]


def test_where_every_part_is_worth_having_it_is_the_cut_through_everything(svc):
    load(svc, _figure("T", base=True))
    one, two = (svc.preview_cuts([across(s, 5.0)])["cuts"][0] for s in ("main", "all"))
    assert one["area_mm2"] == two["area_mm2"] > 0 and one["ok"] == two["ok"]


@pytest.mark.parametrize("z", [4.0, 6.0])
def test_a_cut_that_only_takes_off_small_bits_says_so(svc, z):
    """Also where the plane lies on the flat top they stand on, and no face is crossed."""
    box = trimesh.creation.box([60, 60, 4]).apply_translation([0, 0, 2])
    import manifold3d as M

    pegs = M.Manifold(M.Mesh(np.asarray(box.vertices, np.float32), np.asarray(box.faces, np.uint32)))
    for x in (-20, 20):
        pegs += M.Manifold.cylinder(4, 1.5, 1.5, 24).translate((x, 0, 4))
    load(svc, solid(pegs))
    cut = dict(across("main", z), at=[20, 0, z])
    told = svc.preview_cuts([cut])["cuts"][0]
    assert not told["ok"] and "only takes off small bits" in told["problems"][0]["message"]
    assert svc.preview_cuts([dict(cut, scope="all")])["parts"] == 3


def test_the_base_of_a_rough_model_is_suggested_without_its_stones(svc):
    found = suggest(svc, rough())
    base = next(c for c in found["cuts"] if c["name"] == "Base")
    assert base["scope"] == "main" and found["parts"] == len(found["cuts"]) + 1
    assert svc.make_cuts(found["cuts"])["made"]["parts"] == found["parts"]


# ------------------------------------------------------------------ the call
def test_it_changes_nothing_and_asks_the_grid_once(svc, monkeypatch):
    load(svc, _figure("T"))
    step, times = svc.current.id, []
    monkeypatch.setattr(G, "places", lambda *a, was=G.places: times.append(1) or was(*a))
    svc.suggest_cuts()
    svc.suggest_cuts(posable=True)
    assert svc.current.id == step and times == [1]


def test_no_model_and_an_open_one_are_said(svc):
    with pytest.raises(Exception, match="(?i)open a model|no model|load"):
        svc.suggest_cuts()
    figure = _figure("T")
    figure.update_faces(np.arange(len(figure.faces)) != 5)
    assert "Repair it first" in suggest(svc, figure)["notes"][-1]
    sheet = trimesh.Trimesh([[0, 0, 0], [10, 0, 0], [0, 10, 0.1]], [[0, 1, 2]], process=False)
    load(svc, sheet)
    with pytest.raises(DrawCutError, match="too thin or too open"):
        svc.suggest_cuts()


# ------------------------------------------------------------------ the grid it starts from
def test_a_ray_that_slips_past_a_surface_does_not_join_the_head_to_the_body():
    """At this size one ray met the head's edge just so, and its column ran on from the chest to the head."""
    figure = _figure("up", base=True)
    inside = split_auto._grid(np.asarray(figure.vertices, float), figure.faces)[0]
    from scipy import ndimage

    front = ndimage.label(inside[:, 17, :])[0]
    assert front.max() >= 2 and not np.any((front[:, 85:92] > 0))


def test_a_hole_in_the_surface_does_not_fill_the_space_behind_it():
    two = trimesh.util.concatenate([trimesh.creation.box([40, 40, 10]),
                                    trimesh.creation.box([40, 40, 10]).apply_translation([0, 0, 60])])
    cut = two
    for _ in range(4):
        cut = cut.subdivide()
    top = np.flatnonzero((cut.face_normals[:, 2] > 0.9) & (cut.triangles_center[:, 2] < 10))
    assert len(top) > 100
    cut.update_faces(np.arange(len(cut.faces)) != top[len(top) // 2])
    inside = split_auto._grid(np.asarray(cut.vertices, float), cut.faces)[0]
    k = inside.shape[2] // 2
    assert not inside[:, :, k].any()


def test_a_model_a_few_millimetres_across_is_said_to_be_small(svc):
    """The planner keeps cuts half a millimetre apart: on a tiny model that is why places are missing."""
    small = _figure("T")
    small.apply_scale(9.0 / float(np.ptp(small.vertices, axis=0).max()))
    found = suggest(svc, small)
    assert any("only 9.0 mm across" in n and "Fix scale" in n for n in found["notes"])
    assert not any("mm across" in n for n in suggest(svc, _figure("T"))["notes"])
