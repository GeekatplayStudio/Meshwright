"""
The Meshwright texture nodes: UVs, a full set of texture maps from one picture, and putting
them on a model. The maps travel between these nodes as a PBR_MATERIAL: {channel: picture}.

Geekatplay Studio - Vladimir Chopine - geekatplay.com
"""
import contextlib
import os
import shutil

from PIL import Image

from . import meshes as M
from .bridge import session
from .nodes import CATEGORY as MESH_CATEGORY
from .nodes import FILE_OUT, MESH_OUT, NODE_ID, give, load, mesh_input, note_batch, saved_files

CATEGORY = MESH_CATEGORY + "/Texture"
CHANNELS = ("albedo", "normal", "roughness", "metallic", "ao")


@contextlib.contextmanager
def scratch_folder():
    folder = M.temp_path("")
    os.makedirs(folder)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def put_on(mw, maps):
    """Put {channel: picture} on the open model, which is given UVs first if it has none."""
    with scratch_folder() as folder:
        for name, image in maps.items():
            if image is not None:
                M.image_to_pil(image).save(os.path.join(folder, f"{name}.png"))
        mw.call("reload_textures", folder=folder)


def unwrap_if_bare(mw, opened):
    if not opened.get("has_uv"):
        mw.call("unwrap_uvs", force=True)
    return bool(opened.get("has_uv"))


class MeshwrightUVUnwrap:
    DESCRIPTION = ("Gives the model a new UV layout: how its surface lies flat, so a texture can be painted on it. A texture "
                   "made for the old layout no longer fits.")
    SEARCH_ALIASES = ["uv", "xatlas", "unwrap"]

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mesh": mesh_input()}, "hidden": NODE_ID}

    RETURN_TYPES = ("MESH", "INT", "INT", "STRING", "FILE_3D")
    RETURN_NAMES = ("mesh", "island_count", "seam_edges", "uv_info", "model_3d")
    OUTPUT_TOOLTIPS = (MESH_OUT, "How many flat pieces.", "How many edges lie on a seam.", "The same in words.", FILE_OUT)
    FUNCTION = "unwrap"
    CATEGORY = CATEGORY

    def unwrap(self, mesh, unique_id=None):
        with session(unique_id) as mw:
            load(mw, mesh)
            stats = mw.call("unwrap_uvs", force=True)["uv_stats"]
            unwrapped, model_3d = give(mw)
        info = f"Unwrapped into {stats['islands']:,} flat pieces with {stats['seam_edges']:,} seam edges." + note_batch(mesh)
        return unwrapped, int(stats["islands"]), int(stats["seam_edges"]), info, model_3d


class MeshwrightImageToPBR:
    DESCRIPTION = "Makes a whole set of texture maps from one colour picture: normal, roughness, metallic and shadows (AO)."
    SEARCH_ALIASES = ["pbr", "normal map", "roughness map", "texture maps"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "normal_strength": ("FLOAT", {"default": 2.0, "min": 0.1, "max": 10.0, "step": 0.1,
                                              "tooltip": "How deep the surface looks."}),
                "opengl_normal": ("BOOLEAN", {"default": True, "label_on": "OpenGL (Blender, glTF)",
                                              "label_off": "DirectX (Unreal)"}),
                "roughness_min": ("FLOAT", {"default": 0.2, "min": 0.0, "max": 1.0, "step": 0.05,
                                            "tooltip": "The shiniest parts. 0 is a mirror."}),
                "roughness_max": ("FLOAT", {"default": 0.85, "min": 0.0, "max": 1.0, "step": 0.05,
                                            "tooltip": "The dullest parts."}),
                "metallic": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.05}),
                "ao_intensity": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 2.0, "step": 0.1,
                                           "tooltip": "How dark the shadows in the creases are."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("PBR_MATERIAL", "IMAGE", "IMAGE", "IMAGE", "IMAGE", "IMAGE")
    RETURN_NAMES = ("pbr_material", "albedo", "normal", "roughness", "metallic", "ao")
    OUTPUT_TOOLTIPS = ("All the maps together, for Apply PBR Textures.", "The colours.", "The surface relief.",
                       "Dull and shiny parts.", "Metal parts.", "Shadows in the creases.")
    FUNCTION = "generate_pbr"
    CATEGORY = CATEGORY

    def generate_pbr(self, image, normal_strength=2.0, opengl_normal=True, roughness_min=0.2, roughness_max=0.85,
                     metallic=0.0, ao_intensity=1.0, unique_id=None):
        with session(unique_id) as mw, scratch_folder() as folder:
            source = os.path.join(folder, "source.png")
            M.image_to_pil(image).save(source)
            # The maps need a model to lie on. A square that fills them leaves every pixel as it was made.
            square = os.path.join(folder, "square.glb")
            with open(square, "wb") as handle:
                handle.write(M.write_glb([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2], [0, 2, 3]],
                                         [[0, 1], [1, 1], [1, 0], [0, 0]]))
            mw.call("load_model", path=square)
            mw.call("make_textures", image_path=source, normal_strength=normal_strength, opengl_normal=opengl_normal,
                    min_roughness=roughness_min, max_roughness=roughness_max, metallic=metallic, ao_intensity=ao_intensity)
            files = mw.call("export_textures", folder=os.path.join(folder, "maps"))["result"]["files"]
            maps = {}
            for name in CHANNELS:
                with Image.open(files[f"{name}.png"]) as picture:
                    maps[name] = picture.copy()
        return (maps, *(M.pil_to_image(maps[name]) for name in CHANNELS))


class MeshwrightApplyTextures:
    DESCRIPTION = ("Puts texture maps on a model. A model with no UVs is unwrapped first. The colours are carried a little "
                   "past each seam, so no dark lines show there.")
    SEARCH_ALIASES = ["texture mesh", "apply texture", "pbr material"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"mesh": mesh_input()},
            "optional": {
                "pbr_material": ("PBR_MATERIAL",),
                "albedo": ("IMAGE", {"tooltip": "The colours. Used instead of the one in pbr_material."}),
                "normal": ("IMAGE",),
                "roughness": ("IMAGE",),
                "metallic": ("IMAGE",),
                "dilate_gutters": ("BOOLEAN", {"default": True, "advanced": True, "tooltip": "Kept for older workflows: "
                                               "Meshwright now always carries the colours past the seams."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("MESH", "PBR_MATERIAL", "STRING", "FILE_3D")
    RETURN_NAMES = ("mesh", "pbr_material", "summary", "model_3d")
    OUTPUT_TOOLTIPS = (MESH_OUT, "The maps that were used.", "What was done.", FILE_OUT)
    FUNCTION = "apply"
    CATEGORY = CATEGORY

    def apply(self, mesh, pbr_material=None, albedo=None, normal=None, roughness=None, metallic=None,
              dilate_gutters=True, unique_id=None):
        given = {"albedo": albedo, "normal": normal, "roughness": roughness, "metallic": metallic}
        maps = {**(pbr_material or {}), **{name: M.image_to_pil(image) for name, image in given.items() if image is not None}}
        with session(unique_id) as mw:
            opened = load(mw, mesh)
            had_uv = unwrap_if_bare(mw, opened)
            if maps:
                put_on(mw, maps)
            textured, model_3d = give(mw)
        summary = (f"Put {len(maps)} texture maps on the model ({', '.join(maps) or 'none connected'})."
                   + ("" if had_uv else " It had no UVs, so it was unwrapped first.") + note_batch(mesh))
        return textured, maps, summary, model_3d


class MeshwrightSaveGLB:
    DESCRIPTION = "Saves the model with its texture maps inside one GLB file, for the web, games and other 3D programs."
    SEARCH_ALIASES = ["export glb", "save glb", "bake glb"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mesh": mesh_input(),
                "filename_prefix": ("STRING", {"default": "Meshwright_PBR"}),
            },
            "optional": {"pbr_material": ("PBR_MATERIAL", {"tooltip": "Maps to put on the model first. Not needed after "
                                                           "Apply PBR Textures."})},
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("STRING", "FILE_3D")
    RETURN_NAMES = ("glb_path", "model_3d")
    OUTPUT_TOOLTIPS = ("Where the file was saved.", "The saved file.")
    OUTPUT_NODE = True
    FUNCTION = "save"
    CATEGORY = CATEGORY

    def save(self, mesh, filename_prefix="Meshwright_PBR", pbr_material=None, unique_id=None):
        path = M.output_path(filename_prefix, ".glb", "Meshwright_PBR")
        with session(unique_id) as mw:
            opened = load(mw, mesh)
            if pbr_material:
                unwrap_if_bare(mw, opened)
                put_on(mw, pbr_material)
            mw.call("export_model", path=path, format="glb", align_origin=False)
        return {"ui": saved_files(f"Saved {path}" + note_batch(mesh), path), "result": (path, M.file_3d(path))}


TEXTURE_NODE_CLASS_MAPPINGS = {
    "MeshwrightUVUnwrap": MeshwrightUVUnwrap,
    "MeshwrightImageToPBR": MeshwrightImageToPBR,
    "MeshwrightApplyTextures": MeshwrightApplyTextures,
    "MeshwrightSaveGLB": MeshwrightSaveGLB,
}

TEXTURE_NODE_DISPLAY_NAME_MAPPINGS = {
    "MeshwrightUVUnwrap": "Meshwright 3D UV Unwrap 🗺️",
    "MeshwrightImageToPBR": "Meshwright Image to PBR Textures 🧱",
    "MeshwrightApplyTextures": "Meshwright Apply PBR Textures 🖌️",
    "MeshwrightSaveGLB": "Meshwright Save Baked GLB 📦",
}
