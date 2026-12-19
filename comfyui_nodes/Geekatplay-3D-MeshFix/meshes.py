"""
Models in and out of the nodes.

ComfyUI passes 3D models between nodes in two forms: MESH (points, triangles and pictures
in memory) and FILE_3D (a model file). Other node packs add a third, a trimesh object.
Meshwright opens files. So whatever comes in is written to a GLB, which keeps the texture,
and the GLB Meshwright gives back becomes ComfyUI's own MESH and FILE_3D again: both can be
connected to any other 3D node.

Needs numpy and Pillow, which every ComfyUI has. A current ComfyUI's own GLB reader and
writer are used when it has them (they keep every map); the small ones here are for older
versions, and keep the shape, the texture and the point colours.
"""
import io
import json
import os
import struct
import tempfile
import uuid

import numpy as np
from PIL import Image

from .bridge import MeshwrightError

# Anything these nodes take as a model: ComfyUI's own types, and the trimesh of other packs.
MODEL_INPUT = ("MESH,FILE_3D,FILE_3D_GLB,FILE_3D_GLTF,FILE_3D_OBJ,FILE_3D_STL,FILE_3D_FBX,FILE_3D_PLY,TRIMESH")
OPENS = {".blend", ".obj", ".fbx", ".glb", ".gltf", ".stl", ".ply", ".3ds", ".dae", ".3mf", ".off", ".zip"}


# ---------------------------------------------------------------------- folders
def _folder(kind):
    """ComfyUI's output, input or temp folder."""
    try:
        import folder_paths
        return getattr(folder_paths, f"get_{kind}_directory")()
    except Exception:
        return os.path.join(tempfile.gettempdir(), "meshwright-comfyui") if kind == "temp" else os.path.abspath(kind)


def output_dir():
    return _folder("output")


def temp_path(extension):
    """A new file name in ComfyUI's temp folder, which ComfyUI empties when it starts."""
    folder = os.path.join(_folder("temp"), "meshwright")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{uuid.uuid4().hex}{extension}")


def output_path(filename_prefix, extension, fallback="meshwright_model"):
    """A name in the output folder that no file has yet: prefix.stl, prefix_001.stl, ..."""
    folder, base = os.path.split(str(filename_prefix or "").strip().replace("\\", "/"))
    folder, base = os.path.join(output_dir(), folder), base or fallback
    os.makedirs(folder, exist_ok=True)
    path, n = os.path.join(folder, f"{base}{extension}"), 0
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f"{base}_{n:03d}{extension}")
    return os.path.abspath(path)


def find_file(file_path):
    """The file a typed path means: as written, or inside ComfyUI's input or output folder, or a sample of ours."""
    text = str(file_path or "").strip().strip('"').strip("'").strip()
    if not text or os.path.isabs(text):
        return text
    for base in (_folder("input"), output_dir(), os.path.join(os.path.dirname(os.path.abspath(__file__)), "example_workflows")):
        candidate = os.path.abspath(os.path.join(base, text))
        if os.path.isfile(candidate):
            return candidate
    return os.path.abspath(os.path.join(_folder("input"), text))


# ---------------------------------------------------------------------- pictures
def to_numpy(value):
    return value.detach().cpu().numpy() if hasattr(value, "detach") else np.asarray(value)


def to_tensor(array):
    try:
        import torch
    except ImportError:
        return array
    return torch.from_numpy(np.ascontiguousarray(array))


def image_to_pil(image):
    """The first picture of a ComfyUI IMAGE (or a PIL picture as it is)."""
    if image is None or isinstance(image, Image.Image):
        return image
    array = to_numpy(image)
    array = array[0] if array.ndim == 4 else array
    array = (np.clip(array, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
    return Image.fromarray(array[..., 0] if array.ndim == 3 and array.shape[2] == 1 else array)


def pil_to_image(picture):
    return to_tensor(np.asarray(picture.convert("RGB"), dtype=np.float32)[None] / 255.0)


def png_to_image(data):
    return pil_to_image(Image.open(io.BytesIO(data)))


# ---------------------------------------------------------------------- a model going in
class PlainMesh:
    """Stands in for ComfyUI's MESH where there is none to import."""

    def __init__(self, vertices, faces, uvs=None, vertex_colors=None, texture=None):
        self.vertices, self.faces, self.uvs = vertices, faces, uvs
        self.vertex_colors, self.texture = vertex_colors, texture


def _mesh_class():
    try:
        from comfy_api.latest import Types
        return Types.MESH
    except Exception:
        pass
    try:                                                   # ComfyUI before its 3D types had a home
        from comfy_extras.nodes_hunyuan3d import MESH
        return MESH
    except Exception:
        return PlainMesh


def _is_native_mesh(model):
    return hasattr(model, "vertices") and hasattr(model, "faces") and np.ndim(model.vertices) == 3


def count(model):
    """How many models one input holds (ComfyUI can pass a batch)."""
    return len(model.vertices) if _is_native_mesh(model) else 1


def _first(mesh, name, counts=None):
    value = getattr(mesh, name, None)
    if value is None:
        return None
    value = to_numpy(value[0])
    size = getattr(mesh, counts, None) if counts else None
    return value if size is None else value[:int(size[0])]


def _native_to_glb(mesh):
    """The first model of a ComfyUI MESH, as GLB bytes."""
    if type(mesh) is not PlainMesh:
        try:
            from comfy_extras.nodes_save_3d import mesh_item_to_glb_bytes
        except ImportError:
            pass
        else:
            data = mesh_item_to_glb_bytes(mesh, 0)
            return data.getvalue() if hasattr(data, "getvalue") else bytes(data)
    return write_glb(_first(mesh, "vertices", "vertex_counts"), _first(mesh, "faces", "face_counts"),
                     _first(mesh, "uvs", "vertex_counts"), _first(mesh, "vertex_colors", "vertex_counts"),
                     image_to_pil(getattr(mesh, "texture", None)))


def to_file(model):
    """(path, whether it is ours to delete) of a file Meshwright can open, from any kind of model input."""
    if isinstance(model, dict) and model.get("mesh") is not None:
        model = model["mesh"]
    if model is None:
        raise MeshwrightError("Connect a 3D model to this node.")
    if isinstance(model, (str, os.PathLike)):
        path = find_file(model)
        if not os.path.isfile(path):
            raise MeshwrightError(f"There is no file at {path}. Check the path.")
        return path, False
    if hasattr(model, "save_to") and hasattr(model, "format"):                       # FILE_3D
        extension = "." + (model.format or "glb").lower()
        if extension not in OPENS:
            raise MeshwrightError(f"Meshwright does not open {extension} files. Connect a GLB, OBJ, STL, 3MF, FBX "
                                  "or PLY model.")
        source = model.get_source() if getattr(model, "is_disk_backed", False) else None
        # A model beside its own .mtl or textures has to be opened where it is.
        if source and os.path.isfile(source) and os.path.splitext(source)[1].lower() == extension:
            return os.path.abspath(source), False
        return str(model.save_to(temp_path(extension))), True
    if _is_native_mesh(model):
        if len(model.vertices) == 0 or len(model.faces[0]) == 0:
            raise MeshwrightError("This model is empty: it has no triangles. Check the node before this one.")
        data = _native_to_glb(model)
    elif hasattr(model, "export"):                                                   # trimesh
        data = model.export(file_type="glb")
    else:
        get = model.get if isinstance(model, dict) else lambda name: getattr(model, name, None)
        vertices, faces = get("vertices"), get("faces")
        if vertices is None or faces is None:
            raise MeshwrightError("This input is not a 3D model these nodes can read. Connect a mesh or a 3D file "
                                  "from a Load, image-to-3D or Meshwright node.")
        data = write_glb(to_numpy(vertices), to_numpy(faces))
    path = temp_path(".glb")
    with open(path, "wb") as handle:
        handle.write(data)
    return path, True


def write_glb(vertices, faces, uvs=None, colors=None, texture=None):
    """A GLB of one shape with its texture and point colours."""
    arrays = [("POSITION", np.asarray(vertices, "<f4"), 34962, "VEC3"),
              (None, np.asarray(faces, "<u4").reshape(-1), 34963, "SCALAR")]
    if uvs is not None:
        arrays.append(("TEXCOORD_0", np.asarray(uvs, "<f4"), 34962, "VEC2"))
    if colors is not None:
        colors = np.asarray(colors, "<f4")
        arrays.append(("COLOR_0", colors, 34962, f"VEC{colors.shape[1]}"))
    blob, views, accessors = bytearray(), [], []

    def add(data, **extra):
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), **extra})
        blob.extend(data + b"\0" * (-len(data) % 4))

    attributes = {}
    for name, array, target, kind in arrays:
        accessor = {"bufferView": len(views), "componentType": 5126 if name else 5125,
                    "count": len(array), "type": kind}
        if name == "POSITION":
            accessor["min"], accessor["max"] = array.min(0).tolist(), array.max(0).tolist()
        if name:
            attributes[name] = len(accessors)
        add(array.tobytes(), target=target)
        accessors.append(accessor)
    material = {"pbrMetallicRoughness": {"metallicFactor": 0.0, "roughnessFactor": 1.0}}
    document = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
                "meshes": [{"primitives": [{"attributes": attributes, "indices": 1, "material": 0}]}],
                "materials": [material]}
    if texture is not None and uvs is not None:
        picture = io.BytesIO()
        texture.convert("RGB").save(picture, "PNG")
        document["images"] = [{"bufferView": len(views), "mimeType": "image/png"}]
        document["textures"] = [{"source": 0}]
        material["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
        add(picture.getvalue())
    document.update(accessors=accessors, bufferViews=views, buffers=[{"byteLength": len(blob)}])
    text = json.dumps(document).encode()
    text += b" " * (-len(text) % 4)
    return (struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(blob))
            + struct.pack("<I4s", len(text), b"JSON") + text
            + struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob))


# ---------------------------------------------------------------------- a model coming out
def file_3d(path):
    """ComfyUI's FILE_3D for a file, or its path where ComfyUI has no such type."""
    try:
        from comfy_api.latest import Types
        return Types.File3D(path)
    except Exception:
        return path


def from_glb(path):
    """The GLB Meshwright wrote, as ComfyUI's MESH."""
    try:
        from comfy_api.latest import Types
        from comfy_extras.nodes_mesh_io import Get3DComponents
    except ImportError:
        pass
    else:
        answer = Get3DComponents.execute(Types.File3D(path))
        return (getattr(answer, "result", None) or answer.args)[0]
    with open(path, "rb") as handle:
        parts = read_glb(handle.read())
    parts["texture"] = None if parts["texture"] is None else np.asarray(
        parts["texture"].convert("RGB"), dtype=np.float32) / 255.0
    batch = {name: None if value is None else to_tensor(value[None]) for name, value in parts.items()}
    kind = _mesh_class()
    mesh = kind(batch.pop("vertices"), batch.pop("faces"))
    for name, value in batch.items():
        setattr(mesh, name, value)
    return mesh


_TYPES = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def read_glb(data):
    """The shape, texture and point colours of a GLB Meshwright wrote (one buffer, nothing compressed)."""
    size = struct.unpack("<I", data[12:16])[0]
    document, blob = json.loads(data[20:20 + size]), data[28 + size:]

    def view(index):
        found = document["bufferViews"][index]
        start = found.get("byteOffset", 0)
        return blob[start:start + found["byteLength"]]

    def accessor(index):
        found = document["accessors"][index]
        width = _WIDTHS[found["type"]]
        array = np.frombuffer(view(found["bufferView"]), _TYPES[found["componentType"]],
                              found["count"] * width, found.get("byteOffset", 0))
        return array.reshape(-1, width) if width > 1 else array

    primitives = [p for m in document.get("meshes", []) for p in m["primitives"]]
    if not primitives:
        raise MeshwrightError("Meshwright gave back an empty model. Open it in the Meshwright window to see why.")
    vertices, faces, uvs, colors, offset = [], [], [], [], 0
    for primitive in primitives:
        names = primitive["attributes"]
        points = accessor(names["POSITION"])
        vertices.append(points)
        faces.append(accessor(primitive["indices"]).reshape(-1, 3).astype(np.int64) + offset)
        offset += len(points)
        uvs.append(accessor(names["TEXCOORD_0"]) if "TEXCOORD_0" in names else None)
        if "COLOR_0" in names:
            color = accessor(names["COLOR_0"])[:, :3]
            colors.append(color.astype(np.float32) / (1 if color.dtype.kind == "f" else np.iinfo(color.dtype).max))
        else:
            colors.append(None)
    texture = None
    material = (document.get("materials") or [{}])[primitives[0].get("material", 0)]
    slot = material.get("pbrMetallicRoughness", {}).get("baseColorTexture")
    if slot:
        image = document["images"][document["textures"][slot["index"]]["source"]]
        texture = Image.open(io.BytesIO(view(image["bufferView"])))

    def joined(parts):
        return None if any(p is None for p in parts) else np.concatenate(parts).astype(np.float32)

    return {"vertices": joined(vertices), "faces": np.concatenate(faces), "uvs": joined(uvs),
            "vertex_colors": joined(colors), "texture": texture}
