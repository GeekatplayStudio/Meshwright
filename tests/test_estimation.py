"""
What Simplify says it will take (engine/estimation.py `estimate_retopo`).

Smart retopology used to be estimated from the model's size alone, like Decimate:
"about 20 seconds" for a 328 k model it then worked on for nearly two minutes, which
looks like a hang. The figures below were measured (2026-12-07, the machine in
docs/design/MODEL_TABS.md §2); each estimate must land near them.
"""
import pytest

from engine.estimation import describe_estimate, estimate_retopo
from engine.mesh_retopo import QUADRIFLOW_TIMEOUT_S

# (method, source faces, target faces, measured seconds)
MEASURED = [
    ("quadric", 5_120, 2_560, 0.43),
    ("quadric", 327_680, 163_840, 3.36),
    ("quadric", 1_313_280, 656_640, 15.56),
    ("isotropic", 327_680, 163_840, 9.9),
    ("isotropic", 1_313_280, 656_640, 46.65),
    ("quadriflow", 327_680, 20_000, 9.38),
    ("quadriflow", 327_680, 80_000, 46.89),
    ("quadriflow", 327_680, 163_840, 110.33),
    ("quadriflow", 1_313_280, 20_000, 12.92),
    ("quadriflow", 1_313_280, 50_000, 33.65),
    ("quadriflow", 1_313_280, 200_000, 134.71),     # did not finish in time: remeshed uniformly
]


@pytest.mark.parametrize("method,faces,target,seconds", [m for m in MEASURED if m[3] > 3])
def test_the_estimate_is_near_what_it_took(method, faces, target, seconds):
    typical, at_most = estimate_retopo(method, faces, target)
    assert 0.6 * seconds <= typical <= 1.6 * seconds, (typical, seconds)
    assert at_most >= seconds * 0.95, "never promise less than it can take"


def test_smart_retopology_never_promises_less_than_its_time_limit_allows():
    typical, at_most = estimate_retopo("quadriflow", 327_680, 50_000)
    assert at_most > QUADRIFLOW_TIMEOUT_S
    assert describe_estimate(typical, at_most) == "about 30 seconds, at most about 3 minutes"


def test_a_target_too_large_for_the_time_allowed_is_estimated_as_the_fallback():
    typical, at_most = estimate_retopo("quadriflow", 1_313_280, 400_000)
    assert typical == at_most > QUADRIFLOW_TIMEOUT_S
    assert "at most" not in describe_estimate(typical, at_most)


def test_a_small_model_is_not_warned_about_the_rare_case():
    assert describe_estimate(*estimate_retopo("quadriflow", 5_120, 2_560)) == "a moment"


def test_decimate_and_uniform_say_one_figure():
    for method in ("quadric", "isotropic"):
        typical, at_most = estimate_retopo(method, 1_313_280, 100_000)
        assert typical == at_most
        assert "at most" not in describe_estimate(typical, at_most)


@pytest.mark.parametrize("faces,seconds", [(2_485_918, 15.7), (4_891_560, 35.0), (4_891_560, 45.0)])
def test_making_cuts_is_not_promised_in_half_the_time_it_takes(faces, seconds):
    """Make said "about 25 seconds" for a 4.9 M-face figure and took 45 in the window
    (2026-12-17): the general guess, not one measured for cutting."""
    from engine.estimation import estimate_seconds
    assert 0.75 * seconds <= estimate_seconds("make_cuts", faces) <= 1.6 * seconds


def test_the_progress_message_carries_the_honest_estimate(tmp_path, monkeypatch):
    import trimesh
    from engine.service import MeshService
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    events = []
    svc = MeshService(autosave=False, log=lambda *a, **k: None, progress=lambda **ev: events.append(ev))
    try:
        path = tmp_path / "ball.stl"
        trimesh.creation.icosphere(subdivisions=4, radius=10.0).export(path)
        svc.load(str(path))
        svc.retopo(1_000, method="quadric")
        start = [e for e in events if e.get("state") == "start" and e.get("operation") == "retopo"]
        assert start and start[-1]["eta_text"] == "a moment"
    finally:
        svc.close()
