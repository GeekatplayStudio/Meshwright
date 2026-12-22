"""Horizontal, layer-aligned bridge strands ending at a removable vertical wall."""
import math

import numpy as np

from engine.fur import MAX_STRANDS, TooManyStrands, _number


def plan(mesh, indices, area, unit, budget, limit=MAX_STRANDS):
    """Project the selected faces onto a vertical grid, then lift samples back to the skin."""
    import shapely

    length = _number(area.get("length_mm", 20), "Maximum hair length (mm)", 10, 60)
    density = _number(area.get("density", 25), "Strands per square cm", .01, 1000)
    height = _number(area.get("layer_mm", .2), "Layer height (mm)", .05, .6)
    first = _number(area.get("first_layer_mm", height), "First layer (mm)", .05, .8)
    width = _number(area.get("line_mm", .45), "Line width (mm)", .2, 1.5)
    if width <= height:
        raise ValueError("Hair line width must exceed the layer height.")
    if len(indices) > 200000:
        raise ValueError("This patch is too finely detailed to fill. Brush a smaller patch, or Simplify the model first (the fur is kept).")
    normals = mesh.face_normals[indices]
    weights = mesh.area_faces[indices]
    vector = weights @ normals
    axis = int(np.argmax(abs(vector[:2])))
    sign = 1 if vector[axis] >= 0 else -1
    if np.any(normals[:, axis] * sign < .65) or np.any(abs(normals[:, 2]) > .55):
        raise ValueError("Choose one upright side for hair (+X, -X, +Y or -Y), or brush a smaller patch.")
    # Local coordinates are outward, transverse and up. Use the original model's bed.
    across = 1 - axis
    tri = mesh.vertices[mesh.faces[indices]][:, :, [axis, across, 2]] * unit
    tri[:, :, 0] *= sign
    bed = float(mesh.bounds[0, 2]) * unit
    lo, hi = tri.min(axis=(0, 1)), tri.max(axis=(0, 1))
    cm2 = weights.sum() * unit**2 / 100
    requested = max(1, round(cm2 * density))
    if requested > budget:
        raise TooManyStrands(area, requested, budget, cm2, limit)
    # Leave at least one empty layer between rows and one line width between bars.
    pitch = math.sqrt(100 / density)
    step = max(2, round(pitch / height))
    gap = max(2 * width, 100 / (density * step * height))
    # Round to the nearest column count, keeping the whole line inside the patch.
    nx = max(1, min(round((hi[1] - lo[1]) / gap),
                    1 + math.floor((hi[1] - lo[1] - width) / gap + 1e-8)))
    start = max(0, math.ceil((lo[2] - bed - first) / height - 1e-7))
    # Keep the upper bar face clear of the top edge, even after snapping to layers.
    stop = math.floor((hi[2] - bed - first) / height + 1e-7) - 2
    if stop < start or hi[1] - lo[1] < width:
        raise ValueError("The hair patch needs more room for one complete bridge line above the first layer.")
    nz = 1 + (stop - start) // step
    if nx * nz > 8 * budget:
        raise ValueError("Choose a more compact hair patch.")
    x = (lo[1] + hi[1]) / 2 + (np.arange(nx) - (nx - 1) / 2) * gap
    row = start + (stop - start - (nz - 1) * step) // 2 + np.arange(nz) * step
    z = bed + first + (row + .5) * height
    points = np.stack(np.meshgrid(x, z), axis=-1).reshape(-1, 2)
    tree = shapely.STRtree(shapely.polygons(tri[:, :, 1:]))
    hits, faces = tree.query(shapely.points(points), predicate="covered_by")
    if not len(hits):
        raise ValueError("No bridge lines fit the painted patch. Increase density or paint a larger patch.")
    # Depth follows the face plane. Adjacent triangles can share an edge hit.
    n = normals[faces]
    depths = tri[faces, 0, 0] - np.sum((points[hits] - tri[faces, 0, 1:]) * n[:, [across, 2]],
                                      axis=1) / (sign * n[:, axis])
    front = np.full(len(points), -np.inf)
    np.maximum.at(front, hits, depths)
    if np.any(front[hits] - depths > .001):
        raise ValueError("Hair paths cross another selected surface. Brush one exposed patch.")
    chosen = np.flatnonzero(np.isfinite(front))
    if len(chosen) > requested:
        chosen = chosen[np.linspace(0, len(chosen) - 1, requested, dtype=int)]
    roots = np.empty((len(chosen), 3))
    roots[:, axis] = sign * front[chosen]
    roots[:, [across, 2]] = points[chosen]
    plane = float(front[chosen].min()) + length
    tips = roots.copy()
    tips[:, axis] = sign * plane
    spans = plane - front[chosen]
    if spans.min() < max(2 * width, 2):
        raise ValueError("The hair wall would be too close. Increase length or select a shallower patch.")
    thickness = 2 * width
    wall_lo, wall_hi = tips.min(axis=0), tips.max(axis=0)
    wall_lo[axis] -= thickness if sign < 0 else 0
    wall_hi[axis] += thickness if sign > 0 else 0
    wall_lo[across] -= 1.5 * width
    wall_hi[across] += 1.5 * width
    wall_lo[2], wall_hi[2] = bed, wall_hi[2] + 1.5 * height
    return {"id": area["id"], "style": "hair", "roots": roots, "tips": tips, "requested": requested,
            "axis": axis, "sign": sign, "line_mm": width, "layer_mm": height, "first_layer_mm": first,
            "wall": np.stack([wall_lo, wall_hi]), "span_mm": [float(spans.min()), float(spans.max())]}


def build(p, body, occupied):
    """Cut roots against the actual body. Reject obstacles instead of cutting gaps in bridges."""
    import manifold3d as m

    def blocked(a, b):
        common = a ^ b
        if common.status() != m.Error.NoError:
            raise ValueError("Could not check the hair path. Repair the model first.")
        return common.volume() > 1e-7

    low, high = p["wall"]
    wall = m.Manifold.cube(high - low).translate(low)
    if blocked(wall, occupied):
        raise ValueError("The removable wall intersects the model or another area. Change length or selection.")
    axis, sign = p["axis"], p["sign"]
    width, height = p["line_mm"], p["layer_mm"]
    half = np.array([width, width, height]) / 2
    half[axis] = 0
    embed = width
    starts = p["roots"].copy()
    starts[:, axis] -= sign * embed
    bars = []
    clearances = []
    for start, end in zip(starts, p["tips"]):
        corner = np.minimum(start, end) - half
        size = abs(end - start) + 2 * half
        bars.append(m.Manifold.cube(size).translate(corner))
        # A partial obstruction can notch a line without splitting it. Check
        # the full cross-section from one width outside the skin to the wall.
        size[axis] -= 2 * embed
        if sign > 0:
            corner[axis] += 2 * embed
        clearances.append(m.Manifold.cube(size).translate(corner))
    if blocked(m.Manifold.batch_boolean(clearances, m.OpType.Add), occupied):
        raise ValueError("A bridge is blocked by the model or another area. Select an exposed patch.")
    raw = m.Manifold.batch_boolean(bars, m.OpType.Add)
    exposed = raw - body
    if exposed.status() != m.Error.NoError or exposed.is_empty():
        raise ValueError("Could not attach the hair to this body.")
    # Each separate line must run from the skin all the way to the wall. A
    # second surface in the gap splits it or truncates one of its ends.
    from engine.fur import pieces

    boxes, volumes = pieces(exposed)
    error = "A bridge is blocked or misses the body. Brush a smaller exposed patch."
    if len(boxes) != len(bars):
        raise ValueError(error)
    across = 1 - axis
    expected = {(round(r[across], 5), round(r[2], 5)): (r, t) for r, t in zip(p["roots"], p["tips"])}
    for bounds, volume in zip(boxes, volumes):
        centre = bounds.mean(axis=0)
        pair = expected.pop((round(centre[across], 5), round(centre[2], 5)), None)
        if pair is None:
            raise ValueError(error)
        root, tip = pair
        inner, outer = bounds[::sign, axis]
        if (abs(outer - tip[axis]) > .0001 or abs(inner - root[axis]) >= embed * .99
                or abs(volume / (width * height) - abs(tip[axis] - root[axis])) > width * .5):
            raise ValueError(error)
    if occupied is not body and blocked(exposed, occupied):
        raise ValueError("Hair crosses another fur area. Separate the patches.")
    return exposed, wall
