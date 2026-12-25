"""
Surface smoothing: takes the bumps out of a surface without shrinking it.

An AI-made model often comes out lumpy: a surface that should be smooth is covered in
small ripples and dents, one or two triangles wide. Smoothing evens them out while the
faces, their order and everything stored per face or per face corner (texture
coordinates, colours, paint) stay exactly as they were; only the corners move.

Four things decide how it is done:

  * **No shrinking.** Plain averaging of each corner with its neighbours (Laplacian
    smoothing) pulls every curved surface inwards, so a figure gets thinner with every
    pass. Each pass here is a step in and a slightly larger step back out (Taubin's
    lambda|mu filter, 1995), which removes the ripples and leaves the overall shape.
    What little shrinking is left is then measured and put back: a closed model is
    pushed out along its normals until its volume is what it was; an open one until
    its surface sits, on average, where it sat.
  * **Corners move only across the surface, never along it.** The averaging step is
    projected onto the surface normal. A corner sliding along the surface would drag
    its texture and colour with it; moving across, the picture stays where it was and
    the bump simply flattens under it.
  * **Edges that should stay.** An edge where the faces meet at a sharper angle than
    `sharp_angle_deg`, and the rim of an open border, are lines: a corner on one is
    smoothed only along that line, so a crease stays a crease and a ragged border
    becomes an even one. A corner where several such lines meet or one doubles back, a corner on a
    non-manifold edge or on the rim of a patch turned inside out, and (with
    `keep_borders`) every corner of an open border do not move at all.
  * **No new folds.** Where moving the corners would turn a face over against the faces round
    it, they stay where they were.
  * **Only an area, when one is given.** With `faces`, only the corners of those faces move,
    and not all of them equally: a corner on the area's edge stays where it is, and how much a
    corner is smoothed grows with its distance from that edge (along the surface) until, a
    `FADE` share of the way to the area's middle, it is smoothed in full. So no step shows at
    the edge, and the rest of the model does not move at all. What shrinking is left is put
    back inside the area, in the same proportions.

Written for Meshwright from the published description of the filter (G. Taubin,
"A signal processing approach to fair surface design", SIGGRAPH 1995).
"""
import numpy as np
import scipy.sparse as sp
import trimesh

from engine import i18n

# Taubin's pass band: lambda > 0 smooths, mu < -lambda puts back what it took.
# k_PB = 1/lambda + 1/mu = 0.1, the value the paper recommends.
LAMBDA = 0.5
MU = -0.53
MAX_PASSES = 60
SHARP_ANGLE_DEG = 40.0
# Looking past the bumps for sharp edges (_sharp_edges): ten passes of averaging, and two
# faces 37 degrees apart count for each other a third as much as two that agree. Measured
# 2026-12-24: every crease of a box and both rims of a cylinder kept, and no edge of a sphere
# taken for one under bumps a fifth of a triangle's size high (a few under bumps twice that).
# Averaging more widely (0.35) lost half of a cylinder's rim.
FILTER_PASSES = 10
FILTER_SIGMA = 0.2
# Smoothing an area: how far in from its edge, as a share of the way to the corner furthest
# from that edge, the smoothing reaches full strength. Half: an area painted with one dab of
# the brush is smoothed in full in the inner half of the dab and fades out over the outer half.
FADE = 0.5


def passes_for(strength: float) -> int:
    """How many lambda|mu passes a strength of 0..1 is: 1 at the gentlest, 60 at full."""
    s = min(1.0, max(0.0, float(strength)))
    return max(1, round(s * MAX_PASSES))


def _vertex_normals(v: np.ndarray, f: np.ndarray, corner: sp.csr_matrix) -> np.ndarray:
    """Area-weighted vertex normals of the corners `v` (the faces never change)."""
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n = corner @ fn
    length = np.linalg.norm(n, axis=1)
    length[length == 0] = 1.0
    return n / length[:, None]


def _signed_volume(v: np.ndarray, f: np.ndarray) -> float:
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def _area(v: np.ndarray, f: np.ndarray) -> float:
    return float(np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1).sum() / 2.0)


def _averaging(edges: np.ndarray, count: int) -> sp.csr_matrix:
    """Row i averages the neighbours of corner i along `edges` (a row of zeros for none)."""
    if len(edges) == 0:
        return sp.csr_matrix((count, count))
    rows = np.concatenate([edges[:, 0], edges[:, 1]])
    cols = np.concatenate([edges[:, 1], edges[:, 0]])
    a = sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(count, count))
    deg = np.asarray(a.sum(axis=1)).ravel()
    deg[deg == 0] = 1.0
    return sp.diags(1.0 / deg) @ a


def _sharp_edges(mesh: trimesh.Trimesh, sharp_angle_deg: float) -> np.ndarray:
    """
    The edges where the surface really turns: the angle between the faces on either side
    is more than `sharp_angle_deg`, after the bumps have been looked past.

    On a lumpy surface the angle between two neighbouring triangles says little: the
    lumps themselves tilt them 30 or 40 degrees, and taken at face value nearly every
    edge of a bumpy figure is a crease and nothing gets smoothed. So each face's
    direction is first averaged with its neighbours', each counting less the more it
    differs (a bilateral filter on face normals). Lumps differ a little and average out;
    across a real crease the faces differ a lot and hardly count for each other, so the
    crease is kept.
    """
    pairs = np.asarray(mesh.face_adjacency, dtype=np.int64)
    if len(pairs) == 0:
        return np.zeros((0, 2), dtype=np.int64)
    normals = np.asarray(mesh.face_normals, dtype=np.float64).copy()
    area = np.asarray(mesh.area_faces, dtype=np.float64)
    count = len(normals)
    for _ in range(FILTER_PASSES):
        agree = np.einsum("ij,ij->i", normals[pairs[:, 0]], normals[pairs[:, 1]])
        w = np.exp(-(1.0 - agree) / FILTER_SIGMA)
        rows = np.concatenate([pairs[:, 0], pairs[:, 1]])
        cols = np.concatenate([pairs[:, 1], pairs[:, 0]])
        m = sp.csr_matrix((np.concatenate([w, w]) * area[cols], (rows, cols)), shape=(count, count))
        filtered = normals * area[:, None] + m @ normals
        length = np.linalg.norm(filtered, axis=1)
        length[length == 0] = 1.0
        normals = filtered / length[:, None]
    agree = np.clip(np.einsum("ij,ij->i", normals[pairs[:, 0]], normals[pairs[:, 1]]), -1.0, 1.0)
    sharp = np.arccos(agree) > np.radians(sharp_angle_deg)
    return np.sort(np.asarray(mesh.face_adjacency_edges, dtype=np.int64)[sharp], axis=1)


def _classify(mesh: trimesh.Trimesh, keep_sharp: bool, sharp_angle_deg: float, keep_borders: bool):
    """
    Each corner's kind: 0 free (smoothed across the surface), 1 on a line (smoothed
    along it), 2 held. Returns (kind, line edges, counts for the report).
    """
    n = len(mesh.vertices)
    f = np.asarray(mesh.faces, dtype=np.int64)
    sorted_edges = np.sort(np.stack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]], axis=1).reshape(-1, 2), axis=1)
    unique, inverse, counts = np.unique(sorted_edges, axis=0, return_inverse=True, return_counts=True)
    border = unique[counts == 1]
    nonmanifold = unique[counts > 2]
    # Two faces that disagree about which side is out run along their shared edge the same
    # way. Seen as a crease, the rim of a patch turned inside out is a little loop, and
    # smoothing along it would pull it in: those corners are held, as Repair's to put right.
    directed = np.stack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]], axis=1).reshape(-1, 2)
    forward = np.bincount(inverse.ravel(), weights=directed[:, 0] < directed[:, 1], minlength=len(unique))
    flipped = unique[(counts == 2) & (forward != 1)]

    sharp = np.zeros((0, 2), dtype=np.int64)
    if keep_sharp and len(f) > 1:
        sharp = _sharp_edges(mesh, sharp_angle_deg)

    kind = np.zeros(n, dtype=np.int8)
    used = np.zeros(n, dtype=bool)
    used[f.ravel()] = True
    kind[~used] = 2
    kind[nonmanifold.ravel()] = 2
    kind[flipped.ravel()] = 2

    lines = [sharp]
    if keep_borders:
        kind[border.ravel()] = 2
    else:
        lines.append(border)
    line_edges = np.unique(np.concatenate(lines), axis=0) if any(len(x) for x in lines) else np.zeros((0, 2), np.int64)
    if len(line_edges):
        on_lines = np.bincount(line_edges.ravel(), minlength=n)
        kind[(on_lines == 2) & (kind == 0)] = 1
        kind[(on_lines > 0) & (on_lines != 2)] = 2   # where lines meet, or one ends
        # Where a crease doubles back on itself (its two edges less than 90 degrees apart) the
        # way along it says nothing, and evening it out would throw the corner across the fold.
        v = np.asarray(mesh.vertices, dtype=np.float64)
        way = v[sharp[:, 1]] - v[sharp[:, 0]]
        way /= np.maximum(np.linalg.norm(way, axis=1), 1e-300)[:, None]
        both = np.zeros((n, 3))
        np.add.at(both, sharp[:, 0], way)
        np.add.at(both, sharp[:, 1], -way)
        creases = np.bincount(sharp.ravel(), minlength=n)
        kind[(creases == 2) & (np.einsum("ij,ij->i", both, both) > 2.0)] = 2
        # An edge is only a line between two corners that both follow lines.
        keep = (kind[line_edges[:, 0]] != 0) & (kind[line_edges[:, 1]] != 0)
        line_edges = line_edges[keep]
    return kind, unique, line_edges, {"sharp_edges": len(sharp), "border_edges": len(border),
                                      "nonmanifold_edges": len(nonmanifold), "flipped_edges": len(flipped)}


def area_weights(mesh: trimesh.Trimesh, faces) -> np.ndarray:
    """
    How much of the smoothing each corner gets when only the faces `faces` are smoothed:
    0 outside the area and on its edge (a corner the area shares with a face outside it),
    rising smoothly with the distance from that edge, measured along the area's own edges,
    to 1 at `FADE` of the greatest such distance. An area with no edge (the whole of a
    closed model) is 1 throughout.
    """
    from scipy.sparse import csgraph

    f = np.asarray(mesh.faces, dtype=np.int64)
    v = np.asarray(mesh.vertices, dtype=np.float64)
    inside = np.zeros(len(f), dtype=bool)
    inside[np.asarray(faces, dtype=np.int64)] = True
    weight = np.zeros(len(v))
    touched = np.zeros(len(v), dtype=bool)
    touched[f[inside].ravel()] = True
    edge = np.zeros(len(v), dtype=bool)
    edge[f[~inside].ravel()] = True
    edge &= touched
    if not edge.any():
        weight[touched] = 1.0
        return weight
    pairs = np.unique(np.sort(f[inside][:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1), axis=0)
    length = np.linalg.norm(v[pairs[:, 0]] - v[pairs[:, 1]], axis=1)
    length[length == 0] = 1e-300          # two corners in one place are still neighbours
    graph = sp.csr_matrix((length, (pairs[:, 0], pairs[:, 1])), shape=(len(v), len(v)))
    distance = csgraph.dijkstra(graph, directed=False, indices=np.nonzero(edge)[0], min_only=True)
    distance[~touched | ~np.isfinite(distance)] = 0.0
    reach = FADE * float(distance.max())
    if reach <= 0:
        return weight
    x = np.clip(distance / reach, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)        # smoothstep: no kink where the fade begins or ends


def _folded(v: np.ndarray, f: np.ndarray, corner: sp.csr_matrix) -> np.ndarray:
    """The faces that face away from the faces round them (all that share a corner)."""
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    return np.einsum("ij,ij->i", fn, (corner @ fn)[f].sum(axis=1) - 3 * fn) < 0


def _roughness(v, normals, average, free) -> float:
    """
    How much the corners' heights above or below their neighbours' average differ: their
    spread, not their size, so an evenly curved surface (a ball) reads as none.
    """
    if not free.any():
        return 0.0
    d = average @ v - v
    return float(np.einsum("ij,ij->i", d[free], normals[free]).std())


def smooth_mesh(mesh: trimesh.Trimesh, strength: float = 0.5, keep_sharp: bool = True,
                sharp_angle_deg: float = SHARP_ANGLE_DEG, keep_borders: bool = True, faces=None, log=None):
    """
    The mesh smoothed at `strength` (0..1), and what was done. Faces, their order and
    the number of corners are unchanged; only corner positions move. `faces` (indices)
    smooths only that area, fading out towards its edge (see `area_weights`); None, the
    whole model.

    The report gives how far the surface moved (`max_mm`, `mean_mm`, and `relative_pct`
    of the model's longest side), its volume before and after for a closed model, and
    how bumpy it was before and after (`roughness_before_mm`, `roughness_after_mm`). For
    an area, `area_faces` and `mean_mm` and the roughness are of the area alone.
    """
    log = log or (lambda *a, **k: None)
    v0 = np.asarray(mesh.vertices, dtype=np.float64)
    f = np.asarray(mesh.faces, dtype=np.int64)
    if len(f) == 0:
        raise ValueError(i18n.t("engine.mesh_smooth.empty"))
    count = len(v0)
    passes = passes_for(strength)
    kind, edges, lines, counts = _classify(mesh, keep_sharp, sharp_angle_deg, keep_borders)
    weight = np.ones(count)
    if faces is not None:
        weight = area_weights(mesh, faces)
        kind[weight <= 0] = 2
        if (kind != 2).sum() == 0:
            raise ValueError(i18n.t("engine.mesh_smooth.area_small"))
    free, on_line = kind == 0, kind == 1
    moving = kind != 2

    # Face i's area-weighted normal is added to each of its three corners.
    corner = sp.csr_matrix((np.ones(3 * len(f)), (f.ravel(), np.repeat(np.arange(len(f)), 3))),
                           shape=(count, len(f)))
    everyone = _averaging(edges, count)
    along = _averaging(lines, count)
    # The two neighbours of a corner on a line, for the line's direction there.
    ends = np.full((count, 2), -1, dtype=np.int64)
    if len(lines):
        pairs = np.concatenate([lines, lines[:, ::-1]])
        pairs = pairs[np.argsort(pairs[:, 0], kind="stable")]
        first = np.searchsorted(pairs[:, 0], np.arange(count))
        has = on_line & (first < len(pairs))
        idx = np.nonzero(has)[0]
        ends[idx, 0] = pairs[first[idx], 1]
        ends[idx, 1] = pairs[np.minimum(first[idx] + 1, len(pairs) - 1), 1]

    normals0 = _vertex_normals(v0, f, corner)
    rough_before = _roughness(v0, normals0, everyone, free)
    closed = bool(mesh.is_watertight)
    volume0 = _signed_volume(v0, f) if closed else None
    log(i18n.t("engine.mesh_smooth.log_start", count=passes, passes=passes, free=i18n.number(int(free.sum())),
               line=i18n.number(int(on_line.sum())), held=i18n.number(int((~moving).sum()))))

    v = v0.copy()
    li = np.nonzero(on_line)[0]
    for _ in range(passes):
        for factor in (LAMBDA, MU):
            normals = _vertex_normals(v, f, corner)
            step = np.zeros_like(v)
            d = everyone @ v - v
            step[free] = np.einsum("ij,ij->i", d[free], normals[free])[:, None] * normals[free]
            if len(li):
                d = (along @ v - v)[li]
                t = v[ends[li, 1]] - v[ends[li, 0]]
                tl = np.linalg.norm(t, axis=1)
                tl[tl == 0] = 1.0
                t /= tl[:, None]
                step[li] = d - np.einsum("ij,ij->i", d, t)[:, None] * t
            v += factor * step
    # An area fades out towards its edge by taking each corner only its share of the way. Weighting
    # the passes instead does not fade: half the strength still takes nearly the whole bump out, and
    # the change from bumpy to smooth came within two rings of triangles of the edge.
    v = v0 + weight[:, None] * (v - v0)

    # Put back what shrinking is left, along the normals of the corners that moved. Among
    # uneven triangles a corner can be moved past its neighbours and fold a face over. Where
    # that happened the face's corners go back to where they were, then those of the faces
    # round it, and the rest is done again, until no face is folded that was not before.
    folded0 = _folded(v0, f, corner)
    smoothed = v
    while True:
        v = np.where(moving[:, None], smoothed, v0)
        normals = _vertex_normals(v, f, corner)
        # Each moving corner takes its share of what is put back as it took its share of the
        # smoothing: all alike for the whole model, fading out towards an area's edge.
        w = weight[moving]
        for _ in range(3 if moving.any() else 0):
            if closed and volume0:
                area = _area(v, f)
                if area <= 0:
                    break
                # The share of the surface that can move carries the whole difference.
                share = np.linalg.norm(corner @ np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]),
                                       axis=1) / 6.0
                movable = float((share[moving] * w).sum()) or area
                # Inside out, the volume is negative and the normals point in: the sign of h
                # follows both, so it still pushes the surface back to where it was.
                h = (volume0 - _signed_volume(v, f)) / movable
            else:
                h = -float((w * np.einsum("ij,ij->i", (v - v0)[moving], normals[moving])).sum() / (w * w).sum())
            v[moving] += h * w[:, None] * normals[moving]
            normals = _vertex_normals(v, f, corner)
        new = _folded(v, f, corner) & ~folded0
        if not new.any():
            break
        back = np.zeros(count, dtype=bool)
        back[f[new]] = True
        if not moving[back].any():
            back[f[back[f].any(axis=1)]] = True
        moving[back] = False

    moved = np.linalg.norm(v - v0, axis=1)
    size = float(np.max(np.ptp(v0, axis=0))) or 1.0
    # How far the area moved on average, not diluted by the rest of the model, which did not.
    in_area = weight > 0
    if faces is not None:
        counts["area_faces"] = len(np.unique(np.asarray(faces, dtype=np.int64)))
        counts["area_vertices"] = int(in_area.sum())
    out = mesh.copy()
    out.vertices = v
    volume1 = _signed_volume(v, f) if closed else None
    info = {
        "strength": round(float(strength), 3), "passes": passes,
        "keep_sharp": bool(keep_sharp), "keep_borders": bool(keep_borders),
        "sharp_angle_deg": round(float(sharp_angle_deg), 2),
        "moved_vertices": int((moved > 1e-12).sum()), "held_vertices": int((~moving).sum()),
        "line_vertices": int(on_line.sum()), **counts,
        "max_mm": round(float(moved.max()), 5), "mean_mm": round(float(moved[in_area].mean()), 5),
        "relative_pct": round(100.0 * float(moved.max()) / size, 4),
        "roughness_before_mm": round(rough_before, 6),
        "roughness_after_mm": round(_roughness(v, normals, everyone, free), 6),
        "closed": closed,
        "volume_before": None if volume0 is None else round(abs(volume0), 6),
        "volume_after": None if volume1 is None else round(abs(volume1), 6),
        "volume_change_pct": None if not volume0 else round(100.0 * (abs(volume1) - abs(volume0)) / abs(volume0), 4),
    }
    return out, info
