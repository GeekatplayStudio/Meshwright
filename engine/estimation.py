"""
Runtime and duration estimators for MeshService operations.
"""
import math

from engine import i18n


def estimate_seconds(operation: str, faces: int) -> float:
    """
    Rough wall-clock estimate, measured on a mid-range desktop. Used to warn
    the user before a long operation and to drive the progress bar; never exact.
    """
    f = max(1, faces) / 1e6
    return {
        "load": 8 * f + 1,
        "analyse": 4 * f + 0.2,
        # MeshFix on a whole figure, measured 2026-12-18: 94 s at 1.5 M faces, 317 s at 5 M.
        "repair": 60 * f + 2.0,
        "fix_slivers": 30 * f + 0.3,
        # Measured 2026-12-24 on a 1.3 M-face sphere: 16 s at half strength, 24 s at full.
        "smooth": 18 * f + 0.5,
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
        # Measuring every wall: 10.6 s on a 5 M-face figure. Thickening is a pass of trials,
        # each measuring again: 286 s and 170 s for two passes on the same figure.
        "walls": 2.2 * f + 0.5,
        "thicken": 60 * f + 2.0,
        # Colours from a picture: reading every face's colour and tidying the specks follow the
        # faces; fitting the outline does not (3 s). Measured 2026-12-18 on the 5 M-face raccoon: 19 s.
        "picture_colours": 3 * f + 4.0,
    }.get(operation, 5 * f + 0.5)


def estimate_repair(faces: int, defects: int, meshlab: bool) -> float:
    """
    Seconds to repair, given the open and non-manifold edges the analysis found. A few go to
    MeshLab first (mesh_repair.FEW_DEFECTS): 71 s for a 5 M-face figure, most of it
    measuring it. More go to MeshFix, 317 s for the same figure.
    """
    from engine.mesh_repair import FEW_DEFECTS

    f = max(1, faces) / 1e6
    if meshlab and defects <= FEW_DEFECTS:
        return 15 * f + 1.0
    return estimate_seconds("repair", faces)


def estimate_uv_carry(source_faces: int, target_faces: int) -> float:
    """
    Seconds to carry a texture's UVs onto an edited model (uv_channel.transfer). Faces the
    edit left in place keep theirs, which costs little; every other corner is projected onto
    the old surface. Measured 2026-12-18 on a 5 M-face figure: 185 s for 1.5 M from 1.5 M,
    253 s for 1.5 M from 5 M; a repair, which keeps nearly every face, 15 s at 5 M.
    How many are kept is not known until it is done, so a face count much the same as
    before is taken for an edit that kept them.
    """
    s = max(1, source_faces) / 1e6
    t = max(1, target_faces) / 1e6
    if 0.9 <= t / s <= 1.1:
        return 3 * s + 0.5
    return 100 * t + 15 * s + 2.0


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
        return i18n.t("engine.estimation.moment")
    if seconds < 60:
        n = int(round(seconds / 5.0)) * 5
        return i18n.t("engine.estimation.seconds", count=n, n=n)
    mins = seconds / 60.0
    lo = max(1, int(mins))
    hi = max(lo + 1, int(math.ceil(mins * 1.4)))
    return i18n.t("engine.estimation.minutes", count=hi, lo=lo, hi=hi)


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
        n = int(math.ceil(at_most / 5.0)) * 5
        return i18n.t("engine.estimation.at_most_seconds", count=n, text=text, n=n)
    n = int(math.ceil(at_most / 60.0))
    return i18n.t("engine.estimation.at_most_minutes", count=n, text=text, n=n)
