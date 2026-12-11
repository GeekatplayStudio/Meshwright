# Splitting a figure

How Meshwright finds where to cut a figure into its body, head, arms and legs, and how it
cuts one limb without cutting everything else the plane passes through.

Code: `engine/split_auto.py` (finding), `engine/cut.py` (`cut(..., near=...)`, the cut through
one place), `engine/split_service.py` (`figure_cuts`, `split_figure`). Tests:
`tests/test_split_figure.py`.

## Finding the limbs

The roadmap asked for a local method (no web service) based on shape thickness or a
skeleton. Neither held up on its own:

- **Shape thickness by opening** (roll a ball a little thinner than the body through the
  model; what drops out is limbs) needs one ball size for every limb. Legs are often nearly
  as thick as the body and stay in. The slivers the ball leaves at the body's own edges join
  every limb together.
- **A skeleton** is only in the file when the model is rigged, and most models from AI
  generators are not.

What we use instead is a Reeb-graph-like sweep over a filled grid:

1. **Fill.** The model is filled on a grid of about 112 cubes along its longest side. One
   ray goes up each column, and a winding count (+1 entering through a face pointing down,
   −1 leaving) marks the inside. Overlapping shells fill as one, which simple
   inside/outside counting gets wrong.
2. **Sweep.** Along each axis, both ways, every slice is split into its separate pieces, and
   each piece is linked to the pieces it touches in the next slice.
3. **Limbs.** A *chain* starts at a piece that appears on its own (a foot, a hand), at a split
   (feet standing on a base), or where only short stubs meet (fingers into a hand). It
   follows the piece slice by slice:
   - On its own, it follows the piece whatever its shape, so a rounded tip can widen.
   - Where other bits branch off or join, it continues only while they are small (under
     30%) and the piece stays within twice the chain's usual size.

   When it runs into something bigger than itself, it is a limb. It is cut a little short of
   that join, at the narrowest slice near it, square to the sweep.
4. **Head.** Sweeping down from the top and following the biggest piece, the neck is the
   narrowest slice between a wider one above it and a wider one below. A slice counts only
   if it is at most half of both. The cut goes at the lower end of the narrow stretch, so
   the neck stays on the head.
5. **Keep each limb once.** A limb found by two sweeps (an arm held out at an angle) is
   kept once: the larger find, which is cut nearer the body.
6. **Names.**
   - A downward limb that reaches the floor is a leg.
   - A limb pointing sideways, or one hanging down that does not reach the floor, is an arm.
   - "Left" is as seen from the front (−X).
   - Legs get pins, since they carry weight. The head and arms get a ball joint.
7. Pieces under 3 cubes across are left out, because at that size the grid can't tell a
   limb from noise. A model that is not closed is told to run Repair first.

All cuts are flat and square to an axis. That suits printing, because a flat cut face lies
on the plate. A hanging arm that hugs the body is cut where it leaves the body (mid upper
arm), since that is where a horizontal plane can reach it alone.

## Cutting one place only

`cut(vertices, faces, origin, normal, near=point)`:

1. The faces the plane crosses or touches are grouped into rings by shared corners. The ring
   nearest `near` is chosen, measured where each face meets the plane. A long face's middle
   can be far from the cut, so face centres are not used.
2. Only that ring's faces are split. Faces of the other rings stay whole.
3. Each face goes with the side of the cut it is **joined to**, not the side of the plane it
   lies on:
   - Faces are linked by shared edges, except edges on the new cut outline.
   - Faces touching the outline know their side.
   - Each connected piece takes its side from them.
   - A piece touching both sides is refused ("still joined to the rest somewhere else").
   - Pieces the cut does not touch go with the nearer side.
4. From there the cut runs as before: caps, joins, labels, and the limb moved `gap` along
   the normal.

## Checked

- Synthetic capsule figures, arms down and T-pose: head, both arms and both legs found.
  Every cut leaves two closed parts, and their volumes add up to the original's.
- The split with joints (balls and pins) runs as one Undo step and leaves 6 closed parts.
- A ring cut at one place is refused, because it is still joined round the other side.
- Arms raised above the head: the head is still found at the neck, and the hands, which
  begin higher, are not taken for it. A figure standing on a base: the head is found at the
  neck, not at the base. Arms hanging down, coarse figures (8 and 12 sides to a limb), a
  figure lying down (it gets a note to stand it up first) and a hollow limb (the cut closes
  both walls of it) were checked too.
- Two shells overlapping where the cut goes, as AI models often have, are refused with a
  message to run Repair first, instead of closing the cut wrongly.
- A hanging arm close to the body is cut where it leaves the body's outline, which can be
  lower than the shoulder. Cutting it at the shoulder needs a slanted cut (below).
- The three.js RobotExpressive (CC0, a game model of about 2,000 open shells): nothing is
  found, even after Repair. Its forearms are separate shells, so its arms are already
  separate parts. Game models like it are not what the finder is for.

## Still to do

- Run it against real figures from AI generators (the golden set): the cut position, and
  whether a cut at a slant should be offered for shoulders.
- Cuts that are not square to an axis, for limbs held at an angle. Sweeping along the
  limb's own direction is the next step.
