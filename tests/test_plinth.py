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
    res = svc.add_plinth(text="Hi", text_mm=3, printer_id="anycubic|photon mono m7")       # resin: 3 mm letters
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


# ---------------------------------------------------------------- the name on the front side (2.17.0)
def _wide():
    return _box(40, 20, 30)                                          # front of a 5 mm margin: y = -15


def _letters(out):
    return out["vertices"][np.unique(out["faces"][out["rows"]["letters"]])]


@pytest.mark.parametrize("shape", PL.SHAPES)
@pytest.mark.parametrize("style", PL.STYLES)
def test_a_name_on_the_front_side_is_one_closed_solid_for_every_shape(shape, style):
    b = _wide()
    out = PL.build(b.vertices, b.faces, shape=shape, text="Hero 8", style=style, height_mm=10, name_on="side")
    m = _solid(out)
    assert m.is_watertight and m.is_winding_consistent and m.body_count == 1
    # One closed surface with no handles: V - E + F = 2, so F = 2V - 4 exactly.
    assert m.euler_number == 2 and len(m.faces) == 2 * len(m.vertices) - 4
    assert out["info"]["name_on"] == "side" and out["info"]["contact_mm2"] == pytest.approx(800.0)
    # Within the upright part of the side, 1 mm clear of the plate and of the chamfer
    # (the plinth runs from 0.5 - 10 up to 0.5, its chamfer 1 mm), and on its front.
    z = _letters(out)[:, 2]
    assert z.min() >= 0.5 - 10 + PL.SIDE_GAP_MM - 1e-9 and z.max() <= 0.5 - 1 - PL.SIDE_GAP_MM + 1e-9
    assert (_letters(out)[:, 1] < -10).all()
    # Nothing on the top: the plinth is the size the model alone asks for.
    plain = PL.build(b.vertices, b.faces, shape=shape, height_mm=10)
    assert (out["info"]["width_mm"], out["info"]["depth_mm"]) == (plain["info"]["width_mm"], plain["info"]["depth_mm"])


def test_raised_and_engraved_letters_on_the_side_are_the_tops_depth_measured_two_ways():
    from engine import text_mesh as TM

    b = _wide()
    rings, _, _ = TM.outlines("Hero 8", 6.0, limit=PL.MAX_TEXT)
    area = sum(PL._area(r) for r in rings)                           # the letters' own area, holes taken off
    plain = _solid(PL.build(b.vertices, b.faces, shape="rectangle", height_mm=10)).volume
    for style, sign in (("raised", 1), ("engraved", -1)):
        out = PL.build(b.vertices, b.faces, shape="rectangle", text="Hero 8", style=style, relief_mm=0.6,
                       height_mm=10, name_on="side")
        y = _letters(out)[:, 1]
        # The flat front is at y = -15: raised letters stand 0.6 out of it, engraved go 0.6 in.
        if style == "raised":
            assert y.min() == pytest.approx(-15.6) and y.max() == pytest.approx(-15.0)
        else:
            assert y.min() == pytest.approx(-15.0) and y.max() == pytest.approx(-14.4)
        # And by volume: the letters' area times the depth, added or taken away.
        assert (_solid(out).volume - plain) * sign == pytest.approx(area * 0.6, rel=0.005)


def test_on_a_round_plinth_the_letters_wrap_round_its_side():
    b = _wide()
    out = PL.build(b.vertices, b.faces, shape="round", text="Hero 8", height_mm=10, name_on="side")
    radius = math.hypot(20, 10) + 5                                  # the box's corners, plus the margin
    r = np.linalg.norm(_letters(out)[:, :2], axis=1)
    # The side is the 5-degree polygon the round edge is made of, inside the circle by
    # at most r(1 - cos 2.5 deg); the letters lie on it, or 0.6 mm out from it.
    sag = radius * (1 - math.cos(math.radians(PL.ARC_DEG / 2)))
    assert r.min() >= radius - sag - 1e-6
    assert r.max() <= radius + 0.6 / math.cos(math.radians(PL.ARC_DEG / 2)) + 1e-6
    assert r.max() >= radius + 0.6 - sag - 1e-6
    # Wrapped, not a flat plate laid against it: a 30 mm plate's ends would stand
    # well clear of the circle. They turn round it, and centred on the front (-Y).
    angle = np.degrees(np.arctan2(_letters(out)[:, 1], _letters(out)[:, 0]))
    assert angle.max() - angle.min() > 50 and (angle.max() + angle.min()) / 2 == pytest.approx(-90, abs=1)


def test_the_name_on_the_side_keeps_every_model_faces_texture_and_values():
    b = _wide().subdivide()
    F = len(b.faces)
    uv = np.random.default_rng(2).random((F, 3, 2)).astype(np.float32)
    slots = (np.arange(F) % 3 + 1).astype(np.uint8)
    rgb = np.random.default_rng(3).integers(0, 255, (F, 3), dtype=np.uint8)
    out = PL.build(b.vertices, b.faces, text="Ab 8", style="engraved", height_mm=10, name_on="side",
                   corner_uv=uv, face_values={"paint": slots[:, None], "rgb": rgb})
    rows = out["rows"]
    assert len(out["corner_uv"]) == len(out["faces"]) == len(out["face_values"]["paint"]) == len(out["face_values"]["rgb"])
    above = np.flatnonzero(b.vertices[b.faces][:, :, 2].min(axis=1) > 0.5 + 1e-6)
    got = {tuple(np.round(out["vertices"][f].ravel(), 9)): (out["corner_uv"][i].tobytes(),
                                                            int(out["face_values"]["paint"][i, 0]),
                                                            out["face_values"]["rgb"][i].tobytes())
           for i, f in zip(rows["model"], out["faces"][rows["model"]])}
    for i in above:
        assert got[tuple(np.round(b.vertices[b.faces[i]].ravel(), 9))] == (uv[i].tobytes(), int(slots[i]),
                                                                           rgb[i].tobytes())
    assert len(rows["letters"]) and len(np.unique(out["face_values"]["paint"][rows["plinth"]])) == 1


def test_a_name_on_the_side_without_a_chamfer_or_in_centimetres_is_still_closed():
    b = _wide()
    out = PL.build(b.vertices, b.faces, shape="outline", text="Og", height_mm=12, chamfer_mm=0, name_on="side")
    assert out["info"]["chamfer_mm"] == 0 and _solid(out).is_watertight and _solid(out).euler_number == 2
    cm = _box(4, 2, 3)
    out = PL.build(cm.vertices, cm.faces, unit_mm=10, shape="rectangle", text="Cm", height_mm=10, name_on="side")
    m = _solid(out)
    assert m.is_watertight and _letters(out)[:, 1].min() == pytest.approx(-1.5 - 0.06)   # 0.6 mm, in cm


def _ways_out(said: str) -> list:
    """Every change a side refusal offers, as build() settings, taken at its word."""
    import re

    ways = []
    if "Make the plinth taller" in said:
        ways.append({"height_mm": float(re.search(r"need a plinth at least ([\d.]+) mm tall", said).group(1))})
    for size, tall in re.findall(r"choose letters up to ([\d.]+) mm(?: on a plinth at least ([\d.]+) mm tall)?",
                                 said, re.I):
        ways.append({"text_mm": float(size), **({"height_mm": float(tall)} if tall else {})})
    for size, tall in re.findall(r"choose ([\d.]+) mm letters \(the smallest that print clearly\) on a plinth at "
                                 r"least ([\d.]+) mm tall", said, re.I):
        ways.append({"text_mm": float(size), "height_mm": float(tall)})
    first = re.search(r"its first (\d+) characters? at this size", said)
    if first:
        shorter = {"cut_to": int(first.group(1))}
        tall = re.search(r"shorten it and make the plinth at least ([\d.]+) mm tall", said, re.I)
        if tall:
            shorter["height_mm"] = float(tall.group(1))
        if tall or "Shorten it," in said:
            ways.append(shorter)
    return ways


@pytest.mark.parametrize("shape", PL.SHAPES)
@pytest.mark.parametrize("text,text_mm,height_mm", [
    ("Hero", 6, 5),                    # the card's own first try: 6 mm letters on the usual 5 mm plinth
    ("Hero", 6, 8.5), ("Gary", 6, 9), ("Hi", 40, 30),
    ("A much longer name", 6, 5),      # too long and too low at once
    ("A much longer name", 6, 12), ("A long name", 8, 12),
])
def test_every_way_out_a_side_refusal_offers_works_as_said(shape, text, text_mm, height_mm):
    b = _wide()
    asked = dict(shape=shape, text=text, text_mm=text_mm, height_mm=height_mm, name_on="side", least_text_mm=5)
    with pytest.raises(PL.PlinthError) as no:
        PL.build(b.vertices, b.faces, **asked)
    said = str(no.value)
    assert said.endswith("put the name on the top.")
    ways = _ways_out(said)
    # Everything else as it was: the letters stay the size they are unless the way says otherwise.
    for way in ways:
        again = {**asked, **way}
        if "cut_to" in way:
            again["text"] = text[:again.pop("cut_to")].rstrip()
        assert PL.build(b.vertices, b.faces, **again)["info"]["name_on"] == "side", (said, way)
    if text == "A much longer name":
        assert said.startswith("The name is too long for the front side of this plinth")
        assert "make the plinth taller" not in said.lower(), "a taller plinth alone never mends a long name"


def test_the_first_side_refusal_with_the_cards_defaults_names_the_height_for_the_letters_chosen():
    b = _wide()
    with pytest.raises(PL.PlinthError) as no:
        PL.build(b.vertices, b.faces, text="Hero", height_mm=5, name_on="side", least_text_mm=5)
    assert str(no.value) == ("Letters 6 mm tall need a plinth at least 9.5 mm tall to go on its front side. Make the "
                             "plinth taller, choose 5 mm letters (the smallest that print clearly) on a plinth at "
                             "least 8.5 mm tall, or put the name on the top.")
    with pytest.raises(PL.PlinthError, match="where the name goes"):
        PL.build(b.vertices, b.faces, text="Hi", name_on="back")


@pytest.mark.parametrize("shape,margin,text", [("round", 5, "Og jyQ"), ("outline", 5, "Og jyQ"),
                                               ("rectangle", 8, "Long name")])     # round its corners
def test_an_engraving_on_a_curved_side_never_folds_over_into_the_wall(shape, margin, text):
    from engine import hollow as H

    b, ball = _wide(), trimesh.creation.icosphere(4, 25)
    for model, height in ((b, 12), (ball, 30)):
        out = PL.build(model.vertices, model.faces, shape=shape, margin_mm=margin, text=text, style="engraved",
                       height_mm=height, name_on="side")
        V, F, rows = out["vertices"], out["faces"], out["rows"]
        # Each letter face against the outward normal of the wall piece nearest it (the
        # plinth's bottom ring is convex: the nearest piece is the one the point is
        # furthest out of). A letter's sides read about 0, its floor +1 (out of the solid,
        # into the engraving); a floor folded over at a fold would read -1.
        from scipy.spatial import ConvexHull

        plinth_v = V[np.unique(F[rows["plinth"]])]
        hull = ConvexHull(plinth_v[np.isclose(plinth_v[:, 2], plinth_v[:, 2].min())][:, :2])
        tri = V[F[rows["letters"]]]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        n /= np.linalg.norm(n, axis=1)[:, None]
        c = tri.mean(axis=1)
        piece = hull.equations[np.argmax(c[:, :2] @ hull.equations[:, :2].T + hull.equations[:, 2], axis=1)]
        facing = np.sum(n[:, :2] * piece[:, :2], axis=1)
        assert facing.min() > -0.1 and (facing > 0.99).sum() > 100
        # And the app's own check for a surface that crosses itself finds nothing.
        faces = F[np.concatenate([rows["plinth"], rows["letters"]])]
        used = np.unique(faces)
        remap = np.full(len(V), -1)
        remap[used] = np.arange(len(used))
        assert not H._crossings(V[used], remap[faces]).any()
        tri = V[faces]
        assert (np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) > 1e-10).all()


def test_a_big_model_with_its_name_on_the_side_is_quick():
    import time

    s = trimesh.creation.icosphere(6, 40)
    began = time.perf_counter()
    out = PL.build(s.vertices, s.faces, text="Big name", shape="round", height_mm=12, name_on="side")
    assert time.perf_counter() - began < 2.0
    assert _solid(out).is_watertight


def test_update_plinth_swaps_the_name_from_the_top_to_the_side_and_back_and_undo_takes_it_off():
    svc = _service(_wide(), paint=True)
    res = svc.add_plinth(shape="rectangle", text="Hero", height_mm=10, plinth_slot=2, text_slot=3)
    assert res["plinth"]["name_on"] == "top"
    steps = len(svc._states)
    side = svc.add_plinth(shape="rectangle", text="Hero", height_mm=10, plinth_slot=2, text_slot=3, name_on="side",
                          replace=True)
    assert side["success"] and side["plinth"]["name_on"] == "side" and len(svc._states) == steps
    now = svc.current
    assert now.mesh.is_watertight and len(now.paint["slots"]) == len(now.mesh.faces)
    # The letters (out of the flat front at y = -15) carry the name's filament, the rest
    # of the plinth (the panel round them included) the plinth's, the model its own.
    corners = now.mesh.vertices[now.mesh.faces]
    model = corners[:, :, 2].max(axis=1) > 0.5 + 1e-6
    letters = corners[:, :, 1].min(axis=1) < -15 - 1e-6
    slots = now.paint["slots"]
    assert letters.any() and set(np.unique(slots[letters])) == {3}
    assert set(np.unique(slots[~model & ~letters])) == {2} and set(np.unique(slots[model])) == {1}
    back = svc.add_plinth(shape="rectangle", text="Hero", height_mm=10, name_on="top", replace=True)
    assert back["plinth"]["name_on"] == "top" and len(svc._states) == steps
    svc.undo()
    assert svc.current.operation == "init"


def test_the_side_refusals_come_through_the_service_with_the_printers_smallest_letters():
    from engine.service import ServiceError

    svc = _service(_wide())
    with pytest.raises(ServiceError, match=r"^Letters 6 mm tall need a plinth at least 9\.5 mm tall .* choose 5 mm "
                                           r"letters \(the smallest that print clearly\) on a plinth at least 8\.5 mm "
                                           r"tall, or put the name on the top\. Nothing was changed\.$"):
        svc.add_plinth(text="Hero", name_on="side", printer_id="anycubic|kobra 2")
    # Engraving into the side never reaches the plate, so a low plinth's limit for the top does not apply.
    res = svc.add_plinth(text="Hi", style="engraved", height_mm=10, name_on="side", printer_id="anycubic|kobra 2")
    assert res["success"] and svc.current.mesh.is_watertight
    from engine.validation import ValidationError

    with pytest.raises(ValidationError, match="name_on must be one of: top, side"):
        svc.add_plinth(text="Hi", name_on="underneath", replace=True)
    assert svc.current.operation == "add_plinth"
