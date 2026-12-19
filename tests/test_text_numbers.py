"""
Big text models open (engine/text_numbers.py): a 380 MB OBJ with 4.9 million faces never
finished opening, because np.fromstring copies all it has read every 4,096 numbers.
"""
import time
import warnings

import numpy as np
import pytest
import trimesh

from engine import text_numbers
from engine.model_loader import load_model


@pytest.fixture
def small_blocks(monkeypatch):
    monkeypatch.setattr(text_numbers, "BLOCK", 50)


def _quiet(text, **kw):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return np.fromstring(text, **kw), text_numbers.parse(text, **kw)


@pytest.mark.parametrize("as_bytes", [False, True])
@pytest.mark.parametrize("joint", [" ", "\n", "\r\n", "\t", "   "])
def test_blocks_give_exactly_what_numpy_gives(small_blocks, joint, as_bytes):
    rng = np.random.default_rng(1)
    for n in (1, 2, 7, 60, 500):
        text = joint.join(repr(x) for x in (rng.random(n) * 10.0 ** rng.integers(-9, 9, n)).tolist())
        for t in (text, f" {text} ", text + joint):
            want, got = _quiet(t.encode() if as_bytes else t, sep=" ", dtype=np.float64)
            assert np.array_equal(want, got) and want.dtype == got.dtype
    whole = " ".join(str(i) for i in range(-400, 400))
    want, got = _quiet(whole, sep=" ", dtype=np.int64)
    assert np.array_equal(want, got) and got.dtype == np.int64


def test_text_that_is_no_number_is_met_as_numpy_meets_it(small_blocks):
    # numpy 2.5 refuses it; the ones before stop there and say so in a warning.
    text = " ".join(["1.5"] * 40 + ["oops"] + ["2.5"] * 40)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        try:
            want = np.fromstring(text, sep=" ")
        except ValueError:
            with pytest.raises(ValueError):
                text_numbers.parse(text, sep=" ")
        else:
            assert len(want) == 40 and np.array_equal(want, text_numbers.parse(text, sep=" "))
    assert len(text_numbers.parse(" " * 400, sep=" ")) == 0


def test_a_word_longer_than_a_block_is_not_cut(small_blocks):
    long = "0." + "1" * 130
    want, got = _quiet(f"1 {long} 2 {long} 3", sep=" ", dtype=np.float64)
    assert np.array_equal(want, got) and len(got) == 5


def test_every_trimesh_reader_that_needs_it_has_it():
    # A trimesh that moves these readers must be noticed here, not by someone's big model.
    assert text_numbers.teach_trimesh() == list(text_numbers.READERS)
    assert trimesh.exchange.obj.np.fromstring is text_numbers.parse
    assert trimesh.exchange.obj.np.float64 is np.float64 and np.fromstring is not text_numbers.parse


def test_four_times_the_text_takes_about_four_times_as_long():
    # The old way took sixteen times as long. Measured against itself, so a slow machine passes too.
    def took(count):
        text, best = "0.123456 " * count, np.inf
        for _ in range(3):
            began = time.perf_counter()
            got = text_numbers.parse(text, sep=" ")
            best = min(best, time.perf_counter() - began)
        assert len(got) == count and (got == 0.123456).all()
        return best
    assert took(4_000_000) < 8 * took(1_000_000)


def test_the_rest_of_the_program_runs_while_a_long_text_is_read(monkeypatch):
    # numpy holds Python's lock for the whole of one call, so no call may be given the whole text.
    given, real = [], text_numbers._fromstring
    monkeypatch.setattr(text_numbers, "_fromstring", lambda text, **kw: (given.append(len(text)), real(text, **kw))[1])
    text = "0.123456 " * 600_000
    assert len(text_numbers.parse(text, sep=" ")) == 600_000
    assert len(given) >= 5 and max(given) <= text_numbers.BLOCK


def _written_obj(path, mesh, colours, normals=True):
    """As Blender writes one: a colour after each point, v//vn faces, and smoothing lines between them."""
    lines = ["# Blender 5.0.1", "o thing"]
    lines += ["v %.6f %.6f %.6f %.4f %.4f %.4f" % (*p, *c) for p, c in zip(mesh.vertices, colours)]
    lines += ["vn %.4f %.4f %.4f" % tuple(n) for n in mesh.face_normals]
    for i, f in enumerate(mesh.faces + 1):
        lines.append(f"s {i % 2}")
        lines.append("f " + " ".join(f"{k}//{i + 1}" for k in f) if normals else "f " + " ".join(map(str, f)))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_a_blender_obj_in_many_blocks_opens_whole_and_in_colour(tmp_path, monkeypatch):
    monkeypatch.setattr(text_numbers, "BLOCK", 3000)
    ball = trimesh.creation.icosphere(4, radius=10.0)
    colours = np.where(ball.vertices[:, 2:] > 0, [[0.9, 0.2, 0.1]], [[0.1, 0.3, 0.8]])
    path = tmp_path / "ball.obj"
    _written_obj(path, ball, colours)
    mesh, _ = load_model(str(path))
    assert len(mesh.faces) == len(ball.faces) and len(mesh.vertices) == len(ball.vertices) and mesh.is_watertight
    assert mesh.volume == pytest.approx(ball.volume, rel=1e-4)
    rgb = np.asarray(mesh.metadata["face_rgb"])
    assert len(rgb) == len(mesh.faces) and {0, 2} == set(np.argmax(rgb, axis=1).tolist())


def test_a_text_stl_in_many_blocks_opens_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(text_numbers, "BLOCK", 3000)
    ball = trimesh.creation.icosphere(3, radius=10.0)
    path = tmp_path / "ball.stl"
    path.write_text(trimesh.exchange.stl.export_stl_ascii(ball), encoding="ascii")
    mesh, _ = load_model(str(path))
    assert len(mesh.faces) == len(ball.faces) and mesh.is_watertight
    assert mesh.volume == pytest.approx(ball.volume, rel=1e-4)
