"""
Split a figure (roadmap 3.1.x, "character split"): where to cut the head, the arms and
the legs off (engine/split_auto.py), and the cuts made, each through its own limb only,
with a join chosen per cut, in one step that one Undo takes back.
"""
from __future__ import annotations

import numpy as np
import trimesh

from engine.split_auto import MAX_CUTS
from engine.validation import ValidationError


JOINS = ("none", "pin", "dowel", "snap", "ball", "posable")


class SplitServiceError(ValidationError):
    """The split cannot be made as asked; the message says what to change."""


class FigureSplitMixin:
    """MeshService: suggested cuts for a figure, and the split made."""

    def figure_cuts(self, scale_unit: str = "mm") -> dict:
        """
        Where to cut this figure into its body, head, arms and legs, without cutting:
        each cut's name ("Head", "Arm (left)"...), its plane (`normal`, pointing out
        toward the limb, and `offset_mm` from the model's lowest point that way, as
        cut_plane takes them; an arm hanging close beside the body gets a slanted plane
        in the gap, at the shoulder), `at` (the middle of the cut on the plane), about how
        thick the limb is there, and the join suggested (a ball for a head or an arm, pins
        for a leg, which carries weight). "Left" is as seen from the front.
        """
        from engine import split_auto as S

        with self.lock:
            st = self._require()
            mm = self._unit_mm(scale_unit)
            vertices = np.asarray(st.mesh.vertices, dtype=np.float64)
            try:
                found = S.suggest(vertices, st.mesh.faces)
            except S.SplitError as why:
                raise SplitServiceError(str(why)) from why
            cuts = []
            for c in found["cuts"]:
                n = np.asarray(c["normal"], dtype=np.float64)
                along = vertices @ n
                cuts.append({"name": c["name"], "kind": c["kind"], "side": c["side"], "normal": c["normal"],
                             "offset_mm": round(float(np.dot(c["at"], n) - along.min()), 4),
                             "at": c["at"], "diameter_mm": round(float(c["diameter"]) * mm, 1),
                             "joint": c["joint"]})
            note = found["note"]
            if not st.mesh.is_watertight:
                note = ("This model is not closed (it has holes or loose surfaces), so its parts are hard to tell "
                        "apart. Run Repair first, then find the parts again." + (f" {note}" if note else ""))
            self.log(f"Found {len(cuts)} place{'' if len(cuts) == 1 else 's'} to cut this figure: "
                     + (", ".join(c["name"] for c in cuts) if cuts else "none"), "ok" if cuts else "warn")
            return {"success": True, "cuts": cuts, "parts": len(cuts) + 1, "note": note}

    def _posable_spec(self, scale_unit) -> dict:
        """A posable ball as Split a figure makes it: to hold a pose, for the chosen printer (see _joint_settings)."""
        made_for = self._joint_settings()
        return {"kind": "posable", "fit": "hold", "clearance": made_for.clearance["posable_hold"],
                "wall": made_for.wall, "technology": made_for.technology, "unit": self._unit_mm(scale_unit)}

    def split_figure(self, cuts, gap_mm=None, scale_unit: str = "mm") -> dict:
        """
        Cut the figure at each of `cuts` ([{"normal", "at", "joint", "name"}], as
        figure_cuts gives them, or moved): each a flat cut through `at`, square to
        `normal`, through that limb only, the limb moved `gap_mm` (default 5) out along
        `normal` so the parts stand apart, and joined by `joint` (none, pin, dowel, snap,
        ball, or posable: the ball that tilts a long way, engine/posable.py). One Undo takes the whole split back.
        """
        from engine import cut as CUT
        from engine import validation as V
        from engine.posable import CannotShape
        from engine.service import ServiceError

        with self.lock:
            st = self._require()
            if not isinstance(cuts, (list, tuple)) or not cuts:
                raise SplitServiceError("Choose at least one place to cut: Find the parts first, then tick the ones "
                                        "to cut.")
            if len(cuts) > MAX_CUTS:
                raise SplitServiceError(f"Split into at most {MAX_CUTS + 1} parts at once: untick some cuts, split, "
                                        "then cut the rest.")
            gap = float(V.number(gap_mm, "gap_mm", 1.0, 200.0, CUT.GAP_MM))
            planes, names = [], []
            for k, c in enumerate(cuts):
                if not isinstance(c, dict):
                    raise SplitServiceError("Each cut needs a normal and a point.")
                name = str(c.get("name") or f"Cut {k + 1}")[:40]
                try:
                    n = CUT._unit(c.get("normal"))
                except (CUT.CutError, TypeError, ValueError):
                    raise SplitServiceError(f"{name}: the cut needs a direction, three numbers.")
                at = self._point(c.get("at"), f"{name}: at")
                if at is None:
                    raise SplitServiceError(f"{name}: the cut needs a point on the limb.")
                joint = str(c.get("joint") or "none").lower()
                if joint not in JOINS:
                    raise SplitServiceError(f"{name}: choose no join, pins, dowels, snap pins, a ball joint or a "
                                            "posable ball.")
                if joint == "posable":
                    spec = self._posable_spec(scale_unit)
                else:
                    spec = self._connector_spec({"kind": joint, "scale_unit": scale_unit}) if joint != "none" else None
                planes.append((n, at, at, spec))
                names.append(name)
            with self._job("split_figure", f"Splitting the figure into {len(planes) + 1} parts",
                           faces=len(st.mesh.faces)):
                try:
                    vertices, faces, uv, rgb, paint, info, _ = self._cuts(st, planes, "both", gap, names=names)
                except ServiceError as why:
                    cause = why.__cause__
                    if isinstance(cause, CUT.StillJoined):
                        where = str(why).split(":", 1)[0]
                        raise SplitServiceError(f"{where}: this part is still joined to the figure somewhere else (a "
                                                "hand on a hip, a foot on a base). Untick it and split the rest, or "
                                                "cut it by hand with Cut into parts.") from why
                    text = str(why)
                    if isinstance(cause, CUT.CutError) and not isinstance(cause, CannotShape) and "ball" in text and "socket" in text:
                        text = text.replace(" Nothing was changed.", " Or choose Pins for it. Nothing was changed.")
                    raise SplitServiceError(text) from why
                made = []
                for name, (_, _, _, spec), joined in zip(names, planes, info["all_connectors"]):
                    row = {"name": name, "joint": spec["kind"] if spec else "none"}
                    if joined:
                        row.update({k: joined.get(k) for k in ("count", "diameter_mm", "depth_mm", "clearance_mm",
                                                                "ball_diameter_mm", "tilt_deg", "tilt", "apart_mm",
                                                                "gap_edge_mm")
                                    if joined.get(k) is not None})
                        row["notes"] = list(joined.get("notes") or [])
                    made.append(row)
                    what = "posable ball" if row["joint"] == "posable" else f"{row['joint']} join"
                    self.log(f"{name}: cut off" + (f", with a {what}" if spec else ""), "ok")
                res = self._commit(trimesh.Trimesh(vertices, faces, process=False), "split_figure",
                                   {"cuts": names}, guard=False, uv=uv, rgb=rgb, paint=paint,
                                   part_of=info.get("part_of"))
            res["split"] = {"parts": len(planes) + 1, "cuts": made, "gap_mm": gap}
            return res
