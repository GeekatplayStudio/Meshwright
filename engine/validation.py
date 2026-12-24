"""
Input sanitization shared by every API surface (desktop UI, MCP, Python).
Every public service method validates through these helpers so no caller
can hand the engine a bad path, an out-of-range number or a malformed list.
"""
import math
import os

import numpy as np

from engine import i18n

LOAD_EXTENSIONS = {".blend", ".obj", ".fbx", ".glb", ".gltf", ".stl", ".ply", ".3ds", ".dae", ".3mf", ".off"}
MAX_FILE_MB = 2048


class ValidationError(ValueError):
    pass


def input_path(path, allowed=LOAD_EXTENSIONS) -> str:
    if not isinstance(path, str) or not path.strip():
        raise ValidationError(i18n.t("engine.validation.path_required"))
    p = os.path.abspath(os.path.expanduser(path.strip()))
    if not os.path.isfile(p):
        raise ValidationError(i18n.t("engine.validation.file_not_found", path=p))
    ext = os.path.splitext(p)[1].lower()
    if allowed and ext not in allowed:
        raise ValidationError(i18n.t("engine.validation.unsupported_type", ext=ext, supported=", ".join(sorted(allowed))))
    size_mb = os.path.getsize(p) / 1e6
    if size_mb > MAX_FILE_MB:
        raise ValidationError(i18n.t("engine.validation.file_too_large", size=f"{size_mb:.0f}", limit=MAX_FILE_MB))
    return p


def output_path(path, extension: str) -> str:
    if not isinstance(path, str) or not path.strip():
        raise ValidationError(i18n.t("engine.validation.output_required"))
    p = os.path.abspath(os.path.expanduser(path.strip()))
    if os.path.isdir(p):
        raise ValidationError(i18n.t("engine.validation.output_is_folder", path=p))
    parent = os.path.dirname(p)
    if parent and not os.path.isdir(parent):
        raise ValidationError(i18n.t("engine.validation.output_folder_missing", path=parent))
    if not p.lower().endswith(extension.lower()):
        p += extension
    return p


def number(value, name: str, lo: float, hi: float, default=None) -> float:
    if value is None:
        if default is None:
            raise ValidationError(i18n.t("engine.validation.required", name=name))
        value = default
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValidationError(i18n.t("engine.validation.not_number", name=name))
    if math.isnan(v) or math.isinf(v):
        raise ValidationError(i18n.t("engine.validation.not_finite", name=name))
    return min(hi, max(lo, v))


def boolean(value, default=False) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def choice(value, name: str, options, default=None) -> str:
    if value is None:
        value = default
    v = str(value).strip().lower()
    if v not in options:
        raise ValidationError(i18n.t("engine.validation.not_option", name=name, options=", ".join(options)))
    return v


def index_list(values, name: str, upper: int) -> list:
    if values is None:
        raise ValidationError(i18n.t("engine.validation.required", name=name))
    if isinstance(values, (str, bytes)) or not hasattr(values, "__iter__"):
        raise ValidationError(i18n.t("engine.validation.not_list", name=name))
    out = []
    for v in values:
        try:
            i = int(v)
        except (TypeError, ValueError):
            raise ValidationError(i18n.t("engine.validation.not_integers", name=name))
        if i < 0 or i >= upper:
            raise ValidationError(i18n.t("engine.validation.index_out_of_range", name=name, index=i, last=upper - 1))
        out.append(i)
    return sorted(set(out))


def rotation_matrix(value) -> np.ndarray:
    try:
        r = np.asarray(value, dtype=float).reshape(3, 3)
    except Exception:
        raise ValidationError(i18n.t("engine.validation.rotation_shape"))
    if not np.all(np.isfinite(r)):
        raise ValidationError(i18n.t("engine.validation.rotation_not_finite"))
    if not np.allclose(r @ r.T, np.eye(3), atol=1e-4) or np.linalg.det(r) < 0:
        raise ValidationError(i18n.t("engine.validation.rotation_not_rotation"))
    # The nearest true rotation: a matrix a hair too long would otherwise grow the model a
    # little with every turn, while the pieces panel keeps the old volumes.
    u, _, vt = np.linalg.svd(r)
    return u @ vt
