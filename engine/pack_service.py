"""
The model pack, as the interface drives it.

`pack_start` writes the model files and the light web copy and opens the pack folder;
the interface then draws the pictures and the turntable in its own 3D view and hands
each one over (`pack_picture`, `pack_video_begin` / `pack_frame` / `pack_video_end`);
`pack_finish` writes the overview page and, if asked, the zip. `pack_cancel` takes the
half-made folder away again.
"""
import io
import os

import numpy as np
import trimesh
from PIL import Image

from engine import colour_words as CW
from engine import filament_colours as FC
from engine import i18n
from engine import model_pack as MP
from engine import pack_brand as PB
from engine import validation as V
from engine.mesh_exporter import export_to_format
from engine.mesh_reducer import reduce_mesh
from engine.texture import unwrap_corner_uv

WEB_FACES = 60_000          # a 3D preview a phone opens in a moment
WEB_TEXTURE = 2048
MODEL_FORMATS = (("glb", "GLB (textured)"), ("obj", "OBJ (textured)"), ("3mf", "3MF"), ("stl", "STL"))


class PackServiceMixin:
    _pack = None

    def _pack_writer(self):
        if self._pack is None:
            raise MP.PackError(i18n.t("engine.pack_service.none_running"))
        return self._pack

    def pack_start(self, folder: str, models=True, web=True, name: str = "",
                   background_picture=True) -> dict:
        """
        Open a new pack folder inside `folder` and write the model files into it.

        `name` is what the pack and every file in it are called. Empty: the model's
        own file name, which from an AI generator is often something like
        "tripo_3a5f-44c1-9e0d", so the person can give it a real one instead.
        `background_picture` False leaves the remembered background picture out of
        this pack (a plain colour was chosen for it); the logo still goes in.
        """
        with self.lock:
            st = self._require()
            if self._pack is not None:
                self._pack.abandon()
                self._pack = None
            base = MP.pack_name(name) or (
                os.path.splitext(os.path.basename(self.file_path))[0] if self.file_path else "model")
            writer = MP.PackWriter(str(folder or ""), base, log=self.log)
            try:
                brand = PB.state()
                if not V.boolean(background_picture, True):
                    brand["background"] = None
                writer.use_brand(brand)
                if V.boolean(models, True):
                    model_dir = writer.folder("model")
                    # The copies inside the pack are part of the pack, not four separate
                    # saves: listing each in the Open dialog's history would bury the
                    # models the person actually saved.
                    remembering, self.remember_saves = self.remember_saves, False
                    try:
                        for fmt, label in MODEL_FORMATS:
                            if fmt == "obj":
                                target = os.path.join(writer.folder("model", "obj"), f"{writer.name}.obj")
                            else:
                                target = os.path.join(model_dir, f"{writer.name}.{fmt}")
                            self.export_model(target, fmt)
                            writer.note_model(label, target)
                    finally:
                        self.remember_saves = remembering
                if V.boolean(web, True):
                    path = os.path.join(writer.folder("web"), f"{writer.name}-preview.glb")
                    faces = self._web_preview(st, path)
                    writer.note_web(path, faces)
            except Exception:
                writer.abandon()
                raise
            self._pack = writer
            ext = np.asarray(st.mesh.extents, dtype=np.float64)
            self._pack_summary = (f"{ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm, "
                                  f"{len(st.mesh.faces):,} triangles"
                                  + (", textured" if self.materials.has_textures() and st.uv is not None else ""))
            self.log(i18n.t("engine.pack_service.started", folder=writer.root), "ok")
            return {"success": True, "pack": {
                "folder": writer.root,
                "views": [{"name": n, "azimuth": a, "elevation": e} for n, a, e in MP.VIEWS],
                "mesh": {"views": [{"name": n, "azimuth": a, "elevation": e} for n, a, e in MP.MESH_VIEWS],
                         "background": MP.MESH_BACKGROUND, "max_faces": MP.MESH_MAX_FACES},
                "pictures": {k: {"width": w, "height": h} for k, (w, h) in MP.PICTURE_SHAPES.items()},
                "videos": {k: {"width": w, "height": h} for k, (w, h) in MP.VIDEO_SHAPES.items()},
                "fps": MP.FPS, "frames": MP.FPS * MP.TURN_SECONDS, "bitrate": MP.VIDEO_BITRATE,
                "backgrounds": MP.BACKGROUNDS,
                "brand": {kind: {k: v for k, v in entry.items() if k != "abs"}
                          for kind, entry in writer.brand.items()},
                "models": [{"label": label, "path": p, "mb": mb} for label, p, mb in writer.models],
                "web": writer.web,
            }}

    # ------------------------------------------------------------------ background and logo
    def pack_brand(self, images=False) -> dict:
        """
        The background picture and logo every model pack uses until they are changed:
        {"background": {name, width, height, path} or None, "logo": {..., corner, size,
        opacity} or None}. `images` adds each as a data: URL, for drawing.
        """
        found = PB.state()
        if V.boolean(images, False):
            for kind in ("background", "logo"):
                if found[kind]:
                    found[kind]["data"] = PB.data_url(found[kind]["path"])
        return {"success": True, "brand": found}

    def _brand_result(self, call, *args, done: str = "") -> dict:
        try:
            found = call(*args)
        except PB.BrandError as why:
            from engine.service import ServiceError
            raise ServiceError(str(why))
        except OSError as why:
            from engine.service import ServiceError
            raise ServiceError(i18n.t("engine.pack_service.brand_not_saved", error=why.strerror or why))
        if done:
            self.log(done, "ok")
        return {"success": True, "brand": found}

    def set_pack_background(self, source) -> dict:
        """Use a picture (a file path or data: URL) behind the model in every pack, until changed."""
        return self._brand_result(PB.set_background, source,
                                  done=i18n.t("engine.pack_service.background_set"))

    def set_pack_logo(self, source="", corner="", size=0, opacity=0) -> dict:
        """
        Put a logo (a file path or data: URL) in a corner of every pack picture and video,
        until changed. With no `source`, moves or resizes the logo already set. `corner`
        is top-left, top-right, bottom-left or bottom-right; `size` is its longer side
        as a share of the picture's shorter side (0.04 to 0.35, 0.12 by default);
        `opacity` 0.1 to 1 (0.6 by default, a watermark).
        """
        # Moving or resizing the logo is a slider being dragged: only a new picture is news.
        return self._brand_result(PB.set_logo, source, corner, size, opacity,
                                  done=i18n.t("engine.pack_service.logo_set") if source else "")

    def clear_pack_brand(self, what="both") -> dict:
        """Stop using the background picture, the logo, or both."""
        kind = str(what or "both").strip().lower()
        # PB.clear refuses anything but these three before the words are used.
        done = i18n.t(f"engine.pack_service.removed_{kind}") if kind in ("background", "logo", "both") else ""
        return self._brand_result(PB.clear, what, done=done)

    def _web_preview(self, st, path: str) -> int:
        """A light copy for 3D viewers on web pages: few triangles, a small JPEG texture."""
        mesh = st.mesh
        reduced = mesh
        if len(mesh.faces) > WEB_FACES:
            with self._job("simplify", i18n.t("engine.pack_service.job_light", faces=CW.num(WEB_FACES, ","))):
                reduced, _ = reduce_mesh(mesh, target_faces=WEB_FACES)
        uv, material = None, None
        if st.uv is not None and self.materials.albedo is not None:      # a normal map alone colours nothing
            if reduced is mesh:
                uv, maps = st.uv, self.materials.maps
            else:
                from engine.texture import rebake as RB
                with self._job("rebake", i18n.t("engine.pack_service.job_paint"), faces=len(reduced.faces)):
                    uv, _ = unwrap_corner_uv(reduced)
                    # The web copy carries the colour map alone, so no normal map is made for it.
                    maps, _ = RB.bake(mesh, st.uv, self.materials.maps, reduced, uv, size=WEB_TEXTURE,
                                      shape=False)
            albedo = maps.get("albedo")
            if albedo is not None:
                if max(albedo.size) > WEB_TEXTURE:
                    albedo = albedo.resize((WEB_TEXTURE, WEB_TEXTURE), Image.LANCZOS)
                buf = io.BytesIO()
                albedo.convert("RGB").save(buf, format="JPEG", quality=85)
                buf.seek(0)
                jpeg = Image.open(buf)
                jpeg.load()                     # keeps format "JPEG", so the GLB carries it as JPEG
                material = trimesh.visual.material.PBRMaterial(
                    baseColorTexture=jpeg, metallicFactor=0.0, roughnessFactor=0.75)
        else:
            colours = self._shown_colours(st)
            if colours is not None and len(colours) == len(mesh.faces):
                carried = FC.carry(mesh, colours, reduced)
                if carried is not None:
                    reduced = reduced.copy()
                    rgba = np.c_[np.asarray(carried, np.uint8)[:, :3], np.full(len(carried), 255, np.uint8)]
                    reduced.visual = trimesh.visual.ColorVisuals(reduced, face_colors=rgba)
        export_to_format(reduced, path, "glb", corner_uv=uv, material=material)
        return len(reduced.faces)

    def pack_picture(self, shape: str, view: str, data) -> dict:
        path = self._pack_writer().add_picture(str(shape), str(view), data)
        return {"success": True, "path": path}

    def pack_mesh_picture(self, shape: str, view: str, data) -> dict:
        path = self._pack_writer().add_mesh_picture(str(shape), str(view), data)
        return {"success": True, "path": path}

    def pack_video_begin(self, key: str, encoded=False) -> dict:
        return {"success": True, "video": self._pack_writer().begin_video(str(key), V.boolean(encoded, False))}

    def pack_frame(self, key: str, data) -> dict:
        return {"success": True, "frames": self._pack_writer().add_frame(str(key), data)}

    def pack_chunks(self, key: str, chunks) -> dict:
        if not isinstance(chunks, (list, tuple)):
            raise MP.PackError(i18n.t("engine.pack_service.frames_damaged"))
        return {"success": True, "frames": self._pack_writer().add_encoded(str(key), chunks)}

    def pack_small_frame(self, key: str, data) -> dict:
        return {"success": True, "frames": self._pack_writer().add_small_frame(str(key), data)}

    def pack_video_end(self, key: str, animations=True, avcc=None) -> dict:
        info = self._pack_writer().end_video(str(key), V.boolean(animations, True), avcc)
        return {"success": True, "video": {"key": info["key"], "frames": info["frames"], "codec": info["codec"],
                                           "files": [f for _, f in info["files"]]}}

    def pack_finish(self, make_zip=False) -> dict:
        writer = self._pack_writer()
        with self._job("export", i18n.t("engine.pack_service.job_finish"), faces=0):
            result = writer.finish({"summary": getattr(self, "_pack_summary", "")}, V.boolean(make_zip, False))
        self._pack = None
        self.log(i18n.t("engine.pack_service.saved", folder=result['folder'], size=CW.num(result['size_mb'])), "ok")
        if result.get("zip"):
            self.log(i18n.t("engine.pack_service.zipped", path=result['zip'], size=CW.num(result['zip_mb'])), "ok")
        return {"success": True, "result": result}

    def pack_cancel(self) -> dict:
        if self._pack is not None:
            self._pack.abandon()
            self._pack = None
            self.log(i18n.t("engine.pack_service.cancelled"), "info")
        return {"success": True}
