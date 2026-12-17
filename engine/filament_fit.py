"""
Which kinds of filament or resin suit a part, on one printer: "For my model" in the guide.

It is a check list, not a judge. The person says what the part is for. Plain rules
(`engine/data/knowledge/fit_rules.json`, meant to be read and corrected by hand) are held
against the makers' own figures (engine/knowledge.py) and what the printer can do
(`engine/data/printer_limits.json`, each fact with its source). Every product lands in one
of three groups, with the reasons: it fits, it fits with care, or it does not fit.

* Nothing is scored, weighed or ranked. Inside a group the order is the alphabet.
* Nothing is learned: the same answers give the same result on every PC.
* "Fits" is said only when every fact it rests on is known. A missing one means "with care",
  and the reason says what is missing.
* Nothing is chosen for the person, and nothing is set, sliced or sent.
"""
from __future__ import annotations

import functools
import json
import math

from engine import knowledge, printers
from engine.runtime import resource_path
from engine.validation import ValidationError

LEVELS = ("fits", "care", "no")             # from good to bad: the worst reason decides
HEAT_C = (30.0, 400.0)
# What a printer can do: key -> the numbers or the words it may have.
LIMITS = {
    "nozzle_max": (150.0, 600.0), "bed_max": (30.0, 300.0), "chamber_max": (30.0, 300.0), "wavelength": (340.0, 470.0),
    "enclosure": ("enclosed", "open", "optional"), "hardened_nozzle": ("fitted", "optional", "not fitted"),
    "extruder": ("direct drive", "bowden"),
}
# What each is called when a number cannot be used, and its unit.
CALLED = {"nozzle_max": ("the hottest the nozzle gets", " °C"), "bed_max": ("the hottest the bed gets", " °C"),
          "chamber_max": ("the heated chamber", " °C"), "wavelength": ("the printer's UV light", " nm")}
LIMIT_KEYS = {"value", "text", "source", "note"}
FOR = {"fdm": ("nozzle_max", "bed_max", "chamber_max", "enclosure", "hardened_nozzle", "extruder"),
       "resin": ("wavelength",)}


class FitError(ValidationError):
    """What was asked cannot be worked out; the message says what to change."""


@functools.lru_cache(maxsize=1)
def rules() -> dict:
    with open(resource_path("engine", "data", "knowledge", "fit_rules.json"), "r", encoding="utf-8") as f:
        return json.load(f)


@functools.lru_cache(maxsize=1)
def printer_facts() -> dict:
    """What makers say their printers can do: {printer id: {"sources", fact: {value or text, source}}}."""
    with open(resource_path("engine", "data", "printer_limits.json"), "r", encoding="utf-8") as f:
        return json.load(f)["printers"]


def source_urls() -> set[str]:
    return {s["url"] for p in printer_facts().values() for s in p["sources"].values()}


# ------------------------------------------------------------------------ the data's own check
def _limit(key: str, raw):
    """One limit as it is used, or None when nothing was given. Raises FitError in words."""
    if raw is None or raw == "":
        return None
    allowed = LIMITS[key]
    if isinstance(allowed[0], str):
        word = str(raw).strip().lower()
        if word not in allowed:
            raise FitError(f"{key} is one of: {', '.join(allowed)}.")
        return word
    name, unit = CALLED[key]
    try:
        x = float("nan") if isinstance(raw, bool) else float(raw)
    except (TypeError, ValueError, OverflowError):
        x = float("nan")
    if not allowed[0] <= x <= allowed[1]:
        raise FitError(f"For {name} ({key}), give a number from {allowed[0]:g} to {allowed[1]:g}{unit}, or leave it empty.")
    return x


def problems(known_printers: set[str] | None = None) -> list[str]:
    """Everything wrong with the rules and the printer facts, in words; empty when sound."""
    r, kinds, out = rules(), {t["id"] for t in knowledge.load()["types"]}, []

    def lists(where, rows):
        seen = set()
        for row in rows:
            if row.get("level") not in LEVELS or not str(row.get("why", "")).strip():
                out.append(f"{where}: every rule needs a level and a reason")
            for k in row["kinds"]:
                if k not in kinds:
                    out.append(f"{where}: no kind called {k}")
                if k in seen:
                    out.append(f"{where}: {k} is named twice")
                seen.add(k)

    lists("always", r["always"])
    for need in r["needs"] + [dict(v, id=f"feel {k}") for k, v in r["feel"].items() if v["other"]]:
        lists(need["id"], need["rules"])
        if (need.get("other") or {}).get("level") not in LEVELS:
            out.append(f"{need['id']}: 'other' needs a level")
    used = {"use", "feel", "food", "heat", "sold", "held", "light", "nozzle", "bed", "chamber", "closed", "wear", "feed",
            "nozzle size", "width", "thin", "large"} | {n["id"] for n in r["needs"]}
    out += [f"rules: no words for {x}" for x in sorted(used ^ set(r["rules"]))]
    for where, names in [("heat", r["heat"]["soft"]), *r["printer"].items(), *((k, v["kinds"]) for k, v in r["model"].items())]:
        out += [f"{where}: no kind called {k}" for k in names if k not in kinds]
    out += sorted({f"food: no phrase says whether this is a yes or a no: {f['text']}" for p in knowledge.load()["products"]
                   for f in p["figures"] if f["field"] == "food" and not _food_word(f["text"])})
    known = known_printers if known_printers is not None else {printers.machine_id(m) for m in printers._embedded()}
    for pid, facts in printer_facts().items():
        if pid not in known:
            out.append(f"{pid}: not in printers.json")
        for key, fact in facts.items():
            if key == "sources":
                for s in fact.values():
                    if not str(s.get("url", "")).startswith("https://") or s.get("kind") != "maker page" or not s.get("checked"):
                        out.append(f"{pid}: a source needs an https address, its kind and the day it was read")
                continue
            if key not in LIMITS:
                out.append(f"{pid}: no fact called {key}")
                continue
            if set(fact) - LIMIT_KEYS or ("value" in fact) == ("text" in fact):
                out.append(f"{pid} {key}: needs one value or one word")
                continue
            if fact.get("source") not in facts["sources"]:
                out.append(f"{pid} {key}: names no source")
            try:
                _limit(key, fact.get("value", fact.get("text")))
            except FitError as why:
                out.append(f"{pid} {key}: {why}")
    return out


# ------------------------------------------------------------------------ what was asked
def printer(printer_id: str, own: dict | None = None) -> dict:
    """
    The printer, and what we know it can do. `own`: what the person typed for it, which
    goes before what we hold (they know what is fitted). Each fact says where it is from.
    """
    machine = printers.find_or_refuse(str(printer_id or "")[:120]) if printer_id else None
    if not machine:
        raise FitError("Choose your printer in Print check first, so its limits can be checked.")
    tech = machine["technology"]
    held = printer_facts().get(machine.get("based_on") or machine["id"], {})
    if own is not None and not isinstance(own, dict):
        raise FitError("The printer's limits must be named values, such as nozzle_max: 300.")
    unknown = set(own or {}) - set(LIMITS)
    if unknown:
        raise FitError(f"A printer has no limit called {', '.join(sorted(map(str, unknown)))}. There are: {', '.join(LIMITS)}.")
    facts = {}
    for key in FOR[tech]:
        typed = _limit(key, (own or {}).get(key))
        if typed is not None:
            facts[key] = {"value": typed, "from": "you"}
        elif key in held:
            f = held[key]
            facts[key] = {"value": f.get("value", f.get("text")), "from": "maker", "note": f.get("note", ""),
                          "url": held["sources"][f["source"]]["url"], "checked": held["sources"][f["source"]]["checked"]}
    return {"id": machine["id"], "name": printers.display_name(machine), "technology": tech,
            "nozzle_mm": machine.get("nozzle_mm") if tech == "fdm" else None, "facts": facts,
            "unknown": [k for k in FOR[tech] if k not in facts and k != "chamber_max"]}


def _asked(needs, feel, hottest_c) -> tuple:
    r = rules()
    if isinstance(needs, str):
        needs = [needs]
    wanted = list(dict.fromkeys(str(n).strip().lower() for n in needs or []))
    known = [n["id"] for n in r["needs"]] + ["food"]
    wrong = [n for n in wanted if n not in known]
    if wrong:
        raise FitError(f"Not a need this guide knows: {', '.join(wrong)[:80]}. There are: {', '.join(known)}.")
    feel = str(feel or "any").strip().lower()
    if feel not in r["feel"]:
        raise FitError(f"feel is one of: {', '.join(r['feel'])}.")
    heat = None
    if hottest_c not in (None, "", 0):
        try:
            heat = float(hottest_c)
        except (TypeError, ValueError):
            raise FitError("The hottest it gets must be a number in °C.") from None
        if not math.isfinite(heat) or not HEAT_C[0] <= heat <= HEAT_C[1]:
            raise FitError(f"The hottest it gets must be from {HEAT_C[0]:g} to {HEAT_C[1]:g} °C, or empty.")
    return wanted, feel, heat


# ------------------------------------------------------------------------ the rules
def _reason(rule: str, level: str, why: str) -> dict:
    return {"rule": rule, "level": level, "why": why}


def _by_kind(rule: str, need: dict, kind: str) -> dict:
    hit = next((x for x in need["rules"] if kind in x["kinds"]), None) or need["other"]
    return _reason(rule, hit["level"], hit["why"])


def _ends(fig: dict) -> tuple:
    """(lowest, highest) of a figure; one end may be missing."""
    if "value" in fig:
        return float(fig["value"]), float(fig["value"])
    return (float(fig["min"]) if "min" in fig else None, float(fig["max"]) if "max" in fig else None)


def _wanted_range(figs: list) -> tuple | None:
    """The gentlest setting the maker names: the range that starts lowest. A highest by itself asks for nothing."""
    found = [(lo, hi if hi is not None else lo) for lo, hi in map(_ends, figs) if lo is not None]
    return min(found) if found else None


def _hot_enough(what: str, figs: list, fact: dict | None) -> dict | None:
    """Can the printer's `what` (nozzle or bed) get as hot as the maker asks?"""
    ask = _wanted_range(figs)
    if ask is None and figs and what == "bed":
        return None                                          # "up to 50 °C": a cold bed will do
    if ask is None:
        return _reason(what, "care", f"The maker's {what} temperature is not known to us. Look on the spool.")
    low, high = ask
    if what == "bed" and high <= 40:
        return None                                          # next to no heat asked for
    asks = f"{low:g} to {high:g} °C" if high > low else f"{low:g} °C"
    if fact is None:
        return _reason(what, "care", f"It asks for a {what} at {asks}. We do not know how hot yours gets.")
    most = fact["value"]
    if most < low:
        return _reason(what, "no", f"It asks for a {what} at {asks}. Yours reaches {most:g} °C.")
    if most < (low + high) / 2:
        return _reason(what, "care", f"It asks for a {what} at {asks}. Yours reaches {most:g} °C, the cooler end of that.")
    return _reason(what, "fits", f"It asks for a {what} at {asks}, and yours reaches {most:g} °C.")


def _choice(figs: dict, field: str, kind: str, required=(), recommended=()) -> str:
    """What the maker asks for (required, recommended, not needed); else what this kind usually wants."""
    if figs.get(field):
        return figs[field][0]["text"]
    return "required" if kind in required else "recommended" if kind in recommended else ""


def _printer_reasons(kind: str, figs: dict, p: dict) -> list:
    r, facts, out = rules()["printer"], p["facts"], []
    if p["technology"] == "resin":
        fact, waves = facts.get("wavelength"), figs.get("wavelength", [])
        ends = [(lo if lo is not None else hi, hi if hi is not None else lo) for lo, hi in map(_ends, waves)]
        if not ends:
            return [_reason("light", "care", "The maker's light for this resin is not known to us. Check that it suits your printer.")]
        low, high = min(e[0] for e in ends), max(e[1] for e in ends)
        asks = f"{low:g} to {high:g} nm" if high > low else f"{low:g} nm"
        if fact is None:
            return [_reason("light", "care", f"It hardens with light of {asks}. We do not know your printer's.")]
        ok = low <= fact["value"] <= high
        return [_reason("light", "fits" if ok else "no", f"It hardens with light of {asks}, and your printer has {fact['value']:g} nm.")]

    out.append(_hot_enough("nozzle", figs.get("nozzle_temp", []), facts.get("nozzle_max")))
    out.append(_hot_enough("bed", figs.get("bed_temp", []), facts.get("bed_max")))

    chamber = facts.get("chamber_max")
    ask = _wanted_range(figs.get("chamber_temp", []))
    if ask and ask[0] > rules()["limits"]["closed_box_c"]:
        if chamber is None:
            out.append(_reason("chamber", "no" if kind in r["hot_chamber"] else "care",
                               f"It asks for air at {ask[0]:g} °C round the part. We know of no heated chamber on your printer."))
        elif chamber["value"] < ask[0]:
            out.append(_reason("chamber", "no", f"It asks for air at {ask[0]:g} °C round the part. Yours reaches {chamber['value']:g} °C."))
        else:
            out.append(_reason("chamber", "fits", f"It asks for air at {ask[0]:g} °C round the part, and yours reaches {chamber['value']:g} °C."))
    elif kind in r["hot_chamber"]:
        out.append(_reason("chamber", "care" if chamber else "no", "It needs a heated chamber. " + (
            f"Yours reaches {chamber['value']:g} °C: compare that with the maker's settings." if chamber
            else "We know of none on your printer.")))

    closed = _choice(figs, "enclosure", kind, recommended=r["closed"])
    if closed in ("required", "recommended"):
        have = (facts.get("enclosure") or {}).get("value")
        must = closed == "required"
        if have == "enclosed":
            out.append(_reason("closed", "fits", "It wants a closed printer, and yours is."))
        elif have == "open":
            out.append(_reason("closed", "no" if must else "care", "It needs a closed printer. Yours is open." if must else
                               "It prints better in a closed printer. Yours is open, so it may warp or split."))
        elif have == "optional":
            out.append(_reason("closed", "care", "It wants a closed printer. Yours needs the enclosure its maker sells."))
        else:
            out.append(_reason("closed", "care", "It wants a closed printer. We do not know whether yours is."))

    if _choice(figs, "hardened_nozzle", kind, recommended=r["hardened"]) in ("required", "recommended"):
        have = (facts.get("hardened_nozzle") or {}).get("value")
        out.append(_reason("wear", "fits", "It wears a soft nozzle out, and yours is hardened.") if have == "fitted" else
                   _reason("wear", "care", "It wears a brass nozzle out. Fit a hardened one first."
                           + ("" if have else " We do not know which yours has.")))

    feed = _choice(figs, "direct_drive", kind, r["direct_required"], r["direct"])
    if feed in ("required", "recommended"):
        have = (facts.get("extruder") or {}).get("value")
        if have == "direct drive":
            out.append(_reason("feed", "fits", "Soft filament wants a direct drive, and yours has one."))
        elif have == "bowden":
            out.append(_reason("feed", "no" if feed == "required" else "care",
                               "It needs a direct drive. Yours pushes the filament through a long tube." if feed == "required" else
                               "It prints better with a direct drive. Yours pushes the filament through a long tube: go slowly."))
        else:
            out.append(_reason("feed", "care", "Soft filament wants a direct drive. We do not know whether yours has one."))

    widest = max((_ends(f)[0] or 0.0 for f in figs.get("nozzle_min", [])), default=0.0)
    if widest and p.get("nozzle_mm") and p["nozzle_mm"] < widest - 1e-6:
        out.append(_reason("nozzle size", "care", f"The maker asks for a {widest:g} mm nozzle or wider. Yours is {p['nozzle_mm']:g} mm."))
    sizes = "".join(f.get("text", "") for f in figs.get("diameters", []))
    if sizes and "1.75" not in sizes:
        out.append(_reason("width", "care", f"Sold only {sizes} mm thick. Most printers take 1.75 mm."))
    return [x for x in out if x]


def _softens(figs: dict) -> list:
    """The product's softening figures under a light load, without those of parts heated in an oven."""
    return [low for f in figs.get("hdt_045", []) if f.get("state") != "annealed" and (low := _ends(f)[0]) is not None]


def _heat(figs: dict, hottest: float, kin: list = ()) -> dict:
    """
    The product's own softening figure (light load) against the heat the person typed. When its
    maker gives none, `kin` (the highest figure of each other product of the kind) can still say
    no, when all of them soften earlier. It never says yes for it.
    """
    spare = rules()["limits"]["heat_spare_c"]
    plain, after = [], []
    for f in figs.get("hdt_045", []):
        low = _ends(f)[0]
        if low is not None:
            (after if f.get("state") == "annealed" else plain).append(low)
    if not plain and not after:
        if len(kin) >= rules()["limits"]["kin"] and max(kin) < hottest:
            return _reason("heat", "no", f"The maker gives no softening figure, and all {len(kin)} others of this kind soften "
                                         f"at {max(kin):g} °C or sooner, as printed.")
        return _reason("heat", "care", "The maker gives no softening figure we can use. Ask before it gets warm.")
    if plain and min(plain) >= hottest + spare:
        return _reason("heat", "fits", f"It softens at {min(plain):g} °C under a light load.")
    if after and min(after) >= hottest + spare:
        return _reason("heat", "care", f"Only after heating the part in an oven: then it softens at {min(after):g} °C.")
    best = min(plain) if plain else min(after)
    if best >= hottest:
        return _reason("heat", "care", f"It softens at {best:g} °C under a light load: very close.")
    if after and min(after) >= hottest:
        return _reason("heat", "care", f"Only after heating the part in an oven, and then very close: it softens at {min(after):g} °C.")
    return _reason("heat", "no", f"It softens at {best:g} °C under a light load.")


def _food(figs: dict) -> dict:
    r = rules()["food"]
    said = [f["text"] for f in figs.get("food", [])]
    if not said:
        return _reason("food", "no", r["silent"])
    if any(_food_word(s) != "yes" for s in said):                # a no, or words nobody has read yet
        return _reason("food", "no", r["said_no"])
    return _reason("food", "care", f"{r['said_yes']} {said[0].rstrip('.')}.")


def _food_word(text: str) -> str:
    """What a maker's sentence about food comes to: "no", "yes", or "" when none of the phrases held is in it."""
    r, low = rules()["food"], text.lower()
    return "no" if any(p.lower() in low for p in r["no_phrases"]) else "yes" if any(p.lower() in low for p in r["yes_phrases"]) else ""


def _part_reasons(kind: str, figs: dict, wanted: list, feel: str, hottest, kin: list, model: dict | None) -> list:
    r, out = rules(), []
    for row in r["always"]:
        if kind in row["kinds"]:
            out.append(_reason("use", row["level"], row["why"]))
    if r["feel"][feel]["other"]:
        out.append(_by_kind("feel", r["feel"][feel], kind))
    for need in r["needs"]:
        if need["id"] in wanted:
            out.append(_by_kind(need["id"], need, kind))
    if hottest is not None:
        soft = kind in r["heat"]["soft"]
        out.append(_reason("heat", "care", r["heat"]["soft_why"]) if soft else _heat(figs, hottest, kin))
    if "food" in wanted:
        out.append(_food(figs))
    for fact in ("thin", "large"):
        if model and model.get(fact) and kind in r["model"][fact]["kinds"]:
            out.append(_reason(fact, "care", r["model"][fact]["why"]))
    return out


def _worst(reasons: list) -> str:
    return max((x["level"] for x in reasons), key=LEVELS.index, default="fits")


def check(printer_id: str, needs=None, feel: str = "any", hottest_c=None, limits: dict | None = None,
          model: dict | None = None) -> dict:
    """
    Every kind and product for this printer's technology, in the three groups.

    `model`: plain facts about the open model, or None: {"size_mm", "fits_plate", "thin", "large",
    "thin_share"}. A kind is in the group of the product of it that does best, and its `reasons` are
    what its products in that group have in common, so nobody reads a reason that only one has.
    """
    p = printer(printer_id, limits)
    wanted, feel, hottest = _asked(needs, feel, hottest_c)
    data = knowledge.load()
    makers = {m["id"]: m["name"] for m in data["makers"]}
    form = "resin" if p["technology"] == "resin" else "filament"
    made: dict = {}
    for product in data["products"]:
        if product["form"] == form:
            made.setdefault(product["type"], []).append(product)

    groups = {level: [] for level in LEVELS}
    for t in data["types"]:
        if t["form"] != form:
            continue
        rows, sheets = [], []
        for product in made.get(t["id"], []):
            figs: dict = {}
            for f in product["figures"]:
                figs.setdefault(f["field"], []).append(f)
            sheets.append((product, figs))
        kin = [max(own) for _, figs in sheets if (own := _softens(figs))]
        for product, figs in sheets:
            reasons = _part_reasons(t["id"], figs, wanted, feel, hottest, kin, model) + _printer_reasons(t["id"], figs, p)
            if product.get("discontinued"):
                reasons.append(_reason("sold", "care", "No longer sold."))
            rows.append({"id": product["id"], "name": product["name"], "maker": makers[product["maker"]],
                         "level": _worst(reasons), "reasons": reasons})
        rows.sort(key=lambda x: (x["maker"].lower(), x["name"].lower()))
        if rows:
            level = min((x["level"] for x in rows), key=LEVELS.index)
            alike = [x["reasons"] for x in rows if x["level"] == level]
            shared = [x for x in alike[0] if all(x in other for other in alike[1:])]
            told = {x["rule"] for x in shared}
            # What holds some of them back and not all, or each by a different figure.
            varies = ({x["rule"] for y in rows for x in y["reasons"] if x["level"] != "fits"} if level == "fits" else
                      {x["rule"] for own in alike for x in own if x["level"] == level} - told)
        else:
            shared = _part_reasons(t["id"], {}, wanted, feel, None, [], model) + [
                _reason("held", "care", "We hold no product of this kind, so its printer settings are not checked.")]
            level, varies = _worst(shared), set()
        groups[level].append({"id": t["id"], "name": t["name"], "reasons": shared, "products": rows,
                              "varies": [words for rule, words in rules()["rules"].items() if rule in varies],
                              "counts": {k: sum(x["level"] == k for x in rows) for k in LEVELS}})
    for rows in groups.values():
        rows.sort(key=lambda x: x["name"].lower())
    return {"success": True, "printer": p, "asked": {"needs": wanted, "feel": feel, "hottest_c": hottest}, "model": model,
            "groups": [{"id": k, "name": name, "kinds": groups[k]} for k, name in rules()["groups"]]}


def questions() -> dict:
    """The questions the window asks, from the rules file."""
    r = rules()
    return {"feel": [{"id": k, "label": v["label"]} for k, v in r["feel"].items()],
            "needs": [{k: n[k] for k in ("id", "label", "hint")} for n in r["needs"]]
            + [{"id": "food", "label": r["food"]["label"], "hint": r["food"]["hint"]}],
            "limits": {k: list(v) for k, v in LIMITS.items()}, "heat": list(HEAT_C)}


def brief(result: dict, most: int = 12) -> dict:
    """`check` for an assistant: the same groups and reasons, with product ids instead of every product's lines."""
    out = {k: result[k] for k in ("success", "printer", "asked", "model")}
    out["groups"] = {}
    for g in result["groups"]:
        rows = []
        for k in g["kinds"]:
            row = {"kind": k["id"], "name": k["name"]}
            if g["id"] == "no":
                row["why"] = list(dict.fromkeys(x["why"] for x in k["reasons"] if x["level"] == "no"))
            else:
                row["why"] = list(dict.fromkeys(x["why"] for x in k["reasons"]))
                ids = [p["id"] for p in k["products"] if p["level"] == g["id"]]
                row["products"] = ids[:most]
                if len(ids) > most:
                    row["more_products"] = len(ids) - most
            if k["varies"]:
                row["differs_by_product"] = k["varies"]
            rows.append(row)
        out["groups"][g["id"]] = rows
    out["how_to_tell_it"] = ("Plain rules, in alphabetical order inside each group. It is not a ranking: do not name a best one "
                             "from it. Give the groups and their reasons, and let the person choose.")
    return out


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    found = problems()
    print("\n".join(found) or f"No problems. {len(printer_facts())} printers with facts.")
    raise SystemExit(1 if found else 0)
