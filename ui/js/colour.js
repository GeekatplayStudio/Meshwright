/*
 * The colour printing panel: reducing a model's colours to the filaments a
 * multi-filament printer holds. This file also runs the Wall thickness card
 * (checking and thickening walls), which has its own card in the panel because
 * thin walls matter to every print, coloured or not; its ids keep their colour-
 * names, and a failure there is reported in that card, not this one.
 *
 * Shut by default. Most people print in one colour, and the few with an AMS or a
 * tool changer want this every time — so the card remembers being opened, and
 * remembers the choices made in it.
 *
 * The engine does the work and keeps the result as part of the model's state, so
 * undo, redo and repair carry the paint along. This panel only asks, shows the
 * answer, and follows every model result through refresh(res). Which filament goes
 * in which slot matters more than anything else here: the exported 3MF paints with
 * the slicer's filament 1, 2, 3…, so the order is said in words, not left to a list.
 *
 * Once a model is painted, three tools change it by hand, each shut until wanted:
 * the model's own colours as a list of chips to send to filaments, a colour range
 * (hue, how strong, how bright) sent to one filament, and a brush that paints on
 * the model itself. Every edit is one engine call and one undo step, and the
 * camera stays where it is when its answer arrives.
 */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const viewer = () => window.viewer || null;
    const REMEMBER_OPEN = 'meshwright.colour.open';
    const REMEMBER = 'meshwright.colour.choices';
    // Spools listed under "Only use filaments I own": the engine takes as many as it can
    // make filaments (engine/colour_service.py MAX_COUNT).
    const MAX_OWNED = 32;
    const MODES = ['families', 'closest', 'primary'];
    const RANGE = { hueOn: true, hue: [330, 30], sat: [25, 100], bright: [0, 100] };
    const DEFAULTS = {
        count: 4, mode: 'families', detail: 0.8, ownedOnly: false, owned: [], ownedOpen: false,
        range: RANGE, brushSize: 2, brushMode: 'paint', brushLimit: 'all',
        open: { swatches: false, range: false, brush: false, tools: false },
    };
    // Ready-made ranges for the colour range tool. Hue in degrees as a colour picker
    // shows it; strength and brightness in percent.
    const PRESETS = {
        reds:    { hueOn: true, hue: [330, 20], sat: [45, 100], bright: [15, 100] },
        yellows: { hueOn: true, hue: [20, 70], sat: [45, 100], bright: [15, 100] },
        greens:  { hueOn: true, hue: [70, 170], sat: [45, 100], bright: [10, 100] },
        blues:   { hueOn: true, hue: [170, 260], sat: [45, 100], bright: [10, 100] },
        purples: { hueOn: true, hue: [260, 330], sat: [45, 100], bright: [10, 100] },
        whites:  { hueOn: false, hue: [0, 360], sat: [0, 20], bright: [75, 100] },
        darks:   { hueOn: false, hue: [0, 360], sat: [0, 100], bright: [0, 22] },
    };
    // Where the paint is in an edit's answer is the only thing that changed: keep the
    // camera, and let the viewer keep its search tree for the same triangles.
    const PAINT_VIEW = { keepView: true, paintOnly: true };
    // Offered in turn when someone adds a spool, so each new row starts different.
    const STARTERS = ['#ffffff', '#000000', '#d22b2b', '#1e5bc6', '#f5c518', '#2e9d4b', '#8a8f98', '#f07c1a'];
    const MISSING = 'This copy of Meshwright cannot do colour printing yet: its desktop part is older '
        + 'than this window. Close Meshwright and run install.bat again to bring both up to date.';

    // Filaments against the printer (filaments.js): count buttons, warnings, the report.
    const FL = () => (window.meshwrightFilaments && window.meshwrightFilaments.logic) || null;
    const MAX_COUNT = 32;              // engine/filament_colours.py MAX_FILAMENTS
    const NO_PRINTER_TOP = 7;          // the buttons offered before a printer is known
    const CHANGES_WAIT_MS = 300;

    // Use CMYK (mix.js): mixing each colour from a few filaments, previewed here and
    // saved by Export the mix.
    const MX = () => (window.meshwrightMix && window.meshwrightMix.logic) || null;
    const MIX_WAIT_MS = 150;
    const MIX_MISSING = 'This copy of Meshwright cannot preview mixed colours yet: its desktop part is older '
        + 'than this window. Close Meshwright and run install.bat again to bring both up to date.';
    let mixAnswer = null;     // {mix, key}: the last answer, and the colours and inks it is about
    let mixAsked = '';        // what was last asked, so the same question is not asked twice
    let mixSeq = 0;
    let mixTimer = 0;
    let mixError = '';
    let mixView = 'asked';    // what the viewport shows while mixing is on: asked, ideal or reach
    // Export the mix: which save is under way ('mixed', 'card' or ''), the result box
    // of each tab's last one (mix.js exportResult; '' is the calibration card, which is
    // of no model) and why the last one failed.
    let mixExporting = '';
    const mixExportResults = new Map();
    let mixExportSeq = 0;
    const MIX_EXPORT_RESULTS = 16;   // tabs whose result is kept; the oldest goes first
    let mixExportError = '';
    let mixExportErrorTab = '';  // the tab whose save failed ('' for the card, which is of no model)
    let mixExportDrawn = null;   // the result the box was last built for: rebuilt only when it changes
    const MIX_EXPORT_MISSING = 'This copy of Meshwright cannot export mixed colours yet: its desktop part is older '
        + 'than this window. Close Meshwright and run install.bat again to bring both up to date.';
    // The tools of the printer chosen in Print check (cmyk_tools), whose Colour tools are
    // the inks while one is chosen. {printerId, tools (as shown), confirmed (as the engine
    // last kept them), custom, warnings, loading, saving, failed}; null until asked.
    let toolsState = null;
    let toolsSeq = 0;
    let toolsError = '';
    let toolsRevert = false;  // the next row render puts every swatch back, even the focused one
    let toolsSent = Promise.resolve();   // set_cmyk_tools calls, one at a time in the order made

    let prefs = { ...DEFAULTS };
    let colours = null;       // the engine's colour summary for the current state
    let stateNow = null;      // the model state the panel is showing, and its tab
    let tabNow = null;
    let shownTop = 0;         // the highest count + has offered, while on this printer
    let countPrinter;         // the printer the count buttons were last laid out for
    let busy = false;
    let keepWalls = false;    // the next refresh comes from this panel and leaves the geometry alone
    let takeOver = false;     // the next refresh should put the paint on screen over the piece colours
    let wallsThin = false;    // the last wall check, on this geometry, found walls too thin
    let liveFrame = 0;
    // The hand tools.
    // The filament each tool sends to; 0 = put back. `replace` is the one Replace colour takes away.
    const target = { swatch: 1, range: 1, brush: 1, replace: 2 };
    let picked = new Set();   // ids of the model colours selected in the list
    let pickedFrom = '';      // which colour list those ids belong to
    let brushOn = false;
    let painting = false;     // brush strokes are with the engine
    const strokes = [];       // strokes made while an earlier one is still being painted

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const mm = v => (v == null ? 'could not be measured' : `${Number(v).toFixed(2)} mm`);
    const limitText = v => `${Number(v).toFixed(2).replace(/0$/, '')} mm`;
    const pct = share => {
        const p = Number(share || 0) * 100;
        if (p === 0) return '0%';
        if (p > 0 && p < 0.1) return 'under 0.1%';
        return `${p < 10 ? p.toFixed(1) : Math.round(p)}%`;
    };
    const HEX = /^#[0-9a-f]{6}$/i;
    const cleanHex = h => (HEX.test(String(h || '')) ? String(h).toLowerCase() : '#808080');

    /* ---------- the rules, kept apart from the page so they can be tested ---------- */
    const clampInt = (v, lo, hi, fallback) => {
        const n = Math.round(Number(v));
        return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : fallback;
    };
    const logic = {
        /* The brush radius in model units, from a size given as a percentage of the
           model's largest side. Models come in any unit — a figure 0.15 units tall is
           common — so a size in millimetres would mean nothing. */
        brushRadius(percent, modelSize) {
            const p = Math.min(15, Math.max(0.5, Number(percent) || 2));
            const size = Number(modelSize);
            return Number.isFinite(size) && size > 0 ? size * p / 100 : 0;
        },

        /* One step of [ ] or the Shift-wheel: half a percent while the brush is small, where
           half a percent is a visible change, a whole percent once it is large. Always lands
           on the slider's own half-percent grid and inside its 0.5-15 range. */
        brushStep(percent, direction) {
            const p = Math.min(15, Math.max(0.5, Number(percent) || 2));
            const dir = Math.sign(Number(direction) || 0);
            if (!dir) return p;
            const step = (dir > 0 ? p >= 3 : p > 3) ? 1 : 0.5;
            const next = Math.round((p + dir * step) * 2) / 2;
            return Math.min(15, Math.max(0.5, next));
        },

        /* A hue inside a clockwise range that may wrap through red: [330, 30] holds 350 and 10. */
        inHue(hue, from, to) {
            const h = ((Number(hue) % 360) + 360) % 360;
            if (from <= to) return h >= from && h <= to;
            return h >= from || h <= to;
        },

        /* A range as the engine's `only`, or null when it lets every colour through. */
        rangeOnly(range) {
            const r = range || RANGE;
            const only = {};
            if (r.hueOn) only.hue = [clampInt(r.hue[0], 0, 360, 0), clampInt(r.hue[1], 0, 360, 360)];
            const pair = (v, fb) => {
                const a = clampInt(v && v[0], 0, 100, fb[0]), b = clampInt(v && v[1], 0, 100, fb[1]);
                return [Math.min(a, b), Math.max(a, b)];
            };
            const sat = pair(r.sat, [0, 100]), bright = pair(r.bright, [0, 100]);
            if (sat[0] > 0 || sat[1] < 100) only.saturation = sat;
            if (bright[0] > 0 || bright[1] < 100) only.brightness = bright;
            return Object.keys(only).length ? only : null;
        },

        /* Whether one entry of the colour list falls inside a range. Only an estimate
           for the model: a list entry is the average of many faces. */
        swatchInRange(swatch, range) {
            const only = logic.rangeOnly(range);
            if (!only) return true;
            const s = Number(swatch.saturation), b = Number(swatch.brightness), h = Number(swatch.hue);
            if (only.hue && (!(s > 0) || !logic.inHue(h, only.hue[0], only.hue[1]))) return false;
            if (only.saturation && (s < only.saturation[0] || s > only.saturation[1])) return false;
            if (only.brightness && (b < only.brightness[0] || b > only.brightness[1])) return false;
            return true;
        },

        /* The `only` for a brush stroke, from the "Only paint over" choice.
           Returns {only} (null for everything) or {problem} saying what to do instead. */
        brushOnly(limit, { range, swatches, filaments }) {
            if (!limit || limit === 'all') return { only: null };
            if (limit === 'range') {
                const only = logic.rangeOnly(range);
                return only ? { only } : { problem: 'The colour range takes in every colour, so it limits nothing. '
                    + 'Narrow it under Colour range, or set "Only paint over" to everything.' };
            }
            if (limit === 'swatches') {
                const ids = [...(swatches || [])].map(Number).filter(n => n > 0).sort((a, b) => a - b);
                return ids.length ? { only: { swatches: ids } } : { problem: 'No model colours are selected. '
                    + 'Select some under Model colours → filaments, or set "Only paint over" to everything.' };
            }
            const m = /^f:(\d+)$/.exec(String(limit));
            if (m) {
                const n = Number(m[1]);
                return n >= 1 && n <= filaments ? { only: { filament: n } }
                    : { problem: 'That filament is gone (the filaments were numbered afresh). Choose again under "Only paint over".' };
            }
            return { only: null };
        },

        /* The `only` for a Replace colour stroke: the brush changes nothing but faces
           printed in filament `from`. Returns {only} or {problem} saying what to do. */
        replaceOnly(from, to, filaments) {
            const f = Number(from), t = Number(to);
            if (!(Number.isInteger(f) && f >= 1 && f <= filaments)) {
                return { problem: 'Choose the colour to replace, under Replace.' };
            }
            if (f === t) {
                return { problem: 'Replace and With are the same colour, so nothing would change. '
                    + 'Choose a different colour under With.' };
            }
            return { only: { filament: f } };
        },

        /* The colour list in an order that reads like a colour wheel: colours by hue in
           20-degree steps, lightest first within each; greys, white and black last. */
        sortSwatches(list) {
            const grey = s => !(Number(s.saturation) >= 12);
            return [...(list || [])].sort((a, b) => {
                const ga = grey(a), gb = grey(b);
                if (ga !== gb) return ga ? 1 : -1;
                if (!ga) {
                    const ba = Math.floor((Number(a.hue) % 360) / 20), bb = Math.floor((Number(b.hue) % 360) / 20);
                    if (ba !== bb) return ba - bb;
                }
                return (Number(b.brightness) - Number(a.brightness)) || (Number(a.id) - Number(b.id));
            });
        },

        /* The one switch for colours in the viewport. It shows the filaments once the
           colours are reduced, and before that the colours the model came with, if any. */
        viewSwitch(hasPaint, hasOwn) {
            if (hasPaint) return { enabled: true, shows: 'paint', label: 'Show filament colours in the viewport' };
            if (hasOwn) return { enabled: true, shows: 'own', label: 'Show the model\'s colours in the viewport' };
            return { enabled: false, shows: null, label: 'Show filament colours in the viewport' };
        },

        /* Whether a new state ticks the switch: a file just opened, new paint, or the
           paint taken off (the model's own colours come back). Anything else leaves
           it as the person set it. */
        showsAfter(operation, hadPaint, hasPaint) {
            return /^(load|recover)/.test(String(operation || '')) || !!hadPaint !== !!hasPaint;
        },

        /* A remembered range, made safe to use. */
        cleanRange(r) {
            const src = r && typeof r === 'object' ? r : RANGE;
            const pair = (v, lo, hi, fb) => [clampInt(v && v[0], lo, hi, fb[0]), clampInt(v && v[1], lo, hi, fb[1])];
            return {
                hueOn: src.hueOn !== false,
                hue: pair(src.hue, 0, 360, RANGE.hue),
                sat: pair(src.sat, 0, 100, RANGE.sat),
                bright: pair(src.bright, 0, 100, RANGE.bright),
            };
        },
    };

    /* A bridge method, or null when this desktop build does not have it. */
    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    const paint = () => (colours && colours.paint) || null;
    const palette = () => (paint() && paint().palette) || [];
    // The colours the model came with, one per face, before any reducing.
    const own = () => (colours && Array.isArray(colours.own) && colours.own.length ? colours.own : null);
    const viewSwitch = () => logic.viewSwitch(!!paint(), !!own());
    const hasModel = () => !!app().hasModel;

    /* ---------- remembered choices ---------- */
    function loadPrefs() {
        try {
            const saved = JSON.parse(localStorage.getItem(REMEMBER) || '{}');
            prefs = { ...DEFAULTS, ...saved };
        } catch { prefs = { ...DEFAULTS }; }
        prefs.count = Math.min(MAX_COUNT, Math.max(2, Math.round(Number(prefs.count)) || 4));
        if (!MODES.includes(prefs.mode)) prefs.mode = 'families';
        if (prefs.priority !== 'difference') prefs.priority = 'area';
        prefs.detail = clampDetail(prefs.detail);
        prefs.owned = (Array.isArray(prefs.owned) ? prefs.owned : []).filter(h => HEX.test(h)).slice(0, MAX_OWNED);
        prefs.range = logic.cleanRange(prefs.range);
        prefs.brushSize = Math.min(15, Math.max(0.5, Math.round((Number(prefs.brushSize) || 2) * 2) / 2));
        if (!['paint', 'replace', 'fill'].includes(prefs.brushMode)) prefs.brushMode = 'paint';
        // A filament number belongs to one painting; only the kinds of limit carry over.
        if (!['all', 'range', 'swatches'].includes(prefs.brushLimit)) prefs.brushLimit = 'all';
        const open = prefs.open && typeof prefs.open === 'object' ? prefs.open : {};
        prefs.open = { swatches: !!open.swatches, range: !!open.range, brush: !!open.brush, tools: !!open.tools };
        // Use CMYK and the inks loaded for it; which view was showing is not kept.
        const mixSaved = prefs.mix && typeof prefs.mix === 'object' ? prefs.mix : {};
        // Export the mix: the layer heights and the backing, kept with the rest.
        prefs.mix = { on: !!mixSaved.on, inks: MX() ? MX().cleanInks(mixSaved.inks) : [],
            ...(MX() ? MX().cleanExport(mixSaved) : {}) };
    }
    function savePrefs() {
        try { localStorage.setItem(REMEMBER, JSON.stringify(prefs)); } catch { /* a preference, not a requirement */ }
    }
    function clampDetail(v) {
        const n = parseFloat(v);
        if (!Number.isFinite(n)) return 0.8;
        return Math.round(Math.min(5, Math.max(0, n)) * 10) / 10;
    }

    /* ---------- the choices ---------- */
    /* The printer chosen in Print check, or null before the list has arrived. */
    const printerNow = () => (window.meshwrightPrinter && window.meshwrightPrinter.current
        ? window.meshwrightPrinter.current() : null);
    /* How many filaments it holds, for the count: 0 when that does not apply (none yet, resin). */
    function printerHolds() {
        const p = printerNow();
        return p && p.technology !== 'resin' ? Number(p.holds) || 1 : 0;
    }

    function countChoices() {
        const holds = printerHolds();
        if (FL()) return FL().countChoices(holds || NO_PRINTER_TOP, prefs.count, shownTop);
        const top = Math.min(MAX_COUNT, Math.max(2, holds || NO_PRINTER_TOP, prefs.count, shownTop));
        return { choices: Array.from({ length: top - 1 }, (_, i) => i + 2), top, more: top < MAX_COUNT };
    }

    /* The count buttons follow the printer. Rebuilt only when the choices change, so a
       click never lands on a button that has just been replaced. */
    function renderCount() {
        const box = $('colourCount');
        const { choices, top, more } = countChoices();
        const sig = choices.join(',');
        if (box.dataset.sig !== sig) {
            box.innerHTML = '';
            // Up to eight to a row; a second row starts with its own left edge.
            const cols = Math.min(choices.length, 8);
            box.style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
            choices.forEach((n, i) => {
                const b = document.createElement('button');
                b.type = 'button';
                b.dataset.count = n;
                b.setAttribute('role', 'radio');
                b.textContent = n;
                if (i % cols === 0 && i > 0) b.classList.add('row-start');
                if (i >= cols) b.classList.add('row-next');
                box.appendChild(b);
            });
            box.dataset.sig = sig;
        }
        box.querySelectorAll('button').forEach(b => {
            const on = Number(b.dataset.count) === prefs.count;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
        });
        const plus = $('btnColourCountMore');
        plus.disabled = !more;
        plus.title = FL() ? FL().countMoreTitle(top, more) : (more
            ? `Offer ${top + 1} filaments. More than your printer holds means swapping spools by hand.`
            : `${MAX_COUNT} filaments is the most Meshwright can make.`);
        // At the most there can be, the reason is said where it can be read, not only on hover.
        if (FL()) $('colourCountHint').textContent = FL().countHint(more);
        const holds = printerHolds();
        const warn = holds && FL() ? FL().countWarning(prefs.count, holds) : '';
        $('colourCountWarn').textContent = warn;
        $('colourCountWarn').classList.toggle('hidden', !warn);
    }
    function chooseCount(n, focus) {
        const { top } = countChoices();
        prefs.count = Math.min(MAX_COUNT, Math.max(2, Math.round(Number(n)) || 2));
        if (prefs.count > top) shownTop = prefs.count;
        savePrefs();
        renderCount();
        if (focus) {
            const b = $('colourCount').querySelector(`button[data-count="${prefs.count}"]`);
            if (b) b.focus();
        }
    }

    /* ---------- how often the filament changes ----------
       Asked of the engine whenever the paint, the printer, the filaments it holds, the
       layer height or the model's unit change; a moment after the last of them, so
       pressing + three times asks once. An answer about a state that is no longer on
       screen is dropped: the newer state asks for itself. */
    let changesTimer = 0;
    let changesSeq = 0;
    let changesKey = '';         // what was last asked (or shown): the same question is not asked twice
    let changesFor = '';         // the model state (tab and state) the box describes

    function changesBox(html, { pending = false } = {}) {
        const box = $('colourChanges');
        box.classList.toggle('hidden', html == null);
        box.classList.toggle('pending', !!pending);
        if (html != null) box.innerHTML = html;
    }

    function printerLink(label) {
        return `<button type="button" class="link colour-changes-printer">${text(label)}</button>`;
    }

    function forgetChanges() {
        clearTimeout(changesTimer);
        changesSeq++;
        changesKey = '';
        changesFor = '';
        changesBox(null);
    }

    function scheduleChanges() {
        const fn = bridge('filament_changes');
        if (!paint() || !hasModel() || !fn) { forgetChanges(); return; }
        // Shut card: nothing to show it in. Opening the card renders, and asks then.
        if (!$('colourFold').open) return;
        const printer = printerNow();
        if (!printer) {
            clearTimeout(changesTimer);
            changesKey = 'no-printer';
            changesBox(`<p class="hint">Choose your printer in Print check to see how often the filament changes. `
                + `${printerLink('Choose printer')}</p>`);
            return;
        }
        if (printer.technology === 'resin') {
            clearTimeout(changesTimer);
            changesKey = 'resin';
            changesBox(`<p class="hint">Your printer in Print check, the ${text(printer.name)}, is a resin printer, so `
                + `there are no filament changes to count. ${printerLink('Change printer')}</p>`);
            return;
        }
        const unit = $('selUnit') ? $('selUnit').value : 'mm';
        const model = `${tabNow || ''}#${stateNow}`;
        const key = [model, printer.id, printer.holds, printer.layer_mm, unit].join('|');
        if (key === changesKey) return;
        changesKey = key;
        // Another model or another painting: the old answer is about something else.
        if (changesFor !== model) {
            changesBox('<p class="hint">Counting the filament changes&hellip;</p>', { pending: true });
        } else {
            $('colourChanges').classList.add('pending');
        }
        clearTimeout(changesTimer);
        const seq = ++changesSeq;
        changesTimer = setTimeout(() => askChanges(fn, seq, model, printer, unit), CHANGES_WAIT_MS);
    }

    async function askChanges(fn, seq, model, printer, unit) {
        let res;
        try {
            // The window always says how many filaments the printer holds (the owner may
            // have changed it); the id lets the engine name the printer in its answer.
            // Resin is answered here, before asking.
            res = await fn(printer.holds, printer.layer_mm, unit, printer.id || '');
        } catch (e) {
            res = { success: false, error: e && e.message ? e.message : String(e) };
        }
        if (seq !== changesSeq) return;                         // asked again since
        if (!res || res.stale) { changesKey = ''; return; }     // its tab was left: asked again on return
        if (res.success && res.state_id != null && stateNow != null && res.state_id !== stateNow) {
            changesKey = '';                                    // a newer state is on its way
            return;
        }
        changesFor = model;
        if (!res.success) {
            changesBox(`<div class="ring-note">${text(res.error || 'The filament changes could not be counted.')} `
                + 'Try again after the next change; if it keeps happening, the Console has the details.</div>');
            return;
        }
        showChanges(res.plan || {}, unit, printer.name);
    }

    function showChanges(plan, unit, printerName) {
        if (!FL()) { changesBox(null); return; }
        const said = FL().describePlan(plan, { unit, printer: printerName });
        const html = [`<div class="changes-head ${said.tone}">${text(said.headline)}</div>`];
        for (const line of said.lines) html.push(`<p>${text(line)}</p>`);
        if (said.notes.length) html.push(`<ul class="colour-notes">${said.notes.map(n => `<li>${text(n)}</li>`).join('')}</ul>`);
        if (said.about) html.push(`<p class="hint changes-about">${text(said.about)}</p>`);
        changesBox(html.join(''));
    }

    function renderOwned() {
        const list = $('colourOwnedList');
        list.innerHTML = '';
        prefs.owned.forEach((hex, i) => {
            const li = document.createElement('li');
            const swatch = document.createElement('input');
            swatch.type = 'color';
            swatch.value = cleanHex(hex);
            swatch.setAttribute('aria-label', `Filament you own, number ${i + 1}`);
            swatch.title = 'Click to change this colour';
            // Edits in place: the list is not rebuilt while a colour is being picked.
            swatch.addEventListener('input', () => { prefs.owned[i] = swatch.value; savePrefs(); });
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'link';
            remove.innerHTML = '&times;';
            remove.title = 'Remove this colour';
            remove.setAttribute('aria-label', `Remove filament you own, number ${i + 1}`);
            remove.addEventListener('click', () => {
                prefs.owned.splice(i, 1);
                if (!prefs.owned.length) prefs.ownedOnly = false;
                savePrefs();
                renderOwned();
                const next = $('colourOwnedList').querySelectorAll('button')[Math.min(i, prefs.owned.length - 1)];
                (next || $('btnColourAddOwned')).focus();
            });
            li.append(swatch, remove);
            list.appendChild(li);
        });
        $('chkColourOwned').checked = !!prefs.ownedOnly && prefs.owned.length > 0;
        $('btnColourAddOwned').disabled = prefs.owned.length >= MAX_OWNED;
        $('btnColourAddOwned').title = prefs.owned.length >= MAX_OWNED
            ? `That is the most there is room for (${MAX_OWNED}).` : '';
    }

    function ownedToSend() {
        return prefs.ownedOnly && prefs.owned.length ? prefs.owned.map(cleanHex) : null;
    }

    /* ---------- what the model has ---------- */
    function renderSource() {
        const line = $('colourSource');
        line.classList.remove('missing');
        if (!hasModel()) { line.textContent = 'Open a model to start.'; return; }
        if (api() && !bridge('reduce_colours')) {
            line.textContent = MISSING;
            line.classList.add('missing');
            return;
        }
        if (!colours) { line.textContent = 'Open a model with colours to start.'; return; }
        if (!colours.available) {
            line.textContent = 'This model has no colours. Open one with a texture or vertex colours, '
                + 'or load its colour image with "Load image and make PBR maps" in the Texture & PBR card.';
            line.classList.add('missing');
            return;
        }
        const from = colours.source === 'texture' ? 'Colours come from the texture.'
            : 'Colours come from the model\'s own colours.';
        const n = palette().length;
        if (n) {
            line.textContent = `${from} Painted with ${n} filament${n === 1 ? '' : 's'}.`;
        } else if (own() && !$('chkColourShow').checked) {
            // Hidden by a shading mode, or by the switch: say so where the colours are described.
            line.textContent = 'This model has its own colours, but they are hidden in the viewport. '
                + 'Tick "Show the model\'s colours in the viewport" just below to see them again.';
        } else {
            line.textContent = from;
        }
    }

    /* ---------- the result ---------- */
    function familiesOf(entry) {
        const seen = new Map();
        for (const inc of entry.includes || []) {
            seen.set(inc.family, (seen.get(inc.family) || 0) + Number(inc.share || 0));
        }
        return [...seen.entries()].sort((a, b) => b[1] - a[1]);
    }

    function renderResult() {
        const p = paint();
        $('colourResult').classList.toggle('hidden', !p);
        if (!p) return;
        const list = palette();
        const compact = isCompact();
        renderOrder();

        const box = $('colourPalette');
        box.classList.toggle('compact', compact);
        box.innerHTML = '';
        for (const entry of list) {
            const slot = Number(entry.slot);
            const li = document.createElement('li');

            const number = document.createElement('span');
            number.className = 'colour-slot';
            number.textContent = slot;

            const swatch = document.createElement('input');
            swatch.type = 'color';
            swatch.value = cleanHex(entry.hex);
            swatch.dataset.slot = slot;
            swatch.setAttribute('aria-label', `Colour of filament ${slot}, now ${entry.name}. Change it to match your spool.`);
            swatch.title = 'Change this to the colour of the spool you will load';
            swatch.addEventListener('input', () => previewSwatch(slot, swatch.value));
            swatch.addEventListener('change', () => setColour(slot, swatch));

            const name = document.createElement('span');
            name.className = 'colour-name';
            const fams = familiesOf(entry);
            const coversAll = fams.map(([f, s]) => `${f} ${pct(s)}`).join(', ');
            // A compact row has no second line: what it covers moves to the tooltip.
            const covers = fams.length > 1 && !compact
                ? `<small title="${text(coversAll)}">covers `
                  + `${text(fams.map(([f]) => f).join(', '))}</small>` : '';
            name.innerHTML = `<b>${text(entry.name)}</b><span class="share">${pct(entry.share)}</span>${covers}`;
            if (compact) {
                name.title = `Filament ${slot}: ${entry.name}, ${pct(entry.share)} of the surface`
                    + (fams.length > 1 ? `. Covers ${coversAll}.` : '');
            }

            const merge = document.createElement('select');
            merge.setAttribute('aria-label', `Print filament ${slot} (${entry.name}) in another filament instead`);
            merge.title = 'Print this colour in another filament instead';
            merge.innerHTML = '<option value="">Merge into…</option>' + list
                .filter(o => Number(o.slot) !== slot)
                .map(o => `<option value="${text(o.slot)}">${text(o.slot)} ${text(o.name)}</option>`).join('');
            merge.disabled = list.length < 2;
            merge.addEventListener('change', () => {
                const into = Number(merge.value);
                if (into) mergeInto(slot, into, merge);
            });

            // Its mixing recipe while Use CMYK is on, on a line of its own under the row,
            // filled in place by renderMixRows.
            const readout = document.createElement('span');
            readout.className = 'mix-readout';
            readout.dataset.slot = slot;

            li.append(number, swatch, name, merge, readout);
            box.appendChild(li);
        }

        const notes = $('colourNotes');
        notes.innerHTML = (p.notes || []).map(n => `<li>${text(n)}</li>`).join('');
        const shells = $('cardShells');
        $('colourPiecesNote').classList.toggle('hidden', !shells || shells.classList.contains('hidden'));
    }

    /* More filaments than there could be before 2.4.3: the card lists them compactly. */
    const isCompact = () => !!FL() && FL().compactList(palette().length);

    /* The line above the filament list. Up to 16 it names each one in order; past
       that the rows below do, and the line says how the numbers are used, which
       depends on what the printer holds, so it follows the printer too. */
    function renderOrder() {
        const list = palette();
        const order = $('colourOrder');
        if (isCompact()) {
            order.textContent = FL().orderLead(list.length, printerHolds());
        } else {
            order.innerHTML = 'Load these in your printer in this order: '
                + list.map(e => `<span class="mono">${text(e.slot)}</span> ${text(e.name)}`).join(', ') + '.';
        }
        order.title = 'The exported 3MF paints with the slicer\'s filament 1, 2, 3… in this order.';
    }

    function updateExportNote() {
        const note = $('exportColourNote');
        if (!note) return;
        const n = palette().length;
        if (!paint() || !hasModel()) { note.classList.add('hidden'); return; }
        const fmt = $('selExportFormat').value;
        note.classList.remove('hidden');
        note.classList.toggle('warn', fmt !== '3mf' && fmt !== 'obj');
        if (fmt === '3mf') {
            note.textContent = `Opens already painted in Bambu Studio or Orca Slicer, with the ${n} filaments `
                + 'in the order shown under Colour printing.';
        } else if (fmt === 'obj') {
            note.textContent = `OBJ keeps the ${n} filament colours for other programs. For Bambu Studio `
                + 'or Orca Slicer, choose 3MF: it opens already painted.';
        } else if (fmt === 'stl') {
            note.textContent = 'The STL remembers its colours for Meshwright only: open it here again and '
                + 'they are back. Slicers do not read colour from an STL, so for the print choose 3MF.';
        } else {
            note.textContent = `${fmt.toUpperCase()} has no colour, so this file will be the shape only. `
                + 'Choose 3MF to keep the filament colours.';
        }
    }

    function updateButtons() {
        const has = hasModel();
        const ready = has && !busy;
        const p = !!paint();
        $('btnColourReduce').disabled = !ready || !(colours && colours.available);
        $('btnColourReduce').title = has && colours && !colours.available
            ? 'This model has no colours to reduce.' : '';
        $('btnWallCheck').disabled = !ready;
        $('btnWallThicken').disabled = !ready || !wallsThin;
        $('btnWallThicken').title = wallsThin ? ''
            : 'Check the walls first. This is offered once a check finds walls that are too thin.';
        // Back to original colours sits beside Reduce, and only once there is paint to take off.
        $('btnColourClear').classList.toggle('hidden', !p);
        $('btnColourClear').disabled = !ready || !p;
        if (!busy) $('btnColourReduce').textContent = p ? 'Reduce again' : 'Reduce colours';
        if (p && colours.available) {
            $('btnColourReduce').title = 'Starts again from the model\'s own colours. What you painted by hand '
                + 'is kept as the colour you gave it.';
        }
        const view = viewSwitch();
        const show = $('chkColourShow');
        show.disabled = !view.enabled;
        show.closest('label').classList.toggle('hidden', !view.enabled);
        show.nextElementSibling.textContent = view.label;
        $('colourPalette').querySelectorAll('input, select').forEach(el => {
            el.disabled = !ready || (el.tagName === 'SELECT' && palette().length < 2);
        });
        const exportButton = $('btnExport');
        $('btnColourExport').disabled = !ready || !p || !exportButton || exportButton.disabled;
        $('btnColourExport').title = p ? '' : 'Reduce the colours first.';

        // The hand tools.
        const full = palette().length >= MAX_COUNT;
        $('btnColourAddFilament').disabled = !ready || !p || full;
        $('colourAddHex').disabled = !ready || !p || full;
        $('colourAddHint').textContent = full
            ? `That is ${MAX_COUNT} filaments, the most Meshwright can make. Merge two to make room.`
            : 'For a colour the model barely has, such as a red mouth.';
        document.querySelectorAll('#colourSwatchTarget button, #colourRangeTarget button, #colourBrushTarget button')
            .forEach(b => { b.disabled = !p; });
        $('colourSwatches').querySelectorAll('button').forEach(b => { b.disabled = !p; });

        const n = picked.size;
        const swatchTo = describeTarget(target.swatch);
        $('btnColourSwatchApply').disabled = !ready || !n;
        if (!busy) {
            $('btnColourSwatchApply').textContent = n
                ? `Print ${n} selected colour${n === 1 ? '' : 's'} ${target.swatch ? `in ${swatchTo}` : 'as first painted'}`
                : 'Print the selected colours';
        }
        $('btnColourSwatchApply').title = n ? '' : 'Click colours in the list above to select them first.';
        $('btnColourSwatchClear').disabled = !n;

        const rangeOnly = logic.rangeOnly(prefs.range);
        $('btnColourRangeApply').disabled = !ready || !rangeOnly;
        $('btnColourRangeApply').title = rangeOnly ? ''
            : 'This range takes in every colour. Narrow the hue, strength or brightness first.';

        $('btnColourBrush').disabled = !has || !p || !viewer();
        $('btnColourBrush').setAttribute('aria-pressed', brushOn ? 'true' : 'false');
        $('btnColourBrush').textContent = brushOn ? 'Stop painting' : 'Paint on model';
        $('btnColourTidy').disabled = !ready || !p;
        // Export the mix waits while the paint is being changed.
        renderMixExport();
    }

    function render() {
        renderSource();
        renderResult();
        renderMix();
        renderTools();
        updateExportNote();
        updateButtons();
        scheduleChanges();
        scheduleMix();
    }

    /* ---------- the viewport ---------- */
    /* Put the viewport in step with the panel. `claim` takes the piece colours off
       first; without it the pieces keep the view while somebody is picking them. */
    function syncViewport(claim) {
        const v = viewer();
        if (!v) return;
        const shows = $('chkColourShow').checked ? viewSwitch().shows : null;
        if (shows === 'paint') {
            if (claim && app().dropPieceHighlight) app().dropPieceHighlight();
            v.showPaint(shownPalette());
        } else if (shows === 'own' && v.hasPaint()) {
            // Not reduced yet, but the model came with a colour on every face: show them.
            stopBrush();
            if (claim && app().dropPieceHighlight) app().dropPieceHighlight();
            v.showPaint(own());
        } else {
            // Painting on colours nobody can see would be guesswork.
            stopBrush();
            v.hidePaint();
        }
    }

    /* While the colour picker is open: repaint locally, once per frame, no engine call. */
    function previewSwatch(slot, hex) {
        if (!$('chkColourShow').checked) return;
        // Ideal and Out of reach show mixes; the new colour's mix is asked for once it is set.
        if (shownView() !== 'asked') return;
        cancelAnimationFrame(liveFrame);
        liveFrame = requestAnimationFrame(() => {
            const v = viewer();
            if (v) v.showPaint(palette().map(e => (Number(e.slot) === slot ? { ...e, hex } : e)));
        });
    }

    /* ---------- Use CMYK: mixing each colour from a few filaments ----------
       The preview asks the engine (mix_preview, which changes nothing) for the
       recipe of each filament colour, shows it beside each row, and can draw the model
       in the mixed colours. Only the colours handed to the viewer change, never the
       paint, and an answer counts only for the very colours and inks it was asked
       about: any other paint (undo, a new reduce, a merge, another tab) shows its own
       colours until its own answer is in. */
    const mixFresh = () => !!(mixAnswer && MX() && mixAnswer.key === mixWantKey());
    /* The stats (changes a layer, minutes, purge) are counted from the paint itself, so
       they are about one state of one model: the same colours painted elsewhere, at
       another size or in another tab need counting again. The recipes are not. */
    // The model's unit sets its height in millimetres, and so the layers counted; the
    // layer heights chosen under Export the mix set how many layers there are.
    const mixUnit = () => ($('selUnit') ? $('selUnit').value : 'mm');
    const mixLayers = () => (MX() ? MX().cleanExport(prefs.mix) : { layer_mm: 0, first_layer_mm: 0, backing: 'auto' });
    const mixModel = () => (MX()
        ? MX().statsKey({ tab: tabNow, state: stateNow, unit: mixUnit(), ...mixLayers() })
        : `${tabNow || ''}#${stateNow}#${mixUnit()}`);
    const mixStatsFresh = () => mixSource().use !== 'tools' || !!(mixAnswer && mixAnswer.model === mixModel());

    function mixWantKey() {
        const L = MX();
        return L ? `${L.coloursKey(palette())}|${mixSourceKey()}` : '';
    }

    /* Where the inks come from now: {use: 'tools', tools}, the printer's tools; {use:
       'wait'} while they are read or a change to them is kept; {use: 'inks', note, link}
       the inks list, when no filament printer is chosen, the engine has no tools, or
       the tools could not be read (`failed`). */
    function mixSource() {
        return MX().source(printerNow(), toolsState, { canAsk: !!bridge('cmyk_tools') });
    }

    /* The inks or tools as a key; with tools, the printer too. 'wait' matches no
       answer. The layer heights key the stats only (mixModel). */
    function mixSourceKey() {
        return MX().sourceKey(mixSource(), printerNow(), prefs.mix.inks);
    }

    /* ---------- the printer's tools ---------- */
    function forgetTools() {
        toolsSeq++;
        toolsState = null;
        toolsError = '';
    }

    /* Read the chosen printer's tools, once per printer. */
    function ensureTools() {
        const printer = printerNow();
        const fn = bridge('cmyk_tools');
        if (!printer || !fn) return;
        if (toolsState && toolsState.printerId === printer.id) return;
        const seq = ++toolsSeq;
        toolsError = '';
        toolsState = { printerId: printer.id, tools: null, confirmed: null, custom: false, warnings: [],
            loading: true, saving: false, failed: false };
        (async () => {
            let res;
            try {
                res = await fn(printer.id || '');
            } catch (e) {
                res = { success: false, thrown: e && e.message ? e.message : String(e) };
            }
            if (seq !== toolsSeq) return;                   // another printer since
            takeTools(printer.id, res, false);
        })();
    }

    /* An answer from cmyk_tools or set_cmyk_tools for printer `printerId`. */
    function takeTools(printerId, res, changing) {
        const L = MX();
        const clean = res && res.success ? L.cleanTools(res.tools) : null;
        if (!clean) {
            const said = String((res && res.error) || '').trim();
            const why = res && res.thrown ? ` (${res.thrown})` : '';
            if (changing && toolsState && toolsState.confirmed) {
                // The change was not kept: the rows go back to what the engine has.
                toolsState.tools = toolsState.confirmed;
                toolsState.saving = false;
                toolsRevert = true;
                // The engine's own sentence is a rule, already saying what to do; only an
                // unexplained failure points at the Console.
                toolsError = said || `That change could not be saved${why}. Try it again. `
                    + 'If it keeps happening, the Console has the details.';
            } else {
                toolsState = { printerId, tools: null, confirmed: null, custom: false, warnings: [],
                    loading: false, saving: false, failed: true };
                toolsError = `${said || `The tools of this printer could not be read${why}.`} `
                    + 'Mixing uses the inks below for now. Turn Use CMYK off and on to try again.';
            }
        } else {
            toolsState = {
                printerId, tools: clean, confirmed: clean, custom: !!res.custom,
                warnings: (Array.isArray(res.warnings) ? res.warnings : []).filter(w => typeof w === 'string' && w.trim()),
                loading: false, saving: false, failed: false,
            };
            toolsError = '';
        }
        renderMix();
        scheduleMix();
        followMixView();
    }

    /* A tool's role or colour was changed in its row: checked here, then kept by the
       engine, and the recipes asked for again once it has. Reset sends no tools. */
    function changeTools(next, reset) {
        const L = MX();
        const printer = printerNow();
        const t = toolsState;
        if (!L || !printer || !t || t.printerId !== printer.id || (!t.tools && !reset)) return;
        const fn = bridge('set_cmyk_tools');
        if (!fn) {
            toolsError = MIX_MISSING;
            renderMixTools();
            return;
        }
        if (!reset) {
            const check = L.checkTools(next);
            if (!check.ok) {
                toolsError = check.error;
                renderMixTools();            // the rows show the tools as they were
                return;
            }
        }
        toolsError = '';
        if (!reset) t.tools = next;
        t.saving = true;
        const seq = ++toolsSeq;
        renderMix();
        scheduleMix();
        followMixView();
        // Each bridge call runs on a thread of its own, so two sent together can be kept,
        // and answered, in either order. One after the other, the last made is the last kept.
        const send = reset ? null : L.toolsToSend(next);
        const sent = toolsSent.then(() => fn(printer.id, send));
        toolsSent = sent.catch(() => {});
        (async () => {
            let res;
            try {
                res = await sent;
            } catch (e) {
                res = { success: false, thrown: e && e.message ? e.message : String(e) };
            }
            if (seq !== toolsSeq) {
                // A later change is on its way and carries this one too; if this one was
                // kept, it is what to go back to should the later one fail.
                const kept = res && res.success ? L.cleanTools(res.tools) : null;
                if (kept && toolsState && toolsState.printerId === printer.id) toolsState.confirmed = kept;
                return;
            }
            takeTools(printer.id, res, true);
        })();
    }

    /* What the viewport shows: Asked unless mixing is on, in sight and up to date. */
    function shownView() {
        const L = MX();
        if (!L) return 'asked';
        return L.effectiveView(mixView, { on: prefs.mix.on, open: $('colourFold').open, painted: !!paint(), fresh: mixFresh() });
    }

    function shownPalette() {
        const view = shownView();
        if (view === 'asked') return palette();
        const css = getComputedStyle(document.documentElement);
        const token = name => css.getPropertyValue(name).trim() || undefined;
        return MX().viewPalette(palette(), mixAnswer.mix, view, { warn: token('--bad'), dim: token('--muted') });
    }

    /* Put the colours of the chosen view on the model, if the filaments are what it shows. */
    function followMixView() {
        const v = viewer();
        if (!v || !$('chkColourShow').checked || viewSwitch().shows !== 'paint') return;
        v.showPaint(shownPalette());
    }

    function forgetMix() {
        clearTimeout(mixTimer);
        mixSeq++;
        mixAnswer = null;
        mixAsked = '';
        mixError = '';
    }

    function scheduleMix() {
        const L = MX();
        if (!L || !prefs.mix.on || !paint() || !hasModel() || !$('colourFold').open) {
            // Nothing to show it in (a shut card, no paint): a question on its way is
            // dropped, and asked again once there is.
            if (mixAsked && !mixFresh()) { clearTimeout(mixTimer); mixSeq++; mixAsked = ''; }
            return;
        }
        const fn = bridge('mix_preview');
        if (!fn) {
            if (api() && mixError !== MIX_MISSING) { mixError = MIX_MISSING; renderMix(); }
            return;
        }
        // The printer's tools come first: read once per printer, and a change to them is
        // kept by the engine before the recipes are asked for again.
        if (mixSource().use === 'wait') {
            const reading = !toolsState || toolsState.printerId !== (printerNow() || {}).id;
            ensureTools();
            if (reading) renderMix();
            if (mixAsked) { clearTimeout(mixTimer); mixSeq++; mixAsked = ''; }
            renderMixSummary();
            return;
        }
        // With the printer's tools the question is about this paint too (the stats).
        const want = mixSource().use === 'tools' ? `${mixWantKey()}|${mixModel()}` : mixWantKey();
        if (mixFresh() && mixStatsFresh()) {
            // What is on screen answers this. A question still on its way is about
            // something else by now (a layer height tried and put back): dropped, or its
            // answer would replace this one and stay faded with nothing asked after it.
            if (mixAsked && mixAsked !== want) { clearTimeout(mixTimer); mixSeq++; mixAsked = ''; }
            return;
        }
        if (want === mixAsked) return;
        mixAsked = want;
        clearTimeout(mixTimer);
        const seq = ++mixSeq;
        mixTimer = setTimeout(() => askMix(fn, seq), MIX_WAIT_MS);
        renderMixSummary();
    }

    async function askMix(fn, seq) {
        const L = MX();
        const src = mixSource();
        const sourceKey = mixSourceKey();
        const printer = printerNow();
        const model = mixModel();
        const unit = mixUnit();
        const layers = mixLayers();
        let res;
        try {
            // With the printer's tools, the engine mixes its Colour tools and counts the
            // changes at the layer heights chosen under Export the mix, the ones the
            // export cuts at; otherwise it mixes the inks listed here.
            res = src.use === 'tools' && printer
                ? await fn(null, null, printer.id, layers.layer_mm, unit, layers.first_layer_mm)
                : await fn(L.toSend(prefs.mix.inks), null, '', layers.layer_mm, unit, layers.first_layer_mm);
        } catch (e) {
            res = { success: false, thrown: e && e.message ? e.message : String(e) };
        }
        if (seq !== mixSeq) return;                          // asked again since
        if (!res || res.stale) { mixAsked = ''; return; }    // its tab was left: asked again on return
        if (!res.success || !res.mix) {
            // Not asked again for the same colours: the next change asks afresh.
            // The engine's own words already say what to do; anything else gets a way out.
            const said = String((res && res.error) || '').trim();
            const why = res && res.thrown ? ` (${res.thrown})` : '';
            const what = src.use === 'tools' ? 'a tool' : 'an ink';
            mixError = `${said || `The mixes could not be worked out${why}. Try changing ${what}, or turn Use CMYK off and on again.`} `
                + 'If it keeps happening, the Console has the details.';
            renderMix();
            return;
        }
        mixError = '';
        // The answer is about the colours it names and the inks or tools it was asked
        // with (a newer question would have changed mixSeq). The stats may sit beside
        // the mix or in it: either is taken.
        const stats = res.mix.stats || res.stats || null;
        mixAnswer = { mix: res.mix, key: `${L.answerKey(res.mix)}|${sourceKey}`, stats: src.use === 'tools' ? stats : null,
            // The state the engine counted, when it says; else the one on screen when asked.
            // Either way, at the unit and layer heights it was asked with.
            model: res.state_id != null && stateNow != null
                ? L.statsKey({ tab: tabNow, state: res.state_id, unit, ...layers }) : model };
        renderMix();
        followMixView();
    }

    function renderMix() {
        const L = MX();
        const block = $('colourMix');
        block.classList.toggle('hidden', !L || !paint());
        if (!L || !paint()) return;
        const on = !!prefs.mix.on;
        $('chkColourMix').checked = on;
        $('colourMixBody').classList.toggle('hidden', !on);
        $('colourMixError').innerHTML = on && mixError ? `<div class="ring-note">${text(mixError)}</div>` : '';
        renderMixTools();
        renderInks();
        renderMixView();
        renderMixSummary();
        renderMixStats();
        renderMixRows();
        renderMixExport();
    }

    /* The Tools block, or the line saying why the inks list is used instead. */
    function renderMixTools() {
        const L = MX();
        const src = mixSource();
        const printer = printerNow();
        const block = $('colourTools');
        const note = $('colourToolsNote');
        const withTools = src.use === 'tools' || src.use === 'wait' || !!src.failed;
        block.classList.toggle('hidden', !withTools);
        $('colourInksBlock').classList.toggle('hidden', withTools && !src.failed);
        note.classList.toggle('hidden', !src.note);
        if (src.note) {
            note.innerHTML = `${text(src.note)} <button type="button" class="link mix-tools-printer">${text(src.link)}</button>`;
        }
        $('colourToolsError').innerHTML = toolsError ? `<div class="ring-note">${text(toolsError)}</div>` : '';
        if (!withTools || !printer) return;

        const t = toolsState && toolsState.printerId === printer.id ? toolsState : null;
        const tools = t && t.tools;
        $('colourToolsLabel').textContent = `Tools on the ${printer.name || 'chosen printer'}`;
        const summary = $('colourToolsSummary');
        if (!tools) {
            summary.className = 'mix-tools-summary pending';
            summary.textContent = t && t.failed ? 'The tools could not be read.' : 'Reading the printer\'s tools…';
            summary.classList.toggle('hidden', !!(t && t.failed));
            summary.removeAttribute('title');
        } else {
            const said = L.toolsSummary(tools);
            summary.className = `mix-tools-summary ${said.tone}${t.saving ? ' pending' : ''}`;
            summary.textContent = said.line;
            summary.title = said.title;
        }
        const warnings = t && tools ? t.warnings : [];
        $('colourToolsWarn').innerHTML = warnings.map(w => `<li>${text(w)}</li>`).join('');
        $('colourToolsFold').classList.toggle('hidden', !tools);
        if (!tools) return;
        $('colourToolsCount').textContent = `· ${L.toolsCount(tools)}`;
        $('btnColourToolsReset').classList.toggle('hidden', !t.custom);
        renderToolRows(tools);
    }

    /* One row per tool: its number, a role, and for a colour tool its swatch. Built
       again only when the number of tools changes; otherwise changed in place, so a
       select or a colour being picked is never pulled out from under the pointer. */
    function renderToolRows(tools) {
        const L = MX();
        const list = $('colourToolsList');
        const sig = String(tools.slots.length);
        if (list.dataset.sig !== sig) {
            list.innerHTML = '';
            const options = L.roleOptions()
                .map(o => `<option value="${text(o.value)}" title="${text(o.title)}">${text(o.label)}</option>`).join('');
            tools.slots.forEach((_, i) => {
                const li = document.createElement('li');
                li.dataset.index = i;
                li.innerHTML = `<span class="colour-slot">${i + 1}</span><select>${options}</select>`
                    + '<input type="color"><span class="mix-tool-name"></span>';
                list.appendChild(li);
            });
            list.dataset.sig = sig;
        }
        // The engine's names for the colours, when the last answer is about these tools
        // (an answer is fresh only for the very inks or tools it was asked with).
        const named = mixFresh() && mixSource().use === 'tools' && Array.isArray(mixAnswer.mix.inks)
            ? mixAnswer.mix.inks : [];
        let colourAt = 0;
        list.querySelectorAll('li').forEach((li, i) => {
            const slot = tools.slots[i] || { role: 'off' };
            const colour = slot.role === 'colour';
            const ink = colour ? named[colourAt++] : null;
            const name = L.slotName(slot, ink);
            li.className = slot.role;
            const select = li.querySelector('select');
            if (select.value !== slot.role) select.value = slot.role;
            select.title = L.roleTitle(slot.role);
            select.setAttribute('aria-label', `What tool ${i + 1} holds`);
            const swatch = li.querySelector('input');
            if (toolsRevert || document.activeElement !== swatch) swatch.value = cleanHex(slot.hex);
            swatch.disabled = !colour;
            swatch.tabIndex = colour ? 0 : -1;
            swatch.setAttribute('aria-hidden', colour ? 'false' : 'true');
            swatch.setAttribute('aria-label', `Colour of tool ${i + 1}: ${name}. Change it to the colour of its spool.`);
            swatch.title = `${name}. Click to change it to the colour of the spool in tool ${i + 1}.`;
            const label = li.querySelector('.mix-tool-name');
            const code = colour ? (ink && ink.code) || slot.code || '' : '';
            label.innerHTML = text(name) + (code ? `<span class="mix-code">${text(code)}</span>` : '');
            label.title = colour ? name : `${name}. ${L.roleTitle(slot.role)}`;
        });
        toolsRevert = false;
    }

    /* Changes a layer, extra minutes and plastic purged, when the answer brought them. */
    function renderMixStats() {
        const box = $('colourMixStats');
        // An answer about the tools just before stays readable, faded, while the next is worked out.
        const withTools = ['tools', 'wait'].includes(mixSource().use);
        const said = prefs.mix.on && paint() && withTools && mixAnswer && mixAnswer.stats
            ? MX().statsLine(mixAnswer.stats) : null;
        box.classList.toggle('hidden', !said);
        if (!said) { box.textContent = ''; box.removeAttribute('title'); return; }
        box.className = `mix-stats ${said.tone}${mixFresh() && mixStatsFresh() ? '' : ' pending'}`;
        box.textContent = said.line;
        box.title = said.title;
    }

    /* The inks as the engine named them, when the last answer is about these inks. */
    function inksShown() {
        const L = MX();
        const inks = prefs.mix.inks;
        const answer = mixAnswer && mixAnswer.mix && Array.isArray(mixAnswer.mix.inks) ? mixAnswer.mix.inks : null;
        const same = answer && L.inksKey(answer) === L.inksKey(inks);
        return inks.map((ink, i) => (same ? { ...ink, name: answer[i].name, code: answer[i].code } : ink));
    }

    /* The ink chips: rebuilt only when how many there are changes, so a colour being
       picked is never pulled out from under the pointer. */
    function renderInks() {
        const L = MX();
        const list = $('colourInks');
        const inks = inksShown();
        if (list.dataset.sig !== String(inks.length)) {
            list.innerHTML = '';
            inks.forEach((_, i) => {
                const li = document.createElement('li');
                li.dataset.index = i;
                li.innerHTML = '<input type="color"><span class="mix-code"></span>'
                    + '<button type="button" class="link" data-remove>&times;</button>';
                list.appendChild(li);
            });
            list.dataset.sig = String(inks.length);
        }
        const few = inks.length <= L.MIN_INKS;
        list.querySelectorAll('li').forEach((li, i) => {
            const ink = inks[i];
            const name = ink.name ? L.inkName(ink) : 'This filament';
            const code = ink.code || '…';
            const swatch = li.querySelector('input');
            if (document.activeElement !== swatch) swatch.value = cleanHex(ink.hex);
            swatch.setAttribute('aria-label', `Ink ${i + 1}: ${name}. Change it to the colour of your spool.`);
            swatch.title = `${name} (${code}). Click to change it to the colour of your spool.`;
            li.querySelector('.mix-code').textContent = code;
            const remove = li.querySelector('[data-remove]');
            remove.disabled = few;
            remove.title = few ? `Mixing needs at least ${L.MIN_INKS} filaments.` : `Remove ${name}`;
            remove.setAttribute('aria-label', `Remove ink ${i + 1}, ${name}`);
        });
        const full = inks.length >= L.MAX_INKS;
        $('btnColourInkAdd').disabled = full;
        $('btnColourInkAdd').title = full ? `${L.MAX_INKS} filaments is the most mixing can use.` : 'Add another filament to mix with';
        $('btnColourInksReset').classList.toggle('hidden', L.isDefault(prefs.mix.inks));
    }

    function setInks(next, focusIndex) {
        if (!next) return;
        prefs.mix.inks = next;
        savePrefs();
        renderMix();
        scheduleMix();
        // The old mixes are about other inks: the model shows its own colours until the new ones are in.
        followMixView();
        if (focusIndex != null) {
            const li = $('colourInks').querySelectorAll('li')[focusIndex];
            const el = li && li.querySelector('input');
            if (el) el.focus();
        }
    }

    function renderMixView() {
        const L = MX();
        $('colourMixView').querySelectorAll('button').forEach(b => {
            const on = b.dataset.view === mixView;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
        });
        const fresh = mixFresh();
        const out = fresh ? (mixAnswer.mix.colours || []).filter(c => c.out_of_gamut).length : 0;
        const hint = $('colourMixViewHint');
        if (mixView !== 'asked' && !fresh) {
            hint.textContent = mixError
                ? 'The model shows its own colours: the mixes could not be worked out (the reason is below).'
                : 'Working out the mixes… The model shows its own colours until then.';
        } else {
            const key = mixView === 'reach' && out ? '<span class="mix-view-key" aria-hidden="true"></span> ' : '';
            hint.innerHTML = key + text(L.viewHint(mixView, out));
        }
    }

    function chooseView(view, focus) {
        const L = MX();
        if (!L || !L.VIEWS.includes(view)) return;
        mixView = view;
        renderMixView();
        followMixView();
        if (focus) {
            const b = $('colourMixView').querySelector(`button[data-view="${view}"]`);
            if (b) b.focus();
        }
    }

    function renderMixSummary() {
        const box = $('colourMixSummary');
        if (!prefs.mix.on || !paint()) { box.innerHTML = ''; return; }
        if (!mixFresh()) {
            box.classList.add('pending');
            // An answer about the colours just before stays readable while the next is worked out.
            if (!box.innerHTML || mixError) box.innerHTML = mixError ? '' : '<div class="mix-line">Working out the mixes…</div>';
            return;
        }
        const said = MX().summary(mixAnswer.mix, palette());
        box.classList.remove('pending');
        box.innerHTML = `<div class="mix-line ${said.tone}">${text(said.line)}</div><p class="hint">${text(said.small)}</p>`;
    }

    /* Each filament's recipe, beside its name, changed in place. */
    function renderMixRows() {
        const L = MX();
        const fresh = prefs.mix.on && mixFresh();
        const bySlot = new Map(fresh ? (mixAnswer.mix.colours || []).map(c => [Number(c.slot), c]) : []);
        const inks = fresh ? mixAnswer.mix.inks : [];
        const limit = fresh ? Number(mixAnswer.mix.limit) || L.LIMIT_DE : L.LIMIT_DE;
        $('colourPalette').querySelectorAll('.mix-readout').forEach(el => {
            const c = bySlot.get(Number(el.dataset.slot));
            if (!c) { el.innerHTML = ''; el.removeAttribute('title'); return; }
            const b = L.badge(c.delta_e, c.out_of_gamut, limit);
            el.innerHTML = `<span class="mix-swatch" style="background:${cleanHex(c.hex)}"></span>`
                + `<span class="mix-label">${text(c.label)}</span>`
                + `<span class="mix-badge ${b.tone}">${text(b.text)}</span>`;
            el.title = L.describeColour(c, inks, limit);
        });
    }

    /* ---------- Export the mix ----------
       The layer heights and backing, the two saves (export_mixed, mixing_card) and the
       result box after one. Neither save changes the model. The selects are filled once
       from mix.js; the result box is built again only when there is a new result, so a
       click on it is never lost to a rebuild. */
    function exportShows() {
        const L = MX();
        if (!L) return { show: false, ready: false, note: '' };
        const said = L.exportShows(printerNow(), mixSource(), prefs.mix.inks);
        if (said.show && api() && !bridge('export_mixed') && !bridge('mixing_card')) {
            // An older desktop part: one line says so instead of buttons that cannot work.
            return { show: true, ready: false, note: MIX_EXPORT_MISSING, missing: true };
        }
        return said;
    }

    function fillExportSelects() {
        const L = MX();
        if (!L) return;
        const fill = (id, options) => {
            const sel = $(id);
            if (!sel || sel.options.length) return;
            sel.innerHTML = options.map(o => `<option value="${text(o.value)}" title="${text(o.title)}">${text(o.label)}</option>`).join('');
        };
        fill('selMixLayer', L.layerOptions());
        fill('selMixFirst', L.firstLayerOptions());
        fill('selMixBacking', L.backingOptions());
    }

    function renderMixExport() {
        const L = MX();
        const block = $('colourMixExport');
        if (!block) return;
        const said = L && prefs.mix.on && paint() ? exportShows() : { show: false };
        block.classList.toggle('hidden', !said.show);
        if (!said.show) return;
        fillExportSelects();
        const s = L.cleanExport(prefs.mix);
        const put = (id, value) => {
            const sel = $(id);
            if (document.activeElement !== sel && sel.value !== String(value)) sel.value = String(value);
            const opt = sel.options[sel.selectedIndex];
            sel.title = opt ? opt.title : '';
        };
        put('selMixLayer', s.layer_mm);
        put('selMixFirst', s.first_layer_mm);
        put('selMixBacking', s.backing);
        $('colourMixExportSettingsHint').textContent = L.exportSettingsHint(s);
        const note = $('colourMixExportNote');
        note.textContent = said.note || '';
        note.classList.toggle('hidden', !said.note);
        note.classList.toggle('warn', !!said.missing);
        const can = said.ready && !busy && !mixExporting && hasModel();
        const mixed = $('btnMixExport'), card = $('btnMixCard');
        mixed.disabled = !can || !bridge('export_mixed');
        card.disabled = !said.ready || !!mixExporting || !bridge('mixing_card');
        mixed.textContent = mixExporting === 'mixed' ? 'Exporting…' : 'Export mixed 3MF…';
        card.textContent = mixExporting === 'card' ? 'Making the card…' : 'Make calibration card…';
        mixed.title = said.ready ? 'Save a 3MF that prints each mixed colour as thin layers of your filaments'
            : (said.note || '');
        card.title = said.ready ? 'Save a card of small test tiles, one for each mix, to print first and compare'
            : (said.note || '');
        const failed = mixExportError && L.exportBelongs(mixExportErrorTab, tabNow) ? mixExportError : '';
        $('colourMixExportError').innerHTML = failed ? `<div class="ring-note">${text(failed)}</div>` : '';
        renderMixExportResult();
    }

    function renderMixExportResult() {
        const box = $('colourMixExportResult');
        // A mixed 3MF is of one tab's model, so its result shows on that tab only; the
        // calibration card is of no model and shows on any.
        const r = exportShownNow();
        if (mixExportDrawn === r) return;
        mixExportDrawn = r;
        box.classList.toggle('hidden', !r);
        if (!r) { box.innerHTML = ''; return; }
        box.innerHTML = `<div class="mix-export-title"><b>${text(r.title)}</b>`
            + `<button type="button" class="link" data-dismiss title="Hide this. The file stays where you saved it.">Hide</button></div>`
            + (r.file ? `<div class="mix-export-file" title="${text(r.path)}">${text(r.file)}</div>` : '')
            + (r.lines.length ? `<ul class="mix-export-facts">${r.lines.map(l => `<li>${text(l)}</li>`).join('')}</ul>` : '')
            + (r.steps.length
                ? `<span class="colour-label">${text(r.stepsLabel)}</span>`
                    + `<ol class="mix-export-steps">${r.steps.map(s => `<li>${text(s)}</li>`).join('')}</ol>`
                : '');
    }

    /* The result the box shows on this tab (mix.js exportShown), or null. */
    function exportShownNow() {
        const L = MX();
        return L ? L.exportShown(Object.fromEntries(mixExportResults), tabNow) : null;
    }

    /* A save's result, kept for its own tab: another tab's save does not take its place. */
    function keepExportResult(tab, result) {
        const key = String(tab || '');
        const kept = { ...result, tab: key, at: ++mixExportSeq };
        mixExportResults.delete(key);
        mixExportResults.set(key, kept);
        while (mixExportResults.size > MIX_EXPORT_RESULTS) mixExportResults.delete(mixExportResults.keys().next().value);
        return kept;
    }

    function setMixExport(key, value) {
        const L = MX();
        if (!L) return;
        const next = L.cleanExport({ ...prefs.mix, [key]: value });
        prefs.mix = { ...prefs.mix, ...next };
        savePrefs();
        // A refusal was about the settings as they were ("No tool holds white..."):
        // it goes once one is changed.
        mixExportError = '';
        // The stats are counted at these heights: asked again, faded until then.
        renderMix();
        scheduleMix();
    }

    /* Save the mixed 3MF ('mixed') or the calibration card ('card'): the save dialog
       (the desktop part opens it, as for every export), the engine, then the result. */
    async function exportMix(kind) {
        const L = MX();
        const name = kind === 'card' ? 'mixing_card' : 'export_mixed';
        const fn = bridge(name);
        if (!L || mixExporting || (kind === 'mixed' && busy)) return;
        if (!fn) {
            mixExportError = api() ? MIX_EXPORT_MISSING : 'Meshwright is still starting. Try again in a moment.';
            mixExportErrorTab = '';
            renderMixExport();
            return;
        }
        const said = exportShows();
        if (!said.ready) return;
        const printer = printerNow();
        const printerId = printer && printer.technology !== 'resin' ? String(printer.id || '') : '';
        const s = L.cleanExport(prefs.mix);
        const tab = kind === 'card' ? '' : String(tabNow || '');
        mixExporting = kind;
        mixExportError = '';
        renderMixExport();
        updateButtons();
        if (app().setStatus) app().setStatus(kind === 'card' ? 'Making the calibration card…' : 'Exporting the mixed 3MF…');
        let res;
        try {
            // '' as the path: the desktop part asks where to save, as Export does.
            res = kind === 'card'
                ? await fn('', printerId, s.layer_mm, s.first_layer_mm, s.backing)
                : await fn('', printerId, s.layer_mm, s.first_layer_mm, s.backing, mixUnit());
        } catch (e) {
            res = { success: false, thrown: e && e.message ? e.message : String(e) };
        } finally {
            mixExporting = '';
        }
        if (res && (res.canceled || res.stale)) {
            // Cancelled in the dialog, or finished after its tab was left (tabs.js says so).
            if (app().setStatus) app().setStatus('');
        } else if (!res || !res.success) {
            mixExportError = L.exportError(res, kind);
            mixExportErrorTab = tab;
            if (app().setStatus) app().setStatus('Export the mix: that did not work, see Colour printing for why', 'error', 5000);
        } else {
            const kept = keepExportResult(tab, L.exportResult(res, kind, s.backing));
            if (app().setStatus) app().setStatus(`Saved ${kept.file || 'the file'}`, 'ok', 4000);
        }
        renderMixExport();
        updateButtons();
        if (res && res.success) {
            const box = $('colourMixExportResult');
            if (box && box.scrollIntoView) box.scrollIntoView({ block: 'nearest' });
        }
    }

    /* A mixed 3MF that was saved while its tab was not on screen (tabs.js kept the
       answer): its result box, with the slicer steps, now that the tab is back. */
    function exported(res, tab) {
        const L = MX();
        if (!L || !res || !res.success) return;
        keepExportResult(tab, L.exportResult(res, 'mixed', L.cleanExport(prefs.mix).backing));
        renderMixExport();
    }

    function setMixOn(on) {
        prefs.mix.on = !!on;
        savePrefs();
        // Switched off, the model goes back to its own colours; switched on, it starts there.
        mixView = 'asked';
        if (!on) { clearTimeout(mixTimer); mixAsked = ''; mixError = ''; }
        // Tools that could not be read are read again when it is switched back on.
        if (!on && toolsState && toolsState.failed) forgetTools();
        renderMix();
        scheduleMix();
        followMixView();
    }

    /* ---------- running things ---------- */
    function showError(message) {
        $('colourError').innerHTML = message ? `<div class="ring-note">${text(message)}</div>` : '';
    }
    const COLOUR_CARD = { name: 'Colour printing', show: showError };
    const WALL_CARD = { name: 'Wall thickness', show: m => wallNote(m) };

    /* One thing at a time. `button` (if any) says what is happening on its face.
       `where` is the card a failure is reported in: Colour printing, or the walls'
       own card for the wall tools. */
    async function run(button, label, work, where = COLOUR_CARD) {
        if (busy) return;
        busy = true;
        const was = button ? button.textContent : '';
        if (button) button.textContent = label;
        updateButtons();
        try {
            await work();
        } catch (e) {
            where.show(`${e && e.message ? e.message : e}. Try again; if it keeps happening, the Console has the details.`);
            if (app().setStatus) app().setStatus(`${where.name}: that did not work, see the card for why`, 'error', 5000);
        } finally {
            busy = false;
            if (button) button.textContent = was;
            updateButtons();
        }
    }

    /* `view` goes to the viewer; PAINT_VIEW for anything that changed only the paint. */
    function show(res, view) {
        if (app().showModel) app().showModel(res, view);
        else refresh(res);
    }

    function reduce() {
        const fn = bridge('reduce_colours');
        if (!fn) { showError(api() ? MISSING : 'Meshwright is still starting. Try again in a moment.'); return; }
        showError('');
        prefs.detail = clampDetail($('colourDetail').value);
        $('colourDetail').value = prefs.detail;
        savePrefs();
        return run($('btnColourReduce'), 'Reducing…', async () => {
            const res = await fn(prefs.count, prefs.mode, ownedToSend(), prefs.detail, prefs.priority);
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                showError((res && res.error) || 'The colours could not be reduced. Try again, or try a different grouping.');
                return;
            }
            keepWalls = true;
            takeOver = true;
            $('chkColourShow').checked = true;
            show(res, PAINT_VIEW);
            const n = palette().length;
            if (app().setStatus) app().setStatus(`Colours reduced to ${n} filament${n === 1 ? '' : 's'}`, 'ok', 4000);
        });
    }

    async function setColour(slot, swatch) {
        const fn = bridge('set_filament_colour');
        const hex = cleanHex(swatch.value);
        const putBack = () => {
            const old = palette().find(e => Number(e.slot) === slot);
            if (old) swatch.value = cleanHex(old.hex);
            syncViewport(false);
        };
        if (!fn) { putBack(); showError(MISSING); return; }
        if (busy) { putBack(); return; }
        showError('');
        busy = true;
        updateButtons();
        try {
            const res = await fn(slot, hex);
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                putBack();
                showError((res && res.error) || 'That colour could not be set. Try picking it again.');
                return;
            }
            // Only the palette changed: no new geometry, just new colours on the old one.
            if (res.colours) colours = res.colours;
            follow(res);
            if (app().updateState) app().updateState(res);
            const entry = palette().find(e => Number(e.slot) === slot);
            if (app().setStatus && entry) app().setStatus(`Filament ${slot} is now ${entry.name}`, 'ok', 3000);
        } catch (e) {
            putBack();
            showError(`That colour could not be set: ${e && e.message ? e.message : e}.`);
        } finally {
            busy = false;
            render();
            syncViewport(false);
        }
    }

    function mergeInto(slot, into, select) {
        const fn = bridge('merge_colours');
        if (!fn) { select.value = ''; showError(MISSING); return; }
        if (busy) { select.value = ''; return; }
        showError('');
        const from = palette().find(e => Number(e.slot) === slot);
        const to = palette().find(e => Number(e.slot) === into);
        if (app().setStatus && from && to) app().setStatus(`Merging ${from.name} into ${to.name}…`);
        return run(null, '', async () => {
            const res = await fn(slot, into);
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                select.value = '';
                showError((res && res.error) || 'Those two filaments could not be merged. Try again.');
                if (app().setStatus) app().setStatus('The filaments were not merged', 'error', 4000);
                return;
            }
            keepWalls = true;
            takeOver = true;
            show(res, PAINT_VIEW);
            if (app().setStatus && from && to) {
                app().setStatus(`${from.name} is now printed in ${to.name}. Filaments are numbered afresh.`, 'ok', 5000);
            }
        });
    }

    function clearColours() {
        const fn = bridge('clear_colours');
        if (!fn) { showError(MISSING); return; }
        showError('');
        stopBrush();
        return run($('btnColourClear'), 'Putting back…', async () => {
            const res = await fn();
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                showError((res && res.error) || 'The original colours could not be put back. Try again.');
                return;
            }
            keepWalls = true;
            show(res, PAINT_VIEW);
            if (app().setStatus) app().setStatus('Back to the model\'s original colours. Undo brings the filaments back.', 'ok', 5000);
        });
    }

    /* ---------- choosing by hand: shared pieces ---------- */
    const PICKERS = { swatch: 'colourSwatchTarget', range: 'colourRangeTarget', brush: 'colourBrushTarget',
                      replace: 'colourReplaceFrom' };
    const swatches = () => (paint() && Array.isArray(paint().swatches) ? paint().swatches : []);
    const paletteKey = () => palette().map(e => `${e.slot}:${e.hex}:${e.name}`).join(',');
    const entryOf = slot => palette().find(e => Number(e.slot) === Number(slot)) || null;

    /* "filament 3 (Red)" for a filament, "as first painted" for 0. */
    function describeTarget(slot) {
        if (!slot) return 'as first painted';
        const e = entryOf(slot);
        return e ? `filament ${e.slot} (${e.name})` : `filament ${slot}`;
    }

    /* Keep every tool's filament a filament that exists (merging renumbers them). */
    function clampTargets() {
        const n = palette().length;
        for (const key of Object.keys(target)) {
            if (target[key] > n) target[key] = n ? 1 : 0;
        }
        // The colour to replace has to be a filament: there is no "put back" to take away.
        if (target.replace < 1 && n) target.replace = 1;
    }

    /* A row of filament chips for one tool, rebuilt only when the filaments change;
       a click only moves the highlight, so nothing under the pointer is replaced. */
    function renderPicker(key) {
        const box = $(PICKERS[key]);
        const sig = paletteKey();
        if (box.dataset.sig !== sig) {
            box.innerHTML = '';
            // Past 16 filaments a chip is its colour and number; the name is in its tooltip.
            const compact = isCompact();
            box.classList.toggle('compact', compact);
            for (const e of palette()) {
                const b = document.createElement('button');
                b.type = 'button';
                b.dataset.slot = e.slot;
                b.setAttribute('role', 'radio');
                b.title = `Filament ${e.slot}: ${e.name}`;
                if (compact) b.setAttribute('aria-label', b.title);
                b.innerHTML = `<span class="fil-swatch" style="background:${cleanHex(e.hex)}"></span>`
                    + `<span class="fil-num">${text(e.slot)}</span>${compact ? '' : text(e.name)}`;
                box.appendChild(b);
            }
            if (key !== 'replace') {
                const erase = document.createElement('button');
                erase.type = 'button';
                erase.dataset.slot = '0';
                erase.setAttribute('role', 'radio');
                erase.title = 'Put it back as Meshwright first painted it, before any changes by hand';
                erase.innerHTML = '<span class="fil-erase"></span>Put back';
                box.appendChild(erase);
            }
            box.dataset.sig = sig;
        }
        box.querySelectorAll('button').forEach(b => {
            const on = Number(b.dataset.slot) === target[key];
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
        });
    }

    function choose(key, slot, focus) {
        target[key] = slot;
        renderPicker(key);
        if (focus) {
            const b = $(PICKERS[key]).querySelector(`button[data-slot="${slot}"]`);
            if (b) b.focus();
        }
        if (key === 'brush' || key === 'replace') { pushBrush(); renderBanner(); }
        updateButtons();
    }

    function wirePicker(key) {
        const box = $(PICKERS[key]);
        box.addEventListener('click', e => {
            const b = e.target.closest('button[data-slot]');
            if (b && !b.disabled) choose(key, Number(b.dataset.slot), false);
        });
        box.addEventListener('keydown', e => {
            const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            if (!step) return;
            e.preventDefault();
            const slots = [...box.querySelectorAll('button')].map(b => Number(b.dataset.slot));
            const at = slots.indexOf(target[key]);
            choose(key, slots[(at + step + slots.length) % slots.length], true);
        });
    }

    /* Something changed nothing. Said gently, where the person is looking. */
    function note(message) {
        const el = $('colourEditNote');
        el.textContent = message || '';
        el.classList.toggle('hidden', !message);
        if (message && app().setStatus) app().setStatus(message, 'ok', 5000);
    }

    /* The answer to any hand edit: an error, "nothing changed", or a new painting. */
    function takeEdit(res, done) {
        if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
        if (!res || !res.success) {
            showError((res && res.error) || 'That change could not be made. Try again.');
            if (app().setStatus) app().setStatus('Colour printing: that did not work, see the card for why', 'error', 5000);
            return false;
        }
        if (res.unchanged) {
            if (res.colours) colours = res.colours;
            note(res.reason || 'Nothing needed to change.');
            render();
            return true;
        }
        note('');
        keepWalls = true;
        takeOver = true;
        $('chkColourShow').checked = true;
        show(res, PAINT_VIEW);
        if (done && app().setStatus) app().setStatus(done, 'ok', 4000);
        return true;
    }

    /* ---------- add a filament ---------- */
    async function addFilament() {
        const fn = bridge('add_filament');
        if (!fn) { showError(MISSING); return; }
        if (busy) return;
        showError('');
        note('');
        const hex = cleanHex($('colourAddHex').value);
        await run($('btnColourAddFilament'), 'Adding…', async () => {
            const res = await fn(hex);
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                showError((res && res.error) || 'That filament could not be added. Try again.');
                return;
            }
            // No new geometry: the new filament paints nothing yet.
            if (res.colours) colours = res.colours;
            follow(res);
            if (app().updateState) app().updateState(res);
            const added = palette()[palette().length - 1];
            if (added) {
                // Whatever comes next is most likely about this new colour. Not the colour to
                // replace, though: a brand-new filament covers nothing yet, so it is the "With".
                for (const key of Object.keys(target)) {
                    if (key !== 'replace') target[key] = Number(added.slot);
                }
                if (app().setStatus) {
                    app().setStatus(`Filament ${added.slot} (${added.name}) added. Paint with it using the brush, `
                        + 'a colour range or the model colours list.', 'ok', 6000);
                }
            }
        });
        render();
        syncViewport(false);
        pushBrush();
    }

    /* ---------- model colours → filaments ---------- */
    function renderSwatches() {
        const list = logic.sortSwatches(swatches());
        const grid = $('colourSwatches');
        const listKey = swatches().map(s => `${s.id}:${s.hex}`).join(',');
        if (listKey !== pickedFrom) { picked = new Set(); pickedFrom = listKey; }   // a new list: ids mean other colours
        $('colourSwatchNone').classList.toggle('hidden', !paint() || list.length > 0);
        $('colourSwatchApply').classList.toggle('hidden', !list.length);
        const sig = list.map(s => `${s.id}:${s.hex}:${s.slot}:${s.split ? 1 : 0}:${s.share}`).join(',') + '|' + paletteKey();
        if (grid.dataset.sig !== sig) {
            grid.innerHTML = '';
            for (const s of list) {
                const slot = Number(s.slot);
                const fil = entryOf(slot);
                const share = Number(s.share || 0) * 100;
                const shareText = share >= 1 ? `${Math.round(share)}%` : '<1%';
                const b = document.createElement('button');
                b.type = 'button';
                b.className = 'swatch-chip';
                b.dataset.id = s.id;
                const where = s.split
                    ? `spread over several filaments, mostly ${fil ? `${fil.slot} (${fil.name})` : 'none'}`
                    : (fil ? `prints in filament ${fil.slot} (${fil.name})` : 'not printed in any filament');
                b.title = `${s.name || s.hex}: ${pct(s.share)} of the surface, ${where}. Click to select.`;
                b.setAttribute('aria-label', b.title);
                b.innerHTML = `<span class="swatch-colour" style="background:${cleanHex(s.hex)}"></span>`
                    + `<span class="swatch-share">${shareText}</span>`
                    + `<span class="swatch-fil${s.split ? ' split' : ''}" style="border-left-color:${fil ? cleanHex(fil.hex) : 'transparent'}">`
                    + `${slot || '–'}${s.split ? '+' : ''}</span>`;
                grid.appendChild(b);
            }
            grid.dataset.sig = sig;
        }
        markSwatches();
    }

    /* Selection and "inside the colour range" marks, changed in place. */
    function markSwatches() {
        const byId = new Map(swatches().map(s => [String(s.id), s]));
        const rangeOpen = $('colourRangeFold').open;
        $('colourSwatches').querySelectorAll('.swatch-chip').forEach(b => {
            const on = picked.has(Number(b.dataset.id));
            b.classList.toggle('selected', on);
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
            const s = byId.get(b.dataset.id);
            b.classList.toggle('in-range', !!(rangeOpen && s && logic.rangeOnly(prefs.range) && logic.swatchInRange(s, prefs.range)));
        });
    }

    function toggleSwatch(id) {
        if (picked.has(id)) picked.delete(id); else picked.add(id);
        markSwatches();
        renderLimit();
        updateButtons();
    }

    function applySwatches() {
        const fn = bridge('recolour');
        if (!fn) { showError(MISSING); return; }
        if (!picked.size || busy) return;
        showError('');
        const ids = [...picked].sort((a, b) => a - b);
        const slot = target.swatch;
        const done = `${ids.length} colour${ids.length === 1 ? '' : 's'} now ${slot ? `print in ${describeTarget(slot)}` : 'as first painted'}. Undo takes it back.`;
        return run($('btnColourSwatchApply'), 'Repainting…', async () => {
            takeEdit(await fn(slot, { swatches: ids }), done);
        });
    }

    /* ---------- colour range ---------- */
    function setRange(range) {
        prefs.range = logic.cleanRange(range);
        savePrefs();
        renderRange();
        markSwatches();
        updateButtons();
    }

    function renderRange() {
        const r = prefs.range;
        $('chkColourHue').checked = r.hueOn;
        $('colourHueFrom').value = r.hue[0]; $('colourHueFromNum').value = r.hue[0];
        $('colourHueTo').value = r.hue[1]; $('colourHueToNum').value = r.hue[1];
        $('colourHueRows').classList.toggle('off', !r.hueOn);
        $('colourHueStrip').classList.toggle('off', !r.hueOn);
        ['colourHueFrom', 'colourHueFromNum', 'colourHueTo', 'colourHueToNum'].forEach(id => { $(id).disabled = !r.hueOn; });
        // Dim what the range leaves out: one stretch when it wraps through red, else both ends.
        const [f, t] = r.hue;
        const dim = (el, from, to) => {
            el.style.left = `${from / 3.6}%`;
            el.style.width = `${Math.max(0, to - from) / 3.6}%`;
        };
        if (f <= t) { dim($('colourHueDimA'), 0, f); dim($('colourHueDimB'), t, 360); }
        else { dim($('colourHueDimA'), t, f); dim($('colourHueDimB'), 0, 0); }
        $('colourSatFrom').value = r.sat[0]; $('colourSatFromValue').textContent = r.sat[0];
        $('colourSatTo').value = r.sat[1]; $('colourSatToValue').textContent = r.sat[1];
        $('colourBrightFrom').value = r.bright[0]; $('colourBrightFromValue').textContent = r.bright[0];
        $('colourBrightTo').value = r.bright[1]; $('colourBrightToValue').textContent = r.bright[1];

        // How much of the model it would take, judged from the colour list.
        const box = $('colourRangeMatch');
        const list = swatches();
        if (!logic.rangeOnly(r)) {
            box.textContent = 'This range takes in every colour. Narrow the hue, strength or brightness to choose some.';
        } else if (!list.length) {
            box.textContent = '';
        } else {
            const hits = list.filter(s => logic.swatchInRange(s, r));
            const share = hits.reduce((sum, s) => sum + Number(s.share || 0), 0);
            box.innerHTML = hits.length
                ? `Takes in ${hits.length} of the model's ${list.length} colours, about ${text(pct(share))} of the surface `
                  + '<span class="doubt">(estimated from the colour list; Apply checks every face)</span>'
                : 'None of the colours in the list fall in this range '
                  + '<span class="doubt">(the list is a summary; Apply checks every face and may still find some)</span>';
        }
    }

    function applyRange() {
        const fn = bridge('recolour');
        if (!fn) { showError(MISSING); return; }
        const only = logic.rangeOnly(prefs.range);
        if (!only || busy) return;
        showError('');
        const slot = target.range;
        const done = `That colour range now ${slot ? `prints in ${describeTarget(slot)}` : 'prints as first painted'}. Undo takes it back.`;
        return run($('btnColourRangeApply'), 'Repainting…', async () => {
            takeEdit(await fn(slot, only), done);
        });
    }

    /* ---------- the brush ---------- */
    function brushRadius() {
        const v = viewer();
        return logic.brushRadius(prefs.brushSize, v && v.modelSize ? v.modelSize() : 0);
    }

    function renderLimit() {
        const select = $('colourBrushLimit');
        const sig = paletteKey();
        if (select.dataset.sig !== sig) {
            select.innerHTML = '<option value="all">Everything</option>'
                + '<option value="range">The colour range (set under Colour range)</option>'
                + '<option value="swatches"></option>'
                + palette().map(e => `<option value="f:${text(e.slot)}">What is now filament ${text(e.slot)} (${text(e.name)})</option>`).join('');
            select.dataset.sig = sig;
        }
        const pick = select.querySelector('option[value="swatches"]');
        pick.textContent = picked.size
            ? `The ${picked.size} selected model colour${picked.size === 1 ? '' : 's'}`
            : 'Selected model colours (none selected yet)';
        pick.disabled = !picked.size && prefs.brushLimit !== 'swatches';
        if (![...select.options].some(o => o.value === prefs.brushLimit)) prefs.brushLimit = 'all';
        select.value = prefs.brushLimit;
        select.disabled = prefs.brushMode === 'fill';
        // Replace colour has its own limit: the colour chosen under Replace.
        $('colourBrushLimitRow').classList.toggle('hidden', prefs.brushMode === 'replace');
        // Otherwise the whole choice, for when the box is too narrow to show all of it.
        const chosen = select.selectedOptions[0];
        select.title = prefs.brushMode === 'fill' ? 'Fill patch always fills the whole patch, so it has no limit.'
            : (chosen ? chosen.textContent : '');
    }

    function renderBrushMode() {
        $('colourBrushMode').querySelectorAll('button').forEach(b => {
            const on = b.dataset.mode === prefs.brushMode;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
        });
        const replacing = prefs.brushMode === 'replace';
        $('colourBrushModeHint').textContent = {
            fill: 'Click a patch of one filament: all of it, out to where another filament starts, takes the colour below.',
            replace: 'Paint over the model: only the colour under Replace changes to the one under With. '
                + 'Every other colour inside the ring stays exactly as it is.',
        }[prefs.brushMode] || 'Drag over the model to paint a band as wide as the ring.';
        $('colourReplaceRow').classList.toggle('hidden', !replacing);
        $('colourBrushTargetLabel').textContent = replacing ? 'With' : 'Paint with';
        $('colourBrushSize').value = prefs.brushSize;
        $('colourBrushSizeValue').textContent = `${prefs.brushSize}%`;
        $('colourBrushSize').title = `${prefs.brushSize}% of the model's largest side. `
            + 'While painting, [ and ] or Shift + mouse wheel change it.';
        $('colourBrushSize').disabled = prefs.brushMode === 'fill';
    }

    function renderBanner() {
        const banner = $('brushBanner');
        banner.classList.toggle('hidden', !brushOn);
        if (!brushOn) return;
        const slot = target.brush;
        const e = entryOf(slot);
        $('brushBannerDot').style.background = e ? cleanHex(e.hex) : 'transparent';
        $('brushBannerDot').style.borderStyle = e ? 'solid' : 'dashed';
        const waiting = strokes.length ? ` · ${strokes.length} more waiting` : '';
        let says;
        if (prefs.brushMode === 'fill') {
            says = slot ? `Fill with ${describeTarget(slot)}: click a patch on the model`
                : 'Put back as first painted: click a patch on the model';
        } else if (prefs.brushMode === 'replace') {
            says = `Replacing ${describeTarget(target.replace)} with ${describeTarget(slot)}: drag on the model`;
        } else {
            says = slot ? `Painting with ${describeTarget(slot)}: drag on the model`
                : 'Putting back as first painted: drag on the model';
        }
        const resize = prefs.brushMode === 'fill' ? '' : ' · [ ] resize';
        $('brushBannerText').textContent = says + (painting ? ` · applying…${waiting}` : `${resize} · Esc to stop`);
    }

    /* Tell the viewer what the brush is now. */
    function pushBrush() {
        const v = viewer();
        if (!brushOn || !v || !v.setBrush) return;
        const e = entryOf(target.brush);
        v.setBrush({
            // To the viewer, replacing is painting: what changes is decided by the engine.
            mode: prefs.brushMode === 'fill' ? 'fill' : 'paint',
            radius: brushRadius(),
            // The trail shows the filament's colour; "put back" draws a neutral light trail.
            colour: e ? cleanHex(e.hex) : '#e6e8eb',
            onStroke: points => paintStroke(points),
            onFill: point => fillAt(point),
        });
    }

    function startBrush() {
        const v = viewer();
        if (brushOn || !paint() || !v || !v.setBrush) return;
        if (!bridge('brush_colours')) { showError(MISSING); return; }
        showError('');
        brushOn = true;
        // The paint has to be on screen to paint on it, over any piece colours.
        $('chkColourShow').checked = true;
        syncViewport(true);
        if (v.clearHighlight) v.clearHighlight();
        pushBrush();
        renderBanner();
        updateButtons();
        if (app().setStatus) app().setStatus('Brush on: drag on the model to paint. Esc stops.', 'ok', 4000);
    }

    function stopBrush() {
        if (!brushOn) return;
        brushOn = false;
        const v = viewer();
        if (v && v.setBrush) v.setBrush(null);
        renderBanner();
        if ($('btnColourBrush')) updateButtons();
    }

    /* Strokes go to the engine one at a time, in order. One made while the last is
       still being painted waits its turn; only the final answer is drawn, since each
       answer holds everything before it. */
    function queueStroke(job) {
        if (busy && !painting) {
            const v = viewer();
            if (v && v.clearBrushTrail) v.clearBrushTrail();
            note('Meshwright is still busy with the last change. Paint again once it finishes.');
            return;
        }
        strokes.push(job);
        renderBanner();
        if (!painting) drainStrokes();
    }

    async function drainStrokes() {
        painting = true;
        busy = true;
        showError('');
        updateButtons();
        renderBanner();
        let held = null;   // an answer not yet drawn because a newer one is coming
        try {
            while (strokes.length) {
                const job = strokes.shift();
                renderBanner();
                let res;
                try {
                    res = await job.send();
                } catch (e) {
                    res = { success: false, error: `${e && e.message ? e.message : e}. Try the stroke again` };
                }
                if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
                if (!res || !res.success) {
                    strokes.length = 0;
                    if (held) { takeEdit(held, null); held = null; }
                    takeEdit(res, null);
                    break;
                }
                if (res.unchanged) { if (res.colours) colours = res.colours; note(res.reason || 'Nothing needed to change.'); continue; }
                if (strokes.length) { held = res; continue; }
                held = null;
                takeEdit(res, job.done);
            }
            if (held) takeEdit(held, null);
        } finally {
            painting = false;
            busy = false;
            const v = viewer();
            if (v && v.clearBrushTrail) v.clearBrushTrail();
            render();
        }
    }

    function paintStroke(points) {
        const fn = bridge('brush_colours');
        if (!fn) { showError(MISSING); return; }
        const replacing = prefs.brushMode === 'replace';
        const { only, problem } = replacing
            ? logic.replaceOnly(target.replace, target.brush, palette().length)
            : logic.brushOnly(prefs.brushLimit, { range: prefs.range, swatches: picked, filaments: palette().length });
        if (problem) {
            const v = viewer();
            if (v && v.clearBrushTrail) v.clearBrushTrail();
            note(problem);
            return;
        }
        const slot = target.brush, radius = brushRadius();
        let done = slot ? `Painted in ${describeTarget(slot)}. Undo takes the stroke back.`
            : 'Put back as first painted. Undo takes the stroke back.';
        if (replacing) {
            const from = describeTarget(target.replace);
            done = `${from.charAt(0).toUpperCase()}${from.slice(1)} replaced with ${describeTarget(slot)} where you painted; `
                + 'nothing else changed. Undo takes the stroke back.';
        }
        queueStroke({ send: () => fn(points, radius, slot, only), done });
    }

    function fillAt(point) {
        const fn = bridge('fill_colours');
        if (!fn) { showError(MISSING); return; }
        const slot = target.brush;
        const done = slot ? `That patch is now ${describeTarget(slot)}. Undo takes it back.`
            : 'That patch is back as first painted. Undo takes it back.';
        queueStroke({ send: () => fn(point, slot), done });
    }

    function toggleBrush() {
        if (brushOn) stopBrush(); else startBrush();
    }

    /* ---------- tidy ---------- */
    function renderTidyHint() {
        const d = prefs.detail;
        $('colourTidyHint').textContent = d > 0
            ? `After changes by hand: repaints patches smaller than ${limitText(d)} (the smallest colour detail above) `
              + 'to match what surrounds them, and smooths ragged edges.'
            : 'After changes by hand: smooths ragged edges. Specks are kept, because the smallest colour detail above is 0.';
    }

    function tidy() {
        const fn = bridge('tidy_colours');
        if (!fn) { showError(MISSING); return; }
        if (busy) return;
        showError('');
        prefs.detail = clampDetail($('colourDetail').value);
        $('colourDetail').value = prefs.detail;
        savePrefs();
        return run($('btnColourTidy'), 'Tidying…', async () => {
            takeEdit(await fn(prefs.detail), 'Specks and ragged edges tidied. Undo takes it back.');
        });
    }

    function renderTools() {
        if (!paint()) { stopBrush(); return; }
        clampTargets();
        Object.keys(PICKERS).forEach(renderPicker);
        renderSwatches();
        renderRange();
        renderLimit();
        renderBrushMode();
        renderBanner();
        renderTidyHint();
    }

    /* ---------- walls ---------- */
    function minWall() {
        const raw = $('colourMinWall').value.trim();
        if (!raw) return 0;
        const n = parseFloat(raw);
        if (!Number.isFinite(n) || n < 0) { $('colourMinWall').value = ''; return 0; }
        return Math.min(10, n);
    }

    let lastWalls = null;     // the wall check on screen, for its model's tab to come back to

    function clearWalls() {
        wallsThin = false;
        lastWalls = null;
        $('wallResult').innerHTML = '';
    }

    function wallNote(message) {
        $('wallResult').innerHTML = `<div class="ring-note">${text(message)}</div>`;
    }

    function showWallCheck(w) {
        lastWalls = w || null;
        const box = $('wallResult');
        if (w && w.too_small) { showTooSmall(w); return; }
        if (!w || !w.available) {
            wallsThin = false;
            wallNote((w && w.reason) || 'The walls could not be measured. Run Repair first, then check again.');
            return;
        }
        const limit = limitText(w.min_wall_mm);
        const thin = Number(w.thin_share) > 0;
        wallsThin = thin;
        // What could not be confirmed is said beside the number it belongs to.
        const partial = w.measured_share != null && w.measured_share < 0.98
            ? ` <span class="doubt">of the ${pct(w.measured_share)} of the surface that could be measured</span>` : '';
        const sampled = w.sampled ? ' <span class="doubt">(estimated from a sample of the surface)</span>' : '';
        const verdict = thin
            ? `Thinnest wall ${mm(w.thinnest_mm)}; ${pct(w.thin_share)} of the surface is thinner than ${limit}`
            : `Every wall is at least ${limit}`;
        box.innerHTML = `<div class="print-verdict ${thin ? 'warn' : 'good'}">${text(verdict)}</div>`
            + '<table class="wall-facts">'
            + `<tr><td>Thinnest wall</td><td>${mm(w.thinnest_mm)}</td></tr>`
            + `<tr><td>Typical wall</td><td>${mm(w.typical_mm)}</td></tr>`
            + `<tr><td>Thinner than ${text(limit)}</td><td>${pct(w.thin_share)}${partial}${sampled}</td></tr>`
            + '</table>'
            + (thin ? '<p class="hint" style="margin-top:6px">Thicken thin walls moves the surface outward '
                + `there, smoothly and at most ${text(limitText(w.min_wall_mm / 2))} at a time, so spikes and claws keep their shape. `
                + 'Colours stay where they are, and you can undo it.</p>'
                + '<button type="button" class="btn btn-primary wide" data-thicken>Thicken thin walls</button>' : '');
        wireThicken(box);

        const points = Array.isArray(w.points) ? w.points : [];
        if (thin && points.length && viewer()) {
            // The same shape as every other finding, so it lights up the same way.
            const issue = {
                id: 'thin_walls', severity: 'warning', title: 'Where the walls are too thin',
                detail: `Click to show the thinnest places on the model (${points.length} shown).`,
                count: w.thin_faces, location: { points, total: points.length },
            };
            const list = document.createElement('ul');
            list.className = 'issues';
            const item = document.createElement('li');
            item.className = `${issue.severity} locatable`;
            item.innerHTML = `<div><div class="t">${text(issue.title)}</div><div class="d">${text(issue.detail)}</div></div>`;
            item.tabIndex = 0;
            item.setAttribute('role', 'button');
            const toggle = () => {
                const on = item.classList.toggle('active');
                if (on) viewer().highlight(issue.location); else viewer().clearHighlight();
            };
            item.addEventListener('click', toggle);
            item.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); } });
            list.appendChild(item);
            box.appendChild(list);
        }
    }

    /* The fix is offered in the answer itself, where the eye already is. */
    function wireThicken(box) {
        const again = box.querySelector('[data-thicken]');
        if (again) again.addEventListener('click', () => thicken(false));
    }

    /* The model is in the wrong units: say so, and offer the one thing that fixes it. */
    function showTooSmall(w) {
        wallsThin = false;
        const small = w.too_small, box = $('wallResult');
        const guess = small.suggested_mm
            ? `<p class="hint">${text(`${small.suggested_mm} mm is its size if it was made in ${small.suggested_unit}. Change it to the size you want to print.`)}</p>`
            : '';
        box.innerHTML = '<div class="print-verdict warn">The model is too small to print, not too thin</div>'
            + `<div class="ring-note">${text(w.reason)}</div>`
            + '<div class="colour-field"><label class="colour-inline" for="colourRealSize">'
            + '<span>Longest side should be (mm)</span>'
            + `<input type="number" id="colourRealSize" step="1" min="1" max="2000" value="${small.suggested_mm || ''}"></label></div>`
            + guess
            + '<button type="button" id="btnSetSize" class="btn wide">Set size and check walls again</button>';
        $('btnSetSize').addEventListener('click', setSize);
    }

    function setSize() {
        const fn = bridge('set_size');
        if (!fn) { wallNote(MISSING); return; }
        const size = parseFloat($('colourRealSize').value);
        if (!Number.isFinite(size) || size <= 0) {
            $('colourRealSize').focus();
            if (app().setStatus) app().setStatus('Type the size in millimetres first, for example 150', 'error', 4000);
            return;
        }
        let done = false;
        return run($('btnSetSize'), 'Setting size…', async () => {
            const res = await fn(size);
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                wallNote((res && res.error) || 'The size could not be set. Try again.');
                return;
            }
            if (!res.unchanged) {
                show(res);                       // a new size: frame the model afresh
                if (app().setStatus) app().setStatus(`Model is now ${size} mm along its longest side. Undo puts it back.`, 'ok', 5000);
            }
            done = true;
        }, WALL_CARD).then(() => (done ? checkWalls() : undefined));   // one job at a time: measure once this one is over
    }

    function showThicken(w, changed) {
        const box = $('wallResult');
        const before = (w && w.before) || {}, after = (w && w.after) || {};
        const notes = (w && w.notes) || [];
        let verdict, cls;
        if (changed) {
            const left = Number(after.thin_share) > 0;
            verdict = !left ? 'Walls thickened'
                : w.stepped ? `Walls thickened by up to ${mm(w.step_mm)}; some are still under the limit`
                    : 'Walls thickened, but some are still too thin';
            cls = left ? 'warn' : 'good';
            wallsThin = left;
        } else {
            const wasThin = Number(before.thin_share) > 0;
            verdict = wasThin ? 'The thin walls could not be thickened' : 'No wall needed thickening';
            cls = wasThin ? 'warn' : 'good';
            wallsThin = false;
        }
        const rows = [['Thinnest wall', `${mm(before.thinnest_mm)}${changed ? ` → ${mm(after.thinnest_mm)}` : ''}`],
            ['Too thin', `${before.thin_share == null ? 'could not be measured' : pct(before.thin_share)}`
                + (changed ? ` → ${after.thin_share == null ? 'could not be measured' : pct(after.thin_share)}` : '')
                + ' of the surface']];
        if (changed) {
            rows.push(['Points moved', `${Number(w.vertices_moved || 0).toLocaleString()}, at most ${mm(w.largest_move_mm)}`]);
        }
        box.innerHTML = `<div class="print-verdict ${cls}">${text(verdict)}</div>`
            + `<table class="wall-facts">${rows.map(([k, v]) => `<tr><td>${text(k)}</td><td>${text(v)}</td></tr>`).join('')}</table>`
            + (notes.length ? `<ul class="colour-notes">${notes.map(n => `<li>${text(n)}</li>`).join('')}</ul>` : '')
            + (changed ? '<p class="hint">Undo puts the walls back as they were.</p>' : '')
            + (changed && wallsThin
                ? `<button type="button" class="btn wide" data-thicken>${w.stepped && w.step_mm
                    ? text(`Thicken again (up to ${mm(w.step_mm)} more)`) : 'Thicken again'}</button>` : '');
        wireThicken(box);
    }

    function checkWalls() {
        const fn = bridge('wall_check');
        if (!fn) { wallNote(MISSING); return; }
        if (viewer()) viewer().clearHighlight();
        return run($('btnWallCheck'), 'Checking…', async () => {
            const res = await fn(minWall(), 0);
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                wallsThin = false;
                wallNote((res && res.error) || 'The walls could not be checked. Try again.');
                return;
            }
            showWallCheck(res.walls);
        }, WALL_CARD);
    }

    function thicken(force) {
        const fn = bridge('thicken_walls');
        if (!fn) { wallNote(MISSING); return; }
        if (viewer()) viewer().clearHighlight();
        return run($('btnWallThicken'), 'Thickening…', async () => {
            const res = await fn(minWall(), 0, !!force);
            if (res && res.rejected && app().handleRejected) {
                app().handleRejected(res, () => thicken(true));
                wallNote('The change was not applied: it would have made the model worse in another way. '
                    + 'Keep the model as it is, or choose Apply anyway in the box that opened.');
                return;
            }
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                wallNote((res && res.error) || 'The walls could not be thickened. Try Repair first, then again.');
                return;
            }
            if (res.unchanged) { showThicken(res.walls, false); return; }
            keepWalls = true;
            show(res);
            showThicken(res.walls, true);
            if (app().setStatus) app().setStatus('Thin walls thickened', 'ok', 4000);
        }, WALL_CARD);
    }

    /* ---------- export ---------- */
    function exportColour() {
        const select = $('selExportFormat'), button = $('btnExport');
        if (!select || !button || button.disabled) return;
        // The Export card does the saving; this only chooses the format for it.
        select.value = '3mf';
        select.dispatchEvent(new Event('change', { bubbles: true }));
        button.click();
    }

    /* ---------- following the model ---------- */
    /* Which state of which model's tab the panel describes, from an engine answer. */
    function follow(res) {
        if (!res) return;
        if (res.state_id != null) stateNow = res.state_id;
        if (res.tab_id) tabNow = String(res.tab_id);
    }

    function refresh(res) {
        const had = !!paint();
        colours = (res && res.colours) || null;
        stateNow = null;
        follow(res);
        if (!keepWalls) clearWalls();
        keepWalls = false;
        const now = !!paint();
        // A file just opened, new paint, or the model put back to its original colours
        // shows them, even if a shading mode had been chosen over the last ones.
        // Leaving it alone otherwise respects the switch.
        if (res && logic.showsAfter(res.operation, had, now)) $('chkColourShow').checked = true;
        const claim = takeOver || (!had && now);
        takeOver = false;
        render();
        syncViewport(claim);
        if (had !== now && window.meshwrightSlicer) window.meshwrightSlicer.follow();
    }

    function clear() {
        stopBrush();
        strokes.length = 0;
        $('chkColourShow').checked = true;
        colours = null;
        stateNow = null;
        forgetChanges();
        forgetMix();
        // The card's result goes with the workspace, as before. A tab's own stays for
        // that tab: this also runs when a tab that is still busy comes on screen.
        mixExportResults.delete('');
        mixExportError = '';
        keepWalls = takeOver = false;
        picked = new Set();
        pickedFrom = '';
        clearWalls();
        showError('');
        note('');
        render();
    }

    /* A shading mode was chosen in the viewport: the colours step aside for it, and
       the switch in Colour printing is what brings them back. */
    function dropPaintView() {
        stopBrush();
        const show = $('chkColourShow');
        const ownWasShowing = show.checked && viewSwitch().shows === 'own';
        show.checked = false;
        if (viewer()) viewer().hidePaint();
        renderSource();
        // Colour printing starts shut, so the switch may be out of sight: say where it is.
        // Only for the model's own colours; reduced ones were put on screen from that card.
        if (ownWasShowing && app().toast) {
            app().toast('own-colours-hidden', {
                kind: 'info', title: 'The model\'s colours are hidden', ms: 9000,
                body: 'To see them again, open Colour printing and tick "Show the model\'s colours in the viewport".',
            });
        }
    }

    /* ---------- model tabs (tabs.js) ----------
       What this panel was showing for a model, kept while another model's tab is on
       screen and put back when it returns. The preferences are everyone's and stay. */
    function snapshot() {
        return { picked: [...picked], pickedFrom, show: $('chkColourShow').checked, walls: lastWalls };
    }

    function restore(saved) {
        if (!saved) return;
        const show = !!saved.show;
        if ($('chkColourShow').checked !== show) {
            $('chkColourShow').checked = show;
            syncViewport(false);
        }
        picked = new Set(Array.isArray(saved.picked) ? saved.picked : []);
        pickedFrom = saved.pickedFrom || '';
        if (saved.walls) showWallCheck(saved.walls);
        render();
    }

    /* The tab is being left: a brush stroke half-way belongs to this model, not the next. */
    function leave() {
        stopBrush();
        strokes.length = 0;
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        loadPrefs();

        const fold = $('colourFold');
        try { if (localStorage.getItem(REMEMBER_OPEN) === '1') fold.open = true; } catch { /* no memory, no matter */ }
        fold.addEventListener('toggle', () => {
            try { localStorage.setItem(REMEMBER_OPEN, fold.open ? '1' : '0'); } catch { /* fine */ }
            if (fold.open) render();
        });

        // Filaments: a radio group of buttons; arrow keys move along it.
        $('colourCount').addEventListener('click', e => {
            const b = e.target.closest('button[data-count]');
            if (b) chooseCount(Number(b.dataset.count), false);
        });
        $('colourCount').addEventListener('keydown', e => {
            const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            const { top } = countChoices();
            // Along the buttons offered; + is the way to more.
            if (step) { e.preventDefault(); chooseCount(Math.min(top, prefs.count + step), true); }
            else if (e.key === 'Home') { e.preventDefault(); chooseCount(2, true); }
            else if (e.key === 'End') { e.preventDefault(); chooseCount(top, true); }
        });
        $('btnColourCountMore').addEventListener('click', () => {
            const { top, more } = countChoices();
            if (more) chooseCount(top + 1, false);
        });
        renderCount();

        // The printer, the filaments it holds or its layer height changed (printer.js).
        document.addEventListener('meshwright:printer', e => {
            const now = e && e.detail ? e.detail.id : null;
            // A different printer starts from its own number: what + offered was for the last one.
            if (countPrinter !== undefined && countPrinter !== now) shownTop = 0;
            countPrinter = now;
            renderCount();
            if (paint()) renderOrder();
            scheduleChanges();
            // Use CMYK mixes with this printer's tools, counted at its layer height.
            if (toolsState && toolsState.printerId !== now) forgetTools();
            renderMix();
            scheduleMix();
        });
        // The model's unit sets its height in millimetres, and so the layers.
        if ($('selUnit')) $('selUnit').addEventListener('change', () => { scheduleChanges(); scheduleMix(); });
        $('colourChanges').addEventListener('click', e => {
            if (e.target.closest('.colour-changes-printer') && window.meshwrightPrinter && window.meshwrightPrinter.goTo) {
                window.meshwrightPrinter.goTo();
            }
        });

        document.querySelectorAll('input[name="colourMode"]').forEach(r => {
            r.checked = r.value === prefs.mode;
            r.addEventListener('change', () => { if (r.checked) { prefs.mode = r.value; savePrefs(); } });
        });
        document.querySelectorAll('input[name="colourPriority"]').forEach(r => {
            r.checked = r.value === prefs.priority;
            r.addEventListener('change', () => { if (r.checked) { prefs.priority = r.value; savePrefs(); } });
        });

        const ownedFold = $('colourOwnedFold');
        ownedFold.open = !!prefs.ownedOpen || (prefs.ownedOnly && prefs.owned.length > 0);
        ownedFold.addEventListener('toggle', () => { prefs.ownedOpen = ownedFold.open; savePrefs(); });
        $('chkColourOwned').addEventListener('change', () => {
            if ($('chkColourOwned').checked && !prefs.owned.length) {
                // Ticking with nothing listed would quietly do nothing; start a list instead.
                prefs.owned.push(STARTERS[0]);
            }
            prefs.ownedOnly = $('chkColourOwned').checked;
            savePrefs();
            renderOwned();
        });
        $('btnColourAddOwned').addEventListener('click', () => {
            if (prefs.owned.length >= MAX_OWNED) return;
            prefs.owned.push(STARTERS[prefs.owned.length % STARTERS.length]);
            prefs.ownedOnly = true;
            savePrefs();
            renderOwned();
            const swatches = $('colourOwnedList').querySelectorAll('input[type=color]');
            if (swatches.length) swatches[swatches.length - 1].focus();
        });
        renderOwned();

        $('colourDetail').value = prefs.detail;
        $('colourDetail').addEventListener('change', () => {
            prefs.detail = clampDetail($('colourDetail').value);
            $('colourDetail').value = prefs.detail;
            savePrefs();
        });

        $('btnColourReduce').addEventListener('click', reduce);
        $('btnColourClear').addEventListener('click', clearColours);
        $('chkColourShow').addEventListener('change', () => { syncViewport(true); renderSource(); });
        $('btnWallCheck').addEventListener('click', checkWalls);
        $('btnWallThicken').addEventListener('click', () => thicken(false));
        $('colourMinWall').addEventListener('change', () => {
            // A different limit makes the last check's answer about something else.
            if (wallsThin || $('wallResult').innerHTML) {
                clearWalls();
                updateButtons();
            }
        });
        $('btnColourExport').addEventListener('click', exportColour);
        if ($('selExportFormat')) $('selExportFormat').addEventListener('change', updateExportNote);

        // ---- the hand tools ----
        $('btnColourAddFilament').addEventListener('click', addFilament);
        Object.keys(PICKERS).forEach(wirePicker);

        // Each section remembers being opened; shutting the brush's, or the card, ends painting.
        const subs = { swatches: 'colourSwatchFold', range: 'colourRangeFold', brush: 'colourBrushFold' };
        for (const [key, id] of Object.entries(subs)) {
            const sub = $(id);
            sub.open = !!prefs.open[key];
            sub.addEventListener('toggle', () => {
                prefs.open[key] = sub.open;
                savePrefs();
                if (key === 'range') markSwatches();
                if (key === 'brush' && !sub.open) stopBrush();
            });
        }
        fold.addEventListener('toggle', () => { if (!fold.open) stopBrush(); });

        $('colourSwatches').addEventListener('click', e => {
            const b = e.target.closest('.swatch-chip');
            if (b && !b.disabled) toggleSwatch(Number(b.dataset.id));
        });
        $('btnColourSwatchApply').addEventListener('click', applySwatches);
        $('btnColourSwatchClear').addEventListener('click', () => {
            picked = new Set();
            markSwatches();
            renderLimit();
            updateButtons();
        });

        // Colour range: sliders follow as they move; the number boxes on change, so
        // a half-typed number is not snapped to something else under the cursor.
        const pairOf = (key, i, value) => {
            const r = { ...prefs.range, hue: [...prefs.range.hue], sat: [...prefs.range.sat], bright: [...prefs.range.bright] };
            r[key][i] = Number(value);
            return r;
        };
        [['colourHueFrom', 'hue', 0], ['colourHueTo', 'hue', 1], ['colourSatFrom', 'sat', 0], ['colourSatTo', 'sat', 1],
         ['colourBrightFrom', 'bright', 0], ['colourBrightTo', 'bright', 1]].forEach(([id, key, i]) => {
            $(id).addEventListener('input', () => setRange(pairOf(key, i, $(id).value)));
        });
        [['colourHueFromNum', 0], ['colourHueToNum', 1]].forEach(([id, i]) => {
            $(id).addEventListener('change', () => setRange(pairOf('hue', i, $(id).value)));
        });
        $('chkColourHue').addEventListener('change', () => setRange({ ...prefs.range, hueOn: $('chkColourHue').checked }));
        $('colourRangePresets').addEventListener('click', e => {
            const b = e.target.closest('button[data-preset]');
            if (b && PRESETS[b.dataset.preset]) setRange(PRESETS[b.dataset.preset]);
        });
        $('btnColourRangeApply').addEventListener('click', applyRange);

        // Brush.
        $('btnColourBrush').addEventListener('click', toggleBrush);
        $('btnBrushStop').addEventListener('click', stopBrush);
        $('colourBrushMode').addEventListener('click', e => {
            const b = e.target.closest('button[data-mode]');
            if (!b) return;
            prefs.brushMode = b.dataset.mode;
            savePrefs();
            renderBrushMode();
            renderLimit();
            renderBanner();
            pushBrush();
        });
        function setBrushSize(percent) {
            prefs.brushSize = Math.min(15, Math.max(0.5, Number(percent) || 2));
            $('colourBrushSize').value = prefs.brushSize;
            $('colourBrushSizeValue').textContent = `${prefs.brushSize}%`;
            $('colourBrushSize').title = `${prefs.brushSize}% of the model's largest side. `
                + 'While painting, [ and ] or Shift + mouse wheel change it.';
            pushBrush();
        }
        $('colourBrushSize').addEventListener('input', () => setBrushSize($('colourBrushSize').value));
        $('colourBrushSize').addEventListener('change', savePrefs);

        // [ and ] and Shift + mouse wheel change the size while the brush is on, the way
        // painting programs do, so the ring can be fitted to a patch without leaving it.
        // Fill patch has no ring, so they do nothing there.
        let sizeSaveTimer = 0;
        function stepBrushSize(direction) {
            if (!brushOn || prefs.brushMode === 'fill') return false;
            const next = logic.brushStep(prefs.brushSize, direction);
            if (next !== prefs.brushSize) {
                setBrushSize(next);
                clearTimeout(sizeSaveTimer);
                sizeSaveTimer = setTimeout(savePrefs, 600);
            }
            if (app().setStatus) app().setStatus(`Brush size ${prefs.brushSize}%`, 'ok', 1200);
            return true;
        }
        document.addEventListener('keydown', e => {
            if ((e.key !== '[' && e.key !== ']') || e.ctrlKey || e.altKey || e.metaKey) return;
            const t = e.target;
            if (t && (t.isContentEditable || /^(TEXTAREA|SELECT)$/.test(t.tagName)
                || (t.tagName === 'INPUT' && !/^(range|radio|checkbox|button)$/.test(t.type)))) return;
            if (stepBrushSize(e.key === ']' ? 1 : -1)) e.preventDefault();
        });
        // Captured on the viewport before the camera sees it, so Shift + wheel resizes the
        // ring instead of zooming. Windows turns Shift + wheel into sideways scrolling, so
        // the step comes from whichever of the two deltas moved.
        $('dropZone').addEventListener('wheel', e => {
            if (!e.shiftKey || !brushOn || prefs.brushMode === 'fill') return;
            const delta = e.deltaY || e.deltaX;
            if (!delta) return;
            e.preventDefault();
            e.stopPropagation();
            stepBrushSize(delta < 0 ? 1 : -1);
        }, { capture: true, passive: false });
        $('colourBrushLimit').addEventListener('change', () => {
            prefs.brushLimit = $('colourBrushLimit').value;
            // A filament number means something only in this painting; keep it, but do not remember it.
            if (['all', 'range', 'swatches'].includes(prefs.brushLimit)) savePrefs();
            renderLimit();
        });
        // Esc leaves the brush, unless something on top of it (a menu, a dialog) is what it closes.
        document.addEventListener('keydown', e => {
            if (e.key !== 'Escape' || !brushOn) return;
            if (document.querySelector('.ctx-menu')) return;
            const open = id => { const el = $(id); return el && !el.classList.contains('hidden'); };
            if (open('modal') || open('about')) return;
            e.preventDefault();
            e.stopPropagation();
            stopBrush();
            if (app().setStatus) app().setStatus('Brush off', 'ok', 2000);
        }, true);

        $('btnColourTidy').addEventListener('click', tidy);
        $('colourDetail').addEventListener('change', renderTidyHint);

        // ---- Use CMYK ----
        $('chkColourMix').addEventListener('change', () => setMixOn($('chkColourMix').checked));
        $('colourInks').addEventListener('change', e => {
            const li = e.target.closest('li[data-index]');
            if (!li || e.target.type !== 'color' || !MX()) return;
            setInks(MX().setInk(prefs.mix.inks, Number(li.dataset.index), e.target.value));
        });
        $('colourInks').addEventListener('click', e => {
            const b = e.target.closest('[data-remove]');
            const li = b && b.closest('li[data-index]');
            if (!li || b.disabled || !MX()) return;
            const i = Number(li.dataset.index);
            const next = MX().removeInk(prefs.mix.inks, i);
            if (!next) return;
            setInks(next);
            const left = $('colourInks').querySelectorAll('[data-remove]');
            const focus = left[Math.min(i, left.length - 1)];
            (focus && !focus.disabled ? focus : $('btnColourInkAdd')).focus();
        });
        $('btnColourInkAdd').addEventListener('click', () => {
            const next = MX() && MX().addInk(prefs.mix.inks);
            if (next) setInks(next, next.length - 1);
        });
        $('btnColourInksReset').addEventListener('click', () => {
            if (MX()) setInks(MX().cleanInks(MX().DEFAULT_INKS));
            $('btnColourInkAdd').focus();
        });
        // The printer's tools: a role or a colour changed in a row, Reset, and the links
        // to Print check, where the printer is chosen.
        $('colourToolsList').addEventListener('change', e => {
            const li = e.target.closest('li[data-index]');
            const L = MX();
            if (!li || !L || !toolsState || !toolsState.tools) return;
            const i = Number(li.dataset.index);
            if (e.target.tagName === 'SELECT') changeTools(L.setSlotRole(toolsState.tools, i, e.target.value));
            else if (e.target.type === 'color') changeTools(L.setSlotColour(toolsState.tools, i, e.target.value));
        });
        $('btnColourToolsReset').addEventListener('click', () => {
            changeTools(null, true);
            const first = $('colourToolsList').querySelector('select');
            if (first) first.focus();
        });
        $('colourMixBody').addEventListener('click', e => {
            if (e.target.closest('.mix-tools-printer') && window.meshwrightPrinter && window.meshwrightPrinter.goTo) {
                window.meshwrightPrinter.goTo();
            }
        });
        // Export the mix: the heights and backing are kept; the two saves; Hide on a result.
        fillExportSelects();
        [['selMixLayer', 'layer_mm'], ['selMixFirst', 'first_layer_mm'], ['selMixBacking', 'backing']].forEach(([id, key]) => {
            $(id).addEventListener('change', () => setMixExport(key, $(id).value));
        });
        $('btnMixExport').addEventListener('click', () => exportMix('mixed'));
        $('btnMixCard').addEventListener('click', () => exportMix('card'));
        $('colourMixExportResult').addEventListener('click', e => {
            if (!e.target.closest('[data-dismiss]')) return;
            const shown = exportShownNow();
            if (shown) mixExportResults.delete(shown.tab);
            renderMixExport();
            // The box under the pointer is gone: focus goes to a control that can take
            // it (a disabled button cannot, and the keyboard would start from the top).
            const next = [$('btnMixExport'), $('btnMixCard'), $('selMixLayer')].find(el => el && !el.disabled);
            if (next) next.focus();
        });

        const toolsFold = $('colourToolsFold');
        toolsFold.open = !!prefs.open.tools;
        toolsFold.addEventListener('toggle', () => { prefs.open.tools = toolsFold.open; savePrefs(); });

        $('colourMixView').addEventListener('click', e => {
            const b = e.target.closest('button[data-view]');
            if (b) chooseView(b.dataset.view, false);
        });
        $('colourMixView').addEventListener('keydown', e => {
            const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            if (!step || !MX()) return;
            e.preventDefault();
            const views = MX().VIEWS;
            chooseView(views[(views.indexOf(mixView) + step + views.length) % views.length], true);
        });
        // Shut, the card cannot say what Ideal or Out of reach mean: the model shows its own colours.
        fold.addEventListener('toggle', followMixView);

        render();
    });

    window.meshwrightColour = {
        refresh, clear, dropPaintView, stopBrush, logic, checkWalls, snapshot, restore, leave, exported,
        // Whether the model on screen is painted with filaments (Open in slicer picks a filament slicer).
        painted: () => !!paint() && hasModel(),
    };
})();
