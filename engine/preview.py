"""
Mesh preview generation for viewport serialization.

The viewport gets its own copy of the geometry, and for a dense model that copy is
the expensive part of loading: a five-million-triangle mesh is 147 MB of base64 by the
time it has crossed the bridge into the page. So above a threshold the preview is
decimated — the *display* is simplified, never the model. Diagnostics, repair,
reduction and export always work on the mesh Meshwright is holding.

In the window the arrays usually do not cross the bridge at all: they go to the page
as one binary body over a loopback connection (engine/preview_server.py), and the
base64 form is the fallback (MODEL_TABS.md §5g).
"""
import base64
import contextlib
import threading

import numpy as np
import trimesh
from trimesh.grouping import group_rows

from engine import filament_colours as FC
from engine.texture.uv_channel import split_for_gpu, transfer_fast, uv_of

try:
    import fast_simplification as fs
    HAS_FAST_SIMPLIFY = True
except ImportError:
    HAS_FAST_SIMPLIFY = False

# Roughly 25 MB of payload, which crosses the bridge and uploads to the GPU without a
# stall. Past this the wait is long enough that people assume the app has hung.
DEFAULT_PREVIEW_FACES = 900_000

# Below this a shell is left alone: decimating a handful of triangles saves nothing
# and can collapse a small part away entirely.
MIN_SHELL_FACES = 64

# The arrays of a preview and the type each crosses to the page as, in the order the
# binary transport lays them out (MODEL_TABS.md §5g). Everything else in a preview
# (face_count, detail, shell_face_counts) is small and travels as JSON.
PREVIEW_ARRAYS = (
    ("vertices", np.float32),
    ("faces", np.uint32),
    ("boundary_edges", np.uint32),
    ("uvs", np.float32),
    ("paint_slots", np.uint8),
)

# Whether previews built on this thread keep their arrays as numpy arrays instead of
# base64 text: set only by the window's API boundary (app.py `_guarded`) while the
# binary transport is up, which turns them into a URL before the answer leaves. Every
# other caller (the MCP server, scripts, tests, a background thread) gets base64 as ever.
_raw = threading.local()


@contextlib.contextmanager
def raw_arrays(on: bool = True):
    """Previews built inside this block, on this thread, keep raw arrays (see `_raw`)."""
    before = getattr(_raw, "on", False)
    _raw.on = bool(on)
    try:
        yield
    finally:
        _raw.on = before


def _b64(array, dtype) -> str:
    return base64.b64encode(np.ascontiguousarray(array, dtype=dtype).tobytes()).decode("ascii")


def _keep(array, dtype) -> np.ndarray:
    """The raw form: the array exactly as the base64 form would have encoded it."""
    return np.ascontiguousarray(array, dtype=dtype)


def is_raw(preview) -> bool:
    """Whether a preview still holds numpy arrays (built inside `raw_arrays`)."""
    return isinstance(preview, dict) and any(isinstance(preview.get(name), np.ndarray)
                                             for name, _ in PREVIEW_ARRAYS)


def to_base64(preview: dict) -> dict:
    """The base64 form of a preview, whichever form it is in (today's wire format)."""
    if not is_raw(preview):
        return preview
    out = dict(preview)
    for name, dtype in PREVIEW_ARRAYS:
        if isinstance(out.get(name), np.ndarray):
            out[name] = _b64(out[name], dtype)
    return out


# Each array starts on a multiple of this many bytes in the binary body, so the page can
# view it in place as a Float32Array / Uint32Array without copying it.
ALIGN = 16


def binary_layout(preview: dict) -> tuple[list, dict]:
    """
    How a raw preview goes over the binary transport: the arrays in body order, and
    the layout the page needs to read them back (offsets, types, counts, shapes, the
    total length and every field that is not an array).
    """
    arrays, entries, offset = [], [], 0
    for name, dtype in PREVIEW_ARRAYS:
        value = preview.get(name)
        if value is None:
            continue
        arr = np.ascontiguousarray(value, dtype=dtype)
        offset = -(-offset // ALIGN) * ALIGN
        entries.append({"name": name, "dtype": np.dtype(dtype).name, "offset": offset,
                        "count": int(arr.size), "shape": [int(s) for s in arr.shape]})
        arrays.append((offset, arr))
        offset += arr.nbytes
    fields = {k: v for k, v in preview.items() if k not in dict(PREVIEW_ARRAYS)}
    return arrays, {"bytes": offset, "arrays": entries, "fields": fields}


# Flat places with fewer corners inside than this are left as the reduction made them.
FLAT_CORNERS = 200
MOST_FLATS = 24


def _normals(vertices, faces):
    """Each face's normal, as long as twice its area."""
    a = vertices[faces[:, 0]]
    u, v = vertices[faces[:, 1]] - a, vertices[faces[:, 2]] - a
    return np.column_stack([u[:, 1] * v[:, 2] - u[:, 2] * v[:, 1], u[:, 2] * v[:, 0] - u[:, 0] * v[:, 2],
                            u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]])


def _flat_places(vertices, faces) -> list:
    """The planes a good many corners lie in with every face round them, such as a cut face: [(normal, height)]."""
    vertices = np.asarray(vertices, dtype=np.float64)
    size = float(np.ptp(vertices, axis=0).max())
    normal = _normals(vertices, faces)
    area = np.linalg.norm(normal, axis=1)
    at = faces.ravel()
    total = np.bincount(at, np.repeat(area, 3), len(vertices))
    mean = np.column_stack([np.bincount(at, np.repeat(normal[:, k], 3), len(vertices)) for k in range(3)])
    long = np.linalg.norm(mean, axis=1)
    flat = np.flatnonzero((total > 0) & (long >= total * (1 - 1e-6)))
    out = []
    if len(flat) < FLAT_CORNERS:
        return out
    n = mean[flat] / long[flat, None]
    middle = vertices.mean(axis=0)
    high = np.einsum("ij,ij->i", vertices[flat] - middle, n)
    while len(n) >= FLAT_CORNERS and len(out) < MOST_FLATS:
        cell = np.column_stack([np.round(n * 500), np.round(high / (size * 2e-4))]).astype(np.int64)
        _, first, count = np.unique(cell, axis=0, return_index=True, return_counts=True)
        k = int(np.argmax(count))
        one, level = n[first[k]], high[first[k]]
        near = (n @ one > 1 - 1e-5) & (np.abs(high - level) < size * 3e-4)
        if near.sum() < FLAT_CORNERS:
            break
        one = n[near].mean(axis=0)
        one /= np.linalg.norm(one)
        out.append((one, float(np.median((vertices[flat[near]] @ one)))))
        n, high, flat = n[~near], high[~near], flat[~near]
    return out


def _even_flats(vertices, faces, flats):
    """
    The reduced copy with its flat places in even triangles again. Corners inside a flat place cost
    nothing to take away, so they go first, and a cut face comes out as long slivers the model does
    not have. Its outline stays as reduced; a place this cannot be done for stays as it is.
    """
    from engine import cut as CUT

    size = float(np.ptp(vertices, axis=0).max())
    near = size * 2e-5
    for normal, level in flats:
        v = np.asarray(vertices, dtype=np.float64)
        on = np.abs(v @ normal - level) < near
        rows = np.flatnonzero(on[faces].all(axis=1))
        if len(rows) < 8:
            continue
        n = _normals(v, faces[rows])
        t = v[faces[rows]]
        long = np.linalg.norm(t - np.roll(t, -1, axis=1), axis=2).max(axis=1)
        rows = rows[(n @ normal > 0.9 * np.linalg.norm(n, axis=1)) | (np.linalg.norm(n, axis=1) < near * long)]
        if len(rows) < 8:
            continue
        was = float((_normals(v, faces[rows]) @ normal).sum())
        try:
            loops = CUT._loops(faces[rows], on)
            made, corners, _ = CUT._cap_meshed(v, [loop[::-1] for loop in loops], normal)
        except (CUT.CutError, ValueError, IndexError):
            continue
        now = _normals(np.vstack([v, corners]), made) @ normal
        if abs(float(now.sum()) - was) > 1e-4 * abs(was) or len(made) > 8 * len(rows) + 4000:
            continue
        vertices = np.vstack([vertices, corners.astype(np.float32)])
        faces = np.vstack([np.delete(faces, rows, axis=0), made])
    return vertices, faces


def _decimate_block(vertices, faces, uvs, keep):
    """
    One connected block of welded geometry at reduced detail.

    `uvs` is accepted and returned untouched: texture coordinates are carried across
    per face corner once the whole display copy exists, not per vertex here, because
    a welded vertex on a UV seam has no single correct value (see build_mesh_preview).
    """
    reduction = float(np.clip(1.0 - keep, 0.0, 0.99))
    verts32 = np.ascontiguousarray(vertices, dtype=np.float32)
    faces32 = np.ascontiguousarray(faces, dtype=np.int32)

    new_v, new_f = fs.simplify(verts32, faces32, target_reduction=reduction)
    new_v = np.asarray(new_v, dtype=np.float32)
    new_f = np.asarray(new_f, dtype=np.int64)
    if len(faces) >= 20 * FLAT_CORNERS:
        flats = _flat_places(vertices, faces)
        if flats:
            new_v, new_f = _even_flats(new_v, new_f, flats)

    return new_v, new_f, uvs


def _reduce_for_display(vertices, faces, uvs, shell_face_counts, keep):
    """
    Decimate for the viewport, one shell at a time, on continuous welded geometry.
    """
    blocks = [int(c) for c in shell_face_counts] if shell_face_counts else [len(faces)]

    out_v, out_f, out_uv, out_counts, offset, start = [], [], [], [], 0, 0
    for count in blocks:
        block = faces[start:start + count]
        start += count
        if len(block) == 0:
            out_counts.append(0)
            continue

        used = np.unique(block)
        remap = np.zeros(len(vertices), dtype=np.int64)
        remap[used] = np.arange(len(used))
        local_v = vertices[used]
        local_f = remap[block]
        local_uv = uvs[used] if uvs is not None else None

        if len(block) > MIN_SHELL_FACES:
            local_v, local_f, local_uv = _decimate_block(local_v, local_f, local_uv, keep)

        out_v.append(np.asarray(local_v))
        out_f.append(np.asarray(local_f) + offset)
        if local_uv is not None:
            out_uv.append(local_uv)
        out_counts.append(len(local_f))
        offset += len(local_v)

    vertices = np.vstack(out_v) if out_v else np.zeros((0, 3), dtype=np.float32)
    faces = np.vstack(out_f) if out_f else np.zeros((0, 3), dtype=np.int64)
    uvs = np.vstack(out_uv) if out_uv and len(out_uv) == len(out_v) else None
    return vertices, faces, uvs, out_counts


def _display_geometry(mesh, corner_uv, max_faces, shell_face_counts, detail):
    """The display copy of `mesh`, before any paint: everything that depends on the mesh alone."""
    uv = uv_of(mesh, corner_uv)

    # Open edges are a property of the real topology, so they are found on the welded mesh.
    edges = mesh.edges_sorted
    groups = group_rows(edges, require_count=1) if len(edges) else []
    boundary = np.asarray(edges[groups], dtype=np.int64) if len(groups) else np.zeros((0, 2), np.int64)

    total_faces = len(mesh.faces)
    keep = 1.0
    if detail is not None:
        keep = float(np.clip(detail, 0.01, 1.0))
    elif max_faces and total_faces > max_faces:
        keep = max_faces / total_faces

    reduce_now = keep < 1.0 and HAS_FAST_SIMPLIFY and total_faces > MIN_SHELL_FACES
    if reduce_now:
        # Decimate the WELDED, CONTINUOUS geometry first — keeps topology closed with 0 seam tearing
        raw_v = np.asarray(mesh.vertices, dtype=np.float32)
        raw_f = np.asarray(mesh.faces, dtype=np.int64)

        vertices, faces, _, shell_face_counts = _reduce_for_display(
            raw_v, raw_f, None, shell_face_counts, keep)

        # UVs are carried across afterwards, per face corner, then split exactly as
        # the full-detail path does.
        #
        # They used to ride along through the decimation as one UV per welded vertex,
        # picked arbitrarily from the corners meeting there. Any vertex on a UV seam
        # has several, and on a model whose atlas is a mosaic of islands that is most
        # of them — 45% of the vertices of the model this was found on. The display
        # copy came out with the texture shattered across half the surface.
        split_uv = None
        if uv is not None:
            display = trimesh.Trimesh(vertices=np.asarray(vertices, dtype=np.float64),
                                      faces=np.asarray(faces, dtype=np.int64), process=False)
            carried = transfer_fast(mesh, uv, display)
            if carried is not None:
                vertices, faces, split_uv, _ = split_for_gpu(display, carried)

        # The overlay would describe a mesh that is no longer the one on screen.
        boundary = np.zeros((0, 2), np.int64)
    else:
        if uv is None:
            vertices = np.asarray(mesh.vertices)
            faces = np.asarray(mesh.faces)
            split_uv = None
        else:
            vertices, faces, split_uv, vertex_map = split_for_gpu(mesh, uv)
            boundary = vertex_map[boundary] if len(boundary) else boundary

    return {"vertices": vertices, "faces": faces, "split_uv": split_uv, "boundary": boundary,
            "shell_face_counts": shell_face_counts, "reduce_now": reduce_now,
            "open_edges": len(groups), "total_faces": total_faces, "face_map": None}


def display_key(max_faces, shell_face_counts, detail) -> tuple:
    """
    What a display copy depends on besides the mesh and its UVs. A stored copy is
    only ever used again under the same key (see MeshService._show_display).
    """
    return (max_faces, detail, tuple(shell_face_counts) if shell_face_counts else None)


def build_mesh_preview(mesh: trimesh.Trimesh, corner_uv=None, max_faces: int | None = None,
                       shell_face_counts=None, detail: float | None = None, face_slots=None, cache=None) -> dict:
    """
    Serialize mesh geometry to base64 typed arrays for the Three.js client (inside
    `raw_arrays()`, the same arrays as numpy arrays, for the binary transport).

    The mesh Meshwright holds is welded. A GPU vertex buffer cannot be: it needs one
    UV per vertex. Decimation is performed on the welded geometry FIRST to keep topology
    closed and eliminate UV seam tearing artifacts.

    `detail` is the fraction of the model to draw, or None to derive one from
    `max_faces`. What actually happened is reported back under "detail", so the
    interface can say so rather than quietly showing something else.

    `face_slots` is the filament each face is painted with, if the model has been
    prepared for colour printing. It comes back as "paint_slots", one byte per
    display vertex, with vertices on a colour boundary duplicated so the edge is as
    sharp on screen as it will be in plastic. The colours themselves are not sent:
    the palette travels separately, so changing a spool repaints without new geometry.

    `cache` is a dict the caller keeps between calls. Everything up to the paint —
    the decimation, the UVs carried onto it, which real face lies under each display
    face — depends only on the mesh, and on a five-million-face model is most of
    the work. With it, a brush stroke redraws in the time it takes to send the result.
    """
    if face_slots is not None and len(face_slots) != len(mesh.faces):
        face_slots = None
    key = display_key(max_faces, shell_face_counts, detail)
    base = cache.get("base") if cache is not None else None
    if base is None or cache.get("mesh") is not mesh or cache.get("uv") is not corner_uv or cache.get("key") != key:
        base = _display_geometry(mesh, corner_uv, max_faces, shell_face_counts, detail)
        if cache is not None:
            cache.clear()
            cache.update(mesh=mesh, uv=corner_uv, key=key, base=base)
    vertices, faces, split_uv, boundary = base["vertices"], base["faces"], base["split_uv"], base["boundary"]
    shell_face_counts, reduce_now, total_faces = base["shell_face_counts"], base["reduce_now"], base["total_faces"]
    if face_slots is not None and reduce_now:
        # Display faces are not the model's faces any more; each takes the
        # filament of the real face under its centre.
        if base["face_map"] is None:
            shown = np.asarray(vertices, dtype=np.float64)[np.asarray(faces, dtype=np.int64)]
            base["face_map"] = FC.nearest_faces(mesh, shown.mean(axis=1))
        face_slots = np.asarray(face_slots)[base["face_map"]]

    paint_slots = None
    if face_slots is not None:
        # Both paths above keep the display faces in step with `face_slots`, and
        # the split only appends vertices, so open-edge indices stay valid.
        vertices, faces, paint_slots, origin = FC.split_vertices(vertices, faces, face_slots)
        if split_uv is not None:
            split_uv = np.asarray(split_uv)[origin]

    # Base64 text for the bridge, or the arrays themselves for the binary transport.
    enc = _keep if getattr(_raw, "on", False) else _b64
    out = {
        "vertices": enc(vertices, np.float32),
        "faces": enc(faces, np.uint32),
        "boundary_edges": enc(boundary, np.uint32),
        "face_count": len(faces),
        "detail": {
            "reduced": bool(reduce_now),
            "faces_shown": len(faces),
            "faces_total": total_faces,
            "fraction": round(len(faces) / total_faces, 4) if total_faces else 1.0,
            "open_edges_hidden": bool(reduce_now and base["open_edges"] > 0),
        },
    }
    if reduce_now and shell_face_counts:
        out["shell_face_counts"] = [int(c) for c in shell_face_counts]
    if split_uv is not None:
        out["uvs"] = enc(split_uv, np.float32)
    if paint_slots is not None:
        out["paint_slots"] = enc(paint_slots, np.uint8)
    return out
