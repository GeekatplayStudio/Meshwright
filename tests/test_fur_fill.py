"""Grow fur on all of one colour: the fill is the area's own, and brush strokes add to it."""
import numpy as np
import pytest
import trimesh

from engine.service import MeshService, ServiceError

pytest.importorskip("manifold3d")

BUMPS = {"style": "bumps", "density": 5}


def painted(tmp_path):
    """A 20 mm box, red where x > 0 and blue elsewhere, as two filaments."""
    mesh = trimesh.creation.box((20, 20, 20)).subdivide().subdivide()      # no triangle across x = 0
    mesh.apply_translation((0, 0, 10))
    mesh.visual.face_colors = np.where(mesh.triangles_center[:, :1] > 0, [200, 30, 30, 255], [30, 30, 200, 255])
    path = tmp_path / "painted.ply"
    mesh.export(path)
    svc = MeshService(log=lambda *a, **k: None, autosave=False)
    svc.remember_saves = False
    svc.load(str(path))
    svc.reduce_colours(2)
    slots = svc.current.paint["slots"]
    red = int(np.bincount(slots[svc.current.mesh.triangles_center[:, 0] > 0]).argmax())
    return svc, red


def roots_x(res):
    return np.array([p[0] for shape in res["shape"] for p in shape["roots"]])


def test_a_fill_covers_all_of_its_filament_and_nothing_else(tmp_path):
    svc, red = painted(tmp_path)
    res = svc.fur_preview([dict(BUMPS, fill={"filament": red})], shape=True)
    x = roots_x(res)
    assert len(x) and np.all(x >= -1e-6)


def test_strokes_add_to_a_fill_instead_of_replacing_it(tmp_path):
    svc, red = painted(tmp_path)
    stroke = {"points": [[-10, 0, 10]], "radius_mm": 4, "order": 5}     # on the blue left side
    fill_only = svc.fur_preview([dict(BUMPS, fill={"filament": red}, order=1)])["areas"][0]["count"]
    both = svc.fur_preview([dict(BUMPS, fill={"filament": red}, order=1, strokes=[stroke])], shape=True)
    x = roots_x(both)
    assert both["areas"][0]["count"] > fill_only
    assert np.any(x < 0) and np.any(x > 0)


def test_a_fill_is_refused_with_a_side_or_in_another_shape(tmp_path):
    svc, red = painted(tmp_path)
    for area in ({"fill": {"filament": red}, "side": "+z"}, {"fill": red}, {"fill": {"filament": "1"}},
                 {"fill": {"filament": red, "hue": [0, 10]}}):
        with pytest.raises(ServiceError, match='Give a fill as'):
            svc.fur_preview([dict(BUMPS, **area)])


def test_a_fill_on_a_filament_the_model_no_longer_has_says_so(tmp_path):
    svc, red = painted(tmp_path)
    with pytest.raises(ServiceError):
        svc.fur_preview([dict(BUMPS, fill={"filament": 9})])
    # Applied as a fill, it is kept as one.
    svc.apply_fur([dict(BUMPS, fill={"filament": red})])
    assert svc.list_fur()["areas"][0]["fill"] == {"filament": red}
