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

    def flaky(store, obj, name):
        calls.append(name)
        if len(calls) == 3:
            raise OSError(28, "No space left on device")
        return real(store, obj, name)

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


def test_with_autosave_the_folder_is_in_the_session_and_recovery_still_works(textured, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    svc = MeshService(log=lambda m, level="info": None, autosave=True)
    svc.spill_from_faces = 0
    svc.remember_saves = False
    svc.load(textured)
    for size in (50, 60, 70, 80):
        svc.set_size(float(size))
    session = svc.store.session_id
    assert svc._park.root == os.path.join(svc.store.dir, "park") and os.path.isdir(svc._park.root)
    svc.close(keep_recovery=True)                 # Meshwright closing itself to update
    assert not os.path.exists(os.path.join(tmp_path, "Meshwright", "sessions", session, "park"))
    found = [s for s in MeshService.recoverable_sessions() if s["session"] == session]
    assert found and found[0]["reason"] == "update"
    back = MeshService(log=lambda m, level="info": None, autosave=False)
    res = back.recover(session)
    assert res["success"] and res["stats"]["face_count"] == svc.current.analysis["stats"]["face_count"]
    assert not os.path.exists(os.path.join(tmp_path, "Meshwright", "sessions", session))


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
