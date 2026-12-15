"""
The faster dither (2.17.0) cuts exactly as the one it replaced (2.5.3 to 2.16.0): the
same vertices, faces, tool of every face and source face, to the bit, and the same
refusals in the same words. The old cutting is kept below as the reference, verbatim
but for names; it calls bands.band, whose cutting is unchanged.

Timing (not tested here; it takes seconds and varies with the machine): a 1.3M-face
ball in four colour regions, three of them mixes, 0.12 mm layers on a 0.2 mm first,
4 mm segments and 1 mm tops, old and new run alternately five times: best 2.94 s
before, 2.19 s after (medians 4.1 s and 2.75 s on a busy machine), 3.4M faces out.
Of the saving: the x and y passes' band calls 0.74 s to 0.27 s, the cells at the end
about 0.5 s to 0.3 s; the first (layer) pass's band, 1.1 to 1.3 s, is most of what is left.
"""
import numpy as np
import pytest
import trimesh

from engine import filament_changes as FCH
from engine.cmyk import bands as BANDS
from engine.cmyk import dither as D
from engine.cmyk import palette as P

C70Y30 = [1 + i for i in P.cycle([(0, 70), (2, 30)])]
C50M50 = [1 + i for i in P.cycle([(0, 50), (1, 50)])]
M20Y40K40 = [1 + i for i in P.cycle([(1, 20), (2, 40), (3, 40)])]
BLACK = [5]


# ---------------------------------------------------------------- the old cutting, kept as the reference
def _old_turned(mesh_vertices, axis: int) -> np.ndarray:
    order = (1, 2, 0) if axis == 0 else (2, 0, 1)
    return mesh_vertices[:, order]


def _old_back(turned_vertices, axis: int) -> np.ndarray:
    order = (2, 0, 1) if axis == 0 else (1, 2, 0)
    return turned_vertices[:, order]


def _old_band_some(vertices, faces, face_recipe, patterns, layer_mm: float, first_mm: float):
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
    return (np.asarray(out.vertices, dtype=np.float64),
            np.concatenate([faces[rest], np.asarray(out.faces, dtype=np.int64)]),
            np.concatenate([rest, chosen[source]]))


def _old_cut_along(vertices, faces, cut_mask, axis: int, cell_mm: float, why: str, longer: bool):
    try:
        v, f, source = _old_band_some(_old_turned(vertices, axis), faces, cut_mask.astype(np.int64), [[0], [0, 1]],
                                      cell_mm, cell_mm)
    except BANDS.BandsError as error:
        raise D.DitherError(f"Cutting this model into {why} would make too many triangles for a slicer to open. "
                            f"Choose {'longer patches or ' if longer else ''}a taller layer height, or reduce the "
                            "model first (Simplify), then export again.") from error
    return _old_back(v, axis), f, source


def _old_dither(mesh, face_recipe, patterns, layer_mm, first_layer_mm, segment_mm=D.SEGMENT_MM,
                top_mm=D.CELL_TOP_MM):
    segment_mm, top_mm = float(segment_mm), float(top_mm)
    if not (segment_mm > 0 and top_mm > 0):
        raise D.DitherError("The patch sizes must be more than 0 mm.")
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64).reshape(-1, 3)
    face_recipe = np.asarray(face_recipe, dtype=np.int64).reshape(-1)
    table, lengths, mixed_recipe = BANDS._patterns(patterns)
    if len(face_recipe) != len(faces):
        raise D.DitherError("There must be one colour for every face. Make full colour again, then export.")
    if not len(faces):
        return trimesh.Trimesh(vertices, faces, process=False), np.zeros(0, dtype=np.int64), \
            np.zeros(0, dtype=np.int64)
    if face_recipe.min() < 0 or face_recipe.max() >= len(table):
        raise D.DitherError("A face is painted with a colour that has no recipe. Make full colour again.")
    used = vertices[faces.reshape(-1)]
    origin = used.min(axis=0)
    span = used.max(axis=0) - origin
    if max(span[0], span[1]) / min(segment_mm, top_mm) > FCH.MAX_LAYERS:
        raise D.DitherError(f"This model is {max(span[0], span[1]):,.0f} mm across, too wide to cut into "
                            f"{min(segment_mm, top_mm):g} mm patches. It is probably in the wrong units. Set its "
                            "real size (Scale), or choose the unit it was made in, then export again.")
    normals = np.asarray(mesh.face_normals, dtype=np.float64)
    top_like = np.abs(normals[:, 2]) >= D.TOP_NZ
    x_against_y = D.opposed(normals)
    mixed = mixed_recipe[face_recipe]
    try:
        v, f, source = _old_band_some(vertices, faces, face_recipe, patterns, layer_mm, first_layer_mm)
    except BANDS.BandsError as error:
        raise D.DitherError(str(error)) from error
    for axis in (0, 1):
        for size, which, why, longer in ((top_mm, top_like, f"{top_mm:g} mm squares on its tops", False),
                                         (segment_mm, ~top_like, f"{segment_mm:g} mm segments on its walls", True)):
            mask = mixed[source] & which[source]
            if not mask.any() or size >= span[axis]:
                continue
            v, f, step = _old_cut_along(v, f, mask, axis, size, why, longer)
            source = source[step]
    if len(f) > BANDS.MAX_FACES_OUT:
        raise D.DitherError(f"Dithering this model would make {len(f):,} triangles, more than the "
                            f"{BANDS.MAX_FACES_OUT:,} Meshwright writes. Choose longer patches or a taller layer "
                            "height, or reduce the model first (Simplify), then export again.")
    centre = v[f].mean(axis=1) - origin
    recipe = face_recipe[source]
    cell = np.where(top_like[source], top_mm, segment_mm)
    ix = np.floor(centre[:, 0] / cell + 1e-9)
    iy = np.floor(centre[:, 1] / cell + 1e-9)
    k = np.floor(FCH.layer_coordinate(centre[:, 2], float(layer_mm), float(first_layer_mm)) + 1e-9)
    together, _, _ = BANDS._patterns([D.grouped(p) for p in patterns])
    t = D.threshold(ix, iy, k, top_like[source], x_against_y[source])
    tools = np.where(mixed[source], D.pick(together, lengths, recipe, t), table[recipe, 0])
    return trimesh.Trimesh(v, f, process=False), tools.astype(np.int64), source.astype(np.int64)


# ---------------------------------------------------------------- the models
def _ball():
    ball = trimesh.creation.icosphere(subdivisions=4, radius=15.0)
    ball.apply_translation((0, 0, 15))
    return ball


def _box():
    box = trimesh.creation.box((20, 12, 9.6))                 # its top on a layer boundary, its sides on cells
    box.apply_translation((10, 6, 4.8))
    return box.subdivide().subdivide()


def _wall(degrees):
    wall = trimesh.creation.box((30, 2, 15))
    wall.apply_translation((0, 0, 7.5))
    wall.apply_transform(trimesh.transformations.rotation_matrix(np.radians(degrees), (0, 0, 1)))
    return wall.subdivide().subdivide()


def _cone():
    return trimesh.creation.cone(radius=12, height=10, sections=48).subdivide().subdivide()    # slopes, |nz| >= 0.7


def _steps():
    return trimesh.util.concatenate([trimesh.creation.box((20 - 4 * i, 20 - 4 * i, 2.0))
                                    .apply_translation((0, 0, 1 + 2 * i)) for i in range(4)])


def _with_unused_vertices():
    ball = _ball()
    far = np.vstack([[[-50.0, -50.0, -50.0]], ball.vertices, [[90.0, 90.0, 90.0]]])
    return trimesh.Trimesh(far, ball.faces + 1, process=False)


MODELS = {"ball": _ball, "box": _box, "diagonal wall": lambda: _wall(30), "opposed wall": lambda: _wall(-40),
          "cone": _cone, "steps": _steps, "unused vertices": _with_unused_vertices}


def _paint(mesh, how):
    if how == "regions":
        c = mesh.triangles_center
        recipe = ((np.floor(c[:, 0] / 3) + np.floor(c[:, 1] / 3) + np.floor(c[:, 2] / 3)) % 4).astype(np.int64)
        return recipe, [BLACK, C70Y30, C50M50, M20Y40K40]
    return np.zeros(len(mesh.faces), np.int64), [C70Y30] if how == "one mix" else [BLACK]


def _outcome(dither, *args):
    try:
        out, tools, source = dither(*args)
    except D.DitherError as error:
        return str(error)
    return [np.asarray(out.vertices), np.asarray(out.faces), tools, source]


def _assert_same(before, after):
    if isinstance(before, str) or isinstance(after, str):
        assert before == after
        return
    for name, a, b in zip(("vertices", "faces", "tools", "source"), before, after):
        assert a.dtype == b.dtype and a.shape == b.shape, name
        assert np.array_equal(a, b), f"{name}: {int((a != b).sum())} numbers differ"


# ---------------------------------------------------------------- the tests
@pytest.mark.parametrize("settings", [(0.12, 0.2, 4.0, 1.0), (0.08, 0.3, 8.0, 0.5)])
@pytest.mark.parametrize("paint", ["regions", "one mix", "one filament"])
@pytest.mark.parametrize("model", sorted(MODELS))
def test_the_faster_cutting_gives_the_same_mesh_tools_and_sources_to_the_bit(model, paint, settings):
    mesh = MODELS[model]()
    recipe, patterns = _paint(mesh, paint)
    before = _outcome(_old_dither, mesh, recipe, patterns, *settings)
    after = _outcome(D.dither, mesh, recipe, patterns, *settings)
    assert not isinstance(after, str)
    _assert_same(before, after)
    out = trimesh.Trimesh(after[0], after[1], process=False)
    assert out.is_watertight == trimesh.Trimesh(mesh.vertices, mesh.faces, process=False).is_watertight


@pytest.mark.parametrize("limit", [400, 3000, 9000, 30000])
@pytest.mark.parametrize("model", ["ball", "cone", "steps"])
def test_too_many_triangles_is_refused_at_the_same_size_in_the_same_words(model, limit, monkeypatch):
    # The faces held back from band (they cannot change) still count towards its
    # estimate, so a model is refused exactly where it was.
    monkeypatch.setattr(BANDS, "MAX_FACES_OUT", limit)
    mesh = MODELS[model]()
    recipe, patterns = _paint(mesh, "regions")
    for settings in ((0.12, 0.2, 4.0, 1.0), (0.08, 0.3, 8.0, 0.5)):
        _assert_same(_outcome(_old_dither, mesh, recipe, patterns, *settings),
                     _outcome(D.dither, mesh, recipe, patterns, *settings))


@pytest.mark.parametrize("paint", ["regions", "one filament"])
def test_impossible_heights_are_refused_in_the_same_words(paint):
    mesh = _cone()
    recipe, patterns = _paint(mesh, paint)
    for settings in ((-0.1, 0.2, 4.0, 1.0), (0.12, -0.2, 4.0, 1.0), (0.00001, 0.2, 4.0, 1.0)):
        before = _outcome(_old_dither, mesh, recipe, patterns, *settings)
        assert isinstance(before, str)
        _assert_same(before, _outcome(D.dither, mesh, recipe, patterns, *settings))


def test_band_names_the_faces_it_kept_whole_first_and_in_order():
    ball = _ball()
    recipe, patterns = _paint(ball, "regions")
    out, tools, source, whole = BANDS._band(ball, recipe, patterns, 0.12, 0.2)
    plain_out, plain_tools, plain_source = BANDS.band(ball, recipe, patterns, 0.12, 0.2, return_source=True)
    assert np.array_equal(out.faces, plain_out.faces) and np.array_equal(source, plain_source)
    assert np.array_equal(tools, plain_tools)
    kept = source[:whole]
    assert np.all(np.diff(kept) > 0)
    assert np.array_equal(np.asarray(out.faces)[:whole], np.asarray(ball.faces)[kept])
    assert not np.isin(source[whole:], kept).any()
