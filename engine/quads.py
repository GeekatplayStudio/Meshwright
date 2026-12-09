"""
Quads: pairing triangles back into four-sided faces, and writing them out.

Meshwright holds every model as triangles, because that is what a printer needs and
what every repair works on. A modelling program wants quads. Smart retopology builds
its surface as quads and splits each one along its shorter diagonal on the way in, so
the quads are still there to be found: two triangles that share an edge and together
make a flat, nearly rectangular face.

`pair` finds them. Every pair of neighbouring triangles is scored by how far the
four-sided face they would make is from a flat rectangle, and the best pairs are
taken first. On a mesh that came from Smart retopology that recovers the quads it was
built from; on any other mesh it joins the triangles that make honest quads and leaves
the rest as triangles. Nothing is moved: this hides diagonals, it does not remesh.

Only OBJ can carry the result among the formats Meshwright writes. STL, 3MF and glTF
are triangles by definition.
"""
import os

import numpy as np
import trimesh

from engine import atomic_file

# Two triangles are one quad only if folding along their shared edge is slight...
MAX_FOLD_DEG = 25.0
# ...and no corner of the result is a spike or nearly straight.
MIN_CORNER_DEG = 25.0
MAX_CORNER_DEG = 155.0
# How much a degree of fold counts against a degree of corner error.
FOLD_WEIGHT = 2.0
# Rounds of matching. Each takes every pair that is the best choice of both its
# triangles; a handful of rounds settles all but a few stragglers.
MAX_ROUNDS = 40
UV_TOLERANCE = 1e-5
BLOCK = 200_000


def _corner_angles(p: np.ndarray) -> np.ndarray:
    """Interior angles, in degrees, at the four corners of quads given as (N, 4, 3)."""
    nxt = np.roll(p, -1, axis=1) - p
    prv = np.roll(p, 1, axis=1) - p
    nl = np.linalg.norm(nxt, axis=2)
    pl = np.linalg.norm(prv, axis=2)
    cos = np.einsum("nij,nij->ni", nxt, prv) / np.maximum(nl * pl, 1e-300)
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def candidates(mesh: trimesh.Trimesh, corner_uv=None, face_key=None):
    """
    Every pair of neighbouring triangles that could be one quad.

    Returns (pairs (E, 2) face ids, quads (E, 4) vertex ids wound like the first face,
    score (E,) — lower is squarer and flatter).
    """
    faces = np.asarray(mesh.faces, dtype=np.int64)
    empty = (np.zeros((0, 2), np.int64), np.zeros((0, 4), np.int64), np.zeros(0))
    if len(faces) < 2:
        return empty
    adj = np.asarray(mesh.face_adjacency, dtype=np.int64)
    if len(adj) == 0:
        return empty
    unshared = np.asarray(mesh.face_adjacency_unshared, dtype=np.int64)
    a, b = adj[:, 0], adj[:, 1]
    rows = np.arange(len(adj))

    # Walk face a from the corner that is not on the shared edge: (u0, x, y). The
    # quad is then u0, x, u1, y, wound the way a is.
    ka = np.argmax(faces[a] == unshared[:, :1], axis=1)
    u0 = faces[a, ka]
    x = faces[a, (ka + 1) % 3]
    y = faces[a, (ka + 2) % 3]
    kb = np.argmax(faces[b] == unshared[:, 1:2], axis=1)
    u1 = faces[b, kb]
    # Face b must run the other way along the shared edge: (u1, y, x).
    ok = (faces[b, (kb + 1) % 3] == y) & (faces[b, (kb + 2) % 3] == x)

    quads = np.stack([u0, x, u1, y], axis=1)
    v = np.asarray(mesh.vertices, dtype=np.float64)
    p = v[quads]
    angles = _corner_angles(p)
    fold = np.degrees(np.asarray(mesh.face_adjacency_angles, dtype=np.float64))

    # Convex: every corner turns the same way about the quad's own normal.
    normal = np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 1])
    turn = np.cross(np.roll(p, -1, axis=1) - p, np.roll(p, 1, axis=1) - p)
    convex = (np.einsum("nij,nj->ni", turn, normal) < 0).all(axis=1) | \
             (np.einsum("nij,nj->ni", turn, normal) > 0).all(axis=1)

    ok &= convex & (fold <= MAX_FOLD_DEG)
    ok &= (angles.min(axis=1) >= MIN_CORNER_DEG) & (angles.max(axis=1) <= MAX_CORNER_DEG)

    if corner_uv is not None and len(corner_uv) == len(faces):
        # A quad cannot straddle a seam: its two halves would disagree about the
        # texture coordinate of the corners they share.
        uv = np.asarray(corner_uv, dtype=np.float64)
        xa, ya = uv[a, (ka + 1) % 3], uv[a, (ka + 2) % 3]
        yb, xb = uv[b, (kb + 1) % 3], uv[b, (kb + 2) % 3]
        ok &= (np.abs(xa - xb).max(axis=1) <= UV_TOLERANCE) & (np.abs(ya - yb).max(axis=1) <= UV_TOLERANCE)
    if face_key is not None and len(face_key) == len(faces):
        key = np.asarray(face_key)
        ok &= key[a] == key[b]

    score = np.abs(angles - 90.0).max(axis=1) + FOLD_WEIGHT * fold
    keep = rows[ok]
    return adj[keep], quads[keep], score[keep]


def pair(mesh: trimesh.Trimesh, corner_uv=None, face_key=None) -> dict:
    """
    Join neighbouring triangles into quads where they honestly make one.

    Returns {"quads": (Q, 4) vertex ids, "quad_faces": (Q, 2) the two triangles each
    came from, "quad_corners": (Q, 4, 2) for each quad corner (face, corner) to read
    per-corner data from, "triangles": (T,) ids of the faces left as they are}.
    """
    n = len(mesh.faces)
    pairs, quads, score = candidates(mesh, corner_uv, face_key)
    taken = np.zeros(n, dtype=bool)
    chosen = []

    order = np.argsort(score, kind="stable")
    pairs, quads = pairs[order], quads[order]
    alive = np.arange(len(pairs))
    for _ in range(MAX_ROUNDS):
        if len(alive) == 0:
            break
        a, b = pairs[alive, 0], pairs[alive, 1]
        best = np.full(n, len(pairs), dtype=np.int64)
        np.minimum.at(best, a, alive)          # `alive` is in score order, so the
        np.minimum.at(best, b, alive)          # lowest index is the best pair
        mutual = (best[a] == alive) & (best[b] == alive)
        if not mutual.any():
            break
        won = alive[mutual]
        chosen.append(won)
        taken[pairs[won].ravel()] = True
        rest = alive[~mutual]
        alive = rest[~taken[pairs[rest, 0]] & ~taken[pairs[rest, 1]]]

    won = np.concatenate(chosen) if chosen else np.zeros(0, dtype=np.int64)
    won.sort()
    q, qf = quads[won], pairs[won]

    # Where each quad corner lives in the triangles it came from, for UVs.
    faces = np.asarray(mesh.faces, dtype=np.int64)
    corners = np.zeros((len(q), 4, 2), dtype=np.int64)
    for slot, side in ((0, 0), (1, 0), (2, 1), (3, 0)):
        face = qf[:, side]
        corners[:, slot, 0] = face
        corners[:, slot, 1] = np.argmax(faces[face] == q[:, slot:slot + 1], axis=1)
    return {"quads": q, "quad_faces": qf, "quad_corners": corners,
            "triangles": np.flatnonzero(~taken)}


def _text(values) -> list:
    return [f"{x:.6f}".rstrip("0").rstrip(".") for x in np.asarray(values, dtype=np.float64).tolist()]


def write_obj(mesh: trimesh.Trimesh, path: str, corner_uv=None, material=None, face_key=None) -> dict:
    """
    Write `mesh` as an OBJ of quads, with triangles only where no quad could be made.

    Texture coordinates go with it when there are any, and the base colour map beside
    it as a PNG named in a small .mtl file, which is how OBJ carries a texture.
    """
    textured = corner_uv is not None and len(corner_uv) == len(mesh.faces)
    found = pair(mesh, corner_uv if textured else None, face_key)
    quads, tris = found["quads"], found["triangles"]
    faces = np.asarray(mesh.faces, dtype=np.int64)
    vertices = np.asarray(mesh.vertices, dtype=np.float64)

    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    stem = os.path.splitext(os.path.basename(path))[0]

    image = getattr(material, "baseColorTexture", None) if (textured and material is not None) else None
    wrote_map = False
    if image is not None:
        image.save(os.path.join(folder or ".", f"{stem}.png"))
        # UTF-8, not ASCII: the file's own name is written in here, and a model called
        # "модель" or "Pièce" is as ordinary as one called "model".
        with open(os.path.join(folder or ".", f"{stem}.mtl"), "w", encoding="utf-8", newline="\n") as mtl:
            mtl.write(f"newmtl {_safe(stem)}\nKa 1 1 1\nKd 1 1 1\nKs 0 0 0\nd 1\nillum 1\nmap_Kd {stem}.png\n")
        wrote_map = True

    if textured:
        uv = np.asarray(corner_uv, dtype=np.float64)
        quad_uv = uv[found["quad_corners"][..., 0], found["quad_corners"][..., 1]]     # (Q, 4, 2)
        tri_uv = uv[tris]                                                               # (T, 3, 2)
        every = np.concatenate([quad_uv.reshape(-1, 2), tri_uv.reshape(-1, 2)])
        table, index = np.unique(np.round(every, 6), axis=0, return_inverse=True)
        index = np.asarray(index).reshape(-1) + 1
        quad_vt = index[:len(quads) * 4].reshape(-1, 4)
        tri_vt = index[len(quads) * 4:].reshape(-1, 3)

    # Written beside the target and swapped in whole, so a save that fails half-way
    # leaves the earlier file as it was (engine/atomic_file.py).
    with atomic_file.replacing(path) as part, open(part, "w", encoding="utf-8", newline="\n") as out:
        out.write(f"# Meshwright: {len(quads)} quads, {len(tris)} triangles\n")
        if wrote_map:
            out.write(f"mtllib {stem}.mtl\nusemtl {_safe(stem)}\n")
        for start in range(0, len(vertices), BLOCK):
            x, y, z = (_text(vertices[start:start + BLOCK, axis]) for axis in range(3))
            out.write("".join(f"v {a} {b} {c}\n" for a, b, c in zip(x, y, z)))
        if textured:
            for start in range(0, len(table), BLOCK):
                u, w = (_text(table[start:start + BLOCK, axis]) for axis in range(2))
                out.write("".join(f"vt {a} {b}\n" for a, b in zip(u, w)))
            for start in range(0, len(quads), BLOCK):
                rows = np.concatenate([quads[start:start + BLOCK] + 1, quad_vt[start:start + BLOCK]], axis=1).tolist()
                out.write("".join(f"f {a}/{e} {b}/{f} {c}/{g} {d}/{h}\n" for a, b, c, d, e, f, g, h in rows))
            tri_v = faces[tris] + 1
            for start in range(0, len(tris), BLOCK):
                rows = np.concatenate([tri_v[start:start + BLOCK], tri_vt[start:start + BLOCK]], axis=1).tolist()
                out.write("".join(f"f {a}/{d} {b}/{e} {c}/{f}\n" for a, b, c, d, e, f in rows))
        else:
            for start in range(0, len(quads), BLOCK):
                out.write("".join(f"f {a} {b} {c} {d}\n" for a, b, c, d in (quads[start:start + BLOCK] + 1).tolist()))
            tri_v = faces[tris] + 1
            for start in range(0, len(tris), BLOCK):
                out.write("".join(f"f {a} {b} {c}\n" for a, b, c in tri_v[start:start + BLOCK].tolist()))

    total = len(quads) + len(tris)
    return {"quads": int(len(quads)), "triangles": int(len(tris)),
            "quad_share": float(len(quads) / total) if total else 0.0,
            "has_uv": bool(textured), "texture_written": bool(wrote_map)}


def _safe(name: str) -> str:
    """A material name every OBJ reader accepts."""
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name) or "material"
