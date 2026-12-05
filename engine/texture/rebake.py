"""
Re-baking a texture onto a reduced model.

Simplify and Smart retopology keep a texture by carrying the old texture
coordinates onto the new faces. That is exact for a light reduction, and it stops
being so for a heavy one: a single large new face can cover several islands of the
old layout, and a face has only three corners to describe where its picture comes
from. Whatever lay between them in the old atlas is stretched across it.

Baking does not have that limit. The reduced model is given a fresh layout of its
own, and every pixel of a new texture is filled by standing on the reduced model at
that pixel, finding the nearest point of the detailed model, and reading the old
texture there. Each pixel is answered separately, so the picture is as fine as the
old texture, whatever the faces underneath have become.

Tangent-space normal maps are not carried: their colours mean "tilt this way
relative to the old layout", and are wrong on any other layout.
"""
import numpy as np
import trimesh
from PIL import Image
from scipy.spatial import cKDTree

from engine.texture.seam_fixer import dilate_map_set, dilate_texture_gutters
from engine.texture.uv_channel import _barycentric

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False

# The channels that mean the same thing on any layout.
BAKED = ("albedo", "roughness", "metallic", "ao", "height")
MAX_SIZE = 4096
MIN_SIZE = 256
CANDIDATES = 8              # nearest source triangles tried for each pixel
CHUNK = 400_000             # pixels answered at a time, to bound memory


class BakeError(RuntimeError):
    """Baking cannot be done here, with a message fit to show the user."""


def bake_size(maps: dict, limit: int = MAX_SIZE) -> int:
    """The new texture's side: as large as the largest map there is, within reason."""
    sides = [max(img.size) for name, img in maps.items() if name in BAKED and img is not None]
    if not sides:
        return 0
    return int(min(max(MIN_SIZE, max(sides)), limit))


def _face_map(corner_uv: np.ndarray, size: int) -> np.ndarray:
    """Which face owns each pixel of a `size` square atlas; -1 in the gutters."""
    uv = np.asarray(corner_uv, dtype=np.float64)
    px = np.clip(uv[..., 0] * (size - 1), 0, size - 1)
    py = np.clip((1.0 - uv[..., 1]) * (size - 1), 0, size - 1)
    pts = np.round(np.stack([px, py], axis=-1)).astype(np.int32)        # (F, 3, 2)
    owner = np.full((size, size), -1, dtype=np.int32)
    for face in range(len(pts)):
        cv2.fillPoly(owner, pts[face:face + 1], int(face))
    return owner


def _nearest(tree, src_tris, points):
    """Closest point on the source surface for each point: (positions, face ids)."""
    k = int(min(CANDIDATES, len(src_tris)))
    _, cand = tree.query(points, k=k, workers=-1)
    cand = np.atleast_2d(np.asarray(cand).reshape(len(points), k))
    best_d = np.full(len(points), np.inf)
    best_f = np.zeros(len(points), dtype=np.int64)
    best_p = np.zeros((len(points), 3))
    for column in range(k):
        fid = cand[:, column]
        cp = trimesh.triangles.closest_point(src_tris[fid], points)
        d = np.einsum("ij,ij->i", cp - points, cp - points)
        closer = d < best_d
        best_d[closer], best_f[closer], best_p[closer] = d[closer], fid[closer], cp[closer]
    return best_p, best_f


def bake(source: trimesh.Trimesh, source_uv, maps: dict, target: trimesh.Trimesh, target_uv,
         size: int = 0, progress=None) -> tuple[dict, dict]:
    """
    Fill a new set of maps for `target`, laid out by `target_uv`, from `source`.

    Returns (maps, info). `maps` has every channel in BAKED that the source had; the
    others are None.
    """
    if not HAS_CV2:
        raise BakeError("Re-baking needs OpenCV, which is missing from this copy of Meshwright.")
    if source_uv is None or len(source_uv) != len(source.faces):
        raise BakeError("The detailed model has no texture coordinates to bake from.")
    if target_uv is None or len(target_uv) != len(target.faces):
        raise BakeError("The reduced model has no layout to bake onto.")
    size = int(size) or bake_size(maps)
    if not size:
        raise BakeError("There is no texture to bake.")

    # Reading between pixels at the edge of an island would pull in the empty
    # gutter beside it, so the old maps are padded before they are read.
    wanted = {name: maps.get(name) for name in BAKED}
    padded = dilate_map_set(wanted, source_uv)

    owner = _face_map(target_uv, size)
    ys, xs = np.nonzero(owner >= 0)
    faces_at = owner[ys, xs].astype(np.int64)
    if len(faces_at) == 0:
        raise BakeError("The new layout covers no pixels at this texture size.")

    tgt_uv = np.asarray(target_uv, dtype=np.float64)
    tgt_tris = np.asarray(target.vertices, dtype=np.float64)[np.asarray(target.faces)]
    src_tris = np.asarray(source.triangles, dtype=np.float64)
    src_uv = np.asarray(source_uv, dtype=np.float64)
    tree = cKDTree(src_tris.mean(axis=1))

    u = xs / float(size - 1)
    v = 1.0 - ys / float(size - 1)
    read_u = np.zeros(len(xs), dtype=np.float32)
    read_v = np.zeros(len(xs), dtype=np.float32)
    far = 0.0
    for start in range(0, len(xs), CHUNK):
        part = slice(start, start + CHUNK)
        f = faces_at[part]
        # Where on the reduced model this pixel sits...
        flat = np.zeros((len(f), 3, 3))
        flat[:, :, :2] = tgt_uv[f]
        here = np.zeros((len(f), 3))
        here[:, 0], here[:, 1] = u[part], v[part]
        bary = np.clip(_barycentric(flat, here), 0.0, 1.0)
        bary /= np.maximum(bary.sum(axis=1, keepdims=True), 1e-12)
        point = np.einsum("nk,nkj->nj", bary, tgt_tris[f])
        # ...the nearest place on the detailed one, and what the old texture says there.
        on_source, sf = _nearest(tree, src_tris, point)
        far = max(far, float(np.linalg.norm(on_source - point, axis=1).max()))
        sb = np.clip(_barycentric(src_tris[sf], on_source), 0.0, 1.0)
        sb /= np.maximum(sb.sum(axis=1, keepdims=True), 1e-12)
        suv = np.einsum("nk,nkj->nj", sb, src_uv[sf])
        read_u[part], read_v[part] = suv[:, 0], suv[:, 1]
        if progress:
            progress(min(1.0, (start + CHUNK) / len(xs)))

    # A tiled layout runs past the sheet on purpose; bring it back onto it.
    outside = (read_u < 0) | (read_u > 1) | (read_v < 0) | (read_v > 1)
    read_u[outside] %= 1.0
    read_v[outside] %= 1.0

    mask = np.where(owner >= 0, 255, 0).astype(np.uint8)
    baked = {name: None for name in list(maps.keys()) + list(BAKED)}
    channels = []
    for name in BAKED:
        img = padded.get(name)
        if img is None:
            continue
        pixels = np.asarray(img)
        h, w = pixels.shape[:2]
        # OpenCV reads a picture's worth of positions at a time and no picture may
        # be taller than 32,767 rows, so the list of pixels is folded into rows.
        fold = 4096
        spare = (-len(xs)) % fold
        mx = np.pad(read_u * (w - 1), (0, spare)).reshape(-1, fold)
        my = np.pad((1.0 - read_v) * (h - 1), (0, spare)).reshape(-1, fold)
        got = cv2.remap(pixels, mx, my, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        sheet = np.zeros((size, size) + pixels.shape[2:], dtype=pixels.dtype)
        sheet[ys, xs] = got.reshape((-1,) + pixels.shape[2:])[:len(xs)]
        baked[name] = dilate_texture_gutters(Image.fromarray(sheet), mask=mask)
        channels.append(name)

    return baked, {
        "size": size, "channels": channels, "pixels": int(len(xs)),
        "coverage": round(float(len(xs)) / float(size * size), 3),
        "furthest_mm": round(far, 4),
        "dropped_normal": bool(maps.get("normal") is not None),
    }
