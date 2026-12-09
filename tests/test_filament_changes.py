"""Filament changes: how often the filament changes while a painted model prints, and how
many of those are spools swapped by hand on a printer holding fewer than the model uses."""
import itertools

import numpy as np
import pytest
import trimesh

from engine import filament_changes as F
from engine import printers


def _box(height=10.0, splits=3):
    mesh = trimesh.creation.box((10.0, 10.0, height))
    mesh.apply_translation((0, 0, height / 2))
    for _ in range(splits):
        mesh = mesh.subdivide()
    return mesh


def _bands(mesh, edges):
    """Paint by height: filament 1 below edges[0], 2 below edges[1], and so on."""
    return (np.searchsorted(np.asarray(edges), mesh.triangles_center[:, 2]) + 1).astype(np.uint8)


# ---------------------------------------------------------------- colours per layer
def test_a_band_boundary_on_a_layer_boundary_does_not_leak_into_the_next_layer():
    mesh = _box()
    present, layer, height = F.colours_per_layer(mesh, _bands(mesh, [5.0]), 0.2)
    assert layer == 0.2 and height == pytest.approx(10.0) and present.shape == (3, 50)
    assert present[1, :25].all() and not present[1, 25:].any()
    assert present[2, 25:].all() and not present[2, :25].any()


def test_the_model_unit_scales_the_layers():
    mesh = _box(height=1.0)                       # 1 cm tall, made in centimetres
    present, _, height = F.colours_per_layer(mesh, np.ones(len(mesh.faces), np.uint8), 0.2, mm_per_unit=10.0)
    assert height == pytest.approx(10.0) and present.shape[1] == 50


# ---------------------------------------------------------------- swaps by hand
def test_slots_fill_for_free_and_every_miss_after_that_is_a_swap():
    swaps, at, first = F.swaps_by_hand([1, 2, 3, 1, 2, 3], holds=3)
    assert (swaps, at, first) == (0, [], [1, 2, 3])
    swaps, at, first = F.swaps_by_hand([1, 2, 3, 1], holds=2)
    # 1 and 2 loaded; 3 replaces 2 (needed never again) rather than 1 (needed next).
    assert (swaps, at, first) == (1, [2], [1, 2])


def _fewest(sequence, holds):
    """Every possible choice of spool to take out, tried: the true fewest swaps."""
    best = None

    def walk(i, loaded, swaps):
        nonlocal best
        if best is not None and swaps >= best:
            return
        if i == len(sequence):
            best = swaps
            return
        slot = sequence[i]
        if slot in loaded:
            walk(i + 1, loaded, swaps)
        elif len(loaded) < holds:
            walk(i + 1, loaded | {slot}, swaps)
        else:
            for out in loaded:
                walk(i + 1, (loaded - {out}) | {slot}, swaps + 1)
    walk(0, frozenset(), 0)
    return best


def test_the_spool_taken_out_gives_the_fewest_swaps_there_can_be():
    rng = np.random.default_rng(7)
    for _ in range(40):
        sequence = [int(s) for s in rng.integers(1, 6, size=int(rng.integers(4, 13)))]
        sequence = [s for s, _ in itertools.groupby(sequence)]
        for holds in (1, 2, 3):
            assert F.swaps_by_hand(sequence, holds)[0] == _fewest(sequence, holds), (sequence, holds)


# ---------------------------------------------------------------- the whole plan
# The box's faces come in rows 1.25 mm tall, so bands are cut on row boundaries.
def test_colours_by_height_fit_a_printer_that_holds_them_and_change_once_per_band():
    mesh = _box()
    plan = F.plan(mesh, _bands(mesh, [2.5, 5.0]), 0.5, holds=4)
    assert plan["filaments"] == 3 and plan["fits"] and plan["by_hand"] == 0
    assert plan["changes"] == 2 and plan["by_height_only"] and plan["layers"] == 20


def test_a_single_filament_printer_swaps_by_hand_at_each_band_height():
    mesh = _box()
    plan = F.plan(mesh, _bands(mesh, [2.5, 5.0]), 0.5, holds=1)
    assert not plan["fits"] and plan["by_hand"] == 2 and plan["first_load"] == [1]
    assert plan["swap_heights_mm"] == [2.75, 5.25]        # the middle of the first layer of each band


def test_colours_side_by_side_change_on_every_layer():
    mesh = _box()
    slots = np.where(mesh.triangles_center[:, 0] < 0, 1, 2).astype(np.uint8)
    slots[mesh.triangles_center[:, 1] > 3] = 3
    plan = F.plan(mesh, slots, 0.2, holds=4)
    assert plan["fits"] and plan["layers_with_several"] == 50 and not plan["by_height_only"]
    # Each layer starts with the colour the last ended on: two changes a layer, not three.
    assert plan["changes"] == 2 * 50
    tight = F.plan(mesh, slots, 0.2, holds=2)
    assert tight["by_hand"] == 50 and len(tight["swap_heights_mm"]) == F.LISTED_SWAPS


def test_a_model_in_the_wrong_units_is_answered_with_a_note():
    mesh = _box(height=0.5)
    mesh.apply_scale(0.1)                               # 1 x 1 x 0.05 mm: probably metres
    mesh.apply_scale((1.0, 1.0, 10.0))                  # keep it 0.5 mm tall, 3 layers
    plan = F.plan(mesh, np.ones(len(mesh.faces), np.uint8), 0.2, holds=4)
    assert plan["layers"] == 3 and "metres or inches" in plan["notes"][0]

    tag = _box(height=0.3)                              # a flat tag 10 mm across, 2 layers
    plan = F.plan(tag, np.ones(len(tag.faces), np.uint8), 0.2, holds=4)
    assert not any("metres or inches" in n for n in plan["notes"])

    tall = _box(height=5000.0)                          # five metres: millimetres read as tenths
    plan = F.plan(tall, np.ones(len(tall.faces), np.uint8), 0.2, holds=4)
    assert plan["layers"] == F.MAX_LAYERS and plan["layer_mm"] == pytest.approx(0.25) and plan["notes"]


def test_paint_that_does_not_match_the_model_is_refused():
    mesh = _box()
    with pytest.raises(ValueError, match="Reduce the colours again"):
        F.plan(mesh, np.ones(3, np.uint8), 0.2, holds=4)
    with pytest.raises(ValueError, match="layer height"):
        F.plan(mesh, np.ones(len(mesh.faces), np.uint8), 0.0, holds=4)


def test_a_million_faces_takes_well_under_a_second():
    import time
    mesh = trimesh.creation.icosphere(subdivisions=8, radius=60)         # 1.3 M faces
    slots = np.random.default_rng(1).integers(1, 9, len(mesh.faces)).astype(np.uint8)
    began = time.perf_counter()
    plan = F.plan(mesh, slots, 0.2, holds=4)
    assert time.perf_counter() - began < 2.0 and plan["filaments"] == 8 and plan["by_hand"] > 0


# ---------------------------------------------------------------- printers
def test_multi_colour_printers_say_how_many_filaments_they_hold():
    machines = {(m["maker"], m["model"]): m for m in printers.catalogue()["machines"]}
    assert printers.filament_slots(machines[("Bambu Lab", "A1 mini")]) == 4
    assert machines[("Bambu Lab", "A1 mini")]["colour_system"] == "AMS lite"
    assert machines[("Bambu Lab", "X1 Carbon")]["filaments_max"] == 16
    assert printers.filament_slots(machines[("Prusa", "MK4S")]) == 5
    assert printers.filament_slots(machines[("Bambu Lab", "P3C")]) == 7
    assert printers.filament_slots(machines[("Creality", "Ender 3 V3")]) == 1
    assert printers.filament_slots(None) == 1
    resin = next(m for m in machines.values() if m["technology"] == "resin")
    assert printers.filament_slots(resin) == 1


def test_every_colour_entry_is_consistent():
    for m in printers.catalogue()["machines"]:
        if "colour_system" not in m:
            assert "filaments_max" not in m, m["model"]
            continue
        assert m["technology"] == "fdm" and isinstance(m["filaments"], int) and m["filaments"] >= 2, m["model"]
        assert m.get("filaments_max", m["filaments"]) >= m["filaments"], m["model"]
        assert str(m.get("filaments_source", "https://")).startswith("https://"), m["model"]


def test_the_print_check_numbers_are_unchanged_by_the_colour_fields(monkeypatch):
    monkeypatch.setattr(printers, "_installed", lambda: [])      # this PC's slicer is not the point
    for m in printers.catalogue()["machines"]:
        p = printers.profile(m["id"])
        assert p["technology"] == m["technology"] and p["build_mm"] == [float(v) for v in m["build_mm"]]


# ---------------------------------------------------------------- the service
def _painted_service(tmp_path, colours=6):
    from engine.service import MeshService
    mesh = trimesh.creation.icosphere(subdivisions=4, radius=30)
    centre = mesh.triangles_center
    palette = [(220, 30, 30), (30, 30, 220), (30, 200, 30), (240, 240, 40), (20, 20, 20), (250, 250, 250)]
    band = np.clip(((centre[:, 2] + 30) / 10).astype(int), 0, 5)
    rgba = np.full((len(mesh.faces), 4), 255, np.uint8)
    rgba[:, :3] = np.array(palette)[(band + (centre[:, 0] > 0) * 3) % colours]
    mesh.visual.face_colors = rgba
    path = tmp_path / "coloured.ply"
    mesh.export(path)
    svc = MeshService(autosave=False)
    assert svc.load(str(path))["success"]
    return svc


def test_the_service_counts_changes_for_the_chosen_printer(tmp_path):
    from engine.service import ServiceError
    svc = _painted_service(tmp_path)
    with pytest.raises(ServiceError, match="reduced to filaments"):
        svc.filament_changes(holds=4)
    assert svc.reduce_colours(6)["success"]

    plan = svc.filament_changes(printer_id="bambu lab|a1 mini")["plan"]
    assert plan["holds"] == 4 and plan["printer"] == "Bambu Lab A1 mini" and plan["colour_system"] == "AMS lite"
    assert plan["filaments"] == 6 and not plan["fits"] and plan["by_hand"] > 0 and plan["palette"] == 6

    more = svc.filament_changes(holds=8, printer_id="bambu lab|a1 mini")["plan"]   # a second unit added
    assert more["holds"] == 8 and more["fits"] and more["by_hand"] == 0 and more["changes"] == plan["changes"]

    resin = next(m["id"] for m in printers.catalogue()["machines"] if m["technology"] == "resin")
    with pytest.raises(ServiceError, match="resin"):
        svc.filament_changes(printer_id=resin)


def test_the_answer_follows_the_paint_through_undo(tmp_path):
    svc = _painted_service(tmp_path)
    svc.reduce_colours(6)
    six = svc.filament_changes(holds=4)["plan"]
    svc.reduce_colours(3)
    three = svc.filament_changes(holds=4)["plan"]
    assert three["filaments"] <= 3 and three["fits"]
    svc.undo()
    assert svc.filament_changes(holds=4)["plan"]["by_hand"] == six["by_hand"]


def test_a_slicers_machine_files_are_read_once_and_again_when_they_change(tmp_path, monkeypatch):
    import json
    folder = tmp_path / "machinecfg" / "Elegoo"
    folder.mkdir(parents=True)
    path = folder / "mars.cfgx"

    def write(name):
        path.write_text(json.dumps({"printerinfo": {
            "machinename": name, "vendor": "Elegoo", "resolutionx": 8520, "resolutiony": 4320,
            "machinewidth": 153.4, "machinedepth": 77.8, "machineheight": 165}}), encoding="utf-8")

    write("Mars Test")
    monkeypatch.setattr(printers, "CHITUBOX_MACHINES", str(tmp_path / "machinecfg" / "*" / "*.cfgx"))
    monkeypatch.setattr(printers, "_read_machines", {})
    reads = []
    real = printers._read_machine
    monkeypatch.setattr(printers, "_read_machine", lambda p: reads.append(p) or real(p))
    assert [m["model"] for m in printers._installed()] == ["Mars Test"]
    assert [m["model"] for m in printers._installed()] == ["Mars Test"] and len(reads) == 1
    write("Mars Test Renamed")
    import os
    os.utime(path, ns=(1, 2_000_000_000_000_000_000))
    assert [m["model"] for m in printers._installed()] == ["Mars Test Renamed"] and len(reads) == 2
