"""
The calibration fit (2.4.13, PRD milestone M4): a printed card's measured colours fit
the mixing model, judged on tiles left out of the fit, and the fit then predicts every
preview, export and new card for the same printer and filaments.

Checked against answers known in advance: a card "measured" from a model with
different parameters must give those parameters' colours back; Prusa's own fitting
set must fit at least as well on Prusa's held-out prints as the published model does.
"""
import json
import os
import time
from pathlib import Path

import numpy as np
import pytest

from engine import colour_math as CM
from engine import printers
from engine.cmyk import calibrate as CAL
from engine.cmyk import card as CARD
from engine.cmyk import model as MODEL
from engine.cmyk import palette as PALETTE
from engine.cmyk import plan as MIX

FIXTURES = Path(__file__).parent / "fixtures" / "prusa_fdm_mixer"
P3C, A1_MINI = "bambu lab|p3c", "bambu lab|a1 mini"
# A printer that mixes unlike Prusa's XL: blends less, darkens more, is corrected less.
OTHER = MODEL.PRUSA_V7.with_(yn_n=2.3, l_intercept=-3.5, c_intercept=-11.0, peak_strength=1.15, hue_peak=5.0)


@pytest.fixture(autouse=True)
def scratch_settings(tmp_path, monkeypatch):
    """Settings in the test's own folder, never the real ones."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(printers, "_installed", list)


@pytest.fixture
def svc():
    from engine.service import MeshService
    service = MeshService(autosave=False)
    yield service
    service.close()


def _inks():
    return [dict(ink, tool=number) for number, ink in enumerate(MIX.DEFAULT_INKS, start=1)]


def _card(tmp_path, merge_de=PALETTE.MERGE_DE, name="card.3mf", extra=None) -> str:
    """A card's JSON as mixing_card writes it (without building the 3MF): its path."""
    inks = _inks()
    built = PALETTE.build([i["hex"] for i in inks], merge_de=merge_de)["recipes"]
    rows, cols = CARD.layout(len(built))
    tiles = [{"pos": CARD.position(k, cols), "parts": r["parts"],
              "label": PALETTE.label(r["parts"], [i["code"] for i in inks]),
              "predicted_hex": r["hex"], "predicted_lab": [round(float(v), 2) for v in r["lab"]]}
             for k, r in enumerate(built)]
    _, data = CARD.write_side_files(str(tmp_path / name), "test card", tiles, rows, cols, 0.12, 0.2, None, inks,
                                    extra)
    return data


def _measure(card, params, noise=0.0, seed=7, printed=None) -> dict:
    """What each tile of `card` prints as under `params`: {pos: hex}."""
    hexes = printed or [i["hex"] for i in card["inks"]]
    rgb = np.array([CM.hex_to_rgb(h) for h in hexes])
    lab = MODEL.mix_many(rgb, CAL._shares([t["parts"] for t in card["tiles"]], len(rgb)), params)
    lab = lab + np.random.default_rng(seed).normal(0.0, noise, lab.shape) if noise else lab
    return {t["pos"]: CM.lab_to_hex(v) for t, v in zip(card["tiles"], lab)}


def _prusa(name):
    """[(parts as [(hex, ratio)], measured Lab)] for every mix in a Prusa data set."""
    out = []
    for line in (FIXTURES / f"{name}-set.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            parts = [(c["hex"].upper(), c["ratio"]) for c in entry["combinations"]]
            if len(parts) > 1:
                out.append((parts, [entry["lab"]["L"], entry["lab"]["a"], entry["lab"]["b"]]))
    return out


# ====================================================================== the model, many at once
def _shares_of(recipes, n):
    shares = np.zeros((len(recipes), n))
    for row, recipe in enumerate(recipes):
        for ink, layers in recipe:
            shares[row, ink] = layers
    return shares


@pytest.mark.parametrize("exact", [False, True])
def test_the_vectorised_model_gives_what_the_one_at_a_time_model_gives(exact):
    inks = [i["hex"] for i in MIX.DEFAULT_INKS] + ["#FF6133", "#6A9139"]
    rgb = np.array([CM.hex_to_rgb(h) for h in inks])
    recipes = PALETTE.candidates(len(inks))
    for params in (MODEL.PRUSA_V7, OTHER):
        many = MODEL.mix_many(rgb, _shares_of(recipes, len(inks)), params, exact=exact)
        one = np.array([MODEL.mix([(inks[i], k) for i, k in r], params, exact=exact)["lab"] for r in recipes])
        assert np.abs(many - one).max() < 1e-9
        assert [CM.lab_to_hex(v) for v in many] == [CM.lab_to_hex(v) for v in one]
    # Shares that are not whole layers, too.
    shares = np.random.default_rng(3).uniform(0.05, 1.0, (50, 3))
    many = MODEL.mix_many(rgb[:3], shares, exact=exact)
    one = np.array([MODEL.mix(list(zip(inks[:3], row)), exact=exact)["lab"] for row in shares])
    assert np.abs(many - one).max() < 1e-9


def test_the_exact_model_skips_only_the_rounding_and_moves_smoothly():
    parts = [("#009BC3", 1), ("#F6B921", 1)]
    assert MODEL.mix(parts)["hex"] == MODEL.mix(parts, exact=False)["hex"] == "#519E5F"   # Prusa's own answer
    assert np.array_equal(MODEL.mix(parts)["lab"], MODEL.mix(parts, exact=False)["lab"])
    rounded, exact = MODEL.mix(parts)["lab"], MODEL.mix(parts, exact=True)["lab"]
    assert 0 < float(CM.delta_e2000(rounded, exact)) < 1.0
    # A step far smaller than one sRGB level moves the exact answer but not the rounded one.
    nudged = MODEL.PRUSA_V7.with_(yn_n=3.0001)
    assert not np.allclose(MODEL.mix(parts, nudged, exact=True)["lab"], exact)
    assert np.allclose(MODEL.mix(parts, nudged)["lab"], rounded)


def test_params_go_to_a_dict_and_back_and_odd_values_are_refused():
    assert MODEL.Params.from_dict(OTHER.to_dict()) == OTHER
    assert MODEL.Params.from_dict({}) == MODEL.PRUSA_V7
    assert MODEL.Params.from_dict({"yn_n": 2.5, "colour": "blue"}) == MODEL.PRUSA_V7.with_(yn_n=2.5)
    for bad in ({"yn_n": float("nan")}, {"yn_n": 0.5}, {"peak_strength": 9}, {"hue_peak": "lots"},
                {"l_knee": float("inf")}, {"yn_n": True}):
        with pytest.raises(ValueError, match="must lie between"):
            MODEL.Params.from_dict(bad)
    with pytest.raises(ValueError):
        MODEL.Params.from_dict(["yn_n", 3])
    # The published values lie inside every bound, not on one.
    for name, (low, high) in {**MODEL.FIT_BOUNDS, **MODEL.FIXED_BOUNDS}.items():
        assert low < getattr(MODEL.PRUSA_V7, name) < high, name
    assert set(CAL.FIT) == set(MODEL.FIT_BOUNDS) == set(CAL.FIT_SCALE)


# ====================================================================== the fit
def test_a_card_measured_from_another_printer_is_recovered(tmp_path):
    card = CAL.read_card(_card(tmp_path, merge_de=0))
    assert len(card["tiles"]) == 45
    result = CAL.fit(card, _measure(card, OTHER, noise=0.5))
    assert result["after"]["median"] < 1.5
    assert result["after"]["median"] < result["before"]["median"] - 0.5
    assert result["check"]["median"] < 1.5 and result["check"]["count"] == 40
    assert result["better"] is True and not result["notes"]
    assert result["tiles"] == 45 and result["mixed"] == 40
    # The colours come back, not just a good score: every tile predicted near its truth.
    truth = _measure(card, OTHER)
    fitted = {t["pos"]: t["fitted_hex"] for t in result["per_tile"]}
    worst = max(float(CM.delta_e2000(CM.hex_to_lab(truth[p]), CM.hex_to_lab(fitted[p]))) for p in truth)
    assert worst < 3.0
    assert set(result["per_tile"][0]) == {"pos", "label", "predicted_hex", "measured_hex", "fitted_hex",
                                          "de_before", "de_after"}


def test_a_full_card_fits_with_its_check_in_well_under_three_seconds(tmp_path):
    card = CAL.read_card(_card(tmp_path, merge_de=0))
    measured = _measure(card, OTHER, noise=0.5)
    CAL.fit(card, measured)                       # SciPy's first import is not the fit's time
    started = time.perf_counter()
    CAL.fit(card, measured)
    assert time.perf_counter() - started < 3.0


def test_the_same_measurements_always_give_the_same_fit(tmp_path):
    card = CAL.read_card(_card(tmp_path))
    measured = _measure(card, OTHER, noise=0.8)
    assert CAL.fit(card, measured) == CAL.fit(card, measured)


def test_fitted_to_prusas_fitting_set_it_does_no_worse_on_prusas_held_out_prints():
    fitting, holdout = _prusa("fitting"), _prusa("holdout")
    hexes = sorted({h for parts, _ in fitting for h, _ in parts})
    index = {h: i for i, h in enumerate(hexes)}
    params, info = CAL.fit_params(hexes, [[(index[h], r) for h, r in parts] for parts, _ in fitting],
                                  [lab for _, lab in fitting])
    assert info["settled"] and not info["edge"]

    def median(data, p):
        return float(np.median([float(CM.delta_e2000(MODEL.mix(parts, p)["lab"], lab)) for parts, lab in data]))
    assert median(holdout, params) <= median(holdout, MODEL.PRUSA_V7) + 0.3
    assert median(fitting, params) <= median(fitting, MODEL.PRUSA_V7) + 0.3


def test_too_few_measured_mixes_are_refused_with_how_many_are_needed(tmp_path):
    card = CAL.read_card(_card(tmp_path))
    measured = _measure(card, OTHER)
    pure = [t["pos"] for t in card["tiles"] if len(t["parts"]) == 1]
    mixed = [t["pos"] for t in card["tiles"] if len(t["parts"]) > 1]
    few = {p: measured[p] for p in pure + mixed[:5]}
    with pytest.raises(CAL.CalibrationError, match=r"Measure at least 6 of the mixed tiles \(the ones with two or "
                                                   r"three filaments\); 5 are filled in\."):
        CAL.fit(card, few)
    with pytest.raises(CAL.CalibrationError, match="1 is filled in"):
        CAL.fit(card, {mixed[0]: measured[mixed[0]]})
    assert CAL.fit(card, {p: measured[p] for p in mixed[:6]})["mixed"] == 6


def test_a_filaments_own_tile_sets_the_colour_it_prints_as(tmp_path):
    card = CAL.read_card(_card(tmp_path))
    printed = [i["hex"] for i in card["inks"]]
    printed[0] = "#1890B8"                                 # this cyan prints a little darker and duller
    measured = _measure(card, MODEL.PRUSA_V7, printed=printed)
    yellow = next(t["pos"] for t in card["tiles"] if t["parts"] == [[2, 1]])
    del measured[yellow]
    result = CAL.fit(card, measured)
    assert result["inks"][0]["printed_hex"] == "#1890B8" and result["inks"][0]["hex"] == "#009BC3"
    assert result["inks"][2]["printed_hex"] == result["inks"][2]["hex"] == "#F6B921"
    assert any(n.startswith(f"T3 Yellow's own tile ({yellow}) was not measured") for n in result["notes"])
    assert result["printed"][0] == "#1890B8"
    # Every mix with cyan in it is now predicted from the cyan that really prints.
    with_cyan = {t["pos"] for t in card["tiles"] if any(ink == 0 for ink, _ in t["parts"])}
    rows = [t for t in result["per_tile"] if t["pos"] in with_cyan]
    assert np.median([t["de_after"] for t in rows]) < 0.5 < np.median([t["de_before"] for t in rows])


def test_a_filament_that_shares_a_tile_with_a_look_alike_is_said_to_have_none(tmp_path):
    path = _card(tmp_path)
    data = json.load(open(path, encoding="utf-8"))
    data["inks"].append({"tool": 6, "hex": "#E4E4E6", "name": "Second white", "code": "W2"})
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    card = CAL.read_card(path)
    result = CAL.fit(card, _measure(card, OTHER))
    assert result["inks"][5]["printed_hex"] == "#E4E4E6"
    assert any(n.startswith("T6 Second white has no tile of its own on this card") for n in result["notes"])


def test_a_fit_no_better_than_the_card_is_reported_and_cannot_be_kept(tmp_path, svc):
    path = _card(tmp_path)
    card = CAL.read_card(path)
    measured = {t["pos"]: t["predicted_hex"] for t in card["tiles"]}
    # A third of the mixed tiles typed against the wrong colour altogether.
    for k, tile in enumerate(t for t in card["tiles"] if len(t["parts"]) > 1):
        if k % 3 == 0:
            light, a, b = CM.hex_to_lab(tile["predicted_hex"])
            measured[tile["pos"]] = CM.lab_to_hex([100 - light, -b, a])
    result = CAL.fit(card, measured)
    assert result["better"] is False and result["check"]["median"] >= result["before_mixed"]["median"]
    assert result["notes"][0].startswith("On tiles it was not fitted to, the fitted model is no closer")
    assert any("visibly different shade" in n and "colour difference" in n and "right tile" in n
               for n in result["notes"])

    from engine.service import ServiceError
    shown = svc.fit_mixing_calibration(path, measured, "", False)
    assert shown["success"] and shown["better"] is False and not shown["saved"]
    with pytest.raises(ServiceError, match="not kept.*fit again"):
        svc.fit_mixing_calibration(path, measured, "", True)
    assert svc.mixing_calibration("")["calibration"]["kept"] is False


# ====================================================================== reading what was measured
def test_every_written_form_of_a_measured_colour_is_read():
    positions = ["A1", "A2", "A3", "A4", "A5", "B1", "B2"]
    text = "\n".join(["Position, Measured", "", "# measured at noon", "A1 #aabbcc", "A2,#AABBCC", "a3;aabbcc",
                      "A4 lab 52.1 -30.2 10.0", "A5 rgb 12 200 34", "B1\t#abc", "B2: 112233"])
    found = CAL.parse_measured(text, positions)
    assert found == {"A1": "#AABBCC", "A2": "#AABBCC", "A3": "#AABBCC", "A4": CM.lab_to_hex([52.1, -30.2, 10.0]),
                     "A5": "#0CC822", "B1": "#AABBCC", "B2": "#112233"}
    # CIELAB is kept exactly when asked, not rounded to a screen colour.
    assert CAL.parse_measured("A4 lab 52.1 -30.2 10.0", positions, lab=True) == {"A4": [52.1, -30.2, 10.0]}
    # From the window's table: blank boxes are tiles not measured yet.
    assert CAL.parse_measured({"a1": "#aabbcc", "A2": "", "A3": None, "A4": "lab 50 0 0"}, positions) == \
        {"A1": "#AABBCC", "A4": CM.lab_to_hex([50, 0, 0])}
    assert CAL.parse_measured(None, positions) == {} and CAL.parse_measured("", positions) == {}


@pytest.mark.parametrize("text, said", [
    ("A1 #aabbcc\nA2 #aabbcc\nA3 #aabbcc\nA9 #12zz00",
     r"^Line 4 \(A9 #12zz00\) is not a colour\. Write it as #RRGGBB, then try again\.$"),
    ("A1 #aabbcc\nZ9 #123456", r"^Line 2 \(Z9 #123456\) names tile Z9, which is not on this card\."),
    ("A1 #aabbcc\n\nA1 #bbccdd", r"^Line 3 \(A1 #bbccdd\) gives tile A1 a second time \(line 1 gave it first\)"),
    ("A1 #aabbcc\n#aabbcc", r"^Line 2 \(#aabbcc\) does not start with a tile position such as A1"),
    ("A1 #aabbcc\nhello there", r"^Line 2 \(hello there\) does not start with a tile position"),
    ("A1 lab 150 0 0", r"^Line 1 \(A1 lab 150 0 0\) is not a colour"),
    ("A1 rgb 12 300 34", r"^Line 1 \(A1 rgb 12 300 34\) is not a colour"),
    ("A1 #aabbcc #ddeeff", r"^Line 1 \(A1 #aabbcc #ddeeff\) is not a colour"),
])
def test_a_line_that_cannot_be_read_is_refused_by_its_number(text, said):
    with pytest.raises(CAL.CalibrationError, match=said):
        CAL.parse_measured(text, ["A1", "A2", "A3", "A9"])


def test_a_bad_colour_from_the_table_names_its_tile():
    with pytest.raises(CAL.CalibrationError, match=r"^The colour for A2 \(#12zz00\) is not a colour"):
        CAL.parse_measured({"A1": "#aabbcc", "A2": "#12zz00"}, ["A1", "A2"])
    with pytest.raises(CAL.CalibrationError, match="not understood"):
        CAL.parse_measured(["A1 #aabbcc"], ["A1"])


# ====================================================================== reading the card
def test_a_card_written_by_meshwright_is_read_back_whole(tmp_path):
    card = CAL.read_card(_card(tmp_path))
    assert [i["code"] for i in card["inks"]] == ["C", "M", "Y", "W", "K"] and card["inks"][0]["tool"] == 1
    assert card["tiles"][0] == {"pos": "A1", "parts": [[0, 1]], "label": "C", "predicted_hex": "#009BC3",
                                "predicted_lab": card["tiles"][0]["predicted_lab"]}
    assert card["layer_mm"] == 0.12 and card["first_layer_mm"] == 0.2
    # A card from before 2.4.13 names no printer and no calibration.
    assert card["printer_id"] is None and card["printer"] is None and card["calibrated"] is False


@pytest.mark.parametrize("content, said", [
    ("not json at all", "This is not a Meshwright calibration card file. Choose the -card.json saved beside"),
    (json.dumps({"tiles": []}), "This is not a Meshwright calibration card file"),
    (json.dumps([1, 2, 3]), "This is not a Meshwright calibration card file"),
    (json.dumps({"written_by": "Meshwright", "inks": [{"hex": "#000000"}, {"hex": "#FFFFFF"}]}),
     r"damaged \(its list of tiles is missing\).*Make calibration card"),
    (json.dumps({"written_by": "Meshwright", "tiles": [{"pos": "A1"}]}), r"damaged \(its list of filaments"),
    (json.dumps({"written_by": "Meshwright", "inks": [{"hex": "#000000"}, {"hex": "#FFFFFF"}],
                 "tiles": [{"pos": "A1", "parts": [[5, 1]], "predicted_hex": "#000000"}]}),
     r"tile A1 names a filament the card does not have"),
    (json.dumps({"written_by": "Meshwright", "inks": [{"hex": "#000000"}, {"hex": "#FFFFFF"}],
                 "tiles": [{"pos": "A1", "parts": [[0, 1]], "predicted_hex": "#000000"},
                           {"pos": "A1", "parts": [[1, 1]], "predicted_hex": "#FFFFFF"}]}),
     r"tile 2 has no position of its own"),
])
def test_a_file_that_is_not_a_card_is_refused_in_words(tmp_path, content, said):
    path = tmp_path / "x-card.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(CAL.CalibrationError, match=said):
        CAL.read_card(str(path))
    with pytest.raises(CAL.CalibrationError, match="could not find nope-card.json"):
        CAL.read_card(str(tmp_path / "nope-card.json"))


# ====================================================================== where a calibration applies
def test_a_calibrated_palette_is_cached_apart_from_the_published_one():
    inks = [i["hex"] for i in MIX.DEFAULT_INKS]
    plain = PALETTE.build(inks)
    printed = ["#1890B8"] + inks[1:]
    calibrated = PALETTE.build(inks, params=OTHER, printed=printed)
    assert calibrated["recipes"][0]["hex"] == "#1890B8" and plain["recipes"][0]["hex"] == "#009BC3"
    assert [r["hex"] for r in calibrated["recipes"]] != [r["hex"] for r in plain["recipes"]]
    assert PALETTE.build(inks) == plain
    with pytest.raises(ValueError, match="one printed colour for each filament"):
        PALETTE.build(inks, printed=printed[:3])
    fitted = MODEL.Fitted(params=OTHER, printed=tuple(printed))
    found = MIX.plan(["#4A7A40"], None, model=fitted)
    assert found["inks"][0]["printed_hex"] == "#1890B8" and found["inks"][1]["printed_hex"] == "#C9378C"
    assert MIX.plan(["#4A7A40"])["inks"][0]["printed_hex"] == "#009BC3"


def _kept(svc, tmp_path, printer_id=P3C, params=OTHER):
    """A real card for `printer_id`, measured from `params`, fitted and kept: (card path, fit result)."""
    made = svc.mixing_card(str(tmp_path / "card.3mf"), printer_id)
    card = CAL.read_card(made["data"])
    text = "\n".join(f"{p} {h}" for p, h in _measure(card, params, noise=0.3).items())
    return made["data"], svc.fit_mixing_calibration(made["data"], text, printer_id, True)


def test_a_kept_calibration_predicts_the_preview_the_export_and_a_new_card(svc, tmp_path):
    from test_cmyk_export import _box_service

    before = svc.mix_preview(colours=["#4A7A40", "#808080"], printer_id=P3C)
    assert before["calibration"]["kept"] is False and before["calibration"]["applies"] is False
    assert before["mix"]["colours"][0]["pattern"] == \
        [ink for ink, layers in before["mix"]["colours"][0]["parts"] for _ in range(layers)]
    assert all(i["printed_hex"] == i["hex"] for i in before["mix"]["inks"])

    path, kept = _kept(svc, tmp_path)
    assert kept["saved"] and kept["better"] and kept["matches"]
    status = kept["calibration"]
    assert status["kept"] and status["applies"] and status["why"] == ""
    assert status["fitted"] == time.strftime("%Y-%m-%d") and status["layer_mm"] == 0.12
    assert status["after_median"] < status["before_median"] and status["tiles"] == kept["tiles"]
    entry = CAL.entry(P3C)
    assert entry["card"] == os.path.abspath(path) and [i["hex"] for i in entry["inks"]] == \
        [i["hex"] for i in MIX.DEFAULT_INKS]
    assert set(entry) >= {"inks", "params", "layer_mm", "first_layer_mm", "card", "fitted", "before_median",
                          "after_median", "check_median", "tiles"}

    after = svc.mix_preview(colours=["#4A7A40", "#808080"], printer_id=P3C)
    assert after["calibration"] == status
    predicted = MIX.plan(["#4A7A40", "#808080"], None,
                         model=MODEL.Fitted(MODEL.Params.from_dict(kept["params"]),
                                            tuple(i["printed_hex"] for i in kept["inks"])))
    assert [c["hex"] for c in after["mix"]["colours"]] == [c["hex"] for c in predicted["colours"]]
    assert [c["hex"] for c in after["mix"]["colours"]] != [c["hex"] for c in before["mix"]["colours"]]

    # No printer named: the generic tools have nothing kept, so the published model.
    assert svc.mix_preview(colours=["#4A7A40"])["calibration"]["kept"] is False

    _box_service(svc, tmp_path, "#4A7A40", "#808080")
    exported = svc.export_mixed(str(tmp_path / "box.3mf"), P3C)
    assert exported["calibrated"] is True
    assert "predicted with your calibration" in open(exported["readme"], encoding="utf-8").read()
    preview = svc.mix_preview(printer_id=P3C, layer_mm=0.12, first_layer_mm=0.2)
    assert preview["stats"] == exported["stats"]

    again = svc.mixing_card(str(tmp_path / "again.3mf"), P3C)
    data = json.load(open(again["data"], encoding="utf-8"))
    assert again["calibrated"] and data["calibrated"] is True and data["printer_id"] == P3C
    assert MODEL.Params.from_dict(data["params"]) == MODEL.Params.from_dict(kept["params"])
    assert "printed_hex" in data["inks"][0]
    assert "calibrated to a card you measured" in open(again["legend"], encoding="utf-8").read()

    forgot = svc.forget_mixing_calibration(P3C)
    assert forgot["forgotten"] and forgot["calibration"]["kept"] is False
    assert svc.mix_preview(colours=["#4A7A40", "#808080"], printer_id=P3C)["mix"] == before["mix"]
    assert svc.forget_mixing_calibration(P3C)["forgotten"] is False


def test_a_calibration_for_other_filaments_does_not_apply_and_says_why(svc, tmp_path):
    _kept(svc, tmp_path)
    tools = svc.cmyk_tools(P3C)["tools"]
    tools["slots"][2] = dict(tools["slots"][2], hex="#E0C000")             # another yellow on T3
    svc.set_cmyk_tools(P3C, tools)
    status = svc.mixing_calibration(P3C)["calibration"]
    assert status["kept"] and not status["applies"]
    assert status["why"] == ("Your calibration is for other filaments (T1 Cyan, T2 Magenta, T3 Yellow, T4 White, "
                             "T5 Black). Load those again, or make and measure a new card.")
    preview = svc.mix_preview(colours=["#4A7A40"], printer_id=P3C)
    assert preview["calibration"] == status
    assert all(i["printed_hex"] == i["hex"] for i in preview["mix"]["inks"])
    svc.set_cmyk_tools(P3C, None)
    assert svc.mixing_calibration(P3C)["calibration"]["applies"]


def test_a_calibration_edited_out_of_shape_is_not_used(svc, tmp_path):
    from engine import settings as SETTINGS
    _kept(svc, tmp_path)
    saved = SETTINGS.get(CAL.KEY)
    saved[P3C]["params"]["yn_n"] = 99
    SETTINGS.put(CAL.KEY, saved)
    status = svc.mixing_calibration(P3C)["calibration"]
    assert status["kept"] and not status["applies"] and "could not be read back" in status["why"]
    assert svc.mix_preview(colours=["#4A7A40"], printer_id=P3C)["calibration"]["applies"] is False


def test_a_card_is_judged_against_the_printer_and_filaments_now_loaded(svc, tmp_path):
    from engine.service import ServiceError
    made = svc.mixing_card(str(tmp_path / "card.3mf"), P3C)
    read = svc.read_mixing_card(made["data"], P3C)
    assert read["success"] and read["matches"] and read["why"] == ""
    assert read["printer_id"] == P3C and read["printer"] == "Bambu Lab P3C" and read["calibrated"] is False
    assert read["tiles"][0] == {"pos": "A1", "label": "C", "predicted_hex": "#009BC3", "inks": 1}
    assert read["mixed"] == sum(1 for t in read["tiles"] if t["inks"] > 1) and read["min_mixed"] == 6
    assert read["rows"] == made["rows"] and read["cols"] == made["cols"] and read["layer_mm"] == 0.12
    assert [i["code"] for i in read["inks"]] == ["C", "M", "Y", "W", "K"]

    other = svc.read_mixing_card(made["data"], A1_MINI)
    assert other["matches"] is False and other["why"].startswith(
        "This card was printed for the Bambu Lab P3C, but the Bambu Lab A1 mini is chosen.")
    card = CAL.read_card(made["data"])
    text = "\n".join(f"{p} {h}" for p, h in _measure(card, OTHER).items())
    shown = svc.fit_mixing_calibration(made["data"], text, A1_MINI, False)
    assert shown["success"] and shown["better"] and shown["matches"] is False
    with pytest.raises(ServiceError, match="printed for the Bambu Lab P3C"):
        svc.fit_mixing_calibration(made["data"], text, A1_MINI, True)

    # A card made before 2.4.13 (no printer in it) is judged by its filaments alone.
    old = _card(tmp_path, name="old.3mf")
    assert svc.read_mixing_card(old, P3C)["matches"] is True
    assert svc.read_mixing_card(old, A1_MINI)["why"].startswith("This card was made with other filaments (T1 Cyan")
    with pytest.raises(ServiceError, match="not a Meshwright calibration card"):
        bad = tmp_path / "bad.json"
        bad.write_text("{}", encoding="utf-8")
        svc.read_mixing_card(str(bad), P3C)
    with pytest.raises(ServiceError, match=r"Line 1 \(A1 #zz\) is not a colour"):
        svc.fit_mixing_calibration(made["data"], "A1 #zz", P3C)


# ====================================================================== the window's bridge
def test_the_window_opens_the_card_with_the_open_dialog_and_never_reads_when_it_is_cancelled(tmp_path,
                                                                                             monkeypatch):
    from test_workspace import _ws
    from webview.util import parse_file_type

    import app
    from app import AppApi
    for kind in app._CARD_JSON:
        parse_file_type(kind)                                # pywebview takes the filter as written
    api = AppApi(workspace=_ws())
    asked = []
    try:
        monkeypatch.setattr(api, "_dialog", lambda what, mode, **kw: asked.append((what, kw)) or None)
        assert api.read_mixing_card() == {"success": False, "canceled": True}
        assert asked[-1][1]["file_types"] == app._CARD_JSON
        path = _card(tmp_path)
        monkeypatch.setattr(api, "_dialog", lambda what, mode, **kw: path)
        read = api.read_mixing_card("", "")
        assert read["success"] and read["matches"] and read["path"] == os.path.abspath(path)
        card = CAL.read_card(path)
        measured = _measure(card, OTHER)
        shown = api.fit_mixing_calibration(path, measured, "", False)
        assert shown["success"] and shown["better"] and not shown["saved"]
        kept = api.fit_mixing_calibration(path, measured, "", True)
        assert kept["saved"] and api.mixing_calibration("")["calibration"]["applies"]
        assert api.forget_mixing_calibration("")["calibration"]["kept"] is False
        refused = api.fit_mixing_calibration(path, "A1 #aabbcc", "", False)
        assert refused["success"] is False and "Measure at least 6" in refused["error"]
    finally:
        api.ws.close()
