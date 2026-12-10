"""
Hollow for resin (roadmap 2.7.0, docs/design/HOLLOW.md): the model's inside taken out
down to a wall of a set thickness, with drain holes to let the resin out, plugs to
close them if you like, and how much resin that saves.

A resin printer cures the whole cross-section of every layer, so a solid figure is
mostly resin nobody sees. Hollowed, it keeps a skin a couple of millimetres thick and
uses a fraction of the resin; but the hollow fills with liquid resin as it prints, so
it needs holes to drain, and a hollow open towards the build plate pulls like a
suction cup on every peel.

How (measured in HOLLOW.md §1-3):

1. Points on every triangle no further apart than a quarter of the voxel go into a
   point tree.
2. The voxels holding a point are the shell; the grid's closed-in voxels inside it are
   the inside (`binary_fill_holes`).
3. A rough distance to the surface over the inside (`distance_transform_edt`), made
   exact near the wall level from the point tree.
4. The inner surface is the level set at the wall thickness (marching cubes). It comes
   out closed and facing into the hollow, and is added to the model as it is: the
   model's own faces, uv, colours and filaments are untouched, vertex for vertex.
5. The wall is measured from every inner vertex to the surface; if the thinnest is more
   than 5 % under the wall asked for (a coarse grid on a big model), the level moves in
   by the shortfall and the shell is made again.

Each closed hollow (a cavity) gets drain holes: by default two, at its lowest and its
highest point in the way the model stands now, each drilled straight out through the
nearest wall (so the hole is as short as the wall is thick). One near the build plate
drains it; the second lets air in, so the hollow never pulls like a suction cup. The
holes are a boolean on a float64 mesh (manifold3d), and every face that comes out of it
takes back its own uv, colour and filament through manifold3d's face ids.

Everything here works on plain arrays and knows nothing of the service; lengths are in
the model's units, `unit_mm` says how many millimetres one is.
"""
from __future__ import annotations

import time

import numpy as np

# The wall asked for, in mm: a default and the range offered. 2 mm is the usual
# advice for a hollowed resin model (HOLLOW.md, the card's sources); under 1 mm a
# hollow model is fragile and the wall may not survive washing.
WALL_MM = 2.0
WALL_MIN_MM, WALL_MAX_MM = 1.0, 10.0
# Drain holes: the diameter (mm) by default and the range, and how many a cavity gets.
DRAIN_MM = 3.0
DRAIN_MIN_MM, DRAIN_MAX_MM = 1.5, 10.0
HOLES_PER_CAVITY = 2
# The voxel is a quarter of the wall (0.8 % thin at worst, HOLLOW.md §2.1), but the
# grid is held to about this many cells (about 20 s on the spike's machine).
VOXEL_SHARE = 0.25
MAX_CELLS = 40_000_000
# A cavity smaller than this (mm³) is not made: each would need a hole, and they save
# nothing (HOLLOW.md §3.2).
SPECK_MM3 = 1.0
# The thinnest wall may be this share under the wall asked for (the PRD's acceptance).
WALL_TOLERANCE = 0.05
# A hollow open towards the build plate smaller than this (mm³) is not worth a warning.
CUP_MM3 = 20.0
# A plug is the hole less this gap all round (engine/connectors.py CLEARANCE_MM resin).
PLUG_CLEARANCE_MM = 0.1
# Plugs stand beside the model on the plate, this far from it and from each other (mm).
PLUG_GAP_MM = 3.0
# The segments of a hole's circle: smooth enough at 10 mm, cheap at 1.5 mm.
HOLE_SEGMENTS = 32
CLICK_SLACK_MM = 1.0       # a clicked hole's ray starts this far outside the click


class HollowError(Exception):
    """The model cannot be hollowed (or drilled) as asked; the message says why, in words."""


# ---------------------------------------------------------------------- the shell

def surface_points(vertices, faces, spacing: float) -> np.ndarray:
    """Points on every triangle no further apart than `spacing`, none twice: the corners,
    each edge's points once (an edge is shared by two triangles), and each triangle's
    inside on a barycentric grid (so no triangle is skipped however thin)."""
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    out = [v[np.unique(f)]]
    # Only edges long enough to need points between their ends, each once.
    edges = np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]])
    edges = edges[np.linalg.norm(v[edges[:, 1]] - v[edges[:, 0]], axis=1) > spacing]
    edges.sort(axis=1)
    _, first = np.unique(edges[:, 0] * np.int64(len(v)) + edges[:, 1], return_index=True)
    edges = edges[first]
    a, b = v[edges[:, 0]], v[edges[:, 1]]
    m = np.maximum(1, np.ceil(np.linalg.norm(b - a, axis=1) / spacing).astype(np.int64))
    for k in np.unique(m):
        if k < 2:
            continue                                   # its ends are the corners
        sel = m == k
        t = (np.arange(1, k) / k)[None, :, None]
        out.append((a[sel][:, None] + t * (b[sel] - a[sel])[:, None]).reshape(-1, 3))
    del a, b, edges, m
    tri = v[f]
    edge = np.max(np.linalg.norm(tri - np.roll(tri, 1, axis=1), axis=2), axis=1)
    n = np.maximum(1, np.ceil(edge / spacing).astype(np.int64))
    for k in np.unique(n):
        if k < 3:
            continue                                   # no point strictly inside
        sel = tri[n == k]
        i, j = np.meshgrid(np.arange(1, k), np.arange(1, k), indexing="ij")
        keep = (i + j) <= k - 1
        a_, b_ = i[keep] / k, j[keep] / k
        w = np.stack([a_, b_, 1.0 - a_ - b_], 1)
        # A big triangle on a fine grid can be millions of points: a batch at a time.
        step = max(1, 4_000_000 // max(1, len(w)))
        for s in range(0, len(sel), step):
            out.append(np.einsum("pk,tkd->tpd", w, sel[s:s + step]).reshape(-1, 3))
    return np.concatenate(out)


def voxel_for(extents_mm, wall_mm: float) -> float:
    """The voxel (mm): a quarter of the wall, coarser only to keep the grid to MAX_CELLS."""
    h = float(wall_mm) * VOXEL_SHARE
    box = float(np.prod(np.asarray(extents_mm, dtype=np.float64) + 5 * h))
    if box / h ** 3 > MAX_CELLS:
        h = (box / MAX_CELLS) ** (1.0 / 3.0)
    return h


def _components(faces: np.ndarray, count: int):
    """The connected pieces of a triangle mesh: a label per face, and how many."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    f = np.asarray(faces, dtype=np.int64)
    rows = np.concatenate([f[:, 0], f[:, 1], f[:, 2]])
    cols = np.concatenate([f[:, 1], f[:, 2], f[:, 0]])
    graph = coo_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)), shape=(count, count))
    n, label = connected_components(graph, directed=False)
    return label[f[:, 0]], n


def _signed_volumes(vertices, faces, label, n) -> np.ndarray:
    """The signed volume of each piece (positive when its faces point outwards)."""
    tri = np.asarray(vertices, dtype=np.float64)[np.asarray(faces, dtype=np.int64)]
    each = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])) / 6.0
    return np.bincount(label, weights=each, minlength=n)


def _clean(verts: np.ndarray, faces: np.ndarray):
    """Marching cubes keeps degenerate triangles (so it closes, HOLLOW.md §2.3): merge the
    corners that coincide and drop the triangles that collapse to a line or a point."""
    key = np.round(verts / max(1e-9, float(np.ptp(verts)) * 1e-9)).astype(np.int64)
    _, first, inverse = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inverse = inverse.reshape(-1)
    f = inverse[faces]
    keep = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])
    f = f[keep]
    used = np.unique(f)
    remap = np.full(len(first), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return verts[first][used], remap[f]


def plan(vertices, faces, *, wall_mm: float = WALL_MM, unit_mm: float = 1.0, voxel_mm: float = 0.0,
         progress=None, _buried=None) -> dict:
    """
    The inner shell for a wall `wall_mm` thick, and what it saves, without changing
    anything. Returns {inner_vertices, inner_faces (numbered from 0), cavities: [{volume_mm3,
    low, high (points, model units), faces: (start, stop) into inner_faces}], wall: {min_mm,
    p01_mm, mean_mm}, solid_mm3, cavity_mm3, voxel_mm, relevelled, cups: [{volume_mm3,
    point}], buried: indices of the faces of parts wholly inside another (they would lie
    loose in the hollow: the caller takes them out), buried_parts: how many, seconds}.
    No cavity (the model is nowhere thicker than two walls) is an answer, not an error:
    cavities is empty. A model with a
    closed space inside it already (a part facing inwards) is refused in words.
    """
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from skimage.measure import marching_cubes

    began = time.perf_counter()
    say = progress or (lambda *_: None)
    unit = float(unit_mm)
    wall = float(wall_mm)
    if not (WALL_MIN_MM <= wall <= WALL_MAX_MM):
        raise HollowError(f"Choose a wall from {WALL_MIN_MM:g} to {WALL_MAX_MM:g} mm thick.")
    v = np.asarray(vertices, dtype=np.float64) * unit
    f = np.asarray(faces, dtype=np.int64)
    if not len(f):
        raise HollowError("There is no model to hollow.")
    lo_mm, hi_mm = v.min(axis=0), v.max(axis=0)
    h = float(voxel_mm) or voxel_for(hi_mm - lo_mm, wall)
    part, parts = _components(f, len(v)) if _buried is None else (None, 1)

    say("Finding the surface")
    pts = surface_points(v, f, h * 0.25)
    tree = cKDTree(pts, balanced_tree=False, compact_nodes=False)

    lo = lo_mm - 2 * h
    dims = np.ceil((hi_mm - lo_mm) / h).astype(np.int64) + 5
    idx = np.floor((pts - lo) / h).astype(np.int32)
    shell = np.zeros(dims, dtype=bool)
    shell[idx[:, 0], idx[:, 1], idx[:, 2]] = True
    del idx
    solid = ndimage.binary_fill_holes(shell)
    inside = solid & ~shell
    if not inside.any():
        raise HollowError("This model is not a closed solid, so it has no inside to hollow. Press Repair first.")
    if parts > 1:
        # A part with no corner near the outside is buried in another (an eye inside a
        # head): left in, it would lie loose in the hollow. Planned without it.
        near_out = ndimage.binary_dilation(~solid, iterations=2)
        cell = np.clip(np.floor((v - lo) / h).astype(np.int64), 0, dims - 1)
        open_vertex = near_out[cell[:, 0], cell[:, 1], cell[:, 2]]
        seen = np.ones(parts, dtype=bool)              # loose vertices (no faces) are no part
        seen[part] = False
        seen[part[open_vertex[f].any(axis=1)]] = True
        inward = _signed_volumes(v, f, part, parts) < -SPECK_MM3
        if (inward & ~seen).any():
            raise HollowError("This model is hollow inside already: it has a closed space within it. Rather than "
                              "hollowing it again, press Add a drain hole and click on the model to let the resin "
                              "out of that space.")
        if (inward & seen).any():
            raise HollowError("Part of this model is inside out (its faces point inwards), so its inside cannot be "
                              "found. Press Repair first, then hollow it.")
        if not seen.all():
            buried = np.nonzero(~seen[part])[0]
            del shell, solid, inside, near_out, tree, pts
            out = plan(vertices, np.delete(f, buried, axis=0), wall_mm=wall, unit_mm=unit, voxel_mm=h,
                       progress=progress, _buried=buried)
            out["buried_parts"] = int(np.count_nonzero(~seen))
            return out

    # A hollow open towards the plate (the lowest layer of the model and below) that
    # the model closes in: it pulls like a suction cup on every peel.
    floor_k = int(np.floor((lo_mm[2] - lo[2]) / h))
    plate = np.zeros_like(solid)
    plate[:, :, :floor_k + 1] = True
    cupped = ndimage.binary_fill_holes(solid | plate) & ~solid & ~plate
    cups = []
    if cupped.any():
        lab, n = ndimage.label(cupped)
        sizes = ndimage.sum_labels(cupped, lab, index=np.arange(1, n + 1)) * h ** 3
        for k in np.nonzero(sizes >= CUP_MM3)[0]:
            mine = lab == k + 1
            where = np.argwhere(mine)
            top = where[np.argmax(where[:, 2])]
            # The surface's own cells straddle it: half of those round the hollow are air.
            rim = int(np.count_nonzero(ndimage.binary_dilation(mine) & shell))
            cups.append({"volume_mm3": round(float(sizes[k] + 0.5 * rim * h ** 3), 1),
                         "point": ((lo + (top + 0.5) * h) / unit).tolist()})
    del plate, cupped

    say("Measuring the inside")
    field = ndimage.distance_transform_edt(inside).astype(np.float32) * np.float32(h)
    del shell
    band = inside & (np.abs(field - wall) < 3 * h)
    bi = np.nonzero(band)
    del band
    centres = lo + (np.stack(bi, 1) + 0.5) * h
    d, _ = tree.query(centres, workers=-1)
    field[bi] = d.astype(np.float32)
    del centres, d, bi

    def shell_at(level):
        if float(field.max()) <= level:
            return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
        verts, tris, _, _ = marching_cubes(field, level=level, spacing=(h, h, h), allow_degenerate=True)
        verts = verts.astype(np.float64) + lo + 0.5 * h
        return _clean(verts, tris.astype(np.int64))

    say("Making the inner wall")
    level = wall
    iv, itri = shell_at(level)
    relevelled = False
    measured = tree.query(iv, workers=-1)[0] if len(iv) else np.zeros(0)
    if len(iv) and measured.min() < wall * (1 - WALL_TOLERANCE):
        level = wall + 1.1 * (wall - float(measured.min()))
        iv, itri = shell_at(level)
        measured = tree.query(iv, workers=-1)[0] if len(iv) else np.zeros(0)
        relevelled = True
    solid_mm3 = float(np.einsum("ij,ij->i", v[f[:, 0]], np.cross(v[f[:, 1]], v[f[:, 2]])).sum() / 6.0)

    cavities = []
    kept_faces = []
    kept_verts = []
    if len(itri):
        label, n = _components(itri, len(iv))
        vol = -_signed_volumes(iv, itri, label, n)                  # faces point into the hollow
        order = np.argsort(-vol)
        offset = 0
        faces_so_far = 0
        for k in order:
            if vol[k] < SPECK_MM3:
                continue
            sel = itri[label == k]
            used = np.unique(sel)
            remap = np.full(len(iv), -1, dtype=np.int64)
            remap[used] = np.arange(len(used)) + offset
            pts_k = iv[used]
            cavities.append({
                "volume_mm3": round(float(vol[k]), 1),
                "low": (pts_k[np.argmin(pts_k[:, 2])] / unit).tolist(),
                "high": (pts_k[np.argmax(pts_k[:, 2])] / unit).tolist(),
                "faces": (faces_so_far, faces_so_far + len(sel)),
            })
            faces_so_far += len(sel)
            kept_verts.append(pts_k)
            kept_faces.append(remap[sel])
            offset += len(used)
    inner_v = np.concatenate(kept_verts) if kept_verts else np.zeros((0, 3))
    inner_f = np.concatenate(kept_faces) if kept_faces else np.zeros((0, 3), dtype=np.int64)
    wall_at = tree.query(inner_v, workers=-1)[0] if len(inner_v) else np.zeros(0)
    cavity_mm3 = float(sum(c["volume_mm3"] for c in cavities))
    return {
        "inner_vertices": inner_v / unit, "inner_faces": inner_f, "cavities": cavities,
        "wall": {"asked_mm": wall,
                 "min_mm": round(float(wall_at.min()), 3) if len(wall_at) else None,
                 "p01_mm": round(float(np.percentile(wall_at, 1)), 3) if len(wall_at) else None,
                 "mean_mm": round(float(wall_at.mean()), 3) if len(wall_at) else None},
        "solid_mm3": round(abs(solid_mm3), 1), "cavity_mm3": round(cavity_mm3, 1),
        "voxel_mm": round(h, 4), "relevelled": relevelled, "level_mm": round(level, 4),
        "cups": cups, "buried": np.zeros(0, dtype=np.int64) if _buried is None else np.asarray(_buried),
        "buried_parts": 0,
        "seconds": round(time.perf_counter() - began, 2),
    }


# ---------------------------------------------------------------------- drain holes

def drain_points(plan_out: dict, holes_per_cavity: int = HOLES_PER_CAVITY) -> list:
    """Where the holes go, automatically: each cavity's lowest point (near the plate, to
    drain), and with two, its highest too (to let air in). [{cavity, point, kind}]."""
    out = []
    for i, c in enumerate(plan_out.get("cavities") or []):
        out.append({"cavity": i, "point": list(c["low"]), "kind": "low"})
        if int(holes_per_cavity) >= 2:
            out.append({"cavity": i, "point": list(c["high"]), "kind": "high"})
    return out


def drill(vertices, faces, holes, *, unit_mm: float = 1.0, drain_mm: float = DRAIN_MM,
          outer_faces: int | None = None, face_values: dict | None = None, corner_uv=None) -> dict:
    """
    Drill drain holes through the model (the inner shell already joined to it). Each hole
    is {point, way} in model units: `point` on (or in) the hollow, `way` the unit
    direction out through the wall; the hole runs from a little inside the hollow to a
    little outside the model. `outer_faces`: the first this many faces are the model's
    own surface (the holes are judged against it). `face_values` {name: array per face}
    and `corner_uv` (F, 3, 2) are carried over to the faces that come out.

    Returns {vertices, faces, face_values, corner_uv, holes: [{point, way, depth_mm}]}.
    """
    import manifold3d as M
    from scipy.spatial import cKDTree

    unit = float(unit_mm)
    r = float(drain_mm) / 2.0 / unit
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    n_outer = len(f) if outer_faces is None else int(outer_faces)
    if not holes:
        return {"vertices": v, "faces": f, "face_values": dict(face_values or {}), "corner_uv": corner_uv,
                "holes": []}
    # Fresh, writable copies: the binding refuses a read-only array (a committed mesh's).
    # Each face numbered as it comes in: the solid sorts its triangles when it is built, so
    # only these numbers lead back to the faces we were given.
    solid = M.Manifold(M.Mesh64(vert_properties=np.array(v, dtype=np.float64, order="C"),
                                tri_verts=np.array(f, dtype=np.uint64, order="C"),
                                face_id=np.arange(len(f), dtype=np.uint64)))
    if solid.status() != M.Error.NoError or solid.num_tri() == 0:
        raise HollowError("The hollowed model is not a clean closed solid, so the drain holes cannot be cut. "
                          "Press Repair, then hollow again.")

    # The model's own surface, as dense points, to find how far out each hole must go.
    outer_pts = surface_points(v, f[:n_outer], r / 2)
    outer = cKDTree(outer_pts)
    tools = None
    made = []
    inner = None
    for hole in holes:
        p = np.asarray(hole["point"], dtype=np.float64)
        way = hole.get("way")
        if way is None:
            dist, k = outer.query(p)
            way = outer_pts[k] - p
            if float(np.linalg.norm(way)) < 1e-12:
                continue
            depth = float(dist)
        else:
            depth = float(hole.get("depth") or 0.0)
        way = np.asarray(way, dtype=np.float64)
        way = way / max(1e-12, float(np.linalg.norm(way)))
        if depth <= 0:
            # From a point on the outside, inwards: as deep as the wall there, found from
            # the hollow's own surface (the faces after the model's).
            if len(f) <= n_outer:
                raise HollowError("This model has no hollow to drain. Hollow it first.")
            if inner is None:
                inner = cKDTree(surface_points(v, f[n_outer:], r / 2))
            depth = float(inner.query(p)[0])
        # From a little inside the hollow to a little outside the model, wide enough
        # that the slope of a curved wall does not leave a lip.
        start = p - way * (r + 0.5 / unit)
        length = depth + r + 0.5 / unit + max(r, 1.0 / unit)
        cyl = M.Manifold.cylinder(length, r, r, HOLE_SEGMENTS)
        # The cylinder stands on z = 0 along +z: turned to `way`, moved to `start`.
        z = np.array([0.0, 0.0, 1.0])
        axis = np.cross(z, way)
        s, c = float(np.linalg.norm(axis)), float(np.dot(z, way))
        if s < 1e-12:
            rot = np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
        else:
            k_ = axis / s
            K = np.array([[0, -k_[2], k_[1]], [k_[2], 0, -k_[0]], [-k_[1], k_[0], 0]])
            rot = np.eye(3) + s * K + (1 - c) * K @ K
        affine = np.hstack([rot, start.reshape(3, 1)])
        cyl = cyl.transform(affine.tolist())
        tools = cyl if tools is None else tools + cyl
        made.append({"point": p.tolist(), "way": way.tolist(), "depth_mm": round(depth * unit, 3)})
    if tools is None:
        return {"vertices": v, "faces": f, "face_values": dict(face_values or {}), "corner_uv": corner_uv,
                "holes": []}
    tools = tools.as_original()
    tool_id = tools.original_id()
    result = solid - tools
    if result.status() != M.Error.NoError or result.num_tri() == 0:
        raise HollowError("The drain holes could not be cut. Try a smaller hole, or Repair the model first.")
    mesh = result.to_mesh64()
    nv = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    nf = np.asarray(mesh.tri_verts, dtype=np.int64)
    face_id = np.asarray(mesh.face_id, dtype=np.int64)
    run_id = np.asarray(mesh.run_original_id, dtype=np.int64)
    run_at = np.asarray(mesh.run_index, dtype=np.int64) // 3
    source = np.full(len(nf), -1, dtype=np.int64)
    for k, rid in enumerate(run_id):
        if rid != tool_id:
            source[run_at[k]:run_at[k + 1]] = face_id[run_at[k]:run_at[k + 1]]
    # The hole's walls take the values of the model's face they were cut from: the
    # nearest face of the model to each.
    new = np.nonzero(source < 0)[0]
    if len(new):
        centres = v[f].mean(axis=1)
        _, near = cKDTree(centres).query(nv[nf[new]].mean(axis=1))
        source[new] = near
    values = {name: np.asarray(arr)[source] for name, arr in (face_values or {}).items()}
    uv = None
    if corner_uv is not None:
        uv_in = np.asarray(corner_uv, dtype=np.float64)
        uv = _carry_uv(v, f, uv_in, nv, nf, source, keep_flat=new)
    return {"vertices": nv, "faces": nf, "face_values": values, "corner_uv": uv, "holes": made}


def _carry_uv(v, f, uv, nv, nf, source, keep_flat):
    """Each new face's corner uv, from the face it came from: the corners placed by their
    barycentric position in that face (a face cut in two keeps its texture exactly). A
    hole's wall takes its source face's centre uv on all three corners."""
    src = f[source]
    a, b, c = v[src[:, 0]], v[src[:, 1]], v[src[:, 2]]
    out = np.empty((len(nf), 3, 2), dtype=np.float64)
    e0, e1 = b - a, c - a
    d00 = np.einsum("ij,ij->i", e0, e0)
    d01 = np.einsum("ij,ij->i", e0, e1)
    d11 = np.einsum("ij,ij->i", e1, e1)
    den = d00 * d11 - d01 * d01
    den = np.where(np.abs(den) < 1e-30, 1.0, den)
    for corner in range(3):
        p = nv[nf[:, corner]]
        e2 = p - a
        d20 = np.einsum("ij,ij->i", e2, e0)
        d21 = np.einsum("ij,ij->i", e2, e1)
        bv = (d11 * d20 - d01 * d21) / den
        bw = (d00 * d21 - d01 * d20) / den
        bu = 1.0 - bv - bw
        u = uv[source]
        out[:, corner] = bu[:, None] * u[:, 0] + bv[:, None] * u[:, 1] + bw[:, None] * u[:, 2]
    if len(keep_flat):
        centre = uv[source[keep_flat]].mean(axis=1)
        out[keep_flat] = centre[:, None, :]
    return out


def drain_at(vertices, faces, point, normal, *, unit_mm: float = 1.0) -> dict:
    """
    A drain hole where a person clicked: `point` on the model's outside, `normal` the
    outward normal there. A ray goes in along -normal to where the wall ends; behind it
    must be a closed hollow (rays from there, every way, meet the model), not the
    outside of a thin part. Returns the hole for `drill`: {point (on the hollow's
    surface), way (out), depth}. Refused in words when there is no hollow behind it.
    """
    import trimesh

    unit = float(unit_mm)
    n = np.asarray(normal, dtype=np.float64)
    p = np.asarray(point, dtype=np.float64)
    if n.shape != (3,) or p.shape != (3,) or not np.all(np.isfinite(n)) or not np.all(np.isfinite(p)) \
            or float(np.linalg.norm(n)) < 1e-9:
        raise HollowError("Click on the model's surface to place a drain hole.")
    n = n / float(np.linalg.norm(n))
    mesh = trimesh.Trimesh(np.asarray(vertices, dtype=np.float64), np.asarray(faces, dtype=np.int64), process=False)
    step = max(1e-4, float(mesh.scale) * 1e-5)
    nothing = HollowError("There is no hollow behind that spot. Click on the model where it is hollow inside "
                          "(Hollow it first).")
    # From a little outside, inwards: the first surface met is the outside (where the click
    # really is: on a big model the view shows a lighter copy, a hair off the real surface),
    # the next the hollow's own.
    start = p + n * (CLICK_SLACK_MM / unit)
    where, _, _ = mesh.ray.intersects_location([start], [-n], multiple_hits=True)
    if len(where) < 2:
        raise nothing
    where = np.asarray(where, dtype=np.float64)
    along = (where - start) @ (-n)
    where, along = where[np.argsort(along)], np.sort(along)
    keep = np.concatenate([[True], np.diff(along) > step])    # the same face met twice at an edge
    where = where[keep]
    if len(where) < 2:
        raise nothing
    p, hit = where[0], where[1]
    depth = float(np.linalg.norm(hit - p))
    if depth * unit > WALL_MAX_MM * 2:
        raise HollowError(f"The model is more than {WALL_MAX_MM * 2:g} mm thick there, too thick for a drain hole "
                          "(or solid there). Click where the wall is thinner, over the hollow.")
    # Behind the wall: a closed hollow meets the model whichever way a ray goes.
    probe = hit - n * max(step * 10, 0.05 / unit)
    ways = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1],
                     [1, 1, 1], [1, 1, -1], [1, -1, 1], [1, -1, -1], [-1, 1, 1], [-1, 1, -1],
                     [-1, -1, 1], [-1, -1, -1]], dtype=np.float64)
    ways /= np.linalg.norm(ways, axis=1, keepdims=True)
    met = mesh.ray.intersects_any(np.repeat(probe[None], len(ways), axis=0), ways)
    if int(np.count_nonzero(met)) < len(ways) - 2:
        raise nothing
    return {"point": hit.tolist(), "way": n.tolist(), "depth": depth}


# ---------------------------------------------------------------------- plugs

def plugs(holes, *, unit_mm: float = 1.0, drain_mm: float = DRAIN_MM, bounds=None) -> tuple:
    """
    One plug per hole: a cylinder the hole's size less PLUG_CLEARANCE_MM all round and as
    long as the hole is deep, standing on the plate beside the model (`bounds` its
    [[min], [max]] in model units), in a row along its +x side. Returns (vertices,
    faces) in model units, the plugs as separate closed pieces.
    """
    import trimesh

    unit = float(unit_mm)
    r = (float(drain_mm) / 2.0 - PLUG_CLEARANCE_MM) / unit
    if r <= 0 or not holes:
        return np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64)
    lo, hi = np.asarray(bounds, dtype=np.float64)
    gap = PLUG_GAP_MM / unit
    verts, faces, count = [], [], 0
    for i, hole in enumerate(holes):
        depth = max(float(hole.get("depth_mm") or 0.0), 1.0) / unit
        c = trimesh.creation.cylinder(radius=r, height=depth, sections=HOLE_SEGMENTS)
        x = hi[0] + gap + r + i * (2 * r + gap)
        cv = np.asarray(c.vertices) + np.array([x, (lo[1] + hi[1]) / 2.0, lo[2] + depth / 2.0])
        verts.append(cv)
        faces.append(np.asarray(c.faces) + count)
        count += len(cv)
    return np.concatenate(verts), np.concatenate(faces)


# ---------------------------------------------------------------------- words

def saved_words(plan_out: dict, *, price_per_litre: float = 0.0) -> dict:
    """What hollowing saves, in ml (and money when a price is set): {solid_ml, hollow_ml,
    saved_ml, saved_share, saved_cost}. Volumes of the model alone, before supports."""
    solid = float(plan_out["solid_mm3"]) / 1000.0
    saved = float(plan_out["cavity_mm3"]) / 1000.0
    out = {"solid_ml": round(solid, 1), "hollow_ml": round(max(0.0, solid - saved), 1),
           "saved_ml": round(saved, 1), "saved_share": round(saved / solid, 3) if solid > 0 else 0.0,
           "saved_cost": round(saved / 1000.0 * float(price_per_litre), 2) if price_per_litre else None}
    return out


def cup_warning(cups) -> str:
    """The sentence for hollows open towards the plate, or ''."""
    if not cups:
        return ""
    biggest = max(float(c["volume_mm3"]) for c in cups)
    where = "one place" if len(cups) == 1 else f"{len(cups)} places"
    return (f"The model is hollow underneath, open towards the build plate, in {where} (the biggest "
            f"{biggest / 1000.0:.1f} ml). On a resin printer that pulls like a suction cup each time a layer peels "
            "and can tear the print off. Stand it another way up (Stand for printing), or add a drain hole into "
            "that hollow to let the air in.")


def thin_note(plan_out: dict) -> str:
    """Said when the model has no room for a hollow at this wall, or ''."""
    if plan_out["cavities"]:
        return ""
    return (f"The model is nowhere thicker than two {plan_out['wall']['asked_mm']:g} mm walls, so there is nothing "
            "to hollow (or it is hollow already). Try a thinner wall, or print it solid.")
