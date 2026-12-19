import os

import numpy as np
import trimesh

from engine import axes, filament_colours, text_numbers
from engine.indexing import duplicate_mask
from engine.validation import ValidationError
from engine.texture.companion_detector import (
    decode_fbx_textures,
    extract_embedded_textures,
    fbx_texture_blobs,
)
from engine.texture.uv_channel import from_vertex_uv


text_numbers.teach_trimesh()             # or a large OBJ or text STL never finishes opening


def _as_array(index_list, count: int) -> np.ndarray:
    """
    A ufbx index list as a numpy array.

    Uint32List exposes only __len__ and __getitem__ — no buffer protocol and no
    slicing — so numpy has to pull the values out one at a time whichever way we
    ask. fromiter does it in a single pass with the length known up front, which is
    measurably quicker than np.array on the fifteen million indices a dense model
    carries.
    """
    return np.fromiter(index_list, dtype=np.uint32, count=count)

try:
    import pymeshlab as ml
    HAS_PYMESHLAB = True
except ImportError:
    HAS_PYMESHLAB = False

try:
    import ufbx
    HAS_UFBX = True
except ImportError:
    HAS_UFBX = False


def _fan_triangulate(u_mesh, pin=None) -> np.ndarray:
    """
    Corner positions of the triangles a fan-triangulated FBX mesh produces.

    Returns a flat array indexing into the mesh's own index buffers, so the caller
    can apply it to positions and UVs alike. A polygon of n corners starting at b
    becomes n-2 triangles (b, b+1, b+2), (b, b+2, b+3), …

    Nearly every FBX in the wild is uniformly triangles or uniformly quads, so the
    common cases are built with array arithmetic; only a mesh that genuinely mixes
    polygon sizes falls back to per-face work, and even then it is grouped by size
    rather than iterated corner by corner.
    """
    pin = pin if pin is not None else (lambda obj: obj)
    polygons = pin(u_mesh.faces)        # one list for both passes; see _load_fbx
    begins = np.fromiter((f.index_begin for f in polygons), dtype=np.int64,
                         count=u_mesh.num_faces)
    sizes = np.fromiter((f.num_indices for f in polygons), dtype=np.int64,
                        count=u_mesh.num_faces)

    usable = sizes >= 3                      # points and lines carry no surface
    begins, sizes = begins[usable], sizes[usable]
    if len(sizes) == 0:
        return np.zeros(0, dtype=np.int64)

    per_face = sizes - 2                     # triangles each polygon becomes
    first_tri = np.concatenate([[0], np.cumsum(per_face)[:-1]])
    corners = np.empty(int(per_face.sum()) * 3, dtype=np.int64)

    for size in np.unique(sizes):
        group = sizes == size
        step = np.arange(size - 2, dtype=np.int64)
        # One polygon's fan, as offsets from its first corner: (size-2, 3).
        fan = np.stack([np.zeros_like(step), step + 1, step + 2], axis=1)

        source = (begins[group][:, None, None] + fan[None]).reshape(-1)
        # Scatter rather than concatenate, so triangles stay in face order even when
        # a mesh mixes polygon sizes.
        target = (first_tri[group][:, None] + step[None]) * 3
        target = (target[:, :, None] + np.arange(3)).reshape(-1)
        corners[target] = source
    return corners


# How long one FBX may take to parse in the helper before it is given up on. A
# quarter-gigabyte scan export parses in well under a minute; ten is for a slow disk.
FBX_TIMEOUT_S = 600

_FBX_WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_fbx_worker.py")


class FbxReaderCrashed(RuntimeError):
    """The FBX reader died on this file — in its own process, so Meshwright did not."""


class UnreadableModel(ValidationError, RuntimeError):
    """
    A file Meshwright cannot open, with a message written for the person, saying
    what to do. A ValidationError so every surface shows its words as they are; a
    RuntimeError too, which is what load_model has always raised for a bad file.
    """


# What PyMeshLab is still asked to read. It runs in this process, and on a damaged
# file of a format it only half knows it can take the whole program down: a corrupt
# FBX ended in an access violation, a truncated STL in a loop that never finished.
# Every other format has a reader of its own above it (ufbx, Meshwright's 3MF reader,
# trimesh), so MeshLab is only for the two that have nothing else.
MESHLAB_FORMATS = {".dae", ".3ds"}

# Text formats whose files are not always UTF-8: an OBJ or ASCII STL written by an
# older Windows program is often in the Windows code page, and its comments and
# names ("# Modèle créé par Zoë", "solid Pièce") are then not valid UTF-8.
TEXT_FORMATS = {".obj", ".stl", ".off", ".ply"}


def _decode(data: bytes) -> str:
    """Text as the file meant it: UTF-8, else the Windows code page, else Latin-1 (never fails)."""
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


def _check_stl(file_path: str) -> bool:
    """
    Is this STL text (True) or binary (False)? Raises UnreadableModel for a binary
    STL that is not all there.

    A binary STL says how many triangles it holds, and each takes exactly 50 bytes
    after an 84-byte header, so a file cut short by a failed download is plain to
    see — and worth saying so, because no reader can open it, and handed to one
    that tries anyway it hung Meshwright for good.
    """
    name = os.path.basename(file_path)
    size = os.path.getsize(file_path)
    if size == 0:
        raise UnreadableModel(f"{name} is empty: it holds no model at all. Download or export it again.")
    with open(file_path, "rb") as handle:
        head = handle.read(84)
    if len(head) == 84 and 84 + 50 * int.from_bytes(head[80:84], "little") == size:
        return False                     # binary, and complete (even if its header says "solid")
    # Text STL starts with "solid" and never holds a zero byte; a binary one whose
    # header happens to start with "solid" (some CAD programs do) still has zero
    # bytes in its triangle count or its first triangle.
    if head.lstrip()[:5].lower() == b"solid" and b"\x00" not in head:
        return True
    raise UnreadableModel(f"This STL is incomplete (the file stops part-way): {name}. "
                          "Download or export it again.")


def _text_source(file_path: str, ext: str):
    """
    The file for trimesh to read, decoded here when it is text that is not UTF-8.

    trimesh decodes a text file as UTF-8 and, when that fails, asks charset_normalizer
    to guess — which is not installed, so a Windows-code-page OBJ failed outright and
    went on to a reader that drops its texture coordinates. Returns None when the
    file is UTF-8 (or binary) and trimesh can be given the path as always; otherwise
    (file object, file type).
    """
    import codecs
    import io

    if ext == ".stl" and not _check_stl(file_path):
        return None                      # binary: nothing to decode
    if ext == ".ply":
        # Only the header of a PLY is text; a binary body must stay as it is. The
        # header is re-written as UTF-8, which is what trimesh reads it as.
        with open(file_path, "rb") as handle:
            start = handle.read(1 << 20)
        end = start.find(b"end_header")
        if end < 0:
            return None
        try:
            start[:end].decode("utf-8")
            return None
        except UnicodeDecodeError:
            pass
        with open(file_path, "rb") as handle:
            data = handle.read()
        return io.BytesIO(_decode(data[:end]).encode("utf-8") + data[end:]), "ply"

    # UTF-8 or not, checked a block at a time, so a large file is not held twice over.
    check = codecs.getincrementaldecoder("utf-8")()
    try:
        with open(file_path, "rb") as handle:
            while block := handle.read(1 << 24):
                if not block.isascii():
                    check.decode(block)
        check.decode(b"", final=True)
        return None
    except UnicodeDecodeError:
        pass
    with open(file_path, "rb") as handle:
        return io.StringIO(_decode(handle.read())), ext[1:]


class _TextResolver(trimesh.resolvers.FilePathResolver):
    """Finds an OBJ's material file and textures beside it, decoding a material file as _decode does."""

    def get(self, name):
        data = super().get(name)
        if isinstance(data, bytes) and str(name).lower().endswith(".mtl"):
            return _decode(data)
        return data


def _load_fbx(file_path: str) -> tuple[trimesh.Trimesh | None, dict, str | None]:
    """
    Parse an FBX in a helper process, and hand back what _read_fbx would have.

    ufbx is native code, and its Python binding does not always survive its own
    cleanup: on a large scene, freeing it faults a few times in ten no matter what
    order things are released in (see _read_fbx). In this process that would close
    the Meshwright window, and the file browser parses FBX files merely to draw their
    picture — so looking into a folder could take the whole program down, with
    whatever was open in it. The helper reads the file, writes plain arrays, and
    leaves without freeing anything, so the fault never gets the chance to happen;
    and if some other file crashes it outright, that is an exit code here and a
    message on screen rather than a closed window. QuadriFlow and xatlas run the
    same way for the same reason.

    If no child process can be started at all, the file is read here instead.
    """
    import subprocess
    import tempfile

    from engine.runtime import subprocess_flags, worker_argv

    work = tempfile.mkdtemp(prefix="meshwright-fbx-")
    out_path = os.path.join(work, "out.npz")
    try:
        try:
            proc = subprocess.run(worker_argv("fbx", _FBX_WORKER, os.path.abspath(file_path), out_path),
                                  capture_output=True, timeout=FBX_TIMEOUT_S, check=False,
                                  **subprocess_flags())
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                f"Reading this FBX took longer than {FBX_TIMEOUT_S // 60} minutes and was "
                "stopped. Re-export it as GLB or OBJ and open that instead.") from None
        except (OSError, ValueError):
            return _read_fbx(file_path)

        if proc.returncode != 0 or not os.path.exists(out_path):
            detail = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            if proc.returncode in (1, 2) and detail:
                raise RuntimeError(detail[-1])      # an ordinary Python error, reported as one
            raise FbxReaderCrashed(
                "The FBX reader crashed on this file. Meshwright is fine; the file is not "
                "opened. Re-export it from the program that made it — as GLB or OBJ if "
                "that program offers them — and open that instead.")
        return _unpack_fbx(out_path)
    finally:
        for name in os.listdir(work) if os.path.isdir(work) else ():
            try:
                os.remove(os.path.join(work, name))
            except OSError:
                pass
        try:
            os.rmdir(work)
        except OSError:
            pass


def _pack_fbx(result, out_path: str) -> None:
    """Write what _read_fbx returned as plain arrays, for the parent to read back."""
    mesh, blobs, declared = result
    arrays = {"declared": np.array(declared or ""), "has_mesh": np.array(mesh is not None)}
    if mesh is not None:
        arrays["vertices"] = np.asarray(mesh.vertices, dtype=np.float64)
        arrays["faces"] = np.asarray(mesh.faces, dtype=np.int64)
        uv = getattr(getattr(mesh, "visual", None), "uv", None)
        if uv is not None:
            arrays["uv"] = np.asarray(uv, dtype=np.float64)
    for channel, source in (blobs or {}).items():
        if channel == "__unused__":
            arrays["unused"] = np.array(int(source))
        elif isinstance(source, bytes):
            arrays["blob_" + channel] = np.frombuffer(source, dtype=np.uint8)
        else:
            arrays["path_" + channel] = np.array(str(source))
    np.savez(out_path, **arrays)


def _unpack_fbx(path: str) -> tuple[trimesh.Trimesh | None, dict, str | None]:
    """Read back what _pack_fbx wrote, in the same shape as _read_fbx's answer."""
    with np.load(path, allow_pickle=False) as data:
        declared = str(data["declared"]) or None
        mesh = None
        if bool(data["has_mesh"]):
            mesh = trimesh.Trimesh(vertices=data["vertices"], faces=data["faces"], process=False)
            if "uv" in data.files:
                mesh.visual = trimesh.visual.TextureVisuals(uv=data["uv"])
        blobs = {}
        for key in data.files:
            if key.startswith("blob_"):
                blobs[key[5:]] = data[key].tobytes()
            elif key.startswith("path_"):
                blobs[key[5:]] = str(data[key])
        if "unused" in data.files:
            blobs["__unused__"] = int(data["unused"])
    return mesh, blobs, declared


def _read_fbx(file_path: str, hold=None) -> tuple[trimesh.Trimesh | None, dict, str | None]:
    """
    Parse an FBX with ufbx, and get out of the scene's way. Runs in the helper; see
    _load_fbx for why not here.

    Returns (mesh, texture sources, declared up axis). Everything ufbx owns stays inside this function:
    the mesh is built from copies, and the textures come back as raw bytes or paths
    rather than decoded images.

    That last part is not tidiness. Allocating a large image while the ufbx scene is
    still alive corrupts its teardown, and the process dies with an access violation
    the moment the scene is freed — an 8192x8192 JPEG embedded in a 228 MB FBX does it
    every time, deterministically, and with no Python traceback to show for it.
    Copying the bytes out costs a few megabytes, and decoding once the scene has gone
    is reliable. Keeping the scene a local of this function is what guarantees that
    ordering, so it should not be hoisted back into load_model.

    Every ufbx object reached on the way is pinned — kept alive in one list until the
    scene is done with — and that is not tidiness either. The Python binding (ufbx
    0.0.5, the newest there is) frees something it still needs when a temporary
    wrapper is dropped: ask a freed material for its `.pbr` maps, or a freed mesh for
    its `.vertex_position`, and the next object of that kind it hands out points at
    released memory. `scene.materials[0].pbr` twice in a row is enough to kill the
    process. Two Tripo FBX exports did it in the file browser on every look, with no
    Python traceback and the whole window gone. Holding every wrapper means nothing
    is freed while the scene is in use; the cost is a few thousand small objects.

    Freeing the scene afterwards is still not safe: on the 258-mesh swamp scene it
    faulted in about one run in four, in every release order tried. So the helper
    passes `hold`, a list it keeps until it leaves with os._exit, and the scene and
    its wrappers go into that instead of being freed at all. Without `hold` — only
    when no helper could be started — they are released here and the risk is taken.
    """
    pinned = [] if hold is None else hold

    def pin(obj):
        pinned.append(obj)
        return obj

    scene = pin(ufbx.load_file(file_path))
    try:
        return _read_fbx_scene(scene, file_path, pin)
    finally:
        if hold is None:
            # Wrappers first, then the scene they point into.
            del pinned[1:]
            pinned.clear()
        del pin
        scene = None


def _fbx_placements(u_m, pin) -> list:
    """(3x3 matrix, translation) for every place a mesh stands in its scene; identity if none."""
    placements = []
    try:
        for node in pin(u_m.instances):
            matrix = pin(pin(node).geometry_to_world)
            columns = [pin(getattr(matrix, name)) for name in ("c0", "c1", "c2", "c3")]
            values = np.array([[c.x, c.y, c.z] for c in columns], dtype=np.float64)
            if np.isfinite(values).all() and abs(np.linalg.det(values[:3].T)) > 1e-12:
                placements.append((values[:3].T.copy(), values[3].copy()))
    except Exception:
        placements = []                      # an FBX whose nodes cannot be read still opens
    return placements or [(np.eye(3), np.zeros(3))]


def _read_fbx_scene(scene, file_path: str, pin) -> tuple[trimesh.Trimesh | None, dict, str | None]:
    """The body of _load_fbx: everything it reads goes through `pin` first."""
    mesh = None
    all_verts, all_faces, all_uvs = [], [], []
    v_offset = 0

    for u_m in pin(scene.meshes):
        pin(u_m)
        if u_m.num_faces == 0:
            continue
        positions = pin(u_m.vertex_position)
        uv_attr = pin(u_m.vertex_uv)
        pos_vals = np.frombuffer(pin(positions.values), dtype=np.float64).reshape(-1, 3)
        has_uv = uv_attr.exists and len(pin(uv_attr.values)) > 0
        v_idx = _as_array(pin(positions.indices), u_m.num_indices)
        uv_idx = _as_array(pin(uv_attr.indices), u_m.num_indices) if has_uv else None

        # FBX polygons are not necessarily triangles. Fan-triangulate them, which is
        # what an exporter would have done, rather than reshaping blindly and raising
        # on the first quad.
        if u_m.num_indices == u_m.num_triangles * 3:
            corners = None                      # already triangles
        else:
            corners = _fan_triangulate(u_m, pin)

        tri_v_idx = v_idx if corners is None else v_idx[corners]
        tri_uv_idx = None
        if has_uv:
            tri_uv_idx = uv_idx if corners is None else uv_idx[corners]

        if has_uv and tri_uv_idx is not None:
            uv_vals = np.frombuffer(uv_attr.values, dtype=np.float64).reshape(-1, 2)
            keys = (tri_v_idx.astype(np.uint64) << 32) | tri_uv_idx.astype(np.uint64)
            uniq_keys, inv = np.unique(keys, return_inverse=True)

            sub_v_idx = (uniq_keys >> 32).astype(np.int64)
            sub_uv_idx = (uniq_keys & 0xFFFFFFFF).astype(np.int64)
            local, local_uv, local_faces = pos_vals[sub_v_idx], uv_vals[sub_uv_idx], inv.reshape(-1, 3)
        else:
            local, local_uv, local_faces = pos_vals, None, tri_v_idx.reshape(-1, 3)

        # The numbers stored in a mesh are in its own space; where it stands in the
        # scene — turned, scaled, moved — is on the node that places it. Many exporters
        # (Blender among them) write a figure lying down and put the quarter turn that
        # stands it up on that node, so reading the mesh alone lays every such model on
        # its back. One mesh placed several times is one copy per placement.
        for rotate, shift in _fbx_placements(u_m, pin):
            placed = local @ rotate.T + shift
            faces_here = local_faces if np.linalg.det(rotate) > 0 else local_faces[:, ::-1]
            all_verts.append(placed)
            if local_uv is not None:
                all_uvs.append(local_uv)
            all_faces.append(faces_here + v_offset)
            v_offset += len(placed)

    if all_verts:
        # vstack copies, so nothing handed back still points into ufbx's memory.
        mesh = trimesh.Trimesh(vertices=np.vstack(all_verts), faces=np.vstack(all_faces),
                               process=False)
        if all_uvs:
            mesh.visual = trimesh.visual.TextureVisuals(uv=np.vstack(all_uvs))

    # An FBX states which way is up in its own header; the caller stands the model
    # up with it. It is read here because only here is the scene still alive, and it
    # is returned rather than applied so that everything that opens an FBX — the file
    # browser included — turns it the same way, once.
    declared = {"POSITIVE_X": "x", "NEGATIVE_X": "x", "POSITIVE_Y": "y", "NEGATIVE_Y": "y",
                "POSITIVE_Z": "z", "NEGATIVE_Z": "z"}.get(pin(pin(pin(scene.settings).axes).up).name)

    return mesh, (fbx_texture_blobs(scene, file_path, pin) if mesh is not None else {}), declared


def _fbx_failure(file_path: str, error: Exception) -> str:
    """What to tell the person when the FBX reader could not read their file."""
    name, reason = os.path.basename(file_path), str(error).strip()
    if "Re-export" in reason:            # the helper's own messages already say what to do
        return f"Could not open '{name}': {reason}"
    return (f"Could not open '{name}': the FBX reader could not read it ({reason or type(error).__name__}). "
            "The file may be damaged, or written in a way Meshwright cannot follow. Re-export it from the "
            "program that made it — as GLB or OBJ if that program offers them — and open that instead.")


def _keep_point_colours(scene) -> None:
    """
    A GLB can colour its points and name a material as well, as Blender and ComfyUI write
    it. trimesh keeps such colours beside the material, where joining the parts loses them.
    In a file with no texture they are the model's colours, so they are made so here.
    (Beside a texture they are only a tint on it: the texture stays the colour.)
    """
    parts = list(scene.geometry.values()) if isinstance(scene, trimesh.Scene) else [scene]
    found = []
    for part in parts:
        visual = getattr(part, "visual", None)
        if getattr(visual, "kind", None) != "texture":
            continue
        if getattr(visual, "uv", None) is not None:
            return
        colours = visual.vertex_attributes["color"] if "color" in visual.vertex_attributes.data else None
        if colours is not None and len(colours) == len(part.vertices):
            found.append((part, np.asarray(colours)))
    for part, colours in found:
        if colours.dtype.kind == "f":
            colours = np.clip(colours * 255.0 + 0.5, 0, 255)
        elif colours.dtype == np.uint16:
            colours = colours >> 8
        part.visual = trimesh.visual.ColorVisuals(mesh=part, vertex_colors=colours.astype(np.uint8))


def load_model(file_path: str, log=None, with_stats: bool = True,
               keep=None) -> tuple[trimesh.Trimesh, dict]:
    """
    Loads any 3D model (BLEND, OBJ, FBX, GLB, GLTF, STL, PLY, 3DS, DAE, 3MF, OFF, etc.)
    and returns a normalized trimesh.Trimesh object along with metadata statistics.

    `with_stats=False` skips the summary, which costs a watertightness, volume and
    area pass over the whole mesh — seconds on a multi-million-face model, and
    wasted on a caller that is about to run the full diagnostics anyway.
    """
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"File not found: {file_path}")

    ext = os.path.splitext(file_path)[1].lower()
    mesh = None
    fbx_maps = {}                       # what the FBX declares on its own materials
    fbx_blobs = {}                      # ...before it has been decoded, see _load_fbx
    declared_up = None                  # which way the file itself says is up, if it says
    # Every log call in here passes a level, so the stand-in has to accept one too —
    # otherwise load_model() without a logger dies on the first message it writes.
    log = log or (lambda *a, **k: None)
    log(f"Reading {os.path.basename(file_path)} ({os.path.getsize(file_path) / 1e6:.1f} MB)")

    if ext == ".blend":
        from engine.blend_import import load_blend

        # The intermediate GLB has already passed through normalization and UV
        # extraction. Keep that metadata and report the original project name.
        mesh = load_blend(file_path, log, keep=keep)
        return mesh, get_mesh_stats(mesh, file_path) if with_stats else {}

    # Strategy 1: For FBX files, use fast native ufbx parser with full UV support
    if ext == ".fbx" and HAS_UFBX:
        try:
            log("Parsing FBX with ufbx (fast native)")
            mesh, fbx_blobs, declared_up = _load_fbx(file_path)
        except Exception as e:
            log(f"ufbx parser error: {e}", "warn")
            # Nothing after this reads FBX safely: trimesh cannot read it at all, and
            # handing a file the FBX reader choked on to MeshLab, in this process, ended
            # in an access violation that closed the window. So it stops here, plainly.
            raise UnreadableModel(_fbx_failure(file_path, e)) from e

        # The scene is out of scope now, and only here is it safe to turn what it
        # declared into images (see _load_fbx). Nothing else in the pipeline would
        # ever see them: trimesh cannot open FBX at all, and a file that embeds its
        # artwork has no companion images beside it for the folder scan to find.
        if fbx_blobs:
            fbx_maps = decode_fbx_textures(fbx_blobs, log)

    # Only the objects the person kept, each still where the file put it.
    #
    # Deliberately outside the fallback chain below: a chosen set that cannot be
    # honoured has to fail and say so. Letting it fall through to the loaders that
    # cannot filter would quietly hand back the whole scene — the studio floor and
    # all — which is the exact thing the choosing was for.
    #
    # A 3MF's objects are listed by Meshwright's own reader (scene_parts.list_parts), so
    # the names chosen are its names, and the same reader opens them, colours and all.
    # A file it cannot follow was listed by trimesh, and assemble() opens that instead.
    file_rgb = None                     # one colour per face, straight from the file
    if mesh is None and keep is not None:
        reader_trouble = None
        if ext == ".3mf":
            from engine import threemf
            try:
                log("Parsing 3MF (the chosen objects)")
                read = threemf.read(file_path, log, keep=keep)
                mesh = trimesh.Trimesh(vertices=read.vertices, faces=read.faces, process=False)
                file_rgb = read.face_rgb
                if read.note:
                    log(read.note)
            except threemf.NotInFile:
                raise
            except Exception as e:
                reader_trouble = e
                log(f"Meshwright's 3MF reader could not follow this file ({e}); opening the chosen "
                    "objects the standard way, without their colours.", "warn")
                mesh = None
        if mesh is None:
            from engine.scene_parts import assemble
            try:
                mesh = assemble(file_path, keep)
            except ValueError:
                if reader_trouble is None:
                    raise
                # The list came from Meshwright's reader, so the names chosen are its names,
                # which the standard reader does not use. Say what to do instead of
                # "not in this file" about objects the person can see in the list.
                raise ValueError(
                    "Meshwright could not open just the chosen objects from this 3MF "
                    f"({reader_trouble}). Open the whole file instead (tick every object), "
                    "then remove what you do not need.") from reader_trouble

    # 3MF is read by Meshwright's own reader, because trimesh drops every colour a 3MF
    # can carry — a model painted in Bambu Studio would open grey — and reading the
    # colours beside trimesh's geometry would leave no way to tell which triangle each
    # belongs to. It is also several times quicker on a large file. Anything it does
    # not follow goes on to trimesh exactly as before, only without colours.
    if mesh is None and ext == ".3mf":
        from engine import threemf
        try:
            log("Parsing 3MF")
            read = threemf.read(file_path, log)
            mesh = trimesh.Trimesh(vertices=read.vertices, faces=read.faces, process=False)
            file_rgb = read.face_rgb
            if read.note:
                log(read.note)
        except Exception as e:
            log(f"Meshwright's 3MF reader could not follow this file ({e}). Reading it the "
                "standard way instead, which opens the shape but not its colours.", "warn")
            mesh = None

    # Strategy 2: Standard Trimesh loader (handles STL, OBJ, GLB, GLTF, PLY, 3MF, DAE, OFF, etc.)
    if mesh is None:
        # Before any reader is let near it: a binary STL that stops part-way is refused
        # here with a plain message, and a text file that is not UTF-8 is decoded here
        # (see _text_source). Errors from this are the person's answer, not a fallback.
        source = _text_source(file_path, ext) if ext in TEXT_FORMATS else None
        try:
            log("Parsing with trimesh")
            # An OBJ's material file is found the usual way, but decoded the way the OBJ is.
            extra = {"resolver": _TextResolver(file_path)} if ext == ".obj" else {}
            if source is not None:
                log("The file is not UTF-8 text; reading it in the Windows code page", "info")
                stream, file_type = source
                loaded = trimesh.load(stream, file_type=file_type, force='mesh', skip_materials=False,
                                      process=False, **extra)
            elif ext in (".glb", ".gltf"):
                loaded = trimesh.load(file_path, skip_materials=False, process=False)
                _keep_point_colours(loaded)
                if isinstance(loaded, trimesh.Scene):
                    loaded = loaded.to_mesh()
            else:
                loaded = trimesh.load(file_path, force='mesh', skip_materials=False, process=False, **extra)
            if isinstance(loaded, trimesh.Scene):
                geometries = list(loaded.geometry.values())
                if len(geometries) > 0:
                    mesh = trimesh.util.concatenate(geometries)
                else:
                    raise ValueError("Scene contains no 3D geometry.")
            elif isinstance(loaded, trimesh.Trimesh):
                mesh = loaded
        except Exception as e:
            log(f"trimesh loader failed: {e}", "warn")
            mesh = None

    # Strategy 3: PyMeshLab, for the formats nothing above reads (see MESHLAB_FORMATS)
    if mesh is None and HAS_PYMESHLAB and ext in MESHLAB_FORMATS:
        try:
            log("Parsing with MeshLab")
            ms = ml.MeshSet()
            ms.load_new_mesh(file_path)
            current = ms.current_mesh()
            v = current.vertex_matrix()
            f = current.face_matrix()
            mesh = trimesh.Trimesh(vertices=v, faces=f, process=True)
        except Exception as e:
            log(f"PyMeshLab loader failed: {e}", "warn")
            mesh = None

    if mesh is None:
        raise UnreadableModel(
            f"Meshwright could not read {os.path.basename(file_path)}. The file may be damaged, only partly "
            f"downloaded, or not really a {ext.lstrip('.').upper()} file. Download or export it again; if the "
            "program that made it offers GLB, OBJ or STL, try one of those.")

    log(f"Geometry: {len(mesh.faces):,} faces, {len(mesh.vertices):,} vertices")

    # Stand the model up if its own format says which way that is. Meshwright works
    # in Z-up throughout — viewport, build plate, reported height — and glTF, GLB and
    # FBX do not. See engine/axes.py for why nothing else is touched.
    if axes.needs_standing_up(ext, declared_up):
        axes.to_z_up(mesh)
        log(f"Turned upright: {ext[1:].upper()} files are Y-up, Meshwright works in Z-up")

    # Texture data is lifted off the mesh before any welding happens, because both
    # pieces are about to be invalidated by it: UVs move to a per-corner array (which
    # survives vertex merging untouched), and the material's images are cached for
    # the texture engine. What stays behind is pure geometry.
    corner_uv = from_vertex_uv(mesh.faces, getattr(getattr(mesh, "visual", None), "uv", None))
    embedded = extract_embedded_textures(mesh)
    # What the FBX itself declares outranks anything read off the trimesh visual. The
    # visual built for an FBX is a bare TextureVisuals carrying UVs, whose default
    # material reports a 2x2 stub as its image — and a stub that arrives first would
    # otherwise keep the real map out, then be discarded as a placeholder further
    # down, leaving a fully textured model looking as though it had none.
    embedded.update(fbx_maps)
    # Vertex and face colours go the same way: one colour per face, held beside the
    # geometry, so a painted scan or a coloured PLY can still be prepared for a
    # multi-filament printer after the visual is gone.
    face_rgb = filament_colours.from_visual(mesh)
    mesh.visual = trimesh.visual.ColorVisuals()
    if face_rgb is None and ext == ".stl":
        # An STL saved by Meshwright (or MeshLab, SolidView...) with a colour tucked in
        # beside every triangle. Only believed when it is still one colour per face.
        from engine import colour_export
        saved = colour_export.read_stl_colours(file_path)
        if saved is not None and len(saved) == len(mesh.faces):
            face_rgb = saved
    if face_rgb is None and file_rgb is not None and len(file_rgb) == len(mesh.faces):
        face_rgb = file_rgb             # a 3MF's own colours, read with its geometry above
    if face_rgb is not None:
        log(f"Keeping the model's own colours: one per face, {len(face_rgb):,} faces")

    if corner_uv is not None:
        log(f"Carrying {len(corner_uv):,} face UVs beside the geometry, seams intact")

    # Now the mesh can be welded properly. Merging by position alone used to tear a
    # textured model into one shell per UV chart; with UVs held per corner it is
    # simply the right thing to do.
    mesh.merge_vertices()

    # Dropping faces has to happen one pass at a time, and each mask has to be
    # measured against the faces that are actually there when it is applied. Building
    # both up front looks tidier and is wrong: the first pass shortens the array, so
    # the second mask is then too long by however many faces the first one removed.
    def drop(keep):
        """Apply a keep-mask to the faces, the UV channel and the colours together."""
        nonlocal corner_uv, face_rgb
        keep = np.asarray(keep)
        if keep.dtype == bool and keep.all():
            return
        if corner_uv is not None:
            corner_uv = corner_uv[keep]
        if face_rgb is not None:
            face_rgb = face_rgb[keep]
        mesh.update_faces(keep)

    drop(mesh.nondegenerate_faces())
    # trimesh's own unique_faces() hashes each row; packing them into one integer
    # each answers the same question and is quicker on a dense mesh.
    drop(~duplicate_mask(np.sort(mesh.faces, axis=1)))
    mesh.remove_unreferenced_vertices()

    if corner_uv is not None and len(corner_uv) != len(mesh.faces):
        log("UV channel no longer matches the geometry after cleanup; dropping it", "warn")
        corner_uv = None

    # Handed over in metadata so every existing caller of load_model() keeps working.
    mesh.metadata["corner_uv"] = corner_uv
    mesh.metadata["face_rgb"] = face_rgb if face_rgb is not None and len(face_rgb) == len(mesh.faces) else None
    mesh.metadata["embedded_textures"] = embedded

    stats = get_mesh_stats(mesh, file_path) if with_stats else {}
    return mesh, stats


def get_mesh_stats(mesh: trimesh.Trimesh, file_path: str = "") -> dict:
    """
    Computes comprehensive structural and geometric metadata for the mesh.
    """
    is_watertight = bool(mesh.is_watertight)
    is_winding_consistent = bool(mesh.is_winding_consistent)
    
    # Calculate volume (cm³) and surface area (cm²) assuming unit is mm
    # If dimensions are in mm, 1 mm³ = 0.001 cm³, 1 mm² = 0.01 cm²
    volume_mm3 = abs(mesh.volume) if is_watertight else 0.0
    volume_cm3 = volume_mm3 / 1000.0
    area_mm2 = float(mesh.area)
    area_cm2 = area_mm2 / 100.0

    bounds = mesh.bounds.tolist() if mesh.bounds is not None else [[0, 0, 0], [0, 0, 0]]
    extents = mesh.extents.tolist() if mesh.extents is not None else [0, 0, 0]

    return {
        "filename": os.path.basename(file_path) if file_path else "model.stl",
        "file_path": file_path,
        "vertex_count": len(mesh.vertices),
        "face_count": len(mesh.faces),
        "is_watertight": is_watertight,
        "is_winding_consistent": is_winding_consistent,
        "is_manifold": is_watertight and is_winding_consistent,
        "bounds_min": [round(x, 2) for x in bounds[0]],
        "bounds_max": [round(x, 2) for x in bounds[1]],
        "dimensions_mm": [round(x, 2) for x in extents],
        "volume_cm3": round(volume_cm3, 3),
        "surface_area_cm2": round(area_cm2, 2)
    }
