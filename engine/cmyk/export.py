"""
Writing a mixed model for the slicer: the 3MF whose mixed colours are cut into
layer bands (bands.py), each painted with its tool, and the steps the person must
take in the slicer for it to print as previewed.

What the file holds, and why:

* Filament k is tool k of the printer, for every tool, the support and the spare
  included (written grey). The slicer numbers filaments by position, so a file that
  listed only the colours would put the black of tool 5 in filament 4 the moment a
  tool before it were not a colour.
* Every triangle is painted, tool 1's as well (`write_3mf(paint_all=True)`). The
  object's own filament is then free to be the backing (PRD technique T4): the
  plastic inside the walls, behind the thin coloured skin. It is not in the file, it
  is a setting the person makes, and the steps say which.
* The layer heights are not in the file either: a 3MF that carries slicer settings
  is opened as a project (see colour_export.write_3mf). So the first step is to set
  them, and it says plainly that any other height prints the colours in the wrong
  layers.
"""
import math
import os

import numpy as np

from engine import colour_export as CE
from engine import colour_math as CM
from engine.cmyk import plan as MIX
from engine.cmyk import tools as TOOLS

# The PRD's Fast preset mixes at 0.12 mm. The first layer is Bambu Studio's and Orca
# Slicer's own default, which is what the person's slicer will have unless changed.
DEFAULT_LAYER_MM = 0.12
DEFAULT_FIRST_MM = 0.2
LAYER_RANGE = (0.04, 0.4)
FIRST_RANGE = (0.04, 0.6)
BACKINGS = ("auto", "white", "black", "none", "matched")
# "matched": white under the light colours and black under the dark ones, as a skin of its
# own between the colour and the inside (engine/cmyk/skins.py). Full colour saved for
# Bambu Studio's mixed filaments only: the other methods cut the colour itself into
# layers or patches, which a painted skin round them would not follow.
MATCHED_METHODS = ("mixed",)
# Auto backing: white behind colours that are light on average, black behind dark
# ones; CIE L* 50 is the middle of the lightness scale (the contract's threshold).
AUTO_L = 50.0
# With a backing matched to each colour, a colour this close to AUTO_L (CIE L*) suits
# either: it takes the backing around it, so a mid-tone patch whose mixes sit either side
# of the line does not ask for white and black by turns, face by face.
EITHER_L = 8.0
# With no ink lettered W, the lightest counts as the white only above this L*: a pale
# yellow or a light grey behind every colour would tint all of them.
WHITE_L = 80.0
# Bambu Studio / Orca "Maximum width of a segmented region": how deep painted colour
# reaches into the part. Two lines of a 0.4 mm nozzle colour the outer wall and stop,
# so the rest is the object's filament, the backing (the contract's figure).
SEGMENT_MM = 0.8
NOT_COLOUR = "#808080"
ROLE_NAMES = {"support": "Support", "spare": "Spare", "off": "Not used"}


class ExportError(ValueError):
    """The mixed export cannot be made as asked; the message says what to change."""


# ---------------------------------------------------------------- heights
def _height(value, default: float, span: tuple, what: str) -> float:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        raise ExportError(f"The {what} must be a number of millimetres, such as {default:g}.")
    if not math.isfinite(number):
        raise ExportError(f"The {what} must be a number of millimetres, such as {default:g}.")
    if number == 0:
        return default
    if not span[0] <= number <= span[1]:
        # Not clamped: a file cut at another height than the one asked for prints the
        # colours in the wrong layers, and the person would never know why.
        raise ExportError(f"The {what} must be between {span[0]:g} and {span[1]:g} mm; {number:g} mm was asked "
                          f"for. Choose a height in that range, such as {default:g} mm.")
    return round(number, 4)


def heights(layer_mm=0, first_layer_mm=0, default_layer: float = DEFAULT_LAYER_MM) -> tuple:
    """(layer, first layer) in mm, 0 taking the defaults; outside the ranges refused in words."""
    return (_height(layer_mm, default_layer, LAYER_RANGE, "layer height"),
            _height(first_layer_mm, DEFAULT_FIRST_MM, FIRST_RANGE, "first layer height"))


# ---------------------------------------------------------------- the tools
def check_tools(tools: dict) -> None:
    """Refused with the panel's own sentences when these tools cannot mix."""
    if int(tools["count"]) <= 1:
        raise ExportError(TOOLS.ONE_FILAMENT_WARNING)
    if sum(1 for s in tools["slots"] if s["role"] == "colour") < MIX.MIN_INKS:
        raise ExportError(TOOLS.FEW_COLOURS_WARNING)


def colour_tools(tools: dict) -> list:
    """The tool number (1-based) of each colour tool, in the order of TOOLS.colour_inks."""
    return [number for number, slot in enumerate(tools["slots"], start=1) if slot["role"] == "colour"]


def filaments(tools: dict) -> list:
    """Every tool as the slicer's filament of the same number: [{tool, role, hex, name, code}]."""
    inks = iter(TOOLS.colour_inks(tools))
    out = []
    for number, slot in enumerate(tools["slots"], start=1):
        if slot["role"] == "colour":
            ink = next(inks)
            out.append({"tool": number, "role": "colour", "hex": ink["hex"], "name": ink["name"],
                        "code": ink["code"]})
        else:
            out.append({"tool": number, "role": slot["role"], "hex": NOT_COLOUR,
                        "name": ROLE_NAMES[slot["role"]], "code": ""})
    return out


def patterns(parts_list, tools: dict) -> list:
    """Each recipe's layer repeat as tool numbers: C1 : Y3 on tools 1 and 3 is [1, 3, 3, 3]."""
    numbers = colour_tools(tools)
    return [[numbers[ink] for ink in TOOLS.layer_pattern(parts)] for parts in parts_list]


# ---------------------------------------------------------------- the backing (T4)
def white_ink(inks) -> int | None:
    """Which ink is the white: the one lettered W if it is light, else the lightest above WHITE_L."""
    inks = list(inks)
    if not inks:
        return None
    lightness = [float(CM.hex_to_lab(i["hex"])[0]) for i in inks]
    for index, ink in enumerate(inks):
        if str(ink.get("code", "")).upper() == "W" and lightness[index] > WHITE_L:
            return index
    lightest = int(np.argmax(lightness))
    return lightest if lightness[lightest] > WHITE_L else None


def mean_lightness(printed) -> float | None:
    """Area-weighted CIE L* of [(hex, weight)], None when nothing has any weight."""
    weights = np.array([float(w) for _, w in printed], dtype=np.float64)
    if not len(weights) or weights.sum() <= 0:
        return None
    lightness = np.array([float(CM.hex_to_lab(h)[0]) for h, _ in printed])
    return float((lightness * weights).sum() / weights.sum())


def choose_backing(choice: str, tools: dict, printed=None, for_card: bool = False) -> tuple:
    """
    (backing, notes): the backing as {tool, hex, name, why} or None, and sentences
    about anything that did not go as asked. `printed` is [(hex, weight)] of the
    colours as they print, for "auto"; the card has every colour and takes white.
    """
    choice = str(choice or "auto").strip().lower()
    if choice not in BACKINGS:
        raise ExportError(f"The backing must be Auto, White, Black or None; '{str(choice)[:20]}' is not one "
                          "of them.")
    if choice == "matched":
        raise ExportError("White or black under each colour works only for Full colour saved for Bambu Studio's "
                          "mixed filaments. Choose Auto, White, Black or None here.")
    if choice == "none":
        return None, []
    inks = TOOLS.colour_inks(tools)
    numbers = colour_tools(tools)
    found = {"white": white_ink(inks), "black": MIX.black_ink(inks)}

    def backing(which: str, why: str) -> dict:
        ink = inks[found[which]]
        return {"tool": numbers[found[which]], "hex": ink["hex"], "name": ink["name"], "why": why}

    if choice in ("white", "black"):
        if found[choice] is None:
            other = "Black" if choice == "white" else "White"
            raise ExportError(f"No tool holds {choice}, so it cannot be the backing. Choose Auto, {other} or None, "
                              f"or set a tool to {choice} under What each tool holds.")
        return backing(choice, f"You chose {choice} as the backing."), []

    notes = []
    lightness = mean_lightness(printed or [])
    if for_card or lightness is None:
        wanted = "white"
        reason = ("Auto chose white: the card holds every colour, light and dark, and white is the backing "
                  "the Fast preset prints with.")
    elif lightness >= AUTO_L:
        wanted = "white"
        reason = (f"Auto chose white: the colours are light on average (lightness {lightness:.0f} of 100), "
                  "and white behind them keeps them bright.")
    else:
        wanted = "black"
        reason = (f"Auto chose black: the colours are dark on average (lightness {lightness:.0f} of 100), "
                  "and black behind them keeps them deep.")
    if found[wanted] is not None:
        return backing(wanted, reason), notes
    other = "black" if wanted == "white" else "white"
    if found[other] is not None:
        why = f"Auto would take {wanted}, but no tool holds {wanted}, so {other} backs the colours instead."
        notes.append(why)
        return backing(other, why), notes
    notes.append("No tool holds white or black, so there is no backing: the colour fills the part. "
                 "Load white or black on a tool for brighter or deeper colours.")
    return None, notes


def matched_backing(tools, printed) -> dict:
    """
    White under the light colours and black under the dark ones: {white, black} (each
    {tool, hex, name}) and `light`, one bool per colour of `printed` (hex, as it prints),
    true where its lightness is at least AUTO_L, and `either`, true where it is within
    EITHER_L of it and suits both. Refused in words without both a white and a black tool.
    """
    inks = TOOLS.colour_inks(tools)
    numbers = colour_tools(tools)
    found = {"white": white_ink(inks), "black": MIX.black_ink(inks)}
    lacking = [k for k, v in found.items() if v is None]
    if lacking:
        raise ExportError(f"No tool holds {' or '.join(lacking)}, so there cannot be white under the light colours "
                          f"and black under the dark. Set a tool to {' and '.join(lacking)} under What each tool "
                          "holds, or choose one backing (Auto, White or Black).")
    if found["white"] == found["black"]:
        raise ExportError("The white and the black are the same tool. Choose one backing (Auto, White or Black).")
    out = {k: {"tool": numbers[i], "hex": inks[i]["hex"], "name": inks[i]["name"]} for k, i in found.items()}
    lightness = [float(CM.hex_to_lab(h)[0]) for h in printed]
    out["light"] = [v >= AUTO_L for v in lightness]
    out["either"] = [abs(v - AUTO_L) < EITHER_L for v in lightness]
    return out


def matched_steps(matched: dict, built: dict) -> list:
    """The slicer steps a matched-backing export adds, in place of the single backing's."""
    tools = {"white": matched["white"], "black": matched["black"]}
    inside, zone = tools[built["inside"]], (tools[built["zone"]] if built.get("zone") else None)
    steps = [f"Under the multi-material settings, set 'Maximum width of a segmented region' to "
             f"{matched['colour_mm']:g} mm, so the mixes are the outer {matched['colour_mm']:g} mm and the backing "
             "shows just behind them. Left at 0, the mixes fill the whole model and there is no backing."]
    if zone:
        steps.append(f"The model comes in as one object of two parts: {built['parts'][0]['name']} on T{inside['tool']} "
                     f"{inside['name']}, and {built['parts'][1]['name']} on T{zone['tool']} {zone['name']} "
                     f"({matched['colour_mm'] + matched['backing_mm']:g} mm deep under the "
                     f"{'dark' if built['zone'] == 'black' else 'light'} colours). Check them in the Objects list: "
                     "if either shows another filament, right-click it, Change filament, and pick the one named here.")
    else:
        why = {"small": f"the {'dark' if built.get('other') == 'black' else 'light'} colours are in places too "
                        f"small or thin to put {built.get('other', 'the other backing')} behind them on their own",
               "failed": f"{built.get('other', 'the other backing')} could not be cut out of this model"
               }.get(built.get("alone"), "every colour wants the same backing")
        steps.append(f"The model is one part on T{inside['tool']} {inside['name']}: {why}. Check it in the Objects "
                     "list, and if it shows another filament, right-click it, Change filament, and pick that one.")
    steps.append(f"White is under {built['white_share']:.0%} of the surface.")
    return steps


# ---------------------------------------------------------------- what cannot mix
# A face this close to level (the cosine of 8 degrees) is printed in one layer or in
# stripes millimetres wide: one filament of its recipe at a time, never the mix.
FLAT_NORMAL_Z = 0.99
# Said only when this much of the mixed colour lies flat.
FLAT_SHARE = 0.05


def layers_words(layers: int, layer_mm: float, first_mm: float = 0.0) -> str:
    """'12 layers of 0.12 mm', or '12 layers (the first 0.2 mm, then 0.12 mm)'."""
    noun = f"{layers:,} layer{'s' if layers != 1 else ''}"
    if first_mm > 0 and abs(first_mm - layer_mm) > 1e-9 and layers > 1:
        return f"{noun} (the first {first_mm:g} mm, then {layer_mm:g} mm)"
    return f"{noun} of {(first_mm if layers == 1 and first_mm > 0 else layer_mm):g} mm"


def cannot_mix_notes(mesh_mm, face_recipe, pattern_list, labels, layers: int | None, layer_mm: float,
                     first_mm: float = 0.0, flat_too: bool = True) -> list:
    """Sentences about mixed colours the layers cannot mix: on flat faces, or on too few layers.
    `layers` None skips the second (sublayers mix inside every layer, however few);
    `flat_too` False the first (dithering mixes a flat top across it)."""
    face_recipe = np.asarray(face_recipe, dtype=np.int64)
    mixed = np.array([len(set(p)) > 1 for p in pattern_list], dtype=bool)
    on_mixed = mixed[face_recipe] if len(face_recipe) else np.zeros(0, dtype=bool)
    notes = []
    if not on_mixed.any():
        return notes
    area = np.asarray(mesh_mm.area_faces, dtype=np.float64)
    flat = on_mixed & (np.abs(np.asarray(mesh_mm.face_normals)[:, 2]) > FLAT_NORMAL_Z)
    share = float(area[flat].sum() / max(float(area[on_mixed].sum()), 1e-12))
    if flat_too and share >= FLAT_SHARE:
        notes.append(f"About {share * 100:.0f}% of the mixed colour lies on flat faces (tops and bottoms). A flat "
                     "face is printed in one layer, so it shows one filament of its recipe, not the mix. Turn the "
                     "model so those colours are on its sides, or expect them in a single colour.")
    used = np.unique(face_recipe[on_mixed])
    longest = max(used, key=lambda r: len(pattern_list[r]))
    if layers is not None and layers < len(pattern_list[longest]):
        notes.append(f"This model is only {layers_words(layers, layer_mm, first_mm)} tall, fewer "
                     f"than the {len(pattern_list[longest])} that {labels[longest]} takes to mix, so it prints as "
                     "single filaments. Check its size (Scale) and the unit it was made in, then export again.")
    return notes


# ---------------------------------------------------------------- what to do in the slicer
def slicer_steps(layer_mm: float, first_layer_mm: float, backing, filament_list) -> list:
    """The settings the person must make in the slicer, as plain sentences, in order."""
    steps = [f"Set the layer height to {layer_mm:g} mm and the first layer to {first_layer_mm:g} mm. "
             "Any other height prints the colours in the wrong layers."]
    if backing:
        steps.append(f"Set the object's filament to {backing['tool']} ({backing['name']}): right-click it, "
                     "Change filament. That is the backing inside the walls.")
        steps.append(f"Under the multi-material settings, set 'Maximum width of a segmented region' to "
                     f"{SEGMENT_MM:g} mm, so only the outer walls are coloured and the inside is the backing.")
    colours = [f"T{f['tool']} {f['name']}" for f in filament_list if f["role"] == "colour"]
    unused = [f"T{f['tool']}" for f in filament_list if f["role"] != "colour"]
    line = (f"Load the filaments as listed: {', '.join(colours)} (Sync in Bambu Studio reads them from the "
            "printer).")
    if unused:
        line += f" {_and(unused)} {'is' if len(unused) == 1 else 'are'} not used by this print."
    steps.append(line)
    return steps


def _and(items) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def readme_path(path: str) -> str:
    """The how-to-print file beside the 3MF: same folder, same stem + '-how-to-print.txt'."""
    return os.path.splitext(path)[0] + "-how-to-print.txt"


def write_readme(path: str, title: str, steps, filament_list, backing, notes=(), more=(),
                 intro: str = "Before you slice, in Bambu Studio, Orca Slicer or Creality Print:",
                 ending=None) -> str:
    """Write the steps and the filament list beside the 3MF; returns its path."""
    lines = [title, "=" * len(title), "", intro, ""]
    lines += [f"{number}. {step}" for number, step in enumerate(steps, start=1)]
    lines += ["", "Filaments (filament number = tool number):", ""]
    for f in filament_list:
        what = f"{f['name']} ({f['hex']})" if f["role"] == "colour" else f"{f['name']}, not used"
        lines.append(f"  T{f['tool']}  {what}")
    lines += [""]
    if backing:
        lines += [f"Backing: T{backing['tool']} {backing['name']}. {backing['why']}", ""]
    else:
        lines += ["Backing: none. The painted colour fills the part.", ""]
    lines += list(notes) + ([""] if notes else []) + list(more)
    lines += [""] + list(ending if ending is not None else
                         ["Do the steps above: the colours only mix if the slicer's layers are the ones the",
                          "file was cut for."]) + [""]
    out = readme_path(path)
    with open(out, "w", encoding="utf-8", newline="\r\n") as handle:
        handle.write("\n".join(lines))
    return out


def write(mesh_mm, face_tool, filament_list, path: str, mixed: dict, name: str = "") -> dict:
    """The 3MF itself: every triangle painted, filament k = tool k."""
    palette = [{"hex": f["hex"], "name": f["name"]} for f in filament_list]
    return CE.write_3mf(mesh_mm, face_tool, palette, path, name=name, paint_all=True, mixed=mixed)


# ---------------------------------------------------------------- full colour: the slicers' mixed filaments
# Bambu Studio holds at most 32 physical filaments and 64 mixed ones after them (Model.hpp
# MAX_PHYSICAL_FILAMENT_COUNT, MAX_MIXED_FILAMENT_COUNT, from 2.9.1). It reads mixes from
# a 3MF it did not write (mixed_filament_definitions, ExternalMixedFilament) from 2.9.2.
BAMBU_MIN = "2.9.2"
# PrusaSlicer's ColorMix ("virtual extruders"), 2–3 filaments a mix, came in 2.9.6. It
# prints a mix as whole layers in a short repeat of its own near the shares; Prusa's
# guide asks for layers of 0.15 mm at most, 0.1 mm better.
PRUSA_MIN = "2.9.6"
PRUSA_MAX_LAYER_MM = 0.15
PRUSA_BEST_LAYER_MM = 0.1
MAX_PHYSICAL = 32
MAX_MIXES = 64
# Full colour with Bambu Studio's mixed filaments: its guide suggests 0.2 mm mixed
# layers on a 0.4 mm nozzle (second-hand, BAMBU-MIXING-FINDINGS); the bands export
# keeps the Fast preset's 0.12 mm, since there the file itself is cut in layers.
MIXED_LAYER_MM = 0.2
# The setting's name exactly as Bambu Studio shows it (PrintConfig.cpp's label: the
# slicer spells it the American way, and a person searching its settings for
# "colour" would not find it).
SUBLAYER_SETTING = "Mixed color sublayer"
FULL_METHODS = ("mixed", "prusa", "bands", "dither")
# The methods where the slicer itself mixes: one mixed filament per mix, after the tools.
MIXING_METHODS = ("mixed", "prusa")
SLICER_OF = {"mixed": "Bambu Studio", "prusa": "PrusaSlicer"}


def _ids(tools) -> str:
    """A g-tag's filament ids: single digits run together ("135"), else with slashes."""
    return "".join(str(t) for t in tools) if max(tools) <= 9 else "/".join(str(t) for t in tools)


def mixed_definitions(recipes, numbers, tool_count: int, slicer: str = "Bambu Studio") -> tuple:
    """
    Paint states and Bambu Studio's `mixed_filament_definitions` for full-colour recipes.

    `recipes` are the palette's recipes (parts [[ink, percent]]), `numbers[ink]` the
    tool of each colour ink, `tool_count` how many tools (physical filaments) the file
    lists. A recipe of one ink paints its tool's state; each different mix is a row,
    and a row's state is tool_count + 1 + its place among the rows (Bambu Studio's
    rule for the external format: ExternalMixedFilament.hpp, read, not copied):

        two inks    "a,b,1,1,<b's percent>"
        three inks  "a,b,1,1,50,g<ids>,w<p/p/p>,m0"   (the g/w tags carry the shares;
                                                         m0 is the layer-cycle mode)

    Components are in ascending tool number, the order Bambu prints sublayers in.
    Returns (state of each recipe, [{state, tools, parts [[tool, percent]], row}], the
    definitions joined by ';'). Refused in words past MAX_PHYSICAL tools or MAX_MIXES.
    PrusaSlicer numbers its mixes the same way (physical count + 1 on), and takes 2–3
    filaments a mix too; `slicer` names the one the words are about.
    """
    if tool_count > MAX_PHYSICAL:
        raise ExportError(f"Exporting {slicer}'s mixed filaments works with at most {MAX_PHYSICAL} tools; this printer has "
                          f"{tool_count}. Choose the Layer bands method instead.")
    states, rows, seen = [], [], {}
    for parts in (r["parts"] for r in recipes):
        by_tool = sorted((int(numbers[int(ink)]), int(round(float(share)))) for ink, share in parts)
        if len(by_tool) == 1:
            states.append(by_tool[0][0])
            continue
        key = tuple(by_tool)
        if key not in seen:
            tools = [t for t, _ in by_tool]
            shares = [p for _, p in by_tool]
            if len(set(tools)) != len(tools) or sum(shares) != 100 or min(shares) <= 0:
                raise ExportError("A mix has shares that do not add up. Make full colour again, then export.")
            if len(by_tool) == 2:
                row = f"{tools[0]},{tools[1]},1,1,{shares[1]}"
            elif len(by_tool) == 3:
                row = f"{tools[0]},{tools[1]},1,1,50,g{_ids(tools)},w{'/'.join(str(p) for p in shares)},m0"
            else:
                raise ExportError(f"A mix uses more than three filaments, which {slicer}'s mixed filaments do not "
                                  "take. Make full colour again, then export.")
            seen[key] = tool_count + 1 + len(rows)
            rows.append({"state": seen[key], "tools": tools, "parts": [list(p) for p in by_tool], "row": row})
        states.append(seen[key])
    if len(rows) > MAX_MIXES:
        raise ExportError(f"This paint needs {len(rows)} mixed colours, more than the {MAX_MIXES} "
                          f"{'Bambu Studio takes' if slicer == 'Bambu Studio' else 'this export takes'}. "
                          "Make full colour again with 64 colours or fewer, or choose the Layer bands method.")
    return states, rows, ";".join(r["row"] for r in rows)


def project_settings(filament_list, definitions: str) -> dict:
    """
    The three keys Bambu Studio reads from a third-party 3MF's project settings: the
    physical filaments' colours (tool order, support and spare grey), their type (PLA:
    Meshwright does not know what is loaded, and Bambu picks the printer's own PLA
    preset for it), and the mixes. Nothing else, so nothing else is taken over.
    """
    return {"filament_colour": [f["hex"] for f in filament_list],
            "filament_type": ["PLA"] * len(filament_list),
            "mixed_filament_definitions": definitions}


def prusa_spectrum(filament_list, rows) -> dict:
    """
    PrusaSlicer's mixed filaments (PRUSA_SPECTRUM, its format version 1): the tools in
    order, with their colours, and one "virtual extruder" per mix, numbered as
    mixed_definitions numbers them, its shares as fractions (PrusaSlicer evens them to
    a sum of 1 itself). The colours of the tools become the printer's extruder colours
    in PrusaSlicer, which is what makes the mixes it predicts match.
    """
    return {
        "version": 1,
        "physical_extruders": [{"id": number, "color": f["hex"]} for number, f in enumerate(filament_list, start=1)],
        "virtual_extruders": [{"id": int(r["state"]), "kind": "fullspectrum", "color": r["hex"],
                               "components": [{"extruder": int(tool), "ratio": round(float(share) / 100.0, 4)}
                                              for tool, share in r["parts"]]}
                              for r in rows],
    }


def full_steps(method: str, layer_mm: float, first_layer_mm: float, backing, filament_list, mixes: int) -> list:
    """The slicer steps of a full-colour export, as plain sentences, in order."""
    if method == "dither":
        return slicer_steps(layer_mm, first_layer_mm, backing, filament_list) + [
            "Each mixed colour is cut into small patches of its filaments, so the preview in the slicer looks "
            "speckled up close. That is the mix: a step or two back it reads as one colour, sooner the shorter the patches."]
    if method not in MIXING_METHODS:
        return slicer_steps(layer_mm, first_layer_mm, backing, filament_list)
    colours = [f"T{f['tool']} {f['name']}" for f in filament_list if f["role"] == "colour"]
    unused = [f"T{f['tool']}" for f in filament_list if f["role"] != "colour"]
    loaded = f"The filaments come in as {', '.join(colours)}"
    loaded += (f" and {mixes} mixed colour{'s' if mixes != 1 else ''} after them." if mixes else
               ". Every colour here is one filament, so there are no mixed colours.")
    if unused:
        loaded += f" {_and(unused)} {'is' if len(unused) == 1 else 'are'} not used by this print."
    if method == "prusa":
        tools = len(filament_list)
        steps = [f"Open this file in PrusaSlicer {PRUSA_MIN} or later with File > Open Project (Ctrl+O). Dragged in, "
                 "double-clicked or imported, it comes in without its mixes.",
                 loaded.replace("filaments come in as", "extruders come in as").replace("mixed colours", "mixed extruders")
                 .replace("mixed colour", "mixed extruder"),
                 f"Your printer in PrusaSlicer needs {tools} extruder{'s' if tools != 1 else ''} or more. Its extruder "
                 "colours change to these filaments' colours, so the preview shows the mixes as they will print.",
                 "PrusaSlicer prints a mix as whole layers of each filament in turn, in a short repeat close to these "
                 f"shares. Use layers of {PRUSA_MAX_LAYER_MM:g} mm or thinner ({PRUSA_BEST_LAYER_MM:g} mm mixes best), "
                 "so the layers blend."]
        if backing:
            steps.append(f"Set the object's extruder to {backing['tool']} ({backing['name']}): right-click it, "
                         "Change extruder. That is the backing inside the walls.")
            steps.append(f"Switch to Expert mode (top right), then under Print Settings > Multiple Extruders set "
                         f"'Maximum width of a segmented region' to {SEGMENT_MM:g} mm, so only the outer walls are "
                         "coloured and the inside is the backing.")
        steps.append("Mixed colours work best on upright walls; flat tops show one filament.")
        return steps
    steps = [f"Open this file on its own in Bambu Studio {BAMBU_MIN} or later, on an empty plate (double-click it, or "
             "File > Open). Added to a plate that has other things on it, the mixes are lost.",
             "In Snapmaker Orca, bring it in with File > Import on an empty plate instead, and choose geometry "
             "only if asked: opening it as a project would replace your printer settings.", loaded,
             f"Turn on '{SUBLAYER_SETTING}' under Quality for the smoothest mixes. Bambu's guide suggests "
             f"{MIXED_LAYER_MM:g} mm layers with a 0.4 mm nozzle.",
             "When you save, use File > Save Project As, so this file stays as Meshwright saved it."]
    if backing:
        steps.append(f"Set the object's filament to {backing['tool']} ({backing['name']}): right-click it, "
                     "Change filament. That is the backing inside the walls.")
        steps.append(f"Under the multi-material settings, set 'Maximum width of a segmented region' to "
                     f"{SEGMENT_MM:g} mm, so only the outer walls are coloured and the inside is the backing.")
    steps.append("Mixed colours work best on upright walls; flat tops show one filament.")
    return steps
