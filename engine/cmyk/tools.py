"""
A printer's tools for colour mixing: how many it has, how it changes between them,
and what each one holds.

    {"count": 7,
     "change": {"kind": "toolchanger", "seconds": 6.0, "purge_g": 0.0},
     "slots": [{"role": "colour", "filament": "cyan", "hex": "#009BC3", "code": "C",
                "nozzle_mm": 0.4}, ..., {"role": "support", "nozzle_mm": 0.4}, ...]}

Only the machines whose tools are actually known carry them in printers.json (the
Bambu Lab P3C and the Prusa XL). Every other machine gets them worked out from what
the table already says: how many filaments its colour system holds, and whether that
system is tool heads (a nozzle per filament) or one nozzle fed from several spools.
The person may change any slot's role and colour; that is kept per printer in
settings.json under "cmyk_tools" and dropped again by a reset.

`stats` says what mixing costs on those tools: how many tool changes the print makes
when each colour is printed as layer alternation (PRD technique T1), and what those
changes take in minutes and purged plastic.
"""
import numpy as np

from engine import colour_math as CM
from engine import cost as COST
from engine import filament_colours as FC
from engine import settings as SETTINGS
from engine.cmyk import plan as MIX

KEY = "cmyk_tools"
ROLES = ("colour", "support", "spare", "off")
KINDS = ("toolchanger", "single_nozzle")
# With no printer chosen: five tools on one nozzle, the cyan, magenta, yellow, white
# and black that mixing defaults to, changed the slow way. Assuming a tool changer
# would make the time and waste look better than most printers can do.
GENERIC_COUNT = 5
# The most tools a machine not in the table may be given: as many filaments as
# Meshwright paints at all (filament_colours.MAX_FILAMENTS).
MAX_TOOLS = FC.MAX_FILAMENTS
# A nozzle outside this is a typing mistake, not a nozzle (the service's own nozzle
# boxes take 0 to 5 mm).
NOZZLE_RANGE = (0.05, 5.0)

# The two spot colours of a nine-tool loadout (CMYKOG, the hexachrome idea): Prusament
# PLA Prusa Orange and Prusament PLA Simply Green, as measured by Prusa Research in the
# same prusa-fdm-mixer fitting set the mixing model and DEFAULT_INKS come from (sets 3
# and 4; tests/fixtures/prusa_fdm_mixer). Both lie about DE2000 9 to 10 outside every
# colour cyan, magenta, yellow, white and black can mix, which is what a spot colour
# is for; a darker green (Opal) or a duller one (Galaxy) widens it less where it shows.
SPOT_INKS = (
    {"hex": "#FF6133", "name": "Orange", "code": "O"},
    {"hex": "#6A9139", "name": "Green", "code": "G"},
)
# Every colour a default loadout uses, in the order spare colour slots are filled.
KNOWN_INKS = tuple(MIX.DEFAULT_INKS) + SPOT_INKS
_BY_NAME = {ink["name"].lower(): ink for ink in KNOWN_INKS}
_BY_HEX = {ink["hex"].upper(): ink for ink in KNOWN_INKS}

SINGLE_NOZZLE_WARNING = ("This printer has one nozzle, so every change of filament purges plastic. "
                         "Mixing makes many changes; expect waste and time.")
FEW_COLOURS_WARNING = ("Mixing needs at least two colour tools. Mark another tool as Colour, "
                       "or choose a printer with more tools.")
# A printer that holds one filament has no other tool to mark: the advice above would
# send the person looking for one.
ONE_FILAMENT_WARNING = ("This printer holds one filament at a time, so it cannot mix colours. To try "
                        "mixing, choose a printer with several tools or an AMS in Print check.")
GENERIC_WARNING = ("No printer is chosen, so these are five tools on one nozzle. Choose your printer "
                   "in Print check to see its own tools.")
STALE_WARNING = ("Your own tool settings for this printer no longer fit it, so its standard tools are "
                 "shown. Set the tools again.")


class ToolsError(ValueError):
    """The tools cannot be used as given; the message says what to change."""


# ---------------------------------------------------------------- defaults
def _colour(ink: dict, nozzle) -> dict:
    slot = {"role": "colour", "filament": ink["name"].lower(), "hex": ink["hex"], "code": ink["code"]}
    if nozzle:
        slot["nozzle_mm"] = float(nozzle)
    return slot


def _plain(role: str, nozzle) -> dict:
    slot = {"role": role}
    if nozzle:
        slot["nozzle_mm"] = float(nozzle)
    return slot


def default_slots(count: int, nozzle_mm: float | None = 0.4) -> list:
    """
    The PRD's default loadout for `count` tools (Printer profiles table):
    4 -> C M Y W; 5 -> C M Y W K; 7 -> C M Y W K + support + spare;
    9 -> C M Y W K + orange + green + support + spare; any other number has cyan,
    magenta, yellow, white and black on as many tools as there are, the rest spare.

    Seven and nine keep a support tool and a spare, so they mix from five and seven
    colours; a person without support material can mark those as Colour.
    """
    count = int(count)
    cmywk = list(MIX.DEFAULT_INKS)
    if count == 4:
        colours, rest = cmywk[:4], []
    elif count == 7:
        colours, rest = cmywk, ["support", "spare"]
    elif count == 9:
        colours, rest = cmywk + list(SPOT_INKS), ["support", "spare"]
    else:
        colours = cmywk[:min(count, 5)]
        rest = ["spare"] * max(0, count - len(colours))
    return [_colour(ink, nozzle_mm) for ink in colours] + [_plain(role, nozzle_mm) for role in rest]


def change_of(machine: dict | None) -> dict:
    """How the machine changes filament, from cost.py's figures for its kind."""
    kind = COST.change_kind(machine)
    return {"kind": kind, "seconds": float(COST.CHANGE_SECONDS[kind]), "purge_g": float(COST.PURGE_G[kind])}


def _count_of(machine: dict | None) -> int:
    from engine import printers as P
    return GENERIC_COUNT if machine is None else P.filament_slots(machine)


def default_tools(machine: dict | None) -> dict:
    """
    A machine's own tools: from printers.json where the table has them, else worked
    out from its colour system. None is the generic five-tool single-nozzle printer.
    """
    nozzle = float((machine or {}).get("nozzle_mm") or 0.4)
    listed = (machine or {}).get("tools")
    if isinstance(listed, dict):
        change = dict(change_of(machine))
        given = listed.get("change") or {}
        # The table gives a swap time and purge only where a maker has published them
        # (the P3C's "under 6 s"). Where it names only the kind, cost.py's rough figure
        # for that kind stands in, the same one the cost estimate uses, rather than a
        # number made up for that machine.
        if given.get("kind") in KINDS:
            change = {"kind": given["kind"], "seconds": float(COST.CHANGE_SECONDS[given["kind"]]),
                      "purge_g": float(COST.PURGE_G[given["kind"]])}
        for key in ("seconds", "purge_g"):
            if isinstance(given.get(key), (int, float)):
                change[key] = float(given[key])
        return normalise(listed, int(listed.get("count") or len(listed.get("slots") or [])), change)
    count = _count_of(machine)
    return {"count": count, "change": change_of(machine), "slots": default_slots(count, nozzle)}


# ---------------------------------------------------------------- checking
def _hex(value, number: int) -> str:
    try:
        return CM.rgb_to_hex(CM.hex_to_rgb(value))
    except ValueError:
        raise ToolsError(f"Tool {number}'s colour '{str(value)[:20]}' is not a colour like #1F5FD0. "
                         "Pick it again with the colour picker.")


def normalise(tools, count: int, change: dict, name: str = "This printer") -> dict:
    """
    `tools` checked and put in the one shape: every slot with a role, every colour slot
    with a colour, a name and a short code. `count` is how many tools the machine has
    and `change` how it changes between them; neither is the caller's to change.

    A colour slot whose colour is one of the defaults is called by that ink's name and
    letter. Any other colour is named for what it looks like, and its letter follows
    from that: a slot that was cyan and is now red must not keep calling itself C.
    """
    if not isinstance(tools, dict) or not isinstance(tools.get("slots"), (list, tuple)):
        raise ToolsError("The tool list was not understood. Reset to this printer's tools and try again.")
    slots = list(tools["slots"])
    said = tools.get("count")
    try:
        # "7" from an assistant, 7.0 from the window: both say seven. NaN says nothing.
        agrees = said is None or int(float(said)) == len(slots)
    except (TypeError, ValueError, OverflowError):
        agrees = False
    if not agrees:
        raise ToolsError(f"The tool list says {said} tools but describes {len(slots)}. "
                         "Give one entry for each tool.")
    if len(slots) != count:
        raise ToolsError(f"{name} has {count} tool{'s' if count != 1 else ''}, but {len(slots)} "
                         f"{'were' if len(slots) != 1 else 'was'} given. Give one entry for each of its tools.")

    out = []
    for number, raw in enumerate(slots, start=1):
        if not isinstance(raw, dict):
            raise ToolsError(f"Tool {number} was not understood. Give it a role: Colour, Support, Spare or Off.")
        role = str(raw.get("role") or "").strip().lower().replace("color", "colour")
        if role not in ROLES:
            raise ToolsError(f"Tool {number}'s role must be Colour, Support, Spare or Off; "
                             f"'{str(raw.get('role'))[:20]}' is not one of them.")
        slot = {"role": role}
        filament = str(raw.get("filament") or "").strip()[:40]
        hex_ = _hex(raw["hex"], number) if raw.get("hex") not in (None, "") else None
        if role == "colour":
            if hex_ is None and filament.lower() in _BY_NAME:
                hex_ = _BY_NAME[filament.lower()]["hex"]
            slot["hex"] = hex_                    # None is filled below, once every colour is known
        else:
            if filament:
                slot["filament"] = filament
            if hex_:
                slot["hex"] = hex_
        nozzle = raw.get("nozzle_mm")
        if nozzle not in (None, "", 0):
            try:
                nozzle = float(nozzle)
            except (TypeError, ValueError):
                nozzle = -1.0
            if not NOZZLE_RANGE[0] <= nozzle <= NOZZLE_RANGE[1]:
                raise ToolsError(f"Tool {number}'s nozzle must be between {NOZZLE_RANGE[0]:g} and "
                                 f"{NOZZLE_RANGE[1]:g} mm. Type the size printed on the nozzle, such as 0.4.")
            slot["nozzle_mm"] = round(nozzle, 3)
        out.append(slot)

    colour = [s for s in out if s["role"] == "colour"]
    if not colour:
        raise ToolsError("At least one tool must be a colour tool. Set a tool's role to Colour.")
    # A printer with several tools must keep two for colour, or there is nothing to mix:
    # refused here, in words, rather than by the mixer's own count of "filaments given".
    if count >= MIX.MIN_INKS and len(colour) < MIX.MIN_INKS:
        raise ToolsError("Keep at least two colour tools: mixing needs two or more. "
                         "To change this one, set another tool to Colour first.")
    if len(colour) > MIX.MAX_INKS:
        raise ToolsError(f"Mixing takes at most {MIX.MAX_INKS} colour tools; {len(colour)} are marked Colour. "
                         "Mark the rest as Support, Spare or Off.")
    # A tool just switched to Colour arrives without one: it gets the first default
    # ink no other colour tool has, so turning a spare into colour does something useful.
    taken = {s["hex"] for s in colour if s["hex"]}
    for number, slot in enumerate(out, start=1):
        if slot["role"] == "colour" and not slot["hex"]:
            ink = next((i for i in KNOWN_INKS if i["hex"] not in taken), None)
            if ink is None:
                raise ToolsError(f"Choose a colour for tool {number}.")
            slot["hex"] = ink["hex"]
            taken.add(ink["hex"])
    asked = [dict(_BY_HEX[s["hex"]]) if s["hex"] in _BY_HEX else {"hex": s["hex"]} for s in colour]
    if len(asked) < MIX.MIN_INKS:
        # A printer that holds one filament: the mixer names inks only in twos or more,
        # so name this one beside a stand-in and keep just its own name.
        stand_in = next(dict(i) for i in KNOWN_INKS if i["hex"] != asked[0]["hex"])
        inks = MIX._inks(asked + [stand_in])[:1]
    else:
        inks = MIX._inks(asked)
    for slot, ink in zip(colour, inks):
        slot["filament"], slot["code"] = ink["name"].lower(), ink["code"]
    # The same key order every time, so a saved entry reads the same as a fresh one.
    order = ("role", "filament", "hex", "code", "nozzle_mm")
    out = [{key: slot[key] for key in order if key in slot} for slot in out]
    return {"count": count, "change": dict(change), "slots": out}


def colour_inks(tools: dict) -> list:
    """The colour tools as mixing inks: [{hex, name, code}] in tool order."""
    return [{"hex": s["hex"], "name": s["filament"].capitalize() if s["hex"] in _BY_HEX else s["filament"],
             "code": s["code"]} for s in tools["slots"] if s["role"] == "colour"]


def from_inks(inks, change: dict) -> dict:
    """Tools that are just these inks, for a preview asked about with inks of its own."""
    slots = normalise({"slots": [{"role": "colour", "hex": i["hex"]} for i in inks]}, len(inks), change)["slots"]
    for slot, ink in zip(slots, inks):
        # The inks were named and lettered already; the recipes use those letters.
        slot["filament"], slot["code"] = str(ink["name"]).lower(), ink["code"]
    return {"count": len(slots), "change": dict(change), "slots": slots}


# ---------------------------------------------------------------- which printer, and what is kept
def machine(printer_id: str) -> dict | None:
    """The machine `printer_id` names, None for none; refused for one unknown or resin."""
    from engine import printers as P

    printer_id = str(printer_id or "").strip()[:120]
    if not printer_id:
        return None
    found = P.find(printer_id)
    if found is None:
        raise ToolsError(f"Meshwright does not know the printer '{printer_id}'. Choose one from the list in "
                         "Print check, or leave it empty for five tools on one nozzle.")
    if found.get("technology") == "resin":
        raise ToolsError("A resin printer prints in one material at a time, so it has no tools to mix "
                         "filaments with. Choose a filament printer in Print check.")
    return found


def _key(machine_: dict | None) -> str:
    # The generic printer is kept under "": no machine id is empty (they are "maker|model").
    return machine_["id"] if machine_ else ""


def _saved() -> dict:
    found = SETTINGS.get(KEY) or {}
    return found if isinstance(found, dict) else {}


def _name(machine_: dict | None) -> str:
    from engine import printers as P
    return P.display_name(machine_) if machine_ else "A printer with no model chosen"


def answer(machine_: dict | None) -> dict:
    """What cmyk_tools reports for a machine: its tools now, whether they are its own, and warnings."""
    tools, custom, warnings = default_tools(machine_), False, []
    kept = _saved().get(_key(machine_))
    if kept is not None:
        # A known machine has the tools it has. One not in the table has what the person said.
        count = tools["count"]
        if machine_ is None and isinstance(kept, dict) and isinstance(kept.get("slots"), list):
            count = len(kept["slots"])
        try:
            if not 1 <= count <= MAX_TOOLS:
                raise ToolsError(STALE_WARNING)
            tools = normalise(kept, count, tools["change"], _name(machine_))
            custom = True
        except ToolsError:
            # A saved entry that no longer fits (the table changed, the file was edited)
            # is not used and not deleted: it is said, and a reset or new setting replaces it.
            warnings.append(STALE_WARNING)
    colours = sum(1 for s in tools["slots"] if s["role"] == "colour")
    if machine_ is None:
        warnings.append(GENERIC_WARNING)
    if int(tools["count"]) <= 1:
        warnings.append(ONE_FILAMENT_WARNING)
    else:
        if tools["change"]["kind"] == "single_nozzle":
            warnings.append(SINGLE_NOZZLE_WARNING)
        if colours < MIX.MIN_INKS:
            warnings.append(FEW_COLOURS_WARNING)
    printer = ({"id": machine_["id"], "maker": machine_.get("maker", ""), "model": machine_.get("model", "")}
               if machine_ else None)
    return {"success": True, "printer": printer, "tools": tools, "custom": custom,
            "colour_slots": colours, "warnings": warnings}


def set_tools(machine_: dict | None, tools=None) -> dict:
    """Keep `tools` for this machine (checked first), or with None go back to its own."""
    saved = dict(_saved())
    key = _key(machine_)
    if tools is None:
        saved.pop(key, None)
    else:
        base = default_tools(machine_)
        count = base["count"]
        if machine_ is None:
            # A printer not in the table may have any number of tools; the person knows.
            count = len(tools.get("slots") or []) if isinstance(tools, dict) else 0
            if not 1 <= count <= MAX_TOOLS:
                raise ToolsError(f"Give between 1 and {MAX_TOOLS} tools.")
        clean = normalise(tools, count, base["change"], _name(machine_))
        if _same(clean, base):
            # Set back by hand to exactly the printer's own: nothing to keep, so it
            # is not called custom and Reset is not offered for nothing.
            saved.pop(key, None)
        else:
            saved[key] = clean
    SETTINGS.put(KEY, saved or None)
    return answer(machine_)


def _same(one: dict, other: dict) -> bool:
    """Whether two tool blocks load the same thing in every slot."""
    def key(slot):
        colour = slot["role"] == "colour"
        return (slot["role"], str(slot.get("hex") or "").upper() if colour else None)
    return [key(s) for s in one["slots"]] == [key(s) for s in other["slots"]]


# ---------------------------------------------------------------- what mixing costs
def layer_pattern(parts) -> list:
    """
    The tool of each layer in one repeat of a recipe (T1 layer alternation):
    [[C, 1], [Y, 3]] -> [C, Y, Y, Y]; [[C, 1], [Y, 1]] -> [C, Y]; one ink -> [it].
    """
    return [int(ink) for ink, layers in parts for _ in range(int(layers))]


def stats(present, recipes, change: dict, layer_mm: float, first_layer_mm: float | None = None,
          patterns=None, first=None, backing=None) -> dict:
    """
    Tool changes when every painted colour is printed by layer alternation.

    `patterns` (optional, one per recipe) replaces layer_pattern(parts): a list of
    steps, each an ink or a list of inks printed together on that layer. A fine
    recipe's cycle (palette.cycle) is a list of inks; Bambu Studio's Mixed color
    sublayer prints every ink of the mix on each layer, which is one step holding all
    of them. `first` (optional, one step per recipe) is what layer 0 prints instead:
    Bambu never splits the first layer, it prints the first ink of the cycle. `backing`
    (optional, backing_layers) is what prints behind the colours: [(ink, layers)], each
    printed on the layers marked whatever the paint, and a visit like any other.

    `layer_mm` and `first_layer_mm` are only reported: `present` was counted with them
    (filament_changes.colours_per_layer), and the mixed export cuts its bands on the
    same layers, so the cost line and the file count the same thing. No first layer
    given means it was as tall as the rest.

    `present[s, L]` says filament s of the paint (1-based; row 0 unused) shows on layer
    L, as filament_changes.colours_per_layer gives it; `recipes[s - 1]` is that
    filament's recipe as [[ink, layers], ...]. At layer L every face of filament s is
    printed in pattern[L % len(pattern)]: counted from the bed, so all faces of one
    recipe change together and a layer holds one tool per recipe, never one per face.

    Each tool prints everything it has on a layer in one visit (PRD rule 1), in the
    order filament_changes.print_order uses: carry on with the tool the last layer
    ended on, end on one the next layer starts with. A layer's changes are its tools,
    less one when it starts on the tool the layer below ended on; loading the very
    first tool is not a change, as in filament_changes and the cost estimate.
    """
    from engine import filament_changes as FCH

    def each(step):
        return [int(i) for i in step] if isinstance(step, (list, tuple)) else [int(step)]

    present = np.asarray(present, dtype=bool)
    count = int(present.shape[1]) if present.ndim == 2 else 0
    width = 1 + max((ink for parts in recipes for ink, _ in parts), default=-1)
    if patterns is not None:
        width = max([width] + [1 + i for p in patterns for step in p for i in each(step)])
    backing = list(backing or [])
    width = max([width] + [1 + int(ink) for ink, _ in backing])
    inks = np.zeros((max(width, 1), max(count, 1)), dtype=bool)[:, :count]
    layer = np.arange(count)
    for number, parts in enumerate(recipes, start=1):
        if number >= present.shape[0] or not present[number].any():
            continue
        pattern = layer_pattern(parts) if patterns is None else list(patterns[number - 1])
        if not pattern:
            continue
        phase = layer % len(pattern)
        on = present[number].copy()
        if first is not None and first[number - 1] is not None and count:
            for ink in each(first[number - 1]):
                inks[ink, 0] |= on[0]
            on[0] = False
        for step, ink in enumerate(pattern):
            for one in each(ink):
                inks[one] |= on & (phase == step)

    for ink, layers in backing:
        layers = np.asarray(layers, dtype=bool).reshape(-1)
        if len(layers) == count:
            inks[int(ink)] |= layers

    sequence, at = FCH.print_order(inks) if count else ([], [])
    per_layer = np.bincount(np.asarray(at, dtype=np.int64), minlength=count) if count else np.zeros(0, int)
    if len(at):
        per_layer[at[0]] -= 1
    changes = max(0, len(sequence) - 1)
    return {
        "colours_used": int(inks.any(axis=1).sum()) if count else 0,
        "max_swaps_per_layer": int(per_layer.max()) if count else 0,
        "mean_swaps_per_layer": round(changes / count, 2) if count else 0.0,
        "changes": changes,
        "layers": count,
        "extra_minutes": round(changes * float(change["seconds"]) / 60.0, 1),
        "purge_g": round(changes * float(change["purge_g"]), 1),
        "change_kind": change["kind"],
        "layer_mm": round(float(layer_mm), 4),
        "first_layer_mm": round(float(layer_mm if first_layer_mm is None else first_layer_mm), 4),
    }


def backing_layers(present, numbers, single=None, matched=None, light=None, either=None, shares=None) -> list:
    """
    The backing as filaments printed whatever the paint, for stats(backing=...): [(ink, layers)].
    A backing is the model's inside and the lines behind its colours, so its tool prints on
    every layer the model has, as often as any colour; the counts left it out.

    `present` as stats takes it; `numbers[ink]` the tool of each colour ink. `single`: the one
    backing's tool (export.choose_backing), on every layer. `matched`: {white: {tool}, black:
    {tool}} (export.matched_backing), with `light`, `either` and `shares` per recipe: the
    backing most of the surface wants prints on every layer, the other only on the layers
    that hold a colour wanting it (not one that suits either). A tool that is not a colour
    ink counts as an ink of its own after them.
    """
    present = np.asarray(present, dtype=bool)
    if present.ndim != 2 or present.shape[1] == 0:
        return []
    numbers = [int(n) for n in numbers]
    every = present[1:].any(axis=0) if present.shape[0] > 1 else np.zeros(present.shape[1], dtype=bool)

    def ink(tool):
        tool = int(tool)
        return numbers.index(tool) if tool in numbers else len(numbers) + tool

    if matched is None:
        return [(ink(single), every)] if single is not None else []
    light = [bool(x) for x in (light or [])]
    either = [bool(x) for x in (either or [False] * len(light))]
    shares = [float(x) for x in (shares or [1.0] * len(light))]
    clear = [i for i in range(len(light)) if not either[i]]
    white_area = sum(shares[i] for i in clear if light[i])
    dark_area = sum(shares[i] for i in clear if not light[i])
    inside_white = white_area >= dark_area
    other = np.zeros(present.shape[1], dtype=bool)
    for i in clear:
        if light[i] != inside_white and i + 1 < present.shape[0]:
            other |= present[i + 1]
    inside, zone = ("white", "black") if inside_white else ("black", "white")
    out = [(ink(matched[inside]["tool"]), every)]
    if other.any():
        out.append((ink(matched[zone]["tool"]), other))
    return out

