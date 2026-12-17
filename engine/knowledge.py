"""
What is known about printing materials: the kinds of filament and resin, real products
from their makers, and how two or more of them compare.

The data is plain JSON in `engine/data/knowledge`, meant to be corrected by hand:

* `fields.json`: the one list of fields every product uses, each with its unit, whether
  it comes from a test, and the sensible range its values lie in.
* `types.json`: the kinds of material (PLA, TPU 95A, castable resin, ...) with what a
  person reads about each. Its text holds no figures: those come from the products.
* `makers.json`: the makers.
* `products/<maker>.json`: products, each with its sources and its figures.

A figure is never alone. It names its source (address, version, date checked), and a
test result names its test, and what was tested: a printed bar or a moulded one, lying
flat or standing up, annealed or not. Two figures may be compared only when all of that
is the same. A 60 °C from one test and a 60 °C from another are not the same fact, and
`compare` says so instead of lining them up. What nobody published stays absent.

`python -m engine.knowledge` prints what is wrong with the data and what it covers.
"""
from __future__ import annotations

import datetime
import functools
import glob
import json
import os
import re

from engine.runtime import resource_path

MAX_COMPARED = 8
FORMS = ("filament", "resin")
# What was tested. Printed parts are weaker than moulded ones of the same plastic.
SPECIMENS = ("printed", "moulded", "cast", "raw filament", "resin, cured")
# How a printed bar lay on the plate: flat, on its long edge, or standing (across the layers).
DIRECTIONS = ("flat", "on edge", "upright")
STATES = ("as printed", "annealed", "dry", "conditioned", "post-cured", "not post-cured")
# Where a figure was read, best first.
SOURCE_KINDS = ("maker sheet", "maker page", "copy of maker sheet")
FIGURE_KEYS = {"field", "value", "min", "max", "pm", "text", "test", "specimen", "direction", "state",
               "load", "cond", "as_given", "source", "note"}
PRODUCT_KEYS = {"id", "name", "type", "sources", "figures", "note", "discontinued"}
SOURCE_KEYS = {"url", "title", "kind", "version", "checked"}
MAX_TEXT = 220
TYPE_LISTS = ("good_for", "avoid_for", "benefits", "drawbacks", "how_to_print", "safety")
# A measured figure in the guide's text: those belong to the products, with a source.
FIGURE_IN_TEXT = re.compile(r"\d\s*(?:°|%|MPa|GPa|kJ|mm\b|µm|nm\b|hours?\b|g/cm)")
# TPU is sorted into kinds by its Shore A hardness: kind -> (softest, hardest).
TPU_HARDNESS = {"tpu-95a": (93, 97), "tpu-90a": (88, 92), "tpu-85a": (82, 87), "tpu-75a": (70, 81),
                "tpu-soft": (10, 69)}


def _read(*parts):
    with open(resource_path("engine", "data", "knowledge", *parts), "r", encoding="utf-8") as f:
        return json.load(f)


@functools.lru_cache(maxsize=1)
def load() -> dict:
    """The whole knowledge base, read once. Treat it as read-only."""
    fields, types, makers = _read("fields.json"), _read("types.json"), _read("makers.json")
    products = []
    folder = resource_path("engine", "data", "knowledge", "products")
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        data = _read("products", os.path.basename(path))
        products += [dict(p, maker=data["maker"]) for p in data["products"]]
    kinds = {t["id"]: t for t in types["types"]}
    for p in products:
        p["form"] = (kinds.get(p.get("type")) or {}).get("form", "filament")
    return {"groups": fields["groups"], "fields": fields["fields"], "types": types["types"],
            "guides": types.get("guides", {}), "makers": makers["makers"], "products": products}


def test_family(test) -> str:
    """
    The test a figure was measured by, without its edition or part: "ISO 527-2/1A/50" and
    "ISO 527" are one test, "ASTM D638" another. "" when the maker names none.
    """
    text = re.sub(r"\s+", " ", str(test or "")).strip().upper()
    if not text:
        return ""
    m = re.search(r"\bISO\s*([0-9]{2,6})", text)
    if m:
        return f"ISO {m.group(1)}"
    m = re.search(r"\b(?:ASTM)?\s*([DEF])\s*-?\s*([0-9]{2,5})\b", text)
    if m:
        return f"ASTM {m.group(1)}{m.group(2)}"
    m = re.search(r"\b(DIN|IEC|UL|GB/T|JIS|EN)\s*([A-Z]?\s*[0-9]+)", text)
    if m:
        return f"{m.group(1)} {m.group(2).replace(' ', '')}"
    return text


def conditions(figure: dict) -> tuple:
    """Everything that must be the same before two test results may be compared."""
    return (test_family(figure.get("test")), figure.get("specimen") or "", figure.get("direction") or "",
            figure.get("state") or "", figure.get("load") or "")


# ---------------------------------------------------------------------------- checks
def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _figure_problems(fig: dict, fields: dict, sources: dict, form: str, metal: bool = False) -> list[str]:
    field = fields.get(fig.get("field"))
    if field is None:
        return [f"unknown field {fig.get('field')!r}"]
    out = []
    extra = set(fig) - FIGURE_KEYS
    if extra:
        out.append(f"unknown keys {sorted(extra)}")
    if form not in field["forms"]:
        out.append(f"the field is not for a {form}")
    if fig.get("source") not in sources:
        out.append("no source")
    for key, allowed in (("specimen", SPECIMENS), ("direction", DIRECTIONS), ("state", STATES)):
        if key in fig and fig[key] not in allowed:
            out.append(f"{key} {fig[key]!r} is not one of {allowed}")
    if field["kind"] == "number":
        given = [fig[k] for k in ("value", "min", "max") if k in fig]
        if not given or "text" in fig:
            out.append("needs a value, or a min and max")
        if any(not _number(v) for v in given + [fig[k] for k in ("pm",) if k in fig]):
            out.append("a value is not a number")
        else:
            if "value" in fig and ("min" in fig or "max" in fig):
                out.append("has both a value and a range")
            if "min" in fig and "max" in fig and fig["min"] >= fig["max"]:
                out.append("min is not below max")
            if field["key"] == "wavelength" and "value" not in fig and len(given) == 1:
                # One end alone would be read as that one colour of light, and turn good printers down.
                out.append("needs both ends of the range, or one value")
            # The limits catch slips in plastics. Filament baked into steel has its own, where it needs them.
            top = field.get("max_metal", field["max"]) if metal else field["max"]
            for v in given:
                if not field["min"] <= v <= top:
                    out.append(f"{v} {field.get('unit', '')} is outside {field['min']}–{top}")
    else:
        text = fig.get("text")
        if not isinstance(text, str) or not text.strip():
            out.append("needs text")
        elif field["kind"] == "choice" and text not in field["choices"]:
            out.append(f"{text!r} is not one of {field['choices']}")
        elif len(text) > MAX_TEXT:
            out.append(f"text is longer than {MAX_TEXT} characters")
        if any(k in fig for k in ("value", "min", "max", "pm")):
            out.append("a text field has a number")
    return out


def problems(data: dict | None = None, today: datetime.date | None = None) -> list[str]:
    """Everything wrong with the data, in words; an empty list when it is sound."""
    data = data or load()
    today = today or datetime.date.today()
    out = []
    fields = {f["key"]: f for f in data["fields"]}
    types = {t["id"]: t for t in data["types"]}
    groups = {g[0] for g in data["groups"]}
    makers = {m["id"] for m in data["makers"]}
    for name, listed, key in (("field", data["fields"], "key"), ("type", data["types"], "id"),
                              ("maker", data["makers"], "id"), ("product", data["products"], "id")):
        seen = set()
        for item in listed:
            if item[key] in seen:
                out.append(f"{name} {item[key]} is listed twice")
            seen.add(item[key])
    for f in data["fields"]:
        if f["group"] not in groups:
            out.append(f"field {f['key']}: unknown group {f['group']}")
    guides = data.get("guides", {})
    made = {p.get("type") for p in data["products"]}
    for t in data["types"]:
        if t.get("form") not in FORMS:
            out.append(f"type {t['id']}: unknown form {t.get('form')!r}")
        if not str(t.get("summary") or "").strip():
            out.append(f"type {t['id']}: no summary")
        for name in TYPE_LISTS:
            if not t.get(name) and name != "safety":
                out.append(f"type {t['id']}: {name} is empty")
        for text in [t.get("summary") or "", *(x for name in TYPE_LISTS for x in t.get(name) or [])]:
            if FIGURE_IN_TEXT.search(text):
                out.append(f"type {t['id']}: a figure in the text: {text!r}")
        for s in t.get("sources") or []:
            if s not in guides:
                out.append(f"type {t['id']}: unknown guide {s!r}")
        if not t.get("sources") and t["id"] not in made:
            out.append(f"type {t['id']}: no source and no product")
    for p in data["products"]:
        at = f"{p.get('maker')}/{p.get('id')}"
        extra = set(p) - PRODUCT_KEYS - {"maker", "form"}
        if extra:
            out.append(f"{at}: unknown keys {sorted(extra)}")
        if p.get("maker") not in makers:
            out.append(f"{at}: unknown maker")
        if p.get("type") not in types:
            out.append(f"{at}: unknown type {p.get('type')!r}")
            continue
        sources = p.get("sources") or {}
        for key, s in sources.items():
            if set(s) - SOURCE_KEYS:
                out.append(f"{at}: source {key} has unknown keys {sorted(set(s) - SOURCE_KEYS)}")
            if not str(s.get("url", "")).startswith("https://") and not str(s.get("url", "")).startswith("http://"):
                out.append(f"{at}: source {key} has no address")
            if s.get("kind") not in SOURCE_KINDS:
                out.append(f"{at}: source {key} has kind {s.get('kind')!r}")
            try:
                if datetime.date.fromisoformat(s.get("checked", "")) > today:
                    out.append(f"{at}: source {key} was checked in the future")
            except (TypeError, ValueError):
                out.append(f"{at}: source {key} has no date checked")
        if not p.get("figures"):
            out.append(f"{at}: no figures")
        seen = set()
        for fig in p.get("figures") or []:
            for what in _figure_problems(fig, fields, sources, types[p["type"]]["form"], p["type"] == "metal-sinter"):
                out.append(f"{at}: {fig.get('field')}: {what}")
            same = (fig.get("field"), fig.get("source"), *conditions(fig), fig.get("cond") or "")
            if same in seen:
                out.append(f"{at}: {fig.get('field')}: given twice for the same test and source")
            seen.add(same)
        bounds = TPU_HARDNESS.get(p["type"])
        shore = [f["value"] for f in p.get("figures") or [] if f.get("field") == "shore_a" and "value" in f]
        if bounds and shore and not any(bounds[0] <= v <= bounds[1] for v in shore):
            out.append(f"{at}: Shore {shore[0]}A does not belong in {p['type']}")
    return out


# ---------------------------------------------------------------------------- comparing
def product(product_id: str, data: dict | None = None) -> dict | None:
    wanted = str(product_id or "").strip().lower()
    return next((p for p in (data or load())["products"] if p["id"] == wanted), None)


def _middle(fig: dict) -> float | None:
    if "value" in fig:
        return float(fig["value"])
    ends = [float(fig[k]) for k in ("min", "max") if k in fig]
    return sum(ends) / len(ends) if ends else None


def _wording(key: tuple) -> str:
    test, specimen, direction, state, load_ = key
    return ", ".join(v for v in (test or "test not named", specimen, direction, state, load_) if v)


def _row(field: dict, chosen: list[dict]) -> dict | None:
    """One line of the comparison, or None when no product has anything for it."""
    figures = [[f for f in p["figures"] if f["field"] == field["key"]] for p in chosen]
    if not any(figures):
        return None
    row = {"field": field["key"], "shared": "", "note": "", "cells": []}
    tested = bool(field.get("test"))
    common = None
    if tested:
        # The test most of these products share. A figure with no test named is shared with nobody.
        groups: dict = {}
        for i, figs in enumerate(figures):
            for f in figs:
                if test_family(f.get("test")):
                    groups.setdefault(conditions(f), set()).add(i)
        if groups:
            common = min(groups, key=lambda k: (-len(groups[k]), k))
            if len(groups[common]) < 2:
                common = None
    for figs in figures:
        if not figs:
            row["cells"].append({"state": "unknown", "figures": []})
            continue
        first = [f for f in figs if common is not None and conditions(f) == common
                 and test_family(f.get("test"))]
        rest = [f for f in figs if f not in first]
        state = "ok" if not tested or first else "different"
        row["cells"].append({"state": state, "figures": first + rest})
    if common is not None:
        row["shared"] = _wording(common)
    lined = [(i, _middle(c["figures"][0])) for i, c in enumerate(row["cells"])
             if c["state"] == "ok" and c["figures"] and field["kind"] == "number"]
    lined = [(i, v) for i, v in lined if v is not None]
    if field.get("rank") and len(lined) >= 2:
        top = max(v for _, v in lined)
        if any(v < top for _, v in lined):
            for i, v in lined:
                if v == top:
                    row["cells"][i]["highest"] = True
    have = sum(1 for c in row["cells"] if c["figures"])
    if tested and have >= 2 and common is None:
        row["note"] = "Each was tested in its own way, so these figures cannot be compared."
    elif tested and any(c["state"] == "different" for c in row["cells"]):
        row["note"] = "The marked figures come from another test. Do not compare them with the rest."
    return row


def compare(product_ids, data: dict | None = None) -> dict:
    """
    Products side by side: a row for every field at least one of them has. A cell is `ok`
    (may be compared with the other `ok` cells of its row), `different` (measured another
    way) or `unknown` (nobody published it, or it was not found). `highest` marks the top
    figure among the `ok` ones; whether higher is better is for the person to say.
    """
    data = data or load()
    ids = list(dict.fromkeys(str(i or "").strip().lower() for i in product_ids or []))
    chosen = [p for p in (product(i, data) for i in ids) if p]
    missing = [i for i in ids if product(i, data) is None]
    if missing:
        return {"success": False, "error": f"Not in the materials list: {', '.join(missing)}."}
    if len(chosen) < 2:
        return {"success": False, "error": "Choose at least two products to compare."}
    if len(chosen) > MAX_COMPARED:
        return {"success": False, "error": f"Compare up to {MAX_COMPARED} products at a time."}
    makers = {m["id"]: m["name"] for m in data["makers"]}
    rows = [r for r in (_row(f, chosen) for f in data["fields"]) if r]
    return {"success": True, "rows": rows,
            "products": [{"id": p["id"], "name": p["name"], "maker": makers[p["maker"]], "type": p["type"],
                          "form": p["form"], "sources": p["sources"]} for p in chosen],
            "mixed": len({p["form"] for p in chosen}) > 1}


def typical(type_id: str, data: dict | None = None) -> list[dict]:
    """
    The spread of the figures we hold for one kind of material, per field and per test, so
    the guide never states a number of its own: [{"field", "test", "low", "high", "products"}].
    Only where at least two products were measured the same way.
    """
    data = data or load()
    fields = {f["key"]: f for f in data["fields"]}
    found: dict = {}
    for p in data["products"]:
        if p["type"] != type_id:
            continue
        for f in p["figures"]:
            field = fields[f["field"]]
            if field["kind"] != "number" or (field.get("test") and not test_family(f.get("test"))):
                continue
            key = (f["field"], conditions(f) if field.get("test") else None)
            ends = [f[k] for k in ("value", "min", "max") if k in f]
            found.setdefault(key, {}).setdefault(p["id"], []).extend(ends)
    out = []
    best: dict = {}
    for (name, cond), held in found.items():
        if len(held) >= 2 and len(held) > len(best.get(name, (None, {}))[1]):
            best[name] = (cond, held)
    for f in data["fields"]:
        if f["key"] in best:
            cond, held = best[f["key"]]
            values = [v for vs in held.values() for v in vs]
            out.append({"field": f["key"], "test": _wording(cond) if cond else "", "low": min(values),
                        "high": max(values), "products": len(held)})
    return out


def source_urls(data: dict | None = None) -> set[str]:
    """Every address the knowledge base names: the only ones its links may open."""
    data = data or load()
    return ({g["url"] for g in data["guides"].values()} | {m["site"] for m in data["makers"]}
            | {s["url"] for p in data["products"] for s in p["sources"].values()})


def library() -> dict:
    """Everything the Materials window shows, with each kind's spread of figures."""
    data = load()
    spread: dict = {}
    for t in data["types"]:
        spread[t["id"]] = typical(t["id"], data)
    return {"success": True, **data, "typical": spread, "coverage": coverage(data), "max_compared": MAX_COMPARED}


def search(text: str = "", form: str = "", type_id: str = "", maker: str = "", data: dict | None = None) -> list[dict]:
    """
    Products whose maker, name or kind holds every word asked for. A word is matched
    against the kind's other names too, so "nylon" finds PA6 and "ultem" finds PEI.
    """
    data = data or load()
    types = {t["id"]: t for t in data["types"]}
    makers = {m["id"]: m["name"] for m in data["makers"]}
    words = str(text or "").lower().split()
    out = []
    for p in data["products"]:
        t = types[p["type"]]
        if (form and t["form"] != form) or (type_id and t["id"] != type_id) or (maker and p["maker"] != maker):
            continue
        hay = " ".join([makers[p["maker"]], p["name"], t["name"], t["family"], *t.get("also", [])]).lower()
        if all(w in hay for w in words):
            out.append(p)
    return out


def find(text: str = "", form: str = "", maker: str = "", most: int = 60, data: dict | None = None) -> dict:
    """
    The guide for an assistant, by id: with nothing asked, the kinds and the makers; with a
    search, a form or a maker, the kinds and the products that match.
    """
    data = data or load()
    makers = {m["id"]: m["name"] for m in data["makers"]}
    form, maker = str(form or "").strip().lower(), str(maker or "").strip().lower()
    if form not in ("", "filament", "resin"):
        return {"success": False, "error": "form is filament or resin, or empty for both."}
    maker_id = next((i for i, name in makers.items() if maker and maker in (i, name.lower())), "")
    if maker and not maker_id:
        return {"success": False, "error": f"No maker called {maker}. Makers: {', '.join(makers.values())}."}
    words = str(text or "").lower().split()
    kinds = [t for t in data["types"] if (not form or t["form"] == form) and all(
        w in " ".join([t["name"], t["family"], *t.get("also", []), t.get("summary", ""), *t.get("good_for", [])]).lower()
        for w in words)]
    found = search(text, form, maker=maker_id, data=data) if words or form or maker_id else []
    out = {"success": True, "kinds": [f"{t['id']} = {t['name']} ({t['family']})" for t in kinds] if not maker_id else [],
           "products": [f"{p['id']} = {makers[p['maker']]} {p['name']} (kind {p['type']})" for p in found[:most]],
           "products_found": len(found)}
    if not words and not form and not maker_id:
        used = {p["maker"] for p in data["products"]}
        out["makers"] = [name for i, name in makers.items() if i in used]
        out["hint"] = "Search for a kind or a product, such as 'tpu' or 'prusa petg', to get product ids, or for a use, such as 'outdoor', to get kinds."
    if len(found) > most:
        out["more"] = f"{len(found) - most} more; search more narrowly"
    return out


def details(material_id: str, data: dict | None = None) -> dict:
    """One kind (its guide text, usual figures and products) or one product (every figure and its source)."""
    data = data or load()
    wanted = str(material_id or "").strip().lower()
    kind = next((t for t in data["types"] if t["id"] == wanted), None)
    if kind:
        return {"success": True, "kind": dict(kind, sources=[data["guides"][s] for s in kind.get("sources", [])]),
                "typical": typical(wanted, data), "products": [p["id"] for p in data["products"] if p["type"] == wanted]}
    found = product(wanted, data)
    if found:
        units = {f["key"]: f["unit"] for f in data["fields"] if f.get("unit")}
        return {"success": True, "product": found,
                "units": {f["field"]: units[f["field"]] for f in found["figures"] if f["field"] in units}}
    return {"success": False, "error": f"Not in the materials list: {wanted or 'nothing given'}. find_materials gives the ids."}


def coverage(data: dict | None = None) -> dict:
    """How much the knowledge base holds, and which kinds have no product or only one maker."""
    data = data or load()
    by_type: dict = {t["id"]: set() for t in data["types"]}
    for p in data["products"]:
        by_type.setdefault(p["type"], set()).add(p["maker"])
    return {"products": len(data["products"]),
            "filaments": sum(p["form"] == "filament" for p in data["products"]),
            "resins": sum(p["form"] == "resin" for p in data["products"]),
            "makers": len({p["maker"] for p in data["products"]}), "types": len(data["types"]),
            "figures": sum(len(p["figures"]) for p in data["products"]),
            "types_without_products": [t for t, m in by_type.items() if not m],
            "types_with_one_maker": [t for t, m in by_type.items() if len(m) == 1]}


def main() -> int:
    wrong = problems()
    for line in wrong:
        print(line)
    print(json.dumps(coverage(), indent=1))
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
