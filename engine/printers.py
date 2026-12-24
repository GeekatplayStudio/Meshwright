"""
Which printer this model is going to, and what that machine can actually resolve.

Two numbers decide whether a detail survives printing, and they are not the same
number on the two kinds of machine:

* **Resin (MSLA/LCD)** — the screen's pixel pitch, which is the build area divided
  by the LCD's resolution. An Elegoo Mars 4 Ultra is 153.4 mm across 8520 pixels,
  so one pixel is 18 µm. A feature narrower than a pixel simply is not masked, and
  does not cure; the accepted working floor is about two pixels, because a single
  lit pixel bleeds and cures unreliably.
* **Filament (FDM)** — the nozzle. The printer cannot lay a line narrower than the
  nozzle it is wearing, so a wall thinner than one nozzle width is not printed at
  all, and one below two is a single unsupported line.

The table is Meshwright's own, embedded so that it works on a PC with no slicer
installed, and it holds only what is needed to answer that question. Every figure
in it is a published specification — the same numbers on the box, in the manual and
in every slicer — and any of them can be overridden in the panel, because a nozzle
is a consumable and the owner knows what is fitted better than a table does.

If a slicer *is* installed, its machines are offered too, read from its own
configuration: those are the printers that person actually owns.
"""
import functools
import glob
import json
import os

from engine import i18n
from engine.runtime import resource_path

# A single lit resin pixel bleeds into its neighbours and cures unreliably, so two
# is the honest floor. A filament printer lays one line of one nozzle width.
RESIN_MIN_PIXELS = 2.0
FDM_MIN_NOZZLES = 1.0
# Below twice that, a feature exists but is a single unsupported line or column: it
# prints, and it snaps. Worth saying, separately from "will not appear at all".
FRAGILE_MULTIPLE = 2.0

CHITUBOX_MACHINES = r"C:\Program Files\CHITUBOX\machinecfg\*\*.cfgx"
# A slicer ships blank templates alongside its real machines. Offering "Default"
# as a printer is worse than not offering it: its numbers belong to nothing.
PLACEHOLDERS = {"default", "custom", "custom printer", "other", "new printer"}


SCHEMA_VERSION = 2
# How a machine feeds more than one filament (profile v2 `slots.type`).
SLOT_TYPES = ("single", "ams_chain", "mmu", "toolchanger", "hybrid", "multi")
# The 3MF a machine's own slicer reads: Bambu Studio's, PrusaSlicer's, the Orca family's
# (OrcaSlicer and the makers' forks of it), or plain 3MF geometry for resin.
DIALECTS = ("bambu", "prusa", "orca", "core")
STATUSES = ("verified", "secondary", "community", "db-unsourced", "installed", "own")


def upgrade(machine: dict) -> dict:
    """
    A machine entry in profile v2, from whatever it was written in. Additive only: every
    v1 field stays as it was (the checks read them), and the v2 fields an entry does not
    carry are filled from the v1 ones, so an old entry (or one read from a slicer on this
    PC) answers every question exactly as before.
    """
    m = dict(machine)
    tech = str(m.get("technology") or "fdm").lower()
    if tech == "fdm" and not m.get("nozzles"):
        m["nozzles"] = [{"id": "main", "mm": float(m.get("nozzle_mm") or 0.4), "swappable": True}]
    if not isinstance(m.get("slots"), dict):
        if tech != "fdm":
            m["slots"] = {"type": "single", "kit": 1, "max_filaments": 1}
        elif m.get("tools"):
            n = int(m["tools"]) if not isinstance(m["tools"], dict) else int(m["tools"].get("count") or 1)
            m["slots"] = {"type": "toolchanger", "tools": n, "kit": n, "max_filaments": n}
        elif int(m.get("filaments") or 1) > 1:
            kit = int(m["filaments"])
            m["slots"] = {"type": "multi", "kit": kit, "max_filaments": int(m.get("filaments_max") or kit)}
        else:
            m["slots"] = {"type": "single", "kit": 1, "max_filaments": 1}
    if not m.get("dialect"):
        maker = str(m.get("maker") or "").lower()
        m["dialect"] = "core" if tech != "fdm" else "bambu" if maker.startswith("bambu") else \
            "prusa" if maker.startswith("prusa") else "orca"
    if not m.get("status"):
        m["status"] = "installed" if m.get("installed") else "db-unsourced"
    return m


@functools.lru_cache(maxsize=1)
def _embedded() -> list[dict]:
    try:
        with open(resource_path("engine", "data", "printers.json"), "r", encoding="utf-8") as f:
            return [upgrade(m) for m in json.load(f)["machines"]]
    except (OSError, ValueError, KeyError):
        return []


_read_machines: dict = {}       # path -> ((size, modified), machine or None)


def _installed() -> list[dict]:
    """
    Machines from a slicer on this PC — the ones this person really owns.

    A slicer keeps a definition file per machine, a hundred or more of them, and
    reading them all takes about a second: too long to repeat for every question
    about one printer. Each file is read once and again only when it changes.
    """
    found = []
    for path in glob.glob(CHITUBOX_MACHINES):
        try:
            stat = os.stat(path)
            stamp = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            continue
        kept = _read_machines.get(path)
        if kept is None or kept[0] != stamp:
            kept = (stamp, _read_machine(path))
            _read_machines[path] = kept
        if kept[1] is not None:
            found.append(dict(kept[1]))
    return found


def _read_machine(path: str) -> dict | None:
    """One slicer machine definition, or None if it is a template or cannot be read."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            info = json.load(f)["printerinfo"]

        def field(key):
            value = info.get(key)
            return value.get("currentvalue") if isinstance(value, dict) else value

        rx, ry = int(field("resolutionx") or 0), int(field("resolutiony") or 0)
        width, depth = float(field("machinewidth") or 0), float(field("machinedepth") or 0)
        name = (field("machinename") or "").strip()
        if not (rx and width and name):
            return None
        if name.strip().lower() in PLACEHOLDERS:
            return None                 # a slicer's blank template, not a printer anyone owns
        return {
            "maker": (field("vendor") or "Installed").strip(), "model": name,
            "technology": "resin", "pixel_um": round(width / rx * 1000.0, 2),
            "resolution": [rx, ry],
            "build_mm": [round(width, 1), round(depth, 1), round(float(field("machineheight") or 0), 1)],
            "layer_mm": 0.05, "installed": True,
        }
    except Exception:
        return None                     # one unreadable definition is not a broken catalogue


def machine_id(machine: dict) -> str:
    """
    One name for one machine, however it was spelled.

    A slicer records "ELEGOO Mars 4 Ultra" under vendor "ELEGOO"; the table here
    calls the same printer "Mars 4 Ultra" by "Elegoo". Without folding the maker
    out of the model name the catalogue lists that printer twice.
    """
    maker = str(machine.get("maker", "")).strip()
    model = str(machine.get("model", "")).strip()
    if maker and model.upper().startswith(maker.upper()):
        model = model[len(maker):].strip() or model
    return f"{maker}|{model}".lower()


def display_name(machine: dict) -> str:
    """
    The machine as a person would say it: maker, then model, said once.

    A slicer's own name for a printer usually starts with the maker already
    ("Anycubic Photon P1" under vendor "AnyCubic"), and putting the maker in front
    of that again reads as a typo: "AnyCubic Anycubic Photon P1".
    """
    maker = str(machine.get("maker", "")).strip()
    model = str(machine.get("model", "")).strip()
    if machine.get("mine") or (maker and model.lower().startswith(maker.lower())):
        return model                    # one of My printers is called by its nickname
    return f"{maker} {model}".strip()


MINE_PREFIX = "my|"
# The maker every one of My printers is listed under: a marker the window compares (the Maker
# box's value, ui/js/myprinters.js HEADING), never words, so it stays as it is in every
# language. The window shows its own "My printers" in the person's language.
MINE_MAKER = "My printers"


def _base() -> dict:
    """The built-in machines and a slicer's on this PC, by id (no one's own printers)."""
    machines = {machine_id(m): dict(m, id=machine_id(m)) for m in _embedded()}
    # A slicer spells makers its own way ("CREALITY", "AnyCubic"): the list's spelling, so
    # the Maker box does not show the same maker twice. (Ids are lower case either way.)
    spelled = {m["maker"].lower(): m["maker"] for m in machines.values()}
    for m in _installed():
        m = dict(m, maker=spelled.get(str(m.get("maker", "")).strip().lower(), m.get("maker", "")))
        entry = dict(upgrade(m), id=machine_id(m))
        machines.setdefault(entry["id"], entry)["installed"] = True
    return machines


def find_base(printer_id: str, base: dict | None = None) -> dict | None:
    """A built-in (or installed) machine by id; never one of My printers. `base`: _base()
    already built, when asking about several."""
    return (base if base is not None else _base()).get((printer_id or "").lower())


from engine.validation import ValidationError  # noqa: E402 - a leaf module


class PrinterGone(ValidationError):
    """A my|… printer id that is no longer in My printers (shown to the person as it is)."""




def own_machine(entry: dict, base: dict | None) -> dict:
    """One of My printers as a machine every check can use: the catalogue machine it is
    (if any) with this one's own nozzle, layer and sizes over it, named by its nickname."""
    m = dict(base or {})
    m.pop("installed", None)
    tech = entry.get("technology") or m.get("technology") or "fdm"
    if base and "speed" not in m:
        from engine import cost
        m["speed"] = cost.speed_class(base)      # it prints as fast as the machine it is
    m.update({"technology": tech, "maker": MINE_MAKER, "model": entry["nickname"],
              "id": MINE_PREFIX + entry["id"], "mine": True, "based_on": entry.get("printer_id") or "",
              "based_on_name": display_name(base) if base else "", "status": "own"})
    for key in ("build_mm", "pixel_um", "layer_mm"):
        if entry.get(key) is not None:
            m[key] = entry[key]
    if tech == "fdm":
        nozzle = entry.get("nozzle_mm") or m.get("nozzle_mm") or 0.4
        m["nozzle_mm"] = nozzle
        m["nozzles"] = [dict((m.get("nozzles") or [{"id": "main"}])[0], mm=nozzle)] + list(m.get("nozzles") or [])[1:]
        # What is loaded now, in slot order: the load plan puts filaments where these are.
        m["spools"] = [dict(s) for s in entry.get("spools") or []]
        # More spools listed than the machine holds as sold: the owner added units.
        if len(m["spools"]) > int(m.get("filaments") or 1):
            m["filaments"] = len(m["spools"])
        if base:
            m["based_on_maker"] = base.get("maker") or ""
    for key in ("price_per_kg", "price_per_litre"):
        if entry.get(key):
            m[key] = entry[key]
    m.setdefault("layer_mm", 0.05 if tech == "resin" else 0.2)
    m.setdefault("build_mm", [0, 0, 0])
    if tech == "resin" and "pixel_um" not in m:
        m["pixel_um"] = 35.0
    return upgrade(m)


def _mine(base: dict) -> list[dict]:
    try:
        from engine import my_printers
        kept = my_printers.stored(base)
    except Exception:                   # noqa: BLE001 - a bad settings file costs the list, not the catalogue
        return []
    return [own_machine(e, base.get(e.get("printer_id") or "")) for e in kept]


def catalogue() -> dict:
    """Every machine on offer: My printers first (in the order kept), then the rest by kind,
    maker and model; and which of them this PC's slicer knows about."""
    machines = _base()
    mine = _mine(machines)
    listed = mine + sorted(machines.values(),
                           key=lambda m: (m["technology"], m["maker"].lower(), m["model"].lower()))
    return {"machines": listed,
            "makers": sorted({m["maker"] for m in listed if not m.get("mine")}, key=str.lower),
            "installed": sorted(m["id"] for m in listed if m.get("installed")),
            "mine": [m["id"] for m in mine]}


def find(printer_id: str) -> dict | None:
    wanted = (printer_id or "").lower()
    if wanted.startswith(MINE_PREFIX):
        machines = _base()
        return next((m for m in _mine(machines) if m["id"] == wanted), None)
    return find_base(wanted)


def find_or_refuse(printer_id: str) -> dict | None:
    """find(), but a my|… id that has gone is refused in words (not a generic printer)."""
    machine = find(printer_id) if printer_id else None
    if machine is None and str(printer_id or "").lower().startswith(MINE_PREFIX):
        raise PrinterGone(i18n.t("engine.printers.gone"))
    return machine


def filament_slots(machine: dict | None) -> int:
    """
    How many filaments a machine holds at once, as usually sold for colour printing:
    with its colour system (one AMS, an MMU3, its tool heads), or 1 without one.

    `filaments_max` in the table is how far the maker says it extends (chained AMS
    units); the owner sets what they really have, so this is only the starting point.
    """
    if not machine or machine.get("technology") == "resin":
        return 1
    try:
        return max(1, int(machine.get("filaments") or 1))
    except (TypeError, ValueError):
        return 1


def profile(printer_id: str = "", technology: str = "", pixel_um: float = 0.0,
            nozzle_mm: float = 0.0, layer_mm: float = 0.0, build_mm=None) -> dict:
    """
    Turn a chosen machine, plus anything the owner has overridden, into the two
    numbers the printability check actually needs.

    Everything can be given directly, so a machine that is not in the table is not
    a dead end: the panel's own boxes are what this reads.
    """
    machine = find_or_refuse(printer_id) or {}
    technology = (technology or machine.get("technology") or "fdm").lower()
    layer = float(layer_mm or machine.get("layer_mm") or (0.05 if technology == "resin" else 0.2))
    build = list(build_mm or machine.get("build_mm") or [0, 0, 0])

    if technology == "resin":
        pitch = float(pixel_um or machine.get("pixel_um") or 35.0) / 1000.0
        smallest = pitch * RESIN_MIN_PIXELS
        basis = i18n.t("engine.printers.basis_pixel", um=f"{pitch * 1000:.0f}", n=f"{RESIN_MIN_PIXELS:g}")
    else:
        nozzle = float(nozzle_mm or machine.get("nozzle_mm") or 0.4)
        pitch = nozzle
        smallest = nozzle * FDM_MIN_NOZZLES
        basis = i18n.t("printer.spec.nozzle", mm=f"{nozzle:g}" if i18n.language() == "en" else f"{nozzle:g}".replace(".", ","))

    name = display_name(machine) or i18n.t(
        "engine.printers.resin_printer" if technology == "resin" else "engine.printers.filament_printer")
    return {
        "id": machine.get("id", ""), "name": name, "technology": technology,
        "unit_mm": round(pitch, 4),
        "min_feature_mm": round(smallest, 4),
        "fragile_below_mm": round(smallest * FRAGILE_MULTIPLE, 4),
        "layer_mm": round(layer, 4),
        "build_mm": [round(float(v), 1) for v in build],
        "basis": basis,
    }
