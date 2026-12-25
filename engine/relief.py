"""
Raised and carved details on a model's surface, and colours that follow them.

A letter standing up from a figure's belly, a groove round a medallion, a ridge of
ornament: each is a patch of surface that stands above or sinks below the surface
round it, usually with a steep side. Both are judged against the surface as it would
be without the details: the face centres and normals smoothed over a radius a dozen
triangles wide. A gently curved body is never steep against itself, and is level
with itself, while a letter's side is steep and its top stands up.

`analyse` sorts the faces into sides ("walls": steep) and tops (the rest), and the
tops into up, level and down. Pieces are tops of one level joined by their edges; a
wall goes with the detail it bounds, not with the body round it, so a raised
letter's sides belong to the letter and a groove's sides to its floor. Every piece
is then measured against the piece next to it that it stands on or is cut into,
which tells raised from carved, also for a detail inside a detail.

`fix_strays` repaints the small patches of a colour that a texture's edge leaves
across a detail's edge: purple teeth up the side of a grey letter, grey teeth out on
the flat purple. A small patch on a top takes the colour round it on that top (the
"same plane"), never the colour over the edge; a side takes its detail's colour.

Everything here works on face indices and the mesh's own face adjacency. Nothing
moves, so the colours stay with the triangles they are on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import sparse
from scipy.sparse import csgraph
from scipy.spatial import cKDTree

from engine import i18n

STEEP_DEG = 40.0        # a face this far off the smoothed surface is a detail's side
RADIUS_EDGES = 12.0     # smoothing radius, in median edge lengths
NEIGHBOURS = 48         # sample faces within that radius, on average
LEVEL_EDGES = 0.5       # a top this far (in median edges) above or below the smoothed surface is up or down
STEP_EDGES = 0.5        # a detail stands at least this far above or below the piece it is on
CHUNK = 200_000         # faces per nearest-neighbour query, to keep memory flat on 5M faces
LARGEST_SHARE = 0.10   # a piece over this share of the surface is a part of the figure, not a detail on it
REACH_EDGES = 6.0       # a colour edge moves at most about this far (in median edges) to reach a crease
CREASE_FROM_DEG, CREASE_FULL_DEG = 10.0, 35.0   # a fold between two faces counts as a crease from..., fully at...
CREASE_IN, CREASE_OUT = 0.05, 0.30              # what a colour edge costs along a crease folding in / out (flat: 1)
SIDE_COST = 0.10        # a steep side changes colour for this share of what a top pays
KEEP_SHARE = 0.75       # a detail keeps at least this share of a colour of its own
CAPACITY = 200          # whole-number scale of the costs for the flow solver


@dataclass
class Relief:
    """The pieces of a surface. Per face: `segment`, `wall`, `side`. Per piece: the rest."""
    segment: np.ndarray     # (F,) int32: the piece each face belongs to; sides go with their detail
    wall: np.ndarray        # (F,) bool: steep against the smoothed surface
    side: np.ndarray        # (F,) int32: for a wall, a top face of the detail it bounds; -1 for a top
    kind: np.ndarray        # (P,) int8: 1 raised, -1 carved, 0 neither (the body, a slope)
    parent: np.ndarray      # (P,) int32: the piece it stands on or is cut into, -1 for none
    faces: np.ndarray       # (P,) int64: faces in the piece, sides included
    area: np.ndarray        # (P,) float64: its area, sides included
    step: np.ndarray        # (P,) float64: signed height over its parent, in model units
    edge: float             # median edge length, model units
    steep_deg: float

    @property
    def count(self) -> int:
        return len(self.kind)


def _components(count: int, a: np.ndarray, b: np.ndarray) -> tuple[int, np.ndarray]:
    graph = sparse.coo_matrix((np.ones(len(a), dtype=np.int8), (a, b)), shape=(count, count))
    return csgraph.connected_components(graph, directed=False)


def _compact(labels: np.ndarray, keep: np.ndarray) -> tuple[int, np.ndarray]:
    """`labels` renumbered 0.. over the faces in `keep`, -1 elsewhere."""
    out = np.full(len(labels), -1, dtype=np.int64)
    if not keep.any():
        return 0, out
    used, inverse = np.unique(labels[keep], return_inverse=True)
    out[keep] = inverse.ravel()
    return len(used), out


def _first_per(group: np.ndarray, *order_keys) -> np.ndarray:
    """Positions of the first row of each `group` value after sorting by group then `order_keys`."""
    order = np.lexsort(tuple(reversed(order_keys)) + (group,)) if order_keys else np.argsort(group, kind="stable")
    g = group[order]
    lead = np.r_[True, g[1:] != g[:-1]] if len(g) else np.zeros(0, dtype=bool)
    return order[lead]


def median_edge(vertices: np.ndarray, faces: np.ndarray) -> float:
    pick = faces if len(faces) <= 200_000 else faces[np.linspace(0, len(faces) - 1, 200_000).astype(np.int64)]
    lengths = np.linalg.norm(vertices[pick[:, 0]] - vertices[pick[:, 1]], axis=1)
    lengths = lengths[lengths > 0]
    return float(np.median(lengths)) if len(lengths) else 0.0


def smoothed(centres: np.ndarray, normals: np.ndarray, areas: np.ndarray, radius: float,
             tolerance: float = 0.0, steep_deg: float = STEEP_DEG, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """
    The surface without its small details, read at every face: (normal, height), where
    height is how far the face stands above (+) or below (-) that surface along its normal.

    A sample of faces is averaged over `radius`, each with only the samples facing the
    same side, so the two sides of a thin tongue never cancel; every face then reads the
    samples nearest it. With `tolerance`, the average is taken again without the samples
    standing further than that off the first one, or steep against it: where ornament
    covers much of a belly, a plain average floats over the belly, and the plain belly
    between the ornaments would read as carved.
    """
    count = len(centres)
    valid = np.flatnonzero(np.isfinite(areas) & (areas > 0))
    total = float(areas[valid].sum())
    if count == 0 or len(valid) == 0 or total <= 0 or radius <= 0:
        return normals.astype(np.float32), np.zeros(count, dtype=np.float32)
    want = int(NEIGHBOURS * total / (math.pi * radius * radius))
    size = int(min(len(valid), max(min(len(valid), 2000), want)))
    if size < len(valid):
        rng = np.random.default_rng(seed)
        pick = np.sort(rng.choice(valid, size=size, replace=False, p=areas[valid] / total))
    else:
        pick = valid
    sc, sn = centres[pick].astype(np.float64), normals[pick].astype(np.float64)
    tree = cKDTree(sc)
    pairs = tree.query_pairs(radius, output_type="ndarray")
    i, j = pairs[:, 0], pairs[:, 1]
    del pairs
    d2 = np.einsum("ij,ij->i", sc[i] - sc[j], sc[i] - sc[j])
    w_near = np.exp(-2.0 * d2 / (radius * radius)) * (np.einsum("ij,ij->i", sn[i], sn[j]) > 0)
    del d2
    trust = np.ones(size)
    cos_steep = math.cos(math.radians(steep_deg))
    for rounds in range(3 if tolerance > 0 else 1):
        # Each sample's own weight counts too, unless it is not trusted and others are near.
        s_weight = trust.copy()
        s_normal, s_point = sn * trust[:, None], sc * trust[:, None]
        wi, wj = w_near * trust[j], w_near * trust[i]               # i hears j, j hears i
        s_weight += np.bincount(i, weights=wi, minlength=size) + np.bincount(j, weights=wj, minlength=size)
        for k in range(3):
            s_normal[:, k] += np.bincount(i, weights=sn[j, k] * wi, minlength=size)
            s_normal[:, k] += np.bincount(j, weights=sn[i, k] * wj, minlength=size)
            s_point[:, k] += np.bincount(i, weights=sc[j, k] * wi, minlength=size)
            s_point[:, k] += np.bincount(j, weights=sc[i, k] * wj, minlength=size)
        lonely = s_weight <= 0
        s_normal[lonely], s_point[lonely], s_weight[lonely] = sn[lonely], sc[lonely], 1.0
        s_normal /= np.linalg.norm(s_normal, axis=1, keepdims=True) + 1e-30
        s_point /= s_weight[:, None]
        if rounds == 2 or tolerance <= 0:
            break
        off = np.abs(np.einsum("ij,ij->i", sc - s_point, s_normal))
        trust = ((off <= tolerance) & (np.einsum("ij,ij->i", sn, s_normal) >= cos_steep)).astype(np.float64)
    # An average of points sits inside any curved surface, so a plain ball would stand
    # "up" all over. What the trusted samples round each one read is that curvature and
    # nothing else; it is taken off every height.
    own = np.einsum("ij,ij->i", sc - s_point, s_normal)
    wi, wj = w_near * trust[j], w_near * trust[i]
    bias_w = trust + np.bincount(i, weights=wi, minlength=size) + np.bincount(j, weights=wj, minlength=size)
    bias = (own * trust + np.bincount(i, weights=own[j] * wi, minlength=size)
            + np.bincount(j, weights=own[i] * wj, minlength=size))
    bias = np.where(bias_w > 0, bias / np.maximum(bias_w, 1e-30), 0.0)
    del i, j, w_near, wi, wj, bias_w, own
    out_n = np.empty((count, 3), dtype=np.float32)
    out_h = np.empty(count, dtype=np.float32)
    k = min(8, size)
    for start in range(0, count, CHUNK):
        stop = min(count, start + CHUNK)
        dist, idx = tree.query(centres[start:stop], k=k, workers=-1)
        dist, idx = dist.reshape(stop - start, k), idx.reshape(stop - start, k)
        near_n = s_normal[idx]                                          # (n, k, 3)
        mine = normals[start:stop]
        w = np.clip(np.einsum("ijk,ik->ij", near_n, mine), 0, None) / (dist + 1e-6 * radius)
        # Only samples facing the other way near (the far side of a thin cape or ear):
        # this face is read as its own surface, level with itself.
        lost = ~(w.sum(1) > 0)
        w[lost] = 1.0
        w /= w.sum(1, keepdims=True)
        n = np.einsum("ij,ijk->ik", w, near_n)
        n[lost] = mine[lost]
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-30
        p = np.einsum("ij,ijk->ik", w, s_point[idx])
        h = np.einsum("ij,ij->i", centres[start:stop] - p, n) - np.einsum("ij,ij->i", w, bias[idx])
        h[lost] = 0.0
        out_n[start:stop] = n
        out_h[start:stop] = h
    return out_n, out_h


def _face_data(vertices, faces):
    """Centres, unit normals and areas, a chunk at a time (no (F, 3, 3) copy of the corners)."""
    count = len(faces)
    centres = np.empty((count, 3), dtype=np.float64)
    normals = np.empty((count, 3), dtype=np.float64)
    areas = np.empty(count, dtype=np.float64)
    for start in range(0, count, CHUNK):
        f = faces[start:start + CHUNK]
        p0, p1, p2 = vertices[f[:, 0]], vertices[f[:, 1]], vertices[f[:, 2]]
        centres[start:start + len(f)] = (p0 + p1 + p2) / 3.0
        n = np.cross(p1 - p0, p2 - p0)
        double = np.linalg.norm(n, axis=1)
        normals[start:start + len(f)] = n / (double[:, None] + 1e-30)
        areas[start:start + len(f)] = double / 2
    return centres, normals, areas


def _joins(a, b, top, level, piece, pieces, speck: int = 12):
    """
    Pieces to join to a neighbour, none of them touching a side:
      - a speck (fewer than `speck` faces) joins the bigger neighbour it shares most edges
        with: roughness, or a corner the levels cut off;
      - a top's middle that reads level inside a rim that reads up (a letter wider than the
        smoothing reach) joins the rim when the rim is all that is round it.
    Returns, per piece, the piece it joins or -1.
    """
    into = np.full(pieces, -1, dtype=np.int64)
    if pieces < 2:
        return into
    size = np.bincount(piece[top], minlength=pieces)
    edge = top[a] & top[b] & (piece[a] != piece[b])
    pa, pb = piece[a[edge]], piece[b[edge]]
    owner, other = np.concatenate([pa, pb]), np.concatenate([pb, pa])
    if not len(owner):
        return into
    key, shared = np.unique(owner * pieces + other, return_counts=True)
    k_owner, k_other = key // pieces, key % pieces
    touches_side = np.zeros(pieces, dtype=bool)
    side_edge = top[a] != top[b]
    touches_side[piece[np.where(top[a[side_edge]], a[side_edge], b[side_edge])]] = True
    piece_level = np.zeros(pieces, dtype=np.int8)
    tops = np.flatnonzero(top)
    piece_level[piece[tops]] = level[tops]
    bigger = (size[k_other] > size[k_owner]) | ((size[k_other] == size[k_owner]) & (k_other > k_owner))
    lead = _first_per(k_owner[bigger], -shared[bigger])
    speck_owner, speck_into = k_owner[bigger][lead], k_other[bigger][lead]
    is_speck = (size[speck_owner] < speck) & ~touches_side[speck_owner]
    into[speck_owner[is_speck]] = speck_into[is_speck]
    # What is round a piece, not counting specks (they join something this round anyway).
    real = size[k_other] >= speck
    neighbours = np.bincount(k_owner[real], minlength=pieces)
    one = real & (neighbours[k_owner] == 1) & (into[k_owner] < 0)
    o, t = k_owner[one], k_other[one]
    inside = (~touches_side[o]) & (np.abs(piece_level[o]) < np.abs(piece_level[t]))
    into[o[inside]] = t[inside]
    return into


def analyse(vertices, faces, adjacency, steep_deg: float = STEEP_DEG, log=None,
            centres=None, normals=None, areas=None) -> Relief:
    """
    Split the surface into pieces and measure each against what is round it.
    `adjacency` is the mesh's face adjacency, (E, 2) pairs of faces that share an edge
    (trimesh's `face_adjacency`). `centres`, `normals` and `areas` may be passed in when
    the caller has them already (trimesh keeps them); they are worked out otherwise.
    """
    log = log or (lambda *a, **k: None)
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64)
    adjacency = np.asarray(adjacency, dtype=np.int64).reshape(-1, 2)
    count = len(faces)
    if centres is None or normals is None or areas is None or len(centres) != count:
        centres, normals, areas = _face_data(vertices, faces)
    else:
        centres = np.asarray(centres, dtype=np.float64)
        normals = np.asarray(normals, dtype=np.float64)
        areas = np.asarray(areas, dtype=np.float64)
    bad = ~(np.isfinite(centres).all(1) & np.isfinite(normals).all(1) & np.isfinite(areas))
    if bad.any():
        centres, normals, areas = centres.copy(), normals.copy(), areas.copy()
        centres[bad], normals[bad], areas[bad] = 0.0, (0.0, 0.0, 1.0), 0.0
    edge = median_edge(vertices, faces)
    if count == 0 or edge <= 0:
        none = np.zeros(0, dtype=np.int64)
        return Relief(np.zeros(count, dtype=np.int32), np.zeros(count, dtype=bool),
                      np.full(count, -1, dtype=np.int32), none.astype(np.int8), none.astype(np.int32),
                      none, none.astype(np.float64), none.astype(np.float64), edge, float(steep_deg))
    base, height = smoothed(centres, normals, areas, RADIUS_EDGES * edge, tolerance=LEVEL_EDGES * edge,
                            steep_deg=steep_deg)
    wall = np.einsum("ij,ij->i", normals, base) < math.cos(math.radians(steep_deg))
    level = np.zeros(count, dtype=np.int8)
    level[height > LEVEL_EDGES * edge] = 1
    level[height < -LEVEL_EDGES * edge] = -1
    top = ~wall
    a, b = adjacency[:, 0], adjacency[:, 1]

    # Pieces: tops of one level joined across shared edges.
    join = top[a] & top[b] & (level[a] == level[b])
    pieces, piece = _compact(_components(count, a[join], b[join])[1], top)
    # A top the sides cut off all round is one piece, whatever its levels say: the middle
    # of a letter wider than the smoothing reach reads level, its rim up. Only on a top
    # big enough to be a part of the figure (the body) do levels split it, where a swirl
    # fades into it with no side to cut it off.
    connected = top[a] & top[b]
    regions, region = _compact(_components(count, a[connected], b[connected])[1], top)
    if regions:
        region_area = np.bincount(region[top], weights=areas[top], minlength=regions)
        whole = region_area <= LARGEST_SHARE * float(areas.sum())
        whole[np.argmax(region_area)] = False
        cut_off = top & whole[np.maximum(region, 0)]
        if cut_off.any():
            piece[cut_off] = piece.max() + 1 + region[cut_off]
            pieces, piece = _compact(piece, top)
    for _ in range(6):
        into = _joins(a, b, top, level, piece, pieces)
        if not (into >= 0).any():
            break
        # A piece joining one that itself joins another goes where that one stays this round.
        stays = into < 0
        into[~stays & ~stays[np.maximum(into, 0)]] = -1
        moved = top & (into[np.maximum(piece, 0)] >= 0)
        piece[moved] = into[piece[moved]]
        pieces, piece = _compact(piece, top)
        tops = np.flatnonzero(top)
        lead = np.zeros(pieces, dtype=np.int8)
        lead[piece[tops[~moved[tops]]]] = level[tops[~moved[tops]]]
        level[moved] = lead[piece[moved]]          # it is part of the top it joined now
    if count and pieces == 0:
        pieces = 1                             # all side: one piece, so every per-piece array has a row

    # Each side goes with the detail it bounds: of the tops just above it and just below
    # it, the ones standing further from the smoothed surface (a letter's top over the
    # body, a groove's floor under the rim).
    wall_faces = np.flatnonzero(wall)
    side = np.full(count, -1, dtype=np.int64)
    top_faces = np.flatnonzero(top)
    if len(wall_faces) and len(top_faces):
        tree = cKDTree(centres[top_faces])
        k = min(16, len(top_faces))
        for start in range(0, len(wall_faces), CHUNK):
            chunk = wall_faces[start:start + CHUNK]
            dist, idx = tree.query(centres[chunk], k=k, workers=-1)
            idx = top_faces[idx.reshape(len(chunk), k)]
            # Only tops on this side of a thin shell: not the far face of a cape or ear.
            near = np.einsum("ijk,ik->ij", normals[idx], base[chunk]) > 0
            near[~near.any(1)] = True
            up = np.einsum("ijk,ik->ij", centres[idx] - centres[chunk][:, None, :], base[chunk]) > 0
            far = np.abs(height[idx])
            is_up, is_down = up & near, ~up & near
            n_up, n_down = is_up.sum(1), is_down.sum(1)
            far_up = np.where(n_up > 0, (far * is_up).sum(1) / np.maximum(n_up, 1), -1.0)
            far_down = np.where(n_down > 0, (far * is_down).sum(1) / np.maximum(n_down, 1), -1.0)
            want_up = far_up >= far_down
            pick_from = np.where(want_up[:, None], is_up, is_down)
            first = np.argmax(pick_from, axis=1)                        # nearest on the chosen side
            side[chunk] = idx[np.arange(len(chunk)), first]
    segment = piece.copy()
    has_side = side >= 0
    segment[has_side] = piece[side[has_side]]
    segment[segment < 0] = 0

    # Which piece each one is on: the bigger neighbour it shares the most edges with.
    seg_area = np.bincount(segment, weights=areas, minlength=pieces)
    seg_faces = np.bincount(segment, minlength=pieces)
    sa, sb = segment[a], segment[b]
    differ = sa != sb
    sa, sb = sa[differ], sb[differ]
    one, two = np.concatenate([sa, sb]), np.concatenate([sb, sa])
    bigger = seg_area[two] > seg_area[one]
    one, two = one[bigger], two[bigger]
    parent = np.full(pieces, -1, dtype=np.int64)
    if len(one):
        key, shared = np.unique(one * pieces + two, return_counts=True)
        k_one, k_two = key // pieces, key % pieces
        lead = _first_per(k_one, -shared)
        parent[k_one[lead]] = k_two[lead]

    # How far each piece stands over its parent, measured between the tops on either
    # side of where they meet (their own faces next to a side or a change of level).
    edge_top = top[a] & top[b] & (segment[a] != segment[b])
    edge_wall = (wall[a] != wall[b])
    rim = np.unique(np.concatenate([a[edge_top], b[edge_top],
                                    np.where(wall[a[edge_wall]], b[edge_wall], a[edge_wall])]))
    step = np.zeros(pieces, dtype=np.float64)
    measured = np.zeros(pieces, dtype=np.float64)
    if len(rim):
        rim_seg = segment[rim]
        tree = cKDTree(centres[rim])
        ask = np.flatnonzero(parent[rim_seg] >= 0)
        k = min(24, len(rim))
        for start in range(0, len(ask), CHUNK // 2):
            chunk = ask[start:start + CHUNK // 2]
            _, idx = tree.query(centres[rim[chunk]], k=k, workers=-1)
            idx = idx.reshape(len(chunk), k)
            mine = rim_seg[chunk]
            hit = rim_seg[idx] == parent[mine][:, None]
            n_hit = hit.sum(1)
            use = n_hit > 0
            if not use.any():
                continue
            hit, idx, mine = hit[use], idx[use], mine[use]
            other = np.einsum("ij,ijk->ik", hit.astype(np.float64), centres[rim[idx]]) / n_hit[use, None]
            here = rim[chunk[use]]
            rise = np.einsum("ij,ij->i", centres[here] - other, base[here])
            step += np.bincount(mine, weights=rise, minlength=pieces)
            measured += np.bincount(mine, minlength=pieces)
    step = np.where(measured > 0, step / np.maximum(measured, 1), 0.0)
    least = STEP_EDGES * edge
    # A piece's level: where its tops stand on the whole.
    mean_height = (np.bincount(piece[top_faces], weights=height[top_faces].astype(np.float64), minlength=pieces)
                   / np.maximum(np.bincount(piece[top_faces], minlength=pieces), 1))
    piece_level = np.zeros(pieces, dtype=np.int8)
    piece_level[mean_height > LEVEL_EDGES * edge] = 1
    piece_level[mean_height < -LEVEL_EDGES * edge] = -1
    kind = np.zeros(pieces, dtype=np.int8)
    has_parent = parent >= 0
    kind[has_parent & (step > least)] = 1
    kind[has_parent & (step < -least)] = -1
    # An up or down top with no clear step (a swirl that fades into the body) still is one,
    # unless what step there is says the other way.
    # Some face of it must also stand clearly off the surface, twice the level's own
    # margin: a patch just over it is noise in the smoothing, not a detail.
    peak = np.zeros(pieces, dtype=np.float64)
    np.maximum.at(peak, piece[top_faces], np.abs(height[top_faces]).astype(np.float64))
    clear = peak > 2 * LEVEL_EDGES * edge
    kind[has_parent & (kind == 0) & (piece_level == 1) & (step >= 0) & clear] = 1
    kind[has_parent & (kind == 0) & (piece_level == -1) & (step <= 0) & clear] = -1
    log(i18n.t("engine.relief.split", count=int(pieces), pieces=_whole(pieces), raised=_whole((kind == 1).sum()),
               carved=_whole((kind == -1).sum())))
    return Relief(segment.astype(np.int32), wall, side.astype(np.int32), kind, parent.astype(np.int32),
                  seg_faces, seg_area, step, edge, float(steep_deg))


def _whole(n) -> str:
    """A count as f"{n:,}" writes it in English; with a narrow space between thousands in Russian."""
    return f"{n:,}".replace(",", "\u00a0") if i18n.language() == "ru" else f"{n:,}"


def main_colour(segment, slots, weights, count: int) -> np.ndarray:
    """The slot covering most of each segment (0 for an empty one)."""
    slots = np.asarray(slots)
    segment = np.asarray(segment)
    weights = None if weights is None else np.asarray(weights, dtype=np.float64)
    best = np.zeros(count, dtype=np.float64)
    lead = np.zeros(count, dtype=np.int64)
    for slot in np.unique(slots):
        mine = slots == slot
        got = np.bincount(segment[mine], weights=None if weights is None else weights[mine], minlength=count)
        better = got > best
        lead[better], best[better] = int(slot), got[better]
    return lead


def _small_patches(a, b, slots, joinable, max_faces):
    """Patches of one colour joined through `joinable` edges: (count, patch of each face, faces per patch)."""
    count = len(slots)
    same = joinable & (slots[a] == slots[b])
    n_patch, patch = _components(count, a[same], b[same])
    patch = patch.astype(np.int64)
    return n_patch, patch, np.bincount(patch, minlength=n_patch)


def _patch_targets(a, b, slots, patch, size, small, through):
    """
    For every small patch, the colour it shares the most `through` edges with, counting
    only neighbours bigger than it (ties: the higher number). Two small patches side by
    side can so never trade colours; the smaller one joins the bigger. 0 for none.
    """
    edge = through & (slots[a] != slots[b])
    pa, pb = patch[a[edge]], patch[b[edge]]
    sa, sb = slots[a[edge]].astype(np.int64), slots[b[edge]].astype(np.int64)
    owner, other = np.concatenate([pa, pb]), np.concatenate([pb, pa])
    colour = np.concatenate([sb, sa])
    keep = small[owner] & ((size[other] > size[owner]) | ((size[other] == size[owner]) & (other > owner)))
    owner, colour = owner[keep], colour[keep]
    to = np.zeros(len(size), dtype=np.int64)
    if len(owner):
        key, edges = np.unique(owner * 256 + colour, return_counts=True)
        k_patch, k_colour = key // 256, key % 256
        lead = _first_per(k_patch, -edges)
        to[k_patch[lead]] = k_colour[lead]
    return to


def _tidy(a, b, out, joinable, through, allowed, max_faces, rounds=3):
    """Small patches (within `allowed` faces) repainted from bigger neighbours, a few rounds."""
    for _ in range(rounds):
        n_patch, patch, size = _small_patches(a, b, out, joinable, max_faces)
        small = size <= max_faces
        to = _patch_targets(a, b, out, patch, size, small, through)
        change = allowed & small[patch] & (to[patch] > 0) & (to[patch] != out)
        if not change.any():
            break
        out[change] = to[patch[change]].astype(out.dtype)


def fix_strays(adjacency, slots, max_faces: int, relief: Relief | None = None,
               sides: bool = True, areas=None) -> tuple[np.ndarray, dict]:
    """
    Repaint the small patches of a colour: up to `max_faces` faces joined by edges.

    With `relief`, a patch on a top is measured only on that top and takes the colour
    round it there, so a colour edge comes to sit on the detail's edge. With `sides`, the
    steep sides of each detail (see `details`) then take the main colour of its top.
    Without `relief`, a small patch takes the colour it shares the most edge with.
    Returns the new slots and what changed: faces in patches, faces on sides, all faces.
    """
    slots = np.asarray(slots)
    out = slots.copy()
    count = len(slots)
    adjacency = np.asarray(adjacency, dtype=np.int64).reshape(-1, 2)
    a, b = adjacency[:, 0], adjacency[:, 1]
    everywhere = np.ones(len(a), dtype=bool)
    stats = {"patches": 0, "faces": 0, "sides": 0}
    if relief is None:
        _tidy(a, b, out, everywhere, everywhere, np.ones(count, dtype=bool), max_faces)
    else:
        top = ~relief.wall
        flat = top[a] & top[b] & (relief.segment[a] == relief.segment[b])
        _tidy(a, b, out, flat, flat, top, max_faces)
        steep = relief.wall[a] & relief.wall[b]
        on_detail = details(relief)[relief.segment] if relief.count else np.zeros(count, dtype=bool)
        dressed = np.zeros(count, dtype=bool)
        if sides and relief.count:
            weights = (np.ones(count) if areas is None else np.asarray(areas, dtype=np.float64)) * top
            lead = main_colour(relief.segment, out, weights, relief.count)
            target = lead[relief.segment]
            dressed = relief.wall & on_detail & (target > 0)
            before_sides = out.copy()
            out[dressed] = target[dressed].astype(out.dtype)
            stats["sides"] = int((out != before_sides).sum())
        # The other sides keep their colour, but their own small patches are tidied among them.
        _tidy(a, b, out, steep, everywhere, relief.wall & ~dressed, max_faces)
    changed = out != slots
    stats["faces"] = int(changed.sum())
    stats["patches"] = stats["faces"] - stats["sides"]
    return out, stats


def _shared_edge_lengths(vertices, faces, a, b) -> np.ndarray:
    """The length of the edge each pair of neighbouring faces shares."""
    out = np.empty(len(a), dtype=np.float64)
    for start in range(0, len(a), CHUNK):
        fa, fb = faces[a[start:start + CHUNK]], faces[b[start:start + CHUNK]]
        shared = (fa[:, :, None] == fb[:, None, :]).any(2)
        row = np.arange(len(fa))
        first = np.argmax(shared, axis=1)
        shared[row, first] = False
        second = np.argmax(shared, axis=1)
        out[start:start + len(fa)] = np.linalg.norm(vertices[fa[row, first]] - vertices[fa[row, second]], axis=1)
    return out


def _spread(mask, a, b, rings: int) -> np.ndarray:
    """`mask` grown by `rings` rings of neighbouring faces."""
    mask = mask.copy()
    for _ in range(rings):
        touch = mask[a] | mask[b]
        mask[a[touch]] = True
        mask[b[touch]] = True
    return mask


def _switch_to(colour, now, first, cost, pa, pb, pw, hp, hl, hw):
    """
    Which faces do best to take `colour`, the others staying as they are (`now`): one
    cut of a flow graph, which finds the cheapest such choice of all at once. A face
    pays `cost` for leaving its `first` colour; two neighbours of different colours pay
    the weight of their edge (`pa`, `pb`, `pw` between free faces; `hp`, `hl`, `hw` from
    a free face to a fixed one of colour `hl`).
    """
    count = len(now)
    stay = cost * (now != first) + np.bincount(hp, weights=hw * (now[hp] != hl), minlength=count)
    move = cost * (colour != first) + np.bincount(hp, weights=hw * (colour != hl), minlength=count)
    both_stay = pw * (now[pa] != now[pb])
    b_moves = pw * (now[pa] != colour)
    a_moves = pw * (colour != now[pb])
    move += np.bincount(pa, weights=a_moves - both_stay, minlength=count) - np.bincount(pb, weights=a_moves, minlength=count)
    link = b_moves + a_moves - both_stay            # paid when a stays and b moves; never negative
    least = np.minimum(stay, move)
    stay, move = stay - least, move - least
    source, sink = count, count + 1
    rows = np.concatenate([np.full(count, source), np.arange(count), pa])
    cols = np.concatenate([np.arange(count), np.full(count, sink), pb])
    capacity = np.round(np.concatenate([move, stay, link]) * CAPACITY).astype(np.int32)
    keep = capacity > 0
    graph = sparse.csr_matrix((capacity[keep], (rows[keep], cols[keep])), shape=(count + 2, count + 2), dtype=np.int32)
    left = graph - csgraph.maximum_flow(graph, source, sink).flow
    left.data[left.data < 0] = 0
    left.eliminate_zeros()
    stays = np.zeros(count + 2, dtype=bool)
    stays[csgraph.breadth_first_order(left, source, directed=True, return_predecessors=False)] = True
    return ~stays[:count] & (now != colour)


def snap_to_shape(vertices, faces, adjacency, slots, relief: Relief | None = None, reach: float = REACH_EDGES,
                  sides: bool = True, centres=None, normals=None, areas=None) -> tuple[np.ndarray, dict]:
    """
    Move the colour edges onto the creases of the shape next to them.

    A texture rarely sits exactly on the model: along a raised letter a strip of the
    body's colour lies on the letter's top on one side, and a strip of the letter's
    colour on the body on the other. Here every face near both a colour edge and a
    crease may change colour. Changing costs the face's area over `reach` (in median
    edges); a colour edge costs its length, but next to nothing along a crease that
    folds in (the foot of a letter's side), and little along one that folds out (the rim
    of a groove). The cheapest painting is found exactly for each colour in turn. So a colour edge up to about `reach` edges from a crease moves onto it,
    teeth along an edge are cut straight, and a colour edge with no crease near, or a
    face far from any colour edge, stays as it is.

    With `relief` and `sides`, a steep side changes colour for a tenth of that cost: a
    texture is least to be trusted there, and so a letter's side takes the letter's
    colour down to its foot, not the body's up to its rim.
    With `relief`, no detail loses a colour of its own (one covering a third of its
    top): a detail that would lose over a quarter of it is left exactly as it was, or,
    when that colour covered half its top, takes it all over, sides included.
    Returns the new slots and {"moved": faces changed, "kept": details kept from vanishing}.
    """
    slots = np.asarray(slots)
    vertices = np.asarray(vertices, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64)
    adjacency = np.asarray(adjacency, dtype=np.int64).reshape(-1, 2)
    a, b = adjacency[:, 0], adjacency[:, 1]
    count = len(faces)
    stats = {"moved": 0, "kept": 0}
    edge = relief.edge if relief is not None else median_edge(vertices, faces)
    differ = slots[a] != slots[b]
    if not count or edge <= 0 or reach <= 0 or not differ.any():
        return slots.copy(), stats
    if centres is None or normals is None or areas is None or len(centres) != count:
        centres, normals, areas = _face_data(vertices, faces)
    areas = np.nan_to_num(np.asarray(areas, dtype=np.float64))
    fold = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", normals[a], normals[b]), -1.0, 1.0)))
    inward = np.einsum("ij,ij->i", centres[b] - centres[a], normals[a]) > 0
    sharp = np.clip((np.nan_to_num(fold) - CREASE_FROM_DEG) / (CREASE_FULL_DEG - CREASE_FROM_DEG), 0.0, 1.0)
    weight = (_shared_edge_lengths(vertices, faces, a, b) / edge) * (1.0 - sharp * (1.0 - np.where(inward, CREASE_IN, CREASE_OUT)))
    del fold, inward
    crease = sharp > 0.5
    by_crease = np.zeros(count, dtype=bool)
    by_crease[a[crease]] = True
    by_crease[b[crease]] = True
    by_colour = np.zeros(count, dtype=bool)
    by_colour[a[differ]] = True
    by_colour[b[differ]] = True
    free = _spread(by_crease, a, b, int(math.ceil(2 * reach))) & _spread(by_colour, a, b, int(math.ceil(1.5 * reach)))
    del by_crease, by_colour, crease, sharp
    ids = np.flatnonzero(free)
    if not len(ids):
        return slots.copy(), stats
    local = np.full(count, -1, dtype=np.int64)
    local[ids] = np.arange(len(ids))
    cost = areas[ids] / (0.433 * edge * edge) / reach              # 0.433 e²: a face with all edges the median
    if relief is not None and sides:
        cost = cost * np.where(relief.wall[ids], SIDE_COST, 1.0)
    first = slots[ids].astype(np.int64)
    now = first.copy()
    inner = free[a] & free[b]
    pa, pb, pw = local[a[inner]], local[b[inner]], weight[inner]
    rim = free[a] != free[b]
    mine = np.where(free[a[rim]], a[rim], b[rim])
    theirs = np.where(free[a[rim]], b[rim], a[rim])
    hp, hl, hw = local[mine], slots[theirs].astype(np.int64), weight[rim]
    del weight, inner, rim, mine, theirs, local, free
    # Once round the colours: a second round moved one face in two thousand on a
    # five-million-face figure, for as long again.
    for colour in np.unique(first):
        switch = _switch_to(int(colour), now, first, cost, pa, pb, pw, hp, hl, hw)
        now[switch] = colour
    out = slots.copy()
    out[ids] = now.astype(slots.dtype)
    if relief is not None and relief.count:
        segment = relief.segment
        worth = details(relief)
        lost = np.zeros(relief.count, dtype=bool)
        whole = np.zeros(relief.count, dtype=np.int64)
        # A detail's own colours are those well present on its top; what only its sides
        # were painted in may leave it altogether: that is the point.
        on_top = areas * ~relief.wall
        top_area = np.bincount(segment, weights=on_top, minlength=relief.count)
        for colour in np.unique(slots):
            was_top = np.bincount(segment, weights=on_top * (slots == colour), minlength=relief.count)
            was = np.bincount(segment, weights=areas * (slots == colour), minlength=relief.count)
            is_now = np.bincount(segment, weights=areas * (out == colour), minlength=relief.count)
            gone = worth & (was_top > 0) & (was_top >= top_area / 3.0) & (is_now < KEEP_SHARE * was)
            lost |= gone
            whole[gone & (was_top >= top_area / 2.0)] = int(colour)
        back = lost[segment]
        out[back] = slots[back]
        all_over = whole[segment] > 0
        out[all_over] = whole[segment][all_over].astype(slots.dtype)
        stats["kept"] = int(lost.sum())
    stats["moved"] = int((out != slots).sum())
    return out, stats


def details(relief: Relief, slots=None, areas=None, only_slot: int = 0, smallest: int = 12,
            largest_share: float = LARGEST_SHARE) -> np.ndarray:
    """
    The pieces worth colouring as details: raised or carved, at least `smallest` faces,
    at most `largest_share` of the surface (bigger is a part of the figure, not a detail
    on it), and with `only_slot`, mostly that filament now.
    """
    total = float(relief.area.sum()) or 1.0
    keep = (relief.kind != 0) & (relief.faces >= smallest) & (relief.area <= largest_share * total)
    if only_slot and slots is not None:
        lead = main_colour(relief.segment, slots, areas, relief.count)
        keep &= lead == int(only_slot)
    return keep
