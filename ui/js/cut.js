/*
 * Cut: a model cut in two with a flat plane, or its bottom cut off flat
 * (engine/cut.py, through cut_preview, cut_plane and cut_flat_bottom).
 *
 * Two kinds of people want this. One has a figure too tall for the printer, or one
 * that prints far better as two halves glued afterwards: they choose which way to
 * cut, slide the cut to the waist, and get two solid parts a few millimetres apart.
 * The other has a model that wobbles, or stands on a rounded base that touches the
 * bed at a single point: they take a millimetre off the bottom so it stands flat.
 *
 * While the card is open a see-through sheet in the 3D view shows where the cut goes
 * (viewer.showCutPlane); dragging the sheet moves the slider, and the slider moves
 * the sheet. The engine says, quickly, how big the cut face would be there
 * (cut_preview), and the card says it in words.
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_cut_logic.cjs): the three directions and what each side is called,
 * keeping the numbers in range, where the sheet goes, when the engine is asked again,
 * what is sent, and the sentence that says what was done.
 *
 * Exposes window.meshwrightCut = { logic, refresh, leave }.
 */
(function () {
    'use strict';

    // engine/cut.py GAP_MM, and the range cut_plane reads gap_mm in.
    const GAP_DEFAULT = 5;
    const GAP_MIN = 1;
    const GAP_MAX = 200;
    const FLAT_DEFAULT = 1;
    const FLAT_MIN = 0.1;
    const FLAT_MAX = 5;
    const SMALL_AREA = 100;       // mm²: less than a 10 × 10 mm square to stand on
    const STEP = 0.1;             // the slider's step, and how positions are rounded
    const SLIDE_MS = 60;          // while sliding: a breath before asking again
    const KEEPS = ['both', 'above', 'below'];

    /* The three ways to cut. `normal` is in the engine's space (Z up); the positive
       side of it is "above". In the viewer, engine +X is to the right and engine +Y
       goes away from the camera's home view (viewer -Z): the back. */
    const DIRECTIONS = {
        across: {
            key: 'across', label: 'Across', normal: [0, 0, 1],
            title: 'A level cut: the top comes away from the bottom',
            position: 'Height from the bottom', from: 'bottom', to: 'top', size: 'tall',
            above: 'Top part only', below: 'Bottom part only',
            upper: 'top', lower: 'bottom', moved: 'up',
        },
        side: {
            key: 'side', label: 'Side to side', normal: [1, 0, 0],
            title: 'An upright cut, moved from side to side: the left comes away from the right',
            position: 'Distance from the left', from: 'left side', to: 'right side', size: 'wide',
            above: 'Right part only', below: 'Left part only',
            upper: 'right-hand', lower: 'left-hand', moved: 'to the right',
        },
        front: {
            key: 'front', label: 'Front to back', normal: [0, 1, 0],
            title: 'An upright cut, moved from front to back: the front comes away from the back',
            position: 'Distance from the front', from: 'front', to: 'back', size: 'deep',
            above: 'Back part only', below: 'Front part only',
            upper: 'back', lower: 'front', moved: 'back',
        },
    };
    const ORDER = ['across', 'side', 'front'];

    const round1 = v => Math.round(v * 10) / 10;

    const logic = {
        DIRECTIONS, ORDER, KEEPS, GAP_DEFAULT, GAP_MIN, GAP_MAX, FLAT_DEFAULT, FLAT_MIN, FLAT_MAX,
        SMALL_AREA, STEP, SLIDE_MS,

        dir(key) {
            return DIRECTIONS[key] || DIRECTIONS.across;
        },

        /* The direction a normal belongs to ('' for none of the three). */
        dirOfNormal(normal) {
            const n = Array.isArray(normal) ? normal.map(Number) : [];
            return ORDER.find(k => DIRECTIONS[k].normal.every((v, i) => Math.abs(v - n[i]) < 1e-6)) || '';
        },

        /* A length as people read it: "1.2", "0.05", "80"; never "1.20" or "1.0". */
        mm(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            const a = Math.abs(v);
            const text = a > 0 && a < 0.1 ? v.toFixed(2) : v.toFixed(1);
            return text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
        },

        /* "1,234 mm²", "56.3 mm²", "0.35 mm²". */
        area(value) {
            const v = Number(value);
            if (!Number.isFinite(v) || v < 0) return '?';
            let text;
            if (v >= 100) text = String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
            else if (v >= 1) text = v.toFixed(1).replace(/\.0$/, '');
            else if (v > 0) text = v >= 0.01 ? v.toFixed(2).replace(/0$/, '') : 'under 0.01';
            else text = '0';
            return `${text} mm²`;
        },

        /* "a" or "an" before a number as it is said: an 8, an 11, an 18, an 80; a 6.5. */
        article(numberText) {
            return /^(8|11(?!\d)|18(?!\d))/.test(String(numberText)) ? 'an' : 'a';
        },

        /* A number typed in a box: "12,5" is 12.5; empty or not a number is NaN. */
        parse(text) {
            const t = String(text == null ? '' : text).trim().replace(',', '.');
            return t === '' ? NaN : Number(t);
        },

        /* ---------------- where the cut goes ---------------- */

        /* A position on the slider: within 0..length, to a tenth of a millimetre. */
        clampPosition(value, length) {
            const L = Number(length);
            const v = Number(value);
            if (!(L > 0) || !Number.isFinite(v)) return 0;
            return Math.min(L, Math.max(0, round1(v)));
        },

        /* Where the cut starts out: halfway, to a tenth. */
        halfway(length) {
            const L = Number(length);
            return L > 0 ? logic.clampPosition(L / 2, L) : 0;
        },

        /* Why a cut cannot go where it is, or '' when it can. */
        positionProblem(position, length, dirKey) {
            const d = logic.dir(dirKey);
            const L = Number(length), p = Number(position);
            if (!(L > 0)) return '';
            if (!Number.isFinite(p)) return `Type how far from the ${d.from} to cut, in millimetres.`;
            if (p <= 1e-9) return `The cut is right at the ${d.from} of the model, so nothing would be cut. Move it further in.`;
            if (p >= L - 1e-9) return `The cut is right at the ${d.to} of the model, so nothing would be cut. Move it further in.`;
            return '';
        },

        /* The gap between the two parts: 1 to 200 mm, 5 when the box makes no sense. */
        clampGap(value) {
            const v = typeof value === 'number' ? value : logic.parse(value);
            if (!Number.isFinite(v)) return GAP_DEFAULT;
            return Math.min(GAP_MAX, Math.max(GAP_MIN, round1(v)));
        },

        /* The most a flat bottom may take: 5 mm, and always less than the whole model. */
        flatMax(length) {
            const L = Number(length);
            if (!(L > 0)) return FLAT_MAX;
            return Math.max(0, Math.min(FLAT_MAX, Math.floor(L * 10 - 1e-6) / 10));
        },

        /* A flat-bottom height within 0.1..flatMax, to a tenth (0 when the model is too
           thin to take one). */
        clampFlat(value, length) {
            const top = logic.flatMax(length);
            if (top < FLAT_MIN) return 0;
            const v = typeof value === 'number' ? value : logic.parse(value);
            if (!Number.isFinite(v)) return Math.min(FLAT_DEFAULT, top);
            return Math.min(top, Math.max(FLAT_MIN, round1(v)));
        },

        /* What is remembered between visits: the direction, the part kept, the gap and
           the flat-bottom height. Never the position: it belongs to one model. */
        cleanPrefs(saved) {
            const s = saved && typeof saved === 'object' ? saved : {};
            const flat = logic.parse(s.flat);
            return {
                dir: DIRECTIONS[s.dir] ? s.dir : 'across',
                keep: KEEPS.includes(s.keep) ? s.keep : 'both',
                gap: logic.clampGap(s.gap),
                flat: Number.isFinite(flat) ? Math.min(FLAT_MAX, Math.max(FLAT_MIN, round1(flat))) : FLAT_DEFAULT,
            };
        },

        /* "Which part to keep", worded for the direction. */
        keepOptions(dirKey) {
            const d = logic.dir(dirKey);
            return [
                { value: 'both', label: 'Both parts' },
                { value: 'above', label: d.above },
                { value: 'below', label: d.below },
            ];
        },

        /* ---------------- the sheet in the view ---------------- */

        /* An engine direction as the viewer has it: (x, y, z) -> (x, z, -y). */
        viewerDir(normal) {
            const n = normal || [0, 0, 1];
            return [Number(n[0]) || 0, Number(n[2]) || 0, -(Number(n[1]) || 0)];
        },

        /* The model's lowest point along the normal, from a cut_preview answer: the
           plane's point lies offset_mm beyond it (engine: origin = n (low + offset)). */
        lowOf(preview) {
            const p = preview || {};
            const o = p.origin, n = p.normal;
            if (!Array.isArray(o) || !Array.isArray(n) || o.length !== 3 || n.length !== 3) return NaN;
            const along = o[0] * n[0] + o[1] * n[1] + o[2] * n[2];
            return along - Number(p.offset_mm);
        },

        /* How far along the normal a position is, from the engine's zero: low + offset;
           and back. The slider shows the offset; the engine places the plane by both. */
        level(low, offset) {
            return Number(low) + Number(offset);
        },
        offsetAt(level, low) {
            return Number(level) - Number(low);
        },

        /* What a cut_preview answer measured, kept per direction: {low, length}. */
        measure(preview) {
            const low = logic.lowOf(preview);
            const length = Number(preview && preview.length_mm);
            return Number.isFinite(low) && length >= 0 ? { low, length } : null;
        },

        /* ---------------- asking the engine ---------------- */

        /* What a cut_preview is about: the model (tab and state), the direction and
           the offset. An answer counts only while it is still what is wanted. */
        askKey(model, normal, offset) {
            const o = offset == null || !Number.isFinite(Number(offset)) ? null : Math.round(Number(offset) * 1e4) / 1e4;
            return JSON.stringify([String(model || ''), (normal || []).map(Number), o]);
        },

        /* One question at a time: while one is out, the next waits for its answer;
           then only the latest wanted is asked, and only if it was not asked already. */
        nextAsk({ inflight = false, asked = '', wanted = '' } = {}) {
            if (inflight) return 'wait';
            return wanted && wanted !== asked ? 'send' : 'none';
        },

        /* An answer is shown only if it answers what is wanted now. */
        fits(answerKey, wantedKey) {
            return !!answerKey && answerKey === wantedKey;
        },

        /* How long to wait before asking: a moment while the slider or the sheet is
           moving, none once it has been let go or the card has just opened. */
        delay(phase) {
            return phase === 'move' || phase === 'input' ? SLIDE_MS : 0;
        },

        /* ---------------- what the card says ---------------- */

        /* The line under the cut: "Cut face: 1,234 mm² · the model is 80 mm tall". */
        cutLine(preview, dirKey) {
            const d = logic.dir(dirKey);
            if (!preview) return { text: '', kind: '' };
            const size = `the model is ${logic.mm(preview.length_mm)} mm ${d.size}`;
            const a = Number(preview.area_mm2);
            if (!(a > 0)) {
                return { text: `The cut misses the model here: move it to where the model is (${size}).`, kind: 'warn' };
            }
            return { text: `Cut face: ${logic.area(a)} · ${size}`, kind: '' };
        },

        /* The line under Flat bottom: what the model would stand on, and a gentle word
           when that is not much. */
        flatLine(preview) {
            if (!preview) return { text: '', note: '', kind: '' };
            const a = Number(preview.area_mm2);
            if (!(a > 0)) {
                return { text: 'At this height the cut misses the model. Cut a little higher.', note: '', kind: 'warn' };
            }
            const side = Math.sqrt(a);
            const square = logic.mm(side >= 10 ? Math.round(side) : side);
            const text = `Stands on ${logic.area(a)}, about as much as ${logic.article(square)} ${square} × ${square} mm square.`;
            if (a < SMALL_AREA) {
                return { text, note: 'That is small: add a brim in your slicer, or cut a little higher.', kind: 'warn' };
            }
            return { text, note: '', kind: '' };
        },

        /* Check the Cut part and put it as cut_plane takes it:
           {ok, error, args: [normal, offset_mm, keep, gap_mm | null]}. */
        validateCut({ dir = 'across', position, length, keep = 'both', gap } = {}) {
            const d = logic.dir(dir);
            if (!(Number(length) > 0)) return { ok: false, error: 'Wait a moment: the model is still being measured.' };
            const p = Number(position);
            const problem = logic.positionProblem(p, length, d.key);
            if (problem) return { ok: false, error: problem };
            const k = KEEPS.includes(keep) ? keep : 'both';
            return { ok: true, error: '', args: [d.normal.slice(), p, k, k === 'both' ? logic.clampGap(gap) : null] };
        },

        /* Check the Flat bottom part: {ok, error, args: [height_mm]}. */
        validateFlat({ height, length } = {}) {
            if (!(Number(length) > 0)) return { ok: false, error: 'Wait a moment: the model is still being measured.' };
            const top = logic.flatMax(length);
            if (top < FLAT_MIN) {
                return { ok: false, error: 'This model is too thin to cut a flat bottom off it.' };
            }
            const h = Number(height);
            if (!Number.isFinite(h)) return { ok: false, error: `Type how much to cut off, from ${FLAT_MIN} to ${logic.mm(top)} mm.` };
            if (h < FLAT_MIN - 1e-9 || h > top + 1e-9) {
                return { ok: false, error: `Choose a height from ${FLAT_MIN} to ${logic.mm(top)} mm.` };
            }
            return { ok: true, error: '', args: [h] };
        },

        /* An engine refusal that Repair puts right ("the model is open where the cut
           goes: run Repair first"). */
        suggestsRepair(error) {
            return /\brepair\b/i.test(String(error || ''));
        },

        /* What the result says: {status, lines, notes, kind}. `kind` is 'cut' or 'flat'. */
        summary(res, { kind = 'cut', dir = 'across' } = {}) {
            const cut = (res && res.cut) || {};
            const d = logic.dir(dir);
            const area = logic.area(cut.area_mm2);
            if (kind === 'flat') {
                const h = logic.mm(cut.height_mm);
                const small = Number(cut.area_mm2) > 0 && Number(cut.area_mm2) < SMALL_AREA;
                const status = `Bottom cut flat ${h} mm up: the model now stands on ${area}.`;
                return {
                    status, kind: small ? 'warn' : 'ok',
                    lines: [status, 'Undo puts the bottom back.'],
                    notes: small ? ['That is not much to stand on: add a brim in your slicer, or undo and cut a little higher.'] : [],
                };
            }
            const keep = KEEPS.includes(cut.keep) ? cut.keep : 'both';
            if (keep === 'both') {
                const status = `Cut in two: the ${d.upper} part was moved ${logic.mm(cut.gap_mm)} mm ${d.moved}, so the parts are separate pieces.`;
                return {
                    status, kind: 'ok', notes: [],
                    lines: [
                        status,
                        `Both cut faces are closed flat (${area} each).`,
                        'In your slicer, lay each part on its flat cut face for the cleanest print, then glue the parts together.',
                        'Undo puts the model back together.',
                    ],
                };
            }
            const kept = keep === 'above' ? d.upper : d.lower;
            const status = `Cut: the ${kept} part was kept.`;
            return {
                status, kind: 'ok', notes: [],
                lines: [status, `The cut face is closed flat (${area}).`, 'Undo brings the other part back.'],
            };
        },
    };

    /* ================================================================ the card */
    if (typeof document === 'undefined') {
        window.meshwrightCut = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const REMEMBER = 'meshwright.cut';
    const MISSING = 'This copy of Meshwright cannot cut yet: its desktop part is older than this window. '
        + 'Close Meshwright and run install.bat again to bring both up to date.';

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    const el = (tag, cls, text) => {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text != null) node.textContent = text;
        return node;
    };

    /* ---------- what is remembered ---------- */
    let prefs = logic.cleanPrefs(null);

    function loadPrefs() {
        let saved = null;
        try { saved = JSON.parse(localStorage.getItem(REMEMBER) || 'null'); } catch { /* no memory, no matter */ }
        prefs = logic.cleanPrefs(saved);
    }

    function savePrefs() {
        try { localStorage.setItem(REMEMBER, JSON.stringify(prefs)); } catch { /* a preference, not a requirement */ }
    }

    /* ---------- what the card is about ---------- */
    let model = '';            // the model measured: tab and state
    let tab = '';              // the tab it is in: another tab starts the card over
    let measures = {};         // direction key -> {low, length}, from the engine's answers
    let position = null;       // the cut, in mm from the bottom / left / front (null: halfway)
    let part = 'cut';          // which part the sheet shows: 'cut' or 'flat'
    let busy = false;
    let checking = false;      // the "Checking the cut model" toast is up
    const channels = {
        cut: { timer: 0, inflight: false, asked: '', wanted: '', args: null, seq: 0, answer: null },
        flat: { timer: 0, inflight: false, asked: '', wanted: '', args: null, seq: 0, answer: null },
    };

    const isOpen = () => !!$('cutFold') && $('cutFold').open;
    const hasModel = () => !!app().hasModel;
    const dir = () => logic.dir(prefs.dir);
    const keep = () => (document.querySelector('input[name="cutKeep"]:checked') || {}).value || 'both';
    const lengthOf = key => (measures[key] ? measures[key].length : 0);
    const flatHeight = () => logic.clampFlat(prefs.flat, lengthOf('across'));

    /* The model on screen and its state: another tab or another state is another model. */
    function currentTab() {
        const tabs = window.meshwrightTabs;
        return tabs && tabs.active ? String(tabs.active) : '';
    }

    function modelKey() {
        const badge = $('stateBadge') ? $('stateBadge').textContent : '';
        return `${currentTab()}#${badge}`;
    }

    /* ---------- asking the engine (cut_preview) ---------- */
    function resetChannel(kind) {
        const ch = channels[kind];
        clearTimeout(ch.timer);
        ch.seq++;
        ch.inflight = false;
        ch.asked = '';
        ch.wanted = '';
        ch.args = null;
        ch.answer = null;
    }

    /* Ask what the cut face would be, for the Cut part or the Flat bottom part. */
    function ask(kind, phase) {
        if (!isOpen() || !hasModel()) return;
        if (!bridge('cut_preview')) { render(); return; }
        const ch = channels[kind];
        const normal = kind === 'flat' ? [0, 0, 1] : dir().normal.slice();
        const offset = kind === 'flat' ? flatHeight() : position;
        ch.wanted = logic.askKey(model, normal, offset);
        ch.args = [normal, offset];
        clearTimeout(ch.timer);
        ch.timer = setTimeout(() => send(kind), logic.delay(phase));
        renderLines();
    }

    async function send(kind) {
        const ch = channels[kind];
        if (logic.nextAsk(ch) !== 'send') return;
        const fn = bridge('cut_preview');
        if (!fn || !ch.args) return;
        const key = ch.wanted, forModel = model, mine = ch.seq;
        const [normal, offset] = ch.args;
        ch.inflight = true;
        ch.asked = key;
        let res;
        try {
            res = await fn(normal, offset);
        } catch (e) {
            res = { success: false, error: `The cut could not be measured: ${e && e.message ? e.message : e}.` };
        }
        if (mine !== ch.seq) return;                    // the card started over meanwhile
        ch.inflight = false;
        // Another model on screen since it was asked: not a word of it applies.
        if (forModel !== model) { ch.asked = ''; if (isOpen()) send(kind); return; }
        if (!res || res.stale) { ch.asked = ''; return; } // its tab was left; showing it again asks again
        if (!res.success) {
            if (logic.fits(key, ch.wanted)) {
                ch.answer = { key, error: res.error || 'The cut could not be measured. Try again.' };
                renderLines();
            } else send(kind);
            return;
        }
        take(kind, key, res, normal);
        // Moved on while this was out: ask for where it is now.
        if (!logic.fits(key, ch.wanted)) send(kind);
    }

    /* An answer: what it measured is kept for the direction it was asked about, and
       its line is shown only if it is about where the cut is now. One about where the
       cut was a moment ago is dropped: the next answer is on its way. */
    function take(kind, key, res, normal) {
        const ch = channels[kind];
        const m = logic.measure(res);
        const which = kind === 'flat' ? 'across' : logic.dirOfNormal(normal);
        if (m && which) measures[which] = m;
        if (kind === 'cut' && m && which === dir().key) {
            const was = position;
            position = position == null ? logic.halfway(m.length) : logic.clampPosition(position, m.length);
            if (was == null && logic.fits(key, ch.wanted) && Math.abs(Number(res.offset_mm) - position) < 5e-5) {
                // Halfway fell on the slider's step: this answer is about the position as it is.
                key = ch.wanted = ch.asked = logic.askKey(model, normal, position);
            } else if (was !== position) {
                // Halfway as the engine measured it, rounded to the slider's step (or
                // a position the model has shrunk from): ask about that instead.
                renderInputs();
                ask('cut', 'end');
            }
        }
        // A model thinner than the height asked: ask about the most it can take.
        if (kind === 'flat' && m && logic.askKey(model, [0, 0, 1], flatHeight()) !== key) ask('flat', 'end');
        if (logic.fits(key, ch.wanted)) ch.answer = { key, res };
        render();
        placePlane();
    }

    /* ---------- the sheet in the view ---------- */
    function placePlane() {
        const v = window.viewer;
        if (!v || !v.showCutPlane) return;
        if (!isOpen() || !hasModel()) { v.hideCutPlane(); return; }
        const which = part === 'flat' ? 'across' : dir().key;
        const m = measures[which];
        if (!m) { v.hideCutPlane(); return; }
        const flat = part === 'flat';
        const offset = flat ? flatHeight() : position;
        if (offset == null || (flat && offset <= 0)) { v.hideCutPlane(); return; }
        v.showCutPlane({
            normal: logic.dir(which).normal, low: m.low, offset,
            min: flat ? FLAT_MIN : 0, max: flat ? logic.flatMax(m.length) : m.length,
            onDrag: (o, phase) => dragged(flat ? 'flat' : 'cut', o, phase),
        });
    }

    /* The sheet was dragged in the view: the slider and the box follow. */
    function dragged(kind, offset, phase) {
        if (kind === 'flat') {
            const h = logic.clampFlat(offset, lengthOf('across'));
            if (h > 0) prefs.flat = h;
            if (phase !== 'move') savePrefs();
        } else {
            position = logic.clampPosition(offset, lengthOf(dir().key));
        }
        renderInputs();
        renderButtons();
        if (phase === 'move') placePlane();
        ask(kind, phase);
    }

    /* Which part the sheet shows: the one being worked in. */
    function setPart(kind) {
        if (part === kind) return;
        part = kind;
        placePlane();
        if (!channels[kind].answer) ask(kind, 'open');
    }

    /* ---------- drawing the card ---------- */
    function renderDirection() {
        const d = dir();
        document.querySelectorAll('#cutDir button[data-dir]').forEach(b => {
            const on = b.dataset.dir === d.key;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
        });
        $('cutPosLabel').textContent = `${d.position} (mm)`;
        $('cutPosNum').setAttribute('aria-label', `${d.position}, in millimetres`);
        const options = logic.keepOptions(d.key);
        $('cutKeepAboveText').textContent = options[1].label;
        $('cutKeepBelowText').textContent = options[2].label;
    }

    function renderInputs() {
        const L = lengthOf(dir().key);
        const slider = $('cutPos'), box = $('cutPosNum');
        if (L > 0) {
            slider.max = String(L);
            box.max = String(L);
            if (position != null) {
                slider.value = String(position);
                // Never under the fingers of someone typing: their change event writes it.
                if (document.activeElement !== box) box.value = logic.mm(position);
                slider.setAttribute('aria-valuetext', `${logic.mm(position)} mm from the ${dir().from}`);
            }
        }
        const FL = lengthOf('across');
        const top = logic.flatMax(FL);
        const h = flatHeight();
        $('cutFlat').max = String(top);
        $('cutFlatNum').max = String(top);
        if (h > 0) {
            $('cutFlat').value = String(h);
            if (document.activeElement !== $('cutFlatNum')) $('cutFlatNum').value = logic.mm(h);
            $('cutFlat').setAttribute('aria-valuetext', `${logic.mm(h)} mm off the bottom`);
        }
        if (document.activeElement !== $('cutGap')) $('cutGap').value = logic.mm(prefs.gap);
        const k = document.querySelector(`input[name="cutKeep"][value="${prefs.keep}"]`);
        if (k) k.checked = true;
        $('cutGapRow').classList.toggle('hidden', prefs.keep !== 'both');
    }

    function renderLines() {
        const missing = hasModel() && !!api() && !bridge('cut_preview');
        // The Cut part.
        const cutLine = $('cutLine');
        let said = { text: '', kind: '' };
        const ch = channels.cut;
        const L = lengthOf(dir().key);
        const problem = position != null && L > 0 ? logic.positionProblem(position, L, dir().key) : '';
        if (!hasModel()) said = { text: 'Open a model to cut it.', kind: '' };
        else if (missing) said = { text: MISSING, kind: 'warn' };
        else if (problem) said = { text: problem, kind: 'warn' };
        else if (ch.answer && ch.answer.error) said = { text: ch.answer.error, kind: 'warn' };
        else if (ch.answer && ch.answer.res) said = logic.cutLine(ch.answer.res, dir().key);
        else if (isOpen()) said = { text: 'Measuring the model…', kind: '' };
        cutLine.textContent = said.text;
        cutLine.className = `cut-line${said.kind ? ` ${said.kind}` : ''}`;
        cutLine.classList.toggle('pending', !problem && !!ch.answer && !logic.fits(ch.answer.key, ch.wanted));
        cutLine.classList.toggle('hidden', !said.text);

        // The Flat bottom part.
        const flatLine = $('cutFlatLine'), note = $('cutFlatNote');
        const fl = channels.flat;
        let flat = { text: '', note: '', kind: '' };
        const top = logic.flatMax(lengthOf('across'));
        if (!hasModel()) flat = { text: 'Open a model to give it a flat bottom.', note: '', kind: '' };
        else if (missing) flat = { text: MISSING, note: '', kind: 'warn' };
        else if (lengthOf('across') > 0 && top < FLAT_MIN) flat = { text: 'This model is too thin to cut a flat bottom off it.', note: '', kind: 'warn' };
        else if (fl.answer && fl.answer.error) flat = { text: fl.answer.error, note: '', kind: 'warn' };
        else if (fl.answer && fl.answer.res) flat = logic.flatLine(fl.answer.res);
        else if (isOpen()) flat = { text: 'Measuring the bottom…', note: '', kind: '' };
        flatLine.textContent = flat.text;
        flatLine.className = `cut-line${flat.kind ? ` ${flat.kind}` : ''}`;
        flatLine.classList.toggle('pending', !!fl.answer && !logic.fits(fl.answer.key, fl.wanted));
        flatLine.classList.toggle('hidden', !flat.text);
        note.textContent = flat.note;
        note.classList.toggle('hidden', !flat.note);
    }

    function renderButtons() {
        const ok = hasModel() && !!bridge('cut_preview');
        const L = lengthOf(dir().key), FL = lengthOf('across');
        for (const id of ['cutPos', 'cutPosNum']) $(id).disabled = !ok || !(L > 0);
        for (const id of ['cutFlat', 'cutFlatNum']) $(id).disabled = !ok || logic.flatMax(FL) < FLAT_MIN || !(FL > 0);
        document.querySelectorAll('#cutDir button, input[name="cutKeep"]').forEach(x => { x.disabled = !ok; });
        $('cutGap').disabled = !ok;
        const cut = logic.validateCut({ dir: prefs.dir, position, length: L, keep: keep(), gap: prefs.gap });
        const flat = logic.validateFlat({ height: flatHeight(), length: FL });
        $('btnCut').disabled = busy || !ok || !cut.ok || !bridge('cut_plane');
        $('btnCutFlat').disabled = busy || !ok || !flat.ok || !bridge('cut_flat_bottom');
    }

    function render() {
        renderDirection();
        renderInputs();
        renderLines();
        renderButtons();
    }

    /* ---------- errors and results ---------- */
    function clearErrors() {
        for (const id of ['cutError', 'cutFlatError']) {
            $(id).innerHTML = '';
            $(id).classList.add('hidden');
        }
    }

    function showError(kind, message) {
        const box = $(kind === 'flat' ? 'cutFlatError' : 'cutError');
        box.innerHTML = '';
        box.appendChild(el('span', null, message));
        if (logic.suggestsRepair(message) && $('btnRepair')) {
            const b = el('button', 'btn small', 'Go to Repair');
            b.type = 'button';
            b.addEventListener('click', () => {
                if (window.meshwrightPanel) window.meshwrightPanel.reveal($('btnRepair'));
                const card = $('cardRepair');
                if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
                setTimeout(() => { if ($('btnRepair')) $('btnRepair').focus({ preventScroll: true }); }, 350);
            });
            box.appendChild(el('div', 'cut-error-act')).appendChild(b);
        }
        box.classList.remove('hidden');
    }

    function clearResult() {
        const box = $('cutResult');
        if (!box) return;
        box.innerHTML = '';
        box.classList.add('hidden');
    }

    function showResult(said) {
        const box = $('cutResult');
        box.innerHTML = '';
        said.lines.forEach((line, i) => box.appendChild(el('div', i === 0 ? 'cut-result-line' : 'cut-result-line muted', line)));
        for (const note of said.notes) {
            const n = el('div', 'print-doubt cut-result-note');
            n.appendChild(el('strong', null, 'Check this. '));
            n.appendChild(document.createTextNode(note));
            box.appendChild(n);
        }
        box.classList.remove('hidden');
        if (window.meshwrightPanel) window.meshwrightPanel.reveal(box);
        box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    /* The engine's cut job ends once the cut is made, and its toast says Finished; on a
       large model the model is then measured again and redrawn for a while longer.
       Until the answer is here, that is said too (as Weld does). */
    function startChecking() {
        if (checking || !app().toast) return;
        checking = true;
        app().toast('cut-after', {
            kind: 'busy', sticky: true, title: 'Checking the cut model',
            body: 'Measuring it again and redrawing the view. A large model takes a little while.',
        });
        setTimeout(() => { if (checking) document.body.classList.add('working'); }, 0);
    }

    function stopChecking() {
        if (!checking) return;
        checking = false;
        if (app().dismissToast) app().dismissToast('cut-after');
        document.body.classList.remove('working');
    }

    /* ---------- cutting ---------- */
    async function run(kind, call, args) {
        if (busy || !bridge(call)) return;
        clearErrors();
        clearResult();
        busy = true;
        const button = $(kind === 'flat' ? 'btnCutFlat' : 'btnCut');
        const label = button.textContent;
        button.textContent = 'Cutting…';
        renderButtons();
        setStatus(kind === 'flat' ? 'Cutting a flat bottom…' : 'Cutting the model…');
        const way = prefs.dir;
        let res = null;
        try {
            res = await api()[call](...args);
        } catch (e) {
            res = { success: false, error: `Cutting stopped: ${e && e.message ? e.message : e}. Nothing was changed.` };
        } finally {
            busy = false;
            stopChecking();
            button.textContent = label;
            renderButtons();
        }
        if (res && res.stale) { setStatus('', 'ok'); return; }     // finished after its tab was left: tabs.js keeps it there
        if (!res || !res.success) {
            const why = (res && res.error) || 'The cut did not work. Nothing was changed.';
            setStatus(why, 'error', 9000);
            showError(kind, why);
            return;
        }
        if (res.unchanged) { setStatus('Nothing to change', 'ok', 2500); return; }
        // A new shape: the cut starts again from halfway along it.
        if (kind === 'cut') position = null;
        if (app().showModel && !app().showModel(res)) return;      // its tab is not on screen any more
        const said = logic.summary(res, { kind, dir: way });
        showResult(said);
        setStatus(said.status, said.kind === 'warn' ? 'rejected' : 'ok', said.kind === 'warn' ? 8000 : 5000);
    }

    function cut() {
        if (busy) return;
        const v = logic.validateCut({ dir: prefs.dir, position, length: lengthOf(dir().key), keep: keep(), gap: $('cutGap').value });
        if (!v.ok) { showError('cut', v.error); return; }
        run('cut', 'cut_plane', v.args);
    }

    function cutFlat() {
        if (busy) return;
        const v = logic.validateFlat({ height: flatHeight(), length: lengthOf('across') });
        if (!v.ok) { showError('flat', v.error); return; }
        run('flat', 'cut_flat_bottom', v.args);
    }

    /* ---------- following the model ---------- */
    /* Every model result (load, undo, any edit, a tab shown) and a model closed (null). */
    function refresh() {
        if (!$('cardCut')) return;
        if (!hasModel()) {
            model = '';
            tab = '';
            measures = {};
            position = null;
            resetChannel('cut');
            resetChannel('flat');
            clearErrors();
            clearResult();
            if (window.viewer && window.viewer.hideCutPlane) window.viewer.hideCutPlane();
            render();
            return;
        }
        const nowTab = currentTab();
        if (nowTab !== tab) {
            // Another model: nothing measured or said about the last one applies.
            measures = {};
            position = null;
            resetChannel('cut');
            resetChannel('flat');
            clearErrors();
            clearResult();
        }
        tab = nowTab;
        model = modelKey();
        // The shape may have changed: what was measured the other ways no longer holds.
        // The way now shown, and across (Flat bottom), stay until their new answers come.
        for (const key of ORDER) if (key !== dir().key && key !== 'across') delete measures[key];
        // Asked again even if the state reads the same: the shape may still have moved.
        channels.cut.asked = '';
        channels.flat.asked = '';
        render();
        placePlane();                     // where it was, until the new answer moves it
        if (isOpen()) { ask('cut', 'open'); ask('flat', 'open'); }
    }

    /* Another tab is about to show: the sheet belongs to the model that is leaving. */
    function leave() {
        if (window.viewer && window.viewer.hideCutPlane) window.viewer.hideCutPlane();
        clearTimeout(channels.cut.timer);
        clearTimeout(channels.flat.timer);
    }

    /* ---------- wiring ---------- */
    function chooseDir(key, focus) {
        if (!DIRECTIONS[key]) return;
        if (key !== prefs.dir) {
            prefs.dir = key;
            savePrefs();
            const m = measures[key];
            position = m ? logic.halfway(m.length) : null;
            channels.cut.answer = null;
        }
        setPart('cut');
        render();
        placePlane();
        ask('cut', 'end');
        if (focus) { const b = document.querySelector(`#cutDir button[data-dir="${key}"]`); if (b) b.focus(); }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardCut')) return;
        loadPrefs();

        $('cutFold').addEventListener('toggle', () => {
            if (isOpen()) {
                render();
                placePlane();
                ask('cut', 'open');
                ask('flat', 'open');
            } else {
                leave();
                renderLines();
            }
        });

        // Which part the sheet shows: the one being worked in.
        $('cutSplitPart').addEventListener('focusin', () => setPart('cut'));
        $('cutSplitPart').addEventListener('pointerdown', () => setPart('cut'));
        $('cutFlatPart').addEventListener('focusin', () => setPart('flat'));
        $('cutFlatPart').addEventListener('pointerdown', () => setPart('flat'));

        // Direction: a radio group of buttons; arrow keys move along it.
        $('cutDir').addEventListener('click', e => {
            const b = e.target.closest('button[data-dir]');
            if (b && !b.disabled) chooseDir(b.dataset.dir, false);
        });
        $('cutDir').addEventListener('keydown', e => {
            const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            const at = ORDER.indexOf(prefs.dir);
            if (step) { e.preventDefault(); chooseDir(ORDER[(at + step + ORDER.length) % ORDER.length], true); }
            else if (e.key === 'Home') { e.preventDefault(); chooseDir(ORDER[0], true); }
            else if (e.key === 'End') { e.preventDefault(); chooseDir(ORDER[ORDER.length - 1], true); }
        });

        // Where the cut goes: the slider and the box follow each other and the sheet.
        $('cutPos').addEventListener('input', () => {
            position = logic.clampPosition($('cutPos').value, lengthOf(dir().key));
            renderInputs();
            renderButtons();
            placePlane();
            ask('cut', 'input');
        });
        $('cutPos').addEventListener('change', () => ask('cut', 'end'));
        $('cutPosNum').addEventListener('input', () => {
            const v = logic.parse($('cutPosNum').value);
            if (!Number.isFinite(v)) return;
            position = logic.clampPosition(v, lengthOf(dir().key));
            $('cutPos').value = String(position);
            renderButtons();
            placePlane();
            ask('cut', 'input');
        });
        $('cutPosNum').addEventListener('change', () => {
            const v = logic.parse($('cutPosNum').value);
            if (Number.isFinite(v)) position = logic.clampPosition(v, lengthOf(dir().key));
            $('cutPosNum').value = position == null ? '' : logic.mm(position);
            renderInputs();
            renderButtons();
            placePlane();
            ask('cut', 'end');
        });

        // Which part to keep, and the gap when both are.
        document.querySelectorAll('input[name="cutKeep"]').forEach(r => r.addEventListener('change', () => {
            prefs.keep = keep();
            savePrefs();
            renderInputs();
            renderButtons();
        }));
        $('cutGap').addEventListener('change', () => {
            prefs.gap = logic.clampGap($('cutGap').value);
            savePrefs();
            $('cutGap').value = logic.mm(prefs.gap);
        });

        // Flat bottom.
        $('cutFlat').addEventListener('input', () => {
            const h = logic.clampFlat($('cutFlat').value, lengthOf('across'));
            if (h > 0) prefs.flat = h;
            renderInputs();
            renderButtons();
            placePlane();
            ask('flat', 'input');
        });
        $('cutFlat').addEventListener('change', () => { savePrefs(); ask('flat', 'end'); });
        $('cutFlatNum').addEventListener('input', () => {
            const v = logic.parse($('cutFlatNum').value);
            if (!Number.isFinite(v)) return;
            const h = logic.clampFlat(v, lengthOf('across'));
            if (h > 0) prefs.flat = h;
            $('cutFlat').value = String(h);
            renderButtons();
            placePlane();
            ask('flat', 'input');
        });
        $('cutFlatNum').addEventListener('change', () => {
            const v = logic.parse($('cutFlatNum').value);
            const h = logic.clampFlat(Number.isFinite(v) ? v : prefs.flat, lengthOf('across'));
            if (h > 0) prefs.flat = h;
            savePrefs();
            renderInputs();
            renderButtons();
            placePlane();
            ask('flat', 'end');
        });

        $('btnCut').addEventListener('click', cut);
        $('btnCutFlat').addEventListener('click', cutFlat);

        document.addEventListener('meshwright:progress', e => {
            const ev = (e && e.detail) || {};
            if (busy && (ev.operation === 'cut_plane' || ev.operation === 'cut_flat_bottom') && ev.state === 'done') startChecking();
        });
        render();
    });

    window.meshwrightCut = { logic, refresh, leave };
})();
