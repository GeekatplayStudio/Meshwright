# Cutting a model into parts

**Status: partly built.** December 2026, in 2.22.0. Built: straight and curved drawn cuts, the locking tab, the full-motion
ball, the savings line, the fit test strip, cut recipes and suggested cuts, flat and curved (2.23.0). Planned: Follow the
crease. Where this page and the app differ, the app and the [guide](../USER_GUIDE.md) are right.

Meshwright's own code and this design are open source under the [MIT licence](../../LICENSE). Anyone may use, change
and share them. The libraries Meshwright uses keep their own licences, listed in [LICENSES.md](../LICENSES.md).

What exists today is described in [SPLIT.md](SPLIT.md). Arranging parts on the printer is a separate project:
[PART_PLACEMENT.md](PART_PLACEMENT.md).

## 1. What we are building

Draw a line or a loop on the model, see the cut and its joints, adjust them, then make all the cuts at once. The parts
should **print well, fit first time and go back together**.

| Feature | What it does |
|---|---|
| **Drawn cuts** | Straight or curved, through one limb or the whole model |
| **Locking tab** | A rectangular joint that clicks in and cannot turn |
| **Full-motion ball** | A joint for posable figures, with its real tilt shown |
| **Suggested cuts** | Finds natural parts. The person changes or accepts them |
| **Savings line** | Shows the support material and height the cuts save |
| **Fit test strip** | One small print that teaches the app your printer |
| **Cut recipes** | Save cuts and joints as a small open file, without the model |

### Design rules

1. **The person decides, the app measures.** Nothing is cut before the person accepts it.
2. **Cutting is only about the model.** It does not ask for a printer or its size. Suggested cuts come from the
   model's shape, in one pass, and how the parts are then placed and printed is up to the person.
3. **Numbers inform the person.** They are not used to pick a cut.
4. **Every problem shows before cutting**, with the reason and what to do.
5. **Texture, colour and filament stay** on every part.
6. **Everything runs on the person's own computer.**
7. **Our own code.** Anything taken from another open-source project keeps its notice and is recorded in
   `docs/LICENSES.md`.

## 2. How it works for the person

A new **Draw cuts** section in the Cut card.

1. **Choose Line, Loop or Suggest.**
   - **Line:** click two points across a limb for a flat cut.
   - **Loop:** click points round the limb, turning the model as you go, for a curved cut.
   - **Suggest:** the app proposes cuts to change or accept.
2. **See the result:** the outline, the cut face and the joints. Nothing has changed yet.
3. **Adjust the cut.** Drag a point, or turn a flat cut. **Follow the crease** is a tick box, off to start with.
4. **Adjust the joints.** They start on **Auto**. Drag, size, add, remove, or swap which part has the pin.
5. **Repeat.** Each cut is a row in the list.
6. **Make the cuts.** All are made together, and one Undo takes everything back.

```
 Draw cuts
 [ Line ] [ Loop ] [ Suggest ]        [ ] Follow the crease
 ----------------------------------------------------------
 [x] Cut 1   Left shoulder   Ball, tilts 45°        Remove
 [x] Cut 2   Neck            Locking tab            Remove
 [ ] Cut 3   Waist           No join                Remove
 ----------------------------------------------------------
 These 2 cuts:  supports -40%   tallest part 110 mm (was 188)
 [ Make 2 cuts ]
```

The numbers above are only an example.

### Messages

| Situation | Message |
|---|---|
| Pin too near the edge | "This pin is too close to the edge. Move it in, or make it narrower." |
| Pin too deep | "There is not enough material behind this pin. Make it shorter." |
| No room for a locking tab | "This cut is too narrow for a locking tab. Use a pin, or move the cut to a thicker place." |
| Ball will not turn far | "This joint will tilt about 20 degrees before the parts touch. Move the cut, or choose a smaller ball." |
| Loop doubles back | "This loop folds back on itself, so the parts could not be pulled apart. Try two cuts." |
| Part still attached | "This part is still joined somewhere else. Add another cut there." |
| Model open at the cut | "The model is open where the cut goes. Run Repair first, then cut again." |

## 3. The cut

`engine/cut.py` gives each corner of the model a distance above or below a plane, and cuts the triangles that cross
zero. For a curved cut, only that distance changes.

1. **Settle the loop.** The window shows large models in reduced detail, so clicked points are moved onto the full model.
2. **Find the pull direction** from the area the loop encloses. The parts separate this way.
3. **Fit a smooth height surface** through the loop (SciPy, thin-plate spline).
4. **Measure each corner** against that surface, then split as now.
5. **Close both faces** with the same triangles, using a grid of corners inside the face.
6. **Flatten a small pad** under each joint, so it stands square.

The face is a height above a flat base, so it cannot fold over itself and lock the parts together. The shape of the
model round it still could, so a **slide test** moves each part along its joint and reports anything in the way.

Cuts are planned on the original model and applied together. A hand moves out with its arm, whichever was cut first.

### Trial results

Measured with throwaway scripts on an Apple M5, using the simple figure from Meshwright's tests.

| Question | Result |
|---|---|
| Does a curved cut through a loop work? | Yes: both parts closed on 5 model sizes, up to 829,116 triangles in 0.43 s |
| How close is the edge to the drawn loop? | Within 0.03 mm on detailed models, 0.13 mm on the coarsest |
| Is the inner grid needed? | Yes: up to 7.6 mm of error without it, 0.05 mm with a 1 mm grid |
| Does Follow the crease work? | Within 0.1 mm on sharp and noisy seams. **Unreliable on soft, blended seams**, so it is off by default |

The loop was gentle, with 1.6 mm of rise and fall. Deeper curves still need testing.

## 4. The joints

![Sections through a locking tab, today's ball joint at its limit, and the full-motion ball straight and tilted](../images/joint_types.svg)

| | **Locking tab** | **Full-motion ball** |
|---|---|---|
| For | Statues and fixed poses | Posable heads, arms and legs |
| Turns | No | All the way round |
| Tilts | No | 41 to 51 degrees each way in the trial |
| Comes apart | Pull past the click, or glue it | Pull the ball out of the socket |

Today's pins, dowels, snap pins and ball joint stay, and can also be placed by hand.

In **Split a figure**, one choice sets every joint: **Fixed pose** or **Posable**. Each can still be changed. Where a limb
is too thin for either, the app offers a plain pin.

### Locking tab

| Feature | Why |
|---|---|
| **Rectangular** | Cannot turn, so one joint is enough |
| **One corner cut off** | Goes in one way only |
| **Click ridge on both wide sides** | Holds without glue. Can be switched off |
| **Slight taper** | Starts easily and tightens as it goes home |
| **Rounded base** | Less likely to snap |

In the trial, a 10 × 6 × 9 mm tab twisted 2.4° at 0.2 mm clearance and 1.2° at 0.1 mm, and would not go in the wrong way
round. The taper was not part of the trial.

A tab printed standing up can snap along its layers, so it can also be a **separate piece printed lying flat**, with a slot
in both parts.

### Full-motion ball

With today's joint, the flat cut faces meet before the ball has turned far. Three changes fix that:

1. **Shaped faces:** a rounded hollow in the body, and the limb's end opened out round the neck.
2. **A thinner neck:** 40% of the ball's width instead of 55%.
3. **Poseable or Free**, which sets the clearance.

| Limb width | Ball | Today | Shaped faces and thinner neck |
|---|---|---|---|
| 10 mm | 5 mm | 19° | **41°** |
| 16 mm | 8 mm | 16° | **45°** |
| 24 mm | 12 mm | 17° | **49°** |
| 32 mm | 16 mm | 18° | **51°** |

- Sleeves, armour or an armpit can stop a limb earlier. The app measures the real tilt on the model and shows it.
- A gap shows at the joint's edge: 0.4 to 1.4 mm on round limbs as built. On an oval limb it is much wider, 9 mm at
  24 × 12 mm, and the app says so before the cut is made.

### Clearance and the fit test strip

| Joint | Filament, each side | Resin, each side |
|---|---|---|
| Locking tab | 0.2 mm | 0.1 mm |
| Ball, Poseable | 0.15 to 0.20 mm | 0 to 0.2 mm |
| Ball, Free | 0.30 to 0.40 mm | Above 0.3 mm |

These are starting points. The strip carries the same joint at several clearances. The person says which one fits, and
Meshwright uses that for that printer from then on.

## 5. Suggested cuts

| Step | What happens | Today |
|---|---|---|
| **1. Find parts** | A base, head, arms, legs, and other places where the shape narrows or creases | Yes, where it narrows |
| **2. Suggest one cut at each** | A curved face along the crease, or a flat cut where there is no crease | Yes, curved where that is much smaller, or where no flat cut works |
| **3. Suggest joints** | Fixed or posable, with the room checked | Yes |
| **4. Show everything** | Cuts, joints and savings. **The person changes or accepts** | Yes |
| **5. Cut once** | All together, one Undo | Yes |

**How places are found** (`engine/cut_places.py`). The model is filled in on a grid of small cubes.

1. **A base** is wide slices low down and much less within three slices above. One level cut goes just over its top, through
   everything that stands on it. The rest of the search is on the model without it, so legs are free at the foot.
2. **Narrow places.** The grid is sliced from 21 directions. Each slice's separate pieces are linked to those they touch in the
   next slice. A link whose removal parts the model is a place one flat cut can go. One walk over that graph finds them all.
3. **Worth.** The cut's area is compared with the size of the part it takes off: a head on a neck scores 0.3, a ball cut in half
   1.9, and 0.5 is the limit. A part comes off a body (15% of the model or more), or off another part where both are 5% or more.
   So a leg comes off at the hip and is not cut again at the ankle.
4. **Together.** Cuts are chosen best first, leaving out any that would cross one chosen already. Then the model is looked at
   again with those cuts made, up to three times, because an arm held by a bag is free once the bag is off.

**How they are settled** (`engine/suggested.py`). The grid only proposes. All the cuts are worked out together by the code that
previews and makes drawn cuts. Where one does not work, up to five other planes at the same place are tried, then a little further
out and in, then through everything the plane crosses (a lock of hair beside the neck). That last is wider than the grid saw,
as it has to be; where the part comes off the top (a head with its hair, a hat's brim) it may be up to 12 times wider, and
elsewhere only twice, as lower down a cut that wide slices through a coat or a bag. On the 63 models of December 2026 this
gave three more heads and took nothing away. What still fails is left out. Where cuts
cross each other, that is put right first: the one that crosses most moves or goes. Then each gets the first joint that fits:
posable if asked for, tab, pin, none; where a part would be held fast between two joints, one of them goes.

**Curved cuts** (`engine/cut_curved.py`). Round each flat place, in a slab as thick as the limb is wide, the grid's cubes may
go to either part; everywhere else they stay where the flat cut put them. The smallest surface between the two parts is then
found as a minimum cut of the cubes, each pair of 26 neighbours weighted so a surface costs its area whichever way it faces
(within 8%), with a little more the further it strays from the flat cut, so that of two as small the nearer wins. Where that
surface has one edge on the outside of the model, the edge is a loop of 12 to 40 points, the same as one clicked by hand,
and the curved face goes through it. Two edges (a neck and a lock of hair beside it) are two cuts, and are left to the flat
ones. A curved cut is tried first where it is under 0.7 of the flat one there, and otherwise only after the flat ones fail.
One that comes first but leaves no room for a joint gives way to the flat cut, if that works: a joint is worth more than a
seam hidden better. A posable ball needs a flat face, so where one is asked for the flat cut comes first. On 63 real models
(December 2026) this changed one suggestion: a head freed by a curved cut under the chin, where no flat cut worked. Elsewhere
the flat cut was as good, or the curve met loose or overlapping surfaces. A head held by hair that hangs to the shoulders is
mostly not found as a place at all, the neck not being the only way through: a level cut through the neck and the hair
together would find it on one of those 63 (looked at in December 2026, not built).

**Small bits stay on** (`engine/cut_main.py`). A level cut just over a real base also crosses every brick and stone that stands a
little higher: on the models tried it made up to 90 crumbs. So the base cut goes through the whole model except where what it
would take off is under 2% of the model's volume. A base that only comes off in such bits is not suggested. A hand-drawn cut can
do the same.

The result is a set of parts. Meshwright does not check them against a printer or cut them again. The person decides what
to do next: change a cut, add one, or place the parts their own way.

### What splitting saves

The test figure, whole and then split into six parts, each laid its best way up:

| Figure | Printer | Support space | Saved | Tallest piece |
|---|---|---|---|---|
| Arms out | Filament | 39.8 → 6.7 cm³ | **83%** | 169 → 76 mm |
| Arms out | Resin | 4.8 → 3.3 cm³ | **33%** | 170 → 76 mm |
| Arms down | Filament | 7.7 → 2.8 cm³ | **64%** | 188 → 77 mm |
| Arms down | Resin | 2.9 → 0.9 cm³ | **69%** | 188 → 77 mm |

This is the space under overhangs, not the material a slicer would use. It is one simple figure, without joints.

## 6. What changes in the code

This was the plan. The modules as built are listed in [ARCHITECTURE.md](../ARCHITECTURE.md).

| File | Change |
|---|---|
| `engine/cut.py` | Accept a curved surface as well as a plane; inner grid in the cut face |
| `engine/drawn_cut.py`, new | Settle the loop, follow the crease, fit the surface, refuse bad loops |
| `engine/connectors.py` | Given positions and sizes; locking tab; full-motion ball; flat-sided pin; slide test |
| `engine/split_auto.py` | More kinds of part; creases for curved cuts |
| `engine/cut_savings.py`, new | Supports and height, from the existing checks |
| `engine/cut_recipe.py`, new | Save and load cuts and joints |
| `engine/my_printers.py` | Remember the clearance from the test strip |
| `engine/service.py` | Preview without changing the model; several cuts as one Undo step |
| `mcp_server.py` | The same choices for assistants |
| `ui/js/draw_cuts.js`, new, `viewer.js`, `index.html` | Drawing, handles, joints, list |
| `docs/USER_GUIDE.md`, `docs/MCP.md` | How to use it |

The engine can already cut at any angle and through one limb only. No new dependency is needed: the work uses SciPy,
Manifold, Shapely and three-mesh-bvh, which Meshwright already has.

Keep the cutting modules free of any link to the window, so they can later be published as an open-source library of
their own.

## 7. Stages

Stages 1 and 2 are built, the loop tool and the cut recipes of stage 3, and flat suggested cuts of stage 4, with no print
tests yet. One thing in them differs: Split a figure has no single
**Fixed pose** or **Posable** choice; each limb's joint is chosen on its own.

| Stage | What people get | Finished when |
|---|---|---|
| **1. Straight cuts** | Line tool, locking tab, joints by hand, list, preview, savings line, fit test strip | Wrist, neck and waist cut in one go; a printed tab goes in one way only and clicks |
| **2. Posable figures** | Full-motion ball, real tilt shown, slide test | Arms and head tilt at least 40° where the shape allows; a printed joint holds a pose |
| **3. Curved cuts** | Loop tool, Follow the crease, cut recipes | A shoulder and a collar cut on real sculpts |
| **4. Suggested cuts** | Natural parts with curved cuts, to change or accept | Works on 63 real models; nothing is cut before the person accepts |
| **5. Finishing touches** | Flat-sided pin, tab as a separate piece, picture guide for assembly | A hand with one pin fits only one way |
| **Later** | Hinge, other joint shapes, cutting out a region | People ask for it |

**Tests for every stage**

- All parts are closed, and their volumes add up to the original, less the gaps made for joints.
- Joints clear their holes by the clearance asked for, and a ball reaches the tilt shown.
- Colour, texture and filament are unchanged away from the cut.
- Undo restores the model exactly.
- The real window is checked, not only the engine.

We will publish the test models and results, so anyone can check them.

## 8. Still to prove

| Question | How |
|---|---|
| Do the new joints work in plastic and resin? **Nothing has been printed yet** | Print test pieces before fixing default sizes |
| Do deep or uneven curves cut cleanly? | Real sculpts at the start of stage 3 |
| Does texture stay right on a curved cut? | Its own tests |
| Is the preview quick enough on large models? | Aim for one second at 1 million triangles. Measured at 1.27 million, five cuts, one a posable ball: 0.8 s after moving another cut, 1.2 to 1.6 s after moving the ball's own, longer where the surface folds over itself |
| How thin can a ball's neck be? | Test prints |

## Background reading

- [Intelligent Mesh Scissoring Using 3D Snakes](https://pure.mpg.de/pubman/item/item_1329718_4/component/file_3583446/Intelligent-Mesh-Scissoring-Using-3D-Snakes.pdf), Lee and others, 2004: cutting a model along a drawn line
- [Automatic Decomposition and Refinement of Oversized Components for Rapid Prototyping](https://doi.org/10.1115/detc2005-84457), 2005: matching joints between parts
- [Printable posable joints](https://reality.cs.ucl.ac.uk/projects/jointfit/jointfit-lowres.pdf), University College London
- [Snap-fit joints](https://hubs.com/knowledge-base/how-design-snap-fit-joints-3d-printing), Hubs
- [Clearances for moving parts](https://www.sovol3d.com/blogs/news/print-in-place-3d-printing-how-to-design-hinges-joints-and-moving-parts-that-actually-work), Sovol
- [Fit for printed assemblies](https://www.manufacturing.net/home/whitepaper/13117620/formlabs-engineering-fit-optimizing-design-for-functional-3d-printed-assemblies), Formlabs
