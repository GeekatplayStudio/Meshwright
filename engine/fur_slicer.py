"""
The slicer settings fur needs, and a settings file that carries them into the slicer.

Long hair is printed as bars a layer tall and a line wide (engine/bridge_hair.py): it
prints as made only at the layer height, first layer and line width it was made for,
with supports kept out of the gap under it. Those settings cannot travel inside the
3MF. Bambu Studio 2.9 opens a 3MF that is not one of its own projects as geometry and
clears every object and part setting but the filament (Plater.cpp, load_files), and
a 3MF that claims to be a Bambu project replaces the person's printer and filament
settings with the file's. So they go in a process preset of their own: a small JSON
file that inherits the slicer's own process for the person's printer and nozzle, and
changes only what fur needs. It is imported once (File > Import > Import Configs) and
then picked like any other process.

Nothing of a slicer's profiles is copied into Meshwright: the base process is looked
for in the slicer installed on this PC (resources/profiles/<vendor>/process), by name
and printer, at the moment the file is written. Bambu Studio, OrcaSlicer, Creality
Print and the other slicers built on them read these files the same way
(PresetBundle::import_json_presets: "name", "version", "inherits", and
"print_settings_id", which marks a process). PrusaSlicer and the rest get the list
to set by hand.
"""
from __future__ import annotations

import glob
import json
import os
import re

# The slicers whose process presets this writes (engine/slicers.py ids).
PRESET_SLICERS = ("bambu", "orca", "creality", "snapmaker", "elegoo", "anycubic", "qidi", "flashforge")
# Orca and the slicers made from it (not Bambu Studio) print bridges as round lines a
# nozzle tall unless told not to: hair bars a layer tall need flat ones.
_ROUND_BRIDGES = {"orca", "creality", "snapmaker", "elegoo", "anycubic", "flashforge"}
_FILLER = {"nozzle", "lab", "the", "mm"}
# How strong fuzzy fur is: fuzzy skin thickness and point distance in mm, and the fewest walls
# that hold it (the shake should stay within the walls). The slicers' own default is 0.3 and 0.8,
# a fine felt; the rest are starting points to try on a test print, not measured values.
FUZZ = {"felt": (0.3, 0.8, 0), "fur": (0.6, 0.4, 0), "shaggy": (1.0, 0.3, 3)}
FUZZ_WORDS = {"felt": "Felt", "fur": "Fur", "shaggy": "Shaggy"}


def _num(v: float) -> str:
    return f"{float(v):.3f}".rstrip("0").rstrip(".")


def settings(areas, slicer: str = "") -> dict:
    """
    What the slicer must be told for these fur areas (the `areas` rows a fur preview
    or export gives back): {"rows": [{key, value, label, why}], "notes": [...],
    "conflict": str | None}. `rows` are the settings a preset file would carry, in the
    names Bambu Studio and Orca use; `notes` are things to check that are not one setting.
    """
    areas = [a for a in areas or () if isinstance(a, dict)]
    styles = {a.get("style") for a in areas}
    rows, notes, conflict = [], [], None
    hair = [a for a in areas if a.get("style") == "hair"]
    if hair:
        layers = {(round(float(a["layer_mm"]), 3), round(float(a["first_layer_mm"]), 3), round(float(a["line_mm"]), 3))
                  for a in hair if all(k in a for k in ("layer_mm", "first_layer_mm", "line_mm"))}
        if len(layers) > 1:
            conflict = ("The hair areas were made for different layer heights or line widths, and a print has "
                        "one of each. Give every hair area the same Line width, Layer height and First layer.")
        if layers:
            layer, first, line = sorted(layers)[0]
            rows += [
                {"key": "layer_height", "value": _num(layer), "label": "Layer height", "unit": "mm",
                 "why": "The hair bars are one layer tall: at another height they print as gaps or blobs."},
                {"key": "initial_layer_print_height", "value": _num(first), "label": "First layer height", "unit": "mm",
                 "why": "Every bar sits on a layer counted from the first one."},
                {"key": "outer_wall_line_width", "value": _num(line), "label": "Outer wall line width", "unit": "mm",
                 "why": "Each bar is one line this wide."},
                {"key": "inner_wall_line_width", "value": _num(line), "label": "Inner wall line width", "unit": "mm",
                 "why": "So a bar is never split into two thinner lines."},
                {"key": "detect_thin_wall", "value": "1", "label": "Detect thin walls", "unit": "",
                 "why": "A bar is one line wide: without this the slicer can leave it out."},
            ]
        rows += [
            {"key": "enable_support", "value": "0", "label": "Supports", "unit": "",
             "why": "Supports would fill the gap under the hair and glue the strands together."},
            {"key": "reduce_crossing_wall", "value": "1", "label": "Avoid crossing walls", "unit": "",
             "why": "Travel moves across the hair snag and pull strands."},
        ]
        if slicer in _ROUND_BRIDGES:
            rows.append({"key": "thick_bridges", "value": "0", "label": "Thick bridges", "unit": "",
                         "why": "Thick bridges are a nozzle tall; the bars are a layer tall."})
        notes += ["Keep the orientation and size the 3MF has: the bars are laid for it.",
                  "Turn off adaptive (variable) layer height for this model.",
                  "Fans at full speed for bridges help the bars stay straight (a filament setting).",
                  "Cut the thin wall away after printing, as the print guide shows."]
    fuzzy = [a for a in areas if a.get("style") == "fuzzy"]
    if fuzzy:
        strengths = {a.get("fuzz") or "fur" for a in fuzzy}
        strength = max(strengths, key=list(FUZZ).index) if strengths <= set(FUZZ) else "fur"
        if len(strengths) > 1 and conflict is None:
            conflict = ("The fuzzy areas ask for different Fuzz, and a print has one fuzzy skin setting. "
                        "Give every fuzzy area the same Fuzz.")
        thickness, distance, walls = FUZZ[strength]
        rows += [
            {"key": "fuzzy_skin", "value": "none", "label": "Fuzzy skin (none = on painted areas only)", "unit": "",
             "why": "Only where the 3MF paints it. In OrcaSlicer, Disabled would ignore the painting too."},
            {"key": "fuzzy_skin_thickness", "value": _num(thickness), "label": "Fuzzy skin thickness", "unit": "mm",
             "why": f"How far the wall shakes in and out: {FUZZ_WORDS[strength]}."},
            {"key": "fuzzy_skin_point_distance", "value": _num(distance), "label": "Fuzzy skin point distance",
             "unit": "mm", "why": "Closer points make a finer, hairier texture, and a slower print."},
            {"key": "fuzzy_skin_first_layer", "value": "0", "label": "Fuzzy skin on the first layer", "unit": "",
             "why": "A shaking first layer holds the plate less well."},
        ]
        if walls:
            rows.append({"key": "wall_loops", "value": str(walls), "label": "Wall loops", "unit": "",
                         "why": f"A {_num(thickness)} mm shake needs walls at least that thick, or it opens holes."})
        notes.append(f"The {FUZZ_WORDS[strength]} texture is a starting point: print a small test piece first, "
                     "and raise or lower the fuzzy skin thickness to taste.")
    if styles & {"bumps", "porcupine", "toothbrush"}:
        notes.append("Spikes and bristles need no special setting. Check the tips in the sliced preview: "
                     "tips thinner than the nozzle print shorter.")
        if not hair:
            notes.append("If strands point downwards, the slicer may add supports under them; "
                         "they break off with the strands, so check before printing.")
    if "fuzzy" in styles:
        notes.append("The fuzzy areas are painted in the 3MF. Check them in the sliced preview; "
                     "if they are missing, paint them with the slicer's fuzzy skin brush.")
    return {"rows": rows, "notes": notes, "conflict": conflict}


# ---------------------------------------------------------------------- the slicer's own processes
def _tokens(text: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?|[a-z0-9]+", str(text or "").lower())


def printer_matches(name: str, maker: str, model: str, nozzle_mm: float) -> bool:
    """
    Whether a slicer's printer name ("Bambu Lab P3C 0.4 nozzle", "Creality K1 (0.4
    nozzle)") is this maker, model and nozzle and nothing more: "Creality K1 Max" is not a K1.
    """
    words = _tokens(name)
    want = _tokens(maker) + _tokens(model) + [_num(nozzle_mm)]
    for w in want:
        if w not in words:
            return False
        words.remove(w)
    return all(w in _FILLER for w in words)


def profile_roots(exe: str) -> list[str]:
    """Where a slicer installed at `exe` keeps its own profiles."""
    root = os.path.join(os.path.dirname(os.path.abspath(exe)), "resources", "profiles")
    return [root] if os.path.isdir(root) else []


# Each slicer's processes, read once per run: {(root, newest file time): [entries]}.
_INDEX: dict = {}


def _index(root: str) -> list[dict]:
    """Every process of a slicer's own that can be picked: name, printers, layer height, version."""
    files = glob.glob(os.path.join(root, "*", "process", "*.json"))
    try:
        stamp = max((os.path.getmtime(f) for f in files), default=0.0)
    except OSError:
        stamp = 0.0
    key = (os.path.normcase(root), len(files), stamp)
    if key in _INDEX:
        return _INDEX[key]
    versions, entries = {}, []
    for path in files:
        vendor = os.path.basename(os.path.dirname(os.path.dirname(path)))
        if vendor not in versions:
            try:
                with open(os.path.join(root, vendor + ".json"), encoding="utf-8") as handle:
                    versions[vendor] = str(json.load(handle).get("version") or "")
            except (OSError, ValueError, AttributeError):
                versions[vendor] = ""
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or str(data.get("instantiation", "true")).lower() != "true":
            continue
        printers = data.get("compatible_printers") or []
        height = _layer_of(data, path)
        if not printers or height is None:
            continue
        entries.append({"name": str(data.get("name") or os.path.splitext(os.path.basename(path))[0]),
                        "printers": [str(p) for p in printers], "layer_mm": height,
                        "version": versions[vendor], "file": path})
    _INDEX.clear()                      # one slicer at a time is plenty
    _INDEX[key] = entries
    return entries


def find_base(roots, maker: str, model: str, nozzle_mm: float, layer_mm: float | None = None) -> dict | None:
    """
    The slicer's own process for this printer and nozzle nearest `layer_mm` (a
    "Standard" one first when two are as near): {name, layer_mm, version, file}, or None.
    """
    target = float(layer_mm) if layer_mm else 0.2
    best = None
    for root in roots:
        for entry in _index(root):
            if not any(printer_matches(p, maker, model, nozzle_mm) for p in entry["printers"]):
                continue
            score = (round(abs(entry["layer_mm"] - target), 4), "standard" not in entry["name"].lower(),
                     abs(entry["layer_mm"] - 0.2), len(entry["name"]))
            if best is None or score < best[0]:
                best = (score, {k: entry[k] for k in ("name", "layer_mm", "version", "file")})
    return best[1] if best else None


def _layer_of(data: dict, path: str) -> float | None:
    """A process's layer height: its own, else the one its name starts with ("0.20mm ...")."""
    for value in (data.get("layer_height"), os.path.basename(path)):
        found = re.match(r"\s*(\d+(?:\.\d+)?)", str(value or ""))
        if found:
            return float(found.group(1))
    return None


def preset(base: dict, rows, name: str) -> dict:
    """The process preset file: the base process, and only what fur changes."""
    out = {"type": "process", "name": name, "inherits": base["name"], "from": "User",
           "print_settings_id": name, "version": base.get("version") or "1.0.0.0", "is_custom_defined": "0"}
    for row in rows:
        out[row["key"]] = row["value"]
    return out


def preset_name(base_name: str) -> str:
    return f"{base_name} - Meshwright fur"
