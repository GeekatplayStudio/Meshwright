"""Dense fur: 25,000 strands, spacing tested a batch at a time, and strands that stand up."""
import math
import time

import numpy as np
import pytest
import trimesh

from engine import fur


def _one_at_a_time(points, candidates, gap, limit):
    keep = []
    for i in candidates:
        if all(math.dist(points[i], points[j]) >= gap - 1e-8 for j in keep):
            keep.append(i)
            if len(keep) == limit:
                break
    return keep


@pytest.mark.parametrize("limit", [10, 10_000])
def test_batched_spacing_keeps_the_same_strands_as_one_at_a_time(monkeypatch, limit):
    monkeypatch.setattr(fur, "BATCH", 64)                  # many batches, and pairs across them
    points = np.random.default_rng(3).random((900, 3)) * [20, 20, .5]
    order = np.random.default_rng(4).permutation(900)
    assert fur._thin(points, order, 1.0, limit) == _one_at_a_time(points, order, 1.0, limit)


def test_stand_up_tilts_towards_up_and_never_past_the_limit():
    normals = np.array([[1, 0, 0], [0, 0, 1], [0, 0, -1], [0, -.6, -.8]], float)
    assert np.allclose(fur.standing(normals, 0), normals)
    d = fur.standing(normals, .5)
    assert np.allclose(np.linalg.norm(d, axis=1), 1)
    assert np.allclose(d[0], [math.sin(math.radians(45)), 0, math.cos(math.radians(45))])   # side: 45° up
    assert np.allclose(d[1], [0, 0, 1])                                                       # top stays up
    tilt = np.degrees(np.arccos(np.clip(np.sum(fur.standing(normals, 1) * normals, axis=1), -1, 1)))
    assert np.all(tilt <= fur.MAX_TILT_DEG + 1e-6)
    assert np.allclose(fur.standing(normals, 1)[0, 2], math.cos(math.radians(30)))           # side: 60° tilt


def test_stand_up_strands_on_a_ball_point_upwards():
    ball = trimesh.creation.icosphere(subdivisions=4, radius=15)
    ball.apply_translation((0, 0, 15))
    owners = (ball.face_normals[:, 2] > -.2).astype(int)
    area = {"id": 1, "style": "porcupine", "density": 20, "root_mm": .8, "tip_mm": .4, "spread": .3}
    straight = fur.plan(ball, owners, [area])[0]
    up = fur.plan(ball, owners, [dict(area, lift=1)])[0]
    # Leaning together, a few strands give way to keep apart along their length.
    assert len(up["roots"]) >= .9 * len(straight["roots"])
    rise = lambda p: (p["tips"][:, 2] - p["roots"][:, 2]) / np.linalg.norm(p["tips"] - p["roots"], axis=1)
    assert rise(up).min() > rise(straight).min() + .3 and rise(up).mean() > rise(straight).mean()


def test_twenty_five_thousand_strands_place_in_seconds():
    assert fur.MAX_STRANDS == 25000
    ball = trimesh.creation.icosphere(subdivisions=5, radius=32)
    ball.apply_translation((0, 0, 32))
    owners = (ball.face_normals[:, 2] > 0).astype(int)
    cm2 = ball.area_faces[owners == 1].sum() / 100
    start = time.perf_counter()
    p = fur.plan(ball, owners, [{"id": 1, "style": "porcupine", "density": 20000 / cm2, "root_mm": .4,
                                 "tip_mm": .3, "spread": .3, "lift": .5}])[0]
    took = time.perf_counter() - start
    assert len(p["roots"]) >= 19500 and took < 30            # nearly all fit at this crowding
    gaps = __import__("scipy.spatial", fromlist=["cKDTree"]).cKDTree(p["roots"]).query(p["roots"], k=2)[0][:, 1]
    assert gaps.min() >= .4 - 1e-6                         # roots never closer than touching


def test_the_limit_is_read_when_planning(monkeypatch):
    box = trimesh.creation.box((20, 20, 20))
    owners = (box.face_normals[:, 2] > .9).astype(int)
    monkeypatch.setattr(fur, "MAX_STRANDS", 10)
    with pytest.raises(fur.TooManyStrands, match="limit is 10 across"):
        fur.plan(box, owners, [{"id": 1, "density": 40}])


def _closest_along(p, start=.25):
    """Each strand's least air to a neighbour from `start` of the way up to its tip, in mm."""
    from scipy.spatial import cKDTree
    r, t = p["roots"], p["tips"]
    s = np.linspace(start, 1, 25)
    _, near = cKDTree(r).query(r, k=9)
    best = np.full(len(r), np.inf)
    for j in near[:, 1:].T:
        a = r[:, None] + (t - r)[:, None] * s[None, :, None]
        d = t[j] - r[j]
        u = np.clip(np.einsum("nsk,nk->ns", a - r[j][:, None], d) / np.einsum("nk,nk->n", d, d)[:, None], 0, 1)
        gap = np.linalg.norm(a - (r[j][:, None] + u[..., None] * d[:, None]), axis=2)
        width = lambda x: p["root_mm"] + (p["tip_mm"] - p["root_mm"]) * x
        best = np.minimum(best, (gap - (width(s)[None] + width(u)) / 2).min(axis=1))
    return best


def test_strands_that_stand_up_do_not_fuse_along_their_length():
    ball = trimesh.creation.icosphere(subdivisions=5, radius=20)
    ball.apply_translation((0, 0, 20))
    owners = (ball.face_normals[:, 2] > -.2).astype(int)
    for lift, most in ((.5, 0), (1, .03)):
        p = fur.plan(ball, owners, [{"id": 1, "style": "porcupine", "lift": lift}])[0]
        assert (_closest_along(p) < -.05).mean() <= most              # was 7 % at 0.5 and 34 % at 1
