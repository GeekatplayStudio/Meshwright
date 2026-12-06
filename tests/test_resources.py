"""
The resource monitor's engine half (engine/resources.py).

Everything that touches the machine sits behind a small layer — psutil for processes,
PDH for the graphics counters, DXGI for the card's size — so these tests swap each one
for a fake and check what is built on top: the process tree added up, the graphics
counters turned into the numbers the panel shows, "not available" said with a reason
rather than as zero, and the background thread starting, pacing itself and stopping.
One smoke test at the end measures this test run's own process for real.
"""
import collections
import os
import sys
import threading
import time
import types
import typing

import pytest

from engine import resources as R

GB = 1024 ** 3
LUID_A = "luid_0x00000000_0x00019BB8"            # the "real card"
LUID_B = "luid_0x00000000_0x0001B259"            # integrated graphics
KEY_A, KEY_B = "00000000_00019BB8", "00000000_0001B259"
ADAPTERS = [
    {"luid": KEY_A, "name": "Big Card", "dedicated": 8 * GB, "software": False},
    {"luid": KEY_B, "name": "Little Chip", "dedicated": 512 * 1024 ** 2, "software": False},
    {"luid": "00000000_0001B1F7", "name": "Microsoft Basic Render Driver", "dedicated": 0, "software": True},
]


def engine(pid, luid, eng, kind, value):
    return (f"pid_{pid}_{luid}_phys_0_eng_{eng}_engtype_{kind}", value)


def raw_reading():
    """Meshwright is pids 10 (Python), 11 (WebView2 GPU process) and 12 (renderer); 99 is someone else."""
    return {
        "engine": [
            engine(11, LUID_A, 0, "3D", 20.0),
            engine(12, LUID_A, 0, "3D", 5.0),          # same engine: adds to 25
            engine(11, LUID_A, 4, "Copy", 3.0),        # another engine: does not add
            engine(10, LUID_A, 0, "3D", 0.0),
            engine(99, LUID_A, 0, "3D", 50.0),         # not ours, but busies the same engine
            engine(99, LUID_B, 1, "VideoDecode", 10.0),
            ("garbage instance name", 75.0),
        ],
        "process_memory": [
            (f"pid_11_{LUID_A}_phys_0", 1.5 * GB),
            (f"pid_12_{LUID_A}_phys_0", 0.5 * GB),
            (f"pid_12_{LUID_B}_phys_0", 0.1 * GB),
            (f"pid_99_{LUID_A}_phys_0", 3 * GB),
        ],
        "adapter_memory": [
            (f"{LUID_A}_phys_0", 5 * GB),
            (f"{LUID_B}_phys_0", 0.2 * GB),
        ],
    }


# ====================================================================== the graphics sums
def test_luid_keys_match_between_pdh_and_dxgi():
    # PDH spells the LUID high part first, in hex; DXGI gives two integers.
    assert R.luid_key(0, 0x19BB8) == KEY_A
    assert R.luid_key(0, int("0x00019BB8", 16)) == KEY_A
    assert R.luid_key(-1, 1) == "FFFFFFFF_00000001"           # HighPart is signed in DXGI


def test_gpu_busy_is_the_busiest_engine_with_our_processes_added_together():
    s = R.gpu_summary(raw_reading(), {10, 11, 12}, ADAPTERS)
    assert s["available"] is True and s["reason"] is None
    assert s["in_use"] is True
    assert s["percent"] == 25.0                                 # 20 + 5 on the 3D engine, not + 3 copy
    assert s["engine"] == "3D"
    assert s["system_percent"] == 75.0                          # 20 + 5 + 0 + 50 on that one engine


def test_gpu_memory_is_ours_on_the_card_we_draw_on_and_its_dxgi_size():
    s = R.gpu_summary(raw_reading(), {10, 11, 12}, ADAPTERS)
    assert s["adapter"] == "Big Card"
    assert s["vram_bytes"] == int(2 * GB)                       # 1.5 + 0.5 on card A; card B's 0.1 is elsewhere
    assert s["vram_total"] == 8 * GB
    assert s["vram_share"] == pytest.approx(0.25)
    assert s["system_vram_bytes"] == 5 * GB
    assert s["shared_memory_card"] is False


def test_gpu_busy_is_capped_at_a_hundred():
    raw = {"engine": [engine(1, LUID_A, 0, "3D", 80.0), engine(2, LUID_A, 0, "3D", 70.0)]}
    s = R.gpu_summary(raw, {1, 2}, ADAPTERS)
    assert s["percent"] == 100.0 and s["system_percent"] == 100.0


def test_integrated_graphics_are_flagged_as_sharing_system_memory():
    raw = {"engine": [engine(1, LUID_B, 0, "3D", 10.0)],
           "process_memory": [(f"pid_1_{LUID_B}_phys_0", 400 * 1024 ** 2)],
           "adapter_memory": [(f"{LUID_B}_phys_0", 450 * 1024 ** 2)]}
    s = R.gpu_summary(raw, {1}, ADAPTERS)
    assert s["adapter"] == "Little Chip"
    assert s["shared_memory_card"] is True


def test_a_card_dxgi_does_not_know_still_reports_use_with_no_total():
    s = R.gpu_summary(raw_reading(), {11, 12}, adapters=[])
    assert s["available"] is True
    assert s["vram_bytes"] == int(2 * GB)
    assert s["vram_total"] is None and s["vram_share"] is None
    assert s["adapter"] is None


def test_meshwright_not_on_the_card_is_said_not_hidden():
    s = R.gpu_summary(raw_reading(), {4242}, ADAPTERS)
    assert s["available"] is True
    assert s["in_use"] is False
    assert s["percent"] == 0.0 and s["engine"] is None
    assert s["adapter"] == "Big Card"                           # no clue from us: the biggest real card


def test_no_counters_at_all_is_not_available_with_a_reason():
    s = R.gpu_summary({"engine": [], "process_memory": [], "adapter_memory": []}, {1}, ADAPTERS)
    assert s["available"] is False
    assert "Remote Desktop" in s["reason"]
    assert "percent" not in s                                   # no zeros dressed up as readings


# ====================================================================== the graphics sampler
class FakeReader:
    def __init__(self, reads=None, fail=0):
        self.reads = reads or [raw_reading()]
        self.fail = fail
        self.opened = 1
        self.closed = False

    def read(self):
        if self.fail:
            self.fail -= 1
            raise R.Unavailable("The counters went away.")
        return self.reads[0]

    def open(self):
        self.opened += 1

    def close(self):
        self.closed = True


def test_sampler_without_counters_says_why():
    def no_counters():
        raise R.Unavailable(R.NO_GPU_COUNTERS)
    g = R.GpuSampler(reader_factory=no_counters, adapters=lambda: ADAPTERS)
    assert g.sample({1}) == {"available": False, "reason": R.NO_GPU_COUNTERS}


def test_sampler_survives_a_reader_that_breaks_unexpectedly():
    def broken():
        raise OSError("pdh.dll exploded")
    g = R.GpuSampler(reader_factory=broken, adapters=lambda: ADAPTERS)
    s = g.sample({1})
    assert s["available"] is False and s["reason"]


def test_sampler_gives_up_after_repeated_failures_and_closes_the_query():
    reader = FakeReader(fail=10)
    g = R.GpuSampler(reader_factory=lambda: reader, adapters=lambda: ADAPTERS)
    for _ in range(R.GpuSampler.GIVE_UP_AFTER):
        assert g.sample({1})["available"] is False
    assert reader.closed and g.reader is None
    assert g.sample({1}) == {"available": False, "reason": "The counters went away."}


def test_sampler_recovers_from_one_failed_read():
    reader = FakeReader(fail=1)
    g = R.GpuSampler(reader_factory=lambda: reader, adapters=lambda: ADAPTERS)
    assert g.sample({11, 12})["available"] is False
    assert g.sample({11, 12})["percent"] == 25.0


def test_sampler_rebuilds_its_query_for_new_processes_and_now_and_then():
    clock = [0.0]
    reader = FakeReader()
    g = R.GpuSampler(reader_factory=lambda: reader, adapters=lambda: ADAPTERS, clock=lambda: clock[0])
    g.sample({1})
    assert reader.opened == 1
    g.sample({1, 2}, tree_changed=True)                         # a new WebView2 process
    assert reader.opened == 2
    clock[0] += R.GpuSampler.REOPEN_S + 1
    g.sample({1, 2})
    assert reader.opened == 3


def test_sampler_asks_dxgi_once():
    calls = []
    g = R.GpuSampler(reader_factory=FakeReader, adapters=lambda: calls.append(1) or ADAPTERS)
    for _ in range(3):
        g.sample({11})
    assert calls == [1]


# ====================================================================== the process tree
class FakePsutil(types.SimpleNamespace):
    """Just enough psutil: a tree of processes whose numbers the test sets."""

    class NoSuchProcess(Exception):
        pass

    class ZombieProcess(NoSuchProcess):
        pass

    class AccessDenied(Exception):
        pass

    def __init__(self, cores=4):
        super().__init__()
        self.cores = cores
        self.table = {}             # pid -> {"cpu", "private", "rss", "gone", "denied", "parent"}
        self.children_calls = 0
        self.total, self.available = 16 * GB, 8 * GB
        ps = self

        class Process:
            def __init__(self, pid):
                if pid not in ps.table:
                    raise ps.NoSuchProcess(pid)
                self.pid = pid
                self.born = ps.table[pid].get("born", 0)

            def __eq__(self, other):
                return isinstance(other, Process) and (self.pid, self.born) == (other.pid, other.born)

            def __hash__(self):
                return hash((self.pid, self.born))

            def _row(self):
                row = ps.table.get(self.pid)
                if row is None or row.get("gone"):
                    raise ps.NoSuchProcess(self.pid)
                if row.get("denied"):
                    raise ps.AccessDenied(self.pid)
                return row

            def children(self, recursive=False):
                ps.children_calls += 1
                found, frontier = [], [self.pid]
                while frontier:
                    parent = frontier.pop()
                    for pid, row in ps.table.items():
                        if row.get("parent") == parent and not row.get("gone"):
                            found.append(Process(pid))
                            frontier.append(pid)
                return found

            def oneshot(self):
                import contextlib
                return contextlib.nullcontext()

            def cpu_percent(self, interval=None):
                return self._row()["cpu"]

            def memory_info(self):
                row = self._row()
                return types.SimpleNamespace(rss=row.get("rss", 0), private=row.get("private"))

        self.Process = Process

    def cpu_count(self):
        return self.cores

    def cpu_percent(self, interval=None):
        return 37.5

    def virtual_memory(self):
        return types.SimpleNamespace(total=self.total, available=self.available)


def tree_of_meshwright(cores=4):
    ps = FakePsutil(cores=cores)
    ps.table = {
        100: {"cpu": 40.0, "private": 300 * 1024 ** 2, "rss": 400 * 1024 ** 2},          # Python
        101: {"cpu": 20.0, "private": 100 * 1024 ** 2, "parent": 100},                   # msedgewebview2 browser
        102: {"cpu": 60.0, "private": 500 * 1024 ** 2, "parent": 101},                   # its GPU process
        103: {"cpu": 0.0, "private": None, "rss": 50 * 1024 ** 2, "parent": 101},        # no private figure
        500: {"cpu": 99.0, "private": 9 * GB},                                           # not ours
    }
    return ps


def test_tree_adds_up_this_process_and_everything_below_it():
    ps = tree_of_meshwright(cores=4)
    t = R.ProcessTree(psutil_module=ps, root_pid=100)
    s = t.sample()
    assert s["pids"] == {100, 101, 102, 103}
    assert s["processes"] == 4
    assert s["cpu_percent"] == pytest.approx((40 + 20 + 60 + 0) / 4)      # of the whole processor
    assert s["ram_bytes"] == (300 + 100 + 500 + 50) * 1024 ** 2          # private bytes, else rss
    assert s["system_cpu_percent"] == 37.5
    assert s["system_ram_total"] == 16 * GB and s["system_ram_available"] == 8 * GB
    assert s["gained"] is True


def test_tree_cpu_never_passes_a_hundred():
    ps = tree_of_meshwright(cores=1)
    s = R.ProcessTree(psutil_module=ps, root_pid=100).sample()
    assert s["cpu_percent"] == 100.0


def test_tree_lists_processes_only_now_and_then_and_keeps_its_objects():
    ps = tree_of_meshwright()
    clock = [0.0]
    t = R.ProcessTree(psutil_module=ps, root_pid=100, clock=lambda: clock[0])
    t.sample()
    first = dict(t.procs)
    for _ in range(5):
        clock[0] += 1.0
        assert t.sample()["gained"] is False
    assert ps.children_calls == 1                               # cheap readings in between
    clock[0] += R.ProcessTree.REFRESH_S
    t.sample()
    assert ps.children_calls == 2
    # The same objects carry on, so each one's cpu_percent() keeps its starting point.
    assert all(t.procs[pid] is first[pid] for pid in first)


def test_tree_notices_a_new_helper_process():
    ps = tree_of_meshwright()
    clock = [0.0]
    t = R.ProcessTree(psutil_module=ps, root_pid=100, clock=lambda: clock[0])
    t.sample()
    ps.table[104] = {"cpu": 5.0, "private": 10 * 1024 ** 2, "parent": 100}               # a retopology helper
    clock[0] += R.ProcessTree.REFRESH_S
    s = t.sample()
    assert s["gained"] is True and 104 in s["pids"]


def test_tree_drops_a_process_that_ended_and_lists_again_at_once():
    ps = tree_of_meshwright()
    clock = [0.0]
    t = R.ProcessTree(psutil_module=ps, root_pid=100, clock=lambda: clock[0])
    t.sample()
    ps.table[102]["gone"] = True
    s = t.sample()
    assert 102 not in s["pids"]
    assert s["ram_bytes"] == (300 + 100 + 50) * 1024 ** 2
    clock[0] += 0.5                                             # well inside REFRESH_S
    t.sample()
    assert ps.children_calls == 2                               # but it looked again anyway


def test_tree_tolerates_a_process_it_may_not_read():
    ps = tree_of_meshwright()
    ps.table[101]["denied"] = True
    s = R.ProcessTree(psutil_module=ps, root_pid=100).sample()
    assert s["processes"] == 4
    assert s["ram_bytes"] == (300 + 500 + 50) * 1024 ** 2


def test_tree_replaces_a_reused_pid():
    ps = tree_of_meshwright()
    clock = [0.0]
    t = R.ProcessTree(psutil_module=ps, root_pid=100, clock=lambda: clock[0])
    t.sample()
    old = t.procs[102]
    ps.table[102]["born"] = 7                                   # same number, different process
    clock[0] += R.ProcessTree.REFRESH_S
    t.sample()
    assert t.procs[102] is not old


def test_tree_without_psutil_says_how_to_fix_it(monkeypatch):
    monkeypatch.setitem(sys.modules, "psutil", None)            # import psutil -> ImportError
    with pytest.raises(R.Unavailable) as caught:
        R.ProcessTree()
    assert "install.bat" in str(caught.value)


# ====================================================================== the model
def test_no_model_has_no_footprint():
    from engine.service import MeshService
    svc = MeshService(log=lambda m, level="info": None, autosave=False)
    try:
        assert R.model_footprint(svc) is None
    finally:
        svc.close()


def test_model_footprint_counts_faces_vertices_and_undo_versions():
    from engine.service import MeshService
    svc = MeshService(log=lambda m, level="info": None, autosave=False)
    try:
        svc.load_demo()
        one = R.model_footprint(svc)
        mesh = svc.mesh
        assert one["faces"] == len(mesh.faces) and one["vertices"] == len(mesh.vertices)
        assert one["versions"] == 1
        assert one["bytes"] >= mesh.vertices.nbytes + mesh.faces.nbytes
        svc.repair()
        two = R.model_footprint(svc)
        assert two["versions"] == 2
        assert two["bytes"] > one["bytes"]                      # the undo copy is memory too
    finally:
        svc.close()


def test_model_footprint_counts_a_shared_array_once():
    import numpy as np
    verts = np.zeros((1000, 3))
    faces = np.zeros((500, 3), dtype=np.int64)
    mesh = types.SimpleNamespace(vertices=verts, faces=faces, _cache=types.SimpleNamespace(cache={"v": verts[:10]}))
    state = types.SimpleNamespace(mesh=mesh, uv=None, rgb=None, paint=None, maps=None)
    svc = types.SimpleNamespace(_states=[state, state], _redo=[], _preview_cache={})
    fp = R.model_footprint(svc)
    assert fp["bytes"] == verts.nbytes + faces.nbytes           # a view of verts is not more memory
    assert fp["versions"] == 2


def test_model_footprint_never_raises():
    class Exploding:
        @property
        def _states(self):
            raise RuntimeError("mid-operation")
    assert R.model_footprint(Exploding()) is None


# ====================================================================== the thread
class FakeTree:
    cores = 8

    def __init__(self):
        self.samples = 0

    def sample(self):
        self.samples += 1
        return {"cpu_percent": 10.0 + self.samples, "ram_bytes": 600 * 1024 ** 2, "processes": 5,
                "pids": {1, 2}, "gained": False, "system_cpu_percent": 30.0,
                "system_ram_total": 16 * GB, "system_ram_available": 9 * GB}


class FakeGpu:
    instances: typing.ClassVar[list] = []

    def __init__(self):
        self.closed = False
        FakeGpu.instances.append(self)

    def sample(self, pids, tree_changed=False):
        return {"available": True, "reason": None, "in_use": True, "adapter": "Big Card", "percent": 12.0,
                "engine": "3D", "system_percent": 40.0, "vram_bytes": GB, "vram_total": 8 * GB,
                "vram_share": 0.125, "system_vram_bytes": 3 * GB, "shared_memory_card": False}

    def close(self):
        self.closed = True


def quick_monitor(**timing):
    pace = {"fast_s": 0.02, "slow_s": 0.05, "first_s": 0.01, "open_grace_s": 0.3, "idle_stop_s": 5.0}
    pace.update(timing)
    return R.ResourceMonitor(model=lambda: {"faces": 12, "vertices": 8, "versions": 1, "bytes": 1000},
                             tree_factory=FakeTree, gpu_factory=FakeGpu, **pace)


def wait_for(predicate, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_first_ask_starts_the_thread_and_says_it_is_not_ready():
    m = quick_monitor()
    try:
        assert m.latest(True) == {"success": True, "ready": False}
        assert m.running
        assert wait_for(lambda: m.latest(True).get("ready"))
    finally:
        m.stop()


def test_a_reading_carries_every_figure_the_panel_shows():
    m = quick_monitor()
    try:
        m.latest(True)
        assert wait_for(lambda: m.samples >= 3)
        r = m.latest(True)
        assert r["success"] and r["ready"] and r["available"]
        assert r["cpu"]["cores"] == 8 and r["cpu"]["system_percent"] == 30.0
        assert r["cpu"]["sustained"] >= 11.0
        assert r["ram"]["share"] == pytest.approx(600 * 1024 ** 2 / (16 * GB))
        assert r["ram"]["system_used"] == 7 * GB
        assert r["gpu"]["percent"] == 12.0 and r["gpu"]["adapter"] == "Big Card"
        assert r["vram"]["share"] == 0.125 and r["vram"]["total"] == 8 * GB
        assert r["model"] == {"faces": 12, "vertices": 8, "versions": 1, "bytes": 1000}
        assert r["cost"]["ms"] >= 0 and r["cost"]["samples"] >= 3
        assert r["age_s"] >= 0 and "_t" not in r
        h = r["history"]
        assert len(h["t"]) == len(h["cpu"]) == len(h["ram"]) == len(h["gpu"]) == len(h["vram"]) >= 3
        assert h["t"][-1] == 0.0 and all(x <= 0 for x in h["t"])
    finally:
        m.stop()


def test_the_closed_tab_gets_no_history_and_a_slower_pace():
    m = quick_monitor(open_grace_s=0.05)
    try:
        m.latest(True)
        assert wait_for(lambda: m.latest(True).get("ready"))
        assert m.latest(True)["interval_s"] == 0.02
        assert wait_for(lambda: m.latest(False).get("interval_s") == 0.05)
        assert "history" not in m.latest(False)
    finally:
        m.stop()


def test_unavailable_graphics_reach_the_reading_with_their_reason():
    class NoGpu(FakeGpu):
        def sample(self, pids, tree_changed=False):
            return {"available": False, "reason": R.NO_GPU_COUNTERS}
    m = R.ResourceMonitor(tree_factory=FakeTree, gpu_factory=NoGpu, fast_s=0.02, first_s=0.01)
    try:
        m.latest(True)
        assert wait_for(lambda: m.latest(True).get("ready"))
        r = m.latest(True)
        assert r["available"] is True                           # processor and memory still work
        assert r["gpu"] == {"available": False, "reason": R.NO_GPU_COUNTERS, "in_use": None, "adapter": None,
                            "percent": None, "engine": None, "system_percent": None}
        assert r["vram"]["available"] is False and r["vram"]["bytes"] is None
        assert r["history"]["gpu"][-1] is None                  # a gap in the sparkline, not a zero
    finally:
        m.stop()


def test_no_psutil_is_a_reading_that_says_so():
    def no_psutil():
        raise R.Unavailable(R.NO_PSUTIL)
    m = R.ResourceMonitor(tree_factory=no_psutil, gpu_factory=FakeGpu, fast_s=0.02, first_s=0.01)
    try:
        m.latest(True)
        assert wait_for(lambda: m.latest(True).get("ready"))
        r = m.latest(True)
        assert r["available"] is False and "install.bat" in r["reason"]
    finally:
        m.stop()


def test_the_thread_stops_when_nobody_asks_and_starts_again_when_asked():
    m = quick_monitor(idle_stop_s=0.15)
    m.latest(False)
    assert m.running
    assert wait_for(lambda: not m.running, timeout=2.0)
    gpu = FakeGpu.instances[-1]
    assert gpu.closed                                           # the counters were let go
    before = m.samples
    time.sleep(0.1)
    assert m.samples == before                                  # truly stopped
    m.latest(True)                                              # asked again
    assert m.running
    assert wait_for(lambda: m.samples > before)
    m.stop()
    assert not m.running


def test_opening_the_panel_wakes_a_slow_thread_at_once():
    m = quick_monitor(slow_s=30.0, open_grace_s=0.05, idle_stop_s=60.0)
    try:
        m.latest(False)
        assert wait_for(lambda: m.samples >= 1)
        time.sleep(0.1)                                         # now in a 30-second wait
        n = m.samples
        m.latest(True)
        assert wait_for(lambda: m.samples > n, timeout=1.0)
    finally:
        m.stop()


def test_stop_ends_the_thread_and_it_stays_stopped():
    m = quick_monitor()
    m.latest(True)
    assert m.running
    m.stop()
    assert not m.running
    m.latest(True)                                              # the window is closing: no new thread
    assert not m.running


def test_a_reading_that_fails_does_not_kill_the_thread():
    class Flaky(FakeTree):
        def sample(self):
            self.samples += 1
            if self.samples == 3:
                raise RuntimeError("one bad moment")
            return super().sample()
    m = R.ResourceMonitor(tree_factory=Flaky, gpu_factory=FakeGpu, fast_s=0.01, first_s=0.01)
    try:
        m.latest(True)
        assert wait_for(lambda: m.samples >= 4)
        assert m.running
    finally:
        m.stop()


def test_unknown_timing_names_are_refused():
    with pytest.raises(TypeError):
        R.ResourceMonitor(fastest_s=1)


def test_one_monitor_per_window_and_it_stops_on_close():
    owner = types.SimpleNamespace()
    made = []
    barrier = threading.Barrier(4)

    def grab():
        barrier.wait()
        made.append(R.monitor_for(owner))
    threads = [threading.Thread(target=grab) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({id(m) for m in made}) == 1
    R.stop_for(owner)
    R.stop_for(types.SimpleNamespace())                         # nothing to stop: fine


def test_app_api_answers_and_the_window_closing_stops_it():
    from app import AppApi
    from engine.service import MeshService
    svc = MeshService(log=lambda m, level="info": None, autosave=False)
    api = AppApi(svc)
    try:
        first = api.resource_usage(True)
        assert first["success"] is True
        assert api._resources.running
    finally:
        R.stop_for(api)
        svc.close()
    assert not api._resources.running


# ====================================================================== this machine, for real
@pytest.mark.skipif(os.name != "nt", reason="the resource monitor measures Windows")
def test_smoke_this_process_for_real():
    t = R.ProcessTree()
    t.sample()
    time.sleep(0.2)
    s = t.sample()
    assert os.getpid() in s["pids"]
    assert s["processes"] >= 1
    assert 0.0 <= s["cpu_percent"] <= 100.0
    assert s["ram_bytes"] > 1024 ** 2                           # a Python with numpy loaded is megabytes
    assert 0 < s["system_ram_available"] < s["system_ram_total"]
    assert s["ram_bytes"] < s["system_ram_total"]


def test_readings_are_plain_data_the_window_can_receive():
    import json
    m = quick_monitor()
    try:
        m.latest(True)
        assert wait_for(lambda: m.latest(True).get("ready"))
        json.dumps(m.latest(True))                              # no sets, no numpy types
    finally:
        m.stop()


def test_history_keeps_only_the_last_minute():
    clock = [0.0]
    m = R.ResourceMonitor(tree_factory=FakeTree, gpu_factory=FakeGpu, clock=lambda: clock[0])
    tree, gpu = FakeTree(), FakeGpu()
    for _ in range(100):
        clock[0] += 1.0
        m._tick(tree, gpu, 1.0)
    h = m._history_lists()
    assert len(h["t"]) == int(R.ResourceMonitor.HISTORY_S) + 1
    assert h["t"][0] == -R.ResourceMonitor.HISTORY_S
    sustained = m._latest["cpu"]["sustained"]
    recent = collections.deque(h["cpu"], maxlen=int(R.ResourceMonitor.SUSTAIN_S) + 1)
    assert sustained == pytest.approx(sum(recent) / len(recent), abs=0.05)
