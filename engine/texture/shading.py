"""
The light on a model as the window and a saved GLB draw it, and the frame a normal
map is read in.

A normal map says, pixel by pixel, how far the surface leans away from the surface
the model's own corners describe. Read against any other surface it says something
else, so the bake that writes one (engine/texture/rebake.py), the window that shows
one and the file that carries one have to agree on two things:

* the normal at each corner. The window works it out itself (ModelViewer.creased in
  ui/js/viewer.js): smooth over a rounded surface, split where faces turn by more
  than CREASE_DEG. `corner_normals` is the same rule, and `with_lit_normals` writes
  its answer into a file, which would otherwise carry no normals at all and be drawn
  faceted.
* the tangent frame at each pixel. A GLB without tangents is drawn on most web pages
  by three.js, which builds the frame from how the texture coordinates run across
  each face (getTangentFrame in its shaders), and so does the window. `tangent_frame`
  is that construction.
"""
import numpy as np
import trimesh

from engine.indexing import unique_rows

# ModelViewer.CREASE in ui/js/viewer.js; tests/test_rebake_normals.py keeps them equal.
CREASE_DEG = 40.0
PAIR_CHUNK = 2_000_000          # corner pairs weighed at a time, to bound memory
FLAT = np.array([128, 128, 255], dtype=np.uint8)     # "no lean": the colour of an empty normal map


def unit(vectors: np.ndarray) -> np.ndarray:
    """Each vector at length one; a vector of no length stays nothing."""
    length = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return np.divide(vectors, length, out=np.zeros_like(vectors), where=length > 0)


def corner_normals(vertices, faces, crease_deg: float = CREASE_DEG) -> np.ndarray:
    """
    The normal at every corner, (F, 3, 3): the area-weighted average of the faces
    that meet at the corner's point and lie within `crease_deg` of the corner's own
    face. Where no face at a point is that far from the rest, it is the plain average.
    """
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    if len(f) == 0:
        return np.zeros((0, 3, 3))
    tri = v[f]
    area = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])     # twice the area, along the normal
    size = np.linalg.norm(area, axis=1)
    facing = unit(area)
    corner_v = f.ravel()
    sums = np.stack([np.bincount(corner_v, weights=np.repeat(area[:, k], 3), minlength=len(v))
                     for k in range(3)], axis=1)
    average = unit(sums)
    out = average[f].copy()

    limit = np.cos(np.radians(crease_deg))
    half = np.cos(np.radians(crease_deg) / 2.0)
    # Faces all within half the angle of their average are within the angle of one
    # another: only the points where some face is further off need a closer look.
    lean = np.einsum("fj,fkj->fk", facing, average[f])
    marked = np.zeros(len(v), dtype=bool)
    marked[f[(lean < half) & (size[:, None] > 0)]] = True
    if not marked.any():
        return out

    corner_f = np.repeat(np.arange(len(f)), 3)
    at = np.nonzero(marked[corner_v])[0]
    order = at[np.argsort(corner_v[at], kind="stable")]               # corners at marked points, by point
    points, start, count = np.unique(corner_v[order], return_index=True, return_counts=True)
    group = np.searchsorted(points, corner_v[order])
    g_start, g_count = start[group], count[group]
    flat_out = out.reshape(-1, 3)
    step = max(1, PAIR_CHUNK // max(1, int(g_count.max())))
    for lo in range(0, len(order), step):
        mine = np.arange(lo, min(lo + step, len(order)))
        reps = g_count[mine]
        row = np.repeat(np.arange(len(mine)), reps)
        offset = np.arange(int(reps.sum())) - np.repeat(np.cumsum(reps) - reps, reps)
        other = order[np.repeat(g_start[mine], reps) + offset]
        fa, fb = corner_f[order[mine]][row], corner_f[other]
        near = np.einsum("ij,ij->i", facing[fa], facing[fb]) >= limit
        picked = area[fb] * near[:, None]
        acc = np.stack([np.bincount(row, weights=picked[:, k], minlength=len(mine)) for k in range(3)], axis=1)
        own = corner_f[order[mine]]
        keep = size[own] > 0                 # a face with no area has no side to light: it keeps the average
        flat_out[order[mine][keep]] = unit(acc[keep])
    return out


def with_lit_normals(textured: trimesh.Trimesh) -> trimesh.Trimesh:
    """
    `textured` (a per-vertex-UV mesh made for a file) with the normals the window
    lights it by, its points split where those differ: what a normal map baked for
    it was baked against. Positions, texture coordinates and the material are kept.
    """
    faces = np.asarray(textured.faces, dtype=np.int64)
    normals = corner_normals(textured.vertices, faces).reshape(-1, 3)
    key = np.column_stack([faces.ravel(), np.round(normals * 4096.0).astype(np.int64)])
    first, inverse, _ = unique_rows(key)
    source = faces.ravel()[first]
    out = trimesh.Trimesh(vertices=np.asarray(textured.vertices)[source],
                          faces=inverse.reshape(-1, 3).astype(np.int64), process=False)
    visual = getattr(textured, "visual", None)
    uv = getattr(visual, "uv", None)
    if uv is not None and len(uv) == len(textured.vertices):
        out.visual = trimesh.visual.TextureVisuals(uv=np.asarray(uv)[source], material=visual.material)
    out.vertex_normals = normals[first]
    return out


def has_normal_map(material) -> bool:
    return material is not None and getattr(material, "normalTexture", None) is not None


def tangent_frame(tris: np.ndarray, uvs: np.ndarray, normal: np.ndarray):
    """
    The (tangent, bitangent) a renderer without tangents reads a normal map in, at
    points of faces `tris` (n, 3, 3) laid out by `uvs` (n, 3, 2) where the shading
    normal is `normal` (n, 3, unit). three.js's getTangentFrame, with the face's own
    edges standing in for the screen's: the frame comes out the same.
    """
    q0 = tris[:, 1] - tris[:, 0]
    q1 = tris[:, 2] - tris[:, 0]
    st0 = uvs[:, 1] - uvs[:, 0]
    st1 = uvs[:, 2] - uvs[:, 0]
    q1perp = np.cross(q1, normal)
    q0perp = np.cross(normal, q0)
    t = q1perp * st0[:, :1] + q0perp * st1[:, :1]
    b = q1perp * st0[:, 1:] + q0perp * st1[:, 1:]
    big = np.maximum(np.einsum("ij,ij->i", t, t), np.einsum("ij,ij->i", b, b))
    scale = np.divide(1.0, np.sqrt(big), out=np.zeros_like(big), where=big > 0)[:, None]
    return t * scale, b * scale


def decode(pixels: np.ndarray) -> np.ndarray:
    """Normal-map colours (n, 3) as the vectors a renderer reads from them."""
    return np.asarray(pixels, dtype=np.float64)[:, :3] / 255.0 * 2.0 - 1.0


def lean_in(tangent, bitangent, normal, lean) -> np.ndarray:
    """The unit normal a renderer draws for map vector `lean` in this frame."""
    return unit(tangent * lean[:, :1] + bitangent * lean[:, 1:2] + normal * lean[:, 2:3])


def encode(tangent, bitangent, normal, wanted) -> np.ndarray:
    """
    The colours (n, 3, uint8) that make a renderer draw `wanted` (unit normals) in
    this frame: the frame is not square, so it is solved for rather than projected.
    A frame with no size (a face whose layout has no area) or a normal that would
    face away from the surface is left flat or brought just inside it.
    """
    frame = np.stack([tangent, bitangent, normal], axis=-1)              # columns
    lean = np.tile([0.0, 0.0, 1.0], (len(wanted), 1))
    ok = np.abs(np.linalg.det(frame)) > 1e-9
    if ok.any():
        lean[ok] = np.linalg.solve(frame[ok], wanted[ok][..., None])[..., 0]
    lean = unit(lean)
    lean[:, 2] = np.maximum(lean[:, 2], 0.05)
    lean = unit(lean)
    return np.clip(np.round((lean * 0.5 + 0.5) * 255.0), 0, 255).astype(np.uint8)
