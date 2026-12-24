"""
The shape group's engine words in Russian: cuts drawn and planned, their joints, posable
balls, welds, plinths, hollowing, flat bases, ring sizes, wall thickness, fit strips and
the figure split.

Each test asks a real code path in Russian and checks the words came back Russian (no
English left, no {placeholder} unfilled, no bare id), then in English and checks they
are exactly what they always were: the MCP server, the logs and every other test read
the English, so it may not move by a byte.
"""
import json
import re
from pathlib import Path

import numpy as np
import pytest
import trimesh

from engine import i18n

ROOT = Path(__file__).resolve().parents[1]
CYRILLIC = re.compile(r"[А-Яа-яЁё]")

FILES = ["drawn_cut.py", "draw_service.py", "drawn_shells.py", "drawn_loop.py", "joint_ball.py", "joint_tab.py",
         "posable.py", "weld.py", "cut.py", "cut_main.py", "cut_places.py", "cut_curved.py", "cut_recipe.py",
         "cut_savings.py", "curved_face.py", "cap_mesh.py", "split_auto.py", "split_service.py", "fit_strip.py",
         "fit_strip_service.py", "plinth.py", "plinth_service.py", "hollow.py", "hollow_service.py", "base.py",
         "text_mesh.py", "text_numbers.py", "labels.py", "jewellery.py", "wall_thickness.py", "suggested.py"]

# The id prefixes of these files (engine.<module>.), and the shared ones they borrow.
OURS = {Path(name).stem for name in FILES} | {"blend_import", "connectors"}


@pytest.fixture
def ru():
    i18n.set_language("ru")
    try:
        yield
    finally:
        i18n.set_language("en")


@pytest.fixture
def svc(tmp_path, monkeypatch):
    from engine.service import MeshService
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    s = MeshService(log=lambda m, level="info": s.said.append(m) if hasattr(s, "said") else None, autosave=False)
    s.said = []
    yield s
    s.close()


def load(svc, mesh):
    svc.file_path = "model.stl"
    svc._commit(mesh.copy(), "load", guard=False)
    return svc


def russian(text) -> str:
    text = str(text)
    assert CYRILLIC.search(text), f"not Russian: {text!r}"
    assert "{" not in text, f"a placeholder left unfilled: {text!r}"
    assert "engine." not in text, f"a bare id instead of words: {text!r}"
    return text


def refused(call, *args, **kw) -> str:
    with pytest.raises(Exception) as caught:
        call(*args, **kw)
    return str(caught.value)


# ---------------------------------------------------------------- the catalogue itself
def _catalogue(lang):
    with open(ROOT / "ui" / "locales" / f"{lang}.json", encoding="utf-8") as fh:
        return json.load(fh)


def _ids_used():
    """Every id these files ask for: the literal ones, and the ones built from a known set."""
    from engine import draw_service as DS
    from engine import fit_strip as FS
    from engine import fit_strip_service as FSS
    from engine import plinth as PL
    from engine import split_service as SS

    found = set()
    for name in FILES:
        text = (ROOT / "engine" / name).read_text(encoding="utf-8")
        found |= {k for k in re.findall(r'"(engine\.[a-z_]+\.[A-Za-z0-9_.]+)"', text) if k.split(".")[1] in OURS}
    forms = ("nom", "cap", "gen", "acc", "ins")
    found |= {f"engine.drawn_cut.word.{w}.{f}" for w in ("tab", "pin", "dowel", "snap", "ball", "ball_joint", "posable")
              for f in forms}
    found |= {f"engine.drawn_cut.make_{w}" for w in ("smaller", "narrower")}
    found |= {f"engine.drawn_cut.size_{w}" for w in ("wide", "thick", "across")}
    found |= {f"engine.draw_service.log_{k}" for k in DS.JOINTS + ("mixed",)}
    found |= {f"engine.weld.{a}_{b}" for a in ("smaller", "too_small", "tangled") for b in ("detail", "joins")}
    found |= {f"engine.weld.skip_{k}" for k in ("crowded", "through", "edge", "other")}
    found |= {f"engine.joint_ball.part_{w}{of}" for w in ("lower", "upper") for of in ("", "_of")}
    found |= {f"engine.split_service.cut_off_{k}" for k in SS.JOINS if k != "none"}
    found |= {f"engine.split_auto.limb_{w}" for w in ("head", "arm", "left_arm", "right_arm", "leg", "left_leg",
                                                       "right_leg")}
    found |= {f"engine.plinth_service.shape_{s}" for s in PL.SHAPES}
    found |= {f"engine.plinth_service.style_{s}" for s in PL.STYLES}
    found |= {f"engine.fit_strip.{p}{k}{s}" for p, s in (("name_", ""), ("name_", "_of"), ("name_", "_acc"),
                                                         ("fits_", "")) for k in FS.KINDS}
    found |= {f"engine.fit_strip_service.word_{k}{s}" for k in FSS.FILE_WORD for s in ("", "_of", "_acc")}
    return found


def test_every_id_these_files_use_is_in_both_catalogues():
    en, ru_ = _catalogue("en"), _catalogue("ru")
    used = _ids_used()
    assert len(used) > 500, "the scan found the ids"
    missing = sorted(k for k in used if k not in en or k not in ru_)
    assert not missing, missing


def test_every_russian_message_is_russian_and_fills_the_same_placeholders():
    en, ru_ = _catalogue("en"), _catalogue("ru")
    for key in _ids_used():
        a, b = en[key], ru_[key]
        forms_a = list(a.values()) if isinstance(a, dict) else [a]
        forms_b = list(b.values()) if isinstance(b, dict) else [b]
        wanted = set(re.findall(r"\{(\w+)\}", " ".join(forms_a)))
        words = re.search(r"[A-Za-z]", re.sub(r"\{\w+\}", "", " ".join(forms_a)))
        for text in forms_b:
            # ", the " is ", " in Russian: no word of its own to say, and nothing English left.
            assert CYRILLIC.search(text) or not words or not re.search(r"[A-Za-z]", text), (key, text)
            assert set(re.findall(r"\{(\w+)\}", text)) <= wanted | {"count"}, (key, text)
        if isinstance(b, dict):
            assert {"one", "few", "many", "other"} <= set(b), key


# ---------------------------------------------------------------- the words of a joint
def test_a_joint_is_named_in_the_case_its_russian_sentence_needs_and_as_ever_in_english(ru):
    from engine import drawn_cut as D
    assert D._w("snap", "ins") == "штифтом-защёлкой"
    assert D._w("posable", "gen") == "подвижного шарнира"
    assert D._w("snap pin", "acc") == "штифт-защёлку"            # by the engine's own name too
    i18n.set_language("en")
    assert [D._w(k, "ins") for k in ("tab", "snap", "ball", "posable")] == ["tab", "snap pin", "ball", "posable ball"]


def test_the_ball_words_other_modules_compare_with_are_said_in_the_language_of_the_moment(ru):
    from engine import drawn_cut as D
    from engine import joint_ball as J
    russian(J.FOLDED), russian(J.TEST_PRINT), russian(D.TAB_NARROW), russian(D.MAY_BE_FOLDED)
    i18n.set_language("en")
    assert J.TEST_PRINT == "Print one joint first to check the fit on your printer."
    assert D.TAB_NARROW == "This cut is too narrow for a locking tab. Use a pin, or move the cut to a thicker place."


# ---------------------------------------------------------------- drawing cuts
def _drawn(name, normal, at, joint=None):
    return {"id": name.lower(), "name": name, "normal": list(normal), "at": list(at), "scope": "all",
            "joint": joint or {"mode": "auto", "kind": "none"}}


def test_a_drawn_cut_that_misses_the_model_says_so_in_russian(svc, ru):
    load(svc, trimesh.creation.box((30, 30, 30)))
    (said,) = [p["message"] for p in svc.preview_cuts([_drawn("Top", [0, 0, 1], [0, 0, 90])])["cuts"][0]["problems"]]
    russian(said)
    i18n.set_language("en")
    (said,) = [p["message"] for p in svc.preview_cuts([_drawn("Top", [0, 0, 1], [0, 0, 90])])["cuts"][0]["problems"]]
    assert said == "The cut plane misses the model: move it so it passes through the model, then cut again."


def test_a_pin_too_big_for_its_limits_is_refused_in_russian_with_its_sizes(svc, ru):
    from engine import connectors as CON
    load(svc, trimesh.creation.box((40, 40, 40)))
    hand = {"mode": "hand", "items": [{"id": "p", "kind": "pin", "u": 0, "v": 0, "diameter_mm": 99}]}
    problems = svc.preview_cuts([_drawn("Middle", [0, 0, 1], [0, 0, 0], hand)])["cuts"][0]["problems"]
    said = russian(next(p["message"] for p in problems if p["code"] == "joint_size"))
    assert "штифт диаметром" in said
    i18n.set_language("en")
    problems = svc.preview_cuts([_drawn("Middle", [0, 0, 1], [0, 0, 0], hand)])["cuts"][0]["problems"]
    low, high = CON._limits("pin")[:2]
    assert next(p["message"] for p in problems if p["code"] == "joint_size") == \
        f"Choose a pin from {low:g} to {high:g} mm across."


def test_a_line_drawn_with_one_point_is_refused_in_russian(svc, ru):
    load(svc, trimesh.creation.box((30, 30, 30)))
    russian(refused(svc.cut_from_line, None, [1, 0, 0], [0, 1, 0]))
    i18n.set_language("en")
    assert refused(svc.cut_from_line, None, [1, 0, 0], [0, 1, 0]) == \
        "Click two points on the model, one on each side of the place to cut."


def test_cuts_moved_too_far_apart_are_refused_in_russian(svc, ru):
    load(svc, trimesh.creation.box((30, 30, 30)))
    cuts = [_drawn("Middle", [0, 0, 1], [0, 0, 0])]
    russian(refused(svc.make_cuts, cuts, gap_mm=500))
    i18n.set_language("en")
    assert refused(svc.make_cuts, cuts, gap_mm=500) == "The parts can be moved from 1 to 200 mm apart. Nothing was changed."


def test_making_cuts_is_logged_in_russian(svc, ru):
    load(svc, trimesh.creation.box((30, 30, 30)))
    svc.make_cuts([_drawn("Middle", [0, 0, 1], [0, 0, 0])])
    assert any(m.startswith("Middle: ") and CYRILLIC.search(m) for m in svc.said), svc.said


def test_a_cut_saved_file_that_is_not_one_is_refused_in_russian(ru):
    from engine import cut_recipe as R
    russian(refused(R.read, "{}"))
    i18n.set_language("en")
    assert "does not hold saved cuts" in refused(R.read, "{}")


# ---------------------------------------------------------------- welding
def _two_boxes():
    a = trimesh.creation.box((20, 20, 20))
    b = trimesh.creation.box((4, 4, 4))
    b.apply_translation((0, 0, 14))
    return trimesh.util.concatenate([a, b]), np.arange(12), np.arange(12, 24)


def test_weld_refusals_are_russian_and_the_english_has_not_moved(ru):
    from engine import weld as W
    mesh, a, b = _two_boxes()
    russian(refused(W.weld, mesh, a, b, spots=0))
    russian(refused(W.weld, mesh, [], b))
    i18n.set_language("en")
    assert refused(W.weld, mesh, a, b, spots=0) == f"Choose between 1 and {W.MAX_SPOTS} weld spots."
    assert refused(W.weld, mesh, [], b) == "Choose two pieces: the detail, and the piece it should be attached to."


def test_a_weld_that_cannot_be_cut_names_which_piece_in_russian(ru):
    from engine import weld as W

    class Refusal:
        kind, side, where = "tangled", "A", (1.25, 2.0, 3.0)

    russian(W._say(Refusal, 1.2, None, 0.8))
    Refusal.kind = "through"
    said = russian(W._say(Refusal, 1.2, None, 0.8))
    assert "«Придвинуть ближе и приварить»" in said and "1,2; 2,0; 3,0" in said
    i18n.set_language("en")
    Refusal.kind = "tangled"
    assert W._say(Refusal, 1.2, None, 0.8) == (
        "The surface of the piece it joins is too tangled where they meet to cut a clean hole in (it folds over itself "
        "or has gaps there). Run Repair first, or try a different weld size.")
    Refusal.kind = "small"
    Refusal.side = "B"
    assert W._say(Refusal, 1.2, None, 0.8).startswith("The detail is too small where they meet for even the thinnest "
                                                      "weld that prints reliably (0.80 mm).")


# ---------------------------------------------------------------- posable balls
def test_how_far_a_posable_ball_moves_is_said_in_russian():
    from engine import posable as POSE
    from engine import joint_ball as J

    made = {"posable": {0: {"info": {"notes": [], "edge_gap_mm": [0.3, 0.3]}, "frame": None, "joint": None}}}
    tilt = {"smallest_deg": 22, "largest_deg": 46, "turns_all_round": False, "turn_deg": 120, "rows": [],
            "_said": "", "_about": "", "_any_turn": 10, "_ways": [60.4, 59.9]}
    pull = {"clear": True, "needed_mm": 0.0, "squeeze_mm": 0.4, "message": ""}
    real = (POSE.moving, POSE.tilted, J.pull_out)
    POSE.moving = lambda made, k: (None, None, True)
    POSE.tilted = lambda *a, **k: dict(tilt)
    J.pull_out = lambda *a, **k: dict(pull)
    try:
        i18n.set_language("ru")
        got = POSE.motion(made, 0, 1.0)
        russian(got["message"]), russian(got["pull"]["message"])
        assert all(russian(n) for n in got["notes"]) and len(got["notes"]) == 2
        i18n.set_language("en")
        got = POSE.motion(made, 0, 1.0)
        assert got["message"] == ("Tilts 22 to 46 degrees. It does not turn all the way round: 60 degrees one way and "
                                  "59 the other before it meets another part of the model.")
        assert got["notes"] == ["Turned about its own length first, it may tilt only about 10 degrees.",
                                "Another cut joins the same two parts, so this is how far the joint would move with "
                                "that one apart."]
        assert got["pull"]["message"] == ("Nothing is in the way of pulling the parts straight apart. The ball is 0.4 mm "
                                          "wider than the opening it has to pass.")
    finally:
        POSE.moving, POSE.tilted, J.pull_out = real
        i18n.set_language("en")


# ---------------------------------------------------------------- plane cuts, curved faces, lettering
def test_a_cut_with_no_direction_is_refused_in_russian(ru):
    from engine import cut as CUT
    russian(refused(CUT._unit, (0, 0, 0)))
    i18n.set_language("en")
    assert refused(CUT._unit, (0, 0, 0)) == "The cut needs a direction: choose an axis, or turn the plane."


def test_a_drawn_cut_says_its_problems_again_in_the_language_chosen_since(svc):
    """The preview keeps what it worked out while nothing changes; words in another language are not kept."""
    load(svc, trimesh.creation.box((30, 30, 30)))
    missing = [_drawn("Top", [0, 0, 1], [0, 0, 90])]
    english = svc.preview_cuts(missing)["cuts"][0]["problems"][0]["message"]
    i18n.set_language("ru")
    try:
        russian(svc.preview_cuts(missing)["cuts"][0]["problems"][0]["message"])
    finally:
        i18n.set_language("en")
    assert svc.preview_cuts(missing)["cuts"][0]["problems"][0]["message"] == english


def test_a_loop_of_too_few_points_is_refused_in_russian(ru):
    from engine import curved_face as FACE
    russian(refused(FACE.Surface, np.array([[0, 0, 0], [1, 0, 0.0]]), 1.0))
    i18n.set_language("en")
    assert "Click" in refused(FACE.Surface, np.array([[0, 0, 0], [1, 0, 0.0]]), 1.0)


def test_lettering_with_nothing_to_write_is_refused_in_russian_but_what_is_cut_stays_as_typed(ru):
    from engine import text_mesh as TM
    if not TM.available():
        pytest.skip("no font")
    russian(refused(TM.outlines, "   ", 5.0))
    rings, width, height = TM.outlines("AB", 5.0)               # the letters themselves are not words to translate
    i18n.set_language("en")
    again = TM.outlines("AB", 5.0)
    assert (width, height) == again[1:] and len(rings) == len(again[0])


# ---------------------------------------------------------------- hollowing, plinths, bases
def _open_box():
    box = trimesh.creation.box((30, 30, 30))
    return trimesh.Trimesh(box.vertices, box.faces[2:], process=False)


def test_hollowing_an_open_model_is_refused_in_russian(svc, ru):
    load(svc, _open_box())
    said = russian(refused(svc.hollow_preview, 2))
    assert "Починк" in said, "the window finds the Repair card by its name"
    i18n.set_language("en")
    assert "Repair" in refused(svc.hollow_preview, 2)


def test_a_plinth_with_a_shape_it_does_not_know_is_refused_in_russian(svc, ru):
    load(svc, trimesh.creation.box((30, 30, 30)))
    russian(refused(svc.add_plinth, "hexagon"))


def test_a_plinth_is_logged_in_russian_with_its_shape_in_words(svc, ru):
    load(svc, trimesh.creation.box((30, 30, 30)))
    svc.add_plinth("round")
    russian(svc.said[-1])
    assert "round" not in svc.said[-1]


def test_a_flat_base_is_described_in_russian_and_as_ever_in_english(ru):
    from engine import base as BASE
    mesh = trimesh.creation.box((30, 30, 30))
    mesh.apply_translation((0, 0, 15))
    found = BASE.measure(mesh)
    russian(BASE.words(found))
    i18n.set_language("en")
    english = BASE.words(found)
    assert english and not CYRILLIC.search(english)


# ---------------------------------------------------------------- the window's matchers
def test_the_cards_the_window_finds_in_a_refusal_are_named_as_the_window_names_them():
    """hollow.js, plinth.js, cut.js and weld.js look for these labels in the engine's words."""
    ru_ = _catalogue("ru")
    stem = ru_["engine.cut.repair_stem"]
    assert ru_["card.repair.title"].startswith(stem)
    for key in ("engine.hollow.cups", "engine.weld.too_far"):
        forms = ru_[key].values() if isinstance(ru_[key], dict) else [ru_[key]]
        label = {"engine.hollow.cups": ru_["card.stand.title"], "engine.weld.too_far": ru_["weld.move"]}[key]
        assert all(f"«{label}»" in text for text in forms), key
