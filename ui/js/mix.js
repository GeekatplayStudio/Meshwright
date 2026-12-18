/*
 * Mixing colours from a few filaments ("Full colour" in Colour printing): the rules,
 * kept apart from the page so they can be tested (tests/test_mix_logic.cjs).
 *
 * Colour printing has two ways (`WAYS`): One filament per colour (Reduce colours,
 * filament_colours) and Full colour, which groups the model's own colours into up to
 * 64 and mixes each from cyan, magenta, yellow, white and black (engine full_colour).
 * Which way is chosen, the Colours choice and the export method are cleaned here.
 *
 * The engine (engine/cmyk/plan.py, through mix_preview) finds, for each colour of a
 * painted model, the recipe that comes closest (shares in percent for Full colour,
 * whole layers for older paint), the colour that recipe really prints as, and how far
 * that is from the colour asked for (DE2000).
 * Everything a person reads about it is worded here: the badge beside each colour,
 * the recipe in words, the one-line summary. The inks (the filaments loaded for
 * mixing) are checked and remembered here too, and so is which colour the viewport
 * draws each filament in for the Asked, Ideal and Out of reach views.
 *
 * With a filament printer chosen in Print check, the inks are that printer's tools
 * (engine cmyk_tools): each tool is set to Colour, Support, Spare or Off, and the
 * Colour ones are mixed. The tools' words live here too: the roles, the summary
 * line, the checks made before a change is sent, and the stats line (changes a
 * layer, extra minutes, plastic purged).
 *
 * The usual Export prints each colour as its own filament. "Export full colour"
 * (engine export_full_colour) writes a 3MF either for Bambu Studio's mixed filaments
 * (method 'mixed') or with each mixed colour cut into layer bands, one filament a band
 * (method 'bands', any slicer), and mixing_card a card of test tiles. Its words live
 * here too: which settings are offered, when the block shows, the result after a
 * save (file, filaments, backing, triangles) and the steps to take in the slicer.
 *
 * The Layers view (key 'printed') draws each mix as it prints, fading into the mix's
 * predicted colour as the chosen viewing distance grows (viewer.js showPrinted mirrors
 * printedInkAt and printedWeight in its shader): 'sublayers' for Bambu's mixed
 * filaments (from the second layer each layer split by the recipe's shares, lowest
 * tool at the bottom), 'cycle' for layer bands (one filament a layer, in the recipe's
 * repeat). Calibrating reads the card's -card.json, takes
 * the measured colour of each tile, and fits the mixing model to them (engine
 * fit_mixing_calibration): the paste preview, the sentences and when Fit and "Use
 * this calibration" can be pressed are here too.
 *
 * Exposes window.meshwrightMix = { logic }.
 */
(function () {
    'use strict';

    // engine/cmyk/plan.py MIN_INKS, MAX_INKS: two filaments are the fewest that mix,
    // nine the biggest tool changer planned for.
    const MIN_INKS = 2;
    const MAX_INKS = 9;
    // DE2000 up to 2.3 is the smallest difference most people can see; over 6
    // (engine/cmyk/gamut.py OUT_OF_GAMUT) the mix is plainly another colour.
    const MATCH_DE = 2.3;
    const LIMIT_DE = 6;
    // Cyan, magenta, yellow, white and black as engine/cmyk/plan.py DEFAULT_INKS has them.
    const DEFAULT_INKS = [
        { hex: '#009bc3', name: 'Cyan', code: 'C' },
        { hex: '#c9378c', name: 'Magenta', code: 'M' },
        { hex: '#f6b921', name: 'Yellow', code: 'Y' },
        { hex: '#e4e4e5', name: 'White', code: 'W' },
        { hex: '#252e2e', name: 'Black', code: 'K' },
    ];
    // Offered in turn when an ink is added, each one not already loaded.
    const ADD_STARTERS = ['#d22b2b', '#1e5bc6', '#2e9d4b', '#f07c1a', '#8a8f98', '#6a3d9a', '#ffffff', '#000000', '#7a4a2a'];
    const VIEWS = ['asked', 'ideal', 'printed', 'reach'];
    // The Printed view (viewer.js showPrinted). Seen from a chosen distance, how many
    // repeats of a mix fit in one degree of sight decides whether its stripes can be
    // told apart: under SEE_CPD they show, past GONE_CPD they have blended into one
    // colour. A 0.2 mm repeat blends at arm's length (about 52 cycles a degree) and a
    // 0.4 mm one does not (26); the eye's limit for strong contrast is near 50-60.
    const SEE_CPD = 25;
    const GONE_CPD = 50;
    // On screen the stripes are averaged over each pixel, so they never shimmer; once a
    // whole repeat is under about 1.4 pixels (0.7 repeats a pixel) it fades into the
    // mix's predicted colour, between these two.
    const AA_FROM = 0.35;
    const AA_TO = 0.7;
    // A faint line between layers, as each bead of a real print shows up close: how
    // much darker the line is at its middle (viewer.js PRINTED_GROOVE).
    const PRINTED_GROOVE = 0.18;
    // Bambu's guide keeps mixes within 40 degrees of upright; flatter than that, each
    // layer's top shows as a ring of one filament. A face counts as flat past this
    // share of its normal pointing up or down (sin 40 degrees).
    const MIX_SLOPE_UP = Math.sin(40 * Math.PI / 180);
    // Under this share of the mixed area on such faces, nothing is said.
    const MIX_SLOPE_SAY = 0.05;
    // The longest repeat the shader holds: the engine snaps shares to tenths at most, so
    // a cycle is up to 10 layers, and Bambu's mixed filaments have up to 3 sublayers. A
    // longer one shows its predicted colour instead of wrong stripes.
    const MAX_BANDS = 10;
    // The three ways the Layers view draws a mix (viewer.js PRINTED_FRAGMENT).
    const PRINTED_MODES = ['cycle', 'sublayers', 'dither'];
    // The two ways to print the colours, and Full colour's choices: how many colours
    // (0 = Auto, engine/cmyk/fullcolour.py FULL_MAX = 64) and the export method.
    const WAYS = ['filaments', 'full'];
    const FULL_COUNTS = [0, 16, 32, 64];
    const FULL_MAX = 64;
    const METHODS = ['mixed', 'prusa', 'bands', 'dither'];
    // Dithered patches (engine/cmyk/dither.py): the wall segment lengths offered
    // (SEGMENTS, default SEGMENT_MM), a top's square (CELL_TOP_MM), the slope from which
    // a face counts as a top (TOP_NZ), and the dither number's steps (STEPS,
    // TOP_LAYER_STEP). The viewer's shader holds the same numbers.
    const SEGMENTS = [2, 4, 8];
    const CELL_TOP_MM = 1;
    const TOP_NZ = 0.7;
    const DITHER_STEPS = [0.6180339887498949, 0.41421356237309515];
    const TOP_LAYER_STEP = 0.5698402909980532;
    const DITHER_OPPOSED = 0.05;
    // White and black among the inks: without them light tints and deep darks cannot be
    // mixed. As the engine judges them (engine/cmyk/fullcolour.py WHITE_L, WHITE_CHROMA;
    // plan.py black_ink, BLACK_L): a white is lighter than L* 80 with chroma under 20 (a
    // bright yellow is not one); a black is the ink lettered K, else one darker than L* 35.
    const WHITE_L = 80;
    const WHITE_CHROMA = 20;
    const BLACK_L = 35;
    // The slider: first "As you zoom" (0: the stripes show as long as the screen can
    // draw them), then viewing distances log spaced from 25 cm to 4 m.
    const DISTANCES = [
        { mm: 0, label: 'As you zoom' },
        { mm: 250, label: 'Up close' },
        { mm: 400, label: 'In your hand' },
        { mm: 600, label: 'Arm\'s length' },
        { mm: 1000, label: 'Across a table' },
        { mm: 1600, label: 'A few steps away' },
        { mm: 2500, label: 'On a shelf' },
        { mm: 4000, label: 'Across the room' },
    ];
    const DEFAULT_DISTANCE_MM = 0;
    // Millimetres in one unit of the model, as engine/units.py UNITS has them.
    const UNIT_MM = { mm: 1, cm: 10, m: 1000, in: 25.4 };
    // Calibrating: engine/cmyk/calibrate.py MIN_MIXED, the fewest measured mixed tiles a
    // fit is made from.
    const MIN_MIXED = 6;
    const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    // What a printer's tool can hold (engine cmyk_tools): a colour to mix with, support
    // material, something else (a spare, such as TPU), or nothing in use.
    const ROLES = ['colour', 'support', 'spare', 'off'];
    const ROLE_LABELS = { colour: 'Colour', support: 'Support', spare: 'Spare', off: 'Off' };
    const ROLE_TITLES = {
        colour: 'This tool holds a colour that is mixed with the others.',
        support: 'This tool holds support material. It is not used for mixing.',
        spare: 'This tool holds something else, such as TPU. It is not used for mixing.',
        off: 'This tool is not used.',
    };
    // Export full colour (engine/cmyk/export.py): the layer heights offered, and the backing,
    // the one filament inside the walls. The export and the cost line count the same
    // layers: the first is `first_layer_mm`, every one after it `layer_mm`.
    const LAYERS = [
        { value: 0.08, title: 'The smoothest mixes, and the most changes of filament: the slowest print.' },
        { value: 0.12, title: 'The usual height for mixing: the bands of colour blend at arm\'s length.' },
        { value: 0.16, title: 'Fewer changes of filament. Up close you may see the bands of each colour.' },
        { value: 0.2, title: 'The fewest changes, and the quickest print. The bands of colour are easier to see.' },
    ];
    const FIRST_LAYERS = [0.1, 0.15, 0.2, 0.25, 0.3];
    const BACKINGS = [
        { value: 'auto', label: 'Auto',
            title: 'White inside a light model, black inside a dark one, chosen from the painted colours.' },
        { value: 'white', label: 'White', title: 'White inside the walls: light colours stay bright.' },
        { value: 'black', label: 'Black', title: 'Black inside the walls: dark colours stay deep.' },
        { value: 'none', label: 'None',
            title: 'Nothing chosen: the inside prints in the object\'s own filament in your slicer.' },
        // Two skins (engine/cmyk/export.py "matched", MATCHED_METHODS): Full colour saved
        // for Bambu Studio's mixed filaments only, with a white tool and a black tool.
        { value: 'matched', label: 'White or black under each colour',
            title: 'A second skin under the colours: white under the light ones, black under the dark. '
                + 'It can make pale colours a little brighter and dark ones a little deeper. Bambu Studio needs '
                + 'one setting changed; the steps after saving say which.' },
    ];
    const CARD_BACKING_NOTE = 'The calibration card is backed with Auto: white or black under each colour is for '
        + 'the model only.';
    const EXPORT_DEFAULTS = { layer_mm: 0.12, first_layer_mm: 0.2, backing: 'auto', segment_mm: 4 };
    const SEGMENT_TITLES = {
        2: 'The finest patches: the mix reads as one colour sooner, but the walls get more start and stop marks.',
        4: 'The usual length: a balance between how soon the mix blends and how clean the walls print.',
        8: 'The cleanest walls, with the fewest start and stop marks. Up close the patches are easier to see.',
    };
    const thousands = n => String(Math.round(Number(n) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    const baseName = p => String(p || '').split(/[\\/]/).pop();
    const sentence = s => {
        const t = String(s == null ? '' : s).trim();
        if (!t) return '';
        return capital(/[.!?]$/.test(t) ? t : `${t}.`);
    };

    const HEX = /^#[0-9a-f]{6}$/i;
    const lower = h => String(h || '').toLowerCase();
    const plural = (n, one, many) => `${n} ${Number(n) === 1 ? one : (many || `${one}s`)}`;
    const capital = s => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
    const de = v => (Number.isFinite(Number(v)) ? Number(v).toFixed(1) : '?');
    const num = v => (v != null && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null);
    // 6 → "6", 6.5 → "6.5", 6.25 → "6.3": one decimal at most, none when it is whole.
    const short = v => String(Math.round(Number(v) * 10) / 10);
    // Each of 0..count-1 exactly once.
    const isOrder = (order, count) => Array.isArray(order) && count > 0 && order.length === count
        && new Set(order).size === count && order.every(v => Number.isInteger(v) && v >= 0 && v < count);
    const minutesText = m => {
        const whole = Math.round(m);
        if (whole < 60) return `${whole} min`;
        const h = Math.floor(whole / 60), rest = whole % 60;
        return rest ? `${h} h ${rest} min` : `${h} h`;
    };
    const gramsText = g => {
        if (g >= 1000) return `${short(g / 1000)} kg`;
        return g < 10 ? `${short(g)} g` : `${Math.round(g)} g`;
    };
    const pct = share => {
        const p = Number(share || 0) * 100;
        if (p === 0) return '0%';
        if (p > 0 && p < 0.1) return 'under 0.1%';
        return `${p < 10 ? p.toFixed(1) : Math.round(p)}%`;
    };

    const smoothstep = (a, b, x) => {
        const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
        return t * t * (3 - 2 * t);
    };
    const SHORT_HEX = /^(?:#?([0-9a-f]{6})|#([0-9a-f]{3}))$/i;
    /* '#abc', 'aabbcc', '#AABBCC' as '#aabbcc'; anything else null ('abc' too: three
       digits need the #, as the engine reads them). */
    const hexOf = value => {
        const m = SHORT_HEX.exec(String(value == null ? '' : value).trim());
        if (!m) return null;
        const h = m[1] || m[2].split('').map(c => c + c).join('');
        return `#${h.toLowerCase()}`;
    };
    const toHex = rgb => '#' + rgb.map(v => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, '0')).join('');
    /* CIE L*a*b* (D65) as the nearest screen colour, as engine/colour_math.py lab_to_hex. */
    const labToHex = (L, a, b) => {
        const fy = (L + 16) / 116, fx = a / 500 + fy, fz = fy - b / 200;
        const inv = f => (f ** 3 > 0.008856 ? f ** 3 : (f - 16 / 116) / 7.787);
        const X = 0.95047 * inv(fx), Y = inv(fy), Z = 1.08883 * inv(fz);
        const lin = [
            3.2404542 * X - 1.5371385 * Y - 0.4985314 * Z,
            -0.9692660 * X + 1.8760108 * Y + 0.0415560 * Z,
            0.0556434 * X - 0.2040259 * Y + 1.0572252 * Z,
        ];
        return toHex(lin.map(c => {
            const x = Math.min(1, Math.max(0, c));
            return (x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055) * 255;
        }));
    };
    // engine/cmyk/calibrate.py: a tile is 1-3 letters and 1-3 digits; a colour is #RRGGBB
    // (the # may be left off) or #RGB (the # needed, or "abc" would read as a colour).
    const POSITION = /^[a-z]{1,3}\d{1,3}$/i;
    const HEX6 = /^#?[0-9a-f]{6}$/i;
    const HEX3 = /^#[0-9a-f]{3}$/i;
    const LAB_WORDS = ['lab', 'cielab', 'l*a*b*'];
    const RGB_WORDS = ['rgb', 'srgb'];
    /* A line as quoted back in a message, as the engine quotes it: plain characters, 40 at most. */
    const shownLine = line => {
        const t = String(line).trim().replace(/[^\x20-\x7e]/g, '?');
        return t.length <= 40 ? t : `${t.slice(0, 37)}...`;
    };

    /* A hex colour as CIE L*a*b* (D65), as engine/colour_math.py hex_to_lab. */
    const hexToLab = hex => {
        const h = String(hex || '');
        if (!HEX.test(h)) return null;
        const lin = [1, 3, 5].map(i => {
            const c = parseInt(h.slice(i, i + 2), 16) / 255;
            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        });
        const X = (0.4124564 * lin[0] + 0.3575761 * lin[1] + 0.1804375 * lin[2]) / 0.95047;
        const Y = 0.2126729 * lin[0] + 0.7151522 * lin[1] + 0.0721750 * lin[2];
        const Z = (0.0193339 * lin[0] + 0.1191920 * lin[1] + 0.9503041 * lin[2]) / 1.08883;
        const f = t => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
        const fx = f(X), fy = f(Y), fz = f(Z);
        return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)];
    };

    const logic = {
        MIN_INKS, MAX_INKS, MATCH_DE, LIMIT_DE, VIEWS,
        SEE_CPD, GONE_CPD, AA_FROM, AA_TO, MAX_BANDS, MIN_MIXED, DEFAULT_DISTANCE_MM, PRINTED_GROOVE, MIX_SLOPE_UP,
        PRINTED_MODES: [...PRINTED_MODES], WAYS: [...WAYS], FULL_COUNTS: [...FULL_COUNTS], FULL_MAX,
        METHODS: [...METHODS],
        DEFAULT_INKS: DEFAULT_INKS.map(i => ({ ...i })),

        /* ---------------------------------------------------------- the two ways */

        /* How to print the colours, as remembered: 'filaments' (One filament per colour,
           the default) or 'full' (Full colour). */
        cleanWay(way) {
            return WAYS.includes(way) ? way : 'filaments';
        },

        /* How many colours Full colour makes: 0 (Auto), 16, 32 or 64; anything else Auto. */
        cleanFullCount(count) {
            const n = Math.round(Number(count));
            return FULL_COUNTS.includes(n) ? n : 0;
        },

        /* The Colours select, in order: [{value, label, title}]. */
        fullCountOptions() {
            return FULL_COUNTS.map(n => (n
                ? { value: String(n), label: `${n}`,
                    title: n === 16 ? 'Up to 16 colours: the quickest to slice, with broad patches of colour.'
                        : n === 32 ? 'Up to 32 colours: finer shading, still quick to slice.'
                            : 'Up to 64 colours, the most there can be: the finest shading.' }
                : { value: '0', label: 'Auto',
                    title: 'As few colours as keep the model looking like itself, up to 64.' }));
        },

        /* The export method, as remembered: 'mixed' (Bambu Studio mixed filaments, the
           default) or 'bands' (layer bands, any slicer). */
        cleanMethod(method) {
            return METHODS.includes(method) ? method : 'mixed';
        },

        /* The line under the method choice: which slicer each method is for. */
        methodHint(method) {
            if (logic.cleanMethod(method) === 'bands') {
                return 'For any slicer that paints by colour: each mixed colour is cut into thin bands, one filament a '
                    + 'band. Set the same layer heights in your slicer, or the colours land in the wrong layers.';
            }
            if (logic.cleanMethod(method) === 'dither') {
                return 'For any slicer that paints by colour: each mixed colour is cut into small patches of its '
                    + 'filaments, scattered so they never line up, on the walls and on flat tops too (layer bands '
                    + 'leave a flat top one filament). Set the same layer heights in your slicer.';
            }
            if (logic.cleanMethod(method) === 'prusa') {
                return 'For PrusaSlicer 2.9.6 or later: each colour becomes one of its mixed extruders (ColorMix), '
                    + 'printed as whole layers of each filament in turn. Open the file with File > Open Project, so '
                    + 'the mixes come in; your printer settings stay as they are.';
            }
            return 'For Bambu Studio 2.9.2 or later (also Snapmaker Orca FullSpectrum): each colour becomes one of '
                + 'its mixed filaments and the slicer mixes it as it prints. Open the file on its own, on an empty '
                + 'plate, so the mixes come in; in Snapmaker Orca, import it as geometry instead.';
        },

        /* How the Layers view draws a mix for an export method: 'sublayers' (Bambu's
           mixed filaments), 'cycle' (layer bands, and PrusaSlicer's ColorMix, which also
           prints whole layers of each filament in turn) or 'dither' (dithered patches). */
        printedMode(method) {
            const m = logic.cleanMethod(method);
            return m === 'bands' || m === 'prusa' ? 'cycle' : (m === 'dither' ? 'dither' : 'sublayers');
        },

        /* Whether a paint is Full colour's (engine paint.mode "full"). */
        isFull(paint) {
            return !!(paint && typeof paint === 'object' && paint.mode === 'full');
        },

        /* Which of white and black the inks lack, and what that costs, in words:
           {white, black, text}. `tools`: the inks are the printer's Colour tools (the
           advice is to set a tool to that colour), else the inks list. Empty text when
           both are there. */
        weakNote(inks, { tools = false } = {}) {
            const list = (Array.isArray(inks) ? inks : []).map(i => (typeof i === 'string' ? { hex: i } : i || {}));
            const labs = list.map(i => hexToLab(lower(i.hex))).filter(Boolean);
            const white = labs.some(l => l[0] > WHITE_L && Math.hypot(l[1], l[2]) < WHITE_CHROMA);
            const black = list.some(i => String(i.code || '').toUpperCase() === 'K') || labs.some(l => l[0] < BLACK_L);
            if (!labs.length || (white && black)) return { white, black, text: '' };
            const how = colour => (tools ? `Load ${colour} in a tool and set it to Colour` : `Add a ${colour} ink`);
            let text;
            if (!white && !black) {
                text = 'There is no white and no black to mix with, so the colours will be weaker: no light tints and '
                    + `no deep darks. ${how('white')}, and the same for black, to get them.`;
            } else if (!white) {
                text = `There is no white to mix with, so the colours will be weaker: no light tints or pastels. ${how('white')} to get them.`;
            } else {
                text = `There is no black to mix with, so the colours will be weaker: no deep darks or shadows. ${how('black')} to get them.`;
            }
            return { white, black, text };
        },

        /* The line above the colours of a Full colour paint. */
        fullLead(count, inks) {
            const n = Math.max(0, Math.round(Number(count) || 0));
            const names = (Array.isArray(inks) ? inks : []).map(i => logic.inkName(i)).filter(Boolean);
            const from = names.length ? ` from ${names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0]}`
                : ' from your filaments';
            return `${plural(n, 'colour')}, each mixed${from}. You load only those filaments; every colour is printed `
                + 'by mixing them.';
        },

        /* ---------------------------------------------------------- the inks */

        /* A remembered or typed list of inks, made safe to send: 2 to 9 entries of
           {hex, name, code}, colours that are not colours dropped. Too few left: the
           defaults, so the card always has something to mix with. */
        cleanInks(list) {
            const out = [];
            for (const raw of Array.isArray(list) ? list : []) {
                const ink = typeof raw === 'string' ? { hex: raw } : (raw && typeof raw === 'object' ? raw : null);
                if (!ink || !HEX.test(String(ink.hex || ''))) continue;
                const clean = { hex: lower(ink.hex) };
                const name = typeof ink.name === 'string' ? ink.name.trim().slice(0, 40) : '';
                const code = typeof ink.code === 'string' ? ink.code.replace(/[^0-9a-z]/gi, '').slice(0, 3).toUpperCase() : '';
                if (name) clean.name = name;
                if (code) clean.code = code;
                out.push(clean);
                if (out.length >= MAX_INKS) break;
            }
            return out.length >= MIN_INKS ? out : logic.DEFAULT_INKS.map(i => ({ ...i }));
        },

        /* Whether the inks are cyan, magenta, yellow, white and black as shipped. */
        isDefault(inks) {
            const list = Array.isArray(inks) ? inks : [];
            return list.length === DEFAULT_INKS.length
                && list.every((ink, i) => lower(ink && ink.hex) === DEFAULT_INKS[i].hex);
        },

        /* One ink's colour changed. Back to one of the shipped colours, it gets that
           ink's name and letter again; any other colour is named by the engine. */
        setInk(inks, index, hex) {
            const list = logic.cleanInks(inks);
            if (!HEX.test(String(hex || '')) || !(index >= 0 && index < list.length)) return list;
            const shipped = DEFAULT_INKS.find(d => d.hex === lower(hex));
            list[index] = shipped ? { ...shipped } : { hex: lower(hex) };
            return list;
        },

        /* One more ink, a colour not loaded yet; null at nine. */
        addInk(inks) {
            const list = logic.cleanInks(inks);
            if (list.length >= MAX_INKS) return null;
            const used = new Set(list.map(i => i.hex));
            const hex = ADD_STARTERS.find(h => !used.has(h)) || ADD_STARTERS[list.length % ADD_STARTERS.length];
            return [...list, { hex }];
        },

        /* Ink `index` moved one place up (`step` -1) or down (+1): its place is its tool
           number. null when it cannot go that way. */
        moveInk(inks, index, step) {
            const list = logic.cleanInks(inks);
            const to = index + step;
            if (!(index >= 0 && index < list.length) || !(to >= 0 && to < list.length)) return null;
            [list[index], list[to]] = [list[to], list[index]];
            return list;
        },

        /* One ink fewer; null at two, the fewest that mix. */
        removeInk(inks, index) {
            const list = logic.cleanInks(inks);
            if (list.length <= MIN_INKS || !(index >= 0 && index < list.length)) return null;
            list.splice(index, 1);
            return list;
        },

        /* What mix_preview is sent: every ink with its colour, and its name and letter
           when it has them (blank ones are named by the engine). */
        toSend(inks) {
            return logic.cleanInks(inks).map(i => ({ hex: i.hex, name: i.name || '', code: i.code || '' }));
        },

        /* The inks as a key: an answer is about these inks only if its key is the same. */
        inksKey(inks) {
            return (Array.isArray(inks) ? inks : []).map(i => lower(i && i.hex)).join(',');
        },

        /* An ink's name as a person reads it: "Cyan", "Light blue". */
        inkName(ink) {
            return capital(String((ink && ink.name) || 'filament'));
        },

        /* ---------------------------------------------------------- the answer */

        /* The model's filament colours as a key, in slot order. */
        coloursKey(palette) {
            return (Array.isArray(palette) ? palette : []).map(e => `${Number(e.slot)}:${lower(e.hex)}`).join(',');
        },

        /* The colours an answer was about, as the same key: it describes the colours on
           screen only when the two match (a newer paint may have arrived meanwhile). */
        answerKey(mix) {
            const list = mix && Array.isArray(mix.colours) ? mix.colours : [];
            return list.map((c, i) => `${Number(c.slot != null ? c.slot : i + 1)}:${lower(c.asked)}`).join(',');
        },

        /* The badge beside a colour: how near its mix comes, a plain word and ΔE.
           `out` is the engine's own out-of-reach verdict, which wins when given. */
        badge(deltaE, out, limit = LIMIT_DE) {
            const d = Number(deltaE);
            const far = out != null ? !!out : d > limit;
            if (far) {
                return { tone: 'far', word: 'out of reach', text: `out of reach, ΔE ${de(d)}`,
                    title: `Can't be mixed from these filaments: the nearest mix is off by ΔE ${de(d)}, `
                        + 'a difference anyone can see.' };
            }
            if (d <= MATCH_DE) {
                return { tone: 'good', word: 'matches', text: `matches, ΔE ${de(d)}`,
                    title: `The mix matches: ΔE ${de(d)} is too small for most people to see.` };
            }
            return { tone: 'near', word: 'close', text: `close, ΔE ${de(d)}`,
                title: `The mix comes close: ΔE ${de(d)} is a small difference you may notice side by side.` };
        },

        /* A recipe in words: "1 layer of Cyan, then 1 of Yellow, repeated." */
        recipeInWords(parts, inks) {
            const list = Array.isArray(parts) ? parts : [];
            const name = i => logic.inkName((inks || [])[Number(i)]);
            if (!list.length) return '';
            if (list.length === 1) return `${name(list[0][0])} on its own, no mixing.`;
            const said = list.map(([i, layers], at) => {
                const n = Math.max(1, Math.round(Number(layers) || 1));
                const what = at === 0 ? `${plural(n, 'layer')} of ${name(i)}` : `${n} of ${name(i)}`;
                return at === list.length - 1 ? `then ${what}` : what;
            });
            return `${said.join(', ')}, repeated.`;
        },

        /* A recipe as shares: [[ink, share], ...] with whole percents summing to 100,
           largest remainder first. Parts in percent (Full colour) and parts in layers
           (older paint) both come out as percents of the whole. */
        partsPercent(parts) {
            const list = (Array.isArray(parts) ? parts : [])
                .filter(p => Array.isArray(p) && Number.isFinite(Number(p[1])) && Number(p[1]) > 0)
                .map(p => [Number(p[0]), Number(p[1])]);
            const total = list.reduce((s, p) => s + p[1], 0);
            if (!(total > 0)) return [];
            const raw = list.map(p => (p[1] * 100) / total);
            const out = raw.map(Math.floor);
            let left = 100 - out.reduce((s, v) => s + v, 0);
            raw.map((v, i) => [v - Math.floor(v), i]).sort((a, b) => b[0] - a[0] || a[1] - b[1])
                .forEach(([, i]) => { if (left > 0) { out[i]++; left--; } });
            return list.map((p, i) => [p[0], out[i]]);
        },

        /* A Full colour recipe in words: "Cyan 70 % + Yellow 30 %" (as the engine's
           `words` and the how-to-print text write it), or "Cyan on its own". */
        partsInWords(parts, inks) {
            const list = logic.partsPercent(parts);
            const name = i => logic.inkName((inks || [])[Number(i)]);
            if (!list.length) return '';
            if (list.length === 1) return `${name(list[0][0])} on its own`;
            return list.map(([i, p]) => `${name(i)} ${p} %`).join(' + ');
        },

        /* The same in the compact list: "C70 Y30", or "C". */
        partsCodes(parts, inks) {
            const list = logic.partsPercent(parts);
            const code = i => {
                const ink = (inks || [])[Number(i)];
                return (ink && ink.code) || (ink && ink.name ? String(ink.name).charAt(0).toUpperCase() : '?');
            };
            if (list.length === 1) return code(list[0][0]);
            return list.map(([i, p]) => `${code(i)}${p}`).join(' ');
        },

        /* A Full colour palette entry's own recipe ({parts, label, printed_hex, delta_e,
           out_of_gamut}, engine full_colour) as a colour of a mix_preview answer, so a
           row can show it before the preview is in. Null without a recipe. */
        recipeColour(entry) {
            const r = entry && entry.recipe && typeof entry.recipe === 'object' ? entry.recipe : null;
            if (!r || !Array.isArray(r.parts) || !r.parts.length) return null;
            return {
                slot: Number(entry.slot), asked: lower(entry.hex), parts: r.parts, label: String(r.label || ''),
                hex: HEX.test(String(r.printed_hex || '')) ? lower(r.printed_hex) : lower(entry.hex),
                delta_e: num(r.delta_e), out_of_gamut: !!r.out_of_gamut,
            };
        },

        /* The tooltip of a colour's readout: the recipe, what it prints as, and the badge.
           `fine`: a Full colour recipe, said in percent. */
        describeColour(colour, inks, limit = LIMIT_DE, fine = false) {
            if (!colour) return '';
            const b = logic.badge(colour.delta_e, colour.out_of_gamut, limit);
            if (fine) {
                const words = logic.partsInWords(colour.parts, inks);
                return `${words}${words.endsWith('own') ? ', no mixing' : ''}. `
                    + `Prints as ${String(colour.hex || '').toUpperCase()} where the model has `
                    + `${String(colour.asked || '').toUpperCase()}. ${b.title}`;
            }
            return `${colour.label}: ${logic.recipeInWords(colour.parts, inks)} `
                + `Prints as ${String(colour.hex || '').toUpperCase()} where you asked for `
                + `${String(colour.asked || '').toUpperCase()}. ${b.title}`;
        },

        /* The one-line summary under the switch, from the answer and the model's
           filaments now (their share of the surface, which undo may have changed
           without changing a colour). Returns {tone, line, small}. */
        summary(mix, palette) {
            const colours = mix && Array.isArray(mix.colours) ? mix.colours : [];
            const inks = mix && Array.isArray(mix.inks) ? mix.inks.length : 0;
            const recipes = mix && Array.isArray(mix.palette) ? mix.palette.length : 0;
            const total = colours.length;
            const share = new Map((Array.isArray(palette) ? palette : []).map(e => [Number(e.slot), Number(e.share)]));
            const far = colours.filter(c => c.out_of_gamut);
            const known = far.every(c => Number.isFinite(share.get(Number(c.slot))));
            const farShare = far.reduce((sum, c) => sum + (share.get(Number(c.slot)) || 0), 0);
            const worst = colours.reduce((w, c) => Math.max(w, Number(c.delta_e) || 0), 0);
            const fil = plural(inks, 'filament');
            const of = known ? ` (${pct(farShare)} of the surface)` : '';
            let line, tone;
            if (!total) {
                line = 'There are no filament colours to mix yet.';
                tone = 'near';
            } else if (!far.length) {
                line = total === 1 ? `The one colour can be mixed from ${fil}.`
                    : `All ${total} colours can be mixed from ${fil}.`;
                tone = 'good';
            } else if (far.length === total) {
                line = total === 1 ? `The one colour is out of reach of these ${fil}: the nearest mix is off by ΔE ${de(worst)}.`
                    : `None of the ${total} colours can be mixed from these ${fil}; the nearest mixes are off by up to ΔE ${de(worst)}.`;
                tone = 'far';
            } else {
                const ok = total - far.length;
                line = `${ok} of ${total} colours can be mixed from ${fil}; `
                    + `${far.length}${of} ${far.length === 1 ? 'is' : 'are'} out of reach.`;
                tone = 'far';
            }
            const merged = Number(mix && mix.merged) || 0;
            if (mix && mix.ratios === 'fine') {
                // Full colour: each colour has a mix of its own, in shares of 5 or 10 %.
                return { tone, line, small: `Each colour is its own mix of these ${fil}, in shares of 5 % or 10 %. `
                    + 'ΔE is how different two colours look: up to 2.3 hardly anyone can tell, over 6 anyone can.' };
            }
            const small = `${plural(recipes, 'recipe')} from these ${fil}`
                + (merged ? ` (${merged} more looked the same as another, so ${merged === 1 ? 'it was' : 'they were'} left out).` : '.')
                + ' ΔE is how different two colours look: up to 2.3 hardly anyone can tell, over 6 anyone can.';
            return { tone, line, small };
        },

        /* ---------------------------------------------------------- the printer's tools */
        /* With a filament printer chosen in Print check (and an engine that knows tools),
           mixing uses that printer's tools: the ones set to Colour are the inks. Without
           one, the inks list from 2.4.4 is used, and the card says how to change that.
           Each tool is {role, hex?, filament?, code?, nozzle_mm?}; see cmyk_tools. */

        ROLES: [...ROLES],

        /* The role choices for a tool's select, in order: [{value, label, title}]. */
        roleOptions() {
            return ROLES.map(r => ({ value: r, label: ROLE_LABELS[r], title: ROLE_TITLES[r] }));
        },
        roleTitle(role) { return ROLE_TITLES[role] || ROLE_TITLES.off; },

        /* Where the inks come from: {use: 'tools' | 'inks', note, link}. `note` (when set)
           says in words why the inks list is used, `link` is the label of the button
           that opens Print check. `canAsk`: the engine has cmyk_tools. */
        toolsSource(printer, { canAsk = true } = {}) {
            if (!canAsk) return { use: 'inks', note: '', link: '' };
            if (!printer) {
                return { use: 'inks', link: 'Choose printer',
                    note: 'Choose your printer in Print check, and mixing uses the tools it has. '
                        + 'Until then, it uses the inks below.' };
            }
            if (printer.technology === 'resin') {
                const name = printer.name ? `the ${printer.name}` : 'a resin printer';
                return { use: 'inks', link: 'Change printer',
                    note: `Your printer in Print check, ${name}, prints in resin, so it has no filament tools. `
                        + 'Mixing uses the inks below. Choose a filament printer to use its tools.' };
            }
            return { use: 'tools', note: '', link: '' };
        },

        /* Where the inks come from now, with what is known of the printer's tools
           (`state`: colour.js toolsState, {printerId, tools, loading, saving, failed} or
           null): {use: 'tools', tools} the printer's tools; {use: 'wait', tools} while
           they are read or a change to them is kept; {use: 'inks', note, link} the inks
           list, with `failed` when the tools could not be read. */
        source(printer, state, { canAsk = true } = {}) {
            const src = logic.toolsSource(printer, { canAsk });
            if (src.use !== 'tools') return src;
            const t = state && state.printerId === printer.id ? state : null;
            if (t && t.failed) return { use: 'inks', note: '', link: '', failed: true };
            if (!t || !t.tools || t.loading || t.saving) return { use: 'wait', tools: t ? t.tools : null };
            return { use: 'tools', tools: t.tools };
        },

        /* That source as a key: the printer and its tools, or the inks. 'wait' matches
           no answer. The layer heights are not in it: the recipes do not depend on them,
           only the stats do (statsKey). */
        sourceKey(src, printer, inks) {
            if (!src || src.use === 'wait') return 'wait';
            if (src.use === 'tools') {
                return `tools:${printer.id}:${logic.toolsKey(src.tools)}`;
            }
            return `inks:${logic.inksKey(inks)}`;
        },

        /* What the stats (changes a layer, minutes, purge) were counted for: one state
           of one model in one tab, its unit (which sets its height in millimetres), and
           the layer heights chosen under Export full colour. Any of them changed, the stats
           are counted again; the recipes stay. */
        statsKey({ tab = '', state = null, unit = 'mm', layer_mm, first_layer_mm } = {}) {
            const s = logic.cleanExport({ layer_mm, first_layer_mm });
            return `${tab || ''}#${state}#${unit}#${s.layer_mm}#${s.first_layer_mm}`;
        },

        /* The tools as the engine sent them, made safe to show and send back. A colour
           tool always has a colour: its filament's shipped colour, or one not used yet. */
        cleanTools(raw) {
            if (!raw || typeof raw !== 'object' || !Array.isArray(raw.slots)) return null;
            const slots = raw.slots.slice(0, 64).map(s => {
                const src = s && typeof s === 'object' ? s : {};
                const out = { role: ROLES.includes(src.role) ? src.role : 'off' };
                if (typeof src.filament === 'string' && src.filament.trim()) out.filament = src.filament.trim().slice(0, 40);
                if (HEX.test(String(src.hex || ''))) out.hex = lower(src.hex);
                const code = typeof src.code === 'string' ? src.code.replace(/[^0-9a-z]/gi, '').slice(0, 3).toUpperCase() : '';
                if (code) out.code = code;
                const nozzle = num(src.nozzle_mm);
                if (nozzle != null && nozzle > 0) out.nozzle_mm = nozzle;
                return out;
            });
            slots.forEach((s, i) => {
                if (s.role !== 'colour' || s.hex) return;
                const shipped = DEFAULT_INKS.find(d => d.name.toLowerCase() === lower(s.filament));
                s.hex = shipped ? shipped.hex : logic.freeColour(slots, i);
            });
            const change = raw.change && typeof raw.change === 'object' ? raw.change : {};
            const count = num(raw.count);
            return {
                count: count != null ? Math.round(count) : slots.length,
                change: {
                    kind: change.kind === 'toolchanger' ? 'toolchanger' : 'single_nozzle',
                    seconds: Math.max(0, num(change.seconds) || 0),
                    purge_g: Math.max(0, num(change.purge_g) || 0),
                },
                slots,
            };
        },

        /* A colour for tool `index` that no other colour tool has: C, M, Y, W, K first. */
        freeColour(slots, index) {
            const used = new Set((slots || []).filter((s, i) => i !== index && s && s.role === 'colour' && s.hex)
                .map(s => lower(s.hex)));
            const pool = [...DEFAULT_INKS.map(d => d.hex), ...ADD_STARTERS];
            return pool.find(h => !used.has(h)) || pool[0];
        },

        /* The tools as a key: an answer is about these tools only if its key is the same. */
        toolsKey(tools) {
            const slots = tools && Array.isArray(tools.slots) ? tools.slots : [];
            return slots.map(s => `${(s && s.role) || 'off'}${s && s.role === 'colour' ? lower(s.hex) : ''}`).join(',');
        },

        /* Tool `index` set to `role`. Made a colour tool, it keeps the colour it had, or
           gets one no other colour tool has. Anything else: the tools unchanged. */
        setSlotRole(tools, index, role) {
            const t = logic.cleanTools(tools);
            if (!t || !ROLES.includes(role) || !(index >= 0 && index < t.slots.length)) return t;
            const slot = { ...t.slots[index], role };
            if (role === 'colour' && !slot.hex) {
                const hex = logic.freeColour(t.slots, index);
                const shipped = DEFAULT_INKS.find(d => d.hex === hex);
                delete slot.filament;
                delete slot.code;
                slot.hex = hex;
                if (shipped) { slot.filament = shipped.name.toLowerCase(); slot.code = shipped.code; }
            }
            t.slots[index] = slot;
            return t;
        },

        /* What tool `index` holds swapped with the tool above (`step` -1) or below (+1),
           for spools loaded in another order (cyan 1, black 2, magenta 3...). A nozzle
           size stays with its tool: it is the printer's, not the spool's. null when it
           cannot go that way. */
        moveSlot(tools, index, step) {
            const t = logic.cleanTools(tools);
            const to = index + step;
            if (!t || !(index >= 0 && index < t.slots.length) || !(to >= 0 && to < t.slots.length)) return null;
            const held = s => Object.fromEntries(Object.entries(s).filter(([k]) => k !== 'nozzle_mm'));
            const nozzle = s => (s.nozzle_mm != null ? { nozzle_mm: s.nozzle_mm } : {});
            const a = t.slots[index], b = t.slots[to];
            t.slots[index] = { ...held(b), ...nozzle(a) };
            t.slots[to] = { ...held(a), ...nozzle(b) };
            return t;
        },

        /* The colour tools' spools put in `order` (order[k]: which colour tool's spool goes
           to the k-th colour tool, counted among the colour tools only, as the engine's
           tops advice counts them). Other tools and every nozzle stay where they are.
           null when `order` is not an order of the colour tools. */
        orderSlots(tools, order) {
            const t = logic.cleanTools(tools);
            if (!t) return null;
            const at = t.slots.map((s, i) => (s.role === 'colour' ? i : -1)).filter(i => i >= 0);
            if (!isOrder(order, at.length)) return null;
            const held = s => Object.fromEntries(Object.entries(s).filter(([k]) => k !== 'nozzle_mm'));
            const was = t.slots.map(s => ({ ...s }));
            at.forEach((index, k) => {
                const nozzle = was[index].nozzle_mm;
                t.slots[index] = { ...held(was[at[order[k]]]), ...(nozzle != null ? { nozzle_mm: nozzle } : {}) };
            });
            return t;
        },

        /* The inks put in `order` (order[k]: the ink to put k-th). null when it is not one. */
        orderInks(inks, order) {
            const list = logic.cleanInks(inks);
            return isOrder(order, list.length) ? order.map(i => list[i]) : null;
        },

        /* The tops advice (engine/cmyk/tops.py) in words, for Bambu Studio's mixed
           filaments only: there each layer of a mix prints its filaments in ascending
           number, so a flat top shows the highest-numbered one. null when there is nothing
           worth saying: another method, no gain worth reloading spools for, or an answer
           that does not fit `count` colour filaments. {line, title, order, names}. */
        topsAdvice(tops, method, count) {
            if (logic.printedMode(method) !== 'sublayers' || !tops || typeof tops !== 'object' || !tops.offer) return null;
            const order = tops.order;
            const inks = Array.isArray(tops.inks) ? tops.inks : [];
            if (!isOrder(order, count) || inks.length !== count || order.every((v, i) => v === i)) return null;
            const now = Math.max(0, num(tops.now) || 0);
            const best = Math.max(0, num(tops.best) || 0);
            const label = ink => ink.code || logic.inkName(ink);
            const names = order.map(i => label(inks[i]));
            const line = 'A flat top shows only one filament of each mix: the one with the highest tool number. '
                + `In the order ${names.join(', ')}, the tops come closer to the model's colours.`;
            const title = `Average colour difference on tops facing up: ${short(now)} now, ${short(best)} in this order `
                + '(below 2 is hard to see). The mixes stay the same; only which filament ends each layer changes. '
                + 'Load your spools in this order, or use it and the export numbers them this way.';
            return { line, title, order: order.slice(), names };
        },

        /* What to do after Use this order: the spools must follow the numbers. */
        topsDone(names, tools) {
            const order = (Array.isArray(names) ? names : []).join(', ');
            return tools
                ? `Tools renumbered ${order}. Before you print, move each spool on the printer to the tool now `
                    + 'shown for it under What each tool holds.'
                : `Filaments put in the order ${order}. Load your spools in this order before you print.`;
        },

        /* Tool `index` holds another colour. One of the shipped colours brings its name
           and letter back; any other colour is named by the engine. */
        setSlotColour(tools, index, hex) {
            const t = logic.cleanTools(tools);
            if (!t || !HEX.test(String(hex || '')) || !(index >= 0 && index < t.slots.length)) return t;
            const shipped = DEFAULT_INKS.find(d => d.hex === lower(hex));
            const slot = { ...t.slots[index], hex: lower(hex) };
            delete slot.filament;
            delete slot.code;
            if (shipped) { slot.filament = shipped.name.toLowerCase(); slot.code = shipped.code; }
            t.slots[index] = slot;
            return t;
        },

        /* Checked before set_cmyk_tools is called, with the engine's own rules, so a
           mistake is said at once and nothing is sent: {ok, error}. */
        checkTools(tools) {
            const t = tools && Array.isArray(tools.slots) ? tools : null;
            if (!t) return { ok: false, error: 'The tools of this printer have not arrived yet. Wait a moment, then try again.' };
            const count = num(t.count);
            if (count != null && count !== t.slots.length) {
                return { ok: false, error: `This printer has ${plural(count, 'tool')}, but ${t.slots.length} are listed. `
                    + 'Press "Reset to this printer\'s tools".' };
            }
            for (let i = 0; i < t.slots.length; i++) {
                const s = t.slots[i] || {};
                if (!ROLES.includes(s.role)) {
                    return { ok: false, error: `Tool ${i + 1} has no role. Choose Colour, Support, Spare or Off for it.` };
                }
                if (s.role === 'colour' && !HEX.test(String(s.hex || ''))) {
                    return { ok: false, error: `Tool ${i + 1} has no colour. Click its swatch and pick the colour of its spool.` };
                }
            }
            const colours = t.slots.filter(s => s.role === 'colour').length;
            if (!colours) return { ok: false, error: 'Set at least one tool to Colour. Mixing needs colours to mix.' };
            // The engine's rule, said here so the row snaps back at once and nothing is sent.
            if (t.slots.length >= 2 && colours < 2) {
                return { ok: false, error: 'Keep at least two colour tools: mixing needs two or more. '
                    + 'To change this one, set another tool to Colour first.' };
            }
            if (colours > MAX_INKS) {
                return { ok: false, error: `Mixing can use up to ${MAX_INKS} colour tools, and ${colours} are set to Colour. `
                    + `Set ${colours - MAX_INKS} of them to Spare or Off.` };
            }
            return { ok: true, error: '' };
        },

        /* What is sent to set_cmyk_tools: the tools as cleaned, nothing else. */
        toolsToSend(tools) {
            const t = logic.cleanTools(tools);
            return t && { count: t.count, change: { ...t.change }, slots: t.slots.map(s => ({ ...s })) };
        },

        /* The line under the printer's name: "7 tools · tool changer, about 6 s a change",
           or "4 tools · one nozzle, purges every change". Returns {line, title, tone}. */
        toolsSummary(tools) {
            const t = tools && Array.isArray(tools.slots) ? tools : null;
            if (!t) return { line: '', title: '', tone: '' };
            const head = plural(t.slots.length, 'tool');
            const ch = t.change || {};
            const s = Math.max(0, num(ch.seconds) || 0);
            const g = Math.max(0, num(ch.purge_g) || 0);
            const each = s >= 60 ? `${short(s / 60)} min` : `${short(s)} s`;
            if (ch.kind === 'toolchanger') {
                return { tone: 'good', line: `${head} · tool changer${s > 0 ? `, about ${each} a change` : ''}`,
                    title: 'Each tool has its own nozzle, so a change of filament wastes no plastic.'
                        + (s > 0 ? ` A change takes about ${each}.` : '') };
            }
            const title = ['All filaments share one nozzle, so the old one is pushed out at every change.'];
            if (g > 0) title.push(`Each change purges about ${gramsText(g)} of plastic.`);
            if (s > 0) title.push(`A change takes about ${each}.`);
            return { tone: 'warn', line: `${head} · one nozzle, purges every change`, title: title.join(' ') };
        },

        /* The fold's own short line: "5 of 7 hold colours". */
        toolsCount(tools) {
            const slots = tools && Array.isArray(tools.slots) ? tools.slots : [];
            const n = slots.filter(s => s && s.role === 'colour').length;
            return `${n} of ${slots.length} ${n === 1 ? 'holds a colour' : 'hold colours'}`;
        },

        /* A tool's name in its row: the colour's name ("Cyan"), or what it holds. `ink`
           is the engine's name for this colour, when an answer is about these tools. */
        slotName(slot, ink) {
            const s = slot || {};
            if (s.role === 'colour') {
                if (ink && ink.name && lower(ink.hex) === lower(s.hex)) return logic.inkName(ink);
                if (s.filament) return capital(s.filament);
                return String(s.hex || '').toUpperCase() || 'Colour';
            }
            if (s.role === 'support') return 'Support material';
            if (s.role === 'spare') return s.filament ? `Spare: ${String(s.filament).toUpperCase()}` : 'Spare, not mixed';
            return 'Not used';
        },

        /* The stats line under the recipes: "Up to 4 changes a layer · about 12 min extra
           · about 3 g purged". Every number is an estimate and says so beside it.
           Returns {line, title, tone}, or null when there are no stats. */
        statsLine(stats) {
            if (!stats || typeof stats !== 'object') return null;
            const max = Math.max(0, Math.round(num(stats.max_swaps_per_layer) || 0));
            const minutes = Math.max(0, num(stats.extra_minutes) || 0);
            const purge = Math.max(0, num(stats.purge_g) || 0);
            const changes = Math.max(0, Math.round(num(stats.changes) || 0));
            const layers = Math.max(0, Math.round(num(stats.layers) || 0));
            const used = Math.max(0, Math.round(num(stats.colours_used) || 0));
            const layer = num(stats.layer_mm);
            const single = stats.change_kind === 'single_nozzle';
            const over = layers ? ` over ${plural(layers, 'layer')}${layer ? ` of ${short(layer)} mm` : ''}` : '';
            const usedText = used ? ` ${plural(used, 'colour tool')} ${used === 1 ? 'is' : 'are'} used.` : '';
            if (!max || !changes) {
                return { tone: 'good', line: 'No changes of filament: each layer prints in one filament.',
                    title: `No filament changes${over}.${usedText}` };
            }
            const time = minutes < 1 ? 'under 1 min extra' : `about ${minutesText(minutes)} extra`;
            const waste = purge <= 0 ? 'nothing purged' : (purge < 1 ? 'under 1 g purged' : `about ${gramsText(purge)} purged`);
            const line = `Up to ${plural(max, 'change')} a layer · ${time} · ${waste}`;
            const title = `${plural(changes, 'change')} of filament in all${over}.${usedText} `
                + 'Worked out from the usual change time'
                + (single ? ' and purge of this printer' : ' of this printer')
                + '; your slicer may count a little differently.';
            return { tone: single && purge > 0 ? 'near' : '', line, title };
        },

        /* ---------------------------------------------------------- export the mix */

        LAYER_CHOICES: LAYERS.map(l => l.value),
        FIRST_LAYER_CHOICES: [...FIRST_LAYERS],
        BACKINGS: BACKINGS.map(b => b.value),
        SEGMENTS: [...SEGMENTS],
        CELL_TOP_MM,
        TOP_NZ,
        DITHER_STEPS: [...DITHER_STEPS],
        TOP_LAYER_STEP,
        DITHER_OPPOSED,
        EXPORT_DEFAULTS: { ...EXPORT_DEFAULTS },
        CARD_BACKING_NOTE,

        /* The remembered export settings, made safe to send: a value not offered goes
           back to its default (0.12 mm, first layer 0.2 mm, Auto, 4 mm patches). */
        cleanExport(saved) {
            const src = saved && typeof saved === 'object' ? saved : {};
            const pick = (v, list, fallback) => {
                const n = Number(v);
                const hit = v == null || v === '' ? undefined : list.find(x => Math.abs(x - n) < 1e-9);
                return hit !== undefined ? hit : fallback;
            };
            return {
                layer_mm: pick(src.layer_mm, LAYERS.map(l => l.value), EXPORT_DEFAULTS.layer_mm),
                first_layer_mm: pick(src.first_layer_mm, FIRST_LAYERS, EXPORT_DEFAULTS.first_layer_mm),
                backing: BACKINGS.some(b => b.value === src.backing) ? src.backing : EXPORT_DEFAULTS.backing,
                segment_mm: pick(src.segment_mm, SEGMENTS, EXPORT_DEFAULTS.segment_mm),
            };
        },

        /* The patch lengths on the walls (dithered patches): [{value, label, title}]. */
        segmentOptions() {
            return SEGMENTS.map(v => ({ value: String(v), label: `${v} mm`, title: SEGMENT_TITLES[v] }));
        },

        /* The choices for the three selects, in order: [{value, label, title}]. */
        layerOptions() {
            return LAYERS.map(l => ({ value: String(l.value), label: `${l.value} mm`, title: l.title }));
        },
        firstLayerOptions() {
            return FIRST_LAYERS.map(v => ({ value: String(v), label: `${v} mm`,
                title: v === EXPORT_DEFAULTS.first_layer_mm
                    ? 'The first layer Bambu Studio and Orca Slicer use unless you change it.'
                    : 'Only the first layer, the one on the plate. Set the same in your slicer.' }));
        },
        backingOptions() {
            return BACKINGS.map(b => ({ ...b }));
        },

        /* Which of `inks` ([{hex, code}], the colour tools in order) are the white and the
           black, as the engine picks them (engine/cmyk/export.py white_ink, plan.py
           black_ink): the white is the ink lettered W if lighter than L* 80, else the
           lightest when lighter than that; the black the ink lettered K, else the darkest
           when darker than L* 35. {white, black} as indexes or null, and `both` when they
           are two different inks. */
        whiteAndBlack(inks) {
            const list = (Array.isArray(inks) ? inks : []).map(i => (typeof i === 'string' ? { hex: i } : i || {}));
            const light = list.map(i => { const lab = hexToLab(lower(i.hex)); return lab ? lab[0] : null; });
            const code = i => String(list[i].code || '').toUpperCase();
            const known = light.map((l, i) => i).filter(i => light[i] != null);
            let white = known.find(i => code(i) === 'W' && light[i] > WHITE_L);
            if (white === undefined && known.length) {
                const lightest = known.reduce((a, b) => (light[b] > light[a] ? b : a));
                if (light[lightest] > WHITE_L) white = lightest;
            }
            let black = list.findIndex((ink, i) => code(i) === 'K');
            if (black < 0) {
                black = undefined;
                if (known.length) {
                    const darkest = known.reduce((a, b) => (light[b] < light[a] ? b : a));
                    if (light[darkest] < BLACK_L) black = darkest;
                }
            }
            white = white === undefined ? null : white;
            black = black === undefined ? null : black;
            return { white, black, both: white != null && black != null && white !== black };
        },

        /* The backing sent and shown, from what is kept (`saved`, and `chosen`: picked by
           hand in the select), the export `method`, the colour `inks` (null while the
           printer's tools are read) and `kind`: 'full' (Export full colour) or 'card' (the
           calibration card). White or black under each colour ("matched") is the default
           for Bambu Studio's mixed filaments when there is a white and a black to put
           under the colours; the engine takes it there only, so it is never sent for the
           other methods or the card, which fall back to Auto. A backing picked by hand
           is kept. A remembered White, Black or None counts as picked: those were never
           the default. Returns {value, matched: {enabled, why, label}, note}: `note` says
           why a chosen "matched" is not used, `why` why it cannot be chosen now. */
        backingChoice({ saved, chosen = false, method, inks = null, kind = 'full' } = {}) {
            const s = logic.cleanExport({ backing: saved }).backing;
            const m = logic.cleanMethod(method);
            const both = inks ? logic.whiteAndBlack(inks).both : false;
            const label = BACKINGS.find(b => b.value === 'matched').label;
            let why = '';
            if (m !== 'mixed') why = 'Bambu Studio mixed filaments only';
            else if (inks && !both) why = 'needs a white tool and a black tool';
            else if (!inks) why = 'waiting for the printer\'s tools';
            const can = !why;
            const picked = !!chosen || (s !== 'auto' && s !== 'matched');
            let value;
            if (kind === 'card') value = picked && s !== 'matched' ? s : 'auto';
            else if (picked && s !== 'matched') value = s;
            else value = can ? 'matched' : 'auto';
            let note = '';
            if (s === 'matched' && picked && value !== 'matched') {
                note = kind === 'card'
                    ? CARD_BACKING_NOTE
                    : (m !== 'mixed'
                        ? 'White or black under each colour works with Bambu Studio mixed filaments only, so Auto is used.'
                        : (inks ? 'White or black under each colour needs a tool holding white and one holding black, '
                            + 'so Auto is used. Set them under What each tool holds.' : ''));
            }
            return { value, note, matched: { enabled: can, why, label: can ? label : `${label} (${why})` } };
        },

        /* After a save with white or black under each colour (export_full_colour's `skins`), the
           parts in one line: "Saved as two parts: white under 58% of the surface and all through
           the inside, and black 1.6 mm deep under the other 42%." Empty without skins. */
        skinsLine(skins) {
            if (!skins || typeof skins !== 'object') return '';
            const inside = skins.inside === 'black' ? 'black' : (skins.inside === 'white' ? 'white' : '');
            if (!inside) return 'Saved with white under the light colours and black under the dark.';
            const share = num(skins.white_share);
            const zone = skins.zone === 'black' || skins.zone === 'white' ? skins.zone : '';
            if (!zone || share == null) return `Saved as one part: ${inside} under all the colours and inside.`;
            const white = Math.round(Math.min(1, Math.max(0, share)) * 100);
            const most = inside === 'white' ? white : 100 - white;
            const deep = (num(skins.colour_mm) ?? 0.8) + (num(skins.backing_mm) ?? 0.8);
            return `Saved as two parts: ${inside} under ${most}% of the surface and all through the inside, `
                + `and ${zone} ${+deep.toFixed(1)} mm deep under the other ${100 - most}%.`;
        },

        /* The line under the settings: what the heights mean, and what the backing is.
           `method` 'mixed' (Bambu Studio mixed filaments): the slicer cuts the layers, so
           the heights are for the Layers view and the counts; anything else: the bands
           are cut at them, so the slicer must use the same. */
        exportSettingsHint(settings, method) {
            const s = logic.cleanExport(settings);
            const backing = BACKINGS.find(b => b.value === s.backing);
            if (method === 'mixed') {
                return `The layers are drawn and counted at ${s.layer_mm} mm, first layer ${s.first_layer_mm} mm; `
                    + 'your slicer\'s own layer height decides the print. Bambu\'s guide suggests 0.2 mm layers with a '
                    + `0.4 mm nozzle for mixed colours. Backing: ${backing.title}`;
            }
            if (method === 'prusa') {
                return `The layers are drawn and counted at ${s.layer_mm} mm, first layer ${s.first_layer_mm} mm; `
                    + 'your slicer\'s own layer height decides the print. Prusa\'s guide asks for 0.15 mm layers or '
                    + `thinner, 0.1 mm for the smoothest mixes. Backing: ${backing.title}`;
            }
            const patches = method === 'dither'
                ? ` Patches: ${s.segment_mm} mm long on the walls, ${CELL_TOP_MM} mm squares on flat tops.` : '';
            return `Set the same heights in your slicer (${s.layer_mm} mm, first layer ${s.first_layer_mm} mm), `
                + `or the colours land in the wrong layers.${patches} Backing: ${backing.title}`;
        },

        /* Whether the Export full colour block shows, and what it says above its buttons.
           Shown for a filament printer with two or more colour tools, and with no
           printer chosen (the engine then exports the filaments the colours were mixed
           from, in order, as filaments 1 to N); hidden for a resin printer or one with
           fewer than two colour tools, which the notes above already explain. `src` is
           source(). Returns {show, ready, note}: `ready` false while the tools are being read. */
        exportShows(printer, src, inks) {
            const hidden = { show: false, ready: false, note: '' };
            if (!printer) {
                const own = Array.isArray(inks) && inks.length && !logic.isDefault(inks);
                return { show: true, ready: true,
                    note: own
                        ? `No printer is chosen, so the 3MF has the ${inks.length} filaments above, in that order, as filaments 1 to ${inks.length}.`
                        : 'No printer is chosen, so the 3MF has cyan, magenta, yellow, white and black as filaments 1 to 5.' };
            }
            if (printer.technology === 'resin' || !src) return hidden;
            const tools = src.tools && Array.isArray(src.tools.slots) ? src.tools : null;
            const colours = tools ? tools.slots.filter(s => s && s.role === 'colour').length : 0;
            if (src.use === 'tools' || (src.use === 'wait' && tools)) {
                if (colours < MIN_INKS) return hidden;
                const n = tools.slots.length;
                const name = printer.name ? `the ${printer.name}` : 'your printer';
                return { show: true, ready: src.use === 'tools',
                    note: src.use === 'tools'
                        ? `Filaments 1 to ${n} in the 3MF are the ${plural(n, 'tool')} of ${name}, in the same order.`
                        : 'Waiting for the printer\'s tools…' };
            }
            return hidden;
        },

        /* The filaments in the order the slicer numbers them: "T1 Cyan, T2 Magenta, T6 Support". */
        filamentList(filaments) {
            const list = Array.isArray(filaments) ? filaments : [];
            const said = { support: 'Support', spare: 'Spare', off: 'Not used' };
            return list.map((f, i) => {
                const src = f && typeof f === 'object' ? f : {};
                const n = num(src.tool) != null && num(src.tool) > 0 ? Math.round(num(src.tool)) : i + 1;
                const name = typeof src.name === 'string' && src.name.trim() ? capital(src.name.trim())
                    : (said[src.role] || String(src.hex || '').toUpperCase() || 'Colour');
                return `T${n} ${name}`;
            }).join(', ');
        },

        /* The backing in words: which filament fills the inside, and why. */
        backingLine(backing, asked) {
            if (backing && typeof backing === 'object') {
                const n = num(backing.tool) != null && num(backing.tool) > 0 ? Math.round(num(backing.tool)) : null;
                const name = typeof backing.name === 'string' && backing.name.trim() ? capital(backing.name.trim())
                    : String(backing.hex || '').toUpperCase();
                const who = n ? `T${n} ${name}`.trim() : name;
                const why = sentence(backing.why);
                return `Backing inside the walls: ${who}.${why ? ` ${why}` : ''}`;
            }
            return asked === 'none'
                ? 'No backing, as you chose: the inside prints in the object\'s own filament in your slicer.'
                : 'No backing: the inside prints in the object\'s own filament in your slicer.';
        },

        /* The result box after a save: {title, file, path, lines, steps, stepsLabel}.
           `kind` is 'full' (export_full_colour) or 'card' (mixing_card); 'mixed' is the
           layer-band lines 'full' is built on. `asked` the backing chosen. Every string the engine sent stays a
           string: the page escapes it. */
        exportResult(res, kind, asked) {
            const r = res && typeof res === 'object' ? res : {};
            if (kind === 'full') {
                // Layer bands and dithered patches are cut here; mixed filaments are the slicer's.
                const bands = r.method === 'bands' || r.method === 'dither';
                const prusa = r.method === 'prusa';
                const out = logic.exportResult(bands ? r : { ...r, faces_before: null, faces_after: null, layer_mm: null,
                    first_layer_mm: null, layers: null }, 'mixed', asked);
                if (r.method === 'dither') {
                    out.lines = out.lines.map(l => l.replace(' cut into bands, ', ' cut into patches, '));
                    const seg = num(r.segment_mm);
                    if (seg) {
                        out.lines.push(`Patches ${short(seg)} mm long on the walls and ${CELL_TOP_MM} mm squares on `
                            + 'flat tops, each one filament.');
                    }
                }
                // Two skins: the parts in one line where the single backing's would be
                // (there is no single backing, so that line would say "No backing").
                const skins = logic.skinsLine(r.skins);
                if (skins) {
                    const at = out.lines.indexOf(logic.backingLine(r.backing, asked));
                    if (at >= 0) out.lines.splice(at, 1, skins);
                    else out.lines.push(skins);
                }
                const mixes = Array.isArray(r.mixes) ? r.mixes.length : 0;
                if (!bands) {
                    const at = out.lines.findIndex(l => l.startsWith('Filaments: ')) + 1;
                    out.lines.splice(at, 0, mixes
                        ? (prusa
                            ? `${plural(mixes, 'mixed colour')}, each a mixed extruder: PrusaSlicer lists ${mixes === 1 ? 'it' : 'them'} after the extruders.`
                            : `${plural(mixes, 'mixed colour')}, each a mixed filament: Bambu Studio lists ${mixes === 1 ? 'it' : 'them'} after the filaments.`)
                        : 'No colour needed mixing: each prints in one filament.');
                }
                return { ...out, title: 'Full-colour 3MF saved',
                    stepsLabel: bands ? 'Before you print, in your slicer:'
                        : (prusa ? 'To print it, in PrusaSlicer:' : 'To print it, in Bambu Studio:') };
            }
            const lines = [];
            const fil = logic.filamentList(r.filaments);
            const layer = num(r.layer_mm), first = num(r.first_layer_mm);
            // What did not go as asked (engine `notes`), unless the backing line says it already.
            const why = r.backing && typeof r.backing === 'object' ? sentence(r.backing.why) : '';
            const notes = (Array.isArray(r.notes) ? r.notes : [])
                .filter(n => typeof n === 'string' && n.trim()).map(sentence).filter(n => n !== why);
            if (kind === 'card') {
                const tiles = Math.max(0, Math.round(num(r.tiles) || 0));
                const rows = Math.max(0, Math.round(num(r.rows) || 0)), cols = Math.max(0, Math.round(num(r.cols) || 0));
                const size = Array.isArray(r.size_mm) ? r.size_mm.map(num).filter(v => v != null) : [num(r.size_mm)].filter(v => v != null);
                const across = size.length >= 2 ? ` · ${short(size[0])} × ${short(size[1])} mm` : (size.length ? ` · ${short(size[0])} mm across` : '');
                if (tiles) lines.push(`${plural(tiles, 'tile')}, one for each mix${rows && cols ? `, in ${plural(rows, 'row')} of ${cols}` : ''}${across}.`);
                if (r.legend) {
                    lines.push(`The legend is beside it: ${baseName(r.legend)}. Open it in your browser to see which `
                        + 'tile is which mix, and note what each one really looks like.');
                }
                if (fil) lines.push(`Filaments: ${fil}.`);
                if (r.backing !== undefined) lines.push(logic.backingLine(r.backing, asked));
                lines.push(...notes);
            } else {
                if (fil) lines.push(`Filaments: ${fil}.`);
                lines.push(logic.backingLine(r.backing, asked));
                lines.push(...notes);
                const before = num(r.faces_before), after = num(r.faces_after);
                const layers = Math.max(0, Math.round(num(r.layers) || 0));
                const mixed = Math.max(0, Math.round(num(r.mixed_colours) || 0));
                const cut = [];
                if (layer) cut.push(`${layer} mm layers${first ? `, first layer ${first} mm` : ''}`);
                if (layers) cut.push(`${plural(layers, 'layer')} in all`);
                if (before != null && after != null) {
                    const what = mixed ? `${plural(mixed, 'mixed colour')} cut into bands` : 'nothing needed cutting';
                    lines.push(`${capital(cut.join(', '))}${cut.length ? ': ' : ''}${what}, `
                        + `${thousands(before)} triangles became ${thousands(after)}.`);
                } else if (cut.length) {
                    lines.push(`${capital(cut.join(', '))}.`);
                }
                // No readme: it could not be written, and a note says so.
                const readme = r.readme || '';
                if (readme) lines.push(`These steps are saved beside it too, in ${baseName(readme)}.`);
            }
            const steps = (Array.isArray(r.slicer_steps) ? r.slicer_steps : [])
                .filter(s => typeof s === 'string' && s.trim()).map(s => s.trim());
            return {
                title: kind === 'card' ? 'Calibration card saved' : 'Mixed 3MF saved',
                file: baseName(r.path),
                path: String(r.path || ''),
                lines,
                steps,
                stepsLabel: kind === 'card' ? 'Before you print the card, in your slicer:' : 'Before you print, in your slicer:',
            };
        },

        /* Whether the result or the error of a save shows on the tab on screen: a mixed
           3MF is of one tab's model (`tab`), the calibration card ('') of none. */
        exportBelongs(tab, tabNow) {
            return !tab || String(tab) === String(tabNow || '');
        },

        /* Which saved result the box shows on the tab on screen. Every tab keeps the
           result of its own last mixed 3MF, and the calibration card ('') is of no
           model: `results` is {tab: result}, each with `at`, a number that grows with
           every save. The tab's own or the card's, whichever was saved last; another
           tab's waits for its own tab. */
        exportShown(results, tabNow) {
            const all = results && typeof results === 'object' ? results : {};
            const own = tabNow ? all[String(tabNow)] : null;
            const card = all[''];
            if (own && card) return (num(own.at) || 0) >= (num(card.at) || 0) ? own : card;
            return own || card || null;
        },

        /* A failed save in words: the engine's own sentence when it gave one (it already
           says what to do); otherwise what failed, and the Console for the details. */
        exportError(res, kind) {
            const said = String((res && res.error) || '').trim();
            if (said) return said;
            const why = res && res.thrown ? ` (${res.thrown})` : '';
            const what = kind === 'card' ? 'The calibration card' : (kind === 'full' ? 'The full-colour 3MF' : 'The mixed 3MF');
            return `${what} could not be saved${why}. Try again. If it keeps happening, the Console has the details.`;
        },

        /* ---------------------------------------------------------- the viewport */

        /* The view to draw: Asked (the model's colours) unless Full colour is chosen with
           a Full colour paint on the model (`on`), the card can be seen, the model is
           painted and the answer is about the colours on screen. */
        effectiveView(view, { on, open, painted, fresh } = {}) {
            if (!on || !open || !painted || !fresh) return 'asked';
            return VIEWS.includes(view) ? view : 'asked';
        },

        /* The palette the viewport draws for a view: the model's own filament colours
           (Asked), each one's mixed colour (Ideal, and Printed, where it is the colour
           the stripes blend into from far away), or the out-of-reach ones in `warn` and
           the rest faded toward `dim` (Out of reach). Only colours change; the paint
           itself is never touched. `cycle`: the mixes print as layer bands, whose
           colour (the engine's `cycle_hex`, when it sends one) can differ a little from
           sublayers'. */
        viewPalette(palette, mix, view, { warn = '#e5534b', dim = '#8a9099', fade = 0.7, cycle = false } = {}) {
            const list = Array.isArray(palette) ? palette : [];
            if (view !== 'ideal' && view !== 'printed' && view !== 'reach') return list;
            const bySlot = new Map(((mix && mix.colours) || []).map((c, i) => [Number(c.slot != null ? c.slot : i + 1), c]));
            return list.map(e => {
                const m = bySlot.get(Number(e.slot));
                if (!m || !HEX.test(String(m.hex || ''))) return e;
                if (view === 'ideal' || view === 'printed') {
                    return { ...e, hex: lower(cycle && HEX.test(String(m.cycle_hex || '')) ? m.cycle_hex : m.hex) };
                }
                return { ...e, hex: m.out_of_gamut ? lower(warn) : logic.blend(m.hex, dim, fade) };
            });
        },

        /* `a` moved `amount` (0..1) of the way to `b`, as a hex colour. */
        blend(a, b, amount) {
            const rgb = h => [1, 3, 5].map(i => parseInt(String(h).slice(i, i + 2), 16));
            if (!HEX.test(String(a || '')) || !HEX.test(String(b || ''))) return HEX.test(String(a || '')) ? lower(a) : '#808080';
            const t = Math.min(1, Math.max(0, Number(amount) || 0));
            const x = rgb(a), y = rgb(b);
            return '#' + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, '0')).join('');
        },

        /* The line under the view switch, saying what the model now shows. `opts`:
           {calibrated} when the predictions come from the person's own card, and for
           Printed {distance_mm, layer_mm, first_layer_mm}. */
        viewHint(view, outCount, opts = {}) {
            if (view === 'ideal') {
                return opts.calibrated
                    ? 'The model shows what each colour would really print as when mixed from these filaments '
                        + '(predicted from your own calibration card).'
                    : 'The model shows what each colour would really print as when mixed from these filaments '
                        + '(predicted from measured prints; your spools may differ a little).';
            }
            if (view === 'printed') return logic.printedHint(opts);
            if (view === 'reach') {
                return outCount
                    ? `Red marks the ${plural(outCount, 'colour')} these filaments can't mix; the rest are greyed out.`
                    : 'Every colour can be mixed from these filaments, so nothing is marked.';
            }
            return 'The model shows its own colours: the ones each mix aims for.';
        },

        /* ---------------------------------------------------------- the Layers view */
        /* Each mixed colour drawn as it prints (key 'printed'). Three ways, by the export
           method (printedMode):
           - 'dither' (dithered patches, engine/cmyk/dither.py): cells of one filament
             each, a layer tall and segment_mm long on walls, top_mm squares on tops,
             the filament picked by the cell's dither number (ditherInkAt).
           - 'cycle' (layer bands, engine/cmyk/bands.py, and Bambu with sublayers off):
             one filament a layer, the band at height z is pattern[k % len], k the layer z
             is in at the layer heights chosen under Export full colour.
           - 'sublayers' (Bambu Studio mixed filaments, Mixed colour sublayer on): the
             first layer is never split and prints the first filament of the pattern; from
             the second layer up each layer is split into the recipe's shares, the lowest
             tool number at the bottom and the highest on top.
           From far enough away the stripes blend into the mix's predicted colour (the
           Printed colours view), which the viewer draws underneath. */

        /* Per filament slot, what the viewer draws, in `mode` ('cycle', the default,
           'sublayers' or 'dither'):
           - dither: {slot, mode: 'dither', pattern: [hex, ...]}, the layer cycle with each
             filament's layers together (ditherGrouped), so each owns a stretch of the
             dither number as long as its share.
           - cycle: {slot, pattern: [hex, ...]}, one colour a layer. `colours[i].pattern`
             holds ink indices in layer order (engine 2.4.13); an older engine's answer has
             only `parts` ([[ink, layers], ...]), which give the same repeat.
           - sublayers: {slot, mode: 'sublayers', pattern: [hex, ...] bottom to top,
             fractions: [share, ...] summing to 1, first: hex}. From `colours[i].sublayers`
             ([[ink, fraction], ...] in tool order), else from `parts` in ink order (the
             inks are listed in tool order); `first` from pattern[0], else the bottom one.
           Each colour is the ink's `printed_hex` (its measured colour when a calibration
           applies), else the colour as entered. A mix of one colour is that colour, as a
           cycle of one; a colour with nothing usable is left out, and shows its predicted
           colour. */
        printedBands(mix, mode = 'cycle') {
            const inks = mix && Array.isArray(mix.inks) ? mix.inks : [];
            const inkHex = j => {
                const ink = Number.isInteger(j) && j >= 0 ? inks[j] : null;
                if (!ink) return null;
                const h = HEX.test(String(ink.printed_hex || '')) ? ink.printed_hex : ink.hex;
                return HEX.test(String(h || '')) ? lower(h) : null;
            };
            const repeat = c => {
                if (Array.isArray(c.pattern) && c.pattern.length) return c.pattern.map(Number);
                if (!Array.isArray(c.parts)) return [];
                const out = [];
                for (const part of c.parts) {
                    const n = Array.isArray(part) ? Math.round(Number(part[1])) : NaN;
                    if (!(n >= 1) || n > MAX_BANDS) return [];
                    for (let k = 0; k < n; k++) out.push(Number(part[0]));
                }
                return out;
            };
            // [[ink, share], ...] bottom to top, shares summing to 1; [] when unusable.
            const split = c => {
                const pair = p => (Array.isArray(p) ? [Number(p[0]), Number(p[1])]
                    : (p && typeof p === 'object' ? [Number(p.ink), Number(p.fraction != null ? p.fraction : p.share)] : [NaN, NaN]));
                const given = Array.isArray(c.sublayers) && c.sublayers.length;
                const list = (given ? c.sublayers : (Array.isArray(c.parts) ? c.parts : [])).map(pair);
                if (!list.length || list.some(([i, f]) => !Number.isInteger(i) || !(f > 0))) return [];
                if (!given) list.sort((a, b) => a[0] - b[0]);
                const total = list.reduce((s, p) => s + p[1], 0);
                return list.map(([i, f]) => [i, f / total]);
            };
            const sublayers = mode === 'sublayers';
            const out = [];
            ((mix && Array.isArray(mix.colours)) ? mix.colours : []).forEach((c, i) => {
                if (!c || typeof c !== 'object') return;
                const slot = Number(c.slot != null ? c.slot : i + 1);
                if (!Number.isInteger(slot) || slot < 0 || slot > 255) return;
                if (mode === 'dither') {
                    const ids = repeat(c);
                    if (!ids.length || ids.length > MAX_BANDS) return;
                    const pattern = logic.ditherGrouped(ids).map(inkHex);
                    if (pattern.some(h => !h)) return;
                    out.push(pattern.every(h => h === pattern[0]) ? { slot, pattern: [pattern[0]] }
                        : { slot, mode: 'dither', pattern });
                    return;
                }
                if (sublayers) {
                    const parts = split(c);
                    if (!parts.length || parts.length > MAX_BANDS) return;
                    const pattern = parts.map(([j]) => inkHex(j));
                    if (pattern.some(h => !h)) return;
                    if (pattern.every(h => h === pattern[0])) { out.push({ slot, pattern: [pattern[0]] }); return; }
                    const ids = repeat(c);
                    const first = (ids.length && inkHex(ids[0])) || pattern[0];
                    out.push({ slot, mode: 'sublayers', pattern, fractions: parts.map(([, f]) => f), first });
                    return;
                }
                const ids = repeat(c);
                if (!ids.length || ids.length > MAX_BANDS) return;
                const pattern = ids.map(inkHex);
                if (pattern.some(h => !h)) return;
                out.push({ slot, pattern: pattern.every(h => h === pattern[0]) ? [pattern[0]] : pattern });
            });
            return out;
        },

        /* What the shader needs to know of a band besides its colours, as viewer.js
           writes it in texel 0: {len, sublayers, period, thinnest}. `period` is one
           repeat in layers (a cycle: its length; sublayers: one layer), `thinnest` the
           thinnest stripe in layers (a cycle: 1; sublayers: the smallest share). */
        printedShape(band) {
            const b = band && typeof band === 'object' ? band : {};
            const len = Array.isArray(b.pattern) ? b.pattern.length : 0;
            // Dithered: the cells' sizes are the shader's uniforms, not the band's.
            if (b.mode === 'dither' && len > 1) return { len, sublayers: false, dither: true, period: 1, thinnest: 1 };
            if (b.mode === 'sublayers' && len > 1) {
                const f = (Array.isArray(b.fractions) ? b.fractions : []).map(Number).filter(v => v > 0);
                return { len, sublayers: true, period: 1, thinnest: f.length ? Math.min(...f) : 1 / len };
            }
            return { len, sublayers: false, period: len, thinnest: 1 };
        },

        /* ---- dithered patches (engine/cmyk/dither.py), the viewer's shader the same */

        /* The dither number of cell (ix, iy) in layer k, in [0, 1): a wall's runs along
           it (ix + iy, or ix - iy where `opposed`) and up it; a top's (or shallow
           slope's) across x and y, moved on each layer. As dither.threshold. */
        ditherThreshold(ix, iy, k, top, opposed = false) {
            const [a, b] = DITHER_STEPS;
            const along = opposed ? ix - iy : ix + iy;
            const v = top ? 0.5 + ix * a + iy * b + k * TOP_LAYER_STEP : 0.5 + along * a + k * b;
            return v - Math.floor(v);
        },

        /* Whether a wall runs x against y (x up while y goes down), from its normal's x
           and y (Z up): then it is counted along ix - iy. As dither.opposed. */
        ditherOpposed(nx, ny) {
            const x = Number(nx) || 0, y = Number(ny) || 0;
            return x * y > DITHER_OPPOSED * (x * x + y * y);
        },

        /* A layer cycle with each filament's layers together, in the order they first
           come: [1, 3, 1, 1, 1, 3, 1, 1, 3, 1] -> seven 1s then three 3s. As dither.grouped. */
        ditherGrouped(pattern) {
            const list = Array.isArray(pattern) ? [...pattern] : [];
            const first = new Map();
            list.forEach((v, i) => { if (!first.has(v)) first.set(v, i); });
            return list.map((v, i) => [first.get(v), i, v]).sort((p, q) => p[0] - q[0] || p[1] - q[1]).map(p => p[2]);
        },

        /* Whether a face counts as a top (or a shallow slope) by its unit normal's up part. */
        ditherIsTop(normalUp) {
            return Math.abs(Number(normalUp) || 0) >= TOP_NZ;
        },

        /* The colour of a dithered band at a point: `x`, `y` mm from the model's lowest
           corner (as the 3MF has it, Z up), `z` mm above the bed, `top` whether its face
           is a top, `opposed` whether its wall runs x against y (ditherOpposed). As
           dither.dither picks a cell's filament from its centre. */
        ditherInkAt(band, { x = 0, y = 0, z = 0, top = false, opposed = false, layer_mm, first_layer_mm,
            segment_mm = EXPORT_DEFAULTS.segment_mm, top_mm = CELL_TOP_MM } = {}) {
            const b = band && typeof band === 'object' ? band : {};
            const list = Array.isArray(b.pattern) ? b.pattern : [];
            if (!list.length) return null;
            if (list.length < 2) return list[0];
            const cell = top ? Number(top_mm) : Number(segment_mm);
            const ix = Math.floor(Number(x) / cell + 1e-9), iy = Math.floor(Number(y) / cell + 1e-9);
            const k = Math.floor(logic.layerCoord(z, layer_mm, first_layer_mm) + 1e-9);
            const t = logic.ditherThreshold(ix, iy, k, !!top, !!opposed);
            return list[Math.min(Math.floor(t * list.length), list.length - 1)];
        },

        /* The share of the patches over the predicted colour (viewer.js): seen while a
           pair of cells (`cell_mm` each) spans more than about a tenth of a degree, and
           drawn while a cell is a few pixels across (`cells_per_pixel`, the larger of
           the cells and the layers that fall on one pixel). */
        ditherWeight({ len, cell_mm, distance_mm, cells_per_pixel = 0 } = {}) {
            if (!(Number(len) > 1)) return 1;
            const cpd = Number(distance_mm) * (Math.PI / 180) / (2 * Number(cell_mm));
            const see = 1 - smoothstep(SEE_CPD, GONE_CPD, cpd);
            return see * logic.printedSharp(cells_per_pixel);
        },

        /* Millimetres in one unit of the model ('mm', 'cm', 'm', 'in'); 1 for anything else. */
        mmPerUnit(unit) {
            return UNIT_MM[unit] || 1;
        },

        /* The layer coordinate of a height (mm above the bed): 0 to 1 through the first
           layer, then one more for every layer_mm. Its whole part is the layer, its
           fraction how far up that layer. As viewer.js printedU. */
        layerCoord(zMm, layerMm, firstMm) {
            const z = Math.max(0, Number(zMm) || 0);
            const layer = Number(layerMm), first = Number(firstMm) > 0 ? Number(firstMm) : layer;
            if (!(layer > 0)) return 0;
            return z < first ? z / first : 1 + (z - first) / layer;
        },

        /* The layer a height (mm above the bed) is in: 0 under the first layer's top,
           then one more for every layer_mm. As engine filament_changes.layer_coordinate. */
        layerAt(zMm, layerMm, firstMm) {
            const z = Math.max(0, Number(zMm) || 0);
            const layer = Number(layerMm), first = Number(firstMm) > 0 ? Number(firstMm) : layer;
            if (!(layer > 0)) return 0;
            return z < first ? 0 : 1 + Math.floor((z - first) / layer);
        },

        /* The band colour at a height: pattern[k % len]. */
        bandAt(pattern, zMm, layerMm, firstMm) {
            const list = Array.isArray(pattern) ? pattern : [];
            if (!list.length) return null;
            return list[logic.layerAt(zMm, layerMm, firstMm) % list.length];
        },

        /* Which sublayer a point `f` (0..1) up a layer is in: the first whose top (the
           shares added up from the bottom) is above it; the top one at the very top. */
        sublayerAt(fractions, f) {
            const list = Array.isArray(fractions) ? fractions.map(Number) : [];
            if (!list.length) return -1;
            let top = 0;
            for (let i = 0; i < list.length; i++) {
                top += list[i];
                if (Number(f) < top) return i;
            }
            return list.length - 1;
        },

        /* How much of each layer's span a slope shows as the step on top of it (up > 0)
           or under it (up < 0), from the up part of the face's unit normal. A slope
           printed in layers is a stair: viewed square on, the sides of the layers take
           cos^2 and the steps sin^2 of its tilt from upright, which is up^2. A wall: 0;
           a flat top or underside: 1. As viewer.js printedTread. */
        printedTread(up) {
            const u = Number(up) || 0;
            return Math.min(1, u * u);
        },

        /* The colour at a height, as the shader picks it (viewer.js PRINTED_FRAGMENT,
           with a pixel too small to average over): a cycle's pattern[k % len] (a step of
           a cycle is its layer's own filament); sublayers: `first` on the first layer,
           then the sublayer the height is in. On a slope (`up`, the up part of the
           face's unit normal) the step on top of each layer shows the last sublayer,
           the one printed on top, and the underside of a down-facing one the first;
           the sides of the sublayers share what is left of the layer, in order. A face
           facing up exactly on a layer boundary is the layer under it (its top), one
           facing down the layer over it. */
        printedInkAt(band, zMm, layerMm, firstMm, up = 0) {
            const b = band && typeof band === 'object' ? band : {};
            const list = Array.isArray(b.pattern) ? b.pattern : [];
            if (!list.length) return null;
            let u = logic.layerCoord(zMm, layerMm, firstMm);
            if (Number(up) > 0 && u > 0 && u === Math.floor(u)) u -= 1e-9;
            const k = Math.floor(u);
            if (b.mode !== 'sublayers' || list.length < 2) return list[k % list.length];
            if (k === 0) return b.first || list[0];
            const f = u - k;
            const t = logic.printedTread(up);
            const o = Number(up) < 0 ? t : 0, s = 1 - t;
            let top = 0;
            const fr = Array.isArray(b.fractions) ? b.fractions.map(Number) : [];
            for (let i = 0; i < list.length - 1; i++) {
                top += fr[i] || 0;
                if (f < o + s * top) return list[i];
            }
            return list[list.length - 1];
        },

        /* How many repeats of a mix (`len` layers of `layerMm`) fit in one degree of
           sight from `distanceMm` away; on a slope (`up`) the repeat runs longer along
           the surface, by 1 / cos of its tilt. 0 for no distance (as you zoom). */
        cyclesPerDegree(len, layerMm, distanceMm, up = 0) {
            const period = Number(len) * Number(layerMm);
            if (!(period > 0)) return Infinity;
            const cos = Math.sqrt(Math.max(1 - logic.printedTread(up), 0.0025));
            return Math.max(0, Number(distanceMm) || 0) * (Math.PI / 180) * cos / period;
        },

        /* How plainly the stripes show from that far, 1 (plain) to 0 (blended). With no
           distance (as you zoom) the eye is not the limit: 1. */
        printedSee(len, layerMm, distanceMm, up = 0) {
            return 1 - smoothstep(SEE_CPD, GONE_CPD, logic.cyclesPerDegree(len, layerMm, distanceMm, up));
        },

        /* How much of the stripes the screen draws, from how many repeats fall on one
           pixel: 1 while a repeat is a few pixels tall (each pixel averages what it
           covers), 0 once it is under a pixel or so (the predicted colour). */
        printedSharp(repeatsPerPixel) {
            return 1 - smoothstep(AA_FROM, AA_TO, Math.abs(Number(repeatsPerPixel) || 0));
        },

        /* The share of the stripes over the predicted colour, as the shader works it out
           (viewer.js PRINTED_FRAGMENT): a mix of one colour is always that colour.
           `period` (layers in one repeat, default `len`) is printedShape's;
           layers_per_pixel is fwidth of the layer coordinate; distance_mm 0 is as you
           zoom; `up` the face's slope (printedTread). */
        printedWeight({ len, layer_mm, distance_mm = 0, layers_per_pixel = 0, period, up = 0 } = {}) {
            if (!(Number(len) > 1)) return 1;
            const p = Number(period) > 0 ? Number(period) : Number(len);
            return logic.printedSee(p, layer_mm, distance_mm, up) * logic.printedSharp(Number(layers_per_pixel) / p);
        },

        /* The colour a mix fades into far off, as the shader blends it: the sides of the
           layers read as the predicted colour, the steps of a slope stay the filament
           on top (or underneath), so a flat top is that filament however far away.
           Hex in, hex out (blended in linear light). */
        printedFar(band, predictedHex, up = 0) {
            const b = band && typeof band === 'object' ? band : {};
            const list = Array.isArray(b.pattern) ? b.pattern : [];
            if (b.mode !== 'sublayers' || list.length < 2 || !HEX.test(String(predictedHex || ''))) return lower(predictedHex);
            const cap = Number(up) < 0 ? list[0] : list[list.length - 1];
            const t = logic.printedTread(up);
            const lin = h => [1, 3, 5].map(i => {
                const c = parseInt(String(h).slice(i, i + 2), 16) / 255;
                return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
            });
            const a = lin(predictedHex), c = lin(cap);
            return toHex(a.map((v, i) => {
                const x = v + (c[i] - v) * t;
                return (x <= 0.0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - 0.055) * 255;
            }));
        },

        /* What share of the mixed area lies on faces flatter than Bambu's 40 degrees from
           upright, in words for the hint ('' when it is little, or the patches way,
           which has its own squares for tops). `share` 0..1 (viewer.printedSlopes). */
        slopeHint(share, mode = 'cycle') {
            const v = Number(share);
            if (!(v >= MIX_SLOPE_SAY) || mode === 'dither') return '';
            const p = Math.max(5, Math.round(v * 20) * 5);
            const what = mode === 'sublayers'
                ? 'the filament printed last in each layer (or first, underneath)'
                : 'rings of one filament, layer by layer';
            return `About ${Math.min(p, 100)}% of the mixed colour is on tops, undersides or slopes more than 40° from `
                + `upright. There the print shows ${what}, not the mix, as the model does here. Stand the model so `
                + 'those faces are more upright, or give them a filament of their own.';
        },

        /* The slider's stops: [{mm, label}], "As you zoom" (0) first, then nearest first. */
        distanceSteps() {
            return DISTANCES.map(d => ({ ...d }));
        },

        /* A remembered distance made safe: 0 (as you zoom), else the nearest stop (in log
           terms); anything else as you zoom. */
        cleanDistance(mm) {
            const v = Number(mm);
            if (!(v > 0) || !Number.isFinite(v)) return DEFAULT_DISTANCE_MM;
            return DISTANCES[logic.distanceIndex(v)].mm;
        },

        /* Which stop a distance is: 0 for as you zoom, else the nearest. */
        distanceIndex(mm) {
            const n = Number(mm);
            if (!(n > 0) || !Number.isFinite(n)) return 0;
            const v = Math.log(n);
            let best = 1;
            DISTANCES.forEach((d, i) => {
                if (d.mm > 0 && Math.abs(Math.log(d.mm) - v) < Math.abs(Math.log(DISTANCES[best].mm) - v)) best = i;
            });
            return best;
        },

        /* A distance as it is said: 600 → "60 cm", 1600 → "1.6 m", 4000 → "4 m"; '' as you zoom. */
        distanceShort(mm) {
            const v = logic.cleanDistance(mm);
            if (!v) return '';
            return v < 1000 ? `${Math.round(v / 10)} cm` : `${short(v / 1000)} m`;
        },

        /* The slider's words: "Arm's length, 60 cm", or "As you zoom". */
        distanceText(mm) {
            const v = logic.cleanDistance(mm);
            const label = DISTANCES[logic.distanceIndex(v)].label;
            return v ? `${label}, ${logic.distanceShort(v)}` : label;
        },

        /* The hint under the switch while Layers is chosen. `mode` is printedMode's:
           'sublayers' (Bambu Studio mixed filaments), 'cycle' (layer bands) or 'dither'.
           `exportShown` false (Export full colour is hidden, e.g. a resin printer
           chosen): the heights are said without pointing at a block that is not there.
           `slope_share` (viewer.printedSlopes) adds slopeHint's warning. */
        printedHint({ distance_mm, layer_mm, first_layer_mm, segment_mm, exportShown = true, mode = 'cycle', method,
            slope_share } = {}) {
            const d = logic.cleanDistance(distance_mm);
            const s = logic.cleanExport({ layer_mm, first_layer_mm, segment_mm });
            const how = mode === 'sublayers'
                ? ' Each layer is split into thin sublayers of its filaments, as Bambu Studio prints mixed colours with '
                    + '"Mixed color sublayer" turned on, the higher tool on top; the first layer is one filament.'
                : (mode === 'dither'
                    ? ` Each mix is small patches of its filaments, as the dithered patches print: ${s.segment_mm} mm `
                        + `long on the walls, ${CELL_TOP_MM} mm squares on flat tops.`
                    : (method === 'prusa'
                        ? ' Each layer is one filament, in turn, as PrusaSlicer\'s ColorMix prints a mix (it picks its own '
                            + 'short repeat close to the shares).'
                        : ' Each layer is one filament, in turn, as the layer bands print.'));
            let seen;
            if (!d) {
                seen = 'The model shows each mix as it really prints. Zoom in to see its layers; zoom out and they '
                    + 'blend into the mixed colour. Choose a distance on the slider to see what your eye would make of '
                    + 'them from there.';
            } else {
                const label = DISTANCES[logic.distanceIndex(d)].label;
                seen = `The model shows the layers of each mix as they print, seen from ${logic.distanceShort(d)} away `
                    + `(${label.charAt(0).toLowerCase()}${label.slice(1)}), however far you zoom. Move the slider to see `
                    + 'when the stripes blend.';
            }
            const slope = logic.slopeHint(slope_share, mode);
            return `${seen}${how} Drawn at ${s.layer_mm} mm layers, first layer ${s.first_layer_mm} mm`
                + (exportShown ? ', as chosen under Export full colour.' : '.') + (slope ? ` ${slope}` : '');
        },

        /* What viewer.showPrinted is handed for an answer: the bands in `mode` ('cycle',
           'sublayers' or 'dither'), the heights in mm, the patch sizes, the model's unit,
           the distance (0: as you zoom), the fade constants and the layer line (the
           shader's uniforms). */
        printedOptions({ mix, unit = 'mm', layer_mm, first_layer_mm, segment_mm, distance_mm, mode = 'cycle' } = {}) {
            const s = logic.cleanExport({ layer_mm, first_layer_mm, segment_mm });
            return {
                bands: logic.printedBands(mix, PRINTED_MODES.includes(mode) ? mode : 'cycle'),
                layer_mm: s.layer_mm,
                first_layer_mm: s.first_layer_mm,
                segment_mm: s.segment_mm,
                top_mm: CELL_TOP_MM,
                top_nz: TOP_NZ,
                mm_per_unit: logic.mmPerUnit(unit),
                distance_mm: logic.cleanDistance(distance_mm),
                see_cpd: SEE_CPD, gone_cpd: GONE_CPD, aa_from: AA_FROM, aa_to: AA_TO,
                groove: PRINTED_GROOVE,
            };
        },
        /* ---------------------------------------------------------- calibrating */
        /* The card's tiles are measured (typed, picked or pasted), the engine fits the
           mixing model to them, and "Use this calibration" keeps it for this printer and
           these filaments. The engine is the authority on every rule; these say it first. */

        /* An ISO date ("2026-12-08", or with a time) as "8 Dec 2026"; '' when it is not one. */
        dateText(iso) {
            const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
            if (!m || Number(m[2]) < 1 || Number(m[2]) > 12) return '';
            return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
        },

        /* The status line from the engine's `calibration`: {tone, text, forget}. `forget`
           says whether "Stop using it" is offered (a calibration is kept). */
        calibrationLine(cal, { layer_mm } = {}) {
            const c = cal && typeof cal === 'object' ? cal : null;
            if (!c || !c.kept) {
                return { tone: '', forget: false,
                    text: 'Predictions use the published mixing model. Print the calibration card, measure its tiles, '
                        + 'then calibrate here to match your printer.' };
            }
            if (!c.applies) {
                return { tone: 'near', forget: true,
                    text: sentence(c.why) || 'Your calibration is for other filaments. Load those again, or make and '
                        + 'measure a new card.' };
            }
            const when = logic.dateText(c.fitted);
            const after = num(c.after_median), before = num(c.before_median), check = num(c.check_median);
            let text = `Calibrated to your card${when ? ` on ${when}` : ''}`;
            if (after != null) {
                text += `: predictions are now ΔE ${de(after)} off on average`;
                const was = [];
                if (before != null) was.push(`were ${de(before)}`);
                if (check != null) was.push(`ΔE ${de(check)} on tiles it was not fitted to`);
                text += was.length ? ` (${was.join('; ')}).` : '.';
            } else {
                text += '.';
            }
            // The card's layer height, beside the export's when they differ: the fit is of
            // stripes that thick, and the engine does not refuse another height.
            const card = num(c.layer_mm), now = num(layer_mm);
            if (card != null && now != null && Math.abs(card - now) > 1e-6) {
                text += ` Your card was printed at ${Math.round(card * 1000) / 1000} mm layers and Export full colour is set to `
                    + `${now} mm, so the mixes may come out a little differently. Set ${Math.round(card * 1000) / 1000} mm `
                    + 'to match the card.';
                return { tone: 'near', forget: true, text };
            }
            return { tone: 'good', forget: true, text };
        },

        /* A hex colour as typed in a tile's box: '#aabbcc', or null when it is not one. */
        hexInput(value) {
            return hexOf(value);
        },

        /* Pasted measurements, read for the preview with the engine's rules
           (engine/cmyk/calibrate.py parse_measured, whose word is final). One tile a
           line: "A1 #aabbcc", "A1,#aabbcc", "A1;aabbcc", "A1 lab 52.1 -30.2 10.0" (CIE
           L*a*b*, D65) or "A1 rgb 12 200 34"; spaces, commas, semicolons, colons and = all
           separate. Blank lines, lines starting "# " and one header line first (no colour
           in it) are skipped. `positions` are the card's tiles. Returns {values: {POS:
           hex}, exact: {POS: 'lab ...'}, read, errors: [sentence]}: `exact` keeps a
           measured L*a*b* or RGB reading as written, so the fit gets it unrounded. */
        parseMeasured(text, positions) {
            const known = new Set((Array.isArray(positions) ? positions : []).map(p => String(p).toUpperCase()));
            const values = {};
            const exact = {};
            const lineOf = {};
            const errors = [];
            let read = 0, headerAllowed = true;
            String(text == null ? '' : text).split(/\r\n|\r|\n/).forEach((raw, i) => {
                const line = raw.trim();
                if (!line || line === '#' || line.startsWith('# ')) return;
                const where = `Line ${i + 1}`;
                const shown = shownLine(line);
                const fields = line.split(/[\s,;:=]+/).filter(Boolean);
                const pos = String(fields[0] || '').toUpperCase();
                if (!POSITION.test(pos)) {
                    // One header line ("Tile, Colour") may come first: no tile and no colour.
                    if (headerAllowed && !fields.some(f => HEX6.test(f))) { headerAllowed = false; return; }
                    errors.push(`${where} (${shown}) does not start with a tile position such as A1. `
                        + 'Write each tile as A1 #RRGGBB, one a line, then try again.');
                    return;
                }
                headerAllowed = false;
                const rest = fields.slice(1);
                const kind = String(rest[0] || '').toLowerCase();
                const lab = LAB_WORDS.includes(kind), rgb = RGB_WORDS.includes(kind);
                let hex = null;
                if (lab || rgb) {
                    const n = rest.slice(1).map(Number);
                    const ok = rest.length === 4 && n.every(Number.isFinite);
                    if (lab && ok && n[0] >= 0 && n[0] <= 100 && Math.abs(n[1]) <= 150 && Math.abs(n[2]) <= 150) {
                        hex = labToHex(n[0], n[1], n[2]);
                    }
                    if (rgb && ok && n.every(v => v >= 0 && v <= 255)) hex = toHex(n);
                    if (!hex) {
                        errors.push(lab
                            ? `${where} (${shown}) is not a colour. Write it as ${pos} lab 52.1 -30.2 10.0 `
                                + '(lightness from 0 to 100), then try again.'
                            : `${where} (${shown}) is not a colour. Write it as ${pos} rgb 12 200 34 `
                                + '(each from 0 to 255), then try again.');
                        return;
                    }
                } else if (rest.length === 1 && (HEX6.test(rest[0]) || HEX3.test(rest[0]))) {
                    hex = hexOf(rest[0]);
                } else {
                    errors.push(`${where} (${shown}) is not a colour. Write it as #RRGGBB, then try again.`);
                    return;
                }
                if (known.size && !known.has(pos)) {
                    errors.push(`${where} (${shown}) names tile ${pos}, which is not on this card. Check the position `
                        + 'against the card\'s legend, then try again.');
                    return;
                }
                if (lineOf[pos]) {
                    errors.push(`${where} (${shown}) gives tile ${pos} a second time (${lineOf[pos].toLowerCase()} gave it `
                        + 'first). Keep one of them, then try again.');
                    return;
                }
                lineOf[pos] = where;
                values[pos] = hex;
                if (lab || rgb) exact[pos] = `${kind} ${rest.slice(1).join(' ')}`;
                read++;
            });
            return { values, exact, read, errors };
        },

        /* The line under the paste box: what Fill the table would do. */
        pasteNote(parsed) {
            const p = parsed || { read: 0, errors: [] };
            const tiles = Object.keys(p.values || {}).length;
            if (!tiles && !p.errors.length) return '';
            const parts = [];
            if (tiles) parts.push(`${plural(tiles, 'tile')} read.`);
            if (p.errors.length) {
                parts.push(`${plural(p.errors.length, 'line')} could not be read: ${p.errors[0]}`);
                if (p.errors.length > 1) parts.push(`(and ${p.errors.length - 1} more)`);
            }
            return parts.join(' ');
        },

        /* How many tiles are measured: {mixed, pure, total, invalid: [POS]}. `typed` is
           {POS: text as in the box}; a tile with two or more filaments is mixed. */
        measuredCount(tiles, typed) {
            const t = typed && typeof typed === 'object' ? typed : {};
            let mixed = 0, pure = 0;
            const invalid = [];
            for (const tile of Array.isArray(tiles) ? tiles : []) {
                const pos = String(tile && tile.pos || '').toUpperCase();
                const raw = t[pos];
                if (raw == null || String(raw).trim() === '') continue;
                if (!hexOf(raw)) { invalid.push(pos); continue; }
                if (Number(tile.inks) >= 2) mixed++; else pure++;
            }
            return { mixed, pure, total: mixed + pure, invalid };
        },

        /* What is sent as `measured`: {POS: colour} for every tile filled in correctly,
           the reading as pasted when there is one (`exact`: "lab 52.1 -30.2 10.0", which
           the engine keeps unrounded), else '#rrggbb'. */
        measuredToSend(tiles, typed, exact) {
            const t = typed && typeof typed === 'object' ? typed : {};
            const x = exact && typeof exact === 'object' ? exact : {};
            const out = {};
            for (const tile of Array.isArray(tiles) ? tiles : []) {
                const pos = String(tile && tile.pos || '').toUpperCase();
                const hex = hexOf(t[pos]);
                if (hex) out[pos] = typeof x[pos] === 'string' && x[pos].trim() ? x[pos].trim() : hex;
            }
            return out;
        },

        /* The measurements as a key, so a fit is known to be about exactly these. */
        measuredKey(path, measured) {
            const m = measured && typeof measured === 'object' ? measured : {};
            return `${String(path || '')}|${Object.keys(m).sort().map(k => `${k}${m[k]}`).join(',')}`;
        },

        /* Whether Fit can be pressed: {enabled, why, count}. */
        fitState({ tiles, typed, busy = false, canFit = true, minMixed = MIN_MIXED } = {}) {
            const count = logic.measuredCount(tiles, typed);
            const least = Number(minMixed) >= 1 ? Math.round(Number(minMixed)) : MIN_MIXED;
            if (!canFit) {
                return { enabled: false, count, why: 'This copy of Meshwright cannot fit a calibration yet. Close it and run '
                    + 'install.bat again to bring it up to date.' };
            }
            if (count.invalid.length) {
                const bad = count.invalid;
                if (bad.length === 1) {
                    return { enabled: false, count, why: `${bad[0]} is not a colour. Write it as #RRGGBB, or clear it.` };
                }
                const named = bad.length > 3 ? `${bad.slice(0, 3).join(', ')} and ${bad.length - 3} more`
                    : `${bad.slice(0, -1).join(', ')} and ${bad[bad.length - 1]}`;
                return { enabled: false, count, why: `${named} are not colours. Write them as #RRGGBB, or clear them.` };
            }
            if (count.mixed < least) {
                return { enabled: false, count,
                    why: `Measure at least ${least} of the mixed tiles (the ones with two or three filaments); `
                        + `${count.mixed} ${count.mixed === 1 ? 'is' : 'are'} filled in.` };
            }
            return { enabled: !busy, count, why: '' };
        },

        /* The count line under the table. */
        countLine(tiles, typed, minMixed = MIN_MIXED) {
            const list = Array.isArray(tiles) ? tiles : [];
            const c = logic.measuredCount(list, typed);
            const mixedAll = list.filter(t => Number(t && t.inks) >= 2).length;
            const least = Number(minMixed) >= 1 ? Math.round(Number(minMixed)) : MIN_MIXED;
            return `${c.total} of ${plural(list.length, 'tile')} measured: ${c.mixed} of the ${mixedAll} mixed, `
                + `${c.pure} single filament. Fit needs ${least} mixed.`;
        },

        /* The fit's result in words: {tone, lines, verdict}. Medians are the middle
           tile's ΔE ("on average" to a person); the check is on tiles left out of the fit. */
        fitLines(res) {
            const r = res && typeof res === 'object' ? res : {};
            const stat = v => (v && typeof v === 'object' ? v : { median: v });
            const before = stat(r.before), after = stat(r.after);
            const check = num(r.check != null && typeof r.check === 'object' ? r.check.median : r.check);
            // What the check is held against: the card's own predictions on the mixed tiles.
            const mixedBefore = num(r.before_mixed != null && typeof r.before_mixed === 'object'
                ? r.before_mixed.median : r.before_mixed);
            const lines = [];
            if (num(before.median) != null) {
                const extra = [];
                if (num(before.worst) != null) extra.push(`worst ${de(before.worst)}`);
                if (num(before.count) != null) extra.push(plural(Math.round(num(before.count)), 'tile'));
                lines.push(`Before: the card's own predictions were off by ΔE ${de(before.median)} on average`
                    + `${extra.length ? ` (${extra.join(', ')})` : ''}.`);
            }
            if (num(after.median) != null) {
                lines.push(`Fitted: off by ΔE ${de(after.median)} on average`
                    + (num(after.worst) != null ? ` (worst ${de(after.worst)})` : '') + ' on the tiles it was fitted to.');
            }
            if (check != null) {
                lines.push(`On tiles it was not fitted to: ΔE ${de(check)}`
                    + (mixedBefore != null ? `, where the card's own predictions were off by ΔE ${de(mixedBefore)}` : '')
                    + '. This is the fairest guide to the colours you have not measured.');
            }
            for (const ink of Array.isArray(r.inks) ? r.inks : []) {
                if (!ink || !HEX.test(String(ink.printed_hex || '')) || lower(ink.printed_hex) === lower(ink.hex)) continue;
                lines.push(`${logic.inkName(ink)} prints as ${String(ink.printed_hex).toUpperCase()} on its own `
                    + `(entered as ${String(ink.hex || '').toUpperCase()}).`);
            }
            for (const n of Array.isArray(r.notes) ? r.notes : []) {
                if (typeof n === 'string' && n.trim()) lines.push(sentence(n));
            }
            const better = !!r.better;
            const verdict = better
                ? 'The fit brings the predictions closer to how your printer really prints.'
                : 'The fit is no closer than the card\'s own predictions on tiles it was not fitted to, so it is not offered. '
                    + 'Check the measurements (a photo in uneven light can be well off), or fill in more tiles, then fit again.';
            return { tone: better ? 'good' : 'near', lines, verdict };
        },

        /* Per tile, for the foldable list: [{pos, label, predicted, measured, fitted, before, after}]. */
        fitTiles(res) {
            const list = res && Array.isArray(res.per_tile) ? res.per_tile : [];
            const hex = h => (HEX.test(String(h || '')) ? lower(h) : null);
            return list.filter(t => t && typeof t === 'object').map(t => ({
                pos: String(t.pos || ''), label: String(t.label || ''),
                predicted: hex(t.predicted_hex), measured: hex(t.measured_hex), fitted: hex(t.fitted_hex),
                before: num(t.de_before), after: num(t.de_after),
            }));
        },

        /* Whether "Use this calibration" is offered, and if not, why: {show, why}. Only for
           a fit that is better, of these very measurements, of a card whose filaments are
           the ones now mixed, and not kept already. */
        useState({ fit, key, card, busy = false, canSave = true } = {}) {
            if (!fit || !fit.res || fit.key !== key) return { show: false, enabled: false, why: '' };
            if (fit.res.saved) return { show: false, enabled: false, why: '' };
            if (!fit.res.better) return { show: false, enabled: false, why: '' };
            // Whether the card's filaments are the ones mixed now: the card's answer, read
            // again whenever the printer or filaments change, else the fit's own.
            const judge = card && typeof card.matches === 'boolean' ? card : fit.res;
            const off = judge.matches === false ? judge : null;
            if (off) {
                return { show: false, enabled: false,
                    why: sentence(off.why) || 'This card was printed with other filaments, so its calibration cannot be used for these.' };
            }
            if (!canSave) return { show: false, enabled: false, why: '' };
            return { show: true, enabled: !busy, why: '' };
        },

        /* A failed calibration call in words: the engine's own sentence when it gave one. */
        calibrationError(res, what) {
            const said = String((res && res.error) || '').trim();
            if (said) return said;
            const why = res && res.thrown ? ` (${res.thrown})` : '';
            return `${capital(what || 'that')} did not work${why}. Try again. If it keeps happening, the Console has the details.`;
        },

        /* Export file (the Export card's button) and a painted model: whether to ask
           before saving, and what. A Full colour paint is a list of mixes, not of spools:
           a plain 3MF would want one spool per colour, and refuses more than `max` of
           them (engine/service.py export_model_file). `error` is the engine's answer when
           it refused anyway ("This model has 41 colours, more than the 32 filaments…"),
           so the same question is asked whichever way the refusal came.
           Returns {ask: false} or {ask: true, kind: 'full' | 'over', colours, max, title,
           body: [plain-text paragraphs], actions: [{id, label, primary}]}, where id is
           'full' (Export full colour), 'reduce' (Reduce to `max` colours), 'plain' (save
           the plain 3MF anyway) or 'cancel'. */
        exportAsk({ format = '', paint = null, error = '', max = 32 } = {}) {
            const no = { ask: false };
            const said = String(error || '');
            const refused = /more than the (\d+) filaments/i.exec(said);
            if (said && !refused) return no;                    // another failure: shown as it is
            if (!refused && String(format).toLowerCase() !== '3mf') return no;
            const list = paint && typeof paint === 'object' && Array.isArray(paint.palette) ? paint.palette : [];
            const counted = /has (\d+) colours/i.exec(said);
            const top = refused ? Number(refused[1]) || max : max;
            const n = counted ? Number(counted[1]) : list.length;
            // Refused with no paint known here (the panel had not caught up): the engine
            // only refuses a paint that is too big for filaments, which is Full colour's.
            const full = logic.isFull(paint) || (!!refused && !paint);
            if (!(n > 0) || (!full && n <= top)) return no;
            const over = n > top;
            if (!full) {
                return { ask: true, kind: 'over', colours: n, max: top,
                    title: 'Too many colours for a 3MF',
                    body: [`This model is painted with ${n} colours. A 3MF can hold at most ${top} filaments, one spool `
                        + 'each, so it cannot be saved like this.',
                    `Reduce to ${top} colours paints it again with ${top} filaments, under Colour printing. `
                        + 'Then press Export again.'],
                    actions: [{ id: 'reduce', label: `Reduce to ${top} colours`, primary: true },
                        { id: 'cancel', label: 'Cancel' }] };
            }
            const names = (paint && Array.isArray(paint.inks) ? paint.inks : [])
                .map(i => String((i && i.name) || '').trim())
                .filter(Boolean)
                .map(s => (/^[A-Za-z]+$/.test(s) ? s.toLowerCase() : s));
            const inks = names.length >= MIN_INKS
                ? ` (${names.slice(0, -1).join(', ')} and ${names[names.length - 1]})` : '';
            const lead = `This model is painted in full colour: ${plural(n, 'colour')}, each mixed from your filaments${inks}.`;
            const body = over
                ? [lead, `A plain 3MF needs one spool for every colour and holds at most ${top}, so it cannot take all ${n}. `
                    + 'Export full colour saves it so the slicer mixes them.',
                `Reduce to ${top} colours paints it with ${top} single filaments instead, which means ${top} spools.`]
                : [lead, `A plain 3MF would ask for ${plural(n, 'separate spool')}. `
                    + 'Export full colour saves it so the slicer mixes them.'];
            return { ask: true, kind: 'full', colours: n, max: top, title: 'Save the full-colour model?', body,
                actions: [{ id: 'full', label: 'Export full colour', primary: true },
                    over ? { id: 'reduce', label: `Reduce to ${top} colours` } : { id: 'plain', label: 'Save a plain 3MF' },
                    { id: 'cancel', label: 'Cancel' }] };
        },
    };

    window.meshwrightMix = { logic };
})();
