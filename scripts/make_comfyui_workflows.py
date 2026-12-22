"""
Writes the workflows that come with the ComfyUI nodes, and the small coloured model they open:

    .venv\\Scripts\\python.exe scripts\\make_comfyui_workflows.py

Run it after changing a node's settings: the settings are read from the nodes themselves,
so a workflow can never hold them in the wrong order. tests/test_comfyui_nodes.py checks that the
files in the repository are the ones this writes.

Geekatplay Studio - Vladimir Chopine - geekatplay.com
"""
import importlib
import io
import json
import os
import sys
import uuid

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK = os.path.join(ROOT, "comfyui_nodes", "Geekatplay-3D-MeshFix")
FOLDER = os.path.join(PACK, "example_workflows")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

BRAND = "Geekatplay Studio - Vladimir Chopine"
LINKS = ("[geekatplay.com](https://geekatplay.com) · [YouTube](https://www.youtube.com/@geekatplay) · "
         "[Meshwright on GitHub](https://github.com/GeekatplayStudio/Meshwright)")
# title bar and body of each stage's nodes, and the box around them
STAGES = [("#1A4552", "#235B6B"), ("#1A544A", "#247063"), ("#154234", "#1E5E4A"), ("#38285C", "#4C367D"),
          ("#1A3E57", "#235375"), ("#54361A", "#704A24")]
NOTE = ("#163742", "#1F4C5B")
WIDGETS = ("STRING", "INT", "FLOAT", "BOOLEAN")
GAP = 50

# ComfyUI's own nodes used here: (inputs, outputs, widget values)
CORE = {
    "LoadImage": ([], [("IMAGE", "IMAGE"), ("MASK", "MASK")], ["example.png", "image"]),
    "PreviewImage": ([("images", "IMAGE")], [], []),
    # Not Preview3DAdvanced: ComfyUI 1.62 left it out of the nodes that load its 3D viewer, so in a
    # workflow without another 3D node it stays empty.
    "Save3DAdvanced": ([("model_3d", "FILE_3D"), ("camera_info", "LOAD3D_CAMERA")],
                       [("model_3d", "FILE_3D"), ("model_3d_info", "LOAD3D_MODEL_INFO"),
                        ("camera_info", "LOAD3D_CAMERA"), ("width", "INT"), ("height", "INT")], ["3d/ComfyUI", "", 1024, 1024]),
    "ImageOnlyCheckpointLoader": ([], [("MODEL", "MODEL"), ("CLIP_VISION", "CLIP_VISION"), ("VAE", "VAE")],
                                  ["hunyuan_3d_v2.1.safetensors"]),
    "ModelSamplingAuraFlow": ([("model", "MODEL")], [("MODEL", "MODEL")], [1.0]),
    "CLIPVisionEncode": ([("clip_vision", "CLIP_VISION"), ("image", "IMAGE")],
                         [("CLIP_VISION_OUTPUT", "CLIP_VISION_OUTPUT")], ["center"]),
    "Hunyuan3Dv2Conditioning": ([("clip_vision_output", "CLIP_VISION_OUTPUT")],
                                [("positive", "CONDITIONING"), ("negative", "CONDITIONING")], []),
    "EmptyLatentHunyuan3Dv2": ([], [("LATENT", "LATENT")], [4096, 1]),
    "KSampler": ([("model", "MODEL"), ("positive", "CONDITIONING"), ("negative", "CONDITIONING"), ("latent_image", "LATENT")],
                 [("LATENT", "LATENT")], [42, "fixed", 30, 5.0, "euler", "normal", 1.0]),
    "VAEDecodeHunyuan3D": ([("samples", "LATENT"), ("vae", "VAE")], [("VOXEL", "VOXEL")], [8000, 256]),
    "VoxelToMesh": ([("voxel", "VOXEL")], [("MESH", "MESH")], ["surface net", 0.6]),
}


def node_classes():
    pack = importlib.import_module("comfyui_nodes.Geekatplay-3D-MeshFix")
    return pack.NODE_CLASS_MAPPINGS


def lighter(colour):
    """For the boxes: ComfyUI writes a box's title in the box's own colour, on a dark background."""
    return "#" + "".join(f"{round(int(colour[i:i + 2], 16) * 0.55 + 255 * 0.45):02X}" for i in (1, 3, 5))


def view(name):
    """The settings of a Save 3D (Advanced) node: the file's name, its view, width and height."""
    return [f"Meshwright/{name}", "", 1024, 1024]


class Workflow:
    """Stages side by side, each a titled box with its nodes one under the other."""

    def __init__(self, name, title, note, scale=0.55):
        self.name, self.title, self.scale = name, title, scale
        self.nodes, self.links, self.groups = [], [], []
        self.classes = node_classes()
        self.x = 0
        self._node("MarkdownNote", (-620, -60), (540, 640), [], [], [f"# {title}\n\n**{BRAND}**\n\n{LINKS}\n\n{note}"],
                   "How to use", NOTE)

    def _node(self, kind, pos, size, inputs, outputs, widgets, title=None, colours=None, mode=0):
        made = {"id": len(self.nodes) + 1, "type": kind, "pos": list(pos), "size": list(size), "flags": {},
                "order": len(self.nodes), "mode": mode,
                "inputs": [{"name": n, "type": t, "link": None} for n, t in inputs],
                "outputs": [{"name": n, "type": t, "links": []} for n, t in outputs],
                "properties": {"Node name for S&R": kind}, "widgets_values": widgets}
        if title:
            made["title"] = title
        if colours:
            made["color"], made["bgcolor"] = colours
        self.nodes.append(made)
        return made

    def stage(self, title, width, rows):
        """rows: (kind, height, {widget: value}, title or None) or the same in a list, to sit side by side."""
        number = len(self.groups)
        colours = STAGES[number % len(STAGES)]
        made, y, full = [], 0, 0
        for row in rows:
            row = row if isinstance(row, list) else [row]
            for column, (kind, height, values, label, *mode) in enumerate(row):
                inputs, outputs, widgets = self._shape(kind, values)
                made.append(self._node(kind, (self.x + column * (width + GAP), y), (width, height), inputs, outputs,
                                       widgets, label, colours, *mode))
            full = max(full, len(row) * (width + GAP) - GAP)
            y += max(r[1] for r in row) + GAP + 30
        self.groups.append({"id": number + 1, "title": f"{number + 1}. {title}",
                            "bounding": [self.x - 30, -110, full + 60, y + 80], "color": lighter(colours[1]), "font_size": 24,
                            "flags": {}})
        self.x += full + 110
        return made

    def _shape(self, kind, values):
        if kind in CORE:
            inputs, outputs, widgets = CORE[kind]
            return inputs, outputs, list(values) if values else list(widgets)
        node = self.classes[kind]
        spec, inputs, widgets, unused = node.INPUT_TYPES(), [], [], set(values or {})
        for part in ("required", "optional"):
            for name, (kind_of, *options) in spec.get(part, {}).items():
                options = options[0] if options else {}
                if isinstance(kind_of, list) or (kind_of in WIDGETS and not options.get("forceInput")):
                    default = options.get("default", kind_of[0] if isinstance(kind_of, list) else None)
                    value = (values or {}).get(name, default)
                    if isinstance(kind_of, list) and value not in kind_of:
                        raise ValueError(f"{node.__name__}.{name} has no choice {value!r}")
                    widgets.append(value)
                    unused.discard(name)
                else:
                    inputs.append((name, kind_of))
        if unused:
            raise ValueError(f"{node.__name__} has no setting {unused}")
        return inputs, list(zip(node.RETURN_NAMES, node.RETURN_TYPES)), widgets

    def link(self, source, output, target, name):
        out = next(n for n, o in enumerate(source["outputs"]) if o["name"] == output)
        into = next(n for n, i in enumerate(target["inputs"]) if i["name"] == name)
        number = len(self.links) + 1
        self.links.append([number, source["id"], out, target["id"], into, source["outputs"][out]["type"]])
        source["outputs"][out]["links"].append(number)
        target["inputs"][into]["link"] = number

    def look(self, source, picture, turn):
        """The picture, and beside it the view to turn, which starts from the camera the picture's node gives."""
        self.link(source, "model_3d", picture, "mesh")
        self.link(picture, "model_3d", turn, "model_3d")
        self.link(picture, "camera_info", turn, "camera_info")

    def text(self):
        self.groups[0]["title"] = self.groups[0]["title"].replace("1. ", "1. START HERE - ", 1)
        document = {
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"geekatplay/meshwright/{self.name}")), "revision": 0,
            "last_node_id": len(self.nodes), "last_link_id": len(self.links), "nodes": self.nodes, "links": self.links,
            "groups": self.groups, "config": {},
            "extra": {"ds": {"scale": self.scale, "offset": [680, 160]}, "workflowRendererVersion": "LG",
                      "geekatplay_brand": {"studio": BRAND, "author": "Vladimir Chopine", "website": "https://geekatplay.com",
                                           "youtube": "https://www.youtube.com/@geekatplay", "suite": "Meshwright Studio"}},
            "version": 0.4}
        return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


NEEDS = ("## What you need\n\nMeshwright installed on this computer: these nodes run it in the background, with no window. "
         "Nothing to download besides it, and nothing leaves your computer.")


def repair():
    w = Workflow("mesh_fix_workflow.json", "Repair and reduce a 3D model", f"""Opens a broken model, repairs it, makes it lighter, and shows what changed.

## Do this

1. Press **Run**. With the path left empty it opens a small broken demo model: a ball with a hole, and a loose cube.
2. To use your own, type its full path in **Load 3D Model**, or put it in ComfyUI's `input` folder and type only its name. OBJ, FBX, GLB, STL, PLY, 3MF, BLEND and ZIP all open.
3. Read the **Repair report**, look at **Before and after**, and take the STL from `output/Meshwright`.

## Good to know

- **pieces** in Fix Mesh: choose *largest piece only* to drop loose crumbs around a generated model.
- **target_faces** in Reduce Mesh: the number of triangles to end with. A texture is kept.
- Any 3D node connects here: meshes and 3D files both fit.

{NEEDS}""")
    (model,) = w.stage("Open a model", 400, [("MeshwrightLoadModel", 160, {}, None)])
    fix, reduce = w.stage("Repair and reduce", 420, [
        ("MeshwrightFixMesh", 330, {}, None), ("MeshwrightReduceMesh", 250, {"reduction_factor": 0.5}, None)])
    compare, report = w.stage("What was wrong", 640, [
        ("MeshwrightCompareMesh", 130, {}, None), ("MeshwrightTextDisplay", 560, {}, "Repair report")])
    picture, still, turn = w.stage("See it", 620, [
        ("PreviewImage", 420, None, "Before and after"),
        [("MeshwrightPreview3D", 640, {}, "Picture of the result"), ("Save3DAdvanced", 640, view("fixed_model_view"), "Turn it round (saves a GLB too)")]])
    (save,) = w.stage("Save it", 420, [("MeshwrightSaveMesh", 320, {"format": "stl"}, "Save the STL for your slicer")])
    w.link(model, "mesh", fix, "mesh")
    w.link(fix, "mesh", reduce, "mesh")
    w.link(model, "mesh", compare, "mesh_before")
    w.link(reduce, "mesh", compare, "mesh_after")
    w.link(fix, "report", report, "text")
    w.link(compare, "comparison_image", picture, "images")
    w.look(reduce, still, turn)
    w.link(reduce, "mesh", save, "mesh")
    return w


def image_to_print():
    w = Workflow("image_to_3d_print.json", "One picture to a coloured 3D print", f"""Makes a 3D model from a picture, prepares it for your printer, and paints it in the picture's own colours.

## Do this

1. Choose a **picture**: one figure or object, seen whole, on a plain background.
2. In **Make Printable** choose your printer and how tall it should be.
3. In **Colour Print** set how many filaments you want to use.
4. Press **Run**, then open the 3MF from `output/Meshwright` in your slicer.

## Good to know

- The back of the model is not in the picture: it takes the colours of the part it belongs to.
- Another image-to-3D node works too: connect its mesh or 3D file to **Fix Mesh**. If it makes a texture, leave `picture` in Colour Print unconnected and the texture is used.

{NEEDS}

## Model to download once

- [hunyuan_3d_v2.1.safetensors](https://huggingface.co/Comfy-Org/hunyuan3D_2.1_repackaged/resolve/main/hunyuan_3d_v2.1.safetensors) goes in `models/checkpoints/`""", 0.42)
    (picture,) = w.stage("Your picture", 420, [("LoadImage", 480, None, "Picture of one figure")])
    loader, see, about, flow, empty, sample, decode, voxel = w.stage("Picture to 3D (Hunyuan3D 2.1)", 360, [
        [("ImageOnlyCheckpointLoader", 110, None, None), ("CLIPVisionEncode", 110, None, None)],
        [("Hunyuan3Dv2Conditioning", 80, None, None), ("ModelSamplingAuraFlow", 80, None, None)],
        [("EmptyLatentHunyuan3Dv2", 280, None, None), ("KSampler", 280, None, "Make the shape")],
        [("VAEDecodeHunyuan3D", 110, None, None), ("VoxelToMesh", 110, None, None)]])
    fix, ready, report = w.stage("Make it printable", 560, [
        ("MeshwrightFixMesh", 330, {"pieces": "largest piece only"}, None),
        ("MeshwrightMakePrintable", 240, {"printer": "Bambu Lab P1S", "longest_mm": 100.0}, None),
        ("MeshwrightTextDisplay", 420, {}, "What was done")])
    colour, how = w.stage("Colour it", 560, [
        ("MeshwrightColourPrint", 860, {"printer": "Bambu Lab P1S", "colours": 4}, None),
        ("MeshwrightTextDisplay", 420, {}, "Filaments and slicer steps")])
    still, turn = w.stage("See the shape", 620, [
        ("MeshwrightPreview3D", 620, {}, "Picture of the shape"), ("Save3DAdvanced", 720, view("shape"), "Turn it round (saves a GLB too)")])
    w.link(loader, "CLIP_VISION", see, "clip_vision")
    w.link(picture, "IMAGE", see, "image")
    w.link(see, "CLIP_VISION_OUTPUT", about, "clip_vision_output")
    w.link(loader, "MODEL", flow, "model")
    w.link(flow, "MODEL", sample, "model")
    w.link(about, "positive", sample, "positive")
    w.link(about, "negative", sample, "negative")
    w.link(empty, "LATENT", sample, "latent_image")
    w.link(sample, "LATENT", decode, "samples")
    w.link(loader, "VAE", decode, "vae")
    w.link(decode, "VOXEL", voxel, "voxel")
    w.link(voxel, "MESH", fix, "mesh")
    w.link(fix, "mesh", ready, "mesh")
    w.link(ready, "report", report, "text")
    w.link(ready, "model_3d", colour, "mesh")
    w.link(picture, "IMAGE", colour, "picture")
    w.link(colour, "report", how, "text")
    w.look(ready, still, turn)
    return w


def colour_print():
    w = Workflow("colour_print.json", "Colour print: filament colours or full colour", f"""Takes a coloured model and saves it ready for a multi-colour printer, two ways at once.

## Do this

1. Press **Run** to try it with the small rocket that comes with the nodes, or type your own model's path in **Load 3D Model**. It needs a texture or colours of its own.
2. Choose your printer in each node.
3. Open the 3MF you like better from `output/Meshwright`.

## The two ways

- **Filament colours**: one spool for each colour. Type the colours you own in `my_filaments`, or leave it empty.
- **Full colour**: every colour is mixed from a few spools (cyan, magenta, yellow, white, black), layer by layer. It needs a printer that holds several filaments and Bambu Studio 2.9.2 or PrusaSlicer 2.9.6, or later.

Delete or bypass (Ctrl+B) the one you do not need.

{NEEDS}""", 0.5)
    (model,) = w.stage("Open a coloured model", 420, [("MeshwrightLoadModel", 160, {"file_path": "sample_rocket.glb"}, None)])
    ready, report = w.stage("Make it printable", 560, [
        ("MeshwrightMakePrintable", 240, {"printer": "Bambu Lab P1S", "longest_mm": 90.0}, None),
        ("MeshwrightTextDisplay", 420, {}, "What was done")])
    few, few_report = w.stage("Filament colours", 560, [
        ("MeshwrightColourPrint", 860, {"printer": "Bambu Lab P1S", "colours": 4, "filename_prefix": "Meshwright/filament_colours"}, None),
        ("MeshwrightTextDisplay", 420, {}, "Filaments")])
    full, full_report = w.stage("Full colour", 560, [
        ("MeshwrightColourPrint", 860, {"printer": "Bambu Lab P1S", "method": "full colour (mixed filaments)", "colours": 0,
                                        "filename_prefix": "Meshwright/full_colour"}, None),
        ("MeshwrightTextDisplay", 420, {}, "Mixes and slicer steps")])
    w.link(model, "model_3d", ready, "mesh")
    w.link(ready, "report", report, "text")
    for node, words in ((few, few_report), (full, full_report)):
        w.link(ready, "model_3d", node, "mesh")
        w.link(node, "report", words, "text")
    return w


def fur_and_hair():
    w = Workflow("fur_and_hair.json", "Add fur or hair to a printable model", f"""Prepare the sample rocket at 60 mm, add bumps to its upward-facing surfaces and save a multipart 3MF.

## Do this

1. Press **Run** to try it with the small rocket, or choose your own model in **Load 3D Model**.
2. Adjust **Add Fur**. Use the 3MF for slicing. Find it in `output/Meshwright`.
3. The preview stage also saves an extra GLB for turning and opening elsewhere.

## Good to know

- For **hair**, try a model with a clear upright side. Select +x or +y, set angle to 30 degrees and length to 20 mm. The strands bridge to a wall you cut away after printing.
- **placement** runs from 0 (evenly spaced) to 1 (random); **length_variation** from 0 (every strand the same) to 1 (some much shorter). Here the bumps are even and a little uneven in height.
- For a second area, connect **Make Printable** to both mesh inputs and connect **recipe** to **previous**. Each Add Fur saves its own 3MF.

{NEEDS}""", 0.5)
    (model,) = w.stage("Open the model", 420, [("MeshwrightLoadModel", 160, {"file_path": "sample_rocket.glb"}, None)])
    ready, report = w.stage("Make it printable", 560, [
        ("MeshwrightMakePrintable", 240, {"printer": "Bambu Lab P1S", "longest_mm": 60.0}, None),
        ("MeshwrightTextDisplay", 420, {}, "What was done")])
    fur, details = w.stage("Add fur or hair", 560, [("MeshwrightAddFur", 620, {
        "style": "bumps", "side": "+z", "angle": 65.0, "length_mm": 1.2, "density": 8.0, "colour": "#975D3B", "body_colours": 3,
        "placement": 0.0, "length_variation": 0.3}, None),
        ("MeshwrightTextDisplay", 360, {}, "Filaments and print notes")])
    still, turn = w.stage("See it and save the preview", 620, [
        ("MeshwrightPreview3D", 620, {}, "Picture of it"),
        ("Save3DAdvanced", 720, view("fur_and_hair"), "Turn it round (saves a GLB too)")])
    w.link(model, "model_3d", ready, "mesh")
    w.link(ready, "report", report, "text")
    w.link(ready, "model_3d", fur, "mesh")
    w.link(fur, "report", details, "text")
    w.look(fur, still, turn)
    return w


def resin_figure():
    w = Workflow("resin_figure.json", "Resin figure: plinth, name, hollow, cost", f"""Prepares a figure for a resin printer: real size, a plinth with a name, hollow with drain holes, checked and priced.

## Do this

1. Press **Run** to try it with the small rocket, or type your own model's path in **Load 3D Model**.
2. Choose your resin printer in **Make Printable** and in **Print Check**.
3. Type the name for the plinth.
4. Type what a litre of resin costs you in `price` to see the cost.

The STL and the check, as a web page you can keep or send, are in `output/Meshwright`.

## Good to know

- **Send to Meshwright** is switched off. Select it and press Ctrl+B to open the result in the Meshwright window, to cut it into parts or add supports in your slicer from there.
- For a filament printer, bypass **Hollow** (Ctrl+B): the slicer fills the print sparsely by itself.

{NEEDS}""", 0.5)
    (model,) = w.stage("Open a figure", 420, [("MeshwrightLoadModel", 160, {"file_path": "sample_rocket.glb"}, None)])
    ready, report = w.stage("Make it printable", 560, [
        ("MeshwrightMakePrintable", 240, {"printer": "Elegoo Mars 4 Ultra", "longest_mm": 80.0}, None),
        ("MeshwrightTextDisplay", 460, {}, "What was done")])
    plinth, hollow, saved = w.stage("Plinth, name, hollow", 460, [
        ("MeshwrightPlinth", 270, {"name_text": "ROCKET"}, None), ("MeshwrightHollow", 200, {}, None),
        ("MeshwrightTextDisplay", 200, {}, "Resin saved")])
    (check,) = w.stage("Check it", 560, [
        ("MeshwrightPrintCheck", 620, {"printer": "Elegoo Mars 4 Ultra", "price": 30.0, "save_report": True}, None)])
    still, turn = w.stage("See it", 560, [
        ("MeshwrightPreview3D", 520, {}, "Picture of it"),
        ("Save3DAdvanced", 620, view("resin_figure_view"), "Turn it round (saves a GLB too)")])
    save, send = w.stage("Save it", 440, [
        ("MeshwrightSaveMesh", 320, {"filename_prefix": "Meshwright/resin_figure"}, "Save the STL for your slicer"),
        ("MeshwrightSendToApp", 180, {"name": "resin figure"}, "Send to Meshwright (Ctrl+B to switch on)", 4)])
    w.link(model, "model_3d", ready, "mesh")
    w.link(ready, "report", report, "text")
    w.link(ready, "model_3d", plinth, "mesh")
    w.link(plinth, "model_3d", hollow, "mesh")
    w.link(hollow, "report", saved, "text")
    w.link(hollow, "model_3d", check, "mesh")
    w.look(hollow, still, turn)
    w.link(hollow, "model_3d", save, "mesh")
    w.link(hollow, "model_3d", send, "mesh")
    return w


def picture_to_texture():
    w = Workflow("picture_to_texture.json", "Picture to texture maps on a model", f"""Makes a full set of texture maps from one picture and puts them on a model, for games, the web and other 3D programs.

## Do this

1. Choose a **picture** of a surface: wood, stone, cloth, rust.
2. Press **Run** to try it on the demo model, or type your own model's path in **Load 3D Model**.
3. Take the GLB from `output/Meshwright`. The maps are inside it.

## Good to know

- **UV Unwrap** gives the model a new layout. Bypass it (Ctrl+B) when your picture was painted for the layout the model has.
- `opengl_normal` fits Blender and the web. Switch it for Unreal.

{NEEDS}""")
    picture, model = w.stage("Picture and model", 420, [
        ("LoadImage", 460, None, "Picture of a surface"), ("MeshwrightLoadModel", 160, {}, None)])
    maps, uv = w.stage("Make the maps", 420, [
        ("MeshwrightImageToPBR", 340, {}, None), ("MeshwrightUVUnwrap", 160, {}, None)])
    normal, rough = w.stage("Look at them", 400, [
        ("PreviewImage", 360, None, "Normal map"), ("PreviewImage", 360, None, "Roughness map")])
    (put,) = w.stage("Put them on", 420, [("MeshwrightApplyTextures", 180, {}, None)])
    still, turn = w.stage("See it and save it", 620, [
        [("MeshwrightPreview3D", 640, {}, "Picture of it"), ("Save3DAdvanced", 640, view("textured"), "Turn it round, and save the GLB")]])
    w.link(picture, "IMAGE", maps, "image")
    w.link(model, "mesh", uv, "mesh")
    w.link(maps, "normal", normal, "images")
    w.link(maps, "roughness", rough, "images")
    w.link(uv, "mesh", put, "mesh")
    w.link(maps, "pbr_material", put, "pbr_material")
    w.look(put, still, turn)
    return w


WORKFLOWS = (repair, image_to_print, colour_print, resin_figure, picture_to_texture, fur_and_hair)


def rocket():
    """A little rocket turned on a lathe, in five flat colours: a closed solid, Y up as a GLB is."""
    write_glb = importlib.import_module("comfyui_nodes.Geekatplay-3D-MeshFix.meshes").write_glb
    white, red, blue, yellow, grey = range(5)
    colours = np.array([(240, 240, 236), (208, 40, 40), (40, 96, 190), (246, 196, 40), (74, 80, 92)], np.uint8)
    # radius and height going up, and the colour of the band above each
    profile = [(5.5, 0, grey), (7.0, 2.5, yellow), (6.0, 5, white), (8.6, 12, white), (9.4, 20, red), (9.4, 24, white),
               (9.0, 31, blue), (8.6, 35, white), (7.6, 41, red), (5.2, 48, red), (2.6, 53, red)]
    turns = 48
    angle = np.arange(turns) * 2 * np.pi / turns
    # Three fins: the skin is drawn out where they stand, so the whole rocket stays one solid.
    fin = np.clip(np.cos(3 * angle) * 3 - 2, 0, 1)
    vertices, faces, paint = [], [], []
    for n, (radius, height, _) in enumerate(profile):
        reach = {0: 9.0, 1: 8.5, 2: 7.0, 3: 3.2}.get(n, 0.0) * fin
        vertices += [(x, height, z) for x, z in zip((radius + reach) * np.cos(angle), (radius + reach) * np.sin(angle))]
    bottom, top = len(vertices), len(vertices) + 1
    vertices += [(0, 0, 0), (0, 57, 0)]
    for n, (*_, colour) in enumerate(profile):
        for k in range(turns):
            a, b = n * turns + k, n * turns + (k + 1) % turns
            if n == 0:
                faces.append((bottom, a, b))
                paint.append(grey)
            if n == len(profile) - 1:
                faces.append((a, top, b))
                paint.append(colour)
                continue
            band = red if n < 3 and max(fin[k], fin[(k + 1) % turns]) > 0 else colour
            faces += [(a, a + turns, b), (b, a + turns, b + turns)]
            paint += [band, band]
    # One colour swatch each in a small texture; every face keeps its own three corners.
    corners = np.asarray(vertices, np.float32)[np.asarray(faces)].reshape(-1, 3)
    uv = np.stack([(np.repeat(paint, 3) + 0.5) / len(colours), np.full(len(corners), 0.5)], axis=1)
    from PIL import Image
    texture = Image.fromarray(np.repeat(np.repeat(colours[None], 16, axis=1), 16, axis=0))
    return write_glb(corners, np.arange(len(corners)).reshape(-1, 3), uv, None, texture)


def files():
    """{file name: its bytes} of everything this writes."""
    made = {}
    for build in WORKFLOWS:
        workflow = build()
        made[workflow.name] = workflow.text().encode("utf-8")
    made["sample_rocket.glb"] = rocket()
    return made


def main():
    os.makedirs(FOLDER, exist_ok=True)
    for name, data in files().items():
        with io.open(os.path.join(FOLDER, name), "wb") as handle:
            handle.write(data)
        print(f"{name}  {len(data):,} bytes")


if __name__ == "__main__":
    main()
