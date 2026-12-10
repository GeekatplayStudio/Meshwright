"""
My printers: the machines this person owns, as they really are on the bench.

The catalogue says what a model of printer is; this says what *this* one is: a name
its owner calls it by, the nozzle fitted today, the spools loaded (colour, material,
price) and how far its real print times run from the estimate. Kept in settings.json
(engine/settings.py), so the window and the MCP server (another process) see the same
list. Every field is checked here, so a hand-edited settings file cannot put a 40 mm
nozzle into a print check.
"""
from __future__ import annotations

import math
import re
import threading
import uuid

from engine import printers, settings

KEY = "my_printers"
MAX_PRINTERS = 24
MAX_SPOOLS = 32
NAME_MAX = 40
MATERIAL_MAX = 24
NOZZLE_MM = (0.1, 2.0)
LAYER_MM = (0.01, 1.0)
PRICE_MAX = 100000.0
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f<>]")
# One change at a time: read, change, write back without losing another's save.
_lock = threading.Lock()


class MyPrinterError(ValueError):
    """A printer entry that cannot be kept; the message says what to change."""


def _number(value, what: str, low: float, high: float, default=None, unit: str = ""):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise MyPrinterError(f"{what} must be a number.")
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise MyPrinterError(f"{what} must be a number.")
    if not math.isfinite(x) or not (low <= x <= high):
        raise MyPrinterError(f"{what} must be from {low:g} to {high:g}{unit}.")
    return round(x, 4)


def _text(value, limit: int) -> str:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ""
    return " ".join(_CONTROL.sub(" ", str(value)).split())[:limit]


def _spool(raw) -> dict:
    if not isinstance(raw, dict):
        raise MyPrinterError("Each spool needs a colour.")
    found = _HEX.match(str(raw.get("hex") or "").strip())
    if not found:
        raise MyPrinterError("A spool's colour must be a hex colour such as #FF8800.")
    material = _text(raw.get("material"), MATERIAL_MAX)
    price = _number(raw.get("price"), "A spool's price", 0.0, PRICE_MAX, None)
    out = {"hex": "#" + found.group(1).upper()}
    if material:
        out["material"] = material
    if price is not None:
        out["price"] = price
    return out


def clean(raw: dict, base: dict | None = None) -> dict:
    """One entry as it is kept, every field checked. Raises MyPrinterError in words.
    `base`: printers._base() already built, when checking several."""
    if not isinstance(raw, dict):
        raise MyPrinterError("Choose a printer from the list, or give your own printer's name and sizes.")
    printer_id = _text(raw.get("printer_id"), 120).lower()
    machine = printers.find_base(printer_id, base) if printer_id else None
    if printer_id and machine is None:
        raise MyPrinterError("That printer is not in the list. Choose one from the printer list (Print check), "
                             "or leave it empty and type its nozzle and build size yourself.")
    nickname = _text(raw.get("nickname"), NAME_MAX)
    if not nickname:
        nickname = printers.display_name(machine) if machine else "My printer"
    tech = (machine or {}).get("technology") or str(raw.get("technology") or "fdm").lower()
    if tech not in ("fdm", "resin"):
        raise MyPrinterError("A printer is either 'fdm' (filament) or 'resin'.")
    spools = raw.get("spools") or []
    if not isinstance(spools, list):
        raise MyPrinterError("Spools must be a list of colours.")
    if len(spools) > MAX_SPOOLS:
        raise MyPrinterError(f"Up to {MAX_SPOOLS} spools per printer.")
    out = {
        "id": re.sub(r"[^a-z0-9_-]", "", str(raw.get("id") or "").strip().lower())[:16] or uuid.uuid4().hex[:8],
        "printer_id": printer_id,
        "nickname": nickname,
        "technology": tech,
        "nozzle_mm": _number(raw.get("nozzle_mm"), "The nozzle", *NOZZLE_MM, None, " mm") if tech == "fdm" else None,
        "layer_mm": _number(raw.get("layer_mm"), "The layer height", *LAYER_MM, None, " mm"),
        "price_per_kg": _number(raw.get("price_per_kg"), "The price per kilogram", 0.0, PRICE_MAX, None),
        "price_per_litre": _number(raw.get("price_per_litre"), "The price per litre", 0.0, PRICE_MAX, None),
        "spools": [_spool(s) for s in spools] if tech == "fdm" else [],
    }
    if not printer_id:
        build = raw.get("build_mm")
        if not (isinstance(build, (list, tuple)) and len(build) == 3):
            raise MyPrinterError("For a printer not in the list, give its build size: width, depth and height in mm.")
        out["build_mm"] = [_number(v, "Each build size", 1.0, 5000.0, None, " mm") for v in build]
        if None in out["build_mm"]:
            raise MyPrinterError("Give all three build sizes: width, depth and height in mm.")
        if tech == "resin":
            out["pixel_um"] = _number(raw.get("pixel_um"), "The pixel size", 5.0, 500.0, None, " µm")
            if out["pixel_um"] is None:
                raise MyPrinterError("For a resin printer not in the list, give its pixel size in µm.")
        elif out["nozzle_mm"] is None:
            out["nozzle_mm"] = 0.4
    return {k: v for k, v in out.items() if v is not None or k in ("printer_id",)}


def stored(base: dict | None = None) -> list[dict]:
    """The printers kept, each checked (one bad hand edit costs that entry, not the list)."""
    kept = settings.get(KEY) or []
    base = printers._base() if base is None else base
    out, ids = [], set()
    for raw in kept[:MAX_PRINTERS * 2] if isinstance(kept, list) else []:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue                    # an entry without its id is not one this kept
        if isinstance(raw.get("spools"), list) and len(raw["spools"]) > MAX_SPOOLS:
            raw = dict(raw, spools=raw["spools"][:MAX_SPOOLS])     # a long hand edit keeps the first
        try:
            entry = clean(raw, base)
        except MyPrinterError:
            continue
        if entry["id"] not in ids:
            ids.add(entry["id"])
            out.append(entry)
    return out[:MAX_PRINTERS]


def listing() -> list[dict]:
    """Every printer kept, as kept, with `machine_id` (use it as printer_id anywhere a printer
    is asked for), the catalogue machine it is and the sizes it prints with."""
    out = []
    machines = printers._base()
    for entry in stored(machines):
        base = machines.get(entry["printer_id"]) if entry["printer_id"] else None
        machine = printers.own_machine(entry, base)
        shown = dict(entry)
        shown.update(machine_id=machine["id"], machine=printers.display_name(base) if base else "Your own",
                     build_mm=machine.get("build_mm"), slots=machine.get("slots"),
                     nozzle_mm=machine.get("nozzle_mm") if entry["technology"] == "fdm" else None,
                     pixel_um=machine.get("pixel_um") if entry["technology"] == "resin" else None)
        out.append({k: v for k, v in shown.items() if v is not None or k == "printer_id"})
    return out


def save(raw: dict, merge: bool = False) -> dict:
    """Add a printer, or change the one with this id. `merge`: fields not given (None or
    empty) keep what was kept (an assistant changing only the nickname). Returns
    {printer, printers}."""
    if not isinstance(raw, dict):
        raise MyPrinterError("Choose a printer from the list, or give your own printer's name and sizes.")
    with _lock:
        base = printers._base()
        kept = stored(base)
        wanted = re.sub(r"[^a-z0-9_-]", "", str(raw.get("id") or "").strip().lower())
        at = next((i for i, e in enumerate(kept) if e["id"] == wanted), None) if wanted else None
        if merge and at is not None:
            raw = {**kept[at], **{k: v for k, v in raw.items() if v not in (None, "", [])}}
        entry = clean(raw, base)
        names = {e["nickname"].lower() for i, e in enumerate(kept) if i != at}
        if entry["nickname"].lower() in names:
            # Two of the same printer: "Creality K1 (2)", so each can be told apart.
            stem, n = entry["nickname"][:NAME_MAX - 5], 2
            while f"{stem} ({n})".lower() in names:
                n += 1
            entry["nickname"] = f"{stem} ({n})"
        if at is None:
            if len(kept) >= MAX_PRINTERS:
                raise MyPrinterError(f"Up to {MAX_PRINTERS} printers. Remove one you no longer have first.")
            kept.append(entry)
        else:
            kept[at] = entry
        settings.put(KEY, kept)
    return {"printer": entry, "printers": listing()}


def remove(printer_ref: str) -> dict:
    """Forget one printer, by its id (or my|id) or nickname. Returns {removed, printers}."""
    ref = str(printer_ref or "").strip().lower()
    ref = ref[len(printers.MINE_PREFIX):] if ref.startswith(printers.MINE_PREFIX) else ref
    with _lock:
        kept = stored()
        left = [e for e in kept if e["id"] != ref and e["nickname"].lower() != ref]
        if len(left) == len(kept):
            raise MyPrinterError("There is no printer by that name in My printers.")
        settings.put(KEY, left)
    return {"removed": len(kept) - len(left), "printers": listing()}


def get(printer_ref: str) -> dict | None:
    """One of my printers by id or nickname, or None."""
    ref = str(printer_ref or "").strip().lower()
    return next((e for e in listing() if ref in (e["id"], e["machine_id"], e["nickname"].lower())), None)
