"""The plinth and name plate (engine/plinth.py, engine/plinth_service.py)."""
import math

import numpy as np
import pytest
import trimesh

pytest.importorskip("manifold3d")
pytest.importorskip("fontTools")

from engine import plinth as PL  # noqa: E402


def _box(x=20.0, y=10.0, z=30.0):
    b = trimesh.creation.box((x, y, z))
    b.apply_translation([0, 0, z / 2])
    return b


def _solid(out):
    m = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
    m.merge_vertices()
    return m


@pytest.mark.parametrize("shape", PL.SHAPES)
@pytest.mark.parametrize("text,style", [("", "raised"), ("Hero", "raised"), ("Ab 8", "engraved")])
def test_every_shape_with_and_without_a_name_is_one_closed_solid(shape, text, style):
    out = PL.build(_box().vertices, _box().faces, shape=shape, text=text, style=style)
    m = _solid(out)
    assert m.is_watertight and m.is_winding_consistent and m.volume > 0
    assert out["info"]["contact_mm2"] == pytest.approx(200.0)
    # The model, less the 0.5 mm it sank, and a plinth of at least its own footprint.
    assert m.volume > 20 * 10 * 29.5 + 5 * 200


def test_a_hollow_foot_and_two_feet_stand_on_one_plinth():
    tube = trimesh.creation.annulus(5, 10, 20)
    tube.apply_translation([0, 0, 10])
    out = PL.build(tube.vertices, tube.faces, text="O")
    assert _solid(out).is_watertight and out["info"]["outlines"] == 2
    # The middle of the tube is plinth again: the contact is the ring alone.
    assert out["info"]["contact_mm2"] == pytest.approx(math.pi * (100 - 25), rel=0.02)
    feet = trimesh.util.concatenate([_box(5, 5, 20).apply_translation([-8, 0, 0]),
                                     _box(5, 5, 20).apply_translation([8, 0, 0])])
    out = PL.build(feet.vertices, feet.faces)
    m = _solid(out)
    assert m.is_watertight and m.body_count == 1 and out["info"]["outlines"] == 2


def test_sizes_follow_the_shape_and_the_margin():
    b = _box()
    half_diagonal = math.hypot(10, 5)
    out = PL.build(b.vertices, b.faces, shape="round", margin_mm=4)
    assert out["info"]["width_mm"] == pytest.approx(2 * (half_diagonal + 4), rel=1e-3)
    out = PL.build(b.vertices, b.faces, shape="rectangle", margin_mm=4, height_mm=7)
    assert (out["info"]["width_mm"], out["info"]["depth_mm"]) == pytest.approx((28, 18), abs=1e-6)
    m = _solid(out)
    # The plinth's bottom is height below the cut, which is 0.5 mm above the old bottom.
    assert m.bounds[0][2] == pytest.approx(0.5 - 7)
    assert m.bounds[1][2] == pytest.approx(30)


def test_the_name_goes_in_front_and_widens_the_plinth_to_fit():
    b = _box(10, 10, 20)
    plain = PL.build(b.vertices, b.faces, shape="rectangle")
    named = PL.build(b.vertices, b.faces, shape="rectangle", text="LONGER NAME", text_mm=6)
    assert named["info"]["width_mm"] > plain["info"]["width_mm"]
    assert named["info"]["depth_mm"] == pytest.approx(plain["info"]["depth_mm"] + PL.TEXT_GAP_MM + 6, rel=0.05)
    letters = named["vertices"][np.unique(named["faces"][named["rows"]["letters"]])]
    assert letters[:, 1].max() < -5                                  # in front of the model (towards -Y)
    assert letters[:, 2].max() == pytest.approx(0.5 + 0.6)           # raised 0.6 mm from the top
    engraved = PL.build(b.vertices, b.faces, text="Hi", style="engraved", relief_mm=0.6)
    floor = engraved["vertices"][np.unique(engraved["faces"][engraved["rows"]["letters"]])]
    assert floor[:, 2].min() == pytest.approx(0.5 - 0.6)


def test_the_models_faces_keep_their_texture_and_values():
    b = _box().subdivide()
    F = len(b.faces)
    uv = np.random.default_rng(1).random((F, 3, 2)).astype(np.float32)
    slots = (np.arange(F) % 3 + 1).astype(np.uint8)
    out = PL.build(b.vertices, b.faces, corner_uv=uv, face_values={"paint": slots[:, None]})
    rows = out["rows"]
    assert len(out["corner_uv"]) == len(out["faces"]) == len(out["face_values"]["paint"])
    # Every face wholly above the cut is the same face, same texture, same filament.
    above = np.flatnonzero(b.vertices[b.faces][:, :, 2].min(axis=1) > 0.5 + 1e-6)
    got = {tuple(np.round(out["vertices"][f].ravel(), 9)): (out["corner_uv"][i].tobytes(),
                                                            int(out["face_values"]["paint"][i, 0]))
           for i, f in zip(rows["model"], out["faces"][rows["model"]])}
    for i in above:
        key = tuple(np.round(b.vertices[b.faces[i]].ravel(), 9))
        assert got[key] == (uv[i].tobytes(), int(slots[i]))
    # The plinth takes one value, the commonest along the foot, like a cut face.
    assert len(np.unique(out["face_values"]["paint"][rows["plinth"]])) == 1


def test_it_is_made_in_the_models_own_units():
    b = _box(2, 1, 3)                                                # made in centimetres
    out = PL.build(b.vertices, b.faces, unit_mm=10, margin_mm=5, height_mm=5)
    m = _solid(out)
    assert m.is_watertight
    assert m.bounds[0][2] == pytest.approx(0.05 - 0.5)               # 0.5 mm sink, 5 mm tall, in cm
    assert out["info"]["height_mm"] == pytest.approx(5) and out["info"]["contact_mm2"] == pytest.approx(200)


def test_an_open_model_or_a_flat_one_is_refused_in_words():
    open_box = _box()
    open_box.update_faces(np.arange(len(open_box.faces)) != 0)       # one side face gone
    holed = trimesh.Trimesh(open_box.vertices, open_box.faces[np.abs(open_box.face_normals[:, 0]) < 0.5])
    with pytest.raises(PL.PlinthError, match="Repair first.*plinth again"):  # noqa: the open model
        PL.build(holed.vertices, holed.faces)
    flat = _box(10, 10, 0.3)
    with pytest.raises(PL.PlinthError, match="flatter"):
        PL.build(flat.vertices, flat.faces)
    with pytest.raises(PL.PlinthError):
        PL.build(_box().vertices, _box().faces, shape="hexagon")


def test_a_big_model_is_quick():
    import time

    s = trimesh.creation.icosphere(6, 40)
    began = time.perf_counter()
    out = PL.build(s.vertices, s.faces, text="Big", shape="outline")
    assert time.perf_counter() - began < 2.0
    assert _solid(out).is_watertight


# ---------------------------------------------------------------- the service
def _service(mesh=None, paint=False):
    from engine.service import MeshService

    svc = MeshService(autosave=False)
    mesh = mesh or _box()
    p = None
    if paint:
        F = len(mesh.faces)
        p = {"slots": np.ones(F, dtype=np.uint8), "swatch": np.ones(F, dtype=np.uint8),
             "auto": np.ones(F, dtype=np.uint8), "hand": np.zeros(F, dtype=np.uint8),
             "palette": [{"slot": 1, "hex": "#FF0000"}, {"slot": 2, "hex": "#FFFFFF"}, {"slot": 3, "hex": "#000000"}]}
    svc._commit(mesh, "init", guard=False, rgb=None, paint=p)
    return svc


def test_one_undo_step_and_trying_again_replaces_it():
    svc = _service()
    res = svc.add_plinth(text="Hero")
    assert res["success"] and svc.current.operation == "add_plinth" and svc.current.mesh.is_watertight
    steps = len(svc._states)
    again = svc.add_plinth(shape="rectangle", height_mm=8, replace=True)
    assert len(svc._states) == steps and again["plinth"]["height_mm"] == 8
    svc.undo()
    assert svc.current.operation == "init"


def test_the_plinth_and_the_name_get_filaments_of_their_own():
    svc = _service(paint=True)
    res = svc.add_plinth(text="Hi", plinth_slot=2, text_slot=3)
    paint = svc.current.paint
    F = len(svc.current.mesh.faces)
    assert len(paint["slots"]) == F
    counts = np.bincount(paint["slots"], minlength=4)
    assert counts[1] > 0 and counts[2] > 0 and counts[3] > 0
    assert paint["hand"][paint["slots"] > 1].all()                   # chosen by a person, kept by a re-reduce
    assert res["plinth"]["plinth_slot"] == 2
    # The name follows the plinth when it has no filament of its own.
    svc2 = _service(paint=True)
    svc2.add_plinth(text="Hi", plinth_slot=2)
    assert set(np.unique(svc2.current.paint["slots"])) == {1, 2}


def test_choices_are_checked_in_words():
    from engine.service import ServiceError

    svc = _service()
    with pytest.raises(ServiceError, match="no filaments yet"):
        svc.add_plinth(plinth_slot=1)
    painted = _service(paint=True)
    with pytest.raises(ServiceError, match="from 1 to 3"):
        painted.add_plinth(plinth_slot=4)
    with pytest.raises(ServiceError, match="at least 5 mm"):
        svc.add_plinth(text="Hi", text_mm=2)
    with pytest.raises(ServiceError, match="up to 24"):
        svc.add_plinth(text="x" * 30)
    with pytest.raises(ServiceError, match="taller"):
        svc.add_plinth(text="Hi", style="engraved", height_mm=1.2)
    assert svc.current.operation == "init"


def test_parts_side_by_side_share_a_plinth_and_parts_at_other_heights_are_refused():
    from engine.service import ServiceError

    two = trimesh.util.concatenate([_box(5, 5, 5), _box(5, 5, 5).apply_translation([40, 0, 0])])
    svc = _service(two)
    res = svc.add_plinth()
    assert res["success"] and svc.current.mesh.body_count == 1
    stacked = trimesh.util.concatenate([_box(5, 5, 5), _box(5, 5, 5).apply_translation([40, 0, 20])])
    with pytest.raises(ServiceError, match="different heights"):
        _service(stacked).add_plinth()


# ---------------------------------------------------------------- from the 2.6.1 review
def test_update_keeps_the_old_plinth_when_the_new_one_cannot_be_made():
    from engine.service import ServiceError

    svc = _service()
    svc.add_plinth(text="Hero")
    before = svc.current.id
    with pytest.raises(ServiceError, match="up to 24"):
        svc.add_plinth(text="x" * 30, replace=True)
    with pytest.raises(ServiceError):
        svc.add_plinth(text="\u2603", replace=True)                   # a snowman: not in the font
    assert svc.current.id == before and svc.current.operation == "add_plinth"
    # And on success nothing says "Undo": the old plinth is replaced, not undone.
    svc.add_plinth(shape="outline", replace=True)
    assert not any(h.get("operation") == "undo" for h in svc.history)
    assert svc.current.operation == "add_plinth" and len(svc._states) == 2


def test_a_plinth_is_not_stacked_on_one_further_back():
    from engine.service import ServiceError

    svc = _service()
    svc.add_plinth()
    svc.rotate(np.array([[0.0, -1, 0], [1, 0, 0], [0, 0, 1]]))       # another step since
    with pytest.raises(ServiceError, match="already stands on a plinth"):
        svc.add_plinth(replace=True)


def _painted(hand=True):
    svc = _service(paint=True)
    if not hand:
        st = svc.current
        st.paint = {k: v for k, v in st.paint.items() if k != "hand"}
    return svc


def test_a_chosen_filament_is_kept_by_a_later_reduce_even_without_a_hand_layer():
    svc = _painted(hand=False)
    svc.add_plinth(text="Hi", plinth_slot=2, text_slot=3)
    paint = svc.current.paint
    assert "hand" in paint and len(paint["hand"]) == len(svc.current.mesh.faces)
    assert paint["hand"][paint["slots"] > 1].all() and not paint["hand"][paint["slots"] == 1].any()


def test_the_plinth_is_not_counted_as_one_of_the_models_own_colours():
    svc = _painted()
    svc.add_plinth(plinth_slot=2)
    paint = svc.current.paint
    assert (paint["swatch"][paint["slots"] == 2] == 0).all()
    assert (paint["swatch"][paint["slots"] == 1] == 1).all()


def test_it_says_when_the_model_barely_stands_or_a_foot_hangs_above():
    cone = trimesh.creation.cone(10, 20)
    cone.apply_transform(trimesh.transformations.rotation_matrix(math.pi, [1, 0, 0]))
    out = PL.build(cone.vertices, cone.faces)
    assert "may snap off" in out["info"]["warning"]
    feet = trimesh.util.concatenate([_box(5, 5, 20).apply_translation([-8, 0, 0]),
                                     _box(5, 5, 20).apply_translation([8, 0, 0.8])])
    out = PL.build(feet.vertices, feet.faces)
    assert "hangs just above" in out["info"]["warning"] and out["info"]["outlines"] == 1
    deeper = PL.build(feet.vertices, feet.faces, sink_mm=1.5)
    assert "warning" not in deeper["info"] and deeper["info"]["outlines"] == 2
    assert "warning" not in PL.build(_box().vertices, _box().faces)["info"]
    # Through the service, sink_mm reaches it.
    res = _service(feet).add_plinth(sink_mm=1.5)
    assert res["plinth"]["sink_mm"] == 1.5 and "warning" not in res["plinth"]


def test_the_chamfer_stays_on_a_follow_outline_plinth_with_a_small_margin():
    rng = np.random.default_rng(3)
    for _ in range(30):
        b = _box(*rng.uniform(5, 30, 3)).subdivide()
        b.apply_transform(trimesh.transformations.rotation_matrix(rng.uniform(0, math.pi), [0, 0, 1]))
        for margin in (1.0, 1.5):
            out = PL.build(b.vertices, b.faces, shape="outline", margin_mm=margin)
            assert out["info"]["chamfer_mm"] > 0
            assert _solid(out).is_watertight


def test_cut_and_text_refusals_are_said_of_a_plinth():
    from engine.service import ServiceError

    with pytest.raises(ServiceError, match="^The name can be up to 24 characters: shorten it."):
        _service().add_plinth(text="y" * 25)
    open_box = _box()
    holed = trimesh.Trimesh(open_box.vertices, open_box.faces[np.abs(open_box.face_normals[:, 0]) < 0.5])
    with pytest.raises(PL.PlinthError, match="^The model is open near its base"):
        PL.build(holed.vertices, holed.faces)


def test_a_textured_model_in_centimetres_through_the_service():
    b = _box(2, 1, 3).subdivide()
    svc = _service(b)
    st = svc.current
    st.uv = np.random.default_rng(4).random((len(b.faces), 3, 2)).astype(np.float32)
    res = svc.add_plinth(scale_unit="cm", text="Cm")
    now = svc.current
    assert len(now.uv) == len(now.mesh.faces) and now.mesh.is_watertight
    assert res["plinth"]["height_mm"] == pytest.approx(5) and res["plinth"]["contact_mm2"] == pytest.approx(200)


def test_the_printer_the_card_checked_the_letters_for_is_the_one_used():
    from engine.service import ServiceError

    svc = _service()
    res = svc.add_plinth(text="Hi", text_mm=3, printer_id="anycubic|photon p1")       # resin: 3 mm letters
    assert res["plinth"]["relief_mm"] == pytest.approx(0.4)
    svc.undo()
    with pytest.raises(ServiceError, match="at least 5 mm"):
        svc.add_plinth(text="Hi", text_mm=3, printer_id="anycubic|kobra 2")
    with pytest.raises(ServiceError, match="not in Meshwright's list"):
        svc.add_plinth(printer_id="no such printer")


# ---------------------------------------------------------------- from the 2.6.1 second review
def test_the_old_plinth_comes_back_if_the_new_one_cannot_be_kept(monkeypatch):
    svc = _service()
    svc.add_plinth()
    before = svc.current

    def broken(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(type(svc), "_result", broken)
    with pytest.raises(RuntimeError):
        svc.add_plinth(shape="rectangle", replace=True)
    monkeypatch.undo()
    assert svc.current is before and [s.operation for s in svc._states] == ["init", "add_plinth"]


def test_a_pit_or_a_hollow_inside_near_the_base_is_not_a_hanging_foot():
    outer = _box(30, 30, 10)
    pit = trimesh.creation.box((10, 10, 9), trimesh.transformations.translation_matrix([0, 0, 1.5 + 4.5]))
    hollow = trimesh.Trimesh(np.vstack([outer.vertices, pit.vertices]),
                             np.vstack([outer.faces, pit.faces[:, ::-1] + len(outer.vertices)]))
    out = PL.build(hollow.vertices, hollow.faces)
    assert "warning" not in out["info"]


def test_a_plinth_can_be_added_again_after_revert_and_the_last_step_says_update():
    from engine.service import ServiceError

    svc = _service()
    svc.original = svc.current.mesh.copy()
    svc._original_uv = svc._original_rgb = None
    svc.add_plinth()
    with pytest.raises(ServiceError, match="^The model is already on a plinth. Change the settings and press Update"):
        svc.add_plinth()
    svc.revert()
    assert svc.add_plinth()["success"]
