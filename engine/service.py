"""
MeshService — engine behind desktop UI, MCP server, ComfyUI nodes, and Python API.
"""
import json
import os
import re
import threading
import time

import numpy as np
import trimesh

from engine import validation as V
from engine.demo_model import DEMO_NAME, build_demo_mesh
from engine.estimation import (describe_duration, describe_estimate, estimate_repair, estimate_retopo, estimate_seconds,
                               estimate_uv_carry)
from engine import mesh_analysis as MA
from engine.mesh_analysis import analyze_mesh
from engine.mesh_cleanup import fix_slivers
from engine import filament_colours as FC
from engine import units as UNITS
from engine.colour_service import ColourServiceMixin, _cannot_write
from engine.mesh_exporter import (COLOUR_FORMAT, EXPORT_FORMATS, QUAD_FORMAT, export_coloured_stl, export_painted,
                                  export_point_colours, export_quads, export_to_format)
from engine.mesh_reducer import reduce_mesh
from engine import mesh_repair as R
from engine.mesh_repair import repair_mesh
from engine.mesh_retopo import LOST_DETAIL_PCT, deviation, missing_engine_message, retopologize
from engine.model_loader import load_model
from engine.park import COMPACTOR, ParkMixin, sweep_once
from engine.preview import DEFAULT_PREVIEW_FACES, build_mesh_preview, display_key
from engine.session_store import SessionStore
from engine.texture import MaterialManager, unwrap_corner_uv
from engine.texture import uv_channel as UV
from engine.texture_service import TextureServiceMixin
from engine.pack_service import PackServiceMixin
from engine.batch import BatchServiceMixin
from engine.flow import FlowMixin
from engine.orient_service import OrientMixin
from engine.plinth_service import PlinthMixin
from engine.hollow_service import HollowMixin
from engine.fur_service import FurMixin
from engine.relief_service import ReliefMixin
from engine.material_service import MaterialMixin
from engine.part_printers import PartPrinterMixin
from engine.split_service import FigureSplitMixin
from engine.draw_service import DrawCutMixin
from engine.fit_strip_service import FitStripMixin
from engine.filament_fit_service import FilamentFitMixin

MAX_SHELLS = 200
REBAKE_MAX_FACES = 400_000      # past this a reduced model's texture follows it well enough without a bake
UNDO_DEPTH = 30
# Edits that leave the model where it is and the same size, so applied fur still fits it.
FUR_KEEPING = frozenset({"repair", "fix_slivers", "simplify", "retopo", "refine_for_colour",
                         "auto_unwrap", "unwrap_uv", "thicken_walls"})
# How much wider (in mm) than its plate one plate's parts may spread and still be saved
# as that plate's 3MF: corners land within a rounding of the layout's edges. The layout
# itself keeps half its spacing (at least 0.5 mm) clear at every edge.
PLATE_SLACK_MM = 0.01
# Said when "Each part its own object" is saved after the parts have left the plates
# Lay out on plates put them on.
PLATES_MOVED_NOTE = ("The parts have been moved off the plates Lay out on the plate put them on, so they were "
                     "saved together in one file. For one file per plate, use Lay out on the plate again, then save.")
PLATES_UNIT_NOTE = ("The parts were laid out with Model made in set to {laid}, and this file was saved with "
                    "{now}, so they were saved together in one file. For one file per plate, set it back to "
                    "{laid} and save again.")
# Open in slicer with a full-colour paint: the method each slicer mixes with (the first
# unless another it takes was chosen). Bambu Studio its mixed filaments, PrusaSlicer its
# ColorMix extruders; the others read painted triangles only, so layer bands or patches.
SLICER_FULL_METHODS = {"bambu": ("mixed", "bands", "dither"), "prusa": ("prusa",),
                       "snapmaker": ("mixed", "bands", "dither")}
OTHER_FULL_METHODS = ("bands", "dither")
OPEN_PLATES_NOTE = ("The parts are laid out over several plates, and the slicer got them all in one file. For one "
                    "file per plate, use Export file: 3MF with Each part its own object ticked.")
UNIT_MM = {"mm": 1.0, "cm": 10.0, "in": 25.4}
UNIT_WORDS = {"mm": "millimetres", "cm": "centimetres", "in": "inches"}
SEVERITY_RANK = {"critical": 2, "warning": 1, "info": 0}

# What the state on screen keeps of trimesh's derived data once its result has been
# built. trimesh remembers everything it ever works out about a mesh — edges, sorted
# edges, adjacency, triangle corners, cross products — and on a 1.3 M-face model that
# is about 450 MB per mesh, several times the mesh itself. Almost none of it is asked
# for again: these are the cheap, small answers that the colour panel, the brush, the
# exporters and the next result read straight back. `face_adjacency` is not small
# (16 bytes an edge) but it is only here when a fill or a speck tidy has asked for it,
# and keeping it is what makes the second fill as quick as the first. Everything else
# is rebuilt, exactly, from the vertices and faces if anything asks.
KEEP_CACHE = frozenset({
    "face_normals", "area_faces", "bounds", "extents", "is_watertight", "is_winding_consistent",
    "is_volume", "area", "mass_properties", "euler_number", "face_adjacency",
})

# Some trimesh properties store a second answer in the cache as a side effect, and the
# second one is read straight from the cache after "making sure" of the first:
# `face_adjacency_edges` asks for `face_adjacency` (a hit, so nothing is recomputed)
# and then reads its own key. Keeping the first and dropping the second makes the
# second come back as None. So a kept key keeps its companions. Dropping both, or
# only the first, is always safe: asking again recomputes both. The pairs are from
# trimesh 5.2's base.py; tests/test_memory_diet.py re-reads every one after a trim.
CACHE_COMPANIONS = {
    "face_adjacency": ("face_adjacency_edges",),
    "face_adjacency_radius": ("face_adjacency_span",),
    "is_watertight": ("is_winding_consistent",),
    "edges": ("edges_face",),
    "edges_unique": ("edges_unique_idx", "edges_unique_inverse"),
    "body_count": ("vertices_component_label",),
    "principal_inertia_components": ("principal_inertia_vectors",),
    "symmetry": ("symmetry_axis", "symmetry_section"),
    "facets_normal": ("facets_origin",),
}

# _commit's default: take the UV channel from the state being replaced and carry it
# onto the new geometry. Passing uv= explicitly overrides that (load, unwrap).
_INHERIT = object()


class ServiceError(Exception):
    """
    What went wrong, in words for the person (`str(e)`, always English: logs, the MCP
    server and the tests read it). `code`, when given, says which message it is, with
    `params` to fill it, so the window can say it in the person's language.
    """

    def __init__(self, *args, code: str | None = None, params: dict | None = None):
        super().__init__(*args)
        self.code = code
        self.params = dict(params) if params else {}


def trim_mesh_cache(mesh, keep=frozenset(), rays: bool = True) -> None:
    """
    Forget what trimesh has worked out about `mesh`, apart from the keys in `keep`.

    Only derived data lives in trimesh's cache: its own design rebuilds all of it
    from the vertices and faces whenever they change, so dropping it changes no
    answer, only how long the next question takes. (A file's own normals could
    in principle sit there too; `tests/test_memory_diet.py` checks that none of
    Meshwright's loaders leave any behind.) `rays` also drops the ray-casting
    scene that the analysis builds to find inside-out pieces, which lives on the
    intersector rather than in the mesh's cache.
    """
    cache = getattr(mesh, "_cache", None)
    held = getattr(cache, "cache", None)
    if isinstance(held, dict) and held:
        if keep:
            keep = set(keep)
            for key in list(keep):
                keep.update(CACHE_COMPANIONS.get(key, ()))
        # Replace the dict rather than emptying it: the resource monitor reads it
        # from another thread without the lock, and a dict swapped whole is never
        # seen half-cleared.
        cache.cache = {key: value for key, value in held.items() if key in keep} if keep else {}
    if rays:
        ray_cache = getattr(getattr(mesh, "ray", None), "_cache", None)
        if isinstance(getattr(ray_cache, "cache", None), dict) and ray_cache.cache:
            ray_cache.cache = {}


def _same_bytes(a, b) -> bool:
    """True when two arrays hold exactly the same bytes in the same shape.

    Compared as bytes rather than values: 0.0 and -0.0 are equal as numbers, and
    handing one state the other's array would then change what it holds.
    """
    a, b = np.asarray(a), np.asarray(b)
    if a.shape != b.shape or a.dtype != b.dtype:
        return False
    if a is b:
        return True
    if not (a.flags.c_contiguous and b.flags.c_contiguous):
        return bool(np.array_equal(a, b))
    return bool(np.array_equal(a.reshape(-1).view(np.uint8), b.reshape(-1).view(np.uint8)))


def share_arrays(mesh, other) -> int:
    """
    Make `mesh` use `other`'s vertex and face arrays where they are byte for byte
    the same, and return how many bytes that freed.

    Most edits leave the faces alone — turning, scaling, moving a piece, thickening a
    wall only move vertices — so every undo step used to carry its own identical copy
    of them: 24 bytes a face, 31 MB at 1.3 M faces, per step.

    This relies on a rule the history already depends on: nothing edits a committed
    state's arrays in place. Paint-only steps share whole meshes with the step
    before them, so an edit in place would already have corrupted undo; every
    operation works on a copy. (tests/test_memory_diet.py runs every kind of edit and
    checks no earlier step's bytes moved.) The shared arrays are deliberately NOT made
    read-only as a guard: fast_simplification refuses a read-only buffer even though
    it only reads it, and Simplify then quietly fell back to MeshLab and produced a
    different mesh.
    """
    if mesh is None or other is None or mesh is other:
        return 0
    freed = 0
    for name in ("faces", "vertices"):
        mine, theirs = mesh._data.data.get(name), other._data.data.get(name)
        if mine is None or theirs is None or mine is theirs or not _same_bytes(mine, theirs):
            continue
        # Straight into trimesh's data store: the same contents hash the same, so
        # the mesh's cache stays valid, and the setter would only wrap it again.
        mesh._data.data[name] = theirs
        freed += int(mine.nbytes)
    return freed


class Shells:
    """
    The separate pieces of a state's mesh, as runs of its faces.

    `_prepare` puts the pieces one after another, so piece i is the faces from
    `starts[i]` to `starts[i + 1]`, and the vertices they use are a block of their
    own. Each piece used to be kept as a full copy of its part of the mesh, with
    trimesh's caches on top — about four tenths of a state again, on every undo
    step. Now a piece is built only when something asks for it (merging, reducing,
    removing), with trimesh's own `submesh`, from the same faces in the same order:
    the same vertices, faces and normals the stored copy had. What the result needs
    about every piece — size, watertight, volume — is worked out once and kept in
    `summary`, so showing a state does not need the pieces at all.

    Paint-only steps share one of these with the step before, as they share the mesh.

    When its step's mesh has gone to disk (engine/park.py), the pieces let go of it
    too and keep a way to fetch it (`detach`); it is read back only if a piece is
    actually asked for, and comes back as the very mesh the step itself reads.
    """

    def __init__(self, mesh, counts, built=None):
        self._mesh = mesh
        self._source = None
        self.counts = tuple(int(c) for c in counts)
        self.starts = np.concatenate([[0], np.cumsum(self.counts, dtype=np.int64)]).astype(np.int64)
        self.summary = None
        self._built = {}
        # Rebuilding a piece is only exact while the pieces really are consecutive
        # runs that cover the mesh. If they somehow are not, keep what was given and
        # never let it go, rather than build the wrong piece later.
        self._fixed = bool(self.counts) and mesh is not None and int(self.starts[-1]) != len(mesh.faces)
        if built:
            self._built = dict(enumerate(built))

    @property
    def mesh(self):
        if self._mesh is None and self._source is not None:
            self._mesh = self._source()
        return self._mesh

    @mesh.setter
    def mesh(self, value):
        self._mesh = value

    def held_mesh(self):
        """The mesh if it is in memory right now, without reading it back."""
        return self._mesh

    def detach(self, source) -> None:
        """Let go of the mesh; `source()` brings the same one back when a piece is needed."""
        self._source = source
        self._mesh = None
        self.release()

    @classmethod
    def of(cls, mesh, shells):
        """Wrap `shells` (a list of submeshes, or an existing Shells) for `mesh`."""
        if isinstance(shells, cls):
            return shells
        shells = list(shells or [])
        return cls(mesh, [len(s.faces) for s in shells], built=shells)

    def __len__(self):
        return len(self.counts)

    def __bool__(self):
        return bool(self.counts)

    def __iter__(self):
        return iter(self.pieces(range(len(self.counts))))

    def __getitem__(self, index):
        if isinstance(index, slice):
            return self.pieces(range(len(self.counts))[index])
        index = int(index)
        if index < 0:
            index += len(self.counts)
        if not 0 <= index < len(self.counts):
            raise IndexError("piece index out of range")
        return self.pieces([index])[0]

    def pieces(self, indices) -> list:
        """The pieces at `indices`, building the missing ones in one pass."""
        indices = [int(i) for i in indices]
        missing = sorted({i for i in indices if i not in self._built})
        if missing:
            groups = [np.arange(self.starts[i], self.starts[i + 1], dtype=np.int64) for i in missing]
            # Exactly the call `_prepare` made: `submesh` takes the vertices a run of
            # faces uses in index order, which for a consecutive run is the block they
            # were put in, so the piece comes back as it was stored.
            made = self.mesh.submesh(groups, only_watertight=False, append=False)
            self._built.update(zip(missing, made))
        return [self._built[i] for i in indices]

    def built(self) -> list:
        """The pieces that exist right now (for counting memory; builds nothing)."""
        return list(self._built.values())

    def release(self) -> None:
        """Let go of the built pieces; they are rebuilt, the same, if asked for again."""
        if not self._fixed and self._built:
            self._built = {}

    def rows(self, index: int) -> np.ndarray:
        """The face numbers of piece `index` in the whole mesh."""
        return np.arange(self.starts[index], self.starts[index + 1], dtype=np.int64)

    def over(self, mesh):
        """
        The same pieces of `mesh`, a copy of this one with its vertices moved and its
        faces left as they were (a turn). None if these pieces cannot be rebuilt from
        runs of faces, in which case the caller must carry its own copies across.
        """
        if self._fixed:
            return None
        if not self.counts:
            return Shells(mesh, ())
        turned = Shells(mesh, self.counts)
        if self.summary is not None:
            turned.summary = turned._turned_summary(self.summary)
        return turned

    def _turned_summary(self, before: list) -> list:
        """
        The pieces panel after a turn, without building a single piece.

        A turn changes no face, so each piece keeps its face count, whether it is
        closed, and its volume: a rigid turn cannot change one, and worked out again
        from the turned corners it would differ around the twelfth digit, which the
        three decimals shown can only reveal if it sits exactly on a rounding edge.
        (`V.rotation_matrix` accepts proper rotations only, so nothing is mirrored.)
        Only its size along each axis changes, and that is measured here exactly as
        trimesh measures a piece: the smallest and largest corner of the faces it is
        made of. Building every piece to ask would add half a second at 1.3 M faces
        to the first undo into a turn.
        """
        vertices = np.asarray(self.mesh.vertices)
        faces = np.asarray(self.mesh.faces)
        out = []
        for i, entry in enumerate(before):
            corners = vertices[faces[self.starts[i]:self.starts[i + 1]].reshape(-1)]
            size = corners.max(axis=0) - corners.min(axis=0)
            out.append(dict(entry, size_mm=[round(float(x), 2) for x in size]))
        return out


def _field(name):
    """A `_State` attribute that may be on disk; reading it brings it back."""
    return property(lambda st: st._get(name), lambda st, value: st._set(name, value),
                    doc=f"The state's {name}, read back from its park folder if it was spilled.")



def _n_ml(est: dict) -> str:
    """Resin as the report says it: 42 ml (engine/cost.py)."""
    return f"{float(est.get('ml') or 0.0):g} ml"


class _State:
    """One accepted mesh, plus the UV channel that belongs to it.

    `uv` is an (F, 3, 2) per-face-corner array or None. It travels with the state
    rather than inside the mesh so that undo, redo and the safety guard all restore
    geometry and texture coordinates together.

    Colour, for a multi-filament printer: `rgb` is the file's own colour per face,
    (F, 3) uint8, when it came with vertex or face colours rather than a texture.
    `paint` is the result of reducing the colours to filaments: {"slots": (F,)
    uint8, "palette": [...], ...}. Both are one-per-face and follow the faces
    through every edit, exactly as `uv` does.

    `maps` are the texture maps that belong to `uv`. Almost every state shares the
    ones the file came with; a re-bake makes new ones for a new layout, and undoing
    it has to bring the old ones back with the old layout.

    Fur holds the ordered selections and strand settings for this geometry.
    These fields are properties because an old undo step may have handed them to its
    park folder (`spill`, engine/park.py): reading one reads it back, so code that
    reaches into an old step — revert, undo, the colour and texture panels — needs
    no idea whether it was in memory. What stays in memory always is small: the id,
    the analysis, the operation, the pieces' face counts and summary. Code that
    only wants to know what is in memory, without reading anything (the memory
    count, trimming, the resource monitor on its own thread), uses `peek`.

    `gid` names the geometry: steps that share a mesh and its UVs (paint steps share
    the step before them) share a gid, and with it the viewport's display copy.
    """

    FIELDS = ("mesh", "uv", "rgb", "paint", "maps", "fur")
    # The labels cut into the model as it stands in this step (A, B...), carried forward
    # by every later step and given back by Undo, however long the history grows.
    letters = frozenset()
    # Where Lay out on plates put the parts (the plate's width and depth, the gap between
    # plates, the model unit in mm), carried forward like the letters, so a 3MF of the
    # parts can be saved one file per plate. None when the parts were never laid out.
    plates = None
    # After a cut through one place (a figure split): each face's part, so a forearm hanging
    # beside the body is a part of its own though their boxes touch (MeshService._parts).
    part_of = None
    # Where the model is: the id of the step that last moved, turned, resized or reshaped it
    # freely. Steps that leave it in place (FUR_KEEPING, paint) keep the step before's place,
    # so the Fur and hair panel can tell that a draft made before them still fits. None: own id.
    place = None
    # File names in the park folder: g7.vertices.npy, u7.npy, c7.npy, p7.slots.npy...
    PREFIX = {"mesh": "g", "uv": "u", "rgb": "c", "paint": "p", "maps": "m", "fur": "fur"}

    mesh = _field("mesh")
    uv = _field("uv")
    rgb = _field("rgb")
    paint = _field("paint")
    maps = _field("maps")
    fur = _field("fur")

    def __init__(self, sid, mesh, analysis, operation, shells, uv=None, rgb=None, paint=None, gid=None):
        self.id, self.analysis, self.operation = sid, analysis, operation
        self.gid = sid if gid is None else gid
        self._held = {"mesh": mesh, "uv": uv, "rgb": rgb, "paint": paint, "maps": None, "fur": None}
        self._away = {}          # field -> what `engine.park.pack` made of it
        self._store = None       # the ParkStore those references are in
        self.shells = Shells.of(mesh, shells)

    def _get(self, name):
        tree = self._away.get(name)
        if tree is None:
            return self._held[name]
        from engine.park import unpack
        value = unpack(tree, self._store)
        self._held[name] = value
        self._away.pop(name, None)
        return value

    def _set(self, name, value):
        self._held[name] = value
        self._away.pop(name, None)

    def peek(self, name):
        """The field if it is in memory, else None. Never reads from disk."""
        return None if name in self._away else self._held.get(name)

    @property
    def spilled(self) -> bool:
        return bool(self._away)

    def load(self) -> None:
        """Bring every spilled field back now (before undo moves to this state)."""
        for name in list(self._away):
            self._get(name)

    def spill(self, store, inline: bool = False) -> None:
        """
        Hand every field to `store` as a reference. Nothing is written yet: what is
        still held elsewhere in memory stays a reference to it, and the rest is
        written by `ParkStore.materialise`. A value the format cannot hold exactly
        stays in memory, or with `inline` (parking) is kept by the store.
        """
        from engine.park import Unspillable, pack
        for name in self.FIELDS:
            value = self._held[name]
            if name in self._away or value is None:
                continue
            try:
                tree = pack(value, store, f"{self.PREFIX[name]}{self.id}")
            except Unspillable:
                if not inline:
                    continue
                tree = store.inline(value)
            self._away[name] = tree
            self._held[name] = None
            self._store = store

    def pending(self):
        """Arrays and images its references still hold in memory (for counting them)."""
        if self._store is None:
            return
        for tree in list(self._away.values()):
            yield from self._store.pending(tree)


class MeshService(TextureServiceMixin, ColourServiceMixin, PackServiceMixin, BatchServiceMixin, FlowMixin, OrientMixin, PlinthMixin, HollowMixin, MaterialMixin, FurMixin, ReliefMixin, PartPrinterMixin, FigureSplitMixin, DrawCutMixin, FitStripMixin, FilamentFitMixin, ParkMixin):
    # Whether files this service saves go into the Open dialog's history. A batch
    # fix and the self-test turn it off: what they write was never the person's choice.
    remember_saves = True
    # Whether the history is held lean: old undo steps give back trimesh's derived data
    # (see `_trim_history`) and steps share the arrays an edit left alone (see
    # `share_arrays`). Always on in use; switched off only by the test that checks the
    # diet changes nothing, which needs a run held the old way to compare against.
    lean_history = True

    # The model's recovery folder (engine/session_store.py), or None without autosave.
    # Set through the property, which tells the folder whose model it keeps.
    _session = None

    @property
    def store(self):
        return self._session

    @store.setter
    def store(self, value):
        self._session = value
        if value is not None:
            value.bind(self)

    def __init__(self, log=None, autosave: bool = True, progress=None):
        self.log = log or (lambda m, level="info": None)
        self._progress = progress or (lambda **kw: None)
        self.lock = threading.RLock()
        self.store = SessionStore() if autosave else None
        # The file as it was opened, for Revert: a state of its own so that it can go
        # to disk like any old undo step (see the `original` property).
        self._origin = None
        # Display copies of recent geometry, keyed (gid, display key): the current
        # one and its neighbours in memory, older ones on disk (see ParkMixin).
        self._displays = {}
        self._park = None
        self._parked = False
        # Temporary undo folders a crashed MCP server or batch helper left behind.
        sweep_once()
        self.file_path = None
        self.original = None
        self._states = []          # undo stack (oldest .. current)
        self._redo = []
        self._next_id = 1
        self.history = []          # journal of accepted operations
        self.materials = MaterialManager()
        self._original_uv = None   # UV channel of the file as it was opened
        self._original_rgb = None  # ...and its per-face colours, if it had any
        # How much of the model the viewport draws. None lets it choose, so a dense
        # model appears quickly; the interface can raise it to 1.0 on request. This
        # only ever affects what is drawn — never the mesh, the diagnostics or an
        # export.
        self.preview_detail: float | None = None
        self.preview_max_faces: int = DEFAULT_PREVIEW_FACES
        self._preview_cache: dict = {}       # the display copy of the current mesh, see build_mesh_preview
        self._original_maps = None           # the texture set the file came with, for Revert
        # Colour-panel, brush and picture caches, each keyed on the mesh or state it
        # was made for (see ColourServiceMixin and snapshot()).
        self._own_cache = None
        self._hsv_cache = None
        self._centre_cache = None
        self._relief_cache = None          # engine/relief_service.py: (mesh, steepness, pieces)
        self._detail_session = None        # what a click on a coloured detail goes back to
        self._snapshot_cache = None
        # The faces-only half of the last analysis and the pieces it found, keyed on a
        # fingerprint of the faces (see `_prepare`).
        self._topo_cache = None

    # ================================================================ state
    @property
    def current(self) -> _State | None:
        return self._states[-1] if self._states else None

    # The file as opened, kept for Revert. Held on a state of its own (`_origin`, id
    # 0) so that it spills to disk like an old undo step: Revert is rare, and at
    # 1.3 M faces the copy is tens of megabytes held for it.
    def _origin_set(self, name, value):
        if self._origin is None:
            if value is None:
                return
            self._origin = _State(0, None, None, "original", [], gid=0)
        self._origin._set(name, value)

    def _origin_get(self, name):
        return self._origin._get(name) if self._origin is not None else None

    original = property(lambda self: self._origin_get("mesh"), lambda self, v: self._origin_set("mesh", v))
    _original_uv = property(lambda self: self._origin_get("uv"), lambda self, v: self._origin_set("uv", v))
    _original_rgb = property(lambda self: self._origin_get("rgb"), lambda self, v: self._origin_set("rgb", v))
    _original_maps = property(lambda self: self._origin_get("maps"), lambda self, v: self._origin_set("maps", v))

    @property
    def mesh(self) -> trimesh.Trimesh | None:
        return self.current.mesh if self.current else None

    @property
    def shells(self) -> list:
        return self.current.shells if self.current else []

    @property
    def corner_uv(self):
        """Per-face-corner UVs of the current state, or None."""
        return self.current.uv if self.current else None

    def _require(self) -> _State:
        # A model put away is brought back by the first thing that needs it, so no
        # caller has to remember to (see ParkMixin.park).
        self._unparked()
        if not self._states:
            raise ServiceError("No model loaded.")
        return self.current

    def progress(self, **kw):
        try:
            self._progress(**kw)
        except Exception:
            pass

    def _job(self, operation: str, label: str, faces: int | None = None,
             eta: float | None = None, eta_text: str | None = None):
        """Announce a long operation with an estimate, and close it out afterwards."""
        svc = self
        n = faces if faces is not None else (len(self.mesh.faces) if self.mesh is not None else 0)
        if eta is None:
            eta = estimate_seconds(operation, n)
        eta_text = eta_text or describe_duration(eta)

        class Job:
            def __enter__(s):
                s.t = time.perf_counter()
                svc.progress(state="start", operation=operation, label=label,
                             faces=int(n), eta=round(eta, 1), eta_text=eta_text)
                svc.log(f"{label} — {int(n):,} faces, {eta_text}…")
                return s

            def __exit__(s, et, ev, tb):
                elapsed = time.perf_counter() - s.t
                if et is None:
                    svc.progress(state="done", operation=operation, label=label, elapsed=round(elapsed, 2))
                    svc.log(f"{label} done in {elapsed:.2f}s", "ok")
                else:
                    svc.progress(state="error", operation=operation, label=label, error=str(ev))
        return Job()

    def _timer(self, label):
        svc = self

        class T:
            def __enter__(s):
                s.t = time.perf_counter()
                svc.log(f"{label}…")

            def __exit__(s, et, ev, tb):
                if et is None:
                    svc.log(f"{label} done in {time.perf_counter() - s.t:.2f}s", "ok")
        return T()

    # ---------------------------------------------------------------- commit
    def _prepare(self, mesh: trimesh.Trimesh):
        """
        Shell bookkeeping + analysis of the exact mesh we will keep.

        Returns (mesh, analysis, shells, face_order). Separating a multi-body model
        renumbers its faces, and `face_order` says how: face i of the returned mesh
        was face `face_order[i]` of the one passed in. It is None when nothing moved.

        The components are found here rather than through `mesh.split()`, which does
        the same work but throws the mapping away. Keeping it means a UV channel that
        was already correct can simply be permuted, instead of being re-projected
        onto geometry it already matched — on a five-million-face model that is the
        difference between a hundred milliseconds and several minutes.
        """
        print_in = MA.faces_print(mesh)
        kept = self._topo_cache
        if kept is not None and kept["print"] == print_in:
            # The very faces of the last mesh prepared (a move, a turn, a resize, a
            # layout): the same pieces as runs of the same faces, already in order, and
            # the same topology. Separating and the faces-only half of the analysis are
            # skipped: about two seconds of a move at 1.3 M faces.
            counts = kept["counts"]
            shells = Shells(mesh, counts) if counts else []
            if counts:
                shells.summary = self._summary_of(mesh, shells, kept["topo"])
            with self._timer("Analysing"):
                analysis = analyze_mesh(mesh, self.file_path or "", topo=kept["topo"])
            return mesh, analysis, shells, None
        shells = []
        face_order = None
        try:
            bodies = int(mesh.body_count)
        except Exception:
            bodies = 1
        if bodies > 1:
            with self._timer(f"Separating {bodies} shells"):
                groups = trimesh.graph.connected_components(
                    mesh.face_adjacency, nodes=np.arange(len(mesh.faces)), min_len=1)
                # Each piece's faces stay in the order they already had. trimesh finds the
                # groups with a sort that need not keep ties in order, so faces could come
                # out shuffled inside their piece even when the pieces were already in
                # order: a second copy of the faces and UVs, in memory and on disk, for
                # Revert's copy and for any step that had the same faces separated again.
                groups = sorted((np.sort(g) for g in groups), key=len, reverse=True)
                if len(groups) > MAX_SHELLS:
                    self.log(f"Only the {MAX_SHELLS} largest shells are listed individually", "warn")
                    groups = groups[:MAX_SHELLS] + [np.concatenate(groups[MAX_SHELLS:])]
                shells = mesh.submesh(groups, only_watertight=False, append=False)
                mesh = trimesh.util.concatenate(shells)
                face_order = np.concatenate(groups) if len(groups) > 1 else np.asarray(groups[0])
        with self._timer("Analysing"):
            topo = MA.topology(mesh)
            analysis = analyze_mesh(mesh, self.file_path or "", topo=topo)
        # A single piece found here (only stray corners besides it) is no pieces at all
        # the next time the same faces come through, as it would be if separated again.
        counts = tuple(len(s.faces) for s in shells) if len(shells) > 1 else None
        self._topo_cache = {"print": print_in if face_order is None else MA.faces_print(mesh),
                            "topo": topo, "counts": counts}
        return mesh, analysis, shells, face_order

    def _worse(self, before: dict, after: dict) -> str | None:
        """Reason the new state is unacceptable, or None."""
        if before is None:
            return None
        bc = sum(1 for i in before["issues"] if i["severity"] == "critical")
        ac = sum(1 for i in after["issues"] if i["severity"] == "critical")
        if ac > bc:
            return f"critical problems would increase from {bc} to {ac}"
        bf, af = before["stats"]["face_count"], after["stats"]["face_count"]
        if bf > 100 and af < bf * 0.05:
            return f"{100 - round(100 * af / bf)}% of the geometry would be lost"
        if af == 0:
            return "the result is empty"
        return None

    def _carry_uv(self, source_mesh, source_uv, final_mesh, matches_source: bool, face_order):
        """
        Bring a UV channel onto the mesh that is about to be committed.

        Three cases, cheapest first. The UVs already describe this geometry and the
        faces did not move: use them. They describe it but the faces were permuted by
        shell separation: permute them the same way, which is exact. Otherwise the
        geometry genuinely changed, and every corner has to be re-projected onto the
        old surface — the expensive path, and the only one that loses accuracy.
        """
        if source_uv is None or source_mesh is None:
            return None

        if matches_source:
            # The permutation is tested first on purpose. Separating shells reorders
            # the faces but does not change how many there are, so the "nothing moved"
            # test below is still true at that point — and taking it would hand back a
            # UV channel in the old face order, mapping every shell to some other
            # shell's artwork. A 366-piece model came out with half its surface
            # painted from the wrong part of the atlas.
            if face_order is not None and len(source_uv) == len(face_order):
                return np.ascontiguousarray(source_uv[face_order])
            if len(source_uv) == len(final_mesh.faces):
                return source_uv

        with self._job("uv_transfer", "Carrying texture coordinates across",
                       faces=len(final_mesh.faces),
                       eta=estimate_uv_carry(len(source_mesh.faces), len(final_mesh.faces))):
            carried = UV.transfer(source_mesh, source_uv, final_mesh)
        if carried is None:
            self.log("Texture coordinates could not be carried across this change", "warn")
        return carried

    def _carry_faces(self, values, prev_mesh, incoming, final_mesh, face_order, given: bool):
        """
        One-value-per-face data, brought onto the mesh about to be committed.

        `given` means the values were made for `incoming` itself. Otherwise they
        belong to the previous state: still exact if the operation left the faces
        alone (moving a piece, thickening a wall), and read off the old surface at
        each new face's centre if it did not (repair, simplify).
        """
        if values is None:
            return None
        same = given or (prev_mesh is not None and len(prev_mesh.faces) == len(incoming.faces)
                         and np.array_equal(np.asarray(prev_mesh.faces), np.asarray(incoming.faces)))
        if same:
            if len(values) != len(final_mesh.faces):
                return None
            return np.ascontiguousarray(values[face_order]) if face_order is not None else values
        return FC.carry(prev_mesh, values, final_mesh)

    def _carry_paint(self, paint, layers, mesh):
        """
        The paint, on the mesh about to be committed. `layers` is its per-face data
        (see `ColourServiceMixin._layers`) already carried onto that mesh.

        Filaments are not renumbered here even if one ends up with no faces: a
        filament added by hand and not yet painted with must survive a repair.
        """
        if paint is None or layers is None:
            return None
        out = dict(paint)
        for column, key in enumerate(self.PAINT_LAYERS):
            if key in paint:
                out[key] = np.ascontiguousarray(layers[:, column])
        out["palette"] = FC.measure(out["slots"], mesh.area_faces, paint["palette"])
        if "swatches" in out:
            out["swatches"] = self._swatch_table(out, mesh.area_faces)
        return out

    def _commit(self, mesh: trimesh.Trimesh, operation: str, detail: dict | None = None,
                force: bool = False, guard: bool = True, uv=_INHERIT, rgb=_INHERIT, paint=_INHERIT,
                part_of=None) -> dict:
        prev_state = self.current
        incoming = mesh
        if uv is _INHERIT:
            src_mesh = prev_state.mesh if prev_state else None
            src_uv = prev_state.uv if prev_state else None
            same_faces = False           # the operation reshaped the mesh; re-project
        else:
            src_mesh, src_uv = mesh, uv
            same_faces = True            # uv was built for exactly this mesh

        mesh, analysis, shells, face_order = self._prepare(mesh)
        new_uv = self._carry_uv(src_mesh, src_uv, mesh, same_faces, face_order)
        prev = self.current
        if guard and prev is not None and not force:
            reason = self._worse(prev.analysis, analysis)
            if reason:
                self.log(f"{operation} rejected: {reason}. Previous state kept (use force to override).", "error")
                return {"success": False, "rejected": True, "reason": reason,
                        "would_be": {"verdict": analysis["verdict"], "score": analysis["score"]},
                        "state_id": prev.id}
        prev_mesh = prev_state.mesh if prev_state else None
        if rgb is _INHERIT:
            new_rgb = self._carry_faces(prev_state.rgb if prev_state else None,
                                        prev_mesh, incoming, mesh, face_order, given=False)
            paint = prev_state.paint if prev_state else None
            new_paint = self._carry_paint(paint, self._carry_faces(
                self._layers(paint), prev_mesh, incoming, mesh, face_order, given=False), mesh)
        else:
            # A file just opened, or put back as it was: its own colours, no paint yet.
            # Or an edit that built its colours and paint for the new faces itself (a weld).
            new_rgb = self._carry_faces(rgb, None, incoming, mesh, face_order, given=True)
            new_paint = None
            if paint is not _INHERIT and paint is not None:
                new_paint = self._carry_paint(paint, self._carry_faces(
                    self._layers(paint), None, incoming, mesh, face_order, given=True), mesh)
        # Whatever this edit left exactly as it was — the faces, nearly always, after a
        # turn, a scale or a move — is held once, not once per undo step.
        self._share(mesh, prev_mesh)
        if prev_state is not None:
            new_uv, new_rgb, new_paint = self._share_per_face(prev_state, new_uv, new_rgb, new_paint)
        st = _State(self._next_id, mesh, analysis, operation, shells, uv=new_uv, rgb=new_rgb, paint=new_paint)
        st.maps = dict(self.materials.maps)
        st.letters = (prev_state.letters if prev_state is not None else frozenset()) \
            | frozenset((detail or {}).get("labels") or ())
        # A file opened or put back as it was is not where Lay out put anything. Nor are parts
        # cut since: that layout was for a printer some were too big for, and its plates would
        # be saved as files this printer cannot print.
        st.plates = (detail or {}).get("plate_layout") if operation == "lay_out" else \
            None if operation in ("load", "revert") or prev_state is None or (detail or {}).get("cut_parts") \
            else prev_state.plates
        if prev_state is not None and prev_state.fur and operation not in ("load", "revert"):
            # The fur areas are kept by where they are (a side, brush points, a colour), not by face
            # number, so they still fit an edit that leaves the model in place and the same size.
            if operation in FUR_KEEPING:
                st.fur = prev_state.fur
            else:
                self.log("The fur areas were made for the model before this change and were removed. "
                         "Undo brings them back.", "warn")
        if prev_state is not None and operation in FUR_KEEPING:
            st.place = prev_state.place or prev_state.id
        if part_of is not None and len(part_of) == len(incoming.faces):
            # Which part each face is (a figure split): faces renumbered with the mesh.
            part_of = np.asarray(part_of)
            st.part_of = part_of[face_order] if face_order is not None else part_of
        self._next_id += 1
        self._states.append(st)
        # Every face kept and only corners moved: the display copy follows the corners.
        self._carry_display(prev_state, st)
        if len(self._states) > UNDO_DEPTH:
            self._states.pop(0)
        self._redo.clear()
        entry = {"state_id": st.id, "operation": operation, "time": time.strftime("%H:%M:%S"),
                 "verdict": analysis["verdict"], "score": analysis["score"],
                 "faces": analysis["stats"]["face_count"]}
        if detail:
            entry.update(detail)
        self.history.append(entry)
        # The recovery copy follows from `_trim_history` (via `_result`), as for every change.
        for it in analysis["issues"]:
            self.log(f"{it['title']}: {it['detail']}", "warn" if it["severity"] != "info" else "info")
        self.log(f"State #{st.id} ({operation}): {analysis['verdict']} (score {analysis['score']}), "
                 f"{analysis['stats']['face_count']:,} faces", "ok" if analysis["score"] >= 80 else "warn")
        try:
            return self._result(st)
        except Exception:
            # The answer could not be built (the preview, say): take the step back out, so
            # the error the person reads is true — the model on screen is still the last one.
            if self._states and self._states[-1] is st and len(self._states) > 1:
                self._states.pop()
                if self.history and self.history[-1] is entry:
                    self.history.pop()
                self._use_maps(self._maps_at(self.current))
            raise

    def _maps_at(self, st):
        """
        The texture set of step `st`: its own, or, for a step that recorded none (made
        before 2.5.3 by a turn or a paint step), the nearest earlier step's.
        """
        if st.maps is not None:
            return st.maps
        found = False
        for earlier in reversed(self._states):
            if earlier is st:
                found = True
                continue
            if found and earlier.maps is not None:
                return earlier.maps
        return None

    def _maps_replaced(self, before: dict) -> None:
        """
        The texture set was replaced without a new step (Generate PBR, reload the
        texture folder): every step that used the old set uses the new one, so an Undo
        across an unrelated edit does not bring the old maps back. Steps on disk keep
        theirs (peek reads nothing back).
        """
        after = dict(self.materials.maps)
        for st in list(self._states) + list(self._redo):
            maps = st.peek("maps")
            if maps is not None and all(maps.get(k) is before.get(k) for k in set(maps) | set(before)):
                st.maps = dict(after)

    def _use_maps(self, maps) -> None:
        """Make `maps` the texture set in use, if it is not already."""
        if maps is None:
            return
        now = self.materials.maps
        if all(now.get(name) is maps.get(name) for name in now):
            return
        for name in now:
            setattr(self.materials, name, maps.get(name))
        self.materials._touch()

    def _rebake(self, st: _State, reduced: trimesh.Trimesh):
        """
        A fresh layout for `reduced` and the texture baked onto it from `st`.

        Returns (corner_uv, info), having put the new maps in use, or None when there
        is nothing to bake or it could not be done — the caller then carries the old
        coordinates across as it always has.
        """
        from engine.texture import rebake as RB
        from engine.texture.uv_unwrapper import UnwrapError

        if st.uv is None or not self.materials.has_textures():
            self.log("Re-bake skipped: this model has no texture to bake.", "warn")
            return None
        if len(reduced.faces) > REBAKE_MAX_FACES:
            self.log(f"Re-bake skipped: at {len(reduced.faces):,} faces the result is still detailed enough "
                     f"for its texture to follow it. It is for results under {REBAKE_MAX_FACES:,} faces.", "warn")
            return None
        try:
            with self._job("unwrap", "Laying out the reduced model", faces=len(reduced.faces)):
                new_uv, _ = unwrap_corner_uv(reduced)
            with self._job("rebake", "Baking the texture onto it", faces=len(st.mesh.faces)):
                maps, info = RB.bake(st.mesh, st.uv, self.materials.maps, reduced, new_uv)
        except (RB.BakeError, UnwrapError) as exc:
            self.log(f"Re-bake could not be done ({exc}). The old texture coordinates were carried across instead.", "warn")
            return None
        self._use_maps(maps)
        self.log(f"Texture re-baked at {info['size']}×{info['size']}: {', '.join(info['channels'])}", "ok")
        if info["dropped_normal"]:
            self.log("The normal map was not carried over: it only makes sense on the layout it was made for. "
                     "Generate a new one from the baked colour in Texture & PBR if you want one.", "warn")
        return new_uv, info

    def _result(self, st: _State, extra: dict | None = None, preview: bool = True) -> dict:
        """
        Everything the window shows about `st`. `preview=False` leaves out the
        geometry for the viewport, for a window that still holds this very state
        on its graphics card (a tab switched back to, engine/workspace.py): the
        encoding alone is a few tenths of a second at 1.3 M faces.
        """
        out = {"success": True, "state_id": st.id, "operation": st.operation,
               "analysis": st.analysis, "stats": st.analysis["stats"],
               "can_undo": len(self._states) > 1, "can_redo": bool(self._redo)}
        if st.shells:
            out["shells"] = [dict(entry) for entry in self._shell_summary(st)]
            out["shell_face_counts"] = list(st.shells.counts)
        if preview:
            out["preview"] = self._build_preview(st)
            # Which copy this is, for the window to hand back when it shows the model
            # again (a tab switched back to): it keeps the copy on the graphics card.
            out["gpu_key"] = self.gpu_key(st)
        else:
            out["preview_omitted"] = True
        out["place"] = st.place or st.id
        if st.fur:
            out["fur_recipe"] = st.fur
        out["has_uv"] = st.uv is not None
        out["colours"] = self._colour_summary(st)
        if "shell_face_counts" in out.get("preview", {}):
            # The viewport is drawing a decimated copy, so the piece sizes it needs
            # to colour by are the decimated ones.
            out["shell_face_counts"] = out["preview"]["shell_face_counts"]
        try:
            out["textures"] = self.get_texture_state()
        except Exception as exc:
            # Never let a texture problem hide a successful mesh operation, but do
            # not let it vanish silently either.
            self.log(f"Texture state unavailable: {exc}", "warn")
        if extra:
            out.update(extra)
        # Building the result is the last thing that needs the derived data of the
        # state just put on screen, whether it got there by an edit, an undo, a redo or
        # a stroke of paint; trimming here treats every one of those paths the same.
        self._trim_history()
        return out

    def gpu_key(self, st: _State) -> list:
        """
        What the viewport's copy of `st` is: [state id, detail]. The same key means the
        same triangles on screen, so a window that still holds a copy under it is sent
        no geometry (Workspace.switch). State ids only grow for as long as a service is
        one tab, a new file opened into it included (only `clear()`, closing the tab,
        starts them again), so with the tab's id a key never names another model's copy.
        """
        return [st.id, self.preview_detail]

    def _topo_for(self, mesh):
        """The faces-only half of the last analysis, if `mesh` has those very faces; else None."""
        kept = self._topo_cache
        if kept is not None and kept["print"] == MA.faces_print(mesh):
            return kept["topo"]
        return None

    @staticmethod
    def _summary_of(mesh, shells, topo) -> list | None:
        """
        The pieces panel for `shells` of `mesh`, without building a piece: faces,
        closed and size from runs of the faces, volume by trimesh's own sum over each
        piece's triangles, so every number is the one a built piece would give.
        None when the pieces are not plain runs.
        """
        if shells._fixed or topo is None or topo["faces"] != len(mesh.faces):
            return None
        every = np.asarray(mesh.triangles)              # kept by the mesh: the analysis reads the same ones
        crosses = np.asarray(mesh.triangles_cross)
        closed = topo["face_closed"]
        out = []
        for i, count in enumerate(shells.counts):
            lo, hi = int(shells.starts[i]), int(shells.starts[i + 1])
            triangles = every[lo:hi]
            corners = triangles.reshape(-1, 3)
            size = corners.max(axis=0) - corners.min(axis=0)
            watertight = bool(closed[lo:hi].all())
            volume = None
            if watertight:
                # trimesh.triangles.mass_properties(...).volume: its first integral, summed the same way.
                volume = float((crosses[lo:hi, 0] * (triangles[:, 0, 0] + triangles[:, 1, 0]
                                                     + triangles[:, 2, 0])).sum() / 6.0)
            out.append({"index": i, "faces": int(count), "watertight": watertight,
                        "size_mm": [round(float(x), 2) for x in size],
                        "volume_cm3": round(abs(volume) / 1000.0, 3) if watertight else None})
        return out

    @staticmethod
    def _shell_summary(st: _State) -> list:
        """
        What the pieces panel shows about each piece, worked out once per geometry.

        The same numbers, from the same trimesh properties, that used to be read off
        the stored copy of each piece every time a state was shown. Kept with the
        pieces, so the paint-only steps that share them share this too.
        """
        shells = st.shells
        if shells.summary is None:
            shells.summary = [{
                "index": i, "faces": len(p.faces), "watertight": bool(p.is_watertight),
                "size_mm": [round(float(x), 2) for x in p.extents],
                "volume_cm3": round(abs(float(p.volume)) / 1000.0, 3) if p.is_watertight else None,
            } for i, p in enumerate(shells)]
        return shells.summary

    # ---------------------------------------------------------------- memory
    def _trim_history(self) -> None:
        """
        Drop what no state needs to hold, after a state has been made current.

        Every state but the current one keeps only its vertices and faces: trimesh's
        derived data is rebuilt exactly if an undo brings it back, and its pieces
        are rebuilt from runs of its faces. The current state keeps the small,
        often-read part of its cache (`KEEP_CACHE`). The original keeps nothing but
        its arrays, since all Revert does with it is copy it. Colour and picture
        caches that belong to a mesh no longer anywhere in the history are let go
        too: they are looked up by identity, so they could never be used again.

        At 1.3 M faces this is the difference between about 840 MB and a few tens
        of MB for each step of undo history.

        Then the steps far enough from the current one go to disk (`_spill_history`,
        engine/park.py). Nothing here reads a spilled step back: it looks only at
        what is in memory (`peek`).

        Every change passes through here, so this is also where the recovery copy is
        asked to catch up (`_autosave_soon`, written on the autosave thread).
        """
        self._autosave_soon()
        if not self.lean_history:
            return
        held = list(self._states) + list(self._redo)
        current = self.current
        keep = current.peek("mesh") if current is not None else None
        done = set()
        for st in held:
            st.shells.release()
            mesh = st.peek("mesh")
            if mesh is None or mesh is keep or id(mesh) in done:
                continue
            done.add(id(mesh))
            trim_mesh_cache(mesh)
        if keep is not None:
            # The ray scene stays: the analysis just built it, and a printability or
            # wall check on this same state would only build it again.
            trim_mesh_cache(keep, KEEP_CACHE, rays=False)
        original = self._origin.peek("mesh") if self._origin is not None else None
        if original is not None:
            trim_mesh_cache(original)
        self._spill_history()
        self._forget_unreachable(held)

    def _forget_unreachable(self, held) -> None:
        """Drop identity-keyed caches whose mesh or state has left the history (or memory)."""
        meshes = {id(m) for m in (st.peek("mesh") for st in held) if m is not None}
        states = {id(st) for st in held}
        for name, position in (("_own_cache", 1), ("_hsv_cache", 0), ("_centre_cache", 0), ("_relief_cache", 0)):
            kept = getattr(self, name, None)
            if kept is not None and id(kept[position]) not in meshes:
                setattr(self, name, None)
        session = getattr(self, "_detail_session", None)
        if session is not None and id(session["mesh"]) not in meshes:
            self._detail_session = None
        kept = getattr(self, "_snapshot_cache", None)
        if kept is not None and id(kept[0]) not in states:
            self._snapshot_cache = None
        kept = getattr(self, "_draw_cache", None)
        if kept is not None and kept["state"] is not self.current:
            self._draw_cache = None              # drawn cuts are planned on the step on screen only
        kept = getattr(self, "_material_cache", None)
        if kept is not None and (self.current is None or kept[0] is not self.current.peek("mesh")):
            self._material_cache = None          # so are a skin and an inside
        shown = self._preview_cache.get("mesh") if self._preview_cache else None
        if shown is not None and id(shown) not in meshes:
            self._preview_cache.clear()

    def _share_per_face(self, prev, uv, rgb, paint):
        """
        The per-face data of a new step, holding the previous step's arrays wherever
        they are byte for byte the same.

        A model in several pieces is put back together on every commit, and
        `_carry_uv` then returns `uv[face_order]` — a fresh copy even when the order
        did not change, which for a scale or a move it never does. So every geometry
        step of a textured multi-piece model held its own identical UV channel: 31 MB
        at 1.3 M faces, per step, and written again for every step that went to
        disk. The same goes for colours and paint layers. Same rule as `share_arrays`:
        nothing edits a committed step's arrays in place.
        """
        if not self.lean_history:
            return uv, rgb, paint

        def same(new, old):
            return old if new is not None and old is not None and new is not old and _same_bytes(new, old) else new

        uv, rgb = same(uv, prev.uv), same(rgb, prev.rgb)
        old = prev.paint
        if paint is not None and old is not None:
            paint = dict(paint)
            for key in self.PAINT_LAYERS:
                if key in paint and key in old:
                    paint[key] = same(paint[key], old[key])
        return uv, rgb, paint

    def _share_origin(self) -> None:
        """
        The copy kept for Revert holds the first step's arrays wherever they are the
        same: the mesh's, and the texture coordinates and colours too (a model whose
        pieces were already in order comes out of `_prepare` with the same UVs in a
        new array).
        """
        if self.current is None or self._origin is None:
            return
        self._share(self.original, self.mesh)
        if self.lean_history:
            first = self.current
            for name in ("uv", "rgb"):
                # Read, not peeked: the first result may already have handed the
                # original to its park folder, where these are still references.
                mine, theirs = self._origin._get(name), first._get(name)
                if mine is not None and theirs is not None and mine is not theirs and _same_bytes(mine, theirs):
                    self._origin._set(name, theirs)

    def _share(self, mesh, other) -> None:
        """`share_arrays`, unless the history is being held the old way."""
        if self.lean_history:
            share_arrays(mesh, other)

    def _drop_caches(self) -> None:
        """Every cache that belongs to the model held until now (closing or replacing it)."""
        self._preview_cache.clear()
        self._own_cache = None
        self._hsv_cache = None
        self._centre_cache = None
        self._relief_cache = None
        self._detail_session = None
        self._snapshot_cache = None
        self._topo_cache = None
        self._orient_cache = None
        self._draw_cache = None
        self._material_cache = None

    def resident_bytes(self) -> int:
        """
        Bytes the open model holds: every undo and redo step, the pieces built right
        now, every paint layer, the original, the texture maps and the caches. Each
        array is counted once however many steps share it. See
        `engine.resources.held_bytes`, which does the counting.
        """
        from engine.resources import held_bytes
        return held_bytes(self)

    # ================================================================ operations
    def inspect_parts(self, path: str) -> dict:
        """
        What is in a file, before opening it. Changes nothing and keeps no state.

        Cheap by design — a Blender project is listed in under two seconds where
        exporting it takes minutes, and a glTF is read from its header without
        touching its geometry — so it is affordable to ask before committing.
        """
        from engine.scene_parts import list_parts
        return {"success": True, **list_parts(V.input_path(path), log=self.log)}

    def load(self, path: str, keep=None) -> dict:
        with self.lock:
            p = V.input_path(path)
            if keep is not None:
                keep = [str(name) for name in keep][:5000]
                if not keep:
                    raise ServiceError("No objects were chosen, so there is nothing to open.")
            size_mb = os.path.getsize(p) / 1e6
            self.progress(state="start", operation="load", label=f"Loading {os.path.basename(p)}",
                          faces=0, eta=round(2 + size_mb * 0.25, 1),
                          eta_text=describe_duration(2 + size_mb * 0.25))
            self.log(f"Opening {p} ({size_mb:.1f} MB)")
            t0 = time.perf_counter()
            mesh, _ = load_model(p, log=self.log, with_stats=False, keep=keep)
            if not len(mesh.faces):
                # Refused before anything is replaced: the model on screen stays.
                raise ServiceError(f"{os.path.basename(p)} contains no triangles, so there is nothing to open. "
                                   "It may be a point cloud or an empty export: export it again as a mesh "
                                   "(STL, OBJ, GLB or 3MF).")
            corner_uv = mesh.metadata.pop("corner_uv", None)
            face_rgb = mesh.metadata.pop("face_rgb", None)
            self.file_path = p
            self._states.clear()
            self._redo.clear()
            self.history.clear()
            self.materials.clear()
            self._drop_caches()
            # The previous model's park folder describes a model no longer held.
            self._park_reset()
            if self.store:
                self.store.set_source(p)
            mesh, corner_uv = self._detect_and_bind_textures(p, mesh, corner_uv)
            self.original = mesh.copy()
            self._original_uv = corner_uv
            self._original_maps = dict(self.materials.maps)
            self._original_rgb = face_rgb
            res = self._commit(mesh, "load", guard=False, uv=corner_uv, rgb=face_rgb)
            # A single-piece file is kept exactly as it was read, so the copy kept for
            # Revert and the first state are the same arrays; hold them once.
            self._share_origin()
            self._paint_from_file(res)
            elapsed = time.perf_counter() - t0
            self.progress(state="done", operation="load", label=f"Loaded {os.path.basename(p)}",
                          elapsed=round(elapsed, 2))
            self.log(f"Ready in {elapsed:.2f}s total", "ok")
            return res

    def load_demo(self) -> dict:
        """Load the built-in test object."""
        with self.lock:
            self.progress(state="start", operation="load", label="Loading the demo model",
                          faces=0, eta=1.0, eta_text="a moment")
            t0 = time.perf_counter()
            mesh = build_demo_mesh()
            self.file_path = DEMO_NAME
            self.original = mesh.copy()
            self._original_uv = None
            self._original_rgb = None
            self._states.clear()
            self._redo.clear()
            self.history.clear()
            self.materials.clear()
            self._drop_caches()
            self._park_reset()
            # The previous file's texture set must not be what Revert puts back on the
            # demo, and holding it would keep its images in memory for nothing.
            self._original_maps = dict(self.materials.maps)
            if self.store:
                self.store.set_source(DEMO_NAME)
            self.log("Loaded the built-in demo model: a sphere with a hole, "
                     "flipped faces and a loose second piece. Try Repair on it.", "ok")
            res = self._commit(mesh, "load", guard=False, rgb=None)
            self._share_origin()
            self.progress(state="done", operation="load", label="Loaded the demo model",
                          elapsed=round(time.perf_counter() - t0, 2))
            res["is_demo"] = True
            return res

    def clear(self) -> dict:
        """Drop the loaded model and return to an empty workspace.

        Undo history, the autosave snapshot and the texture set all go with it:
        after this the service is in the same state as a freshly started app.
        """
        with self.lock:
            had_model = bool(self._states) or self.file_path is not None
            name = os.path.basename(self.file_path) if self.file_path else None
            self.file_path = None
            self.original = None
            self._original_uv = None
            self._original_rgb = None
            self._original_maps = None
            self._states.clear()
            self._redo.clear()
            self.history.clear()
            self._next_id = 1
            self.materials.clear()
            # The display copy alone held about 500 MB of a 1.3 M-face model after a
            # close, because it still pointed at the last mesh and its caches.
            self._drop_caches()
            # Its undo files and display copies on disk go too.
            self._park_reset()
            if self.store:
                # The snapshots describe a model we no longer hold; keeping them would
                # offer a stale recovery on the next start.
                self.store.reset()
            if had_model:
                self.log(f"Closed {name or 'the model'} — workspace is empty", "ok")
            return {"success": True, "cleared": had_model, "closed_file": name}

    def analyze(self) -> dict:
        with self.lock:
            st = self._require()
            with self._timer("Re-analysing"):
                st.analysis = analyze_mesh(st.mesh, self.file_path or "")
            self._trim_history()
            return {"success": True, "state_id": st.id, "analysis": st.analysis, "stats": st.analysis["stats"]}

    def repair(self, strict_watertight=True, force=False, voxel_pitch=0.0, max_passes=3) -> dict:
        """`voxel_pitch`: cube size of the last-resort rebuild, in the model's units (0: chosen for it)."""
        with self.lock:
            st = self._require()
            strict = V.boolean(strict_watertight, True)
            pitch = V.number(voxel_pitch, "voxel_pitch", 0.0, 50.0, 0.0)
            passes = int(V.number(max_passes, "max_passes", 1, 10, 3))
            stats = (st.analysis or {}).get("stats") or {}
            defects = int(stats.get("boundary_edges") or 0) + int(stats.get("nonmanifold_edges") or 0)
            with self._job("repair", "Repairing mesh",
                           eta=estimate_repair(len(st.mesh.faces), defects, R.HAS_PYMESHLAB)):
                repaired, report = repair_mesh(st.mesh, strict_watertight=strict, voxel_pitch=pitch,
                                               max_passes=passes, log=self.log)
            for f in report["fixes"]:
                self.log(f"{f['stage']}: {f['description']}", "ok")
            if not report["fixes"]:
                self.log("Nothing needed changing")
            res = self._commit(repaired, "repair", {"fixes": report["fixes"], "changes": report["changes"],
                                                    "passes": report["passes"]}, force=V.boolean(force))
            res["report"] = report
            return res

    def fix_slivers(self, min_angle_deg=1.0, force=False) -> dict:
        with self.lock:
            st = self._require()
            ang = V.number(min_angle_deg, "min_angle_deg", 0.05, 15.0, 1.0)
            with self._job("fix_slivers", "Fixing sliver triangles"):
                cleaned, info = fix_slivers(st.mesh, min_angle_deg=ang, log=self.log)
            self.log(f"Slivers {info['before']} → {info['after']} (collapsed {info['collapsed']}, flipped {info['flipped']})", "ok")
            res = self._commit(cleaned, "fix_slivers", info, force=V.boolean(force))
            res["info"] = info
            return res

    def simplify(self, keep_fraction=0.5, force=False, rebake=False) -> dict:
        with self.lock:
            st = self._require()
            keep = V.number(keep_fraction, "keep_fraction", 0.01, 0.99, 0.5)
            with self._job("simplify", f"Decimating to {int(keep * 100)}% of faces"):
                reduced, info = reduce_mesh(st.mesh, target_factor=keep)
            if not info.get("final_faces"):
                # Too few faces to reduce (a handful): nothing was done, so nothing is a new step.
                raise ServiceError("This model has too few faces to simplify any further.")
            info["deviation"] = deviation(st.mesh, reduced)
            self.log(f"{info['initial_faces']:,} → {info['final_faces']:,} faces ({info['method_used']}); "
                     f"deviation max {info['deviation']['max_mm']} mm", "ok")
            # Decimation is an explicit request to drop geometry, so the regression guard is
            # advisory here: we warn if new problems appeared instead of refusing the result.
            before = st.analysis
            baked = self._rebake(st, reduced) if V.boolean(rebake, False) else None
            if baked:
                info["rebake"] = baked[1]
                res = self._commit(reduced, "simplify", info, guard=False, uv=baked[0])
            else:
                res = self._commit(reduced, "simplify", info, guard=False)
            bc = sum(1 for i in before["issues"] if i["severity"] == "critical")
            ac = sum(1 for i in res["analysis"]["issues"] if i["severity"] == "critical")
            if ac > bc:
                self.log(f"Simplify introduced {ac - bc} new critical problem type(s) — run Repair, or undo (Ctrl+Z)", "warn")
                res["warning"] = "Simplify introduced new problems; run Repair or undo."
            res["info"] = info
            return res

    def retopo(self, target_faces, method="quadriflow", preserve_sharp=True, adaptive=True, rebake=False) -> dict:
        """Smart retopology / aggressive reduction to an absolute face count."""
        with self.lock:
            st = self._require()
            current = st.analysis["stats"]["face_count"]
            target = int(V.number(target_faces, "target_faces", 20, max(20, current), 1000))
            meth = V.choice(method, "method", ("quadriflow", "isotropic", "quadric"), "quadriflow")
            unavailable = missing_engine_message(meth)
            if unavailable:
                raise ServiceError(unavailable)
            verb = {"quadriflow": "Smart retopology", "quadric": "Decimating", "isotropic": "Uniform remeshing"}[meth]
            typical, at_most = estimate_retopo(meth, current, target)
            with self._job("retopo", f"{verb} to {target:,} faces", eta=typical,
                           eta_text=describe_estimate(typical, at_most)):
                out, info = retopologize(st.mesh, target, method=meth, preserve_sharp=V.boolean(preserve_sharp, True),
                                         adaptive=V.boolean(adaptive, True), log=self.log)
            if info["method_used"] == "none":
                raise ServiceError(info.get("reason", "Retopology made no change."))
            dev = info["deviation"]
            self.log(f"{info['initial_faces']:,} → {info['final_faces']:,} faces ({info['method_used']}); "
                     f"surface deviation max {dev['max_mm']} mm ({dev['relative_pct']}% of size), mean {dev['mean_mm']} mm",
                     "ok" if dev["relative_pct"] < 2 else "warn")
            if dev.get("lost_pct", 0) >= LOST_DETAIL_PCT and dev.get("lost_pct", 0) >= dev.get("strayed_pct", 0):
                self.log(f"Detail was lost: parts of the original are up to {dev['lost_max_mm']} mm from the new "
                         "surface. Thin parts such as fingers, claws or edges may have melted away. Undo (Ctrl+Z) "
                         "and try a higher face count.", "warn")
            baked = self._rebake(st, out) if V.boolean(rebake, False) else None
            if baked:
                info["rebake"] = baked[1]
                res = self._commit(out, "retopo", info, guard=False, uv=baked[0])
            else:
                res = self._commit(out, "retopo", info, guard=False)
            res["info"] = info
            return res

    def remove_shells(self, indices) -> dict:
        with self.lock:
            st = self._require()
            if not st.shells:
                raise ServiceError("Model has a single shell.")
            drop = V.index_list(indices, "indices", len(st.shells))
            kept = [i for i in range(len(st.shells)) if i not in drop]
            if not kept:
                raise ServiceError("Cannot remove every shell.")
            keep = st.shells.pieces(kept)
            removed = sum(st.shells.counts[i] for i in drop)
            self.log(f"Removing {len(drop)} shell(s), {removed:,} faces")
            mesh = trimesh.util.concatenate(keep) if len(keep) > 1 else keep[0].copy()
            detail = {"removed": drop, "faces_removed": removed}
            # The faces kept are whole runs of the old ones, in order, so texture, colours
            # and paint are a selection of rows, not a projection onto the old surface
            # (22 s down to 1 s on 330,000 textured faces).
            total = len(st.mesh.faces)
            rows = np.concatenate([st.shells.rows(i) for i in kept])
            odd = any(x is not None and len(x) != total for x in (st.uv, st.rgb))
            if st.shells._fixed or len(rows) != len(mesh.faces) or odd:
                return self._commit(mesh, "remove_shells", detail, guard=False)
            uv = np.ascontiguousarray(st.uv[rows]) if st.uv is not None and len(st.uv) == total else None
            rgb = np.ascontiguousarray(st.rgb[rows]) if st.rgb is not None and len(st.rgb) == total else None
            paint = None
            if st.paint is not None:
                paint = dict(st.paint)
                for key in self.PAINT_LAYERS:
                    if key in paint and paint[key] is not None and len(paint[key]) == total:
                        paint[key] = np.ascontiguousarray(np.asarray(paint[key])[rows])
            return self._commit(mesh, "remove_shells", detail, guard=False, uv=uv, rgb=rgb, paint=paint)

    # ------------------------------------------------------------------ working on chosen pieces
    #
    # A model made of separate pieces is usually a model that needs different things
    # done to different parts of it: the figure kept and the base thinned, two halves
    # fused into one solid, an arm moved clear of the body before printing. These all
    # take the same shape — take the pieces apart, do something to the chosen ones,
    # put them back — so they share one helper and differ only in that middle step.

    def _chosen(self, indices, what: str):
        """
        (state, sorted chosen indices, the indices of the rest) — or a refusal that
        names the reason. The rest are numbers, not pieces: only a merge needs them
        built, and building every piece to move one would be work for nothing.
        """
        st = self._require()
        if not st.shells:
            raise ServiceError(f"This model is a single piece, so there is nothing to {what}.")
        picked = sorted(set(V.index_list(indices, "indices", len(st.shells))))
        if not picked:
            raise ServiceError(f"No pieces were selected to {what}.")
        chosen = set(picked)
        others = [i for i in range(len(st.shells)) if i not in chosen]
        return st, picked, others

    def _piece_vertices(self, st, picked):
        """
        Which vertices belong to the chosen pieces.

        The mesh is the pieces concatenated in order, so each one owns a contiguous
        run of faces; and because a piece is a connected component, no vertex is
        shared with another. That makes a straight translation safe to apply in
        place — which matters, because doing it in place is what lets the texture
        coordinates come through untouched instead of being re-projected onto
        geometry that has just moved.
        """
        rows = np.concatenate([st.shells.rows(i) for i in picked]) if picked else np.zeros(0, np.int64)
        return np.unique(np.asarray(st.mesh.faces, np.int64)[rows])

    def move_pieces(self, indices, offset) -> dict:
        """Shift the chosen pieces bodily. Geometry moves; nothing else changes."""
        with self.lock:
            st, picked, _ = self._chosen(indices, "move")
            shift = np.asarray([V.number(v, "offset", -1e6, 1e6, 0.0) for v in list(offset)[:3]], float)
            if shift.shape != (3,):
                raise ServiceError("A move needs three numbers: x, y and z.")
            if np.allclose(shift, 0):
                return {"success": True, "unchanged": True, "state_id": st.id}

            mesh = st.mesh.copy()
            vertices = self._piece_vertices(st, picked)
            mesh.vertices[vertices] += shift
            self.log(f"Moved {len(picked)} piece(s) by "
                     f"({shift[0]:.2f}, {shift[1]:.2f}, {shift[2]:.2f}) mm")
            # Topology, face order and vertex count are all untouched, so the UV
            # channel belongs to this mesh exactly as it stands.
            return self._commit(mesh, "move_pieces",
                                {"moved": picked, "offset": [round(float(v), 4) for v in shift]},
                                guard=False, uv=st.uv)

    def set_size(self, longest_mm) -> dict:
        """
        Scale the whole model evenly so its longest side measures `longest_mm`.

        For a file made in metres or inches, which arrives a fraction of a millimetre
        tall. Only the size changes: faces, their order, colours and texture
        coordinates are exactly what they were.
        """
        with self.lock:
            st = self._require()
            target = float(V.number(longest_mm, "longest_mm", 0.0, 100000.0, 0.0))
            if target <= 0:
                raise ServiceError("Type the size the model should be, in millimetres, along its longest side.")
            size = float(np.asarray(st.mesh.extents, float).max())
            if size <= 0:
                raise ServiceError("This model has no size to scale from.")
            factor = target / size
            if abs(factor - 1.0) < 1e-6:
                return {"success": True, "unchanged": True, "state_id": st.id,
                        "reason": f"The model already measures {target:g} mm."}
            mesh = st.mesh.copy()
            mesh.apply_scale(factor)
            self.log(f"Model scaled {factor:.6g}x: longest side {size:.4g} mm → {target:g} mm")
            return self._commit(mesh, "set_size",
                                {"factor": round(factor, 6), "longest_mm": round(target, 4)},
                                guard=False, uv=st.uv)

    def scale_info(self) -> dict:
        """
        The model's size now, whether it looks like millimetres, and the fixes that would
        make it a printable size. Changes nothing.
        """
        with self.lock:
            st = self._require()
            extents = [round(float(v), 4) for v in np.asarray(st.mesh.extents, float)]
            largest = max(extents) if extents else 0.0
            return {
                "success": True,
                "dimensions_mm": extents,
                "largest_mm": round(largest, 4),
                "looks_wrong": UNITS.looks_wrong(largest),
                "suggestions": UNITS.suggestions(largest),
                "fixes": [{"key": k, "label": label, "factor": f} for k, label, f in UNITS.FIXES],
            }

    def fix_scale(self, fix: str = "", factor: float = 0.0) -> dict:
        """
        Put right a model that came in using the wrong units.

        `fix` is one of the keys in engine/units.py FIXES ("cm", "m", "in", and
        "mm-from-cm"... for one that came in too large); otherwise `factor` scales by
        any amount from 0.0001 to 10000. The whole model scales evenly about the origin,
        as with set_size: faces, their order, colours and texture coordinates stay
        exactly as they were, and Undo puts it back.
        """
        with self.lock:
            st = self._require()
            key = str(fix or "").strip()
            if key:
                if key not in UNITS.FIX_FACTORS:
                    raise ServiceError("That scale fix is not one Meshwright knows. Choose one from the list.")
                scale = UNITS.FIX_FACTORS[key]
            else:
                scale = float(V.number(factor, "factor", 0.0, 10000.0, 0.0))
                if scale < 0.0001:
                    raise ServiceError("Type how many times larger the model should be, for example 10 "
                                       "(or 0.1 to make it ten times smaller).")
            if abs(scale - 1.0) < 1e-9:
                return {"success": True, "unchanged": True, "state_id": st.id,
                        "reason": "A scale of 1 leaves the model as it is."}
            before = float(np.asarray(st.mesh.extents, float).max())
            after = before * scale
            if after > 100000.0 or after < 0.001:
                raise ServiceError(f"That would make the model {after:.4g} mm along its longest side, "
                                   "which no printer can make. Check the unit you chose.")
            mesh = st.mesh.copy()
            mesh.apply_scale(scale)
            how = UNITS.describe_factor(scale)
            self.log(f"Scale fixed {how}: longest side {before:.4g} mm → {after:.4g} mm")
            return self._commit(mesh, "fix_scale",
                                {"factor": round(scale, 8), "fix": key or None,
                                 "longest_mm_before": round(before, 4), "longest_mm": round(after, 4)},
                                guard=False, uv=st.uv)

    def merge_pieces(self, indices) -> dict:
        """
        Fuse the chosen pieces into one solid where they touch.

        A boolean union, not a concatenation: two halves that overlap come out as a
        single watertight body a slicer can fill. Pieces that do not touch cannot be
        fused by any amount of arithmetic, and the result says so rather than
        implying a join that is not there.
        """
        with self.lock:
            st, picked, others = self._chosen(indices, "merge")
            if len(picked) < 2:
                raise ServiceError("Merging needs at least two pieces.")
            parts = [p.copy() for p in st.shells.pieces(picked)]
            others = st.shells.pieces(others)
            before = sum(len(p.faces) for p in parts)
            with self._job("merge_pieces", f"Merging {len(picked)} pieces", faces=before):
                try:
                    fused = trimesh.boolean.union(parts)
                except Exception as exc:
                    raise ServiceError(
                        "These pieces could not be fused — a boolean union needs each of them to "
                        f"be a closed solid. Repair the model first, then try again. ({exc})")
            if fused is None or not len(fused.faces):
                raise ServiceError("Merging produced nothing; the pieces may not be closed solids.")
            try:
                bodies = int(fused.body_count)
            except Exception:
                bodies = 1
            if bodies > 1:
                self.log(f"{len(picked)} pieces are now one object, but {bodies} of them do not "
                         "touch, so they remain separate bodies", "warn")
            else:
                self.log(f"{len(picked)} pieces fused into one solid", "ok")
            mesh = trimesh.util.concatenate([fused] + others) if others else fused
            return self._commit(mesh, "merge_pieces",
                                {"merged": picked, "bodies_after": bodies,
                                 "faces_before": before, "faces_after": int(len(fused.faces))},
                                guard=False)

    def weld_pieces(self, indices, target: int = -1, mode: str = "bridge", diameter_mm: float = 0.0,
                    spots: int = 1, nozzle_mm: float = 0.0) -> dict:
        """
        Attach loose pieces to the piece they belong to with a small weld, like a spot
        of hot glue: a short solid tube from each detail to the target at the place
        they come closest, slightly thicker than the printer can print.

        `target` is the piece the others are attached to (default: the biggest one
        chosen). `mode` "bridge" leaves each detail where it is; "move" first slides it
        up against the target. `diameter_mm` 0 takes 1.5 times the printable minimum
        for `nozzle_mm` (0.4 mm when not given): 1.2 mm. `spots` 1 to 3 welds per
        detail. The weld takes its texture and colours from the faces it joins, and
        everything else on the model stays exactly as it was. One Undo takes it back.
        """
        from engine import weld as W

        with self.lock:
            st, picked, _ = self._chosen(indices, "weld")
            if len(picked) < 2:
                raise ServiceError("Welding needs two pieces: select the loose detail and the piece it "
                                   "belongs to, then press Weld selected.")
            counts = st.shells.counts
            summary = self._shell_summary(st)
            try:
                asked = int(target)
            except (TypeError, ValueError):
                asked = -1

            def bigness(i):
                # The largest box round it, then the most triangles: a flat slab of
                # twelve triangles is bigger than a finely meshed pin (the window agrees).
                return float(np.prod(summary[i]["size_mm"])), counts[i], -i
            into = asked if asked in picked else max(picked, key=bigness)
            mode = V.choice(mode, "mode", ("bridge", "move"), "bridge")
            nozzle = float(V.number(nozzle_mm, "nozzle_mm", 0.0, 2.0, 0.0)) or 0.4
            floor = W.min_diameter(nozzle)
            diameter = float(V.number(diameter_mm, "diameter_mm", 0.0, 20.0, 0.0)) or W.default_diameter(nozzle)
            if diameter < floor - 1e-9:
                raise ServiceError(f"A weld thinner than {floor:g} mm would not print with a {nozzle:g} mm "
                                   f"nozzle, so it would not hold. Choose {floor:g} mm or more.")
            spots = int(V.number(spots, "spots", 1, W.MAX_SPOTS, 1))
            details = [i for i in picked if i != into]

            # Thin details: attached is not the same as printable, and the person should know.
            notes = []
            for d in details:
                piece = st.shells.pieces([d])[0]
                area = float(piece.area)
                if piece.is_watertight and area > 0:
                    thick = 2.0 * abs(float(piece.volume)) / area
                    if thick < nozzle:
                        notes.append(f"Piece {d + 1} is only about {thick:.2g} mm thick, thinner than a "
                                     f"{nozzle:g} mm nozzle can print. It is attached now, but it may still "
                                     "not come out: Thicken thin walls in the Wall thickness card can help.")

            mesh, uv = st.mesh, st.uv
            labels = np.empty(len(mesh.faces), np.int32)
            for i in range(len(st.shells)):
                labels[st.shells.rows(i)] = i
            values = {}
            if st.rgb is not None and len(st.rgb) == len(mesh.faces):
                values["rgb"] = st.rgb
            layers = self._layers(st.paint)
            if layers is not None:
                values["paint"] = layers

            welded = []
            with self._job("weld_pieces", f"Welding {len(details)} piece(s) to piece {into + 1}",
                           faces=len(mesh.faces)):
                for d in details:
                    try:
                        out = W.weld(mesh, np.flatnonzero(labels == into), np.flatnonzero(labels == d),
                                     mode=mode, diameter_mm=diameter, spots=spots, corner_uv=uv,
                                     face_values=values or None, min_mm=floor)
                    except W.WeldError as why:
                        raise ServiceError(f"Piece {d + 1} could not be welded: {why} "
                                           "Nothing was changed.")
                    mesh, uv = out["mesh"], out["corner_uv"]
                    values = out["face_values"] or {}
                    added = len(mesh.faces) - len(out["kept"])
                    labels = np.concatenate([labels[out["kept"]], np.full(added, into, np.int32)])
                    labels[labels == d] = into
                    welded.append({"piece": d, **out["info"]})

                paint = None
                if "paint" in values and st.paint is not None:
                    paint = dict(st.paint)
                    present = [key for key in self.PAINT_LAYERS if key in st.paint]
                    for column, key in enumerate(present):
                        paint[key] = np.ascontiguousarray(values["paint"][:, column])

                for entry in welded:
                    made = entry.get("spots") or []
                    widths = ", ".join(f"{s['width_mm']:.2g} mm wide and {s['length_mm']:.2g} mm long"
                                       for s in made)
                    moved = f", moved {entry['moved_mm']:.2g} mm closer first" if entry.get("moved_mm") else ""
                    self.log(f"Piece {entry['piece'] + 1} welded to piece {into + 1} with {len(made)} weld"
                             f"{'' if len(made) == 1 else 's'} ({widths}){moved}", "ok")
                    for reason in entry.get("skipped") or []:
                        self.log(reason, "info")
                for note in notes:
                    self.log(note, "warn")
                # Inside the job: on a big model, checking the welded result takes far
                # longer than the weld, and the progress shown should last until it is done.
                res = self._commit(mesh, "weld_pieces",
                                   {"welded": details, "into": into, "mode": mode,
                                    "diameter_mm": round(diameter, 3), "spots": spots},
                                   guard=False, uv=uv, rgb=values.get("rgb"), paint=paint)
            res["weld"] = {"into": into, "pieces": welded, "diameter_mm": round(diameter, 3),
                           "nozzle_mm": nozzle, "notes": notes}
            return res

    def optimize_pieces(self, indices, keep_fraction: float = 0.5) -> dict:
        """Reduce only the chosen pieces, leaving the rest at full detail."""
        with self.lock:
            st, picked, _ = self._chosen(indices, "reduce")
            keep = V.number(keep_fraction, "keep_fraction", 0.01, 0.99, 0.5)
            before = sum(st.shells.counts[i] for i in picked)
            with self._job("simplify", f"Simplifying {len(picked)} piece(s)", faces=before):
                rebuilt, after = [], 0
                for index, shell in enumerate(st.shells):
                    if index not in set(picked):
                        rebuilt.append(shell)
                        continue
                    reduced, _info = reduce_mesh(shell.copy(), target_factor=keep, log=self.log)
                    rebuilt.append(reduced)
                    after += len(reduced.faces)
            mesh = trimesh.util.concatenate(rebuilt) if len(rebuilt) > 1 else rebuilt[0]
            self.log(f"{before:,} → {after:,} faces across {len(picked)} piece(s); "
                     "the rest of the model is untouched", "ok")
            res = self._commit(mesh, "optimize_pieces",
                               {"pieces": picked, "faces_before": before, "faces_after": after},
                               guard=False)
            res["info"] = {"pieces": len(picked), "faces_before": before, "faces_after": after}
            return res

    def isolate_pieces(self, indices) -> dict:
        """Keep only the chosen pieces — the inverse of removing them."""
        with self.lock:
            st, picked, _ = self._chosen(indices, "isolate")
            if len(picked) == len(st.shells):
                return {"success": True, "unchanged": True, "state_id": st.id}
            dropped = [i for i in range(len(st.shells)) if i not in set(picked)]
            return self.remove_shells(dropped)

    # ------------------------------------------------------------------ cutting
    def _cut_plane(self, st, normal, offset_mm):
        """
        The plane of a cut: its unit normal (model space, Z up) and a point on it,
        `offset_mm` along the normal from the model's lowest point that way. Returns
        (normal, origin, offset, length along the normal).
        """
        from engine import cut as CUT

        try:
            n = CUT._unit(normal if normal is not None else (0, 0, 1))
        except CUT.CutError as why:
            raise ServiceError(str(why))
        along = np.asarray(st.mesh.vertices, dtype=np.float64) @ n
        lo, hi = float(along.min()), float(along.max())
        length = hi - lo
        offset = float(V.number(offset_mm, "offset_mm", 0.0, length, length / 2))
        return n, n * (lo + offset), offset, length

    def cut_preview(self, normal=(0, 0, 1), offset_mm=None) -> dict:
        """
        Where a cut would go, without cutting: the plane, how far the model reaches
        along its normal, and the area of the cut face (the contact area, for a flat
        bottom). Quick enough to ask while the plane is dragged.
        """
        from engine import cut as CUT

        with self.lock:
            st = self._require()
            n, origin, offset, length = self._cut_plane(st, normal, offset_mm)
            area = CUT.section_area(st.mesh.vertices, st.mesh.faces, origin, n)
            return {"success": True, "normal": [round(float(v), 6) for v in n],
                    "origin": [float(v) for v in origin], "offset_mm": round(offset, 4),
                    "length_mm": round(length, 4), "area_mm2": round(area, 3)}

    def cut_plane(self, normal=(0, 0, 1), offset_mm=None, keep: str = "both", gap_mm=None,
                  connectors=None, labels=None, at=None) -> dict:
        """
        Cut the model in two with a flat plane and close both cuts, so each part is a
        solid of its own (engine/cut.py). The plane faces `normal` (model space, Z up;
        default straight up) and lies `offset_mm` along it from the model's lowest
        point that way (default halfway). `keep`: "both" parts, the upper one moved
        `gap_mm` (default 5 mm, at least 1) along the normal so they are separate
        pieces; or only the part "above" or "below". Every face the plane misses keeps
        its texture, colour and filament exactly; the cut faces take the commonest of
        the faces around them. One Undo takes it back.

        `connectors` (both parts kept): {"kind": "pin", "dowel", "snap" (pins with a ridge that
        click into grooved holes) or "ball" (a ball joint that turns: one limb only), "diameter_mm" (0:
        worked out from the cut face), "depth_mm" (0: worked out), "clearance_mm" (per
        side; default by the printer's kind), "count" (2: a smaller key pin as well)}.
        The wall round each is the printer's (Print check): a pin is refused where there
        is less (engine/connectors.py).

        `labels` (both parts kept): {"text": "" (the next letter: A, then B...) or up to 8
        characters, "height_mm" (0: the largest that fits), "scale_unit"}, engraved the
        same in both cut faces, clear of the pins (engine/labels.py).

        `at` (a point, model space): cut only where the plane crosses the model nearest
        it (one arm, not the body and the other arm too); each part goes with the side
        of the cut it is joined to.
        """
        from engine import cut as CUT

        with self.lock:
            st = self._require()
            n, origin, offset, length = self._cut_plane(st, normal, offset_mm)
            near = self._point(at, "at")
            keep = V.choice(keep, "keep", CUT.KEEPS, "both")
            gap = float(V.number(gap_mm, "gap_mm", 1.0, 200.0, CUT.GAP_MM))
            if not 0.0 < offset < length:
                raise ServiceError(f"The cut must pass through the model: choose a place between 0 and "
                                   f"{length:.4g} mm along it.")
            spec = self._connector_spec(connectors)
            if spec and keep != "both":
                raise ServiceError("Pins, dowels and joints join two parts: choose Keep both parts to add them.")
            label = self._label_spec(labels)
            if label and keep != "both":
                raise ServiceError("Labels mark the two faces that go together: choose Keep both parts to add them.")
            detail = {"offset_mm": round(offset, 4), **({"at": [round(float(v), 4) for v in near]}
                                                        if near is not None else {})}
            return self._cut(st, n, origin, keep, gap, "cut_plane", detail, connectors=spec, labels=label,
                             near=near)

    @staticmethod
    def _point(value, name):
        """A point [x, y, z] as given, checked; None for none."""
        if value is None or (isinstance(value, (list, tuple)) and not len(value)):
            return None
        try:
            point = np.asarray(value, dtype=np.float64).reshape(3)
        except (TypeError, ValueError):
            raise ServiceError(f"{name} needs to be a point: three numbers, x, y and z.")
        if not np.isfinite(point).all():
            raise ServiceError(f"{name} needs to be a point: three numbers, x, y and z.")
        return point

    def _letters_used(self) -> set:
        """The labels already cut into the model as it stands (Undo gives a letter back)."""
        alive = {state.id for state in self._states}
        used = set(self.current.letters) if self.current is not None else set()
        # A session brought back from its recovery copy has the history, not the steps' letters.
        for entry in self.history:
            if entry.get("state_id") in alive:
                used.update(entry.get("labels") or ())
        return used

    def _label_spec(self, labels, count: int = 1, printer_id: str = ""):
        """
        What labels a cut is asked for, checked: the texts for `count` cuts in turn (the
        next free letters when none is typed), sizes in mm; None for no labels. `printer_id`: whose
        smallest readable letter; empty for the one last used with this model.
        """
        from engine import labels as LB
        from engine import printers as P
        from engine import text_mesh as TM

        if not labels:
            return None
        if labels is True:
            labels = {}
        if not isinstance(labels, dict):
            raise ServiceError("Labels need a text, or none for the next letter.")
        profile = P.profile(printer_id=printer_id or getattr(self, "_panel_printer", "") or "")
        least = LB.MIN_HEIGHT_MM.get(profile["technology"], 5.0)
        try:
            height = float(labels.get("height_mm") or 0.0)
        except (TypeError, ValueError):
            raise ServiceError("Type the letter size in millimetres, or leave it on Auto.")
        if not np.isfinite(height) or height < 0 or height > LB.MAX_HEIGHT_MM or (height and height < least):
            raise ServiceError(f"Choose letters from {least:g} to {LB.MAX_HEIGHT_MM:g} mm tall for the "
                               f"{profile['name']}, or leave the size on Auto: smaller ones do not print clearly.")
        typed = str(labels.get("text") or "").strip()
        try:
            if typed:
                texts = [TM.clean(typed)] if count == 1 else [TM.clean(f"{typed}{k + 1}") for k in range(count)]
            else:
                used, texts, k = self._letters_used(), [], 0
                while len(texts) < count:
                    if LB.letter(k) not in used:
                        texts.append(LB.letter(k))
                    k += 1
        except TM.TextError as why:
            raise ServiceError(str(why))
        return {"texts": texts, "height": height, "technology": profile["technology"],
                "unit": self._unit_mm(labels.get("scale_unit")),
                "wall": round(max(1.0, float(profile["min_feature_mm"]) * 3), 3)}

    def _connector_spec(self, connectors):
        """What the cut is asked to add across it, checked, in millimetres (`unit`: mm in one unit of
        the model, from scale_unit); None for nothing. With no clearance typed it is the one kept for
        this joint on the chosen printer (the fit test strip), or the usual."""
        from engine import connectors as CON
        from engine import my_printers
        from engine import printers as P

        if not connectors:
            return None
        if not isinstance(connectors, dict):
            raise ServiceError("Joins need a kind: pin, dowel, snap or ball.")
        kind = str(connectors.get("kind") or "none").lower()
        if kind in ("none", "off", ""):
            return None
        kind = V.choice(kind, "kind", CON.KINDS, "pin")
        printer = str(connectors.get("printer_id") or getattr(self, "_panel_printer", "") or "")[:120]
        profile = P.profile(printer_id=printer)
        kept = my_printers.joint_clearance(printer, kind) if printer else None
        usual = CON.CLEARANCE_MM.get(profile["technology"], 0.2) if kept is None else kept
        unit = self._unit_mm(connectors.get("scale_unit"))
        clearance = V.number(connectors.get("clearance_mm"), "clearance_mm", 0.0, 1.0, usual)
        return {"kind": kind,
                "diameter": V.number(connectors.get("diameter_mm"), "diameter_mm", 0.0, CON.MAX_DIAMETER_MM, 0.0),
                "depth": V.number(connectors.get("depth_mm"), "depth_mm", 0.0, 100.0, 0.0),
                "clearance": float(clearance),
                # Three of the printer's finest lines round a hole, and never under 1 mm.
                "wall": round(max(1.0, float(profile["min_feature_mm"]) * 3), 3),
                "count": int(V.number(connectors.get("count"), "count", 1, 2, 2)),
                "technology": profile["technology"], "unit": unit,
                "printer": profile["name"]}

    def cut_flat_bottom(self, height_mm=None) -> dict:
        """
        Cut the bottom off flat, `height_mm` above the model's lowest point (default
        1 mm), so it stands on a flat face. The part below is dropped. Returns the area
        the model now stands on (`cut.area_mm2`). One Undo takes it back.
        """
        with self.lock:
            st = self._require()
            height = 1.0 if height_mm is None else height_mm
            n, origin, offset, length = self._cut_plane(st, (0, 0, 1), height)
            if not 0.0 < offset < length:
                raise ServiceError(f"Choose a height between 0 and {length:.4g} mm: the cut must pass "
                                   "through the model.")
            return self._cut(st, n, origin, "above", 0.0, "cut_flat_bottom", {"height_mm": round(offset, 4)})

    def check_base(self, scale_unit: str = "mm") -> dict:
        """
        How the model stands on the plate as it is (engine/base.py): the area its first
        layer prints, whether that is enough to hold it, and the least flat cut off the
        bottom that would be (`flatten_mm`, in mm; Cut's flat bottom makes it). A flat base
        that is tilted says `tilt_deg`, and `level_matrix` when a small turn (rotate) sets
        it down instead. `base` is None, with `why`, when the size is plainly wrong.
        Changes nothing.
        """
        from engine import base as BASE
        from engine import units as UNITS

        with self.lock:
            st = self._require()
            mm = self._unit_mm(scale_unit)
            largest = float(np.asarray(st.mesh.extents, float).max()) * mm
            if UNITS.looks_wrong(largest):
                return {"success": True, "base": None, "state_id": st.id,
                        "why": f"Not measured: at {largest:.3g} mm on its longest side the size is probably wrong. "
                               "Put the size right first."}
            try:
                base = BASE.measure(st.mesh, mm, groups=self._parts(st)[0])
            except ValueError as why:
                raise ServiceError(str(why))
            base["words"] = BASE.words(base)
            return {"success": True, "base": base, "state_id": st.id}

    def _cuts(self, st, planes, keep, gap, connectors=None, labels=None, names=None):
        """
        The model cut by each of `planes` ((normal, origin), in turn; or (normal, origin,
        near, connectors) for a cut through one place with its own join), with its texture
        coordinates, colours and filaments carried through every cut. Returns
        (vertices, faces, corner uv, rgb, paint, the last cut's info, faces cut in all).
        `labels` (from `_label_spec`, one text per plane): each cut labelled, clear of
        the cuts still to come; the last info then has "all_labels", every cut's.
        The last info also has "all_connectors", what each cut's join made (None where
        none), and, where any cut went through one place, "part_of": one part number per
        face (0 the body, then one per limb cut off), so parts that touch are not grouped.
        """
        from engine import cut as CUT

        mesh = st.mesh
        values = {}
        if st.rgb is not None and len(st.rgb) == len(mesh.faces):
            values["rgb"] = st.rgb
        layers = self._layers(st.paint)
        if layers is not None:
            values["paint"] = layers
        vertices, faces, uv = mesh.vertices, mesh.faces, st.uv
        info, cut_faces, all_labels, all_connectors = None, 0, [], []
        part_of = None                                 # with cuts through one place: each face's part
        known = st.part_of if st.part_of is not None and len(st.part_of) == len(faces) else None
        first_new = None
        balls, tilts = any(len(p) > 3 and p[3] and p[3]["kind"] == "posable" for p in planes), []
        for k, plane in enumerate(planes):
            n, origin = plane[0], plane[1]
            near = plane[2] if len(plane) > 2 else None
            joins = plane[3] if len(plane) > 3 else connectors
            label = None
            if labels:
                label = {key: labels[key] for key in ("height", "technology", "unit", "wall")}
                label.update(text=labels["texts"][k], lines=planes[k + 1:])
            try:
                if near is not None and part_of is None:
                    part_of = known.copy() if known is not None else np.zeros(len(faces), dtype=np.int64)
                    first_new = int(part_of.max()) + 1
                # Parts this call has already cut off stay put and are not cut again.
                fixed = (part_of >= first_new) if near is not None else None
                ball = joins if joins and joins["kind"] == "posable" else None       # made on the flat cut, below
                out = CUT.cut(vertices, faces, origin, n, keep=keep, gap=0.0 if ball else gap, corner_uv=uv,
                              face_values=values or None, connectors=None if ball else joins, labels=label, near=near,
                              fixed=fixed)
                if ball:
                    from engine import posable

                    out = posable.split_off(out, origin, n, ball, gap, fixed, later=near is not None)
            except CUT.CutError as why:
                where = f"{names[k]}: " if names else ""
                raise ServiceError(f"{where}{why} Nothing was changed.") from why
            if part_of is not None:
                source, side = out["source"], out["part"]
                kept = np.where(source >= 0, part_of[np.maximum(source, 0)], 0)
                part_of = np.where(side == 1, int(part_of.max()) + 1, kept) if near is not None else kept
                if balls and near is not None:           # for posable.tilts_of, once every limb is off
                    for t in tilts:
                        for what in ("under", "made", "loose", "dowels"):
                            if what in t:
                                t[what] = np.where(source >= 0, t[what][np.maximum(source, 0)], 0).astype(t[what].dtype)
                    more = out.get("posable")
                    moved = float((out["info"].get("connectors") or {}).get("gap_mm") or gap)     # in model units
                    tilts.append({"up": int(part_of.max()), "under": (source < 0) & (side == 0), "dowels": side > 1,
                                  **({**more, "said": out["info"]["connectors"]} if more else
                                     {"shift": CUT._unit(n) * moved})})
            vertices, faces, uv, values = out["vertices"], out["faces"], out["corner_uv"], out["face_values"]
            info = out["info"]
            cut_faces += info["faces_cut"]
            if "labels" in info:
                all_labels.append(info["labels"])
            all_connectors.append(info.get("connectors"))
        if any("joint" in t for t in tilts):
            from engine import posable

            posable.tilts_of(vertices, faces, part_of, tilts)
        if info is not None:
            info["all_labels"] = all_labels
            info["all_connectors"] = all_connectors
            if part_of is not None:
                info["part_of"] = part_of
        paint = None
        if "paint" in values and st.paint is not None:
            paint = dict(st.paint)
            present = [key for key in self.PAINT_LAYERS if key in st.paint]
            for column, key in enumerate(present):
                paint[key] = np.ascontiguousarray(values["paint"][:, column])
        return vertices, faces, uv, values.get("rgb"), paint, info, cut_faces

    def _cut_parts(self, st, parts, jobs, gap, labels=None):
        """
        Some of the model's parts cut, each on its own: `parts` is what `_parts` gave and
        `jobs` a list of (part, its planes). Every other part keeps its corners, its place,
        its texture, colours and filaments to the last bit. Returns what `_cuts` returns;
        the info has only "all_labels" and "part_of".

        The pieces of a cut part stand `gap` apart, so it takes more room than it did: one
        that would come within `gap` of another part is set down to the right of everything,
        rather than pushing parts that were not cut.
        """
        from types import SimpleNamespace

        rows, lows, highs = parts
        lows, highs = np.array(lows), np.array(highs)
        all_faces = np.asarray(st.mesh.faces, dtype=np.int64)
        all_vertices = np.asarray(st.mesh.vertices, dtype=np.float64)
        rgb = st.rgb if st.rgb is not None and len(st.rgb) == len(all_faces) else None
        present = [key for key in self.PAINT_LAYERS if st.paint is not None and key in st.paint]

        def take(pick):
            """The faces `pick` as a model of their own, shaped as `_cuts` reads a step."""
            used, local = np.unique(all_faces[pick], return_inverse=True)
            return SimpleNamespace(
                mesh=SimpleNamespace(vertices=all_vertices[used], faces=local.reshape(-1, 3)),
                uv=None if st.uv is None else st.uv[pick], rgb=None if rgb is None else rgb[pick],
                paint=None if st.paint is None else {**st.paint, **{key: st.paint[key][pick] for key in present}},
                part_of=None)

        cut_now = {i for i, _ in jobs}
        kept = [i for i in range(len(rows)) if i not in cut_now]
        # In the order they were in, so the parts not cut are the same run of faces as before.
        pick = np.sort(np.concatenate([rows[i] for i in kept])) if kept else np.zeros(0, dtype=np.int64)
        number = np.zeros(len(all_faces), dtype=np.int64)
        for i in kept:
            number[rows[i]] = i
        rest = take(pick)
        done = [(rest.mesh.vertices, rest.mesh.faces, rest.uv, rest.rgb, rest.paint, number[pick])]
        all_labels, cut_faces, used_texts = [], 0, 0
        for i, planes in jobs:
            spec = None
            if labels:
                spec = dict(labels, texts=labels["texts"][used_texts:used_texts + len(planes)])
                used_texts += len(planes)
            vertices, faces, uv, colours, paint, info, count = self._cuts(
                take(rows[i]), planes, "both", gap, labels=spec, names=[f"Part {i + 1}"] * len(planes))
            all_labels += info["all_labels"]
            cut_faces += count
            lo, hi = vertices.min(axis=0), vertices.max(axis=0)
            others = np.arange(len(rows)) != i
            clear = gap * (1 - 1e-6)                     # two parts exactly `gap` apart are apart
            if (np.all((lows[others] < hi + clear) & (highs[others] > lo - clear), axis=1)).any():
                right = float(highs[others, 0].max()) + gap - lo[0]
                vertices = vertices + np.array([right, 0.0, 0.0])
                lo, hi = vertices.min(axis=0), vertices.max(axis=0)
            lows[i], highs[i] = lo, hi
            done.append((vertices, faces, uv, colours, paint, np.full(len(faces), i, dtype=np.int64)))
        starts = np.cumsum([0] + [len(piece[0]) for piece in done[:-1]])
        paint = None
        if st.paint is not None:
            paint = dict(st.paint)
            for key in present:
                paint[key] = np.concatenate([piece[4][key] for piece in done])
        return (np.concatenate([piece[0] for piece in done]),
                np.concatenate([piece[1] + start for piece, start in zip(done, starts)]),
                None if st.uv is None else np.concatenate([piece[2] for piece in done]),
                None if rgb is None else np.concatenate([piece[3] for piece in done]),
                paint,
                # Parts of a split figure may have overlapping boxes: told apart by number still.
                {"all_labels": all_labels, "part_of": np.concatenate([piece[5] for piece in done])}, cut_faces)

    def _cut(self, st, n, origin, keep, gap, operation, detail, connectors=None, labels=None, near=None) -> dict:
        with self._job(operation, "Cutting the model", faces=len(st.mesh.faces)):
            plane = (n, origin) if near is None else (n, origin, near, connectors)
            vertices, faces, uv, rgb, paint, info, _ = self._cuts(st, [plane], keep, gap, connectors, labels)
            labelled = info.get("labels")
            if labelled:
                detail = dict(detail, labels=self._log_labels(info["all_labels"]))
            made = info.get("connectors")
            if made:
                gap = made["gap_mm"]
                made = dict(made, printer=connectors["printer"])
                what = made["kind"]
                sizes = f"{made['diameter_mm']:g} mm" + (f" and {made['key_diameter_mm']:g} mm"
                                                         if made["key_diameter_mm"] else "")
                self.log(f"Added {made['count']} {what}{'' if made['count'] == 1 else 's'} ({sizes} across, "
                         f"{made['depth_mm']:g} mm deep, {made['clearance_mm']:g} mm clearance)", "ok")
                if made["outlines_without"]:
                    many = made["outlines_without"] != 1
                    self.log(f"{made['outlines_without']} part{'s' if many else ''} of the cut face had no room for a "
                             f"{what} and {'have' if many else 'has'} none: glue {'them' if many else 'it'} there.",
                             "warn")
                for note in made["notes"]:
                    self.log(note, "warn")
                detail = dict(detail, connectors={k: made[k] for k in ("kind", "count", "diameter_mm", "depth_mm",
                                                                         "clearance_mm")})
            area = info["cap_area"][1 if keep == "above" else 0]
            parts = {"both": "both parts", "above": "the part above", "below": "the part below"}[keep]
            self.log(f"Cut the model across {info['faces_cut']:,} faces, keeping {parts}; the cut face is "
                     f"{area:,.1f} mm² ({info['loops']} outline{'' if info['loops'] == 1 else 's'})", "ok")
            cut_mesh = trimesh.Trimesh(vertices, faces, process=False)
            res = self._commit(cut_mesh, operation,
                               {"keep": keep, "normal": [round(float(v), 6) for v in n], **detail},
                               guard=False, uv=uv, rgb=rgb, paint=paint, part_of=info.get("part_of"))
        res["cut"] = {"keep": keep, "gap_mm": gap if keep == "both" else 0.0, "area_mm2": round(area, 3),
                      "faces_cut": info["faces_cut"], "outlines": info["loops"], **detail}
        if made:
            res["cut"]["connectors"] = made
        if labelled:
            res["cut"]["labels"] = labelled
        if "places" in info:
            res["cut"]["places"] = info["places"]
        return res

    def _log_labels(self, all_labels) -> list:
        """Say what labels were cut; the texts, for the history (so the next cut takes the next letter)."""
        texts = []
        for made in all_labels:
            for label in made["labels"]:
                texts.append(label["text"])
            for note in made["notes"]:
                self.log(note, "warn")
        if texts:
            from engine import labels as LB

            placed = [label for made in all_labels for label in made["labels"]]
            sizes = sorted({label["height_mm"] for label in placed})
            self.log(f"Labelled the cut face{'s' if len(texts) > 1 else ''} {LB._names(texts, 6)} on both sides "
                     f"({'/'.join(f'{h:g}' for h in sizes)} mm letters, {placed[0]['depth_mm']:g} mm deep)", "ok")
        # The base letters, so a later cut does not repeat one ("A" for A1 and A2).
        return sorted({made["text"] for made in all_labels if made["labels"]})

    # ------------------------------------------------------------------ fitting the printer
    def _plate_layout(self, st):
        """Where Lay out on plates last put the parts of `st` (see _State.plates), or None."""
        if st.plates is not None:
            return st.plates
        # A session brought back from its recovery copy has the history, not the steps' layout.
        alive = {state.id for state in self._states}
        found = None
        for entry in self.history:
            if entry.get("state_id") in alive and entry.get("state_id", 0) <= st.id:
                if entry.get("operation") == "lay_out":
                    found = entry.get("plate_layout")
                elif entry.get("operation") in ("load", "revert") or entry.get("cut_parts"):
                    found = None
        return found

    def _plates_of(self, st, lows, highs, unit_mm=None):
        """
        The plate each part is on, as Lay out on plates left them: a list of plate
        numbers (0, 1...) one per part, or None when the parts were never laid out or
        no longer sit wholly on the plates (moved, turned, scaled, or put back).
        `lows` and `highs` are the parts' boxes from `_parts`, in model units. With
        `unit_mm` (what one model unit is in the export), a layout made with another
        unit is not used either: its plates would be the wrong size in the file.
        Plates left empty (their parts removed) are skipped in the numbering.
        """
        where = self._plate_layout(st)
        if not where or len(lows) < 2:
            return None
        try:
            width, depth = (float(v) for v in where["bed_mm"])
            gap, mm = float(where["gap_mm"]), float(where["unit_mm"])
        except (KeyError, TypeError, ValueError):
            return None
        if width <= 0 or depth <= 0 or mm <= 0:
            return None
        if unit_mm is not None and abs(float(unit_mm) - mm) > 1e-9 * mm:
            return None
        lo, hi = np.asarray(lows)[:, :2] * mm, np.asarray(highs)[:, :2] * mm
        centre = (lo + hi) / 2
        pitch = width + gap
        # Plate p spans x from p * pitch - width / 2 to p * pitch + width / 2, and y
        # from -depth / 2 to depth / 2: the first plate centred on the origin. Each part
        # belongs to the plate its centre is on; a centre in a gap, or off the plates,
        # means the parts are no longer where the layout put them.
        plate = np.floor((centre[:, 0] + width / 2) / pitch).astype(np.int64)
        offset = centre[:, 0] + width / 2 - plate * pitch
        if (plate < 0).any() or (offset > width).any() or (np.abs(centre[:, 1]) > depth / 2).any():
            return None
        # A slicer centres what it is given on its plate, so what matters is that each
        # plate's parts, taken together, still fit it.
        for p in np.unique(plate):
            mine = plate == p
            span = hi[mine].max(axis=0) - lo[mine].min(axis=0)
            if span[0] > width + PLATE_SLACK_MM or span[1] > depth + PLATE_SLACK_MM:
                return None
        return np.unique(plate, return_inverse=True)[1].reshape(-1).tolist()

    def _plates_used(self, st, unit_mm=None) -> int:
        """How many plates the parts of `st` are on, as Lay out on plates left them (0: not laid out)."""
        _, lows, highs = self._parts(st)
        plates = self._plates_of(st, lows, highs, unit_mm)
        return 0 if plates is None else max(plates) + 1

    def _plate(self, printer_id="", build_mm=None) -> dict:
        """
        The printer to fit: `printer_id` (empty: the one chosen in Print check) and its
        build size, or `build_mm` (x, y, z) typed for a printer not in the list.
        """
        from engine import printers as P

        pid = str(printer_id or "")[:120] or getattr(self, "_panel_printer", "") or ""
        build = None
        if isinstance(build_mm, (str, bytes)):
            raise ServiceError("A build size needs three numbers above 0: width, depth and height in mm.")
        if build_mm is not None and len(list(build_mm)):
            build = [V.number(v, "build_mm", 0.0, 10000.0, 0.0) for v in list(build_mm)[:3]]
            if len(build) != 3 or not all(build):
                raise ServiceError("A build size needs three numbers above 0: width, depth and height in mm.")
        profile = P.profile(printer_id=pid, build_mm=build)
        if not all(profile["build_mm"]):
            raise ServiceError("Choose your printer in Print check first, so Meshwright knows the size of its "
                               "plate. A printer not in the list: type its build size.")
        return profile

    def _parts(self, st):
        """
        The model's parts: its pieces grouped where their boxes touch (fit_plate.groups).
        Returns (lists of face numbers, one per part; the lowest corner of each part;
        the highest).
        """
        from engine import fit_plate as FP

        faces = np.asarray(st.mesh.faces, dtype=np.int64)
        vertices = np.asarray(st.mesh.vertices, dtype=np.float64)
        starts = np.asarray(st.shells.starts[:-1] if st.shells else [0], dtype=np.int64)
        ends = np.asarray(st.shells.starts[1:] if st.shells else [len(faces)], dtype=np.int64)
        order = None
        if len(starts) > MAX_SHELLS:
            # The last run is every piece past MAX_SHELLS in one (`_prepare`): its box
            # spans them all, and after a cut it would join every part into one. Taken
            # apart again here, by the corners its faces share.
            from scipy.sparse import coo_matrix
            from scipy.sparse.csgraph import connected_components

            first = int(starts[-1])
            rest = faces[first:]
            local = rest - int(rest.min())
            count = int(local.max()) + 1
            graph = coo_matrix((np.ones(2 * len(local), dtype=bool),
                                (np.concatenate([local[:, 0], local[:, 1]]),
                                 np.concatenate([local[:, 1], local[:, 2]]))), shape=(count, count))
            label = connected_components(graph, directed=False)[1][local[:, 0]]
            _, label = np.unique(label, return_inverse=True)
            inner = np.argsort(label, kind="stable")
            order = np.concatenate([np.arange(first, dtype=np.int64), first + inner])
            edges = first + np.concatenate([[0], np.cumsum(np.bincount(label))])
            starts = np.concatenate([starts[:-1], edges[:-1]])
            ends = np.concatenate([ends[:-1], edges[1:]])
        corners = vertices[faces if order is None else faces[order]]
        lows = np.minimum.reduceat(corners.min(axis=1), starts, axis=0)
        highs = np.maximum.reduceat(corners.max(axis=1), starts, axis=0)
        found = FP.groups(lows, highs)
        if st.part_of is not None and len(st.part_of) == len(faces):
            # Split off by a cut through one place: never grouped back with what it was cut from.
            label = np.asarray(st.part_of)[starts if order is None else order[starts]]
            found = sorted((sorted(int(i) for i in np.flatnonzero(label == lab)[g])
                            for lab in np.unique(label)
                            for g in FP.groups(lows[label == lab], highs[label == lab])), key=lambda g: g[0])
        rows, part_lows, part_highs = [], [], []
        for group in found:
            run = np.concatenate([np.arange(starts[i], ends[i], dtype=np.int64) for i in group])
            rows.append(run if order is None else order[run])
            part_lows.append(lows[group].min(axis=0))
            part_highs.append(highs[group].max(axis=0))
        return rows, np.asarray(part_lows), np.asarray(part_highs)

    UNIT_MM = {"mm": 1.0, "cm": 10.0, "in": 25.4}

    def _unit_name(self, scale_unit) -> str:
        """The model unit as it is kept: "mm", "cm" or "in", however it was written."""
        return V.choice(scale_unit or "mm", "scale_unit", tuple(self.UNIT_MM), "mm")

    def _unit_mm(self, scale_unit) -> float:
        """Millimetres in one unit of the model, as Export's "Model made in" says."""
        return self.UNIT_MM[self._unit_name(scale_unit)]

    def _fit_plan(self, st, profile, margin, mm=1.0):
        """
        The cut plan for the whole model, in millimetres (`mm` in one model unit); but a
        model already in parts that each fit (cut to fit before, or laid out) needs no
        cut, whatever its overall size, and in one whose parts do not all fit only those
        too big are cut: the plan then has "to_cut", each such part's number (from 1),
        size and own plan, in place of one set of counts and planes, which would slice
        across the gaps and the parts that fit. Returns (plan, how many parts it is in now).
        """
        from engine import fit_plate as FP

        vertices = np.asarray(st.mesh.vertices, dtype=np.float64)
        try:
            plan = FP.plan((vertices.max(axis=0) - vertices.min(axis=0)) * mm, profile["build_mm"], margin)
            parts_now = 1
            if not plan["fits"] and st.shells:
                _, lows, highs = self._parts(st)
                parts_now = len(lows)
                if parts_now > 1:
                    sizes = (highs - lows) * mm
                    each = [FP.plan(size, profile["build_mm"], margin) for size in sizes]
                    if all(p["fits"] for p in each):
                        plan = each[int(np.argmax(sizes.prod(axis=1)))]       # the largest part's: no cut
                    else:
                        to_cut = [{"part": i + 1, "size_mm": [round(float(v), 3) for v in sizes[i]], **p}
                                  for i, p in enumerate(each) if not p["fits"]]
                        plan = {"parts": parts_now + sum(p["parts"] - 1 for p in to_cut),
                                "cuts": sum(p["cuts"] for p in to_cut), "fits": False,
                                "build_mm": plan["build_mm"], "to_cut": to_cut}
        except FP.FitError as why:
            raise ServiceError(str(why))
        return plan, parts_now

    def fit_plan(self, printer_id: str = "", build_mm=None, margin_mm=None, scale_unit: str = "mm") -> dict:
        """
        Whether the model fits the printer as it stands, and if not, how it would be cut
        to fit: the fewest straight cuts along its own axes that leave every part within
        the plate (less `margin_mm`, default 5 mm, on its width and depth) and the
        height. `scale_unit`: what one unit of the model is ("mm", "cm" or "in", as
        Export's "Model made in"); every size here is in millimetres. A model already in
        parts (`parts_now`) has `to_cut` instead of counts and planes: a plan for each part
        that is too big, its planes measured from that part's own lowest point. Changes
        nothing.
        """
        from engine import fit_plate as FP

        with self.lock:
            st = self._require()
            profile = self._plate(printer_id, build_mm)
            margin = float(V.number(margin_mm, "margin_mm", 0.0, 100.0, FP.MARGIN_MM))
            mm = self._unit_mm(scale_unit)
            size = np.asarray(st.mesh.extents, dtype=np.float64) * mm
            plan, parts_now = self._fit_plan(st, profile, margin, mm)
            return {"success": True, "state_id": st.id, "printer": profile["name"],
                    "size_mm": [round(float(v), 3) for v in size], "margin_mm": margin,
                    "parts_now": parts_now, **plan}

    @staticmethod
    def _fit_planes(plan, low, mm):
        """The cuts of a plan (fit_plate.plan) for what has its lowest corner at `low`, for `_cuts`."""
        from engine import fit_plate as FP

        planes = []
        for entry in plan["planes"]:
            axis = FP.AXES.index(entry["axis"])
            n = np.zeros(3)
            n[axis] = 1.0
            # From the far end back, so each cut moves only parts already cut off
            # and the planes still to come stay where they were worked out.
            for offset in sorted(entry["offsets_mm"], reverse=True):
                origin = np.zeros(3)
                origin[axis] = low[axis] + offset / mm
                planes.append((n, origin))
        return planes

    def cut_to_fit(self, printer_id: str = "", build_mm=None, margin_mm=None, gap_mm=None,
                   scale_unit: str = "mm", labels=None) -> dict:
        """
        Cut the model into the fewest parts that each fit the printer (see `fit_plan`),
        with equal parts along each axis and every cut face closed. The parts are moved
        `gap_mm` (default 5 mm) apart; Lay out puts them on the plate. Every face no cut
        touches keeps its texture, colour and filament. `scale_unit` as for `fit_plan`.
        One Undo takes it back.

        A model already in parts: only those too big are cut, each on its own and by the
        same rules; the others are left exactly as and where they are. A part that cannot
        be cut is refused by its number, and nothing is changed.

        `labels` (True, or as for `cut_plane` with "height_mm"): each cut's two faces
        engraved with the same letter, A, B, C..., numbered where a cut crosses several
        parts (A1, A2), and kept clear of the cuts made after it.
        """
        from engine import cut as CUT
        from engine import fit_plate as FP

        with self.lock:
            st = self._require()
            profile = self._plate(printer_id, build_mm)
            margin = float(V.number(margin_mm, "margin_mm", 0.0, 100.0, FP.MARGIN_MM))
            gap = float(V.number(gap_mm, "gap_mm", 1.0, 200.0, CUT.GAP_MM))
            mm = self._unit_mm(scale_unit)
            low = np.asarray(st.mesh.vertices, dtype=np.float64).min(axis=0)
            plan, parts_now = self._fit_plan(st, profile, margin, mm)
            if plan["fits"]:
                already = (f"Each of its {parts_now} parts already fits the {profile['name']}"
                           if parts_now > 1 else f"The model already fits the {profile['name']}")
                return {"success": True, "unchanged": True, "state_id": st.id,
                        "reason": f"{already}: nothing to cut.",
                        "fit": {"printer": profile["name"], **plan}}
            to_cut = plan.get("to_cut")                  # in parts already: those too big, each on its own
            if to_cut:
                parts = self._parts(st)
                jobs = [(p["part"] - 1, self._fit_planes(p, parts[1][p["part"] - 1], mm)) for p in to_cut]
            else:
                planes = self._fit_planes(plan, low, mm)
            if isinstance(labels, dict):
                labels = dict(labels, text="", scale_unit=scale_unit)
            elif labels:
                labels = {"scale_unit": scale_unit}
            label_spec = self._label_spec(labels, count=plan["cuts"])
            what = f"{len(to_cut)} of the model's {parts_now} parts" if to_cut else "the model"
            label = f"Cutting {what}, into {plan['parts']} in all" if to_cut \
                else f"Cutting the model into {plan['parts']} parts"
            with self._job("cut_to_fit", label, faces=len(st.mesh.faces)):
                detail = {"printer": profile["name"], "parts": plan["parts"]}
                if to_cut:
                    vertices, faces, uv, rgb, paint, info, cut_faces = self._cut_parts(st, parts, jobs, gap / mm,
                                                                                       labels=label_spec)
                    detail["cut_parts"] = [p["part"] for p in to_cut]
                else:
                    vertices, faces, uv, rgb, paint, info, cut_faces = self._cuts(st, planes, "both", gap / mm,
                                                                                  labels=label_spec)
                    detail["counts"] = plan["counts"]
                if label_spec:
                    detail["labels"] = self._log_labels(info["all_labels"])
                self.log(f"Cut {what}{',' if to_cut else ''} into {plan['parts']} {'in all' if to_cut else 'parts'} "
                         f"with {plan['cuts']} cut"
                         f"{'' if plan['cuts'] == 1 else 's'} ({cut_faces:,} faces cut) so each fits the "
                         f"{profile['name']}", "ok")
                res = self._commit(trimesh.Trimesh(vertices, faces, process=False), "cut_to_fit", detail,
                                   guard=False, uv=uv, rgb=rgb, paint=paint, part_of=info.get("part_of"))
        res["fit"] = {"printer": profile["name"], "gap_mm": gap, "margin_mm": margin, **plan}
        if to_cut:
            res["fit"]["parts_before"] = parts_now
        if label_spec:
            res["fit"]["labels"] = [label for made in info["all_labels"] for label in made["labels"]]
            res["fit"]["label_notes"] = [note for made in info["all_labels"] for note in made["notes"]]
        # The parts there are now (pieces that touch are one): a cut through an arch
        # leaves more than the plan's count.
        with self.lock:
            if self.current is not None and self.current.id == res.get("state_id"):
                res["fit"]["planned"] = plan["parts"]
                res["fit"]["parts"] = len(self._parts(self.current)[0])
        return res

    def lay_out(self, printer_id: str = "", build_mm=None, spacing_mm=None, scale_unit: str = "mm") -> dict:
        """
        Lay the model's parts flat on the printer's plate, `spacing_mm` apart (default
        5 mm, at least 1, so they stay separate parts), each turned a quarter if that fits better; on further plates beside the
        first when one is not enough. Pieces whose boxes touch stay together as one
        part. Nothing is reshaped: each part is only moved and turned. `scale_unit` as
        for `fit_plan`. One Undo takes it back.
        """
        from engine import fit_plate as FP

        with self.lock:
            st = self._require()
            profile = self._plate(printer_id, build_mm)
            spacing = float(V.number(spacing_mm, "spacing_mm", 1.0, 100.0, FP.SPACING_MM))
            mm = self._unit_mm(scale_unit)
            rows, lows, highs = self._parts(st)
            size = (highs - lows) * mm                   # millimetres, as the plate
            bed = profile["build_mm"]
            try:
                packed = FP.pack(size[:, :2], bed[:2], spacing)
            except FP.FitError as why:
                raise ServiceError(str(why))
            tall = [i for i in range(len(rows)) if size[i, 2] > bed[2] * (1 + 1e-9)]
            if packed["too_big"] or tall:
                which = sorted(set(packed["too_big"]) | set(tall))
                names = ", ".join(str(i + 1) for i in which[:6]) + ("…" if len(which) > 6 else "")
                raise ServiceError(f"Part{'s' if len(which) > 1 else ''} {names} "
                                   f"{'are' if len(which) > 1 else 'is'} too big for the {profile['name']} "
                                   f"({bed[0]:g} × {bed[1]:g} × {bed[2]:g} mm). Use Cut to fit first. "
                                   "Nothing was changed.")
            faces = np.asarray(st.mesh.faces, dtype=np.int64)
            vertices = np.array(st.mesh.vertices, dtype=np.float64)
            quarter = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
            for i, spot in enumerate(packed["placed"]):
                corners = np.unique(faces[rows[i]])
                v = vertices[corners]
                if spot["turned"]:
                    v = v @ quarter.T
                lo = v.min(axis=0)
                # Plate p's nearest corner, with the first plate centred on the origin.
                plate_x = spot["plate"] * (bed[0] + FP.PLATE_GAP_MM) - bed[0] / 2
                target = np.array([plate_x + spot["x"], spot["y"] - bed[1] / 2, 0.0]) / mm
                vertices[corners] = v + (target - lo)
            moved = not np.allclose(vertices, st.mesh.vertices, atol=1e-9)
            plates = packed["plates"]
            if not moved:
                return {"success": True, "unchanged": True, "state_id": st.id,
                        "reason": "The parts are already laid out.",
                        "layout": {"printer": profile["name"], "parts": len(rows), "plates": plates}}
            mesh = trimesh.Trimesh(vertices, faces, process=False)
            turned = sum(1 for spot in packed["placed"] if spot["turned"])
            self.log(f"Laid {len(rows)} part{'' if len(rows) == 1 else 's'} on "
                     f"{plates} plate{'' if plates == 1 else 's'} of the {profile['name']}"
                     + (f", {turned} turned a quarter" if turned else ""), "ok")
            # Same faces in the same order: texture, colours and filaments stay as they are.
            where = {"bed_mm": [float(bed[0]), float(bed[1])], "gap_mm": FP.PLATE_GAP_MM, "unit_mm": float(mm)}
            res = self._commit(mesh, "lay_out", {"printer": profile["name"], "parts": len(rows), "plates": plates,
                                                 "plate_layout": where},
                               guard=False, uv=st.uv)
        res["layout"] = {"printer": profile["name"], "parts": len(rows), "plates": plates, "turned": turned,
                         "spacing_mm": spacing, "build_mm": bed}
        return res

    def rotate(self, matrix) -> dict:
        """Bake a model-space rotation about the bbox centre. Returns stats + exact bounds (no geometry)."""
        with self.lock:
            st = self._require()
            r = V.rotation_matrix(matrix)
            if np.allclose(r, np.eye(3), atol=1e-9):
                return {"success": True, "unchanged": True, "state_id": st.id}
            centre = st.mesh.bounds.mean(axis=0)
            m = np.eye(4)
            m[:3, :3] = r
            m[:3, 3] = centre - r @ centre
            mesh = st.mesh.copy()
            mesh.apply_transform(m)
            # The same faces in the same order, so the same runs of them are the same
            # pieces of the turned mesh; they are built from it if anything asks.
            shells = st.shells.over(mesh)
            if shells is None:
                shells = [s.copy() for s in st.shells]
                for s in shells:
                    s.apply_transform(m)
            analysis = json.loads(json.dumps(st.analysis))   # deep copy, then move locations
            for it in analysis["issues"]:
                loc = it.get("location")
                if loc:
                    pts = np.asarray(loc["points"], dtype=float)
                    loc["points"] = np.round((r @ (pts - centre).T).T + centre, 3).tolist()
                    loc["center"] = np.round(r @ (np.asarray(loc["center"]) - centre) + centre, 3).tolist()
            analysis["stats"] = analyze_mesh(mesh, self.file_path or "", topo=self._topo_for(mesh))["stats"]
            self._share(mesh, st.mesh)
            # A rigid transform leaves the topology alone, so the UV channel is
            # still exactly right — carry it, do not re-project it.
            new = _State(self._next_id, mesh, analysis, "rotate", shells, uv=st.uv, rgb=st.rgb, paint=st.paint)
            new.maps = dict(self.materials.maps)        # so Undo back to here puts these maps back
            new.letters = st.letters
            new.plates = st.plates
            if st.fur:
                # Its sides and brush points belong to the old position.
                self.log("The fur areas were made for the model before it was turned and were removed. "
                         "Undo brings them back.", "warn")
            self._next_id += 1
            self._states.append(new)
            self._turn_display(st, new, m)
            if len(self._states) > UNDO_DEPTH:
                self._states.pop(0)
            self._redo.clear()
            self.history.append({"state_id": new.id, "operation": "rotate", "matrix": r.round(6).tolist(),
                                 "time": time.strftime("%H:%M:%S")})
            ext = mesh.extents
            self.log(f"State #{new.id} (rotate): size now {ext[0]:.1f} × {ext[1]:.1f} × {ext[2]:.1f} mm", "ok")
            b = mesh.bounds
            # A turn sends back no result to build, so this is where it is trimmed.
            self._trim_history()
            return {"success": True, "state_id": new.id, "place": new.id, "stats": analysis["stats"], "centre": centre.tolist(),
                    "bounds": [b[0].tolist(), b[1].tolist()], "can_undo": len(self._states) > 1, "can_redo": False}

    # ---------------------------------------------------------------- history
    def undo(self) -> dict:
        with self.lock:
            self._unparked()
            if len(self._states) < 2:
                raise ServiceError("Nothing to undo.")
            # Read the step back before anything moves, so a step whose file cannot
            # be read leaves the history exactly as it was.
            self._bring_back(self._states[-2])
            st = self._states.pop()
            self._redo.append(st)
            self.log(f"Undo: back to state #{self.current.id} ({self.current.operation})", "warn")
            self.history.append({"operation": "undo", "to_state": self.current.id, "time": time.strftime("%H:%M:%S")})
            self._use_maps(self._maps_at(self.current))
            return self._result(self.current)

    def redo(self) -> dict:
        with self.lock:
            self._unparked()
            if not self._redo:
                raise ServiceError("Nothing to redo.")
            self._bring_back(self._redo[-1])
            st = self._redo.pop()
            self._states.append(st)
            self.log(f"Redo: forward to state #{st.id} ({st.operation})", "ok")
            self.history.append({"operation": "redo", "to_state": st.id, "time": time.strftime("%H:%M:%S")})
            self._use_maps(self._maps_at(st))
            return self._result(st)

    def revert(self) -> dict:
        with self.lock:
            self._unparked()
            if self._origin is not None:
                self._bring_back(self._origin)
            if self.original is None:
                raise ServiceError("No model loaded.")
            self.log("Reverting to the original file (explicit request)", "warn")
            self._use_maps(getattr(self, "_original_maps", None))
            res = self._commit(self.original.copy(), "revert", guard=False, uv=self._original_uv,
                               rgb=self._original_rgb)
            return self._paint_from_file(res)

    def _paint_from_file(self, res) -> dict:
        """
        After a load or Revert: Meshwright's own full-colour 3MF gets its paint back, so it
        prints mixed again (`_reopened_full_colour`). `res`, its colours brought up to date.
        """
        if self._original_rgb is None or not res.get("success") or not self._states or not self.file_path:
            return res
        try:
            st = self._states[-1]
            if self._reopened_full_colour(st, self.file_path) is not None:
                res["colours"] = self._colour_summary(st)
                # The viewport's copy was made before the paint: its faces are numbered by the
                # model's own colours, which the paint's palette would draw as other colours.
                if "preview" in res:
                    res["preview"] = self._build_preview(st)
        except Exception as why:  # noqa: BLE001 — the model opens whatever its paint does
            self.log(f"The full-colour paint in this file could not be put back ({why}). The model opens "
                     "with its colours shown: Make full colour again to print them mixed.", "warn")
        return res

    def state_list(self) -> list:
        # Analysis and operation never leave memory, so listing the steps reads nothing back.
        return [{"id": s.id, "operation": s.operation, "verdict": s.analysis["verdict"], "score": s.analysis["score"],
                 "faces": s.analysis["stats"]["face_count"]} for s in self._states]

    # ---------------------------------------------------------------- recovery
    recoverable_sessions = staticmethod(SessionStore.find_recoverable)
    discard_session = staticmethod(SessionStore.discard)

    def recover(self, session: str) -> dict:
        with self.lock:
            mesh, info = SessionStore.restore_session(session)
            if mesh is None:
                raise ServiceError("Snapshot could not be read or session no longer recoverable.")
            self.file_path = info.get("source_file")
            self.original = mesh.copy()
            # Snapshots hold geometry only, so anything the previous model had loaded
            # would be applied to a mesh it does not belong to.
            self._original_uv = None
            self._original_rgb = None
            self._states.clear()
            self._redo.clear()
            self.history.clear()
            self.materials.clear()
            self._drop_caches()
            self._park_reset()
            self._original_maps = dict(self.materials.maps)
            self.log(f"Recovered state #{info['last']['id']} ({info['last']['operation']}) from session {session}", "ok")
            res = self._commit(mesh, "recover", guard=False, uv=None, rgb=None)
            self._share_origin()
            SessionStore.discard(session)
            return res

    # ---------------------------------------------------------------- export
    def export_stl(self, path: str, scale_unit="mm", align_origin=True) -> dict:
        return self.export_model(path, "stl", scale_unit, align_origin)

    def export_model(self, path: str, export_format="stl", scale_unit="mm", align_origin=True,
                     parts=False) -> dict:
        """
        Save the model as `export_format`. `parts` (3MF only): each part (pieces whose
        boxes touch are one part) its own object, where it lies, so the slicer can place
        them one by one. When Lay out on plates put the parts on more than one plate
        and they are still there, that is one 3MF per plate, named "<name> - plate 1 of
        3.3mf" and so on beside `path`: a slicer keeps plates only in its own project
        files, and a project would replace the printer and filaments set up in it.
        """
        with self.lock:
            st = self._require()
            fmt = V.choice(export_format, "export_format", tuple(EXPORT_FORMATS) + (QUAD_FORMAT, COLOUR_FORMAT), "stl")
            if st.fur:
                self.log("This file holds the model without its fur. Save fur 3MF in Fur and hair "
                         "saves it with the fur.", "warn")
            unit = V.choice(scale_unit, "scale_unit", ("mm", "cm", "in"), "mm")
            objects = plates = None
            if V.boolean(parts, False):
                if fmt != "3mf":
                    raise ServiceError("Each part its own object works for 3MF only. Choose 3MF, then save again.")
                objects, lows, highs = self._parts(st)
                if len(objects) < 2:
                    objects = None                       # one part: an ordinary 3MF
                else:
                    plates = self._plates_of(st, lows, highs, UNIT_MM[unit])
            if fmt == QUAD_FORMAT:
                return self._export_quads(st, V.output_path(path, ".obj"), unit, V.boolean(align_origin, True))
            source = self._colour_source(st)
            if fmt == COLOUR_FORMAT and st.paint is None and source is None:
                raise ServiceError("This model has no colours to put in the file: no texture, no colours of its own and "
                                   "no paint. Choose OBJ for the shape alone, or colour it under Colour printing first.")
            # A model that came with colours and no texture keeps them in an ordinary OBJ too.
            if st.paint is None and (fmt == COLOUR_FORMAT or (fmt == "obj" and source == "model")):
                return self._export_point_colours(st, V.output_path(path, ".obj"), unit,
                                                  V.boolean(align_origin, True), source, fmt)
            if fmt == COLOUR_FORMAT:
                fmt = "obj"                              # painted: an OBJ has the filaments' colours on its points
            p = V.output_path(path, f".{fmt}")
            painted = st.paint is not None and fmt in ("3mf", "obj")
            if painted and fmt == "3mf" and len(st.paint["palette"]) > FC.MAX_FILAMENTS:
                # A full-colour paint of up to 64 colours is still just paint, but a
                # plain 3MF holds 32 filaments; past that the colours print only as mixes.
                raise ServiceError(f"This model has {len(st.paint['palette'])} colours, more than the "
                                   f"{FC.MAX_FILAMENTS} filaments a 3MF can hold. Use Export full colour under Full "
                                   "colour to print them by mixing, or reduce the colours to "
                                   f"{FC.MAX_FILAMENTS} or fewer.")
            if plates is not None and max(plates) > 0:
                return self._export_plates(st, p, unit, V.boolean(align_origin, True), objects, plates, painted)
            moved_off = None
            if objects is not None and plates is None:
                where = self._plate_layout(st)
                if where is not None:
                    moved_off = PLATES_MOVED_NOTE
                    laid = {v: k for k, v in UNIT_MM.items()}.get(where.get("unit_mm"))
                    if laid and laid != unit and self._plates_of(st, lows, highs) is not None:
                        moved_off = PLATES_UNIT_NOTE.format(laid=UNIT_WORDS[laid], now=UNIT_WORDS[unit])
            # STL has no colour of its own, but there is room in it to remember one per
            # triangle. Slicers do not read that; Meshwright does, when the file comes back.
            stl_rgb = stl_palette = None
            if fmt == "stl" and not p.lower().endswith(".stl_ascii"):
                if st.paint is not None:
                    stl_palette = np.array([FC.hex_to_rgb(e["hex"]) for e in st.paint["palette"]], dtype=np.uint8)
                    stl_rgb = stl_palette[np.clip(st.paint["slots"].astype(np.int64) - 1, 0, len(stl_palette) - 1)]
                elif self._colour_source(st) is not None:
                    stl_rgb = self._face_colours(st)
                    if stl_rgb is not None and len(stl_rgb) != len(st.mesh.faces):
                        stl_rgb = None
            if st.paint is not None and not painted and stl_rgb is None:
                self.log(f"{fmt.upper()} cannot hold filament colours, so this file is the shape only. "
                         "Choose 3MF (Bambu Studio, Orca Slicer) or OBJ to keep the colours.", "warn")
            with self._job("export", f"Exporting {os.path.basename(p)}"):
                try:
                    if stl_rgb is not None:
                        res = export_coloured_stl(st.mesh, stl_rgb, p, stl_palette, scale_unit=unit,
                                                  align_origin=V.boolean(align_origin, True))
                    elif painted:
                        res = export_painted(st.mesh, st.paint["slots"], st.paint["palette"], p, fmt,
                                             scale_unit=unit, align_origin=V.boolean(align_origin, True),
                                             objects=objects if fmt == "3mf" else None)
                    else:
                        res = export_to_format(st.mesh, p, fmt, scale_unit=unit,
                                               align_origin=V.boolean(align_origin, True),
                                               corner_uv=st.uv,
                                               material=self.materials.as_trimesh_material(corner_uv=st.uv),
                                               objects=objects, face_rgb=st.rgb)
                except OSError as why:
                    # Said as the mixed export says it, not as "[Errno 13] Permission denied".
                    raise ServiceError(_cannot_write(p, why)) from why
            if stl_rgb is not None:
                self.log("The STL remembers its colours: open it in Meshwright again and they are there. "
                         "Slicers do not read colour from an STL — for a multi-colour print export 3MF.",
                         "warn" if st.paint is not None else "info")
            elif painted:
                self.log(f"Wrote {res['filaments']} filament colours into the {fmt.upper()}: "
                         + ", ".join(f"{e['slot']} {e['name']}" for e in res["palette"]), "ok")
            if res.get("has_uv"):
                self.log(f"Wrote UV coordinates and {res['texture_channels']} texture map(s) into the {fmt.upper()}", "ok")
            self.log(f"Saved {res['file_size_mb']} MB, {res['face_count']:,} faces", "ok")
            if objects is not None:
                res["parts"] = len(objects)
                self.log(f"Each of the {len(objects)} parts is an object of its own: in the slicer, "
                         "Arrange places them on the plate.", "ok")
            if moved_off:
                res["plates_note"] = moved_off
                self.log(moved_off, "warn")
            for w in res.get("warnings", []):
                self.log(w, "warn")
            self.history.append({"operation": f"export_{fmt}", "path": p, "time": time.strftime("%H:%M:%S")})
            self._remember_save(p, fmt)
            return {"success": True, "result": res}

    def _export_plates(self, st: _State, p: str, unit: str, align: bool, objects, plates, painted: bool) -> dict:
        """
        A 3MF of the parts laid out on plates, one file per plate beside `p`: "<name> -
        plate 1 of 3.3mf" and so on, each with that plate's parts as objects of their
        own, as they lie on it. Any slicer opens each one as an ordinary model, centred
        on its plate, with the printer and filaments it has set up left alone.
        """
        count = max(plates) + 1
        stem, extension = os.path.splitext(p)
        # A plate file chosen as the name ("Robot - plate 1 of 2.3mf") names the set again.
        stem = re.sub(r" - plate \d+ of \d+$", "", stem, flags=re.IGNORECASE) or stem
        faces = np.asarray(st.mesh.faces, dtype=np.int64)
        vertices = np.asarray(st.mesh.vertices, dtype=np.float64)
        # A 3MF here carries filaments, not a texture, so no UVs or material go with it.
        written = []
        with self._job("export", f"Exporting {count} plates as {os.path.basename(stem)}"):
            for k in range(count):
                mine = [np.asarray(objects[i], dtype=np.int64) for i in range(len(objects)) if plates[i] == k]
                rows = np.concatenate(mine)
                used, inverse = np.unique(faces[rows], return_inverse=True)
                mesh = trimesh.Trimesh(vertices[used], inverse.reshape(-1, 3), process=False)
                # The plate's faces are its parts one after another, so part j is a run of them.
                ends = np.cumsum([len(r) for r in mine])
                local = [np.arange(end - len(r), end) for r, end in zip(mine, ends)] if len(mine) > 1 else None
                target = f"{stem} - plate {k + 1} of {count}{extension}"
                try:
                    if painted:
                        res = export_painted(mesh, st.paint["slots"][rows], st.paint["palette"], target, "3mf",
                                             scale_unit=unit, align_origin=align, objects=local)
                    else:
                        res = export_to_format(mesh, target, "3mf", scale_unit=unit, align_origin=align,
                                               objects=local)
                except OSError as why:
                    done = ("" if not k else f" Plate 1 of {count} was saved." if k == 1
                            else f" Plates 1 to {k} of {count} were saved.")
                    raise ServiceError(_cannot_write(target, why) + done) from why
                res["plate"], res["parts"] = k + 1, len(mine)
                written.append(res)
                self.log(f"Plate {k + 1} of {count}: saved {res['filename']}, {len(mine)} "
                         f"part{'' if len(mine) == 1 else 's'}, {res['file_size_mb']} MB", "ok")
                self.history.append({"operation": "export_3mf", "path": target, "plate": k + 1,
                                     "time": time.strftime("%H:%M:%S")})
                self._remember_save(target, "3mf")
        if painted:
            self.log(f"Wrote {written[0]['filaments']} filament colours into each plate's 3MF: "
                     + ", ".join(f"{e['slot']} {e['name']}" for e in written[0]["palette"]), "ok")
        self.log(f"Saved {count} files, one per plate: open each in your slicer and print it on its own. "
                 "Each opens on the printer and filaments you have set up there.", "ok")
        warnings = []
        for res in written:
            for w in res.get("warnings", []):
                if w not in warnings:
                    warnings.append(w)
                    self.log(f"Plate {res['plate']}: {w}", "warn")
        out = dict(written[0])
        out.update({
            "parts": len(objects),
            "plates": [{key: res[key] for key in ("plate", "parts", "filename", "output_path", "file_size_mb",
                                                  "face_count", "is_solid")} for res in written],
            "file_size_mb": round(sum(res["file_size_mb"] for res in written), 2),
            "file_size_bytes": sum(res["file_size_bytes"] for res in written),
            "vertex_count": sum(res["vertex_count"] for res in written),
            "face_count": sum(res["face_count"] for res in written),
            "is_watertight": all(res["is_watertight"] for res in written),
            "is_solid": all(res["is_solid"] for res in written),
            "volume_cm3": round(sum(res.get("volume_cm3") or 0 for res in written), 3),
            "warnings": warnings,
        })
        for key in ("plate", "dimensions_mm", "bounds_min", "bounds_max", "avg_wall_mm"):
            out.pop(key, None)                           # one plate's, not the whole model's
        out["output_paths"] = [res["output_path"] for res in written]
        if os.path.isfile(p) and p not in out["output_paths"]:
            # The Save dialog asked about the name chosen; the plates went beside it.
            out["plates_note"] = (f"{os.path.basename(p)} itself was not written: an older file of that name "
                                  "is still in the folder. The plates are in the files named "
                                  f"{os.path.basename(stem)} - plate 1 of {count} and so on.")
            self.log(out["plates_note"], "warn")
        return {"success": True, "result": out}

    def _remember_save(self, path: str, fmt: str):
        """
        Put a file just written into the Open dialog's history, under "Saved from
        Meshwright", with the model it came from.

        This is the one place every save from the window or an AI assistant goes
        through, so it is recorded here rather than by each button. Saves nobody
        chose to keep stay out: a batch fix and the self-test switch
        `remember_saves` off, and a model pack switches it off while it writes the
        copies inside its folder.
        """
        try:
            from engine import watch
            watch.note_written(path)             # a watched folder does not open it as new
        except Exception:                        # noqa: BLE001 - never in the way of a save
            pass
        if not self.remember_saves:
            return
        try:
            from engine import browse
            demo = self.file_path == DEMO_NAME
            name = "the demo model" if demo else (os.path.basename(self.file_path) if self.file_path else None)
            browse.remember_save(path, fmt, source=None if demo else self.file_path, source_name=name)
        except Exception:                                # noqa: BLE001 - the file is saved; that is what matters
            pass

    def _export_point_colours(self, st: _State, p: str, unit: str, align: bool, source: str, fmt: str) -> dict:
        """One OBJ with the model's own colours, or its texture's, on its points: no texture beside it."""
        with self._job("export", f"Exporting {os.path.basename(p)}"):
            mesh, levels = st.mesh, 0
            if source == "texture":
                # A colour sits on each point, so it can be no finer than the triangles. Where
                # they are too large for the picture on them they are split, in the file only.
                uv, coarse = st.uv, False
                picture = self.materials.albedo
                if len(mesh.faces) * 4 <= FC.REFINE_MAX_FACES:
                    coarse = FC.mixed_share(uv, picture, mesh.area_faces) > FC.REFINE_MIXED_SHARE
                if coarse:
                    mesh, uv, levels = FC.refine(mesh, uv, edge_mm=FC.REFINE_EDGE_MM / UNIT_MM[unit])
                rgb = FC.corners_from_texture(uv, picture)
            else:
                rgb = st.rgb
            try:
                res = export_point_colours(mesh, rgb, p, scale_unit=unit, align_origin=align)
            except OSError as why:
                raise ServiceError(_cannot_write(p, why)) from why
        if levels:
            self.log(f"Split the triangles so the colours stay sharp: {len(st.mesh.faces):,} to {len(mesh.faces):,} "
                     "in the file. The model here is as it was.", "info")
        self.log(f"Wrote {res['point_colours']:,} colours into the OBJ, on the model's points: there is no texture "
                 "to keep beside it", "ok")
        self.log(f"Saved {res['file_size_mb']} MB, {res['face_count']:,} faces", "ok")
        for w in res.get("warnings", []):
            self.log(w, "warn")
        self.history.append({"operation": f"export_{fmt}", "path": p, "time": time.strftime("%H:%M:%S")})
        self._remember_save(p, fmt)
        return {"success": True, "result": res}

    def _export_quads(self, st: _State, p: str, unit: str, align: bool) -> dict:
        """An OBJ of four-sided faces, for a modelling program rather than a slicer."""
        with self._job("export", f"Exporting {os.path.basename(p)} as quads"):
            try:
                res = export_quads(st.mesh, p, scale_unit=unit, align_origin=align, corner_uv=st.uv,
                                   material=self.materials.as_trimesh_material(corner_uv=st.uv))
            except OSError as why:
                raise ServiceError(_cannot_write(p, why)) from why
        q = res["quads"]
        share = f"{q['quad_share']:.0%}"
        self.log(f"Wrote {q['quads']:,} quads and {q['triangles']:,} triangles ({share} quads)",
                 "ok" if q["quad_share"] >= 0.9 else "warn")
        if q["quad_share"] < 0.9:
            self.log("Triangles were joined only where two of them make a flat, square-cornered face. "
                     "For a model that is nearly all quads, run Simplify with Smart retopo first, then export again.",
                     "warn")
        if st.paint is not None:
            self.log("Filament colours are not written into a quad OBJ. Export 3MF for the printer.", "warn")
        if q["texture_written"]:
            self.log("Wrote the texture beside it as a PNG, with an MTL file that names it", "ok")
        self.log(f"Saved {res['file_size_mb']} MB", "ok")
        self.history.append({"operation": "export_obj_quads", "path": p, "time": time.strftime("%H:%M:%S")})
        self._remember_save(p, "obj_quads")
        return {"success": True, "result": res}

    def report(self) -> dict:
        st = self._require()
        analysis = {k: v for k, v in st.analysis.items()}
        analysis["issues"] = [{k: v for k, v in it.items() if k != "location"} for it in analysis["issues"]]
        return {
            "application": "Meshwright",
            "studio": "Geekatplay Studio",
            "author": "Vladimir Chopine",
            "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source_file": self.file_path,
            "state_id": st.id,
            "analysis": analysis,
            "operations": self.history,
            "states": self.state_list(),
            **({"cost_estimate": self._last_cost[1]}
               if getattr(self, "_last_cost", None) and self._last_cost[0] == st.id else {}),
        }

    def snapshot(self, view: str = "iso", size: int = 768) -> dict:
        """
        A PNG of the model from one side, drawn without the 3D view, in the colours it
        would print in. For assistants and scripts that cannot see the window. Changes nothing.
        """
        from engine import snapshot as SN
        with self.lock:
            st = self._require()
            view = V.choice(str(view or "iso").lower(), "view", tuple(SN.VIEWS), "iso")
            size = int(V.number(size, "size", SN.MIN_SIZE, SN.MAX_SIZE, 768))
            kept = getattr(self, "_snapshot_cache", None)
            if kept is None or kept[0] is not st:
                mesh, colours = st.mesh, self._shown_colours(st)
                if len(mesh.faces) > SN.MAX_FACES:
                    with self._job("snapshot", "Making a light copy to draw", faces=len(mesh.faces)):
                        light, _ = reduce_mesh(mesh, target_faces=SN.MAX_FACES)
                    colours = FC.carry(mesh, colours, light) if colours is not None else None
                    mesh = light
                kept = (st, np.asarray(mesh.vertices), np.asarray(mesh.faces), colours)
                self._snapshot_cache = kept
            _, vertices, faces, colours = kept
            try:
                image = SN.render(vertices, faces, colours, view, size)
            except SN.SnapshotError as why:
                raise ServiceError(str(why))
            png = SN.png_bytes(image)
            import base64
            return {"success": True, "state_id": st.id, "view": view, "size": size,
                    "faces_drawn": len(faces), "coloured": colours is not None,
                    "png_base64": base64.b64encode(png).decode("ascii")}

    def export_report(self, path: str) -> dict:
        with self.lock:
            p = V.output_path(path, ".json")
            doc = self.report()
            try:
                with open(p, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh, indent=2)
            except OSError as why:
                raise ServiceError(_cannot_write(p, why)) from why
            self.log(f"Report saved to {p}", "ok")
            return {"success": True, "path": p}

    UNIT_WORDS = {"mm": "millimetres", "cm": "centimetres", "in": "inches"}

    def checkup(self, printer_id: str = "", scale_unit: str = "mm", material: str = "PLA",
                infill_percent: float = 15.0, price_per_kg: float = 0.0, price_per_litre: float = 0.0,
                holds: int = 0, currency: str = "", pictures: bool = True) -> dict:
        """
        Everything Meshwright can say about the model as it is now, for the checkup report
        (engine/checkup.py): the model, mesh health, how it stands and what needs supports,
        and, with `printer_id`, whether it fits and prints there and what it costs. A part
        that cannot be measured says why. `currency`: the money sign to write. Changes nothing.
        """
        from engine import base as BASE
        from engine import checkup as CK
        from engine import overhang as OH
        from engine import printers as P
        from engine.version import __version__

        with self.lock:
            st = self._require()
            unit_name = V.choice(scale_unit or "mm", "scale_unit", tuple(self.UNIT_MM), "mm")
            mm = self._unit_mm(unit_name)
            a = st.analysis
            s = a.get("stats", {})
            size = [round(float(v) * mm, 2) for v in np.asarray(st.mesh.extents, float)]
            if st.paint is not None:
                n = len(st.paint.get("palette") or [])
                colours = (f"Full colour, mixed from its filaments ({n} colours)" if st.paint.get("mode") == "full"
                           else f"Painted with {n} filament{'s' if n != 1 else ''}")
            elif self._colour_source(st) is not None:
                colours = "Has colours of its own (texture or painted in the file)"
            else:
                colours = "None: one colour"
            issues = sorted(({k: it[k] for k in ("id", "severity", "title", "detail")} for it in a.get("issues", [])),
                            key=lambda it: {"critical": 0, "warning": 1}.get(it["severity"], 2))
            crit = sum(1 for it in issues if it["severity"] == "critical")
            warn = sum(1 for it in issues if it["severity"] == "warning")
            counted = [f"{k} {w}" for k, w in ((crit, "to fix"), (warn, "worth fixing"),
                                                 (len(issues) - crit - warn, "to note")) if k]
            summary = ("A closed solid, every face the right way: ready for the slicer." if not issues else
                       ", ".join(counted).capitalize() + ".")
            doc = {
                "file": os.path.basename(self.file_path) if self.file_path else "model",
                "generated": CK.now(), "version": __version__, "state_id": st.id,
                "score": a.get("score"), "verdict": a.get("verdict"), "summary": summary,
                "model": {"size_mm": size, "unit": unit_name, "unit_words": self.UNIT_WORDS[unit_name],
                          "volume_cm3": round(float(s.get("volume_cm3") or 0.0) * mm ** 3, 3),
                          "area_cm2": round(float(s.get("surface_area_cm2") or 0.0) * mm ** 2, 2),
                          "faces": int(s.get("face_count") or len(st.mesh.faces)),
                          "pieces": int(s.get("body_count") or 1),
                          "watertight": bool(s.get("is_watertight")), "colours": colours},
                "issues": issues,
            }
            largest = max(size) if size else 0.0
            wrong_size = UNITS.looks_wrong(largest)
            doubt = (f"Not measured: at {largest:.3g} mm on its longest side the size is probably wrong. "
                     "Put the size right (Fix scale), or choose what it was made in under Export file.")

            profile = P.profile(printer_id=str(printer_id or "")[:120])
            # The base.
            if wrong_size:
                doc["base"] = {"ok": False, "why": doubt}
            elif profile["technology"] == "resin":
                doc["base"] = {"ok": True, "words": "Resin prints stand on supports, so the base is not a concern.",
                               "uneven": False}
            else:
                try:
                    base = BASE.measure(st.mesh, mm, groups=self._parts(st)[0])
                    doc["base"] = {"ok": True, "words": BASE.words(base),
                                   **{k: base[k] for k in ("contact_mm2", "needed_mm2", "uneven", "flatten_mm",
                                                           "tilt_deg")}}
                except Exception as why:                     # noqa: BLE001 - a section, not the report
                    doc["base"] = {"ok": False, "why": f"Not measured: {why}"}
            # Overhangs, at the printer's own angle.
            if wrong_size:
                doc["overhangs"] = {"ok": False, "why": doubt}
            else:
                try:
                    threshold = OH.threshold_for(profile["technology"])
                    over = OH.measure(st.mesh, threshold_deg=threshold, unit_mm=mm)
                    doc["overhangs"] = {"ok": True, "threshold_deg": threshold,
                                        "support_area_cm2": round(over["projected_mm2"] / 100.0, 2),
                                        "islands": int(over.get("island_count", 0))}
                except Exception as why:                     # noqa: BLE001
                    doc["overhangs"] = {"ok": False, "why": f"Not measured: {why}"}
            # The printer and the cost.
            if not profile["id"]:
                doc["printer"] = {"ok": False, "why": "No printer chosen. Choose yours in Print check to see whether "
                                                      "it fits and prints, and what it costs."}
                doc["cost"] = {"ok": False, "why": "No printer chosen."}
            elif wrong_size:
                doc["printer"] = {"ok": False, "why": doubt}
                doc["cost"] = {"ok": False, "why": doubt}
            else:
                try:
                    from engine import printability as PA

                    # Measured in millimetres: a model made in cm or inches is measured at its real size.
                    sized = st.mesh if mm == 1.0 else trimesh.Trimesh(np.asarray(st.mesh.vertices) * mm,
                                                                    st.mesh.faces, process=False)
                    _, lows, highs = self._parts(st)
                    sizes = (highs - lows) * mm if len(lows) > 1 else None
                    with self._job("printability", f"Checking against {profile['name']}", faces=len(st.mesh.faces)):
                        rep = PA.check(sized, profile, thorough=False, part_sizes=sizes)
                    fit = rep.get("fit") or {}
                    wall = rep.get("wall") or {}
                    doc["printer"] = {
                        "ok": True, "name": profile["name"], "verdict": rep.get("verdict"),
                        "printable": bool(rep.get("printable")),
                        "fits": ("Yes" if fit.get("fits") else "No") + (
                            f" ({' × '.join(f'{v:g}' for v in fit.get('build_mm') or [])} mm)" if fit.get("build_mm") else ""),
                        "narrowest": f"{rep['narrowest_mm']:.2f} mm (the printer makes {profile['min_feature_mm']:g} mm)"
                        if rep.get("narrowest_mm") else None,
                        "thinnest": f"{wall['thinnest_mm']:.2f} mm" if wall.get("thinnest_mm") else None,
                        "issues": [{k: i[k] for k in ("severity", "title", "detail")} for i in rep.get("issues", [])],
                        "doubts": list(rep.get("doubts") or []),
                    }
                except PA.NotMeasurable as why:
                    doc["printer"] = {"ok": False, "why": f"Not checked: {why}"}
                try:
                    est = self.estimate_cost(printer_id=profile["id"], material=material,
                                             infill_percent=infill_percent, price_per_kg=price_per_kg,
                                             price_per_litre=price_per_litre, holds=holds,
                                             scale_unit=unit_name)["estimate"]
                    band = est.get("band") or {}
                    sign = str(currency or "")[:4]
                    if est.get("technology") == "resin":
                        amount = f"{_n_ml(est)} of resin"
                    else:
                        amount = f"{est.get('total_g', est.get('grams', 0)):g} g ({est.get('metres', 0):g} m of filament)"
                    doc["cost"] = {
                        "ok": True, "material": est.get("material"),
                        "amount": amount + f", ± {round(100 * band.get('material', 0))} %",
                        "cost": (f"{sign}{est['cost']:.2f}" if est.get("cost") is not None
                                 else "No price given: set one in Cost and time"),
                        "time": f"{est.get('duration')}, ± {round(100 * band.get('time', 0))} %",
                        "notes": list(est.get("notes") or []),
                    }
                except ServiceError as why:
                    doc["cost"] = {"ok": False, "why": f"Not estimated: {why}"}
            # The states that lead to the model as it is (not undo, redo or a save).
            doc["changes"] = [{"words": CK.operation_words({"operation": s.operation}), "score": s.analysis.get("score")}
                              for s in self._states if s.id <= st.id]
            shots = []
            if pictures:
                for view, caption in (("iso", "From the front, above"), ("iso-back", "From the back, above")):
                    try:
                        shot = self.snapshot(view, 480)
                        shots.append({"caption": caption, "png_base64": CK.png_b64(shot["png_base64"])})
                    except Exception:                        # noqa: BLE001 - a report without pictures still helps
                        break
            doc["pictures"] = shots
            return {"success": True, "state_id": st.id, "checkup": doc}

    def export_checkup(self, path: str, printer_id: str = "", scale_unit: str = "mm", material: str = "PLA",
                       infill_percent: float = 15.0, price_per_kg: float = 0.0, price_per_litre: float = 0.0,
                       holds: int = 0, currency: str = "") -> dict:
        """
        Save the checkup report at `path`: an HTML page (pictures inside it) that opens in
        any browser and prints to PDF, or JSON when the name ends in .json. Changes nothing.
        """
        from engine import checkup as CK

        with self.lock:
            name = str(path or "").lower()
            p = V.output_path(path, ".json" if name.endswith(".json") else ".htm" if name.endswith(".htm") else ".html")
            doc = self.checkup(printer_id, scale_unit, material, infill_percent, price_per_kg, price_per_litre,
                               holds, currency, pictures=not p.lower().endswith(".json"))["checkup"]
            try:
                CK.write(doc, p)
            except OSError as why:
                raise ServiceError(_cannot_write(p, why)) from why
            self.log(f"Checkup report saved to {p}", "ok")
            return {"success": True, "path": p, "verdict": doc.get("verdict"), "score": doc.get("score")}

    def default_export_name(self, suffix: str, ext: str) -> str:
        base = os.path.splitext(os.path.basename(self.file_path))[0] if self.file_path else "model"
        return f"{base}{suffix}{ext}"

    def default_fixed_export_name(self, ext: str) -> str:
        """Default mesh export name: original-GS-YYYYMMDD-HHMMSS-fixed.ext."""
        base = os.path.splitext(os.path.basename(self.file_path))[0] if self.file_path else "model"
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        return f"{base}-GS-{timestamp}-fixed{ext}"

    # ---------------------------------------------------------------- preview
    preview = staticmethod(build_mesh_preview)

    def _build_preview(self, st: _State) -> dict:
        counts = list(st.shells.counts) if st.shells else None
        if self.lean_history:
            # Undo and redo usually land on a geometry whose display copy was made
            # before; building it again was almost all of a textured undo (§5a).
            self._show_display(st, display_key(self.preview_max_faces, counts, self.preview_detail))
        out = build_mesh_preview(
            st.mesh, st.uv,
            max_faces=self.preview_max_faces,
            shell_face_counts=counts,
            detail=self.preview_detail,
            # Painted: the filaments. Not painted but coloured face by face: those
            # colours, brought down to a few dozen the same way (see `_own_colours`).
            face_slots=st.paint["slots"] if st.paint else (self._own_colours(st) or (None,))[0],
            cache=self._preview_cache,
        )
        if self.lean_history:
            self._remember_display(st)
        return out

    def set_preview_detail(self, fraction=None) -> dict:
        """
        Choose how much of the model the viewport draws, as a fraction of its faces.

        None hands the choice back to Meshwright, which picks whatever keeps loading
        quick. Nothing about the model changes — this is the display only, and the
        result says exactly what is now on screen.
        """
        with self.lock:
            st = self._require()
            if fraction is None:
                self.preview_detail = None
            else:
                self.preview_detail = float(V.number(fraction, "detail", 0.01, 1.0, 1.0))

            with self._job("preview", "Rebuilding the viewport", faces=len(st.mesh.faces)):
                preview = self._build_preview(st)
            self._trim_history()

            detail = preview["detail"]
            self.log(f"Viewport now drawing {detail['faces_shown']:,} of "
                     f"{detail['faces_total']:,} triangles "
                     f"({detail['fraction'] * 100:.0f}%)", "ok")
            out = {"success": True, "state_id": st.id, "preview": preview, "detail": detail,
                   "gpu_key": self.gpu_key(st)}
            if "shell_face_counts" in preview:
                out["shell_face_counts"] = preview["shell_face_counts"]
            elif st.shells:
                out["shell_face_counts"] = list(st.shells.counts)
            return out

    # ------------------------------------------------------------------ jewellery
    def blender_status(self) -> dict:
        """Where Blender is, and whether it can actually be run."""
        from engine import settings
        from engine.blend_import import find_blender
        try:
            found = find_blender()
            return {"success": True, "found": True, "path": found,
                    "chosen": bool(settings.get("blender_path", ""))}
        except RuntimeError as why:
            return {"success": True, "found": False, "path": "", "reason": str(why),
                    "chosen": bool(settings.get("blender_path", ""))}

    def set_blender_path(self, path: str = "") -> dict:
        """
        Remember where Blender is. An empty path goes back to searching for it.

        Checked before it is stored: being told the wrong path and finding out at
        the end of a job is worse than being told now.
        """
        from engine import settings
        from engine.blend_import import blender_path
        wanted = str(path or "").strip().strip('"')
        if wanted and not blender_path(wanted):
            raise ServiceError("That is not a Blender executable. Pick blender.exe itself, "
                               "usually in Program Files\\Blender Foundation.")
        settings.put("blender_path", wanted or None)
        self.log(f"Blender: {wanted}" if wanted else "Blender: back to searching for it")
        return self.blender_status()

    def measure_ring(self) -> dict:
        """Everything a jeweller would check. Changes nothing."""
        from engine import jewellery
        with self.lock:
            st = self._require()
            try:
                found = jewellery.measure(st.mesh)
            except jewellery.NotARing as why:
                raise ServiceError(str(why))
            found["rules"] = jewellery.CASTING
            self.log(f"Ring: bore {found['bore_min_mm']}–{found['bore_max_mm']} mm, "
                     f"size ISO {found['iso_size']} (US {found['us_size']})",
                     "warn" if found["out_of_round"] or found["too_thin"] else "ok")
            return {"success": True, "state_id": st.id, "ring": found}

    def fix_ring(self, target_iso: float = 0.0, target_us: float = 0.0,
                 comfort: bool = True, bevel_mm: float = 0.15,
                 min_thickness_mm: float = 0.0, scale_percent: float = 100.0,
                 repair_first: bool = True) -> dict:
        """
        Put the ring right: repair the mesh, then hand it to Blender for the
        geometry a triangle mesh cannot fix well — a true, sized, comfort-fit bore
        and edges taken off without losing the engraving.
        """
        from engine import jewellery
        with self.lock:
            st = self._require()
            circumference = 0.0
            if target_us:
                circumference = jewellery.circumference_for_us(
                    V.number(target_us, "target_us", 0.5, 20.0, 7.0))
            elif target_iso:
                circumference = V.number(target_iso, "target_iso", 35.0, 90.0, 54.0)
            bevel = V.number(bevel_mm, "bevel_mm", 0.0, 2.0, 0.15)
            wanted_wall = V.number(min_thickness_mm, "min_thickness_mm", 0.0, 10.0, 0.0)
            scale = V.number(scale_percent, "scale_percent", 90.0, 115.0, 100.0)

            if repair_first:
                self.log("Repairing the mesh before the ring is corrected")
                repaired = self.repair(strict_watertight=True, force=True)
                if not repaired.get("success"):
                    return repaired
                st = self._require()

            try:
                before = jewellery.measure(st.mesh)
            except jewellery.NotARing as why:
                raise ServiceError(str(why))

            # Solidify grows the outside; the bore has just been made correct and must
            # not move. Only the shortfall is added, and only if there is one.
            thicken = 0.0
            if wanted_wall and before.get("thinnest_wall_mm") is not None:
                shortfall = wanted_wall - before["thinnest_wall_mm"]
                if shortfall > 0.01:
                    thicken = round(shortfall, 3)

            with self._job("fix_ring", "Correcting the ring in Blender",
                           faces=len(st.mesh.faces)):
                try:
                    fixed, report = jewellery.fix(
                        st.mesh, target_circumference_mm=circumference, comfort=bool(comfort),
                        bevel_mm=bevel, thicken_mm=thicken, scale_percent=scale, log=self.log)
                except RuntimeError as why:
                    raise ServiceError(str(why))

            after = jewellery.measure(fixed)
            if circumference and after["ovality_mm"] > jewellery.OVALITY_NOTICE_MM:
                # Cutting a bore can only take metal away, so a bore already wider
                # than the size asked for stays where it is. Say so; do not let a
                # ring that is still oval pass as corrected.
                self.log(
                    f"The bore is still {after['ovality_mm']:.2f} mm out of round: it was already "
                    f"wider than ISO {after['iso_size']:.0f} in places, and rounding those would "
                    f"mean adding metal. Size ISO {after['round_from_iso']:.0f} "
                    f"(US {after['round_from_us']:.1f}) or larger comes out truly round.", "warn")

            detail = {"iso_size": after["iso_size"], "us_size": after["us_size"],
                      "ovality_mm": after["ovality_mm"], "thickened_mm": thicken,
                      "scale_percent": scale}
            result = self._commit(fixed, "fix_ring", detail, guard=False)
            result["ring"] = after
            result["ring_before"] = before
            result["blender"] = report
            return result

    # ------------------------------------------------------------------ printability
    def printers(self) -> dict:
        """Every machine on offer, and which of them a slicer on this PC knows about."""
        from engine import printers as P
        return {"success": True, **P.catalogue()}

    # ---------------------------------------------------------------- my printers
    def list_my_printers(self) -> dict:
        """The printers this person owns: nickname, the catalogue machine, nozzle, spools, prices."""
        from engine import my_printers as MY
        return {"success": True, "printers": MY.listing()}

    def save_my_printer(self, printer: dict, merge: bool = False) -> dict:
        """Add one of my printers, or change it (same id). Every field checked; refused in
        words. `merge`: fields not given keep what was kept."""
        from engine import my_printers as MY
        try:
            out = MY.save(printer, merge=bool(merge))
        except MY.MyPrinterError as why:
            raise ServiceError(str(why))
        self.log(f"My printers: kept {out['printer']['nickname']}", "ok")
        return {"success": True, **out}

    def remove_my_printer(self, printer_ref: str) -> dict:
        """Forget one of my printers, by id or nickname."""
        from engine import my_printers as MY
        try:
            out = MY.remove(printer_ref)
        except MY.MyPrinterError as why:
            raise ServiceError(str(why))
        self.log("My printers: removed one", "ok")
        return {"success": True, **out}

    # ---------------------------------------------------------------- cost and time
    @staticmethod
    def _calibration_key(profile: dict) -> str:
        return profile.get("id") or f"custom-{profile['technology']}"

    def _cost(self, st, printer_id, material, infill_percent, price_per_kg, price_per_litre, holds,
              layer_mm, nozzle_mm, scale_unit, purge_g, calibration=None):
        """(estimate, profile) for the current model; `calibration` None reads the saved one."""
        from engine import cost as C
        from engine import printers as P
        from engine import settings as SETTINGS

        printer_id = str(printer_id or "")[:120]
        profile = P.profile(printer_id=printer_id,
                            nozzle_mm=V.number(nozzle_mm, "nozzle_mm", 0.0, 5.0, 0.0),
                            layer_mm=V.number(layer_mm, "layer_mm", 0.0, 2.0, 0.0))
        machine = P.find(printer_id) if printer_id else None
        if machine:
            self._panel_printer = machine["id"]     # what an empty cmyk_tools(printer_id) means
        unit = V.choice(scale_unit, "scale_unit", ("mm", "cm", "in"), "mm")
        if calibration is None:
            calibration = (SETTINGS.get("cost_calibration") or {}).get(self._calibration_key(profile)) or {}
        resin = profile["technology"] == "resin"
        changes, change = 0, C.change_kind(machine)
        if resin and st.fur:
            raise ServiceError("The applied fur is for filament printing. Choose a filament printer to estimate it.")
        fur = self._fur_metrics(st) if st.fur else None
        if fur:
            unit = st.fur["scale_unit"]
        if not resin and (st.paint is not None or fur):
            plan = self.filament_changes(holds=holds, layer_mm=profile["layer_mm"], scale_unit=unit,
                                         printer_id=printer_id)["plan"]
            changes = plan["changes"]
        purge = float(V.number(purge_g, "purge_g", -1.0, 50.0, -1.0))
        flushed = (plan.get("purge") or {}) if changes else {}
        if purge < 0 and flushed.get("changes"):
            # Each change priced by its own pair of colours, weighed in this material.
            density = C.MATERIALS.get(str(material or "PLA")[:12].upper()) or C.MATERIALS["PLA"]
            purge = float(flushed["mm3"]) / 1000.0 * density / max(1, changes)
        try:
            found = C.estimate(
                st.mesh, technology=profile["technology"], nozzle_mm=profile["unit_mm"],
                layer_mm=(fur and fur["layer_mm"]) or profile["layer_mm"], mm_per_unit=UNITS.UNITS[unit][1],
                material=str(material or "PLA")[:12],
                infill_percent=V.number(infill_percent, "infill_percent", 0.0, 100.0, C.DEFAULT_INFILL),
                # An empty price box: the price kept with one of My printers, if any.
                price_per_kg=V.number(price_per_kg, "price_per_kg", 0.0, 100000.0, 0.0)
                or float((machine or {}).get("price_per_kg") or 0.0),
                price_per_litre=V.number(price_per_litre, "price_per_litre", 0.0, 100000.0, 0.0)
                or float((machine or {}).get("price_per_litre") or 0.0),
                speed=C.speed_class(machine), changes=changes, change=change,
                purge_g=None if purge < 0 else purge, calibration=calibration, fur=fur)
        except C.NotEstimable as why:
            raise ServiceError(str(why))
        found["printer"] = profile["name"]
        if fur:
            found["fur"]["load"] = plan["load"]
            found["fur"]["by_hand"] = plan["by_hand"]
            found["notes"].append(f"Includes applied fur at the saved model unit ({unit}). "
                                  "Use Save fur 3MF for this print.")
            if fur["layer_mm"]:
                found["notes"].append(f'Bridge hair uses {fur["layer_mm"]:g} mm layers with a '
                                      f'{fur["first_mm"]:g} mm first layer.')
            if plan["by_hand"]:
                found["notes"].append(f'Allow for about {plan["by_hand"]} manual filament changes.')
        return found, profile

    def estimate_cost(self, printer_id: str = "", material: str = "PLA", infill_percent: float = 15.0,
                      price_per_kg: float = 0.0, price_per_litre: float = 0.0, holds: int = 0,
                      layer_mm: float = 0.0, nozzle_mm: float = 0.0, scale_unit: str = "mm",
                      purge_g: float = -1.0) -> dict:
        """
        Material, money and time to print the current model on one printer: grams and
        metres of filament (or millilitres of resin), what that costs at the price
        given, and roughly how long it runs, each with how far off it may be.
        A painted model adds its filament changes (purge and swap time). Changes nothing.
        """
        with self.lock:
            st = self._require()
            found, _ = self._cost(st, printer_id, material, infill_percent, price_per_kg, price_per_litre,
                                  holds, layer_mm, nozzle_mm, scale_unit, purge_g)
            self._last_cost = (st.id, found)
            return {"success": True, "state_id": st.id, "estimate": found}

    def compare_printers(self, printer_ids=None, material: str = "PLA", infill_percent: float = 15.0,
                         scale_unit: str = "mm", price_per_kg: float = 0.0, price_per_litre: float = 0.0) -> dict:
        """
        The current model on several printers side by side (up to 8; none given = My
        printers): fits the plate, detail finer than each can make, colours against its
        slots, material, money and time; and which to use, with the reason. A price given is
        used for printers with none of their own (one of My printers keeps its own). Changes nothing.
        """
        from engine import compare as CMP
        from engine import printers as P

        with self.lock:
            st = self._require()
            if isinstance(printer_ids, str):
                printer_ids = [printer_ids]
            ids = [str(i or "").strip().lower()[:120] for i in (printer_ids or []) if str(i or "").strip()]
            notes = []
            if not ids:
                ids = list(P.catalogue().get("mine") or [])
                if len(ids) > CMP.MAX_PRINTERS:
                    notes.append(f"You have {len(ids)} printers in My printers; the first {CMP.MAX_PRINTERS} "
                                 "are compared. Choose the printers to compare others.")
                    ids = ids[:CMP.MAX_PRINTERS]
            ids = list(dict.fromkeys(ids))
            if not ids:
                raise ServiceError("Choose the printers to compare, or add your own printers to My printers "
                                   "(Print check, ☆ Add to My printers) and they are compared for you.")
            if len(ids) > CMP.MAX_PRINTERS:
                raise ServiceError(f"Compare up to {CMP.MAX_PRINTERS} printers at a time.")
            unit = V.choice(scale_unit, "scale_unit", ("mm", "cm", "in"), "mm")
            if st.fur:
                unit = st.fur["scale_unit"]
            mm = float(UNITS.UNITS[unit][1])
            prices = (float(V.number(price_per_kg, "price_per_kg", 0.0, 100000.0, 0.0)),
                      float(V.number(price_per_litre, "price_per_litre", 0.0, 100000.0, 0.0)))
            remembered = self._panel_printer
            with self._job("compare", f"Comparing {len(ids)} printer{'s' if len(ids) != 1 else ''}", faces=len(st.mesh.faces)):
                # Shared by every printer: the parts' sizes and one measurement of wall thickness.
                _, lows, highs = self._parts(st)
                sizes = (highs - lows) * mm
                if st.fur:
                    sizes = [self._fur_metrics(st)["size_mm"]]
                    notes.append("Fit and cost include applied fur. Wall detail percentages describe the body.")
                raw = self._measured_walls(st)
                walls = None if raw is None else raw * mm
                rows = []
                try:
                    for printer_id in ids:
                        rows.append(self._compare_row(st, printer_id, material, infill_percent, unit, sizes,
                                                      walls, prices))
                finally:
                    self._panel_printer = remembered       # comparing is not choosing
            best = CMP.recommend(rows)
            if walls is None:
                notes.append("Detail could not be measured: the model is not a closed solid. Press Repair, "
                             "then compare again.")
            self.log(f"Compared {len(rows)} printers: {best['why']}", "ok" if best["best"] else "warn")
            return {"success": True, "state_id": st.id, "rows": rows, **best, "notes": notes}

    def _compare_row(self, st, printer_id, material, infill_percent, unit, sizes, walls, prices=(0.0, 0.0)) -> dict:
        from engine import compare as CMP
        from engine import printers as P

        try:
            profile = P.profile(printer_id=printer_id)
        except (P.PrinterGone, V.ValidationError) as why:
            return {"id": printer_id, "name": printer_id, "error": str(why)}
        machine = P.find(printer_id) or {}
        if not machine:
            return {"id": printer_id, "name": printer_id,
                    "error": "That printer is not in the list. Choose it again in Print check."}
        if st.fur and profile["technology"] == "resin":
            return {"id": printer_id, "name": profile["name"],
                    "error": "The applied fur requires a filament printer."}
        row = {"id": machine["id"], "name": profile["name"], "technology": profile["technology"],
               "mine": bool(machine.get("mine")), "fit": CMP.fit(sizes, profile.get("build_mm")),
               "detail": CMP.detail(walls, profile)}
        resin = profile["technology"] == "resin"
        if (st.paint is not None or st.fur) and not resin:
            try:
                plan = self.filament_changes(holds=0, layer_mm=profile["layer_mm"], scale_unit=unit,
                                             printer_id=machine["id"])["plan"]
                row["colours"] = {"used": plan["filaments"], "holds": plan["holds"], "by_hand": plan["by_hand"],
                                  "changes": plan["changes"], "purge_g": (plan.get("purge") or {}).get("grams")}
            except ServiceError as why:
                row["colours"] = {"note": str(why)}
        elif st.paint is not None:
            row["colours"] = {"used": 1, "holds": 1, "by_hand": 0, "changes": 0,
                              "note": "A resin printer prints one colour: paint it afterwards."}
        try:
            # The printer's own price first (one of My printers), else the one given.
            per_kg = float(machine.get("price_per_kg") or 0.0) or prices[0]
            per_litre = float(machine.get("price_per_litre") or 0.0) or prices[1]
            est, _ = self._cost(st, machine["id"], material, infill_percent, per_kg, per_litre, 0, 0.0, 0.0,
                                unit, -1.0)
            row["estimate"] = {k: est.get(k) for k in ("grams", "ml", "cost", "seconds", "duration",
                                                       "purge_g", "band", "calibrated", "technology")}
        except ServiceError as why:
            row["estimate"] = None
            row["estimate_error"] = str(why)
        return row

    def calibrate_cost(self, slicer_grams: float = 0.0, slicer_minutes: float = 0.0, printer_id: str = "",
                       material: str = "PLA", infill_percent: float = 15.0, price_per_kg: float = 0.0,
                       price_per_litre: float = 0.0, holds: int = 0, layer_mm: float = 0.0,
                       nozzle_mm: float = 0.0, scale_unit: str = "mm", purge_g: float = -1.0) -> dict:
        """
        Teach the estimate what your slicer said for this model (grams of the model, and
        print time in minutes), so later estimates on the same printer come much closer.
        """
        from engine import cost as C
        from engine import settings as SETTINGS

        with self.lock:
            st = self._require()
            grams = float(V.number(slicer_grams, "slicer_grams", 0.0, 100000.0, 0.0))
            minutes = float(V.number(slicer_minutes, "slicer_minutes", 0.0, 100000.0, 0.0))
            if not grams and not minutes:
                raise ServiceError("Type the grams or the print time your slicer shows for this model.")
            args = (printer_id, material, infill_percent, price_per_kg, price_per_litre, holds,
                    layer_mm, nozzle_mm, scale_unit, purge_g)
            current, profile = self._cost(st, *args)
            saved = dict(SETTINGS.get("cost_calibration") or {})
            key = self._calibration_key(profile)
            try:
                factors = C.calibration_from(current, grams, minutes, before=saved.get(key))
            except C.NotEstimable as why:
                raise ServiceError(str(why))
            saved[key] = factors
            SETTINGS.put("cost_calibration", saved)
            found, _ = self._cost(st, *args, calibration=factors)
            self._last_cost = (st.id, found)
            self.log(f"Cost estimate for {profile['name']} calibrated to your slicer", "ok")
            return {"success": True, "state_id": st.id, "estimate": found, "calibration": factors}

    def reset_cost_calibration(self, printer_id: str = "") -> dict:
        """Forget what the slicer said for this printer; estimates go back to the defaults."""
        from engine import printers as P
        from engine import settings as SETTINGS

        profile = P.profile(printer_id=str(printer_id or "")[:120])
        saved = dict(SETTINGS.get("cost_calibration") or {})
        saved.pop(self._calibration_key(profile), None)
        SETTINGS.put("cost_calibration", saved)
        return {"success": True}

    def slicers(self) -> dict:
        """The slicers installed on this PC, filament first. Changes nothing."""
        from engine import slicers as S
        return {"success": True, "slicers": S.find()}

    def open_in_slicer(self, slicer_id: str, scale_unit: str = "mm", align_origin: bool = True,
                       full=None) -> dict:
        """
        Save a copy of the model for a slicer and start that slicer with it.

        A filament slicer gets a 3MF, painted when the model is (so it opens with its
        filaments); a resin slicer gets an STL. A model painted in full colour is saved
        the way Export full colour saves it, so the slicer mixes its colours: Bambu
        Studio gets its mixed filaments, PrusaSlicer its ColorMix extruders, and the
        others layer bands (or dithered patches, when those were chosen). `full` is the
        settings chosen under Export full colour ({printer_id, method, layer_mm,
        first_layer_mm, backing, inks, segment_mm}); without it, the paint's own
        filaments, white or black under each colour where they can be, and the default
        heights. The copy goes in Meshwright's own "For slicer" folder, cleared after
        two weeks: saving the project is the slicer's job, and Export file is there for
        a copy to keep.
        """
        from engine import slicers as S

        slicer = S.get(str(slicer_id or "")[:60])
        if slicer is None:
            raise ServiceError("That slicer was not found on this PC. It may have been uninstalled: "
                               "install it again, or use Export file and open the file yourself.")
        with self.lock:
            st = self._require()
            fmt = slicer["format"]
            path = os.path.join(S.handoff_folder(), self.default_fixed_export_name(f".{fmt}"))
            in_full = fmt == "3mf" and st.paint is not None and st.paint.get("mode") == "full"
            # Colours shown but never painted (a textured model, or a 3MF reopened) are not in
            # a plain 3MF: the slicer would open the model in one filament without a word.
            unpainted = fmt == "3mf" and st.paint is None and self._colour_source(st) is not None
            remembering, self.remember_saves = self.remember_saves, False
            full_colour = None
            try:
                if in_full:
                    full_colour = self._full_for_slicer(slicer, path, scale_unit, full)
                    saved = {"result": None}
                else:
                    saved = self.export_model(path, fmt, scale_unit, align_origin)
            finally:
                self.remember_saves = remembering
            try:
                started = S.launch(slicer, path)
            except S.SlicerError as why:
                raise ServiceError(str(why))
            note = None
            if self._plate_layout(self.current) is not None and \
                    self._plates_used(self.current, UNIT_MM.get(scale_unit)) > 1:
                note = OPEN_PLATES_NOTE
                self.log(note, "info")
            if started.get("started"):
                self.log(f"Opened in {slicer['name']}: {os.path.basename(path)}", "ok")
            else:
                self.log(f"Would open {os.path.basename(path)} in {slicer['name']} (trial run, nothing started)", "info")
            self.history.append({"operation": "open_in_slicer", "slicer": slicer["name"], "path": path,
                                 "time": time.strftime("%H:%M:%S")})
            out = {"success": True, "slicer": {k: slicer[k] for k in ("id", "name", "kind", "format")},
                   "path": path, "started": bool(started.get("started")), "result": saved.get("result")}
            if note:
                out["plates_note"] = note
            if full_colour is not None:
                out["full_colour"] = full_colour
            if unpainted:
                out["colour_note"] = (f"{slicer['name']} gets this model in one filament: its colours are shown "
                                      "but not painted yet. To print them, Make full colour (or Reduce colours) "
                                      "under Colour printing, then open it in the slicer again.")
                self.log(out["colour_note"], "warn")
            return out

    def _full_for_slicer(self, slicer, path, scale_unit, chosen) -> dict:
        """Write a full-colour paint for `slicer` (the lock is held): open_in_slicer's half of it."""
        chosen = chosen if isinstance(chosen, dict) else {}
        allowed = SLICER_FULL_METHODS.get(slicer.get("slicer") or slicer["id"], OTHER_FULL_METHODS)
        asked = str(chosen.get("method") or "").strip().lower()
        method = asked if asked in allowed else allowed[0]
        backing = str(chosen.get("backing") or "").strip().lower() or ("matched" if method == "mixed" else "auto")
        if backing == "matched" and method != "mixed":
            backing = "auto"

        def save(how):
            return self.export_full_colour(
                path, str(chosen.get("printer_id") or ""), method, chosen.get("layer_mm") or 0.0,
                chosen.get("first_layer_mm") or 0.0, how, scale_unit,
                None if chosen.get("printer_id") else chosen.get("inks"),
                (chosen.get("segment_mm") or 0.0) if method == "dither" else 0.0)

        notes = []
        if backing == "matched" and not self._has_white_and_black(chosen):
            # White or black under each colour needs a tool of each; one backing is the next best.
            backing = "auto"
            notes.append("White or black under each colour needs a tool holding white and one holding black, "
                         "so one backing was used.")
        res = save(backing)
        if asked and asked != method:
            words = {"mixed": "Bambu Studio's mixed filaments", "prusa": "PrusaSlicer's ColorMix",
                     "bands": "layer bands", "dither": "dithered patches"}
            notes.append(f"Saved as {words[method]}, the way {slicer['name']} mixes colours, not as "
                         f"{words.get(asked, asked)}.")
        for line in notes:
            self.log(line, "info")
        return dict(res, notes=notes + list(res["notes"]), backing_asked=backing)

    def _has_white_and_black(self, chosen) -> bool:
        """Whether the filaments a full-colour save would use (as export_full_colour picks
        them) include a white and a black, as white or black under each colour needs."""
        from engine.cmyk import export as MIXOUT
        from engine.cmyk import plan as MIX
        from engine.cmyk import tools as TOOLS

        if chosen.get("printer_id"):
            _, tools = self._mix_tools(chosen["printer_id"])
        elif chosen.get("inks"):
            try:
                given = MIX._inks(chosen["inks"])
            except ValueError:
                return False
            tools = TOOLS.from_inks(given, TOOLS.default_tools(None)["change"])
        else:
            _, _, _, tools = self._paint_tools(self.current.paint)
        try:
            MIXOUT.matched_backing(tools, [])
        except MIXOUT.ExportError:
            return False
        return True

    def printability(self, printer_id: str = "", technology: str = "", pixel_um: float = 0.0,
                     nozzle_mm: float = 0.0, layer_mm: float = 0.0, thorough: bool = False) -> dict:
        """
        Measure the current model against one printer. Reports; changes nothing.

        Whether anything is done about what it finds is the person's decision, so
        this never touches the mesh and never creates a state.
        """
        from engine import printability as PA
        from engine import printers as P

        with self.lock:
            st = self._require()
            profile = P.profile(
                printer_id=str(printer_id or "")[:120],
                technology=V.choice(technology, "technology", ("", "resin", "fdm"), "") if technology else "",
                pixel_um=V.number(pixel_um, "pixel_um", 0.0, 500.0, 0.0),
                nozzle_mm=V.number(nozzle_mm, "nozzle_mm", 0.0, 5.0, 0.0),
                layer_mm=V.number(layer_mm, "layer_mm", 0.0, 2.0, 0.0))
            if profile["id"]:
                self._panel_printer = profile["id"]     # what an empty cmyk_tools(printer_id) means
            label = f"Checking against {profile['name']}"
            with self._job("printability", label, faces=len(st.mesh.faces)):
                try:
                    # A model in separate parts fits when each part does: they can go on plates of their own.
                    _, lows, highs = self._parts(st)
                    sizes = (highs - lows) if len(lows) > 1 else None
                    mesh = st.mesh
                    fur = self._fur_metrics(st) if st.fur else None
                    if fur:
                        sizes = [fur["size_mm"]]
                        if fur["mm"] != 1:
                            mesh = st.mesh.copy().apply_scale(fur["mm"])
                    report = PA.check(mesh, profile, thorough=bool(thorough), part_sizes=sizes)
                    if fur:
                        from engine import fur_print
                        for issue in report["issues"]:
                            loc = issue.get("location")
                            if loc and fur["mm"] != 1:
                                for key in ("points", "center"):
                                    loc[key] = (np.asarray(loc[key]) / fur["mm"]).tolist()
                        plan = None if profile["technology"] == "resin" else self.filament_changes(
                            printer_id=profile["id"], layer_mm=profile["layer_mm"])["plan"]
                        fur_print.check(report, fur, plan)
                except PA.NotMeasurable as why:
                    raise ServiceError(str(why))
            lost = report.get("missing_share")
            self.log(f"{profile['name']}: {report['verdict']}"
                     + (f" — {lost:.1%} of the model is finer than {profile['min_feature_mm']:.3f} mm"
                        if lost else ""),
                     "warn" if not report["printable"] else "ok")
            for doubt in report["doubts"]:
                self.log(f"Not confirmed: {doubt}", "warn")
            return {"success": True, "state_id": st.id, "report": report}

    def close(self, keep_recovery: bool = False, reason: str = "update"):
        """
        End the session. Without `keep_recovery` the model's files go: it was closed on
        purpose (a tab closed, a script finished). With it (Meshwright's window closed,
        normally or to update: `reason` "quit" or "update") the model's last change is
        written and its folder stays, whole: undo, redo, colours, paint and textures
        included, and the next start brings it back (docs/design/MODEL_TABS.md §5f).
        If that last write fails, the copy from the change before stays: nothing is
        deleted on the way out.
        """
        if self._batch is not None:
            # A batch helper outliving the window would go on working where no one can stop it.
            self._batch.stop()
            self._batch.wait(10)
        store = self.store
        if store is not None and keep_recovery and self._states:
            # Not waited for longer than this: an operation still running when the window
            # closes is not part of the model yet, and the copy before it is whole.
            if not store.flush(timeout=10.0):
                self.log("The very last change to this model could not be saved before closing; "
                         "the one before it was, and comes back next time.", "warn")
            # Never waits on an operation still running: the pictures are only a head start.
            if self.lock.acquire(timeout=1.0):
                try:
                    self.save_ui_payload()
                finally:
                    self.lock.release()
            COMPACTOR.forget(self)
            if self._park is not None:
                self._park.freeze()
            store.leave_for_recovery(reason)
            return
        with self.lock:
            self._park_reset()
        if store is not None:
            store.close(delete=True)
