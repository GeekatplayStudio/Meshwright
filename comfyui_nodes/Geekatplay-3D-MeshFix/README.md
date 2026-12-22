# Meshwright nodes for ComfyUI

**Geekatplay Studio · Vladimir Chopine** · [geekatplay.com](https://geekatplay.com) · [YouTube](https://www.youtube.com/@geekatplay)

Repair a 3D model, get it ready for your printer, turn its colours into filaments, hollow it, give it a
plinth with a name, and make texture maps, all inside a ComfyUI workflow. The nodes ask the
[Meshwright](https://github.com/GeekatplayStudio/Meshwright) on your computer to do the work, in the
background and with no window, so the result is the same as in the program. Nothing leaves your computer.

## Install

1. Install Meshwright: download and run `Meshwright-…-Setup.exe` from
   [the latest release](https://github.com/GeekatplayStudio/Meshwright/releases/latest).
2. Open Meshwright, click **ComfyUI Nodes** at the top, check the folder, and click **Install Nodes**.
3. Close ComfyUI and start it again.

After updating Meshwright, do step 2 and 3 once more to get the new nodes. Workflows you saved with
earlier versions keep working.

Copying this folder into `ComfyUI/custom_nodes` yourself works too, when Meshwright was installed with
Setup: the nodes find it. Nothing has to be added to ComfyUI's Python.

## Ready workflows

In ComfyUI, open **Templates** and choose **Geekatplay-3D-MeshFix**. Each one has a note that says what to
press, and all but the second run at once with the small models that come with the nodes.

| Workflow | What it does |
|---|---|
| `mesh_fix_workflow` | Repairs a broken model, makes it lighter, shows before and after, saves an STL |
| `image_to_3d_print` | One picture to a 3D model (Hunyuan3D 2.1) to a 3MF in the picture's own colours |
| `colour_print` | A coloured model as filament colours, and as full colour mixed from a few spools |
| `fur_and_hair` | Adds bumps to the sample rocket and saves a multipart 3MF and a GLB preview |
| `resin_figure` | Real size, plinth with a name, hollow with drain holes, checked and priced |
| `picture_to_texture` | A picture to normal, roughness and other maps, put on a model |

`image_to_3d_print` needs one model file, 7.4 GB; its note has the link and the folder.

## Add fur or hair

Connect **Make Printable** to **Add Fur** at the final print size in millimetres. Solid strands and bridge hair need
Meshwright with manifold3d installed. Use **file_path** for the slicer. **mesh** and **model_3d**
show the exported geometry, including removable walls. Use **body_colours** above 1 to keep
filament colours from a textured model. Check each part's spool assignment in the slicer.

For multiple areas, connect the same prepared model to each **mesh** input and pass **recipe**
to the next **previous** input. Recipes store selections and settings only. Each node saves
its own 3MF. Use the last one for all areas. Later selections win where areas overlap.

For **fuzzy**, pick an upright side such as +X. The 3MF marks the selected faces for
fuzzy skin and the GLB shows the colour only. Set thickness and spacing in the slicer.
Inspect the sliced outer wall and paint the coloured area there if the marks are missing.

For **hair**, select an upright side with a clear path to the bed-supported wall. Start with
`+x` and 20 mm. Match layer heights and line width to your slicer, keep the original scale
and orientation, and check the bridge paths and cooling. After the print cools, cut the
strands close to the wall with scissors. Check the node's report for warnings.

## The nodes

You find them under **Geekatplay Studio - Vladimir Chopine / Meshwright 3D**, or by double-clicking the canvas
and typing *meshwright*.

| Node | What it does |
|---|---|
| **Load 3D Model** | Opens OBJ, FBX, GLB, GLTF, STL, PLY, 3MF, DAE, OFF, BLEND, or a ZIP with one inside |
| **Fix Mesh** | Meshwright's whole repair, with a report. *pieces* can keep only the largest piece |
| **Reduce Mesh** | Fewer triangles, or new even ones; the texture is kept |
| **Make Printable** | Repair, real size, walls, flat base, print check and cost in one step, for your printer |
| **Print Check** | Will it print on your printer, what it costs and how long it takes; can save a web page |
| **Colour Print** | A coloured 3MF for your slicer: a few filament colours, or full colour mixed from a few spools. Connect the picture a model was made from and its colours are used |
| **Add Fur** | Adds bumps, quills, a flat bristle grid, bridge hair or fuzzy skin and exports a multipart 3MF |
| **Hollow** | Hollow for resin, with drain holes |
| **Plinth** | A base under the figure, with a name on it |
| **Compare** | Every measurement before and after, and both models side by side |
| **3D Preview** | A picture of the model, and a camera that sees all of it for *Save 3D (Advanced)* |
| **Save 3D Mesh** | STL, OBJ, GLB, PLY, 3MF or OFF |
| **Text Display** | Shows a report on the canvas |
| **UV Unwrap**, **Image to PBR**, **Apply PBR Textures**, **Save Baked GLB** | Texture maps from a picture, on a model |
| **Send to Meshwright** | Opens the model in the Meshwright window, and starts Meshwright if it is closed |

Every model input takes ComfyUI's own **MESH** and **3D files**, and the trimesh models of other 3D packs.
Every result comes out both as a mesh and as a 3D file, so it connects to any other 3D node.

The turning 3D view in the workflows is ComfyUI's own *Save 3D (Advanced)*, so they need a ComfyUI from
August 2026 or later. The nodes themselves work in older versions as well.

## If something goes wrong

- **The Meshwright program was not found**: open Meshwright, click **ComfyUI Nodes**, install the nodes
  again and restart ComfyUI. This happens when Meshwright was moved or installed afterwards.
- **A node stops with a red message**: it says what is wrong with the model and which node to put
  before it.
- **The first node takes a few seconds longer**: Meshwright is starting. It stays ready for ten minutes
  after the last run, then closes.
- **Cancel** in ComfyUI also stops Meshwright's work.

## For developers

`bridge.py` talks to `Meshwright --mcp` (the same [MCP server](../../docs/MCP.md) assistants use), `meshes.py`
turns models into GLB files and back. `meshwright_config.json`, written by the installer, says where
Meshwright is. The workflows are written by `scripts/make_comfyui_workflows.py`.

© 2026 Geekatplay Studio. MIT licence. Meshwright™ is a trademark of Geekatplay Studio.
