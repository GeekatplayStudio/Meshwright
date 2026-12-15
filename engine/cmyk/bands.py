"""
Cutting a painted surface at the slicer's layer boundaries, so each band of a mixed
colour can be painted with the filament its recipe names for that layer (PRD
technique T1, layer alternation, written into the geometry).

A slicer paints by triangle. A triangle 2 mm tall on a wall mixed C1 : Y1 covers
about seventeen 0.12 mm layers that must alternate cyan and yellow, so it has to be
cut along every layer boundary it crosses and each strip painted on its own.

Why the cutting is by edge and not by triangle. Cutting each triangle on its own
puts a new point on the shared edge twice, once for each side, at positions equal
only to rounding: the mesh opens along every cut, and a slicer slices an open
surface as a single wall with nothing inside it. Worse, a neighbour that is not cut
at all keeps its old edge while the cut side has points along it (a T-junction):
the same leak. So:

1. every edge of a cut triangle gets its plane-crossing points once, keyed by
   (edge, plane), and every triangle on that edge uses those same points;
2. a cut triangle is split into its bands: the part of a convex triangle between two
   planes is a convex polygon of 3 to 5 corners, all of them crossing points or the
   triangle's own corners, none three in a line, so a fan from its first corner
   makes no zero-area triangle;
3. a triangle that is not cut but has a cut neighbour gets the neighbour's points
   along that edge and is re-triangulated with them, keeping its own filament: from
   its opposite corner when one edge has points (that corner is not on the edge's
   line, so no triangle of the fan is flat), else from a new point in its middle.

Watertight in, watertight out, the same volume: nothing moves, faces are only
divided. Layers are the slicer's (filament_changes.layer_coordinate): a first layer of
its own height, then even ones, counted from the lowest point. A slicer samples
each layer at its middle, so a band edge exactly on a layer boundary has half a layer
of tolerance on either side.

A point within SNAP_MM of a boundary is taken to be on it. Without that, a corner a
nanometre above a boundary makes a crossing a nanometre from itself, a triangle
nobody can see that the 3MF's six decimals then flatten to nothing. The band
triangle that keeps such a corner reaches at most SNAP_MM past its layer, far inside
the half-layer the slicer allows.
"""
import numpy as np
import trimesh

from engine import filament_changes as FCH

# 6 million triangles is about 300 MB of 3MF text: past that the slicer itself
# struggles. The person is told the count and what to change.
MAX_FACES_OUT = 6_000_000
# A tenth of a micron: a hundred times the 3MF's written precision (six decimals of a
# millimetre), so no two points this keeps apart are written as one.
SNAP_MM = 1e-4
# How many outline points (corners and crossings) are worked at once: about 150 MB.
SLICE_POINTS = 1_000_000


class BandsError(ValueError):
    """The model cannot be cut as asked; the message says what to change."""


def _patterns(patterns):
    """The recipes' layer patterns as a padded (recipes, longest) table and their lengths."""
    rows = [np.asarray(p, dtype=np.int64).reshape(-1) for p in patterns]
    if not rows or any(not len(r) for r in rows):
        raise BandsError("Every colour needs at least one filament in its recipe.")
    lengths = np.array([len(r) for r in rows], dtype=np.int64)
    table = np.zeros((len(rows), int(lengths.max())), dtype=np.int64)
    for index, row in enumerate(rows):
        table[index, :len(row)] = row
    mixed = np.array([len(np.unique(r)) > 1 for r in rows], dtype=bool)
    return table, lengths, mixed


def layers_of(mesh, layer_mm: float, first_layer_mm: float, mm_per_unit: float = 1.0) -> dict:
    """The layers a model stands in: {base_mm, height_mm, count}, refused past MAX_LAYERS."""
    z = np.asarray(mesh.vertices, dtype=np.float64)[:, 2] * float(mm_per_unit)
    used = z[np.asarray(mesh.faces, dtype=np.int64).reshape(-1)] if len(mesh.faces) else z
    return layers_between(float(used.min()), float(used.max()), layer_mm, first_layer_mm)


def layers_between(base: float, top: float, layer_mm: float, first_layer_mm: float) -> dict:
    """layers_of for a model whose lowest and highest used heights (mm) are known."""
    count = FCH.layer_count(top - base, layer_mm, first_layer_mm)
    if count > FCH.MAX_LAYERS:
        raise BandsError(f"This model is {top - base:,.0f} mm tall: {count:,} layers of {layer_mm:g} mm, more than "
                         f"the {FCH.MAX_LAYERS:,} Meshwright cuts. It is probably in the wrong units. Set its "
                         "real size (Scale), or choose the unit it was made in, then export again.")
    return {"base_mm": base, "height_mm": top - base, "count": count}


def _refuse_heights(layer_mm: float, first_layer_mm: float) -> None:
    if not (float(layer_mm) > 0 and float(first_layer_mm) > 0):
        raise BandsError("The layer heights must be more than 0 mm.")


def _refuse_past(estimate: int, layer_mm: float) -> None:
    """Refuse, before building anything big, a cut that would make too many triangles."""
    if estimate > MAX_FACES_OUT:
        raise BandsError(f"Cutting this model into {layer_mm:g} mm layers would make about {estimate:,} triangles, "
                         f"more than the {MAX_FACES_OUT:,} Meshwright writes. Choose a taller layer height, or "
                         "reduce the model first (Simplify), then export again.")


def band(mesh, face_recipe, patterns, layer_mm: float, first_layer_mm: float, mm_per_unit: float = 1.0,
         return_source: bool = False, extent=None):
    """
    Cut `mesh` at the layer boundaries where its colours are mixed.

    `face_recipe[f]` is the recipe of face f, an index into `patterns`; `patterns[r]`
    is that recipe's repeat as tool numbers, one per layer (TOOLS.layer_pattern mapped
    to tools: C1 : Y3 on tools 1 and 3 is [1, 3, 3, 3]). Layer k of a mixed face is
    printed in pattern[k % len(pattern)]; a face whose pattern holds one tool is
    printed in it and not cut. Heights are millimetres; `mm_per_unit` is how many
    millimetres one unit of the mesh is.

    Returns (mesh, tool of every face), and with `return_source` also the input face
    every output face came from.

    `extent`, (base_mm, layer count), counts the planes from a whole model when `mesh`
    holds only some of its faces (dither hands over only those that can be cut).
    """
    out, tools, source, _ = _band(mesh, face_recipe, patterns, layer_mm, first_layer_mm, mm_per_unit, extent)
    return (out, tools, source) if return_source else (out, tools)


def _band(mesh, face_recipe, patterns, layer_mm: float, first_layer_mm: float, mm_per_unit: float = 1.0,
          extent=None, kept_beside: int = 0):
    """
    band, returning (mesh, tools, source face, how many faces were kept whole). The
    kept faces come first, in their input order, so source[:kept] names them and
    source[kept:] the faces that were cut or re-triangulated.

    `kept_beside` counts faces the caller holds back because they cannot change (dither
    keeps them whole beside these): they go into the refusal's estimate, so a model is
    refused at the same size whether or not they were handed over.
    """
    layer_mm, first_layer_mm = float(layer_mm), float(first_layer_mm)
    _refuse_heights(layer_mm, first_layer_mm)
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64).reshape(-1, 3)
    n, m = len(vertices), len(faces)
    face_recipe = np.asarray(face_recipe, dtype=np.int64).reshape(-1)
    if len(face_recipe) != m:
        raise BandsError("There must be one colour for every face. Reduce the colours again, then export.")
    table, lengths, mixed_recipe = _patterns(patterns)
    if m and (face_recipe.min() < 0 or face_recipe.max() >= len(table)):
        raise BandsError("A face is painted with a colour that has no recipe. Reduce the colours again.")
    if not m:
        return trimesh.Trimesh(vertices, faces, process=False), np.zeros(0, dtype=np.int64), \
            np.zeros(0, dtype=np.int64), 0

    if extent is None:
        model = layers_of(mesh, layer_mm, first_layer_mm, mm_per_unit)
    else:
        model = {"base_mm": float(extent[0]), "count": int(extent[1])}
    count = model["count"]
    above = vertices[:, 2] * float(mm_per_unit) - model["base_mm"]          # mm above the bed

    def coordinate(x):
        return FCH.layer_coordinate(x, layer_mm, first_layer_mm)

    # ------------------------------------------------ which layers each corner is in
    # [lo, hi]: one layer, or two when the corner sits on the boundary between them.
    u = coordinate(above)
    k = np.clip(np.floor(u), 0, count - 1).astype(np.int64)
    lo, hi = k.copy(), k.copy()
    if count > 1:
        plane = np.clip(np.rint(u), 1, count - 1).astype(np.int64)
        on = np.abs(above - FCH.plane_height(plane, layer_mm, first_layer_mm)) <= SNAP_MM
        lo[on], hi[on] = plane[on] - 1, plane[on]
        # A corner more than SNAP_MM from every boundary is in the layer between the two
        # around it, whatever rounding made of floor(u) (it cannot differ, but nothing
        # below may depend on that).
        off = ~on
        lo[off] = hi[off] = np.where(above[off] < FCH.plane_height(plane[off], layer_mm, first_layer_mm),
                                     plane[off] - 1, plane[off])

    recipe_tool0 = table[:, 0]
    cut = mixed_recipe[face_recipe]

    # ------------------------------------------------ the edges, and their crossings
    corner_edges = faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2)
    keys = np.minimum(corner_edges[:, 0], corner_edges[:, 1]) * n + np.maximum(corner_edges[:, 0],
                                                                               corner_edges[:, 1])
    unique, inverse = np.unique(keys, return_inverse=True)
    face_edge = inverse.reshape(m, 3)
    a, b = unique // n, unique % n
    low_end = np.where(above[a] <= above[b], a, b)
    high_end = np.where(above[a] <= above[b], b, a)

    split = np.zeros(len(unique), dtype=bool)
    split[face_edge[cut].reshape(-1)] = True
    crossings = np.zeros(len(unique), dtype=np.int64)
    first_plane = np.zeros(len(unique), dtype=np.int64)
    if count > 1 and split.any():
        e = np.flatnonzero(split)
        # Planes strictly between the ends, each more than SNAP_MM from both. Read off
        # the corners' own layers (lo, hi), never worked out a second time from the
        # heights: a corner exactly SNAP_MM from a boundary must not be "on it" for its
        # layers and "off it" for its edges, which opened the surface there.
        start = hi[low_end[e]] + 1                    # on plane p: p + 1; inside layer k: k + 1
        stop = lo[high_end[e]]                        # on plane p: p - 1; inside layer k: k
        crossings[e] = np.maximum(stop - start + 1, 0)
        first_plane[e] = start
    offset = np.cumsum(crossings) - crossings              # first new vertex of each edge, after n

    total_new = int(crossings.sum())
    with_points = np.flatnonzero(crossings)
    edge_of_point = np.repeat(with_points, crossings[with_points])
    step = np.arange(total_new) - offset[edge_of_point]
    plane_of_point = first_plane[edge_of_point] + step
    p0, p1 = vertices[low_end[edge_of_point]], vertices[high_end[edge_of_point]]
    z0, z1 = above[low_end[edge_of_point]], above[high_end[edge_of_point]]
    t = (FCH.plane_height(plane_of_point, layer_mm, first_layer_mm) - z0) / (z1 - z0)
    points = p0 + t[:, None] * (p1 - p0)

    # ------------------------------------------------ which faces change
    edge_points = crossings[face_edge]                      # (m, 3)
    touched = edge_points.sum(axis=1) > 0
    banded = cut & touched                                  # cut, and crossing a boundary
    redone = ~cut & touched                                 # not cut, but beside one that is
    kept = ~touched

    # Faces kept whole: a mixed one lies in one layer, the highest its corners share
    # (a flat face on a boundary is the layer above it, as filament_changes counts).
    kept_faces = np.flatnonzero(kept)
    kept_recipe = face_recipe[kept_faces]
    kept_layer = hi[faces[kept_faces]].min(axis=1)
    kept_tool = np.where(cut[kept_faces], table[kept_recipe, kept_layer % lengths[kept_recipe]],
                         recipe_tool0[kept_recipe])

    # Refuse before building anything big: a face crossing c boundaries has 2c points on
    # its edges and becomes 2c + 1 band triangles; a re-triangulated one its points + 1
    # (fan from a corner) or + 3 (fan from its middle).
    on_face = edge_points.sum(axis=1)
    several = (edge_points > 0).sum(axis=1) > 1
    estimate = (int(kept_beside) + len(kept_faces) + int((on_face[banded] + 1).sum())
                + int((on_face[redone] + np.where(several[redone], 3, 1)).sum()))
    _refuse_past(estimate, layer_mm)

    out_faces = [faces[kept_faces]]
    out_tools = [kept_tool]
    out_source = [kept_faces]
    extra = []

    # The changed faces are worked a slice at a time: each face's outline is its own, and
    # the tables below hold some twenty numbers for every corner and crossing of the
    # slice, which for a whole model of a million faces was 1.5 GB at once.
    all_changed = np.flatnonzero(touched)
    weight = np.cumsum(3 + on_face[all_changed])
    cuts = np.searchsorted(weight, np.arange(SLICE_POINTS, int(weight[-1]) if len(weight) else 0, SLICE_POINTS))
    centres = 0
    for changed in np.split(all_changed, cuts):
        if not len(changed):
            continue
        # ------------------------------------------------ each changed face's outline
        # Corner 0, the points along edge 0 -> 1 in that direction, corner 1, ... as one
        # flat list per face: the outline in the face's own winding.
        q_faces, q_edges = faces[changed], face_edge[changed]
        segment = 1 + crossings[q_edges].reshape(-1)            # a corner and the points after it
        segment_start = np.cumsum(segment) - segment
        length = segment.reshape(-1, 3).sum(axis=1)
        face_start = np.cumsum(length) - length
        outline = int(segment.sum())
        which = np.repeat(np.arange(len(segment)), segment)
        k_in = np.arange(outline) - segment_start[which]
        local = which // 3
        edge = q_edges.reshape(-1)[which]
        from_vertex = q_faces.reshape(-1)[which]
        corner = k_in == 0
        along = np.where(low_end[edge] == from_vertex, k_in - 1, crossings[edge] - k_in)
        vid = np.where(corner, from_vertex, n + offset[edge] + along)
        point_plane = first_plane[edge] + along
        v_lo = np.where(corner, lo[from_vertex], point_plane - 1)
        v_hi = np.where(corner, hi[from_vertex], point_plane)

        # ------------------------------------------------ cut faces: one polygon per band
        is_banded = banded[changed]
        if is_banded.any():
            mine = is_banded[local]
            idx = np.flatnonzero(mine)
            two = idx[v_hi[idx] != v_lo[idx]]
            entry = np.concatenate([idx, two])
            layer = np.concatenate([v_lo[idx], v_hi[two]])
            face_of = local[entry]
            lowest = np.full(len(changed), np.iinfo(np.int64).max)
            highest = np.full(len(changed), -1)
            np.minimum.at(lowest, local[idx], v_lo[idx])
            np.maximum.at(highest, local[idx], v_hi[idx])
            span = np.where(is_banded, highest - lowest + 1, 0)
            band_start = np.cumsum(span) - span
            group = band_start[face_of] + layer - lowest[face_of]
            order = np.argsort(group * np.int64(outline) + entry, kind="stable")
            entry, layer, group = entry[order], layer[order], group[order]
            groups = int(span.sum())
            size = np.bincount(group, minlength=groups)
            # A band whose every point lies on its upper boundary is the edge of the band
            # below, not a band: a flat face on a boundary belongs to the layer above it.
            upper = (v_lo[entry] == layer) & (v_hi[entry] == layer + 1)
            flat = np.bincount(group, weights=upper, minlength=groups) >= size
            keep = (size >= 3) & ~flat
            start = np.cumsum(size) - size
            triangles = np.where(keep, size - 2, 0)
            tri_group = np.repeat(np.arange(groups), triangles)
            j = np.arange(int(triangles.sum())) - (np.cumsum(triangles) - triangles)[tri_group] + 1
            first = start[tri_group]
            ring = vid[entry]
            out_faces.append(np.column_stack([ring[first], ring[first + j], ring[first + j + 1]]))
            group_face = changed[local[entry[first]]]
            group_layer = layer[first]
            recipe = face_recipe[group_face]
            out_tools.append(table[recipe, group_layer % lengths[recipe]])
            out_source.append(group_face)

        # ------------------------------------------------ neighbours: same tool, more points
        is_redone = redone[changed]
        if is_redone.any():
            pts = crossings[q_edges] > 0                         # (q, 3)
            single = is_redone & (pts.sum(axis=1) == 1)
            multi = is_redone & (pts.sum(axis=1) > 1)
            if single.any():
                rows = np.flatnonzero(single)
                # The corner opposite the edge with points starts the fan: edge i runs from
                # corner i to i + 1, so the opposite corner is i + 2.
                pivot_corner = (np.argmax(pts[rows], axis=1) + 2) % 3
                pivot = segment_start.reshape(-1, 3)[rows, pivot_corner] - face_start[rows]
                fan = length[rows] - 2
                row = np.repeat(np.arange(len(rows)), fan)
                t_ = np.arange(int(fan.sum())) - (np.cumsum(fan) - fan)[row]
                size_ = length[rows][row]
                base_ = face_start[rows][row]
                piv = pivot[row]
                out_faces.append(np.column_stack([vid[base_ + piv], vid[base_ + (piv + 1 + t_) % size_],
                                                  vid[base_ + (piv + 2 + t_) % size_]]))
                src = changed[rows][row]
                out_tools.append(recipe_tool0[face_recipe[src]])
                out_source.append(src)
            if multi.any():
                rows = np.flatnonzero(multi)
                centre_id = n + total_new + centres + np.arange(len(rows))
                extra.append(vertices[q_faces[rows]].mean(axis=1))
                fan = length[rows]
                row = np.repeat(np.arange(len(rows)), fan)
                t_ = np.arange(int(fan.sum())) - (np.cumsum(fan) - fan)[row]
                size_ = length[rows][row]
                base_ = face_start[rows][row]
                out_faces.append(np.column_stack([centre_id[row], vid[base_ + t_], vid[base_ + (t_ + 1) % size_]]))
                src = changed[rows][row]
                out_tools.append(recipe_tool0[face_recipe[src]])
                out_source.append(src)
        if extra:
            centres = sum(len(e) for e in extra)

    all_vertices = np.concatenate([vertices, points] + extra) if (total_new or extra) else vertices
    out = trimesh.Trimesh(all_vertices, np.concatenate(out_faces).astype(np.int64), process=False)
    tools = np.concatenate(out_tools).astype(np.int64)
    return out, tools, np.concatenate(out_source).astype(np.int64), len(kept_faces)
