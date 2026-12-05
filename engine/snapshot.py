"""
A picture of the model drawn without a 3D view.

An AI assistant working through the MCP server cannot see Meshwright's window, so
it cannot tell a repaired dragon from a melted one. This draws the model on the
CPU, in the model's own colours where it has them, from a named side. It is a
check, not a beauty shot: flat-shaded triangles, back to front, on a light grey
background, with an outline-free silhouette. The Model pack's pictures are the
ones to publish.

The model is in millimetres with Z up. "front" looks along +Y (from -Y), as in
Blender's front view.
"""
import io

import numpy as np
from PIL import Image

try:
    import cv2
    HAS_CV2 = True
except ImportError:                          # pragma: no cover - OpenCV is a core dependency
    HAS_CV2 = False

# (azimuth, elevation) in degrees. Azimuth turns the camera about Z, from the front.
VIEWS = {
    "front": (0, 8), "back": (180, 8), "left": (270, 8), "right": (90, 8),
    "top": (0, 89), "bottom": (0, -89), "iso": (35, 28), "iso-back": (215, 28),
}
MAX_FACES = 150_000                          # enough for any picture an assistant needs
MIN_SIZE, MAX_SIZE = 256, 2048
BACKGROUND = (233, 235, 238)
PLAIN = (190, 192, 196)                      # a model with no colours of its own
SUPERSAMPLE = 2


class SnapshotError(ValueError):
    pass


def camera(view: str):
    """(towards the camera, right, up) unit vectors for a named view."""
    if view not in VIEWS:
        raise SnapshotError(f"Unknown view '{view}'. Use one of: {', '.join(VIEWS)}.")
    az, el = np.radians(VIEWS[view][0]), np.radians(VIEWS[view][1])
    back = np.array([np.sin(az) * np.cos(el), -np.cos(az) * np.cos(el), np.sin(el)])
    forward = -back
    right = np.cross(forward, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    return back, right, up


def render(vertices, faces, face_colours=None, view: str = "iso", size: int = 768) -> Image.Image:
    """Draw the triangles from `view` into a square RGB picture `size` pixels across."""
    if not HAS_CV2:
        raise SnapshotError("Pictures need OpenCV, which is missing from this installation. Run install.bat again.")
    size = int(min(MAX_SIZE, max(MIN_SIZE, int(size))))
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    if len(f) == 0:
        raise SnapshotError("The model has no faces to draw.")
    back, right, up = camera(view)

    centre = (v.min(axis=0) + v.max(axis=0)) / 2.0
    p = v - centre
    x, y, depth = p @ right, p @ up, p @ back            # larger depth = nearer the camera
    x = x - (x.min() + x.max()) / 2.0                    # centre what is seen, not the box behind it
    y = y - (y.min() + y.max()) / 2.0
    span = max(float(np.ptp(x)), float(np.ptp(y)), 1e-9)
    big = size * SUPERSAMPLE
    scale = big * 0.88 / span
    px = big / 2.0 + x * scale
    py = big / 2.0 - y * scale

    tri = v[f]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(normals, axis=1)
    keep = length > 0
    normals[keep] /= length[keep, None]
    facing = normals @ back
    normals *= np.where(facing < 0, -1.0, 1.0)[:, None]  # a face turned away is lit like its other side
    light = back + 0.6 * up - 0.35 * right
    light /= np.linalg.norm(light)
    shade = 0.38 + 0.62 * np.clip(normals @ light, 0.0, 1.0)

    if face_colours is not None and len(face_colours) == len(f):
        base = np.asarray(face_colours, dtype=np.float64)[:, :3]
    else:
        base = np.tile(np.array(PLAIN, dtype=np.float64), (len(f), 1))
    colour = np.clip(base * shade[:, None], 0, 255).astype(np.uint8)

    order = np.argsort(depth[f].mean(axis=1))            # far to near
    order = order[keep[order]]
    shift = 2                                             # quarter-pixel corners
    corners = np.stack([px[f], py[f]], axis=-1)[order] * (1 << shift)
    corners = np.round(corners).astype(np.int32)
    colours = colour[order].tolist()

    image = np.empty((big, big, 3), dtype=np.uint8)
    image[:] = BACKGROUND
    fill = cv2.fillConvexPoly
    for pts, c in zip(corners, colours):
        fill(image, pts, c, cv2.LINE_8, shift)
    image = cv2.resize(image, (size, size), interpolation=cv2.INTER_AREA)
    return Image.fromarray(image)


def png_bytes(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
