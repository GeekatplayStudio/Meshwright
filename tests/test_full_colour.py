"""
Full colour (2.4.13): the model's own colours grouped into up to 64, each printed as a
free-share mix of the colour filaments, and the two ways to write it: Bambu Studio's
mixed filaments (paint states above the tools, `mixed_filament_definitions`) and the
layer bands any slicer reads.

Where a number can be worked out by hand or a second way, it is: the paint codes are
Bambu Studio's own table, the layer cycle is re-run the way Bambu Studio counts it (in
integer micrometres per layer), and the definitions are read back by a parser written
here from the format's rules rather than by the code that wrote them.
"""
import json
import math
import os
import re
import time
import zipfile

import numpy as np
import pytest
import trimesh
from PIL import Image

from engine import colour_export as CE
from engine import colour_math as CM
from engine import filament_changes as FCH
from engine import printers, threemf
from engine.cmyk import export as MIXOUT
from engine.cmyk import fullcolour as FULL
from engine.cmyk import model as MODEL
from engine.cmyk import palette as PALETTE
from engine.cmyk import plan as MIX

P3C, A1_MINI, ENDER = "bambu lab|p3c", "bambu lab|a1 mini", "creality|ender 3 v3"
INKS = [dict(i) for i in MIX.DEFAULT_INKS]


@pytest.fixture(autouse=True)
def scratch_settings(tmp_path, monkeypatch):
    """Settings and save history in the test's own folder, never the real ones."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(printers, "_installed", list)


@pytest.fixture
def svc():
    from engine.service import MeshService
    service = MeshService(autosave=False)
    service.remember_saves = False
    yield service
    service.close()


def _fine_hex(parts):
    """The printed colour of one fine recipe from the default inks."""
    return next(r["hex"] for r in PALETTE.build([i["hex"] for i in INKS], ratios="fine")["recipes"]
                if r["parts"] == [list(p) for p in parts])


# ====================================================================== paint codes to 96
@pytest.mark.parametrize("state, code", [(1, "4"), (2, "8"), (3, "0C"), (17, "EC"), (18, "0FC"), (33, "0FFC"),
                                         (80, "2FFFFFC"), (96, "3FFFFFFC")])
def test_paint_codes_follow_bambu_studios_rule_up_to_the_last_mixed_filament(state, code):
    assert CE.paint_code(state) == code
    assert threemf.paint_state(code) == state


def test_every_state_reads_back_as_itself_and_none_past_96_is_written():
    assert all(threemf.paint_state(CE.paint_code(s)) == s for s in range(1, 97))
    with pytest.raises(ValueError):
        CE.paint_code(97)
    with pytest.raises(ValueError):
        CE.paint_code(0)


def test_an_ordinary_3mf_still_holds_32_filaments_and_project_settings_never_claim_bambu_studio(tmp_path):
    mesh = trimesh.creation.box((10, 10, 10))
    palette = [{"hex": "#112233", "name": str(n)} for n in range(33)]
    with pytest.raises(ValueError, match="at most 32"):
        CE.write_3mf(mesh, np.ones(12, int), palette, str(tmp_path / "a.3mf"))
    with pytest.raises(ValueError, match="must not say it was made by Bambu Studio"):
        CE.write_3mf(mesh, np.ones(12, int), palette[:2], str(tmp_path / "b.3mf"), project_settings={},
                     application="BambuStudio-01.10.00.00")
    assert not os.listdir(tmp_path)
    # Meshwright's own label, the default, may carry them.
    CE.write_3mf(mesh, np.ones(12, int), palette[:2], str(tmp_path / "c.3mf"), project_settings={})
    with zipfile.ZipFile(tmp_path / "c.3mf") as archive:
        assert CE.PROJECT_SETTINGS in archive.namelist()
        assert f'name="Application">{CE.APPLICATION}<' in archive.read("3D/3dmodel.model").decode()


# ====================================================================== fine recipes
def test_the_fine_grid_is_each_ink_and_every_pair_and_triple_in_fives_down_to_ten_percent():
    built = PALETTE.build([i["hex"] for i in INKS], ratios="fine")
    found = PALETTE.fine_candidates(5)
    assert built["candidates"] == len(found) == PALETTE.fine_candidate_count(5)
    pairs = [r for r in found if len(r) == 2]
    triples = [r for r in found if len(r) == 3]
    assert len([r for r in found if len(r) == 1]) == 5 and len(pairs) == 10 * 17
    # Every triple in fives with each at least 10 % (120 a triple), less those whose
    # rounded shares would repeat only past MAX_CYCLE layers.
    assert 10 * 40 < len(triples) < 10 * 120
    for recipe in found:
        shares = [p for _, p in recipe]
        assert sum(shares) == 100 and all(isinstance(p, int) for p in shares)
        assert len(PALETTE.cycle(recipe)) <= PALETTE.MAX_CYCLE
        if len(recipe) == 2:
            assert 10 <= shares[1] <= 90 and shares[1] % 5 == 0
        if len(recipe) == 3:
            assert min(shares) >= 10 and all(p % 5 == 0 for p in shares)
    # The tenths are all there: they cycle in ten layers or fewer.
    assert ((0, 50), (3, 40), (4, 10)) in found and ((0, 60), (1, 20), (2, 20)) in found
    assert [r["hex"] for r in built["recipes"][:5]] == [i["hex"] for i in INKS], "an ink alone prints as itself"
    # Look-alikes go at DE 1, not 3.
    labs = np.array([r["lab"] for r in built["recipes"]])
    de = CM.delta_e2000(labs[:, None], labs[None])
    np.fill_diagonal(de, 99)
    assert de.min() >= PALETTE.FINE_MERGE_DE and built["merged"] == len(found) - len(built["recipes"])


def test_a_warm_brown_prints_brown_not_a_neutral_grey():
    # A raccoon's fur (a Tripo figure): with triples only in tens from 20 % it printed as
    # White 55 + Black 45, a cold grey nine DE2000 away. Fives from 10 % reach a brown.
    found = MIX.plan(["#7B6A5F"], INKS, ratios="fine")["colours"][0]
    assert found["delta_e"] < 5 and not found["out_of_gamut"]
    assert {INKS[i]["code"] for i, _ in found["parts"]} != {"W", "K"}


def test_the_fine_colours_are_the_published_model_row_by_row():
    built = PALETTE.build([i["hex"] for i in INKS], ratios="fine")["recipes"]
    for recipe in built[::17]:
        one = MODEL.mix([(INKS[i]["hex"], p) for i, p in recipe["parts"]])
        assert recipe["hex"] == one["hex"]
        assert np.allclose(recipe["lab"], one["lab"], atol=1e-9)


def test_the_layer_recipes_are_unchanged_by_the_fine_ones():
    old = PALETTE.build([i["hex"] for i in INKS])
    assert old["candidates"] == 45 and old["recipes"][5]["parts"] == [[0, 1], [1, 1]]
    assert PALETTE.build([i["hex"] for i in INKS], 3.0) == old
    found = MIX.plan(["#33AA55"], INKS)
    assert "ratios" not in found and "pattern" not in found["colours"][0]


# ====================================================================== the layer cycle
@pytest.mark.parametrize("share, fraction", [(0.7, (7, 10)), (0.3, (3, 10)), (0.35, (1, 3)), (0.15, (1, 7)),
                                             (0.45, (4, 9)), (0.25, (1, 4)), (0.5, (1, 2)), (0.85, (6, 7))])
def test_shares_snap_to_the_nearest_fraction_with_at_most_ten_below(share, fraction):
    snapped = PALETTE.snap(share)
    assert (snapped.numerator, snapped.denominator) == fraction


def test_seventy_thirty_cycles_seven_and_three_layers_in_ten_spread_out():
    pattern = PALETTE.cycle([(0, 70), (2, 30)])
    assert len(pattern) == 10 and pattern.count(0) == 7 and pattern.count(2) == 3
    # Deficit round-robin, by hand: counters 0.7/0.3 each layer, the larger prints and
    # loses one, a tie going to the first.
    assert pattern == [0, 2, 0, 0, 0, 2, 0, 0, 2, 0]
    assert PALETTE.cycle([(1, 50), (3, 50)]) == [1, 3]
    assert PALETTE.cycle([(4, 100)]) == [4]
    assert PALETTE.cycle([(0, 40), (1, 30), (2, 30)]) == [0, 1, 2, 0, 1, 2, 0, 1, 2, 0]


def _round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


def _bambu_layers(percents, layer_mm: float, layers: int) -> list:
    """
    The component of each layer the way Bambu Studio's ToolOrdering counts it with
    sublayers off, written here from its description: each share snapped to the
    nearest p/q (q <= 10, first q wins a tie), the snapped shares scaled to one, then
    integer counters in micrometres: every layer each adds round(share * height), the
    largest (first on a tie) prints and loses the height.
    """
    shares = []
    for p in percents:
        r, best, error = p / 100.0, 0.0, 2.0
        for q in range(1, 11):
            k = min(max(_round_half_up(r * q), 0), q)
            if abs(k / q - r) < error:
                best, error = k / q, abs(k / q - r)
        shares.append(best)
    total = sum(shares)
    shares = [s / total for s in shares]
    height = _round_half_up(layer_mm * 1e6)
    counters, out = [0] * len(shares), []
    for _ in range(layers):
        counters = [c + _round_half_up(s * height) for c, s in zip(counters, shares)]
        chosen = max(range(len(counters)), key=lambda k: (counters[k], -k))
        counters[chosen] -= height
        out.append(chosen)
    return out


@pytest.mark.parametrize("layer_mm", [0.08, 0.12, 0.16, 0.2])
def test_the_cycle_is_the_one_bambu_studio_counts_on_even_layers_for_every_fine_recipe(layer_mm):
    for recipe in PALETTE.fine_candidates(5):
        if len(recipe) == 1:
            continue
        pattern = PALETTE.cycle(recipe)
        assert len(pattern) <= PALETTE.MAX_CYCLE, recipe
        position = {ink: k for k, (ink, _) in enumerate(recipe)}
        mine = [position[ink] for ink in pattern] * 3
        theirs = _bambu_layers([p for _, p in recipe], layer_mm, 3 * len(pattern))
        if len(pattern) <= 10:
            assert mine == theirs, (recipe, layer_mm)
        else:
            # Bambu counts in whole micrometres, so over a long repeat its rounding drifts a
            # layer here and there; each filament still gets its share of the repeat.
            assert all(abs(mine.count(k) - theirs.count(k)) <= 3 for k in range(len(recipe))), (recipe, layer_mm)


def test_each_ink_prints_its_snapped_share_of_the_cycle_and_the_first_layer_is_the_largest_share():
    for recipe in PALETTE.fine_candidates(5)[5:]:
        pattern = PALETTE.cycle(recipe)
        snapped = [PALETTE.snap(p / 100) for _, p in recipe]
        total = sum(snapped)
        for (ink, _), share in zip(recipe, snapped):
            assert pattern.count(ink) == share / total * len(pattern)
        biggest = max(recipe, key=lambda part: (part[1], -recipe.index(part)))[0]
        assert pattern[0] == biggest


def test_sublayers_are_in_ascending_tool_order_and_add_up_to_one_layer():
    assert PALETTE.sublayers([(2, 30), (0, 70)]) == [[0, 0.7], [2, 0.3]]
    assert sum(f for _, f in PALETTE.sublayers([(0, 20), (1, 30), (4, 50)])) == pytest.approx(1.0)


def test_a_fine_plan_says_the_mix_in_words_codes_cycle_and_sublayers():
    target = _fine_hex([(0, 70), (2, 30)])
    found = MIX.plan([target], INKS, ratios="fine")
    colour = found["colours"][0]
    assert found["ratios"] == "fine" and colour["delta_e"] <= 0.2       # the asked hex is the recipe's, rounded
    assert colour["parts"] == [[0, 70], [2, 30]] and colour["label"] == "C70 Y30"
    assert colour["words"] == "Cyan 70 % + Yellow 30 %"
    assert colour["pattern"] == PALETTE.cycle([(0, 70), (2, 30)]) and colour["sublayers"] == [[0, 0.7], [2, 0.3]]
    assert colour["cycle_hex"] == colour["hex"], "7/10 is exact, so the cycle prints the same colour"
    # 15 % black snaps to 1/7: the cycle's colour is worked out from what it really prints.
    grey = MIX.plan([_fine_hex([(3, 85), (4, 15)])], INKS, ratios="fine")["colours"][0]
    assert grey["parts"] == [[3, 85], [4, 15]] and grey["cycle_hex"] != grey["hex"]
    assert grey["cycle_hex"] == MODEL.mix([(INKS[3]["hex"], 6), (INKS[4]["hex"], 1)])["hex"]


# ====================================================================== Bambu Studio's mixed filament rows
def _parse_definitions(text: str, physical: int) -> list:
    """
    The external mixed_filament_definitions format read from its rules: rows split on
    ';', fields on ','; a, b, enabled, custom, b's percent; then tags g<ids> (single
    digits run together, or split by '/'), w<weights split by '/'>, m<mode>. A row is a
    virtual filament physical + 1 + its place among the valid enabled rows.
    """
    out = []
    for row in [r for r in text.split(";") if r.strip()]:
        fields = row.split(",")
        a, b, enabled, _custom, mix_b = (int(v) for v in fields[:5])
        tags = {f[0]: f[1:] for f in fields[5:]}
        assert enabled == 1 and 1 <= a <= physical and 1 <= b <= physical and a != b
        if "g" in tags:
            ids = [int(v) for v in tags["g"].split("/")] if "/" in tags["g"] else [int(c) for c in tags["g"]]
            weights = [int(v) for v in tags["w"].split("/")]
            assert tags.get("m") == "0" and len(ids) == len(weights) == 3
            parts = list(zip(ids, weights))
        else:
            parts = [(a, 100 - mix_b), (b, mix_b)]
        out.append({"state": physical + 1 + len(out), "parts": [list(p) for p in parts]})
    return out


def _recipe(*parts):
    return {"parts": [list(p) for p in parts]}


def test_two_and_three_ink_mixes_become_rows_with_their_states_after_the_tools():
    recipes = [_recipe((0, 70), (2, 30)), _recipe((3, 100)), _recipe((0, 40), (1, 30), (2, 30)),
               _recipe((1, 50), (4, 50)), _recipe((0, 70), (2, 30))]
    states, rows, text = MIXOUT.mixed_definitions(recipes, [1, 2, 3, 4, 5], 7)
    assert text == "1,3,1,1,30;1,2,1,1,50,g123,w40/30/30,m0;2,5,1,1,50"
    assert states == [8, 4, 9, 10, 8], "a pure colour paints its tool; the same mix shares one row"
    assert [r["state"] for r in rows] == [8, 9, 10]
    assert _parse_definitions(text, 7) == [{"state": r["state"], "parts": r["parts"]} for r in rows]
    assert rows[0]["parts"] == [[1, 70], [3, 30]]


def test_tool_numbers_follow_the_printers_tools_and_two_digit_ids_use_slashes():
    # Colour inks on tools 2, 3, 9, 10, 12 (the others support or spare).
    numbers = [2, 3, 9, 10, 12]
    states, _, text = MIXOUT.mixed_definitions([_recipe((0, 20), (3, 40), (4, 40)), _recipe((4, 100)),
                                                   _recipe((2, 85), (3, 15))], numbers, 12)
    assert text == "2,10,1,1,50,g2/10/12,w20/40/40,m0;9,10,1,1,15"
    assert states == [13, 12, 14]
    assert _parse_definitions(text, 12)[0]["parts"] == [[2, 20], [10, 40], [12, 40]]


def test_more_than_64_mixes_or_32_tools_are_refused_in_words():
    pairs = [_recipe((i, 100 - b), (j, b)) for i in range(5) for j in range(i + 1, 5) for b in range(15, 90, 5)]
    assert len(pairs) > 64
    with pytest.raises(MIXOUT.ExportError, match="more than the 64 Bambu Studio takes"):
        MIXOUT.mixed_definitions(pairs, [1, 2, 3, 4, 5], 7)
    with pytest.raises(MIXOUT.ExportError, match="at most 32 tools"):
        MIXOUT.mixed_definitions(pairs[:2], [1, 2, 3, 4, 5], 33)
    states, _, _ = MIXOUT.mixed_definitions(pairs[:64], [1, 2, 3, 4, 5], 32)
    assert max(states) == 96 == CE.MAX_PAINT_STATE


# ====================================================================== grouping the model's colours
def test_a_few_flat_colours_are_found_exactly_by_auto():
    colours = ["#009BC3", "#C9378C", "#F6B921", "#E4E4E5", "#252E2E", "#7FAA40"]
    rgb = np.repeat(np.array([CM.hex_to_rgb(c) for c in colours], dtype=np.uint8), [50, 40, 30, 20, 10, 5], axis=0)
    grouped = FULL.group(FULL.Colours(rgb, np.ones(len(rgb))), 0)
    assert grouped["auto"] and grouped["reached"] and grouped["count"] == 6
    # Zero to within floating-point rounding (a colour-distance sum can leave 1e-15 behind).
    assert grouped["radius"] == pytest.approx(0.0, abs=1e-9)
    found = sorted(CM.lab_to_hex(c) for c in grouped["centres"])
    assert found == sorted(colours)


def test_auto_takes_the_smallest_count_that_holds_the_colours_within_its_line():
    # A smooth ramp: more groups always fit closer, so the smallest that meets AUTO_DE
    # is the only right answer, and one fewer must miss it.
    t = np.linspace(0, 1, 4000)
    rgb = np.stack([40 + 200 * t, 200 - 150 * t, 80 + 100 * np.sin(6 * t) ** 2], axis=1).astype(np.uint8)
    colours = FULL.Colours(rgb, np.ones(len(rgb)))
    grouped = FULL.group(colours, 0)
    k = grouped["count"]
    assert grouped["reached"] and grouped["radius"] <= FULL.AUTO_DE and 2 < k < 64
    assert FULL._grouping(colours, k - 1)[2] > FULL.AUTO_DE
    # The radius is measured on the faces' own colours: worked out a second way here.
    centres, member, radius = FULL._grouping(colours, k)
    de = CM.delta_e2000(CM.rgb_to_lab(rgb.astype(float)), centres[member[colours.face_colour]])
    assert radius == pytest.approx(np.sort(de)[int(np.ceil(0.99 * len(de))) - 1], abs=1e-9)


def test_a_count_is_kept_to_and_a_model_with_fewer_colours_says_so():
    rgb = np.repeat(np.array([[200, 30, 30], [30, 30, 200], [240, 240, 240]], dtype=np.uint8), 10, axis=0)
    made = FULL.make(rgb, np.ones(30), INKS, count=16)
    assert made["clusters"] == 3 and not made["auto"]
    assert "only 3 different colours" in FULL.notes(made, 16, 0.0, 0)[0]


def test_a_narrow_gradient_still_gets_the_count_asked_for():
    """Review of 2.4.13: a 256-step grey ramp fills 32 five-bit bins, and was held to 32 groups."""
    grey = np.repeat(np.arange(256, dtype=np.uint8)[:, None], 3, axis=1)
    colours = FULL.Colours(grey, np.ones(256))
    assert colours.bins == 32
    grouped = FULL.group(colours, 64)
    assert grouped["count"] == 64
    assert FULL.group(colours, 16)["count"] == 16          # within the bins: grouped on them, as before


# ====================================================================== the service
def _sphere_uv(mesh, centre):
    v = mesh.vertices - centre
    r = np.linalg.norm(v, axis=1)
    return np.column_stack([(np.arctan2(v[:, 1], v[:, 0]) / (2 * np.pi)) % 1.0,
                            0.5 + np.arcsin(np.clip(v[:, 2] / r, -1, 1)) / np.pi])


def _textured_ball(tmp_path, image, subdivisions=4, name="ball.glb"):
    ball = trimesh.creation.icosphere(subdivisions=subdivisions, radius=20.0)
    ball.apply_translation((0, 0, 20))
    mesh = trimesh.Trimesh(ball.vertices, ball.faces, process=False,
                           visual=trimesh.visual.TextureVisuals(uv=_sphere_uv(ball, (0, 0, 20)),
                                                                image=Image.fromarray(image)))
    path = tmp_path / name
    mesh.export(path)
    return str(path)


def _gradient(size=256):
    x, y = np.meshgrid(np.linspace(0, 1, size), np.linspace(0, 1, size))
    return np.stack([60 + 150 * x, 200 - 120 * y, 90 + 100 * x * y], -1).astype(np.uint8)


def _coloured_box(tmp_path, colours_by_height, name="box.ply"):
    """A 10 mm box standing on z = 0, its vertex colours in bands by height."""
    mesh = trimesh.creation.box((10.0, 10.0, 10.0))
    mesh.apply_translation((0, 0, 5))
    for _ in range(3):
        mesh = mesh.subdivide()
    colours = np.full((len(mesh.vertices), 4), 255, np.uint8)
    for top, hex_ in colours_by_height:
        colours[mesh.vertices[:, 2] <= top + 1e-9, :3] = np.clip(np.round(CM.hex_to_rgb(hex_)), 0, 255)
    mesh.visual.vertex_colors = colours
    path = tmp_path / name
    mesh.export(path)
    return str(path)


def test_full_colour_groups_the_models_colours_and_gives_each_its_mix_in_one_step(svc, tmp_path):
    assert svc.load(_coloured_box(tmp_path, [(10, _fine_hex([(1, 50), (2, 50)])),
                                             (5, _fine_hex([(0, 70), (2, 30)]))]))["success"]
    steps = len(svc._states)
    out = svc.full_colour(0, 0, P3C)
    assert out["success"] and len(svc._states) == steps + 1 and out["operation"] == "full_colour"
    assert svc.history[-1]["colours"] == out["full_colour"]["colours"] == 2
    paint = svc.current.paint
    assert paint["mode"] == "full" and paint["ratios"] == "fine" and paint["printer_id"] == P3C
    assert [(i["code"], i["tool"]) for i in paint["inks"]] == [("C", 1), ("M", 2), ("Y", 3), ("W", 4), ("K", 5)]
    labels = sorted(e["recipe"]["label"] for e in paint["palette"])
    assert labels == ["C70 Y30", "M50 Y50"]
    for entry in paint["palette"]:
        recipe = entry["recipe"]
        assert recipe["asked"] == entry["hex"] and recipe["delta_e"] <= 1.0 and not recipe["out_of_gamut"]
        assert set(recipe) >= {"parts", "label", "words", "printed_hex", "delta_e", "out_of_gamut", "sublayers",
                               "pattern"}
    summary = out["colours"]["paint"]
    assert summary["count"] == 2 and summary["mode"] == "full" and "recipe" in summary["palette"][0]
    assert out["full_colour"]["mixed"] == 2 and out["full_colour"]["out_of_gamut"] == 0


@pytest.mark.parametrize("count, says", [(1, "Choose Auto, or a number of colours from 2 to 64"),
                                         (65, "from 2 to 64"), ("lots", "from 2 to 64"), (2.5, "from 2 to 64")])
def test_a_count_outside_auto_and_2_to_64_is_refused(svc, tmp_path, count, says):
    from engine.service import ServiceError
    svc.load(_coloured_box(tmp_path, [(10, "#ff0000"), (5, "#0000ff")]))
    with pytest.raises(ServiceError, match=says):
        svc.full_colour(count)


def test_a_model_without_colours_and_printers_that_cannot_mix_are_refused_in_words(svc, tmp_path):
    from engine.service import ServiceError
    trimesh.creation.box((10, 10, 10)).export(tmp_path / "plain.stl")
    svc.load(str(tmp_path / "plain.stl"))
    with pytest.raises(ServiceError, match="This model has no colours of its own. Paint it, or open a textured "
                                           "model, then try again."):
        svc.full_colour()
    svc.load(_coloured_box(tmp_path, [(10, "#ff0000"), (5, "#0000ff")]))
    with pytest.raises(ServiceError, match="holds one filament at a time"):
        svc.full_colour(0, 0.8, ENDER)
    with pytest.raises(ServiceError, match="between 2 and 9 filaments; 1 was given"):
        svc.full_colour(0, 0.8, "", ["#ff0000"])


def test_own_filaments_without_a_printer_are_tools_one_to_n_and_a_missing_white_is_said(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, [(10, "#ff8800"), (5, "#2244aa")]))
    out = svc.full_colour(0, 0, "", ["#00A0E0", "#E0007A", "#FFE000", "#202020"])
    assert out["success"]
    assert [i["tool"] for i in svc.current.paint["inks"]] == [1, 2, 3, 4]
    assert any("No filament is white" in n and "light tints" in n for n in out["full_colour"]["notes"])


def test_own_filaments_without_a_printer_are_exported_as_the_preview_mixed_them(svc, tmp_path):
    """Review of 2.4.13: with no printer the export wrote the generic five and re-mixed every colour."""
    own = ["#FF0000", "#FFE000", "#0000FF"]
    svc.load(_coloured_box(tmp_path, [(10, "#ff8800"), (5, "#2244aa")]))
    svc.full_colour(0, 0, "", own)
    preview = svc.mix_preview(own)["mix"]
    for given in (own, None):                                 # the panel's list, or the paint's own
        out = svc.export_full_colour(str(tmp_path / "own.3mf"), "", "mixed", inks=given)
        assert [f["hex"].upper() for f in out["filaments"] if f["role"] == "colour"] == own
        assert out["replanned"] == 0 and not any("mixed again" in n for n in out["notes"])
        assert [c["label"] for c in out["colours"]] == [c["label"] for c in preview["colours"]]
    # A printer named: its tools, and the colours mixed again are said.
    out = svc.export_full_colour(str(tmp_path / "p3c.3mf"), P3C, "mixed")
    assert out["replanned"] == 2 and any("2 of the 2 colours were mixed again" in n for n in out["notes"])


def test_a_textured_model_keeps_its_gradient_as_many_mixes(svc, tmp_path):
    assert svc.load(_textured_ball(tmp_path, _gradient()))["success"]
    out = svc.full_colour(0, 0.8, P3C)
    full = out["full_colour"]
    assert out["success"] and full["auto"] and 8 < full["colours"] <= 64
    assert full["reached"] and full["radius_de"] <= FULL.AUTO_DE
    assert full["mixed"] >= full["colours"] // 2
    paint = svc.current.paint
    assert len(paint["palette"]) == full["colours"] == int(paint["slots"].max())
    assert sum(e["share"] for e in paint["palette"]) == pytest.approx(1.0, abs=1e-3)
    sixteen = svc.full_colour(16, 0.8, P3C)["full_colour"]
    assert sixteen["clusters"] == 16 and sixteen["colours"] <= 16 and not sixteen["auto"]


# ====================================================================== the preview of a full paint
def test_the_preview_answers_from_the_paint_with_fine_shares_cycles_and_sublayers(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, [(10, _fine_hex([(1, 50), (2, 50)])), (5, _fine_hex([(0, 70), (2, 30)]))]))
    svc.full_colour(0, 0, P3C)
    preview = svc.mix_preview(printer_id=P3C, layer_mm=0.12, first_layer_mm=0.2)
    mix = preview["mix"]
    assert preview["ratios"] == mix["ratios"] == "fine" and mix["replanned"] == 0
    by_label = {c["label"]: c for c in mix["colours"]}
    c70 = by_label["C70 Y30"]
    assert c70["parts"] == [[0, 70], [2, 30]] and c70["words"] == "Cyan 70 % + Yellow 30 %"
    assert c70["pattern"] == [0, 2, 0, 0, 0, 2, 0, 0, 2, 0] and c70["sublayers"] == [[0, 0.7], [2, 0.3]]
    entry = next(e for e in svc.current.paint["palette"] if e["recipe"]["label"] == "C70 Y30")
    assert c70["hex"] == entry["recipe"]["printed_hex"] and c70["asked"] == entry["hex"]
    assert [i["printed_hex"] for i in mix["inks"]] == [i["hex"] for i in INKS]
    # The cycle count: layers 0-40 below 5 mm cycle C70 Y30 from the bed; layers 41-82 M50 Y50.
    assert preview["stats"]["layers"] == 83 and preview["stats_sublayers"]["changes"] > preview["stats"]["changes"]
    # Which filament tops each mix with Bambu's sublayers, and the order that tops them best.
    tops = preview["tops"]
    assert sorted(tops["order"]) == list(range(len(mix["inks"]))) and len(tops["inks"]) == len(mix["inks"])
    assert tops["best"] <= tops["now"] and isinstance(tops["offer"], bool)
    # Use this order only renumbers the filaments: every colour keeps its mix.
    words = {c["asked"]: sorted(c["words"].split(" + ")) for c in mix["colours"]}
    moved = svc.mix_preview(inks=[INKS[i] for i in (2, 0, 1, 4, 3)], layer_mm=0.12, first_layer_mm=0.2)
    assert {c["asked"]: sorted(c["words"].split(" + ")) for c in moved["mix"]["colours"]} == words
    # Without a printer named it is still the paint's own answer.
    assert svc.mix_preview()["mix"]["colours"] == mix["colours"]


def test_other_filaments_replan_every_colour_and_a_colour_changed_by_hand_replans_only_itself(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, [(10, _fine_hex([(1, 50), (2, 50)])), (5, _fine_hex([(0, 70), (2, 30)]))]))
    svc.full_colour(0, 0, P3C)
    cmyw = svc.mix_preview(printer_id=A1_MINI)["mix"]
    assert cmyw["replanned"] == 2 and [i["code"] for i in cmyw["inks"]] == ["C", "M", "Y", "W"]
    before = svc.mix_preview(printer_id=P3C)["mix"]["colours"]
    svc.set_filament_colour(2, "#20C040")
    # The edit mixes the changed colour itself (review of 2.4.13: its stored recipe
    # used to stay the old colour's), so the preview has nothing left to re-plan.
    stored = svc.current.paint["palette"][1]["recipe"]
    assert stored["asked"] == "#20C040"
    after = svc.mix_preview(printer_id=P3C)["mix"]
    assert after["replanned"] == 0 and after["colours"][0] == before[0]
    assert after["colours"][1]["asked"] == "#20C040" and after["colours"][1]["label"] != before[1]["label"]
    assert after["colours"][1]["label"] == stored["label"]
    added = svc.add_filament("#E0E040")["state_id"]
    assert svc.current.id == added and svc.current.paint["palette"][-1]["recipe"]["asked"] == "#E0E040"
    assert svc._full_summary(svc.current.paint, {})["colours"] == 3


def test_the_preview_of_an_old_paint_is_exactly_what_it_was(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, [(10, "#ff0000"), (5, "#0000ff")]))
    svc.reduce_colours(2, min_detail_mm=0)
    preview = svc.mix_preview(printer_id=P3C)
    assert "ratios" not in preview and "ratios" not in preview["mix"] and "stats_sublayers" not in preview
    assert all(" : " in c["label"] or len(c["parts"]) == 1 for c in preview["mix"]["colours"])


# ====================================================================== the mixed-filament 3MF
def _states_in_file(path):
    """(per-face paint state, filament colours) as engine/threemf.py reads the file."""
    archive = threemf._Archive(path)
    try:
        placed, _ = threemf._instances(archive, threemf._root_model(archive))
        settings = threemf._slicer_settings(archive)
        states = np.concatenate([threemf._filaments(obj, build_id, settings) for _, obj, _, build_id in placed])
        return states, settings[3]
    finally:
        archive.close()


def test_the_mixed_3mf_paints_every_face_with_its_tool_or_mixed_state_and_reads_back(svc, tmp_path):
    k_pure, mix = _fine_hex([(4, 100)]), _fine_hex([(0, 70), (2, 30)])
    svc.load(_coloured_box(tmp_path, [(10, k_pure), (5, mix)]))
    svc.full_colour(0, 0, P3C)
    before = (svc.current.id, len(svc._states))
    out = svc.export_full_colour(str(tmp_path / "full.3mf"), P3C)
    assert out["success"] and (svc.current.id, len(svc._states)) == before
    assert out["method"] == "mixed" and out["faces_after"] == out["faces_before"]
    assert out["layer_mm"] == 0.2 and out["first_layer_mm"] == 0.2
    assert out["mixes"] == [{"state": 8, "tools": [1, 3], "parts": [[1, 70], [3, 30]], "label": "C70 Y30",
                             "words": "Cyan 70 % + Yellow 30 %", "hex": mix}]

    with zipfile.ZipFile(out["path"]) as archive:
        project = json.loads(archive.read(CE.PROJECT_SETTINGS))
        model = archive.read("3D/3dmodel.model").decode("utf-8")
        saved = json.loads(archive.read(CE.PALETTE_ENTRY))
    assert set(project) == {"filament_colour", "filament_type", "mixed_filament_definitions"}
    assert project["filament_colour"] == ["#009BC3", "#C9378C", "#F6B921", "#E4E4E5", "#252E2E", "#808080",
                                          "#808080"]
    assert project["filament_type"] == ["PLA"] * 7 and project["mixed_filament_definitions"] == "1,3,1,1,30"
    application = re.search(r'name="Application">([^<]*)<', model).group(1)
    assert application.startswith("Meshwright-") and "BambuStudio" not in application
    assert saved["mixed"]["mode"] == "full" and saved["mixed"]["method"] == "mixed"
    assert [r["label"] for r in saved["mixed"]["recipes"]] and saved["mixed"]["definitions"] == "1,3,1,1,30"

    states, colours = _states_in_file(out["path"])
    st = svc.current
    below = st.mesh.triangles_center[:, 2] < 5.0
    lower_slot = int(np.bincount(st.paint["slots"][below]).argmax())
    lower = st.paint["palette"][lower_slot - 1]["recipe"]
    assert lower["label"] == "C70 Y30"
    expected = np.where(st.paint["slots"] == lower_slot, 8, 5)       # the mix, else black's own tool 5
    assert np.array_equal(states, expected)
    assert colours[7] == list(CM.hex_to_rgb(mix).astype(int)) and colours[4] == [0x25, 0x2E, 0x2E]
    # And as a model reopened: every face in the colour it prints as.
    again = threemf.read(out["path"])
    assert len(again.faces) == len(st.mesh.faces)
    assert {CE.FC.rgb_to_hex(c) for c in np.unique(again.face_rgb, axis=0)} == {mix, "#252E2E"}

    steps = out["slicer_steps"]
    assert steps[0].startswith("Open this file on its own in Bambu Studio 2.9.2 or later, on an empty plate")
    assert steps[1].startswith("In Snapmaker Orca, bring it in with File > Import") and "geometry only" in steps[1]
    assert steps[2].startswith("The filaments come in as T1 Cyan, T2 Magenta, T3 Yellow, T4 White, T5 Black and "
                               "1 mixed colour after them.")
    assert "'Mixed color sublayer' under Quality" in steps[3] and "0.2 mm layers with a 0.4 mm nozzle" in steps[3]
    assert "Save Project As" in steps[4]
    assert steps[-1] == "Mixed colours work best on upright walls; flat tops show one filament."
    with open(out["readme"], encoding="utf-8") as f:
        readme = f.read()
    assert all(s in readme for s in steps) and "Bambu Studio 2.9.2" in readme and "8  Cyan 70 % + Yellow 30 %" in readme
    assert "not yet" not in readme                                     # opened in Bambu Studio 2026-12-08


def test_notes_that_cannot_be_saved_do_not_fail_the_3mf_that_was(svc, tmp_path, monkeypatch):
    svc.load(_coloured_box(tmp_path, [(10, _fine_hex([(4, 100)])), (5, _fine_hex([(0, 70), (2, 30)]))]))
    svc.full_colour(0, 0, P3C)

    def locked(*_a, **_k):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(MIXOUT, "write_readme", locked)
    for method in ("mixed", "bands"):
        out = svc.export_full_colour(str(tmp_path / f"{method}.3mf"), P3C, method)
        assert out["success"] and out["readme"] is None and os.path.exists(out["path"])
        assert any("how-to-print notes could not be saved" in n for n in out["notes"])


def test_the_layer_bands_cut_each_mix_in_its_cycle_and_count_what_the_preview_counts(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, [(10, "#ff0000"), (5, "#0000ff")]))
    st = svc.current
    # Painted by triangle centre, as the 2.4.10 bands test paints its box: below 5 mm
    # the mix C70 Y30, above it magenta alone.
    slots = np.where(st.mesh.triangles_center[:, 2] < 5.0, 1, 2).astype(np.uint8)
    _push_hexes(svc, st, [_fine_hex([(0, 70), (2, 30)]), _fine_hex([(1, 100)])], slots)
    out = svc.export_full_colour(str(tmp_path / "bands.3mf"), P3C, "bands", backing="white")
    assert out["success"] and out["method"] == "bands" and out["mixes"] == []
    assert out["layer_mm"] == 0.12 and out["layers"] == 83 and out["faces_after"] > out["faces_before"]
    preview = svc.mix_preview(printer_id=P3C, layer_mm=0.12, first_layer_mm=0.2)
    assert out["stats"] == preview["stats"] == out["stats_cycle"]
    with zipfile.ZipFile(out["path"]) as archive:
        assert CE.PROJECT_SETTINGS not in archive.namelist()
    states, _ = _states_in_file(out["path"])
    with zipfile.ZipFile(out["path"]) as archive:
        text = archive.read("3D/3dmodel.model").decode("utf-8")
    vertices = np.array(re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', text), dtype=np.float64)
    faces = np.array(re.findall(r'<triangle v1="(\d+)" v2="(\d+)" v3="(\d+)"', text), dtype=np.int64)
    centre = vertices[faces].mean(axis=1)[:, 2]
    layer = np.floor(FCH.layer_coordinate(centre, 0.12, 0.2)).astype(np.int64)
    below = centre < 5.0
    cycle = np.array([1, 3, 1, 1, 1, 3, 1, 1, 3, 1])                    # C70 Y30 on tools 1 and 3
    assert np.array_equal(states[below], cycle[layer[below] % 10])
    assert (states[~below] == 2).all()
    assert out["slicer_steps"][0].startswith("Set the layer height to 0.12 mm and the first layer to 0.2 mm.")


def test_dithered_patches_mix_walls_and_tops_in_proportion_and_stay_closed(svc, tmp_path):
    svc.load(_coloured_box(tmp_path, [(10, "#ff0000"), (5, "#0000ff")]))
    st = svc.current
    slots = np.where(st.mesh.triangles_center[:, 2] < 5.0, 1, 2).astype(np.uint8)
    slots[st.mesh.triangles_center[:, 2] > 9.99] = 1                      # the flat top mixed too
    _push_hexes(svc, st, [_fine_hex([(0, 70), (2, 30)]), _fine_hex([(1, 100)])], slots)
    out = svc.export_full_colour(str(tmp_path / "dither.3mf"), P3C, "dither", segment_mm=2)
    assert out["success"] and out["method"] == "dither" and out["segment_mm"] == 2.0 and out["mixes"] == []
    assert out["layer_mm"] == 0.12 and out["faces_after"] > out["faces_before"]
    assert not any("flat faces" in n for n in out["notes"]), "a dithered top mixes"
    assert "speckled up close" in out["slicer_steps"][-1]
    # Every filament of a mix in every layer: as many changes as with sublayers.
    assert out["stats"]["changes"] >= out["stats_cycle"]["changes"]
    states, _ = _states_in_file(out["path"])
    again = threemf.read(out["path"])
    mesh = trimesh.Trimesh(again.vertices, again.faces, process=False)
    assert mesh.is_watertight and mesh.volume == pytest.approx(st.mesh.volume, rel=1e-6)
    area, centre = mesh.area_faces, mesh.triangles_center
    for where in (centre[:, 2] < 5.0, centre[:, 2] > 9.99):              # the wall band, the top
        mine = where & np.isin(states, [1, 3])
        cyan = area[mine & (states == 1)].sum() / area[mine].sum()
        assert cyan == pytest.approx(0.7, abs=0.06)
    assert (states[(centre[:, 2] > 5.01) & (centre[:, 2] < 9.99)] == 2).all()


@pytest.mark.parametrize("call, says", [
    (dict(printer_id=A1_MINI, backing="black"), "No tool holds black"),
    (dict(printer_id=ENDER), "holds one filament at a time"),
    (dict(method="paint"), "mixed filaments \\(mixed\\), PrusaSlicer ColorMix \\(prusa\\), Layer bands \\(bands\\) "
                           "or Dithered patches \\(dither\\)"),
    (dict(layer_mm=0.5), "layer height must be between 0.04 and 0.4 mm"),
    (dict(method="dither", segment_mm=0.5), "shorter than 1 mm"),
])
def test_a_full_export_that_cannot_be_made_is_refused_in_words(svc, tmp_path, call, says):
    from engine.service import ServiceError
    svc.load(_coloured_box(tmp_path, [(10, "#ff8800"), (5, "#2244aa")]))
    svc.full_colour(0, 0, P3C)
    with pytest.raises(ServiceError, match=says):
        svc.export_full_colour(str(tmp_path / "x.3mf"), **call)
    assert not (tmp_path / "x.3mf").exists()


def test_an_old_paint_is_not_exported_as_full_colour_and_a_big_full_paint_not_as_a_plain_3mf(svc, tmp_path):
    from engine.service import ServiceError
    svc.load(_coloured_box(tmp_path, [(10, "#ff0000"), (5, "#0000ff")]))
    svc.reduce_colours(2, min_detail_mm=0)
    with pytest.raises(ServiceError, match="not full colour yet.*Make full colour"):
        svc.export_full_colour(str(tmp_path / "x.3mf"))
    # A full paint of 32 colours or fewer is just paint: the ordinary export takes it.
    svc.full_colour(0, 0, P3C)
    assert svc.export_model(str(tmp_path / "plain.3mf"), "3mf")["success"]
    st = svc.current
    _push_full(svc, st, 40)
    with pytest.raises(ServiceError, match="40 colours, more than the 32 filaments a 3MF can hold. Use Export full "
                                           "colour") as refused:
        svc.export_model(str(tmp_path / "big.3mf"), "3mf")
    # The window knows the refusal by its code, whatever language its words are in.
    assert refused.value.code == "engine.service.export.too_many_colours"
    assert refused.value.params == {"count": 40, "most": 32}
    assert svc.export_model(str(tmp_path / "big.obj"), "obj")["success"]


def test_a_model_without_its_own_colours_says_its_full_paint_was_grouped_again(svc, tmp_path):
    box = trimesh.creation.box(extents=(20, 20, 10)).subdivide().subdivide()
    path = str(tmp_path / "plain.stl")
    box.export(path)
    svc.load(path)
    st = svc.current
    assert svc._colour_source(st) is None
    slots = np.where(st.mesh.triangles_center[:, 2] < 0, 1, 2).astype(np.uint8)
    _push_hexes(svc, st, [_fine_hex([(0, 70), (2, 30)]), _fine_hex([(1, 100)])], slots)
    out = svc.full_colour(16, 0, P3C)
    assert out["success"] and out["full_colour"]["colours"] == 2
    assert "grouped again" in out["full_colour"]["notes"][0] and "Undo" in out["full_colour"]["notes"][0]


def _push_hexes(svc, st, hexes, slots, operation="test_full"):
    """A full-colour paint with these asked colours on these slots, planned from the default inks."""
    _, recipes = FULL.recipes_for(hexes, INKS)
    palette = [FULL.entry(n, {"hex": h, "recipe": r}) for n, (h, r) in enumerate(zip(hexes, recipes), start=1)]
    inks = [dict(i, tool=n, printed_hex=i["hex"]) for n, i in enumerate(INKS, start=1)]
    paint = {"slots": np.asarray(slots, dtype=np.uint8), "palette": palette, "mode": "full", "ratios": "fine",
             "inks": inks, "printer_id": P3C, "calibration": None, "notes": [], "auto": np.asarray(slots, np.uint8)}
    return svc._push_paint(st, svc._measured(st, paint), operation)


def _push_full(svc, st, count, operation="test_full"):
    """A full-colour paint of `count` colours in bands over the model, from the default inks."""
    rng = np.random.default_rng(count)
    hexes = []
    while len(hexes) < count:
        c = CM.rgb_to_hex(rng.integers(0, 256, 3))
        if c not in hexes:
            hexes.append(c)
    z = st.mesh.triangles_center[:, 2]
    slots = (np.argsort(np.argsort(z, kind="stable"), kind="stable") * count // len(z) + 1).astype(np.uint8)
    return _push_hexes(svc, st, hexes, slots, operation)


# ====================================================================== 64 colours through undo, park and recovery
def test_a_64_colour_paint_survives_undo_redo_and_being_put_away(tmp_path):
    import test_park as TP
    svc = TP._service()
    try:
        svc.load(_coloured_box(tmp_path, [(10, "#ff0000"), (5, "#0000ff")]))
        _push_full(svc, svc.current, 64)
        assert len(svc.current.paint["palette"]) == 64 and int(svc.current.paint["slots"].max()) == 64
        export = svc.export_full_colour(str(tmp_path / "64.3mf"), P3C)
        assert export["success"] and max(m["state"] for m in export["mixes"]) <= 96
        svc.set_filament_colour(64, "#123456")
        svc.undo()
        assert svc.current.paint["palette"][63]["hex"] != "#123456"
        svc.redo()
        svc.undo()
        before = TP.everything(svc)
        assert svc.park()["parked"]
        svc.unpark()
        assert TP.everything(svc) == before
        preview = svc.mix_preview(printer_id=P3C)
        assert len(preview["mix"]["colours"]) == 64 and preview["mix"]["replanned"] == 0
    finally:
        svc.close()


def test_a_64_colour_paint_comes_back_after_meshwright_restarts(tmp_path, monkeypatch):
    import test_park as TP

    from engine.service import MeshService
    from engine.workspace import Workspace
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "la"))
    svc = MeshService(log=lambda m, level="info": None, autosave=True)
    svc.spill_from_faces = 0
    svc.remember_saves = False
    svc.load(_coloured_box(tmp_path, [(10, "#ff0000"), (5, "#0000ff")]))
    _push_full(svc, svc.current, 64)
    paint = TP._deep(svc.current.paint)
    svc.close(keep_recovery=True)
    ws = Workspace(log=lambda m, level="info": None, autosave=True, background=False)
    try:
        assert ws.restore_previous()["restored"] == 1
        back = ws.active_service()
        back.unpark()
        assert TP._deep(back.current.paint) == paint
        assert len(back.current.paint["palette"]) == 64
    finally:
        ws.close()


# ====================================================================== the window and the assistant
def test_the_window_exports_full_colour_through_the_save_dialog_and_refuses_before_it(tmp_path, monkeypatch):
    from test_workspace import _ws

    from app import AppApi
    api = AppApi(workspace=_ws())
    asked = []
    try:
        monkeypatch.setattr(api, "_save_dialog", lambda name, types: asked.append(name) or None)
        assert api.export_full_colour()["success"] is False and not asked
        assert api.load_model_file(_coloured_box(tmp_path, [(10, "#ff8800"), (5, "#2244aa")]))["success"]
        assert "not full colour yet" in api.export_full_colour()["error"] and not asked
        made = api.full_colour(0, 0.0, P3C)
        assert made["success"] and made["full_colour"]["colours"] == 2
        assert api.export_full_colour("", P3C) == {"success": False, "canceled": True}
        assert asked[-1].endswith("-full-colour.3mf")
        count = len(asked)
        assert "No tool holds black" in api.export_full_colour("", A1_MINI, "mixed", 0, 0, "black")["error"]
        assert "layer height" in api.export_full_colour("", P3C, "bands", 0.9)["error"]
        assert len(asked) == count
        chosen = str(tmp_path / "chosen.3mf")
        monkeypatch.setattr(api, "_save_dialog", lambda name, types: chosen)
        out = api.export_full_colour("", P3C, "mixed", 0, 0, "auto", "mm")
        assert out["success"] and out["path"] == chosen and os.path.isfile(out["readme"])
    finally:
        api.ws.close()


# ====================================================================== speed
def test_a_textured_million_faces_is_made_full_colour_within_ten_seconds(svc, tmp_path):
    ball = trimesh.creation.icosphere(subdivisions=8, radius=60.0)
    rng = np.random.default_rng(1)
    x, y = np.meshgrid(np.linspace(0, 1, 1024), np.linspace(0, 1, 1024))
    image = np.stack([127 + 120 * np.sin(6 * x + 2 * y), 127 + 120 * np.sin(5 * y + 1),
                      127 + 120 * np.cos(4 * x * y + 3)], -1)
    image = np.clip(image + rng.normal(0, 12, image.shape), 0, 255).astype(np.uint8)
    mesh = trimesh.Trimesh(ball.vertices, ball.faces, process=False,
                           visual=trimesh.visual.TextureVisuals(uv=_sphere_uv(ball, (0, 0, 0)),
                                                                image=Image.fromarray(image)))
    mesh.export(tmp_path / "big.glb")
    assert svc.load(str(tmp_path / "big.glb"))["success"]
    assert len(svc.current.mesh.faces) > 1_000_000
    started = time.perf_counter()
    out = svc.full_colour(0, 0.8, "")
    took = time.perf_counter() - started
    assert out["success"] and out["full_colour"]["colours"] >= 16
    # GitHub's shared machine, measuring coverage as it goes, took 11.0 s for what a PC does in 10.
    limit = 20.0 if os.environ.get("GITHUB_ACTIONS") else 10.0
    assert took < limit, f"full colour took {took:.1f} s on {len(svc.current.mesh.faces):,} faces"


def test_a_colour_out_of_reach_keeps_its_hue():
    """Far out of reach, the nearest by DE2000 can be another hue altogether (a vivid
    violet came out dark teal-grey); full colour keeps the hue and gives up strength."""
    found = MIX.plan(["#401AE4", "#9C14C7", "#E0E523", "#A1EA23", "#E82A18"], INKS, ratios="fine")
    codes = [{INKS[i]["code"] for i, _ in c["parts"]} for c in found["colours"]]
    assert {"C", "M"} <= codes[0], "a blue-violet is mixed from cyan and magenta"
    assert "M" in codes[1] and "Y" not in codes[1], "a purple keeps its magenta"
    shares = {INKS[i]["code"]: p for i, p in found["colours"][2]["parts"]}
    # A touch of cyan turns the golden yellow filament toward lemon; yellow leads.
    assert max((p, c) for c, p in shares.items() if c in "CMY")[1] == "Y" and shares.get("C", 0) <= 15, \
        "a lemon yellow stays yellow"
    assert {"C", "Y"} <= codes[3], "a lime stays a yellow-green"
    assert {"M", "Y"} <= codes[4], "a red is magenta and yellow"
    assert all(c["out_of_gamut"] for c in found["colours"][:2]), "and is still said to be out of reach"


# ====================================================================== no colour lost (2.25.0)
def _step(a_hex, b_hex):
    return np.asarray(CM.hex_to_lab(a_hex)) - np.asarray(CM.hex_to_lab(b_hex))


def test_two_visibly_different_colours_never_print_as_one_mix():
    """On the raccoon a light and a mid blue (DE 6.6 apart) both planned onto C30 M10 W60:
    the shading between them was gone. Kept apart, the lighter, smaller one prints lighter."""
    asked = ["#7AACDC", "#6FBBE3"]
    found = MIX.plan(asked, INKS, shares=[0.6, 0.4], ratios="fine")
    assert found["colours"][0]["recipe"] == found["colours"][1]["recipe"], "the case this guards"
    assert CM.delta_e2000(CM.hex_to_lab(asked[0]), CM.hex_to_lab(asked[1])) > MIX.APART_DE
    kept = found["colours"][0]["recipe"]
    assert MIX.keep_apart(found) == 1
    first, second = found["colours"]
    assert first["recipe"] == kept, "the heavier colour keeps its mix"
    assert second["recipe"] != kept
    assert second["delta_e"] <= MIX.APART_FAR
    # The printed step points the way the asked step does (worked out here, not by _same_way).
    printed = _step(second["hex"], first["hex"])
    wanted = _step(asked[1], asked[0])
    assert float(np.dot(printed, wanted)) / float(np.linalg.norm(printed) * np.linalg.norm(wanted)) >= 0.5
    # Everything a moved colour carries is its new recipe's, not the old one's.
    recipe = found["palette"][second["recipe"]]
    assert (second["label"], second["hex"]) == (recipe["label"], recipe["hex"])
    assert second["words"] and second["pattern"] == list(recipe["pattern"])


def test_colours_that_look_alike_share_a_mix_and_no_room_moves_nothing():
    alike = MIX.plan(["#CD432B", "#CD4D2E"], INKS, ratios="fine")      # DE 2.2: one colour to the eye
    assert alike["colours"][0]["recipe"] == alike["colours"][1]["recipe"]
    assert MIX.keep_apart(alike) == 0
    found = MIX.plan(["#7AACDC", "#6FBBE3"], INKS, shares=[0.6, 0.4], ratios="fine")
    assert MIX.keep_apart(found, room=0) == 0
    assert found["colours"][0]["recipe"] == found["colours"][1]["recipe"]


def test_a_shade_is_never_kept_apart_by_printing_another_colour():
    """A lighter warm brown needs four filaments and a mix holds three: the only free mixes
    near it are greyer or greener, not lighter. Those would add a difference the model does
    not have, so the two browns stay one mix rather than one going grey-green."""
    found = MIX.plan(["#76645A", "#857368"], INKS, shares=[0.6, 0.4], ratios="fine")
    same = found["colours"][0]["recipe"] == found["colours"][1]["recipe"]
    MIX.keep_apart(found)
    if same and found["colours"][0]["recipe"] != found["colours"][1]["recipe"]:
        printed = _step(found["colours"][1]["hex"], found["colours"][0]["hex"])
        wanted = _step("#857368", "#76645A")
        assert float(np.dot(printed, wanted)) > 0.5 * float(np.linalg.norm(printed) * np.linalg.norm(wanted))


def test_a_small_accent_unlike_anything_else_keeps_a_colour_of_its_own(monkeypatch):
    """Auto holds all but the rarest 1 % within DE 8, and on a textured figure that 1 % is
    where the thin lines and badges are. A red line on 0.5 % of a grey model still prints red."""
    t = np.linspace(0, 1, 20000)
    grey = np.stack([90 + 120 * t] * 3, axis=1).astype(np.uint8)
    rgb = np.vstack([grey, np.tile([[200, 25, 30]], (100, 1))]).astype(np.uint8)
    area = np.ones(len(rgb))
    colours = FULL.Colours(rgb, area)
    red = CM.hex_to_lab("#C8191E")
    # Groups that missed it, as k-means left the raccoon's dark red lines in the pink group.
    missed = FULL.kmeans(CM.rgb_to_lab(grey.astype(float)), np.ones(len(grey)), 6)
    centres, member, added = FULL.rescue(colours, missed, 10)
    assert added == 1 and len(centres) == 7, "one accent, one group: the grey is already held"
    assert float(CM.delta_e2000(red, centres[-1])) < 1
    assert (member[colours.face_colour][-100:] == 6).all()
    assert FULL.rescue(colours, missed, 0)[2] == 0, "no room, nothing added"
    tiny = FULL.Colours(rgb, np.r_[np.ones(20000), np.full(100, 1e-5)])
    assert FULL.rescue(tiny, missed, 10)[2] == 0, "a speck too small to print gets no colour"

    # And Make full colour carries it through to its own mix.
    real = FULL.group

    def grouped_without_the_red(c, count=0):
        out = real(c, count)
        return dict(out, centres=missed, group=FULL._nearest(c.lab, missed), count=len(missed))

    with monkeypatch.context() as patch:
        patch.setattr(FULL, "group", grouped_without_the_red)
        made = FULL.make(rgb, area, INKS, 0)
    assert made["rescued"] == 1
    nearest = min(made["entries"], key=lambda e: float(CM.delta_e2000(red, CM.hex_to_lab(e["hex"]))))
    assert float(CM.delta_e2000(red, CM.hex_to_lab(nearest["hex"]))) < 3
    assert {MIX.DEFAULT_INKS[i]["code"] for i, _ in nearest["recipe"]["parts"]} >= {"M", "Y"}, "printed red"
    assert any("kept as a colour of its own" in n or "kept as colours of their own" in n
               for n in FULL.notes(made, 0, 0.0, 0))
    # A count chosen by hand is kept to: nothing is added past it.
    assert FULL.make(rgb, area, INKS, 4)["clusters"] == 4


def _oklab_hue(hex_colour):
    from engine import filament_colours as FCOL
    lab = FCOL.srgb_to_oklab(np.array([CM.hex_to_rgb(hex_colour)], dtype=np.float64))[0]
    return math.degrees(math.atan2(lab[2], lab[1])) % 360.0, math.hypot(lab[1], lab[2])


def _hue_gap(a, b):
    gap = abs(a - b) % 360.0
    return min(gap, 360.0 - gap)


@pytest.mark.parametrize("seed", range(12))
def test_keeping_apart_never_turns_a_colour_into_another(seed):
    """Review of 2.25.0: far out of reach a violet moved by DE2000 alone went dark teal, and
    two purples DE 3 apart printed DE 23 apart; a moved colour also landed on the mix of a
    later, visibly different one. Checked here rule by rule on palettes with colours far
    out of reach (saturated violets, pale cyans) as well as ordinary ones."""
    rng = np.random.default_rng(seed)
    base = list(rng.integers(0, 256, size=(20, 3)))
    base += [[0x39, 0x16, 0x73], [0x5E, 0x39, 0xDA], [0x31, 0x00, 0x57], [0x31, 0x10, 0x56],
             [0xC7, 0xFF, 0xF1], [0xCF, 0xFF, 0xF8]]
    near = [np.clip(np.asarray(c) + rng.integers(-9, 10, size=3), 0, 255) for c in base]
    asked = [CM.rgb_to_hex(np.asarray(c)) for c in base + near]
    found = MIX.plan(asked, INKS, shares=list(rng.random(len(asked))), ratios="fine")
    before = [dict(c) for c in found["colours"]]
    MIX.keep_apart(found)
    after = found["colours"]
    labs = {i: np.asarray(r["lab"]) for i, r in enumerate(found["palette"])}
    for g, (was, now) in enumerate(zip(before, after)):
        if was["recipe"] == now["recipe"]:
            continue
        assert now["delta_e"] <= max(was["delta_e"] + MIX.APART_SLACK, 0) + 0.05
        assert now["delta_e"] <= max(was["delta_e"], MIX.APART_FAR) + 0.05
        if was["out_of_gamut"]:
            assert now["delta_e"] <= was["delta_e"] + 0.05, "out of reach: never further off"
            hue, chroma = _oklab_hue(asked[g])
            if chroma >= MIX.GREY_CHROMA:
                assert _hue_gap(_oklab_hue(now["hex"])[0], hue) <= _hue_gap(_oklab_hue(was["hex"])[0], hue) + 10.01
        # Never onto the mix of a visibly different colour, whichever was looked at first.
        for h, other in enumerate(after):
            if h != g and other["recipe"] == now["recipe"]:
                assert CM.delta_e2000(CM.hex_to_lab(asked[g]), CM.hex_to_lab(asked[h])) <= MIX.APART_DE
        # Away from the colours it shared a mix with, the way and about as far as they differ.
        for h, other in enumerate(before):
            if h == g or other["recipe"] != was["recipe"] or after[h]["recipe"] != was["recipe"]:
                continue
            gap = float(CM.delta_e2000(CM.hex_to_lab(asked[g]), CM.hex_to_lab(asked[h])))
            if gap <= MIX.APART_DE:
                continue
            printed = float(CM.delta_e2000(labs[now["recipe"]], labs[was["recipe"]]))
            assert printed <= MIX.APART_STEP * gap + 0.05


def test_no_two_entries_of_a_full_paint_print_alike_unless_they_are_alike():
    rng = np.random.default_rng(7)
    base = rng.integers(40, 220, size=(30, 3))
    rgb = np.repeat(base, 40, axis=0) + rng.integers(-12, 13, size=(1200, 3))
    made = FULL.make(np.clip(rgb, 0, 255).astype(np.uint8), np.ones(1200), INKS, 0)
    entries = made["entries"]
    assert len({e["recipe"]["label"] for e in entries}) == len(entries), "one mix, one entry"
    assert len(entries) <= FULL.FULL_MAX


def test_keeping_the_hue_leaves_colours_in_reach_alone():
    asked = ["#4a7fb0", "#c95f4c", "#9cbb89"]
    fine = MIX.plan(asked, INKS, ratios="fine")
    assert all(not c["out_of_gamut"] for c in fine["colours"])
    table = MIX.GAMUT.distances([CM.hex_to_lab(h) for h in asked], [r["lab"] for r in fine["palette"]])
    best = MIX._choose(table, fine["palette"], MIX.black_ink(fine["inks"]))
    assert [c["recipe"] for c in fine["colours"]] == [int(b) for b in best]


def test_the_mixed_export_refuses_a_full_colour_paint_in_words(svc, tmp_path):
    """export_mixed would plan other mixes than the ones Full colour shows (2.5.3 review)."""
    from engine.service import ServiceError
    assert svc.load(_coloured_box(tmp_path, [(10, _fine_hex([(1, 50), (2, 50)])),
                                             (5, _fine_hex([(0, 70), (2, 30)]))]))["success"]
    svc.full_colour(0, 0, P3C)
    with pytest.raises(ServiceError, match="Full colour's own Save"):
        svc.export_mixed(str(tmp_path / "x.3mf"), P3C, 0.2, 0.2, "auto", "mm")
    assert not (tmp_path / "x.3mf").exists()


# ---------------------------------------------------------------- 2.15: PrusaSlicer's ColorMix
def test_the_prusa_3mf_carries_the_mixes_as_prusaslicer_reads_them_and_no_printer_settings(svc, tmp_path):
    k_pure, mix = _fine_hex([(4, 100)]), _fine_hex([(0, 70), (2, 30)])
    svc.load(_coloured_box(tmp_path, [(10, k_pure), (5, mix)]))
    svc.full_colour(0, 0, P3C)
    out = svc.export_full_colour(str(tmp_path / "prusa.3mf"), P3C, method="prusa")
    assert out["success"] and out["method"] == "prusa"
    assert out["mixes"] == [{"state": 8, "tools": [1, 3], "parts": [[1, 70], [3, 30]], "label": "C70 Y30",
                             "words": "Cyan 70 % + Yellow 30 %", "hex": mix}]
    with zipfile.ZipFile(out["path"]) as archive:
        names = set(archive.namelist())
        spectrum = json.loads(archive.read(CE.PRUSA_SPECTRUM))
        model = archive.read("3D/3dmodel.model").decode("utf-8")
    # The person's own presets stay: no slicer config of any kind goes in.
    assert CE.PROJECT_SETTINGS not in names and "Metadata/Slic3r_PE.config" not in names
    assert spectrum["version"] == 1
    assert [e["id"] for e in spectrum["physical_extruders"]] == [1, 2, 3, 4, 5, 6, 7]
    assert spectrum["physical_extruders"][0]["color"] == "#009BC3"
    assert spectrum["virtual_extruders"] == [{"id": 8, "kind": "fullspectrum", "color": mix,
                                              "components": [{"extruder": 1, "ratio": 0.7},
                                                             {"extruder": 3, "ratio": 0.3}]}]
    assert 'xmlns:slic3rpe="http://schemas.slic3r.org/3mf/2017/06"' in model
    assert '<metadata name="slic3rpe:MmPaintingVersion">1</metadata>' in model
    assert "paint_color" not in model and 'slic3rpe:mmu_segmentation="5C"' in model     # state 8
    application = re.search(r'name="Application">([^<]*)<', model).group(1)
    assert application.startswith("Meshwright-") and "PrusaSlicer" not in application

    states, _ = _states_in_file(out["path"])
    st = svc.current
    below = st.mesh.triangles_center[:, 2] < 5.0
    lower_slot = int(np.bincount(st.paint["slots"][below]).argmax())
    assert np.array_equal(states, np.where(st.paint["slots"] == lower_slot, 8, 5))

    steps = out["slicer_steps"]
    assert steps[0].startswith("Open this file in PrusaSlicer 2.9.6 or later with File > Open Project (Ctrl+O)")
    assert steps[1].startswith("The extruders come in as T1 Cyan") and "1 mixed extruder after them" in steps[1]
    assert "needs 7 extruders or more" in steps[2]
    assert "whole layers of each filament in turn" in steps[3] and "0.15 mm or thinner" in steps[3]
    assert out["layer_mm"] == 0.12, "Prusa's guide asks for thin layers, not Bambu's 0.2 mm"
    with open(out["readme"], encoding="utf-8") as f:
        readme = f.read()
    assert "PrusaSlicer 2.9.6" in readme and "8  Cyan 70 % + Yellow 30 %" in readme and "Bambu" not in readme
    assert "printer with 7 extruders" in readme and "moves up by the difference" in readme
    # Opened here again, every face is in the colour it prints as.
    again = threemf.read(out["path"])
    assert {CE.FC.rgb_to_hex(c) for c in np.unique(again.face_rgb, axis=0)} == {mix, "#252E2E"}


def test_a_prusa_export_with_many_mixes_paints_past_sixteen_as_prusaslicer_reads_it(svc, tmp_path):
    mesh = trimesh.creation.box((10.0, 10.0, 12.0))
    mesh.apply_translation((0, 0, 6))
    for _ in range(5):
        mesh = mesh.subdivide()
    recipes = [[(a, s), (b, 100 - s)] for a, b in ((0, 1), (0, 2), (1, 2)) for s in (30, 50, 70)]
    recipes += [[(a, 50), (3, 50)] for a in (0, 1, 2)]
    colours = np.full((len(mesh.vertices), 4), 255, np.uint8)
    for k, parts in enumerate(recipes):                          # one 1 mm band each, from the top down
        colours[mesh.vertices[:, 2] <= 12 - k + 1e-9, :3] = np.round(CM.hex_to_rgb(_fine_hex(parts)))
    mesh.visual.vertex_colors = colours
    mesh.export(tmp_path / "bands.ply")
    svc.load(str(tmp_path / "bands.ply"))
    svc.full_colour(0, 0, P3C)
    out = svc.export_full_colour(str(tmp_path / "many.3mf"), P3C, method="prusa")
    assert out["success"] and max(m["state"] for m in out["mixes"]) >= 17
    with zipfile.ZipFile(out["path"]) as archive:
        spectrum = json.loads(archive.read(CE.PRUSA_SPECTRUM))
        model = archive.read("3D/3dmodel.model").decode("utf-8")
    assert '<metadata name="slic3rpe:MmPaintingVersion">2</metadata>' in model
    assert [v["id"] for v in spectrum["virtual_extruders"]] == [m["state"] for m in out["mixes"]]
    codes = set(re.findall(r'slic3rpe:mmu_segmentation="([0-9A-F]+)"', model))
    assert {threemf.paint_state(c, prusa=True) for c in codes} <= {5, *(m["state"] for m in out["mixes"])}
    assert any(threemf.paint_state(c, prusa=True) >= 17 for c in codes)


def test_prusa_spectrum_takes_three_filament_mixes_and_the_steps_say_how_to_set_the_backing():
    rows = [{"state": 8, "parts": [[1, 40], [2, 30], [3, 30]], "hex": "#665544"}]
    filaments = [{"tool": t, "name": n, "hex": h, "role": "colour"}
                 for t, n, h in ((1, "Cyan", "#009BC3"), (2, "Magenta", "#C9378C"), (3, "Yellow", "#F6B921"),
                                 (4, "White", "#E4E4E5"))]
    spectrum = MIXOUT.prusa_spectrum(filaments, rows)
    assert spectrum["virtual_extruders"][0]["components"] == [
        {"extruder": 1, "ratio": 0.4}, {"extruder": 2, "ratio": 0.3}, {"extruder": 3, "ratio": 0.3}]
    steps = MIXOUT.full_steps("prusa", 0.12, 0.2, {"tool": 4, "name": "White"}, filaments, 1)
    assert any(s.startswith("Set the object's extruder to 4 (White)") and "Change extruder" in s for s in steps)
    assert any(s.startswith("Switch to Expert mode") and "Maximum width of a segmented region" in s for s in steps)
    assert not any("Bambu" in s or "filament_" in s for s in steps)


def test_a_prusa_file_must_not_say_bambu_studio_made_it(tmp_path):
    box = trimesh.creation.box((10, 10, 10))
    with pytest.raises(ValueError, match="Bambu Studio"):
        CE.write_3mf(box, np.ones(len(box.faces), int), [{"hex": "#808080", "name": "F1"}], str(tmp_path / "b.3mf"),
                     application="BambuStudio-02.09.02", prusa_spectrum={"version": 1})
    assert not (tmp_path / "b.3mf").exists()


def test_prusa_paint_codes_go_past_sixteen_and_say_so():
    for state, code in ((1, "4"), (2, "8"), (3, "0C"), (16, "DC"), (17, "00EC"), (18, "01EC"), (32, "0FEC"),
                        (33, "10EC"), (255, "EEEC")):
        assert CE.prusa_code(state) == code and threemf.paint_state(code, prusa=True) == state
    with pytest.raises(ValueError):
        CE.prusa_code(256)


def test_a_prusa_file_painted_past_sixteen_says_painting_version_2(tmp_path):
    import trimesh
    box = trimesh.creation.box((10, 10, 10))
    slots = np.arange(len(box.faces)) % 12 + 7                     # extruders 7..18
    palette = [{"hex": "#808080", "name": f"F{k}"} for k in range(1, 19)]
    path = str(tmp_path / "many.3mf")
    CE.write_3mf(box, slots, palette, path, paint_all=True, application="Meshwright-test",
                 prusa_spectrum={"version": 1, "physical_extruders": [], "virtual_extruders": []})
    with zipfile.ZipFile(path) as archive:
        model = archive.read("3D/3dmodel.model").decode("utf-8")
    assert '<metadata name="slic3rpe:MmPaintingVersion">2</metadata>' in model and '"01EC"' in model
    with pytest.raises(ValueError):
        CE.write_3mf(box, slots, palette, path, paint_all=True, application="Meshwright-test",
                     prusa_spectrum={}, project_settings={})
