"""
Re-baking a texture onto a reduced model.

Simplify and Smart retopology keep a texture by carrying the old texture
coordinates onto the new faces. That is exact for a light reduction, and it stops
being so for a heavy one: a single large new face can cover several islands of the
old layout, and a face has only three corners to describe where its picture comes
from. Whatever lay between them in the old atlas is stretched across it.

Baking does not have that limit. The reduced model is given a fresh layout of its
own, and every pixel of a new texture is filled by standing on the reduced model at
that pixel, looking straight out of and into the surface for the detailed model, and
reading the old texture there. Each pixel is answered separately, so the picture is as fine as the
old texture, whatever the faces underneath have become.

The same walk also gives the reduced model a normal map, made from the shape: at
every pixel it records which way the detailed surface faces, as a lean away from the
way the reduced one faces there, so the light falls on the few large faces as it did
on the many small ones. A normal map the detailed model already had is read on the
way (its colours mean "lean this way" in the old layout, and are turned into the new
one), and a model with no texture at all gets one too. How a renderer reads the map
is fixed in engine/texture/shading.py; the bake writes it to be read that way.
"""
import numpy as np
import trimesh
from PIL import Image
from scipy.spatial import cKDTree

from engine import i18n
from engine.mesh_retopo import deviation
from engine.texture import shading as SH
from engine.texture.seam_fixer import dilate_map_set, dilate_texture_gutters
from engine.texture.uv_channel import _barycentric, split_for_gpu

try:
    import cv2
    HAS_CV2 = True
except ImportError:
    HAS_CV2 = False

# The channels that mean the same thing on any layout, read from the old maps as they are.
BAKED = ("albedo", "roughness", "metallic", "ao", "height")
MAX_SIZE = 4096
MIN_SIZE = 256
SHAPE_SIZE = 2048           # the side of a normal map made for a model with no texture to go by
CANDIDATES = 8              # nearest source triangles tried for each pixel
REACH = 1.5                 # how much further than the two models lie apart at worst a ray may look
CROSSED = 4                 # surfaces a ray may go through before it gives up
CHUNK = 400_000             # pixels answered at a time, to bound memory


class BakeError(RuntimeError):
    """Baking cannot be done here, with a message fit to show the user."""


def bake_size(maps: dict, limit: int = MAX_SIZE) -> int:
    """The new texture's side: as large as the largest map there is, within reason."""
    sides = [max(img.size) for name, img in maps.items()
             if name in BAKED + ("normal",) and img is not None]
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


def _nearest(tree, src_tris, src_facing, points, facing):
    """
    Closest point on the source surface for each point: (positions, face ids).

    A wall can be thinner than the reduction moved it, and then the nearest surface is
    its other side, with that side's colour and light. So a face that looks the same way
    as the reduced one (`facing`) comes before any that looks the other way; where every
    face near the point looks the other way, the nearest is still the answer.
    """
    k = int(min(CANDIDATES, len(src_tris)))
    _, cand = tree.query(points, k=k, workers=-1)
    cand = np.atleast_2d(np.asarray(cand).reshape(len(points), k))
    best_d = np.full(len(points), np.inf)
    best_away = np.ones(len(points), dtype=bool)
    best_f = np.zeros(len(points), dtype=np.int64)
    best_p = np.zeros((len(points), 3))
    for column in range(k):
        fid = cand[:, column]
        cp = trimesh.triangles.closest_point(src_tris[fid], points)
        d = np.einsum("ij,ij->i", cp - points, cp - points)
        away = np.einsum("ij,ij->i", src_facing[fid], facing) < 0
        closer = (best_away & ~away) | ((away == best_away) & (d < best_d))
        best_d[closer], best_away[closer] = d[closer], away[closer]
        best_f[closer], best_p[closer] = fid[closer], cp[closer]
    return best_p, best_f


def _straight(rays, src_facing, points, ahead, reach: float):
    """
    The source face straight out of or into the reduced surface at each point: face ids, -1 for none.

    The nearest surface is not always the one a point stands for. Over a narrow groove the
    rim is nearer than the floor, and between a finger and a thigh the other part can be. So
    this looks along `ahead`, the way the reduced surface faces, first out and then in, for a
    face that looks the same way, no further than `reach`; of the two, the closer one counts.
    """
    found = np.full(len(points), -1, dtype=np.int64)
    closest = np.full(len(points), float(reach))
    back = reach * 1e-3                 # start a little behind, or a surface right here is missed
    for way in (1.0, -1.0):
        face, ray, place = rays.intersects_id(points - ahead * (way * back), ahead * way, multiple_hits=True,
                                              max_hits=CROSSED, return_locations=True)
        if not len(ray):
            continue
        same = np.einsum("ij,ij->i", src_facing[face], ahead[ray]) > 0
        face, ray, place = face[same], ray[same], place[same]
        d = np.linalg.norm(place - points[ray], axis=1)
        order = np.argsort(-d, kind="stable")       # the closest is written last, and stays
        nearest = np.full(len(points), np.inf)
        which = np.full(len(points), -1, dtype=np.int64)
        nearest[ray[order]], which[ray[order]] = d[order], face[order]
        closer = nearest < closest
        closest[closer], found[closer] = nearest[closer], which[closer]
    return found


def _read(pixels: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """What picture `pixels` shows at texture coordinates (u, v), one row per point."""
    h, w = pixels.shape[:2]
    # OpenCV reads a picture's worth of positions at a time and no picture may be
    # taller than 32,767 rows, so the list of points is folded into rows.
    fold = 4096
    spare = (-len(u)) % fold
    mx = np.pad(np.asarray(u, dtype=np.float32) * (w - 1), (0, spare)).reshape(-1, fold)
    my = np.pad((1.0 - np.asarray(v, dtype=np.float32)) * (h - 1), (0, spare)).reshape(-1, fold)
    got = cv2.remap(pixels, mx, my, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return got.reshape((-1,) + pixels.shape[2:])[:len(u)]


def _wrap(uv: np.ndarray) -> np.ndarray:
    """A tiled layout runs past the sheet on purpose; bring it back onto it."""
    outside = (uv < 0) | (uv > 1)
    uv = uv.copy()
    uv[outside] %= 1.0
    return uv


def bake(source: trimesh.Trimesh, source_uv, maps: dict, target: trimesh.Trimesh, target_uv,
         size: int = 0, progress=None, face_rgb=None, shape: bool = True) -> tuple[dict, dict]:
    """
    Fill a new set of maps for `target`, laid out by `target_uv`, from `source`.

    Returns (maps, info). `maps` has every channel in BAKED that the source had and,
    with `shape`, a normal map made from the source's shape (and from its own normal
    map, if it had one); the others are None. `source_uv` is needed only to read the
    source's maps: without them it may be None. `face_rgb`, the colours of a source
    with no colour map (one per face), are painted into the colour map instead.
    """
    if not HAS_CV2:
        raise BakeError(i18n.t("engine.texture.rebake.no_opencv"))
    src_uv_ok = source_uv is not None and len(source_uv) == len(source.faces)
    wanted = {name: maps.get(name) for name in BAKED + ("normal",) if maps.get(name) is not None}
    if wanted and not src_uv_ok:
        raise BakeError(i18n.t("engine.texture.rebake.no_source_uv"))
    if target_uv is None or len(target_uv) != len(target.faces):
        raise BakeError(i18n.t("engine.texture.rebake.no_target_uv"))
    colours = None
    if face_rgb is not None and wanted.get("albedo") is None and len(face_rgb) == len(source.faces):
        colours = np.asarray(face_rgb, dtype=np.uint8)[:, :3]
    if not wanted and colours is None and not shape:
        raise BakeError(i18n.t("engine.texture.rebake.no_texture"))
    size = int(size) or bake_size(maps) or SHAPE_SIZE

    # Reading between pixels at the edge of an island would pull in the empty
    # gutter beside it, so the old maps are padded before they are read.
    padded = dilate_map_set(wanted, source_uv) if wanted else {}
    old_normal = np.asarray(padded["normal"].convert("RGB")) if shape and padded.get("normal") else None

    owner = _face_map(target_uv, size)
    ys, xs = np.nonzero(owner >= 0)
    faces_at = owner[ys, xs].astype(np.int64)
    if len(faces_at) == 0:
        raise BakeError(i18n.t("engine.texture.rebake.no_pixels"))

    tgt_uv = np.asarray(target_uv, dtype=np.float64)
    tgt_tris = np.asarray(target.vertices, dtype=np.float64)[np.asarray(target.faces)]
    src_tris = np.asarray(source.triangles, dtype=np.float64)
    src_uv = np.asarray(source_uv, dtype=np.float64) if src_uv_ok else None
    tree = cKDTree(src_tris.mean(axis=1))
    src_facing = np.cross(src_tris[:, 1] - src_tris[:, 0], src_tris[:, 2] - src_tris[:, 0])
    tgt_facing = np.cross(tgt_tris[:, 1] - tgt_tris[:, 0], tgt_tris[:, 2] - tgt_tris[:, 0])
    # The way the whole reduced surface faces, without a step from face to face or at a seam: two
    # rays from the two sides of an edge then never leave a strip between them that nobody read.
    ahead_at = SH.corner_normals(target.vertices, target.faces, 180.0).astype(np.float32)
    if shape:
        # Each model lit as the window and a GLB light it: the reduced one split at
        # its new seams as it will be drawn, the detailed one as it was drawn.
        lit_v, lit_f, _, _ = split_for_gpu(target, target_uv)
        tgt_normals = SH.corner_normals(lit_v, lit_f).astype(np.float32)
        src_v, src_f = (split_for_gpu(source, source_uv)[:2] if src_uv_ok
                        else (source.vertices, source.faces))
        src_normals = SH.corner_normals(src_v, src_f).astype(np.float32)

    u = xs / float(size - 1)
    v = 1.0 - ys / float(size - 1)
    read_uv = np.zeros((len(xs), 2), dtype=np.float32)
    normal_px = np.zeros((len(xs), 3), dtype=np.uint8) if shape else None
    colour_px = np.zeros((len(xs), 3), dtype=np.uint8) if colours is not None else None
    far, lean_sum, straight = 0.0, 0.0, 0
    reach = REACH * deviation(source, target)["relative_pct"] / 100.0 * float(max(source.extents))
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
        on_source, sf = _nearest(tree, src_tris, src_facing, point, tgt_facing[f])
        far = max(far, float(np.linalg.norm(on_source - point, axis=1).max()))
        ahead = SH.unit(np.einsum("nk,nkj->nj", bary, ahead_at[f]))
        met = _straight(source.ray, src_facing, point, ahead, reach) if reach > 0 else np.full(len(f), -1)
        hit = met >= 0
        sf[hit] = met[hit]
        on_source[hit] = trimesh.triangles.closest_point(src_tris[met[hit]], point[hit])
        straight += int(hit.sum())
        sb = np.clip(_barycentric(src_tris[sf], on_source), 0.0, 1.0)
        sb /= np.maximum(sb.sum(axis=1, keepdims=True), 1e-12)
        if src_uv is not None:
            read_uv[part] = _wrap(np.einsum("nk,nkj->nj", sb, src_uv[sf]))
        if colours is not None:
            colour_px[part] = colours[sf]
        if shape:
            # The way the detailed surface faces here, with its own map's lean added...
            facing = SH.unit(np.einsum("nk,nkj->nj", sb, src_normals[sf]))
            if old_normal is not None:
                lean = SH.decode(_read(old_normal, read_uv[part, 0], read_uv[part, 1]))
                t_old, b_old = SH.tangent_frame(src_tris[sf], src_uv[sf], facing)
                facing = SH.lean_in(t_old, b_old, facing, lean)
            # ...written as a lean from the way the reduced surface faces, in its frame.
            lit = SH.unit(np.einsum("nk,nkj->nj", bary, tgt_normals[f]))
            t_new, b_new = SH.tangent_frame(tgt_tris[f], tgt_uv[f], lit)
            normal_px[part] = SH.encode(t_new, b_new, lit, facing)
            lean_sum += float(np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", lit, facing), -1, 1))).sum())
        if progress:
            progress(min(1.0, (start + CHUNK) / len(xs)))

    mask = np.where(owner >= 0, 255, 0).astype(np.uint8)
    baked = {name: None for name in list(maps.keys()) + list(BAKED) + ["normal"]}
    channels = []

    def _sheet(name, values, background=0):
        sheet = np.full((size, size) + values.shape[1:], background, dtype=values.dtype)
        sheet[ys, xs] = values
        baked[name] = dilate_texture_gutters(Image.fromarray(sheet), mask=mask)
        channels.append(name)

    for name in BAKED:
        img = padded.get(name)
        if img is not None:
            _sheet(name, _read(np.asarray(img), read_uv[:, 0], read_uv[:, 1]))
    if colour_px is not None:
        _sheet("albedo", colour_px)
    if normal_px is not None:
        sheet = np.empty((size, size, 3), dtype=np.uint8)
        sheet[:] = SH.FLAT
        sheet[ys, xs] = normal_px
        baked["normal"] = dilate_texture_gutters(Image.fromarray(sheet), mask=mask)
        channels.append("normal")

    return baked, {
        "size": size, "channels": channels, "pixels": int(len(xs)),
        "coverage": round(float(len(xs)) / float(size * size), 3),
        "furthest_mm": round(far, 4),
        # The share of pixels answered by looking straight ahead; the others took the nearest face.
        "straight_pct": round(100.0 * straight / len(xs), 2),
        # The old normal map used to be left out; it is now baked in, unless `shape` is off.
        "dropped_normal": bool(not shape and maps.get("normal") is not None),
        "normal_from_shape": bool(shape),
        "old_normal_baked_in": old_normal is not None,
        "colours_painted": colours is not None,
        # How far, on average, the detailed surface leans from the reduced one: what the map holds.
        "detail_deg": round(lean_sum / len(xs), 2) if shape else 0.0,
    }
