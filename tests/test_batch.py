"""Batch fixing: a folder of models, each fixed in its own process, saved beside the original."""
import csv
import hashlib
import os
import time

import numpy as np
import pytest
import trimesh

from engine import batch as B


def _holed_sphere(path):
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=10)
    keep = np.ones(len(mesh.faces), dtype=bool)
    keep[:6] = False                                            # a hole for Repair to close
    mesh.update_faces(keep)
    mesh.export(path)


def _folder(tmp_path):
    """Three models here, one in a subfolder, one earlier output, one broken file, one non-model."""
    root = tmp_path / "models"
    (root / "sub").mkdir(parents=True)
    _holed_sphere(root / "ball.stl")
    trimesh.creation.box(extents=(10, 20, 5)).export(root / "brick.obj")
    trimesh.creation.cylinder(radius=4, height=12).export(root / "sub" / "post.ply")
    trimesh.creation.box().export(root / "ball-GS-20261201-101010-fixed.stl")
    (root / "broken.stl").write_bytes(b"solid nothing\nthis is not an STL\n")
    (root / "notes.txt").write_text("not a model")
    return root


def _digest(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _run(runner, folder, subfolders, options, timeout=240):
    runner.start(str(folder), subfolders, options)
    assert runner.wait(timeout), "the batch did not finish"
    return runner.status()


def test_the_folder_is_counted_with_and_without_its_subfolders(tmp_path):
    root = _folder(tmp_path)
    seen = B.scan(str(root))
    assert seen["here"]["count"] == 3 and seen["all"]["count"] == 4      # ball, brick, broken (+ post)
    assert seen["has_subfolders"] and seen["skipped_fixed"] == 1


def test_outputs_keep_the_format_where_it_can_be_written():
    same = B.check_options({})
    assert B.output_format("a.stl", same) == ("stl", ".stl")
    assert B.output_format("a.FBX", same) == ("glb", ".glb")             # textures survive in GLB
    assert B.output_format("a.blend", same) == ("glb", ".glb")
    assert B.output_format("a.stl", B.check_options({"format": "3mf"})) == ("3mf", ".3mf")
    assert B.output_format("a.glb", B.check_options({"quads": True, "format": "stl"})) == ("obj_quads", ".obj")


def test_options_are_checked():
    with pytest.raises(B.V.ValidationError, match="reduce"):
        B.check_options({"reduce": "halve"})
    assert B.check_options({"reduce": "percent", "reduce_value": 300})["reduce_value"] == 99


def test_every_model_is_fixed_and_saved_beside_it_and_a_broken_one_does_not_stop_the_rest(tmp_path):
    root = _folder(tmp_path)
    originals = {p: _digest(p) for p in (root / "ball.stl", root / "brick.obj", root / "sub" / "post.ply")}
    logged = []
    runner = B.BatchRunner(log=lambda m, level="info": logged.append(m))
    status = _run(runner, root, True, {})

    assert status["state"] == "done" and status["total"] == 4
    by_name = {it["rel"]: it for it in status["items"]}
    assert by_name["broken.stl"]["status"] == "failed" and by_name["broken.stl"]["message"]
    assert "Error" not in by_name["broken.stl"]["message"]     # a sentence for a person, not KeyError
    for rel in ("ball.stl", "brick.obj", os.path.join("sub", "post.ply")):
        item = by_name[rel]
        assert item["status"] == "fixed", item
        out = root / item["output_rel"]
        assert out.exists() and B.FIXED_OUTPUT.search(out.stem)
        assert out.parent == (root / rel).parent and out.suffix == (root / rel).suffix
    assert by_name["ball.stl"]["score_after"] > by_name["ball.stl"]["score_before"]
    assert trimesh.load(root / by_name["ball.stl"]["output_rel"]).is_watertight
    assert all(_digest(p) == h for p, h in originals.items())          # originals untouched

    with open(status["report"], encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert {r["File"]: r["Result"] for r in rows}["broken.stl"] == "Failed" and len(rows) == 4
    assert any("finished" in m for m in logged)

    again = B.scan(str(root))                                           # a second run would not redo them
    assert again["all"]["count"] == 4 and again["skipped_fixed"] == 4


def test_only_this_folder_leaves_subfolders_alone(tmp_path):
    root = _folder(tmp_path)
    (root / "broken.stl").unlink()
    status = _run(B.BatchRunner(), root, False, {"slivers": False})
    assert [it["rel"] for it in status["items"]] == ["ball.stl", "brick.obj"]
    assert not any("post" in n for n in os.listdir(root / "sub") if n != "post.ply")


def test_reducing_and_quads_save_an_obj_with_fewer_faces(tmp_path):
    root = tmp_path / "one"
    root.mkdir()
    _holed_sphere(root / "ball.stl")
    status = _run(B.BatchRunner(), root, False, {"reduce": "percent", "reduce_value": 40, "quads": True})
    item = status["items"][0]
    assert item["status"] == "fixed", item
    assert item["output_rel"].endswith(".obj") and item["faces_after"] < item["faces_before"]


def test_stop_ends_the_model_at_once_and_saves_nothing_half_done(tmp_path):
    root = _folder(tmp_path)
    runner = B.BatchRunner()
    runner.start(str(root), True, {})
    time.sleep(0.5)                                                     # the first helper is starting
    assert runner.stop()["state"] == "stopping"
    assert runner.wait(30)
    status = runner.status()
    assert status["state"] == "stopped"
    assert status["items"][0]["status"] == "stopped"
    assert all(it["status"] == "waiting" for it in status["items"][1:])
    made = [n for n in os.listdir(root) if B.FIXED_OUTPUT.search(os.path.splitext(n)[0])]
    assert made == ["ball-GS-20261201-101010-fixed.stl"]                # only the one that was there
    assert status["report"] and os.path.exists(status["report"])


def test_pause_holds_the_batch_and_resume_finishes_it(tmp_path):
    root = tmp_path / "two"
    root.mkdir()
    _holed_sphere(root / "a.stl")
    _holed_sphere(root / "b.stl")
    runner = B.BatchRunner()
    runner.start(str(root), False, {})
    time.sleep(0.3)
    assert runner.pause()["state"] == "paused"
    held = runner.status()
    time.sleep(4)
    still = runner.status()
    assert still["state"] == "paused" and still["finished"] == held["finished"] == 0
    assert still["elapsed_s"] == pytest.approx(held["elapsed_s"], abs=0.5)    # the clock stops too
    assert runner.resume()["state"] == "running"
    assert runner.wait(240)
    assert runner.status()["counts"] == {"fixed": 2, "failed": 0, "waiting": 0}


def test_a_second_batch_cannot_start_while_one_runs(tmp_path):
    root = _folder(tmp_path)
    runner = B.BatchRunner()
    runner.start(str(root), False, {})
    try:
        with pytest.raises(B.BatchError, match="already running"):
            runner.start(str(root), False, {})
    finally:
        runner.stop()
        runner.wait(30)


def test_an_empty_folder_says_what_it_can_open(tmp_path):
    with pytest.raises(B.BatchError, match="OBJ"):
        B.BatchRunner().start(str(tmp_path), True, {})


def test_a_console_that_fails_cannot_end_the_batch(tmp_path):
    """A log line the console could not print once ended the batch thread after the first model."""
    root = tmp_path / "two"
    root.mkdir()
    _holed_sphere(root / "a.stl")
    _holed_sphere(root / "b.stl")

    def broken_console(message, level="info"):
        raise UnicodeEncodeError("charmap", "\u2192", 0, 1, "character maps to <undefined>")

    status = _run(B.BatchRunner(log=broken_console), root, False, {})
    assert status["counts"] == {"fixed": 2, "failed": 0, "waiting": 0}


def test_the_step_clock_stands_still_while_paused(tmp_path):
    root = tmp_path / "one"
    root.mkdir()
    _holed_sphere(root / "a.stl")
    runner = B.BatchRunner()
    runner.start(str(root), False, {})
    try:
        for _ in range(100):
            if runner.status()["current"]:
                break
            time.sleep(0.05)
        runner.pause()
        first = runner.status()["current"]["step_elapsed_s"]
        time.sleep(1.5)
        assert runner.status()["current"]["step_elapsed_s"] == pytest.approx(first, abs=0.2)
    finally:
        runner.resume()
        runner.wait(120)


def test_a_model_is_not_failed_because_its_progress_note_is_being_read(tmp_path):
    """The window reads progress.json while the worker replaces it; on Windows that replace
    is refused while the file is open. The note is a courtesy: the model must still be fixed."""
    from engine import _batch_worker
    source = tmp_path / "ball.stl"
    _holed_sphere(source)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    progress = out_dir / "progress.json"
    progress.write_text("{}", encoding="utf-8")
    with open(progress, encoding="utf-8"):                     # held open, as status() does
        result = _batch_worker.run({"path": str(source), "out_dir": str(out_dir), "out_name": "ball-fixed.stl",
                                    "format": "stl", "options": {"slivers": False}, "progress": str(progress)})
    assert result["success"], result.get("error")
