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
   kept once: the larger find whose cut works, which is cut nearer the body.
6. **Names.**
   - A downward limb that reaches the floor is a leg.
   - A limb pointing sideways, or one hanging down that does not reach the floor, is an arm.
   - "Left" is as seen from the front (−X).
   - Legs get pins, since they carry weight. The head and arms get a ball joint.
7. Pieces under 3 cubes across are left out, because at that size the grid can't tell a
   limb from noise. A model that is not closed is told to run Repair first.

Every cut is one flat plane, which suits printing: a flat cut face lies on the plate. Most
are square to an axis. A hanging arm close to the body gets a slanted one (below).

## Arms hanging close to the body

The grid's cubes are about a 112th of the model's longest side (1.7 mm on a 19 cm figure,
3.3 mm on a 37 cm one). A gap narrower than that between an arm and the chest does not show:
the grid runs the arm into the chest there, and the level cut lands mid upper arm, or lower.
On the test figure below, 372 mm tall with arms 1 mm from the chest, one arm was cut 70 mm
below the shoulder.

So for each arm that hangs (its level cut faces down and it does not reach the floor),
`_slanted` in `engine/split_auto.py` looks again, on the model rather than the grid:

1. **The arm's line.** A straight line through the middle of each of the arm's slices.
   If the level cut is already within an arm's width of where the arm meets the body (step 3),
   the grid saw the gap and the level cut is at the armpit: it stays, exactly as in 2.16.0.
   Without this, arms 5-16 mm from the body were slanted too, and on a mirror-image figure one
   arm could be slanted and the other not, either side of the line.
2. **The gap, by rays.** Going up the arm from the hand in half cubes, five rays at each step
   (across the arm) go toward the body and away from it. Each says where the arm's surface is
   on the body side, and where the body starts after the gap.
3. **Where it meets the body.** At the shoulder the ray toward the body runs on through the
   shoulder (out under it, or not at all), so its way out is suddenly much longer: more than
   1.3 times what that ray found over the last three cubes, and longer than the way out on the
   other side. A fist or a biceps grows over several steps and on both sides, so it is not
   taken for the shoulder (checked with a fist 1.4 times the arm's width). Comparing the two
   sides alone was tried first and missed a shoulder: the fitted line can sit a millimetre off
   the arm's middle.
4. **The plane.** Between the arm's points and the body's points, along the arm, tipped up
   to 14° either way to keep the widest margin from both. It has to clear the whole arm, hand
   included; failing that, the stretch within two arm widths below the shoulder. The margin
   must be at least 2% of the arm's radius (0.1 mm on a 10 mm arm).
5. **Checked on the model, with the cut's own code.** `cut._place` finds the place the plane
   crosses at the shoulder. It is refused when it is more than 4 times the arm's area or 3
   arm widths across (a plane that has slid into the chest crosses a long stretch of it), when
   aiming the cut at its middle would pick another place, or when the arm's side is joined to
   the rest anywhere but there (a hand on a hip). Only faces that reach the plane are handed
   to the cut's code, and only the triangles a ray hit have their normals worked out, so on
   1.35 million faces a slanted arm costs about 0.1 s, and a figure with none costs nothing.

Any doubt, and the level cut is tried instead (proved as below). An arm that
touches or presses into the body has no gap for a plane, and is cut level as before.

The plane runs along the arm, so the arm piece lies on its side on the plate, on the cut face.
With a ball joint, the ball stands out of the body's side and the socket is in the arm.

**The same arm found twice.** Where the arm touches the chest, the grid can see it as two
pieces, above and below. Once the slanted cut takes the whole arm, a second cut on it would come
after it is gone. A cut through one place skips parts already cut off, so that cut would land on
whatever else its plane crosses: the body. So another arm or part find lying mostly (half or more
of its cubes) along this arm is left out: within two of its radii of its line, from the hand to
the shoulder. The first version left out any find beyond the plane and joined to the arm in the
grid. The plane runs the model's whole height, and a hanging hand joins the thigh in the grid, so
in a wide stance it took a leg out of the list.

## Every cut is proved before it is offered

The grid can be wrong about a limb. An arm with a lump joining it to the waist looks free above
the lump. With hips wider than the hands, the biggest "arm" found can be everything but the hand.
With arms straight out and a base under the feet, an ankle passes for the neck. So each cut that
is not slanted (those have their own check, above) is asked of the model: heads, arms hanging or
sideways, legs and parts. `_Proof` in `engine/split_auto.py` works out what the cut would do
without making it:

1. **The place.** `cut._place` picks the outline, as in the cut itself. Overlapping pieces there:
   no cut.
2. **The size.** The cut may be at most 1.8 times the area the grid saw of the limb there. Cuts
   that work are at 0.6 to 1.3 times. A plane running along a strut takes arm, strut and body in
   one outline (10 times the arm, and 46% of the figure in one test). One just too high on a leg
   can take both legs (2.6 times).
3. **Is it free?** With the cut faces taken out, no connected piece may touch both sides of the
   cut. Pieces are joined at corners first, which is quick and never says free when it is not. Only
   when that says joined are the shared edges asked, as the cut does.
4. **Is it the limb?** The volume on the limb's side. Less than half left of what the grid saw
   outside the limb means the cut takes the body off. Large separate pieces go with the nearer
   side, as in the cut.

What happens to a cut that fails:

- **It does not push out one that works.** Finds are proved before finds of the same limb are
  dropped. With wide hips, the arm's right cut had been found all along, and dropped for the
  wrong one.
- **Still joined:** a place lower down the same limb is looked for. If a cut frees the limb's end,
  so does any cut nearer the end, so the lowest place is tried first. If that fails nothing can
  work; if not, the highest that works is found by halving.
- **The head:** if the neck find takes the body, the next biggest one is tried.
- **Otherwise it is left out,** and `note` names the limb and says what to do: cut an arm by hand
  with Draw cuts at every place where it is joined; cut a base off first, then find the legs; join
  overlapping pieces first. Each of the first two was tried and works.

At most 40 proofs are made for one model. The order of finds, and so the cuts, are unchanged on
every figure where all cuts worked before.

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
- Figures 372 to 450 mm tall with arms 1-2 mm from the chest. Where the grid missed the gap,
  the level cut was 60-110 mm below the shoulder (210 mm on the 372 mm figure, shoulder at
  280 mm). Each such arm is now cut at the shoulder, in the gap. The torso keeps every one of
  its faces, the arm comes off as one closed part from the hand to over the shoulder, and the
  volumes add up. Where the grid saw the gap, the level cut at the armpit stays.
- Arms 3, 5, 8, 12 and 16 mm from the body, arms touching the chest, pressed 2 mm into it, or
  resting an elbow on the waist get exactly the cuts they got in 2.16.0. So do the arms-down,
  T-pose, raised-arms and on-a-base figures.
- Feet 100 mm out from the middle, wider than the shoulders, with one arm slanted: both legs
  are still found.
- An arm held 8° out gets a plane tipped 8° to match. On a figure turned 35° the arm the grid
  saw as two pieces gets one slanted cut. A fist 1.4 times the arm's width is not taken for the
  shoulder.
- Finding the parts on 1.35 million faces: 0.77 s in 2.16.0, 0.88 s now with one arm slanted;
  0.78 s against 0.76 s, and 0.72 s against 0.72 s, on figures where no arm is slanted. The split
  itself is unchanged.
- Every cut offered on 90 figures (arms down, out and up; on a base; separate pieces; lumps from
  arm to waist; hands on thighs; wide hips; wide stances) was made for real. Before the proof, 46
  could not be made or took the body off; now none, and no cut that worked was lost. All the cuts
  offered for a figure can also be made together.
- The proof against the cut itself, on 24,000 planes through random places on six figures, built
  with Manifold 3.5.5 and again with 4.0.0: the same answer every time. (In 2.18.0 about 1 in 90
  differed, all on figures of separate pieces: a piece nearest to the cut's own outline is as near
  to one side as the other, and the cut leaves it below. The proof had left the outline out.)
- The proof takes 0.11-0.2 s a cut on 1.3-1.5 million faces, depending on what else the machine
  is doing. Finding the parts of a figure whose cuts all work went from 0.9 to about 1.7 s. A limb that
  is joined elsewhere costs two or more proofs of 0.2-0.4 s each, and large separate pieces about
  0.4 s a cut: the slowest figure (wide hips holding both hands, 1.7 million faces) went from 0.9
  to 4.2 s, or 1.3 to 6.7 s on a busy machine.
- The three.js RobotExpressive (CC0, a game model of about 2,000 open shells): nothing is
  found, even after Repair. Its forearms are separate shells, so its arms are already
  separate parts. Game models like it are not what the finder is for.

## Still to do

- Run it against real figures from AI generators (the golden set): the cut position, and
  how the slanted shoulder cuts fare on real armpits, which are smoother than the test bar.
- Slanted cuts for limbs held out at an angle (other than a hanging arm). Sweeping along the
  limb's own direction is the next step.
- An arm that touches the body along its length is still cut level, where the grid sees it
  join. An arm the grid joins to the body all the way down to the hand is not found at all,
  as before.
- A limb joined to the body in two places (a hand on a hip) is left out and named in the note.
  Offering the two cuts together, at the shoulder and between hand and hip, would take it off.
- The finder offers the thin edges of a base as parts. They can be cut, but nobody wants them.
