"""
Files dropped on the window (engine/dropped.py): an OBJ dragged with its .mtl and its
texture once opened nothing, because the first file Windows handed over was the .mtl.
"""
import os

from engine import dropped


def _files(tmp_path, *names):
    out = []
    for n in names:
        p = tmp_path / n
        if n.endswith("/"):
            p.mkdir()
        else:
            p.write_bytes(b"x")
        out.append(str(p).rstrip("\\/"))
    return out


def test_an_obj_dragged_with_its_mtl_and_texture_opens_the_obj(tmp_path):
    mtl, png, obj = _files(tmp_path, "cube.mtl", "cube.png", "cube.obj")
    got = dropped.sort_dropped([mtl, png, obj])
    assert got["open"] == [obj]
    assert got["note"] is None, "side files go quietly"


def test_several_models_open_in_the_order_dropped_and_a_zip_counts(tmp_path):
    a, b, z = _files(tmp_path, "a.STL", "b.glb", "c.zip")
    assert dropped.sort_dropped([a, b, z, a])["open"] == [a, b, z]


def test_past_the_most_one_drop_opens_the_rest_are_named(tmp_path):
    many = _files(tmp_path, *[f"m{i:02d}.stl" for i in range(dropped.MAX_OPEN + 2)])
    got = dropped.sort_dropped(many)
    assert got["open"] == many[:dropped.MAX_OPEN]
    assert got["note"]["title"] == "2 more models were not opened"
    assert "m20.stl" in got["note"]["body"]


def test_nothing_that_opens_is_said_with_what_was_dropped(tmp_path):
    mtl, txt = _files(tmp_path, "cube.mtl", "notes.txt")
    got = dropped.sort_dropped([mtl, txt])
    assert got["open"] == [] and got["link"] == ""
    assert got["note"]["title"] == "Nothing here is a model"
    assert "notes.txt" in got["note"]["body"] and "OBJ" in got["note"]["body"] and "ZIP" in got["note"]["body"]
    only_side = dropped.sort_dropped([mtl])
    assert "cube.mtl" in only_side["note"]["body"]


def test_a_file_windows_gave_no_path_for_is_explained(tmp_path):
    got = dropped.sort_dropped([], ["figure.obj"])
    assert got["open"] == []
    assert got["note"]["title"] == "Could not open figure.obj"
    assert "Save it to a folder first" in got["note"]["body"] and "Open model" in got["note"]["body"]
    # A link's Internet shortcut with no path is the link box's business, not a lost file.
    assert dropped.sort_dropped([], ["Some page.url"])["note"] is None


def test_a_model_with_no_path_dropped_beside_one_that_opens_is_said(tmp_path):
    obj, = _files(tmp_path, "a.obj")
    got = dropped.sort_dropped([obj], ["b.stl", "b.png"])
    assert got["open"] == [obj]
    assert got["note"]["title"] == "Could not open b.stl", "the texture with no path is not worth a word"
    assert "Use Open model" in got["note"]["body"]


def test_a_folder_is_said_and_a_link_shortcut_goes_to_the_link_box(tmp_path):
    folder, = _files(tmp_path, "models/")
    got = dropped.sort_dropped([folder])
    assert got["open"] == [] and got["note"]["title"] == "models is a folder"
    url, = _files(tmp_path, "page.url")
    assert dropped.sort_dropped([url]) == {"open": [], "link": url, "note": None}
    obj, = _files(tmp_path, "x.obj")
    assert dropped.sort_dropped([url, obj])["link"] == "", "a model wins over a shortcut dropped with it"


def test_every_kind_the_loader_takes_is_opened(tmp_path):
    from engine.validation import LOAD_EXTENSIONS
    names = [f"m{e}" for e in sorted(LOAD_EXTENSIONS)]
    paths = _files(tmp_path, *names)
    assert [os.path.basename(p) for p in dropped.sort_dropped(paths)["open"]] == names
