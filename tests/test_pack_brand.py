"""
A model pack's background picture and logo: chosen once, kept between runs until
replaced, copied into every pack and shown on its pages, and reachable over MCP.
"""
import json
import os

import pytest
from PIL import Image

from engine import pack_brand as PB
from tests.test_model_pack import _data_url, textured_service  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def own_app_data(tmp_path, monkeypatch):
    """Each test gets its own Meshwright folder, so one test's logo is not another's."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    return tmp_path / "appdata"


def _picture(path, size=(800, 450), colour=(30, 90, 200), mode="RGB"):
    Image.new(mode, size, colour).save(path)
    return str(path)


# ---------------------------------------------------------------- choosing and keeping
def test_nothing_is_set_at_first():
    found = PB.state()
    assert found["background"] is None and found["logo"] is None
    assert found["corners"] == ["top-left", "top-right", "bottom-left", "bottom-right"]


def test_a_background_is_kept_between_runs_until_replaced(tmp_path, own_app_data):
    PB.set_background(_picture(tmp_path / "studio.png"))
    found = PB.state()
    assert found["background"]["name"] == "studio.png" and found["background"]["width"] == 800
    assert os.path.isfile(found["background"]["path"])
    # A new run reads the same settings file: still there.
    stored = json.loads((own_app_data / "Meshwright" / "settings.json").read_text(encoding="utf-8"))
    assert stored["pack_brand"]["background"]["file"] == "background.jpg"
    # Replaced by the next one chosen.
    PB.set_background(_picture(tmp_path / "beach.jpg", (300, 600), (200, 180, 120)))
    assert PB.state()["background"]["name"] == "beach.jpg" and PB.state()["background"]["height"] == 600


def test_a_huge_background_is_kept_at_a_size_pictures_use(tmp_path):
    PB.set_background(_picture(tmp_path / "big.png", (6000, 3000)))
    assert max(PB.state()["background"]["width"], PB.state()["background"]["height"]) == PB.BACKGROUND_MAX_PX


def test_a_see_through_background_is_flattened_onto_white(tmp_path):
    PB.set_background(_picture(tmp_path / "clear.png", (100, 100), (0, 0, 0, 0), "RGBA"))
    with Image.open(PB.state()["background"]["path"]) as image:
        assert image.mode == "RGB" and image.getpixel((50, 50))[0] > 240


def test_the_logo_keeps_its_see_through_parts_and_where_it_goes(tmp_path):
    found = PB.set_logo(_picture(tmp_path / "logo.png", (400, 200), (255, 0, 0, 128), "RGBA"),
                        corner="Top Left", size=0.2, opacity=0.5)
    logo = found["logo"]
    assert (logo["corner"], logo["size"], logo["opacity"]) == ("top-left", 0.2, 0.5)
    with Image.open(logo["path"]) as image:
        assert image.mode == "RGBA" and image.getpixel((10, 10))[3] == 128
    # Moved without choosing the picture again; what is not given is kept.
    moved = PB.set_logo(corner="bottom-left")["logo"]
    assert (moved["corner"], moved["size"], moved["opacity"], moved["name"]) == ("bottom-left", 0.2, 0.5, "logo.png")


def test_a_logo_starts_small_in_the_bottom_right_as_a_watermark(tmp_path):
    logo = PB.set_logo(_picture(tmp_path / "mark.png"))["logo"]
    assert (logo["corner"], logo["size"], logo["opacity"]) == ("bottom-right", PB.DEFAULT_SIZE, PB.DEFAULT_OPACITY)


def test_mistakes_are_explained(tmp_path):
    with pytest.raises(PB.BrandError, match="no logo yet"):
        PB.set_logo(corner="top-left")
    with pytest.raises(PB.BrandError, match="no file at"):
        PB.set_background(str(tmp_path / "missing.png"))
    (tmp_path / "notes.txt").write_text("hello")
    with pytest.raises(PB.BrandError, match="not a picture"):
        PB.set_background(str(tmp_path / "notes.txt"))
    PB.set_logo(_picture(tmp_path / "mark.png"))
    with pytest.raises(PB.BrandError, match="corners"):
        PB.set_logo(corner="middle")
    with pytest.raises(PB.BrandError, match="between 0.04 and 0.35"):
        PB.set_logo(size=2)
    with pytest.raises(PB.BrandError, match="background, logo or both"):
        PB.clear("everything")


def test_a_pasted_picture_works_like_a_file():
    found = PB.set_background(_data_url(Image.new("RGB", (64, 32), "green")))
    assert found["background"]["name"] == "pasted background" and found["background"]["width"] == 64


def test_clearing_removes_only_what_was_asked(tmp_path):
    PB.set_background(_picture(tmp_path / "b.png"))
    PB.set_logo(_picture(tmp_path / "l.png"))
    assert PB.clear("logo")["logo"] is None and PB.state()["background"] is not None
    assert not os.path.exists(os.path.join(PB.folder(), "logo.png"))
    found = PB.clear()
    assert found["background"] is None and found["logo"] is None


@pytest.mark.parametrize("corner, expected", [
    ("top-left", (32, 32)), ("top-right", (1920 - 32 - 259, 32)),
    ("bottom-left", (32, 1080 - 32 - 130)), ("bottom-right", (1920 - 32 - 259, 1080 - 32 - 130))])
def test_the_logo_sits_in_its_corner_at_its_size(corner, expected):
    # A 2:1 logo at 0.24 of a 1080-tall picture: its long side 259 px (0.24 x 1080 = 259.2),
    # its own shape kept, 32 px (3% of 1080) in from the two edges of its corner.
    assert PB.placement(1920, 1080, 400, 200, corner, 0.24) == expected + (259, 130)


def test_a_logo_is_the_same_size_on_wide_and_tall_pictures():
    wide = PB.placement(3840, 2160, 300, 300, "bottom-right", 0.12)
    tall = PB.placement(2160, 2700, 300, 300, "bottom-right", 0.12)
    assert wide[2] == tall[2] == round(0.12 * 2160)


# ---------------------------------------------------------------- in a pack
def test_a_pack_carries_the_brand_in_its_folder_and_pages(textured_service, tmp_path):  # noqa: F811
    svc = textured_service
    svc.set_pack_background(_picture(tmp_path / "back.png"))
    svc.set_pack_logo(_picture(tmp_path / "logo.png", (200, 100), (250, 250, 250, 255), "RGBA"), "top-right", 0.15, 0.7)

    out = tmp_path / "out"
    out.mkdir()
    pack = svc.pack_start(str(out), models=False)["pack"]
    assert set(pack["brand"]) == {"background", "logo"}
    assert pack["brand"]["logo"]["corner"] == "top-right" and pack["brand"]["background"]["path"] == "brand/background.jpg"
    root = pack["folder"]
    svc.pack_finish(False)

    assert os.path.isfile(os.path.join(root, "brand", "background.jpg"))
    assert os.path.isfile(os.path.join(root, "brand", "logo.png"))
    index = open(os.path.join(root, "index.html"), encoding="utf-8").read()
    assert "brand/logo.png" in index and "brand/background.jpg" in index
    preview = open(os.path.join(root, "web", "preview-3d.html"), encoding="utf-8").read()
    # Inside the page, so double-clicking it still shows them.
    assert "data:image/jpeg;base64," in preview and "data:image/png;base64," in preview
    assert "top:" in preview and "right:" in preview and "opacity:0.70" in preview
    readme = open(os.path.join(root, "README.txt"), encoding="utf-8").read()
    assert "brand/" in readme and "logo.png" in readme


def test_a_plain_colour_chosen_for_one_pack_leaves_the_picture_out(textured_service, tmp_path):  # noqa: F811
    svc = textured_service
    svc.set_pack_background(_picture(tmp_path / "back.png"))
    svc.set_pack_logo(_picture(tmp_path / "logo.png"))
    out = tmp_path / "out"
    out.mkdir()
    pack = svc.pack_start(str(out), models=False, background_picture=False)["pack"]
    assert set(pack["brand"]) == {"logo"}
    root = pack["folder"]
    svc.pack_finish(False)
    assert not os.path.exists(os.path.join(root, "brand", "background.jpg"))
    assert "brand/background.jpg" not in open(os.path.join(root, "index.html"), encoding="utf-8").read()
    # Still remembered for the next pack.
    assert svc.pack_brand()["brand"]["background"] is not None


def test_a_pack_without_a_brand_is_as_before(textured_service, tmp_path):  # noqa: F811
    pack = textured_service.pack_start(str(tmp_path), models=False)["pack"]
    assert pack["brand"] == {}
    root = pack["folder"]
    textured_service.pack_finish(False)
    assert not os.path.exists(os.path.join(root, "brand"))
    preview = open(os.path.join(root, "web", "preview-3d.html"), encoding="utf-8").read()
    assert "brandlogo" not in preview and "{brand" not in preview


def test_the_service_gives_the_pictures_for_drawing_only_when_asked(textured_service, tmp_path):  # noqa: F811
    from engine.service import ServiceError
    svc = textured_service
    svc.set_pack_logo(_picture(tmp_path / "logo.png"))
    assert "data" not in svc.pack_brand()["brand"]["logo"]
    assert svc.pack_brand(True)["brand"]["logo"]["data"].startswith("data:image/png;base64,")
    with pytest.raises(ServiceError, match="corners"):
        svc.set_pack_logo(corner="centre")
    assert svc.clear_pack_brand("logo")["brand"]["logo"] is None


# ---------------------------------------------------------------- over MCP
def test_mcp_sets_shows_and_clears_the_brand(tmp_path):
    pytest.importorskip("mcp")
    from tests.test_mcp_server import _json, _session

    back, logo = _picture(tmp_path / "b.png"), _picture(tmp_path / "l.png")

    async def work(client):
        out = [await _json(client, "set_pack_branding", {"background_path": back, "logo_path": logo,
                                                          "logo_corner": "top-left", "logo_size": 0.1}),
               await _json(client, "pack_branding"),
               await _json(client, "set_pack_branding", {"logo_opacity": 0.9}),
               await _json(client, "set_pack_branding", {"logo_corner": "middle"}),
               await _json(client, "clear_pack_branding")]
        return out

    made, shown, stronger, bad, cleared = _session(work)
    assert made["success"], made
    assert shown["brand"]["background"]["name"] == "b.png" and shown["brand"]["logo"]["corner"] == "top-left"
    assert stronger["brand"]["logo"]["opacity"] == 0.9 and stronger["brand"]["logo"]["size"] == 0.1
    assert not bad["success"] and "corners" in bad["error"]
    assert cleared["brand"]["logo"] is None and cleared["brand"]["background"] is None


def test_a_refused_logo_call_leaves_the_logo_that_was_there(tmp_path):
    PB.set_logo(_picture(tmp_path / "wide.png", (400, 100), (255, 0, 0), "RGBA"))
    with pytest.raises(PB.BrandError, match="corners"):
        PB.set_logo(_picture(tmp_path / "tall.png", (100, 400), (0, 0, 255), "RGBA"), corner="middle")
    now = PB.state()["logo"]
    on_disk = Image.open(now["path"])
    assert on_disk.size == (now["width"], now["height"]) == (400, 100)
    assert on_disk.convert("RGB").getpixel((5, 5)) == (255, 0, 0)


def test_a_phone_photo_is_kept_the_way_up_it_was_taken(tmp_path):
    # Stored 400 x 300 with a note saying "turn me a quarter": every viewer shows it 300 x 400.
    photo = tmp_path / "phone.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (400, 300), (10, 120, 10)).save(photo, exif=exif)
    background = PB.set_background(str(photo))["background"]
    assert (background["width"], background["height"]) == (300, 400)
