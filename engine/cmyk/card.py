"""
The calibration card: one small tower per recipe the loaded filaments can mix, on a
plate, printed with the same layer bands as a mixed export, so the colour each
recipe really prints as can be measured and set against what Meshwright predicted.

    A1 A2 A3 A4 A5 A6        rows A, B, ... from the back; columns 1, 2, ... from
    B1 B2 ...                the left. A small cube sits outside the grid at the
                             back-left corner, beside A1, so the card is read the
                             right way round.

Each tile is a closed box 10 x 10 mm and 12 mm tall: wide enough for a colorimeter's
aperture or a phone camera, tall enough for about a hundred layers of repeat at
0.12 mm, so a 1 : 3 stripe averages out. The plate is 1.2 mm of the backing filament
alone. The tiles are joined to the plate (manifold3d union) into one watertight
solid, which is what the slicer and the banding both need.

Beside it go a legend (HTML, to print and write the measured colours on) and a JSON
of the same tiles with their predicted colours, which engine/cmyk/calibrate.py fits
the mixing model to (PRD milestone M4).
"""
import html
import json
import math
import os

import numpy as np
import trimesh

from engine.cmyk import palette as PALETTE

TILE_MM = 10.0
TILE_HEIGHT_MM = 12.0
GAP_MM = 2.0
PLATE_MM = 1.2
MARKER_MM = 4.0
MARGIN_MM = 2.0


class CardError(ValueError):
    """The card cannot be made as asked; the message says what to change."""


def layout(count: int) -> tuple:
    """(rows, columns): a square grid, ceil(sqrt(n)) columns."""
    cols = max(1, int(math.ceil(math.sqrt(count))))
    return int(math.ceil(count / cols)), cols


def position(index: int, cols: int) -> str:
    """'A1' for the first tile, 'B1' for the first of the second row."""
    row, col = divmod(int(index), cols)
    letters = ""
    row += 1
    while row:
        row, rest = divmod(row - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return f"{letters}{col + 1}"


def size(rows: int, cols: int) -> list:
    """The card's [width, depth, height] in mm, marker and margins included."""
    width = cols * TILE_MM + (cols - 1) * GAP_MM
    depth = rows * TILE_MM + (rows - 1) * GAP_MM
    return [round(width + 2 * MARGIN_MM + MARKER_MM + GAP_MM, 2),
            round(depth + 2 * MARGIN_MM + MARKER_MM + GAP_MM, 2), round(PLATE_MM + TILE_HEIGHT_MM, 2)]


def geometry(count: int) -> tuple:
    """
    (mesh, part of every face): part i >= 0 is tile i, -1 the plate, -2 the marker.

    The grid runs from x = 0 rightwards and from y = 0 backwards (row A is the back
    row, at the largest y); the marker sits beyond the back-left corner.
    """
    rows, cols = layout(count)
    pitch = TILE_MM + GAP_MM
    depth = rows * TILE_MM + (rows - 1) * GAP_MM
    low = np.array([-(MARGIN_MM + MARKER_MM + GAP_MM), -MARGIN_MM, 0.0])
    high = np.array([cols * TILE_MM + (cols - 1) * GAP_MM + MARGIN_MM, depth + GAP_MM + MARKER_MM + MARGIN_MM,
                     PLATE_MM])
    plate = trimesh.creation.box(bounds=[low, high])
    # Each tower starts inside the plate, so the union meets no face lying on another.
    footprints = []
    solids = [plate]
    for index in range(count):
        row, col = divmod(index, cols)
        x0, y0 = col * pitch, depth - TILE_MM - row * pitch
        footprints.append((x0, y0, x0 + TILE_MM, y0 + TILE_MM))
        solids.append(trimesh.creation.box(bounds=[[x0, y0, PLATE_MM / 2], [x0 + TILE_MM, y0 + TILE_MM,
                                                                             PLATE_MM + TILE_HEIGHT_MM]]))
    marker = (-(GAP_MM + MARKER_MM), depth + GAP_MM, -GAP_MM, depth + GAP_MM + MARKER_MM)
    solids.append(trimesh.creation.box(bounds=[[marker[0], marker[1], PLATE_MM / 2],
                                               [marker[2], marker[3], PLATE_MM + MARKER_MM]]))
    try:
        mesh = trimesh.boolean.union(solids, engine="manifold")
    except Exception as exc:
        # manifold3d ships with the full edition; without it (or if it fails) say so in words.
        raise CardError("The calibration card could not be built on this PC (the part that joins solids "
                        "is missing or failed). Reinstall Meshwright with install.bat, then try again.") from exc
    if not mesh.is_watertight:
        raise CardError("The calibration card did not come out as one closed solid. Try again; if it happens "
                        "again, report it with the printer you chose.")

    centre = mesh.triangles_center
    part = np.full(len(mesh.faces), -1, dtype=np.int64)
    above = centre[:, 2] > PLATE_MM + 1e-6
    for index, (x0, y0, x1, y1) in enumerate(footprints):
        inside = above & (centre[:, 0] >= x0 - 1e-6) & (centre[:, 0] <= x1 + 1e-6) \
            & (centre[:, 1] >= y0 - 1e-6) & (centre[:, 1] <= y1 + 1e-6)
        part[inside] = index
    inside = above & (centre[:, 0] >= marker[0] - 1e-6) & (centre[:, 0] <= marker[2] + 1e-6) \
        & (centre[:, 1] >= marker[1] - 1e-6) & (centre[:, 1] <= marker[3] + 1e-6)
    part[inside] = -2
    return mesh, part


def recipes(inks, model=None) -> list:
    """
    Every recipe the inks make, simplest first: [{parts, label, hex, lab}]. `model`
    (a model.Fitted from a calibration that applies to these inks) predicts the
    colours with it; None is the published model.
    """
    if model is not None:
        built = PALETTE.build([i["hex"] for i in inks], params=model.params, printed=model.printed)["recipes"]
    else:
        built = PALETTE.build([i["hex"] for i in inks])["recipes"]
    codes = [i["code"] for i in inks]
    return [{"parts": r["parts"], "label": PALETTE.label(r["parts"], codes), "hex": r["hex"],
             "lab": [round(float(v), 2) for v in r["lab"]]} for r in built]


def fits(card_mm, build_mm) -> bool:
    """Whether the card fits a build volume either way round on the plate."""
    if not build_mm or not all(float(v) > 0 for v in build_mm[:3]):
        return True                                      # nothing known to check against
    w, d, h = card_mm
    x, y, z = (float(v) for v in build_mm[:3])
    return h <= z and ((w <= x and d <= y) or (w <= y and d <= x))


def legend_html(title: str, tiles, rows: int, cols: int, layer_mm: float, first_mm: float, backing, inks,
                calibrated: bool = False) -> str:
    """A self-contained page: the grid as printed, then a list with a column to write in."""
    def swatch(hex_):
        return (f'<span class="sw" style="background:{html.escape(hex_)}"></span>'
                f'<code>{html.escape(hex_)}</code>')

    grid = ['<table class="grid"><tr><th></th>'
            + "".join(f"<th>{c}</th>" for c in range(1, cols + 1)) + "</tr>"]
    for row in range(rows):
        cells = []
        for col in range(cols):
            index = row * cols + col
            if index < len(tiles):
                tile = tiles[index]
                cells.append(f'<td><b>{html.escape(tile["pos"])}</b><br>{html.escape(tile["label"])}<br>'
                             f'{swatch(tile["predicted_hex"])}<br><span class="m">measured: ________</span></td>')
            else:
                cells.append("<td></td>")
        grid.append(f"<tr><th>{position(row * cols, cols)[:-1]}</th>{''.join(cells)}</tr>")
    grid.append("</table>")
    listed = ['<table class="list"><tr><th>Position</th><th>Recipe</th><th>Predicted</th>'
              '<th>Measured</th></tr>']
    for tile in tiles:
        listed.append(f'<tr><td>{html.escape(tile["pos"])}</td><td>{html.escape(tile["label"])}</td>'
                      f'<td>{swatch(tile["predicted_hex"])}</td><td class="blank"></td></tr>')
    listed.append("</table>")
    ink_line = ", ".join(f'T{i["tool"]} {html.escape(i["name"])} ({html.escape(i["code"])})' for i in inks)
    back = (f'T{backing["tool"]} {html.escape(backing["name"])}' if backing else "none")
    about = ("Predicted colours are Meshwright's mixing model (prusa-fdm-mixer, re-implemented), calibrated "
             "to a card you measured on your printer." if calibrated else
             "Predicted colours are Meshwright's mixing model (prusa-fdm-mixer, re-implemented), before any "
             "calibration on your printer.")
    return f"""<!DOCTYPE html>
<html lang="en-GB"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body{{font:13px/1.4 system-ui,Segoe UI,sans-serif;margin:24px;color:#222}}
h1{{font-size:20px;margin:0 0 4px}} p{{margin:4px 0 12px}}
table{{border-collapse:collapse;margin:12px 0 24px}} th,td{{border:1px solid #999;padding:6px;vertical-align:top}}
.grid td{{width:110px}} .sw{{display:inline-block;width:18px;height:18px;border:1px solid #555;
vertical-align:middle;margin-right:4px}} .m{{color:#777}} .blank{{width:160px}}
@media print{{body{{margin:8mm}}}}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p>Layer height {layer_mm:g} mm, first layer {first_mm:g} mm. Backing: {back}. Filaments: {ink_line}.</p>
<p>Row A is the back row, beside the small marker cube; columns count from the left. Measure every tile
on one of its side walls, not on its top: the top is a single layer and shows one filament of the recipe,
not the mix. Measure them all in one sitting, under the same light, and write each colour in the Measured
column.</p>
{''.join(grid)}
{''.join(listed)}
<p>{about}</p>
</body></html>
"""


def write_side_files(path: str, title: str, tiles, rows, cols, layer_mm, first_mm, backing, inks,
                     extra: dict | None = None) -> tuple:
    """
    Write the legend and the JSON beside the card; returns their paths. `extra` adds
    keys to the JSON (2.4.13: printer_id, printer, calibrated and, when calibrated,
    params); the keys a 2.4.10 card has are written as they always were.
    """
    extra = dict(extra or {})
    stem = os.path.splitext(path)[0]
    legend, data = stem + "-legend.html", stem + "-card.json"
    with open(legend, "w", encoding="utf-8") as handle:
        handle.write(legend_html(title, tiles, rows, cols, layer_mm, first_mm, backing, inks,
                                 bool(extra.get("calibrated"))))
    with open(data, "w", encoding="utf-8") as handle:
        json.dump({"written_by": "Meshwright", "layer_mm": layer_mm, "first_layer_mm": first_mm,
                   "backing": backing, "inks": inks, "rows": rows, "cols": cols,
                   "tiles": [{k: t[k] for k in ("pos", "parts", "label", "predicted_hex", "predicted_lab")}
                             for t in tiles], **extra}, handle, indent=1)
    return legend, data
