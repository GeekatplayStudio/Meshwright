"""
Files that should not be able to hurt Meshwright, and saves that should not be able
to hurt the files people already have.

Found by a second-engineer review (2026-12-09), every one reproduced first:

* a damaged FBX closed the whole window (the in-process MeshLab fallback died on it
  with an access violation), and a binary STL cut short by a failed download hung it
  for good (MeshLab looped on it);
* a Windows-code-page OBJ lost its texture coordinates, and a code-page ASCII STL did
  not open at all, because trimesh wants charset_normalizer for anything not UTF-8;
* "Export textured GLB" wrote the model lying on its back;
* two textured OBJs saved into one folder shared "material.mtl" and "material_0.png",
  so the second overwrote the first one's texture, and a batch run failed;
* a save that failed half-way left a broken file in place of the good one;
* the folder the Open dialog remembers was written without the history's lock.
"""
import errno
import json
import os
import struct
import subprocess
import sys
import threading

import numpy as np
import pytest
import trimesh
from PIL import Image

from engine import atomic_file, browse
from engine import mesh_exporter as ME
from engine import model_loader as ML
from engine import quads
from engine.batch import BatchRunner
from engine.service import MeshService
from engine.validation import ValidationError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Opened in a child process, so a crash is an exit code and a hang is a timeout here
# rather than the end of the test run.
CHILD = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from engine import model_loader as ML
try:
    ML.load_model(sys.argv[2])
    print(json.dumps({"opened": True}))
except Exception as e:
    print(json.dumps({"opened": False, "type": type(e).__name__,
                      "plain": isinstance(e, ML.ValidationError), "message": str(e)}))
"""


def open_in_child(path, timeout=120):
    try:
        done = subprocess.run([sys.executable, "-c", CHILD, ROOT, str(path)], capture_output=True,
                              timeout=timeout, cwd=ROOT)
    except subprocess.TimeoutExpired:
        pytest.fail(f"Opening {os.path.basename(path)} did not finish in {timeout} s: it hangs")
    assert done.returncode == 0, (
        f"Opening {os.path.basename(path)} killed the process (exit code {done.returncode:#x}); "
        f"in the app that is the window closing. stderr: {done.stderr.decode('utf-8', 'replace')[-500:]}")
    return json.loads(done.stdout.decode("utf-8").strip().splitlines()[-1])


def quiet():
    svc = MeshService(autosave=False)
    svc.remember_saves = False
    return svc


# ================================================================ 1. damaged files
@pytest.mark.skipif(not ML.HAS_UFBX, reason="ufbx is not installed")
def test_a_damaged_fbx_is_a_plain_message_not_a_closed_window(tmp_path):
    junk = tmp_path / "Robot.fbx"
    junk.write_bytes(b"Kaydara FBX Binary  \x00 junk")
    told = open_in_child(junk)
    assert not told["opened"]
    assert told["plain"], f"a {told['type']} is shown as a raw error"
    assert "Robot.fbx" in told["message"] and "Re-export" in told["message"], told["message"]


def test_a_binary_stl_that_stops_part_way_says_so_instead_of_hanging(tmp_path):
    cut = tmp_path / "Benchy.stl"
    # A header promising 1000 triangles, then only 120 bytes of them.
    cut.write_bytes(b"\0" * 80 + struct.pack("<I", 1000) + b"\0" * 120)
    told = open_in_child(cut, timeout=60)
    assert not told["opened"] and told["plain"]
    assert told["message"].startswith("This STL is incomplete (the file stops part-way)")
    assert "Download or export it again." in told["message"]


def test_an_stl_one_triangle_short_is_incomplete_too(tmp_path):
    triangle = struct.pack("<12fH", 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0)
    cut = tmp_path / "short.stl"
    cut.write_bytes(b"\0" * 80 + struct.pack("<I", 2) + triangle + triangle[:20])
    with pytest.raises(ValidationError, match="This STL is incomplete"):
        ML.load_model(str(cut))


def test_complete_stls_still_open_including_a_binary_one_whose_header_says_solid(tmp_path):
    box = trimesh.creation.box(extents=(10, 20, 30))
    binary = tmp_path / "cad.stl"
    data = bytearray(trimesh.exchange.stl.export_stl(box))
    data[:80] = b"solid exported by a CAD program".ljust(80, b" ")   # some CAD programs do this
    binary.write_bytes(bytes(data))
    text = tmp_path / "text.stl"
    text.write_text(trimesh.exchange.stl.export_stl_ascii(box), encoding="ascii")
    for path in (binary, text):
        mesh, _ = ML.load_model(str(path), with_stats=False)
        assert len(mesh.faces) == 12, path.name
        assert np.allclose(mesh.extents, (10, 20, 30)), path.name


class Recorder:
    """Stands in for PyMeshLab and remembers every file it was asked to read."""

    def __init__(self):
        self.asked = []
        recorder = self

        class MeshSet:
            def load_new_mesh(self, path):
                recorder.asked.append(os.path.splitext(path)[1].lower())
                raise RuntimeError("not really MeshLab")

        self.MeshSet = MeshSet


def test_meshlab_is_only_asked_for_the_formats_nothing_else_reads(tmp_path, monkeypatch):
    fake = Recorder()
    monkeypatch.setattr(ML, "ml", fake, raising=False)
    monkeypatch.setattr(ML, "HAS_PYMESHLAB", True)
    files = {"a.obj": b"this is not an obj", "b.ply": b"ply\nformat binary_little_endian 1.0\n",
             "c.off": b"OFF\n3 1 0\n0 0 0\n", "d.glb": b"not a glb", "e.stl": b"solid x\nnonsense\n",
             "f.dae": b"<xml>", "g.3ds": b"MM junk"}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
        try:
            ML.load_model(str(tmp_path / name))       # some come back empty, which the service refuses
        except Exception:                             # noqa: BLE001 - only who was asked matters here
            pass
    assert sorted(fake.asked) == [".3ds", ".dae"], (
        f"MeshLab was asked to read {fake.asked}; in-process it can crash or hang on a damaged file")


# ================================================================ 4. not UTF-8
CP1252_OBJ = ("# Modèle créé par Zoë\no Tête\nv 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\n"
              "vt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\nf 1/1 3/2 4/3\nf 1/1 4/2 2/3\nf 2/1 4/2 3/3\n")


def test_a_windows_code_page_obj_keeps_its_texture_coordinates(tmp_path):
    path = tmp_path / "Zoë.obj"
    path.write_bytes(CP1252_OBJ.encode("cp1252"))
    with pytest.raises(UnicodeDecodeError):
        path.read_bytes().decode("utf-8")                  # the case is real: not UTF-8
    mesh, _ = ML.load_model(str(path), with_stats=False)
    assert len(mesh.faces) == 4
    assert mesh.metadata["corner_uv"] is not None, "the UVs were lost on the way in"


def test_a_windows_code_page_ascii_stl_opens(tmp_path):
    path = tmp_path / "piece.stl"
    path.write_bytes(("solid Pièce\nfacet normal 0 0 1\n outer loop\n  vertex 0 0 0\n  vertex 1 0 0\n"
                      "  vertex 0 1 0\n endloop\nendfacet\nendsolid Pièce\n").encode("cp1252"))
    mesh, _ = ML.load_model(str(path), with_stats=False)
    assert len(mesh.faces) == 1


def test_a_ply_with_a_code_page_comment_in_its_header_opens(tmp_path):
    body = "0 0 0\n1 0 0\n0 1 0\n0 0 1\n3 0 2 1\n3 0 1 3\n3 0 3 2\n3 1 2 3\n"
    head = ("ply\nformat ascii 1.0\ncomment Créé par Zoë\nelement vertex 4\nproperty float x\n"
            "property float y\nproperty float z\nelement face 4\nproperty list uchar int vertex_indices\nend_header\n")
    path = tmp_path / "tetra.ply"
    path.write_bytes((head + body).encode("cp1252"))
    mesh, _ = ML.load_model(str(path), with_stats=False)
    assert len(mesh.faces) == 4


# ================================================================ textured models
def textured_obj(folder, name, colour, extents=(10, 20, 30)):
    """A box wearing a one-colour texture through its UVs, as OBJ + MTL + PNG."""
    os.makedirs(folder, exist_ok=True)
    Image.new("RGB", (64, 64), colour).save(os.path.join(folder, name + ".png"))
    with open(os.path.join(folder, name + ".mtl"), "w") as mtl:
        mtl.write(f"newmtl m\nKd 1 1 1\nmap_Kd {name}.png\n")
    box = trimesh.creation.box(extents=extents)
    lines = [f"mtllib {name}.mtl", "usemtl m"] + [f"v {x} {y} {z}" for x, y, z in box.vertices]
    lines += ["vt 0 0", "vt 1 0", "vt 0 1"] + [f"f {a + 1}/1 {b + 1}/2 {c + 1}/3" for a, b, c in box.faces]
    path = os.path.join(folder, name + ".obj")
    with open(path, "w") as obj:
        obj.write("\n".join(lines) + "\n")
    return path


# ================================================================ 2. textured GLB
def test_export_textured_glb_stands_the_right_way_up(tmp_path):
    svc = quiet()
    svc.load(textured_obj(str(tmp_path / "src"), "box", (200, 30, 30)))
    held = svc._require().mesh
    before = held.vertices.copy()
    assert np.allclose(held.extents, (10, 20, 30))

    out = str(tmp_path / "baked.glb")
    svc.bake_and_export_glb(out)
    assert np.array_equal(held.vertices, before), "exporting turned the model on screen"

    stored = trimesh.load(out, force="mesh", process=False)
    assert np.allclose(stored.extents, (10, 30, 20)), "a GLB is Y-up: the height goes along Y in the file"
    again = quiet()
    again.load(out)
    assert np.allclose(again._require().mesh.extents, (10, 20, 30)), "reopened, it should stand as it was"
    svc.close()
    again.close()


# ================================================================ 3. textured OBJ names
def test_two_textured_objs_in_one_folder_keep_their_own_textures(tmp_path):
    out = tmp_path / "exports"
    out.mkdir()
    for name, colour in (("red", (255, 0, 0)), ("blue", (0, 0, 255))):
        svc = quiet()
        svc.load(textured_obj(str(tmp_path / ("src_" + name)), name, colour))
        svc.export_model(str(out / f"{name} copy.obj"), "obj")
        svc.close()

    files = sorted(os.listdir(out))
    assert "material.mtl" not in files and "material_0.png" not in files, files
    for name, colour in (("red", (255, 0, 0)), ("blue", (0, 0, 255))):
        svc = quiet()
        svc.load(str(out / f"{name} copy.obj"))
        assert svc._require().uv is not None and svc.materials.has_textures(), f"{name} lost its texture"
        assert svc.materials.albedo.getpixel((5, 5)) == colour, f"{name} wears the other model's texture"
        svc.close()


def test_a_name_already_taken_in_a_batch_folder_gets_its_own_sentence(tmp_path):
    work, beside = tmp_path / "work", tmp_path / "models"
    work.mkdir()
    beside.mkdir()
    for name in ("robot-fixed.obj", "robot-fixed.mtl"):
        (work / name).write_text("new")
    (beside / "robot-fixed.mtl").write_text("someone else's")

    told = BatchRunner._move_out(str(work), str(beside), ["robot-fixed.obj", "robot-fixed.mtl"])
    assert isinstance(told, str) and "robot-fixed.mtl is already in this folder" in told, told
    assert "read-only or full" not in told
    assert sorted(os.listdir(beside)) == ["robot-fixed.mtl"], "all or nothing: the OBJ must not stay alone"
    assert (beside / "robot-fixed.mtl").read_text() == "someone else's"
    (work / "robot-fixed.obj").write_text("new")
    assert BatchRunner._move_out(str(work), str(beside), ["robot-fixed.obj"]) is None


# ================================================================ 7. saves that fail
def test_a_save_that_fails_half_way_leaves_the_earlier_file_as_it_was(tmp_path, monkeypatch):
    mesh = trimesh.creation.icosphere(subdivisions=2, radius=10)
    target = tmp_path / "keep.stl"
    ME.export_to_format(mesh, str(target), "stl")
    good = target.read_bytes()

    def runs_out_of_disk(self, file_obj=None, file_type=None, **kwargs):
        with open(file_obj, "wb") as handle:
            handle.write(b"half a file")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(trimesh.Trimesh, "export", runs_out_of_disk)
    with pytest.raises(OSError):
        ME.export_to_format(mesh, str(target), "stl")
    assert target.read_bytes() == good, "the earlier export was overwritten by a broken one"
    assert os.listdir(tmp_path) == ["keep.stl"], "a .part file was left behind"


def test_a_quad_obj_that_fails_half_way_leaves_the_earlier_file_as_it_was(tmp_path, monkeypatch):
    mesh = trimesh.creation.box(extents=(4, 4, 4))
    target = tmp_path / "quads.obj"
    quads.write_obj(mesh, str(target))
    good = target.read_bytes()

    def broken(values):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(quads, "_text", broken)
    with pytest.raises(OSError):
        quads.write_obj(mesh, str(target))
    assert target.read_bytes() == good
    assert os.listdir(tmp_path) == ["quads.obj"]


def test_a_file_held_open_for_a_moment_is_still_replaced(tmp_path, monkeypatch):
    target = tmp_path / "model.stl"
    target.write_bytes(b"old")
    real, refusals = os.replace, []

    def busy_twice(src, dst):
        if len(refusals) < 2:
            refusals.append(dst)
            raise PermissionError(errno.EACCES, "in use by another process")
        return real(src, dst)

    monkeypatch.setattr(atomic_file.os, "replace", busy_twice)
    with atomic_file.replacing(str(target)) as part:
        with open(part, "wb") as handle:
            handle.write(b"new")
    assert target.read_bytes() == b"new" and len(refusals) == 2
    assert os.listdir(tmp_path) == ["model.stl"]


def test_a_quad_obj_can_be_named_in_any_alphabet(tmp_path):
    svc = quiet()
    svc.load(textured_obj(str(tmp_path / "src"), "box", (20, 160, 40)))
    target = tmp_path / "модель.obj"
    svc.export_model(str(target), "obj_quads")
    assert sorted(os.listdir(tmp_path)) == sorted(["src", "модель.obj", "модель.mtl", "модель.png"])
    again = quiet()
    again.load(str(target))
    assert again.materials.has_textures()
    svc.close()
    again.close()


# ================================================================ 8a. measured once
def _strip(report, fmt):
    # A 3MF carries a random UUID, so its compressed size moves by a byte or two.
    skip = ("output_path", "filename") + (("file_size_bytes", "file_size_mb") if fmt == "3mf" else ())
    return {k: v for k, v in report.items() if k not in skip}


@pytest.mark.parametrize("fmt", ["stl", "glb", "3mf", "ply"])
@pytest.mark.parametrize("unit", ["mm", "in"])
def test_what_the_model_already_knows_gives_the_same_file_and_report(tmp_path, fmt, unit):
    """
    The held model's own measurements (from its analysis) stand in for measuring a
    fresh copy. The file and every number in the report must be what measuring
    afresh gives.
    """
    measured = trimesh.creation.icosphere(subdivisions=3, radius=12.0)
    assert measured.is_watertight and measured.is_winding_consistent and measured.volume > 0 and measured.area > 0
    fresh = trimesh.creation.icosphere(subdivisions=3, radius=12.0)     # the same, never measured
    assert ME._known(measured) is not None and ME._known(fresh) is None

    a = ME.export_to_format(measured, str(tmp_path / f"a.{fmt}"), fmt, scale_unit=unit)
    b = ME.export_to_format(fresh, str(tmp_path / f"b.{fmt}"), fmt, scale_unit=unit)
    assert _strip(a, fmt) == _strip(b, fmt)
    if fmt != "3mf":                                   # a 3MF carries a random UUID
        assert (tmp_path / f"a.{fmt}").read_bytes() == (tmp_path / f"b.{fmt}").read_bytes()


def test_an_inside_out_model_is_still_turned_and_measured_again(tmp_path):
    ball = trimesh.creation.icosphere(subdivisions=3, radius=12.0)
    inside_out = trimesh.Trimesh(ball.vertices, ball.faces[:, ::-1], process=False)
    assert inside_out.is_winding_consistent and inside_out.volume < 0     # measured: its facts are known
    assert ME._known(inside_out)["volume"] < 0

    report = ME.export_to_format(inside_out, str(tmp_path / "out.stl"), "stl")
    written = trimesh.load(str(tmp_path / "out.stl"), process=False)
    written.merge_vertices()
    assert written.volume > 0, "the file should be the right way out"
    assert report["volume_cm3"] == round(abs(ball.volume) / 1000.0, 3)
    assert report["is_solid"] and not report["warnings"]


def test_an_open_model_is_reported_open(tmp_path):
    ball = trimesh.creation.icosphere(subdivisions=3, radius=12.0)
    ball.update_faces(np.arange(len(ball.faces)) != 0)
    assert not ball.is_watertight
    report = ME.export_to_format(ball, str(tmp_path / "open.stl"), "stl")
    assert not report["is_watertight"] and report["volume_cm3"] == 0
    assert "3 edges are open" in report["warnings"][0]


def test_prepare_for_export_gives_the_same_mesh_as_before(tmp_path):
    """colour_service calls it directly; it must hand back the same prepared copy."""
    ball = trimesh.creation.icosphere(subdivisions=2, radius=5.0)
    _ = ball.is_winding_consistent, ball.volume, ball.area
    prepared = ME.prepare_for_export(ball, "cm", True)
    assert np.allclose(prepared.extents, ball.extents * 10)
    assert np.isclose(prepared.bounds[0][2], 0) and np.allclose(prepared.bounds.mean(axis=0)[:2], 0)
    assert np.array_equal(prepared.faces, ball.faces)


# ================================================================ 10. the remembered folder
def test_noting_a_folder_waits_for_the_history_lock(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    holding, release = threading.Event(), threading.Event()

    def hold():
        with browse._lock:
            holding.set()
            release.wait(10)

    holder = threading.Thread(target=hold)
    holder.start()
    assert holding.wait(10)
    noter = threading.Thread(target=browse.note_folder, args=(str(tmp_path),))
    noter.start()
    noter.join(0.5)
    still_waiting = noter.is_alive()
    release.set()
    holder.join(10)
    noter.join(10)
    assert still_waiting, "note_folder wrote the history while another change to it was under way"
    assert browse._read_state()["folder"] == os.path.abspath(str(tmp_path))
