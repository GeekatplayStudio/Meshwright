"""Measurements of the same solids and face assignments used by Save fur 3MF."""
import numpy as np

from engine import i18n


# Every message of this module is under one id prefix (ui/locales, "engine.fur_print....").
_IDS = "engine.fur_print."


def _t(_id: str, **params) -> str:
    return i18n.t(_IDS + _id, **params)


def _fig(text: str) -> str:
    """A number already written the English way ("0.4"), with the decimal comma in Russian."""
    return text if i18n.language() == "en" else text.replace(".", ",")


def measure_parts(st, mm, specs, plans, summary, palette, added):
    body = st.mesh.bounds * mm
    low, high = body.copy()
    spans, rows = [], []
    slots = st.paint["slots"].copy() if st.paint else np.ones(len(st.mesh.faces), dtype=np.uint8)
    slots[slots == 0] = 1
    layer = first = None
    for p, row in zip(plans, summary):
        spec = specs[p["id"] - 1]
        slot = row["filament"]
        info = {**row, "volume_mm3": 0.0, "wall_mm3": 0.0}
        rows.append(info)
        if p["style"] == "fuzzy":
            slots[p["faces"]] = slot
            continue
        info.update(material=spec.get("material", ""), price_per_kg=spec.get("price_per_kg", 0))
        if p["style"] == "hair":
            layer, first = p["layer_mm"], p["first_layer_mm"]
        else:
            info.update(root_mm=p["root_mm"], tip_mm=p["tip_mm"],
                        downward=int(np.sum(p["tips"][:, 2] < p["roots"][:, 2] - 1e-6)))
            if p["style"] == "toothbrush":
                info["pitch_mm"] = (100 / spec.get("density", 10)) ** .5
        for index, solid in enumerate(added[p["id"]]):
            bounds = np.asarray(solid.bounding_box()).reshape(2, 3)
            low = np.minimum(low, bounds[0])
            high = np.maximum(high, bounds[1])
            info["wall_mm3" if index else "volume_mm3"] = float(solid.volume())
            # The wall occupies every layer of its hair, including the spaces
            # between rows. Separate quills can occupy disjoint height bands.
            if index:
                spans.append((slot, bounds[0, 2], bounds[1, 2]))
            elif p["style"] != "hair":
                spans.extend((slot, bottom, top) for bottom, top in _heights(solid))
    return {"rows": rows, "slots": slots, "spans": spans, "mm": mm, "layer_mm": layer, "first_mm": first,
            "palette": [dict(entry, slot=i) for i, entry in enumerate(palette, 1)],
            "size_mm": (high - low).tolist(), "below_mm": float(body[0, 2] - low[2])}


def _heights(solid):
    """The lowest and highest point of each separate quill, from its triangles' connections.
    Manifold's decompose gives the same pieces, but takes minutes for a few thousand."""
    from engine.fur import pieces

    boxes = pieces(solid)[0]
    return list(zip(boxes[:, 0, 2].tolist(), boxes[:, 1, 2].tolist()))


def check(report, metrics, plan):
    """Add printer-specific constraints to the body's ordinary wall and detail checks."""
    profile = report["printer"]
    issues = []

    def issue(key, title, detail, critical=False):
        issues.append({"id": key, "title": title, "detail": detail, "count": 1, "location": None,
                       "severity": "critical" if critical else "warning"})

    if profile["technology"] == "resin":
        issue("fur_resin", _t("resin.title"), _t("resin.detail"), True)
    else:
        nozzle = profile["unit_mm"]
        if metrics["below_mm"] > .0001:
            issue("fur_bed", _t("bed.title"), _t("bed.detail", mm=_fig(f'{metrics["below_mm"]:.2f}')), True)
        if metrics["layer_mm"] and abs(metrics["layer_mm"] - profile["layer_mm"]) > 1e-6:
            issue("hair_layer", _t("layer.title"),
                  _t("layer.detail", layer=_fig(f'{metrics["layer_mm"]:g}'), first=_fig(f'{metrics["first_mm"]:g}')), True)
        for row in metrics["rows"]:
            name = row["name"]
            if row["style"] == "hair":
                issue("hair_bridge", _t("bridge.title", name=name),
                      _t("bridge.detail", line=_fig(f'{row["line_mm"]:g}'), span=_fig(f'{row["span_mm"][1]:.1f}'),
                         nozzle=_fig(f"{nozzle:g}"), first=_fig(f'{row["first_layer_mm"]:g}')))
            elif row["style"] == "fuzzy":
                issue("fur_fuzzy", _t("fuzzy.title", name=name), _t("fuzzy.detail"))
            else:
                if row["style"] == "toothbrush" and row["pitch_mm"] + 1e-8 < row["root_mm"] + nozzle:
                    issue("fur_spacing", _t("spacing.title", name=name),
                          _t("spacing.detail", pitch=_fig(f'{row["pitch_mm"]:.2f}'),
                             gap=_fig(f'{row["root_mm"] + nozzle:g}')))
                if row["root_mm"] < 2 * nozzle or row["tip_mm"] < 2 * nozzle:
                    issue("fur_thin", _t("thin.title", name=name),
                          _t("thin.detail", root=_fig(f'{row["root_mm"]:g}'), tip=_fig(f'{row["tip_mm"]:g}'),
                             two=_fig(f"{2 * nozzle:g}")))
                if row["downward"]:
                    issue("fur_support", _t("support.title", name=name), _t("support.detail", count=row["downward"]))
        if plan["by_hand"]:
            issue("fur_slots", _t("slots.title"),
                  _t("slots.detail", filaments=plan["filaments"], holds=plan["holds"], count=plan["by_hand"]))
    report["issues"].extend(issues)
    report["fur"] = {"areas": metrics["rows"], "size_mm": metrics["size_mm"]}
    if plan:
        report["fur"]["load"] = plan["load"]
    if issues:
        report["confirmed"] = False
        report["printable"] = report["printable"] and not any(i["severity"] == "critical" for i in issues)
        report["verdict"] = _t("verdict.check") if report["printable"] else _t("verdict.changes")
