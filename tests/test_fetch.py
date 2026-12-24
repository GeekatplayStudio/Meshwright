"""
Opening a model from a ZIP or a web link (engine/fetch.py): only model files and what
they read come out of a ZIP, unsafe names never do, archives built to fill a disk are
refused, and a link only ever reaches the internet.
"""
import http.server
import io
import os
import threading
import time
import zipfile

import pytest
import trimesh

from engine import fetch
from engine.validation import ValidationError
from engine.workspace import MemoryPolicy, Workspace

GIB = 1024 ** 3


@pytest.fixture(autouse=True)
def appdata(tmp_path, monkeypatch):
    root = tmp_path / "appdata"
    root.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(root))
    return root


def _stl_bytes(size=10.0) -> bytes:
    buf = io.BytesIO()
    trimesh.creation.box(extents=[size] * 3).export(buf, file_type="stl")
    return buf.getvalue()


def _zip(path, files: dict, compression=zipfile.ZIP_DEFLATED) -> str:
    with zipfile.ZipFile(path, "w", compression) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return str(path)


# ---------------------------------------------------------------------- names
@pytest.mark.parametrize("name, want", [
    ("model.stl", ("model.stl",)),
    ("parts/a.obj", ("parts", "a.obj")),
    ("parts\\b.obj", ("parts", "b.obj")),
    ("./c.stl", ("c.stl",)),
    ("../evil.stl", None),
    ("a/../../evil.stl", None),
    ("/abs.stl", None),
    ("C:/Windows/evil.stl", None),
    ("c:evil.stl", None),
    ("__MACOSX/._model.stl", None),
    ("folder/._model.stl", None),
    ("we?ird:name.stl", ("we_ird_name.stl",)),
    ("a.stl:evil", ("a.stl_evil",)),
    ("a.stl .", ("a.stl",)),
    ("NUL.stl", ("_NUL.stl",)),
    ("com1.png", ("_com1.png",)),
    ("nul/a.stl", ("_nul", "a.stl")),
    ("x" * 200 + ".stl", ("x" * 116 + ".stl",)),
    ("x" * 200 + ".exe.stl", ("x" * 116 + ".stl",)),
])
def test_safe_member(name, want):
    assert fetch.safe_member(name) == want


def test_suggest_prefers_the_richest_format_then_the_shallowest():
    paths = [os.path.join("x", "deep", "m.glb"), os.path.join("x", "m.stl"), os.path.join("x", "m.glb"),
             os.path.join("x", "m.obj")]
    assert fetch.suggest(paths) == os.path.join("x", "m.glb")
    assert fetch.suggest([]) is None


# ---------------------------------------------------------------------- ZIP
def test_unpack_takes_models_and_textures_and_leaves_the_rest(tmp_path):
    z = _zip(tmp_path / "pack.zip", {
        "model/cube.obj": "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n",
        "model/cube.mtl": "newmtl a\n",
        "model/tex.png": b"\x89PNG....",
        "readme.txt": "hello",
        "setup.exe": b"MZ....",
        "../escape.stl": _stl_bytes(),
        "__MACOSX/._cube.obj": "junk",
    })
    found = fetch.unpack(z)
    names = sorted(os.path.relpath(os.path.join(r, f), found["folder"]).replace(os.sep, "/")
                   for r, _, fs in os.walk(found["folder"]) for f in fs)
    assert names == [fetch.DONE_MARK, "model/cube.mtl", "model/cube.obj", "model/tex.png"]
    assert [m["name"] for m in found["models"]] == ["model/cube.obj"]
    assert found["suggested"] == found["models"][0]["path"]
    assert found["skipped"] == 4
    assert found["folder"].startswith(str(fetch.imports_folder()))
    assert not os.path.exists(os.path.join(os.path.dirname(found["folder"]), "escape.stl"))


def test_the_same_zip_unpacks_to_the_same_folder_once(tmp_path):
    z = _zip(tmp_path / "one.zip", {"a.stl": _stl_bytes()})
    first = fetch.unpack(z)
    marker = os.path.join(first["models"][0]["path"])
    os.utime(marker, (1, 1))           # untouched by a second open: it is not unpacked again
    second = fetch.unpack(z)
    assert second["folder"] == first["folder"]
    assert os.path.getmtime(marker) == 1


def test_a_changed_zip_unpacks_again(tmp_path):
    z = tmp_path / "one.zip"
    _zip(z, {"a.stl": _stl_bytes()})
    first = fetch.unpack(str(z))
    _zip(z, {"a.stl": _stl_bytes(20.0), "b.stl": _stl_bytes()})
    os.utime(z, (time.time() + 5, time.time() + 5))
    second = fetch.unpack(str(z))
    assert second["folder"] != first["folder"]
    assert len(second["models"]) == 2


def test_no_model_in_the_zip_says_so_and_mentions_zips_inside(tmp_path):
    z = _zip(tmp_path / "none.zip", {"readme.txt": "x", "inner.zip": b"PK"})
    with pytest.raises(fetch.FetchError, match="no model.*other ZIP"):
        fetch.unpack(z)


def test_not_a_zip(tmp_path):
    p = tmp_path / "bad.zip"
    p.write_bytes(b"this is not a zip")
    with pytest.raises(fetch.FetchError, match="not a ZIP"):
        fetch.unpack(str(p))


def test_password_protected_zip_is_refused(tmp_path):
    z = tmp_path / "locked.zip"
    _zip(z, {"a.stl": _stl_bytes()}, compression=zipfile.ZIP_STORED)
    data = bytearray(z.read_bytes())
    for sig, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        i = data.find(sig)
        data[i + at] |= 0x1
    z.write_bytes(bytes(data))
    with pytest.raises(fetch.FetchError, match="password"):
        fetch.unpack(str(z))


def test_zip_bomb_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "RATIO_FLOOR", 1024)
    z = _zip(tmp_path / "bomb.zip", {"a.stl": b"\0" * (2 * 1024 ** 2)})
    with pytest.raises(fetch.FetchError, match="fill a disk"):
        fetch.unpack(z)
    assert not [n for n in os.listdir(fetch.imports_folder()) if n.startswith("bomb")]


def test_too_much_unpacked_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "MAX_TOTAL_BYTES", 1000)
    z = _zip(tmp_path / "big.zip", {"a.stl": _stl_bytes(), "b.stl": _stl_bytes()})
    with pytest.raises(fetch.FetchError, match="unpacked"):
        fetch.unpack(z)


def test_pick(tmp_path):
    z = _zip(tmp_path / "many.zip", {"parts/a.stl": _stl_bytes(), "parts/b.stl": _stl_bytes(),
                                       "c.glb": b"glTF"})
    found = fetch.unpack(z)
    with pytest.raises(fetch.ChooseModel) as info:
        fetch.pick(found)
    assert "3 models" in str(info.value) and info.value.found is found
    assert fetch.pick(found, "PARTS/A.STL").endswith(os.path.join("parts", "a.stl"))
    assert fetch.pick(found, "b.stl").endswith(os.path.join("parts", "b.stl"))
    with pytest.raises(fetch.FetchError, match="no model called"):
        fetch.pick(found, "z.stl")
    assert found["suggested"].endswith("c.glb")
    assert isinstance(fetch.ChooseModel("x", {}), ValidationError)


def test_resolve_leaves_other_files_alone(tmp_path):
    assert fetch.resolve(str(tmp_path / "a.stl")) == str(tmp_path / "a.stl")


def test_tidy_removes_old_and_keeps_what_is_asked(appdata):
    imports, downloads = fetch.imports_folder(), fetch.downloads_folder()
    old_dir = os.path.join(imports, "old-1")
    os.makedirs(old_dir)
    open(os.path.join(old_dir, "a.stl"), "wb").write(b"x" * 10)
    kept_dir = os.path.join(imports, "kept-1")
    os.makedirs(kept_dir)
    new_file = os.path.join(downloads, "new.stl")
    open(new_file, "wb").write(b"y")
    long_ago = time.time() - 90 * 86400
    os.utime(old_dir, (long_ago, long_ago))
    os.utime(kept_dir, (long_ago, long_ago))
    assert fetch.tidy(keep=[kept_dir]) == 1
    assert not os.path.exists(old_dir) and os.path.exists(kept_dir) and os.path.exists(new_file)


def test_tidy_keeps_under_the_byte_cap_oldest_first(appdata, monkeypatch):
    monkeypatch.setattr(fetch, "KEEP_BYTES", 15)
    d = fetch.downloads_folder()
    for i, name in enumerate(("a.stl", "b.stl", "c.stl")):
        p = os.path.join(d, name)
        open(p, "wb").write(b"x" * 10)
        os.utime(p, (time.time() - 3 * 86400 + i,) * 2)      # not used for days
    fetch.tidy()
    assert sorted(os.listdir(d)) == ["c.stl"]


# ---------------------------------------------------------------------- links
@pytest.mark.parametrize("url, want", [
    ("https://www.dropbox.com/s/abc/model.stl?dl=0", "https://www.dropbox.com/s/abc/model.stl?dl=1"),
    ("https://www.dropbox.com/scl/fi/x/m.zip?rlkey=k&dl=0", "https://www.dropbox.com/scl/fi/x/m.zip?rlkey=k&dl=1"),
    ("https://github.com/me/repo/blob/main/models/a.stl",
     "https://raw.githubusercontent.com/me/repo/main/models/a.stl"),
    ("https://drive.google.com/file/d/1AbC-x_9/view?usp=sharing",
     "https://drive.google.com/uc?export=download&id=1AbC-x_9"),
    ("  example.com/m.stl ", "https://example.com/m.stl"),
    ('"https://example.com/m.glb"', "https://example.com/m.glb"),
    ("https://example.com/m.glb", "https://example.com/m.glb"),
])
def test_tidy_link(url, want):
    assert fetch.tidy_link(url) == want


@pytest.mark.parametrize("url", ["http://127.0.0.1/a.stl", "http://localhost:8188/view?x=1",
                                 "http://192.168.1.1/a.stl", "http://10.0.0.5/a.stl", "http://[::1]/a.stl",
                                 "http://169.254.169.254/latest", "http://0.0.0.0/a.stl"])
def test_local_addresses_are_refused(url):
    with pytest.raises(fetch.FetchError, match="local network"):
        fetch._check_address(url)


@pytest.mark.parametrize("url", ["file:///C:/Windows/win.ini", "ftp://example.com/a.stl", "C:\\a.stl",
                                 "javascript:alert(1)"])
def test_only_web_links(url):
    with pytest.raises(fetch.FetchError, match="Only web links"):
        fetch._check_address(url)


def test_sniff_and_names():
    assert fetch.sniff(b"glTF\x02\x00") == ".glb"
    assert fetch.sniff(b"PK\x03\x04rest") == ".zip"
    assert fetch.sniff(b"Kaydara FBX Binary  \x00") == ".fbx"
    assert fetch.sniff(b"BLENDER-v300") == ".blend"
    assert fetch.sniff(b"ply\nformat ascii") == ".ply"
    assert fetch.sniff(b"solid cube") is None
    assert fetch.settle_name("thing.stl", b"PK\x03\x04") == ("thing.zip", ".zip")
    assert fetch.settle_name("thing.3mf", b"PK\x03\x04") == ("thing.3mf", ".3mf")
    assert fetch.settle_name("download", b"glTF") == ("download.glb", ".glb")
    assert fetch.settle_name("a.stl", b"solid a") == ("a.stl", ".stl")
    assert fetch.looks_like_page(b"<!DOCTYPE html><html>")
    assert fetch.looks_like_page(b"\xef\xbb\xbf\n <html lang=en>")
    assert fetch.looks_like_page(b"anything", "text/html; charset=utf-8")
    assert not fetch.looks_like_page(b"solid cube", "application/octet-stream")


class _Handler(http.server.BaseHTTPRequestHandler):
    routes = {}

    def do_GET(self):
        status, headers, body = self.routes.get(self.path, (404, {}, b"no"))
        if callable(body):
            body = body()
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        if "Content-Length" not in headers:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def server(monkeypatch):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real = fetch._public
    # Only the test server's own address is let through; every other check stays real.
    monkeypatch.setattr(fetch, "_public", lambda ip: str(ip) == "127.0.0.1" or real(ip))
    _Handler.routes = {}
    yield f"http://127.0.0.1:{srv.server_port}", _Handler.routes
    srv.shutdown()
    srv.server_close()


def test_download_a_model(server):
    base, routes = server
    data = _stl_bytes()
    routes["/files/cube.stl"] = (200, {"Content-Type": "application/octet-stream"}, data)
    seen = []
    got = fetch.download(base + "/files/cube.stl", progress=lambda r, t: seen.append((r, t)))
    assert got["name"] == "cube.stl" and got["size"] == len(data)
    assert open(got["path"], "rb").read() == data
    # A folder of its own under downloads, so the file keeps its name.
    assert os.path.dirname(os.path.dirname(got["path"])) == fetch.downloads_folder()
    assert os.path.basename(got["path"]) == "cube.stl"
    assert seen[-1] == (len(data), len(data))


def test_download_names_from_the_header_and_the_bytes(server):
    base, routes = server
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.stl", _stl_bytes())
    routes["/get?id=7"] = (200, {"Content-Disposition": 'attachment; filename="pack.stl"'}, buf.getvalue())
    got = fetch.download(base + "/get?id=7")
    assert got["name"] == "pack.zip" and got["path"].endswith("pack.zip")


def test_a_web_page_is_explained_not_opened(server):
    base, routes = server
    routes["/model/123"] = (200, {"Content-Type": "text/html"}, b"<!doctype html><title>x</title>")
    with pytest.raises(fetch.FetchError, match="web page"):
        fetch.download(base + "/model/123")
    assert not os.listdir(fetch.downloads_folder())


def test_unknown_file_type_is_refused(server):
    base, routes = server
    routes["/doc.pdf"] = (200, {}, b"%PDF-1.7")
    with pytest.raises(fetch.FetchError, match="cannot open"):
        fetch.download(base + "/doc.pdf")


def test_too_large_is_refused_before_downloading(server, monkeypatch):
    base, routes = server
    monkeypatch.setattr(fetch, "MAX_DOWNLOAD_BYTES", 100)
    routes["/big.stl"] = (200, {}, _stl_bytes())
    with pytest.raises(fetch.FetchError, match="more than Meshwright downloads"):
        fetch.download(base + "/big.stl")


def test_http_errors_are_explained(server):
    base, _ = server
    with pytest.raises(fetch.FetchError, match="404"):
        fetch.download(base + "/missing.stl")


def test_a_redirect_to_the_local_network_is_refused(server):
    base, routes = server
    routes["/go.stl"] = (302, {"Location": "http://192.168.0.1/a.stl"}, b"")
    with pytest.raises(fetch.FetchError, match="local network"):
        fetch.download(base + "/go.stl")


def test_cancel_leaves_nothing(server, monkeypatch):
    base, routes = server
    monkeypatch.setattr(fetch, "CHUNK", 64)
    routes["/c.stl"] = (200, {}, _stl_bytes())
    with pytest.raises(fetch.FetchError, match="cancelled"):
        fetch.download(base + "/c.stl", cancelled=lambda: True)
    assert not os.listdir(fetch.downloads_folder())


# ---------------------------------------------------------------------- opening
def test_workspace_opens_the_model_in_a_zip(tmp_path):
    ws = Workspace(log=None, progress=None, autosave=False,
                   policy=MemoryPolicy(total=96 * GIB, available=80 * GIB), background=False)
    single = _zip(tmp_path / "single.zip", {"cube.stl": _stl_bytes()})
    res = ws.open(single, target="new")
    assert res["success"] and res["stats"]["face_count"] == 12
    many = _zip(tmp_path / "many.zip", {"a.stl": _stl_bytes(), "b.stl": _stl_bytes(20.0)})
    with pytest.raises(fetch.ChooseModel):
        ws.open(many, target="new")
    res = ws.open(many, target="new_tab", model="b.stl")
    assert res["success"]
    again = ws.open(single, target="new")
    assert again.get("focused_existing")


def test_peek_and_the_open_dialog_preview(tmp_path):
    from engine import quicklook
    many = _zip(tmp_path / "many.zip", {"parts/a.stl": _stl_bytes(), "b.glb": b"glTF", "x.txt": "x",
                                        "../up.stl": _stl_bytes()})
    assert fetch.peek(many) == ["b.glb", "parts/a.stl"]
    assert "2 models (b.glb, parts/a.stl)" in quicklook.look(many)["note"]
    one = _zip(tmp_path / "one.zip", {"a.stl": _stl_bytes()})
    assert "holding a.stl" in quicklook.look(one)["note"]
    none = _zip(tmp_path / "none.zip", {"x.txt": "x"})
    assert "no model" in quicklook.look(none)["note"]
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"nope")
    assert fetch.peek(str(bad)) == []
    assert not os.listdir(fetch.imports_folder())          # looking unpacks nothing


def test_history_remembers_the_zip_not_the_unpacked_copy(tmp_path):
    z = _zip(tmp_path / "keep.zip", {"a.stl": _stl_bytes()})
    model = fetch.unpack(z)["models"][0]["path"]
    assert os.path.normcase(fetch.origin(model)) == os.path.normcase(os.path.abspath(z))
    other = str(tmp_path / "plain.stl")
    assert fetch.origin(other) == other
    os.remove(z)
    assert fetch.origin(model) == model          # the ZIP is gone: the copy is what there is



def test_what_a_file_is_comes_from_its_name_on_disk(tmp_path):
    z = _zip(tmp_path / "kinds.zip", {"m.stl": _stl_bytes(), "e" * 130 + ".stl.exe": b"MZ"})
    found = fetch.unpack(z)
    assert [m["name"] for m in found["models"]] == ["m.stl"] and found["skipped"] == 1


def test_names_too_long_for_windows_are_explained(tmp_path):
    z = _zip(tmp_path / "deep.zip", {"/".join(["d" * 100] * 3) + "/m.stl": _stl_bytes()})
    with pytest.raises(fetch.FetchError, match="too long"):
        fetch.unpack(z)
    assert not [n for n in os.listdir(fetch.imports_folder()) if "part" in n]


def _imports_of_length(monkeypatch, tmp_path, length):
    """An imports folder whose path is `length` characters: what is left for the names follows from it."""
    pad = length - len(str(tmp_path)) - 1
    if pad < 1:
        pytest.skip("the test folder's own path is too long")
    folder = tmp_path / ("i" * pad)
    folder.mkdir()
    monkeypatch.setattr(fetch, "imports_folder", lambda: str(folder))


def test_a_tripo_zip_with_a_very_long_texture_name_opens(tmp_path, monkeypatch):
    """20 of 186 real ZIPs were refused: a texture's 120-character name beside the ZIP's own."""
    _imports_of_length(monkeypatch, tmp_path, 160)
    long = "tripo.fbm/" + "n" * 36 + "_Metallic.jpg"                     # 59 characters
    z = _zip(tmp_path / ("a figure with quite a long name of its own 3d model" + ".zip"), {"m.stl": _stl_bytes(), long: b"x"})
    found = fetch.unpack(z)
    assert found["left_out"] == 0 and os.path.isfile(os.path.join(found["folder"], *long.split("/")))
    assert all(len(os.path.join(root, f)) <= fetch.PATH_LIMIT for root, _, files in os.walk(found["folder"]) for f in files)
    assert fetch.unpack(z)["folder"] == found["folder"]                    # the same place the second time


def test_a_texture_that_cannot_fit_is_left_out_and_said(tmp_path, monkeypatch):
    _imports_of_length(monkeypatch, tmp_path, 160)
    z = _zip(tmp_path / "f.zip", {"m.stl": _stl_bytes(), "t.fbm/" + "n" * 100 + ".jpg": b"x", "t.fbm/a.jpg": b"x"})
    found = fetch.unpack(z)
    assert [m["name"] for m in found["models"]] == ["m.stl"] and found["left_out"] == 1
    assert os.path.isfile(os.path.join(found["folder"], "t.fbm", "a.jpg"))
    assert fetch.unpack(z)["left_out"] == 1


def test_tidy_removes_old_leftovers_but_not_lookalikes(appdata):
    d = fetch.downloads_folder()
    old = time.time() - 3 * 86400
    for name in ("x.stl.part-12-34", "y.part", "body.part1.stl"):
        p = os.path.join(d, name)
        open(p, "wb").write(b"x")
        os.utime(p, (old, old))
    fetch.tidy()
    assert sorted(os.listdir(d)) == ["body.part1.stl"]


def test_tidy_does_not_pull_a_model_used_today(appdata, monkeypatch):
    monkeypatch.setattr(fetch, "KEEP_BYTES", 5)
    d = fetch.downloads_folder()
    p = os.path.join(d, "open.stl")
    open(p, "wb").write(b"x" * 10)
    os.utime(p, (time.time() - 40 * 86400,) * 2)
    fetch.touch(p)                                  # opened again today
    fetch.tidy()
    assert os.path.exists(p)


def test_links_with_spaces_and_accents_are_written_for_the_web():
    assert fetch.tidy_link("https://site.com/my model.stl") == "https://site.com/my%20model.stl"
    assert fetch.tidy_link("https://site.com/modèle.stl") == "https://site.com/mod%C3%A8le.stl"
    assert fetch.tidy_link("https://site.com/a%20b.stl?x=1&y=2") == "https://site.com/a%20b.stl?x=1&y=2"
    assert fetch.tidy_link("https://notdropbox.com/a.stl?dl=0") == "https://notdropbox.com/a.stl?dl=0"
    assert fetch.tidy_link("https://drive.google.com/open?id=AbC_1") == \
        "https://drive.google.com/uc?export=download&id=AbC_1"


def test_a_bad_port_is_explained():
    with pytest.raises(fetch.FetchError, match="not a web address"):
        fetch._check_address("https://example.com:99999/a.stl")


def test_nat64_and_unreadable_addresses_count_as_local():
    import ipaddress
    assert not fetch._public(ipaddress.ip_address("64:ff9b::7f00:1"))
    assert not fetch._public(ipaddress.ip_address("::ffff:192.168.1.1"))
    assert fetch._public(ipaddress.ip_address("8.8.8.8"))


def test_the_connection_goes_to_the_address_that_was_checked(monkeypatch):
    answers = iter([[(2, 1, 6, "", ("8.8.8.8", 80))], [(2, 1, 6, "", ("127.0.0.1", 80))]])
    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: next(answers))
    assert fetch._vetted_ip("rebind.example", 80) == "8.8.8.8"
    with pytest.raises(fetch.FetchError, match="local network"):
        fetch._vetted_ip("rebind.example", 80)


def test_a_3mf_without_a_name_stays_a_3mf():
    head = b"PK\x03\x04" + b"\0" * 26 + b"[Content_Types].xml"
    assert fetch.settle_name("download", head) == ("download.3mf", ".3mf")


def test_a_lone_gltf_that_needs_other_files_is_explained(server):
    base, routes = server
    routes["/m.gltf"] = (200, {}, b'{"asset":{"version":"2.0"},"buffers":[{"uri":"m.bin","byteLength":4}]}')
    with pytest.raises(fetch.FetchError, match="several files"):
        fetch.download(base + "/m.gltf")
    assert not os.listdir(fetch.downloads_folder())
    routes["/e.gltf"] = (200, {}, b'{"asset":{"version":"2.0"},"buffers":[{"uri":"data:application/octet-stream;base64,AAAA"}]}')
    assert fetch.download(base + "/e.gltf")["name"] == "e.gltf"


def test_drive_pages_get_the_drive_advice(server):
    base, routes = server
    routes["/uc"] = (200, {"Content-Type": "text/html"}, b"<html>virus scan</html>")
    real = fetch._page_advice
    seen = []
    fetch._page_advice = lambda host: seen.append(host) or real(host)
    try:
        with pytest.raises(fetch.FetchError):
            fetch.download(base + "/uc")
    finally:
        fetch._page_advice = real
    assert "Google Drive" in real("drive.google.com drive.usercontent.google.com")


def test_history_knows_which_model_came_out_of_the_zip(tmp_path):
    z = _zip(tmp_path / "set.zip", {"figure/bust.glb": b"glTF", "base.stl": _stl_bytes()})
    found = fetch.unpack(z)
    bust = next(m["path"] for m in found["models"] if m["name"] == "figure/bust.glb")
    source, model = fetch.source_of(bust)
    assert os.path.normcase(source) == os.path.normcase(os.path.abspath(z))
    assert model == "figure/bust.glb"
    plain = str(tmp_path / "plain.stl")
    assert fetch.source_of(plain) == (plain, None)
    os.remove(z)
    assert fetch.source_of(bust) == (bust, None)


def test_has_models_reads_only_the_table_of_contents_and_remembers(tmp_path, monkeypatch):
    yes = _zip(tmp_path / "yes.zip", {"a.stl": _stl_bytes()})
    no = _zip(tmp_path / "no.zip", {"readme.txt": "x", "photo.png": b"png"})
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"not a zip")
    assert fetch.has_models(yes) is True
    assert fetch.has_models(no) is False
    assert fetch.has_models(str(bad)) is False
    assert fetch.has_models(str(tmp_path / "gone.zip")) is False
    calls = []
    monkeypatch.setattr(fetch, "peek", lambda p: calls.append(p) or [])
    assert fetch.has_models(yes) is True, "remembered, not read again"
    assert not calls
    assert not os.listdir(fetch.imports_folder())          # nothing unpacked


def test_a_zip_locked_for_a_moment_is_offered_and_asked_again(tmp_path, monkeypatch):
    no = _zip(tmp_path / "busy.zip", {"readme.txt": "x"})
    real = fetch.zipfile.ZipFile

    def locked(*a, **k):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(fetch.zipfile, "ZipFile", locked)
    assert fetch.has_models(no) is True, "offered while it cannot be read"
    assert fetch.known_models(no, os.stat(no)) is None, "and not remembered"
    monkeypatch.setattr(fetch.zipfile, "ZipFile", real)
    assert fetch.has_models(no) is False
    assert fetch.known_models(no, os.stat(no)) is False
