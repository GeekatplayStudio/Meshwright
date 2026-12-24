"""
Which way the faces point: the faces turned the wrong way, and the pieces that are
inside out.

A slicer decides what is solid by which way each face points. Two ways that goes wrong
are invisible in the viewport and fatal on the printer:

* **A patch of faces turned the wrong way** relative to the faces around it. The
  surface is still in one piece, but along the patch's border neighbouring faces
  disagree about which side is outside.
* **A whole piece inside out.** Every face of one shell agrees with its neighbours,
  but all of them point inwards. On a model of one piece the total volume comes out
  negative and that is easy to see. On a model of several pieces it is not: one small
  inside-out piece only makes the total a little smaller, and trimesh's own fix looks
  only at the total, so such a piece was neither reported nor turned back.

A piece pointing inwards is not always wrong. The inner wall of a hollow part is a
separate shell that points into the cavity, on purpose. So a piece counts as inside
out only when it points inwards and is not itself inside another piece.
"""
import numpy as np
import trimesh
from scipy import sparse
from scipy.sparse.csgraph import connected_components
from trimesh.grouping import group_rows

from engine import memory as MEM

# A piece with holes still has a meaningful volume sign while its holes are small:
# no more than this share of its edges open.
NEARLY_CLOSED = 0.02
# Pieces this small (share of all faces) are not worth a ray test each.
MAX_SUSPECTS = 200


def bodies(mesh: trimesh.Trimesh):
    """(count, label per face): the pieces of the model, joined through shared vertices."""
    faces = np.asarray(mesh.faces, np.int64)
    n = len(mesh.vertices)
    if len(faces) == 0:
        return 0, np.zeros(0, np.int64)
    a = faces.ravel()
    b = np.roll(faces, -1, axis=1).ravel()
    graph = sparse.coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(n, n))
    _, vertex_label = connected_components(graph, directed=False)
    used, face_label = np.unique(vertex_label[faces[:, 0]], return_inverse=True)
    return len(used), face_label.astype(np.int64)


def wrong_way_faces(mesh: trimesh.Trimesh, labels=None) -> np.ndarray:
    """
    Mask of faces turned the wrong way relative to the rest of their piece.

    Faces that agree with their neighbours form patches; within each piece the largest
    patch is taken as right, and every other patch, being separated from it by edges
    the two sides walk the same way, as turned.
    """
    faces = np.asarray(mesh.faces, np.int64)
    count = len(faces)
    turned = np.zeros(count, bool)
    if count < 2:
        return turned
    directed = np.asarray(mesh.edges, np.int64)            # row r belongs to face r // 3
    pairs = group_rows(np.asarray(mesh.edges_sorted), require_count=2)
    if len(pairs) == 0:
        return turned
    pairs = np.asarray(pairs, np.int64)
    same_way = (directed[pairs[:, 0]] == directed[pairs[:, 1]]).all(axis=1)
    if not same_way.any():
        return turned
    agree = pairs[~same_way] // 3
    graph = sparse.coo_matrix((np.ones(len(agree), np.int8), (agree[:, 0], agree[:, 1])), shape=(count, count))
    _, patch = connected_components(graph, directed=False)
    if labels is None:
        _, labels = bodies(mesh)
    size = np.bincount(patch)
    # A patch lies within one piece, since its faces are joined by shared edges.
    patch_body = np.zeros(len(size), np.int64)
    patch_body[patch] = labels
    # The largest patch of each piece: patches by size, the first one met per piece.
    by_size = np.argsort(-size, kind="stable")
    bodies_seen, first = np.unique(patch_body[by_size], return_index=True)
    best = np.zeros(int(labels.max()) + 1, np.int64)
    best[bodies_seen] = by_size[first]
    return patch != best[labels]


def _signed_volumes(mesh, labels, count):
    tri = np.asarray(mesh.triangles, np.float64)
    centre = tri.reshape(-1, 3).mean(axis=0)               # nearer the model: less rounding
    t = tri - centre
    six = np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2]))
    return np.bincount(labels, weights=six, minlength=count) / 6.0


def inside_out_bodies(mesh: trimesh.Trimesh, labels=None, count=None, boundary_rows=None) -> np.ndarray:
    """
    Ids of the pieces that point inwards and are not the inner wall of a cavity.

    Only pieces closed, or with holes small enough for their volume to mean something,
    are judged. `boundary_rows` (rows of mesh.edges_sorted used by one face) can be
    passed in when the caller already has them.
    """
    if len(mesh.faces) == 0:
        return np.zeros(0, np.int64)
    if labels is None or count is None:
        count, labels = bodies(mesh)
    volume = _signed_volumes(mesh, labels, count)
    edges_per_body = np.bincount(labels, minlength=count) * 3.0
    if boundary_rows is None:
        sorted_edges = np.asarray(mesh.edges_sorted)
        keys = trimesh.grouping.hashable_rows(sorted_edges)
        _, inverse, counts = np.unique(keys, return_inverse=True, return_counts=True)
        boundary_rows = np.flatnonzero(counts[inverse] == 1)
    open_edges = np.bincount(labels[np.asarray(boundary_rows, np.int64) // 3], minlength=count)
    judged = open_edges <= NEARLY_CLOSED * edges_per_body
    suspects = np.flatnonzero(judged & (volume < 0))
    if not len(suspects):
        return suspects
    if count == 1:
        return suspects
    # Biggest first; tiny crumbs beyond the first couple of hundred are left alone.
    suspects = suspects[np.argsort(volume[suspects])][:MAX_SUSPECTS]
    faces = np.asarray(mesh.faces, np.int64)
    vertices = np.asarray(mesh.vertices, np.float64)
    first_face = np.full(count, -1, np.int64)
    first_face[labels[::-1]] = np.arange(len(labels))[::-1]
    points = vertices[faces[first_face[suspects]]].mean(axis=1)
    # Is each suspect inside another piece? Count crossings of other pieces along a few
    # rays; an odd count on most of them means it sits in a cavity.
    directions = np.array([[0.5773, 0.5774, 0.5774], [-0.6, 0.48, 0.64], [0.36, -0.8, 0.48]])
    votes = np.zeros(len(suspects))
    MEM.need_rays(mesh)
    for d in directions:
        d = d / np.linalg.norm(d)
        origins = points
        rays = np.tile(d, (len(points), 1))
        tri_idx, ray_idx = mesh.ray.intersects_id(origins, rays, multiple_hits=True, return_locations=False)
        tri_idx, ray_idx = np.asarray(tri_idx, np.int64), np.asarray(ray_idx, np.int64)
        other = labels[tri_idx] != suspects[ray_idx]
        crossings = np.bincount(ray_idx[other], minlength=len(suspects))
        votes += crossings % 2
    inside_something = votes >= 2
    return suspects[~inside_something]


def fix_orientation(mesh: trimesh.Trimesh) -> dict:
    """
    Turn wrong-way patches and inside-out pieces the right way, in place.

    Returns {"turned_faces": patches turned to agree with their piece,
             "inside_out_pieces": pieces turned the right way out}.
    """
    before = mesh.faces.copy()
    trimesh.repair.fix_winding(mesh)
    turned_faces = int((np.asarray(mesh.faces) != before).any(axis=1).sum())
    count, labels = bodies(mesh)
    wrong = inside_out_bodies(mesh, labels, count)
    if len(wrong):
        flip = np.isin(labels, wrong)
        faces = np.asarray(mesh.faces).copy()
        faces[flip] = faces[flip][:, ::-1]
        mesh.faces = faces
    return {"turned_faces": turned_faces, "inside_out_pieces": int(len(wrong))}
