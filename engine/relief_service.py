"""Raised and carved details, and colours that follow the shape: the service side of engine/relief.py."""

from __future__ import annotations

import numpy as np

from engine import colour_words as CW
from engine import i18n
from engine import relief as R
from engine import validation as V


FOLLOW_SECONDS_PER_MILLION = 19.0     # Fix stray colours with the shape followed, measured on a 5M-face figure


def _fail(message: str):
    from engine.service import ServiceError
    raise ServiceError(message)


class ReliefMixin:
    """Find the raised and carved details on a painted model, colour them, and tidy the
    colour edges along them. Each change is one undo step of paint; the mesh never moves."""

    def _relief(self, st, steep_deg: float):
        """The pieces of `st`'s surface, kept while the mesh and the steepness stay the same."""
        kept = getattr(self, "_relief_cache", None)
        if kept is not None and kept[0] is st.mesh and kept[1] == steep_deg:
            return kept[2]
        self._relief_cache = None                 # let the old one go before the new one is built
        with self._job("colours", i18n.t("engine.relief_service.job_find"), faces=len(st.mesh.faces)):
            mesh = st.mesh
            found = R.analyse(mesh.vertices, mesh.faces, mesh.face_adjacency, steep_deg,
                              centres=mesh.triangles_center, normals=mesh.face_normals, areas=mesh.area_faces)
        self._relief_cache = (st.mesh, steep_deg, found)
        return found

    @staticmethod
    def _steep(steep_deg) -> float:
        return float(V.number(steep_deg, "steep_deg", 20.0, 75.0, R.STEEP_DEG))

    def _detail_mask(self, st, found, only_slot: int, smallest: int):
        areas = np.asarray(st.mesh.area_faces, dtype=np.float64)
        return R.details(found, st.paint["slots"], areas, only_slot=only_slot, smallest=smallest)

    def _slot_or_none(self, st, value, name) -> int:
        return int(V.number(value, name, 0, len(st.paint["palette"]), 0))

    def find_details(self, steep_deg: float = R.STEEP_DEG, only_slot: int = 0, smallest: int = 12) -> dict:
        """
        Count the raised and carved details on the model. Changes nothing.

        `steep_deg`: how steep a side must be to count as a detail's edge (20–75°).
        `only_slot`: only details mostly printed in that filament now (0 for any).
        `smallest`: details of fewer triangles are left out as roughness.
        """
        with self.lock:
            st = self._painted()
            steep = self._steep(steep_deg)
            only = self._slot_or_none(st, only_slot, "only_slot")
            smallest = int(V.number(smallest, "smallest", 1, 100_000, 12))
            found = self._relief(st, steep)
            keep = self._detail_mask(st, found, only, smallest)
            areas = np.asarray(st.mesh.area_faces, dtype=np.float64)
            total = float(areas.sum()) or 1.0
            out = {}
            for name, kind in (("raised", 1), ("carved", -1)):
                pick = keep & (found.kind == kind)
                out[name] = {"details": int(pick.sum()), "faces": int(found.faces[pick].sum()),
                             "share": round(float(found.area[pick].sum()) / total, 4)}
            words = dict(raised=CW.num(out['raised']['details'], ","), carved=CW.num(out['carved']['details'], ","),
                         count=out['carved']['details'])
            self.log(i18n.t("engine.relief_service.found_in", slot=only, **words) if only
                     else i18n.t("engine.relief_service.found", **words), "ok")
            return {"success": True, "state_id": st.id, "steep_deg": steep, "only_slot": only, **out}

    def _paint_step(self, st, slots, hand, operation: str, detail: dict, message: str, **words) -> dict:
        """`message` is the id of the log line, told the faces changed as {faces} (and `count`)."""
        changed = int((slots != st.paint["slots"]).sum())
        if not changed:
            return None
        new = self._push_paint(st, self._measured(st, dict(st.paint, slots=slots, hand=hand)), operation,
                               dict(detail, faces=changed))
        self.log(i18n.t(message, faces=CW.num(changed, ","), count=changed, **words), "ok")
        out = self._result(new)
        out["repainted"] = changed
        return out

    def _unchanged(self, st, reason: str) -> dict:
        self.log(reason, "warn")
        return {"success": True, "unchanged": True, "reason": reason, "state_id": st.id,
                "colours": self._colour_summary(st)}

    def colour_details(self, raised_slot: int = 0, carved_slot: int = 0, only_slot: int = 0,
                       steep_deg: float = R.STEEP_DEG, smallest: int = 12) -> dict:
        """
        Print the raised details in filament `raised_slot` and the carved ones in
        `carved_slot`, sides included (0 leaves that kind as it is). With `only_slot`,
        only the details mostly in that filament now change, for example the purple
        letters on a purple body. One undo step; afterwards `toggle_detail` leaves a
        single detail out or puts it back.
        """
        with self.lock:
            st = self._painted()
            raised = self._slot_or_none(st, raised_slot, "raised_slot")
            carved = self._slot_or_none(st, carved_slot, "carved_slot")
            if not raised and not carved:
                _fail(i18n.t("engine.relief_service.choose_filament"))
            steep = self._steep(steep_deg)
            only = self._slot_or_none(st, only_slot, "only_slot")
            smallest = int(V.number(smallest, "smallest", 1, 100_000, 12))
            found = self._relief(st, steep)
            keep = self._detail_mask(st, found, only, smallest)
            target = np.zeros(found.count, dtype=np.int64)
            if raised:
                target[keep & (found.kind == 1)] = raised
            if carved:
                target[keep & (found.kind == -1)] = carved
            to = target[found.segment]
            mask = to > 0
            before = st.paint["slots"]
            slots = before.copy()
            slots[mask] = to[mask].astype(slots.dtype)
            hand = st.paint["hand"].copy() if "hand" in st.paint else np.zeros(len(slots), dtype=np.uint8)
            hand[mask & (slots != before)] = 1
            pieces = int(np.count_nonzero(target))
            out = self._paint_step(st, slots, hand, "colour_details", {"raised": raised, "carved": carved},
                                   "engine.relief_service.repainted", details=CW.num(pieces, ","))
            if out is None:
                return self._unchanged(st, i18n.t("engine.relief_service.none_matched"))
            # What a click on a detail goes back to, and what it puts on. A click is taken
            # only on the paint this made, or one a click made from it (Undo and Redo among
            # them included): after any other change of paint, its filament numbers and
            # "before" may mean something else (Merge renumbers, Reduce starts again).
            self._detail_session = {"mesh": st.mesh, "relief": found, "before": before.copy(),
                                    "hand": st.paint.get("hand"), "raised": raised, "carved": carved,
                                    "states": {self.current.id}, "filaments": len(st.paint["palette"]),
                                    "only": only, "smallest": smallest}
            out["details"] = pieces
            return out

    def toggle_detail(self, point) -> dict:
        """
        After `colour_details`: the detail under `point` goes back to how it was before,
        or, if it is not coloured, gets the colour its kind was given. One undo step.
        """
        with self.lock:
            st = self._painted()
            session = getattr(self, "_detail_session", None)
            if (not session or session["mesh"] is not st.mesh or st.id not in session["states"]
                    or len(st.paint["palette"]) != session["filaments"]):
                _fail(i18n.t("engine.relief_service.colour_first"))
            found = session["relief"]
            face = int(self._centres(st).query(self._points(point)[:1], k=1)[1][0])
            piece = int(found.segment[face])
            if found.parent[piece] < 0:
                return self._unchanged(st, i18n.t("engine.relief_service.is_body"))
            if not R.details(found, smallest=1)[piece]:
                return self._unchanged(st, i18n.t("engine.relief_service.is_part"))
            colour = session["carved"] if found.kind[piece] == -1 else session["raised"]
            colour = int(colour or session["raised"] or session["carved"])
            if not 1 <= colour <= len(st.paint["palette"]):
                _fail(i18n.t("engine.relief_service.colour_again"))
            mask = found.segment == piece
            slots = st.paint["slots"].copy()
            hand = st.paint["hand"].copy() if "hand" in st.paint else np.zeros(len(slots), dtype=np.uint8)
            before = session["before"]
            coloured = float(np.mean(slots[mask] == colour)) > 0.5 and bool((before[mask] != colour).any())
            if coloured:
                slots[mask] = before[mask]
                old_hand = session["hand"]
                hand[mask] = old_hand[mask] if old_hand is not None and len(old_hand) == len(hand) else 0
                message, operation = "engine.relief_service.put_back", "leave_detail"
            else:
                slots[mask] = colour
                hand[mask] = 1
                message, operation = "engine.relief_service.now_filament", "add_detail"
            out = self._paint_step(st, slots, hand, operation, {"slot": int(colour)}, message, slot=colour)
            if out is None:
                return self._unchanged(st, i18n.t("engine.relief_service.same_either_way"))
            session["states"].add(self.current.id)
            out["left_out"] = coloured
            return out

    def fix_stray_colours(self, max_faces: int = 20, follow_shape: bool = True, sides: bool = True,
                          steep_deg: float = R.STEEP_DEG) -> dict:
        """
        Repaint stray patches of colour of up to `max_faces` triangles together.

        `follow_shape`: colour edges move onto the creases of the shape next to them (a
        strip of the body's colour on a raised letter goes, and the letter's colour on the
        body beside it), and a patch on a detail's top or on the body takes the colour
        round it on that same surface. `sides`: the steep side of a detail takes the
        colour of the detail itself (a grey letter gets grey sides). Without `follow_shape`, a
        patch takes the colour it shares the most edge with.
        """
        with self.lock:
            st = self._painted()
            max_faces = int(V.number(max_faces, "max_faces", 1, 100_000, 20))
            follow = V.boolean(follow_shape, True)
            sides = V.boolean(sides, True)
            steep = self._steep(steep_deg)
            found = self._relief(st, steep) if follow else None
            faces = len(st.mesh.faces)
            # Moving the edges onto the shape took 85 to 96 s on five million faces.
            eta = FOLLOW_SECONDS_PER_MILLION * faces / 1e6 if follow else None
            with self._job("colours", i18n.t("engine.relief_service.job_stray"), faces=faces, eta=eta):
                mesh = st.mesh
                slots, moved = st.paint["slots"], {"moved": 0, "kept": 0}
                if follow:
                    # First the colour edges go onto the creases next to them (sides
                    # included), then what small patches are left are tidied on each top.
                    slots, moved = R.snap_to_shape(mesh.vertices, mesh.faces, mesh.face_adjacency, slots, found,
                                                   sides=sides, centres=mesh.triangles_center,
                                                   normals=mesh.face_normals, areas=mesh.area_faces)
                slots, stats = R.fix_strays(mesh.face_adjacency, slots, max_faces, found, sides=False,
                                            areas=mesh.area_faces)
                stats.update(moved=moved["moved"], kept=moved["kept"])
            # Like Tidy: a repair, not a choice made by hand, so the hand layer stays as it was.
            hand = st.paint["hand"] if "hand" in st.paint else np.zeros(len(slots), dtype=np.uint8)
            out = self._paint_step(st, slots, hand, "fix_stray_colours",
                                   {"max_faces": max_faces, "follow_shape": follow, "sides": sides and follow},
                                   "engine.relief_service.stray_sides" if sides and follow
                                   else "engine.relief_service.stray_shape" if follow
                                   else "engine.relief_service.stray", most=CW.num(max_faces, ","))
            if out is None:
                return self._unchanged(st, i18n.t("engine.relief_service.no_stray", most=CW.num(max_faces, ","), count=max_faces))
            out["stray"] = stats
            return out
