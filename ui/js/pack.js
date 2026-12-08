/* Meshwright — model pack — Geekatplay Studio

   One button that turns a finished model into everything a website or shop page needs:
   the model files, pictures from every side and a turntable, in one new folder.

   The engine writes the files; this draws the pictures and the turntable in the
   viewport, at full size, and hands each one over as it is drawn. The turntable's MP4
   is encoded here by the browser's own H.264 encoder (WebCodecs), which takes a
   bitrate, so a turn is a few megabytes rather than the sixty Windows' encoder makes
   of it through OpenCV. Where WebCodecs cannot do H.264, plain frames are sent and
   the engine encodes them instead. */
(function () {
    'use strict';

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
        if (!res || !res.success) throw new Error((res && res.error) || 'The model pack could not be written. Try again.');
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

    async function pictures(pack, want, background) {
        const viewer = window.viewer;
        const shapes = Object.entries(pack.pictures);
        const total = shapes.length * pack.views.length;
        let n = 0;
        for (const [shape, size] of shapes) {
            for (const view of pack.views) {
                if (cancelled) throw new Cancelled();
                n += 1;
                status(`Picture ${n} of ${total}: ${esc(view.name)}, ${esc(shape)}…`);
                cover(`Making the model pack — picture ${n} of ${total}`);
                await breathe();
                const url = viewer.captureStill(size.width, size.height, -view.azimuth, view.elevation,
                    background, want.transparent);
                await call('pack_picture', shape, view.name, url);
            }
        }
    }

    async function turntable(pack, key, background) {
        const viewer = window.viewer;
        const { width, height } = pack.videos[key];
        const fps = pack.fps, frames = pack.frames;
        const framing = viewer.captureFraming(width, height, 0, VIDEO_ELEVATION, true);
        const config = await h264(width, height, pack.bitrate, fps);
        const video = (await call('pack_video_begin', key, !!config)).video;
        const every = video.animation_every || 2;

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
                if (failure) throw new Error(`The video encoder stopped: ${failure.message || failure}`);
                const canvas = viewer.captureDraw(width, height, -360 * i / frames, framing, background);
                // Everything that reads the canvas happens now, before anything waits:
                // the drawing is only there until the browser shows the next frame.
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
                    status(`Turntable ${esc(key.replace('x', ':'))}: ${pct}%…`);
                    cover(`Making the model pack — turntable ${key.replace('x', ':')}, ${pct}%`);
                }
            }
            if (encoder) {
                await encoder.flush();
                await send();
                if (!avcc) throw new Error('The video encoder gave no decoder setup, so the MP4 could not be written.');
            }
        } finally {
            if (encoder && encoder.state !== 'closed') encoder.close();
        }
        status(`Turntable ${esc(key.replace('x', ':'))}: writing the GIF and WebP…`);
        await call('pack_video_end', key, true, avcc ? base64(avcc) : '');
    }

    async function make() {
        if (busy) {                                   // the button is Cancel while it runs
            cancelled = true;
            status('Stopping after this step…');
            return;
        }
        const viewer = window.viewer;
        if (!api() || !viewer || !app().hasModel) return;
        const want = chosen();
        if (!want.models && !want.pictures && !want.video && !want.web) {
            status('Tick at least one thing to put in the pack.', 'warn');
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
        button.textContent = 'Cancel';
        button.classList.remove('btn-primary');
        let capturing = false, detailBefore = null;
        try {
            status(want.models ? 'Writing the model files — on a big model this takes a minute…'
                : 'Getting the pack ready…');
            const start = await call('pack_start', picked.folder, want.models, want.web, $('packName').value.trim());
            const pack = start.pack;
            const background = pack.backgrounds[want.background] || '#e9ebee';

            if (want.pictures || want.video) {
                if (cancelled) throw new Cancelled();
                const detail = app().detail;
                if (detail && detail.get() < 100) {
                    detailBefore = detail.get();
                    status('Drawing the model at full detail…');
                    await detail.set(100);
                }
                if (!viewer.beginCapture()) throw new Error('There is no model in the view to draw.');
                capturing = true;
                if (want.pictures) await pictures(pack, want, background);
                if (want.video) for (const key of Object.keys(pack.videos)) await turntable(pack, key, background);
                viewer.endCapture();
                capturing = false;
            }
            if (cancelled) throw new Cancelled();
            status('Finishing the pack…');
            cover(null);
            const done = (await call('pack_finish', want.zip)).result;
            const zipLine = done.zip ? `<br>Zipped too: ${esc(done.zip)} (${done.zip_mb} MB).` : '';
            status(`<strong>Model pack saved</strong> (${done.size_mb} MB, ${done.seconds} s):<br>${esc(done.folder)}${zipLine}`
                + '<br><button type="button" class="btn wide" id="btnPackOpen">Open the folder</button>', 'good');
            $('btnPackOpen').addEventListener('click', () => api().open_folder(done.folder));
            if (app().setStatus) app().setStatus('Model pack saved', 'ok', 5000);
        } catch (e) {
            if (capturing) { viewer.endCapture(); capturing = false; }
            try { await api().pack_cancel(); } catch { /* nothing more to tidy */ }
            if (e instanceof Cancelled) status('Cancelled. The half-made pack folder was removed.');
            else status(`${esc(e.message || e)} The half-made pack folder was removed.`, 'warn');
        } finally {
            if (capturing) viewer.endCapture();
            cover(null);
            if (detailBefore != null && app().detail) await app().detail.set(detailBefore);
            busy = false;
            cancelled = false;
            button.textContent = 'Make model pack…';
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
        box.placeholder = modelName() || 'model';
    }

    // The tab strip pauses while a pack is made: the 3D view is its camera (tabs.js).
    window.meshwrightPack = { get busy() { return busy; } };

    document.addEventListener('DOMContentLoaded', () => {
        $('btnPack').addEventListener('click', make);
        // A transparent picture has no background colour, so the choice is for the video then.
        const sync = () => {
            const note = $('chkPackTransparent').checked && $('chkPackPictures').checked;
            $('selPackBg').title = note ? 'Used for the turntable; the pictures have no background' : '';
        };
        $('chkPackTransparent').addEventListener('change', sync);
        $('chkPackPictures').addEventListener('change', sync);
        sync();
        followModel();
        if ($('fileName')) new MutationObserver(followModel).observe($('fileName'), { childList: true, characterData: true, subtree: true });
    });
})();
