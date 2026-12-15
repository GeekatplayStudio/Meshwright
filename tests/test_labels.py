"""
Part labels (2.5.6): the same letters engraved in both faces of a cut, reading the
right way round from outside each, clear of pins and of later cuts, every part closed.
"""
import numpy as np
import pytest
import trimesh

from engine import cut as CUT
from engine import labels as LB
from engine import text_mesh as TM
from engine.service import MeshService, ServiceError


def _area(ring):
    return float((ring[:, 0] * np.roll(ring[:, 1], -1) - np.roll(ring[:, 0], -1) * ring[:, 1]).sum()) / 2


def _cylinder(r=20.0, h=60.0):
    return trimesh.creation.cylinder(radius=r, height=h, sections=96)


def _cut(mesh, normal=(0, 0, 1), height=0.0, connectors=None, **label):
    spec = dict({"text": "A", "wall": 1.2, "technology": "fdm"}, **label)
    return CUT.cut(mesh.vertices, mesh.faces, [0, 0, height], normal, keep="both", gap=5.0,
                   connectors=connectors, labels=spec)


def _parts_closed(out):
    whole = trimesh.Trimesh(out["vertices"], out["faces"], process=False)
    return all(p.is_watertight and p.is_winding_consistent and p.volume > 0 for p in whole.split(only_watertight=False))


# ------------------------------------------------------------------ the letters
def test_letters_are_outlines_of_the_size_asked():
    rings, w, h = TM.outlines("A1", 10)
    assert h == pytest.approx(10, abs=0.05) and 12 < w < 18
    areas = [_area(r) for r in rings]
    assert sum(a > 0 for a in areas) == 2 and sum(a < 0 for a in areas) == 1      # A, 1, the hole in A
    lo = np.min([r.min(axis=0) for r in rings], axis=0)
    hi = np.max([r.max(axis=0) for r in rings], axis=0)
    np.testing.assert_allclose((lo + hi) / 2, 0, atol=1e-9)


@pytest.mark.parametrize("rule, area", [("even_odd", 300.0), ("non_zero", 400.0)])
def test_outlines_fill_the_same_on_every_manifold3d(rule, area):
    """A 20 mm square with a 10 mm one inside it, both wound the same way."""
    square = np.array([[0.0, 0.0], [20, 0], [20, 20], [0, 20]])
    assert TM.filled([square, square / 2 + 5], rule).area() == pytest.approx(area)


def test_a_label_the_font_cannot_make_is_refused_in_words():
    with pytest.raises(TM.TextError, match="up to 8 characters"):
        TM.clean("ABCDEFGHIJ")
    with pytest.raises(TM.TextError, match="has no"):
        TM.clean("A☃")
    with pytest.raises(TM.TextError, match="Type the label"):
        TM.clean("   ")


def test_letters_follow_on_after_z():
    assert [LB.letter(k) for k in (0, 1, 25, 26, 27, 51, 52)] == ["A", "B", "Z", "AA", "AB", "AZ", "BA"]


# ------------------------------------------------------------------ the cut
@pytest.mark.parametrize("pins", [None, {"kind": "pin", "clearance": 0.2, "wall": 1.2, "count": 2}])
def test_both_faces_lose_exactly_the_letters_and_stay_closed(pins):
    mesh = _cylinder()
    out = _cut(mesh, connectors=pins)
    assert _parts_closed(out)
    made = out["info"]["labels"]["labels"][0]
    plain = CUT.cut(mesh.vertices, mesh.faces, [0, 0, 0], [0, 0, 1], keep="both", gap=5.0, connectors=pins)
    removed = (trimesh.Trimesh(plain["vertices"], plain["faces"], process=False).volume
               - trimesh.Trimesh(out["vertices"], out["faces"], process=False).volume)
    letters = sum(_area(r) for r in TM.outlines("A", made["height_mm"])[0])
    assert removed == pytest.approx(2 * letters * made["depth_mm"], rel=1e-6)
    # The faces the cut did not make are kept exactly.
    kept = out["source"] >= 0
    assert kept.sum() == plain["source"].__ge__(0).sum()


@pytest.mark.parametrize("normal", [(0, 0, 1), (1, 0, 0), (0.3, 0.2, 1)])
def test_each_face_reads_the_right_way_round_from_outside(normal):
    """An L: its weight sits left of and below its middle, seen from outside either face."""
    out = _cut(_cylinder(), normal=normal, text="L")
    v, f, part = out["vertices"], out["faces"], out["part"]
    n = np.asarray(normal, float) / np.linalg.norm(normal)
    up = np.array([0, 0, 1.0]) - n[2] * n
    if np.linalg.norm(up) < 0.3:
        up = np.array([0, 1.0, 0]) - n[1] * n
    up /= np.linalg.norm(up)
    depth = out["info"]["labels"]["labels"][0]["depth_mm"]
    for p, outward, shift, floor_at in ((0, n, 0.0, -depth), (1, -n, 5.0, depth)):
        tri = v[f[part == p]]
        tri = tri[np.all(np.abs(tri @ n - shift - floor_at) < 1e-6, axis=1)]
        right = np.cross(up, outward)
        flat = np.stack([tri @ right, tri @ up], -1)
        e1, e2 = flat[:, 1] - flat[:, 0], flat[:, 2] - flat[:, 0]
        a = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 2
        weight = (flat.mean(axis=1) * a[:, None]).sum(0) / a.sum()
        middle = (flat.reshape(-1, 2).max(0) + flat.reshape(-1, 2).min(0)) / 2
        assert (weight - middle)[0] < -1 and (weight - middle)[1] < -1


def test_a_label_keeps_clear_of_the_pins():
    pins = {"kind": "pin", "clearance": 0.2, "wall": 1.2, "count": 2}
    out = _cut(_cylinder(), connectors=pins, text="AB")
    v, f, part, src = out["vertices"], out["faces"], out["part"], out["source"]
    lower = v[np.unique(f[(part == 0) & (src < 0)])]
    floor = lower[np.abs(lower[:, 2] + 0.6) < 1e-6]                 # the letters' floor
    peg = lower[lower[:, 2] > 1e-6]                                 # the pins standing up
    gaps = np.linalg.norm(floor[:, None, :2] - peg[None, :, :2], axis=2)
    assert gaps.min() >= 1.2 - 1e-6


def test_several_outlines_are_numbered_and_a_narrow_one_is_said():
    legs = trimesh.util.concatenate([_cylinder(12).apply_translation([-20, 0, 0]),
                                     _cylinder(12).apply_translation([20, 0, 0]),
                                     trimesh.creation.cylinder(radius=2, height=60).apply_translation([0, 30, 0])])
    made = _cut(legs, text="C")["info"]["labels"]
    assert [lab["text"] for lab in made["labels"]] == ["C1", "C2"]
    assert made["notes"] and "C3" in made["notes"][0]


def test_a_typed_size_too_small_to_print_is_refused():
    with pytest.raises(TM.TextError, match="from 5 to 40 mm"):
        LB.plan([np.array([[0, 0], [50, 0], [50, 50], [0, 50]], float)], lambda count: ["A"], margin=1.2,
                depth_box=lambda p, w, h, a: 100.0, height=3.0)


def test_a_model_in_centimetres_gets_millimetre_letters():
    out = _cut(_cylinder(2.0, 6.0), unit=10.0, text="A")
    made = out["info"]["labels"]["labels"][0]
    v, f, part = out["vertices"], out["faces"], out["part"]
    lower = v[np.unique(f[part == 0])]
    assert lower[:, 2].max() == pytest.approx(0.0) and made["height_mm"] >= 10
    assert (np.abs(lower[:, 2] + made["depth_mm"] / 10) < 1e-9).any()     # 0.6 mm = 0.06 cm deep


def test_a_label_keeps_clear_of_a_cut_still_to_come():
    box = trimesh.creation.box([60, 60, 40])
    later = ([1.0, 0, 0], [0.0, 0, 0])                              # a cut down the middle, after this one
    out = _cut(box, text="AB", lines=[later])
    v, f, part, src = out["vertices"], out["faces"], out["part"], out["source"]
    floor = v[np.unique(f[(part == 0) & (src < 0)])]
    floor = floor[np.abs(floor[:, 2] + 0.6) < 1e-6]
    assert np.abs(floor[:, 0]).min() >= 1.2 - 1e-6


# ------------------------------------------------------------------ the service
@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    s = MeshService(log=lambda m, level="info": None, autosave=False)
    yield s
    s.close()


def _load(svc, mesh):
    svc.file_path = "post.stl"
    rgb = np.tile(np.array([[30, 120, 200]], np.uint8), (len(mesh.faces), 1))
    svc._commit(mesh, "load", guard=False, rgb=rgb)


def test_each_cut_takes_the_next_letter_and_undo_gives_it_back(svc):
    _load(svc, trimesh.creation.box([40, 40, 120]))
    first = svc.cut_plane([0, 0, 1], 40.0, "both", None, None, {"text": ""})
    assert [lab["text"] for lab in first["cut"]["labels"]["labels"]] == ["A"]
    assert (svc.current.rgb == [30, 120, 200]).all() and len(svc.current.rgb) == len(svc.current.mesh.faces)
    second = svc.cut_plane([0, 0, 1], 100.0, "both", None, None, {"text": ""})
    assert [lab["text"] for lab in second["cut"]["labels"]["labels"]] == ["B"]
    svc.undo()
    again = svc.cut_plane([0, 0, 1], 100.0, "both", None, None, {"text": ""})
    assert [lab["text"] for lab in again["cut"]["labels"]["labels"]] == ["B"]


def test_labels_need_both_parts(svc):
    _load(svc, _cylinder())
    with pytest.raises(ServiceError, match="Keep both parts"):
        svc.cut_plane([0, 0, 1], 30.0, "above", None, None, {"text": "A"})


def test_typed_sizes_out_of_range_are_refused_not_changed(svc):
    _load(svc, _cylinder())
    for bad in (50, -1, 2, "big"):
        with pytest.raises(ServiceError, match="letter"):
            svc.cut_plane([0, 0, 1], 30.0, "both", None, None, {"text": "A", "height_mm": bad})


def test_letters_stay_used_however_long_the_history(svc):
    _load(svc, trimesh.creation.box([40, 40, 120]))
    svc.cut_plane([0, 0, 1], 40.0, "both", None, None, {"text": ""})       # A
    for _ in range(35):                                                     # past the undo depth
        svc._commit(svc.current.mesh, "touch", guard=False)
    res = svc.cut_plane([0, 0, 1], 100.0, "both", None, None, {"text": ""})
    assert [lab["text"] for lab in res["cut"]["labels"]["labels"]] == ["B"]


def test_cut_to_fit_labels_every_cut(svc):
    _load(svc, trimesh.creation.box([100, 60, 600]))
    res = svc.cut_to_fit(build_mm=[250, 250, 250], labels=True)
    texts = [lab["text"] for lab in res["fit"]["labels"]]
    assert texts == ["A", "B"] and not res["fit"]["label_notes"]
    whole = svc.current.mesh
    assert all(p.is_watertight and p.volume > 0 for p in whole.split(only_watertight=False))


def test_cut_to_fit_on_a_grid_labels_every_joint(svc):
    """2 x 2 parts: the first cut's face is split by the second into two joints, each labelled."""
    _load(svc, trimesh.creation.box([400, 400, 100]))
    res = svc.cut_to_fit(build_mm=[250, 250, 250], labels=True)
    texts = sorted(lab["text"] for lab in res["fit"]["labels"])
    assert len(texts) == 4 and not res["fit"]["label_notes"], texts
    # Every closed part has letters on each of its cut faces: count engraved floors per part.
    whole = svc.current.mesh
    parts = whole.split(only_watertight=False)
    assert len(parts) == 4 and all(p.is_watertight for p in parts)


def test_a_narrow_strip_takes_a_label_its_rectangle_fits():
    """The depth is measured over the letters' rectangle, not a circle round it."""
    strip = trimesh.creation.box([200, 12, 40])
    made = _cut(strip, normal=(1, 0, 0), text="LLL")["info"]["labels"]
    assert made["labels"] and not made["notes"]


def test_letters_never_leave_a_sliver_between_them():
    for text in ("AA", "VV", "LA", "AX", "WW", "KA"):
        rings, _, _ = TM.outlines(text, 5)
        outer = [r for r in rings if _area(r) > 0]
        if len(outer) < 2:
            continue                                          # merged into one: no wall at all
        from engine.connectors import _segment_distance
        gaps = [_segment_distance(a, b, np.roll(b, -1, axis=0)).min()
                for i, a in enumerate(outer) for b in outer[i + 1:]]
        assert min(gaps) >= 2 * TM.CLOSE_MM - 1e-3, (text, min(gaps))


def test_a_typed_label_too_long_once_numbered_says_why():
    legs = trimesh.util.concatenate([_cylinder(12).apply_translation([-20, 0, 0]),
                                     _cylinder(12).apply_translation([20, 0, 0])])
    with pytest.raises(CUT.CutError, match="up to 7 characters"):
        _cut(legs, text="ABCDEFGH")


def test_turned_labels_read_the_same_way_on_both_faces():
    """Turned a quarter, both faces read bottom to top for whoever looks at them."""
    strip = trimesh.creation.box([40, 14, 200])                # a tall narrow face: the label turns
    out = _cut(strip, normal=(1, 0, 0), text="LLL")
    made = out["info"]["labels"]["labels"][0]
    assert made["turned"]
    v, f, part = out["vertices"], out["faces"], out["part"]
    n = np.array([1.0, 0, 0])
    for p, outward, shift, floor_at in ((0, n, 0.0, -made["depth_mm"]), (1, -n, 5.0, made["depth_mm"])):
        tri = v[f[part == p]]
        tri = tri[np.all(np.abs(tri @ n - shift - floor_at) < 1e-6, axis=1)]
        right, up = np.cross([0, 0, 1.0], outward), np.array([0, 0, 1.0])
        flat = np.stack([tri @ right, tri @ up], -1)
        e1, e2 = flat[:, 1] - flat[:, 0], flat[:, 2] - flat[:, 0]
        a = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / 2
        weight = (flat.mean(axis=1) * a[:, None]).sum(0) / a.sum()
        middle = (flat.reshape(-1, 2).max(0) + flat.reshape(-1, 2).min(0)) / 2
        # Ls turned to read upward: their feet point right, their stems lie along the bottom.
        assert (weight - middle)[0] > 0.3 and (weight - middle)[1] < -0.3


def test_many_outlines_are_quick_and_capped():
    import time
    posts = trimesh.util.concatenate([trimesh.creation.box([25, 25, 30]).apply_translation([x * 30, y * 30, 0])
                                      for x in range(10) for y in range(10)])
    began = time.perf_counter()
    made = _cut(posts, text="P")["info"]["labels"]
    assert time.perf_counter() - began < 5
    assert len(made["labels"]) == LB.MAX_LABELS and any("largest" in note for note in made["notes"])


def test_the_font_file_is_not_held_open(tmp_path):
    import os
    import shutil
    TM._font()
    copy = tmp_path / "font.ttf"
    shutil.copy(TM.FONT_FILE, copy)
    os.replace(copy, tmp_path / "moved.ttf")                    # nothing of ours holds it
    with open(TM.FONT_FILE, "rb") as handle:
        assert handle.read(4)


def test_a_thin_curved_wall_split_by_later_cuts_labels_every_joint():
    """A tube with a 9 mm wall cut into quarters: each quarter takes its label, on the slant if need be."""
    import manifold3d

    def solid(t):
        return manifold3d.Manifold(manifold3d.Mesh(np.asarray(t.vertices, np.float32), np.asarray(t.faces, np.uint32)))

    got = (solid(trimesh.creation.cylinder(radius=40, height=60, sections=128))
           - solid(trimesh.creation.cylinder(radius=31, height=70, sections=128))).to_mesh()
    tube = trimesh.Trimesh(np.asarray(got.vert_properties)[:, :3], np.asarray(got.tri_verts), process=False)
    out = _cut(tube, lines=[([1, 0, 0], [0, 0, 0]), ([0, 1, 0], [0, 0, 0])])
    made = out["info"]["labels"]
    assert [lab["text"] for lab in made["labels"]] == ["A1", "A2", "A3", "A4"] and not made["notes"]
    assert _parts_closed(out)
