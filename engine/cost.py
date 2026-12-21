"""
How much material a print takes, what it costs, and roughly how long it runs.

A slicer knows this exactly, because it plans every line. Meshwright does not slice,
so it estimates from what it can measure — the model's volume and surface — the way
a slicer builds a print:

* **Filament (FDM).** A shell around the outside (a few walls of nozzle-wide lines on
  the sides, a few solid layers on top and bottom), and sparse infill inside, at the
  infill percentage. The shell is worked out per face: a vertical face gets the
  walls' thickness, a flat face the top or bottom layers', a sloped one a share of
  each. Grams follow from the material's density, metres from the filament's
  diameter. Time is the plastic divided by how fast the printer lays it on average,
  plus a moment per layer, plus every filament change.
* **Resin.** The solid volume plus an allowance for supports, in millilitres. Time
  barely depends on the model: every layer takes the same exposure and lift, so it
  is the layer count times the seconds per layer.

None of these is a measurement of the print, and the result says so with an error
band. Typing in what your slicer said for one model calibrates the estimate for that
printer from then on (`calibrated`): later models come much closer.

Supports on a filament print are not counted yet (Meshwright does not yet know which
way up it will print); the result says that too.
"""
import math

import numpy as np

from engine import units as UNITS

# g/cm³, the values on the spool label of common filaments (PLA 1.24 is Prusament's
# and Bambu's datasheet figure; the others are the usual published densities).
MATERIALS = {
    "PLA": 1.24, "PETG": 1.27, "ABS": 1.04, "ASA": 1.07, "TPU": 1.21, "PC": 1.20, "PA": 1.14,
}
RESIN_DENSITY = 1.10              # g/ml, standard photopolymer (1.05–1.25 by brand)
FILAMENT_DIAMETER_MM = 1.75

# What a slicer does by default (Bambu Studio / Orca "0.20 mm Standard", PrusaSlicer
# much the same): two walls of a line a little wider than the nozzle, five solid top
# layers and three bottom ones, 15 % infill.
DEFAULT_WALLS = 2
DEFAULT_TOP_LAYERS = 5
DEFAULT_BOTTOM_LAYERS = 3
DEFAULT_INFILL = 15.0
LINE_WIDTH_FACTOR = 1.05

# Average plastic laid per second over a whole print — travel, small perimeters and
# slow first layers included, which is why it is a fraction of a printer's top flow.
# A modern fast printer (input shaping, CoreXY or similar) averages about 4 mm³/s on a
# small figure at 0.2 mm, an older bed-slinger about 1.6. Rough by nature: calibrate.
FLOW_MM3_S = {"fast": 4.0, "classic": 1.6}
SECONDS_PER_LAYER = 1.5           # travel to start, retraction, a layer change
# A filament change: a few seconds on a tool changer (the P3C quotes under 6 s for a
# swap; a little more for the move and a prime), about a minute on a single-nozzle
# AMS-style system, which cuts, unloads, loads and purges. Purge is what is pushed
# out to clean the nozzle: a few tenths of a gram on a single nozzle, next to nothing
# on a tool changer. Both are rough and editable.
CHANGE_SECONDS = {"toolchanger": 8.0, "single_nozzle": 60.0}
PURGE_G = {"toolchanger": 0.05, "single_nozzle": 0.3}

RESIN_SUPPORT_SHARE = 0.10        # supports and rafts, as a share of the model
RESIN_SECONDS_PER_LAYER = 7.0     # exposure plus lift on a current mono-LCD printer

# How far off an estimate can be: before calibration, and after.
BAND = {"fdm": (0.25, 0.35), "resin": (0.15, 0.20)}
BAND_CALIBRATED = {"fdm": (0.10, 0.15), "resin": (0.10, 0.10)}

# Makers and models known to print fast; anything else is assumed a classic machine.
FAST_MAKERS = {"bambu lab", "voron"}
FAST_MODELS = {"k1", "k1 max", "k2 plus", "centauri carbon", "kobra s1", "kobra 3", "q1 pro", "x-plus 3",
               "core one", "mk4s", "xl", "sv08", "ender 3 v3", "neptune 4", "neptune 4 plus",
               "adventurer 5m pro"}


class NotEstimable(ValueError):
    """The model cannot be estimated as it is; the message says what to do."""


def speed_class(machine: dict | None) -> str:
    """'fast' or 'classic', from the printer's own `speed` or what is known about it."""
    if not machine:
        return "fast"
    if machine.get("speed") in FLOW_MM3_S:
        return machine["speed"]
    if str(machine.get("maker", "")).lower() in FAST_MAKERS or str(machine.get("model", "")).lower() in FAST_MODELS:
        return "fast"
    return "classic"


def change_kind(machine: dict | None) -> str:
    """'toolchanger' for printers with a nozzle per filament, else 'single_nozzle'."""
    slots = (machine or {}).get("slots") or {}
    kind = slots.get("type") if isinstance(slots, dict) else None
    if kind == "toolchanger":
        return "toolchanger"
    if kind == "hybrid":
        # Several nozzles beside filament units: a tool change while the filaments fit the
        # nozzles (H2C's seven, P3C's heads); two nozzles (H2D, X2D) mostly swap filament.
        return "toolchanger" if int(slots.get("tools") or 0) >= 4 else "single_nozzle"
    system = str((machine or {}).get("colour_system") or "").lower()
    return "toolchanger" if "toolhead" in system or "nozzle" in system else "single_nozzle"


def _shell_volume(mesh, scale: float, walls: int, line_mm: float, layer_mm: float,
                  top_layers: int, bottom_layers: int) -> float:
    """mm³ of solid shell: each face times the thickness of shell behind it."""
    area = np.asarray(mesh.area_faces, dtype=np.float64) * scale * scale
    nz = np.asarray(mesh.face_normals, dtype=np.float64)[:, 2]
    flat = np.abs(nz)
    side = walls * line_mm
    cap = np.where(nz >= 0, top_layers, bottom_layers) * layer_mm
    # A face's share of "flat" decides whether the walls or the solid layers back it.
    thickness = (1.0 - flat) * side + flat * cap
    return float((area * thickness).sum())


def _duration(seconds: float) -> str:
    minutes = int(round(seconds / 60.0))
    if minutes < 60:
        return f"{max(1, minutes)} min"
    hours, minutes = divmod(minutes, 60)
    if hours >= 24:
        days, hours = divmod(hours, 24)
        return f"{days} d {hours} h"
    return f"{hours} h {minutes:02d} min"


def _fur_usage(rows, material, price, factor, notes):
    """Thin strands and the cut-away wall are solid, regardless of body infill."""
    areas = []
    volume = grams = cost = 0.0
    for row in rows:
        if row["style"] == "fuzzy":
            notes.append(f'{row["name"]} changes the body paint. Extra fuzzy skin plastic depends on the slicer.')
            continue
        kind = row["material"] or material
        rate = row["price_per_kg"] or price
        mm3 = row["volume_mm3"] + row["wall_mm3"]
        g = mm3 * factor * MATERIALS[kind] / 1000
        wall_g = row["wall_mm3"] * factor * MATERIALS[kind] / 1000
        volume += mm3
        grams += g
        cost += g * rate / 1000
        areas.append({"name": row["name"], "filament": row["filament"], "material": kind,
                      "grams": round(g, 4), "wall_g": round(wall_g, 4),
                      "price_per_kg": rate or None, "cost": round(g * rate / 1000, 4) if rate else None})
        wall = f", including {wall_g:.3g} g for the removable wall" if wall_g else ""
        notes.append(f'{row["name"]} uses about {g:.3g} g of {kind} on filament {row["filament"]}{wall}.')
    return volume, grams, cost, areas


def estimate(mesh, *, technology: str = "fdm", nozzle_mm: float = 0.4, layer_mm: float = 0.2,
             mm_per_unit: float = 1.0, material: str = "PLA", infill_percent: float = DEFAULT_INFILL,
             walls: int = DEFAULT_WALLS, top_layers: int = DEFAULT_TOP_LAYERS,
             bottom_layers: int = DEFAULT_BOTTOM_LAYERS, price_per_kg: float = 0.0,
             price_per_litre: float = 0.0, speed: str = "fast", changes: int = 0,
             change: str = "single_nozzle", purge_g: float | None = None,
             calibration: dict | None = None, fur=None) -> dict:
    """
    Material, money and time for printing `mesh` as it stands.

    `calibration` is {"grams": factor, "time": factor} from comparing an earlier
    estimate with what the slicer said; 1.0 when there is none.
    """
    if mesh is None or not len(mesh.faces):
        raise NotEstimable("There is no model to estimate.")
    if not mesh.is_watertight:
        raise NotEstimable("This model is not a closed solid, so it has no volume to weigh. "
                           "Press Repair first, then estimate again.")
    scale = float(mm_per_unit)
    volume = abs(float(mesh.volume)) * scale ** 3                      # mm³
    if volume <= 0:
        raise NotEstimable("This model encloses no volume, so there is nothing to print. "
                           "Repair it, or give it thickness where it was made.")
    span = np.ptp(np.asarray(mesh.vertices, dtype=np.float64), axis=0) * scale
    height, largest = float(span[2]), float(span.max())
    layer_mm = float(layer_mm)
    layers = max(1, int(math.ceil(height / layer_mm))) if layer_mm > 0 else 1
    calibration = calibration or {}
    grams_factor = float(calibration.get("grams") or 1.0)
    time_factor = float(calibration.get("time") or 1.0)
    calibrated = bool(calibration.get("grams") or calibration.get("time"))
    notes = []

    if technology == "resin":
        ml = volume / 1000.0 * (1.0 + RESIN_SUPPORT_SHARE) * grams_factor
        seconds = layers * RESIN_SECONDS_PER_LAYER * time_factor
        band = (BAND_CALIBRATED if calibrated else BAND)["resin"]
        notes.append("Printed solid. Hollowing a large model saves most of this resin.")
        out = {
            "technology": "resin", "volume_cm3": round(volume / 1000.0, 2),
            "ml": round(ml, 1), "grams": round(ml * RESIN_DENSITY, 1),
            "cost": round(ml / 1000.0 * float(price_per_litre), 2) if price_per_litre else None,
            "price_per_litre": float(price_per_litre) or None,
            "supports_share": RESIN_SUPPORT_SHARE,
        }
    else:
        density = MATERIALS.get(str(material).upper())
        if density is None:
            raise NotEstimable(f"Meshwright does not know the material {material!r}. "
                               f"Choose one of {', '.join(MATERIALS)}.")
        line = float(nozzle_mm) * LINE_WIDTH_FACTOR
        shell = min(volume, _shell_volume(mesh, scale, int(walls), line, layer_mm,
                                          int(top_layers), int(bottom_layers)))
        infill = (volume - shell) * max(0.0, min(100.0, float(infill_percent))) / 100.0
        added, added_g, added_cost = 0.0, 0.0, 0.0
        if fur:
            from engine.filament_changes import layer_count
            height, largest = fur["size_mm"][2], max(fur["size_mm"])
            layers = layer_count(height, layer_mm, fur["first_mm"])
            added, added_g, added_cost, areas = _fur_usage(
                fur["rows"], str(material).upper(), float(price_per_kg), grams_factor, notes)
            shell += added
            volume += added
        laid = shell + infill                                          # mm³, as estimated
        plastic = laid * grams_factor                                  # as the slicer would weigh it
        body_g = (laid - added) * grams_factor / 1000.0 * density
        grams = body_g + added_g
        changes = max(0, int(changes))
        purge_each = PURGE_G[change] if purge_g is None else max(0.0, float(purge_g))
        purge = changes * purge_each
        metres = plastic / (math.pi * (FILAMENT_DIAMETER_MM / 2.0) ** 2) / 1000.0
        flow = FLOW_MM3_S.get(speed, FLOW_MM3_S["fast"])
        # Time is calibrated on its own, against the estimate's own plastic, so the two
        # calibrations never pull on each other.
        printing = (laid / flow + layers * SECONDS_PER_LAYER) * time_factor
        swapping = changes * CHANGE_SECONDS[change]
        seconds = printing + swapping
        band = (BAND_CALIBRATED if calibrated else BAND)["fdm"]
        if shell >= volume:
            notes.append("The model is thin enough that it prints solid all through.")
        notes.append("Supports are not counted: an overhanging model takes more.")
        total_g = grams + purge
        out = {
            "technology": "fdm", "material": str(material).upper(), "density": density,
            "volume_cm3": round(volume / 1000.0, 2),
            "shell_cm3": round(shell / 1000.0, 2), "infill_cm3": round(infill / 1000.0, 2),
            "infill_percent": float(infill_percent),
            "grams": round(grams, 1), "metres": round(metres, 2),
            "changes": changes, "purge_g_each": round(purge_each, 2), "purge_g": round(purge, 1),
            "total_g": round(total_g, 1),
            "cost": round((body_g + purge) / 1000.0 * float(price_per_kg) + added_cost, 2) if price_per_kg else None,
            "price_per_kg": float(price_per_kg) or None,
            "change_kind": change, "swap_seconds": round(swapping),
            "speed": speed, "flow_mm3_s": flow,
        }
        if fur:
            out["fur"] = {"areas": areas, "grams": round(added_g, 4), "volume_mm3": round(added, 4),
                          "size_mm": fur["size_mm"], "first_layer_mm": fur["first_mm"]}
            if any(a["material"] != out["material"] or a["price_per_kg"] != out["price_per_kg"] for a in areas):
                notes.append("Fur uses its own material and price where specified. Purge uses the body rate.")
    out.update({
        "height_mm": round(height, 2), "layer_mm": layer_mm, "layers": layers,
        "seconds": round(seconds), "duration": _duration(seconds),
        "band": {"material": band[0], "time": band[1]},
        "calibrated": calibrated, "notes": notes,
    })
    # Judged on the largest side, the line Diagnostics and Fix scale draw: a flat 0.3 mm
    # tag 40 mm across is a few layers tall but made in millimetres all the same.
    if layers < 5 and UNITS.looks_wrong(largest):
        notes.append(f"This model measures only {largest:.3g} mm across, so it is probably in metres or "
                     "inches. Set its real size (Scale) and estimate again.")
    return out


def calibration_from(estimate_out: dict, slicer_grams: float = 0.0, slicer_minutes: float = 0.0,
                     before: dict | None = None) -> dict:
    """
    Factors that turn `estimate_out` into what the slicer said for the same model.

    Factors already in use (`before`) are folded in, so calibrating twice does not
    undo the first time. Absurd ratios (a factor below a quarter or above four) are
    refused: they mean a typing mistake or a different model, not a calibration.
    """
    before = before or {}
    out = dict(before)
    if slicer_grams and estimate_out.get("grams"):
        # The model's own material: a slicer lists flushing/purge on a line of its own.
        base = estimate_out["grams"] / float(before.get("grams") or 1.0)
        out["grams"] = _sane(float(slicer_grams) / base, "weight")
    if slicer_minutes and estimate_out.get("seconds"):
        fixed = float(estimate_out.get("swap_seconds") or 0.0)
        varying = (estimate_out["seconds"] - fixed) / float(before.get("time") or 1.0)
        if varying <= 0:
            raise NotEstimable("This estimate has no printing time to compare.")
        if fixed and float(slicer_minutes) * 60.0 <= fixed:
            raise NotEstimable(
                f"The slicer's time is shorter than the filament changes alone (about {_duration(fixed)} here). "
                "Type the slicer's total print time, with the changes in it. If that is what you typed, "
                "check that the slicer uses the same filaments as Meshwright, then try again.")
        out["time"] = _sane((float(slicer_minutes) * 60.0 - fixed) / varying, "time")
    return out


def _sane(factor: float, what: str) -> float:
    if not (0.25 <= factor <= 4.0):
        raise NotEstimable(f"The slicer's {what} is more than four times off this estimate. Check that "
                           "it is for this model at this size and layer height, and type it again.")
    return round(factor, 4)
