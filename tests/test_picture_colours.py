"""
Colours from a picture: a toy figure is rendered at a known camera, in clean colours with
shading, on a light grey backdrop; the model itself carries muddy versions of those
colours, some of them nothing like the clean ones. The promise tested is the one the
person is given: the model ends up in the picture's colours and no others, each in the
place the picture shows it, with the parts the picture cannot show taking the colour of
the part they belong to; and when the picture is of something else, it says so rather than
placing colours by a wrong fit.

The pictures are drawn here by a pinhole camera written from scratch (look-at basis,
triangle by triangle), so a pose that the engine recovers is checked against camera
maths it does not share.
"""
import itertools
import os
import sys

import numpy as np
import pytest
import trimesh
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import colour_math as CM
from engine import picture_colours as PC
from engine.service import MeshService, ServiceError

# Clean picture colours, and the muddy ones a generated model came out with.
BLACK, WHITE, MAGENTA, YELLOW, CYAN = (20, 20, 22), (236, 236, 236), (228, 45, 197), (238, 222, 26), (36, 199, 219)
DARK_GREY, BEIGE, ORANGE, TEAL, LIME = (74, 74, 70), (207, 198, 168), (200, 96, 42), (42, 127, 138), (120, 180, 60)
HAND_RED = "#C81E1E"
TRUE_YAW, TRUE_PITCH = -25.0, 12.0


def toy_parts(fine: bool = True):
    """
    A standing toy, front towards -Y: base, body, belly patch, head, muzzle, an arm out to
    one side holding a ball (a figure is rarely the same left and right, and its outline is
    what says how it is turned), and a tail behind that the picture never shows.
    """
    def box(extents, centre):
        m = trimesh.creation.box(extents=extents, transform=trimesh.transformations.translation_matrix(centre))
        # Twelve triangles: split them so a face is never larger than the colours on it.
        return trimesh.Trimesh(*trimesh.remesh.subdivide_to_size(m.vertices, m.faces, 2.0)[:2]) if fine else m

    def ball(radius, centre, subdivisions):
        m = trimesh.creation.icosphere(subdivisions=subdivisions if fine else 2, radius=radius)
        m.apply_translation(centre)
        return m

    base = trimesh.creation.cylinder(radius=22, height=6, sections=48)
    base.apply_translation((0, 0, 3))
    return [
        (base, TEAL, CYAN, "base"),
        (box((24, 16, 30), (0, 0, 21)), ORANGE, MAGENTA, "body"),
        (box((14, 3, 18), (0, -9, 22)), BEIGE, YELLOW, "belly"),
        (ball(13, (0, 0, 49), 3), DARK_GREY, BLACK, "head"),
        (ball(5, (0, -11.5, 46), 2), BEIGE, WHITE, "muzzle"),
        (box((16, 5, 5), (19, -3, 30)), ORANGE, MAGENTA, "arm"),
        (ball(5, (29, -5, 30), 2), LIME, YELLOW, "ball"),
        (box((6, 16, 6), (0, 15, 14)), DARK_GREY, BLACK, "tail"),
    ]


def toy_model(fine: bool = True):
    """The toy as one mesh, with each face's muddy and clean colour."""
    parts = toy_parts(fine)
    mesh = trimesh.util.concatenate([p[0] for p in parts])
    own = np.concatenate([np.tile(np.array(p[1], dtype=np.uint8), (len(p[0].faces), 1)) for p in parts])
    clean = np.concatenate([np.tile(np.array(p[2], dtype=np.uint8), (len(p[0].faces), 1)) for p in parts])
    return mesh, own, clean


def part_masks(mesh):
    """Which faces of `mesh` (as loaded, in whatever order) belong to each part, by where they are."""
    c = mesh.triangles_center

    def on_ball(centre, radius):
        # A face centre lies just inside its sphere; one well inside or outside is another part's.
        return np.abs(np.linalg.norm(c - centre, axis=1) - radius) < 0.4

    in_muzzle = np.linalg.norm(c - [0, -11.5, 46], axis=1) < 5.5
    return {
        "base": c[:, 2] < 5.99,                  # its side and underside: the body stands on its top
        "body": (np.abs(c[:, 0]) <= 12.01) & (c[:, 1] > -7.99) & (c[:, 1] <= 8.01)
                & (c[:, 2] > 6.0) & (c[:, 2] < 36.01),
        "belly_front": (c[:, 1] < -10.4) & (c[:, 2] > 13.5) & (c[:, 2] < 30.5) & (np.abs(c[:, 0]) < 7.0),
        "head": on_ball([0, 0, 49], 13) & ~in_muzzle,
        "muzzle_front": on_ball([0, -11.5, 46], 5) & (c[:, 1] < -13.0),
        "ball": on_ball([29, -5, 30], 5),
        "tail": (c[:, 1] > 8.01) & (c[:, 2] > 10.9) & (c[:, 2] < 17.1),
        "body_back": (np.abs(c[:, 0]) < 4.0) & (c[:, 1] > 7.99) & (c[:, 1] < 8.01) & (c[:, 2] > 24) & (c[:, 2] < 32),
    }


def view_direction(yaw, pitch):
    """Where the camera looks, for the engine's yaw and pitch (see PC.rotation): yaw 0 looks along +Y."""
    y, p = np.radians([yaw, pitch])
    return np.array([np.sin(y) * np.cos(p), np.cos(y) * np.cos(p), -np.sin(p)])


def render(mesh, face_rgb, yaw=TRUE_YAW, pitch=TRUE_PITCH, size=(200, 250), distance=220.0, seed=0):
    """
    A picture of `mesh` by a pinhole camera `distance` mm from its middle: Lambert shading,
    a light grey backdrop with a gentle gradient and a little noise. Returns RGB uint8.
    """
    w, h = size
    centre = (mesh.bounds[0] + mesh.bounds[1]) / 2.0
    forward = view_direction(yaw, pitch)
    right = np.cross(forward, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    eye = centre - distance * forward
    focal = 0.8 * h * distance / (mesh.extents.max() * 1.1)
    q = mesh.vertices - eye
    depth = q @ forward
    u = w / 2.0 + focal * (q @ right) / depth
    v = h / 2.0 - focal * (q @ up) / depth
    light = -forward + np.array([-0.4, 0.0, 0.8])
    light /= np.linalg.norm(light)
    shade = 0.5 + 0.5 * np.clip(mesh.face_normals @ light, 0.0, 1.0)

    zbuf = np.full((h, w), np.inf)
    out = np.zeros((h, w, 3))
    yy, xx = np.mgrid[0:h, 0:w] + 0.5
    for i, (a, b, c) in enumerate(mesh.faces):
        x0, x1 = int(max(0, np.floor(min(u[a], u[b], u[c])))), int(min(w, np.ceil(max(u[a], u[b], u[c])) + 1))
        y0, y1 = int(max(0, np.floor(min(v[a], v[b], v[c])))), int(min(h, np.ceil(max(v[a], v[b], v[c])) + 1))
        den = (v[b] - v[c]) * (u[a] - u[c]) + (u[c] - u[b]) * (v[a] - v[c])
        if x0 >= x1 or y0 >= y1 or abs(den) < 1e-12:
            continue
        px, py = xx[y0:y1, x0:x1], yy[y0:y1, x0:x1]
        l1 = ((v[b] - v[c]) * (px - u[c]) + (u[c] - u[b]) * (py - v[c])) / den
        l2 = ((v[c] - v[a]) * (px - u[c]) + (u[a] - u[c]) * (py - v[c])) / den
        l3 = 1.0 - l1 - l2
        d = l1 * depth[a] + l2 * depth[b] + l3 * depth[c]
        near = (l1 >= 0) & (l2 >= 0) & (l3 >= 0) & (d < zbuf[y0:y1, x0:x1])
        zbuf[y0:y1, x0:x1][near] = d[near]
        out[y0:y1, x0:x1][near] = np.asarray(face_rgb[i], dtype=np.float64) * shade[i]
    backdrop = 222.0 + 10.0 * (yy / h)[..., None]
    noise = np.random.default_rng(seed).normal(0.0, 1.5, (h, w, 3))
    picture = np.where(np.isfinite(zbuf)[..., None], out, backdrop) + noise
    return np.clip(np.round(picture), 0, 255).astype(np.uint8)


def write_ply(mesh, face_rgb, path):
    """The model with its own (muddy) colours as vertex colours: the parts share no vertices."""
    colours = np.zeros((len(mesh.vertices), 4), dtype=np.uint8)
    colours[:, 3] = 255
    colours[mesh.faces.reshape(-1), :3] = np.repeat(np.asarray(face_rgb, dtype=np.uint8), 3, axis=0)
    trimesh.Trimesh(mesh.vertices, mesh.faces, vertex_colors=colours, process=False).export(path)


def shown(service):
    paint = service.current.paint
    palette = np.array([CM.hex_to_rgb(e["hex"]) for e in paint["palette"]])
    return palette[paint["slots"].astype(np.int64) - 1]


def nearest_clean(rgb):
    """Which of the five clean colours (or the hand red) each colour is nearest (CIELAB)."""
    names = ["black", "white", "magenta", "yellow", "cyan", "red"]
    clean = CM.rgb_to_lab(np.array([BLACK, WHITE, MAGENTA, YELLOW, CYAN, CM.hex_to_rgb(HAND_RED)], dtype=np.float64))
    lab = CM.rgb_to_lab(np.asarray(rgb, dtype=np.float64))
    return np.array(names)[np.argmin(((lab[:, None, :] - clean[None]) ** 2).sum(-1), axis=1)]


@pytest.fixture(scope="module")
def toy(tmp_path_factory):
    folder = tmp_path_factory.mktemp("picture")
    mesh, own, clean = toy_model()
    model = str(folder / "toy.ply")
    write_ply(mesh, own, model)
    picture = str(folder / "toy.png")
    Image.fromarray(render(mesh, clean)).save(picture)
    return {"folder": folder, "model": model, "picture": picture}


@pytest.fixture(scope="module")
def placed(toy):
    """
    The model reduced to three filaments, a red patch brushed by hand on the back of the
    body (where the picture cannot see), then given the picture's colours: one run of the
    whole thing, shared by the tests that read it.
    """
    service = MeshService(autosave=False)
    service.load(toy["model"])
    reduced = service.reduce_colours(3)["colours"]["paint"]
    red = service.add_filament(HAND_RED)["colours"]["paint"]["count"]
    service.brush_colours([[0.0, 8.0, 28.0]], 3.0, red)
    hand = service.current.paint["hand"].astype(bool).copy()
    mesh = service.mesh
    result = service.colours_from_picture(toy["picture"])
    yield {"service": service, "result": result, "reduced": reduced, "hand": hand, "mesh": mesh,
           "colour": nearest_clean(shown(service)), "slots": service.current.paint["slots"].copy()}
    service.close()


# ------------------------------------------------------------------ the whole of it
def test_the_model_takes_the_pictures_five_colours_and_the_one_painted_by_hand(placed):
    paint = placed["result"]["colours"]["paint"]
    picture = placed["result"]["picture"]
    assert len(picture["colours"]) == 5
    assert sorted(nearest_clean([CM.hex_to_rgb(e["hex"]) for e in picture["colours"]])) == \
        ["black", "cyan", "magenta", "white", "yellow"]
    assert {e["hex"] for e in paint["palette"]} == {e["hex"] for e in picture["colours"]} | {HAND_RED}
    assert paint["mode"] == "picture" and paint["picture"]["method"] == "place"
    assert any("painted by hand kept their colour" in n for n in paint["notes"])


def test_the_camera_is_found_where_the_picture_was_taken(placed):
    picture = placed["result"]["picture"]
    assert picture["fit_iou"] > 0.9
    pose = picture["pose"]
    found = view_direction(pose["yaw"], pose["pitch"])
    error = np.degrees(np.arccos(np.clip(found @ view_direction(TRUE_YAW, TRUE_PITCH), -1, 1)))
    assert error < 6.0, f"camera off by {error:.1f} degrees ({pose})"
    assert 0.2 < picture["visible_share"] < 0.6
    assert picture["overlay_png"].startswith("data:image/png;base64,")


def test_each_part_gets_the_colour_the_picture_shows_it_in(placed):
    colour, area = placed["colour"], placed["mesh"].area_faces
    expected = {"base": "cyan", "body": "magenta", "belly_front": "yellow", "head": "black",
                "muzzle_front": "white", "ball": "yellow"}
    masks = part_masks(placed["mesh"])
    for part, wanted in expected.items():
        mask = masks[part] & ~placed["hand"]
        share = area[mask & (colour == wanted)].sum() / area[mask].sum()
        assert share > 0.85, f"{part}: only {share:.0%} {wanted}"


def test_a_hidden_part_takes_the_colour_its_own_colour_got_where_seen(placed):
    # The tail is behind the body, never in the picture. Its muddy grey is the head's, and
    # the head is black in the picture: so is the tail, not the body's magenta beside it.
    tail = part_masks(placed["mesh"])["tail"]
    area = placed["mesh"].area_faces
    assert area[tail & (placed["colour"] == "black")].sum() / area[tail].sum() > 0.9


def test_what_was_painted_by_hand_stays_as_it_was(placed):
    assert placed["hand"].sum() > 0
    assert (placed["colour"][placed["hand"]] == "red").all()


def test_it_is_one_undo_step_that_leaves_the_mesh_alone(placed):
    service = placed["service"]
    assert service.mesh is placed["mesh"] and placed["result"]["can_undo"]
    assert placed["result"]["picture"]["colour_consistency"] > PC.MIN_CONSISTENT
    back = service.undo()["colours"]["paint"]
    assert back["mode"] != "picture" and len(back["palette"]) == len(placed["reduced"]["palette"]) + 1
    again = service.redo()["colours"]["paint"]
    assert again["mode"] == "picture"
    assert np.array_equal(service.current.paint["slots"], placed["slots"])


def test_a_picture_of_another_shape_is_matched_by_likeness_and_says_so(toy):
    # A long bar seen from the side: nothing like a standing figure, whatever the turn.
    bar = trimesh.creation.box(extents=(120, 20, 24))
    bar = trimesh.Trimesh(*trimesh.remesh.subdivide_to_size(bar.vertices, bar.faces, 6.0)[:2])
    rgb = np.tile(np.array(MAGENTA, dtype=np.uint8), (len(bar.faces), 1))
    rgb[bar.triangles_center[:, 0] > 20] = CYAN
    rgb[bar.triangles_center[:, 0] < -30] = BLACK
    picture = str(toy["folder"] / "bar.png")
    Image.fromarray(render(bar, rgb, yaw=0, pitch=10, size=(240, 160), distance=600)).save(picture)
    service = MeshService(autosave=False)
    try:
        service.load(toy["model"])
        result = service.colours_from_picture(picture, count=3)
        block = result["picture"]
        assert block["method"] == "likeness" and block["fit_iou"] < PC.MIN_FIT
        assert len(block["colours"]) == 3
        notes = result["colours"]["paint"]["notes"]
        assert any("not the same shape" in n and "most alike" in n for n in notes)
        # By likeness the muddy teal base is the picture's cyan and the dark grey head its black.
        colour = nearest_clean(shown(service))
        masks = part_masks(service.mesh)
        assert (colour[masks["base"]] == "cyan").mean() > 0.95
        assert (colour[masks["head"]] == "black").mean() > 0.95
    finally:
        service.close()


def test_the_same_outline_painted_across_the_models_own_colours_is_not_trusted_for_places(toy):
    # The toy's very outline, but painted in upright stripes that cut across all its parts:
    # another figure of the same shape, as far as anything can tell. The outline agrees; the
    # colours do not line up with the model's own, so they are not placed by where they are.
    mesh, _, _ = toy_model()
    x = mesh.triangles_center[:, 0]
    stripes = np.array([MAGENTA, CYAN, YELLOW, BLACK], dtype=np.uint8)[(np.floor(x / 4.0).astype(int)) % 4]
    picture = str(toy["folder"] / "stripes.png")
    Image.fromarray(render(mesh, stripes, size=(120, 150))).save(picture)
    service = MeshService(autosave=False)
    try:
        service.load(toy["model"])
        result = service.colours_from_picture(picture)
        block = result["picture"]
        assert block["fit_iou"] >= PC.MIN_FIT and block["colour_consistency"] < PC.MIN_CONSISTENT
        assert block["method"] == "likeness"
        assert any("do not line up" in n for n in result["colours"]["paint"]["notes"])
    finally:
        service.close()


def test_colours_that_line_up_with_the_models_own_count_and_scattered_ones_do_not():
    groups = np.repeat(np.arange(4), 50)
    area = np.ones(200)
    assert PC.consistency(groups, groups.copy(), area, 4) == pytest.approx(1.0)
    scattered = np.tile(np.arange(4), 50)
    # 50 faces over 4 colours fall 13, 13, 12, 12: knowing the group helps by a hair.
    assert PC.consistency(groups, scattered, area, 4) == pytest.approx(0.0, abs=0.02)
    # Faces the camera does not see (-1) count for nothing either way.
    half = np.where(np.arange(200) % 2 == 0, groups, -1)
    assert PC.consistency(groups, half, area, 4) == pytest.approx(1.0)


# ------------------------------------------------------------------ what it refuses
@pytest.fixture
def service_with_toy(toy):
    service = MeshService(autosave=False)
    service.load(toy["model"])
    yield service
    service.close()


def test_a_missing_picture_says_to_choose_it_again(service_with_toy, tmp_path):
    with pytest.raises(ServiceError) as why:
        service_with_toy.colours_from_picture(str(tmp_path / "gone.png"))
    assert "could not find the picture gone.png" in str(why.value)


def test_a_file_that_is_not_a_picture_type_says_which_types_work(service_with_toy, tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("hello")
    with pytest.raises(ServiceError) as why:
        service_with_toy.colours_from_picture(str(path))
    assert "PNG, JPG or WEBP" in str(why.value)


def test_a_damaged_picture_says_to_save_it_again(service_with_toy, tmp_path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(200)))
    with pytest.raises(ServiceError) as why:
        service_with_toy.colours_from_picture(str(path))
    assert "save it again" in str(why.value).lower()


def test_a_busy_background_is_refused_rather_than_guessed(service_with_toy, tmp_path):
    path = tmp_path / "busy.png"
    Image.fromarray(np.random.default_rng(3).integers(0, 255, (300, 240, 3), dtype=np.uint8)).save(path)
    with pytest.raises(ServiceError) as why:
        service_with_toy.colours_from_picture(str(path))
    assert "background is not plain" in str(why.value)
    assert service_with_toy.current.paint is None, "a refused picture must change nothing"


def test_an_empty_path_asks_for_a_picture(service_with_toy):
    with pytest.raises(ServiceError) as why:
        service_with_toy.colours_from_picture("")
    assert "Choose a picture" in str(why.value)


# ------------------------------------------------------------------ the parts, measured
def picture_of_patches(colours, shades=(1.0,), size=(240, 300)):
    """Stripes of each colour (and its shades) inside a figure on a light grey backdrop."""
    w, h = size
    image = np.full((h, w, 3), 214, dtype=np.uint8)
    stripes = [np.array(c, dtype=np.float64) * s for c in colours for s in shades]
    edges = np.linspace(30, h - 30, len(stripes) + 1).astype(int)
    for (a, b), colour in zip(itertools.pairwise(edges), stripes):
        image[a:b, 50:w - 50] = np.clip(np.round(colour), 0, 255)
    return image


def test_shades_of_one_paint_are_one_colour_even_a_deep_shadow():
    # The raccoon's cyan suit: lit, in half shadow and in deep shadow (hue 210, 221 and 243
    # in CIELAB). The prototype kept the deep shadow as a sixth colour.
    cyan = CM.lab_to_rgb(np.array([[79.0, -34.2, -19.4], [63.4, -25.2, -21.8], [44.2, -12.0, -23.8]]))
    image = picture_of_patches([tuple(c) for c in cyan] + [MAGENTA, YELLOW, BLACK, WHITE])
    palette = PC.picture_palette(image, PC.subject_mask(image))
    assert palette.natural == 5
    assert sorted(nearest_clean(palette.rgb)) == ["black", "cyan", "magenta", "white", "yellow"]
    # The shades cover as much as one another here: the paint is the one with most colour,
    # the lit cyan, not the shadow.
    lead = palette.lab[list(nearest_clean(palette.rgb)).index("cyan")]
    assert lead[0] > 75


def test_asking_for_fewer_joins_the_most_alike_and_more_parts_shades():
    image = picture_of_patches([MAGENTA, YELLOW, CYAN], shades=(1.0, 0.55))
    mask = PC.subject_mask(image)
    assert len(PC.picture_palette(image, mask).rgb) == 3
    assert len(PC.picture_palette(image, mask, count=2).rgb) == 2
    four = PC.picture_palette(image, mask, count=4)
    assert len(four.rgb) == 4 and not four.notes
    # Asked for more than there are shades to part: as many as there are, and said.
    many = PC.picture_palette(image, mask, count=9)
    assert len(many.rgb) == 6 and "only 6 distinct colours" in many.notes[0]


def test_a_white_figure_on_a_light_grey_backdrop_is_still_found():
    image = np.full((300, 240, 3), 226, dtype=np.uint8)
    image[60:250, 70:170] = 236                  # white, four or five CIELAB units from the backdrop
    image[120:140, 100:140] = 30
    found = np.zeros(image.shape[:2], dtype=bool)
    found[60:250, 70:170] = True
    assert PC.overlap(PC.subject_mask(image), found) > 0.95


def test_what_the_camera_sees_agrees_with_ray_casting():
    # Two independent measurements of the same thing: the engine's depth buffer, and a ray
    # from the camera to the centre of each face that must hit that face first. They differ
    # only on faces half hidden at an edge (the depth buffer judges most of the face, the
    # ray its centre): 97 % of the area facing the camera when measured on every face.
    mesh, _, _ = toy_model()
    frame = PC.Frame(mesh.vertices, mesh.area)
    pose = PC.Pose(TRUE_YAW, TRUE_PITCH, 0.0, 3.0, 120.0, 150.0, 0.0)
    colour, facing = PC.read_faces(mesh.vertices, mesh.faces, mesh.area_faces, frame, pose,
                                   np.zeros((300, 240), dtype=np.int64))
    facing_camera = np.nonzero(facing > 0.3)[0]
    picked = np.random.default_rng(0).choice(facing_camera, 800, replace=False)
    look = view_direction(TRUE_YAW, TRUE_PITCH)
    from trimesh.ray.ray_triangle import RayMeshIntersector
    hit = RayMeshIntersector(mesh).intersects_first(mesh.triangles_center[picked] - look * 500.0,
                                                    np.tile(look, (len(picked), 1)))
    by_ray, by_depth = hit == picked, colour[picked] >= 0
    area = mesh.area_faces[picked]
    agree = area[by_ray == by_depth].sum() / area.sum()
    assert agree > 0.94, f"depth and rays agree on only {agree:.1%} of the faces facing the camera"
    assert 0.3 < area[by_ray].sum() / area.sum() < 0.9


def test_squareness_needs_no_normals_and_matches_them():
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=20)
    frame = PC.Frame(mesh.vertices, mesh.area)
    pose = PC.Pose(30.0, 10.0, 0.0, 4.0, 100.0, 100.0, 0.0)
    _, facing = PC.read_faces(mesh.vertices, mesh.faces, mesh.area_faces, frame, pose,
                              np.zeros((200, 200), dtype=np.int64))
    by_normal = np.abs(mesh.face_normals @ view_direction(30.0, 10.0))
    assert np.abs(facing - by_normal).max() < 1e-6


def test_faces_nothing_sees_take_the_nearest_seen_colour_across_the_surface():
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=20)
    z = mesh.triangles_center[:, 2]
    start = np.full(len(z), -1)
    start[z > 15] = 0
    start[z < -15] = 1
    filled = PC.spread(np.asarray(mesh.face_adjacency), start)
    assert (filled >= 0).all()
    assert (filled[z > 5] == 0).all() and (filled[z < -5] == 1).all()


def test_a_muddy_colour_is_most_like_its_clean_colour_not_grey():
    grey = (128, 128, 128)
    clean = CM.rgb_to_lab(np.array([BLACK, WHITE, MAGENTA, YELLOW, CYAN, grey], dtype=np.float64))
    muddy = CM.rgb_to_lab(np.array([TEAL, (160, 78, 128), (120, 122, 118), DARK_GREY], dtype=np.float64))
    # Teal is the cyan and a dull pink the magenta, though by plain distance both are nearer
    # the grey; a real grey stays grey, and the dark grey of a fur is the black, not the white.
    assert list(PC.likeness(muddy, clean)) == [4, 2, 5, 5]
    assert list(PC.likeness(muddy[3:], clean[:5])) == [0]


# ------------------------------------------------------------------ after review
def test_a_model_of_two_own_colours_is_placed_by_its_outline_not_refused_for_its_colours(toy):
    # A grey figure on a dark base: its own colours are too few to line up with the picture's
    # five whatever the picture shows (consistency 0.04), so they cannot confirm it. The model
    # is then judged as one without colours, by the outline alone, and placed.
    mesh, _, _ = toy_model()
    two = np.tile(np.array((150, 150, 150), dtype=np.uint8), (len(mesh.faces), 1))
    two[mesh.triangles_center[:, 2] < 6] = (40, 40, 40)
    model = str(toy["folder"] / "two.ply")
    write_ply(mesh, two, model)
    service = MeshService(autosave=False)
    try:
        service.load(model)
        result = service.colours_from_picture(toy["picture"])
        block = result["picture"]
        assert block["method"] == "place" and block["fit_iou"] >= PC.MIN_FIT_ALONE
        assert block["colour_consistency"] is None
        notes = result["colours"]["paint"]["notes"]
        assert any("too few colours of its own" in n for n in notes)
        assert not any("flipped" in n or "another figure" in n for n in notes)
        colour, area = nearest_clean(shown(service)), service.mesh.area_faces
        masks = part_masks(service.mesh)
        for part, wanted in {"base": "cyan", "body": "magenta", "head": "black", "ball": "yellow"}.items():
            share = area[masks[part] & (colour == wanted)].sum() / area[masks[part]].sum()
            assert share > 0.8, f"{part}: only {share:.0%} {wanted}"
    finally:
        service.close()


def test_a_second_run_reads_the_models_own_colours_not_the_first_runs_paint(placed, toy):
    service = placed["service"]
    first = placed["result"]["picture"]["colour_consistency"]
    again = service.colours_from_picture(toy["picture"])["picture"]
    # Grouped by its first run's paint, the picture would "confirm" itself at 0.99.
    assert again["colour_consistency"] == pytest.approx(first, abs=0.03)
    assert again["colour_consistency"] < 0.97
    service.undo()


def test_a_second_run_on_a_model_without_colours_still_has_only_the_outline(toy, tmp_path):
    mesh, _, _ = toy_model()
    model = str(tmp_path / "plain.stl")
    mesh.export(model)
    service = MeshService(autosave=False)
    try:
        service.load(model)
        for _ in range(2):
            block = service.colours_from_picture(toy["picture"])["picture"]
            assert block["colour_consistency"] is None and block["method"] == "place"
    finally:
        service.close()


def test_a_colour_painted_close_to_a_picture_colour_is_said_to_print_in_it(toy):
    service = MeshService(autosave=False)
    try:
        service.load(toy["model"])
        service.reduce_colours(3)
        # Four CIEDE2000 or so from the picture's yellow: near enough to be taken for it.
        near = service.add_filament("#E6D628")["colours"]["paint"]["count"]
        service.brush_colours([[0.0, 8.0, 28.0]], 3.0, near)
        notes = service.colours_from_picture(toy["picture"])["colours"]["paint"]["notes"]
        assert any("close to the picture's" in n and "yellow" in n for n in notes)
        assert not any("kept their colour" in n for n in notes)
    finally:
        service.close()


def test_merging_compares_what_was_merged_so_dark_and_light_stay_apart():
    # Greys in a row (CIEDE2000 15, 16 and 18 apart): two dark ones, a large mid grey, a light
    # one. Once the two dark have joined, their colour is their mean, L 21; compared by their
    # lighter member alone (L 32), the pair went on into the mid grey and left the light grey
    # a colour of its own.
    centres = np.array([[10.0, 0, 0], [32.0, 0, 0], [50.0, 0, 0], [70.0, 0, 0]])
    counts = np.array([100.0, 101.0, 1000.0, 300.0])
    groups = [[0], [1], [2], [3]]
    PC._merge_closest(groups, centres, counts)
    assert sorted(map(sorted, groups)) == [[0, 1], [2], [3]]
    PC._merge_closest(groups, centres, counts)
    assert sorted(map(sorted, groups)) == [[0, 1], [2, 3]]


def figure_of_greys(path, levels=(20, 75, 130, 190), deep=False):
    """Bands of grey, each a paint of its own, on a pale blue backdrop."""
    image = np.zeros((800, 600, 3), dtype=np.uint8)
    image[:] = (200, 205, 230)
    for k, level in enumerate(levels):
        image[150 + k * 130:280 + k * 130, 200:400] = level
    if deep:
        Image.fromarray(image[..., 0].astype(np.uint16) * 257).save(path)
    else:
        Image.fromarray(image).save(path)
    return path


def test_greys_with_nothing_between_are_colours_of_their_own_even_close_together(tmp_path):
    # 20, 75, 130 and 190 are about 23 apart in lightness: closer than a white shades down to
    # grey on a ball, so they chained into one colour. Nothing lies between them, and that is
    # what tells them apart.
    rgb, alpha = PC.read_picture(figure_of_greys(str(tmp_path / "greys.png")))
    assert len(PC.picture_palette(rgb, PC.subject_mask(rgb, alpha)).rgb) == 4
    # The same in 16-bit greyscale, which Pillow would turn all white.
    rgb, alpha = PC.read_picture(figure_of_greys(str(tmp_path / "deep.png"), deep=True))
    assert len(PC.picture_palette(rgb, PC.subject_mask(rgb, alpha)).rgb) >= 3


def test_the_blend_at_the_figures_edges_is_not_a_colour(tmp_path):
    # A compressed picture: pink head, cyan body, a yellow patch inside. JPEG leaves pale and
    # greenish blends along every edge, which the prototype listed as two more colours.
    image = np.full((800, 600, 3), 225, dtype=np.uint8)
    yy, xx = np.mgrid[0:800, 0:600]
    image[((xx - 300) / 120.0) ** 2 + ((yy - 260) / 140.0) ** 2 <= 1] = MAGENTA
    image[400:680, 210:390] = CYAN
    image[440:560, 252:348] = YELLOW
    path = str(tmp_path / "figure.jpg")
    Image.fromarray(image).resize((640, 853), Image.Resampling.BICUBIC).save(path, quality=70)
    rgb, alpha = PC.read_picture(path)
    palette = PC.picture_palette(rgb, PC.subject_mask(rgb, alpha))
    assert sorted(nearest_clean(palette.rgb)) == ["cyan", "magenta", "yellow"]


def test_a_long_strip_is_told_it_is_too_narrow_by_its_own_size(tmp_path):
    path = str(tmp_path / "strip.png")
    Image.new("RGB", (4000, 300), (225, 225, 225)).save(path)
    with pytest.raises(PC.PictureNotUsable) as why:
        PC.read_picture(path)
    assert "4000 x 300" in str(why.value) and "too short" in str(why.value)


def test_a_figure_cut_off_by_the_frame_is_told_so_not_that_the_background_is_busy(tmp_path):
    image = np.full((800, 600, 3), 225, dtype=np.uint8)
    image[300:, 100:500] = CYAN                   # runs off the bottom edge
    image[100:300, 220:380] = MAGENTA
    with pytest.raises(PC.PictureNotUsable) as why:
        PC.subject_mask(image)
    assert "runs off the edge of the picture" in str(why.value)


def test_no_two_colours_share_a_name():
    two = PC.distinct_names([(36, 199, 219), (40, 150, 177), (20, 20, 20)])
    assert len(set(two)) == 3 and two[2] == "black"
    assert two[0].startswith("lighter") and two[1].startswith("darker")
    three = PC.distinct_names([(236, 236, 236), (250, 250, 250), (225, 225, 228)])
    assert len(set(three)) == 3


def test_the_overlay_of_a_wide_picture_is_no_wider_than_it_needs_to_be():
    import base64
    import io
    rgb = np.full((500, 3000, 3), 200, dtype=np.uint8)
    mask = np.zeros((500, 3000), dtype=bool)
    mask[100:400, 1000:2000] = True
    data = PC.overlay_png(rgb, mask, mask).split(",", 1)[1]
    size = Image.open(io.BytesIO(base64.b64decode(data))).size
    assert max(size) <= 400


def test_a_small_patch_its_part_votes_against_goes_back_and_a_part_of_its_own_stays():
    mesh = trimesh.creation.icosphere(subdivisions=4, radius=20)
    adjacency = np.asarray(mesh.face_adjacency)
    border = np.ones(len(adjacency))
    area = mesh.area_faces
    centre = mesh.triangles_center
    groups = np.zeros(len(area), dtype=np.int64)
    eye = np.linalg.norm(centre - [0, -20, 0], axis=1) < 3.0      # a part of the model's own
    groups[eye] = 1
    speck = np.linalg.norm(centre - [20, 0, 0], axis=1) < 3.0     # a highlight on the black
    face_colour = np.zeros(len(area), dtype=np.int64)
    face_colour[eye | speck] = 1
    facing = np.ones(len(area))
    small = 2.0 * area[speck].sum()
    tidied = PC.place(adjacency, border, groups, area, face_colour, facing, 2, island_area=small)["colour"]
    assert (tidied[speck] == 0).all() and (tidied[eye] == 1).all()
    kept = PC.place(adjacency, border, groups, area, face_colour, facing, 2)["colour"]
    assert (kept[speck] == 1).all()
