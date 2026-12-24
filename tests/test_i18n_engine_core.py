"""
The engine's own words in Russian: the checks, Repair, Print check, the state lines, the
service's refusals and the window's (app.py) messages. In Russian a person reads Russian,
with every placeholder filled; what code compares (a repair's stage, an issue's id, an
operation's name) stays English; and in English every sentence is the one it was before
the catalogue, to the byte.
"""
import os
import re

import numpy as np
import pytest
import trimesh

from engine import i18n
from engine import cost as C
from engine import estimation as E
from engine import material_areas as M
from engine import mesh_analysis as MA
from engine import mesh_repair as R
from engine import printability as PA
from engine import printers as P
from engine import units as UNITS
from engine import validation as V
from engine import service as S
from engine.service import MeshService, ServiceError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CYRILLIC = re.compile(r"[А-Яа-яЁё]")


@pytest.fixture
def russian():
    i18n.set_language("ru", export=False)
    try:
        yield
    finally:
        i18n.set_language("en", export=False)


def _russian(text):
    """Read by a person in Russian: Cyrillic, every placeholder filled, no bare id."""
    text = str(text)
    assert CYRILLIC.search(text), text
    assert "{" not in text and "}" not in text, text
    assert not re.search(r"\bengine\.[a-z_]+\.", text), text
    return text


def _open_box():
    """A 20 mm cube with one triangle missing: one open hole."""
    box = trimesh.creation.box((20, 20, 20))
    return trimesh.Trimesh(box.vertices, box.faces[1:], process=False)


def _service(mesh):
    lines = []
    svc = MeshService(autosave=False, log=lambda m, level="info": lines.append(m))
    svc._commit(mesh, "load", guard=False)
    return svc, lines


# ---------------------------------------------------------------- the analysis

def test_the_analysis_of_an_open_model_is_russian(russian):
    found = MA.analyze_mesh(_open_box())
    _russian(found["verdict"])
    assert found["issues"]
    for issue in found["issues"]:
        _russian(issue["title"])
        _russian(issue["detail"])
    holes = next(i for i in found["issues"] if i["id"] == "holes")      # the id stays as code reads it
    assert holes["title"] == "1 открытая дыра"


def test_the_analysis_in_english_is_as_before():
    found = MA.analyze_mesh(_open_box())
    holes = next(i for i in found["issues"] if i["id"] == "holes")
    assert holes["title"] == "1 open hole"
    assert found["verdict"] in ("Repair required", "Repair recommended")
    closed = MA.analyze_mesh(trimesh.creation.box((20, 20, 20)))
    assert closed["verdict"] == "Print ready" and closed["issues"] == []


# ---------------------------------------------------------------- Repair

def test_repair_says_its_steps_in_russian_and_keeps_its_stages_english(russian):
    lines = []
    fixed, report = R.repair_mesh(_open_box(), log=lines.append)
    assert fixed.is_watertight
    assert report["fixes"]
    for fix in report["fixes"]:
        assert fix["stage"] in ("Cleanup", "Fill holes", "Normals", "Winding", "Watertight", "Shells",
                                "Voxel rebuild", "MeshLab") or fix["stage"].isascii(), fix
        _russian(fix["title"])
        _russian(fix["description"])
    assert lines and all(_russian(line) for line in lines)


def test_a_repair_through_the_service_logs_a_russian_state_line(russian):
    svc, lines = _service(_open_box())
    res = svc.repair(force=True)
    assert res["success"]
    state = [line for line in lines if line.startswith("Состояние #")]
    assert state, lines
    # The batch helper reads this line by its shape: a word or two, a number sign, the id.
    assert re.match(r"^(?:State #|[^\W\d_]+(?: [^\W\d_]+)? [#№]\s?)\d+ \(repair\)", state[-1]), state[-1]
    _russian(state[-1])


def test_a_repair_through_the_service_in_english_logs_the_old_state_line():
    svc, lines = _service(_open_box())
    assert svc.repair(force=True)["success"]
    assert any(re.match(r"^State #\d+ \(repair\): Print ready \(score \d+\), [\d,]+ faces$", line)
               for line in lines), lines


# ---------------------------------------------------------------- the service's refusals

def test_no_model_is_refused_in_russian(russian):
    with pytest.raises(ServiceError) as why:
        MeshService(autosave=False)._require()
    assert _russian(why.value) == "Модель не открыта."


def test_no_model_in_english_is_the_old_sentence():
    with pytest.raises(ServiceError) as why:
        MeshService(autosave=False)._require()
    assert str(why.value) == "No model loaded."


def test_the_plate_notes_in_english_are_the_constants_tests_compare_with():
    assert S._t("plates.moved") == S.PLATES_MOVED_NOTE
    assert S._t("plates.open") == S.OPEN_PLATES_NOTE
    assert S._t("plates.unit", laid=S._unit_words("cm"), now=S._unit_words("mm")) == \
        S.PLATES_UNIT_NOTE.format(laid=S.UNIT_WORDS["cm"], now=S.UNIT_WORDS["mm"])


def test_the_plate_notes_in_russian(russian):
    _russian(S._t("plates.moved"))
    assert "сантиметрах" in _russian(S._t("plates.unit", laid=S._unit_words("cm"), now=S._unit_words("mm")))


def test_an_open_model_cannot_be_costed_and_the_window_is_told_repair_by_code(russian):
    svc, _ = _service(_open_box())
    with pytest.raises(ServiceError) as why:
        svc.estimate_cost()
    _russian(why.value)
    # cost.js offers Repair by this code: "Repair" is not in the Russian sentence to find.
    assert why.value.code == "engine.cost.not_closed"


def test_an_open_model_in_english_still_says_press_repair_with_the_same_code():
    svc, _ = _service(_open_box())
    with pytest.raises(ServiceError) as why:
        svc.estimate_cost()
    assert "Press Repair first" in str(why.value) and why.value.code == "engine.cost.not_closed"
    assert S._cost_code(C.NotEstimable("Something else.")) is None


def test_a_viewport_rebuild_is_logged_in_russian(russian):
    svc, lines = _service(trimesh.creation.box((20, 20, 20)))
    assert svc.set_preview_detail(1.0)["success"]
    assert any(line.startswith("В окне просмотра теперь") for line in lines), lines


# ---------------------------------------------------------------- Print check

def _flat():
    return trimesh.Trimesh([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], [[0, 1, 2], [0, 2, 3]], process=False)


def test_a_flat_model_is_refused_in_russian(russian):
    with pytest.raises(PA.NotMeasurable) as why:
        PA.check(_flat(), P.profile(technology="fdm"))
    _russian(why.value)


def test_a_flat_model_in_english_is_the_old_sentence():
    with pytest.raises(PA.NotMeasurable) as why:
        PA.check(_flat(), P.profile(technology="fdm"))
    assert str(why.value) == "This model is flat — there is nothing to slice."


# ---------------------------------------------------------------- small modules

def test_durations_in_russian(russian):
    _russian(E.describe_duration(1))
    _russian(E.describe_duration(30))
    _russian(E.describe_duration(200))


def test_durations_in_english_are_as_before():
    assert E.describe_duration(1) == "a moment"
    assert E.describe_duration(30) == "about 30 seconds"
    assert E.describe_duration(200) == "about 3–5 minutes"


def test_validation_refuses_in_russian(russian):
    with pytest.raises(V.ValidationError) as why:
        V.number("twelve", "layer_mm", 0, 1)
    assert "layer_mm" in _russian(why.value)        # the field keeps its name


def test_validation_in_english_is_as_before(tmp_path):
    with pytest.raises(V.ValidationError) as why:
        V.number("twelve", "layer_mm", 0, 1)
    assert str(why.value) == "layer_mm must be a number."
    with pytest.raises(V.ValidationError) as why:
        V.input_path(str(tmp_path / "gone.stl"))
    assert str(why.value) == f"File not found: {tmp_path / 'gone.stl'}"


def test_the_scale_fixes_have_words_in_russian_and_their_english_label_is_as_before(russian):
    for fix in UNITS.fixes():
        _russian(fix["label"])
        _russian(fix["short"])
        _russian(fix["if_label"])
    i18n.set_language("en", export=False)
    words = UNITS.fix_words("cm")
    assert words["label"] == "It was made in centimetres"
    assert words["if_label"] == "If it was made in centimetres"
    assert [f["label"] for f in UNITS.fixes()] == [label for _, label, _ in UNITS.FIXES]


def test_the_materials_refusal_carries_its_code_in_russian(russian):
    err = M.why_error("open")
    _russian(err)
    assert err.code == "engine.materials.why.open"


# ---------------------------------------------------------------- the window's own words

def test_the_windows_file_errors_in_russian_and_english(russian):
    import app
    gone = FileNotFoundError(2, "No such file", r"C:\x\robot.stl")
    assert "robot.stl" in _russian(app._plain_os_error(gone))
    i18n.set_language("en", export=False)
    assert app._plain_os_error(gone) == ("Meshwright could not find robot.stl. It may have been moved, renamed "
                                         "or deleted. Choose it again.")
    assert app._source_words("comfyui") == " from ComfyUI" and app._source_words("open-with") == ""
    assert app._dialog_words("open model") == "open model" and app._dialog_words("odd one") == "odd one"


# ---------------------------------------------------------------- every id asked for is there

# Each module's own `_t` puts its prefix before the id.
PREFIXED = {"engine/service.py": "engine.service.", "engine/checkup.py": "engine.checkup.",
            "engine/mesh_analysis.py": "engine.analysis.", "engine/mesh_repair.py": "engine.repair.",
            "engine/mesh_retopo.py": "engine.retopo.", "engine/orient_service.py": "engine.orient."}
PLAIN = ("app.py", "engine/validation.py", "engine/printability.py", "engine/estimation.py", "engine/units.py",
         "engine/snapshot.py", "engine/mesh_cleanup.py", "engine/mesh_reducer.py", "engine/overhang.py",
         "engine/mesh_exporter.py", "engine/material_areas.py", "engine/material_service.py")
LITERAL = re.compile(r"""(?<![\w$])(?:i18n\.|_i18n\.)?t\(\s*(['"])([a-z][a-z0-9_.]+)\1""")
OWN = re.compile(r"""(?<![\w$.])_t\(\s*(['"])([a-z][a-z0-9_.]+)\1""")


def test_every_id_these_modules_ask_for_is_in_both_catalogues():
    en, ru = i18n.catalogue("en"), i18n.catalogue("ru")
    missing = []
    for path in PLAIN + tuple(PREFIXED):
        with open(os.path.join(ROOT, path), encoding="utf-8") as f:
            src = f.read()
        asked = {m.group(2) for m in LITERAL.finditer(src) if m.group(2).startswith(("engine.", "materials."))}
        if path in PREFIXED:
            asked |= {PREFIXED[path] + m.group(2) for m in OWN.finditer(src)}
        for key in asked:
            if key.endswith((".", "_")):
                # A prefix finished in code ("cut.kind." + kind): some id must begin with it.
                if not any(k.startswith(key) for k in en):
                    missing.append(f"{path}: {key}…")
                continue
            if key not in en or key not in ru:
                missing.append(f"{path}: {key}")
    assert not missing, missing


def test_every_change_a_model_can_have_is_said_in_words():
    """Undo's line and the checkup report name each change: none may show as its own id."""
    import ast
    import pathlib

    from engine import checkup

    # Which argument of each is the operation's name.
    makers = {"_commit": 1, "_push_paint": 2, "_commit_drilled": 2, "_repaint": 3, "_paint_step": 3, "_cut": 5, "_State": 3}
    names = set()
    for path in pathlib.Path(checkup.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            place = makers.get(getattr(node.func, "attr", getattr(node.func, "id", "")))
            if place is not None and len(node.args) > place:
                given = node.args[place]
                if not isinstance(given, ast.Subscript):          # a name read back from a file is one of these
                    names |= {n.value for n in ast.walk(given) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert len(names) > 35, names
    assert not sorted(names - set(checkup.OPERATIONS))
