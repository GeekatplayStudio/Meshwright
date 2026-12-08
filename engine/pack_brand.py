"""
A model pack's own look: a background picture instead of a plain colour, and a
small logo in a corner of every picture and video, like a watermark.

Both are kept in %LOCALAPPDATA%\\Meshwright\\pack-brand, with where the logo goes in
settings.json, so they stay from one run to the next until the person replaces or
removes them. The app's Model pack card draws them into the pictures and videos it
renders; the pack's own pages (the index and the 3D preview) carry them too, so a
pack made over MCP has them as well.
"""
import base64
import io
import os
import shutil
import tempfile

from PIL import Image

from engine import settings as SETTINGS

CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
# A watermark: small, see-through, out of the way of the model.
DEFAULT_CORNER, DEFAULT_SIZE, DEFAULT_OPACITY = "bottom-right", 0.12, 0.6
SIZE_RANGE, OPACITY_RANGE = (0.04, 0.35), (0.1, 1.0)
# Gap between the logo and the picture's edges, as a share of its shorter side.
MARGIN = 0.03
# Pictures are drawn at up to 3840 px; a bigger background only costs memory.
BACKGROUND_MAX_PX, LOGO_MAX_PX = 4096, 1024
MAX_FILE_MB, MAX_PIXELS = 60, 120_000_000
KEY = "pack_brand"


class BrandError(ValueError):
    pass


def folder() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "Meshwright", "pack-brand")
    os.makedirs(path, exist_ok=True)
    return path


def _read_source(source, what: str):
    """An image from a file path or a data: URL, as (PIL image, a name to show)."""
    from engine.model_pack import decode_data_url

    text = str(source or "").strip()
    if not text:
        raise BrandError(f"Choose a picture file for the {what}.")
    if text.startswith("data:"):
        try:
            data = decode_data_url(text)
        except Exception:
            raise BrandError(f"That {what} picture could not be read. Save it as a PNG or JPEG file and choose that.")
        name = f"pasted {what}"
    else:
        if not os.path.isfile(text):
            raise BrandError(f"There is no file at {text}. Check the path, or choose the picture again.")
        if os.path.getsize(text) > MAX_FILE_MB * 1048576:
            raise BrandError(f"That picture is over {MAX_FILE_MB} MB. Save a smaller copy (under "
                             f"{BACKGROUND_MAX_PX} pixels across is plenty) and choose that.")
        with open(text, "rb") as handle:
            data = handle.read()
        name = os.path.basename(text)
    try:
        image = Image.open(io.BytesIO(data))
        if image.width * image.height > MAX_PIXELS:
            raise BrandError(f"That picture is {image.width:,} x {image.height:,} pixels, too big to use. "
                             f"Save a copy under {BACKGROUND_MAX_PX} pixels across and choose that.")
        image.load()
    except BrandError:
        raise
    except Exception:
        raise BrandError(f"'{name}' is not a picture Meshwright can read. Use a PNG, JPEG, WebP or BMP file.")
    return image, name[:120]


def _shrink(image: Image.Image, longest: int) -> Image.Image:
    if max(image.size) > longest:
        image = image.copy()
        image.thumbnail((longest, longest), Image.LANCZOS)
    return image


def _write(image: Image.Image, name: str, fmt: str, **options) -> str:
    """Save into the brand folder by writing a temporary file and swapping it in."""
    target = os.path.join(folder(), name)
    handle, temp = tempfile.mkstemp(dir=folder(), suffix=".part")
    os.close(handle)
    try:
        image.save(temp, fmt, **options)
        os.replace(temp, target)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    return target


def _stored() -> dict:
    found = SETTINGS.get(KEY) or {}
    return found if isinstance(found, dict) else {}


def _remember(found: dict) -> None:
    SETTINGS.put(KEY, found or None)


def _number(value, low, high, default, what):
    if value in (None, "", 0):
        return default
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise BrandError(f"The logo {what} must be a number between {low:g} and {high:g}.")
    if not low <= value <= high:
        raise BrandError(f"The logo {what} must be between {low:g} and {high:g}; {value:g} was given.")
    return round(value, 3)


def state() -> dict:
    """What is set now: {"background": {...} or None, "logo": {...} or None}."""
    found = _stored()
    out = {"background": None, "logo": None, "corners": list(CORNERS),
           "size_range": list(SIZE_RANGE), "opacity_range": list(OPACITY_RANGE)}
    for kind in ("background", "logo"):
        entry = found.get(kind)
        if isinstance(entry, dict) and entry.get("file"):
            path = os.path.join(folder(), os.path.basename(entry["file"]))
            if os.path.isfile(path):
                out[kind] = dict(entry, path=path)
    if out["logo"]:
        logo = out["logo"]
        logo["corner"] = logo.get("corner") if logo.get("corner") in CORNERS else DEFAULT_CORNER
        logo.setdefault("size", DEFAULT_SIZE)
        logo.setdefault("opacity", DEFAULT_OPACITY)
    return out


def set_background(source) -> dict:
    image, name = _read_source(source, "background")
    image = _shrink(image, BACKGROUND_MAX_PX)
    has_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
    if has_alpha:
        # A background is the back of the picture: see-through parts would show the colour
        # behind it, which is not what the person chose. White shows what they meant.
        flat = Image.new("RGB", image.size, (255, 255, 255))
        flat.paste(image.convert("RGBA"), mask=image.convert("RGBA").split()[3])
        image = flat
    image = image.convert("RGB")
    for old in ("background.png",):
        old = os.path.join(folder(), old)
        if os.path.exists(old):
            os.remove(old)
    _write(image, "background.jpg", "JPEG", quality=92)
    found = _stored()
    found["background"] = {"file": "background.jpg", "name": name, "width": image.width, "height": image.height}
    _remember(found)
    return state()


def set_logo(source=None, corner=None, size=None, opacity=None) -> dict:
    """A new logo picture, or (with no `source`) a new place, size or strength for the one set."""
    found = _stored()
    logo = dict(found.get("logo") or {})
    if source not in (None, ""):
        image, name = _read_source(source, "logo")
        image = _shrink(image.convert("RGBA"), LOGO_MAX_PX)
        _write(image, "logo.png", "PNG")
        logo.update(file="logo.png", name=name, width=image.width, height=image.height)
    elif not logo.get("file") or not os.path.isfile(os.path.join(folder(), "logo.png")):
        raise BrandError("There is no logo yet. Choose a logo picture first (a PNG with a see-through "
                         "background looks best).")
    if corner not in (None, ""):
        corner = str(corner).strip().lower().replace(" ", "-").replace("_", "-")
        if corner not in CORNERS:
            raise BrandError(f"The logo goes in one of the corners: {', '.join(CORNERS)}.")
        logo["corner"] = corner
    logo.setdefault("corner", DEFAULT_CORNER)
    logo["size"] = _number(size, *SIZE_RANGE, logo.get("size", DEFAULT_SIZE), "size")
    logo["opacity"] = _number(opacity, *OPACITY_RANGE, logo.get("opacity", DEFAULT_OPACITY), "strength")
    found["logo"] = logo
    _remember(found)
    return state()


def clear(what: str = "both") -> dict:
    what = str(what or "both").strip().lower()
    if what not in ("background", "logo", "both"):
        raise BrandError("Say what to remove: background, logo or both.")
    found = _stored()
    for kind, file in (("background", "background.jpg"), ("logo", "logo.png")):
        if what in (kind, "both"):
            found.pop(kind, None)
            path = os.path.join(folder(), file)
            if os.path.exists(path):
                os.remove(path)
    _remember(found)
    return state()


def data_url(path: str) -> str:
    mime = "image/png" if path.lower().endswith(".png") else "image/jpeg"
    with open(path, "rb") as handle:
        return f"data:{mime};base64," + base64.b64encode(handle.read()).decode("ascii")


def placement(width: int, height: int, logo_w: int, logo_h: int, corner: str = DEFAULT_CORNER,
              size: float = DEFAULT_SIZE) -> tuple:
    """
    Where the logo sits on a width x height picture: (x, y, w, h) in pixels.

    Its longer side is `size` of the picture's shorter side, so it is the same size
    on a wide picture and a tall one; it keeps its own shape; it sits MARGIN in from
    the two edges of its corner.
    """
    short = min(width, height)
    scale = size * short / max(logo_w, logo_h, 1)
    w, h = max(1, round(logo_w * scale)), max(1, round(logo_h * scale))
    gap = round(MARGIN * short)
    x = gap if corner.endswith("left") else width - w - gap
    y = gap if corner.startswith("top") else height - h - gap
    return x, y, w, h


def copy_into(target_folder: str) -> dict:
    """Copy what is set into a pack's folder; {"background": path, "logo": path} of the copies."""
    now = state()
    out = {}
    for kind in ("background", "logo"):
        if now[kind]:
            os.makedirs(target_folder, exist_ok=True)
            dest = os.path.join(target_folder, os.path.basename(now[kind]["path"]))
            shutil.copyfile(now[kind]["path"], dest)
            out[kind] = dest
    return out
