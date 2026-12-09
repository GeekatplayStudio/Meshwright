"""
Mesh diagnostics: measures every print-relevant property of a mesh and
turns it into a list of concrete issues plus a readiness score.
"""
import hashlib
import os

import numpy as np
import trimesh
from trimesh.grouping import group_rows

from engine.indexing import duplicate_mask, quantise, unique_rows
from engine.orientation import bodies as body_labels, inside_out_bodies, wrong_way_faces

MAX_LOCATION_POINTS = 1500


def _boundary_loops(mesh: trimesh.Trimesh, boundary_idx=None) -> int:
    """
    Count closed loops of boundary (open) edges = number of holes.

    `boundary_idx` is the caller's own list of open-edge rows. Passing it in avoids
    a second grouping pass over every edge in the mesh, which on a five-million-face
    model is a second or so of work for an answer already in hand.
    """
    edges = mesh.edges_sorted
    if len(edges) == 0:
        return 0
    groups = group_rows(edges, require_count=1) if boundary_idx is None else boundary_idx
    if len(groups) == 0:
        return 0
    boundary = edges[groups]
    # Build adjacency among boundary vertices and count connected components
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components
    n = len(mesh.vertices)
    data = np.ones(len(boundary))
    adj = sp.coo_matrix((data, (boundary[:, 0], boundary[:, 1])), shape=(n, n))
    used = np.unique(boundary)
    comps, labels = connected_components(adj, directed=False)
    return len(np.unique(labels[used]))


_COS_WIDE_SQ = float(np.cos(np.radians(2.0)) ** 2)


def _duplicate_rows(rows):
    """
    `duplicate_mask` for three int64 columns too wide to pack into one key (corners
    at six decimals): one mixed 64-bit key per row, sorted, neighbours compared, and
    every pair of equal keys checked to be equal rows; any key shared by different
    rows falls back to the exact grouping. The same mask, about 4x quicker.
    """
    u = np.ascontiguousarray(rows).view(np.uint64)
    h = u[:, 0] * np.uint64(0x9E3779B97F4A7C15)
    h ^= h >> np.uint64(32)
    h = (h + u[:, 1]) * np.uint64(0xC2B2AE3D27D4EB4F)
    h ^= h >> np.uint64(29)
    h = (h + u[:, 2]) * np.uint64(0x165667B19E3779F9)
    h ^= h >> np.uint64(32)
    order = np.argsort(h, kind="stable")
    hs = h[order]
    same = np.flatnonzero(hs[1:] == hs[:-1])
    mask = np.zeros(len(rows), dtype=bool)
    if not len(same):
        return mask
    a, b = order[same], order[same + 1]
    if not (rows[a] == rows[b]).all():
        return duplicate_mask(rows)
    mask[b] = True
    return mask


def _sliver_mask(mesh):
    """
    Faces with an angle under one degree, by trimesh's own angles, worked out only
    where one could be: a face whose three corners all have |cos| below cos 2 degrees
    (compared squared, no square roots) cannot. Zero-length edges and NaN fall to the
    exact test.
    """
    t = np.asarray(mesh.triangles, np.float64)
    u = t[:, 1] - t[:, 0]
    v = t[:, 2] - t[:, 0]
    w = t[:, 2] - t[:, 1]
    uu, vv, ww = (np.einsum("ij,ij->i", x, x) for x in (u, v, w))
    uv, uw, vw = np.einsum("ij,ij->i", u, v), np.einsum("ij,ij->i", u, w), np.einsum("ij,ij->i", v, w)
    k = _COS_WIDE_SQ
    with np.errstate(invalid="ignore", over="ignore"):
        fine = (uv * uv < k * uu * vv) & (uw * uw < k * uu * ww) & (vw * vw < k * vv * ww)
    maybe = np.flatnonzero(~fine)
    mask = np.zeros(len(t), dtype=bool)
    if len(maybe):
        mask[maybe] = trimesh.triangles.angles(t[maybe]).min(axis=1) < np.radians(1.0)
    return mask


TINY_MODEL_MM = 1.5             # at or under this, the file's numbers are almost certainly not millimetres


def topology(mesh: trimesh.Trimesh) -> dict:
    """
    Everything the analysis works out from the faces alone: not one vertex position is
    read. Edges, holes, pieces, duplicate faces, unused vertices and faces turned the
    wrong way depend only on which corners each face names, so an edit that moves
    corners and keeps the faces (a move, a turn, a resize, a layout) has the same
    topology as the step before, and `analyze_mesh(..., topo=)` reuses it: about a
    second at 1.3 million faces.
    """
    f_count, v_count = len(mesh.faces), len(mesh.vertices)
    t = {"faces": f_count, "vertices": v_count,
         "is_watertight": bool(mesh.is_watertight), "is_winding": bool(mesh.is_winding_consistent)}

    # Edge topology. One pass over the edge rows answers all of it: an edge shared
    # by one face is a boundary, by more than two a non-manifold junction.
    edges = mesh.edges_sorted
    first_edge, edge_of_row, edge_counts = unique_rows(edges)
    boundary_idx = (np.flatnonzero(edge_counts[edge_of_row] == 1)
                    if len(edges) else np.array([], dtype=int))
    nonmanifold_rows = first_edge[edge_counts > 2] if len(edges) else np.array([], dtype=int)
    t["boundary_idx"] = boundary_idx
    t["nonmanifold_edges"] = len(nonmanifold_rows)
    t["nm_verts"] = np.unique(edges[nonmanifold_rows]) if len(nonmanifold_rows) else np.array([], dtype=int)
    t["boundary_verts"] = np.unique(edges[boundary_idx]) if len(boundary_idx) else np.array([], dtype=int)
    t["holes"] = _boundary_loops(mesh, boundary_idx) if len(boundary_idx) else 0
    # trimesh's euler_number groups the edges a second time; the grouping above has them.
    t["edge_count"] = int(len(first_edge))
    # A face whose three edges are each shared by exactly two faces: a piece is closed
    # (trimesh's is_watertight) when all its faces are. Row r of the edges is face r // 3.
    t["face_closed"] = ((edge_counts[edge_of_row] == 2).reshape(-1, 3).all(axis=1)
                        if len(edges) else np.zeros(f_count, bool))

    # The masks are kept, not just the totals: the issue list points at where the
    # duplicates actually are so the user can find them in the viewport.
    t["dup_face_mask"] = duplicate_mask(np.sort(mesh.faces, axis=1))
    unref_mask = np.ones(v_count, dtype=bool)
    unref_mask[np.asarray(mesh.faces).reshape(-1)] = False      # a mask, not np.unique: 30x quicker
    t["unref_mask"] = unref_mask

    try:
        t["bodies"], t["face_body"] = body_labels(mesh)
        t["bodies_ok"] = True
    except Exception:
        t["bodies"], t["face_body"], t["bodies_ok"] = 1, np.zeros(f_count, np.int64), False
    t["turned_mask"] = (wrong_way_faces(mesh, t["face_body"]) if not t["is_winding"]
                        else np.zeros(f_count, bool))
    return t


def faces_print(mesh) -> tuple:
    """
    A fingerprint of the faces (which corners each one names) and the corner count:
    equal fingerprints, equal topology. A digest of the contents, not the array
    itself, because trimesh can change an array in place (30 ms at 1.3 M faces).
    """
    faces = np.ascontiguousarray(mesh.faces)
    return (len(mesh.vertices), faces.shape, str(faces.dtype), hashlib.blake2b(faces.data, digest_size=16).digest())


def analyze_mesh(mesh: trimesh.Trimesh, file_path: str = "", topo=None) -> dict:
    """
    Returns a full diagnostic report:
      stats   - numeric properties
      issues  - list of {id, severity, title, detail, count}
      score   - 0..100 print readiness
      verdict - short human summary

    `topo`, from `topology` for a mesh with exactly these faces, saves working the
    faces-only half out again; the report is the same either way.
    """
    v_count = len(mesh.vertices)
    f_count = len(mesh.faces)

    if f_count == 0:
        return {
            "stats": {"filename": os.path.basename(file_path), "vertex_count": v_count, "face_count": 0},
            "issues": [{"id": "empty", "severity": "critical", "title": "No geometry",
                        "detail": "The file contains no triangles.", "count": 0}],
            "score": 0,
            "verdict": "Nothing to print",
        }

    if topo is None or topo["faces"] != f_count or topo["vertices"] != v_count:
        topo = topology(mesh)
    t = topo
    is_watertight, is_winding = t["is_watertight"], t["is_winding"]
    # trimesh's is_volume, from the parts already in hand.
    is_volume = bool(is_watertight and is_winding and np.isfinite(mesh.center_mass).all() and mesh.volume > 0.0)
    # What the exporter and the weld look for on the mesh (mesh_exporter._known,
    # weld._known_watertight): with `topo` given, trimesh was never asked.
    mesh._cache["is_watertight"] = is_watertight
    mesh._cache["is_winding_consistent"] = is_winding

    boundary_idx = t["boundary_idx"]
    boundary_edges = len(boundary_idx)
    nonmanifold_edges = t["nonmanifold_edges"]
    nm_verts, boundary_verts, holes = t["nm_verts"], t["boundary_verts"], t["holes"]

    # Face quality
    degen_mask = ~mesh.nondegenerate_faces()
    degenerate = int(degen_mask.sum())
    dup_face_mask = t["dup_face_mask"]
    duplicate_faces = int(dup_face_mask.sum())

    # Vertices are compared to six decimals, so quantise and compare exactly.
    rounded = quantise(mesh.vertices, 6)
    if rounded is None:                       # coordinates too large to quantise
        _, first_v = np.unique(np.round(mesh.vertices, 6), axis=0, return_index=True)
        dup_vert_mask = np.ones(v_count, dtype=bool)
        dup_vert_mask[first_v] = False
    else:
        dup_vert_mask = _duplicate_rows(rounded)
    dup_verts = int(dup_vert_mask.sum())
    unref_mask = t["unref_mask"]
    unreferenced = int(unref_mask.sum())

    # Bodies / orientation. Inside out is judged piece by piece: one inside-out piece
    # among several barely moves the total volume, and was missed when only the total
    # was looked at.
    bodies, face_body, turned_mask = t["bodies"], t["face_body"], t["turned_mask"]
    wrong_pieces = np.zeros(0, np.int64)
    if t["bodies_ok"]:
        try:
            wrong_pieces = inside_out_bodies(mesh, face_body, bodies, boundary_idx)
        except Exception:
            bodies, face_body = 1, np.zeros(f_count, np.int64)
            turned_mask = wrong_way_faces(mesh, face_body) if not is_winding else np.zeros(f_count, bool)
    whole_inverted = bool(len(wrong_pieces) and len(wrong_pieces) == bodies)
    inverted = bool((is_watertight and mesh.volume < 0) or whole_inverted)
    inside_out_mask = (np.isin(face_body, wrong_pieces) if len(wrong_pieces) and not inverted
                       else np.zeros(f_count, bool))
    inside_out_shells = 0 if inverted else int(len(wrong_pieces))
    turned_faces = int(turned_mask.sum())

    # Thin triangles (sliver) — aspect check by min-angle
    try:
        sliver_mask = _sliver_mask(mesh)
        slivers = int(sliver_mask.sum())
    except Exception:
        sliver_mask = np.zeros(f_count, dtype=bool)
        slivers = 0

    extents = mesh.extents.tolist() if mesh.extents is not None else [0, 0, 0]
    bounds = mesh.bounds.tolist() if mesh.bounds is not None else [[0, 0, 0], [0, 0, 0]]
    volume_mm3 = abs(float(mesh.volume)) if is_watertight else 0.0
    area_mm2 = float(mesh.area)
    max_dim = max(extents) if extents else 0.0
    edge_count = t["edge_count"]
    euler = int((v_count - unreferenced) - edge_count + f_count) if is_watertight else None
    genus = int((2 - euler) / 2) if euler is not None and bodies == 1 else None

    stats = {
        "filename": os.path.basename(file_path) if file_path else "model",
        "file_path": file_path,
        "vertex_count": v_count,
        "face_count": f_count,
        "edge_count": edge_count,
        "body_count": bodies,
        "is_watertight": is_watertight,
        "is_winding_consistent": is_winding,
        "is_manifold": is_volume,
        "boundary_edges": boundary_edges,
        "holes": holes,
        "nonmanifold_edges": nonmanifold_edges,
        "degenerate_faces": degenerate,
        "duplicate_faces": duplicate_faces,
        "duplicate_vertices": dup_verts,
        "unreferenced_vertices": unreferenced,
        "sliver_faces": slivers,
        "inverted_normals": inverted,
        "inside_out_shells": inside_out_shells,
        "wrong_way_faces": turned_faces,
        "euler_number": euler,
        "genus": genus,
        "dimensions_mm": [round(x, 2) for x in extents],
        "bounds_min": [round(x, 2) for x in bounds[0]],
        "bounds_max": [round(x, 2) for x in bounds[1]],
        "volume_cm3": round(volume_mm3 / 1000.0, 3),
        "surface_area_cm2": round(area_mm2 / 100.0, 2),
        "max_dimension_mm": round(max_dim, 2),
    }

    issues = []
    centres = []

    def face_centers_of(mask):
        """Face centres, worked out only when an issue needs to say where it is."""
        if not centres:
            centres.append(mesh.triangles_center)
        return centres[0][mask]

    def locate(points):
        """Compact location payload: sampled points + centre + extent."""
        pts = np.asarray(points, dtype=float).reshape(-1, 3)
        if len(pts) == 0:
            return None
        total = len(pts)
        if total > MAX_LOCATION_POINTS:
            pts = pts[np.linspace(0, total - 1, MAX_LOCATION_POINTS).astype(int)]
        lo, hi = pts.min(axis=0), pts.max(axis=0)
        return {"points": np.round(pts, 3).tolist(), "total": int(total),
                "center": np.round((lo + hi) / 2, 3).tolist(), "extent": round(float(np.linalg.norm(hi - lo)), 3)}

    def add(iid, severity, title, detail, count=0, location=None):
        issues.append({"id": iid, "severity": severity, "title": title, "detail": detail,
                       "count": int(count), "location": location})

    if holes or boundary_edges:
        add("holes", "critical", f"{holes} open hole{'s' if holes != 1 else ''}",
            f"{boundary_edges} boundary edges are not shared by two faces. Slicers cannot tell inside from outside.", holes,
            locate(mesh.vertices[boundary_verts]))
    if nonmanifold_edges:
        add("nonmanifold", "critical", "Non-manifold edges",
            f"{nonmanifold_edges} edges are shared by three or more faces. These create ambiguous solids.", nonmanifold_edges,
            locate(mesh.vertices[nm_verts]))
    if not is_winding and f_count > 0:
        if turned_faces:
            add("winding", "warning", f"{turned_faces:,} face{'s' if turned_faces != 1 else ''} turned the wrong way",
                "These faces point the opposite way to the faces around them, so the slicer cannot tell "
                "inside from outside there. Repair turns them round.", turned_faces,
                locate(face_centers_of(turned_mask)))
        else:
            add("winding", "warning", "Inconsistent face winding",
                "Neighbouring triangles point in opposite directions; normals will flip across the surface. "
                "Repair turns them round.")
    if inverted:
        add("inverted", "warning", "Inside-out mesh",
            "All normals point inward. The slicer would treat the model as a cavity. Repair turns it the right way out.")
    if inside_out_shells:
        add("inside_out", "warning",
            f"{inside_out_shells} piece{'s are' if inside_out_shells != 1 else ' is'} inside out",
            f"Every face of {'these pieces' if inside_out_shells != 1 else 'this piece'} points inward, so the "
            "slicer treats it as a hole instead of solid and may leave it out. Repair turns it the right way out.",
            inside_out_shells, locate(face_centers_of(inside_out_mask)))
    if degenerate:
        add("degenerate", "warning", "Degenerate triangles",
            f"{degenerate} zero-area triangles (collapsed or collinear points).", degenerate,
            locate(face_centers_of(degen_mask)))
    if duplicate_faces:
        add("dupfaces", "warning", "Duplicate faces",
            f"{duplicate_faces} triangles are exact copies of another triangle.", duplicate_faces,
            locate(face_centers_of(dup_face_mask)))
    if dup_verts:
        add("dupverts", "info", "Duplicate vertices",
            f"{dup_verts} vertices share a position with another vertex; edges may not be connected.", dup_verts,
            locate(mesh.vertices[dup_vert_mask]))
    if unreferenced:
        add("unref", "info", "Unused vertices",
            f"{unreferenced} vertices are not used by any face.", unreferenced,
            locate(mesh.vertices[unref_mask]))
    if slivers:
        add("slivers", "info", "Sliver triangles",
            f"{slivers} very thin triangles (min angle < 1°) which can produce slicing artifacts. Use “Fix slivers” to merge them into their larger neighbours.", slivers,
            locate(face_centers_of(sliver_mask)))
    if bodies > 1:
        add("bodies", "info", f"{bodies} separate shells",
            "The model consists of multiple disconnected pieces. Verify this is intended.", bodies)
    # A model exactly one unit long is the signature of a file written in metres (or
    # normalised by the service that made it), so the test is "about a millimetre or
    # less", not "under one": 1.0000001 is not a different case from 0.9999999.
    if max_dim > 0 and (max_dim < TINY_MODEL_MM or max_dim > 1000.0):
        add("scale", "info", "Unusual scale",
            f"Largest dimension is {round(max_dim, 2)} mm. The source file may use different units. "
            "Use Fix scale (under Fix & shape) to set its real size.")

    # Score
    score = 100
    for it in issues:
        score -= {"critical": 35, "warning": 12, "info": 3}[it["severity"]]
    score = max(0, min(100, score))
    if is_watertight and is_winding and not inverted and not inside_out_shells:
        score = max(score, 80)

    if not issues:
        verdict = "Print ready"
    elif any(i["severity"] == "critical" for i in issues):
        verdict = "Repair required"
    elif any(i["severity"] == "warning" for i in issues):
        verdict = "Repair recommended"
    else:
        verdict = "Printable, minor cleanup available"

    return {"stats": stats, "issues": issues, "score": score, "verdict": verdict}


def compare_analyses(before: dict, after: dict) -> list:
    """Produce a list of human-readable change lines between two analyses."""
    b, a = before["stats"], after["stats"]
    lines = []

    def diff(key, label, good_when_zero=True):
        bv, av = b.get(key, 0) or 0, a.get(key, 0) or 0
        if bv != av:
            lines.append({"label": label, "before": bv, "after": av,
                          "improved": (av < bv) if good_when_zero else (av > bv)})

    diff("holes", "Open holes")
    diff("boundary_edges", "Boundary edges")
    diff("nonmanifold_edges", "Non-manifold edges")
    diff("degenerate_faces", "Degenerate faces")
    diff("duplicate_faces", "Duplicate faces")
    diff("duplicate_vertices", "Duplicate vertices")
    diff("unreferenced_vertices", "Unused vertices")
    diff("sliver_faces", "Sliver faces")
    diff("wrong_way_faces", "Faces turned the wrong way")
    diff("inside_out_shells", "Pieces inside out")
    if b.get("is_watertight") != a.get("is_watertight"):
        lines.append({"label": "Watertight", "before": b.get("is_watertight"), "after": a.get("is_watertight"),
                      "improved": bool(a.get("is_watertight"))})
    if b.get("is_winding_consistent") != a.get("is_winding_consistent"):
        lines.append({"label": "Consistent winding", "before": b.get("is_winding_consistent"),
                      "after": a.get("is_winding_consistent"), "improved": bool(a.get("is_winding_consistent"))})
    if b.get("inverted_normals") != a.get("inverted_normals"):
        lines.append({"label": "Inside-out", "before": b.get("inverted_normals"), "after": a.get("inverted_normals"),
                      "improved": not a.get("inverted_normals")})
    diff("face_count", "Faces", good_when_zero=False)
    diff("vertex_count", "Vertices", good_when_zero=False)
    return lines
