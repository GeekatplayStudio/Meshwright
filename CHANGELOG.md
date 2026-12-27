# Changelog

All notable changes to Meshwright. Format based on [Keep a Changelog](https://keepachangelog.com).

## [Unreleased]

## [2.32.2] - 2026-12-25

**Each part its own object works on figures whose pieces touch, colour edges follow the shape's edges,
mesh lines come in five colours, and Thicken walls is faster.**

### Added
- **Re-bake keeps the detail of a heavy model.** Ticking *Re-bake the texture* when reducing now also
  bakes a normal map from the shape of the detailed model, so the light model looks like the detailed
  one in the 3D view, in a game or on a web page. A wall thinner than the reduction moved it is read
  from its own side, for the texture too. A narrow groove that the reduction closed shows its floor and not
  its rim, because each pixel looks straight ahead first. A normal map the detailed model already had is baked
  into it rather than dropped, a model with no texture gets the normal map alone (it used to be
  skipped), and one with colours but no texture gets them painted into a colour map. A GLB saved with a
  normal map now carries the surface normals it was baked against, so it is not drawn faceted. A model
  whose only map is a normal map counts as textured (`has_textures`), so the window shows it and
  *Save baked GLB* is offered. For AI assistants: `info.rebake` adds `normal_from_shape`,
  `old_normal_baked_in`, `colours_painted`, `straight_pct` and `detail_deg`; `dropped_normal` stays and is false.
- **Choose the colour of the mesh lines.** With Wire on, five swatches appear beside it: white, grey,
  black, red and green. Grey lines on a grey or purple model were hard to see. The choice is remembered.

### Fixed
- **Each part its own object now does what it says on a figure.** When every piece of a model
  touched another (hair, body, clothes), the box was shown but the 3MF arrived in the slicer as one
  object, without a word. Now each piece is saved as its own object where it is, and Meshwright
  tells you to answer Yes when the slicer asks to load them as one object with parts. A model of more
  than 64 such pieces is still one object, and Meshwright says why.
  ([#5](https://github.com/GeekatplayStudio/Meshwright/issues/5))
- **Open in slicer honours Each part its own object.** It used to send one object whatever the box
  said.

### Changed
- **Fix stray colours puts colour edges on the shape's edges.** A texture rarely sits exactly on the
  model: along a raised letter a strip of the body's colour lay on the letter, and a strip of the letter's
  colour on the body beside it. Those strips were too big to count as stray patches, so they stayed. Now,
  with "Keep colour edges on the shape's edges" on, every colour edge within a few triangles of a crease
  moves onto it, teeth along an edge are cut straight, and a letter's sides take the letter's colour down
  to its foot. A colour edge with no crease near stays where it is, and no raised or carved detail loses
  its colour. On a 5-million-triangle figure, the share of colour edges lying on a fold of the shape went
  from 14% to 59%; it takes about two minutes there.
- **Thicken walls is faster on big figures, and reaches a little more of the model.** Where thickening
  would fold a corner over, that corner is now put right on its own, without measuring the whole model
  again. On a 4.8-million-triangle Tripo figure Thicken walls measured the model 55 times instead of 91,
  and the surface left too thin went from 2.9% to 2.6%.

## [2.32.1] - 2026-12-24

**Big AI-made figures get through Make printable: far less memory, ZIPs with long names open, and Print
check tells detail that is lost from detail that is only softer.**

### Changed
- **Print check tells lost detail from softer detail.** Every sharp edge ends finer than a nozzle, so
  nearly every figure was told *Some detail will be lost*, for 0.0% of the model. Now a detail is lost
  only when it stands clear of what does print: a hair, a thin blade, a ring's prong. The end of a sharp
  edge or a tip is a note instead, saying how much it is about: *Prints, with the finest detail softer*.
  Fine relief all over a model still counts as lost. Of 12 AI-made chess pieces and statues, Make
  printable now takes all 12 to the end on a Bambu Lab A1 mini; before it was 2.
- **Make printable** no longer sends you to look at the walls when only the very ends of sharp edges are
  thin. That was nearly every figure.

### Fixed
- **Print check and walls are as fast in the installed program as they should be.** One file of the
  ray-caster was missing from the installer, so the installed Meshwright measured walls the slow way:
  on a 350,000-triangle chess queen Print check was still running after 8 minutes, using 40 GB. It takes
  about 2 seconds. Running from the source ZIP was not affected.
- **The printer list could stay empty** after a start, until the next one.
- **Very big figures no longer run the computer out of memory.** Meshwright held on to copies of a model
  it had finished with: every attempt of Thicken walls, and models already closed. On a 5-million-triangle
  figure that could reach 20 GB. They are now given back straight away, and Thicken walls itself needs
  about half the memory and less time, with exactly the same result.
- When there is not enough memory for a step that measures walls or looks inside the model, Meshwright
  says so and what to do. Before, the whole window could close.
- **Make printable** carries on when one step fails, and says which one and why. Before, everything
  stopped with an error and no report.
- **Some of Tripo's ZIPs would not open** ("the names inside are too long for Windows"): 20 of 186 real
  ones, because of one texture with a 120-character name. The folder a ZIP is unpacked to now has a
  shorter name when that is needed. If a texture still cannot fit, the model opens without it and the log
  says so.
- Print check offered *1.0×* the size, or 8× when even that was not enough, for detail that is a very
  small part of the model, such as one hair. It now gives the size that keeps every detail, or none.

## [2.32.0] - 2026-12-24

**Meshwright™ Studio speaks Russian. Fur looks like fur: hair all round the shape, five times as many
strands, strands that stand up, and fuzzy skin you can turn up. And colours follow the shape: stray
triangles fixed along a detail's edge, and raised or carved details coloured in one step.**

### Added
- **Fix stray colours** (colour card, *Follow the shape*). A texture's colour edge rarely sits on the
  model's edge: purple triangles creep up the sides of a grey letter, grey teeth stick out onto the flat
  purple. Set how many triangles together count as a stray patch (20 to start) and press *Fix stray
  colours*. A patch takes the colour round it on the same surface, never the colour over the edge, and a
  detail's steep sides take the detail's colour. Bigger patches are kept. On a 5-million-triangle Tripo
  figure it takes about 15 seconds the first time and a second after that. One Undo.
- **Colour the details.** Meshwright finds the raised and carved details on a model (letters, ornament,
  grooves) by their steep sides and by how far each stands above or below the surface round it, also a
  detail on a detail, such as a letter on a raised disc. Print the raised ones in one filament and the
  carved ones in another, or only those now in one colour, such as the purple letters on a purple body.
  Then click a detail on the model to leave it out, and again to put it back.
- For AI assistants: `find_details`, `colour_details` and `fix_stray_colours` (123 tools).
- **Russian.** About has a Language box: Same as Windows, English or Русский, used from the next
  start. The whole window is in Russian: the toolbar, every card, the dialogs, the Help guide's frame,
  and everything the window itself writes (status lines, buttons, counts with Russian plurals, numbers
  with a decimal comma), and what the engine says too: errors, warnings, the readiness verdict and
  its reasons, the log, printer comparisons, cut, colour and fur advice. The filament and resin guide
  is in Russian (all 84 kinds), and its search finds Russian words. AI assistants still get English
  (they answer in your language themselves), and what goes into files (3MF, slicer settings, reports)
  stays English. The installer speaks Russian too, and asks for a language only when Windows speaks
  neither.
- **Hair all round the shape.** Hair used to grow on one flat side only, in sparse rows, so it looked
  like a few spikes. Now paint the sides of a head, a tail or a mushroom's fringe and the strands go
  straight out from the skin all round it, one line wide and one layer tall, to a thin wall that
  follows the shape and is cut away after printing (the "Hairy Lion" way). A new hair area starts at 150
  strands per cm², and the preview shows the real wall.
- **Direction** slider for spikes and bristles, from *Straight out* to *Stand up*: strands lean up like
  fur brushed upwards, so strands on the sides print without supports.
- **Texture** for fuzzy areas: *Felt*, *Fur* or *Shaggy*. It goes into the slicer settings file as the
  fuzzy skin thickness and point distance, with fuzzy skin turned on for painted areas.

### Changed
- Up to 25,000 strands across all areas (was 5,000), and **How dense** goes up to 300 per cm² (was 100).
  Strands are placed about 50 times faster.
- A new spike area starts as a thick coat: 40 strands per cm², 0.8 mm roots, nearly even placement,
  varied lengths and leaning up, instead of 10 thick spikes per cm² scattered at random.
- **Undo and Redo say what they took back** in words, such as *Painted with filaments*, instead of the
  engine's own name for it. The checkup report names every change in words too.

## [2.31.0] - 2026-12-23

**The window opens where you left it, a model can have a window of its own, fur comes with its slicer
settings, and every field and button works the same way.**

### Added
- **The window remembers its place.** Meshwright™ Studio opens at the size and on the screen it was closed
  on, maximized if it was. If that screen is gone, the window comes back on one that is there.
- **A model in a window of its own.** Drag a tab out of the strip, press its ⧉ button, or press Alt+Down on
  it, and the model opens in its own window, which you can move to another screen. Everything you do there
  stays with that model; its tab in the main window brings the window forward. Close the window, or press
  **Back to main window**, and the model is a tab again. Closing the main window closes them all, and they
  come back as tabs next time.
- **Fur: slicer settings.** Under **Slicer settings** in Fur and hair, pick your slicer and press **Show
  the settings**: the layer height, line widths and other settings that hair prints best with, and what to
  check by hand. **Save settings file…** writes a process preset for Bambu Studio, OrcaSlicer or Creality
  Print, built on the slicer's own process for the printer chosen in Print check. Import it with
  *File > Import > Import Configs*. A 3MF cannot carry these: Bambu Studio clears per-object settings from a
  3MF it did not save itself. Assistants have `fur_slicer_settings` and `export_fur_settings` (120 tools).

### Changed
- **Number fields have real − and + buttons.** Every number box now has a − and a + button inside it, as
  tall as the box, in place of the tiny arrows that showed only under the pointer. Hold one to keep going;
  Shift-click, Shift+arrow or Page Up and Page Down move ten steps. The mouse wheel no longer changes a
  number by accident while you scroll the panel.
- **One look for every field and button.** Every text box, number box and list has the same fill, edge and
  height, and every list shows its arrow (some in Fur, Fix scale, Cost and Skins had none, and the Model
  pack name box was white). A gold button that cannot be pressed yet now looks grey, like any button that
  cannot be pressed. Small buttons are one height. Links inside a card are underlined. Scrollbars are dark
  everywhere, also in About, Open and the Console. Keyboard focus shows as a gold ring.
- **Choices.** A row of options has as many columns as options, so Cut's *Join* strip no longer ends in an
  empty box, and the chosen one has a gold bar under it. Fur's *Add area* and *Remove area* are buttons,
  not a choice. *Reduce polygons* and *Export colour 3MF…* are the gold main button of their card, as in
  the other cards. *Only use filaments I own* folds in a box like the other sections in Colour printing.
- **Sliders are easier to grab**, and the three Lighting sliders show their values. Close buttons on tabs,
  messages and About are bigger, and the busy spinner is easier to see.
- **The texture map views (PBR, Albedo, Normal…) show only for a model with textures.** Without them every
  one was greyed, and in a small window the strip cost the viewport a row of toolbar.

### Fixed
- Colour printing said "Two 7 toolheads units: 14" for the Bambu Lab P3C. A tool-changer now reads "Holds 7
  as sold, up to 22 with add-on units."
- The health summary said "1 warnings · 1 notes".
- Fur's *Price per kg* hint was cut to "Body pr".

## [2.30.4] - 2026-12-22

**The fur preview stays on screen, and a colour fill stays when you paint.**

### Changed
- **The fur you preview stays visible while you paint and change settings.** Starting the brush, a
  stroke, the density slider, a chip or any setting used to put the strands away until the next preview
  was ready. They now stay, and the new strands replace them when they are placed. Changing a setting
  no longer stops the brush.
- **Grow fur on all of this colour stays with the area.** Painting afterwards used to replace the fill with
  just your strokes. Now strokes, made before or after, add to it, anywhere or on the colour a chip
  picks, and Undo stroke leaves the fill. Choose another **Where** to take it away. Assistants can give
  the same as `fill` (`{"filament": n}`) on a fur area.

## [2.30.3] - 2026-12-22

**Fur starts from settings that work, and can grow on one colour of the model.**

### Added
- **Grow fur on one colour.** Under **On colour**, the model's filaments are chips, as under *Replace
  colour* in Filament colours. Pick one and the brush paints fur only on that colour, or press **Grow fur
  on all of this colour** to cover all of it at once, with no painting. **Where** also offers *All of one
  colour*. This replaces the *Only paint over* list.

### Changed
- **How dense is at the top of the card**, under Name, Colour and Where, and says how many of the 5,000
  strands the preview uses.

### Fixed
- **The first stroke no longer stops at "Too many strands".** A new area starts at 10 strands per cm²,
  which on a large model asks for more than the 5,000-strand limit. The preview now shows the area at the
  highest density that fits, moves the slider there and says so, and the density is raised from there.
  Apply and Save still refuse a draft over the limit, and now name the density that would fit.

## [2.30.2] - 2026-12-22

**Fur painting works like the colour brush, the Fur and hair card is tidied, and a third look made fur faster and safer.**

### Changed
- **The fur brush is the Filament colours brush.** Pick the area to paint from its chip, size the brush
  as a share of the model with the same slider, and change it while painting with **[** and **]** or
  **Shift + mouse wheel**: the ring on the model shows the size. A banner over the view says which area
  you are painting, as it does for colours. Click another chip to paint that area instead, and
  **Only paint over** keeps the fur to one of the model's filaments. Painting an area that was on a side
  makes it a painted one.
- **The Fur and hair card is laid out as the colour card is:** the areas as chips, then **Where**, then
  **Brush**, **How it looks**, **Hair bridges** and **Filament and cost** in their own folds, and
  Preview, Apply and Save together at the bottom.

### Fixed
- **The Fur and hair panel keeps an unapplied draft through Repair, Simplify and colour changes.** Before, any
  change to the model put the panel back to one new area, even the Repair it had just asked for. A turned,
  moved or resized model still starts afresh, as the draft no longer fits it.
- **Apply keeps the area you were editing selected**, instead of jumping back to the first.
- **The density slider can be moved all the way down with the arrow keys**; it stuck at 13 per cm². Screen
  readers now hear "10 strands per cm²" and "35% random" rather than bare numbers.
- **Fur areas an assistant made from a part or a colour can be previewed and applied in the panel.** The
  selection reads *Chosen by an assistant*; choosing a side there makes it that side of the whole model.
- **Save fur 3MF checks everything it will build before asking for a file name**, so a strand that cannot be
  joined is said at once, not after the name is chosen.
- **A fur unit written as "MM" or " cm" no longer breaks Cost, Print check and filament changes.**
- **Strands near the rim of a side that slopes down to the plate stay above it.** A cone could stand 0.2 mm
  off the plate, and Print check warned of strands below the base.
- **Long bridge hair is checked 30 times faster** (4,000 strands: 12 s → 0.4 s), and a dense area next to a
  sparse, even one is placed in a tenth of a second instead of up to half a minute.
- **A bristle grid is kept whole**, rather than a few bristles short along one edge.
- **A malformed colour limit or a brush point far from the model is refused in plain words**, for assistants
  as well as here.

## [2.30.1] - 2026-12-22

**Bambu Studio opens Meshwright's painted 3MF without calling it an "old Bambu Studio" file.**

### Fixed
- **Bambu Studio no longer says a painted 3MF "is generated by old Bambu Studio".** Colour 3MF, Save 3MF
  in Skins and inside, and the parts export said they were made by Bambu Studio 1.10, which only
  brought that warning. They now say Meshwright made them. Bambu Studio and Orca Slicer still open
  them painted, with each part's filament, as before (checked in their source, Bambu Studio 1.8 to
  2.9.2); Bambu Studio now notes the file is not from Bambu Lab and loads its geometry and colours.

## [2.30.0] - 2026-12-22

**Fur you can shape: how dense, how even, how varied.**

### Added
- **Three sliders in Fur and hair** for bumps, spikes and bristles:
  - **How dense**: strands per square centimetre, from a few to 100, with the exact number in the box beside it.
  - **Placement**, from **Even** (every strand about the same distance from its neighbours) to **Random**.
    Spikes and bumps start random as before; bristles start on an even grid, and the slider shakes them off it.
  - **Strand length**, from **Same** to **Varied**: each strand anywhere from the full length down to a little of
    it. Changing it never moves a strand.
  Let go of a slider while the fur is shown and it is shown again. Even placement of 5,000 strands takes under a
  fifth of a second.
- The same settings for AI assistants (`spread` and `vary` on a fur area) and on the ComfyUI **Add Fur** node
  (`placement` and `length_variation`). The fur and hair workflow now makes even bumps a little uneven in height.

## [2.29.1] - 2026-12-22

**Fur and hair, put right after a second review: fur stays through repairs, and problems are said at once.**

### Fixed
- **Repair, Simplify and other fixes no longer delete the fur.** Fixes that leave the model in place
  (Repair, Simplify, unwrapping, thickening walls) keep the applied areas. Turning, moving, resizing,
  cutting and hollowing still remove them, as they no longer fit, and now the console says so. Undo
  brings them back.
- **A model that is not closed is refused at the first preview**, with what to do: press Repair, then
  add the fur. Before, the fur could be applied, and then Save, Cost and Print check all failed.
  Apply now builds the strands Save will build, so anything they would refuse is refused there, and
  Save fur 3MF checks before the Save dialog opens.
- **Fur on the underside no longer lifts the model off the plate.** Strands that would reach below
  the model's lowest point are left off, and the card says so. Fur for the underside alone is refused.
- **The first cost estimate or print check after Apply is quick with thousands of strands.** Sorting
  2,400 strands by height took 11 seconds, and longer on big models; it now takes a hundredth of a second.
- **Quick brush strokes are previewed one at a time.** Each stroke used to start its own full
  preview, all waiting in line. The waiting notice now names Fur and hair, not Skins and inside.
- An Apply that finished after the card was folded shut or the unit changed was not shown, and every
  later Apply said "The model changed".
- Fur areas added by an AI assistant show the numbers they print with, and apply again unchanged.
- Starting the colour brush resets the fur card's **Stop painting** button.
- A plain export (STL, 3MF, OBJ) of a model with fur applied says in the console that the file holds
  the model without its fur.
- Manifold 4 refusing an open model reads as "press Repair first", not as a program error.

### Changed
- The side list says **Right side (+X)**, **Front (-Y)**, **Underside (-Z)** and so on, not bare axes.
- A hair or toothbrush patch too detailed to fill says to brush a smaller patch or simplify the model,
  not a number of faces.
- The guide explains how to make the six calibration prints from the ZIP install, step by step.

## [2.29.0] - 2026-12-21

### Added
- **Fur and hair for filament printing.** Brush a patch or choose a side, preview it and save a multipart
  3MF with separate filament colours. Choose bumps, porcupine spikes, toothbrush bristles, bridge hair
  with a removable wall or slicer-painted fuzzy skin.
- Adjust thin strands for the nozzle and try bridge settings for 10, 20 or 30 mm spans. The
  [calibration guide](docs/USER_GUIDE.md#fur-and-hair) explains how to generate six small test prints.
- Applied areas now contribute to printer fit, spool changes and cost. Set material and price per area
  for solid strands and hair. The estimate includes the removable wall. Fuzzy texture usage depends on the slicer.
- Use the **Add Fur** ComfyUI node and example workflow, or select, preview and export areas through MCP.

### Validation
- Bambu Studio sliced the calibration models and preserved the fuzzy marking on the test patch.
  Physical prints, Creality Print and OrcaSlicer remain unverified. Check the layers before printing.

## [2.28.0] - 2026-12-19

**Meshwright™ Studio, and new ComfyUI nodes: from one picture to a coloured 3D print inside a workflow.**

### Changed
- **Meshwright is now Meshwright™ Studio.** The new name is on the start screen, the window, the About
  box, the installer and the guides. The program file, its folders, its shortcuts and the download
  address keep the name Meshwright, so updating works as before and nothing has to be moved.
- Copyright (© 2026 Geekatplay Studio) and the trademark are stated in the program, the installer, the
  README and the guides.

- **The ComfyUI nodes are rebuilt for today's ComfyUI.** They now run the Meshwright on your computer in the
  background, so they give the same result as the program and need nothing added to ComfyUI's Python. They
  take and give ComfyUI's own meshes and 3D files, so they connect to any other 3D node, and the texture
  stays on the model. Before, they failed on ComfyUI's own meshes, and did not work at all with a
  Meshwright installed by Setup. Workflows you saved earlier still open: every node, setting and output is
  where it was. To get them: **ComfyUI Nodes** at the top, **Install Nodes**, restart ComfyUI.
- The ComfyUI Nodes window finds ComfyUI on every disk in the computer, not only C, D and E.

### Added
- **Five new ComfyUI nodes**: Make Printable, Print Check, Colour Print (filament colours, full colour, or the
  colours of a picture), Hollow and Plinth. Fix Mesh can keep only the largest piece, and 3D Preview gives a
  camera that sees the whole model.
- **Five ready workflows** in ComfyUI's Templates, with notes: repair a model, one picture to a coloured 3D
  print, colour print, resin figure, and picture to texture maps.
- **Pick the right filament**, a new card in Before you print. Choose what matters most for the part (easy to
  print, knocks, outdoors, heat, bends like rubber, fine detail) and the filament and resin guide opens at the
  material that suits it. From the same card: check what suits this model, compare products, see the colours
  loaded on your printer, and paint the model in only those. The guide was only behind **?** before.
- **OBJ with the colours inside**, in Export file: one file with a colour on each point, as Tripo's *Export Vertex
  Colors* makes, with no texture beside it to lose. It works from a texture, from the model's own colours and from
  filament colours. Bambu Studio and Creality Print read it and ask which of your filaments to use. Large triangles
  are split in the file so the picture stays sharp. Assistants: `export_model` with `obj_colours`.
- For assistants (MCP): `repair` takes `voxel_pitch` and `max_passes`, and `make_textures` takes `opengl_normal`
  and `ao_intensity`.
- **The story so far**, in the About box and at the end of the user guide: how Meshwright began and
  how it became Meshwright Studio.

### Fixed
- A model coloured by its points, with no texture, keeps its colours when saved as GLB, glTF or PLY. They were
  left out before.
- A GLB that has both a material and point colours, as Blender and ComfyUI write them, opens in its colours.
- Exporting full colour with a white and a black backing from a model with holes says what to do (repair it, or
  choose one backing) on new installs made with install.bat as well. With the newest version of one library it
  stopped with "Not manifold".
- **Very large OBJ files open.** A 380 MB OBJ from Tripo and Blender (4.9 million triangles) never finished: the
  time to read the numbers in it grew with the square of its length, and the window could not answer meanwhile, so
  nothing dropped after it opened either. It now opens in about a minute. Large text STL files gain the same, and so
  does the picture in the Open dialog.
- A dropped or chosen file says **Opening…** at once. A large OBJ was first read whole, unseen, to list its objects,
  and the window looked as if nothing had been dropped. That first reading now takes a third of a second.
- A model dropped while another is opening says it is waiting.
- A coloured OBJ with no texture, as Tripo exports, keeps its colours when saved as OBJ again. They were left out.

## [2.27.0] - 2026-12-18

**Colours from a picture: paint a model in only the colours of the picture it was made from, in the
same places.**

### Added
- **Colours from a picture**, in the Colour printing card under Reduce colours. Choose the picture a
  figure was made from (a PNG, JPEG or WebP with the figure on a plain background) and the model is
  painted in only its colours: as many as the picture has (or the number you choose), each where the
  picture shows it. Meshwright fits the model's outline to the figure in the picture, colours every
  part the picture can see, and gives the parts it cannot see (the back) the colour of the area they
  belong to. The card shows the outline over your picture and how well it fits. On a 5-million-
  triangle raccoon it takes under 20 seconds after loading. When the outline or the colours do not
  line up, the colours are matched by likeness instead, and the card says why. One undo step; export
  as after Reduce colours. Assistants can use it too (`colours_from_picture`).

## [2.26.0] - 2026-12-18

**Truer flat tops in full colour, the backing counted and lighter, and big models repaired in
minutes instead of most of an hour.**

### Added
- **A better order for your spools, for flat tops.** With Bambu Studio's mixed filaments a flat top
  shows only one filament of each mix, the one with the highest tool number, so which colour the tops
  come out depends on the order the spools are loaded in. When another order brings the tops clearly
  closer to the model's colours, the Colour printing card says so, under the cost line, and
  **Use this order** renumbers the tools that way (then move the spools to match; **Put back** undoes
  it). The mixes stay the same.

### Changed
- **The backing is counted in the cost line.** White or black inside the walls prints on every layer,
  so it can add tool changes; the *changes a layer* line now counts the backing chosen under *Export
  full colour*.
- **White or black under each colour makes a much smaller file.** Mid-tones that could take either
  backing get the one of the colours round them, tiny specks of one backing inside the other are
  merged away, and the edge between the two parts is simplified. A figure that came out 13 times the
  model's triangles now comes out about 3 times. When a file is still very large, the card says so.
- **Big models are repaired much faster.** On a 5-million-triangle figure, Repair took 15 minutes
  and now takes under 2:
  - faces the repair left where they were keep their texture as it was, instead of every corner being
    looked up again (9 minutes → 15 s);
  - a model with only a few bad edges is mended by MeshLab first (16 s), and MeshFix (5 minutes on
    that figure) runs only when it is still needed.
- **Walls in Make printable no longer thicken a whole model for a few spots.** When under 0.1 % of
  the surface is too thin, the step says **Your call**, with **Open Wall thickness** to see where (a
  thin tip or prong may still need thickening there). Thickening also stops once a pass makes little
  better. On the same figure this step took 8 minutes and changed nothing; it now takes 10 seconds.
- **Time estimates for repair, walls and carrying textures across** now match what they take: the
  texture step said 25 s on that figure and took 9 minutes.

## [2.25.2] - 2026-12-18

**A model dragged onto the window opens again, with its .mtl and textures, and anywhere in the window.**

### Fixed
- **A dropped OBJ did not open.** Dragging an OBJ together with its `.mtl` and texture (as you do
  when you select them all in Explorer) tried the first file Windows handed over, often the `.mtl`,
  and opened nothing. Now the model opens and its side files are read with it. Several models dropped
  at once each open in a tab of their own, and a drop with nothing to open says what was dropped and
  what Meshwright opens.
- **Only the 3D view took a drop.** A file let go over the panel or the toolbar was ignored. The
  whole window takes it now.

## [2.25.1] - 2026-12-18

**Full colour reaches Bambu Studio from Open in slicer too, spools can be put in the order they are
loaded, and a thin arm cut on a slant gets its pin.**

### Fixed
- **Open in slicer sent full colour as one filament.** A model painted in Full colour went to the
  slicer as a plain 3MF, so Bambu Studio opened it in one filament with no mixed filaments. It is now
  saved the way *Export full colour* saves it: Bambu Studio gets its mixed filaments (with white or
  black under each colour where it can), PrusaSlicer its ColorMix extruders, and other slicers layer
  bands or dithered patches. The steps to take in the slicer appear under *Export full colour*.
- **A full-colour 3MF opened again lost its paint.** Opening a 3MF that Meshwright saved in full colour
  showed its colours but left it unpainted, so the next export or Open in slicer wrote the model in one
  filament. It now opens painted in full colour again, its mixes planned from the colours they were
  asked for, with the Colour printing card on Full colour. Files saved now also list which tool holds
  each filament.
- **Colours that are not painted go to the slicer in one filament, and now the card says so**, with
  what to do: Make full colour or Reduce colours first.
- **A thin limb cut on a slant got no pin.** A wrist 7 mm across, cut at an angle, was refused a pin:
  the wall round the hole was asked for as a floor under the side wall too. The wall is now measured
  all round the hole as thick as it should be, and where the pin chosen does not fit, the next size
  down that does is used (down to the smallest of that kind). Too steep a slant still says why.

### Added
- **Put the spools in the order they are loaded.** The tools under *What each tool holds* (and the
  Inks with no printer chosen) have **↑** and **↓** arrows: cyan in 1, black in 2, magenta in 3 is set
  in a few clicks, and the mixes and the saved file use the tools the spools are really in. A tool's
  nozzle size stays with the tool.
- README pictures of a full-colour figure: its 48 mixed colours, the tools of a colour printer and the
  Layers view, suggested cuts, the locking tab and pin connectors, and the parts laid out on the plate.
- MCP: `open_in_slicer` returns `full_colour` (the method, mixes and slicer steps) for a full-colour
  paint, and `colour_note` when the colours are not painted.

## [2.25.0] - 2026-12-18

**Full colour that comes closer to the model's own colours, with white or black behind each one, and an
Export that asks instead of failing.**

### Added
- **White or black under each colour.** Full colour saved for Bambu Studio's mixed filaments, on a
  printer with a white tool and a black tool, can now put white behind the light colours and black
  behind the dark ones, rather than one backing for the whole model. The file holds the painted model as
  one object of two parts: the backing most colours want, which also fills the inside, and the other
  backing reaching 1.6 mm in under the colours that want it. In Bambu Studio, set *Maximum width of a
  segmented region* to 0.8 mm (the steps after saving say so); left at 0, the mixes fill the whole
  model. It is the backing chosen where it can be used. The model must be closed: if it is not, it is
  saved with Auto backing and a note says to run Make printable first. Filament is very opaque, so
  expect a small difference, mostly in pale and very dark colours. Not yet checked on a real print.
- **Export asks what to do with more than 32 colours.** A 3MF holds at most 32 filaments. Pressing the
  ordinary Export with more used to leave only an error in the log; now a box says why and offers
  **Export full colour** (mix them) or **Reduce to 32 colours**, and goes straight on with the one you
  pick.
- MCP: `export_full_colour` takes `backing="matched"`, with `colour_skin_mm` and `backing_skin_mm`, and
  returns `skins`.
- **Full colour keeps the model's colours apart.** Two colours you could tell apart (a colour
  difference over 3) no longer print with the same mix where a mix of their own can tell them apart the
  right way: the smaller one takes the nearest mix of its own that is lighter, darker or warmer as the
  colours themselves are, never another hue, and never more than a little further off. Small colours unlike
  any other, such as thin dark lines, get a colour of their own instead of printing in the nearest big one,
  while there is room under Bambu Studio's 64 mixes. On the raccoon test figure dark red lines that
  printed pink and a teal patch that printed navy now print as themselves. A few shades a three-filament
  mix cannot separate the right way still share one (a lighter warm brown needs four filaments), and the
  notes say how many colours were kept and how many were joined.

### Changed
- **Finer mixes.** Full colour now tries every pair of filaments in 5 % steps from 10 to 90 %, and
  every three in 5 % steps, where it used 15 to 85 % and 10 % steps. On a 5-million-face textured figure
  the typical colour difference from the texture fell from 7.0 to 4.8, and the share of the surface no
  mix could reach from 55 % to 24 %. Warm browns and greys, such as fur, now print brown, not a cold
  grey of white and black.
- Where two mixes come out as close, the one without a sliver of under 15 % of one filament is chosen.
- Layer bands, dithered patches and PrusaSlicer ColorMix print a mix as whole layers in turn, so for
  them a mix that would repeat only every 11 or more layers is mixed again from shorter repeats, and the
  card says how many.

### Fixed
- A full-colour 3MF saved with white and black parts opens again in Meshwright as the model, not as
  its two parts with walls inside.

## [2.24.0] - 2026-12-17

**Fixes from trying 2.23.0 on real models.**

### Fixed
- **A head held by its hair too gets its cut.** Where long hair or a hat brim joins the head to the body as well
  as its neck, Suggest cuts now keeps the cut through all of it at the neck, where before it left the head out
  with "no single cut worked there".
- A cut face could fold over on itself where two parts of it touch at one point, as two legs side by side can.
  The part was then not quite closed, with an edge of four faces. The face is now filled as two.
- Dragging a curved cut's point round the back of a neck keeps it there. It used to jump to whatever came in
  front of it under the pointer, such as a lock of hair a centimetre nearer. It still follows the surface you
  see, and never goes to one hidden just behind it.
- **Make** says how long it will take as measured for cutting: about 40 seconds for a 5-million-face figure,
  where it said 25 and took 45.

## [2.23.0] - 2026-12-17

**Suggest cuts can now suggest curved cuts.**

### Added
- **Curved suggestions.** Where the narrowest way through a place bends, round a chin or along the crease of a
  shoulder, and a flat cut there would be much larger, Suggest cuts gives a curved cut, as if you had clicked the
  points round it yourself. It is also tried where no flat cut works. It is in the list as a curved cut, so you
  can drag its points like one you drew.
- Where a curved cut would leave no room for a joint, the flat cut there is suggested instead, if it works and
  costs no other cut. A posable ball needs a flat cut, so with **Posable balls** ticked those places stay flat.
- A model only a few millimetres across is told so, as most places on it are too close together to cut. A
  file made in metres opens that small: **Fix scale** puts it right.
- MCP: a cut from `suggest_cuts` may have a `loop`; `preview_cuts` and `make_cuts` take it as it is.

### Fixed
- Cutting a model made of pieces pushed into each other could leave a few points a hundred-thousandth of a
  millimetre apart. The model was closed, but in an STL, which keeps less precision, they fell together and the
  edges round them had three or four faces. Such points are now made one, only where the model stays closed.
- The note for a head, arm or leg that no cut frees no longer suggests a curved cut, as one has been tried.

## [2.22.0] - 2026-12-17

**Meshwright suggests where to cut any model, not only a plain figure.**

### Added
- **Suggest cuts**, in Draw cuts: looks at the model from every side and lists the places where it parts well.
  It works on a figure on a base, a scene with bags and props, an animal or a machine. The base comes off
  first, just above its top, so legs can come off too. The cuts are in the list like ones you drew, for you to
  keep, change or remove, and nothing is cut until you press Make.
- Every suggestion is tried on the model itself, together with the others: none of them cross, and each has
  the joint that fits there (a locking tab, else a pin, else none, with a line saying what is left to glue).
  Tick **Posable balls for the head, arms and legs** for a figure you want to pose.
- Parts are called Head, Arm or Leg only where that is clear, and otherwise by where they are: Right side, Back,
  Top.
- A drawn cut can go **Through the whole model, small bits left on**: just over a rough base it no longer
  takes every stone off as a crumb. The suggested base cut uses it.
- MCP: `suggest_cuts`, and `"scope": "main"` for a cut that leaves small bits on.

### Fixed
- **Split a figure** could miss a limb, or find a wrong one, where a tiny gap or an edge in the model let one of
  its measuring lines slip through and join an arm to the head beside it.
- A "Queued" notice stayed on screen for good when the job that waited was a quick look, such as Find the parts,
  and the model's tab could go on showing that it was busy.

## [2.21.0] - 2026-12-16

**A filament and resin guide, and models printed in several materials from outside to inside.**

### Added
- **Filament and resin guide**, under **?** (Help): what each kind of material is good for, its drawbacks,
  how to print it and how to handle it safely, with TPU split by hardness. Products from many makers are
  listed with the figures from their data sheets, each with its test and its source, and up to eight can be
  compared side by side. Figures tested in different ways are marked, and missing ones are shown as missing.
  It works offline.
- **For my model**, in the same guide and from Print check: say what the part is for, and every filament or
  resin goes under Fits, Fits with care or Does not fit for your printer, with the reasons. It looks at the
  model's size and thin walls, the makers' own figures, and what your printer's maker says it can do; you can
  fill in or change what your printer can do. The rules are fixed, nothing is ranked, and you choose.
- MCP: `find_materials`, `material_details`, `compare_materials` and `materials_for_model`.
- **Skins and inside**, under Colour printing: a model in several filaments from its outside to its inside,
  such as a soft TPU skin on a hard PLA inside. Give it one to six skins, each as thick as you type, and
  choose whether the first is taken from the model or added on the outside as a coat. Each part has its own
  material, filament, infill, nozzle size and colour. Look at the parts cut open, then save a 3MF that Bambu
  Studio and Orca Slicer open as one model in named parts, each with its filament. The card then lists what
  to set in the slicer, because a 3MF cannot carry the infill or the nozzle sizes.
- MCP: `material_preview` and `export_materials`.

### Changed
- **Hollow for resin** needs less memory on big flat models.

### Fixed
- Hollowing a model that sits very far from the origin (a kilometre) no longer fails or gives a wrong saving.

## [2.20.0] - 2026-12-16

**Save your cuts and use them again.**

### Added
- **Save these cuts** and **Open saved cuts** in Draw cuts: your cuts and their joints in a small file,
  without the model. They go back exactly on the same model, moved or repaired; they are resized for the
  same model at another size; on another figure each goes to the same share of its height and width, and
  Meshwright asks you to look at each one. Cuts you have just made can be saved too.
- MCP: `save_cuts` and `open_cuts`.

### Changed
- Draw cuts is quicker on very large models made of several pieces. On a figure of 5 million triangles, the
  slowest step of every preview went from about 10 seconds to 2.

## [2.19.0] - 2026-12-16

**Curved cuts, and clean meshes on every cut face.**

### Added
- **Draw a curved cut** in Draw cuts: click points round a limb, along a shoulder or the edge of a
  collar, and one smooth face goes through them all. Drag, add or remove points afterwards. It takes
  a locking tab, pins, dowels, snap pins or no joint, and goes in the same list, the same step and
  the same Undo as straight cuts.
- MCP: `preview_cuts` and `make_cuts` take a curved cut as a `loop` of points.

### Changed
- **Cut faces have a clean mesh.** A cut face was closed with thousands of long, thin triangles
  running from its edge to the pin. It now gets even triangles, fine at the edge and larger inside,
  so it shades evenly and is easy to paint, sculpt or cut again. The edge of the cut, the joints and
  the rest of the model are exactly as before.
- Large models are shown through a lighter copy on screen. Its flat faces now have even triangles too.
- **Split a figure** cuts the head off a little higher on the neck. On some figures it took a thin,
  fragile rim of the shoulders with it.

### Fixed
- Streaks of light across a cut face where a very large number of triangles met at one corner.
- **Split a figure** could leave out a good cut on a figure made of separate pieces.
- A locking tab where two pieces of a model overlap (clothes over a body, say) could leave a part
  open. The slot now goes through every piece it meets, and every part is closed.
- Pins, dowels and snap pins were refused as "too close to the edge" where two pieces overlap, even in
  the middle of the cut. They now go through every piece they meet, like a tab.
- An STL of posable parts could hold flat specks with no volume, which other programs counted as
  extra bodies. They are left out when the file is saved.

## [2.18.0] - 2026-12-15

**Draw your own cuts, joints that lock or pose, and a strip to find the right gap.**

### Added
- **Draw cuts** on the Cut card: draw a line across a limb for each cut, choose a joint for it, see
  what is wrong before anything is cut, then make all the cuts in one step. Joints can be placed by
  hand, and **Work out the savings** says what the cuts save in supports.
- **Locking tab**: a flat joint that goes in one way round only and cannot turn.
- **Posable ball**: both faces are rounded so the limb tilts much further than with the ball joint,
  as **Poseable** (a close fit) or **Free** (a loose one). Meshwright measures how far it tilts on the
  parts themselves. In Draw cuts and in **Split a figure**.
- **Fit test strip**: one small print with the same joint at five gaps. Say which number fits best,
  and Meshwright uses that gap for that joint on that printer. How well a joint holds still depends
  on your printer and material, so print a test first.
- MCP: `preview_cuts`, `cuts_savings`, `check_motion`, `make_cuts`, `fit_strip`, `fit_strip_current`
  and `fit_strip_answer`; `split_figure` takes `"posable"`.

### Changed
- Each open model keeps its own unit (mm, cm or inches), also after a restart. Before, one setting
  served every tab, so a model could be measured in another one's unit.
- **Sharp edges look sharp** in the 3D view. Light was smoothed across every edge, so raised letters
  and cut faces looked melted; now only rounded surfaces are smooth. Files are not changed by this.
- The gap you keep from a fit test strip is used by the plain **Cut into parts** and by **Split a
  figure** too, on that printer, unless you type a clearance. **Use the usual gap again** forgets it.

### Fixed
- **Split a figure** tries every cut on the model before it lists it. Before, some could not be made,
  and on a figure with wide hips an "arm" could be the whole body. A limb that one cut cannot take
  off is named above the list, with what to do.
- Cutting one limb could cut another part of the model where the cut's plane only touched the limb.
- **Hollow** says in words when a model is not closed. With Manifold 4 it could stop with "Not
  manifold".

## [2.17.1] - 2026-12-15

**Letters and names on new installs, and Cut to fit for models in parts.**

### Changed
- **Cut to fit** works on a model already in parts: each part too big for the printer is cut on its
  own, and the parts that fit are left exactly as they are. Labels carry on from the last letter
  used, one Undo takes it back, and if a part cannot be cut it says which and why and changes
  nothing. Make printable's Cut to fit step does the same. Before, it asked you to Undo back to the
  whole model. MCP: for such a model `fit_plan` gives `to_cut`, a plan for each part too big, in
  place of one set of `counts` and `planes`.

### Fixed
- A model made of **several pieces** no longer keeps a second copy of its faces and texture
  coordinates for Revert and Undo: about 70 MB less memory after opening a textured model of 1.5
  million triangles, and smaller undo files, on the computers where this happened.
- **Watching a folder** that is reached through a link or a junction no longer opens Meshwright's
  own saved files as new models.
- **Letters on cut faces and names on plinths** work again on a new install. Manifold 4.0.0, out on
  9 December 2026, dropped an option they used, so copies installed from the ZIP since then could
  not make them. Both the older versions and 4.0.0 work now, and the installer stays below 5.
- **install.bat** reads its list of optional packages as UTF-8, whatever the language of Windows.
- **install.bat** started from a PowerShell 7 window no longer refuses the Python it downloaded as
  if the file were bad.

## [2.17.0] - 2026-12-15

**Tidier cuts, bases and shells, and quicker colour files.**

### Added
- **Plinth**: the name can go on the plinth's **front side** as well as its top, raised or engraved,
  following the curve on a round plinth. A name too big for the side says how tall the plinth must
  be, or how small the letters, or to put it on the top.
- MCP: `add_plinth` takes `name_on` ("top" or "side").

### Changed
- **A flat base that is tilted** (a figure on a plinth a few degrees off) is found now: it touches the
  plate along one edge and the rest of the base would print in the air. Make printable's **Flat
  base** step cuts up to where the base ends when that is a sliver, or else turns the model up to 5°
  so the whole base sits on the plate, one Undo step. Further off, it says to stand it on that face.
  `check_base` says `tilt_deg`.
- **Split a figure** cuts an arm that hangs so close to the body that it was cut well below the
  shoulder (60 mm or more on a tall figure) at the shoulder instead, with a slanted cut in the gap
  beside the body. Other arms are cut as before, and an arm that touches the body is cut level.
- **Hollow** makes the inner wall with up to about 85 % fewer triangles (less on a finely detailed
  model), checked to be no more than 1 % thinner, so the file is smaller. A small figure or a plate
  of parts is planned and drilled about nine times quicker; other models take about as long as
  before. The thinnest wall is now measured over the whole inner wall, not just at its corners, so it
  can read a few hundredths of a millimetre less than before.
- Before a printer has been picked, the alert, its **Fix it** and the checkup report go by no printer.
  They went by the one the list started on, often a resin printer, so a base that only touches the
  plate could go unsaid on a new install.
- Saving a 3MF is quicker on a big model (about a third less time at 1.3 million triangles), and the
  dithered full-colour export about a quarter quicker. Both write the same file as before.

## [2.16.0] - 2026-12-11

**An alert when a model opens, and a checkup report.**

### Added
- **The alert when a model opens.** A file with problems for the slicer says so over the model, one
  sentence each: *3 open holes and an uneven base found*. **Fix it** repairs it and, for a base that
  only touches the plate, cuts a sliver off the bottom so it stands flat. It needs no printer, and
  Undo takes each change back. **Export as it is** and **Show me where** (every problem spot lit at
  once) are beside it. It can be turned off, and on again in the Health card.
- **Checkup report.** **Save checkup report…** in the Health card saves one web page with two
  pictures of the model, its size, every problem in words, how it stands and what needs supports,
  and, with a printer chosen, whether it fits and prints and the material, cost and time. It opens
  in any browser and prints to PDF. Name it *.json* for the same report as data.
- **Make printable** has a **Flat base** step, on by default: a model that only touches the plate
  gets the least cut off the bottom that lets it stand (at most 2 mm, and 5 % of its height).
  Filament printers only.
- MCP: `check_base`, `export_checkup`, and the `base` step in `make_printable`.

### Changed
- **Make printable now cuts a flat base by default** when a filament model only touches the plate:
  a round or lumpy bottom loses a sliver (often 0.2 to 0.5 mm), one Undo step. Untick **Flat base** to
  keep the bottom as it is; for MCP, leave `base` out of `steps`.

## [2.15.0] - 2026-12-11

**Full colour for PrusaSlicer.**

### Added
- **Export full colour** has a fourth way: **PrusaSlicer ColorMix**, for PrusaSlicer 2.9.6 or later.
  Each mix comes in as one of PrusaSlicer's mixed extruders, printed as whole layers of each filament
  in turn. Open it with File > Open Project; your printer settings stay as they are. The Layers view
  draws it as whole layers in turn; PrusaSlicer picks its own short repeat close to the shares.
- MCP: `export_full_colour` takes `method="prusa"`.

### Fixed
- Bambu Studio reads mixed filaments from a file it did not write only from **2.9.2**, not 2.5.3 as
  the app and the guide said. The method hint, the how-to-print steps and the guide now say 2.9.2.
- The how-to-print steps say how to bring the file into **Snapmaker Orca**: File > Import on an empty
  plate, geometry only, because opening it as a project would replace your printer settings.
- They also say to save from Bambu Studio with **File > Save Project As**, so the file Meshwright
  wrote stays as it was.

## [2.14.0] - 2026-12-11

**Make printable, all the way to the slicer.**

### Added
- **Make printable** has three more steps. **Cut to fit** cuts a model too big for the printer into
  parts that each fit and lays them out on the plate (off until ticked: a smaller size may suit you
  better). **Colours** paints a model with colours of its own with as many filaments as the printer
  holds, so the slicer opens it in colour, and keeps the texture; a model you have already painted
  is left as it is. **Open in slicer** saves a copy and
  opens it in the slicer chosen in Export file, or the first one found for the printer, but not a
  model that is not ready yet (off until ticked).
- The report says how many presses of Undo each step takes, now that cutting to fit makes two changes.
- MCP: `make_printable` takes the steps `fit`, `colours` and `slicer`, `slicer_id` and `holds`.

### Changed
- After **Show** in Split a figure, the camera goes back to where it was, unless you moved it.
- A tab whose every change was undone says **As it was opened, with changes to Redo**, and closing it
  says that Redo would be lost, instead of calling it changed.

## [2.13.0] - 2026-12-10

**Split a figure.**

### Added
- **Split a figure** on the Cut card. **Find the head, arms and legs** looks at a character and
  suggests one cut for each: the head through the neck, each arm and each leg at its narrowest
  place near the body. Each cut goes through that limb only, even where the plane also passes
  through the body or the other arm. Choose a join for each (a ball joint for the head and arms
  so they can be posed, pins for the legs, which carry weight), untick any you do not want, and
  split. It is one step: one Undo takes the whole split back. Then **A printer for each part**
  on the Export card can send each part to its own printer.
- A model that is not closed is told to run Repair first; a model that is not a figure gets no
  suggestions and is told to cut by hand. Where two shells overlap at a cut, the cut is refused
  and you are told to run Repair, rather than closing it wrongly.
- Arms raised above the head, a figure on a base, and a figure lying down (told to stand it up
  first) are handled. An arm hanging close to the body may be cut a little below the shoulder;
  to cut it higher, untick it and cut it by hand on the Cut card.
- MCP: `figure_cuts` and `split_figure` (94 tools). `cut_plane` takes `at`, a point, to cut only
  the place nearest it.

## [2.12.0] - 2026-12-10

**Joints that click, and a printer for each part.**

### Added
- **Snap pins.** A new way to join the two halves of a cut: pins with a small ridge near the tip
  that click into a groove in the hole, made to hold without glue (print one pair first to check
  the fit). The ridge is sized for filament or resin, from the printer you chose.
- **Ball joint.** For a limb cut off a figure: a ball on a neck on one part, a socket on the other.
  It clicks in and turns, so an arm or a head can be posed. On Auto the ball is 4 to 16 mm, sized
  from the cut face, so an arm 8 mm thick takes one. The Cut card says how big the ball is, how far
  it tilts before the cut faces meet, and how to print it. A cut through more than one limb, or a cut face too
  small for a 4 mm ball, is refused with what to do instead.
- **A printer for each part.** A model of several parts (a cut model, or one that came in pieces)
  can now be saved as one file per printer: choose a printer for each part on the Export card, and
  each printer gets its own file, named after it. A filament printer gets a 3MF with the colours
  kept; a resin printer gets an STL. A part too big for the printer you chose is still saved, and
  you are told which one and what to do. Saving again over the same names says which files it
  replaced, and anything that would be refused is said before the Save dialog opens.
- MCP: `list_parts` and `export_by_printer` (92 tools). `cut_plane` takes `"snap"` and `"ball"`.

### Fixed
- A PrusaSlicer 3MF painted with more than 16 filaments now opens with the right colours on the
  parts painted with filament 17 and up.

## [2.11.1] - 2026-12-10

**Smaller fixes from the open list.**

### Changed
- **The Open dialog shows only ZIPs with a model in them.** A Downloads folder full of other ZIPs
  no longer fills the list; tick **Show every file** to see them. Only the ZIP's table of contents is
  read, nothing is unpacked, and a ZIP kept online only (OneDrive) is not downloaded to check.
- **History remembers which model came out of a ZIP.** A ZIP of several models opens the one you
  chose last time, straight from History, without asking again. Its card says which one.
- **"Use my loaded spools" can be undone.** After it replaces your Filaments I own list, **Put my
  list back** brings your own list back.
- **Compare printers reads out one sentence.** A screen reader now hears which printer suits the
  model best, rather than every row again; a printer the model is too big for shows its sizes on
  one full-width line.

### Fixed
- **Two Meshwright windows no longer both watch the same folder**, which opened every new model
  twice. The first window keeps it; the other says so. A window that crashes lets go of it.
- The Open dialog's count no longer calls every file a model when **Show every file** is ticked.

## [2.11.0] - 2026-12-10

**Straight from ComfyUI, or from a folder.** A model made in ComfyUI, or saved into a folder you
choose, opens in Meshwright by itself, with no saving and opening by hand.

### Added
- **Send to Meshwright 📤**, a new ComfyUI node. Connect a mesh, or the file path from a save node,
  and the model opens in the Meshwright window in a tab of its own. If Meshwright is not open, the
  node starts it with the model. Install the ComfyUI nodes again from Meshwright to get it. It
  needs nothing but Python, so it works even where the other Meshwright nodes cannot load.
- **Watch a folder.** Choose a folder (ComfyUI's output folder, or where Blender exports) and every
  new model saved there while Meshwright is open opens by itself. Models already there are left
  alone, a model still being saved waits until it is finished, and a whole folder copied in opens
  only the newest three and says how many more arrived. What Meshwright saves there itself (an
  export, a batch fix, a model pack) is not opened again. Subfolders are optional. The folder is
  watched again the next time Meshwright starts, and **Watching: …** at the top shows it.
- **A model saved over opens as the new version.** When the same file arrives again (Blender's
  Export, ComfyUI saving under the same name), it opens beside the tab of the old version rather
  than switching to it; that tab keeps whatever you did in it.
- **Open with Meshwright.** `Meshwright.exe model.glb` opens the model in the window already open,
  rather than a second window, or starts Meshwright with it. Several files opened at once share
  one new window.
- For AI assistants: `show_in_window` opens a file in the person's Meshwright window, so they can
  see what was made (90 tools).

### Security
- The window takes models from this computer only (127.0.0.1), with a password that is new each
  time Meshwright starts and that only your Windows account can read. Web pages cannot send to it.
  It opens model files and ZIPs on this computer's own drives, nothing else; nothing is run, and
  at most 20 models a minute are taken. It can be turned off in **Watch a folder**.

## [2.10.0] - 2026-12-10

**Open a ZIP, or a link.** Models shared as a ZIP or as a link on the web open like any other file.

### Added
- **ZIPs open directly**: Open model, the Windows dialog, dragging one in, or History. Only the
  models and what they read (textures, .mtl, .bin) are taken out; nothing in a ZIP is run, and
  anything else stays in it. A ZIP with several models asks which one, the richest format first.
  The Open dialog's preview lists the models in a ZIP before it is unpacked.
- **From a link…** in the Open dialog and the empty view: paste a link to a model or a ZIP. Dropping
  a link from the web browser, or pressing Ctrl+V with one copied, fills it in. Share links from
  Dropbox, GitHub and Google Drive are turned into download links; a link to a model's web page
  (Printables, Thingiverse, MakerWorld) says to copy the Download button's link instead.
- Safe by design: only internet addresses are fetched (never this computer or the home network,
  redirects included), at most 2 GB; ZIPs built to fill a disk, password-protected ZIPs and unsafe
  names inside them are refused, each with what to do instead. Unpacked ZIPs and downloads are kept
  in %LOCALAPPDATA%\Meshwright and tidied after 30 days.
- For AI assistants: `open_link`, and a `model` choice in `load_model` and `open_model` for ZIPs
  (89 tools).

## [2.9.0] - 2026-12-10

**Compare printers.** One model, several printers: which to print it on, and why.

### Added
- **Compare printers** card, under Cost and time. All of My printers, or up to eight you choose,
  side by side: whether the model fits each plate (and the size at which it would), how much detail
  is finer than each can make or thin enough to break, whether a painted model's filaments fit its
  slots, and the material, money and time.
- A **recommendation** in words: the printer that fits, keeps the detail, needs the fewest spool
  swaps by hand, then costs least or prints quickest. **Use this printer** chooses it in Print check.
- Quick after the first time: three printers in under a second on a model of a million faces.
- For AI assistants: `compare_printers` (88 tools).

## [2.8.1] - 2026-12-10

**Load your printer, and what changes throw away.** Colour printing now says where each filament
goes in your printer, uses the spools you have loaded, and prices every filament change by its
colours.

### Added
- **Load your printer.** Under the filament changes, each filament with the slot it goes in, as the
  printer names it: "AMS 1, slot 2", "CFS 1, slot 3", "MMU3 slot 3", "Tool 4". On one of My
  printers with its spools listed (in slot order), each filament goes where a spool of its colour
  already is, and each slot says what to do: already loaded, near shade loaded, load this colour,
  or swap out the spool there.
- **Use my loaded spools** under "Filaments I own": reduce the colours to what is loaded now.
- **Purge by colour pair.** Each filament change is priced by its two colours (a pale colour after
  a dark one flushes the most), from published slicer settings: about 0.2 to 1.1 g of PLA per change
  on one nozzle plus the prime, a set 80 mm³ on an MMU3, and next to nothing on a tool changer. The
  costliest pairs are named. Cost and time adds the same purge, weighed in the chosen material.
- For AI assistants: `filament_changes` returns the load plan (`load`) and the purge (`purge`).

### Changed
- Cost and time's purge was a flat 0.3 g per change on one nozzle; it is now priced per pair of
  colours, about 0.5 g on average with the prime, as Bambu's own example works out. So painted
  models cost a little more than before; that is closer to what the slicer says. A purge typed
  into its box still wins.
- Two-nozzle printers (H2D, X2D) printing two filaments switch nozzles rather than flush.
- One of My printers with more spools listed than the machine holds as sold (a second AMS, say)
  now holds that many.

## [2.8.0] - 2026-12-10

**My printers, and many more printers.** Keep the printers you own at the top of every
printer list, make your own, and choose from 24 more machines.

### Added
- **My printers.** Add any printer to your own list with **★ Add to My printers** next to the
  printer you chose. Your printers come first in every printer list, so choosing one is one click.
  - Give each a name you know it by, the nozzle fitted now, the spools loaded (colour, material,
    price) and your price per kilogram or litre. Cost and time uses that price when its own price
    box is empty.
  - Two of the same printer are told apart: "Creality K1" and "Creality K1 (2)".
- **Create your own printer**, for a machine not in the list: its name, filament or resin, build
  size, and nozzle or pixel size. Every check uses it like any other printer.
- **24 more printers**, each with a link to where its numbers come from:
  - **Bambu Lab:** A2L, P2S, X2D, H2S, H2C and H3C.
  - **Prusa:** CORE One+ INDX, CORE One L+ and CORE One L+ INDX.
  - **Creality:** K2 and K2 Pro.
  - **Anycubic:** Kobra S1 Max and Kobra 3 Max.
  - **Elegoo:** Centauri Carbon 2.
  - **QIDI:** Plus4, Q2, Plus5 and Max4.
  - **Others:** Snapmaker U1, Flashforge AD5X, and Voron 0.2 and Trident.
- Printers now record how they hold filaments (AMS-style units, MMU, tool changer, or both) and
  how many as sold and at most, with the source and the date it was checked.
- A **start-up window** that says what Meshwright is, with links to support it on Gumroad and to
  the Geekatplay YouTube channels. Click anywhere (or press Esc or Enter) to start.
- **About** asks you to subscribe on YouTube: @geekatplay (English) and @geekatplay-ru (Russian).
- Three new tools for AI assistants: `list_my_printers`, `save_my_printer` and `remove_my_printer`,
  making 87. Your printers also come first in `list_printers`.

### Changed
- **Bambu Lab H2D:** the build width is now 325 mm, what one nozzle reaches (Bambu's figure).
  The 350 mm before was the travel of both nozzles together, so a model could be said to fit
  that no single nozzle could print.
- **Bambu Lab A1 and A1 mini:** up to 16 filaments with the AMS Hub (was 4).
- Filament changes on tool changers (Snapmaker U1, Prusa INDX, Bambu H2C) are now costed as tool
  changes: seconds each, not a minute of purging.
- The window opens faster: the 3D engine now loads after the page is drawn.

## [2.7.0] - 2026-12-10

**Hollow for resin.** Print a figure as a shell with drain holes, and use a fraction of the resin.

### Added
- **Hollow** card (for resin printers). It hollows the model to a wall of the thickness you choose
  (2 mm unless you change it; 1 to 10 mm), and drills **drain holes** so the liquid resin inside can
  run out.
  - Before anything changes, it tells you how much resin hollowing saves: in millilitres, as a
    share, and in money at your price per litre.
  - Every hollow gets two holes, 3 mm across: one at its lowest point, near the build plate, where
    the resin drains, and one at its highest, to let air in.
  - **Add a drain hole** where you click, anywhere on the model with a hollow behind it.
  - **Plugs**: a plug for each hole, printed beside the model, 0.1 mm smaller all round, to glue in
    after curing.
  - The outside of the model is unchanged except at the holes. Its texture, colours and filaments
    are kept, and one **Undo** takes it all back.
- The wall is measured after hollowing. If the grid would leave it thinner than you asked
  anywhere, the hollow is made smaller until it is not.
- A warning when the model is hollow underneath and open towards the build plate. On a resin
  printer that hollow pulls like a suction cup each time a layer peels, and can tear the print off.
- Parts hidden inside the model, such as an eye modelled inside a head, are taken out when
  hollowing, because in the hollow they would be loose. The log says how many.
- A model that already has a closed space inside it is not hollowed again; the card points you to
  **Add a drain hole** instead. Add a drain hole also works on a model hollowed elsewhere, or saved
  hollow and opened again.
- **Make printable** has a **Hollow for resin** step you can tick. It runs only for a resin printer.
- Three new tools for AI assistants: `hollow_preview`, `hollow_model` and `add_drain_hole`, making 84.

### Notes
- The figures come from the resin makers' own guides. Walls: Lychee 2.5 mm, Chitubox about 2 mm,
  Elegoo 1 to 3 mm, Prusa at least 1 mm. Holes: Formlabs at least 2.5 mm, others 2 to 3 mm.
  Prusa and Formlabs both ask for at least two holes per hollow.

## [2.6.2] - 2026-12-10

**Full colour layers, as they really print.** Zoom in on the **Layers** view and you see the
layers.

### Changed
- **Layers** (Colour printing > Full colour) now follows the zoom.
  - Zoom in and every layer and sublayer of each mix shows, sharp, with a faint line between layers
    as the real beads have. Zoom out and they blend smoothly into the mixed colour, without the
    shimmer of stripes too fine for the screen.
  - Before, the view was always seen from 60 cm away, so zooming in showed flat patches of colour
    instead of the layers.
- The **Seen from** slider now starts at **As you zoom**. Its distances (25 cm to 4 m) are still
  there to show what your eye would make of the stripes from that far. They now follow published
  figures: a repeat of about 0.2 mm looks like one colour from arm's length, and 0.4 mm still shows
  stripes.
- **Slopes and tops** now look as they print with Bambu Studio's mixed filaments.
  - A slope is a staircase of layers, so on a slope each layer shows a step of the sublayer printed
    last in it: the higher-numbered tool, as Bambu Studio stacks them.
  - A flat top is that one filament, and an underside the one printed first.
  - With layer bands, each step is its own layer's filament, so slopes show wide rings of each.

### Added
- When much of a mixed colour sits on tops, undersides or slopes more than 40° from upright, the
  hint under the view says how much. There the print shows one filament, not the mix; stand the
  model more upright or give those faces a filament of their own. (Bambu's own guide keeps mixes
  within 40° of upright.)

### Notes
- If you had moved the Seen from slider before, it starts again at As you zoom.

## [2.6.1] - 2026-12-09

**Plinth and name plate.** Stand the model on a base, with its name on it.

### Added
- A **Plinth** card in **Fix & shape**, under Cut: a **round**, **rectangle** or **follow
  outline** base, the margin round the model and the height yours to set. The model sinks into it
  (half a millimetre unless you choose deeper), cut flat where it touched, so the two are one solid
  that prints in one go and stands steady. The top edge has a small chamfer. Parts standing side
  by side (two feet, two figures) share one plinth.
- It says when the model barely stands on the plinth: it touches on only a few square
  millimetres, or a foot hangs just above without touching. **Sink into plinth** a little deeper
  and it reaches.
- A **name** on the plinth, up to 24 characters, on the top in front of the model, raised or
  engraved, in the same clear font as the part labels. The plinth widens to fit it.
- With filaments chosen in Colour printing, the plinth and the name can each have a **filament of
  their own**; otherwise the plinth takes the colour of the model's foot.
- **Update plinth** tries another shape or size in place of the last one (the old one stays if the
  new one cannot be made); one Undo takes it off. A second plinth under the first is refused.
- For AI assistants: `add_plinth` (81 tools). The installed program's self-test builds one.

### Notes
- The model must be closed where it touches the plinth: a model with holes there is asked to be
  repaired first. Parts at different heights (cut apart, or laid out on plates) are refused.
- Every face of the model above the plinth keeps its texture, colour and filament exactly; the
  plinth shows one colour of the texture, the one at the model's foot.
- Raised letters in the plinth's own colour are faint in the Shaded view: the Clay view, or a
  filament of their own, shows them clearly.

## [2.6.0] - 2026-12-09

**Stand for printing.** See what will need supports, and let Meshwright find the way up that
needs the fewest. A new card in **Before you print**, under Print check.

### Added
- **Show overhangs** colours every surface that faces down too flatly to print on thin air:
  flatter than 45° from level on a filament printer, 30° on a resin one (the printer chosen in
  Print check decides). Beside it: how much area needs supporting (its footprint on the plate,
  in cm²), the print's height, and **islands**, points that start in mid-air such as the tip of
  a spike pointing down, which need a support of their own.
- **Find the best ways up** tries about 160 ways of standing the model (its six sides, its
  largest flat faces laid on the plate, and an even spread in between) and offers up to three,
  each with its numbers next to how it stands now (fewer when one way wins on every count, and
  never two that come to the same numbers):
  - **Fewest supports**: the least area to support, never more than the best of the
    square-on turns that something holds on the plate;
  - **Balanced**: a shorter, quicker print than Fewest supports, for a few more supports;
  - **Steadiest** (filament: the most area on the plate) or **Gentlest layers** (resin: the
    smallest flat layers to peel off the film).
  **Use this** turns the model and frames it again; texture, colours and filaments turn with it,
  and one Undo takes it back. If the model barely touches the plate as it stands, the card says
  it could topple. Nothing is turned until you choose. A way balanced on an edge, with nothing on the
  plate and no supports to hold it, is not offered; nor is one taller than your printer builds.
  A model in several parts is stood as one, and the card says so.
- **Make printable** has a new step, **Stand for printing**, off until you tick it (which side
  faces up is your call): it turns the model the way that needs the fewest supports.
- For AI assistants: `overhang_map`, `orient_options` and `orient_for_print` (80 tools).
- The installed program's self-test checks the overhang measure and the search.

### Changed
- Make printable runs its steps in its own order (repair, size, walls, stand, check, cost)
  whatever order an AI assistant lists them in.

### Notes
- A surface resting within one layer of the plate (the layer height of the printer chosen in
  Print check; 0.2 mm without one) counts as on it, in the numbers and in the colours alike. The overhang area is
  measured exactly on the model; supports that land on the model rather
  than the plate are counted as if they reached the plate, so the support volume is a rough
  upper figure for comparing ways up, not a slicer's estimate.

## [2.5.7] - 2026-12-09

**One 3MF per plate.** A model laid out over several plates now reaches your slicer plate by
plate.

### Added
- **One file per plate.** When **Lay out on the plate** needed more than one plate, exporting 3MF
  with **Each part its own object** ticked saves one file per plate beside the name you chose:
  *Robot - plate 1 of 3.3mf*, *Robot - plate 2 of 3.3mf* and so on. Each opens in any slicer laid
  out as it was in Meshwright, each part an object of its own, with its filament colours. Open
  one, slice it, print it, then the next.
- Each file opens on the printer and filaments you already have set up in your slicer. A single
  file holding several plates would have to be a Bambu Studio or Orca project, and opening one
  replaces your printer and filament settings with the ones inside it, so Meshwright does not
  make one.
- Parts moved off their plates since, or saved with a different **Model made in** setting, are
  saved together in one file, and Meshwright says why. Undo and Redo bring the plates back with
  the layout, and so does putting a tab away and coming back to it.
- For AI assistants: `export_model` with `parts` does the same and lists the files in
  `result.plates`.

### Changed
- After Lay out on the plate, the card says how many files the export will make instead of
  suggesting the slicer's Arrange.

## [2.5.6] - 2026-12-09

**Part labels.** The faces of a cut now carry matching letters, so the parts of a model cut in
pieces are easy to put back together.

### Added
- **Label both cut faces** on the Cut card (and `cut_plane` for AI assistants): the same letters
  are engraved in both faces of the cut, 0.6 mm deep in filament (0.4 mm in resin). They are cut
  in, never raised, so the faces still meet flat, and each face reads the right way round when
  you look at it.
- **Auto letters.** Each cut takes the next letter, A, then B, then C; Undo gives a letter back,
  and a letter stays taken however many steps follow.
  Or type your own, up to 8 characters. A cut through two legs labels each: C1 and C2.
- **Placed and sized for you.** The largest letters that fit (up to 15 mm), where the face has
  room, clear of its edges and of any pins or dowels; turned a quarter if they fit only that way.
  Never smaller than prints clearly: 5 mm letters in filament, 3 mm in resin.
- **Cut to fit can label every joint** (A, B, C…; A1, A2… where one cut makes several joints, as
  on a grid of cuts), each label kept clear of the cuts made after it.
- **Letters that print.** Set a little wider apart than the font's own spacing, so pairs like AA
  never leave a wall too thin to print between them; checked against the part behind over the
  whole label, so a long label fits a narrow face it really fits.
- **The font.** Atkinson Hyperlegible Bold, made for legibility by the Braille Institute, so 1, l
  and I stay distinct when small. It ships with Meshwright under the SIL Open Font License, with
  the fontTools library to read it.

## [2.5.5] - 2026-12-09

**Pins and dowels.** A model cut in two now goes back together in the right place, one way only.

### Added
- **Join the parts with pins or dowels** on the Cut card (and `cut_plane` for AI assistants).
  *Pins*: a peg on the lower part and a hole for it in the upper part; the gap between the parts
  grows by itself so the peg stands clear. *Dowels*: a hole in each part, and the dowels printed
  as separate pieces beside the model, standing up so they come out round.
- **Keyed.** A second, smaller pin as far from the first as the cut face allows, where the part
  behind is deep enough for it, so the parts cannot be put together turned round. If there is no
  room for one, the result says so. A cut through two legs gives each leg a pin of its own, sized
  to that leg.
- **Placed and sized for you.** Each pin goes where the cut face has the most room; its size and
  depth are worked out from the face and the part behind it, or typed in. The depth is checked
  against every face over the hole and its wall, so a hole never breaks into a thin feature behind
  the cut (a groove, the gap under an arm). Models made in centimetres or inches get pins sized
  in real millimetres.
- **The fit you set, exactly.** The clearance (0.2 mm on a filament printer, 0.1 mm on resin, to
  start) is the gap on every side between pin and hole in the saved file: both are drawn with flat
  sides on their circles, so a 48-sided hole is not a little tighter than a round one.
- **Refused in words** where the cut face is too narrow or the part behind it too thin for a hole
  with a sturdy wall (three of your printer's finest lines, at least 1 mm), with nothing changed.
- Everything the cut does not touch keeps its texture, colours and filaments exactly; holes and
  pins take the colour of the cut face. Undo takes it all back.

### Fixed
- **Cut, Undo, cut again** could cut in the wrong place: the height stayed at the halfway point
  of the cut model, not of the one Undo brought back. A height you have not moved yourself now
  follows the model back to halfway; one you chose stays where you put it.

### Not yet
- *Cut to fit* does not add pins to its cuts yet.

## [2.5.4] - 2026-12-09

**Quicker moves.** Edits that move a model or its pieces without changing its shape now take
about a third of the time on big models.

### Changed
- **Moving pieces, Set size, Fix scale, Lay out on the plate and turning a model** reuse what
  Meshwright already knows about the model's faces (its pieces, holes, edges) instead of working
  it all out again, and the viewport moves the copy it is already drawing instead of making a new
  one. On a model of 1.3 million faces a move or a resize takes about 1.2 seconds instead of 4.
  The results are exactly the same as before: every check, every number in the pieces list.
- **Checking a model** after any edit is a little quicker too: looking for duplicate corners and
  very thin triangles now skips what cannot be one, with the same answers.
- Saving straight after a move, a resize or a turn no longer measures the model a second time.

## [2.5.3] - 2026-12-09

**Review release.** A second engineer went through the whole app for hidden bugs and slow spots.
Nothing new to learn; things are more correct and quicker.

### Fixed
- **Texture after Undo.** After turning a model and then reducing it, Undo could keep the reduced
  model's texture on the turned model. After Generate PBR, an Undo of an earlier edit could bring
  the old texture back. Each step now keeps the texture it was made with, and a texture you
  generate stays through Undo and Redo.
- **A coloured STL with 8 or more filaments** opened again in the wrong colours: the file's
  header holds seven exact colours and the eighth was cut short. The first seven now come back
  exactly and the rest within a shade (old files open better too).
- **Colour limits by hue, saturation or brightness** kept using the previous picture after a new
  one was loaded with Generate PBR or a texture folder.
- **The how-to-print notes** of layer bands and dithered exports named the colour of the free mix,
  not the one the file prints after its layers are rounded (up to a just-visible difference).
- **Simplify on a model of a few faces** gave a technical error; it now says the model is too
  small to simplify further.
- **An empty file** (a point cloud, or an export with no triangles) is refused in plain words, and
  the model open stays open.
- **A turn typed or sent with rounded numbers** could grow the model a hair with every turn; a turn
  is now always an exact rotation.
- **A damaged FBX** could close Meshwright, and **an STL that stopped part-way** (an interrupted
  download) could leave it working for ever. Both are now refused at once, in plain words.
- **A textured model saved as GLB** came back lying on its back when opened elsewhere.
- **Two textured OBJ files saved to one folder** shared one texture file, so one of them reopened
  in the other's colours. Each now has its own, named after it.
- **Text model files not saved as UTF-8** (an OBJ or STL with an accented name in it, from older
  Windows programs) now open, UVs and all.
- **A save that fails part-way** (disk full, USB stick pulled) no longer leaves a broken file in
  place of the earlier one: exports are written whole, then swapped in.
- **Messages when a file cannot be saved or read** say which file and what to try, instead of a
  raw system error.
- `export_mixed_3mf` (MCP) refuses a model in full colour, whose mixes it would have planned again
  differently; `export_full_colour` keeps the mixes the window shows.

### Changed
- **Faster:** exports measure the model once, not twice: STL, GLB and PLY about 4 times quicker
  (1.6 s to 0.35 s on 1.3 million faces), 3MF and OBJ a second or more. Dithered full-colour export about 40% (10 s to 6 s on 1.3 million faces); removing
  pieces of a textured model from 5 s to 0.3 s; the model check about a fifth; Reduce colours and
  Make full colour about 0.3 s; the paint preview after an edit about twice as quick.

## [2.5.2] - 2026-12-09

**Fit your printer.** Cut a model that is too big into the fewest parts that fit, and lay them
out on the plate.

### Added
- **Cut to fit** (Cut card, *Fit your printer*). For the printer chosen in Print check, the card
  says whether the model fits as it stands, and if not how many parts it needs. Cut to fit makes
  the fewest straight cuts that leave every part within the plate (5 mm kept free round the edge)
  and the printer's height, equal parts along each direction, every cut face closed.
- **Lay out on the plate.** The parts go flat on the plate, 5 mm apart, each turned a quarter if
  that fits better; further plates beside the first when one is not enough. Pieces that touch or
  sit inside each other stay together. Works on any model of several pieces.
- **Each part its own object** when exporting 3MF, with or without filament colours, so the
  slicer receives the parts separately and its Arrange can spread them over its plates.
- MCP tools `fit_plan`, `cut_to_fit` and `lay_out_parts` (77 in all); `export_model` takes `parts`.

### Changed
- **Print check** judges a model in separate parts part by part: it fits when each part fits the
  plate, since the parts can go on plates of their own. Before, a model cut to fit and laid out
  was measured as a whole and told to shrink.
- **Moving pieces** starts at once on a large model: picking up the selection took about a fifth
  of a second on 1.3 million faces, now a few thousandths.

### Not yet
- The cut face still shows one colour of the texture around it; a texture of its own is later work.

## [2.5.1] - 2026-12-08

### Fixed
From the second engineer's review of 2.5.0:
- **A cut at a round height** on a model saved with single-precision corners (most STL, OBJ and
  GLB files) could leave hair-thin slivers along the cut. Corners that lie on the plane are now
  recognised as on it, so the cut is clean.
- **Cutting is about three times faster** on large models.
- **The Cut card** could show the old size of the model in the other directions after an edit,
  until it measured again. It now measures again.

## [2.5.0] - 2026-12-08

**Cut.** Cut a model in two with a flat plane, or cut a flat bottom so it stands firm.

### Added
- **The Cut card.** Choose a direction (across, side to side, front to back) and a position, or drag
  the plane shown in the viewport. Both cut faces are closed, so each part is a solid of its own.
  Keep both parts (moved a little apart, so they are two pieces in the list) or only one. The
  card shows the size of the cut face as you move the plane.
- **Flat bottom.** Cut a little off the bottom of a model that wobbles or stands on a curve. The
  card shows the area it will stand on, and suggests a brim when that area is small.
- Everything the cut does not touch keeps its texture, colours and filaments exactly; the new flat
  faces take the colour of the surface around them. One Undo puts the model back.
- A model with holes where the cut goes is refused with a plain message (run Repair first), and
  nothing changes.
- MCP tools `cut_preview`, `cut_plane` and `cut_flat_bottom` (74 in all).

### Fixed
From the second engineer's review of 2.4.15:
- **Dithered patches on walls that run diagonally** (seen from above, at 45 degrees to the sides
  of the plate) printed as whole-layer stripes instead of patches. They are now broken into patches
  like every other wall, in the file and in the Layers view.
- The Layers view could draw a flat top that sits exactly on a layer boundary one layer off from
  the file.
- **Batch fix** could, now and then, mark a model as failed while the window was reading its
  progress. The progress note can no longer fail a model.
- Messages: a model with too many triangles for 1 mm squares on its tops is no longer told to
  choose longer patches (only the walls' patches can be longer); the patch-length refusal names
  the lengths offered and no longer appears for the other methods. The slicer step no longer
  promises the patches blend at arm's length: a step or two back, sooner the shorter they are.

## [2.4.15] - 2026-12-08

**Dithered patches**: a third way to print full colour, for any slicer, that mixes flat tops too.

### Added
- **Export full colour > Dithered patches, any slicer.** Each mixed colour is cut into small
  patches of its filaments, one filament a patch, scattered so they never line up in stripes or
  columns: one layer tall and a few millimetres long on the walls, 1 mm squares on flat tops and
  gentle slopes. Each filament gets its share of the patches. Layer bands leave a flat top one
  filament; dithered patches mix it. The model stays closed and keeps its exact volume.
- **Patch length on walls**: 2, 4 or 8 mm (4 mm to start). Shorter blends sooner but leaves more
  start and stop marks on the walls; longer prints cleaner walls.
- The **Layers** view draws the patches exactly where the file puts them, at the patch length
  chosen, and blends them into the mixed colour from far enough away.
- The MCP tool `export_full_colour` takes `method="dither"` and `segment_mm`.

## [2.4.14] - 2026-12-08

Full colour, checked in Bambu Studio and tightened. From the second engineer's review of 2.4.13.

### Fixed
- **With no printer chosen, Export full colour now writes the filaments listed in the panel**, in
  that order, with the mixes the panel showed. It used to write cyan, magenta, yellow, white and
  black and quietly mix every colour again. When a chosen printer's tools do mean mixing colours
  again, the result says how many.
- **Asking for 64 colours on a smooth gradient gives 64.** A narrow range of colours (skin, sky, a
  grey ramp) was held to 32 and told it had only 32 colours.
- **A colour changed or added by hand gets its own mix straight away**, instead of keeping the old
  colour's mix until the next preview.
- **Making full colour again on a model with no colours of its own** says that it is grouping the
  last full-colour paint again, which can join colours but not split them, and to Undo for more.
- **A how-to-print file that cannot be saved no longer fails an export whose 3MF was saved.** The
  result says so, and the steps are still shown.
- The "only so many layers tall" note counts a first layer of a different height correctly.
- A flat model only a few layers tall, such as a 0.6 mm tag 40 mm across, is no longer called
  "probably in metres or inches" by Cost and time or filament changes. Only a model under 1.5 mm
  on its largest side is.

### Changed
- **Bambu Studio mixed filaments are confirmed:** the exported 3MF opens in Bambu Studio with its
  mixes loaded. The "not yet tried in Bambu Studio" warnings are gone.
- Mixing a colour with many filaments is about a hundred times faster (0.7 s to under 0.01 s with
  nine), which keeps the preview quick on printers with many tools.
- Notes about colour accuracy say it in words first ("a close shade", "a visibly different shade"),
  with the colour difference figure in brackets. Messages that pointed to Use CMYK now point to
  Full colour or Print check.

## [2.4.13] - 2026-12-08

**Full colour.** Print almost every colour of a model from five spools: cyan, magenta, yellow,
white and black, mixed in thin layers the way Bambu Studio's new colour mixing prints them.

### Added
- **Two ways to print colour.** Colour printing now starts with *How to print the colours*: **One
  filament per colour** (Reduce colours, as before) or **Full colour (mix C, M, Y, white and
  black)**.
- **Make full colour.** Takes the model's own colours, texture or vertex colours, with no reducing
  first: groups them into up to 64 colours (Auto, 16, 32 or 64) and gives each the mix that prints
  closest, at any ratio from 15 % to 85 % of two filaments or three (*Cyan 70 % + Yellow 30 %*).
  White and black make tints and shadows; without them a note says the colours will be weaker. A
  colour no mix can reach keeps its hue rather than turning grey.
- **Export full colour**, two ways: **Bambu Studio mixed filaments** (the mixes as Bambu Studio's
  own mixed filaments after your printer's tools, so Bambu Studio 2.5.3 or later splits each layer
  into sublayers itself; open the file on its own, on an empty plate), or **layer bands** any
  slicer reads (one filament a layer, in turn). The slicer steps are shown and saved beside the file.
- **Layers view and Seen from slider.** *Show on the model* has the model's colours, the colours it
  will print as, the **Layers** themselves (sublayers, or bands) and Out of reach. A slider from
  25 cm to 4 m shows how far away the stripes blend into one colour.
- **Calibrate to your printer.** Print the calibration card, measure its towers (a colorimeter, or
  an evenly lit photo), and type or paste the colours in: `#RRGGBB`, Lab or RGB, one tile a line.
  **Fit** adjusts the mixing model to your measurements and says how far off the predictions were
  before, how far they are now, and how far on towers it was not fitted to. **Use this
  calibration** keeps it for that printer and those filaments. **Stop using it** goes back.
- Six new MCP tools: `make_full_colour`, `export_full_colour`, `read_mixing_card`,
  `fit_mixing_calibration`, `mixing_calibration` and `forget_mixing_calibration` (71 in all).

### Changed
- **Use CMYK is gone from after Reduce colours.** Mixing the few colours left after a reduce threw
  away what mixing is for; its tools, views, export, card and calibration now live in Full colour.
- The ordinary Export colour 3MF refuses more than 32 colours and points to Export full colour.
- The calibration card's data file records the printer it was made for. Older cards still open.

### Note
- The Bambu Studio mixed-filament file follows how Bambu Studio's own (open) code reads mixed
  filaments from other programs; it has not yet been opened in Bambu Studio by us. If the mixes do
  not appear, export as layer bands. The calibration fit is tested on Prusa Research's published
  measurements and made-up cards, not yet on a card printed on our own test printer.

## [2.4.12] - 2026-12-08

Saves that cannot leave a broken file, and plainer words when a save fails. From the second
engineer's review of 2.4.11.

### Fixed
- **A save that fails half-way no longer breaks the file that was there.** A 3MF (mixed or
  ordinary) is written beside the file and moved into place only when it is whole. Before, a full
  disk or an unplugged drive could leave a broken 3MF in place of your earlier export.
- **Every export says in plain words why a file could not be saved,** the ordinary Export too, and
  a full drive is called a full drive, not a Windows error code.
- **A small model is no longer called "probably in metres or inches".** Any model under 80 mm got
  that note when its colours were reduced. Now it is said only for a model under 1.5 mm across;
  a small model is told that specks were judged at a hundredth of its size, and what to do if it
  should be bigger.
- **Each tab keeps the result of its own mixed export.** Exporting on another tab, or a calibration
  card, no longer hides it.

## [2.4.11] - 2026-12-08

A second engineer's review of 2.4.10's mixed export, every finding checked before it was taken.

### Fixed
- **A model saved with four decimals no longer exports with tiny holes.** A corner exactly a
  ten-thousandth of a millimetre from a layer boundary was counted on the boundary for one step of
  the cut and off it for the next, and a sliver of surface went missing there. Both steps now read
  the same answer, and the export stays one closed solid.
- **Fewer tool changes no longer changes the colour.** The simpler recipe is taken only when it
  prints within ΔE 10 of the nearest and keeps a colour in reach that was. Before, a pale green
  could print white and a violet grey, because they were "one filament".
- **A refusal comes before the save dialog.** A backing no tool holds, or a calibration card too
  big for the plate, is said before you pick a file, not after.
- **A file that cannot be saved is said in plain words** (open in another program, a character
  Windows does not allow, a folder that does not allow saving), not as a Windows error code.
- **An export finished on another tab keeps its result.** Come back to the tab and the card with
  the slicer steps is there, not only a passing notice.

### Changed
- **The export says what will not mix.** A flat top or bottom is printed in one layer, so a mixed
  colour there shows one filament of its recipe; when much of the mixed colour lies flat, or the
  model is too thin to hold a whole recipe, the card under the button says so.
- **Measure the calibration card on the sides.** The legend and the how-to-print file now say to
  read each tower on a side wall: its top is one layer and one filament.
- **Mixed 3MFs save about twice as fast** (940,000 faces: 2.7 s to 1.4 s) and are about a fifth
  bigger; the model inside is the same, byte for byte. The ordinary colour 3MF uses the same writer.
- **The cut needs about half the memory** on big models: it works through the surface in slices.
- The export card's warnings, errors and settings are read out by screen readers, and the keyboard
  lands on a button that can be pressed when the result is closed.

## [2.4.10] - 2026-12-08

Print the mixes: a 3MF that prints every mixed colour as its layers, and a calibration card.

### Added
- **Export the mix.** Under Use CMYK, **Export mixed 3MF…** saves the painted model with every mixed
  part of its surface cut into one band per layer, each band painted with the filament its recipe
  calls for on that layer (*C1 : Y3*: cyan, yellow, yellow, yellow, again). The model stays one
  closed solid and opens painted in Bambu Studio, Orca Slicer and Creality Print. Filament 1 in the
  file is tool 1 of your printer, and so on for every tool. Choose the layer height (0.12 mm to start
  with) and the first layer (0.2 mm); the cost line counts at the same heights.
- **A backing inside the walls.** *Auto* puts white behind a light model and black behind a dark
  one, for stronger colour; or choose white, black or none.
- **The slicer settings to make**, numbered on the card and saved beside the file as
  *…-how-to-print.txt*: the same layer heights, the object's filament for the backing, and the width
  of the coloured walls.
- **Calibration card.** **Make calibration card…** saves a card of towers, one per recipe your tools
  can mix, with a marker cube in one corner, a legend page (*…-legend.html*) that says which tower is
  which with room to write what you measure, and the data for the calibration to come.
- **Fewer tool changes for the same colour.** When two recipes look almost the same, the one with
  fewer filaments is used, and with black loaded, black for dark colours. The preview and the export
  agree.
- **For assistants (MCP):** `export_mixed_3mf` and `make_mixing_card`; `mix_preview` takes
  `first_layer_mm`. 65 tools in all.

### Notes
- This is the first version of printing the mixes: print the calibration card first, and make the
  slicer settings. The usual Export still prints each colour as its own filament. Bambu Studio's own
  mixed-filament format comes once it has been tried against a real project.

## [2.4.9] - 2026-12-08

Faster welds and mesh pictures, a truer deviation figure, and settings that cannot be wiped.
A second engineer's review of 2.4.3 to 2.4.8, every finding checked before it was taken.

### Fixed
- **Settings could be lost.** When the window and an assistant saved a setting at the same moment,
  everything remembered (the Blender path, cost calibration, logo, mixing tools) could be replaced
  by that one setting. Settings are now written whole and swapped in, and never overwritten from a
  file that could not be read just then.
- **The mixing cost ignored the model's unit.** For a model in centimetres the changes, minutes
  and purge under Use CMYK were ten times too low (25 times for inches). They now count the same
  layers as Filament changes.
- **The mixing cost went stale.** After a brush stroke, an undo or a resize that kept the same
  filament colours, the cost line kept its old numbers. It now fades and is counted again.
- **The deviation after Reduce reads true.** It was measured from point to point, so even a perfect
  result read about 1.6 %, and of three QuadriFlow layouts the closest could be ranked last. It is
  now measured to the surface itself: good results read a few tenths of a percent, and the best
  layout is the one kept. Lost detail is still flagged at 5 %.
- **QuadriFlow helpers end with Meshwright.** Closing Meshwright from Task Manager during a
  retopology no longer leaves a helper running.
- **A refused logo change no longer replaces the logo**, and a phone photo chosen as the pack
  background is kept the right way up.
- A face that named one corner twice could stop a weld with a Python message; a colour such as
  "red" typed by an assistant got Python's words; two quick changes to the mixing tools could be
  kept in the wrong order; a background picture removed from outside was noticed only after the
  model files were written. All fixed.

### Changed
- **Welding a detail on is much faster on low-poly pieces.** A 64-sided cylinder took 8 seconds and
  1.6 GB; it now takes 0.15 s and 29 MB, with exactly the same weld. On a body of 1.3 million
  faces a three-spot weld went from 4.5 s to under 1 s.
- **Mesh pictures in the model pack no longer freeze the window.** Their lines are drawn from the
  model's own points: 49 ms instead of 2.7 s at 1.3 million faces, with identical pictures.
- **The logo sliders** redraw only the preview while you drag.
- **For assistants (MCP):** `mix_preview` takes `scale_unit`.

## [2.4.8] - 2026-12-08

Use CMYK knows your printer's tools, and says what mixing costs in changes, minutes and purge.

### Added
- **Tools, under Use CMYK.** With a filament printer chosen in Print check, the Colour printing
  card shows that printer's tools, one row each, under a line such as *7 tools · tool changer,
  about 6 s a change* or *4 tools · one nozzle, purges every change*. Set each tool to **Colour**,
  **Support**, **Spare** or **Off**, and click a colour tool's swatch to match your spool. The
  colour tools are the filaments the mixes are made from, so the recipes follow at once. Your
  choices are kept for that printer from one run to the next; **Reset to this printer's tools**
  brings its own back.
- **Sensible tools to start from.** Four tools load cyan, magenta, yellow and white; five add
  black; seven (the Bambu Lab P3C) keep one for support and one spare; nine add Prusament orange
  and green, the two hues cyan, magenta and yellow mix least well. The P3C and the Prusa XL use
  their published numbers; every other printer's tools are worked out from the colour system it
  already has in Print check.
- **What mixing costs.** Under the recipes, one line for the painted model, such as *Up to 2
  changes a layer · about 25 min extra · 0 g purged* on a tool changer. It counts the tool changes
  when every colour prints as its recipe of alternating layers, at the layer height set in Print
  check. It is an estimate: your slicer may order the colours differently.
- **A warning before it costs you.** On a printer with one nozzle the card says that every change
  of filament purges plastic and mixing makes many changes. A printer that holds one filament is
  told it cannot mix, and which printers can.
- **For assistants (MCP).** Two new tools, `cmyk_tools` and `set_cmyk_tools`; `mix_preview` takes
  `printer_id` and `layer_mm` and answers with `tools` and `stats`. 63 tools in all.

### Fixed
- **After an update, the window could run the old version's scripts.** The window kept its own
  copy of the page's scripts, so a new page could meet old code and half a card would not work.
  Meshwright now clears that copy once whenever its version or its page files change. Your
  settings in the window are kept.

### Unchanged
- Mixing is still a **preview**: export prints each colour as its own filament. With no printer
  chosen, or a resin printer, the Inks row works as before.

## [2.4.7] - 2026-12-08

The mesh in every model pack, and a README in the order you work.

### Added
- **Mesh pictures in the model pack.** With Pictures ticked, the pack now also shows the mesh itself
  from the front and the side: every triangle's edges as light lines over the model in dark grey,
  on a dark-grey background, in both picture shapes (`pictures/mesh-16x9`, `pictures/mesh-4x5`) and
  on the pack's overview page. The lines get fainter as the triangles get smaller, so a dense mesh
  reads as a fine net rather than a white sheet. Your logo goes on them too. A model of more than
  two million triangles is left out, and the card says why.

### Changed
- **The README follows the panel.** Its features are grouped in the order the work is done (open,
  inspect, fix and shape, surface and colour, before you print, export and share), with a contents
  table at the top. Wall thickness, Make printable and Cost and time have their own sections, and
  the printer and MCP tool counts are up to date.

## [2.4.6] - 2026-12-08

Smart retopology tells you what it lost, and keeps the best of three attempts.

### Changed
- **Deviation is measured both ways.** The figure after a reduction used to ask only how far the
  new surface strays from the original. A low-poly shell that melts the fingers off a hand strays
  very little, so it read like a safe result: on a ball with five thin fingers at 800 faces it said
  2.8% while 26% of the size had gone. It now also measures how far the original is from the new
  surface, shows the worse of the two, and says **Detail was lost** when that is most of the gap,
  with what to do about it. The report gains `strayed_pct`, `lost_pct` and `lost_max_mm`.
- **Smart retopology tries up to three quad layouts and keeps the closest.** Where QuadriFlow starts
  its field changes how much detail survives; it used to start in the same place every time. Now up
  to three layouts are built side by side, each is measured against the original, and the closest is
  kept. Once one is in, the others get a short grace period and are stopped, so a layout that will
  never finish no longer holds a piece for two minutes, and one that fails is covered by the others.
  It leaves a processor core for the window and uses at most half the free memory, so a small laptop
  may build only one.

### Fixed
- **A copy of Meshwright without QuadriFlow.** It was always reported as installed, so smart
  retopology started a helper for every piece that failed at once, and the log blamed the mesh. It
  now says once that QuadriFlow is missing and uses uniform remeshing; with MeshLab missing as well,
  it says why it cannot run and what to install, instead of "Retopology made no change". Decimate no
  longer suggests smart retopology when that is missing too.

## [2.4.5] - 2026-12-08

Weld a loose detail on, and put your own background and logo on a model pack.

### Added
- **Weld selected.** A detail that only looks attached (an ear, a tassel, a sword tip sitting a
  hair away from the body as a separate piece) falls off when printed. Select it and the piece it
  belongs to, press **Weld selected** next to Remove selected (or right-click, **Weld together…**),
  and Meshwright adds a small solid bridge where they come closest, like a spot of hot glue: a little
  thicker than the printer can print, 1.2 mm on a 0.4 mm nozzle. **Bridge the gap** leaves the
  detail where it is; **Move it closer, then weld** slides it up first. One to three weld spots.
  The weld takes its texture and colours from the surfaces it joins and nothing else changes; a
  closed model stays closed. If the detail itself is too thin to print, it says so.
- **Your own background and logo on a model pack.** Choose a picture as the background and it is
  drawn behind the model in every picture and video instead of a plain colour. Add a logo and it
  goes small in the corner you choose, as a watermark, with its size and strength. Both are
  remembered until you change them, and each pack keeps a copy in a `brand/` folder and shows them
  on its pages.
- **MCP:** `weld_pieces`, and `pack_branding`, `set_pack_branding` and `clear_pack_branding`. A pack
  made over MCP carries the background and logo too.

## [2.4.4] - 2026-12-08

See which colours a few filaments can mix, before printing (CMYK preview).

### Added
- **Use CMYK: mixing colours from a few filaments, as a preview.** In Colour printing, turn on
  **Use CMYK** and Meshwright works out how each of the model's colours could be printed by
  alternating thin layers of the filaments you load (cyan, magenta, yellow, white and black to
  start with; change, add or remove them, 2 to 9). Each colour shows its recipe, such as *C1 : Y1*,
  and how close the mix comes. The **Ideal** view draws the model in the colours the mixes really
  print, and **Out of reach** marks the colours those filaments cannot make. Export does not change
  yet: printing the mixes comes in a following release.
- **A colour engine of Meshwright's own:** colour conversions and the CIEDE2000 colour difference,
  and a re-implementation of Prusa Research's prusa-fdm-mixer model (MIT), which predicts the colour
  of a layer mix from measurements of real prints. It is tested against Prusa's own measured prints,
  including a set the model was never fitted to.
- **MCP:** `mix_preview` gives the same answer to an AI assistant.

## [2.4.3] - 2026-12-07

Colour printing with up to 32 filaments.

### Added
- **Up to 32 filaments.** Colour printing now goes up to 32 filaments (it stopped at 16), the most
  Bambu Studio and Orca Slicer can paint. A painted 3MF with that many opens already painted in those
  slicers and comes back into Meshwright in the same colours. Past 16 the list of filaments becomes one
  compact row each, and the filament buttons in the painting tools show just the colour and number.

### Fixed
- **Add filament** stopped at 16 of your own spools even when more filaments were allowed.

## [2.4.2] - 2026-12-07

One button that gets a model ready for your printer, step by step.

### Added
- **Make printable: every step in one go.** A new **Make printable** card, right after Print check,
  repairs the model, checks its size, thickens walls too thin for your printer, checks it will print
  and says what it costs, one step after another. Each step reports what it did (Done, Nothing needed,
  Kept as it was, Not measured, Your call), with a button to the card where you can act. A size that
  looks wrong is only pointed out unless you tick **Put the size right**, or type the longest side you
  want. Every change is its own Undo step, and **Stop** keeps what was already done.

### Fixed
- **A Bambu Studio project painted with filament 19 or higher opens in the right colours.** Those
  filaments are written in a longer code, which was read as filament 18, and on a triangle split
  between colours it could shift the colours of the rest of that triangle.

## [2.4.1] - 2026-12-07

See what a print costs and how long it takes before you open your slicer.

### Added
- **Cost and time, before you slice.** A new **Cost and time** card, under Print check, says roughly how
  much filament the model takes (grams and metres) or how much resin (millilitres), what that costs at
  your price per kilogram or litre, and about how long it prints on the printer you chose, each with how
  far off it may be. A painted model adds its filament changes: the plastic purged and the time spent
  swapping. Slice the model once and type in what your slicer says: from then on the estimates for that
  printer come much closer. Supports are not counted yet.
- **For AI assistants: make a model printable in one go.** The new `make_printable` tool runs repair,
  the size check, wall thickening, the print check and the cost estimate in order for one printer,
  each change its own undo step, and reports what every step did. The same steps come to the window
  in the next version.

## [2.4.0] - 2026-12-07

Open your model in your slicer with one click, see how many filaments your printer holds and how often
the filament will change, and give a model pack a proper name.

### Added
- **Open in slicer.** The Export file card lists the slicers on your PC (Bambu Studio, OrcaSlicer,
  PrusaSlicer, Creality Print, Snapmaker Orca, ElegooSlicer, Anycubic Slicer Next, QIDI Studio,
  Orca-Flashforge, UltiMaker Cura, CHITUBOX, Lychee, Photon Workshop) and opens the model in the
  one you choose with a single click: a 3MF with its filament colours for a filament slicer, an STL
  for a resin one. The copy is kept in Meshwright's own folder for two weeks; save the project in
  the slicer, or use Export file for a copy to keep.
- **How many filaments your printer holds, and what that means for the print.** Multi-colour
  printers in the list now know their colour system (AMS, AMS lite, MMU3, CFS, ACE Pro, CANVAS,
  tool heads) and how many filaments it holds. In Colour printing, set how many your printer really
  holds with − and + (two AMS units: 8), and choose more filaments than that with + if you want.
  After reducing the colours, Meshwright counts how often the filament changes while it prints, and
  how many spools you would swap by hand when the model needs more than the printer holds, with the
  heights of the swaps and which filaments to load first.
- **Name your model pack.** The Model pack card has a Name box: type samurai-model and the folder
  and every file in it are called that, instead of a generator's name such as tripo_3a5f-44c1-9e0d.

## [2.3.3] - 2026-12-07

A documentation update; Meshwright itself works exactly as in 2.3.2.

### Changed
- **The ring design notes say what is built.** `docs/PRD-RINGS.md` still called itself a proposal;
  measuring a ring and **Fix this ring** have shipped since 1.7.0, and the notes now say so and
  what is still only an idea (other jewellery, a metal weight estimate).

## [2.3.2] - 2026-12-07

Tabs in the background take less disk space, and two windows opened at once no longer step on each
other.

### Changed
- **Tabs you are not looking at take less disk space.** Older undo steps of a tab you have switched
  away from are now compressed too, as they already were for the tab on screen: about a third less
  space for a large model with a long history. Switching back is just as fast.

### Fixed
- **Two Meshwright windows opened at the same moment no longer bring back the same models twice.**
  Only one of them takes the models from last time; the other starts empty. If a window stops
  unexpectedly, the next start can still bring its models back.

## [2.3.1] - 2026-12-07

Honest time estimates for Simplify, and tabs that come back whole even after a power cut.

### Fixed
- **Simplify says how long it will really take.** Smart retopology on a 330,000-triangle model said
  "about 20 seconds" and then took nearly two minutes. Its time follows the number of faces you ask
  for, not the model's size, and now the message does too. Because it sometimes cannot settle and
  is stopped after two minutes, it also says the longest it can take, for example "about 30 seconds,
  at most about 3 minutes". Decimate and Uniform give a closer figure too.
- **A power cut no longer costs you the tab you were working on.** The copy Meshwright keeps of each
  open model is now fully on the disk before it counts, so a power cut seconds after a change brings
  that model back as it was at its last change. It used to be possible for that one tab to be missing.
- **Textured models show their textures at once after a restart.** The textures as the viewport shows
  them are kept with the model, so a textured tab brought back after closing Meshwright, or after a
  crash, no longer spends a second or two preparing them again.

## [2.3.0] - 2026-12-07

Several models open at once, in tabs that come back after a restart; large models use a quarter
of the memory, and undo is near-instant.

### Added
- **Tabs: several models open at once.** Each model you open gets a tab along the top of the 3D
  view. Open, Ctrl+O or a dropped file opens in a new tab, or in place of the tab on screen if
  that one is still exactly as it was opened; a file that is already open just comes to the front.
  New, Ctrl+N and the **+** at the end of the tabs always open a new tab, and cancelling leaves no
  empty one behind. Each tab keeps its own camera, shading, detail, selection, colour and texture
  settings, last print check and undo history.
  - Work carries on in the background: a Repair started on one model and finished while you look
    at another stays with its own model. A message says it is done and its tab is marked until you
    look. Big jobs run one at a time, and a job waiting its turn says *Queued*.
  - A dot on a tab means the model has changed; closing it (×, Ctrl+W or a middle-click) then asks
    first. A spinner means it is busy, and a small arrow that it has been put away on disk to save
    memory. Hover a tab for its file, triangles, memory and a small picture.
  - Going back to a tab you looked at recently is instant, even for a model of over a million
    triangles: its model waits on the graphics card instead of being sent and rebuilt, which took
    about a second.
  - Drag tabs to reorder them; with many open the row scrolls, with arrows at its ends. There is no
    limit on how many models you open, and the Resources panel shows how much memory they take
    together.
  - New shortcuts: Ctrl+W close the tab, Ctrl+Tab and Ctrl+Shift+Tab next and previous tab,
    Ctrl+1 to Ctrl+8 that tab, Ctrl+9 the last one.
  - **Your tabs come back.** Close Meshwright with models open and the next start opens the same
    tabs, in the same order, with the one you were on shown. Each model is exactly as you left it,
    with its colours, paint, UVs, textures and whole undo history. The same happens after an update
    and after Meshwright stops unexpectedly, when a message says so; close any model you no longer
    need with the × on its tab. A tab whose saved copy is damaged is left out with a message naming
    the file, and the others still come back.
- An AI assistant can now work on several models at once through the MCP server: `open_model`,
  `list_models`, `use_model` and `close_model`, with every result saying which model it is about.

### Changed
- **New** (Ctrl+N) now opens a model in a new tab instead of closing the one you have. Close a
  model with the × on its tab, Ctrl+W, or Delete.
- **A large model takes a quarter of the memory it did.** Each step of undo history used to keep
  everything the 3D library had ever worked out about that version of the model, and a full copy
  of each of its pieces. Now old steps keep only the model itself, and steps that did not change
  the faces (turning, scaling, moving a piece) share them. A 1.3-million-triangle textured model
  after three edits and some painting now uses about 1 GB instead of 4.2 GB, and its peak while
  working drops from 6.9 GB to 4.1 GB. Undo, redo, Revert, colours, textures and pieces work
  exactly as before. This is the groundwork for opening several models in tabs.
- **Undo and redo are near-instant on large models.** Undoing a change of shape on a
  1.3-million-triangle model took 1–4 seconds, almost all of it redrawing the 3D view's copy;
  each step now keeps that copy, so undo and redo take about a tenth of a second. Older undo
  steps of a large model are kept on disk instead of in memory, beside the crash-recovery copy
  in `%LOCALAPPDATA%\Meshwright`, up to 4 GB per model (the oldest steps are dropped past that,
  and the log says so). Meshwright warns once when that drive has less than 10 GB free. All of
  it is deleted when the model is closed.
- **Older undo steps take about half the disk space.** When you leave a large model alone for a
  few seconds, Meshwright compresses the undo steps furthest from where you are, so more of them
  fit in the 4 GB. Undoing into one of those takes a few hundredths of a second longer.
- Closing a model now gives back all the memory it held; the copy drawn in the 3D view used to
  stay behind.
- **Saving the crash-recovery copy costs much less.** It used to compress the whole model again
  after every change; now only what changed is written, and a stroke of paint is saved once you
  stop painting for two seconds. The undo files on disk and the recovery copy are now the same
  files, so nothing is stored twice.
- **Models appear faster after opening, undo and switching tabs.** The 3D view now fetches a
  model's triangles straight from Meshwright over a private connection inside your own computer,
  instead of as a long block of text; on a 1.3-million-triangle model that part goes from about
  a third of a second to a few hundredths. If a firewall or antivirus blocks that connection,
  Meshwright quietly goes back to the old way and says so once in the log.

### Fixed
- Smart retopology, UV unwrapping and the self-test no longer leave a folder in `%TEMP%` after
  every run (a file was still open when Windows was asked to delete it). A recovered session's
  folder is now removed properly for the same reason.
- Two Meshwright windows open at once, for example two copies in different folders, no longer
  share one local address. The second window could show the first one's version of the page, so
  buttons from one version talked to the other. Each window now gets an address of its own, and
  a normal restart keeps the same one, so your panel choices stay.

## [2.2.0] - 2026-12-06

Meshwright keeps itself up to date, remembers what you worked on, and shows what it costs your computer.

### Added
- **Meshwright updates itself.** A few seconds after it starts, at most once a day, it asks GitHub
  whether a newer version is out. It sends nothing but its version number, and the check can be
  turned off in About. A small notice shows the new version, what's new, and **Update now** /
  **Not now** / **Skip this version**. Update now downloads the new installer (or, for a ZIP
  install, the new files), checks them against GitHub's SHA-256 fingerprint, closes, installs and
  starts again. A ZIP install puts every file back if any step fails. An open model is offered back
  after the restart, and a git checkout is only told to `git pull`. About → **Check for updates**
  does the same on demand. The first update it can do by itself is from 2.2.0 to the next version.
- **Open model starts with your history.** Once you have opened something, the Open dialog shows
  the models you worked on recently and the files you saved from Meshwright, each as a card with a
  picture taken from the 3D view, its folder, when you last opened or saved it, and its size. Saved
  files also say their format and which model they came from. One click opens a card; × forgets it
  without touching the file; **Clear history** empties the list. A file that has been moved or
  deleted is dimmed and marked *Moved or deleted* instead of causing an error. Batch-fix outputs
  and the copies inside a model pack are left out. Folders, drives and the Windows dialog are still
  one click away.
- **Resource monitor.** A thin *Resources* tab on the left edge, under the top bar, turns green,
  amber or red with how hard Meshwright is working your computer, and its tooltip says why and
  what helps. Click it to open a panel (the 3D view moves over; nothing is covered) showing
  Meshwright's processor, memory (RAM), graphics card (GPU) and graphics memory (VRAM) use with a
  one-minute graph, the same figures for the whole computer, and the open model's faces, vertices
  and estimated memory. Where Windows doesn't report graphics use, it says so instead of showing
  zero. Measuring costs a few milliseconds a second and stops when nothing is looking.
- **Fix scale.** A new card under *Fix & shape* for models made in other units: choose *It was
  made in centimetres (×10)*, *metres (×1000)*, *inches (×25.4)*, *It is 10 times too large (÷10)*
  and the rest, or another amount, and see the size it will become before applying it. Only the
  size changes (colours and textures stay), and Undo puts it back. When a model opens at a size
  that cannot be millimetres, the card opens by itself and suggests the likely unit — the same
  guess the wall check makes. *Or make the longest side* sets an exact size. AI assistants get
  `scale_info` and `fix_scale`.
- **Brush size from the keyboard and mouse.** While painting colour, <kbd>[</kbd> and <kbd>]</kbd>
  make the brush smaller and larger, and so does <kbd>Shift</kbd> + mouse wheel over the model; the
  ring shows the new size at once. The brush banner and the <kbd>?</kbd> shortcut list say so.
- **Design for model tabs.** [docs/design/MODEL_TABS.md](docs/design/MODEL_TABS.md) measures what
  one model costs in memory today and proposes how several could be open at once without holding
  them all in memory. Not built yet.

### Fixed
- **A 3MF opens in its colours.** Painting and filament colours from Bambu Studio, Orca Slicer,
  Creality Print and PrusaSlicer projects, and colours and materials from design programs, now
  show when the file is opened. A colour 3MF exported from Meshwright comes back in exactly the
  colours it was saved with (it now carries its palette in a small extra file that slicers ignore);
  one exported by an earlier version shows each filament in a distinct stand-in colour, and the log
  says so. A two-part object from a slicer project no longer comes in with both parts twice.
- **3MF files open several times faster**: a five-million-triangle file in about 25 seconds
  instead of 77.
- **Choosing objects from a 3MF project keeps their colours.** The "this file holds N objects"
  list now shows each object once, under the name it has in the slicer, with its real triangle
  count; the objects you tick open in their colours, and only those.

### Changed
- `psutil` is now listed in `requirements.txt` (it was already installed alongside other packages);
  the install check and the self-test look for it.

## [2.1.0] - 2026-12-06

Swap one colour for another by painting over it, without touching anything around it.

### Added
- **Replace colour brush.** The colour brush has a new mode beside *Brush* and *Fill patch*:
  choose a colour under **Replace** and another under **With**, and paint. Only faces in the
  *Replace* colour change. Grey patches on a yellow model turn yellow while the yellow around
  them, and any other colour the brush passes over, is left exactly as it was. A stroke that
  misses the colour says so instead of silently doing nothing.

## [2.0.0] - 2026-12-05

Meshwright now installs for anyone: no Python, no setup, no guesswork. With batch fixing, model packs and
an AI-assistant interface that can do everything the window can, it is the release to recommend.

### Added
- **An install anyone can do.** `install.bat` no longer needs Python on the computer: it downloads
  Meshwright's own copy of the official Python 3.12 (14 MB, checked against a pinned SHA-256) into
  a `.python` folder beside it — no installer, no administrator, no `PATH`, and any Python you
  already have is left alone. The Microsoft Store placeholder, a missing Python and a Python too new
  for the engines can no longer stop an install. `-SystemPython` keeps the old way.
- **The install checks the computer first.** 64-bit Windows 10 or 11, free disk space, a folder
  that will work (not still inside the ZIP, not a path too long for Windows, a warning for
  OneDrive), the internet connection, the Microsoft Visual C++ Runtime, Edge WebView2 and .NET.
  The Visual C++ Runtime — which `xatlas`, `rtree`, QuadriFlow, MeshLab and scikit-image need and
  which a fresh Windows often lacks — and WebView2 are installed when missing, running only
  installers that carry Microsoft's signature. Anything a person has to fix is explained, with the
  exact steps, before a single file changes.
- **The install proves it works.** It ends by running the same 21-step self-test the Windows
  installer is built with — open, repair, retopologise, unwrap, export, check against a printer — and
  says *INSTALLATION COMPLETE - Meshwright works on this computer* only when it passed.
- It puts a **Meshwright** icon on the desktop and in the Start menu, and offers to start it.
- **[docs/INSTALL.md](docs/INSTALL.md)**, a step-by-step guide for people who have never installed
  anything from GitHub: both ways to install, every screen, updating, uninstalling, what changes on
  the computer, and a section for every message the installer can show.
- **Batch fix a whole folder.** *Batch fix…* in the toolbar takes a folder (and, if you like, its
  subfolders) and fixes every model in it one after another: repair and small triangles, and only if
  you ask, fewer triangles or quads. Each is saved beside its original as
  `name-GS-date-time-fixed`, in the same format where Meshwright can write it (FBX, DAE and BLEND
  become GLB so their textures survive); originals are never changed, and earlier fixed files are
  skipped. A progress panel shows each file, the step it is on and the time left; **Pause** and
  **Stop** work at once, even in the middle of a long repair, and nothing half-saved is left behind.
  The 3D view rests while it runs, and the model you have open is not touched. A CSV report of every
  file goes into the folder at the end.
- **Model pack.** One button in the new Model pack card makes a folder with everything a website
  or shop page needs: the fixed model (GLB and OBJ with textures, 3MF, STL), 4K pictures from nine
  sides in landscape 16:9 and portrait 4:5 (transparent background if you like), a 360° turntable
  as MP4 in 16:9 and 9:16 plus animated GIF and WebP, a light 3D preview for web pages, and an
  overview page with the code to put each piece on a site. Optionally zipped. The pictures and the
  turntable are drawn by the 3D view, so they look the way the model looks on screen.
- **Pieces inside out are found and fixed.** One inside-out piece among several barely changes the
  total volume, so the model check did not see it and Repair did not turn it round. Both now work
  piece by piece; the inner wall of a deliberately hollow part is left alone.
- Faces turned the wrong way are counted and can be shown on the model, and Repair says how many it
  turned. An open model turned inside out is reported too.
- **AI assistants can do everything.** The MCP server grew from 14 tools to 46: open part of a scene
  file, set the size, thicken walls, check against a printer, keep, merge, move or simplify chosen
  pieces, paint for colour printing, make textures from a photo, correct a ring, save in every
  format, make a model pack, and fix a whole folder. A new `snapshot` tool hands the assistant a picture of the model
  from any side, in the colours it would print in, so it can see what it is fixing. Long steps
  report progress, so an assistant no longer gives up on a big repair after a minute. Two ready-made
  prompts walk through printing and making a pack.
- **Connect an AI assistant** in the About panel shows the exact setup for this PC, adds Meshwright to
  Claude Desktop with one click (keeping its other settings, with a backup), and gives the command for
  Claude Code and the lines for Cursor, VS Code and other MCP apps.

### Changed
- Moving or renaming the Meshwright folder after installing no longer breaks it for good: `start.bat`
  notices and offers to run `install.bat`, which points the environment at the new place in seconds.
- `start.bat` offers to run `install.bat` when Meshwright is not installed yet.
- The install asks about ComfyUI nodes only when ComfyUI is on the computer.
- **Thicken thin walls adds a little at a time, smoothly.** One press adds at most half the limit
  (0.4 mm for the usual 0.8 mm, one nozzle line) to any wall, the movement is evened out between
  neighbouring points and eased out at its edges, and no point moves more than 0.6 mm in one press.
  Spikes, claws and fins get sturdier without turning into blunt, lumpy stubs. Press *Thicken again*
  for more.

### Fixed
- **`install.bat` stopped at once with "Windows PowerShell was not found" on any computer without
  PowerShell 7.** It asked `where` about PowerShell's full path, which `where` rejects as an invalid
  pattern, and then looked only for PowerShell 7. It now checks the path itself.
- `install.bat` reached people as GitHub's ZIP with Unix line endings, which `cmd.exe` misreads in
  places; batch files now always ship with Windows line endings.
- The installer read a Python's answers in the computer's code page, so one installed in a folder
  with letters outside it (a Cyrillic user name on an English Windows) could be passed over.
- The installer's failure message printed a stray "The system cannot find the file specified".
- After a re-bake, or undoing one, the view showed the old texture scrambled over the new layout for
  a moment; it now shows the model plain until the new texture arrives.
- The view buttons for texture maps the model does not have (the normal map after a re-bake) are
  greyed out, and a view left on such a map returns to full PBR instead of a blank white model.
- The Simplify result line clears once the model is undone, redone or changed.
- A closed, textured model saved as GLB or OBJ was reported as "not a closed solid" with thousands of
  open edges. The file splits vertices along the texture seams, and the check counted each seam as a
  hole; it now measures the geometry a slicer sees.
- The MCP server left a crash-recovery snapshot of every model an assistant opened in Meshwright's
  sessions folder, hundreds of megabytes for a big model, never cleared. It keeps undo in memory now.
- The MCP server needs version 2 of the `mcp` package, but the requirements allowed version 1,
  with which it could not start.

## [1.12.0] - 2026-12-04

### Added
- **Quads.** A new export format, **OBJ — quads**, for taking a model into Blender, ZBrush or Maya.
  Triangles are joined back into four-sided faces wherever two of them make a flat, square-cornered
  one; after Smart retopo that is nearly the whole model. Texture coordinates and the colour map go
  with it. The log says how many quads and triangles were written.
- **Re-bake the texture** when simplifying. A heavily reduced model gets a fresh texture layout and
  a new texture painted for it from the detailed model, instead of old coordinates stretched over
  large faces. Undo restores the old texture with the old model.

### Fixed
- Repair no longer hands back more sliver triangles than it was given: the few left by closing a
  hole are merged away.
- The Simplify target keeps the number you chose. It was recomputed from the slider after every
  change, so 50,000 became 500 once the model had been reduced.
- The Print check's jump to Wall thickness measures against that printer: two lines of its nozzle.
- **Problems found in a model can no longer hide in a shut card.** Since the panel began
  remembering which cards are folded, a Diagnostics card shut once stayed shut for every later
  model, with only a small grey number to say anything was wrong. It now opens whenever a check
  finds something, and its count turns red or amber.
- **Thickening thin walls is offered where the answer is.** A wall check that finds thin walls now
  has the Thicken button in the result itself, the Wall thickness card starts open, and a Print
  check that finds thin detail has a button that takes you there.
- **Simplify no longer roughens models saved in metres.** A file a millimetre long in its own
  units came out of Simplify with several times the folded faces, slivers and loose shells of the
  same model at a normal size. The model is now simplified at a working size and put back.
- A model exactly one unit long is now flagged as an unusual scale when it opens, not only after
  an edit.
- The Print check answer is cleared when the printer or its settings change, instead of
  describing the previous machine.
- The Activity console no longer opens over the model on every load; it still opens on an error.
- Markers from a located problem are cleared when the model is analysed again, and the Separate
  pieces list is emptied when a model is in one piece.
- Sliver triangles can be fixed from their own row in Diagnostics.
- A dull brown filament is no longer named "grey" or "dark grey".

## [1.11.0] - 2026-12-04

### Fixed
- **FBX models no longer open lying on their back.** An FBX keeps where a mesh stands — turned,
  scaled, moved — on the node that places it, and many exporters put the quarter turn that stands
  a figure up there. Meshwright was reading the mesh alone. It now applies the placement, so the
  model opens the way the file says it stands. A file that is itself saved lying down still opens
  lying down; turn it with the Orientation card.
- **"The most different colours" now puts hue ahead of lightness.** A grey model with small brown
  and blue details came out as four greys; the muted details now get their own filaments.
- Long printer names no longer run under the dropdown arrow, and a machine's maker is no longer
  said twice ("AnyCubic Anycubic Photon P1").
- The viewport toolbar wraps instead of cutting buttons off, never sits under the compass, and
  the top bar stays on one line down to the smallest window.
- A model's own colours hidden by a shading mode come back with a visible switch in Colour
  printing, which also says when they are hidden.
- The right-click menu says **Simplify**, like the card that does the same job.


## [1.10.0] - 2026-12-04

### Added
- **An STL now remembers its colours.** STL has no colour in its specification, but it has two
  spare bytes after every triangle, and Meshwright now writes each triangle's colour there (the
  convention MeshLab and SolidView use), with the exact filament colours in the file's header.
  Open the STL in Meshwright again and the colours are back, exactly as saved; every other
  program sees an ordinary STL. Slicers do not read colour from an STL, so for a multi-colour
  print the file to send is still the 3MF.
- **A model with its own colours is shown in them as soon as it opens**, before any reduction.
  A coloured PLY, or a coloured STL saved here, used to appear plain grey until *Reduce colours*.

### Changed
- **The side panel is in the order you work, and much shorter.** The cards now run top to bottom
  under a heading for each step: *Inspect* (score, Diagnostics, Measurements, Separate pieces),
  *Fix & shape* (Repair, Orientation, Simplify), *Surface & colour* (Texture & PBR, Colour
  printing), *Before you print* (Print check, Wall thickness, Jewellery), *Export*, and *View*
  (Lighting, now last). Every card folds shut on its title; Diagnostics, Repair and Export start
  open, the rest start shut, and whatever you open stays open next time. A card opens by itself
  when a result arrives in it, so nothing lands out of sight. Nothing works differently.
- **Wall thickness has its own card.** *Check walls*, *Thicken thin walls* and *Set size* used to
  sit inside Colour printing, where someone printing in one colour would never look. They are
  now under *Before you print*, and work the same on a model with no colours at all.
- **Clearer names.** The polygon card is now **Simplify — fewer polygons**, so it cannot be
  mistaken for *Reduce colours*. *Geometry* is **Measurements** (its *Shells* row is **Pieces**,
  matching the Separate pieces card), *Light* is **Lighting**, *Export* is **Export file** with
  *Source units* now **Model made in**, and *Save JSON* is **Save report (JSON)**, moved under the
  list of issues. Texture buttons are in plain sentence case (*Load image and make PBR maps*,
  *Export maps*, *Save baked GLB*), and the normal-map box says *OpenGL normal map (untick for
  DirectX)*. Long card titles have a short name and a plain subtitle that fits the panel.
- **Colour printing reads as the steps you take**: how many filaments, how to group them, which to
  keep, your own spools, smallest detail, *Reduce colours*, the result, then **Change it by hand**
  (add a filament, model colours, colour range, brush, tidy, *Back to original colours*), and last
  *Export colour 3MF*.
- **No more squashed or spilling text.** The PBR slider names no longer crowd their sliders, the
  wall-limit box no longer cuts off its hint, two-button rows and the export unit menu fit at the
  narrowest panel width, and tick boxes stay beside the first line of a label that wraps.

### Fixed
- **Choices in the panels are remembered between sessions** — filament count, grouping, which
  colours to keep, the spools you own. They were being discarded every time the window closed.
- **Repair after turning the model no longer re-frames the view.**

## [1.9.0] - 2026-12-04

### Added
- **Choose what is kept when there are too many colours.** Colour printing now asks: *the biggest
  areas* (as before) or *the most different colours*. With the second, colours that look alike
  are combined first, so a model with two large shades of blue and a small red comes out blue and
  red, not two blues. Anything under a thousandth of the surface is still treated as noise.

### Fixed
- **The camera no longer jumps back to the home angle after every operation.** Repair, reduce
  colours, set size, thicken, simplify and the rest now leave the view where you put it; if the
  model changed size the camera only moves back far enough to see it, from the same direction.
  Only opening a file frames it afresh.
- **What you paint by hand is now the model's colour.** Reducing the colours again used to read
  the texture and forget the brush: a mouth painted red went back to black. Painted areas are now
  counted as the colour you gave them, are not tidied away as specks by the reduction, and the
  result says how many faces that was. *Back to original colours* still clears them.
- **A model in metres is no longer reported as "100% thin walls".** A file from an image-to-3D
  service is often written in metres and arrives 0.15 mm tall, so *Check walls* said the thinnest
  wall was 0.00 mm and offered to thicken it — which would have swollen it into a blob. The check
  now says what is actually wrong (the size, not the walls), suggests the size the model most
  likely is, and offers **Set size and check walls again**. Setting the size only scales the
  model: colours, texture and faces are untouched, and Undo puts it back. *Thicken thin walls*
  refuses on a model this small for the same reason.
- **Thicken thin walls no longer gives up on large sculpted models.** One spot that could not be
  moved safely used to cancel the whole pass, so a five-million-face figure was never thickened at
  all. Those spots are now held still and the rest of the pass is kept; the card says that some
  places (usually the tips of spikes, teeth and claws) were left as modelled.

## [1.8.0] - 2026-12-03

### Added
- **Colour printing: a coloured model reduced to the filaments your printer holds.** A model from
  an image-to-3D service arrives with a texture of thousands of shades, and a printer has four
  spools, or seven. The new **Colour printing** card turns one into the other: choose how many
  filaments (2 to 7), and every triangle is given to one of them.

  The grouping is the point. It works in a colour space where distance means what the eye sees
  (OKLab), and by default it **keeps shades together** — the light, dark and shadowed blues of a
  coat become one blue rather than three blues fighting over three spools, and a small red detail
  survives where a large near-duplicate grey does not. When there are spools to spare the colour
  with the most variety in it gets the second one. Two other ways are on offer: **closest match**,
  the nearest colours to the original with no opinion about hue, and **plain primary colours**,
  which snaps to standard red, blue, yellow, black and white. You can also list the filaments you
  actually own and have only those used. Asked for six on a model that has three colours, it uses
  three and says so; when there are too few, it says which colour was merged into which.

  Patches of colour smaller than the nozzle can lay — 0.8 mm by default — are repainted to match
  their surroundings, so the printer does not change filament every layer for a dot nobody can
  see. Each filament's colour can be changed afterwards to the spool you will load, two can be
  merged, and all of it is undoable. The colours come from the model's texture, from vertex
  colours (a painted scan, a coloured PLY) or from per-part material colours, and they follow the
  model through Repair, Reduce and rotation.
  Paint is one filament per triangle, so a model with few, large triangles and a detailed
  texture — a logo on the side of a box — would lose the picture's outline. When the texture
  holds more detail than the triangles can, they are split first (every triangle in four, until
  edges are about 1 mm or 600,000 faces are reached), which changes the shape by nothing and
  leaves the solid closed; the note under the palette says so. Single-triangle teeth along a
  colour's edge are taken off as well.
- **Colours chosen by hand, when the automatic pass is not what you wanted.** Once the colours
  are reduced, four tools sit under the filament list, and **Back to original colours** beside
  the Reduce button takes all of it off again — the model's own colours are never changed.
  - **Model colours → filaments.** The model's colours brought down to at most 32, each shown
    with the filament it currently goes to. Select some and send them to a filament: all the
    slate greys to black, yellow and orange to the same spool as red.
  - **Colour range.** Everything between two hues — with limits on how strong and how bright —
    goes to one filament, over the whole model. Presets for reds, yellows, greens, blues,
    purples, whites and darks.
  - **Paint on model.** A brush for the viewport: drag across the model and the area under it
    becomes the chosen filament. It can be limited to a colour range, to the selected colours, or
    to what is currently one filament, so a stroke across a mouth changes only the reds inside it.
    *Fill patch* claims a whole outlined area in one click, and *Put back* is the eraser: it
    returns an area to what Meshwright first chose. Each stroke is one undo step.
  - **Add filament.** A colour the model barely has — the red of a mouth, the white of teeth —
    can be added and painted on.

  *Tidy specks and edges* cleans up afterwards. A model that arrives in metres (0.15 "mm" tall)
  no longer has its colours swallowed by the speck filter: details are judged against the
  model's own size, and the note says so. Dark, barely-tinted colours — slate, charcoal — are now
  greys rather than "blue", and a grey is merged into black before it is merged into a colour, so
  a dark creature with a blue glow comes out black and blue.
- **3MF export that opens already painted in Bambu Studio and Orca Slicer.** With filament colours
  on the model, exporting 3MF writes the filament of every triangle the way those slicers' own
  colour painting does. The model arrives centred on whichever printer you have set up, painted
  with its filaments 1, 2, 3… in the order Meshwright lists them — checked by opening exported
  files with two to seven filaments in Bambu Studio on a P3C. The file deliberately carries no
  printer or spool settings: one that does makes Bambu Studio replace your printer with an unnamed
  "customised preset" and ask whether its G-code is safe. OBJ keeps the colours on its vertices
  for other programs; choosing STL says plainly that the colours will not be in it.
- **Walls too thin to print are measured, and thickened if you ask.** *Check walls* fires a ray
  inward from every face and reports the thinnest wall and how much of the surface is under the
  limit — two nozzle widths, 0.8 mm for a 0.4 mm nozzle, unless you set another. A hit only counts
  when it is the far side of the wall, facing back, so the curve of a sphere is not mistaken for
  one; where the far side is too oblique to trust, nothing is claimed. *Thicken thin walls* moves
  the surface outward only where it is thin, shares the growth between the two sides, never
  narrows a gap below the same limit, and refuses any pass that would turn a face over or make
  something else thin. No face is added or removed, so filament colours stay exactly where they
  were. It measures at face centres along the surface normal: the very edge of a knife-thin blade
  stays sharp, and it says so when something is still thin afterwards. A model with open edges is
  told to run Repair first.
- **Bambu Lab P3C** on the printer list: 256 × 256 × 260 mm, 0.4 mm nozzle, seven tool heads.

## [1.7.1] - 2026-11-27

### Fixed
- **Looking into a folder with certain FBX files in it closed Meshwright.** The file browser
  parses an FBX to draw its picture, and on two Tripo exports that took the whole window down
  with error code -1073741819 (an access violation) and no message — whatever was open went with
  it. The cause is in the FBX reader's Python binding (ufbx 0.0.5, the newest there is): it frees
  memory it still needs when a temporary object is dropped, and on a large scene freeing the scene
  itself faults a few times in ten whatever order things are released in.

  FBX files are now read in a helper process, the way QuadriFlow and xatlas already run. The
  helper keeps every object the reader touches alive until it has finished, then leaves without
  freeing anything, so neither fault gets the chance to happen. Both files now show their picture
  in the browser and open with their textures; ten runs each, no crash. If some other file does
  crash the reader, that is a message saying so and what to do, and Meshwright stays open. The
  self-test now reads an FBX through the helper, so every build proves the installed program can.

## [1.7.0] - 2026-11-27

### Added
- **Rings for wax casting.** An image-to-3D service will produce a ring in under a minute, and the
  result looks right in a render and is almost never right on a finger: the bore is an oval, its size
  is whatever the generator felt like, the inside edge is cut square, and the band is thin where
  metal will not fill. Generic repair — including the auto-repair those services now ship — closes
  holes and fixes normals, and will hand back a watertight, manifold, perfectly unwearable oval.

  Meshwright now measures a ring the way a jeweller would and corrects it. Load it, set the finger
  size and the minimum wall, press **Fix this ring**: the mesh is repaired, then handed to Blender
  for a true, correctly sized comfort-fit bore and edges taken off without losing the engraving, and
  comes back as an ordinary undoable state. On a test ring built oval on purpose — bore
  16.40–17.90 mm, ISO 51.5 — that is 2.4 s to a watertight ring at exactly the size asked for.

  **Measuring happens here, and never guesses.** The finger axis is the principal axis carrying the
  largest moment of inertia, which holds whatever angle the file was saved at. The bore is then read
  by firing rays outward from it — reading vertex positions instead aliases badly, and a bore drawn
  with 180 segments reports itself 4 mm out of round when it is nothing of the kind. A ring's size
  is taken at its **narrowest** point, because that is where the finger meets it; averaging an oval
  invents a size the ring does not have, and always a size too large.

  **Correcting happens in Blender**, because two of the operations have no good answer in a triangle
  mesh. Rounding a sharp edge by voxel filtering blurs away the 0.3 mm engraving that casting
  guidelines ask for, and going fine enough to avoid that would take 1.4 billion voxels for one ring.
  Blender's angle-limited bevel rounds the hard corners and leaves flat faces and shallow detail
  alone — measured on a ring with 0.3 mm grooves, every groove was still 0.300 mm deep afterwards.
  The ring is sent standing on +Z and centred, so the script works in known coordinates, and it comes
  back where it was: measured movement, 0.000 mm.

  What it will not do quietly: cutting a bore can only take metal away, so where the generator's bore
  was already wider than the size asked for it stays oval — and the panel says so, with the smallest
  size at which it does come out truly round. A model that is solid through the middle is refused
  rather than handed an invented finger size. And when shrinkage compensation is set, the panel
  reports the size as printed **and** the size once cast, separately, because the model on screen is
  the wax and not the ring.

  Every figure it judges against is published and sourced in `docs/PRD-RINGS.md`: 1.0 mm for a ring
  band, 0.35 mm as the lost-wax floor, ISO 8653 for sizes.

  The card is **collapsed by default** and remembers being opened. This is a small audience, and
  nobody printing miniatures should have ring sizes in their way.

- **Blender's location is now a setting.** A status line and **Find Blender…** in the jewellery
  panel; the path is checked before it is stored, and a configured path beats `MESHWRIGHT_BLENDER`,
  which beats searching. Without Blender the fix is disabled with a reason that says what to do, and
  measuring still works.

- `docs/PRD-RINGS.md` — the research behind all of this: what a wearable ring needs, what the
  casting houses publish, what already exists, and what was measured rather than assumed.

### Changed
- **The viewport runs on Three.js r187** (was r128, from 2021). Three.js no longer ships the
  plain-script build the app loaded, so `npm install` now bundles it with its orbit and gizmo
  controls into one file, `ui/vendor/three.bundle.min.js`, and the window loads it the same way as
  before. Nothing new is needed to run Meshwright; the bundle ships in the ZIP.
  r187 reads colours and light strengths differently from r128, so the viewport sets both so the
  model, grid, edges and piece colours look as they did. The About box now reads the version from
  the bundle itself.
- **Clicking a piece and Alt+drag box-select no longer slow down with model size.** Both used to
  look at every triangle; they now use a search tree over the mesh
  ([three-mesh-bvh](https://github.com/gkjohnson/three-mesh-bvh), MIT, bundled with Three.js).
  Measured on an 8.2-million-face model: a click went from 3 s to under a millisecond, and a drag
  that catches nothing from 0.8 s to under a millisecond. The tree is built the first time you
  click or drag on a model (about 3.6 s at that size, a fraction of a second on ordinary ones) and
  rebuilt after a piece is moved or the model is turned. The pieces picked are the same as before.
- r187 needs **WebGL 2**. On a computer whose graphics driver lacks it, the viewport now says so
  and suggests updating the driver, instead of staying an empty dark box.
- All Python and npm dependencies updated to their latest releases within the existing version
  ranges (NumPy 2.5, trimesh 5.2, Pillow 13, OpenCV 5.1, mcp 2.3, eslint 10.15).


## [1.6.0] - 2026-09-22

### Added
- **Right-click a piece and work on that piece.** A model made of separate pieces usually needs
  different things done to different parts of it — the figure kept and the base thinned, two halves
  fused into one solid, an arm moved clear of the body before it is printed — and every one of those
  used to go through the panel on the right, which meant finding the piece in a list instead of
  pointing at it.

  Right-clicking now opens a menu built around what is under the cursor: **Move**, **Reduce detail**
  (keep 50%, 25% or 10%), **Merge into one solid**, **Keep only these**, **Remove**, and the
  selection and view commands. The menu names the pieces it will act on at the top, so the scope of
  every entry is stated rather than assumed, and right-clicking a piece that is not selected selects
  it first — acting on something other than the thing you just pointed at is what nobody expects.
  Shift-right-click adds to the selection, the way shift-click already does.

- **Alt+drag rubber-bands a box over the viewport** and selects every piece inside it; holding Shift
  as well adds them to what is already chosen rather than replacing it. Picking pieces one at a time
  is fine for three and hopeless for the three hundred a scan or a generated model routinely splits
  into.

  A piece counts as caught the moment any one of its points lands in the box — the "touch" rule a
  modelling program uses — because a band that demanded a whole piece be enclosed would refuse
  everything on a zoomed-in model, which is when one is most wanted. The search stops at the first
  point found inside each piece, so the usual case costs almost nothing.

  Alt is what keeps the gesture out of the way: a plain drag still orbits and a plain click still
  picks, both of which are used far more often. Releasing over nothing says so rather than silently
  clearing the selection, a band only a few pixels across is treated as a slipped click, and Escape
  abandons one mid-drag.

- **A drag handle for moving pieces.** **Move** puts a translate gizmo on the selection; dragging
  shifts those pieces in the viewport and releasing commits the move. The viewport holds one mesh
  rather than one object per piece, so this shifts the vertices that piece's faces use — safe
  precisely because a piece is a connected component and shares no vertex with any other. The
  vertex list is worked out once when the drag begins rather than per frame, which on a
  half-million-face model is the difference between dragging and watching a slideshow. Escape
  cancels and puts the model back as it was.

- **Merging is a boolean union, not a concatenation.** Two halves that overlap come out as a single
  watertight body a slicer can fill. Pieces that do not touch cannot be fused by any amount of
  arithmetic, and the result says how many separate bodies are left rather than implying a join that
  is not there.

- **Reducing one piece leaves the others at full detail**, which is what makes it useful for a base
  or a support block under a figure that must keep every triangle it has.

  A translation changes no topology, so a moved piece keeps the texture coordinates it had instead
  of having them re-projected onto geometry that has just been dragged somewhere else.


### Added
- **A file with more than one object in it now asks which ones you want.** Meshwright has always
  opened a model by welding every object in the file into one mesh — right for a figure saved on its
  own, wrong for anything that was set up for rendering. A Blender project arrives with its studio
  floor and its reflection cards fused to the model, and no amount of work afterwards can separate
  them again.

  Opening such a file now lists what is in it first — name, triangle count and size, grouped by the
  collections the author made — and only what you keep is welded. In one real project that is 108
  objects in six groups, and the studio goes away in a single click.

  Listing is deliberately cheap, which is what makes asking practical: a Blender project is read in
  under two seconds where exporting it takes minutes, and a glTF is read from its own header, so a
  426 MB file is listed without touching the 426 MB.

  **Nothing is guessed at.** Objects the file itself marks as not-for-render start unticked — a rig's
  controller widgets say so in the file — and everything else starts ticked. That restraint is the
  point: the project that prompted this names its 200 x 200 ground plane "Studio ground - excluded
  from model validation" and carries no flag at all to say so, while a genuine floor tile in a
  printed diorama would look identical to any rule that tried to be clever. The grouping does the
  work instead.

  A file that holds one object is opened as before, with no question asked. A choice that cannot be
  honoured now fails and says so, rather than falling through to a loader that cannot filter and
  quietly handing back the whole scene — which would have been the one failure nobody would notice.

### Changed
- **Blender projects no longer import what Blender itself would not render.** The export now passes
  `use_visible` and `use_renderable`, so a rig's controller widgets and anything switched off in the
  outliner stay behind. This is the half of the problem the file answers on its own; the other half
  is the picker above.


## [1.5.0] - 2026-09-21

### Added
- Import Blender `.blend` projects through an installed Blender, detected automatically or configured with `MESHWRIGHT_BLENDER`. Imports the active scene through a temporary GLB with modifiers, transforms, UVs, and compatible materials; leaves the source project unchanged.
- Select disconnected pieces directly in the viewport. Click selects one piece, Shift-click adds or removes it, and clicking empty space clears the selection. Red highlights and the Separate pieces list stay synchronized with the existing removal controls.
- Tests covering Blender round-trip import, import failures, viewport ray picking, selection toggling, and gesture handling.

### Fixed
- Preserve piece highlights when changing viewport detail.
- Synchronize application and npm package versions.

## [1.4.0] - 2026-09-21

### Added
- **Meshwright checks a model against the printer it is going to.** Pick your machine from the
  panel — 216 of them, resin and filament, from Elegoo, Anycubic, Phrozen, Creality, Bambu Lab,
  Prusa and two dozen other makers — and Meshwright measures whether the detail in the model is
  something that machine can physically make. What is too fine is listed, counted, and can be
  clicked to light up on the model. Nozzle, pixel pitch and layer height can all be overridden,
  because a nozzle is a consumable and the owner knows what is fitted.

  It **reports and points; it never changes the model.** What to do about a detail that is too fine
  has more than one right answer — print it bigger, print it on the other machine, thicken it, or
  accept the loss — and that is the owner's call. Where detail would be lost, it works out the size
  at which nothing would be, and says so in millimetres as well as in multiples ("at 8× this size,
  about 7.9 mm tall, every detail would survive"), which matters because most generated models
  arrive saved at about a millimetre tall.

  The two numbers that decide are not the same on the two kinds of machine. A resin printer is
  limited by its screen — an Elegoo Mars 4 Ultra is 153.4 mm across 8520 pixels, so one pixel is
  18 µm and about two of them is the finest thing it can cure. A filament printer is limited by its
  nozzle, which cannot lay a line narrower than itself. The same model can therefore be perfect on
  one and hopeless on the other, and now says which.

  **Nothing is asserted unless two independent measurements agree.** Each layer is sliced and drawn
  at the printer's own resolution, and morphological opening removes exactly what the machine cannot
  lay down — that measurement needs no surface normals and no watertight mesh, so it decides.
  Separately, a ray is fired into the surface at every face to measure the wall there; with Intel
  Embree behind it that is 336,780 exact measurements in 0.4 s, and on a sphere of known thickness
  10.000 mm it returns 10.000. But it is only correct while the surface faces the right way, and on
  one real 694,000-face model with inconsistent winding it read a uniform 0.24 mm wall through a
  solid figure. So it is never allowed to decide anything alone: on a mesh whose winding or
  watertightness is in doubt its findings are withheld and the panel says why, and where the two
  measurements disagree that disagreement is itself reported. A check that quietly guesses is worse
  than none — it sends someone to a six-hour print.

  The table is embedded, so it works on a PC with no slicer installed; where one *is* installed its
  machines are offered too, read from its own configuration, because those are the printers that
  person actually owns. Every figure in the table is a published specification, and any of them can
  be typed over for a machine that is not listed.

- **Meshwright browses for its own models, and shows you what they are.** **Open model** no longer
  hands you the Windows dialog, where every 3D file is the same blank icon and the only clue is the
  filename. It opens Meshwright's own browser: highlight a file and it draws the model, and reports
  the format, size, triangle count, dimensions, whether it carries textures, and roughly how long it
  will take to open. Pictures also fill in beside the rows, so a folder can be read at a glance, and
  the files you opened before are one click away under **Recent**.

  Windows cannot do this itself. It draws 3D thumbnails through Microsoft's 3D Viewer, which is not
  part of Windows 11 any more; on a normal machine nothing is registered to preview STL, GLB, glTF,
  PLY, 3MF or OFF, which is why the standard Open box shows a row of identical icons.

  Nothing is loaded to make a picture. Each file is sampled — at most a few hundred thousand
  triangles read straight out of it — and the sample is splatted into a small depth-and-normal image
  and lit, so the cost follows the sample rather than the model: a 249 MB, five-million-face STL is
  drawn in about 0.7 s and a 67 MB GLB in about 0.2 s, against the 7.7 s that actually opening that
  GLB takes. Pictures are kept in `%LOCALAPPDATA%\Meshwright\previews`, so a folder is instant the
  second time, and the file's own thumbnail is used when it has one, as slicer-written 3MFs do.

  Numbers are the file's own, or they are marked: an STL's dimensions come from every triangle in
  it, a glTF's from what it declares, and where a file is too large to measure exactly the size is
  shown with a `≈`. Formats that cannot be sampled cheaply — FBX above 64 MB, COLLADA, 3DS, a very
  large 3MF — report their facts and say the picture comes once the model is open.

  It is meant to survive what a real disk holds. A damaged file is explained rather than drawn, and
  a file that claims more data than it contains is refused instead of read: nothing is
  memory-mapped, because walking off the end of a mapped file ends the process rather than raising.
  A folder Windows will not open says so, and is not reported as deleted; a file kept in the cloud
  by OneDrive is left alone rather than quietly downloaded; drives are read from the list Windows
  already holds, so a disconnected network drive cannot stall the dialog. Drawing pictures in the
  background always gives way to whatever you are waiting for, so navigation stays immediate.

  The Windows dialog is still one click away, drag-and-drop is unchanged, and
  <kbd>Ctrl</kbd>+<kbd>O</kbd> opens the new browser.
- **A real Windows program and installer.** `packaging\build.ps1` freezes Meshwright into
  `Meshwright.exe` (PyInstaller) and wraps it in `Meshwright-Setup-<version>.exe` (Inno Setup), so a
  PC needs no Python, no `install.bat` and no terminal. It installs per user with no administrator
  prompt, adds Start-menu and desktop shortcuts and a proper uninstaller, and installs Microsoft's
  WebView2 runtime only if it is missing. See `packaging/README.md`.

  The build proves the result before it ships one. The frozen program carries a `--selftest` that
  runs 20 checks — the window stack, both helper processes, every mesh engine, texture processing,
  the file browser's previews, the printer check, three export formats and the MCP server — and `build.ps1` runs it
  with nothing but Windows on `PATH`, failing the build if anything is wrong. Each step asserts *which* engine did the work,
  because a packaging failure is quiet: a helper that cannot start does not raise, retopology just
  uses another engine and returns a perfectly good-looking mesh.

  Two editions: **full**, and **lite**, which leaves out PyMeshLab and pymeshfix (both GPL-3) for
  anyone who would rather not distribute those. A `THIRD_PARTY_NOTICES.txt` is generated from what
  was actually bundled, with each licence's text, because MIT and BSD licences require it to travel
  with a binary.
- `Meshwright.exe --mcp` runs the MCP server from the installed program, and `--version` and
  `--selftest` are available from the command line.
- **A missing WebView2 runtime is now explained.** pywebview does not fail when the runtime is
  absent: it silently falls back to Internet Explorer's engine, which cannot run the interface, and
  the person gets a broken blank window and no message. The program now asks pywebview which
  renderer it chose before opening anything and, if it is the fallback, says what is missing and
  offers to open the download page. A failed start-up is likewise written to
  `%LOCALAPPDATA%\Meshwright\startup-error.txt` and shown in a dialog rather than vanishing, since
  a windowed program has no console to print to.
- **Reliable model loading progress and global visual feedback.** Selecting or dropping a file now
  immediately activates loading feedback on the client side, rather than waiting for an engine roundtrip.
  A glowing amber-to-cyan progress bar pinned to the top of the 3D viewport animates in synchronization
  with background jobs, accompanied by an animated loading spinner and active status prompt in the
  empty workspace. The Python-to-WebView bridge dispatches UI events through a dedicated non-blocking
  background queue, eliminating WebView2 semaphore deadlocks and dropped events.
- **Continuous 2D UV island boundary contours.** The 2D UV Island Unfold viewer now extracts true
  closed 2D boundary loops directly in UV space, rendering crisp continuous outlines against active
  PBR texture channels rather than disjoint floating specks.
- **A cup who waits with you.** Opening a model or writing one out sends a hand-drawn cup strolling
  along the bottom of the window; he leaves when the work is done. Repairs, reductions, unwraps and
  previews keep their progress toast and nothing more — he is on screen for the waits that are about
  the file itself, because a character who turns out for everything is scenery rather than a signal.
  Click him and he stops, under a speech balloon, to ask whether you would like to buy Vlad a coffee.

  He is animated from an eight-frame walk sheet cut by `scripts/build_walk_frames.py`, which lifts
  the background without hollowing out a character drawn in white, checks the cycle order against
  the drawing, and lines every pose up on the ground so he walks rather than skates. The order is
  read from how the body rises and falls — a walk bounces once per step, twice over eight drawings —
  because foot positions do not survive measurement: the lifted foot is clear of the ground, so a
  band across the bottom of a pose finds one foot rather than two.

  He is drawn in colour on a transparent sheet, walks at twelve frames a second, and is timed by
  his stride rather than by the clock — `PX_PER_CYCLE` sets how much ground two steps cover and
  every journey's duration is derived from the distance, so he does not skate on a wide window. He
  keeps walking for as long as the work takes rather than stopping off-screen after one crossing,
  and a job that starts while he is walking out turns him round from where he stands instead of
  snapping him back to the far edge. The speech balloon closes on a click elsewhere, on `Esc`, or
  by itself after seven seconds, and he carries on walking when it does.

  The hop on each step is in the drawings, not the stylesheet: the cutter aligns every pose on the
  feet, which keeps the 35px of rise and fall the artist drew while planting him on one ground
  line. A CSS bob on top runs at its own phase, and two bounces that disagree read as a judder — so
  the layer that used to bob now only leans.

### Changed
- The version number now lives in one file, `engine/version.py`. The About panel, the MCP server
  (which had been reporting `1.0.0`) and the installer all read it.

### Fixed
- **Models from glTF, GLB and FBX arrived lying on their back.** Meshwright works in Z-up, as every
  slicer and build plate does, but glTF and GLB *mandate* Y-up in their specification and FBX writes
  its own answer into the file — and nothing was reading either. A figure generated in ComfyUI or
  Meshy therefore came in a quarter turn onto its back and stayed that way: its height was reported
  as its depth, "Unusual scale" measured the wrong side, and "Rest on build plate" stood it on its
  shoulder. It is now turned upright on the way in, and turned back on the way out, so a GLB written
  by Meshwright is Y-up as the format requires and opening it again returns the same model rather
  than one rotated a further quarter turn.

  Only files that *say* which way is up are touched: glTF and GLB always, FBX according to its own
  header, as read by ufbx. OBJ, PLY, OFF and 3DS record nothing about orientation, and guessing from
  the shape of a model would stand some up and lay others down with no way to tell those cases
  apart, so they are left exactly as they are — as are STL and 3MF, which are printing formats and
  Z-up already. The file browser's previews follow the same rule from the same place
  (`engine/axes.py`), so a picture is a promise about how the model will actually open.
- **Decimate and Uniform failed with "Retopology made no change" when MeshLab was missing.** PyMeshLab
  is optional — the installer carries on without it if it will not install, and the lite edition leaves
  it out — but nothing told the interface, so choosing either method produced a message that named
  nothing and suggested nothing. They now say that MeshLab is needed, which copy of Meshwright lacks
  it, and to use Smart retopology instead. The README had claimed absent engines are "simply not
  offered"; that was not true and now reads as it is.
- **The last-resort repair moved and rescaled the model.** When every other engine has failed, repair
  rebuilds the surface from a solid voxel grid ("Force watertight", on by default). trimesh returns
  that surface in *voxel index space*, and the result was used as it stood: a 40 mm sphere came back
  151 units across and centred on (75, 75, 75). It went unnoticed because the only check was that the
  result was watertight, tried on a one-unit mesh at the origin where the two spaces almost coincide,
  and because MeshFix nearly always got there first. The result is now mapped back through the grid's
  own transform, and one that still does not line up with the model is refused, so a repair keeps the
  mesh it had rather than return one in the wrong place. Found while measuring what the edition
  without MeshFix costs, where this stage is the main path.
- **Textures scrambled across half the model, and a load that could run out of memory.**
  Both showed up on the same AI-generated GLB — 694,078 faces in 366 loose shells, with a UV atlas
  made of 13,314 islands — and they were unrelated.

  Separating a model into shells renumbers its faces, and the UV channel is meant to be permuted to
  match. It never was: the check for "the faces did not move" was tested first, and it only compares
  *how many* faces there are, which separation does not change. So the permutation branch below it
  was unreachable and every shell was painted with some other shell's artwork. 50.8% of faces on the
  reported model, which is why half of it looked shattered. Single-shell models were unaffected,
  which is why it went unnoticed.

  The viewport's simplified copy had its own version of the same fault. Texture coordinates rode
  through the decimation as one UV per welded vertex, chosen arbitrarily from the corners meeting
  there — but a vertex on a UV seam has several, and on an island-heavy atlas that is 45% of them.
  The display copy now carries UVs per face corner, transferred after decimation and split at seams
  exactly as the full-detail path already did. Wrong faces went from 90.8% to 1.8%, and it costs
  about half a second: the transfer picks each face's island by true surface distance over a short
  candidate list, rather than by nearest triangle centroid.

  Separately, the loader parks the model's images on `mesh.metadata` for the texture engine to pick
  up, and left them there. `mesh.copy()` and `mesh.submesh()` deep-copy that dictionary, so a model
  with 4096px maps cloned them once per shell and died with a `MemoryError` before drawing anything.
  Ownership now transfers properly and the images are dropped from the metadata once bound.

- **Loading progress bar disappeared before the 3D model was visible on screen.** Python previously
  emitted `state: 'done'` before returning the model data across the desktop IPC bridge. The frontend
  dismissed the toast and progress bar immediately, leaving several seconds of heavy base64 decoding
  and WebGL geometry buffer upload with zero visual indication that work was continuing. The progress bar
  is now held through the Three.js rendering stage and dismisses only when the model is rendered.
- **Unwrapping UVs removed loaded textures from the 3D model.** Generating or adjusting a UV unwrap
  previously cleared all active materials (`self.materials.clear()`), wiping out albedo, normal and
  roughness maps and resetting the viewport to plain plastic. Textures are now preserved across unwraps
  and remain mapped onto the surface and displayed in the 2D unfold view.
- **An FBX with its texture baked inside loaded as a grey model, or crashed the program.** Three
  faults in a row on the same file, a 228 MB Hi3D export carrying an 8192×8192 JPEG:

  The FBX parser only ever read geometry and UVs, so the material — and the artwork inside it — was
  never looked at. Nothing downstream could recover it either: trimesh cannot open FBX at all, and
  the companion-file scan looks for images *beside* the model, which a file that embeds its own has
  none of. Textures are now read from the material, through the normalised view that covers Phong,
  Lambert, Arnold, Maya and Blender-style materials alike, embedded or referenced by name.

  Decoding them then took the whole program down without a message. Allocating a large image while
  the FBX scene is still open corrupts its teardown, and the process dies the moment it is released.
  The bytes are now copied out and the scene closed before anything is decoded — which also cut peak
  memory on that model from 2.4 GB to 0.95 GB.

  Finally, a model in more than one piece never showed its texture. The piece-colour overlay paints
  straight onto the mesh, and the viewport will not fight it — so with 49 pieces the map was loaded,
  the UVs were there, the button said PBR, and the model still drew flat grey. A textured model now
  opens showing its texture, and choosing any shading mode takes the overlay down instead of lighting
  the button up and changing nothing. **Highlight** puts the piece colours back.

- **A reduced model showed a wrong colour on a handful of triangles near its seams.** Carrying UVs
  through an edit rebuilds some corners from a neighbouring triangle, which extends that triangle's
  plane and can land a hair past the edge of the texture sheet — measured 0.0077 outside on 108 of
  119,994 corners taking a 2.96M-face model down to 40,000. The viewer samples with repeat wrapping,
  so a hair past the edge fetches a colour from the opposite side of the atlas, on about a hundred
  faces. The transfer now holds its answer inside the range the source itself used, which leaves a
  deliberately tiled layout untouched.

- **Loading a model could fail outright with `IndexError: boolean index did not match indexed
  array`.** The two passes that drop degenerate and duplicate faces built both of their masks up
  front. The first pass shortens the face array, so the second mask was then too long by exactly
  the number of faces the first had removed, and any model with both kinds of bad face refused to
  open. Each mask is now measured against the faces that are actually there when it is applied.

## [1.3.0] — 2026-09-04

### Fixed
- **Textured models were diagnosed as broken, and repair then destroyed them.** UV coordinates were
  stored per vertex, which forces a vertex to be duplicated at every texture seam. That duplication
  breaks the edge joining two triangles, so the analyser read a clean watertight model as a pile of
  disconnected shells with hundreds of open holes — and repair closed holes that were never there.
  A clean textured sphere GLB loaded as *Repair required, score 59, 9 shells*; decimating it to 25%
  produced 201 shells; repair then turned 1,279 faces into 168,811. Meshwright now keeps texture
  coordinates in a per-face-corner array beside the mesh, so the geometry stays welded and analysis,
  repair and reduction all see the real topology. The same model now loads and survives the whole
  pipeline as *Print ready, score 100, watertight, 0 shells*.
- **Reducing or repairing a textured model slid the texture across the surface.** UVs were carried
  over by matching each new triangle to the source triangle with the nearest *centroid*, then
  projecting all three of its corners onto that one triangle and clamping anything that fell
  outside — which snapped those corners onto the triangle's edge. Every corner is now projected to
  its true closest point on the source surface, and corners that land across a UV seam are
  re-evaluated inside the chart their own face belongs to. Measured against a known-exact UV map,
  worst-case drift after decimating to 2% of the original face count fell from 394 texels to 0.46
  on a 2048 px map; after repair, from 775 to 24.
- **Decimation left the mesh as an unwelded triangle soup.** The old UV transfer computed every face
  corner independently and could weld almost none of them back together, so a 1,280-face result came
  back with 3,785 vertices instead of 642 — losing smooth shading, inflating exports and breaking
  watertightness. Decimation now returns a properly welded mesh.
- **Unwrapping a print-ready model reported it as broken.** Unwrap split vertices at every seam, so a
  model scoring 100 dropped to 59 with "7 open holes" without a single triangle changing. Unwrapping
  no longer touches the geometry.
- **Unwrapping crashed the whole application on ordinary watertight models.** xatlas has a bug on
  closed surfaces — where every edge has an opposite, which is exactly what a print-ready model is —
  that leaves its boundary data unset and its convex-hull pass reading uninitialised memory
  ([jpcy/xatlas#146](https://github.com/jpcy/xatlas/issues/146)). An 81,920-face sphere took the
  window down with an access violation and no message. Meshwright now splits every model into open
  patches before unwrapping, so xatlas is never given the input that breaks it, and the patches are
  packed into one atlas so the result is still a single texture layout. The same sphere now unwraps
  in about a second.
- **Unwrapping large models silently produced overlapping UVs.** Above roughly 40,000 faces xatlas
  stops segmenting and returns one chart covering the whole surface, with no error — measured UV
  coverage of 1.02 to 1.57 in a unit square, where anything above 1.0 means charts sitting on top of
  each other and a texture that smears. Every layout is now measured before it is accepted, and the
  patches are halved and retried if it overlaps or if the texture density came out uneven.
- **Unwrapping was extremely slow on dense models.** A 159,048-face surface took 121 seconds; it now
  takes 3.9, with *lower* distortion. A 327,680-face model went from crashing to 2.4 seconds.
- **Re-unwrapping a textured model silently scrambled it.** A new UV layout invalidates any texture
  painted for the old one. Unwrap now asks first, and clears maps that no longer apply.
- **A stray image file beat the texture the model actually declared.** Companion-file scanning ran
  before the model's own material, so a leftover `*_diffuse.png` in the folder overrode the embedded
  base colour. The material a file declares is now the authority; the folder scan fills the gaps.
- **`metallicRoughness` texture files were ignored.** The standard glTF export name — what Sketchfab,
  Blender and most exporters write — matched no pattern, so metallic and roughness were silently
  lost, and with no separate base-colour file the packed map could be loaded as albedo. It is now
  recognised and unpacked, alongside `metalRough`, `RMA` and `occlusionRoughnessMetallic`.
- **`dilation_pixels=` was ignored by the seam dilator.** Every caller silently got the 16 px default,
  including the ComfyUI node and the project's own test.
- **Every successful UV unwrap reported an error.** A button reference was scoped to the wrong
  function, so the handler threw before its success message.
- **The UV island count was the mesh body count.** A sphere unwrapped into 7 charts reported "1
  island". The real chart count now comes from xatlas, along with the atlas size.
- **A recovered crash session inherited the previous model's textures.** `recover()` did not clear the
  material set the way `load()` does.
- **Texture failures were swallowed silently** by a bare `except: pass` around the texture state.
- Exporting a texture pack wrote the same UV guide image twice, under two names.

- **Every mesh operation re-sent the whole texture set.** A repair, a reduce, an undo or even a
  rotate re-encoded all six maps to base64 and shipped them to the interface: 375 ms and 12.8 MB
  each time, for data that had not changed. Results now carry a version number and a list of
  channels; the maps are fetched only when that version moves. Ten operations in a row went from
  about 3.7 seconds of encoding to 12 milliseconds.
- **The MCP server returned megabytes of texture data to assistants.** `_strip()` dropped the binary
  mesh preview but not the textures, so a single `repair` on a textured model returned 9.27 MB —
  enough to swamp a context window. Tool results are now under a kilobyte.
- **Texture seams could show dark fringes.** The gutters between UV islands were left empty, so GPU
  filtering and mipmapping blended that emptiness into the edge of every island. Exported texture
  packs, baked GLBs and textured OBJ/glTF exports now have their gutters padded. The maps held in
  memory are untouched — padding is applied to copies on the way out.
- **Generated normal maps had a false ridge along all four borders.** The gradient pass assumed the
  source image tiled, so it read the opposite edge as if it were adjacent. It no longer does unless
  you say the image tiles.

- **Loading a dense FBX took minutes.** A 225 MB, 5-million-triangle model effectively hung: it
  loaded in about 27 seconds, of which ten minutes and counting were spent re-projecting texture
  coordinates that were already correct. Separating a multi-body model renumbers its faces, and the
  commit step responded by projecting twenty million points onto a five-million-face surface to
  recover a mapping it could have simply permuted. It now carries the permutation through and
  reindexes, which is exact and instant.
- **Row-wise de-duplication was the next bottleneck.** Deciding which edges are open, which faces
  are duplicates and which corners can be welded all reduce to "which rows of this array are equal",
  and `numpy.unique(axis=0)` answers that by sorting each row as a block of bytes. Packing each row
  into a single 64-bit key instead is exact and several times quicker: building the viewport vertex
  buffer went from 5.6 s to 1.8 s, and the diagnostics pass from 10.1 s to 7 s on the same model.
  Where the values will not fit in a key, the original path still runs.
- **The loader paid for a summary the application discards.** `load_model()` measured
  watertightness, volume and area on every load — three seconds on a dense model — and the desktop
  app threw the result away before running the full diagnostics. It is now optional.
- The FBX index buffers are read with `np.fromiter`, and duplicate faces found with packed keys
  rather than trimesh's row hash, together about a second and a half on a five-million-face model.
- Hole counting no longer re-derives the open edges the diagnostics pass had already found.
- **A failed file dialog was reported as if a file had been chosen.** The dialog methods return a
  path, and the interface treats the return value as one. Wrapping them in the error decorator made
  them answer with `{success: false, ...}` on failure — a truthy object that was then handed to the
  loader as a path, so a dialog that could not open surfaced as *"path.split is not a function"*.
  They now return an empty string in every failure case and log the real reason.
- **Several viewport controls stopped repainting.** Moving to on-demand rendering saved the CPU an
  idle 60 fps, but six methods that change the scene never asked for a frame: the light sliders, the
  diagnostic locator, the piece highlighting, the displacement slider, the environment and the
  preset views all appeared dead until the camera happened to move. Every scene-mutating method now
  invalidates, and a test enumerates them so the next one cannot be forgotten.
- **FBX polygons are triangulated with array arithmetic** rather than a Python loop over every
  corner, and are covered by tests against a reference implementation for triangles, quads, n-gons
  and meshes that mix them.
- The UV worker no longer asks xatlas to pack an empty set, which wrote a complaint to a native
  stderr the parent could not catch.

- **Textures from Meshy and Hi3D models loaded flat.** Those generators embed a 2x2 placeholder in
  the FBX material and ship the real 2048px maps as files beside it. Treating the material as
  authoritative — correct in general — meant the placeholder won, so a fully textured model appeared
  untextured. Placeholders are now ignored in favour of the real artwork. On a Meshy export that is
  the difference between one 2x2 image and four 2048px maps.
- **Smart retopology could take ten minutes and then close the application.** QuadriFlow can abort
  inside Eigen on a mesh it dislikes, which in-process ends Meshwright mid-operation. It now runs in
  a child process with a two-minute budget per piece; a crash or a stall falls through to uniform
  remeshing, and the log says which engine did the work.
- **Preparing a dense piece for smart retopology took 73 seconds.** Decimating five million faces to
  two hundred thousand went straight to MeshLab's topology-preserving collapse. Doing it in two
  steps — fast-simplification for the bulk, MeshFix to sew the surface closed — takes 27 seconds end
  to end instead of 82, and the finished retopology deviated 4.95% from the original rather than
  9.68%. MeshLab still runs when that chain cannot produce a manifold.
- **The 2D UV view was unreadable on a dense model.** It drew one triangle in every few hundred,
  which is a field of specks rather than a wireframe. It now draws the island outlines — the seams
  and open edges that define the layout — and says that is what it is doing.
- **The diagnostics crashed on a model with duplicate faces.** A refactor kept the totals and dropped
  the masks the issue locations are built from, so clicking "Duplicate faces" raised a NameError.

### Added
- **Viewport detail.** A model too dense to draw quickly is shown simplified, with a slider in the
  viewport toolbar to raise it to the full mesh and a message saying what is on screen. It is the
  picture only: diagnostics, repair, reduce, retopology and export always use every triangle. A
  five-million-triangle model's viewport payload drops from 148 MB to 27 MB.
- **Image tiles seamlessly** option for PBR generation: blends the source edges and wraps the
  surface gradients, for repeating materials.
- **Displace** slider and a **Height** viewport channel, so the generated height map can be seen and
  used instead of only exported.
- Unwrapping now reports what it actually produced — islands, seam edges, atlas size and whether the
  texture density came out even — instead of a chart count that was really the mesh's body count.
- **New** button in the top bar (<kbd>Ctrl</kbd>+<kbd>N</kbd>) and <kbd>Delete</kbd> both close the
  model and empty the workspace — mesh, undo history, autosave snapshot and textures — after a
  confirmation. <kbd>Delete</kbd> still removes ticked pieces when the Separate pieces panel has a
  selection.
- OBJ, GLB and glTF exports now carry the model's UV coordinates and PBR maps. STL, PLY, OFF and 3MF
  cannot store them and are unchanged.
- `rtree` is now a required package. It bundles libspatialindex, installs as a pure wheel on every
  supported Python, and provides the AABB queries behind the exact UV transfer. Without it the
  transfer falls back to a slower KD-tree candidate search rather than failing.

## [1.2.0] — 2026-08-26

### Fixed
- **The installer said Python was missing when it was not — and stopped when it really was.**
  Windows ships a placeholder `python.exe` (App Execution Alias) that prints *"Python was not
  found; run without arguments to install from the Microsoft Store"* and exits with an error.
  `install.ps1` ran `python --version` inside a `try/catch`, which never sees a native exit code,
  so it printed `[OK] Detected`, kept going, and failed one step later with
  `[ERROR] Could not create the virtual environment.` The installer now *probes* candidates by
  running them — the py launcher, every `python`/`python3` on `PATH`, the registry entries written
  by the python.org installer, and the usual install folders including conda and uv — keeps only
  real 64-bit interpreters that have `venv` and `ensurepip`, prefers the tested 3.10–3.13 series,
  and when nothing is usable explains how to install Python and how to switch the placeholder off.
- **One missing wheel aborted the whole installation.** `pip install -r requirements.txt` is
  all-or-nothing, and several dependencies are compiled extensions with no build for the newest
  Python for months after its release (`ufbx` has none for 3.13/3.14 and falls back to a source
  build that needs Visual C++). Required packages now live in `requirements.txt` — all of them
  pure-wheel installs — and the mesh engines moved to `requirements-optional.txt`, which the
  installer installs **one at a time**, keeping going and reporting what it skipped.
- **Exported models could slice as a thin, hollow shell.** An open surface has no inside, so a
  slicer prints it as a single-wall shell with no infill. Export now measures the result and warns
  on screen when the file is not a closed solid, when it encloses no volume, or when its walls
  average under 1.2 mm; inside-out meshes are turned the right way out on the way to the file.

### Added
- **Load demo model.** Meshwright ships no 3D models and several people expected one to come with
  it. The empty viewport now says so and offers a built-in test object, built in memory: a sphere
  with a hole, a patch of flipped faces and a loose second piece — Repair takes it to watertight.
- `install.bat -Check` reports every Python on the machine and every engine in the environment
  without changing anything, and every run writes `install-log.txt` for support.
- `install.bat -Recreate`, `-NoOptional` and `-Python <path>`, plus `scripts/check_install.py`,
  which prints exactly which engines a copy has.
- The installer refuses to run from inside a downloaded ZIP or a folder it cannot write to, and
  explains what to do instead; `start.bat` says to run `install.bat` first instead of falling back
  to a system Python that may not exist.

### Changed
- Export offers STL, OBJ, PLY, OFF, GLB, glTF and 3MF, and names files
  `<original>-GS-<timestamp>-fixed.<ext>`.
- `numpy` upper bound raised to `<2.6`.

## [1.1.2] — 2026-08-21

### Fixed
- **The installer could break other Python projects.** `requirements.txt` used unbounded version
  ranges, so `pip install -r requirements.txt` on a shared interpreter upgraded numpy to the latest
  release and broke unrelated packages that pin it (numba, pyarrow and friends). Every dependency
  now has an upper bound (`numpy>=1.26,<2.4`), and the installer creates an isolated `.venv` inside
  the project folder by default. `start.bat`, `start.ps1` and the new `run-mcp.bat` use it
  automatically; `install.ps1 -Global` opts back into a system-wide install.

### Added
- `requirements-dev.txt` for the test and lint tooling.
- `run-mcp.bat` to start the MCP server from the project environment.

## [1.1.1] — 2026-08-21

### Fixed
- **Sliver repair tore the mesh.** Edge collapses and flips were applied without checking whether
  they were topologically valid, so fixing slivers on a closed model could open holes and create
  non-manifold edges — which the safety guard then (correctly) rejected, making the button look
  broken. Collapses now require the **link condition** and flips require that the replacement edge
  does not already exist; a pass that would still worsen the topology is discarded. On a
  1,994,490-face miniature: 186 slivers → 3, mesh stays watertight, and the 3 it refuses to touch
  are reported instead of silently forced.
- Shell colours were washed out by the key light on large models; the palette is now deeper and the
  material less reflective.

### Added
- **Progress notifications.** Long operations report the face count and an estimated duration before
  starting, show a live elapsed timer and progress bar in the bottom-right of the workspace, and
  report the real elapsed time when they finish. Toasts can be dismissed or left to fade.
- Result toasts for repair, sliver fixing and reduction, including surface deviation, and a toast
  when a change is rejected by the safety guard.

## [1.1.0] — 2026-08-21

### Added
- **Smart retopology** — QuadriFlow (BSD-3) rebuilds a model as clean, curvature-aligned quads;
  three reduction engines (smart retopo / decimate / uniform) with an absolute face target,
  low-poly presets and measured surface deviation in millimetres.
- **MCP server** (`mcp_server.py`) exposing 15 tools over stdio, plus a `meshwright://report` resource.
- **Service layer** (`engine.service.MeshService`) shared by the desktop app, MCP and Python callers.
- **Undo / redo** with numbered states, plus a full keyboard shortcut set and an in-app help dialog.
- **Crash recovery** — every accepted state is snapshotted in a background thread and offered for
  recovery if the app does not exit cleanly.
- **Safety guard** — a change that would add critical problems or discard most of the geometry is
  rejected, keeping the previous state, with an explicit "apply anyway".
- **Issue locations** — click any diagnostic to fly to it; exact spots plus a general-area marker.
- **About panel** listing every engine with its installed version.
- **Sliver repair** — needle triangles collapsed, cap triangles flipped into larger neighbours.
- **JSON report** export of diagnostics and the full operation history.
- MeshFix added to the repair pipeline; scikit-image enables the voxel remesh fallback.
- Input validation layer (`engine.validation`) applied to every public call.

### Fixed
- Retopology could return a mesh with new holes and split shells on topologically complex models;
  every piece is now verified and repaired with MeshFix, or falls back to another engine.
- Simplify was silently rejected by the safety guard on already-imperfect meshes and appeared to do nothing.
- Issue highlights were offset from the model, and did not follow the model after rotation.
- Rotation re-uploaded the whole mesh on every step; it is now instant with a background sync.
- Drag-and-drop reported "full path unavailable"; paths now come from the Python-side drop handler.
- The Open dialog crashed on an invalid file-type filter label.
- A Unicode console write could abort an operation on Windows.
- A failing logger could abort a mesh operation.
- Voxel remesh silently did nothing when scikit-image was missing.

### Changed
- Rebuilt UI: minimal dark theme, resizable panel, activity console, XYZ compass, preset views,
  rotation gizmo, shell colour-coding that no longer clashes with selection or highlight colours.
- trimesh upgraded to 5.0; Three.js vendored locally so the app works offline.
- Renamed to **Meshwright** with a new application icon and Geekatplay Studio branding.

## [1.0.0]
- Initial release: load, analyse, repair, decimate and export STL.
