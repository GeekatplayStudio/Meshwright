"""
Out-of-process batch job: fix one model and save it — Geekatplay Studio

Batch fixing runs every model in a process of its own, for three reasons. Stop can
end it at once (a repair on millions of faces runs for minutes and has no place to
stop halfway); Pause can suspend it mid-step; and the memory a big model took is
handed back to Windows before the next one opens. The window's own model is never
touched.

    python _batch_worker.py <job.json> <result.json>

job.json:    {"path", "out_dir", "out_name", "format", "options", "progress"}
result.json: {"success", "error", "output", "files", "before", "after", "warnings", "log"}

The model is saved into out_dir (a temporary folder); the parent moves the finished
files beside the original, so a stopped job never leaves half a file there.
"""
import contextlib
import json
import os
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _write(path: str, data: dict, tries: int = 1) -> None:
    """Write `data` as JSON, whole or not at all. On Windows the replace is refused while
    another process has the file open (the window reading the progress, a virus
    scanner), so `tries` > 1 tries again for a moment."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    for attempt in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(0.05)


def summary(analysis: dict | None) -> dict:
    if not analysis:
        return {}
    stats = analysis.get("stats", {})
    issues = analysis.get("issues", [])
    return {"faces": stats.get("face_count"), "score": analysis.get("score"),
            "verdict": analysis.get("verdict"), "watertight": stats.get("is_watertight"),
            "critical": sum(1 for i in issues if i.get("severity") == "critical")}


def run(job: dict) -> dict:
    """Do the job; returns the result. Raises only on faults outside the engine's own errors."""
    from engine.service import MeshService, ServiceError
    from engine.validation import ValidationError

    opts = job.get("options", {})
    log_lines, warnings = [], []
    progress_path = job.get("progress")

    def step(label):
        # The step shown is a courtesy: never a reason to fail the model (the window may
        # be reading the file at that very moment).
        if progress_path:
            with contextlib.suppress(OSError):
                _write(progress_path, {"step": label, "since": time.time()})

    def note(message, level="info"):
        log_lines.append(f"[{level}] {message}")
        if level == "warn" and len(warnings) < 8 and not message.startswith("State #"):
            # Said at export for a model nobody repaired; here Repair has already run.
            warnings.append(message.replace("Run Repair before exporting.",
                                            "Repair could not close every gap; open it on its own to look."))

    svc = MeshService(log=note, autosave=False)
    svc.remember_saves = False       # a batch's copies stay out of the Open dialog's history
    result = {"success": False, "warnings": warnings, "log": log_lines}
    try:
        step("Opening")
        opened = svc.load(job["path"])
        result["before"] = summary(opened.get("analysis"))
        if not len(svc._require().mesh.faces):
            raise ServiceError("The file contains no triangles, so there is nothing to fix. "
                               "Open it in the program that made it and export it again.")
        textures = opened.get("textures") or {}
        textured = bool(opened.get("has_uv")) and bool(textures.get("has_textures"))

        step("Repairing")
        fixed = svc.repair(strict_watertight=bool(opts.get("strict_watertight", True)), force=False)
        if fixed.get("rejected"):
            warnings.append(f"Repair was not applied: it would have made the model worse "
                            f"({fixed.get('reason', 'measured worse')}).")

        if opts.get("slivers", True):
            step("Fixing small triangles")
            thin = svc.fix_slivers(1.0, force=False)
            if thin.get("rejected"):
                warnings.append("Small triangles were left: fixing them would have made the model worse.")

        reduce, value = opts.get("reduce", "none"), opts.get("reduce_value")
        if reduce in ("percent", "faces"):
            step("Reducing")
            faces_now = len(svc._require().mesh.faces)
            try:
                if reduce == "percent":
                    done = svc.simplify(float(value) / 100.0, force=False, rebake=textured)
                elif int(value) >= faces_now:
                    done = {"success": True}
                    warnings.append(f"Already {faces_now:,} triangles, no more than the {int(value):,} asked for: not reduced.")
                else:
                    method = "quadriflow" if opts.get("quads") else "quadric"
                    done = svc.retopo(int(value), method=method, rebake=textured)
                if done.get("rejected"):
                    warnings.append("Reduction was not applied: it would have made the model worse.")
            except ServiceError as why:
                warnings.append(f"Not reduced: {why}")

        step("Saving")
        target = os.path.join(job["out_dir"], job["out_name"])
        saved = svc.export_model(target, job["format"])
        result["output"] = target
        result["export"] = {k: v for k, v in (saved.get("result") or {}).items()
                            if isinstance(v, (int, float, str, bool)) or v is None}
        result["after"] = summary(svc._require().analysis)
        result["success"] = True
    except (ServiceError, ValidationError) as why:
        result["error"] = str(why)
    except Exception as why:                              # noqa: BLE001 - a plain answer, never a traceback
        result["error"] = (f"Meshwright hit an unexpected problem with this model ({type(why).__name__}). "
                           "Open it on its own to see what is wrong with it.")
        log_lines.append(f"[error] {type(why).__name__}: {why}")
    finally:
        with contextlib.suppress(Exception):              # the result matters more
            svc.close()
    result["files"] = sorted(n for n in os.listdir(job["out_dir"])
                             if not n.startswith("progress.json")) if os.path.isdir(job["out_dir"]) else []
    result["log"] = log_lines[-40:]
    return result


def main(job_path: str, out_path: str) -> int:
    with open(job_path, encoding="utf-8") as fh:
        job = json.load(fh)
    _write(out_path, run(job), tries=40)          # up to about 2 s
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main(sys.argv[1], sys.argv[2])
    except BaseException as exc:                      # noqa: BLE001 - report anything, then leave
        os.write(2, f"{type(exc).__name__}: {exc}\n".encode("utf-8", "replace"))
    os._exit(code)
