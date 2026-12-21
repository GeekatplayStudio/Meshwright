"""
How often the filament changes during a print, and how many of those changes are
spools swapped by hand.

A painted model is printed layer by layer, and on every layer the printer lays each
colour that layer holds, one after another. Each switch between them is a filament
change: automatic on a printer with enough slots (an AMS, an MMU, a tool changer),
but done by hand when the model needs more filaments than the printer holds. Then
the print pauses and someone unloads one spool and loads another.

How many swaps by hand that takes depends on which spool is taken out each time.
The fewest possible is found by always taking out the one needed again furthest in
the future (Belady's rule, the same that is optimal for any cache of fixed size),
given the order the colours are printed in. That order is the slicer's to choose;
this follows the one slicers use: carry on with the colour the last layer ended
on, and end on a colour the next layer starts with.

It is an estimate, and says so:
* only the painted surface is looked at, so it counts the colours each layer shows
  on the outside;
* the layers are those of the model standing as it is now, at the given height;
* a slicer can order colours differently, add a prime tower or wipe into infill.
None of these moves the answer from "fits" to "swaps by hand", or from a handful of
swaps to hundreds, which is the decision this number is for.
"""
import math

import numpy as np

from engine import units as UNITS

# Four metres of 0.2 mm layers. A model taller than that is in the wrong units;
# it is still answered, with fewer, thicker layers, and a note.
MAX_LAYERS = 20_000
# Fewer layers than this, and the model is too small for its height to mean anything.
FEW_LAYERS = 5
# A face whose top touches a layer's lower boundary does not reach into that layer.
_EDGE = 1e-6
# Swap heights listed, at most: enough to plan pauses with, not a G-code listing.
LISTED_SWAPS = 50


def layer_coordinate(above_mm, layer_mm: float, first_mm: float | None = None):
    """
    Height above the bed in layers: layer k spans [k, k + 1).

    The slicer's own model: the first layer is `first_mm` thick (Bambu Studio and Orca
    default to 0.2 mm whatever the rest are), every layer after it `layer_mm`. With no
    first layer given, or one equal to the rest, it is the plain height / layer_mm the
    count has always used, to the last bit, so old callers count exactly as before.
    """
    above = np.asarray(above_mm, dtype=np.float64)
    if first_mm is None or float(first_mm) == float(layer_mm):
        return above / layer_mm
    first = float(first_mm)
    return np.where(above < first, above / first, 1.0 + (above - first) / layer_mm)


def layer_count(height_mm: float, layer_mm: float, first_mm: float | None = None) -> int:
    """How many layers a model `height_mm` tall prints in: the first, then the rest."""
    if not height_mm > 0:
        return 1
    return max(1, int(math.ceil(float(layer_coordinate(height_mm, layer_mm, first_mm)) - _EDGE)))


def plane_height(plane, layer_mm: float, first_mm: float | None = None):
    """Height above the bed of the boundary under layer `plane` (1 is the top of the first layer)."""
    first = float(layer_mm if first_mm is None else first_mm)
    return first + (np.asarray(plane, dtype=np.float64) - 1.0) * layer_mm


def _layer_spans(mesh, layer_mm: float, mm_per_unit: float = 1.0, first_mm: float | None = None,
                 extra_spans=()):
    """(first layer, last layer, layer count, layer height used, base z, height) for every face, in mm."""
    z = np.asarray(mesh.vertices, dtype=np.float64)[:, 2] * float(mm_per_unit)
    tri_z = z[np.asarray(mesh.faces, dtype=np.int64)]
    low, high = tri_z.min(axis=1), tri_z.max(axis=1)
    base, top = float(low.min()), float(high.max())
    body_top = top
    if len(extra_spans):
        # One continuous Z interval per connected print solid, already in mm.
        intervals = np.asarray(extra_spans, dtype=float)
        low = np.concatenate((low, intervals[:, 1]))
        high = np.concatenate((high, intervals[:, 2]))
        base, top = float(low.min()), float(high.max())
    height = top - base
    count = layer_count(height, layer_mm, first_mm)
    if count > MAX_LAYERS:
        count = MAX_LAYERS
        layer_mm = height / MAX_LAYERS
        first_mm = None                          # thicker layers all the way up; the note says so
    first = np.floor(layer_coordinate(low - base, layer_mm, first_mm) + _EDGE).astype(np.int64)
    last = np.ceil(layer_coordinate(high - base, layer_mm, first_mm) - _EDGE).astype(np.int64) - 1
    if top > body_top:
        # A flat top on the body does not print again on the first quill layer.
        limit = layer_count(body_top - base, layer_mm, first_mm) - 1
        np.minimum(first[:len(mesh.faces)], limit, out=first[:len(mesh.faces)])
    # A flat face lies on one boundary: it belongs to the layer above it (its top surface).
    last = np.maximum(last, first)
    np.clip(first, 0, count - 1, out=first)
    np.clip(last, 0, count - 1, out=last)
    return first, last, count, layer_mm, base, height


def colours_per_layer(mesh, slots, layer_mm: float, mm_per_unit: float = 1.0, first_mm: float | None = None,
                      extra_spans=()):
    """
    (present, layer height used, model height): present[s, l] is True where filament
    s (1-based; row 0 unused) shows on layer l. `first_mm` is the first layer's height
    (None: the same as the rest). When the layer height had to be raised (a model in
    the wrong units, past MAX_LAYERS) every layer is that height, the first included.
    """
    slots = np.asarray(slots, dtype=np.int64)
    first, last, count, layer_mm, _, height = _layer_spans(mesh, layer_mm, mm_per_unit, first_mm, extra_spans)
    if len(extra_spans):
        slots = np.concatenate((slots, np.asarray(extra_spans)[:, 0].astype(np.int64)))
    width = int(slots.max()) + 1 if len(slots) else 1
    stride = count + 1
    # A face covers layers first..last: +1 where it starts, -1 just after it ends,
    # and a running total down each filament's row says where that filament is.
    starts = np.bincount(slots * stride + first, minlength=width * stride)
    ends = np.bincount(slots * stride + last + 1, minlength=width * stride)
    present = np.cumsum((starts - ends).reshape(width, stride), axis=1)[:, :count] > 0
    present[0] = False
    return present, layer_mm, height


def print_order(present) -> tuple:
    """
    The filaments in the order they are printed, with repeats of one in a row
    folded into one: (sequence, layer of each entry).

    On each layer: start with the filament the last layer ended on, if it is here;
    end with one the next layer has, if there is one; the rest in between.
    """
    count = present.shape[1]
    per_layer = [np.flatnonzero(present[:, layer]).tolist() for layer in range(count)]
    sequence, layers = [], []
    previous = None
    for layer, here in enumerate(per_layer):
        if not here:
            continue
        rest = list(here)
        order = []
        if previous in rest:
            order.append(previous)
            rest.remove(previous)
        upcoming = set(per_layer[layer + 1]) if layer + 1 < count else set()
        closing = next((s for s in rest if s in upcoming), None)
        if closing is not None and rest:
            rest.remove(closing)
            order += rest + [closing]
        else:
            order += rest
        for slot in order:
            if not sequence or sequence[-1] != slot:
                sequence.append(slot)
                layers.append(layer)
        previous = order[-1]
    return sequence, layers


def swaps_by_hand(sequence, holds: int) -> tuple:
    """
    (number of swaps, index into the sequence of each swap, filaments loaded at the start).

    Slots fill up for free at the start. After that, every filament asked for that
    is not loaded is a swap, and the spool taken out is the one needed again
    furthest ahead, which gives the fewest swaps there can be for this order.
    """
    holds = max(1, int(holds))
    never = len(sequence)
    next_use = [never] * len(sequence)
    seen = {}
    for i in range(len(sequence) - 1, -1, -1):
        next_use[i] = seen.get(sequence[i], never)
        seen[sequence[i]] = i
    loaded = {}
    first_load = []
    at = []
    for i, slot in enumerate(sequence):
        if slot in loaded:
            loaded[slot] = next_use[i]
            continue
        if len(loaded) < holds:
            loaded[slot] = next_use[i]
            if not at:
                first_load.append(slot)
            continue
        out = max(loaded, key=loaded.get)
        del loaded[out]
        loaded[slot] = next_use[i]
        at.append(i)
    return len(at), at, sorted(first_load)        # which spools, not an order to load them in


def plan(mesh, slots, layer_mm: float, holds: int, mm_per_unit: float = 1.0, *,
         first_mm: float | None = None, extra_spans=()) -> dict:
    """
    What printing this paint takes on a printer holding `holds` filaments.
    `mm_per_unit` is how many millimetres one unit of the model is (10 for a model
    made in centimetres), the same choice Export makes.

    Returns the filaments the model uses, how many filament changes the print makes,
    how many of those are swaps by hand, and at what heights the swaps fall.
    """
    if mesh is None or not len(mesh.faces):
        raise ValueError("There is no model to work out filament changes for.")
    slots = np.asarray(slots)
    if len(slots) != len(mesh.faces):
        raise ValueError("The filament paint does not match the model. Reduce the colours again.")
    layer_mm = float(layer_mm)
    if not layer_mm > 0:
        raise ValueError("The layer height must be more than 0 mm.")
    holds = max(1, int(holds))

    present, used_layer, height = colours_per_layer(mesh, slots, layer_mm, mm_per_unit, first_mm, extra_spans)
    sequence, layers = print_order(present)
    swaps, at, first_load = swaps_by_hand(sequence, holds)
    used = np.flatnonzero(present.any(axis=1)).tolist()
    several = int((present.sum(axis=0) > 1).sum())

    first_height = float(first_mm or used_layer) if used_layer == layer_mm else used_layer
    heights = [round(first_height / 2 if not layers[i] else first_height + (layers[i] - .5) * used_layer, 2)
               for i in at[:LISTED_SWAPS]]
    pairs: dict = {}
    for a, b in zip(sequence, sequence[1:]):
        pairs[(int(a), int(b))] = pairs.get((int(a), int(b)), 0) + 1
    transitions = [[a, b, n] for (a, b), n in sorted(pairs.items())]
    tower_layers = int(layers[-1]) + 1 if len(sequence) > 1 else 0
    notes = []
    if used_layer > layer_mm * 1.0001:
        notes.append(f"This model is {height:,.0f} mm tall, which is probably the wrong units, so it was "
                     f"counted in {MAX_LAYERS:,} layers of {used_layer:.2f} mm instead of {layer_mm:g} mm.")
    elif present.shape[1] < FEW_LAYERS and UNITS.looks_wrong(
            float(np.ptp(np.asarray(mesh.vertices, dtype=np.float64), axis=0).max()) * float(mm_per_unit)):
        # Judged on the largest side, as Diagnostics does: a flat tag a few layers tall
        # but 40 mm across is made in millimetres.
        notes.append(f"This model is only {height:.3g} mm tall, a few layers, so it is probably in "
                     "metres or inches. Fix its size (Scale) and the count will mean something.")
    return {
        "filaments": len(used),
        "used": used,
        "holds": holds,
        "fits": len(used) <= holds,
        "layer_mm": round(used_layer, 4),
        "layers": int(present.shape[1]),
        "height_mm": round(height, 2),
        "changes": max(0, len(sequence) - 1),
        "by_hand": swaps,
        "swap_heights_mm": heights,
        "first_load": first_load,
        "layers_with_several": several,
        # Each change as (from, to, how often): what it purges depends on the pair.
        "transitions": transitions,
        # A prime tower is built on every layer up to the last change.
        "tower_layers": tower_layers,
        # Every layer one colour: the changes fall at set heights, which a single-
        # filament printer can do with a pause ("Add pause" / M600 in the slicer).
        "by_height_only": several == 0,
        "notes": notes,
    }
