"""
The ComfyUI nodes, run the way ComfyUI runs them: each node asks a Meshwright in the background
(started here from this project) to do the work. ComfyUI itself is not needed.
"""
import importlib
import json
import os
import re
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

from scripts import install_comfyui_nodes as installer
from scripts import make_comfyui_workflows as workflows

PACKAGE = "comfyui_nodes.Geekatplay-3D-MeshFix"
pack = importlib.import_module(PACKAGE)
nodes = importlib.import_module(PACKAGE + ".nodes")
textures = importlib.import_module(PACKAGE + ".texture_nodes")
meshes = importlib.import_module(PACKAGE + ".meshes")
bridge = importlib.import_module(PACKAGE + ".bridge")
send_node = importlib.import_module(PACKAGE + ".send_node")
NODES = pack.NODE_CLASS_MAPPINGS
P1S, MARS = "Bambu Lab P1S", "Elegoo Mars 4 Ultra"
ROOT = workflows.ROOT

# Settings and outputs of the nodes in 2.27 and before. Saved workflows hold settings and links by
# position, so these must stay first and in this order; new ones go after them.
BEFORE = {
    "MeshwrightFixMesh": (["strict_watertight", "fix_slivers", "min_sliver_angle", "voxel_pitch", "max_passes", "force"],
                          ["MESH", "STRING", "STRING", "BOOLEAN"]),
    "MeshwrightReduceMesh": (["mode", "reduction_factor", "target_faces", "preserve_sharp"], ["MESH", "STRING", "FLOAT"]),
    "MeshwrightLoadModel": (["file_path"], ["MESH", "STRING"]),
    "MeshwrightCompareMesh": ([], ["STRING", "INT", "INT", "IMAGE"]),
    "MeshwrightPreview3D": ([], ["IMAGE"]),
    "MeshwrightSaveMesh": (["filename_prefix", "format", "scale_unit", "align_origin"], ["STRING", "STRING"]),
    "MeshwrightTextDisplay": ([], ["STRING"]),
    "MeshwrightUVUnwrap": ([], ["MESH", "INT", "INT", "STRING"]),
    "MeshwrightImageToPBR": (["normal_strength", "opengl_normal", "roughness_min", "roughness_max", "metallic",
                              "ao_intensity"], ["PBR_MATERIAL", "IMAGE", "IMAGE", "IMAGE", "IMAGE", "IMAGE"]),
    "MeshwrightApplyTextures": (["dilate_gutters"], ["MESH", "PBR_MATERIAL", "STRING"]),
    "MeshwrightSaveGLB": (["filename_prefix"], ["STRING"]),
    "MeshwrightSendToApp": (["file_path", "name", "start_meshwright"], ["STRING"]),
}


def settings(node):
    spec = node.INPUT_TYPES()
    return [name for part in ("required", "optional") for name, (kind, *more) in spec.get(part, {}).items()
            if isinstance(kind, list) or (kind in workflows.WIDGETS and not (more and more[0].get("forceInput")))]


# ---------------------------------------------------------------------- with no Meshwright
def test_every_node_has_a_name_and_describes_itself():
    assert set(NODES) == set(pack.NODE_DISPLAY_NAME_MAPPINGS) and set(BEFORE) < set(NODES)
    for name, node in NODES.items():
        assert len(node.RETURN_TYPES) == len(node.RETURN_NAMES), name
        assert node.DESCRIPTION and callable(getattr(node, node.FUNCTION)), name
        assert node.CATEGORY.startswith("Geekatplay Studio - Vladimir Chopine/Meshwright 3D"), name


@pytest.mark.parametrize("name", BEFORE)
def test_workflows_saved_with_earlier_versions_still_fit(name):
    had, gave = BEFORE[name]
    assert settings(NODES[name])[:len(had)] == had
    assert list(NODES[name].RETURN_TYPES)[:len(gave)] == gave


def test_the_nodes_need_nothing_comfyui_does_not_have():
    folder = os.path.dirname(pack.__file__)
    for file in os.listdir(folder):
        if file.endswith(".py"):
            with open(os.path.join(folder, file), encoding="utf-8") as handle:
                source = handle.read()
            found = set(re.findall(r"^(?:from|import) (\w+)", source, re.M)) - set(sys.stdlib_module_names)
            assert found <= {"numpy", "PIL"}, file


def test_every_model_input_takes_the_same_kinds_of_model():
    assert send_node.MeshwrightSendToApp.INPUT_TYPES()["optional"]["mesh"][0] == meshes.MODEL_INPUT


def test_the_printers_are_the_ones_meshwright_knows_by_the_ids_it_uses():
    from engine import printers
    named = nodes.printers()
    assert len(named) > 100 and {P1S, MARS} <= set(named)
    for machine in named.values():
        assert nodes.machine_id(machine) == printers.machine_id(machine)
    assert printers.find(nodes.machine_id(named[P1S])) is not None


def test_the_workflows_in_the_repository_are_the_ones_the_script_writes():
    for name, data in workflows.files().items():
        with open(os.path.join(workflows.FOLDER, name), "rb") as handle:
            found = handle.read()
        if name.endswith(".json"):
            same = found.replace(b"\r\n", b"\n") == data
        else:                                # another Pillow or numpy writes the same model in other bytes
            one, two = meshes.read_glb(found), meshes.read_glb(data)
            same = (np.allclose(one["vertices"], two["vertices"], atol=1e-4) and np.array_equal(one["faces"], two["faces"])
                    and np.allclose(one["uvs"], two["uvs"]) and one["texture"].tobytes() == two["texture"].tobytes())
        assert same, f"{name}: run scripts/make_comfyui_workflows.py"


@pytest.mark.parametrize("build", workflows.WORKFLOWS, ids=lambda b: b.__name__)
def test_a_workflow_is_whole(build):
    made = json.loads(build().text())
    by_id = {n["id"]: n for n in made["nodes"]}
    for number, source, out, target, into, kind in made["links"]:
        assert number in by_id[source]["outputs"][out]["links"]
        wanted = by_id[target]["inputs"][into]
        assert wanted["link"] == number
        ours = wanted["type"].split(",")
        assert kind in ours or any(k.startswith(kind) or kind.startswith(k) for k in ours), (kind, ours)
    boxes = [(n["pos"][0], n["pos"][1] - 30, n["pos"][0] + n["size"][0], n["pos"][1] + n["size"][1]) for n in made["nodes"]]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], "two nodes overlap"
    # In ComfyUI 1.62 this one stays empty when no other 3D node is in the workflow.
    assert not any(n["type"] == "Preview3DAdvanced" for n in made["nodes"])


def test_a_glb_keeps_its_shape_texture_and_point_colours():
    points = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], np.float32)
    faces = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]])
    uv = np.array([[0, 0], [1, 0], [0, 1], [1, 1]], np.float32)
    colours = np.linspace(0, 1, 12, dtype=np.float32).reshape(4, 3)
    back = meshes.read_glb(meshes.write_glb(points, faces, uv, colours, Image.new("RGB", (4, 4), (200, 30, 40))))
    assert np.array_equal(back["vertices"], points) and np.array_equal(back["faces"], faces)
    assert np.allclose(back["uvs"], uv) and np.allclose(back["vertex_colors"], colours)
    assert back["texture"].getpixel((1, 1)) == (200, 30, 40)


def test_the_words_on_a_node_are_never_taken_for_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr(meshes, "output_dir", lambda: str(tmp_path))
    said = nodes.saved_files("Saved it as a.glb", str(tmp_path / "Meshwright" / "a.glb"), str(tmp_path.parent / "b.glb"))
    assert not said["text"][0].lower().endswith(".glb")       # ComfyUI lists such a text as a file
    assert said["3d"] == [{"filename": "a.glb", "subfolder": "Meshwright", "type": "output"}]


@pytest.mark.parametrize("size", [(1, 1, 1), (20, 250, 20), (300, 5, 200), (0.01, 0.02, 0.01)])
def test_the_camera_sees_the_whole_model(size):
    corners = np.array([[x, y, z] for x in (0, size[0]) for y in (0, size[1]) for z in (0, size[2])], float)
    camera = nodes.framing(meshes.PlainMesh(corners[None] + 7, None))
    stood = corners - [size[0] / 2, 0, size[2] / 2]            # how ComfyUI places it: centred, on the grid
    eye, aim = (np.array([camera[k][a] for a in "xyz"]) for k in ("position", "target"))
    ahead = (aim - eye) / np.linalg.norm(aim - eye)
    rays = stood - eye
    away = np.degrees(np.arccos(rays @ ahead / np.linalg.norm(rays, axis=1)))
    assert away.max() < camera["fov"] / 2 and away.max() > 5


def test_without_meshwright_the_message_says_where_to_get_it(monkeypatch):
    monkeypatch.setattr(bridge, "launch_command", lambda: None)
    bridge.shut_down()
    with pytest.raises(bridge.MeshwrightError, match="Install it from http"):
        nodes.MeshwrightLoadModel().load_model("")


# ---------------------------------------------------------------------- installing
def test_installing_over_an_earlier_version(tmp_path):
    folder = tmp_path / "ComfyUI" / "custom_nodes" / installer.FOLDER_NAME
    old = folder / "examples"
    old.mkdir(parents=True)
    sample = os.path.join(workflows.FOLDER, "sample_model.obj")
    with open(sample, "rb") as handle:
        (old / "sample_model.obj").write_bytes(handle.read())
    (old / "mesh_fix_workflow.json").write_text("{}")          # changed by the person: stays
    done = installer.install_nodes(str(tmp_path / "ComfyUI"))
    assert done["success"] and os.path.isfile(done["sample_workflow"])
    assert [p.name for p in old.iterdir()] == ["mesh_fix_workflow.json"]
    assert {p.name for p in (folder / "example_workflows").iterdir()} == set(workflows.files()) | {"sample_model.obj"}
    assert (folder / "bridge.py").is_file() and (folder / "web" / "meshwright.js").is_file()
    assert not list(folder.rglob("__pycache__"))
    with open(folder / "meshwright_config.json", encoding="utf-8") as handle:
        assert json.load(handle)["meshwright_root"]


def test_an_untouched_old_example_folder_goes(tmp_path, monkeypatch):
    monkeypatch.setitem(installer.OLD_EXAMPLES, "mesh_fix_workflow.json", "bf21a9e8fbc5a3846fb05b4fa0859e0917b2202f")
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "mesh_fix_workflow.json").write_bytes(b"{}")
    installer.remove_old_examples(str(tmp_path))
    assert not (tmp_path / "examples").exists()


# ---------------------------------------------------------------------- with a Meshwright
@pytest.fixture(scope="module")
def meshwright(tmp_path_factory):
    """This project's Meshwright in the background, and folders of its own for everything written."""
    home = tmp_path_factory.mktemp("comfy")
    patch = pytest.MonkeyPatch()
    patch.setenv("LOCALAPPDATA", str(home))
    patch.setattr(meshes, "_folder", lambda kind: str(home / kind))
    patch.setattr(bridge, "launch_command", lambda: [sys.executable, os.path.join(ROOT, "packaging", "launcher.py")])
    bridge.shut_down()
    yield home
    bridge.shut_down()
    patch.undo()


def run(name, *args, **kwargs):
    node = NODES[name]()
    answer = getattr(node, node.FUNCTION)(*args, **kwargs)
    result = answer["result"] if isinstance(answer, dict) else answer
    assert len(result) == len(node.RETURN_TYPES)
    return result


@pytest.fixture(scope="module")
def rocket(meshwright):
    return run("MeshwrightLoadModel", "sample_rocket.glb")[0]


def triangles(mesh):
    return mesh.faces.shape[1]


def test_repair_reduce_compare_and_save(meshwright):
    broken, about, _ = run("MeshwrightLoadModel")
    assert "demo" in about.lower()
    fixed, report, summary, closed, _ = run("MeshwrightFixMesh", broken)
    assert closed is True and report and summary
    small, _, percent, _ = run("MeshwrightReduceMesh", fixed, reduction_factor=0.5)
    assert triangles(small) < 0.6 * triangles(fixed) and 40 < percent < 60
    _, before, after, picture = run("MeshwrightCompareMesh", broken, small)
    assert after > before and picture.shape[0] == 1 and picture.shape[3] == 3
    one = run("MeshwrightFixMesh", broken, pieces="largest piece only")[0]
    assert triangles(one) < triangles(fixed)
    path, status, _ = run("MeshwrightSaveMesh", small, format="stl")
    assert os.path.getsize(path) == 84 + 50 * triangles(small) and "Printable solid: yes" in status
    assert path != run("MeshwrightSaveMesh", small, format="stl")[0]       # never over an earlier file


def test_a_texture_comes_through_the_nodes(rocket):
    assert rocket.texture is not None and rocket.uvs is not None
    assert run("MeshwrightFixMesh", rocket)[0].texture is not None
    picture, model, camera = run("MeshwrightPreview3D", rocket, size=256)
    assert picture.shape == (1, 256, 256, 3) and model and camera["target"]["y"] > 1
    red = (picture[0, ..., 0] - picture[0, ..., 1]) > 0.3
    assert red.mean() > 0.02


def test_prepared_for_a_printer_and_coloured(rocket):
    ready, report, is_ready, _ = run("MeshwrightMakePrintable", rocket, P1S, 90.0)
    size = np.ptp(ready.vertices[0], axis=0)
    assert is_ready and report and abs(size.max() - 90) < 0.1 and size.argmax() == 1      # still standing, Y up
    path, picture, colours = run("MeshwrightColourPrint", ready, P1S, "filament colours", 4)
    assert path.endswith(".3mf") and os.path.getsize(path) > 1000 and "#" in colours
    full = run("MeshwrightColourPrint", ready, P1S, "full colour (mixed filaments)", 0)
    assert os.path.getsize(full[0]) > 1000 and full[0] != path


def test_a_resin_figure(rocket):
    ready = run("MeshwrightMakePrintable", rocket, MARS, 80.0)[0]
    figure = run("MeshwrightPlinth", ready, name_text="ROCKET")[0]
    assert np.ptp(figure.vertices[0], axis=0)[1] > 81
    hollow, report, _ = run("MeshwrightHollow", figure)
    assert triangles(hollow) > triangles(figure) and report
    checked, printable, page = run("MeshwrightPrintCheck", hollow, MARS, price=30.0, save_report=True)
    assert printable is True and os.path.isfile(page) and "ml" in checked


def test_picture_to_texture_on_a_model(rocket):
    picture = np.zeros((1, 64, 64, 3), np.float32)
    picture[0, :, :32], picture[0, :, 32:] = (0.9, 0.2, 0.1), (0.1, 0.3, 0.8)
    maps, albedo, normal, *_ = run("MeshwrightImageToPBR", picture)
    assert np.abs(albedo - picture).max() < 0.01 and normal.shape == picture.shape
    flat, islands, _, _, _ = run("MeshwrightUVUnwrap", rocket)
    assert islands >= 1
    put, again, summary, file = run("MeshwrightApplyTextures", flat, maps)
    assert put.texture is not None and again and summary
    path, _ = run("MeshwrightSaveGLB", file)
    with open(path, "rb") as handle:
        assert b"normalTexture" in handle.read()


def test_what_cannot_be_done_is_said_in_a_sentence(rocket, meshwright):
    broken = run("MeshwrightLoadModel")[0]
    for name, args in (("MeshwrightHollow", (broken,)), ("MeshwrightMakePrintable", (rocket, "Nope 3000")),
                       ("MeshwrightLoadModel", ("gone.stl",)), ("MeshwrightFixMesh", (None,))):
        with pytest.raises(bridge.MeshwrightError) as caught:
            run(name, *args)
        said = str(caught.value)
        assert said.strip().endswith(".") and "Traceback" not in said and "Error:" not in said, said
    assert run("MeshwrightFixMesh", rocket)[3] is True         # and the next node works


def test_cancel_stops_meshwright_and_the_next_run_starts_it_again(rocket, monkeypatch):
    before = bridge._running["process"].process

    def cancelled():
        raise KeyboardInterrupt

    monkeypatch.setattr(bridge, "_check_interrupt", cancelled)
    with pytest.raises(KeyboardInterrupt):
        run("MeshwrightFixMesh", rocket)
    assert before.wait(10) is not None
    monkeypatch.undo()
    assert run("MeshwrightFixMesh", rocket)[3] is True
    assert bridge._running["process"].process.pid != before.pid


def test_nothing_is_left_running(rocket):
    process = bridge._running["process"].process
    bridge.shut_down()
    assert process.wait(10) is not None


def test_the_script_that_writes_the_workflows_runs_by_itself():
    done = subprocess.run([sys.executable, "-c", "import scripts.make_comfyui_workflows as w; print(len(w.files()))"],
                          cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.stdout.strip() == "7", done.stderr


def test_add_fur_template_uses_the_exported_geometry(rocket):
    pytest.importorskip("manifold3d")
    data = json.loads(workflows.fur_and_hair().text())
    item = next(n for n in data["nodes"] if n["type"] == "MeshwrightAddFur")
    values = dict(zip(settings(NODES["MeshwrightAddFur"]), item["widgets_values"]))
    prepared, _, _, model = run("MeshwrightMakePrintable", rocket, P1S, 60.0)
    preview, report, glb, path, recipe = run("MeshwrightAddFur", model, **values)
    assert os.path.isfile(path) and path.endswith(".3mf")
    assert "filament 4" in report and "#975D3B" in report
    assert triangles(preview) > triangles(prepared)
    assert recipe[0]["style"] == "bumps" and recipe[0]["length_mm"] == 1.2
    assert recipe[0]["spread"] == 0.0 and recipe[0]["vary"] == 0.3      # even, a little uneven in height
    picture, _, _ = run("MeshwrightPreview3D", glb, size=256)
    assert picture.shape == (1, 256, 256, 3)


def test_chain_fur_and_bridge_hair(meshwright):
    pytest.importorskip("manifold3d")
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    import trimesh

    source = meshwright / "closed.stl"
    trimesh.creation.box(extents=(10, 10, 10)).export(source)
    first, _, _, path, recipe = run("MeshwrightAddFur", str(source), area_name="Crown")
    second, report, _, combined, both = run("MeshwrightAddFur", str(source), style="hair", side="+x",
                                          area_name="Tail", previous=recipe, colour="#883311", length_mm=15)
    assert combined != path and os.path.isfile(path)
    assert triangles(second) > triangles(first)
    assert len(recipe) == 1 and len(both) == 2
    assert "Tail" in report and "filament 3" in report and "15.0 mm" in report
    with ZipFile(combined) as archive:
        cfg = ET.fromstring(archive.read("Metadata/model_settings.config"))
        parts = [{e.get("key"): e.get("value") for e in node} for node in cfg.iter("part")]
        assert [(r["name"], r["extruder"]) for r in parts] == [
            ("Body", "1"), ("Crown", "2"), ("Tail", "3"), ("Tail - Cut away wall", "3")]
    with pytest.raises(bridge.MeshwrightError, match="upright"):
        run("MeshwrightAddFur", str(source), style="hair", side="+z")


@pytest.mark.parametrize("prefix", ["../outside", "Meshwright/../../outside"])
def test_fur_output_stays_inside_comfy_output(meshwright, prefix):
    with pytest.raises(bridge.MeshwrightError, match="output folder"):
        run("MeshwrightAddFur", None, filename_prefix=prefix)


def test_fur_workflow_wires_the_two_reports_separately():
    graph = json.loads(workflows.fur_and_hair().text())
    targets = [(target, slot) for _, _, _, target, slot, _ in graph["links"]]
    assert len(set(targets)) == len(targets)
    reports = [n for n in graph["nodes"] if n["type"] == "MeshwrightTextDisplay"]
    assert len(reports) == 2
    assert all(n["inputs"][0]["link"] is not None for n in reports)


def test_comfy_fuzzy_skin_is_face_paint(meshwright):
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    import trimesh

    path = meshwright / "fuzzy.stl"
    trimesh.creation.box(extents=(10, 10, 10)).export(path)
    preview, report, _, file_path, recipe = run("MeshwrightAddFur", str(path), style="fuzzy", side="+x")
    assert triangles(preview) == 12
    assert "1.00 cm2" in report and "filament 2" in report
    assert "density" not in recipe[0]
    with ZipFile(file_path) as archive:
        doc = ET.fromstring(archive.read("3D/3dmodel.model"))
        assert len(doc.findall(".//{*}triangle[@paint_fuzzy_skin='4']")) == 2
