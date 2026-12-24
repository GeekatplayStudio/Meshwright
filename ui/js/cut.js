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
 * (cut_preview), and the card says it in words. With both parts kept, "Join the parts
 * with" adds pins (a peg on one part, a hole in the other) or dowels (holes in both,
 * the dowels printed beside the model) across the cut, so the parts line up, and
 * "Label both cut faces" cuts the same letters into both faces (engine/labels.py).
 *
 * A third has a model bigger than the printer's plate. Fit your printer asks the engine
 * (fit_plan, a quiet look) whether it fits the printer chosen in Print check, and if not
 * how it would be cut; Cut to fit cuts it into the fewest parts that each fit
 * (cut_to_fit; of a model already in parts, only those too big), lettering the cut faces
 * A, B, C... when asked, and Lay out on the plate puts the parts flat on the plate (lay_out).
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_cut_logic.cjs): the three directions and what each side is called,
 * keeping the numbers in range, where the sheet goes, when the engine is asked again,
 * what is sent, and the sentence that says what was done. Export's "Each part its own
 * object" box (app.js) asks `logic.exportParts` when to show it.
 *
 * Split a figure, in the same card, is figure_split.js: while it shows one of its cuts
 * on the sheet, placePlane leaves the sheet to it, and `place` puts this card's own
 * sheet back afterwards.
 *
 * Exposes window.meshwrightCut = { logic, refresh, leave, place, restart, gapsChanged }.
 */
(function () {
    'use strict';

    const t = (key, params) => window.t(key, params);
    // A number as the language writes it: "1.5" or "1,5"; thousands grouped.
    const local = v => String(v).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1));
    const group = n => window.meshwrightI18n.number(n, 0);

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
    // Pins and dowels across a cut (engine/connectors.py): what joins the parts, the
    // size across a pin may be (0 is Auto), the most clearance, and the printer's usual.
    const JOINS = ['none', 'pin', 'dowel', 'snap', 'ball'];
    // What each join is called in a sentence.
    const JOIN_WORD = { pin: 'pin', dowel: 'dowel', snap: 'snap pin', ball: 'ball joint' };
    const joinKey = kind => (JOIN_WORD[kind] ? kind : 'pin');
    const JOIN_MIN = 2;
    const JOIN_MAX = 20;
    const CLEARANCE_MAX = 1;
    const CLEARANCE = { fdm: 0.2, resin: 0.1 };
    // Part labels (engine/labels.py): the most characters, and the letter sizes that
    // print clearly (smaller in resin); 0 is Auto, the largest that fits the face.
    const LABEL_CHARS = 8;
    const LABEL_MAX = 40;
    const LABEL_MIN = { fdm: 5, resin: 3 };

    /* The three ways to cut. `normal` is in the engine's space (Z up); the positive
       side of it is "above". In the viewer, engine +X is to the right and engine +Y
       goes away from the camera's home view (viewer -Z): the back. */
    const DIRECTIONS = {
        across: {
            key: 'across', normal: [0, 0, 1],
            get label() { return t('cut.dir.across'); },
            get title() { return t('cut.dir.across_tip'); },
            get position() { return t('cut.across.position'); }, get from() { return t('cut.across.from'); },
            get to() { return t('cut.across.to'); }, size: 'tall',
            get above() { return t('cut.across.above'); }, get below() { return t('cut.across.below'); },
            get upper() { return t('cut.across.upper'); }, get lower() { return t('cut.across.lower'); },
            get moved() { return t('cut.across.moved'); },
        },
        side: {
            key: 'side', normal: [1, 0, 0],
            get label() { return t('cut.dir.side'); },
            get title() { return t('cut.dir.side_tip'); },
            get position() { return t('cut.side.position'); }, get from() { return t('cut.side.from'); },
            get to() { return t('cut.side.to'); }, size: 'wide',
            get above() { return t('cut.side.above'); }, get below() { return t('cut.side.below'); },
            get upper() { return t('cut.side.upper'); }, get lower() { return t('cut.side.lower'); },
            get moved() { return t('cut.side.moved'); },
        },
        front: {
            key: 'front', normal: [0, 1, 0],
            get label() { return t('cut.dir.front'); },
            get title() { return t('cut.dir.front_tip'); },
            get position() { return t('cut.front.position'); }, get from() { return t('cut.front.from'); },
            get to() { return t('cut.front.to'); }, size: 'deep',
            get above() { return t('cut.front.above'); }, get below() { return t('cut.front.below'); },
            get upper() { return t('cut.front.upper'); }, get lower() { return t('cut.front.lower'); },
            get moved() { return t('cut.front.moved'); },
        },
    };
    /* The two parts' names as each sentence needs them: `on` (a pin on the top part),
       `lay` (lay the top part on its cut face). English says them the same. */
    const sideWord = (d, which, form) => t(`cut.${d.key}.${which}_${form}`);
    const ORDER = ['across', 'side', 'front'];

    // Fit your printer (engine/fit_plate.py through fit_plan, cut_to_fit and lay_out):
    // the engine's axes, and the direction each one is called in this card.
    const AXES = ['x', 'y', 'z'];
    const AXIS_DIR = { x: 'side', y: 'front', z: 'across' };
    const PLAN_MS = 150;          // a model or printer that changes again soon is asked about once

    const round1 = v => Math.round(v * 10) / 10;

    const logic = {
        DIRECTIONS, ORDER, KEEPS, GAP_DEFAULT, GAP_MIN, GAP_MAX, FLAT_DEFAULT, FLAT_MIN, FLAT_MAX,
        SMALL_AREA, STEP, SLIDE_MS, AXES, PLAN_MS, JOINS, JOIN_MIN, JOIN_MAX, CLEARANCE_MAX,
        LABEL_CHARS, LABEL_MAX,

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

        /* A small length to a hundredth, for clearances: "0.15", "0.2", "0". */
        fine(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            return String(Math.round(v * 100) / 100);
        },

        /* "1,234 mm²", "56.3 mm²", "0.35 mm²". */
        area(value) {
            const v = Number(value);
            if (!Number.isFinite(v) || v < 0) return '?';
            let text;
            if (v >= 100) text = group(Math.round(v));
            else if (v >= 1) text = local(v.toFixed(1).replace(/\.0$/, ''));
            else if (v > 0) text = v >= 0.01 ? local(v.toFixed(2).replace(/0$/, '')) : t('cut.area_under', { value: local('0.01') });
            else text = '0';
            return t('cut.mm2', { value: text });
        },

        /* "a" or "an" before a number as it is said: an 8, an 11, an 18, an 80; a 6.5. */
        article(numberText) {
            return /^(8|11(?!\d)|18(?!\d))/.test(String(numberText)) ? 'an' : 'a';
        },

        /* A number typed in a box: "12,5" is 12.5; empty or not a number is NaN. */
        parse(text) {
            const typed = String(text == null ? '' : text).trim().replace(',', '.');
            return typed === '' ? NaN : Number(typed);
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
            if (!Number.isFinite(p)) return t('cut.pos.type', { from: d.from });
            if (p <= 1e-9) return t('cut.pos.at_end', { end: d.from });
            if (p >= L - 1e-9) return t('cut.pos.at_end', { end: d.to });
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

        /* The size across a pin or dowel, as typed: empty or 0 is Auto (value 0), else
           2 to 20 mm, to a tenth. {ok, value, error}. */
        joinSize(value) {
            const blank = value == null || (typeof value === 'string' && value.trim() === '')
                || (typeof value === 'number' && Number.isNaN(value));
            if (blank) return { ok: true, value: 0, error: '' };
            const v = typeof value === 'number' ? value : logic.parse(value);
            if (!Number.isFinite(v)) {
                return { ok: false, value: 0, error: t('cut.err.size_type') };
            }
            if (Math.abs(v) < 1e-9) return { ok: true, value: 0, error: '' };
            if (v < JOIN_MIN || v > JOIN_MAX) {
                return { ok: false, value: 0, error: t('cut.err.size_range', { min: JOIN_MIN, max: JOIN_MAX }) };
            }
            return { ok: true, value: round1(v), error: '' };
        },

        /* The clearance round a pin or dowel, as typed: empty is the printer's usual
           (value null), else 0 to 1 mm, to a hundredth. {ok, value, error}. */
        joinClearance(value) {
            const blank = value == null || (typeof value === 'string' && value.trim() === '')
                || (typeof value === 'number' && Number.isNaN(value));
            if (blank) return { ok: true, value: null, error: '' };
            const v = typeof value === 'number' ? value : logic.parse(value);
            const usual = { fdm: local(CLEARANCE.fdm), resin: local(CLEARANCE.resin) };
            if (!Number.isFinite(v)) {
                return { ok: false, value: null, error: t('cut.err.clear_type', usual) };
            }
            if (v < -1e-9 || v > CLEARANCE_MAX + 1e-9) {
                return { ok: false, value: null, error: t('cut.err.clear_range', { ...usual, max: CLEARANCE_MAX }) };
            }
            return { ok: true, value: Math.max(0, Math.round(v * 100) / 100), error: '' };
        },

        /* What an empty Clearance box means for the printer chosen in Print check. */
        clearanceUsual(technology) {
            return technology === 'resin' ? CLEARANCE.resin : CLEARANCE.fdm;
        },

        /* The same, or the gap kept from a fit test strip for this joint on this printer.
           `gaps`: {printer, by: {kind: {mm, remembered}}}, from fit_strip_current. */
        clearanceEmpty(printer, join, gaps) {
            const p = printer || {}, kept = gaps && p.id && gaps.printer === p.id ? (gaps.by || {})[join] : null;
            const mm = kept && kept.remembered && Number.isFinite(kept.mm) ? kept.mm : logic.clearanceUsual(p.technology);
            return String(Math.round(mm * 1000) / 1000);
        },

        /* The line under "Join the parts with": what the choice does, or why it cannot. */
        joinHint({ join = 'none', keep = 'both', dir = 'across' } = {}) {
            const d = logic.dir(dir);
            if (keep !== 'both') return t('cut.hint.one_part');
            const parts = { lower: sideWord(d, 'lower', 'on'), upper: sideWord(d, 'upper', 'on') };
            if (join === 'pin') return t('cut.hint.pin', parts);
            if (join === 'dowel') return t('cut.hint.dowel');
            if (join === 'snap') return t('cut.hint.snap', parts);
            if (join === 'ball') return t('cut.hint.ball', parts);
            return t('cut.hint.none');
        },

        /* The label as typed: spaces tidied, empty is Auto (the next free letter), else
           up to 8 characters. {ok, value, error}. */
        labelText(value) {
            const words = String(value == null ? '' : value).split(/\s+/).filter(Boolean).join(' ');
            if (!words) return { ok: true, value: '', error: '' };
            if ([...words].length > LABEL_CHARS) {
                return { ok: false, value: '', error: t('cut.err.label_long', { count: LABEL_CHARS }) };
            }
            return { ok: true, value: words, error: '' };
        },

        /* The smallest letters that print clearly on the printer chosen in Print check. */
        labelMin(technology) {
            return technology === 'resin' ? LABEL_MIN.resin : LABEL_MIN.fdm;
        },

        /* The letter size as typed: empty or 0 is Auto (value 0), else from the printer's
           smallest (5 mm filament, 3 mm resin) to 40 mm, to a tenth. {ok, value, error}. */
        labelSize(value, technology) {
            const blank = value == null || (typeof value === 'string' && value.trim() === '')
                || (typeof value === 'number' && Number.isNaN(value));
            if (blank) return { ok: true, value: 0, error: '' };
            const v = typeof value === 'number' ? value : logic.parse(value);
            if (!Number.isFinite(v)) {
                return { ok: false, value: 0, error: t('cut.err.letters_type') };
            }
            if (Math.abs(v) < 1e-9) return { ok: true, value: 0, error: '' };
            const least = logic.labelMin(technology);
            if (v < least - 1e-9 || v > LABEL_MAX + 1e-9) {
                return { ok: false, value: 0, error: t(technology === 'resin' ? 'cut.err.letters_range_resin' : 'cut.err.letters_range_fdm',
                    { min: least, max: LABEL_MAX }) };
            }
            return { ok: true, value: round1(v), error: '' };
        },

        /* The line under "Label both cut faces": what it does, or why it waits. */
        labelHint({ keep = 'both' } = {}) {
            if (keep !== 'both') return t('cut.label_hint.one_part');
            return t('cut.label_hint.both');
        },

        /* The line under the label boxes, for the printer chosen in Print check. */
        labelBoxHint(technology) {
            const least = logic.labelMin(technology);
            return t(technology === 'resin' ? 'cut.label_hint.boxes_resin' : 'cut.label_hint.boxes_fdm', { min: least });
        },

        /* What cut_to_fit is sent: the printer chosen in Print check, the engine's own
           build size, margin and gap, the model's unit, and labels (true) or none (null). */
        fitArgs({ printer = null, unit = 'mm', labels = false } = {}) {
            return [logic.printerArg(printer), null, null, null, unit, labels ? true : null];
        },

        /* What is remembered between visits: the direction, the part kept, the gap, the
           flat-bottom height, what joins the parts, and the labels. Never the position:
           it belongs to one model. */
        cleanPrefs(saved) {
            const s = saved && typeof saved === 'object' ? saved : {};
            const flat = logic.parse(s.flat);
            const size = logic.joinSize(s.joinSize);
            const clearance = logic.joinClearance(s.joinClearance);
            // Kept if any printer can make it; the printer chosen is checked at the cut.
            const letters = logic.labelSize(s.labelSize, 'resin');
            return {
                dir: DIRECTIONS[s.dir] ? s.dir : 'across',
                keep: KEEPS.includes(s.keep) ? s.keep : 'both',
                gap: logic.clampGap(s.gap),
                flat: Number.isFinite(flat) ? Math.min(FLAT_MAX, Math.max(FLAT_MIN, round1(flat))) : FLAT_DEFAULT,
                join: JOINS.includes(s.join) ? s.join : 'none',
                joinSize: size.ok && size.value > 0 ? size.value : '',
                joinClearance: clearance.ok && clearance.value != null ? clearance.value : '',
                joinKey: s.joinKey !== false,
                label: s.label === true,
                // Never brought back: a label typed for one cut would mark the next the same.
                labelText: '',
                labelSize: letters.ok && letters.value > 0 ? letters.value : '',
                fitLabel: s.fitLabel === true,
            };
        },

        /* "Which part to keep", worded for the direction. */
        keepOptions(dirKey) {
            const d = logic.dir(dirKey);
            return [
                { value: 'both', label: t('cut.keep_both') },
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
            const size = t(`cut.size.${d.size}`, { mm: logic.shown(preview.length_mm) });
            const a = Number(preview.area_mm2);
            if (!(a > 0)) {
                return { text: t('cut.line.misses', { size }), kind: 'warn' };
            }
            return { text: t('cut.line.face', { area: logic.area(a), size }), kind: '' };
        },

        /* The line under Flat bottom: what the model would stand on, and a gentle word
           when that is not much. */
        flatLine(preview) {
            if (!preview) return { text: '', note: '', kind: '' };
            const a = Number(preview.area_mm2);
            if (!(a > 0)) {
                return { text: t('cut.flat.misses'), note: '', kind: 'warn' };
            }
            const side = Math.sqrt(a);
            const square = logic.mm(side >= 10 ? Math.round(side) : side);
            const text = t(logic.article(square) === 'an' ? 'cut.flat.stands_an' : 'cut.flat.stands_a',
                { area: logic.area(a), square: local(square) });
            if (a < SMALL_AREA) {
                return { text, note: t('cut.flat.small'), kind: 'warn' };
            }
            return { text, note: '', kind: '' };
        },

        /* Check the Cut part and put it as cut_plane takes it:
           {ok, error, args: [normal, offset_mm, keep, gap_mm | null, connectors | null, labels | null]}.
           `join` is 'none', 'pin' or 'dowel'; `size` and `clearance` are the boxes as
           typed; `keyed` adds the smaller key pin. `label` ticks "Label both cut faces";
           `labelText` and `labelSize` are its boxes as typed, `technology` the printer's
           ('fdm' or 'resin'), which sets the smallest letters. Pins and labels are for two
           parts, so with one part kept nothing is asked for and the boxes are not looked at. */
        validateCut({ dir = 'across', position, length, keep = 'both', gap, join = 'none', size, clearance, keyed = true,
            label = false, labelText, labelSize, technology } = {}) {
            const d = logic.dir(dir);
            if (!(Number(length) > 0)) return { ok: false, error: t('cut.wait') };
            const p = Number(position);
            const problem = logic.positionProblem(p, length, d.key);
            if (problem) return { ok: false, error: problem };
            const k = KEEPS.includes(keep) ? keep : 'both';
            let connectors = null;
            if (k === 'both' && join !== 'none' && JOINS.includes(join)) {
                const s = logic.joinSize(size);
                if (!s.ok) return { ok: false, error: s.error };
                const c = logic.joinClearance(clearance);
                if (!c.ok) return { ok: false, error: c.error };
                connectors = { kind: join, diameter_mm: s.value, clearance_mm: c.value, count: keyed && join !== 'ball' ? 2 : 1 };
            }
            let labels = null;
            if (k === 'both' && label) {
                const typed = logic.labelText(labelText);
                if (!typed.ok) return { ok: false, error: typed.error };
                const h = logic.labelSize(labelSize, technology);
                if (!h.ok) return { ok: false, error: h.error };
                labels = { text: typed.value, height_mm: h.value };
            }
            return { ok: true, error: '', args: [d.normal.slice(), p, k, k === 'both' ? logic.clampGap(gap) : null, connectors, labels] };
        },

        /* "A", "A and B", "A, B and C". */
        listWords(words) {
            const w = (Array.isArray(words) ? words : []).map(String);
            if (w.length < 2) return w.join('');
            return t('cut.and', { list: w.slice(0, -1).join(', '), last: w[w.length - 1] });
        },

        /* The texts of labels the engine cut, each once, in order. */
        labelTexts(placed) {
            const seen = [];
            for (const p of Array.isArray(placed) ? placed : []) {
                const text = p && typeof p.text === 'string' ? p.text : '';
                if (text && !seen.includes(text)) seen.push(text);
            }
            return seen;
        },

        /* The engine's own notes, kept only where they are words. */
        noteList(notes) {
            return (Array.isArray(notes) ? notes : []).filter(n => typeof n === 'string' && n);
        },

        /* What the labels the engine cut say: {lines, notes}. `made` is res.cut.labels:
           {text, labels: [{text, height_mm, depth_mm, turned}], notes}. */
        labelLines(made) {
            const placed = (made && Array.isArray(made.labels) ? made.labels : []).filter(p => p && typeof p.text === 'string' && p.text);
            const lines = [];
            if (placed.length) {
                const heights = placed.map(p => Number(p.height_mm)).filter(v => v > 0);
                const depths = placed.map(p => Number(p.depth_mm)).filter(v => v > 0);
                const lo = Math.min(...heights), hi = Math.max(...heights);
                const parts = [];
                if (heights.length) {
                    parts.push(lo === hi ? t('cut.labels.letters', { mm: logic.shown(lo) })
                        : t('cut.labels.letters_range', { lo: logic.shown(lo), hi: logic.shown(hi) }));
                }
                if (depths.length) parts.push(t('cut.labels.deep', { mm: logic.shown(Math.max(...depths)) }));
                const texts = logic.listWords(logic.labelTexts(placed));
                lines.push(parts.length ? t('cut.labels.done_how', { texts, how: parts.join(', ') }) : t('cut.labels.done', { texts }));
                const turned = logic.labelTexts(placed.filter(p => p.turned));
                if (turned.length) {
                    lines.push(turned.length === 1 ? t('cut.labels.turned_one', { text: turned[0] })
                        : t('cut.labels.turned_many', { list: logic.listWords(turned) }));
                }
            }
            return { lines, notes: logic.noteList(made && made.notes) };
        },

        /* What the pins or dowels the engine added say: {lines, notes}. `con` is
           res.cut.connectors. */
        joinLines(con, dirKey) {
            const d = logic.dir(dirKey);
            const dowel = con.kind === 'dowel';
            const word = joinKey(con.kind);
            const on = { lower: sideWord(d, 'lower', 'on'), upper: sideWord(d, 'upper', 'on') };
            const lay = { lower: sideWord(d, 'lower', 'lay'), upper: sideWord(d, 'upper', 'lay') };
            if (con.kind === 'ball') {
                const ballLines = [
                    t('cut.ball.added', { ...on, ball: logic.shown(con.ball_diameter_mm || con.diameter_mm),
                        depth: logic.shown(con.socket_depth_mm || con.depth_mm), clear: logic.shownFine(con.clearance_mm) }),
                    t('cut.ball.apart', { apart: logic.shown(con.apart_mm), deg: Math.round(Number(con.tilt_deg) || 0) }),
                    t('cut.ball.slicer', lay),
                ];
                return { lines: ballLines, notes: (Array.isArray(con.notes) ? con.notes : []).filter(n => typeof n === 'string' && n) };
            }
            const n = Math.max(0, Math.round(Number(con.count) || 0));
            const across = con.keyed && Number(con.key_diameter_mm) > 0
                ? t('cut.join.across_two', { a: logic.shown(con.diameter_mm), b: logic.shown(con.key_diameter_mm) })
                : t('cut.join.across_one', { a: logic.shown(con.diameter_mm) });
            const lines = [];
            const deep = logic.shown(con.depth_mm), clear = logic.shownFine(con.clearance_mm);
            if (dowel) {
                const long = Number(con.dowel_length_mm) > 0 ? con.dowel_length_mm : 2 * Number(con.depth_mm);
                lines.push(t('cut.join.added_dowel', { count: n, across, long: logic.shown(long) }));
                lines.push(t('cut.join.dowel_holes', { deep, clear }));
            } else {
                lines.push(t(word === 'snap' ? 'cut.join.added_snap' : 'cut.join.added_pin', { count: n, across, deep, clear }));
            }
            if (con.keyed) lines.push(t(`cut.join.keyed_${word}`));
            lines.push(dowel ? t('cut.join.slicer_dowel')
                : con.kind === 'snap' ? t('cut.join.slicer_snap', lay) : t('cut.join.slicer_pin', lay));
            const without = Math.max(0, Math.round(Number(con.outlines_without) || 0));
            const notes = [];
            if (without > 0) notes.push(t(`cut.join.without_${word}`, { count: without }));
            // The engine's own notes: no room for a key pin, very thin pins.
            for (const note of Array.isArray(con.notes) ? con.notes : []) {
                if (typeof note === 'string' && note) notes.push(note);
            }
            return { lines, notes };
        },

        /* Check the Flat bottom part: {ok, error, args: [height_mm]}. */
        validateFlat({ height, length } = {}) {
            if (!(Number(length) > 0)) return { ok: false, error: t('cut.wait') };
            const top = logic.flatMax(length);
            if (top < FLAT_MIN) {
                return { ok: false, error: t('cut.flat.too_thin') };
            }
            const h = Number(height);
            const range = { min: local(FLAT_MIN), max: logic.shown(top) };
            if (!Number.isFinite(h)) return { ok: false, error: t('cut.flat.type', range) };
            if (h < FLAT_MIN - 1e-9 || h > top + 1e-9) {
                return { ok: false, error: t('cut.flat.range', range) };
            }
            return { ok: true, error: '', args: [h] };
        },

        /* An engine refusal that Repair puts right ("the model is open where the cut
           goes: run Repair first"), in English or in the person's language, where the
           engine names the card as the window does. */
        suggestsRepair(error) {
            const e = String(error || '');
            return /\brepair\b/i.test(e) || e.includes(t('engine.cut.repair_stem'));
        },

        /* What the result says: {status, lines, notes, kind}. `kind` is 'cut' or 'flat'. */
        summary(res, { kind = 'cut', dir = 'across' } = {}) {
            const cut = (res && res.cut) || {};
            const d = logic.dir(dir);
            const area = logic.area(cut.area_mm2);
            if (kind === 'flat') {
                const h = logic.shown(cut.height_mm);
                const small = Number(cut.area_mm2) > 0 && Number(cut.area_mm2) < SMALL_AREA;
                const status = t('cut.sum.flat', { h, area });
                return {
                    status, kind: small ? 'warn' : 'ok',
                    lines: [status, t('cut.sum.flat_undo')],
                    notes: small ? [t('cut.sum.flat_small')] : [],
                };
            }
            const keep = KEEPS.includes(cut.keep) ? cut.keep : 'both';
            if (keep === 'both') {
                const status = t('cut.sum.two', { upper: d.upper, gap: logic.shown(cut.gap_mm), moved: d.moved });
                const labelled = cut.labels && typeof cut.labels === 'object'
                    ? logic.labelLines(cut.labels) : { lines: [], notes: [] };
                const con = cut.connectors;
                if (con && typeof con === 'object' && JOINS.includes(con.kind) && con.kind !== 'none') {
                    const join = logic.joinLines(con, d.key);
                    const notes = [...join.notes, ...labelled.notes];
                    return {
                        status, kind: notes.length ? 'warn' : 'ok', notes,
                        lines: [
                            status,
                            t('cut.sum.closed_both', { area }),
                            ...labelled.lines,
                            ...join.lines,
                            t('cut.sum.undo'),
                        ],
                    };
                }
                return {
                    status, kind: labelled.notes.length ? 'warn' : 'ok', notes: labelled.notes,
                    lines: [
                        status,
                        t('cut.sum.closed_both', { area }),
                        ...labelled.lines,
                        t('cut.sum.glue'),
                        t('cut.sum.undo'),
                    ],
                };
            }
            const kept = keep === 'above' ? d.upper : d.lower;
            const status = t('cut.sum.kept', { kept });
            return {
                status, kind: 'ok', notes: [],
                lines: [status, t('cut.sum.closed_one', { area }), t('cut.sum.undo_other')],
            };
        },

        /* ---------------- fit your printer ---------------- */

        /* The engine's axes in the card's own direction names: x is Side to side, y is
           Front to back, z is Across. */
        axisWord(axis) {
            const key = AXIS_DIR[axis];
            return key ? DIRECTIONS[key].label.toLowerCase() : '';
        },

        /* "1 part", "4 parts". */
        count(n, word) {
            const v = Math.max(0, Math.round(Number(n) || 0));
            return `${v} ${word}${v === 1 ? '' : 's'}`;
        },

        /* "1 part", "4 parts", as the language says them. */
        parts(n) {
            return t('cut.parts', { count: Math.max(0, Math.round(Number(n) || 0)) });
        },

        /* "Laid out: 4 parts on 2 plates of the K1." */
        laidOut(parts, plates, printer) {
            const count = Math.max(0, Math.round(Number(plates) || 0));
            return t('cut.lay.done', { parts: logic.parts(parts), plates: t('cut.plates_on', { count }), printer });
        },

        /* A length or a clearance for a sentence, as the language writes it ("1,2" in Russian). */
        shown(value) {
            return local(logic.mm(value));
        },
        shownFine(value) {
            return local(logic.fine(value));
        },

        /* A plate or a model as people read its size: "256 × 256 × 256 mm". */
        size(values) {
            const v = Array.isArray(values) ? values : [];
            return v.length === 3 ? t('format.mm', { value: v.map(x => logic.shown(x)).join(' × ') }) : '';
        },

        /* How the parts are cut, from the counts along x, y and z: "side to side" when
           the cuts go one way, "(2 side to side × 2 front to back)" when they go more. */
        howCut(counts) {
            const c = Array.isArray(counts) ? counts.map(n => Math.round(Number(n) || 0)) : [];
            const ways = AXES.map((axis, i) => ({ n: c[i], word: logic.axisWord(axis) })).filter(w => w.n > 1);
            if (!ways.length) return '';
            if (ways.length === 1) return ways[0].word;
            return `(${ways.map(w => `${w.n} ${w.word}`).join(' × ')})`;
        },

        /* What is sent to fit_plan, cut_to_fit and lay_out first: the printer chosen in
           Print check ('' lets the engine use the one it last checked against). */
        printerArg(printer) {
            return printer && printer.id ? String(printer.id) : '';
        },

        /* What a fit_plan is about: the model (tab and state) and the printer. */
        fitKey(model, printerId) {
            return JSON.stringify([String(model || ''), String(printerId || '')]);
        },

        /* An engine refusal that only choosing a printer puts right: a failed answer
           ({error, error_code}) with fit_plate's code for it, whatever language its words are in. */
        needsPrinter(res) {
            return !!res && res.error_code === 'engine.fit_plate.no_printer';
        },

        /* A failed answer as the window says it. That refusal in its own words: the engine's
           "type its build size" is for its other callers (the window has no box for one). */
        printerLine(res) {
            if (!res) return '';
            return logic.needsPrinter(res) ? t('engine.fit_plate.no_printer') : String(res.error || '').trim();
        },

        /* The line under Fit your printer, from a fit_plan answer: {text, note, kind}.
           `parts_now` in the answer: how many parts the model is in (pieces that touch are one);
           `to_cut`, when it is in several: a plan for each one too big, the only ones cut. */
        planLine(plan) {
            if (!plan) return { text: '', note: '', kind: '' };
            const printer = plan.printer || t('cut.fit.printer');
            const now = Math.round(Number(plan.parts_now) || 0);
            if (plan.fits) {
                const text = now > 1 ? t('cut.plan.each_fits', { count: now, printer }) : t('cut.plan.fits', { printer });
                return { text, note: '', kind: '' };
            }
            const build = Array.isArray(plan.build_mm) ? plan.build_mm.map(Number) : [];
            const cuts = Array.isArray(plan.to_cut) ? plan.to_cut : [];
            const margin = Number(plan.margin_mm);
            // Smaller than the plate, but not with the margin kept clear at its edge.
            const tight = build.length === 3 && margin > 0 && (cuts.length ? cuts : [plan]).every(p => {
                const size = Array.isArray(p.size_mm) ? p.size_mm.map(Number) : [];
                if (size.length !== 3) return false;
                const [bs, bl] = [Math.min(build[0], build[1]), Math.max(build[0], build[1])];
                const [ms, ml] = [Math.min(size[0], size[1]), Math.max(size[0], size[1])];
                return ms <= bs && ml <= bl && size[2] <= build[2];
            });
            const plate = logic.size(build);
            const where = plate ? ` ${tight ? t('cut.plan.where_margin', { plate, margin: logic.shown(margin) }) : t('cut.plan.where', { plate })}` : '';
            if (cuts.length) {
                const n = cuts.length;
                const made = cuts.reduce((sum, p) => sum + (Math.round(Number(p.parts)) || 0), 0);
                const way = n === 1 ? logic.howCut(cuts[0].counts) : '';
                const text = t('cut.plan.some_big', { count: n, now, printer, where, into: logic.parts(made), way: way ? ` ${way}` : '' });
                return { text, note: n < now ? t('cut.plan.fit_not_cut') : '', kind: 'warn' };
            }
            const how = logic.howCut(plan.counts);
            const text = t('cut.plan.too_big', { printer, where, into: logic.parts(plan.parts), how: how ? ` ${how}` : '' });
            return { text, note: '', kind: 'warn' };
        },

        /* The line when this state is one the card made: cut to fit, or laid out. */
        recordLine(record) {
            if (!record) return { text: '', note: '', kind: '' };
            const printer = record.printer || t('cut.fit.printer');
            if (record.kind === 'layout') {
                return { text: logic.laidOut(record.parts, record.plates, printer), note: '', kind: '' };
            }
            return { text: t('cut.fit.record_cut', { parts: logic.parts(record.parts), printer }), note: '', kind: '' };
        },

        /* Which of the two buttons can be pressed. Cut to fit needs an answer that says
           the model does not fit, and not a model the card has just cut or laid out
           (its parts, spread apart, are bigger as a whole than the model was). */
        fitButtons({ hasModel = false, busy = false, plan = null, record = null, canCut = true, canLay = true } = {}) {
            const ready = !!hasModel && !busy;
            return {
                cut: ready && !!canCut && !!plan && plan.fits === false && !record,
                lay: ready && !!canLay,
            };
        },

        /* What the result of Cut to fit says: {status, lines, notes, kind}. */
        fitSummary(res) {
            const fit = (res && res.fit) || {};
            const printer = fit.printer || t('cut.fit.printer');
            const before = Math.round(Number(fit.parts_before) || 0);      // it was in parts already
            const cuts = Array.isArray(fit.to_cut) ? fit.to_cut.length : 0;
            const status = before > 1
                ? t('cut.fit.done_some', { cuts, before, parts: logic.parts(fit.parts), printer })
                : t('cut.fit.done', { parts: logic.parts(fit.parts), printer });
            const gap = Number(fit.gap_mm) > 0;
            const apart = t(`cut.fit.apart${before > 1 ? '_new' : ''}${gap ? '_gap' : ''}`, { gap: logic.shown(fit.gap_mm) });
            const lines = [status, apart];
            if (before > cuts) lines.push(t('cut.fit.already'));
            const texts = logic.labelTexts(fit.labels);
            if (texts.length) lines.push(t('cut.fit.labelled', { texts: logic.listWords(texts) }));
            lines.push(before > 1 ? t('cut.fit.undo_parts') : t('cut.sum.undo'));
            // Labels the engine found no room for, and the like: things to check.
            const notes = logic.noteList(fit.label_notes);
            return { status, kind: notes.length ? 'warn' : 'ok', notes, lines };
        },

        /* What the result of Lay out says: {status, lines, notes, kind}. */
        layoutSummary(res) {
            const lay = (res && res.layout) || {};
            const printer = lay.printer || t('cut.fit.printer');
            const parts = Math.round(Number(lay.parts) || 0);
            const plates = Math.round(Number(lay.plates) || 0);
            const turned = Math.round(Number(lay.turned) || 0);
            const status = logic.laidOut(parts, plates, printer);
            const lines = [status];
            if (turned > 0) {
                lines.push(turned === 1 && parts === 1 ? t('cut.lay.turned_it') : t('cut.lay.turned', { count: turned }));
            }
            if (plates === 2) {
                lines.push(t('cut.lay.second'));
            } else if (plates > 2) {
                lines.push(t('cut.lay.others', { count: plates - 1 }));
            }
            if (parts > 1 && plates > 1) {
                lines.push(t('cut.lay.export_plates', { count: plates }));
            } else if (parts > 1) {
                lines.push(t('cut.lay.export'));
            }
            lines.push(t('cut.lay.undo'));
            return { status, kind: 'ok', notes: [], lines };
        },

        /* Export's "Each part its own object": shown for 3MF when the model is in more
           than one piece, and sent only while it is shown and ticked. */
        exportParts({ format = '', pieces = 0, ticked = false } = {}) {
            const shown = String(format || '').toLowerCase() === '3mf' && Number(pieces) > 1;
            return { shown, send: shown && !!ticked };
        },
    };

    /* ================================================================ the card */
    if (typeof document === 'undefined') {
        window.meshwrightCut = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    let keptGaps = null;        // see gapsChanged
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const REMEMBER = 'meshwright.cut';
    const MISSING = () => t('cut.missing');
    const MISSING_FIT = () => t('cut.missing_fit');

    /* What each button does while it works, and where its refusal is said. */
    const RUNS = {
        cut: { button: 'btnCut', get doing() { return t('cut.run.cutting'); }, get status() { return t('cut.run.cutting_model'); },
            error: 'cutError', get stopped() { return t('cut.run.cut_stopped'); }, get failed() { return t('cut.run.cut_failed'); } },
        flat: { button: 'btnCutFlat', get doing() { return t('cut.run.cutting'); }, get status() { return t('cut.run.cutting_flat'); },
            error: 'cutFlatError', get stopped() { return t('cut.run.cut_stopped'); }, get failed() { return t('cut.run.cut_failed'); } },
        fit: { button: 'btnCutFit', get doing() { return t('cut.run.cutting'); }, get status() { return t('cut.run.cutting_fit'); },
            error: 'cutFitError', get stopped() { return t('cut.run.cut_stopped'); }, get failed() { return t('cut.run.cut_failed'); } },
        layout: { button: 'btnLayOut', get doing() { return t('cut.run.laying'); }, get status() { return t('cut.run.laying_parts'); },
            error: 'cutFitError', get stopped() { return t('cut.run.lay_stopped'); }, get failed() { return t('cut.run.lay_failed'); } },
    };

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
    let chosen = false;        // the person put the cut there (else it follows halfway)
    let part = 'cut';          // which part the sheet shows: 'cut' or 'flat'
    let busy = false;
    let checking = false;      // the "Checking the cut model" toast is up
    let fieldError = false;    // the Cut error box says a pin or label box holds a number out of range
    const channels = {
        cut: { timer: 0, inflight: false, asked: '', wanted: '', args: null, seq: 0, answer: null },
        flat: { timer: 0, inflight: false, asked: '', wanted: '', args: null, seq: 0, answer: null },
    };
    // Fit your printer: one fit_plan question at a time, like the cut sheet's.
    const fit = { timer: 0, inflight: false, asked: '', wanted: '', printer: '', unit: 'mm', seq: 0, answer: null };
    // States this card made (tab and state -> {kind: 'fit' | 'layout', printerId, printer,
    // parts, plates}). Its parts, spread apart, are bigger as a whole than the model was,
    // so on these the plan for the whole model would say to cut again.
    const made = new Map();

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
            res = { success: false, error: t('cut.measure_error', { error: e && e.message ? e.message : e }) };
        }
        if (mine !== ch.seq) return;                    // the card started over meanwhile
        ch.inflight = false;
        // Another model on screen since it was asked: not a word of it applies.
        if (forModel !== model) { ch.asked = ''; if (isOpen()) send(kind); return; }
        if (!res || res.stale) { ch.asked = ''; return; } // its tab was left; showing it again asks again
        if (!res.success) {
            if (logic.fits(key, ch.wanted)) {
                ch.answer = { key, error: res.error || t('cut.measure_failed') };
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

    /* ---------- fitting the printer (fit_plan) ---------- */
    /* The printer chosen in Print check, or {} before its list has arrived. */
    function printerNow() {
        const p = window.meshwrightPrinter;
        const now = p && p.current ? p.current() : null;
        return now || {};
    }

    /* What one unit of the model is, as Export's "Model made in" says: the plate is in mm. */
    function unitNow() {
        const u = $('selUnit') ? $('selUnit').value : 'mm';
        return ['mm', 'cm', 'in'].includes(u) ? u : 'mm';
    }

    /* What this card made of the model on screen, while it is for the same printer. */
    function madeNow() {
        const m = made.get(model);
        return m && m.printerId === logic.printerArg(printerNow()) ? m : null;
    }

    function remember(kind, res, printerId) {
        const said = kind === 'layout' ? res.layout : res.fit;
        if (!said) return;
        made.set(modelKey(), { kind, printerId, printer: said.printer, parts: said.parts, plates: said.plates });
        while (made.size > 40) made.delete(made.keys().next().value);
    }

    function resetFit() {
        clearTimeout(fit.timer);
        fit.seq++;
        fit.inflight = false;
        fit.asked = '';
        fit.wanted = '';
        fit.answer = null;
    }

    /* Ask whether the model fits the printer, a moment after the last change. */
    function askFit() {
        if (!isOpen() || !hasModel()) return;
        if (!bridge('fit_plan')) { renderFit(); return; }
        fit.printer = logic.printerArg(printerNow());
        fit.unit = unitNow();
        fit.wanted = `${logic.fitKey(model, fit.printer)}|${fit.unit}`;
        clearTimeout(fit.timer);
        fit.timer = setTimeout(sendFit, PLAN_MS);
        renderFit();
    }

    async function sendFit() {
        if (logic.nextAsk(fit) !== 'send') return;
        const fn = bridge('fit_plan');
        if (!fn) return;
        const key = fit.wanted, forModel = model, mine = fit.seq, printerId = fit.printer, unit = fit.unit;
        fit.inflight = true;
        fit.asked = key;
        let res;
        try {
            res = await fn(printerId, null, null, unit);
        } catch (e) {
            res = { success: false, error: t('cut.plan_error', { error: e && e.message ? e.message : e }) };
        }
        if (mine !== fit.seq) return;                   // the card started over meanwhile
        fit.inflight = false;
        if (forModel !== model) { fit.asked = ''; if (isOpen()) sendFit(); return; }
        if (!res || res.stale) { fit.asked = ''; return; } // its tab was left; showing it again asks again
        if (!logic.fits(key, fit.wanted)) { sendFit(); return; }   // the printer changed meanwhile
        fit.answer = res.success ? { key, res }
            : { key, error: res.error || t('cut.plan_failed'), error_code: res.error_code || '' };
        renderFit();
    }

    /* ---------- the sheet in the view ---------- */
    function placePlane() {
        const v = window.viewer;
        if (!v || !v.showCutPlane) return;
        // Split a figure is showing one of its cuts on the sheet (figure_split.js): it
        // hands the sheet back through `place` when that is cleared.
        const figure = window.meshwrightFigureSplit;
        if (figure && typeof figure.showing === 'function' && figure.showing()) return;
        // So is Draw cuts with the cuts in its list (draw_cuts.js): one thing shown at a time.
        const drawn = window.meshwrightDrawCuts;
        if (drawn && typeof drawn.showing === 'function' && drawn.showing()) return;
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
            chosen = true;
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
        $('cutPosLabel').textContent = t('cut.pos.label', { position: d.position });
        $('cutPosNum').setAttribute('aria-label', t('cut.pos.aria', { position: d.position }));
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
                slider.setAttribute('aria-valuetext', t('cut.pos.valuetext', { mm: logic.shown(position), from: dir().from }));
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
            $('cutFlat').setAttribute('aria-valuetext', t('cut.flat.valuetext', { mm: logic.shown(h) }));
        }
        if (document.activeElement !== $('cutGap')) $('cutGap').value = logic.mm(prefs.gap);
        const k = document.querySelector(`input[name="cutKeep"][value="${prefs.keep}"]`);
        if (k) k.checked = true;
        $('cutGapRow').classList.toggle('hidden', prefs.keep !== 'both');
        renderJoin();
    }

    /* "Join the parts with": the choice, its line, and the boxes when there is a join.
       The boxes themselves are written only when the card starts and when one is
       changed, so a number being put right is never written over. */
    function renderJoin() {
        if (!$('cutJoin')) return;
        const both = prefs.keep === 'both';
        document.querySelectorAll('#cutJoin button[data-join]').forEach(b => {
            const on = b.dataset.join === prefs.join;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
        });
        $('cutJoinHint').textContent = logic.joinHint({ join: prefs.join, keep: prefs.keep, dir: prefs.dir });
        $('cutJoinMore').classList.toggle('hidden', !both || prefs.join === 'none');
        $('cutJoinKeyText').textContent = t(`cut.join.key_${joinKey(prefs.join)}`);
        // A ball turns anyway: there is nothing to key.
        $('cutJoinKey').closest('label').classList.toggle('hidden', prefs.join === 'ball');
        $('cutJoinClear').placeholder = local(logic.clearanceEmpty(printerNow(), prefs.join, keptGaps));
        renderLabel();
    }

    /* "Label both cut faces": its line, and the boxes while it is ticked. Like the pin
       boxes, the boxes are written only when the card starts and when one is changed. */
    function renderLabel() {
        if (!$('cutLabel')) return;
        const both = prefs.keep === 'both';
        $('cutLabel').checked = !!prefs.label;
        $('cutLabelHint').textContent = logic.labelHint({ keep: prefs.keep });
        $('cutLabelMore').classList.toggle('hidden', !both || !prefs.label);
        $('cutLabelMoreHint').textContent = logic.labelBoxHint(printerNow().technology);
    }

    function writeJoinBoxes() {
        $('cutJoinSize').value = prefs.joinSize === '' ? '' : logic.mm(prefs.joinSize);
        $('cutJoinClear').value = prefs.joinClearance === '' ? '' : logic.fine(prefs.joinClearance);
        $('cutJoinKey').checked = !!prefs.joinKey;
        $('cutLabelText').value = prefs.labelText;
        $('cutLabelSize').value = prefs.labelSize === '' ? '' : logic.mm(prefs.labelSize);
        $('cutFitLabel').checked = !!prefs.fitLabel;
    }

    /* A pin box as typed; a box holding something that is not a number says so. */
    function boxText(id) {
        const box = $(id);
        return box.validity && box.validity.badInput ? '?' : box.value;
    }

    function renderLines() {
        const missing = hasModel() && !!api() && !bridge('cut_preview');
        // The Cut part.
        const cutLine = $('cutLine');
        let said = { text: '', kind: '' };
        const ch = channels.cut;
        const L = lengthOf(dir().key);
        const problem = position != null && L > 0 ? logic.positionProblem(position, L, dir().key) : '';
        if (!hasModel()) said = { text: t('cut.open_model'), kind: '' };
        else if (missing) said = { text: MISSING(), kind: 'warn' };
        else if (problem) said = { text: problem, kind: 'warn' };
        else if (ch.answer && ch.answer.error) said = { text: ch.answer.error, kind: 'warn' };
        else if (ch.answer && ch.answer.res) said = logic.cutLine(ch.answer.res, dir().key);
        else if (isOpen()) said = { text: t('cut.measuring'), kind: '' };
        cutLine.textContent = said.text;
        cutLine.className = `cut-line${said.kind ? ` ${said.kind}` : ''}`;
        cutLine.classList.toggle('pending', !problem && !!ch.answer && !logic.fits(ch.answer.key, ch.wanted));
        cutLine.classList.toggle('hidden', !said.text);

        // The Flat bottom part.
        const flatLine = $('cutFlatLine'), note = $('cutFlatNote');
        const fl = channels.flat;
        let flat = { text: '', note: '', kind: '' };
        const top = logic.flatMax(lengthOf('across'));
        if (!hasModel()) flat = { text: t('cut.flat.open_model'), note: '', kind: '' };
        else if (missing) flat = { text: MISSING(), note: '', kind: 'warn' };
        else if (lengthOf('across') > 0 && top < FLAT_MIN) flat = { text: t('cut.flat.too_thin'), note: '', kind: 'warn' };
        else if (fl.answer && fl.answer.error) flat = { text: fl.answer.error, note: '', kind: 'warn' };
        else if (fl.answer && fl.answer.res) flat = logic.flatLine(fl.answer.res);
        else if (isOpen()) flat = { text: t('cut.flat.measuring'), note: '', kind: '' };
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
        // Pins join two parts: the choice waits for Both parts.
        document.querySelectorAll('#cutJoin button').forEach(x => { x.disabled = !ok || keep() !== 'both'; });
        for (const id of ['cutJoinSize', 'cutJoinClear', 'cutJoinKey']) $(id).disabled = !ok;
        // Labels mark two faces: the box waits for Both parts too.
        $('cutLabel').disabled = !ok || keep() !== 'both';
        for (const id of ['cutLabelText', 'cutLabelSize']) $(id).disabled = !ok;
        // What was last accepted in the pin boxes: one being put right says why when it is left.
        // (The label boxes kept are good for some printer; whether the letters suit the
        // one chosen is said when Cut is pressed, so the button is not shut without a word.)
        const cut = logic.validateCut({
            dir: prefs.dir, position, length: L, keep: keep(), gap: prefs.gap,
            join: prefs.join, size: prefs.joinSize, clearance: prefs.joinClearance, keyed: prefs.joinKey,
        });
        const flat = logic.validateFlat({ height: flatHeight(), length: FL });
        $('btnCut').disabled = busy || !ok || !cut.ok || !bridge('cut_plane');
        $('btnCutFlat').disabled = busy || !ok || !flat.ok || !bridge('cut_flat_bottom');
        renderFitButtons();
    }

    /* The plan answer, when it is about the model and printer as they are now. */
    function planNow() {
        const a = fit.answer;
        return a && a.res && logic.fits(a.key, fit.wanted) ? a.res : null;
    }

    function renderFitButtons() {
        if (!$('btnCutFit')) return;
        const can = logic.fitButtons({
            hasModel: hasModel(), busy, plan: planNow(), record: madeNow(),
            canCut: !!bridge('cut_to_fit'), canLay: !!bridge('lay_out'),
        });
        $('btnCutFit').disabled = !can.cut;
        $('btnLayOut').disabled = !can.lay;
        $('cutFitLabel').disabled = !hasModel() || !bridge('cut_to_fit');
    }

    /* Fit your printer: the line that says whether the model fits, and the buttons. */
    function renderFit() {
        const line = $('cutFitLine');
        if (!line) return;
        const missing = hasModel() && !!api() && !bridge('fit_plan');
        const record = hasModel() ? madeNow() : null;
        let said = { text: '', note: '', kind: '' };
        let noPrinter = false;
        if (!hasModel()) said = { text: t('cut.fit.open_model'), note: '', kind: '' };
        else if (missing) said = { text: MISSING_FIT(), note: '', kind: 'warn' };
        else if (record) said = logic.recordLine(record);
        else if (fit.answer && fit.answer.error) {
            noPrinter = logic.needsPrinter(fit.answer);
            // No printer chosen is not a fault: said plainly, with the way to choose one.
            said = noPrinter ? { text: logic.printerLine(fit.answer), note: '', kind: '' }
                : { text: fit.answer.error, note: '', kind: 'warn' };
        } else if (fit.answer && fit.answer.res) said = logic.planLine(fit.answer.res);
        else if (isOpen()) said = { text: t('cut.fit.checking'), note: '', kind: '' };
        line.textContent = said.text;
        line.className = `cut-line${said.kind ? ` ${said.kind}` : ''}`;
        line.classList.toggle('pending', !record && !!fit.answer && !logic.fits(fit.answer.key, fit.wanted));
        line.classList.toggle('hidden', !said.text);
        const note = $('cutFitNote');
        note.textContent = said.note || '';
        note.classList.toggle('hidden', !said.note);
        const pick = $('btnFitPrinter');
        const canPick = !!(window.meshwrightPrinter && window.meshwrightPrinter.goTo);
        pick.classList.toggle('hidden', !hasModel() || missing || !canPick);
        pick.textContent = noPrinter || !printerNow().id ? t('cut.fit.choose_printer') : t('common.change_printer');
        renderFitButtons();
    }

    function render() {
        renderDirection();
        renderInputs();
        renderLines();
        renderButtons();
        renderFit();
    }

    /* ---------- errors and results ---------- */
    let saidFor = '';          // the model state the result and error boxes are about

    function clearErrors() {
        fieldError = false;
        for (const id of ['cutError', 'cutFlatError', 'cutFitError']) {
            if (!$(id)) continue;
            $(id).innerHTML = '';
            $(id).classList.add('hidden');
        }
    }

    function showError(kind, message) {
        const box = $((RUNS[kind] || RUNS.cut).error);
        box.innerHTML = '';
        box.appendChild(el('span', null, message));
        if (logic.suggestsRepair(message) && $('btnRepair')) {
            const b = el('button', 'btn small', t('plinth.go_repair'));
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
        saidFor = modelKey();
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
            n.appendChild(el('strong', null, `${t('figure.check_this')} `));
            n.appendChild(document.createTextNode(note));
            box.appendChild(n);
        }
        box.classList.remove('hidden');
        saidFor = modelKey();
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
            kind: 'busy', sticky: true, title: t('cut.checking_title'),
            body: t('figure.checking_body'),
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
        const how = RUNS[kind] || RUNS.cut;
        clearErrors();
        clearResult();
        busy = true;
        const button = $(how.button);
        const label = button.textContent;
        button.textContent = how.doing;
        renderButtons();
        setStatus(how.status);
        const way = prefs.dir;
        let res = null;
        try {
            res = await api()[call](...args);
        } catch (e) {
            res = { success: false, error: t('cut.run.stopped_error', { what: how.stopped, error: e && e.message ? e.message : e }) };
        } finally {
            busy = false;
            stopChecking();
            button.textContent = label;
            renderButtons();
        }
        if (res && res.stale) { setStatus('', 'ok'); return; }     // finished after its tab was left: tabs.js keeps it there
        const fitting = kind === 'fit' || kind === 'layout';
        if (!res || !res.success) {
            // The window has no box to type a build size in: that sentence is for assistants.
            const why = fitting ? (logic.printerLine(res) || how.failed) : ((res && res.error) || how.failed);
            setStatus(why, 'error', 9000);
            showError(kind, why);
            return;
        }
        if (res.unchanged) {
            if (fitting && res.reason) {
                // "The model already fits the …: nothing to cut." / "The parts are already laid out."
                showResult({ lines: [res.reason], notes: [] });
                setStatus(res.reason, 'ok', 4000);
            } else setStatus(t('weld.nothing'), 'ok', 2500);
            return;
        }
        // A new shape: the cut starts again from halfway along it.
        if (kind !== 'flat') { position = null; chosen = false; }
        // A typed label marked this cut; the next one goes back to the next free letter.
        if (kind === 'cut' && prefs.labelText) { prefs.labelText = ''; $('cutLabelText').value = ''; }
        if (app().showModel && !app().showModel(res)) return;      // its tab is not on screen any more
        if (fitting) {
            remember(kind, res, args[0]);
            renderFit();
        }
        const said = kind === 'fit' ? logic.fitSummary(res)
            : kind === 'layout' ? logic.layoutSummary(res)
                : logic.summary(res, { kind, dir: way });
        showResult(said);
        setStatus(said.status, said.kind === 'warn' ? 'rejected' : 'ok', said.kind === 'warn' ? 8000 : 5000);
    }

    function cut() {
        if (busy) return;
        const v = logic.validateCut({
            dir: prefs.dir, position, length: lengthOf(dir().key), keep: keep(), gap: $('cutGap').value,
            join: prefs.join, size: boxText('cutJoinSize'), clearance: boxText('cutJoinClear'), keyed: $('cutJoinKey').checked,
            label: $('cutLabel').checked, labelText: $('cutLabelText').value, labelSize: boxText('cutLabelSize'),
            technology: printerNow().technology,
        });
        if (!v.ok) { showError('cut', v.error); return; }
        // Pins and letters are sized in millimetres: say what one unit of the model is.
        // And for which printer: its lines, and the gap kept for it.
        if (v.args[4]) Object.assign(v.args[4], { scale_unit: unitNow(), printer_id: printerNow().id || '' });
        if (v.args[5]) v.args[5].scale_unit = unitNow();
        run('cut', 'cut_plane', v.args);
    }

    function cutFlat() {
        if (busy) return;
        const v = logic.validateFlat({ height: flatHeight(), length: lengthOf('across') });
        if (!v.ok) { showError('flat', v.error); return; }
        run('flat', 'cut_flat_bottom', v.args);
    }

    /* Fit your printer: the printer chosen in Print check, the engine's own margins, and
       labels A, B, C... when the box is ticked. */
    function cutToFit() {
        if (busy) return;
        run('fit', 'cut_to_fit', logic.fitArgs({ printer: printerNow(), unit: unitNow(), labels: $('cutFitLabel').checked }));
    }

    function layOut() {
        if (busy) return;
        run('layout', 'lay_out', [logic.printerArg(printerNow()), null, null, unitNow()]);
    }

    /* ---------- following the model ---------- */
    /* Every model result (load, undo, any edit, a tab shown) and a model closed (null). */
    function refresh(res) {
        if (!$('cardCut')) return;
        if (!hasModel()) {
            model = '';
            tab = '';
            measures = {};
            position = null;
            chosen = false;
            resetChannel('cut');
            resetChannel('flat');
            resetFit();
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
            chosen = false;
            resetChannel('cut');
            resetChannel('flat');
            resetFit();
            clearErrors();
            clearResult();
        }
        tab = nowTab;
        // A file opened into this tab starts its states over: what was made of the last
        // one's says nothing about it.
        if (res && /^(load|recover)/.test(String(res.operation || ''))) {
            for (const key of [...made.keys()]) if (key.startsWith(`${nowTab}#`)) made.delete(key);
        }
        const before = model;
        model = modelKey();
        // Undo, Redo or another edit changed the shape: a cut left at halfway follows it
        // (the halfway of the cut model is not the halfway of the one Undo brings back).
        if (before && before !== model && !chosen) position = null;
        // A result or a refusal is about the state it came from: after Undo, Redo or any
        // other change it no longer holds ("run Repair first" after Repair, say).
        if (saidFor && saidFor !== model) {
            clearErrors();
            clearResult();
            saidFor = '';
        }
        // The shape may have changed: what was measured the other ways no longer holds.
        // The way now shown, and across (Flat bottom), stay until their new answers come.
        for (const key of ORDER) if (key !== dir().key && key !== 'across') delete measures[key];
        // Asked again even if the state reads the same: the shape may still have moved.
        channels.cut.asked = '';
        channels.flat.asked = '';
        fit.asked = '';
        render();
        placePlane();                     // where it was, until the new answer moves it
        if (isOpen()) { ask('cut', 'open'); ask('flat', 'open'); askFit(); }
    }

    /* A new shape made elsewhere on this card (Split a figure), as after a cut here:
       the cut starts again from halfway along it. */
    function restart() {
        position = null;
        chosen = false;
    }

    /* Another tab is about to show: the sheet belongs to the model that is leaving. */
    function leave() {
        if (window.viewer && window.viewer.hideCutPlane) window.viewer.hideCutPlane();
        clearTimeout(channels.cut.timer);
        clearTimeout(channels.flat.timer);
        clearTimeout(fit.timer);
    }

    /* ---------- wiring ---------- */
    function chooseDir(key, focus) {
        if (!DIRECTIONS[key]) return;
        if (key !== prefs.dir) {
            prefs.dir = key;
            savePrefs();
            const m = measures[key];
            position = m ? logic.halfway(m.length) : null;
            chosen = false;
            channels.cut.answer = null;
        }
        setPart('cut');
        render();
        placePlane();
        ask('cut', 'end');
        if (focus) { const b = document.querySelector(`#cutDir button[data-dir="${key}"]`); if (b) b.focus(); }
    }

    /* A pin box put right: an error it raised goes. */
    function clearFieldError() {
        if (!fieldError) return;
        fieldError = false;
        $('cutError').innerHTML = '';
        $('cutError').classList.add('hidden');
    }

    function chooseJoin(key, focus) {
        if (!JOINS.includes(key)) return;
        if (key !== prefs.join) {
            prefs.join = key;
            savePrefs();
            clearFieldError();
        }
        setPart('cut');
        renderJoin();
        renderButtons();
        if (focus) { const b = document.querySelector(`#cutJoin button[data-join="${key}"]`); if (b) b.focus(); }
    }

    /* A pin box left: a good number is remembered and written back tidily (0 is Auto,
       an empty box); anything else is said in the error box and left to be put right. */
    function joinBox(id, check, key) {
        const r = check(boxText(id));
        if (!r.ok) {
            showError('cut', r.error);
            fieldError = true;
            return;
        }
        // An empty size is Auto (0); an empty clearance the printer's usual (null). A
        // clearance of 0 is a choice, kept as 0.
        prefs[key] = r.value == null || (key === 'joinSize' && r.value === 0) ? '' : r.value;
        savePrefs();
        $(id).value = prefs[key] === '' ? '' : (key === 'joinSize' ? logic.mm(prefs[key]) : logic.fine(prefs[key]));
        clearFieldError();
        renderButtons();
    }

    /* A label box left: as the pin boxes, a good entry is remembered and written back
       tidily (an empty box is Auto); anything else is said and left to be put right. */
    function labelBox(id) {
        const size = id === 'cutLabelSize';
        const r = size ? logic.labelSize(boxText(id), printerNow().technology) : logic.labelText($(id).value);
        if (!r.ok) {
            showError('cut', r.error);
            fieldError = true;
            return;
        }
        if (size) prefs.labelSize = r.value > 0 ? r.value : '';
        else prefs.labelText = r.value;
        savePrefs();
        $(id).value = size ? (prefs.labelSize === '' ? '' : logic.mm(prefs.labelSize)) : prefs.labelText;
        clearFieldError();
        renderButtons();
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardCut')) return;
        loadPrefs();
        writeJoinBoxes();

        $('cutFold').addEventListener('toggle', () => {
            if (isOpen()) {
                render();
                placePlane();
                ask('cut', 'open');
                ask('flat', 'open');
                askFit();
            } else {
                leave();
                renderLines();
                renderFit();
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
            chosen = true;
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
            chosen = true;
            $('cutPos').value = String(position);
            renderButtons();
            placePlane();
            ask('cut', 'input');
        });
        $('cutPosNum').addEventListener('change', () => {
            const v = logic.parse($('cutPosNum').value);
            if (Number.isFinite(v)) { position = logic.clampPosition(v, lengthOf(dir().key)); chosen = true; }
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
            if (prefs.keep !== 'both') clearFieldError();     // the pin boxes are put away
            renderInputs();
            renderButtons();
        }));
        $('cutGap').addEventListener('change', () => {
            prefs.gap = logic.clampGap($('cutGap').value);
            savePrefs();
            $('cutGap').value = logic.mm(prefs.gap);
        });

        // What joins the parts: a radio group of buttons, like the direction.
        $('cutJoin').addEventListener('click', e => {
            const b = e.target.closest('button[data-join]');
            if (b && !b.disabled) chooseJoin(b.dataset.join, false);
        });
        $('cutJoin').addEventListener('keydown', e => {
            const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            const at = JOINS.indexOf(prefs.join);
            if (step) { e.preventDefault(); chooseJoin(JOINS[(at + step + JOINS.length) % JOINS.length], true); }
            else if (e.key === 'Home') { e.preventDefault(); chooseJoin(JOINS[0], true); }
            else if (e.key === 'End') { e.preventDefault(); chooseJoin(JOINS[JOINS.length - 1], true); }
        });
        $('cutJoinSize').addEventListener('change', () => joinBox('cutJoinSize', logic.joinSize, 'joinSize'));
        $('cutJoinClear').addEventListener('change', () => joinBox('cutJoinClear', logic.joinClearance, 'joinClearance'));
        $('cutJoinKey').addEventListener('change', () => {
            prefs.joinKey = $('cutJoinKey').checked;
            savePrefs();
        });

        // Labels on both cut faces: the box, and its two boxes while it is ticked.
        $('cutLabel').addEventListener('change', () => {
            prefs.label = $('cutLabel').checked;
            savePrefs();
            if (!prefs.label) clearFieldError();          // the label boxes are put away
            setPart('cut');
            renderLabel();
            renderButtons();
        });
        $('cutLabelText').addEventListener('change', () => labelBox('cutLabelText'));
        $('cutLabelSize').addEventListener('change', () => labelBox('cutLabelSize'));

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

        // Fit your printer.
        $('btnCutFit').addEventListener('click', cutToFit);
        $('btnLayOut').addEventListener('click', layOut);
        $('cutFitLabel').addEventListener('change', () => {
            prefs.fitLabel = $('cutFitLabel').checked;
            savePrefs();
        });
        $('btnFitPrinter').addEventListener('click', () => {
            if (window.meshwrightPrinter && window.meshwrightPrinter.goTo) window.meshwrightPrinter.goTo();
        });
        // Another printer chosen in Print check: ask again about that one. (The event
        // also comes for a new layer height; the same printer is not asked about twice.)
        document.addEventListener('meshwright:printer', () => {
            renderJoin();                     // filament or resin: the usual clearance, the smallest letters
            gapsChanged();
            if (isOpen() && hasModel()) askFit();
            else renderFit();
        });
        // "Model made in" changed under Export: the model's size in millimetres changed with it.
        if ($('selUnit')) $('selUnit').addEventListener('change', () => { if (isOpen() && hasModel()) askFit(); });

        document.addEventListener('meshwright:progress', e => {
            const ev = (e && e.detail) || {};
            const ours = ev.operation === 'cut_plane' || ev.operation === 'cut_flat_bottom' || ev.operation === 'cut_to_fit';
            if (busy && ours && ev.state === 'done') startChecking();
        });
        render();
    });

    /* The gaps kept from fit test strips for the chosen printer: what an empty Clearance box means. */
    async function gapsChanged() {
        const p = printerNow(), a = api();
        if (!p.id || !a || typeof a.fit_strip_current !== 'function') return;
        try {
            const res = await a.fit_strip_current(p.id);
            if (!res || !res.success || printerNow().id !== p.id) return;
            keptGaps = { printer: p.id, by: res.clearances || {} };
            renderJoin();
        } catch { /* the box shows the usual; the cut says what it used */ }
    }

    window.meshwrightCut = { logic, refresh, leave, place: placePlane, restart, gapsChanged };
})();
