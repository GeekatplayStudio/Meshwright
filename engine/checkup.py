"""
The checkup report: everything Meshwright found about a model, in one file a person
can keep, send or print.

The JSON report (MeshService.report) is every number, for a program. This is for a
person: a customer who asked "will it print?", a print shop, a forum post, a folder
of models checked before a print run. One HTML file, with its pictures inside it, so
it opens in any browser on any computer and prints to PDF from there.

What it holds, each section said in words and measured on the model as it is now:

* the model: two pictures, its size in millimetres, volume, surface, triangles,
  pieces, closed or not, colours;
* mesh health: every problem the analysis found, worst first;
* on the plate: how it stands (engine/base.py) and what would need supports
  (engine/overhang.py), at the printer's angle;
* the printer, when one is chosen: whether it fits, detail too fine to print,
  thin walls (engine/printability.py, the quick check);
* material, money and time on that printer, with how far off they may be;
* the changes made in Meshwright since the file was opened.

A section that cannot be measured says why instead (an open model has no volume to
price), and the report is still written.
"""
from __future__ import annotations

import base64
import html
import json
import os
import time

import numpy as np

from engine import i18n

# How each change made in Meshwright is said in the report; others by their own name.
# The English here is the words; the id engine.checkup.op.<operation> says them in the
# person's language (the operation names themselves are data and stay as they are).
OPERATIONS = {
    "load": "Opened", "repair": "Repaired", "fix_slivers": "Fixed thin triangles", "fix_scale": "Size put right",
    "smooth": "Smoothed", "scale": "Resized", "reduce": "Simplified", "retopo": "Rebuilt the surface", "rotate": "Turned",
    "orient_for_print": "Stood for printing", "cut_plane": "Cut", "cut_flat_bottom": "Cut a flat base",
    "cut_to_fit": "Cut to fit the printer", "lay_out": "Laid out on the plate", "thicken_walls": "Thickened walls",
    "hollow": "Hollowed", "plinth": "Added a plinth", "weld_pieces": "Welded pieces", "reduce_colours": "Painted with filaments",
    "full_colour": "Made full colour", "split_figure": "Split the figure", "make_cuts": "Made the drawn cuts", "revert": "Went back to the file as opened",
    "simplify": "Simplified", "set_size": "Resized", "add_plinth": "Added a plinth",
    "add_drain": "Added a drain hole", "remove_shells": "Removed pieces", "move_pieces": "Moved pieces",
    "merge_pieces": "Merged pieces", "optimize_pieces": "Simplified pieces", "recover": "Recovered",
    "fix_ring": "Fixed the ring", "unwrap_uv": "Unwrapped for textures", "auto_unwrap": "Unwrapped for textures",
    "refine_for_colour": "Split large triangles for colour",
    "colours_from_picture": "Took the colours from a picture", "filament_colour": "Changed a filament's colour",
    "add_filament": "Added a filament", "clear_colours": "Removed the filament colours",
    "fill_colours": "Filled an area with colour", "brush_colours": "Painted with the brush",
    "recolour": "Changed one colour for another", "tidy_colours": "Tidied the colours", "merge_colours": "Merged colours",
    "colour_details": "Coloured the details", "fix_stray_colours": "Fixed stray colours",
    "leave_detail": "Left a detail out", "add_detail": "Coloured a detail", "apply_fur": "Changed the fur",
    "original": "As opened",
}
SEVERITY_WORD = {"critical": "Must fix", "warning": "Should fix", "info": "Note"}


def _t(key: str, **params) -> str:
    return i18n.t(f"engine.checkup.{key}", **params)


def _esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _n(value, digits: int = 1) -> str:
    """12.3, 1,240: a number as a person reads it."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "–"
    if not np.isfinite(v):
        return "–"
    if abs(v) >= 1000:
        return i18n.number(v, 0)
    text = f"{v:.{digits}f}".rstrip("0").rstrip(".") or "0"
    return text if i18n.language() == "en" else text.replace(".", ",")


def operation_words(entry: dict) -> str:
    op = str(entry.get("operation", ""))
    if op in OPERATIONS:
        return _t("op." + op)
    return op.replace("_", " ").capitalize() or _t("op_changed")


# ---------------------------------------------------------------------------- the page
CSS = """
body { font: 14px/1.5 "Segoe UI", system-ui, -apple-system, sans-serif; color: #1d2024; background: #f4f5f7;
       margin: 0; padding: 32px 16px; }
main { max-width: 860px; margin: 0 auto; background: #fff; border-radius: 12px; padding: 32px 40px;
       box-shadow: 0 2px 14px rgba(0,0,0,.08); }
h1 { font-size: 24px; margin: 0 0 2px; word-break: break-all; }
h2 { font-size: 17px; margin: 28px 0 8px; padding-bottom: 4px; border-bottom: 1px solid #e3e5e8; }
.sub { color: #5d646d; margin: 0; }
.verdict { display: flex; align-items: center; gap: 16px; margin: 20px 0 8px; padding: 14px 18px;
           border-radius: 10px; background: #f6f7f9; border-left: 5px solid #8a9099; }
.verdict.good { border-left-color: #2f9e6a; } .verdict.warn { border-left-color: #c98a22; }
.verdict.bad { border-left-color: #d0453d; }
.score { font-size: 30px; font-weight: 700; min-width: 64px; text-align: center; }
.verdict strong { font-size: 17px; display: block; }
.pictures { display: flex; gap: 12px; margin: 16px 0 4px; }
.pictures figure { flex: 1; margin: 0; text-align: center; background: #f6f7f9; border-radius: 10px; padding: 8px; }
.pictures img { width: 100%; height: auto; display: block; }
.pictures figcaption { color: #5d646d; font-size: 12px; margin-top: 4px; }
table { border-collapse: collapse; width: 100%; }
td { padding: 5px 8px; border-bottom: 1px solid #eef0f2; vertical-align: top; }
td:first-child { color: #5d646d; width: 38%; }
ul.issues { list-style: none; padding: 0; margin: 0; }
ul.issues li { padding: 8px 12px; margin: 6px 0; border-radius: 8px; background: #f6f7f9; border-left: 4px solid #8a9099; }
ul.issues li.critical { border-left-color: #d0453d; } ul.issues li.warning { border-left-color: #c98a22; }
ul.issues li.ok { border-left-color: #2f9e6a; }
.tag { font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em; color: #5d646d; }
.muted { color: #5d646d; }
ol.changes { padding-left: 20px; }
footer { margin-top: 32px; color: #5d646d; font-size: 12px; border-top: 1px solid #e3e5e8; padding-top: 12px; }
@media print { body { background: #fff; padding: 0; } main { box-shadow: none; padding: 0; } }
"""


def _rows(pairs) -> str:
    return "<table>" + "".join(f"<tr><td>{_esc(k)}</td><td>{_esc(v)}</td></tr>" for k, v in pairs if v is not None) + "</table>"


def _section_missing(section: dict) -> str:
    return f'<p class="muted">{_esc(section.get("why") or _t("not_measured"))}</p>'


def render_html(doc: dict) -> str:
    """The report as one HTML page, pictures and all."""
    m = doc["model"]
    score = doc.get("score")
    tone = "good" if (score or 0) >= 80 else "warn" if (score or 0) >= 50 else "bad"
    parts = ["<!DOCTYPE html>", f'<html lang="{i18n.language()}"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             f"<title>{_esc(_t('page_title', file=doc['file']))}</title><style>{CSS}</style></head><body><main>",
             f"<h1>{_esc(doc['file'])}</h1>",
             f'<p class="sub">{_esc(_t("subtitle", generated=doc["generated"], version=doc["version"]))}</p>',
             f'<div class="verdict {tone}"><div class="score">{_esc(score if score is not None else "–")}</div>'
             f'<div><strong>{_esc(doc.get("verdict", ""))}</strong><span class="muted">{_esc(doc.get("summary", ""))}'
             "</span></div></div>"]

    pictures = doc.get("pictures") or []
    if pictures:
        parts.append('<div class="pictures">' + "".join(
            f'<figure><img alt="{_esc(p["caption"])}" src="data:image/png;base64,{p["png_base64"]}">'
            f'<figcaption>{_esc(p["caption"])}</figcaption></figure>' for p in pictures) + "</div>")

    size = m["size_mm"]
    parts.append(f"<h2>{_esc(_t('h_model'))}</h2>")
    parts.append(_rows([
        (_t("size"), _t("size_value", x=_n(size[0]), y=_n(size[1]), z=_n(size[2]))),
        (_t("made_in"), m["unit_words"]),
        (_t("volume"), _t("volume_value", value=_n(m['volume_cm3'], 2)) if m["watertight"] else _t("volume_open")),
        (_t("surface"), _t("surface_value", value=_n(m['area_cm2'], 1))),
        (_t("triangles"), i18n.number(m['faces'])),
        (_t("pieces"), i18n.number(m['pieces']) if m["pieces"] == 1
         else _t("pieces_value", count=m["pieces"], n=i18n.number(m['pieces']))),
        (_t("closed"), _t("yes") if m["watertight"] else _t("no")),
        (_t("colours"), m["colours"]),
    ]))

    parts.append(f"<h2>{_esc(_t('h_health'))}</h2>")
    issues = doc.get("issues") or []
    if not issues:
        parts.append(f'<ul class="issues"><li class="ok"><strong>{_esc(_t("no_problems"))}</strong> '
                     f"{_esc(_t('no_problems_detail'))}</li></ul>")
    else:
        parts.append('<ul class="issues">' + "".join(
            f'<li class="{_esc(i["severity"])}"><span class="tag">'
            f'{_esc(_t("severity." + i["severity"]) if i["severity"] in SEVERITY_WORD else "")}</span>'
            f'<br><strong>{_esc(i["title"])}</strong>. {_esc(i["detail"])}</li>' for i in issues) + "</ul>")

    parts.append(f"<h2>{_esc(_t('h_bed'))}</h2>")
    base, over = doc["base"], doc["overhangs"]
    rows = []
    if base.get("ok"):
        rows.append((_t("base"), base["words"]))
    else:
        rows.append((_t("base"), base.get("why")))
    if over.get("ok"):
        rows.append((_t("overhangs_leaning", degrees=_n(over['threshold_deg'], 0)),
                     _t("overhangs_none") if over["support_area_cm2"] < 0.05 else
                     _t("overhangs_area", area=_n(over['support_area_cm2'], 1))))
        rows.append((_t("islands"), i18n.number(over['islands'])))
    else:
        rows.append((_t("overhangs"), over.get("why")))
    parts.append(_rows(rows))

    printer = doc["printer"]
    parts.append(f"<h2>{_esc(_t('h_printer'))}</h2>")
    if printer.get("ok"):
        parts.append(_rows([
            (_t("printer"), printer["name"]),
            (_t("verdict"), printer["verdict"]),
            (_t("fits"), printer["fits"]),
            (_t("narrowest"), printer.get("narrowest")),
            (_t("thinnest"), printer.get("thinnest")),
        ]))
        if printer.get("issues"):
            parts.append('<ul class="issues">' + "".join(
                f'<li class="{_esc(i["severity"])}"><strong>{_esc(i["title"])}</strong>. {_esc(i["detail"])}</li>'
                for i in printer["issues"]) + "</ul>")
        for doubt in printer.get("doubts") or []:
            parts.append(f'<p class="muted">{_esc(_t("not_confirmed", doubt=doubt))}</p>')
    else:
        parts.append(_section_missing(printer))

    cost = doc["cost"]
    parts.append(f"<h2>{_esc(_t('h_cost'))}</h2>")
    if cost.get("ok"):
        parts.append(_rows([
            (_t("material"), cost["material"]),
            (_t("amount"), cost["amount"]),
            (_t("cost"), cost.get("cost")),
            (_t("print_time"), cost["time"]),
        ]))
        for note in cost.get("notes") or []:
            parts.append(f'<p class="muted">{_esc(note)}</p>')
    else:
        parts.append(_section_missing(cost))

    parts.append(f"<h2>{_esc(_t('h_changes'))}</h2>")
    changes = doc.get("changes") or []
    if len(changes) <= 1:
        parts.append(f'<p class="muted">{_esc(_t("no_changes"))}</p>')
    else:
        parts.append('<ol class="changes">' + "".join(
            f"<li>{_esc(c['words'])} <span class=\"muted\">{_esc(_t('change_score', score=c['score']))}</span></li>"
            for c in changes) + "</ol>")

    parts.append(f"<footer>{_esc(_t('footer', version=doc['version'], generated=doc['generated']))}</footer>")
    parts.append("</main></body></html>")
    return "\n".join(parts)


def write(doc: dict, path: str) -> None:
    """Write the report as HTML at `path`, or as JSON when it ends in .json (pictures left out)."""
    if path.lower().endswith(".json"):
        plain = {k: v for k, v in doc.items() if k != "pictures"}
        text = json.dumps(plain, indent=2, default=str)
    else:
        text = render_html(doc)
    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    part = f"{path}.{os.getpid()}.part"
    with open(part, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(part, path)


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def png_b64(raw: str) -> str:
    """A snapshot's base64 PNG, checked to be one (so the page never carries anything else)."""
    data = base64.b64decode(raw, validate=True)
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("not a PNG")
    return raw
