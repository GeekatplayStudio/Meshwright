"""
Cut recipes (docs/design/PART_CUTTING.md): drawn cuts and their joints as a small open JSON file,
without the model, to use again on the same model or on another like it.

Everything in the file is in millimetres, in the model's own axes, next to the box the model
filled. Opened on another model, each cut goes to the same place in that model's box: exactly
where it was on the same model (moved or repaired), larger or smaller on one that was resized, and
by its share of the width, depth and height on a different one, where the person has to look at it.
Nothing here knows the window or the service.
"""
from __future__ import annotations

import json

import numpy as np

from engine import i18n

FORMAT = "meshwright-cuts"
VERSION = 1
MAX_BYTES = 4_000_000            # 24 cuts of 60 points are under 100 KB

SAME = 0.005                     # a size this near is the same: a repair or a cleaned-up base moves it a little
ALIKE = 0.02                     # the three ratios this near each other: the same shape, resized
SIZES = ("u", "v", "width_mm", "thick_mm", "diameter_mm", "depth_mm")    # of a joint placed by hand; its gap stays


class RecipeError(ValueError):
    """The file cannot be used; the message says why and what to do."""


def box_of(points, unit: float) -> np.ndarray:
    """The lowest and highest corner of a model, in mm."""
    points = np.asarray(points, dtype=np.float64)
    return np.stack([points.min(axis=0), points.max(axis=0)]) * unit


# ---------------------------------------------------------------------- to a file
def _numbers(values, places: int) -> list:
    return [round(float(x), places) + 0.0 for x in values]


def written(cuts, box, unit: float, *, name: str = "", app: str = "") -> dict:
    """
    The recipe of `cuts`, as engine/draw_service._drawn checked them (with "use": False on one left
    unticked), drawn on a model that fills `box` (mm), `unit` mm to one of its units.
    """
    out = []
    for c in cuts:
        row = {"name": c["name"], "scope": c["scope"]}
        if c["normal"] is not None:
            row["normal"] = _numbers(c["normal"], 8)
        if c["at"] is not None:
            row["at"] = _numbers(np.asarray(c["at"]) * unit, 5)
        if c.get("loop"):
            row["loop"] = [_numbers(p, 5) for p in np.asarray(c["loop"], dtype=np.float64) * unit]
        row["joint"] = json.loads(json.dumps(c["joint"]))
        if c.get("use") is False:
            row["use"] = False
        out.append(row)
    return {"format": FORMAT, "version": VERSION, "app": app, "unit": "mm",
            "model": {"name": name, "min": _numbers(box[0], 5), "max": _numbers(box[1], 5)}, "cuts": out}


# ---------------------------------------------------------------------- from a file
def read(text: str) -> dict:
    """A recipe from the text of a file, checked as far as its own frame goes; the cuts are checked as any are."""
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        doc = None
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise RecipeError(i18n.t("engine.cut_recipe.not_cuts"))
    version = doc.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise RecipeError(i18n.t("engine.cut_recipe.damaged"))
    if version > VERSION:
        raise RecipeError(i18n.t("engine.cut_recipe.newer"))
    model, cuts = doc.get("model"), doc.get("cuts")
    try:
        box = np.array([model["min"], model["max"]], dtype=np.float64)
        good = box.shape == (2, 3) and np.isfinite(box).all() and (box[1] >= box[0]).all() and (box[1] > box[0]).any()
    except (TypeError, KeyError, ValueError, OverflowError):
        good = False
    if not good or not isinstance(cuts, list) or not cuts or not all(isinstance(c, dict) for c in cuts):
        raise RecipeError(i18n.t("engine.cut_recipe.damaged"))
    return {"box": box, "name": str(model.get("name") or "")[:120], "cuts": cuts}


def fitted(recipe: dict, box, unit: float) -> dict:
    """
    The cuts of `recipe` for a model that fills `box` (mm), in its own units. `fit` says how they were
    placed: "same", "scaled" (the same shape at another size) or "other" (a different shape);
    `scale`, how many times as large; `turned`, whether it looks like the same model stood another way.
    """
    was, now = recipe["box"], np.asarray(box, dtype=np.float64)
    old, new = was[1] - was[0], now[1] - now[0]
    flat = old <= 1e-9 * old.max()                       # a sheet: no size to compare that way
    ratio = np.where(flat, 1.0, new / np.where(flat, 1.0, old))
    if (np.abs(new - old) <= np.maximum(SAME * old, 0.05)).all():
        ratio, fit = np.ones(3), "same"
    elif ratio.min() > 0 and ratio.max() / ratio.min() <= 1 + ALIKE:
        ratio, fit = np.full(3, float(np.cbrt(np.prod(ratio)))), "scaled"
    else:
        ratio, fit = np.maximum(ratio, 1e-6), "other"
    size = float(np.cbrt(np.prod(ratio)))
    # The same proportions, but not the same way round.
    a, b = old / old.max(), new / max(new.max(), 1e-12)
    turned = fit == "other" and bool((np.abs(np.sort(a) - np.sort(b)) <= ALIKE).all() and (np.abs(a - b) > ALIKE).any())
    middle_was, middle_now = was.mean(axis=0), now.mean(axis=0)
    # On the same model, only how far it was moved: not at all where either side of it is where it was, so
    # a shaving off the base moves no cut, and not even a rounding is added.
    ends = now - was
    shift = np.where((np.abs(ends) <= 0.01).any(axis=0), 0.0, middle_now - middle_was)

    def place(points):
        points = np.asarray(points, dtype=np.float64)
        return (points + shift if fit == "same" else middle_now + (points - middle_was) * ratio) / unit

    def placed(given, wrong):
        try:
            points = np.asarray(given, dtype=np.float64)
            if points.shape[-1:] != (3,) or not np.isfinite(points).all():
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            raise RecipeError(wrong) from None
        return place(points).tolist()

    cuts = []
    for k, c in enumerate(recipe["cuts"]):
        wrong = i18n.t("engine.cut_recipe.cut_damaged", n=k + 1)
        row = {"id": f"c{k + 1}", "name": c.get("name"), "scope": c.get("scope")}
        if c.get("normal") is not None:
            try:
                n = np.asarray(c["normal"], dtype=np.float64)
                if n.shape != (3,):
                    raise ValueError
                n = n / ratio                            # a plane's normal turns the other way
                long = float(np.linalg.norm(n))
                if not np.isfinite(long) or long <= 0:
                    raise ValueError
            except (TypeError, ValueError, OverflowError):
                raise RecipeError(wrong) from None
            row["normal"] = (n / long).tolist()
        if c.get("at") is not None:
            row["at"] = placed(c["at"], wrong)
        if c.get("loop") is not None:
            row["loop"] = placed(c["loop"], wrong)
        joint = c.get("joint")
        if fit != "same" and isinstance(joint, dict) and isinstance(joint.get("items"), list):
            joint = dict(joint, items=[
                {key: value * size if key in SIZES and isinstance(value, (int, float)) and abs(value) <= 1e6 else value
                 for key, value in item.items()} if isinstance(item, dict) else item for item in joint["items"]])
        row["joint"] = joint
        row["use"] = c.get("use") is not False
        cuts.append(row)
    return {"cuts": cuts, "fit": fit, "scale": size, "turned": turned}


def said(found: dict, hand: bool) -> list:
    """What to tell the person about how the cuts were placed. `hand`: some joints were placed by hand."""
    if found["fit"] == "same":
        return []
    if found["turned"]:
        return [i18n.t("engine.cut_recipe.turned")]
    if found["fit"] == "scaled":
        percent = found["scale"] * 100
        if 99.5 <= percent <= 100.5:
            said = i18n.t("engine.cut_recipe.scaled_almost")
        elif percent >= 1:
            share = f"{percent:.0f}%" if i18n.language() == "en" else i18n.percent(percent, 0)
            said = i18n.t("engine.cut_recipe.scaled_share", share=share)
        else:
            said = i18n.t("engine.cut_recipe.scaled_tiny")
        return [said + (i18n.t("engine.cut_recipe.hand_resized") if hand else "")]
    return [i18n.t("engine.cut_recipe.other_shape")]
