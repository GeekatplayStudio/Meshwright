"""Open in slicer: finding the slicers on a PC, and handing a model to one.

Nothing here starts a real program or reads the real slicers' folders: every search is
given fake install folders, and every launch is a trial run or a harmless stand-in."""
import os
import shutil
import sys

import pytest
import trimesh

from engine import slicers as S


def _fake(root, folder, exe):
    path = os.path.join(root, folder, exe)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"MZ")
    return path


def test_slicers_are_found_in_their_install_folders(tmp_path):
    root = str(tmp_path)
    bambu = _fake(root, "Bambu Studio", "bambu-studio.exe")
    prusa = _fake(root, os.path.join("Prusa3D", "PrusaSlicer"), "prusa-slicer.exe")
    creality = _fake(root, os.path.join("Creality", "Creality Print 7.3"), "CrealityPrint.exe")
    chitu = _fake(root, "CHITUBOX", "CHITUBOX.exe")
    _fake(root, "CHITUBOX", "Uninstall.exe")
    found = S.find(search=[root], registry=[])
    assert [f["id"] for f in found] == ["bambu", "prusa", "creality", "chitubox"]   # filament first
    by_id = {f["id"]: f for f in found}
    assert by_id["bambu"]["exe"] == bambu and by_id["bambu"]["format"] == "3mf"
    assert by_id["prusa"]["exe"] == prusa and by_id["creality"]["exe"] == creality
    assert by_id["chitubox"]["exe"] == chitu and by_id["chitubox"]["format"] == "stl"
    assert by_id["chitubox"]["kind"] == "resin"


def test_the_registry_finds_a_slicer_wherever_it_was_installed(tmp_path):
    root = str(tmp_path)
    bambu = _fake(root, "Somewhere", "bambu-studio.exe")
    chitu = _fake(root, os.path.join("CBD", "CHITUBOX_Basic"), "CHITUBOX_Basic.exe")
    uninstall = _fake(root, os.path.join("CBD", "CHITUBOX_Basic"), "Uninstall.exe")
    registry = [
        ("Bambu Studio", "", f'"{bambu}",0'),                                   # the icon is the program
        ("CHITUBOX_Basic", os.path.dirname(chitu), uninstall),                  # the icon is the uninstaller
        ("Some Other Studio", "", bambu),                                       # not a slicer
        ("CHITUBOX", os.path.join(root, "gone"), ""),                           # uninstalled long ago
    ]
    found = S.find(search=[], registry=registry)
    assert [(f["id"], f["name"], f["exe"]) for f in found] == [
        ("bambu", "Bambu Studio", bambu), ("chitubox", "CHITUBOX Basic", chitu)]


def test_two_copies_of_one_slicer_are_both_offered_and_one_copy_only_once(tmp_path):
    root = str(tmp_path)
    full = _fake(root, "CHITUBOX", "CHITUBOX.exe")
    basic = _fake(root, os.path.join("CBD", "CHITUBOX_Basic"), "CHITUBOX_Basic.exe")
    registry = [("CHITUBOX", os.path.dirname(full), "")]
    found = S.find(search=[root], registry=registry)
    assert [(f["id"], f["exe"]) for f in found] == [("chitubox", full), ("chitubox-2", basic)]


def test_the_folders_switch_replaces_the_search(tmp_path, monkeypatch):
    root = str(tmp_path)
    _fake(root, "OrcaSlicer", "orca-slicer.exe")
    monkeypatch.setenv("MESHWRIGHT_SLICER_DIRS", root)
    assert [f["id"] for f in S.find()] == ["orca"]
    monkeypatch.setenv("MESHWRIGHT_SLICER_DIRS", str(tmp_path / "empty"))
    assert S.find() == [] and S.get("orca") is None


def test_registry_paths_are_cleaned():
    # A registry value is a Windows path, so the answer is the Windows spelling (backslashes)
    # on any machine; os.path.normpath would give a forward-slash one off Windows.
    import ntpath
    assert S._clean('"C:\\Program Files\\Bambu Studio\\bambu-studio.exe",0') == ntpath.normpath(
        "C:/Program Files/Bambu Studio/bambu-studio.exe")
    assert S._clean("") == ""


def test_a_trial_run_starts_nothing(tmp_path, monkeypatch):
    exe = _fake(str(tmp_path), "Bambu Studio", "bambu-studio.exe")
    model = tmp_path / "m.3mf"
    model.write_bytes(b"x")
    monkeypatch.setenv("MESHWRIGHT_SLICER_DRY_RUN", "1")
    out = S.launch({"name": "Bambu Studio", "exe": exe}, str(model))
    assert out == {"started": False, "dry_run": True, "command": [exe, str(model)]}


def test_a_launch_says_what_to_do_when_the_program_or_file_is_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("MESHWRIGHT_SLICER_DRY_RUN", raising=False)
    with pytest.raises(S.SlicerError, match="install it again"):
        S.launch({"name": "Bambu Studio", "exe": str(tmp_path / "nope.exe")}, str(tmp_path / "m.3mf"))
    exe = _fake(str(tmp_path), "Bambu Studio", "bambu-studio.exe")
    with pytest.raises(S.SlicerError, match="Export file"):
        S.launch({"name": "Bambu Studio", "exe": exe}, str(tmp_path / "missing.3mf"))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows programs")
def test_a_real_launch_starts_the_program_with_the_file(tmp_path, monkeypatch):
    # A harmless stand-in for a slicer: Windows' own `where`, which prints and exits.
    monkeypatch.delenv("MESHWRIGHT_SLICER_DRY_RUN", raising=False)
    exe = str(tmp_path / "bambu-studio.exe")
    shutil.copy(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "where.exe"), exe)
    model = tmp_path / "m.3mf"
    model.write_bytes(b"x")
    out = S.launch({"name": "Bambu Studio", "exe": exe}, str(model))
    assert out["started"] and out["command"] == [exe, str(model)]


def test_the_child_does_not_inherit_meshwrights_python(monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "x")
    monkeypatch.setenv("VIRTUAL_ENV", "y")
    env = S._child_environment()
    assert "PYTHONPATH" not in env and "VIRTUAL_ENV" not in env and "PATH" in {k.upper() for k in env}


def test_old_copies_for_the_slicer_are_cleared(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    folder = S.handoff_folder()
    old, new = os.path.join(folder, "old.3mf"), os.path.join(folder, "new.3mf")
    for path in (old, new):
        open(path, "wb").close()
    stale = os.path.getmtime(old) - (S.KEEP_DAYS + 1) * 86400
    os.utime(old, (stale, stale))
    S.handoff_folder()
    assert not os.path.exists(old) and os.path.exists(new)


# ---------------------------------------------------------------- the service
@pytest.fixture
def fake_slicers(tmp_path, monkeypatch):
    root = tmp_path / "programs"
    _fake(str(root), "Bambu Studio", "bambu-studio.exe")
    _fake(str(root), "CHITUBOX", "CHITUBOX.exe")
    monkeypatch.setenv("MESHWRIGHT_SLICER_DIRS", str(root))
    monkeypatch.setenv("MESHWRIGHT_SLICER_DRY_RUN", "1")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    return root


def test_open_in_slicer_saves_a_painted_3mf_for_a_filament_slicer(tmp_path, fake_slicers):
    from engine import threemf
    from engine.service import MeshService
    from tests.test_filament_changes import _painted_service
    svc = _painted_service(tmp_path)
    svc.reduce_colours(4)
    assert [s["id"] for s in svc.slicers()["slicers"]] == ["bambu", "chitubox"]
    out = svc.open_in_slicer("bambu")
    assert out["success"] and not out["started"] and out["slicer"]["format"] == "3mf"
    assert out["path"].startswith(str(tmp_path / "appdata" / "Meshwright" / "For slicer"))
    back = threemf.read(out["path"])
    assert len(back.faces) == len(svc.current.mesh.faces) and back.face_rgb is not None
    # A copy for the slicer is not one of the person's saves.
    assert svc.history[-1]["operation"] == "open_in_slicer"

    resin = svc.open_in_slicer("chitubox")
    assert resin["path"].endswith(".stl") and os.path.getsize(resin["path"]) > 0
    assert isinstance(MeshService, type)


def test_open_in_a_slicer_that_is_not_there_says_what_to_do(tmp_path, fake_slicers):
    from engine.service import MeshService, ServiceError
    svc = MeshService(autosave=False)
    svc.load_demo()
    with pytest.raises(ServiceError, match="Export file"):
        svc.open_in_slicer("prusa")


def test_open_in_slicer_keeps_the_file_out_of_the_saved_list(tmp_path, fake_slicers, monkeypatch):
    from engine.service import MeshService
    remembered = []
    monkeypatch.setattr("engine.browse.remember_save", lambda *a, **k: remembered.append(a))
    svc = MeshService(autosave=False)
    svc.load_demo()
    assert svc.open_in_slicer("bambu")["success"] and remembered == [] and svc.remember_saves


def test_open_in_slicer_sends_each_part_as_its_own_object_in_one_file(tmp_path, fake_slicers):
    import zipfile

    from tests.test_plate_files import _three_parts
    svc = _three_parts()                       # laid out over two plates

    def objects(path):
        return zipfile.ZipFile(path).read("3D/3dmodel.model").decode().count("<object ")

    plain = svc.open_in_slicer("bambu")
    assert objects(plain["path"]) == 1 and "parts" not in plain["result"]
    split = svc.open_in_slicer("bambu", parts=True)
    # One file, the one the slicer is started with: never plate by plate here.
    assert os.path.isfile(split["path"]) and objects(split["path"]) == 3
    assert split["result"]["parts"] == 3 and "plates" not in split["result"]
    assert "plates_note" in split              # and it still says the plates went in one file
    resin = svc.open_in_slicer("chitubox", parts=True)
    assert resin["path"].endswith(".stl")      # an STL has no objects: sent as ever
