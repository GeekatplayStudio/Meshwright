"""
Meshwright — mesh analysis, repair and STL preparation for 3D printing.
Geekatplay Studio — Vladimir Chopine

Desktop entry point. AppApi is a thin pywebview adapter over engine.service.MeshService;
all validation, state handling and autosave live in the service.
"""
import contextlib
import functools
import inspect
import json
import os
import queue
import sys
import threading
import time
import traceback
import urllib.parse

import webview

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import fetch, filament_fit, knowledge
from engine import i18n as _i18n
from engine import memory as _memory
from engine import preview as PV
from engine.preview_server import LOOPBACK_ORIGIN, PreviewServer
from engine.runtime import resource_path
from engine.service import MeshService, ServiceError
from engine.validation import ValidationError
from engine.version import __version__
from engine.workspace import Workspace

WEBVIEW2_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"

_state = {'window': None}
_eval_queue: queue.Queue = queue.Queue()
# Models in a window of their own: tab id -> that window (pywebview Window).
_tab_windows: dict = {}


def _window_for(tab_id):
    """The window a message about `tab_id` belongs in: its own, if it has one; else the main one."""
    return _tab_windows.get(tab_id) if tab_id else None


def _push(script: str, tab_id=None):
    _eval_queue.put((script, tab_id))


def _eval_worker():
    """Background worker draining JS evaluation tasks without blocking the engine."""
    while True:
        try:
            script, tab_id = _eval_queue.get()
            win = _window_for(tab_id) or _state['window']
            if win is not None:
                try:
                    win.evaluate_js(script)
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            _eval_queue.task_done()


_eval_thread = threading.Thread(target=_eval_worker, daemon=True)
_eval_thread.start()


def log(message: str, level: str = "info", tab_id: str | None = None):
    """Send a line to the UI console (and stdout). `tab_id`: the model it is about, if any."""
    line = f"[{time.strftime('%H:%M:%S')}] {message}"
    try:
        print(line, flush=True)
    except (UnicodeEncodeError, OSError):
        print(line.encode("ascii", "replace").decode("ascii"), flush=True)
    # A line said during a call from a model's own window goes to that window.
    _push(f"window.meshwright && window.meshwright.log({json.dumps(message)}, {json.dumps(level)}, "
          f"{json.dumps(tab_id)})", tab_id or getattr(_call, "fixed_tab", None))


def progress(**event):
    """Forward a progress event to the UI (toast + progress bar). It names its tab (`tab_id`)."""
    _push(f"window.meshwright && window.meshwright.progress({json.dumps(event)})", event.get("tab_id"))


def incoming(paths, source: str):
    """
    Models to open that the person did not pick in the window: a watched folder found
    them, or ComfyUI / an AI assistant / "Open with" sent them. The page queues them
    and opens each in turn as if it had been dropped in (ui/js/incoming.js).
    """
    _push("window.meshwright && window.meshwright.incoming && "
          f"window.meshwright.incoming({json.dumps({'paths': list(paths), 'source': source})})")


def tab_event(event: dict):
    """
    A tab opened, closed, was parked, came back or became active. The tab strip
    (Phase 3) listens for these; until the page defines `tabEvent` this does nothing.
    """
    _push("window.meshwright && window.meshwright.tabEvent && "
          f"window.meshwright.tabEvent({json.dumps(event)})")


# The tab a call from the page is about, for the thread that runs it. pywebview runs
# every call on a thread of its own, so this is per call. Set by the outermost
# @_guarded frame from the tab on screen when the call began, and read by
# AppApi.svc: a Repair asked for on model A that waits in the queue, or runs for a
# minute while the person looks at model B, still repairs A (§4.5).
_call = threading.local()


# What the save dialog offers for a mixed 3MF and a calibration card.
_MIXED_3MF = ('3MF (*.3mf)', 'All files (*.*)')
# The card's data file is <name>-card.json. pywebview's filter cannot say "-card.json"
# (it takes only *.ext patterns), so the dialog shows JSON files and read_card refuses
# any that is not a card, in words.
_CARD_JSON = ('Calibration card data (*.json)', 'All files (*.*)')
_CUTS_JSON = ('Saved cuts (*.json)', 'All files (*.*)')
# Colours from a picture: only what engine/picture_colours.py PICTURE_EXTENSIONS reads.
_PICTURE_FILES = ('Pictures (*.png;*.jpg;*.jpeg;*.webp)', 'All files (*.*)')


def _bound_tab():
    """The tab the current call is about, or None outside a call (or with no model open)."""
    return getattr(_call, "tab_id", None)


def _guarded(fn):
    """
    Turn service/validation errors into {success:false} results for the UI.

    A result about a model (it carries `state_id`) is also stamped with the tab it
    came from, and with `modified` (anything done to it since it was opened, read from
    its history), taken when the call began: the person may have switched tabs while
    it ran, and the window must not draw one model's result over another (§4.5).
    The workspace is then told the tab changed, which may park another one.
    The call is bound to that tab for its whole length (`_call`), so `self.svc`
    keeps meaning that model even after the window has switched to another one.

    While the binary preview transport is up (Phase 7, `preview_transport`), the
    outermost frame has previews built as raw arrays and hands them to it on the way
    out: the answer carries `preview_url` and `preview_layout` instead of `preview`.
    Otherwise, and for every caller that is not the window, `preview` is base64 as ever.
    """
    def wrapper(self, *args, **kwargs):
        outer = not getattr(_call, "bound", False)
        try:
            # getattr: a method that needs no model (About) must still answer on an
            # AppApi that was never fully built (the packaging test makes one bare).
            ws = getattr(self, "ws", None)
            if outer:
                # From a model's own window: that model. From the main window: the one on screen.
                tab_id = getattr(_call, "fixed_tab", None) or (ws.active_id if ws is not None else None)
                _call.bound, _call.tab_id = True, tab_id
            else:
                tab_id = _call.tab_id               # a call inside a call keeps the outer one's tab
            server = getattr(self, "_preview", None) if outer else None
            binary = server is not None and server.running
            with PV.raw_arrays() if binary else contextlib.nullcontext():
                result = fn(self, *args, **kwargs)
            if ws is not None and isinstance(result, dict) and result.get("success") and "state_id" in result:
                result.setdefault("tab_id", tab_id)
                try:
                    # Whether the model has been changed since it was opened, as the engine
                    # sees it (its history), so the window never guesses from the state number.
                    result["modified"] = ws.modified(result["tab_id"])
                    result["undone"] = ws.undone(result["tab_id"])
                    ws.touched(result["tab_id"])
                except Exception:               # noqa: BLE001 - bookkeeping must not fail an operation
                    traceback.print_exc()
            if binary:
                result = _deliver_preview(server, ws, result)
            return result
        except (ServiceError, ValidationError) as e:
            log(str(e), "error")
            failed = {"success": False, "error": str(e)}
            # Which message it is, for the window to say in the person's language. Only a
            # ServiceError's: other errors' `code` (a cut's LoopError) means something else.
            if isinstance(e, ServiceError) and e.code:
                failed["error_code"] = e.code
                failed["error_params"] = dict(e.params)
            return failed
        except OSError as e:
            # A file the system would not read or write: say which, in words, without the
            # function name or the raw "[Errno 13]" that means nothing to the person.
            log(f"{fn.__name__} failed: {e}", "error")
            traceback.print_exc()
            return {"success": False, "error": _plain_os_error(e)}
        except Exception as e:
            log(f"{fn.__name__} failed: {e}", "error")
            traceback.print_exc()
            if _memory.ran_out(e):
                return {"success": False, "error": _i18n.t("engine.app.no_memory")}
            return {"success": False, "error": _i18n.t("engine.app.went_wrong", kind=type(e).__name__, why=e)}
        finally:
            if outer:
                _call.bound, _call.tab_id = False, None
                _memory.let_go()                    # what the call was done with, once it adds up
    wrapper.__name__ = fn.__name__
    return wrapper


def _plain_os_error(e: OSError) -> str:
    """An OSError in plain words: which file, and what to try."""
    name = os.path.basename(e.filename) if getattr(e, "filename", None) else _i18n.t("engine.app.os.a_file")
    if isinstance(e, FileNotFoundError):
        return _i18n.t("engine.app.os.not_found", name=name)
    if isinstance(e, PermissionError):
        return _i18n.t("engine.app.os.denied", name=name)
    if e.errno == 28 or getattr(e, "winerror", None) in (112, 39):
        return _i18n.t("engine.app.os.no_room")
    return _i18n.t("engine.app.os.other", name=name, why=e.strerror or e)


def _deliver_preview(server: PreviewServer, ws, result):
    """
    The way out of a call made while the binary transport is up. A raw preview at the
    top of a successful answer waits on the loopback server and the answer names it;
    anything else raw (a failed offer, a preview inside another answer) becomes base64,
    because the bridge can only carry JSON. Previews waiting for closed tabs are dropped.
    """
    if isinstance(result, dict):
        preview = result.get("preview")
        # Not running any more: the page turned it off while this call ran.
        if PV.is_raw(preview) and result.get("success") and server.running:
            try:
                result.update(server.offer(result.get("tab_id"), preview))
                del result["preview"]
            except Exception:                   # noqa: BLE001 - the base64 form still works
                traceback.print_exc()
        result = _base64_everywhere(result)
    if ws is not None:
        try:
            server.keep_only(list(ws.tabs))
        except Exception:                       # noqa: BLE001 - bookkeeping must not fail an operation
            traceback.print_exc()
    return result


def _base64_everywhere(value, depth: int = 0):
    """Any raw preview left in an answer, in base64 (the bridge cannot carry numpy arrays)."""
    if depth > 4:
        return value
    if isinstance(value, dict):
        if PV.is_raw(value.get("preview")):
            value["preview"] = PV.to_base64(value["preview"])
        for item in value.values():
            if isinstance(item, (dict, list)):
                _base64_everywhere(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, (dict, list)):
                _base64_everywhere(item, depth + 1)
    return value


def _page_origin() -> str | None:
    """
    The origin pywebview serves the window's page from. With a local index.html it
    starts its own server on 127.0.0.1, on the port `_page_port` chose (42001 unless
    another Meshwright window has it), so this is `http://127.0.0.1:42001` or one of
    the ports after it. None if unknown.
    """
    from urllib.parse import urlsplit
    prefix = None
    win = _state['window']
    if win is not None:
        prefix = getattr(win, "_url_prefix", None)
    if not prefix:
        try:
            from webview import http as webview_http
            prefix = getattr(getattr(webview_http, "global_server", None), "address", None)
        except Exception:                       # noqa: BLE001 - unknown: the page's own word is checked instead
            prefix = None
    if not prefix:
        return None
    parts = urlsplit(str(prefix))
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None


# The operations that take seconds to minutes and gigabytes at their peak. One runs
# at a time across every open model (Workspace.heavy); the rest queue, and each is
# told so. Viewing, switching and light edits (turning, moving, painting, undo) are
# never held up.
def _heavy(operation: str):
    """
    Hold the workspace's heavy-operation gate for the whole call.

    Taken here, at the outermost frame of the call from the page, rather than inside
    the engine: at this point the calling thread holds no other lock, so it can
    never hold a model's lock while it waits for the gate, and the gate's holder can
    never be waiting for a lock this thread has. The gate is re-entrant for its own
    thread, so a heavy method that calls another (export_stl_file style) passes.
    Scripts and the MCP server, which call MeshService directly, are unaffected.
    """
    def deco(fn):
        def wrapper(self, *args, **kwargs):
            # Queued for the model the call is about, not whichever is on screen
            # by the time the gate is reached.
            with self.ws.heavy_op(operation, _bound_tab()):
                return fn(self, *args, **kwargs)
        wrapper.__name__ = fn.__name__
        return wrapper
    return deco


def _three_revision() -> str | None:
    """The Three.js revision the viewport ships with, e.g. "r187".

    Read from the banner scripts/vendor-three.js writes on the first line of the
    bundle, so the About box cannot drift from the file that is really loaded.
    """
    import re
    try:
        with open(resource_path("ui", "vendor", "three.bundle.min.js"), encoding="utf-8") as f:
            found = re.search(r"Three\.js (r\d+)", f.readline())
    except OSError:
        return None
    return found.group(1) if found else None

class AppApi:
    """Exposed to the UI through pywebview."""

    # The binary preview transport (engine/preview_server.py), once the page has asked
    # for it. Private: pywebview exposes every public attribute to the page.
    _preview: PreviewServer | None = None
    _preview_lock = threading.Lock()

    def __init__(self, service: MeshService | None = None, workspace: Workspace | None = None):
        # Every open model is a tab of the workspace; `service`, if given, is the one
        # it starts from (and stays the model on screen while only one is used).
        self.ws = workspace or Workspace(log=log, progress=progress, service=service, push=tab_event)
        # Made here, not on first use: the page's first watch_status and the start-up
        # resume arrive on different threads at once, and must not make two watches.
        from engine.watch import FolderWatch
        self._watch = FolderWatch(on_found=self._watch_found, on_note=self._watch_note)
        self._inbox = None
        self._inbox_lock = threading.Lock()

    def __dir__(self):
        """
        What pywebview offers the page: AppApi's own public methods, and nothing else.
        pywebview reads every public name `dir()` lists and follows any object it finds,
        so without this it read `svc` and walked on into the model on screen and its
        arrays (`mesh.bounding_box.bounding_box...`, new each time) and never finished.
        With tabs restored before the window opens that left the page with no API at
        all (tests/test_api_exposure.py).
        """
        cls = type(self)
        return sorted(n for n in dir(cls) if not n.startswith("_") and inspect.isfunction(getattr(cls, n, None)))

    @property
    def svc(self) -> MeshService:
        """
        The model the current call is about: the one on screen when the page asked,
        even if the window has switched tabs since (see `_call`). Outside a call, the
        model on screen. With none open, an empty service: "No model loaded." as ever.
        """
        # A call from a model's own window that is not @_guarded still means that model.
        bound = _bound_tab() or getattr(_call, "fixed_tab", None)
        if bound is not None:
            tab = self.ws.tabs.get(bound)
            if tab is None:
                raise ServiceError(_i18n.t("engine.app.closed_before"))
            return tab.svc
        return self.ws.active_service()

    def set_window(self, window):
        _state['window'] = window

    @property
    def _window(self):
        """The window the call came from (a model's own, or the main one): its dialogs open there."""
        return getattr(_call, "window", None) or _state['window']

    # ------------------------------------------------------------------ dialogs
    #
    # These return a path, and the interface treats the return value as one:
    #     const path = await api().select_file_dialog();
    #     if (path) loadFile(path);
    # So they must return a string or nothing — never the {success: false} object
    # the @_guarded decorator produces, which is truthy and would be handed to
    # loadFile() as if it were a path. Failures are caught and logged here instead.

    MODEL_FILE_TYPES = (
        '3D Models (*.blend;*.obj;*.fbx;*.glb;*.gltf;*.stl;*.ply;*.3ds;*.dae;*.3mf;*.off;*.zip)',
        'Wavefront OBJ (*.obj)',
        'Autodesk FBX (*.fbx)',
        'Blender project (*.blend)',
        'GLTF and GLB (*.glb;*.gltf)',
        'STL (*.stl)',
        'PLY (*.ply)',
        'ZIP of models (*.zip)',
        'All files (*.*)',
    )
    IMAGE_FILE_TYPES = (
        'Images (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tga;*.tif;*.tiff)',
        'PNG (*.png)',
        'JPEG (*.jpg;*.jpeg)',
        'All files (*.*)',
    )

    def _dialog(self, what: str, mode, **kwargs):
        """
        Open one native dialog and return the single path it produced.

        Returns None when there is no window yet, when the user cancels, or when
        the platform dialog itself fails — the caller cannot tell those apart, and
        does not need to: in all three cases nothing was chosen.
        """
        window = self._window
        if window is None:
            log(_i18n.t("engine.app.dialog.not_yet", what=_dialog_words(what)), "warn")
            return None
        try:
            result = window.create_file_dialog(mode, **kwargs)
        except Exception as exc:
            log(_i18n.t("engine.app.dialog.failed", what=_dialog_words(what), why=exc), "error")
            traceback.print_exc()
            return None
        if isinstance(result, (list, tuple)):
            return result[0] if result else None
        return result or None

    def select_file_dialog(self) -> str:
        """Windows' own Open dialog, still reachable from inside Meshwright's."""
        return self._dialog("open model", webview.FileDialog.OPEN,
                            allow_multiple=False, file_types=self.MODEL_FILE_TYPES) or ""

    def select_folder_dialog(self) -> str:
        return self._dialog("choose folder", webview.FileDialog.FOLDER) or ""

    def select_image_dialog(self) -> str:
        return self._dialog("choose image", webview.FileDialog.OPEN,
                            allow_multiple=False, file_types=self.IMAGE_FILE_TYPES) or ""

    def _save_dialog(self, default_name: str, file_types):
        """Where to save. None means the user cancelled or the dialog failed."""
        return self._dialog("save", webview.FileDialog.SAVE,
                            save_filename=default_name, file_types=file_types)

    # ------------------------------------------------------------------ Meshwright's own file browser
    #
    # Windows' Open dialog can show a picture of a Word document but not of a model:
    # it draws 3D thumbnails through Microsoft's 3D Viewer, which is not part of
    # Windows 11 any more. So Meshwright browses for itself, and engine.quicklook
    # draws each file — from a sample, in a fraction of the time opening it costs.

    @_guarded
    def browse_places(self) -> dict:
        from engine import browse
        return {"success": True, **browse.places()}

    @_guarded
    def browse_folder(self, path: str = "", show_all: bool = False) -> dict:
        from engine import browse
        listed = browse.listing(path, show_all)
        if not listed["error"]:
            browse.note_folder(listed["path"])
        return {"success": True, **listed}

    @_guarded
    def browse_recent(self) -> dict:
        from engine import browse
        return {"success": True, "files": browse.recent_files()}

    @_guarded
    def browse_forget_recent(self) -> dict:
        """Clear history: everything opened and saved, and the pictures of them."""
        from engine import browse
        browse.forget_all()
        return {"success": True}

    @_guarded
    def browse_history(self) -> dict:
        """What the Open dialog shows first: models worked on, and files saved from here."""
        from engine import browse
        return {"success": True, **browse.history()}

    @_guarded
    def browse_forget(self, path: str, group: str = "") -> dict:
        """Take one file out of the history. The file itself is left alone."""
        from engine import browse
        return {"success": True, "forgotten": browse.forget(path, group)}

    @_guarded
    def browse_history_picture(self, path: str) -> dict:
        from engine import browse
        return {"success": True, **browse.history_picture(path)}

    @_guarded
    def browse_keep_picture(self, path: str, picture: str) -> dict:
        """
        A picture of the model on screen, taken just after it was opened or saved.

        The window takes it a moment later, so by then a different model may be
        showing. It is kept only if `path` is the file now open or one saved from
        it since, so a card never carries a picture of some other model.
        """
        from engine import browse

        def same(other) -> bool:
            try:
                return bool(other) and os.path.normcase(os.path.abspath(other)) == os.path.normcase(os.path.abspath(path))
            except (TypeError, ValueError):
                return False
        on_screen = same(self.svc.file_path) or any(
            str(step.get("operation", "")).startswith("export") and same(step.get("path"))
            for step in list(self.svc.history))
        if not on_screen:
            return {"success": True, "kept": None}
        # A model out of a ZIP is in the history as the ZIP (fetch.origin), so its card
        # takes the picture.
        return {"success": True, "kept": browse.keep_thumbnail(fetch.origin(path), picture)}

    @_guarded
    def browse_look(self, path: str, px: int = 0) -> dict:
        """One file's facts and picture. Slow only the first time: the result is cached."""
        from engine import quicklook
        return {"success": True, **quicklook.look(path, px or quicklook.PREVIEW_PX)}

    # ------------------------------------------------------------------ jewellery
    @_guarded
    def blender_status(self) -> dict:
        return self.svc.blender_status()

    @_guarded
    def set_blender_path(self, path: str = "") -> dict:
        return self.svc.set_blender_path(path)

    def pick_blender_dialog(self) -> str:
        """Windows' own file dialog, filtered to an executable."""
        return self._dialog("find Blender", webview.FileDialog.OPEN, allow_multiple=False,
                            file_types=("Blender (blender.exe)", "All files (*.*)")) or ""

    @_guarded
    def measure_ring(self) -> dict:
        return self.svc.measure_ring()

    @_guarded
    @_heavy("fix_ring")
    def fix_ring(self, target_iso: float = 0.0, target_us: float = 0.0, comfort: bool = True,
                 bevel_mm: float = 0.15, min_thickness_mm: float = 0.0,
                 scale_percent: float = 100.0, repair_first: bool = True) -> dict:
        return self.svc.fix_ring(target_iso=target_iso, target_us=target_us, comfort=comfort,
                                 bevel_mm=bevel_mm, min_thickness_mm=min_thickness_mm,
                                 scale_percent=scale_percent, repair_first=repair_first)

    # ------------------------------------------------------------------ printability
    @_guarded
    def list_printers(self) -> dict:
        return self.svc.printers()

    @_guarded
    def list_my_printers(self) -> dict:
        return self.svc.list_my_printers()

    @_guarded
    def save_my_printer(self, printer: dict) -> dict:
        return self.svc.save_my_printer(printer)

    @_guarded
    def remove_my_printer(self, printer_ref: str) -> dict:
        return self.svc.remove_my_printer(printer_ref)

    @_guarded
    @_heavy("printability")
    def check_printability(self, printer_id: str = "", technology: str = "", pixel_um: float = 0.0,
                           nozzle_mm: float = 0.0, layer_mm: float = 0.0,
                           thorough: bool = False) -> dict:
        return self.svc.printability(printer_id=printer_id, technology=technology,
                                     pixel_um=pixel_um, nozzle_mm=nozzle_mm,
                                     layer_mm=layer_mm, thorough=thorough)

    # ------------------------------------------------------------------ colour printing
    @_guarded
    def colour_info(self) -> dict:
        return self.svc.colour_info()

    @_guarded
    @_heavy("reduce_colours")
    def reduce_colours(self, count: int = 4, mode: str = "families", filaments=None,
                       min_detail_mm: float = 0.8, priority: str = "area") -> dict:
        return self.svc.reduce_colours(count=count, mode=mode, filaments=filaments,
                                       min_detail_mm=min_detail_mm, priority=priority)

    @_guarded
    def colours_from_picture(self, path: str = "", count: int = 0, min_detail_mm: float = 0.8) -> dict:
        """
        Paint the model in the colours of a picture of it, each where the picture shows it
        (MeshService.colours_from_picture). The window sends no path and is asked which
        picture with the Open dialog; an assistant or a test gives one. Cancelling the
        dialog answers {success: False, canceled: True}, which the window leaves unsaid.
        The heavy-operation gate is taken only once a picture is chosen, so an open dialog
        never holds up a job on another tab.
        """
        if not (isinstance(path, str) and path.strip()):
            path = self._dialog("picture", webview.FileDialog.OPEN, allow_multiple=False,
                                file_types=_PICTURE_FILES)
            if not path:
                return {"success": False, "canceled": True}
        return self._paint_from_picture(path, count, min_detail_mm)

    @_heavy("colours_from_picture")
    def _paint_from_picture(self, path: str, count, min_detail_mm) -> dict:
        return self.svc.colours_from_picture(path, count=count, min_detail_mm=min_detail_mm)

    @_guarded
    def filament_changes(self, holds: int = 0, layer_mm: float = 0.2, scale_unit: str = "mm",
                         printer_id: str = "") -> dict:
        return self.svc.filament_changes(holds=holds, layer_mm=layer_mm, scale_unit=scale_unit,
                                         printer_id=printer_id)

    @_guarded
    def mix_preview(self, inks=None, colours=None, printer_id: str = "", layer_mm: float = 0.0,
                    scale_unit: str = "mm", first_layer_mm: float = 0.0, backing: str = "auto") -> dict:
        return self.svc.mix_preview(inks=inks, colours=colours, printer_id=printer_id, layer_mm=layer_mm,
                                    scale_unit=scale_unit, first_layer_mm=first_layer_mm, backing=backing)

    @_guarded
    @_heavy("full_colour")
    def full_colour(self, count: int = 0, min_detail_mm: float = 0.8, printer_id: str = "", inks=None) -> dict:
        return self.svc.full_colour(count=count, min_detail_mm=min_detail_mm, printer_id=printer_id, inks=inks)

    @_guarded
    def export_full_colour(self, path: str = "", printer_id: str = "", method: str = "mixed", layer_mm: float = 0.0,
                           first_layer_mm: float = 0.0, backing: str = "auto", scale_unit: str = "mm",
                           inks=None, segment_mm: float = 0.0) -> dict:
        """
        The full-colour 3MF. The window sends no path and is asked where with the save
        dialog; what the engine can refuse first (no full-colour paint, no tool for the
        backing, too many mixes, bad heights) is refused before it opens. With no
        printer, `inks` are the filaments listed in the panel.
        """
        if not path:
            with self.svc.lock:
                self.svc._full_export_plan(self.svc._full_painted(), printer_id, method, layer_mm, first_layer_mm,
                                           backing, inks, segment_mm)
            path = self._save_dialog(self.svc.default_export_name("-full-colour", ".3mf"), _MIXED_3MF)
            if not path:
                return {"success": False, "canceled": True}
        return self.svc.export_full_colour(path, printer_id, method, layer_mm, first_layer_mm, backing, scale_unit,
                                           inks, segment_mm)

    @_guarded
    def mixing_card(self, path: str = "", printer_id: str = "", layer_mm: float = 0.0,
                    first_layer_mm: float = 0.0, backing: str = "auto") -> dict:
        """The calibration card, with its legend and data beside it. Needs no model.
        What can be refused before the save dialog (backing, card too big for the
        plate) is refused before it opens."""
        if not path:
            self.svc._card_plan(printer_id, layer_mm, first_layer_mm, backing)
            path = self._save_dialog("mixing-card.3mf", _MIXED_3MF)
            if not path:
                return {"success": False, "canceled": True}
        return self.svc.mixing_card(path, printer_id, layer_mm, first_layer_mm, backing)

    @_guarded
    def read_mixing_card(self, path: str = "", printer_id: str = "") -> dict:
        """A printed card's -card.json, to measure it. The window sends no path and is
        asked which file with the Open dialog; an assistant or a test gives one."""
        if not path:
            path = self._dialog("open calibration card", webview.FileDialog.OPEN, allow_multiple=False,
                                file_types=_CARD_JSON)
            if not path:
                return {"success": False, "canceled": True}
        return self.svc.read_mixing_card(path, printer_id)

    @_guarded
    def fit_mixing_calibration(self, card_path: str = "", measured=None, printer_id: str = "",
                               save: bool = False) -> dict:
        return self.svc.fit_mixing_calibration(card_path, measured, printer_id, save)

    @_guarded
    def mixing_calibration(self, printer_id: str = "") -> dict:
        return self.svc.mixing_calibration(printer_id)

    @_guarded
    def forget_mixing_calibration(self, printer_id: str = "") -> dict:
        return self.svc.forget_mixing_calibration(printer_id)

    @_guarded
    def cmyk_tools(self, printer_id: str = "") -> dict:
        return self.svc.cmyk_tools(printer_id)

    @_guarded
    def set_cmyk_tools(self, printer_id: str = "", tools=None) -> dict:
        return self.svc.set_cmyk_tools(printer_id, tools)

    @_guarded
    def set_filament_colour(self, slot: int, colour: str) -> dict:
        return self.svc.set_filament_colour(slot, colour)

    @_guarded
    def merge_colours(self, slot: int, into: int) -> dict:
        return self.svc.merge_colours(slot, into)

    @_guarded
    def clear_colours(self) -> dict:
        return self.svc.clear_colours()

    @_guarded
    def add_filament(self, colour: str) -> dict:
        return self.svc.add_filament(colour)

    @_guarded
    def recolour(self, slot: int, only=None) -> dict:
        return self.svc.recolour(slot, only)

    @_guarded
    def assign_swatch(self, swatch: int, slot: int) -> dict:
        return self.svc.assign_swatch(swatch, slot)

    @_guarded
    def brush_colours(self, points, radius: float, slot: int, only=None) -> dict:
        return self.svc.brush_colours(points, radius, slot, only)

    @_guarded
    def fill_colours(self, point, slot: int) -> dict:
        return self.svc.fill_colours(point, slot)

    @_guarded
    @_heavy("tidy_colours")
    def tidy_colours(self, min_detail_mm: float = 0.8) -> dict:
        return self.svc.tidy_colours(min_detail_mm=min_detail_mm)

    @_guarded
    @_heavy("find_details")
    def find_details(self, steep_deg: float = 40.0, only_slot: int = 0, smallest: int = 12) -> dict:
        return self.svc.find_details(steep_deg=steep_deg, only_slot=only_slot, smallest=smallest)

    @_guarded
    @_heavy("colour_details")
    def colour_details(self, raised_slot: int = 0, carved_slot: int = 0, only_slot: int = 0,
                       steep_deg: float = 40.0, smallest: int = 12) -> dict:
        return self.svc.colour_details(raised_slot=raised_slot, carved_slot=carved_slot, only_slot=only_slot,
                                       steep_deg=steep_deg, smallest=smallest)

    @_guarded
    def toggle_detail(self, point) -> dict:
        return self.svc.toggle_detail(point)

    @_guarded
    @_heavy("fix_stray_colours")
    def fix_stray_colours(self, max_faces: int = 20, follow_shape: bool = True, sides: bool = True,
                          steep_deg: float = 40.0) -> dict:
        return self.svc.fix_stray_colours(max_faces=max_faces, follow_shape=follow_shape, sides=sides,
                                          steep_deg=steep_deg)

    @_guarded
    @_heavy("wall_check")
    def wall_check(self, min_wall_mm: float = 0.0, nozzle_mm: float = 0.0) -> dict:
        return self.svc.wall_check(min_wall_mm=min_wall_mm, nozzle_mm=nozzle_mm)

    @_guarded
    def set_size(self, longest_mm: float = 0.0) -> dict:
        return self.svc.set_size(longest_mm)

    @_guarded
    def scale_info(self) -> dict:
        return self.svc.scale_info()

    @_guarded
    def fix_scale(self, fix: str = "", factor: float = 0.0) -> dict:
        return self.svc.fix_scale(fix=fix, factor=factor)

    @_guarded
    @_heavy("thicken_walls")
    def thicken_walls(self, min_wall_mm: float = 0.0, nozzle_mm: float = 0.0, force: bool = False) -> dict:
        return self.svc.thicken_walls(min_wall_mm=min_wall_mm, nozzle_mm=nozzle_mm, force=force)

    @_guarded
    def detect_comfyui(self) -> dict:
        from scripts.install_comfyui_nodes import detect_comfyui_installations
        return {"success": True, "paths": detect_comfyui_installations()}

    @_guarded
    def install_comfyui_nodes(self, target_path: str) -> dict:
        from scripts.install_comfyui_nodes import install_nodes
        res = install_nodes(target_path)
        if res.get("success"):
            log(_i18n.t("engine.app.log.comfy_installed", folder=res['destination']))
        else:
            log(_i18n.t("engine.app.log.comfy_failed", why=res.get('error')), "error")
        return res

    @_guarded
    def mcp_setup(self) -> dict:
        """How AI assistants start Meshwright here, and where Claude Desktop keeps its settings."""
        from engine import mcp_setup as M
        cmd = M.server_command()
        return {"success": True, **cmd, **M.snippets(cmd), "claude_desktop": M.desktop_config_paths()}

    @_guarded
    def mcp_add_to_claude_desktop(self) -> dict:
        from engine import mcp_setup as M
        res = M.add_to_claude_desktop()
        if res.get("success"):
            for path in res["written"]:
                log(_i18n.t("engine.app.log.claude_added", path=path), "ok")
            for problem in res.get("failed", []):
                log(_i18n.t("engine.app.log.claude_failed", what=problem), "warn")
        else:
            log(res.get("error", _i18n.t("engine.app.log.claude_unchanged")), "warn")
        return res

    # ------------------------------------------------------------------ operations
    # ------------------------------------------------------------------ chosen pieces
    @_guarded
    def move_pieces(self, indices, offset) -> dict:
        return self.svc.move_pieces(indices, offset)

    @_guarded
    @_heavy("merge_pieces")
    def merge_pieces(self, indices) -> dict:
        return self.svc.merge_pieces(indices)

    @_guarded
    @_heavy("weld_pieces")
    def weld_pieces(self, indices, target: int = -1, mode: str = "bridge", diameter_mm: float = 0.0,
                    spots: int = 1, nozzle_mm: float = 0.0) -> dict:
        return self.svc.weld_pieces(indices, target=target, mode=mode, diameter_mm=diameter_mm,
                                    spots=spots, nozzle_mm=nozzle_mm)

    # ------------------------------------------------------------------ cutting
    @_guarded
    def cut_preview(self, normal=(0, 0, 1), offset_mm=None) -> dict:
        return self.svc.cut_preview(normal, offset_mm)

    @_guarded
    @_heavy("cut_plane")
    def cut_plane(self, normal=(0, 0, 1), offset_mm=None, keep: str = "both", gap_mm=None, connectors=None,
                  labels=None, at=None) -> dict:
        return self.svc.cut_plane(normal, offset_mm, keep=keep, gap_mm=gap_mm, connectors=connectors, labels=labels,
                                  at=at)

    @_guarded
    @_heavy("figure_cuts")
    def figure_cuts(self, scale_unit: str = "mm") -> dict:
        return self.svc.figure_cuts(scale_unit)

    @_guarded
    @_heavy("split_figure")
    def split_figure(self, cuts, gap_mm=None, scale_unit: str = "mm") -> dict:
        return self.svc.split_figure(cuts, gap_mm, scale_unit)

    # Draw cuts (docs/design/PART_CUTTING.md): a line across a limb becomes a cut, the list
    # is looked at as often as it changes, and all of it is made in one step.
    @_guarded
    def cut_from_line(self, a, b, view, scale_unit: str = "mm") -> dict:
        return self.svc.cut_from_line(a, b, view, scale_unit)

    @_guarded
    def cut_from_loop(self, points, follow_crease: bool = False, scale_unit: str = "mm") -> dict:
        return self.svc.cut_from_loop(points, bool(follow_crease), scale_unit)

    @_guarded
    def loop_features(self) -> dict:
        return self.svc.loop_features()

    @_guarded
    @_heavy("suggest_cuts")
    def suggest_cuts(self, posable: bool = False, scale_unit: str = "mm", printer_id: str = "") -> dict:
        return self.svc.suggest_cuts(bool(posable), scale_unit, printer_id)

    @_guarded
    def preview_cuts(self, cuts, scale_unit: str = "mm", printer_id: str = "") -> dict:
        return self.svc.preview_cuts(cuts, scale_unit, printer_id)

    @_guarded
    @_heavy("cuts_savings")
    def cuts_savings(self, cuts, scale_unit: str = "mm", printer_id: str = "") -> dict:
        return self.svc.cuts_savings(cuts, scale_unit, printer_id)

    @_guarded
    @_heavy("check_motion")
    def check_motion(self, cuts, cut_id, scale_unit: str = "mm", printer_id: str = "") -> dict:
        return self.svc.check_motion(cuts, cut_id, scale_unit, printer_id)

    @_guarded
    @_heavy("make_cuts")
    def make_cuts(self, cuts, gap_mm=None, labels=None, scale_unit: str = "mm", printer_id: str = "",
                  tab_id: str = "", state_id=None) -> dict:
        """
        `tab_id` and `state_id`: the model the window showed these cuts on. A call is about the
        tab that is active when it arrives, which a tab being switched or closed at that moment
        changes; cuts drawn on one model are never made in another.
        """
        svc = self.svc
        with svc.lock:                      # re-entrant: nothing changes the model between the look and the cut
            step = svc._require().id
            if (tab_id and str(tab_id) != str(_bound_tab())) or (state_id is not None and state_id != step):
                raise ServiceError(_i18n.t("engine.app.cuts.moved_on"))
            return svc.make_cuts(cuts, gap_mm, labels, scale_unit, printer_id)

    # Drawn cuts kept as a small file without the model, for this model again or another like it. The
    # window sends no path and is asked which file; a test gives one.
    @_guarded
    def save_cuts(self, cuts=None, scale_unit: str = "mm", path: str = "") -> dict:
        """`cuts` left out: the ones just made on this model."""
        svc = self.svc
        step = svc._require().id
        if not path:
            path = self._save_dialog(svc.default_export_name("_cuts", ".json"), _CUTS_JSON)
            if not path:
                return {"success": False, "canceled": True}
        with svc.lock:                      # the dialog can stay open a while: the cuts are of the model as it was
            if svc._require().id != step:
                raise ServiceError(_i18n.t("engine.app.cuts.changed"))
            return svc.save_cut_recipe(path, cuts, scale_unit)

    @_guarded
    def open_cuts(self, scale_unit: str = "mm", path: str = "") -> dict:
        svc = self.svc
        svc._require()
        if not path:
            path = self._dialog("open saved cuts", webview.FileDialog.OPEN, allow_multiple=False, file_types=_CUTS_JSON)
            if not path:
                return {"success": False, "canceled": True}
        return svc.open_cut_recipe(path, scale_unit)

    # A fit test strip: one joint at several gaps, as a file of its own (the open model is never
    # touched), and the number that fitted best, kept for that printer and joint.
    @_guarded
    @_heavy("fit_strip")
    def fit_strip(self, kind, printer_id: str = "", centre=None) -> dict:
        return self.svc.fit_strip(kind, printer_id, centre)

    @_guarded
    def fit_strip_current(self, printer_id: str = "") -> dict:
        return self.svc.fit_strip_current(printer_id)

    @_guarded
    def fit_strip_answer(self, kind, printer_id, steps, answer) -> dict:
        return self.svc.fit_strip_answer(kind, printer_id, steps, answer)

    @_guarded
    @_heavy("cut_flat_bottom")
    def cut_flat_bottom(self, height_mm=None) -> dict:
        return self.svc.cut_flat_bottom(height_mm)

    @_guarded
    def check_base(self, scale_unit: str = "mm") -> dict:
        return self.svc.check_base(scale_unit)

    @_guarded
    def fit_plan(self, printer_id: str = "", build_mm=None, margin_mm=None, scale_unit: str = "mm") -> dict:
        return self.svc.fit_plan(printer_id, build_mm, margin_mm, scale_unit)

    @_guarded
    @_heavy("cut_to_fit")
    def cut_to_fit(self, printer_id: str = "", build_mm=None, margin_mm=None, gap_mm=None,
                   scale_unit: str = "mm", labels=None) -> dict:
        return self.svc.cut_to_fit(printer_id, build_mm, margin_mm, gap_mm, scale_unit, labels)

    @_guarded
    @_heavy("lay_out")
    def lay_out(self, printer_id: str = "", build_mm=None, spacing_mm=None, scale_unit: str = "mm") -> dict:
        return self.svc.lay_out(printer_id, build_mm, spacing_mm, scale_unit)

    @_guarded
    @_heavy("overhang")
    def overhang_map(self, printer_id: str = "", threshold_deg: float = 0.0, scale_unit: str = "mm",
                     layer_mm: float = 0.0) -> dict:
        return self.svc.overhang_map(printer_id, threshold_deg, scale_unit, layer_mm)

    @_guarded
    @_heavy("orient")
    def orient_options(self, printer_id: str = "", threshold_deg: float = 0.0, scale_unit: str = "mm",
                       layer_mm: float = 0.0) -> dict:
        return self.svc.orient_options(printer_id, threshold_deg, scale_unit, None, layer_mm)

    @_guarded
    @_heavy("add_plinth")
    def add_plinth(self, shape: str = "round", margin_mm=None, height_mm=None, sink_mm=None, text: str = "",
                   text_mm=None, style: str = "raised", plinth_slot: int = 0, text_slot: int = 0,
                   scale_unit: str = "mm", replace: bool = False, printer_id: str = "",
                   name_on: str = "top") -> dict:
        return self.svc.add_plinth(shape, margin_mm, height_mm, sink_mm, text, text_mm, style, plinth_slot,
                                   text_slot, scale_unit, replace, printer_id, name_on)

    @_guarded
    @_heavy("hollow")
    def hollow_preview(self, wall_mm=None, scale_unit: str = "mm", price_per_litre: float = 0.0,
                       holes_per_cavity: int = 2) -> dict:
        return self.svc.hollow_preview(wall_mm, scale_unit, price_per_litre, holes_per_cavity)

    @_guarded
    @_heavy("hollow")
    def hollow_model(self, wall_mm=None, drain_mm=None, holes_per_cavity: int = 2, plugs: bool = False,
                     scale_unit: str = "mm", price_per_litre: float = 0.0) -> dict:
        return self.svc.hollow_model(wall_mm, drain_mm, holes_per_cavity, plugs, scale_unit, price_per_litre)

    @_guarded
    @_heavy("fur")
    def apply_fur(self, areas, scale_unit="mm", state_id=None):
        """Keep the fur areas in the model's history, as one undo step."""
        return self.svc.apply_fur(areas, scale_unit, state_id)

    @_guarded
    @_heavy("fur")
    def fur_preview(self, areas, scale_unit="mm"):
        """The strands to draw for the draft areas, with counts and warnings. An area denser than
        the strand limit allows is shown at the density that fits (`fitted`), for the panel to take."""
        return self.svc.fur_preview(areas, scale_unit, shape=True, fit=True)

    @_guarded
    def export_fur(self, areas, scale_unit="mm"):
        """Save the model with its fur as a 3MF, a filament for each area."""
        svc = self.svc
        # What would be refused is refused before the Save dialog opens (an open model, full colour,
        # a number out of range, strands that cannot be joined). The gate is held for the work only,
        # not while the dialog waits.
        with self.ws.heavy_op("fur", _bound_tab()):
            svc.check_fur(areas, scale_unit)
        path = self._save_dialog(svc.default_fixed_export_name(".3mf"), ("3MF (*.3mf)", "All files (*.*)"))
        if not path:
            return {"success": False, "canceled": True}
        with self.ws.heavy_op("fur", _bound_tab()):
            return svc.export_fur(path, areas, scale_unit)

    @_guarded
    @_heavy("fur")
    def fur_slicer_settings(self, areas=None, scale_unit="mm", slicer_id=""):
        """The slicer settings the fur areas need, and whether a settings file can be saved for `slicer_id`."""
        return self.svc.fur_slicer_settings(areas, scale_unit, slicer_id)

    @_guarded
    def export_fur_settings(self, areas=None, scale_unit="mm", slicer_id="", printer_id=""):
        """
        Save the fur's slicer settings as a process preset for that slicer (engine/fur_slicer.py):
        everything that would be refused is refused before the Save dialog opens.
        """
        svc = self.svc
        with self.ws.heavy_op("fur", _bound_tab()):
            built = svc.fur_settings_preset(areas, scale_unit, slicer_id, printer_id)
        stem = os.path.splitext(svc.default_fixed_export_name(".3mf"))[0]
        path = self._save_dialog(f"{stem} - fur settings.json", ("Slicer settings (*.json)", "All files (*.*)"))
        if not path:
            return {"success": False, "canceled": True, "name": built["name"]}
        with self.ws.heavy_op("fur", _bound_tab()):
            return svc.export_fur_settings(path, areas, scale_unit, slicer_id, printer_id)

    @_guarded
    @_heavy("materials")
    def material_preview(self, skins=None, inside=None, add_outside: bool = False, scale_unit: str = "mm",
                         shape: bool = True) -> dict:
        return self.svc.material_preview(skins, inside, add_outside, scale_unit, shape)

    @_guarded
    def export_materials(self, skins=None, inside=None, add_outside: bool = False, scale_unit: str = "mm",
                         align_origin: bool = True) -> dict:
        """
        The model as a 3MF of parts, its skins and its inside, a filament each
        (engine/material_service.py): asks where to save. What would be refused is refused
        before the dialog opens.
        """
        chosen = (skins, inside, add_outside, scale_unit, align_origin)
        svc = self.svc                          # the model asked about, whatever tab is shown by the time it is saved
        # The gate is held for the work only, not while the Save dialog waits for the person.
        with self.ws.heavy_op("materials", _bound_tab()):
            svc.export_materials("", *chosen, check=True)
        path = self._save_dialog(svc.default_fixed_export_name(".3mf"), ("3MF (*.3mf)", "All files (*.*)"))
        if not path:
            return {"success": False, "canceled": True}
        with self.ws.heavy_op("materials", _bound_tab()):
            return svc.export_materials(path, *chosen)

    @_guarded
    @_heavy("add_drain")
    def add_drain_hole(self, x: float = 0.0, y: float = 0.0, z: float = 0.0, nx: float = 0.0, ny: float = 0.0,
                       nz: float = 0.0, drain_mm=None, plug: bool = False, scale_unit: str = "mm") -> dict:
        return self.svc.add_drain_hole(x, y, z, nx, ny, nz, drain_mm, plug, scale_unit)

    @_guarded
    @_heavy("orient")
    def orient_for_print(self, choice: int = 1, printer_id: str = "", threshold_deg: float = 0.0,
                         scale_unit: str = "mm", layer_mm: float = 0.0, expect_state_id=None) -> dict:
        return self.svc.orient_for_print(choice, printer_id, threshold_deg, scale_unit, None, layer_mm,
                                         expect_state_id)

    @_guarded
    @_heavy("optimize_pieces")
    def optimize_pieces(self, indices, keep_fraction: float = 0.5) -> dict:
        return self.svc.optimize_pieces(indices, keep_fraction)

    @_guarded
    def isolate_pieces(self, indices) -> dict:
        return self.svc.isolate_pieces(indices)

    @_guarded
    def inspect_model_parts(self, file_path: str) -> dict:
        """What a file holds, so the interface can ask before opening all of it."""
        return self.svc.inspect_parts(file_path)

    @_guarded
    def load_model_file(self, file_path: str, keep=None, target: str = "replace") -> dict:
        """
        Open a model. `target="replace"` (the default, and what the window does until
        the tab strip arrives) puts it in place of the model on screen, as always.
        `target="new"`: a file already open is switched to, a tab still exactly as
        opened is reused, otherwise it opens in a new tab (Workspace._target).
        `target="new_tab"` (New, Ctrl+N): never reuses a tab, but still switches to
        a file that is already open.
        The workspace holds the heavy-operation gate while it loads.
        """
        result = self.ws.open(file_path, keep=keep, target=target)
        if result.get("success") and not result.get("focused_existing"):
            from engine import browse
            # So the browser can offer it again next time: the ZIP it came out of, if it did,
            # with which model in it, so History opens that one without asking again.
            browse.remember(*fetch.source_of(file_path))
        return result

    @_guarded
    def unpack_zip(self, file_path: str) -> dict:
        """
        A ZIP opened, dropped or chosen: its models taken out (engine/fetch.py), for the
        window to open the one there is or ask which. {success, folder, models:
        [{path, name, size}], suggested, skipped}. Nothing in it is run.
        """
        found = fetch.unpack(file_path)
        return {"success": True, **found}

    @_guarded
    def fetch_link(self, url: str) -> dict:
        """
        Download a model, or a ZIP of models, from a web link. A model comes back as
        {success, path}; a ZIP as unpack_zip's answer, plus `path` when it holds one
        model. Progress goes out as the "download" operation; fetch_cancel stops it.
        """
        stop = self._fetch_stop = threading.Event()
        label = _i18n.t("engine.app.download.job")
        self.svc.progress(state="start", operation="download", label=label, faces=0, eta=10.0,
                          eta_text=_i18n.t("engine.app.download.eta"))
        last = [0.0]
        started = time.monotonic()

        def progress(received, total):
            now = time.monotonic()
            if now - last[0] < 0.2:
                return
            last[0] = now
            body = (_i18n.t("engine.app.download.of", got=_mb(received), total=_mb(total)) if total
                    else _i18n.t("engine.app.download.so_far", got=_mb(received)))
            self.svc.progress(state="progress", operation="download", label=label,
                              percent=round(100 * received / total, 1) if total else None, body=body)
        try:
            got = fetch.download(url, progress=progress, cancelled=stop.is_set)
            if got["path"].lower().endswith(".zip"):
                self.svc.progress(state="progress", operation="download", label=label,
                                  body=_i18n.t("engine.app.download.unpacking"))
                try:
                    found = fetch.unpack(got["path"])
                finally:
                    # Unpacked (or refused): the downloaded ZIP is not kept twice, nor left over.
                    with contextlib.suppress(OSError):
                        os.remove(got["path"])
                        os.rmdir(os.path.dirname(got["path"]))
                out = {"success": True, **found, "url": got["url"], "name": got["name"]}
                if len(found["models"]) == 1:
                    out["path"] = found["models"][0]["path"]
            else:
                out = {"success": True, "path": got["path"], "url": got["url"], "name": got["name"]}
        except Exception as exc:
            if stop.is_set():          # the person's own doing: the toast just goes, no red one
                self.svc.progress(state="cancelled", operation="download", label=label)
            else:
                self.svc.progress(state="error", operation="download", label=label,
                                  error=str(exc) if isinstance(exc, ValidationError)
                                  else _i18n.t("engine.app.download.failed"))
            raise
        self.svc.progress(state="done", operation="download", label=_i18n.t("engine.app.download.done", name=got['name']),
                          elapsed=round(time.monotonic() - started, 1))
        log(_i18n.t("engine.app.log.downloaded", name=got['name'], mb=_mb(got['size']), url=got['url']), "ok")
        return out

    def fetch_cancel(self) -> dict:
        stop = getattr(self, "_fetch_stop", None)
        if stop is not None:
            stop.set()
        return {"success": True}

    # ------------------------------------------------- a watched folder, Send to Meshwright
    def _watcher(self):
        return self._watch

    def _watch_found(self, paths):
        log(_i18n.t("engine.app.log.watch_new", files=", ".join(os.path.basename(p) for p in paths)))
        incoming(paths, "watch")
        _bring_forward()

    def _watch_note(self, text: str, kind: str):
        log(text, "warn" if kind == "error" else "info")
        _push("window.meshwright && window.meshwright.incomingNote && "
                        f"window.meshwright.incomingNote({json.dumps({'text': text, 'kind': kind, 'watch': self._watcher().status()})})")
        if kind == "error":
            self._remember_watch(on=False)

    @staticmethod
    def _remember_watch(**changes):
        from engine import settings
        kept = settings.get("watch_folder") or {}
        kept = dict(kept) if isinstance(kept, dict) else {}
        kept.update(changes)
        settings.put("watch_folder", kept)

    def watch_status(self) -> dict:
        """The watched folder (if any) and whether Send to Meshwright is listening."""
        from engine import settings
        kept = settings.get("watch_folder") or {}
        status = self._watcher().status()
        inbox = getattr(self, "_inbox", None)
        return {"success": True, **status,
                "remembered": kept.get("folder", "") if isinstance(kept, dict) else "",
                "receiving": bool(inbox is not None and inbox.running),
                "receive_on": settings.get("send_to_window", True) is not False}

    @_guarded
    def watch_start(self, folder: str, subfolders: bool = False) -> dict:
        """Open every model that appears in `folder` from now on, in a tab of its own."""
        status = self._watcher().start(folder, bool(subfolders))
        self._remember_watch(folder=status["folder"], subfolders=status["subfolders"], on=True)
        log(_i18n.t("engine.app.log.watching_sub" if status['subfolders'] else "engine.app.log.watching",
                    folder=status['folder']))
        return {"success": True, **status}

    @_guarded
    def watch_stop(self) -> dict:
        was = self._watcher().folder
        status = self._watcher().stop()
        self._remember_watch(on=False)
        if was:
            log(_i18n.t("engine.app.log.watch_stopped", folder=was))
        return {"success": True, **status}

    def _resume_watch(self):
        """At start: watch again what was being watched when the window last closed."""
        from engine import settings
        from engine.validation import ValidationError as _VE
        from engine.watch import WatchedElsewhere
        kept = settings.get("watch_folder") or {}
        if not isinstance(kept, dict) or not kept.get("on") or not kept.get("folder"):
            return
        try:
            self._watcher().start(kept["folder"], bool(kept.get("subfolders")))
            self._watch_note(_i18n.t("engine.app.watch.resumed", folder=kept['folder']), "info")
        except WatchedElsewhere as exc:
            # Another window has it: said once, and remembered as it is for the next start.
            log(str(exc), "info")
            _push("window.meshwright && window.meshwright.incomingNote && "
                            f"window.meshwright.incomingNote({json.dumps({'text': str(exc), 'kind': 'info', 'watch': self._watcher().status()})})")
        except _VE as exc:
            self._watch_note(_i18n.t("engine.app.watch.failed", why=exc), "error")

    def _inbox_open(self, path: str, source: str):
        log(_i18n.t("engine.app.log.sent", source=_source_words(source), file=os.path.basename(path)))
        incoming([path], source)
        _bring_forward()

    def _start_inbox(self):
        from engine import inbox, settings
        from engine.inbox import InboxServer
        with self._inbox_lock:
            if self._inbox is not None:
                return
            if settings.get("send_to_window", True) is False:
                inbox.mark_off()                 # so a sender can say it is turned off, not closed
                return
            server = InboxServer(self._inbox_open, version=__version__)
            try:
                server.start()
                self._inbox = server
                return
            except OSError as exc:
                failure = exc
        text = _i18n.t("engine.app.inbox.off", why=failure.strerror or failure)
        title = _i18n.t("engine.app.inbox.off_title")
        log(text, "warn")
        _push("window.meshwright && window.meshwright.incomingNote && "
                        f"window.meshwright.incomingNote({json.dumps({'text': text, 'kind': 'info', 'title': title})})")

    def _stop_inbox(self, closing: bool = False):
        from engine import inbox
        with self._inbox_lock:
            server, self._inbox = self._inbox, None
        if server is not None:
            server.stop()
        if closing:
            inbox.unmark_off()
        else:
            inbox.mark_off()

    @_guarded
    def receive_set(self, on: bool) -> dict:
        """Let ComfyUI's Send to Meshwright node and AI assistants send models here, or not."""
        from engine import settings
        settings.put("send_to_window", bool(on))
        if on:
            self._start_inbox()
        else:
            self._stop_inbox()
        return self.watch_status()

    def _stop_watching_all(self):
        self._watch.stop()
        self._stop_inbox(closing=True)

    @_guarded
    def load_demo_model(self, target: str = "replace") -> dict:
        """Built-in test object, so a fresh install can be tried without a file."""
        return self.ws.open_demo(target=target)

    @_guarded
    def close_model(self) -> dict:
        """Close the model on screen: no model, no history, no textures (its tab goes)."""
        return self.ws.close_tab()

    @_guarded
    @_heavy("repair")
    def auto_fix_mesh(self, strict_watertight: bool = True, force: bool = False) -> dict:
        return self.svc.repair(strict_watertight, force)

    @_guarded
    @_heavy("fix_slivers")
    def fix_sliver_faces(self, min_angle_deg: float = 1.0, force: bool = False) -> dict:
        return self.svc.fix_slivers(min_angle_deg, force)

    @_guarded
    @_heavy("smooth")
    def smooth_surface(self, strength: float = 0.5, keep_sharp: bool = True, keep_borders: bool = True,
                       force: bool = False, faces=None) -> dict:
        return self.svc.smooth(strength, keep_sharp, keep_borders, force=force, faces=faces)

    @_guarded
    def smooth_area(self, points=None, radius: float = 0.0, faces=None, erase: bool = False) -> dict:
        return self.svc.smooth_area(points, radius, faces, erase)

    @_guarded
    @_heavy("simplify")
    def reduce_mesh_quality(self, reduction_factor: float = 0.5, force: bool = False, rebake: bool = False) -> dict:
        return self.svc.simplify(reduction_factor, force, rebake)

    @_guarded
    @_heavy("retopo")
    def retopologize(self, target_faces: int, method: str = "quadriflow", preserve_sharp: bool = True,
                     adaptive: bool = True, rebake: bool = False) -> dict:
        return self.svc.retopo(target_faces, method, preserve_sharp, adaptive, rebake)

    @_guarded
    def remove_shells(self, indices: list) -> dict:
        return self.svc.remove_shells(indices)

    @_guarded
    def apply_rotation(self, matrix) -> dict:
        return self.svc.rotate(matrix)

    @_guarded
    def analyze_current(self) -> dict:
        return self.svc.analyze()

    @_guarded
    def set_preview_detail(self, fraction=None) -> dict:
        """How much of the model the viewport draws. Display only."""
        return self.svc.set_preview_detail(fraction)

    @_guarded
    def undo(self) -> dict:
        return self.svc.undo()

    @_guarded
    def redo(self) -> dict:
        return self.svc.redo()

    @_guarded
    def revert_to_original(self) -> dict:
        return self.svc.revert()

    @_guarded
    def list_states(self) -> dict:
        return {"success": True, "states": self.svc.state_list()}

    # ------------------------------------------------------------------ texture & PBR
    @_guarded
    @_heavy("unwrap")
    def unwrap_model_uvs(self, force: bool = False) -> dict:
        """Unwrap UVs. Returns needs_confirm instead of acting if UVs already exist."""
        return self.svc.unwrap_uvs(force=bool(force))

    @_guarded
    @_heavy("pbr_gen")
    def generate_pbr_maps(self, image_path: str = "", normal_strength: float = 2.5,
                          opengl_normal: bool = True, min_roughness: float = 0.2,
                          max_roughness: float = 0.85, metallic: float = 0.0,
                          ao_intensity: float = 1.0, tileable: bool = False) -> dict:
        path = image_path.strip() if image_path else self.select_image_dialog()
        if not path:
            return {"success": False, "canceled": True}
        return self.svc.generate_pbr_textures(
            path,
            normal_strength=float(normal_strength),
            opengl_normal=bool(opengl_normal),
            min_roughness=float(min_roughness),
            max_roughness=float(max_roughness),
            metallic=float(metallic),
            ao_intensity=float(ao_intensity),
            tileable=bool(tileable),
        )

    @_guarded
    def export_texture_folder(self) -> dict:
        dir_path = self.select_folder_dialog()
        if not dir_path:
            return {"success": False, "canceled": True}
        return self.svc.export_texture_pack(dir_path)

    @_guarded
    def reload_texture_folder(self, folder_path: str = "") -> dict:
        return self.svc.reload_texture_pack(folder_path or None)

    @_guarded
    def get_texture_state(self) -> dict:
        """Light summary: what channels exist and their version, no pixels."""
        return self.svc.get_texture_state()

    @_guarded
    def get_texture_maps(self) -> dict:
        """The base64 maps. Only worth calling when texture_version has moved."""
        return self.svc.get_texture_maps()

    @_guarded
    def get_uv_layout(self) -> dict:
        """UV wireframe for the 2D unfold view."""
        return self.svc.get_uv_layout()

    @_guarded
    @_heavy("bake_glb")
    def export_baked_glb(self) -> dict:
        self.svc._require()
        default_name = self.svc.default_fixed_export_name("-textured.glb")
        path = self._save_dialog(default_name, ('Binary glTF (*.glb)', 'All files (*.*)'))
        if not path:
            return {"success": False, "canceled": True}
        return self.svc.bake_and_export_glb(path)

    # ------------------------------------------------------------------ recovery
    @_guarded
    def recoverable_sessions(self) -> dict:
        # This window's own tabs are unfinished sessions too, while it runs; they are
        # not crashes to offer back.
        live = self.ws.live_sessions()
        return {"success": True,
                "sessions": [s for s in MeshService.recoverable_sessions() if s["session"] not in live]}

    @_guarded
    def recover_session(self, session: str, target: str = "replace") -> dict:
        """Bring back a session's last shape: into the model on screen, or (`"new_tab"`) a tab of its own."""
        return self.ws.recover(session, target=target)

    @_guarded
    def discard_session(self, session: str) -> dict:
        MeshService.discard_session(session)
        return {"success": True}

    # ------------------------------------------------------------------ about
    ALLOWED_URLS = ("https://geekatplay.gumroad.com/coffee", "https://www.geekatplay.com",
                    "https://www.youtube.com/@geekatplay", "https://www.youtube.com/@geekatplay-ru")

    @_guarded
    def about_info(self) -> dict:
        """Versions of the engines in use, for the About overlay."""
        import platform
        from importlib.metadata import PackageNotFoundError, version
        libs = {}
        for name, dist in (("trimesh", "trimesh"), ("NumPy", "numpy"), ("SciPy", "scipy"), ("PyMeshLab", "pymeshlab"),
                           ("Manifold3D", "manifold3d"), ("pymeshfix (MeshFix)", "pymeshfix"),
                           ("fast-simplification", "fast-simplification"), ("pyQuadriFlow", "pyQuadriFlow"), ("scikit-image", "scikit-image"),
                           ("pywebview", "pywebview"), ("mcp", "mcp"), ("ufbx", "ufbx")):
            try:
                libs[name] = version(dist)
            except PackageNotFoundError:
                libs[name] = None
        return {"success": True, "version": __version__, "python": platform.python_version(),
                "platform": f"{platform.system()} {platform.release()}", "libraries": libs, "three": _three_revision()}

    # ------------------------------------------------------------------ language
    @_guarded
    def i18n(self) -> dict:
        """
        The window's words: the language in use and its catalogue, with English as the
        fallback (empty when the language is English). One call, at pywebviewready.
        `choice` is what the person picked ("" for the same as Windows) and `next` the
        language the next start will use.
        """
        lang = _i18n.language()
        return {"success": True, "language": lang, "catalogue": _i18n.catalogue(lang),
                "fallback": {} if lang == _i18n.DEFAULT else _i18n.catalogue(_i18n.DEFAULT),
                "choice": _i18n.saved_choice(), "next": _i18n.startup_language(),
                "system": _i18n.system_language(),
                "languages": [{"id": k, "name": v} for k, v in _i18n.LANGUAGES.items()]}

    @_guarded
    def set_language(self, language: str = "") -> dict:
        """
        The language for the window from its next start: "en", "ru", or "" (or "auto")
        for the same as Windows. It takes effect when Meshwright starts again.
        `catalogue` is that language's words, which the page keeps for the next start
        (empty for English, which the page has already).
        """
        wanted = str(language or "").strip()
        if wanted.lower() not in ("", "auto") and _i18n.known(wanted) is None:
            raise ServiceError(f"Meshwright does not speak \"{wanted}\". "
                               f"Choose one of: {', '.join(_i18n.LANGUAGES.values())}.")
        choice = _i18n.save_choice(wanted)
        upcoming = _i18n.startup_language()
        restart = upcoming != _i18n.language()
        return {"success": True, "choice": choice, "language": _i18n.language(), "next": upcoming,
                "restart": restart, "message": _i18n.t("language.restart_note") if restart else "",
                "catalogue": {} if upcoming == _i18n.DEFAULT else _i18n.catalogue(upcoming)}

    @_guarded
    def open_url(self, url: str) -> dict:
        """Open a whitelisted URL in the system browser."""
        import webbrowser
        if url not in self.ALLOWED_URLS and url not in knowledge.source_urls() | filament_fit.source_urls():
            return {"success": False, "error": "URL not allowed."}
        webbrowser.open(url)
        return {"success": True}

    # ------------------------------------------------------------------ updates
    # engine.updater does the work; these only connect it to the window. Every one of
    # them answers {success, ...}: the updater words its own failures for the person.
    _updater = None
    _closing_for_update = False

    def _update_manager(self):
        # Private, so pywebview does not offer the manager itself to the page.
        if self._updater is None:
            from engine.updater import UpdateManager
            self._updater = UpdateManager(busy=self._update_blocker, has_model=self.ws.model_count,
                                          quit_app=self._close_for_update)
        return self._updater

    def _update_blocker(self):
        """Why an update cannot start now, or None. Closing would stop a batch half-way through."""
        if self.ws.batch_running():
            return _i18n.t("engine.app.update.batch_running")
        return None

    def _close_for_update(self):
        # on_closing (in main) sees this: every tab is kept, as on any close, and the next
        # start says it was an update.
        self._closing_for_update = True
        window = self._window
        if window is not None:
            window.destroy()

    @_guarded
    def update_check(self, force: bool = False) -> dict:
        """Ask GitHub whether there is a newer version. Unforced: at most once a day, and only if turned on."""
        return self._update_manager().check(force=bool(force))

    @_guarded
    def update_start(self, confirmed: bool = False) -> dict:
        """Download, verify and install the newer version. With a model open, asks first (needs_confirm)."""
        return self._update_manager().start(confirmed=bool(confirmed))

    @_guarded
    def update_status(self, previous: bool = False) -> dict:
        """Progress of the update under way; with `previous`, also how the last one ended (told once)."""
        out = self._update_manager().status()
        if previous:
            from engine.updater import take_outcome
            out["previous"] = take_outcome()
        return out

    @_guarded
    def update_cancel(self) -> dict:
        return self._update_manager().cancel()

    @_guarded
    def update_settings(self, auto_check=None, skip_version=None) -> dict:
        """Change what was given (None leaves it); return all of it. An empty skip_version clears it."""
        from engine.updater import change_settings
        return {"success": True, "current": __version__, **change_settings(auto_check, skip_version)}

    @_guarded
    def update_open_page(self, url: str = "") -> dict:
        """A page of Meshwright's own releases, in the browser. Nothing else can be opened this way."""
        import webbrowser

        from engine.updater import PAGE_PREFIX, RELEASES_PAGE
        webbrowser.open(url if isinstance(url, str) and url.startswith(PAGE_PREFIX) else RELEASES_PAGE)
        return {"success": True}

    # ------------------------------------------------------------------ export
    @_guarded
    def export_stl_file(self, scale_unit: str = "mm", align_origin: bool = True) -> dict:
        """Backward-compatible entry point for scripts and the MCP examples."""
        return self.export_model_file("stl", scale_unit, align_origin)

    @_guarded
    def export_model_file(self, export_format: str = "stl", scale_unit: str = "mm", align_origin: bool = True,
                          parts: bool = False) -> dict:
        self.svc._require()
        if parts and str(export_format).lower() != "3mf":
            # Said before the Save dialog, not after the person has chosen a name.
            raise ValidationError(_i18n.t("engine.app.export.parts_3mf_only"))
        export_formats = {
            "stl": ("STL", "*.stl"), "obj": ("Wavefront OBJ", "*.obj"),
            "ply": ("PLY", "*.ply"), "off": ("OFF", "*.off"),
            "glb": ("Binary glTF", "*.glb"), "gltf": ("glTF", "*.gltf"),
            "3mf": ("3MF", "*.3mf"), "obj_quads": ("Wavefront OBJ, quads", "*.obj"),
            "obj_colours": ("Wavefront OBJ, colours inside", "*.obj"),
        }
        fmt = str(export_format).lower()
        if fmt not in export_formats:
            raise ValidationError(_i18n.t("engine.app.export.unsupported"))
        label, pattern = export_formats[fmt]
        extension = ".obj" if fmt.startswith("obj") else f".{fmt}"
        path = self._save_dialog(self.svc.default_fixed_export_name(extension),
                                 (f'{label} ({pattern})', 'All files (*.*)'))
        if not path:
            return {"success": False, "canceled": True}
        return self.svc.export_model(path, fmt, scale_unit, align_origin, parts=bool(parts))

    @_guarded
    def parts_overview(self, scale_unit: str = "mm") -> dict:
        """The model's parts, each one's size and box, for "A printer for each part"."""
        return self.svc.parts_overview(scale_unit)

    @_guarded
    def export_by_printer(self, printers, key: str = "", scale_unit: str = "mm", align_origin: bool = True) -> dict:
        """
        One file per printer, each with the parts given that printer (engine/part_printers.py):
        asks where to save once, then names each file after the model and the printer. What
        would be refused (a changed parts list, a printer gone, too many colours) is refused
        before the dialog opens.
        """
        self.svc.export_by_printer("", printers, key, scale_unit, align_origin, check=True)
        path = self._save_dialog(self.svc.default_fixed_export_name(".3mf"),
                                 ("3MF (*.3mf)", "All files (*.*)"))
        if not path:
            return {"success": False, "canceled": True}
        return self.svc.export_by_printer(path, printers, key, scale_unit, align_origin)

    # ------------------------------------------------------------------ make printable
    @_guarded
    @_heavy("make_printable")
    def make_printable(self, printer_id: str = "", steps=None, fix_scale: bool = False, longest_mm: float = 0.0,
                       nozzle_mm: float = 0.0, layer_mm: float = 0.0, scale_unit: str = "mm",
                       material: str = "PLA", infill_percent: float = 15.0, price_per_kg: float = 0.0,
                       price_per_litre: float = 0.0, holds: int = 0, slicer_id: str = "",
                       align_origin: bool = True) -> dict:
        return self.svc.make_printable(printer_id, steps, fix_scale, longest_mm, nozzle_mm, layer_mm,
                                       scale_unit, material, infill_percent, price_per_kg, price_per_litre, holds,
                                       slicer_id, align_origin)

    @_guarded
    def cancel_make_printable(self) -> dict:
        # Stop the run wherever it is: the person may have switched tabs since it began.
        for tab in list(self.ws.tabs.values()):
            svc = getattr(tab, "svc", None)
            if svc is not None and getattr(svc, "_flow_step", None):
                return svc.cancel_make_printable()
        return self.svc.cancel_make_printable()

    # ------------------------------------------------------------------ cost and time
    @_guarded
    def estimate_cost(self, printer_id: str = "", material: str = "PLA", infill_percent: float = 15.0,
                      price_per_kg: float = 0.0, price_per_litre: float = 0.0, holds: int = 0,
                      layer_mm: float = 0.0, nozzle_mm: float = 0.0, scale_unit: str = "mm",
                      purge_g: float = -1.0) -> dict:
        return self.svc.estimate_cost(printer_id, material, infill_percent, price_per_kg, price_per_litre,
                                      holds, layer_mm, nozzle_mm, scale_unit, purge_g)

    @_guarded
    def compare_printers(self, printer_ids=None, material: str = "PLA", infill_percent: float = 15.0,
                         scale_unit: str = "mm", price_per_kg: float = 0.0, price_per_litre: float = 0.0) -> dict:
        return self.svc.compare_printers(printer_ids, material, infill_percent, scale_unit, price_per_kg,
                                         price_per_litre)

    @_guarded
    def calibrate_cost(self, slicer_grams: float = 0.0, slicer_minutes: float = 0.0, printer_id: str = "",
                       material: str = "PLA", infill_percent: float = 15.0, price_per_kg: float = 0.0,
                       price_per_litre: float = 0.0, holds: int = 0, layer_mm: float = 0.0,
                       nozzle_mm: float = 0.0, scale_unit: str = "mm", purge_g: float = -1.0) -> dict:
        return self.svc.calibrate_cost(slicer_grams, slicer_minutes, printer_id, material, infill_percent,
                                       price_per_kg, price_per_litre, holds, layer_mm, nozzle_mm,
                                       scale_unit, purge_g)

    @_guarded
    def reset_cost_calibration(self, printer_id: str = "") -> dict:
        return self.svc.reset_cost_calibration(printer_id)

    # ------------------------------------------------------------------ filament and resin guide
    @_guarded
    def knowledge_library(self) -> dict:
        """The whole guide (engine/knowledge.py): kinds, products, figures and their sources."""
        return {**knowledge.library(), "fit": filament_fit.questions()}

    @_guarded
    def knowledge_compare(self, product_ids=None) -> dict:
        return knowledge.compare(product_ids)

    @_guarded
    def filament_fit(self, printer_id: str = "", needs=None, feel: str = "any", hottest_c=None, limits=None,
                     scale_unit: str = "mm") -> dict:
        return self.svc.filament_fit(printer_id, needs, feel, hottest_c, limits, scale_unit)

    # ------------------------------------------------------------------ open in slicer
    @_guarded
    def list_slicers(self) -> dict:
        return self.svc.slicers()

    @_guarded
    def open_in_slicer(self, slicer_id: str, scale_unit: str = "mm", align_origin: bool = True, full=None) -> dict:
        return self.svc.open_in_slicer(slicer_id, scale_unit, align_origin, full)

    # ------------------------------------------------------------------ model pack
    @_guarded
    def pack_choose_folder(self) -> dict:
        """Where the pack folder goes. The pack makes its own folder inside the one chosen."""
        self.svc._require()
        folder = self.select_folder_dialog()
        if not folder:
            return {"success": False, "canceled": True}
        return {"success": True, "folder": folder}

    # ------------------------------------------------------------------ batch fixing
    @_guarded
    def batch_choose_folder(self) -> dict:
        """The folder of models to fix. Needs no open model."""
        return {"success": True, "folder": self.select_folder_dialog() or None}

    @_guarded
    def batch_scan(self, folder: str) -> dict:
        return self.ws.batch_scan(folder)

    @_guarded
    def batch_start(self, folder: str, subfolders: bool = False, options=None) -> dict:
        return self.ws.batch_start(folder, subfolders, options or {})

    @_guarded
    def batch_status(self) -> dict:
        return self.ws.batch_status()

    @_guarded
    def batch_pause(self) -> dict:
        return self.ws.batch_pause()

    @_guarded
    def batch_resume(self) -> dict:
        return self.ws.batch_resume()

    @_guarded
    def batch_stop(self) -> dict:
        return self.ws.batch_stop()

    @_guarded
    @_heavy("pack")
    def pack_start(self, folder: str, models: bool = True, web: bool = True, name: str = "",
                   background_picture: bool = True) -> dict:
        return self.svc.pack_start(folder, models=models, web=web, name=name,
                                   background_picture=background_picture)

    @_guarded
    def pack_picture(self, shape: str, view: str, data: str) -> dict:
        return self.svc.pack_picture(shape, view, data)

    @_guarded
    def pack_mesh_picture(self, shape: str, view: str, data: str) -> dict:
        return self.svc.pack_mesh_picture(shape, view, data)

    @_guarded
    def pack_video_begin(self, key: str, encoded: bool = False) -> dict:
        return self.svc.pack_video_begin(key, encoded)

    @_guarded
    def pack_frame(self, key: str, data: str) -> dict:
        return self.svc.pack_frame(key, data)

    @_guarded
    def pack_chunks(self, key: str, chunks: list) -> dict:
        return self.svc.pack_chunks(key, chunks)

    @_guarded
    def pack_small_frame(self, key: str, data: str) -> dict:
        return self.svc.pack_small_frame(key, data)

    @_guarded
    def pack_video_end(self, key: str, animations: bool = True, avcc: str = "") -> dict:
        return self.svc.pack_video_end(key, animations, avcc or None)

    @_guarded
    def pack_finish(self, make_zip: bool = False) -> dict:
        return self.svc.pack_finish(make_zip)

    @_guarded
    def pack_cancel(self) -> dict:
        return self.svc.pack_cancel()

    @_guarded
    def pack_brand(self, images: bool = False) -> dict:
        return self.svc.pack_brand(images)

    @_guarded
    def set_pack_background(self, source: str) -> dict:
        return self.svc.set_pack_background(source)

    @_guarded
    def set_pack_logo(self, source: str = "", corner: str = "", size: float = 0, opacity: float = 0) -> dict:
        return self.svc.set_pack_logo(source, corner, size, opacity)

    @_guarded
    def clear_pack_brand(self, what: str = "both") -> dict:
        return self.svc.clear_pack_brand(what)

    @_guarded
    def open_folder(self, path: str) -> dict:
        """Show a folder in Explorer — only one this session worked in (a model pack, the batch folder)."""
        batch = self.ws._batch.folder if self.ws._batch is not None else None
        ours = " - model pack" in os.path.basename(path or "") or (
            batch and os.path.normcase(os.path.abspath(path or "")) == os.path.normcase(batch))
        if not path or not os.path.isdir(path) or not ours:
            return {"success": False, "error": _i18n.t("engine.app.folder_gone")}
        os.startfile(path)                      # Windows Explorer, on a folder we made
        return {"success": True}

    @_guarded
    def export_checkup(self, printer_id: str = "", scale_unit: str = "mm", material: str = "PLA",
                       infill_percent: float = 15.0, price_per_kg: float = 0.0, price_per_litre: float = 0.0,
                       holds: int = 0, currency: str = "") -> dict:
        self.svc._require()
        path = self._save_dialog(self.svc.default_export_name("_checkup", ".html"),
                                 ('Web page (*.html)', 'JSON (*.json)', 'All files (*.*)'))
        if not path:
            return {"success": False, "canceled": True}
        return self.svc.export_checkup(path, printer_id, scale_unit, material, infill_percent, price_per_kg,
                                       price_per_litre, holds, currency)

    @_guarded
    def export_report(self) -> dict:
        self.svc._require()
        path = self._save_dialog(self.svc.default_export_name("_report", ".json"),
                                 ('JSON (*.json)', 'All files (*.*)'))
        if not path:
            return {"success": False, "canceled": True}
        return self.svc.export_report(path)

    # ------------------------------------------------------------------ resource monitor
    @_guarded
    def resource_usage(self, panel_open: bool = True) -> dict:
        """The latest reading of what Meshwright is using (engine/resources.py).

        Free to call: a background thread takes the readings, and asking is what keeps
        it going — once a second while the panel is open, every five seconds for the
        closed tab's colour, and not at all once nothing has asked for half a minute.
        """
        from engine import resources
        # The same thread's memory reading tells the workspace when memory runs low.
        monitor = resources.monitor_for(self, model=self.ws.footprint, on_reading=self.ws.memory_signal)
        return monitor.latest(panel_open=bool(panel_open))

    # ------------------------------------------------------------------ tabs (engine side; the strip is Phase 3)
    @_guarded
    def tabs_list(self) -> dict:
        """[{id, name, file_path, faces, state_id, modified, status, busy, pinned, active, bytes}]"""
        return {"success": True, "tabs": self.ws.list(), "active": self.ws.active_id}

    @_guarded
    def tab_open(self, file_path: str, keep=None) -> dict:
        """Open into a new tab (or focus the file's tab, or reuse an untouched one)."""
        return self.load_model_file(file_path, keep=keep, target="new")

    @_guarded
    def tab_open_demo(self) -> dict:
        return self.ws.open_demo(target="new")

    @_guarded
    def tab_switch(self, tab_id: str, gpu_key=None) -> dict:
        """
        Put a tab on screen. `gpu_key` is [state_id, detail] of the copy the viewer
        still holds for it; when it matches, the geometry is left out of the answer.
        """
        return self.ws.switch(tab_id, gpu_key=gpu_key)

    @_guarded
    def tab_close(self, tab_id: str = "") -> dict:
        res = self.ws.close_tab(tab_id or None)
        # Closed from the main window's strip while it had a window of its own: that goes too.
        own = _tab_windows.pop(str(tab_id), None) if tab_id else None
        if own is not None:
            with contextlib.suppress(Exception):
                own.destroy()
        return res

    @_guarded
    def tab_reorder(self, ids) -> dict:
        return {"success": True, "order": self.ws.reorder(ids)}

    @_guarded
    def tab_thumbnail(self, tab_id: str, data: str) -> dict:
        return self.ws.set_thumbnail(tab_id, data)

    # ------------------------------------------------------------------ a model in a window of its own
    @_guarded
    def window_role(self) -> dict:
        """Which window is asking: the main one (`detached` None) or a model's own (its tab id)."""
        return {"success": True, "detached": None}

    @_guarded
    def tab_undock(self, tab_id: str, x=None, y=None) -> dict:
        """
        Move a model into a window of its own, which can go on another screen. `x`, `y`:
        where the tab was let go when it was dragged out (screen units); without them
        the window opens where the last one was. If the model was on screen here, the
        answer's `active` is the tab to show instead (None: none left in this window).
        """
        tab_id = str(tab_id or "")
        if tab_id in _tab_windows:
            _focus_tab_window(tab_id)
            return {"success": True, "tab_id": tab_id, "active": self.ws.active_id, "already": True}
        if len(_tab_windows) >= MAX_TAB_WINDOWS:
            raise ServiceError(_i18n.t("engine.app.tabs.too_many", count=MAX_TAB_WINDOWS, n=MAX_TAB_WINDOWS))
        res = self.ws.detach(tab_id)
        at = None
        with contextlib.suppress(TypeError, ValueError):
            if x is not None and y is not None:
                at = (int(float(x)), int(float(y)))
        try:
            _open_tab_window(self, tab_id, at)
        except Exception:
            self.ws.dock(tab_id)
            raise
        return res

    @_guarded
    def tab_view(self, tab_id: str, gpu_key=None) -> dict:
        """A model's own window asks for its model (as tab_switch, without changing the main window)."""
        return self.ws.view(tab_id, gpu_key=gpu_key)

    @_guarded
    def tab_focus_window(self, tab_id: str) -> dict:
        """Bring a model's own window to the front (its tab was clicked in the main window)."""
        if str(tab_id) not in _tab_windows:
            raise ServiceError(_i18n.t("engine.app.tabs.not_detached"))
        _focus_tab_window(str(tab_id))
        return {"success": True, "tab_id": str(tab_id)}

    @_guarded
    def workspace_memory(self) -> dict:
        return self.ws.memory()

    # ------------------------------------------------------------------ binary preview transport (P7)
    @_guarded
    def preview_transport(self, enable: bool = True, origin: str = "") -> dict:
        """
        The page says whether it takes viewport geometry over the loopback connection
        (MODEL_TABS.md §5g). Until it says yes, answers carry base64 as they always did;
        after `enable=False` (it could not fetch, twice), they do again for good.
        `origin` is the page's own `location.origin`; it must be the one pywebview
        serves the page from, and it is the only one the server lets read its answers.
        """
        with self._preview_lock:
            if not enable:
                self._stop_preview()
                return {"success": True, "binary": False}
            expected = _page_origin()
            origin = str(origin or "")
            # A page opened from a file has the origin "null", which any sandboxed frame
            # or file shares: such a page keeps base64 rather than open the door to all.
            if expected is not None and origin != expected:
                return {"success": True, "binary": False,
                        "reason": "The page is not the one Meshwright serves."}
            if expected is None and not LOOPBACK_ORIGIN.match(origin):
                return {"success": True, "binary": False,
                        "reason": "The page's address is not on this computer."}
            server = self._preview
            if server is not None and server.running and server.origin == origin:
                return {"success": True, "binary": True}
            self._stop_preview()
            server = PreviewServer(origin)
            try:
                server.start()
            except OSError as exc:
                log(_i18n.t("engine.app.log.preview_fallback", why=exc), "warn")
                return {"success": True, "binary": False}
            self._preview = server
            return {"success": True, "binary": True}

    @_guarded
    def preview_base64(self, tab_id: str = "", preview_id=0, gpu_key=None) -> dict:
        """
        The page's fallback when it could not fetch a preview: the same geometry in
        base64, as answers carried it before Phase 7. Taken from the preview still
        waiting if it is there; otherwise built again from the model, if the model is
        still at that state and detail (`gpu_key`). If it has moved on, `stale`: a
        newer answer is on its way and carries its own geometry.
        """
        server = self._preview
        if server is not None:
            kept = server.base64_of(tab_id, preview_id)
            if kept is not None:
                return {"success": True, "preview": kept}
        tab = self.ws.tabs.get(str(tab_id)) if tab_id and str(tab_id) != "none" else None
        if tab is None and tab_id and str(tab_id) != "none":
            return {"success": False, "stale": True, "error": ""}
        svc = tab.svc if tab is not None else self.ws.active_service()
        with svc.lock:
            st = svc._require()
            if isinstance(gpu_key, (list, tuple)) and list(svc.gpu_key(st)) != list(gpu_key):
                return {"success": False, "stale": True, "error": ""}
            preview = svc._build_preview(st)
            svc._trim_history()
        return {"success": True, "preview": PV.to_base64(preview)}

    def _stop_preview(self) -> None:
        """Stop the transport (the window is closing, or the page gave it up)."""
        server, self._preview = self._preview, None
        if server is not None:
            with contextlib.suppress(Exception):
                server.stop()


_SOURCE_WORDS = {"comfyui": " from ComfyUI", "assistant": " by an AI assistant", "open-with": ""}


def _source_words(source: str) -> str:
    """" from ComfyUI", as _SOURCE_WORDS has it in English, in the window's language."""
    return _i18n.t(f"engine.app.source.{source}") if _SOURCE_WORDS.get(source) else ""


# The native dialogs `_dialog` names in its log lines ("open model", "save"...), each with
# words of its own (engine.app.dialog.kind.*); a name without any is said as it is.
_DIALOG_KINDS = ("open model", "choose folder", "choose image", "save", "find Blender", "picture",
                 "open calibration card", "open saved cuts")


def _dialog_words(what: str) -> str:
    if what not in _DIALOG_KINDS:
        return what
    return _i18n.t(f"engine.app.dialog.kind.{what.lower().replace(' ', '_')}")


def _mb(size_bytes) -> str:
    """Bytes as megabytes to one decimal: "3.2" (as the download messages always wrote it), "3,2"."""
    text = f"{size_bytes / 1e6:.1f}"
    return text if _i18n.language() == "en" else _i18n.number(size_bytes / 1e6, 1)


def _own_window():
    """This process's main window (by process, not by title: two Meshwright windows share one)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    found = []
    pid = os.getpid()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        owner = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and u32.IsWindowVisible(hwnd) and not u32.GetWindow(hwnd, 4):    # GW_OWNER
            length = u32.GetWindowTextLengthW(hwnd)
            text = ctypes.create_unicode_buffer(length + 1)
            u32.GetWindowTextW(hwnd, text, length + 1)
            if text.value.startswith("Meshwright"):
                found.append(hwnd)
                return False
        return True

    u32.EnumWindows(each, 0)
    return found[0] if found else None


def _bring_forward():
    """
    Show the window a model was sent to: restored if it was minimised, and in front if
    Windows allows it (it usually lets only the program in front change that, so
    otherwise its taskbar button flashes). Never fatal.
    """
    _bring_hwnd_forward(_own_window())


def _bring_hwnd_forward(hwnd):
    """`_bring_forward` for one window: restored if minimised, then in front (or flashing)."""
    try:
        import ctypes
        from ctypes import wintypes
        if not hwnd:
            return
        u32 = ctypes.windll.user32
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, 9)                                  # SW_RESTORE
        if not u32.SetForegroundWindow(hwnd):
            class FLASHWINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                            ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD)]
            info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0x3 | 0xC, 3, 0)   # ALL | TIMERNOFG
            u32.FlashWindowEx(ctypes.byref(info))
    except Exception:                       # noqa: BLE001 - showing the window is a courtesy
        pass


class _WindowPlace:
    """
    Puts a window back where it was when it last closed, and remembers where that is
    (engine/window_place.py). Windows only; anywhere else, and on any failure, the
    window just opens centred as before.

    `before_show` runs on the window's own thread before it first appears, so the
    window opens in its place rather than jumping there. Whether it was maximized is
    followed through its events, since a window minimized from maximized reports only
    "minimized" by the time it closes.
    """

    def __init__(self, window, key: str = "window", at=None):
        # `at`: where to put the top left instead of the remembered place (screen units
        # of the page, as a tab dragged out of the strip was let go); the size is kept.
        self.window, self.key, self.maximized, self.at = window, key, False, at
        if sys.platform != "win32":
            return
        window.events.before_show += self._restore
        window.events.maximized += self._on_max
        window.events.restored += self._on_restored

    def _on_max(self):
        self.maximized = True

    def _on_restored(self):
        self.maximized = False

    def _restore(self):
        try:
            from engine import window_place
            from System.Drawing import Rectangle                    # pythonnet, loaded by pywebview
            from System.Windows.Forms import FormStartPosition, FormWindowState, Screen
            form = self.window.native
            screens = [(s.WorkingArea.X, s.WorkingArea.Y, s.WorkingArea.Width, s.WorkingArea.Height)
                       for s in sorted(Screen.AllScreens, key=lambda s: not s.Primary)]
            saved = window_place.saved(self.key)
            if self.at is not None:
                scale = float(getattr(form, "_scale", 1.0) or 1.0)
                size = saved if isinstance(saved, dict) else {"w": form.Width, "h": form.Height}
                saved = {"x": int(self.at[0] * scale), "y": int(self.at[1] * scale),
                         "w": size.get("w", form.Width), "h": size.get("h", form.Height)}
            place = window_place.placement(saved, screens,
                                           (form.MinimumSize.Width, form.MinimumSize.Height))
            if place is None:
                return
            form.StartPosition = FormStartPosition.Manual
            form.Bounds = Rectangle(place["x"], place["y"], place["w"], place["h"])
            if place["maximized"]:
                form.WindowState = FormWindowState.Maximized
                self.maximized = True
        except Exception:                       # noqa: BLE001 - a window in the middle is fine
            traceback.print_exc()

    def keep(self):
        """On closing: remember the normal place, and whether it was maximized."""
        if sys.platform != "win32":
            return
        try:
            from engine import window_place
            from System.Windows.Forms import FormWindowState
            form = self.window.native
            if form is None:
                return
            state = form.WindowState
            bounds = form.Bounds if state == FormWindowState.Normal else form.RestoreBounds
            maximized = state == FormWindowState.Maximized or (
                state == FormWindowState.Minimized and self.maximized)
            window_place.remember((bounds.X, bounds.Y, bounds.Width, bounds.Height), maximized, self.key)
        except Exception:                       # noqa: BLE001 - forgetting the place costs nothing
            traceback.print_exc()


# More windows than this, each with its own 3D view, would cost more graphics memory
# than they are worth; the strip can always show the rest.
MAX_TAB_WINDOWS = 8
# Calls a model's own window does not make: they belong to the main window, which has
# the tabs, the open dialogs, the batch and the folder watch.
_MAIN_ONLY = frozenset({
    "load_model_file", "load_demo_model", "unpack_zip", "fetch_link", "fetch_cancel", "close_model",
    "recover_session", "discard_session", "tab_open", "tab_open_demo", "tab_reorder", "tab_undock",
    "batch_choose_folder", "batch_scan", "batch_start", "batch_pause", "batch_resume", "batch_stop",
    "watch_start", "watch_stop", "receive_set", "update_start", "update_cancel",
})


def _focus_tab_window(tab_id) -> None:
    win = _tab_windows.get(str(tab_id))
    if win is None:
        return
    with contextlib.suppress(Exception):
        _bring_hwnd_forward(int(win.native.Handle.ToInt64()))


def _tab_window_title(name: str) -> str:
    return f"{name or 'Model'} — Meshwright™ Studio"


def _open_tab_window(api, tab_id: str, at=None):
    """
    A window of its own for one model: the same page as the main window, told by its
    address (#detached=<tab>) to show only that model, and answered by a `_TabWindowApi`
    that ties every call to it. Closing it puts the model back in the main window.
    """
    main = _state['window']
    if main is None:
        raise ServiceError(_i18n.t("engine.app.tabs.starting"))
    tab = api.ws._tab(tab_id)
    base = ""
    with contextlib.suppress(Exception):
        base = main.get_current_url() or ""
    if not base.startswith(("http://", "https://")):
        base = getattr(main, "real_url", "") or ""
    if not base.startswith(("http://", "https://")):
        raise ServiceError(_i18n.t("engine.app.tabs.needs_served"))
    url = base.split("#", 1)[0] + "#detached=" + urllib.parse.quote(tab.id)
    proxy = _TabWindowApi(api, tab.id)
    kwargs = {}
    if at is not None:
        kwargs = {"x": max(0, at[0] - 160), "y": max(0, at[1] - 18)}
    win = webview.create_window(title=_tab_window_title(tab.name), url=url, js_api=proxy,
                                width=1200, height=820, min_size=(1024, 700),
                                background_color='#111315', **kwargs)
    if win is None:
        raise ServiceError(_i18n.t("engine.app.tabs.no_window"))
    proxy._win = win
    _tab_windows[tab.id] = win
    place = _WindowPlace(win, key="window.detached",
                         at=(kwargs["x"], kwargs["y"]) if kwargs else None)

    def loaded():
        drop = _state.get('on_drop')
        if drop is not None:
            with contextlib.suppress(Exception):
                win.dom.document.on('drop', drop)        # dropped files open in the main window
        ico = _state.get('icon')
        if ico:
            _set_window_icon(win.title, ico)

    def closing():
        place.keep()
        if _tab_windows.get(tab.id) is win:
            del _tab_windows[tab.id]
        if not _state.get('quitting'):
            with contextlib.suppress(Exception):
                api.ws.dock(tab.id)                     # back in the main window, which shows it
            _bring_forward()

    win.events.loaded += loaded
    win.events.closing += closing
    return win


class _TabWindowApi:
    """
    What a model's own window calls (its pywebview js_api). Every method of AppApi,
    each tied to this window's model and to this window (its dialogs open over it,
    its messages come back to it), apart from the few that belong to the main
    window (`_MAIN_ONLY`), and the tab methods, which see only this one tab.
    """

    def __init__(self, api, tab_id: str):
        self._api, self._tab, self._win = api, str(tab_id), None

    def __dir__(self):
        cls = type(self)
        return sorted(n for n in dir(cls) if not n.startswith("_") and inspect.isfunction(getattr(cls, n, None)))

    def _in_here(self, fn, *args, **kwargs):
        _call.fixed_tab, _call.window = self._tab, self._win
        try:
            return fn(*args, **kwargs)
        finally:
            _call.fixed_tab, _call.window = None, None

    def window_role(self) -> dict:
        tab = self._api.ws.tabs.get(self._tab)
        return {"success": True, "detached": self._tab, "name": tab.name if tab is not None else ""}

    def tabs_list(self) -> dict:
        tab = self._api.ws.tabs.get(self._tab)
        if tab is None:
            return {"success": True, "tabs": [], "active": None}
        info = dict(tab.info(self._tab), active=True, detached=False)   # here it is simply the model
        return {"success": True, "tabs": [info], "active": self._tab}

    def tab_switch(self, tab_id: str, gpu_key=None) -> dict:
        if str(tab_id) != self._tab:
            return {"success": False, "error": _i18n.t("engine.app.tabs.one_model")}
        return self._in_here(self._api.tab_view, self._tab, gpu_key)

    def tab_close(self, tab_id: str = "") -> dict:
        return self.tab_dock()

    def tab_dock(self) -> dict:
        """Back to the main window: this window closes, and its closing puts the model back."""
        win = self._win
        if win is not None:
            threading.Thread(target=win.destroy, daemon=True).start()
        return {"success": True, "tab_id": self._tab}

    def tab_show_main(self) -> dict:
        _bring_forward()
        return {"success": True}


def _bind_to_tab_window(name: str):
    fn = getattr(AppApi, name)

    @functools.wraps(fn)
    def call(self, *args, **kwargs):
        if name in _MAIN_ONLY:
            return {"success": False, "error": _i18n.t("engine.app.tabs.main_only")}
        return self._in_here(getattr(self._api, name), *args, **kwargs)
    return call


for _name in dir(AppApi):
    if not _name.startswith("_") and inspect.isfunction(getattr(AppApi, _name, None)) \
            and not hasattr(_TabWindowApi, _name):
        setattr(_TabWindowApi, _name, _bind_to_tab_window(_name))
del _name


def _set_window_icon(title: str, ico_path: str):
    """Windows: replace the default python icon on the title bar / taskbar."""
    if sys.platform != "win32" or not os.path.exists(ico_path):
        return
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        u32.LoadImageW.restype = wintypes.HANDLE
        u32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        u32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        u32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        # This process's own windows with that title. Looked up by title alone, a second
        # Meshwright open at the time (another copy, a test window) could take the icon
        # and leave this one with Python's.
        own, mine = os.getpid(), []
        buffer = ctypes.create_unicode_buffer(512)

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _):
            pid = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own:
                u32.GetWindowTextW(hwnd, buffer, len(buffer))
                if buffer.value == title:
                    mine.append(hwnd)
            return True

        u32.EnumWindows(each, 0)
        if not mine:
            return
        IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON = 1, 0x10, 0x80
        big = u32.LoadImageW(None, ico_path, IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
        small = u32.LoadImageW(None, ico_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
        for hwnd in mine:
            if big:
                u32.SendMessageW(hwnd, WM_SETICON, 1, big)
            if small:
                u32.SendMessageW(hwnd, WM_SETICON, 0, small)
    except Exception:                           # noqa: BLE001 - an icon is never worth a failed start
        pass


def _show_message(title: str, text: str, ask: bool = False) -> bool:
    """
    A native message box; with `ask`, a Yes/No one that returns whether Yes was chosen.

    The installed program is a windowed exe with no console, so anything printed is
    never seen. This is the only way a person finds out why nothing happened.
    """
    if os.name != "nt":
        print(f"{title}\n{text}", flush=True)
        return False
    import ctypes
    MB_YESNO, MB_ICONQUESTION, MB_ICONERROR, IDYES = 0x4, 0x20, 0x10, 6
    flags = (MB_YESNO | MB_ICONQUESTION) if ask else MB_ICONERROR
    answer = ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    return answer == IDYES


def _webview2_missing() -> bool:
    """
    True when pywebview would fall back to the Internet Explorer engine.

    It never raises for a missing WebView2 runtime. It logs one line and opens a window
    drawn by MSHTML, which cannot run this interface, so the person gets a broken blank
    window and no explanation. The choice is made when its `winforms` backend is
    imported, which `webview.start()` does anyway — doing it a moment earlier lets us
    say something useful first. If anything about that is unexpected the answer is
    "no", and start-up carries on exactly as it always did.
    """
    if os.name != "nt":
        return False
    try:
        from webview.platforms import winforms
    except Exception:
        return False
    return getattr(winforms, "renderer", None) == "mshtml"


def _explain_window_failure(reason: str, detail: str = "") -> None:
    """Tell the person what is missing and offer to open the page that fixes it."""
    print(flush=True)
    print(_i18n.t("engine.app.webview.no_window", why=reason), flush=True)
    print(_i18n.t("engine.app.webview.draws"), flush=True)
    print(_i18n.t("engine.app.webview.free", url=WEBVIEW2_URL), flush=True)
    text = (
        _i18n.t("engine.app.webview.missing") + "\n\n"
        + _i18n.t("engine.app.webview.install") + "\n\n"
        + (_i18n.t("engine.app.webview.detail", detail=detail) + "\n\n" if detail else "")
        + _i18n.t("engine.app.webview.ask")
    )
    if _show_message(_i18n.t("engine.app.webview.title"), text, ask=True):
        import webbrowser
        webbrowser.open(WEBVIEW2_URL)


def _page_storage() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "Meshwright", "webview")
    os.makedirs(folder, exist_ok=True)
    return folder


# The web view's own caches of the page's files, inside the kept profile. The panels'
# remembered choices are in "Local Storage" beside them, which is never touched.
_PAGE_CACHES = (("EBWebView", "Default", "Cache"), ("EBWebView", "Default", "Code Cache"))
_PAGE_STAMP = "page-files.txt"


def _page_files_stamp(ui_dir: str) -> str:
    """What the page's files are now: the version, and the newest file under ui/."""
    newest = 0.0
    for root, _, files in os.walk(ui_dir):
        for name in files:
            try:
                newest = max(newest, os.path.getmtime(os.path.join(root, name)))
            except OSError:
                pass
    return f"{__version__} {newest:.0f}"


def _forget_stale_page_cache(storage: str, ui_dir: str) -> bool:
    """
    Empty the web view's file cache when the page's files have changed since last run.

    The profile is kept between runs so the panels remember their choices, and with it
    the HTTP cache. The local server sends no caching instructions, so the web view
    may treat a script it saw last week as still fresh and never ask again: after an
    update it then ran the new index.html with last version's colour.js, and the new
    controls did nothing. Found by driving the window; a test profile showed it.
    Returns True when the cache was emptied. Never fatal.
    """
    import shutil
    stamp_path = os.path.join(storage, _PAGE_STAMP)
    now = _page_files_stamp(ui_dir)
    try:
        with open(stamp_path, encoding="utf-8") as handle:
            if handle.read().strip() == now:
                return False
    except OSError:
        pass
    complete = True
    for parts in _PAGE_CACHES:
        path = os.path.join(storage, *parts)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
            complete = complete and not os.path.exists(path)
    # Another Meshwright window holding the cache open keeps some files; try again next start.
    if complete:
        try:
            with open(stamp_path, "w", encoding="utf-8") as handle:
                handle.write(now)
        except OSError:
            pass
    return True


# The local address pywebview serves ui/ from. The page's own storage (the panels'
# choices) belongs to that address, so it must stay the same from run to run: the
# first of these that is free. pywebview would always take 42001 and, on Windows,
# share it with a Meshwright already open there, which then answered for both and
# could give this window another version's page.
PAGE_PORTS = range(42001, 42011)


def _page_url(ui_dir: str) -> str:
    """The window's page, told its language in its address: its scripts write their text long
    before they can ask the engine, and the first start has no words kept from the last one."""
    return os.path.join(ui_dir, "index.html") + "?lang=" + _i18n.language()


def _page_port(ports=PAGE_PORTS) -> int | None:
    """
    The first port in `ports` nothing is listening on (None: let pywebview choose).
    A plain bind fails while another program listens there, even one that allowed
    sharing, but not for connections of an earlier run still closing (TIME_WAIT), so
    a quick restart keeps its address.
    """
    import socket
    for port in ports:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            probe.close()
    return None


def main(open_paths=()):
    """`open_paths`: models named on the command line (Meshwright.exe model.glb), opened
    once the window is ready."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if _webview2_missing():
        _explain_window_failure("the WebView2 runtime is not installed")
        return 1
    # The window's language for this run: the person's choice, else Windows's. Helper
    # processes inherit it (MESHWRIGHT_LANG). A change waits for the next start.
    try:
        _i18n.set_language(_i18n.startup_language())
    except Exception:                           # noqa: BLE001 - English is always there
        traceback.print_exc()
    api = AppApi()
    # The tabs of last time, as a browser's come back (docs/design/MODEL_TABS.md §5f):
    # put away on disk, so this reads only each one's description. Never fatal.
    try:
        restored = api.ws.restore_previous()
    except Exception as exc:                    # noqa: BLE001 - a failed restore must not stop the window
        traceback.print_exc()
        log(_i18n.t("engine.app.log.restore_failed", why=exc), "warn")
        restored = None
    ui_dir = resource_path('ui')

    window = webview.create_window(
        title='Meshwright™ Studio — Geekatplay Studio',
        url=_page_url(ui_dir),
        js_api=api,
        width=1380,
        height=860,
        min_size=(1024, 700),
        background_color='#111315'
    )
    api.set_window(window)
    place = _WindowPlace(window)                # where it was when it last closed
    api.ws.on_focus_window = _focus_tab_window  # a file already open in a window of its own
    _state['icon'] = os.path.join(ui_dir, 'assets', 'icon.ico')

    def _found_by_name(files):
        # pywebview matches a dropped file to its path by unquoting the file's name, so
        # "my%20model.obj" (a common name for a download) never matches and comes with
        # no path. Its path is still waiting under its own name: take it from there.
        try:
            from webview.dom import _dnd_state
        except ImportError:                     # another pywebview: nothing to add
            return
        waiting = _dnd_state.get('paths')
        if not isinstance(waiting, list):
            return
        for f in files:
            if f.get('pywebviewFullPath'):
                continue
            hit = next((item for item in waiting if item[0] == f.get('name')), None)
            if hit is not None:
                f['pywebviewFullPath'] = hit[1]
                waiting.remove(hit)

    def on_drop(event):
        # Browsers hide real file paths from JavaScript; pywebview delivers
        # them to Python-side drop handlers as 'pywebviewFullPath'. Everything
        # selected comes at once (an OBJ with its .mtl and textures, say), in no
        # set order: engine/dropped.py picks out what opens.
        from engine.dropped import sort_dropped
        try:
            files = [f for f in (event.get('dataTransfer') or {}).get('files') or [] if isinstance(f, dict)]
            if not files:
                return                          # a link or text: link.js has it
            _found_by_name(files)
            paths = [f['pywebviewFullPath'] for f in files if f.get('pywebviewFullPath')]
            lost = [str(f.get('name') or '') for f in files if not f.get('pywebviewFullPath')]
            got = sort_dropped(paths, lost)
            if got["open"]:
                # Through the queue, which waits while a dialog is up. The first as Open
                # does (an untouched tab gives it its place), the rest each in a tab of its own.
                incoming(got["open"][:1], "drop")
                if len(got["open"]) > 1:
                    incoming(got["open"][1:], "drop-tab")
            elif got["link"]:
                window.evaluate_js(f"window.meshwright.load({json.dumps(got['link'])})")
            if got["note"]:
                log(f"{got['note']['title']}. {got['note']['body']}", "warn")
                window.evaluate_js("window.meshwright && window.meshwright.toast && window.meshwright.toast("
                                   f"'dropped', {json.dumps(dict(got['note'], kind='warn', ms=14000))})")
        except Exception as exc:                # noqa: BLE001 - a drop must never take the window down
            traceback.print_exc()
            log(_i18n.t("engine.app.log.drop_failed", why=exc), "error")

    _state['on_drop'] = on_drop                 # a model's own window takes drops too

    def on_loaded():
        # The whole page takes a drop, not just the 3D view: a file let go over the
        # panel or the toolbar opens as well (ui/js/app.js shows where it will go).
        window.dom.document.on('drop', on_drop)
        _set_window_icon(window.title, os.path.join(ui_dir, 'assets', 'icon.ico'))
        log(_i18n.t("engine.app.log.ready"))
        sessions = MeshService.recoverable_sessions()
        if sessions:
            window.evaluate_js(f"window.meshwright.offerRecovery({json.dumps(sessions)})")
        if restored and (restored.get("restored") or restored.get("skipped")):
            window.evaluate_js("window.meshwright.tabsRestored && "
                               f"window.meshwright.tabsRestored({json.dumps(restored)})")
        # Send to Meshwright and a watched folder: only once the page can take what they find.
        for start in (api._start_inbox, api._resume_watch):
            try:
                start()
            except Exception:               # noqa: BLE001 - neither is needed to use the window
                traceback.print_exc()
        if open_paths:
            incoming(list(open_paths), "open-with")

    def on_closing():
        place.keep()                            # first: the rest can take a while
        # The models in windows of their own close with it; each stays a tab for next time.
        _state['quitting'] = True
        for own in list(_tab_windows.values()):
            with contextlib.suppress(Exception):
                own.destroy()
        _tab_windows.clear()
        from engine import resources
        resources.stop_for(api)                 # the resource monitor's thread, if it ran
        api._stop_watching_all()                # the watched folder and Send to Meshwright
        api._stop_preview()                     # the binary preview transport, if it ran
        # Every open tab is kept, whole, for the next start (docs/design/MODEL_TABS.md §5f).
        api.ws.close(keep_recovery=True, reason="update" if api._closing_for_update else "quit")

    window.events.loaded += on_loaded
    window.events.closing += on_closing
    try:
        # Choices made in the panels (filament count, grouping, printer...) live in the
        # page's own storage, which pywebview throws away on exit unless told where
        # to keep it.
        storage = _page_storage()
        try:
            if _forget_stale_page_cache(storage, ui_dir):
                log(_i18n.t("engine.app.log.cache_cleared"))
        except Exception:                        # noqa: BLE001 - a cache left alone is not a reason to stop
            traceback.print_exc()
        webview.start(debug=False, private_mode=False, storage_path=storage,
                      http_port=_page_port())
    except Exception as exc:
        # The window itself failed to open — almost always a missing web view
        # runtime rather than anything to do with meshes. Say which.
        traceback.print_exc()
        _explain_window_failure(str(exc), detail=str(exc))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main([a for a in sys.argv[1:2] if not a.startswith("--")]))
