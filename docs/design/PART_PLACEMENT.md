# Placing parts in 3D

**Status: proposal for a separate project, not built.** December 2026, against version 2.17.0.

Meshwright's own code and this design are open source under the [MIT licence](../../LICENSE). Anyone may use, change
and share them. The libraries Meshwright uses keep their own licences, listed in [LICENSES.md](../LICENSES.md).

Cutting a model into parts is described in [PART_CUTTING.md](PART_CUTTING.md). This project works on any parts, however
they were made. It only moves and turns them, and never decides where a cut goes.

## 1. The idea

Today, **Lay out** places parts side by side on the plate. This project also uses the **height** of the printer, so more
parts fit in one job.

| Printer | Offer | Default |
|---|---|---|
| **Filament** | Flat on the plate, packed by real outline | Flat |
| **Resin** | Flat; **Raised**, where a part tucks under another's overhang; **Stacked** by choice | Flat |
| **Powder** (SLS, MJF) | **Full 3D** | Full 3D |

Meshwright knows only filament and resin printers today, so powder needs a new printer type.

## 2. What the test showed

A simple figure, 188 mm tall, was split into six parts. We counted complete figures in one job.

| Printer space | Today | Raised, supports reach the plate | Stacked, supports on other parts | Full 3D, no supports |
|---|---|---|---|---|
| Filament, 256 × 256 × 256 mm | 13 | 13 | 47 | not possible |
| Resin, 218 × 123 × 220 mm | 5 | 5 | **15** | not possible |
| Powder, 165 × 165 × 300 mm | 5 | not needed | not needed | **22** |

| | Height of the job | Height per figure | Support space per figure |
|---|---|---|---|
| Filament, raised → stacked | 78 → 256 mm | | 0.8 → **9.1 cm³** |
| Resin, raised → stacked | 78 → 216 mm | 15.6 → 14.4 mm | 0.8 → **7.4 cm³** |
| Powder, today → full 3D | 78 → 298 mm | 15.6 → 13.5 mm | none |

- **Powder** is the clear winner, because the powder holds the parts up.
- **Resin** print time depends mostly on height, so each figure takes about as long. The gain is one long unattended job
  instead of three. Supports leave marks on the parts below.
- **Filament** needs far more support, and one failure ruins everything above it. **We will not offer stacking for it.**
- **Raised** showed no gain over today. The test's simple method did worse than today's layout at plain side-by-side
  placing, so a better one may gain something.

This was one simple figure on a 2 mm grid, with a basic method. Nothing was printed. Support is the space under
overhangs, not the material a slicer would use.

## 3. How it would work

1. Turn each part to one of its best ways up, from the existing check.
2. Fill each part with small cubes, adding the gap wanted between parts.
3. Place the largest part first. For each next part, find every free position and take the lowest.
4. Check supports: where they stand, and that they pass through nothing.
5. Check the real surfaces for touching, not only the cubes.
6. Check that parts can be **taken out**, not locked round each other like chain links.

One job took 1 to 54 seconds in the test: fine with a progress bar, too slow for a live preview.

```
 Lay out parts
   ( ) Flat       5 figures    78 mm tall
   (•) Stacked   15 figures   216 mm tall    supports leave marks on 41 cm² of other parts
   One long job. If it fails, the parts above the failure are lost too.
                                                        [ Lay out ]
```

| File | Change |
|---|---|
| `engine/place3d.py`, new | Placing and checking, with no link to the window |
| `engine/fit_plate.py` | Keeps today's flat layout, which stays the default |
| `engine/service.py`, `lay_out` | New `mode`: `flat`, `raised`, `stacked`, `full`. One Undo |
| `engine/my_printers.py` | Powder printer type, with the gap it needs |
| `mcp_server.py` | The same choices for automation |

## 4. Stages

| Stage | What people get | Finished when |
|---|---|---|
| **A. Tighter flat layout** | Packing by real outline | Never fits fewer parts than today, and more on most test models |
| **B. Full 3D for powder** | Powder printers and 3D layout | No parts touch or lock together; a print service accepts the file |
| **C. Raised and stacked resin** | Two more layouts, with warnings | Three stacked test jobs print without failure |

**Tests for every stage:** no two parts closer than the gap; nothing outside the printer's space; parts unchanged apart
from being moved and turned; heights survive opening in each supported slicer; Undo restores the model exactly.

## 5. Open questions

- Some slicers move separate objects down to the plate. Check each one we support before building.
- Do resin users want stacked jobs, given the marks and the risk? Ask before stage C.
- Can thin removable shelves between levels avoid the marks?
- How much space do powder services want between parts? Each sets its own.

## Background reading

- [Layout in Rapid Prototyping](https://koreascience.kr/article/JAKO199711920641376.pdf), Hur and others
- [Packing parts for rapid prototyping](https://www.begellhouse.com/de/ebook_platform/edited-volume/chapter/2bd72b7f69c8d9dd,6a24dd8b5a004093,1309ea680789b0b3.html), 1999
- [Resin stacking](https://hackaday.com/tag/resin-stacking), Hackaday
