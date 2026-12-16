"""
Phase 1 of model tabs: undo steps that spill to disk, display copies kept for
undo, and a whole model put away (`park`) and brought back (`unpark`).

The rule is the one Phase 0 lived by: none of it may be visible. So the main tests
run the same session twice — once with every old step sent to disk, once held the
way history always was — and require every result, every undo, redo and revert,
to come out byte for byte the same; and a model put away and brought back must be
indistinguishable, down to the type of every number in its paint and the sharing of
its arrays. Then the parts that can go wrong on a real disk: a folder that was not
finished being written, a file that went missing, a drive filling up.
"""
import gc
import json
import os
import time
import zlib
from collections import OrderedDict

import numpy as np
import pytest
import trimesh

import test_memory_diet as MD
from engine import park as P
from engine import service as S
from engine.service import MeshService, ServiceError
from engine.texture.material_manager import MaterialManager

textured = MD.textured
coloured = MD.coloured


def _service(spill: bool = True, lean: bool = True, log=None) -> MeshService:
    """A service that spills every old step, whatever its size (or never does)."""
    svc = MeshService(log=log or (lambda m, level="info": None), autosave=False)
    svc.lean_history = lean
    svc.remember_saves = False
    svc.spill_from_faces = 0 if spill else 10 ** 12
    return svc


# ====================================================================== comparing
def _deep(value):
    """Anything a model holds, as plain data that compares equal only if it is the same,
    types included: a tuple is not a list, a numpy float is not a Python float."""
    if isinstance(value, np.ndarray):
        return ("array", value.dtype.str, value.shape, np.ascontiguousarray(value).tobytes())
    if isinstance(value, np.generic):
        return ("np", value.dtype.str, value.item())
    if isinstance(value, dict):
        return (type(value).__name__, [(_deep(k), _deep(v)) for k, v in value.items()])
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, [_deep(v) for v in value])
    if hasattr(value, "getbands"):
        return ("image", value.mode, value.size, value.tobytes(), getattr(value, "format", None))
    return (type(value).__name__, value)


def _state_print(st) -> dict:
    mesh = st.mesh
    return {
        "id": st.id, "gid": st.gid, "operation": st.operation, "analysis": _deep(st.analysis),
        "vertices": _deep(np.asarray(mesh.vertices)), "faces": _deep(np.asarray(mesh.faces)),
        "metadata": _deep(mesh.metadata), "visual": mesh.visual.kind,
        "uv": _deep(st.uv), "rgb": _deep(st.rgb), "paint": _deep(st.paint), "maps": _deep(st.maps),
        "counts": st.shells.counts, "summary": _deep(st.shells.summary),
    }


def everything(svc) -> dict:
    """Every step of undo and redo, the original, the history and the textures."""
    return {
        "file": svc.file_path, "next": svc._next_id, "history": _deep(svc.history),
        "detail": (svc.preview_detail, svc.preview_max_faces),
        "version": svc.materials.version, "export_dir": svc.materials.last_export_dir,
        "materials": _deep(svc.materials.maps),
        "undo": [_state_print(st) for st in svc._states],
        "redo": [_state_print(st) for st in svc._redo],
        "original": (_deep(np.asarray(svc.original.vertices)), _deep(np.asarray(svc.original.faces)),
                     _deep(svc.original.metadata), _deep(svc._original_uv), _deep(svc._original_rgb),
                     _deep(svc._original_maps)),
    }


def _history_with_redo(svc, path):
    """Geometry edits, paint steps and a decimation, then two undos so there is redo too."""
    svc.load(path)
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    svc.set_size(80.0)
    svc.move_pieces([1], [3.0, 0.0, 0.0])
    svc.reduce_colours(3, min_detail_mm=0)
    svc.brush_colours([np.asarray(svc.mesh.vertices[0]).tolist()], 4.0, 2)
    svc.set_filament_colour(1, "#ff00ff")
    svc.simplify(0.6)
    svc.undo()
    svc.undo()


def _files(svc) -> list:
    return sorted(name for name in os.listdir(svc._park.root) if name.endswith(".npy"))


# ====================================================================== spill: nothing changes
@pytest.mark.parametrize("model", ["textured", "coloured"])
def test_a_history_spilled_to_disk_gives_exactly_what_one_held_in_memory_does(model, request, monkeypatch):
    """Undo, redo, revert, UV, colours, paint, pieces, measurements and the viewport's
    picture, against history held the way it always was."""
    monkeypatch.setattr(S, "deviation", MD._steady_deviation)
    path = request.getfixturevalue(model)
    reference, spilled = _service(spill=False, lean=False), _service(spill=True)
    a, b = MD.session(reference, path), MD.session(spilled, path)
    assert spilled._park is not None and spilled._park.total_bytes > 0, "nothing was ever written"
    assert any(st.spilled for st in spilled._states + spilled._redo)
    assert len(a) == len(b)
    for step, (x, y) in enumerate(zip(a, b)):
        assert x == y, f"step {step // 2} differs when old steps are on disk"


def test_only_the_steps_near_the_current_one_stay_in_memory(textured):
    svc = _service()
    svc.load(textured)
    for size in (50, 60, 70, 80, 90):
        svc.set_size(float(size))
    steps = svc._states
    # The current step, and the two geometry steps before it; the rest are on disk.
    assert [st.spilled for st in steps] == [True, True, True, False, False, False]
    for st in steps[:3]:
        assert all(st.peek(name) is None for name in st.FIELDS)
    svc.undo()
    svc.undo()
    # Undo read back only the step it went to: nothing is fetched before it is needed.
    assert [st.spilled for st in svc._states] == [True, True, True, False]
    assert [st.spilled for st in svc._redo] == [False, False]
    svc.undo()
    # Three steps of redo now: the farthest goes to disk, as on the undo side.
    assert [st.spilled for st in svc._redo] == [True, False, False]
    assert [st.spilled for st in svc._states] == [True, True, False]


def test_paint_steps_stay_in_memory_within_their_budget_and_then_spill(textured):
    svc = _service()
    svc.load(textured)
    svc.reduce_colours(3, min_detail_mm=0)
    point = [np.asarray(svc.mesh.vertices[0]).tolist()]
    for slot in (1, 2, 3, 1):
        svc.brush_colours(point, 4.0, slot)
    assert not any(st.spilled for st in svc._states)          # tiny paint layers: all fit
    svc.UNDO_PAINT_BUDGET = 0
    svc.brush_colours(point, 4.0, 2)
    painted = [st for st in svc._states[:-1]
               if st.gid == svc.current.gid and st.operation in ("reduce_colours", "brush_colours")]
    assert len(painted) == 5 and all("paint" in st._away for st in painted)


def test_a_paint_step_on_disk_writes_only_its_paint_layers(textured):
    """Its geometry and UVs are the current step's, in memory: nothing of them is written."""
    svc = _service()
    svc.UNDO_PAINT_BUDGET = 0
    svc.load(textured)
    svc.reduce_colours(3, min_detail_mm=0)
    point = [np.asarray(svc.mesh.vertices[0]).tolist()]
    svc.brush_colours(point, 4.0, 2)
    before = set(_files(svc)) if svc._park else set()
    svc.brush_colours(point, 4.0, 3)
    new = set(_files(svc)) - before
    painted = [st for st in svc._states if st.spilled and "paint" in st._away]
    assert painted and new, "the paint step was not spilled"
    assert all(name.startswith("p") for name in new), new
    for st in painted:
        assert st.peek("paint") is None
        assert st._away.keys() <= {"paint", "mesh", "uv", "rgb", "maps"}


def test_shared_faces_and_texture_coordinates_are_written_once(textured):
    svc = _service()
    svc.load(textured)
    svc.rotate([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    svc.set_size(50.0)
    svc.move_pieces([1], [1.0, 0.0, 0.0])
    svc.fix_scale(factor=2.0)
    svc.park()
    names = _files(svc)
    assert len([n for n in names if n.startswith("g") and n.endswith(".faces.npy")]) == 1, names
    assert len([n for n in names if n.startswith("u")]) == 1, names
    # ...and coming back, the steps share them again rather than holding a copy each.
    svc.unpark()
    faces = [st.mesh._data.data["faces"] for st in svc._states]
    assert all(f is faces[0] for f in faces)
    assert svc.original._data.data["faces"] is faces[0]
    uvs = [st.uv for st in svc._states]
    assert all(u is uvs[0] for u in uvs)


def test_an_undo_step_whose_file_has_gone_is_refused_and_the_history_stays(textured):
    svc = _service()
    svc.load(textured)
    for size in (50, 60, 70, 80):
        svc.set_size(float(size))
    lost = svc._states[1]
    key = lost._away["mesh"].vertices.key
    assert key is not None
    gc.collect()
    os.remove(svc._park.path(key))
    svc.undo()
    svc.undo()
    ids = [st.id for st in svc._states]
    with pytest.raises(ServiceError, match="could not be read back"):
        svc.undo()
    assert [st.id for st in svc._states] == ids
    assert svc.redo()["success"]


# ====================================================================== display copies
def test_undo_and_redo_use_the_stored_display_copy_instead_of_building_it(textured, monkeypatch):
    from engine import preview
    built = []
    real = preview._display_geometry
    monkeypatch.setattr(preview, "_display_geometry", lambda *a, **k: built.append(1) or real(*a, **k))
    svc, reference = _service(), _service(spill=False, lean=False)
    svc.display_neighbours = 0                     # every copy but the current one goes to disk
    seen = {}
    for s in (svc, reference):
        s.load(textured)
        for size in (50, 60, 70, 80):
            s.set_size(float(size))
    built.clear()
    walk = []
    for _ in range(4):
        walk.append(MD._result(svc.undo(), seen))
    for _ in range(4):
        walk.append(MD._result(svc.redo(), seen))
    assert built == [], "a display copy was built again"
    seen = {}
    expected = [MD._result(reference.undo(), seen) for _ in range(4)]
    expected += [MD._result(reference.redo(), seen) for _ in range(4)]
    assert walk == expected
    assert len(built) == 8                          # the old way builds one every time


def test_undo_into_a_turn_shows_the_copy_the_viewer_turned(textured, monkeypatch):
    """A turn sends no geometry: the viewer turns what it draws. Undoing back into the
    turn shows that same turned copy, rather than decimating the model again."""
    from engine import preview
    svc = _service()
    svc.preview_max_faces = 400                      # so the display copy is a decimated one
    svc.load(textured)
    before = svc._preview_cache["base"]
    assert before["reduce_now"]
    turn = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]], float)
    centre = svc.mesh.bounds.mean(axis=0)
    svc.rotate(turn)
    svc.set_size(60.0)
    built, real = [], preview._display_geometry
    monkeypatch.setattr(preview, "_display_geometry", lambda *a, **k: built.append(1) or real(*a, **k))
    shown = svc.undo()
    assert built == [] and shown["operation"] == "rotate"
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = turn, centre - turn @ centre
    base = svc._preview_cache["base"]
    expected = trimesh.transformations.transform_points(np.asarray(before["vertices"], np.float64), m)
    assert np.allclose(base["vertices"], expected, rtol=0, atol=1e-4)
    assert np.array_equal(base["faces"], before["faces"])
    assert shown["preview"]["face_count"] == len(before["faces"])
    # A full-detail copy is never derived: it is the mesh itself, built again exactly.
    full = _service()
    full.load(textured)
    full.rotate(turn)
    assert (full.current.gid, full._preview_cache["key"]) not in full._displays


def test_a_display_copy_is_never_used_at_another_detail(textured):
    svc = _service()
    svc.load(textured)
    svc.set_size(50.0)
    svc.set_size(60.0)
    shown = svc.undo()["preview"]["detail"]
    svc.set_preview_detail(0.5)
    again = svc.redo()["preview"]["detail"]
    assert again["faces_shown"] < shown["faces_shown"]
    assert again["fraction"] <= 0.55


# ====================================================================== park and unpark
@pytest.mark.parametrize("model", ["textured", "coloured"])
def test_a_model_put_away_comes_back_exactly(model, request, monkeypatch):
    monkeypatch.setattr(S, "deviation", MD._steady_deviation)
    path = request.getfixturevalue(model)
    svc = _service()
    _history_with_redo(svc, path)
    before = everything(svc)
    shown = MD._result(svc._result(svc.current))
    parked = svc.park()
    assert parked["parked"] and os.path.isfile(os.path.join(svc._park.root, P.BUNDLE))
    assert svc.resident_bytes() == 0
    assert all(st.spilled for st in svc._states + svc._redo)
    from engine import resources as R
    footprint = R.model_footprint(svc)                         # read without bringing it back
    assert footprint["bytes"] == 0 and footprint["faces"] == svc.current.analysis["stats"]["face_count"]
    assert svc._parked
    res = svc.unpark()
    assert res.pop("restored_in") >= 0
    assert MD._result(res) == shown
    assert not os.path.exists(os.path.join(svc._park.root, P.BUNDLE)), "an opened model kept its marker"
    # Only the current step was read; the rest come back when they are reached.
    assert not svc.current.spilled
    assert all(st.spilled for st in svc._states[:-1] + svc._redo)
    assert everything(svc) == before


@pytest.mark.parametrize("model", ["textured", "coloured"])
def test_undo_redo_and_revert_after_coming_back_match_a_model_never_put_away(model, request, monkeypatch):
    monkeypatch.setattr(S, "deviation", MD._steady_deviation)
    path = request.getfixturevalue(model)
    twin, svc = _service(spill=False, lean=False), _service()
    seen_a, seen_b = {}, {}
    for s in (twin, svc):
        _history_with_redo(s, path)
    svc.park()
    svc.unpark()
    for s, seen, out in ((twin, seen_a, []), (svc, seen_b, [])):
        while s._redo:
            out.append(MD._result(s.redo(), seen))
            out.append(MD.fingerprint(s))
        while len(s._states) > 1:
            out.append(MD._result(s.undo(), seen))
            out.append(MD.fingerprint(s))
        out.append(MD._result(s.revert(), seen))
        out.append(MD.fingerprint(s))
        s._walk = out
    assert svc._walk == twin._walk


def _binary_stl(path) -> np.ndarray:
    """A binary STL whose per-face attribute words are not all zero, and those words."""
    mesh = trimesh.creation.icosphere(subdivisions=2, radius=10.0)
    record = np.dtype([("normal", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    rows = np.zeros(len(mesh.faces), record)
    rows["normal"] = mesh.face_normals
    rows["v"] = mesh.vertices[mesh.faces]
    rows["attr"] = np.arange(len(mesh.faces), dtype=np.uint16) * 7
    with open(path, "wb") as fh:
        fh.write(b"\0" * 80 + np.uint32(len(rows)).tobytes() + rows.tobytes())
    return rows["attr"].copy()


def test_an_stl_original_goes_to_disk_and_keeps_its_per_face_attribute_words(tmp_path):
    """A binary STL loads with trimesh's 2-byte word per face on Revert's copy. A mesh
    with attributes used to be refused, so every STL's original stayed in memory."""
    path = str(tmp_path / "words.stl")
    words = _binary_stl(path)
    twin, svc = _service(spill=False, lean=False), _service()
    for s in (twin, svc):
        s.load(path)
        for size in (30.0, 40.0, 50.0):
            s.set_size(size)
    assert np.array_equal(twin.original.face_attributes["stl"], words), "the loader no longer keeps the words"
    assert svc._origin.peek("mesh") is None, "Revert's copy of an STL stayed in memory"
    assert np.array_equal(svc.original.face_attributes["stl"], words)
    svc.park()
    assert svc.resident_bytes() == 0
    svc.unpark()
    assert np.array_equal(svc.original.face_attributes["stl"], words)
    a, b = twin.revert(), svc.revert()
    assert MD._result(a, {}) == MD._result(b, {})
    assert np.array_equal(np.asarray(twin.mesh.vertices), np.asarray(svc.mesh.vertices))
    assert np.array_equal(np.asarray(twin.mesh.faces), np.asarray(svc.mesh.faces))
    assert dict(svc.mesh.face_attributes).keys() == dict(twin.mesh.face_attributes).keys()


def test_an_attribute_added_after_a_mesh_was_referenced_is_not_lost(tmp_path):
    store = P.ParkStore(str(tmp_path / "f"), owned=False)
    mesh = trimesh.creation.box()
    first = P.pack(mesh, store, "g1")
    assert not first.attributes
    mesh.face_attributes["mark"] = np.arange(len(mesh.faces), dtype=np.int32)
    second = P.pack(mesh, store, "g1")
    assert second is not first
    store.materialise([second])
    del mesh
    gc.collect()
    back = P.unpack(P.from_json(P.to_json(second)), store)
    assert np.array_equal(back.face_attributes["mark"], np.arange(12, dtype=np.int32))


def test_a_parked_model_comes_back_by_itself_when_it_is_used(textured, tmp_path):
    svc = _service()
    svc.load(textured)
    svc.set_size(50.0)
    svc.park(str(tmp_path / "tab-t1"))
    assert svc._park.root == os.path.abspath(str(tmp_path / "tab-t1"))
    info = svc.colour_info()
    assert info["success"] and not svc._parked
    assert svc.undo()["state_id"] == 1


def test_parking_twice_and_coming_back_twice_is_harmless(textured):
    svc = _service()
    svc.load(textured)
    svc.set_size(50.0)
    first = svc.park()
    assert svc.park()["files"] == first["files"]
    a = svc.unpark()
    b = svc.unpark()
    assert a["state_id"] == b["state_id"] == 2 and b["restored_in"] == 0


def test_a_parked_model_can_be_moved_to_another_folder_whole(textured, tmp_path):
    svc = _service()
    svc.load(textured)
    for size in (50, 60, 70):
        svc.set_size(float(size))
    before = everything(svc)
    first = svc.park()
    old = first["folder"]
    moved = svc.park(str(tmp_path / "tab-t2"))
    assert moved["folder"] == os.path.abspath(str(tmp_path / "tab-t2")) and moved["files"] == first["files"]
    assert not os.path.exists(old), "the temporary folder it left was not removed"
    assert P.read_bundle(moved["folder"])["schema"] == P.SCHEMA
    svc.unpark()
    assert everything(svc) == before
    svc.clear()
    assert os.path.isdir(moved["folder"]) and not os.listdir(moved["folder"])   # a caller's folder stays, emptied


def test_textures_come_back_with_the_same_version_and_need_no_encoding(textured):
    svc = _service()
    svc.load(textured)
    version = svc.materials.version
    payload = svc.get_texture_maps()["maps"]
    svc.park()
    assert svc.materials.albedo is None
    assert os.path.isfile(os.path.join(svc._park.root, P.UI_PAYLOAD))
    svc.unpark()
    assert svc.materials.version == version
    assert svc.materials.remembered_ui_payload() == payload
    assert svc.get_texture_maps()["maps"] == payload


# ====================================================================== the folder
def test_a_folder_without_a_complete_description_is_never_read(textured):
    svc = _service()
    svc.load(textured)
    svc.set_size(50.0)
    svc.park()
    root = svc._park.root
    marker = os.path.join(root, P.BUNDLE)
    with open(marker, "rb") as fh:
        good = fh.read()

    def refused(match):
        with pytest.raises(P.BundleError, match=match):
            P.read_bundle(root)
        with pytest.raises(ServiceError, match="could not be brought back"):
            svc.unpark()
        assert svc._parked                        # still put away, nothing half-restored

    os.remove(marker)
    refused("not put away completely")
    with open(marker + ".tmp", "wb") as fh:       # cut off while being written: never renamed
        fh.write(good[: len(good) // 2])
    refused("not put away completely")
    with open(marker, "wb") as fh:                # cut off after renaming (no flush)
        fh.write(good[: len(good) // 2])
    refused("damaged")
    with open(marker, "w", encoding="utf-8") as fh:
        json.dump(dict(json.loads(good), schema=1), fh)
    refused("different format")
    with open(marker, "wb") as fh:
        fh.write(good)
    victim = os.path.join(root, sorted(n for n in os.listdir(root) if n.endswith(".npy"))[0])
    os.rename(victim, victim + ".away")
    refused("missing")
    os.rename(victim + ".away", victim)
    assert svc.unpark()["state_id"] == 2


def test_a_park_that_fails_part_way_leaves_no_marker_and_the_model_open(textured, monkeypatch):
    svc = _service()
    svc.load(textured)
    svc.set_size(50.0)
    svc.set_size(60.0)
    before = everything(svc)
    real, calls = P.ParkStore.write, []

    def flaky(store, obj, name, sync=False):
        calls.append(name)
        if len(calls) == 3:
            raise OSError(28, "No space left on device")
        return real(store, obj, name, sync=sync)

    monkeypatch.setattr(P.ParkStore, "write", flaky)
    with pytest.raises(ServiceError, match="could not be put away"):
        svc.park()
    assert not os.path.exists(os.path.join(svc._park.root, P.BUNDLE))
    assert not svc._parked
    monkeypatch.setattr(P.ParkStore, "write", real)
    assert everything(svc) == before
    assert svc.undo()["success"]


def test_the_disk_cap_drops_the_oldest_steps_and_says_so(textured):
    def run(cap, log=None):
        svc = _service(log=log)
        svc.park_cap_bytes = cap
        svc.load(textured)
        for size in (40, 50, 60, 70, 80, 90, 100, 110):
            svc.set_size(float(size))
        return svc

    free = run(P.PARK_CAP_BYTES)
    full = free._park.total_bytes
    assert len(free._states) == 9
    lines = []
    capped = run(full // 2, log=lambda m, level="info": lines.append((level, m)))
    assert capped._park.total_bytes <= full // 2
    assert len(capped._states) < 9
    assert capped._states[0].operation == "set_size"           # the load itself has gone
    assert any(level == "warn" and "were dropped" in m and "GB" in m for level, m in lines)
    assert capped._park.keys() == sorted(n[:-4] for n in os.listdir(capped._park.root) if n.endswith(".npy"))
    while len(capped._states) > 1:                              # what is left still undoes
        capped.undo()
    assert capped.revert()["success"]                          # and Revert still has the file


def test_a_drive_running_out_of_space_is_mentioned_once(textured, monkeypatch):
    lines = []
    svc = _service(log=lambda m, level="info": lines.append((level, m)))
    monkeypatch.setattr(P.shutil, "disk_usage", lambda p: type("U", (), {"free": 3 * P.GB})())
    svc.load(textured)
    for size in (50, 60, 70, 80, 90):
        svc.set_size(float(size))
    warned = [m for level, m in lines if level == "warn" and "GB free" in m]
    assert len(warned) == 1 and "3.0 GB" in warned[0]


# ====================================================================== where the files live
def test_without_autosave_the_folder_is_temporary_and_goes_with_the_model(textured):
    svc = _service()
    svc.load(textured)
    for size in (50, 60, 70):
        svc.set_size(float(size))
    root = svc._park.root
    assert os.path.basename(root).startswith(P.TEMP_PREFIX) and os.path.isdir(root)
    with open(os.path.join(root, P.OWNER), encoding="ascii") as fh:
        assert int(fh.read()) == os.getpid()
    svc.clear()
    assert not os.path.exists(root)

    svc = _service()
    svc.load(textured)
    for size in (50, 60, 70):
        svc.set_size(float(size))
    root = svc._park.root
    svc.close()
    assert not os.path.exists(root)

    svc = _service()
    svc.load(textured)
    for size in (50, 60, 70):
        svc.set_size(float(size))
    root = svc._park.root
    del svc
    gc.collect()
    assert not os.path.exists(root), "a model nobody holds any more left its folder"


def test_small_models_never_touch_the_disk(textured):
    svc = MeshService(log=lambda m, level="info": None, autosave=False)
    svc.load(textured)
    for size in (50, 60, 70, 80, 90):
        svc.set_size(float(size))
    assert svc._park is None and not any(st.spilled for st in svc._states)


def test_stale_temporary_folders_are_swept_and_live_ones_left(tmp_path, monkeypatch):
    monkeypatch.setattr(P.tempfile, "gettempdir", lambda: str(tmp_path))
    old = time.time() - 2 * P.STALE_AGE_S

    def folder(name, pid, mtime):
        path = tmp_path / (P.TEMP_PREFIX + name)
        path.mkdir()
        (path / "a.npy").write_bytes(b"x")
        if pid is not None:
            (path / P.OWNER).write_text(str(pid), encoding="ascii")
        os.utime(path, (mtime, mtime))
        return path

    dead = folder("dead", 2_000_000_001, old)
    orphan = folder("orphan", None, old)
    young = folder("young", 2_000_000_001, time.time())
    absurd = folder("absurd", 4_000_000_003, old)       # no such process can exist
    mine = folder("mine", os.getpid(), old)
    alive = folder("alive", os.getppid(), old)
    other = tmp_path / "something-else"
    other.mkdir()
    os.utime(other, (old, old))
    removed = P.sweep_stale()
    assert sorted(removed) == sorted([str(dead), str(orphan), str(absurd)])
    assert young.exists() and mine.exists() and alive.exists() and other.exists()


def test_fit_test_strips_left_by_a_crash_are_swept_too(tmp_path, monkeypatch):
    """Their folders are marked the same way; only the sweep did not know their name."""
    from engine.fit_strip_service import FitStripMixin

    monkeypatch.setattr(P.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(P.tempfile, "mkdtemp", lambda prefix, dir=None: str(_made(tmp_path / f"{prefix}new")))
    old = time.time() - 2 * P.STALE_AGE_S
    left = [_made(tmp_path / f"{prefix}{name}") for prefix in (P.FIT_PREFIX, P.TEMP_PREFIX) for name in ("dead", "live")]
    for path in left:
        (path / P.OWNER).write_text(str(os.getppid() if path.name.endswith("live") else 2_000_000_001), encoding="ascii")
        (path / "strip.stl").write_bytes(b"x")
        os.utime(path, (old, old))
    monkeypatch.setattr(P, "_swept", False)
    mine = FitStripMixin()._fit_folder()                 # the first thing this run makes
    assert [p.exists() for p in left] == [False, True, False, True] and os.path.isdir(mine)


def _made(path):
    path.mkdir()
    return path


def test_with_autosave_the_folder_is_in_the_session_and_recovery_still_works(textured, tmp_path, monkeypatch):
    """The undo files are the tab's own folder, which is also its recovery copy (§5f)."""
    from engine.workspace import Workspace
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    svc = MeshService(log=lambda m, level="info": None, autosave=True)
    svc.spill_from_faces = 0
    svc.remember_saves = False
    svc.load(textured)
    for size in (50, 60, 70, 80):
        svc.set_size(float(size))
    run = svc.store.run.dir
    assert svc._park.root == svc.store.dir and os.path.dirname(svc.store.dir) == run
    steps = [st.id for st in svc._states]
    faces = svc.current.analysis["stats"]["face_count"]
    svc.close(keep_recovery=True)                 # Meshwright closing itself to update
    assert os.path.isfile(os.path.join(svc.store.dir, P.BUNDLE)), "the folder stays, whole"
    ws = Workspace(log=lambda m, level="info": None, autosave=True, background=False)
    try:
        out = ws.restore_previous()
        assert out["reason"] == "update" and out["restored"] == 1
        back = ws.active_service()
        back.unpark()
        assert [st.id for st in back._states] == steps
        assert back.current.analysis["stats"]["face_count"] == faces
    finally:
        ws.close()
    assert not os.path.exists(run)


def test_discarding_a_session_with_no_name_removes_nothing(tmp_path, monkeypatch):
    from engine.session_store import SessionStore, sessions_root
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    keep = os.path.join(sessions_root(), "20260101-000000-1")
    os.makedirs(os.path.join(keep, "park"))
    for name in ("", ".", "..", "/", "\\"):
        SessionStore.discard(name)
    assert os.path.isdir(keep) and os.path.isdir(sessions_root())


# ====================================================================== the format
def test_values_come_back_as_the_same_types(tmp_path):
    store = P.ParkStore(str(tmp_path / "f"), owned=False)
    value = {
        "tuple": (1, 2.5, "x"), "ordered": OrderedDict([("b", 1), ("a", np.float32(0.25))]),
        "numbers": [np.int64(7), np.uint8(3), np.float64(1.0 / 3), np.bool_(True), True, None],
        "keys": {1: "one", "$x": "dollar"}, "bytes": b"\x00\xffmesh",
        "faces": np.arange(12, dtype=np.int64).reshape(4, 3),
        "big": np.array([2 ** 40], dtype=np.int64), "f32": np.linspace(0, 1, 5, dtype=np.float32),
        "nan": float("nan"),
    }
    tree = P.pack(value, store, "v")
    store.materialise([tree])
    doc = json.loads(json.dumps(P.to_json(tree)))
    back = P.unpack(P.from_json(doc), P.ParkStore(store.root, owned=False))
    assert _deep({k: v for k, v in back.items() if k != "nan"}) == _deep({k: v for k, v in value.items() if k != "nan"})
    assert back["nan"] != back["nan"]
    # Faces fit 32 bits on disk and come back 64.
    assert np.load(store.path(tree["faces"].key)).dtype == np.uint32
    assert np.load(store.path(tree["big"].key)).dtype == np.int64


def test_what_the_format_cannot_hold_exactly_is_refused_not_approximated(tmp_path):
    from PIL import Image
    store = P.ParkStore(str(tmp_path / "f"), owned=False)
    for value in (np.array([object()]), {"s": {1, 2}}, Image.new("P", (4, 4)), np.complex128(1j)):
        with pytest.raises(P.Unspillable):
            P.pack(value, store, "v")
    coloured = trimesh.creation.box()
    coloured.visual.face_colors = [255, 0, 0, 255]
    with pytest.raises(P.Unspillable):
        P.pack(coloured, store, "g")


def test_images_come_back_with_their_mode_and_format(tmp_path):
    from PIL import Image
    store = P.ParkStore(str(tmp_path / "f"), owned=False)
    images = {"rgb": Image.new("RGB", (8, 4), (10, 20, 30)), "grey": Image.new("L", (3, 5), 77)}
    images["rgb"].format = "JPEG"
    tree = P.pack(images, store, "m")
    store.materialise([tree])
    back = P.unpack(P.from_json(json.loads(json.dumps(P.to_json(tree)))), P.ParkStore(store.root, owned=False))
    assert _deep(back) == _deep(images)


# ====================================================================== textures
def test_texture_versions_are_unique_across_every_model():
    a, b = MaterialManager(), MaterialManager()
    seen = [a.version, b.version]
    from PIL import Image
    for m in (a, b, a, b):
        m.set_material_maps({"albedo": Image.new("RGB", (4, 4))})
        seen.append(m.version)
    assert len(set(seen)) == len(seen)
    assert seen[2] < seen[4] and seen[3] < seen[5]


def test_the_texture_payload_is_encoded_once_per_version(monkeypatch):
    from PIL import Image
    m = MaterialManager()
    m.set_material_maps({"albedo": Image.new("RGB", (8, 8), (200, 0, 0))})
    first = m.get_ui_payload()
    assert m.get_ui_payload() is first
    m.albedo = Image.new("RGB", (8, 8), (0, 200, 0))          # set without a touch: still noticed
    second = m.get_ui_payload()
    assert second is not first and second["albedo"] != first["albedo"]
    m.set_material_maps({"albedo": Image.new("RGB", (8, 8), (0, 0, 200))})
    assert m.get_ui_payload()["version"] == m.version != second["version"]


# ====================================================================== compaction (Phase 8)
def _compacting(spare=None, **kw) -> MeshService:
    """A service that spills every old step and compresses every file it may, however small,
    only when asked (no background thread)."""
    svc = _service(**kw)
    svc.compact_min_bytes = 0
    svc.compact_in_background = False
    if spare is not None:
        svc.compact_spare_geometry = spare
    return svc


def _compact_at_every_change(svc) -> MeshService:
    """Compress the moment the history changes, inside the operation itself: the most
    a background thread could ever have done by the time the next step reads anything."""
    spill = svc._spill_history

    def spill_and_compact():
        spill()
        svc.compact()
    svc._spill_history = spill_and_compact
    return svc


def _forms(store, key) -> tuple:
    return os.path.isfile(store.path(key)), os.path.isfile(store.zpath(key))


def _header(store, key) -> dict:
    with open(store.zpath(key), "rb") as fh:
        blob = fh.read()
    length = int.from_bytes(blob[4:8], "little")
    return json.loads(blob[8:8 + length])


def _on_disk(root) -> int:
    return sum(os.path.getsize(os.path.join(root, n)) for n in os.listdir(root)
               if n.endswith((".npy", P.PACKED)))


def test_a_compressed_file_comes_back_exactly_as_it_was_written(tmp_path):
    from PIL import Image
    store = P.ParkStore(str(tmp_path / "f"), owned=False)
    rng = np.random.default_rng(7)
    ball = trimesh.creation.icosphere(subdivisions=5, radius=37.3)
    faces = len(ball.faces)
    ramp = np.linspace(0, 255, 96 * 64 * 3).astype(np.uint8).reshape(96, 64, 3)
    values = {
        "vertices": np.asarray(ball.vertices) * 1.37,                        # full-precision doubles
        "faces": np.asarray(ball.faces, dtype=np.int64),                     # u32 on disk, i64 back
        "uv": np.repeat(rng.random((faces, 1, 2), dtype=np.float32), 3, axis=1),   # corners repeat
        "paint": rng.integers(0, 4, (faces, 4)).astype(np.uint8),
        "fortran": np.asfortranarray(np.tile(np.arange(70.0), (30, 1))),
        "flags": np.arange(20000) % 3 == 0,
        "wide": np.arange(-5000, 5000, dtype=np.int64) * 2 ** 40,
        "empty": np.zeros((0, 3), np.float32),
        "single": np.array(3.25),
        "image": Image.fromarray(ramp),
    }
    tree = P.pack(values, store, "v")
    store.materialise([tree])
    for leaf in P.leaves(tree):
        if isinstance(leaf, (P.ArrayRef, P.ImageRef)):
            store.compact(leaf.key)
    for name in ("vertices", "faces", "uv", "paint", "fortran", "flags", "wide", "image"):
        assert _forms(store, tree[name].key) == (False, True), f"{name} was not compressed"
    # The byte shuffle is chosen per array: it is what makes doubles small, and what
    # would make UVs, whose corners repeat, twice the size.
    assert _header(store, tree["vertices"].key)["shuffle"] == 8
    assert _header(store, tree["uv"].key)["shuffle"] == 0
    doc = json.loads(json.dumps(P.to_json(tree)))
    for reader in (P.ParkStore(store.root, owned=False), store):     # another process, and this one
        back = P.unpack(P.from_json(doc), reader)
        assert _deep(back) == _deep(values)
        assert back["faces"].dtype == np.int64 and back["vertices"].flags.writeable


def test_what_will_not_compress_or_is_small_stays_raw_and_is_not_tried_again(tmp_path, textured):
    store = P.ParkStore(str(tmp_path / "f"), owned=False)
    noise = np.random.default_rng(3).integers(0, 256, 2 << 20, dtype=np.uint8)
    tree = P.pack(noise, store, "n")
    store.materialise([tree])
    assert store.compact(tree.key) == 0
    assert _forms(store, tree.key) == (True, False)
    assert not store.compactable(tree.key, 0)
    assert np.array_equal(P.unpack(tree, P.ParkStore(store.root, owned=False)), noise)
    # Files under the size limit are left alone, without so much as trying the model's
    # lock: the tabs' thread reads a held lock as busy and would skip putting it away.
    svc = _service()
    svc.compact_in_background = False
    svc.load(textured)
    for size in (40, 50, 60, 70, 80, 90):
        svc.set_size(float(size))
    assert svc._park.total_bytes > 0 and max(svc._park._sizes.values()) < svc.compact_min_bytes
    import threading
    held, done = threading.Event(), threading.Event()

    def hold():
        with svc.lock:
            held.set()
            done.wait(10)
    worker = threading.Thread(target=hold)
    worker.start()
    held.wait(10)
    try:
        out = svc.compact()
    finally:
        done.set()
        worker.join()
    assert out["stopped"] is None and out["files"] == 0 and not svc._park._packed


@pytest.mark.parametrize("model", ["textured", "coloured"])
def test_undo_redo_and_revert_across_compressed_steps_match_a_run_never_compressed(model, request, monkeypatch):
    """Every result, every undo, redo and revert, against history held in memory the old
    way, while every file but the current step's is compressed the moment it can be."""
    monkeypatch.setattr(S, "deviation", MD._steady_deviation)
    path = request.getfixturevalue(model)
    reference = _service(spill=False, lean=False)
    compressed = _compact_at_every_change(_compacting(spare=0))
    a, b = MD.session(reference, path), MD.session(compressed, path)
    store = compressed._park
    assert store._packed, "nothing was ever compressed"
    assert len(a) == len(b)
    for step, (x, y) in enumerate(zip(a, b)):
        assert x == y, f"step {step // 2} differs when old steps are compressed"


def test_a_long_history_compressed_in_the_background_undoes_like_one_that_was_not(textured):
    twin, svc = _service(), _compact_at_every_change(_compacting())
    walks = []
    for s in (twin, svc):
        s.load(textured)
        for size in (40, 50, 60, 70, 80, 90, 100, 110, 120, 130):
            s.set_size(float(size))
        if s is svc:
            packed_before_the_walk = {k for k in svc._park._packed if k.startswith("g")}
        out, seen = [], {}
        while len(s._states) > 1:
            out += [MD._result(s.undo(), seen), MD.fingerprint(s)]
        while s._redo:
            out += [MD._result(s.redo(), seen), MD.fingerprint(s)]
        s.park()
        s.unpark()
        while len(s._states) > 1:
            out += [MD._result(s.undo(), seen), MD.fingerprint(s)]
        out += [MD._result(s.revert(), seen), MD.fingerprint(s)]
        walks.append(out)
    # Every step but the current one and its three neighbours was compressed before the walk.
    assert packed_before_the_walk == {f"g{i}.vertices" for i in range(1, 8)}
    assert walks[0] == walks[1]


def test_the_compactor_never_touches_the_current_step_or_its_neighbours(textured):
    svc = _compacting()                        # the default spare: three geometry steps each side
    svc.load(textured)
    for size in (40, 50, 60, 70, 80, 90, 100, 110, 120, 130):
        svc.set_size(float(size))
    store = svc._park

    def keys_of(st):
        """Every file a step uses, whether it holds it in memory or refers to it."""
        keys = set()
        for tree in st._away.values():
            keys |= {leaf.key for leaf in P.leaves(tree) if isinstance(leaf, (P.ArrayRef, P.ImageRef)) and leaf.key}
        for name in st.FIELDS:
            value = st.peek(name)
            arrays = [value._data.data["vertices"], value._data.data["faces"]] if name == "mesh" and value is not None \
                else [v for v in (value.values() if isinstance(value, dict) else [value]) if isinstance(v, np.ndarray)]
            keys |= {store.key_of(a) for a in arrays} - {None}
        for (gid, _), entry in svc._displays.items():
            if gid == st.gid and entry.get("tree") is not None:
                keys |= {leaf.key for leaf in P.leaves(entry["tree"]) if isinstance(leaf, P.ArrayRef) and leaf.key}
        return keys

    def check(near, far):
        packed_before = set(store._packed)
        out = svc.compact()
        assert out["stopped"] is None
        touched = set(store._packed) - packed_before
        spared = set().union(*(keys_of(st) for st in near))
        assert spared, "the neighbours use no files: the test proves nothing"
        assert not touched & spared, f"compressed a file the current step or a neighbour uses: {touched & spared}"
        for st in far:
            vertices = st._away["mesh"].vertices.key
            assert _forms(store, vertices) == (False, True), f"step {st.id} was left raw"
        return touched

    # Every step here changes the geometry: the current one and the three before it stay raw.
    first = check(svc._states[-4:], svc._states[:-4])
    assert first
    for _ in range(5):
        svc.undo()
    # Now three on each side; the ones just read back stay as they are (compressed),
    # the compactor only ever compresses, never undoes its work.
    check(svc._states[-4:] + svc._redo[-3:], svc._states[:-4] + svc._redo[:-3])


def test_a_tab_put_away_is_compressed_too_and_comes_back_exactly(textured):
    twin, svc = _service(), _compacting()
    for s in (twin, svc):
        s.load(textured)
        for size in (40, 50, 60, 70, 80, 90, 100, 110, 120, 130):
            s.set_size(float(size))
        s.park()
    store = svc._park
    before = _on_disk(store.root)
    out = svc.compact()
    assert out["stopped"] is None and out["files"] > 0
    assert _on_disk(store.root) < before
    # What bringing it back reads first stays raw: the current step, its display copy, the maps.
    doc = P.read_bundle(store.root)
    maps = set(P._keys_in(doc["materials"]))
    assert maps, "the model has texture maps: the test proves nothing without them"
    current = svc._states[-1]
    first = {leaf.key for tree in current._away.values() for leaf in P.leaves(tree)
             if isinstance(leaf, (P.ArrayRef, P.ImageRef)) and leaf.key}
    for (gid, _), entry in svc._displays.items():
        if gid == current.gid and entry.get("tree") is not None:
            first |= {leaf.key for leaf in P.leaves(entry["tree"]) if isinstance(leaf, P.ArrayRef) and leaf.key}
    for key in maps | first:
        assert _forms(store, key) == (True, False), f"{key} was compressed"
    # Older steps were.
    assert _forms(store, svc._states[0]._away["mesh"].vertices.key) == (False, True)
    walks = []
    for s in (twin, svc):
        seen = {}
        back = s.unpark()
        back.pop("restored_in")                    # a time, different on every run
        out = [MD._result(back, seen), MD.fingerprint(s)]
        while len(s._states) > 1:
            out += [MD._result(s.undo(), seen), MD.fingerprint(s)]
        out += [MD._result(s.revert(), seen), MD.fingerprint(s)]
        walks.append(out)
    assert walks[0] == walks[1]


def test_putting_a_tab_away_hands_it_to_the_background_compactor(textured):
    svc = _service()
    svc.compact_min_bytes = 0
    svc.compact_idle_s = 0.1
    svc.load(textured)
    for size in (40, 50, 60, 70, 80, 90):
        svc.set_size(float(size))
    svc.park()
    store = svc._park
    deadline = time.monotonic() + 20
    while not store._packed and time.monotonic() < deadline:
        time.sleep(0.05)
    assert store._packed, "nothing of the parked tab was compressed"
    assert svc._parked
    svc.unpark()
    assert svc.undo()["success"]


class _Crash(BaseException):
    """The process dying at that line: nothing after it runs, no clean-up either."""


def _fresh_unpark(root, tmp_path) -> MeshService:
    """The folder read by a Meshwright that knows nothing of it (after a crash). A copy:
    bringing a model back removes its marker, and the original is read again after."""
    import shutil
    copy = str(tmp_path / "after-the-crash")
    shutil.copytree(root, copy)
    back = _service()
    back._park = P.ParkStore(copy, owned=False)
    back._parked = True
    back.unpark()
    return back


def test_a_crash_part_way_through_compaction_leaves_a_folder_that_reads_back_exactly(textured, monkeypatch, tmp_path):
    svc = _compacting(spare=0)
    svc.load(textured)
    for size in (40, 50, 60, 70, 80):
        svc.set_size(float(size))
    before = everything(svc)
    svc.park()
    store = svc._park
    root = store.root
    keys = sorted(store.keys(), key=lambda k: -store._sizes[k])[:3]
    real_replace, real_remove = os.replace, os.remove

    def replace(src, dst):
        if dst == store.zpath(keys[0]):
            raise _Crash()                    # after the .tmp is written, before it is renamed
        return real_replace(src, dst)

    def remove(path):
        if path == store.path(keys[1]):
            raise _Crash()                    # after the rename, before the raw file is deleted
        return real_remove(path)

    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(os, "remove", remove)
    for key in keys[:2]:
        with pytest.raises(_Crash):
            store.compact(key)
    monkeypatch.undo()
    # And one cut off while its .tmp was being written.
    with open(store.path(keys[2]), "rb") as fh:
        torn = zlib.compress(fh.read(), 1)
    with open(store.zpath(keys[2]) + ".tmp", "wb") as fh:
        fh.write(b"MWZ1" + torn[: len(torn) // 2])
    assert os.path.isfile(store.zpath(keys[0]) + ".tmp") and not os.path.isfile(store.zpath(keys[0]))
    assert _forms(store, keys[1]) == (True, True)
    assert P.read_bundle(root)["schema"] == P.SCHEMA
    back = _fresh_unpark(root, tmp_path)
    assert everything(back) == before
    svc.unpark()
    assert everything(svc) == before
    svc.clear()
    assert not os.path.exists(root)


def test_a_damaged_compressed_file_is_refused_not_read_as_something_else(textured):
    svc = _compacting(spare=0)
    svc.load(textured)
    for size in (40, 50, 60):
        svc.set_size(float(size))
    svc.compact()
    store = svc._park
    victim = svc._states[0]._away["mesh"].vertices.key
    assert _forms(store, victim) == (False, True)
    gc.collect()
    with open(store.zpath(victim), "r+b") as fh:
        blob = bytearray(fh.read())
        blob[len(blob) * 2 // 3] ^= 0x5A
        fh.seek(0)
        fh.write(blob)
    svc.undo()
    svc.undo()
    ids = [st.id for st in svc._states]
    with pytest.raises(ServiceError, match="could not be read back"):
        svc.undo()
    assert [st.id for st in svc._states] == ids
    with open(store.zpath(victim), "r+b") as fh:
        fh.truncate(len(blob) // 2)
    with pytest.raises(ServiceError, match="could not be read back"):
        svc.undo()


def test_the_disk_cap_counts_compressed_files_at_their_compressed_size(textured):
    sizes = (40, 50, 60, 70, 80, 90, 100, 110)

    def run(svc, cap=P.PARK_CAP_BYTES):
        svc.park_cap_bytes = cap
        svc.load(textured)
        for size in sizes:
            svc.set_size(float(size))
        return svc

    plain = run(_service())
    small = run(_compact_at_every_change(_compacting()))
    full, compressed = plain._park.total_bytes, small._park.total_bytes
    assert compressed < full
    assert compressed == _on_disk(small._park.root), "the count is not what is on the disk"
    cap = (full + compressed) // 2
    kept = run(_compact_at_every_change(_compacting()), cap)
    dropped = run(_service(), cap)
    # More undo fits under the same cap once older steps are compressed.
    assert len(kept._states) == len(sizes) + 1 and kept._park.total_bytes <= cap
    assert len(dropped._states) < len(sizes) + 1


def test_compaction_waits_for_the_model_and_gives_up_when_it_changes(textured):
    import threading
    svc = _compacting(spare=0)
    svc.load(textured)
    for size in (40, 50, 60, 70):
        svc.set_size(float(size))
    held, done = threading.Event(), threading.Event()

    def hold():
        with svc.lock:
            held.set()
            done.wait(10)
    worker = threading.Thread(target=hold)
    worker.start()
    held.wait(10)
    try:
        busy = svc.compact()
    finally:
        done.set()
        worker.join()
    assert busy["stopped"] == "busy" and busy["files"] == 0 and not svc._park._packed
    # An operation starting part way through: the file in hand is given up at once.
    started, finish = threading.Event(), threading.Event()

    def operation():
        with svc.lock:
            started.set()
            finish.wait(10)
    calls = []

    running = threading.Thread(target=operation)

    def begin_once():
        calls.append(1)
        if len(calls) == 2:
            running.start()
            started.wait(10)
        return False
    try:
        out = svc.compact(stop=begin_once)
    finally:
        finish.set()
        if running.is_alive():
            running.join()
    assert out["stopped"] == "busy" and out["files"] == 0 and not svc._park._packed
    # An edit part way through: the file in hand is given up, and nothing is lost.
    calls = []

    def edit_once():
        calls.append(1)
        if len(calls) == 2:
            svc.set_size(90.0)
        return False
    out = svc.compact(stop=edit_once)
    assert out["stopped"] == "changed" and out["remaining"] > 0
    twin = _service()
    twin.load(textured)
    for size in (40, 50, 60, 70, 90):
        twin.set_size(float(size))
    mine, theirs = everything(svc), everything(twin)
    for doc in (mine, theirs):
        doc.pop("version")                              # one counter for the whole process
        doc.pop("history")                              # stamped with the time of day
    assert mine == theirs
    assert [{k: v for k, v in e.items() if k != "time"} for e in svc.history] ==         [{k: v for k, v in e.items() if k != "time"} for e in twin.history]


@pytest.mark.parametrize("event", ["clear", "park", "exit"])
def test_the_background_thread_stops_cleanly_when_the_model_is_closed_parked_or_meshwright_exits(
        textured, monkeypatch, event):
    import threading
    compactor = P._Compactor()
    monkeypatch.setattr(P, "COMPACTOR", compactor)
    inside, go = threading.Event(), threading.Event()
    real_encode = P._encode

    def slow_encode(data, halted):
        inside.set()
        go.wait(10)                                    # compressing: holds no lock at all
        return real_encode(data, halted)

    monkeypatch.setattr(P, "_encode", slow_encode)
    svc = _compacting(spare=0)
    svc.compact_idle_s = 0.0
    results = []
    real_compact = svc.compact
    svc.compact = lambda stop=None: results.append(real_compact(stop)) or results[-1]
    svc.load(textured)
    for size in (40, 50, 60):
        svc.set_size(float(size))
    svc.compact_in_background = True                   # as in use, from here on
    compactor.notify(svc)
    assert inside.wait(10), "the thread never started compressing"
    root = svc._park.root
    started = time.perf_counter()
    if event == "clear":
        svc.clear()
    elif event == "park":
        # Only the pass in hand is watched here: the parked model's own pass, which a
        # park starts (test_putting_a_tab_away_hands_it_to_the_background_compactor),
        # would compress files after it.
        svc.compact_in_background = False
        svc.park()
    else:
        compactor._halt.set()
    waited = time.perf_counter() - started
    go.set()
    deadline = time.monotonic() + 10
    while not results and time.monotonic() < deadline:
        time.sleep(0.01)
    compactor.stop(timeout=10)
    assert not compactor.running
    assert waited < 1.0, "closing the model waited for the compactor"
    assert len(results) == 1 and results[0]["stopped"] == {"clear": "closed", "park": "parked", "exit": "stopped"}[event]
    if event == "clear":
        assert not os.path.exists(root)
        return
    names = os.listdir(root)
    assert not [n for n in names if n.endswith(".tmp")]
    assert not [n for n in names if n.endswith(P.PACKED)], "the file in hand was finished after all"
    if event == "park":
        assert P.read_bundle(root)["schema"] == P.SCHEMA
        assert svc.unpark()["state_id"] == 4
    svc.clear()


def test_the_background_thread_compresses_an_idle_model_and_never_keeps_it_alive(textured, monkeypatch):
    compactor = P._Compactor()
    monkeypatch.setattr(P, "COMPACTOR", compactor)
    svc = _service()
    svc.compact_min_bytes = 0
    svc.compact_spare_geometry = 0
    svc.compact_idle_s = 0.2
    svc.load(textured)
    for size in (40, 50, 60, 70):
        svc.set_size(float(size))
    store = svc._park
    deadline = time.monotonic() + 20
    while not store._packed and time.monotonic() < deadline:
        time.sleep(0.05)
    assert store._packed, "an idle model was never compressed"
    root = store.root
    del svc, store
    # Let go of once the pass in hand (if any) ends; never kept beyond it.
    for _ in range(100):
        gc.collect()
        if not os.path.exists(root):
            break
        time.sleep(0.05)
    assert not os.path.exists(root), "the compactor kept a model nobody holds alive"
    compactor.stop()
    assert not compactor.running


def test_compressed_files_move_with_a_parked_model_and_go_when_it_is_closed(textured, tmp_path):
    svc = _compacting(spare=0)
    svc.load(textured)
    for size in (40, 50, 60, 70):
        svc.set_size(float(size))
    assert svc.compact()["files"] > 0
    before = everything(svc)
    folder = str(tmp_path / "tab-t4")
    svc.park(folder)
    packed = [n for n in os.listdir(folder) if n.endswith(P.PACKED)]
    assert packed and P.read_bundle(folder)["schema"] == P.SCHEMA
    assert svc._park.total_bytes == _on_disk(folder)
    svc.unpark()
    assert everything(svc) == before
    svc.clear()
    assert os.path.isdir(folder) and not os.listdir(folder)


def test_a_file_the_current_step_holds_stays_raw_even_when_only_older_steps_name_it(textured):
    """Faces read back by undo and redo are held by the steps around them, in memory, and
    named on disk only by Revert's copy. They are the current step's: compressing them would make
    the next spill of this step, and the undo after it, read the compressed form."""
    svc = _compacting()
    svc.load(textured)
    svc.set_size(40.0)
    svc.set_size(50.0)
    svc.simplify(0.6)                                  # new faces from here on
    for size in (60, 70, 80, 90):
        svc.set_size(float(size))
    while len(svc._states) > 1:
        svc.undo()
    svc.redo()                                         # steps 1 and 2 now both read back, in memory
    store = svc._park
    faces = store.key_of(svc.current.mesh._data.data["faces"])
    assert faces is not None, "the current step's faces were not read back from a file"
    named_by = [st for st in svc._states + svc._redo + [svc._origin]
                if any(isinstance(leaf, P.ArrayRef) and leaf.key == faces for tree in st._away.values()
                       for leaf in P.leaves(tree))]
    assert named_by == [svc._origin], "the test no longer sets up the case it is about"
    svc.compact()
    assert _forms(store, faces) == (True, False)
