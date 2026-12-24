# MCP server — Meshwright for AI assistants

Meshwright speaks the [Model Context Protocol](https://modelcontextprotocol.io), so an AI assistant such
as Claude can open a model, look at it, fix it, check it against a printer, paint it for colour printing
and save it. It is the *same* `engine.service.MeshService` the desktop app uses — same validation, same
safety guard, same undo. The assistant starts its own copy of Meshwright in the background; a Meshwright
window you have open is not affected.

## Connect it — the easy way

Open Meshwright, click **About** (top right), then **Connect an AI assistant**.

- **Claude Desktop:** click **Add to Claude Desktop**, then quit Claude Desktop completely (right-click its
  icon by the clock → Quit) and open it again. Meshwright's settings are merged into Claude Desktop's; its
  other settings are kept, and the old file is saved beside it as `claude_desktop_config.json.before-meshwright`.
- **Claude Code:** click **Copy command** and run it once in a terminal.
- **Cursor, VS Code, Windsurf, LM Studio and other MCP apps:** click **Copy settings** and paste into the
  app's MCP settings.

Then just ask, for example: *"Use Meshwright to fix D:\models\dragon.fbx for printing on my Bambu A1 and save a 3MF."*

## Connect it by hand

**Installed program** (from `Meshwright-Setup-x.y.z.exe`) — the program itself is the server:

```jsonc
// Claude Desktop: Settings > Developer > Edit Config  (claude_desktop_config.json)
{
  "mcpServers": {
    "meshwright": {
      "command": "C:\\Users\\YOU\\AppData\\Local\\Programs\\Meshwright\\Meshwright.exe",
      "args": ["--mcp"]
    }
  }
}
```

```bash
claude mcp add meshwright -- "C:\Users\YOU\AppData\Local\Programs\Meshwright\Meshwright.exe" --mcp
```

**From the ZIP / source** (after `install.bat`) — point at the project's own Python so the server gets the
versions Meshwright was installed with:

```jsonc
{ "mcpServers": { "meshwright": {
    "command": "D:\\path\\to\\Meshwright\\.venv\\Scripts\\python.exe",
    "args": ["D:\\path\\to\\Meshwright\\mcp_server.py"] } } }
```

If you later move or rename the Meshwright folder, run `install.bat` once (it repairs the environment)
and press **Add to Claude Desktop** again, so the assistant is given the new path.

`run-mcp.bat` starts the same server by hand, for testing. The server needs the `mcp` package, version 2
(`.venv\Scripts\python -m pip install "mcp>=2"`); `install.bat` installs it.

## Tools

125 tools. Each is marked for the assistant as *looking* (changes nothing), *editing* (a new numbered state
that `undo` takes back) or *saving* (writes a file).

### Opening and looking

| Tool | Arguments | Does |
|---|---|---|
| `inspect_file` | `path` | List the objects, triangles and textures in a file without opening it |
| `load_model` | `path`, `keep=[names]`, `model` | Open OBJ/FBX/GLB/GLTF/STL/PLY/3MF/DAE/OFF/BLEND (optionally only some objects) in place of the active model and return full diagnostics. A ZIP is unpacked first (models and textures only, nothing run); `model` names the one to open when it holds several |
| `load_demo` | — | Open the built-in test object in place of the active model |
| `open_model` | `path`, `keep=[names]`, `model` | Open a model (or one from a ZIP) beside the ones already open and make it active (see [Several models](#several-models)) |
| `open_link` | `url`, `model`, `new_tab=true` | Download a model or a ZIP of models from an http(s) link and open it. Internet addresses only (never this computer or the local network), 2 GB at most; Dropbox, GitHub and Google Drive share links work; a model's web page is refused with what to do |
| `show_in_window` | `path` | Open a model file (or a ZIP) in the Meshwright window the person has open, in a tab of its own, so they can see it there; for example a file just saved with `export_model`. Fails, saying so, when no window is open. Files on this computer's own drives only |
| `list_models` | — | The open models: `model_id`, name, file, faces, state, changed or not, put away on disk or not, active or not |
| `use_model` | `model_id` | Make another open model the active one and return its diagnostics |
| `close_model` | `model_id=""` | Close one model (the active one if empty) and drop its history |
| `analyze` | — | Re-run diagnostics: issues with severity and locations, stats, readiness score |
| `snapshot` | `view="iso"`, `size=768`, `save_to=""` | **A picture of the model** in the colours it would print in. Views: front, back, left, right, top, bottom, iso, iso-back |
| `list_printers` | `search=""` | Printers Meshwright knows; search by maker or model to get ids. Multi-colour machines show their colour system and how many filaments it holds |
| `list_my_printers` | — | *Looking.* The person's own printers (My printers): `machine_id` (use it as `printer_id` in every other tool; My printers come first in `list_printers` too), nickname, the catalogue machine it is, fitted `nozzle_mm`, `layer_mm`, loaded `spools` (hex, material, price) and prices (`estimate_cost` uses them when no price is given) |
| `save_my_printer` | `printer_id=""`, `nickname=""`, `nozzle_mm=0`, `layer_mm=0`, `spools=[]`, `price_per_kg=0`, `price_per_litre=0`, `id=""`, `technology=""`, `build_mm=null`, `pixel_um=0` | Add a printer to My printers, or change one (`id` from `list_my_printers`). `spools` [{hex, material, price}], price being a 1 kg spool's. Changing one: only the fields given change. For a machine not in the catalogue, leave `printer_id` empty and give `technology`, `build_mm` and `nozzle_mm` or `pixel_um`. Two of the same printer are numbered ("Creality K1 (2)"). Kept in this PC's settings; nothing to undo |
| `remove_my_printer` | `printer` | Forget one of My printers, by id or nickname |
| `check_printer` | `printer_id` or `technology` + `nozzle_mm` / `pixel_um`, `layer_mm`, `thorough` | What is too fine for that printer, and whether it fits. `unprintable_detail` is lost (critical); `small_detail` is the end of sharp edges and tips, softer by `small_mm` at most |
| `estimate_cost` | `printer_id`, `material="PLA"`, `infill_percent=15`, `price_per_kg`, `price_per_litre`, `holds`, `layer_mm`, `scale_unit` | Rough grams and metres of filament (or ml of resin), the money, and print time, each with its error band. A painted model adds its filament changes. Supports are not counted; needs a closed solid |
| `compare_printers` | `printer_ids=[]`, `material="PLA"`, `infill_percent=15`, `scale_unit="mm"` | *Looking.* The model on up to 8 printers side by side (empty = My printers): fits the plate (and the scale that would), share of the surface finer than each printer can make, colours against its slots (swaps by hand, purge), grams or ml, cost and time. Then `best` and `why`, in words |
| `find_materials` | `search=""`, `form=""`, `maker=""` | The filament and resin guide: with nothing given, the kinds and makers; else the kinds and products that match a kind, a product or a use. Needs no model |
| `material_details` | `material_id` | One kind (what it is good for, drawbacks, how to print it, safety, usual figures) or one product (every figure with its test and source) |
| `compare_materials` | `product_ids` (2 to 8) | Products side by side. Each cell is `ok`, `different` (tested another way, not to be compared) or `unknown` (no figure) |
| `materials_for_model` | `printer_id=""`, `needs=[]`, `feel="any"`, `hottest_c=0`, `printer_limits={}`, `scale_unit="mm"` | What suits a part on one printer: the same three groups as the guide's For my model (`fits`, `care`, `no`), each from A to Z with the reasons. `needs`: `outdoors`, `knocks`, `load`, `water`, `easy`, `food`; `feel`: `any`, `stiff`, `rubber`. Uses the open model's size and thin walls when there is one. Not a ranking: the person chooses |
| `check_walls` | `min_wall_mm`, `nozzle_mm` | Where walls are too thin |
| `measure_ring` | — | Ring size (ISO/US), roundness, thinnest wall |
| `colour_info` | — | The model's colours and filament painting |
| `mix_preview` | `inks=[]`, `colours=[]`, `printer_id=""`, `layer_mm=0`, `scale_unit="mm"`, `first_layer_mm=0`, `backing="auto"` | How each of the model's filament colours would print if mixed by alternating layers of a few filaments (`inks`: 2 to 9 hex colours; empty = cyan, magenta, yellow, white, black, or with `printer_id` that printer's colour tools from `cmyk_tools`). Per colour: the recipe (`"C1 : Y3"` = one layer cyan to three yellow), the colour it really prints as, and the ΔE2000 from the colour asked for (over 6 = out of reach). A recipe with fewer filaments, or one that uses the black, is taken when it is within ΔE 1 of the nearest, prints within ΔE 10 of it and keeps a colour in reach that was (fewer tool changes, truer darks). `colours` asks about those hex colours instead, with no model needed. `tools` says which tools the answer is for; on a painted model `stats` gives the tool changes (in all, the most in one layer, the mean), the extra minutes and the grams purged, with each recipe repeating over layers (1:3 = C, Y, Y, Y) and each tool visiting a layer once. `layer_mm` 0 = the printer's layer height, else 0.2; `first_layer_mm` 0 = as tall as the rest (send 0.2 to count as `export_mixed_3mf` cuts). `backing` (`auto` / `white` / `black` / `matched` / `none`, as the export takes it) is counted in `stats`: it prints on every layer. On a full-colour paint, `tops` says which filament tops each mix with Bambu Studio's *Mixed color sublayer* (the highest-numbered of the mix): `now` and `best` are the mean ΔE2000 of the tops facing up, weighed by how much faces up, now and in the best order of the colour tools; `order[k]` is the colour tool to put k-th; `offer` is true when the gain is worth reloading spools for. Changes nothing |
| `cmyk_tools` | `printer_id=""` | A printer's tools for colour mixing: how many, how it changes filament (`toolchanger` in seconds, or `single_nozzle`, which purges every change) and what each tool holds (`colour`, `support`, `spare` or `off`, with its colour). `custom` when the person has changed them; `warnings` say what to expect. Empty `printer_id` = the printer last used in `check_printer` or `estimate_cost`, else five tools on one nozzle. Changes nothing |
| `read_mixing_card` | `path`, `printer_id=""` | Read a printed calibration card's `-card.json` (written beside every card by `make_mixing_card`) to measure it: its tiles (`pos` such as A1, the recipe `label`, the `predicted_hex`, how many filaments), its filaments and layer heights. `matches` says whether the card's filaments are the ones now loaded for `printer_id` (empty = no printer) and whether it was printed for that printer; only then can a calibration from it be kept, and `why` says what to do when not. Changes nothing |
| `mixing_calibration` | `printer_id=""` | Whether a mixing calibration is kept for `printer_id` and whether it applies to the filaments loaded now (only to the same filaments in the same order), with the date it was fitted, how far predictions were off before and after (median ΔE2000) and on tiles left out of the fit. Changes nothing |
| `filament_changes` | `holds=0`, `layer_mm=0.2`, `scale_unit="mm"`, `printer_id=""` | For a painted model: how many filament changes the print makes, and how many are spools swapped by hand because the printer holds fewer filaments than the model uses (with the heights of the first swaps). `holds` 0 takes it from `printer_id`. Also `load`: which filament goes in which slot as the printer names it ("AMS 1, slot 2", "Tool 4"); for one of My printers (`my\|...`) each goes where a spool of its colour is loaded, each row saying ready / close / load / replace. And `purge`: grams the changes throw away, each change priced by its pair of colours, with the costliest pairs (`estimate_cost` uses the same) |
| `list_slicers` | — | The slicers installed on this PC, with the id `open_in_slicer` takes |
| `states` | — | The numbered states of this session |

### Fixing

| Tool | Arguments | Does |
|---|---|---|
| `repair` | `strict_watertight=true`, `force=false`, `voxel_pitch=0`, `max_passes=3` | Staged repair pipeline, verified afterwards. `voxel_pitch` is the cube size of the last-resort rebuild (0 = chosen for the model) |
| `make_printable` | `printer_id`, `steps`, `fix_scale=false`, `longest_mm`, `material`, `infill_percent`, `price_per_kg`, `price_per_litre`, `slicer_id`, `holds` | Repair, size, walls, flat base, colours, print check and cost in order (`steps` picks some, always run in the order repair, scale, walls, orient, base, fit, hollow, colours, check, cost, slicer). `base` cuts a sliver (at most 2 mm) off the bottom of a filament model that only touches the bed, so it stands flat (see `check_base`). Run only when listed: `orient` turns the model the way up that needs the fewest supports; `fit` cuts a model too big for the printer into parts that fit and lays them out; `hollow` hollows it for resin; `slicer` opens it in a slicer of the printer's kind (`slicer_id` from `list_slicers`, else the first found). `colours` (run by default) paints a coloured model that is not painted yet with as many filaments as the printer holds (`holds`: as its owner set it; 0 for as sold); a paint already on the model stays. `slicer` does not open a model after a failed step, a size that looks wrong, or a check that found it too big. Each change is its own state, and each step reports `changes`, the presses of Undo it takes; reports each step's status and before/after. The size changes only with `fix_scale` (wrong units) or `longest_mm`. `flow.partway` is true when it was stopped between two passes of a step and kept what that step had done |
| `fix_slivers` | `min_angle_deg=1.0`, `force=false` | Collapse needles, flip caps |
| `smooth` | `strength=0.5`, `keep_sharp=true`, `keep_borders=true`, `sharp_angle_deg=40`, `force=false` | Even out a bumpy surface without shrinking it (strength 0.01–1). Only corners move, across the surface, so texture and colours stay; `info.max_mm` / `mean_mm` say how far the surface moved, `volume_change_pct` how much the volume changed. Undo takes it back. `faces` (face numbers) smooths only that area: it fades out towards the area's edge, nothing outside it moves, and `info.area_faces` says how many faces it had |
| `smooth_area` | `points`, `radius` | *Looking.* The face numbers within `radius` of `points` (`[[x, y, z], ...]`, the model's own coordinates and units, as its bounds are reported), for `smooth(faces=...)`. Answers `faces` and `count` |
| `simplify` | `keep_fraction=0.5`, `force`, `rebake` | Quadric decimation by ratio; `rebake` re-paints the texture onto a fresh layout |
| `retopologize` | `target_faces`, `method="quadriflow"`, `preserve_sharp`, `adaptive`, `rebake` | Smart retopology to a face count; deviation measured both ways (`lost_pct` is detail that melted away) |
| `remove_shells` / `keep_shells` | `indices` | Delete the listed pieces / keep only them (0 is the largest) |
| `merge_shells` | `indices` | Fuse pieces into one solid |
| `weld_pieces` | `indices`, `target=-1`, `mode="bridge"`, `diameter_mm=0`, `spots=1`, `nozzle_mm=0` | Attach loose pieces (a detail not connected to the body) to the piece they belong to with a small solid bridge where they come closest, like a spot of hot glue. `target` -1 = the biggest listed; `mode` `"bridge"` (leave it where it is, up to 20 mm) or `"move"` (slide it up first); `diameter_mm` 0 = 1.5 × the printable minimum for the nozzle (1.2 mm at 0.4); `spots` 1–3. Texture, colours and paint come from the faces joined. `weld.notes` warns when a detail is too thin to print even attached |
| `simplify_shells` | `indices`, `keep_fraction` | Reduce only those pieces |
| `cut_preview` | `normal=[0,0,1]`, `offset_mm=null` | *Looking.* Where a cut would go: the plane faces `normal` (model space, Z up) at `offset_mm` along it from the model's lowest point that way (null = halfway). Returns `length_mm` (the model's reach along the normal, the offset's range) and `area_mm2` (the cut face; for a flat bottom, the contact area) |
| `cut_plane` | `normal=[0,0,1]`, `offset_mm=null`, `keep="both"`, `gap_mm=null`, `connectors="none"`, `diameter_mm=0`, `depth_mm=0`, `clearance_mm=null`, `count=2`, `scale_unit="mm"`, `label=""`, `label_height_mm=0`, `at=null` | Cut the model in two with a flat plane and close both cuts, so each part is a solid. `keep` `"both"` (the part the normal points to moved `gap_mm`, default 5, at least 1, away: two pieces), `"above"` or `"below"`. Faces the plane misses keep texture, colours and paint exactly; the caps take the commonest of the faces round them. Refused, nothing changed, where the model is open or inside out at the cut. `connectors` (`keep="both"` only): `"pin"` (a peg on the lower part, a hole in the upper; the gap grows to clear the peg) or `"dowel"` (holes in both, the dowels as separate parts beside the model), `"snap"` (pins with a ridge near the tip that click into grooved holes) or `"ball"` (a ball on a neck that clicks into a socket and turns; one limb per cut, no key; reports `apart_mm`, `tilt_deg`, `socket_depth_mm`); `diameter_mm`/`depth_mm` 0 = worked out from the cut face; `clearance_mm` per side (default 0.2 filament, 0.1 resin, exact in the file); `count=2` adds a smaller key pin; each separate outline of the cut gets a pin. Refused, nothing changed, where the wall round a hole would be thinner than three of the print-check printer's finest lines (at least 1 mm). `label` (`keep="both"` only): `"auto"` for the next letter (A, then B…; undo gives it back) or up to 8 characters, engraved the same in both cut faces (0.6 mm deep in filament, 0.4 resin; never raised), clear of the pins; `label_height_mm` 0 = the largest that fits, at least 5 mm (filament) or 3 mm (resin). `at` ([x, y, z]): cut only where the plane crosses the model nearest that point (one arm, not the body and the other arm too), each part going with the side it is joined to; refused where the part is still joined to the rest elsewhere. `cut` reports `area_mm2`, `faces_cut`, `outlines`, `labels`, `places` (with `at`: how many places the plane crosses), and `connectors` (kind, count, sizes, depth, clearance, wall, `outlines_without`) |
| `figure_cuts` | `scale_unit="mm"` | Where to cut a figure into its body, head, arms and legs: each cut's `name` ("Head", "Arm (left)"; left as seen from the front), `normal` (out along the limb), `offset_mm`, `at`, `diameter_mm` and a suggested `joint` (ball for the head and arms, pin for legs). Changes nothing; no cuts and a `note` when it is not a figure or not closed (run `repair`) |
| `split_figure` | `cuts`, `gap_mm=null`, `scale_unit="mm"` | Cut at each of `cuts` (from `figure_cuts`; each `{name, normal, at, joint}`, joint `"none"`, `"pin"`, `"dowel"`, `"snap"`, `"ball"` or `"posable"`): each through its own limb only, the limb moved `gap_mm` (default 5) out, joined as chosen. `"posable"` is the ball that tilts a long way, with the close (Poseable) fit, for the printer chosen in the print check; its row gives `tilt_deg` and `gap_edge_mm`. One step: one `undo` takes the whole split back. A cut that cannot be made is refused by name, nothing changed. `split` lists what each cut made |
| `suggest_cuts` | `posable=false`, `scale_unit="mm"`, `printer_id=""` | *Looking.* Where this model parts well, whatever its shape: its base, head, arms, legs, a bag, a tail. Returns `cuts` (at most 12, best first), ready for `preview_cuts` and `make_cuts` as they are: worked out together, none crossing another, each with the joint that fits. A cut may be curved where the narrowest way through bends: it then has a `loop` too, and is taken as it is. `posable`: posable balls for the head, arms and legs where they fit (those cuts stay flat). The person keeps, changes or drops each one. Up to a minute on five million triangles |
| `preview_cuts` | `cuts`, `scale_unit="mm"`, `printer_id=""` | *Looking.* What drawn cuts would do, without cutting (see [Drawn cuts](#drawn-cuts-and-the-fit-test-strip)). Per cut: `ok`, `problems` (`level` `"stop"` or `"note"`, with `code`, `message` and `joint_id`), `frame` (`origin`, `u`, `v`, `n`: the directions a hand-placed joint's `u` and `v` follow), `area_mm2`, `thickness_mm`, and `joints` with every size filled in (`kind`, `u`, `v`, `diameter_mm`, `depth_mm`, `width_mm`, `thick_mm`, `clearance_mm`, `ok`, `limits`: the range each size can take; a posable ball also `fit`, `flip`). A joint on a curved cut also has `at`, the middle of its flat pad. The drawing data (each joint's `shape`, each cut's `outline`, a curved cut's `face`) is left out; `outline_loops` counts the outlines. `parts`: how many parts all the cuts make together. Changes nothing |
| `cuts_savings` | `cuts`, `scale_unit="mm"`, `printer_id=""` | *Looking.* What the cuts would save: the space under overhangs (`support_cm3`) and the height, for the whole model as it stands (`before`: also `height_mm`) against its parts each laid its best way up (`after`: also `tallest_mm`), `saved_percent` (null where the model needed under 0.5 cm³; negative where the parts need more) and a `note` that says it is not a slicer's figure. Refused in words where `preview_cuts` reports a stop. Several seconds on a big model |
| `check_motion` | `cuts`, `cut_id`, `scale_unit="mm"`, `printer_id=""` | *Looking.* How far the posable ball of cut `cut_id` lets its limb move, on the parts as all of `cuts` would make them: `tilt` (`smallest_deg`, `largest_deg`, `turns_all_round`, `rows`: the tilt toward each of 12 directions), `pull` (`clear`: the limb pulls straight off; `needed_mm`, `squeeze_mm`, `message`), `gap_mm` (the widest gap at the edge when straight; an oval or leaning limb leaves a wider one), `message`, `notes`. Geometry measured on the model, not a print |
| `make_cuts` | `cuts`, `gap_mm=null`, `labels=false`, `label_height_mm=0`, `scale_unit="mm"`, `printer_id=""` | Make every cut at once, each part closed, with its joints, the parts moved apart `gap_mm` (default 5, more where a peg needs the room). Planned on the model as it is, so the order of `cuts` changes nothing. Anything `preview_cuts` calls a stop refuses the whole call, by cut name, nothing changed. One step: one `undo` takes everything back. `labels`: the same letter cut into both faces of each cut (not on a posable ball's or a curved cut's, whose faces are not flat). `made` reports `parts`, `gap_mm`, `dowels`, `notes` and per cut its `id`, `name`, `joint`, `joints`, `gap_mm`, `notes`, `labels`; a posable ball also `tilt` (`smallest_deg`, `largest_deg`; left out on a very large model, use `check_motion`) and `gap_edge_mm` |
| `save_cuts` | `path`, `cuts=null`, `scale_unit="mm"` | Save cuts and their joints to a small JSON file, without the model (replaces a file of that name). Without `cuts`: the ones `make_cuts` has just made |
| `open_cuts` | `path`, `scale_unit="mm"` | *Looking.* Those cuts placed on the model open now, ready for `preview_cuts` (see [Saved cuts](#saved-cuts)) |
| `fit_strip` | `kind`, `printer_id=""`, `centre_mm=null`, `folder=""` | Make a small test print for one joint on one printer and save it as an STL in `folder` (nothing there is replaced). Without `folder` it goes in a temporary one, **deleted when the assistant closes**, and `message` says so: a bar with five holes at rising clearances, and the peg to try in them. `kind`: `"tab"`, `"pin"`, `"dowel"`, `"snap"`, `"ball"`, `"posable_hold"` or `"posable_free"`. `centre_mm`: the clearance the five are spread round (default the usual one for the joint and kind of printer). Returns `steps` (the five clearances in order, mm each side), `current_mm`, `file` (where it was saved; **nothing opens it**), `size_mm`, `notes`, `warnings`, `message`. Needs no open model and touches none; no undo step |
| `fit_strip_current` | `printer_id=""` | *Looking.* The clearance in use now for each of the seven kinds on this printer: `clearances` is `{kind: {mm, remembered}}`, `remembered` true where a strip settled it |
| `fit_strip_answer` | `kind`, `steps`, `answer`, `printer_id=""` | Keep what the person found after trying a strip: the number (1 to 5) of the hole that fitted best, or `"all loose"` or `"all tight"`, or `"usual"` (with `steps` `[]`) to forget the one kept. Only with what the person says they felt. A number is kept at once for this printer (from `list_printers` or `list_my_printers`) and joint, replacing the one before; the other two keep nothing. Returns `clearance_mm`, `remembered`, `next_steps` (a further strip to print, or null), `next_centre_mm` (for `fit_strip`'s `centre_mm`) and a `message` |
| `cut_flat_bottom` | `height_mm=1` | Cut the bottom off flat `height_mm` above the lowest point and drop the part below, so the model stands on a flat face. `cut.area_mm2` is the contact area |
| `check_base` | `scale_unit="mm"` | How the model stands on the bed as it is: `contact_mm2` (the area its first layer prints), `needed_mm2` (25 mm², or 30 % of its outline from above for a small model), `uneven`, and `flatten_mm`, the least to cut off the bottom so it stands flat (at most 2 mm and 5 % of its height; null when no such cut is enough). Changes nothing |
| `fit_plan` | `printer_id=""`, `build_mm=null`, `margin_mm=5`, `scale_unit="mm"` | *Looking.* Whether the model fits a printer as it stands (`fits`), and if not the fewest straight cuts along its own axes that make every part fit: `counts` [x, y, z], `parts`, `cuts`, `planes` (axis and offsets from the lowest point), `part_mm`, `room_mm`, `turned` (footprint planned a quarter turned). A model already in several parts (`parts_now`) has `to_cut` instead of one set of counts and planes: for each part too big, its number (`part`), `size_mm` and its own plan, planes measured from that part's lowest point; `parts` and `cuts` are the totals. Empty `printer_id` = the printer last used in the print check; `build_mm` [w, d, h] for one not in the list. `scale_unit` (mm, cm, in): what one unit of the model is, as for `export_model`; every size is in millimetres |
| `cut_to_fit` | `printer_id=""`, `build_mm=null`, `margin_mm=5`, `gap_mm=5`, `scale_unit="mm"`, `labels=false`, `label_height_mm=0` | Make the cuts `fit_plan` describes, every cut face closed, the parts `gap_mm` apart. Faces no cut touches keep texture, colours and paint. Of a model already in several parts only those too big are cut, each on its own (one that then needs more room is set to the right of the others); the rest are left exactly as and where they are, and `fit.parts_before` says how many there were. Refused by part number, nothing changed, when one cannot be cut. `labels`: each cut's two faces engraved with the same letter (A, B, C…; A1, A2… where a cut crosses several parts), clear of later cuts; `fit.labels` and `fit.label_notes` say what was cut. `unchanged` when it already fits. `fit` reports the plan |
| `lay_out_parts` | `printer_id=""`, `build_mm=null`, `spacing_mm=5`, `scale_unit="mm"` | Lay the parts flat on the plate, `spacing_mm` apart (at least 1; half that from the edges), each turned a quarter if that fits better; further plates beside the first when needed. Pieces whose boxes touch are one part. Parts are only moved and turned. Refused, nothing changed, when a part is too big (use `cut_to_fit`). `layout` reports `parts`, `plates`, `turned`. Then `export_model` 3MF with `parts=true` saves one file per plate |
| `overhang_map` | `printer_id=""`, `threshold_deg=0`, `scale_unit="mm"` | *Looking.* What would need supports as the model stands: faces facing down at less than `threshold_deg` from level (0 = the printer's own: 45 filament, 30 resin; filament with no printer; otherwise 5 to 85). `support_area_cm2` (their footprint on the plate), `overhang_area_cm2`, `support_volume_cm3` (rough), `contact_area_cm2`, `height_mm`, `islands` (points that start in mid-air that the overhangs miss) and `island_points` (model units) |
| `orient_options` | `printer_id=""`, `threshold_deg=0`, `scale_unit="mm"` | *Looking.* Up to three ways to stand the model, from about 160 tried, each with the `overhang_map` numbers, its `reason` (`fewest_supports`: least `support_area_cm2`; `balanced`: shorter than the fewest, for a little more support; then `steadiest` for filament or `gentlest_layers` for resin), `matrix` and `current`. Ways balanced on an edge or point, or taller than the printer, are left out when others stand on a face. Ways that come to the same numbers are offered once, so there may be one or two. `orient.current` is the way it stands now, with `held` false when it barely touches the plate (it could topple); `orient.note` when the model is in several parts (they are stood together) |
| `orient_for_print` | `choice=1`, `printer_id=""`, `threshold_deg=0`, `scale_unit="mm"` | Turn the model to stand as `orient_options` lists `choice` (1 to 3). Texture, colours and filaments follow; one Undo |
| `add_plinth` | `shape="round"`, `margin_mm=5`, `height_mm=5`, `sink_mm=0.5`, `text=""`, `text_mm=6`, `style="raised"`, `plinth_slot=0`, `text_slot=0`, `scale_unit="mm"`, `replace=false`, `printer_id=""`, `name_on="top"` | Stand the model on a plinth, one closed solid with it (`round`, `rectangle` or `outline`). The model sinks `sink_mm` in, cut flat where it touched (it must be closed there); `plinth.warning` when it barely touches or a part hangs just above. `text` (up to 24 characters) goes on top in front, `raised` or `engraved`; `name_on="side"` puts it on the front side instead (the plinth does not grow for it: a name too long for the front, or a plinth too low for the letters (letters + 3.5 mm, more with a g or a y), is refused saying what fits); with filaments, `plinth_slot` and `text_slot` give them their own (0: the foot's colour, and the plinth's). `replace` builds it in place of a plinth added just before; one further back is refused. Parts side by side share one; parts at other heights are refused. One Undo |
| `add_fur` | `area`, optional `scale_unit` | *Editing.* Add one undoable area using the settings below. Strands need a closed model: on an open one it is refused with "Press Repair first". Fixes that leave the model in place (`repair`, `simplify`, unwrapping, thickening walls) keep applied areas; turning, moving, resizing, cutting and hollowing remove them (the log says so; `undo` brings them back). For solid strands and hair, optional `material` and `price_per_kg` override body defaults for costing. Zero inherits the body price. Run `estimate_cost` and `filament_changes` after applying. They use the saved unit and include removable walls. |
| `list_fur` | none | *Looking.* List applied areas and their current 1-based indices. |
| `remove_fur` | `index` | *Editing.* Remove one area. The remaining areas are renumbered. |
| `fur_preview` | `areas`, `scale_unit="mm"` | *Looking.* Count solid strands on the current model. Omit areas here or in export_fur to use the applied areas and their unit. Example area `{"side":"+z","style":"porcupine","density":40,"lift":0.5,"colour":"#975D3B"}`. Supply a list in paint order. Later areas win. Select by axis and angle, 1-based part, colour filter (`only`), or brush points and radius_mm. Styles include bumps, flat toothbrush grids, bridge hair and fuzzy skin. For fuzzy skin try `{"side":"+x","style":"fuzzy","fuzz":"fur"}`: `fuzz` is `"felt"`, `"fur"` (default) or `"shaggy"`, and becomes the fuzzy skin thickness and point distance in `fur_slicer_settings` and the settings file. The result reports faces and area_mm2. For hair try `{"style":"hair","side":"+x","length_mm":20,"line_mm":0.45,"layer_mm":0.2,"first_layer_mm":0.2}`. Paint the upright skin (not the top): the strands go out all round to a thin wall that follows the shape and stands on the plate, and is cut away after printing. Length is the shortest strand; strands that would cross, run back into the model or span over 60 mm are left out, and the warnings say how many. Default hair density 150 per cm². Hair preview requires manifold3d. Adjust length_mm, root_mm, tip_mm, seed and density per square centimetre. `spread` sets placement from 0 (evenly spaced) to 1 (random; default 0.3 for porcupine, 1 for bumps, and 0 for toothbrush, which then jitters off its grid). `lift` tilts each strand from straight out (0, the default) towards straight up (1, at most 60°), so strands on sides print without supports. `vary` makes each strand between (1 - vary) and the full length (default 0, all the same); changing it never moves a strand. None of the three applies to hair or fuzzy. Up to 25,000 strands across all areas. Strands that would reach below the model's lowest point are left off (a warning says so); an area only on the underside is refused. |
| `material_preview` | `skins=[{}]`, `inside={}`, `add_outside=false`, `scale_unit="mm"` | *Looking.* What the model would be in one or more skins and an inside, a filament each. `skins` is a list from the outside in, 1 to 6 of `{mm, filament, material, colour, infill, nozzle_mm}`: `mm` 0.6 to 10 (2 when left out), `filament` 1 to 32 (its place from the outside when left out), `material` PLA, PETG, ABS, ASA, TPU, PA, PC or Other. `inside` is the same without `mm`. Only `mm` shapes anything, and each skin has one thickness all round. `add_outside`: the first skin is a coat added on the outside, so the model grows by it. `materials.parts` gives the volume, share and thinnest place of each; `note` says when the model is too thin for some of them; `overlap_cm3` is above 0 when pieces run into each other (`merge_pieces` first); `doubts` is what to check before printing. The model must be a closed solid. |
| `hollow_preview` | `wall_mm=2`, `scale_unit="mm"`, `price_per_litre=0`, `holes_per_cavity=2` | *Looking.* For a resin print, what hollowing to a wall `wall_mm` thick (1 to 10) would save: `hollow.solid_ml`, `hollow_ml`, `saved_ml`, `saved_share` (and `saved_cost` with a price), `thinnest_mm` (the thinnest wall measured), `cavities`, `holes` it would drill, `cup_warning` when the model is hollow underneath and open towards the plate (a suction cup on every peel), `note` when it is nowhere thick enough. The model must be a closed solid |
| `hollow_model` | `wall_mm=2`, `drain_mm=3`, `holes_per_cavity=2`, `plugs=false`, `scale_unit="mm"`, `price_per_litre=0` | Hollow it for resin: a wall `wall_mm` thick all round, every hollow drained by `holes_per_cavity` (1 or 2) holes `drain_mm` across (1.5 to 10), at its lowest point near the plate and, with 2, at its highest to let air in. `plugs` adds a plug per hole beside the model (0.1 mm smaller all round), to glue in after curing. The outside is unchanged except at the holes; texture, colours and filaments are kept. Refused on a model already hollow. One Undo |
| `add_drain_hole` | `x`, `y`, `z`, `nx`, `ny`, `nz`, `drain_mm=3`, `plug=false`, `scale_unit="mm"` | On a hollowed model, another drain hole at the point (x, y, z) on its outside (model units), straight in against the outward normal (nx, ny, nz), through the wall into the hollow. Refused where no hollow lies behind the point. One Undo |
| `move_shells` | `indices`, `offset_mm=[x,y,z]` | Shift pieces |
| `rotate` | `axis`, `degrees` | Rotate about the model centre (Z up) |
| `set_size` | `longest_mm` | Scale evenly to a size |
| `scale_info` | — | Size now, whether it looks like the wrong units, and the likely fixes (changes nothing) |
| `fix_scale` | `fix` (`cm`, `m`, `in`, `mm-from-cm`, `mm-from-in`, `mm-from-m`) or `factor` | Put right a model made in other units |
| `thicken_walls` | `min_wall_mm`, `nozzle_mm`, `force` | Thicken thin walls, a gentle step per call |
| `fix_ring` | `target_us` or `target_iso`, `comfort`, `bevel_mm`, … | True a ring's bore to a size (needs Blender) |
| `unwrap_uvs` | `force` | A fresh UV layout |
| `make_textures` | `image_path`, `normal_strength`, `metallic`, `opengl_normal=true`, `ao_intensity=1`, … | A full PBR texture set from one image |
| `reload_textures` | `folder` | Read edited texture maps back |
| `reduce_colours` | `count=4`, `mode`, `filaments=[hex]`, `min_detail_mm`, `priority` | Paint in filament colours for a multi-colour printer |
| `colours_from_picture` | `path`, `count=0`, `min_detail_mm=0.8` | Paint in only the colours of a reference picture (a PNG, JPEG or WebP of the figure on a plain background), placed where the picture shows them: the model's outline is fitted to the picture, and what it cannot show takes its region's colour. `count` 0 = as many as the picture has. When the fit or the colours disagree (another figure, a mirrored picture) each model colour gets the most alike picture colour, with a note. `picture`: colours, `fit_iou`, `visible_share`, `method` (`place` / `likeness`), pose. One undo step |
| `recolour` | `slot`, `hue=[from,to]`, `saturation`, `brightness`, `swatches`, `filament` | Send a colour range to one filament |
| `set_filament_colour` / `add_filament` / `merge_colours` | … | Change, add or merge filaments |
| `tidy_colours` / `clear_colours` | … | Remove specks / take the paint off |
| `find_details` | `steep_deg=40`, `only_slot=0`, `smallest=12` | Count the raised and carved details (letters, ornament, grooves) on a painted model: `raised` and `carved`, each `{details, faces, share}`. A detail is a patch with a side steeper than `steep_deg` against the surface round it, or standing clearly above or below it; it is measured against the piece it stands on, so a letter on a raised disc counts too. `only_slot` counts only those mostly in that filament now. The first call on a large model takes a few seconds; later ones are instant. Changes nothing |
| `colour_details` | `raised_slot=0`, `carved_slot=0`, `only_slot=0`, `steep_deg=40`, `smallest=12` | Print the raised details in `raised_slot` and the carved ones in `carved_slot`, their sides included (0 leaves that kind alone). `only_slot` limits it to details mostly in that filament now, such as purple letters on a purple body. In the window, a click on a detail afterwards leaves it out or puts it back. One undo step |
| `fix_stray_colours` | `max_faces=20`, `follow_shape=true`, `sides=true`, `steep_deg=40` | Repaint stray patches of up to `max_faces` triangles. With `follow_shape` colour edges first move onto the creases of the shape next to them (a texture lying a little off a raised letter is put right), then a patch takes the colour round it on the same surface (a detail's top, or the body); with `sides` a detail's steep sides take the detail's colour. `stray`: `{patches, faces, sides, moved, kept}`. One undo step |
| `make_full_colour` | `count=0`, `min_detail_mm=0.8`, `printer_id=""` | **Full colour**: group the model's own colours (texture or vertex colours) into up to `count` colours (0 = auto: as few as keep all but the rarest 1 % of its colours within DE 8; else 2 to 64) and give each a mix of `printer_id`'s colour tools with free shares, such as "Cyan 70 % + Yellow 30 %" (empty `printer_id` = five tools: cyan, magenta, yellow, white, black). Colours are kept apart: a small colour unlike any other gets its own group, and two colours more than DE 3 apart that would print with the same mix get a mix of their own where one steps the same way without changing hue (shades three filaments cannot separate stay joined); and `notes` say how many were kept and joined. Specks smaller than `min_detail_mm` are repainted. One undo step. Then `mix_preview` shows each mix, how close it comes and what it costs, and `export_full_colour` saves it |
| `set_cmyk_tools` | `printer_id=""`, `tools` | Set a printer's tools for colour mixing: the block `cmyk_tools` returns with roles and colours changed, one slot per tool, 1 to 9 colour tools. How the printer changes filament stays its own. Leave `tools` out to go back to the printer's own. Kept for that printer between runs; not a model state, so `undo` does not take it back |
| `fit_mixing_calibration` | `card_path`, `measured`, `printer_id=""`, `save=false` | Fit the colour-mixing model to a printed card's measured colours. `measured` is `{"A1": "#aabbcc", ...}` or text, one tile a line: `A1 #aabbcc`, `A1 lab 52.1 -30.2 10.0` (CIE L\*a\*b\*, D65) or `A1 rgb 12 200 34`; a line it cannot read is refused by its number. Each filament's own tile sets the colour it really prints as (`printed_hex`); at least 6 measured mixed tiles fit the model (least squares on ΔE2000, pulled toward the published values). `before` = the card's own predictions against what was measured, `after` = the fitted model on the same tiles, `check` = the fitted model on tiles left out of the fit (four-fold, the honest figure), each `{median, worst, count}`; `better` = `check` beats the card; `per_tile` and `notes` say where it is still off. `save=true` keeps it for `printer_id`, and every preview, export and new card uses it from then on, but only when `better` and the card's filaments are the ones loaded now. Not a model state |
| `forget_mixing_calibration` | `printer_id=""` | Stop using the calibration kept for `printer_id`: previews, exports and cards go back to the published mixing model |
| `undo` / `redo` / `revert` | — | Move between states; back to the file as loaded |

### Saving

| Tool | Arguments | Does |
|---|---|---|
| `export_model` | `path`, `format`, `scale_unit="mm"`, `align_origin=true`, `parts=false` | stl, 3mf (keeps filament colours), obj, obj_colours (one OBJ with a colour on each point, for Bambu Studio and Creality Print), obj_quads, glb, gltf, ply, off. An empty format comes from the extension. `parts` (3MF only): each part its own object. Parts that `lay_out_parts` spread over several plates, and that are still there, are saved one 3MF per plate beside `path` (`<name> - plate 1 of N.3mf`...), listed in `result.plates`; moved since, they are saved in one file with `result.plates_note` |
| `list_parts` | `scale_unit="mm"` | The model's parts in order (pieces grouped where they touch): each one's `size_mm` and box `corners`, and `key` for `export_by_printer`. Changes nothing |
| `export_by_printer` | `path`, `printers`, `key=""`, `scale_unit="mm"`, `align_origin=true` | One file per printer beside `path`, named `<model> - <printer> (N parts)`: `printers` is one printer id per part in `list_parts` order. A filament printer gets a 3MF (each part its own object, filament colours kept), a resin printer an STL (one colour). A part bigger than its printer's plate, even turned, is still saved and named in `notes`. Refused when `key` no longer matches the parts |
| `export_mixed_3mf` | `path`, `printer_id=""`, `layer_mm=0`, `first_layer_mm=0`, `backing="auto"`, `scale_unit="mm"` | The painted model as a 3MF that prints its colours **mixed by alternating layers**, with the recipes `mix_preview` shows: each mixed colour is cut at the layer boundaries and every band painted with its tool, for Bambu Studio, Orca Slicer and Creality Print. Filament *k* in the file is tool *k* of `printer_id` (empty = five tools: cyan, magenta, yellow, white, black). `layer_mm` 0 = 0.12 mm (0.04–0.4), `first_layer_mm` 0 = 0.2 mm (0.04–0.6): the slicer must use exactly these. `backing` `auto` / `white` / `black` / `none` is the filament inside the walls (auto: white behind light colours, black behind dark). Returns the filament list, the backing and why, faces before and after, the cost `stats` and `slicer_steps`, the settings the person must make in the slicer; the same steps go into a `-how-to-print.txt` beside the file. `notes` say what will not print as asked (mixed colour on flat faces shows one filament; a model too thin for its recipes). Changes nothing in the model |
| `export_full_colour` | `path`, `printer_id=""`, `method="mixed"`, `layer_mm=0`, `first_layer_mm=0`, `backing="auto"`, `scale_unit="mm"`, `segment_mm=0`, `colour_skin_mm=0`, `backing_skin_mm=0` | Save a full-colour model (`make_full_colour` first). `mixed`: a 3MF that Bambu Studio 2.9.2 or later opens with its own mixed filaments: filament *k* is tool *k* of the printer, then one mixed filament per mix. Open it on its own, on an empty plate, or Bambu Studio drops the mixes (Snapmaker Orca: File > Import, geometry only). `prusa`: the same mixes as PrusaSlicer 2.9.6 or later ColorMix extruders, printed as whole layers of each filament in turn; open it with File > Open Project. `bands`: every mix cut into layer bands, for any slicer that reads painted 3MF; the slicer must then use exactly `layer_mm` and `first_layer_mm`. `dither`: every mix cut into small patches of one filament each, scattered by ordered dithering: one layer tall and `segment_mm` long on walls (0 = 4 mm; 1 mm or more), 1 mm squares on tops and slopes within about 45 degrees of level, so flat tops mix too; same layer-height rule as `bands`. `layer_mm` 0 = 0.2 mm (mixed) or 0.12 mm (prusa, bands, dither); `first_layer_mm` 0 = 0.2 mm. `backing` `auto` / `white` / `black` / `none` / `matched`. `matched` (with `mixed` only, a printer with a white and a black tool, and a closed model): white under the light colours and black under the dark. The painted model is saved as one object of two parts: the backing most colours want, which fills the inside, and the other backing reaching `colour_skin_mm` + `backing_skin_mm` (0 = 0.8 mm each; 0.6 to 3) in under the colours that want it. The slicer's *Maximum width of a segmented region* must be `colour_skin_mm`, or the mixes fill the whole model; `slicer_steps` says so, and `skins` says how much of the surface is white and which backing is inside. Writes a `-how-to-print.txt` beside it; `slicer_steps` and `notes` say what to do in the slicer. A plain `export_model` 3MF refuses more than 32 colours and points here (the app asks in a box whether to export full colour or reduce) |
| `fur_slicer_settings` | `areas`, `scale_unit="mm"`, `slicer_id=""` | *Looking.* The slicer settings the fur needs: `rows` (key, value, label, why) in Bambu Studio / Orca names, `notes` to check by eye, and `conflict` when hair areas were made for different layers or line widths. Hair prints as made only at its own layer height, first layer and line width, with supports off and travel kept off it. `preset` says whether `export_fur_settings` can write a file for that slicer. |
| `export_fur_settings` | `path`, `slicer_id`, `printer_id`, `areas`, `scale_unit="mm"` | Write those settings as a process preset (.json) for Bambu Studio, OrcaSlicer, Creality Print or another Orca-based slicer. It inherits the slicer's own process for the printer and nozzle, read from the slicer installed on this PC, and changes only the rows above. A 3MF cannot carry them: Bambu Studio clears object settings on a 3MF that is not its own project. Tell the person: File > Import > Import Configs, then pick the preset as the process. |
| `export_fur` | `path`, `areas`, `scale_unit="mm"` | Write the same selections as `fur_preview` to multipart 3MF. Strands require manifold3d and a closed solid. Fuzzy skin writes triangle markings directly on the body. Each visible area gets a separate filament. Ordinary filament paint is retained. Full colour mixes are unsupported. Check thin tips and overhangs in the slicer. Bridge hair adds a removable wall on the same filament. Preserve scale and orientation, match both layer heights and line width, check bridge paths and cooling, and cut at the wall once cool. |
| `export_materials` | `path`, `skins=[{}]`, `inside={}`, `add_outside=false`, `scale_unit="mm"`, `align_origin=true` | Save the model as a 3MF of one object in parts, its skins and its inside, each with its filament number already set for Bambu Studio and Orca Slicer. The arguments are as in `material_preview`. The file cannot set infill, nozzle sizes, colours or interlocking, so the person needs every line of `advice`. Parts the model is too thin for are left out. The model is not changed. |
| `make_mixing_card` | `path`, `printer_id=""`, `layer_mm=0`, `first_layer_mm=0`, `backing="auto"` | A calibration card: one 10 × 10 × 12 mm tile per colour the printer's colour tools can mix, on a 1.2 mm plate in the backing, with a marker cube beside tile A1, printed with the same layer bands. Beside it a legend (`-legend.html`: rows A…, columns 1…, the predicted colour and a column to write the measured one) and `-card.json` (the predicted colours, which `read_mixing_card` and `fit_mixing_calibration` read once the card is measured). A card made while a calibration applies predicts with it. Refused if it does not fit the printer's plate. Needs no model |
| `export_stl` | `path`, `scale_unit`, `align_origin` | Print-ready binary STL |
| `export_textures` | `folder` | Every texture map as PNG, plus a UV guide |
| `open_in_slicer` | `slicer_id`, `scale_unit="mm"`, `align_origin=true` | Save a copy (3MF with filament colours for a filament slicer, STL for resin) and start that slicer with it. A full-colour paint is saved for mixing (Bambu Studio mixed filaments, PrusaSlicer ColorMix, layer bands for the others), with the slicer steps in `full_colour`. Starts a program on the person's PC |
| `make_model_pack` | `folder`, `model_files`, `web_preview`, `zip`, `name=""` | A "model pack" folder (`name` replaces the model's file name for the folder and every file in it): GLB, OBJ, 3MF, STL, a web 3D preview, an index page, a zip. The pictures and turntable videos come from the app's Model pack card, because the app's 3D view draws them. The background picture and logo set with `set_pack_branding` go into its `brand/` folder and onto its pages |
| `pack_branding` | — | The background picture and logo every model pack uses (kept between runs until changed): names, sizes, and the logo's corner, size and opacity |
| `set_pack_branding` | `background_path=""`, `logo_path=""`, `logo_corner=""`, `logo_size=0`, `logo_opacity=0` | Set them, for every pack from now on. The background is drawn behind the model instead of a plain colour; the logo goes small in a corner (`top-left`, `top-right`, `bottom-left`, `bottom-right`; default bottom-right), `logo_size` 0.04–0.35 of the picture's shorter side (default 0.12), `logo_opacity` 0.1–1 (default 0.6). Empty fields keep what is set |
| `clear_pack_branding` | `what="both"` | Stop using the background picture, the logo, or both |
| `export_report` | `path` | Diagnostics and history as JSON |
| `export_checkup` | `path`, `printer_id=""`, `scale_unit="mm"`, `material`, `infill_percent`, `price_per_kg`, `price_per_litre`, `holds`, `currency` | A checkup report for a person: an HTML page with two pictures of the model inside it (JSON when `path` ends in .json), with size, volume, mesh health, how it stands and what needs supports, and with `printer_id` whether it fits and prints there and the material, cost and time. A part that cannot be measured says why |

### A whole folder

| Tool | Arguments | Does |
|---|---|---|
| `batch_fix_folder` | `folder`, `subfolders=false`, `fix_small_triangles=true`, `strict_watertight=true`, `reduce="none"` / `"percent"` / `"faces"`, `reduce_value`, `quads=false`, `format="same"` | Starts fixing every model in the folder in the background, each in its own process, saved beside its original as `name-GS-date-time-fixed`. Returns at once; the open model is not touched |
| `batch_status` | — | State, how many are done, the current model and step, each result, time left, and the CSV report's path at the end |
| `batch_control` | `action` = pause / resume / stop | Pause suspends the current model mid-step; stop ends it at once without saving it |

## Drawn cuts and the fit test strip

`preview_cuts`, `cuts_savings`, `check_motion` and `make_cuts` take the same `cuts`: a list of at most 24,
each a dict. The assistant is told these rules in the tools' own descriptions: **the person decides where to
cut and which joint each cut has**; show them `preview_cuts` and let them agree before `make_cuts`; and do
not choose cuts from the printer's size (that is `cut_to_fit`, which has no joints). `suggest_cuts` gives cuts to
start from, which the person keeps, changes or drops. The window's *Draw cuts*
turns a line drawn across a limb into a cut with its view of the model; an assistant has no view, so it gives
a cut as a point and a direction.

| Field | Meaning |
|---|---|
| `id` | Text, different for every cut (default `"c1"`, `"c2"`…); `check_motion` names a cut by it |
| `name` | Up to 40 characters, used in messages (default `"Cut 1"`…) |
| `normal` | `[x, y, z]`, the way the plane faces (model space, Z up). The part on that side is the one that moves away |
| `at` | `[x, y, z]`, a point on the plane, in the model's own units (`scale_unit`) |
| `scope` | `"limb"` (default): only the limb the plane crosses nearest `at`. `"all"`: everywhere the plane crosses the model. A ball or posable ball needs `"limb"` |
| `loop` | Optional: a curved cut instead of a flat one (see [Curved cuts](#curved-cuts)). 4 to 60 points `[x, y, z]` on the model's surface, in order once round the limb, the first not repeated. Leave out `normal`, `at` and `scope` with it |
| `joint` | `{"mode": "auto", "kind": K}` with K `"none"`, `"tab"`, `"pin"`, `"dowel"`, `"snap"`, `"ball"` or `"posable"` (add `"fit": "hold"` (Poseable, the default) or `"free"`), joints placed by Meshwright; or `{"mode": "hand", "items": [...]}`, up to 24 joints placed one by one (an empty list is no joint) |

A hand-placed joint is `{"id", "kind", "u", "v", "angle_deg", "width_mm", "thick_mm", "diameter_mm", "depth_mm",
"clearance_mm", "ridge", "flip"}`. `u` and `v` are millimetres from `at` along the `frame` that `preview_cuts`
returns. A size left at 0 is worked out for the place, and `preview_cuts` says how large each can be (`limits`).
`clearance_mm` is the room each side (0 to 1; 0 to 0.6 for a posable ball); leave it out to use the one kept for
the printer with a fit test strip, else the usual one. `flip` puts the peg on the part that moves away instead
of the one that stays (on Auto, Meshwright picks the side with room for the hole, and says so in `flip`). A posable item takes only `u`, `v`, `diameter_mm`, `clearance_mm`, `fit`, `flip` (null or
left out: the engine picks the side that tilts further) and `placed`. A ball or posable ball must be the only
joint on its cut. `printer_id` gives the joints the printer's kind (filament or resin), finest line and
remembered clearances; its size is never used.

### Curved cuts

A cut with a `loop` follows a shoulder or the edge of a collar. Each point is moved onto the model's surface, and one
smooth face goes through them all; both parts get the same face. Put the points closer together where the line
bends. `preview_cuts` returns what it worked out from the loop: `frame.n`, the way the two parts pull apart, facing
the smaller part, and `frame.origin`, the middle of the face, which `u` and `v` of a hand-placed joint are measured
from. Joints stand along `frame.n`, each on a small flat pad in the curved face (its `at`).

- The joints are `"none"`, `"tab"`, `"pin"`, `"dowel"` and `"snap"`. A ball or posable ball needs a flat cut.
- Curved and straight cuts go together in one `cuts` list, and one `undo` takes all of them back.
- Refused, with what to change: points too few, too close together or off the model; a loop that folds back on itself
  or does not go round anything; a part still joined elsewhere or that cannot be pulled straight out; a model that is
  open at the cut; two cuts that cross.
- Letters (`labels`) are left off curved cuts.

### Saved cuts

`save_cuts` keeps cuts for another day or another model, and `open_cuts` places them on the model open now. It returns
`cuts` to pass to `preview_cuts`, `notes` in plain words, `saved_on` (the model they were drawn on) and `fit`: `"same"`
(exactly where they were, also on a model that was moved or repaired), `"scaled"` (the same shape, `scale` times as
large: cuts and hand-placed joints are resized, clearances are not) or `"other"` (another shape: each cut is at the
same share of the width, depth and height, so show the person every one). `use` is false on a cut the person had left
unticked. The file is open: `{"format": "meshwright-cuts", "version": 1, "unit": "mm", "model": {"name", "min", "max"},
"cuts": [...]}`, with the fields above, every length in millimetres.

### Making them

A usual run: `preview_cuts`, show the person what it says (the problems are in plain words, each with what to
change), change the cuts until they agree, `cuts_savings` if they want to know what the cuts save,
`check_motion` for each posable ball, then `make_cuts` with the same `cuts` and `printer_id`. One `undo` takes
all of it back. Nothing has been test-printed, so how well a joint holds depends on the printer and the
material, and the assistant is told not to promise a hold or a click.

The **fit test strip** finds the gap a printer needs for a joint. `fit_strip` makes the STL and returns its
path; it does not open it, so the assistant tells the person where the file is. After printing and trying it,
the person says which number fitted best, and only then `fit_strip_answer` keeps it, for that printer and that
kind of joint, in this PC's settings. `fit_strip_current` shows what is in use. Later drawn cuts for that
printer (`preview_cuts`, `make_cuts`) use it unless a clearance is given, and so do `cut_plane` and
`split_figure`, for the printer last used with `check_printer`.

## Several models

The server can hold several models at once, each with its own undo history, much as the window's tabs do.
It keeps its own set: it is a separate program from the Meshwright window and never sees the models open
there.

- Every tool works on the **active** model, and every result about a model says which one
  (`model_id`, `model_name`).
- `open_model` opens another model and makes it active. A file that is already open (with the same
  `keep`) is made active instead of being opened twice (`focused_existing: true`). A model that has not
  been changed at all since it was opened is replaced rather than kept beside it, and the result names
  it (`replaced`).
- `load_model` and `load_demo` keep their old meaning: they replace the active model and its history.
- `use_model` switches; `close_model` closes one (the active one by default), and the next open model
  becomes active.
- Models not in use may be put away on disk to save memory, as the window does with tabs; they come back
  when used, with their undo history. `list_models` shows which ones are (`on_disk`).
- Heavy steps (repair, retopology, colour reduction and the like) run one at a time and first make room
  by putting other models away if memory is short.

## Prompts

Clients that show MCP prompts (Claude Desktop's **+** menu, `/` in Claude Code) offer two ready-made jobs:
**Get a model ready to print** (`path`, `printer`, `height_mm`) and **Make a model pack for a website**
(`path`, `folder`).

## Resource

`meshwright://report` — the current diagnostics and operation history as JSON.

## Result shape

Every tool but `snapshot` returns JSON. The binary mesh preview and texture pixels are stripped, so a
result stays a few kilobytes even for a model of millions of faces. `snapshot` returns the PNG as an image
plus a short JSON note.

```jsonc
{
  "success": true,
  "state_id": 2,
  "operation": "repair",
  "analysis": {
    "stats": { "face_count": 44962, "is_watertight": true, "body_count": 23, "...": "..." },
    "issues": [ { "id": "slivers", "severity": "info", "title": "Sliver triangles",
                  "detail": "...", "count": 186 } ],
    "score": 94,
    "verdict": "Printable, minor cleanup available"
  },
  "can_undo": true,
  "can_redo": false,
  "model_id": "t1",
  "model_name": "dragon.stl",
  "log": ["[info] Stage 1: ...", "[ok] State #2 (repair): ..."]
}
```

The `log` array is the same step-by-step trace the desktop console shows — useful for explaining to a
person what actually happened. A mistake comes back as `{"success": false, "error": "..."}` in plain words.

## Long steps

Repair or retopology of a model with millions of faces takes minutes. While a tool runs the server sends a
progress notification every five seconds ("Repairing… (45 s, expected about 2 minutes)"), which keeps
clients from giving up on it and lets them show what is happening.

## Safety

A destructive result is refused rather than committed:

```jsonc
{
  "success": false,
  "rejected": true,
  "reason": "critical problems would increase from 0 to 2",
  "would_be": { "verdict": "Repair required", "score": 21 },
  "state_id": 1
}
```

Pass `force=true` to apply it anyway — deliberately, never by accident. Nothing is destroyed either way:
`undo` returns to the previous state.

## Notes

- One server can hold several models (see [Several models](#several-models)). `load_model` replaces the
  active model and resets its history; `open_model` keeps the others.
- Paths are validated: the file must exist, have a supported extension and be under 2 GB.
  Output paths must be in an existing folder.
- Undo history is kept for the life of the server (up to 30 states per model). For large models, older
  steps and models put away are kept in one temporary folder, `%TEMP%\meshwright-mcp-…`, which is deleted
  when the server ends; one left behind by a server that was killed is deleted by a later start once it is
  over a day old. The server writes no crash-recovery snapshots: the source file is never changed, so an
  assistant can always start again.
