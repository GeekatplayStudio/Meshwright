"""
What the nodes say: the repair, reduction, comparison and print reports, in plain words.

Geekatplay Studio - Vladimir Chopine - geekatplay.com
"""
from PIL import Image, ImageDraw, ImageFont

RULE = "=" * 60
COMPARED = (("Triangles", "face_count"), ("Points", "vertex_count"), ("Separate pieces", "body_count"),
            ("Closed solid", "is_watertight"), ("Open holes", "holes"), ("Open edges", "boundary_edges"),
            ("Edges shared by 3+ faces", "nonmanifold_edges"), ("Faces turned the wrong way", "wrong_way_faces"),
            ("Faces with no area", "degenerate_faces"), ("Doubled faces", "duplicate_faces"),
            ("Sliver triangles", "sliver_faces"))


def said(value):
    if isinstance(value, bool):
        return "yes" if value else "no"
    return f"{value:,}" if isinstance(value, int) else str(value)


def heading(title):
    return [RULE, f"  MESHWRIGHT STUDIO - {title}", RULE]


def scores(before, after):
    return [f"Print readiness: {before['score']}/100 ({before['verdict']})  -->  "
            f"{after['score']}/100 ({after['verdict']})"]


def differences(before, after):
    """Every measurement that changed."""
    lines = []
    for label, key in COMPARED:
        old, new = before["stats"].get(key), after["stats"].get(key)
        if old != new and old is not None and new is not None:
            lines.append(f"  {label + ':':<28}{said(old)}  -->  {said(new)}")
    return lines or ["  Nothing changed."]


def problems(analysis):
    lines = [f"  {n}. [{i.get('severity', 'info').upper()}] {i.get('title', '')}: {i.get('detail', '')}"
             for n, i in enumerate(analysis.get("issues") or [], 1)]
    return lines or ["  Nothing: the model is fine."]


def repair_report(before, after, fixes, method, passes):
    lines = heading("REPAIR REPORT") + scores(before, after)
    lines += [f"Passes: {passes}   Strongest engine needed: {method}", "", "WHAT WAS WRONG BEFORE"]
    lines += problems(before) + ["", "WHAT WAS DONE"]
    lines += [f"  * {f.get('stage', 'Repair')}: {f.get('description', '')}" for f in fixes] or ["  Nothing needed changing."]
    return "\n".join(lines + ["", "BEFORE  -->  AFTER"] + differences(before, after) + [RULE])


def compare_report(before, after):
    lines = heading("BEFORE & AFTER COMPARISON") + scores(before, after) + ["", "WHAT CHANGED"]
    return "\n".join(lines + differences(before, after) + ["", "STILL TO LOOK AT"] + problems(after) + [RULE])


def reduction_report(answer, start, closed):
    info = answer["info"]
    final = info["final_faces"]
    lines = heading("REDUCTION REPORT") + [
        f"Method:            {info.get('method_used', '')}", f"Triangles before:  {start:,}",
        f"Triangles after:   {final:,}", f"Removed:           {100 * (1 - final / max(start, 1)):.1f}%",
        f"Closed solid:      {said(closed)}"]
    moved = info.get("deviation") or {}
    if moved.get("max_mm") is not None:
        lines.append(f"Surface moved by:  {moved['mean_mm']:g} on average, {moved['max_mm']:g} at most "
                     f"({moved['relative_pct']:g}% of the model's size)")
    if (moved.get("lost_pct") or 0) >= 5:
        lines.append("Some fine detail was lost. Keep more triangles if you can see it.")
    return "\n".join(lines + [RULE])


SIGNS = {"done": "OK", "skipped": "--", "kept": "KEPT", "advice": "LOOK", "failed": "FAILED"}


def flow_report(flow):
    """What Make Printable did, step by step."""
    size = " x ".join(f"{v:g}" for v in flow["after"]["size_mm"])
    lines = heading("MAKE PRINTABLE") + [
        f"Printer: {flow['printer']}", f"Size: {size} mm",
        f"Print readiness: {flow['before']['score']}/100  -->  {flow['after']['score']}/100", ""]
    lines += [f"  [{SIGNS.get(step['status'], step['status'])}] {step['title']}: {step.get('detail', '')}"
              for step in flow["steps"]]
    return "\n".join(lines + [RULE])


def check_report(report, estimate, why_no_estimate=""):
    """Whether it prints on one printer, and what it costs."""
    printer, fit = report["printer"], report.get("fit") or {}
    lines = heading("PRINT CHECK") + [f"Printer: {printer['name']} ({printer['basis']})", f"Verdict: {report['verdict']}"]
    if fit:
        size, room = (" x ".join(f"{v:g}" for v in fit[key]) for key in ("size_mm", "build_mm"))
        lines.append(f"Fits the printer: {said(bool(fit['fits']))} (the largest part is {size} mm, the printer takes "
                     f"{room} mm)")
    if (report.get("wall") or {}).get("thinnest_mm") is not None:
        lines.append(f"Thinnest wall: {report['wall']['thinnest_mm']:g} mm")
    lines += [f"  * {i.get('title', '')}: {i.get('detail', '')}" for i in report.get("issues") or []]
    lines += ["", "ROUGH ESTIMATE (supports not counted)"]
    if not estimate:
        return "\n".join(lines + [f"  {why_no_estimate}", RULE])
    if estimate["technology"] == "resin":
        lines.append(f"  Resin:     {estimate['ml']:g} ml")
    else:
        lines.append(f"  Filament:  {estimate.get('total_g', estimate['grams']):g} g of {estimate['material']}")
    lines.append(f"  Time:      {estimate['duration']}")
    if estimate.get("cost") is not None:
        lines.append(f"  Cost:      {estimate['cost']:.2f} (in the currency of the price you typed)")
    return "\n".join(lines + [RULE])


def colour_report(path, paint, saved):
    """Each filament or mix of a colour print, and how to open the file."""
    lines = heading("COLOUR PRINT") + [f"Saved: {path}", "", "COLOURS"]
    for entry in paint["palette"]:
        line = f"  {entry['slot']}. {entry['hex']} {entry.get('name', '')}"
        if entry.get("share") is not None:
            line += f", {100 * entry['share']:.0f}% of the surface"
        mix = (entry.get("recipe") or {}).get("words")
        lines.append(line + (f" = {mix}" if mix else ""))
    notes = list(paint.get("notes") or []) + list(saved.get("notes") or [])
    if notes:
        lines += ["", "GOOD TO KNOW"] + [f"  * {note}" for note in notes]
    lines += ["", "IN THE SLICER"] + [f"  {n}. {step}" for n, step in enumerate(saved.get("slicer_steps") or [], 1)]
    return "\n".join(lines + [RULE])


def hollow_report(made):
    lines = heading("HOLLOWED") + [
        f"Resin: {made['solid_ml']:g} ml  -->  {made['hollow_ml']:g} ml ({100 * made['saved_share']:.0f}% less)",
        f"Wall: {made['thinnest_mm']:.2f} mm at its thinnest, {made['mean_mm']:.2f} mm on average",
        f"Hollows: {made['cavities']}   Drain holes: {made['holes']}"]
    return "\n".join(lines + [made[key] for key in ("cup_warning", "note") if made.get(key)] + [RULE])


def plinth_report(made):
    lines = heading("PLINTH") + [f"{made['shape'].capitalize()} plinth, {made['width_mm']:g} x {made['depth_mm']:g} mm and "
                                 f"{made['height_mm']:g} mm high"]
    lines += [f"Name: {made['text']}"] if made.get("text") else []
    return "\n".join(lines + ([made["warning"]] if made.get("warning") else []) + [RULE])


def side_by_side(before, after):
    """Two pictures of one size as one, named."""
    gap, (width, height) = 4, before.size
    sheet = Image.new("RGB", (width * 2 + gap, height), (90, 90, 90))
    for n, (name, picture) in enumerate((("Before", before), ("After", after))):
        picture = picture.convert("RGB")
        try:
            font = ImageFont.load_default(size=max(14, height // 24))
        except TypeError:                                   # Pillow before 10.1 has one size
            font = ImageFont.load_default()
        ImageDraw.Draw(picture).text((14, 12), name, font=font, fill=(255, 255, 255), stroke_width=2,
                                     stroke_fill=(20, 24, 28))
        sheet.paste(picture, (n * (width + gap), 0))
    return sheet
