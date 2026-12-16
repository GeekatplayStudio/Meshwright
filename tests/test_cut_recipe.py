"""Cut recipes: drawn cuts saved without the model, and put on it, or on another like it, again."""
import json

import numpy as np
import pytest
import trimesh

from engine import cut_recipe as R
from engine.draw_service import DrawCutError
from engine.service import MeshService
from engine.validation import ValidationError
from tests.test_draw_cuts import NECK, SHOULDER, WAIST, WRIST, _figure, cut, cylinder, joint, load, parts_of


@pytest.fixture
def svc():
    return MeshService()


def moved(mesh, scale=1.0, shift=(0, 0, 0)):
    out = mesh.copy()
    out.apply_scale(scale)
    out.apply_translation(shift)
    return out


CUTS = [WRIST, dict(NECK, name="Collar of the coat"), WAIST]


def saved(svc, tmp_path, cuts=CUTS, **kw):
    return svc.save_cut_recipe(str(tmp_path / "mine"), cuts, **kw)


def test_the_same_model_gets_the_same_cuts(svc, tmp_path):
    load(svc, _figure("T"))
    out = saved(svc, tmp_path)
    assert out["success"] and out["filename"] == "mine.json" and out["cuts"] == 3
    doc = json.loads((tmp_path / "mine.json").read_text("utf-8"))
    assert doc["format"] == R.FORMAT and doc["version"] == 1 and doc["unit"] == "mm"
    assert "vertices" not in json.dumps(doc) and (tmp_path / "mine.json").stat().st_size < 4000, "never the model"

    before = svc.preview_cuts(CUTS)
    got = svc.open_cut_recipe(out["path"])
    assert got["fit"] == "same" and got["notes"] == [] and got["scale"] == 1
    assert [c["name"] for c in got["cuts"]] == ["Wrist", "Collar of the coat", "Waist"]
    assert [c["scope"] for c in got["cuts"]] == ["limb", "limb", "all"] and all(c["use"] for c in got["cuts"])
    after = svc.preview_cuts(got["cuts"])
    assert after["parts"] == before["parts"]
    for a, b in zip(before["cuts"], after["cuts"]):
        assert b["ok"] and abs(a["area_mm2"] - b["area_mm2"]) < 1e-3
        assert [j["kind"] for j in a["joints"]] == [j["kind"] for j in b["joints"]]


@pytest.mark.parametrize("scale, shift, fit", [(1, (30, -12, 7.5), "same"), (2.5, (0, 0, 0), "scaled"),
                                               (0.4, (11, 2, -40), "scaled")])
def test_it_follows_a_model_that_was_moved_or_resized(svc, tmp_path, scale, shift, fit):
    figure = _figure("T")
    load(svc, figure)
    path = saved(svc, tmp_path, [dict(c, joint={"mode": "auto", "kind": "none"}) for c in CUTS])["path"]
    area = [c["area_mm2"] for c in svc.preview_cuts(CUTS)["cuts"]]

    other = MeshService()
    load(other, moved(figure, scale, shift))
    got = other.open_cut_recipe(path)
    assert got["fit"] == fit and abs(got["scale"] - scale) < 1e-3
    assert len(got["notes"]) == (fit != "same")
    shown = other.preview_cuts(got["cuts"])["cuts"]
    assert all(c["ok"] for c in shown), [c["problems"] for c in shown]
    assert np.allclose([c["area_mm2"] for c in shown], np.array(area) * scale ** 2, rtol=0.01)


def test_joints_placed_by_hand_come_back_and_grow_with_the_model(svc, tmp_path):
    post = cylinder(12, 60)
    load(svc, post)
    item = joint("dowel", 2.0, -1.0, diameter_mm=5, depth_mm=8, clearance_mm=0.25)
    by_hand_ = cut("Post", [0, 0, 1], [0, 0, 4], items=[item, joint("pin", -6, 2, diameter_mm=3, flip=True)])
    path = saved(svc, tmp_path, [by_hand_])["path"]
    same = svc.open_cut_recipe(path)["cuts"][0]["joint"]
    assert same["mode"] == "hand" and [j["kind"] for j in same["items"]] == ["dowel", "pin"]
    assert same["items"][0]["u"] == 2 and same["items"][0]["diameter_mm"] == 5 and same["items"][1]["flip"] is True
    assert svc.preview_cuts(svc.open_cut_recipe(path)["cuts"])["cuts"][0]["ok"]

    twice = MeshService()
    load(twice, moved(post, 2))
    got = twice.open_cut_recipe(path)
    big = got["cuts"][0]["joint"]["items"][0]
    assert np.allclose([big[k] for k in ("u", "v", "diameter_mm", "depth_mm")], [4, -2, 10, 16], atol=1e-3)
    assert big["clearance_mm"] == 0.25, "the printer is the same one"
    assert "200%" in got["notes"][0] and "the gap round them was not" in got["notes"][0]
    assert twice.preview_cuts(got["cuts"])["cuts"][0]["ok"]


def test_units_do_not_matter(svc, tmp_path):
    """Saved from a model made in inches, opened on the same one exported in millimetres."""
    small = moved(cylinder(12, 60), 1 / 25.4)
    load(svc, small)
    path = saved(svc, tmp_path, [cut("Post", [0, 0, 1], [0, 0, 4 / 25.4])], scale_unit="in")["path"]
    other = MeshService()
    load(other, cylinder(12, 60))
    got = other.open_cut_recipe(path)
    assert got["fit"] == "same" and abs(got["cuts"][0]["at"][2] - 4) < 1e-3
    assert abs(svc.open_cut_recipe(path, "in")["cuts"][0]["at"][2] - 4 / 25.4) < 1e-4


def test_another_figure_gets_each_cut_at_its_share_and_is_told_to_look(svc, tmp_path):
    load(svc, _figure("T"))
    path = saved(svc, tmp_path, [NECK, WAIST])["path"]
    stout = _figure("T")
    stout.apply_transform(np.diag([1.3, 1.6, 0.8, 1]))
    other = MeshService()
    load(other, stout)
    got = other.open_cut_recipe(path)
    assert got["fit"] == "other" and "look at every one" in got["notes"][0]
    low, high = stout.bounds[:, 2]
    was = _figure("T").bounds[:, 2]
    share = (105 - was[0]) / (was[1] - was[0])
    assert abs((got["cuts"][1]["at"][2] - low) / (high - low) - share) < 1e-6
    shown = other.preview_cuts(got["cuts"])["cuts"]
    assert all(c["ok"] for c in shown), [c["problems"] for c in shown]


def test_a_model_lying_down_is_said_to_be_turned(svc, tmp_path):
    figure = _figure("T")
    load(svc, figure)
    path = saved(svc, tmp_path)["path"]
    lying = figure.copy()
    lying.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    other = MeshService()
    load(other, lying)
    assert "looks turned" in other.open_cut_recipe(path)["notes"][0]


@pytest.mark.parametrize("scale", [1, 1.8])
def test_a_curved_cut_comes_back_through_its_points(svc, tmp_path, scale):
    limb = trimesh.creation.icosphere(subdivisions=5)
    limb.apply_scale([12, 10, 40])
    load(svc, limb)
    a = np.arange(10) * 2 * np.pi / 10
    loop = np.stack([11 * np.cos(a), 9 * np.sin(a), 12 + 2 * np.sin(a)], axis=1).tolist()
    found = svc.cut_from_loop(loop)
    curve = {"id": "c9", "name": "Collar", "normal": found["normal"], "at": found["at"], "loop": found["loop"],
             "joint": {"mode": "auto", "kind": "tab"}}
    path = saved(svc, tmp_path, [curve])["path"]
    bare = {"id": "c9", "name": "Bare", "loop": found["loop"], "joint": {"mode": "auto", "kind": "none"}}
    other = MeshService()
    load(other, moved(limb, scale))
    for p in (path, svc.save_cut_recipe(str(tmp_path / "bare"), [bare])["path"]):
        (got,) = other.open_cut_recipe(p)["cuts"]
        assert len(got["loop"]) == 10 and np.allclose(got["loop"], np.array(found["loop"]) * scale, atol=0.05)
        assert np.dot(got["normal"], found["normal"]) > 0.999
        shown = other.preview_cuts([got])["cuts"][0]
        assert shown["ok"], shown["problems"]


def test_cuts_just_made_can_still_be_saved(svc, tmp_path):
    load(svc, _figure("T"))
    with pytest.raises(DrawCutError, match="no cuts to save"):
        svc.save_cut_recipe(str(tmp_path / "none"))
    want = saved(svc, tmp_path)["path"]
    svc.make_cuts(CUTS)
    after = svc.save_cut_recipe(str(tmp_path / "after"))
    assert json.load(open(after["path"], encoding="utf-8")) == json.load(open(want, encoding="utf-8")), \
        "the model they were drawn on, not the parts"
    svc.undo()
    with pytest.raises(DrawCutError, match="no cuts to save"):
        svc.save_cut_recipe(str(tmp_path / "gone"))
    assert not (tmp_path / "gone.json").exists()
    svc.make_cuts(svc.open_cut_recipe(after["path"])["cuts"])
    parts_of(svc)


def test_a_cut_left_unticked_stays_unticked(svc, tmp_path):
    load(svc, _figure("T"))
    got = svc.open_cut_recipe(saved(svc, tmp_path, [WRIST, dict(NECK, use=False)])["path"])
    assert [c["use"] for c in got["cuts"]] == [True, False]


def test_names_in_any_language_survive(svc, tmp_path):
    load(svc, _figure("T"))
    got = svc.open_cut_recipe(saved(svc, tmp_path, [dict(WRIST, name="左手首 é")])["path"])
    assert got["cuts"][0]["name"] == "左手首 é"


def test_files_that_are_not_saved_cuts_are_refused_in_words(svc, tmp_path):
    load(svc, _figure("T"))
    good = json.loads(open(saved(svc, tmp_path)["path"], encoding="utf-8").read())

    def refused(content, words):
        p = tmp_path / "bad.json"
        p.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
        with pytest.raises(DrawCutError, match=words):
            svc.open_cut_recipe(str(p))

    for junk in (b"", b"hello", b"\xff\xfe\x00junk", [], {}, {"format": "other"}, b"[" * 50_000):
        refused(junk, "does not hold saved cuts")
    refused(dict(good, version=2), "newer Meshwright")
    for broken in (dict(good, version="1"), dict(good, model={}), dict(good, cuts=[]), dict(good, cuts=["x"]),
                   dict(good, model={"min": [0, 0, 0], "max": [0, 0, 0]}),
                   dict(good, cuts=[dict(good["cuts"][0], normal=[0, 0, 0])]),
                   dict(good, cuts=[dict(good["cuts"][0], normal=[1])]),
                   dict(good, cuts=[dict(good["cuts"][0], at=[1, "x", 2])]),
                   dict(good, cuts=[dict(good["cuts"][0], at=[1, 10 ** 400, 2])]),
                   dict(good, cuts=[dict(good["cuts"][0], normal=[0, 0, 10 ** 400])]),
                   dict(good, cuts=[dict(good["cuts"][0], joint={"mode": "hand", "items": [{"kind": "pin", "u": 10 ** 400}]})]),
                   dict(good, model={"min": [0, 0, 0], "max": [1, 1, 10 ** 400]}),
                   dict(good, cuts=[dict(good["cuts"][0], loop=[[1, 2]] * 5)])):
        refused(broken, "damaged")
    refused(dict(good, cuts=good["cuts"] * 70), "at most 200 cuts, and this is 210")
    refused(dict(good, cuts=[dict(good["cuts"][0], joint={"mode": "auto", "kind": "glue"})]), "damaged.*choose no join")
    refused(b" " * (R.MAX_BYTES + 1), "too large")
    with pytest.raises(ValidationError):
        svc.open_cut_recipe(str(tmp_path / "nowhere.json"))
    with pytest.raises(DrawCutError, match="no cuts to save"):
        saved(svc, tmp_path, [])


@pytest.mark.parametrize("new, fit, word", [
    ((24, 24, 97), "other", "another shape"),                  # its base cut flat: it still stands as it did
    ((24, 24, 100.8), "scaled", "almost the size"),
    ((24, 100, 24), "other", "looks turned"),
    ((48, 48, 200), "scaled", "200% of the size"),
    ((24, 24, 100.2), "same", None)])
def test_what_is_said_of_a_model_of_another_size(new, fit, word):
    recipe = {"box": np.array([[0, 0, 0], [24, 24, 100.0]]), "cuts": [], "name": ""}
    found = R.fitted(recipe, np.array([[0, 0, 0], new], float), 1.0)
    assert found["fit"] == fit
    notes = R.said(found, False)
    assert notes == [] if word is None else word in notes[0]


def test_a_thin_plate_made_thicker_is_not_the_same():
    recipe = {"box": np.array([[0, 0, 0], [200, 200, 2.0]]), "cuts": [{"normal": [0, 0, 1], "at": [100, 100, 0.8]}], "name": ""}
    found = R.fitted(recipe, np.array([[0, 0, 0], [200, 200, 3.0]]), 1.0)
    assert found["fit"] == "other" and abs(found["cuts"][0]["at"][2] - 1.2) < 1e-9


def test_a_shaving_off_the_base_moves_no_cut():
    recipe = {"box": np.array([[0, 0, 0], [24, 24, 100.0]]), "cuts": [{"normal": [0, 0, 1], "at": [12, 12, 50]}], "name": ""}
    found = R.fitted(recipe, np.array([[0, 0, 0.4], [24, 24, 100.0]]), 1.0)
    assert found["fit"] == "same" and found["cuts"][0]["at"] == [12, 12, 50]


def test_cuts_made_on_a_model_that_was_closed_are_not_saved_for_the_next(svc, tmp_path):
    load(svc, _figure("T"))
    svc.make_cuts([NECK])
    step = svc.current.id
    svc.clear()
    load(svc, cylinder(12, 60))
    svc.cut_flat_bottom(2)
    assert svc.current.id == step, "the steps are counted from 1 again"
    with pytest.raises(DrawCutError, match="no cuts to save"):
        svc.save_cut_recipe(str(tmp_path / "wrong"))


def test_a_whole_long_list_can_be_kept(svc, tmp_path):
    load(svc, cylinder(12, 60))
    many = [cut(f"Cut {k}", [0, 0, 1], [0, 0, k * 0.5 - 8]) for k in range(30)]
    got = svc.open_cut_recipe(saved(svc, tmp_path, many)["path"])
    assert [c["name"] for c in got["cuts"]] == [c["name"] for c in many]


def test_a_save_that_fails_leaves_the_file_that_was_there(svc, tmp_path, monkeypatch):
    load(svc, _figure("T"))
    path = saved(svc, tmp_path)["path"]
    was = open(path, "rb").read()
    monkeypatch.setattr("engine.atomic_file.os.replace", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left")))
    with pytest.raises(DrawCutError):
        saved(svc, tmp_path, [NECK])
    assert open(path, "rb").read() == was and len(list(tmp_path.iterdir())) == 1
    monkeypatch.undo()
    assert svc.open_cut_recipe(saved(svc, tmp_path, [dict(NECK, name="Ne\ud83dck")])["path"])["cuts"][0]["name"] == "Ne?ck"


def test_a_curved_cut_keeps_the_side_it_was_saved_on(svc, tmp_path):
    limb = trimesh.creation.icosphere(subdivisions=5)
    limb.apply_scale([12, 10, 40])
    load(svc, limb)
    a = np.arange(10) * 2 * np.pi / 10
    found = svc.cut_from_loop(np.stack([11 * np.cos(a), 9 * np.sin(a), np.full(10, 12.0)], axis=1).tolist())
    back = {"id": "c", "name": "Collar", "normal": [-x for x in found["normal"]], "at": found["at"], "loop": found["loop"],
            "joint": {"mode": "auto", "kind": "none"}}
    path = saved(svc, tmp_path, [back])["path"]
    other = MeshService()
    load(other, moved(limb, 1.8))
    (got,) = other.open_cut_recipe(path)["cuts"]
    assert np.dot(got["normal"], found["normal"]) < -0.999
    assert other.preview_cuts([got])["cuts"][0]["ok"]


def test_needs_a_model(svc, tmp_path):
    with pytest.raises(Exception, match="[Oo]pen|load"):
        svc.open_cut_recipe(str(tmp_path / "x.json"))


def test_a_shoulder_by_itself_is_enough(svc, tmp_path):
    load(svc, _figure("T"))
    got = svc.open_cut_recipe(saved(svc, tmp_path, [SHOULDER])["path"])
    svc.make_cuts(got["cuts"])
    assert len(parts_of(svc)) == 2
