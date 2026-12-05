"""Pictures of the model drawn without the 3D view, for assistants that cannot see the window."""
import base64
import io

import numpy as np
import pytest
import trimesh
from PIL import Image

from engine import snapshot as SN
from engine.service import MeshService, ServiceError


def _marked_block():
    """A slab with a tower standing on its +X end: easy to tell which way round a picture is."""
    slab = trimesh.creation.box(extents=(40, 20, 4))
    tower = trimesh.creation.box(extents=(6, 6, 30))
    tower.apply_translation((15, 0, 17))
    return trimesh.util.concatenate([slab, tower])


def _drawn(image):
    a = np.asarray(image, dtype=np.int16)
    return np.abs(a - np.array(SN.BACKGROUND)).sum(axis=2) > 12


def test_front_is_seen_from_minus_y_with_z_up_and_x_to_the_right():
    mesh = _marked_block()
    seen = _drawn(SN.render(mesh.vertices, mesh.faces, view="front", size=256))
    ys, xs = np.nonzero(seen)
    tall = xs[ys < ys.min() + 20]                  # the top rows are the tower
    assert tall.mean() > 128                       # standing at +X, on the right


def test_back_and_left_mirror_the_front():
    mesh = _marked_block()
    for view in ("back", "left"):
        seen = _drawn(SN.render(mesh.vertices, mesh.faces, view=view, size=256))
        ys, xs = np.nonzero(seen)
        if view == "back":
            assert xs[ys < ys.min() + 20].mean() < 128      # from behind, +X is on the left
        else:
            assert xs[ys < ys.min() + 20].mean() == pytest.approx(128, abs=30)   # end on: in the middle


def test_top_view_shows_the_tower_from_above():
    mesh = _marked_block()
    seen = _drawn(SN.render(mesh.vertices, mesh.faces, view="top", size=256))
    ys, xs = np.nonzero(seen)
    assert np.ptp(xs) == pytest.approx(2 * np.ptp(ys), rel=0.05)   # the slab is twice as long as it is deep


def test_the_model_is_drawn_in_its_colours_and_fills_the_picture():
    mesh = trimesh.creation.icosphere(subdivisions=2, radius=10)
    red = np.tile([200, 30, 30], (len(mesh.faces), 1))
    image = SN.render(mesh.vertices, mesh.faces, red, view="iso", size=256)
    a = np.asarray(image).astype(int)
    seen = _drawn(image)
    assert 0.4 < seen.mean() < 0.75
    reds = a[seen]
    assert (reds[:, 0] > reds[:, 1] + 40).mean() > 0.9


def test_an_unknown_side_is_refused_with_the_choices():
    mesh = trimesh.creation.box()
    with pytest.raises(SN.SnapshotError, match="front"):
        SN.render(mesh.vertices, mesh.faces, view="sideways")


def test_the_service_draws_a_light_copy_of_a_big_model_and_changes_nothing(monkeypatch):
    monkeypatch.setattr(SN, "MAX_FACES", 500)
    svc = MeshService(autosave=False)
    with pytest.raises(ServiceError):
        svc.snapshot()
    svc.load_demo()
    before = svc.state_list()
    out = svc.snapshot("front", 300)
    assert out["success"] and out["faces_drawn"] <= 520 and out["size"] == 300
    picture = Image.open(io.BytesIO(base64.b64decode(out["png_base64"])))
    assert picture.size == (300, 300)
    assert svc.state_list() == before
    again = svc.snapshot("top", 300)               # the light copy is kept for the next side
    assert again["faces_drawn"] == out["faces_drawn"]
