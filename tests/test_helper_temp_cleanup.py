"""
The helper processes leave nothing behind in %TEMP%.

Smart retopology and UV unwrapping hand their work to a child process through a
temporary folder. Reading the answer lazily kept the file open, and Windows will not
delete an open file, so every run left a folder behind: thousands of them on a
machine that had been used for a few days.
"""
import os
import tempfile

import pytest
import trimesh

from engine import mesh_retopo
from engine.texture import uv_unwrapper


@pytest.fixture
def own_temp(tmp_path, monkeypatch):
    """Point the helpers' temporary folders at an empty folder of the test's own."""
    root = tmp_path / "temp"
    root.mkdir()
    real = tempfile.mkdtemp
    monkeypatch.setattr(tempfile, "mkdtemp", lambda *a, **k: real(*a, **{**k, "dir": str(root)}))
    return root


@pytest.mark.skipif(not uv_unwrapper.HAS_XATLAS, reason="xatlas not installed")
def test_an_unwrap_leaves_no_folder_behind(own_temp):
    sphere = trimesh.creation.icosphere(subdivisions=2)
    out = uv_unwrapper.unwrap_corner_uv(sphere)
    assert out is not None
    assert os.listdir(own_temp) == []


def test_a_quadriflow_run_leaves_no_folder_behind(own_temp):
    pytest.importorskip("pyQuadriFlow")
    sphere = trimesh.creation.icosphere(subdivisions=3)
    got = mesh_retopo._run_quadriflow(sphere, 300, 0, False, False, lambda *a, **k: None)
    assert got is not None, "the QuadriFlow helper did not produce a result to check the clean-up with"
    assert os.listdir(own_temp) == []
