"""Selective fuzzy skin in third-party multipart 3MF files."""
import os
import re
import subprocess
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import numpy as np
import pytest
import trimesh

from engine import colour_export as ce
from engine.service import MeshService


def model(tmp_path):
    mesh = trimesh.creation.box((20, 20, 6))
    path = tmp_path / "cube.stl"
    mesh.export(path)
    svc = MeshService()
    svc.remember_saves = False
    svc.load(str(path))
    return svc


def triangles(path):
    with ZipFile(path) as archive:
        root = ET.fromstring(archive.read("3D/3dmodel.model"))
        return [mesh.findall(".//{*}triangle") for mesh in root.findall(".//{*}mesh")]


def test_only_selected_faces_are_fuzzy_and_no_extra_solid(tmp_path, monkeypatch):
    svc = model(tmp_path)
    mesh = svc.current.mesh
    monkeypatch.setattr("engine.fur.body_solid", lambda *_: pytest.fail("Fuzzy needs no boolean engine"))
    svc.add_fur({"style": "fuzzy", "side": "+x", "name": "Velvet", "colour": "#998877"})
    result = svc.fur_preview(shape=True)
    row, = result["areas"]
    assert row["area_mm2"] == pytest.approx(120)
    assert row["faces"] == 2 and "count" not in row
    assert result["shape"][0]["fuzzy"] and result["shape"][0]["count"] == 2
    assert svc.current.mesh is mesh
    path = tmp_path / "fuzzy.3mf"
    svc.export_fur(str(path))
    body, = triangles(path)
    assert len(body) == len(mesh.faces)
    for tri, normal in zip(body, mesh.face_normals):
        assert tri.get("paint_fuzzy_skin") == ("4" if normal[0] > .99 else None)
        assert tri.get("paint_color") == ("8" if normal[0] > .99 else None)
    assert "fur_recipe" not in svc.undo()
    assert svc.redo()["fur_recipe"]["areas"][0]["style"] == "fuzzy"


def test_fuzzy_preserves_body_paint_and_last_area_wins(tmp_path):
    svc = model(tmp_path)
    st = svc.current
    slots = np.where(st.mesh.face_normals[:, 0] < 0, 2, 1).astype(np.uint8)
    st.paint = {"slots": slots.copy(), "palette": [{"hex": "#ffffff"}, {"hex": "#000000"}]}
    path = tmp_path / "coloured.3mf"
    saved = svc.export_fur(str(path), [
        {"side": "+x", "style": "fuzzy", "name": "Old"},
        {"side": "+x", "style": "fuzzy", "name": "New"},
        {"side": "+y", "style": "fuzzy", "name": "Side"}])
    assert [a["name"] for a in saved["areas"]] == ["New", "Side"]
    np.testing.assert_array_equal(st.paint["slots"], slots)
    body, = triangles(path)
    for tri, normal, slot in zip(body, st.mesh.face_normals, slots):
        expected = 3 if normal[0] > .9 else 4 if normal[1] > .9 else int(slot)
        assert tri.get("paint_color") == ce.paint_code(expected)
        assert ("paint_fuzzy_skin" in tri.attrib) == (expected >= 3)


def test_mixed_styles_leave_solid_parts_unmarked(tmp_path):
    pytest.importorskip("manifold3d")
    svc = model(tmp_path)
    path = tmp_path / "mixed.3mf"
    svc.export_fur(str(path), [{"style": "fuzzy"}, {"style": "bumps", "side": "+z", "density": 1}])
    body, bumps = triangles(path)
    assert sum("paint_fuzzy_skin" in t.attrib for t in body) == 10
    assert bumps and all("paint_fuzzy_skin" not in t.attrib for t in bumps)


@pytest.mark.parametrize("bad", [[True], [0] * 12, [[False]] * 12])
def test_bad_fuzzy_mask_cannot_replace_existing_file(tmp_path, bad):
    path = tmp_path / "keep.3mf"
    path.write_bytes(b"untouched")
    mesh = trimesh.creation.box()
    part = {"faces": mesh.faces, "vertices": mesh.vertices, "name": "Body",
            "states": np.zeros(12, dtype=int), "fuzzy": bad}
    with pytest.raises(ValueError, match="boolean"):
        ce.write_parts_3mf([part], [{"hex": "#112233"}], str(path))
    assert path.read_bytes() == b"untouched"


@pytest.mark.skipif(not os.environ.get("MESHWRIGHT_BAMBU_CLI"), reason="Optional local Bambu Studio integration")
def test_bambu_slices_only_the_marked_side(tmp_path):
    svc = model(tmp_path)
    path = tmp_path / "fuzzy.3mf"
    svc.export_fur(str(path), [{"style": "fuzzy", "side": "+x"}])
    subprocess.run([os.environ["MESHWRIGHT_BAMBU_CLI"], "--slice", "0", "--outputdir", str(tmp_path), str(path)],
                   cwd=tmp_path, check=True, timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    gcode = (tmp_path / "plate_1.gcode").read_text(errors="replace")
    # In the default profile this centred cube has straight walls except at +X.
    walls = [section.split("; FEATURE:")[0] for section in gcode.split("; FEATURE: Outer wall")[1:]]
    checked = 0
    for wall in walls[2:-2]:
        moves = re.findall(r"^G1 X([-\d.]+) Y([-\d.]+) E[.\d]+", wall, re.MULTILINE)
        if len(moves) < 10:
            continue
        x, y = np.asarray(moves, dtype=float).T
        interior = (y > y.min() + 1) & (y < y.max() - 1)
        assert np.count_nonzero(interior & (x > x.max() - 1)) > 5
        assert np.count_nonzero(interior & (x < x.min() + 1)) <= 2
        assert np.ptp(x[interior & (x > x.max() - 1)]) > .05
        checked += 1
    assert checked >= 10
