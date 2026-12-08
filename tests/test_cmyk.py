"""
Colour mixing: the colour maths, the re-implemented prusa-fdm-mixer model against
Prusa's own measurements, the recipe palette and the preview the service gives.
"""
import json
from math import comb
from pathlib import Path

import numpy as np
import pytest

from engine import colour_math as CM
from engine.cmyk import gamut as GAMUT
from engine.cmyk import model as MODEL
from engine.cmyk import palette as PALETTE
from engine.cmyk import plan as MIX

FIXTURES = Path(__file__).parent / "fixtures" / "prusa_fdm_mixer"


def _measured(name):
    """[(parts, measured Lab)] for every mix (two or more filaments) in a Prusa data set."""
    out = []
    for line in (FIXTURES / f"{name}-set.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            parts = [(c["hex"], c["ratio"]) for c in entry["combinations"]]
            if len(parts) > 1:
                lab = entry["lab"]
                out.append((parts, [lab["L"], lab["a"], lab["b"]]))
    return out


# ---------------------------------------------------------------- colour maths
# Sharma, Wu and Dalal (2005), table 1: the published CIEDE2000 test pairs, including
# the ones where the mean hue wraps round 0 degrees, which simple versions get wrong.
SHARMA = [
    ((50, 2.6772, -79.7751), (50, 0, -82.7485), 2.0425),
    ((50, 3.1571, -77.2803), (50, 0, -82.7485), 2.8615),
    ((50, 2.8361, -74.0200), (50, 0, -82.7485), 3.4412),
    ((50, -1.3802, -84.2814), (50, 0, -82.7485), 1.0000),
    ((50, 0, 0), (50, -1, 2), 2.3669),
    ((50, 2.49, -0.001), (50, -2.49, 0.0009), 7.1792),
    ((50, 2.49, -0.001), (50, -2.49, 0.0011), 7.2195),
    ((50, 2.5, 0), (50, 0, -2.5), 4.3065),
    ((50, 2.5, 0), (73, 25, -18), 27.1492),
    ((50, 2.5, 0), (61, -5, 29), 22.8977),
    ((50, 2.5, 0), (56, -27, -3), 31.9030),
    ((50, 2.5, 0), (58, 24, 15), 19.4535),
    ((50, 2.5, 0), (50, 3.1736, 0.5854), 1.0000),
    ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
    ((63.0109, -31.0961, -5.8663), (62.8187, -29.7946, -4.0864), 1.2630),
    ((90.8027, -2.0831, 1.4410), (91.1528, -1.6435, 0.0447), 1.4441),
    ((2.0776, 0.0795, -1.1350), (0.9033, -0.0636, -0.5514), 0.9082),
]


@pytest.mark.parametrize("one, two, expected", SHARMA)
def test_delta_e2000_matches_the_published_test_pairs(one, two, expected):
    assert float(CM.delta_e2000(one, two)) == pytest.approx(expected, abs=1e-4)
    assert float(CM.delta_e2000(two, one)) == pytest.approx(expected, abs=1e-4)


def test_delta_e2000_works_on_arrays_at_once():
    one = np.array([p[0] for p in SHARMA], dtype=float)
    two = np.array([p[1] for p in SHARMA], dtype=float)
    assert np.allclose(CM.delta_e2000(one, two), [p[2] for p in SHARMA], atol=1e-4)
    assert float(CM.delta_e2000((40, 10, -5), (40, 10, -5))) == 0.0


@pytest.mark.parametrize("hex_", ["#000000", "#FFFFFF", "#FF0000", "#00FF00", "#0000FF",
                                  "#AABBCC", "#123456", "#7F7F7F", "#009BC3"])
def test_hex_and_lab_go_round_and_back(hex_):
    assert CM.rgb_to_hex(CM.hex_to_rgb(hex_)) == hex_
    assert CM.lab_to_hex(CM.hex_to_lab(hex_)) == hex_


def test_known_colours_have_their_textbook_lab():
    assert np.allclose(CM.hex_to_lab("#FFFFFF"), [100, 0, 0], atol=0.01)
    assert np.allclose(CM.hex_to_lab("#000000"), [0, 0, 0], atol=0.01)
    assert np.allclose(CM.hex_to_lab("#FF0000"), [53.24, 80.09, 67.20], atol=0.05)


def test_a_bad_colour_says_what_a_colour_looks_like():
    for bad in ("nope", "#12345", "#GGHHII", ""):
        with pytest.raises(ValueError, match="#1F5FD0"):
            CM.hex_to_rgb(bad)
    assert CM.rgb_to_hex(CM.hex_to_rgb("#abc")) == "#AABBCC"


# ---------------------------------------------------------------- the mixing model
# The reference predictions in prusa-fdm-mixer's own C++ tests (cpp/test_prusa_fdm_mixer.cpp),
# which its TypeScript model produced.
PRUSA_REFERENCES = [
    ("#009bc3", 0.5, "#f6b921", 0.5, "#519E5F"),   # cyan + yellow
    ("#c9378c", 0.5, "#f6b921", 0.5, "#CC6545"),   # magenta + yellow
    ("#009bc3", 0.5, "#c9378c", 0.5, "#4A5E94"),   # cyan + magenta
    ("#252e2e", 0.5, "#e4e4e5", 0.5, "#636363"),   # black + white
    ("#007a9d", 0.5, "#b32326", 0.5, "#434446"),   # azure + red
    ("#007a9d", 0.75, "#f6b921", 0.25, "#1E7C6F"),  # azure-heavy + yellow
    ("#347644", 0.75, "#e2deda", 0.25, "#4F7E5A"),  # green-heavy + white
]


def test_the_port_reproduces_prusas_reference_predictions():
    exact = 0
    for a, ra, b, rb, expected in PRUSA_REFERENCES:
        got = MODEL.mix([(a, ra), (b, rb)])
        assert float(CM.delta_e2000(CM.hex_to_lab(got["hex"]), CM.hex_to_lab(expected))) < 1.0, (a, b, got)
        exact += got["hex"] == expected
    # One of the seven lands a hair over a half in one channel and rounds the other way.
    assert exact >= 6


def test_a_pure_filament_prints_as_itself():
    for parts in ([("#007a9d", 1.0)], [("#ff6338", 1.0), ("#252e2e", 0.0)], [("#009bc3", 1), ("#c9378c", 0), ("#f6b921", 0)]):
        assert MODEL.mix(parts)["hex"] == parts[0][0].upper()
    # Layer counts work as shares: 1 : 3 is a quarter and three quarters.
    assert MODEL.mix([("#009bc3", 1), ("#f6b921", 3)])["hex"] == MODEL.mix([("#009bc3", .25), ("#f6b921", .75)])["hex"]


def test_cmy_alone_makes_a_mid_tone_not_black():
    rgb = MODEL.mix([("#009bc3", 1), ("#c9378c", 1), ("#f6b921", 1)])["rgb"]
    assert 200 < rgb.sum() < 550


def test_a_bad_mix_is_refused():
    with pytest.raises(ValueError):
        MODEL.mix([])
    with pytest.raises(ValueError):
        MODEL.mix([("#000000", -1), ("#FFFFFF", 2)])
    with pytest.raises(ValueError):
        MODEL.mix([("#000000", 0), ("#FFFFFF", 0)])


def _errors(name, model):
    return np.array([float(CM.delta_e2000(model(parts), lab)) for parts, lab in _measured(name)])


def _naive(parts):
    """Averaging the sRGB numbers: what most slicers show."""
    total = sum(r for _, r in parts)
    return CM.rgb_to_lab(sum(CM.hex_to_rgb(h) * r for h, r in parts) / total)


def test_the_port_holds_on_prusas_held_out_prints():
    """
    The gate for this release: on mixes Prusa printed and measured but never fitted
    the model to, the port is as close as the model is (pinned at today's data: median
    DE2000 7.9 over 97 mixes, 6.8 over the two-filament ones) and clearly beats the
    plain average slicers show.
    """
    model = _errors("holdout", lambda parts: MODEL.mix(parts)["lab"])
    naive = _errors("holdout", _naive)
    assert len(model) >= 90
    assert np.median(model) < 8.2
    assert np.median(model) < np.median(naive) - 0.8
    assert (model < 10).sum() >= 60


def test_the_port_fits_prusas_fitting_set_as_published():
    # Prusa's methodology counts 48 two-colour mixes within DE 5; the set has grown by a few since.
    errors = _errors("fitting", lambda parts: MODEL.mix(parts)["lab"])
    assert len(errors) >= 115
    assert (errors < 5).sum() >= 45
    assert np.median(errors) < 7.0


# ---------------------------------------------------------------- the palette
@pytest.mark.parametrize("n, expected", [(2, 5), (3, 13), (4, 26), (5, 45), (7, 105), (9, 201)])
def test_recipe_counts_follow_the_formula(n, expected):
    assert PALETTE.candidate_count(n) == expected == n + 3 * comb(n, 2) + comb(n, 3)
    recipes = PALETTE.candidates(n)
    assert len(recipes) == expected and len(set(recipes)) == expected


def test_recipes_come_simplest_first():
    recipes = PALETTE.candidates(5)
    assert all(len(r) == 1 for r in recipes[:5])
    sizes = [(len(r), sum(k for _, k in r)) for r in recipes]
    assert sizes == sorted(sizes)
    assert {tuple(k for _, k in r) for r in recipes if len(r) == 2} == {(1, 3), (1, 1), (3, 1)}


def test_look_alike_recipes_are_merged_keeping_the_simpler():
    inks = [i["hex"] for i in MIX.DEFAULT_INKS]
    built = PALETTE.build(inks)
    assert built["candidates"] == 45
    assert len(built["recipes"]) + built["merged"] == 45
    # Every filament on its own is kept, and no two kept recipes look alike.
    assert [r["parts"] for r in built["recipes"][:5]] == [[[i, 1]] for i in range(5)]
    labs = np.array([r["lab"] for r in built["recipes"]])
    de = CM.delta_e2000(labs[:, None], labs[None, :])
    np.fill_diagonal(de, 99)
    assert de.min() >= PALETTE.MERGE_DE
    # A second spool of the same white is not a colour of its own (though in threes it
    # does make new ratios: white, white and cyan is one part cyan to two of white).
    twice = PALETTE.build(inks + ["#E4E4E6"])["recipes"]
    assert [[5, 1]] not in [r["parts"] for r in twice]
    # Nothing merged when asked not to.
    assert len(PALETTE.build(inks, merge_de=0)["recipes"]) == 45


def test_a_label_reads_as_layers():
    codes = ["C", "M", "Y"]
    assert PALETTE.label([[0, 1]], codes) == "C"
    assert PALETTE.label([[0, 1], [2, 3]], codes) == "C1 : Y3"
    assert PALETTE.label([[0, 1], [1, 1], [2, 1]], codes) == "C1 : M1 : Y1"


# ---------------------------------------------------------------- gamut and the plan
def test_the_nearest_recipe_is_found():
    recipes = [CM.hex_to_lab(h) for h in ("#FF0000", "#00FF00", "#0000FF")]
    best, de = GAMUT.nearest([CM.hex_to_lab("#EE1111"), CM.hex_to_lab("#0000FF")], recipes)
    assert list(best) == [0, 2] and de[1] == pytest.approx(0, abs=1e-9) and 0 < de[0] < 6
    best, de = GAMUT.nearest([], recipes)
    assert len(best) == 0
    with pytest.raises(ValueError):
        GAMUT.nearest([[50, 0, 0]], [])


def test_the_plan_matches_each_colour_and_says_what_is_out_of_reach():
    green = MODEL.mix([("#009BC3", 1), ("#F6B921", 1)])["hex"]
    found = MIX.plan([green, "#009BC3", "#00FF00"], shares=[0.5, 0.3, 0.2])
    assert [i["code"] for i in found["inks"]] == ["C", "M", "Y", "W", "K"]
    first, second, third = found["colours"]
    assert first["label"] == "C1 : Y1" and first["delta_e"] < 0.5 and not first["out_of_gamut"]
    assert second["label"] == "C" and second["hex"] == "#009BC3"
    # Screen green is far brighter than any mix of real filaments.
    assert third["out_of_gamut"] and third["delta_e"] > found["limit"]
    assert found["out_of_gamut"] == 1 and found["out_of_gamut_share"] == pytest.approx(0.2)
    assert found["worst"] == third["delta_e"]


def test_inks_get_short_codes_of_their_own():
    found = MIX.plan(["#808080"], inks=["#FF0000", "#EE0000", {"hex": "#0000FF", "code": "b!"}])
    codes = [i["code"] for i in found["inks"]]
    assert codes[2] == "B" and codes[0] != codes[1] and len(set(codes)) == 3
    with pytest.raises(ValueError, match="between 2 and 9"):
        MIX.plan(["#808080"], inks=["#FF0000"])
    with pytest.raises(ValueError, match="#1F5FD0"):
        MIX.plan(["#808080"], inks=["#FF0000", "red"])


# ---------------------------------------------------------------- the service
def test_the_service_previews_the_models_colours_without_changing_anything(tmp_path):
    from engine.service import ServiceError
    from tests.test_filament_changes import _painted_service

    svc = _painted_service(tmp_path)
    with pytest.raises(ServiceError, match="reduced to filaments"):
        svc.mix_preview()
    assert svc.reduce_colours(6)["success"]
    before = (svc.current.id, len(svc.history), svc.current.paint["slots"].copy())

    out = svc.mix_preview()
    mix = out["mix"]
    assert out["success"] and out["state_id"] == before[0]
    assert [c["slot"] for c in mix["colours"]] == list(range(1, 7))
    assert all(c["asked"] == e["hex"] for c, e in zip(mix["colours"], svc.current.paint["palette"]))
    assert 0 <= mix["out_of_gamut_share"] <= 1
    # Nothing changed: no new step, the same paint.
    assert (svc.current.id, len(svc.history)) == before[:2]
    assert np.array_equal(svc.current.paint["slots"], before[2])

    # Other inks, and colours asked about directly with no model needed.
    two = svc.mix_preview(inks=["#FFFFFF", "#000000"])["mix"]
    assert len(two["inks"]) == 2 and two["candidates"] == 5
    from engine.service import MeshService
    loose = MeshService(autosave=False).mix_preview(colours=["#808080"])
    assert loose["success"] and "state_id" not in loose and len(loose["mix"]["colours"]) == 1

    with pytest.raises(ServiceError, match="at most 9"):
        svc.mix_preview(inks=["#000000"] * 10)
    with pytest.raises(ServiceError, match="Check the colours"):
        svc.mix_preview(inks=["#000000", "blue"])
