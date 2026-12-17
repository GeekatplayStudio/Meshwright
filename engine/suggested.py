"""
Suggest cuts (docs/design/PART_CUTTING.md, stage 4): the places engine/cut_places.py finds on
a coarse grid, settled on the model itself, all of them together. What a cut does there is
asked of the same planner that previews and makes drawn cuts, so a suggestion shown is one
that can be made: moved a little where its own place does not work, given the joint that
fits, and left out where nothing does.
"""
from __future__ import annotations

import numpy as np

from engine import cut_places

FIXED = ("tab", "pin", "none")                   # the joints tried, in turn
POSABLE = ("posable",) + FIXED
NUDGE = 0.8                                      # cubes of the grid a cut is moved out or in, where its place does not work
ROUNDS = 30                                      # times the cuts are worked out before what still fails is left out
NOTHING = ("No natural place to cut was found: nothing narrow parts this model. Use Draw a cut or Draw a curved cut where you "
           "want one.")
WIDER = 2.0                                      # a cut this many times the size the grid saw goes through something else
# What is wrong with the joint alone: another may fit. Anything else is wrong with the place.
JOINT = ("tab_narrow", "pin_deep", "pin_edge", "joint_overlap", "joint_size", "posable_room", "ball_alone", "ball_curved")


def _on_top(vertices, faces, z, pitch) -> float:
    """
    Where exactly to cut a base off that the grid saw end near the height `z`: just over the top of it, and not
    through it, where a thin skin of the base would hold both feet together. The size of the model's slice is
    measured on the model at every quarter of a cube; it stops falling where the base ends.
    """
    tri = vertices[faces, 2]
    low, high = tri.min(axis=1), tri.max(axis=1)
    levels = z + np.arange(-6, 11) * 0.25 * pitch
    near = np.flatnonzero((low < levels[-1]) & (high > levels[0]))
    tri, low, high = vertices[faces[near]], low[near], high[near]
    way = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])[:, :2]
    size = []
    for level in levels + 1e-4 * pitch:                  # never just on a flat top
        t = tri[(low < level) & (high > level)]
        n = way[(low < level) & (high > level)]
        h = t[:, :, 2] - level
        ends = np.zeros((len(t), 2, 2))
        filled = np.zeros(len(t), dtype=int)
        for i in range(3):
            j = (i + 1) % 3
            cross = h[:, i] * h[:, j] < 0
            at = t[cross, i, :2] + (h[cross, i] / (h[cross, i] - h[cross, j]))[:, None] * (t[cross, j, :2] - t[cross, i, :2])
            ends[cross, np.minimum(filled[cross], 1)] = at
            filled[cross] += 1
        p, along = ends[:, 0], ends[:, 1] - ends[:, 0]
        # By the divergence theorem: each piece of the outline, with the side the model's skin faces there.
        long = np.linalg.norm(along, axis=1)
        out = np.column_stack([along[:, 1], -along[:, 0]])
        out *= np.where((out * n).sum(axis=1) < 0, -1.0, 1.0)[:, None]
        size.append(abs(float(((p + along / 2) * out).sum()) / 2) if long.size else 0.0)
    size = np.array(size)
    widest = size.max()
    for k in range(1, len(size) - 1):
        if size[k] < 0.65 * widest and size[k] - size[k + 1] < 0.02 * widest:
            return float(levels[k])
    return float(z)


def places(vertices, faces) -> dict:
    """
    The natural cuts of a model in its own units: {"rows": [{"name", "share", "scope", "planes": [(normal,
    at, area)], the best first}], "pitch"}.
    """
    from engine import split_auto as S

    if not len(faces):
        raise S.SplitError("There is no model to cut. Open a model first.")
    inside, lo, pitch, _ = S._grid(vertices, np.asarray(faces, dtype=np.int64).reshape(-1, 3))
    if int(inside.sum()) < 50:
        raise S.SplitError("This model is too thin or too open to find places to cut. Run Repair first, then try again, "
                           "or draw the cuts by hand.")
    found = cut_places.find(inside)
    for c in found:
        if c.scope == "all":
            c.at[2] = (_on_top(vertices, faces, lo[2] + c.at[2] * pitch, pitch) - lo[2]) / pitch
    return {"pitch": pitch, "rows": [
        {"name": name, "share": c.share, "scope": c.scope,
         "planes": [(n, lo + at * pitch, area * pitch ** 2) for n, at, area in [(c.n, c.at, c.area), *c.others]]}
        for c, name in zip(found, cut_places.names(found, inside))]}


def fitted(found, planned, unit=1.0, posable=False, refused=None) -> tuple:
    """
    (the cuts that work together, best first, as preview_cuts takes them; how many parts they leave; what to say
    about the rest).
    `planned`: the cuts worked out on the model, as DrawCutMixin._planned gives them. `refused`: whether the ball of
    one of its rows cannot be made after all, which only making it tells.

    First the places, without joints: where one does not work it is moved, or left out. Then the joints, which
    change no place, so the model is parted only once for all of them.
    """
    rows = [dict(r, id=f"s{k + 1:02d}", ways=_ways(r, found["pitch"]), kinds=_kinds(r, posable))
            for k, r in enumerate(found["rows"])]
    lost, before = [], planned([])["parts"]              # (asked first: the planner keeps what the last call used)

    def asked(r, kind):
        n, at, _, scope = r["ways"][0]
        return {"id": r["id"], "name": r["name"], "normal": np.round(n, 6).tolist(), "at": np.round(at, 6).tolist(),
                "scope": scope,
                "joint": {"mode": "auto", "kind": kind, **({"fit": "hold"} if kind == "posable" else {})}}

    def wrong(told) -> tuple:
        """(whether the place does not work, how many others the cut meets, whether its joint does not fit)."""
        stops = [p for p in told["problems"] if p["level"] == "stop"]
        joint = [p["joint_id"] is not None or p["code"] in JOINT for p in stops]
        cross = [p["code"] == "cuts_cross" for p in stops]
        return any(not j and not c for j, c in zip(joint, cross)), sum(cross), any(joint)

    def leave(r):
        lost.append(r["name"])
        rows.remove(r)

    def move(r):
        """On to the next plane for this place, or none: out of turns, what does not work goes."""
        r["ways"] = r["ways"][1:]
        if not r["ways"] or turn >= ROUNDS:
            leave(r)

    turn = 0
    while rows:
        turn += 1
        answer = planned([asked(r, "none") for r in rows])["rows"]
        crossed, failed = [], []
        for r, told in zip(rows, answer):
            place, cross, _ = wrong(told)
            wide = told["section"] is not None and r["scope"] == "limb" \
                and told["section"].area > WIDER * r["ways"][0][2] * unit ** 2 + 4.0
            if cross:
                limb = r["scope"] == "limb"
                crossed.append((limb and r["ways"][0][3] != "limb", limb, cross, r["id"], r))
            elif place or wide:
                failed.append(r)
        if crossed:
            # First, as the planner leaves out what crosses, and other cuts then look as if they part nothing. One that
            # goes through everything because nothing else worked gives way, then the one that crosses most, then the
            # least good; a base only to a base, as the legs hang on it.
            r = max(crossed, key=lambda c: c[:4])[4]
            if len(r["ways"]) > 1 and r["ways"][1][3] == "limb":
                move(r)
            else:
                leave(r)
        elif failed:
            for r in failed:
                move(r)
        else:
            break
    while rows:
        answer = planned([asked(r, r["kinds"][0]) for r in rows])
        worse = [r for r, told in zip(rows, answer["rows"]) if any(wrong(told))]
        if not worse:
            balls = [r for r, told in zip(rows, answer["rows"]) if refused and r["kinds"][0] == "posable" and refused(told)]
            if not balls:
                break
            for r in balls:
                r["kinds"] = r["kinds"][1:]
            continue
        # A joint that does not fit gives way to the next. Where each fits, but a part is held between them, one does.
        unfit = [r for r, told in zip(rows, answer["rows"]) if wrong(told)[2]]
        for r in unfit or worse[-1:]:
            if len(r["kinds"]) > 1:
                r["kinds"] = r["kinds"][1:]
            else:
                leave(r)
    if not rows:
        return [], before, [NOTHING]
    _numbered(rows)
    cuts = [asked(r, r["kinds"][0]) for r in rows]
    notes = []
    # Only what a person would look for: which side of a scene was tried in vain tells nobody anything.
    missed = sorted({_plain(name) for name in lost if name.startswith(("Head", "Arm", "Leg"))} - {_plain(r["name"]) for r in rows})
    if missed:
        notes.append(f"{_listed(missed)}: no one flat cut worked there. Draw a curved cut, or one cut at each place "
                     f"{'it is' if len(missed) == 1 else 'they are'} joined.")
    bare = [c["name"] for c in cuts if c["joint"]["kind"] == "none"]
    if bare:
        notes.append(f"{_listed(bare)}: no joint fits there, so {'it is' if len(bare) == 1 else 'they are'} for gluing. A "
                     "larger model leaves room for one.")
    extra = answer["parts"] - before - len(cuts)
    if extra > 0:
        notes.append(f"{'One small bit comes' if extra == 1 else f'{extra} small bits come'} off as well. If the model "
                     "is in loose pieces, join them first with the Make printable card.")
    return cuts, answer["parts"], notes


def _plain(name) -> str:
    """A name without the number it has beside others of its kind."""
    return name.rstrip("0123456789").rstrip()


def _numbered(rows):
    """Numbers only where there are still several of a name."""
    plain = [_plain(r["name"]) for r in rows]
    for k, (r, name) in enumerate(zip(rows, plain)):
        r["name"] = f"{name} {plain[:k + 1].count(name)}" if plain.count(name) > 1 else name


def _ways(row, pitch) -> list:
    """
    The planes to try for a place, in turn: (normal, at, area, scope). Its own; other planes there; its own a
    little further out or in; then through everything its plane crosses: a lock of hair beside the neck, say. Small
    bits are left on where they can be: a rough base is full of them, and one that only comes off in bits stays.
    """
    (n, at, area), *others = row["planes"]
    if row["scope"] == "all":
        return [(n, at, area, "main")]
    return [(n, at, area, "limb"), *((*o, "limb") for o in others),
            *((n, at + step * pitch * n, area, "limb") for step in (NUDGE, -NUDGE)),
            (n, at, area, "main"), (n, at, area, "all")]


def _kinds(row, posable) -> tuple:
    return POSABLE if posable and row["scope"] == "limb" and row["name"].split()[0] in ("Head", "Arm", "Leg") else FIXED


def _listed(names) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
