# Meshwright™ Studio user guide

Not installed yet? **[docs/INSTALL.md](INSTALL.md)** takes you through it step by step, with no
Python or other setup needed. If anything goes wrong during installation, its *When something goes
wrong* section explains each message.

## Opening a model

Drag a file anywhere onto the window, or press <kbd>Ctrl</kbd>+<kbd>O</kbd>. You can drag an OBJ together
with its `.mtl` and textures: the model opens and the files beside it are read with it. Drop several
models at once and each opens in a tab of its own (up to 20 at a time).
For `.blend` files, install Blender or set `MESHWRIGHT_BLENDER` to its executable. The active scene is imported with modifiers and glTF-compatible materials.

Supported: **BLEND, OBJ, FBX, GLB, GLTF, STL, PLY, 3MF, DAE, OFF, 3DS**, and a **ZIP** of any of them.

### A ZIP, or a link

A **ZIP** opens like any other file: from Open model, the Windows dialog, by dragging it in, or from
History. Meshwright takes out only the models and what they need (textures, `.mtl` and `.bin`
files); nothing in the ZIP is run and anything else stays in it. When a ZIP holds several models,
Meshwright asks which one, with the richest format (GLB, then 3MF, FBX, OBJ… STL) chosen first. The
Open dialog's preview lists the models in a ZIP before you open it, and a folder shows only the ZIPs
that have a model in them (tick **Show every file** to see the rest). From **History**, a ZIP opens
the model you chose in it last time without asking again; its card says which ("Opens bust.glb from
it"). To open another model in it, open the ZIP from its folder.

**From a link…** (in the Open dialog, and under *Drop a model here* in the empty view) opens a model
or a ZIP from the web. Paste the link and press **Open**; the download shows its progress and can be
cancelled. Dropping a link from your web browser onto the view, or pressing <kbd>Ctrl</kbd>+<kbd>V</kbd>
with a link copied, fills it in for you; nothing downloads until you press Open.

- **Printables, Thingiverse, MakerWorld:** a model's page is a web page, not the file. Right-click
  the page's **Download** button, choose *Copy link*, and paste that. Or download the ZIP in your
  web browser and open it with Open model.
- **Dropbox, GitHub, Google Drive:** paste the share link as it is; Meshwright asks for the file
  itself. Google Drive shows a web page instead for very large files and for files not shared
  with everyone: download those in the web browser.
- Only internet addresses are fetched, never this computer or your home network, and at most
  2 GB. Meshwright connects directly, not through a proxy; on a network that only allows a proxy,
  download the file in the web browser and open it with Open model. ZIPs that would fill the disk when unpacked, and password-protected ZIPs, are refused with
  what to do instead (usually: right-click the ZIP in Windows, **Extract All**, and open the model
  from the folder).
- Unpacked ZIPs and downloads are kept in `%LOCALAPPDATA%\Meshwright\imports` and `…\downloads`, so
  opening the same ZIP again is instant. Anything older than 30 days is tidied away; your own ZIP
  is never touched.

**Open model** (or <kbd>Ctrl</kbd>+<kbd>O</kbd>) opens on your **History** once you have opened
something, so the model you were working on is one click away. It has two groups:

- **Recently worked on**: models you opened, newest first.
- **Saved from Meshwright**: files you exported, with their format and the model each came from.

Each card shows a picture of the model as it looked in the 3D view, its name and folder, when you
last opened or saved it, and its size. Click a card, or pick it with the arrow keys and press
<kbd>Enter</kbd>, to open it. The **×** on a card (or <kbd>Delete</kbd>) takes it off the list;
the file itself is not touched. A file that has been moved or deleted stays on the list, dimmed
and marked *Moved or deleted*, until you click **Forget**. **Clear history**, at the bottom,
empties the list; click it twice to confirm.

Your folders and drives are down the left as before, and **Windows dialog…** at the top right
opens the standard Windows one instead. The files a batch fix writes and the copies inside a model
pack are not added to the history.

Meshwright ships no 3D models — it is a workshop for files you already have, so nothing has to be
downloaded and no model folder has to be configured. To try it without a file of your own, click
**Load demo model** in the empty viewport: a small object is built in memory with a hole in it, a
patch of inside-out triangles and a loose second piece, which **Repair** takes to watertight.

Loading shows every step in the **Activity console** (top-right button, or <kbd>Ctrl</kbd>+<kbd>`</kbd>):
which parser is used, the triangle count, vertex merging, analysis and timings. A two-million-triangle
model takes roughly 20 seconds.

### Straight from ComfyUI, or from a folder

Meshwright comes with nodes for ComfyUI that do its work inside a workflow: repair, reduce, make printable
for your printer, print check, colour print, hollow, plinth, compare, and texture maps from a picture.

1. In Meshwright, click **ComfyUI Nodes** at the top, check the folder and click **Install Nodes**. Close
   ComfyUI and start it again. After updating Meshwright, do this once more to get the new nodes.
2. In ComfyUI, open **Templates** and choose **Geekatplay-3D-MeshFix**. There are six ready workflows: repair a
   model, one picture to a coloured 3D print, colour print, fur and hair, resin figure, and picture to texture maps. Each has a
   note that says what to do.
3. Press **Run**. What a workflow saves is in ComfyUI's `output/Meshwright` folder.

The nodes run this Meshwright in the background, with no window, and the window can be open at the same
time. The first node takes a few seconds longer while it starts.

**Send to Meshwright 📤** is the node for the end of a workflow: the model opens in this window, in a tab of
its own, every time the workflow runs.

1. In ComfyUI, add **Send to Meshwright 📤** (double-click the canvas and type its name). Connect a **mesh**,
   a **3D file**, or the **file path** a save node gives out (for example Hunyuan3D's `glb_path`).
2. Run the workflow. If Meshwright is not open, the node starts it with the model (turn
   *start_meshwright* off to only send to a window already open).

**Watch a folder** (in the Open dialog, or **Watch ComfyUI's output folder…** in the ComfyUI Nodes
window) works with anything that saves files: ComfyUI, Blender's Export, a download folder. Choose the
folder and press **Watch**; every new model saved there while Meshwright is open opens by itself.

- Models already in the folder are left alone, and a model still being saved waits until it is
  finished. Only models and ZIPs open.
- If a whole folder of models is copied in at once, the newest three open and Meshwright says how
  many more arrived; open those with Open model.
- **Include subfolders** looks three folders deep. Meshwright's own folder cannot be watched.
- A model saved again under the same name opens as the new version, beside the tab of the old one,
  which keeps whatever you did in it.
- **Watching: …** at the top shows the folder; click it to change or stop. The folder is watched
  again the next time Meshwright starts. If it goes away (a drive taken out), watching stops and says so.
- Nothing opens over a dialog or while a model pack or batch fix is running; the models wait and
  open one after another when it finishes. A ZIP or a scene with several models still asks which
  one to open, as it does when you open it yourself.
- What Meshwright saves into the watched folder itself (an export, a batch fix's copies, a model
  pack) is not opened again.
- With two Meshwright windows open, only one watches a folder: the other says the folder is
  already watched and new models open in the first. Stop watching there (or close it) to watch
  from the other one.

How the node reaches Meshwright: the window listens on this computer only, with a password that is
new each time Meshwright starts and that only your Windows account can read
(`%LOCALAPPDATA%\Meshwright\inbox.json`). Web pages cannot use it, and it opens model files on this
computer's own drives, nothing else. To turn it off, untick **Let ComfyUI and AI assistants send models
to this window** in Watch a folder.

Windows' **Open with → Meshwright** (or `Meshwright.exe model.glb`) also opens the model in the window
already open instead of starting a second one.

## Tabs — several models at once

Every model you open gets a **tab** along the top of the 3D view, with its name on it. Click a tab
to bring that model back exactly as you left it: the same camera, shading, detail, selected pieces,
colour and texture settings, and its last print check. Each model has its own undo history.

**Where a model opens**

- **Open model**, <kbd>Ctrl</kbd>+<kbd>O</kbd> or dragging a file onto the window opens it in a new
  tab. If the tab on screen is still exactly as it was opened (nothing changed yet), the new model
  takes its place instead, so trying a few files does not leave a row of tabs behind.
- A file that is already open is not opened twice: its tab comes to the front.
- **New** in the top bar, <kbd>Ctrl</kbd>+<kbd>N</kbd>, or the **+** at the end of the tabs always
  opens the next model in a tab of its own. If you cancel the Open dialog, no empty tab is left.

**Working on several models**

- Start something long — a Repair, a Simplify, an export — and switch to another tab while it runs.
  It finishes on the model it was started on, never on the one you are looking at. A message tells
  you when it is done, and that model's tab gets a small mark until you look at it.
- Big jobs run one at a time. Start a second while one is running and it says **Queued** and starts
  by itself when the first is done.
- Click a tab whose model is still being worked on and the view says so; the model appears as soon
  as the work has finished.
- A small **spinner** on a tab means that model is busy. A **dot** means it has been changed since
  it was opened. A small **down arrow** means it has been put away on disk to save memory, because
  you have not looked at it for a while; clicking it brings it back in a moment.
- Hover over a tab to see its full file name, how many triangles it has and roughly how much memory
  it holds, and a small picture of it once you have looked at it.

**Arranging and closing tabs**

- Drag a tab left or right to move it. With more tabs than fit, the row scrolls: use the arrows at
  its ends or the mouse wheel over it.
- Close a tab with its **×**, <kbd>Ctrl</kbd>+<kbd>W</kbd>, or a middle-click on it. If the model has
  been changed, Meshwright asks first, because the changes and the undo history go with it. Export it
  first if you want to keep the result.
- <kbd>Ctrl</kbd>+<kbd>Tab</kbd> and <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Tab</kbd> go to the next
  and previous tab; <kbd>Ctrl</kbd>+<kbd>1</kbd> to <kbd>Ctrl</kbd>+<kbd>8</kbd> go straight to that
  tab, and <kbd>Ctrl</kbd>+<kbd>9</kbd> to the last one.

There is no limit on how many models you open. Each one takes memory, so the **Resources** panel
shows how many are open and how much memory they take together; close the ones you are done with
if the computer is running short. While a model pack is being made or a batch fix is running, the
tabs pause until it has finished.

**Your tabs come back the next time you start Meshwright.** Close the window with models open and,
when you start Meshwright again, the same tabs are there, in the same order, with the one you were
looking at on screen. Each model is exactly as you left it: its colours, paint, UVs, textures and its
whole undo history, so <kbd>Ctrl</kbd>+<kbd>Z</kbd> still steps back through your changes. The other
tabs wait on disk and open the moment you click them. The status line says how many came back.

If Meshwright stops unexpectedly (a crash, a power cut, Windows restarting), the same happens on the
next start, and a message says *Meshwright stopped unexpectedly last time*. Each model comes back as
it was after your last change; a change still being worked on when it stopped is not part of it.
If you do not want a model back, close its tab with the **×**: that deletes its saved copy.

If one model's saved copy is damaged (for example a file in it was deleted or cut short), that tab is
left out and a message names it, says which file is wrong and where its files are kept; the other
tabs still come back. Its original file is untouched, so you can open it again.

**A model in a window of its own.** Drag a tab down out of the row of tabs, or press the small **⧉**
beside its **×** (or <kbd>Alt</kbd>+<kbd>↓</kbd> on a focused tab), and that model opens in a window of
its own. Put the window on another screen and work on both models side by side: everything in that
window, from the panels to Undo, is about its model only. Its tab stays in the main window, in
italics; clicking it brings the window to the front. **Back to main window** in that window's top bar,
<kbd>Ctrl</kbd>+<kbd>W</kbd>, or simply closing the window puts the model back among the tabs, with
everything done to it. Models are opened, batch-fixed and watched for from the main window. A file
dropped on a model's own window opens in the main window. Closing the main window closes them all; the
models come back as tabs the next time.

**The window opens where you left it.** Meshwright remembers the main window's size and place, and
whether it was maximized, and opens the same way next time. A model's own window opens where the last
one was. If a screen is no longer there (a monitor unplugged), the window opens on a screen that is.

Closing a tab yourself always deletes its saved copy: only the tabs open when Meshwright closed come
back. Cuts drawn in **Draw cuts** and not made yet are not kept: closing their tab asks first, but
closing Meshwright does not, so press **Make**, or **Save these cuts…**, before you close it. Models from Meshwright 2.2.0 left behind by a crash are still offered back as before.

## The panel

The cards on the right run in the order the work is done, under a heading for each step.

| Step | Cards |
|---|---|
| **Inspect** | the readiness score · **Diagnostics** · **Measurements** · **Separate pieces** (shown only when the model is in pieces) |
| **Fix & shape** | **Repair** · **Orientation** · **Fix scale** · **Simplify** (fewer polygons) |
| **Surface & colour** | **Texture & PBR** · **Colour printing** |
| **Before you print** | **Print check** · **Pick the right filament** · **Stand for printing** · **Wall thickness** · **Jewellery** (rings for wax casting) |
| **Export** | **Export file** |
| **View** | **Lighting** |

Click a card's title to fold it shut or open it again. Diagnostics, Repair, Export file and
Separate pieces start open; the others start shut, so the panel stays short. Whatever you open
stays open the next time you start Meshwright. A card opens by itself when a result arrives in it,
so a repair started with <kbd>Ctrl</kbd>+<kbd>R</kbd> while Repair is shut still shows its report.

**Number boxes.** Type a number, or press the **−** and **+** inside the box. Hold a button to keep
going; <kbd>Shift</kbd>-click moves ten steps. With the box selected, <kbd>↑</kbd> and <kbd>↓</kbd>
move one step, and <kbd>Shift</kbd>+<kbd>↑</kbd>/<kbd>↓</kbd> or <kbd>Page Up</kbd>/<kbd>Page Down</kbd>
ten. The mouse wheel never changes a number: it scrolls the panel, so a value cannot change while you
scroll past it. A button goes grey when the number has reached its end.

## When a model opens: the alert

A model from an image or text generator often has open holes, faces turned the wrong way, or a base
that only touches the plate (round feet, a lumpy bottom: the first layer is a few specks of plastic,
which come loose halfway through the print). When a file opens with a problem like that, a card over
the model says so, one sentence for each, for example *3 open holes and an uneven base found*:

- **Fix it** repairs the model, and cuts a sliver off the bottom when it needs a flat base (at most
  2 mm, and never more than 5 % of its height), or turns it a few degrees when its flat base is
  tilted. It needs no printer. Each change is its own step, so
  Undo takes it back. The card then says what was done, with **Export…** and **Make printable…** for
  the next step, and **Save checkup report…**.
- **Export as it is** goes to Export file, for when you want the file anyway.
- **Show me where** lights up every problem spot on the model at once.

A size that looks wrong (a model 1 mm across, made in metres) comes first: the card offers **Put the
size right** instead, because the other checks mean little until then. A base too round for a small
cut sends you to **Stand it another way**. Small things (duplicate corners, unused points) do not
raise the alert; the Diagnostics card still lists them. **Don't show this when a model opens** turns
the alert off; the tick in the Health card turns it on again.

## The checkup report

**Save checkup report…** in the Health card saves everything Meshwright found as one web page, to
keep, send to a customer or a print shop, or print to PDF from your browser. It opens on any computer,
with the pictures inside it. It has:

- two pictures of the model, its size in millimetres, volume, surface, triangles, pieces, whether it
  is a closed solid, and its colours;
- every problem the checks found, worst first, in words;
- how it stands on the plate and how much would need supports, standing as it is;
- with a printer chosen in Print check: whether it fits, detail too fine to print, the thinnest wall,
  and the material, cost (at the price in Cost and time) and time, each with how far off it may be;
- the changes made in Meshwright since the file was opened.

It describes the model as it is when you save it, so save it after Fix it or Make printable to show the
model as it will print. Anything that cannot be measured says why (an open model has no volume to
price). Name the file *.json* to save the same report as data instead.

## Reading the diagnostics

The score ring gives you the verdict at a glance. Below it, every issue is listed with a severity dot:

- 🔴 **critical** — the model will fail or misprint
- 🟠 **warning** — expect artifacts
- 🔵 **note** — worth knowing

**Click any issue** to fly the camera to it. Exact locations are marked in cyan, with a translucent
sphere for the general area so even a single bad triangle is findable. Click again, press
<kbd>Esc</kbd>, or use **Clear** to dismiss.

**Re-analyse** (under the list) re-runs the checks on the current mesh at any time. **Save report
(JSON)** writes every number — diagnostics plus every operation applied — for a program to read; for
a person, use **Save checkup report…** in the Health card.

The **Measurements** card holds the numbers: faces, size, volume, whether it is watertight, and the
rest. Point at a name such as *Genus* or *Non-manifold* for what it means.

See [DIAGNOSTICS.md](DIAGNOSTICS.md) for what each check means.

## Repairing

Tick **Force watertight** (default) to allow the voxel rebuild as a last resort — it guarantees a
closed solid but smooths fine detail. Untick it if detail matters more than a guaranteed seal.

Press **Repair mesh** (<kbd>Ctrl</kbd>+<kbd>R</kbd>). Afterwards:

- **What was fixed** lists only the stages that actually changed something.
- **Before → after** shows each metric that moved, improvements in green.
- If issues remain, it says so — the report is measured on the repaired mesh, not predicted.

**Fix sliver triangles** appears only when slivers are present. It merges needle triangles into
their larger neighbours and flips cap triangles, leaving surrounding geometry in place.

If a repair would make things worse, Meshwright refuses it, keeps your previous state and offers
**Apply anyway**. That is deliberate — see [Safety](#safety).

## Smooth — even out a bumpy surface

A model made by AI often comes out lumpy: a surface that should be smooth is covered in small
ripples and dents. Open the **Smooth** card under Repair, choose a **Strength** (50% to start; 100%
is strongest) and press **Smooth surface**.

- The model **keeps its size**. Each pass takes the bumps down and then puts back what that took off,
  and whatever shrinking is left is measured and put back too: a closed model ends with the volume it
  had, an open one with its surface where it was on average.
- **Keep sharp edges** (on by default) leaves creases and corners where the surface really turns,
  more than 40°, sharp: their corners slide only along the edge. Ordinary bumps are not taken for
  edges, but on a very rough surface the steepest are, and stay as small nicks. Untick it to round
  everything: best for a rough figure that has no real edges.
- **Keep open edges where they are** (on by default) holds the rim of a model that is not closed
  still. Untick it to even out a ragged rim instead.
- Only the corners of the triangles move, and only across the surface, never along it, so a
  **texture and painted filament colours stay where they were**. The number of triangles does not change.
- The line under the button says **how far the surface moved**: the most and on average, in mm, and
  for a closed model how much the volume changed. **Undo** takes it back.

Smoothing does not close holes or fix broken edges: Repair first. A strong smooth softens fine detail
such as engraved letters along with the bumps; if it went too far, Undo and try a lower strength.

### Smooth only part of the model

To smooth a lumpy cheek and leave the eyes and the lettering alone, paint the part first:

1. Press **Paint an area** on the Smooth card and drag on the model. It is the same brush as in
   *Filament colours* and *Fur and hair*: **Brush size** is a share of the model's largest side, a
   ring shows it under the pointer, and a drag on empty space still turns the view. The painted part
   shows in light blue. **Esc** or **Stop painting** puts the brush away.
2. Tick **Rub out instead of painting** to take part of the area away again; **Clear area** takes all
   of it away. The line under the brush says how many triangles are painted.
3. Press **Smooth the painted area**. Only that area changes: the corners on its edge stay where
   they are, and the smoothing fades in from there, reaching full strength about halfway to the middle
   of the area, so no step shows where it ends. **The rest of the model does not move at all.**
   A closed model still keeps its volume, made up inside the area.

The area stays painted after smoothing, after Undo and after Redo, so you can smooth it again at
another strength. Any other change of the model (Repair, Simplify, turning it) clears it, as its
triangles may then be other triangles. An area so thin that every corner of it lies on its edge (a
single line of triangles) cannot be smoothed: paint a wider one.

## Separate pieces

Click a piece in the viewport to select it. **Shift-click** toggles pieces in the selection; click empty space to clear it. Selected pieces turn red and the list updates automatically. Drag to orbit as usual.

When a model contains several disconnected pieces they are colour-coded in the viewport and listed
with triangle counts and sizes. Tick the ones you want gone — they turn red — then **Remove selected**
(<kbd>Del</kbd>). <kbd>Ctrl</kbd>+<kbd>A</kbd> selects all; **Highlight** toggles the colouring off.

You cannot remove every piece.

**Right-click a piece** for what can be done to it on its own: **Move…**, **Simplify** (keep 50%,
25% or 10% of the polygons of *those pieces only*), **Merge into one solid**, **Keep only these** and
**Remove**. The menu's heading says which pieces it will act on.

### Weld selected — attach a loose detail

Models from AI generators sometimes come with a detail that only looks attached: an ear, a
tassel or a sword tip sitting a hair away from the body, as a separate piece. Printed like that
it falls off, or never prints at all. **Weld selected** attaches it, like a spot of hot glue.

Select the detail and the piece it belongs to (Shift-click), then press **Weld selected** next to
Remove selected, or right-click and choose **Weld together…**:

- **Attach to** — the piece the others are attached to; the biggest one selected to start with.
- **How** — *Bridge the gap* leaves the detail where it is and adds a short solid bridge where
  the two come closest (up to 20 mm apart). *Move it closer, then weld* first slides the detail
  up against the other piece, then welds it with a short bridge.
- **Weld size** — *Automatic* is a little thicker than your printer can print, so it holds:
  1.2 mm for a 0.4 mm nozzle, where the smallest that prints is 0.8 mm.
- **Weld spots** — 1 to 3. A long detail holds better with two or three.

The weld takes its texture and colours from the surfaces it joins, half from each, and nothing
else on the model changes. Afterwards the pieces are one piece in the list. Undo takes it off.

Attached is not the same as printable: if a detail is thinner than the nozzle can print (a paper-
thin flake, say), Meshwright says so after welding. **Thicken thin walls** in the Wall thickness
card can make it printable.

## Orientation

Turn on **Rotate** in the viewport toolbar (<kbd>R</kbd>) and drag the rings, or use **X / Y / Z +90°**
in the Orientation card. Rotation is instant in the viewport and turns the model itself, so every
export comes out turned.

## Cut — in two, or a flat bottom

The **Cut** card cuts the model with a flat plane, and closes the cut so each part is a solid of
its own. While the card is open, the plane shows in the viewport; drag it, or use the slider.
Further down the card: **Draw cuts** (several cuts drawn across limbs, each with its own joint),
**Fit test strip** (to find the gap your printer needs), **Split a figure**, **Flat bottom** and
**Fit your printer**.

**Cut into parts** is for a model too tall for your printer, or one that prints better in two
halves:

- **Direction** — *Across* (a level cut, the top comes off), *Side to side* or *Front to back*.
- **Height from the bottom** (or *Distance from the left*, *from the front*) — where the cut goes,
  in millimetres.
  Under it, the size of the cut face, which is where the two parts will be glued.
- **Keep** — *Both parts*, or only one of them. With both, the upper part is moved a little away
  (**Gap between the parts**, 5 mm to start), so they are two pieces: they appear in the pieces list,
  and right-click on one gives **Keep only these** to export it on its own.

- **Join the parts with** (with both parts kept) — *None*, *Pins*, *Dowels*, *Snap* or *Ball*, so
  the parts go back together in the right place:
  - *Pins*: a round peg stands on the lower part and the upper part has a hole for it. The gap
    between the parts grows by itself so the peg is clear of the other part.
  - *Dowels*: both parts get a hole, and the dowels are printed as separate small pieces beside
    the model, standing up so they come out round. Better for a part that must sit flat on the
    bed with its cut face down.
  - *Snap*: pins with a small ridge near the tip, and holes with a groove for it. Press the
    parts together until they click: they are made to hold without glue, but print one pair
    first to check the fit on your printer. The ridge stands 0.3 mm proud on a filament printer
    and 0.15 mm on resin (resin is brittle: press gently and straight). A very short pin has no
    room for its ridge, and the result says how long it needs to be.
  - *Ball*: a ball on a short neck stands on the lower part, and the upper part has a round
    socket whose mouth is a little narrower than the ball, so the ball clicks in and stays. The
    part then turns all the way round and tilts until the cut faces meet (the result says about
    how far; filing a bevel round the faces' edges lets it go further): for a posable
    arm, leg or head. The parts sit a little apart once joined (the result says how much), so
    they can move. A ball joint is for one limb: cut through one arm, leg or neck only. The ball
    is 4 to 16 mm across, worked out from the cut face or typed in **Size across**, and the part
    behind the cut face must be deep enough for the socket; where it is not, the result says so.
    There is no dovetail: across a flat cut it has to slide in from the side, which a cut through
    a figure rarely leaves room for. For a limb that tilts much further, see **The posable ball**
    below.

  Meshwright puts the pin where the cut face has the most room, and a second, smaller **key pin**
  as far from it as it can where the part behind is deep enough, so the parts cannot be put
  together turned round (untick the key pin for one pin only; if there is no room for one, the
  result says so, so mark the parts before you take them apart). If the cut goes through two
  legs, each leg gets a pin of its own, sized to that leg.
  **Size across** is worked out from the cut face (leave it empty), or type one, 2 to 20 mm.
  **Clearance** is the gap on each side between a pin and its hole: 0.2 mm on a filament printer
  and 0.1 mm on a resin printer to start, which is the same as the gap in the file, exactly. If
  your pins come out too tight, raise it by 0.05 mm and cut again, or find the right gap with the
  **Fit test strip** below: left empty, this box uses the gap you kept for that joint on your printer.
  Where the cut face is too narrow, or the part behind it too thin, for a hole with a sturdy wall
  round it (three of your printer's finest lines, at least 1 mm), Meshwright says so and changes
  nothing: move the cut to a thicker place, or cut without pins. *Cut to fit* does not add pins yet.

- **Label both cut faces** (with both parts kept) — the same letters are cut into both faces, so
  you can tell which faces go together once the parts are printed. Leave **Label** on *Auto* and
  each cut takes the next letter (A, then B, then C; Undo gives a letter back), or type your own,
  up to 8 characters. If the cut goes through two legs, each gets its own: C1 and C2. The letters
  are cut 0.6 mm into the face (0.4 mm on a resin printer), never raised, so the faces still meet
  flat, and each face reads the right way round when you look at it. **Letter size** is the
  largest that fits (up to 15 mm), or type one: 5 mm is the smallest that prints clearly in
  filament, 3 mm in resin. The letters keep clear of pins and dowels and of the face's edges;
  where there is no room, the result says so.

Press **Cut**. Everything the plane does not touch keeps its texture, colours and filaments
exactly; the new flat faces, holes and pins take the colour of the surface around them. A new face is
filled with even triangles, fine at its edge and larger inside, so it is easy to paint or sculpt
afterwards. Undo puts the model back together.

**Flat bottom** is for a model that wobbles on the bed or stands on a point or a curve (a ball, a
statue's round base). Choose how much to cut off (**Cut off the bottom**, 1 mm to start). The card says how big the flat
face it will stand on is: the bigger, the better it sticks to the bed. A very small one gets a
note to add a brim in your slicer, or to cut a little higher. Press **Cut flat bottom**; the part
below is thrown away. Undo puts it back.

If the model has holes where the cut goes, the cut face cannot be closed, and Meshwright says so
and changes nothing: run **Repair** first, then cut.

### Draw cuts — a line across a limb

For a wrist, a neck, a waist: draw the cut where you want it, choose a joint for it, look at what
Meshwright makes of it, and only then press **Make**. Open **Draw cuts** on the **Cut** card. Nothing
is cut until you press Make.

1. Press **Draw a cut**. Click one side of the limb, then the other. A line follows the pointer
   between the two clicks, and you can still turn and zoom the view. **Esc** stops. The cut goes
   through the model along your line, straight in the direction you are looking, so turn the view
   until the line lies across the limb. If the line runs straight away from you, Meshwright asks
   you to turn the model and draw it again.
   Without a mouse, **Or add a level cut without drawing** adds a level cut through the middle of
   the model, which you move and tilt by typing.
2. The cut appears on the model as it would be made: the outline of its face, a see-through sheet it
   lies in, and its joints. It starts with a **Locking tab**. The list under the button has a row
   for it: a tick, a name you can click to change (up to 40 characters), what its joint is, and the
   buttons **Change**, **Show** and **Remove**. **Show** takes the view to the cut; press it again,
   or **Esc**, to go back.
3. Draw as many as you like, up to 24 for one **Make**. Under the list, Meshwright says how many
   parts they give, for example *These 3 cuts give 4 parts.* Only ticked cuts are made.
4. Press **Change** to adjust a cut. Drag the round handles on the model, or type the same thing:
   - **Move from where it was drawn (mm)**, and two tilt boxes from -90 to 90 degrees (named for the
     way the cut lies, such as *Tilt up or down (°)* and *Turn left or right (°)*).
   - **Through this limb only** (to start with) cuts the one limb your line crossed: a hand hanging
     beside the hip is left alone. **Through the whole model** cuts everywhere the plane crosses it,
     as a waist cut through both legs. **Through the whole model, small bits left on** does the same, but
     does not cut off anything smaller than a fiftieth of the model: use it just over a rough base, or every
     stone that stands a little higher comes off as a crumb.
   - **Joint**: the choice below.
5. Each cut is checked as you change it. What is wrong is written beside the cut, or beside the
   joint it is about: **Needs a change.** means it cannot be made as it is; **Good to know.** is a
   note.
6. Press **Make** (it reads *Make 3 cuts*). Every ticked cut is made in one step. Each part is closed
   flat, each joint is put in, and the parts are moved apart: 5 mm to start, more where a peg needs
   room to come clear (the result says how far). Faces no cut touches keep their texture, colours
   and filaments. **Undo** puts the model back as it was, and your list of cuts with it.

The order of the list does not matter: every cut is planned on the model as it is now, so each plane
goes where you drew it. To cut a part again, make the first cuts and draw the next ones on the parts.

The joints are made for the printer chosen in **Print check**: filament or resin, how fine a line it
can print (the wall round a hole is three of its finest lines, at least 1 mm), and any gap you have
settled with a fit test strip (below). Its size does not matter here: to cut a model into parts that
fit a printer, use **Cut to fit**. With no printer chosen, Meshwright works for a filament printer
with 0.4 mm lines.

#### Let Meshwright suggest the cuts

**Suggest cuts**, at the top of **Draw cuts**, looks at the model from every side for the places where it
parts well: where it is narrow for the size of what it holds. It works on any shape, not only on a figure
standing straight: a character on a base, a scene with bags and props, an animal, a machine.

1. Tick **Posable balls for the head, arms and legs** first, if you want to pose the figure. Leave it
   unticked for a statue.
2. Press **Suggest cuts**. A large model can take a minute. Nothing is cut.
3. The cuts appear in the list and on the model, like cuts you drew. Untick or **Remove** the ones you do not
   want, and **Change** any of them: move it, tilt it, choose another joint. Then press **Make**.

What you can expect:

- **A base comes first.** It is cut off just above its top, so a figure's legs can come off too. Small things
  that stand on it (stones, a dropped can) stay on it.
- **The cuts work together.** Every one is tried on the model itself, with all the others, before you see it.
  None of them cross.
- **Each has the joint that fits:** a locking tab where there is room, else a pin, else none. A line says
  which parts are left to glue. A part that is too thin for a joint may take one if you print the model larger.
- **Some cuts are curved.** Where the narrowest way through bends, round a chin or along the crease of a
  shoulder, and a flat cut would be much larger, the suggestion is a curved cut, as if you had clicked the points
  round it yourself. It is in the list as a curved cut: drag its points to change it. Where a curved cut leaves no
  room for a joint, the flat cut there is suggested instead, if one works. A posable ball needs a flat cut, so with
  **Posable balls** ticked those places stay flat.
- **Names say what a part is, or only where it is.** *Head*, *Arm (left)*, *Leg (right)* and *Base* where that is
  clear; otherwise *Right side*, *Back* or *Top*. Left is as you look at the model from the front. Click a name to change it.
- **Some places are left out.** Where long hair joins a head to the shoulders, the cut there goes through the
  neck and the hair together. Where even that does not free it (a hand holding the hair, say), a line says so:
  draw one cut at each place it is joined.
- **A tiny model gets few suggestions.** Cuts must stay half a millimetre apart, so on a model a few millimetres
  across most places are too close together, and a line says how big the model is. If it should be larger (a file
  made in metres opens tiny), put that right with **Fix scale** first.
- **No suggestions at all** means nothing narrow parts this model. Use **Draw a cut** or **Draw a curved cut** where you want one.

Press it again after you change the tick box or repair the model: suggestions you have not touched are
replaced, and the cuts you drew or changed stay.

#### Draw a curved cut

A straight cut does not suit every place. Round a shoulder, or along the edge of a collar, a curved cut
follows the line you choose.

1. Press **Draw a curved cut** and click on the limb where the cut should start. Go on round the limb, one
   click after another. A drag turns the model between clicks, as always. Each click leaves a numbered
   dot, and a line joins them; the side that will close the loop is lighter. Dots behind the model are
   faint. The line under the button says how many points there are and what to do next.
2. You need at least 4 points, and can have up to 60. Put them closer together where the line bends. Drag a
   dot to move it. **Take back the last point**, **Backspace** or **Ctrl+Z** removes the last one. **Esc** stops.
3. Close the loop: click dot 1 again, press **Done**, or press **Enter**. Meshwright moves your points onto
   the full model and works out the cut. If it cannot use them, it says why and leaves them where they are,
   so you can move or take back a point and press **Done** again.

The curved cut is then a row in the list like any other, with its curved face, its edge and its joints shown
on the model. The joints work as they do on a straight cut, but a ball joint and a
posable ball need a flat face, so they are for straight cuts only. Points are placed with the mouse; with the
keyboard alone, use **Or add a level cut**. In place of the move and tilt boxes, **Change**
shows the points by number:

- Drag a dot on the model to move it. If it is faint, turn the model to it first. The cut is worked out again
  when you let go.
- Choose a point, on the model or by its number, to **Add a point after it**, **Remove it**, or move it by
  1 mm towards one part or the other. With the keyboard, **Delete** on a number removes that point.
- If a change cannot be used, the row says why. Change the points again, or press **Put the points back**.

#### Keep your cuts, and use them again

**Save these cuts…**, under the Draw buttons, writes your cuts and their joints to a small file, without the model. It is
there after **Make** too, for the cuts you have just made. Use it to cut the same model again after a repair or a
new export, to make it at another size, or to cut a set of figures the same way.

**Open saved cuts…**, beside it, puts them in the list for the model on screen. Nothing is cut until
you press **Make**. What happens depends on the model:

- **The same model**, even moved or repaired: every cut is exactly where it was.
- **The same model at another size:** the cuts are moved to match, and joints you placed by hand are resized with it.
  The gap round them stays as it was, because your printer is the same.
- **Another model:** each cut goes to the same share of its width, depth and height, and Meshwright says so. Two
  figures are never quite alike, so look at every cut, and move what is in the wrong place.

Turn a model to stand the way the first one stood before you open the cuts. Cuts already in the list are not added
twice, even if their joints differ. If a file brings more than the 24 cuts that can be made at once, the rest come
unticked. The gap between the parts, the letters and the printer are not in the file: they stay as you set them. The file is plain text (JSON, usually named after the model with *_cuts* at the end), so
you can share it with the model.

### Choosing a joint

The **Joint** box on a cut has **Auto: locking tab**, **Auto: pins**, **Auto: dowels**,
**Auto: snap pins**, **Auto: ball joint**, **Auto: posable ball** and **None**. On Auto, Meshwright chooses the
places and the sizes. A cut you place by hand reads **Placed by hand**.

| Joint | What it is | What it is for |
|---|---|---|
| **None** | Flat faces with nothing between them | Parts you will glue |
| **Locking tab** | A flat tab on one part and a slot in the other. It goes in one way round only and cannot turn. It has a small ridge on both wide sides, so it can hold without glue (**Click ridge**, which you can turn off). Auto puts one tab on each separate outline of the cut | A statue or a fixed pose |
| **Pins** | Round pegs on one part, holes in the other | Parts that must line up; a little glue if you like |
| **Dowels** | Holes in both parts, and loose dowels printed beside the model | A part that lies with its cut face down |
| **Snap pins** | Pegs with a ridge that press into grooved holes | Parts you want to hold without glue |
| **Ball joint** | A ball on a neck that presses into a socket, so the part turns. The flat cut faces meet after about 16 to 19 degrees | A limb that needs a little movement |
| **Posable ball** | A ball whose two cut faces are rounded, so the limb tilts much further | An arm, a head or a leg you want to pose (see below) |

A ball joint and a posable ball join one limb, so their cut goes through that limb only, and the ball
is the only joint on its cut. A tab thinner than 3 mm gets a note that filament layers can part along
it. How well any joint holds, or clicks, depends on your printer, your material and your print
settings, and Meshwright cannot know them. Print one joint first, or a fit test strip (below).

### Placing joints by hand

Change a joint on a cut, or press **Add a joint**, and the cut's joints become yours: they stay where
you put them, starting from where Auto had put them. **Back to Auto** gives them back to Meshwright.
Press a joint's name to open it:

- **Kind**, and for a posable ball its **Fit** (below).
- Where it is: two boxes named for the way they move it (*Side to side (mm)*, *Front to back (mm)*,
  *Up and down (mm)*), measured from the point where the cut was drawn. Or drag the joint's handle on
  the model. A tab also has **Turn (°)**.
- Its size: **Width** and **Thickness** for a tab, **Size across** for a pin, dowel, snap pin or ball
  (**Ball size** for a posable ball), and **Depth**. Leave a box empty and Meshwright works it out for
  that place; each box shows how large it can be there, for example *4 to 6.7 fits*. A tab may be 4 to
  60 mm wide, 2 to 30 mm thick and 3 to 40 mm deep; a pin, dowel or snap pin 2 to 20 mm across; a ball
  4 to 16 mm.
- **Clearance, each side (mm)**, from 0 to 1 (0 to 0.6 for a posable ball). Empty uses the gap a fit
  test strip gave for your printer, or else the usual one: 0.2 mm for filament and 0.1 mm for resin.
  **Find your gap with a test strip** goes to the strip below.
- **Swap which part has the pin** (or tab, snap pin, ball): on Auto the peg is on the part that stays,
  unless only that part is thick enough for the hole; then it is on the part that moves. Dowels have none.
- **Remove this pin**. One cut takes up to 24 joints.

Two joints too close together, or too close to the edge of the face, are refused with the reason:
the wall round a hole must stay three of your printer's finest lines, at least 1 mm.

### What the cuts save

**Work out the savings** (under the list, once every ticked cut can be made) compares the model as it
stands with the parts the cuts would make, each laid the way up that needs the fewest supports, as
**Stand for printing** finds it. It measures the space under overhangs: faces that face down at less
than 45° from level on a filament printer (30° on resin), times how high they are above the plate.
It says, for example:

*Space to support: about 69% less (55.4 cm³, was 178.4 cm³).*
*Tallest part: 170 mm (the model is 188 mm tall now).*

(Those figures are for one test figure, to show the form.) It also says what turning the whole model its
best way up, with no cut, would need, so the cuts are not given the credit for that. This is not what
your slicer will use: supports in a slicer depend on its own settings, and a part may need more supports
than the whole did, in which case it says so. A model that needs under 0.5 cm³ of support gets no
percentage. If you change a cut afterwards, the answer is marked out of date: work it out again. It
can take a few seconds.

### The posable ball

A posable ball is a ball on a thin neck, with both cut faces shaped round it: a rounded hollow in the
body, and the limb's end rounded to sit in it, so the limb can tilt a long way and turn. The ball is
pressed straight into a socket in the limb, and the parts pull straight apart past it. In **Fit**:

- **Poseable**: a close fit, meant to hold a pose. The gap each side is 0.15 mm in filament and 0.1 mm
  in resin.
- **Free**: a loose fit, so the limb swings. 0.35 mm each side in both.

Meshwright puts the ball where the cut face has most room, about half as wide as the limb, on the part
that lets the limb tilt further (**The ball is on** says which, and lets you choose). Which limbs take it:

- The ball is 4 to 16 mm across and has a wall round it (three of your printer's finest lines, at
  least 1 mm). On a 0.4 mm filament printer the limb must be at least 6.7 mm thick for **Poseable** and
  7.1 mm for **Free**; on a resin printer 6.2 and 6.7 mm. A thinner limb takes a pin, and the message
  gives the exact thickness for your printer.
- A plain round limb up to about 65 mm across took it in Meshwright's checks; past that the neck would be
  very long, and Meshwright says to cut at a narrower place or use a locking tab or pins.
- There must be enough material behind the cut on both parts for the hollow and the socket: where there
  is not, it says how much it needs. A neck thinner than 3 mm in filament gets a note that it can snap
  along its layers (a ball under about 7.5 mm).

**How far it tilts.** Press **Check how far it moves** in the cut's row: Meshwright measures the parts,
not the plan, and says how far the limb tilts each way before something touches (*Tilts 37 degrees
every way and turns all the way round*, or a range where it depends on the way it leans), whether it
turns all the way round, and whether the limb pulls straight off. A ring on the model shows how far the
limb can reach. On plain round test limbs from 7 to 60 mm across it measured 32 to 53 degrees each way: more on a thicker limb, more for Poseable than for
Free, more in resin than in filament. A sleeve, armour or an armpit on your own model can stop it sooner,
and the measurement counts them. This is geometry measured on the model: whether a printed joint holds
a pose is not something Meshwright can measure.

**The gap at the edge.** Where the limb is round, the gap at the edge of the joint was 0.4 to 1.4 mm in
the same checks. An **oval** limb, wider one way than the other, leaves a much wider gap on its narrow
sides, because the rounded end has to clear the widest way: 9 mm for a 24 by 12 mm oval, 16 mm for 40 by
20 mm. Meshwright says about how wide it will be, beside the cut, when it is over 1.5 mm. A cut at a rounder place gives a smaller gap.

**Letters.** An AI assistant can ask for matching letters on drawn cuts (**Connect an AI assistant**); the
window has no box for it. A posable ball's cut gets none, because both sides are rounded where they meet.

Print one joint, or the fit test strip for the posable ball, before the whole figure. The gap that
holds a pose on one printer and one filament may swing or jam on another.

### Fit test strip — find the gap your printer needs

How tight a joint is depends on your printer and your material. The fit test strip is one small print
with the same joint at five gaps, numbered 1 to 5. Try each, say which number fits best, and Meshwright
keeps that gap for that printer and that joint. Open **Fit test strip** on the **Cut** card.

1. Choose your printer in **Print check** (**Choose printer** on the strip takes you there). The gap is
   kept for that printer.
2. Choose the **Joint**: locking tab, pin, dowel, snap pin, ball joint, **Posable ball: Poseable** or
   **Posable ball: Free**. A line says the gap in use now: *the usual one*, or *from your test strip*.
3. Press **Make the strip**. It opens in a tab of its own, in millimetres, and the model you were working
   on is not changed. Save it, or open it in your slicer, like any model. The strips measured from 38 by 22 mm to 81 by 39 mm across (the locking tab's is
   69 by 69 mm) and 12 to 23 mm tall; if one is bigger than your plate, Meshwright says so.
4. Print it as it lies: a bar with five holes, and a peg (or one for each hole) to try in them. Nothing
   needs supports.
5. Back in Meshwright, under **I have printed it**, try each hole and press the number of the one that
   fits best. What *fits best* means depends on the joint and is written there: for a locking tab, the
   lowest number that goes in by hand, one way round only, and does not wobble; for the posable ball,
   Poseable, the one that still turns by hand and stays best where you leave it. Your answer is kept at
   once.
6. If none suits, press **All too loose** or **All too tight**. Nothing is kept and what you kept before
   stays as it was; Meshwright offers **Make the next strip**, with other gaps. If the best one is number
   1 or number 5, the end of the strip, that number is kept as the best so far and a next strip is
   offered to see whether a gap further on is better. **Change my answer** lets you answer again, and
   **Use the usual gap again** forgets what you kept for that joint on that printer.

The five gaps are 0.05 mm apart on each side for filament and 0.025 mm for resin, round the usual gap
for the joint (0.1 to 0.3 mm for a filament pin, for example). A gap is never below 0, nor above 1 mm
(0.6 mm for a posable ball). The gap is kept for the printer and the joint, and stays after you close
Meshwright. Every cut on that printer uses it: **Draw cuts**, **Split a figure** and the plain
**Cut into parts**, unless you type a clearance of your own there. The gap is for the material and print settings you print the
strip with: another filament, or a resin, may need a strip of its own. A strip you made and did not
answer waits for you: **Answer it**.

### When a cut cannot be made

Meshwright says so before you press Make, beside the cut, and the **Make** button waits with a line such
as *Neck cannot be made yet*, then the reason. If a problem shows only when the parts are put together,
every cut is refused by name and nothing changes. The usual reasons:

- **The plane misses the model, or only touches it.** Move it so it passes through.
- **The model is open, or inside out, where the cut goes.** Run **Repair** first.
- **Two cuts cross inside the model, or are too close for anything to be left between them.** Move one,
  or make one first and draw the other on the parts.
- **A part is still joined somewhere else** (an arm resting on a hip). Add another cut there.
- **Another piece of the model reaches across the cut.** Many figures are made of separate pieces that
  overlap. They stay together when you cut, but a piece that lies on both sides of a cut holds the parts
  together: move the cut, add another, or join the pieces first with **Make printable**. A piece loose
  inside a hollow needs a cut through the whole model.
- **A part would be held between two cuts**, with no way to take it out, or held at both ends by
  joints that face different ways. Turn one of the cuts a little, or choose **None** for one.
- **A joint does not fit**: too close to the edge or to another joint, a locking tab in a face too narrow
  for one, a peg too long for the material behind the cut, or two holes from different cuts that run into
  each other. The message says what to move, shorten or choose instead, usually a pin or **None**.
- **A ball or posable ball**: its cut must go through one limb only, and the ball must be the only joint.
  A limb too thin or too wide for a posable ball is covered above. Where the model's surface folds over
  itself at the cut, a posable ball may not be possible: move the cut a little along the limb, or use a
  locking tab or pins.
- **More than 24 cuts.** Make these first, then draw the rest on the parts.

Untick a cut to leave it out of Make, and the rest are made.

### Split a figure — head, arms and legs

A character is easier to print in parts: each lies on its flat cut face, needs fewer supports,
and an arm or a head on a ball joint can be posed. Open **Split a figure** on the **Cut** card.

1. Press **Find the head, arms and legs**. Meshwright looks the figure over and lists one cut
   for each part it finds: the **Head** through the neck, each **Arm** and each **Leg** at its
   narrowest place near the body. "Left" and "right" are as you look at the figure from the
   front. Nothing is changed yet.
2. **Show** puts the cut's plane on the model and marks the part it cuts off. The plane may pass
   through other parts too (a hand hanging beside the hip); only the marked part is cut.
3. Untick any cut you do not want, and choose the join for each: **None** (to glue), **Pins**,
   **Snap pins**, **Ball joint**, **Posable ball** or **Dowels**. Meshwright suggests a ball joint
   for the head and the arms (the ball turns, and tilts until the cut faces meet) and pins for the
   legs, which carry the figure's weight. A **Posable ball** tilts much further, for a limb you
   want to pose: it is made as **Poseable** (a close fit, see **The posable ball**) for the
   printer chosen in **Print check**, and the row says how far it tilts, measured on the parts. A
   limb too thin or too wide for it is refused by name.
4. Press **Split into parts**. Every ticked part is cut off, closed flat, joined as chosen and
   moved a little away so the parts stand apart. It is one step: **Undo** puts the figure back
   together.

Then **A printer for each part** on the **Export file** card can send each part to its own
printer. Splitting works best on a figure that is one closed shape. A model with holes is told
to run **Repair** first. Every cut is tried on the model before it is listed. A limb joined to the
body in a second place (a hand on a hip) is left out of the list, and a line above the list names it
and says what to do: usually **Draw cuts**, with one cut at each place it is joined. For a model that is
not a figure, or one standing on a base, use **Suggest cuts** in **Draw cuts** instead. A cut through a limb too thin for its join is
refused by name, with nothing changed: untick it or choose another join. An arm hanging so close
to the body that a level cut would fall well below the shoulder is cut at the shoulder instead,
by a slanted cut that runs in the gap beside the body. An arm that touches the body along its
side is cut level, which may be a little below the shoulder; to cut it higher, untick it and cut
it by hand.

### Fit your printer

For a model bigger than your printer. Choose your printer in **Print check** first; the Cut card
then says whether the model fits it as it stands, and if not, how many parts it needs, for
example *cut into 4 parts (2 side to side × 2 front to back)*.

- **Cut to fit** makes those cuts: the fewest straight cuts that leave every part small enough
  for the plate (5 mm is kept free round the edge for a brim) and the printer's height, with
  equal parts along each direction. Every cut face is closed, as with Cut. The parts are moved a
  little apart. Tick **Label the cut faces** and both faces of every joint get the same label
  (A, B, C…; A1, A2… where one cut makes several joints, as on a grid of cuts), so the parts are
  easy to match up once printed.
  It also works on a model already in parts (cut before, for a bigger printer, or made of separate
  pieces): only the parts too big for this printer are cut, each on its own, and the others are
  left exactly as they are. Labels carry on from the last letter used. A cut part that then needs
  more room is set down to the right of the others. If one part cannot be cut, Meshwright says
  which and why, and changes nothing.
- **Lay out on the plate** puts the parts flat on the plate, 5 mm apart, turning one a quarter if
  it fits better that way. When one plate is not enough, the next plate is laid beside the first.
  Pieces that touch or sit inside each other (an eye in a head) stay together as one part.
  It also works on any model made of several pieces, not only one you cut.

Both are one Undo step each. To keep the parts apart in your slicer, export **3MF** with **Each
part its own object** ticked (it shows when the model has more than one piece): each part arrives
as an object of its own.

When Lay out on the plate needed more than one plate, that export saves **one 3MF per plate**,
beside the name you chose: *Robot - plate 1 of 3.3mf*, *Robot - plate 2 of 3.3mf* and so on.
Open each in your slicer and print it on its own; each arrives laid out as it was here, on the
printer and filaments you already have set up in the slicer. (A single file with several plates
would have to be a slicer project, and opening one replaces your printer and filament settings
with the ones inside it, so Meshwright does not make one.) If parts have been moved off their
plates since, or you save with a different **Model made in** setting, they are saved together in
one file instead, and Meshwright says why. **Open in slicer** always sends one file.

The cuts follow the model as it stands now: turn it first if it would fit better lying down.
Parts are told apart by the boxes round them, so the two halves of a slanted cut, whose boxes
overlap, count as one part. **Print check** judges a model in parts part by part: it fits when
each part fits the plate.

## Plinth — a base with a name

The **Plinth** card, under Cut, stands the model on a base. Choose a shape (**Round**, **Rectangle**,
or **Follow outline**, the model's own outline seen from above), how far the plinth reaches beyond the
model (**Margin**) and how tall it is (**Height**), then press **Add plinth**.

The model sinks into the plinth (**Sink into plinth**, half a millimetre unless you choose deeper)
and is cut flat where it touched, so model and plinth are one solid: it prints in one go and stands
steady. Parts standing side by side, two feet or two figures, share one plinth. If the model barely
touches the plinth, or a foot hangs just above it without touching, the card says so: sink it a
little deeper and it reaches. Every face of the model above keeps its
texture, colour and filament. The top edge of the plinth has a small chamfer.

Type a **Name** (up to 24 characters) and it goes on the top of the plinth, in front of the model,
**Raised** or **Engraved**; the plinth grows to fit it. Letters smaller than your printer can make
clearly (5 mm on a filament printer, 3 mm on resin) are refused. With filaments chosen in Colour
printing, the plinth and the name can each have a filament of their own: raised letters in a second
colour need only one filament change. Raised letters in the plinth's own colour are hard to see in
the Shaded view; switch the view to **Clay**, or give them a filament of their own, to check them.

**Name on: Front side** puts the name on the plinth's front side instead (the side facing you on the
printer's plate), raised or engraved the same depth, and wrapped round the curve on a round plinth.
The plinth does not grow for it, so it must be tall enough: the hint under the letter size says
about how tall for your name (for 6 mm letters, 9.5 mm; 11 mm with a g or a y). The usual 5 mm
plinth is too low. If the name does not fit, the card says how tall the plinth
must be, or how small the letters must be, or suggests the top. A name in a filament of its own on
the side means a filament change on every layer the letters cross, so on a filament printer the
top is quicker.

Not happy with it? Change the settings and press **Update plinth**: the new plinth takes the last
one's place (if the new one cannot be made, the old one stays). **Undo** takes it off. A plinth is
never put under another: to change one added a few steps back, Undo back to it first.

A model with holes where it touches the plinth is asked to be repaired first (**Repair**); parts at
different heights (cut apart, or laid out on plates) are refused.

## Hollow — less resin, with drain holes

On a **resin** printer a solid figure uses a lot of resin. The **Hollow** card, under Plinth, makes
it a shell instead: a skin of resin all round, the inside empty, and **drain holes** so the liquid
resin inside can run out after printing. (On a filament printer you do not need this: the slicer
already fills the inside with sparse infill. The card says so when your printer in Print check
prints with filament.)

1. Choose the **Wall** thickness. 2 mm is the usual for resin; a thinner wall can crack while it is
   washed. Anything from 1 to 10 mm.
2. Press **Work out saving**. Nothing changes yet: the card says how much resin the model takes now
   and hollow (before supports), the share saved, the money at the resin price you gave in Cost and
   time, the thinnest wall it measured, and how many hollows and drain holes there will be.
3. Choose the **Drain hole size** (3 mm unless you change it) and **Holes per hollow**: **2: lowest and
   highest** (the default) puts one at the lowest point, near the build plate, where the resin
   drains, and one at the highest to let air in. Resin makers ask for at least two.
4. Tick **Add plugs** if you want a plug for each hole, printed beside the model. They are 0.1 mm
   smaller than the hole all round; glue them in after washing and curing.
5. Press **Hollow**. The outside of the model is unchanged except at the holes, and its texture,
   colours and filaments stay. **Undo** puts it back solid.

To put a hole somewhere else as well, press **Add a drain hole** and click on the model where you
want it. Each click makes one hole straight in through the wall (each its own Undo step), until you
press the button again or **Esc**. A click where there is no hollow behind the wall is refused.

The wall is measured after hollowing, not assumed. If the model is nowhere thick enough for a hollow
at this wall, the card says so; try a thinner wall or print it solid.

**Warnings to read:**
- **Hollow underneath, open towards the build plate.** On a resin printer that space pulls like a
  suction cup each time a layer peels, and can tear the print off. Stand the model another way up
  (Stand for printing), or add a drain hole into that space.
- **Parts hidden inside the model**, such as an eye modelled inside a head, are taken out when
  hollowing: in the hollow they would be loose. The log says how many.
- A model with a **closed space inside it already** is not hollowed again: press Add a drain hole and
  click on it to let the resin out of that space.

The model must be a closed solid; if it is not, the card asks you to **Repair** it first. **Make
printable** can do this step too: tick **Hollow for resin** (it only runs for a resin printer).

## Fix scale — a model in the wrong units

A model file does not say which units its numbers are in. Meshwright reads them as millimetres,
as slicers do, so a model made in **centimetres** opens ten times too small, one made in
**metres** a thousand times too small, and one made in **inches** 25.4 times too small. Some come
the other way, ten or a thousand times too large.

The **Fix scale** card (under *Fix & shape*) shows the size now. Choose how the model was made —
*Made in centimetres (×10)*, *Made in metres (×1000)*, *Made in inches (×25.4)*, *10 times too
large (÷10)*… or *Another amount…* — and the line under the list shows the size it will become.
**Fix scale** applies it. Only the size changes: the faces, the colours and the textures stay
exactly as they were, and <kbd>Ctrl</kbd>+<kbd>Z</kbd> puts it back.

When a model opens at a size that cannot be millimetres — 1.5 mm or less along its longest side,
or over a metre — the card opens by itself, says what the model probably is (*"If it was made in
metres, it is 150 mm along its longest side"*) and has that choice ready, marked *Likely*. To give an exact size
instead, type it under **Or make the longest side (mm)** and press **Set size**.

Do this first, before repairing or checking walls: every measurement after it depends on the size.

## Simplify — fewer polygons

The **Simplify** card lowers the polygon count. (It is not *Reduce colours*: that is in Colour
printing and changes only the colours.) Pick an engine, set a target, press **Reduce polygons**.
Presets go from 500 to 50k, or type an exact face count. The result line reports the surface deviation in millimetres — the honest measure of what
you lost. It is measured from the surface to the surface (a good result reads a few tenths of a percent) and both ways, so detail that melted away (thin fingers, claws, sharp edges) counts too, and
when that is most of the gap the line says **Detail was lost**: undo and try a higher face count. Smart retopo
builds up to three quad layouts at once and keeps the one closest to your model; the log says what it tried.
Full guidance in [REDUCTION.md](REDUCTION.md).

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
model. Colour, roughness, metallic and occlusion maps are baked; a normal map is not, because its
colours only mean something on the layout it was made for. It adds under a minute on a five-million
face model, and Undo brings the old texture back with the old model.

## Textures

Meshwright keeps whatever textures came with your model, and keeps them lined up through
repair and reduction.

**What it picks up on open.** Textures baked into the file (GLB, glTF, FBX) are read from
the model's own material. Textures the file only points at — an OBJ with its `.mtl`, or a
folder of PNGs beside the model — are found by name, including the layouts Meshy, Tripo,
Sketchfab and Blender export: `model.png`, `*_baseColor`, `*_Normal_OpenGL`, `*_Roughness`,
`*_AO`, and packed `*_ORM` / `*_metallicRoughness` maps, which are unpacked into their
separate channels. It also looks in `textures/`, `images/`, `materials/` and `.fbm`
subfolders. If a file both declares a texture and has a stray image sitting beside it, the
one the file declares wins.

**Repair and Simplify keep the mapping.** Texture coordinates travel with the model through
every operation, and the model stays a proper welded solid while they do — repairing or
decimating a textured model does not turn it into a pile of pieces, and the diagnostics
score reflects the real geometry. Worst-case drift after decimating to a fiftieth of the
original face count is under half a texel on a 2048 px map.

**Unwrap UVs** builds a fresh layout for a model that has none. It does not change the
geometry at all: a watertight model stays watertight and its score does not move. If the
model already has UVs, Meshwright asks first — a new layout invalidates any texture that
was painted for the old one.

Unwrapping reports what it produced: how many **islands** the layout has, how many
**seam edges**, the atlas size, and whether the texture density came out even. An uneven
result — some parts of the model getting noticeably more texture detail than others —
means the shape is hard to flatten; it is a warning, not a failure, and the layout is
still usable. Meshwright re-splits and retries automatically to get the evenness it can.

Dense models are fine: a 327,000-face model unwraps in about two seconds. If the
unwrapper cannot produce a usable layout at all you get a message saying so, not a
crash — **Simplify** the model first, then unwrap.

**If your textures look flat or missing**, check what came with the file. Some
generators — Meshy and Hi3D among them — put a 2×2 placeholder inside the FBX and ship
the real 2048px maps as separate PNGs beside it; Meshwright ignores the placeholder and
uses the real files. And a model can simply have no UV coordinates: an untextured
"generate" export from Meshy has none, and nothing can map a texture onto it until you
**Unwrap UVs**.

**Load image and make PBR maps** derives normal, roughness, metallic, ambient-occlusion and
height maps from any photo or texture.

Tick **Image tiles seamlessly** if your source is a repeating material — the edges are
then blended so it tiles without a visible join, and the surface detail carries across
them. Leave it off for a photograph or a texture painted for this particular model;
treating those as tiling stamps a hard fake ridge down all four borders of the normal
map.

**Displace** pushes the surface out along the height map, in millimetres. It moves real
vertices, so it shows detail on a dense model and almost nothing on a low-poly one — the
**Height** button in the viewport shows the map itself either way.

Tick **OpenGL normal map** for Blender, Unity and most other programs; untick it for
DirectX-style maps (Unreal, 3ds Max).

**Export maps** writes every channel plus a transparent UV guide you can open as a layer
in Photoshop or GIMP; **Reload maps** picks your edits back up. **Save baked GLB** writes
one self-contained file with the maps embedded.

Anything Meshwright writes out has its seam gutters padded — the colour at the edge of
each UV island is bled outward into the empty space around it, so the texture does not
show dark fringes along the seams when a renderer filters or mipmaps it.

## Colour printing

For printers that hold more than one filament — a Bambu Lab P3C with its seven heads, or any
printer with an AMS. Open the **Colour printing** card on a model that has colour: a texture,
vertex colours, or parts in different materials.

A 3MF opens in its colours too: one painted in Bambu Studio, Orca Slicer, Creality Print or
PrusaSlicer shows each filament in the spool colour saved in the project, and one with colours
or materials from a design program shows those. If a painted 3MF does not say what colour its
filaments are, each filament is shown in a stand-in colour of its own so you can still see
which parts are which.

**Two ways to print colour.** At the top of the card, **How to print the colours** offers:

- **One filament per colour** — the model's colours are reduced to as many filaments as you load,
  and each colour prints in one of them. Best for models with a few clear colours: a figure with
  a red coat, black boots and white gloves. This is described first, below.
- **Full colour (mix C, M, Y, white and black)** — almost every colour of the model is printed by
  mixing thin layers of cyan, magenta, yellow, white and black, the way a paper printer mixes ink.
  Best for textured models with shading, skin, gradients and many colours. See
  [Full colour](#full-colour-mixing-c-m-y-white-and-black) below.

With **One filament per colour**, the card reads top to bottom in the order you use it:

1. **How many filaments** — how many to use for this print. The choices follow the printer chosen
   in **Print check**: an A1 mini with its AMS lite offers 2 to 4. **Filaments it holds** says how
   many your printer really takes at once; change it with − and + (two AMS units: 8). Press **+**
   beside the choices to use more filaments than the printer holds: the print then stops for you to
   swap spools by hand, and Meshwright tells you how often (see *Filament changes* below). Up to
   32 filaments, the most Bambu Studio and Orca Slicer can paint; past 16 the list of filaments
   becomes one compact row each, and hovering over a row shows what it covers.
2. **How to group colours:**
   - **Keep shades together** (the default). Light blue, dark blue and navy all become one blue.
     If there are filaments to spare, the colour with the most variety gets a second one.
   - **Closest match.** The nearest colours to the original, even if two of them are shades of
     the same colour.
   - **Plain primary colours.** Standard red, blue, yellow, green, black, white.
   - **Only use filaments I own** — list your spools and only those colours are used.

   **Which colours to keep** when the model has more than the printer holds: *the biggest areas*
   (a small detail can lose its colour to a second shade of a large one) or *the most different
   colours* (colours that look alike are combined first, so a small red is kept ahead of a second
   blue). Choose the second when a small detail matters.

   Anything you have already painted by hand counts as the colour you gave it, so you can paint a
   detail and reduce again without losing it.
3. **Smallest colour detail** — patches smaller than this are merged into what surrounds them.
   0.8 mm suits a 0.4 mm nozzle; set 0 to keep every speck.
4. **Reduce colours.** The viewport shows the model as it will print, and the card lists each
   filament with its colour, name and share of the surface.

**Colours from a picture.** A figure made from a picture (in Tripo, say) often comes out with duller
or different colours from the picture it was made from: an orange suit where the picture is pink.
Under Reduce colours, open **Colours from a picture**, keep **How many colours** at *As in the
picture* (or choose a number), and click **From a picture…** to choose the picture. Meshwright paints
the model in only the picture's colours, in the places the picture shows them:

- It counts the picture's colours, with the shading and shine of one colour counted as that colour:
  a toy in black, white, pink, yellow and cyan gives five.
- It turns and sizes the model until its outline matches the figure in the picture, then gives every
  part the picture can see the colour there. Parts the picture cannot show (the back, inside the
  arms) take the colour of the area they belong to.
- The card shows the model's outline drawn over your picture, how well it fits, and the colours with
  their share of the figure. One undo step takes it back; Export and Open in slicer work as after
  Reduce colours.

It works best with the whole figure on a plain background, seen as in the picture the model was
made from, and the model standing up. When the outline or the colours do not line up (a different
figure, a mirrored picture, a model lying down), each colour of the model gets the most alike colour
of the picture instead, and the card says why and what to do. A picture with a scene behind the
figure is refused: remove the background first (a PNG with a transparent or plain background works).

**Filament changes.** Under the list, Meshwright says how often the filament changes while the
model prints, counted layer by layer on the model as it stands, at the layer height set in Print
check. If the model uses no more filaments than the printer holds, every change is automatic. If
it uses more, it says how many spools you will swap by hand, at what heights, and which filaments
to load at the start. When each layer is a single colour, those swaps fall at set heights: add a
filament change at each in the slicer's layer slider. It is an estimate: a slicer can order the
colours differently or add a prime tower.

**Load your printer.** Under that, Meshwright says where each filament goes, named as your printer
names it: "AMS 1, slot 2", "MMU3 slot 3", "Tool 4". Set the same in the slicer's filament list.
When the printer in Print check is one of **My printers** with its spools listed (the first spool
is in slot 1, the second in slot 2, and so on), each filament goes where a spool of its colour is
already loaded, so you reload as little as possible. Each slot says what to do: already loaded, a
near shade is loaded (check it is the one you want), load this colour, or swap out the spool that
is there. Press **Use my loaded spools** under "Filaments I own" to reduce the colours to the
spools you have loaded. It replaces your list; **Put my list back**, just below, brings your own
list back.

**Purge.** On a printer with one nozzle, every change pushes the old colour out before the new one
prints clean. How much depends on the two colours: a pale colour after a dark one takes far more
than the other way round. Meshwright prices each change by its own pair of colours, from about
0.2 g to just over 1 g of PLA each, and says which pairs cost most. Cost and time adds the same
amount. An MMU3 purges a set amount each change, and a tool changer barely purges at all. Merging
two near colours saves the most; in the slicer, flushing into infill or supports saves more.

Click a colour to change it to the spool you will really load. **Merge** prints one filament's
areas in another. Notes under the list say what was done for you: which colour was merged into
which when there were too few filaments, and how many specks were tidied away. Undo works on
all of it, and the colours stay in place through Repair, Simplify and rotation.

**When the automatic result is not right**, the tools under **Change it by hand** let you decide
for yourself. Nothing here changes the model's own colours, so you can always press **Back to
original colours** (the last button in that section) and start again, and every step can be undone.

- **Add filament** — a colour the model hardly has, such as red for a mouth or white for teeth.
  It starts unused; the tools below put it on the model.
- **Model colours → filaments** — the model's colours reduced to at most 32. Each chip shows
  which filament it is printed in. Click the ones that belong together, choose a filament, and
  press *Print the selected colours*. This is the quickest way to say "all of these greys are black".
- **Colour range** — choose where the hue starts and ends (or press a preset such as *Blues*),
  how strong and how bright the colour must be, and a filament. *Apply to whole model* sends
  everything in that range to it.
- **Paint on model** — choose a filament and a brush size, then drag on the model. Drag on
  empty space to turn the view as usual. While painting, <kbd>[</kbd> and <kbd>]</kbd> make
  the brush smaller and larger, and so does holding <kbd>Shift</kbd> while turning the mouse
  wheel; the ring on the model shows the new size at once. *Only paint over* limits the brush to a colour range,
  the selected colours or one filament, so you can be careless with the edges. *Fill patch*
  repaints one whole outlined area with a click. *Put back* is the eraser. Press
  <kbd>Esc</kbd> to stop painting.
- **Replace colour** — the brush's second mode, for grey patches on a yellow model and the
  like. Choose the colour to take away under **Replace** and the new one under **With**, then
  paint over the patches. Only faces in the *Replace* colour change, however wide the brush:
  the yellow around each patch, and every other colour under the brush, stays exactly as it
  is. A stroke that passes over none of that colour says so and changes nothing. Each stroke
  is one Undo.
- **Follow the shape** — for models with raised or carved details: letters, ornament, grooves.
  Meshwright finds each detail by its steep side (*Edge steepness* says how steep a side must be)
  and by how far it stands above or sinks below the surface round it, also for a detail on a
  detail, such as a letter on a raised disc.
  - *Fix stray colours* repaints small patches, up to the number of triangles you set, that a
    texture leaves across a detail's edge: purple teeth up the side of a grey letter, grey
    teeth out on the flat purple. With *Keep colour edges on the shape's edges*, a patch takes
    the colour round it on the same surface, never the colour over the edge. With *Sides take
    the colour of their detail*, a grey letter gets grey sides. Bigger patches are kept, so
    raise the number for wider strays.
  - *Colour the details* prints the raised details in one filament and the carved ones in
    another (or leaves either as it is). *Only details now in* picks, for example, the purple
    letters on a purple body. Then *Pick details on the model*: click a detail to leave it out,
    click again to put it back. Each click is one Undo.

Finish with **Tidy specks and edges** to remove stray dots the printer could not lay down.

Before exporting, check the walls in the **Wall thickness** card (see below) — a coloured print
needs them as much as any other.

Then **export as 3MF** with **Export colour 3MF** at the bottom of the card. Bambu Studio and Orca Slicer open it already painted, on the printer you
have selected there, using its filaments in the order shown in the card — *load these in this
order: 1 blue, 2 white, 3 red*. If the slicer's colours look different, that is only its filament
list: set them to match, or press **Sync** to read the real spools off the printer. Open the
3MF in Meshwright again and it shows the colours you exported it with. Bambu Studio may note that
*the 3mf is not from Bambu Lab* and loads *geometry data and color data only*: that is expected, as
the file holds the model, its painting and which filament each part uses, and the print settings
stay your own. OBJ keeps
the colours for other programs. An STL saved here remembers its colours for Meshwright itself — open it again and they are back — but slicers do not read colour from an STL, so print from the 3MF.

### Full colour: mixing C, M, Y, white and black

A printer cannot blend plastic in the nozzle, but it can print thin layers of different filaments
one on top of another, and from a little way off the eye sees the mix, like the dots in a printed
picture. Bambu Studio 2.9.2 and later does this itself with **mixed filaments**: a mix such as
*Cyan 70 % + Yellow 30 %* is a filament of its own in the slicer, and each layer of it is split into
thinner sublayers of each filament. With cyan, magenta, yellow, white and black loaded, that is
hundreds of colours from five spools. PrusaSlicer 2.9.6 and later mixes too, as **ColorMix**, but
with whole layers of each filament in turn instead of sublayers. White makes colours lighter and black makes them deeper, so
load both.

1. Choose **Full colour** under *How to print the colours*.
2. Check the filaments (the **Tools** block below, or the **Inks** with no printer chosen).
3. Choose **Colours**: *Auto* (as many as the model needs, up to 64, the most Bambu Studio takes)
   or 16, 32 or 64. Fewer colours means bigger even patches.
4. **Smallest colour detail** merges specks smaller than this, as in the other way.
5. Click **Make full colour**. There is no *Reduce colours* step: Meshwright takes the model's own
   colours (its texture or vertex colours), groups them, and gives each group the mix that prints
   closest. It is one Undo. It takes care to keep the model's colours apart:
   - A small colour unlike any other, such as a thin dark line or a badge, gets a colour of its own
     instead of printing in the nearest big one.
   - Two colours you could tell apart never print with the same mix. When both would, the smaller one
     takes the nearest mix of its own that is lighter, darker or warmer the way the model's
     colour is, never another hue, so shading stays shading.
   - Colours that look alike (a colour difference of 3 or less) share a mix and become one. A few
     shades still can: a lighter warm brown or a warm grey needs four filaments, and a mix holds
     three. The notes under the list say how many colours were kept and how many were joined.

The list then shows each colour with its mix, such as *C70 Y30* (hover for *Cyan 70 % + Yellow
30 %* and the colour it prints as), and how close the mix comes: *matches*, *close*, or *out of
reach* when it is more than 6 away (ΔE, the usual measure of how different two colours look; under
about 2 most people cannot tell them apart). A colour no mix can reach, such as a bright screen
green, keeps its hue and gives up some strength: a vivid violet prints as a softer violet, never
as a grey.

If no tool holds white (or black), a note says the colours will be weaker: no light tints and
pastels without white, no deep darks without black.

With a filament printer chosen in **Print check**, a **Tools** block shows that printer's tools,
one row each, under a line such as *7 tools · tool changer, about 6 s a change* for a Bambu Lab
P3C, or *4 tools · one nozzle, purges every change* for a printer with one AMS. Each tool starts
as Meshwright expects it to be loaded (cyan, magenta, yellow, white, then black; a seven-tool
printer keeps one for support and one spare). Set each row to what is really in it: **Colour**,
**Support**, **Spare** or **Off**, and click a colour tool's swatch to match your spool. Spools loaded
in another order, such as cyan in 1, black in 2 and magenta in 3? Move each with the **↑** and **↓**
arrows on its row to the tool it is in (a tool's nozzle size stays with the tool). The colour
tools are what the mixes are made from, so the recipes update as you change them. Mixing needs at
least two colour tools. Your choices are kept for that printer; **Reset to this printer's tools**
brings its own back. On a printer with one nozzle the card warns you first: every change of
filament purges plastic, and mixing makes many changes. A printer that holds one filament at a
time cannot mix at all, and the card says so.

With no printer chosen, or a resin printer, the **Inks** row shows the filaments you would load
(cyan, magenta, yellow, white and black to start with); change any of them to the colour of your
own spool, add more (up to 9) or remove some (down to 2). The first is tool 1: the **↑** and **↓**
arrows put them in the order your spools are loaded.

Switch the view to see the result on the model: **Model's colours** are the colours it came with,
**Printed colours** draws every colour as its mix really prints, **Layers** draws the filaments
themselves, and **Out of reach** marks the colours the loaded filaments cannot make.

**Layers** shows each mixed colour as the stripes of filament it is made of, at the layer height
and first layer chosen under *Export full colour* below: with Bambu Studio's mixed filaments, thin
sublayers of each filament inside every layer; with layer bands, one filament a layer in turn;
with dithered patches, the small scattered patches the file holds, at the patch length chosen.
It is drawn the way the slicer prints it. Each spot on the model takes the filament printed at its
height. With Bambu Studio's mixed filaments, each layer's sublayers go in tool order, the
higher-numbered tool on top, and the first layer is a single filament.

Slopes and tops come out as they do on the real print. A slope is a staircase of layers:
- **With Bambu Studio's mixed filaments,** each step shows the sublayer printed last. A flat top is
  that one filament, and an underside the one printed first.
- **With layer bands,** each step is its own layer's filament, so slopes show wide rings of each.

Which filament tops a mix therefore depends on the order the spools are loaded in, not on the mix:
a warm brown of cyan, magenta and yellow on tools 1, 2 and 3 has yellow tops. With Bambu Studio's
mixed filaments, when another order would bring the tops clearly closer to the model's colours, a
line under the cost line says so: *A flat top shows only one filament of each mix: the one with the
highest tool number. In the order C, Y, M, K, W, the tops come closer to the model's colours.* Hover it
for how close, now and in that order. **Use this order** renumbers your tools (or the filaments) that
way, and the line then tells you to move each spool on the printer to the tool now shown for it under
*What each tool holds* before you print. **Put back** undoes it. The mixes stay the same. The line does
not appear when the gain is too small to be worth reloading spools for.

That is why mixes look best on walls that stand within about 40° of upright. When much of the
mixed colour sits on flatter faces, the hint under the view says how much. Stand the model more
upright, or give those faces a filament of their own.

Under it, the **Seen from** slider starts at **As you zoom**:
- **As you zoom.** Zoom in and you see every layer and sublayer, with a faint line between layers
  as the real beads have. Zoom out and they blend smoothly into the mixed colour.
- **A distance**, from *Up close* (25 cm) through *Arm's length* (60 cm) to *Across the room*
  (4 m). This shows what your eye would make of the stripes from that far, however far you zoom.
  A repeat of about 0.2 mm (0.1 mm of each of two filaments) looks like one colour from arm's
  length. A repeat of 0.4 mm still shows stripes there.

It is a guide for normal eyesight. A light-coloured, slightly see-through filament can soften the
stripes a little more than shown.

With your printer's tools in use, one line under the summary says what mixing would cost: *Up to
2 changes a layer · about 25 min extra · 0 g purged* on a tool changer. A mixed colour changes
tool from layer to layer, so a tool changer adds seconds a change, while a single nozzle adds
about a minute and a little purged plastic each time. The backing chosen under *Export full colour*
is counted too: it prints on every layer, inside the walls. It is an estimate at the layer height set
in Print check; your slicer may order the colours differently.

When two recipes look almost the same (within 1 ΔE), Meshwright takes the one with fewer filaments,
and with black loaded, the one that uses black for a dark colour: fewer tool changes for a colour
nobody can tell apart. It never swaps in a recipe of another colour family, and never one that
would put a colour your tools can reach out of reach.

#### Printing it: Export full colour

Under the cost line, **Export full colour** saves a 3MF in one of four ways:

- **Bambu Studio mixed filaments** (recommended). Filament 1 in the file is tool 1 of your printer,
  filament 2 is tool 2, and so on (with no printer chosen, the filaments listed under Inks, in that
  order); after them come the mixes as Bambu Studio's own mixed filaments,
  and every part of the model is painted with its filament or mix. Bambu Studio then prints the
  sublayers itself. **Open the file on its own in Bambu Studio 2.9.2 or later, on an empty plate**
  (double-click it, or File > Open): added to a plate that already has something on it, the mixes
  are lost. Turn on **Mixed color sublayer** under Quality for the smoothest mixes; Bambu's guide
  suggests 0.2 mm layers with a 0.4 mm nozzle. When you save it in Bambu Studio, use **File > Save
  Project As**, so the file Meshwright wrote stays as it was. Snapmaker Orca's FullSpectrum edition
  reads the same mixes: there, bring the file in with **File > Import** on an empty plate and choose
  geometry only if asked, because opening it as a project would replace your printer settings. If
  the mixes do not appear, check the Bambu Studio version and that the file was opened on its own,
  or use layer bands.
- **PrusaSlicer ColorMix.** The same idea for PrusaSlicer 2.9.6 or later: filament 1 is tool 1,
  and so on, then one mixed extruder per mix. **Open it with File > Open Project** (Ctrl+O); dragged
  in, double-clicked or imported, it comes in without its mixes. Your printer settings stay as they
  are, but your printer in PrusaSlicer needs at least as many extruders as the file has filaments,
  and the extruder colours change to the filaments' colours so the preview matches. PrusaSlicer
  prints a mix as whole layers of each filament in turn (not sublayers), in a short repeat of its
  own close to the shares, so use layers of 0.15 mm or thinner (0.1 mm mixes best). The
  how-to-print file says how to set the backing inside the walls, and which extruder number each
  mix gets.
- **Layer bands, any slicer.** Each mixed part of the surface is cut into thin bands, one per
  layer, and each band is painted with the filament that layer calls for, in turn (70 % cyan with
  30 % yellow prints 7 layers of cyan to 3 of yellow in every 10). Bambu Studio, Orca Slicer and
  Creality Print open it painted. Set the slicer to **the same layer height and first layer**: any
  other height prints the colours in the wrong layers.
- **Dithered patches, any slicer.** Each mixed part of the surface is cut into small patches, one
  filament each, scattered so they never line up in stripes or columns: on the walls, patches one
  layer tall and a few millimetres long; on flat tops and gentle slopes, 1 mm squares. Each filament
  gets its share of the patches (70 % cyan with 30 % yellow is 7 patches of cyan to 3 of yellow).
  Unlike layer bands, **flat tops are mixed too**. Choose the **Patch length on walls**: *2 mm*
  blends soonest but leaves more start and stop marks on the walls, *8 mm* prints the cleanest
  walls but the patches are easier to see up close; *4 mm* is the middle, and a good start until
  you have printed a test. In the slicer the model looks speckled up close; a step or two back it
  reads as the mixed colour, sooner the shorter the patches. Every filament of a mix is used in each layer, so the cost line counts
  the changes as for mixed filaments. Set the slicer to the same layer height and first layer.

1. Choose the method, the **Layer height** and the **First layer** (and, for dithered patches, the
   **Patch length on walls**). The cost line above counts at these heights.
2. Choose the **Backing inside the walls**: *Auto* puts white behind a light model and black behind
   a dark one, which makes the colours stronger; or pick *White*, *Black* or *None*. With Bambu
   Studio mixed filaments and a printer that has a white tool and a black tool, there is also
   **White or black under each colour**: white goes under the light colours and black under the
   dark, so a model with both pale and deep colours gets the right one behind each. The file then
   holds the model as two parts: the backing most of the colours want, which also fills the inside,
   and the other backing, reaching 1.6 mm in under the colours that want it. The model must be
   closed (Make printable or Repair first). Bambu Studio's *Maximum width of a segmented region*
   **must** be 0.8 mm for this: left at 0, the mixes fill the whole model and there is no backing.
   Filament is very opaque, so expect a small difference, mostly in pale and very dark colours.
   Mid-tones that could take either get the backing of the colours round them, and details
   smaller than about 3 mm take the backing round them, so the file stays about the model's size.
   When it still comes out much bigger (a model whose colours change every few triangles), the card
   says so; choose *Auto* to keep the file small.
3. Click **Export full-colour 3MF…** and save it. The card lists the filaments by tool and the
   settings to make in the slicer; the same list is saved beside the file as *…-how-to-print.txt*.
4. In the slicer, make those settings before you slice: the object's filament set to the backing,
   and *Maximum width of a segmented region* set to 0.8 mm so only the outer walls are coloured.

Switching back to **One filament per colour** keeps the full-colour paint on the model until you
reduce the colours again. A 3MF holds at most 32 filaments, so the ordinary **Export** cannot save a
model with more colours than that. When you press it with more, a box says so and offers the two ways
on: **Export full colour** (mix them, as above) or **Reduce colours** to 32 or fewer. Choose one and it
goes straight on.

With mixed filaments and layer bands, layers mix on the sides of a model, not on its flat tops and
bottoms: a flat face is printed in one layer, so it shows one filament of its recipe. If much of a
mixed colour lies flat, or the model is too thin to hold a whole recipe, the card under the button
says so; turn the model so those colours are on its sides, or choose dithered patches, which mix
flat tops as well.

**Make calibration card…** (under *Calibrate to your printer*) saves a small card of towers, one for each of the main mixes your tools can make,
with a legend page beside it (*…-legend.html*) that says which tower is which, counting from the
small marker cube in one corner. Print it before a big model: it shows how each mix really comes
out on your printer and filaments. Look at, and measure, each tower on a side wall, not its top.

This is the first version of printing in full colour: print the card first, and follow the slicer
settings. The mixing predictions come from Prusa Research's
measurements of real prints (their prusa-fdm-mixer model, MIT licence), made on a Prusa XL with
Prusament and Fiberlogy PLA; other filaments and printers can differ a little. Calibrating fixes that.

#### Calibrate to your printer

Once you have printed the calibration card, Meshwright can learn how mixes really come out on your
printer and filaments.

1. Measure each tower on a side wall: with a colorimeter, or from a photo taken in even light (a
   light box, or daylight with no direct sun), all towers in the same sitting.
2. Under *Calibrate to your printer*, click **Calibrate from your printed card…** and choose the
   *…-card.json* file saved beside the card. A table lists every tower (the table calls them tiles,
   as the legend does).
3. Type each measured colour as *#RRGGBB*, or pick it, or paste a list into **Paste measurements**
   and click **Fill the table**, one tile a line: `A1 #2a8fb8`, or `A1 lab 52.1 -30.2 10.0` from a colorimeter, or
   `A1 rgb 42 143 184`. Measure the single-filament towers too: they tell Meshwright what your
   spools really look like.
4. Click **Fit** (it needs at least 6 of the mixed towers). Meshwright says how far off the
   predictions were before, how far they are now, and how far off it is on towers it was not fitted
   to: the honest figure for colours you have not measured.
5. If the fit is better, click **Use this calibration**. From then on Printed colours, Layers, the
   mixes chosen, the export and any new card use it, for that printer and those filaments.

A calibration belongs to one printer and one set of filaments. Change a filament and it is set aside
(the line under the heading says why) until you load those filaments again or calibrate anew. It was
measured at the card's layer height; a different height may come out a little differently, and the
line says so. **Stop using it** goes back to the published model.

## Fur and hair

In **Surface & colour**, open **Fur and hair**. Each fur area is a chip at the top, in its own
colour and filament; **Add area** makes another. Click a chip to change that area.

**Where it grows.** Under **Where**, pick a side of the model (Top, a side or the underside), or
paint it. To paint, open **Brush** and press **Paint on model**, then drag on the model. It works
as the brush in *Filament colours* does: **Brush size** is a share of the model's largest side,
**[** and **]** or **Shift + mouse wheel** change it while you paint, and the ring on the model
shows how big it is. Click another area's chip while painting to paint that one instead. Painting
over another area takes that part over. **Undo stroke** takes back the last stroke, and **Esc** stops.

**On one colour.** When the model has filament colours, **On colour** shows them as chips, as
*Replace colour* does in *Filament colours*. Pick one and the brush paints fur only on that colour.
Or press **Grow fur on all of this colour** to cover every part of the model in that colour at once,
with no painting (**Where** then reads *All of one colour*). The fill stays with the area: brush
strokes, made before or after, add to it, anywhere or on the colour you pick. **Any colour** lifts
the brush's limit, and choosing another **Where** takes the fill away.

The fur you preview stays on screen while you paint and change settings: each stroke or change
places the strands again, and the new ones replace the old when they are ready.

**How dense** sits under Where: strands per cm², up to 25,000 strands across all areas. If a stroke
or a setting would ask for more, the preview shows the area at the highest density that fits, moves
the slider there and says so. Paint a smaller area, or lower another area, to raise it again.

**How it looks** holds the style, length, thickness and the three sliders. **Preview fur** shows
the strands. **Apply areas** keeps the areas in model history. Use **Save fur 3MF** to save the
current settings for the slicer. Keep the editable session for changes.

**Repair first.** Strands are joined to the model as one solid, so the model must be closed.
Most AI-made models are not when they open. If yours is not, the card says so at the first
preview: press **Repair** in *Fix and shape*, then add the fur.

**Which changes keep the fur.** Repair, Simplify, unwrapping and thickening walls leave the
model where it is, so the applied areas stay and are placed again on the changed model.
Turning, moving, resizing, cutting and hollowing the model remove them, and the console
says so. **Undo** brings them back. So turn and size the model first, then add the fur.
Areas you have set up but not applied yet stay in the panel through the same changes, so
pressing Repair when the panel asks for it loses nothing.

Strands that would reach below the model's lowest point are left off, so the model still
stands on the plate. Fur for the underside is refused.

**How it looks.** These sliders shape bumps, spikes and bristles:

- **How dense** sets the strands per square centimetre, from a few to 300. Type an exact
  number in the box beside it. A new area starts at 40, with strands 0.8 mm thick at the
  root: a thick coat. Thinner strands fit closer together.
- **Placement** runs from **Even**, every strand about the same distance from its
  neighbours, to **Random**, where some bunch up and some leave gaps. Spikes start nearly even,
  bumps random; bristles start on an even grid, and moving the slider shakes them off it.
- **Strand length** runs from **Same**, every strand the full length, to **Varied**, each
  strand anywhere from the full length down to a little of it. Moving it never moves a strand.
- **Direction** runs from **Straight out**, each strand standing straight out of the skin, to
  **Stand up**, each strand leaning towards straight up, like fur brushed upwards. Strands on the
  sides then lean up instead of sticking out flat, so they print without supports. A new area
  starts halfway.

Spikes are solid strands, so they look like a brush or a pelt of quills. For soft fur, use
**Hair** (long strands you cut free) or **Fuzzy** (a fluffy surface the slicer makes).

Let go of a slider while the fur is shown and it is shown again with the new setting. Hair
and fuzzy skin have no placement or length sliders: hair lies in rows on the layers, and
the slicer makes fuzzy skin.

Apply the areas before checking printer fit, spool changes and cost. These checks use
the saved model unit and include the removable wall. The estimate treats strands and
walls as solid. Each area can use its own material and price per kg. Leave them blank
to use the body settings. Purge uses the body rate. Set the actual materials in the
slicer and check that the filaments bond. Fuzzy skin affects spool changes, but only
the slicer can estimate the extra texture. After editing, apply again before comparing
the estimate with **Save fur 3MF**, which saves the current draft.

For bumps, porcupine spikes and toothbrush bristles, choose the printer and nozzle in
**Print check**. **Adjust this area for nozzle** raises thin roots and tips to at least
two nozzle widths, rounding up to 0.1 mm. On a toothbrush grid it also lowers density
if needed to leave one nozzle width between roots. Preview the draft before applying.
Wider roots may reduce the strand count. This is a starting point for a test print.

To compare tips on a 0.4 mm nozzle, make the test files. This needs the ZIP install (the
folder with `install.bat` in it); the Setup install cannot make them yet. Open that folder
in File Explorer, click the address bar, type `cmd` and press Enter. In the black window,
type `.venv\Scripts\python -m scripts.make_fur_samples samples` and press Enter. Six files
appear in a new `samples` folder there.
The three `fur-tip` 3MFs use 0.4, 0.8 and 1.2 mm tips. Each has 16 bristles
on a 16 × 16 × 2 mm base. Assign both parts to the same spool, keep the base flat,
use 0.2 mm layers including the first and turn off adaptive layers. Check for 16 tips
at layer 40. After cooling, compare the height and separation of the printed bristles.

**Fuzzy** adds a filament colour and fuzzy skin marks to the selected body faces. Try an
upright side first. The preview grain is a guide. **Texture** sets how strong it is: **Felt** is
the slicer's usual fine texture, **Fur** shakes the walls further with closer points, and **Shaggy**
is the strongest, for a fluffy, brush-like look (it also asks for three walls, so the shake does not
open holes). These are starting points: print a small test piece and adjust the fuzzy skin thickness
to taste. The texture goes into the slicer through **Slicer settings** (below). The settings file
sets fuzzy skin to *None* (painted areas only); OrcaSlicer's *Disabled* would ignore the painting.
Check the outer walls in layer preview. The marked face
should be rough and the other walls smooth. If the marks are missing, use the slicer's
fuzzy skin brush on the coloured patch. If the file will not open, import a regular body
export and paint the patch by hand. GLB and STL do not carry fuzzy skin settings.

**Hair** is the way to soft, real-looking fur, as on the well-known "Hairy Lion" print. Paint the
sides of the shape where the hair should grow (not its top). Each strand is one line wide and one
layer tall, and goes straight out from the skin, all round the shape, to a thin wall that follows the
shape at the hair length and stands on the plate. The slicer prints the strands as bridges, with an
empty layer between rows, starting at least 2 mm above the plate so the lowest strands cannot sag onto
it. A new hair area starts at 150 strands per cm². Strands that would cross another, run back into the
model, pass a layer away from it, or reach over 60 mm are left out, and the card says how many.

The wall is a closed ring round the model when the hair goes most of the way round, or when a piece
of wall would stand tall and narrow. Hair on one side only gets a piece of wall with a short leg at
each end; print it with a brim so it stays on the plate. Two hair areas next to each other share one
wall, printed in the first area's colour, so give them the same length, line width and layers.
**Preview fur** shows the hair as printed with the see-through wall; the after-cutting view shows it
free. Keep the orientation and scale, match the layer heights and line width, and check the bridges in
the slicer's layer preview. After cooling, cut the wall away close to it with sharp scissors (a knife
pulls strands out), then brush the hair and shape it with a hair dryer, or a heat gun on low.

The same command also makes `hair-bridge-10mm.3mf`, `hair-bridge-20mm.3mf` and
`hair-bridge-30mm.3mf`. Start with 10 mm. Use one spool, 0.4 mm lines and 0.2 mm
layers including the first. Keep supports out of the gap. In layer preview look for
separate lines reaching the wall: five on each of layers 5, 25 and 45, and four, set half a gap
across, on layers 15 and 35.
Check that the wall stays attached and the strands stay separate after cooling.
Try longer spans only if the shorter ones print cleanly. Choose **Bridge sample**
in the Hair editor to copy the settings to the selected draft area. The strand count
on your model depends on the size and shape of the painted patch.

**Slicer settings.** Open **Slicer settings** at the bottom of the card, choose your slicer and press
**Show the settings**. Meshwright lists what the slicer must be told for the areas you have, each with
the reason. Hair needs the exact layer height, first layer and line width it was made with, supports
off (they would fill the gap under the hair) and **Avoid crossing walls** on. Fuzzy areas need fuzzy
skin turned on for painted areas, at the area's **Texture**. Spikes and bristles need no special
setting, only a look at the sliced preview, and the list says what to look for.

A 3MF cannot carry these settings into Bambu Studio: it opens a 3MF from another program as shapes and
colours only. So for **Bambu Studio, OrcaSlicer, Creality Print** and the other slicers built on them,
**Save settings file…** writes a small settings file (a *process preset*). It starts from the slicer's
own settings for the printer chosen in **Print check**, read from the slicer on your PC, and changes
only the settings in the list. Use it once:

1. In the slicer, choose **File → Import → Import Configs…** and pick the file.
2. Choose the new process, named after the one it starts from with **- Meshwright fur** added, for
   example *0.20mm Standard @BBL P3C - Meshwright fur*.
3. Open the fur 3MF and slice it.

For PrusaSlicer and other slicers, set the listed settings by hand.

## Skins and inside — several materials in one model

For a printer that holds **two or more filaments**. The **Skins and inside** card, under Colour printing,
prints a model in different filaments from its outside to its inside: a ball with a soft TPU skin on a hard
PLA inside, or three skins of different colours.

1. Choose where the **first skin** goes. **Keep the size** takes every skin from the model itself.
   **Add on the outside** puts the first skin round the model as a coat, so the model grows by it on every
   side: a 2 mm coat makes it 4 mm wider, deeper and taller.
2. Type each skin's **thickness**, from 0.6 to 10 mm. A skin is the same thickness all round. **Add a skin**
   puts another one between the last skin and the inside, up to six. The **Inside** is all the rest.
3. For each part, choose the **material** and the **filament number**, which is the filament's place in your
   slicer's list. Two parts may use the same filament.
4. If you like, note an **infill** and a **nozzle size** for each part. These cannot go in the file, so the
   card lists them after saving for you to set in the slicer.
5. Press **Show the parts**. The model is drawn cut open with each part in its colour, and the card says how
   much of the model each one is. Nothing is changed. Press it again, or choose another view, to put it
   away. The small colour box changes the colour shown here; the printed colour is the filament you load.
6. Press **Save 3MF**. The file opens in Bambu Studio and Orca Slicer as one model in named parts, each with
   its filament.

Then, in your slicer:

- **Check the filament of each part.** The parts are listed under the model in the Objects list.
- **Infill.** Click each part in the Objects list and set its sparse infill density.
- **Nozzle sizes**, such as 0.2 mm outside for detail and 0.6 mm inside to fill faster. This needs a printer
  and a slicer version that can use two nozzle sizes in one print. The nozzle goes with the filament, so the
  same plastic in two nozzles is two filament numbers.
- **Two different plastics may not stick to each other**, and PLA and TPU stick badly. Turn on **Use beam
  interlocking** for the model, which locks them together where they meet. A 3MF cannot turn it on for you
  without also replacing your printer settings, so Meshwright tells you instead.
- **TPU.** Use a 0.4 mm nozzle or bigger, and check in your printer's guide how to feed it. Soft TPU often
  cannot go through a filament changer.

Good to know:

- Where the model is too thin for all its skins, the inner ones stop. If a part has no room anywhere, the card
  says so and saves the parts that fit. If only one part is left, nothing is saved.
- A coat closes openings narrower than twice its thickness. If that shuts air inside, the card says so.
- Round a sharp edge a thin skin can come out a little thinner than you typed, more so on a big model. The card
  gives the thinnest place when it is noticeably under. On a very big model the thinnest skins are refused, and
  the card says how thick they must be: 0.6 mm works up to about 290 mm each way.
- A big model with thin skins can take a few minutes and about 4 GB of memory. Thicker or fewer skins are quicker.
- A model in several pieces gets its skins round each piece. Pieces hidden wholly inside another are left out.
- If pieces run into each other, such as an arm pushed into a body, they are made one in the file, so the skins go
  round them together. Your model is not changed. When Meshwright cannot tell, the card asks you to make them one first: select them in
  **Separate pieces**, right-click one and choose **Merge into one solid**.
- The model must be a closed solid; if it is not, the card asks you to **Repair** it first. A model with
  a closed space inside it is refused. One hollowed with drain holes is only its wall, so there is no inside left
  to fill: use it as it was before hollowing.
- Filament colours painted in Colour printing are not used in this file: each part is one filament.
- Keep your original model. If you open the saved 3MF in Meshwright, it comes back as the whole model you
  started from, without any added coat.

## Wall thickness

In **Before you print**, for every model, coloured or not. A wall thinner than two lines of plastic
prints with gaps, or not at all.

**Check walls** measures how thick the model is everywhere and tells you the thinnest place and
how much of the surface is under the limit. Leave **Thinnest wall allowed** empty for 0.8 mm, which
is two lines of a 0.4 mm nozzle; for a wider nozzle, type twice its width. Click *Where the walls are
too thin* to light those places up on the model.

**Thicken thin walls** is offered once a check finds walls too thin. It moves the surface outward
only where it is too thin, and any filament colours stay where they are. It works a step at a
time: one press adds at most half the limit (0.4 mm with the usual 0.8 mm limit, one nozzle line)
to any wall, and the movement is smoothed and eased out at its edges, so spikes, claws and fins get
sturdier without turning into blunt stubs. A wall that was nearly thick enough reaches the limit in
one press; for the very thin ones the card offers **Thicken again**. If the model has open edges,
run **Repair** first: a wall with a hole in it has no inside to measure. Razor-thin edges of a blade
are left sharp, and the card says so if anything is still thin.

If the card says **the model is too small to print, not too thin**, the file was made in metres or
inches and has arrived a fraction of a millimetre tall. Type the size its longest side should be
(a likely size is filled in for you) and press *Set size and check walls again*. Only the size
changes; Undo puts it back.

## Exporting

In the **Export file** card, pick the **format** — STL, OBJ, OBJ with the colours inside, OBJ as quads, PLY, OFF, GLB, glTF or 3MF — and what
the model was **made in** (millimetres, centimetres or inches) so it is scaled correctly, and leave **Rest on build plate** ticked to centre
it in X/Y and drop it to Z = 0. **Export** (<kbd>Ctrl</kbd>+<kbd>S</kbd>) writes the file; STL is
binary. Files are named `<original>-GS-<timestamp>-fixed.<ext>` by default, so an export never
overwrites the model you started from.

A model file does not say what it was made in, so **Model made in** is yours to set, and each open model
keeps its own: the box changes as you change tabs, and it is remembered after you close Meshwright. A file
you open starts with the unit of the model you were looking at. When that is not millimetres a notice says
so (*Opened as inches, like the last model*); if it is wrong, change the box, or the print comes out 25
times too big or too small. A fit test strip is always in millimetres.

OBJ, GLB and glTF carry your texture coordinates and maps out with the model. STL, PLY, OFF
and 3MF have no way to store them, so those are written as geometry only — which is what a
slicer wants anyway.

**OBJ — colours inside (full colour)** writes one file with a colour on every point of the model and no texture
beside it, the same kind of file as Tripo's *Export Vertex Colors*. Bambu Studio and Creality Print read those
colours and, as the file opens, show a window where you match them to the filaments you have loaded. It takes the
colours from the texture, from the model's own colours, or from the filament colours you painted. To choose the
filaments here instead and have the print open already painted, use Colour printing and save a 3MF.

### “Saved, but this is not a printable solid”

Meshwright measures the mesh as it writes it and says so when the result is not a closed volume.
This matters because a slicer fills the **inside** of a solid: an open surface has no inside, so it
is sliced as a single-wall shell — one perimeter thick, no infill — whatever the infill setting says.

| Warning | What it means | What to do |
|---|---|---|
| *not a closed solid — N edges are open* | The mesh is a surface, not a body | Press **Repair**, then export again; the diagnostics must say watertight |
| *encloses no volume* | The surfaces lie on top of each other | The source model has zero thickness — give it thickness where it was made |
| *hollow with walls averaging X mm* | It is a genuine shell, thinner than a nozzle can fill | Correct for vase-mode prints; otherwise thicken it |

Inside-out models are turned the right way out on the way to the file, so a mesh a slicer used to
read as a cavity comes out as a solid.

### A printer for each part

A model in two parts or more (cut on the **Cut** card, or one that came in pieces) shows **A printer for
each part** at the bottom of the **Export file** card. Use it to print some parts on one printer and the rest
on another: a face on a resin printer for its detail, the body on a filament printer for its size.

1. Open **A printer for each part**. Each part is listed with its size; **Show** marks it in the view.
2. Choose a printer for each part. Your own printers (**★ My printers**) come first; every part starts on
   the printer chosen in **Print check**.
3. Press **Save one file per printer** and choose where. Meshwright writes one file for each printer chosen,
   named after the model and the printer, for example `robot - Creality K1 (3 parts).3mf`.

A filament printer gets a 3MF with each part as its own object and its colours kept; a resin printer gets
an STL, shape only, because resin prints one colour. A part bigger than its printer's plate, even turned, is
still saved, and the result says which one: choose a bigger printer for it, scale the model down, or cut
that part smaller. Over 64 separate parts is too many to list: join the small pieces first in **Separate
pieces**, or export the whole model to one printer with **Export**.

## My printers — your own machines first

Every card that needs a printer uses the one chosen in **Print check** (Maker, then Model). Keep
the printers you own in **My printers** and they come first in that list, with a row of buttons
above it, so choosing one is one click.

- **Add one:** choose the printer in Print check and press **☆ Add to My printers** under Model.
  It moves to the top of the list as **★ My printers**.
- **Give it your details:** press **Edit…**. Give it a name you know it by ("Bench K1"), the nozzle
  fitted now, a layer height if you like, the **spools loaded** (colour, material, and what a 1 kg
  spool costs) and your **price per kilogram** (or per litre for resin). Cost and time uses that
  price whenever its own price box is empty. List the spools in slot order: Colour printing
  puts each filament where its colour is already loaded (see **Load your printer**).
- **Two of the same printer:** press **☆ Add another**; the second is named "Creality K1 (2)" until
  you rename it.
- **Not in the list?** Press **Not in the list? Create your own**. Give its name, filament or
  resin, the build size (width, depth and height in mm) and the nozzle (or, for resin, the pixel
  size in µm). Every check uses it like any other printer.
- **Edit the list…** shows them all, to choose, edit or remove. If you remove the printer in use,
  Print check goes back to the printer it was based on.

My printers are kept on this PC, not in the model, so Undo does not touch them. AI assistants can
read and change the same list (see [MCP.md](MCP.md)).

There are now about 57 filament printers in the list. Each multi-colour machine says how it holds
filaments (AMS-style units, an MMU, a tool changer, or both), how many as sold and at most, and
where those numbers come from.

## Cost and time

The **Cost and time** card, under Print check, answers "how much filament, how much money, how long?"
before you open a slicer. It uses the printer chosen in Print check.

For a filament printer, choose the **material** (PLA, PETG, ABS, ASA, TPU, PC, PA), the **infill** (15 %
is what slicers use by default) and your **price per kilogram**. You get the grams and metres of
filament, the money, and the print time. For a resin printer: millilitres of resin, the money at your
price per litre, and the time, which depends on the model's height rather than its size.

How it works: like a slicer, Meshwright puts a solid shell around the outside (two walls on the sides,
five solid layers on top and three underneath) and fills the inside at the infill you chose. It weighs
that at the material's density. Time is how fast that printer lays plastic on average, plus a moment
per layer. Each number comes with how far off it may be, about a quarter for material and a third for
time, because only a slicer plans every line. Supports are not counted yet.

A painted model adds its **filament changes**: the plastic pushed out to clean the nozzle at each
change (purge) and the time spent swapping. Both depend on the printer: a tool changer such as the P3C
barely purges and swaps in seconds; a single nozzle with an AMS purges each time and takes about a
minute. You can change the purge per change.

**Match my slicer.** Slice this model once in your slicer and type in what it says for the model's
weight and the print time. Meshwright learns how far off it was for that printer, and from then on its
estimates for that printer come much closer. **Forget** goes back to the defaults.

The model must be a closed solid to be weighed; if it is not, press **Repair** first.

## Compare printers — which one to use

With more than one printer, the **Compare printers** card, under Cost and time, puts the model on
them side by side: all of **My printers**, or up to eight you choose. Press **Compare**. For each
printer it says:

- whether the model **fits** its plate (each part on its own, if the model is in parts), and if not,
  the size at which it would;
- how much **detail** is finer than that printer can make, and how much is thin enough to break;
- for a painted model, whether it **holds all the filaments** or how many spools you swap by hand;
- the **material, money and time**, as Cost and time works them out (with the material and infill
  chosen there, and the price kept with each of My printers, or else the price typed there).

Above the list, Meshwright says which printer to use and why: one that fits first, then one that
keeps all the detail, then the fewest swaps by hand, then the cheapest (when every printer has a
price) or the quickest. **Use this printer** chooses it in Print check.

The detail figure is quick, to choose between printers. For the full check on the printer you
chose, use **Print check**. Comparing changes nothing on the model.

## Stand for printing — which way up

Some surfaces face down too flatly to print on thin air: the printer needs supports under them, which
cost material and time and leave marks. The **Stand for printing** card, under Print check, shows
them and finds the way up that needs the fewest. Choose your printer in **Print check** first: a
filament printer can print a slope up to 45° from level without supports, a resin printer 30°.

- Tick **Show overhangs** to colour the model, with a key under it: **Needs supports**, **Close to the
  limit**, and **Island**, a marker on a point that starts in mid-air (the tip of a spike pointing down) and needs
  a support of its own. Beside it are the area to support (its footprint on the plate, in cm²), the
  print's height and the number of islands. The colours follow every turn and edit while it is on;
  they cover the model's own colours and pieces, so untick it to see those again.
- Press **Find the best ways up**. Meshwright tries about 160 ways of standing the model and offers
  up to three, each with its numbers beside how it stands now:
  - **Fewest supports**: the least area to support;
  - **Balanced**: supports and print height together (a shorter print is a quicker one);
  - **Steadiest** (filament: the most area on the plate) or **Gentlest layers** (resin: the smallest
    flat layers to peel off the film).
- Press **Use this** on the one you want. The model turns, with its texture and colours, and one
  **Undo** takes it back. Nothing turns until you choose.

A way that would balance on an edge is never offered, nor is one taller than your printer can build. A
model in several parts is stood as one piece; the card says so. Cut it first, in **Cut**, if you want to
stand each part its own way.

The support figures are for comparing ways up, not a slicer's estimate: a support that would land on
the model itself is counted as if it reached the plate.

## Make printable — every step in one go

The **Make printable** card, under Stand for printing, runs the usual steps for the printer chosen in
Print check, one after another:

1. **Repair**: closes holes and turns wrong-way faces round, unless the model is already a closed solid.
2. **Size**: checks that the size looks right.
3. **Walls**: thickens walls too thin for the nozzle (or too fragile for a resin printer). When only
   a trace of the surface is too thin (under 0.1 %), the whole model is not thickened for it (that
   takes long and seldom helps): the step says **Your call**, with how much, and **Open Wall
   thickness** shows where. A thin tip or prong there may snap; thicken it from that card. Thickening
   also stops once a pass makes little better.
4. **Stand for printing**: turns the model the way that needs the fewest supports. It is off until
   you tick it, because which side faces up is your call (a face you want smooth, say).
5. **Flat base**: a model that only touches the plate (round feet, a lumpy bottom) gets a sliver cut
   off the bottom, the least that gives it enough to stand on: 25 mm², or less for a small model. At
   most 2 mm comes off, and never more than 5 % of its height; a model that would need more is left
   as it is, with buttons to Stand for printing and Plinth. A model on a flat base that is a few
   degrees off (it touches along one edge, and the rest of the base would print in the air) is cut
   up to where the base ends when that is a sliver, or else turned, up to 5°, so the whole base sits
   on the plate; nothing is cut then. Filament printers only: resin prints stand on supports.
6. **Cut to fit**: for a model too big for the printer, cuts it into the fewest parts that each fit,
   closes every cut face and lays the parts out on the plate, as **Cut to fit** on the Cut card does.
   It is off until you tick it, because a smaller size may suit you better (type it in **Longest
   side** instead). A model that fits is left alone, and of a model already in parts only those too
   big are cut.
7. **Hollow for resin**: for a resin printer, hollows the model with drain holes to save resin. Off
   until you tick it.
8. **Colours**: a model with colours of its own (a texture or painted colours) is painted with as
   many filaments as the printer holds (as many as you set in Print check, if you changed it), so
   the slicer opens it in colour. The texture is kept, and the Colours card can change the filaments
   afterwards. A model you have already painted, on the Colours card or in full colour, is left as it
   is. A resin printer, or one that holds a single filament, is left alone.
9. **Print check**: checks that the detail will print on that printer.
10. **Cost and time**: the filament or resin, the money and the time, using the material and price from
   the Cost and time card.
11. **Open in slicer**: saves a copy and opens it in your slicer, as **Open in slicer** in the Export
    file card does. It uses the slicer chosen there if it suits the printer (a resin slicer for a resin
    printer), or else the first one found. It does not open a model that is not ready: when a step did
    not work, the size looks wrong, or the model is too big for the printer. Off until you tick it.

Untick any step you do not want. Press **Make printable**, and the card shows, for each step, what it
did: **Done**, **Nothing needed**, **Kept as it was** (the change would have made the model worse, so
it was not made), **Not measured** (the size looks wrong, so the answer would mean nothing), **Your
call** or **Failed**, with the reason and buttons to the card where you can act.

It never changes what the model means without asking. A model whose size looks wrong (made in metres,
say) is only pointed out, unless you tick **Put the size right**. To give it a size of your own, type
the **Longest side** in millimetres.

Each change is its own step in the history, so **Undo** takes them back one at a time. Thickening walls
can take a few passes, each its own step; cutting to fit is two (the cut, then laying the parts out);
the card says how many presses that is. **Stop** finishes the
step under way and stops there; what was done stays done, and pressing Make printable again carries on.

## Open in slicer

Under **Export** in the Export file card, **Open in** lists the slicers installed on your PC. Choose
one and press **Open in slicer**: Meshwright saves a copy and starts the slicer with it. A filament
slicer (Bambu Studio, OrcaSlicer, PrusaSlicer, Creality Print and others) gets a 3MF that opens with
its filament colours; a resin slicer (CHITUBOX, Lychee, Photon Workshop) gets an STL. The size
setting and **Rest on build plate** are taken from the card, as for Export.

A model painted in **Full colour** is saved for mixing, with the settings under *Export full colour*:
Bambu Studio gets its mixed filaments (with white or black under each colour where the printer has
both), PrusaSlicer its ColorMix extruders, and the other slicers layer bands (or dithered patches, if
you chose them). The steps to take in the slicer appear under *Export full colour*, as after that
button. In Bambu Studio, open it on its own as a project, on an empty plate.

A model whose colours are shown but not painted yet (a textured model, say) goes to the slicer in one
filament, and the card says so: **Make full colour** or **Reduce colours** first. A full-colour 3MF
Meshwright saved opens again already painted in full colour, so you can send it straight on.

The copy is kept in Meshwright's own folder (`%LOCALAPPDATA%\Meshwright\For slicer`) and cleared
after two weeks. Save your project in the slicer, or use **Export** for a copy of your own. A slicer
installed while Meshwright is open appears after **Look again**.

## Model pack — everything for a website in one folder

When the model is finished, the **Model pack** card (under Export file) makes one new folder with
everything a web page, shop listing or video needs. Tick what you want, choose a background, press
**Make model pack…** and pick where the folder goes. It is named `<model> - model pack`, and a
second pack never overwrites the first.

Models from AI generators often come with names like `tripo_3a5f-44c1-9e0d-4433`. Type a better
one in **Name**, say `samurai-model`, and the folder and every file in it use it: `samurai-model -
model pack`, `samurai-model.glb`, `samurai-model.stl` and so on. Leave it empty to keep the file's
own name. Each open model remembers the name typed for it.

| Folder | What is in it |
|---|---|
| `model/` | The fixed model as GLB and OBJ with their textures, 3MF for slicers and STL |
| `pictures/` | 4K pictures from nine sides (front, back, both sides, four corners and the top), landscape 16:9 (3840 × 2160) and portrait 4:5 (2160 × 2700). Also `mesh-16x9` and `mesh-4x5`: the mesh itself from the front and the side, every triangle's edges as light lines over the model in dark grey, on a dark-grey background — to show the topology to a buyer or a client. A model of more than two million triangles is left out of these (the lines would be closer than a pixel), and the card says so |
| `turntable/` | A full 8-second turn as MP4, 16:9 for YouTube and web pages and 9:16 for Shorts, Reels and TikTok, plus the same turn as animated WebP and GIF |
| `web/` | A light copy of the model for 3D viewers on web pages, and `preview-3d.html` to try it by double-clicking |
| `brand/` | Your background picture and logo, when you have set them (see below) |
| `index.html` | All of it on one page, with the code to put each piece on your own site |

The pictures and the turntable are drawn by the 3D view, so they show the model exactly as it looks
on screen: textures, filament colours and the light you set. While they are being drawn the view is
covered; leave the model as it is until the pack is done. On a large model the pack takes a few
minutes. **Cancel** stops it and removes the half-made folder.

With **transparent background** ticked, the pictures have no background at all — ready to drop on
any page — and the colour you choose is used for the turntable. Tick **Also make a .zip** for one
file to send or upload.

**Your own background and logo.** Under **Background and logo**:

- Choose **Picture** in Background and pick a picture (PNG, JPEG, WebP or BMP). It is drawn behind
  the model in every picture and video, scaled to fill the frame, instead of a plain colour.
- **Choose logo…** puts your logo in front, small, in the corner you pick (top left, top right,
  bottom left or bottom right), like a watermark. **Size** and **Strength** set how big and how
  see-through it is. A PNG with a see-through background looks best.

The small preview shows how it will look. Both are remembered from one session to the next, for
every pack, until you choose another or press **Remove**. The pack keeps a copy of each in its
`brand/` folder, and its pages show them too.

## Batch fix — a whole folder at once

**Batch fix…** in the top bar fixes every model in a folder, one after another, without you opening
each one. Choose the folder; if it has subfolders, Meshwright shows how many models each choice
holds and asks whether to include them. Then choose what to do:

| Option | What it does |
|---|---|
| Repair | Always: closes holes, turns faces the right way, mends broken edges — the same as **Repair mesh** |
| Fix small triangles | Sliver triangles merged away (on unless you untick it) |
| Force watertight | As the Repair card: rebuild the surface as a last resort, softening fine detail |
| Reduce | Off unless you ask: keep a percentage of the triangles, or reduce to a number of triangles |
| Save as quads | An OBJ of four-sided faces. For real quads all over, also choose *Reduce to … triangles*: that uses Smart retopology |
| Save as | The same format as the original where Meshwright can write it (FBX, DAE and BLEND become GLB, which keeps their textures), or STL, 3MF, OBJ or GLB for all |

Each fixed model is saved **beside its original** as `name-GS-date-time-fixed`. Originals are never
changed, and files Meshwright fixed before are skipped, so running the same folder again does not
fix the fixes. If a step would make a model worse it is left out and the model's row says so; a file
that cannot be opened is marked failed and the batch carries on with the next.

While it runs, a panel shows every file with its result, the one being worked on and its step, and
the time left. **Pause** holds everything at once, even in the middle of a long repair; **Resume**
carries on from there. **Stop** ends at once: the model being worked on is not saved, the finished
ones are kept. The 3D view rests while the batch runs, and the model you had open is left exactly as
it was. At the end a report, `Meshwright batch report <date>.csv`, goes into the folder — it opens
in Excel — with every file's triangles and score before and after.

## Working with an AI assistant

An AI assistant such as Claude can use Meshwright for you: open a model, look at it, repair it, check it
against your printer, paint it for colour printing and save it, with the same safety checks and undo as
the app. Click **About**, then **Connect an AI assistant**:

- **Claude Desktop** — click **Add to Claude Desktop**, then quit Claude Desktop completely (right-click
  its icon by the clock → Quit) and open it again.
- **Claude Code** — copy the command and run it once in a terminal.
- **Other apps** (Cursor, VS Code, Windsurf, LM Studio…) — copy the settings into the app's MCP settings.

Then ask in plain words: *"Use Meshwright to fix D:\models\dragon.fbx for printing on my Bambu A1 at
120 mm tall and save a 3MF next to it."* The assistant runs its own copy of Meshwright in the background,
so a Meshwright window you have open is not touched, and your original file is never changed. It can
see the model through pictures it asks Meshwright for. The Model pack's pictures and turntable videos
still come from this window. Everything it can do is listed in [MCP.md](MCP.md).

For cuts, the assistant has no view to draw on, so it gives each cut as a point and a direction. You
decide where to cut and which joint each cut has: it shows you what the cuts would do, as **Draw cuts**
does, and makes them only when you agree. It can also ask Meshwright where the model parts well, as **Suggest
cuts** does. It can also make a **Fit test strip** and keep your answer to
it, but only with what you tell it you found after printing.

To show you what it made, the assistant can open a file it saved in **your** Meshwright window, in a
tab of its own (`show_in_window`). That needs the window open and *Let ComfyUI and AI assistants send
models to this window* ticked (it is, unless you turned it off).

## The viewport

| Control | |
|---|---|
| Drag | Orbit |
| Scroll | Zoom |
| Right-drag | Pan |
| Compass / preset buttons | Top, Front, Right, Iso, Bottom, Back, Left |
| <kbd>1</kbd>–<kbd>7</kbd> | The same views |
| <kbd>F</kbd> | Fit |

**Shaded · Clay · Normals · X-ray** change the material. **Wire** overlays the wireframe, **Edges**
highlights open boundary edges in red, **Plate** toggles the build plate grid.

The **Lighting** card, last in the panel under *View*, moves the key light — useful for reading
surface detail before printing. It changes only the picture, never the model or the file.

Drag the divider between viewport and panel to resize; double-click it to reset. The width is remembered.

## Knowing what it is doing

Anything that takes more than a moment announces itself in the bottom-right corner: what it is doing,
how many faces are involved and roughly how long to expect, with a live timer and progress bar. When
it finishes, the notification reports the real elapsed time and the outcome. Click **×** to dismiss,
or leave it — result notifications fade on their own.

The same information, with timestamps, goes to the **Activity console** and to the terminal, so you
can follow a long run without watching the window.

Estimates scale with the model: repairing two million faces is announced as "about 1–2 minutes",
while a small part is "a moment".

### Resource use

The thin **Resources** tab along the left edge, just under the top bar, shows how hard Meshwright is
working your computer. Its colour is the short answer:

- **Green**: light. Nothing to worry about.
- **Amber**: heavy. Meshwright is using a large share of the memory, graphics memory or processor,
  or the computer itself is running short of memory.
- **Red**: very heavy. The computer may slow down, or a big model may fail to open.
- **Grey**: not measured yet.

Hover over the tab to read which one it is and what helps. Click it (or press <kbd>Enter</kbd> on
it) to open the full panel; the 3D view moves over to make room. The panel shows Meshwright's
processor, memory (RAM), graphics card (GPU) and graphics memory (VRAM) use, with the last minute
as a small graph, the same figures for the whole computer, and the open model's faces, vertices and
an estimate of the memory it holds, undo steps included. Click **Hide** or press <kbd>Esc</kbd> to
close it. Meshwright remembers whether you left it open.

The figures count everything Meshwright runs, including the parts of Windows that draw the 3D view.
If Windows does not report graphics card use (over Remote Desktop, or with some older graphics
drivers), the graphics rows say **Not available** and why, instead of showing a misleading zero.
Measuring costs a few milliseconds a second, and the panel says exactly how much at the bottom.

## Updates

Meshwright tells you when a newer version is out. A few seconds after it starts, at most once a day,
it asks GitHub, where Meshwright is published, for the latest version. It sends nothing about you or
your models, only its own version number. If there is a newer one, a small notice appears in the
bottom-left corner:

- **What's new** opens the list of changes.
- **Update now** downloads the new version and checks it against the fingerprint (SHA-256) GitHub
  publishes for it. A download that does not match is deleted and never used. Meshwright then closes,
  installs the new version and starts again by itself. A progress bar shows the download.
- **Not now** hides the notice. It comes back with the next daily check.
- **Skip this version** stops the notice for this version. You hear again when a newer one comes out.

If a model is open, Meshwright asks before it closes. Every open tab is kept exactly as it is, with
its colours, textures and undo history, and comes back in its tab when Meshwright starts again. While
a batch fix is running, Update waits: let the batch finish, or stop it, first.

How the update is installed depends on how you installed Meshwright:

- **Meshwright-Setup**: the new installer runs with a progress bar and asks nothing.
- **The ZIP and install.bat**: a black window copies the new files in and installs anything new they
  need. If any step fails, it puts every file back and starts the old version again. The log is
  `update-log.txt` in the Meshwright folder.
- **A git clone**: Meshwright only tells you the new version number. Run `git pull` yourself.

When Meshwright starts again it tells you whether the update worked.

**About** has an **Updates** section: the version you have, a **Check for updates** button, and the
**Automatically check for updates** switch. With the switch off, Meshwright never asks GitHub on its
own; the button still works.

## Language

Meshwright speaks English and Russian. It starts in the language Windows uses, and in English when
Windows uses any other language. To choose yourself, open **About** and pick one under **Language**:
the new language is used the next time Meshwright starts.

Some words stay in English on purpose: the names of filaments, printers and slicers, and the text
inside the files you export for a slicer. This guide is in English only.

## Safety

Every change creates a **numbered state**, shown in the top bar.

- <kbd>Ctrl</kbd>+<kbd>Z</kbd> undo, <kbd>Ctrl</kbd>+<kbd>Y</kbd> redo — the only ways backwards.
- **Revert to original file** discards the session and reloads the file as opened. It asks first, and
  it is itself undoable.
- A change that would add critical problems or discard most of the geometry is **rejected**; your
  previous state is kept and you are offered "Apply anyway".
- Every accepted state is saved to disk in the background. Whether Meshwright is closed or stops
  unexpectedly, the next start brings every open tab back with its undo history (see
  [Tabs](#tabs--several-models-at-once)). The saved copies live in
  `%LOCALAPPDATA%\Meshwright\sessions`; closing a tab deletes its copy, and copies nobody will
  bring back are tidied away on a later start.

## Viewport detail

A model with millions of triangles takes a while to draw, so Meshwright shows a
simplified version of it and tells you: *"Viewport showing 18% of this model"*. Drag
the **Detail** slider in the viewport toolbar up for the full mesh, or down if you
want the view to spin more freely.

This is the picture only. The diagnostics, Repair, Simplify and every export
always use every triangle in the model — the number in the Measurements card is the real
one. While the view is simplified the open-edge overlay is switched off, because it
would be marking edges of the simplified copy rather than of your model.

## The cup

While Meshwright is busy — opening a file, repairing, reducing, exporting — a small
cup strolls along the bottom of the window and leaves when the work is done. He is
there so you can see at a glance that something is still happening.

Click him and he stops to ask whether you would like to buy Vlad a coffee. Click the
balloon to open the page, or click anywhere else to send him on his way.

## Starting over

Close a model's tab (its **×**, <kbd>Ctrl</kbd>+<kbd>W</kbd> or a middle-click) to put it away —
mesh, history, diagnostics and textures. <kbd>Delete</kbd> closes the tab on screen too, unless
you have pieces ticked in **Separate pieces**, in which case it removes those instead.
You are asked to confirm before anything with changes is thrown away. When the last tab closes,
the workspace is empty again. **New** (<kbd>Ctrl</kbd>+<kbd>N</kbd>) now opens a model in a new
tab rather than closing the one you have.

## Filament and resin guide

### Pick the right filament

This card is in **Before you print**, under Print check. With a resin printer chosen it is called **Pick the
right resin**.

1. Under **What matters most?**, click what the part needs: easy to print, knocks, outdoors, heat, bending
   like rubber, or very fine detail. The guide opens at the material that suits it.
2. **Check what suits this model** goes further: it looks at your model and your printer and gives the reasons
   ([For my model](#for-my-model)).
3. **The colours you have** shows the spools loaded on a printer in *My printers*. **Match the model to my
   spools** takes you to *Only use filaments I own* in Colour printing, so the model is painted in colours you
   can load today.

### The guide

Click **Full guide** in the card, or press <kbd>?</kbd> and choose **Filament and resin guide**. It needs
no model and no internet.

- **Guide** explains each kind of material: what it is good for, what to avoid it for, benefits,
  drawbacks, how to print it and any safety advice. TPU is split by hardness, from softer than 70A
  up to 64D. Search for a name or a use, such as *outdoor*.
- **Products** lists real filaments and resins. Filter them by kind or maker. Each figure shows the
  test behind it, and the links at the bottom open the pages it was read from in your web browser.
- **Compare** puts up to eight products side by side. Tick **Compare** on each one first. Your
  choice is kept for next time.

In the comparison:

| You see | It means |
|---|---|
| **highest** | The largest of the figures tested the same way. Larger is not always better |
| **different test** | Tested another way, so it cannot be compared with the rest of the row |
| **no figure** | The maker does not give it, or we did not find it. It does not mean zero |

Tick **Only what can be compared** to hide the rows where fewer than two figures match. Click a
row's name to read what it means.

The figures come from the makers' own test pieces. Your print also depends on your printer, your
settings and which way up the part is printed. The guide does not cover every product sold.

### For my model

**For my model** in the guide, or **Which filament or resin suits it?** in **Print check**, sorts every
filament or resin for the part you have open and the printer you chose.

1. Say what the part is for: stiff or bending like rubber, outdoors, knocks, a weight that never comes
   off, water, food, or easy to print. If it gets warm, type the hottest it gets.
2. Look at **What your printer can do**. Where its maker says so, it is filled in, with a link to the
   page. Fill in what is not known, and change what is different on yours. It is kept on this PC for
   each printer, and **Undo** goes back to the maker's figure.
3. Read the three groups. They run from A to Z, not best first.

| Group | It means |
|---|---|
| **Fits** | Every rule passes, and every fact it rests on is known |
| **Fits with care** | There is something to do or to check first, or a fact is not known. It says which |
| **Does not fit** | At least one rule says no. It says which |

Click a kind to see its reasons and its products. A kind goes where its most suitable product goes, so
look at the count on the right: *2 of 19 products fit* means the other 17 do not, or need care.

With a model open, its size and thin walls are looked at too. If it is too big for your printer, that is said
above the groups, which are then only about the material. With none, only your answers and the printer are used.

The rules are fixed, and the same for everybody. They do not work out how strong your part is, and they
are not a test of it: print a small piece first when it matters. Nothing is chosen for you, and no
setting is changed.

### Adding or correcting a product

The data is in `engine/data/knowledge`, one file for each maker under `products`. Every figure needs
a source with its address and the date it was read. Leave out what the maker does not say. Then run
`python -m engine.knowledge`, which lists anything wrong.

The rules of **For my model** are in `fit_rules.json` in the same folder, and what printers can do is in
`engine/data/printer_limits.json`. Check both with `python -m engine.filament_fit`.

## Keyboard

Press <kbd>?</kbd> at any time for the full list. The ones worth learning:
<kbd>Ctrl</kbd>+<kbd>O</kbd> open · <kbd>Ctrl</kbd>+<kbd>N</kbd> open in a new tab ·
<kbd>Ctrl</kbd>+<kbd>W</kbd> close the tab · <kbd>Ctrl</kbd>+<kbd>Tab</kbd> next tab ·
<kbd>Ctrl</kbd>+<kbd>1</kbd>–<kbd>9</kbd> go to a tab ·
<kbd>Ctrl</kbd>+<kbd>Z</kbd> undo · <kbd>Ctrl</kbd>+<kbd>R</kbd> repair ·
<kbd>Ctrl</kbd>+<kbd>S</kbd> export · <kbd>W</kbd> wireframe · <kbd>F</kbd> fit ·
<kbd>1</kbd>–<kbd>7</kbd> standard views.

## About Meshwright Studio

Meshwright™ Studio is made by Vladimir Chopine at [Geekatplay Studio](https://www.geekatplay.com).

| When | What happened |
|---|---|
| Late 2024 | Vladimir started it as a personal project |
| January 2026 | It became **Meshwright** |
| August 2026 | It was released publicly on [GitHub](https://github.com/GeekatplayStudio/Meshwright), on 21 August |
| December 2026 | It became **Meshwright™ Studio** |

It began as a tool that finds and repairs what is wrong with a 3D model. It now also cuts models into
parts with joints, hollows them, adds plinths, prepares them for colour printing and checks them
against your printer. The name Studio reflects how much it has grown.

This guide mostly says Meshwright for short. The program file, its folders and the download address
also keep that name.

© 2026 Geekatplay Studio — Vladimir Chopine. Released under the [MIT License](../LICENSE).
Meshwright™ and Meshwright™ Studio are trademarks of Geekatplay Studio.
