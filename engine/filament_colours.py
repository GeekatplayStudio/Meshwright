"""
Colours for a multi-filament printer.

A model arrives with a texture or vertex colours: thousands of shades. A printer
has a handful of spools. This module turns the first into the second, per triangle,
because that is what a slicer's "paint" is — each triangle belongs to one filament.

Three things make the reduction worth trusting rather than merely fast:

* **It works in OKLab**, a colour space in which equal distances look equally
  different. Averaging and comparing in RGB makes dark blues look closer to black
  than to light blue, which is exactly the mistake this is here to avoid.
* **Shades stay with their colour.** Every shade is first given a family — blue,
  red, brown, black, white... — by hue, so a shaded blue coat is one blue rather
  than a light blue, a dark blue and a grey fighting over three spools. Families
  are only merged or split afterwards, to reach the number of filaments asked for,
  and the merge that costs least to the eye is always the one taken: a small red
  detail on a white model survives where a large near-duplicate grey does not.
* **Nothing unprintable is left behind.** A speck of colour smaller than the nozzle
  can lay is repainted to match what surrounds it, since the slicer would otherwise
  spend a filament change on a dot nobody can see.

Nothing here invents a colour count: asked for six on a model with three distinct
colours, it returns three and says so.
"""
import numpy as np
from scipy import sparse
from scipy.optimize import linear_sum_assignment
from scipy.sparse import csgraph

MODES = ("families", "closest", "primary")
# What gives way when there are more colours than filaments:
#   "area"        the colours covering least surface (a small red loses to a second blue)
#   "difference"  the colours most alike (two blues become one, the small red is kept)
PRIORITIES = ("area", "difference")
MIN_DIFFERENT_SHARE = 0.001     # below this a colour is noise even when difference is what counts
# Judged by difference, a change of hue counts for this much more than a change of
# lightness. By the plain numbers a mid grey is further from a light grey than from a
# muted brown — but two greys are "the same colour, lighter", and the brown is not.
DIFFERENT_HUE = 3.0


def _apart(a, b) -> float:
    """How different two OKLab colours look, with hue weighing more than lightness."""
    d = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    return float(d[0] ** 2 + (DIFFERENT_HUE ** 2) * (d[1] ** 2 + d[2] ** 2))

# 32: what Bambu Studio paints (MAX_PHYSICAL_FILAMENT_COUNT) and what its paint code
# carries (colour_export.paint_code).
MIN_FILAMENTS, MAX_FILAMENTS = 2, 32

# A family holding less of the surface than this is folded into its nearest
# neighbour before anything else is decided: it is texture noise, not a colour.
MIN_FAMILY_SHARE = 0.004
# Two halves of a family closer than this in OKLab are the same colour to the eye
# (about twice the just-noticeable difference of ~0.02), so the family is not split.
MIN_SPLIT_DISTANCE = 0.09
MIN_SPLIT_SHARE = 0.01
NEUTRAL = ("black", "grey", "white")
NEUTRAL_APART = 5.0             # how much dearer it is to merge a grey into a colour than into a grey

# What "keep to primary colours" snaps each family to: plain, saturated colours of
# the kind every filament maker sells, rather than the model's own shade.
PRIMARY = {
    "black": "#1A1A1A", "white": "#FFFFFF", "grey": "#8E9089",
    "red": "#D9281C", "orange": "#F5841F", "yellow": "#F7D11E", "green": "#2E9E44",
    "cyan": "#18A5B8", "blue": "#1F5FD0", "purple": "#7B3FB5", "pink": "#EE6FA8",
    "brown": "#7A4A2B",
}
FAMILIES = tuple(PRIMARY)
SWATCHES = 32


# ------------------------------------------------------------------ colour space
def srgb_to_oklab(rgb) -> np.ndarray:
    """(N, 3) sRGB 0-255 -> (N, 3) OKLab."""
    c = np.asarray(rgb, dtype=np.float64).reshape(-1, 3) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    lms = lin @ np.array([[0.4122214708, 0.2119034982, 0.0883024619],
                          [0.5363325363, 0.6806995451, 0.2817188376],
                          [0.0514459929, 0.1073969566, 0.6299787005]])
    lms = np.cbrt(lms)
    return lms @ np.array([[0.2104542553, 1.9779984951, 0.0259040371],
                           [0.7936177850, -2.4285922050, 0.7827717662],
                           [-0.0040720468, 0.4505937099, -0.8086757660]])


def oklab_to_srgb(lab) -> np.ndarray:
    """(N, 3) OKLab -> (N, 3) sRGB uint8, clipped to what a screen can show."""
    lab = np.asarray(lab, dtype=np.float64).reshape(-1, 3)
    lms = lab @ np.array([[1.0, 1.0, 1.0],
                          [0.3963377774, -0.1055613458, -0.0894841775],
                          [0.2158037573, -0.0638541728, -1.2914855480]])
    lms = lms ** 3
    lin = lms @ np.array([[4.0767416621, -1.2684380046, -0.0041960863],
                          [-3.3077115913, 2.6097574011, -0.7034186147],
                          [0.2309699292, -0.3413193965, 1.7076147010]])
    lin = np.clip(lin, 0.0, 1.0)
    c = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)
    return np.clip(np.round(c * 255.0), 0, 255).astype(np.uint8)


def hex_to_rgb(value: str) -> np.ndarray:
    """'#1F5FD0' as three bytes. One reading of a colour for the whole engine (colour_math)."""
    from engine import colour_math as CM
    return CM.hex_to_rgb(value).astype(np.uint8)


def rgb_to_hex(rgb) -> str:
    r, g, b = (int(v) for v in np.asarray(rgb).reshape(3))
    return f"#{r:02X}{g:02X}{b:02X}"


def family_of(lab) -> np.ndarray:
    """
    The colour family of each OKLab colour, as an index into FAMILIES.

    Hue decides, except where there is too little colour for hue to mean anything
    (black, grey, white) and for brown, which is orange seen dark or dull and which
    nobody would call orange.
    """
    lab = np.asarray(lab, dtype=np.float64).reshape(-1, 3)
    light, a, b = lab[:, 0], lab[:, 1], lab[:, 2]
    chroma = np.hypot(a, b)
    hue = np.degrees(np.arctan2(b, a)) % 360.0

    out = np.empty(len(lab), dtype=np.int64)
    index = {name: i for i, name in enumerate(FAMILIES)}

    by_hue = np.select(
        [(hue >= 15) & (hue < 50), (hue >= 50) & (hue < 80), (hue >= 80) & (hue < 118),
         (hue >= 118) & (hue < 170), (hue >= 170) & (hue < 225), (hue >= 225) & (hue < 285),
         (hue >= 285) & (hue < 335)],
        [index["red"], index["orange"], index["yellow"], index["green"], index["cyan"],
         index["blue"], index["purple"]],
        default=index["pink"])
    out[:] = by_hue

    # A light, washed-out red or magenta is pink, whatever its exact hue.
    pinkish = ((hue < 50) | (hue >= 300)) & (light > 0.72) & (chroma < 0.16)
    out[pinkish] = index["pink"]

    warm = (hue >= 25) & (hue < 100)
    # Colour fades with darkness, so "dull" is judged against how light the shade is:
    # a deep red is still red, where the same hue with half the colour is brown.
    vivid = chroma / np.maximum(light, 1e-6)
    brown = warm & np.where(hue < 45, vivid < 0.28, (light < 0.62) | (chroma < 0.09))
    out[brown] = index["brown"]

    neutral = (chroma < 0.035) | ((light < 0.22) & (chroma < 0.08)) | ((light > 0.93) & (chroma < 0.06))
    # A dark or mid colour with only a tint of hue is a grey: slate, charcoal, gunmetal.
    # The shaded hide of a creature lit by its own blue glow is not "blue", and calling
    # it so spends a filament on something the eye reads as the body colour.
    neutral |= (light < 0.68) & (chroma < 0.075) & (vivid < 0.125)
    out[neutral & (light < 0.36)] = index["black"]
    out[neutral & (light >= 0.36) & (light <= 0.80)] = index["grey"]
    out[neutral & (light > 0.80)] = index["white"]
    return out


def name_of(rgb) -> str:
    """A plain name for one colour: 'dark blue', 'light grey', 'red'."""
    lab = srgb_to_oklab(np.asarray(rgb).reshape(1, 3))
    family = FAMILIES[int(family_of(lab)[0])]
    light = float(lab[0, 0])
    # A dull warm colour is sorted with the greys when colours are being chosen, since
    # it behaves like one beside a bright colour. Its name is another matter: a spool
    # of walnut brown called "dark grey" sends someone to the wrong shelf.
    chroma = float(np.hypot(lab[0, 1], lab[0, 2]))
    hue = float(np.degrees(np.arctan2(lab[0, 2], lab[0, 1])) % 360.0)
    if (family in ("black", "grey") and 20.0 <= hue < 100.0
            and chroma >= 0.035 and chroma / max(light, 1e-6) >= 0.07):
        return "dark brown" if light < 0.45 else "brown"
    if family in ("black", "white"):
        return family
    if family == "grey":
        return "dark grey" if light < 0.5 else ("light grey" if light > 0.7 else "grey")
    middle = float(srgb_to_oklab(hex_to_rgb(PRIMARY[family]).reshape(1, 3))[0, 0])
    if light < middle - 0.13:
        return f"dark {family}"
    if light > middle + 0.13:
        return f"light {family}"
    return family


# ------------------------------------------------------------------ reading colours
def _medoid(samples: np.ndarray) -> np.ndarray:
    """
    For each row of (N, S, 3) samples, the one sample most like the others.

    Not the mean, on purpose. A triangle lying across a red-and-white boundary has
    red samples and white ones, and their mean is a pink that appears nowhere on the
    model — which would then want a pink filament. The medoid is always a colour
    that is really there.
    """
    values = samples.astype(np.float32)
    spread = np.abs(values[:, :, None, :] - values[:, None, :, :]).sum(axis=(2, 3))
    pick = np.argmin(spread, axis=1)
    return samples[np.arange(len(samples)), pick]


def from_texture(corner_uv, image) -> np.ndarray | None:
    """One colour per face, read off the albedo texture through the face's own UVs."""
    if corner_uv is None or image is None:
        return None
    uv = np.asarray(corner_uv, dtype=np.float64)
    if uv.ndim != 3 or uv.shape[1:] != (3, 2) or not len(uv):
        return None
    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    height, width = pixels.shape[:2]
    # The centre, and a point two-thirds of the way toward each corner.
    weights = np.array([[1 / 3, 1 / 3, 1 / 3], [2 / 3, 1 / 6, 1 / 6],
                        [1 / 6, 2 / 3, 1 / 6], [1 / 6, 1 / 6, 2 / 3]])
    out = np.empty((len(uv), 3), dtype=np.uint8)
    step = 500_000                       # keeps the working arrays to tens of megabytes
    for start in range(0, len(uv), step):
        block = uv[start:start + step]
        points = np.einsum("sk,fkc->fsc", weights, block)
        u = np.mod(points[..., 0], 1.0)
        v = np.mod(1.0 - points[..., 1], 1.0)          # image rows run downwards
        x = np.minimum((u * width).astype(np.int64), width - 1)
        y = np.minimum((v * height).astype(np.int64), height - 1)
        out[start:start + step] = _medoid(pixels[y, x])
    return out


def corners_from_texture(corner_uv, image) -> np.ndarray | None:
    """The albedo texture's colour at each corner of each face, (F, 3, 3), read a little inside
    the face: exactly on a UV seam lies the edge of the picture, often the background beyond it."""
    uv = np.asarray(corner_uv, dtype=np.float64) if corner_uv is not None else np.zeros(0)
    if image is None or uv.ndim != 3 or uv.shape[1:] != (3, 2) or not len(uv):
        return None
    pixels = np.asarray(image.convert("RGB"), dtype=np.uint8)
    height, width = pixels.shape[:2]
    weights = np.full((3, 3), 0.08) + np.eye(3) * 0.76
    out = np.empty((len(uv), 3, 3), dtype=np.uint8)
    for start in range(0, len(uv), 500_000):
        points = np.einsum("sk,fkc->fsc", weights, uv[start:start + 500_000])
        x = np.minimum((np.mod(points[..., 0], 1.0) * width).astype(np.int64), width - 1)
        y = np.minimum((np.mod(1.0 - points[..., 1], 1.0) * height).astype(np.int64), height - 1)
        out[start:start + 500_000] = pixels[y, x]
    return out


# Paint is one filament per triangle, so a colour boundary can only be as fine as
# the triangles it crosses. These say when the triangles are too coarse for the
# picture on them, and how far to go in fixing that.
REFINE_EDGE_MM = 1.0            # fine enough that a boundary is within a nozzle or two
REFINE_MAX_FACES = 600_000
REFINE_MIXED_SHARE = 0.02       # this much of the surface has two colours inside one face
REFINE_COLOUR_GAP = 48          # ...meaning samples this far apart, summed over R, G, B


def mixed_share(corner_uv, image, face_area) -> float:
    """How much of the surface lies in faces whose texture holds clearly different colours."""
    uv = np.asarray(corner_uv, dtype=np.float64)
    pixels = np.asarray(image.convert("RGB"), dtype=np.int16)
    height, width = pixels.shape[:2]
    # Fifteen points spread evenly over the face: a detail has to be smaller than
    # a fifth of the triangle to slip between them.
    steps = 6
    weights = np.array([[i, j, steps - i - j] for i in range(1, steps) for j in range(1, steps - i)]
                       + [[steps / 3] * 3], dtype=np.float64) / steps
    points = np.einsum("sk,fkc->fsc", weights, uv)
    x = np.minimum((np.mod(points[..., 0], 1.0) * width).astype(np.int64), width - 1)
    y = np.minimum((np.mod(1.0 - points[..., 1], 1.0) * height).astype(np.int64), height - 1)
    samples = pixels[y, x]
    gap = np.abs(samples.max(axis=1) - samples.min(axis=1)).sum(axis=1)
    area = np.asarray(face_area, dtype=np.float64)
    return float(area[gap > REFINE_COLOUR_GAP].sum() / max(area.sum(), 1e-12))


def refine(mesh, corner_uv, edge_mm: float = REFINE_EDGE_MM, max_faces: int = REFINE_MAX_FACES):
    """
    Split every triangle in four, as often as it takes for the edges to come down
    to `edge_mm` or the face budget to run out, carrying the UVs along.

    Every triangle is split, not only the large ones: splitting some and not their
    neighbours leaves a vertex in the middle of the neighbour's edge, which is a
    crack, and a model with cracks is not a solid. New vertices sit exactly on the
    old edges, so the shape does not change by a hair.

    Returns (mesh, corner_uv, times split); the inputs themselves when nothing is needed.
    """
    import trimesh

    uv = np.asarray(corner_uv, dtype=np.float64)
    levels = 0
    while len(mesh.faces) * 4 <= max_faces and levels < 8:
        if float(np.percentile(mesh.edges_unique_length, 90)) <= edge_mm:
            break
        faces = np.asarray(mesh.faces, dtype=np.int64)
        middle = len(mesh.vertices) + np.asarray(mesh.faces_unique_edges, dtype=np.int64)   # per face: 01, 12, 20
        vertices = np.concatenate([mesh.vertices, mesh.vertices[mesh.edges_unique].mean(axis=1)])
        a, b, c = faces[:, 0], faces[:, 1], faces[:, 2]
        ab, bc, ca = middle[:, 0], middle[:, 1], middle[:, 2]
        split = np.stack([np.column_stack([a, ab, ca]), np.column_stack([ab, b, bc]),
                          np.column_stack([ca, bc, c]), np.column_stack([ab, bc, ca])], axis=1)
        ua, ub, uc = uv[:, 0], uv[:, 1], uv[:, 2]
        uab, ubc, uca = (ua + ub) / 2, (ub + uc) / 2, (uc + ua) / 2
        uv = np.stack([np.stack([ua, uab, uca], axis=1), np.stack([uab, ub, ubc], axis=1),
                       np.stack([uca, ubc, uc], axis=1), np.stack([uab, ubc, uca], axis=1)], axis=1).reshape(-1, 3, 2)
        mesh = trimesh.Trimesh(vertices=vertices, faces=split.reshape(-1, 3), process=False)
        levels += 1
    return mesh, (np.ascontiguousarray(uv, dtype=np.float32) if levels else corner_uv), levels


def from_visual(mesh) -> np.ndarray | None:
    """
    One colour per face from vertex or face colours, or None if the mesh has none
    worth the name (a single flat colour is the absence of colour information).
    """
    visual = getattr(mesh, "visual", None)
    kind = getattr(visual, "kind", None)
    faces = np.asarray(mesh.faces)
    try:
        if kind == "vertex":
            colours = np.asarray(visual.vertex_colors)[:, :3].astype(np.uint8)
            if len(colours) != len(mesh.vertices):
                return None
            rgb = _medoid(colours[faces])
        elif kind == "face":
            rgb = np.asarray(visual.face_colors)[:, :3].astype(np.uint8)
            if len(rgb) != len(faces):
                return None
        else:
            return None
    except Exception:
        return None
    if not len(rgb) or (rgb == rgb[0]).all():
        return None
    return np.ascontiguousarray(rgb)


# ------------------------------------------------------------------ reduction
class _Cluster:
    __slots__ = ("bins", "weight", "mean", "families")

    def __init__(self, bins, lab, weights, families):
        self.bins = np.asarray(bins, dtype=np.int64)
        self.weight = float(weights[self.bins].sum())
        self.mean = (lab[self.bins] * weights[self.bins, None]).sum(axis=0) / max(self.weight, 1e-12)
        self.families = dict(families)          # family name -> weight it brought


def _merge(a: _Cluster, b: _Cluster, lab, weights) -> _Cluster:
    families = dict(a.families)
    for name, weight in b.families.items():
        families[name] = families.get(name, 0.0) + weight
    return _Cluster(np.concatenate([a.bins, b.bins]), lab, weights, families)


def _ward(a: _Cluster, b: _Cluster) -> float:
    """What merging two clusters costs the eye: big and different is expensive."""
    gap = float(((a.mean - b.mean) ** 2).sum())
    return a.weight * b.weight / max(a.weight + b.weight, 1e-12) * gap


def _two_means(cluster: _Cluster, lab, weights):
    """Split one cluster in two along its own spread, or None if it is one colour."""
    points, w = lab[cluster.bins], weights[cluster.bins]
    if len(points) < 2:
        return None
    centred = points - cluster.mean
    cov = (centred * w[:, None]).T @ centred
    axis = np.linalg.eigh(cov)[1][:, -1]
    side = centred @ axis > 0
    for _ in range(12):
        if side.all() or not side.any():
            return None
        c0 = (points[~side] * w[~side, None]).sum(0) / w[~side].sum()
        c1 = (points[side] * w[side, None]).sum(0) / w[side].sum()
        again = ((points - c1) ** 2).sum(1) < ((points - c0) ** 2).sum(1)
        if (again == side).all():
            break
        side = again
    if side.all() or not side.any():
        return None
    return cluster.bins[~side], cluster.bins[side]


def _spread(cluster: _Cluster, lab, weights) -> float:
    return float((((lab[cluster.bins] - cluster.mean) ** 2).sum(1) * weights[cluster.bins]).sum())


def _by_family(lab, weights, count, split: bool, different: bool = False):
    family = family_of(lab)
    total = float(weights.sum())
    clusters = []
    for i, name in enumerate(FAMILIES):
        bins = np.flatnonzero(family == i)
        if len(bins) and weights[bins].sum() > 0:
            clusters.append(_Cluster(bins, lab, weights, {name: float(weights[bins].sum())}))

    def fold(index):
        small = clusters.pop(index)
        nearest = min(range(len(clusters)), key=lambda j: ((clusters[j].mean - small.mean) ** 2).sum())
        clusters[nearest] = _merge(clusters[nearest], small, lab, weights)

    # Noise first: a family too small to be a colour joins whatever it is nearest to.
    while len(clusters) > 1:
        smallest = min(range(len(clusters)), key=lambda j: clusters[j].weight)
        if clusters[smallest].weight / total >= (MIN_DIFFERENT_SHARE if different else MIN_FAMILY_SHARE):
            break
        fold(smallest)

    # Too many: take the merge the eye notices least, each time.
    def lead(cluster):
        return max(cluster.families, key=cluster.families.get)

    def cost(a, b):
        # A grey is a shade of black or of white before it is a shade of blue: the
        # slate hide of a creature belongs with its black, not with its glow, even
        # though by the numbers slate sits nearer to mid blue than to black.
        mixed = (lead(a) in NEUTRAL) != (lead(b) in NEUTRAL)
        # By difference, how much surface a colour covers is left out of it: the two
        # that look most alike go together, however large or small they are.
        apart = _apart(a.mean, b.mean) if different else _ward(a, b)
        return apart * (NEUTRAL_APART if mixed else 1.0)

    while len(clusters) > count:
        pairs = [(cost(clusters[i], clusters[j]), i, j)
                 for i in range(len(clusters)) for j in range(i + 1, len(clusters))]
        _, i, j = min(pairs)
        merged = _merge(clusters[i], clusters[j], lab, weights)
        clusters = [c for k, c in enumerate(clusters) if k not in (i, j)] + [merged]

    # Spools to spare: give a second one to the family with the most variety in it,
    # as long as its two halves really are different colours.
    while split and len(clusters) < count:
        best = None
        for index in sorted(range(len(clusters)), key=lambda k: -_spread(clusters[k], lab, weights)):
            halves = _two_means(clusters[index], lab, weights)
            if halves is None:
                continue
            parts = [_Cluster(h, lab, weights, {}) for h in halves]
            if min(p.weight for p in parts) / total < MIN_SPLIT_SHARE:
                continue
            if np.linalg.norm(parts[0].mean - parts[1].mean) < MIN_SPLIT_DISTANCE:
                continue
            best = (index, parts)
            break
        if best is None:
            break
        index, parts = best
        parent = clusters.pop(index)
        for part in parts:
            share = part.weight / max(parent.weight, 1e-12)
            part.families = {name: w * share for name, w in parent.families.items()}
            clusters.append(part)
    return clusters


def _by_distance(lab, weights, count, merge_below: float = MIN_SPLIT_DISTANCE / 2):
    """Weighted k-means in OKLab: the closest N colours, with no opinion about hue."""
    count = int(min(count, len(lab)))
    first = int(np.argmax(weights))
    centres = [lab[first]]
    gap = ((lab - lab[first]) ** 2).sum(1)                       # to the nearest centre so far
    while len(centres) < count:
        pick = int(np.argmax(gap * weights))                     # farthest heavy colour, no dice
        centres.append(lab[pick])
        gap = np.minimum(gap, ((lab - lab[pick]) ** 2).sum(1))
    centres = np.array(centres)
    label = np.zeros(len(lab), dtype=np.int64)
    for _ in range(30):
        # The same distances, a channel at a time: no (bins, colours, 3) array to build.
        d = (lab[:, 0:1] - centres[None, :, 0]) ** 2
        d += (lab[:, 1:2] - centres[None, :, 1]) ** 2
        d += (lab[:, 2:3] - centres[None, :, 2]) ** 2
        label = np.argmin(d, axis=1)
        total = np.bincount(label, weights=weights, minlength=count)
        sums = np.column_stack([np.bincount(label, weights=lab[:, c] * weights, minlength=count)
                                for c in range(3)])
        moved = centres.copy()
        filled = total > 0
        moved[filled] = sums[filled] / total[filled, None]
        if np.allclose(moved, centres, atol=1e-5):
            break
        centres = moved
    names = np.array(FAMILIES)[family_of(lab)]
    clusters = []
    for k in range(count):
        bins = np.flatnonzero(label == k)
        if not len(bins):
            continue
        families = {}
        for name in np.unique(names[bins]):
            families[str(name)] = float(weights[bins][names[bins] == name].sum())
        clusters.append(_Cluster(bins, lab, weights, families))
    # Two centres the eye cannot tell apart are one filament.
    merged = True
    while merged and len(clusters) > 1:
        merged = False
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if np.linalg.norm(clusters[i].mean - clusters[j].mean) < merge_below:
                    both = _merge(clusters[i], clusters[j], lab, weights)
                    clusters = [c for k, c in enumerate(clusters) if k not in (i, j)] + [both]
                    merged = True
                    break
            if merged:
                break
    return clusters


def _by_difference(lab, weights, count):
    """
    The N colours that differ most from one another, with no opinion about hue.

    The model's colours are first brought down to a few dozen, anything too small to
    be more than noise joins its nearest neighbour, and then the two that look most
    alike are merged, again and again, until N are left. A small red among two large
    blues survives: the blues are what is alike.
    """
    clusters = _by_distance(lab, weights, SWATCHES, merge_below=0.02)
    total = float(weights.sum())

    def nearest_pair(candidates):
        return min((_apart(clusters[i].mean, clusters[j].mean), i, j)
                   for i in candidates for j in range(len(clusters)) if i != j)

    def join(i, j):
        both = _merge(clusters[i], clusters[j], lab, weights)
        return [c for k, c in enumerate(clusters) if k not in (i, j)] + [both]

    while len(clusters) > 1:
        smallest = min(range(len(clusters)), key=lambda k: clusters[k].weight)
        if clusters[smallest].weight / total >= MIN_DIFFERENT_SHARE:
            break
        clusters = join(*nearest_pair([smallest])[1:])
    while len(clusters) > count:
        clusters = join(*nearest_pair(range(len(clusters)))[1:])
    while len(clusters) > 1:
        gap, i, j = nearest_pair(range(len(clusters)))
        if gap >= (MIN_SPLIT_DISTANCE / 2) ** 2:
            break
        clusters = join(i, j)
    return clusters


def _bins(rgb, area):
    """
    Faces grouped by colour, five bits a channel: 32,768 possible bins, a few
    thousand in practice. Clustering then costs the same on fifty thousand faces as
    on five million. Returns (bin of each face, OKLab mean of each bin, area of each bin).
    """
    key = ((rgb[:, 0].astype(np.int64) >> 3) << 10) | ((rgb[:, 1].astype(np.int64) >> 3) << 5)         | (rgb[:, 2].astype(np.int64) >> 3)
    _, bin_of_face = np.unique(key, return_inverse=True)
    bin_of_face = bin_of_face.reshape(-1)
    weights = np.bincount(bin_of_face, weights=area)
    linear = srgb_to_oklab(rgb)
    lab = np.column_stack([np.bincount(bin_of_face, weights=linear[:, c] * area) for c in range(3)])
    lab /= weights[:, None]
    return bin_of_face, lab, weights


def face_hsv(rgb) -> np.ndarray:
    """
    Hue (0-360), saturation (0-100) and brightness (0-100) of each colour, as every
    colour picker shows them: red at 0, yellow 60, green 120, cyan 180, blue 240,
    magenta 300. This is the scale a person sets a hue range on.
    """
    c = np.asarray(rgb, dtype=np.float32).reshape(-1, 3) / 255.0
    high, low = c.max(axis=1), c.min(axis=1)
    span = high - low
    safe = np.where(span > 0, span, 1.0)
    r, g, b = c[:, 0], c[:, 1], c[:, 2]
    hue = np.where(high == r, ((g - b) / safe) % 6.0,
                   np.where(high == g, (b - r) / safe + 2.0, (r - g) / safe + 4.0)) * 60.0
    hue = np.where(span > 0, hue, 0.0)
    saturation = np.where(high > 0, span / np.where(high > 0, high, 1.0), 0.0) * 100.0
    return np.column_stack([hue, saturation, high * 100.0]).astype(np.float32)


def in_range(hsv, hue=None, saturation=None, brightness=None) -> np.ndarray:
    """
    Which colours fall inside the given ranges. `hue` is (from, to) in degrees and
    runs clockwise, so (330, 30) is the reds either side of zero; a colour with no
    saturation at all has no hue and is never matched by one.
    """
    hsv = np.asarray(hsv).reshape(-1, 3)
    keep = np.ones(len(hsv), dtype=bool)
    if hue is not None:
        start, end = float(hue[0]) % 360.0, float(hue[1]) % 360.0
        h = hsv[:, 0]
        inside = (h >= start) & (h <= end) if start <= end else (h >= start) | (h <= end)
        if float(hue[1]) - float(hue[0]) >= 360.0:
            inside = np.ones(len(hsv), dtype=bool)
        keep &= inside & (hsv[:, 1] > 0)
    for column, limits in ((1, saturation), (2, brightness)):
        if limits is not None:
            keep &= (hsv[:, column] >= float(limits[0])) & (hsv[:, column] <= float(limits[1]))
    return keep


def swatches(face_rgb, face_area, limit: int = SWATCHES):
    """
    The model's colours brought down to at most `limit` — few enough to look through
    and decide, one at a time, which filament each should be printed in.

    Returns (swatch number of each face, 1-based uint8;
             [{id, hex, name, family, hue, saturation, brightness, share}] largest first).
    """
    rgb = np.asarray(face_rgb, dtype=np.uint8).reshape(-1, 3)
    area = np.asarray(face_area, dtype=np.float64).reshape(-1)
    area = np.where(area > 0, area, 1e-12)
    bin_of_face, lab, weights = _bins(rgb, area)
    limit = int(np.clip(limit, 2, 64))
    clusters = _by_distance(lab, weights, limit, merge_below=0.02)
    clusters.sort(key=lambda c: -c.weight)
    total = float(weights.sum())
    of_bin = np.zeros(len(weights), dtype=np.uint8)
    table = []
    for number, cluster in enumerate(clusters, start=1):
        of_bin[cluster.bins] = number
        colour = oklab_to_srgb(cluster.mean)[0]
        hue, saturation, brightness = (float(v) for v in face_hsv(colour)[0])
        lead = max(cluster.families, key=cluster.families.get) if cluster.families else "grey"
        table.append({"id": number, "hex": rgb_to_hex(colour), "name": name_of(colour), "family": lead,
                      "hue": round(hue), "saturation": round(saturation), "brightness": round(brightness),
                      "share": round(cluster.weight / total, 4)})
    return of_bin[bin_of_face], table


def reduce(face_rgb, face_area, count: int = 4, mode: str = "families", filaments=None,
           priority: str = "area") -> dict:
    """
    Assign every face to one of at most `count` filaments.

    `mode`
        "families"  shades stay with their colour; each filament is the model's own
                    average shade of that colour. The default.
        "closest"   the N colours nearest to the original, by eye, with no grouping.
        "primary"   as "families", but each filament is a plain primary colour
                    (a standard red, not this model's brick red).
    `priority`
        What gives way when there are more colours than filaments: "area" merges the
        colours covering least surface, "difference" the colours most alike.
    `filaments`
        Hex colours of the spools actually owned. Each filament chosen is then
        swapped for the nearest of these, no spool used twice while there are enough.

    Returns {"slots": uint8 (F,), 1-based, in order of surface covered;
             "palette": [{slot, hex, name, family, share, faces, includes}], "notes": [...]}.
    """
    rgb = np.asarray(face_rgb, dtype=np.uint8).reshape(-1, 3)
    if not len(rgb):
        raise ValueError("There are no coloured faces to work from.")
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if priority not in PRIORITIES:
        raise ValueError(f"priority must be one of {PRIORITIES}")
    different = priority == "difference"
    count = int(np.clip(count, 1, MAX_FILAMENTS))
    area = np.asarray(face_area, dtype=np.float64).reshape(-1)
    if len(area) != len(rgb):
        raise ValueError("face_area must have one entry per face")
    area = np.where(area > 0, area, 1e-12)

    bin_of_face, lab, weights = _bins(rgb, area)
    total = float(weights.sum())

    if mode == "closest":
        clusters = _by_difference(lab, weights, count) if different else _by_distance(lab, weights, count)
    else:
        clusters = _by_family(lab, weights, count, split=(mode == "families"), different=different)

    notes = []
    colours = []
    for cluster in clusters:
        lead = max(cluster.families, key=cluster.families.get) if cluster.families else "grey"
        if mode == "primary":
            colours.append(hex_to_rgb(PRIMARY[lead]))
        else:
            colours.append(oklab_to_srgb(cluster.mean)[0])
    colours = np.array(colours, dtype=np.uint8).reshape(-1, 3)

    owned = [hex_to_rgb(h) for h in (filaments or [])]
    if owned:
        have = srgb_to_oklab(np.array(owned))
        want = srgb_to_oklab(colours)
        cost = ((want[:, None, :] - have[None]) ** 2).sum(2)
        if len(owned) >= len(clusters):
            rows, cols = linear_sum_assignment(cost * np.array([c.weight for c in clusters])[:, None])
            choice = np.empty(len(clusters), dtype=np.int64)
            choice[rows] = cols
        else:
            choice = np.argmin(cost, axis=1)
            notes.append(f"Only {len(owned)} filament colours were given, so some of the model's "
                         "colours share a spool.")
        merged = {}
        for index, pick in enumerate(choice):
            merged[int(pick)] = (_merge(merged[int(pick)], clusters[index], lab, weights)
                                 if int(pick) in merged else clusters[index])
        clusters = list(merged.values())
        colours = np.array([owned[pick] for pick in merged], dtype=np.uint8).reshape(-1, 3)

    order = np.argsort([-c.weight for c in clusters], kind="stable")
    slot_of_bin = np.zeros(len(weights), dtype=np.uint8)
    palette = []
    for slot, index in enumerate(order, start=1):
        cluster = clusters[int(index)]
        slot_of_bin[cluster.bins] = slot
        lead = max(cluster.families, key=cluster.families.get) if cluster.families else "grey"
        includes = [{"family": name, "share": round(weight / total, 4)}
                    for name, weight in sorted(cluster.families.items(), key=lambda kv: -kv[1])
                    if weight / total >= 0.001]
        swatch = colours[int(index)]
        palette.append({"slot": slot, "hex": rgb_to_hex(swatch), "name": name_of(swatch),
                        "family": lead, "includes": includes})
        # Everything that went into this filament and is not what it ended up being
        # called. Red, white and yellow averaged into a brown are all three "merged".
        big = [i for i in includes if i["share"] >= MIN_FAMILY_SHARE]
        extra = [i for i in big if i["family"] not in palette[-1]["name"]]
        if extra and len(big) > 1 and mode != "closest":
            listed = ", ".join(f"{i['family']} ({i['share']:.0%})" for i in extra)
            several = len(extra) > 1
            notes.append(f"{listed} {'were' if several else 'was'} merged into {palette[-1]['name']}: "
                         f"there were not enough filaments to keep {'them' if several else 'it'} separate.")

    slots = slot_of_bin[bin_of_face]
    if len(palette) < count:
        notes.insert(0, f"This model has {len(palette)} distinct colour"
                        f"{'s' if len(palette) != 1 else ''}, so {len(palette)} filament"
                        f"{'s are' if len(palette) != 1 else ' is'} used rather than {count}.")
    return {"slots": slots, "palette": measure(slots, area, palette), "notes": notes,
            "mode": mode, "requested": count, "priority": priority}


def measure(slots, face_area, palette) -> list:
    """Refresh each palette entry's share of the surface and face count; drop the unused."""
    slots = np.asarray(slots)
    area = np.asarray(face_area, dtype=np.float64)
    total = float(area.sum()) or 1.0
    per_slot = np.bincount(slots, weights=area, minlength=len(palette) + 1)
    faces = np.bincount(slots, minlength=len(palette) + 1)
    out = []
    for entry in palette:
        slot = int(entry["slot"])
        out.append(dict(entry, share=round(float(per_slot[slot]) / total, 4), faces=int(faces[slot])))
    return out


def compact(slots, palette):
    """Renumber so the slots in use are 1..k with no gaps, largest first as given."""
    slots = np.asarray(slots, dtype=np.uint8)
    used = [e for e in palette if e.get("faces", 1) > 0 and (slots == e["slot"]).any()]
    remap = np.zeros(256, dtype=np.uint8)
    out = []
    for new, entry in enumerate(used, start=1):
        remap[int(entry["slot"])] = new
        out.append(dict(entry, slot=new))
    return remap[slots], out


# ------------------------------------------------------------------ cleaning up
def despeckle(mesh, slots, min_detail_mm: float = 0.8, passes: int = 3):
    """
    Repaint islands of colour too small to print so they match what surrounds them.

    An island is a connected patch of one filament. Below `min_detail_mm` squared —
    two lines of a 0.4 mm nozzle, by default — it cannot be laid down as a separate
    colour, and costs a filament change per layer for nothing. Each is given to the
    neighbour it shares the longest border with.

    Returns (slots, number of faces repainted).
    """
    slots = np.asarray(slots, dtype=np.uint8).copy()
    adjacency = np.asarray(mesh.face_adjacency, dtype=np.int64)
    if min_detail_mm <= 0 or not len(adjacency) or len(slots) != len(mesh.faces):
        return slots, 0
    area = np.asarray(mesh.area_faces, dtype=np.float64)
    edges = np.asarray(mesh.face_adjacency_edges, dtype=np.int64)
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    border = np.linalg.norm(vertices[edges[:, 0]] - vertices[edges[:, 1]], axis=1)
    threshold = float(min_detail_mm) ** 2
    count = len(slots)
    changed = np.zeros(count, dtype=bool)

    for _ in range(max(1, int(passes))):
        same = slots[adjacency[:, 0]] == slots[adjacency[:, 1]]
        graph = sparse.coo_matrix((np.ones(int(same.sum()), dtype=np.int8),
                                   (adjacency[same, 0], adjacency[same, 1])), shape=(count, count))
        regions, label = csgraph.connected_components(graph, directed=False)
        if regions < 2:
            break
        region_area = np.bincount(label, weights=area, minlength=regions)
        small = region_area < threshold
        if not small.any():
            break
        # Border length between each small region and each neighbouring colour.
        cross = ~same
        a, b, length = adjacency[cross, 0], adjacency[cross, 1], border[cross]
        votes = sparse.coo_matrix(
            (np.concatenate([length, length]),
             (np.concatenate([label[a], label[b]]),
              np.concatenate([slots[b].astype(np.int64), slots[a].astype(np.int64)]))),
            shape=(regions, int(slots.max()) + 1)).tocsr()
        winner = np.asarray(votes.argmax(axis=1)).reshape(-1)
        has_neighbour = np.asarray(votes.max(axis=1).todense()).reshape(-1) > 0
        repaint = small & has_neighbour
        target = repaint[label]
        if not target.any():
            break
        slots[target] = winner[label[target]].astype(np.uint8)
        changed |= target
    return slots, int(changed.sum())


def smooth_boundaries(mesh, slots, passes: int = 2):
    """
    Take the single-triangle teeth off the boundaries between colours.

    Paint is per triangle, so a boundary follows the mesh's edges, and where the
    original colour faded across a row of triangles it comes out as a saw: every
    other triangle poking into the neighbouring colour. A triangle with two or more
    of its three neighbours agreeing on a different filament is such a tooth, and
    joins them. Straight boundaries and real corners have at most one, and stay.

    Returns (slots, number of faces repainted).
    """
    slots = np.asarray(slots, dtype=np.uint8).copy()
    adjacency = np.asarray(mesh.face_adjacency, dtype=np.int64)
    count = len(slots)
    if not len(adjacency) or count != len(mesh.faces):
        return slots, 0
    # Up to three neighbours per face, -1 where an edge is open.
    both = np.concatenate([adjacency, adjacency[:, ::-1]])
    both = both[np.argsort(both[:, 0], kind="stable")]
    rank = np.arange(len(both)) - np.searchsorted(both[:, 0], both[:, 0])
    keep = rank < 3
    neighbour = np.full((count, 3), -1, dtype=np.int64)
    neighbour[both[keep, 0], rank[keep]] = both[keep, 1]
    changed = np.zeros(count, dtype=bool)
    for _ in range(max(1, int(passes))):
        around = np.where(neighbour >= 0, slots[np.clip(neighbour, 0, None)].astype(np.int64), -1)
        a, b, c = around[:, 0], around[:, 1], around[:, 2]
        majority = np.where((a == b) | (a == c), a, np.where(b == c, b, -1))
        tooth = (majority > 0) & (majority != slots)
        if not tooth.any():
            break
        slots[tooth] = majority[tooth].astype(np.uint8)
        changed |= tooth
    return slots, int(changed.sum())


def split_vertices(vertices, faces, slots):
    """
    Give every colour its own copy of the vertices on a colour boundary.

    A vertex shared by a red face and a white one can only carry one colour, so a
    renderer blends across the triangle and the boundary turns into a smear. With
    the vertex duplicated the edge is as sharp on screen as it will be in plastic.
    Existing vertex indices stay valid — copies are appended — so anything already
    indexed against these vertices (open-edge overlays) still points at the right place.

    Returns (vertices, faces, vertex_slots, source_vertex).
    """
    vertices = np.asarray(vertices)
    faces = np.asarray(faces, dtype=np.int64)
    corner_vertex = faces.reshape(-1)
    corner_slot = np.repeat(np.asarray(slots, dtype=np.int64), 3)
    key = corner_vertex * 256 + corner_slot
    unique, first, inverse = np.unique(key, return_index=True, return_inverse=True)
    pair_vertex, pair_slot = unique // 256, unique % 256

    # The first slot seen at a vertex keeps the original index; later ones are appended.
    is_first = np.ones(len(unique), dtype=bool)
    is_first[1:] = pair_vertex[1:] != pair_vertex[:-1]
    new_index = np.empty(len(unique), dtype=np.int64)
    new_index[is_first] = pair_vertex[is_first]
    extra = np.flatnonzero(~is_first)
    new_index[extra] = len(vertices) + np.arange(len(extra))

    out_vertices = np.concatenate([vertices, vertices[pair_vertex[extra]]]) if len(extra) else vertices
    vertex_slots = np.zeros(len(out_vertices), dtype=np.uint8)
    vertex_slots[new_index] = pair_slot
    source = np.concatenate([np.arange(len(vertices)), pair_vertex[extra]])
    return out_vertices, new_index[inverse.reshape(-1)].reshape(-1, 3), vertex_slots, source


# ------------------------------------------------------------------ following an edit
def nearest_faces(source, points, shortlist: int = 8) -> np.ndarray:
    """
    For each point, the face of `source` it lies on or nearest to.

    A shortlist by face centre, then the true distance to each triangle on it. The
    centre alone gets long thin triangles wrong — the nearest centre is often the
    neighbour's — and that is exactly where a colour boundary would then wander.
    """
    from scipy.spatial import cKDTree
    import trimesh

    triangles = np.asarray(source.triangles, dtype=np.float64)
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if not len(triangles) or not len(points):
        return np.zeros(len(points), dtype=np.int64)
    centre = triangles.mean(axis=1)
    # No point of a triangle is further from its centre than its furthest corner, so a
    # candidate whose centre is further than (best so far + that reach) cannot be nearer:
    # it is skipped without measuring. Exact, and about half the time.
    reach = np.linalg.norm(triangles - centre[:, None, :], axis=2).max(axis=1)
    tree = cKDTree(centre)
    far, candidates = tree.query(points, k=min(int(shortlist), len(triangles)), workers=-1)
    candidates = candidates.reshape(len(points), -1)
    far = far.reshape(len(points), -1)
    best = np.full(len(points), np.inf)
    face = np.zeros(len(points), dtype=np.int64)
    for column in range(candidates.shape[1]):
        rows = np.flatnonzero(far[:, column] - reach[candidates[:, column]] < best)
        if not len(rows):
            continue
        fid = candidates[rows, column]
        gap = np.linalg.norm(trimesh.triangles.closest_point(triangles[fid], points[rows]) - points[rows], axis=1)
        closer = gap < best[rows]
        best[rows[closer]], face[rows[closer]] = gap[closer], fid[closer]
    return face


def carry(source, values, target, face_order=None):
    """
    Bring one-value-per-face data (colours, filament slots) onto an edited mesh.

    Exact when the faces are the same ones — untouched, or merely reordered by shell
    separation, in which case `face_order` says how. Otherwise each new face takes
    the value of the old face its centre sits on, so a repaired or simplified model
    keeps its colours where they were.
    """
    if values is None or source is None or target is None:
        return None
    values = np.asarray(values)
    count = len(target.faces)
    if not count or not len(values):
        return None
    if len(values) == len(source.faces) == count and len(source.vertices) == len(target.vertices) \
            and np.array_equal(np.asarray(source.faces), np.asarray(target.faces)):
        return values
    if face_order is not None and len(face_order) == count and len(values) == len(source.faces) \
            and len(source.faces) == count:
        return np.ascontiguousarray(values[np.asarray(face_order)])
    if len(values) != len(source.faces):
        return None
    return np.ascontiguousarray(values[nearest_faces(source, target.triangles_center)])
