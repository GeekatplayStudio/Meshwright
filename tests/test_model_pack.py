"""The model pack: model files, pictures, turntable and web preview written into one new folder."""
import base64
import io
import os
import zipfile

import numpy as np
import pytest
import trimesh
from PIL import Image

from engine import model_pack as MP
from engine.service import MeshService


def _data_url(image: Image.Image, fmt="PNG") -> str:
    buf = io.BytesIO()
    image.save(buf, format=fmt)
    mime = "image/png" if fmt == "PNG" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _frame(i, size):
    """A frame with something moving in it, so the encoder has real work to do."""
    w, h = size
    a = np.zeros((h, w, 3), np.uint8)
    a[..., 0] = np.linspace(40, 220, w, dtype=np.uint8)[None, :]
    x = int((i * 37) % (w - 80))
    a[h // 3:h // 3 + 80, x:x + 80] = (250, 200, 30)
    return Image.fromarray(a)


@pytest.fixture
def textured_service():
    svc = MeshService(autosave=False)
    mesh = trimesh.creation.icosphere(subdivisions=4, radius=20.0)
    from engine.texture import unwrap_corner_uv
    uv, _ = unwrap_corner_uv(mesh)
    svc.materials.set_material_maps({"albedo": Image.new("RGB", (256, 256), (180, 60, 40))})
    svc._commit(mesh, "init", guard=False, uv=uv)
    return svc


def test_a_pack_folder_is_new_every_time_and_never_reused(tmp_path):
    a = MP.PackWriter(str(tmp_path), "Robot: v2?")
    b = MP.PackWriter(str(tmp_path), "Robot: v2?")
    assert os.path.basename(a.root) == "Robot_ v2_ - model pack"
    assert os.path.basename(b.root) == "Robot_ v2_ - model pack (2)"


def test_a_missing_folder_is_refused_plainly(tmp_path):
    with pytest.raises(MP.PackError, match="does not exist"):
        MP.PackWriter(str(tmp_path / "nope"), "model")


def test_pictures_are_saved_as_png_in_their_shape_folder(tmp_path):
    pack = MP.PackWriter(str(tmp_path), "m")
    shot = Image.new("RGBA", (64, 36), (10, 20, 30, 0))
    path = pack.add_picture("landscape", "front-right", _data_url(shot))
    assert path.endswith(os.path.join("pictures", "landscape-16x9", "02-front-right.png"))
    back = Image.open(path)
    assert back.mode == "RGBA" and back.getpixel((0, 0))[3] == 0          # transparency kept
    with pytest.raises(MP.PackError):
        pack.add_picture("landscape", "front", "data:image/png;base64,bm90IGEgcGljdHVyZQ==")


def test_a_turntable_becomes_an_mp4_a_webp_and_a_gif(tmp_path, monkeypatch):
    monkeypatch.setitem(MP.VIDEO_SHAPES, "16x9", (320, 180))
    pack = MP.PackWriter(str(tmp_path), "m")
    begun = pack.begin_video("16x9")
    assert begun["frames"] == MP.FPS * MP.TURN_SECONDS
    for i in range(30):
        pack.add_frame("16x9", _data_url(_frame(i, (320, 180)), "JPEG"))
    info = pack.end_video("16x9")
    files = dict(info["files"])
    assert set(files) >= {"WebP", "GIF"}
    gif = Image.open(os.path.join(pack.root, files["GIF"]))
    assert gif.n_frames == 15 and max(gif.size) == MP.GIF_LONG_SIDE        # every other frame
    assert Image.open(os.path.join(pack.root, files["WebP"])).n_frames == 15
    if info["codec"]:
        import cv2
        cap = cv2.VideoCapture(os.path.join(pack.root, files["MP4"]))
        assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 30
        assert (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))) == (320, 180)
        cap.release()


def test_frames_encoded_in_the_view_are_packed_into_a_playable_mp4(textured_service, tmp_path, monkeypatch):
    """The view's encoder sends H.264 frames and the avcC; the pack writes the MP4 from them."""
    cv2 = pytest.importorskip("cv2")
    from engine import mp4_mux
    source = tmp_path / "src.mp4"
    writer = cv2.VideoWriter(str(source), cv2.CAP_MSMF, cv2.VideoWriter_fourcc(*"avc1"), 30, (320, 180))
    if not writer.isOpened():
        pytest.skip("Windows' H.264 encoder is not available here")
    for i in range(20):
        writer.write(cv2.cvtColor(np.asarray(_frame(i, (320, 180))), cv2.COLOR_RGB2BGR))
    writer.release()
    samples, keys, avcc = mp4_mux.read_samples(str(source))

    monkeypatch.setitem(MP.VIDEO_SHAPES, "16x9", (320, 180))
    root = textured_service.pack_start(str(tmp_path), models=False, web=False)["pack"]["folder"]
    begun = textured_service.pack_video_begin("16x9", encoded=True)["video"]
    assert begun["encoded"] and begun["bitrate"] == MP.VIDEO_BITRATE and begun["animation_every"] == 2
    chunks = [{"data": base64.b64encode(s).decode(), "key": i in keys} for i, s in enumerate(samples)]
    for start in range(0, len(chunks), 7):                              # sent in batches, as the view does
        textured_service.pack_chunks("16x9", chunks[start:start + 7])
    for i in range(0, 20, 2):
        textured_service.pack_small_frame("16x9", _data_url(_frame(i, (320, 180)), "JPEG"))
    end = textured_service.pack_video_end("16x9", True, base64.b64encode(avcc).decode())["video"]
    assert end["frames"] == 20 and end["codec"] == "H.264"
    mp4 = os.path.join(root, "turntable", "turntable-16x9.mp4")
    cap = cv2.VideoCapture(mp4)
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 20
    cap.release()
    assert Image.open(os.path.join(root, "turntable", "turntable-16x9.gif")).n_frames == 10


def _encoded_pack(tmp_path, monkeypatch, stretch):
    """Pack a turntable from H.264 frames. With stretch, the frames decode brighter than drawn,
    exactly as an encoder that writes full range without saying so makes them look."""
    cv2 = pytest.importorskip("cv2")
    from engine import mp4_mux
    size = (320, 180)
    source = tmp_path / ("stretched.mp4" if stretch else "honest.mp4")
    writer = cv2.VideoWriter(str(source), cv2.CAP_MSMF, cv2.VideoWriter_fourcc(*"avc1"), 30, size)
    if not writer.isOpened():
        pytest.skip("Windows' H.264 encoder is not available here")
    drawn = [_frame(i, size) for i in range(10)]
    for image in drawn:
        a = np.asarray(image, dtype=np.float32)
        if stretch:
            a = np.clip((a - 16.0) * 255.0 / 219.0, 0, 255)
        writer.write(cv2.cvtColor(a.astype(np.uint8), cv2.COLOR_RGB2BGR))
    writer.release()
    samples, keys, avcc = mp4_mux.read_samples(str(source))
    logged = []
    pack = MP.PackWriter(str(tmp_path), "range-" + str(stretch), log=lambda m, level="info": logged.append(m))
    monkeypatch.setitem(MP.VIDEO_SHAPES, "16x9", size)
    pack.begin_video("16x9", encoded=True)
    pack.add_encoded("16x9", [{"data": base64.b64encode(s).decode(), "key": i in keys} for i, s in enumerate(samples)])
    for image in drawn[::2]:
        pack.add_small_frame("16x9", _data_url(image, "JPEG"))
    pack.end_video("16x9", False, base64.b64encode(avcc).decode())
    return os.path.join(pack.root, "turntable", "turntable-16x9.mp4"), samples, avcc, logged


def test_a_video_whose_colours_come_back_true_is_left_as_the_encoder_made_it(tmp_path, monkeypatch):
    from engine import mp4_mux
    path, samples, avcc, logged = _encoded_pack(tmp_path, monkeypatch, stretch=False)
    _, _, kept = mp4_mux.read_samples(path)
    assert kept == avcc and not any("full brightness" in m for m in logged)


def test_a_video_that_comes_back_too_bright_is_marked_full_range(tmp_path, monkeypatch):
    """The encoder behind the view once wrote light grey 233 that every player showed as 253."""
    cv2 = pytest.importorskip("cv2")
    from engine import mp4_mux
    path, samples, avcc, logged = _encoded_pack(tmp_path, monkeypatch, stretch=True)
    back, _, marked = mp4_mux.read_samples(path)
    assert marked == mp4_mux.avcc_with_full_range(avcc) != avcc
    assert any("full brightness" in m for m in logged)
    cap = cv2.VideoCapture(path)
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 10
    ok, frame = cap.read()
    cap.release()
    assert ok
    drawn = np.asarray(_frame(0, (320, 180)), dtype=np.float32)
    got = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB).astype(np.float32)
    # True colours again. Only mid-tones count: the simulated stretch clipped pure black,
    # which no marking can bring back (a real encoder does not clip).
    mid = (drawn > 30) & (drawn < 225)
    assert np.abs(got - drawn)[mid].mean() < 4.0


def test_a_frame_for_a_turntable_never_started_is_refused(tmp_path):
    pack = MP.PackWriter(str(tmp_path), "m")
    with pytest.raises(MP.PackError, match="not started"):
        pack.add_frame("9x16", _data_url(_frame(0, (90, 160)), "JPEG"))


def test_the_service_writes_model_files_and_a_light_web_copy(textured_service, tmp_path):
    res = textured_service.pack_start(str(tmp_path))
    pack = res["pack"]
    root = pack["folder"]
    labels = [m["label"] for m in pack["models"]]
    assert labels == ["GLB (textured)", "OBJ (textured)", "3MF", "STL"]
    for m in pack["models"]:
        assert os.path.getsize(os.path.join(root, m["path"])) > 0
    assert os.path.exists(os.path.join(root, "model", "obj", os.path.basename(root).split(" - ")[0] + ".obj"))
    web = pack["web"]
    assert web and os.path.exists(os.path.join(root, web["glb"]))
    page = open(os.path.join(root, web["page"]), encoding="utf-8").read()
    assert "data:model/gltf-binary;base64," in page                         # opens by double-click
    back = trimesh.load(os.path.join(root, web["glb"]), force="mesh")
    assert len(back.faces) == web["faces"]
    assert pack["views"][0] == {"name": "front", "azimuth": 0, "elevation": 8}


def test_a_name_given_for_the_pack_replaces_the_files_long_name_everywhere(textured_service, tmp_path):
    textured_service.file_path = str(tmp_path / "tripo_3a5f-44c1-9e0d-4433-ddd-4455.glb")
    (tmp_path / "out").mkdir()
    res = textured_service.pack_start(str(tmp_path / "out"), name="  samurai-model.glb ")
    pack = res["pack"]
    root = pack["folder"]
    assert os.path.basename(root) == "samurai-model - model pack"
    names = [os.path.basename(m["path"]) for m in pack["models"]]
    assert names == ["samurai-model.glb", "samurai-model.obj", "samurai-model.3mf", "samurai-model.stl"]
    assert os.path.basename(pack["web"]["glb"]) == "samurai-model-preview.glb"
    textured_service.pack_finish(False)
    written = [f for _, _, files in os.walk(root) for f in files]
    assert not any("tripo" in f for f in written)
    for page in ("index.html", "README.txt"):
        if os.path.exists(os.path.join(root, page)):
            text = open(os.path.join(root, page), encoding="utf-8").read()
            assert "samurai-model" in text and "tripo" not in text


def test_a_pack_name_is_made_safe_and_empty_keeps_the_files_name():
    assert MP.pack_name("") == "" and MP.pack_name("   ") == ""
    assert MP.pack_name("samurai.STL") == "samurai"
    assert MP.pack_name('my: "dragon"?') == "my_ _dragon__"
    assert MP.pack_name("v1.2 final") == "v1.2 final"            # a dot inside a name is not an extension
    assert len(MP.pack_name("x" * 300)) == 80


def test_the_web_copy_of_a_big_model_is_light(textured_service, tmp_path, monkeypatch):
    from engine import pack_service
    monkeypatch.setattr(pack_service, "WEB_FACES", 1500)
    res = textured_service.pack_start(str(tmp_path), models=False)
    assert res["pack"]["web"]["faces"] <= 1600
    assert res["pack"]["models"] == []


def test_finishing_writes_the_overview_and_a_zip(textured_service, tmp_path, monkeypatch):
    monkeypatch.setitem(MP.VIDEO_SHAPES, "9x16", (90, 160))
    root = textured_service.pack_start(str(tmp_path), models=False)["pack"]["folder"]
    textured_service.pack_picture("portrait", "back", _data_url(Image.new("RGB", (40, 50), "white")))
    textured_service.pack_video_begin("9x16")
    for i in range(6):
        textured_service.pack_frame("9x16", _data_url(_frame(i, (90, 160)), "JPEG"))
    textured_service.pack_video_end("9x16")
    done = textured_service.pack_finish(make_zip=True)["result"]
    assert done["folder"] == root and done["pictures"] == 1
    index = open(os.path.join(root, "index.html"), encoding="utf-8").read()
    assert "pictures/portrait-4x5/05-back.png" in index and "turntable-9x16" in index
    assert "model-viewer" in index
    assert os.path.exists(os.path.join(root, "README.txt"))
    with zipfile.ZipFile(done["zip"]) as z:
        names = z.namelist()
    assert any(n.endswith("index.html") for n in names) and any(n.endswith("05-back.png") for n in names)
    with pytest.raises(MP.PackError):
        textured_service.pack_picture("portrait", "back", "x")              # the pack is closed now


def test_the_mesh_pictures_go_in_their_own_folder_and_on_the_pages(textured_service, tmp_path):
    """The mesh, front and side, on dark grey: asked for by people selling models and retopology."""
    start = textured_service.pack_start(str(tmp_path), models=False, web=False)["pack"]
    root = start["folder"]
    assert [v["name"] for v in start["mesh"]["views"]] == ["front", "right"]
    assert start["mesh"]["views"][1]["azimuth"] == 90, "the side"
    assert start["mesh"]["background"] == MP.MESH_BACKGROUND
    for shape in ("landscape", "portrait"):
        for view in ("front", "right"):
            textured_service.pack_mesh_picture(shape, view, _data_url(Image.new("RGB", (40, 30), "#2b2e33")))
    with pytest.raises(MP.PackError):
        textured_service.pack_mesh_picture("landscape", "top", _data_url(Image.new("RGB", (4, 3))))
    done = textured_service.pack_finish(False)["result"]
    assert done["mesh_pictures"] == 4 and done["pictures"] == 0
    for rel in ("pictures/mesh-16x9/01-front.png", "pictures/mesh-16x9/02-right.png",
                "pictures/mesh-4x5/01-front.png", "pictures/mesh-4x5/02-right.png"):
        assert os.path.exists(os.path.join(root, *rel.split("/"))), rel
    index = open(os.path.join(root, "index.html"), encoding="utf-8").read()
    assert "The mesh, front and side" in index and "pictures/mesh-16x9/02-right.png" in index
    readme = open(os.path.join(root, "README.txt"), encoding="utf-8").read()
    assert "pictures/mesh-16x9" in readme


def test_cancelling_takes_the_half_made_folder_away_and_nothing_else(textured_service, tmp_path):
    keep = tmp_path / "keep.txt"
    keep.write_text("mine")
    root = textured_service.pack_start(str(tmp_path), models=False)["pack"]["folder"]
    assert os.path.isdir(root)
    textured_service.pack_cancel()
    assert not os.path.exists(root) and keep.read_text() == "mine"
