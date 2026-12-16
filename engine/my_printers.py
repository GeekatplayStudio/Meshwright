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
# The clearance a person settled on for each kind of joint, per printer, as {printer: {kind: {"mm":
# mm, "technology": "fdm" or "resin"}}}: a printer of one's own can be changed from filament to resin,
# and a gap tried in one says nothing about the other. Saved by an older version: just the mm.
# A key of its own, not a field of each printer: a printer from the bundled list has no entry in
# My printers to carry one. A settings file from before this has none, and reads as none.
CLEARANCE_KEY = "joint_clearances"
JOINT_KINDS = ("tab", "pin", "dowel", "snap", "ball", "posable_hold", "posable_free")
CLEARANCE_MM = (0.0, 1.0)
# A posable ball with more would leave its socket (joint_ball.CLEARANCE_MAX_MM), so one kept would stop every cut.
POSABLE_MOST_MM = 0.6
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
            if kept[at]["technology"] != entry["technology"]:
                # Numbers from before the technology was kept with them were tried on the printer as it was.
                remembered = _clearances()
                row = remembered.get(printers.MINE_PREFIX + entry["id"], {})
                if any(e["technology"] is None for e in row.values()):
                    for e in row.values():
                        e["technology"] = e["technology"] or kept[at]["technology"]
                    _keep_clearances(remembered)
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
        gone = {printers.MINE_PREFIX + e["id"] for e in kept} - {printers.MINE_PREFIX + e["id"] for e in left}
        remembered = _clearances()
        if gone & set(remembered):
            _keep_clearances({k: v for k, v in remembered.items() if k not in gone})
    return {"removed": len(kept) - len(left), "printers": listing()}


def get(printer_ref: str) -> dict | None:
    """One of my printers by id or nickname, or None."""
    ref = str(printer_ref or "").strip().lower()
    return next((e for e in listing() if ref in (e["id"], e["machine_id"], e["nickname"].lower())), None)


# ---------------------------------------------------------------- joint clearances
def _clearances() -> dict:
    """
    Every clearance kept, as {printer: {kind: {"mm", "technology"}}}, the technology None where an older
    version kept only the number; a hand edit that is not one is not read.
    """
    kept = settings.get(CLEARANCE_KEY)
    out = {}
    for ref, row in (kept.items() if isinstance(kept, dict) else []):
        if not isinstance(ref, str) or not isinstance(row, dict):
            continue
        good = {}
        for kind, entry in row.items():
            mm, tech = (entry.get("mm"), entry.get("technology")) if isinstance(entry, dict) else (entry, None)
            if kind in JOINT_KINDS and isinstance(mm, (int, float)) and not isinstance(mm, bool) \
                    and math.isfinite(mm) and CLEARANCE_MM[0] <= mm <= _most_clearance(kind) \
                    and (tech in ("fdm", "resin") or not isinstance(entry, dict)):
                good[kind] = {"mm": float(mm), "technology": tech}
        if good:
            out[ref] = good
    return out


def _keep_clearances(kept: dict) -> None:
    """Write them back, each as it was kept: the number alone where its technology is not known."""
    settings.put(CLEARANCE_KEY, {ref: {kind: e if e["technology"] else e["mm"] for kind, e in row.items()}
                                 for ref, row in kept.items() if row} or None)


def _technology(ref: str) -> str:
    """Filament or resin, for a key `_clearance_ref` gave."""
    return str((printers.find(ref) or {}).get("technology") or "fdm").lower()


def _most_clearance(kind: str) -> float:
    return POSABLE_MOST_MM if kind.startswith("posable") else CLEARANCE_MM[1]


def _clearance_ref(printer_ref) -> str | None:
    """The key a printer's clearances are kept under: its catalogue id for a printer of the list
    (creality|k1), my|<id> for one of My printers (by that, its id or its nickname); None when
    there is no such printer."""
    ref = str(printer_ref or "").strip().lower()
    if not ref:
        return None
    if ref.startswith(printers.MINE_PREFIX):
        return ref if any(printers.MINE_PREFIX + e["id"] == ref for e in stored()) else None
    if printers.find_base(ref) is not None:
        return ref
    mine = next((e for e in stored() if ref in (e["id"], e["nickname"].lower())), None)
    return printers.MINE_PREFIX + mine["id"] if mine else None


def _joint_kind(kind) -> str:
    wanted = str(kind or "").strip().lower()
    if wanted not in JOINT_KINDS:
        shown = _text(kind, 20)
        raise MyPrinterError("A joint is a tab, pin, dowel, snap, ball or posable ball: "
                             + (f"'{shown}' is not one." if shown else "say which."))
    return wanted


def joint_clearance(printer_id: str, kind: str) -> float | None:
    """The clearance (mm, each side) this person settled on for this kind of joint on this
    printer (from the printer list, or one of My printers by its my|... id), or None when none is
    kept, the printer is not known, or `kind` is not a joint (tab, pin, dowel, snap, ball, posable_hold, posable_free)."""
    wanted = str(kind or "").strip().lower()
    ref = _clearance_ref(printer_id)
    if ref is None or wanted not in JOINT_KINDS:
        return None
    entry = _clearances().get(ref, {}).get(wanted)
    if entry is None or entry["technology"] not in (None, _technology(ref)):
        return None                                      # settled on when this printer was of the other kind
    return entry["mm"]


def remember_clearance(printer_id: str, kind: str, mm) -> None:
    """Keep `mm` (0 to 1; a posable ball's to 0.6) as the clearance for this kind of joint on this printer, with the other
    settings, so it is there after a restart and an update. `mm` None (or empty) forgets it.
    Raises MyPrinterError in words for a printer or joint not known or a number out of range."""
    with _lock:
        ref = _clearance_ref(printer_id)
        if ref is None:
            raise MyPrinterError("That printer is not in the list or in My printers. Choose one from the printer "
                                 "list, or add your own printer first.")
        wanted = _joint_kind(kind)
        value = _number(mm, "The clearance", CLEARANCE_MM[0], _most_clearance(wanted), None, " mm")
        kept = _clearances()
        row = dict(kept.get(ref, {}))
        if value is None:
            row.pop(wanted, None)
        else:
            row[wanted] = {"mm": value, "technology": _technology(ref)}
        kept[ref] = row
        _keep_clearances(kept)
