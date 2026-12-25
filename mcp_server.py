"""
Meshwright MCP server — Geekatplay Studio, Vladimir Chopine

Exposes the mesh engine to MCP clients (Claude Desktop, Claude Code, IDEs, agents)
over stdio. Same engine.service.MeshService as the desktop app, so every call is
validated, guarded against regressions and undoable.

Installed program:  Meshwright.exe --mcp
From source:        .venv\\Scripts\\python mcp_server.py      (or run-mcp.bat)
Setup for Claude:   Meshwright's About panel shows the exact lines for this PC, and can
                    add them to Claude Desktop itself. See docs/MCP.md.
"""
import atexit
import base64
import contextlib
import json
import os
import shutil
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import anyio
    from mcp.server.mcpserver import Context, MCPServer
    from mcp.server.mcpserver.utilities.types import Image
    from mcp.types import ToolAnnotations
except ImportError as missing:                       # pragma: no cover - depends on the install
    sys.stderr.write(
        "Meshwright's MCP server needs the 'mcp' package, version 2 or newer.\n"
        "Install it with:  .venv\\Scripts\\python -m pip install \"mcp>=2\"\n"
        f"({missing})\n")
    raise SystemExit(1)

from engine import filament_fit, i18n, knowledge
from engine import memory as _memory
from engine.service import ServiceError
from engine.validation import ValidationError
from engine.version import __version__
from engine.workspace import Workspace

# Always English, whatever language the window speaks: an AI assistant reads every word
# here and answers the person in their own language. Helper processes follow it.
i18n.set_language("en")

INSTRUCTIONS = """\
Meshwright checks and fixes 3D models for printing, and saves them for printers, games and the web.
It works in millimetres with Z up. Every change is a numbered state: undo, redo and revert are
always available, and a change that would make the model measurably worse is refused (pass
force=true only when the person asks for it).

It can hold several models at once, each with its own undo history. Every tool works on the
active model, and every result names it (model_id, model_name). open_model opens another model
and makes it active; use_model switches; list_models shows what is open; close_model closes one.
load_model replaces the active model. Models you are not using may be put away on disk to save
memory; they come back when used.

A good order of work:
1. load_model (or inspect_file first for a file with many objects), then read the issues and score.
2. snapshot to look at it. You cannot see Meshwright's window; this is how you see the model.
3. repair, then fix what is left: fix_slivers, remove_shells / keep_shells, scale_info + fix_scale
   (a file made in cm, m or inches) or set_size,
   check_walls + thicken_walls, check_printer for one machine.
   A bumpy or rippled surface: smooth (strength 0.01..1; it does not shrink the model).
   Only one part of it: smooth_area (the faces round a point), then smooth(faces=...).
4. For a lighter model: simplify (by fraction) or retopologize (to a face count); rebake=true keeps the texture.
5. For multi-colour printing: colour_info, reduce_colours, then recolour / merge_colours / set_filament_colour.
   To print a textured model in many colours by mixing cyan, magenta, yellow, white and black:
   make_full_colour, mix_preview, then export_full_colour (tell the person its slicer_steps).
   To mix colours from a few filaments: cmyk_tools, mix_preview, then export_mixed_3mf (and tell the
   person its slicer_steps); make_mixing_card prints a card to check the colours on their printer, and
   read_mixing_card + fit_mixing_calibration fit the colours to that card once it is measured.
   For one or more skins and the inside in filaments of their own, or a coat added on the outside (soft TPU over
   hard PLA): material_preview, then export_materials (and tell the person its advice).
6. Save: export_model (stl, 3mf, obj, obj_colours, obj_quads, glb, gltf, ply, off), export_textures, make_model_pack.
A whole folder: batch_fix_folder starts it in the background; check batch_status every so often.
Results are JSON with success, a state_id and a short log of what was done. Big models take
minutes for repair and retopology; progress is reported while they run.
"""

mcp = MCPServer("Meshwright", version=__version__, instructions=INSTRUCTIONS)

_log_lines: list[str] = []
_status: dict = {}
_one_at_a_time = threading.Lock()                   # each result carries its own log


def _log(message: str, level: str = "info"):
    _log_lines.append(f"[{level}] {message}")
    if len(_log_lines) > 500:
        del _log_lines[:-500]


def _progress(**kw):
    if kw.get("state") == "start":
        _status.update(label=kw.get("label"), eta=kw.get("eta_text"))
    elif kw.get("state") in ("done", "error"):
        _status.update(label=None, eta=None)


MCP_PREFIX = "meshwright-mcp-"


class AssistantWorkspace(Workspace):
    """
    The assistant's own open models (docs/design/MODEL_TABS.md §4.6, decision Q8: this
    process never sees the window's tabs).

    Tools were written against one MeshService as `service.repair(...)`, and so were
    scripts and tests. Any name the workspace does not have itself is therefore passed
    to the active model's service. A method is looked up again on every call rather
    than bound when it is fetched: a reference held across `use_model` must act on the
    model that is active when it runs, not on the one that was active when it was
    taken, or a repair would land on a model the assistant has moved away from.

    Everything on disk lives under `park_root`, which goes when the server ends.
    """

    def __getattr__(self, name):
        # Only reached for names the workspace lacks. Private names never pass through:
        # an attribute read before __init__ has set it must fail, not recurse.
        if name.startswith("_"):
            raise AttributeError(name)
        value = getattr(self.active_service(), name)
        if not callable(value):
            return value

        def on_active_model(*args, **kwargs):
            return getattr(self.active_service(), name)(*args, **kwargs)
        on_active_model.__name__ = name
        on_active_model.__doc__ = getattr(value, "__doc__", None)
        return on_active_model

    def clear(self) -> dict:
        """Close every model: the server as it was when it started."""
        closed = []
        for info in self.list():
            self.close_tab(info["id"])
            closed.append(info["name"])
        if not closed:
            return self.active_service().clear()
        return {"success": True, "cleared": True, "closed": closed}

    def close(self, keep_recovery: bool = False) -> None:
        try:
            super().close(keep_recovery=keep_recovery)
        finally:
            if self.park_root:
                shutil.rmtree(self.park_root, ignore_errors=True)


def make_workspace(**kw) -> AssistantWorkspace:
    """
    A workspace with no crash-recovery snapshots (an assistant's session is not the
    person's unsaved work, and a server ended by its client never gets to tidy them
    away), and one temporary folder for every model's undo and park files.

    A server its client killed cannot delete that folder, so each start removes ones
    left by servers that are gone (engine/park.py's rule: over a day old, owner not
    running; an assistant's session can sit idle for hours and must keep its undo).
    """
    from engine import park
    with contextlib.suppress(Exception):         # tidying must never stop the server starting
        park.sweep_stale(prefix=MCP_PREFIX)
    try:
        root = park.temporary_root(prefix=MCP_PREFIX)
    except OSError:
        root = None                              # each model makes its own temp folder, as before
    if root:
        atexit.register(shutil.rmtree, root, True)   # a close() that never ran (an import, a test)
    return AssistantWorkspace(log=_log, progress=_progress, autosave=False, park_root=root, **kw)


service = make_workspace()


def _strip(res: dict) -> dict:
    """
    Tool results must be small.

    The mesh preview is binary geometry, and the texture block used to carry every
    map as base64 — a repair on a textured model returned 9 MB, which is no use to
    an assistant working through a context window. Both are dropped; the texture
    summary that remains says what exists without the pixels.
    """
    res = dict(res)
    for key in ("preview", "uv_layout", "png_base64", "shell_face_counts", "fur_recipe"):
        res.pop(key, None)
    picture = res.get("picture")
    if isinstance(picture, dict) and "overlay_png" in picture:
        res["picture"] = {k: v for k, v in picture.items() if k != "overlay_png"}
    textures = res.get("textures")
    if isinstance(textures, dict):
        res["textures"] = {k: v for k, v in textures.items()
                           if k in ("has_textures", "has_uv", "channels")}
    return res


def _stamp(out: dict, began) -> None:
    """
    Say which model a result is about. The workspace calls it a tab (`tab_id`); an
    assistant knows it as a model. A result that names its tab (an open, a switch) is
    about that one; otherwise it is about the model that was active when the call
    began, or, if that one was just closed, the one active now.
    """
    tid = out.pop("tab_id", None) or began
    tab = service.tabs.get(tid) if tid else None
    if tab is None and service.active_id:
        tab = service.tabs.get(service.active_id)
    if tab is None:
        return
    out["model_id"], out["model_name"] = tab.id, tab.name
    if out.get("success") and "state_id" in out:
        try:
            service.touched(tab.id)              # it may hold more now; another model may be put away
        except Exception:                        # noqa: BLE001 - bookkeeping must not fail an operation
            pass


def _call_raw(fn, *args, heavy=None, about_model=True, **kwargs) -> dict:
    """
    One tool call. `heavy` names an operation that takes seconds to minutes and
    gigabytes at its peak: it holds the workspace's gate, which first puts other
    models away on disk if memory is short. Every call here already runs one at a
    time, so the gate never makes anything wait; it is only ever taken under
    `_one_at_a_time` and before any model's lock, and the parking thread never
    takes it, so it cannot deadlock.
    """
    with _one_at_a_time:
        _log_lines.clear()
        began = service.active_id
        try:
            with service.heavy_op(heavy) if heavy else contextlib.nullcontext():
                out = fn(*args, **kwargs)
        except (ServiceError, ValidationError) as e:
            out = {"success": False, "error": str(e)}
        except Exception as e:                       # noqa: BLE001 - an engine fault must not end the conversation
            out = {"success": False, "error": i18n.t("engine.app.no_memory") if _memory.ran_out(e) else
                                              f"Meshwright hit an unexpected problem ({type(e).__name__}: {e}). "
                                              "The model is as it was before this step; undo is still available."}
        out = dict(out) if isinstance(out, dict) else {"success": True, "result": out}
        if about_model:
            _stamp(out, began)
        out["log"] = list(_log_lines)
        return out


def _call(fn, *args, **kwargs) -> str:
    return json.dumps(_strip(_call_raw(fn, *args, **kwargs)), indent=1, default=str)


HEARTBEAT_S = 5.0


async def _run(ctx, fn, *args, raw=False, heavy=None, about_model=True, **kwargs):
    """
    Run an engine call off the event loop, telling the client it is still working.

    Repair on a model of millions of faces takes minutes, and clients give up on a
    silent tool after about a minute. Progress notifications every few seconds keep
    the call alive and show the person what is happening.
    """
    done = anyio.Event()

    async def heartbeat():
        beats = 0
        while not done.is_set():
            with anyio.move_on_after(HEARTBEAT_S):
                await done.wait()
            if done.is_set() or ctx is None:
                return
            beats += 1
            label = _status.get("label") or "Working"
            eta = _status.get("eta")
            message = f"{label} ({beats * HEARTBEAT_S:.0f} s" + (f", expected {eta})" if eta else ")")
            with contextlib.suppress(Exception):     # a client that cannot take progress still gets the result
                await ctx.report_progress(beats, None, message)

    worker = _call_raw if raw else _call
    async with anyio.create_task_group() as tg:
        tg.start_soon(heartbeat)
        try:
            return await anyio.to_thread.run_sync(
                lambda: worker(fn, *args, heavy=heavy, about_model=about_model, **kwargs))
        finally:
            done.set()


def _hints(title, read_only=False, destructive=False, idempotent=False):
    return {"title": title, "annotations": ToolAnnotations(
        title=title, read_only_hint=read_only, destructive_hint=destructive,
        idempotent_hint=idempotent, open_world_hint=False)}


LOOK = {"read_only": True, "idempotent": True}      # reports; changes nothing
EDIT = {}                                           # a new state; undo takes it back
SAVE = {"destructive": True, "idempotent": True}    # writes a file, replacing one of the same name


# ====================================================================== opening
@mcp.tool(**_hints("Inspect a file before opening", **LOOK))
async def inspect_file(path: str, ctx: Context) -> str:
    """List what is inside a model file (objects, triangles, textures) without opening it.
    Use before load_model on a scene file with many objects, then pass the names to keep."""
    return await _run(ctx, service.inspect_parts, path, about_model=False)


@mcp.tool(**_hints("Open a model", **EDIT))
async def load_model(path: str, ctx: Context, keep: list[str] | None = None, model: str | None = None) -> str:
    """Open a 3D model (OBJ, FBX, GLB/GLTF, STL, PLY, 3MF, DAE, OFF, BLEND) and return full diagnostics:
    issues with severity, stats, pieces ('shells'), and a 0-100 readiness score. `keep` opens only
    the named objects (names from inspect_file). A ZIP is unpacked first (only model and texture
    files are taken out; nothing is run); when it holds several models, `model` names the one to
    open (the error lists them). Replaces the active model and its history; to keep it open as
    well, use open_model."""
    return await _run(ctx, service.open, path, keep, "replace", model=model)


@mcp.tool(**_hints("Open the demo model", **EDIT))
async def load_demo(ctx: Context) -> str:
    """Open Meshwright's built-in test object: a sphere with a hole and a loose cube. Useful to try things out.
    Replaces the active model."""
    return await _run(ctx, service.open_demo, "replace")


# ---------------------------------------------------------------------- several models
def _open_ids() -> str:
    listed = service.list()
    return ", ".join(f"{t['id']} ({t['name']})" for t in listed) or "none"


def _known(model_id: str) -> str:
    """The model's id if it is open; otherwise a plain sentence naming the ones that are."""
    service.list()                                   # a model loaded behind the workspace's back is adopted
    model_id = str(model_id or "").strip()
    if model_id not in service.tabs:
        raise ServiceError(f"No open model has the id '{model_id}'. Open now: {_open_ids()}. "
                           "list_models shows them.")
    return model_id


@mcp.tool(**_hints("Open models", **LOOK))
async def list_models(ctx: Context) -> str:
    """Every model open in this session: its model_id, name, file, faces, current state, whether it has
    been changed since it was opened, whether it is put away on disk to save memory (it comes back when
    used), and which one is active. Every other tool works on the active one."""
    def listing():
        models = [{"model_id": t["id"], "name": t["name"], "file_path": t["file_path"], "faces": t["faces"],
                   "state_id": t["state_id"], "changed": t["modified"], "on_disk": t["status"] == "parked",
                   "active": t["active"]} for t in service.list()]
        return {"success": True, "count": len(models), "active": service.active_id, "models": models}
    return await _run(ctx, listing, about_model=False)


@mcp.tool(**_hints("Open another model", **EDIT))
async def open_model(path: str, ctx: Context, keep: list[str] | None = None, model: str | None = None) -> str:
    """Open a model alongside the ones already open and make it the active one; the others keep their
    undo history. Takes the same files (ZIPs too), `keep` and `model` as load_model and returns the
    same diagnostics.
    A file already open (with the same `keep`) is made active instead of being opened twice
    (focused_existing). A model that has not been changed at all since it was opened is replaced by
    this one rather than kept beside it (`replaced` names it)."""
    def opening():
        before = {t["id"]: t["name"] for t in service.list()}
        res = service.open(path, keep, "new", model=model)
        tid = res.get("tab_id")
        if res.get("success") and tid in before and not res.get("focused_existing"):
            res["replaced"] = before[tid]
        return res
    return await _run(ctx, opening)


@mcp.tool(**_hints("Open a model from a web link", **EDIT))
async def open_link(url: str, ctx: Context, model: str | None = None, new_tab: bool = True) -> str:
    """Download a model (or a ZIP of models) from an http(s) link and open it, returning the same
    diagnostics as open_model. Only internet addresses are fetched (never this computer or the local
    network); Dropbox, GitHub and Google Drive share links are turned into their download links; a
    link to a web page (a Printables or Thingiverse model page) is refused with what to do instead.
    Size limit 2 GB. `model` picks one model from a ZIP that holds several (the error lists them).
    `new_tab=false` replaces the active model instead of opening beside it."""
    from engine import fetch as _fetch

    def opening():
        got = _fetch.download(url)
        try:
            res = service.open(got["path"], None, "new" if new_tab else "replace", model=model)
        except _fetch.ChooseModel as exc:
            # Downloaded once: choosing needs no second download.
            raise _fetch.FetchError(f"{exc} It is downloaded to {got['path']}: call open_model with that "
                                    "path and `model` set to one of these names.") from exc
        if isinstance(res, dict) and res.get("success"):
            res["downloaded"] = {"url": got["url"], "file": got["name"], "bytes": got["size"]}
        return res
    return await _run(ctx, opening)


@mcp.tool(**_hints("Show a model in the Meshwright window"))
async def show_in_window(path: str, ctx: Context) -> str:
    """Open a model file in the Meshwright window the person has open, in a tab of its own, so they
    can see it there (for example a file you just saved with export_model). The window must be open;
    the error says so when it is not. Models and ZIPs on this computer's own drives only. This does
    not change the models open here."""
    from engine import inbox as _inbox

    def showing():
        answer = _inbox.send(path, source="assistant")
        return {"success": True, "sent": answer.get("path", path), "message": answer.get("message", "")}
    return await _run(ctx, showing, about_model=False)


@mcp.tool(**_hints("Switch to another open model", idempotent=True))
async def use_model(model_id: str, ctx: Context) -> str:
    """Make an open model (a model_id from list_models) the active one, and return its diagnostics.
    Changes nothing in any model."""
    return await _run(ctx, lambda: service.switch(_known(model_id)))


# Not idempotent any more: with several open, calling it twice closes two models.
@mcp.tool(**_hints("Close a model", destructive=True))
async def close_model(ctx: Context, model_id: str = "") -> str:
    """Close one model (the active one if model_id is empty) and drop its undo history. Files on disk
    are not touched. If it was the active one, the next open model becomes active."""
    def closing():
        tid = _known(model_id) if str(model_id or "").strip() else service.active_id
        name = service.tabs[tid].name if tid in service.tabs else None
        res = dict(service.close_tab(tid))
        res.pop("active", None)
        res.update(closed_model_id=tid, closed_model_name=name, open_models=len(service.tabs),
                   tab_id=service.active_id)
        return res
    return await _run(ctx, closing)


# ====================================================================== looking
@mcp.tool(**_hints("Check the model", **LOOK))
async def analyze(ctx: Context) -> str:
    """Re-run diagnostics on the current model: issues with severity and locations, stats, readiness score."""
    return await _run(ctx, service.analyze)


@mcp.tool(**_hints("Picture of the model", **LOOK))
async def snapshot(ctx: Context, view: str = "iso", size: int = 768, save_to: str = "") -> list:
    """Draw the model from one side and return the picture, in the colours it would print in.
    view: front, back, left, right, top, bottom, iso, iso-back. size: 256-2048 pixels.
    save_to: optionally also write the PNG to this path. A check picture, not a beauty shot;
    the Model pack card in the app makes the high-resolution textured pictures."""
    out = await _run(ctx, service.snapshot, view, size, raw=True)
    png = out.pop("png_base64", None)
    if not png:
        return [json.dumps(_strip(out), indent=1)]
    data = base64.b64decode(png)
    if save_to:
        def save():
            from engine import validation as V
            target = V.output_path(save_to, ".png")
            with open(target, "wb") as fh:
                fh.write(data)
            return target
        try:
            out["saved_to"] = await anyio.to_thread.run_sync(save)
        except (ValidationError, OSError) as e:
            out["save_error"] = str(e)
    return [Image(data=data, format="png"), json.dumps(_strip(out), indent=1)]


@mcp.tool(**_hints("Printers Meshwright knows", **LOOK))
async def list_printers(ctx: Context, search: str = "") -> str:
    """The printers check_printer can measure against. With no search: the makers. With a search
    (maker or model, e.g. 'bambu a1' or 'saturn'): one line per matching machine, starting with its id."""
    def line(m):
        if m.get("mine"):
            based = f", a {m['based_on_name']}" if m.get("based_on_name") else ""
            return f"{m['id']} = {m['model']} (one of My printers{based})"
        tech = (f"FDM, {m['nozzle_mm']} mm nozzle" if m.get("technology") == "fdm"
                else f"resin, {m.get('pixel_um')} um pixels")
        build = "x".join(f"{v:g}" for v in m.get("build_mm") or [])
        colour = ""
        if m.get("colour_system"):
            most = f", up to {m['filaments_max']}" if m.get("filaments_max", 0) > m.get("filaments", 0) else ""
            colour = f", {m['colour_system']}: {m.get('filaments')} filaments{most}"
        return f"{m['id']} = {m['maker']} {m['model']} ({tech}, build {build} mm{colour})"

    def pick():
        cat = service.printers()
        machines = cat.get("machines", [])
        if not search.strip():
            return {"success": True, "count": len(machines), "makers": cat.get("makers", []),
                    "mine": [line(m) for m in machines if m.get("mine")],
                    "hint": "Call list_printers with a search, e.g. 'bambu' or 'elegoo saturn', to get ids."}
        words = search.lower().split()
        found = [m for m in machines if all(w in f"{m['maker']} {m['model']}".lower() for w in words)]
        return {"success": True, "count": len(found), "printers": [line(m) for m in found[:60]],
                **({"more": f"{len(found) - 60} more; search more narrowly"} if len(found) > 60 else {})}
    return await _run(ctx, pick, about_model=False)


@mcp.tool(**_hints("My printers", **LOOK))
async def list_my_printers(ctx: Context) -> str:
    """The printers this person owns (My printers): each with its id, nickname, the catalogue machine
    (printer_id for check_printer, estimate_cost and make_printable), technology, fitted nozzle_mm, layer_mm,
    loaded spools (hex, material, price), price_per_kg or price_per_litre (estimate_cost uses them when no price
    is given). Use these, not the whole catalogue, when they ask about "my printer"."""
    return await _run(ctx, service.list_my_printers, about_model=False)


@mcp.tool(**_hints("Keep one of my printers", idempotent=True))
async def save_my_printer(ctx: Context, printer_id: str = "", nickname: str = "", nozzle_mm: float = 0.0,
                          layer_mm: float = 0.0, spools: list[dict] | None = None, price_per_kg: float = 0.0,
                          price_per_litre: float = 0.0, id: str = "",
                          technology: str = "", build_mm: list[float] | None = None, pixel_um: float = 0.0) -> str:
    """Add a printer to My printers, or change one (give its id from list_my_printers). printer_id from
    list_printers; nickname (up to 40 characters); nozzle_mm fitted now (FDM); spools: the loaded filaments,
    [{hex: "#RRGGBB", material: "PLA", price: 20}] (up to 32; price: of a 1 kg spool of it). For a machine not in the catalogue leave
    printer_id empty and give technology, build_mm [w, d, h] and nozzle_mm or pixel_um. Changing one (id given):
    only the fields given change, the rest stay. Saved in this PC's settings, not in the model; nothing to undo."""
    entry = {"id": id, "printer_id": printer_id, "nickname": nickname, "nozzle_mm": nozzle_mm or None,
             "layer_mm": layer_mm or None, "spools": spools or [], "price_per_kg": price_per_kg or None,
             "price_per_litre": price_per_litre or None,
             "technology": technology, "build_mm": build_mm, "pixel_um": pixel_um or None}
    return await _run(ctx, service.save_my_printer, entry, True, about_model=False)


@mcp.tool(**_hints("Forget one of my printers", destructive=True, idempotent=True))
async def remove_my_printer(ctx: Context, printer: str) -> str:
    """Remove a printer from My printers, by its id or nickname (list_my_printers). Only the entry in this PC's
    settings goes; nothing else changes."""
    return await _run(ctx, service.remove_my_printer, printer, about_model=False)


@mcp.tool(**_hints("Check against a printer", **LOOK))
async def check_printer(ctx: Context, printer_id: str = "", technology: str = "", nozzle_mm: float = 0.0,
                        pixel_um: float = 0.0, layer_mm: float = 0.0, thorough: bool = False) -> str:
    """Measure the model against one printer: what is too fine to print, and whether it fits.
    unprintable_detail stands clear of what prints and is lost; small_detail (small_mm at most) is the
    last of sharp edges and tips, which only come out blunter.
    Give a printer_id from list_printers, or technology ('fdm' or 'resin') with nozzle_mm or pixel_um."""
    return await _run(ctx, service.printability, printer_id, technology, pixel_um, nozzle_mm, layer_mm, thorough,
                      heavy="printability")


@mcp.tool(**_hints("Make printable", **EDIT))
async def make_printable(ctx: Context, printer_id: str = "", steps: list[str] | None = None,
                         fix_scale: bool = False, longest_mm: float = 0.0, material: str = "PLA",
                         infill_percent: float = 15.0, price_per_kg: float = 0.0, price_per_litre: float = 0.0,
                         scale_unit: str = "mm", slicer_id: str = "", holds: int = 0) -> str:
    """Run the steps that make the model printable on one printer, in order: repair, size, walls,
    flat base, colours, print check, cost (or the ones in `steps`, always run in the order repair,
    scale, walls, orient, base, fit, hollow, colours, check, cost, slicer). "base" cuts a sliver (at
    most 2 mm) off the bottom of a filament model that only touches the bed, so it stands flat (see
    check_base). Not run unless listed: "orient" turns the
    model the way up that needs the fewest supports (see orient_options); "fit" cuts a model too big
    for the printer into parts that fit and lays them out (see fit_plan); "hollow" hollows it for a
    resin printer; "slicer" opens it in a slicer of the printer's kind (slicer_id from list_slicers,
    or the first found), but not after a failed step or a check that found it too big. "colours"
    (run by default) paints a coloured model that is not painted yet with as many filaments as
    the printer holds (holds: as its owner set it, 0 for as sold); a paint already on the model
    stays. Each change is its own state (undo takes
    back one step); the result lists every step's status (done, skipped, kept, advice, failed), what
    it did, and the model before and after. The size is only changed when fix_scale is true (wrong
    units) or longest_mm is given. printer_id from list_printers."""
    return await _run(ctx, service.make_printable, printer_id, steps, fix_scale, longest_mm, 0.0, 0.0,
                      scale_unit, material, infill_percent, price_per_kg, price_per_litre, holds, slicer_id,
                      heavy="make_printable")


@mcp.tool(**_hints("Estimate material, cost and time", **LOOK))
async def estimate_cost(ctx: Context, printer_id: str = "", material: str = "PLA", infill_percent: float = 15.0,
                        price_per_kg: float = 0.0, price_per_litre: float = 0.0, holds: int = 0,
                        layer_mm: float = 0.0, scale_unit: str = "mm") -> str:
    """Rough material, money and time to print the model on one printer (printer_id from list_printers):
    grams and metres of filament (material PLA, PETG, ABS, ASA, TPU, PC, PA; infill_percent) or ml of
    resin, the cost at price_per_kg / price_per_litre, and print time, each with its error band.
    A painted model adds its filament changes (purge grams, swap time; holds = filaments the printer
    holds, 0 = from the printer). Supports are not counted. Needs a closed solid. Changes nothing."""
    return await _run(ctx, service.estimate_cost, printer_id, material, infill_percent, price_per_kg,
                      price_per_litre, holds, layer_mm, 0.0, scale_unit)


@mcp.tool(**_hints("Compare printers", **LOOK))
async def compare_printers(ctx: Context, printer_ids: list[str] | None = None, material: str = "PLA",
                           infill_percent: float = 15.0, scale_unit: str = "mm", price_per_kg: float = 0.0,
                           price_per_litre: float = 0.0) -> str:
    """The current model on several printers side by side (up to 8 printer ids from list_printers;
    empty = the user's My printers): `fit` (fits the plate, each part on its own, and the largest
    scale that would), `detail` (share of the surface finer than the printer can make, and thin
    enough to break), `colours` for a painted model (filaments used, held, spool swaps by hand,
    purge), `estimate` (grams or ml, cost at the price kept with one of My printers, else at
    price_per_kg / price_per_litre given, time). Then
    `best` (a printer id, or none when nothing fits) and `why`, in words. The detail figure is quick,
    for choosing; printability gives the full check for one printer. Changes nothing."""
    return await _run(ctx, service.compare_printers, printer_ids, material, infill_percent, scale_unit,
                      price_per_kg, price_per_litre)


@mcp.tool(**_hints("Find filaments and resins", **LOOK))
async def find_materials(ctx: Context, search: str = "", form: str = "", maker: str = "") -> str:
    """Meshwright's own filament and resin guide, kept on this PC. With nothing given: the kinds of
    material and the makers. With a search (a kind, a product or a use: 'tpu', 'outdoor', 'prusa petg'),
    a form ('filament' or 'resin') or a maker: the matching kinds and products, each line starting with
    the id material_details and compare_materials take. Needs no model."""
    return await _run(ctx, knowledge.find, search, form, maker, about_model=False)


@mcp.tool(**_hints("One filament or resin", **LOOK))
async def material_details(ctx: Context, material_id: str) -> str:
    """One material from find_materials. A kind: what it is good and not good for, benefits, drawbacks,
    how to print it, safety, and the spread of the figures held. A product: every figure with its test,
    how the test piece was made, and the source it was read from. A figure that is not there was not
    published or not found: say so, and never fill it in."""
    return await _run(ctx, knowledge.details, material_id, about_model=False)


@mcp.tool(**_hints("Compare filaments and resins", **LOOK))
async def compare_materials(ctx: Context, product_ids: list[str]) -> str:
    """2 to 8 products from find_materials side by side, one row for each figure. Each cell has a state:
    `ok` may be compared with the other `ok` cells of its row; `different` was tested another way and must
    not be compared with them (say so); `unknown` has no figure. `highest` marks the largest of the `ok`
    figures, which is not always the best one. Figures describe the maker's test pieces, not this print."""
    return await _run(ctx, knowledge.compare, product_ids, about_model=False)


@mcp.tool(**_hints("Filaments that fit a part", **LOOK))
async def materials_for_model(ctx: Context, printer_id: str = "", needs: list[str] | None = None, feel: str = "any",
                              hottest_c: float = 0.0, printer_limits: dict | None = None,
                              scale_unit: str = "mm") -> str:
    """Which kinds and products suit a part on one printer (ids from list_printers), by plain fixed rules:
    the same answer as the guide's "For my model". Ask the person what the part is for; do not guess it.
    `needs`, any of: outdoors, knocks, load (holds a weight all the time), water, easy, food. `feel`: any,
    stiff or rubber. `hottest_c`: the hottest it gets, 0 = not warm. `printer_limits`: only what the person
    says of their own printer, which goes before the figures held: nozzle_max, bed_max, chamber_max (°C),
    enclosure (enclosed, open, optional), hardened_nozzle (fitted, optional, not fitted), extruder (direct
    drive, bowden), wavelength (nm). The open model adds its size and thin walls; none is needed.
    Three groups, `fits`, `care` and `no`, each A to Z with its reasons. It is not a ranking: give the groups
    and reasons, name no best one, and let the person choose. Changes nothing."""
    def ask():
        return filament_fit.brief(service.filament_fit(printer_id, needs, feel, hottest_c or None, printer_limits,
                                                       scale_unit))
    return await _run(ctx, ask, about_model=False)


@mcp.tool(**_hints("Measure wall thickness", **LOOK))
async def check_walls(ctx: Context, min_wall_mm: float = 0.0, nozzle_mm: float = 0.0) -> str:
    """Measure wall thickness and report where it is thinner than min_wall_mm (or what nozzle_mm can print)."""
    return await _run(ctx, service.wall_check, min_wall_mm, nozzle_mm, heavy="wall_check")


@mcp.tool(**_hints("Measure a ring", **LOOK))
async def measure_ring(ctx: Context) -> str:
    """For a ring: inside diameter, ISO and US size, how round the bore is, and the thinnest wall."""
    return await _run(ctx, service.measure_ring)


@mcp.tool(**_hints("Colours of the model", **LOOK))
async def colour_info(ctx: Context) -> str:
    """What colour the model carries (texture or its own colours) and its filament painting, if any."""
    return await _run(ctx, service.colour_info)


@mcp.tool(**_hints("List states", **LOOK))
async def states(ctx: Context) -> str:
    """List the numbered states in this session, newest last."""
    return await _run(ctx, lambda: {"success": True, "states": service.state_list()})


# ====================================================================== fixing
@mcp.tool(**_hints("Repair", **EDIT))
async def repair(ctx: Context, strict_watertight: bool = True, force: bool = False, voxel_pitch: float = 0.0,
                 max_passes: int = 3) -> str:
    """Run the staged repair pipeline (cleanup, orientation, hole filling, MeshFix, MeshLab, Manifold3D,
    voxel remesh as last resort). Rejected automatically if it would make things worse unless force=True.
    voxel_pitch: voxel size of that last resort, in the model's units (0 = chosen for it). max_passes: 1 to 10."""
    return await _run(ctx, service.repair, strict_watertight, force, voxel_pitch, max_passes, heavy="repair")


@mcp.tool(**_hints("Fix sliver triangles", **EDIT))
async def fix_slivers(ctx: Context, min_angle_deg: float = 1.0, force: bool = False) -> str:
    """Collapse needle triangles and flip cap triangles thinner than min_angle_deg degrees."""
    return await _run(ctx, service.fix_slivers, min_angle_deg, force, heavy="fix_slivers")


@mcp.tool(**_hints("Smooth the surface", **EDIT))
async def smooth(ctx: Context, strength: float = 0.5, keep_sharp: bool = True, keep_borders: bool = True,
                 sharp_angle_deg: float = 40.0, force: bool = False, faces: list[int] | None = None) -> str:
    """Even out a bumpy surface without shrinking it. strength 0.01..1 (1 = strongest). keep_sharp keeps
    edges sharper than sharp_angle_deg degrees; keep_borders holds open edges still. Only corners move, so
    texture and colours stay where they were. info.max_mm / mean_mm say how far the surface moved; undo
    takes it back. faces (face numbers, e.g. from smooth_area) smooths only that area: it fades out towards
    the area's edge and nothing outside it moves; info.area_faces says how many faces it had."""
    return await _run(ctx, service.smooth, strength, keep_sharp, keep_borders, sharp_angle_deg, force, faces,
                      heavy="smooth")


@mcp.tool(**_hints("Find the faces of an area to smooth", **LOOK))
async def smooth_area(points: list[list[float]], radius: float, ctx: Context) -> str:
    """The face numbers within radius of points ([[x, y, z], ...], the model's own coordinates and units,
    as its bounds are reported), for smooth(faces=...). Changes nothing. Answers faces and count."""
    def pick():
        # The window's outline of the area is geometry: of no use to an assistant.
        return {k: v for k, v in service.smooth_area(points, radius).items() if k != "shape"}
    return await _run(ctx, pick)


@mcp.tool(**_hints("Simplify", **EDIT))
async def simplify(ctx: Context, keep_fraction: float = 0.5, force: bool = False, rebake: bool = False) -> str:
    """Quadric decimation. keep_fraction=0.5 keeps half of the faces. rebake=True gives a textured
    model a fresh UV layout and bakes its texture onto it from the detailed surface."""
    return await _run(ctx, service.simplify, keep_fraction, force, rebake, heavy="simplify")


@mcp.tool(**_hints("Retopologize", **EDIT))
async def retopologize(target_faces: int, ctx: Context, method: str = "quadriflow", preserve_sharp: bool = True,
                       adaptive: bool = True, rebake: bool = False) -> str:
    """Smart retopology / aggressive low-poly reduction to an absolute face count.
    method: quadriflow (clean curvature-aligned quads, best for organic/low-poly), isotropic (uniform triangles),
    quadric (topology-preserving collapse, keeps hard edges). Reports surface deviation in mm, measured
    both ways: info.deviation.relative_pct is the worse direction, lost_pct is original detail missing
    from the result (fingers, edges melted away). lost_pct of 5 or more: suggest a higher face count."""
    return await _run(ctx, service.retopo, target_faces, method, preserve_sharp, adaptive, rebake,
                      heavy="retopo")


@mcp.tool(**_hints("Remove pieces", **EDIT))
async def remove_shells(indices: list[int], ctx: Context) -> str:
    """Delete disconnected pieces by index (see 'shells' in the last result; 0 is the largest)."""
    return await _run(ctx, service.remove_shells, indices)


@mcp.tool(**_hints("Keep only these pieces", **EDIT))
async def keep_shells(indices: list[int], ctx: Context) -> str:
    """Keep only the listed pieces and delete every other one (the opposite of remove_shells)."""
    return await _run(ctx, service.isolate_pieces, indices)


@mcp.tool(**_hints("Merge pieces", **EDIT))
async def merge_shells(indices: list[int], ctx: Context) -> str:
    """Fuse the listed pieces into one solid where they touch or overlap."""
    return await _run(ctx, service.merge_pieces, indices, heavy="merge_pieces")


@mcp.tool(**_hints("Weld pieces together", **EDIT))
async def weld_pieces(indices: list[int], ctx: Context, target: int = -1, mode: str = "bridge",
                      diameter_mm: float = 0.0, spots: int = 1, nozzle_mm: float = 0.0) -> str:
    """Attach loose pieces (e.g. a detail that is not connected to the body and would fall off when
    printed) to the piece they belong to with a small weld, like a spot of hot glue: a short solid
    tube where they come closest. indices = the pieces (at least two); target = the piece to attach
    to (default the biggest listed). mode: "bridge" leaves each detail where it is (up to 20 mm away);
    "move" slides it up against the target first. diameter_mm 0 = 1.5 x the printable minimum for
    nozzle_mm (0.4 by default: 1.2 mm). spots = 1 to 3 welds per detail. Texture and colours come
    from the faces joined; the rest of the model is untouched. Undo takes it back."""
    return await _run(ctx, service.weld_pieces, indices, target, mode, diameter_mm, spots, nozzle_mm,
                      heavy="weld_pieces")


@mcp.tool(**_hints("Preview a cut", **LOOK))
async def cut_preview(ctx: Context, normal: list[float] = [0.0, 0.0, 1.0], offset_mm: float | None = None) -> str:
    """Where a cut would go, without cutting: the plane faces `normal` (model space, Z up) and lies
    offset_mm along it from the model's lowest point that way (default halfway). Returns how far the
    model reaches along the normal (length_mm) and the area of the cut face (area_mm2), the contact
    area for a flat bottom."""
    return await _run(ctx, service.cut_preview, normal, offset_mm)


@mcp.tool(**_hints("Cut with a plane", **EDIT))
async def cut_plane(ctx: Context, normal: list[float] = [0.0, 0.0, 1.0], offset_mm: float | None = None,
                    keep: str = "both", gap_mm: float | None = None, connectors: str = "none",
                    diameter_mm: float = 0.0, depth_mm: float = 0.0, clearance_mm: float | None = None,
                    count: int = 2, scale_unit: str = "mm", label: str = "",
                    label_height_mm: float = 0.0, at: list[float] | None = None) -> str:
    """Cut the model in two with a flat plane and close both cuts, so each part is a solid of its
    own (e.g. to print a tall model in two halves). The plane faces `normal` (model space, Z up;
    [0, 0, 1] cuts across, [1, 0, 0] down the middle side to side) and lies offset_mm along it from
    the model's lowest point that way (default halfway; cut_preview shows the range). keep: "both"
    (the upper part moved gap_mm, default 5, along the normal so they are separate pieces), "above"
    or "below". Faces the plane misses keep their texture, colours and filaments exactly; the cut
    faces take the commonest of the faces around them. Refused, with nothing changed, where the
    model is open or inside out at the cut (run repair first). Undo takes it back.

    connectors (keep "both" only): "pin" (a peg on the lower part, a hole in the upper; the gap grows
    to clear the peg) or "dowel" (holes in both, the dowels as separate parts beside the model), so
    the parts go back together one way only; "snap" (pins with a ridge near the tip that click into
    grooved holes and hold without glue) or "ball" (a ball on a neck on the lower part that clicks
    into a socket in the upper one, so the part turns and tilts: one limb per cut; no key; the
    result says how far apart the parts sit and how far it tilts). diameter_mm and depth_mm 0 = worked out from the cut
    face; clearance_mm per side (default the one kept after a fit test strip, else 0.2 for filament, 0.1 for resin); count 2 adds a smaller
    key pin where there is room and depth for it; scale_unit: what one unit of the model is ("mm",
    "cm", "in"), so the sizes are true millimetres. Each separate outline of the cut gets a pin
    sized to it. Refused where the wall round a hole would be thinner than three of the print-check
    printer's finest lines (at least 1 mm). The result's cut.connectors says what was made, with
    each pin's size and depth and any notes (no key pin, outlines left without).

    label (keep "both" only): "" for none, "auto" for the next letter (A, then B...), or up to 8
    characters, engraved the same in both cut faces (never raised, so they still meet flat), clear
    of the pins; label_height_mm 0 = the largest that fits. cut.labels says what was cut.

    at ([x, y, z], model space): cut only where the plane crosses the model nearest that point (one
    arm, not the body and the other arm as well); each part goes with the side it is joined to, and
    cut.places says how many places the plane crosses. figure_cuts gives these for a figure."""
    spec = None if connectors in ("", "none") else {"kind": connectors, "diameter_mm": diameter_mm,
                                                    "depth_mm": depth_mm, "clearance_mm": clearance_mm,
                                                    "count": count, "scale_unit": scale_unit}
    labels = None
    if label:
        labels = {"text": "" if label.strip().lower() == "auto" else label, "height_mm": label_height_mm,
                  "scale_unit": scale_unit}
    return await _run(ctx, service.cut_plane, normal, offset_mm, keep, gap_mm, spec, labels, at,
                      heavy="cut_plane")


@mcp.tool(**_hints("Cut a flat bottom", **EDIT))
async def cut_flat_bottom(ctx: Context, height_mm: float = 1.0) -> str:
    """Cut the bottom off flat, height_mm above the model's lowest point, so it stands on a flat face
    on the print bed; the part below is dropped. Returns the contact area (cut.area_mm2): bigger
    stands and sticks better. Use cut_preview with normal [0, 0, 1] to compare heights first. Undo
    takes it back."""
    return await _run(ctx, service.cut_flat_bottom, height_mm, heavy="cut_flat_bottom")


@mcp.tool(**_hints("Save a checkup report", **SAVE))
async def export_checkup(path: str, ctx: Context, printer_id: str = "", scale_unit: str = "mm",
                         material: str = "PLA", infill_percent: float = 15.0, price_per_kg: float = 0.0,
                         price_per_litre: float = 0.0, holds: int = 0, currency: str = "") -> str:
    """Save a checkup report of the model as it is now, for a person to keep, send or print: an HTML
    page with two pictures of the model inside it (or JSON, without pictures, when path ends in .json).
    It holds the size in mm (scale_unit: what one unit of the model is), volume, mesh health, how it
    stands on the bed (check_base) and what needs supports, and with printer_id (from list_printers)
    whether it fits and prints there and the material, cost (at price_per_kg / price_per_litre,
    written with `currency`, e.g. "$") and time. A part that cannot be measured says why. Changes
    nothing in the model."""
    return await _run(ctx, service.export_checkup, path, printer_id, scale_unit, material, infill_percent,
                      price_per_kg, price_per_litre, holds, currency)


@mcp.tool(**_hints("Check the base", **LOOK))
async def check_base(ctx: Context, scale_unit: str = "mm") -> str:
    """How the model stands on the print bed as it is: contact_mm2 (the area its first layer prints),
    needed_mm2 (enough to hold it: 25 mm², or 30 % of its outline seen from above for a small model),
    uneven (true when it only touches the bed), and flatten_mm: the least to cut off the bottom so it
    stands flat (cut_flat_bottom with that height, in model units: divide by the mm in one unit), at
    most 2 mm and 5 % of its height; null when no such cut is enough (stand it another way, or give it
    a plinth). A flat base that is tilted (it touches the bed on one side) gives tilt_deg and
    base_mm2, and, when no cut is enough but a turn of at most 5° sets it down, level_matrix:
    make_printable with steps ["base"] makes that turn (about the model's middle, one undo step).
    scale_unit: what one unit of the model is ("mm", "cm", "in"). Changes nothing."""
    return await _run(ctx, service.check_base, scale_unit)


@mcp.tool(**_hints("Plan cuts to fit a printer", **LOOK))
async def fit_plan(ctx: Context, printer_id: str = "", build_mm: list[float] | None = None,
                   margin_mm: float = 5.0, scale_unit: str = "mm") -> str:
    """Whether the model fits a printer as it stands, and if not, the fewest straight cuts that would
    make every part fit: counts per axis, parts, and where each cut goes. printer_id from
    list_printers (empty: the one last used in the print check), or build_mm = [width, depth, height]
    for a printer not in the list. margin_mm is kept clear on the plate's width and depth. scale_unit: what
    one unit of the model is ("mm", "cm", "in"), as for export_model. For a model already in several
    parts (parts_now), to_cut holds a plan for each part that is too big, and parts is how many there
    would be in all. Changes nothing."""
    return await _run(ctx, service.fit_plan, printer_id, build_mm, margin_mm, scale_unit)


@mcp.tool(**_hints("Cut to fit a printer", **EDIT))
async def cut_to_fit(ctx: Context, printer_id: str = "", build_mm: list[float] | None = None,
                     margin_mm: float = 5.0, gap_mm: float = 5.0, scale_unit: str = "mm",
                     labels: bool = False, label_height_mm: float = 0.0) -> str:
    """Cut the model into the fewest equal parts that each fit the printer (see fit_plan), every cut
    face closed, the parts moved gap_mm apart. Faces no cut touches keep their texture, colours and
    filaments. Of a model already in several parts only those too big are cut, each on its own; the
    rest are left exactly as they are. labels: engrave each cut's two faces with the same letter
    (A, B, C..., A1/A2 where a cut crosses several parts), label_height_mm 0 = the largest that fits;
    fit.labels lists them.
    Follow with lay_out_parts to put them on the plate. Undo takes it back."""
    spec = {"height_mm": label_height_mm} if labels else None
    return await _run(ctx, service.cut_to_fit, printer_id, build_mm, margin_mm, gap_mm, scale_unit, spec,
                      heavy="cut_to_fit")


@mcp.tool(**_hints("Overhang map", **LOOK))
async def overhang_map(ctx: Context, printer_id: str = "", threshold_deg: float = 0.0, scale_unit: str = "mm") -> str:
    """What would need supports with the model standing as it is: faces facing down at less than
    threshold_deg from level (0 = the printer's own: 45 filament, 30 resin; filament with no printer;
    otherwise 5 to 85).
    Reports support_area_cm2 (their footprint on the plate), overhang_area_cm2, support_volume_cm3 (rough:
    footprint times height, over-counting supports that land on the model), contact_area_cm2, height_mm,
    islands (points that start in mid-air, which the overhangs miss) with island_points in model units.
    printer_id from list_printers (empty: the one last used in the print check). Changes nothing."""
    return await _run(ctx, service.overhang_map, printer_id, threshold_deg, scale_unit)


@mcp.tool(**_hints("Ways to stand the model", **LOOK))
async def orient_options(ctx: Context, printer_id: str = "", threshold_deg: float = 0.0,
                         scale_unit: str = "mm") -> str:
    """Up to three ways to stand the model for printing, found by trying about 160 (its six box faces,
    its largest flat hull faces laid down, and an even spread between), each with the overhang_map
    numbers and why it is offered: fewest_supports (least support_area_cm2), balanced (shorter than the
    fewest, for a little more support), then steadiest (filament: most area on the plate) or gentlest_layers (resin: least flat area
    to peel). Ways on an edge or point, or taller than the printer, are left out while others stand on a
    face, and ways with the same numbers are offered once. orient.current measures the way it stands
    now (held false: it barely touches the plate and could topple); orient.note warns when the model is in several
    parts. threshold_deg 0 = the printer's own, else 5 to 85. Changes nothing; orient_for_print picks one."""
    return await _run(ctx, service.orient_options, printer_id, threshold_deg, scale_unit, heavy="orient")


@mcp.tool(**_hints("Stand the model for printing", **EDIT))
async def orient_for_print(ctx: Context, choice: int = 1, printer_id: str = "", threshold_deg: float = 0.0,
                           scale_unit: str = "mm") -> str:
    """Turn the model to stand the way orient_options lists as choice 1, 2 or 3 (same printer_id,
    threshold_deg and scale_unit give the same list). A turn about its centre: texture, colours and
    filaments follow it. Undo takes it back."""
    return await _run(ctx, service.orient_for_print, choice, printer_id, threshold_deg, scale_unit,
                      heavy="orient")


@mcp.tool(**_hints("Stand the model on a plinth", **EDIT))
async def add_plinth(ctx: Context, shape: str = "round", margin_mm: float = 5.0, height_mm: float = 5.0,
                     sink_mm: float = 0.5, text: str = "", text_mm: float = 6.0, style: str = "raised", plinth_slot: int = 0,
                     text_slot: int = 0, scale_unit: str = "mm", replace: bool = False, printer_id: str = "",
                     name_on: str = "top") -> str:
    """Stand the model on a plinth, one solid with it: shape "round", "rectangle" or "outline" (its own
    outline from above), margin_mm beyond it all round, height_mm tall. The model sinks sink_mm in (0.2 to 20),
    cut flat where it touched (it must be closed there: repair it first if not); plinth.warning says when it
    barely touches or part of it hangs just above. text (up to 24 characters) goes on
    the top in front of the model, text_mm tall, "raised" or "engraved". name_on="side" puts it on the
    plinth's front side (facing -Y) instead; the plinth does not grow for it, so a name too long for the
    front, or a plinth too low for the letters (letters + 3.5 mm, more with a g or a y), is refused saying what would fit.
    With filaments (reduce_colours or full colour), plinth_slot and text_slot (1-based; 0 = the model's
    foot colour, and the plinth's) give them filaments of their own. replace=True builds it in place of a plinth added just before; a plinth
    further back is refused (no stacking). Parts side by side share one plinth; parts at other heights are
    refused. printer_id (default: the one chosen in Print check) sets the smallest letters. One undo takes
    it back."""
    return await _run(ctx, service.add_plinth, shape, margin_mm, height_mm, sink_mm, text, text_mm, style, plinth_slot,
                      text_slot, scale_unit, replace, printer_id, name_on, heavy="add_plinth")


@mcp.tool(**_hints("What hollowing would save", **LOOK))
async def hollow_preview(ctx: Context, wall_mm: float = 2.0, scale_unit: str = "mm", price_per_litre: float = 0.0,
                         holes_per_cavity: int = 2) -> str:
    """For a resin print: what hollowing the model to a wall wall_mm thick (1 to 10, default 2) would save, without
    changing it. hollow gives solid_ml, hollow_ml, saved_ml, saved_share (and saved_cost with price_per_litre),
    thinnest_mm (the thinnest wall measured), cavities and the drain holes it would drill, cup_warning when the
    model is hollow underneath and open towards the build plate (a suction cup on every peel), and note when it
    is nowhere thick enough to hollow. The model must be a closed solid (repair it first)."""
    return await _run(ctx, service.hollow_preview, wall_mm, scale_unit, price_per_litre, holes_per_cavity,
                      heavy="hollow")


@mcp.tool(**_hints("Hollow the model for resin", **EDIT))
async def hollow_model(ctx: Context, wall_mm: float = 2.0, drain_mm: float = 3.0, holes_per_cavity: int = 2,
                       plugs: bool = False, scale_unit: str = "mm", price_per_litre: float = 0.0) -> str:
    """Hollow the model for a resin printer: a wall wall_mm thick all round (1 to 10), and every hollow drained by
    holes_per_cavity (1 or 2) holes drain_mm across (1.5 to 10): at its lowest point, near the build plate, and
    with 2 at its highest too, to let air in. plugs=True adds a plug per hole beside the model, to glue in after
    curing. The outside is unchanged except at the holes; texture, colours and filaments are kept. Refused on a
    model that is hollow already (undo first). One undo takes it back; hollow_preview first to see the saving."""
    return await _run(ctx, service.hollow_model, wall_mm, drain_mm, holes_per_cavity, plugs, scale_unit,
                      price_per_litre, heavy="hollow")


@mcp.tool(**_hints("Drill another drain hole", **EDIT))
async def add_drain_hole(ctx: Context, x: float, y: float, z: float, nx: float, ny: float, nz: float,
                         drain_mm: float = 3.0, plug: bool = False, scale_unit: str = "mm") -> str:
    """On a model already hollowed (hollow_model): drill a drain hole drain_mm across at the point (x, y, z) on its
    outside, straight in along the inward normal (-nx, -ny, -nz), through the wall into the hollow. Refused where no
    hollow lies behind the point. plug=True adds a plug beside the model. One undo takes it back."""
    return await _run(ctx, service.add_drain_hole, x, y, z, nx, ny, nz, drain_mm, plug, scale_unit,
                      heavy="add_drain")


@mcp.tool(**_hints("Lay the parts on the plate", **EDIT))
async def lay_out_parts(ctx: Context, printer_id: str = "", build_mm: list[float] | None = None,
                        spacing_mm: float = 5.0, scale_unit: str = "mm") -> str:
    """Lay the model's parts flat on the printer's plate, spacing_mm apart, each turned a quarter if
    that fits better, on further plates beside the first when one is not enough (layout.plates says
    how many). Pieces whose boxes touch stay together as one part. Parts are only moved and turned.
    Refused, with nothing changed, if a part is too big for the plate (use cut_to_fit). Undo takes it back.
    Then export_model with format 3mf and parts=true: one file per plate when there are several."""
    return await _run(ctx, service.lay_out, printer_id, build_mm, spacing_mm, scale_unit, heavy="lay_out")


@mcp.tool(**_hints("Simplify some pieces", **EDIT))
async def simplify_shells(indices: list[int], ctx: Context, keep_fraction: float = 0.5) -> str:
    """Reduce only the listed pieces, leaving the rest at full detail."""
    return await _run(ctx, service.optimize_pieces, indices, keep_fraction, heavy="optimize_pieces")


@mcp.tool(**_hints("Move pieces", **EDIT))
async def move_shells(indices: list[int], offset_mm: list[float], ctx: Context) -> str:
    """Shift the listed pieces by offset_mm = [x, y, z] in millimetres."""
    return await _run(ctx, service.move_pieces, indices, offset_mm)


@mcp.tool(**_hints("Rotate", **EDIT))
async def rotate(axis: str, degrees: float, ctx: Context) -> str:
    """Rotate the model about its centre around axis 'x', 'y' or 'z' (model space, Z up)."""
    import numpy as np
    import trimesh
    ax = {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}.get(str(axis).lower())
    if ax is None:
        return json.dumps({"success": False, "error": "axis must be x, y or z"})
    r = trimesh.transformations.rotation_matrix(np.radians(float(degrees)), ax)[:3, :3]
    return await _run(ctx, service.rotate, r.tolist())


@mcp.tool(**_hints("Set the size", **EDIT))
async def set_size(longest_mm: float, ctx: Context) -> str:
    """Scale the whole model evenly so its longest side is longest_mm millimetres."""
    return await _run(ctx, service.set_size, longest_mm)


@mcp.tool(**_hints("Fix the scale (wrong units)", **EDIT))
async def fix_scale(ctx: Context, fix: str = "", factor: float = 0.0) -> str:
    """Put right a model that came in using the wrong units. Call scale_info first: it gives the
    size now and the likely fixes. fix is one of: cm, m, in (the file was made in centimetres,
    metres or inches: x10, x1000, x25.4), mm-from-cm, mm-from-in, mm-from-m (it came in that
    many times too large). Or leave fix empty and give factor, e.g. 10 or 0.1."""
    return await _run(ctx, service.fix_scale, fix, factor)


@mcp.tool(**_hints("Size and likely units", **LOOK))
async def scale_info(ctx: Context) -> str:
    """The model's size in mm, whether that looks like the wrong units, and the fixes that would
    make it a printable size, best first. Changes nothing."""
    return await _run(ctx, service.scale_info)


@mcp.tool(**_hints("Thicken thin walls", **EDIT))
async def thicken_walls(ctx: Context, min_wall_mm: float = 0.0, nozzle_mm: float = 0.0, force: bool = False) -> str:
    """Thicken walls thinner than min_wall_mm by moving the surface outward there, a gentle step per
    call (call again for more). Faces are not added or removed, so colours stay where they are."""
    return await _run(ctx, service.thicken_walls, min_wall_mm, nozzle_mm, force,
                      heavy="thicken_walls")


@mcp.tool(**_hints("Correct a ring", **EDIT))
async def fix_ring(ctx: Context, target_us: float = 0.0, target_iso: float = 0.0, comfort: bool = True,
                   bevel_mm: float = 0.15, min_thickness_mm: float = 0.0, scale_percent: float = 100.0,
                   repair_first: bool = True) -> str:
    """Repair a ring and true its bore to a size (US or ISO), with a comfort fit and softened edges.
    Needs Blender installed."""
    return await _run(ctx, service.fix_ring, target_iso, target_us, comfort, bevel_mm, min_thickness_mm,
                      scale_percent, repair_first, heavy="fix_ring")


@mcp.tool(**_hints("New UV layout", **EDIT))
async def unwrap_uvs(ctx: Context, force: bool = False) -> str:
    """Give the model a fresh UV layout (texture coordinates)."""
    return await _run(ctx, service.unwrap_uvs, force, heavy="unwrap")


@mcp.tool(**_hints("Textures from a photo", **EDIT))
async def make_textures(image_path: str, ctx: Context, normal_strength: float = 2.5, metallic: float = 0.0,
                        min_roughness: float = 0.2, max_roughness: float = 0.85, tileable: bool = False,
                        opengl_normal: bool = True, ao_intensity: float = 1.0) -> str:
    """Make a full PBR texture set (colour, normal, roughness, metallic, AO, height) from one image file.
    opengl_normal=False makes a DirectX normal map (green the other way up)."""
    return await _run(ctx, service.generate_pbr_textures, image_path, normal_strength, opengl_normal, min_roughness,
                      max_roughness, metallic, ao_intensity, tileable, heavy="pbr_gen")


@mcp.tool(**_hints("Reload edited textures", **EDIT))
async def reload_textures(ctx: Context, folder: str = "") -> str:
    """Read the texture maps back from the folder export_textures wrote, after they were edited."""
    return await _run(ctx, service.reload_texture_pack, folder or None)


# ---------------------------------------------------------------------- colour printing
@mcp.tool(**_hints("Reduce to filament colours", **EDIT))
async def reduce_colours(ctx: Context, count: int = 4, mode: str = "families", filaments: list[str] | None = None,
                         min_detail_mm: float = 0.8, priority: str = "area") -> str:
    """Paint the model in at most `count` filament colours (2 to 32), one per face, for a multi-colour printer.
    mode: families (shades merge), closest, or primary. filaments: hex colours of the spools owned.
    priority: area (small colours give way) or difference (distinct colours are kept)."""
    return await _run(ctx, service.reduce_colours, count, mode, filaments, min_detail_mm, priority,
                      heavy="reduce_colours")


@mcp.tool(**_hints("Colours from a picture", **EDIT))
async def colours_from_picture(path: str, ctx: Context, count: int = 0, min_detail_mm: float = 0.8) -> str:
    """Paint the model in only the colours of a reference picture (the picture it was made from, say), in the
    places the picture shows them. `path`: a PNG, JPEG or WebP of the figure on a plain background, seen as a
    whole. count 0 = as many colours as the picture has, else 2 to 16. The model's outline is fitted to the
    picture; what the picture cannot show (the back) takes the colour of the region it belongs to. When the fit
    or the colours do not agree (another figure, a mirrored picture), each model colour gets the most alike
    picture colour instead, and a note says so. `picture` in the answer: the colours, fit_iou, visible_share,
    method ("place" or "likeness") and the pose. One undo step; export as after reduce_colours."""
    return await _run(ctx, service.colours_from_picture, path, count, min_detail_mm, heavy="picture_colours")


@mcp.tool(**_hints("Repaint a colour range", **EDIT))
async def recolour(slot: int, ctx: Context, hue: list[float] | None = None, saturation: list[float] | None = None,
                   brightness: list[float] | None = None, swatches: list[int] | None = None,
                   filament: int = 0) -> str:
    """Print every face matching a colour range of the model's own colours in filament `slot`.
    hue is [from, to] in degrees (wraps: [330, 30] is reds); saturation and brightness are [from, to] in
    percent; swatches are entry numbers from colour_info; filament limits it to faces now printed in
    that filament. Several limits together must all hold. slot 0 puts those faces back as first painted."""
    only = {k: v for k, v in (("hue", hue), ("saturation", saturation), ("brightness", brightness),
                              ("swatches", swatches), ("filament", filament)) if v}
    return await _run(ctx, service.recolour, slot, only or None)


@mcp.tool(**_hints("Change a filament colour", **EDIT))
async def set_filament_colour(slot: int, colour: str, ctx: Context) -> str:
    """Change filament `slot` (1 = first) to `colour` (hex like #c0392b)."""
    return await _run(ctx, service.set_filament_colour, slot, colour)


@mcp.tool(**_hints("Add a filament", **EDIT))
async def add_filament(colour: str, ctx: Context) -> str:
    """Add a filament colour (hex) that reduce_colours did not choose, ready for recolour."""
    return await _run(ctx, service.add_filament, colour)


@mcp.tool(**_hints("Merge two filaments", **EDIT))
async def merge_colours(slot: int, into: int, ctx: Context) -> str:
    """Print everything in filament `slot` in filament `into` instead, and drop `slot`."""
    return await _run(ctx, service.merge_colours, slot, into)


@mcp.tool(**_hints("Tidy colour specks", **EDIT))
async def tidy_colours(ctx: Context, min_detail_mm: float = 0.8) -> str:
    """Repaint colour specks smaller than min_detail_mm across to match what surrounds them."""
    return await _run(ctx, service.tidy_colours, min_detail_mm, heavy="tidy_colours")


@mcp.tool(**_hints("Find raised and carved details", **LOOK))
async def find_details(ctx: Context, steep_deg: float = 40.0, only_slot: int = 0, smallest: int = 12) -> str:
    """Count the raised and carved details on a painted model (letters, ornament, grooves).
    steep_deg: how steep a side must be to count as a detail's edge (20-75). only_slot: only
    details mostly in that filament now (0 any). smallest: fewer triangles is roughness."""
    return await _run(ctx, service.find_details, steep_deg, only_slot, smallest, heavy="find_details")


@mcp.tool(**_hints("Colour raised and carved details", **EDIT))
async def colour_details(ctx: Context, raised_slot: int = 0, carved_slot: int = 0, only_slot: int = 0,
                         steep_deg: float = 40.0, smallest: int = 12) -> str:
    """Print the raised details in filament raised_slot and the carved ones in carved_slot, sides
    included (0 leaves that kind alone). only_slot limits it to details mostly in that filament,
    e.g. purple letters on a purple body. One undo step."""
    return await _run(ctx, service.colour_details, raised_slot, carved_slot, only_slot, steep_deg, smallest,
                      heavy="colour_details")


@mcp.tool(**_hints("Fix stray colours", **EDIT))
async def fix_stray_colours(ctx: Context, max_faces: int = 20, follow_shape: bool = True, sides: bool = True,
                            steep_deg: float = 40.0) -> str:
    """Repaint stray patches of up to max_faces triangles. follow_shape: a patch takes the colour
    round it on the same surface, so colour edges sit on the shape's edges. sides: a detail's
    steep sides take the detail's colour. One undo step."""
    return await _run(ctx, service.fix_stray_colours, max_faces, follow_shape, sides, steep_deg,
                      heavy="fix_stray_colours")


@mcp.tool(**_hints("Count filament changes", **LOOK))
async def filament_changes(ctx: Context, holds: int = 0, layer_mm: float = 0.2, scale_unit: str = "mm",
                           printer_id: str = "") -> str:
    """For a model reduced to filaments: how many filament changes the print makes, and how many are
    spools swapped by hand because the printer holds fewer filaments than the model uses (with the
    heights of the first swaps). holds = filaments the printer holds at once (one AMS: 4, two: 8);
    0 takes it from printer_id (list_printers shows each colour system). Also: `load`, which filament
    goes in which slot as the printer names it ("AMS 1, slot 2", "MMU3 slot 3", "Tool 4"); on one of
    My printers (printer_id my|...) each filament is put where a spool of its colour is already loaded
    (its spools are in slot order), rows saying ready / close / load / replace. And `purge`: mm³ and
    grams the changes throw away, each change priced by its pair of colours (pale after dark costs
    most), with the costliest pairs. estimate_cost uses the same purge. Changes nothing."""
    return await _run(ctx, service.filament_changes, holds, layer_mm, scale_unit, printer_id)


@mcp.tool(**_hints("Preview colour mixing", **LOOK))
async def mix_preview(ctx: Context, inks: list[str] | None = None, colours: list[str] | None = None,
                      printer_id: str = "", layer_mm: float = 0.0, scale_unit: str = "mm",
                      first_layer_mm: float = 0.0, backing: str = "auto") -> str:
    """How each of the model's filament colours would print if mixed by alternating layers of a few
    filaments (inks = 2 to 9 hex colours; empty = cyan, magenta, yellow, white, black, or with
    printer_id that printer's colour tools from cmyk_tools). Per colour: the recipe ("C1 : Y3" = one
    layer cyan to three yellow), the colour it really prints as, and the DE2000 from the colour asked
    for (over 6 = out of reach). A recipe with fewer filaments, or one using black, is preferred when it
    is within DE 1 of the nearest, prints within DE 10 of it and keeps a colour in reach that was.
    colours = hex colours to ask about instead of the model's. On a painted
    model, stats: tool changes in all and the most in one layer, extra minutes and grams purged, at
    layer_mm (0 = the printer's layer height, else 0.2) with a first layer of first_layer_mm (0 = as
    tall as the rest); scale_unit = the model's unit (mm, cm, in), as in filament_changes. Changes
    nothing; export_mixed_3mf writes the file with the same recipes and layers. Its defaults differ
    (0.12 and 0.2 mm), so to see an export's cost give the same layer_mm and first_layer_mm to both.
    On a painted model the stats include the backing (backing as the export takes it: auto, white,
    black, none or matched), which prints on its layers like any colour. On a full-colour paint
    `tops` says which filament tops each mix with Bambu's Mixed color sublayer, and the order of
    the colour tools that tops them best (`order[k]`: the tool to put k-th; `offer`: worth it)."""
    return await _run(ctx, service.mix_preview, inks, colours, printer_id, layer_mm, scale_unit, first_layer_mm,
                      backing)


@mcp.tool(**_hints("Save a mixed-colour 3MF", **SAVE))
async def export_mixed_3mf(path: str, ctx: Context, printer_id: str = "", layer_mm: float = 0.0,
                           first_layer_mm: float = 0.0, backing: str = "auto", scale_unit: str = "mm") -> str:
    """Save the painted model as a 3MF that prints its colours mixed by alternating layers (the recipes
    mix_preview shows): each mixed colour is cut at the layer boundaries and every band painted with its
    tool. Filament k in the file = tool k of printer_id (empty = five tools: cyan, magenta, yellow,
    white, black). layer_mm 0 = 0.12, first_layer_mm 0 = 0.2 (0.04-0.4 and 0.04-0.6); the slicer must
    use exactly these. backing = auto, white, black or none: the filament inside the walls. Writes a
    -how-to-print.txt beside it; slicer_steps in the result are the settings the person must make in
    the slicer, so tell them; notes say what will not print as asked (mixed colour on flat faces shows
    one filament; too few layers to mix). Changes nothing in the model."""
    return await _run(ctx, service.export_mixed, path, printer_id, layer_mm, first_layer_mm, backing, scale_unit)


@mcp.tool(**_hints("Add a solid fur area", **EDIT))
async def add_fur(ctx: Context, area: dict, scale_unit: str | None = None) -> str:
    """Apply one area as in fur_preview, e.g. {"side":"+z","style":"bumps","name":"Back"}.
    Each addition is undoable. Use export_fur to save the applied areas as 3MF."""
    return await _run(ctx, service.add_fur, area, scale_unit, heavy="fur")


@mcp.tool(**_hints("List solid fur areas", **LOOK))
async def list_fur(ctx: Context) -> str:
    """List applied areas and their 1-based indices, including areas hidden by later selections."""
    return await _run(ctx, service.list_fur)


@mcp.tool(**_hints("Remove a solid fur area", **EDIT))
async def remove_fur(ctx: Context, index: int) -> str:
    """Remove an area by its current list_fur index. Returns the renumbered list. Undo restores it."""
    return await _run(ctx, service.remove_fur, index, heavy="fur")


@mcp.tool(**_hints("Preview solid fur", **LOOK))
async def fur_preview(ctx: Context, areas: list[dict] | None = None, scale_unit: str = "mm") -> str:
    """Count solid strands without changing the model. Supply ordered areas, last wins. Omit areas to use applied fur.
    Example [{"side":"+z","style":"porcupine","density":40,"length_mm":6,"lift":.5,"colour":"#975D3B"}].
    Select with side (+x,-x,+y,-y,+z,-z), angle (degrees from side, default 45), part (1-based),
    only (colour range or filament as recolour), or points (model XYZ) with radius_mm. fill
    ({"filament": n}) covers all of that filament, alone or with brush strokes. Omit selectors
    for the whole model (strands that would reach below the plate are left off). Other fields: name, root_mm and tip_mm (diameters), seed,
    spread (placement, 0 evenly spaced to 1 random; default 0.3 porcupine, 1 bumps, 0 toothbrush), vary (0 every strand
    full length to 1, each strand between (1 - vary) and full length; default 0) and lift (0 straight
    out of the skin to 1 tilted towards straight up, at most 60 degrees; default 0; side strands then
    print without supports). Styles: bumps, porcupine (default 6 mm, 0.8 mm root, 0.4 mm tip, 40 per cm2),
    toothbrush (flat patch), fuzzy (slicer-painted skin on side walls; fuzz "felt", "fur" (default) or
    "shaggy" sets fuzzy skin thickness and point distance in fur_slicer_settings),
    hair (bridges from the painted upright skin all round to a removable wall that follows the shape;
    needs manifold3d; default density 150). For hair, length_mm 10-60, line_mm .45, layer_mm .2 and
    first_layer_mm matching the slicer. Density is strands per square cm. Limit 25,000 across all areas.
    For solid strands and hair, optional material and price_per_kg override the body defaults
    in estimate_cost after add_fur. Zero price inherits the body rate."""
    return await _run(ctx, service.fur_preview, areas, scale_unit, heavy="fur")


@mcp.tool(**_hints("Save solid fur as 3MF", **SAVE))
async def export_fur(path: str, ctx: Context, areas: list[dict] | None = None, scale_unit: str = "mm") -> str:
    """Save the areas from fur_preview as separate filament parts. Omit areas to use applied fur.
    Strands require manifold3d. Check thin tips and supports. For hair, preserve orientation and scale,
    verify single-line bridges, then cut the strands free close to the removable wall after printing."""
    return await _run(ctx, service.export_fur, path, areas, scale_unit, heavy="fur")


@mcp.tool(**_hints("Slicer settings for fur", **LOOK))
async def fur_slicer_settings(ctx: Context, areas: list[dict] | None = None, scale_unit: str = "mm",
                              slicer_id: str = "") -> str:
    """The slicer settings the fur needs (rows: key, value, label, why; notes; conflict). Omit areas to
    use applied fur. Hair prints as made only at its layer height, first layer and line width, with
    supports off. slicer_id (from list_slicers) says whether export_fur_settings can write a preset for it."""
    return await _run(ctx, service.fur_slicer_settings, areas, scale_unit, slicer_id, heavy="fur")


@mcp.tool(**_hints("Save fur slicer settings as a preset", **SAVE))
async def export_fur_settings(path: str, ctx: Context, slicer_id: str, printer_id: str,
                              areas: list[dict] | None = None, scale_unit: str = "mm") -> str:
    """Write a process preset (.json) for Bambu Studio, OrcaSlicer, Creality Print or another Orca-based
    slicer: it inherits that slicer's own process for the printer and nozzle and changes only what the
    fur needs. The person imports it once (File > Import > Import Configs) and picks it: tell them the steps."""
    return await _run(ctx, service.export_fur_settings, path, areas, scale_unit, slicer_id, printer_id, heavy="fur")


@mcp.tool(**_hints("Skins and inside in several filaments", **LOOK))
async def material_preview(ctx: Context, skins: list[dict] | None = None, inside: dict | None = None,
                           add_outside: bool = False, scale_unit: str = "mm") -> str:
    """What printing the model in different filaments from its outside to its inside would give (a soft TPU skin
    on a PLA inside, or several skins), without changing it. skins: a list from the outside in, 1 to 6 of
    {mm (0.6 to 10, default 2), filament (the number in the slicer, 1 to 32), material (PLA, PETG, ABS, ASA, TPU,
    PA, PC or Other), infill (%), nozzle_mm, colour "#RRGGBB"}; inside: the same without mm; only mm shapes
    anything. Every skin has one thickness all round. add_outside true: the first skin is a coat added on the
    outside, so the model grows by it on every side. materials.parts gives each part's cm3, share and
    thinnest_mm; note says when the model is too thin for some of them; doubts what to look at before printing;
    overlap_cm3 above 0: pieces ran into each other and are made one in the file; overlap_unknown: that could not be told, so offer merge_pieces first.
    The model must be a closed solid (repair it first). Ask the person for thicknesses and filaments; do not
    choose for them. export_materials saves it."""
    return await _run(ctx, service.material_preview, skins, inside, add_outside, scale_unit, heavy="materials")


@mcp.tool(**_hints("Save skins and inside for several filaments", **SAVE))
async def export_materials(path: str, ctx: Context, skins: list[dict] | None = None, inside: dict | None = None,
                           add_outside: bool = False, scale_unit: str = "mm", align_origin: bool = True) -> str:
    """Save a 3MF of the model as one object in parts, its skins from the outside in and its inside, each already
    given its filament number in Bambu Studio or Orca Slicer. skins, inside and add_outside as in
    material_preview. The file does not hold infill, nozzle sizes, colours or interlocking for the slicer: tell
    the person every line of advice in the result, and materials.doubts. Filament colours painted on the model
    are not in this file. Changes nothing in the model."""
    return await _run(ctx, service.export_materials, path, skins, inside, add_outside, scale_unit, align_origin,
                      heavy="materials")


@mcp.tool(**_hints("Make full colour by mixing", **EDIT))
async def make_full_colour(ctx: Context, count: int = 0, min_detail_mm: float = 0.8, printer_id: str = "") -> str:
    """Full colour: group the model's own colours (texture or vertex colours) into up to count colours
    (0 = auto: as few as keep all but the rarest 1% of its colours within DE 8; else 2 to 64) and give
    each a mix of printer_id's colour tools with free shares ("Cyan 70 % + Yellow 30 %"; empty = five
    tools: cyan, magenta, yellow, white, black). Colours are kept apart: a small colour unlike any
    other gets its own group, colours more than DE 3 apart get a mix of their own where one keeps the hue.
    Specks smaller than min_detail_mm are repainted. One undo step; the paint's palette entries carry hex (the colour asked
    for) and recipe {parts [[ink, percent]], label, words, printed_hex, delta_e, out_of_gamut}. Then
    mix_preview shows the mixes and cost, and export_full_colour writes the file."""
    return await _run(ctx, service.full_colour, count, min_detail_mm, printer_id, heavy="full_colour")


@mcp.tool(**_hints("Save a full-colour 3MF", **SAVE))
async def export_full_colour(path: str, ctx: Context, printer_id: str = "", method: str = "mixed",
                             layer_mm: float = 0.0, first_layer_mm: float = 0.0, backing: str = "auto",
                             scale_unit: str = "mm", segment_mm: float = 0.0, colour_skin_mm: float = 0.0,
                             backing_skin_mm: float = 0.0) -> str:
    """Save a full-colour model (make_full_colour first) for the slicer. method mixed (default): a 3MF
    Bambu Studio 2.9.2+ opens with its own mixed filaments: filament k = tool k of printer_id (none:
    the filaments it was mixed from), then one mixed filament per mix; it must be opened on its own as
    a project on an empty plate, or Bambu Studio drops the mixes (Snapmaker Orca: File > Import,
    geometry only). method prusa: the same mixes as PrusaSlicer 2.9.6+ ColorMix extruders, whole
    layers of each filament in turn; open with File > Open Project. method bands: every mix cut into layer
    bands, for any slicer that reads painted 3MF. method dither: every mix cut into small patches of
    its filaments scattered layer by layer (walls in segment_mm segments, 0 = 4 mm; tops in 1 mm
    squares), so tops mix too and no stripes; any slicer that reads painted 3MF. For bands and dither
    the slicer must use exactly layer_mm and first_layer_mm. layer_mm 0 = 0.2 (mixed) or 0.12,
    first_layer_mm 0 = 0.2. backing = auto, white, black, none or matched. matched (mixed only, needs a
    white and a black tool; the model must be closed): white under the light colours and black under the
    dark. The painted model is saved as one object of two parts: the backing most colours want, inside
    included, and the other backing reaching colour_skin_mm + backing_skin_mm (0 = 0.8 each, 0.6 to 3) in
    under the colours that want it. The person must set Bambu Studio's "Maximum width of a segmented
    region" to colour_skin_mm, or the mixes fill the whole model; slicer_steps says so. skins says how much
    of the surface is white and which backing is inside. Writes a -how-to-print.txt beside
    it; tell the person slicer_steps and notes. Changes nothing in the model."""
    return await _run(ctx, service.export_full_colour, path, printer_id, method, layer_mm, first_layer_mm,
                      backing, scale_unit, None, segment_mm, colour_skin_mm, backing_skin_mm)


@mcp.tool(**_hints("Make a mixing calibration card", **SAVE))
async def make_mixing_card(path: str, ctx: Context, printer_id: str = "", layer_mm: float = 0.0,
                           first_layer_mm: float = 0.0, backing: str = "auto") -> str:
    """Save a calibration card 3MF: one 10 mm tile per colour printer_id's colour tools can mix, on a
    plate, printed with the same layer bands as export_mixed_3mf, plus a legend (HTML, rows A.. and
    columns 1.., with a column to write the measured colour in) and a JSON of the predicted colours.
    Heights and backing as in export_mixed_3mf. Needs no model."""
    return await _run(ctx, service.mixing_card, path, printer_id, layer_mm, first_layer_mm, backing,
                      about_model=False)


@mcp.tool(**_hints("Read a mixing calibration card", **LOOK))
async def read_mixing_card(path: str, ctx: Context, printer_id: str = "") -> str:
    """Read a printed calibration card's -card.json (written beside every card by make_mixing_card), to
    measure it: its tiles (pos such as A1, recipe label, predicted colour, how many filaments), its
    filaments and layer heights. matches = the card's filaments are the ones now loaded for printer_id
    (empty = no printer); only then can a calibration from it be kept, and why says what to do when
    not. At least min_mixed of the mixed tiles must be measured. Changes nothing."""
    return await _run(ctx, service.read_mixing_card, path, printer_id, about_model=False)


@mcp.tool(**_hints("Fit the mixing model to a measured card", destructive=False, idempotent=True))
async def fit_mixing_calibration(card_path: str, ctx: Context, measured: dict[str, str] | str | None = None,
                                 printer_id: str = "", save: bool = False) -> str:
    """Fit the colour-mixing model to the measured colours of a printed calibration card. measured =
    {"A1": "#aabbcc", ...} or text, one tile a line: "A1 #aabbcc", "A1 lab 52.1 -30.2 10.0" (CIE L*a*b*,
    D65) or "A1 rgb 12 200 34". Measure tiles on a side wall, not the top. Each filament's own tile sets
    the colour it really prints as; at least 6 mixed tiles fit the model. before = the card's own
    predictions vs measured (DE2000 median, worst, count), after = the fitted model on the same tiles,
    check = the fitted model on tiles left out of the fit (the honest figure); better = check beats the
    card. save=true keeps it for printer_id and every preview, export and new card uses it from then
    on, but only when better and the card's filaments are the ones loaded now. Tell the person the
    figures and the notes. Does not change the model."""
    return await _run(ctx, service.fit_mixing_calibration, card_path, measured, printer_id, save,
                      about_model=False)


@mcp.tool(**_hints("Show the mixing calibration", **LOOK))
async def mixing_calibration(ctx: Context, printer_id: str = "") -> str:
    """Whether a calibration is kept for printer_id (empty = no printer) and whether it applies to the
    filaments loaded now (it applies only to the same filaments in the same order), with the date it
    was fitted and how far predictions were off before and after. Changes nothing."""
    return await _run(ctx, service.mixing_calibration, printer_id, about_model=False)


@mcp.tool(**_hints("Forget the mixing calibration", destructive=True, idempotent=True))
async def forget_mixing_calibration(ctx: Context, printer_id: str = "") -> str:
    """Stop using the calibration kept for printer_id (empty = no printer): previews, exports and cards
    go back to the published mixing model. Does not change the model."""
    return await _run(ctx, service.forget_mixing_calibration, printer_id, about_model=False)


@mcp.tool(**_hints("Show mixing tools", **LOOK))
async def cmyk_tools(ctx: Context, printer_id: str = "") -> str:
    """A printer's tools for colour mixing: how many, how it changes filament (toolchanger in seconds,
    or single_nozzle that purges every change), and each tool's role (colour, support, spare, off) and
    colour. custom = set by the person; warnings say what to expect. Empty printer_id = the printer last
    used in check_printer or estimate_cost, else five tools on one nozzle. Changes nothing."""
    return await _run(ctx, service.cmyk_tools, printer_id, about_model=False)


@mcp.tool(**_hints("Set mixing tools", destructive=False, idempotent=True))
async def set_cmyk_tools(ctx: Context, printer_id: str = "", tools: dict | None = None) -> str:
    """Set a printer's tools for colour mixing, kept for that printer between runs. tools: the block
    cmyk_tools returns with roles and colours changed; its slots list has one entry per tool, in order,
    each {"role": "colour"|"support"|"spare"|"off", "hex": "#rrggbb" for a colour tool}. Between 1 and 9
    colour tools; how the printer changes filament stays its own. Leave tools out to go back to the
    printer's own tools. Does not change the model."""
    return await _run(ctx, service.set_cmyk_tools, printer_id, tools, about_model=False)


@mcp.tool(**_hints("Remove filament paint", **EDIT))
async def clear_colours(ctx: Context) -> str:
    """Take the filament paint off and go back to the model's own colours."""
    return await _run(ctx, service.clear_colours)


# ---------------------------------------------------------------------- history
@mcp.tool(**_hints("Undo", **EDIT))
async def undo(ctx: Context) -> str:
    """Go back one state."""
    return await _run(ctx, service.undo)


@mcp.tool(**_hints("Redo", **EDIT))
async def redo(ctx: Context) -> str:
    """Go forward one state."""
    return await _run(ctx, service.redo)


@mcp.tool(**_hints("Revert to the file", **EDIT))
async def revert(ctx: Context) -> str:
    """Discard every change and return to the file as loaded."""
    return await _run(ctx, service.revert)


# ====================================================================== saving
@mcp.tool(**_hints("Save as STL", **SAVE))
async def export_stl(path: str, ctx: Context, scale_unit: str = "mm", align_origin: bool = True) -> str:
    """Write the current mesh as a print-ready binary STL. scale_unit: mm, cm or in (source units).

    The result reports is_solid and any warnings: an open surface is sliced by a
    printer as a single-wall shell with no infill, so repair it before printing."""
    return await _run(ctx, service.export_stl, path, scale_unit, align_origin)


@mcp.tool(**_hints("Save the model", **SAVE))
async def export_model(path: str, ctx: Context, format: str = "", scale_unit: str = "mm",
                       align_origin: bool = True, parts: bool = False) -> str:
    """Save the model. format: stl, 3mf (keeps filament colours, for the slicer), obj (with texture),
    obj_colours (one OBJ with a colour on each point, from the texture or the model's own colours, as Tripo
    exports it: Bambu Studio and Creality Print match them to the filaments), obj_quads (four-sided faces, for sculpting and game tools), glb or gltf (with texture, for the web
    and game engines), ply, off. Empty format takes it from the file extension. parts (3MF only):
    each part its own object. Parts that lay_out_parts spread over several plates (and that are still
    there) are saved one 3MF per plate beside path, "<name> - plate 1 of N.3mf" and so on; result.plates
    lists them. A slicer keeps plates only in its own project files, which would replace the printer set
    up in it, so each plate is a plain 3MF that opens on the printer and filaments already chosen."""
    fmt = (format or os.path.splitext(path)[1].lstrip(".") or "stl").lower()
    return await _run(ctx, service.export_model, path, fmt, scale_unit, align_origin, parts)


@mcp.tool(**_hints("Where to split a figure", **LOOK))
async def figure_cuts(ctx: Context, scale_unit: str = "mm") -> str:
    """Where to cut a figure (a character, a statue) into its body, head, arms and legs, so each
    prints well and fits: one flat cut per limb at its narrowest place near the body (an arm hanging
    so close to the body that a level cut would fall well below the shoulder gets a slanted cut at
    the shoulder, in the gap beside the torso). Each cut has
    a name ("Head", "Arm (left)": left as seen from the front), normal, offset_mm (as cut_plane takes
    them), at (the limb's middle on the plane), diameter_mm, and a suggested joint (ball for a head
    or an arm, pin for a leg). Changes nothing. A model that is not a figure gets no cuts and a note."""
    return await _run(ctx, service.figure_cuts, scale_unit)


@mcp.tool(**_hints("Split a figure", **EDIT))
async def split_figure(cuts: list[dict], ctx: Context, gap_mm: float | None = None, scale_unit: str = "mm") -> str:
    """Cut a figure at each of `cuts` (from figure_cuts; each {"name", "normal", "at", "joint"}, the
    joint "none", "pin", "dowel", "snap", "ball" or "posable"): every cut goes through its own limb only,
    the limb moved gap_mm (default 5) out along its normal, and joined as chosen. "posable" is the ball
    that tilts a long way, made for a close fit that holds a pose (Poseable) on the printer chosen in the
    print check; its row in the result gives tilt_deg and gap_edge_mm, and a limb too thin or too wide
    for it is refused by name. For other fits, or to place joints yourself, use preview_cuts and
    make_cuts. All the cuts are one step:
    one undo takes the whole split back. A cut that cannot be made is refused by name, nothing
    changed. Afterwards list_parts and export_by_printer give each part its own printer."""
    return await _run(ctx, service.split_figure, cuts, gap_mm, scale_unit, heavy="split_figure")


# ---------------------------------------------------------------- drawn cuts
CUTS_FIELDS = """\
cuts: a list of at most 24 cuts, each a dict {"id", "name", "normal", "at", "scope", "joint"},
  and "loop" for a curved one.
  id: text, different for every cut (default "c1", "c2"...). name: up to 40 characters, used in messages.
  normal: [x, y, z], the way the plane faces (model space, Z up; not all zero). The part on that side is
  the one that moves away when the cuts are made. at: [x, y, z], a point the plane passes through, in
  the model's own units (scale_unit). With scope "limb" (the default) the cut goes through the one limb
  the plane crosses nearest `at` (put `at` in the middle of the limb); "all" cuts everywhere the plane
  crosses the model; "main" does too, but leaves small bits on (an outline with under 2% of the model's
  volume on one side of it is not cut: the stones of a rough base). A cut with a ball or posable ball needs scope "limb".
  loop (optional): a curved cut instead of a flat one, to follow a shoulder or a collar: 4 to 60 points
  [x, y, z] on the model's surface, in order once round the limb, the first not repeated. Each is moved
  onto the surface, and a smooth face goes through them all. Put them closer together where the line
  bends. Leave out normal, at and scope: they are worked out from the loop and preview_cuts returns them as
  frame.n (the way the parts pull apart) and frame.origin. A curved cut takes "none", "tab", "pin", "dowel"
  or "snap", each on a small flat pad in the curved face; a ball or posable ball needs a flat cut.
  joint: {"mode": "auto", "kind": K} lets Meshwright place the joints. K is "none" (flat faces, to glue),
  "tab" (one locking tab on each separate outline of the cut), "pin", "dowel", "snap" (snap pin), "ball"
  (a ball joint that clicks into a socket) or "posable" (the ball that tilts a long way; add "fit":
  "hold" for Poseable, a close fit meant to hold a pose, or "free", a loose fit so the limb swings;
  default "hold"). Or {"mode": "hand", "items": [...]} (up to 24; an empty list is no joint) places each
  joint yourself. Each item is {"id", "kind", "u", "v", "angle_deg", "width_mm", "thick_mm",
  "diameter_mm", "depth_mm", "clearance_mm", "ridge", "flip"}: kind is "tab", "pin", "dowel", "snap",
  "ball" or "posable"; u and v are millimetres from `at` along the frame's u and v directions that
  preview_cuts returns (cuts[].frame); angle_deg turns a tab on the face; width_mm and thick_mm are a
  tab's size; diameter_mm is a round joint's (a posable ball's is the ball); depth_mm the peg's length
  (not for a ball); a size left 0 is worked out for that place, and preview_cuts says how large each can
  be (joints[].limits). clearance_mm is the room each side, 0 to 1 (a posable ball 0 to 0.6); leave it out
  to use the one kept for the printer with a fit test strip, else the usual for its kind. ridge (a tab,
  default true) is the click ridge; flip true puts the peg on the part that moves away, false (the
  default) on the part that stays (a dowel has none). A posable item takes only u, v, diameter_mm,
  clearance_mm, "fit", flip (leave it out or null and Meshwright picks the side that tilts further) and
  "placed" (true to keep u and v where given; otherwise it places the ball). A ball or posable ball must
  be the only joint on its cut.
scale_unit: what one unit of the model is ("mm", "cm", "in"); every size in the result is in millimetres.
printer_id: whose joints these are (from list_printers or list_my_printers): its kind (filament or
  resin), its finest line and the clearances kept for it. Its size is never used; for cuts chosen by size
  use cut_to_fit. Empty: the printer last used with check_printer, else a generic filament printer."""

RULES = """\
How to use cuts: the person decides where to cut and which joint each cut has; do not choose cuts from
the printer's size (cut_to_fit does that, and has no joints). Show them preview_cuts and let them agree
before make_cuts. No joint is promised to hold or to click: that depends on the printer and the material,
and nothing here has been test-printed, so say so, and suggest a fit test strip (fit_strip) first."""


def _with_cuts(fn):
    def indented(text):
        return text.replace("\n", "\n    ")
    fn.__doc__ = fn.__doc__.replace("{CUTS}", indented(CUTS_FIELDS)).replace("{RULES}", indented(RULES))
    return fn


def _brief_preview(out: dict) -> dict:
    """preview_cuts without the drawing data: each joint's shape, each cut's outline and a curved cut's face are
    the window's."""
    out = dict(out)
    shown = []
    for c in out.get("cuts") or []:
        c = dict(c)
        c["outline_loops"] = len(c.pop("outline", None) or [])
        c.pop("face", None)
        c["joints"] = [{k: v for k, v in j.items() if k != "shape"} for j in c.get("joints") or []]
        shown.append(c)
    if "cuts" in out:
        out["cuts"] = shown
    return out


@mcp.tool(**_hints("Suggest cuts", **LOOK))
async def suggest_cuts(ctx: Context, posable: bool = False, scale_unit: str = "mm", printer_id: str = "") -> str:
    """Find where this model parts well, whatever it is: a figure on a base, a scene, an animal, a machine. It is
    looked at from 21 directions for places that are narrow for the size of what they hold: the base, the head,
    arms, legs, a bag, a tail. Returns cuts, ready for preview_cuts and make_cuts as they are, best first (at most
    12; each with a name, left as seen from the front), and notes in plain words. The cuts have been worked out
    together on the model itself, so none crosses another, and each has the joint that fits: a locking tab, else
    a pin, else none (to glue). A cut may be curved where the narrowest way through bends, round a chin or a
    shoulder: it then has a loop (points round the limb) as well, and preview_cuts and make_cuts take it as it is.
    posable: posable balls for the head, arms and legs where they fit (a ball needs a flat cut, so those stay flat).
    printer_id as for preview_cuts. Changes nothing. Show the person what is suggested (preview_cuts, then a snapshot or the
    names) and let them keep, change or drop each cut before make_cuts; they may want fewer. Up to a minute on a
    model of five million triangles. For a plain figure where each limb's joint is all that is to be chosen,
    figure_cuts and split_figure are simpler."""
    return await _run(ctx, service.suggest_cuts, posable, scale_unit, printer_id, heavy="suggest_cuts")


@mcp.tool(**_hints("Preview drawn cuts", **LOOK))
@_with_cuts
async def preview_cuts(cuts: list[dict], ctx: Context, scale_unit: str = "mm", printer_id: str = "") -> str:
    """What cuts would do, without cutting: for each, whether it can be made (ok), its area_mm2 and how
    thick the model is there (thickness_mm), its frame (origin, u, v, n: the directions a hand-placed
    joint's u and v follow), its joints with every size filled in (joints[]: kind, u, v, diameter_mm,
    depth_mm, clearance_mm, ok, and limits, the range each size can take) and its problems in plain
    words: level "stop" means it cannot be made as it is (what to change is in the message), "note" is
    good to know. Also parts: how many parts the cuts make together (dowels not counted). Changes
    nothing and writes nothing to the log. Each cut's own plane and joints are worked out against the
    others, so cuts that cross inside the model, or leave nothing between them, are reported on both. A
    joint on a curved cut also has at, the middle of its flat pad.

    {CUTS}

    {RULES}"""
    out = await _run(ctx, service.preview_cuts, cuts, scale_unit, printer_id, raw=True)
    return json.dumps(_strip(_brief_preview(out)), indent=1, default=str)


@mcp.tool(**_hints("What the cuts save", **LOOK))
@_with_cuts
async def cuts_savings(cuts: list[dict], ctx: Context, scale_unit: str = "mm", printer_id: str = "") -> str:
    """What making these cuts would save in supports: the space under overhangs and the height, for the
    model whole against its parts, each laid its best way up. Returns before (support_cm3, height_mm),
    after (support_cm3, tallest_mm), saved_percent (null where the model needed under 0.5 cm³; negative
    where the parts need more), the number
    of parts, and a note. It is not a slicer's figure and the note says so: use it to compare, never to
    buy filament or resin by. Refused in words, with nothing changed, where preview_cuts reports a stop.
    Changes nothing; may take several seconds.

    {CUTS}"""
    return await _run(ctx, service.cuts_savings, cuts, scale_unit, printer_id, heavy="cuts_savings")


@mcp.tool(**_hints("Check how far a posable ball moves", **LOOK))
@_with_cuts
async def check_motion(cuts: list[dict], cut_id: str, ctx: Context, scale_unit: str = "mm",
                       printer_id: str = "") -> str:
    """How far the posable ball of one cut lets its limb move, measured on the parts as they would be made
    with all of `cuts` (cut_id: that cut's id; it must have a posable ball). Returns tilt (smallest_deg
    and largest_deg: the tilt each way before something touches, depending on which way it leans, and
    rows, one per direction), whether it turns all the way round, pull (whether the limb pulls straight
    off, with a message), gap_mm (the widest gap at the edge when it is straight: oval or leaning limbs
    leave a wider one), a message and notes. This is geometry measured on the model, not a print:
    whether a printed joint holds a pose is not known. Changes nothing; takes a few seconds on a big
    model.

    {CUTS}"""
    return await _run(ctx, service.check_motion, cuts, cut_id, scale_unit, printer_id, heavy="check_motion")


@mcp.tool(**_hints("Make the drawn cuts", **EDIT))
@_with_cuts
async def make_cuts(cuts: list[dict], ctx: Context, gap_mm: float | None = None, labels: bool = False,
                    label_height_mm: float = 0.0, scale_unit: str = "mm", printer_id: str = "") -> str:
    """Make every cut in `cuts` at once, each part closed, with its joints, the parts moved apart by
    gap_mm (1 to 200, default 5; more where a peg needs the room to come clear, so each cut reports its own
    gap_mm). All the cuts are planned on the model as it is, so their order does not matter. Anything
    preview_cuts calls a "stop" refuses the whole call by cut name, and nothing is changed. All the cuts
    are one step: one undo takes everything back. labels: the same letter cut into both faces of each cut
    (A, B, C...; left off a curved cut and a posable ball's; label_height_mm 0 = the largest that fits,
    else at least the printer's smallest readable letter). Give make_cuts the same printer_id and cuts that preview_cuts was shown, so what is made is
    what was shown. The result's made reports parts, gap_mm, dowels, notes and, for each cut, its id,
    name, joint, how many joints, gap_mm and notes; a posable ball also gives tilt (smallest_deg,
    largest_deg, measured on the parts, left out on a very large model: use check_motion) and
    gap_edge_mm. Afterwards list_parts, lay_out_parts and export_by_printer work on the parts.

    {CUTS}

    {RULES}"""
    spec = {"height_mm": label_height_mm} if labels else None
    return await _run(ctx, service.make_cuts, cuts, gap_mm, spec, scale_unit, printer_id, heavy="make_cuts")


@mcp.tool(**_hints("Save drawn cuts", **SAVE))
async def save_cuts(path: str, ctx: Context, cuts: list[dict] | None = None, scale_unit: str = "mm") -> str:
    """Save drawn cuts and their joints to a small JSON file (path, .json is added), without the model, so they can
    be used again: on this model after a repair, or on another like it. cuts: as for preview_cuts; leave them
    out to save the ones make_cuts has just made here. scale_unit as for preview_cuts. Changes nothing in the
    model. Ask the person where to save it. Returns path and cuts, how many were saved."""
    return await _run(ctx, service.save_cut_recipe, path, cuts, scale_unit)


@mcp.tool(**_hints("Open saved cuts", **LOOK))
async def open_cuts(path: str, ctx: Context, scale_unit: str = "mm") -> str:
    """Read a file save_cuts (or Draw cuts in the window) made and place its cuts on the model open now. Returns
    cuts, ready to give to preview_cuts and then make_cuts ("use" false: the person had left that one out, so
    ask before making it), saved_on (the model they were drawn on), fit and scale, and notes in plain words.
    fit: "same" (exactly where they were), "scaled" (the same shape at another size: moved and resized to
    match, scale times as large) or "other" (a different shape: each cut is at the same share of the width,
    depth and height, so it may be in the wrong place: show the person preview_cuts for every one). Cuts
    nothing and changes nothing."""
    return await _run(ctx, service.open_cut_recipe, path, scale_unit)


# ---------------------------------------------------------------- fit test strip
FIT_KINDS = ("tab", "pin", "dowel", "snap", "ball", "posable_hold", "posable_free")


@mcp.tool(**_hints("Make a fit test strip"))
async def fit_strip(kind: str, ctx: Context, printer_id: str = "", centre_mm: float | None = None,
                    folder: str = "") -> str:
    """Make a small test print for one kind of joint on one printer and save it as an STL. folder: where to
    save it, a folder that is there (ask the person, for example their Documents; nothing in it is replaced);
    empty: a temporary folder that is deleted when this assistant closes, so say that. The strip is a bar with five holes at rising clearances, numbered from 1, and the peg (or a numbered peg for
    each hole) to try in them. kind: "tab", "pin", "dowel", "snap", "ball", "posable_hold" (the posable
    ball, Poseable) or "posable_free" (Free). printer_id from list_printers or list_my_printers; empty: the
    printer last used with check_printer. centre_mm: the clearance (each side) the five are spread round, for
    a second strip; empty: the usual for this joint and kind of printer. Returns steps (the five clearances in
    order, mm each side; hole 1 has the first), current_mm (the one in use now), file (the path of the saved
    STL: this tool does not open it or print it, so tell the person where it is and have them open it in
    their slicer), temporary, size_mm, notes, warnings (for example the strip is bigger than the plate) and message
    (what the person does with it). Needs no open model and does not touch one. The gap the strip finds is
    for the material and print settings it is printed with; another filament or resin may need a strip of its
    own. Nothing here has been test-printed."""
    out = await _run(ctx, service.fit_strip, kind, printer_id, None if centre_mm is None else float(centre_mm), folder,
                     heavy="fit_strip", about_model=False, raw=True)
    if out.get("success") and out.get("temporary"):
        out["message"] += (" This file is in a temporary folder, deleted when the assistant is closed: open it in the "
                           "slicer or copy it somewhere else first.")
    return json.dumps(_strip(out), indent=1, default=str)


@mcp.tool(**_hints("Clearance kept for each joint", **LOOK))
async def fit_strip_current(ctx: Context, printer_id: str = "") -> str:
    """The clearance (mm each side) used now for each kind of joint on this printer: clearances is
    {kind: {"mm", "remembered"}} for tab, pin, dowel, snap, ball, posable_hold and posable_free, where
    remembered true means the person settled on it with a fit test strip, and false that mm is the usual one
    for this kind of printer. printer_id as for fit_strip. Changes nothing."""
    return await _run(ctx, service.fit_strip_current, printer_id, about_model=False)


@mcp.tool(**_hints("Keep the answer to a fit test strip", idempotent=True))
async def fit_strip_answer(kind: str, steps: list[float], answer: int | str, ctx: Context,
                           printer_id: str = "") -> str:
    """Keep what the person found after printing and trying a fit test strip. Only call this with what the
    person says they felt: never guess an answer, never try one to see what happens, because a number kept is
    used by every cut for that printer and that joint from then on. kind and printer_id as in the fit_strip
    call; steps: that call's steps; answer: the number of the hole (1 to 5) that fitted best, or "all loose"
    (every one was too slack) or "all tight" (none went in), or "usual" (steps []) to forget the one kept
    and use the usual clearance again. A number is kept at once for this printer and
    joint (a printer from list_printers or list_my_printers is needed; a kept one replaces the one before);
    "all loose" and "all tight" keep nothing and leave what was kept as it was. Returns clearance_mm (null
    for "all loose" and "all tight"), remembered, next_steps (the clearances of a further strip to print, or
    null) with next_centre_mm (pass it to fit_strip as centre_mm), and a message to tell the person. A number
    at the end of the strip is still kept, as the best so far, and a further strip is offered. How well a
    joint holds depends on the printer and the material; the strip finds the gap that fits best, and does not
    promise a click or a hold."""
    return await _run(ctx, service.fit_strip_answer, kind, printer_id, steps, answer, about_model=False)


@mcp.tool(**_hints("List the parts", **LOOK))
async def list_parts(ctx: Context, scale_unit: str = "mm") -> str:
    """The model's parts in order (its pieces grouped where they touch): each one's size in mm and
    its box corners, and `key` for export_by_printer. After a cut, part 1 is usually the lower one."""
    return await _run(ctx, service.parts_overview, scale_unit)


@mcp.tool(**_hints("Save one file per printer", **SAVE))
async def export_by_printer(path: str, printers: list[str], ctx: Context, key: str = "", scale_unit: str = "mm",
                            align_origin: bool = True) -> str:
    """Give each part its own printer and save one file per printer beside `path`, named after the
    model and the printer ("Robot - Elegoo Mars 5 Ultra (1 part).stl"). printers: one printer id per
    part, in list_parts order (ids from list_printers or list_my_printers); always pass key from
    list_parts, so a model changed in between is refused rather than given to the wrong parts. A file of
    the same name already there is replaced (named in `replaced`). A filament printer gets a 3MF (each part its own object, with
    the filament colours); a resin printer gets an STL (one colour). A part bigger than its printer's
    plate is still saved, and the result's notes say which, so a bigger printer can be chosen."""
    return await _run(ctx, service.export_by_printer, path, printers, key, scale_unit, align_origin)


@mcp.tool(**_hints("Slicers on this PC", **LOOK))
async def list_slicers(ctx: Context) -> str:
    """The slicers installed on this PC (Bambu Studio, OrcaSlicer, PrusaSlicer, Creality Print, CHITUBOX...),
    each with the id open_in_slicer takes."""
    return await _run(ctx, service.slicers, about_model=False)


@mcp.tool(**_hints("Open in a slicer"))
async def open_in_slicer(slicer_id: str, ctx: Context, scale_unit: str = "mm", align_origin: bool = True,
                         full: dict | None = None) -> str:
    """Save a copy of the model (3MF with its filament colours for a filament slicer, STL for resin)
    and start that slicer with it. slicer_id from list_slicers. A model painted in full colour is saved
    for mixing (Bambu Studio mixed filaments, PrusaSlicer ColorMix, layer bands for the others), with
    the slicer steps in the result's full_colour; `full` takes the settings export_full_colour does
    ({printer_id, method, layer_mm, first_layer_mm, backing, inks, segment_mm}), the method only where
    that slicer mixes with it. Starts a program on the person's PC,
    so only do this when they asked to open the model in their slicer."""
    return await _run(ctx, service.open_in_slicer, slicer_id, scale_unit, align_origin, full)


@mcp.tool(**_hints("Save the textures", **SAVE))
async def export_textures(folder: str, ctx: Context) -> str:
    """Write every texture map as a PNG into `folder`, with a UV guide, for editing in an image editor."""
    return await _run(ctx, service.export_texture_pack, folder)


@mcp.tool(**_hints("Make a model pack", destructive=False))
async def make_model_pack(folder: str, ctx: Context, model_files: bool = True, web_preview: bool = True,
                          zip: bool = False, name: str = "") -> str:
    """Make a new '<name> - model pack' folder inside `folder`: the model as GLB, OBJ, 3MF and STL,
    a light 3D preview page for websites, an index page, and a zip if asked. `name` is what the pack
    and every file in it are called (e.g. 'samurai-model'); empty uses the model's file name. The pictures from every
    side and the turntable videos are drawn by the app's 3D view, so they come from the Model pack
    card in the app; use snapshot with save_to for quick pictures here. The background picture and
    logo set with set_pack_branding go into the pack's brand/ folder and onto its pages."""
    def make():
        try:
            started = service.pack_start(folder, model_files, web_preview, name)
            finished = service.pack_finish(zip)
        except Exception:
            service.pack_cancel()
            raise
        result = finished.get("result", {})
        return {"success": True, "folder": started["pack"]["folder"], "models": started["pack"]["models"],
                "web": started["pack"].get("web"), "size_mb": result.get("size_mb"), "zip": result.get("zip")}
    return await _run(ctx, make, heavy="pack")


@mcp.tool(**_hints("Show model pack branding", **LOOK))
async def pack_branding(ctx: Context) -> str:
    """The background picture and logo every model pack uses (kept between runs until changed):
    file names, sizes, and the logo's corner, size and opacity. None means not set."""
    return await _run(ctx, service.pack_brand, False)


@mcp.tool(**_hints("Set model pack branding", destructive=False, idempotent=True))
async def set_pack_branding(ctx: Context, background_path: str = "", logo_path: str = "",
                            logo_corner: str = "", logo_size: float = 0, logo_opacity: float = 0) -> str:
    """Set the model pack's look, kept for every pack from now on until changed. background_path: a
    picture (PNG, JPEG, WebP, BMP) drawn behind the model instead of a plain colour. logo_path: a logo
    (a PNG with a see-through background looks best) put small in a corner of every picture and video,
    like a watermark. logo_corner: top-left, top-right, bottom-left or bottom-right (default
    bottom-right). logo_size: its longer side as a share of the picture's shorter side, 0.04 to 0.35
    (default 0.12). logo_opacity: 0.1 to 1 (default 0.6). Leave a field empty to keep what is set;
    corner, size and opacity alone move the logo already set."""
    def apply():
        out = None
        if background_path:
            out = service.set_pack_background(background_path)
        if logo_path or logo_corner or logo_size or logo_opacity:
            out = service.set_pack_logo(logo_path, logo_corner, logo_size, logo_opacity)
        return out or service.pack_brand(False)
    return await _run(ctx, apply)


@mcp.tool(**_hints("Remove model pack branding", destructive=True, idempotent=True))
async def clear_pack_branding(ctx: Context, what: str = "both") -> str:
    """Stop using the model pack's background picture, logo, or both (what = background, logo, both)."""
    return await _run(ctx, service.clear_pack_brand, what)


@mcp.tool(**_hints("Fix a whole folder", destructive=False))
async def batch_fix_folder(folder: str, ctx: Context, subfolders: bool = False, fix_small_triangles: bool = True,
                           strict_watertight: bool = True, reduce: str = "none", reduce_value: float = 0,
                           quads: bool = False, format: str = "same") -> str:
    """Start fixing every model in `folder` (and its subfolders if asked) in the background, one at a time:
    repair, small triangles, and only if asked reduce ('percent' or 'faces' with reduce_value) or save as
    quads. Each is saved beside its original as name-GS-date-time-fixed; originals never change.
    format: same (FBX/DAE/BLEND become GLB), stl, 3mf, obj, glb. Returns at once: follow with batch_status.
    Does not touch the open model."""
    options = {"slivers": fix_small_triangles, "strict_watertight": strict_watertight, "reduce": reduce,
               "quads": quads, "format": format}
    if reduce_value:
        options["reduce_value"] = reduce_value
    return await _run(ctx, service.batch_start, folder, subfolders, options, about_model=False)


@mcp.tool(**_hints("Batch progress", **LOOK))
async def batch_status(ctx: Context) -> str:
    """Progress of the folder batch: state, how many are done, the current model and step, each result,
    and the CSV report's path when it ends."""
    return await _run(ctx, service.batch_status, about_model=False)


@mcp.tool(**_hints("Pause, resume or stop the batch"))
async def batch_control(action: str, ctx: Context) -> str:
    """action: pause, resume or stop. Stop ends the current model at once without saving it."""
    act = {"pause": service.batch_pause, "resume": service.batch_resume, "stop": service.batch_stop}.get(
        str(action).lower())
    if act is None:
        return json.dumps({"success": False, "error": "action must be pause, resume or stop"})
    return await _run(ctx, act, about_model=False)


@mcp.tool(**_hints("Save the report", **SAVE))
async def export_report(path: str, ctx: Context) -> str:
    """Write the diagnostics and operation history as JSON."""
    return await _run(ctx, service.export_report, path)


# ====================================================================== resources and prompts
@mcp.resource("meshwright://report")
def current_report() -> str:
    """The current diagnostics and history as JSON."""
    try:
        return json.dumps(service.report(), indent=1, default=str)
    except ServiceError as e:
        return json.dumps({"error": str(e)})


@mcp.prompt(title="Get a model ready to print")
def prepare_for_print(path: str, printer: str = "", height_mm: str = "") -> str:
    """Open a model, fix it, check it against a printer and save it for the slicer."""
    return (f"Use the Meshwright tools to get {path} ready to print"
            + (f" on {printer}" if printer else "")
            + (f" at {height_mm} mm on its longest side" if height_mm else "") + ".\n"
            "Load it and look at it with snapshot. Run make_printable for the printer (it repairs, checks the "
            "size, thickens thin walls, checks it against the printer and estimates the cost), then deal with "
            "what it still reports (loose pieces, slivers, a size that looks wrong). Check it against the printer"
            + (" (find its id with list_printers)" if printer else "") + ". Look again with snapshot, "
            "then save a 3MF next to the original. Tell me what was wrong, what you changed and anything "
            "you left for me to decide. Never pass force=true unless I ask.")


@mcp.prompt(title="Make a model pack for a website")
def pack_for_web(path: str, folder: str) -> str:
    """Fix a model and save everything a web page or shop listing needs."""
    return (f"Use the Meshwright tools: open {path}, repair it, check it with snapshot from the front and "
            f"iso views, then make_model_pack into {folder} with a zip. Save snapshot pictures from the "
            "front, back, left, right and iso views into the pack's folder too. Tell me where everything is.")


def main():
    try:
        mcp.run()
    finally:
        service.close()


if __name__ == "__main__":
    main()
