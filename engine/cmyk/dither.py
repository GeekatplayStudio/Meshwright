"""
Dithered mixing: a mixed colour printed as small patches of its filaments, scattered
so they never line up, instead of whole layers in turn (PRD techniques T2 in-layer
segments and T3 dithering, and on flat tops a halftone in place of T5's stacking).

Layer bands (bands.py) print a mix one filament a layer: 70 % cyan with 30 % yellow
is 7 layers of cyan to 3 of yellow, stripes a slicer can only make on walls, and a
flat top prints one filament. Here the surface is cut into cells as well:

    walls          one layer tall and SEGMENT_MM long (along x or y), so a layer of
                   wall is a row of short segments, each one filament;
    tops, slopes   (faces within about 45 degrees of level) CELL_TOP_MM square, so a
                   flat top is a fine checker of filaments, a halftone.

Each cell takes one filament of its mix by ordered dithering: a number t in [0, 1)
from the cell's position, ink = grouped[floor(t * len)], where `grouped` is the mix's
layer cycle (palette.cycle, the snapped shares) with each filament's layers together,
so each filament owns one stretch of [0, 1) as long as its share. t is an additive
low-discrepancy sequence (as in Roberts, "The unreasonable effectiveness of quasirandom
sequences", 2018; the steps are chosen at STEPS) over the two directions of the
surface: along a wall and up it, or across a top. Neighbouring cells take
different filaments in the right proportions and each layer is shifted against the
last, so segment borders do not stack into columns. The same t is worked out in the
viewer's Layers view (viewer.js), so the preview shows the cells the file holds.

The cutting is bands.band's, edge by edge, so the mesh stays watertight: first at
the layer boundaries in z, then along x and along y, by turning the model so that
axis points up (a cyclic swap of the coordinates, which is a rotation and keeps the
triangles' winding). Faces of one filament are not cut, only re-triangulated where a
cut neighbour put points on their edge.

A slicer paints by triangle and splits each layer's wall into those colours; Bambu
Studio, Orca Slicer and Creality Print print each tool's segments of a layer in one
visit, so a layer costs one change per filament in it, as with sublayers.
"""
import numpy as np

from engine import filament_changes as FCH
from engine.cmyk import bands as BANDS

# PRD rule 2: a wall segment shorter than about 3-5 mm with a 0.4 mm nozzle is more
# start and stop marks than colour. P3C test 3 (segments 2, 4 and 8 mm) settles it;
# until then the middle, and the person can choose.
SEGMENT_MM = 4.0
SEGMENTS = (2.0, 4.0, 8.0)
# A top's halftone: as fine as the slicer still prints as separate colours (about two
# and a half line widths of a 0.4 mm nozzle). Meshwright's own figure.
CELL_TOP_MM = 1.0
# |normal z| at or above this (within about 45 degrees of level) is a top or a
# shallow slope: its layers are wide steps, so it is dithered across as well as up.
TOP_NZ = 0.7
# The steps of the dither number along the surface's two directions (along a wall and
# up it; or across a top): 1/phi and sqrt(2) - 1. Measured against R2 (Roberts 2018),
# R3 and other pairs over 300 x 300 cells at shares of 10, 30 and 50 %: every run of 5
# or 10 cells along either direction stays within half a cell of the share (R2 drifts
# by 3 cells in 10 along its first axis, a row of a wall), and 4 x 4 blocks within 0.15.
STEPS = (0.6180339887498949, 0.41421356237309515)
# A top's mask moves by this from one layer to the next, so the steps of a shallow
# slope do not repeat the step below (the plastic number's 1/g^2, unrelated to both).
TOP_LAYER_STEP = 0.5698402909980532
# See `opposed`: the lean (as a share of the normal's level part, nx*ny / (nx²+ny²),
# at most 0.5 at 45 degrees) from which a wall counts as running x against y. 0.05
# is about 3 degrees off an axis.
OPPOSED = 0.05


class DitherError(ValueError):
    """The model cannot be dithered as asked; the message says what to change."""


def opposed(normals) -> np.ndarray:
    """
    Whether each wall runs with x and y opposed (x up while y goes down): its normal
    leans both ways in x and y with one sign. Along such a wall ix + iy stands still,
    so it is counted along ix - iy. A wall within a few degrees of an axis is not (it
    runs along x or y and either count moves along it).
    """
    n = np.asarray(normals, dtype=np.float64).reshape(-1, 3)
    return n[:, 0] * n[:, 1] > OPPOSED * (n[:, 0] ** 2 + n[:, 1] ** 2)


def threshold(ix, iy, k, top, opposed=False) -> np.ndarray:
    """
    The dither number of cell (ix, iy, layer k), in [0, 1); `top` for a top or shallow
    slope (dithered across x and y), else a wall (along it, ix + iy, or ix - iy where
    `opposed`, and up it). The viewer works the same numbers.
    """
    ix, iy, k = (np.asarray(v, dtype=np.float64) for v in (ix, iy, k))
    along = np.where(np.asarray(opposed, dtype=bool), ix - iy, ix + iy)
    wall = 0.5 + along * STEPS[0] + k * STEPS[1]
    flat = 0.5 + ix * STEPS[0] + iy * STEPS[1] + k * TOP_LAYER_STEP
    return np.mod(np.where(np.asarray(top, dtype=bool), flat, wall), 1.0)


def grouped(pattern) -> list:
    """A mix's layer cycle with each filament's layers together, in the order they first
    come: [1, 3, 1, 1, 1, 3, 1, 1, 3, 1] -> [1] * 7 + [3] * 3. A cell's dither number
    then picks one filament from one stretch of [0, 1) each, as long as its share."""
    pattern = [int(t) for t in pattern]
    return sorted(pattern, key=pattern.index)


def pick(table, lengths, recipe, t) -> np.ndarray:
    """The tool of each cell: its recipe's grouped pattern at floor(t * its length)."""
    recipe = np.asarray(recipe, dtype=np.int64)
    n = lengths[recipe]
    at = np.minimum((np.asarray(t, dtype=np.float64) * n).astype(np.int64), n - 1)
    return table[recipe, at]


def _turned(vertices, axis: int) -> np.ndarray:
    """The coordinates turned so `axis` (0 x, 1 y, 2 z) points up: a cyclic swap, a
    rotation, which moves no number, so turning back gives the same bits."""
    return vertices if axis == 2 else vertices[:, (1, 2, 0) if axis == 0 else (2, 0, 1)]


def _back(turned_vertices, axis: int) -> np.ndarray:
    return turned_vertices if axis == 2 else turned_vertices[:, (2, 0, 1) if axis == 0 else (1, 2, 0)]


def _band_some(vertices, faces, used, face_recipe, patterns, layer_mm: float, first_mm: float, axis: int = 2):
    """
    bands.band (with its source faces) at the cell planes along `axis`, handed only
    what it can change, and the answer put together as if it had been handed
    everything: the same arrays to the bit. `used` marks the vertices the faces use.
    Returns (vertices, faces, source face, used).

    Only faces with corners in more than one cell: a face inside one cell has no plane
    strictly between two of its corners, so none of its edges gets a point and band
    hands it back as it came (5.3 s to 2.4 s on 1.3M faces, 2.5.3). The cell grid is
    counted from the whole model and passed in as `extent`, so it is unchanged.

    Of those, only the ones to be cut and the ones beside them. A face not to be cut
    changes only where a cut face put points on an edge they share, so one sharing no
    corner with any face to be cut comes back whole. band puts the faces it keeps whole
    first, in their order, so the ones held back here go in among them by number.

    And only the vertices those faces use. band works on every vertex it is given and
    keys edges as low * n + high; after the first cut a model of 1.3M faces holds 1.6M
    vertices, of which an x or y pass needs a few tens of thousands. Numbering the
    needed ones in their old order keeps every edge key in the same order, so the
    crossings come out in the same order and are numbered after the vertices as
    before; mapping the numbers back gives band's own arrays.

    These two, with the cells at the end found for mixed faces only (2.17.0), took the
    whole dither of that model from 2.9 s to 2.2 s with the output unchanged to the
    bit; tests/test_dither_unchanged.py keeps the old cutting to compare against.
    """
    import trimesh

    n = len(vertices)
    face_recipe = np.asarray(face_recipe).astype(np.int64, copy=False)
    # The extent along `axis` over the vertices the faces use, as layers_of reads it,
    # and each vertex's cell. Worked per vertex and then looked up per corner: three
    # corners a face, and a cut model has about two faces a vertex.
    z = vertices[:, axis]
    on_model = z if used.all() else z[used]
    model = BANDS.layers_between(float(on_model.min()), float(on_model.max()), layer_mm, first_mm)
    base, count = model["base_mm"], model["count"]
    cell = np.floor(FCH.layer_coordinate(z - base, float(layer_mm), float(first_mm))).astype(np.int64)
    corner = cell[faces]
    can = (corner[:, 0] != corner[:, 1]) | (corner[:, 1] != corner[:, 2])
    _, _, mixed = BANDS._patterns(patterns)
    cut = can & mixed[face_recipe]
    if not cut.any():
        # band would cut nothing and keep every face it was handed, after the others
        # (and refuse what it would have refused).
        if not can.any():
            return vertices, faces, np.arange(len(faces), dtype=np.int64), used
        BANDS._refuse_heights(layer_mm, first_mm)
        BANDS._refuse_past(int(can.sum()), float(layer_mm))
        order = np.concatenate([np.flatnonzero(~can), np.flatnonzero(can)])
        return vertices, faces[order], order, used
    near_cut = np.zeros(n, dtype=bool)
    near_cut[faces[cut].reshape(-1)] = True
    beside = np.flatnonzero(can & ~cut)
    handed = cut.copy()
    handed[beside[near_cut[faces[beside]].any(axis=1)]] = True
    chosen = np.flatnonzero(handed)
    some = faces[chosen]
    needed = np.zeros(n, dtype=bool)
    needed[some.reshape(-1)] = True
    kept = np.flatnonzero(needed)
    number = np.cumsum(needed, dtype=np.int64) - 1                  # old vertex -> its place among the needed
    held = int(can.sum()) - len(chosen)                             # would have been handed over, and kept whole
    out, _, source, whole = BANDS._band(trimesh.Trimesh(_turned(vertices[kept], axis), number[some], process=False),
                                        face_recipe[chosen], patterns, layer_mm, first_mm, 1.0,
                                        extent=(base, count), kept_beside=held)
    # band keeps the vertices it was given first, in order, then the points it made.
    out_vertices = np.asarray(out.vertices, dtype=np.float64)
    out_faces = np.asarray(out.faces, dtype=np.int64)[whole:]
    made = len(out_vertices) - len(kept)
    old_number = np.concatenate([kept, n + np.arange(made, dtype=np.int64)])
    # In the order band(everything) gives: the faces in one cell, then every face it
    # keeps whole (those it was handed and those held back), then the pieces.
    changed = chosen[source[whole:]]
    whole_faces = can.copy()
    whole_faces[changed] = False
    order = np.concatenate([np.flatnonzero(~can), np.flatnonzero(whole_faces)])
    new_faces = np.empty((len(order) + len(out_faces), 3), dtype=np.int64)
    np.take(faces, order, axis=0, out=new_faces[:len(order)])
    np.take(old_number, out_faces, out=new_faces[len(order):])
    new_vertices = np.concatenate([vertices, _back(out_vertices[len(kept):], axis)])
    # Which vertices are used now: the faces kept whole use what they did, so if the
    # pieces and the kept faces band was given still use every vertex it was given,
    # only its new points are to add.
    by_band = np.zeros(len(out_vertices), dtype=bool)
    by_band[np.asarray(out.faces, dtype=np.int64).reshape(-1)] = True
    if by_band[:len(kept)].all():
        now_used = np.concatenate([used, by_band[len(kept):]])
    else:
        now_used = np.zeros(len(new_vertices), dtype=bool)
        now_used[new_faces.reshape(-1)] = True
    return new_vertices, new_faces, np.concatenate([order, changed]), now_used


def _cut_along(vertices, faces, used, cut_mask, axis: int, cell_mm: float, why: str, longer: bool):
    """Cut the faces in `cut_mask` at every multiple of `cell_mm` along `axis`, counted
    from the model's lowest point on it. Returns (vertices, faces, source face, used)."""
    try:
        return _band_some(vertices, faces, used, cut_mask, [[0], [0, 1]], cell_mm, cell_mm, axis)
    except BANDS.BandsError as error:
        raise DitherError(f"Cutting this model into {why} would make too many triangles for a slicer to open. "
                          f"Choose {'longer patches or ' if longer else ''}a taller layer height, or reduce the model "
                          "first (Simplify), then export again.") from error


def dither(mesh, face_recipe, patterns, layer_mm: float, first_layer_mm: float, segment_mm: float = SEGMENT_MM,
           top_mm: float = CELL_TOP_MM):
    """
    Cut `mesh` (millimetres) into dither cells where its colours are mixed and give
    each cell one filament. `face_recipe[f]` indexes `patterns`, each a mix's layer
    cycle as tool numbers (the same as bands.band takes). Returns (mesh, tool of every
    face, input face every output face came from).
    """
    import trimesh

    segment_mm, top_mm = float(segment_mm), float(top_mm)
    if not (segment_mm > 0 and top_mm > 0):
        raise DitherError("The patch sizes must be more than 0 mm.")
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64).reshape(-1, 3)
    face_recipe = np.asarray(face_recipe, dtype=np.int64).reshape(-1)
    table, lengths, mixed_recipe = BANDS._patterns(patterns)
    if len(face_recipe) != len(faces):
        raise DitherError("There must be one colour for every face. Make full colour again, then export.")
    if not len(faces):
        return trimesh.Trimesh(vertices, faces, process=False), np.zeros(0, dtype=np.int64), \
            np.zeros(0, dtype=np.int64)
    if face_recipe.min() < 0 or face_recipe.max() >= len(table):
        raise DitherError("A face is painted with a colour that has no recipe. Make full colour again.")
    # Counted from the lowest corner the faces use, as bands.band counts its planes.
    # `used` marks those vertices, and follows the cuts so each pass reads its extent
    # without gathering every face's corners again.
    used = np.zeros(len(vertices), dtype=bool)
    used[faces.reshape(-1)] = True
    on_model = vertices if used.all() else vertices[used]
    origin = on_model.min(axis=0)
    span = on_model.max(axis=0) - origin
    if max(span[0], span[1]) / min(segment_mm, top_mm) > FCH.MAX_LAYERS:
        raise DitherError(f"This model is {max(span[0], span[1]):,.0f} mm across, too wide to cut into "
                          f"{min(segment_mm, top_mm):g} mm patches. It is probably in the wrong units. Set its real "
                          "size (Scale), or choose the unit it was made in, then export again.")

    normals = np.asarray(mesh.face_normals, dtype=np.float64)
    top_like = np.abs(normals[:, 2]) >= TOP_NZ
    x_against_y = opposed(normals)
    mixed = mixed_recipe[face_recipe]

    # Up first, at the slicer's own layers; then across, each class at its own cell.
    try:
        v, f, source, used = _band_some(vertices, faces, used, face_recipe, patterns, layer_mm, first_layer_mm)
    except BANDS.BandsError as error:
        raise DitherError(str(error)) from error
    for axis in (0, 1):
        # The tops' squares are fixed; only the walls' patches can be made longer.
        for size, which, why, longer in ((top_mm, top_like, f"{top_mm:g} mm squares on its tops", False),
                                         (segment_mm, ~top_like, f"{segment_mm:g} mm segments on its walls", True)):
            mask = mixed[source] & which[source]
            if not mask.any() or size >= span[axis]:
                continue
            v, f, step, used = _cut_along(v, f, used, mask, axis, size, why, longer)
            source = source[step]
    if len(f) > BANDS.MAX_FACES_OUT:
        raise DitherError(f"Dithering this model would make {len(f):,} triangles, more than the "
                          f"{BANDS.MAX_FACES_OUT:,} Meshwright writes. Choose longer patches or a taller layer height, "
                          "or reduce the model first (Simplify), then export again.")

    # Each output face's cell: from its centre, which lies inside one cell on every
    # axis it was cut along (a face on a boundary takes the cell above, as the layers do).
    # Only a mixed face has a cell to find; the rest print their one filament. The
    # centre is summed corner by corner, (a + b) + c then / 3, which is what
    # mean(axis=1) does to the bit without first gathering a (faces, 3, 3) copy.
    recipe = face_recipe[source]
    tools = table[recipe, 0].astype(np.int64)
    inked = np.flatnonzero(mixed_recipe[recipe])
    if len(inked):
        whose = source[inked]
        corners = np.take(v, f[inked], axis=0)
        centre = (corners[:, 0] + corners[:, 1] + corners[:, 2]) / 3.0 - origin
        cell = np.where(top_like[whose], top_mm, segment_mm)
        ix = np.floor(centre[:, 0] / cell + 1e-9)
        iy = np.floor(centre[:, 1] / cell + 1e-9)
        k = np.floor(FCH.layer_coordinate(centre[:, 2], float(layer_mm), float(first_layer_mm)) + 1e-9)
        together, _, _ = BANDS._patterns([grouped(p) for p in patterns])
        t = threshold(ix, iy, k, top_like[whose], x_against_y[whose])
        tools[inked] = pick(together, lengths, recipe[inked], t)
    return trimesh.Trimesh(v, f, process=False), tools, source.astype(np.int64)


def shares_printed(tools, area, recipe_of_face, recipe: int) -> dict:
    """{tool: share of the area} a recipe's faces came out in: for tests and the notes."""
    mine = np.asarray(recipe_of_face) == recipe
    total = float(np.asarray(area)[mine].sum()) or 1.0
    out = {}
    for tool in np.unique(np.asarray(tools)[mine]):
        out[int(tool)] = float(np.asarray(area)[mine & (np.asarray(tools) == tool)].sum()) / total
    return out
