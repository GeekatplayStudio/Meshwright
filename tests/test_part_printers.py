"""
A printer for each part (engine/part_printers.py): one file per printer, each with the
parts given it, as that kind of printer takes them; parts too big for their printer
said, not dropped; an older list of parts refused.
"""
import os

import numpy as np
import pytest
import trimesh

from engine import part_printers as PP
from engine.service import MeshService

RESIN = "anycubic|photon mono m7"     # 223.6 × 126.5 × 230 mm, in the bundled list
FDM = "anycubic|kobra 2"              # 220 × 220 × 250 mm


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    s = MeshService(log=lambda m, level="info": None, autosave=False)
    yield s
    s.close()


def _three_parts(svc, big=False):
    boxes = [trimesh.creation.box(extents=[20, 20, 20]).apply_translation([x, 0, 10]) for x in (0, 60)]
    boxes.append(trimesh.creation.box(extents=[240 if big else 30, 30, 30]).apply_translation([300, 0, 15]))
    mesh = trimesh.util.concatenate(boxes)
    svc.file_path = "robot.stl"
    svc._commit(mesh, "load", guard=False)


def test_the_parts_are_listed_with_their_sizes_and_a_key(svc):
    _three_parts(svc)
    res = svc.parts_overview()
    assert res["success"] and res["count"] == 3 and not res["too_many"]
    assert sorted(tuple(p["size_mm"]) for p in res["parts"]) == [(20, 20, 20), (20, 20, 20), (30, 30, 30)]
    assert all(len(p["corners"]) == 8 for p in res["parts"])
    assert res["key"] == svc.parts_overview()["key"]


def test_one_file_per_printer_each_with_its_parts(svc, tmp_path):
    _three_parts(svc)
    parts = svc.parts_overview()
    big = next(p["index"] for p in parts["parts"] if p["size_mm"][0] == 30)
    printers = [FDM if p["index"] == big else RESIN for p in parts["parts"]]
    res = svc.export_by_printer(str(tmp_path / "robot.3mf"), printers, parts["key"])
    assert res["success"] and len(res["files"]) == 2 and res["replaced"] == []
    assert res["notes"] == ["robot.3mf itself was not written: the files are named after it and the printer, "
                            "in the same folder."]
    by_tech = {f["technology"]: f for f in res["files"]}
    resin, fdm = by_tech["resin"], by_tech["fdm"]
    assert resin["filename"] == "robot - Anycubic Photon Mono M7 (2 parts).stl"
    assert fdm["filename"] == "robot - Anycubic Kobra 2 (1 part).3mf"
    assert sorted(resin["parts"]) == sorted(k + 1 for k in range(3) if k != big)
    stl = trimesh.load(resin["output_path"], force="mesh")
    assert len(stl.split(only_watertight=False)) == 2
    assert stl.volume == pytest.approx(2 * 20 ** 3, rel=1e-6)
    assert os.path.isfile(fdm["output_path"])


def test_a_painted_model_keeps_its_colours_on_filament_and_says_resin_has_none(svc, tmp_path):
    _three_parts(svc)
    faces = len(svc.current.mesh.faces)
    slots = np.where(np.arange(faces) < faces // 2, 1, 2).astype(np.uint8)
    svc.current.paint = {"slots": slots, "palette": [{"slot": 1, "hex": "#ff0000", "name": "Red"},
                                                     {"slot": 2, "hex": "#0000ff", "name": "Blue"}]}
    parts = svc.parts_overview()
    res = svc.export_by_printer(str(tmp_path / "robot.3mf"), [FDM, FDM, RESIN], parts["key"])
    fdm = next(f for f in res["files"] if f["technology"] == "fdm")
    assert fdm["filename"].endswith("(2 parts).3mf")
    import zipfile
    with zipfile.ZipFile(fdm["output_path"]) as z:
        model = b"".join(z.read(n) for n in z.namelist() if n.endswith(".model"))
    assert b"paint_color" in model, "the filament colours go with the filament printer's file"
    assert any("Resin prints one colour" in n for n in res["notes"])


def test_a_part_too_big_for_its_printer_is_saved_and_said(svc, tmp_path):
    _three_parts(svc, big=True)
    parts = svc.parts_overview()
    res = svc.export_by_printer(str(tmp_path / "robot.3mf"), [RESIN] * 3, parts["key"])
    assert len(res["files"]) == 1 and res["files"][0]["fits"] is False
    assert any("bigger than the Anycubic Photon Mono M7's plate" in n and "even turned" in n for n in res["notes"])


def test_a_changed_model_or_a_wrong_list_is_refused(svc, tmp_path):
    _three_parts(svc)
    key = svc.parts_overview()["key"]
    with pytest.raises(PP.PartPrinterError, match="Choose a printer for each of the 3 parts"):
        svc.export_by_printer(str(tmp_path / "a.3mf"), [FDM, FDM], key)
    with pytest.raises(PP.PartPrinterError, match="no printer chosen"):
        svc.export_by_printer(str(tmp_path / "a.3mf"), [FDM, "", FDM], key)
    with pytest.raises(PP.PartPrinterError, match="have changed"):
        svc.export_by_printer(str(tmp_path / "a.3mf"), [FDM] * 3, "not-this-one")


def test_names_and_fit_helpers():
    assert PP.fits([200, 100, 50], [220, 220, 250])
    assert PP.fits([240, 100, 50], [100, 250, 220]), "turned to suit"
    assert not PP.fits([240, 240, 50], [220, 220, 250])
    assert PP.fits([999, 999, 999], [0, 0, 0]), "a plate not known says nothing"
    assert PP.file_stem("C:/x/Robot - Bambu Lab P1S (2 parts).3mf") == "C:/x/Robot"
    assert PP.file_stem("C:/x/c.stl.3mf") == "C:/x/c", "a model's own extension is not kept in the name"
    assert PP.safe('Mars 5 "Ultra"') == "Mars 5  Ultra"


def test_ids_differing_only_in_case_are_one_printer(svc, tmp_path):
    _three_parts(svc)
    key = svc.parts_overview()["key"]
    res = svc.export_by_printer(str(tmp_path / "b.3mf"), [FDM, FDM.upper(), "Anycubic|Kobra 2"], key)
    assert len(res["files"]) == 1 and res["files"][0]["parts"] == [1, 2, 3]


def test_same_name_same_count_and_kind_get_a_number(svc, tmp_path, monkeypatch):
    _three_parts(svc)
    key = svc.parts_overview()["key"]
    from engine import printers as P
    real = P.profile
    other = "anycubic|kobra 3"
    monkeypatch.setattr(PP.P, "profile",
                        lambda printer_id="", **kw: dict(real(printer_id=printer_id, **kw), name="My K2"))
    res = svc.export_by_printer(str(tmp_path / "d.3mf"), [FDM, other, RESIN], key)
    files = sorted(f["filename"] for f in res["files"])
    assert len(set(files)) == 3 and "d - My K2 2 (1 part).3mf" in files
    assert all(os.path.isfile(f["output_path"]) for f in res["files"])


def test_saving_again_says_which_files_it_replaced(svc, tmp_path):
    _three_parts(svc)
    key = svc.parts_overview()["key"]
    svc.export_by_printer(str(tmp_path / "e.3mf"), [FDM] * 3, key)
    res = svc.export_by_printer(str(tmp_path / "e.3mf"), [FDM] * 3, key)
    assert res["replaced"] == ["e - Anycubic Kobra 2 (3 parts).3mf"]
    assert any("Replaced the earlier file" in n for n in res["notes"])


def test_check_writes_nothing_and_refuses_too_many_colours_before_asking(svc, tmp_path):
    _three_parts(svc)
    key = svc.parts_overview()["key"]
    res = svc.export_by_printer("", [FDM, FDM, RESIN], key, check=True)
    assert res["check"] and len(res["files"]) == 2 and not list(tmp_path.iterdir())
    faces = len(svc.current.mesh.faces)
    svc.current.paint = {"slots": (np.arange(faces) % 36 + 1).astype(np.uint8),
                         "palette": [{"slot": k + 1, "hex": f"#{k:02x}0000", "name": str(k)} for k in range(36)]}
    with pytest.raises(PP.PartPrinterError, match="36 colours, more than the 32"):
        svc.export_by_printer("", [FDM, FDM, RESIN], key, check=True)
    assert svc.export_by_printer("", [RESIN] * 3, key, check=True)["success"], "resin takes no colours"


def test_the_key_changes_when_parts_move(svc):
    _three_parts(svc)
    key = svc.parts_overview()["key"]
    mesh = svc.current.mesh.copy()
    mesh.vertices[:, 1] += 5.0
    svc._commit(mesh, "load", guard=False)
    assert svc.parts_overview()["key"] != key
