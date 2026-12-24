"""
Split a figure (roadmap 3.1.x, "character split"): where to cut the head, the arms and
the legs off (engine/split_auto.py), and the cuts made, each through its own limb only,
with a join chosen per cut, in one step that one Undo takes back.
"""
from __future__ import annotations

import numpy as np
import trimesh

from engine import i18n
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
                note = i18n.t("engine.split_service.not_closed") + (f" {note}" if note else "")
            # The names are the cuts' own (data the window sends back), said as they are.
            self.log(i18n.t("engine.split_service.found", count=len(cuts),
                            names=", ".join(c["name"] for c in cuts) if cuts else i18n.t("engine.split_service.none")),
                     "ok" if cuts else "warn")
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
                raise SplitServiceError(i18n.t("engine.split_service.choose_one"))
            if len(cuts) > MAX_CUTS:
                raise SplitServiceError(i18n.t("engine.split_service.too_many", count=MAX_CUTS + 1))
            gap = float(V.number(gap_mm, "gap_mm", 1.0, 200.0, CUT.GAP_MM))
            planes, names = [], []
            for k, c in enumerate(cuts):
                if not isinstance(c, dict):
                    raise SplitServiceError(i18n.t("engine.split_service.needs_plane"))
                name = str(c.get("name") or i18n.t("engine.split_service.cut_n", n=k + 1))[:40]
                try:
                    n = CUT._unit(c.get("normal"))
                except (CUT.CutError, TypeError, ValueError):
                    raise SplitServiceError(i18n.t("engine.split_service.no_direction", name=name))
                at = self._point(c.get("at"), f"{name}: at")
                if at is None:
                    raise SplitServiceError(i18n.t("engine.split_service.no_point", name=name))
                joint = str(c.get("joint") or "none").lower()
                if joint not in JOINS:
                    raise SplitServiceError(i18n.t("engine.split_service.choose_join", name=name))
                if joint == "posable":
                    spec = self._posable_spec(scale_unit)
                else:
                    spec = self._connector_spec({"kind": joint, "scale_unit": scale_unit}) if joint != "none" else None
                planes.append((n, at, at, spec))
                names.append(name)
            with self._job("split_figure", i18n.t("engine.split_service.splitting", count=len(planes) + 1),
                           faces=len(st.mesh.faces)):
                try:
                    vertices, faces, uv, rgb, paint, info, _ = self._cuts(st, planes, "both", gap, names=names)
                except ServiceError as why:
                    cause = why.__cause__
                    text = str(why)
                    # Which cut it is about: the message starts with its name (the person may have
                    # typed a colon into one, so the names are matched rather than the text split).
                    where = next((n for n in names if text.startswith(f"{n}: ")), text.split(":", 1)[0])
                    if isinstance(cause, CUT.StillJoined):
                        raise SplitServiceError(i18n.t("engine.split_service.still_joined", name=where)) from why
                    # A ball's socket with no room behind it (by the cut's reason, not its words): pins
                    # need much less. Said again whole, so the hint goes before "Nothing was changed".
                    if isinstance(cause, CUT.CutError) and not isinstance(cause, CannotShape) \
                            and getattr(cause, "reason", "") == "socket":
                        text = i18n.t("engine.cut.nothing_changed",
                                      said=f"{where}: {cause} " + i18n.t("engine.split_service.or_pins"))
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
                    self.log(i18n.t(f"engine.split_service.cut_off_{row['joint']}" if spec
                                    else "engine.split_service.cut_off", name=name), "ok")
                res = self._commit(trimesh.Trimesh(vertices, faces, process=False), "split_figure",
                                   {"cuts": names}, guard=False, uv=uv, rgb=rgb, paint=paint,
                                   part_of=info.get("part_of"))
            res["split"] = {"parts": len(planes) + 1, "cuts": made, "gap_mm": gap}
            return res
