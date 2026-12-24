"""
The colour group's engine words in Russian: reducing colours, picture colours, full
colour and its export, calibration cards, textures and UVs, model packs, raised and
carved details, slots and filament changes, and the colour names themselves.

Each test asks a real code path in Russian and checks the words came back Russian (no
{placeholder} unfilled, no bare id), then in English and checks they are exactly what
they always were: the MCP server, the logs and every other test read the English, so it
may not move by a byte. Colour names are data (kept in the paint, matched by name,
written into the 3MF): they stay English everywhere but where they become words.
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

FILES = ["colour_service.py", "picture_colours.py", "filament_colours.py", "colour_export.py", "colour_math.py",
         "colour_words.py", "texture_service.py", "model_pack.py", "pack_service.py", "pack_brand.py", "relief.py",
         "relief_service.py", "slots.py", "filament_changes.py"]
FILES += [f"cmyk/{p.name}" for p in sorted((ROOT / "engine" / "cmyk").glob("*.py"))]
FILES += [f"texture/{p.name}" for p in sorted((ROOT / "engine" / "texture").glob("*.py"))
          if p.name != "_xatlas_worker.py"]

# The id prefixes of these files (engine.<module>.), and nothing else that looks like one.
OURS = ("colour_service", "picture_colours", "filament_colours", "colour_math", "colour_words", "cmyk",
        "texture_service", "texture", "model_pack", "pack_service", "pack_brand", "relief", "relief_service",
        "slots", "filament_changes")

# Ids built from a word the code holds (f"...{what}"), each with every word it can hold.
BUILT = {
    "engine.colour_service.method_": ("likeness", "place"),
    "engine.colour_service.job_write_": ("bands", "dither", "mixed", "prusa"),
    "engine.colour_service.said_": ("bands", "dither", "mixed", "prusa"),
    "engine.colour_service.range_needs_": ("brightness", "hue", "saturation"),
    "engine.colour_service.what_": ("brightness", "hue", "saturation", "filament", "brushed", "swatch", "swatches"),
    "engine.colour_service.walls_likely_": ("mm", "cm", "m", "in"),
    "engine.picture_colours.too_": ("narrow", "short", "small"),
    "engine.colour_words.": ("darker", "lighter"),
    "engine.cmyk.calibrate.damaged_": ("calibration", "filament_colour", "no_filaments", "no_tiles",
                                       "tile_filament", "tile_layers", "tile_position", "tile_predicted",
                                       "tile_recipe", "tile_twice", "tile_unreadable"),
    "engine.cmyk.dither.too_many_": ("tops", "walls"),
    "engine.cmyk.export.height_number_": ("layer", "first"),
    "engine.cmyk.export.height_range_": ("layer", "first"),
    "engine.cmyk.export.no_": ("white_tool", "black_tool", "backing_tool"),
    "engine.cmyk.export.chose_": ("white", "black"),
    "engine.cmyk.export.auto_instead_": ("white", "black"),
    "engine.cmyk.export.matched_lacking_": ("white", "black", "white_black"),
    "engine.cmyk.export.matched_two_parts_": ("dark", "light"),
    "engine.cmyk.export.alone_small_": ("dark", "light"),
    "engine.cmyk.export.loaded_": ("filaments", "extruders", "filaments_mixes", "extruders_mixes"),
    "engine.pack_service.removed_": ("background", "logo", "both"),
    "engine.pack_brand.choose_": ("background", "logo"),
    "engine.pack_brand.unreadable_": ("background", "logo"),
    "engine.pack_brand.not_number_": ("size", "strength"),
    "engine.pack_brand.out_of_range_": ("size", "strength"),
}


@pytest.fixture
def ru():
    i18n.set_language("ru")
    try:
        yield
    finally:
        i18n.set_language("en")


def russian(text: str) -> str:
    text = str(text)
    assert CYRILLIC.search(text), f"not Russian: {text!r}"
    assert "{" not in text, f"a placeholder left unfilled: {text!r}"
    assert "engine." not in text, f"a bare id instead of words: {text!r}"
    return text


def _catalogue(lang):
    with open(ROOT / "ui" / "locales" / f"{lang}.json", encoding="utf-8") as fh:
        return json.load(fh)


def _ids_used():
    found = set()
    for name in FILES:
        text = (ROOT / "engine" / name).read_text(encoding="utf-8")
        found |= set(re.findall(r'i18n\.t\(\s*"([A-Za-z0-9_.]+)"\s*[,)]', text))
        found |= {k for k in re.findall(r'"(engine\.[a-z_]+\.[A-Za-z0-9_.]*[A-Za-z0-9])"', text)
                  if k.split(".")[1] in OURS}
    for prefix, words in BUILT.items():
        found |= {prefix + w for w in words}
    from engine.cmyk import calibrate as CAL
    from engine.cmyk import export as MIXOUT
    found |= {f"engine.cmyk.calibrate.param_{name}" for name in CAL.READABLE}
    found |= {f"engine.cmyk.export.role_{role}" for role in MIXOUT.ROLE_NAMES if role != "colour"}
    return found


# ---------------------------------------------------------------- the catalogue itself
def test_every_id_these_files_ask_for_is_in_both_catalogues():
    en, ru_ = _catalogue("en"), _catalogue("ru")
    used = _ids_used()
    assert len(used) > 400
    assert sorted(k for k in used if k not in en) == []
    assert sorted(k for k in used if k not in ru_) == []


def test_the_ids_built_from_a_word_are_all_written_out():
    """A word the code can hold but the catalogue lacks would show as its id."""
    from engine.cmyk import calibrate as CAL
    assert set(CAL.READABLE) == {"yn_n", "l_slope", "l_intercept", "c_slope", "c_intercept", "hue_peak",
                                 "peak_strength"}
    en = _catalogue("en")
    for prefix, words in BUILT.items():
        for w in words:
            assert prefix + w in en


# ---------------------------------------------------------------- colour names
def test_engine_colour_names_are_said_in_russian_and_left_alone_in_english(ru):
    from engine import colour_words as CW
    assert CW.name("dark blue") == "тёмно-синий"
    assert CW.name("Cyan") == "Голубой"
    assert russian(CW.name("darker red")) == "красный потемнее"
    assert CW.name("green 2") == "зелёный 2"
    assert CW.name("Spool from the shop") == "Spool from the shop"       # a person's own name stays
    assert CW.mix("Cyan 70 % + Yellow 30 %") == "Голубой 70\u00a0% + Жёлтый 30\u00a0%"
    i18n.set_language("en")
    for name in ("dark blue", "Cyan", "darker red", "green 2"):
        assert CW.name(name) == name
    assert CW.mix("Cyan 70 % + Yellow 30 %") == "Cyan 70 % + Yellow 30 %"


def test_numbers_keep_their_english_form_and_take_russian_separators(ru):
    from engine import colour_words as CW
    assert CW.num(12345.67, ",.1f") == "12\u00a0345,7"
    assert CW.pct(0.954) == "95\u00a0%"
    i18n.set_language("en")
    assert CW.num(12345.67, ",.1f") == "12,345.7"
    assert CW.pct(0.954) == "95%"


def test_the_reduced_palette_keeps_its_names_english_whatever_the_language(ru, tmp_path):
    """The names are data: the window and the 3MF match on them."""
    from tests.test_filament_changes import _painted_service
    svc = _painted_service(tmp_path)
    svc.reduce_colours(3)
    names = [e["name"] for e in svc.current.paint["palette"]]
    assert names and not any(CYRILLIC.search(n) for n in names)


# ---------------------------------------------------------------- the engine's messages
def test_a_bad_colour_is_refused_in_russian_and_in_the_old_english(ru):
    from engine import colour_math
    with pytest.raises(ValueError) as said:
        colour_math.hex_to_rgb("nope")
    russian(said.value)
    i18n.set_language("en")
    with pytest.raises(ValueError, match=r"^'nope' is not a colour like #1F5FD0$"):
        colour_math.hex_to_rgb("nope")


def test_the_mixing_warnings_are_russian_and_the_english_is_unchanged(ru):
    from engine.cmyk import tools as TOOLS
    russian(TOOLS.SINGLE_NOZZLE_WARNING)
    russian(TOOLS.ONE_FILAMENT_WARNING)
    i18n.set_language("en")
    assert TOOLS.SINGLE_NOZZLE_WARNING == ("This printer has one nozzle, so every change of filament purges "
                                           "plastic. Mixing makes many changes; expect waste and time.")
    assert TOOLS.ONE_FILAMENT_WARNING == ("This printer holds one filament at a time, so it cannot mix colours. "
                                          "To try mixing, choose a printer with several tools or an AMS in Print "
                                          "check.")


def test_a_backing_not_offered_is_refused_in_russian(ru):
    from engine.cmyk import export as MIXOUT
    with pytest.raises(MIXOUT.ExportError) as said:
        MIXOUT.choose_backing("purple", {})
    russian(said.value)
    i18n.set_language("en")
    with pytest.raises(MIXOUT.ExportError) as said:
        MIXOUT.choose_backing("purple", {})
    assert str(said.value) == "The backing must be Auto, White, Black or None; 'purple' is not one of them."


def test_a_file_that_is_not_a_calibration_card_is_refused_in_russian(ru, tmp_path):
    from engine.cmyk import calibrate as CAL
    path = tmp_path / "x-card.json"
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(CAL.CalibrationError) as said:
        CAL.read_card(str(path))
    russian(said.value)


def test_a_picture_that_is_not_one_is_refused_in_russian(ru, tmp_path):
    from engine import picture_colours as PC
    path = tmp_path / "words.png"
    path.write_text("these are words", encoding="utf-8")
    with pytest.raises(PC.PictureNotUsable) as said:
        PC.read_picture(str(path))
    assert "words.png" in russian(said.value)


def test_no_faces_to_reduce_is_said_in_russian(ru):
    from engine import filament_colours as FC
    with pytest.raises(ValueError) as said:
        FC.reduce(np.zeros((0, 3), dtype=np.uint8), np.zeros(0), 4)
    russian(said.value)


def test_slot_names_are_russian_and_the_english_is_unchanged(ru):
    from engine import slots as S
    assert S.slot_label(0, "single") == "Держатель катушки"
    assert russian(S.slot_label(5, "ams_chain", "AMS")) == "AMS 2, слот 2"
    russian(S.slot_label(3, "toolchanger"))
    i18n.set_language("en")
    assert S.slot_label(0, "single") == "The spool holder"
    assert S.slot_label(1, "single") == "Spool 2"
    assert S.slot_label(5, "ams_chain", "AMS") == "AMS 2, slot 2"
    assert S.slot_label(2, "mmu", "MMU3") == "MMU3 slot 3"
    assert S.slot_label(3, "toolchanger") == "Tool 4"


def test_filament_changes_refuse_in_russian(ru):
    from engine import filament_changes as CH
    with pytest.raises(ValueError) as said:
        CH.plan(None, [], 0.2, 4)
    russian(said.value)
    i18n.set_language("en")
    with pytest.raises(ValueError, match=r"^There is no model to work out filament changes for\.$"):
        CH.plan(None, [], 0.2, 4)


def test_a_broken_uv_layout_is_described_in_russian(ru):
    from engine.texture import uv_patches as PATCH
    broken = np.full((4, 3, 2), np.nan, dtype=np.float32)
    russian(PATCH.validate(broken))
    i18n.set_language("en")
    assert PATCH.validate(broken) == "the layout contains invalid numbers"


def test_unwrapping_nothing_is_refused_in_russian(ru):
    from engine.texture import uv_unwrapper as UW
    with pytest.raises(UW.UnwrapError) as said:
        UW.unwrap_corner_uv(trimesh.Trimesh())
    russian(said.value)


def test_pack_branding_refusals_are_russian_and_the_english_is_unchanged(ru):
    from engine import pack_brand as PB
    with pytest.raises(PB.BrandError) as said:
        PB.clear("everything")
    russian(said.value)
    with pytest.raises(PB.BrandError) as said:
        PB.set_background("")
    russian(said.value)
    i18n.set_language("en")
    with pytest.raises(PB.BrandError, match=r"^Say what to remove: background, logo or both\.$"):
        PB.clear("everything")
    with pytest.raises(PB.BrandError, match=r"^Choose a picture file for the background\.$"):
        PB.set_background("")


def test_a_pack_folder_that_is_not_there_is_refused_in_russian(ru, tmp_path):
    from engine import model_pack as MP
    with pytest.raises(MP.PackError) as said:
        MP.PackWriter(str(tmp_path / "not-here"), "Cube")
    russian(said.value)


def test_the_service_speaks_russian_about_details_and_stray_colours(ru, tmp_path):
    from engine.service import ServiceError
    from tests.test_filament_changes import _painted_service
    svc = _painted_service(tmp_path)
    lines = []
    svc.log = lambda message, level="info": lines.append(str(message))
    svc.reduce_colours(3)
    with pytest.raises(ServiceError) as said:
        svc.colour_details()
    russian(said.value)
    lines.clear()
    svc.find_details()
    russian(lines[-1])                    # the count found; the lines before it are the job's own
    out = svc.fix_stray_colours(max_faces=1)
    if out.get("unchanged"):
        russian(out["reason"])
    i18n.set_language("en")
    with pytest.raises(ServiceError, match=r"^Choose a filament for the raised details, the carved ones, or both\.$"):
        svc.colour_details()


def test_the_unwrap_question_is_asked_in_russian(ru, tmp_path):
    from tests.test_filament_changes import _painted_service
    svc = _painted_service(tmp_path)
    try:
        first = svc.unwrap_uvs()
    except Exception:          # no xatlas in this copy: the refusal itself is checked above
        pytest.skip("the UV unwrapper is not installed here")
    assert first["success"]
    asked = svc.unwrap_uvs()
    assert asked["needs_confirm"]
    russian(asked["reason"])
