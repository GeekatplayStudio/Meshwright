"""
Fitting a model to a printer (roadmap 2.5.2): where to cut it so every part fits the
build volume, which pieces belong together as one part, and how the parts lie on the
plate.

All three are plain arithmetic on boxes, so they are quick and exact; the cutting
itself is engine/cut.py, and moving the parts is the service's.

  plan    The fewest straight cuts, along the model's own axes as it stands, that
          leave every part within the plate (less a margin) and the height. The
          parts come out equal along each axis. The footprint may be turned a
          quarter on the plate, as the print check allows.
  groups  Pieces whose boxes touch or overlap are one part: an eye inside a head,
          an arm against a body. The pieces a cut leaves are moved apart, so they
          are parts of their own.
  pack    Parts on plates, in rows (shelves), tallest rows first, each part turned
          a quarter if that lies it flatter or is the only way it fits. A part
          that fits no way round is reported, not forced.
"""
from __future__ import annotations

import math

import numpy as np

from engine import i18n

# Kept clear on the plate's width and depth when planning cuts, in mm: room for a
# brim or a skirt, and for the slicer's own margin at the plate's edge.
MARGIN_MM = 5.0
# Between parts laid on a plate, in mm (half of it at the plate's edges).
SPACING_MM = 5.0
# Between one plate and the next when there are several, in mm, so they read as plates.
PLATE_GAP_MM = 20.0
AXES = ("x", "y", "z")
# A part may be this much (a share of its size) over the room and still fit: a cut
# at an even share of the length lands within a rounding of it.
TOLERANCE = 1e-9


# The code of "choose your printer first": the window tells that refusal apart by it (cut.js
# needsPrinter), not by its words, which are in the person's language.
NO_PRINTER = "engine.fit_plate.no_printer"


class FitError(ValueError):
    """The fit cannot be worked out as asked; the message says what to change. `code`, when
    given, says which message it is (NO_PRINTER), for the service to pass on as `error_code`."""

    def __init__(self, message, code: str | None = None):
        super().__init__(message)
        self.code = code


def _g(x) -> str:
    """A number as f"{x:g}" writes it, with the decimal comma in Russian."""
    text = f"{x:g}"
    return text if i18n.language() == "en" else text.replace(".", ",")


def _room(build_mm, margin_mm):
    build = [float(v) for v in list(build_mm or [])[:3]]
    if len(build) != 3 or not all(math.isfinite(v) and v > 0 for v in build):
        raise FitError(i18n.t(NO_PRINTER), code=NO_PRINTER)
    margin = max(0.0, float(margin_mm))
    width, depth = build[0] - margin, build[1] - margin
    if width <= 0 or depth <= 0:
        raise FitError(i18n.t("engine.fit_plate.no_room", margin=_g(margin), width=_g(build[0]), depth=_g(build[1])))
    return build, (width, depth, build[2])


def _count(length, room):
    """How many equal parts `length` must be cut into for each to be at most `room`."""
    if length <= room * (1 + TOLERANCE):
        return 1
    return int(math.ceil(length / room - TOLERANCE))


def plan(size_mm, build_mm, margin_mm: float = MARGIN_MM) -> dict:
    """
    Where to cut a model of `size_mm` (x, y, z) so every part fits `build_mm` with
    `margin_mm` kept clear on the plate's width and depth.

    Returns {"counts": [nx, ny, nz], "parts", "cuts" (how many), "turned" (the
    footprint is planned a quarter turned on the plate), "room_mm" (the most each
    part may measure along x, y, z of the model), "planes": [{"axis", "offsets_mm"}]
    with each axis's cut positions measured from the model's lowest point along it,
    "fits" (no cut needed)}.
    """
    size = [float(v) for v in list(size_mm)[:3]]
    if len(size) != 3 or not all(math.isfinite(v) and v >= 0 for v in size):
        raise FitError(i18n.t("engine.fit_plate.no_size"))
    build, room = _room(build_mm, margin_mm)
    best = None
    for turned in (False, True):
        across = (room[1], room[0]) if turned else (room[0], room[1])
        counts = [_count(size[0], across[0]), _count(size[1], across[1]), _count(size[2], room[2])]
        parts = counts[0] * counts[1] * counts[2]
        if best is None or parts < best[0]:
            best = (parts, turned, counts, (across[0], across[1], room[2]))
    parts, turned, counts, part_room = best
    planes = []
    for axis, n, length in zip(AXES, counts, size):
        if n > 1:
            planes.append({"axis": axis, "offsets_mm": [length * k / n for k in range(1, n)]})
    return {
        "counts": counts,
        "parts": parts,
        "cuts": sum(n - 1 for n in counts),
        "turned": turned,
        "fits": parts == 1,
        "room_mm": [round(v, 3) for v in part_room],
        "part_mm": [round(length / n, 3) for length, n in zip(size, counts)],
        "build_mm": [round(v, 3) for v in build],
        "planes": planes,
    }


def groups(lows, highs, tolerance: float | None = None) -> list[list[int]]:
    """
    Which pieces are one part: those whose boxes (`lows`, `highs`, one row each)
    touch or overlap, directly or through others. Returns lists of piece numbers,
    each in order, the lists in order of their first piece.
    """
    lows = np.asarray(lows, dtype=np.float64).reshape(-1, 3)
    highs = np.asarray(highs, dtype=np.float64).reshape(-1, 3)
    count = len(lows)
    if not count:
        return []
    if tolerance is None:
        size = float(np.max(highs.max(axis=0) - lows.min(axis=0)))
        tolerance = 1e-6 * max(size, 1.0)
    parent = list(range(count))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # Swept along x: only boxes that start before this one ends can touch it.
    order = np.argsort(lows[:, 0], kind="stable")
    sl, sh = lows[order], highs[order]
    for a in range(count):
        stop = int(np.searchsorted(sl[:, 0], sh[a, 0] + tolerance, side="right"))
        if stop <= a + 1:
            continue
        rest = slice(a + 1, stop)
        touch = np.all(sl[rest] <= sh[a] + tolerance, axis=1) & np.all(sl[a] <= sh[rest] + tolerance, axis=1)
        for b in np.flatnonzero(touch) + a + 1:
            ra, rb = root(int(order[a])), root(int(order[b]))
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    members = {}
    for i in range(count):
        members.setdefault(root(i), []).append(i)
    return sorted(members.values(), key=lambda g: g[0])


def pack(footprints, bed_mm, spacing_mm: float = SPACING_MM) -> dict:
    """
    Lay parts of `footprints` ((width, depth) each, in mm) on plates of `bed_mm`
    (width, depth), `spacing_mm` apart and half that from the plate's edges. A part
    that fits the plate but not with the spacing round it takes the plate's whole
    width (or depth), so nothing lies beside it.

    Returns {"plates": how many, "placed": [{"plate", "x", "y", "turned"}] one per
    part, in their order, x and y the part's nearest corner on its plate (from the
    plate's own nearest corner), "too_big": [part numbers that fit no way round]}.
    Each plate's parts are centred on it as a block.
    """
    bed = [float(v) for v in list(bed_mm)[:2]]
    if len(bed) != 2 or not all(math.isfinite(v) and v > 0 for v in bed):
        raise FitError(i18n.t(NO_PRINTER), code=NO_PRINTER)
    gap = max(0.0, float(spacing_mm))
    slack = 1e-6 * max(bed)

    def cell(a, b):
        """The room a part a x b takes this way round: (width, depth, a, b), or None if it does not fit."""
        if a > bed[0] + slack or b > bed[1] + slack:
            return None
        return (min(a + gap, bed[0]), min(b + gap, bed[1]), a, b)

    items, too_big = [], []
    for index, (w, d) in enumerate(footprints):
        w, d = float(w), float(d)
        flat = (max(w, d), min(w, d))          # wider than deep: rows stay shallow
        ways = [c for c in (cell(*flat), cell(*flat[::-1])) if c is not None]
        if not ways:
            too_big.append(index)
            continue
        items.append((index, ways[0], cell(ways[0][3], ways[0][2]), (w, d)))
    # Deepest first (first-fit decreasing height), then widest, then their order.
    items.sort(key=lambda it: (-it[1][1], -it[1][0], it[0]))
    plates = []                                   # each: {"used": depth used, "shelves": [[y, depth, x used]]}
    placed = {}
    for index, way, other, own in items:
        spot = None
        for p, plate in enumerate(plates):
            for shelf in plate["shelves"]:
                for c in (way, other):
                    if c is not None and shelf[2] + c[0] <= bed[0] + slack and c[1] <= shelf[1] + slack:
                        spot = (p, shelf, c)
                        break
                if spot:
                    break
            if spot:
                break
        if spot is None:
            depth = way[1]
            for p, plate in enumerate(plates):
                if plate["used"] + depth <= bed[1] + slack:
                    shelf = [plate["used"], depth, 0.0]
                    plate["shelves"].append(shelf)
                    plate["used"] += depth
                    spot = (p, shelf, way)
                    break
            if spot is None:
                plates.append({"used": depth, "shelves": [[0.0, depth, 0.0]]})
                spot = (len(plates) - 1, plates[-1]["shelves"][0], way)
        p, shelf, (cw, cd, a, b) = spot
        turned = abs(a - own[0]) > 1e-12 or abs(b - own[1]) > 1e-12
        placed[index] = {"plate": p, "x": shelf[2] + (cw - a) / 2, "y": shelf[0] + (cd - b) / 2,
                         "turned": bool(turned)}
        shelf[2] += cw
    # Centre each plate's block of parts on the plate.
    for p, plate in enumerate(plates):
        wide = max((s[2] for s in plate["shelves"]), default=0.0)
        dx, dy = (bed[0] - wide) / 2, (bed[1] - plate["used"]) / 2
        for spot in placed.values():
            if spot["plate"] == p:
                spot["x"] += dx
                spot["y"] += dy
    return {"plates": len(plates), "placed": [placed.get(i) for i in range(len(footprints))], "too_big": too_big}
