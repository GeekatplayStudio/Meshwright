/* Meshwright — the binary preview transport (docs/design/MODEL_TABS.md §4.6 "e4", §5g)

   The viewport's geometry used to come back inside the engine's answer as base64 text.
   pywebview turns an answer into JSON, escapes it twice and evaluates it as a string
   inside a string, and for a dense model that took most of a second in the page. Now the
   answer carries only `preview_url` and `preview_layout`, and the arrays come as one
   binary body from a small server in the app itself, on 127.0.0.1, behind a token.

   Every engine function on window.pywebview.api is wrapped here (tabs.js does it, before
   its own guard, so this runs first): when an answer names a preview URL, the body is
   fetched and the answer gets back an ordinary `preview` whose arrays are typed arrays
   instead of base64. app.js and the viewer take either form. Nothing else changes.

   If the fetch fails for any reason (a firewall, an antivirus that inspects local
   connections, a proxy setting), the same geometry is asked for the old way at once
   (`preview_base64`), so the model is drawn regardless. After GIVE_UP_AFTER failures
   the page tells the engine to stop offering URLs for the rest of the session and says
   so once in the log.

   window.meshwrightPreview.logic is the part without a page (tests/test_preview_transport.cjs). */
(() => {
    const TYPES = { float32: Float32Array, uint32: Uint32Array, uint8: Uint8Array };
    const GIVE_UP_AFTER = 2;

    const logic = {
        GIVE_UP_AFTER,

        /* The preview a layout describes, read from the fetched body: the layout's own
           fields (face_count, detail, shell_face_counts) and a typed array per array,
           viewing the body in place. Anything that does not add up is refused. */
        decode(buffer, layout) {
            if (!buffer || typeof buffer.byteLength !== 'number') throw new Error('No preview body');
            if (!layout || !Array.isArray(layout.arrays)) throw new Error('No preview layout');
            if (buffer.byteLength !== layout.bytes) {
                throw new Error(`Preview body is ${buffer.byteLength} bytes, expected ${layout.bytes}`);
            }
            const out = { ...(layout.fields || {}) };
            for (const a of layout.arrays) {
                const Type = TYPES[a.dtype];
                if (!Type) throw new Error(`Unknown array type ${a.dtype}`);
                const size = Type.BYTES_PER_ELEMENT;
                const offset = Number(a.offset), count = Number(a.count);
                if (!(offset >= 0) || !(count >= 0) || offset % size
                    || offset + count * size > buffer.byteLength) {
                    throw new Error(`Preview array ${a.name} does not fit the body`);
                }
                out[a.name] = new Type(buffer, offset, count);
            }
            return out;
        },

        /* How long a fetch may take: generous, so a slow disk-scanning antivirus is not
           taken for a blocked connection (8 s, plus one second per 20 MB). */
        timeoutMs(bytes) {
            return 8000 + Math.ceil((Number(bytes) || 0) / 20000);
        },
    };

    let failures = 0;
    let mode = 'off';            // 'binary' once the engine agreed; 'base64' once given up
    let helloSent = false;
    const original = {};         // the engine's own preview_* functions, never wrapped

    function say(message, level) {
        const m = window.meshwright;
        if (m && typeof m.log === 'function') m.log(message, level);
        else if (typeof console !== 'undefined') console.warn(message);
    }

    async function fetchBody(url, bytes) {
        const abort = typeof AbortController === 'function' ? new AbortController() : null;
        const timer = setTimeout(() => { if (abort) abort.abort(); }, logic.timeoutMs(bytes));
        try {
            const r = await fetch(url, { cache: 'no-store', credentials: 'omit', signal: abort ? abort.signal : undefined });
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            return await r.arrayBuffer();
        } finally {
            clearTimeout(timer);
        }
    }

    /* The page gives up on the quick way for this session: once, in plain words. */
    function giveUp() {
        if (mode === 'base64') return;
        mode = 'base64';
        if (original.preview_transport) {
            Promise.resolve(original.preview_transport(false, '')).catch(() => {});
        }
        say('Models now reach the 3D view the usual way: the quicker local connection was blocked on this computer '
            + '(often by a firewall or antivirus). Nothing else changes.', 'warn');
    }

    /* An answer with its preview fetched: `preview` as typed arrays, or as base64 from
       the fallback. Answers without a preview URL are returned untouched. */
    async function resolve(res) {
        if (!res || typeof res !== 'object' || !res.preview_url) return res;
        const url = res.preview_url;
        const layout = res.preview_layout || {};
        delete res.preview_url;
        delete res.preview_layout;
        try {
            if (typeof fetch !== 'function') throw new Error('fetch is not available');
            res.preview = logic.decode(await fetchBody(url, layout.bytes), layout);
            return res;
        } catch (e) {
            failures += 1;
            if (typeof console !== 'undefined') console.warn('Fetching the model for the view failed:', e && e.message ? e.message : e);
            if (failures >= GIVE_UP_AFTER) giveUp();
        }
        // The same geometry the old way, so the model is drawn regardless.
        try {
            const back = original.preview_base64
                ? await original.preview_base64(layout.tab || '', layout.id || 0, res.gpu_key || null) : null;
            if (back && back.success && back.preview) res.preview = back.preview;
            // The model has moved on since: the newer answer brings its own geometry.
            else if (back && back.stale) res.preview_superseded = true;
        } catch (e) {
            if (typeof console !== 'undefined') console.warn('The model could not be fetched the usual way either:', e && e.message ? e.message : e);
        }
        return res;
    }

    /* One engine function, with its answers' previews fetched before anyone sees them. */
    function wrap(fn, name) {
        if (typeof fn !== 'function' || fn.__mwPreview || /^preview_/.test(String(name))) return fn;
        const wrapped = function (...args) {
            return Promise.resolve(fn.apply(this, args)).then(resolve);
        };
        wrapped.__mwPreview = true;
        return wrapped;
    }

    /* Note the engine's own preview_* functions (the fallback and the switch). */
    function install(api) {
        if (!api) return;
        for (const name of ['preview_base64', 'preview_transport']) {
            if (typeof api[name] === 'function' && !original[name]) original[name] = api[name];
        }
    }

    /* Tell the engine the page can take previews this way. Sent once per page, after
       every function has been wrapped: until then answers carry base64 as before. */
    async function hello() {
        if (helloSent || !original.preview_transport) return mode;
        helloSent = true;
        if (typeof fetch !== 'function') return mode;
        const origin = (typeof location !== 'undefined' && location.origin) || '';
        try {
            const r = await original.preview_transport(true, origin);
            mode = r && r.binary ? 'binary' : 'off';
        } catch {
            mode = 'off';
        }
        return mode;
    }

    window.meshwrightPreview = {
        logic, wrap, install, hello, resolve,
        get mode() { return mode; },
        get failures() { return failures; },
    };
})();
