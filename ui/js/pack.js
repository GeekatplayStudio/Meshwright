/* Meshwright — model pack — Geekatplay Studio

   One button that turns a finished model into everything a website or shop page needs:
   the model files, pictures from every side and a turntable, in one new folder.

   The engine writes the files; this draws the pictures and the turntable in the
   viewport, at full size, and hands each one over as it is drawn. The turntable's MP4
   is encoded here by the browser's own H.264 encoder (WebCodecs), which takes a
   bitrate, so a turn is a few megabytes rather than the sixty Windows' encoder makes
   of it through OpenCV. Where WebCodecs cannot do H.264, plain frames are sent and
   the engine encodes them instead.

   Background and logo: the person's own background picture (instead of a colour) and
   a small logo in a corner, like a watermark, on every picture and video frame. The
   engine keeps both until they are replaced (engine/pack_brand.py); this card shows
   them, saves changes at once, and draws them in. The part without a page — where the
   logo goes, how the picture is cropped, what is remembered — is `logic`, tested in
   tests/test_pack_brand_logic.cjs. */
(function () {
    'use strict';

    /* ---------------------------------------------------------------- the logic */
    const CORNERS = ['top-left', 'top-right', 'bottom-left', 'bottom-right'];
    const COLOURS = { white: '#ffffff', light: '#e9ebee', dark: '#1d2024', black: '#000000' };  // engine BACKGROUNDS
    const CORNER_WORDS = { 'top-left': 'Top left', 'top-right': 'Top right', 'bottom-left': 'Bottom left', 'bottom-right': 'Bottom right' };
    // The same words in the language in use (the corner buttons' own ids).
    const CORNER_IDS = { 'top-left': 'pack.tl', 'top-right': 'pack.tr', 'bottom-left': 'pack.bl', 'bottom-right': 'pack.br' };
    const L = () => window.meshwrightI18n;
    const t = (key, params) => L().t(key, params);
    // A number as String() writes it, with the language's decimal mark (0.4, or 0,4 in Russian).
    const dec = n => { const s = String(n); return L().language() === 'en' ? s : s.replace('.', L().number(0.5, 1).replace(/[05]/g, '')); };

    const logic = {
        CORNERS, COLOURS, CORNER_WORDS,
        DEFAULT_CORNER: 'bottom-right', DEFAULT_SIZE: 0.12, DEFAULT_OPACITY: 0.6,
        SIZE_RANGE: [0.04, 0.35], OPACITY_RANGE: [0.1, 1], MARGIN: 0.03,
        DEFAULT_BACKGROUND: 'light',

        /* Python's round(): halves go to the even neighbour (2.5 -> 2, 3.5 -> 4), so the
           logo lands on the same pixel the engine would put it on. */
        pyRound(x) {
            const f = Math.floor(x), d = x - f;
            if (d > 0.5) return f + 1;
            if (d < 0.5) return f;
            return f % 2 === 0 ? f : f + 1;
        },

        corner(value) {
            const c = String(value == null ? '' : value).trim().toLowerCase().replace(/[ _]/g, '-');
            return CORNERS.includes(c) ? c : logic.DEFAULT_CORNER;
        },

        /* A number inside `range`; anything unreadable is `fallback`. */
        within(value, range, fallback) {
            const n = Number(value);
            if (value === null || value === '' || !Number.isFinite(n) || n === 0) return fallback;
            return Math.min(range[1], Math.max(range[0], n));
        },

        /* Where the logo goes on a width x height picture: {x, y, w, h} in pixels. The
           same sums, in the same order, as placement() in engine/pack_brand.py. */
        placement(width, height, logoW, logoH, corner, size) {
            const short = Math.min(width, height);
            const scale = size * short / Math.max(logoW, logoH, 1);
            const w = Math.max(1, logic.pyRound(logoW * scale)), h = Math.max(1, logic.pyRound(logoH * scale));
            const gap = logic.pyRound(logic.MARGIN * short);
            const at = logic.corner(corner);
            const x = at.endsWith('left') ? gap : width - w - gap;
            const y = at.startsWith('top') ? gap : height - h - gap;
            return { x, y, w, h };
        },

        /* The part of a srcW x srcH picture that fills a dstW x dstH frame with nothing
           squashed: as much as fits, from the middle. */
        cover(srcW, srcH, dstW, dstH) {
            if (!(srcW > 0 && srcH > 0 && dstW > 0 && dstH > 0)) return { sx: 0, sy: 0, sw: srcW || 0, sh: srcH || 0 };
            const scale = Math.max(dstW / srcW, dstH / srcH);
            const sw = Math.min(srcW, dstW / scale), sh = Math.min(srcH, dstH / scale);
            return { sx: (srcW - sw) / 2, sy: (srcH - sh) / 2, sw, sh };
        },

        /* The logo's place, size and strength as the card shows them. */
        cleanLogo(logo) {
            const l = logo || {};
            return {
                corner: logic.corner(l.corner),
                size: logic.within(l.size, logic.SIZE_RANGE, logic.DEFAULT_SIZE),
                opacity: logic.within(l.opacity, logic.OPACITY_RANGE, logic.DEFAULT_OPACITY),
            };
        },

        /* What the card remembers between runs (localStorage); the pictures themselves
           are kept by the engine. */
        readChoices(saved) {
            const s = saved && typeof saved === 'object' ? saved : {};
            const known = [...Object.keys(COLOURS), 'picture'];
            return {
                background: known.includes(s.background) ? s.background : logic.DEFAULT_BACKGROUND,
                transparent: typeof s.transparent === 'boolean' ? s.transparent : true,
            };
        },

        /* The background to show: "picture" only while there is one to show. */
        background(choice, hasPicture) {
            if (choice === 'picture') return hasPicture ? 'picture' : logic.DEFAULT_BACKGROUND;
            return Object.prototype.hasOwnProperty.call(COLOURS, choice) ? choice : logic.DEFAULT_BACKGROUND;
        },

        /* What is drawn where: behind the pictures ("none" when they are see-through),
           behind the turntable, and whether the logo goes on top. */
        plan(choice, transparent, brand) {
            const b = brand || {};
            const behind = choice === 'picture' && b.background ? 'picture' : 'colour';
            return { pictures: transparent ? 'none' : behind, video: behind, logo: !!b.logo };
        },

        percent(v) { return L().percent(Math.round(Number(v) * 100), 0); },

        /* "Bottom right", in the language in use. */
        cornerWords(corner) { return t(CORNER_IDS[logic.corner(corner)]); },

        /* The line under the preview, so nobody is surprised by the files. */
        previewNote(choice, transparent, pictures, brand) {
            const b = brand || {};
            const lines = [];
            if (choice === 'picture' && !b.background) lines.push(t('pack.note.choose_picture'));
            if (transparent && pictures) {
                lines.push(b.logo ? t('pack.note.see_through_logo') : t('pack.note.see_through'));
            }
            return lines.join(' ');
        },
    };

    if (typeof document === 'undefined') {           // loaded by the Node tests: the logic only
        window.meshwrightPack = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => window.pywebview && window.pywebview.api;
    const app = () => window.meshwright || {};
    const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const breathe = () => new Promise(r => setTimeout(r, 0));

    const VIDEO_ELEVATION = 12;
    const ANIMATION_LONG_SIDE = 1080;
    let busy = false, cancelled = false;

    class Cancelled extends Error {}

    function status(html, kind) {
        const box = $('packStatus');
        box.className = `pack-status${kind ? ` ${kind}` : ''}`;
        box.innerHTML = html;
    }

    function cover(text) {
        let el = $('packCover');
        if (text == null) { if (el) el.remove(); return; }
        if (!el) {
            el = document.createElement('div');
            el.id = 'packCover';
            el.className = 'pack-cover';
            const host = $('webgl');
            (host && host.parentElement ? host.parentElement : document.body).appendChild(el);
        }
        el.textContent = text;
    }

    function base64(bytes) {
        let s = '';
        for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
        return btoa(s);
    }

    async function call(name, ...args) {
        const res = await api()[name](...args);
        if (!res || !res.success) throw new Error((res && res.error) || t('pack.error.write'));
        return res;
    }

    /* An H.264 setup the browser can encode at this size, or null. */
    async function h264(width, height, bitrate, fps) {
        if (typeof VideoEncoder === 'undefined' || typeof VideoFrame === 'undefined') return null;
        for (const codec of ['avc1.640028', 'avc1.4d0028', 'avc1.42e028']) {
            const config = { codec, width, height, bitrate, framerate: fps, avc: { format: 'avc' } };
            try {
                const s = await VideoEncoder.isConfigSupported(config);
                if (s && s.supported) return config;
            } catch { /* try the next profile */ }
        }
        return null;
    }

    function chosen() {
        return {
            models: $('chkPackModels').checked, pictures: $('chkPackPictures').checked,
            video: $('chkPackVideo').checked, web: $('chkPackWeb').checked,
            background: $('selPackBg').value, transparent: $('chkPackTransparent').checked,
            zip: $('chkPackZip').checked,
        };
    }

    /* ---------------------------------------------------------------- background and logo, drawn */

    async function decode(url, what) {
        const img = new Image();
        img.src = url;
        try {
            await img.decode();
        } catch {
            throw new Error(t(what === 'logo' ? 'pack.error.read_logo' : 'pack.error.read_background'));
        }
        return img;
    }

    /* The background picture and the logo as the engine has them now, decoded before
       the first frame is drawn: once per pack, never per frame. */
    async function loadBrand() {
        const res = await api().pack_brand(true);
        if (!res || !res.success) throw new Error((res && res.error) || t('pack.error.brand'));
        const info = res.brand || {};
        const out = { info, background: null, logo: null, place: logic.cleanLogo(info.logo) };
        if (info.background && info.background.data) out.background = await decode(info.background.data, 'background');
        if (info.logo && info.logo.data) out.logo = await decode(info.logo.data, 'logo');
        return out;
    }

    /* Draws them in: the background cropped to each frame size (once per size), and the
       logo on top at the engine's own placement. */
    function painter(brand) {
        const backdrops = new Map();
        const logos = new Map();
        return {
            backdrop(width, height) {
                const img = brand.background;
                if (!img) return null;
                const key = `${width}x${height}`;
                if (!backdrops.has(key)) {
                    const canvas = document.createElement('canvas');
                    canvas.width = width; canvas.height = height;
                    const ctx = canvas.getContext('2d', { alpha: false });
                    ctx.imageSmoothingQuality = 'high';
                    const r = logic.cover(img.naturalWidth, img.naturalHeight, width, height);
                    ctx.drawImage(img, r.sx, r.sy, r.sw, r.sh, 0, 0, width, height);
                    backdrops.set(key, canvas);
                }
                return backdrops.get(key);
            },
            logo(ctx, width, height) {
                const img = brand.logo;
                if (!img) return;
                const info = brand.info.logo || {};
                const p = logic.placement(width, height, info.width || img.naturalWidth, info.height || img.naturalHeight,
                    brand.place.corner, brand.place.size);
                // Scaled once per size (a turntable is 240 frames of one size), then copied.
                const key = `${p.w}x${p.h}`;
                if (!logos.has(key)) {
                    const canvas = document.createElement('canvas');
                    canvas.width = p.w; canvas.height = p.h;
                    const lctx = canvas.getContext('2d');
                    lctx.imageSmoothingQuality = 'high';
                    lctx.drawImage(img, 0, 0, p.w, p.h);
                    logos.set(key, canvas);
                }
                ctx.save();
                ctx.globalAlpha = brand.place.opacity;
                ctx.drawImage(logos.get(key), p.x, p.y);
                ctx.restore();
            },
        };
    }

    async function pictures(pack, want, look) {
        const viewer = window.viewer;
        const shapes = Object.entries(pack.pictures);
        const total = shapes.length * pack.views.length;
        const overlay = look.plan.logo ? look.paint.logo : null;
        let n = 0;
        for (const [shape, size] of shapes) {
            const background = look.plan.pictures === 'picture' ? look.paint.backdrop(size.width, size.height) : look.colour;
            for (const view of pack.views) {
                if (cancelled) throw new Cancelled();
                n += 1;
                status(esc(t('pack.status.picture', { n, total, view: view.name, shape })));
                cover(t('pack.cover.picture', { n, total }));
                await breathe();
                const url = viewer.captureStill(size.width, size.height, -view.azimuth, view.elevation,
                    background, want.transparent, overlay);
                await call('pack_picture', shape, view.name, url);
            }
        }
    }

    /* The mesh itself, front and side, its triangles as lines on dark grey — in both
       picture shapes, with the logo if there is one. A model too dense for lines to
       read (and too big to copy as lines) is left out, and the panel says so. */
    async function meshPictures(pack, look) {
        const viewer = window.viewer, mesh = pack.mesh;
        if (!mesh || !mesh.views || !mesh.views.length) return '';
        // The view is at full detail by now, so what it draws is the whole model.
        const g = viewer.mesh && viewer.mesh.geometry;
        const faces = g ? (g.index ? g.index.count : g.attributes.position.count) / 3 : 0;
        if (mesh.max_faces && faces > mesh.max_faces) {
            return t('pack.mesh_left_out', { count: faces, n: L().number(faces, 0) });
        }
        const shapes = Object.entries(pack.pictures);
        const total = shapes.length * mesh.views.length;
        const overlay = look.plan.logo ? look.paint.logo : null;
        let n = 0;
        for (const [shape, size] of shapes) {
            for (const view of mesh.views) {
                if (cancelled) throw new Cancelled();
                n += 1;
                status(esc(t('pack.status.mesh', { n, total, view: view.name, shape })));
                cover(t('pack.cover.mesh', { n, total }));
                await breathe();
                const url = viewer.captureMeshStill(size.width, size.height, -view.azimuth, view.elevation,
                    mesh.background, overlay);
                if (url) await call('pack_mesh_picture', shape, view.name, url);
            }
        }
        return '';
    }

    async function turntable(pack, key, look) {
        const viewer = window.viewer;
        const { width, height } = pack.videos[key];
        const fps = pack.fps, frames = pack.frames;
        const background = look.plan.video === 'picture' ? look.paint.backdrop(width, height) : look.colour;
        const framing = viewer.captureFraming(width, height, 0, VIDEO_ELEVATION, true);
        const config = await h264(width, height, pack.bitrate, fps);
        const video = (await call('pack_video_begin', key, !!config)).video;
        const every = video.animation_every || 2;

        // With a logo, each frame is copied onto a canvas of its own and the logo drawn
        // over it; the MP4, the GIF/WebP and the plain frames are all made from that.
        let framed = null, fctx = null;
        if (look.plan.logo) {
            framed = document.createElement('canvas');
            framed.width = width; framed.height = height;
            fctx = framed.getContext('2d', { alpha: false });
        }

        const scale = ANIMATION_LONG_SIDE / Math.max(width, height);
        const small = document.createElement('canvas');
        small.width = Math.round(width * scale / 2) * 2;
        small.height = Math.round(height * scale / 2) * 2;
        const sctx = small.getContext('2d');

        let encoder = null, avcc = null, failure = null;
        const pending = [];
        if (config) {
            encoder = new VideoEncoder({
                output: (chunk, meta) => {
                    const d = meta && meta.decoderConfig && meta.decoderConfig.description;
                    if (d && !avcc) {
                        avcc = d instanceof ArrayBuffer ? new Uint8Array(d.slice(0))
                            : new Uint8Array(d.buffer.slice(d.byteOffset, d.byteOffset + d.byteLength));
                    }
                    const buf = new Uint8Array(chunk.byteLength);
                    chunk.copyTo(buf);
                    pending.push({ data: base64(buf), key: chunk.type === 'key' });
                },
                error: e => { failure = e; },
            });
            encoder.configure(config);
        }
        const send = async () => {
            while (pending.length) await call('pack_chunks', key, pending.splice(0, 12));
        };

        try {
            for (let i = 0; i < frames; i++) {
                if (cancelled) throw new Cancelled();
                if (failure) throw new Error(t('pack.error.encoder', { why: failure.message || failure }));
                let canvas = viewer.captureDraw(width, height, -360 * i / frames, framing, background);
                // Everything that reads the canvas happens now, before anything waits:
                // the drawing is only there until the browser shows the next frame.
                if (fctx) {
                    fctx.drawImage(canvas, 0, 0);
                    look.paint.logo(fctx, width, height);
                    canvas = framed;
                }
                let jpeg = null, smallJpeg = null;
                if (encoder) {
                    const frame = new VideoFrame(canvas, { timestamp: Math.round(i * 1e6 / fps), duration: Math.round(1e6 / fps) });
                    encoder.encode(frame, { keyFrame: i % (fps * 2) === 0 });
                    frame.close();
                    if (i % every === 0) {
                        sctx.drawImage(canvas, 0, 0, small.width, small.height);
                        smallJpeg = small.toDataURL('image/jpeg', 0.9);
                    }
                } else {
                    jpeg = canvas.toDataURL('image/jpeg', 0.92);
                }
                if (jpeg) await call('pack_frame', key, jpeg);
                if (smallJpeg) await call('pack_small_frame', key, smallJpeg);
                await send();
                while (encoder && encoder.encodeQueueSize > 4) await breathe();
                if (i % 6 === 0) {
                    const pct = Math.round(100 * i / frames);
                    status(esc(t('pack.status.turntable', { shape: key.replace('x', ':'), pct: L().percent(pct, 0) })));
                    cover(t('pack.cover.turntable', { shape: key.replace('x', ':'), pct: L().percent(pct, 0) }));
                }
            }
            if (encoder) {
                await encoder.flush();
                await send();
                if (!avcc) throw new Error(t('pack.error.no_avcc'));
            }
        } finally {
            if (encoder && encoder.state !== 'closed') encoder.close();
        }
        status(esc(t('pack.status.animation', { shape: key.replace('x', ':') })));
        await call('pack_video_end', key, true, avcc ? base64(avcc) : '');
    }

    async function make() {
        if (busy) {                                   // the button is Cancel while it runs
            cancelled = true;
            status(esc(t('pack.status.stopping')));
            return;
        }
        const viewer = window.viewer;
        if (!api() || !viewer || !app().hasModel) return;
        const want = chosen();
        if (!want.models && !want.pictures && !want.video && !want.web) {
            status(esc(t('pack.status.tick_one')), 'warn');
            return;
        }
        if (want.background === 'picture' && brandNow.loaded && !brandNow.background) {
            status(esc(t('pack.status.no_picture')), 'warn');
            return;
        }
        const picked = await api().pack_choose_folder();
        if (!picked || !picked.success) {
            if (picked && picked.error) status(esc(picked.error), 'warn');
            return;
        }

        busy = true;
        cancelled = false;
        const button = $('btnPack');
        button.textContent = t('common.cancel');
        button.dataset.running = 'yes';               // tabs.js: the pack has the view (not the label, which is translated)
        button.classList.remove('btn-primary');
        if ($('packBrand')) $('packBrand').disabled = true;
        let capturing = false, detailBefore = null, meshNote = '';
        try {
            // Read before anything is written, so a picture that cannot be read stops
            // the pack before it starts rather than half-way.
            await flushLogo();
            const brand = want.pictures || want.video ? await loadBrand() : null;
            if (brand && want.background === 'picture' && !brand.background) {
                // Nothing has been written yet, so there is no folder to speak of.
                status(t('pack.status.picture_gone'), 'warn');
                return;
            }
            status(esc(want.models ? t('pack.status.models') : t('pack.status.ready')));
            const start = await call('pack_start', picked.folder, want.models, want.web, $('packName').value.trim(),
                                     want.background === 'picture');
            const pack = start.pack;

            if (want.pictures || want.video) {
                const look = {
                    plan: logic.plan(want.background, want.transparent, { background: !!brand.background, logo: !!brand.logo }),
                    colour: pack.backgrounds[want.background] || COLOURS.light,
                    paint: painter(brand),
                };
                if (cancelled) throw new Cancelled();
                const detail = app().detail;
                if (detail && detail.get() < 100) {
                    detailBefore = detail.get();
                    status(esc(t('pack.status.full_detail')));
                    await detail.set(100);
                }
                if (!viewer.beginCapture()) throw new Error(t('pack.error.no_model'));
                capturing = true;
                if (want.pictures) {
                    await pictures(pack, want, look);
                    meshNote = await meshPictures(pack, look);
                }
                if (want.video) for (const key of Object.keys(pack.videos)) await turntable(pack, key, look);
                viewer.endCapture();
                capturing = false;
            }
            if (cancelled) throw new Cancelled();
            status(esc(t('pack.status.finishing')));
            cover(null);
            const done = (await call('pack_finish', want.zip)).result;
            const zipLine = done.zip ? `<br>${esc(t('pack.done.zip', { zip: done.zip, mb: dec(done.zip_mb) }))}` : '';
            const meshLine = meshNote ? `<br>${esc(meshNote)}` : '';
            status(`<strong>${esc(t('pack.done.title'))}</strong> ${esc(t('pack.done.size', { mb: dec(done.size_mb), seconds: dec(done.seconds) }))}`
                + `<br>${esc(done.folder)}${zipLine}${meshLine}`
                + `<br><button type="button" class="btn wide" id="btnPackOpen">${esc(t('pack.done.open'))}</button>`, 'good');
            $('btnPackOpen').addEventListener('click', () => api().open_folder(done.folder));
            if (app().setStatus) app().setStatus(t('pack.done.title'), 'ok', 5000);
        } catch (e) {
            if (capturing) { viewer.endCapture(); capturing = false; }
            try { await api().pack_cancel(); } catch { /* nothing more to tidy */ }
            if (e instanceof Cancelled) status(esc(t('pack.status.cancelled')));
            else status(`${esc(e.message || e)} ${esc(t('pack.status.removed'))}`, 'warn');
        } finally {
            if (capturing) viewer.endCapture();
            cover(null);
            if (detailBefore != null && app().detail) await app().detail.set(detailBefore);
            busy = false;
            cancelled = false;
            delete button.dataset.running;
            if ($('packBrand')) $('packBrand').disabled = false;
            button.textContent = t('pack.go');
            button.classList.add('btn-primary');
        }
    }

    /* The name the pack is given, per model: a name typed for the samurai is not the
       dragon's when its tab comes up, so each model file keeps its own, and an empty
       box shows (greyed) the model's file name that will be used instead. */
    const names = new Map();
    let nameFor = null;
    function modelName() {
        const shown = ($('fileName') && $('fileName').textContent) || '';
        return shown.replace(/\.[A-Za-z0-9]{1,5}$/, '');
    }
    function followModel() {
        const box = $('packName');
        if (!box) return;
        const now = ($('fileName') && $('fileName').textContent) || '';
        if (now === nameFor) return;
        if (nameFor != null) names.set(nameFor, box.value);
        nameFor = now;
        box.value = names.get(now) || '';
        box.placeholder = modelName() || t('pack.model_word');
    }

    /* ---------------------------------------------------------------- Background and logo, the card */

    const REMEMBER = 'meshwright.pack.choices';
    const SAVE_AFTER_MS = 400;
    // What the engine has (no image data), and the two pictures decoded for the preview.
    // Read only once the card is opened: most people never make a pack, and the
    // background can be a few megabytes.
    let brandNow = { loaded: false, background: null, logo: null, size_range: logic.SIZE_RANGE, opacity_range: logic.OPACITY_RANGE };
    const images = { background: null, logo: null };
    let place = logic.cleanLogo(null);
    let loading = null, saveTimer = null, saving = Promise.resolve();

    function loadChoices() {
        try { return logic.readChoices(JSON.parse(localStorage.getItem(REMEMBER) || '{}')); }
        catch { return logic.readChoices({}); }
    }
    // The background last settled on: where the list goes back to when a picture is not chosen after all.
    let settled = logic.DEFAULT_BACKGROUND;
    function saveChoices() {
        const keep = { background: $('selPackBg').value, transparent: $('chkPackTransparent').checked };
        settled = keep.background;
        try { localStorage.setItem(REMEMBER, JSON.stringify(keep)); } catch { /* a preference, not a requirement */ }
    }

    function brandNote(text, kind) {
        const box = $('packBrandNote');
        if (!box) return;
        box.className = `pack-brand-note${kind ? ` ${kind}` : ''}`;
        box.textContent = text || '';
        box.dataset.kind = kind || '';
    }

    const ready = () => !!(api() && typeof api().pack_brand === 'function');

    async function refreshBrand() {
        if (!ready()) return;
        const res = await api().pack_brand(true);
        if (!res || !res.success) {
            brandNote((res && res.error) || t('pack.error.brand_card'), 'warn');
            return;
        }
        const b = res.brand || {};
        for (const kind of ['background', 'logo']) {
            images[kind] = null;
            if (b[kind] && b[kind].data) {
                try { images[kind] = await decode(b[kind].data, kind); }
                catch (e) { brandNote(e.message, 'warn'); }
            }
            if (b[kind]) delete b[kind].data;          // the thumbnails use the decoded copy
        }
        brandNow = { ...brandNow, ...b, loaded: true };
        place = logic.cleanLogo(b.logo);
        // A remembered "Picture" whose picture was removed (over MCP, say) shows the default.
        const sel = $('selPackBg');
        const fixed = logic.background(sel.value, !!b.background);
        if (fixed !== sel.value) { sel.value = fixed; saveChoices(); }
        renderBrand();
    }

    function ensureLoaded() {
        if (brandNow.loaded || loading || !ready()) return loading;
        loading = refreshBrand().finally(() => { loading = null; });
        return loading;
    }

    const thumbShown = {};
    function thumb(id, img) {
        const el = $(id);
        if (!el) return;
        // The same picture as last time: its address (megabytes of text) is not set again.
        if (thumbShown[id] === img) return;
        thumbShown[id] = img;
        if (img) { el.src = img.src; el.classList.remove('empty'); }
        else { el.removeAttribute('src'); el.classList.add('empty'); }
    }

    function renderBrand() {
        const sel = $('selPackBg');
        const picture = sel.value === 'picture';
        const bg = brandNow.background, logo = brandNow.logo;
        $('packBgPick').classList.toggle('hidden', !picture);
        thumb('packBgThumb', images.background);
        $('packBgName').textContent = bg ? `${bg.name} (${bg.width} x ${bg.height})` : t('pack.brand.no_picture');
        $('btnPackBgRemove').disabled = !bg;
        $('btnPackBgChoose').textContent = bg ? t('pack.brand.replace_picture') : t('pack.brand.choose_picture');

        thumb('packLogoThumb', images.logo);
        $('packLogoName').textContent = logo ? logo.name : t('pack.brand.no_logo');
        $('btnPackLogoRemove').disabled = !logo;
        $('btnPackLogoChoose').textContent = logo ? t('pack.brand.replace_logo') : t('pack.brand.choose_logo');
        $('packLogoPlace').classList.toggle('off', !logo);
        for (const b of document.querySelectorAll('#packCorners button')) {
            const on = b.dataset.corner === place.corner;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.disabled = !logo;
        }
        $('packCornerName').textContent = logic.cornerWords(place.corner);
        const size = $('packLogoSize'), strength = $('packLogoStrength');
        [size.min, size.max] = (brandNow.size_range || logic.SIZE_RANGE).map(String);
        [strength.min, strength.max] = (brandNow.opacity_range || logic.OPACITY_RANGE).map(String);
        size.value = String(place.size);
        strength.value = String(place.opacity);
        size.disabled = strength.disabled = !logo;
        $('packLogoSizeValue').textContent = logic.percent(place.size);
        $('packLogoStrengthValue').textContent = logic.percent(place.opacity);

        const transparent = $('chkPackTransparent').checked, pictures = $('chkPackPictures').checked;
        sel.title = transparent && pictures ? t('pack.brand.bg_tip') : '';
        const note = logic.previewNote(sel.value, transparent, pictures, { background: !!bg, logo: !!logo });
        if ($('packBrandNote').dataset.kind !== 'warn') brandNote(note);
        drawPreview();
    }

    /* The background picture cropped to the preview, made once per picture: it can be
       4096 pixels across, and the preview is drawn again at every step of a slider. */
    let backdropOf = null, backdropCanvas = null;
    function previewBackdrop(img, W, H) {
        if (backdropOf !== img || !backdropCanvas || backdropCanvas.width !== W || backdropCanvas.height !== H) {
            backdropCanvas = document.createElement('canvas');
            backdropCanvas.width = W; backdropCanvas.height = H;
            const ctx = backdropCanvas.getContext('2d', { alpha: false });
            const r = logic.cover(img.naturalWidth, img.naturalHeight, W, H);
            ctx.imageSmoothingQuality = 'high';
            ctx.drawImage(img, r.sx, r.sy, r.sw, r.sh, 0, 0, W, H);
            backdropOf = img;
        }
        return backdropCanvas;
    }

    /* While a slider moves: the two numbers and the preview, the preview once a frame.
       Everything else renderBrand() sets is the same as before the slider moved. */
    let previewFrame = 0;
    function renderPlace() {
        $('packLogoSizeValue').textContent = logic.percent(place.size);
        $('packLogoStrengthValue').textContent = logic.percent(place.opacity);
        cancelAnimationFrame(previewFrame);
        previewFrame = requestAnimationFrame(drawPreview);
    }

    /* A small picture of what the pack will look like: the background, a stand-in for
       the model, and the logo where and how strong it will be. */
    function drawPreview() {
        const canvas = $('packPreview');
        if (!canvas) return;
        const W = canvas.width, H = canvas.height, ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, W, H);
        const choice = logic.background($('selPackBg').value, !!images.background);
        if (choice === 'picture') {
            ctx.drawImage(previewBackdrop(images.background, W, H), 0, 0);
        } else {
            ctx.fillStyle = COLOURS[choice];
            ctx.fillRect(0, 0, W, H);
        }
        // The model: a figure on a stand, about as big as the turntable draws it.
        const css = getComputedStyle(document.documentElement);
        const tone = (css.getPropertyValue('--muted') || '').trim() || 'grey';
        const cx = W / 2, top = H * 0.08, base = H * 0.92, tall = base - top;
        ctx.save();
        ctx.fillStyle = tone;
        ctx.strokeStyle = 'rgba(0,0,0,.25)';
        ctx.lineWidth = Math.max(1, H / 180);
        ctx.beginPath();
        ctx.ellipse(cx, base - tall * 0.04, tall * 0.26, tall * 0.05, 0, 0, Math.PI * 2);            // stand
        ctx.moveTo(cx - tall * 0.2, base - tall * 0.06);
        ctx.bezierCurveTo(cx - tall * 0.24, base - tall * 0.42, cx - tall * 0.12, base - tall * 0.6, cx, base - tall * 0.62);
        ctx.bezierCurveTo(cx + tall * 0.12, base - tall * 0.6, cx + tall * 0.24, base - tall * 0.42, cx + tall * 0.2, base - tall * 0.06);
        ctx.closePath();                                                                               // body
        ctx.moveTo(cx + tall * 0.15, top + tall * 0.2);
        ctx.arc(cx, top + tall * 0.2, tall * 0.15, 0, Math.PI * 2);                                    // head
        ctx.fill();
        ctx.stroke();
        ctx.restore();

        if (images.logo && brandNow.logo) {
            const p = logic.placement(W, H, brandNow.logo.width || images.logo.naturalWidth,
                brandNow.logo.height || images.logo.naturalHeight, place.corner, place.size);
            ctx.save();
            ctx.globalAlpha = place.opacity;
            ctx.imageSmoothingQuality = 'high';
            ctx.drawImage(images.logo, p.x, p.y, p.w, p.h);
            ctx.restore();
        }
    }

    async function choosePicture(kind) {
        if (!ready()) return false;
        const path = await api().select_image_dialog();
        if (!path) return false;
        brandNote(kind === 'background' ? t('pack.brand.reading_picture') : t('pack.brand.reading_logo'));
        const res = kind === 'background' ? await api().set_pack_background(path) : await api().set_pack_logo(path, place.corner, place.size, place.opacity);
        if (!res || !res.success) {
            brandNote((res && res.error) || t('pack.brand.unusable'), 'warn');
            return false;
        }
        brandNote('');
        await refreshBrand();
        return true;
    }

    async function removePicture(kind) {
        if (!ready()) return;
        if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
        const res = await api().clear_pack_brand(kind);
        if (!res || !res.success) {
            brandNote((res && res.error) || t('pack.brand.not_removed'), 'warn');
            return;
        }
        if (kind === 'background' && $('selPackBg').value === 'picture') {
            $('selPackBg').value = logic.DEFAULT_BACKGROUND;
            saveChoices();
        }
        brandNote('');
        await refreshBrand();
    }

    /* The logo's corner, size and strength are saved as they change; the sliders wait
       until they stop moving. */
    function saveLogo() {
        if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
        if (!brandNow.logo || !ready()) return saving;
        const { corner, size, opacity } = place;
        saving = saving.then(() => api().set_pack_logo('', corner, size, opacity)).then(res => {
            if (!res || !res.success) brandNote((res && res.error) || t('pack.brand.not_saved'), 'warn');
            else {
                if (res.brand && res.brand.logo) brandNow.logo = { ...brandNow.logo, ...res.brand.logo };
                if ($('packBrandNote').dataset.kind === 'warn') { brandNote(''); renderBrand(); }
            }
        }, () => brandNote(t('pack.brand.not_saved'), 'warn'));
        return saving;
    }
    function saveLogoSoon() {
        if (saveTimer) clearTimeout(saveTimer);
        saveTimer = setTimeout(saveLogo, SAVE_AFTER_MS);
    }
    async function flushLogo() {
        if (saveTimer) saveLogo();
        await saving;
    }

    // The tab strip pauses while a pack is made: the 3D view is its camera (tabs.js).
    window.meshwrightPack = { get busy() { return busy; }, logic, refreshBrand };

    document.addEventListener('DOMContentLoaded', () => {
        $('btnPack').addEventListener('click', make);

        const sel = $('selPackBg'), transparent = $('chkPackTransparent');
        const kept = loadChoices();
        sel.value = kept.background;
        transparent.checked = kept.transparent;
        settled = sel.value;

        sel.addEventListener('change', async () => {
            brandNote('');                            // a new choice: the last problem is old news
            if (sel.value === 'picture') {
                await ensureLoaded();
                if (brandNow.loaded && !brandNow.background) {
                    renderBrand();
                    if (!await choosePicture('background')) {
                        sel.value = settled;
                        renderBrand();
                        return;
                    }
                }
                // A picture behind the model is wanted in the pictures too, not only the turntable.
                if (transparent.checked) transparent.checked = false;
            }
            saveChoices();
            renderBrand();
        });
        transparent.addEventListener('change', () => { brandNote(''); saveChoices(); renderBrand(); });
        $('chkPackPictures').addEventListener('change', renderBrand);

        $('btnPackBgChoose').addEventListener('click', () => choosePicture('background'));
        $('btnPackBgRemove').addEventListener('click', () => removePicture('background'));
        $('btnPackLogoChoose').addEventListener('click', () => choosePicture('logo'));
        $('btnPackLogoRemove').addEventListener('click', () => removePicture('logo'));
        for (const b of document.querySelectorAll('#packCorners button')) {
            b.addEventListener('click', () => {
                place.corner = logic.corner(b.dataset.corner);
                renderBrand();
                saveLogo();
            });
        }
        const slider = (id, key) => {
            const el = $(id);
            el.addEventListener('input', () => { place[key] = Number(el.value); renderPlace(); saveLogoSoon(); });
            el.addEventListener('change', () => { place[key] = Number(el.value); saveLogo(); });
        };
        slider('packLogoSize', 'size');
        slider('packLogoStrength', 'opacity');

        renderBrand();
        const fold = $('packFold');
        // The engine's functions arrive a moment after the page: try again until they are there.
        const opened = () => {
            if (!fold.open) return;
            if (ready()) ensureLoaded();
            else setTimeout(opened, 300);
        };
        fold.addEventListener('toggle', opened);
        opened();

        followModel();
        if ($('fileName')) new MutationObserver(followModel).observe($('fileName'), { childList: true, characterData: true, subtree: true });
    });
})();
