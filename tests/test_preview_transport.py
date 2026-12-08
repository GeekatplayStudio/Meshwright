"""
Phase 7 of model tabs: the binary preview transport (docs/design/MODEL_TABS.md §4.6 "e4", §5g).

The viewport's geometry goes to the page as one binary body over a loopback connection
instead of base64 through pywebview's bridge. What must hold:
- Only this app's page can read it: 127.0.0.1 only, a per-run token (403 without it),
  this address in Host, the page's own origin and no other.
- The bytes are exactly the arrays the base64 form carries (type, shape, values), for a
  coloured and a textured model.
- Nothing piles up: a preview goes once fetched, when the next one for its tab replaces
  it, when its tab closes, or when nobody fetched it in time.
- Results name a URL only while the page has asked for it and the server is up; the
  fallback gives the base64 form, and with the server off everything is as before.
"""
import base64
import json
import threading
import time
import urllib.error
import urllib.request

import numpy as np
import pytest
import trimesh
from PIL import Image
from test_workspace import _stl, _ws

from engine import preview as PV
from engine.preview_server import PreviewServer

ORIGIN = "http://127.0.0.1:42001"      # where pywebview serves Meshwright's page


def _api():
    from app import AppApi
    return AppApi(workspace=_ws())


@pytest.fixture
def api():
    a = _api()
    yield a
    a._stop_preview()
    a.ws.close()


def _textured_glb(tmp_path) -> str:
    from engine.texture import unwrap_corner_uv
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=20.0)
    corner_uv, _ = unwrap_corner_uv(mesh)
    # A GLB carries one UV per vertex: split the welded mesh at the seams first.
    verts = mesh.vertices[mesh.faces].reshape(-1, 3)
    faces = np.arange(len(verts)).reshape(-1, 3)
    uv = corner_uv.reshape(-1, 2)
    image = Image.fromarray((np.indices((64, 64)).sum(0) % 16 * 16).astype(np.uint8)).convert("RGB")
    visual = trimesh.visual.TextureVisuals(uv=uv, image=image)
    textured = trimesh.Trimesh(vertices=verts, faces=faces, visual=visual, process=False)
    path = str(tmp_path / "textured.glb")
    textured.export(path)
    return path


def _coloured_ply(tmp_path) -> str:
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=20.0)
    colours = np.zeros((len(mesh.vertices), 4), dtype=np.uint8)
    colours[:, 3] = 255
    colours[:, :3] = (30, 60, 200)
    colours[mesh.vertices[:, 2] > 8.0, :3] = (240, 240, 240)
    colours[mesh.vertices[:, 2] < -12.0, :3] = (210, 30, 30)
    mesh.visual.vertex_colors = colours
    path = str(tmp_path / "coloured.ply")
    mesh.export(path)
    return path


def _get(url, origin=ORIGIN, host=None):
    """(status, headers, body) of a GET, as the page's fetch would send it."""
    req = urllib.request.Request(url)
    if origin is not None:
        req.add_header("Origin", origin)
    if host is not None:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def _decode(body: bytes, layout: dict) -> dict:
    """What the page does (ui/js/preview_transport.js `decode`), in numpy."""
    assert len(body) == layout["bytes"]
    out = dict(layout["fields"])
    for a in layout["arrays"]:
        dtype = np.dtype(a["dtype"])
        assert a["offset"] % dtype.itemsize == 0, "every array can be viewed in place"
        arr = np.frombuffer(body, dtype=dtype, count=a["count"], offset=a["offset"])
        out[a["name"]] = arr.reshape(a["shape"])
    return out


def _from_base64(preview: dict) -> dict:
    out = {}
    for name, dtype in PV.PREVIEW_ARRAYS:
        if name in preview:
            out[name] = np.frombuffer(base64.b64decode(preview[name]), dtype=dtype)
    return out


def _same_arrays(binary: dict, b64: dict):
    expected = _from_base64(b64)
    assert set(expected) == {n for n, _ in PV.PREVIEW_ARRAYS if n in binary}
    for name, values in expected.items():
        got = binary[name]
        assert got.dtype == values.dtype, name
        assert got.reshape(-1).shape == values.shape, name
        assert np.array_equal(got.reshape(-1), values), name
    for key in ("face_count", "detail", "shell_face_counts"):
        assert binary.get(key) == b64.get(key), key


# ====================================================================== who may read it
def test_the_token_is_required_and_only_the_page_may_read(api, tmp_path):
    api.tab_open(_stl(tmp_path, "a.stl"))
    assert api.preview_transport(True, ORIGIN) == {"success": True, "binary": True}
    server = api._preview
    assert server.running and server._httpd.server_address[0] == "127.0.0.1"
    assert server._httpd.socket.getsockname()[0] == "127.0.0.1", "never on a network address"
    res = api.tab_switch("t1", None)
    url = res["preview_url"]
    base = url.split("?")[0]
    assert server.token not in json.dumps(res["preview_layout"]), "the layout does not carry the token"

    assert _get(base)[0] == 403, "no token"
    assert _get(base + "?t=")[0] == 403, "an empty token"
    assert _get(base + "?t=" + "x" * len(server.token))[0] == 403, "a wrong token"
    assert _get(url, origin="http://evil.example")[0] == 403, "another page"
    assert _get(url, origin="null")[0] == 403, "a page opened from a file"
    assert _get(url, host=f"localhost:{server.port}")[0] == 403, "a name rebound to this address"
    t = "?t=" + server.token
    for path in ("/", "/preview", "/preview/t1", "/preview/../app.py", "/preview/t1/abc",
                 "/ui/index.html", "/preview/t1/1/2"):
        assert _get(f"http://127.0.0.1:{server.port}{path}{t}")[0] == 404, path
    assert server.pending()["count"] == 1, "none of that cost the page its preview"

    status, headers, body = _get(url)
    assert status == 200 and len(body) == res["preview_layout"]["bytes"]
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Access-Control-Allow-Origin"] == ORIGIN, "only the page's own origin"
    assert headers.get("Cache-Control") == "no-store"
    # A request that names no origin (not a browser page) still needs the token, and gets it.
    res2 = api.tab_switch("t1", None)
    assert _get(res2["preview_url"], origin=None)[0] == 200


def test_other_methods_and_another_origin_are_refused(api, tmp_path):
    api.tab_open(_stl(tmp_path, "a.stl"))
    api.preview_transport(True, ORIGIN)
    url = api.tab_switch("t1", None)["preview_url"]
    for method in ("POST", "PUT", "DELETE", "OPTIONS", "HEAD"):
        req = urllib.request.Request(url, method=method, data=b"x" if method in ("POST", "PUT") else None)
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=10)
        assert err.value.code in (403, 404, 405, 501), method
    assert api._preview.pending()["count"] == 1


def test_the_page_must_be_the_one_meshwright_serves(api, monkeypatch):
    import app
    assert api.preview_transport(True, "null")["binary"] is False, "a file page: not opened to every frame"
    assert api.preview_transport(True, "https://example.com")["binary"] is False
    assert api._preview is None
    monkeypatch.setattr(app, "_page_origin", lambda: "http://127.0.0.1:42001")
    assert api.preview_transport(True, "http://127.0.0.1:42002")["binary"] is False
    assert api.preview_transport(True, ORIGIN)["binary"] is True
    assert api._preview.origin == ORIGIN


# ====================================================================== the bytes
@pytest.mark.parametrize("make", [_coloured_ply, _textured_glb], ids=["coloured", "textured"])
def test_the_bytes_are_exactly_the_base64_arrays(api, tmp_path, make):
    path = make(tmp_path)
    first = api.tab_open(path)
    assert "preview" in first and "preview_url" not in first, "not asked for yet: base64 as ever"
    b64 = first["preview"]
    if make is _coloured_ply:
        assert "paint_slots" in b64
    else:
        assert "uvs" in b64
    assert api.preview_transport(True, ORIGIN)["binary"]
    res = api.tab_switch("t1", None)
    assert "preview" not in res and res["preview_url"].startswith("http://127.0.0.1:")
    json.dumps(res)                                  # what the bridge must be able to carry
    status, _headers, body = _get(res["preview_url"])
    assert status == 200
    shown = _decode(body, res["preview_layout"])
    _same_arrays(shown, b64)
    for a in res["preview_layout"]["arrays"]:
        assert list(shown[a["name"]].shape) == a["shape"]
    assert shown["vertices"].shape[1] == 3 and shown["faces"].shape[1] == 3
    # The answer around it is what it was: the key the window keeps its copy under.
    assert res["gpu_key"] == first["gpu_key"] and res["tab_id"] == "t1"


def test_detail_and_undo_answers_go_the_same_way(api, tmp_path):
    api.tab_open(_coloured_ply(tmp_path))
    api.preview_transport(True, ORIGIN)
    detail =api.set_preview_detail(0.5)
    assert detail["success"] and "preview_url" in detail and "preview" not in detail
    assert detail["detail"]["fraction"] <= 0.6
    body = _get(detail["preview_url"])[2]
    shown = _decode(body, detail["preview_layout"])
    assert shown["face_count"] == detail["detail"]["faces_shown"]
    sized = api.set_size(30.0)
    assert sized["success"] and "preview_url" in sized
    undone = api.undo()
    assert undone["success"] and "preview_url" in undone
    assert _get(undone["preview_url"])[0] == 200
    assert api.tab_switch("t1", undone["gpu_key"])["preview_omitted"], "the window's copy: nothing sent"
    assert "preview_url" not in api.tab_switch("t1", undone["gpu_key"])


# ====================================================================== nothing piles up
def test_a_preview_goes_once_fetched_replaced_or_its_tab_closed(api, tmp_path):
    for name, size in (("a.stl", 10.0), ("b.stl", 20.0), ("c.stl", 30.0)):
        api.load_model_file(_stl(tmp_path, name, size=size), None, "new_tab")
    assert [t["id"] for t in api.tabs_list()["tabs"]] == ["t1", "t2", "t3"]
    api.preview_transport(True, ORIGIN)
    server = api._preview

    def settled(count):
        # The server lets a preview go in its own thread once the last byte is written,
        # which can be just after the page has the whole body: wait for that moment.
        deadline = time.monotonic() + 5.0
        while server.pending()["count"] != count and time.monotonic() < deadline:
            time.sleep(0.01)
        return server.pending()["count"]

    one = api.tab_switch("t1", None)["preview_url"]
    assert server.pending()["count"] == 1
    assert _get(one)[0] == 200
    assert settled(0) == 0, "fetched: gone"
    assert _get(one)[0] == 404, "and not served twice"

    old = api.set_preview_detail(0.5)["preview_url"]
    new = api.set_preview_detail(0.25)["preview_url"]
    assert server.pending()["count"] == 1, "one per tab: the newer replaced it"
    assert _get(old)[0] == 404 and _get(new)[0] == 200
    assert settled(0) == 0

    api.tab_switch("t2", None)
    api.tab_switch("t3", None)
    assert server.pending()["tabs"] == ["t2", "t3"]
    api.tab_close("t2")
    assert server.pending()["tabs"] == ["t3"], "a closed tab's preview goes with it"


def test_a_preview_nobody_fetched_goes_after_a_while():
    clock = [100.0]
    server = PreviewServer(ORIGIN, ttl=60.0, clock=lambda: clock[0])
    server.start()
    try:
        arrays = {"vertices": np.zeros((3, 3), np.float32), "faces": np.zeros((1, 3), np.uint32),
                  "boundary_edges": np.zeros((0, 2), np.uint32), "face_count": 1}
        server.offer("t1", arrays)
        clock[0] += 59
        server.sweep()
        assert server.pending()["count"] == 1
        clock[0] += 2
        server.sweep()
        assert server.pending()["count"] == 0
    finally:
        server.stop()
    assert not server.running


# ====================================================================== falling back
def test_the_fallback_gives_the_base64_form(api, tmp_path):
    api.tab_open(_textured_glb(tmp_path))
    b64 = api.tab_switch("t1", None)["preview"]
    api.preview_transport(True, ORIGIN)
    res = api.tab_switch("t1", None)
    layout = res["preview_layout"]
    # The fetch never arrived (a firewall): the preview still waiting is given as base64.
    back = api.preview_base64(layout["tab"], layout["id"], res["gpu_key"])
    assert back["success"] and back["preview"] == b64
    assert api._preview.pending()["count"] == 0
    # It arrived but broke on the way: built again from the model, the same.
    again = api.preview_base64(layout["tab"], layout["id"], res["gpu_key"])
    assert again["success"] and again["preview"] == b64
    # The model has moved on since: the newer answer carries its own.
    moved = api.set_size(33.0)
    stale = api.preview_base64(layout["tab"], layout["id"], res["gpu_key"])
    assert stale["success"] is False and stale["stale"]
    assert api.preview_base64(layout["tab"], 0, moved["gpu_key"])["success"]
    assert api.preview_base64("t9", 1, None)["stale"], "a tab that is gone"


def test_results_name_a_url_only_while_the_server_is_up(api, tmp_path):
    first = api.tab_open(_stl(tmp_path, "a.stl"))
    assert "preview" in first and "preview_url" not in first
    api.preview_transport(True, ORIGIN)
    assert "preview_url" in api.tab_switch("t1", None)
    # The page gave up (blocked twice): everything as before, the server gone.
    assert api.preview_transport(False) == {"success": True, "binary": False}
    assert api._preview is None
    after = api.tab_switch("t1", None)
    assert "preview" in after and "preview_url" not in after
    assert isinstance(after["preview"]["vertices"], str)
    # A server that could not start leaves base64 too.
    api.preview_transport(True, ORIGIN)
    api._preview.stop()
    plain = api.tab_switch("t1", None)
    assert "preview" in plain and "preview_url" not in plain


def test_previews_built_elsewhere_stay_base64(tmp_path):
    from engine.service import MeshService
    svc = MeshService(autosave=False)
    try:
        res = svc.load(_stl(tmp_path, "a.stl"))
        assert isinstance(res["preview"]["vertices"], str), "scripts and the MCP server: base64"
        out = {}
        with PV.raw_arrays():
            t = threading.Thread(target=lambda: out.update(svc.set_preview_detail(0.5)))
            t.start()
            t.join()
            inside = svc.set_preview_detail(None)
        assert isinstance(out["preview"]["vertices"], str), "another thread is not the window's call"
        assert isinstance(inside["preview"]["vertices"], np.ndarray)
        assert PV.to_base64(inside["preview"])["vertices"] == svc.set_preview_detail(None)["preview"]["vertices"]
    finally:
        svc.close()


def test_the_layout_aligns_every_array():
    preview = {"vertices": np.arange(9, dtype=np.float32).reshape(3, 3),
               "faces": np.array([[0, 1, 2]], np.uint32),
               "boundary_edges": np.zeros((0, 2), np.uint32),
               "uvs": np.arange(6, dtype=np.float32).reshape(3, 2),
               "paint_slots": np.array([1, 2, 3], np.uint8),
               "face_count": 1, "detail": {"reduced": False}}
    _arrays, layout = PV.binary_layout(preview)
    assert [a["name"] for a in layout["arrays"]] == ["vertices", "faces", "boundary_edges", "uvs", "paint_slots"]
    assert all(a["offset"] % PV.ALIGN == 0 for a in layout["arrays"])
    assert layout["fields"] == {"face_count": 1, "detail": {"reduced": False}}
    assert layout["bytes"] == layout["arrays"][-1]["offset"] + 3
