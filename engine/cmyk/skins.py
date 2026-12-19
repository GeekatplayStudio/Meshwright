"""
Full colour with a backing that suits each colour: white under the light colours, black under
the dark ones.

Why. A mixed colour is printed as thin layers of a few filaments, and some light comes
through them from what lies behind: the commercial full-colour printers put a thin colour
layer over a white core for this reason (Mimaki, PolyJet; see the report "FDM colour mixing
by layers"). One backing for the whole model (export.choose_backing) suits the colours on
one side of the lightness scale and not the other: white behind a dark brown greys it,
black behind a pastel dulls it. So here each colour gets its own.

How a slicer prints it. Bambu Studio joins every part of an object into one outline a layer
and colours that outline's painted edge inward, up to 'Maximum width of a segmented region'
(MultiMaterialSegmentation.cpp, read, not copied): paint on a surface inside the object is
never used, and past that width each part prints in its own filament. So the file holds:

* the model's own surface, every triangle painted with its mix, as in the plain mixed
  export; with the width set to `colour_mm` the mixes fill the outer `colour_mm`;
* the model cut in two parts: where the colour outside wants the less used backing, a
  zone reaching `colour_mm + backing_mm` in from the surface, in that filament; the rest of
  the model, the inside included, in the other one. The cut is a boolean (manifold3d), so the
  two parts share their surface exactly and add up to the model.

The zone is worked out on a grid: every cell within reach of the surface takes the lightness
of the nearest point on the surface, the cells that want the less used backing are smoothed
into a solid (marching cubes), and the model is cut by it. Only the edges of the zone are a
grid's; the model's own surface is never moved.

How much the backing changes a colour depends on how much light the filaments let through:
Bambu's PLA Palette passes under 1 % through 2 mm (its store page), so behind 0.8 mm of
colour the change is probably small; with translucent filament and a thinner colour skin it
is larger. The predicted colours do not include it; a calibration card measures it.
"""
from __future__ import annotations

import time

import numpy as np


COLOUR_MM = 0.8         # about two lines of a 0.4 mm nozzle: the mixes, set as the segmented width
BACKING_MM = 0.8        # the next two lines: white or black
# Thinner than 0.6 mm is under two lines of a 0.4 mm nozzle; past 3 mm a colour skin only
# hides the backing it is there to show.
MIN_MM, MAX_MM = 0.6, 3.0
# The grid: a third of the backing's reach, but never more cells than this, so a large model
# costs a coarser edge to its zone rather than the memory of the computer.
MOST_CELLS = 40_000_000
# Surface points the zone is measured from, over the whole model.
MOST_SAMPLES = 8_000_000
# The zone simplified to this share of the triangles the grid traced it in, once it has at
# least ZONE_SIMPLIFY_FROM of them; not used if its volume moves by more than ZONE_VOLUME.
ZONE_KEEP = 0.15
ZONE_SIMPLIFY_FROM = 5_000
ZONE_VOLUME = 0.02
NAMES = {"white": "White backing and inside", "black": "Black backing and inside",
         "zone_white": "White backing", "zone_black": "Black backing"}


class SkinsError(ValueError):
    """The backing cannot be made as asked; the message says what to change."""


class NotSolid(SkinsError):
    """The model is not closed, so it cannot be cut into parts; one backing can still be used."""


def _manifold(vertices, faces, first_id: int = 0):
    """
    A manifold3d solid whose triangles carry their own numbers from `first_id` on: they come
    through a boolean as each output triangle's `face_id` (manifold3d's own numbering, used
    after as_original(), would count flat neighbours as one face). None where the faces are not
    a closed solid: manifold3d 3.5 says so in its status, and 4.0 raises.
    """
    import manifold3d as m3

    ids = np.arange(first_id, first_id + len(faces), dtype=np.uint64)
    try:
        solid = m3.Manifold(m3.Mesh64(np.array(vertices, dtype=np.float64, order="C"),
                                      np.array(faces, dtype=np.uint64, order="C"), face_id=ids))
        return None if solid.status() != m3.Error.NoError or solid.is_empty() else solid
    except Exception:                                    # noqa: BLE001 - its own error type only exists in 4.0
        return None


def _samples(vertices, faces, spacing: float, flags):
    """Points over the surface about `spacing` apart, each with its face's flag; the centres too."""
    tri = vertices[faces]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    count = np.ceil(area / (spacing * spacing))
    if count.sum() > MOST_SAMPLES:
        # Spread further apart over the whole model, never fewer on one big triangle, or a
        # flat side of a few large triangles would leave holes in the zone.
        count = np.ceil(area / (spacing * spacing) * (MOST_SAMPLES / count.sum()))
    count = count.astype(np.int64)
    which = np.repeat(np.arange(len(faces)), count)
    rng = np.random.default_rng(0)
    a, b = rng.random(len(which)), rng.random(len(which))
    out = a + b > 1
    a[out], b[out] = 1 - a[out], 1 - b[out]
    t = tri[which]
    points = t[:, 0] + a[:, None] * (t[:, 1] - t[:, 0]) + b[:, None] * (t[:, 2] - t[:, 0])
    return np.vstack([points, tri.mean(axis=1)]), np.concatenate([flags[which], flags])


def _zone(vertices, faces, wanted, reach: float):
    """
    A closed solid holding every place within `reach` of the surface whose nearest surface
    point is on a face marked in `wanted`, smoothed: (vertices, faces), or None where there is
    none.
    """
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from skimage.measure import marching_cubes

    low, high = vertices.min(axis=0), vertices.max(axis=0)
    cell = max(reach / 3.0, float(np.cbrt(np.prod(high - low + 4 * reach) / MOST_CELLS)))
    origin = low - reach - 3 * cell
    shape = np.ceil((high - low + 2 * reach + 6 * cell) / cell).astype(int) + 1
    points, flags = _samples(vertices, faces, cell / 2.0, wanted)
    index = np.floor((points - origin) / cell).astype(np.int64)
    near = np.zeros(shape, dtype=bool)
    near[index[:, 0], index[:, 1], index[:, 2]] = True
    near = ndimage.binary_dilation(near, iterations=int(np.ceil(reach / cell)) + 1)
    cells = np.argwhere(near)
    centres = origin + (cells + 0.5) * cell
    distance, nearest = cKDTree(points).query(centres, distance_upper_bound=reach + cell, workers=-1)
    keep = np.isfinite(distance) & (distance <= reach)
    keep[keep] = flags[nearest[keep]]
    if not keep.any():
        return None
    field = np.zeros(shape, dtype=np.float32)
    field[tuple(cells[keep].T)] = 1.0
    field = ndimage.gaussian_filter(field, 0.7)
    if field.max() <= 0.5:
        return None
    zv, zf, _, _ = marching_cubes(field, 0.5, spacing=(cell, cell, cell))
    return zv + origin + 0.5 * cell, zf.astype(np.int64)


def _settled(vertices, faces, lit, either, reach: float, area):
    """
    Which faces want white behind them once the backing is settled: (lit, faces changed).

    A speckle of light and dark faces once made a zone of hundreds of thousands of tiny blobs,
    each cut out of the model, and the file came out 15 times the triangles of the model (82k
    became 1.34M) for a backing no one could see. Two things made it:

    * colours either side of the line between light and dark (`either`, export.EITHER_L): each
      patch of them takes the backing it borders most, or the one most of the model has;
    * islands narrower across than the backing's reach (`reach`, colour and backing together):
      there is no room for a zone of their own anyway, and the slicer prints such a patch's
      colour over the backing around it. They go to what surrounds them.

    The mixes painted on the surface are not changed, only what is behind them.
    """
    import trimesh

    from engine import filament_colours as FC

    mesh = trimesh.Trimesh(vertices, faces, process=False)
    slots = np.where(lit, 2, 1).astype(np.uint8)
    clear = ~either
    if either.any():
        if clear.any():
            most = 2 if area[clear & lit].sum() >= area[clear & ~lit].sum() else 1
        else:
            most = 2 if area[lit].sum() >= area[~lit].sum() else 1
        slots[either] = 0
        slots = _bordered(mesh, slots, most)
    slots, _ = FC.despeckle(mesh, slots, min_detail_mm=2.0 * reach, passes=4)
    out = slots == 2
    return out, int((out != lit).sum())


def _bordered(mesh, slots, most: int):
    """
    Each connected patch of faces marked 0 given the mark (1 or 2) it shares the longest border
    with, or `most` where it touches neither.
    """
    from scipy import sparse
    from scipy.sparse import csgraph

    count = len(slots)
    adjacency = np.asarray(mesh.face_adjacency, dtype=np.int64)
    if not len(adjacency):
        return np.where(slots == 0, most, slots).astype(np.uint8)
    edges = np.asarray(mesh.face_adjacency_edges, dtype=np.int64)
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    border = np.linalg.norm(vertices[edges[:, 0]] - vertices[edges[:, 1]], axis=1)
    open_ = slots == 0
    inner = open_[adjacency[:, 0]] & open_[adjacency[:, 1]]
    graph = sparse.coo_matrix((np.ones(int(inner.sum()), dtype=np.int8),
                               (adjacency[inner, 0], adjacency[inner, 1])), shape=(count, count))
    _, label = csgraph.connected_components(graph, directed=False)
    # Border length between each open patch and each mark next to it.
    a, b = adjacency[:, 0], adjacency[:, 1]
    rows, cols, length = [], [], []
    for x, y in ((a, b), (b, a)):
        touch = open_[x] & ~open_[y]
        rows.append(label[x[touch]])
        cols.append(slots[y[touch]].astype(np.int64))
        length.append(border[touch])
    votes = sparse.coo_matrix((np.concatenate(length), (np.concatenate(rows), np.concatenate(cols))),
                              shape=(int(label.max()) + 1, 3)).toarray()
    choice = np.where(votes[:, 1:].max(axis=1) > 0, 1 + votes[:, 1:].argmax(axis=1), most)
    out = slots.copy()
    out[open_] = choice[label[open_]]
    return out.astype(np.uint8)


def _lighter(vertices, faces, zone, first_id: int):
    """
    The zone with fewer triangles, where that leaves it as it was: else `zone` itself.

    The grid traces the zone's surface in triangles a third of the backing's reach across, so
    a 150 mm figure's zone alone was some 800,000 of them, and the file several times the
    model's own (a speckled 82k-face ball came out as 1.34M). That surface lies inside the
    model, between two backings, where a tenth of a millimetre is never seen: simplified to
    ZONE_KEEP of its triangles it moves about 0.02 mm on average (measured on a 150 mm ball,
    the zone's volume within 1.3 %). A simplified zone the solid engine will not take, or
    whose volume is off by more than ZONE_VOLUME, is not used.
    """
    from engine import hollow as HOLLOW

    fs = HOLLOW._simplifier()
    if fs is None or len(faces) < ZONE_SIMPLIFY_FROM:
        return zone
    got = HOLLOW._simplified(fs, vertices, faces, ZONE_KEEP)
    if got is None:
        return zone
    lighter = _manifold(got[0], _oriented(*got), first_id=first_id)
    if lighter is None:
        return zone
    made = float(zone.volume())
    if made <= 0 or abs(float(lighter.volume()) - made) > ZONE_VOLUME * made:
        return zone
    return lighter


def _oriented(vertices, faces):
    """The faces turned to face outwards (positive volume)."""
    tri = vertices[faces]
    volume = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0
    return faces if volume >= 0 else faces[:, ::-1]


def build(vertices, faces, face_state, face_light, white_tool: int, black_tool: int,
          colour_mm: float = COLOUR_MM, backing_mm: float = BACKING_MM, face_either=None) -> dict:
    """
    The parts, in millimetres: {parts [{vertices, faces, states, name, filament}], white_share,
    inside ("white" or "black"), zone ("white", "black" or None: the less used backing, cut out
    as a part of its own), seconds}. `face_state` is each model face's paint state (its mix or
    tool), `face_light` whether it wants white behind it, `white_tool` and `black_tool` the two
    filaments. `face_either` (optional) marks the faces whose colour suits both backings: they
    take the backing of what surrounds them. Every triangle of the model's own surface keeps its
    state; the triangles of the cut between the two parts lie inside the model, where paint is
    not used, and are left unpainted (state 0). `settled` counts the faces given the backing
    around them; `faces` the triangles written.
    """
    began = time.perf_counter()
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    state = np.asarray(face_state, dtype=np.int64).reshape(-1)
    lit = np.asarray(face_light, dtype=bool).reshape(-1)
    if len(state) != len(f) or len(lit) != len(f):
        raise SkinsError("There must be one colour for every face. Make full colour again, then export.")
    tri = v[f]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    either = (np.zeros(len(lit), dtype=bool) if face_either is None
              else np.asarray(face_either, dtype=bool).reshape(-1))
    if len(either) != len(lit):
        raise SkinsError("There must be one colour for every face. Make full colour again, then export.")
    asked = lit                            # as the colours ask, before the islands are settled
    lit, specks = _settled(v, f, lit, either, float(colour_mm) + float(backing_mm), area)
    white_share = float(area[lit].sum() / max(float(area.sum()), 1e-12))
    inside = "white" if white_share >= 0.5 else "black"
    tool = {"white": int(white_tool), "black": int(black_tool)}
    other = "black" if inside == "white" else "white"
    wanted = ~lit if inside == "white" else lit

    def answer(parts, zone, alone=None):
        # alone, with one part: "same" (every colour wants one backing), "small" (the others'
        # places are too small or thin to cut out) or "failed" (the cut could not be made).
        return {"parts": parts, "white_share": round(white_share, 4), "inside": inside, "zone": zone,
                "alone": alone, "other": other, "settled": specks,
                "faces": int(sum(len(p["faces"]) for p in parts)), "seconds": round(time.perf_counter() - began, 2)}

    whole = _manifold(v, f)
    if whole is None:
        raise NotSolid("The model is not a closed solid, so it cannot be cut into a white and a black part. "
                         "Repair it (Make printable, or Repair), or choose one backing (Auto, White or Black), then "
                         "export again.")
    one = [{"vertices": v, "faces": f, "states": state, "name": NAMES[inside], "filament": tool[inside]}]
    if not wanted.any():
        # Places that wanted the other backing, all too small to have it, are not "the same".
        flipped = (~asked if inside == "white" else asked) & ~either
        return answer(one, None, "small" if flipped.any() else "same")
    found = _zone(v, f, wanted, float(colour_mm) + float(backing_mm))
    if found is None:
        return answer(one, None, "small")
    zone = _manifold(found[0], _oriented(*found), first_id=len(f))
    if zone is None:
        return answer(one, None, "failed")
    zone = _lighter(found[0], _oriented(*found), zone, len(f))

    parts = []
    for name, solid, filament in ((NAMES[inside], whole - zone, tool[inside]),
                                  (NAMES["zone_" + other], whole ^ zone, tool[other])):
        mesh = solid.to_mesh64()
        pf = np.asarray(mesh.tri_verts, dtype=np.int64)
        if not len(pf):
            continue
        pv = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
        # The model's own triangles are numbered 0 to n - 1, the zone's from n on.
        face_id = np.asarray(mesh.face_id, dtype=np.int64)
        states = np.zeros(len(pf), dtype=np.int64)
        own = face_id < len(f)
        states[own] = state[face_id[own]]
        parts.append({"vertices": pv, "faces": pf, "states": states, "name": name, "filament": filament})
    if len(parts) < 2:
        return answer(one, None, "small")
    return answer(parts, other)
