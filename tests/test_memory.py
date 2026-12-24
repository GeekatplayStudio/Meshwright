"""Dropped meshes are given back, and running out of memory is said in words."""
import gc
import weakref

import numpy as np
import pytest
import trimesh

from engine import memory as MEM
from engine import wall_thickness as WT
from engine.service import MeshService


def test_collects_only_once_there_is_enough_to_matter(monkeypatch):
    held = [1000 * 2**20]
    monkeypatch.setattr(MEM, "held", lambda: held[0])
    monkeypatch.setattr(MEM, "_level", held[0])
    assert not MEM.let_go()
    held[0] += MEM.GROWN - 1
    assert not MEM.let_go()
    held[0] += 1
    assert MEM.let_go()
    assert not MEM.let_go()                                 # measured from where it was left
    assert MEM.let_go(dropped=MEM.GROWN)                    # a closed model is not growth, and counts


def test_a_dropped_mesh_is_freed(monkeypatch):
    monkeypatch.setattr(MEM, "GROWN", -2**60)           # always
    gc.disable()
    try:
        mesh = trimesh.creation.box()
        ref = weakref.ref(mesh)
        del mesh
        MEM.let_go()
        assert ref() is None
    finally:
        gc.enable()


@pytest.mark.parametrize("why, short", [
    (MemoryError("Unable to allocate 363. MiB for an array"), True),
    (RuntimeError("bad allocation"), True),
    (ValueError("OpenCV(5.0) error: (-4:Insufficient memory) Failed to allocate 9 bytes"), True),
    (ValueError("the model has no faces"), False),
])
def test_what_counts_as_out_of_memory(why, short):
    assert MEM.ran_out(why) is short


def test_thickening_keeps_no_more_than_two_meshes(monkeypatch):
    """Every attempt of every pass used to stay in memory: twenty of them on a rough figure."""
    ball = trimesh.creation.icosphere(subdivisions=4, radius=30.0)
    rng = np.random.default_rng(1)
    inner = ball.vertices * (29.4 / 30.0)
    v = np.vstack([ball.vertices, inner]) + rng.normal(0, 0.03, (2 * len(ball.vertices), 3))
    f = np.vstack([ball.faces, ball.faces[:, ::-1] + len(ball.vertices)])
    shell = trimesh.Trimesh(v, f, process=False)
    seen, most = [], [0]
    whole = WT._state

    def watched(mesh, limit):
        seen.append(weakref.ref(mesh))
        most[0] = max(most[0], sum(r() is not None for r in seen))
        return whole(mesh, limit)

    monkeypatch.setattr(WT, "_state", watched)
    monkeypatch.setattr(MEM, "GROWN", -2**60)           # always
    gc.disable()
    try:
        _, report = WT.thicken(shell, 0.8)
    finally:
        gc.enable()
    assert report["changed"] and len(seen) > 3
    assert most[0] <= 2


def test_volume_is_the_mesh_volume_exactly():
    for solid in (trimesh.creation.box((3, 4, 5)), trimesh.creation.icosphere(subdivisions=4, radius=30),
                  trimesh.creation.torus(10, 3)):
        solid.apply_translation([5, -3, 0.2])
        assert WT._volume(solid) == solid.volume


@pytest.mark.parametrize("why, says", [
    (MemoryError("Unable to allocate 363. MiB"), "not enough free memory"),
    (RuntimeError("Unknown C++ exception"), "RuntimeError: Unknown C++ exception"),
])
def test_one_step_failing_does_not_end_make_printable(monkeypatch, why, says):
    svc = MeshService(autosave=False)
    svc.load_demo()

    def broken(*_a, **_k):
        raise why

    monkeypatch.setattr(svc, "wall_check", broken)
    flow = svc.make_printable(printer_id="bambu lab|a1 mini", longest_mm=60.0)["flow"]
    steps = {e["id"]: e for e in flow["steps"]}
    assert steps["walls"]["status"] == "failed" and says in steps["walls"]["detail"]
    assert "It changed nothing" in steps["walls"]["detail"]
    assert steps["scale"]["status"] == "done"
    assert steps["check"]["status"] in ("done", "advice")   # the steps after it still ran
    assert svc._flow_step is None


def test_asking_for_more_than_there_is_raises_instead_of_crashing():
    """Embree ends the whole program when it runs out, so the question comes first."""
    MEM.need(0)
    MEM.need(MEM.GROWN)
    with pytest.raises(MemoryError):
        MEM.need(2**60)


def test_no_room_to_thicken_is_said_before_any_work(monkeypatch):
    asked = []

    def none(size):
        asked.append(size)
        raise MemoryError("Unable to allocate")

    monkeypatch.setattr(MEM, "need", none)
    monkeypatch.setattr(WT, "_prepare", lambda _m: pytest.fail("started without the memory for it"))
    box = trimesh.creation.box()
    for work in (WT.measure, WT.thicken):
        with pytest.raises(MemoryError):
            work(box, 0.8)
    assert asked == [12 * WT.MEASURE_BYTES, 12 * WT.THICKEN_BYTES]


def test_a_step_that_fails_after_changing_the_model_says_so(monkeypatch):
    svc = MeshService(autosave=False)
    svc.load_demo()
    said = []
    svc.log = lambda message, level="info": said.append(message)
    scaled = svc.set_size

    def half_done(*a, **k):
        scaled(*a, **k)
        raise MemoryError

    monkeypatch.setattr(svc, "set_size", half_done)
    flow = svc.make_printable(printer_id="bambu lab|a1 mini", steps=["scale"], longest_mm=60.0)["flow"]
    step = flow["steps"][0]
    assert step["status"] == "failed" and "already done is kept" in step["detail"]
    assert step["changes"] == 1
    assert any("(part of it)" in line for line in said)
