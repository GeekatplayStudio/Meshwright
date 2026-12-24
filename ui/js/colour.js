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
 * There are two ways to print the colours, chosen at the top of the card and
 * remembered: One filament per colour (the count, grouping and Reduce colours below)
 * and Full colour, which groups the model's own colours into up to 64 and mixes each
 * from the printer's Colour tools (cyan, magenta, yellow, white and black by default):
 * the tools or inks, a Colours choice, Make full colour, then the views, the stats,
 * Export full colour, calibrating and the card (mix.js has the rules and the words).
 * A Full colour paint is just paint: switching back keeps it until Reduce colours runs.
 *
 * Colours from a picture, under Reduce colours and shut until wanted, is the other way to
 * a filament paint: the model in the few colours of the picture it was made from, each
 * where the picture shows it (engine colours_from_picture). Its answer carries an image
 * of the model's outline over the picture; that is kept for the tab while the paint is
 * the one it made, and the words about it are in `logic` (logic.picture*).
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
        open: { swatches: false, range: false, brush: false, tools: false, picture: false, shape: false },
        way: 'filaments', fullCount: 0,
        // Follow the shape: edge steepness, the largest stray patch, and its two boxes.
        shape: { steep: 40, maxFaces: 20, follow: true, sides: true },
        // Colours from a picture: 0 is "As in the picture".
        pictureCount: 0,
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

    // Colours from a picture (engine colours_from_picture, engine/picture_colours.py).
    const PICTURE_TOP = 16;            // picture_colours.py MAX_COLOURS: the most a picture is said to have
    const PICTURE_MIN_FIT = 0.8;       // picture_colours.py MIN_FIT: placed by where they are from here up
    const PICTURE_MISSING = 'This copy of Meshwright cannot take colours from a picture yet: its desktop part is '
        + 'older than this window. Close Meshwright and run install.bat again to bring both up to date.';

    // Full colour (mix.js): each colour mixed from a few filaments, previewed here and
    // saved by Export full colour.
    const MX = () => (window.meshwrightMix && window.meshwrightMix.logic) || null;
    const MIX_WAIT_MS = 150;
    const MIX_MISSING = 'This copy of Meshwright cannot preview mixed colours yet: its desktop part is older '
        + 'than this window. Close Meshwright and run install.bat again to bring both up to date.';
    const FULL_MISSING = 'This copy of Meshwright cannot print in full colour yet: its desktop part is older '
        + 'than this window. Close Meshwright and run install.bat again to bring both up to date.';
    const FULL_NO_COLOURS = 'This model has no colours of its own. Paint it, or open a textured model, then try again.';
    let topsApplied = null;   // {names, tools, before, key}: Use this order, while it is what is set
    let mixAnswer = null;     // {mix, key}: the last answer, and the colours and inks it is about
    let mixAsked = '';        // what was last asked, so the same question is not asked twice
    let mixSeq = 0;
    let mixTimer = 0;
    let mixError = '';
    let mixView = 'asked';    // what the viewport shows in Full colour: asked, ideal, printed (Layers) or reach
    // Calibrate to your printer (2.4.13): the engine's `calibration` status for the
    // printer mixed with, the card being measured, what was typed for each card (kept
    // per card path while the app runs, so closing the table loses nothing), the last
    // fit, and which call is under way ('read', 'fit', 'save', 'forget' or '').
    let calStatus = null;        // {printerId, cal}
    let calStatusAsked = null;   // the printer mixing_calibration was last asked about
    let calEpoch = 0;            // grows when a calibration is kept or forgotten: the mixes are asked again
    let calCard = null;          // read_mixing_card's answer for the card on screen, tiles cleaned
    const calTyped = new Map();  // card path -> {POS: text as typed or picked}
    const calExact = new Map();  // card path -> {POS: 'lab 52.1 -30.2 10.0'}: a pasted reading, sent as written
    let calFit = null;           // {path, key, res}: the last fit, of exactly these measurements
    let calBusy = '';
    let calError = '';
    let calSeq = 0;
    let calRefreshing = '';      // a card being read again quietly (the printer or filaments changed)
    let calDrawnFit = null;      // the fit the result box was last built for: rebuilt only when it changes
    let calPasteErrors = [];
    const CAL_MISSING = 'Calibrating needs a newer desktop part than this copy of Meshwright has. Close Meshwright '
        + 'and run install.bat again to bring both up to date.';
    // Export full colour: which save is under way ('full', 'card' or ''), the result box
    // of each tab's last one (mix.js exportResult; '' is the calibration card, which is
    // of no model) and why the last one failed.
    let mixExporting = '';
    const mixExportResults = new Map();
    let mixExportSeq = 0;
    const MIX_EXPORT_RESULTS = 16;   // tabs whose result is kept; the oldest goes first
    let mixExportError = '';
    let mixExportErrorTab = '';  // the tab whose save failed ('' for the card, which is of no model)
    let mixExportDrawn = null;   // the result the box was last built for: rebuilt only when it changes
    const MIX_EXPORT_MISSING = 'This copy of Meshwright cannot export full colour yet: its desktop part is older '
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
    // Colours from a picture: the overlay image of the last answer, {sig, url}, for this
    // tab (tabs.js keeps it with the tab through snapshot), and what the result box was
    // last built for, so it is rebuilt only when that changes.
    let pictureOverlay = null;
    let pictureDrawn = '';
    // The hand tools.
    // The filament each tool sends to; 0 = put back. `replace` is the one Replace colour takes away.
    // `raised` and `carved` are Follow the shape's; 0 there is "Leave as is".
    const target = { swatch: 1, range: 1, brush: 1, replace: 2, raised: 0, carved: 0 };
    let picked = new Set();   // ids of the model colours selected in the list
    let pickedFrom = '';      // which colour list those ids belong to
    let brushOn = false;
    let painting = false;     // brush strokes are with the engine
    const strokes = [];       // strokes made while an earlier one is still being painted
    // Follow the shape.
    let detailOnly = 0;       // Only details now in: a filament, or 0 for any colour
    let shapeFor = null;      // the filaments the choices above were made for
    let shapeTouched = false; // chosen by hand since, so kept while they still name a filament
    const detailsTabs = new Set();   // the tabs whose details were coloured, so one can be clicked out
    let pickOn = false;       // a click on the model leaves a detail out or puts it back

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

        /* ---- Follow the shape ---- */

        /* The remembered settings, made safe to use: how steep a side counts as a detail's
           edge (20-75°), the largest stray patch to fix (1-100,000 triangles), and the two
           boxes, both on unless turned off. `sides` is kept as chosen even while `follow`
           is off; it is only sent, and shown ticked, with `follow` on. */
        cleanShape(s) {
            const src = s && typeof s === 'object' ? s : {};
            return {
                steep: clampInt(src.steep, 20, 75, 40),
                maxFaces: clampInt(src.maxFaces, 1, 100000, 20),
                follow: src.follow !== false,
                sides: src.sides !== false,
            };
        },

        /* Where Colour the details starts: details now in the filament covering the most
           (the body), raised ones in the next most (the grey of the letters on a purple
           demon), carved ones left as they are. With one filament there is nothing to
           tell them apart by, so raised is left as is too. */
        shapeDefaults(palette) {
            const list = (Array.isArray(palette) ? palette : [])
                .filter(e => e && Number(e.slot) > 0)
                .slice()
                .sort((a, b) => (Number(b.share) || 0) - (Number(a.share) || 0) || Number(a.slot) - Number(b.slot));
            return {
                only: list[0] ? Number(list[0].slot) : 0,
                raised: list[1] ? Number(list[1].slot) : 0,
                carved: 0,
            };
        },

        /* The choices to show: each one kept while it still names a filament of this
           palette (0, "Any colour" or "Leave as is", always does), else its default.
           `kept` null: all defaults, for a model or a painting that is new. */
        shapeChoices(palette, kept) {
            const d = logic.shapeDefaults(palette);
            if (!kept || typeof kept !== 'object') return d;
            const slots = new Set((Array.isArray(palette) ? palette : []).map(e => Number(e && e.slot)));
            const pick = key => {
                const n = Math.round(Number(kept[key]));
                return Number.isFinite(n) && (n === 0 || slots.has(n)) ? n : d[key];
            };
            return { only: pick('only'), raised: pick('raised'), carved: pick('carved') };
        },

        /* Colour the details needs a filament for one kind at least. */
        detailsReady(raised, carved) {
            return Number(raised) > 0 || Number(carved) > 0;
        },

        /* After these the details coloured before belong to another painting (or none),
           so clicking one to leave it out is no longer offered. */
        detailsGone(operation, hasPaint) {
            return !hasPaint
                || /^(load|recover|revert|reduce_colours|colours_from_picture|full_colour|clear_colours)/
                    .test(String(operation || ''));
        },

        /* What Fix stray colours says when it changed something. */
        strayDone(res) {
            const r = res || {};
            const stray = r.stray || {};
            const faces = Number(r.repainted) || Number(stray.faces) || 0;
            const sides = Number(stray.sides) > 0 ? ' and on detail sides' : '';
            return `Fixed ${faces.toLocaleString('en-US')} face${faces === 1 ? '' : 's'} in stray patches${sides}. `
                + 'Undo takes it back.';
        },

        /* What Colour the details says when it changed something. */
        detailsDone(res) {
            const r = res || {};
            const n = Number(r.details) || 0;
            const faces = Number(r.repainted) || 0;
            const many = n === 1 ? 'detail' : 'details';
            return `Coloured ${n.toLocaleString('en-US')} ${many} (${faces.toLocaleString('en-US')} face${faces === 1 ? '' : 's'}). `
                + 'Click Pick details on the model to leave one out. Undo takes it all back.';
        },

        /* What a click on a detail says: left out, or coloured again. */
        toggleDone(res) {
            return res && res.left_out
                ? 'That detail is back to how it was. Click it again to colour it. Undo takes the click back.'
                : 'That detail is coloured again. Undo takes the click back.';
        },

        /* ---- Colours from a picture ---- */

        /* A remembered or chosen count: 0 for "As in the picture", else 2 to PICTURE_TOP. */
        cleanPictureCount(v) {
            const n = Math.round(Number(v));
            if (!Number.isFinite(n) || n <= 0) return 0;
            return Math.min(PICTURE_TOP, Math.max(2, n));
        },

        /* The counts offered, as Reduce offers its own: "As in the picture" (0) first, then
           2 up to what the printer holds (seven before one is known), and the count chosen
           if that is more; never past what a picture can be said to have. */
        pictureCountChoices(holds, chosen) {
            const h = Math.round(Number(holds)) || 0;
            const top = Math.min(PICTURE_TOP, Math.max(2, h || NO_PRINTER_TOP, logic.cleanPictureCount(chosen)));
            const choices = [0];
            for (let n = 2; n <= top; n++) choices.push(n);
            return { choices, top };
        },

        /* The tooltip of "As in the picture": the most it can be, said as the choices are capped. */
        pictureCountTitle() {
            return `Every colour the picture has, up to ${PICTURE_TOP}`;
        },

        pictureCountLabel(n) {
            const c = logic.cleanPictureCount(n);
            return c ? String(c) : 'As in the picture';
        },

        /* Whether the paint came from a picture, and so has a picture block to show. Hand
           edits afterwards keep it: it still says where the colours came from. */
        pictureShows(p) {
            return !!(p && p.mode === 'picture' && p.picture && typeof p.picture === 'object');
        },

        /* What tells one taking of colours from another: the overlay image travels only in
           the answer that made the paint, and is shown only beside that paint. The colours
           are part of it: the same picture taken again with another count can fit and see
           exactly as before (matched by likeness, nothing seen), yet have other colours. */
        pictureSig(block) {
            const b = block || {};
            const hexes = (Array.isArray(b.colours) ? b.colours : []).map(c => String(c && c.hex).toLowerCase()).join(',');
            return [b.file, b.method, b.fit_iou, b.visible_share, b.colour_consistency, hexes].map(v => String(v)).join('|');
        },

        /* How the colours were put on, in words: a headline with the outline fit beside it
           (and, when they were not placed, why, beside the number), and the engine's
           explanation under it. `noteIndex` is that note's place in the paint's notes, so
           the list below does not say it twice (-1 when there is none). */
        pictureMethod(block, notes) {
            const b = block || {};
            const list = Array.isArray(notes) ? notes.map(n => String(n)) : [];
            const fit = Number(b.fit_iou);
            const measured = b.fit_iou != null && Number.isFinite(fit);
            const fitText = measured ? `outline fit ${Math.round(fit * 100)}%` : 'outline fit not measured';
            if (b.method === 'place') {
                const at = list.findIndex(n => n.startsWith('Colours were placed from the picture'));
                let detail = at >= 0 ? list[at] : '';
                // The headline has the fit already: the rest of the engine's sentence is the news.
                const m = /^Colours were placed from the picture: the model's outline agrees with the figure's to [\d.]+%, and the picture shows ([\d.]+%) of its surface\. ([\s\S]+)$/.exec(detail);
                if (m) detail = `The picture shows ${m[1]} of the model. ${m[2]}`;
                else if (!detail && Number.isFinite(Number(b.visible_share)) && b.visible_share != null) {
                    detail = `The picture shows ${Math.round(Number(b.visible_share) * 100)}% of the model.`;
                }
                return { kind: 'place', headline: `Placed where the picture shows them — ${fitText}`, detail, noteIndex: at };
            }
            const at = list.findIndex(n => n.includes('most alike colour of the picture'));
            const why = !measured ? '' : fit < PICTURE_MIN_FIT
                ? ', too low to place them by where they are'
                : ', but the model\'s own colours do not line up with the picture\'s';
            return {
                kind: 'likeness',
                headline: `Matched by likeness, not by place — ${fitText}${why}`,
                detail: at >= 0 ? list[at]
                    : 'Each of the model\'s colours took the most alike colour of the picture, not the one in the same place.',
                noteIndex: at,
            };
        },

        /* What the result box shows, as one string: the box is rebuilt only when it changes,
           and changes whenever anything in it would (the colours included). */
        pictureDrawKey(block, notes, overlay) {
            const how = logic.pictureMethod(block, notes);
            const listed = logic.pictureColours(block);
            return [logic.pictureSig(block), String(overlay || '').length, how.headline, how.detail,
                logic.pictureColoursLead(block), listed.map(c => `${c.hex} ${c.label}`).join(',')].join('#');
        },

        /* The line under the overlay image. */
        pictureCaption() {
            return 'Orange is the model\'s outline. Red: the figure where the model is not. Blue: the model where the figure is not.';
        },

        /* The overlay image's alternative text. */
        pictureAlt(block) {
            const b = block || {};
            const fit = Number(b.fit_iou);
            const fitText = b.fit_iou != null && Number.isFinite(fit) ? `, outline fit ${Math.round(fit * 100)}%` : '';
            return `The picture ${b.file || ''} with the model's outline drawn over it${fitText}.`.replace(/ {2,}/g, ' ');
        },

        /* The picture's colours, for their swatches: largest first, as the engine sends them. */
        pictureColours(block) {
            const list = block && Array.isArray(block.colours) ? block.colours : [];
            return list.map(c => {
                const hex = cleanHex(c && c.hex);
                const name = (c && c.name) || hex.toUpperCase();
                const share = c && c.share_of_picture != null ? pct(c.share_of_picture) : '';
                return { hex, name, share, label: share ? `${name}, ${share} of the figure` : name };
            });
        },

        /* The heading over those swatches. */
        pictureColoursLead(block) {
            const n = block && Array.isArray(block.colours) ? block.colours.length : 0;
            const from = block && block.file ? ` in ${block.file}` : '';
            return `The ${n} colour${n === 1 ? '' : 's'}${from}`;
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
    // Full colour is the way chosen; and with a Full colour paint on the model, its
    // views, stats and export are about it.
    const wayFull = () => prefs.way === 'full' && !!MX();
    const fullOn = () => wayFull() && MX().isFull(paint());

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
        prefs.open = { swatches: !!open.swatches, range: !!open.range, brush: !!open.brush, tools: !!open.tools,
            picture: !!open.picture, shape: !!open.shape };
        // Follow the shape. Its filaments are not kept: a number means something only in one painting.
        prefs.shape = logic.cleanShape(prefs.shape);
        prefs.pictureCount = logic.cleanPictureCount(prefs.pictureCount);
        // How to print the colours (One filament per colour unless Full colour was chosen)
        // and how many colours Full colour makes (0 = Auto).
        prefs.way = MX() ? MX().cleanWay(prefs.way) : 'filaments';
        prefs.fullCount = MX() ? MX().cleanFullCount(prefs.fullCount) : 0;
        // The inks Full colour mixes when no printer's tools are used; which view was
        // showing is not kept. The old "Use CMYK" switch (mix.on) is no longer read.
        const mixSaved = prefs.mix && typeof prefs.mix === 'object' ? prefs.mix : {};
        // Export full colour: the method, the layer heights and the backing, kept with the
        // rest, and the distance the Layers view is seen from (0: as you zoom). Kept under
        // a new name in 2.6.2: the old distance_mm was 60 cm unless moved, and the view
        // now starts at "As you zoom", so everyone sees the real layers first.
        prefs.mix = { inks: MX() ? MX().cleanInks(mixSaved.inks) : [],
            ...(MX() ? MX().cleanExport(mixSaved) : {}),
            method: MX() ? MX().cleanMethod(mixSaved.method) : 'mixed',
            seen_mm: MX() ? MX().cleanDistance(mixSaved.seen_mm) : 0,
            // The backing was picked by hand: kept, rather than the default for the method
            // and tools (mix.js backingChoice).
            backing_set: !!mixSaved.backing_set };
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
    /* The catalogue machine of the printer chosen (one of My printers carries `spools`, what
       is loaded now in slot order), or null. */
    function machineNow() {
        const p = printerNow();
        const P = window.meshwrightPrinter;
        if (!p || !P || typeof P.machines !== 'function') return null;
        return P.machines().find(m => m.id === p.id) || null;
    }
    const spoolsOf = machine => (machine && Array.isArray(machine.spools) ? machine.spools : []);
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

    /* Colours from a picture's count: As in the picture on a row of its own, then the
       numbers as Reduce lays its own out. Rebuilt only when the choices change. */
    function renderPictureCount() {
        const box = $('colourPictureCount');
        if (!box) return;
        const { choices } = logic.pictureCountChoices(printerHolds(), prefs.pictureCount);
        const sig = choices.join(',');
        if (box.dataset.sig !== sig) {
            box.innerHTML = '';
            const numbers = choices.length - 1;
            const cols = Math.max(1, Math.min(numbers, 8));
            box.style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
            choices.forEach((n, i) => {
                const b = document.createElement('button');
                b.type = 'button';
                b.dataset.count = n;
                b.setAttribute('role', 'radio');
                b.textContent = logic.pictureCountLabel(n);
                if (n === 0) {
                    b.classList.add('colour-picture-all');
                    b.title = logic.pictureCountTitle();
                } else {
                    b.setAttribute('aria-label', `${n} colours`);
                    b.classList.add('row-next');
                    if ((i - 1) % cols === 0) b.classList.add('row-start');
                }
                box.appendChild(b);
            });
            box.dataset.sig = sig;
        }
        const chosen = logic.cleanPictureCount(prefs.pictureCount);
        box.querySelectorAll('button').forEach(b => {
            const on = Number(b.dataset.count) === chosen;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
        });
    }
    function choosePictureCount(n, focus) {
        prefs.pictureCount = logic.cleanPictureCount(n);
        savePrefs();
        renderPictureCount();
        if (focus) {
            const b = $('colourPictureCount').querySelector(`button[data-count="${prefs.pictureCount}"]`);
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
        // Full colour counts its own changes (the stats line under its views).
        if (!paint() || !hasModel() || !fn || wayFull()) { forgetChanges(); return; }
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
        // The spools of one of My printers decide which slot each filament goes in: edited
        // in My printers, the plan is asked for again.
        const spools = printer.mine ? spoolsOf(machineNow()).map(s => `${(s && s.hex) || ''}/${(s && s.material) || ''}`).join(',') : '';
        const key = [model, printer.id, printer.holds, printer.layer_mm, unit, spools].join('|');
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
        html.push(loadHtml(plan.load), purgeHtml(plan.purge));
        if (said.about) html.push(`<p class="hint changes-about">${text(said.about)}</p>`);
        changesBox(html.join(''));
    }

    const swatchHtml = (hex, cls = '') => `<i class="load-sw${cls ? ` ${cls}` : ''}" style="background:${cleanHex(hex)}"></i>`;

    /* "Load your printer": one row per slot used, filament number to slot, and what to
       do there when the spools loaded are known (filaments.js describeLoad has the words). */
    function loadHtml(load) {
        if (!load || !FL() || !FL().describeLoad) return '';
        const printer = printerNow();
        const machine = machineNow();
        const MP = window.meshwrightMyPrinters;
        const said = FL().describeLoad(load, {
            mine: !!(printer && printer.mine), nickname: printer ? printer.name : '',
            spoolsListed: spoolsOf(machine).length,
            canOpen: !!(MP && typeof MP.open === 'function' && typeof MP.edit === 'function'),
        });
        if (!said) return '';
        const rows = said.rows.map(r => {
            const chip = r.chip
                ? `<span class="load-chip${r.chip.tone ? ` ${r.chip.tone}` : ''}" title="${text(r.chip.title)}">`
                    + `${r.chip.spoolHex && r.chip.action !== 'ready' ? swatchHtml(r.chip.spoolHex, 'small') : ''}`
                    + `${text(r.chip.text)}</span>`
                : '';
            return `<li title="${text(r.name ? `Filament ${r.filament}: ${r.name}` : `Filament ${r.filament}`)}">`
                + swatchHtml(r.hex)
                + `<span class="load-what">Filament <span class="mono">${text(r.filament)}</span>`
                + ` <span class="load-arrow" aria-label="goes in">&rarr;</span> ${text(r.label)}</span>`
                + chip + '</li>';
        }).join('');
        const action = said.action
            ? ` <button type="button" class="link colour-changes-myp" data-act="${text(said.action.act)}">${text(said.action.label)}</button>`
            : '';
        return '<div class="load-plan">'
            + `<div class="load-head"><span class="load-title">${text(said.title)}</span>`
            + (said.summary ? ` <span class="load-summary">${text(said.summary)}</span>` : '') + '</div>'
            + `<ul class="load-rows${said.compact ? ' compact' : ''}">${rows}</ul>`
            + (said.hint ? `<p class="hint">${text(said.hint)}${action}</p>` : '')
            + (said.later ? `<p>${text(said.later)}</p>` : '')
            + '</div>';
    }

    /* What the changes throw away, with the costliest pair of colours. */
    function purgeHtml(purge) {
        if (!purge || !FL() || !FL().describePurge) return '';
        const said = FL().describePurge(purge, palette());
        if (!said) return '';
        const side = s => `${swatchHtml(s.hex, 'small')}${text(s.name)}`;
        const most = said.most
            ? `<p class="load-purge-most" title="Filament ${text(said.most.from.filament)} to filament ${text(said.most.to.filament)}">`
                + `${text(said.most.lead)} from ${side(said.most.from)} &rarr; ${side(said.most.to)}: ${text(said.most.amount)}</p>`
            : '';
        return `<div class="load-purge"><p>${text(said.line)}</p>${most}`
            + (said.note ? `<p class="hint">${text(said.note)}</p>` : '') + '</div>';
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
            swatch.addEventListener('input', () => { prefs.owned[i] = swatch.value; savePrefs(); renderOwnedSpools(); });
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
        renderOwnedSpools();
    }

    /* "Use the spools loaded in …": shown while the printer chosen is one of My printers
       with spools listed. Updated in place, never rebuilt. */
    function renderOwnedSpools() {
        renderSpoolsUndo();
        const b = $('btnColourOwnedSpools');
        if (!b) return;
        const said = FL() && FL().spoolsButton
            ? FL().spoolsButton(printerNow(), spoolsOf(machineNow()), prefs.owned, prefs.ownedOnly, MAX_OWNED)
            : { show: false };
        b.classList.toggle('hidden', !said.show);
        if (!said.show) return;
        b.textContent = said.label;
        b.disabled = !!said.disabled;
        b.title = said.title;
    }

    /* The list as it was before "Use my loaded spools" replaced it, and what it was
       replaced with: the way back is offered while the list is still as replaced. */
    let spoolsUndo = null;          // {before: {owned, ownedOnly}, after: [hex], name}

    function renderSpoolsUndo() {
        const box = $('colourOwnedUndo');
        if (!box) return;
        if (spoolsUndo && !(FL() && FL().spoolsUndoStands(prefs.owned, spoolsUndo.after))) spoolsUndo = null;
        box.classList.toggle('hidden', !spoolsUndo);
        if (!spoolsUndo) return;
        const n = spoolsUndo.before.owned.length;
        $('colourOwnedUndoText').textContent = n
            ? `Your own list of ${n} colour${n === 1 ? '' : 's'} was replaced by the spools in ${spoolsUndo.name}.`
            : `The list is now the spools in ${spoolsUndo.name}.`;
        $('btnColourOwnedUndo').textContent = n ? 'Put my list back' : 'Undo';
    }

    function useSpoolsAsOwned() {
        if (!FL()) return;
        const list = FL().ownedFromSpools(spoolsOf(machineNow()), MAX_OWNED);
        if (!list.length) return;
        const printer = printerNow();
        spoolsUndo = { before: { owned: prefs.owned.slice(), ownedOnly: !!prefs.ownedOnly }, after: list.slice(),
            name: (printer && String(printer.name || '').trim()) || 'your printer' };
        prefs.owned = list;
        prefs.ownedOnly = true;
        savePrefs();
        renderOwned();
        // The button has just gone grey: the way back is the next thing to reach.
        $('btnColourOwnedUndo').focus();
    }

    function undoSpools() {
        if (!spoolsUndo) return;
        const { before } = spoolsUndo;
        spoolsUndo = null;
        prefs.owned = before.owned.slice();
        prefs.ownedOnly = before.ownedOnly && prefs.owned.length > 0;
        savePrefs();
        renderOwned();
        const b = $('btnColourOwnedSpools');
        (b && !b.disabled && !b.classList.contains('hidden') ? b : $('chkColourOwned')).focus();
    }

    function ownedToSend() {
        return prefs.ownedOnly && prefs.owned.length ? prefs.owned.map(cleanHex) : null;
    }

    /* ---------- what the model has ---------- */
    function renderSource() {
        const line = $('colourSource');
        line.classList.remove('missing');
        if (!hasModel()) { line.textContent = 'Open a model to start.'; return; }
        if (api() && !bridge(wayFull() ? 'full_colour' : 'reduce_colours')) {
            line.textContent = wayFull() ? FULL_MISSING : MISSING;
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
        if (n && MX() && MX().isFull(paint())) {
            line.textContent = `${from} Painted in full colour, with ${n} mixed colour${n === 1 ? '' : 's'}.`;
        } else if (n) {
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
        const L = MX();
        const isFull = !!L && L.isFull(p);
        // Full colour shows the result of Make full colour only; a paint from Reduce
        // colours is said in one line instead (colourFullBefore).
        const shown = !!p && !(wayFull() && !isFull);
        $('colourResult').classList.toggle('hidden', !shown);
        renderFullBefore();
        renderPointer();
        if (!shown) return;
        const list = palette();
        const compact = isCompact();
        const full = fullOn();
        renderOrder();

        const box = $('colourPalette');
        box.classList.toggle('compact', compact);
        box.classList.toggle('full', full);
        box.innerHTML = '';
        for (const entry of list) {
            const slot = Number(entry.slot);
            const li = document.createElement('li');

            const number = document.createElement('span');
            number.className = 'colour-slot';
            number.textContent = slot;

            if (full) {
                // A colour of the model and, on the line under it, the mix that prints it
                // (renderMixRows). Nothing here to change by hand: Make full colour again.
                const chip = document.createElement('span');
                chip.className = 'colour-chip';
                chip.style.background = cleanHex(entry.hex);
                chip.title = `The model's colour here: ${cleanHex(entry.hex).toUpperCase()}`;
                chip.setAttribute('aria-hidden', 'true');
                const name = document.createElement('span');
                name.className = 'colour-name';
                const called = entry.name || cleanHex(entry.hex).toUpperCase();
                name.innerHTML = `<b>${text(called)}</b><span class="share">${pct(entry.share)}</span>`;
                name.title = `Colour ${slot}: ${called}, ${pct(entry.share)} of the surface`;
                const readout = document.createElement('span');
                readout.className = 'mix-readout';
                readout.dataset.slot = slot;
                li.append(number, chip, name, readout);
                box.appendChild(li);
                continue;
            }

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

            li.append(number, swatch, name, merge);
            box.appendChild(li);
        }

        const notes = $('colourNotes');
        // The note on how colours from a picture were put on is said beside the picture,
        // while that is open to read; not twice.
        const said = logic.pictureShows(p) && $('colourPictureFold').open
            ? logic.pictureMethod(p.picture, p.notes).noteIndex : -1;
        notes.innerHTML = (p.notes || []).filter((n, i) => i !== said).map(n => `<li>${text(n)}</li>`).join('');
        const shells = $('cardShells');
        $('colourPiecesNote').classList.toggle('hidden', !shells || shells.classList.contains('hidden'));
    }

    /* ---------- colours from a picture ---------- */
    /* The answer that made a picture paint carries the overlay image; nothing else does. */
    function keepPicture(block) {
        if (!block || !block.overlay_png || !/^data:image\/png;base64,/.test(String(block.overlay_png))) return;
        pictureOverlay = { sig: logic.pictureSig(block), url: String(block.overlay_png) };
    }

    /* The result under From a picture: the overlay, how the colours were put on, and the
       picture's colours. Shown while the paint is one taken from a picture. */
    function renderPicture() {
        const p = paint();
        const block = logic.pictureShows(p) ? p.picture : null;
        // A file name can be long (Gemini_Generated_Image_504a139ee976ae33.jpeg): cut short
        // on the page, whole in the tooltip.
        const used = $('colourPictureUsed');
        used.textContent = block && block.file ? `in use: ${block.file}` : '';
        used.title = block && block.file ? `Colours taken from ${block.file}` : '';
        $('colourPictureResult').classList.toggle('hidden', !block);
        if (!block) { pictureDrawn = ''; closePictureFit(); return; }
        const sig = logic.pictureSig(block);
        const overlay = pictureOverlay && pictureOverlay.sig === sig ? pictureOverlay.url : '';
        const key = logic.pictureDrawKey(block, p.notes, overlay);
        if (pictureDrawn === key) return;
        pictureDrawn = key;
        const how = logic.pictureMethod(block, p.notes);
        const listed = logic.pictureColours(block);

        const img = $('colourPictureOverlay');
        $('colourPictureFit').classList.toggle('hidden', !overlay);
        if (overlay) {
            if (img.getAttribute('src') !== overlay) img.src = overlay;
            img.alt = logic.pictureAlt(block);
            $('btnColourPictureZoom').setAttribute('aria-label', `Show larger: ${img.alt}`);
            $('colourPictureCaption').textContent = logic.pictureCaption();
        } else {
            img.removeAttribute('src');
            img.alt = '';
        }
        // The larger view shows what the card shows, or goes.
        if (pictureFitOpen()) { if (overlay) fillPictureFit(); else closePictureFit(); }
        const method = $('colourPictureMethod');
        method.textContent = how.headline;
        method.classList.toggle('likeness', how.kind === 'likeness');
        $('colourPictureWhy').textContent = how.detail;
        $('colourPictureWhy').classList.toggle('hidden', !how.detail);
        $('colourPictureColoursLabel').textContent = logic.pictureColoursLead(block);
        $('colourPictureColoursLabel').title = block.file ? String(block.file) : '';
        $('colourPictureColours').innerHTML = listed.map(c => (
            `<li title="${text(c.label)}"><span class="colour-chip" style="background:${c.hex}" aria-hidden="true"></span>`
            + `<span class="colour-name"><b>${text(c.name)}</b>`
            + (c.share ? `<span class="share">${text(c.share)}</span>` : '') + '</span></li>'
        )).join('');
    }

    /* The overlay larger, in its own dialog: the card has room for it only 120 pixels wide,
       and the advice when colours were not placed is to check the outline in it. */
    const pictureFitOpen = () => !!$('pictureFit') && !$('pictureFit').classList.contains('hidden');
    function fillPictureFit() {
        const small = $('colourPictureOverlay');
        const big = $('pictureFitImage');
        const src = small.getAttribute('src') || '';
        if (big.getAttribute('src') !== src) big.src = src;
        big.alt = small.alt;
        const p = paint();
        const block = logic.pictureShows(p) ? p.picture : null;
        $('pictureFitTitle').textContent = block && block.file
            ? `The model's outline over ${block.file}` : 'The model\'s outline over the picture';
        $('pictureFitCaption').textContent = logic.pictureCaption();
    }
    function openPictureFit() {
        if (!$('pictureFit') || !$('colourPictureOverlay').getAttribute('src')) return;
        fillPictureFit();
        $('pictureFit').classList.remove('hidden');
        $('btnPictureFitClose').focus();
    }
    function closePictureFit() {
        if (!pictureFitOpen()) return;
        $('pictureFit').classList.add('hidden');
        const back = $('btnColourPictureZoom');
        if (back && back.offsetParent) back.focus();
    }

    /* More filaments than there could be before 2.4.3: the card lists them compactly. */
    const isCompact = () => !!FL() && FL().compactList(palette().length);

    /* The line above the filament list. Up to 16 it names each one in order; past
       that the rows below do, and the line says how the numbers are used, which
       depends on what the printer holds, so it follows the printer too. */
    function renderOrder() {
        const list = palette();
        const order = $('colourOrder');
        if (fullOn()) {
            // The filaments loaded are the mixing ones, not one per colour.
            const inks = mixFresh() && Array.isArray(mixAnswer.mix.inks) ? mixAnswer.mix.inks
                : (Array.isArray(paint().inks) ? paint().inks : []);
            order.textContent = MX().fullLead(list.length, inks);
            order.title = 'Export full colour, below, writes the mixes for your slicer.';
            return;
        }
        if (isCompact()) {
            order.textContent = FL().orderLead(list.length, printerHolds());
        } else {
            order.innerHTML = 'Load these in your printer in this order: '
                + list.map(e => `<span class="mono">${text(e.slot)}</span> ${text(e.name)}`).join(', ') + '.';
        }
        order.title = 'The exported 3MF paints with the slicer\'s filament 1, 2, 3… in this order.';
    }

    /* Full colour chosen while the paint is from Reduce colours: one line instead of the result. */
    function renderFullBefore() {
        const line = $('colourFullBefore');
        const p = paint();
        const show = wayFull() && !!p && !MX().isFull(p);
        line.classList.toggle('hidden', !show);
        if (!show) return;
        const n = palette().length;
        line.textContent = `The model is painted with ${n} filament${n === 1 ? '' : 's'} from Reduce colours. `
            + 'Make full colour starts again from the model\'s own colours; Undo brings the filaments back.';
    }

    /* The line where Use CMYK was: a pointer to Full colour, or, for a Full colour paint
       seen from One filament per colour, what it is and where its export is. */
    function renderPointer() {
        const line = $('colourFullPointer');
        if (!line) return;
        const n = palette().length;
        line.textContent = MX() && MX().isFull(paint())
            ? `This model is painted in full colour, with ${n} mixed colour${n === 1 ? '' : 's'}. To export the mixes, `
                + 'choose Full colour above. Reduce colours paints it with single filaments instead.'
            : 'To print many more colours by mixing cyan, magenta, yellow, white and black, choose Full colour above.';
    }

    function updateExportNote() {
        const note = $('exportColourNote');
        if (!note) return;
        const n = palette().length;
        const fmt = $('selExportFormat').value;
        if (hasModel() && fmt === 'obj_colours' && !paint()) {
            const has = !!(colours && colours.available);
            note.classList.remove('hidden');
            note.classList.toggle('warn', !has);
            note.textContent = has
                ? 'One file with the model\'s colours in it and no texture beside it. Bambu Studio and Creality Print '
                    + 'ask which of your filaments to use for them as it opens.'
                : 'This model has no colours to put in the file. Choose OBJ for the shape alone.';
            return;
        }
        if (!paint() || !hasModel()) { note.classList.add('hidden'); return; }
        note.classList.remove('hidden');
        note.classList.toggle('warn', !['3mf', 'obj', 'obj_colours'].includes(fmt));
        // A Full colour paint has its own export, which Export offers before saving.
        if (fmt === '3mf' && MX() && MX().isFull(paint())) {
            const over = n > MAX_COUNT;
            note.classList.toggle('warn', over);
            note.textContent = over
                ? `This model is painted in full colour with ${n} colours, more than the ${MAX_COUNT} filaments a `
                    + 'plain 3MF can have. Export offers Export full colour instead, so the slicer mixes them.'
                : `This model is painted in full colour with ${n} mixed colours. Export asks whether to save it `
                    + 'for mixing (Export full colour) or as a plain 3MF with one spool per colour.';
            return;
        }
        if (fmt === '3mf') {
            note.textContent = `Opens already painted in Bambu Studio or Orca Slicer, with the ${n} filaments `
                + 'in the order shown under Colour printing.';
        } else if (fmt === 'obj' || fmt === 'obj_colours') {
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

    /* Make full colour: ready once there is a model with colours of its own and the
       filaments to mix are known (the printer's tools are read first). */
    function renderFullButton(ready) {
        const b = $('btnColourFull');
        if (!b || !wayFull()) return;
        const has = hasModel();
        const waiting = mixSource().use === 'wait';
        const can = !!bridge('full_colour');
        b.disabled = !ready || !can || !(colours && colours.available) || waiting;
        let title = '';
        if (has && colours && !colours.available) title = FULL_NO_COLOURS;
        else if (api() && !can) title = FULL_MISSING;
        else if (waiting) title = 'Waiting for the printer\'s tools to be read. It takes a moment.';
        else if (MX().isFull(paint())) title = 'Starts again from the model\'s own colours, with the filaments and Colours chosen above.';
        b.title = title;
        if (!busy) b.textContent = MX().isFull(paint()) ? 'Make full colour again' : 'Make full colour';
    }

    function updateButtons() {
        const has = hasModel();
        const ready = has && !busy;
        const p = !!paint();
        const wayIsFull = wayFull();
        $('btnColourReduce').classList.toggle('hidden', wayIsFull);
        $('btnColourFull').classList.toggle('hidden', !wayIsFull);
        renderFullButton(ready);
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
        // From a picture needs no colours of the model's own: the outline is enough to place them.
        const pictureButton = $('btnColourPicture');
        const canPicture = !!bridge('colours_from_picture');
        pictureButton.disabled = !ready || !canPicture;
        pictureButton.title = api() && !canPicture ? PICTURE_MISSING
            : (!has ? 'Open a model first.' : 'Choose the picture the model was made from. What you painted by hand '
                + 'keeps its colour.');
        if (!busy) pictureButton.textContent = 'From a picture…';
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
        document.querySelectorAll('#colourSwatchTarget button, #colourRangeTarget button, #colourBrushTarget button, '
            + '#colourDetailRaised button, #colourDetailCarved button')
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
        updateShapeButtons(has, ready, p);
        // Export full colour waits while the paint is being changed.
        renderMixExport();
    }

    /* The way chosen: its radio, and the card's class that hides what the other way uses. */
    function renderWay() {
        document.querySelectorAll('input[name="colourWay"]').forEach(r => { r.checked = r.value === prefs.way; });
        $('cardColour').classList.toggle('way-full', wayFull());
    }

    function render() {
        renderWay();
        renderSource();
        renderResult();
        renderPicture();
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
            putPaint(v);
        } else if (shows === 'own' && v.hasPaint()) {
            // Not reduced yet, but the model came with a colour on every face: show them.
            stopBrush();
            if (claim && app().dropPieceHighlight) app().dropPieceHighlight();
            if (v.hidePrinted) v.hidePrinted();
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

    /* ---------- Full colour: mixing each colour from a few filaments ----------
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
    // layer heights chosen under Export full colour set how many layers there are.
    const mixUnit = () => ($('selUnit') ? $('selUnit').value : 'mm');
    const mixLayers = () => (MX() ? MX().cleanExport(prefs.mix) : { layer_mm: 0, first_layer_mm: 0, backing: 'auto' });
    // The backing prints on its layers too, so the counts are asked again when it changes.
    const mixBacking = () => (MX() && fullOn() ? backingNow('full').value : 'auto');
    const mixModel = () => (MX()
        ? `${MX().statsKey({ tab: tabNow, state: stateNow, unit: mixUnit(), ...mixLayers() })}|${mixBacking()}`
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
        // A calibration kept or forgotten changes every prediction: the answer before it
        // is about the old model, and the mixes are asked for again.
        return `${MX().sourceKey(mixSource(), printerNow(), prefs.mix.inks)}#cal${calEpoch}`;
    }

    /* The printer a calibration belongs to: the one whose tools are mixed, else '' (no
       printer, or the inks list), as the engine keys them. */
    function calPrinterId() {
        const p = printerNow();
        return p && p.technology !== 'resin' && mixSource().use !== 'inks' ? String(p.id || '') : '';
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
                    + 'Mixing uses the inks below for now. To try again, choose One filament per colour above, '
                    + 'then Full colour.';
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

    /* What the viewport shows: the model's colours unless Full colour is on, in sight
       and up to date. */
    function shownView() {
        const L = MX();
        if (!L) return 'asked';
        return L.effectiveView(mixView, { on: fullOn(), open: $('colourFold').open, painted: !!paint(), fresh: mixFresh() });
    }

    function shownPalette() {
        const view = shownView();
        if (view === 'asked') return palette();
        const css = getComputedStyle(document.documentElement);
        const token = name => css.getPropertyValue(name).trim() || undefined;
        return MX().viewPalette(palette(), mixAnswer.mix, view, { warn: token('--bad'), dim: token('--muted'),
            // Layer bands and dithered patches both print the snapped shares of the cycle.
            cycle: MX().printedMode(prefs.mix.method) !== 'sublayers' });
    }

    /* What the viewer's Layers view is handed (mix.js printedOptions), or null when
       another view is on screen. Drawn as the export method chosen prints: sublayers
       for Bambu Studio's mixed filaments, a cycle of whole layers for layer bands,
       small patches for dithered patches. */
    function printedNow() {
        if (shownView() !== 'printed') return null;
        const s = mixLayers();
        return MX().printedOptions({ mix: mixAnswer.mix, unit: mixUnit(), layer_mm: s.layer_mm,
            first_layer_mm: s.first_layer_mm, segment_mm: s.segment_mm, distance_mm: prefs.mix.seen_mm,
            mode: MX().printedMode(prefs.mix.method) });
    }

    /* The paint on the model in the chosen view: the Printed bands first (or none), then
       the palette, so the frame drawn holds both. */
    function putPaint(v) {
        const printed = printedNow();
        if (printed && v.showPrinted) v.showPrinted(printed);
        else if (v.hidePrinted) v.hidePrinted();
        v.showPaint(shownPalette());
    }

    /* Put the colours of the chosen view on the model, if the filaments are what it shows. */
    function followMixView() {
        const v = viewer();
        if (!v || !$('chkColourShow').checked || viewSwitch().shows !== 'paint') return;
        putPaint(v);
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
        if (!L || !fullOn() || !hasModel() || !$('colourFold').open) {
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
        const calPid = calPrinterId();
        let res;
        try {
            // With the printer's tools, the engine mixes its Colour tools and counts the
            // changes at the layer heights chosen under Export full colour, the ones the
            // export cuts at; otherwise it mixes the inks listed here.
            const backing = mixBacking();
            res = src.use === 'tools' && printer
                ? await fn(null, null, printer.id, layers.layer_mm, unit, layers.first_layer_mm, backing)
                : await fn(L.toSend(prefs.mix.inks), null, '', layers.layer_mm, unit, layers.first_layer_mm, backing);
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
            const fallback = `The mixes could not be worked out${why}. Try changing ${what}, or choose One filament `
                + 'per colour above and then Full colour again.';
            mixError = `${said || fallback} If it keeps happening, the Console has the details.`;
            renderMix();
            return;
        }
        mixError = '';
        // The answer is about the colours it names and the inks or tools it was asked
        // with (a newer question would have changed mixSeq). The stats may sit beside
        // the mix or in it: either is taken.
        const stats = res.mix.stats || res.stats || null;
        // A Full colour paint is counted both ways: whole layers in turn (layer bands, and
        // Bambu with sublayers off) and every filament on every layer (Bambu's sublayers).
        const sublayerStats = res.mix.stats_sublayers || res.stats_sublayers || null;
        mixAnswer = { mix: res.mix, key: `${L.answerKey(res.mix)}|${sourceKey}`, stats: src.use === 'tools' ? stats : null,
            statsSublayers: src.use === 'tools' ? sublayerStats : null,
            // Which filament tops each mix with Bambu's sublayers, and a better order (tops.py).
            tops: res.mix.tops || res.tops || null,
            // The state the engine counted, when it says; else the one on screen when asked.
            // Either way, at the unit and layer heights it was asked with.
            model: res.state_id != null && stateNow != null
                ? L.statsKey({ tab: tabNow, state: res.state_id, unit, ...layers }) : model };
        // Whether a calibration applies to the very inks just mixed (engine 2.4.13): the
        // freshest word on it there is.
        if (res.calibration && typeof res.calibration === 'object') calStatus = { printerId: calPid, cal: res.calibration };
        renderMix();
        followMixView();
    }

    function renderMix() {
        const L = MX();
        renderFullSetup();
        const on = !!L && fullOn();
        $('colourMix').classList.toggle('hidden', !on);
        if (!on) { renderMixExport(); return; }
        $('colourMixError').innerHTML = mixError ? `<div class="ring-note">${text(mixError)}</div>` : '';
        renderMixView();
        renderMixSummary();
        renderMixStats();
        renderTopsAdvice();
        renderMixRows();
        renderMixExport();
    }

    /* Full colour's first steps, shown whenever it is the way chosen, painted or not:
       the filaments to mix (the printer's tools, read first, or the inks list), what a
       missing white or black costs, and the Colours choice. */
    function renderFullSetup() {
        const L = MX();
        const show = !!L && wayFull();
        $('colourWayFull').classList.toggle('hidden', !show);
        if (!show) return;
        if (mixSource().use === 'wait') ensureTools();
        renderMixTools();
        renderInks();
        renderWeak();
        // The tools arriving (or changing) is what Make full colour may be waiting for.
        renderFullButton(hasModel() && !busy);
        const sel = $('selFullCount');
        if (!sel.options.length) {
            sel.innerHTML = L.fullCountOptions()
                .map(o => `<option value="${text(o.value)}" title="${text(o.title)}">${text(o.label)}</option>`).join('');
        }
        if (document.activeElement !== sel && sel.value !== String(prefs.fullCount)) sel.value = String(prefs.fullCount);
        const opt = sel.options[sel.selectedIndex];
        sel.title = opt ? opt.title : '';
    }

    /* No white or no black among the filaments mixed: the colours will be weaker. */
    function renderWeak() {
        const L = MX();
        const note = $('colourFullWeak');
        const src = mixSource();
        let inks = null;
        if (src.use === 'tools') inks = src.tools.slots.filter(s => s && s.role === 'colour').map(s => ({ hex: s.hex, code: s.code }));
        else if (src.use === 'inks') inks = prefs.mix.inks;
        const said = inks ? L.weakNote(inks, { tools: src.use === 'tools' }) : { text: '' };
        note.textContent = said.text;
        note.classList.toggle('hidden', !said.text);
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

    /* Up and down arrows on each tool row and ink chip: spools loaded in another order
       (cyan 1, black 2, magenta 3...) are put in that order here, so the file names the
       tools the printer really holds. */
    const MOVE_BUTTONS = '<span class="mix-move"><button type="button" class="link" data-move="-1">&uarr;</button>'
        + '<button type="button" class="link" data-move="1">&darr;</button></span>';

    function labelMoves(li, i, count, what, kind) {
        const where = kind === 'tool' ? n => `tool ${n}` : n => `place ${n}`;
        li.querySelectorAll('[data-move]').forEach(b => {
            const step = Number(b.dataset.move);
            const to = i + step;
            const can = to >= 0 && to < count;
            b.disabled = !can;
            const said = can ? `Move ${what} to ${where(to + 1)}` : (step < 0 ? 'Already first' : 'Already last');
            b.title = said;
            b.setAttribute('aria-label', said);
        });
    }

    /* After a move, the same arrow keeps the focus on the row the item went to, so it can
       be pressed again. */
    function focusMove(listId, index, step) {
        const li = $(listId).querySelectorAll('li')[index];
        const b = li && li.querySelector(`[data-move="${step}"]`);
        const other = li && li.querySelector(`[data-move="${-step}"]`);
        if (b && !b.disabled) b.focus();
        else if (other) other.focus();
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
                    + '<input type="color"><span class="mix-tool-name"></span>' + MOVE_BUTTONS;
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
            labelMoves(li, i, tools.slots.length, `what tool ${i + 1} holds (${name})`, 'tool');
        });
        toolsRevert = false;
    }

    /* Changes a layer, extra minutes and plastic purged, when the answer brought them. */
    function renderMixStats() {
        const box = $('colourMixStats');
        // An answer about the tools just before stays readable, faded, while the next is worked out.
        const withTools = ['tools', 'wait'].includes(mixSource().use);
        // Counted the way the export method chosen prints: every filament of a mix in each
        // layer for Bambu's mixed filaments and for dithered patches.
        const stats = mixAnswer && MX().printedMode(prefs.mix.method) !== 'cycle' && mixAnswer.statsSublayers
            ? mixAnswer.statsSublayers : mixAnswer && mixAnswer.stats;
        const said = fullOn() && withTools && stats ? MX().statsLine(stats) : null;
        box.classList.toggle('hidden', !said);
        if (!said) { box.textContent = ''; box.removeAttribute('title'); return; }
        box.className = `mix-stats ${said.tone}${mixFresh() && mixStatsFresh() ? '' : ' pending'}`;
        box.textContent = said.line;
        box.title = said.title;
    }

    /* How many filaments are mixed: the printer's colour tools, else the inks list. */
    function colourCount() {
        const src = mixSource();
        if (src.use === 'tools') {
            const t = toolsState && toolsState.tools;
            return t && Array.isArray(t.slots) ? t.slots.filter(s => s && s.role === 'colour').length : 0;
        }
        return prefs.mix.inks.length;
    }

    /* A better order of the spools for flat tops, under Bambu Studio's mixed filaments,
       when one is worth reloading for (mix.js topsAdvice). */
    function topsNow() {
        if (!fullOn() || !mixAnswer || !mixFresh() || !['tools', 'inks'].includes(mixSource().use)) return null;
        return MX().topsAdvice(mixAnswer.tops, prefs.mix.method, colourCount());
    }

    /* The tools or inks as they stand, to tell whether Use this order is still what is set. */
    const topsKey = (list) => (Array.isArray(list) ? list : [])
        .map(s => `${(s && s.role) || 'ink'}:${String((s && s.hex) || '').toLowerCase()}`).join(',');

    function topsKeyNow() {
        return mixSource().use === 'tools'
            ? topsKey(toolsState && toolsState.tools && toolsState.tools.slots)
            : topsKey(prefs.mix.inks);
    }

    function renderTopsAdvice() {
        const box = $('colourTopsAdvice');
        const done = topsApplied && topsApplied.key === topsKeyNow() && fullOn() ? topsApplied : null;
        if (topsApplied && !done && mixSource().use !== 'wait') topsApplied = null;
        const said = done ? null : topsNow();
        box.classList.toggle('hidden', !said && !done);
        $('btnColourTopsUse').classList.toggle('hidden', !said);
        $('btnColourTopsBack').classList.toggle('hidden', !done);
        if (done) {
            $('colourTopsLine').textContent = MX().topsDone(done.names, done.tools);
            box.title = '';
            return;
        }
        if (!said) return;
        $('colourTopsLine').textContent = said.line;
        box.title = said.title;
        const tools = mixSource().use === 'tools';
        const button = $('btnColourTopsUse');
        button.title = tools
            ? `Number the tools ${said.names.join(', ')}. You then move the spools on the printer to match.`
            : `Put the filaments in the order ${said.names.join(', ')}: the export numbers them this way.`;
        button.setAttribute('aria-label', `Use the order ${said.names.join(', ')}`);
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
                li.innerHTML = '<input type="color"><span class="mix-code"></span>' + MOVE_BUTTONS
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
            labelMoves(li, i, inks.length, `${name}`, 'ink');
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
        renderMixDistance();
        if (mixView !== 'asked' && !fresh) {
            hint.textContent = mixError
                ? 'The model shows its own colours: the mixes could not be worked out (the reason is below).'
                : 'Working out the mixes… The model shows its own colours until then.';
        } else {
            const key = mixView === 'reach' && out ? '<span class="mix-view-key" aria-hidden="true"></span> ' : '';
            const cal = calNow();
            const s = mixLayers();
            // How much of the mixed colour is on faces too flat to mix (the Layers view only).
            let slopeShare = null;
            if (mixView === 'printed' && viewer() && viewer().printedSlopes) {
                const printed = printedNow();
                if (printed) {
                    slopeShare = viewer().printedSlopes(printed.bands, L.MIX_SLOPE_UP,
                        printed.first_layer_mm / printed.mm_per_unit);
                }
            }
            hint.innerHTML = key + text(L.viewHint(mixView, out, {
                slope_share: slopeShare,
                calibrated: !!(cal && cal.kept && cal.applies),
                distance_mm: prefs.mix.seen_mm, layer_mm: s.layer_mm, first_layer_mm: s.first_layer_mm,
                segment_mm: s.segment_mm,
                exportShown: mixView === 'printed' ? !!exportShows().show : true,
                mode: L.printedMode(prefs.mix.method), method: prefs.mix.method,
            }));
        }
    }

    /* The viewing distance under the switch, while Printed is chosen. */
    function renderMixDistance() {
        const L = MX();
        const box = $('colourMixDistance');
        if (!box) return;
        box.classList.toggle('hidden', mixView !== 'printed');
        const range = $('colourMixDistanceRange');
        const steps = L.distanceSteps();
        range.max = String(steps.length - 1);
        const at = L.distanceIndex(prefs.mix.seen_mm);
        if (Number(range.value) !== at) range.value = String(at);
        const said = L.distanceText(prefs.mix.seen_mm);
        $('colourMixDistanceValue').textContent = said;
        range.setAttribute('aria-valuetext', said);
        range.title = prefs.mix.seen_mm
            ? `${said}. How far away the model is seen from: the stripes of each mix blend into one colour further off.`
            : `${said}: zoom in to see the layers of each mix. Move right to see them as your eye would from a distance.`;
    }

    /* The slider moved: the shader's distance changes (no engine call), the words follow. */
    function setMixDistance(index, save) {
        const L = MX();
        const steps = L ? L.distanceSteps() : [];
        const step = steps[Math.max(0, Math.min(steps.length - 1, Math.round(Number(index) || 0)))];
        if (!step) return;
        prefs.mix.seen_mm = step.mm;
        if (save) savePrefs();
        renderMixView();
        followMixView();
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
        if (!fullOn()) { box.innerHTML = ''; return; }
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

    /* Each colour's mix, on the line under its row, changed in place: "Cyan 70 % +
       Yellow 30 %" (in the compact list "C70 Y30"), the colour it prints as and the
       badge. From the preview when it is about these colours and filaments, else from
       the recipe Make full colour gave each colour, so the list is never empty. */
    function renderMixRows() {
        const L = MX();
        if (!fullOn()) return;
        const fresh = mixFresh();
        const bySlot = new Map(fresh ? (mixAnswer.mix.colours || []).map(c => [Number(c.slot), c]) : []);
        const inks = fresh && Array.isArray(mixAnswer.mix.inks) ? mixAnswer.mix.inks
            : (Array.isArray(paint().inks) ? paint().inks : []);
        const limit = fresh ? Number(mixAnswer.mix.limit) || L.LIMIT_DE : L.LIMIT_DE;
        const compact = isCompact();
        $('colourPalette').querySelectorAll('.mix-readout').forEach(el => {
            const slot = Number(el.dataset.slot);
            const c = bySlot.get(slot) || L.recipeColour(entryOf(slot));
            if (!c) { el.innerHTML = ''; el.removeAttribute('title'); return; }
            const b = L.badge(c.delta_e, c.out_of_gamut, limit);
            const words = compact ? (L.partsCodes(c.parts, inks) || c.label) : (L.partsInWords(c.parts, inks) || c.label);
            el.innerHTML = `<span class="mix-swatch" style="background:${cleanHex(c.hex)}"></span>`
                + `<span class="${compact ? 'mix-label' : 'mix-words'}">${text(words)}</span>`
                + `<span class="mix-badge ${b.tone}">${text(b.text)}</span>`;
            el.title = L.describeColour(c, inks, limit, true);
        });
    }

    /* ---------- Export full colour ----------
       The method (Bambu Studio mixed filaments or layer bands), the layer heights and
       backing, the two saves (export_full_colour, mixing_card) and the result box after
       one. Neither save changes the model. The selects are filled once from mix.js; the
       result box is built again only when there is a new result, so a click on it is
       never lost to a rebuild. */
    function exportShows() {
        const L = MX();
        if (!L) return { show: false, ready: false, note: '' };
        const said = L.exportShows(printerNow(), mixSource(), prefs.mix.inks);
        if (said.show && api() && !bridge('export_full_colour') && !bridge('mixing_card')) {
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
        fill('selMixSegment', L.segmentOptions());
    }

    /* The colour tools mixed now, as [{hex, code}] (the printer's, or the inks list),
       or null while the printer's tools are being read. */
    function mixInksNow() {
        const L = MX();
        const src = mixSource();
        if (src.use === 'wait') return null;
        if (src.use === 'tools') {
            return src.tools.slots.filter(t => t && t.role === 'colour').map(t => ({ hex: t.hex, code: t.code || '' }));
        }
        return L.cleanInks(prefs.mix.inks);
    }

    /* The backing for Export full colour ('full') or the calibration card ('card'):
       mix.js backingChoice, from what is kept, the method and the tools. */
    function backingNow(kind) {
        return MX().backingChoice({ saved: prefs.mix.backing, chosen: prefs.mix.backing_set,
            method: prefs.mix.method, inks: mixInksNow(), kind });
    }

    function renderMixExport() {
        const L = MX();
        const block = $('colourMixExport');
        if (!block) return;
        const said = L && fullOn() ? exportShows() : { show: false };
        block.classList.toggle('hidden', !said.show);
        if (!said.show) return;
        fillExportSelects();
        const s = L.cleanExport(prefs.mix);
        const method = L.cleanMethod(prefs.mix.method);
        document.querySelectorAll('input[name="fullMethod"]').forEach(r => { r.checked = r.value === method; });
        $('colourFullMethodHint').textContent = L.methodHint(method);
        const put = (id, value) => {
            const sel = $(id);
            if (document.activeElement !== sel && sel.value !== String(value)) sel.value = String(value);
            const opt = sel.options[sel.selectedIndex];
            sel.title = opt ? opt.title : '';
        };
        put('selMixLayer', s.layer_mm);
        put('selMixFirst', s.first_layer_mm);
        // White or black under each colour: offered where the engine takes it, and the
        // select shows the backing that will be sent.
        const backing = backingNow('full');
        const matchedOpt = $('selMixBacking').querySelector('option[value="matched"]');
        if (matchedOpt) {
            matchedOpt.disabled = !backing.matched.enabled;
            if (matchedOpt.textContent !== backing.matched.label) matchedOpt.textContent = backing.matched.label;
            // Greyed out, its tooltip says why rather than what it would do.
            if (!matchedOpt.dataset.title) matchedOpt.dataset.title = matchedOpt.title;
            matchedOpt.title = backing.matched.enabled ? matchedOpt.dataset.title
                : `Not available here: ${backing.matched.why}.`;
        }
        put('selMixBacking', backing.value);
        put('selMixSegment', s.segment_mm);
        // The patch length is the dithered patches' alone.
        $('colourMixSegmentWrap').classList.toggle('hidden', method !== 'dither');
        // The card never takes two skins: said once they are what the model gets.
        $('colourMixExportSettingsHint').textContent = [L.exportSettingsHint({ ...s, backing: backing.value }, method),
            backing.note, backing.value === 'matched' ? L.CARD_BACKING_NOTE : '']
            .filter(Boolean).join(' ');
        const canExport = !!bridge('export_full_colour');
        // The export alone missing (a desktop part that has the card but not this): said
        // beside the button that cannot work.
        const noteText = said.note || (api() && !canExport && !said.missing ? MIX_EXPORT_MISSING : '');
        const note = $('colourMixExportNote');
        note.textContent = noteText;
        note.classList.toggle('hidden', !noteText);
        note.classList.toggle('warn', !!said.missing || (api() && !canExport));
        const can = said.ready && !busy && !mixExporting && hasModel();
        const full = $('btnFullExport'), card = $('btnMixCard');
        full.disabled = !can || !canExport;
        card.disabled = !said.ready || !!mixExporting || !bridge('mixing_card');
        full.textContent = mixExporting === 'full' ? 'Exporting…' : 'Export full-colour 3MF…';
        card.textContent = mixExporting === 'card' ? 'Making the card…' : 'Make calibration card…';
        full.title = said.ready && canExport
            ? (method === 'bands' ? 'Save a 3MF that prints each mixed colour as thin bands of your filaments'
                : (method === 'dither' ? 'Save a 3MF that prints each mixed colour as small patches of your filaments'
                    : (method === 'prusa' ? 'Save a 3MF whose colours open as mixed extruders in PrusaSlicer'
                        : 'Save a 3MF whose colours open as mixed filaments in Bambu Studio')))
            : (noteText || '');
        card.title = said.ready ? 'Save a card of small test tiles, one for each mix, to print first and compare'
            : (said.note || '');
        const failed = mixExportError && L.exportBelongs(mixExportErrorTab, tabNow) ? mixExportError : '';
        $('colourMixExportError').innerHTML = failed ? `<div class="ring-note">${text(failed)}</div>` : '';
        renderMixExportResult();
        renderCalibration(!!said.missing);
    }

    function renderMixExportResult() {
        const box = $('colourMixExportResult');
        // A full-colour 3MF is of one tab's model, so its result shows on that tab only;
        // the calibration card is of no model and shows on any.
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

    /* What Open in slicer sends for a full-colour paint (engine open_in_slicer `full`): the
       printer, method, heights, backing and filaments chosen under Export full colour. The
       engine picks the method the slicer mixes with. null when the paint is not full colour. */
    function fullForSlicer() {
        const L = MX();
        if (!L || !hasModel() || !L.isFull(paint())) return null;
        const printer = printerNow();
        const printerId = printer && printer.technology !== 'resin' ? String(printer.id || '') : '';
        const s = { ...L.cleanExport(prefs.mix), backing: backingNow('full').value };
        return { printer_id: printerId, method: L.cleanMethod(prefs.mix.method), layer_mm: s.layer_mm,
            first_layer_mm: s.first_layer_mm, backing: s.backing,
            inks: printerId ? null : L.toSend(prefs.mix.inks), segment_mm: s.segment_mm };
    }

    /* The full-colour copy Open in slicer saved: its result and slicer steps under Full colour. */
    function slicerSaved(res) {
        const L = MX();
        if (!L || !res || !res.success) return;
        keepExportResult(String(tabNow || ''), L.exportResult(res, 'full', res.backing_asked));
        renderMixExport();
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
        if (key === 'backing') prefs.mix.backing_set = true;
        savePrefs();
        // A refusal was about the settings as they were ("No tool holds white..."):
        // it goes once one is changed.
        mixExportError = '';
        // The stats are counted at these heights: asked again, faded until then (the
        // patch length does not change them).
        renderMix();
        if (key !== 'segment_mm') scheduleMix();
        // The Layers view draws its bands at these heights.
        followMixView();
    }

    /* The export method changed: the Layers view draws the mixes the way it prints. */
    function setMethod(method) {
        const L = MX();
        if (!L) return;
        prefs.mix = { ...prefs.mix, method: L.cleanMethod(method) };
        savePrefs();
        mixExportError = '';
        renderMix();
        followMixView();
    }

    /* Save the full-colour 3MF ('full') or the calibration card ('card'): the save
       dialog (the desktop part opens it, as for every export), the engine, then the
       result. */
    async function exportMix(kind) {
        const L = MX();
        const name = kind === 'card' ? 'mixing_card' : 'export_full_colour';
        const fn = bridge(name);
        if (!L || mixExporting || (kind === 'full' && busy)) return;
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
        const s = { ...L.cleanExport(prefs.mix), backing: backingNow(kind).value };
        const method = L.cleanMethod(prefs.mix.method);
        const tab = kind === 'card' ? '' : String(tabNow || '');
        mixExporting = kind;
        mixExportError = '';
        renderMixExport();
        updateButtons();
        if (app().setStatus) app().setStatus(kind === 'card' ? 'Making the calibration card…' : 'Exporting the full-colour 3MF…');
        let res;
        try {
            // '' as the path: the desktop part asks where to save, as Export does.
            res = kind === 'card'
                ? await fn('', printerId, s.layer_mm, s.first_layer_mm, s.backing)
                // No printer: the filaments listed above, as the preview mixed them.
                : await fn('', printerId, method, s.layer_mm, s.first_layer_mm, s.backing, mixUnit(),
                    printerId ? null : L.toSend(prefs.mix.inks), method === 'dither' ? s.segment_mm : 0);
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
            if (app().setStatus) {
                app().setStatus(`${kind === 'card' ? 'The calibration card' : 'Export full colour'}: that did not work, `
                    + 'see Colour printing for why', 'error', 5000);
            }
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
        return res;
    }

    /* Colour printing opened (it remembers being open) and `el`, or the card, brought
       into view: where a choice made in Export file's question carries on. Opened
       before anything renders, since a shut card renders nothing. */
    function showCard(el) {
        const fold = $('colourFold');
        if (fold && !fold.open) fold.open = true;
        const at = el && !el.classList.contains('hidden') ? el : $('cardColour');
        if (at && at.scrollIntoView) at.scrollIntoView({ block: 'nearest' });
    }

    /* Export file's question (mix.js exportAsk) about the paint on screen now. */
    function exportAsk(format, error) {
        const L = MX();
        if (!L || !L.exportAsk) return { ask: false };
        return L.exportAsk({ format, paint: hasModel() ? paint() : null, error, max: MAX_COUNT });
    }

    /* "Export full colour" from Export file's question: the same save as the button
       under Full colour, with the method, layers and backing chosen there. The way is
       set to Full colour first, since its settings and the slicer steps shown after
       saving live there, and the card is opened so those steps can be read.
       Resolves to {done} or {done: false, why}, `why` for the status line. */
    async function exportFull() {
        const L = MX();
        if (!L || !hasModel() || !L.isFull(paint())) {
            return { done: false, why: 'This model is no longer painted in full colour. Make full colour under Colour printing, then export again.' };
        }
        showCard();
        if (!wayFull()) setWay('full');
        else render();
        // A printer's tools are read when Full colour is chosen: a moment, usually.
        for (let i = 0; i < 50 && mixSource().use === 'wait'; i++) {
            await new Promise(resolve => setTimeout(resolve, 100));
        }
        if (busy || mixExporting) {
            return { done: false, why: 'Colour printing is busy. When it finishes, press Export full-colour 3MF under Full colour.' };
        }
        const said = exportShows();
        const block = $('colourMixExport');
        if (!said.show || !said.ready) {
            const printer = printerNow();
            showCard(block);
            let why = said.note || '';
            if (printer && printer.technology === 'resin') {
                why = 'Your printer is a resin printer, which prints one material, so it cannot mix colours. '
                    + 'Choose a filament printer in Print check, then export again.';
            } else if (mixSource().use === 'wait') {
                why = 'Your printer\'s tools are still being read. In a moment, press Export full-colour 3MF under Full colour.';
            } else if (!why) {
                why = 'Your printer needs at least two colour tools to mix with. Set them under Full colour, '
                    + 'then press Export full-colour 3MF.';
            }
            return { done: false, why };
        }
        showCard(block);
        const res = await exportMix('full');
        if (!res || res.canceled || res.stale) return { done: false, why: '' };
        // The result, with the slicer steps, or why it failed, is in the card.
        showCard(res.success ? $('colourMixExportResult') : $('colourMixExportError'));
        return { done: !!res.success };
    }

    /* A full-colour 3MF that was saved while its tab was not on screen (tabs.js kept
       the answer): its result box, with the slicer steps, now that the tab is back. */
    function exportedFull(res, tab) {
        const L = MX();
        if (!L || !res || !res.success) return;
        keepExportResult(tab, L.exportResult(res, 'full', backingNow('full').value));
        renderMixExport();
    }

    /* ---------- Calibrate to your printer ----------
       The card's -card.json is read (read_mixing_card, which opens the Open dialog when
       given no path), each tile's measured colour typed, picked or pasted into a table,
       and the mixing model fitted to them (fit_mixing_calibration). "Use this
       calibration" keeps the fit for this printer and these filaments; from then on the
       engine predicts with it, so the mixes are asked for again. The table is built
       once per card and changed in place, so a colour being picked is never pulled out
       from under the pointer; the result box only when there is a new fit. */

    /* The status for the printer mixed with now, or null when it is not known yet. */
    function calNow() {
        const pid = calPrinterId();
        return calStatus && calStatus.printerId === pid ? calStatus.cal : null;
    }

    /* Ask whether a calibration is kept, once per printer (mix_preview says so too, for
       the inks it mixed, and its word replaces this). */
    function ensureCalibration() {
        const fn = bridge('mixing_calibration');
        const pid = calPrinterId();
        if (!fn || calStatusAsked === pid || (calStatus && calStatus.printerId === pid)) return;
        calStatusAsked = pid;
        (async () => {
            let res;
            try { res = await fn(pid); } catch (e) { res = null; }
            // Only fills a gap: a newer status (a mix answer, a fit kept) is not replaced.
            if (res && res.success && res.calibration && !(calStatus && calStatus.printerId === pid)) {
                calStatus = { printerId: pid, cal: res.calibration };
                renderCalibration();
                renderMixView();
            }
        })();
    }

    const calTypedNow = () => (calCard ? calTyped.get(calCard.path) || {} : {});
    const calExactNow = () => (calCard ? calExact.get(calCard.path) || {} : {});
    const calMatchKey = () => MX().sourceKey(mixSource(), printerNow(), prefs.mix.inks);

    function renderCalibration(hide) {
        const L = MX();
        const block = $('colourMixCal');
        if (!block) return;
        const canRead = !!bridge('read_mixing_card');
        const canFit = !!bridge('fit_mixing_calibration');
        const any = canRead || canFit || !!bridge('mixing_calibration');
        // Hidden with no desktop part at all (the page on its own) or when Export full colour
        // already says the desktop part is too old.
        const show = !!L && !!api() && !hide;
        block.classList.toggle('hidden', !show);
        if (!show) return;
        const status = $('colourMixCalStatus');
        const open = $('btnMixCalOpen'), forget = $('btnMixCalForget');
        if (!any) {
            status.className = 'mix-cal-status near';
            status.textContent = CAL_MISSING;
            open.classList.add('hidden');
            forget.classList.add('hidden');
            $('colourMixCalCard').classList.add('hidden');
            return;
        }
        ensureCalibration();
        const said = L.calibrationLine(calNow(), { layer_mm: mixLayers().layer_mm });
        status.className = `mix-cal-status ${said.tone}`;
        status.textContent = said.text;
        const canForget = said.forget && !!bridge('forget_mixing_calibration');
        forget.classList.toggle('hidden', !canForget);
        forget.disabled = !!calBusy;
        open.classList.toggle('hidden', !canRead);
        open.disabled = !!calBusy;
        open.textContent = calBusy === 'read' ? 'Opening the card…' : 'Calibrate from your printed card…';
        $('colourMixCalError').innerHTML = calError ? `<div class="ring-note">${text(calError)}</div>` : '';
        renderCalCard();
    }

    /* The card's table, the paste box, Fit, the result and Use. */
    function renderCalCard() {
        const L = MX();
        const box = $('colourMixCalCard');
        box.classList.toggle('hidden', !calCard);
        if (!calCard) return;
        // The printer or the filaments changed since the card was read: whether it matches
        // them is asked again, quietly (a path, so no dialog).
        const match = calMatchKey();
        if (calCard.readWith !== match && match !== 'wait' && !calBusy && calRefreshing !== match) readCard(calCard.path, true);
        $('colourMixCalFile').textContent = String(calCard.path || '').split(/[\\/]/).pop();
        $('colourMixCalFile').title = String(calCard.path || '');
        const why = $('colourMixCalWhy');
        const mismatch = calCard.matches === false;
        why.classList.toggle('hidden', !mismatch);
        why.textContent = mismatch
            ? `${String(calCard.why || '').trim() || 'This card was printed with other filaments than the ones mixed now.'} `
                + 'You can still fit it to see how close it comes, but it cannot be used for these filaments.'
            : '';
        renderCalRows();
        renderCalCounts();
        renderCalResult();
    }

    /* One row per tile, built again only for another card. */
    /* `force` writes every box, even the one with the focus: a Fill or a Clear
       replaces what is typed, where a refresh while typing must not. */
    function renderCalRows(force) {
        const body = $('colourMixCalRows');
        const tiles = calCard.tiles;
        const sig = `${calCard.path}|${tiles.length}`;
        if (body.dataset.sig !== sig) {
            // Two columns, so the table fits the panel without scrolling sideways: the tile
            // (position, predicted swatch, recipe under them) and the measured colour.
            body.innerHTML = tiles.map(t => {
                const label = t.label || '';
                const kind = t.inks >= 2 ? 'mixed' : 'single filament';
                return `<tr data-pos="${text(t.pos)}" class="${t.inks >= 2 ? 'mixed' : 'pure'}">`
                    + `<th scope="row"><span class="mono">${text(t.pos)}</span> `
                    + `<span class="mix-cal-swatch" style="background:${cleanHex(t.predicted_hex)}" `
                    + `title="Predicted ${text(String(t.predicted_hex || '').toUpperCase())}"></span>`
                    + `<span class="mix-cal-recipe" title="${text(`${label} (${kind})`)}">${text(label)}</span></th>`
                    + '<td class="mix-cal-measure">'
                    + `<input type="color" aria-label="Pick the measured colour of tile ${text(t.pos)}, ${text(label)}">`
                    + `<input type="text" class="mono" maxlength="9" placeholder="#RRGGBB" spellcheck="false" autocomplete="off" `
                    + `aria-label="Measured colour of tile ${text(t.pos)}, ${text(label)}, as #RRGGBB"></td></tr>`;
            }).join('');
            body.dataset.sig = sig;
        }
        const typed = calTypedNow();
        const exact = calExactNow();
        body.querySelectorAll('tr[data-pos]').forEach(tr => {
            const pos = tr.dataset.pos;
            const tile = tiles.find(t => t.pos === pos);
            const raw = typed[pos] == null ? '' : String(typed[pos]);
            const hex = MX().hexInput(raw);
            const [picker, box] = tr.querySelectorAll('input');
            if ((force || document.activeElement !== box) && box.value !== raw) box.value = raw;
            if (force || document.activeElement !== picker) picker.value = hex || cleanHex(tile && tile.predicted_hex);
            tr.classList.toggle('unset', !hex);
            const bad = !!raw.trim() && !hex;
            box.setAttribute('aria-invalid', bad ? 'true' : 'false');
            box.title = bad ? 'This is not a colour. Write it as #RRGGBB, or clear it.'
                : (hex && exact[pos] ? `Pasted as ${exact[pos]}: the fit gets that reading exactly.` : '');
            picker.disabled = box.disabled = calBusy === 'fit' || calBusy === 'save';
        });
    }

    /* The count line, Fit, and whether a fit on screen is still about these values. */
    function renderCalCounts() {
        const L = MX();
        const typed = calTypedNow();
        const least = calCard.min_mixed;
        const st = L.fitState({ tiles: calCard.tiles, typed, busy: !!calBusy, canFit: !!bridge('fit_mixing_calibration'),
            minMixed: least });
        $('colourMixCalCount').textContent = `${L.countLine(calCard.tiles, typed, least)}${st.why ? ` ${st.why}` : ''}`;
        const fit = $('btnMixCalFit');
        fit.disabled = !st.enabled;
        fit.textContent = calBusy === 'fit' ? 'Fitting…' : 'Fit';
        $('btnMixCalClear').disabled = !!calBusy || !st.count.total && !st.count.invalid.length;
        const key = L.measuredKey(calCard.path, L.measuredToSend(calCard.tiles, typed, calExactNow()));
        const shown = calFit && calFit.path === calCard.path ? calFit : null;
        const stale = !!shown && shown.key !== key;
        $('colourMixCalStale').classList.toggle('hidden', !stale);
        const use = L.useState({ fit: shown, key, card: calCard, busy: !!calBusy, canSave: !!bridge('fit_mixing_calibration') });
        const btn = $('btnMixCalUse');
        btn.classList.toggle('hidden', !use.show);
        btn.disabled = !use.enabled;
        btn.textContent = calBusy === 'save' ? 'Keeping it…' : 'Use this calibration';
        const note = $('colourMixCalUseNote');
        const kept = shown && !stale && shown.res && shown.res.saved;
        const words = kept ? 'This calibration is in use: the mixes, the export and new cards now predict with it.'
            : (!stale && use.why) || '';
        note.textContent = words;
        note.classList.toggle('hidden', !words);
    }

    /* The result of the last fit of this card: built again only for a new fit. */
    function renderCalResult() {
        const L = MX();
        const box = $('colourMixCalResult');
        const shown = calFit && calCard && calFit.path === calCard.path ? calFit : null;
        if (calDrawnFit === shown) return;
        calDrawnFit = shown;
        box.classList.toggle('hidden', !shown);
        if (!shown) { box.innerHTML = ''; return; }
        const said = L.fitLines(shown.res);
        const tiles = L.fitTiles(shown.res);
        const sw = h => (h ? `<span class="mix-cal-swatch" style="background:${cleanHex(h)}" title="${text(h.toUpperCase())}"></span>`
            : '<span class="mix-cal-swatch none" title="Not measured"></span>');
        const dE = v => (v == null ? '–' : v.toFixed(1));
        box.className = `mix-cal-result ${said.tone}`;
        box.innerHTML = `<div class="mix-export-title"><b>Fit result</b></div>`
            + `<div class="mix-cal-verdict">${text(said.verdict)}</div>`
            + (said.lines.length ? `<ul class="mix-export-facts">${said.lines.map(l => `<li>${text(l)}</li>`).join('')}</ul>` : '')
            + (tiles.length
                ? '<details class="colour-sub mix-cal-tiles"><summary>Each tile</summary>'
                    + '<div class="mix-cal-table-wrap"><table class="mix-cal-table"><thead><tr><th scope="col">Tile</th>'
                    + '<th scope="col">Predicted, measured, fitted</th><th scope="col">ΔE before, after</th></tr></thead><tbody>'
                    + tiles.map(t => `<tr><th scope="row" class="mono" title="${text(t.label)}">${text(t.pos)}</th>`
                        + `<td class="mix-cal-swatches">${sw(t.predicted)} ${sw(t.measured)} ${sw(t.fitted)}</td>`
                        + `<td class="mono">${dE(t.before)} → ${dE(t.after)}</td></tr>`).join('')
                    + '</tbody></table></div></details>'
                : '');
    }

    /* Read a card: '' opens the Open dialog. `quiet` reads the same card again to see
       whether it matches the filaments now mixed, and keeps quiet if that fails. */
    async function readCard(path, quiet) {
        const L = MX();
        const fn = bridge('read_mixing_card');
        if (!L) return;
        if (!fn) {
            if (!quiet) { calError = api() ? CAL_MISSING : 'Meshwright is still starting. Try again in a moment.'; renderCalibration(); }
            return;
        }
        if (calBusy && !quiet) return;
        const pid = calPrinterId();
        const readWith = calMatchKey();
        const seq = ++calSeq;
        if (quiet) calRefreshing = readWith;
        else { calBusy = 'read'; calError = ''; renderCalibration(); }
        let res;
        try {
            res = await fn(path || '', pid);
        } catch (e) {
            res = { success: false, thrown: e && e.message ? e.message : String(e) };
        } finally {
            if (!quiet) calBusy = '';
        }
        if (quiet) calRefreshing = '';
        // Cancelled in the dialog, or answered after a tab was left: nothing to say.
        if (seq !== calSeq || (res && (res.canceled || res.stale))) { renderCalibration(); return; }
        if (!res || !res.success) {
            if (!quiet) {
                calError = L.calibrationError(res, 'Reading the card');
                if (app().setStatus) app().setStatus('Calibrating: the card could not be read, see Colour printing for why', 'error', 5000);
            } else if (calCard) {
                calCard.readWith = readWith;     // not asked again in a loop; the next change asks
            }
            renderCalibration();
            return;
        }
        const tiles = (Array.isArray(res.tiles) ? res.tiles : [])
            .filter(t => t && typeof t === 'object' && String(t.pos || '').trim())
            .map(t => ({ pos: String(t.pos).trim().toUpperCase(), label: String(t.label || ''),
                predicted_hex: String(t.predicted_hex || ''), inks: Math.round(Number(t.inks) || 0) }));
        const path0 = String(res.path || path || '');
        calCard = { ...res, path: path0, tiles, readWith };
        if (!calTyped.has(path0)) calTyped.set(path0, {});
        if (!calExact.has(path0)) calExact.set(path0, {});
        calError = '';
        renderCalibration();
        if (!quiet) {
            const first = $('colourMixCalRows').querySelector('input[type=text]');
            if (first) first.focus();
            const card = $('colourMixCalCard');
            if (card.scrollIntoView) card.scrollIntoView({ block: 'nearest' });
        }
    }

    /* A tile's value typed or picked. `fromPicker` writes the picked colour in the box. */
    function setCalValue(pos, value, fromPicker) {
        if (!calCard) return;
        const typed = { ...calTypedNow() };
        const v = String(value == null ? '' : value);
        const before = MX().hexInput(typed[pos]);
        if (v.trim()) typed[pos] = fromPicker ? v.toUpperCase() : v; else delete typed[pos];
        calTyped.set(calCard.path, typed);
        // A pasted reading is sent as written only while the box still shows its colour.
        if (MX().hexInput(typed[pos]) !== before) {
            const exact = { ...calExactNow() };
            delete exact[pos];
            calExact.set(calCard.path, exact);
        }
        if (fromPicker) {
            const box = $('colourMixCalRows').querySelector(`tr[data-pos="${CSS.escape(pos)}"] input[type=text]`);
            if (box) box.value = typed[pos] || '';
        }
        renderCalRows();
        renderCalCounts();
    }

    /* Pasted lines: the preview says what Fill the table would do. */
    function previewPaste() {
        const L = MX();
        if (!calCard) return;
        const parsed = L.parseMeasured($('colourMixCalPasteText').value, calCard.tiles.map(t => t.pos));
        $('colourMixCalPasteNote').textContent = L.pasteNote(parsed);
        $('btnMixCalPasteFill').disabled = !Object.keys(parsed.values).length;
    }

    function fillFromPaste() {
        const L = MX();
        if (!calCard) return;
        const parsed = L.parseMeasured($('colourMixCalPasteText').value, calCard.tiles.map(t => t.pos));
        const values = Object.entries(parsed.values);
        if (!values.length) return;
        const typed = { ...calTypedNow() };
        const exact = { ...calExactNow() };
        for (const [pos, hex] of values) {
            typed[pos] = hex.toUpperCase();
            if (parsed.exact[pos]) exact[pos] = parsed.exact[pos]; else delete exact[pos];
        }
        calTyped.set(calCard.path, typed);
        calExact.set(calCard.path, exact);
        calPasteErrors = parsed.errors.slice(0, 5);
        $('colourMixCalPasteNote').textContent = `Filled in ${values.length === 1 ? '1 tile' : `${values.length} tiles`}.`
            + (parsed.errors.length ? ` ${parsed.errors.length === 1 ? '1 line was' : `${parsed.errors.length} lines were`} `
                + 'left out (below).' : '');
        $('colourMixCalPasteErrors').innerHTML = calPasteErrors.length
            ? `<ul class="colour-notes">${calPasteErrors.map(e => `<li>${text(e)}</li>`).join('')}</ul>` : '';
        renderCalRows(true);
        renderCalCounts();
    }

    /* Fit (save false) or keep the fit (save true). */
    async function fitCalibration(save) {
        const L = MX();
        const fn = bridge('fit_mixing_calibration');
        if (!L || !calCard || calBusy) return;
        if (!fn) { calError = CAL_MISSING; renderCalibration(); return; }
        const typed = calTypedNow();
        if (!save && !L.fitState({ tiles: calCard.tiles, typed, minMixed: calCard.min_mixed }).enabled) return;
        const measured = L.measuredToSend(calCard.tiles, typed, calExactNow());
        const key = L.measuredKey(calCard.path, measured);
        const path = calCard.path;
        const pid = calPrinterId();
        calBusy = save ? 'save' : 'fit';
        calError = '';
        renderCalibration();
        if (app().setStatus) app().setStatus(save ? 'Keeping the calibration…' : 'Fitting the mixing model to your card…');
        let res;
        try {
            res = await fn(path, measured, pid, !!save);
        } catch (e) {
            res = { success: false, thrown: e && e.message ? e.message : String(e) };
        } finally {
            calBusy = '';
        }
        if (res && res.stale) { if (app().setStatus) app().setStatus(''); renderCalibration(); return; }
        if (!res || !res.success || (save && res.saved === false)) {
            calError = res && res.success
                ? 'The calibration was not kept. Fit again, then press Use this calibration.'
                : L.calibrationError(res, save ? 'Keeping the calibration' : 'The fit');
            if (app().setStatus) app().setStatus('Calibrating: that did not work, see Colour printing for why', 'error', 5000);
            renderCalibration();
            return;
        }
        calFit = { path, key, res: save ? { ...res, saved: true } : res };
        if (res.calibration && typeof res.calibration === 'object') calStatus = { printerId: pid, cal: res.calibration };
        if (save) {
            // Every prediction changes: the mixes are asked for again with the calibration.
            calEpoch++;
            if (app().setStatus) app().setStatus('Calibration kept: the mixes now predict with it', 'ok', 4000);
            renderMix();
            scheduleMix();
            followMixView();
        } else if (app().setStatus) {
            app().setStatus('Fitted: the result is in Colour printing', 'ok', 3000);
        }
        renderCalibration();
        const focus = save ? $('btnMixCalOpen') : ($('btnMixCalUse').classList.contains('hidden') ? $('btnMixCalFit') : $('btnMixCalUse'));
        if (focus && !focus.disabled) focus.focus();
    }

    /* Stop using the calibration kept for this printer. */
    async function forgetCalibration() {
        const L = MX();
        const fn = bridge('forget_mixing_calibration');
        if (!L || !fn || calBusy) return;
        const pid = calPrinterId();
        calBusy = 'forget';
        calError = '';
        renderCalibration();
        let res;
        try {
            res = await fn(pid);
        } catch (e) {
            res = { success: false, thrown: e && e.message ? e.message : String(e) };
        } finally {
            calBusy = '';
        }
        if (res && res.stale) {
            renderCalibration();
            return;
        }
        if (!res || !res.success) {
            calError = L.calibrationError(res, 'Stopping the calibration');
        } else {
            calStatus = { printerId: pid, cal: res.calibration && typeof res.calibration === 'object' ? res.calibration : { kept: false } };
            // A fit kept a moment ago can be kept again.
            if (calFit && calFit.res && calFit.res.saved) calFit = { ...calFit, res: { ...calFit.res, saved: false } };
            calEpoch++;
            if (app().setStatus) app().setStatus('Calibration no longer used: predictions use the published mixing model', 'ok', 4000);
            renderMix();
            scheduleMix();
            followMixView();
        }
        renderCalibration();
        const open = $('btnMixCalOpen');
        if (open && !open.disabled && !open.classList.contains('hidden')) open.focus();
    }

    function closeCalCard() {
        // What was typed stays with the card's path (calTyped), and so does its fit.
        calCard = null;
        calSeq++;
        calPasteErrors = [];
        $('colourMixCalPasteErrors').innerHTML = '';
        renderCalibration();
        const open = $('btnMixCalOpen');
        if (open && !open.classList.contains('hidden')) open.focus();
    }

    /* How to print the colours: 'filaments' or 'full'. Neither changes the paint: a
       Full colour paint stays on the model until Reduce colours (or Undo) replaces it. */
    function setWay(way) {
        const L = MX();
        if (!L) return;
        const next = L.cleanWay(way);
        if (next === prefs.way) return;
        prefs.way = next;
        savePrefs();
        // The hand tools are One filament per colour's: a brush stroke half-way stops.
        stopBrush();
        clearTimeout(mixTimer);
        mixAsked = '';
        mixError = '';
        showError('');
        // Tools that could not be read are read again when Full colour is chosen again.
        if (next === 'full' && toolsState && toolsState.failed) forgetTools();
        render();
        followMixView();
    }

    /* Make full colour: the model's own colours grouped into up to the Colours chosen,
       each mixed from the filaments above, as one undo step. */
    function makeFull() {
        const L = MX();
        const fn = bridge('full_colour');
        if (!L) return;
        if (!fn) { showError(api() ? FULL_MISSING : 'Meshwright is still starting. Try again in a moment.'); return; }
        if (colours && !colours.available) { showError(FULL_NO_COLOURS); return; }
        const src = mixSource();
        if (src.use === 'wait') return;
        showError('');
        prefs.detail = clampDetail($('colourDetail').value);
        $('colourDetail').value = prefs.detail;
        savePrefs();
        const printer = printerNow();
        const count = L.cleanFullCount(prefs.fullCount);
        return run($('btnColourFull'), 'Making full colour…', async () => {
            if (app().setStatus) app().setStatus('Making full colour: grouping the model\'s colours and mixing each…');
            // With the printer's tools the engine mixes its Colour tools; otherwise the inks listed here.
            const res = src.use === 'tools' && printer
                ? await fn(count, prefs.detail, String(printer.id || ''), null)
                : await fn(count, prefs.detail, '', L.toSend(prefs.mix.inks));
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                showError((res && res.error) || 'The full-colour paint could not be made. Try again, or choose fewer '
                    + 'Colours. If it keeps happening, the Console has the details.');
                if (app().setStatus) app().setStatus('Full colour: that did not work, see Colour printing for why', 'error', 5000);
                return;
            }
            keepWalls = true;
            takeOver = true;
            $('chkColourShow').checked = true;
            show(res, PAINT_VIEW);
            const n = palette().length;
            if (app().setStatus) app().setStatus(`Full colour: ${n} colour${n === 1 ? '' : 's'}, each mixed from your filaments`, 'ok', 4000);
        });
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

    /* From a picture: Windows' Open dialog for the picture, then the model painted in its
       colours, as one undo step. Cancelling the dialog says nothing; a picture that cannot
       be used is said in the engine's words, which say what to do. */
    function fromPicture() {
        const fn = bridge('colours_from_picture');
        if (!fn) { showError(api() ? PICTURE_MISSING : 'Meshwright is still starting. Try again in a moment.'); return; }
        showError('');
        prefs.detail = clampDetail($('colourDetail').value);
        $('colourDetail').value = prefs.detail;
        savePrefs();
        const count = logic.cleanPictureCount(prefs.pictureCount);
        return run($('btnColourPicture'), 'Taking the colours from the picture…', async () => {
            const res = await fn('', count, prefs.detail);
            if (res && res.stale) return;   // finished after its tab was left: tabs.js keeps it there
            if (res && res.canceled) return;   // no picture chosen: nothing to say
            if (!res || !res.success) {
                showError((res && res.error) || 'The colours could not be taken from that picture. Try again; if it '
                    + 'keeps happening, the Console has the details.');
                if (app().setStatus) app().setStatus('Colours from a picture: that did not work, see Colour printing for why', 'error', 5000);
                return;
            }
            keepPicture(res.picture);
            keepWalls = true;
            takeOver = true;
            $('chkColourShow').checked = true;
            show(res, PAINT_VIEW);
            const n = palette().length;
            const placed = res.picture && res.picture.method === 'place';
            if (app().setStatus) {
                app().setStatus(`Colours from the picture: ${n} filament${n === 1 ? '' : 's'}, `
                    + (placed ? 'placed where the picture shows them' : 'matched by likeness (see Colour printing for why)'),
                'ok', placed ? 4000 : 7000);
            }
        });
    }

    /* "Reduce to 32 colours" from Export file's question: Reduce colours under One
       filament per colour, with the count set to `n` and the other choices as they are
       there. Resolves to {done, colours}; a failure is said in the card, as for Reduce. */
    async function reduceTo(n) {
        const count = Math.min(MAX_COUNT, Math.max(2, Math.round(Number(n)) || MAX_COUNT));
        showCard();
        if (busy) return { done: false, why: 'Colour printing is busy. When it finishes, press Reduce colours there.' };
        const wasFull = wayFull();
        if (wasFull) setWay('filaments');
        chooseCount(count, false);
        render();
        await reduce();
        const p = paint();
        // Done only if the paint really is single filaments now, and few enough of them.
        const done = !!p && !(MX() && MX().isFull(p)) && palette().length <= count;
        if (!done && wasFull && p && MX() && MX().isFull(p)) setWay('full');
        if (done) showCard($('colourResult'));
        return { done, colours: done ? palette().length : 0 };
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
                      replace: 'colourReplaceFrom', raised: 'colourDetailRaised', carved: 'colourDetailCarved' };
    // Follow the shape's pickers end in "Leave as is", not "Put back".
    const LEAVE = new Set(['raised', 'carved']);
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
                erase.title = LEAVE.has(key) ? 'Leave these details the colour they are now'
                    : 'Put it back as Meshwright first painted it, before any changes by hand';
                erase.innerHTML = `<span class="fil-erase"></span>${LEAVE.has(key) ? 'Leave as is' : 'Put back'}`;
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
        if (LEAVE.has(key)) shapeTouched = true;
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
                // Nor Raised in and Carved in: "Leave as is" there is a choice, not a gap to fill.
                for (const key of Object.keys(target)) {
                    if (key !== 'replace' && !LEAVE.has(key)) target[key] = Number(added.slot);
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
        banner.classList.toggle('hidden', !brushOn && !pickOn);
        $('btnBrushStop').textContent = pickOn ? 'Stop picking' : 'Stop painting';
        if (pickOn) {
            $('brushBannerDot').style.background = 'transparent';
            $('brushBannerDot').style.borderStyle = 'dashed';
            const waiting = strokes.length ? ` · ${strokes.length} more waiting` : '';
            $('brushBannerText').textContent = 'Picking details: click one to leave it out or put it back'
                + (painting ? ` · applying…${waiting}` : ' · Esc to stop');
            return;
        }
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
        // The viewer has one brush: the fur card's button must stop saying Stop painting.
        if (window.meshwrightFur && window.meshwrightFur.stopBrush) window.meshwrightFur.stopBrush();
        showError('');
        stopPick();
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

    /* Everything that uses the viewer's one brush stops: painting, and picking details. */
    function stopBrush() {
        stopPick();
        stopPaintBrush();
    }

    function stopPaintBrush() {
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
            note(job.wait || 'Meshwright is still busy with the last change. Paint again once it finishes.');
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
                // `done` may depend on the answer (a detail left out or put back).
                takeEdit(res, typeof job.done === 'function' ? job.done(res) : job.done);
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

    /* ---------- follow the shape ---------- */
    /* The filaments for Colour the details: the defaults (logic.shapeDefaults) for new
       filaments, unless chosen by hand and still there. */
    function chooseShape() {
        const sig = paletteKey();
        if (shapeFor === sig) return;
        const c = logic.shapeChoices(palette(),
            shapeTouched ? { only: detailOnly, raised: target.raised, carved: target.carved } : null);
        detailOnly = c.only;
        target.raised = c.raised;
        target.carved = c.carved;
        shapeFor = sig;
    }

    const detailsMade = () => detailsTabs.has(tabNow || '');

    function renderShape() {
        const s = prefs.shape;
        $('colourShapeSteep').value = s.steep;
        $('colourShapeSteepValue').textContent = `${s.steep}°`;
        const max = $('colourStrayMax');
        if (document.activeElement !== max) max.value = s.maxFaces;
        $('chkStrayFollow').checked = s.follow;
        // Without the first box the sides have no detail to follow: shown off, kept as chosen.
        $('chkStraySides').checked = s.follow && s.sides;
        $('chkStraySidesRow').classList.toggle('off', !s.follow);
        $('chkStraySidesRow').title = s.follow ? ''
            : 'Turn on "Keep colour edges on the shape\'s edges" to use this.';

        const select = $('colourDetailOnly');
        const sig = paletteKey();
        if (select.dataset.sig !== sig) {
            select.innerHTML = '<option value="0">Any colour</option>'
                + palette().map(e => `<option value="${text(e.slot)}">Filament ${text(e.slot)} (${text(e.name)})</option>`).join('');
            select.dataset.sig = sig;
        }
        if (![...select.options].some(o => o.value === String(detailOnly))) detailOnly = 0;
        select.value = String(detailOnly);
        const chosen = select.selectedOptions[0];
        select.title = chosen ? chosen.textContent : '';
    }

    function updateShapeButtons(has, ready, p) {
        ['colourShapeSteep', 'colourStrayMax', 'chkStrayFollow', 'colourDetailOnly'].forEach(id => { $(id).disabled = !p; });
        $('chkStraySides').disabled = !p || !prefs.shape.follow;
        $('btnColourStray').disabled = !ready || !p;
        const can = logic.detailsReady(target.raised, target.carved);
        $('btnColourDetails').disabled = !ready || !p || !can;
        $('btnColourDetails').title = can ? ''
            : 'Choose a filament under Raised in, Carved in, or both. "Leave as is" for both changes nothing.';
        $('colourDetailPickRow').classList.toggle('hidden', !p || !detailsMade());
        $('btnColourDetailPick').disabled = !has || !p || !viewer();
        $('btnColourDetailPick').setAttribute('aria-pressed', pickOn ? 'true' : 'false');
        $('btnColourDetailPick').textContent = pickOn ? 'Stop picking details' : 'Pick details on the model';
    }

    /* The box's number, kept inside its limits and remembered. */
    function readStrayMax() {
        const max = $('colourStrayMax');
        prefs.shape = logic.cleanShape({ ...prefs.shape, maxFaces: max.value === '' ? prefs.shape.maxFaces : max.value });
        max.value = prefs.shape.maxFaces;
        savePrefs();
    }

    function fixStray() {
        const fn = bridge('fix_stray_colours');
        if (!fn) { showError(MISSING); return; }
        if (busy || !paint()) return;
        showError('');
        note('');
        readStrayMax();
        const s = prefs.shape;
        return run($('btnColourStray'), 'Fixing…', async () => {
            const res = await fn(s.maxFaces, s.follow, s.follow && s.sides, s.steep);
            takeEdit(res, res && !res.stale && res.success && !res.unchanged ? logic.strayDone(res) : null);
        });
    }

    function colourDetails() {
        const fn = bridge('colour_details');
        if (!fn) { showError(MISSING); return; }
        if (busy || !paint() || !logic.detailsReady(target.raised, target.carved)) return;
        showError('');
        note('');
        const tab = tabNow || '';
        if (app().setStatus) {
            app().setStatus('Finding the raised and carved details. The first time on a big model can take a while.', 'ok', 6000);
        }
        return run($('btnColourDetails'), 'Finding details…', async () => {
            const res = await fn(target.raised, target.carved, detailOnly, prefs.shape.steep, 12);
            const made = res && !res.stale && res.success && !res.unchanged;
            if (made) detailsTabs.add(tab);
            takeEdit(res, made ? logic.detailsDone(res) : null);
        });
    }

    /* Picking details uses the viewer's brush in its click-a-patch form: a click (not a
       drag) on the model sends the point, the same as Fill patch. */
    function pushPick() {
        const v = viewer();
        if (!pickOn || !v || !v.setBrush) return;
        v.setBrush({
            mode: 'fill',
            radius: logic.brushRadius(1, v.modelSize ? v.modelSize() : 0),
            colour: '#e6e8eb',
            onStroke: null,
            onFill: point => toggleDetailAt(point),
        });
    }

    function startPick() {
        const v = viewer();
        if (pickOn || !paint() || !v || !v.setBrush) return;
        if (!bridge('toggle_detail')) { showError(MISSING); return; }
        // The viewer has one brush: painting, here or in the fur card, stops first.
        stopPaintBrush();
        if (window.meshwrightFur && window.meshwrightFur.stopBrush) window.meshwrightFur.stopBrush();
        showError('');
        pickOn = true;
        // The details have to be on screen to be clicked, over any piece colours.
        $('chkColourShow').checked = true;
        syncViewport(true);
        if (!pickOn) return;   // the paint could not be shown
        if (v.clearHighlight) v.clearHighlight();
        pushPick();
        renderBanner();
        updateButtons();
        if (app().setStatus) app().setStatus('Click a detail on the model to leave it out or put it back. Esc stops.', 'ok', 4000);
    }

    function stopPick() {
        if (!pickOn) return;
        pickOn = false;
        const v = viewer();
        if (v && v.setBrush) v.setBrush(null);
        renderBanner();
        if ($('btnColourDetailPick')) updateButtons();
    }

    function toggleDetailAt(point) {
        const fn = bridge('toggle_detail');
        if (!fn) { showError(MISSING); return; }
        queueStroke({ send: () => fn(point), done: res => logic.toggleDone(res),
            wait: 'Meshwright is still busy with the last change. Click the detail again once it finishes.' });
    }

    function togglePick() {
        if (pickOn) stopPick(); else startPick();
    }

    function renderTools() {
        if (!paint()) { stopBrush(); return; }
        chooseShape();
        clampTargets();
        Object.keys(PICKERS).forEach(renderPicker);
        renderSwatches();
        renderRange();
        renderLimit();
        renderBrushMode();
        renderBanner();
        renderShape();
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
        // The answer that made a picture paint, however it arrives (here, or kept by tabs.js).
        if (res && res.picture) keepPicture(res.picture);
        stateNow = null;
        follow(res);
        if (!keepWalls) clearWalls();
        keepWalls = false;
        const now = !!paint();
        // A file just opened, new paint, or the model put back to its original colours
        // shows them, even if a shading mode had been chosen over the last ones.
        // Leaving it alone otherwise respects the switch.
        if (res && logic.showsAfter(res.operation, had, now)) $('chkColourShow').checked = true;
        // A new painting (or none): the details coloured before are not this one's to click
        // out, and its filaments are new, so Follow the shape starts from its defaults again.
        if (logic.detailsGone(res && res.operation, now)) {
            detailsTabs.delete(tabNow || '');
            stopPick();
            shapeTouched = false;
            shapeFor = null;
        }
        const claim = takeOver || (!had && now);
        takeOver = false;
        // A full-colour 3MF Meshwright saved opens painted in full colour: the card shows it
        // that way, not as 48 separate filaments. Otherwise the way chosen stays.
        if (res && ['load', 'revert'].includes(res.operation) && MX() && MX().isFull(paint())) setWay('full');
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
        pictureOverlay = null;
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
        return { picked: [...picked], pickedFrom, show: $('chkColourShow').checked, walls: lastWalls,
            picture: pictureOverlay };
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
        // The overlay is this model's own (or none): another tab's never stays behind.
        const keptPicture = saved.picture;
        pictureOverlay = keptPicture && typeof keptPicture.sig === 'string' && typeof keptPicture.url === 'string'
            ? keptPicture : null;
        if (saved.walls) showWallCheck(saved.walls);
        render();
    }

    /* The tab is being left: a brush stroke half-way belongs to this model, not the next. */
    function leave() {
        closePictureFit();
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
            renderPictureCount();
            if (paint()) renderOrder();
            renderOwnedSpools();
            scheduleChanges();
            // Full colour mixes with this printer's tools, counted at its layer height.
            if (toolsState && toolsState.printerId !== now) forgetTools();
            renderMix();
            scheduleMix();
        });
        // The model's unit sets its height in millimetres, and so the layers.
        // The Printed view's bands are counted in millimetres too.
        if ($('selUnit')) $('selUnit').addEventListener('change', () => { scheduleChanges(); scheduleMix(); followMixView(); });
        $('colourChanges').addEventListener('click', e => {
            if (e.target.closest('.colour-changes-printer') && window.meshwrightPrinter && window.meshwrightPrinter.goTo) {
                window.meshwrightPrinter.goTo();
            }
            // Load your printer: open My printers to list the spools loaded.
            const myp = e.target.closest('.colour-changes-myp');
            const MP = window.meshwrightMyPrinters;
            if (myp && MP) {
                const now = printerNow();
                if (myp.dataset.act === 'edit' && now && now.mine) MP.edit(now.id);
                else MP.open();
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
        if ($('btnColourOwnedSpools')) $('btnColourOwnedSpools').addEventListener('click', useSpoolsAsOwned);
        if ($('btnColourOwnedUndo')) $('btnColourOwnedUndo').addEventListener('click', undoSpools);
        renderOwned();

        $('colourDetail').value = prefs.detail;
        $('colourDetail').addEventListener('change', () => {
            prefs.detail = clampDetail($('colourDetail').value);
            $('colourDetail').value = prefs.detail;
            savePrefs();
        });

        $('btnColourReduce').addEventListener('click', reduce);

        // Colours from a picture: shut until wanted, and remembered open.
        const pictureFold = $('colourPictureFold');
        pictureFold.open = !!prefs.open.picture;
        pictureFold.addEventListener('toggle', () => {
            prefs.open.picture = pictureFold.open;
            savePrefs();
            // Its note moves between the picture's result and the list under the filaments.
            renderResult();
        });
        $('colourPictureCount').addEventListener('click', e => {
            const b = e.target.closest('button[data-count]');
            if (b) choosePictureCount(Number(b.dataset.count), false);
        });
        $('colourPictureCount').addEventListener('keydown', e => {
            const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            const { choices } = logic.pictureCountChoices(printerHolds(), prefs.pictureCount);
            const at = Math.max(0, choices.indexOf(logic.cleanPictureCount(prefs.pictureCount)));
            if (step) { e.preventDefault(); choosePictureCount(choices[Math.min(choices.length - 1, Math.max(0, at + step))], true); }
            else if (e.key === 'Home') { e.preventDefault(); choosePictureCount(choices[0], true); }
            else if (e.key === 'End') { e.preventDefault(); choosePictureCount(choices[choices.length - 1], true); }
        });
        renderPictureCount();
        $('btnColourPicture').addEventListener('click', fromPicture);
        // The outline over the picture, larger: a button, so Enter and Space open it too.
        $('btnColourPictureZoom').addEventListener('click', openPictureFit);
        $('btnPictureFitClose').addEventListener('click', closePictureFit);
        $('pictureFit').addEventListener('click', e => { if (e.target === $('pictureFit')) closePictureFit(); });
        // Keys in the capture phase, like the other dialogs: Esc closes it, and nothing
        // reaches the shortcuts of the app behind it. Tab stays on its one button.
        document.addEventListener('keydown', e => {
            if (!pictureFitOpen()) return;
            if (e.key === 'Escape') { e.preventDefault(); closePictureFit(); }
            else if (e.key === 'Tab') { e.preventDefault(); $('btnPictureFitClose').focus(); }
            e.stopPropagation();
        }, true);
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

        // Each section remembers being opened; shutting the brush's, or the card, ends painting,
        // and shutting Follow the shape ends picking details.
        const subs = { swatches: 'colourSwatchFold', range: 'colourRangeFold', brush: 'colourBrushFold',
            shape: 'colourShapeFold' };
        for (const [key, id] of Object.entries(subs)) {
            const sub = $(id);
            sub.open = !!prefs.open[key];
            sub.addEventListener('toggle', () => {
                prefs.open[key] = sub.open;
                savePrefs();
                if (key === 'range') markSwatches();
                if (key === 'brush' && !sub.open) stopPaintBrush();
                if (key === 'shape' && !sub.open) stopPick();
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
        // Esc leaves the brush, or picking details, unless something on top of it (a menu,
        // a dialog) is what it closes.
        document.addEventListener('keydown', e => {
            if (e.key !== 'Escape' || (!brushOn && !pickOn)) return;
            if (document.querySelector('.ctx-menu')) return;
            const open = id => { const el = $(id); return el && !el.classList.contains('hidden'); };
            if (open('modal') || open('about')) return;
            e.preventDefault();
            e.stopPropagation();
            const was = pickOn ? 'Picking details off' : 'Brush off';
            stopBrush();
            if (app().setStatus) app().setStatus(was, 'ok', 2000);
        }, true);

        // Follow the shape.
        $('colourShapeSteep').addEventListener('input', () => {
            prefs.shape = logic.cleanShape({ ...prefs.shape, steep: $('colourShapeSteep').value });
            $('colourShapeSteepValue').textContent = `${prefs.shape.steep}°`;
        });
        $('colourShapeSteep').addEventListener('change', savePrefs);
        $('colourStrayMax').addEventListener('change', readStrayMax);
        $('chkStrayFollow').addEventListener('change', () => {
            prefs.shape = logic.cleanShape({ ...prefs.shape, follow: $('chkStrayFollow').checked });
            savePrefs();
            renderShape();
            updateButtons();
        });
        $('chkStraySides').addEventListener('change', () => {
            if (!prefs.shape.follow) return;
            prefs.shape = logic.cleanShape({ ...prefs.shape, sides: $('chkStraySides').checked });
            savePrefs();
        });
        $('btnColourStray').addEventListener('click', fixStray);
        $('colourDetailOnly').addEventListener('change', () => {
            detailOnly = Math.max(0, Math.round(Number($('colourDetailOnly').value)) || 0);
            shapeTouched = true;
            renderShape();
        });
        $('btnColourDetails').addEventListener('click', colourDetails);
        $('btnColourDetailPick').addEventListener('click', togglePick);

        $('btnColourTidy').addEventListener('click', tidy);
        $('colourDetail').addEventListener('change', renderTidyHint);

        // ---- How to print the colours, and Full colour ----
        document.querySelectorAll('input[name="colourWay"]').forEach(r => {
            r.addEventListener('change', () => { if (r.checked) setWay(r.value); });
        });
        $('btnColourFull').addEventListener('click', makeFull);
        $('selFullCount').addEventListener('change', () => {
            prefs.fullCount = MX() ? MX().cleanFullCount($('selFullCount').value) : 0;
            savePrefs();
            renderFullSetup();
        });
        document.querySelectorAll('input[name="fullMethod"]').forEach(r => {
            r.addEventListener('change', () => { if (r.checked) setMethod(r.value); });
        });
        $('colourInks').addEventListener('change', e => {
            const li = e.target.closest('li[data-index]');
            if (!li || e.target.type !== 'color' || !MX()) return;
            setInks(MX().setInk(prefs.mix.inks, Number(li.dataset.index), e.target.value));
        });
        $('colourInks').addEventListener('click', e => {
            const move = e.target.closest('[data-move]');
            const moving = move && move.closest('li[data-index]');
            if (moving && !move.disabled && MX()) {
                const i = Number(moving.dataset.index), step = Number(move.dataset.move);
                const next = MX().moveInk(prefs.mix.inks, i, step);
                if (next) { setInks(next); focusMove('colourInks', i + step, step); }
                return;
            }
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
        $('btnColourTopsUse').addEventListener('click', () => {
            const said = topsNow();
            if (!said) return;
            const tools = mixSource().use === 'tools';
            const next = tools ? MX().orderSlots(toolsState.tools, said.order) : MX().orderInks(prefs.mix.inks, said.order);
            if (!next) return;
            topsApplied = { names: said.names, tools, before: tools ? toolsState.tools : prefs.mix.inks,
                key: topsKey(tools ? next.slots : next) };
            if (tools) changeTools(next);
            else setInks(next);
            renderTopsAdvice();
        });
        $('btnColourTopsBack').addEventListener('click', () => {
            const done = topsApplied;
            topsApplied = null;
            if (!done) return;
            if (done.tools) changeTools(MX().cleanTools(done.before));
            else setInks(done.before);
            renderTopsAdvice();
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
        $('colourToolsList').addEventListener('click', e => {
            const move = e.target.closest('[data-move]');
            const li = move && move.closest('li[data-index]');
            const L = MX();
            if (!li || move.disabled || !L || !toolsState || !toolsState.tools) return;
            const i = Number(li.dataset.index), step = Number(move.dataset.move);
            const next = L.moveSlot(toolsState.tools, i, step);
            if (!next) return;
            changeTools(next);
            focusMove('colourToolsList', i + step, step);
        });
        $('btnColourToolsReset').addEventListener('click', () => {
            changeTools(null, true);
            const first = $('colourToolsList').querySelector('select');
            if (first) first.focus();
        });
        $('colourWayFull').addEventListener('click', e => {
            if (e.target.closest('.mix-tools-printer') && window.meshwrightPrinter && window.meshwrightPrinter.goTo) {
                window.meshwrightPrinter.goTo();
            }
        });
        // Export full colour: the heights and backing are kept; the two saves; Hide on a result.
        fillExportSelects();
        [['selMixLayer', 'layer_mm'], ['selMixFirst', 'first_layer_mm'], ['selMixBacking', 'backing'],
            ['selMixSegment', 'segment_mm']].forEach(([id, key]) => {
            $(id).addEventListener('change', () => setMixExport(key, $(id).value));
        });
        $('btnFullExport').addEventListener('click', () => exportMix('full'));
        $('btnMixCard').addEventListener('click', () => exportMix('card'));
        $('colourMixExportResult').addEventListener('click', e => {
            if (!e.target.closest('[data-dismiss]')) return;
            const shown = exportShownNow();
            if (shown) mixExportResults.delete(shown.tab);
            renderMixExport();
            // The box under the pointer is gone: focus goes to a control that can take
            // it (a disabled button cannot, and the keyboard would start from the top).
            const next = [$('btnFullExport'), $('btnMixCard'), $('selMixLayer')].find(el => el && !el.disabled);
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
        // The Printed view's distance: follows the slider as it moves, kept once let go.
        $('colourMixDistanceRange').addEventListener('input', () => setMixDistance($('colourMixDistanceRange').value, false));
        $('colourMixDistanceRange').addEventListener('change', () => setMixDistance($('colourMixDistanceRange').value, true));

        // Calibrate to your printer.
        $('btnMixCalOpen').addEventListener('click', () => readCard('', false));
        $('btnMixCalForget').addEventListener('click', forgetCalibration);
        $('btnMixCalClose').addEventListener('click', closeCalCard);
        $('btnMixCalFit').addEventListener('click', () => fitCalibration(false));
        $('btnMixCalUse').addEventListener('click', () => fitCalibration(true));
        $('btnMixCalClear').addEventListener('click', () => {
            if (!calCard || calBusy) return;
            calTyped.set(calCard.path, {});
            calExact.set(calCard.path, {});
            renderCalRows(true);
            renderCalCounts();
            const first = $('colourMixCalRows').querySelector('input[type=text]');
            if (first) first.focus();
        });
        $('colourMixCalRows').addEventListener('input', e => {
            const tr = e.target.closest('tr[data-pos]');
            if (!tr) return;
            setCalValue(tr.dataset.pos, e.target.value, e.target.type === 'color');
        });
        $('colourMixCalRows').addEventListener('change', e => {
            // Let go of a box: a colour written as #abc or aabbcc is shown as #AABBCC.
            const tr = e.target.closest('tr[data-pos]');
            if (!tr || e.target.type !== 'text' || !MX()) return;
            const hex = MX().hexInput(e.target.value);
            if (hex) { e.target.value = hex.toUpperCase(); setCalValue(tr.dataset.pos, e.target.value, false); }
        });
        $('colourMixCalPasteText').addEventListener('input', previewPaste);
        $('btnMixCalPasteFill').addEventListener('click', fillFromPaste);

        render();
    });

    window.meshwrightColour = {
        refresh, clear, dropPaintView, stopBrush, logic, checkWalls, snapshot, restore, leave, exportedFull,
        // Whether the model on screen is painted with filaments (Open in slicer picks a filament slicer).
        painted: () => !!paint() && hasModel(),
        // The model's filaments as they stand now ([] when it has none): the Plinth card
        // offers them for the plinth and its name.
        palette: () => (hasModel() ? palette().map(e => ({ ...e })) : []),
        // Export file asks first when a 3MF would not suit the paint (mix.js exportAsk),
        // and its answers run here: the Full colour save, or Reduce colours to a count.
        exportAsk, exportFull, reduceTo,
        // Open in slicer with a full-colour paint: the settings chosen under Export full colour,
        // and the result shown there as that button's is.
        fullForSlicer, slicerSaved,
        // Colours from a picture that finished while its tab was not on screen (tabs.js):
        // its overlay image, shown now that the tab is back.
        keptPicture(block) { keepPicture(block); renderPicture(); },
    };
})();
