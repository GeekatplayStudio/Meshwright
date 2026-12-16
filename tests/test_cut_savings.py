"""
What cutting saves in supports (engine/cut_savings.py): shapes whose answers can be worked
out by hand, the units, the edge cases, and that nothing given is changed.
"""
import numpy as np
import pytest
import trimesh

from engine import cut_savings as CS
from engine import overhang as OH
from engine.flow import Cancelled

# A T: a stem 10 x 10 x 20 under a bar 40 x 10 x 5. Standing as it is, the two arms of the bar
# overhang: each 15 x 10 mm at 20 mm above the plate, 2 x 150 x 20 = 6000 mm3 = 6 cm3, 25 mm tall.
T_SUPPORT_CM3 = 6.0


def _box(x, y, z, at=(0.0, 0.0, 0.0)):
    b = trimesh.creation.box(extents=[x, y, z])
    b.apply_translation([at[0], at[1], at[2] + z / 2])
    return b


def _t():
    """The T as one closed solid (the profile in X and Z, 10 deep in Y)."""
    profile = np.array([(-5, 0), (5, 0), (5, 20), (20, 20), (20, 25), (-20, 25), (-20, 20), (-5, 20)], float)
    flat = trimesh.creation.extrude_triangulation(
        profile, np.array([[0, 1, 2], [0, 2, 7], [7, 2, 4], [2, 3, 4], [7, 4, 5], [7, 5, 6]]), 10.0)
    v = flat.vertices
    # profile y becomes height, extrusion becomes depth; swapping two axes flips the winding
    return trimesh.Trimesh(np.column_stack([v[:, 0], v[:, 2] - 5, v[:, 1]]), flat.faces[:, ::-1], process=False)


def _pair(m):
    return np.array(m.vertices), np.array(m.faces)


def _t_parts():
    return [_pair(_box(10, 10, 20)), _pair(_box(40, 10, 5))]


def _scaled(pair, factor):
    return pair[0] * factor, pair[1]


def _ball_support_mm3(r):
    """The space under a ball's lower cap, steeper than 45 degrees from level, resting on the plate:
    the integral of 2 pi p (r - sqrt(r^2 - p^2)) for p up to r sin 45."""
    p = np.linspace(0, r * np.sin(np.pi / 4), 200001)
    y = 2 * np.pi * p * (r - np.sqrt(r * r - p * p))
    return float(np.sum((y[1:] + y[:-1]) / 2 * np.diff(p)))


# ---------------------------------------------------------------- by hand
def test_the_t_needs_6_cm3_under_its_arms_and_its_parts_laid_flat_need_none():
    r = CS.measure(_pair(_t()), _t_parts(), 1.0, "fdm")
    assert r["technology"] == "fdm"
    assert r["before"] == {"support_cm3": T_SUPPORT_CM3, "height_mm": 25.0}
    assert r["after"]["support_cm3"] == 0.0
    # The stem laid on its side is 10 mm tall, the bar 5: the tallest is 10, against 25 whole.
    assert r["after"]["tallest_mm"] == 10.0
    assert r["saved_percent"] == 100
    assert "space under overhangs, not what a slicer will use" in r["note"]


def test_the_same_t_in_cm_and_in_inches_gives_the_same_answer_in_cm3_and_mm():
    expected = CS.measure(_pair(_t()), _t_parts(), 1.0, "fdm")
    for factor, mm in ((0.1, 10.0), (1 / 25.4, 25.4)):
        whole = _scaled(_pair(_t()), factor)
        parts = [_scaled(p, factor) for p in _t_parts()]
        r = CS.measure(whole, parts, mm, "fdm")
        assert r["before"] == expected["before"] and r["after"] == expected["after"]
        assert r["saved_percent"] == 100


def test_resin_measures_the_same_flat_underside():
    r = CS.measure(_pair(_t()), _t_parts(), 1.0, "resin")
    assert r["technology"] == "resin" and r["before"]["support_cm3"] == T_SUPPORT_CM3


def test_a_figure_with_an_arm_cut_off_saves_the_arm_and_keeps_what_a_ball_needs():
    """A torso with an arm out to one side (underside 20 x 4 mm at 20 mm: 1.6 cm3) and a ball
    beside it, which needs the same support however it is stood."""
    torso, arm = _box(10, 10, 30), _box(20, 4, 4, (15, 0, 20))
    ball = trimesh.creation.icosphere(subdivisions=4, radius=25)
    ball.apply_translation([80, 0, 25])
    whole = trimesh.util.concatenate([torso, arm, ball])
    r = CS.measure(_pair(whole), [_pair(torso), _pair(arm), _pair(ball)], 1.0, "fdm")
    ball_mm3 = _ball_support_mm3(25.0)
    assert r["before"]["support_cm3"] == pytest.approx((1600 + ball_mm3) / 1000, rel=0.04)
    assert r["after"]["support_cm3"] == pytest.approx(ball_mm3 / 1000, rel=0.04)
    want = 100 * 1600 / (1600 + ball_mm3)
    assert abs(r["saved_percent"] - want) <= 4
    assert 0 < r["saved_percent"] < 100 and "more support" not in r["note"]


def test_a_split_that_needs_more_support_gives_a_negative_number_and_says_so_plainly():
    ball = trimesh.creation.icosphere(subdivisions=4, radius=25)
    r = CS.measure(_pair(ball), [_pair(ball), _pair(ball)], 1.0, "fdm")
    assert -112 <= r["saved_percent"] <= -85, r
    assert "need more support than the whole model" in r["note"]
    assert "space under overhangs, not what a slicer will use" in r["note"]


# ---------------------------------------------------------------- the line for "almost none"
def test_a_whole_that_needs_almost_no_support_gives_no_percentage():
    box = _pair(_box(20, 20, 20))
    r = CS.measure(box, [box], 1.0, "fdm")
    assert r["saved_percent"] is None and r["before"]["support_cm3"] == 0.0
    assert "almost no support" in r["note"] and "not what a slicer will use" in r["note"]
    ball = trimesh.creation.icosphere(subdivisions=3, radius=10)         # 0.2 cm3: under the line
    small = CS.measure(_pair(ball), [_pair(ball)], 1.0, "fdm")
    assert 0 < small["before"]["support_cm3"] < CS.NEAR_NONE_CM3 and small["saved_percent"] is None
    assert "more" not in small["note"] or "cm³ more" in small["note"]


def test_just_over_the_line_a_percentage_is_given():
    arm_t = CS.measure(_pair(_t()), _t_parts(), 1.0, "fdm")
    assert arm_t["saved_percent"] is not None and arm_t["before"]["support_cm3"] >= CS.NEAR_NONE_CM3


# ---------------------------------------------------------------- awkward parts
def test_a_part_too_small_a_flat_sheet_or_a_triangle_is_measured_as_it_lies():
    tiny = _pair(_box(0.2, 0.2, 0.2))
    sheet = (np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], float), np.array([[0, 1, 2], [0, 2, 3]]))
    one = (np.array([[0, 0, 0], [5, 0, 0], [0, 5, 0]], float), np.array([[0, 1, 2]]))
    r = CS.measure(_pair(_t()), _t_parts() + [tiny, sheet, one], 1.0, "fdm")
    assert r["saved_percent"] == 100
    assert "3 parts are too small or too flat to stand another way and measured as it lies" in r["note"]


def test_an_open_part_is_measured_and_named():
    box = _box(10, 10, 20)
    keep = np.abs(box.face_normals[:, 2] - 1) > 1e-6        # no lid
    hole = (np.array(box.vertices), np.array(box.faces)[keep])
    r = CS.measure(_pair(_t()), [hole, _pair(_box(40, 10, 5))], 1.0, "fdm")
    assert r["saved_percent"] is not None and "1 part is not closed" in r["note"]


def test_a_part_with_no_faces_is_left_out_and_said():
    r = CS.measure(_pair(_t()), _t_parts() + [(np.zeros((0, 3)), np.zeros((0, 3), dtype=int))], 1.0, "fdm")
    assert r["saved_percent"] == 100 and "no surface" in r["note"]


def test_many_parts_are_all_counted_and_too_many_is_refused():
    seen = []
    parts = [_pair(_box(5, 5, 5)) for _ in range(60)]
    r = CS.measure(_pair(_box(20, 20, 20)), parts, 1.0, "fdm", progress=lambda done, total: seen.append((done, total)))
    assert r["after"]["support_cm3"] == 0.0 and r["after"]["tallest_mm"] == 5.0
    assert seen[0] == (1, 61) and seen[-1] == (61, 61) and [d for d, _ in seen] == sorted(d for d, _ in seen)
    with pytest.raises(CS.SavingsError, match="Up to 200 parts"):
        CS.measure(_pair(_box(5, 5, 5)), [parts[0]] * (CS.MAX_PARTS + 1), 1.0, "fdm")


def test_a_large_part_is_ranked_on_a_sample_and_the_note_says_so():
    from engine import orient_print as OP

    ball = trimesh.creation.icosphere(subdivisions=7, radius=20)
    assert len(ball.faces) > OP.SAMPLE_FACES
    r = CS.measure(_pair(ball), [_pair(ball)], 1.0, "fdm")
    assert "ranked on a sample" in r["note"] and r["after"]["support_cm3"] > 0


# ---------------------------------------------------------------- stopping
def test_stop_gives_up_with_the_apps_cancel_error_before_the_next_part():
    calls = []

    def stop():
        calls.append(1)
        return len(calls) > 2          # the whole, the first part, then stop

    with pytest.raises(Cancelled):
        CS.measure(_pair(_t()), _t_parts(), 1.0, "fdm", stop=stop)
    assert len(calls) == 3
    with pytest.raises(Cancelled):
        CS.measure(_pair(_t()), _t_parts(), 1.0, "fdm", stop=lambda: True)


# ---------------------------------------------------------------- what is asked is checked
def test_bad_requests_are_refused_in_words():
    whole, parts = _pair(_t()), _t_parts()
    for kw, text in (({"technology": "sla"}, "fdm"), ({"mm": 0}, "millimetres"), ({"mm": float("nan")}, "millimetres"),
                     ({"mm": "x"}, "millimetres"), ({"parts": []}, "Draw a cut")):
        args = {"whole": whole, "parts": parts, "mm": 1.0, "technology": "fdm", **kw}
        with pytest.raises(CS.SavingsError, match=text):
            CS.measure(**args)
    with pytest.raises(CS.SavingsError, match="no surface"):
        CS.measure((np.zeros((0, 3)), np.zeros((0, 3), dtype=int)), parts, 1.0, "fdm")
    with pytest.raises(CS.SavingsError, match="corner it does not have"):
        CS.measure(whole, [(np.zeros((3, 3)), np.array([[0, 1, 5]]))], 1.0, "fdm")


# ---------------------------------------------------------------- nothing is changed
def test_the_inputs_are_not_changed():
    whole = _pair(_t())
    parts = _t_parts()
    ball = trimesh.creation.icosphere(subdivisions=2, radius=10)
    parts.append((ball.vertices.tolist(), ball.faces.tolist()))          # lists work as well as arrays
    snapshot = [(np.array(v), np.array(f)) for v, f in [whole] + parts]
    for v, f in [whole] + parts[:2]:
        v.flags.writeable = f.flags.writeable = False         # a read-only array must not trip it
    CS.measure(whole, parts, 1.0, "fdm")
    for (v, f), (v0, f0) in zip([whole] + parts, snapshot):
        assert np.array_equal(np.asarray(v), v0) and np.array_equal(np.asarray(f), f0)


def test_the_module_does_not_import_the_window_or_the_service():
    import ast

    with open(CS.__file__, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    named = {a.name.split(".")[0] if isinstance(n, ast.Import) else (n.module or "")
             for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert not named & {"app", "ui", "webview", "webbrowser"} and "engine.service" not in named


def test_what_turning_the_whole_model_alone_would_save_is_said():
    """A T standing on its foot needs supports under both arms; upside down it needs none, uncut."""
    import trimesh

    foot = trimesh.creation.box((10, 10, 30), trimesh.transformations.translation_matrix([0, 0, 15]))
    bar = trimesh.creation.box((50, 10, 10), trimesh.transformations.translation_matrix([0, 0, 35]))
    whole = trimesh.util.concatenate([foot, bar])
    got = CS.measure((whole.vertices, whole.faces), [(foot.vertices, foot.faces), (bar.vertices, bar.faces)], 1.0, "fdm")
    assert got["before"]["support_cm3"] > 10 and got["saved_percent"] == 100
    assert "not cut, the whole model would need 0 cm" in got["note"]
