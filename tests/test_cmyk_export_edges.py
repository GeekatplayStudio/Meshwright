"""
The mixed export at its edges (review of 2.4.10): corners a hair from a layer boundary,
cutting in slices, the block writer, what fewer swaps may not do, what cannot mix, and
files that cannot be written.
"""
import os
import zipfile

import numpy as np
import pytest
import trimesh

from engine import colour_export as CE
from engine import colour_math as CM
from engine import printers
from engine.cmyk import bands as BANDS
from engine.cmyk import plan as MIX
from engine.cmyk import palette as PALETTE


@pytest.fixture(autouse=True)
def scratch_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(printers, "_installed", list)


@pytest.fixture
def svc():
    from engine.service import MeshService
    service = MeshService(autosave=False)
    yield service
    service.close()


def _closed(mesh):
    """Every edge shared by exactly two faces, once the points are welded as the 3MF writes them."""
    _, inverse = np.unique(np.round(mesh.vertices, 6), axis=0, return_inverse=True)
    f = inverse.reshape(-1)[mesh.faces]
    edges = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, count = np.unique(edges, axis=0, return_counts=True)
    return bool((count == 2).all())


# ====================================================================== the cut
@pytest.mark.parametrize("layer", [0.12, 0.2])
def test_a_model_saved_with_four_decimals_stays_closed(layer):
    """Coordinates on a 0.0001 mm grid put corners exactly SNAP_MM from a boundary."""
    ball = trimesh.creation.icosphere(subdivisions=5, radius=20)
    v = np.round(ball.vertices, 4)
    v[:, 2] -= v[:, 2].min()
    ball = trimesh.Trimesh(v, ball.faces, process=False)
    out, _ = BANDS.band(ball, np.ones(len(ball.faces), dtype=np.int64), [[4], [1, 3, 3, 3]], layer, 0.2)
    assert _closed(out)
    assert out.area == pytest.approx(ball.area, rel=1e-9)


def test_corners_a_snap_either_side_of_a_boundary_stay_closed():
    from engine import filament_changes as FCH
    rng = np.random.default_rng(7)
    for trial in range(40):
        ball = trimesh.creation.icosphere(subdivisions=2, radius=float(rng.uniform(2, 30)))
        v = ball.vertices.copy()
        v[:, 2] -= v[:, 2].min()
        pick = rng.random(len(v)) < 0.6
        plane = np.clip(np.rint(FCH.layer_coordinate(v[:, 2], 0.2, 0.25)), 1, None)
        v[pick, 2] = (FCH.plane_height(plane, 0.2, 0.25)[pick]
                      + rng.choice([0, BANDS.SNAP_MM, -BANDS.SNAP_MM], int(pick.sum())))
        v[:, 2] -= v[:, 2].min()
        mesh = trimesh.Trimesh(v, ball.faces, process=False)
        out, _ = BANDS.band(mesh, rng.integers(0, 3, len(mesh.faces)), [[1], [1, 3], [2, 4, 5]], 0.2, 0.25)
        assert _closed(out), trial
        assert out.area == pytest.approx(mesh.area, rel=1e-9), trial


def test_cutting_in_slices_gives_the_same_faces_as_cutting_at_once(monkeypatch):
    ball = trimesh.creation.icosphere(subdivisions=4, radius=10)
    ball.apply_translation((0, 0, 10))
    recipe = (ball.triangles_center[:, 0] > 0).astype(np.int64)
    whole = BANDS.band(ball, recipe, [[4], [1, 2, 2]], 0.2, 0.2, return_source=True)
    monkeypatch.setattr(BANDS, "SLICE_POINTS", 5_000)
    sliced = BANDS.band(ball, recipe, [[4], [1, 2, 2]], 0.2, 0.2, return_source=True)

    def canon(result):
        mesh, tools, source = result
        tri = np.round(np.sort(mesh.triangles.reshape(len(mesh.faces), -1), axis=1), 9)
        order = np.lexsort(tri.T[::-1])
        return tri[order], tools[order], source[order]
    for a, b in zip(canon(whole), canon(sliced)):
        assert np.array_equal(a, b)
    assert sliced[0].is_watertight


# ====================================================================== the writer
def test_the_fast_writer_writes_the_numbers_the_old_one_did(tmp_path):
    rng = np.random.default_rng(3)
    values = np.concatenate([[0.0, -0.0, 1e-7, -1e-7, 4.9e-7, -4.9e-7, 5.1e-7, -5.1e-7, 1e-6, -1e-6, 0.5, -0.5,
                              10.0, 100.0, -1000.5, 123456.789012345, 1e15, 9.9999995, 0.9999995, 200.0,
                              0.30000000000000004],
                             rng.uniform(-300, 300, 3000), np.round(rng.uniform(-300, 300, 3000), 2),
                             rng.integers(-500, 500, 3000).astype(float), rng.uniform(-2e-6, 2e-6, 3000)])
    values = values[:len(values) // 3 * 3].reshape(-1, 3)
    x, y, z = (CE._number(values[:, axis]) for axis in range(3))
    old = "".join(f'     <vertex x="{a}" y="{b}" z="{c}"/>\n' for a, b, c in zip(x, y, z))
    assert CE._vertex_lines(values) == old
    # And a whole file: both ways of painting, more filaments than one hex digit holds.
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=12.3456789)
    palette = [{"hex": "#%02X%02X%02X" % (i * 7, i * 5, 255 - i * 3), "name": f'n{i} "<&>'} for i in range(20)]
    slots = rng.integers(1, 21, len(mesh.faces))
    for paint_all in (False, True):
        path = str(tmp_path / f"all-{paint_all}.3mf")
        CE.write_3mf(mesh, slots, palette, path, name='a "b" <c>', paint_all=paint_all)
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None
            text = archive.read("3D/3dmodel.model").decode("utf-8")
        codes = [""] + [CE.paint_code(s) for s in range(1, 21)]
        want = "".join(f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>\n' if s == 1 and not paint_all else
                       f'     <triangle v1="{a}" v2="{b}" v3="{c}" paint_color="{codes[s]}"/>\n'
                       for (a, b, c), s in zip(mesh.faces.tolist(), slots.tolist()))
        assert want in text and text.count("<vertex ") == len(mesh.vertices)


def test_a_failure_while_writing_is_raised_not_swallowed():
    class Full:
        def write(self, data):
            raise OSError(28, "No space left on device")
    writer = CE._Writer(Full())
    with pytest.raises(OSError):
        for _ in range(10):
            writer.put("x")
        writer.close()
    writer.close(failed=True)
    assert not writer._thread.is_alive()


# ====================================================================== fewer swaps (T6)
def test_fewer_swaps_never_puts_a_colour_within_reach_out_of_reach():
    g = np.linspace(0, 255, 18).round().astype(int)
    colours = ["#%02X%02X%02X" % (r, gg, b) for r in g for gg in g for b in g]
    simple, nearest = MIX.plan(colours), MIX.plan(colours, fewer_swaps=False)
    assert simple["out_of_gamut"] == nearest["out_of_gamut"]
    assert sum(a["recipe"] != b["recipe"] for a, b in zip(simple["colours"], nearest["colours"])) > 0


def test_fewer_swaps_does_not_print_a_pale_green_white_or_a_violet_grey():
    for colour in ("#C3F0D2", "#B469E1", "#D2B4A5"):
        simple = MIX.plan([colour])["colours"][0]
        nearest = MIX.plan([colour], fewer_swaps=False)["colours"][0]
        apart = float(CM.delta_e2000(CM.hex_to_lab(simple["hex"]), CM.hex_to_lab(nearest["hex"])))
        assert apart <= MIX.T6_SAME_LOOK, (colour, nearest["label"], simple["label"], apart)


# ====================================================================== what the export says
def _recipe_hex(parts):
    return next(r["hex"] for r in PALETTE.build([i["hex"] for i in MIX.DEFAULT_INKS])["recipes"]
                if r["parts"] == parts)


def _painted_box(svc, tmp_path, size):
    mesh = trimesh.creation.box(bounds=[[0, 0, 0], size])
    mesh.export(tmp_path / "box.stl")
    assert svc.load(str(tmp_path / "box.stl"))["success"]
    st = svc.current
    svc._push_paint(st, {"slots": np.ones(len(st.mesh.faces), dtype=np.uint8),
                         "palette": [{"slot": 1, "hex": _recipe_hex([[0, 1], [2, 3]]), "name": "green",
                                      "share": 1.0}]},
                    "test_paint")


def test_mixed_colour_on_flat_faces_and_on_too_few_layers_is_said(svc, tmp_path):
    _painted_box(svc, tmp_path, [20, 20, 10])
    out = svc.export_mixed(str(tmp_path / "flat.3mf"))
    assert any("flat faces" in note and "one filament" in note for note in out["notes"])
    _painted_box(svc, tmp_path, [20, 20, 0.3])
    out = svc.export_mixed(str(tmp_path / "thin.3mf"))
    assert any("only 2 layers" in note and "C1 : Y3" in note for note in out["notes"])


def test_a_file_that_cannot_be_written_is_refused_in_words(svc, tmp_path):
    from engine.service import ServiceError
    _painted_box(svc, tmp_path, [20, 20, 10])
    target = tmp_path / "locked.3mf"
    target.write_bytes(b"")
    os.chmod(target, 0o444)
    try:
        with pytest.raises(ServiceError, match="could not save locked.3mf.*then try again"):
            svc.export_mixed(str(target))
        with pytest.raises(ServiceError, match="could not save locked.3mf"):
            svc.mixing_card(str(target))
    finally:
        os.chmod(target, 0o666)


def test_a_save_that_fails_half_way_leaves_the_earlier_file_and_nothing_broken(tmp_path, monkeypatch):
    ball = trimesh.creation.icosphere(subdivisions=3, radius=10)
    slots = (ball.triangles_center[:, 0] > 0).astype(np.int64) + 1
    palette = [{"hex": "#FFFFFF", "name": "White"}, {"hex": "#0000FF", "name": "Blue"}]
    path = str(tmp_path / "ball.3mf")
    CE.write_3mf(ball, slots, palette, path)
    earlier = (tmp_path / "ball.3mf").read_bytes()

    class Full:
        def __init__(self, out):
            self.out, self.writes = out, 0

        def write(self, data):
            self.writes += 1
            if self.writes > 2:
                raise OSError(28, "No space left on device")
            return self.out.write(data)

    whole = CE._Writer
    monkeypatch.setattr(CE, "BLOCK", 100)
    monkeypatch.setattr(CE, "_Writer", lambda out: whole(Full(out)))
    with pytest.raises(OSError, match="No space left"):
        CE.write_3mf(ball, slots, palette, path)
    assert (tmp_path / "ball.3mf").read_bytes() == earlier, "the export that was there is still there, whole"
    assert os.listdir(tmp_path) == ["ball.3mf"], "and nothing half-written lies beside it"
    with pytest.raises(OSError):
        CE.write_3mf(ball, slots, palette, str(tmp_path / "new.3mf"))
    assert os.listdir(tmp_path) == ["ball.3mf"], "a new name that failed is not left as a broken file"


def test_the_card_says_to_measure_the_side_of_a_tile(svc, tmp_path):
    out = svc.mixing_card(str(tmp_path / "card.3mf"))
    assert "side walls" in open(out["legend"], encoding="utf-8").read()
    assert "side wall" in open(out["readme"], encoding="utf-8").read()
