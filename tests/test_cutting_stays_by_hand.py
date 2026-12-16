"""
Cutting is the person's choice (docs/design/PART_CUTTING.md): they draw each cut, choose its joint
and press Make. The size of a printer plays no part in where a drawn cut goes, and cutting by hand,
cutting to fit a printer and printing stay separate steps, none of which starts another.
"""
import ast
import copy
import inspect
import pathlib
import textwrap

import numpy as np
import pytest

pytest.importorskip("manifold3d")

from engine import cut_savings, draw_service, drawn_cut, flow, joint_ball, joint_tab, posable  # noqa: E402
from engine import printers as P  # noqa: E402
from engine.service import MeshService  # noqa: E402
from engine.split_service import FigureSplitMixin  # noqa: E402
from tests.test_draw_cuts import NECK, SHOULDER, WAIST, WRIST, _figure, load  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
# What a drawn cut, or Split a figure, must never ask for or start.
OTHER_STEPS = {"fit_plan", "_fit_plan", "_fit_planes", "cut_to_fit", "lay_out", "_plate", "make_printable", "build_mm",
               "open_in_slicer", "fit_plate"}


def names_in(source) -> set:
    """Every name, attribute, module and plain string the code uses; comments and docstrings do not count."""
    tree = ast.parse(textwrap.dedent(source))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            out |= {part for a in node.names for part in a.name.split(".")}
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.add(node.value)
    return out


@pytest.mark.parametrize("where", [draw_service, drawn_cut, joint_tab, joint_ball, posable, cut_savings, FigureSplitMixin],
                         ids=["draw_service", "drawn_cut", "joint_tab", "joint_ball", "posable", "cut_savings", "split_figure"])
def test_cutting_by_hand_uses_no_printer_size_and_starts_no_other_step(where):
    assert not names_in(inspect.getsource(where)) & OTHER_STEPS


@pytest.mark.parametrize("given", [False, True], ids=["the printer last used", "a printer given"])
def test_the_size_of_the_printer_changes_nothing_about_drawn_cuts(tmp_path, monkeypatch, given):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    real, made = P.profile, []
    printer = next(m["id"] for m in P.catalogue()["machines"] if m["technology"] == "fdm") if given else ""
    for size in ([40.0, 40.0, 40.0], [1000.0, 1000.0, 1000.0]):
        monkeypatch.setattr(P, "profile", lambda *a, _size=size, **k: {**real(*a, **k), "build_mm": _size})
        svc = load(MeshService(autosave=False), _figure("T"))
        cuts = copy.deepcopy([WRIST, SHOULDER, NECK, WAIST])
        shown = svc.preview_cuts(cuts, printer_id=printer)
        svc.make_cuts(cuts, printer_id=printer)
        mesh = svc.current.mesh
        made.append(([c["joints"] for c in shown["cuts"]], np.array(mesh.vertices), np.array(mesh.faces)))
        svc.close()
    assert made[0][0] == made[1][0]
    assert np.array_equal(made[0][1], made[1][1]) and np.array_equal(made[0][2], made[1][2])


def test_nothing_is_cut_until_the_person_draws_a_cut(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    svc = load(MeshService(autosave=False), _figure())
    before = svc.current
    with pytest.raises(draw_service.DrawCutError):
        svc.make_cuts([])
    assert svc.current is before
    svc.close()


def test_cutting_to_fit_offers_no_joints():
    """Equal pieces to fit a printer, and joints chosen for a limb, are different jobs."""
    assert not {"joints", "connectors", "joint"} & set(inspect.signature(MeshService.cut_to_fit).parameters)


def test_make_printable_never_draws_cuts_or_splits_a_figure():
    assert not names_in(inspect.getsource(flow)) & {"make_cuts", "preview_cuts", "split_figure", "figure_cuts"}
