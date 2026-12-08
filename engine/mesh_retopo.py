"""
Smart retopology and aggressive reduction.

Three strategies, all targeting an absolute face count:

  quadriflow  — QuadriFlow (BSD-3; the remesher inside Blender) rebuilds the
                surface as a clean, evenly sized all-quad mesh aligned to the
                shape's curvature. Output is triangulated for STL. Best for
                organic / scanned / sculpted models and true "low-poly" looks.
  isotropic   — MeshLab isotropic explicit remeshing to uniform triangles of a
                computed edge length, then quadric collapse to the exact target.
                Best when QuadriFlow is unavailable or the mesh is very noisy.
  quadric     — MeshLab topology-preserving quadric edge collapse with quality
                and boundary constraints. Sharpest, keeps hard edges best.

`deviation()` measures how far the result strays from the source, and how much of
the source it lost, so the user (and the safety log) can judge the trade-off.
"""
import importlib.util
import os
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

import numpy as np
import trimesh
from scipy.spatial import cKDTree

# Found, not imported: QuadriFlow runs in a helper process, and importing it here would
# load its native library into the window for nothing. The import used to sit in this
# `try`; when it was taken out the flag was left True, so a copy without pyQuadriFlow
# started a helper per piece that failed at once, and the log blamed the mesh.
try:
    HAS_QUADRIFLOW = importlib.util.find_spec("pyQuadriFlow") is not None
except (ImportError, ValueError):
    HAS_QUADRIFLOW = False

try:
    import pymeshlab as ml
    HAS_PYMESHLAB = True
except ImportError:
    HAS_PYMESHLAB = False

try:
    import pymeshfix
    HAS_MESHFIX = True
except ImportError:
    HAS_MESHFIX = False

try:
    import fast_simplification as fastsim
    HAS_FAST_SIMPLIFY = True
except ImportError:
    HAS_FAST_SIMPLIFY = False

from engine.indexing import unique_rows
from engine.weld import _closest_on_triangles
from engine.runtime import subprocess_flags, worker_argv

_QUADRIFLOW_WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_quadriflow_worker.py")

# QuadriFlow's running time cannot be predicted from the input. Measured on one
# model, from the same source at different decimation levels: 2 seconds at 20,000
# faces, over four minutes at 32,000 and at 72,000, then 7.5 seconds at 189,000. Its
# field optimiser either converges quickly or does not converge at all.
#
# So it gets two minutes. Past that the isotropic and quadric engines produce a good
# result in seconds, and a result now beats a maybe-result in ten minutes.
QUADRIFLOW_TIMEOUT_S = 120

# How many quad layouts are tried per piece, side by side. The seed decides where
# QuadriFlow starts its field, and it matters far more than it should: one model, one
# target, five seeds, and the detail lost ran from 8.9% to 24.5% of its size. Three at
# once, keeping the closest, roughly halves the loss on hard models, and when one seed
# does not converge another usually has.
QUADRIFLOW_SEEDS = 3
# Once one layout is in, the others get this long to catch up (at least the floor,
# else twice what the first one took) before they are stopped.
SEED_GRACE_MIN_S = 15.0
SEED_GRACE_FACTOR = 2.0


# What one helper holds at its peak, per face it is given: measured at about 800 MB for
# a 200,000-face piece (the most it is ever given, after pre-decimation).
HELPER_BYTES_PER_FACE = 4_000


def _available_memory() -> int | None:
    try:
        import psutil
        return int(psutil.virtual_memory().available)
    except Exception:
        return None


def _seed_count(faces: int = 0, target: int = 0) -> int:
    """
    How many layouts to build at once for a piece of `faces` triangles.

    Leave a core for the window (three helpers on a two-core machine would stall it),
    and do not let the helpers between them take more than half the memory that is
    free: three at once on a dense piece is 2.4 GB.
    """
    count = max(1, min(QUADRIFLOW_SEEDS, (os.cpu_count() or 2) - 1))
    free = _available_memory()
    if faces and free:
        given = min(faces, max(PRE_DECIMATE_TO, target * 4)) if faces > PRE_DECIMATE_ABOVE else faces
        count = max(1, min(count, int(free * 0.5 // max(given * HELPER_BYTES_PER_FACE, 1))))
    return count


def _stop_helper(proc) -> None:
    try:
        proc.kill()
        proc.wait(timeout=10)
    except Exception:
        pass


_helper_job = None
_helper_job_lock = threading.Lock()


def _end_with_meshwright(proc) -> None:
    """
    Put a helper in a Windows job that is closed when this process ends, however it ends.

    Only this process ever stops a helper. If it is ended from outside - Task Manager,
    stop.bat, a crash - a helper whose quad field never converges kept a processor core
    and up to 800 MB until the next restart. A job with "kill on close" is closed by
    Windows itself when the last handle to it goes, which is when Meshwright does.
    """
    global _helper_job
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        with _helper_job_lock:
            if _helper_job is None:
                class Basic(ctypes.Structure):
                    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                                ("SchedulingClass", wintypes.DWORD)]

                class Extended(ctypes.Structure):
                    _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6),
                                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

                handle = kernel.CreateJobObjectW(None, None)
                limits = Extended()
                limits.Basic.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                if handle and kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                    _helper_job = handle                  # kept open for as long as this process lives
        if _helper_job is not None:
            kernel.AssignProcessToJobObject(_helper_job, int(proc._handle))
    except Exception:
        pass                                              # the helper still runs; it is only not tied


def _run_quadriflow(mesh: trimesh.Trimesh, quads: int, seed: int, sharp: bool, adaptive: bool, log,
                    stop: threading.Event | None = None):
    """
    Build the quad field in a child process.

    QuadriFlow can abort inside Eigen on a mesh it dislikes rather than raising, and
    in-process that ends the application. Out of process it is a return code, and the
    caller falls through to the next engine like any other failure.

    `stop`, when set, ends the helper early and quietly: another seed already won.
    """
    work = tempfile.mkdtemp(prefix="meshwright-qf-")
    in_path = os.path.join(work, "in.npz")
    out_path = os.path.join(work, "out.npz")
    err_path = os.path.join(work, "err.txt")
    try:
        np.savez(in_path,
                 vertices=np.asarray(mesh.vertices, dtype=np.float64),
                 faces=np.asarray(mesh.faces, dtype=np.int64),
                 params=np.asarray([quads, seed, int(bool(sharp)), int(bool(adaptive))], dtype=np.int64))
        # stderr to a file, not a pipe: nobody reads a pipe while the helper runs, and a
        # chatty helper would fill it and wait forever.
        with open(err_path, "wb") as err:
            try:
                proc = subprocess.Popen(worker_argv("quadriflow", _QUADRIFLOW_WORKER, in_path, out_path),
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                        **subprocess_flags())
            except (OSError, ValueError) as exc:
                log(f"Could not start the retopology worker ({exc}); using another engine", "warn")
                return None
            _end_with_meshwright(proc)
            started = time.monotonic()
            while True:
                try:
                    returncode = proc.wait(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if stop is not None and stop.is_set():
                    _stop_helper(proc)
                    return None
                if time.monotonic() - started > QUADRIFLOW_TIMEOUT_S:
                    _stop_helper(proc)
                    log(f"Smart retopology did not converge on a {len(mesh.faces):,}-face piece within "
                        f"{QUADRIFLOW_TIMEOUT_S // 60} minutes — that happens, and waiting longer rarely "
                        "helps. Using uniform remeshing for this piece instead.", "warn")
                    return None

        if returncode != 0 or not os.path.exists(out_path):
            try:
                with open(err_path, "rb") as handle:
                    detail = handle.read().decode("utf-8", "replace").strip().splitlines()
            except OSError:
                detail = []
            reason = detail[-1].strip() if detail and detail[-1].strip() else "the quad field collapsed"
            log(f"Smart retopology could not handle a {len(mesh.faces):,}-face piece "
                f"({reason[:110]}); using uniform remeshing for it instead", "warn")
            return None

        # Closed before the clean-up below: an .npz read lazily keeps its file open, and
        # Windows will not delete an open file, which left a folder in %TEMP% per run.
        with np.load(out_path, allow_pickle=False) as data:
            return np.asarray(data["vertices"], dtype=float), np.asarray(data["faces"])
    finally:
        for path in (in_path, out_path, err_path):
            try:
                os.remove(path)
            except OSError:
                pass
        try:
            os.rmdir(work)
        except OSError:
            pass


# The reduction methods that run only in MeshLab, and the label each has in the interface.
NEEDS_MESHLAB = {"isotropic": "Uniform", "quadric": "Decimate"}


def missing_engine_message(method: str) -> str | None:
    """
    Why `method` cannot run in this copy of Meshwright, or None when it can.

    PyMeshLab is optional: the installer carries on if it will not install, and the
    "lite" edition leaves it out on purpose. Without this a person who picked Decimate
    was told only "Retopology made no change" — true, and no help at all.
    """
    if method in NEEDS_MESHLAB and not HAS_PYMESHLAB:
        instead = (" Smart retopology (quadriflow) works without it — choose that instead." if HAS_QUADRIFLOW
                   else " Install Meshwright with the full installer (Meshwright-Setup) to get it.")
        return (f"{NEEDS_MESHLAB[method]} ('{method}') needs MeshLab (PyMeshLab), which is not part of "
                f"this copy of Meshwright.{instead}")
    if method == "quadriflow" and not HAS_QUADRIFLOW and not HAS_PYMESHLAB:
        # Without QuadriFlow the piece would fall through to the MeshLab engines, and
        # without those too every piece came back unchanged: "Retopology made no change".
        return ("Smart retopology needs QuadriFlow (pyQuadriFlow), and the engines it falls back to need "
                "MeshLab (PyMeshLab). Neither is part of this copy of Meshwright. Install Meshwright with "
                "the full installer (Meshwright-Setup) to get them.")
    return None


def _safe_log(log):
    """A failing logger must never abort a mesh operation."""
    inner = log or (lambda m, level="info": None)

    def safe(message, level="info"):
        try:
            inner(message, level)
        except Exception:
            pass
    return safe


# Above this share of the model's size missing from the result, the person is told that
# detail was lost: the same line the guide draws ("above ~5% you are losing detail").
LOST_DETAIL_PCT = 5.0


# The surface is searched through this many times more points than are measured, and
# the nearest few of them have their faces measured exactly.
DEVIATION_CLOUD = 10
DEVIATION_NEAR = 4


def _cloud(mesh: trimesh.Trimesh, count: int, seed: int):
    """Points scattered on `mesh`, then its own corners; and a face each one lies on."""
    points, face = trimesh.sample.sample_surface(mesh, count, seed=seed)
    faces = np.asarray(mesh.faces)
    owner = np.full(len(mesh.vertices), -1, np.int64)
    owner[faces.ravel()] = np.repeat(np.arange(len(faces)), 3)
    used = owner >= 0
    return (np.concatenate([points, np.asarray(mesh.vertices, dtype=float)[used]]),
            np.concatenate([face, owner[used]]))


def _to_surface(points, mesh: trimesh.Trimesh, cloud, cloud_face):
    """
    Distance from each point to the surface of `mesh`: to the faces under the nearest
    few points of its cloud, measured exactly. Never more than the distance to the
    nearest cloud point, which is all that used to be measured.
    """
    k = int(min(DEVIATION_NEAR, len(cloud)))
    _, near = cKDTree(cloud).query(points, k=k, workers=-1)
    near = np.asarray(near).reshape(len(points), k)
    tris = np.asarray(mesh.vertices, dtype=float)[np.asarray(mesh.faces)[cloud_face[near.ravel()]]]
    p = np.repeat(points, k, axis=0)
    q, _ = _closest_on_triangles(p, tris[:, 0], tris[:, 1], tris[:, 2])
    return np.linalg.norm(p - q, axis=1).reshape(len(points), k).min(axis=1)


def deviation(source: trimesh.Trimesh, result: trimesh.Trimesh, samples: int = 40000) -> dict:
    """
    How far apart the two surfaces are, measured both ways, in mm.

    One way is not enough. Result→source asks whether the new surface strays from the
    old one, and a low-poly shell that shrink-wraps the body scores well on it even when
    the fingers and claws have melted away: nothing of the result is far from the
    source, but much of the source is far from the result. The one-way figure could
    read well under the 5% the guide calls safe while whole fingers were gone. So the
    headline figures are the worse of the two:

      max_mm, mean_mm, relative_pct   — the worse direction
      strayed_pct                     — result → source: new surface where there was none
      lost_pct, lost_max_mm           — source → result: original surface now missing

    Sampling is seeded, so the same two meshes always give the same figures (the best
    of several quad layouts is chosen on this number, and a coin toss must not decide).

    Each distance is from a point to the other *surface*, not to the nearest of the
    points scattered on it. Point to point, a surface compared with itself read 1.6% of
    its size off (2.5% for a heat sink, all fins) where the answer is nought - above the
    2% the window calls good - and three quad layouts that really differed by half as
    much again were told apart by which points happened to fall where.
    """
    if len(source.faces) == 0 or len(result.faces) == 0:
        return {"max_mm": 0.0, "mean_mm": 0.0, "relative_pct": 0.0,
                "strayed_pct": 0.0, "lost_pct": 0.0, "lost_max_mm": 0.0}
    src, src_face = _cloud(source, samples * DEVIATION_CLOUD, 1)
    res, res_face = _cloud(result, samples * DEVIATION_CLOUD, 2)
    strayed = _to_surface(res[:samples], source, src, src_face)
    lost = _to_surface(src[:samples], result, res, res_face)
    size = float(max(source.extents)) or 1.0
    worst = max(float(strayed.max()), float(lost.max()))
    return {"max_mm": round(worst, 4),
            "mean_mm": round(max(float(strayed.mean()), float(lost.mean())), 4),
            "relative_pct": round(100.0 * worst / size, 3),
            "strayed_pct": round(100.0 * float(strayed.max()) / size, 3),
            "lost_pct": round(100.0 * float(lost.max()) / size, 3),
            "lost_max_mm": round(float(lost.max()), 4)}


def _triangulate_quads(v: np.ndarray, quads: np.ndarray) -> trimesh.Trimesh:
    """Split each quad along its shorter diagonal."""
    q = np.asarray(quads)
    d02 = np.linalg.norm(v[q[:, 0]] - v[q[:, 2]], axis=1)
    d13 = np.linalg.norm(v[q[:, 1]] - v[q[:, 3]], axis=1)
    use02 = d02 <= d13
    t1 = np.where(use02[:, None], q[:, [0, 1, 2]], q[:, [0, 1, 3]])
    t2 = np.where(use02[:, None], q[:, [0, 2, 3]], q[:, [1, 2, 3]])
    return trimesh.Trimesh(vertices=v, faces=np.vstack([t1, t2]), process=True)


def _closed_copy(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """QuadriFlow needs a manifold surface; close holes first if we can."""
    if mesh.is_watertight:
        return mesh
    fixed = _meshfix(mesh)
    return fixed if fixed is not None else mesh


def _is_manifold(mesh: trimesh.Trimesh) -> bool:
    """What QuadriFlow needs: one closed surface, no open or shared-by-three edges."""
    if len(mesh.faces) == 0:
        return False
    _, _, counts = unique_rows(mesh.edges_sorted)
    if int((counts == 1).sum()) or int((counts > 2).sum()):
        return False
    try:
        return int(mesh.body_count) == 1
    except Exception:
        return True


def _pre_decimate(mesh: trimesh.Trimesh, target_faces: int, log) -> trimesh.Trimesh:
    """
    Bring a dense piece down to something QuadriFlow can build a field on.

    QuadriFlow refuses anything that is not a closed manifold, which is why this used
    to go straight to MeshLab's topology-preserving collapse — correct, and painfully
    slow: 73 seconds to take five million faces down to two hundred thousand.

    Deciding it in two steps is both quicker and better. fast-simplification does the
    bulk in about five seconds but tears the surface (640 non-manifold edges and six
    separate bodies, from a watertight source), and MeshFix sews that back up in
    eleven while keeping 96% of the triangles. Measured end to end against the same
    model: 27 seconds instead of 82, and the finished retopology deviated 4.95% from
    the original rather than 9.68%.

    MeshLab is still here for the case where that chain does not produce a manifold.
    """
    if len(mesh.faces) <= target_faces:
        return mesh

    if HAS_FAST_SIMPLIFY:
        try:
            # At a working size, for the reason given in mesh_reducer._working_frame.
            from engine.mesh_reducer import _working_frame
            centre, factor = _working_frame(mesh.vertices)
            verts = np.ascontiguousarray((mesh.vertices - centre) * factor, dtype=np.float32)
            faces = np.ascontiguousarray(mesh.faces, dtype=np.int32)
            reduced_v, reduced_f = fastsim.simplify(
                verts, faces, target_reduction=1.0 - target_faces / len(faces))
            reduced_v = np.asarray(reduced_v, dtype=np.float64) / factor + centre
            fast = trimesh.Trimesh(reduced_v, reduced_f, process=False)

            if _is_manifold(fast):
                log(f"Pre-decimated {len(mesh.faces):,} → {len(fast.faces):,} faces for the quad field")
                return fast

            repaired = _closed_copy(fast)
            # MeshFix trims what it cannot sew; a big loss means the decimation left
            # too little to work with, and MeshLab's slower pass is the better answer.
            if _is_manifold(repaired) and len(repaired.faces) >= 0.8 * len(fast.faces):
                log(f"Pre-decimated {len(mesh.faces):,} → {len(repaired.faces):,} faces "
                    "and sewed the surface closed for the quad field")
                return repaired
            log("The quick pre-decimation tore the surface; falling back to the slower one", "warn")
        except Exception as e:
            log(f"Quick pre-decimation failed ({e}); falling back to the slower one", "warn")

    slow = _quadric(mesh, target_faces)
    if slow is not None and len(slow.faces) > 0:
        log(f"Pre-decimated {len(mesh.faces):,} → {len(slow.faces):,} faces for the quad field")
        return slow
    return mesh


def _quadriflow_layouts(mesh: trimesh.Trimesh, target_faces: int, preserve_sharp: bool, adaptive: bool,
                        seeds: list, log=None) -> list:
    """
    Quad layouts for one piece, one per seed, built side by side: [(seed, mesh), ...].

    Every helper works from the same prepared copy. When the first finishes the rest get
    a grace period, then are stopped, so a seed that will never converge cannot hold the
    piece for the whole two minutes. Failures are reported only when every seed failed.
    """
    log = log or (lambda m, level="info": None)
    src = _closed_copy(mesh)
    if len(src.faces) > PRE_DECIMATE_ABOVE:
        pre = _pre_decimate(src, max(PRE_DECIMATE_TO, target_faces * 4), log)
        if pre is not None and len(pre.faces) > target_faces:
            src = pre
    quads = max(20, int(target_faces // 2))     # each quad becomes 2 triangles
    seeds = [int(s) for s in seeds] or [0]

    def mesh_of(result):
        if result is None:
            return None
        v, f = result
        if len(v) == 0 or len(f) == 0:
            return None
        out = _triangulate_quads(v, f)
        out.fix_normals()
        return out

    if len(seeds) == 1:
        built = mesh_of(_run_quadriflow(src, quads, seeds[0], preserve_sharp, adaptive, log))
        return [(seeds[0], built)] if built is not None else []

    stop = threading.Event()
    heard = {s: [] for s in seeds}
    found = []
    with ThreadPoolExecutor(max_workers=len(seeds), thread_name_prefix="quadriflow") as pool:
        jobs = {pool.submit(_run_quadriflow, src, quads, s, preserve_sharp, adaptive,
                            lambda m, level="info", s=s: heard[s].append((m, level)), stop): s
                for s in seeds}
        started = time.monotonic()
        pending = set(jobs)
        grace_until = None
        while pending:
            left = None if grace_until is None else max(0.0, grace_until - time.monotonic())
            done, pending = wait(pending, timeout=left, return_when=FIRST_COMPLETED)
            for job in done:
                try:
                    built = mesh_of(job.result())
                except Exception as exc:          # a helper that could not even be prepared
                    heard[jobs[job]].append((f"Smart retopology failed ({exc})", "warn"))
                    built = None
                if built is not None:
                    found.append((jobs[job], built))
                    if grace_until is None:
                        took = time.monotonic() - started
                        grace_until = time.monotonic() + max(SEED_GRACE_MIN_S, SEED_GRACE_FACTOR * took)
            if pending and grace_until is not None and time.monotonic() >= grace_until:
                stop.set()                        # each helper notices within a quarter second
                for job in pending:
                    try:
                        built = mesh_of(job.result())
                    except Exception:
                        built = None
                    if built is not None:         # it finished just as it was told to stop
                        found.append((jobs[job], built))
                pending = set()
    if not found:
        for message, level in heard[seeds[0]][-1:]:
            log(message, level)
    found.sort(key=lambda item: item[0])
    return found


def _best_quadriflow(part: trimesh.Trimesh, target_faces: int, preserve_sharp: bool, adaptive: bool,
                     seeds: list, piece: int, log) -> trimesh.Trimesh | None:
    """The finished layout closest to the original, measured both ways; None if none survived."""
    scored = []
    for seed, built in _quadriflow_layouts(part, target_faces, preserve_sharp, adaptive, seeds, log):
        notes = []
        done = _finalize(part, built, lambda m, level="info": notes.append((m, level)))
        if done is None or len(done.faces) == 0:
            continue
        scored.append((deviation(part, done)["relative_pct"], seed, done, notes))
    if not scored:
        return None
    scored.sort(key=lambda item: (item[0], item[1]))
    best_pct, _, best, notes = scored[0]
    for message, level in notes:
        log(message, level)
    if len(scored) > 1:
        others = ", ".join(f"{pct:g}%" for pct, *_ in scored[1:])
        log(f"Smart retopology tried {len(scored)} quad layouts for piece {piece} and kept the closest "
            f"to the original ({best_pct:g}% of its size off, against {others})")
    return best


def _isotropic_then_collapse(mesh: trimesh.Trimesh, target_faces: int) -> trimesh.Trimesh | None:
    if not HAS_PYMESHLAB:
        return None
    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(vertex_matrix=np.asarray(mesh.vertices, dtype=np.float64),
                        face_matrix=np.asarray(mesh.faces, dtype=np.int32)))
    # uniform triangles: area ≈ (√3/4)·L²  →  L = sqrt(4A / (√3 · n))
    area = float(mesh.area)
    edge = float(np.sqrt(4.0 * area / (np.sqrt(3.0) * max(target_faces, 4))))
    ms.meshing_isotropic_explicit_remeshing(targetlen=ml.PureValue(edge), iterations=6, adaptive=False)
    if ms.current_mesh().face_number() > target_faces * 1.05:
        ms.meshing_decimation_quadric_edge_collapse(targetfacenum=int(target_faces), preservenormal=True,
                                                    preservetopology=True, preserveboundary=True, planarquadric=True)
    cur = ms.current_mesh()
    out = trimesh.Trimesh(cur.vertex_matrix(), cur.face_matrix(), process=True)
    out.fix_normals()
    return out if len(out.faces) else None


def _quadric(mesh: trimesh.Trimesh, target_faces: int) -> trimesh.Trimesh | None:
    if not HAS_PYMESHLAB:
        return None
    ms = ml.MeshSet()
    ms.add_mesh(ml.Mesh(vertex_matrix=np.asarray(mesh.vertices, dtype=np.float64),
                        face_matrix=np.asarray(mesh.faces, dtype=np.int32)))
    ms.meshing_decimation_quadric_edge_collapse(targetfacenum=int(target_faces), preservenormal=True,
                                                preservetopology=True, preserveboundary=True,
                                                planarquadric=True, qualitythr=0.5, optimalplacement=True)
    cur = ms.current_mesh()
    out = trimesh.Trimesh(cur.vertex_matrix(), cur.face_matrix(), process=True)
    out.fix_normals()
    return out if len(out.faces) else None


# QuadriFlow needs a reasonably dense, closed piece to produce a clean field.
# Small pieces are decimated instead — retopology of a 200-triangle gem only makes holes.
MIN_QUADRIFLOW_INPUT = 4000
MIN_QUADRIFLOW_TARGET = 400
# QuadriFlow does not need millions of input faces to build its field; feeding it a
# pre-decimated copy is much faster and no less accurate.
PRE_DECIMATE_ABOVE = 250000
PRE_DECIMATE_TO = 200000


def _meshfix(mesh: trimesh.Trimesh) -> trimesh.Trimesh | None:
    if not HAS_MESHFIX:
        return None
    try:
        mf = pymeshfix.MeshFix(np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.int32))
        mf.repair(joincomp=False, remove_smallest_components=False)
        out = trimesh.Trimesh(mf.points, mf.faces, process=True)
        return out if len(out.faces) else None
    except Exception:
        return None


def _finalize(source: trimesh.Trimesh, cand: trimesh.Trimesh, log) -> trimesh.Trimesh | None:
    """
    Clean a retopology result and make sure it is no worse than the source.
    Remeshers can leave holes and non-manifold edges on topologically complex
    shapes; MeshFix closes those. A candidate that still cannot match a
    watertight source is rejected so the caller can try another engine.
    """
    out = _cleanup(cand)
    if not source.is_watertight:
        return out
    if out.is_watertight and out.body_count == 1:
        return out
    fixed = _meshfix(out)
    if fixed is not None:
        fixed = _cleanup(fixed)
        if fixed.is_watertight:
            log("Retopology left open edges; repaired with MeshFix")
            return fixed
    return None


def _cleanup(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Remove the small defects retopology can leave behind, without changing the shape."""
    m = mesh.copy()
    m.merge_vertices()
    m.update_faces(m.nondegenerate_faces())
    m.update_faces(m.unique_faces())
    m.remove_unreferenced_vertices()
    try:
        trimesh.repair.fill_holes(m)
    except Exception:
        pass
    trimesh.repair.fix_winding(m)
    m.fix_normals()
    return m


def retopologize(mesh: trimesh.Trimesh, target_faces: int, method: str = "quadriflow",
                 preserve_sharp: bool = True, adaptive: bool = True, seed: int = 0, log=None):
    """
    Returns (mesh, info). Works per connected shell so multi-part models keep their parts.
    Falls back quadriflow → isotropic → quadric when an engine is unavailable or fails.
    """
    log = _safe_log(log)
    target_faces = int(max(20, target_faces))
    initial = len(mesh.faces)
    if initial <= target_faces:
        return mesh.copy(), {"method_used": "none", "initial_faces": initial, "final_faces": initial,
                             "reason": "Already at or below the target face count."}

    parts = mesh.split(only_watertight=False) if mesh.body_count > 1 else [mesh]
    parts = [p for p in parts if len(p.faces) > 0]
    total = sum(len(p.faces) for p in parts)
    results, used = [], set()
    small = 0
    if method == "quadriflow" and not HAS_QUADRIFLOW:
        log("Smart retopology needs QuadriFlow (pyQuadriFlow), which is not part of this copy of "
            "Meshwright; using uniform remeshing instead. The full installer (Meshwright-Setup) includes it.",
            "warn")
    for i, part in enumerate(parts):
        share = max(20, int(round(target_faces * len(part.faces) / total)))
        if len(part.faces) <= share:
            results.append(part.copy())
            continue
        out = None
        order = {"quadriflow": ["quadriflow", "isotropic", "quadric"],
                 "isotropic": ["isotropic", "quadric"],
                 "quadric": ["quadric"]}.get(method, ["quadriflow", "isotropic", "quadric"])
        # Small pieces: skip QuadriFlow, it cannot build a clean field on them.
        if order[0] == "quadriflow" and (len(part.faces) < MIN_QUADRIFLOW_INPUT or share < MIN_QUADRIFLOW_TARGET):
            order = ["quadric", "isotropic"]
            small += 1
        if not HAS_QUADRIFLOW:                    # said once above, not once per piece
            order = [m for m in order if m != "quadriflow"]
        for m in order:
            try:
                if m == "quadriflow":
                    # Already finished and checked: the best layout is chosen on the finished mesh.
                    first = seed + i * QUADRIFLOW_SEEDS
                    count = _seed_count(len(part.faces), share)
                    out = (_best_quadriflow(part, share, preserve_sharp, adaptive,
                                            list(range(first, first + count)), i + 1, log)
                           if HAS_QUADRIFLOW else None)
                elif m == "isotropic":
                    out = _isotropic_then_collapse(part, share)
                elif m == "quadric":
                    out = _quadric(part, share)
                if m != "quadriflow" and out is not None and len(out.faces) > 0:
                    out = _finalize(part, out, log)
                if out is not None and len(out.faces) > 0:
                    used.add(m)
                    break
                if m != order[-1]:
                    log(f"{m} could not match the source quality on piece {i + 1}; trying {order[order.index(m) + 1]}", "warn")
            except Exception as e:
                log(f"{m} failed on piece {i + 1}: {e}", "warn")
                out = None
        if out is None:
            log(f"Piece {i + 1} left unchanged (no engine succeeded)", "warn")
            out = part.copy()
        results.append(out)

    result = trimesh.util.concatenate(results) if len(results) > 1 else results[0]
    if small:
        log(f"{small} small piece(s) decimated instead of retopologised (too few triangles for a clean quad field)")
    result = _cleanup(result)
    dev = deviation(mesh, result)
    info = {
        "method_used": "+".join(sorted(used)) or "none",
        "initial_faces": initial,
        "final_faces": len(result.faces),
        "target_faces": target_faces,
        "reduction_percentage": round((1.0 - len(result.faces) / float(initial)) * 100.0, 1),
        "deviation": dev,
        "pieces": len(parts),
        "small_pieces_decimated": small,
    }
    return result, info
