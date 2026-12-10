"""
One 3MF per plate (2.5.7): parts that Lay out on plates spread over several plates are
saved one file per plate when "Each part its own object" is ticked, and each file
opens again as that plate's parts.
"""
import json
import os
import zipfile

import numpy as np
import pytest
import trimesh

from engine import threemf
from engine.service import UNDO_DEPTH, MeshService, PLATES_MOVED_NOTE

PLATE = [256, 256, 256]


def _box(size=(500, 300, 100)):
    mesh = trimesh.creation.box(size).subdivide().subdivide()
    mesh.apply_translation([0, 0, size[2] / 2])
    svc = MeshService(autosave=False)
    svc._commit(mesh, "init", guard=False)
    return svc


def _three_parts():
    """Three 120 x 100 parts laid on 130 x 250 plates: two on the first, one on the second."""
    svc = _box((360, 100, 50))
    svc.cut_plane((1, 0, 0), 120.0)
    svc.cut_plane((1, 0, 0), 240.0)
    res = svc.lay_out(build_mm=[130, 250, 100])
    assert res["layout"]["plates"] == 2
    return svc


def _objects(path):
    return zipfile.ZipFile(path).read("3D/3dmodel.model").decode().count("<object ")


def test_parts_on_two_plates_are_saved_one_file_per_plate(tmp_path):
    svc = _three_parts()
    faces = len(svc.current.mesh.faces)
    volume = svc.current.mesh.volume
    res = svc.export_model(str(tmp_path / "Robot.3mf"), "3mf", parts=True)["result"]
    first, second = tmp_path / "Robot - plate 1 of 2.3mf", tmp_path / "Robot - plate 2 of 2.3mf"
    assert sorted(os.listdir(tmp_path)) == [first.name, second.name]
    assert [p["plate"] for p in res["plates"]] == [1, 2] and [p["parts"] for p in res["plates"]] == [2, 1]
    assert res["parts"] == 3 and res["output_path"] == str(first) and res["face_count"] == faces
    assert _objects(first) == 2 and _objects(second) == 1
    # Each opens again (Meshwright's own 3MF reader) as its plate's parts, nothing lost or doubled.
    again = [MeshService(autosave=False) for _ in range(2)]
    for service, path in zip(again, (first, second)):
        service.load(str(path))
    assert sum(len(s.current.mesh.faces) for s in again) == faces
    assert sum(s.current.mesh.volume for s in again) == pytest.approx(volume, rel=1e-6)
    assert len(svc._parts(again[0].current)[0]) == 2
    # Each plate's parts fit the plate they were laid out on.
    for s in again:
        size = s.current.mesh.extents
        assert size[0] <= 130 + 1e-6 and size[1] <= 250 + 1e-6
    json.dumps(res)


def test_the_files_read_back_object_by_object(tmp_path):
    svc = _three_parts()
    svc.export_model(str(tmp_path / "R.3mf"), "3mf", parts=True)
    listed = threemf.list_objects(str(tmp_path / "R - plate 1 of 2.3mf"))
    assert len(listed) == 2 and all(o["name"].startswith("R - plate 1 of 2 part ") for o in listed)


def test_one_plate_is_one_ordinary_file(tmp_path):
    svc = _box((240, 100, 50))
    svc.cut_plane((1, 0, 0), 120.0)
    assert svc.lay_out(build_mm=[130, 250, 100])["layout"]["plates"] == 1
    res = svc.export_model(str(tmp_path / "one.3mf"), "3mf", parts=True)["result"]
    assert os.listdir(tmp_path) == ["one.3mf"] and "plates" not in res and _objects(tmp_path / "one.3mf") == 2


def test_without_each_part_its_own_object_it_is_one_file(tmp_path):
    svc = _three_parts()
    svc.export_model(str(tmp_path / "all.3mf"), "3mf")
    assert os.listdir(tmp_path) == ["all.3mf"] and _objects(tmp_path / "all.3mf") == 1


def test_painted_parts_keep_their_filaments_plate_by_plate(tmp_path):
    svc = _three_parts()
    faces = len(svc.current.mesh.faces)
    slots = np.where(np.arange(faces) % 3 == 0, 2, 1).astype(np.uint8)
    svc.current.paint = {"slots": slots, "palette": [{"slot": 1, "hex": "#ffffff", "name": "White"},
                                                     {"slot": 2, "hex": "#ff0000", "name": "Red"}]}
    svc.export_model(str(tmp_path / "P.3mf"), "3mf", parts=True)
    painted = 0
    for k in (1, 2):
        archive = zipfile.ZipFile(tmp_path / f"P - plate {k} of 2.3mf")
        painted += archive.read("3D/3dmodel.model").decode().count("paint_color=")
        assert json.loads(archive.read("Metadata/meshwright_palette.json"))["filaments"][1]["hex"].lower() == "#ff0000"
    assert painted == int((slots == 2).sum())


def test_parts_moved_off_their_plates_are_saved_in_one_file_with_a_note(tmp_path):
    svc = _three_parts()
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])         # the plates now run front to back
    res = svc.export_model(str(tmp_path / "M.3mf"), "3mf", parts=True)["result"]
    assert os.listdir(tmp_path) == ["M.3mf"] and res["plates_note"] == PLATES_MOVED_NOTE
    assert _objects(tmp_path / "M.3mf") == 3


def test_undo_of_the_layout_forgets_its_plates(tmp_path):
    svc = _three_parts()
    svc.undo()
    res = svc.export_model(str(tmp_path / "U.3mf"), "3mf", parts=True)["result"]
    assert os.listdir(tmp_path) == ["U.3mf"] and "plates_note" not in res
    svc.redo()
    svc.export_model(str(tmp_path / "U.3mf"), "3mf", parts=True)
    assert "U - plate 2 of 2.3mf" in os.listdir(tmp_path)


def test_the_layout_is_remembered_past_the_undo_depth_and_from_the_recovery_history():
    svc = _three_parts()
    for _ in range(UNDO_DEPTH + 3):
        svc._commit(svc.current.mesh.copy(), "noop", guard=False)
    assert all(state.operation != "lay_out" for state in svc._states)
    assert svc._plates_used(svc.current) == 2
    # A session brought back from its recovery copy: the history, not the steps' layout.
    svc2 = _three_parts()
    for state in svc2._states:
        state.plates = None
    assert svc2._plates_used(svc2.current) == 2


def test_a_layout_in_centimetres_is_read_in_centimetres(tmp_path):
    svc = _box((36, 10, 5))                                # a model in cm
    svc.cut_plane((1, 0, 0), 12.0)
    svc.cut_plane((1, 0, 0), 24.0)
    assert svc.lay_out(build_mm=[130, 250, 100], scale_unit="cm")["layout"]["plates"] == 2
    svc.export_model(str(tmp_path / "C.3mf"), "3mf", scale_unit="cm", parts=True)
    assert sorted(os.listdir(tmp_path)) == ["C - plate 1 of 2.3mf", "C - plate 2 of 2.3mf"]


def test_opening_a_file_forgets_the_layout(tmp_path):
    svc = _three_parts()
    out = tmp_path / "whole.stl"
    svc.export_model(str(out), "stl")
    svc.load(str(out))
    assert svc.current.plates is None and svc._plate_layout(svc.current) is None


# ---------------------------------------------------------------- from the 2.5.7 review
def _five_parts():
    """Five 120 x 100 parts on 130 x 250 plates: two, two and one."""
    svc = _box((600, 100, 50))
    for x in (120.0, 240.0, 360.0, 480.0):
        svc.cut_plane((1, 0, 0), x)
    assert svc.lay_out(build_mm=[130, 250, 100])["layout"]["plates"] == 3
    return svc


def test_a_plate_left_empty_is_skipped_in_the_numbering(tmp_path):
    svc = _five_parts()
    rows, lows, highs = svc._parts(svc.current)
    middle = [i for i, p in enumerate(svc._plates_of(svc.current, lows, highs)) if p == 1]
    pieces = [k for k, start in enumerate(svc.current.shells.starts[:-1])
              if any(start in set(np.asarray(rows[i]).tolist()) for i in middle)]
    svc.remove_shells(pieces)
    assert len(svc._parts(svc.current)[0]) == 3
    res = svc.export_model(str(tmp_path / "G.3mf"), "3mf", parts=True)["result"]
    assert sorted(os.listdir(tmp_path)) == ["G - plate 1 of 2.3mf", "G - plate 2 of 2.3mf"]
    assert [p["parts"] for p in res["plates"]] == [2, 1] and "plate" not in res
    assert res["output_paths"] == [str(tmp_path / f"G - plate {k} of 2.3mf") for k in (1, 2)]


def test_saving_in_another_unit_than_the_layout_says_so_and_makes_one_file(tmp_path):
    svc = _three_parts()                                 # laid out in mm
    res = svc.export_model(str(tmp_path / "U.3mf"), "3mf", scale_unit="cm", parts=True)["result"]
    assert os.listdir(tmp_path) == ["U.3mf"]
    assert "Model made in set to millimetres" in res["plates_note"] and "centimetres" in res["plates_note"]


def test_the_layout_survives_putting_the_tab_away_past_the_undo_depth():
    svc = MeshService(log=lambda m, level="info": None, autosave=False)
    svc.remember_saves = False
    mesh = trimesh.creation.box((360, 100, 50)).subdivide()
    mesh.apply_translation([0, 0, 25])
    svc._commit(mesh, "init", guard=False)
    svc.cut_plane((1, 0, 0), 120.0)
    svc.cut_plane((1, 0, 0), 240.0)
    svc.lay_out(build_mm=[130, 250, 100])
    svc.park()
    svc.unpark()
    assert svc.current.plates is not None
    for _ in range(UNDO_DEPTH + 3):
        svc._commit(svc.current.mesh.copy(), "noop", guard=False)
    assert svc._plates_used(svc.current) == 2


def test_a_plate_file_chosen_as_the_name_names_the_set_again_and_an_old_file_is_mentioned(tmp_path):
    svc = _three_parts()
    (tmp_path / "Robot.3mf").write_bytes(b"older")
    res = svc.export_model(str(tmp_path / "Robot.3mf"), "3mf", parts=True)["result"]
    assert (tmp_path / "Robot.3mf").read_bytes() == b"older"
    assert "Robot.3mf itself was not written" in res["plates_note"]
    svc.export_model(str(tmp_path / "Robot - plate 1 of 2.3mf"), "3mf", parts=True)
    assert sorted(os.listdir(tmp_path)) == ["Robot - plate 1 of 2.3mf", "Robot - plate 2 of 2.3mf", "Robot.3mf"]
