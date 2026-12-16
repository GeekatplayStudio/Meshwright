"""An STL rounds its numbers: triangles that lose their width are left out, so no speck of a body is made."""
import numpy as np
import pytest
import trimesh

from engine import colour_export
from engine.mesh_exporter import export_to_format


def almost_split_box():
    """A closed box with one corner doubled a hair away from itself, 100 mm out: two triangles with no width in an STL."""
    box = trimesh.creation.box((10, 10, 10))
    box.apply_translation((100, 100, 100))
    v, f = np.asarray(box.vertices), np.asarray(box.faces)
    a, b, c = f[0]
    other = next(i for i, t in enumerate(f) if i and {a, b} <= set(t.tolist()))
    d = next(x for x in f[other] if x not in (a, b))
    k = len(v)
    v = np.vstack([v, v[a] + (v[b] - v[a]) * 1e-9])       # on the edge a-b, next to a
    f = np.vstack([np.delete(f, [0, other], axis=0), [[a, k, c], [k, b, c], [b, k, d], [k, a, d]]])
    mesh = trimesh.Trimesh(v, f, process=False)
    assert mesh.is_watertight and mesh.is_winding_consistent
    return mesh


@pytest.mark.parametrize("coloured", [False, True])
def test_triangles_without_width_are_left_out_and_the_rest_is_closed(tmp_path, coloured):
    mesh, path = almost_split_box(), str(tmp_path / "box.stl")
    if coloured:
        colour_export.write_stl(mesh, np.full((len(mesh.faces), 3), 200, np.uint8), path)
    else:
        export_to_format(mesh, path, "stl", align_origin=False)
    back = trimesh.load(path)
    assert len(trimesh.load(path, process=False).faces) == 12
    assert back.is_watertight and back.volume == pytest.approx(1000, rel=1e-5)
    assert len(back.split(only_watertight=False)) == 1


def test_a_model_too_small_for_the_numbers_is_still_written(tmp_path):
    box = trimesh.creation.box((1e-9, 1e-9, 1e-9))
    box.apply_translation((100, 100, 100))
    assert not colour_export.lost_in_stl(box.triangles).any()
