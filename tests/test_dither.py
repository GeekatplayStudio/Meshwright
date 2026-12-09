"""
Dithered mixing (dither.py): a mix printed as small patches of its filaments, so walls
show no stripes and flat tops mix too. The cells, the dither numbers, the cutting
(watertight, same volume) and the shares each filament comes out in.
"""
import numpy as np
import pytest
import trimesh

from engine import filament_changes as FCH
from engine.cmyk import dither as D
from engine.cmyk import palette as P

C70Y30 = [1 + i for i in P.cycle([(0, 70), (2, 30)])]             # tools 1 and 3
BLACK = [5]


def _ball(radius=15.0, subdivisions=4):
    ball = trimesh.creation.icosphere(subdivisions=subdivisions, radius=radius)
    ball.apply_translation((0, 0, radius))
    return ball


def _shares(mesh, tools, mask):
    area = mesh.area_faces
    total = area[mask].sum()
    return {int(t): float(area[mask & (tools == t)].sum() / total) for t in np.unique(tools[mask])}


@pytest.mark.parametrize("top", [False, True])
def test_the_dither_numbers_spread_evenly_along_either_direction(top):
    ix, iy, k = np.meshgrid(np.arange(40), np.arange(40), np.arange(40), indexing="ij")
    t = D.threshold(ix, iy, k, top)
    assert ((t >= 0) & (t < 1)).all()
    counts, _ = np.histogram(t, bins=10, range=(0, 1))
    assert counts.min() > 0.9 * t.size / 10 and counts.max() < 1.1 * t.size / 10
    # Any run of 10 cells in a row, along either direction, has 2 to 4 below 0.3: a 30 %
    # filament is never missing from a stretch, nor bunched in it.
    lines = [D.threshold(np.arange(200), 0, 0, top), D.threshold(0, np.arange(200), 0, top)]
    if not top:
        lines.append(D.threshold(0, 0, np.arange(200), top))           # up a wall
    for line in lines:
        runs = np.convolve(line < 0.3, np.ones(10), mode="valid")
        assert runs.min() >= 2 and runs.max() <= 4


def test_a_wall_is_never_the_same_row_of_patches_twice_running():
    row = [np.floor(D.threshold(np.arange(30), 0, k, False) * 10) for k in range(20)]
    assert all(not np.array_equal(a, b) for a, b in zip(row, row[1:]))


def test_a_cell_takes_one_stretch_of_the_dither_number_per_filament():
    assert D.grouped([1, 3, 1, 1, 1, 3, 1, 1, 3, 1]) == [1] * 7 + [3] * 3
    table = np.array([D.grouped([1, 3, 1, 1, 1, 3, 1, 1, 3, 1]), [5] * 10])
    lengths = np.array([10, 1])
    assert D.pick(table, lengths, [0, 0, 0, 1], [0.0, 0.69, 0.7, 0.99]).tolist() == [1, 1, 3, 5]


def test_a_dithered_ball_stays_closed_and_mixes_in_proportion_on_walls_and_tops():
    ball = _ball()
    recipe = np.zeros(len(ball.faces), dtype=np.int64)
    out, tools, source = D.dither(ball, recipe, [C70Y30], 0.12, 0.2)
    assert out.is_watertight
    assert out.volume == pytest.approx(ball.volume, rel=1e-9)
    assert np.array_equal(np.unique(source), np.arange(len(ball.faces)))
    top = np.abs(ball.face_normals[source][:, 2]) >= D.TOP_NZ
    for mask in (top, ~top):
        shares = _shares(out, tools, mask)
        assert set(shares) == {1, 3}
        assert shares[1] == pytest.approx(0.7, abs=0.03)


def test_one_filament_is_not_cut_and_keeps_its_tool():
    ball = _ball(subdivisions=3)
    recipe = (ball.triangles_center[:, 2] > 15).astype(np.int64)        # 0 the mix below, 1 black above
    out, tools, source = D.dither(ball, recipe, [C70Y30, BLACK], 0.12, 0.2)
    above = recipe[source] == 1
    assert (tools[above] == 5).all()
    assert set(np.unique(tools[~above])) == {1, 3}
    # Black faces are only re-triangulated beside the cut ones, never cut through.
    untouched = np.flatnonzero(ball.triangles_center[:, 2] > 25)
    assert np.isin(untouched, source).all()
    assert out.is_watertight


def test_a_flat_top_is_a_halftone_of_one_millimetre_cells():
    box = trimesh.creation.box((20, 20, 6))
    box.apply_translation((0, 0, 3))
    out, tools, _ = D.dither(box, np.zeros(len(box.faces), np.int64), [C70Y30], 0.2, 0.2)
    top = out.face_normals[:, 2] > 0.99
    cells = np.floor(out.triangles_center[top][:, :2] + 10.0).astype(int)
    # Every 1 mm cell is one filament, and neighbours differ somewhere in every row.
    grid = np.zeros((20, 20), dtype=int)
    for (x, y), tool in zip(cells, tools[top]):
        assert grid[x, y] in (0, tool)
        grid[x, y] = tool
    assert (grid > 0).all()
    assert all(len(set(row)) == 2 for row in grid)
    assert _shares(out, tools, top)[1] == pytest.approx(0.7, abs=0.05)


def test_walls_are_segments_of_the_length_asked_shifted_layer_by_layer():
    box = trimesh.creation.box((40, 2, 3))
    box.apply_translation((0, 0, 1.5))
    for segment in (2.0, 4.0, 8.0):
        out, tools, _ = D.dither(box, np.zeros(len(box.faces), np.int64), [C70Y30], 0.2, 0.2, segment)
        side = out.face_normals[:, 1] < -0.99                           # the long wall facing -y
        centre = out.triangles_center[side]
        layer = np.floor(FCH.layer_coordinate(centre[:, 2], 0.2, 0.2)).astype(int)
        cell = np.floor((centre[:, 0] + 20.0) / segment).astype(int)
        rows = {}
        for k, c, tool in zip(layer, cell, tools[side]):
            assert rows.setdefault((k, c), tool) == tool, "a segment is one filament"
        layers = sorted({k for k, _ in rows})
        cells = int(40 / segment)
        assert all(len({c for kk, c in rows if kk == k}) == cells for k in layers)
        pattern = [tuple(rows[(k, c)] for c in range(cells)) for k in layers]
        assert len(set(pattern)) > 1, "the segments move from layer to layer"


def test_a_wall_facing_any_way_round_gets_both_filaments_in_every_layer():
    # A wall running diagonally in plan (x up while y goes down) holds ix + iy still along
    # it; it must still be broken into patches, not printed as whole-layer stripes.
    tube = trimesh.creation.cylinder(radius=20.0, height=6.0, sections=72)
    tube.apply_translation((0, 0, 3.0))
    out, tools, source = D.dither(tube, np.zeros(len(tube.faces), np.int64), [C70Y30], 0.2, 0.2)
    wall = np.abs(out.face_normals[:, 2]) < 0.1
    centre = out.triangles_center
    angle = np.degrees(np.arctan2(centre[:, 1], centre[:, 0])) % 360
    layer = np.floor(FCH.layer_coordinate(centre[:, 2], 0.2, 0.2) + 1e-9).astype(int)
    area = out.area_faces
    for start in range(0, 360, 45):                                     # eight sectors
        sector = wall & (angle >= start) & (angle < start + 45) & (layer > 0)
        for k in np.unique(layer[sector]):
            here = sector & (layer == k)
            share = area[here & (tools == 3)].sum() / area[here].sum()
            assert 0.0 < share < 0.75, f"sector {start} deg, layer {k}: {share:.2f} of the 30 % filament"


def test_a_model_far_too_wide_for_its_patches_is_refused_in_words():
    box = trimesh.creation.box((100000, 10, 10))
    with pytest.raises(D.DitherError, match="probably in the wrong units"):
        D.dither(box, np.zeros(len(box.faces), np.int64), [C70Y30], 0.2, 0.2)
