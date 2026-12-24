"""Seeded solid fur. All distances after selection are in print millimetres."""
from __future__ import annotations

import math

import numpy as np
from scipy.spatial import cKDTree

DEFAULTS = {"bumps": (1, 1.6, .6), "porcupine": (6, .8, .4), "toothbrush": (5, 1, 1)}
# Placement from 0 (even) to 1 (random): bumps start random, spikes nearly even (no clumps or bald
# patches), bristles even.
SPREAD = {"bumps": 1.0, "porcupine": 0.3, "toothbrush": 0.0}
# At 0, strands keep this share of the even spacing apart. Random sequential placement fills
# about 0.55 of a plane with such discs, so 0.7 of the spacing still leaves room for every strand.
EVEN_GAP = 0.7
# Strands across all areas of one model. 25,000 thin strands place in seconds and join in
# about half a minute; many more would take minutes.
MAX_STRANDS = 25000
# A new area's density when it gives none, in strands per square centimetre.
DENSITY = 40
# How far "Stand up" (lift 1) may tilt a strand from straight out of the skin, towards straight up.
# Further, and a strand on a steep side would lie along the skin or run back into it.
MAX_TILT_DEG = 60
# Candidates tested against the kept strands at a time, when strands are thinned out by spacing.
BATCH = 4096


def fitting_density(remaining, cm2):
    """The highest density, to two figures and rounded down, that puts at most `remaining`
    strands on `cm2` square centimetres. None when even 0.01 per cm² would not fit."""
    if remaining < 1 or cm2 <= 0:
        return None
    exact = remaining / cm2
    if exact < .01:
        return None
    step = 10 ** (math.floor(math.log10(exact)) - 1)
    return float(f"{math.floor(exact / step + 1e-9) * step:.2g}")


class TooManyStrands(ValueError):
    """An area asks for more strands than the other areas leave it. `density` is the most it
    may have (None when nothing fits), so a preview can start from settings that work."""

    def __init__(self, area, requested, remaining, cm2, limit):
        self.area_id = area["id"]
        self.density = fitting_density(remaining, cm2)
        name = area.get("name") or "This area"
        if self.density is not None:
            advice = f"Lower How dense to {self.density:g} or less, or paint a smaller area."
        elif remaining < 1:
            advice = "The areas before it use them all: lower their density first."
        else:
            advice = "Paint a smaller area."
        super().__init__(f"Too many strands: {name} would have {requested:,}, and the limit is "
                         f"{limit:,} across all areas. {advice}")


def _number(value, label, low, high):
    if (isinstance(value, bool) or not isinstance(value, (float, int))
            or not low <= value <= high):
        raise ValueError(f"{label} must be between {low} and {high}.")
    return float(value)


def _grid(triangles, normals, spacing, budget, jitter=0.0, rng=None):
    """A centred grid over a planar patch, including holes and disjoint islands. `jitter` (0 to 1)
    moves each point up to half a spacing in the plane, from an even grid towards random places."""
    import shapely

    n = normals[0]
    if np.min(normals @ n) < .999999 or np.max(np.abs((triangles - triangles[0, 0]) @ n)) > .001:
        raise ValueError("Toothbrush needs a flat patch. Select one flat side or use Porcupine.")
    u = np.cross(n, np.eye(3)[np.argmin(abs(n))])
    u /= np.linalg.norm(u)
    basis = np.stack((u, np.cross(n, u)))
    xy = (triangles - triangles[0, 0]) @ basis.T
    lo, hi = xy.min(axis=(0, 1)), xy.max(axis=(0, 1))
    nx, ny = [max(1, math.floor(x + 1e-8)) for x in (hi - lo) / spacing]
    if nx * ny > budget * 8:
        raise ValueError("The grid covers too much empty space. Select a smaller patch.")
    grid = np.indices((nx, ny)).reshape(2, -1).T
    points = (grid - (np.array([nx, ny]) - 1) / 2) * spacing + (hi + lo) / 2
    if jitter:
        points = points + rng.uniform(-.5, .5, points.shape) * spacing * jitter
    tree = shapely.STRtree(shapely.polygons(xy))
    hits = np.unique(tree.query(shapely.points(points), predicate="covered_by")[0])
    return points[hits] @ basis + triangles[0, 0], np.tile(n, (len(hits), 1))


def standing(normals, lift):
    """Each strand's direction: its face's normal tilted towards straight up by `lift` (0 to 1) of
    the angle between them, and never more than MAX_TILT_DEG. Strands on sides lean up, as fur
    combed upwards does, and need no supports; on top they stay straight up."""
    normals = np.asarray(normals, dtype=np.float64)
    if not lift:
        return normals
    up = np.clip(normals[:, 2], -1, 1)
    angle = np.arccos(up)
    tilt = np.minimum(angle * lift, math.radians(MAX_TILT_DEG))
    flat = np.hypot(normals[:, 0], normals[:, 1])
    across = np.zeros((len(normals), 2))
    across[:, 0] = 1                                    # straight down: any side will do
    side = flat > 1e-9
    across[side] = normals[side, :2] / flat[side, None]
    left = angle - tilt                                 # the angle from straight up that remains
    out = np.empty_like(normals)
    out[:, :2] = across * np.sin(left)[:, None]
    out[:, 2] = np.cos(left)
    return out


# Along each strand, from a little above the root to the tip, where neighbours are compared.
ALONG = np.linspace(.25, 1, 10)


def _clash(points, axes, a, b, root, tip):
    """For strand pairs (a[i], b[i]): whether they come closer than their thickness there, plus
    0.05 mm, anywhere from a quarter of the way up to the tips. Roots may touch."""
    if not len(a):
        return np.zeros(0, dtype=bool)
    width = root + (tip - root) * ALONG + .05
    out = np.zeros(len(a), dtype=bool)
    for lo in range(0, len(a), 50000):
        i, j = a[lo:lo + 50000], b[lo:lo + 50000]
        on_i = points[i, None, :] + axes[i, None, :] * ALONG[None, :, None]
        on_j = points[j, None, :] + axes[j, None, :] * ALONG[None, :, None]
        gaps = np.linalg.norm(on_i[:, :, None, :] - on_j[:, None, :, :], axis=3)      # every point on i to every point on j
        out[lo:lo + 50000] = np.any(gaps < (width[:, None] + width[None, :]) / 2, axis=(1, 2))
    return out


def _thin(points, candidates, gap, limit, axes=None, root=0.0, tip=0.0):
    """The candidates, in order, that keep `gap` from every one kept before them, up to `limit`:
    the same strands as testing one at a time, tested a batch at once against those kept. With
    `axes` (each strand's root-to-tip vector), strands must also keep their thickness apart along
    their length, so strands that lean together (Stand up, a crease) do not fuse; within a batch
    that is tested after the root spacing, so it is close to one at a time, not the same."""
    reach = gap - 1e-8
    # Strands whose roots are further apart than this are taken not to meet along their length:
    # leaning up to 60 degrees, two strands side by side come within half their root spacing.
    near = max(gap, 2 * root + .1)
    keep = []
    for start in range(0, len(candidates), BATCH):
        batch = candidates[start:start + BATCH]
        if keep:
            kept = cKDTree(points[keep])
            batch = batch[~np.isfinite(kept.query(points[batch], distance_upper_bound=reach)[0])]
            if axes is not None and len(batch):
                pairs = cKDTree(points[batch]).sparse_distance_matrix(kept, near, output_type="ndarray")
                if len(pairs):
                    hit = _clash(points, axes, batch[pairs["i"]], np.asarray(keep)[pairs["j"]], root, tip)
                    blocked = np.zeros(len(batch), dtype=bool)
                    blocked[pairs["i"][hit]] = True
                    batch = batch[~blocked]
        if not len(batch):
            continue
        chosen = _greedy(cKDTree(points[batch]).query_pairs(reach, output_type="ndarray"), len(batch))
        if axes is not None and len(chosen) > 1:
            # Along the length only among those the root spacing keeps: they are spread out, so
            # each has few neighbours to compare with however crowded the candidates were.
            wide = cKDTree(points[batch[chosen]]).query_pairs(near, output_type="ndarray")
            if len(wide):
                wide = wide[_clash(points, axes, batch[chosen][wide[:, 0]], batch[chosen][wide[:, 1]], root, tip)]
            chosen = chosen[_greedy(wide, len(chosen))]
        for j in batch[chosen]:
            keep.append(j)
            if len(keep) == limit:
                return keep
    return keep


def _greedy(pairs, count):
    """Of `count` items in order, those kept when each is turned away by an earlier kept one it
    is paired with."""
    earlier = [[] for _ in range(count)]
    for x, y in pairs:
        earlier[max(x, y)].append(min(x, y))
    taken = np.zeros(count, dtype=bool)
    for j, before in enumerate(earlier):
        taken[j] = not taken[before].any()
    return np.flatnonzero(taken)


def plan(mesh, owners, areas, *, unit_mm=1.0, max_strands=None):
    """One face owner per triangle. Later areas get priority at crowded boundaries.
    `max_strands` defaults to MAX_STRANDS as it is when called."""
    if max_strands is None:
        max_strands = MAX_STRANDS
    unit = _number(unit_mm, "Model scale", 1e-6, 1e6)
    owners = np.asarray(owners)
    if owners.shape != (len(mesh.faces),) or owners.dtype.kind not in "iu":
        raise ValueError("Give each face one integer fur area ID.")
    ids = [a["id"] for a in areas]
    if (any(type(i) is not int or i <= 0 for i in ids) or len(set(ids)) != len(ids)
            or not set(np.unique(owners)).issubset({0, *ids})):
        raise ValueError("Check the fur area IDs and face assignments.")
    jobs = []
    hair, fuzzy = [], []
    remaining = max_strands
    for a in areas:
        style = a.get("style", "porcupine")
        if style == "fuzzy":
            indices = np.flatnonzero(owners == a["id"])
            if len(indices):
                fuzzy.append({"style": style, "id": a["id"], "faces": indices,
                              "area_mm2": float(mesh.area_faces[indices].sum() * unit**2)})
            continue
        if style == "hair":
            from engine import bridge_hair
            indices = np.flatnonzero(owners == a["id"])
            if len(indices):
                patch = bridge_hair.plan(mesh, indices, a, unit, remaining, max_strands)
                # Later areas get what this one does not make: it is refused on what it asks for
                # (so a fitted density fits), but hair makes fewer strands than it asks.
                remaining -= len(patch["roots"])
                hair.append(patch)
            continue
        if not isinstance(style, str) or style not in DEFAULTS:
            raise ValueError("Choose bumps, porcupine, toothbrush, hair or fuzzy.")
        length, root, tip = DEFAULTS[style]
        length = _number(a.get("length_mm", length), "Length (mm)", .2, 30)
        root = _number(a.get("root_mm", root), "Root diameter (mm)", .2, 10)
        tip = _number(a.get("tip_mm", min(root, tip)), "Tip diameter (mm)", .1, root)
        density = _number(a.get("density", DENSITY), "Strands per square cm", .01, 1000)
        spread = _number(a.get("spread", SPREAD[style]), "Placement (0 even to 1 random)", 0, 1)
        vary = _number(a.get("vary", 0), "Length variation (0 same to 1 varied)", 0, 1)
        lift = _number(a.get("lift", 0), "Stand up (0 straight out to 1 up)", 0, 1)
        seed = a.get("seed", 0)
        if type(seed) is not int or not 0 <= seed < 2**32:
            raise ValueError("Use a non-negative 32-bit integer seed.")
        indices = np.flatnonzero(owners == a["id"])
        weights = mesh.area_faces[indices]
        total = float(weights.sum())
        if not total:
            continue
        cm2 = total * unit**2 / 100
        count = max(1, round(cm2 * density))
        if count > remaining:
            raise TooManyStrands(a, count, remaining, cm2, max_strands)
        remaining -= count
        pitch = math.sqrt(100 / density)
        # How far apart strands keep: never closer than touching roots; nearer even, further apart.
        gap = root if style == "toothbrush" else max(root, (1 - spread) * EVEN_GAP * pitch)
        jobs.append((a, style, length, root, tip, pitch, spread, vary, lift, gap, seed, indices, weights / total, count, cm2))
    if hair:
        # Hair areas side by side print one wall between them (bridge_hair.share).
        from engine import bridge_hair
        made = sum(len(p["roots"]) for p in hair)
        hair = bridge_hair.share(hair)
        remaining -= sum(len(p["roots"]) for p in hair) - made

    # Areas placed already, each as a tree of its roots and its own spacing. A grid sized for
    # the widest spacing would put a dense area's strands a thousand to a cell.
    placed = []
    # The model stands on its lowest point. A strand reaching lower would lift it off the plate.
    bed = float(mesh.bounds[0, 2]) * unit
    result = []
    for a, style, length, root, tip, pitch, spread, vary, lift, gap, seed, indices, probabilities, count, cm2 in reversed(jobs):
        rng = np.random.default_rng(seed)
        if style == "toothbrush":
            if len(indices) > 200000:
                raise ValueError("This patch is too finely detailed to fill. Brush a smaller patch, or Simplify the model first (the fur is kept).")
            points, normals = _grid(mesh.vertices[mesh.faces[indices]] * unit, mesh.face_normals[indices],
                                    pitch, max_strands, spread, rng)
        else:
            # Even placement turns more candidates away, so it is offered more to choose from; so is
            # an area crowded with roots (random placement fills at most about 0.55 of the skin).
            crowded = count * math.pi * gap * gap / 4 / (cm2 * 100) > .3
            faces = rng.choice(indices, size=count * (4 if gap <= root and not crowded else 12), p=probabilities)
            bary = rng.dirichlet(np.ones(3), len(faces))
            points = np.einsum("ij,ijk->ik", bary, mesh.vertices[mesh.faces[faces]]) * unit
            normals = mesh.face_normals[faces]
        # Roots stay where the skin is; only the way each strand points leans up.
        skin = normals[:, 2].copy()
        normals = standing(normals, lift)
        # Each strand's own length, from the full length down to (1 - vary) of it. A stream of its
        # own, so changing the variation never moves the strands.
        lengths = length * (1 - vary * np.random.default_rng([seed, 1]).random(len(points)))
        lengths = np.maximum(lengths, min(length, .2))
        # The lowest point of each cone's end discs: its centre less the radius times the lean. The
        # root end starts EMBED inside the skin (solid_parts), which near a rim is outside the body.
        lean = np.sqrt(np.clip(1 - normals[:, 2] ** 2, 0, 1))
        embed = min(.3, root / 4)
        above = np.minimum.reduce([points[:, 2] - root / 2 * lean,
                                   points[:, 2] - normals[:, 2] * embed - root / 2 * lean,
                                   points[:, 2] - skin * embed - root / 2 * lean,
                                   points[:, 2] + normals[:, 2] * lengths - tip / 2 * lean]) >= bed - 1e-6
        free = above.copy()
        for tree, other in placed:
            at = np.flatnonzero(free)
            if len(at):
                near = tree.query(points[at], distance_upper_bound=(gap + other) / 2 - 1e-8)[0]
                free[at[np.isfinite(near)]] = False
        # A bristle grid is the brush: every place on it that fits is kept, within the strand budget.
        limit = count + max(0, remaining) if style == "toothbrush" else count
        # Along its length a strand keeps its own thickness from the others: roots may touch, but
        # strands that lean together (Stand up, or a crease in the skin) must not run into one another.
        # A flat bristle grid standing straight up is parallel, so its spacing is enough.
        axes = normals * lengths[:, None] if lift or style != "toothbrush" else None
        keep = _thin(points, np.flatnonzero(free), gap, limit, axes, root, tip)
        if style == "toothbrush":
            remaining -= max(0, len(keep) - count)
        if keep:
            placed.append((cKDTree(points[keep]), gap))
        if not keep:
            if not above.any():
                raise ValueError("Strands here would reach below the plate. Choose a side that faces up or sideways.")
            raise ValueError("No strands fit here. Increase the area or reduce the root diameter.")
        roots = points[keep]
        result.append({"id": a["id"], "requested": count, "roots": roots,
                       "tips": roots + normals[keep] * lengths[keep, None],
                       "root_mm": root, "tip_mm": tip, "style": style, "under": not above.all()})
    if len({(p["layer_mm"], p["first_layer_mm"]) for p in hair}) > 1:
        raise ValueError("Use the same layer and first-layer heights for all hair areas.")
    return sorted(result + hair + fuzzy, key=lambda p: ids.index(p["id"]))


def pieces(solid):
    """The separate pieces of a Manifold solid, from its triangles' connections: each one's
    bounds (2, 3) and volume. Manifold's decompose gives the same pieces but takes seconds to
    minutes for a few thousand."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    out = solid.to_mesh()
    vertices, tri = np.asarray(out.vert_properties)[:, :3].astype(np.float64), np.asarray(out.tri_verts)
    if not len(tri):
        return np.zeros((0, 2, 3)), np.zeros(0)
    edges = (np.r_[tri[:, 0], tri[:, 1]], np.r_[tri[:, 1], tri[:, 2]])
    graph = coo_matrix((np.ones(len(edges[0]), dtype=bool), edges), shape=(len(vertices),) * 2)
    _, label = connected_components(graph, directed=False)
    # Number only the pieces that have triangles, in order of first appearance.
    _, piece = np.unique(label[tri[:, 0]], return_inverse=True)
    count = piece.max() + 1
    corners = vertices[tri]                                         # (T, 3, 3)
    low, high = np.full((count, 3), np.inf), np.full((count, 3), -np.inf)
    np.minimum.at(low, piece, corners.min(axis=1))
    np.maximum.at(high, piece, corners.max(axis=1))
    volume = np.bincount(piece, np.einsum("ij,ij->i", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])) / 6,
                         minlength=count)
    return np.stack([low, high], axis=1), volume


def body_solid(mesh, unit_mm):
    try:
        import manifold3d as m
    except ImportError as exc:
        raise ValueError("A part Meshwright needs for fur is missing (manifold3d). Run install.bat again.") from exc

    refused = ("This model is not a closed solid yet, and strands can only be joined to a closed one. "
               "Press Repair first, then add the fur.")
    try:
        # Manifold 4 raises here for an open model, where Manifold 3 returns a status.
        body = m.Manifold(m.Mesh(vert_properties=np.ascontiguousarray(mesh.vertices * unit_mm, dtype=np.float32),
                                 tri_verts=np.array(mesh.faces, dtype=np.uint32)))
    except Exception as exc:
        raise ValueError(refused) from exc
    if body.status() != m.Error.NoError or body.is_empty() or body.volume() <= 0:
        raise ValueError(refused)
    return body


def solid_parts(body, plans):
    """Clip embedded bases to the body and give intersections to the last area."""
    import manifold3d as m

    occupied = body
    parts = []
    for p in reversed(plans):
        strands = []
        for base, end in zip(p["roots"], p["tips"]):
            axis = end - base
            length = np.linalg.norm(axis)
            axis /= length
            embed = min(.3, p["root_mm"] / 4)
            u = np.cross(axis, np.eye(3)[np.argmin(abs(axis))])
            u /= np.linalg.norm(u)
            transform = np.column_stack((u, np.cross(axis, u), axis, base - axis * embed))
            strand = m.Manifold.cylinder(length + embed, p["root_mm"] / 2, p["tip_mm"] / 2, 8)
            strands.append(strand.transform(transform))
        grown = m.Manifold.batch_boolean(strands, m.OpType.Add)
        exposed = grown - occupied
        if exposed.status() != m.Error.NoError or exposed.is_empty() or exposed.volume() <= 0:
            raise ValueError("The fur is buried or could not be joined. Try another area.")
        parts.append(exposed)
        if len(parts) < len(plans):
            occupied = occupied + exposed
    return parts[::-1]


def arrays(solid):
    out = solid.to_mesh()
    return out.vert_properties[:, :3], out.tri_verts


def printable_parts(mesh, plans, unit_mm):
    """Return each area's print solids, including a separate wall for bridge hair."""
    from engine import bridge_hair

    plans = [p for p in plans if p["style"] != "fuzzy"]
    if not plans:
        return {}
    body = body_solid(mesh, unit_mm)
    spikes = [p for p in plans if p["style"] != "hair"]
    hair = [p for p in plans if p["style"] == "hair"]
    parts = {}
    occupied = body
    for p, solid in zip(spikes, solid_parts(body, spikes)):
        parts[p["id"]] = [solid]
        if hair:
            if solid.bounding_box()[2] < mesh.bounds[0, 2] * unit_mm - .0001:
                raise ValueError("Fur extends below the bed and would shift the hair layers. Change the selection.")
            occupied = occupied + solid
    # Hair areas side by side share one wall, printed by the first of them (bridge_hair.share): the
    # others' strands end in it, so for them it is not in the way.
    built = []
    for p in hair:
        shared = next((w for i, _, w in built if i in p.get("wall_with", ()) and w is not None), None)
        others = [s for _, strands, w in built for s in (strands, w) if s is not None and s is not shared]
        if others:
            import manifold3d as m
            around = occupied + (others[0] if len(others) == 1 else m.Manifold.batch_boolean(others, m.OpType.Add))
        else:
            around = occupied
        strands, wall = bridge_hair.build(p, body, around, shared)
        parts[p["id"]] = [strands] if shared is not None else [strands, wall]
        built.append((p["id"], strands, None if shared is not None else wall))
    return parts
