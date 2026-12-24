/*
 * Plinth, in Fix & shape: the model stood on a base, with a name on it if wanted
 * (engine/plinth.py, through add_plinth).
 *
 * The model sinks into the plinth (0.5 mm unless asked otherwise) and is cut flat where
 * it touched, so the two are one solid that prints in one go. The plinth is round, a rectangle, or the model's
 * own outline from above; the name goes on its top, in front of the model, or on its
 * front side, raised or engraved. With filaments chosen in Colour printing, the plinth
 * and the name can each take one of them.
 *
 * It is one Undo step. When the step on screen is itself a plinth, the button reads
 * Update plinth and the engine builds the new one in its place (the old one stays if the
 * new one cannot be made), so trying another size never puts one plinth on another. The card knows the step on
 * screen from the `operation` every model result carries, kept against the state badge:
 * any state it has not been told about is not a plinth.
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_plinth_logic.cjs).
 *
 * Exposes window.meshwrightPlinth = { logic, refresh }.
 */
(function () {
    'use strict';
    // A filament colour's name as the person reads it (colour.js: "blue" is «синий» in Russian).
    const colourWord = name => {
        const c = typeof window !== 'undefined' && window.meshwrightColour;
        return c && c.logic && typeof c.logic.colourName === 'function' ? c.logic.colourName(name) : name;
    };

    // engine/plinth.py: the shapes and letter styles, and the sizes it takes.
    const SHAPES = ['round', 'rectangle', 'outline'];
    const STYLES = ['raised', 'engraved'];
    const PLACES = ['top', 'side'];          // where the name goes: engine/plinth.py PLACES
    const MARGIN = { min: 1, max: 50, fallback: 5 };
    const HEIGHT = { min: 1, max: 50, fallback: 5 };
    const SINK = { min: 0.2, max: 20, fallback: 0.5 };   // sent as 0 when the box is empty: the engine's own
    const TEXT_MM = 6;                       // the engine's letter size when none is given
    const TEXT_MAX_MM = 40;                  // engine/labels.py MAX_HEIGHT_MM
    const TEXT_MIN = { fdm: 5, resin: 3 };   // engine/labels.py MIN_HEIGHT_MM
    const TEXT_CHARS = 24;
    const UNITS = ['mm', 'cm', 'in'];

    const RANGES = { margin: MARGIN, height: HEIGHT, sink: SINK };
    const t = (key, params) => window.t(key, params);
    // What a box wrong says, for each box: typed not a number, or out of range.
    const SIZE_WRONG = {
        margin: { type: r => t('plinth.err.margin_type', r), range: r => t('plinth.err.margin_range', r) },
        height: { type: r => t('plinth.err.height_type', r), range: r => t('plinth.err.height_range', r) },
        sink: { type: r => t('plinth.err.sink_type', r), range: r => t('plinth.err.sink_range', r) },
    };

    const trim = text => text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
    const round1 = v => Math.round(v * 10) / 10;
    /* A number as written for a box ("0.2"), with the language's own decimal mark. */
    const local = v => String(v).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1));

    const logic = {
        SHAPES, STYLES, PLACES, MARGIN, HEIGHT, SINK, TEXT_MM, TEXT_MAX_MM, TEXT_MIN, TEXT_CHARS,

        /* A number typed in a box: '' and anything not a number are NaN; a comma is a point. */
        parse(text) {
            if (typeof text === 'number') return text;
            const typed = String(text == null ? '' : text).trim().replace(',', '.');
            return typed === '' ? NaN : Number(typed);
        },

        /* 'resin' or 'fdm': filament unless the printer says resin. */
        technology(value) {
            return String(value || '').toLowerCase() === 'resin' ? 'resin' : 'fdm';
        },

        /* The smallest letters that print clearly: 5 mm in filament, 3 mm in resin. */
        textMin(technology) {
            return TEXT_MIN[logic.technology(technology)];
        },

        /* Export's "Model made in", made safe: mm, cm or in. */
        unit(value) {
            return UNITS.includes(value) ? value : 'mm';
        },

        shape(value) {
            return SHAPES.includes(value) ? value : 'round';
        },

        style(value) {
            return STYLES.includes(value) ? value : 'raised';
        },

        /* Where the name goes: 'top' (in front of the model) or 'side' (the front side). */
        place(value) {
            return PLACES.includes(value) ? value : 'top';
        },

        /* The name as it will be set: spaces tidied, as the engine tidies them. */
        cleanText(text) {
            return String(text == null ? '' : text).split(/\s+/).filter(Boolean).join(' ');
        },

        /* A margin, height or sink box ('margin', 'height' or 'sink'): {ok, value, error}.
           Empty is the usual: 5 mm, 5 mm, 0.5 mm. */
        size(value, which) {
            const range = RANGES[which] || MARGIN;
            const v = logic.parse(value);
            const wrong = SIZE_WRONG[which] || SIZE_WRONG.margin;
            const span = () => ({ min: local(range.min), max: local(range.max) });
            if (value == null || (typeof value === 'string' && value.trim() === '')) {
                return { ok: true, value: range.fallback, error: '' };
            }
            if (!Number.isFinite(v)) {
                return { ok: false, value: range.fallback, error: wrong.type(span()) };
            }
            if (v < range.min - 1e-9 || v > range.max + 1e-9) {
                return { ok: false, value: range.fallback, error: wrong.range(span()) };
            }
            return { ok: true, value: round1(v), error: '' };
        },

        /* A box left: a number brought inside the range and tidied, or the box as it was. */
        clampSize(value, which) {
            const range = RANGES[which] || MARGIN;
            const v = logic.parse(value);
            if (!Number.isFinite(v)) return null;
            return round1(Math.min(range.max, Math.max(range.min, v)));
        },

        /* The letter size box: {ok, value, error}. Empty or 0 is the usual 6 mm (sent as 0). */
        letterSize(value, technology) {
            const v = logic.parse(value);
            if (value == null || (typeof value === 'string' && value.trim() === '') || v === 0) {
                return { ok: true, value: 0, error: '' };
            }
            const least = logic.textMin(technology);
            const resin = logic.technology(technology) === 'resin';
            const span = () => ({ least: local(least), max: local(TEXT_MAX_MM) });
            if (!Number.isFinite(v)) {
                return { ok: false, value: 0, error: t('plinth.err.letters_type', span()) };
            }
            if (v < least - 1e-9 || v > TEXT_MAX_MM + 1e-9) {
                return { ok: false, value: 0, error: resin ? t('plinth.err.letters_range_resin', span()) : t('plinth.err.letters_range_fdm', span()) };
            }
            return { ok: true, value: round1(v), error: '' };
        },

        /* About how tall a plinth a name on its front side needs, in mm: the letters, 1 mm
           clear above and below, and the 1 mm chamfer (engine/plinth.py). A name reaches
           past its capitals: the dot of an i, a capital's accent, a g's tail. The shares
           are measured in the bundled font, rounded up, so this errs tall; the engine
           measures the name itself and says exactly when it does not fit. */
        sideHeight(name, letterMm) {
            const text = logic.cleanText(name);
            const size = Number(letterMm) > 0 ? Number(letterMm) : TEXT_MM;
            let top = 1.04;                                           // O and S overshoot the capitals
            if (/[ijf&()[\]{}/|$%]/.test(text)) top = 1.14;
            if ([...text].some(c => c > '\x7f' && c !== c.toLowerCase())) top = 1.34;   // É, Ä
            else if ([...text].some(c => c > '\x7f')) top = Math.max(top, 1.14);       // é, ñ
            const tail = /[gjpqy,;]/.test(text) ? 0.31 : /Q/.test(text) ? 0.1 : 0;
            return Math.ceil((size * (top + tail) + 3) * 2 - 1e-9) / 2;
        },

        /* Said beside the letter size: where the name goes and how small it can be. On the
           side, about how tall the plinth must be for this name, and what it is now when
           that is lower, so the usual 5 mm plinth is not simply refused at Add. */
        letterHint(technology, place = 'top', { name = '', letterMm = 0, height = NaN } = {}) {
            const least = logic.textMin(technology);
            const resin = logic.technology(technology) === 'resin';
            let where = t('plinth.hint.top');
            if (logic.place(place) === 'side') {
                const need = logic.sideHeight(name, letterMm);
                const now = Number(height);
                where = Number.isFinite(now) && now < need
                    ? t('plinth.hint.side_now', { need: logic.shown(need), now: logic.shown(now) })
                    : t('plinth.hint.side', { need: logic.shown(need) });
            }
            return `${where} ${resin ? t('plinth.hint.least_resin', { least: local(least) }) : t('plinth.hint.least_fdm', { least: local(least) })}`;
        },

        /* ---------- filaments ---------- */
        /* The model's filaments (its paint palette), made safe: [{slot, hex, name}], or [] when it has none. */
        palette(list) {
            if (!Array.isArray(list)) return [];
            return list.filter(e => e && Number.isInteger(Number(e.slot)) && Number(e.slot) >= 1)
                .map(e => ({
                    slot: Number(e.slot),
                    hex: /^#[0-9a-f]{6}$/i.test(String(e.hex || '')) ? String(e.hex) : '',
                    name: String(e.name || '').trim(),
                }));
        },

        hasFilaments(palette) {
            return logic.palette(palette).length > 0;
        },

        /* The choices for the plinth ('plinth') or the name ('text'): [{value, label, hex}]. */
        slotOptions(palette, which) {
            const first = which === 'text'
                ? { value: 0, label: t('plinth.slot.same'), hex: '' }
                : { value: 0, label: t('plinth.slot.model'), hex: '' };
            return [first, ...logic.palette(palette).map(e => ({
                value: e.slot,
                label: e.name ? t('plinth.slot.named', { slot: e.slot, name: colourWord(e.name) }) : t('plinth.slot.n', { slot: e.slot }),
                hex: e.hex,
            }))];
        },

        /* A slot still on offer, or 0 (the model's colour; the plinth's, for the name). */
        keepSlot(value, palette) {
            const k = Number(value);
            if (!Number.isInteger(k) || k <= 0) return 0;
            return logic.palette(palette).some(e => e.slot === k) ? k : 0;
        },

        /* The colour shown beside a choice: the filament's, or '' (the model's own colours). */
        swatch(value, palette, which, plinthSlot = 0) {
            const k = which === 'text' && !Number(value) ? Number(plinthSlot) || 0 : Number(value) || 0;
            const entry = logic.palette(palette).find(e => e.slot === k);
            return entry ? entry.hex : '';
        },

        /* ---------- the step on screen ---------- */
        /* Whether the step on screen is a plinth: `known` is {key, operation} from the last
           model result, `key` the model and state on screen now. A state the card was not
           told about is not taken for one. */
        onPlinth(known, key) {
            return !!known && !!key && known.key === key && known.operation === 'add_plinth';
        },

        buttonLabel({ plinth = false, busy = false } = {}) {
            if (busy) return plinth ? t('plinth.changing') : t('plinth.adding');
            return plinth ? t('plinth.update') : t('plinth.add');
        },

        buttonTitle(plinth) {
            return plinth ? t('plinth.update_tip') : t('plinth.add_tip');
        },

        /* The line above the button: {text, warn}. */
        stateLine({ hasModel = false, bridge = true, plinth = false } = {}) {
            if (!hasModel) return { text: t('plinth.open_model'), warn: false };
            if (!bridge) return { text: MISSING_TEXT(), warn: true };
            if (plinth) {
                return { text: t('plinth.on_plinth'), warn: false };
            }
            return { text: '', warn: false };
        },

        /* What add_plinth is sent, from the boxes: {ok, args} or {ok: false, error}. */
        validate({ shape = 'round', margin = '', height = '', sink = '', text = '', textMm = '', style = 'raised',
            plinthSlot = 0, textSlot = 0, unit = 'mm', technology = 'fdm', palette = [], replace = false, printerId = '',
            place = 'top' } = {}) {
            const m = logic.size(margin, 'margin');
            if (!m.ok) return { ok: false, error: m.error };
            const h = logic.size(height, 'height');
            if (!h.ok) return { ok: false, error: h.error };
            const blankSink = sink == null || String(sink).trim() === '';
            const k = logic.size(sink, 'sink');
            if (!k.ok) return { ok: false, error: k.error };
            const name = logic.cleanText(text);
            if (name.length > TEXT_CHARS) {
                return { ok: false, error: t('plinth.err.name_long', { n: TEXT_CHARS }) };
            }
            let letters = 0;
            if (name) {
                const size = logic.letterSize(textMm, technology);
                if (!size.ok) return { ok: false, error: size.error };
                letters = size.value;
            }
            const has = logic.hasFilaments(palette);
            const ps = has ? logic.keepSlot(plinthSlot, palette) : 0;
            const ts = has && name ? logic.keepSlot(textSlot, palette) : 0;
            return {
                ok: true,
                args: [logic.shape(shape), m.value, h.value, blankSink ? 0 : k.value, name, letters, logic.style(style), ps, ts,
                    logic.unit(unit), !!replace, String(printerId || ''), name ? logic.place(place) : 'top'],
            };
        },

        /* ---------- what is said ---------- */
        /* "37", "37.4", "1,250". */
        mm(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            return Math.abs(v) >= 1000 ? String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, ',') : trim(v.toFixed(1));
        },

        /* logic.mm as the person reads it: "37,4" and "1 250" in Russian. Boxes keep logic.mm. */
        shown(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            return Math.abs(v) >= 1000 ? window.meshwrightI18n.number(Math.round(v), 0) : local(trim(v.toFixed(1)));
        },

        /* "200 mm²", "12.5 mm²", "1,234 mm²". */
        mm2(value) {
            const v = Number(value);
            if (!Number.isFinite(v) || v < 0) return t('plinth.mm2', { n: '?' });
            const text = v < 100 ? local(trim(v.toFixed(1))) : window.meshwrightI18n.number(Math.round(v), 0);
            return t('plinth.mm2', { n: text });
        },

        /* What is said once the plinth is on: {lines, warning, status}. `replaced`: it took the
           place of another. `warning` is the engine's own sentence about how it stands (a tiny
           contact, a part hanging just above the plinth), or ''. */
        summary(plinth, replaced = false) {
            const p = plinth || {};
            const w = Number(p.width_mm), d = Number(p.depth_mm);
            const square = Number.isFinite(w) && Number.isFinite(d) && Math.abs(w - d) < 0.05;
            const size = p.shape === 'round' && square ? t('plinth.sum.across', { w: logic.shown(w) })
                : t('plinth.sum.w_by_d', { w: logic.shown(w), d: logic.shown(d) });
            const lead = p.shape === 'rectangle' ? t('plinth.sum.rectangle', { size })
                : p.shape === 'outline' ? t('plinth.sum.outline', { size })
                    : t('plinth.sum.round', { size });
            const words = { lead, height: logic.shown(p.height_mm), contact: logic.mm2(p.contact_mm2) };
            let first = replaced ? t('plinth.sum.now_on', words) : t('plinth.sum.on', words);
            const name = logic.cleanText(p.text);
            if (name) {
                const engraved = p.style === 'engraved', side = p.name_on === 'side';
                first += engraved ? (side ? t('plinth.sum.engraved_side', { name }) : t('plinth.sum.engraved_front', { name }))
                    : (side ? t('plinth.sum.raised_side', { name }) : t('plinth.sum.raised_front', { name }));
            }
            first += t('plinth.sum.undo');
            const lines = [first];
            const sink = Number(p.sink_mm);
            if (Number.isFinite(sink) && sink > 0) {
                lines.push(t('plinth.sum.sinks', { mm: logic.shown(sink) }));
            }
            const warning = typeof p.warning === 'string' ? p.warning.trim() : '';
            return { lines, warning, status: replaced ? t('plinth.changed') : t('plinth.stood') };
        },

        /* An engine refusal in words, or `fallback`. */
        errorText(res, fallback) {
            const e = res && typeof res === 'object' ? res.error : '';
            return e ? String(e) : fallback;
        },

        /* Where a refusal sends the person: 'repair', 'pieces' or ''. */
        errorAction(message) {
            const m = String(message || '');
            // The cards by name, as the engine writes them in the person's language too.
            if (/\brepair\b/i.test(m) || m.includes(t('engine.cut.repair_stem'))) return 'repair';
            if (/\bPieces\b/.test(m) || m.includes(t('card.pieces.title'))) return 'pieces';
            return '';
        },

        /* What is remembered between visits: never the name, which is about one model. */
        cleanPrefs(saved) {
            const s = saved && typeof saved === 'object' ? saved : {};
            const m = logic.size(s.margin, 'margin');
            const h = logic.size(s.height, 'height');
            const k = logic.size(s.sink, 'sink');
            const letters = logic.letterSize(s.textMm, 'resin');
            return {
                shape: logic.shape(s.shape),
                margin: m.ok ? m.value : MARGIN.fallback,
                height: h.ok ? h.value : HEIGHT.fallback,
                sink: k.ok ? k.value : SINK.fallback,
                style: logic.style(s.style),
                place: logic.place(s.place),
                textMm: letters.ok && letters.value > 0 ? letters.value : TEXT_MM,
            };
        },
    };

    const MISSING_TEXT = () => t('plinth.missing');

    /* ================================================================ the card */
    if (typeof document === 'undefined') {
        window.meshwrightPlinth = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const REMEMBER = 'meshwright.plinth';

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
    let known = null;          // {key, operation}: the step the last model result was about
    let nameFor = null;        // the tab the name box was typed for
    let lastPalette = [];      // the palette from the last model result, if Colour printing cannot say
    let busy = false;
    let checking = false;
    let saidFor = '';          // the model state the result and error boxes are about
    let drawnSlots = '';       // the filament choices drawn, so a click is never lost to a rebuild

    const hasModel = () => !!app().hasModel;

    function currentTab() {
        const tabs = window.meshwrightTabs;
        return tabs && tabs.active ? String(tabs.active) : '';
    }

    function modelKey() {
        const badge = $('stateBadge') ? $('stateBadge').textContent : '';
        return `${currentTab()}#${badge}`;
    }

    function printerNow() {
        const p = window.meshwrightPrinter;
        return (p && p.current ? p.current() : null) || {};
    }

    const unitNow = () => logic.unit($('selUnit') ? $('selUnit').value : 'mm');
    const onPlinth = () => hasModel() && logic.onPlinth(known, modelKey());

    /* The model's filaments: Colour printing's, as it holds them now (a filament added or
       recoloured there changes no geometry), else the last model result's. */
    function paletteNow() {
        if (!hasModel()) return [];
        const c = window.meshwrightColour;
        if (c && typeof c.palette === 'function') return logic.palette(c.palette());
        return logic.palette(lastPalette);
    }

    /* ---------- drawing the card ---------- */
    function renderSeg(id, attr, value) {
        document.querySelectorAll(`#${id} button[data-${attr}]`).forEach(b => {
            const on = b.dataset[attr] === value;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
        });
    }

    function fillSelect(select, options, keep) {
        select.replaceChildren(...options.map(o => {
            const opt = el('option', null, o.label);
            opt.value = String(o.value);
            return opt;
        }));
        select.value = String(keep);
    }

    function paintSwatch(id, hex) {
        const sw = $(id);
        sw.classList.toggle('none', !hex);
        sw.style.background = hex || '';
        sw.title = hex ? hex.toUpperCase() : t('plinth.own_colours');
    }

    function renderFilaments(named) {
        const palette = paletteNow();
        const has = palette.length > 0;
        $('plinthFilaments').classList.toggle('hidden', !has);
        if (!has) { drawnSlots = ''; return; }
        const sig = JSON.stringify(palette);
        if (sig !== drawnSlots) {
            drawnSlots = sig;
            fillSelect($('plinthSlot'), logic.slotOptions(palette, 'plinth'), logic.keepSlot($('plinthSlot').value, palette));
            fillSelect($('plinthTextSlot'), logic.slotOptions(palette, 'text'), logic.keepSlot($('plinthTextSlot').value, palette));
        }
        $('plinthTextSlotRow').classList.toggle('hidden', !named);
        const ps = logic.keepSlot($('plinthSlot').value, palette);
        paintSwatch('plinthSlotSwatch', logic.swatch(ps, palette, 'plinth'));
        paintSwatch('plinthTextSlotSwatch', logic.swatch($('plinthTextSlot').value, palette, 'text', ps));
    }

    function render() {
        if (!$('cardPlinth')) return;
        const can = hasModel() && !!bridge('add_plinth') && !busy;
        const plinth = onPlinth();
        const named = logic.cleanText($('plinthText').value) !== '';

        renderSeg('plinthShape', 'shape', prefs.shape);
        renderSeg('plinthStyle', 'style', prefs.style);
        renderSeg('plinthPlace', 'place', prefs.place);
        document.querySelectorAll('#plinthShape button, #plinthStyle button, #plinthPlace button').forEach(b => { b.disabled = !can; });
        for (const id of ['plinthMargin', 'plinthHeight', 'plinthSink', 'plinthText', 'plinthTextSize', 'plinthSlot', 'plinthTextSlot']) {
            $(id).disabled = !can;
        }
        $('plinthTextMore').classList.toggle('hidden', !named);
        const size = logic.letterSize($('plinthTextSize').value, 'resin');
        const tall = logic.size($('plinthHeight').value, 'height');
        $('plinthTextHint').textContent = logic.letterHint(printerNow().technology, prefs.place, {
            name: $('plinthText').value, letterMm: size.ok ? size.value : 0, height: tall.ok ? tall.value : NaN,
        });
        renderFilaments(named);

        const line = logic.stateLine({ hasModel: hasModel(), bridge: !!bridge('add_plinth'), plinth });
        $('plinthState').textContent = line.text;
        $('plinthState').classList.toggle('hidden', !line.text);
        $('plinthState').classList.toggle('warn', line.warn);

        const button = $('btnPlinth');
        button.disabled = !can;
        button.textContent = logic.buttonLabel({ plinth: busy ? button.dataset.replace === '1' : plinth, busy });
        button.title = logic.buttonTitle(plinth);
    }

    /* ---------- errors and results ---------- */
    function clearSaid() {
        for (const id of ['plinthError', 'plinthResult']) {
            $(id).replaceChildren();
            $(id).classList.add('hidden');
        }
        saidFor = '';
    }

    function goTo(cardId, focusId) {
        const card = $(cardId);
        if (!card) return;
        if (window.meshwrightPanel && window.meshwrightPanel.reveal) window.meshwrightPanel.reveal($(focusId) || card);
        card.scrollIntoView({ behavior: 'smooth', block: 'start' });
        setTimeout(() => { const f = $(focusId); if (f) f.focus({ preventScroll: true }); }, 350);
    }

    function showError(message) {
        const box = $('plinthError');
        box.replaceChildren(el('span', null, message));
        const action = logic.errorAction(message);
        if (action === 'repair' && $('btnRepair')) {
            const b = el('button', 'btn small', t('plinth.go_repair'));
            b.type = 'button';
            b.addEventListener('click', () => goTo('cardRepair', 'btnRepair'));
            box.appendChild(el('div', 'cut-error-act')).appendChild(b);
        } else if (action === 'pieces' && $('cardShells') && !$('cardShells').classList.contains('hidden')) {
            const b = el('button', 'btn small', t('plinth.go_pieces'));
            b.type = 'button';
            b.addEventListener('click', () => goTo('cardShells', 'shellList'));
            box.appendChild(el('div', 'cut-error-act')).appendChild(b);
        }
        box.classList.remove('hidden');
        saidFor = modelKey();
    }

    function showResult(said) {
        const box = $('plinthResult');
        box.replaceChildren(...said.lines.map((line, i) => el('div', i === 0 ? 'cut-result-line' : 'cut-result-line muted', line)));
        if (said.warning) {
            // Cut's idiom for something to look at before printing.
            const n = el('div', 'print-doubt cut-result-note');
            n.appendChild(el('strong', null, t('plinth.check_this') + ' '));
            n.appendChild(document.createTextNode(said.warning));
            box.appendChild(n);
        }
        box.classList.remove('hidden');
        saidFor = modelKey();
        if (window.meshwrightPanel && window.meshwrightPanel.reveal) window.meshwrightPanel.reveal(box);
        box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    /* The engine's job ends once the plinth is built; the model is then measured again and
       redrawn for a while longer on a large one. Until the answer is here, that is said. */
    function startChecking() {
        if (checking || !app().toast) return;
        checking = true;
        app().toast('plinth-after', {
            kind: 'busy', sticky: true, title: t('plinth.checking_title'),
            body: t('plinth.checking_body'),
        });
        setTimeout(() => { if (checking) document.body.classList.add('working'); }, 0);
    }

    function stopChecking() {
        if (!checking) return;
        checking = false;
        if (app().dismissToast) app().dismissToast('plinth-after');
        document.body.classList.remove('working');
    }

    /* ---------- adding the plinth ---------- */
    async function add() {
        if (busy || !hasModel()) return;
        const fn = bridge('add_plinth');
        if (!fn) { showError(MISSING_TEXT()); return; }
        const replace = onPlinth();
        const v = logic.validate({
            shape: prefs.shape, margin: $('plinthMargin').value, height: $('plinthHeight').value,
            sink: $('plinthSink').value,
            text: $('plinthText').value, textMm: $('plinthTextSize').value, style: prefs.style,
            plinthSlot: $('plinthSlot').value, textSlot: $('plinthTextSlot').value, unit: unitNow(),
            technology: printerNow().technology, palette: paletteNow(), replace,
            printerId: printerNow().id || '',   // the printer the letter size was checked for
            place: prefs.place,
        });
        clearSaid();
        if (!v.ok) { showError(v.error); return; }
        busy = true;
        $('btnPlinth').dataset.replace = replace ? '1' : '';
        render();
        setStatus(replace ? t('plinth.changing') : t('plinth.adding'));
        let res = null;
        try {
            res = await fn(...v.args);
        } catch (e) {
            res = { success: false, error: t('plinth.add_error', { error: e && e.message ? e.message : e }) };
        } finally {
            busy = false;
            stopChecking();
            render();
        }
        if (res && res.stale) { setStatus('', 'ok'); return; }     // finished after its tab was left: tabs.js keeps it there
        if (!res || !res.success) {
            const why = logic.errorText(res, t('plinth.add_failed'));
            setStatus(why, 'error', 9000);
            showError(why);
            return;
        }
        if (app().showModel && !app().showModel(res)) return;      // its tab is not on screen any more
        const said = logic.summary(res.plinth, replace);
        showResult(said);
        if (said.warning) setStatus(said.warning, 'rejected', 9000);
        else setStatus(said.status, 'ok', 5000);
    }

    /* ---------- following the model ---------- */
    /* Every model result (load, undo, any edit, a turn, a tab shown) and a model closed (null). */
    function refresh(res) {
        if (!$('cardPlinth')) return;
        if (!hasModel()) {
            known = null;
            lastPalette = [];
            clearSaid();
            render();
            return;
        }
        const key = modelKey();
        // The name and its filaments are about one model: another tab, or a file opened,
        // starts them afresh (a plinth called "Hero" is not wanted on the next model).
        const tab = currentTab();
        if ((nameFor !== null && nameFor !== tab) || (res && /^(load|recover)/.test(String(res.operation || '')))) {
            if ($('plinthText')) $('plinthText').value = '';
            if ($('plinthSlot')) $('plinthSlot').value = '0';
            if ($('plinthTextSlot')) $('plinthTextSlot').value = '0';
        }
        nameFor = tab;
        if (res && res.operation) known = { key, operation: String(res.operation) };
        if (res && 'colours' in res) {
            const c = res.colours;
            lastPalette = (c && c.paint && Array.isArray(c.paint.palette)) ? c.paint.palette : [];
        }
        // A result or a refusal is about the state it came from: after Undo, Redo or any
        // other change it no longer holds.
        if (saidFor && saidFor !== key) clearSaid();
        render();
    }

    /* ---------- wiring ---------- */
    function chooseSeg(id, attr, list, key, focus) {
        if (!list.includes(key)) return;
        prefs[attr] = key;
        savePrefs();
        render();
        if (focus) { const b = document.querySelector(`#${id} button[data-${attr}="${key}"]`); if (b) b.focus(); }
    }

    function wireSeg(id, attr, list) {
        $(id).addEventListener('click', e => {
            const b = e.target.closest(`button[data-${attr}]`);
            if (b && !b.disabled) chooseSeg(id, attr, list, b.dataset[attr], false);
        });
        $(id).addEventListener('keydown', e => {
            const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            const at = list.indexOf(prefs[attr]);
            if (step) { e.preventDefault(); chooseSeg(id, attr, list, list[(at + step + list.length) % list.length], true); }
            else if (e.key === 'Home') { e.preventDefault(); chooseSeg(id, attr, list, list[0], true); }
            else if (e.key === 'End') { e.preventDefault(); chooseSeg(id, attr, list, list[list.length - 1], true); }
        });
    }

    function sizeBox(id, which) {
        const v = logic.clampSize($(id).value, which);
        if (v == null) return;                       // said at Add, where it can be put right
        prefs[which] = v;
        savePrefs();
        $(id).value = logic.mm(v);
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardPlinth')) return;
        loadPrefs();
        $('plinthMargin').value = logic.mm(prefs.margin);
        $('plinthHeight').value = logic.mm(prefs.height);
        $('plinthSink').value = logic.mm(prefs.sink);
        $('plinthTextSize').value = logic.mm(prefs.textMm);

        wireSeg('plinthShape', 'shape', SHAPES);
        wireSeg('plinthStyle', 'style', STYLES);
        wireSeg('plinthPlace', 'place', PLACES);
        $('plinthMargin').addEventListener('change', () => sizeBox('plinthMargin', 'margin'));
        $('plinthHeight').addEventListener('change', () => sizeBox('plinthHeight', 'height'));
        // The hint for a name on the side follows the height and the letter size as they are typed.
        $('plinthHeight').addEventListener('input', render);
        $('plinthTextSize').addEventListener('input', render);
        $('plinthSink').addEventListener('change', () => sizeBox('plinthSink', 'sink'));
        $('plinthTextSize').addEventListener('change', () => {
            const size = logic.letterSize($('plinthTextSize').value, 'resin');
            if (size.ok && size.value > 0) { prefs.textMm = size.value; savePrefs(); $('plinthTextSize').value = logic.mm(size.value); }
        });
        // The letter settings and the name's filament show once there is a name.
        $('plinthText').addEventListener('input', render);
        $('plinthText').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); add(); } });
        $('plinthSlot').addEventListener('change', render);
        $('plinthTextSlot').addEventListener('change', render);
        $('btnPlinth').addEventListener('click', add);
        $('plinthFold').addEventListener('toggle', render);

        // Any change of state shows in the badge, including ones that come by no model
        // result (a filament added in Colour printing): the button follows it.
        if ($('stateBadge') && typeof MutationObserver === 'function') {
            new MutationObserver(() => render()).observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
        // Another printer in Print check: another smallest letter size.
        document.addEventListener('meshwright:printer', render);
        document.addEventListener('meshwright:progress', e => {
            const ev = (e && e.detail) || {};
            if (busy && ev.operation === 'add_plinth' && ev.state === 'done') startChecking();
        });
        render();
    });

    window.meshwrightPlinth = { logic, refresh };
})();
