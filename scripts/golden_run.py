"""
The golden run: Make printable on many real models, and how many get to the end by themselves.

    python scripts/golden_run.py --models D:/models --out D:/scratch/golden [--limit 50]

Each model runs in a process of its own, with a time limit, so one that hangs or runs out of
memory costs one row and not the run. Models are only read. What Meshwright keeps (settings,
unpacked ZIPs, sessions) goes into a temporary folder, never into this computer's own Meshwright.
A row already in the output folder is not run again, so a stopped run carries on; --again starts over.

A model passes when nothing was left for the person to do:
    no step failed or was refused, the model is a closed solid, and the print check says it prints.
Everything else is listed with the reason, most common first: that list is what to work on next.
"""
import argparse
import collections
import concurrent.futures as cf
import ctypes
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback

ROOT = pathlib.Path(__file__).resolve().parents[1]
KINDS = (".glb", ".fbx", ".obj", ".stl", ".3mf", ".ply", ".zip")


# Memory a model is counted on to take: so much for each MB of file (a ZIP's models are about
# the size of the ZIP), and some for the program itself.
GB_PER_MB, GB_BASE = 0.07, 1.5
SPARE_GB = 4.0
_starting = threading.Lock()


def _free_gb() -> float:
    """What Windows can still promise to programs: a run out of it takes other programs down too."""
    if os.name != "nt":
        return float("inf")

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "free", "total_page", "free_page", "total_v", "free_v", "ext")]

    status = Status()
    status.length = ctypes.sizeof(Status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return min(status.free, status.free_page) / 2**30


def _wait_for_memory(model: str, patience: float) -> bool:
    need = GB_BASE + GB_PER_MB * os.path.getsize(model) / 1e6 + SPARE_GB
    until = time.monotonic() + patience
    while _free_gb() < need:
        if time.monotonic() > until:
            return False
        time.sleep(5)
    return True


def reasons(flow: dict) -> list:
    """What was left for the person, as short stable codes (never the words shown in the window)."""
    out = []
    steps = {e["id"]: e for e in flow["steps"]}
    for e in flow["steps"]:
        if e.get("status") in ("failed", "kept"):
            out.append(f"{e['id']}:{e['status']}")
        elif e.get("status") == "advice" and e["id"] != "check":
            out.append(f"{e['id']}:advice")
    if not flow["after"]["watertight"]:
        out.append("open")
    check = steps.get("check") or {}
    report = check.get("report")
    if report is None:
        out.append("check:none")
    elif not report["printable"]:
        out += [f"check:{i}" for i in report.get("issue_ids") or ["not_printable"] if i != "fragile_detail"]
    return out


def passed(row: dict) -> bool:
    """Nothing left for the person. Advice alone (a trace of thin wall, a base to look at) still prints."""
    return not row.get("error") and not [r for r in row["reasons"] if not r.endswith(":advice")]


def _used_gb() -> tuple:
    """What this process has asked Windows for: now, and the most so far."""
    if os.name != "nt":
        return 0.0, 0.0
    import psutil

    info = psutil.Process().memory_info()
    return info.pagefile / 2**30, info.peak_pagefile / 2**30


def one(job: dict) -> dict:
    """One model, in this process."""
    sys.path.insert(0, str(ROOT))
    from engine import fetch
    from engine.service import MeshService

    said = []

    def log(message, level="info"):
        now, most = _used_gb()
        said.append(f"[{level}] ({now:.1f} GB, most {most:.1f}) {message}")

    svc = MeshService(log=log, autosave=False)
    row = {"model": job["model"], "options": job["options"]}
    began = time.perf_counter()
    try:
        path = job["model"]
        if path.lower().endswith(".zip"):
            path = fetch.pick(fetch.unpack(path))
        svc.load(path)
        row["load_s"] = round(time.perf_counter() - began, 1)
        flow = svc.make_printable(**job["options"])["flow"]
        row.update(before=flow["before"], after=flow["after"], flow_s=flow["seconds"], reasons=reasons(flow),
                   steps=[{k: e.get(k) for k in ("id", "status", "detail", "report")} for e in flow["steps"]])
    except Exception as why:                                    # noqa: BLE001 - a row, not the end of the run
        row.update(error=f"{type(why).__name__}: {why}", reasons=["error"], trace=traceback.format_exc()[-3000:])
    row["seconds"] = round(time.perf_counter() - began, 1)
    row["log"] = said[-60:]
    row["peak_gb"] = round(_used_gb()[1], 1)
    return row


def run_one(model: str, out: pathlib.Path, options: dict, timeout: float) -> dict:
    key = hashlib.sha1(json.dumps([model, options], sort_keys=True).encode()).hexdigest()[:12]
    done, job = out / "rows" / f"{key}.json", out / "jobs" / f"{key}.json"
    if done.is_file():
        return json.loads(done.read_text(encoding="utf-8"))
    job.write_text(json.dumps({"model": model, "options": options, "row": str(done)}), encoding="utf-8")
    # Short, because the names inside a ZIP are long, and gone again after the model: an
    # unpacked figure is several hundred MB.
    own = tempfile.mkdtemp(prefix="mwg-")
    try:
        return _run_in(own, model, options, timeout, done, job)
    finally:
        shutil.rmtree(own, ignore_errors=True)


def _run_in(own: str, model: str, options: dict, timeout: float, done: pathlib.Path, job: pathlib.Path) -> dict:
    env = {**os.environ, "LOCALAPPDATA": own, "MESHWRIGHT_LANG": "en", "OPENBLAS_NUM_THREADS": "2",
           "PYTHONIOENCODING": "utf-8"}
    # One start at a time, each after the last has had a moment to take its memory.
    with _starting:
        if not _wait_for_memory(model, patience=timeout):
            # Not kept as a row: it says something about the computer, not about the model.
            return {"model": model, "options": options, "error": "not enough free memory", "reasons": ["no_memory"],
                    "seconds": 0.0}
        child = subprocess.Popen([sys.executable, __file__, "--job", str(job)], env=env, cwd=ROOT,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                 errors="replace")
        time.sleep(min(20.0, os.path.getsize(model) / 8e6))
    began = time.perf_counter()
    try:
        _, stderr = child.communicate(timeout=timeout)
        if done.is_file():
            return json.loads(done.read_text(encoding="utf-8"))
        why, code = f"stopped with exit code {child.returncode}: {stderr[-300:]}", "crash"
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate()
        why, code = f"still running after {timeout:.0f} s", "timeout"
    row = {"model": model, "options": options, "error": why, "reasons": [code],
           "seconds": round(time.perf_counter() - began, 1)}
    done.write_text(json.dumps(row), encoding="utf-8")
    return row


def report(rows: list) -> str:
    waiting = [r for r in rows if r["reasons"] == ["no_memory"]]
    rows = [r for r in rows if r["reasons"] != ["no_memory"]]
    good = [r for r in rows if passed(r)]
    lines = [f"{len(good)} of {len(rows)} models got to the end by themselves "
             f"({100 * len(good) / max(len(rows), 1):.0f}%).", ""]
    for r in sorted(rows, key=lambda r: (passed(r), r["model"])):
        faces = (r.get("before") or {}).get("faces") or 0
        lines.append(f"{'pass' if passed(r) else 'FAIL'}  {r['seconds']:7.0f} s  {faces / 1e6:5.2f}M  "
                     f"{pathlib.Path(r['model']).name[:52]:52}  {', '.join(r['reasons'])}")
    count = collections.Counter(x for r in rows for x in r["reasons"])
    lines += ["", "Left for the person, most common first:"] + [f"  {n:3}  {what}" for what, n in count.most_common()]
    if waiting:
        lines += ["", f"Not run, for want of free memory (run again to do them): {len(waiting)}"]
        lines += [f"  {pathlib.Path(r['model']).name}" for r in waiting]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", help=argparse.SUPPRESS)
    ap.add_argument("--models", nargs="+", help="folders and files; or a .txt with one path a line")
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=3, help="at once, as far as the free memory goes")
    ap.add_argument("--timeout", type=float, default=1200)
    ap.add_argument("--printer", default="bambu lab|a1 mini")
    ap.add_argument("--longest", type=float, default=150.0, help="longest side in mm; 0 keeps the file's size")
    ap.add_argument("--again", action="store_true", help="run every model again, also those already done")
    args = ap.parse_args(argv)
    if args.job:
        job = json.loads(pathlib.Path(args.job).read_text(encoding="utf-8"))
        text = json.dumps(one(job), default=str)
        pathlib.Path(job["row"]).write_text(text, encoding="utf-8")
        return 0
    if not args.models or not args.out:
        ap.error("--models and --out are needed")
    models = []
    for given in map(pathlib.Path, args.models):
        if given.is_dir():
            models += sorted(str(p) for p in given.rglob("*") if p.suffix.lower() in KINDS)
        elif given.suffix.lower() == ".txt":
            models += [line.strip() for line in given.read_text(encoding="utf-8").splitlines() if line.strip()]
        else:
            models.append(str(given))
    models = models[:args.limit] if args.limit else models
    options = {"printer_id": args.printer, "longest_mm": args.longest, "fix_scale": True}
    for sub in ("rows", "jobs"):
        (args.out / sub).mkdir(parents=True, exist_ok=True)
    if args.again:
        for old in (args.out / "rows").glob("*.json"):
            old.unlink()
    rows = []
    began = time.perf_counter()
    with cf.ThreadPoolExecutor(max(args.workers, 1)) as pool:
        for ahead in cf.as_completed([pool.submit(run_one, m, args.out, options, args.timeout) for m in models]):
            r = ahead.result()
            rows.append(r)
            print(f"{len(rows)}/{len(models)}  {'pass' if passed(r) else 'FAIL'}  {r['seconds']:.0f} s  "
                  f"{pathlib.Path(r['model']).name}  {', '.join(r['reasons'])}", flush=True)
    text = report(rows) + f"\n\n{time.perf_counter() - began:.0f} s, {args.workers} at a time, {args.printer}, " \
                          f"longest side {args.longest:g} mm\n"
    (args.out / "report.txt").write_text(text, encoding="utf-8")
    print("\n" + text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
