"""
Will this model actually print on that machine, and what will be lost if it does?

The rule this module is built to is *never be confidently wrong*. A number here
sends someone to a six-hour print, and "your model is fine" when it is not costs
them the print, the resin and the evening. So everything it says is measured two
independent ways, and anything the two disagree about is reported as unconfirmed
rather than as fact.

**The measurement that decides.** Each layer is sliced and drawn at the printer's
real pixel pitch — the same picture the machine is given — and a distance transform
gives the widest circle that fits inside each island of solid. That is exactly the
question the hardware asks: an island narrower than one pixel is never masked, and
never cures. It needs no surface normals, no watertight mesh and no assumptions,
which is why it is the one that decides.

**The measurement that confirms.** A ray is fired into the surface at every vertex
and the distance to the far side is the wall thickness there. It is exact — on a
sphere of known thickness 10.000 mm it returns 10.000 — but only while the surface
it starts from faces the right way. On a model with inconsistent winding it fires
outward instead of inward and returns the gap to the neighbouring surface, which on
one real 694,000-face model read as a 0.24 mm wall throughout a solid figure. So it
is never allowed to decide anything on its own, and on a mesh whose winding or
watertightness is in doubt its findings are labelled unconfirmed.

What that costs: the two agree, and the answer is stated plainly. They disagree, and
the answer says which parts could not be confirmed and why. Either way nothing is
invented, and the check refuses outright rather than guess when the model cannot be
sliced at all.
"""
import numpy as np
import trimesh

from engine import i18n
from engine import memory as MEM
from engine.estimation import describe_duration

MAX_LOCATION_POINTS = 400        # what the viewport highlights, as the diagnostics use
QUICK_LAYERS = 24                # a first answer in a couple of seconds
THOROUGH_LAYERS = 400            # every layer that matters, for the real answer
MAX_LAYER_PIXELS = 40_000_000    # a single layer larger than this is not rastered
MIN_USABLE_LAYERS = 0.6          # below this share of layers readable, refuse to answer
# How far a detail too fine for the printer may stand out from what does print and still be
# called small: this share of the model's longest side, at most SMALL_MAX_MM and at least
# SMALL_TOOLS times the finest feature, but never more than SMALL_CAP of the model: a model
# only two lines across is all small detail, and none of it prints. The last of a sword's
# edge is small; a hair is not.
SMALL_SHARE, SMALL_MAX_MM, SMALL_TOOLS, SMALL_CAP = 0.02, 3.0, 2.0, 0.1
SMALL_TOTAL = 0.01               # small details that together are more of the model than this are a loss
SURE_LAYERS = 4                  # after this many layers with a real loss, the rest are not looked at twice


def _num(x, digits: int) -> str:
    """`x` to `digits` decimals: in English exactly as this module always wrote it (no
    thousands comma, which i18n.number would add), in another language its own way."""
    return f"{x:.{digits}f}" if i18n.language() == "en" else i18n.number(x, digits)


def _share(x: float, digits: int = 0) -> str:
    """A share (0..1) as a percentage: "12.3%" in English as before, "12,3 %" in Russian."""
    return f"{x:.{digits}%}" if i18n.language() == "en" else i18n.percent(x * 100.0, digits)


def _size(v) -> str:
    """A length already rounded, as str() writes it ("220.0"), with a decimal comma in Russian."""
    return str(v) if i18n.language() == "en" else str(v).replace(".", ",")


def share_words(x: float) -> str:
    """A share of the model to a tenth of a percent, and never "0.0%" for something that is there."""
    return i18n.t("engine.printability.share_tiny", share=_share(0.001, 1)) if 0 < x < 0.0005 else _share(x, 1)


class NotMeasurable(Exception):
    """The model cannot be measured — carries the sentence shown to the user."""


# --------------------------------------------------------------------------- the deciding measurement
def _raster(section_2d, pixel, margin=4):
    """One cross-section as the printer would be given it: solid pixels, holes empty."""
    import cv2

    (minx, miny), (maxx, maxy) = section_2d.bounds
    width = int((maxx - minx) / pixel) + margin * 2
    height = int((maxy - miny) / pixel) + margin * 2
    if width < 3 or height < 3:
        return None, None
    if width * height > MAX_LAYER_PIXELS:
        raise NotMeasurable(i18n.t("engine.printability.too_large_coarser"))
    image = np.zeros((height, width), np.uint8)
    # Corners are placed to a sixteenth of a pixel. Rounding them to whole pixels
    # instead snaps a thin blade flat against the face it stands on, and the feature
    # is gone before anything has been measured.
    shift = 4
    unit = 1 << shift

    def draw(coords, colour):
        points = (np.asarray(coords) - [minx, miny]) / pixel + margin
        cv2.fillPoly(image, [np.round(points * unit).astype(np.int32)], colour, shift=shift)

    for polygon in section_2d.polygons_full:
        draw(polygon.exterior.coords, 255)
        for hole in polygon.interiors:
            draw(hole.coords, 0)
    return image, (minx - margin * pixel, miny - margin * pixel)


def small_detail_mm(mesh, profile) -> float:
    """The most a lost detail may stand out from what prints and still be a small one."""
    longest = float(np.max(mesh.extents))
    least = SMALL_TOOLS * profile["min_feature_mm"]
    return min(max(least, min(SMALL_SHARE * longest, SMALL_MAX_MM)), SMALL_CAP * longest)


def _survivors(mesh, z, pixel, tool):
    """What the printer can lay down of the layer at `z`: (distance to it in mm, 3D -> pixels), or None."""
    import cv2

    try:
        section = mesh.section(plane_origin=[0, 0, float(z)], plane_normal=[0, 0, 1])
        if section is None:
            return None
        flat, to_3d = section.to_2D()
        image, origin = _raster(flat, pixel)
    except Exception:                                      # a torn layer says nothing either way
        return None
    if image is None:
        return None
    solid = cv2.morphologyEx((image > 0).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    made = cv2.morphologyEx(solid, cv2.MORPH_OPEN, tool)
    if not made.any():
        return None
    return cv2.distanceTransform((made == 0).astype(np.uint8), cv2.DIST_L2, 5) * pixel, np.linalg.inv(to_3d), origin


def _stands_out(mesh, spots, z, pixel, tool, limit):
    """
    How far each lost spot (its points in 3D, and their distance within the layer) stands out
    from what the printer does make, looking also just above and below the layer. A blade or a
    hair goes on past the limit; the tip of a cone, a sharp edge, or a slice that only grazes a
    nearly flat top has solid model right beside it.
    """
    nearest = [np.asarray(far, float) for _points, far in spots]
    for step in (0.5, -0.5, 0.9, -0.9):
        if all(n.max() <= limit for n in nearest):
            break
        near = _survivors(mesh, z + step * limit, pixel, tool)
        if near is None:
            continue
        distance, to_2d, origin = near
        height, width = distance.shape
        for k, (points, _far) in enumerate(spots):
            if nearest[k].max() <= limit:
                continue
            flat = np.c_[points, np.ones(len(points))] @ to_2d.T
            col = np.round((flat[:, 0] - origin[0]) / pixel).astype(int)
            row = np.round((flat[:, 1] - origin[1]) / pixel).astype(int)
            inside = (col >= 0) & (col < width) & (row >= 0) & (row < height)
            across = np.full(len(points), np.inf)
            across[inside] = distance[row[inside], col[inside]]
            nearest[k] = np.minimum(nearest[k], np.hypot(across, step * limit))
    return [float(n.max()) for n in nearest]


def _scan_layers(mesh, profile, layer_count):
    """
    Slice the model and measure the width of every island of solid in every layer.

    Returns the islands that are narrower than the printer's finest feature, where
    they are in 3D, and how much of the model they account for: `missing` those that
    stand clear of what does print (a blade, a hair, a prong), `small` those that only
    just do (the last of a sharp edge or a tip, a fine raised line).
    """
    import cv2

    smallest = profile["min_feature_mm"]
    fragile = profile["fragile_below_mm"]
    # Draw finer than the tool, or the tool is one pixel across and the shapes it
    # cannot make are too small to have been drawn in the first place. A filament
    # printer's finest feature *is* its nozzle, so at nozzle-sized pixels a wall
    # thinner than the nozzle rounds away before anything has been measured.
    ideal = smallest / 3.0
    footprint = float(mesh.extents[0]) * float(mesh.extents[1])
    # A whole build plate drawn at a third of a resin pixel is a third of a billion
    # pixels per layer. Where that will not fit, the check is made coarser and says
    # so — and if it would have to be so coarse that the tool is a single pixel
    # again, it refuses, because at that point it could not see what it is looking for.
    affordable = np.sqrt(footprint / MAX_LAYER_PIXELS) if footprint > 0 else ideal
    pixel = max(ideal, float(affordable))
    if pixel > smallest / 1.5:
        raise NotMeasurable(i18n.t("engine.printability.too_large_smaller"))
    coarse = pixel > ideal * 1.05
    low, high = float(mesh.bounds[0][2]), float(mesh.bounds[1][2])
    height = high - low
    if height <= 0:
        raise NotMeasurable(i18n.t("engine.printability.flat"))

    total_layers = max(1, int(round(height / profile["layer_mm"])))
    wanted = min(layer_count, total_layers)
    heights = np.linspace(low + height * 0.01, high - height * 0.01, wanted)

    read = failed = 0
    missing_points, fragile_points = [], []
    small_points, small_sizes = [], []                     # too fine as well, but only just there
    small_limit = small_detail_mm(mesh, profile)
    sure = 0
    missing_area = small_area = fragile_area = solid_area = 0.0
    widths = []

    for z in heights:
        try:
            section = mesh.section(plane_origin=[0, 0, float(z)], plane_normal=[0, 0, 1])
            if section is None:
                continue                                   # nothing solid at this height
            flat, to_3d = section.to_2D()
            image, origin = _raster(flat, pixel)
        except NotMeasurable:
            raise
        except Exception:
            failed += 1                                    # a torn cross-section, not a verdict
            continue
        if image is None:
            continue
        read += 1

        # Drawing a curve on a pixel grid leaves a staircase, and a staircase has
        # one-pixel notches in it that no printer would ever be asked to make.
        # Closing by a pixel removes them, so what is measured below is the model's
        # own shape rather than the way it happened to land on the grid.
        solid = cv2.morphologyEx((image > 0).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        solid_area += float(solid.sum()) * pixel * pixel
        reach = cv2.distanceTransform(solid, cv2.DIST_L2, 5)     # half-width at every point
        if reach.size:
            widths.append(float(reach.max()) * 2.0 * pixel)

        # A printer cannot make anything narrower than its tool, and morphological
        # opening is that statement exactly: erode by the tool, then put back what
        # survived. Whatever does not come back is what the machine cannot lay down.
        # Asking instead for the widest circle in each island would answer a
        # different question — a 30 mm cube with a 0.15 mm fin on it is one island,
        # and its widest circle is 30 mm, which says nothing about the fin.
        for limit, points, bucket in ((smallest, missing_points, "missing"),
                                      (fragile, fragile_points, "fragile")):
            radius = max(1, int(round(limit / 2.0 / pixel)))
            if radius > 64:                                # a tool that coarse means all of it
                radius = 64
            size = radius * 2 + 1
            tool = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
            survives = cv2.morphologyEx(solid, cv2.MORPH_OPEN, tool)
            lost = ((solid > 0) & (survives == 0)).astype(np.uint8)
            if bucket == "fragile":
                lost[cut_already] = 0                      # already counted as missing outright
            else:
                cut_already = lost > 0
            if not lost.any():
                continue
            # A real feature is at least a few tool-widths of something. Anything
            # smaller is the last of the rasterising, and reporting it as a fault
            # would bury the true ones in hundreds of imaginary ones.
            floor = max(4, 3 * size)
            here = float(solid.sum())
            count, labels, stats, centroids = cv2.connectedComponentsWithStats(lost, 8)
            kept = 0.0
            spots = []
            for island in range(1, count):
                small = stats[island, cv2.CC_STAT_AREA]
                # ...but a model printed so small that its whole cross-section is a
                # few pixels across has no rastering noise to speak of — it is all
                # too fine. Never let the noise floor swallow a large share of the
                # layer, or "far too small to print" comes back as "prints as modelled".
                if small < floor and small < 0.2 * here:
                    continue
                kept += float(stats[island, cv2.CC_STAT_AREA])
                cx, cy = centroids[island]
                spot = np.array([origin[0] + cx * pixel, origin[1] + cy * pixel, 0.0, 1.0])
                place = (np.asarray(to_3d) @ spot)[:3]
                if bucket == "fragile":
                    points.append(place)
                else:
                    spots.append((island, place, float(small) * pixel * pixel))
            area = kept * pixel * pixel
            if bucket == "missing":
                if not spots:
                    continue
                if sure >= SURE_LAYERS:
                    sizes = [np.inf] * len(spots)
                else:
                    far = (cv2.distanceTransform((survives == 0).astype(np.uint8), cv2.DIST_L2, 5) * pixel
                           if survives.any() else None)
                    seen = []
                    for island, _place, _area in spots:
                        x, y, w, h = stats[island, :4]
                        rows, cols = np.nonzero(labels[y:y + h, x:x + w] == island)
                        rows, cols = rows + y, cols + x
                        flat_points = np.c_[origin[0] + cols * pixel, origin[1] + rows * pixel,
                                            np.zeros(len(rows)), np.ones(len(rows))]
                        seen.append(((flat_points @ np.asarray(to_3d).T)[:, :3],
                                     far[rows, cols] if far is not None else np.full(len(rows), np.inf)))
                    sizes = _stands_out(mesh, seen, float(z), pixel, tool, small_limit)
                for (_island, place, spot_area), size_mm in zip(spots, sizes):
                    if size_mm <= small_limit:
                        small_points.append(place)
                        small_sizes.append(size_mm)
                        small_area += spot_area
                    else:
                        points.append(place)
                        missing_area += spot_area
                sure += any(s > small_limit for s in sizes)
            else:
                fragile_area += area

    if solid_area and small_area / solid_area > SMALL_TOTAL:
        # Fine relief all over: each piece is small, but together it is how the model looks.
        missing_points += small_points
        missing_area += small_area
        small_points, small_sizes, small_area = [], [], 0.0

    if read == 0:
        raise NotMeasurable(i18n.t("engine.printability.no_sections"))
    if read / max(1, read + failed) < MIN_USABLE_LAYERS:
        raise NotMeasurable(i18n.t("engine.printability.few_sections", count=read + failed, read=read,
                                   total=read + failed))

    return {
        "layers_read": read, "layers_failed": failed, "layers_total": total_layers,
        "missing": np.asarray(missing_points).reshape(-1, 3),
        "fragile": np.asarray(fragile_points).reshape(-1, 3),
        "small": np.asarray(small_points).reshape(-1, 3),
        "small_mm": max(small_sizes) if small_sizes else 0.0,
        "missing_share": missing_area / solid_area if solid_area else 0.0,
        "small_share": small_area / solid_area if solid_area else 0.0,
        "fragile_share": fragile_area / solid_area if solid_area else 0.0,
        "narrowest_mm": float(min(widths)) if widths else None,
        "widest_mm": float(max(widths)) if widths else None,
        "coarse": bool(coarse), "raster_mm": round(pixel, 5),
    }


# --------------------------------------------------------------------------- the confirming measurement
def _wall_thickness(mesh):
    """
    Wall thickness at every vertex, by firing a ray into the surface.

    Returns None when the mesh is in no state to be asked: a ray needs a surface
    that reliably faces outwards, and a model with inconsistent winding or open
    holes gives confident nonsense instead of an error.
    """
    try:
        if not mesh.is_winding_consistent or not mesh.is_watertight:
            return None
        # Measured over the surface rather than at the corners. A vertex sits where
        # the modelling put it, and its normal is the average of the faces meeting
        # there: on a cube every vertex is a corner, so every ray runs down the body
        # diagonal and a 30 mm cube measures 52 mm thick. Points spread over the
        # faces, each carrying its own face's normal, ask the question properly.
        faces = np.asarray(mesh.faces, np.int64)
        corners = np.asarray(mesh.vertices, np.float64)[faces]
        take = np.arange(len(faces))
        if len(faces) > 200_000:
            take = np.linspace(0, len(faces) - 1, 200_000).astype(np.int64)
        points = corners[take].mean(axis=1)
        normals = np.asarray(mesh.face_normals, np.float64)[take]
        # Start the ray a little way in. Too little and rounding lets it strike the
        # very triangle it left, which reports every wall in the model as 0.000 mm —
        # a confident, uniform, completely wrong answer. The offset scales with the
        # model so it means the same thing on a 5 mm part and a 500 mm one.
        step = max(1e-4, float(mesh.scale) * 1e-5)
        MEM.need_rays(mesh)
        hits, ray_index, _ = mesh.ray.intersects_location(
            points - normals * step, -normals, multiple_hits=False)
        if not len(ray_index):
            return None
        distance = np.linalg.norm(hits - points[ray_index], axis=1)
        return {"points": points[ray_index], "thickness": distance}
    except Exception:
        return None                    # a confirmation that fails is simply absent


# --------------------------------------------------------------------------- putting it together
def _locate(points):
    """The location payload the viewport already knows how to highlight."""
    points = np.asarray(points, float).reshape(-1, 3)
    if not len(points):
        return None
    shown = points
    if len(points) > MAX_LOCATION_POINTS:
        shown = points[np.linspace(0, len(points) - 1, MAX_LOCATION_POINTS).astype(int)]
    low, high = points.min(axis=0), points.max(axis=0)
    return {"points": np.round(shown, 3).tolist(), "total": int(len(points)),
            "center": np.round((low + high) / 2, 3).tolist(),
            "extent": round(float(np.linalg.norm(high - low)), 3)}


def _fit(mesh, profile, part_sizes=None):
    """
    Does it fit on the plate, and if not by how much. `part_sizes` (x, y, z of each
    part, when the model is in separate parts): each part must fit, not all of them
    together, since they can go on plates of their own; the part that fits least is
    the one reported.
    """
    build = profile.get("build_mm") or [0, 0, 0]
    if not all(build):
        return None
    plate = np.asarray(build, float)
    sizes = np.asarray([mesh.extents] if part_sizes is None else part_sizes, float).reshape(-1, 3)
    # A part may be turned on the plate, so compare its footprint either way round.
    footprint = np.sort(sizes[:, :2], axis=1)
    bed = sorted(plate[:2])
    scales = np.minimum.reduce([bed[0] / np.maximum(footprint[:, 0], 1e-9),
                                bed[1] / np.maximum(footprint[:, 1], 1e-9),
                                plate[2] / np.maximum(sizes[:, 2], 1e-9)])
    worst = int(np.argmin(scales))
    size, foot = sizes[worst], footprint[worst]
    fits = foot[0] <= bed[0] and foot[1] <= bed[1] and size[2] <= plate[2]
    return {"fits": bool(fits), "size_mm": [round(float(v), 1) for v in size],
            "build_mm": [round(float(v), 1) for v in plate],
            "parts": int(len(sizes)),
            "largest_scale": round(float(scales[worst]), 2)}


def suggested_scale(mesh, profile, layers=12):
    """
    How much bigger the model has to be before nothing is lost.

    This is the answer people actually want and the only one that risks nothing:
    it changes no geometry, and it is exact for the size it names. None when it would
    take more than eight times, or cannot be told.
    """
    def keeps_all(scale):
        trial = mesh
        if scale != 1.0:
            trial = mesh.copy()
            trial.apply_scale(scale)
        return not len(_scan_layers(trial, profile, layers)["missing"])

    low = 1.0
    try:
        if keeps_all(low):
            return 1.0
    except NotMeasurable:
        return None
    # Many times bigger can be too big to measure on a fine screen: then the most that can be.
    for high in (8.0, 4.0, 2.0):
        try:
            if not keeps_all(high):
                return None
            break
        except NotMeasurable:
            continue
    else:
        return None
    for _ in range(6):
        middle = (low + high) / 2.0
        try:
            kept = keeps_all(middle)
        except NotMeasurable:
            return None
        if kept:
            high = middle
        else:
            low = middle
    return round(high, 2)


def check(mesh: trimesh.Trimesh, profile: dict, thorough: bool = False,
          with_scale: bool = True, part_sizes=None) -> dict:
    """
    Measure a model against one printer. `part_sizes`: the size of each part when the
    model is in separate parts (see `_fit`).

    Never invents a verdict: where the two measurements disagree, or the mesh is in
    no state to be measured, that is what comes back.
    """
    if mesh is None or not len(mesh.faces):
        raise NotMeasurable(i18n.t("engine.printability.no_model"))

    # Whether it fits on the plate is settled first, and cheaply. It is the one
    # answer that is always available, and a model too big to print is also the
    # case most likely to be too big to slice at the printer's resolution — so
    # finding that out first means the person is told the useful thing either way.
    fit = _fit(mesh, profile, part_sizes)
    oversized = fit and not fit["fits"]
    try:
        scan = _scan_layers(mesh, profile, THOROUGH_LAYERS if thorough else QUICK_LAYERS)
    except NotMeasurable:
        if not oversized:
            raise
        scan = None

    confirm = _wall_thickness(mesh) if scan is not None else None
    smallest = profile["min_feature_mm"]

    doubts = []
    if scan is None:
        doubts.append(i18n.t("engine.printability.doubt_oversized"))
    elif scan["coarse"]:
        doubts.append(i18n.t("engine.printability.doubt_coarse", microns=f"{scan['raster_mm'] * 1000:.0f}"))
    if confirm is None:
        doubts.append(i18n.t("engine.printability.doubt_unwound"))
    if scan and scan["layers_failed"]:
        doubts.append(i18n.t("engine.printability.doubt_unread", failed=scan['layers_failed'],
                             count=scan['layers_read'] + scan['layers_failed'],
                             total=scan['layers_read'] + scan['layers_failed']))

    agreed = None
    if confirm is not None and scan is not None:
        thin = confirm["thickness"] < smallest
        agreed = {
            "share_of_surface": float(thin.mean()),
            "thinnest_mm": float(np.percentile(confirm["thickness"], 0.5)),
            "median_mm": float(np.median(confirm["thickness"])),
            "points": confirm["points"][thin],
        }
        # Two measurements of the same model should tell the same story. When they
        # do not, that is itself the finding, and it is reported rather than hidden.
        sliced_share = scan["missing_share"]
        if abs(agreed["share_of_surface"] - sliced_share) > 0.25:
            doubts.append(i18n.t("engine.printability.doubt_disagree", sliced=_share(sliced_share),
                                 walls=_share(agreed['share_of_surface'])))

    issues = []
    if scan is not None and len(scan["missing"]):
        issues.append({
            "id": "unprintable_detail", "severity": "critical",
            "title": i18n.t("engine.printability.missing_title"),
            "detail": i18n.t("engine.printability.missing_detail", count=len(scan['missing']),
                             n=i18n.number(len(scan['missing'])), mm=_num(smallest, 3),
                             basis=profile['basis'], share=share_words(scan['missing_share'])),
            "count": int(len(scan["missing"])), "location": _locate(scan["missing"]),
        })
    small = scan is not None and len(scan["small"]) > 0
    if small:
        issues.append({
            "id": "small_detail", "severity": "warning",
            "title": i18n.t("engine.printability.small_title"),
            "detail": i18n.t("engine.printability.small_detail", count=len(scan['small']),
                             n=i18n.number(len(scan['small'])), mm=_num(smallest, 3), basis=profile['basis'],
                             size=_num(max(scan['small_mm'], 0.1), 1)),
            "count": int(len(scan["small"])), "location": _locate(scan["small"]),
        })
    if scan is not None and len(scan["fragile"]):
        issues.append({
            "id": "fragile_detail", "severity": "warning",
            "title": i18n.t("engine.printability.fragile_title"),
            "detail": i18n.t("engine.printability.fragile_detail", count=len(scan['fragile']),
                             n=i18n.number(len(scan['fragile'])), mm=_num(profile['fragile_below_mm'], 3)),
            "count": int(len(scan["fragile"])), "location": _locate(scan["fragile"]),
        })

    if oversized:
        issues.append({
            "id": "too_big", "severity": "critical", "title": i18n.t("engine.printability.too_big_title"),
            "detail": i18n.t("engine.printability.too_big_part" if fit.get("parts", 1) > 1
                             else "engine.printability.too_big_model",
                             size=" × ".join(_size(v) for v in fit['size_mm']),
                             plate=" × ".join(_size(v) for v in fit['build_mm']),
                             scale=_num(fit['largest_scale'], 2)),
            "count": 1, "location": None,
        })

    scale = (suggested_scale(mesh, profile)
             if (with_scale and scan is not None and len(scan["missing"])) else None)
    # A scale that would not fit on the plate is still worth saying: "it would need
    # to be four times bigger, which your printer cannot hold" is an answer. Going
    # quiet instead leaves the person with a problem and no number.
    scale_fits = None if scale is None or not fit else bool(scale <= fit["largest_scale"])

    printable = not any(i["severity"] == "critical" for i in issues)
    return {
        "printer": profile,
        "verdict": (i18n.t("engine.printability.verdict_ok") if printable and not issues else
                    i18n.t("engine.printability.verdict_small") if printable and small else
                    i18n.t("engine.printability.verdict_fragile") if printable else
                    i18n.t("engine.printability.verdict_lost")),
        "printable": printable,
        "issues": issues,
        "narrowest_mm": scan["narrowest_mm"] if scan else None,
        "widest_mm": scan["widest_mm"] if scan else None,
        "missing_share": scan["missing_share"] if scan else None,
        "small_share": scan["small_share"] if scan else None,
        "small_mm": round(scan["small_mm"], 2) if scan else None,
        "fragile_share": scan["fragile_share"] if scan else None,
        "layers_read": scan["layers_read"] if scan else 0,
        "layers_total": scan["layers_total"] if scan else 0,
        "thorough": bool(thorough),
        "confirmed": confirm is not None and not doubts,
        "doubts": doubts,
        "wall": None if agreed is None else {
            "thinnest_mm": round(agreed["thinnest_mm"], 4),
            "median_mm": round(agreed["median_mm"], 4),
            "share_below": round(agreed["share_of_surface"], 4),
        },
        "fit": fit,
        "suggested_scale": scale,
        "suggested_scale_fits": scale_fits,
        # A bare multiplier means nothing next to a model saved at 0.99 mm tall, which
        # is how most generated models arrive. The height it would end up at does.
        "suggested_height_mm": None if not scale else round(float(mesh.extents[2]) * scale, 1),
        "height_mm": round(float(mesh.extents[2]), 2),
        "estimate": describe_duration((scan["layers_total"] if scan else 0) * 0.02),
    }
