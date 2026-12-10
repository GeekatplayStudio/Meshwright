# Hollow for resin: design

**Status:** spike measured 2026-12-09 (step 0 of the 2.7 plan). The method and the voxel rule are chosen (§4). Nothing is built yet.

**The request:** hollow a model for a resin printer to a set wall thickness, with drain holes and optional plugs, and say how much resin that saves before anything changes. Acceptance, from the PRD:
- the thinnest measured wall is at least the set value − 5%;
- no closed cavity is left without a drain;
- the outer vertices are unchanged byte for byte;
- the saving is shown before the user commits.

The budget is under 60 s on the 1.3 M-face reference.

The measurement scripts lived in a scratch folder and are not part of the repo. Every number below was measured, not estimated.

---

## 0. Summary

1. **Distance field on a voxel grid, then marching cubes.** It takes 8 s at 1.3 M faces with a 0.5 mm voxel and a 2 mm wall, and the thinnest wall comes out 0.8% thin. It uses only libraries the installer already ships: scipy, scikit-image's `measure` and manifold3d.
2. **The outer surface is not touched.** The inner shell is a separate closed surface, added facing into the cavity. The model's own faces, uv, colours and filaments stay as they are. The volume of the joined model equals solid − cavity to 0.01 cm³.
3. **Voxel = wall / 4, capped at about 40 M cells.** When the cap makes the voxel coarser, the shell is moved inwards by the measured shortfall, so the wall still meets its minimum (§3.3).
4. **Drain holes by a manifold3d boolean on a float64 mesh** take 0.86 s, build and cut together. Only vertices at the hole change, plus 12 sliver corners manifold3d tidies up. The faces are mapped back through manifold3d's face ids, so texture and colours survive.
5. **manifold3d's own `level_set` is rejected** for the shell. It would call Python once per grid point to read our field, about 40–100 s at this size, while marching cubes takes 0.35 s.

---

## 1. Method

For a wall `w` and voxel `h`:

1. **Surface points.** Points on every triangle, no further apart than `h/4` (a barycentric grid per triangle, so no triangle is skipped). They go into a `cKDTree`.
2. **Inside mask.**
   - The voxels holding a surface point form a shell.
   - `ndimage.binary_fill_holes` fills the shell; the inside is the filled grid minus the shell.
   - Only the sign comes from the mask; every distance near the wall comes from step 4. The thickness of the shell does not bias the wall.
3. **Rough distance.** `ndimage.distance_transform_edt` of the inside mask, in mm.
4. **Exact distance in a band.** For voxels where `|rough − w| < 3h`, the distance is replaced by the distance to the nearest surface point. With points `h/4` apart, that overestimates the true distance by under 0.01 mm at a 2 mm wall.
5. **Inner shell.** `skimage.measure.marching_cubes(field, level=w)`. skimage already orients the faces towards lower distance, which is into the cavity. The shell is used as it comes, with no flip.
6. **Measure.** The wall is the distance from each inner-shell vertex to the surface points. The thinnest wall, the 1st percentile and the mean are reported. The thinnest wall is what the card shows.
7. **Join.** The outer mesh is kept unchanged and the inner shell is added to it. Cavities under 1 mm³ are dropped (§3.2).

---

## 2. Measurements

**Machine:** AMD Ryzen 9 9900X (12 cores / 24 threads), 96 GB RAM, Windows 11 Pro.
- Python 3.12.10, scipy 1.18.1, scikit-image 0.26.0, manifold3d 3.5.5, trimesh 5.2.2.

**Reference:** a real repaired AI figure, 125 × 127 × 150 mm and 195.0 cm³ solid. It was reduced from 4.97 M to 1.31 M faces by Meshwright's own reducer, which left 15 pinched edges, as real models have.

### 2.1 Voxel size against wall error and time (2 mm wall)

| voxel | voxel / wall | grid | thinnest wall | error | mean | time |
|---|---|---|---|---|---|---|
| 2.0 mm | 1 | 68 × 69 × 81 | 1.759 | **−12.1%** | 2.093 | 1.9 s |
| 1.0 mm | 1/2 | 130 × 133 × 156 | 1.937 | −3.2% | 2.003 | 3.7 s |
| **0.5 mm** | **1/4** | 255 × 260 × 306 | **1.984** | **−0.8%** | 2.001 | **8.3 s** |
| 0.33 mm | 1/6 | 384 × 391 × 460 | 1.993 | −0.35% | 2.000 | 21.7 s |
| 0.25 mm | 1/8 | 505 × 514 × 606 | 1.996 | −0.2% | 2.000 | 53.0 s |

- The error shrinks with the square of the voxel. Marching cubes interpolates along voxel edges, and the distance field curves near convex parts of the surface.
- The time goes on the full-grid `distance_transform_edt`: 1.9 s at 0.5 mm, 25.6 s at 0.25 mm. Everything else takes under 3 s even at 0.25 mm.

At 0.5 mm, step by step:

| step | time |
|---|---|
| surface points | 1.0 s |
| point tree | 2.0 s |
| fill | 1.2 s |
| rough distance | 1.9 s |
| exact band (583 k voxels) | 0.5 s |
| marching cubes | 0.35 s |
| measure | 0.2 s |

### 2.2 Other walls and sizes

| case | thinnest wall | resin saved | time |
|---|---|---|---|
| 1.5 mm wall, 0.5 mm voxel | 1.479 (−1.4%) | 139.7 of 195.0 cm³ | 8.6 s |
| 3.0 mm wall, 1.0 mm voxel | 2.958 (−1.4%) | 103.2 cm³ | 3.1 s |
| 1.0 mm wall, 0.25 mm voxel | 0.992 (−0.8%) | — | 49.8 s |
| the original 4.97 M faces, 2 mm wall, 0.5 mm voxel | 1.984 | 126.3 cm³ | 14.9 s |
| the figure scaled to 40 mm tall (a mini), 1.5 mm wall at w/4 | 1.488 | 1.1 of 3.7 cm³ | 1.8 s |
| the same mini, 1.0 mm wall at w/4 | 0.992 | 1.7 of 3.7 cm³ | 2.8 s |

At a 2 mm wall the figure keeps 68.7 of 195.0 cm³, so the print uses about a third of the resin.

### 2.3 The inner shell

- At a 0.5 mm voxel it has 298 k faces and is closed.
- It came out in 14 pieces: one main cavity of 126 285 mm³, plus 13 specks of 0.2 mm³ in all. Those specks sit where the model is just over twice the wall thick.
- At 1 mm wall and 0.25 mm voxel one run came back not closed. `allow_degenerate=False` drops zero-area triangles and opens the shell. Keep the degenerate triangles, then merge (§5).

### 2.4 Drain holes by boolean

Test: the joined model (1.61 M faces) minus a 3 mm cylinder rising from under the model to the lowest point of the main cavity.

| mesh | build + cut | outer vertices moved | of those, more than 5 mm from the hole |
|---|---|---|---|
| `Mesh` (float32) | 0.92 s | 627 541 of 654 987 (rounding) | 619 095 |
| **`Mesh64` (float64)** | **0.86 s** | **233** | **12** (sliver corners, up to 0.09 mm) |

- The volume went from 68.69 to 68.66 cm³.
- Booleans therefore always go through `Mesh64`.
- Faces that come out with an original face id and all three original corners take back their own uv, colour and filament. New faces in the hole take them from the face they were cut from.

### 2.5 Rejected: manifold3d `level_set`

- A Python distance function costs about 0.7 µs per call; 1.85 M calls took 1.3 s.
- Our field is a grid, so each call would have to look up and interpolate in Python, about 2–5 µs. The 20–40 M points at a useful voxel would take 40–100 s.
- Its one advantage, a guaranteed manifold result, is already met: the shell is a closed marching-cubes surface.

---

## 3. Decisions

### 3.1 Voxel rule

```
h = w / 4
cells = bounding box volume / h³
if cells > 40 M:  h = cbrt(bounding box volume / 40 M)
```

- 40 M cells is about 20 s on this machine; at 0.5 mm the reference had 20 M cells and took 8 s.
- The cap only applies to big models with thin walls. A 300 mm cube print at a 2 mm wall gets h ≈ 0.88 mm, about −2.5%.

### 3.2 Specks

- Cavities under **1 mm³** are dropped.
- Each would need a drain hole of its own.
- Together they save nothing: 0.2 mm³ on the reference.

### 3.3 When the measured wall is too thin

- If the thinnest measured wall is under `w − 5%`, marching cubes runs again on the same field. The level is raised by 1.1 × the shortfall.
- This costs one more marching-cubes pass and measure, under 1 s.
- Measured results:
  - w = 2, h = 2: from 1.759 to 2.04 mm, mean 2.32;
  - w = 1, h = 0.9: from 0.895 to 1.021 mm.
- The cost is a little less resin saved, so it is only a fallback for the cap. At w/4 the shortfall never triggered.

### 3.4 Keeping the outer surface

- Hollow is a join, not a boolean, so the acceptance rule "outer vertices byte for byte" holds by construction.
- Drain holes are the one boolean. The changed vertices are confined to the holes, as measured in §2.4.

### 3.5 Models in several parts

- Each part's corners are looked up in the grid. A part with no corner within two cells of the outside is **buried** in another, like an eye inside a head.
  - Left in, it would lie loose in the hollow, so it is planned without and taken out of the model. The log says how many.
  - A part that only touches the outside, such as a nose half in the head, stays.
- A buried part whose faces point inwards is a **closed space** already: the model is hollow inside. It is refused in words, pointing to Add a drain hole.
- A part on the outside that faces inwards is inside out. It is refused in words, pointing to Repair.
- Add a drain hole does not look at the history. A model hollowed elsewhere, or saved and opened again, takes holes too; a click with no hollow within 20 mm behind it is refused.

---

## 4. Chosen

The voxel distance field (§1), with the rule in §3.1, the speck limit in §3.2 and the re-level in §3.3. Drain holes use a manifold3d boolean on `Mesh64`, with faces mapped back by face id.

Measured at 1.31 M faces: about 6 s for the hollow, about 3.5 s per batch of drain holes. Both are well inside the 60 s budget.

---

## 5. Still to settle while building (plan steps 1–6)

- **Cavity and suction-cup search** for the current way up: a cavity whose lowest point is above the plate, and a cup open towards the plate.
  - It reuses the cavity pieces above.
  - It also needs a flood fill of the outside mask from the plate side.
- **Where the auto drain goes:** the lowest point of each cavity in the way it stands now, through the thinnest nearby wall. The user can also click to place one.
- **Plugs:** a cylinder the size of the hole less the clearance, as a separate part. This reuses `connectors.py`'s clearance.
- **Resin saved:** solid − hollow volume in ml, and the money through `cost.py`'s resin price.
- **Marching cubes:** keep the degenerate triangles, then merge, so the shell always closes (§2.3).
- **The shell's size:** 298 k faces at a 0.5 mm voxel on the reference. A light reduction of the shell alone (fast_simplification) may be worth it, and the wall would be measured again afterwards.
- **Speed:** compute the rough distance on a cropped grid, or use `distance_transform_cdt`, if big models need it. That step is the only one that grows with the cube of the grid.
