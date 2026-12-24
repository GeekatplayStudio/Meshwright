"""
The Meshwright nodes: open, repair, reduce, compare, prepare for a printer, colour and save
3D models inside a ComfyUI workflow. Each one asks the Meshwright on this computer to do
the work (bridge.py), so it gives the same result as the program.

Workflows made with earlier versions still open: no node, setting or output was renamed or
moved, only added after the ones that were there.

Geekatplay Studio - Vladimir Chopine - geekatplay.com
"""
import functools
import io
import json
import math
import os

from PIL import Image

from . import meshes as M
from . import utils as U
from .bridge import MeshwrightError, config, session

CATEGORY = "Geekatplay Studio - Vladimir Chopine/Meshwright 3D"
NODE_ID = {"unique_id": "UNIQUE_ID"}
MESH_TIP = "A 3D model: a mesh, or a 3D file from Load 3D, an image-to-3D node or another Meshwright node."
MESH_OUT = "The model as a mesh, texture included, for any other 3D node."
FILE_OUT = "The same model as a 3D file, for Preview 3D and Save 3D nodes."
MATERIALS = ["PLA", "PETG", "ABS", "ASA", "TPU", "PC", "PA"]
PIECES = ["keep all", "largest piece only"]
ANY_FILAMENT, ANY_RESIN = "Any filament printer (0.4 mm nozzle)", "Any resin printer (50 micron pixels)"


def mesh_input(tip=MESH_TIP):
    return (M.MODEL_INPUT, {"tooltip": tip})


def load(mw, model):
    """Open the node's input in Meshwright. Its answer: the model's measurements."""
    path, ours = M.to_file(model)
    try:
        return mw.call("load_model", path=path)
    finally:
        if ours:
            os.remove(path)


def give(mw):
    """The model as Meshwright has it now, as (MESH, FILE_3D)."""
    path = M.temp_path(".glb")
    mw.call("export_model", path=path, format="glb", align_origin=False)
    return M.from_glb(path), M.file_3d(path)


def note_batch(model):
    """Said in the report when an input holds several models: nothing is left out silently."""
    n = M.count(model)
    return f"\nNote: this input holds {n} models and only the first was used. Connect them one at a time." if n > 1 else ""


def draw(mw, size=768, view="iso"):
    return Image.open(io.BytesIO(mw.picture(view, size))).convert("RGB")


def show(image):
    """What makes ComfyUI show a picture on the node itself."""
    path = M.temp_path(".png")
    image.save(path)
    return {"images": [{"filename": os.path.basename(path), "subfolder": "meshwright", "type": "temp"}]}


def words(text):
    """What makes ComfyUI show a text on the node. The line break at its end is needed: ComfyUI
    takes any text that ends in .glb for the name of a file."""
    return {"text": [text + "\n"]}


def saved_files(text, *paths):
    """What a saving node tells ComfyUI: the words to show on it, and the files for the Assets list."""
    files = []
    for path in paths:
        inside = os.path.relpath(path, M.output_dir())
        if not inside.startswith(".."):
            folder, name = os.path.split(inside)
            files.append({"filename": name, "subfolder": folder.replace("\\", "/"), "type": "output"})
    return {**words(text), "3d": files}


def framing(mesh):
    """A camera from which the whole model is seen, for Save 3D and Preview 3D
    (Advanced), which otherwise start 17 units away: inside any model measured in millimetres."""
    points = M.to_numpy(mesh.vertices[0])
    low, high = points.min(axis=0), points.max(axis=0)
    size = [float(v) for v in high - low]
    middle = size[1] / 2                              # it stands the model on the grid, centred
    distance = max(math.hypot(*size), 1e-3) / 2 / math.sin(math.radians(35 / 2)) * 1.05
    way = (0.5, 0.4, 1.0)
    step = distance / math.hypot(*way)
    return {"position": {"x": way[0] * step, "y": middle + way[1] * step, "z": way[2] * step},
            "target": {"x": 0.0, "y": middle, "z": 0.0}, "zoom": 1, "cameraType": "perspective", "fov": 35}


# ---------------------------------------------------------------------- printers
def machine_id(machine):
    """The id Meshwright gives a printer (engine/printers.py, which cannot be imported here)."""
    maker, model = str(machine["maker"]).strip(), str(machine["model"]).strip()
    if model.upper().startswith(maker.upper()):
        model = model[len(maker):].strip() or model
    return f"{maker}|{model}".lower()


@functools.lru_cache(maxsize=1)
def printers():
    """{name: printer} for every machine Meshwright knows, read from its own list."""
    here = os.path.dirname(os.path.abspath(__file__))
    for root in (config().get("meshwright_root") or "", os.path.dirname(os.path.dirname(here))):
        try:
            with open(os.path.join(root, "engine", "data", "printers.json"), encoding="utf-8") as handle:
                machines = json.load(handle)["machines"]
        except (OSError, ValueError, KeyError):
            continue
        named = {}
        for m in machines:
            maker, model = str(m["maker"]).strip(), str(m["model"]).strip()
            named[model if model.lower().startswith(maker.lower()) else f"{maker} {model}"] = m
        return dict(sorted(named.items(), key=lambda item: item[0].lower()))
    return {}


def printer_input(filament_only=False, any_resin=False):
    names = [n for n, m in printers().items() if not (filament_only and m["technology"] == "resin")]
    return ([ANY_FILAMENT] + ([ANY_RESIN] if any_resin else []) + names, {"default": ANY_FILAMENT, "tooltip": "The printer it will be printed on. Its size, its nozzle "
                            "or pixels, and the number of filaments it holds are used."})


def printer_settings(name):
    """What Meshwright's tools are told about the chosen printer."""
    if name in (ANY_FILAMENT, ANY_RESIN, "", None):
        return {}
    machine = printers().get(name)
    if machine is None:
        raise MeshwrightError(f"The printer {name} is not in this Meshwright's list. Choose another one in the node.")
    return {"printer_id": machine_id(machine)}


def is_resin(name):
    return name == ANY_RESIN or printers().get(name, {}).get("technology") == "resin"


# ---------------------------------------------------------------------- open and save
class MeshwrightLoadModel:
    DESCRIPTION = ("Opens a 3D model from a file: OBJ, FBX, GLB, GLTF, STL, PLY, 3MF, DAE, OFF, BLEND, or a ZIP with "
                   "one inside. Leave the path empty for a small broken demo model to try the other nodes on.")
    SEARCH_ALIASES = ["open 3d", "import 3d", "load stl", "load obj", "load fbx", "load 3mf"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {},
            "optional": {
                "file_path": ("STRING", {"default": "", "tooltip": "The model's full path, or its name inside "
                                         "ComfyUI's input folder. Empty: the demo model."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("MESH", "STRING", "FILE_3D")
    RETURN_NAMES = ("mesh", "diagnostics", "model_3d")
    OUTPUT_TOOLTIPS = (MESH_OUT, "What the model is and whether it would print.", FILE_OUT)
    FUNCTION = "load_model"
    CATEGORY = CATEGORY

    @classmethod
    def IS_CHANGED(cls, file_path="", **_):
        path = M.find_file(file_path)
        return os.path.getmtime(path) if path and os.path.isfile(path) else ""

    def load_model(self, file_path="", unique_id=None):
        demo = str(file_path or "").strip().lower() in ("", "demo", "builtin")
        path = M.find_file(file_path)
        if not demo and not os.path.isfile(path):
            raise MeshwrightError(f"There is no file at {path}. Check the path, or put the model in ComfyUI's input "
                                  "folder and type only its name.")
        with session(unique_id) as mw:
            answer = mw.call("load_demo") if demo else mw.call("load_model", path=path)
            mesh, model_3d = give(mw)
        seen = answer["analysis"]
        size = " x ".join(f"{v:g}" for v in seen["stats"]["dimensions_mm"])
        text = (f"{'Demo model' if demo else os.path.basename(path)}: {seen['stats']['face_count']:,} triangles, "
                f"{size} mm. Print readiness {seen['score']}/100: {seen['verdict']}\n" + "\n".join(U.problems(seen)))
        return mesh, text, model_3d


class MeshwrightSaveMesh:
    DESCRIPTION = ("Saves the model in ComfyUI's output folder: STL and 3MF for a slicer, GLB and OBJ with the texture for "
                   "other 3D programs. An earlier file is never overwritten.")
    SEARCH_ALIASES = ["export stl", "save stl", "export 3mf", "save 3d", "export obj"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"mesh": mesh_input()},
            "optional": {
                "filename_prefix": ("STRING", {"default": "Meshwright/fixed_model", "tooltip": "Folder and name inside "
                                               "ComfyUI's output folder."}),
                "format": (["stl", "obj", "glb", "ply", "3mf", "off"], {"default": "stl"}),
                "scale_unit": (["mm", "cm", "in"], {"default": "mm", "tooltip": "What one unit of the model is. "
                                                    "mm is right after Make Printable."}),
                "align_origin": ("BOOLEAN", {"default": True, "label_on": "rest on build plate",
                                             "label_off": "leave where it is"}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("STRING", "STRING", "FILE_3D")
    RETURN_NAMES = ("file_path", "solidity_status", "model_3d")
    OUTPUT_TOOLTIPS = ("Where the file was saved.", "The size, and whether it is a closed solid.", "The saved file.")
    FUNCTION = "save_mesh"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    def save_mesh(self, mesh, filename_prefix="Meshwright/fixed_model", format="stl", scale_unit="mm",
                  align_origin=True, unique_id=None):
        path = M.output_path(filename_prefix, f".{format.lower()}")
        with session(unique_id) as mw:
            load(mw, mesh)
            saved = mw.call("export_model", path=path, format=format.lower(), scale_unit=scale_unit,
                            align_origin=align_origin)["result"]
        size = " x ".join(f"{v:g}" for v in saved["dimensions_mm"])
        status = (f"Saved {path} ({size} mm, {saved['face_count']:,} triangles). Printable solid: "
                  f"{U.said(bool(saved['is_solid']))}")
        status += "".join(f"\n{w}" for w in saved.get("warnings") or []) + note_batch(mesh)
        return {"ui": saved_files(status, path), "result": (path, status, M.file_3d(path))}


# ---------------------------------------------------------------------- repair and reduce
class MeshwrightFixMesh:
    DESCRIPTION = ("Repairs a model so it can be printed: closes holes, turns wrong-way faces round, and joins or "
                   "removes what a slicer cannot read. Each stage is measured, and a repair that would make the model "
                   "worse is not kept. The texture stays.")
    SEARCH_ALIASES = ["repair mesh", "fix stl", "watertight", "close holes", "manifold", "non-manifold"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"mesh": mesh_input()},
            "optional": {
                "strict_watertight": ("BOOLEAN", {"default": True, "tooltip": "If nothing else closes the model, "
                                                  "rebuild its surface from small cubes. That always closes it, and "
                                                  "loses some detail."}),
                "fix_slivers": ("BOOLEAN", {"default": False, "tooltip": "Also merge needle-thin triangles into their "
                                            "neighbours."}),
                "min_sliver_angle": ("FLOAT", {"default": 1.0, "min": 0.1, "max": 15.0, "step": 0.5, "advanced": True,
                                               "tooltip": "Triangles thinner than this many degrees are slivers."}),
                "voxel_pitch": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 50.0, "step": 0.05, "advanced": True,
                                          "tooltip": "Cube size for that last-resort rebuild, in the model's units. "
                                          "0: chosen for the model."}),
                "max_passes": ("INT", {"default": 3, "min": 1, "max": 10, "advanced": True,
                                       "tooltip": "How many times to go over the model while it still gets better."}),
                "force": ("BOOLEAN", {"default": False, "advanced": True, "tooltip": "Keep the repair even when the "
                                      "model got worse by it."}),
                "pieces": (PIECES, {"default": PIECES[0], "tooltip": "Generated models often come with loose crumbs "
                                    "around them. largest piece only removes everything but the biggest piece."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("MESH", "STRING", "STRING", "BOOLEAN", "FILE_3D")
    RETURN_NAMES = ("mesh", "report", "summary", "is_watertight", "model_3d")
    OUTPUT_TOOLTIPS = (MESH_OUT, "What was wrong and what was done.", "The same in one line.",
                       "Whether the model is now a closed solid.", FILE_OUT)
    FUNCTION = "fix_mesh"
    CATEGORY = CATEGORY

    def fix_mesh(self, mesh, strict_watertight=True, fix_slivers=False, min_sliver_angle=1.0, voxel_pitch=0.0,
                 max_passes=3, force=False, pieces="keep all", unique_id=None):
        with session(unique_id) as mw:
            before = after = load(mw, mesh)["analysis"]
            fixes = []
            if fix_slivers:
                answer = mw.call("fix_slivers", allow_rejected=True, min_angle_deg=min_sliver_angle, force=force)
                if answer["success"]:
                    after, merged = answer["analysis"], answer["info"]["collapsed"] + answer["info"]["flipped"]
                    if merged:
                        fixes.append({"stage": "Slivers", "description": f"Merged {merged:,} needle-thin triangles"})
            answer = mw.call("repair", allow_rejected=True, strict_watertight=strict_watertight, force=force,
                             voxel_pitch=voxel_pitch, max_passes=max_passes)
            done = answer.get("report") or {"fixes": [], "method_used": "none", "passes": 0}
            if answer["success"]:
                after = answer["analysis"]
            shells = answer.get("shells") or []
            if pieces != PIECES[0] and len(shells) > 1:
                largest = max(shells, key=lambda shell: math.prod(shell["size_mm"]))
                after = mw.call("keep_shells", indices=[largest["index"]])["analysis"]
                fixes.append({"stage": "Pieces", "description": f"Kept the largest of {len(shells):,} pieces"})
            fixed, model_3d = give(mw)
        report = U.repair_report(before, after, done["fixes"] + fixes, done["method_used"], done["passes"])
        if answer["success"]:
            summary = (f"Repaired: score {before['score']} -> {after['score']} | Closed solid: "
                       f"{U.said(after['stats']['is_watertight'])} | {after['stats']['face_count']:,} triangles")
        else:
            summary = f"Not repaired: {answer['reason']}. The model was left as it was."
            report = f"{summary}\nTurn on force to keep the repair anyway.\n\n{report}"
        return fixed, report + note_batch(mesh), summary, bool(after["stats"]["is_watertight"]), model_3d


class MeshwrightReduceMesh:
    DESCRIPTION = ("Makes a heavy model lighter and keeps its shape: fewer triangles (decimate), or new, even ones "
                   "(smart retopology). A texture is baked onto the new surface.")
    SEARCH_ALIASES = ["decimate", "simplify mesh", "low poly", "retopology", "remesh", "quadriflow"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"mesh": mesh_input()},
            "optional": {
                "mode": (["decimate", "smart_retopo (quadriflow)", "uniform_isotropic"], {
                    "default": "decimate", "tooltip": "decimate is fast and keeps hard edges. quadriflow lays clean, "
                    "flowing triangles, best for figures. isotropic makes them all one size."}),
                "reduction_factor": ("FLOAT", {"default": 0.5, "min": 0.01, "max": 0.99, "step": 0.05,
                                               "tooltip": "How much to keep: 0.5 keeps half of the triangles."}),
                "target_faces": ("INT", {"default": 0, "min": 0, "max": 10000000, "step": 500,
                                         "tooltip": "Or the number of triangles to end with. 0: use reduction_factor."}),
                "preserve_sharp": ("BOOLEAN", {"default": True, "tooltip": "Keep hard edges hard (retopology)."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("MESH", "STRING", "FLOAT", "FILE_3D")
    RETURN_NAMES = ("mesh", "report", "reduction_pct", "model_3d")
    OUTPUT_TOOLTIPS = (MESH_OUT, "What was removed and how far the surface moved.", "How many percent were removed.",
                       FILE_OUT)
    FUNCTION = "reduce"
    CATEGORY = CATEGORY

    def reduce(self, mesh, mode="decimate", reduction_factor=0.5, target_faces=0, preserve_sharp=True, unique_id=None):
        with session(unique_id) as mw:
            opened = load(mw, mesh)
            start = opened["analysis"]["stats"]["face_count"]
            target = int(target_faces) or max(20, int(start * reduction_factor))
            textured = bool((opened.get("textures") or {}).get("has_textures"))
            if target >= start:
                answer = None
            elif mode == "decimate":
                answer = mw.call("simplify", allow_rejected=True, keep_fraction=target / start, rebake=textured)
            else:
                answer = mw.call("retopologize", allow_rejected=True, target_faces=target, rebake=textured,
                                 method="quadriflow" if "quadriflow" in mode else "isotropic",
                                 preserve_sharp=preserve_sharp)
            reduced, model_3d = give(mw)
        percent = 0.0
        if answer is None:
            report = f"Left as it is: the model has only {start:,} triangles already."
        elif not answer["success"]:
            report = (f"Not reduced: {answer['reason']}. The model was left as it was. Keep more triangles, or repair "
                      "the model first.")
        else:
            percent = round(100.0 * (1 - answer["info"]["final_faces"] / start), 1)
            report = U.reduction_report(answer, start, answer["analysis"]["stats"]["is_watertight"])
        return reduced, report + note_batch(mesh), percent, model_3d


# ---------------------------------------------------------------------- look
class MeshwrightCompareMesh:
    DESCRIPTION = "Measures two models the same way and shows them side by side: what changed, and what is still wrong."
    SEARCH_ALIASES = ["diagnose mesh", "analyze mesh", "before after 3d", "mesh info"]

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mesh_before": mesh_input(), "mesh_after": mesh_input()}, "hidden": NODE_ID}

    RETURN_TYPES = ("STRING", "INT", "INT", "IMAGE")
    RETURN_NAMES = ("report", "score_before", "score_after", "comparison_image")
    OUTPUT_TOOLTIPS = ("Every measurement that changed.", "Print readiness before, 0 to 100.",
                       "Print readiness after, 0 to 100.", "Both models, side by side.")
    FUNCTION = "compare"
    CATEGORY = CATEGORY

    def compare(self, mesh_before, mesh_after, unique_id=None):
        with session(unique_id) as mw:
            before, first = load(mw, mesh_before)["analysis"], draw(mw)
            after, second = load(mw, mesh_after)["analysis"], draw(mw)
        return (U.compare_report(before, after) + note_batch(mesh_before), int(before["score"]), int(after["score"]),
                M.pil_to_image(U.side_by_side(first, second)))


class MeshwrightPreview3D:
    DESCRIPTION = ("Draws the model as a picture, in its own colours. For a model you can turn, connect model_3d and "
                   "camera_info to Save 3D (Advanced): the camera then starts where the whole model is seen.")
    SEARCH_ALIASES = ["render mesh", "mesh to image", "3d thumbnail", "snapshot"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"mesh": mesh_input()},
            "optional": {
                "view": (["iso", "front", "back", "left", "right", "top", "bottom", "iso-back"], {"default": "iso"}),
                "size": ("INT", {"default": 768, "min": 256, "max": 2048, "step": 64, "tooltip": "Pixels each way."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("IMAGE", "FILE_3D", "LOAD3D_CAMERA")
    RETURN_NAMES = ("preview_image", "model_3d", "camera_info")
    OUTPUT_TOOLTIPS = ("The picture.", FILE_OUT, "A camera that sees the whole model, for Save 3D and Preview 3D (Advanced).")
    FUNCTION = "preview"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    def preview(self, mesh, view="iso", size=768, unique_id=None):
        with session(unique_id) as mw:
            load(mw, mesh)
            image = draw(mw, size, view)
            shape, model_3d = give(mw)
        return {"ui": show(image), "result": (M.pil_to_image(image), model_3d, framing(shape))}


class MeshwrightTextDisplay:
    DESCRIPTION = "Shows a report on the canvas."
    SEARCH_ALIASES = ["show text", "preview text", "report"]

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"text": ("STRING", {"forceInput": True})}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("text",)
    FUNCTION = "show_text"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    def show_text(self, text):
        return {"ui": words(text), "result": (text,)}


# ---------------------------------------------------------------------- for the printer
class MeshwrightMakePrintable:
    DESCRIPTION = ("One step from a generated model to one that prints: repairs it, gives it a real size, thickens walls "
                   "too thin for the printer, gives it a flat base, and checks it. The report says what each step did.")
    SEARCH_ALIASES = ["3d print", "prepare for printing", "print ready", "scale mesh", "resize mesh"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mesh": mesh_input(),
                "printer": printer_input(),
                "longest_mm": ("FLOAT", {"default": 100.0, "min": 0.0, "max": 5000.0, "step": 1.0, "tooltip":
                                         "How long its longest side should be, in millimetres. Generated models have no "
                                         "real size, so set one. 0: keep the size it has."}),
            },
            "optional": {
                "turn_for_fewest_supports": ("BOOLEAN", {"default": False, "tooltip": "Also turn the model the way up "
                                                         "that needs the fewest supports. It may end up lying down."}),
                "hollow_for_resin": ("BOOLEAN", {"default": False, "tooltip": "Also hollow it, with drain holes. For "
                                                 "resin printers: a slicer fills filament prints sparsely by itself."}),
                "material": (MATERIALS, {"default": "PLA", "tooltip": "For the filament estimate."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("MESH", "STRING", "BOOLEAN", "FILE_3D")
    RETURN_NAMES = ("mesh", "report", "ready", "model_3d")
    OUTPUT_TOOLTIPS = (MESH_OUT, "What each step did, and what is left to do.",
                       "True when the model is a closed solid and the printer can print it.", FILE_OUT)
    FUNCTION = "prepare"
    CATEGORY = CATEGORY

    @classmethod
    def VALIDATE_INPUTS(cls, printer=None):
        return True                         # printer_settings explains a printer that is not in the list

    def prepare(self, mesh, printer, longest_mm=100.0, turn_for_fewest_supports=False, hollow_for_resin=False,
                material="PLA", unique_id=None):
        settings, resin = printer_settings(printer), is_resin(printer)
        steps = ["repair", "scale", "walls", "base", "check", "cost"]
        steps += ["orient"] if turn_for_fewest_supports else []
        steps += ["hollow"] if hollow_for_resin and resin else []
        with session(unique_id) as mw:
            load(mw, mesh)
            flow = mw.call("make_printable", steps=steps, longest_mm=longest_mm, material=material, **settings)["flow"]
            printable, model_3d = give(mw)
        left = [s for s in flow["steps"] if s["status"] == "failed" or (s["status"] == "advice" and s["id"] == "check")]
        ready = bool(flow["after"]["watertight"] and not flow["after"]["critical"] and not left and not flow.get("stopped"))
        report = U.flow_report(flow)
        if hollow_for_resin and not resin:
            report += "\nNot hollowed: that is for resin printers. A slicer fills a filament print sparsely by itself."
        return printable, report + note_batch(mesh), ready, model_3d


class MeshwrightPrintCheck:
    DESCRIPTION = ("Measures the model against a printer: whether it fits, what is too fine to print, and roughly how much "
                   "filament or resin, money and time it takes. Can save the check as a page to keep or send.")
    SEARCH_ALIASES = ["printability", "print cost", "print time", "estimate filament", "checkup"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"mesh": mesh_input(), "printer": printer_input(any_resin=True)},
            "optional": {
                "material": (MATERIALS, {"default": "PLA"}),
                "infill_percent": ("FLOAT", {"default": 15.0, "min": 0.0, "max": 100.0, "step": 5.0}),
                "price": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 10000.0, "step": 0.5, "tooltip":
                                    "What a kilogram of filament, or a litre of resin, costs you. 0: no cost is shown."}),
                "save_report": ("BOOLEAN", {"default": False, "label_on": "save as a web page",
                                            "label_off": "only show it", "tooltip": "Saves the check, with two pictures of "
                                            "the model, as an HTML page in output/Meshwright."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("STRING", "BOOLEAN", "STRING")
    RETURN_NAMES = ("report", "printable", "report_file")
    OUTPUT_TOOLTIPS = ("The check and the estimate.", "True when the printer can print it as it is.",
                       "The saved page (empty when it was not saved).")
    FUNCTION = "check"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    @classmethod
    def VALIDATE_INPUTS(cls, printer=None):
        return True

    def check(self, mesh, printer, material="PLA", infill_percent=15.0, price=0.0, save_report=False, unique_id=None):
        chosen, resin = printer_settings(printer), is_resin(printer)
        machine = chosen or ({"technology": "resin", "pixel_um": 50.0} if resin
                             else {"technology": "fdm", "nozzle_mm": 0.4})
        cost = {"material": material, "infill_percent": infill_percent,
                "price_per_litre" if resin else "price_per_kg": price}
        estimate, why, saved = None, "Choose your resin printer for an estimate of resin and time.", ""
        with session(unique_id) as mw:
            load(mw, mesh)
            checked = mw.call("check_printer", **machine)["report"]
            if printer != ANY_RESIN:
                try:
                    estimate = mw.call("estimate_cost", **cost, **chosen)["estimate"]
                except MeshwrightError as exc:
                    why = str(exc)                          # an open model has no volume: the check still counts
            if save_report:
                saved = M.output_path("Meshwright/checkup", ".html")
                mw.call("export_checkup", path=saved, **cost, **chosen)
        report = U.check_report(checked, estimate, why) + note_batch(mesh) + (f"\nSaved: {saved}" if saved else "")
        printable = bool(checked["printable"] and (checked.get("fit") or {}).get("fits", True))
        return {"ui": words(report), "result": (report, printable, saved)}


class MeshwrightColourPrint:
    DESCRIPTION = ("Turns the model's texture into filaments and saves a 3MF your slicer opens ready coloured. Either a few "
                   "filament colours, or full colour: every colour mixed from cyan, magenta, yellow, white and black.")
    SEARCH_ALIASES = ["color print", "colour print", "multicolor", "ams", "cmyk", "filament colors", "3mf"]
    METHODS = ["filament colours", "full colour (mixed filaments)"]
    SLICERS = {"Bambu Studio 2.9.2 or later": "mixed", "PrusaSlicer 2.9.6 or later": "prusa",
               "Other slicers (layer bands)": "bands", "Other slicers (fine patches)": "dither"}

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mesh": mesh_input("A coloured model at its print size: connect Make Printable."),
                "printer": printer_input(filament_only=True),
                "method": (cls.METHODS, {"default": cls.METHODS[0], "tooltip": "filament colours: one spool for each "
                                         "colour. full colour: mixes a few spools layer by layer, for a printer that "
                                         "holds several."}),
                "colours": ("INT", {"default": 4, "min": 0, "max": 64, "tooltip": "How many colours. 2 to 32 for filament "
                                    "colours. For full colour, or with a picture connected, 0 finds how many the model "
                                    "needs."}),
            },
            "optional": {
                "picture": ("IMAGE", {"tooltip": "The picture the model was made from, on a plain background: only its "
                                      "colours are used, where the picture shows them. For filament colours."}),
                "my_filaments": ("STRING", {"default": "", "tooltip": "The colours you own, as in #ffffff, #d02020. "
                                            "Empty: the best colours for the model. For filament colours, without a "
                                            "picture."}),
                "slicer": (list(cls.SLICERS), {"tooltip": "The program that will open the full-colour file."}),
                "min_detail_mm": ("FLOAT", {"default": 0.8, "min": 0.0, "max": 10.0, "step": 0.1, "advanced": True,
                                            "tooltip": "Coloured specks smaller than this take the colour around them."}),
                "filename_prefix": ("STRING", {"default": "Meshwright/colour_print"}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("STRING", "IMAGE", "STRING")
    RETURN_NAMES = ("file_path", "preview_image", "report")
    OUTPUT_TOOLTIPS = ("The 3MF to open in your slicer.", "The model in the colours it will print in.",
                       "Each filament or mix, and how to open the file.")
    FUNCTION = "paint"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    @classmethod
    def VALIDATE_INPUTS(cls, printer=None):
        return True

    def paint(self, mesh, printer, method, colours=4, picture=None, my_filaments="", slicer="", min_detail_mm=0.8,
              filename_prefix="Meshwright/colour_print", unique_id=None):
        settings, full = printer_settings(printer), method == self.METHODS[1]
        owned = [c if c.startswith("#") else f"#{c}" for c in my_filaments.replace(",", " ").replace(";", " ").split()]
        with session(unique_id) as mw:
            load(mw, mesh)
            if full:
                answer = mw.call("make_full_colour", count=0 if colours < 2 else colours, min_detail_mm=min_detail_mm,
                                 **settings)
            elif picture is not None:
                answer = self._from_picture(mw, picture, 0 if colours < 2 else min(colours, 16), min_detail_mm)
            else:
                answer = mw.call("reduce_colours", count=max(2, min(32, colours)), min_detail_mm=min_detail_mm,
                                 **({"filaments": owned, "mode": "closest"} if owned else {}))
            path = M.output_path(filename_prefix, ".3mf")
            if full:
                saved = mw.call("export_full_colour", path=path, method=self.SLICERS.get(slicer, "mixed"), **settings)
            else:
                mw.call("export_model", path=path, format="3mf")
                saved = {"slicer_steps": ["Open the file in your slicer.", "Give each colour its filament."]}
            image = draw(mw)
        report = U.colour_report(path, answer["colours"]["paint"], saved) + note_batch(mesh)
        return {"ui": show(image), "result": (path, M.pil_to_image(image), report)}

    @staticmethod
    def _from_picture(mw, image, count, min_detail_mm):
        path = M.temp_path(".png")
        M.image_to_pil(image).save(path)
        try:
            return mw.call("colours_from_picture", path=path, count=count, min_detail_mm=min_detail_mm)
        finally:
            os.remove(path)


class MeshwrightAddFur:
    DESCRIPTION = ("Saves a multipart 3MF with bumps, quills, bristles, bridge hair or fuzzy skin. "
                   "Connect a closed model at print size. The preview includes the removable wall.")
    SEARCH_ALIASES = ("fur", "hair", "quills", "bristles", "fuzzy skin", "3mf")

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mesh": mesh_input("Connect Make Printable at the final print size in millimetres."),
                "style": (["bumps", "porcupine", "toothbrush", "hair", "fuzzy"],
                          {"tooltip": "Toothbrush needs a flat patch. Hair and fuzzy work best on upright sides. Fuzzy uses slicer settings."}),
                "side": (["+z", "+x", "-x", "+y", "-y", "-z"],
                         {"tooltip": "Print coordinates. +Z is up. Hair grows from upright skin: choose an X or Y side, "
                                     "and the strands go out to a cut-away wall that follows the shape."}),
                "length_mm": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 60.0, "step": 0.1,
                                         "tooltip": "0 uses the style default. Hair spans 10 to 60 mm. Other styles up to 30 mm."}),
                "density": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1000.0, "step": 0.1,
                                       "tooltip": "Strands per square centimetre. 0 uses the style default "
                                                  "(40, or 150 for hair). Limit 25,000 across all areas."}),
                "colour": ("STRING", {"default": "#975D3B", "tooltip": "Filament colour in #RRGGBB format."}),
            },
            "optional": {
                "previous": ("MESHWRIGHT_FUR", {"tooltip": "Connect an earlier Add Fur recipe and use the same original mesh."}),
                "area_name": ("STRING", {"default": "", "tooltip": "Part name in the slicer. Leave blank for an automatic name."}),
                "angle": ("FLOAT", {"default": 45.0, "min": 0.0, "max": 89.0, "step": 1.0,
                                     "tooltip": "Maximum face angle from the selected side, in degrees."}),
                "root_mm": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 10.0, "step": 0.1, "advanced": True,
                                       "tooltip": "Root diameter for solid strands. 0 uses the preset."}),
                "tip_mm": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 10.0, "step": 0.1, "advanced": True,
                                      "tooltip": "Tip diameter for solid strands. 0 uses the preset."}),
                "line_mm": ("FLOAT", {"default": 0.45, "min": 0.2, "max": 1.5, "step": 0.01, "advanced": True,
                                       "tooltip": "Hair only. Match the slicer's line width."}),
                "layer_mm": ("FLOAT", {"default": 0.2, "min": 0.05, "max": 0.6, "step": 0.01, "advanced": True}),
                "first_layer_mm": ("FLOAT", {"default": 0.2, "min": 0.05, "max": 0.8, "step": 0.01, "advanced": True}),
                "body_colours": ("INT", {"default": 1, "min": 1, "max": 31,
                                         "tooltip": "Use 1 for a plain body. Choose more to reduce a textured body to that many filaments."}),
                "filename_prefix": ("STRING", {"default": "Meshwright/fur"}),
                "placement": ("FLOAT", {"default": -1.0, "min": -1.0, "max": 1.0, "step": 0.05,
                                        "tooltip": "Where strands stand, from 0 (evenly spaced) to 1 (random). "
                                                   "-1 uses the style's own: nearly even spikes, random bumps, an even "
                                                   "bristle grid. Not for hair or fuzzy."}),
                "length_variation": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.05,
                                               "display": "slider",
                                               "tooltip": "0 makes every strand the full length. 0.5 makes them between half and "
                                                          "full length, each its own. Not for hair or fuzzy."}),
                "stand_up": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.05, "display": "slider",
                                       "tooltip": "0 points each strand straight out of the skin. 1 leans it towards "
                                                  "straight up, so strands on the sides print without supports. "
                                                  "Not for hair or fuzzy."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("MESH", "STRING", "FILE_3D", "STRING", "MESHWRIGHT_FUR")
    RETURN_NAMES = ("mesh", "report", "model_3d", "file_path", "recipe")
    OUTPUT_TOOLTIPS = ("Preview mesh including fur.", "Strand counts, filament numbers and printing notes.",
                       "GLB preview of the printed geometry.", "Multipart 3MF for the slicer.",
                       "Ordered areas for the previous input on another Add Fur node.")
    FUNCTION = "add"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    def add(self, mesh, style="bumps", side="+z", length_mm=0.0, density=10.0, colour="#975D3B",
            previous=None, area_name="", angle=45.0, root_mm=0.0, tip_mm=0.0, line_mm=0.45,
            layer_mm=0.2, first_layer_mm=0.2, body_colours=1, filename_prefix="Meshwright/fur",
            placement=-1.0, length_variation=0.0, stand_up=0.0, unique_id=None):
        base = os.path.realpath(M.output_dir())
        target = os.path.realpath(os.path.join(base, filename_prefix.strip() + ".3mf"))
        if os.path.isabs(filename_prefix.strip()) or not target.startswith(base + os.sep):
            raise MeshwrightError("Choose a filename prefix inside the ComfyUI output folder.")
        area = {"style": style, "side": side, "angle": angle, "colour": colour.strip()}
        if density:
            area["density"] = density
        if area_name.strip():
            area["name"] = area_name.strip()
        if length_mm:
            area["length_mm"] = length_mm
        if style == "fuzzy":
            area.pop("length_mm", None)
            area.pop("density", None)
        elif style == "hair":
            area.update(line_mm=line_mm, layer_mm=layer_mm, first_layer_mm=first_layer_mm)
        else:
            if root_mm:
                area["root_mm"] = root_mm
            if tip_mm:
                area["tip_mm"] = tip_mm
            if placement >= 0:
                area["spread"] = placement
            if length_variation:
                area["vary"] = length_variation
            if stand_up:
                area["lift"] = stand_up
        areas = [*(previous or ()), area]
        with session(unique_id) as mw:
            load(mw, mesh)
            if body_colours > 1:
                mw.call("reduce_colours", count=body_colours)
            path = M.output_path(filename_prefix, ".3mf")
            saved = mw.call("export_fur", path=path, areas=areas)
            # Export leaves the original unmodified. Reopen the actual file so the
            # downstream preview contains every strand and wall in the saved model.
            mw.call("load_model", path=path)
            preview, model_3d = give(mw)
        lines = [f"Saved {path}"]
        for row in saved["areas"]:
            if row["style"] == "fuzzy":
                lines.append(f'{row["name"]} covers {row["area_mm2"] / 100:.2f} cm2 on filament {row["filament"]} '
                             f'({row["colour"]}). The 3MF holds the fuzzy marks. GLB shows only their colour.')
                continue
            lines.append(f'{row["name"]} ({row["style"]}) has {row["count"]:,} strands '
                         f'on filament {row["filament"]} ({row["colour"]}).')
            if "span_mm" in row:
                lo, hi = row["span_mm"]
                lines.append(f"Bridges span {lo:.1f} to {hi:.1f} mm. Once cool, cut the strands close to the wall.")
        report = "\n".join(lines + saved["warnings"]) + note_batch(mesh)
        return {"ui": saved_files(report, path), "result": (preview, report, model_3d, path, tuple(areas))}


class MeshwrightHollow:
    DESCRIPTION = ("Hollows a model for a resin printer, with drain holes where the resin collects. It saves resin, and no "
                   "liquid stays inside to crack the print later.")
    SEARCH_ALIASES = ["hollow mesh", "shell", "drain holes", "resin"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mesh": mesh_input("A closed model at its print size: connect Make Printable."),
                "wall_mm": ("FLOAT", {"default": 2.0, "min": 1.0, "max": 10.0, "step": 0.1,
                                      "tooltip": "How thick the wall is."}),
                "drain_mm": ("FLOAT", {"default": 3.0, "min": 1.5, "max": 10.0, "step": 0.1,
                                       "tooltip": "How wide each drain hole is."}),
                "holes_per_cavity": ("INT", {"default": 2, "min": 1, "max": 2,
                                             "tooltip": "2 lets air in at the top while the resin runs out."}),
            },
            "optional": {
                "plugs": ("BOOLEAN", {"default": False,
                                      "tooltip": "Adds a plug for each hole beside the model, to glue in."}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("MESH", "STRING", "FILE_3D")
    RETURN_NAMES = ("mesh", "report", "model_3d")
    OUTPUT_TOOLTIPS = (MESH_OUT, "How much resin it saves.", FILE_OUT)
    FUNCTION = "hollow"
    CATEGORY = CATEGORY

    def hollow(self, mesh, wall_mm=2.0, drain_mm=3.0, holes_per_cavity=2, plugs=False, unique_id=None):
        with session(unique_id) as mw:
            load(mw, mesh)
            made = mw.call("hollow_model", wall_mm=wall_mm, drain_mm=drain_mm, holes_per_cavity=holes_per_cavity,
                           plugs=plugs)["hollow"]
            hollowed, model_3d = give(mw)
        return hollowed, U.hollow_report(made) + note_batch(mesh), model_3d


class MeshwrightPlinth:
    DESCRIPTION = "Stands the model on a plinth, with a name on it if you like. The two become one solid piece."
    SEARCH_ALIASES = ["base", "stand", "pedestal", "name plate", "text on model"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mesh": mesh_input("A closed model at its print size: connect Make Printable."),
                "shape": (["round", "rectangle", "outline"], {"default": "round",
                                                              "tooltip": "outline follows the model."}),
                "name_text": ("STRING", {"default": "", "tooltip": "Up to 24 characters. Empty: no name."}),
            },
            "optional": {
                "letters_mm": ("FLOAT", {"default": 6.0, "min": 2.0, "max": 50.0, "step": 0.5,
                                         "tooltip": "How tall the letters are."}),
                "letters": (["raised", "engraved"], {"default": "raised"}),
                "name_on": (["top", "side"], {"default": "top", "tooltip": "On top in front of the model, or on the "
                                              "plinth's front side."}),
                "margin_mm": ("FLOAT", {"default": 5.0, "min": 0.0, "max": 100.0, "step": 0.5,
                                        "tooltip": "How far it reaches past the model."}),
                "height_mm": ("FLOAT", {"default": 5.0, "min": 1.0, "max": 100.0, "step": 0.5}),
            },
            "hidden": NODE_ID,
        }

    RETURN_TYPES = ("MESH", "STRING", "FILE_3D")
    RETURN_NAMES = ("mesh", "report", "model_3d")
    OUTPUT_TOOLTIPS = (MESH_OUT, "The plinth's size, and anything to look at.", FILE_OUT)
    FUNCTION = "add"
    CATEGORY = CATEGORY

    def add(self, mesh, shape="round", name_text="", letters_mm=6.0, letters="raised", name_on="top", margin_mm=5.0,
            height_mm=5.0, unique_id=None):
        with session(unique_id) as mw:
            load(mw, mesh)
            made = mw.call("add_plinth", shape=shape, text=name_text.strip(), text_mm=letters_mm, style=letters,
                           name_on=name_on, margin_mm=margin_mm, height_mm=height_mm)["plinth"]
            standing, model_3d = give(mw)
        return standing, U.plinth_report(made) + note_batch(mesh), model_3d


NODE_CLASS_MAPPINGS = {
    "MeshwrightLoadModel": MeshwrightLoadModel,
    "MeshwrightFixMesh": MeshwrightFixMesh,
    "MeshwrightReduceMesh": MeshwrightReduceMesh,
    "MeshwrightMakePrintable": MeshwrightMakePrintable,
    "MeshwrightPrintCheck": MeshwrightPrintCheck,
    "MeshwrightColourPrint": MeshwrightColourPrint,
    "MeshwrightAddFur": MeshwrightAddFur,
    "MeshwrightHollow": MeshwrightHollow,
    "MeshwrightPlinth": MeshwrightPlinth,
    "MeshwrightCompareMesh": MeshwrightCompareMesh,
    "MeshwrightPreview3D": MeshwrightPreview3D,
    "MeshwrightTextDisplay": MeshwrightTextDisplay,
    "MeshwrightSaveMesh": MeshwrightSaveMesh,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "MeshwrightLoadModel": "Meshwright Load 3D Model 📂",
    "MeshwrightFixMesh": "Meshwright Fix Mesh 🔧",
    "MeshwrightReduceMesh": "Meshwright Reduce Mesh 📉",
    "MeshwrightMakePrintable": "Meshwright Make Printable 🖨️",
    "MeshwrightPrintCheck": "Meshwright Print Check & Cost 📏",
    "MeshwrightColourPrint": "Meshwright Colour Print 🎨",
    "MeshwrightAddFur": "Meshwright Add Fur 🦔",
    "MeshwrightHollow": "Meshwright Hollow for Resin 💧",
    "MeshwrightPlinth": "Meshwright Plinth & Name 🏛️",
    "MeshwrightCompareMesh": "Meshwright Compare & Diagnose 🔍",
    "MeshwrightPreview3D": "Meshwright 3D Preview 👁️",
    "MeshwrightTextDisplay": "Meshwright Report Display 📋",
    "MeshwrightSaveMesh": "Meshwright Save 3D Mesh 💾",
}
