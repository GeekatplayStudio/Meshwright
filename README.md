<div align="center">

<img src="docs/images/icon.png" width="110" alt="Meshwright">

# Meshwright™ Studio

### Know why your model won't print. Fix it. Prove it.

**Mesh analysis, repair, texturing and STL preparation for 3D printing**
by [Geekatplay Studio](https://www.geekatplay.com) · Vladimir Chopine

[![Version](https://img.shields.io/badge/version-2.32.1-6ea8fe.svg)](CHANGELOG.md)
[![License](https://img.shields.io/badge/license-MIT-d9a441.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776ab.svg)](https://python.org)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-6ea8fe.svg)](#quick-start)
[![Tests](https://img.shields.io/badge/tests-automated%20suite-4cc38a.svg)](tests/)
[![MCP](https://img.shields.io/badge/MCP-ready-b06bd0.svg)](docs/MCP.md)

[**☕ Support development**](https://geekatplay.gumroad.com/coffee) · [**▶ YouTube: @geekatplay**](https://www.youtube.com/@geekatplay) · [**@geekatplay-ru**](https://www.youtube.com/@geekatplay-ru) · [**Install**](docs/INSTALL.md) · [Quick start](#quick-start) · [Features](#what-it-does) · [Docs](docs/) · [ComfyUI nodes](#comfyui-nodes) · [MCP server](docs/MCP.md) · [Troubleshooting](#troubleshooting)

</div>

---

Most "mesh repair" tools give you a spinner and a green tick. Meshwright tells you **what is wrong, exactly where it is on the model, what it did about it, and what the result actually measures** — and it never silently throws your work away.

<div align="center">
<img src="docs/images/06-pbr.png" width="900" alt="A 4.8-million-triangle textured creature in Meshwright">
<br><em>A 4,790,622-triangle AI-generated creature with its texture. It opens in under a minute; the viewport draws a simplified copy so it appears immediately, while every measurement, repair and export uses all of it.</em>
</div>

**From Meshwright to Meshwright Studio.** It began as a personal project in late 2024, became Meshwright in January 2026 and was released here in August 2026. With cutting, colour, hollowing, plinths and print preparation added since, it is now Meshwright™ Studio. [The full story](docs/USER_GUIDE.md#about-meshwright-studio).

---

## Why Meshwright

| | Typical repair tool | **Meshwright** |
|---|---|---|
| Diagnosis | "Mesh has errors" | 12 named checks, each with counts **and a clickable location on the model** |
| Repair | One black box | 6 measured stages — each kept **only if it provably helped** |
| Result | "Done ✓" | Before → after table, verified by a **fresh re-analysis** of the repaired mesh |
| Textures | Dropped on import | UVs and PBR maps **survive repair and reduction**, and go back out with the model |
| Dense models | Freezes, or crashes | Viewport draws a simplified copy; **native crashes are contained, never fatal** |
| Mistakes | Overwrites your model | Numbered states, **Ctrl+Z / Ctrl+Y**, explicit revert |
| Crash | Work lost | Every change saved in the background; **every tab comes back on the next start**, with its undo history |
| Reduction | One decimation slider | **QuadriFlow smart retopology**, uniform remesh, or quadric collapse — with measured surface deviation |
| Export | "Here is your STL" | Seven formats, and it **says when the file is not a solid** — the shell that slices with no infill |
| AI-generated rings | An oval nobody can wear | **Measured and corrected to a real finger size**, comfort-fit bore, edges softened |
| Multi-part models | One lump, one set of operations | **Right-click any piece** — move it, thin it, fuse it, **weld a loose detail on**, drop it, on its own |
| Too tall, or wobbly | Cut it in another program, lose the colours | **Cut with a plane** into closed parts, with pins, dowels, snap pins or a ball joint so they fit back one way and matching letters on both faces, **draw cuts** across limbs, straight or curved, with a joint for each (a locking tab, pins, a posable ball that tilts, and more), see what they save in supports, and print a **fit test strip** to find the gap your printer needs, **split a figure** into head, arms, legs and body in one go, or **cut a flat bottom** with its contact area shown; texture and colours kept |
| Too big for the printer | Work out the cuts by hand, arrange the parts yourself | **Cut to fit** your printer in the fewest parts, **lay them out on the plate**, save each part as its own object in the 3MF |
| Scene files | Floor and walls welded to your model | **Lists what is in the file and lets you pick**, grouped by your own Blender collections |
| A base and a name | Model one in another program and glue it on | **Plinth**: round, rectangle or the model's outline, with its **name raised or engraved** on its top or its front side, one solid with the model |
| Resin used | A solid figure, full of resin | **Hollow** to a measured wall, with drain holes and plugs, and the millilitres saved shown first |
| Which way up? | Turn it, slice, count the supports, repeat | **Show overhangs** colours what needs supports; **Find the best ways up** tries about 160 and offers the best with their numbers, one Undo away |
| Problems on opening | You find them in the slicer, or in the failed print | **An alert as the model opens**: *3 open holes and an uneven base found*, with **Fix it** one click away (repair, and a sliver off a base that only touches the plate) |
| Proof for a customer | Screenshots and notes | **Checkup report**: one web page with pictures, size, every problem in words, how it stands, and cost and time on your printer, to keep, send or print to PDF |
| Will it print? | You find out after six hours | **Checked against your actual printer** — over 230 machines, resin and filament, plus your own — before you slice |
| Getting it ready | A dozen buttons in the right order | **Make printable**: repair, size, walls, which way up, a flat base, cut to fit, hollow (each if you tick it), colours, print check, cost and open in your slicer (if you tick it) in one go, each step reported and undoable |
| Colour from few spools | One filament per colour | **Full colour**: every colour of the model mixed from C, M, Y, white and black, exported as Bambu Studio mixed filaments, layer bands or dithered patches (flat tops mixed too) |
| Fur, hair, spikes | Model every strand by hand | **Paint fur on**: bumps, porcupine spikes, bristles, bridge hair or fuzzy skin, each area its own colour and spool, previewed on the model and saved as one 3MF |
| Several materials in one part | Cut a core out in another program | **Skins and inside**: a soft skin on a hard inside, several skins, or a coat added on the outside, saved as one 3MF with a filament for each |
| Cost and time | Slice it to find out | **Grams, money and hours before you slice**, honest about how far off they may be |
| Opening a file | A row of identical Windows icons | Meshwright's **own browser, with a picture of every model** and its triangle count |
| From ComfyUI | Save, find the file, open it | **Meshwright's own nodes** repair, size, colour and check the model [inside the workflow](#comfyui-nodes), **Send to Meshwright 📤** opens it here, or **watch a folder** and every new model opens by itself |
| Automation | GUI only | **MCP server** + Python API on the identical engine |

---

## Quick start

**You need Windows 10 or 11 (64-bit) and an internet connection — nothing else.** No Python, no
programming, no administrator account.

**Easiest — the Windows installer.** Download **`Meshwright-Setup-2.24.0.exe`** from the
[**download page**](https://github.com/GeekatplayStudio/Meshwright/releases/latest), double-click
it, and click **Next → Next → Install → Finish**. If Windows says *"Windows protected your PC"*,
click **More info → Run anyway**.

**Or from the ZIP** (always the newest code):

1. Green **`<> Code`** button above → **Download ZIP**.
2. Right-click the ZIP → **Extract All…** → type `C:\Meshwright` → **Extract**.
   *(Do not run it from inside the ZIP.)*
3. Open the folder and double-click **`install.bat`**. It checks your computer, installs anything
   Windows is missing, downloads its own private copy of Python, and finishes by running
   Meshwright's own self-test — so when it says **INSTALLATION COMPLETE**, it has proved it works.
4. Start Meshwright from the **Meshwright** icon it puts on your desktop.

📖 **[The step-by-step install guide](docs/INSTALL.md)** describes every screen, and has a fix for
every message the installer can show.

No model to hand? Press **Load demo model** on the empty screen — a small broken test object is
built in memory, nothing is downloaded and nothing is written to disk.

<div align="center">
<img src="docs/images/01-empty.png" width="860" alt="Meshwright on first run">
</div>

### What install.bat does

1. **Checks the computer** — 64-bit Windows 10/11, free space, a sensible folder (not inside the ZIP,
   not a path too long for Windows), the internet connection, and the three Microsoft components
   Meshwright relies on. The **Visual C++ Runtime** and **Edge WebView2** are installed for you if
   missing (only installers carrying Microsoft's signature are run); anything you must fix yourself
   is explained before a single file changes.
2. **Gets Python** — the official Python 3.12 from the Python Software Foundation, unpacked into
   `.python` inside the Meshwright folder and checked against a pinned SHA-256. No installer, no
   `PATH`, no registry, and any Python you already have is left alone. (`-SystemPython` uses yours
   instead.)
3. **Installs the packages** into an isolated `.venv`. The heavier mesh engines go in **one at a
   time**, so one without a build for your machine is skipped instead of failing the install.
4. **Proves it works** — the same 21-step self-test the Windows installer is built with: it loads,
   repairs, retopologises, unwraps, exports and checks a model against two printers.
5. **Adds shortcuts** to the desktop and Start menu, and offers to start Meshwright.

Move or rename the folder afterwards and `start.bat` notices and repairs it. Developers:

```bash
git clone https://github.com/GeekatplayStudio/Meshwright.git
cd Meshwright
install.bat          # or:  .\install.ps1          (-Check reports, changes nothing)
start.bat            # or:  .\start.ps1
```

---

## What it does

The features below follow the panel, top to bottom, in the order the work is usually done.

| Step | Features |
|---|---|
| **[Open](#open)** | [Open a file and see what it is](#open-a-file-and-see-what-it-is) · [Open only the parts you want](#open-only-the-parts-you-want) · [Tabs](#tabs--several-models-open-at-once) · [Viewport detail](#viewport-detail--big-models-appear-straight-away) |
| **[Inspect](#inspect)** | [Diagnose](#diagnose--12-checks-every-one-locatable) |
| **[Fix and shape](#fix-and-shape)** | [Repair](#repair--six-stages-each-one-measured) · [Fix scale](#fix-scale--models-made-in-centimetres-metres-or-inches) · [Simplify](#simplify--smart-retopology-down-to-low-poly) · [Separate pieces](#separate-pieces) · [Right-click a piece and work on that piece](#right-click-a-piece-and-work-on-that-piece) |
| **[Surface and colour](#surface-and-colour)** | [Textures and PBR](#textures-and-pbr--they-survive-the-trip) · [Colour printing](#colour-printing--your-model-in-four-spools-or-seven) · [Fur and hair](#fur-and-hair) |
| **[Before you print](#before-you-print)** | [Print check](#print-check--will-it-actually-print) · [Pick the right filament](#filament-and-resin-guide) · [Make printable](#make-printable--every-step-in-one-go) · [Cost and time](#cost-and-time--before-you-slice) · [Wall thickness](#wall-thickness--thick-enough-for-the-nozzle) · [Rings for wax casting](#rings-for-wax-casting) |
| **[Export and share](#export-and-share)** | [Export](#export) · [Model pack](#model-pack--ready-for-your-website) · [Batch fix](#batch-fix--a-whole-folder-at-once) |
| **[Peace of mind](#peace-of-mind)** | [Nothing is ever lost](#nothing-is-ever-lost) · [Always know what it is doing](#always-know-what-it-is-doing) · [Someone to wait with](#someone-to-wait-with) · [See what it costs your computer](#see-what-it-costs-your-computer) · [Keeps itself up to date](#keeps-itself-up-to-date) |

### Open

*Open a model, or several, and see what is in it.*

#### Open a file and see what it is

Windows draws 3D thumbnails through Microsoft's 3D Viewer, which is no longer part of Windows 11 — so the standard Open dialog shows a row of identical blank icons and a filename to guess from. **Open model** therefore opens Meshwright's own browser instead: highlight a file and it draws the model, and reports the format, size, triangle count, dimensions, whether it carries textures, and roughly how long it will take to open. Pictures fill in beside the rows, so a folder can be read at a glance.

Once you have opened something, **Open model** starts on your **History**: the models you worked on recently and the files you saved from Meshwright, each as a card with a picture taken from the 3D view, its folder, when you last used it and its size. Saved files also say their format and which model they came from. One click opens a card; × forgets it without touching the file. A file that has been moved or deleted is dimmed and marked *Moved or deleted* rather than causing an error.

Nothing is loaded to make a picture — each file is sampled and lit, so a 249 MB five-million-face STL is drawn in about 0.7 s and a 67 MB GLB in about 0.2 s, against the 7.7 s that opening that GLB actually takes. The Windows dialog is still one click away, and drag-and-drop is unchanged.

#### Open only the parts you want

A file often holds more than the model. A Blender project lit for rendering brings its studio floor, its reflection cards and the rig's controller widgets; a scene exported to GLB brings whatever else was in it. Meshwright used to weld all of it into one mesh, and afterwards there was no separating it again — in one real project the "model" measured 200 × 200 units because a one-face ground plane was fused to a robot that is 5.4 × 2 × 10.

Open such a file now and Meshwright lists what is inside first, grouped by the collections you made:

```
01 • Torso and central mechanisms         15/15
02 • Head, eyes and articulated jaw       15/15
03 • Left limbs — independent             36/36
04 • Right limbs — mirrored geometry      36/36
06 • Controller shapes (hidden in render)  0/3   ← dropped automatically
90 • Studio and cameras                    3/3   ← one click and the floor is gone
```

Only what you keep is welded; everything else stays in the file, untouched. A file holding a single object is opened as before, with nothing asked.

Listing is deliberately cheap, which is what makes asking practical: a Blender project is read in seconds where exporting it takes minutes, and a glTF is read from its own JSON header, so a 426 MB file is listed without touching the 426 MB.

**Nothing is guessed at.** Objects the file itself marks as not-for-render start unticked — a rig's controller widgets say so in the file. Everything else starts ticked, because the project that prompted this names its ground plane *"Studio ground • excluded from model validation"* and carries no flag at all to say so, while a genuine floor tile in a printed diorama would look identical to any rule clever enough to catch it. The grouping does that work instead.

#### Tabs — several models open at once

Each model you open gets a **tab** along the top of the 3D view, so you can compare two versions, fix one while another is being simplified, or keep a reference model to hand. Open, drag a file in, or press <kbd>Ctrl</kbd>+<kbd>O</kbd> and the model opens in a new tab — unless the tab on screen is still exactly as it was opened, in which case the new model takes its place. Opening a file that is already open just brings its tab to the front. **New** (<kbd>Ctrl</kbd>+<kbd>N</kbd>) and the **+** at the end of the strip always open a new tab; cancel the Open dialog and no empty tab is left behind.

- **Each tab remembers its own view**: the camera, shading, detail, selected pieces, the colour and texture panels, and the last print check. Undo and redo belong to each model.
- **Work carries on in the background.** Start a Repair on one model and switch to another: the Repair finishes on its own model, never on the one you are looking at. A message says so, and the tab gets a small mark until you look at it. Heavy work runs one job at a time; anything started while another is running waits its turn and says *Queued*.
- **A dot on the tab** means the model has changed since it was opened. Closing it asks first — × on the tab, <kbd>Ctrl</kbd>+<kbd>W</kbd>, or a middle-click on the tab.
- **Hover a tab** for its full file name, triangle count and how much memory it holds. Models you have not looked at for a while are put away on disk to save memory (a small arrow on the tab) and come back when you click them.
- **Drag tabs** to put them in the order you like. With more tabs than fit, the strip scrolls, with arrows at its ends.
- There is no limit on how many models you open; the **Resources** panel shows how much memory all of them take together.

While a model pack is being made or a batch fix has the view, the tabs pause until it has finished.

**Your tabs come back next time.** Close Meshwright with models open and the next start opens the same tabs, in the same order, with the one you were looking at on screen. Each model comes back exactly as you left it: colours, paint, UVs, textures and the whole undo history. The same happens after an update, and after Meshwright stops unexpectedly; then a message says so, and the × on a tab closes any model you no longer need. Closing a tab yourself deletes its saved copy; only open tabs are kept.

#### Viewport detail — big models appear straight away

A model with millions of triangles takes a while to draw, so Meshwright shows a simplified copy and says so. Drag the **Detail** slider up for the full mesh, or down to spin it more freely.

<div align="center">
<img src="docs/images/05-detail-lod.png" width="900" alt="Viewport detail notice on a dense model">
<br><em>2,964,400 triangles drawn as 899,999 so it appears immediately — and it tells you, rather than quietly showing you something else.</em>
</div>

This is the picture only. The diagnostics, Repair, Simplify and every export always use every triangle in the model — the number in the Measurements card is the real one.

Moving pieces, resizing, turning and laying out do not change a single face, so Meshwright does not work the model out again from scratch: it keeps what it knows about the faces (the pieces, the holes, the edges) and moves the simplified copy it is already drawing. On a 1.3-million-triangle model a move takes about a second.

### Inspect

*Find out what is wrong, and where.*

#### Diagnose — 12 checks, every one locatable

Open holes · boundary edges · non-manifold edges · faces turned the wrong way (counted and shown) · inside-out models and inside-out pieces · degenerate triangles · duplicate faces · duplicate vertices · unused vertices · sliver triangles · separate shells · unusual scale — plus volume, surface area, genus and bounding size.

<div align="center">
<img src="docs/images/02-diagnostics.png" width="900" alt="Diagnostics panel with a readiness score and located issues">
<br><em>Every issue named, counted and graded — with a 0–100 readiness score that tells you at a glance whether the model is ready to slice.</em>
</div>

Click any issue and Meshwright flies the camera to it and marks the exact spots in cyan, with a translucent sphere so even a single bad triangle on a huge model is findable.

<div align="center">
<img src="docs/images/03-locate.png" width="860" alt="Clicking an issue highlights it on the model">
<br><em>Not just counted — located.</em>
</div>

### Fix and shape

*Repair it, size it, lighten it, sort out its pieces.*

#### Repair — six stages, each one measured

```
Cleanup → Orientation → Hole filling → MeshFix → MeshLab → Manifold3D → Voxel remesh
```

A stage is only recorded as a fix if the diagnostics actually changed. The pipeline repeats until the mesh stops changing, then **re-analyses the result from scratch** — the report you see is measured on the repaired mesh, never predicted.

<div align="center">
<img src="docs/images/04-repaired.png" width="900" alt="Repair report showing what changed">
<br><em>"What was fixed" plus a before → after table. If anything remains, it says so.</em>
</div>

#### Fix scale — models made in centimetres, metres or inches

No model file says what its numbers mean, so a model made in centimetres opens ten times too small and one made in metres a thousand times. The **Fix scale** card shows the size now, offers *Made in centimetres (×10)*, *Made in metres (×1000)*, *Made in inches (×25.4)* or *10 times too large (÷10)*… with the size it will become, and fixes it in one undoable step — colours and textures untouched. When a model opens at a size that cannot be millimetres, the card opens by itself and suggests the likely unit.

#### Simplify — smart retopology down to low-poly

The **Simplify** card lowers the polygon count (not to be confused with *Reduce colours*, which is
colour printing). Three engines, one absolute face target, presets from **500** to **50k**:

- **Smart retopo** — [QuadriFlow](https://github.com/hjwdzh/QuadriFlow), the quad remesher used inside Blender. Rebuilds the surface as clean, evenly sized, curvature-aligned quads. Best for sculpts, scans and true low-poly.
- **Decimate** — quadric edge collapse. Sharpest; keeps hard edges.
- **Uniform** — isotropic remesh to equal-size triangles, then collapse. Best for noisy scans.

Every reduction reports how far the result strays from the original, in millimetres and as a percentage of model size. No guessing.
It is measured both ways, so detail that melted away counts too: thin fingers, claws and sharp edges
that a low-poly shell glosses over. When that is most of the gap, the result says **Detail was lost**
and suggests a higher face count. Smart retopo builds up to three quad layouts side by side and keeps
the one closest to your model.

**Quads.** Meshwright holds every model as triangles, because that is what a printer needs, so
each quad Smart retopo builds is split in two. To get them back for Blender, ZBrush or Maya, export
as **OBJ — quads**: triangles are joined again wherever two of them make a flat, square-cornered
face. After Smart retopo that is nearly all of them; on any other mesh it joins what honestly makes
a quad and leaves the rest as triangles, and the log says how many of each were written. Nothing is
moved — this is not a remesh. Only OBJ can hold quads; STL, 3MF and glTF are triangles by definition.

**Re-bake the texture.** A reduction keeps a texture by carrying the old texture coordinates onto
the new faces. That is exact for a light reduction and smears on a heavy one, where one large new
face covers several islands of the old layout. Tick **Re-bake the texture** and the reduced model is
given a fresh layout of its own, and a new texture is painted for it pixel by pixel from the detailed
model. Colour, roughness, metallic and occlusion maps are baked, and so is a **normal map made from
the shape**: at every pixel it records which way the detailed surface faced, so light falls on the few
large faces of the reduced model as it fell on the many small ones, in the 3D view, in a game engine
or on a web page. A normal map the detailed model already had is baked into it as well. A model with
no texture at all gets the normal map alone (2048 × 2048), and one with colours but no texture gets
its colours painted into a colour map, so a saved file keeps them. A GLB saved afterwards carries the
map and the surface normals it was baked against (without them a viewer draws the model faceted). The
log says how far, on average, the map leans the light. It adds under a minute on a five-million face
model (about seven seconds for a 40,000-face AI model reduced to 4,000), and Undo brings the old
texture back with the old model.

On an AI-made model reduced from 40,000 to 4,000 faces, the light model lit with its map is within
0.6° of the detailed one on average (1.3° for 95 % of the surface), against 8.5° without it. Where one
face of the new layout meets the next a pixel can be read in its neighbour's frame; about one point in
three hundred is lit a little worse there than with no map. Blender works out a map's directions in its
own way: rendered there, the saved GLB is within 1.9° on average, against 6.3° without the map.

> Remeshers can open holes on topologically complex shapes. Meshwright checks the result of every piece and repairs it with MeshFix — or falls back to a different engine — so a reduction never hands back a worse mesh than it was given. QuadriFlow itself runs in a child process on a two-minute budget: it is native code that can abort or stall unpredictably, and neither should ever take your session with it.

#### Separate pieces

Click a disconnected piece in the viewport to select it. **Shift-click** adds or removes pieces from the selection; clicking empty space clears it. Selected pieces turn red and stay synchronized with the list. Use **Remove selected** to delete them, or **Weld selected** to attach a loose detail to the piece it belongs to. Dragging still orbits the model.

Multi-part models are split, colour-coded and listed with triangle counts and sizes. Tick the ones you don't want — they turn red in the viewport — then remove them. Select all with <kbd>Ctrl</kbd>+<kbd>A</kbd>.

<div align="center">
<img src="docs/images/12-pieces.png" width="900" alt="Separate pieces colour-coded and selectable">
</div>

#### Right-click a piece and work on that piece

Multi-part models rarely want the same treatment everywhere. Right-click any piece in the viewport and the menu is built around what is under the cursor — and says which pieces it will act on before you choose anything.

| | |
|---|---|
| **Move…** | A drag handle on the selection. Shift a piece clear of the body, space parts across the plate, release to commit. Escape cancels. |
| **Simplify** | Keep 50%, 25% or 10% of the polygons — of *those pieces only*. A chunky base thins down while the figure above it keeps every triangle. |
| **Merge into one solid** | A boolean union, not a concatenation: two overlapping halves become one watertight body a slicer can fill. Pieces that do not touch say so rather than pretending to join. |
| **Weld together…** | For a detail that only *looks* attached — an ear or a sword tip a hair away from the body, which would fall off the print. A small solid bridge, like a spot of hot glue, where the two come closest: a little thicker than your printer can print (1.2 mm on a 0.4 mm nozzle), one to three spots, bridging the gap or moving the detail up first. It takes its texture and colours from the surfaces it joins, a closed model stays closed, and nothing else changes. Also **Weld selected** next to Remove selected. |
| **Keep only these** / **Remove** | Isolate the parts you want, or drop the ones you don't. |

Right-clicking a piece that is not selected selects it first. Shift-right-click adds to the selection, the same as shift-click — and **Alt+drag rubber-bands a box** over the viewport to catch everything inside it at once, which is what makes a model that split into three hundred pieces workable at all. Everything stays in step with the Separate pieces panel, and every action is a numbered state you can undo.

**Cut** splits a model with a flat plane you drag in the viewport, and closes every cut face with a clean, even mesh so each part is a solid a slicer can fill, with **pins, dowels, snap pins that click and hold, or a ball joint that turns and tilts** across the cut if you like (a smaller key pin so the parts go together one way only, and a clearance that is exactly what you set) and **matching letters engraved in both faces**; or it cuts a **flat bottom** and tells you the area the model will stand on. **Split a figure** finds the head, the arms and the legs of a character and cuts each one off at its narrowest place near the body, through that limb only (an arm hanging very close to the body by a slanted cut at the shoulder, in the gap beside it), with a ball joint or pins at each cut, in one step one Undo takes back. **Draw cuts** is for choosing the places yourself. **Suggest cuts** gives you a start on any model, a figure on a base, a scene with props, an animal or a machine: it finds the base and the narrow places, curves a cut where the narrowest way through bends, cuts through the hair as well where long hair holds a head, checks that all the cuts work together, and gives each the joint that fits, for you to keep, change or remove. Or draw a line across a limb, pick a joint for it (a **locking tab** that goes in one way round and cannot turn, a **posable ball** that tilts much further than a plain ball joint, pins, dowels, snap pins or none), see anything that is wrong before a thing is cut, and make all the cuts in one step. A **curved cut** goes where a straight one cannot, round a shoulder or along a collar: click points round the limb and one smooth face goes through them. **Save these cuts** keeps your cuts and joints in a small file, without the model, to use again on the same model after a repair, at another size, or on a figure like it. A **fit test strip** is one small print with the same joint at five gaps: say which number fits best, and every cut for that printer uses that gap. How well a joint holds still depends on your printer and material, so print the strip first. For a model bigger than your printer, **Cut to fit** works out the fewest straight cuts that make every part fit the printer chosen in Print check, makes them (labelling each cut's faces A, B, C… if you like), and **Lay out on the plate** puts the parts flat on the plate (or plates), spaced and turned to fit. Export 3MF with **Each part its own object** and the slicer receives them as separate objects; when the layout needed several plates, you get **one 3MF per plate**, each opening laid out as it was, on the printer and filaments you already have set up. **A printer for each part** gives each part its own machine (the face on resin, the body on filament) and saves one file per printer: a 3MF with the colours for a filament printer, an STL for resin. Every face no cut touches keeps its texture, colours and filaments.

<div align="center">
<img src="docs/images/23-raccoon-suggest-cuts.png" width="900" alt="Suggest cuts on a raccoon figure: four cuts drawn on the model, each with its joint">
<br><em><strong>Suggest cuts</strong> on a 1.5-million-triangle figure: the base, the waist, a leg and the arm with the blaster, each with the joint that fits. Nothing is cut until you say so.</em>
</div>

<div align="center">
<img src="docs/images/24-raccoon-connectors.png" width="900" alt="A locking tab on the head and its square socket in the body, and a pin hole in the arm">
<br><em>The connectors after the cut: a <strong>locking tab</strong> on the head that goes into the body one way round only, and a pin hole in the arm.</em>
</div>

<div align="center">
<img src="docs/images/25-raccoon-split.png" width="900" alt="Five parts of the raccoon laid out on a Bambu Lab P3C plate">
<br><em>Five closed parts, <strong>laid out on the plate</strong> of the printer chosen in Print check.</em>
</div>

**Plinth** stands the model on a base, round, rectangular or following its outline, and puts its **name** on it, raised or engraved, on the top in front of the model or round its front side, in a filament of its own if you like. The model sinks half a millimetre into the plinth, cut flat where it touched, so the two are one solid that prints in one go; its texture and colours stay as they were. **Update plinth** tries another size in place of the last one.

**Hollow** (for resin) turns a solid figure into a shell with a wall as thick as you choose, 2 mm unless you change it, and tells you first how much resin that saves, in millilitres and money. Every hollow gets **drain holes**, one at its lowest point near the plate and one at its highest to let air in, and you can click to add more. **Plugs** to glue in after curing can be printed beside the model. The wall is measured after hollowing, the outside stays as it was except at the holes, and it warns when the model would sit on the plate like a suction cup.

**Skins and inside** prints a model in several filaments from its outside to its inside: a soft TPU skin on a hard PLA ball, for example. Add up to six skins and type how thick each is, or have the first added on the outside as a coat. Look at the parts cut open, choose a filament for each, and save a 3MF that Bambu Studio or Orca Slicer opens as one model in named parts. Note an infill and a nozzle size for each part too, and the card lists them for you to set in the slicer. For a printer that holds two or more filaments.

**Stand for printing** shows what will need supports and finds the way up that needs the fewest. Tick **Show overhangs** and every surface that faces down too flatly to print on thin air is coloured on the model (flatter than 45° from level on a filament printer, 30° on resin), with the area to support, the print's height, and **islands**, points that start in mid-air such as the tip of a spike pointing down. **Find the best ways up** tries about 160 ways of standing it and offers up to three, **Fewest supports**, **Balanced** (a shorter, quicker print) and **Steadiest** (or **Gentlest layers** on resin), each beside how it stands now. A way that would balance on an edge, or not fit your printer's height, is never offered, and the card warns when the model barely touches the plate as it stands. **Use this** turns it; texture and colours turn with it, and one Undo takes it back.

### Surface and colour

*Keep its textures, and print it in colour.*

#### Textures and PBR — they survive the trip

Meshwright keeps whatever textures came with your model, and keeps them lined up through everything you do to it.

**It finds them.** Textures baked into the file (GLB, glTF, FBX) are read from the model's own material — including FBX files that embed the image itself, where there is nothing beside the model to find. Textures the file only points at — an OBJ with its `.mtl`, or a folder of PNGs beside the model — are found by name, including the layouts Meshy, Tripo, Sketchfab and Blender export: `model.png`, `*_baseColor`, `*_Normal_OpenGL`, `*_Roughness`, `*_AO`, and packed `*_ORM` / `*_metallicRoughness` maps, which are unpacked into their separate channels. Some generators embed a 2×2 placeholder in the FBX and ship the real 2048px maps as separate files; Meshwright ignores the placeholder and uses the artwork.

**They stay put.** Texture coordinates are held per face corner, beside the mesh rather than inside it, so the geometry stays a properly welded solid while they travel with it. Repairing or decimating a textured model does not turn it into a pile of pieces, and the readiness score reflects the real geometry. Measured drift after decimating to a fiftieth of the original face count: under half a texel on a 2048px map.

<div align="center">
<img src="docs/images/14-reduced-wireframe.png" width="900" alt="A textured model simplified from 4.79 million to 40,000 faces">
<br><em>4,790,622 → 40,000 triangles, 99.2% fewer — with the texture still mapped correctly, and the deviation from the original measured and shown.</em>
</div>

**Unwrap, generate, paint, bake.** **Unwrap UVs** builds a layout without touching the geometry — a watertight model stays watertight and its score does not move. **Load image and make PBR maps** derives normal, roughness, metallic, ambient-occlusion and height maps from any photo or texture. **Export maps** writes every channel plus a transparent UV guide to open as a layer in Photoshop or GIMP; **Reload maps** picks your edits back up; **Save baked GLB** writes one self-contained file. Everything Meshwright writes has its seam gutters padded, so textures do not show dark fringes where the islands meet.

<div align="center">
<img src="docs/images/07-uv-2d.png" width="900" alt="The 2D UV island unfold view">
<br><em>The 2D unfold view, with any channel as a backdrop. On a dense model it draws the island outlines rather than a field of specks.</em>
</div>

#### Colour printing — your model in four spools, or seven

Open a coloured model, say how many filaments the printer holds, and Meshwright gives every triangle to one of them. **Shades stay with their colour**: the light, dark and shadowed blues of a coat become one blue, not three, because the grouping is done by hue in a colour space built around what the eye sees (OKLab) — and the merge that costs least to look at is always the one taken, so a small red detail survives where a large near-duplicate grey does not. Prefer the *closest match* with no grouping, or *plain primary colours*, or *only the filaments I own*? Those are one click each. Anything from 2 to **32 filaments**, the most Bambu Studio and Orca Slicer can paint.

Specks of colour smaller than the nozzle can print are folded into their surroundings. Every filament's colour can be changed to the spool you will actually load, two can be merged, and it is all undoable. Colours are read from a texture, from vertex colours or from per-part materials, and they follow the model through Repair and Simplify.

<div align="center">
<img src="docs/images/17-colour-reduce.png" width="900" alt="A grey robot reduced to four filaments: grey, black, brown and dark blue">
<br><em>Four filaments, keeping <strong>the most different colours</strong>: the small brown and blue details get a spool each, ahead of a third shade of grey.</em>
</div>

**You choose what gives way** when the model has more colours than the printer has spools: *the biggest areas* (a small detail can lose its colour to a second shade of a large one) or *the most different colours* (colours that look alike are combined first, and a change of hue counts for more than a change of lightness).

**And when the automatic answer is not yours**, decide by hand: see the model's colours reduced to 32 and send any of them to any filament, send a whole **hue range** to one filament, add a filament the model barely has, or **paint straight on the model** with a brush that can be limited to a colour range — so the mouth becomes red and the teeth white without touching the black around them. The brush's **Replace colour** mode swaps one colour for another only where you paint: grey patches on a yellow model become yellow, and the yellow around them is never touched. *Back to original colours* takes it all off again; the model's own colours are never changed. What you paint by hand counts as the model's colour from then on, so you can paint a detail and reduce again without losing it.

<div align="center">
<img src="docs/images/18-colour-brush.png" width="900" alt="Painting an added red filament onto the model with the brush">
<br><em>A filament the model never had, added and brushed on by hand.</em>
</div>

**Colours from a picture.** A figure made from a picture often prints duller or different from it: an orange suit where the picture is pink. Choose that picture under **Colours from a picture** and the model is painted in only the picture's colours (as many as it has, or as many as you choose), each where the picture shows it: Meshwright fits the model's outline to the figure, colours what the picture can see, and gives the back the colour of the area it belongs to. The card shows the outline over your picture and how well it fits; when they do not line up, the colours are matched by likeness and the card says why.

**Full colour from five spools (CMYK + white + black).** A printer cannot blend plastic in the nozzle, but thin layers of different filaments printed on top of each other read as one colour from a little way off, like the dots in a printed picture. Choose **Full colour** at the top of Colour printing and Meshwright takes the model's own colours, texture and all, with no reducing first: it groups them into up to 64 colours and gives each the mix of cyan, magenta, yellow, white and black that prints closest, at any ratio (*Cyan 70 % + Yellow 30 %*). White lightens and black deepens, so tints and shadows come out too. A colour no filament can reach keeps its hue. The views show the model's colours, the colours it will print as, and the **Layers** themselves as the slicer prints them: zoom in to see every layer and sublayer, slopes as steps and flat tops in one filament, or pick a viewing distance to see what your eye would make of them. **Export full colour** writes a 3MF with Bambu Studio's own mixed filaments (Bambu Studio 2.9.2 or later splits each layer into sublayers itself; open the file on its own on an empty plate), with PrusaSlicer's ColorMix extruders (PrusaSlicer 2.9.6 or later; File > Open Project), or as layer bands or dithered patches any slicer reads (dithered patches scatter small patches of each filament on walls and flat tops alike). With Bambu Studio's mixed filaments and both a white and a black tool, **White or black under each colour** puts white behind the light colours and black behind the dark ones. Press the ordinary Export with more than 32 colours and a box offers to export full colour or reduce the colours instead. **Open in slicer** sends it the same way, and a full-colour 3MF Meshwright saved opens again still in full colour. With your printer chosen in Print check, a **Tools** block shows what each tool holds (arrows put the spools in the order they are loaded) and one line says what mixing costs. A **calibration card** of test towers shows how the mixes really print; type in the colours you measure off it and Meshwright fits its mixing model to your printer and filaments. The prediction is Meshwright's own re-implementation of Prusa Research's measured mixing model (prusa-fdm-mixer, MIT).

<div align="center">
<img src="docs/images/21-raccoon-full-colour.png" width="900" alt="A textured raccoon figure in full colour: 48 colours, each mixed from cyan, magenta, yellow, white and black">
<br><em><strong>Full colour</strong>: the figure's texture as 48 colours, each a mix of cyan, magenta, yellow, white and black (<em>C25 M40 Y35</em>), with how close each comes.</em>
</div>

<div align="center">
<img src="docs/images/22-raccoon-colour-printer.png" width="900" alt="The seven tools of a Bambu Lab P3C beside the raccoon in its printed colours">
<br><em>Made for colour printers: the <strong>tools</strong> of a Bambu Lab P3C, five of them holding cyan, magenta, yellow, white and black. Spools loaded in another order? Move each with the arrows to the tool it is in.</em>
</div>

#### Fur and hair

**Paint fur on, and print it in filament.** Paint an area with the same brush as filament colours (size it with **[** and **]** while you paint, and the ring shows how big it is), or choose a side, and grow **bumps**, **porcupine spikes**, **toothbrush bristles**, **bridge hair** that you cut free and style with warm air, or slicer **fuzzy skin**. Each area is its own material with its own colour, so a mane and a tail can be two spools. Sliders set **how dense** it is, whether strands stand **evenly or at random**, and whether they are **all the same length or varied**. **Preview fur** shows the strands on the model; **Apply areas** puts them into the print check, the spool changes and the cost; **Save fur 3MF** saves the model and its fur as named parts, each with its filament. Plain exports keep the model only.

The model must be a closed solid, so press **Repair** first. Repair and Simplify keep the fur; turning, resizing or cutting the model removes it (Undo brings it back), so do those first. Start with a small test print: bridge hair needs matching layer heights, and fuzzy skin depends on the slicer. See the [setup and calibration guide](docs/USER_GUIDE.md#fur-and-hair).

<div align="center">
<img src="docs/images/28-fur.png" width="900" alt="A chess knight with brown porcupine spikes painted along its mane, the brush ring on the model and a banner reading Painting Fur 1, beside the Fur and hair card with its Brush and How it looks sections">
<br><em><strong>Fur and hair</strong>: porcupine spikes painted along the mane with the brush, placed evenly, each up to 60% shorter than the longest, previewed on the model while painting.</em>
</div>

### Before you print

*Will it print on your machine, and what will it cost?*

#### Print check — will it actually print?

Choose the printer this model is going to, and Meshwright measures whether the detail in it is something that machine can physically make. **Over 230 machines** are built in — resin and filament, from Elegoo, Anycubic, Phrozen, Creality, Bambu Lab, Prusa and two dozen other makers — and if you have a slicer installed, its machines are offered too, marked *on this PC*. Nozzle, pixel pitch and layer height can all be typed over, because a nozzle is a consumable and you know what is fitted. **My printers** keeps the machines you own at the top of the list, one click away, each with its nickname, the nozzle fitted, the spools loaded and your prices; press **☆ Add to My printers**, or **create your own** printer for one that is not in the list. Own more than one? **Compare printers** puts the model on all of them side by side (fits, detail, colours, cost and time) and says which to use.

The limit is a different number on the two kinds of machine. A resin printer is bounded by its screen — an Elegoo Mars 4 Ultra is 153.4 mm across 8520 pixels, so one pixel is 18 µm and about two of them is the finest thing it can cure. A filament printer is bounded by its nozzle, which cannot lay a line narrower than itself. **The same model can be perfect on one and hopeless on the other**, and now tells you which.

**Lost, or only softer?** A hair, a thin blade or a ring's prong that the printer cannot make is *lost*, however small a part of the model it is. The last of a sharp edge or a tip, which comes out a little blunter, is only a note, with how many millimetres it is about.

Anything too fine is listed, counted and clickable — it lights up on the model, like any other diagnostic. Where detail would be lost you are told the size at which none would be: *"at 8× this size, about 7.9 mm tall, every detail would survive."* It **reports and points; it never changes the model** — printing it bigger, printing it on the other machine, thickening it or accepting the loss are all valid answers, and which one is right is yours to pick.

**Nothing is claimed unless two independent measurements agree.** Every layer is sliced and drawn at the printer's own resolution, and morphological opening removes precisely what the machine cannot lay down; that measurement needs no normals and no watertight mesh, so it is the one that decides. Separately, a ray is fired into the surface at every face to measure the wall there — with Intel Embree behind it, 336,780 exact measurements in 0.4 s, returning 10.000 mm on a sphere of known thickness 10.000 mm. But it is only right while the surface faces the right way: on one real 694,000-face model with inconsistent winding it read a uniform 0.24 mm wall straight through a solid figure. So it never decides alone. On a mesh whose winding or watertightness is in doubt its findings are withheld and the panel says why, and where the two disagree, that disagreement is itself the finding. A printability check that quietly guesses is worse than none — it sends you to a six-hour print.

#### Make printable — every step in one go

The **Make printable** card runs the usual steps for the printer you chose — repair, size check, thickening walls too thin for it, a flat base for a model that only touches the plate (or stands on a flat base a few degrees off, which is turned level), painting a coloured model with as many filaments as the printer holds, the print check and the cost — one after another, and reports what each one did. Tick more and it also turns the model the way up that needs the fewest supports, cuts a model too big for the printer into parts that fit, hollows it for resin, and opens the result in your slicer. It decides only what anyone would decide the same way; anything that changes what the file means, such as putting a model made in metres into millimetres, waits for you to tick it. Every change is its own Undo step, and Stop keeps what was already done.

#### Cost and time — before you slice

The **Cost and time** card under Print check gives the filament in grams and metres (or the resin in millilitres), the money at your own price per kilogram or litre, and the print time on the printer you chose — each with how far off it may be, because no estimate made without slicing can be exact. A painted model adds what its filament changes cost: the plastic purged and the hours of swapping. Slice the model once and type in what your slicer says, and from then on the estimates for that printer come much closer. Supports are not counted yet.

#### Wall thickness — thick enough for the nozzle

The **Wall thickness** card checks walls against the nozzle. It stands on its own because thin walls spoil a one-colour print just as surely as a colour one: anything thinner than two lines (0.8 mm on a 0.4 mm nozzle) is measured and reported, and *Thicken thin walls* pushes the surface out only where it is too thin — without adding or removing a face, so any colours stay put. A model that arrives a fraction of a millimetre tall — a file made in metres — is told apart from one with thin walls: the card says the size is the problem and sets it for you.

<div align="center">
<img src="docs/images/16-wall-thickness.png" width="900" alt="Wall thickness card saying the model is too small to print, not too thin, with a size to set">
</div>

#### Rings for wax casting

An AI service will give you a ring in a minute. It is almost never wearable: the bore is an oval, the size is whatever the generator felt like, the inside edge is cut square, and the band is thin where metal will not fill. Generic repair closes the holes and hands back a watertight, perfectly unwearable oval.

Open the **Jewellery** card — collapsed by default, because this is a small audience — set the finger size and the minimum wall, and press **Fix this ring**:

```
BEFORE   bore 16.40–17.90 mm · ISO 51.5 / US 5.87 · 33% sharp faces
         "The bore is 1.50 mm out of round. A finger needs a circle; this is an oval."

AFTER    2.4 s · watertight · 0% sharp faces
         Size as printed   ISO 56   · US 7.64
         Size once cast    ISO 54.4 · US 7
```

Meshwright measures; **Blender** does the geometry a triangle mesh cannot. A comfort-fit bore is cut to your size — narrowest in the middle, flaring at the rims — which fixes the circle, the size and the sharp inner edge in one operation. An angle-limited bevel takes the hard corners off and leaves flat faces and engraving alone: on a ring with 0.3 mm grooves, every groove was still 0.300 mm deep afterwards. Voxel rounding, the obvious alternative, blurs that detail away.

Point it at `blender.exe` once with **Find Blender…** and it is remembered. Without Blender, measuring still works and the fix says why it cannot.

It refuses to be confidently wrong: a bore already wider than the size you asked for cannot be rounded by cutting, so it says so and names the smallest size that does come out round; a solid model is refused rather than given an invented finger size; and with shrinkage set, the size as printed and the size once cast are reported separately, because the model on screen is the wax.

Every limit it judges against is published and sourced in [docs/PRD-RINGS.md](docs/PRD-RINGS.md).

### Export and share

*Write it out for a slicer, a website or a whole folder at once.*

#### Export

STL, OBJ, OBJ with the colours inside, OBJ as quads, PLY, OFF, GLB, glTF or 3MF with source-unit scaling (mm / cm / in) and build-plate alignment, plus a **JSON report** of the diagnostics and every operation applied — good for client sign-off or a print-farm audit trail.

**OBJ with the colours inside** is one file with a colour on every point and no texture beside it, like Tripo's *Export Vertex Colors*: Bambu Studio and Creality Print read it and match the colours to your filaments. OBJ, GLB and glTF carry your UV coordinates and PBR maps out with the model. STL, PLY, OFF and 3MF have no way to store them and are written as geometry only — which is what a slicer wants anyway. A model with **filament colours** is the exception: 3MF then carries which filament each triangle is printed in, and OBJ carries the colours on its vertices. An **STL remembers its colours too** — one per triangle, in the two spare bytes the format leaves after each, with the exact filament colours in the header — so opening it in Meshwright again brings them back exactly. Every other program sees an ordinary STL, and slicers do not read colour from one: for a multi-colour print, send the 3MF.

Meshwright checks the mesh as it writes it, and says so on screen when the file **is not a closed solid**: an open surface makes a slicer produce a single-wall shell with no infill, no matter what the slicer settings say. Inside-out models are turned the right way out on the way to the file.

**A painted model exported as 3MF opens already painted** in Bambu Studio or Orca Slicer, on the printer you already have set up, using its filaments 1, 2, 3… in the order Meshwright lists them. No slicing, no supports, no infill — that is the slicer's job. Meshwright hands it a closed, repaired, coloured model.

<div align="center">
<img src="docs/images/19-export.png" width="900" alt="Export file card with 3MF selected for a painted model">
</div>

#### Model pack — ready for your website

One button makes a folder with everything a web page, shop listing or video needs: the fixed model (GLB and OBJ with textures, 3MF, STL), **4K pictures from nine sides** in landscape 16:9 and portrait 4:5 — on a transparent background if you like —
**the mesh itself from the front and the side**, its triangles as light lines on dark grey, to show the topology — a **360° turntable** as MP4 in 16:9 and 9:16 with animated GIF and WebP, a light 3D preview for web pages, and an overview page with the code to embed each piece. Zip it too, if you want one file. The pictures are drawn by Meshwright's own 3D view, so they show the model exactly as it looks on screen.

**Your brand on every pack:** a picture of your own behind the model instead of a plain colour, and your logo small in the corner you choose, as a watermark, with its size and strength. Both are remembered until you change them, go into every picture and video, and are copied into the pack and shown on its pages — from the app or over MCP.

#### Batch fix — a whole folder at once

**Batch fix…** fixes every model in a folder — and its subfolders, if you say so — one after another: repair and small triangles always, fewer triangles or quads only if you ask. Each is saved beside its original as `name-GS-date-time-fixed`; originals are never changed and earlier fixes are skipped. A progress panel shows every file and the time left; **Pause** and **Stop** act at once, even halfway through a long repair, and nothing half-saved is left behind. Each model runs in a process of its own, so memory is freed between models and the model you have open is not touched. A CSV report of every file lands in the folder at the end.

### Peace of mind

*Nothing lost, nothing hidden, always up to date.*

#### Nothing is ever lost

Every change creates a **numbered state**.

- <kbd>Ctrl</kbd>+<kbd>Z</kbd> / <kbd>Ctrl</kbd>+<kbd>Y</kbd> move between states — nothing else moves backwards.
- A change that would **add critical problems** or **discard most of the geometry** is rejected, your previous state is kept, and you are offered "apply anyway".
- Every accepted state is saved to disk in the background. Close Meshwright, or have it stop unexpectedly, and the next start brings every tab back with its undo history.
- **Revert to original** is explicit, confirmed, and itself undoable.
- **A save never breaks the file you had.** Every export is written whole beside its name and swapped
  in only when it is complete, so a save that fails part-way (a full disk, a USB stick pulled out)
  leaves the earlier file exactly as it was.
- Closing a tab that has changes (× on the tab, <kbd>Ctrl</kbd>+<kbd>W</kbd>, or <kbd>Del</kbd>) asks first; a model as it was opened closes straight away.

#### Always know what it is doing

Long operations announce themselves before they start — how many faces they are about to process and roughly how long it will take — then show a live timer and progress bar in the bottom-right corner, synchronized with a glowing top-of-viewport progress bar and center-screen loading animations. Loading progress stays active throughout file reading, geometry conversion, and WebGL GPU buffer preparation.

<div align="center">
<img src="docs/images/13-progress.png" width="900" alt="Progress notification during a long operation">
<br><em>No more wondering whether it froze.</em>
</div>

Everything also goes to the activity console with timestamps, and to stdout, so a long run can be followed from the terminal.

<div align="center">
<img src="docs/images/08-console.png" width="900" alt="Activity console showing every backend step with timings">
<br><em>Every backend step, with timings.</em>
</div>

#### Someone to wait with

Opening a model and writing one out are the two waits worth watching, so that is when
a small cup strolls along the bottom of the window — and he leaves when the work is
done. Everything else shows its progress in the corner instead. Click him and he stops
to ask whether you would like to buy Vlad a coffee.

<div align="center">
<img src="docs/images/15-walker.png" width="900" alt="The cup character walking along the bottom of the window, with a speech balloon">
</div>

He is animated from a hand-drawn eight-frame cycle at twelve frames a second, stepped
rather than tweened, and he is timed by his own stride rather than by the clock, so he
covers the ground his feet claim to have covered instead of skating. The hop on each
step is in the drawings themselves; the only thing the code adds is a slow lean on a
different clock, because overlapping timings that never quite line up are what make a
rubber-hose walk read as drawn rather than as a sprite on rails. He keeps walking for
as long as the work takes, and if you start something else while he is on his way out
he turns round from wherever he happens to be standing.

#### See what it costs your computer

A thin **Resources** tab on the left edge, under the top bar, turns green, amber or red with how hard Meshwright is working your computer, and its tooltip says why and what helps. Click it and a panel slides out — the 3D view moves over, nothing is covered — with Meshwright's processor, memory (RAM), graphics card (GPU) and graphics memory (VRAM) use and a one-minute graph of each, the same figures for the whole computer, and the open model's faces, vertices and roughly how much memory it holds. Where Windows does not report graphics use (Remote Desktop, some older drivers) it says so instead of showing zero. Measuring costs a few milliseconds a second and stops when nothing is looking.

#### English or Russian

The window, its messages, and the filament guide come in English and Russian (по-русски). Meshwright follows the language of Windows; **About → Language** changes it from the next start.

#### Keeps itself up to date

A few seconds after it starts, at most once a day, Meshwright asks GitHub whether a newer version is out — sending nothing but its own version number — and shows a small notice with what's new and **Update now · Not now · Skip this version**. Update now downloads the new version, checks it against GitHub's SHA-256 fingerprint, closes, installs and starts again; every open tab comes back after the restart, with its undo history. About → **Check for updates** does the same on demand, and the automatic check can be switched off there.

---

## The viewport

<div align="center">
<img src="docs/images/11-full-detail.png" width="900" alt="The viewport at full detail">
</div>

- **Shading**: Shaded · Clay · Normals · X-ray
- **PBR channels** (for a model with textures): full material, or Albedo / Normal / Rough / Metal / AO / Height on their own
- **Detail slider** — how much of a dense model is drawn, without changing it
- **Overlays**: wireframe, red open-edge highlight, build plate
- **XYZ compass** and one-click **Top / Front / Right / Iso / Bottom / Back / Left**
- **Rotation gizmo** — drag rings or step 90°; turns the model itself, so every export comes out turned
- Movable key light (the **Lighting** card), resizable panel (remembers its width)

It renders on demand rather than continuously, so an idle window costs the GPU nothing.

## The panel

The cards on the right are in the order the work is done, under a heading for each step:

<div align="center">
<img src="docs/images/20-panel.png" width="900" alt="The side panel: Inspect, Fix and shape, Surface and colour, Before you print, Export">
</div>

| Step | Cards |
|---|---|
| **Inspect** | readiness score · Diagnostics · Measurements · Separate pieces (only when the model is in pieces) |
| **Fix & shape** | Repair · Orientation · Fix scale · Simplify (fewer polygons) |
| **Surface & colour** | Texture & PBR · Colour printing · Fur and hair |
| **Before you print** | Print check · Pick the right filament · Stand for printing · Make printable · Cost and time · Wall thickness · Jewellery (rings for wax casting) |
| **Export** | Export file · Model pack |
| **View** | Lighting |

Every card folds shut on its title, so the panel is one line per card until you need it. Diagnostics,
Repair, Export file and Separate pieces start open; the rest start shut, and whatever you open stays
open next time. A card opens by itself when a result arrives in it — <kbd>Ctrl</kbd>+<kbd>R</kbd>
with Repair shut still shows you the report.

## Filament and resin guide

<img src="docs/images/27-pick-filament.png" align="right" width="270" alt="The Pick the right filament card: what matters most, the material for it, and the colours loaded on the printer">

Open **Pick the right filament** in *Before you print*. Choose what matters most, such as easy to print, outdoors, heat, bends like rubber or fine detail, and it names the material and opens its page in the guide. For a printer in My printers it also shows the colours you have loaded, and takes you to painting the model in only those.

**Full guide** there, or <kbd>?</kbd>, opens the filament and resin guide. It says in plain words what each kind of material is good for, what it is bad at and how to print it, from PLA to PEEK, TPU by hardness, and resins. It also holds products from many makers, with the figures from their own data sheets, and puts up to eight of them side by side. Every figure shows its test and its source. Figures from different tests are marked, because they cannot be compared, and a figure nobody published is shown as missing. It is all on your PC, so it works offline.

Its **For my model** page helps you choose for the part you have open. Say what the part is for: outdoors, near heat, under a weight, or bending like rubber. Meshwright adds the model's size and thin walls and what your printer can do, then sorts every filament or resin into **Fits**, **Fits with care** and **Does not fit**, each with its reasons. The rules are fixed and you can read them. Nothing is ranked, and you make the choice.

<br clear="right">

## Keyboard

| | | | |
|---|---|---|---|
| <kbd>Ctrl</kbd>+<kbd>O</kbd> Open | <kbd>Ctrl</kbd>+<kbd>S</kbd> Export STL | <kbd>Ctrl</kbd>+<kbd>⇧</kbd>+<kbd>S</kbd> Save report | <kbd>Ctrl</kbd>+<kbd>Z</kbd> Undo |
| <kbd>Ctrl</kbd>+<kbd>Y</kbd> Redo | <kbd>Ctrl</kbd>+<kbd>R</kbd> Repair | <kbd>Ctrl</kbd>+<kbd>U</kbd> Re-analyse | <kbd>Ctrl</kbd>+<kbd>A</kbd> Select pieces |
| <kbd>Ctrl</kbd>+<kbd>N</kbd> New tab | <kbd>Ctrl</kbd>+<kbd>W</kbd> Close tab | <kbd>Ctrl</kbd>+<kbd>Tab</kbd> Next tab | <kbd>Ctrl</kbd>+<kbd>⇧</kbd>+<kbd>Tab</kbd> Previous tab |
| <kbd>Ctrl</kbd>+<kbd>1</kbd>–<kbd>8</kbd> That tab | <kbd>Ctrl</kbd>+<kbd>9</kbd> Last tab | <kbd>Del</kbd> Remove pieces / close tab | <kbd>R</kbd> Gizmo |
| <kbd>F</kbd> Fit | <kbd>W</kbd> Wireframe | <kbd>E</kbd> Open edges | <kbd>G</kbd> Plate |
| <kbd>1</kbd>–<kbd>7</kbd> Views | <kbd>Ctrl</kbd>+<kbd>`</kbd> Console | <kbd>Esc</kbd> Clear / close | <kbd>?</kbd> Help |

**While painting colour:** <kbd>[</kbd> and <kbd>]</kbd>, or <kbd>Shift</kbd>+mouse wheel, make the brush smaller and larger.

**On the tabs:** middle-click a tab to close it, drag a tab to move it.

**In the viewport:** click a piece to select it, <kbd>Shift</kbd>+click to add or remove one, **<kbd>Alt</kbd>+drag** to rubber-band a box over several (<kbd>Shift</kbd> as well to add them to what is already chosen), and **right-click** for what can be done to the selection.

<div align="center">
<img src="docs/images/09-shortcuts.png" width="820" alt="The keyboard shortcut list, available at any time with ?">
</div>

---

## ComfyUI nodes

Meshwright's work, inside a [ComfyUI](https://www.comfy.org) workflow: from one picture to a coloured 3D print,
for example, with nothing to save and open in between.

<div align="center">
<img src="docs/images/26-comfyui.png" width="900" alt="A ComfyUI workflow: a rocket model is made printable for a Bambu Lab P1S, then saved in four filament colours and in full colour">
<br><em>The <code>colour_print</code> workflow after one Run: made printable, then saved two ways, in four filament colours and in full colour.</em>
</div>

**To install them:** open Meshwright, click **ComfyUI Nodes** at the top, then **Install Nodes**, and restart ComfyUI.

- **Seventeen nodes, and one to send**: Load, Fix Mesh, Reduce, **Make Printable**, **Print Check**, **Colour Print**, **Add Fur**, **Hollow**, **Plinth**, Compare, Preview, Save, reports, and texture maps from a picture. **Send to Meshwright** opens the result in this window.
- **Six ready workflows** in ComfyUI's *Templates*, each with a note that says what to press: repair a model, one picture to a coloured 3D print, colour print, fur and hair, resin figure, picture to texture maps.
- **They connect to any other 3D node**: every node takes and gives ComfyUI's own meshes and 3D files.
- **The same result as here**: the nodes run the Meshwright on your computer in the background. Nothing is added to ComfyUI's Python, and nothing leaves your computer.

[Every node, and what to do if something goes wrong](comfyui_nodes/Geekatplay-3D-MeshFix/README.md)

---

## Automation — MCP server & Python API

The desktop app is a thin shell over one engine. The same engine is available to AI assistants, editors and scripts.

**Connect Claude in one click:** About → **Connect an AI assistant** → **Add to Claude Desktop**. The same
panel gives the command for Claude Code and the settings for Cursor, VS Code and other MCP apps. By hand,
the installed program is its own server:

```jsonc
// claude_desktop_config.json
{ "mcpServers": {
    "meshwright": { "command": "C:\\Users\\YOU\\AppData\\Local\\Programs\\Meshwright\\Meshwright.exe", "args": ["--mcp"] }
} }
```

123 tools cover everything the app does except drawing the Model pack's pictures and videos: open (or part of
a scene, or several models at once, from a ZIP or a web link), check, **`snapshot`** (the assistant gets a picture of the model from any side), repair, simplify,
retopologize, pieces, cutting, size, walls, overhangs and which way up to print, a plinth with a name, hollowing for resin, skins and an inside in filaments of their own, printer check and your own printers, a filament and resin guide, colour painting and mixing, textures, rings, undo, and saving in every
format or as a model pack. Long steps report progress; two ready-made prompts walk through printing and
making a pack; a `meshwright://report` resource holds the diagnostics.

```python
from engine.service import MeshService

svc = MeshService()
svc.load("dragon.fbx")                         # UVs and PBR maps come with it
svc.repair()                                   # measured, verified, undoable
svc.retopo(20000, method="quadriflow")         # smart retopology, UVs carried across
svc.export_model("dragon_low.glb", "glb")      # geometry, UVs and material
svc.export_stl("dragon_print_ready.stl")
```

Every input is validated, every call is guarded and undoable. See **[docs/MCP.md](docs/MCP.md)** and **[docs/API.md](docs/API.md)**.

---

## Supported formats

**In** — BLEND · OBJ · FBX · GLB · GLTF · STL · PLY · 3MF · DAE · OFF · 3DS, a ZIP of any of them, or a web link to one — or sent from ComfyUI, or saved into a watched folder
**Out** — STL (binary) · OBJ · PLY · OFF · GLB · glTF · 3MF · JSON report · PBR texture pack

Textures come in embedded in the file or as companion images beside it, and go back out in OBJ,
GLB and glTF, or as a folder of PNGs with a UV guide for Photoshop.

Models arrive **the right way up**. Meshwright works in Z-up, as every slicer and build plate does,
while glTF and GLB mandate Y-up in their specification and FBX declares its own axis in the file —
so those are turned upright on the way in and turned back on the way out, which means a GLB written
here is Y-up as the format requires and opening it again returns the same model. Formats that record
nothing about orientation (OBJ, PLY, OFF, 3DS) are left exactly as they were saved, because guessing
from the shape of a model would stand some up and lay others down with no way to tell those apart.

**Blender projects** (`.blend`) require an installed Blender. Meshwright finds Blender on PATH or in standard Windows/macOS locations; set `MESHWRIGHT_BLENDER` to its executable for a custom installation. The active scene is imported with modifiers, object transforms, and glTF-compatible materials through a temporary GLB. Source files are left unchanged. Anything Blender would keep out of a render — a rig's controller widgets, objects switched off in the outliner — is left behind, and whatever remains is listed so you can open only the parts you want. Blender coordinates retain their numeric scale; choose the right unit under *Model made in* when exporting. The file browser lists Blender projects without generating a thumbnail.

Text formats (OBJ, ASCII STL, PLY headers, OFF) open whatever character set they were saved in —
UTF-8, or the older Windows one that many programs still use for names with accents.

Every export is unit-scaled, rested on the build plate, checked for solidity and named
`<original>-GS-<timestamp>-fixed.<ext>`, so it never overwrites what you opened.

---

## Built on

Meshwright is a careful integration of the best open mesh libraries. Full credit where it is due:

| Library | Role | Licence |
|---|---|---|
| [trimesh](https://github.com/mikedh/trimesh) | Loading, geometry, analysis, export | MIT |
| [QuadriFlow](https://github.com/hjwdzh/QuadriFlow) via [pyQuadriFlow](https://github.com/satabol/pyQuadriFlow) | Smart quad retopology | BSD-3 / MIT wrapper |
| [MeshFix](https://github.com/MarcoAttene/MeshFix-V2.1) via [pymeshfix](https://github.com/pyvista/pymeshfix) | Hole filling, self-intersection repair | GPL-3 ⚠ |
| [MeshLab](https://www.meshlab.net/) via [PyMeshLab](https://github.com/cnr-isti-vclab/PyMeshLab) | Non-manifold repair, decimation, isotropic remesh | GPL-3 ⚠ |
| [Manifold3D](https://github.com/elalish/manifold) | Guaranteed-manifold solid reconstruction | Apache-2.0 |
| [fast-simplification](https://github.com/pyvista/fast-simplification) | Fast quadric decimation | MIT |
| [scikit-image](https://scikit-image.org/) | Marching cubes for voxel remesh | BSD-3 |
| [NumPy](https://numpy.org/) · [SciPy](https://scipy.org/) | Array maths, spatial queries | BSD-3 |
| [xatlas](https://github.com/jpcy/xatlas) via [xatlas-python](https://github.com/mworchel/xatlas-python) | UV unwrapping and atlas packing | MIT |
| [Rtree](https://github.com/Toblerity/rtree) + [libspatialindex](https://github.com/libspatialindex/libspatialindex) | AABB queries behind exact UV transfer | MIT |
| [OpenCV](https://opencv.org/) | Texture gutter dilation | Apache-2.0 |
| [Pillow](https://python-pillow.org/) | Texture image IO and PBR map generation | MIT-CMU |
| [Three.js](https://threejs.org/) r187 | WebGL viewport | MIT |
| [three-mesh-bvh](https://github.com/gkjohnson/three-mesh-bvh) | Fast piece picking and box-select on large models | MIT |
| [pywebview](https://pywebview.flowrl.com/) | Desktop shell (Edge WebView2) | BSD-3 |
| [ufbx](https://github.com/ufbx/ufbx) | FBX fallback loader | MIT |
| [MCP SDK](https://github.com/modelcontextprotocol/python-sdk) | MCP server | MIT |
| [prusa-fdm-mixer](https://github.com/prusa3d/prusa-fdm-mixer) (method, re-implemented) | The colour a layer mix prints as; its measurements are the tests | MIT |

⚠ **Licensing note** — Meshwright's own code is MIT. PyMeshLab and pymeshfix are **GPL-3**. Using them is fine; redistributing a bundled binary means complying with the GPL. Both are optional — the pipeline degrades gracefully without them. See [docs/LICENSES.md](docs/LICENSES.md).

<div align="center">
<img src="docs/images/10-about.png" width="820" alt="About panel listing every engine and its installed version">
<br><em>The in-app About panel lists every engine with its installed version — click the studio name, top-left.</em>
</div>

---

## Documentation

| | |
|---|---|
| [docs/INSTALL.md](docs/INSTALL.md) | Installing, step by step — and a fix for every message the installer shows |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Every panel, button and workflow |
| [docs/DIAGNOSTICS.md](docs/DIAGNOSTICS.md) | What each check means and how to fix it |
| [docs/REDUCTION.md](docs/REDUCTION.md) | Choosing between retopology, decimation and remeshing |
| [docs/MCP.md](docs/MCP.md) | MCP server setup and every tool |
| [docs/API.md](docs/API.md) | Python API reference |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the engine is put together |
| [docs/design/MODEL_TABS.md](docs/design/MODEL_TABS.md) | Design of model tabs (several models open at once), with measurements and what each phase built |
| [docs/design/PART_CUTTING.md](docs/design/PART_CUTTING.md) | Drawing cuts, locking and posable joints, the fit test strip: what is built and what is planned. Open design, MIT |
| [docs/design/PART_PLACEMENT.md](docs/design/PART_PLACEMENT.md) | Planned: placing parts in 3D to fit more in one print. Open design, MIT |
| [docs/LICENSES.md](docs/LICENSES.md) | Third-party licences in full |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, tests, style |
| [CHANGELOG.md](CHANGELOG.md) | Release history |

Notes worth reading if you work with dense or textured models: **[ARCHITECTURE.md](docs/ARCHITECTURE.md)**
explains why texture coordinates live beside the mesh rather than inside it, how the viewport level of
detail keeps its promises, and what Meshwright does about the two native libraries that can crash.

---

## Troubleshooting

### Installation problems

Every message the installer can show — *Windows protected your PC*, *running from a temporary
folder*, *path too long*, *could not be written to*, no internet, the Visual C++ Runtime,
WebView2, .NET, *DLL load failed*, *Engines left out*, a moved folder — has its own section in the
**[install guide](docs/INSTALL.md#when-something-goes-wrong)**, written for people who have never
installed anything from GitHub. Whatever the problem, fix it and run `install.bat` again: it
carries on safely from where it was.

`install.bat -Check` reports what the computer has and what is installed, and changes nothing.

### Meshwright opened, but there is no model

Meshwright ships no 3D models — nothing to download, no folder to point it at. It works on the
files you already have: **Open model**, <kbd>Ctrl</kbd>+<kbd>O</kbd>, or drag a file onto the
window. To try it immediately, click **Load demo model** in the empty viewport; that builds a small
deliberately broken object in memory so you can watch the diagnostics and the repair work.

**Open model** opens Meshwright's own browser rather than the Windows one, because Windows has no
picture of a 3D file to show: it draws 3D thumbnails through Microsoft's 3D Viewer, which Windows 11
no longer includes. Highlight a file and Meshwright draws the model and tells you its format, size,
triangle count, dimensions, whether it carries textures and about how long it will take to open —
without opening it, in a fraction of the time that would take. Files you opened before are under
**History**, and **Windows dialog…** still gives you the standard box if you prefer it.

The black terminal window that opens next to it is the activity log. Keep it open — closing it
closes Meshwright.

### A file will not open

Meshwright says why in plain words and leaves the models you have open as they were:

- **"This STL is incomplete (the file stops part-way)"** — the download or export was interrupted.
  Download or export it again.
- **"…contains no triangles"** — the file holds only points (a scan's point cloud) or nothing at
  all. Export it again as a mesh: STL, OBJ, GLB or 3MF.
- **"Meshwright could not read…"** or an FBX the reader cannot open — the file is damaged or not
  really the format its name says. Export it again; if the program offers GLB, OBJ or STL, use one
  of those. A damaged FBX is read in a separate process, so it can never close Meshwright.

### The exported STL slices as a thin shell — one layer, no infill

The slicer is right: the file is a **surface**, not a solid. A slicer fills the inside of a closed
volume; an open surface has no inside, so it becomes a single-wall shell however the infill is set.

Meshwright now says this out loud when it writes the file (“Saved, but this is not a printable
solid”), and the diagnostics panel flags it before that — look for **open holes** or
**boundary edges**, and the readiness score will be low. The fix is to press **Repair** and export
again; the panel must say *watertight* for a slicer to treat the model as solid.

Two related cases the export warning also covers:

- **“The model is hollow with walls averaging 0.4 mm.”** The model really is a shell — often a
  scan, or a surface exported from a CAD program with zero thickness. Give it thickness in the
  program it came from, or use the slicer’s vase/spiral mode deliberately.
- **Inside-out models.** Meshwright turns the winding the right way out as it exports, so a mesh
  the slicer used to read as a cavity comes out as a solid.

### Something else

Every install writes `install-log.txt` and `install-selftest.json` next to `install.bat`, and
`.venv\Scripts\python scripts\check_install.py` prints exactly which engines your copy has. Those
are what to attach to a bug report.

---

## Development

```bash
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
npm install       # bundles Three.js into ui/vendor and installs eslint

npm test          # pytest, then the Node picking tests
npm run lint      # eslint + ruff
npm run mcp       # start the MCP server
```

Dependency versions in `requirements.txt` are deliberately bounded (`numpy>=1.26,<2.6` and so on) so
an install can never drag a shared environment to an incompatible version. Anything that needs a
compiler belongs in `requirements-optional.txt`, never in `requirements.txt`.

### Building a Windows installer

```powershell
.venv\Scripts\python -m pip install -r requirements-build.txt
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

That freezes Meshwright into a program that runs with no Python installed, proves it works by running
its own 21-step self-test, and wraps it in `Meshwright-Setup-<version>.exe`. See
[packaging/README.md](packaging/README.md) for the two editions (with and without the GPL-licensed
engines) and how to test an installer without putting anyone's data at risk.

---

<div align="center">

### ☕ Support Meshwright

Meshwright is free and open source. If it saved you a failed print, a wasted spool, or an evening of hunting for a hole in a mesh — consider buying me a coffee.

[**geekatplay.gumroad.com/coffee**](https://geekatplay.gumroad.com/coffee)

---

© 2026 **Geekatplay Studio** · Vladimir Chopine
[geekatplay.com](https://www.geekatplay.com) · [YouTube](https://www.youtube.com/@geekatplay) · [Gumroad](https://geekatplay.gumroad.com)

Released under the [MIT License](LICENSE). Meshwright™ and Meshwright™ Studio are trademarks of Geekatplay Studio.

</div>
