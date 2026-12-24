# Python API

Everything the desktop app and the MCP server can do is a method on `MeshService`.

```python
from engine.service import MeshService

svc = MeshService()                    # autosave=True by default
svc.load("miniature.stl")
print(svc.current.analysis["verdict"])  # 'Repair required'

svc.repair()                            # measured, verified, undoable
svc.fix_slivers(min_angle_deg=1.0)
svc.smooth(strength=0.5)              # even out bumps; keeps size, sharp edges and texture
svc.smooth(0.5, faces=svc.smooth_area([[0, 0, 10]], 3.0)["faces"])   # only the faces round that point
svc.retopo(20000, method="quadriflow")
result = svc.export_model("miniature_print_ready.stl", "stl", scale_unit="mm", align_origin=True)
for warning in result["result"]["warnings"]:
    print(warning)                      # e.g. 'not a closed solid - 412 edges are open'

svc.export_report("miniature_report.json")
svc.close()                             # clears the crash-recovery snapshots
```

## Constructor

```python
MeshService(log=None, autosave=True, progress=None)
```

- `log(message, level)` — called for every step; `level` is `info` / `ok` / `warn` / `error`.
  A logger that raises can never abort an operation.
- `autosave` — write a background snapshot of every accepted state for crash recovery.
- `progress(**event)` — called when a long operation starts and finishes:

  ```python
  {"state": "start", "operation": "retopo", "label": "Smart retopology to 50,000 faces",
   "faces": 1994490, "eta": 92.7, "eta_text": "about 1–3 minutes"}
  {"state": "done",  "operation": "retopo", "label": "...", "elapsed": 88.4}
  ```

  Use it to drive a progress bar or a status line. `engine.service.estimate_seconds(operation, faces)`
  and `describe_duration(seconds)` are available on their own if you want the estimate without
  running anything.

## Operations

| Method | Returns |
|---|---|
| `load(path)` | Full result: analysis, stats, shells, preview, state id |
| `load_demo()` | The same, for the built-in test object — no file needed |
| `analyze()` | Fresh diagnostics for the current mesh |
| `repair(strict_watertight=True, force=False)` | Result + `report` with `fixes`, `changes`, `passes` |
| `fix_slivers(min_angle_deg=1.0, force=False)` | Result + `info` (`before`, `after`, `collapsed`, `flipped`, `skipped`) |
| `smooth(strength=0.5, keep_sharp=True, keep_borders=True, sharp_angle_deg=40.0, force=False)` | Result + `info`: how far the surface moved (`max_mm`, `mean_mm`, `relative_pct` of the longest side), `passes`, `roughness_before_mm` / `roughness_after_mm`, `volume_before` / `volume_after` / `volume_change_pct` (None for an open model), `sharp_edges`, `border_edges`, `held_vertices`. Faces, texture coordinates, colours and paint are unchanged |
| `smooth(..., faces=[...])` | Only those faces (numbers, 0 to faces - 1) are smoothed: the corners on the area's edge are held, the smoothing fades in from there (in full from `mesh_smooth.FADE`, half the way to the area's middle), nothing outside moves, and a closed model's volume is put back inside the area. `info` adds `area_faces` and `area_vertices`, and `mean_mm` is the area's. An empty list, or an area with every corner on its edge, is refused |
| `smooth_area(points=None, radius=0, faces=None, erase=False)` | The faces within `radius` (model units) of `points` (model coordinates) added to `faces`, or with `erase` taken from them; changes nothing. Returns `faces`, `count` and `shape` (the area's outline, as `material_areas.shape` gives it, for the viewer) |
| `simplify(keep_fraction=0.5, force=False)` | Result + `info` including `deviation` |
| `retopo(target_faces, method="quadriflow", preserve_sharp=True, adaptive=True)` | Result + `info` |
| `remove_shells(indices)` | Result for the remaining geometry |
| `rotate(matrix)` | `stats`, `centre`, `bounds` — no geometry payload |
| `undo()` / `redo()` / `revert()` | Result for the state you land on |
| `state_list()` | `[{id, operation, verdict, score, faces}, …]` |
| `park(folder=None)` | Puts the whole model away on disk and lets go of its memory: `{folder, files, bytes, seconds}`. Anything that needs the model brings it back by itself |
| `unpark()` | Brings a parked model back (undo and redo history included) and returns the result for its current state |
| `export_model(path, export_format="stl", scale_unit="mm", align_origin=True)` | `{"result": {...}}` — format is stl, obj, ply, off, glb, gltf or 3mf |
| `export_stl(path, scale_unit="mm", align_origin=True)` | The same, fixed to STL |
| `report()` / `export_report(path)` | The full JSON report |
| `snapshot(view="iso", size=768)` | `png_base64`: a picture of the model from front, back, left, right, top, bottom, iso or iso-back, in the colours it would print in. Changes nothing |

### Drawn cuts and the fit test strip

Cuts are given as a list of dicts, `{"id", "name", "normal", "at", "scope", "joint"}` (and `"loop"` for a curved
one), in the model's own units (`scale_unit`), `scope` being `"limb"`, `"main"` (the whole model, but nothing
under 2% of its volume is cut off) or `"all"`, as described in [MCP.md](MCP.md#drawn-cuts-and-the-fit-test-strip). Every size that comes back is
in millimetres. `printer_id` is whose joints these are (its kind, finest line and kept clearances, never its
size); empty uses the printer last used with the model.

| Method | Returns |
|---|---|
| `cut_from_line(a, b, view, scale_unit="mm")` | The plane of a cut drawn as a line: `a`, `b` the two points clicked on the model, `view` the direction looked along. `normal` (facing the smaller part) and `at` (in the middle of the limb). Changes nothing |
| `cut_from_loop(points, follow_crease=False, scale_unit="mm")` | The curved cut through a loop of points clicked round a limb: 4 to 60, in order, the first not repeated. `loop` (as many points, in the same order, each moved onto the full model), `normal` (the way the parts pull apart, facing the smaller part), `at` (the middle of the face) and `notes` (plain sentences, usually empty). Refused, saying what to change, where no smooth cut goes through it. Changes nothing |
| `loop_features()` | `follow_crease`: whether this engine can move a loop into a crease. It is `false`: with it asked for, `cut_from_loop` uses the points as clicked and says so in `notes` |
| `suggest_cuts(posable=False, scale_unit="mm", printer_id="")` | Where this model parts well, whatever its shape: `cuts`, at most 12, best first, ready for `preview_cuts` and `make_cuts` as they are (none crosses another; each has the joint that fits: a tab, else a pin, else none; with `posable`, posable balls for the head, arms and legs where they fit; a curved cut also has its `loop`), `parts` and `notes`. Changes nothing. Up to a minute on five million triangles |
| `preview_cuts(cuts, scale_unit="mm", printer_id="")` | `parts` and, per cut, `ok`, `problems`, `frame`, `outline`, `area_mm2`, `thickness_mm`, `joints` (every size filled in, with `limits` and `shape`). A cut with a `loop` also has `face` (`vertices`, `faces`: the curved face as it will be, at most 4000 triangles), its `outline` follows the curve, and each of its joints has `at`, the middle of its flat pad. Changes nothing; what it works out is kept for the step on screen |
| `cuts_savings(cuts, scale_unit="mm", printer_id="")` | `before`, `after`, `saved_percent`, `note`, `parts`: the space under overhangs, whole against parts each laid its best way up. Changes nothing |
| `check_motion(cuts, cut_id, scale_unit="mm", printer_id="")` | `tilt`, `pull`, `gap_mm`, `message`, `notes` for the posable ball of one cut, measured on the parts all of `cuts` would make. Changes nothing |
| `make_cuts(cuts, gap_mm=None, labels=None, scale_unit="mm", printer_id="", tab_id="", state_id=None)` | A result like any edit (`state_id`), plus `made`: `parts`, `gap_mm`, `dowels`, `notes`, and per cut what was made. One undo step for all the cuts; refused by cut name, nothing changed, where `preview_cuts` reports a stop. `gap_mm` from 1 to 200. `tab_id` and `state_id`: the model and step the cuts were drawn on; another one open by then is refused |
| `save_cut_recipe(path, cuts=None, scale_unit="mm")` | Writes the cuts and their joints to a JSON file, without the model: `path`, `filename`, `cuts` (how many). `cuts` left out: the ones `make_cuts` has just made. A cut with `"use": False` is kept as unticked. In the window's bridge: `save_cuts` |
| `open_cut_recipe(path, scale_unit="mm")` | Those cuts placed on the model open now, ready for `preview_cuts`: `cuts` (each also with `use`), `fit` (`"same"`, `"scaled"` or `"other"`), `scale`, `saved_on`, `notes`. Changes nothing. In the window's bridge: `open_cuts` |
| `fit_strip(kind, printer_id="", centre=None)` | Builds the fit test strip for one joint on one printer and saves it as an STL in a temporary folder: `steps`, `current_mm`, `file`, `size_mm`, `notes`, `warnings`, `message`. Never reads or changes the open model |
| `fit_strip_current(printer_id="")` | `clearances`: the clearance in use for each of the seven kinds of joint, and whether a strip settled it |
| `fit_strip_answer(kind, printer_id, steps, answer)` | Keeps the number (1 to 5) that fitted best, for that printer and joint, in the settings; `"all loose"` and `"all tight"` keep nothing; `"usual"` (with `steps` `[]`) forgets the one kept. `clearance_mm`, `remembered`, `next_steps`, `message` |
| `material_preview(skins=None, inside=None, add_outside=False, scale_unit="mm", shape=True)` | What the model would be in these skins, the model unchanged. `skins`: from the outside in, 1 to 6 of `{mm, filament, material, colour, infill, nozzle_mm}`; `inside` the same without `mm`; `add_outside`: the first skin is added on the outside. `materials`: `parts` (each with its `name`, what was asked, `cm3`, `share`, `thinnest_mm`, `made`), `pieces`, `closed`, `buried`, `overlap_cm3` (what pieces running into each other share), `painted`, `note`, `can_save`, `doubts`. With `shape`, the parts cut open to draw (`vertices`, `faces` as base64 float32 and uint32, `colour`) |
| `export_materials(skins=None, inside=None, add_outside=False, scale_unit="mm", align_origin=True)` | Checks first, then asks where to save and writes one 3MF object of parts, a filament each: `output_path`, `filename`, `parts`, `materials`, and `advice` for the slicer; `canceled` when the Save dialog is closed |

`split_figure` also takes `"posable"` as a joint.

### What an export returns

`result["result"]` describes the file that was written, and answers the question a slicer cannot ask:

| Key | |
|---|---|
| `is_solid` | `True` only when the mesh is watertight **and** encloses a volume |
| `is_watertight`, `volume_cm3`, `avg_wall_mm` | The measurements behind that verdict |
| `warnings` | Plain-English problems: not a closed solid, no volume, walls too thin to fill |
| `format`, `filename`, `file_size_mb`, `face_count`, `vertex_count` | The file itself |
| `dimensions_mm`, `bounds_min`, `bounds_max` | After unit scaling and build-plate alignment |

An open surface is sliced as a single-wall shell with no infill, so treat a non-empty `warnings`
list as a failed print waiting to happen. Inside-out meshes are corrected during export.

## Properties

- `svc.mesh` — the current `trimesh.Trimesh`
- `svc.current` — the current state (`id`, `mesh`, `analysis`, `operation`, `shells`)
- `svc.shells` — list of `trimesh.Trimesh` when the model has several pieces
- `svc.original` — a pristine copy of the loaded file
- `svc.history` — journal of accepted operations

## Errors

```python
from engine.service import ServiceError        # no model loaded, impossible request
from engine.validation import ValidationError  # bad path, bad number, bad matrix
```

Both are exceptions here. The desktop and MCP adapters convert them to
`{"success": false, "error": "..."}`.

## The safety guard

Mutating calls run through `_commit`, which refuses a result that would increase the number of
**critical** issues or discard more than 95 % of the geometry:

```python
res = svc.repair()
if not res["success"] and res.get("rejected"):
    print(res["reason"])            # 'critical problems would increase from 0 to 2'
    res = svc.repair(force=True)    # apply anyway, deliberately
```

`simplify` and `retopo` are exempt from the geometry-loss rule — dropping faces is the point — but
they still verify the result and log a warning if new problems appear.

`fix_slivers` reports `skipped`: slivers it refused to remove because the collapse or flip would
have torn the surface. A few stubborn slivers are harmless; a hole is not.

## Crash recovery

```python
for s in MeshService.recoverable_sessions():
    print(s["session"], s["source_file"], s["last"])
svc.recover(session_id)             # restores the last good state
MeshService.discard_session(session_id)
```

That lists sessions left by 2.2.0 (`journal.json` plus snapshots). From 2.3.0 the window keeps
every open model as a tab, saved whole (undo, colours, paint, UVs, textures), and brings them all
back through the workspace (docs/design/MODEL_TABS.md §5f):

```python
from engine.workspace import Workspace
ws = Workspace()
out = ws.restore_previous()   # {"restored", "reason": "quit" | "update" | "crash", "names", "skipped", "active"}
ws.open("part.stl")           # a new tab, made active
ws.close(keep_recovery=True, reason="quit")   # keep every tab for the next start
```

## Lower-level modules

If you want a single algorithm without the state machine:

```python
from engine.mesh_analysis import analyze_mesh, compare_analyses
from engine.mesh_repair   import repair_mesh
from engine.mesh_cleanup  import fix_slivers
from engine.mesh_retopo   import retopologize, deviation
from engine.mesh_reducer  import reduce_mesh
from engine.mesh_exporter import export_to_format, solidity_report
from engine.model_loader  import load_model
```

Each is pure: mesh in, mesh + report out. No global state, no UI.


## Textures and the viewport

```python
svc.load("dragon.fbx")          # UVs and any PBR maps come with the model
svc.corner_uv                   # (F, 3, 2) per-face-corner UVs, or None
svc.unwrap_uvs()                # build a layout; refuses silently replacing an existing one
svc.unwrap_uvs(force=True)      # ... unless you say so
svc.get_texture_state()         # what exists: channels, version, has_uv — no pixels
svc.get_texture_maps()          # the base64 maps, only worth calling when the version moved
svc.get_uv_layout()             # UV-space edges for a 2D view
svc.export_texture_pack(folder) # every channel plus a UV guide, gutters padded
svc.bake_and_export_glb(path)   # one self-contained file
```

Texture coordinates live in a per-face-corner array beside the mesh, never inside it, so the
geometry stays welded and the diagnostics measure the real thing. `_commit()` carries the channel
onto whatever an operation returns — by reindexing when the faces were only permuted, and by
re-projecting onto the old surface when the geometry genuinely changed.

```python
svc.preview_max_faces = 900_000     # when the viewport starts drawing a simplified copy
svc.set_preview_detail(0.5)         # draw half the model
svc.set_preview_detail(1.0)         # draw all of it
svc.set_preview_detail(None)        # let Meshwright choose
```

Viewport detail changes what is drawn and nothing else: the mesh, every measurement and every
export always use all of it.

```python
svc.clear()                     # empty the workspace: mesh, history, snapshot and textures
```
