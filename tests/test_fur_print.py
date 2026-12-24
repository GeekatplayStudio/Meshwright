import json
import os
import re
import subprocess

import pytest
import trimesh

from engine.service import MeshService, ServiceError

HAIR = {"style": "hair", "side": "+x", "density": 25, "line_mm": .45, "length_mm": 20}


@pytest.fixture
def model(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    def load(width=10):
        path = tmp_path / "body.stl"
        trimesh.creation.box((width, 10, 10)).export(path)
        svc = MeshService()
        svc.load(str(path))
        return svc

    return load


def test_hair_wall_and_spool_price(model):
    svc = model()
    svc.apply_fur([dict(HAIR, material="PETG", price_per_kg=400)])
    shown = svc.fur_preview()["areas"][0]
    wall = shown["wall_mm3"]
    estimate = svc.estimate_cost(infill_percent=100, holds=2, price_per_kg=20, purge_g=0)["estimate"]
    json.dumps(estimate)
    fur = estimate["fur"]
    area, = fur["areas"]
    # The wall is the stretch in front of the painted side, not its bounding box: its outline's
    # area times its height. Each bar runs 20 mm from the skin and half a line on into the wall.
    assert 0 < wall < 20 * 2 * .45 * 10
    volume = wall + shown["count"] * .45 * .2 * (20 + .45 / 2)
    assert fur["volume_mm3"] == pytest.approx(volume, abs=.001)
    assert area["wall_g"] == pytest.approx(wall * .00127, abs=.0001)
    assert area["grams"] == pytest.approx(volume * .00127, abs=.0001)
    assert estimate["cost"] == round((1.24 * 20 + volume * .00127 * 400) / 1000, 2)
    assert len(fur["load"]["rows"]) == 2
    assert fur["by_hand"] == 0
    assert svc.estimate_cost(holds=1)["estimate"]["fur"]["by_hand"] > 0
    svc.undo()
    assert "fur" not in svc.estimate_cost()["estimate"]


def test_hair_fit_and_schedule(model):
    svc = model(165)
    svc.apply_fur([dict(HAIR, layer_mm=.16, first_layer_mm=.28)])
    estimate = svc.estimate_cost()["estimate"]
    assert estimate["layer_mm"] == .16
    assert estimate["layers"] == 62
    mini, large, resin = "bambu lab|a1 mini", "bambu lab|x1 carbon", "elegoo|mars 5 ultra"
    rows = {r["id"]: r for r in svc.compare_printers([mini, large, resin])["rows"]}
    assert not rows[mini]["fit"]["fits"]
    assert rows[large]["fit"]["fits"]
    assert rows[resin]["error"]
    report = svc.printability(printer_id=mini, layer_mm=.2)["report"]
    assert not report["printable"]
    assert "hair_layer" in {i["id"] for i in report["issues"]}
    assert report["fur"]["size_mm"] == estimate["fur"]["size_mm"]
    with pytest.raises(ServiceError, match="filament"):
        svc.estimate_cost(resin)


def test_top_grid_changes_once_and_bottom_blocks_print(model):
    svc = model()
    grid = {"style": "toothbrush", "density": 4, "root_mm": 1, "tip_mm": 1, "length_mm": 5}
    svc.apply_fur([dict(grid, side="+z")])
    estimate = svc.estimate_cost()["estimate"]
    assert estimate["layers"] == 75
    assert estimate["changes"] == 1
    # Bristles under the model would lift it off the plate: they are refused, not printed.
    with pytest.raises(ServiceError, match="below the plate"):
        svc.apply_fur([dict(grid, side="-z")])
    assert svc.list_fur()["areas"][0]["side"] == "+z"


def test_grid_warning_depends_on_nozzle_and_spacing(model):
    svc = model()
    svc.apply_fur([{"style": "toothbrush", "side": "+z", "density": 64, "root_mm": 1, "tip_mm": .8}])

    def issues(nozzle):
        return {i["id"] for i in svc.printability(nozzle_mm=nozzle)["report"]["issues"]}

    assert "fur_spacing" not in issues(.2)
    assert "fur_spacing" in issues(.4)
    assert "fur_thin" not in issues(.4)
    assert "fur_thin" in issues(.6)


def test_fuzzy_changes_spools_without_extra_solid(model):
    svc = model()
    original = svc.estimate_cost()["estimate"]
    svc.apply_fur([{"style": "fuzzy", "side": "+x"}])
    estimate = svc.estimate_cost()["estimate"]
    assert estimate["grams"] == original["grams"]
    assert estimate["fur"]["volume_mm3"] == 0
    assert estimate["changes"] == 50
    assert estimate["purge_g"] > 0


@pytest.mark.parametrize("bad", [{"material": "unknown"}, {"price_per_kg": -1}])
def test_invalid_spool_rejected(model, bad):
    with pytest.raises(ServiceError):
        model().apply_fur([dict(HAIR, **bad)])


@pytest.mark.skipif(not os.environ.get("MESHWRIGHT_BAMBU_CLI"), reason="Optional local Bambu Studio integration")
def test_calibration_tips_survive_slicing(tmp_path):
    from scripts.make_fur_samples import generate

    generate(tmp_path)
    for tip in (.4, .8, 1.2):
        path = tmp_path / f"fur-tip-{tip:.1f}mm.3mf"
        out = tmp_path / str(tip)
        out.mkdir()
        subprocess.run([os.environ["MESHWRIGHT_BAMBU_CLI"], "--slice", "0", "--outputdir", str(out), str(path)],
                       cwd=out, check=True, timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        layers = (out / "plate_1.gcode").read_text(errors="replace").split("; CHANGE_LAYER")[1:]
        # One-nozzle tips can lose height. At two nozzle widths expect the whole 8 mm.
        if tip >= .8:
            assert len(layers) == 40
        moves = re.findall(r"^G1 X([-\d.]+) Y([-\d.]+) E[.\d]+", layers[-1], re.MULTILINE)
        # The four rows and columns have 4 mm pitch. Use the first extrusion as the origin.
        x0, y0 = map(float, moves[0])
        cells = {(round((float(x) - x0) / 4), round((float(y) - y0) / 4)) for x, y in moves}
        assert len(cells) == 16


@pytest.mark.skipif(not os.environ.get("MESHWRIGHT_BAMBU_CLI"), reason="Optional local Bambu Studio integration")
def test_bridge_samples_slice_as_five_rows(tmp_path):
    from scripts.make_fur_samples import generate

    generate(tmp_path)
    for span in (10, 20, 30):
        path = tmp_path / f"hair-bridge-{span}mm.3mf"
        out = tmp_path / str(span)
        out.mkdir()
        subprocess.run([os.environ["MESHWRIGHT_BAMBU_CLI"], "--slice", "0", "--outputdir", str(out), str(path)],
                       cwd=out, check=True, timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        layers = (out / "plate_1.gcode").read_text(errors="replace").split("; CHANGE_LAYER")[1:]
        assert len(layers) == 50
        # Ignore first-layer priming. The 8 mm body is shorter than every bridge.
        rows = {}
        x = None
        for number, layer in enumerate(layers, 1):
            for move in re.finditer(r"^G[01] X([-\d.]+)(.*)", layer, re.MULTILINE):
                end = float(move[1])
                if (number > 1 and x is not None and re.search(r" E[.\d]+", move[2])
                        and abs(abs(end - x) - span) < 1):
                    rows[number] = rows.get(number, 0) + 1
                x = end
        # Alternate rows have one bar fewer, staggered by half a gap.
        assert rows == {5: 5, 15: 4, 25: 5, 35: 4, 45: 5}


@pytest.mark.skipif(not os.environ.get("MESHWRIGHT_BAMBU_CLI"), reason="Optional local Bambu Studio integration")
def test_hair_sliced_layers_and_spans(model, tmp_path):
    svc = model()
    svc.remember_saves = False
    svc.apply_fur([dict(HAIR, line_mm=.4)])
    path = tmp_path / "hair.3mf"
    count = svc.export_fur(str(path))["areas"][0]["count"]
    estimate = svc.estimate_cost()["estimate"]
    subprocess.run([os.environ["MESHWRIGHT_BAMBU_CLI"], "--slice", "0", "--outputdir", str(tmp_path), str(path)],
                   cwd=tmp_path, check=True, timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    gcode = (tmp_path / "plate_1.gcode").read_text(errors="replace")
    assert gcode.count("; CHANGE_LAYER") == estimate["layers"]
    # Long extrusions parallel to X can only be the strands on this 10 mm cube.
    spans = 0
    x = None
    for move in re.finditer(r"^G[01] X([-\d.]+)(.*)", gcode, re.MULTILINE):
        end = float(move[1])
        if x is not None and " E" in move[2] and 18 < abs(end - x) < 22:
            spans += 1
        x = end
    assert spans >= count
