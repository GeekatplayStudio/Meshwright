"""
What cutting a model into parts saves in supports: the whole as it stands, against each
part laid its own best way up.

Both sides are measured by the code that already answers "what needs supports, standing
this way" (engine/overhang.py) and "which way up" (engine/orient_print.py), so the figure
here agrees with the Stand for printing card. The whole is measured standing as it is now
(+Z up). Each part is stood the way Stand for printing puts first, which weighs more
than supports, so a part may have a way up that needs still less.

The number is the **space under overhangs**: the area that overhangs, seen from above,
times how high it is above the plate (overhang.measure's support_volume_mm3). It over-counts
supports that land on the model below and knows nothing of a slicer's own settings, so it
is a way to compare one arrangement with another and never a figure to buy filament or
resin by. The note says so every time.

Nothing here changes what it is given, and nothing here imports the window.
"""
from __future__ import annotations

import math

import numpy as np

from engine import i18n
from engine import orient_print as OP
from engine import overhang as OH
from engine.flow import Cancelled

TECHNOLOGIES = ("fdm", "resin")
# A whole model needing less than this (cm3) needs almost no support: one small overhang. A
# percentage of that says little (0.2 cm3 down to 0.1 reads as "50% saved" and saves nothing
# anyone would notice), so no percentage is given.
NEAR_NONE_CM3 = 0.5
# Turning the whole model without a cut is worth a word when it leaves at most this share.
TURN_HELPS = 0.9
# A part whose longest side is under this (mm), or with no area, is not stood another way:
# there is nothing to find, and a handful of faces has no hull to lay on the plate.
TINY_PART_MM = 1.0
# More parts than this is a mistake in the list, not a model: refused in words.
MAX_PARTS = 200


class SavingsError(ValueError):
    """What was asked cannot be measured; the message says what to change."""


def _mesh(raw, what: str):
    """A trimesh of (vertices, faces) as given, copied, so nothing of the caller's is touched."""
    import trimesh

    try:
        vertices, faces = raw
        vertices = np.array(vertices, dtype=np.float64).reshape(-1, 3)
        faces = np.array(faces, dtype=np.int64).reshape(-1, 3)
    except (TypeError, ValueError):
        raise SavingsError(i18n.t("engine.cut_savings.not_lists", what=what))
    if len(faces) and (faces.min() < 0 or faces.max() >= len(vertices)):
        raise SavingsError(i18n.t("engine.cut_savings.bad_corner", what=what))
    return trimesh.Trimesh(vertices, faces, process=False)


def _open(mesh) -> bool:
    """True when the part is not a closed solid (edges not shared by two faces)."""
    import trimesh

    try:
        whole = trimesh.Trimesh(mesh.vertices, mesh.faces, process=True)    # corners at one place are one
        return not whole.is_watertight
    except Exception:                          # noqa: BLE001 - cannot tell: do not say it is open
        return False


def _lying(mesh, threshold: float, mm: float) -> dict:
    """A part measured as it lies, for one too small or too flat to stand another way."""
    if not len(mesh.faces):
        return {"support_volume_mm3": 0.0, "height_mm": 0.0}
    return OH.measure(mesh, (0, 0, 1), threshold, mm, islands=False)


def _best_way(mesh, technology: str, threshold: float, mm: float):
    """(its measurement, whether it was stood another way) for one part: the way Stand for
    printing puts first. A part too small, or too flat or broken to find a way for, lies as it is."""
    extent = np.ptp(np.asarray(mesh.vertices, dtype=np.float64), axis=0) * mm if len(mesh.vertices) else np.zeros(3)
    if len(mesh.faces) < 4 or not np.isfinite(extent).all() or float(extent.max()) < TINY_PART_MM:
        return _lying(mesh, threshold, mm), False
    try:
        found = OP.best(mesh, technology, threshold, mm)
    except Exception:                          # noqa: BLE001 - a flat or degenerate part: as it lies
        found = None
    if not found or not found["options"]:
        return _lying(mesh, threshold, mm), False
    return found["options"][0], True


def _words(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".") if abs(value) < 10 else f"{value:.1f}".rstrip("0").rstrip(".")
    return text if i18n.language() == "en" else text.replace(".", ",")


def measure(whole, parts, mm: float, technology: str, progress=None, stop=None) -> dict:
    """
    The supports of `whole` as it stands now against `parts`, each laid its own best way up.
    `whole` and each of `parts` are (vertices, faces) in model units; `mm` is millimetres in
    one unit; `technology` is "fdm" or "resin". Returns
    {"technology", "before": {"support_cm3", "height_mm"}, "after": {"support_cm3",
    "tallest_mm"}, "saved_percent", "note"}: cm3 and mm whatever the model's unit.
    `saved_percent` is None when the whole needs under NEAR_NONE_CM3, and negative when the
    parts need more. `progress(done, total)` is told how far it has got; `stop()` returning
    True gives up (engine.flow.Cancelled), checked before each part: one very large part
    cannot be stopped part way, since the search for its way up has no pause in it.
    A model whose parts are over orient_print.SAMPLE_FACES faces each is ranked the way
    Stand for printing ranks it, on an even sample of its faces, and the best ways measured
    on every face; no other reduction is made.
    """
    technology = str(technology or "").lower()
    if technology not in TECHNOLOGIES:
        raise SavingsError(i18n.t("engine.cut_savings.technology"))
    try:
        mm = float(mm)
    except (TypeError, ValueError):
        mm = float("nan")
    if not math.isfinite(mm) or mm <= 0:
        raise SavingsError(i18n.t("engine.cut_savings.unit"))
    parts = list(parts or [])
    if not parts:
        raise SavingsError(i18n.t("engine.cut_savings.no_parts"))
    if len(parts) > MAX_PARTS:
        raise SavingsError(i18n.t("engine.cut_savings.too_many", most=MAX_PARTS, count=len(parts)))

    def check():
        if stop is not None and stop():
            raise Cancelled()

    total = len(parts) + 1

    def told(done):
        if progress is not None:
            progress(done, total)

    check()
    whole_mesh = _mesh(whole, i18n.t("engine.cut_savings.the_model"))
    if not len(whole_mesh.faces):
        raise SavingsError(i18n.t("engine.cut_savings.no_surface"))
    threshold = OH.threshold_for(technology)
    here = OH.measure(whole_mesh, (0, 0, 1), threshold, mm, islands=False)
    before_mm3, before_height = here["support_volume_mm3"], here["height_mm"]
    # Turning the whole model, with no cut, may save much of it: said, so the cuts are not given
    # the credit for it.
    turned_mm3 = min(before_mm3, _best_way(whole_mesh, technology, threshold, mm)[0]["support_volume_mm3"])
    told(1)

    after_mm3, tallest = 0.0, 0.0
    lay, opened, sampled, empty = 0, 0, 0, 0
    for number, raw in enumerate(parts, start=1):
        check()
        part = _mesh(raw, i18n.t("engine.cut_savings.part_n", n=number))
        if not len(part.faces):
            empty += 1
            told(number + 1)
            continue
        if len(part.faces) > OP.SAMPLE_FACES:
            sampled += 1
        if _open(part):
            opened += 1
        found, stood = _best_way(part, technology, threshold, mm)
        lay += 0 if stood else 1
        after_mm3 += found["support_volume_mm3"]
        tallest = max(tallest, found["height_mm"])
        told(number + 1)

    before_cm3, after_cm3 = before_mm3 / 1000, after_mm3 / 1000
    saved = None if before_cm3 < NEAR_NONE_CM3 else int(round(100 * (before_cm3 - after_cm3) / before_cm3))
    notes = []
    if saved is None:
        notes.append(i18n.t("engine.cut_savings.near_none", least=_words(NEAR_NONE_CM3)))
        if after_cm3 > before_cm3:
            notes.append(i18n.t("engine.cut_savings.more", more=_words(after_cm3 - before_cm3)))
    elif saved < 0:
        notes.append(i18n.t("engine.cut_savings.worse", after=_words(after_cm3), before=_words(before_cm3),
                            more=_words(after_cm3 - before_cm3)))
    else:
        notes.append(i18n.t("engine.cut_savings.each_part", after=_words(after_cm3), before=_words(before_cm3)))
    if saved is not None and turned_mm3 <= TURN_HELPS * before_mm3:
        notes.append(i18n.t("engine.cut_savings.turned", turned=_words(turned_mm3 / 1000)))
    notes.append(i18n.t("engine.cut_savings.space"))
    if lay:
        notes.append(i18n.t("engine.cut_savings.lay", count=lay))
    if opened:
        notes.append(i18n.t("engine.cut_savings.opened", count=opened))
    if empty:
        notes.append(i18n.t("engine.cut_savings.empty", count=empty))
    if sampled:
        notes.append(i18n.t("engine.cut_savings.sampled"))
    return {
        "technology": technology,
        "before": {"support_cm3": round(before_cm3, 2), "height_mm": round(before_height, 1)},
        "after": {"support_cm3": round(after_cm3, 2), "tallest_mm": round(tallest, 1)},
        "saved_percent": saved,
        "note": " ".join(notes),
    }
