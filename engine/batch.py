"""
Batch fixing: every model in a folder, one at a time — Geekatplay Studio

The person picks a folder (and says whether its subfolders count). Each model is
opened, repaired, cleared of sliver triangles and, only if asked, reduced or turned
into quads, then saved beside the original as `name-GS-YYYYMMDD-HHMMSS-fixed.ext`.
Originals are never changed, and those earlier outputs are skipped, so running the
same folder again does not fix the fixes.

Each model is worked on by a helper process (engine/_batch_worker.py): Stop ends it
at once, Pause suspends it, and its memory goes back to Windows when it is done.
The helper saves into a temporary folder; only a finished model is moved beside its
original, so nothing half-written is ever left there. When the batch ends, done or
stopped, a CSV report goes into the chosen folder.
"""
import contextlib
import csv
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from engine import i18n
from engine import validation as V
from engine import watch
from engine.runtime import subprocess_flags, worker_argv

_WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_batch_worker.py")
MODEL_EXTENSIONS = tuple(sorted(V.LOAD_EXTENSIONS))
FIXED_OUTPUT = re.compile(r"-GS-\d{8}-\d{6}-fixed(-\d+)?$", re.IGNORECASE)
WRITABLE = {"stl", "obj", "ply", "off", "3mf", "glb", "gltf"}
FORMATS = ("same", "stl", "3mf", "obj", "glb")
REDUCE = ("none", "percent", "faces")
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", "$RECYCLE.BIN", "System Volume Information"}
POLL_S = 0.2


class BatchError(V.ValidationError):
    pass


# ---------------------------------------------------------------------- finding models
def find_models(folder: str, subfolders: bool):
    """(models, earlier outputs skipped): absolute paths, in a stable order."""
    found, skipped = [], 0
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")
                         and " - model pack" not in d)
        for name in sorted(files, key=str.lower):
            stem, ext = os.path.splitext(name)
            if ext.lower() not in V.LOAD_EXTENSIONS:
                continue
            if FIXED_OUTPUT.search(stem):
                skipped += 1
                continue
            found.append(os.path.join(root, name))
        if not subfolders:
            break
    return found, skipped


def _mb(paths) -> float:
    total = 0
    for p in paths:
        with contextlib.suppress(OSError):
            total += os.path.getsize(p)
    return round(total / 1048576, 1)


def scan(folder: str) -> dict:
    folder = _folder(folder)
    here, skipped_here = find_models(folder, False)
    every, skipped_all = find_models(folder, True)
    has_sub = any(os.path.isdir(os.path.join(folder, d)) and d not in SKIP_DIRS and not d.startswith(".")
                  for d in os.listdir(folder))
    return {"success": True, "folder": folder,
            "here": {"count": len(here), "mb": _mb(here)},
            "all": {"count": len(every), "mb": _mb(every)},
            "has_subfolders": has_sub, "skipped_fixed": skipped_all,
            "skipped_fixed_here": skipped_here}


def _folder(folder) -> str:
    if not isinstance(folder, str) or not folder.strip():
        raise BatchError(i18n.t("engine.batch.choose"))
    p = os.path.abspath(os.path.expanduser(folder.strip()))
    if not os.path.isdir(p):
        raise BatchError(i18n.t("engine.batch.gone"))
    return p


def check_options(options) -> dict:
    o = dict(options or {})
    out = {
        "slivers": V.boolean(o.get("slivers", True), True),
        "strict_watertight": V.boolean(o.get("strict_watertight", True), True),
        "reduce": V.choice(str(o.get("reduce", "none")).lower(), "reduce", REDUCE, "none"),
        "quads": V.boolean(o.get("quads", False), False),
        "format": V.choice(str(o.get("format", "same")).lower(), "format", FORMATS, "same"),
    }
    if out["reduce"] == "percent":
        out["reduce_value"] = V.number(o.get("reduce_value", 50), "reduce_value", 1, 99, 50)
    elif out["reduce"] == "faces":
        out["reduce_value"] = int(V.number(o.get("reduce_value", 100_000), "reduce_value", 100, 50_000_000, 100_000))
    return out


def output_format(path: str, options: dict):
    """(format for export_model, extension) for one model."""
    if options.get("quads"):
        return "obj_quads", ".obj"
    if options["format"] != "same":
        return options["format"], "." + options["format"]
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext in WRITABLE:
        return ext, "." + ext
    return "glb", ".glb"                 # FBX, DAE, BLEND, 3DS: GLB keeps their textures


def output_name(path: str, ext: str, stamp: str) -> str:
    """name-GS-<stamp>-fixed.ext, with -2, -3… if that name is somehow taken."""
    folder = os.path.dirname(path)
    base = os.path.splitext(os.path.basename(path))[0]
    name, n = f"{base}-GS-{stamp}-fixed{ext}", 2
    while os.path.exists(os.path.join(folder, name)):
        name, n = f"{base}-GS-{stamp}-fixed-{n}{ext}", n + 1
    return name


# ---------------------------------------------------------------------- the helper process
def _suspend(pid: int, suspend: bool) -> bool:
    """Suspend or resume a process and its helpers. False if Windows would not."""
    if os.name != "nt":
        import signal
        try:
            os.kill(pid, signal.SIGSTOP if suspend else signal.SIGCONT)
            return True
        except OSError:
            return False
    import ctypes
    pids = [pid]
    with contextlib.suppress(Exception):               # optional: helpers of the helper too
        import psutil
        pids += [c.pid for c in psutil.Process(pid).children(recursive=True)]
    ok = False
    call = ctypes.windll.ntdll.NtSuspendProcess if suspend else ctypes.windll.ntdll.NtResumeProcess
    for p in pids:
        handle = ctypes.windll.kernel32.OpenProcess(0x0800, False, p)     # PROCESS_SUSPEND_RESUME
        if handle:
            ok = (call(handle) == 0) or ok
            ctypes.windll.kernel32.CloseHandle(handle)
    return ok


def _kill(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False,
                       **subprocess_flags())
    with contextlib.suppress(OSError):
        proc.kill()
    with contextlib.suppress(Exception):
        proc.wait(timeout=10)


# ---------------------------------------------------------------------- the runner
class BatchRunner:
    """One batch at a time. Thread-safe: the window polls status() while the batch runs."""

    def __init__(self, log=None):
        self._log = log or (lambda message, level="info": None)
        self._lock = threading.RLock()
        self._thread = None
        self._reset()

    def log(self, message: str, level: str = "info") -> None:
        """Tell the console. A console that cannot take a line must not end the batch."""
        with contextlib.suppress(Exception):
            self._log(message, level)

    def _reset(self):
        self.state = "idle"
        self.folder = None
        self.items = []
        self.options = {}
        self.report = None
        self.current = None          # {"index", "proc", "work", "started", "paused_s"}
        self._started = None
        self._ended = None
        self._paused_at = None
        self._paused_s = 0.0
        self._stop = False
        self._pause = False

    # ---------------------------------------------------------------- control
    def start(self, folder: str, subfolders: bool, options: dict) -> dict:
        with self._lock:
            if self.state in ("running", "paused", "stopping"):
                raise BatchError(i18n.t("engine.batch.running"))
            folder = _folder(folder)
            options = check_options(options)
            paths, _ = find_models(folder, V.boolean(subfolders, False))
            if not paths:
                raise BatchError(i18n.t("engine.batch.none", kinds=", ".join(e.lstrip(".").upper()
                                                                             for e in MODEL_EXTENSIONS)))
            self._reset()
            self.folder, self.options, self.state = folder, options, "running"
            self.items = [{"path": p, "rel": os.path.relpath(p, folder), "status": "waiting", "message": "",
                           "output": None, "output_rel": None, "mb": _mb([p]), "before": {}, "after": {},
                           "seconds": None, "warnings": []} for p in paths]
            self._started = time.time()
            self._thread = threading.Thread(target=self._run, name="meshwright-batch", daemon=True)
            self._thread.start()
            what = self._describe(options)
            self.log(i18n.t("engine.batch.started", count=len(paths), folder=folder, what=what), "info")
            return {"success": True, "total": len(paths)}

    def pause(self) -> dict:
        with self._lock:
            if self.state == "running":
                self._pause = True
                self.state = "paused"
                self._paused_at = time.time()
                cur = self.current
                if cur and cur.get("proc") is not None and cur["proc"].poll() is None:
                    _suspend(cur["proc"].pid, True)
                self.log(i18n.t("engine.batch.paused"), "info")
            return {"success": True, "state": self.state}

    def resume(self) -> dict:
        with self._lock:
            if self.state == "paused":
                self._resume_clock()
                self._pause = False
                self.state = "running"
                cur = self.current
                if cur and cur.get("proc") is not None and cur["proc"].poll() is None:
                    _suspend(cur["proc"].pid, False)
                self.log(i18n.t("engine.batch.resumed"), "info")
            return {"success": True, "state": self.state}

    def stop(self) -> dict:
        with self._lock:
            if self.state in ("running", "paused"):
                self._resume_clock()
                self._stop = True
                self._pause = False
                self.state = "stopping"
                cur = self.current
                if cur and cur.get("proc") is not None:
                    _suspend(cur["proc"].pid, False)       # a suspended process can be slow to die
                    _kill(cur["proc"])
            return {"success": True, "state": self.state}

    def wait(self, timeout=None) -> bool:
        t = self._thread
        if t is not None:
            t.join(timeout)
        return t is None or not t.is_alive()

    def _resume_clock(self):
        if self._paused_at is not None:
            now = time.time()
            pause = now - self._paused_at
            self._paused_s += pause
            if self.current:
                self.current["paused_s"] += pause
                self.current.setdefault("pauses", []).append((self._paused_at, now))
            self._paused_at = None

    def _step_seconds(self, since: float) -> float:
        """Time on the current step since `since`, leaving out time spent paused."""
        now = self._paused_at or time.time()
        held = sum(max(0.0, min(b, now) - max(a, since)) for a, b in self.current.get("pauses", []))
        return max(0.0, now - since - held)

    # ---------------------------------------------------------------- status
    def _elapsed(self) -> float:
        if self._started is None:
            return 0.0
        end = self._ended or self._paused_at or time.time()
        return max(0.0, end - self._started - self._paused_s)

    def status(self) -> dict:
        with self._lock:
            items = [{"rel": it["rel"], "status": it["status"], "message": it["message"],
                      "output_rel": it["output_rel"],
                      "faces_before": it["before"].get("faces"), "faces_after": it["after"].get("faces"),
                      "score_before": it["before"].get("score"), "score_after": it["after"].get("score"),
                      "seconds": it["seconds"], "warnings": list(it["warnings"])} for it in self.items]
            counts = {"fixed": sum(1 for it in self.items if it["status"] == "fixed"),
                      "failed": sum(1 for it in self.items if it["status"] == "failed"),
                      "waiting": sum(1 for it in self.items if it["status"] == "waiting")}
            current = None
            if self.current and self.state in ("running", "paused", "stopping"):
                idx = self.current["index"]
                step, since = i18n.t("engine.batch.starting"), self.current["started"]
                with contextlib.suppress(OSError, ValueError, KeyError), \
                        open(os.path.join(self.current["work"], "progress.json"), encoding="utf-8") as fh:
                    p = json.load(fh)
                    step, since = p["step"], max(p["since"], self.current["started"])
                current = {"index": idx, "rel": self.items[idx]["rel"], "step": step,
                           "step_elapsed_s": round(self._step_seconds(since), 1)}
            return {"success": True, "state": self.state, "folder": self.folder, "total": len(self.items),
                    "finished": counts["fixed"] + counts["failed"], "elapsed_s": round(self._elapsed(), 1),
                    "eta_s": self._eta(), "current": current, "items": items, "report": self.report,
                    "counts": counts}

    def _eta(self):
        done = [it for it in self.items if it["status"] in ("fixed", "failed") and it["seconds"]]
        if not done or self.state not in ("running", "paused"):
            return None
        mb = sum(max(it["mb"], 0.1) for it in done)
        rate = sum(it["seconds"] for it in done) / mb                 # seconds per MB so far
        left = sum(max(it["mb"], 0.1) for it in self.items if it["status"] == "waiting") * rate
        if self.current:
            it = self.items[self.current["index"]]
            spent = (self._paused_at or time.time()) - self.current["started"] - self.current["paused_s"]
            left += max(0.0, max(it["mb"], 0.1) * rate - spent)
        return round(left)

    # ---------------------------------------------------------------- the work
    def _run(self):
        try:
            for index, item in enumerate(self.items):
                while True:
                    with self._lock:
                        if self._stop or not self._pause:
                            break
                    time.sleep(POLL_S)
                if self._stop:
                    break
                try:
                    self._one(index, item)
                except Exception as why:              # noqa: BLE001 - one model must not end the batch
                    if item["status"] in ("waiting", "working"):
                        self._fail(item, i18n.t("engine.batch.unexpected", error=f"{type(why).__name__}: {why}"))
        finally:
            with self._lock:
                self._resume_clock()
                self._ended = time.time()
                self.state = "stopped" if self._stop else "done"
                self.current = None
                self.report = self._write_report()
            fixed = sum(1 for it in self.items if it["status"] == "fixed")
            failed = sum(1 for it in self.items if it["status"] == "failed")
            from engine.estimation import describe_duration
            ended = "engine.batch.stopped" if self.state == "stopped" else "engine.batch.finished"
            self.log(i18n.t(ended, fixed=fixed, failed=failed, took=describe_duration(self._elapsed()))
                     + (i18n.t("engine.batch.report", path=self.report) if self.report else ""),
                     "ok" if not failed else "warn")

    def _one(self, index: int, item: dict):
        fmt, ext = output_format(item["path"], self.options)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        name = output_name(item["path"], ext, stamp)
        work = tempfile.mkdtemp(prefix="meshwright-batch-")
        job_path, out_path = os.path.join(work, "job.json"), os.path.join(work, "result.json")
        out_dir = os.path.join(work, "out")
        os.makedirs(out_dir)
        with open(job_path, "w", encoding="utf-8") as fh:
            json.dump({"path": item["path"], "out_dir": out_dir, "out_name": name, "format": fmt,
                       "options": self.options, "progress": os.path.join(work, "progress.json")}, fh)

        started = time.time()
        with self._lock:
            if self._stop:
                shutil.rmtree(work, ignore_errors=True)
                return
            item["status"] = "working"
            proc = subprocess.Popen(worker_argv("batch", _WORKER, job_path, out_path),
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **subprocess_flags())
            self.current = {"index": index, "proc": proc, "work": work, "started": started, "paused_s": 0.0}
            if self._pause:                       # paused in the moment between two models
                _suspend(proc.pid, True)
        try:
            _, err = proc.communicate()
            with self._lock:
                spent = time.time() - started - self.current["paused_s"]
                item["seconds"] = round(spent, 1)
                if self._stop:
                    item["status"], item["message"] = "stopped", i18n.t("engine.batch.stopped_one")
                    return
            result = None
            with contextlib.suppress(OSError, ValueError), open(out_path, encoding="utf-8") as fh:
                result = json.load(fh)
            if result is None:
                last = (err or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
                why = last[0] or i18n.t("engine.batch.exit_code", code=proc.returncode)
                self._fail(item, i18n.t("engine.batch.worker_failed", why=why))
                return
            item["before"], item["after"] = result.get("before") or {}, result.get("after") or {}
            item["warnings"] = list(result.get("warnings") or [])
            if not result.get("success"):
                self._fail(item, result.get("error") or i18n.t("engine.batch.not_fixed"))
                return
            trouble = self._move_out(out_dir, os.path.dirname(item["path"]), result.get("files") or [])
            item["output"] = os.path.join(os.path.dirname(item["path"]), name)
            item["output_rel"] = os.path.relpath(item["output"], self.folder)
            if trouble:
                self._fail(item, trouble)
                return
            b, a = item["before"], item["after"]
            item["status"] = "fixed"
            item["message"] = (f"{b.get('verdict', '')} → {a.get('verdict', '')}"
                               if b.get("verdict") != a.get("verdict") else (a.get("verdict") or ""))
            self.log(i18n.t("engine.batch.fixed", n=index + 1, total=len(self.items), file=item["rel"],
                            seconds=f"{item['seconds']:.0f}", name=name), "ok")
            for w in item["warnings"]:
                self.log(f"  {item['rel']}: {w}", "warn")
        finally:
            with self._lock:
                self.current = None
            shutil.rmtree(work, ignore_errors=True)

    def _fail(self, item, message):
        item["status"], item["message"] = "failed", message
        self.log(i18n.t("engine.batch.failed", file=item["rel"], message=message), "warn")

    @staticmethod
    def _move_out(src: str, dst: str, files) -> str | None:
        """
        Move the saved files in beside the original, all or none. None when they are
        all there; otherwise the sentence that says why not and what to do.
        """
        moved = []
        try:
            for name in files:
                target = os.path.join(dst, name)
                if os.path.exists(target):
                    raise FileExistsError(target)
                watch.note_written(target)        # a watched folder does not open it as new
                shutil.move(os.path.join(src, name), target)
                moved.append(target)
            if not moved:
                raise OSError("nothing was saved")
            return None
        except OSError as why:
            for target in moved:                  # all or nothing: no OBJ without its texture
                with contextlib.suppress(OSError):
                    os.remove(target)
            if isinstance(why, FileExistsError):
                taken = os.path.basename(str(why.args[0])) if why.args else i18n.t("engine.batch.a_file")
                return i18n.t("engine.batch.taken", name=taken)
            return i18n.t("engine.batch.unwritable")

    def _write_report(self):
        if not self.items or not self.folder:
            return None
        path = os.path.join(self.folder, f"Meshwright batch report {time.strftime('%Y-%m-%d %H%M%S')}.csv")
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                w = csv.writer(fh)
                # The report is a file, so it stays in English like every file Meshwright
                # writes; the notes are the messages the window showed, as it showed them.
                w.writerow(["File", "Result", "Saved as", "Triangles before", "Triangles after",
                            "Score before", "Score after", "Watertight after", "Seconds", "Notes"])
                for it in self.items:
                    result = {"fixed": "Fixed", "failed": "Failed", "stopped": "Stopped",
                              "waiting": "Not done", "working": "Stopped"}[it["status"]]
                    notes = "; ".join([it["message"]] * bool(it["message"]) + it["warnings"])
                    w.writerow([it["rel"], result, it["output_rel"] or "", it["before"].get("faces", ""),
                                it["after"].get("faces", ""), it["before"].get("score", ""),
                                it["after"].get("score", ""),
                                {True: "yes", False: "no"}.get(it["after"].get("watertight"), ""),
                                "" if it["seconds"] is None else it["seconds"], notes])
            return path
        except OSError as why:
            self.log(i18n.t("engine.batch.no_report", folder=self.folder, why=why), "warn")
            return None

    @staticmethod
    def _describe(o: dict) -> str:
        parts = [i18n.t("engine.batch.do.repair")]
        if o["slivers"]:
            parts.append(i18n.t("engine.batch.do.slivers"))
        if o["reduce"] == "percent":
            value = f"{o['reduce_value']:g}"
            parts.append(i18n.t("engine.batch.do.keep", percent=value if i18n.language() == "en" else value.replace(".", ",")))
        elif o["reduce"] == "faces":
            parts.append(i18n.t("engine.batch.do.reduce", faces=i18n.number(o["reduce_value"])))
        parts.append(i18n.t("engine.batch.do.quads") if o["quads"] else
                     (i18n.t("engine.batch.do.same") if o["format"] == "same"
                      else i18n.t("engine.batch.do.as", format=o["format"].upper())))
        return ", ".join(parts)


# ---------------------------------------------------------------------- on the service
class BatchServiceMixin:
    """Batch fixing on MeshService. The open model is not touched: every batch model has its own process."""

    _batch = None

    def _batch_runner(self) -> BatchRunner:
        if self._batch is None:
            self._batch = BatchRunner(log=self.log)
        return self._batch

    def batch_scan(self, folder: str) -> dict:
        """How many models a folder holds, with and without its subfolders. Changes nothing."""
        return scan(folder)

    def batch_start(self, folder: str, subfolders: bool = False, options=None) -> dict:
        """Fix every model in `folder` (and its subfolders, if asked), one after another, in the background."""
        return self._batch_runner().start(folder, subfolders, options or {})

    def batch_status(self) -> dict:
        return self._batch_runner().status()

    def batch_pause(self) -> dict:
        return self._batch_runner().pause()

    def batch_resume(self) -> dict:
        return self._batch_runner().resume()

    def batch_stop(self) -> dict:
        return self._batch_runner().stop()
