"""Measurements of the same solids and face assignments used by Save fur 3MF."""
import numpy as np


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
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    out = solid.to_mesh()
    z, tri = np.asarray(out.vert_properties)[:, 2], np.asarray(out.tri_verts)
    if not len(tri):
        return []
    edges = (np.r_[tri[:, 0], tri[:, 1]], np.r_[tri[:, 1], tri[:, 2]])
    graph = coo_matrix((np.ones(len(edges[0]), dtype=bool), edges), shape=(len(z), len(z)))
    count, label = connected_components(graph, directed=False)
    used = np.zeros(len(z), dtype=bool)
    used[tri.ravel()] = True
    bottom, top = np.full(count, np.inf), np.full(count, -np.inf)
    np.minimum.at(bottom, label[used], z[used])
    np.maximum.at(top, label[used], z[used])
    keep = np.isfinite(bottom)
    return list(zip(bottom[keep].tolist(), top[keep].tolist()))


def check(report, metrics, plan):
    """Add printer-specific constraints to the body's ordinary wall and detail checks."""
    profile = report["printer"]
    issues = []

    def issue(key, title, detail, critical=False):
        issues.append({"id": key, "title": title, "detail": detail, "count": 1, "location": None,
                       "severity": "critical" if critical else "warning"})

    if profile["technology"] == "resin":
        issue("fur_resin", "Fur needs a filament printer",
              "The applied fur uses a multipart filament 3MF. Choose a filament printer or remove the areas.", True)
    else:
        nozzle = profile["unit_mm"]
        if metrics["below_mm"] > .0001:
            issue("fur_bed", "Strands extend below the base",
                  f'The body would stand {metrics["below_mm"]:.2f} mm above the bed. Remove bottom-facing strands.', True)
        if metrics["layer_mm"] and abs(metrics["layer_mm"] - profile["layer_mm"]) > 1e-6:
            issue("hair_layer", "Bridge layer height does not match",
                  f'Set the printer to {metrics["layer_mm"]:g} mm layers with a {metrics["first_mm"]:g} mm first layer '
                  "or regenerate the hair for this profile.", True)
        for row in metrics["rows"]:
            name = row["name"]
            if row["style"] == "hair":
                issue("hair_bridge", f"{name} needs bridge checks",
                      f'Check single {row["line_mm"]:g} mm lines across spans up to {row["span_mm"][1]:.1f} mm, '
                      f'with a {nozzle:g} mm nozzle and a {row["first_layer_mm"]:g} mm first layer. '
                      "Keep supports out of the gap and verify wall adhesion.")
            elif row["style"] == "fuzzy":
                issue("fur_fuzzy", f"Check {name} in the sliced layers",
                      "Fuzzy skin depends on the slicer. Check the painted outer walls.")
            else:
                if row["style"] == "toothbrush" and row["pitch_mm"] + 1e-8 < row["root_mm"] + nozzle:
                    issue("fur_spacing", f"{name} has closely spaced bristles",
                          f'Grid spacing is {row["pitch_mm"]:.2f} mm. Allow at least '
                          f'{row["root_mm"] + nozzle:g} mm between centres for a one-nozzle gap. '
                          "Reduce density or adjust this area for the nozzle.")
                if row["root_mm"] < 2 * nozzle or row["tip_mm"] < 2 * nozzle:
                    issue("fur_thin", f"{name} has fine strands",
                          f'Roots are {row["root_mm"]:g} mm and tips {row["tip_mm"]:g} mm. '
                          f'Features under two nozzle widths ({2 * nozzle:g} mm) may be shortened or omitted.')
                if row["downward"]:
                    issue("fur_support", f"{name} points downward",
                          f'{row["downward"]} strands slope below horizontal. Check support placement.')
        if plan["by_hand"]:
            issue("fur_slots", "Manual spool changes needed",
                  f'The model uses {plan["filaments"]} filaments. The printer holds {plan["holds"]}. '
                  f'Expect about {plan["by_hand"]} manual changes.')
    report["issues"].extend(issues)
    report["fur"] = {"areas": metrics["rows"], "size_mm": metrics["size_mm"]}
    if plan:
        report["fur"]["load"] = plan["load"]
    if issues:
        report["confirmed"] = False
        report["printable"] = report["printable"] and not any(i["severity"] == "critical" for i in issues)
        report["verdict"] = "Check fur before printing" if report["printable"] else "Changes needed before printing"
