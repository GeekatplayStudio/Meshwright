"""
Overhang map and auto-orient (2.6.0): the overhang area against shapes whose answer is
known exactly, islands, and the three ways to stand a model.
"""
import math

import numpy as np
import pytest
import trimesh

from engine import orient_print as OP
from engine import overhang as OH


def _bowl(radius=20.0):
    """A hemisphere with its dome down and its flat face up."""
    sphere = trimesh.creation.icosphere(subdivisions=7, radius=radius)
    dome = sphere.slice_plane([0, 0, 0], [0, 0, -1], cap=True)
    dome.apply_translation([0, 0, radius])
    return dome


def test_a_dome_facing_down_overhangs_by_its_spherical_cap():
    r = 20.0
    for degrees in (45.0, 30.0):
        m = OH.measure(_bowl(r), threshold_deg=degrees)
        # A surface flatter than the threshold faces within that many degrees of
        # straight down: the cap round the bottom pole.
        cap = 2 * math.pi * r * r * (1 - math.cos(math.radians(degrees)))
        # Less the bottom ON_PLATE_MM of it, which rests on the plate (a zone of a
        # sphere has area 2 pi r h).
        cap -= 2 * math.pi * r * OH.ON_PLATE_MM
        assert m["area_mm2"] == pytest.approx(cap, rel=0.01)
        assert m["projected_mm2"] == pytest.approx(math.pi * (r * math.sin(math.radians(degrees))) ** 2
                                                   - 2 * math.pi * r * OH.ON_PLATE_MM, rel=0.01)
    # Stood on its flat face it needs none.
    up = OH.measure(_bowl(r), up=(0, 0, -1), threshold_deg=45)
    assert up["faces"] == 0 and up["contact_mm2"] == pytest.approx(math.pi * r * r, rel=0.01)


def test_a_cone_point_down_overhangs_only_when_flatter_than_the_threshold():
    cone = trimesh.creation.cone(radius=10.0, height=5.0, sections=256)   # sides 26.6 deg from level
    point_down = cone.copy()
    point_down.apply_transform(trimesh.transformations.rotation_matrix(math.pi, [1, 0, 0]))
    side = math.pi * 10 * math.hypot(10, 5)
    assert OH.measure(point_down, threshold_deg=45)["area_mm2"] == pytest.approx(side, rel=0.01)
    assert OH.measure(point_down, threshold_deg=20)["faces"] == 0
    # A model in centimetres reports in mm.
    assert OH.measure(point_down, threshold_deg=45, unit_mm=10)["area_mm2"] == pytest.approx(side * 100, rel=0.01)


def test_the_point_of_a_cone_stood_on_it_is_an_island_only_off_the_plate():
    cone = trimesh.creation.cone(radius=10.0, height=20.0, sections=64)
    cone.apply_transform(trimesh.transformations.rotation_matrix(math.pi, [1, 0, 0]))
    m = OH.measure(cone, threshold_deg=45)
    assert m["island_count"] == 0                          # the tip touches the plate
    lifted = trimesh.util.concatenate([cone, trimesh.creation.box((2, 2, 2), trimesh.transformations.
                                                                  translation_matrix([30, 0, -21]))])
    m = OH.measure(lifted, threshold_deg=45)
    assert m["island_count"] == 1 and m["islands"][0][0] == pytest.approx(0, abs=1e-6)


def test_the_box_resting_on_the_plate_needs_nothing_and_a_t_needs_its_arms_held():
    box = trimesh.creation.box((10, 10, 10))
    assert OH.measure(box)["faces"] == 0
    stem = trimesh.creation.box((4, 4, 20), trimesh.transformations.translation_matrix([0, 0, 10]))
    arms = trimesh.creation.box((30, 4, 4), trimesh.transformations.translation_matrix([0, 0, 22]))
    t = trimesh.util.concatenate([stem, arms])
    m = OH.measure(t)
    # The arms' whole underside (the two boxes overlap rather than join), 20 mm up.
    assert m["projected_mm2"] == pytest.approx(30 * 4, rel=1e-6)
    assert m["support_volume_mm3"] == pytest.approx(30 * 4 * 20, rel=1e-6)


def test_the_fewest_supports_beats_every_square_on_turn_and_options_differ():
    stem = trimesh.creation.box((4, 4, 20), trimesh.transformations.translation_matrix([0, 0, 10]))
    arms = trimesh.creation.box((30, 4, 4), trimesh.transformations.translation_matrix([0, 0, 22]))
    t = trimesh.util.concatenate([stem, arms])
    found = OP.best(t, "fdm")
    first = found["options"][0]
    axes = [OH.measure(t, up=a)["support_volume_mm3"] for a in np.vstack([np.eye(3), -np.eye(3)])]
    assert first["reason"] == "fewest_supports" and first["support_volume_mm3"] <= min(axes) + 1e-6
    # Upside down (arms on the plate), the T needs no supports at all.
    assert first["support_volume_mm3"] == pytest.approx(0, abs=1e-6)
    # The T is flat: lying on its side wins on every count, so nothing else is offered.
    assert [o["reason"] for o in found["options"]] == ["fewest_supports"]
    assert first["height_mm"] == pytest.approx(4) and first["contact_mm2"] == pytest.approx(200)
    # On its 4 x 4 mm stem, 24 mm up, it would topple.
    assert found["current"]["held"] is False
    # Each matrix turns its up direction to +Z.
    for o in found["options"]:
        assert np.allclose(np.asarray(o["matrix"]) @ np.asarray(o["up"]), [0, 0, 1], atol=1e-6)
    assert found["current"]["support_volume_mm3"] > 0


def test_resin_offers_the_gentlest_layers():
    found = OP.best(trimesh.creation.box((20, 30, 5)), "resin")
    assert [o["reason"] for o in found["options"]] == ["fewest_supports", "gentlest_layers"]
    assert found["options"][1]["flat_mm2"] < found["options"][0]["flat_mm2"]
    assert found["threshold_deg"] == 30.0
    # On a filament printer, lying flat wins on every count.
    assert [o["reason"] for o in OP.best(trimesh.creation.box((20, 30, 5)), "fdm")["options"]] == ["fewest_supports"]


def _wedge_l():
    """An L lying on its back: a tall post and a long foot, so the ways up differ."""
    post = trimesh.creation.box((6, 6, 40), trimesh.transformations.translation_matrix([0, 0, 20]))
    foot = trimesh.creation.box((30, 6, 6), trimesh.transformations.translation_matrix([12, 0, 3]))
    return trimesh.util.concatenate([post, foot])


def test_each_option_is_apart_and_earns_its_place():
    """No two options alike, balanced shorter than fewest, steadiest steadier than both."""
    for mesh in (_wedge_l(), trimesh.creation.cone(10, 30), trimesh.creation.icosphere(2, 10),
                 trimesh.creation.cylinder(5, 40)):
        found = OP.best(mesh, "fdm")
        opts = found["options"]
        ups = [np.asarray(o["up"]) for o in opts]
        for i in range(len(ups)):
            for j in range(i + 1, len(ups)):
                assert ups[i] @ ups[j] < math.cos(math.radians(OP.ANGLE_APART))
                same = all(abs(opts[i][k] - opts[j][k]) <= 0.02 * max(abs(opts[i][k]), abs(opts[j][k])) + 1
                           for k in ("projected_mm2", "height_mm", "contact_mm2"))
                assert not same, (i, j)
        by = {o["reason"]: o for o in opts}
        if "balanced" in by:
            assert by["balanced"]["height_mm"] < by["fewest_supports"]["height_mm"]
        if "steadiest" in by:
            assert all(by["steadiest"]["contact_mm2"] > o["contact_mm2"] for o in opts if o is not by["steadiest"])


def test_turn_to_handles_up_and_down():
    assert np.allclose(OP.turn_to([0, 0, 1]), np.eye(3))
    assert np.allclose(OP.turn_to([0, 0, -1]) @ [0, 0, -1], [0, 0, 1])
    r = OP.turn_to([1, 2, 3])
    assert np.allclose(r @ OH.unit([1, 2, 3]), [0, 0, 1]) and np.allclose(r @ r.T, np.eye(3))


def test_a_big_model_is_ranked_on_a_sample_and_measured_in_full():
    big = trimesh.creation.icosphere(subdivisions=7, radius=30)        # 327k faces
    import time
    began = time.perf_counter()
    found = OP.best(big, "fdm")
    assert time.perf_counter() - began < 20
    assert all(o["faces"] >= 0 for o in found["options"])


# ---------------------------------------------------------------- the service
def _t_service():
    from engine.service import MeshService

    stem = trimesh.creation.box((4, 4, 20), trimesh.transformations.translation_matrix([0, 0, 10]))
    arms = trimesh.creation.box((30, 4, 4), trimesh.transformations.translation_matrix([0, 0, 22]))
    svc = MeshService(autosave=False)
    svc._commit(trimesh.util.concatenate([stem, arms]), "init", guard=False)
    return svc


def test_the_map_changes_nothing_and_says_it_in_cm2():
    import json

    svc = _t_service()
    before = svc.current.id
    res = svc.overhang_map()
    assert svc.current.id == before and res["overhang"]["support_area_cm2"] == pytest.approx(1.2)
    assert res["overhang"]["technology"] == "fdm" and res["overhang"]["threshold_deg"] == 45
    assert svc.overhang_map(scale_unit="cm")["overhang"]["support_area_cm2"] == pytest.approx(120)
    json.dumps(res)


def test_standing_it_is_one_undo_step_and_the_options_are_not_searched_again():
    import json

    svc = _t_service()
    offered = svc.orient_options()["orient"]
    json.dumps(offered)
    assert offered["current"]["support_area_cm2"] > 0
    first = offered["options"][0]
    res = svc.orient_for_print(1)
    assert res["orient"]["reason"] == "fewest_supports" and svc.current.operation == "rotate"
    assert svc.overhang_map()["overhang"]["support_area_cm2"] == pytest.approx(first["support_area_cm2"], abs=0.01)
    again = svc.orient_options()["orient"]
    assert again["options"][0]["current"]
    assert svc.orient_for_print(1)["unchanged"]
    svc.undo()
    assert svc.overhang_map()["overhang"]["support_area_cm2"] == pytest.approx(1.2)
    from engine.service import ServiceError
    with pytest.raises(ServiceError):
        svc.orient_for_print(7)


# ---------------------------------------------------------------- from the 2.6.0 review
def test_fewest_supports_is_the_least_area_shown_and_beats_every_square_on_turn():
    rng = np.random.default_rng(3)
    blob = trimesh.creation.icosphere(subdivisions=4, radius=20)
    blob.vertices += rng.normal(0, 1.5, blob.vertices.shape) * (blob.vertices[:, 2:3] > 5)
    blob.apply_scale([1.0, 0.6, 1.8])
    found = OP.best(blob, "fdm")
    # Every square-on turn that something holds on the plate (a face, or supports at the bottom).
    f = OH.Faces(blob)
    axes = np.vstack([np.eye(3), -np.eye(3)])
    s = OP.score(f, np.vstack([axes, OP.candidates(f)]), 45)
    floor = min(OP.MIN_CONTACT_MM2, 0.25 * float(s["contact_mm2"].max()))
    held = [i for i in range(6) if s["contact_mm2"][i] >= floor or s["base_mm2"][i] >= floor]
    assert held
    assert found["options"][0]["projected_mm2"] <= min(s["projected_mm2"][i] for i in held) + 1e-6


def test_a_way_on_an_edge_is_not_offered_while_one_stands_on_a_face():
    cube = trimesh.creation.box((20, 20, 20))
    pegs = [trimesh.creation.box((4, 4, 4), trimesh.transformations.translation_matrix(np.array(d) * 12))
            for d in np.vstack([np.eye(3), -np.eye(3)])]
    model = trimesh.util.concatenate([cube] + pegs)
    for tech in ("fdm", "resin"):
        for option in OP.best(model, tech)["options"]:
            # Standing on a face, or held by supports: never balanced on an edge with neither.
            assert option["contact_mm2"] >= 10 or option["projected_mm2"] >= 10, (tech, option["reason"])


def test_the_options_belong_to_the_model_open_now():
    svc = _t_service()
    svc.orient_options()
    svc.clear()
    box = trimesh.creation.box((10, 10, 10))
    svc._commit(box, "init", guard=False)
    assert svc.orient_options()["orient"]["current"]["height_mm"] == pytest.approx(10)


def test_islands_are_quick_on_a_model_still_in_metres():
    import time

    bumpy = trimesh.creation.icosphere(subdivisions=6, radius=0.5)
    rng = np.random.default_rng(1)
    bumpy.vertices += rng.normal(0, 0.002, bumpy.vertices.shape)
    began = time.perf_counter()
    OH.measure(bumpy)
    assert time.perf_counter() - began < 3


def test_a_spike_beside_a_wall_is_still_an_island_however_finely_the_wall_is_made():
    wall = trimesh.creation.box((2, 20, 30), trimesh.transformations.translation_matrix([-2.5, 0, 15]))
    fine = wall.subdivide().subdivide().subdivide()
    spike = trimesh.creation.cone(radius=1.0, height=8.0, sections=16)
    spike.apply_transform(trimesh.transformations.rotation_matrix(math.pi, [1, 0, 0]))
    spike.apply_translation([0, 0, 20])                    # tip at z = 12, 1.5 mm from the wall
    for w in (wall, fine):
        assert OH.measure(trimesh.util.concatenate([w, spike]))["island_count"] == 1


def test_a_slightly_uneven_base_rests_on_the_plate_at_the_layer_height():
    box = trimesh.creation.box((40, 40, 10)).subdivide().subdivide()
    bottom = box.vertices[:, 2] < -4.9
    box.vertices[bottom, 2] += np.random.default_rng(2).uniform(0, 0.15, bottom.sum())
    assert OH.measure(box, on_plate_mm=0.2)["projected_mm2"] < 50


def test_choices_and_angles_are_checked_in_words():
    from engine.service import ServiceError

    svc = _t_service()
    for bad in (True, 2.5, "x", 0, 9):
        with pytest.raises(ServiceError, match="Choose a way from 1"):
            svc.orient_for_print(bad)
    for bad in (89, 3, -5, float("nan"), "lots"):
        with pytest.raises(ServiceError, match="overhang angle"):
            svc.overhang_map(threshold_deg=bad)
    with pytest.raises(ServiceError, match="not in Meshwright's list"):
        svc.overhang_map(printer_id="no such printer")


def test_a_mesh_with_a_corner_that_is_not_a_number_still_answers_in_plain_numbers():
    import json

    box = trimesh.creation.box((10, 10, 10))
    v = np.vstack([box.vertices, [[np.nan, 0, 0]]])
    f = np.vstack([box.faces, [[0, 1, 8]]])
    json.dumps(OP.best(trimesh.Trimesh(v, f, process=False), "fdm")["options"][0]["matrix"], allow_nan=False)
    found = OP.best(trimesh.Trimesh(v, f, process=False), "fdm")
    for o in found["options"]:
        json.dumps({k: o[k] for k in ("projected_mm2", "height_mm", "contact_mm2")}, allow_nan=False)


def test_a_model_in_parts_is_said_and_not_turned_by_the_flow():
    from engine.service import MeshService

    svc = MeshService(autosave=False)
    a = trimesh.creation.box((10, 10, 10))
    b = trimesh.creation.box((10, 10, 30), trimesh.transformations.translation_matrix([40, 0, 10]))
    svc._commit(trimesh.util.concatenate([a, b]), "init", guard=False)
    assert "2 parts" in svc.orient_options()["orient"]["note"]
    flow = svc.make_printable("bambu lab|a1 mini", steps=["orient"])["flow"]
    assert flow["steps"][0]["status"] == "advice" and "2 parts" in flow["steps"][0]["detail"]


# ---------------------------------------------------------------- from the 2.6.0 second review
def test_the_layer_typed_in_print_check_is_the_plate_tolerance():
    """The window sends the layer typed in Print check, so its colours and these numbers agree."""
    from engine.service import MeshService

    box = trimesh.creation.box((40, 40, 10)).subdivide().subdivide()
    bottom = box.vertices[:, 2] < -4.9
    box.vertices[bottom, 2] += np.random.default_rng(2).uniform(0, 0.15, bottom.sum())
    svc = MeshService(autosave=False)
    svc._commit(box, "init", guard=False)
    thin = svc.overhang_map(layer_mm=0.05)["overhang"]["support_area_mm2"]
    thick = svc.overhang_map(layer_mm=0.2)["overhang"]["support_area_mm2"]
    assert thick < 50 < thin
    # Out of range or not a number: the printer's own (0.2 mm with none).
    for bad in (5, -1, "x", True, float("nan")):
        assert svc.overhang_map(layer_mm=bad)["overhang"]["support_area_mm2"] == pytest.approx(thick)


def test_use_this_refuses_when_the_model_changed_since_the_ways_were_found():
    from engine.service import ServiceError

    svc = _t_service()
    found = svc.orient_options()
    svc.rotate(np.array([[1.0, 0, 0], [0, 0, -1], [0, 1, 0]]))       # an AI assistant turned it meanwhile
    with pytest.raises(ServiceError, match="changed since"):
        svc.orient_for_print(1, expect_state_id=found["state_id"])
    again = svc.orient_options()
    assert svc.orient_for_print(1, expect_state_id=again["state_id"])["success"]


def test_the_way_it_stands_now_says_whether_anything_holds_it():
    svc = _t_service()                       # a T on its 4 x 4 mm stem, 24 mm up
    assert svc.orient_options()["orient"]["current"]["held"] is False
    svc.orient_for_print(1)                  # laid flat
    assert svc.orient_options()["orient"]["current"]["held"] is True


def test_islands_are_the_same_with_the_direction_free_parts_kept():
    """find_islands keeps what does not depend on the way up on Faces; the answers are unchanged."""
    cone = trimesh.creation.cone(radius=10.0, height=20.0, sections=64)
    cone.apply_transform(trimesh.transformations.rotation_matrix(math.pi, [1, 0, 0]))
    lifted = trimesh.util.concatenate([cone, trimesh.creation.box((2, 2, 2), trimesh.transformations.
                                                                  translation_matrix([30, 0, -21]))])
    f = OH.Faces(lifted)
    first = OH.measure(lifted, faces=f)["islands"]
    again = OH.measure(lifted, faces=f)["islands"]          # from the kept parts
    fresh = OH.measure(lifted)["islands"]
    assert first == again == fresh and len(first) == 1
    # Another unit is another grid, kept beside the first.
    assert OH.measure(lifted, faces=f, unit_mm=10)["islands"] == OH.measure(lifted, unit_mm=10)["islands"]
