# Reducing polygons

Meshwright offers three engines behind one **Simplify** card. All of them target an
**absolute face count**, and all of them report how far the result strays from the original.

## Choosing an engine

| | Best for | Keeps hard edges | Topology | Speed |
|---|---|---|---|---|
| **Smart retopo** (QuadriFlow) | Sculpts, scans, organic shapes, true low-poly | Optional | Rebuilt as clean quads | Slowest |
| **Decimate** (quadric) | Mechanical parts, CAD, anything with flat faces and crisp edges | Yes, best | Preserved | Fast |
| **Uniform** (isotropic) | Noisy scans, meshes with wildly uneven triangle sizes | No | Rebuilt as even triangles | Fast |

**Rule of thumb:** if the model was sculpted or scanned, use *Smart retopo*. If it came from CAD,
use *Decimate*. If triangle sizes are a mess, use *Uniform* first, then decimate.

## Surface deviation

After every reduction Meshwright scatters points on both surfaces and measures from each point to
the other surface itself, not to the nearest of the other's points. (Point to point, as before
2.4.9, a surface compared with itself read about 1.6 %: the gaps between the points, not between
the surfaces. Measured to the surface that floor is a few tenths of a percent, and the best of the
three QuadriFlow layouts is picked by the right number.) The gap is measured **both ways**:

- **strayed** — how far the new surface wanders from the original
- **lost** — how far the original surface is from the new one: detail that is gone

Both matter. A low-poly shell that melts the fingers off a hand strays very little, because
nothing of the new surface is far from the old one, but the fingers are far from the new surface.
Measured one way only, a ball with five thin fingers retopologised to 800 faces read 2.8 % while
26 % of its size had gone. Since 2.4.6 the figures shown are the worse of the two directions:

- **max** — the worst deviation anywhere, in millimetres
- **mean** — the average deviation
- **% of size** — the maximum relative to the model's largest dimension

Under ~1 % is visually indistinguishable on a print. Above ~5 % you are losing detail you may care
about, and when most of it is lost detail the panel and the log say so: *Detail was lost — thin parts
such as fingers or edges may have melted away.* Undo and try a higher face count. The figures are in
the panel, the console and the JSON report (`strayed_pct`, `lost_pct` and `lost_max_mm` give the two
directions separately).

## Worked example

The miniature in the README: **1,994,490 triangles, 23 separate pieces, genus 114, watertight.**

| Target | Engine | Result | Time | Max deviation (one way, point to point, before 2.4.6) |
|---|---|---|---|---|
| 50,000 | Smart retopo | 41,198 faces, watertight, 23 pieces | ~90 s | 0.043 mm (4.3 %) |

The readiness score stayed at **94** — identical to the source.

## How Meshwright keeps reduction safe

Remeshers are not obliged to hand back a valid solid, and on complex topology they often do not.
QuadriFlow on this miniature produced 24 holes, 12 non-manifold edges and 6 extra shells on its own.

Meshwright therefore:

1. **Processes each piece separately**, so a multi-part model keeps its parts and each gets a
   proportional share of the face budget.
2. **Skips retopology on small pieces** (under ~4,000 triangles, or a target under 400) — a quad
   field cannot be built cleanly on a 200-triangle gem, so those are decimated instead.
3. **Pre-decimates very dense pieces** before building the quad field. QuadriFlow does not need
   two million input faces to produce 45,000 quads; this roughly halves the time with no loss of accuracy.
4. **Verifies every piece** afterwards. If the source was watertight and the result is not, MeshFix
   repairs it; if that still fails, the piece falls back to the next engine.
5. **Cleans the assembled result** — merges vertices, drops degenerate and duplicate faces, fills
   any remaining small holes, unifies winding.
6. **Measures deviation** and records everything in the JSON report.

A reduction never hands back a worse mesh than it was given. If something is still wrong, the
Diagnostics panel says so immediately — and <kbd>Ctrl</kbd>+<kbd>Z</kbd> takes you back.

## Going really low-poly

The presets go down to **500 faces**. Below a few hundred, use *Smart retopo* — quadric collapse
produces increasingly ugly slivers at extreme ratios, while a quad field degrades gracefully.
Check the deviation figure: at low-poly targets it is the only honest measure of what you lost.


## Why smart retopology sometimes uses a different engine

QuadriFlow builds a curvature-aligned quad field, and that optimisation either
converges quickly or does not converge at all. Its running time cannot be predicted
from the size of the input: measured on one model, from the same source at different
decimation levels, it took 2 seconds at 20,000 faces, more than four minutes at 32,000
and at 72,000, then 7.5 seconds at 189,000. It can also abort outright — an assertion
failure inside Eigen, which in-process would close the application mid-operation.

So Meshwright runs it in a child process and gives it two minutes per piece. If it
crashes or does not converge, the piece falls through to uniform remeshing or quadric
collapse, which are quick and predictable, and the log says which engine actually did
the work. A result in two minutes beats a maybe-result in ten.

**Three layouts, the closest kept.** Where QuadriFlow starts its field (its *seed*)
changes the result more than it should: on the same model and target, one seed can
lose two or three times as much detail as another. Since 2.4.6 Meshwright builds up to
three layouts side by side, finishes each, measures each against the original both
ways, and keeps the closest. The log says what it tried. Once the first layout is in,
the others get a short grace period and are then stopped, so a seed that would never
converge does not hold the piece for two minutes, and one that fails is covered by the
others. It uses one fewer helper than you have processor cores, and no more than half
your free memory (a helper on a 200,000-face piece holds about 800 MB), so on a small
laptop it may build only one.

If this copy of Meshwright has no QuadriFlow, smart retopology says so once and uses
uniform remeshing; before 2.4.6 it started a helper for every piece that failed at once,
and the log blamed the mesh.

Before QuadriFlow sees a dense piece it is decimated to something it can build a field
on. That used to go straight to MeshLab's topology-preserving collapse, which is
correct and slow — 73 seconds to take five million faces to two hundred thousand.
Splitting it in two is quicker and better: fast-simplification does the bulk in five
seconds but tears the surface, and MeshFix sews it closed in eleven while keeping 96%
of the triangles. End to end on the same model that is 27 seconds instead of 82, and
the finished retopology deviated 4.95% from the original rather than 9.68%. MeshLab
still runs when that chain cannot produce a manifold.

## Quads, and what Tripo's "Smart Mesh" is

Smart retopo builds quads, Meshwright stores triangles, and **OBJ — quads** in the Export file card
gives the quads back: two triangles are joined wherever they make a flat face with square corners
and do not straddle a texture seam. On a Smart retopo result that recovers the quad mesh almost
whole. On a decimated mesh expect a third to a half — decimation does not make quads, and joining
triangles cannot invent an edge flow that is not there.

Tripo's Smart Mesh is a different thing: a generative model that builds low-poly topology as the
model is made, on their servers. Nothing like it runs on a home PC without a large graphics card,
and the research models that can be downloaded stop at a few thousand faces. What Meshwright does
instead is the classical route — a curvature-aligned quad field, a fresh texture layout, and the
texture baked across — which is honest about what it is and runs on any Windows machine. It does
not place edge loops around eyes and joints the way an artist or a trained model would.
