"""
A plinth under the model, with a name plate on it if you like (roadmap 2.6.1).

How it is made, so the model's own faces stay as they were:
  1. The model is cut flat a little above its lowest point (engine/cut.py, the same
     cut as Cut flat bottom), so it sinks that far into the plinth and stands on it
     where it touched. Every face the cut misses keeps its corners, its texture
     coordinates, its colour and its filament exactly.
  2. The cut's own cap is left off. In its place the plinth's top is one flat face
     round the model: the plinth's outline with the model's cut outlines as holes
     (and the middle of a hollow foot filled again), triangulated by manifold3d with
     no corners added, so it meets the model's faces corner for corner. Model and
     plinth are one closed solid with no boolean, however finely the model is made.
  3. The plinth stands below that: straight sides, a small chamfer round its top edge
     (kinder to hands and to the first layers), and a flat bottom on the plate.
  4. A name, if given, is set in the bundled font (engine/text_mesh.py) on the top in
     front of the model (towards -Y, the front of a printer's plate), raised from it
     or engraved into it, its outlines again holes in the top face.

Shapes: "round" (the smallest circle round the model, plus the margin), "rectangle"
(the model's box plus the margin, corners rounded by the margin) and "outline" (the
model's own outline seen from above, made convex, plus the margin).

Sizes are in millimetres; `unit_mm` is how many millimetres one model unit is.
"""
from __future__ import annotations

import math

import numpy as np

SHAPES = ("round", "rectangle", "outline")
STYLES = ("raised", "engraved")
MARGIN_MM = 5.0             # plinth beyond the model, all round
HEIGHT_MM = 5.0             # how tall the plinth is
SINK_MM = 0.5               # how far the model sinks into it (cut off its bottom)
CHAMFER_MM = 1.0            # the chamfer round the top edge
TEXT_MM = 6.0               # the name's capitals, when no size is given
TEXT_GAP_MM = 2.0           # between the model and the name
RELIEF_MM = {"fdm": 0.6, "resin": 0.4}      # how far the letters stand up (or go in)
MAX_TEXT = 24
ARC_DEG = 5.0               # a round edge is made of pieces this many degrees apart
CLEAR_MM = 0.5              # least plinth top left round the model and the name


class PlinthError(ValueError):
    """The plinth cannot be made as asked; the message says what to change."""


def _area(p) -> float:
    p = np.asarray(p, dtype=np.float64)
    return float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])) / 2.0


def _hull(points) -> np.ndarray:
    """The convex outline of 2D `points`, anticlockwise; fewer than 3 corners when they are in a line."""
    pts = np.asarray(points, dtype=np.float64)
    try:
        from scipy.spatial import ConvexHull

        ring = pts[ConvexHull(pts).vertices]           # qhull copes with repeats itself
    except Exception:                                   # in a line, or fewer than 3 (QhullError)
        pts = np.unique(pts.round(9), axis=0)
        if len(pts) < 3:
            return pts
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        return np.array([lo, hi])
    return ring if _area(ring) > 0 else ring[::-1]


def _corners(base: np.ndarray) -> np.ndarray:
    """`base` without corners where it hardly turns (a hull's near-straight runs): each left turns."""
    base = np.asarray(base, dtype=np.float64)
    while len(base) >= 3:
        before, after = base - np.roll(base, 1, axis=0), np.roll(base, -1, axis=0) - base
        cross = before[:, 0] * after[:, 1] - before[:, 1] * after[:, 0]
        size = np.linalg.norm(before, axis=1) * np.linalg.norm(after, axis=1)
        flat = (cross <= 1e-9 * np.maximum(size, 1e-300)) | (size <= 1e-300)
        if not flat.any():
            break
        base = base[~flat] if (~flat).sum() >= 3 else base[:0]
    return base


def _rounded(base: np.ndarray, offset: float, centre=None) -> np.ndarray:
    """
    The outline `offset` beyond the convex polygon `base` (anticlockwise), corners
    rounded. The number of points depends only on `base`, so two offsets of one base
    have the same number, point for point (the chamfer joins them).
    """
    if centre is None:
        whole = base
        base = _corners(base)
    if centre is not None or len(base) < 3:
        c = np.asarray(centre if centre is not None else whole.mean(axis=0), dtype=np.float64)
        if centre is None:                              # in a line: a circle round all of it
            offset += float(np.linalg.norm(whole - c, axis=1).max()) if len(whole) else 0.0
        n = int(math.ceil(360.0 / ARC_DEG))
        a = np.linspace(0.0, 2 * math.pi, n, endpoint=False)
        return c + offset * np.column_stack([np.cos(a), np.sin(a)])
    out = []
    k = len(base)
    for i in range(k):
        prev_edge = base[i] - base[i - 1]
        next_edge = base[(i + 1) % k] - base[i]
        a0 = math.atan2(-prev_edge[0], prev_edge[1])     # outward normal (dy, -dx) of the edge in
        a1 = math.atan2(-next_edge[0], next_edge[1])
        turn = (a1 - a0) % (2 * math.pi)
        if turn > math.pi:                              # cannot happen on a convex outline; never a loop
            turn = 0.0
        steps = max(1, int(math.ceil(math.degrees(turn) / ARC_DEG)))
        for t in np.linspace(a0, a0 + turn, steps + 1):
            out.append(base[i] + offset * np.array([math.cos(t), math.sin(t)]))
    # Every corner turns, so no two points meet, whatever the offset: the same count for any.
    return np.asarray(out)


def _wall(lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """Faces joining ring `lo` to ring `hi` (corner ids, the same length), facing right of the way they run."""
    a0, b0 = lo, np.roll(lo, -1)
    a1, b1 = hi, np.roll(hi, -1)
    return np.vstack([np.column_stack([a0, b0, b1]), np.column_stack([a0, b1, a1])])


def _triangulate(rings2d, ids):
    """
    Faces (corner ids) filling `rings2d` (outlines anticlockwise, holes clockwise),
    facing +z. Refused when the rings cross (triangulate then overlaps faces rather
    than saying so): a clean fill of N corners, H holes and P outlines has exactly
    N + 2H - 2P faces.
    """
    import manifold3d

    rings = [np.asarray(r, dtype=np.float64) for r in rings2d]
    tris = np.asarray(manifold3d.triangulate(rings), dtype=np.int64).reshape(-1, 3)
    corners = sum(len(r) for r in rings)
    holes = sum(1 for r in rings if _area(r) < 0)
    outlines = len(rings) - holes
    if len(tris) != corners + 2 * holes - 2 * outlines:
        raise PlinthError("The plinth's top could not be made round this model. Try another shape or a wider "
                          "margin.")
    return np.concatenate([np.asarray(i, dtype=np.int64) for i in ids])[tris]


# What the cut says, said for a plinth (the person asked for no cut).
_CUT_WORDS = (
    ("open", "The model is open near its base, so the plinth cannot join it. Run Repair first, then add the "
             "plinth again."),
    ("crosses itself", "The model's base folds over itself where the plinth would join it. Run Repair first, "
                       "or sink it a little deeper, then add the plinth again."),
    ("faces inwards", "The model's surface faces inwards near its base. Run Repair first, then add the plinth "
                      "again."),
)
# Said when the model barely stands on its plinth.
LEAST_CONTACT_MM2 = 10.0
HOVER_MM = 2.0              # a part this close above the plinth, not touching it, is said


def build(vertices, faces, *, unit_mm: float = 1.0, shape: str = "round", margin_mm: float = MARGIN_MM,
          height_mm: float = HEIGHT_MM, sink_mm: float = SINK_MM, chamfer_mm: float = CHAMFER_MM,
          text: str = "", text_mm: float = TEXT_MM, style: str = "raised", relief_mm: float = 0.6,
          corner_uv=None, face_values=None) -> dict:
    """
    The model (`vertices`, `faces`, Z up) standing on a plinth, as one closed solid.

    Returns {"vertices", "faces", "corner_uv", "face_values", "rows": {"model", "plinth",
    "letters"} (face numbers of each), "info"}: info has the plinth's "width_mm",
    "depth_mm", "height_mm", the area the model stands on ("contact_mm2"), "outlines",
    and, with a name, "text", "text_mm", "style", "relief_mm". The model's faces come
    first, in their order, carrying their texture coordinates and `face_values`; the
    plinth's and the letters' faces take the values of the model's faces along the cut
    (as a cut face does).
    """
    from engine import cut as CUT
    from engine import text_mesh as TM

    if shape not in SHAPES:
        raise PlinthError("Choose a plinth shape: round, rectangle or outline.")
    if style not in STYLES:
        raise PlinthError("Choose raised or engraved letters.")
    mu = 1.0 / float(unit_mm)                            # model units in a millimetre
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    if not len(faces):
        raise PlinthError("There is no model to stand on a plinth. Open one first.")
    height = float(height_mm) * mu
    sink = float(sink_mm) * mu
    margin = float(margin_mm) * mu
    z_low = float(vertices[:, 2].min())
    if float(vertices[:, 2].max()) - z_low <= sink:
        raise PlinthError("The model is flatter than the depth it sinks into the plinth: a plinth would "
                          "swallow it. Choose a smaller sink.")
    z0 = z_low + sink

    # 1. The model above the cut, with its cap.
    try:
        cut = CUT.cut(vertices, faces, (0.0, 0.0, z0), (0.0, 0.0, 1.0), keep="above",
                      corner_uv=corner_uv, face_values=face_values)
    except CUT.CutError as why:
        said = next((words for key, words in _CUT_WORDS if key in str(why)),
                    "The plinth cannot join the model at its base. Run Repair first, then add the plinth again.")
        raise PlinthError(said) from why
    V = np.array(cut["vertices"], dtype=np.float64)
    F = cut["faces"]
    cap = cut["source"] < 0
    if not cap.any():
        raise PlinthError("The model has no flat place to stand on the plinth. Run Repair first, then try again.")
    on = np.zeros(len(V), dtype=bool)
    on[F[cap].ravel()] = True                              # the cap adds no corners: its are the outline's
    V[on, 2] = z0
    model = F[~cap]
    loops = CUT._loops(model, on)
    if not loops:
        raise PlinthError("The model's bottom could not be found. Run Repair first, then try again.")
    first_cap = int(np.flatnonzero(cap)[0])
    signed = [_area(V[np.asarray(loop)][:, :2]) for loop in loops]
    contact = float(sum(signed))                          # outlines less the holes in them

    # 2. Where the name goes: centred in front of everything the model covers from above.
    mask = np.zeros(len(V), dtype=bool)
    mask[model.ravel()] = True
    flat = V[mask][:, :2]
    footprint = _hull(flat)
    lo2, hi2 = flat.min(axis=0), flat.max(axis=0)
    del flat
    warning = _standing(V, model, on, z0, contact * unit_mm * unit_mm, mu)
    letters, text_box, text_info = [], None, None
    if text:
        try:
            rings, width, tall = TM.outlines(text, float(text_mm), limit=MAX_TEXT)
        except TM.TextError as why:
            raise PlinthError(name_words(why)) from why
        centre = np.array([(lo2[0] + hi2[0]) / 2.0, lo2[1] - TEXT_GAP_MM * mu - tall * mu / 2.0])
        letters = [r * mu + centre for r in rings]
        half = np.array([width, tall]) * mu / 2.0
        text_box = np.array([centre - half, [centre[0] + half[0], centre[1] - half[1]], centre + half,
                             [centre[0] - half[0], centre[1] + half[1]]])
        text_info = {"text": TM.clean(text, MAX_TEXT), "text_mm": round(float(text_mm), 3), "style": style,
                     "relief_mm": round(float(relief_mm), 3), "text_width_mm": round(float(width), 2)}
    covered = np.vstack([footprint] + ([text_box] if text_box is not None else []))

    # 3. The plinth's outline, and its top's (inside the chamfer).
    centre = None
    if shape == "round":
        try:
            import trimesh

            centre, radius = trimesh.nsphere.minimum_nsphere(covered)
        except Exception:
            centre = (covered.min(axis=0) + covered.max(axis=0)) / 2.0
            radius = float(np.linalg.norm(covered - centre, axis=1).max())
        base, offset = np.asarray(centre, dtype=np.float64)[None], float(radius) + margin
    elif shape == "rectangle":
        lo, hi = covered.min(axis=0), covered.max(axis=0)
        base, offset = np.array([lo, [hi[0], lo[1]], hi, [lo[0], hi[1]]]), margin
    else:
        base, offset = _hull(covered), margin
    chamfer = min(float(chamfer_mm) * mu, max(0.0, margin - CLEAR_MM * mu), height / 2.0)
    outline = _rounded(base, offset, centre)
    top = _rounded(base, offset - chamfer, centre) if chamfer > 0 else outline
    if len(top) != len(outline):
        top, chamfer = outline, 0.0

    # 4. Corners: the plinth's rings, then the letters'.
    new_v, count = [], len(V)

    def add(points2d, z):
        nonlocal count
        pts = np.column_stack([np.asarray(points2d, dtype=np.float64), np.full(len(points2d), z)])
        new_v.append(pts)
        ids = np.arange(count, count + len(pts), dtype=np.int64)
        count += len(pts)
        return ids

    z_bottom = z0 - height
    ring_bottom = add(outline, z_bottom)
    if chamfer > 0:
        ring_side = add(outline, z0 - chamfer)
        ring_top = add(top, z0)
        plinth = [_wall(ring_bottom, ring_side), _wall(ring_side, ring_top)]
    else:
        ring_top = add(outline, z0)
        plinth = [_wall(ring_bottom, ring_top)]
    bottom = _triangulate([outline], [ring_bottom])
    plinth.append(bottom[:, ::-1])                        # facing down

    # The top: the outline, less the model's outlines (a hollow foot's middle filled
    # again), less the letters' outlines (the middle of an O kept).
    rings2d, ring_ids = [top], [ring_top]
    for loop in loops:
        r = np.asarray(loop[::-1], dtype=np.int64)        # the way the cut's cap ran them
        rings2d.append(V[r][:, :2])
        ring_ids.append(r)
    relief = float(relief_mm) * mu
    letter_faces = []
    if letters:
        at_top = [add(r, z0) for r in letters]
        for r, ids in zip(letters, at_top):
            rings2d.append(r[::-1])
            ring_ids.append(ids[::-1])
        level = z0 + relief if style == "raised" else z0 - relief
        at_level = [add(r, level) for r in letters]
        if style == "raised":
            letter_faces += [_wall(a, b) for a, b in zip(at_top, at_level)]
        else:
            letter_faces += [_wall(b[::-1], a[::-1]) for a, b in zip(at_top, at_level)]
        letter_faces.append(_triangulate(letters, at_level))   # the letters' tops, or the engraving's floor
    # A down-facing ledge of the model exactly at the cut would lie face to face with
    # this top; slicers fuse the two, so it is left.
    plinth.append(_triangulate(rings2d, ring_ids))

    vertices_out = np.vstack([V] + new_v)
    plinth_f = np.vstack(plinth)
    letters_f = np.vstack(letter_faces) if letter_faces else np.zeros((0, 3), dtype=np.int64)
    faces_out = np.vstack([model, plinth_f, letters_f])
    n_model, n_plinth, n_letters = len(model), len(plinth_f), len(letters_f)
    extra = n_plinth + n_letters
    keep = ~cap

    uv = cut["corner_uv"]
    uv_out = None
    if uv is not None:
        uv_out = np.ascontiguousarray(np.concatenate([uv[keep], np.broadcast_to(uv[first_cap], (extra, 3, 2))]))
    values_out = {}
    for name, values in cut["face_values"].items():
        values = np.asarray(values)
        fill = np.broadcast_to(values[first_cap], (extra,) + values.shape[1:])
        values_out[name] = np.ascontiguousarray(np.concatenate([values[keep], fill]))

    size = outline.max(axis=0) - outline.min(axis=0)
    info = {"shape": shape, "width_mm": round(float(size[0]) * unit_mm, 2), "depth_mm": round(float(size[1]) * unit_mm, 2),
            "height_mm": round(height * unit_mm, 3), "margin_mm": round(margin * unit_mm, 3),
            "sink_mm": round(sink * unit_mm, 3), "chamfer_mm": round(chamfer * unit_mm, 3),
            "contact_mm2": round(contact * unit_mm * unit_mm, 2), "outlines": len(loops)}
    if text_info:
        info.update(text_info)
    if warning:
        info["warning"] = warning
    return {
        "vertices": vertices_out,
        "faces": faces_out,
        "corner_uv": uv_out,
        "face_values": values_out,
        "rows": {"model": np.arange(n_model), "plinth": np.arange(n_model, n_model + n_plinth),
                 "letters": np.arange(n_model + n_plinth, n_model + extra)},
        "info": info,
    }


def name_words(why) -> str:
    """A text_mesh refusal, said of a name on a plinth rather than a label on a cut."""
    return (str(why).replace("A label can be up to", "The name can be up to")
            .replace(", so it stays big enough to read: shorten it.", ": shorten it.")
            .replace("The label font has no", "The font has no")
            .replace("Type the label to cut, or leave it on Auto.", "Type the name, or leave it empty for none."))


def _standing(V, model, on, z0, contact_mm2, mu) -> str | None:
    """
    A warning when the model barely stands on the plinth: it touches on a few square
    millimetres, or a part of it (a second foot) hangs just above the top without
    touching, so it would start in mid-air.
    """
    near = z0 + HOVER_MM * mu
    low = model[(V[:, 2][model] <= near).all(axis=1)]
    if len(low):
        # Only what faces down can start in mid-air: the floor of a pit, or of a hollow
        # model's inside, faces up and stands on what is below it.
        t = V[low]
        nz = (t[:, 1, 0] - t[:, 0, 0]) * (t[:, 2, 1] - t[:, 0, 1]) - (t[:, 1, 1] - t[:, 0, 1]) * (t[:, 2, 0] - t[:, 0, 0])
        size = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
        low = low[nz < -0.05 * size]
    hanging = 0
    if len(low):
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        n = len(V)
        a = np.concatenate([low[:, 0], low[:, 1], low[:, 2]])
        b = np.concatenate([low[:, 1], low[:, 2], low[:, 0]])
        _, piece = connected_components(coo_matrix((np.ones(len(a), dtype=bool), (a, b)), shape=(n, n)),
                                        directed=False)
        used = np.zeros(n, dtype=bool)
        used[low.ravel()] = True
        pieces = np.unique(piece[used])
        grounded = np.unique(piece[used & on])
        hanging = len(np.setdiff1d(pieces, grounded))
    if hanging:
        where = "one spot" if hanging == 1 else f"{hanging} spots"
        return (f"Part of the model hangs just above the plinth without touching it (in {where}, less than "
                f"{HOVER_MM:g} mm up), so it would start in mid-air. Raise Sink into plinth until it reaches, "
                f"then press Update plinth.")
    if contact_mm2 < LEAST_CONTACT_MM2:
        return (f"The model touches the plinth on only {contact_mm2:.1f} mm², so it may snap off. Raise Sink into "
                f"plinth, or use Cut flat bottom on the Cut card first, then press Update plinth.")
    return None
