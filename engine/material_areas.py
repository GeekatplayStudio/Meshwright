"""
Material areas: a model printed in different filaments from its outside to its inside. One
or more skins, each with a thickness of its own (a soft skin on a hard inside, or three
skins round a light core), saved as one 3MF a slicer opens as one object in named parts,
each already given its filament. The first skin can be added on the outside instead (a
coat): the model then grows by it all round.

How:

* **A skin** is one distance, typed by the person, the same everywhere. Each surface
  between two parts is worked out once, on the whole model in 3D: inwards by the code that
  finds the wall of a hollowed model (`hollow.plan`), outwards by `grown`. Depths are always
  measured from the model's own surface, so no skin adds up the errors of the one before.
* **Nothing is cut.** A part is the surface round it facing outwards and the surface within
  it facing inwards, and its neighbour has that same surface the other way round. So two
  parts share one surface exactly: no gap, no overlap, and they add up to the model. The
  model's own faces are used as they are, every one.
* **The file** holds one object made of parts (3MF components), and says in
  `Metadata/model_settings.config` which filament each part prints in: the place Bambu
  Studio and Orca Slicer keep it (read, not copied). Like every 3MF Meshwright writes, it
  says nothing about the printer, so the printer and spools set up in the slicer stay.
  A slicer that opens a file without printer settings keeps a part's name and filament
  and drops its other settings (Bambu Studio 2.9.2, Plater.cpp). So infill, nozzle sizes
  and beam interlocking are for the person to set: they are kept as notes, and `advice`
  says what to set where.

Everything here works on plain arrays and knows nothing of the service; lengths are in
the model's units, `unit_mm` says how many millimetres one is.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import zipfile
from xml.sax.saxutils import quoteattr

import numpy as np

from engine import atomic_file, i18n
from engine import colour_export as CE
from engine import filament_colours as FC
from engine import hollow as H

# A skin, in mm: the default and the range offered. 0.6 mm is three lines of a 0.2 mm
# nozzle; thinner than that a skin is not a part of its own but a coloured line.
SKIN_MM = 2.0
SKIN_MIN_MM, SKIN_MAX_MM = 0.6, 10.0
MAX_SKINS = 6
# Filament numbers a part can be given: as many as a 3MF of ours holds.
MAX_FILAMENT = FC.MAX_FILAMENTS
# What the parts can be said to be made of: for their names in the slicer and the advice.
MATERIALS = ("PLA", "PETG", "ABS", "ASA", "TPU", "PA", "PC", "Other")
NOZZLES = (0.2, 0.4, 0.6, 0.8)
# The parts' colours until the person picks their own, from the outside in.
COLOURS = ("#4FA3C7", "#E08A3C", "#7DB46C", "#C66B9E", "#D9C24E", "#8C7BD1", "#B9BEC6")
# Each part is drawn with at most about this many triangles: it is only a picture.
SHOWN_FACES = 40_000
# The grid each surface is made on: at most this share of the skins beside it.
SKIN_VOXEL = 0.4
# On a big model the grid is held to hollow.MAX_CELLS instead. A skin thinner than this many
# of its cells is refused: 0.6 mm is made up to a box of about 290 mm each way.
SKIN_CELLS = 0.7
# A coat lighter by this share of its triangles is tried first, as a hollow's shell is.
COAT_KEEP = (0.15, 0.35, 0.6)


class MaterialError(Exception):
    """
    The model cannot be given these skins; the message says why, in words. `code` (an id
    in ui/locales) says which message it is, so the window can tell one that Repair puts
    right without reading the words, which are in the person's language.
    """

    def __init__(self, message: str = "", code: str | None = None):
        super().__init__(message)
        self.code = code


# Why the inside cannot be found, by HollowError's `why`; each is the id of its message.
_WHY = {
    "open": "engine.materials.why.open",
    "hollow": "engine.materials.why.hollow",
    "inside-out": "engine.materials.why.inside_out",
}


def why_error(why: str) -> MaterialError:
    """The MaterialError for one of _WHY's reasons, its message and its code."""
    return MaterialError(i18n.t(_WHY[why]), code=_WHY[why])


# The units a number asked for may be in, as _number is given them.
_UNIT_IDS = {" mm": "engine.materials.unit.mm", " %": "engine.materials.unit.percent"}


def _g(x) -> str:
    """A number as f"{x:g}" writes it, with a decimal comma in Russian."""
    text = f"{x:g}"
    return text if i18n.language() == "en" else text.replace(".", ",")


def _part_key(name: str) -> str:
    """The window's key for a part's name (ui/js/materials.js partKey), or ""."""
    if name in ("Inside", "Coat", "Skin"):
        return name.lower()
    return "skin_n" if re.fullmatch(r"Skin \d+", str(name)) else ""


def _say(name: str, form: str) -> str:
    """A part's name in words: `form` "part" as a name ("Skin 2"), "of" in a sentence ("the skin").
    The names themselves ('Coat', 'Skin 2', 'Inside') stay English: they are written into the 3MF."""
    key = _part_key(name)
    return i18n.t(f"materials.{form}.{key}", n=str(name).replace("Skin ", "")) if key else str(name)


# ---------------------------------------------------------------------- what was asked
def _number(value, what: str, low: float, high: float, unit: str = "", usual=None, whole: bool = False):
    """The number asked for. Out of range it is refused, not moved into it: a skin or a
    filament other than the one asked for would be found out only on the printer."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return usual
    try:
        v = float("nan") if isinstance(value, (bool, np.bool_)) else float(value)
    except (TypeError, ValueError, OverflowError):
        v = float("nan")
    if not low <= v <= high or (whole and v != int(v)):         # not a number at all lands here too
        raise MaterialError(i18n.t("engine.materials.choose", what=what, low=_g(low), high=_g(high),
                                   unit=i18n.t(_UNIT_IDS[unit]) if unit else "",
                                   whole=i18n.t("engine.materials.whole") if whole else ""))
    return v


def material(value) -> str:
    """One of MATERIALS however it was typed, "Other" for any other, "" when not said."""
    text = str(value or "").strip()
    return {m.lower(): m for m in MATERIALS}.get(text.lower(), "Other") if text else ""


def asked(skins, inside=None, add_outside: bool = False) -> list[dict]:
    """
    The parts asked for, from the outside in, made safe: [{name, mm (None for the inside),
    filament, material, colour, infill (% or None), nozzle_mm (or None)}]. `skins` and
    `inside` are dicts with those keys, any of them left out. What is not said is not made
    up: only the filament number (its place from the outside) and the colour have a default.
    """
    skins = [{}] if skins is None else skins
    if not isinstance(skins, (list, tuple)) or not all(isinstance(s, dict) for s in skins):
        raise MaterialError(i18n.t("engine.materials.skins_list"))
    if not 1 <= len(skins) <= MAX_SKINS:
        raise MaterialError(i18n.t("engine.materials.skins_count", count=MAX_SKINS, most=MAX_SKINS))
    if inside is not None and not isinstance(inside, dict):
        raise MaterialError(i18n.t("engine.materials.inside_given"))
    parts = []
    for k, said in enumerate([*skins, inside or {}]):
        last = k == len(skins)
        coats = 1 if add_outside else 0
        name = "Inside" if last else "Coat" if k < coats else "Skin" if len(skins) - coats == 1 else f"Skin {k + 1 - coats}"
        of = _say(name, "of")
        filament = _number(said.get("filament"), i18n.t("engine.materials.what.filament", of=of), 1, MAX_FILAMENT,
                           usual=k + 1, whole=True)
        nozzle = _number(said.get("nozzle_mm"), i18n.t("engine.materials.what.nozzle", of=of), 0.1, 2.0, " mm")
        colour = str(said.get("colour") or "").strip()
        parts.append({
            "name": name, "filament": int(filament), "material": material(said.get("material")),
            "mm": None if last else round(_number(said.get("mm"), i18n.t("engine.materials.what.thickness", of=of),
                                                  SKIN_MIN_MM, SKIN_MAX_MM, " mm", SKIN_MM), 3),
            "infill": _number(said.get("infill"), i18n.t("engine.materials.what.infill", of=of), 0, 100, " %"),
            "nozzle_mm": nozzle,
            "colour": colour.upper() if re.fullmatch(r"#[0-9A-Fa-f]{6}", colour) else COLOURS[k % len(COLOURS)]})
    sizes: dict[int, set] = {}
    for p in parts:
        if p["nozzle_mm"]:
            sizes.setdefault(p["filament"], set()).add(p["nozzle_mm"])
    for filament, found in sizes.items():
        if len(found) > 1:
            raise MaterialError(i18n.t("engine.materials.two_nozzles", filament=filament,
                                       sizes=i18n.t("engine.materials.and").join(_g(n) for n in sorted(found))))
    return parts


# ---------------------------------------------------------------------- the surfaces
def _volume(vertices, faces) -> float:
    if not len(faces):
        return 0.0
    tri = (vertices - (vertices.min(axis=0) + vertices.max(axis=0)) / 2.0)[faces]    # right far from the origin too
    return float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0)


def _used_only(vertices, faces):
    used = np.unique(faces)
    remap = np.full(len(vertices), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return vertices[used], remap[faces]


def _tree(points):
    from scipy.spatial import cKDTree
    return cKDTree(points, leafsize=48, balanced_tree=False, compact_nodes=False)


def _even(h: float, skin: float) -> None:
    """Refuse a skin too thin for a grid of `h`, before any of the work."""
    if skin < SKIN_CELLS * h:
        raise MaterialError(i18n.t("engine.materials.too_thin_at_least", mm=_g(np.ceil(SKIN_CELLS * h * 10) / 10)))


def _voxels(extents_mm, skins, add_outside: bool) -> list[float]:
    """The grid each surface within the model is made on, skins thinner than it refused. Fine
    enough for the surface after a skin: a quarter of its depth, as for a hollow, and a share
    of the skins on either side of it, whose thickness it decides. One near enough to the one
    before is the same one, so its grid is used again."""
    inner = skins[1:] if add_outside else skins
    if add_outside:
        _even(H.voxel_for(extents_mm + 2 * skins[0], skins[0]), skins[0])
    voxels: list[float] = []
    for k, depth in enumerate(np.cumsum(inner)):
        beside = min(inner[k:k + 2])
        h = H.voxel_for(extents_mm, min(float(depth), beside * SKIN_VOXEL / H.VOXEL_SHARE))
        _even(h, beside)
        voxels.append(voxels[-1] if voxels and h / 1.3 <= voxels[-1] <= h * 1.02 else h)
    return voxels


def expected_seconds(extents_mm, faces: int, skins_mm, add_outside: bool = False) -> float:
    """About how long `split` takes: it follows the grid (the model's size and the thinnest
    skin) and how many surfaces are made, hardly the triangles. 12 s for each surface on a full
    grid, three times that where a skin is under two cells thick (measured on 50 to 400 mm
    models, 4 to 108 s; large flat faces are the slowest, rounded models take about half)."""
    extents = np.asarray(extents_mm, dtype=np.float64)
    skins = [float(s) for s in skins_mm]
    made = list(zip(_voxels(extents, skins, add_outside), skins[1:] if add_outside else skins))
    if add_outside:
        extents = extents + 2 * skins[0]
        made.append((H.voxel_for(extents, skins[0]), skins[0]))
    return 0.5 + 3e-6 * faces + sum(12.0 * min(1.0, float(np.prod(extents / h)) / H.MAX_CELLS) * (3 if s < 2 * h else 1)
                                    for h, s in made)


def _made_one(vertices, faces) -> tuple:
    """
    The pieces of a model that run into each other made one, so that skins go round them all
    and no place is in two parts: (vertices, faces, how much was counted more than once, pieces
    hidden in others and so gone). As it was, with 0 and 0, where no pieces do: one wholly inside
    another is `split`'s own to leave out. As it was, with None, when that cannot be told.
    """
    label, n = H._components(faces, len(vertices))
    if n < 2:
        return vertices, faces, 0.0, 0
    import manifold3d as m3

    try:
        solids = []
        for k in range(n):
            pv, pf = _used_only(vertices, faces[label == k])
            solids.append(m3.Manifold(m3.Mesh64(np.ascontiguousarray(pv, dtype=np.float64),
                                                np.ascontiguousarray(pf, dtype=np.uint64))).as_original())
        if any(s.status() != m3.Error.NoError for s in solids):
            return vertices, faces, None, 0
        # Facing inwards (the wall of a closed space, a speck inside out): kept as it is, for `split` to judge.
        inwards = np.isin(label, [k for k, s in enumerate(solids) if s.volume() <= 0])
        solids = [s for s in solids if s.volume() > 0]
        if not solids:
            return vertices, faces, None, 0
        one = m3.Manifold.batch_boolean(solids, m3.OpType.Add)
        mesh = one.to_mesh64()
        seen = {int(i) for i, many in zip(mesh.run_original_id, np.diff(mesh.run_index)) if many}
        hidden = [s for s in solids if s.original_id() not in seen]
        twice = sum(s.volume() for s in solids) - one.volume()
        if twice - sum(s.volume() for s in hidden) <= 1e-6 * one.volume():
            return vertices, faces, 0.0, 0
        v, f = np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts).astype(np.int64)
        if not len(f) or not H._closed(f):
            return vertices, faces, None, 0
        if inwards.any():
            iv, i = _used_only(vertices, faces[inwards])
            v, f = np.vstack([v, iv]), np.vstack([f, i + len(v)])
        return v, f, twice, len(hidden)
    except Exception:                                   # noqa: BLE001 - either manifold3d may refuse a piece
        return vertices, faces, None, 0


def grown(vertices, faces, coat_mm: float, *, unit_mm: float = 1.0) -> dict:
    """
    The surface `coat_mm` outside the model, the same distance everywhere: {vertices, faces
    (facing outwards), thinnest_mm, closed (air spaces the coat shuts in)}. Made as the inner
    wall of a hollow is (`hollow.plan`), on the other side of the surface. Where it goes round
    an edge of the model it is a little thinner on a coarse grid: `thinnest_mm` says how much.
    """
    from skimage.measure import marching_cubes

    coat = float(coat_mm)
    v = np.asarray(vertices, dtype=np.float64) * float(unit_mm)
    f = np.asarray(faces, dtype=np.int64)
    low, high = v.min(axis=0), v.max(axis=0)
    h = H.voxel_for(high - low + 2 * coat, coat)
    _even(h, coat)
    pad = int(np.ceil(coat / h)) + 4
    lo = low - pad * h
    dims = np.ceil((high - low) / h).astype(np.int64) + 2 * pad + 1
    pts = H.surface_points(v, f, h * 0.25)
    cell = np.floor((pts - lo) / h).astype(np.int32)
    shell = np.zeros(dims, dtype=bool)
    shell[cell[:, 0], cell[:, 1], cell[:, 2]] = True
    del cell
    spacing = H.sample_spacing(h, coat)
    tree = _tree(pts if spacing <= h * 0.25 else H.surface_points(v, f, spacing))
    del pts
    outside = ~H._filled(shell)
    field = H._distance_inside(outside, h)                      # nought on the model's side
    band = np.nonzero(outside & (np.abs(field - coat) < 3 * h))
    field[band] = tree.query(lo + (np.stack(band, 1) + 0.5) * h, workers=-1)[0].astype(np.float32)
    del band
    if coat < 2 * h:
        H.near_surface(field, outside, shell, tree, lo, h, spacing)
    del outside, shell

    def thinnest(surface):
        return float(H._thinnest(*surface, tree, H.thin_to(coat))[0])

    found, tris, _, _ = marching_cubes(field, level=coat, spacing=(h, h, h), allow_degenerate=True)
    del field
    made = H._clean(found.astype(np.float64) + lo + 0.5 * h, tris.astype(np.int64))
    del found, tris
    least = thinnest(made)
    label, n = H._components(made[1], len(made[0]))
    volume = H._signed_volumes(made[0], made[1], label, n)
    keep = np.abs(volume) >= H.SPECK_MM3
    if not keep.all():
        made = _used_only(made[0], made[1][keep[label]])
    fs, size = H._simplifier(), _volume(*made)
    for share in COAT_KEEP if fs is not None and len(made[1]) >= H.SHELL_MIN_FACES else ():
        light = H._simplified(fs, *made, share)
        if light is None or len(light[1]) >= len(made[1]) or not H._closed(light[1]):
            continue
        if abs(_volume(*light) - size) > 0.005 * size or H._components(light[1], len(light[0]))[1] != int(keep.sum()):
            continue
        away = tree.query(light[0], workers=-1)[0]
        if away.max() > coat * 1.05 + h * 0.1 or H._crossings(*light).any():
            continue
        thin = thinnest(light)
        if thin >= min(least, coat) - 0.01 * coat:
            made, least = light, thin
            break
    return {"vertices": made[0] / float(unit_mm), "faces": made[1], "thinnest_mm": round(least, 3),
            "closed": int((volume[keep] < 0).sum())}


def split(vertices, faces, skins_mm, *, add_outside: bool = False, unit_mm: float = 1.0, progress=None) -> dict:
    """
    The parts for skins `skins_mm` thick, from the outside in, the model unchanged:
    {parts: [(vertices, faces) closed and facing outwards, or None where the model is nowhere
    thick enough for it], one for each skin and the inside last; mm3 and thinnest_mm, one for
    each part (None for the inside); whole: (the part whose first faces are the model's own,
    how many), pieces (separate insides), closed (air spaces a coat shuts in), buried_parts
    (pieces wholly inside another, left out: the parts around them fill their place),
    overlap_mm3 (what pieces running into each other shared: they are made one here; None when that
    could not be told), seconds}. `add_outside`: the first skin is added on the outside.
    """
    began = time.perf_counter()
    skins = [float(s) for s in skins_mm]
    for s in skins:
        if not SKIN_MIN_MM <= s <= SKIN_MAX_MM:
            raise MaterialError(f"Choose a skin from {SKIN_MIN_MM:g} to {SKIN_MAX_MM:g} mm thick.")
    unit = float(unit_mm)
    v = own_v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    # Worked out about the model's middle, and put back: far from the origin digits are lost.
    middle = (v.min(axis=0) + v.max(axis=0)) / 2.0 if len(v) else np.zeros(3)
    v = v - middle
    v, f, overlap, hidden = _made_one(v, f)
    if overlap:
        own_v = v + middle
    inner = skins[1:] if add_outside else skins
    depths = np.cumsum(inner)
    extents = (v.max(axis=0) - v.min(axis=0)) * unit if len(v) else np.zeros(3)
    voxels = _voxels(extents, skins, add_outside)

    buried_parts, pieces, surfaces, grids = 0, 1, [], {}
    say = progress or (lambda *_: None)
    try:
        for k, depth in enumerate(depths):
            # The corners stay numbered as they are until the last: the grid kept from one
            # depth to the next holds the faces it was made of.
            found = H.plan(v, f, wall_mm=float(depth), unit_mm=unit, voxel_mm=voxels[k], progress=progress,
                           limits=(SKIN_MIN_MM, SKIN_MAX_MM * MAX_SKINS), grids=grids)
            if k == 0 and found["buried_parts"]:
                f, buried_parts = np.delete(f, found["buried"], axis=0), found["buried_parts"]
            if not len(found["inner_faces"]):
                break
            pieces = len(found["cavities"])
            # It faces into the inside; a part has it round it, facing outwards.
            surfaces.append((np.asarray(found["inner_vertices"]), np.asarray(found["inner_faces"])[:, ::-1],
                             found["wall"]["min_mm"]))
        if not inner and not H._closed(f):
            raise why_error("open")
        if not inner and H._components(f, len(v))[1] > 1:          # a coat alone: which pieces lie in others
            check = H._grid(v * unit, f, max(H.voxel_for(extents, SKIN_MM), float(extents.max()) / 300), say)
            f, buried_parts = check["faces"], check["buried_parts"]
            del check
    except H.HollowError as why:
        # Closed, yet nothing of it lies clear of its surface: it is only very thin.
        if why.why != "open" or not H._closed(f):
            raise (why_error(why.why) if why.why in _WHY else MaterialError(str(why))) from why
    if buried_parts:
        own_v = _used_only(own_v, f)[0]
        v, f = _used_only(v, f)
    grids.clear()
    if _volume(v, f) < 0:
        f = f[:, ::-1]                                  # a model wholly inside out: turned, not refused

    rounds, closed = [(v, f)] + [s[:2] for s in surfaces], 0
    thinnest = [s[2] for s in surfaces[:1]]
    for h, before, after, skin in zip(voxels[1:], surfaces, surfaces[1:], inner[1:]):
        # Both were measured from the model's surface; this is the skin between them.
        tree = _tree(H.surface_points(before[0] * unit, before[1], H.sample_spacing(h, skin)))
        thinnest.append(round(float(H._thinnest(after[0] * unit, after[1], tree, H.thin_to(skin))[0]), 3))
    if add_outside:
        coat = grown(v, f, skins[0], unit_mm=unit)
        rounds.insert(0, (coat["vertices"], coat["faces"]))
        thinnest.insert(0, coat["thinnest_mm"])
        closed = coat["closed"]
    if any(t < 0.5 * s for t, s in zip(thinnest, skins)):
        raise MaterialError(i18n.t("engine.materials.too_thin"))

    parts, own = [], 1 if add_outside else 0
    placed = [(own_v if k == own else rv + middle, rf) for k, (rv, rf) in enumerate(rounds)]   # its own corners as they are
    for k, (rv, rf) in enumerate(placed):
        if k + 1 < len(rounds):
            nv, nf = placed[k + 1]
            parts.append((np.vstack([rv, nv]), np.vstack([rf, nf[:, ::-1] + len(rv)])))
        else:
            parts.append((rv, rf))
    size = [_volume(*r) * unit ** 3 for r in rounds] + [0.0]
    volumes = [a - b for a, b in zip(size, size[1:])]
    # Too few surfaces: the deepest one made is the last skin there is, and what lies within
    # it is that skin, so the skins after it and the inside are not there.
    missing = len(skins) + 1 - len(parts)
    return {"parts": parts + [None] * missing, "mm3": volumes + [0.0] * missing,
            "thinnest_mm": thinnest + [None] * (len(skins) + 1 - len(thinnest)),
            "whole": (own, len(f)), "pieces": pieces, "closed": closed,
            "buried_parts": buried_parts + hidden, "overlap_mm3": None if overlap is None else round(overlap * unit ** 3, 3),
            "seconds": round(time.perf_counter() - began, 2)}


# ---------------------------------------------------------------------- the picture
def halves(parts):
    """
    The parts cut open down the middle, for the window to draw: each a closed half, its cut
    face included, so every skin shows as a band of its colour. The half nearer the front
    (or the right, for a model deeper than it is wide) is taken away. A part that cannot be
    cut is shown whole.
    """
    import manifold3d as m3

    whole = [p for p in parts if p is not None]
    low = np.min([p[0].min(axis=0) for p in whole], axis=0)
    high = np.max([p[0].max(axis=0) for p in whole], axis=0)
    middle = (low + high) / 2.0
    way = (0.0, 1.0, 0.0) if high[0] - low[0] >= high[1] - low[1] else (-1.0, 0.0, 0.0)
    out = []
    for p in parts:
        half = None
        if p is not None:
            try:
                solid = m3.Manifold(m3.Mesh64(np.ascontiguousarray(p[0], dtype=np.float64),
                                              np.ascontiguousarray(p[1], dtype=np.uint64)))
                mesh = solid.trim_by_plane(way, float(np.dot(way, middle))).to_mesh64()
                half = (np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts).astype(np.int64))
            except Exception:                           # noqa: BLE001 - only a picture; either manifold3d may refuse
                half = None
            if half is None or not len(half[1]):
                half = p
        out.append(half)
    return out


def shape(part, most: int = SHOWN_FACES) -> dict:
    """A part as the window draws it: {vertices (float32 x, y, z), faces (uint32), as base64
    text, count}, with fewer triangles when it has more than `most` and that can be done."""
    v, f = (np.asarray(a) for a in part)
    if len(f) > most:
        simplify = H._simplifier()
        if simplify is not None:
            v, f = simplify.simplify(np.ascontiguousarray(v, dtype=np.float32), np.ascontiguousarray(f, dtype=np.int32),
                                     target_reduction=1.0 - most / len(f))
    text = lambda a, kind: base64.b64encode(np.ascontiguousarray(a, dtype=kind).tobytes()).decode("ascii")  # noqa: E731
    return {"vertices": text(v, "<f4"), "faces": text(f, "<u4"), "count": int(len(f))}


# ---------------------------------------------------------------------- the words
def part_name(part: dict) -> str:
    """ "Skin 1 (TPU)", "Inside": the part's name in the slicer's list (English: it is written into the file)."""
    return part["name"] if part["material"] in ("", "Other") else f"{part['name']} ({part['material']})"


def part_words(part: dict) -> str:
    """part_name in the person's language, for what is said rather than written ("Оболочка 1 (TPU)")."""
    name = _say(part["name"], "part")
    return name if part["material"] in ("", "Other") else f"{name} ({part['material']})"


def advice(parts) -> list[str]:
    """What to do in the slicer that the file cannot do by itself, a sentence or two each."""
    out = [i18n.t("engine.materials.advice.check")]
    if any(p["infill"] is not None for p in parts):
        out.append(i18n.t("engine.materials.advice.infill", parts=", ".join(
            i18n.t("engine.materials.advice.infill_part", name=_say(p["name"], "part"), infill=_g(p["infill"]))
            for p in parts if p["infill"] is not None)))
    nozzles = {p["filament"]: p["nozzle_mm"] for p in parts if p["nozzle_mm"]}
    if nozzles:
        out.append(i18n.t("engine.materials.advice.nozzles", nozzles=", ".join(
            i18n.t("engine.materials.advice.nozzle", filament=n, mm=_g(mm)) for n, mm in sorted(nozzles.items())))
                   + (i18n.t("engine.materials.advice.two_sizes") if len(set(nozzles.values())) > 1 else ""))
    kinds = {p["material"] for p in parts}
    if len(kinds) > 1:
        out.append(i18n.t("engine.materials.advice.interlock"))
    if "TPU" in kinds:
        out.append(i18n.t("engine.materials.advice.tpu"))
    return out


def doubts(parts) -> list[str]:
    """What looks wrong in what was asked, to be looked at before printing. Nothing is changed."""
    out = []
    for p in parts:
        nozzle = p["nozzle_mm"]
        if nozzle and p["material"] == "TPU" and nozzle < 0.4:
            out.append(i18n.t("engine.materials.doubt.tpu", name=_say(p["name"], "part"), nozzle=_g(nozzle)))
        if nozzle and p["mm"] is not None and p["mm"] < 2 * nozzle - 1e-9:
            out.append(i18n.t("engine.materials.doubt.thin", name=_say(p["name"], "part"), mm=_g(p["mm"]),
                              nozzle=_g(nozzle)))
    return out


# ---------------------------------------------------------------------- the file
def write_3mf(parts, path: str, name: str = "", whole=None) -> int:
    """
    Write `parts`, [{vertices (mm), faces, name, filament (1-based), hex}], as one object made
    of those parts, each with its filament. `whole` (part, faces): that
    part's first `faces` triangles are the model as it was, so Meshwright opens the file as that
    model again (threemf._whole_model). Returns how many triangles were written. The file is written
    beside its name and moved into place when it is whole.
    """
    if not parts:
        raise ValueError("There are no parts to write.")
    name = name or os.path.splitext(os.path.basename(path))[0] or "Model"
    quoted = [quoteattr(str(p["name"])) for p in parts]
    top = len(parts) + 1
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with atomic_file.replacing(path) as temporary, \
            zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=CE.MODEL_LEVEL) as archive:
        archive.writestr("[Content_Types].xml", CE.CONTENT_TYPES)
        archive.writestr("_rels/.rels", CE.RELS)
        with archive.open("3D/3dmodel.model", "w", force_zip64=True) as out:
            writer = CE._Writer(out)
            put = writer.put
            try:
                put('<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<model unit="millimeter" xml:lang="en-US" '
                    'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
                    'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">\n'
                    f' <metadata name="Application">{CE.APPLICATION}</metadata>\n'
                    ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
                    f' <metadata name="Title">{quoteattr(name)[1:-1]}</metadata>\n'
                    ' <metadata name="Designer">Meshwright</metadata>\n'
                    ' <resources>\n')
                for number, (part, title) in enumerate(zip(parts, quoted), start=1):
                    v = np.asarray(part["vertices"], dtype=np.float64)
                    f = np.asarray(part["faces"], dtype=np.int64)
                    put(f'  <object id="{number}" name={title} type="model">\n   <mesh>\n    <vertices>\n')
                    for start in range(0, len(v), CE.BLOCK):
                        put(CE._vertex_lines(v[start:start + CE.BLOCK]))
                    put('    </vertices>\n    <triangles>\n')
                    line = '     <triangle v1="%d" v2="%d" v3="%d"/>\n'
                    for start in range(0, len(f), CE.BLOCK):
                        block = f[start:start + CE.BLOCK]
                        put((line * len(block)) % tuple(block.reshape(-1).tolist()))
                    put('    </triangles>\n   </mesh>\n  </object>\n')
                put(f'  <object id="{top}" name={quoteattr(name)} type="model">\n   <components>\n'
                    + "".join(f'    <component objectid="{n}"/>\n' for n in range(1, top))
                    + '   </components>\n  </object>\n </resources>\n <build>\n'
                    f'  <item objectid="{top}" printable="1"/>\n </build>\n</model>\n')
            except BaseException:
                writer.close(failed=True)
                raise
            writer.close()
        # The object's own filament is the first part's; every part then names its own.
        archive.writestr("Metadata/model_settings.config", (
            '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
            f'  <object id="{top}">\n    <metadata key="name" value={quoteattr(name)}/>\n'
            f'    <metadata key="extruder" value="{int(parts[0]["filament"])}"/>\n'
            + "".join(f'    <part id="{n}" subtype="normal_part">\n      <metadata key="name" value={title}/>\n'
                      f'      <metadata key="extruder" value="{int(part["filament"])}"/>\n    </part>\n'
                      for n, (part, title) in enumerate(zip(parts, quoted), start=1))
            + '  </object>\n</config>\n'))
        archive.writestr(CE.PALETTE_ENTRY, json.dumps({
            "written_by": "Meshwright",
            "about": "Filament colours of this model's parts, for Meshwright to read back.",
            "whole": None if whole is None else {"part": int(whole[0]), "faces": int(whole[1]), "of": len(parts)},
            "filaments": [{"slot": n, "hex": p["hex"], "name": str(p["name"])}
                          for n, p in sorted({int(p["filament"]): p for p in reversed(parts)}.items())],
        }, indent=1))
    return int(sum(len(p["faces"]) for p in parts))
