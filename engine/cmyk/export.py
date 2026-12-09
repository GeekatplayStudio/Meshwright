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
BACKINGS = ("auto", "white", "black", "none")
# Auto backing: white behind colours that are light on average, black behind dark
# ones; CIE L* 50 is the middle of the lightness scale (the contract's threshold).
AUTO_L = 50.0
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


def heights(layer_mm=0, first_layer_mm=0) -> tuple:
    """(layer, first layer) in mm, 0 taking the defaults; outside the ranges refused in words."""
    return (_height(layer_mm, DEFAULT_LAYER_MM, LAYER_RANGE, "layer height"),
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


# ---------------------------------------------------------------- what cannot mix
# A face this close to level (the cosine of 8 degrees) is printed in one layer or in
# stripes millimetres wide: one filament of its recipe at a time, never the mix.
FLAT_NORMAL_Z = 0.99
# Said only when this much of the mixed colour lies flat.
FLAT_SHARE = 0.05


def cannot_mix_notes(mesh_mm, face_recipe, pattern_list, labels, layers: int, layer_mm: float) -> list:
    """Sentences about mixed colours the layers cannot mix: on flat faces, or on too few layers."""
    face_recipe = np.asarray(face_recipe, dtype=np.int64)
    mixed = np.array([len(set(p)) > 1 for p in pattern_list], dtype=bool)
    on_mixed = mixed[face_recipe] if len(face_recipe) else np.zeros(0, dtype=bool)
    notes = []
    if not on_mixed.any():
        return notes
    area = np.asarray(mesh_mm.area_faces, dtype=np.float64)
    flat = on_mixed & (np.abs(np.asarray(mesh_mm.face_normals)[:, 2]) > FLAT_NORMAL_Z)
    share = float(area[flat].sum() / max(float(area[on_mixed].sum()), 1e-12))
    if share >= FLAT_SHARE:
        notes.append(f"About {share * 100:.0f}% of the mixed colour lies on flat faces (tops and bottoms). A flat "
                     "face is printed in one layer, so it shows one filament of its recipe, not the mix. Turn the "
                     "model so those colours are on its sides, or expect them in a single colour.")
    used = np.unique(face_recipe[on_mixed])
    longest = max(used, key=lambda r: len(pattern_list[r]))
    if layers < len(pattern_list[longest]):
        notes.append(f"This model is only {layers} layer{'s' if layers != 1 else ''} of {layer_mm:g} mm tall, fewer "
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


def write_readme(path: str, title: str, steps, filament_list, backing, notes=(), more=()) -> str:
    """Write the steps and the filament list beside the 3MF; returns its path."""
    lines = [title, "=" * len(title), "", "Before you slice, in Bambu Studio, Orca Slicer or Creality Print:", ""]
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
    lines += ["", "This is Meshwright's first mixed export. Do the steps above: the colours only mix",
              "if the slicer's layers are the ones the file was cut for.", ""]
    out = readme_path(path)
    with open(out, "w", encoding="utf-8", newline="\r\n") as handle:
        handle.write("\n".join(lines))
    return out


def write(mesh_mm, face_tool, filament_list, path: str, mixed: dict, name: str = "") -> dict:
    """The 3MF itself: every triangle painted, filament k = tool k."""
    palette = [{"hex": f["hex"], "name": f["name"]} for f in filament_list]
    return CE.write_3mf(mesh_mm, face_tool, palette, path, name=name, paint_all=True, mixed=mixed)
