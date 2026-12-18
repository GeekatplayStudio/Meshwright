"""The curved cut at a place Suggest cuts found (engine/cut_curved.py), on the grid and on the model itself."""
import numpy as np
import pytest
import trimesh

from engine import cut_curved as C
from engine import cut_places
from engine import suggested as G
from engine.service import MeshService
from tests.test_draw_cuts import load
from tests.test_split_figure import _figure


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return MeshService()


def rod(radius):
    """A rod along z, 80 cubes long, whose radius at each height is radius(x, y, z)."""
    i, j, k = np.indices((40, 40, 90)) + 0.5
    x, y = i - 20, j - 20
    return (np.hypot(x, y) <= radius(x, y, k)) & (k > 5) & (k < 85)


def place(inside, z, n=(0.0, 0.0, 1.0)):
    """The flat cut across the rod at height z, the part above it."""
    ids = np.argwhere(inside)
    n = np.asarray(n, dtype=float)
    at = np.array([20.0, 20.0, z])
    part = (ids + 0.5 - at) @ n > 0
    area = int(inside[:, :, int(z)].sum())
    return ids, cut_places.Place(n, at, area, 0.3, "limb", part, (~part, part))


def test_a_curve_goes_round_the_narrowest_place_near_the_flat_cut():
    """A wrist two cubes higher than the flat cut: the curve takes it, and it is a loop round the rod there."""
    inside = rod(lambda x, y, z: np.where(np.abs(z - 47) < 1, 3.5, 7.0))
    ids, at = place(inside, 45)
    bent = C.smallest(inside, ids, at)
    assert bent is not None and bent.area < 0.45 * bent.flat
    assert np.all(np.abs(bent.loop[:, 2] - 47) < 1.2)
    assert np.all(np.abs(np.hypot(bent.loop[:, 0] - 20, bent.loop[:, 1] - 20) - 3.5) < 1.2)
    assert C.POINTS[0] <= len(bent.loop) <= C.POINTS[1]


def test_a_slanted_wrist_gives_a_slanted_loop():
    """No flat cut along z is narrow here, as the wrist leans: the curve leans with it."""
    inside = rod(lambda x, y, z: np.where(np.abs(z - 45 - 0.5 * x) < 1.2, 3.5, 7.5))
    ids, at = place(inside, 45)
    bent = C.smallest(inside, ids, at)
    assert bent is not None and bent.area < C.BETTER * bent.flat
    x, z = bent.loop[:, 0] - 20, bent.loop[:, 2]
    assert np.all(np.abs(z - 45 - 0.5 * x) < 1.5)
    assert np.ptp(z) > 1.5                                      # it does lean: not a flat ring


def test_a_curve_is_never_larger_than_the_flat_cut_and_changes_little_where_that_is_best():
    inside = rod(lambda x, y, z: np.full_like(x, 6.0))
    ids, at = place(inside, 45)
    bent = C.smallest(inside, ids, at)
    assert bent is not None and bent.area <= bent.flat
    assert np.all(np.abs(bent.loop[:, 2] - 45) < 1.5)
    assert (bent.part != at.part).sum() < 0.1 * at.part.sum()


def test_two_rods_joined_at_both_ends_are_two_loops_and_left_to_the_flat_cut():
    """A handle: what is above the cut is held by both rods, so any surface has two edges."""
    i, j, k = np.indices((60, 30, 90)) + 0.5
    legs = (np.hypot(i - 18, j - 15) <= 5) | (np.hypot(i - 42, j - 15) <= 5)
    ends = (np.abs(i - 30) < 20) & (np.abs(j - 15) < 6) & ((np.abs(k - 10) < 5) | (np.abs(k - 80) < 5))
    inside = (legs & (k > 5) & (k < 85)) | ends
    ids = np.argwhere(inside)
    at = np.array([30.0, 15.0, 45.0])
    part = ids[:, 2] + 0.5 > 45
    found = cut_places.Place(np.array([0.0, 0.0, 1.0]), at, int(inside[:, :, 45].sum()), 0.3, "limb", part, (~part, part))
    assert C.smallest(inside, ids, found) is None


def test_a_thread_is_no_cut():
    inside = rod(lambda x, y, z: np.where(np.abs(z - 46) < 1, 1.2, 7.0))
    ids, at = place(inside, 45)
    assert C.smallest(inside, ids, at) is None


# ------------------------------------------------------------------ on the model itself
@pytest.fixture
def curved_first(monkeypatch):
    """Every curved cut found taken before the flat one there, so that it is the one worked out on the model."""
    monkeypatch.setattr(C, "BETTER", 10.0)


def test_curved_suggestions_are_worked_out_on_the_model_and_can_be_made(svc, curved_first):
    load(svc, _figure("T"))
    found = svc.suggest_cuts()
    curved = [c for c in found["cuts"] if c.get("loop")]
    assert len(curved) >= 3, found
    for c in curved:
        assert c["scope"] == "limb" and len(c["normal"]) == 3 and len(c["at"]) == 3
        assert C.POINTS[0] <= len(c["loop"]) <= C.POINTS[1]
        assert c["joint"]["kind"] in ("tab", "pin", "none")
    shown = svc.preview_cuts(found["cuts"])
    assert all(c["ok"] for c in shown["cuts"]) and shown["parts"] == found["parts"] == len(found["cuts"]) + 1
    made = svc.make_cuts(found["cuts"])["made"]
    assert made["parts"] == found["parts"] and svc.current.mesh.is_watertight


def test_with_posable_balls_asked_for_the_cuts_stay_flat_where_balls_fit(svc, curved_first):
    """A ball needs a flat face: where one is asked for, the flat cut comes first."""
    load(svc, _figure("T"))
    cuts = svc.suggest_cuts(posable=True)["cuts"]
    assert any(c["joint"]["kind"] == "posable" for c in cuts)
    assert not any(c.get("loop") and c["joint"]["kind"] == "posable" for c in cuts)


def test_the_flat_cut_is_suggested_where_the_curve_is_no_smaller(svc):
    load(svc, _figure("T"))
    assert not any(c.get("loop") for c in svc.suggest_cuts()["cuts"])


# ------------------------------------------------------------------ in turn with the flat cuts
def planner(problems):
    """A planner that finds `problems`(cut) wrong, and puts a curved cut's middle where its points are."""
    from tests.test_suggest_cuts import fake

    def planned(asked):
        told = fake(problems)(asked)
        for row in told["rows"]:
            if row["cut"].get("loop"):
                row["cut"] = dict(row["cut"], at=np.mean(row["cut"]["loop"], axis=0))
        return told
    return planned


def head(curved, flat=100.0):
    from tests.test_suggest_cuts import places

    found = places("Head", others=1)
    ring = np.array([[np.cos(t), np.sin(t), 0.3 * np.cos(t)] for t in np.linspace(0, 2 * np.pi, 12, endpoint=False)])
    found["rows"][0]["curve"] = (ring, curved, flat)
    return found


def test_a_curve_much_smaller_than_the_flat_cut_is_tried_first_and_given_with_its_middle():
    tried = []
    cuts, _, _ = G.fitted(head(50.0), planner(lambda c: tried.append(bool(c.get("loop"))) or []))
    assert tried[0] and cuts[0]["loop"] and cuts[0]["scope"] == "limb"
    assert np.allclose(cuts[0]["at"], [0, 0, 0], atol=1e-6) and len(cuts[0]["normal"]) == 3


def test_a_curve_no_smaller_is_tried_once_the_flat_cuts_there_fail_and_before_cutting_everything():
    tried = []

    def problems(c):
        tried.append("curve" if c.get("loop") else c["scope"])
        return [] if c.get("loop") else [("still_joined", None)]
    cuts, _, notes = G.fitted(head(90.0), planner(problems))
    assert tried[:5] == ["limb", "limb", "limb", "limb", "curve"]
    assert cuts[0]["loop"] and notes == []


def test_where_a_ball_is_wanted_the_flat_cut_comes_first_and_a_curve_gets_no_ball():
    tried = []

    def problems(c):
        tried.append((bool(c.get("loop")), c["joint"]["kind"]))
        return [] if c.get("loop") else [("still_joined", None)]
    cuts, _, _ = G.fitted(head(50.0), planner(problems), 1.0, True)
    assert tried[0] == (False, "none")
    assert cuts[0]["loop"] and cuts[0]["joint"]["kind"] == "tab"
    assert (True, "posable") not in tried


def test_a_curve_that_leaves_no_room_for_a_joint_gives_way_to_a_flat_cut_that_does():
    def problems(c):
        if c["joint"]["kind"] == "none":
            return []
        return [("tab_narrow", None)] if c.get("loop") or c["joint"]["kind"] == "tab" else []
    cuts, _, notes = G.fitted(head(50.0), planner(problems))
    assert not cuts[0].get("loop") and cuts[0]["joint"]["kind"] == "pin" and notes == []


def test_where_neither_has_room_for_a_joint_the_flat_one_is_kept_and_the_curve_where_only_it_works():
    glue = planner(lambda c: [] if c["joint"]["kind"] == "none" else [("tab_narrow", None)])
    assert not G.fitted(head(50.0), glue)[0][0].get("loop")

    def only_curved(c):
        if not c.get("loop") and c["scope"] == "limb":
            return [("still_joined", None)]
        return [] if c["joint"]["kind"] == "none" else [("tab_narrow", None)]
    cuts, _, _ = G.fitted(head(50.0), planner(only_curved))
    assert cuts[0].get("loop") and cuts[0]["joint"]["kind"] == "none"


def test_a_thread_beside_the_limb_does_not_pull_the_loop_off_it():
    """A thread joined above and below is a second, small edge: the loop is the limb's alone."""
    i, j, k = np.indices((70, 50, 90)) + 0.5
    for radius, gap, thick in ((10, 4, 0.8), (12, 8, 1.1), (9, 5, 0.8)):
        x = 25 + radius + gap
        inside = ((np.hypot(i - 25, j - 25) <= radius) & (k > 5) & (k < 85)) \
            | ((np.hypot(i - x, j - 25) <= thick) & (k > 30) & (k < 60)) \
            | ((np.abs(j - 25) <= thick) & (i > 25) & (i < x + thick) & ((np.abs(k - 31) <= thick) | (np.abs(k - 59) <= thick)))
        ids = np.argwhere(inside)
        at = np.array([25.0, 25.0, 45.0])
        part = ids[:, 2] + 0.5 > 45
        bent = C.smallest(inside, ids, cut_places.Place(np.array([0, 0, 1.0]), at, int(inside[:, :, 45].sum()), 0.3, "limb",
                                                        part, (~part, part)))
        if bent is not None:
            assert np.all(np.hypot(bent.loop[:, 0] - 25, bent.loop[:, 1] - 25) < radius + 1.5)


def test_trying_the_flat_cut_again_never_costs_another_cut():
    """The flat cut is larger than the curve, and may cross a cut beside it: then all stays as it was, curve and all."""
    from tests.test_suggest_cuts import places

    found = places("Head", "Arm")
    found["rows"][0]["curve"] = head(50.0)["rows"][0]["curve"]

    def planned(asked):
        flat_head = any(c["name"] == "Head" and not c.get("loop") and c["scope"] == "limb" for c in asked)

        def problems(c):
            out = [("tab_narrow", None)] if c["name"] == "Head" and c.get("loop") and c["joint"]["kind"] != "none" else []
            if flat_head and len(asked) > 1 and c["scope"] == "limb" and not c.get("loop"):
                out.append(("cuts_cross", None))
            return out
        return planner(problems)(asked)
    cuts, _, notes = G.fitted(found, planned)
    assert [(c["name"], bool(c.get("loop")), c["joint"]["kind"]) for c in cuts] == [("Head", True, "none"), ("Arm", False, "tab")]
    assert not any("no single cut" in n for n in notes)


def test_the_first_look_after_a_curved_suggestion_works_nothing_out_again(svc, curved_first, monkeypatch):
    """As the window sends them back: what was worked out while suggesting is used, not done again (seconds on a big model)."""
    import json

    from engine import drawn_cut as D

    load(svc, _figure("T"))
    found = json.loads(json.dumps(svc.suggest_cuts()["cuts"]))
    assert any(c.get("loop") for c in found)
    made = []
    real = D.Section.__init__
    monkeypatch.setattr(D.Section, "__init__", lambda self, *a, **k: made.append(1) or real(self, *a, **k))
    assert all(c["ok"] for c in svc.preview_cuts(found)["cuts"]) and made == []
