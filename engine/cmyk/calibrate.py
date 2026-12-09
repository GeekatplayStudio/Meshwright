"""
Fitting the mixing model to a calibration card printed on the person's own printer
(PRD milestone M4).

The card (engine/cmyk/card.py) has one tile per recipe and a `-card.json` beside it
with what Meshwright predicted for each. The person measures the tiles (a
colorimeter, or a phone photo picked over) and types or pastes the colours. Then:

1. Each filament's own tile says what that filament really prints as. Those colours
   replace the tool colours as the inks every mix is made from (`printed_hex`); a
   filament whose tile was not measured keeps its entered colour.
2. The model's seven free parameters (FIT) are fitted by least squares so its
   predictions for the measured MIXED tiles come closest to what was measured, in
   DE2000, with a pull back toward the published values (REG) so that a few tiles
   cannot send the model anywhere.
3. The fit is judged the honest way: four times over, a quarter of the mixed tiles is
   left out, the model fitted to the rest, and the left-out tiles predicted (`check`).
   A model that only learned the tiles it was shown scores well on `after` and badly
   on `check`; only `check` decides whether the calibration is offered (`better`).

What is kept, and when it applies, is at the bottom: per printer in settings.json
under "cmyk_calibration", used only while the same filaments are loaded in the same
order.
"""
import json
import math
import os
import re
import time

import numpy as np

from engine import colour_math as CM
from engine import settings as SETTINGS
from engine.cmyk import model as MODEL

KEY = "cmyk_calibration"
# Fewer measured mixes than this and seven parameters are being fitted to almost
# nothing; the four-fold check would leave one tile out at a time.
MIN_MIXED = 6
# The check leaves out every FOLDS-th mixed tile in turn (deterministic: by the
# tile's place on the card), so the same measurements always give the same answer.
FOLDS = 4
# The parameters a card can tell apart. The knee of the lightness correction and the
# centre and width of the cyan hue band stay at PRUSA_V7: a card of 20 to 45 tiles
# holds too few colours near the knee or the band's edges to place them.
FIT = ("yn_n", "l_slope", "l_intercept", "c_slope", "c_intercept", "hue_peak", "peak_strength")
# A typical size of change for each parameter: the pull toward PRUSA_V7 counts a move
# of one of these as one DE2000 on one tile, and the optimiser steps in these units.
# Meshwright's own figures, not fitted or published: a modest step for each, a small
# fraction of its FIT_BOUNDS range.
FIT_SCALE = {"yn_n": 0.5, "l_slope": 0.03, "l_intercept": 2.0, "c_slope": 0.1, "c_intercept": 5.0,
             "hue_peak": 5.0, "peak_strength": 0.3}
# How hard the fit is pulled back toward PRUSA_V7 (see FIT_SCALE). 1 keeps a full card
# almost free (forty tiles outweigh it) while a handful of tiles moves the model only
# as far as they agree with one another.
REG = 1.0
# The most model runs one fit may take (each also costs seven more for the slope):
# a synthetic 45-tile card settles in 20 to 90, so the cap is met only by one that will not.
MAX_NFEV = 150
# A tile still this far off after the fit (DE2000) is worth a second look: usually a
# colour typed against the wrong tile, or measured on the top layer.
LEFTOVER_DE = 10.0
# A card file is a few kilobytes; anything far larger is not one.
MAX_CARD_BYTES = 5_000_000
POSITION = re.compile(r"^[A-Z]{1,3}[0-9]{1,3}$")
_HEX6 = re.compile(r"^#?[0-9A-Fa-f]{6}$")
_HEX3 = re.compile(r"^#[0-9A-Fa-f]{3}$")
READABLE = {"yn_n": "how the layers blend (Yule-Nielsen n)", "l_slope": "darkening by lightness gap",
            "l_intercept": "darkening of every mix", "c_slope": "colour loss by lightness",
            "c_intercept": "colour loss of every mix", "hue_peak": "the hue turn of cyan mixes",
            "peak_strength": "how strongly an even mix is corrected"}

NOT_A_CARD = ("This is not a Meshwright calibration card file. Choose the -card.json saved beside the "
              "card's 3MF.")


class CalibrationError(ValueError):
    """The card or the measurements cannot be used; the message says what to do."""


def _damaged(what: str):
    raise CalibrationError(f"This card file is damaged ({what}). Make the card again with Make calibration "
                           "card, print it and measure it, or choose another -card.json.")


# ---------------------------------------------------------------- reading the card
def _number(value, low, high):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and low <= value <= high else None


def _hex(value):
    try:
        return CM.rgb_to_hex(CM.hex_to_rgb(value))
    except (TypeError, ValueError):
        return None


def read_card(path) -> dict:
    """
    The `-card.json` written beside a calibration card (card.write_side_files),
    checked: {path, inks: [{tool?, hex, name, code, printed_hex?}], tiles: [{pos,
    parts, label, predicted_hex, predicted_lab}], layer_mm, first_layer_mm, rows, cols,
    printer_id, printer, calibrated, params}. Refused in words when it is not a card.
    """
    from engine.cmyk import plan as MIX

    path = str(path or "").strip()
    if not path or not os.path.isfile(path):
        raise CalibrationError(f"Meshwright could not find {os.path.basename(path) or 'the card file'}. Choose the "
                               "-card.json saved beside the card's 3MF, then try again.")
    try:
        if os.path.getsize(path) > MAX_CARD_BYTES:
            raise CalibrationError(NOT_A_CARD)
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except CalibrationError:
        raise
    except (ValueError, UnicodeDecodeError):
        raise CalibrationError(NOT_A_CARD)
    except OSError:
        raise CalibrationError(f"Meshwright could not open {os.path.basename(path)}. Close it if another program "
                               "has it open, then try again.")
    if not isinstance(data, dict) or data.get("written_by") != "Meshwright":
        raise CalibrationError(NOT_A_CARD)

    inks = data.get("inks")
    if not isinstance(inks, list) or not MIX.MIN_INKS <= len(inks) <= MIX.MAX_INKS:
        _damaged("its list of filaments is missing")
    clean_inks = []
    for number, ink in enumerate(inks, start=1):
        if not isinstance(ink, dict) or _hex(ink.get("hex")) is None:
            _damaged(f"filament {number} has no colour")
        entry = {"hex": _hex(ink["hex"]), "name": str(ink.get("name") or f"Filament {number}")[:40],
                 "code": str(ink.get("code") or "")[:3] or f"F{number}"}
        tool = ink.get("tool")
        if isinstance(tool, int) and not isinstance(tool, bool) and 1 <= tool <= 64:
            entry["tool"] = tool
        if _hex(ink.get("printed_hex")) is not None:
            entry["printed_hex"] = _hex(ink["printed_hex"])
        clean_inks.append(entry)

    tiles = data.get("tiles")
    if not isinstance(tiles, list) or not tiles or len(tiles) > 1000:
        _damaged("its list of tiles is missing")
    clean_tiles, seen = [], set()
    for number, tile in enumerate(tiles, start=1):
        if not isinstance(tile, dict):
            _damaged(f"tile {number} is not readable")
        pos = str(tile.get("pos") or "").strip().upper()
        if not POSITION.match(pos) or pos in seen:
            _damaged(f"tile {number} has no position of its own")
        seen.add(pos)
        parts = tile.get("parts")
        if not isinstance(parts, list) or not 1 <= len(parts) <= 3:
            _damaged(f"tile {pos} has no recipe")
        clean_parts = []
        for part in parts:
            if not isinstance(part, (list, tuple)) or len(part) != 2:
                _damaged(f"tile {pos} has no recipe")
            ink, layers = part
            if isinstance(ink, bool) or not isinstance(ink, int) or not 0 <= ink < len(clean_inks):
                _damaged(f"tile {pos} names a filament the card does not have")
            layers = _number(layers, 1e-6, 100)
            if layers is None:
                _damaged(f"tile {pos} has a recipe with no layers")
            clean_parts.append([ink, int(layers) if float(layers).is_integer() else layers])
        if len({ink for ink, _ in clean_parts}) != len(clean_parts):
            _damaged(f"tile {pos} names a filament twice")
        predicted = _hex(tile.get("predicted_hex"))
        if predicted is None:
            _damaged(f"tile {pos} has no predicted colour")
        lab = tile.get("predicted_lab")
        if (isinstance(lab, (list, tuple)) and len(lab) == 3
                and all(_number(v, -500, 500) is not None for v in lab)):
            lab = [float(v) for v in lab]
        else:
            lab = [round(float(v), 2) for v in CM.hex_to_lab(predicted)]
        label = str(tile.get("label") or "").strip()[:40] or " : ".join(
            f"{clean_inks[i]['code']}{layers:g}" for i, layers in clean_parts)
        clean_tiles.append({"pos": pos, "parts": clean_parts, "label": label, "predicted_hex": predicted,
                            "predicted_lab": lab})

    params = None
    if data.get("calibrated") and isinstance(data.get("params"), dict):
        try:
            params = MODEL.Params.from_dict(data["params"])
        except ValueError:
            _damaged("the calibration it was made with is not readable")

    def whole(value):
        return int(value) if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 1000 else None

    printer_id = data.get("printer_id")
    printer = data.get("printer")
    return {"path": os.path.abspath(path), "inks": clean_inks, "tiles": clean_tiles,
            "layer_mm": _number(data.get("layer_mm"), 0.001, 5), "first_layer_mm": _number(data.get("first_layer_mm"),
                                                                                         0.001, 5),
            "rows": whole(data.get("rows")), "cols": whole(data.get("cols")),
            "printer_id": str(printer_id)[:120] if isinstance(printer_id, str) else None,
            "printer": str(printer)[:120] if isinstance(printer, str) else None,
            "calibrated": bool(data.get("calibrated")) and params is not None,
            "params": params.to_dict() if params is not None else None}


# ---------------------------------------------------------------- reading the measurements
def _shown(line: str) -> str:
    """A line as quoted back in a message: short, and only plain printable characters."""
    text = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in line.strip())
    return text if len(text) <= 40 else text[:37] + "..."


def _colour(tokens) -> np.ndarray | None:
    """The CIELAB colour written in `tokens` (after the position), or None."""
    if len(tokens) == 1:
        token = tokens[0]
        if _HEX6.match(token) or _HEX3.match(token):
            return CM.hex_to_lab(token)
        return None
    if len(tokens) == 4 and tokens[0].lower() in ("lab", "cielab", "l*a*b*"):
        try:
            light, a, b = (float(t) for t in tokens[1:])
        except ValueError:
            return None
        # CIE L* runs 0 to 100; a* and b* of anything printed stay well within 150.
        if not (all(map(math.isfinite, (light, a, b))) and 0 <= light <= 100 and abs(a) <= 150 and abs(b) <= 150):
            return None
        return np.array([light, a, b])
    if len(tokens) == 4 and tokens[0].lower() in ("rgb", "srgb"):
        try:
            rgb = np.array([float(t) for t in tokens[1:]])
        except ValueError:
            return None
        if not (np.isfinite(rgb).all() and (rgb >= 0).all() and (rgb <= 255).all()):
            return None
        return CM.rgb_to_lab(rgb)
    return None


def parse_measured(value, positions, lab: bool = False) -> dict:
    """
    The measured colour of each tile: {pos: hex} (with `lab`, {pos: [L*, a*, b*]},
    which keeps a measured CIELAB colour exactly instead of rounding it to a screen
    colour).

    `value` is a dict {pos: colour} (blank colours skipped) or text, one tile a line:
    `A1 #aabbcc`, `A1,#aabbcc`, `A1;aabbcc`, `A1 lab 52.1 -30.2 10.0` (CIE L*a*b*,
    D65) or `A1 rgb 12 200 34`. Blank lines, lines starting with "# " and a first
    header line are skipped. Anything else that cannot be read is refused, naming
    the line.
    """
    positions = {str(p).strip().upper() for p in positions}
    found, line_of = {}, {}

    def keep(pos, colour, where, shown):
        if colour is None:
            raise CalibrationError(f"{where} ({shown}) is not a colour. Write it as #RRGGBB, then try again.")
        if pos not in positions:
            raise CalibrationError(f"{where} ({shown}) names tile {pos[:8]}, which is not on this card. Check the "
                                   "position against the card's legend, then try again.")
        if pos in found:
            raise CalibrationError(f"{where} ({shown}) gives tile {pos} a second time ({line_of[pos]} gave it "
                                   "first). Keep one of them, then try again.")
        found[pos] = colour
        line_of[pos] = where[0].lower() + where[1:]

    if value is None:
        return {}
    if isinstance(value, dict):
        for key, colour in value.items():
            if colour is None or (isinstance(colour, str) and not colour.strip()):
                continue
            pos = str(key).strip().upper()
            text = str(colour).strip()
            keep(pos, _colour([t for t in re.split(r"[\s,;:=]+", text) if t]), f"The colour for {pos[:8]}",
                 _shown(text))
    elif isinstance(value, str):
        lines = value.splitlines()
        if len(lines) > 5000:
            raise CalibrationError("That is far more lines than a card has tiles. Paste only the measured "
                                   "colours, one tile a line, then try again.")
        header_allowed = True
        for number, line in enumerate(lines, start=1):
            text = line.strip()
            if not text or text == "#" or text.startswith("# "):
                continue
            tokens = [t for t in re.split(r"[\s,;:=]+", text) if t]
            first = tokens[0].upper()
            where = f"Line {number}"
            if not POSITION.match(first):
                # One header line ("Position, Measured") may come first; it holds no
                # tile position and no colour.
                if header_allowed and not any(_HEX6.match(t) for t in tokens):
                    header_allowed = False
                    continue
                raise CalibrationError(f"{where} ({_shown(text)}) does not start with a tile position such as A1. "
                                       "Write each tile as A1 #RRGGBB, one a line, then try again.")
            header_allowed = False
            keep(first, _colour(tokens[1:]), where, _shown(text))
    else:
        raise CalibrationError("The measured colours were not understood. Give them as a list of tiles, one a "
                               "line, such as A1 #RRGGBB, then try again.")
    if lab:
        return {pos: [float(v) for v in colour] for pos, colour in found.items()}
    return {pos: CM.lab_to_hex(colour) for pos, colour in found.items()}


def _measured_lab(measured) -> dict:
    """{pos: Lab array} from {pos: hex or [L, a, b]}."""
    out = {}
    for pos, colour in (measured or {}).items():
        pos = str(pos).strip().upper()
        try:
            if isinstance(colour, str):
                lab = CM.hex_to_lab(colour)
            else:
                lab = np.asarray(colour, dtype=np.float64).reshape(3)
        except (TypeError, ValueError):
            lab = np.full(3, np.nan)
        if not np.isfinite(lab).all():
            raise CalibrationError(f"The colour for {pos[:8]} is not a colour. Write it as #RRGGBB, then try again.")
        out[pos] = lab
    return out


# ---------------------------------------------------------------- the fit
def _shares(parts_list, count: int) -> np.ndarray:
    shares = np.zeros((len(parts_list), count), dtype=np.float64)
    for row, parts in enumerate(parts_list):
        for ink, layers in parts:
            shares[row, int(ink)] += float(layers)
    return shares


def _vector(params: MODEL.Params) -> np.ndarray:
    return np.array([getattr(params, name) for name in FIT], dtype=np.float64)


def fit_params(printed, parts_list, measured_lab, base: MODEL.Params = MODEL.PRUSA_V7) -> tuple:
    """
    The model fitted to measured mixes: (Params, {"edge": [parameters that ended at
    the edge of FIT_BOUNDS], "settled": False when the evaluation cap stopped it}).

    `printed` is the hex each ink prints as; `parts_list` one recipe per measured mix
    as [(ink index, layers), ...]; `measured_lab` (M, 3) what each measured. Least
    squares on the DE2000 of each mix, plus REG * (p - base) / FIT_SCALE per
    parameter. Deterministic: the same input gives the same answer.
    """
    from scipy.optimize import least_squares

    rgb = np.array([CM.hex_to_rgb(h) for h in printed])
    shares = _shares(parts_list, len(rgb))
    target = np.asarray(measured_lab, dtype=np.float64).reshape(-1, 3)
    start = _vector(base)
    low = np.array([MODEL.FIT_BOUNDS[name][0] for name in FIT])
    high = np.array([MODEL.FIT_BOUNDS[name][1] for name in FIT])
    scale = np.array([FIT_SCALE[name] for name in FIT])
    # A base outside the bounds (a hand-made Params) starts from just inside them.
    start = np.clip(start, low + 1e-9 * (high - low), high - 1e-9 * (high - low))

    def residuals(x):
        params = base.with_(**dict(zip(FIT, (float(v) for v in x))))
        lab = MODEL.mix_many(rgb, shares, params, exact=True)
        return np.concatenate([CM.delta_e2000(lab, target), REG * (x - start) / scale])

    # Tolerances of 1e-5: a hundredth of a DE is far below anything measured, and the
    # default 1e-8 spends four times as long polishing digits nobody sees. The cap on
    # evaluations keeps a card that will not settle inside the time the panel waits.
    found = least_squares(residuals, start, bounds=(low, high), x_scale=scale, method="trf", max_nfev=MAX_NFEV,
                          ftol=1e-5, xtol=1e-5, gtol=1e-5)
    x = found.x
    params = base.with_(**dict(zip(FIT, (float(v) for v in x))))
    edge = [name for name, v, lo, hi in zip(FIT, x, low, high) if min(v - lo, hi - v) <= 1e-3 * (hi - lo)]
    return params, {"edge": edge, "settled": bool(found.status != 0)}


def _summary(values) -> dict:
    values = np.asarray(values, dtype=np.float64)
    if not len(values):
        return {"median": None, "worst": None, "count": 0}
    return {"median": round(float(np.median(values)), 2), "worst": round(float(values.max()), 2),
            "count": len(values)}


def _ink_name(ink: dict) -> str:
    return (f"T{ink['tool']} {ink['name']}" if ink.get("tool") else ink["name"])


def fit(card: dict, measured, base: MODEL.Params = MODEL.PRUSA_V7) -> dict:
    """
    Fit the mixing model to a card's measured tiles. `card` is read_card's answer,
    `measured` {pos: hex or [L*, a*, b*]} (parse_measured). Returns {before, after,
    check, before_mixed, better, per_tile, inks, printed, params, notes, edge, tiles,
    mixed}; see the module's docstring for what each figure means.
    """
    inks = card["inks"]
    measured = _measured_lab(measured)
    on_card = {t["pos"] for t in card["tiles"]}
    unknown = sorted(set(measured) - on_card)
    if unknown:
        raise CalibrationError(f"Tile {unknown[0]} is not on this card. Check the positions against the card's "
                               "legend, then try again.")
    tiles = [t for t in card["tiles"] if t["pos"] in measured]
    pure = [t for t in tiles if len(t["parts"]) == 1]
    mixed = [t for t in tiles if len(t["parts"]) > 1]
    if len(mixed) < MIN_MIXED:
        raise CalibrationError(f"Measure at least {MIN_MIXED} of the mixed tiles (the ones with two or three "
                               f"filaments); {len(mixed)} {'is' if len(mixed) == 1 else 'are'} filled in.")

    notes = []
    # An ink not measured this time prints as last measured (a card made while a
    # calibration applied records it), else as its tool colour.
    printed = [ink.get("printed_hex") or ink["hex"] for ink in inks]
    own_tile = {t["parts"][0][0]: t for t in card["tiles"] if len(t["parts"]) == 1}
    for tile in pure:
        printed[tile["parts"][0][0]] = CM.lab_to_hex(measured[tile["pos"]])
    for index, ink in enumerate(inks):
        tile = own_tile.get(index)
        used = "its colour from your earlier calibration" if ink.get("printed_hex") else "its colour as entered"
        if tile is None:
            # Two filaments that look alike share one tile: the palette keeps only the first.
            notes.append(f"{_ink_name(ink)} has no tile of its own on this card (it looks like another of the "
                         f"filaments), so {used} is used.")
        elif tile["pos"] not in measured:
            notes.append(f"{_ink_name(ink)}'s own tile ({tile['pos']}) was not measured, so {used} is used. "
                         "Measure it too for a closer fit.")

    def predict(params, which):
        rgb = np.array([CM.hex_to_rgb(h) for h in printed])
        # What the app will show from now on: the published rounding, not the fit's exact path.
        return MODEL.mix_many(rgb, _shares([t["parts"] for t in which], len(rgb)), params, exact=False)

    target_mixed = np.array([measured[t["pos"]] for t in mixed])
    params, info = fit_params(printed, [t["parts"] for t in mixed], target_mixed, base)
    edge = info["edge"]

    # The honest figure: each mixed tile predicted by a model fitted without it.
    left_out = np.zeros(len(mixed))
    order = np.arange(len(mixed))
    for fold in range(FOLDS):
        out = order % FOLDS == fold
        if not out.any():
            continue
        fold_params, _ = fit_params(printed, [t["parts"] for t, o in zip(mixed, out) if not o],
                                    target_mixed[~out], base)
        left_out[out] = CM.delta_e2000(predict(fold_params, [t for t, o in zip(mixed, out) if o]),
                                       target_mixed[out])

    fitted_lab = predict(params, tiles)
    target = np.array([measured[t["pos"]] for t in tiles])
    before_lab = np.array([t["predicted_lab"] for t in tiles], dtype=np.float64)
    de_before = CM.delta_e2000(before_lab, target)
    de_after = CM.delta_e2000(fitted_lab, target)
    is_mixed = np.array([len(t["parts"]) > 1 for t in tiles])

    before, after = _summary(de_before), _summary(de_after)
    before_mixed, check = _summary(de_before[is_mixed]), _summary(left_out)
    better = check["median"] < before_mixed["median"]
    if not better:
        notes.append(f"On tiles it was not fitted to, the fitted model is no closer than the card's own predictions "
                     f"(colour difference {check['median']:g} against {before_mixed['median']:g}), so it would not "
                     "improve them. "
                     "Check that each colour was typed against the right tile and measured on a side wall, then "
                     "fit again.")
    for name in edge:
        notes.append(f"The fit reached the limit Meshwright allows for {READABLE[name]}, so this printer mixes unlike "
                     "the published model in a way the fit cannot fully follow. Check the measurements before using "
                     "it.")
    if not info["settled"]:
        notes.append("The fit stopped at its time limit before it had fully settled, so it may be a little short of "
                     "its best. The figures above are for the model as it stopped.")
    far = [(float(d), t) for d, t in zip(de_after, tiles) if d > LEFTOVER_DE]
    for d, tile in sorted(far, key=lambda x: -x[0])[:3]:
        notes.append(f"Tile {tile['pos']} ({tile['label']}) still prints a visibly different shade from the fit "
                     f"(colour difference {d:.1f}). Check that it was typed against the right tile and measured on a "
                     "side wall, not the top.")

    per_tile = [{"pos": t["pos"], "label": t["label"], "predicted_hex": t["predicted_hex"],
                 "measured_hex": CM.lab_to_hex(measured[t["pos"]]), "fitted_hex": CM.lab_to_hex(lab),
                 "de_before": round(float(b), 2), "de_after": round(float(a), 2)}
                for t, lab, b, a in zip(tiles, fitted_lab, de_before, de_after)]
    return {"before": before, "after": after, "check": check, "before_mixed": before_mixed, "better": bool(better),
            "per_tile": per_tile,
            "inks": [{"code": ink["code"], "name": ink["name"], "hex": ink["hex"], "printed_hex": p,
                      **({"tool": ink["tool"]} if ink.get("tool") else {})} for ink, p in zip(inks, printed)],
            "printed": printed, "params": params.to_dict(), "notes": notes, "edge": edge,
            "tiles": len(tiles), "mixed": len(mixed)}


# ---------------------------------------------------------------- what is kept, and when it applies
def _saved() -> dict:
    found = SETTINGS.get(KEY) or {}
    return found if isinstance(found, dict) else {}


def entry(key: str):
    return _saved().get(str(key or ""))


def keep(key: str, card: dict, result: dict) -> dict:
    """Keep a fit for a printer (key: its id, "" for none); returns the entry kept."""
    kept = {"inks": [{k: ink[k] for k in ("hex", "printed_hex", "code", "name", "tool") if k in ink}
                     for ink in result["inks"]],
            "params": result["params"], "layer_mm": card.get("layer_mm"), "first_layer_mm": card.get("first_layer_mm"),
            "card": card.get("path"), "fitted": time.strftime("%Y-%m-%d"),
            "before_median": result["before"]["median"], "after_median": result["after"]["median"],
            "check_median": result["check"]["median"], "tiles": result["tiles"]}
    saved = dict(_saved())
    saved[str(key or "")] = kept
    SETTINGS.put(KEY, saved)
    return kept


def forget(key: str) -> None:
    saved = dict(_saved())
    saved.pop(str(key or ""), None)
    SETTINGS.put(KEY, saved or None)


def _same_inks(kept_inks, ink_hexes) -> bool:
    try:
        return [_hex(i.get("hex")) for i in kept_inks] == [_hex(h) for h in ink_hexes]
    except AttributeError:
        return False


def _named(kept_inks) -> str:
    names = []
    for number, ink in enumerate(kept_inks, start=1):
        name = str(ink.get("name") or ink.get("hex") or f"filament {number}")[:40]
        names.append(f"T{ink['tool']} {name}" if isinstance(ink.get("tool"), int) else name)
    return ", ".join(names)


def applying(key: str, ink_hexes) -> tuple:
    """
    (model.Fitted or None, status) for mixing `ink_hexes` (entered colours, in tool
    order) on the printer `key`. The calibration applies only to the same filaments
    in the same order it was measured with.

    Status: {kept, applies, why, fitted, before_median, after_median, check_median,
    tiles, layer_mm}; the numbers are None when nothing is kept.
    """
    found = entry(key)
    status = {"kept": False, "applies": False, "why": "", "fitted": None, "before_median": None,
              "after_median": None, "check_median": None, "tiles": None, "layer_mm": None}
    if not isinstance(found, dict):
        status["why"] = ("Predictions use the published mixing model: no calibration is kept for this printer.")
        return None, status
    status.update(kept=True, fitted=found.get("fitted") if isinstance(found.get("fitted"), str) else None)
    for name in ("before_median", "after_median", "check_median", "layer_mm"):
        status[name] = _number(found.get(name), 0, 1000)
    status["tiles"] = int(found["tiles"]) if isinstance(found.get("tiles"), int) else None
    kept_inks = found.get("inks") if isinstance(found.get("inks"), list) else []
    try:
        params = MODEL.Params.from_dict(found.get("params"))
        printed = tuple(_hex(i.get("printed_hex") or i.get("hex")) for i in kept_inks)
        if not kept_inks or None in printed or not all(isinstance(i, dict) for i in kept_inks):
            raise ValueError
    except (ValueError, AttributeError, TypeError):
        status["why"] = ("Your calibration could not be read back (the settings file may have been changed). "
                         "Calibrate again from your printed card.")
        return None, status
    if not _same_inks(kept_inks, ink_hexes):
        status["why"] = (f"Your calibration is for other filaments ({_named(kept_inks)}). Load those again, or make "
                         "and measure a new card.")
        return None, status
    status["applies"] = True
    return MODEL.Fitted(params=params, printed=printed), status
