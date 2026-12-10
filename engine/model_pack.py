"""
A model pack: everything a finished model needs to go on a website or a shop page,
in one folder.

    <name> - model pack/
        model/        the fixed model: GLB (textured), OBJ (textured), 3MF and STL
        pictures/     high-resolution renders from every side, landscape and portrait
        turntable/    a 360-degree turn as MP4 (16:9 and 9:16), animated GIF and WebP
        web/          a light GLB for 3D viewers on a web page, and a page that shows it
        index.html    everything at a glance, with the code to put each piece on a site
        README.txt    what each file is for

The pictures and the turntable are drawn by the app's own 3D view, so they look the
way the model looks on screen, textures and all. The view hands each picture and each
frame over as it is drawn; this module only writes them down. Nothing here needs the
window, so all of it can be tested on its own.

Video is H.264 in an MP4, written by Windows' own encoder (Media Foundation, through
OpenCV), which every browser, phone and video site plays. Where that encoder is
missing — the "N" editions of Windows ship without it — the MP4 falls back to MPEG-4
Part 2, which plays in VLC and the Films & TV app but not in a browser, and the pack
says so.
"""
import base64
import html
import io
import os
import re
import shutil
import time

import numpy as np
from PIL import Image

from engine.validation import ValidationError

try:
    import cv2
    HAS_CV2 = True
except ImportError:                         # pragma: no cover - opencv is a requirement
    HAS_CV2 = False

# Pictures: azimuth (degrees, 0 = front, turning to the model's right) and elevation.
VIEWS = (
    ("front", 0, 8), ("front-right", 45, 18), ("right", 90, 8), ("back-right", 135, 18),
    ("back", 180, 8), ("back-left", 225, 18), ("left", 270, 8), ("front-left", 315, 18),
    ("top", 0, 88),
)
PICTURE_SHAPES = {"landscape": (3840, 2160), "portrait": (2160, 2700)}       # 16:9 and 4:5
# The mesh itself, its triangles drawn as lines over a dark model on dark grey, from the
# front and the side: what a buyer of a game asset or a retopology job wants to see.
MESH_VIEWS = (("front", 0, 8), ("right", 90, 8))
MESH_BACKGROUND = "#2b2e33"
# Past this many triangles the lines are closer than a pixel even at 4K, the picture is
# a solid sheet, and the line copy alone would take hundreds of MB in the window.
MESH_MAX_FACES = 2_000_000
VIDEO_SHAPES = {"16x9": (1920, 1080), "9x16": (1080, 1920)}
FPS = 30
TURN_SECONDS = 8
ANIMATION_FPS = 15                           # GIF and WebP: every other frame
VIDEO_BITRATE = 8_000_000                    # H.264 from the view: crisp at 1080p, about 8 MB per turn
GIF_LONG_SIDE = 720
WEBP_LONG_SIDE = 1080
BACKGROUNDS = {"white": "#ffffff", "light": "#e9ebee", "dark": "#1d2024", "black": "#000000"}
MAX_PICTURE_BYTES = 80 * 1024 * 1024


class PackError(ValidationError):
    """Something the person can act on, in a sentence fit to show them (shown as it is)."""


def pack_name(name) -> str:
    """
    A name typed for the pack, ready to use, or "" when none was given.

    Someone may type it with an extension ("samurai.glb"), which would make every
    file "samurai.glb.stl"; that is taken off. Kept to a length Windows paths allow
    once the folder and file names are added to it.
    """
    text = str(name or "").strip()
    stem, ext = os.path.splitext(text)
    if ext.lower() in (".glb", ".gltf", ".obj", ".stl", ".3mf", ".fbx", ".ply", ".zip"):
        text = stem
    return safe_name(text)[:80].strip().rstrip(".") if text else ""


def safe_name(name: str) -> str:
    """A folder or file name Windows accepts, from whatever the model was called."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or "")).strip().rstrip(".")
    return cleaned[:80] or "model"


def decode_data_url(data) -> bytes:
    """The bytes inside a data: URL (or plain base64) as the view sends them."""
    if isinstance(data, (bytes, bytearray)):
        return bytes(data)
    text = str(data or "")
    if text.startswith("data:"):
        comma = text.find(",")
        if comma < 0:
            raise PackError("A picture arrived damaged. Try making the pack again.")
        text = text[comma + 1:]
    try:
        raw = base64.b64decode(text, validate=False)
    except Exception as exc:
        raise PackError("A picture arrived damaged. Try making the pack again.") from exc
    if not raw:
        raise PackError("A picture arrived empty. Try making the pack again.")
    if len(raw) > MAX_PICTURE_BYTES:
        raise PackError("A picture was far larger than expected and was not saved.")
    return raw


def _fit(size, long_side):
    w, h = size
    scale = long_side / float(max(w, h))
    return max(2, int(round(w * scale / 2)) * 2), max(2, int(round(h * scale / 2)) * 2)


class _Video:
    """
    One turntable shape being written, the MP4 in one of two ways:

    * encoded — the view's own H.264 encoder (WebCodecs) sends compressed frames at a
      sensible bitrate, and they are packed into an MP4 here at the end;
    * frames — the view sends pictures and Windows' encoder compresses them through
      OpenCV. Always available, but at about one bit per pixel the file is several
      times larger, so it is the fallback.

    Either way, small copies of every other frame are kept for the GIF and WebP.
    """

    def __init__(self, folder, key, size, fps, encoded=False):
        self.key, self.size, self.fps = key, tuple(size), int(fps)
        self.path = os.path.join(folder, f"turntable-{key}.mp4")
        self.codec = None
        self.writer = None
        self.frames = 0
        self.small = []                       # every other frame, at GIF/WebP size
        self.encoded = bool(encoded)
        self.samples, self.keys = [], []
        if self.encoded:
            self.codec = "H.264"
        elif HAS_CV2:
            for api, fourcc, codec in ((cv2.CAP_MSMF, "avc1", "H.264"), (cv2.CAP_FFMPEG, "mp4v", "MPEG-4")):
                try:
                    writer = cv2.VideoWriter(self.path, api, cv2.VideoWriter_fourcc(*fourcc), self.fps, self.size)
                except Exception:
                    writer = None
                if writer is not None and writer.isOpened():
                    self.writer, self.codec = writer, codec
                    break
                if writer is not None:
                    writer.release()

    def add(self, image: Image.Image):
        if image.size != self.size:
            image = image.resize(self.size, Image.LANCZOS)
        rgb = image.convert("RGB")
        if self.writer is not None:
            self.writer.write(cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR))
        if self.frames % max(1, round(self.fps / ANIMATION_FPS)) == 0:
            self.small.append(rgb.resize(_fit(self.size, WEBP_LONG_SIDE), Image.LANCZOS))
        self.frames += 1

    def add_encoded(self, data: bytes, keyframe: bool):
        if keyframe:
            self.keys.append(len(self.samples))
        self.samples.append(data)

    def add_small(self, image: Image.Image):
        self.small.append(image.convert("RGB").resize(_fit(self.size, WEBP_LONG_SIDE), Image.LANCZOS))

    def finish_encoded(self, avcc: bytes):
        from engine.mp4_mux import write_mp4
        try:
            write_mp4(self.path, self.size[0], self.size[1], self.fps, self.samples, self.keys, avcc)
        except ValueError as exc:
            raise PackError(f"The turntable video could not be written: {exc} Try making the pack again.") from exc
        self.frames = len(self.samples)
        self.range_fixed = False
        if self.small and self._looks_full_range():
            from engine.mp4_mux import avcc_with_full_range, samples_with_full_range
            try:
                write_mp4(self.path, self.size[0], self.size[1], self.fps,
                          samples_with_full_range(self.samples), self.keys, avcc_with_full_range(avcc))
                self.range_fixed = True
            except (ValueError, IndexError):
                # Could not read the stream's header: keep the file as the encoder made it.
                write_mp4(self.path, self.size[0], self.size[1], self.fps, self.samples, self.keys, avcc)

    def _looks_full_range(self) -> bool:
        """True when the encoder wrote 0-255 brightness without saying so.

        Decodes the first frame and compares it with the picture that was drawn. A
        player stretches what it thinks is 16-235 to 0-255, so an unlabelled
        full-range frame comes back brighter and harsher by exactly that stretch.
        """
        if not HAS_CV2:
            return False
        try:
            cap = cv2.VideoCapture(self.path)
            ok, frame = cap.read()
            cap.release()
        except Exception:
            return False
        if not ok or frame is None:
            return False
        ref = np.asarray(self.small[0], dtype=np.float32)
        got = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        got = cv2.resize(got, (ref.shape[1], ref.shape[0]), interpolation=cv2.INTER_AREA).astype(np.float32)
        stretched = np.clip((ref - 16.0) * 255.0 / 219.0, 0, 255)
        as_drawn = float(np.abs(got - ref).mean())
        as_stretched = float(np.abs(got - stretched).mean())
        return as_drawn > 3.0 and as_stretched < as_drawn * 0.5

    def close(self):
        if self.writer is not None:
            self.writer.release()
            self.writer = None


class PackWriter:
    """Writes one model pack into a new folder. Pictures and frames are handed in as they are drawn."""

    def __init__(self, parent: str, name: str, log=None):
        if not parent or not os.path.isdir(parent):
            raise PackError("The folder for the pack does not exist. Choose another folder.")
        self.log = log or (lambda message, level="info": None)
        self.name = safe_name(name)
        base = os.path.join(parent, f"{self.name} - model pack")
        root, n = base, 2
        while os.path.exists(root):
            root, n = f"{base} ({n})", n + 1
        try:
            os.makedirs(root)
        except OSError as exc:
            raise PackError(f"The pack folder could not be made in {parent}: {exc.strerror or exc}. "
                            "Choose a folder you can save into, such as Documents.") from exc
        self.root = root
        self.dirs = {}
        self.pictures = []                    # (shape, view, relative path)
        self.mesh_pictures = []               # the same, for the wireframe pictures
        self.models = []                      # (label, relative path, MB)
        self.videos = {}                      # key -> info
        self.web = None
        self.brand = {}                       # "background"/"logo" -> {"path": relative, "abs", ...}
        self._open = {}
        self.started = time.time()

    def use_brand(self, state: dict) -> dict:
        """
        Copy the person's background picture and logo (engine/pack_brand.state()) into
        the pack's brand/ folder, for its pages to show and for them to reuse.
        """
        self.brand = {}
        for kind in ("background", "logo"):
            entry = (state or {}).get(kind)
            if not entry or not os.path.isfile(entry.get("path", "")):
                continue
            target = os.path.join(self.folder("brand"), os.path.basename(entry["path"]))
            shutil.copyfile(entry["path"], target)
            self.brand[kind] = dict({k: v for k, v in entry.items() if k != "path"},
                                    path=self.rel(target), abs=target)
        return self.brand

    def _brand_data(self, kind: str) -> str:
        from engine.pack_brand import data_url
        return data_url(self.brand[kind]["abs"])

    def folder(self, *parts) -> str:
        path = os.path.join(self.root, *parts)
        os.makedirs(path, exist_ok=True)
        return path

    def rel(self, path: str) -> str:
        return os.path.relpath(path, self.root).replace(os.sep, "/")

    # ------------------------------------------------------------------ model files
    def note_model(self, label: str, path: str):
        if path and os.path.exists(path):
            self.models.append((label, self.rel(path), round(os.path.getsize(path) / 1048576.0, 2)))

    # ------------------------------------------------------------------ pictures
    def _save_picture(self, data, path: str) -> None:
        """
        Write a still as a PNG. The window's own PNG is compressed again on purpose:
        measured on real packs (2026-12-08), WebView2's files are 1.5 to 1.8 times the
        size of these, which costs more in a shared pack than the quarter of a second
        a picture this takes.
        """
        raw = decode_data_url(data)
        try:
            image = Image.open(io.BytesIO(raw))
            image.load()
        except Exception as exc:
            raise PackError("A picture arrived damaged. Try making the pack again.") from exc
        image.save(path, optimize=False, compress_level=6)

    def add_picture(self, shape: str, view: str, data) -> str:
        if shape not in PICTURE_SHAPES:
            raise PackError("Unknown picture shape.")
        index = next((i for i, v in enumerate(VIEWS, 1) if v[0] == view), len(self.pictures) + 1)
        folder = self.folder("pictures", f"{shape}-{'16x9' if shape == 'landscape' else '4x5'}")
        path = os.path.join(folder, f"{index:02d}-{safe_name(view)}.png")
        self._save_picture(data, path)
        self.pictures.append((shape, view, self.rel(path)))
        return path

    def add_mesh_picture(self, shape: str, view: str, data) -> str:
        """A wireframe picture: pictures/mesh-16x9/01-front.png and the like."""
        if shape not in PICTURE_SHAPES:
            raise PackError("Unknown picture shape.")
        names = [v[0] for v in MESH_VIEWS]
        if view not in names:
            raise PackError("Unknown mesh view.")
        folder = self.folder("pictures", f"mesh-{'16x9' if shape == 'landscape' else '4x5'}")
        path = os.path.join(folder, f"{names.index(view) + 1:02d}-{safe_name(view)}.png")
        self._save_picture(data, path)
        self.mesh_pictures.append((shape, view, self.rel(path)))
        return path

    # ------------------------------------------------------------------ turntable
    def begin_video(self, key: str, encoded: bool = False):
        if key not in VIDEO_SHAPES:
            raise PackError("Unknown video shape.")
        video = _Video(self.folder("turntable"), key, VIDEO_SHAPES[key], FPS, encoded=encoded)
        if video.writer is None and not video.encoded:
            self.log("No video encoder is available on this computer, so the turntable is saved as "
                     "animated GIF and WebP only.", "warn")
        self._open[key] = video
        return {"key": key, "width": video.size[0], "height": video.size[1], "fps": FPS,
                "frames": FPS * TURN_SECONDS, "codec": video.codec, "encoded": video.encoded,
                "bitrate": VIDEO_BITRATE, "animation_every": max(1, round(FPS / ANIMATION_FPS))}

    def _video(self, key):
        video = self._open.get(key)
        if video is None:
            raise PackError("The turntable was not started. Try making the pack again.")
        return video

    def add_encoded(self, key: str, chunks) -> int:
        """Compressed frames from the view's encoder: [{"data": base64, "key": bool}, ...] in order."""
        video = self._video(key)
        if not video.encoded:
            raise PackError("This turntable takes pictures, not encoded frames.")
        for chunk in chunks or ():
            video.add_encoded(decode_data_url(chunk.get("data")), bool(chunk.get("key")))
        return len(video.samples)

    def add_small_frame(self, key: str, data) -> int:
        """A small copy of a frame, for the GIF and WebP, when the MP4 is encoded in the view."""
        video = self._video(key)
        try:
            image = Image.open(io.BytesIO(decode_data_url(data)))
            image.load()
        except PackError:
            raise
        except Exception as exc:
            raise PackError("A turntable frame arrived damaged. Try making the pack again.") from exc
        video.add_small(image)
        return len(video.small)

    def add_frame(self, key: str, data):
        video = self._video(key)
        if video.encoded:
            raise PackError("This turntable takes encoded frames, not pictures.")
        try:
            image = Image.open(io.BytesIO(decode_data_url(data)))
            image.load()
        except PackError:
            raise
        except Exception as exc:
            raise PackError("A turntable frame arrived damaged. Try making the pack again.") from exc
        video.add(image)
        return video.frames

    def end_video(self, key: str, animations: bool = True, avcc=None) -> dict:
        video = self._open.pop(key, None)
        if video is None:
            raise PackError("The turntable was not started. Try making the pack again.")
        video.close()
        if video.encoded:
            video.finish_encoded(decode_data_url(avcc) if avcc else b"")
            if video.range_fixed:
                self.log(f"Turntable {key}: the video encoder used full brightness range without marking it; "
                         "marked it so players show the true colours.")
        info = {"key": key, "frames": video.frames, "codec": video.codec, "files": []}
        if video.codec and os.path.exists(video.path) and video.frames:
            info["files"].append(("MP4", self.rel(video.path)))
            if video.codec != "H.264":
                self.log("Windows' H.264 encoder is not available, so the MP4 uses MPEG-4 Part 2: it plays in "
                         "VLC and Films & TV but not in a web browser. For a browser, use the WebP or GIF, or "
                         "install the Media Feature Pack from Windows Settings > Apps > Optional features.", "warn")
        if animations and video.small:
            duration = int(round(1000.0 / ANIMATION_FPS))
            webp = os.path.join(self.folder("turntable"), f"turntable-{key}.webp")
            video.small[0].save(webp, save_all=True, append_images=video.small[1:], duration=duration,
                                loop=0, quality=80, method=4)
            info["files"].append(("WebP", self.rel(webp)))
            gif = os.path.join(self.folder("turntable"), f"turntable-{key}.gif")
            self._write_gif(gif, video.small, duration, video.size)
            info["files"].append(("GIF", self.rel(gif)))
        self.videos[key] = info
        return info

    @staticmethod
    def _write_gif(path, frames, duration, size):
        """One palette for the whole turn, so the colours do not flicker from frame to frame."""
        small = [f.resize(_fit(size, GIF_LONG_SIDE), Image.LANCZOS) for f in frames]
        sample = small[:: max(1, len(small) // 8)][:8]
        w, h = small[0].size
        board = Image.new("RGB", (w, h * len(sample)))
        for i, f in enumerate(sample):
            board.paste(f, (0, h * i))
        palette = board.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
        coded = [f.quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG) for f in small]
        coded[0].save(path, save_all=True, append_images=coded[1:], duration=duration, loop=0,
                      optimize=False, disposal=1)

    # ------------------------------------------------------------------ web preview
    def note_web(self, glb_path: str, faces: int):
        if not glb_path or not os.path.exists(glb_path):
            return None
        page = os.path.join(os.path.dirname(glb_path), "preview-3d.html")
        with open(glb_path, "rb") as fh:
            inline = base64.b64encode(fh.read()).decode("ascii")
        title = html.escape(self.name)
        # The page carries the model inside it, so it works by double-clicking: a
        # browser will not let a page opened from disk load a file beside it.
        style, extra = self._preview_brand()
        with open(page, "w", encoding="utf-8", newline="\n") as out:
            out.write(_PREVIEW_PAGE.replace("{title}", title).replace("{brand_css}", style)
                      .replace("{brand_html}", extra)
                      .replace("{src}", "data:model/gltf-binary;base64," + inline))
        self.web = {"glb": self.rel(glb_path), "page": self.rel(page), "faces": int(faces),
                    "mb": round(os.path.getsize(glb_path) / 1048576.0, 2)}
        return self.web

    def _preview_brand(self) -> tuple:
        """CSS and HTML that put the background behind the 3D preview and the logo in its corner."""
        css, extra = [], []
        if "background" in self.brand:
            # Inside the page, like the model, so it still works when double-clicked.
            css.append(f"html,body{{background:#f6f7f9 url('{self._brand_data('background')}') center/cover no-repeat}}")
        logo = self.brand.get("logo")
        if logo:
            from engine import pack_brand as PB
            corner = logo.get("corner") if logo.get("corner") in PB.CORNERS else PB.DEFAULT_CORNER
            vertical, horizontal = corner.split("-")
            side = f"calc({float(logo.get('size', PB.DEFAULT_SIZE)) * 100:.1f} * min(1vw, 1vh))"
            along = "width" if int(logo.get("width", 1)) >= int(logo.get("height", 1)) else "height"
            gap = f"calc({PB.MARGIN * 100:.1f} * min(1vw, 1vh))"
            css.append(f".brandlogo{{position:fixed;{vertical}:{gap};{horizontal}:{gap};{along}:{side};"
                       f"opacity:{float(logo.get('opacity', PB.DEFAULT_OPACITY)):.2f};pointer-events:none}}")
            if corner == "bottom-left":
                css.append("p{left:auto;right:12px}")
            extra.append(f"<img class='brandlogo' src='{self._brand_data('logo')}' alt=''>")
        return "\n".join(css), "\n".join(extra)

    # ------------------------------------------------------------------ finishing
    def finish(self, facts: dict | None = None, make_zip: bool = False) -> dict:
        for key in list(self._open):
            self._open.pop(key).close()
        facts = dict(facts or {})
        with open(os.path.join(self.root, "index.html"), "w", encoding="utf-8", newline="\n") as out:
            out.write(self._index(facts))
        with open(os.path.join(self.root, "README.txt"), "w", encoding="utf-8", newline="\r\n") as out:
            out.write(self._readme(facts))
        result = {"folder": self.root, "pictures": len(self.pictures), "mesh_pictures": len(self.mesh_pictures),
                  "models": len(self.models),
                  "videos": {k: v["files"] for k, v in self.videos.items()}, "web": self.web,
                  "seconds": round(time.time() - self.started, 1)}
        if make_zip:
            from engine import watch
            watch.note_written(self.root + ".zip")   # a watched folder does not open it as new
            archive = shutil.make_archive(self.root, "zip", root_dir=os.path.dirname(self.root),
                                          base_dir=os.path.basename(self.root))
            result["zip"] = archive
            result["zip_mb"] = round(os.path.getsize(archive) / 1048576.0, 1)
        total = 0
        for folder, _, files in os.walk(self.root):
            total += sum(os.path.getsize(os.path.join(folder, f)) for f in files)
        result["size_mb"] = round(total / 1048576.0, 1)
        return result

    def abandon(self):
        """Take away a pack that was cancelled or failed half way. Only ever its own new folder."""
        for key in list(self._open):
            self._open.pop(key).close()
        # This folder was made new by this pack (the constructor never reuses one), so
        # everything in it is ours to take away.
        if self.root and os.path.isdir(self.root) and \
                os.path.basename(self.root).startswith(f"{self.name} - model pack"):
            shutil.rmtree(self.root, ignore_errors=True)
        self.root = None

    def _index(self, facts) -> str:
        e = html.escape
        name = e(self.name)
        head = f"<h1>{name}</h1>"
        if facts.get("summary"):
            head += f"<p class='facts'>{e(facts['summary'])}</p>"
        if "logo" in self.brand:
            head = f"<img class='logo' src='{e(self.brand['logo']['path'])}' alt=''><div>{head}</div>"
        back = (f" style=\"background-image:url('{e(self.brand['background']['path'])}')\""
                if "background" in self.brand else "")
        parts = [f"<header class='{'hero' if back else 'plain'}'{back}><div class='card'>{head}</div></header>"]
        for key, info in self.videos.items():
            files = dict(info["files"])
            parts.append(f"<h2>Turntable {e(key.replace('x', ':'))}</h2><div class='row'>")
            if "MP4" in files:
                parts.append(f"<video src='{e(files['MP4'])}' autoplay muted loop playsinline controls></video>")
            if "WebP" in files:
                parts.append(f"<img src='{e(files['WebP'])}' alt='{name} turning'>")
            parts.append("</div><p class='files'>" + " · ".join(
                f"<a href='{e(p)}'>{e(label)}</a>" for label, p in info["files"]) + "</p>")
            if "MP4" in files:
                snippet = (f'<video src="{files["MP4"]}" autoplay muted loop playsinline '
                           f'style="max-width:100%"></video>')
                parts.append(f"<p class='hint'>On a web page:</p><pre>{e(snippet)}</pre>")
        for shape in PICTURE_SHAPES:
            shots = [p for s, _, p in self.pictures if s == shape]
            if shots:
                parts.append(f"<h2>Pictures, {e(shape)}</h2><div class='grid'>" + "".join(
                    f"<a href='{e(p)}'><img src='{e(p)}' alt='{name}' loading='lazy'></a>" for p in shots) + "</div>")
        if self.mesh_pictures:
            parts.append("<h2>The mesh, front and side</h2><div class='grid mesh'>" + "".join(
                f"<a href='{e(p)}'><img src='{e(p)}' alt='{name}, its mesh from the {e(v)}' loading='lazy'></a>"
                for _, v, p in self.mesh_pictures) + "</div>")
        if self.web:
            snippet = ('<script type="module" src="https://ajax.googleapis.com/ajax/libs/model-viewer/4.0.0/'
                       'model-viewer.min.js"></script>\n'
                       f'<model-viewer src="{self.web["glb"].split("/")[-1]}" camera-controls auto-rotate '
                       'shadow-intensity="1" style="width:100%;height:480px"></model-viewer>')
            parts.append(f"<h2>3D preview for websites</h2><p><a href='{e(self.web['page'])}'>Open the 3D preview</a> "
                         f"({self.web['faces']:,} triangles, {self.web['mb']} MB). Upload "
                         f"<code>{e(self.web['glb'].split('/')[-1])}</code> next to your page and add:</p>"
                         f"<pre>{e(snippet)}</pre>")
        if self.models:
            parts.append("<h2>Model files</h2><ul>" + "".join(
                f"<li><a href='{e(p)}'>{e(label)}</a> <span class='mb'>{mb} MB</span></li>"
                for label, p, mb in self.models) + "</ul>")
        parts.append(f"<p class='made'>Made with Meshwright on {time.strftime('%d %B %Y')}.</p>")
        return _INDEX_PAGE.replace("{title}", name).replace("{body}", "\n".join(parts))

    def _readme(self, facts) -> str:
        lines = [f"{self.name} - model pack", "=" * (len(self.name) + 13), ""]
        if facts.get("summary"):
            lines += [facts["summary"], ""]
        lines += ["Open index.html to see everything at once.", ""]
        if self.models:
            lines.append("model/")
            notes = {"GLB": "textured; for web viewers, Windows 3D Viewer, Blender, game engines",
                     "OBJ": "textured (MTL and PNG beside it); for modelling programs",
                     "3MF": "for slicers: Bambu Studio, Orca Slicer, PrusaSlicer, Cura",
                     "STL": "shape only; every slicer reads it"}
            for label, path, mb in self.models:
                lines.append(f"  {path.split('/')[-1]}  ({mb} MB) - {notes.get(label.split()[0], label)}")
            lines.append("")
        if self.pictures:
            lines += ["pictures/", "  landscape-16x9: 3840 x 2160, for web pages, YouTube and slides",
                      "  portrait-4x5:   2160 x 2700, for Instagram, shops and phone screens",
                      "  The background is transparent unless a colour or a picture was chosen.", ""]
        if self.mesh_pictures:
            lines += ["pictures/mesh-16x9, pictures/mesh-4x5/",
                      "  The mesh itself, its triangles as lines on dark grey, from the front and the side:",
                      "  to show the topology to a buyer, a client or a game engine user.", ""]
        if self.videos:
            lines += ["turntable/", "  MP4: a full turn, for YouTube, Instagram, TikTok and web pages",
                      "  WebP: the same turn as a small animated picture, for web pages",
                      "  GIF: the same again, for anywhere that takes only GIF (forums, email)", ""]
        if self.web:
            lines += ["web/", f"  {self.web['glb'].split('/')[-1]}: a light copy ({self.web['faces']:,} triangles) "
                      "for 3D viewers on web pages", "  preview-3d.html: double-click to turn it round in a browser", ""]
        if self.brand:
            lines.append("brand/")
            if "background" in self.brand:
                lines.append("  background.jpg: the background picture behind the model")
            if "logo" in self.brand:
                lines.append("  logo.png: the logo in the corner of the pictures and videos")
            lines.append("")
        return "\n".join(lines) + "\n"


_INDEX_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} - model pack</title>
<style>
body{font:15px/1.5 system-ui,Segoe UI,sans-serif;margin:0 auto;max-width:1200px;padding:24px;color:#1d2024;background:#f6f7f9}
h1{margin:0 0 4px}h2{margin:32px 0 10px;font-size:18px}.facts,.made,.hint,.mb{color:#5b6470}
.row{display:flex;gap:16px;flex-wrap:wrap;align-items:flex-start}.row video,.row img{max-width:100%;max-height:420px;border-radius:8px;background:#fff}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px}
.grid img{width:100%;border-radius:6px;background:repeating-conic-gradient(#e4e6ea 0 25%,#fff 0 50%) 0 0/20px 20px}
.grid.mesh{grid-template-columns:repeat(auto-fill,minmax(320px,1fr))}.grid.mesh img{background:#2b2e33}
pre{background:#1d2024;color:#e6e8eb;padding:12px;border-radius:6px;overflow:auto;font-size:13px}
a{color:#2563eb}
header.hero{background:#1d2024 center/cover no-repeat;border-radius:10px;padding:56px 24px}
header .card{display:flex;gap:16px;align-items:center}header.hero .card{display:inline-flex;background:rgba(255,255,255,.88);border-radius:8px;padding:12px 18px}
header .logo{max-height:64px;max-width:200px}
</style></head><body>
{body}
</body></html>
"""

_PREVIEW_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} - 3D preview</title>
<script type="module" src="https://ajax.googleapis.com/ajax/libs/model-viewer/4.0.0/model-viewer.min.js"></script>
<style>html,body{margin:0;height:100%;background:#f6f7f9;font:14px system-ui,Segoe UI,sans-serif}
model-viewer{width:100%;height:100%}p{position:fixed;bottom:8px;left:12px;color:#5b6470;margin:0}
{brand_css}</style>
</head><body>
<model-viewer src="{src}" camera-controls auto-rotate shadow-intensity="1" exposure="1" alt="{title}"></model-viewer>
{brand_html}
<p>Drag to turn, scroll to zoom. Needs an internet connection the first time, for the viewer itself.</p>
</body></html>
"""
