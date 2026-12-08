# Model tabs: design

**Status:** researched 2026-12-06; decisions in §7. **All phases (P0–P8) are built** and shipped in 2.3.0; see §5a–§5h for each as built. The limits 2.3.0 left (power cut, maps after a restart, two windows at once, parked tabs not compressed) are closed in 2.3.1–2.3.2 (§5f, §5h). **Nothing on this roadmap is left open.**

**The request:** several models open at once as tabs. Inactive models must not all sit in memory, and switching must stay fast.

The measurement scripts lived in a scratch folder and are not part of the repo. Every number below was measured, not estimated. The machine is described in section 2.

---

## 0. Summary

1. **Tabs are not the main memory problem. Today one model is.**
   - Meshwright keeps every undo state as a full `trimesh.Trimesh` with all of trimesh's derived caches. It also keeps a second copy of the geometry in `_State.shells`, and those copies have caches of their own.
   - A 1.3 M-face model uses **838–931 MB per geometry state**.
   - Load it and make three edits, and the process sits at **4–5.3 GB**. At 5.2 M faces it is **15.7–20.6 GB**.
   - On an 8 GB machine, one dense model with a little history already swaps.
   - A simulated cache "diet" brings the same 1.3 M textured session from **3.4 GB to 330 MB** of held arrays. That is Phase 0, and it is worth shipping even without tabs.
2. **Parking an inactive tab to disk is cheap. Re-opening it from the source file is not.**
   - A full tab bundle as plain uncompressed `.npy` files writes in **0.02–0.08 s** and reads in **0.01–0.08 s** at 1.3 M faces (0.2 s / 0.09 s at 5.2 M) on NVMe.
   - Re-opening from the file costs **7.5–14 s** at 1.3 M and **52–57 s** at 5.2 M, because analysis, shell splitting and the decimated viewport copy are all redone.
   - So the bundle must hold the **analysis, the per-piece summary and the viewport display copy**, not only the geometry.
3. **The viewport bridge is the largest part of a switch.**
   - pywebview's return path runs `json.dumps`, escapes the result twice (`js_bridge_call`, then `Window.evaluate_js` → `escape_string`), and finally `eval`s a string inside a string.
   - For a 1.3 M painted, textured model that costs **~0.75 s in the page plus ~0.27 s in Python**.
   - The same arrays as raw binary over loopback HTTP cost **~0.2 s**.
4. **Recommended: (b) + (c) + the memory diet.**
   - One `MeshService` per tab, under a new `Workspace`.
   - A memory-budgeted LRU keeps a few tabs "hot" and parks the rest to a raw-`.npy` bundle. The same bundle format becomes the crash-recovery format.
   - The viewer keeps GPU geometry for the 1–3 most recent tabs, so switching back is instant even while the engine side is still restoring.
5. **Option (d), a worker process per tab, is rejected for now.**
   - Each process costs +1.2 s to start and +127 MB at baseline, and every API call (100+) would have to be proxied.
   - Its only unique benefit is that all memory goes back to Windows. In-process clearing left about 15% resident.

---

## 1. Current state: what one model is today

### 1.1 Engine: `engine/service.py` `MeshService` and its mixins

| Attribute | What it is | Per tab? |
|---|---|---|
| `file_path`, `original` (a `Trimesh` copy for revert), `_original_uv`, `_original_rgb`, `_original_maps` | The file as opened. `revert()` commits `original.copy()` | yes |
| `_states` (up to `UNDO_DEPTH`=30 `_State`), `_redo`, `_next_id`, `history` | The undo stack and the operation journal | yes |
| `_State`: `id, mesh, analysis, operation, shells, uv (F,3,2 f32), rgb (F,3 u8), paint {slots, swatch, auto, hand: F×u8 each, palette, swatches, notes…}, maps` | One accepted state. `shells` is a list of **submesh copies** (`mesh.submesh(...)` in `_prepare`). Paint-only states (`ColourServiceMixin._push_paint`) share `mesh`, `analysis`, `shells` and `uv` with the previous state | yes |
| `materials` (`engine/texture/material_manager.py` `MaterialManager`) | Up to 6 full-resolution PIL images. Its `version` counter is **per instance and starts at 0** | yes |
| `preview_detail`, `preview_max_faces` (`DEFAULT_PREVIEW_FACES`=900 000), `_preview_cache` | Viewport detail and the display copy (`engine/preview.py` `build_mesh_preview`, cached on mesh/uv identity) | yes |
| `_own_cache`, `_hsv_cache`, `_centre_cache` (a cKDTree of face centres), `_snapshot_cache` | Caches for the colour panel, the brush and MCP pictures | yes |
| `store` (`engine/session_store.py` `SessionStore`) | Crash recovery: one session folder per run, `journal.json`, and a `state_NNNN.npz` per geometry commit (`np.savez_compressed`, vertices f64, faces i64) on a one-thread pool. **Geometry only**: recovery drops UV, colours, paint and textures. Paint-only states are never written. `KEEP_STATES`=30 | yes (one per tab) |
| `_pack`, `_pack_summary` (`pack_service.py`) | A model pack in progress, driven by the viewer | yes, and it pins the tab |
| `_batch` (`batch.py` `BatchRunner`) | Folder batch. Each model runs in a helper process (`_batch_worker.py`) and is independent of the open model | **no: workspace-wide** |
| `lock` (RLock), `log`, `_progress` | | lock per tab; callbacks shared but tagged with the tab |
| Settings (Blender path), printer catalogue | | global |

Findings from reading the code:

- **`MeshService.clear()` leaves caches behind.** It does not clear `_preview_cache`, `_own_cache`, `_hsv_cache`, `_centre_cache`, `_snapshot_cache` or `_original_maps`. At 1.3 M faces, **517 MB stays in `_preview_cache` after `clear()`**, because it still references the last mesh and its trimesh cache.
- **`MaterialManager.get_ui_payload()` re-encodes every time.** It encodes the maps to PNG on every call: **1.0 s for a real 4k texture set**, with nothing remembered between calls for the same version.
- **Texture versions would collide across tabs.** The texture UI (`ui/js/texture_ui.js` `applyTextureState`) compares `texture_version` without knowing which model it belongs to. Per-tab `MaterialManager`s each start at 0, so two tabs would collide.

### 1.2 UI

| Where | Per-model state |
|---|---|
| `ui/js/viewer.js` `ModelViewer` | `mesh` (BufferGeometry + `boundsTree` BVH), `wire`, `edgeLines`, `modelGroup` (may hold an unbaked gizmo rotation), `modelOffset`, `shapeBox`, `shellFaceCounts`, `shellMode`, `paintSlots/paintColours/paintKey/paintMode`, PBR textures **on the shared `this.materials`**, `textureData`, `displaceMm`, `mode`, camera position and target, brush, `highlightGroup` |
| `ui/js/app.js` | `current`, `hasModel`, `shellSelection`, `shellList`, `shellHighlight`, `reduceLineState`, `wantedFaces`, `reduceMode`, the detail slider, the report panel, `#fileName`, `#stateBadge`, `rotateSync`. `showModel(res)` rebuilds every panel from one engine result, which is the hook tabs need |
| `ui/js/colour.js` | `colours`, `picked`, `pickedFrom`, `brushOn`, `painting`, `wallsThin`, `keepWalls`, `takeOver` (`prefs` are global, in localStorage) |
| `ui/js/texture_ui.js` | `uvData`, `textureMaps`, `channelImages`, `mapsVersion`, `uvStateId`, `hasUv`, `activeChannel`, UV zoom and pan |
| `ui/js/printer.js`, `ui/js/ring.js` | The last report or measurement (the chosen printer is a global preference) |
| Global | `batch.js`, `browser.js`, `pack.js` (busy flag), `walker.js`, toasts, panel widths, all localStorage preferences |

How geometry reaches the page today:

1. `MeshService._result()` → `build_mesh_preview()` base64-encodes the Float32 vertices, Uint32 faces, boundary edges, UVs and paint slots.
2. pywebview's `util.js_bridge_call` runs `json.dumps`, then `.replace('\\','\\\\').replace("'", "\\'")`.
3. `Window.evaluate_js` wraps that in `eval("…escape_string(script)…")`, which is a second five-pass escape. It then goes through pythonnet to `ExecuteScriptAsync`.
4. V8 parses the outer script and `eval`s the inner string. Then come `JSON.parse` and `b64ToBuffer` (`atob` plus a per-byte loop in `app.js`).
5. `viewer.loadGeometry` runs `computeVertexNormals`, builds the BVH and uploads to the GPU.

### 1.3 Everything a tab must own

**Engine:** one complete `MeshService` without `_batch`. That means:
- the file, the original, undo, redo and history;
- the `MaterialManager`;
- preview detail and its cache;
- the colour, brush and snapshot caches;
- the `SessionStore`;
- any model pack in progress.

**UI:**
- camera pose, view mode and detail value;
- the `showModel` result without the base64 (analysis, shells, colour summary, texture summary);
- shell selection and highlight, reduce target and mode;
- colour-panel picks, texture-panel channel and UV view;
- printer and ring results;
- an optional GPU slot (group, textures and BVH), a thumbnail and a busy flag.

---

## 2. Measurements

**Machine:** AMD Ryzen 9 9900X (12 cores / 24 threads), 96 GB RAM, Windows 11 Pro, RTX 3090.
- Scratch files were on an NVMe SSD (Samsung 990 PRO); the repo was on a SATA hard disk.
- Python 3.12.10, numpy 2.5.5, trimesh 5.2.2, pywebview 6.2.1, three r187.
- Node 24 (V8) stood in for WebView2's V8.

**Test models:**
- Icospheres with two small extra shells (3 pieces) at 84 480, 1 313 280 and 5 245 440 faces, written as STL, GLB (UV plus a 1024² texture), OBJ (UV) and PLY (vertex colours).
- A real AI-generated GLB: 694 078 faces, 4096² albedo, roughness, metallic and AO maps plus a 2048² normal map, about 108 MB of images in memory.

**Method:** timings are best-of-N. File loads used a warm OS file cache; cold reads were measured separately with `FILE_FLAG_NO_BUFFERING`.
- Icosphere face arrays are very regular, so they compress better (2.5×) than the real model (1.9×).
- `lz4` and `zstandard` are not installed. zlib level 1 (stdlib) stands in for them; zstd or lz4 would compress about 3–10× faster.

### 2.1 Opening from the original file

`load_model` is the parser alone (`with_stats=False`). `MeshService.load` is the whole open: parse, texture binding, shell split, `analyze_mesh` and the viewport preview. Times are in seconds.

| Model | Faces | `load_model` | `MeshService.load` total | of which preview (cold) |
|---|---:|---:|---:|---:|
| sphere STL | 84 480 | 0.10 | 0.31 | 0.01 |
| sphere GLB (UV) | 84 480 | 0.06 | 0.32 | 0.04 |
| sphere STL | 1 313 280 | 1.79 | **7.47** | 0.87 |
| sphere GLB (UV) | 1 313 280 | 0.76 | **9.48** | 3.74 |
| sphere OBJ (UV) | 1 313 280 | 4.90 | **14.21** | 1.65 |
| sphere PLY (vertex colours) | 1 313 280 | 1.41 | **11.35** | 4.96 |
| real GLB, 4k maps | 694 078 | 1.53 | **5.68** | 0.52 |
| sphere STL | 5 245 440 | 13.9 | **52.4** | 7.2 |
| sphere GLB (UV) | 5 245 440 | 8.1 | **56.6** | 15.7 |

Two other figures:
- A Python helper process (`import engine.service`) takes **1.2 s** to start and holds **127 MB** at baseline.
- Undo today at 1.3 M faces takes **1.4–3.0 s**, mostly rebuilding the preview.

### 2.2 RAM per model as Meshwright holds it

"Session" means: load, then `rotate`, `set_size` and `move_pieces`, then three paint states. "One geometry state" is the numpy and PIL bytes held by one state, each shared buffer counted once. RSS figures are above the 128 MB baseline after imports. Peak is for the whole process.

| Model | One geometry state | of which trimesh cache | RSS after load | RSS for the session | Peak working set |
|---|---:|---:|---:|---:|---:|
| sphere 84k STL | 54 MB | 29 MB | 116 MB | 239 MB | 389 MB |
| sphere 1.3M STL | **838 MB** | 447 MB | 2 071 MB | **3 962 MB** | 4 670 MB |
| sphere 1.3M GLB | **931 MB** | 507 MB | 1 893 MB | **5 278 MB** | 6 246 MB |
| sphere 1.3M PLY | 842 MB | 447 MB | 1 904 MB | 5 415 MB | 6 127 MB |
| real 694k GLB (incl. 108 MB maps) | 503 MB | 236 MB | 924 MB | 2 694 MB | 2 999 MB |
| sphere 5.2M STL | **3 347 MB** | 1 783 MB | 8 244 MB | **15 699 MB** | 17 014 MB |
| sphere 5.2M GLB | **3 710 MB** | 2 024 MB | 7 378 MB | **20 605 MB** | 21 782 MB |

What a 1.3 M current state is made of:

| Part | Size |
|---|---:|
| vertices + faces | 45 MB |
| trimesh cache, total | 447 MB |
| …`triangles` | 90 MB |
| …`edges`, `edges_sorted` | 60 MB each |
| …`face_normals`, `edges_face`, `triangles_cross`, `face_angles`, `edges_unique_inverse`, `edges_unique`, `triangles_center` | 30 MB each |
| …`edges_unique_idx` | 15 MB |
| …`area_faces` | 10 MB |
| shells: geometry copy | 45 MB |
| shells: their own caches (`is_watertight` and `volume`, computed in `_result`) | 301 MB |
| paint-only state | 5 MB (20 MB at 5.2 M) |

**Diet simulation.** Old states keep only vertices and faces. The current state keeps only `face_normals`, `area_faces` and the scalar properties. Shells become face-count ranges.
- The 1.3 M GLB session (two geometry edits, three paint states) drops to **330 MB of held arrays (was 3 425 MB)** and **685 MB RSS (was 5 278 MB)**.
- Undo afterwards (paint → paint) took 0.39 s.
- Trimming only the old states' caches gave 2 253 → 1 089 MB, and a geometry undo afterwards took 2.6 s (today: 1.4–3.0 s).

**Memory is not fully returned to Windows.**
- On a 1.3 M model, `clear()` followed by gc left 859 MB above baseline; 517 MB of that was `_preview_cache`.
- After clearing the caches as well, **334 MB stayed resident**. That is allocator retention from the roughly 2.2 GB the load used.

### 2.3 Park and restore formats (one tab's current state)

The bundle holds:
- vertices f64, faces u32, uv f32 (F,3,2), rgb u8 and the paint layers (F,4) u8;
- the viewport display copy: `pv_vertices` f32, `pv_faces` u32, `pv_uv` and `pv_face_map`;
- a small JSON (analysis, history, shell counts, palette), under 0.1 MB, which reads and writes in about 1 ms.

Cells below are write seconds / read seconds (warm) / size in MB.

| Format | 1.3M GLB (87 MB raw) | real 694k GLB (52 MB raw) | 5.2M GLB (282 MB raw) |
|---|---|---|---|
| **Today's snapshot**: `savez_compressed`, geometry only, f64/i64 | 1.31 / 0.083 / 12.5 *(geometry only)* | 0.82 / 0.046 / 7.7 | 5.36 / 0.30 / 50 |
| npz, uncompressed, full bundle | 0.075 / 0.076 / 87 | 0.035 / 0.028 / 52 | 0.185 / 0.14 / 282 |
| npz, zlib-6 | 3.28 / 0.20 / 34 | 2.15 / 0.14 / 27 | 10.4 / 0.70 / 101 |
| **raw `.npy` per array, `np.load`** | **0.047 / 0.037** / 87 | **0.019 / 0.018** / 52 | **0.19 / 0.09** / 282 |
| raw `.npy`, `mmap_mode='r'`, open only | – / 0.001 | – / 0.001 | – / 0.001 |
| raw `.npy`, mmap + copy to RAM | – / 0.053 | – / 0.030 | – / 0.17 |
| pickle protocol 5, dict of arrays | 0.036 / 0.028 / 87 | 0.020 / 0.016 / 52 | 0.16 / 0.08 / 282 |
| pickle of the live `Trimesh` with its caches | 0.39 / 0.13 / **552** | 0.12 / 0.06 / 260 | 1.59 / 0.63 / **2 204** |
| zlib-1 per array (stand-in for lz4/zstd) | 0.89 / 0.21 / 35 | 0.87 / 0.15 / 28 | 2.86 / 0.63 / 103 |

For the 1.3 M STL (no UV, 54 MB raw), `.npy` writes in 0.019 s and reads in 0.014 s. Today's snapshot takes 1.41 s to write and 0.087 s to read.

Cold, unbuffered reads:
- NVMe: **5.3–5.7 GB/s**. The 87 MB bundle reads in 16 ms; the 282 MB bundle in 50 ms.
- SATA hard disk: **133 MB/s**. A 67 MB GLB took 0.48 s, so a 1 M bundle on a hard disk would take about **0.4–0.65 s**.

From arrays in RAM to a ready `_State` and engine result, in seconds:

| Step | 1.3M STL | 1.3M GLB | 1.3M PLY | 694k real | 5.2M GLB |
|---|---:|---:|---:|---:|---:|
| `Trimesh(process=False)` | 0.004 | 0.009 | 0.011 | 0.002 | 0.020 |
| rebuild shells from ranges (`submesh`) | 0.49 | 0.77 | 1.10 | 0.29 | 2.79 |
| shell properties `_result` asks for | 0.89 | 1.00 | 1.70 | 0.28 | 4.43 |
| **preview rebuilt from scratch** (painted) | 3.99 | 9.38 | 6.45 | 0.76 | **21.5** |
| **preview from the parked display copy** | 0.24 | 0.36 | 0.35 | 0.36 | 0.38 |

The remaining ~0.25–0.38 s is the paint vertex split and the base64 encoding. Storing the post-split arrays too would leave only the encoding.

### 2.4 Getting geometry into the viewer

Python steps are in seconds; page steps in milliseconds (V8 under Node).

| | 1.3M STL | 1.3M GLB, painted | 694k real GLB | 84k GLB |
|---|---:|---:|---:|---:|
| faces sent (capped by `DEFAULT_PREVIEW_FACES`) | 899 996 | 899 996 | 694 078 | 84 480 |
| JSON payload / raw binary equivalent | 20.6 / 15.4 MB | **52.9 / 39.7 MB** | 24.1 / 18.0 MB | 2.4 / 1.8 MB |
| `_result()` with the preview cached (s) | 0.042 | 0.38–0.48 | 0.049 | 0.005 |
| `json.dumps` + both pywebview escapes (s) | 0.10 | **0.27** | 0.10 | ~0.005 |
| V8: evaluate the nested-eval script (ms) | 111 | **549** | 169 | 4* |
| `JSON.parse` / base64 decode (ms) | 8 / 20 | 18 / 52 | 11 / 27 | 2 / 4 |
| three.js BufferGeometry + normals (ms) | 64 | 134 | 72 | 15 |
| **Page total today (ms)** | **203** | **753** | **279** | 25 |
| **Binary alternative**: loopback `fetch` → ArrayBuffer + build (ms) | 30 + 66 = **96** | 73 + 125 = **198** | 38 + 73 = **111** | 27 |

\* single escape only.

**Not measured:** pythonnet's conversion to a UTF-16 .NET string, WebView2's IPC and the GPU upload. These come on top of today's path, so the true figure is probably higher.

**Payload size:**
- The payload does not grow with model size at default detail: 5.2 M models are also capped at 900 k display faces.
- At detail 1.0, a 5 M model is about 147 MB of base64 (see docs/ARCHITECTURE.md).
- Texture maps for the UI: `get_ui_payload` takes 1.0 s for the 4k set (about 6.6 MB of base64 PNG at 1024 px).

---

## 3. Options compared

Switch latency is at 1.3 M faces.

| | RAM per inactive tab (1.3 M) | Switch to it | Notes |
|---|---|---|---|
| **(a) every tab hot, today's structures** | 0.9–3.4 GB+ | 0.3–1.3 s (cached preview + bridge) | 8 GB machine: one model; 16 GB: two. Not viable |
| **(a′) every tab hot, after the diet** | 0.25–0.7 GB | same as (a) | Works on 32 GB+ for a handful of tabs; still unbounded |
| **(b) LRU of hot tabs + park to `.npy`** | parked: ~0 (metadata + thumbnail); hot: as (a′) | hot: 0.3–1.3 s. Parked: +0.02–0.08 s read (NVMe), +0.01 s construct, +0.25–0.36 s preview from park → **0.35–1.4 s today, 0.2–0.6 s with binary transport** | +0.4–0.65 s read on a hard disk |
| **(c) GPU geometry kept for recent tabs** | JS heap + VRAM ≈ 40–80 MB per 900 k-face slot, plus textures | **< 20 ms** (scene swap), even while the engine side is still restoring | Bounded by a slot budget; risk of WebGL context loss on weak integrated GPUs |
| **(d) worker process per tab** | 127 MB baseline + model; memory fully returned on close | first open +1.2 s; switching needs geometry IPC ≈ the binary path | Proxy 100+ `AppApi` methods, progress, log and dialogs; a heavy refactor |
| **(e1) memory diet**: trim caches on inactive states, shells as ranges, fix `clear()` | divides (a)–(d) by 5–10× | unchanged; old-state undo about as fast as today | Ships alone and helps single-model users today |
| **(e2) undo spill**: old undo states parked to disk | old undo states ~0 | undo into a spilled state +0.05–0.4 s | Same format and code as (b) |
| **(e3) crash snapshot = park bundle** | – | parking ≈ flush + small JSON (the arrays are already on disk) | Crash recovery gains UV, colours, paint and history |
| **(e4) binary preview transport** | – | removes 0.1–0.8 s from every switch, load and undo | Independent of tabs |

**Verdict: e1 + (b) + e2 + e3 + (c), with e4 when convenient. (d) waits.** Batch, QuadriFlow and xatlas already run their heavy work in helper processes, so (d) would gain little.

---

## 4. Recommended design

### 4.1 Data model

New `engine/workspace.py`:

```python
class Tab:                # one model
    id: str               # "t3", stable for the session
    svc: MeshService      # autosave=True in the app, False in MCP; progress/log bound to this tab id
    name: str             # basename(file_path) or "demo"
    status: str           # "hot" | "parking" | "parked" | "restoring"
    last_used: float
    pinned: bool          # pack in progress, operation running
    park_dir: str         # <session>/tab-<id>/
    resident_bytes: int   # from MeshService.resident_bytes(), refreshed after each commit

class Workspace:
    tabs: dict[str, Tab]; order: list[str]; active: str | None
    batch: BatchRunner    # moved off MeshService: workspace-wide
    policy: MemoryPolicy
    heavy: threading.Semaphore(1)   # one heavy operation at a time across tabs
    def open(path, keep=None) -> (tab, result); open_demo(); switch(tab_id) -> result
    def close(tab_id); park(tab_id); restore(tab_id); enforce_budget(reason)
```

**One `MeshService` per tab** is deliberately the least invasive choice. Every mixin (`TextureServiceMixin`, `ColourServiceMixin`, `PackServiceMixin`) keeps working unchanged against `self`. Only `BatchServiceMixin._batch` moves to the workspace.

**`_State` gains lazy fields that can spill to disk** (new `engine/park.py`, with `ParkMixin` and `StateRef`):
- `mesh`, `uv`, `rgb`, `paint` and `maps` become properties over private fields. When a field is `None` but has a `_ref` (bundle path plus array keys), it is loaded with `np.load` on first access.
- `shells` becomes `ShellRanges(counts)`: a sequence that builds each `submesh` lazily and keeps the cache only for the current state.
- A stored `shell_summary` (faces, watertight, size_mm, volume_cm3) lets `_result` skip 0.9–4.4 s of shell properties.

### 4.2 Memory diet (Phase 0, no UI change)

- In `_commit`, `rotate` and `_push_paint`, call `self._trim_history()` after appending a state. It does this:
  - Every state except the current one: `mesh._cache.clear()`, and shells reduced to ranges.
  - The current state: once `_result` has run, keep only the keys in `KEEP_CACHE = {"face_normals", "area_faces", "bounds", "extents", "is_watertight", "is_winding_consistent", "is_volume", "area", "mass_properties", "euler_number"}`.
  - `original._cache.clear()`.
- In `_prepare` and `_result`: compute `shell_summary` once, store it on the `_State`, then clear the shell caches.
- `clear()`: also reset `_preview_cache`, `_own_cache`, `_hsv_cache`, `_centre_cache`, `_snapshot_cache` and `_original_maps`.
- Add `MeshService.resident_bytes()`, one correct accounting covering shells, all paint layers, the original, maps and caches. `engine/resources.py` `model_footprint()` should call it.
- Share faces between states: if `np.array_equal(prev.faces, new.faces)` (rotate, set_size, move, thicken), keep the previous array object. This saves 24 bytes per face per state.

Expected result at 1.3 M: about **170 MB for the current state plus 15–45 MB per extra geometry state**, against about 840 MB per state today.

### 4.3 Park and restore format (also the new crash snapshot)

One folder per tab, under the existing session root:

```
%LOCALAPPDATA%\Meshwright\sessions\<session>\workspace.json     tab order, active, names (written on every tab change)
                                          \tab-t3\tab.json        schema 2; written LAST (the commit marker)
                                          \tab-t3\g7.vertices.npy (f64)  g7.faces.npy (u32 if V < 2^32 else i64)
                                          \tab-t3\u2.npy (F,3,2 f32)  c1.npy (F,3 u8)  p9.npy (F,4 u8: slots,swatch,auto,hand)
                                          \tab-t3\m4.albedo.npy (H,W,C u8) …       raw, not PNG (PNG encoding takes seconds)
                                          \tab-t3\pv.vertices.npy pv.faces.npy pv.uv.npy pv.slots.npy pv.boundary.npy
                                          \tab-t3\thumb.jpg
```

**`tab.json`** holds:
- `file_path`, `history`, `next_id`, `preview_detail`, `redo` and the `original` refs;
- `materials`: `version`, `last_export_dir`, map refs and `loaded_from_source: bool`;
- `states`. Each entry has `id`, `operation`, `analysis`, `shell_counts`, `shell_summary`, the paint metadata (palette, swatches, notes…) and refs `{geometry: "g7", uv: "u2", rgb: "c1", paint: "p9", maps: "m4"}`.

Arrays are deduplicated by object identity, so a paint-only state stores only its `p*.npy`, and a shared UV array is written once.

**Why raw `.npy`:**
- It was the fastest measured.
- It can be memory-mapped, so undo states can load lazily.
- It is safe to load (`allow_pickle=False`) and readable by any tool.
- The alternatives lost: pickle matched it on speed but is unsafe to load and fragile across versions. npz cannot be memory-mapped and does not deduplicate across states. zlib-6 is 40–60× slower to write.

**Atomicity:** write `*.tmp`, then `os.replace`, then write `tab.json` last.

**Restore** takes about **0.06–0.45 s of engine time at 1.3 M**, against 7.5–14 s to re-open the file:
1. `np.load` the current state's arrays.
2. Build `Trimesh(process=False)`, with faces `.astype(np.int64)`.
3. Put the `pv.*` arrays into `_preview_cache` under the right key.
4. Leave the undo states as refs; each is loaded when undo reaches it.

**Maps:** stored as raw `.npy`; a 4096² RGB map is 48 MB and writes in about 10 ms on NVMe. If `loaded_from_source` is true and the version is unchanged, store a reference and re-decode from the source file instead, to save disk.

**Compression:** none for the current state and the last two states. A low-priority background compactor may convert older undo states to zlib-1, which makes them about 2.5× smaller (adding `zstandard` would make it much faster). Only run it when there is free disk space.

**Crash recovery (e3):** the `SessionStore` writer (`_write_state`) writes this bundle format instead of `savez_compressed`.
- Background CPU per commit at 1.3 M drops from 1.3 s to about 0.05 s.
- Disk use rises: a 1.3 M textured state is 87 MB uncompressed, against 12.5 MB of compressed geometry today. Deduplication brings typical edits to 15–45 MB.
- Paint-only states get a debounced write (after about 2 s idle) of their `p*.npy`.
- **Parking becomes: flush the writer, write `tab.json` and `pv.*`, drop the references.**
- `SessionStore.restore_session` keeps reading the old schema-1 folders (`state_NNNN.npz`).

### 4.4 Memory policy and eviction (`MemoryPolicy`)

**Inputs:** total and available RAM (`psutil.virtual_memory()`), each tab's `resident_bytes`, and `last_used`.

**Budget for inactive hot tabs:**

| Total RAM | Hot budget | Max hot tabs incl. active | GPU slots |
|---|---:|---:|---:|
| 8 GB | ~1.35 GB | 2 | 2 |
| 16 GB | ~2.95 GB | 3 | 3 |
| 32 GB | ~6.15 GB | 5 | 3 |
| 96 GB | 12 GB | 5 | 3 |

Formula: `hot_budget = clamp(0.20 × total − 0.25 GB, 0.75 GB, 12 GB)`.

**When `enforce_budget()` runs:**
- after a switch, once the new tab is shown;
- after each commit, because the tab grew;
- on a low-memory signal (available < max(1 GB, 12% of total)), polled by the resource monitor's existing thread;
- on `batch_start`: park every inactive tab, and the active one too if it is over 1 M faces, because the batch cover hides it and the batch helper needs the RAM;
- before a heavy operation starts on another tab.

**What gets parked:**
- The least recently used tab that is neither active nor pinned (busy, or a pack in progress). Parking runs on a background thread under the tab's lock.
- Demotion happens in two steps:
  1. On switch-away, a tab is **trimmed**: `_centre_cache`, `_hsv_cache`, `_snapshot_cache` and the rest of the current state's trimesh cache are dropped, but the preview cache stays so it can be shown again quickly.
  2. It is **parked** only when the budget needs the room.
- Parked tabs cost a few KB plus the thumbnail. There is **no limit on parked tabs** beyond disk space.

**Undo per tab:**
- Hot tab:
  - the current state is full;
  - the last two geometry states stay in RAM, trimmed;
  - older states are refs to the bundle the autosave already wrote;
  - paint-only states stay in RAM up to about 64 MB per tab, then spill.
- Parked tab: everything is on disk, and undo/redo after a restore are lazy.
- `UNDO_DEPTH` and `KEEP_STATES` stay at 30, with a per-tab disk cap (for example 4 GB; open question 6).

### 4.5 UI behaviour

**Tab strip:** a new `<nav id="tabStrip">` at the top of `section.viewport` in `ui/index.html`, replacing `#fileName`.
- Each tab shows the name, a modified dot (state ≠ 1), a spinner while busy and a subtle "parked" mark. The tooltip shows faces and memory.
- Middle-click closes a tab, dragging reorders, and "+" opens Meshwright's browser.

**Shortcuts:** Ctrl+Tab and Ctrl+Shift+Tab, Ctrl+1…9, Ctrl+W to close a tab. Ctrl+O opens into a new tab. What the current "Ctrl+N = close model" should become is open question 3.

**Opening:**
- Open or drop makes a new tab by default.
- A pristine tab (still at state #1) may be replaced.
- Opening a file that is already open focuses its tab.

**New `ui/js/tabs.js`:** holds one `TabView` per tab: `{id, name, camera:{position,target}, mode, detail, shellSelection, shellHighlight, wantedFaces, reduceMode, lastResult (no base64), colourPanel, texturePanel, gpu: slot|null, thumb}`.

On switch:
1. Save the outgoing view and take a thumbnail (`renderer.domElement.toDataURL('image/jpeg', .7)` right after a render).
2. If a GPU slot exists for `(tab, state_id, detail)`: `viewer.attachModel(slot)`, then `showModel(lastResult, {keepView:true, noGeometry:true})`. This is **instant**.
3. Otherwise call `api().tab_switch(id)`, then `showModel(res)`.
4. Restore the camera pose and panel state. While the engine is `restoring`, the buttons that change the model are disabled, and a `tabEvent {ready}` re-enables them.

**`viewer.js`:**
- `detachModel()` returns a slot `{modelGroup, mesh, wire, edgeLines, shapeBox, modelOffset, shellFaceCounts, paint*, textures, textureData}` without disposing anything, and `attachModel(slot)` puts one back.
- A slot LRU, sized by the table above, disposes geometry, BVH and textures on eviction.
- PBR textures move from the shared `this.materials` onto the slot and are re-assigned on attach.

**Stale results guard:** every engine result, progress and log event carries `tab_id`. If it isn't the active tab, `showModel` stores it as that tab's `lastResult`, marks the tab "updated" and draws nothing.

**Locks:** the tab strip is disabled while `pack.js` is busy (the viewer is its camera) and while the batch cover is up.

### 4.6 API changes

**`app.py` `AppApi`:**
- `self.ws = Workspace(log=log, progress=progress)`.
- `svc` becomes a property, `self.ws.active_service()`. With no tabs it returns an empty service, so today's "No model loaded." errors stay as they are.
- New methods:
  - `tabs_list()` → `[{id, name, file_path, faces, state_id, modified, status, busy}]`
  - `tab_open(file_path, keep=None)`, `tab_open_demo()`
  - `tab_switch(tab_id, gpu_key=None)` returns `_result(current)`, without the base64 preview when `gpu_key` matches the tab's `(state_id, detail)`
  - `tab_close(tab_id)`, `tab_reorder(ids)`, `tab_thumbnail(tab_id, data)`
  - `workspace_memory()`: the budget, totals, and each tab's bytes and status (for the resource panel)
- Changed methods:
  - `load_model_file(path, keep, target="new"|"replace")`
  - `close_model()` closes the active tab
  - `batch_*` use `self.ws.batch`
  - `resource_usage` uses `ws.footprint()`
  - `recoverable_sessions` and `recover_session` return and restore all tabs, as parked tabs (instant)
- Push events from Python: `window.meshwright.tabEvent({tab_id, status})`. `progress(**ev)` gains `tab_id`, and its label is prefixed with the tab name when the tab isn't active.
- `on_closing`: `ws.close(keep_recovery=api._closing_for_update)` keeps every tab for the updater's restart.

**Engine:**
- `MeshService.park(dir)`, `unpark()`, `resident_bytes()` and `trim()`, in `engine/park.py`.
- `_result` adds `tab_id` (set by the workspace) and uses `shell_summary`.
- `MaterialManager.version` comes from a module-level `itertools.count()`, so it is unique across tabs.
- `get_ui_payload()` is remembered per version, and saved as `maps_ui.json` when the tab is parked.

**`mcp_server.py`:**
- `service` becomes a `Workspace`: autosave off, park root `tempfile.mkdtemp(prefix="meshwright-mcp-")`, deleted at exit, stale folders older than a day swept at start.
- Existing tools act on the active model, unchanged, and add `model_id` and `model_name` to their results.
- New tools: `list_models`, `open_model(path, keep)` (a new tab, which becomes active), `use_model(model_id)` and `close_model(model_id="")`. `load_model` keeps its meaning: replace the active model.
- Update docs/MCP.md, which currently says "One server, one model at a time". The MCP server is a separate process from the window, so it never sees the window's tabs (open question 8).

**Optional binary transport (e4):**
- A token-protected loopback endpoint (a small `http.server` thread, or a route beside pywebview's own server) serves `GET /preview/<tab>/<state>/<detail>?t=<token>` as one ArrayBuffer plus a JSON layout.
- `_result` returns `preview_url` and the layout instead of base64, and falls back to base64 if the fetch fails.
- Gain: 0.1–0.55 s of page time per geometry update, plus 0.1–0.27 s of Python encoding.

### 4.7 Cross-cutting

**Batch:** runs in helper processes and is unaffected. Starting a batch parks inactive tabs (see 4.4), and batch output never opens tabs.

**Texture engine:** per tab.
- Re-bake and unwrap run under `ws.heavy`.
- Maps are parked raw.
- The UI's texture cache is keyed on `(tab_id, version)`.

**Concurrency:** pywebview runs each API call on its own thread, so per-tab locks alone would allow two repairs at once: two peaks of several GB.
- Heavy entry points take `ws.heavy`: `repair`, `simplify`, `retopo`, `reduce_colours`, `unwrap_uvs`, `fix_ring`, `merge_pieces`, `thicken_walls` and `load`.
- A second heavy request waits, with a "queued" toast. Viewing, switching and light edits stay free.

**8 GB machines:**
- Today, one 1.3 M model with three edits (4–5 GB RSS) is already beyond comfort.
- After Phase 0 the same model is about 0.35–0.7 GB, so two hot tabs plus any number of parked tabs fit in the 1.35 GB budget.
- 5 M-face models: one hot at a time; the others are parked and restore in about 0.2 s (NVMe) to about 2.5 s (hard disk, 282 MB).

---

## 5. Phases (each one ships on its own)

| Phase | Scope | Main files | Effort |
|---|---|---|---|
| **P0 Memory diet** | `_trim_history`, `KEEP_CACHE`, shells as ranges with `shell_summary`, face sharing, the `clear()` cache reset, `resident_bytes()`; correctness tests for undo, redo, revert, UV and paint after trimming | `engine/service.py`, `engine/colour_service.py`, `engine/resources.py`, `tests/test_engine.py`, new `tests/test_memory_diet.py` | 3–4 days |
| **P1 Park format + lazy states (undo spill)** | `engine/park.py` (`ParkMixin`, `StateRef`, lazy `_State` fields, `ShellRanges`), bundle writer and reader, display-copy injection, spilling undo states beyond two; round-trip tests for geometry, uv, rgb, paint layers, maps, history, and undo/redo after restore | `engine/park.py`, `engine/service.py`, `engine/texture/material_manager.py` | 4–5 days |
| **P2 Workspace backend** | `engine/workspace.py`, `MemoryPolicy`, `ws.heavy`, batch moved to the workspace, `AppApi.svc` as a property, `tab_*` methods, `tab_id` on results and progress, `tabEvent`; the UI still shows one tab | `engine/workspace.py`, `engine/batch.py`, `app.py`, `tests/test_app_api.py` | 3–4 days |
| **P3 Tab strip UI** | `ui/js/tabs.js`, per-tab view state, the stale-result guard, shortcuts, open and drop targets, a close confirmation for modified tabs; switching rebuilds geometry (no GPU cache yet) | `ui/index.html`, `ui/css/style.css`, `ui/js/app.js`, `ui/js/colour.js`, `ui/js/texture_ui.js`, `ui/js/viewer.js` | 5–6 days |
| **P4 GPU slots + thumbnails** | `detachModel`/`attachModel`, slot LRU, textures per slot, the `gpu_key` handshake, thumbnails | `ui/js/viewer.js`, `ui/js/tabs.js` | 3–4 days |
| **P5 Crash recovery v2** | Autosave writes park bundles (including paint, debounced), `workspace.json`, every tab restored parked, the v1 reader kept, `leave_for_recovery` adapted | `engine/session_store.py`, `app.py`, `ui/js/app.js` `offerRecovery` | 3–4 days |
| **P6 MCP multi-model** | The workspace in `mcp_server.py`, four tools, a temp park root, docs | `mcp_server.py`, `docs/MCP.md`, `tests/test_mcp_server.py` | 1–2 days |
| **P7 Binary preview transport** (independent, any time after P0) | Loopback endpoint with a token, `preview_url`, base64 fallback | `engine/preview.py`, `app.py`, `ui/js/app.js` | 2–3 days |
| **P8 Optional compactor / zstd** | Compress older undo bundles; evaluate adding `zstandard` | `engine/park.py`, `requirements.txt` | 1–2 days |

**Total: about 25–34 developer-days.** P0 alone removes 80–90% of the RAM a model holds today.

## 5a. Phase 0 as built (2026-12-06)

**What it is:**
- `engine/service.py`:
  - `trim_mesh_cache` with `KEEP_CACHE` and `CACHE_COMPANIONS`. Trimesh writes some cache keys as side effects of others, so a kept key keeps its companions.
  - `share_arrays`: steps share vertex or face arrays that are byte-identical.
  - `Shells`: pieces held as runs of faces, built on demand with the same `submesh` call, plus a `summary`.
  - `MeshService._trim_history`, which runs at the end of `_result`, in `rotate`, `_push_paint`, `reanalyze` and `set_preview_detail`.
  - `_drop_caches`.
  - `resident_bytes()`.
- `engine/resources.py`: `held_bytes`, the single accounting the resource monitor now uses.
- Tests are in `tests/test_memory_diet.py`. A lean history must equal a history held the old way: geometry, UV, colours, every paint layer, analysis and exported files, through undo, redo and revert.

**Measured** on the §2 machine with a 1.3 M-face sphere: load, rotate, set_size, move_pieces and three paint steps, then undo all and redo all.

| | before | after |
|---|---:|---:|
| GLB with UV: RSS after the session | 4 169 MB | 987 MB |
| GLB: held arrays after the session | 3 592 MB | 419 MB |
| GLB: peak working set | 6 892 MB | 4 053 MB |
| GLB: RSS after Revert | 5 492 MB | 1 034 MB |
| STL: RSS after the session | 3 785 MB | 701 MB |
| STL: held arrays | 3 241 MB | 164 MB |
| GLB: geometry undo/redo, best of runs | 3.6 s | 4.0 s |
| STL: geometry undo/redo, best of runs | 0.84 s | 0.96 s |

**The undo cost:**
- Almost all of a textured undo, before and after, is `build_mesh_preview`: the UV transfer and the decimation of the display copy.
- The +0.4 s comes from recomputing `face_adjacency` for UV charts on the restored state. Keeping it would cost about 60 MB per step at 1.3 M.
- P1's parked display copy (`pv.*`) removes the preview rebuild from undo entirely: about 4 s down to about 0.3 s.

## 5b. Phase 1 as built (2026-12-06)

**What it is:**
- `engine/park.py`:
  - `ParkStore`: one raw `.npy` per array (`allow_pickle=False`), written as `*.tmp` then `os.replace`.
    Arrays are recognised by their memory (data pointer, shape, strides, dtype), so an array several
    steps share is written once, and a paint-only step writes only its `p*` layers. Images are stored
    raw (H, W, C u8). Meshes are stored as vertices, faces, metadata and loader attribute arrays.
  - `pack`/`unpack`: an exact codec. Tuples, OrderedDicts, numpy scalars and bytes come back as the
    same types. Anything it cannot hold exactly is refused (`Unspillable`) and stays in memory.
  - `read_bundle`: `tab.json` (schema 2) is written last and is the commit marker. A missing,
    truncated or other-schema marker, or a missing array file, is refused with a sentence.
  - `ParkMixin`:
    - The spill policy.
    - Display copies kept per geometry (`pv{gid}.*`). Undo and redo inject the stored copy instead
      of rebuilding it; a turn derives its copy from the previous one, as the viewer does.
    - `park()` / `unpark()`.
    - The 4 GB cap per model, with a plain log line.
    - A warning once when the drive has under 10 GB free.
    - Temp folders for autosave-off, with a sweep of stale folders older than a day.
- `engine/service.py`:
  - `_State` fields (mesh, uv, rgb, paint, maps) are lazy properties; `peek` never reads from disk.
  - `original` and `_original_*` are a `_State` (id 0), so Revert's copy spills too.
  - `_share_per_face` and `_share_origin` remove a byte-identical UV copy per multi-piece step.
- `MaterialManager.version` comes from a counter shared by every instance. `get_ui_payload()` is
  remembered per version.
- Tests: `tests/test_park.py`.

**Policy:**
- The current step stays full, plus the last two geometry steps on either side.
- Paint-only steps stay in memory up to 64 MB.
- The rest goes to `park/` in the session folder, or to a `meshwright-park-*` temp folder when
  autosave is off.
- Models under 100 k faces never touch the disk.

**Measured** on the §5a session, 1.3 M-face sphere, one run each after the last change:

| | P0 | P1 |
|---|---:|---:|
| GLB: held arrays after the session | 419 MB | 309 MB |
| GLB: held after undo all / redo all | 370 / 377 MB | 150 / 162 MB |
| GLB: RSS after the session | 989 MB | 870 MB |
| GLB: RSS after Revert | 1 034 MB | 812 MB |
| GLB: geometry undo/redo | 2.7–4.4 s | 0.05–0.11 s |
| GLB: paint undo/redo | 0.18–0.21 s | 0.19–0.23 s |
| STL: held after the session | 164 MB | 148 MB |
| STL: held after undo all / redo all | 122 / 122 MB | 106 / 106 MB |
| STL: geometry undo/redo | 1.2–1.45 s | 0.04–0.07 s |
| STL: peak working set | 3 148 MB | 2 323 MB |
| GLB: park / unpark | — | 0.045 s, 209 MB in 25 files / 0.05 s restore + 0.20 s result |
| STL: park / unpark | — | 0.024 s, 135 MB in 16 files / 0.03 s restore + 0.04 s result |
| `resident_bytes()` while parked | — | 0 |

**Disk per state** at 1.3 M faces:
- A geometry step: 15.8 MB of vertices. Faces are written once and shared.
- The UV channel: 31.5 MB, once.
- A paint-only step: about 5.3 MB of layers.
- A display copy: 18–25 MB per geometry.

## 5c. Phase 2 as built (2026-12-07)

**What it is.** The window still shows one model; everything below is the engine side.
- `engine/workspace.py`:
  - `Tab`: one `MeshService`, its name, the objects chosen from the file, `last_used`,
    `resident_bytes`, a thumbnail slot, and a status that is worked out rather than stored:
    `parking`/`restoring` while that is happening, otherwise `parked` or `hot` from the
    service itself, so a parked model brought back by any call (`_require`) never shows stale.
    `pinned` = an operation running or queued for it, or a model pack in progress.
  - `Workspace`: `open(path, keep, target)`, `open_demo`, `recover`, `switch(tab_id, gpu_key)`,
    `close_tab`, `reorder`, `list`, `set_thumbnail`, `memory`, `footprint`, `close(keep_recovery)`,
    and the batch runner (one per window). `active_service()` with no tab open is an empty
    service, so "No model loaded." is unchanged.
  - `target="replace"` (what the window uses until P3) loads into the model on screen.
    `target="new"` follows §7: a file already open (same path, same objects chosen) is
    switched to; a tab still exactly as opened (one step, operation `load`, nothing to redo,
    no pack) is reused; otherwise a new tab, listed only once it has loaded, so a file that
    fails to open leaves nothing behind.
  - `AppApi(service)` hands its service to the workspace as the empty one; the first open
    makes it tab `t1`, and closing the last tab clears it and keeps it as the empty one
    again, which is exactly what `clear()` did. A model loaded straight into that service
    behind the workspace's back (a script, a test) is adopted as a tab the next time the
    workspace is asked anything.
  - Each tab after the first gets its own session folder, `<time>-<pid>-<tab>`: the default
    name is to the second, and two tabs opened in one second would have shared a folder.
  - Each service's log and progress callbacks are wrapped to carry `tab_id`; progress from a
    tab not on screen has its label prefixed with the tab's name.
  - `MemoryPolicy`: §4.4's formula and table, low memory as available < max(1 GB, 12 % of
    total), every input injectable. LRU of inactive, unpinned tabs; parks while the hot
    count is over the table or the inactive tabs hold more than the budget; on low memory,
    every inactive tab that may be parked.
  - Switch-away **trims** (`MeshService.trim`, new in engine/park.py: brush tree, hue
    table, picture copy, built pieces and the whole trimesh cache go; display copy stays).
    **Parking** only when the policy asks. Both run on one background thread
    (`meshwright-tabs`) that takes the tab's lock without waiting: a tab whose lock is
    held is busy, so it is skipped and looked at again after its commit.
  - `enforce_budget` runs after an open, after a switch, after every API call that returns a
    state (`AppApi._guarded` calls `touched`), before every heavy operation (with its own tab
    excluded), on `batch_start` (every inactive tab, and the one on screen too past 1 M faces),
    and on low memory, signalled by the resource monitor's existing reading thread through a
    new `on_reading` hook (one comparison per reading, at most one enforcement per 10 s).
  - `HeavyGate` (`ws.heavy`): one heavy operation at a time across tabs, served first come
    first served, re-entrant for its holder's thread. A request that has to wait sends a
    progress event `state: "queued"` with its `tab_id` and `waiting_for`, and a log line.
    The current page ignores unknown progress states; P3 shows it.
- `app.py`: `AppApi.svc` is a property (`ws.active_service()`); the heavy entry points carry
  `@_heavy(op)`; results that carry `state_id` are stamped with the `tab_id` that was active
  when the call began; new `tabs_list`, `tab_open`, `tab_open_demo`, `tab_switch`,
  `tab_close`, `tab_reorder`, `tab_thumbnail`, `workspace_memory`; `tabEvent` pushed through
  a guard that does nothing until the page defines it.
- `MeshService._result(preview=False)` and `unpark(preview=False)` leave the geometry out
  when the window says (`gpu_key = [state_id, detail]`) that it still holds that state.
- Tests: `tests/test_workspace.py` (24).

**Why the gate is taken at the AppApi boundary.** The decorator runs at the outermost frame of
the page's call, when that thread holds no other lock, and the workspace takes it before it calls
into a service (`open`, `recover`). So the order is always gate, then a tab's lock; nothing takes
the gate while holding a tab's lock, so no thread can hold a tab and wait for the gate while the
gate's holder waits for that tab. Re-entrancy covers an API method calling another. A decorator
on `MeshService` methods would also catch Fix ring's inner repair, but it would be taken inside
engine code where the ordering holds only by convention, and it would change the MCP server and
scripts, which run one model and need no gate.

**Measured** (one run each), three tabs: the 1.3 M GLB, the 1.3 M STL and a copy of the GLB,
each opened and resized once. Engine time only; the bridge to the page comes on top.

| | default policy (96 GB: 12 GB, 5 tabs) | simulated 8 GB (1.35 GB, 2 tabs) |
|---|---:|---:|
| RSS, 1 tab (baseline 135 MB) | 763 MB | 763 MB |
| RSS, 2 tabs | 799 MB | 798 MB |
| RSS, 3 tabs | 1 008 MB | 866 MB (first tab parked on the third open) |
| RSS after the switches below | 877–903 MB | 690–761 MB |
| held by an inactive tab, trimmed (GLB / STL) | 134 / 90 MB (223 / 116 untrimmed) | the same, or 0 parked |
| switch hot → hot, full result | 0.042–0.048 s | 0.043 s |
| switch hot → hot, window still has it (`gpu_key`) | 0.001 s | 0.000 s |
| switch → parked, full result | 0.088 s (0.041 restore) | 0.082–0.108 s (0.034–0.060 restore) |
| switch → parked, `gpu_key` | 0.024 s | 0.022–0.038 s |
| undo / redo straight after coming back | 0.079 / 0.063 s | 0.079 / 0.058 s |

RSS hardly grows with the second tab because the memory the first load peaked at is reused by the
second (§2.2's allocator retention); the held figures are the ones that add up. Opening each model
still costs 6.7–9.4 s and the first resize 5–8.5 s, as before: P2 does not change single-model work.

**Not done here (later phases):** tabs that survive a restart and recovery of every tab (P5: an
update restart keeps every tab's snapshots, but today's recovery offer restores the first and
discards the rest); the tab strip, the queued toast and the stale-result guard (P3); GPU slots
(P4); MCP stays one model (P6). Requests from the page still act on the tab on screen; P3 adds a
tab id to the calls that need one.

## 5d. Phase 3 as built (2026-12-07)

**The page.** `ui/js/tabs.js` (`window.meshwrightTabs`) owns the strip (`<nav id="tabStrip">` at
the top of the viewport; `#fileName` stays in the page, hidden and kept up to date for anything
still reading it) and a `TabView` per tab: camera pose (`viewer.viewPose()` / `setViewPose()`),
shading mode, the app's view state (detail, shells shown and selected, reduce target and mode),
colour and texture panel snapshots, the last print check and ring report, the state id they were
taken at, and a 160×120 JPEG thumbnail sent to `tab_thumbnail`. Switching runs in one serial queue:
leave (snapshot, thumbnail) → `tab_switch(id, null)` → `showModel(res, {fresh, tabSwitch})` →
restore. Print and ring reports come back only if the tab's state id has not moved. Model buttons
are held (`body.tabs-restoring`) while a switch draws. A tab whose model is busy (`tab_switch`
answers `{busy: true}`) clears the view, shows `#tabWait` and polls `tabs_list` until it is free.
Opens are serialised too (`openTurn` in app.js), with a placeholder tab from `beginOpen`.

**The stale-result guard** wraps every `window.pywebview.api` function not about the workspace
(`logic.isGlobal`: tabs, browser, batch, updates, settings, open/recover flows). A call records the
tab on screen when it starts; its answer is routed by `logic.route`: the engine's `tab_id` stamp
if present, else the starting tab; it is drawn only if that tab is on screen and not waiting.
Otherwise the caller gets `{success: false, stale: true, canceled: true, error: ''}`, which every
handler already ends on quietly, and the tab keeps the answer (geometry stripped), is marked
updated, and a toast says "Repair finished in NAME". `showModel` asks `accepts(res)` as a second
line. Progress toasts are keyed `operation@tab`, so two models' jobs do not share a toast, and the
gate's `queued` state shows as a toast.

**A backend fix found on the way.** In P2 `AppApi.svc` was read at each use, so a queued Repair
started on A that got the gate after the person switched to B acted on B. `_guarded` now binds the
active tab in a thread-local at the outermost call; `svc` returns that tab for the whole call (and
raises a plain error if it was closed meanwhile), and `heavy_op` is taken for it.

**Also:** `Workspace._target` treats `target="new"` on a pristine, idle active tab as "into" (§7:
a tab at its first state is replaced); `recover(session, target)` and the recovery offer restore
every session of the last run into its own tab; the update question counts open models
(`closing_words`); the Resources panel shows all tabs' memory from `workspace_memory`; textures
are cached per (tab, version). Tests: `tests/test_tabs_logic.cjs` (logic), `tests/test_tab_calls.py`
(binding, queued ops on their own model, new-tab target, recovery into tabs, update wording).

**After the first in-window check:** "changed" (the tab's dot and whether closing asks) is the
engine's word only: `_changed(svc)` reads the history (a step after the load, a redo, or a
recovered model), `tabs_list` reports it and `_guarded` stamps it on every result as `modified`.
The page used to infer it from `state_id != 1`, which marked a file opened in place of an
untouched tab (state #2: ids keep counting within a tab, on purpose, so P4's `[state_id, detail]`
GPU key can never match another file's copy) as changed. The queued notice is worded by the engine
with the window's names for operations (`queued_words`: "Queued: Repair on b.stl" / "It starts by
itself as soon as Simplify on a.stl has finished."); progress toasts name the model when it is not
the one on screen or several are open; the strip keeps the tab on screen in view as it narrows.

**Not done here:** GPU slots and switching without re-sending geometry (P4: `tab_switch` is always
called with `gpu_key=null`, so each switch sends the full preview); tabs after a normal restart (P5);
thumbnails appear only in the hover card (the history keeps its own).

## 5e. Phase 4 as built (2026-12-07)

**The key.** Every result that carries geometry also carries `gpu_key = [state_id, detail]`
(`MeshService.gpu_key`, from `_result` and `set_preview_detail`); `detail` is the service's
`preview_detail` (null when Meshwright chose it). State ids only grow while a service is one tab
(a file opened into an untouched tab continues the count; only `clear()` restarts it, and a closed
tab's id is never reused), so a key together with its tab id names exactly one set of triangles.
`Workspace.switch(tab, gpu_key)` (P2) leaves the geometry out (`preview_omitted`) when the key is
the tab's current state at its current detail. Undo back to a kept state matches too.

**The page.**
- `ui/js/viewer.js`: `loadGeometry(…, {gpuKey, detail})` records which copy it drew
  (`viewer.drawn`). Anything that changes the triangles in place (a turn with the gizmo or the
  90° buttons, baking it, dragging pieces) clears it, so such a copy is never reused.
  `detachModel()` takes the model off the scene without freeing anything and moves its PBR maps
  off the shared materials onto the slot (with the PBR settings, paint slots, piece counts, the
  wire and open-edge overlays and the search tree); an unsent gizmo turn is dropped, as a switch
  always did. `attachModel(slot)` frees whatever is on screen, puts the slot back and resizes the
  plate and light (`sizeStage`, split out of `fit`); the camera is the tab's own. Because the
  shared materials never hold a kept slot's maps, the viewer's own `clearTextures()` cannot free
  them. `ModelViewer.disposeSlot` frees geometry, overlays and each map once; `slotBytes`
  estimates buffers, search tree and maps (with mipmaps).
- `ui/js/slots.js` (new, `window.meshwrightSlots`): `SlotCache`, one slot per tab, oldest first.
  Limits from §4.4's table, which counts the tab on screen: at most 1 kept slot within ~384 MB up
  to 12 GB of RAM, 2 within ~768 MB up to 24 GB, 2 within ~1.5 GB above (read from
  `workspace_memory().total`). The newest slot is kept even alone over the size, unless it is
  over twice the budget.
- `ui/js/tabs.js`: leaving a tab snapshots the view and takes the thumbnail (P3) while the model
  is still drawn; the model goes into the cache (`stash`) only when something else is about to be
  drawn, so the old model stays on screen while the engine answers. `fetchTab` sends the kept key;
  `preview_omitted` → `attachModel` + `showModel(res, {attached, detail})` (no geometry, detail
  slider from the slot); geometry in the answer → the kept copy is old and freed. A tab closed, a
  file opened into a tab, or the last tab closed frees its slots.
- `ui/js/texture_ui.js`: `current()` / `adopt(tab, version, maps)`, so maps that came back with
  their model are taken as the ones shown and nothing is fetched or decoded again.
- **Context loss.** `viewer.watchContext()` calls `preventDefault()` on `webglcontextlost`; tabs.js
  then frees every slot and says so on the status line, and on `webglcontextrestored` re-fetches the
  tab on screen without a key (camera and panels kept).

**Measured** (scratch scripts, `sphere13`: 1 313 280 faces, 899 996 drawn; best of three):

| switch to | engine (`tab_switch`) | answer | page |
|---|---:|---:|---|
| hot tab, slot kept | 0.001 s (0.04 s while the tab just left is trimmed in the background) | 0 MB | attach 0.1–0.3 ms |
| hot tab, slot let go | 0.087 s, 0.116 s with JSON | 26.4 MB | JSON.parse 7 ms + build 0.8 s + pick tree 0.4 s on first touch |
| parked tab, slot kept | 0.066 s (restore 0.021 s) | 0 MB | attach as above |
| parked tab, slot let go | 0.112 s, 0.141 s with JSON | 26.4 MB | as for a hot tab |

The page figures are Node with the shipped Three.js bundle, without the GPU upload or WebView2's
bridge, which come on top of the rebuild path only. A kept 900 k-face slot was estimated at 32 MB
without textures.

**Not done here:** tabs after a normal restart (built in P5). **Kept as designed:** a slot is not
kept for a copy that was turned or moved on screen until the engine's next preview replaces it
(those triangles are no longer the engine's, and reusing them could draw a shape the model does
not have; the gap lasts until the change is applied); textures decode once per tab visit when a
tab is drawn without a slot (keeping decoded maps for tabs without a slot would hold what the slot
budget exists to limit).

## 5f. Phase 5 as built (2026-12-07)

**What it is.** Crash recovery v2, and tabs that come back after a normal quit or an update. The
recovery copy *is* the park bundle (§4.3): the files a tab's undo history already spills to disk,
plus a `tab.json` that names them.

**On disk** (`%LOCALAPPDATA%\Meshwright\sessions`, `engine/session_store.py`):

```
<run>/                         <YYYYmmdd-HHMMSS>-<pid>[-n], one per window
  workspace.json               the tabs: order, active, names, file paths, keep; who owns the run
  owner.lock                   empty; locked by the window that owns the run (from 2.3.2)
  tab-1/  tab.json + *.npy/.npyz   one tab: its park bundle (every step, redo, display copies, maps)
  tab-2/  ...
```

- `workspace.json` (`SessionRun.write`, `*.tmp` + `os.replace`): `pid` and `created` (the owner's
  process start time, so a reused pid is not taken for the owner), `state` (`open` while the window
  runs, `restore` once it closed and its tabs are to come back, `closed`), `reason` (`quit` or
  `update`), `active`, `tabs[{id, folder, name, file_path, keep}]`, `closed` (tab folders that could
  not be deleted yet, never brought back) and `damaged` (tabs left out, kept 30 days). Rewritten on
  every open, close, switch and reorder; flushed to disk (`fsync`) only for the last write.
- A tab folder is `SessionStore` (v2): the service's `ParkStore` root is the tab folder itself
  (`owned=False`), so undo files and recovery copy are one set of files, deduplicated by array.

**The checkpoint** (`ParkMixin._autosave_write` / `_checkpoint`, engine/park.py). Under the model's
lock: build the bundle tree from the fields in memory without spilling or letting go of anything
(`_bundle_tree(live=True)`), write only the arrays not already on disk (raw `.npy`), then `tab.json`
last with `fsync`. That rename is the commit: a stop at any moment leaves the previous `tab.json` or
the new one, each naming only complete files (a `.tmp` is never read; files only the old copy named
are deleted after the new one is in place, because the copy on disk is part of `_park_trees()`).
One process-wide thread (`session_store.AUTOSAVER`) does it: a change of geometry (the current
step's geometry id moved) is written at once, anything else (paint, colours, maps, a selection of
detail) after `autosave_idle_s` (2 s) without a change. `_trim_history` asks after every commit;
texture generation and reloads ask too. While it holds the lock, `svc._autosaving` is set, so
`Tab.busy` and `Workspace.switch` wait the fraction of a second instead of reporting the model
busy. `park()` into a recovery folder never drops the old `tab.json` first, and `_restore()` keeps
it. The 4 GB cap (`_prune_to_cap`) counts what the new copy needs and rewrites it after dropping
the oldest steps; the low-disk warning (<10 GB) is unchanged.

**Quit, update, crash.**
- Closing the window (`app.py` `on_closing` → `Workspace.close(keep_recovery=True, reason=...)`):
  every tab is flushed (10 s at most; the copy before a change still running is whole), compaction
  of its folder stops, and `workspace.json` is written with `state: "restore"`. A tab closed with
  ×/Ctrl+W still deletes its folder (`tab.json` first, then the rest; listed in `closed` if a
  scanner holds a file). With no tab kept, the run folder goes.
- Updating: the same with `reason: "update"`; `closing_words` now says the models come back whole.
  A `MeshService` on its own (no workspace) writes its own one-tab `workspace.json`
  (`SessionStore.leave_for_recovery`), so it comes back in a window too.
- Starting (`main()`, before the window, `Workspace.restore_previous`): runs are described
  (`describe_run`): `restore`, `crash` (`open` and the owner is not running), `live` (another window
  is running: never touched), `ours`, `closed`. The newest restorable run is **taken over in place**
  (its claim locked, described again, then its `workspace.json` rewritten with our pid; nothing is
  copied); tab folders of any older restorable runs are moved in after it, each under its own
  claim while its tabs move. Every tab comes back **parked** (`adopt_parked`:
  `tab.json` read and every file it names checked: present, `.npy` header and length right, `.npyz`
  magic), the previously active tab is active, and the page's first `tabs_list` draws it, exactly
  as a parked tab is shown (P2–P4). A tab folder not listed in `workspace.json` but whose `tab.json`
  is newer than the list (Meshwright stopped between the two) comes back too; one older than the
  list was closed and does not.
- A damaged tab (missing or cut-short file, no `tab.json`) is left out with a message naming the
  file, the folder it is kept in and the original file to open again; the other tabs come back. Its
  files are kept 30 days. A tab with no finished file at all (stopped before its first copy) is
  named, and its empty folder goes.

**What the window says** (`logic.restoreNotice` in `ui/js/tabs.js`, `tests/test_restore_notice.cjs`).
After a normal quit, only the status line ("Your 3 models are back from last time"): tabs that come
back are what a browser does, and a dialog every start would be noise. After an update, the status
line too. After a crash, a toast: *Meshwright stopped unexpectedly last time. Your 3 models are back
as they were when it stopped, with their undo history. Close any you no longer need with the × on
its tab.* The 2.2.0 dialog had a Discard button; here the × on each tab is the discard, which also
lets someone keep two models and drop one. A tab left out gets an error toast each.

**Version 1.** Sessions from 2.2.0 (`journal.json` + `state_NNNN.npz`, including one left by an
in-app update from 2.2.0) are still found by `SessionStore.find_recoverable` and offered by the
same `offerRecovery` dialog; `restore_session` reads their snapshots directly.

**Tidying** (`session_store.tidy`, at start). Never this window's run, never one whose owner is
running, never one in `restore` or `crash` until it has been taken over (or discarded explicitly).
Removed: `closed` runs and empty ones whose owner is gone, damaged tab folders after 30 days, v1
folders that are closed or hold no snapshot once their process is gone and they are a day old.
Every deletion goes through `_session_path` (a folder directly in the sessions root with a session
name) or `remove_tab_folder` (a `tab-N` folder directly in the run).

**The assistant** (`mcp_server.py`, `AssistantWorkspace`): no autosave, never restores.

**Binary preview transport (P7).** Restored tabs are shown through the same calls as any parked tab
(`tabs_list`, `tab_switch`), which pass through `_guarded`, so the preview goes by the loopback
transport like any other answer.

**Measured** (scratch `p5/measure.py`, `measure_glb.py`; `sphere13`, 1 313 280 faces). CPU is the
writer thread's own time (Windows counts it in 15.6 ms ticks). Raw writes land in Windows' file
cache; writing them to the disk is then the system's work, as for any file.

| | v1 (2.2.0) | v2 |
|---|---:|---:|
| background cost per geometry commit, STL | 1.00 s CPU, 13.4 MB (`savez_compressed`) | ≤ 0.016 s CPU, 0.02 s with the lock held, 32 MB raw |
| background cost per geometry commit, textured GLB | 1.22 s CPU, 13.1 MB | ≤ 0.016 s CPU, 0.02 s, 41 MB raw |
| reduce colours / one stroke of paint, GLB | not saved | 6.2 MB / 2.6 MB, < 0.01 s (the stroke 2 s after the last) |
| what comes back | the last shape only | every step, redo, colours, paint, UV, maps |
| quit with 3 tabs (the 1.3 M one changed just before) | — | 0.04 s |
| start: 3 tabs restored (parked) / first tab shown (1.3 M unparked with preview) | — | 0.11 s / 0.18 s (GLB: 0.08 / 0.29 s) |

The undo files were already being written for big models (P1 spill); v2 adds only the display copy
and `tab.json` per geometry change, and the old compressed snapshot is gone.

**Limits of 2.3.0, closed in 2.3.1–2.3.2.**
- **A power cut** (2.3.1). Only `tab.json` and the final `workspace.json` used to be `fsync`ed, so a
  power cut seconds after a change could leave a `tab.json` naming files the disk never received.
  Now the checkpoint (and a park into the recovery folder) writes with `materialise(sync=True)`:
  each new array is `fsync`ed before its rename, and a file an undo spill wrote earlier without one
  is flushed once (`ParkStore._synced`; a compressed file and one adopted from an earlier run count
  as flushed). Undo spills themselves stay unflushed. Cost at 1.3 M faces: +0.02–0.06 s per
  checkpoint on the autosave thread (0.02–0.07 → 0.04–0.12 s). Tests:
  `test_every_file_the_recovery_copy_names_is_on_the_disk_before_the_copy`,
  `test_an_undo_step_spilled_to_disk_is_not_flushed`.
- **Maps encoded again after a restart** (2.3.1). The cause was not the checkpoint alone: a
  restored folder is `foreign`, and `_restore` ignored its `maps_ui.json` because texture versions
  come from a per-process counter. Now `maps_ui.json` is also written by the checkpoint and on
  quit (`save_ui_payload`, once per set of maps), and `_restore` takes it whenever its `version`
  equals the `materials.version` saved in `tab.json` (every map change goes through `_touch`), re-
  stamped with the new process's version. Any other payload is ignored. Tests: the
  `texture_pictures_encoded_before_a_quit…` pair (fresh and stale) and the crash case.
- **Two windows starting at the same moment** (2.3.2). The read-back after a takeover could not
  stop both windows passing it. `session_store.RunClaim` locks one byte of `<run>/owner.lock`
  (`msvcrt.locking`, `LK_NBLCK`; `fcntl.flock` elsewhere). The system holds the lock, not the file,
  so it goes when its process ends in any way and a stale claim can never block a start. A new run
  is claimed by its window; `take_over` claims first, describes the run again under the claim, and
  only then writes; `_move_tabs_from` claims each older run while moving its tabs; `tidy` and
  `discard` leave a run claimed elsewhere alone. The claim is let go as soon as the run's final
  `workspace.json` is written (`restore` or `closed`), so an update's new window can take the run
  while the old one is still exiting. Tests: `test_two_windows_starting_together…`,
  `test_a_run_is_claimed_by_one_holder…`, `test_an_older_run_another_window_is_taking…`, and
  `test_a_claim_held_by_another_process…`, which holds the claim in a real second process, kills its
  whole tree (a venv's `python.exe` is a launcher with the interpreter as its child) and takes the
  run.


## 5g. Phase 7 as built (2026-12-07)

**What it is.** The viewport's arrays reach the page as one binary body over loopback HTTP instead
of base64 inside the answer; the answer carries a URL and the layout.
- `engine/preview_server.py` `PreviewServer`: a stdlib `ThreadingHTTPServer` (no new dependency)
  bound to `127.0.0.1:0` (Windows picks the port; `SO_EXCLUSIVEADDRUSE`, no `SO_REUSEADDR`), one
  daemon thread (`meshwright-preview`). It serves only `GET /preview/<tab>/<id>?t=<token>` as
  `application/octet-stream`, `Cache-Control: no-store`. Every other path is 404; other methods
  are refused by `http.server` (501); nothing touches a file.
  - **Token:** `secrets.token_urlsafe(32)` per run, `hmac.compare_digest`; wrong or missing is 403,
    checked before the path, so a 404 says nothing to someone without it. `log_message` is silent,
    so the token is never logged. The layout does not carry it; only the URL does.
  - **Host** must be `127.0.0.1:<port>` (403 otherwise: a page that rebinds its own domain name to
    127.0.0.1 is refused). The peer must be 127.0.0.1.
  - **Origin / CORS.** With a local `index.html`, pywebview serves `ui/` itself, from
    `http://127.0.0.1:42001` (`webview.start` picks `DEFAULT_HTTP_PORT` = 42001 when
    `private_mode=False`, which Meshwright uses so the page keeps its storage). The server is on
    another port, so the page's fetch is cross-origin and must be allowed. It is a simple GET
    (no custom header), so there is no preflight; the answer names exactly the page's origin in
    `Access-Control-Allow-Origin` (`Vary: Origin`), and a request that carries any other `Origin`
    is 403. The origin is taken from pywebview (`window._url_prefix`, else its global server) and
    the page's `location.origin` must match it; if pywebview's cannot be read, the page's is
    accepted only if it is `http(s)://127.0.0.1|localhost|[::1]:<port>`. **A page with the origin
    `null`** (opened from a file, or a sandboxed frame) is deliberately refused and keeps base64:
    allowing `null` would allow every such page, and Meshwright's own page is never one.
  - **Memory.** One preview waits per tab, holding the arrays themselves (most are the display
    copy the model keeps anyway; no joined copy of the body is made, each array is written from its
    own memory). It goes once sent whole, when the tab's next preview replaces it, when its tab
    closes (`keep_only` after every call), or after 60 s unfetched (`service_actions`, every 0.5 s).
    A send that breaks keeps it, for the fallback.
- `engine/preview.py`: `raw_arrays()` (a thread-local) makes `build_mesh_preview` keep numpy arrays
  of exactly the types the base64 form encodes; `binary_layout` lays them out (each on 16 bytes, so
  the page views them in place) with `{bytes, arrays: [{name, dtype, offset, count, shape}],
  fields}`; `to_base64` turns either form into today's.
- `app.py`: the outermost `_guarded` frame turns `raw_arrays` on while the server runs, then
  (`_deliver_preview`) swaps a raw top-level `preview` for `preview_url` + `preview_layout`
  (`{id, tab, bytes, arrays, fields}`); anything else raw becomes base64. `tab_id`, `gpu_key`,
  `preview_omitted` and stale routing are untouched: the layout is keyed by the stamped tab. New:
  `preview_transport(enable, origin)` starts the server lazily when the page says hello (and stops
  it on `False`); `preview_base64(tab, id, gpu_key)` gives the waiting preview as base64, or builds
  it again from the model if it is still at that `gpu_key`, else `{stale: true}`. `on_closing`
  stops the server. The MCP server, scripts and background threads never enter `raw_arrays`, so
  their results are as before; so are window results until the page has said hello.
- `ui/js/preview_transport.js` (`window.meshwrightPreview`): `wrap` on every engine function,
  installed by tabs.js's `guardApi` *inside* its stale-result guard, so a preview is fetched (and
  its server copy freed) before routing, even for an answer that will be kept for another tab.
  `fetch(url, {cache: 'no-store', credentials: 'omit'})` with a timeout of 8 s + 1 s per 20 MB →
  `logic.decode` (typed views into the one ArrayBuffer, refused if anything does not add up) →
  `res.preview`. `hello()` is sent once per page after every function is wrapped. On any failure:
  `preview_base64` at once; after two failures `preview_transport(false)` and one log line ("…
  blocked on this computer (often by a firewall or antivirus). Nothing else changes.").
  `app.js` takes typed arrays or base64 (`asArray`), and if an answer with an unfetched URL ever
  reaches `showModel` or the detail slider it is fetched there first. `viewer.loadGeometry` uses
  typed arrays as they are (and no longer reads a view's `.buffer`, which would be the whole body).
- Tests: `tests/test_preview_transport.py` (12: token, Host, origin, methods, paths, 127.0.0.1;
  bytes = base64 arrays for a coloured PLY and a textured GLB; dropped after fetch, replace, close
  and time; fallback; URLs only while up; other threads and callers stay base64; alignment) and
  `tests/test_preview_transport.cjs` (10: decode, refusals, the engine's own bytes decoded in Node
  against its base64, fallback, giving up once, the origin refused).

**Measured** (scratch `p7/measure.py` + `measure_page.js`, `sphere13` GLB, 1 313 280 faces, best of
three; page figures are Node 24's V8, the fetch over real loopback to the real server):

| | default detail (899 996 drawn) | detail 1.0 (1 313 280) |
|---|---:|---:|
| Python: preview from the cached display copy, base64 / raw | 0.047 / 0.003 s | 0.070 / 0.004 s |
| Python: `json.dumps` + pywebview's two escapes, base64 answer / URL answer | 0.088 / 0.000 s | 0.125 / 0.000 s |
| what crosses the bridge | 26.4 MB / 3.9 kB | 38.5 MB / 3.9 kB |
| binary body | 19.8 MB | 28.9 MB |
| page, base64: nested `eval` + `JSON.parse` + base64 decode | 145 + 9 + 22 = **175 ms** | 260 + 11 + 36 = **308 ms** |
| page, binary: fetch + decode | 27 + 0.02 = **27 ms** | 33 + 0.02 = **33 ms** (median 40) |

So about 0.31 s → 0.03 s per geometry update at the default detail and 0.5 s → 0.04 s at full
detail, before pythonnet's conversion and WebView2's IPC of the 26–39 MB string, which only the
base64 path pays and which were not measured. The three.js build and GPU upload are the same for
both. Transient memory falls too: the base64 path held the encoded text and its escaped copies.

**To check in the window:** the console has no "Fetching the model for the view failed"; open,
undo, redo, the detail slider, switching tabs with and without a kept slot, a painted and a
textured model, recovery; with the port blocked (or `preview_transport(false)` from the console),
models still appear and the log says so once.


## 5h. Phase 8 as built (2026-12-07)

**What it is.** All of it is in `engine/park.py`; `engine/service.py` is unchanged.
- **The compressed form** `<key>.npyz`: `MWZ1`, a u32 header length, a JSON header (dtype, shape,
  shuffle) and one zlib level-1 stream, whose Adler-32 checksum catches a damaged file. Only plain
  numbers (`b`, `i`, `u`, `f` dtypes); anything else stays raw. The key does not change, so nothing
  that names the file (a step, a display copy, `tab.json`) changes either: `ParkStore._load` and
  `read_bundle` accept either form, and `collect`, `destroy` and `relocate` handle both.
- **Why zlib level 1, standard library only (§7).** On one 1.3 M step's arrays (99 MB raw: vertices,
  faces, UV and a display copy), best of three:

  | | size | write | read |
  |---|---:|---:|---:|
  | zlib-1, as is | 36.0 MB | 0.79 s | 0.20 s |
  | zlib-1, bytes shuffled | 38.4 MB | 0.99 s | 0.23 s |
  | `numpy.savez_compressed` (zlib-6, level not settable) | 35.1 MB | 2.58 s | 0.18 s |

  Shuffling (all first bytes of each number, then all second bytes...) shrinks float64 vertices
  further (9.7 → 7.7 MB) but more than doubles UVs (9.3 → 16.6 MB), whose corners repeat on
  neighbouring faces in 8-byte runs that zlib only finds unshuffled. So each array is tried both ways
  on its middle megabyte, and shuffled only if that is at least 10 % smaller. An array that will not
  come down to 80 % of its size stays raw and is not tried again.
- **`ParkStore.compact(key)`**: read the raw file, compress in 4 MB pieces holding no lock at all,
  then write `.tmp`, `fsync`, `os.replace`, record the new size, delete the raw file. A crash at any
  point leaves a readable folder: before the rename only the raw file counts (a `.tmp` is never read);
  between rename and delete both are complete; after, the compressed one. A raw file a scanner holds
  is counted until a later tidy deletes it.
- **`ParkStore._io`**, a lock around every file touch (read, write, delete, move). The compactor
  does not hold the model's own lock while it works: `Tab.busy` and the tabs thread's `_run_job`
  try that lock without waiting, so a model being compacted would look busy and not be parked.
- **`ParkMixin.compact()`**, one pass. It tries the model's lock without waiting, only to list the
  files (and not even that when no file is over `compact_min_bytes`), then works without it.
  Spared: everything the current step and the steps within `compact_spare_geometry` (3) geometry
  steps on either side use, whether they name the file or hold its array in memory; their display
  copies; the texture maps in use. So the two steps held in memory and the first one read from disk
  on each side keep raw files; older steps, Revert's copy and old display copies are compressed,
  oldest first. Before each file and each 4 MB piece it checks that the model is still idle
  (lock free), unchanged since the plan, not parked, cleared or closed, and gives up the file in
  hand if not. Returns files, bytes before and after, CPU seconds, the longest file-lock hold, and
  why it stopped.
- **`COMPACTOR`**: one daemon thread per process at the lowest priority (normal while it holds a
  file lock, so a busy machine cannot starve it while an undo waits). A model is put on its list at
  each spill and after `unpark`, and looked at after `compact_idle_s` (5 s) without a change. It
  holds models weakly, so a model nobody holds is never kept alive; it is stopped and waited for at
  exit. `clear`, `close` and `load` forget the model and delete the folder; a park bumps the
  folder's epoch, so a file in hand is abandoned.
- **The cap** counts compressed files at their compressed size (`total_bytes`), so more undo fits
  under 4 GB.
- **Parked models** (2.3.2; 2.3.0 left them raw). A park, and a tab adopted after a restart, hand
  the model to `COMPACTOR`. The plan is the same (the current step and its neighbours, and their
  display copies, stay raw), plus the texture maps `tab.json` names, since a parked model holds no
  images. A pass remembers whether the model was parked and stops if that changes. On `sphere13`
  GLB with 10 geometry steps, parked: 501 → 344 MB on disk (28 files), 4.5 s CPU at the lowest
  priority; unpark 0.10–0.12 s raw vs 0.10–0.11 s after; six undos 0.46–0.49 s vs 0.67–0.69 s
  (into compressed steps, as for an unparked model). Tests:
  `test_a_tab_put_away_is_compressed_too_and_comes_back_exactly` (raw/compressed forms, then
  undo and Revert identical to an uncompressed twin) and
  `test_putting_a_tab_away_hands_it_to_the_background_compactor`.
- Tests: 16 new in `tests/test_park.py` (compressed round trip, crash at each point, damaged file
  refused, spared files, cap, stopping on clear / park / exit, the thread, a model it must not keep
  alive).

**Measured** (scratch `p8/measure.py`, autosave off): `sphere13` (1 313 280 faces) loaded, then 10
geometry steps (turn, size, move piece, alternately), then one compaction pass, then undo all, redo
all, Revert. The same run without compaction is the reference: every step's vertices, faces and UVs
came back with identical SHA-1s.

| | GLB (textured) | STL |
|---|---:|---:|
| undo files before | 334.9 MB in 39 | 258.3 MB in 33 |
| after compaction | **194.2 MB** (24 compressed) | **155.8 MB** (20 compressed) |
| the compressed files alone | 257.9 → 117.2 MB (45 %) | 204.7 → 102.2 MB (50 %) |
| CPU, whole pass | 3.6 s (3.8 s elapsed) | 3.6 s (3.7 s elapsed) |
| longest file-lock hold (what an undo could wait) | 0.020 s | 0.077 s |
| undo into a compressed step | 0.08–0.17 s | 0.06–0.11 s |
| the same steps, never compressed | 0.06–0.08 s | 0.05–0.07 s |
| redo into a compressed step / never compressed | 0.08–0.12 / 0.05–0.06 s | 0.06–0.09 / 0.04–0.05 s |
| background thread, last edit → done | 9.3 s (5 s idle + the pass) | — |

By kind (GLB): display copies came down to about a third (faces 0.31, vertices 0.35), UV pieces to
0.71, and a step's float64 vertices only to 0.55: after a resize every coordinate uses its full
mantissa. Steps 1–7 were compressed; 8–11 stayed raw. §4.3's "about 2.5× smaller" came from a
whole-bundle estimate; per older step it is 2.0–2.2× on these models.

---

## 6. Risks

- **Lazy state access.** Code that reaches into old states (`revert`, `_carry_uv`, `_carry_faces`, `_rebake`, `_use_maps`) must go through the properties. Mitigation: properties rather than bare attributes, and tests that park and restore around every operation.
- **Stale or out-of-order results across tabs.** Mitigation: `tab_id` on every result, and a request sequence number per tab.
- **Disk use of uncompressed bundles.** A 1.3 M textured state is 87 MB at worst, 5.2 M is 282 MB. Mitigation: face and UV deduplication, the per-tab cap and the P8 compactor.
- **Allocator retention.** About 15% of a large load's memory stays resident after clearing. Parking frees most of it but not all; only process isolation (d) fixes that fully.
- **`texture_version` collisions** across tabs (fixed in P1), and the 1.0 s map re-encode (fixed by remembering it per version).
- **GPU slots on integrated GPUs** risk WebGL context loss. Mitigation: cap the slots, and on `webglcontextlost` drop every slot and rebuild only the active one.
- **Antivirus scanning** of new `.npy` files on write and first read may add latency on users' machines. The fallback is fewer files: one blob per state with offsets. Every timing in §5a–§5h was taken with Windows Defender's real-time protection on (`Get-MpComputerStatus`: `RealTimeProtectionEnabled`, `OnAccessProtectionEnabled`, normal mode), so they include its scanning; the fallback has not been needed.
- **A park folder on a hard disk.** `%LOCALAPPDATA%` is usually on the system SSD, but at 133 MB/s a 1 M restore takes about 0.4–0.65 s longer.
- **pywebview's two-level escape and eval** grows with payload size. At detail 1.0 on 5 M faces (147 MB), today's path could take several seconds. P7 removes it.

## 7. Decisions (2026-12-06)

Answered by the owner:

- **Opening (Q2):** Open and drop make a new tab, except that a tab still at its first state is replaced. Opening a file that is already open switches to its tab; no duplicates.
- **New and closing (Q3):** New and Ctrl+N open an empty tab with the Open dialog. Ctrl+W, middle-click or the tab's × close the current tab, asking first if it has changes.
- **Restart (Q4):** tabs come back after a normal restart, as a browser's do. They return parked, with their undo history.
- **Disk and undo (Q6, Q7, Q9):** each tab keeps its full 30-step undo on disk, capped at 4 GB per tab. Meshwright warns when the drive has under 10 GB free. No `zstandard`; P8 stays optional.

Taken from the proposal, and open to change:

- **Q1:** no cap on open tabs beyond disk space.
- **Q5:** heavy operations queue one at a time across tabs. Viewing, switching and light edits stay free.
- **Q8:** the MCP server keeps its own separate workspace.

The original questions follow, for reference.

## 7a. Open questions (as first asked)

1. Should there be a cap on open tabs, or none, given that parked tabs cost almost no RAM?
2. Should Open and drag-and-drop always make a new tab, or replace the current tab while it is still unmodified (state #1)? Should opening the same file twice focus the existing tab, or allow a duplicate?
3. What should "New" and Ctrl+N mean now: close the tab, or make an empty tab? Is Ctrl+W acceptable?
4. Should tabs come back after a normal restart, as browser tabs do, or only after a crash or an update?
5. May a long operation in one tab run while the person edits another? The proposal allows viewing and light edits, and queues heavy operations.
6. How much of `%LOCALAPPDATA%` may park and undo files use? Proposed: 4 GB per tab, with a warning under 10 GB free.
7. Should a parked tab keep its full 30-step undo, or be trimmed (say to 10) to save disk?
8. MCP: should an AI assistant one day work on the window's own tabs (a shared process), or keep its own separate workspace as now?
9. May `zstandard` be added to `requirements.txt`? (`psutil` was added in 2.2.0 for the resource monitor.)

## Critical files

- `engine/service.py`: `_State`, `_commit`, `_prepare`, `_result`, `clear`, `undo`/`redo`/`revert`, `_build_preview`
- `engine/session_store.py`: the new bundle writer and recovery v2
- `app.py`: `AppApi.svc`, routing to the workspace, events, `on_closing`
- `ui/js/viewer.js` (`loadGeometry`, `clear`/`reset`, slots) and `ui/js/app.js` (`showModel`, `loadFile`, `clearWorkspaceUI`)
- `engine/preview.py` and `engine/texture/material_manager.py`: display-copy injection, version, remembered payload
- New: `engine/workspace.py`, `engine/park.py`, `ui/js/tabs.js`. Also touches `mcp_server.py` and `engine/resources.py`.
