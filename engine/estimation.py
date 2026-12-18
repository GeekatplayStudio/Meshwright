"""
Runtime and duration estimators for MeshService operations.
"""
import math


def estimate_seconds(operation: str, faces: int) -> float:
    """
    Rough wall-clock estimate, measured on a mid-range desktop. Used to warn
    the user before a long operation and to drive the progress bar; never exact.
    """
    f = max(1, faces) / 1e6
    return {
        "load": 8 * f + 1,
        "analyse": 4 * f + 0.2,
        "repair": 25 * f + 0.5,
        "fix_slivers": 30 * f + 0.3,
        "simplify": 6 * f + 0.3,
        "retopo": 45 * f + 3,
        "unwrap": 12 * f + 1.5,
        # Slicing cost follows the model's height and the printer's resolution far
        # more than its triangle count, so this is a flat guess rather than a curve.
        "printability": 2 * f + 2.5,
        # Nearly all of this is Blender starting up; the modifiers take milliseconds.
        "fix_ring": 3 * f + 3.0,
        "pbr_gen": 3.0,
        "bake_glb": 6 * f + 2.0,
        # Nearly all of it is finding, for each pixel, the nearest spot on the detailed model.
        "rebake": 8 * f + 12.0,
        # Measured on a 0.7M-face figure: 0.4 s for the map, 2.7 s to try 160 ways up.
        "orient": 4 * f + 0.5,
        "add_plinth": 4.5 * f + 0.5,
        # Measured on the 1.3 M-face figure at a 2 mm wall: 6.9 s to hollow, 3 s to drill.
        "hollow": 7.5 * f + 1.0,
        "add_drain": 2.5 * f + 0.5,
        # Measured 2026-12-17 on 0.36 / 2.5 / 4.9 M-face figures: 1.7 / 15.7 / 35 s, three quarters of it
        # the new model's own measuring and drawing; the window took 45 s for the 4.9 M one.
        "make_cuts": 8 * f + 1.0,
    }.get(operation, 5 * f + 0.5)


def estimate_retopo(method: str, faces: int, target: int) -> tuple:
    """
    (typical, at most) seconds for Simplify's three engines (engine/mesh_retopo.py).

    Decimate and Uniform follow the model's size: measured 0.4 / 3.4 / 15.6 s and
    0.1 / 9.9 / 47 s on 5 k, 328 k and 1.3 M faces. Smart retopology (QuadriFlow)
    follows the size it is asked for instead, a little faster than in proportion to the
    target: 9-13 s for 20 k, 34 s for 50 k, 47 s for 80 k, 110 s for 164 k, from
    328 k and 1.3 M sources. And it sometimes does not settle at all, whatever the
    size, so it is stopped at QUADRIFLOW_TIMEOUT_S and the piece is remeshed
    uniformly instead: that is the most it takes, and what a target too large for
    the time allowed takes anyway (1.3 M to 200 k: 135 s).
    """
    f = max(1, faces) / 1e6
    if method == "quadric":
        t = 12 * f + 0.5
        return t, t
    if method == "isotropic":
        t = 36 * f + 0.5
        return t, t
    from engine.mesh_retopo import PRE_DECIMATE_ABOVE, QUADRIFLOW_TIMEOUT_S
    pre = 2 * f if faces > PRE_DECIMATE_ABOVE else 0.0
    at_most = QUADRIFLOW_TIMEOUT_S + 36 * f + 2 + pre
    solve = 1 + 0.28 * (max(20, target) / 1000) ** 1.17
    typical = solve + pre if solve < QUADRIFLOW_TIMEOUT_S else at_most
    return typical, at_most


def describe_duration(seconds: float) -> str:
    """Human-friendly duration string."""
    if seconds < 3:
        return "a moment"
    if seconds < 60:
        return f"about {int(round(seconds / 5.0)) * 5} seconds"
    mins = seconds / 60.0
    lo = max(1, int(mins))
    hi = max(lo + 1, int(math.ceil(mins * 1.4)))
    return f"about {lo}–{hi} minutes"


def describe_estimate(typical: float, at_most: float) -> str:
    """
    "about 35 seconds", or "about 35 seconds, at most about 3 minutes" when the job
    can run much longer than it usually does: a promise of 35 seconds that turns into
    three minutes looks like a hang.
    """
    text = describe_duration(typical)
    # A job of a moment or two is not worth a warning about the rare case.
    if at_most <= typical * 1.5 or typical < 5:
        return text
    if at_most < 60:
        return f"{text}, at most about {int(math.ceil(at_most / 5.0)) * 5} seconds"
    return f"{text}, at most about {int(math.ceil(at_most / 60.0))} minutes"
