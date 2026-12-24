"""
Which filament goes in which slot of the printer, and what each filament change
throws away.

A painted model is printed in filaments 1, 2, 3... as the slicer numbers them. On
the printer those filaments sit somewhere real: slot 2 of the first AMS, the third
slot of an MMU3, tool 4 of a tool changer. This says where, for the printer chosen,
and when it is one of My printers with spools listed, puts each filament where a
spool of its colour already is, so as little as possible has to be reloaded.

The spools of one of My printers are taken in the order they are listed: the first
is in slot 1, the second in slot 2, and so on along the units.

It also prices the changes themselves. On a printer with one nozzle every change
pushes the old colour out of the nozzle before the new one prints clean, and how
much depends on the two colours: a pale colour after a dark one takes far more than
the other way round. Each change is priced by its own pair of colours (`flush_mm3`).
"""
from __future__ import annotations

import numpy as np

from engine import filament_colours as FC
from engine import i18n

# Slots in one unit of a chain of filament units. Every unit sold for these printers
# holds four (Bambu AMS and AMS lite, Creality CFS, Anycubic ACE Pro, QIDI Box).
UNIT_SLOTS = 4

# What each maker calls its filament unit, so the plan reads like the printer's screen.
UNIT_NAMES = {
    "bambu lab": "AMS", "creality": "CFS", "anycubic": "ACE", "qidi": "QIDI Box",
    "elegoo": "CANVAS", "flashforge": "IFS", "prusa": "MMU3",
}

# How alike a loaded spool must be to a filament to print it (distance in OKLab).
# About 0.02 is the smallest difference most people can see side by side; up to SAME
# the spool is that colour, up to CLOSE it is a near shade worth considering.
SAME = 0.035
CLOSE = 0.12

MAX_SLOTS = 32


def layout(machine: dict | None) -> str:
    """'ams_chain', 'mmu', 'toolchanger' or 'single': how the machine's slots are named."""
    slots = (machine or {}).get("slots") or {}
    kind = slots.get("type") if isinstance(slots, dict) else None
    if kind == "hybrid":
        # Heads that each carry a filament (P3C, H3C) read as tools; two nozzles fed
        # from AMS units (H2D, X2D, H2C) read as the units the spools are in.
        tools = (machine or {}).get("tools")
        if isinstance(tools, dict) or (slots.get("kit") and slots.get("kit") == slots.get("tools")):
            return "toolchanger"
        return "ams_chain"
    if kind in ("ams_chain", "mmu", "toolchanger"):
        return kind
    return "single"


def _maker(machine: dict | None) -> str:
    """The real maker, also for one of My printers (whose `maker` is "My printers")."""
    m = machine or {}
    return str((m.get("based_on_maker") if m.get("mine") else m.get("maker")) or "").lower()


def _model(machine: dict | None) -> str:
    m = machine or {}
    name = str((m.get("based_on_name") if m.get("mine") else m.get("model")) or "").lower()
    return name.replace("bambu lab ", "")


def unit_name(machine: dict | None) -> str:
    """What the maker calls its filament unit ('AMS', 'CFS'...), or 'unit'."""
    return UNIT_NAMES.get(_maker(machine), "unit")


def slot_label(index: int, kind: str, unit: str = "unit") -> str:
    """The name of slot `index` (0-based) as the printer shows it, in the person's language.

    Shown in the window only; what the code matches on is the slot number beside it."""
    if kind == "toolchanger":
        return i18n.t("engine.slots.tool", n=index + 1)
    if kind == "mmu":
        return (i18n.t("engine.slots.unit_slot", unit=unit, n=index + 1) if unit != "unit"
                else i18n.t("engine.slots.slot", n=index + 1))
    if kind == "ams_chain":
        return i18n.t("engine.slots.chain", unit=unit, box=index // UNIT_SLOTS + 1, n=index % UNIT_SLOTS + 1)
    return i18n.t("engine.slots.holder") if index == 0 else i18n.t("engine.slots.spool", n=index + 1)


def _lab(hexes) -> np.ndarray:
    if not len(hexes):
        return np.zeros((0, 3))
    return FC.srgb_to_oklab(np.array([FC.hex_to_rgb(h) for h in hexes], dtype=np.float64))


def match_spools(filament_hex: list[str], spool_hex: list[str]) -> dict[int, tuple[int, float]]:
    """
    {filament index: (spool index, distance)} pairing each filament with the loaded
    spool nearest its colour, closest pairs first, each spool used once. Only pairs
    within CLOSE are made.
    """
    if not filament_hex or not spool_hex:
        return {}
    a, b = _lab(filament_hex), _lab(spool_hex)
    dist = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)
    order = np.argsort(dist, axis=None, kind="stable")
    taken_f, taken_s, out = set(), set(), {}
    for flat in order:
        f, s = divmod(int(flat), len(spool_hex))
        d = float(dist[f, s])
        if d > CLOSE:
            break
        if f in taken_f or s in taken_s:
            continue
        taken_f.add(f)
        taken_s.add(s)
        out[f] = (s, d)
    return out


def load_plan(palette: list[dict], start: list[int], holds: int, machine: dict | None = None,
              spools: list[dict] | None = None) -> dict:
    """
    Where each filament loaded at the start goes, and what to do at each slot.

    `palette` is the paint's filaments ({slot, hex, name}); `start` the filament
    numbers loaded when the print starts (all of them when they fit); `holds` how
    many the printer holds; `spools` what is loaded now, in slot order.

    Rows, one per slot used: {slot, label, filament, hex, name, action, spool}, where
    action is 'ready' (a spool of this colour is there), 'close' (a near shade is
    there), 'load' (the slot is empty) or 'replace' (another colour is there).
    `slicer` maps filament number to slot label, for the slicer's filament list.
    """
    holds = max(1, min(MAX_SLOTS, int(holds)))
    kind = layout(machine)
    if holds == 1:
        kind = "single"
    unit = unit_name(machine)
    by_number = {int(e["slot"]): e for e in palette}
    start = [int(n) for n in start if int(n) in by_number][:holds]
    loaded = []
    for s in list(spools or [])[:holds]:
        try:
            loaded.append(dict(s, hex=FC.rgb_to_hex(FC.hex_to_rgb(s["hex"]))))
        except (KeyError, TypeError, ValueError):
            loaded.append(None)                 # no usable colour: as good as empty
    known = [i for i, s in enumerate(loaded) if s]
    loaded_hex = [loaded[i]["hex"] for i in known]
    wanted_hex = [by_number[n]["hex"] for n in start]
    matched = {f: (known[s], d) for f, (s, d) in match_spools(wanted_hex, loaded_hex).items()}

    place: dict[int, int] = {}                      # slot index -> filament index in `start`
    for f, (s, _) in matched.items():
        place[s] = f
    free = [i for i in range(holds) if i not in place]
    # Empty slots first, then those holding a spool no filament wants.
    free.sort(key=lambda i: (i < len(loaded) and loaded[i] is not None, i))
    for f in range(len(start)):
        if f not in matched:
            place[free.pop(0)] = f

    rows, slicer = [], {}
    for index in sorted(place):
        f = place[index]
        number = start[f]
        entry = by_number[number]
        spool = loaded[index] if index < len(loaded) else None
        if f in matched:
            action = "ready" if matched[f][1] <= SAME else "close"
        else:
            action = "replace" if spool else "load"
        label = slot_label(index, kind, unit)
        rows.append({"slot": index + 1, "label": label, "filament": number, "hex": entry["hex"],
                     "name": entry.get("name") or entry["hex"], "action": action,
                     "spool": spool, "distance": round(matched[f][1], 3) if f in matched else None})
        slicer[number] = label
    counts = {a: sum(1 for r in rows if r["action"] == a) for a in ("ready", "close", "load", "replace")}
    return {"kind": kind, "unit": unit if kind in ("ams_chain", "mmu") else None, "holds": holds,
            "rows": rows, "slicer": slicer, "counts": counts, "spools_known": spools is not None,
            "units_needed": -(-len(rows) // UNIT_SLOTS) if kind == "ams_chain" else None}


# ------------------------------------------------------------------ purge per change
# What one change pushes through the nozzle, in mm³. Sources (checked 2026-12-10):
# * Bambu Studio flushes 107 mm³ at least on X1/P1 (92 on A1 and A1 mini: the
#   nozzle's own volume), up to 900 mm³, and far more for a pale colour after a dark
#   one than the reverse; 45 mm³ more is primed on the tower each change.
#   (bambulab/BambuStudio resources/profiles/BBL/machine, FlushVolCalc.cpp; the model
#   below is Meshwright's own, fitted to those ends, not Bambu's code.)
# * Bambu's wiki example: a four-colour cube, 153 changes, 83 g, about 0.54 g each
#   with the tower (wiki.bambulab.com, "reduce wasting during filament change").
# * PrusaSlicer's MMU3 profiles purge 80 mm³ a change, whatever the colours.
# * PrusaSlicer's XL profile purges 15 mm³ of PLA a change on its wipe tower; Prusa
#   quotes about 0.013 g a change for INDX. Tool changers barely purge.
NOZZLE_MM3 = 107.0
NOZZLE_MM3_SMALL = {"a1": 92.0, "a1 mini": 92.0}
FLUSH_MAX_MM3 = 900.0
PRIME_MM3 = 45.0
MMU3_MM3 = 80.0
TOOLCHANGER_MM3 = 15.0
PLA_DENSITY = 1.24                # g/cm³

# The colour part of a flush, over the nozzle's own volume: rising in lightness costs
# most (dark pigment lingers in a pale melt), falling little, a change of hue between.
_RISE, _FALL, _HUE, _HUE_FULL, _LEAST = 450.0, 80.0, 230.0, 0.25, 60.0
LISTED_PAIRS = 5


def flush_mm3(from_hex: str, to_hex: str, nozzle_mm3: float = NOZZLE_MM3) -> float:
    """mm³ flushed changing from one colour to the other on a single nozzle."""
    a, b = _lab([from_hex, to_hex])
    rise, fall = max(0.0, b[0] - a[0]), max(0.0, a[0] - b[0])
    hue = float(np.linalg.norm(b[1:] - a[1:]))
    lumi = _RISE * rise ** 0.7 + _FALL * fall
    colour = max(_LEAST, float(np.hypot(lumi, _HUE * min(1.0, hue / _HUE_FULL))))
    return float(min(FLUSH_MAX_MM3, nozzle_mm3 + colour))


def purge_kind(machine: dict | None) -> str:
    """'toolchanger', 'mmu3' (a fixed purge) or 'flush' (by colour pair)."""
    from engine import cost
    if cost.change_kind(machine) == "toolchanger":
        return "toolchanger"
    if _maker(machine) == "prusa" and layout(machine) == "mmu":
        return "mmu3"
    return "flush"


def purge(palette: list[dict], transitions, machine: dict | None = None, tower_layers: int = 0,
          layer_mm: float = 0.2, density: float = PLA_DENSITY, by_hand: int = 0) -> dict:
    """
    What the changes throw away: {"purge": {mm3, grams, each_g, kind, pairs, notes}}.
    `transitions` is [[from, to, count], ...] from filament_changes.plan.
    """
    hexes = {int(e["slot"]): e["hex"] for e in palette}
    kind = purge_kind(machine)
    slots = (machine or {}).get("slots") or {}
    used = {int(v) for t in transitions or [] for v in t[:2]}
    if kind == "flush" and isinstance(slots, dict) and slots.get("type") == "hybrid" \
            and int(slots.get("tools") or 0) >= max(2, len(used)):
        # Two nozzles (H2D, X2D) and no more filaments than nozzles: each nozzle keeps
        # its own filament, so a change is a nozzle switch, not a flush.
        kind = "toolchanger"
    nozzle = NOZZLE_MM3_SMALL.get(_model(machine), NOZZLE_MM3)
    total, changes, priced = 0.0, 0, []
    for a, b, n in transitions or []:
        a, b, n = int(a), int(b), int(n)
        if a not in hexes or b not in hexes or n <= 0:
            continue
        if kind == "toolchanger":
            each = TOOLCHANGER_MM3
        elif kind == "mmu3":
            each = MMU3_MM3
        else:
            each = flush_mm3(hexes[a], hexes[b], nozzle) + PRIME_MM3
        total += each * n
        changes += n
        priced.append({"from": a, "to": b, "count": n, "mm3": round(each, 1),
                       "grams": round(each * n / 1000.0 * density, 2)})
    priced.sort(key=lambda p: -p["grams"])
    grams = total / 1000.0 * density
    notes = []
    if kind == "flush" and changes:
        notes.append(i18n.t("engine.slots.priced_by_pair"))
        if by_hand < changes:
            notes.append(i18n.t("engine.slots.tower_walls"))
    return {"purge": {"kind": kind, "changes": changes, "material": "PLA" if density == PLA_DENSITY else None, "mm3": round(total, 1), "grams": round(grams, 1),
                      "each_g": round(grams / changes, 3) if changes else 0.0,
                      "pairs": priced[:LISTED_PAIRS], "tower_layers": int(tower_layers),
                      "tower_mm": round(int(tower_layers) * float(layer_mm), 1), "notes": notes}}
