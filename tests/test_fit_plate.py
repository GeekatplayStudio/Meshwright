"""
Fit to plate (2.5.2): the cut plan for a printer, parts as pieces whose boxes touch,
packing them on plates, and the service steps that cut, lay out and save each part as
an object of its own.
"""
import json
import zipfile

import numpy as np
import pytest
import trimesh
from PIL import Image

from engine import fit_plate as FP
from engine.service import MeshService, ServiceError

PLATE = [256, 256, 256]


# ---------------------------------------------------------------- plan
def test_a_model_that_fits_needs_no_cut():
    plan = FP.plan([200, 100, 50], PLATE)
    assert plan["fits"] and plan["parts"] == 1 and plan["cuts"] == 0 and plan["planes"] == []


def test_the_fewest_equal_parts_along_each_axis():
    plan = FP.plan([500, 300, 600], PLATE, margin_mm=6)
    # 250 mm of room on the plate, the full 256 mm of height.
    assert plan["counts"] == [2, 2, 3] and plan["parts"] == 12 and plan["cuts"] == 4
    assert plan["planes"] == [{"axis": "x", "offsets_mm": [250.0]},
                              {"axis": "y", "offsets_mm": [150.0]},
                              {"axis": "z", "offsets_mm": [200.0, 400.0]}]
    assert all(p <= r for p, r in zip(plan["part_mm"], plan["room_mm"]))


def test_a_long_footprint_is_planned_turned_when_that_needs_fewer_parts():
    plan = FP.plan([150, 500, 10], [400, 200, 100], margin_mm=0)
    # As it stands: 1 x 3 parts; turned a quarter on the plate (200 wide, 400 deep): 1 x 2.
    assert plan["turned"] and plan["counts"] == [1, 2, 1] and plan["parts"] == 2
    assert plan["room_mm"] == [200, 400, 100]


def test_exactly_the_room_fits_and_a_hair_more_is_cut():
    assert FP.plan([251, 10, 10], PLATE, margin_mm=5)["parts"] == 1
    assert FP.plan([251.01, 10, 10], PLATE, margin_mm=5)["parts"] == 2


def test_no_printer_or_no_room_is_said_plainly():
    with pytest.raises(FP.FitError, match="Print check"):
        FP.plan([10, 10, 10], [0, 0, 0])
    with pytest.raises(FP.FitError, match="margin"):
        FP.plan([10, 10, 10], [5, 5, 5], margin_mm=10)


# ---------------------------------------------------------------- groups
def test_pieces_whose_boxes_touch_are_one_part():
    lows = [[0, 0, 0], [2, 2, 2], [20, 0, 0], [9.9, 0, 0], [40, 40, 40]]
    highs = [[10, 10, 10], [3, 3, 3], [30, 10, 10], [20, 1, 1], [41, 41, 41]]
    # 1 inside 0; 3 bridges 0 and 2; 4 alone.
    assert FP.groups(lows, highs) == [[0, 1, 2, 3], [4]]


def test_pieces_a_gap_apart_are_parts_of_their_own():
    lows = [[0, 0, 0], [11, 0, 0]]
    highs = [[10, 10, 10], [21, 10, 10]]
    assert FP.groups(lows, highs) == [[0], [1]]


# ---------------------------------------------------------------- pack
def test_parts_go_in_rows_and_on_further_plates_when_full():
    packed = FP.pack([(100, 100)] * 5, (256, 256), spacing_mm=5)
    # Two rows of two 105 mm cells on a 256 mm plate: four on the first, one on the second.
    assert packed["plates"] == 2 and packed["too_big"] == []
    assert [s["plate"] for s in packed["placed"]].count(0) == 4
    for a in range(5):
        for b in range(a + 1, 5):
            pa, pb = packed["placed"][a], packed["placed"][b]
            if pa["plate"] != pb["plate"]:
                continue
            apart = max(abs(pa["x"] - pb["x"]), abs(pa["y"] - pb["y"]))
            assert apart >= 105 - 1e-9          # no overlap, 5 mm between
    for s in packed["placed"]:
        assert 0 <= s["x"] and s["x"] + 100 <= 256 and 0 <= s["y"] and s["y"] + 100 <= 256


def test_a_part_is_turned_when_that_is_the_only_way_it_fits():
    packed = FP.pack([(50, 240)], (256, 100), spacing_mm=4)
    assert packed["placed"][0]["turned"] and packed["plates"] == 1


def test_a_part_too_big_any_way_round_is_reported():
    packed = FP.pack([(300, 300), (10, 10)], (256, 256))
    assert packed["too_big"] == [0] and packed["placed"][0] is None and packed["placed"][1] is not None


# ---------------------------------------------------------------- the service
def _box(size=(500, 300, 100), textured=False):
    mesh = trimesh.creation.box(size).subdivide().subdivide()
    mesh.apply_translation([0, 0, size[2] / 2])
    svc = MeshService(autosave=False)
    uv = None
    if textured:
        from engine.texture import unwrap_corner_uv
        uv, _ = unwrap_corner_uv(mesh)
        svc.materials.set_material_maps({"albedo": Image.new("RGB", (64, 64), (180, 60, 40))})
    svc._commit(mesh, "init", guard=False, uv=uv)
    return svc


def test_the_plan_changes_nothing_and_cut_to_fit_makes_closed_parts_that_fit():
    svc = _box(textured=True)
    volume = svc.current.mesh.volume
    plan = svc.fit_plan(build_mm=PLATE)
    assert plan["parts"] == 4 and plan["size_mm"] == [500, 300, 100] and svc.current.id == plan["state_id"]
    res = svc.cut_to_fit(build_mm=PLATE)
    assert res["success"] and res["fit"]["parts"] == 4
    st = svc.current
    assert len(st.shells) == 4 and all(s.is_watertight for s in st.shells)
    assert st.mesh.volume == pytest.approx(volume, rel=1e-9)
    assert st.uv is not None and len(st.uv) == len(st.mesh.faces)
    for shell in st.shells:
        assert np.allclose(sorted(shell.extents), sorted([250, 150, 100]))
    svc.undo()
    assert svc.current.mesh.volume == pytest.approx(volume) and not svc.current.shells


def test_a_model_that_already_fits_is_left_alone():
    svc = _box((100, 100, 100))
    res = svc.cut_to_fit(build_mm=PLATE)
    assert res["unchanged"] and "already fits" in res["reason"]


def test_without_a_printer_the_steps_say_to_choose_one():
    svc = _box()
    for step in (svc.fit_plan, svc.cut_to_fit, svc.lay_out):
        with pytest.raises(ServiceError, match="Print check"):
            step()


def test_lay_out_puts_every_part_flat_on_a_plate_apart_and_keeps_the_texture():
    svc = _box(textured=True)
    svc.cut_to_fit(build_mm=[256, 256, 256])
    before_uv = svc.current.uv.copy()
    before_volume = svc.current.mesh.volume
    res = svc.lay_out(build_mm=[600, 400, 256])
    assert res["success"] and res["layout"]["parts"] == 4 and res["layout"]["plates"] == 1
    st = svc.current
    boxes = [s.bounds for s in st.shells]
    for b in boxes:
        assert b[0, 2] == pytest.approx(0.0, abs=1e-9)           # on the plate
        assert -300 - 1e-6 <= b[0, 0] and b[1, 0] <= 300 + 1e-6   # within the 600 x 400 plate
        assert -200 - 1e-6 <= b[0, 1] and b[1, 1] <= 200 + 1e-6
    for i in range(4):
        for j in range(i + 1, 4):
            a, b = boxes[i], boxes[j]
            gap = max(b[0, 0] - a[1, 0], a[0, 0] - b[1, 0], b[0, 1] - a[1, 1], a[0, 1] - b[1, 1])
            assert gap >= 5 - 1e-6
    assert st.mesh.volume == pytest.approx(before_volume, rel=1e-9)
    # Moved, not reshaped: the texture coordinates are the same numbers, in some order.
    assert sorted(map(tuple, st.uv.reshape(-1, 2).round(6))) == sorted(map(tuple, before_uv.reshape(-1, 2).round(6)))


def test_a_part_too_big_for_the_plate_is_refused_and_nothing_changes():
    svc = _box()
    state = svc.current.id
    with pytest.raises(ServiceError, match="Cut to fit"):
        svc.lay_out(build_mm=PLATE)
    assert svc.current.id == state


def test_lay_out_turns_a_part_to_fit_and_spreads_over_plates():
    svc = _box((240, 100, 50))
    svc.cut_plane((1, 0, 0), 120.0)
    res = svc.lay_out(build_mm=[130, 250, 100])
    # Each half is 120 x 100: on a 130 x 250 plate two fit one behind the other.
    assert res["layout"]["plates"] == 1
    res = svc.lay_out(build_mm=[130, 120, 100])
    assert res["layout"]["plates"] == 2


def test_each_part_its_own_object_in_a_3mf(tmp_path):
    svc = _box()
    svc.cut_to_fit(build_mm=PLATE)
    out = tmp_path / "parts.3mf"
    res = svc.export_model(str(out), "3mf", parts=True)
    assert res["result"]["parts"] == 4
    text = zipfile.ZipFile(out).read("3D/3dmodel.model").decode()
    assert text.count("<object ") == 4 and "parts part 4" in text
    # It opens again as the same model.
    again = MeshService(autosave=False)
    again.load(str(out))
    assert len(again.current.mesh.faces) == len(svc.current.mesh.faces)
    assert again.current.mesh.volume == pytest.approx(svc.current.mesh.volume, rel=1e-6)
    with pytest.raises(ServiceError, match="3MF only"):
        svc.export_model(str(tmp_path / "parts.stl"), "stl", parts=True)


def test_painted_parts_keep_their_filaments_object_by_object(tmp_path):
    svc = _box()
    svc.cut_plane((1, 0, 0), 250.0)
    faces = len(svc.current.mesh.faces)
    slots = np.where(np.arange(faces) % 3 == 0, 2, 1).astype(np.uint8)
    svc.current.paint = {"slots": slots, "palette": [{"slot": 1, "hex": "#ffffff", "name": "White"},
                                                     {"slot": 2, "hex": "#ff0000", "name": "Red"}]}
    plain = tmp_path / "one.3mf"
    split = tmp_path / "two.3mf"
    svc.export_model(str(plain), "3mf")
    svc.export_model(str(split), "3mf", parts=True)
    one = zipfile.ZipFile(plain).read("3D/3dmodel.model").decode()
    two = zipfile.ZipFile(split).read("3D/3dmodel.model").decode()
    assert one.count("<object ") == 1 and two.count("<object ") == 2
    assert one.count("paint_color=") == two.count("paint_color=") == int((slots == 2).sum())
    assert json.loads(zipfile.ZipFile(split).read("Metadata/meshwright_palette.json"))["filaments"][1]["hex"].lower() == "#ff0000"


def test_the_tools_and_window_calls_exist_and_answer_plain_json():
    pytest.importorskip("mcp")
    from tests.test_mcp_server import _session

    names = {t.name for t in _session(lambda c: c.list_tools()).tools}
    assert {"fit_plan", "cut_to_fit", "lay_out_parts"} <= names
    from app import AppApi
    for name in ("fit_plan", "cut_to_fit", "lay_out"):
        assert callable(getattr(AppApi, name))
    svc = _box()
    json.dumps(svc.fit_plan(build_mm=PLATE))
    json.dumps(svc.cut_to_fit(build_mm=PLATE)["fit"])
    json.dumps(svc.lay_out(build_mm=[600, 400, 256])["layout"])


# ---------------------------------------------------------------- from the 2.5.2 review
def test_a_part_that_fits_the_plate_but_not_its_spacing_still_lays_out():
    # margin 0 lets a part be the plate's full width; pack must not then call it too big.
    packed = FP.pack([(256, 100), (255, 100)], (256, 256), spacing_mm=5)
    assert packed["too_big"] == [] and packed["plates"] == 1
    for spot, width in zip(packed["placed"], (256, 255)):
        assert spot["x"] >= -1e-9 and spot["x"] + width <= 256 + 1e-6
    svc = _box((510, 100, 50))
    svc.cut_to_fit(build_mm=PLATE, margin_mm=0)
    assert svc.lay_out(build_mm=PLATE)["success"]


def test_more_pieces_than_the_list_holds_do_not_join_the_parts():
    from engine.service import MAX_SHELLS

    box = trimesh.creation.box((500, 300, 100)).subdivide()
    box.apply_translation([0, 0, 50])
    rng = np.random.default_rng(1)
    bits = []
    for _ in range(MAX_SHELLS + 60):
        cube = trimesh.creation.box((2, 2, 2))
        cube.apply_translation(rng.uniform([-240, -140, 5], [240, 140, 95]))
        bits.append(cube)
    svc = MeshService(autosave=False)
    svc._commit(trimesh.util.concatenate([box] + bits), "init", guard=False)
    svc.cut_to_fit(build_mm=PLATE)
    rows, lows, highs = svc._parts(svc.current)
    assert len(rows) == 4
    assert sorted(np.concatenate(rows).tolist()) == list(range(len(svc.current.mesh.faces)))
    for size in highs - lows:
        assert size[0] <= 251 and size[1] <= 251
    assert svc.lay_out(build_mm=PLATE)["layout"]["plates"] == 4


def test_spacing_is_at_least_1_mm_so_laid_out_parts_stay_apart():
    svc = _box((500, 100, 50))
    svc.cut_plane((1, 0, 0), 250.0)
    svc.lay_out(build_mm=[600, 300, 100], spacing_mm=0)
    assert len(svc._parts(svc.current)[0]) == 2


def test_the_print_check_judges_each_part_of_a_cut_model():
    svc = _box((600, 300, 50))
    from engine import printability as PA
    from engine import printers as P

    profile = P.profile(build_mm=PLATE)
    whole = PA._fit(svc.current.mesh, profile)
    assert not whole["fits"] and whole["parts"] == 1
    svc.cut_to_fit(build_mm=PLATE)
    svc.lay_out(build_mm=PLATE)
    _, lows, highs = svc._parts(svc.current)
    each = PA._fit(svc.current.mesh, profile, highs - lows)
    assert each["fits"] and each["parts"] == 6 and each["largest_scale"] >= 1.0


def test_a_model_already_cut_into_parts_that_fit_needs_no_more_cuts():
    # Redo brings back a cut model: the plan must not ask to cut it again.
    svc = _box()
    svc.cut_to_fit(build_mm=PLATE)
    plan = svc.fit_plan(build_mm=PLATE)
    assert plan["fits"] and plan["parts_now"] == 4 and plan["planes"] == []
    res = svc.cut_to_fit(build_mm=PLATE)
    assert res["unchanged"] and "Each of its 4 parts" in res["reason"]
    svc.lay_out(build_mm=PLATE)
    assert svc.fit_plan(build_mm=PLATE)["fits"]
    # Parts that do not all fit are still planned as one model.
    svc2 = _box((800, 100, 50))
    svc2.cut_plane((1, 0, 0), 400.0)
    plan = svc2.fit_plan(build_mm=PLATE)
    assert not plan["fits"] and plan["parts_now"] == 2


def test_a_model_made_in_centimetres_is_fitted_in_millimetres():
    # 50 x 30 x 10 units, made in centimetres: 500 x 300 x 100 mm, as Export writes it.
    svc = _box((50, 30, 10))
    assert svc.fit_plan(build_mm=PLATE)["fits"]
    plan = svc.fit_plan(build_mm=PLATE, scale_unit="cm")
    assert not plan["fits"] and plan["parts"] == 4 and plan["size_mm"] == [500, 300, 100]
    res = svc.cut_to_fit(build_mm=PLATE, scale_unit="cm")
    assert res["fit"]["parts"] == 4
    for shell in svc.current.shells:
        assert np.allclose(sorted(shell.extents), sorted([25, 15, 10]))   # 250 x 150 x 100 mm
    # The gap is 5 mm, which is 0.5 of a centimetre unit.
    xs = sorted({round(float(s.bounds[0, 0]), 6) for s in svc.current.shells})
    assert xs[1] - (xs[0] + 25) == pytest.approx(0.5)
    res = svc.lay_out(build_mm=PLATE, scale_unit="cm")
    assert res["layout"]["plates"] == 4
    for shell in svc.current.shells:
        assert shell.bounds[0, 2] == pytest.approx(0.0)


def test_cut_to_fit_reports_the_parts_there_are_not_the_grid():
    # A U 300 mm tall, cut once across: the plan says 2 parts, but the arms above the
    # cut are apart, so there are 3.
    left = trimesh.creation.box((20, 20, 300))
    left.apply_translation([-90, 0, 150])
    right = trimesh.creation.box((20, 20, 300))
    right.apply_translation([90, 0, 150])
    base = trimesh.creation.box((200, 20, 20))
    base.apply_translation([0, 0, 10])
    svc = MeshService(autosave=False)
    svc._commit(trimesh.util.concatenate([left, right, base]), "init", guard=False)
    res = svc.cut_to_fit(build_mm=PLATE)
    assert res["fit"]["planned"] == 2 and res["fit"]["parts"] == 3
    assert svc.lay_out(build_mm=PLATE)["layout"]["parts"] == 3


def test_parts_laid_out_for_a_bigger_printer_are_each_cut_for_a_smaller_one():
    svc = _box()
    svc.cut_to_fit(build_mm=PLATE)
    svc.lay_out(build_mm=PLATE)
    res = svc.cut_to_fit(build_mm=[180, 180, 180])
    # Four parts of 250 x 150 x 100, each in two: no slivers from cutting across the layout.
    assert res["fit"]["parts"] == 8 and res["fit"]["parts_before"] == 4
    assert svc._plates_used(svc.current) == 0, "the bigger printer's plates are not saved as this one's"
    assert all(np.allclose(sorted(s.extents), [100, 125, 150]) for s in svc.current.shells)
    with pytest.raises(ServiceError, match="three numbers"):
        svc.fit_plan(build_mm="256")


# ---------------------------------------------------------------- a model already in parts
def _at(mesh, *centre):
    mesh.apply_translation(centre)
    return mesh


def _in_parts():
    """
    A 500 x 60 x 40 beam, red on its left half and blue on its right, with a ball 3 mm from its
    right end (where the cut beam must grow) and a block behind it, every face of the two a
    colour, filament and texture point of its own.
    """
    beam = _at(trimesh.creation.box((500, 60, 40)).subdivide().subdivide(), 0, 0, 20)
    ball = _at(trimesh.creation.icosphere(2, radius=20), 273, 0, 20)
    block = _at(trimesh.creation.box((70, 50, 30)).subdivide(), -60, 120, 15)
    mesh = trimesh.util.concatenate([beam, ball, block])
    faces, first = len(mesh.faces), len(beam.faces)
    left = mesh.triangles_center[:, 0] < 0
    rng = np.random.default_rng(3)
    uv = rng.random((faces, 3, 2))
    rgb = rng.integers(0, 200, (faces, 3)).astype(np.uint8)
    rgb[:first] = np.where(left[:first, None], [255, 0, 0], [0, 0, 255])
    slots = rng.integers(1, 3, faces).astype(np.uint8)
    slots[:first] = np.where(left[:first], 1, 2)
    svc = MeshService(autosave=False)
    paint = {
        "slots": slots, "swatch": slots - 1, "auto": slots.copy(), "hand": (slots == 2).astype(np.uint8),
        "palette": [{"slot": 1, "hex": "#ff0000", "name": "Red"}, {"slot": 2, "hex": "#0000ff", "name": "Blue"}]}
    svc._commit(mesh, "init", guard=False, uv=uv, rgb=rgb, paint=paint)
    return svc


def _faces_of(st, rows):
    """Each face's corners, exactly, with everything kept per face."""
    corners = np.asarray(st.mesh.vertices)[np.asarray(st.mesh.faces)[rows]]
    return {c.tobytes(): (u.tobytes(), tuple(int(v) for v in colour), int(slot), int(hand))
            for c, u, colour, slot, hand in zip(corners, st.uv[rows], st.rgb[rows], st.paint["slots"][rows],
                                                st.paint["hand"][rows])}


def _all_fit_closed_and_apart(svc, build, apart=5.0):
    rows, lows, highs = svc._parts(svc.current)
    for size in highs - lows:
        assert FP.plan(size, build)["fits"], size
    for i in range(len(rows)):
        piece = trimesh.Trimesh(svc.current.mesh.vertices, np.asarray(svc.current.mesh.faces)[rows[i]], process=False)
        assert piece.is_watertight and piece.is_winding_consistent and piece.volume > 0
        for j in range(i):
            gap = np.maximum(lows[i] - highs[j], lows[j] - highs[i]).max()
            assert gap >= apart - 1e-6, (i, j, gap)
    return rows, lows, highs


def test_only_the_part_too_big_is_cut_and_the_others_keep_every_face_exactly():
    svc = _in_parts()
    before = svc.current
    rows, lows, highs = svc._parts(before)
    volume = before.mesh.volume
    big = int(np.argmax((highs - lows)[:, 0]))
    others = np.concatenate([r for i, r in enumerate(rows) if i != big])
    kept = _faces_of(before, others)
    plan = svc.fit_plan(build_mm=PLATE)
    assert not plan["fits"] and plan["parts_now"] == 3 and plan["parts"] == 4 and plan["cuts"] == 1
    assert [p["part"] for p in plan["to_cut"]] == [big + 1] and plan["to_cut"][0]["counts"] == [2, 1, 1]
    assert svc.current is before, "asking changes nothing"
    res = svc.cut_to_fit(build_mm=PLATE)
    assert res["fit"]["parts"] == 4 and res["fit"]["parts_before"] == 3
    st = svc.current
    after = _faces_of(st, np.arange(len(st.mesh.faces)))
    assert len(kept) == len(others) and all(after.get(key) == value for key, value in kept.items()), \
        "in the same place, with the same texture, colour and filament"
    _, lows, highs = _all_fit_closed_and_apart(svc, PLATE, apart=3.0)
    halves = [size for size in highs - lows if np.allclose(size, [250, 60, 40])]
    assert len(halves) == 2
    assert st.mesh.volume == pytest.approx(volume, rel=1e-9)
    assert len(st.mesh.faces) > len(before.mesh.faces) and res["can_undo"]


def test_a_part_cut_on_its_own_keeps_its_colours_and_its_cut_faces_take_those_beside_them():
    svc = _in_parts()
    svc.cut_to_fit(build_mm=PLATE)
    st = svc.current
    rows, lows, highs = svc._parts(st)
    halves = sorted((i for i in range(len(rows)) if np.allclose(highs[i] - lows[i], [250, 60, 40])),
                    key=lambda i: lows[i][0])
    # Cut where red meets blue: each half is one colour all over, its cut face too.
    for i, colour, slot in zip(halves, ([255, 0, 0], [0, 0, 255]), (1, 2)):
        assert (st.rgb[rows[i]] == colour).all() and (st.paint["slots"][rows[i]] == slot).all()
        assert (st.paint["hand"][rows[i]] == slot - 1).all()
    assert [p["name"] for p in st.paint["palette"]] == ["Red", "Blue"] and len(st.uv) == len(st.mesh.faces)


def test_several_parts_too_big_are_each_cut_in_one_undo_step():
    svc = _box((800, 300, 60), textured=True)
    svc.cut_plane((1, 0, 0), 300.0)                          # 300 x 300 and 500 x 300: both too big
    before, steps = svc.current, len(svc._states)
    vertices, faces, uv = before.mesh.vertices.copy(), before.mesh.faces.copy(), before.uv.copy()
    res = svc.cut_to_fit(build_mm=PLATE)
    assert res["fit"]["parts"] == 8 and len(res["fit"]["to_cut"]) == 2 and len(svc._states) == steps + 1
    assert svc.current.mesh.volume == pytest.approx(800 * 300 * 60, rel=1e-9)
    _all_fit_closed_and_apart(svc, PLATE)
    assert svc.cut_to_fit(build_mm=PLATE)["unchanged"], "all fit now"
    svc.undo()
    assert svc.current is before
    assert np.array_equal(svc.current.mesh.vertices, vertices) and np.array_equal(svc.current.mesh.faces, faces)
    assert np.array_equal(svc.current.uv, uv)
    svc.redo()
    assert svc.lay_out(build_mm=PLATE)["layout"]["parts"] == 8


def test_labels_on_parts_cut_later_go_on_from_the_letters_already_used():
    svc = _box((1200, 60, 60))
    first = svc.cut_plane((1, 0, 0), 500.0, labels={"text": ""})["cut"]["labels"]["labels"]
    assert [made["text"] for made in first] == ["A"]
    volume = svc.current.mesh.volume
    res = svc.cut_to_fit(build_mm=PLATE, labels=True)
    texts = [made["text"] for made in res["fit"]["labels"]]
    assert texts == ["B", "C", "D"] and not res["fit"]["label_notes"]     # 700 mm in three, 500 mm in two
    assert svc.current.letters == {"A", "B", "C", "D"}
    _all_fit_closed_and_apart(svc, PLATE)
    # Less only the letters: three on two faces each, 0.6 mm deep, none bigger than 15 x 15 mm.
    assert 0 < volume - svc.current.mesh.volume < 6 * 0.6 * 15 * 15


@pytest.mark.parametrize("labels", [None, True])
def test_a_part_that_cannot_be_cut_is_named_and_nothing_changes(labels):
    good = _at(trimesh.creation.box((600, 60, 40)).subdivide().subdivide().subdivide(), 0, 0, 20)
    bad = _at(trimesh.creation.box((500, 60, 40)).subdivide().subdivide(), 0, 200, 20)
    middle = (np.abs(bad.triangles_center[:, 0]) < 70) & (bad.triangles_center[:, 2] > 39)
    bad.update_faces(~middle)                                # open on top, where its cut would go
    svc = MeshService(autosave=False)
    svc._commit(trimesh.util.concatenate([good, bad]), "init", guard=False)
    st, vertices, faces = svc.current, svc.current.mesh.vertices.copy(), svc.current.mesh.faces.copy()
    history = len(svc.history)
    with pytest.raises(ServiceError, match=r"^Part 2: .*open where the cut goes.*Nothing was changed\.$"):
        svc.cut_to_fit(build_mm=PLATE, labels=labels)
    assert svc.current is st and len(svc._states) == 1 and len(svc.history) == history and not st.letters
    assert np.array_equal(st.mesh.vertices, vertices) and np.array_equal(st.mesh.faces, faces)


def test_parts_whose_boxes_overlap_stay_parts_of_their_own_when_one_is_cut():
    # An L with a small block in its nook, as a split figure leaves an arm beside the body.
    long = _at(trimesh.creation.box((500, 40, 40)), 0, 0, 20)
    up = _at(trimesh.creation.box((40, 40, 150)), -230, 0, 114.9)
    block = _at(trimesh.creation.box((60, 30, 60)), 60, 0, 90)
    svc = MeshService(autosave=False)
    mesh = trimesh.util.concatenate([long, up, block])
    svc._commit(mesh, "init", guard=False, part_of=np.repeat([0, 0, 1], 12))
    assert svc.fit_plan(build_mm=PLATE)["parts_now"] == 2
    res = svc.cut_to_fit(build_mm=PLATE)
    assert res["fit"]["parts"] == 3
    _, lows, highs = svc._parts(svc.current)
    for i in range(3):
        for j in range(i):
            assert np.maximum(lows[i] - highs[j], lows[j] - highs[i]).max() >= 5 - 1e-6, "set down clear of it"
    assert any(np.allclose(lo, [30, -15, 60]) for lo in lows), "the block has not moved"
    assert svc.lay_out(build_mm=PLATE)["layout"]["parts"] == 3


def test_parts_made_in_centimetres_are_cut_in_millimetres():
    svc = _box((80, 10, 5))
    svc.cut_plane((1, 0, 0), 20.0)                           # 200 mm fits; 600 mm does not
    res = svc.cut_to_fit(build_mm=PLATE, scale_unit="cm")
    assert res["fit"]["parts"] == 4 and [p["size_mm"][0] for p in res["fit"]["to_cut"]] == [600]
    _, lows, highs = svc._parts(svc.current)
    assert np.allclose(sorted((highs - lows)[:, 0]), 20)
    lows = np.sort(lows[:, 0])
    assert np.allclose(np.diff(lows)[-2:], 20.5), "5 mm apart"


def test_a_model_in_one_piece_is_cut_as_before():
    svc = _box()
    plan = svc.fit_plan(build_mm=PLATE)
    res = svc.cut_to_fit(build_mm=PLATE)
    for key in ("counts", "planes", "cuts", "turned"):
        assert res["fit"][key] == plan[key]
    assert "to_cut" not in plan and "to_cut" not in res["fit"] and "parts_before" not in res["fit"]
    # The grid where it stood, each cut opening a 5 mm gap.
    _, lows, _ = svc._parts(svc.current)
    assert sorted(map(tuple, lows.round(6))) == [(-250, -150, 0), (-250, 5, 0), (5, -150, 0), (5, 5, 0)]


def _stacked(count=2):
    """Boxes one on another, each a piece of its own: their boxes touch, so one part to lay out."""
    boxes = [trimesh.creation.box(extents=(20, 20, 10), transform=trimesh.transformations.translation_matrix((0, 0, 10 * k)))
             for k in range(count)]
    svc = MeshService(autosave=False)
    svc._commit(trimesh.util.concatenate(boxes), "init", guard=False)
    return svc


def test_pieces_that_touch_are_still_saved_as_objects_and_it_says_so(tmp_path):
    svc = _stacked(3)
    out = tmp_path / "stack.3mf"
    res = svc.export_model(str(out), "3mf", parts=True)["result"]
    assert res["parts"] == 3
    assert "touch each other" in res["parts_note"] and "answer Yes" in res["parts_note"]
    assert "plates_note" not in res
    text = zipfile.ZipFile(out).read("3D/3dmodel.model").decode()
    assert text.count("<object ") == 3
    again = MeshService(autosave=False)
    again.load(str(out))
    assert len(again.current.mesh.faces) == len(svc.current.mesh.faces)
    # Unticked, nothing changes: one object and no note.
    res = svc.export_model(str(tmp_path / "plain.3mf"), "3mf")["result"]
    assert "parts" not in res and "parts_note" not in res


def test_too_many_touching_pieces_are_one_object_with_the_reason(tmp_path):
    from engine import service as S

    svc = _stacked(S.MAX_PIECE_OBJECTS + 1)
    out = tmp_path / "crumbs.3mf"
    res = svc.export_model(str(out), "3mf", parts=True)["result"]
    assert "parts" not in res
    assert str(S.MAX_PIECE_OBJECTS) in res["parts_note"] and "one object" in res["parts_note"]
    assert zipfile.ZipFile(out).read("3D/3dmodel.model").decode().count("<object ") == 1


def test_one_piece_ticked_says_it_is_one_object(tmp_path):
    svc = _stacked(1)
    res = svc.export_model(str(tmp_path / "one.3mf"), "3mf", parts=True)["result"]
    assert "parts" not in res and "one piece" in res["parts_note"]
