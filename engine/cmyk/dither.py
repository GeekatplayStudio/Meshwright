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


def _turned(mesh_vertices, axis: int) -> np.ndarray:
    """The coordinates turned so `axis` (0 x, 1 y) points up: a cyclic swap, a rotation."""
    order = (1, 2, 0) if axis == 0 else (2, 0, 1)
    return mesh_vertices[:, order]


def _back(turned_vertices, axis: int) -> np.ndarray:
    order = (2, 0, 1) if axis == 0 else (1, 2, 0)
    return turned_vertices[:, order]


def _band_some(vertices, faces, face_recipe, patterns, layer_mm: float, first_mm: float):
    """
    bands.band (with its source faces) on z-up `vertices`, handed only the faces that
    can be cut: those whose corners are not all in one layer. A face inside one layer
    has no plane strictly between any two of its corners, so none of its edges gets a
    point and it comes out as it went in; leaving it out spares band building the edge
    table of the whole mesh, five times over (5.3 s to 2.4 s on 1.3M faces, the same
    triangles). Returns (vertices, faces, source face).
    """
    import trimesh

    model = BANDS.layers_of(trimesh.Trimesh(vertices, faces, process=False), layer_mm, first_mm)
    base, count = model["base_mm"], model["count"]
    cell = np.floor(FCH.layer_coordinate(vertices[:, 2] - base, float(layer_mm), float(first_mm))).astype(np.int64)
    corner = cell[faces]
    can = (corner[:, 0] != corner[:, 1]) | (corner[:, 1] != corner[:, 2])
    chosen = np.flatnonzero(can)
    if not len(chosen):
        return vertices, faces, np.arange(len(faces), dtype=np.int64)
    out, _, source = BANDS.band(trimesh.Trimesh(vertices, faces[chosen], process=False), face_recipe[chosen],
                                patterns, layer_mm, first_mm, 1.0, return_source=True, extent=(base, count))
    rest = np.flatnonzero(~can)
    # band keeps every input vertex first, in order, so the faces left out still point at theirs.
    return (np.asarray(out.vertices, dtype=np.float64),
            np.concatenate([faces[rest], np.asarray(out.faces, dtype=np.int64)]),
            np.concatenate([rest, chosen[source]]))


def _cut_along(vertices, faces, cut_mask, axis: int, cell_mm: float, why: str, longer: bool):
    """Cut the faces in `cut_mask` at every multiple of `cell_mm` along `axis`, counted
    from the model's lowest point on it. Returns (vertices, faces, source face)."""
    try:
        v, f, source = _band_some(_turned(vertices, axis), faces, cut_mask.astype(np.int64), [[0], [0, 1]],
                                  cell_mm, cell_mm)
    except BANDS.BandsError as error:
        raise DitherError(f"Cutting this model into {why} would make too many triangles for a slicer to open. "
                          f"Choose {'longer patches or ' if longer else ''}a taller layer height, or reduce the model "
                          "first (Simplify), then export again.") from error
    return _back(v, axis), f, source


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
    used = vertices[faces.reshape(-1)]
    origin = used.min(axis=0)
    span = used.max(axis=0) - origin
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
        v, f, source = _band_some(vertices, faces, face_recipe, patterns, layer_mm, first_layer_mm)
    except BANDS.BandsError as error:
        raise DitherError(str(error)) from error
    for axis in (0, 1):
        # The tops' squares are fixed; only the walls' patches can be made longer.
        for size, which, why, longer in ((top_mm, top_like, f"{top_mm:g} mm squares on its tops", False),
                                         (segment_mm, ~top_like, f"{segment_mm:g} mm segments on its walls", True)):
            mask = mixed[source] & which[source]
            if not mask.any() or size >= span[axis]:
                continue
            v, f, step = _cut_along(v, f, mask, axis, size, why, longer)
            source = source[step]
    if len(f) > BANDS.MAX_FACES_OUT:
        raise DitherError(f"Dithering this model would make {len(f):,} triangles, more than the "
                          f"{BANDS.MAX_FACES_OUT:,} Meshwright writes. Choose longer patches or a taller layer height, "
                          "or reduce the model first (Simplify), then export again.")

    # Each output face's cell: from its centre, which lies inside one cell on every
    # axis it was cut along (a face on a boundary takes the cell above, as the layers do).
    centre = v[f].mean(axis=1) - origin
    recipe = face_recipe[source]
    cell = np.where(top_like[source], top_mm, segment_mm)
    ix = np.floor(centre[:, 0] / cell + 1e-9)
    iy = np.floor(centre[:, 1] / cell + 1e-9)
    k = np.floor(FCH.layer_coordinate(centre[:, 2], float(layer_mm), float(first_layer_mm)) + 1e-9)
    together, _, _ = BANDS._patterns([grouped(p) for p in patterns])
    t = threshold(ix, iy, k, top_like[source], x_against_y[source])
    tools = np.where(mixed[source], pick(together, lengths, recipe, t), table[recipe, 0])
    return trimesh.Trimesh(v, f, process=False), tools.astype(np.int64), source.astype(np.int64)


def shares_printed(tools, area, recipe_of_face, recipe: int) -> dict:
    """{tool: share of the area} a recipe's faces came out in: for tests and the notes."""
    mine = np.asarray(recipe_of_face) == recipe
    total = float(np.asarray(area)[mine].sum()) or 1.0
    out = {}
    for tool in np.unique(np.asarray(tools)[mine]):
        out[int(tool)] = float(np.asarray(area)[mine & (np.asarray(tools) == tool)].sum()) / total
    return out
