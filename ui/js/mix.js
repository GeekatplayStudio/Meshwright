/*
 * Mixing colours from a few filaments ("Use CMYK" in Colour printing): the rules,
 * kept apart from the page so they can be tested (tests/test_mix_logic.cjs).
 *
 * The engine (engine/cmyk/plan.py, through mix_preview) finds, for each filament
 * colour of a painted model, the recipe of layers that comes closest, the colour that
 * recipe really prints as, and how far that is from the colour asked for (DE2000).
 * Everything a person reads about it is worded here: the badge beside each colour,
 * the recipe in words, the one-line summary. The inks (the filaments loaded for
 * mixing) are checked and remembered here too, and so is which colour the viewport
 * draws each filament in for the Asked, Ideal and Out of reach views.
 *
 * In this release mixing is a preview only: the export still prints each colour as
 * its own filament, and the card says so whenever the switch is on.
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
    const VIEWS = ['asked', 'ideal', 'reach'];

    const HEX = /^#[0-9a-f]{6}$/i;
    const lower = h => String(h || '').toLowerCase();
    const plural = (n, one, many) => `${n} ${Number(n) === 1 ? one : (many || `${one}s`)}`;
    const capital = s => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
    const de = v => (Number.isFinite(Number(v)) ? Number(v).toFixed(1) : '?');
    const pct = share => {
        const p = Number(share || 0) * 100;
        if (p === 0) return '0%';
        if (p > 0 && p < 0.1) return 'under 0.1%';
        return `${p < 10 ? p.toFixed(1) : Math.round(p)}%`;
    };

    const logic = {
        MIN_INKS, MAX_INKS, MATCH_DE, LIMIT_DE, VIEWS,
        DEFAULT_INKS: DEFAULT_INKS.map(i => ({ ...i })),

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

        /* The tooltip of a colour's readout: the recipe, what it prints as, and the badge. */
        describeColour(colour, inks, limit = LIMIT_DE) {
            if (!colour) return '';
            const b = logic.badge(colour.delta_e, colour.out_of_gamut, limit);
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
            const small = `${plural(recipes, 'recipe')} from these ${fil}`
                + (merged ? ` (${merged} more looked the same as another, so ${merged === 1 ? 'it was' : 'they were'} left out).` : '.')
                + ' ΔE is how different two colours look: up to 2.3 hardly anyone can tell, over 6 anyone can.';
            return { tone, line, small };
        },

        /* ---------------------------------------------------------- the viewport */

        /* The view to draw: Asked unless mixing is on, the card can be seen, the model
           is painted and the answer is about the colours on screen. */
        effectiveView(view, { on, open, painted, fresh } = {}) {
            if (!on || !open || !painted || !fresh) return 'asked';
            return VIEWS.includes(view) ? view : 'asked';
        },

        /* The palette the viewport draws for a view: the model's own filament colours
           (Asked), each one's mixed colour (Ideal), or the out-of-reach ones in `warn`
           and the rest faded toward `dim` (Out of reach). Only colours change; the
           paint itself is never touched. */
        viewPalette(palette, mix, view, { warn = '#e5534b', dim = '#8a9099', fade = 0.7 } = {}) {
            const list = Array.isArray(palette) ? palette : [];
            if (view !== 'ideal' && view !== 'reach') return list;
            const bySlot = new Map(((mix && mix.colours) || []).map((c, i) => [Number(c.slot != null ? c.slot : i + 1), c]));
            return list.map(e => {
                const m = bySlot.get(Number(e.slot));
                if (!m || !HEX.test(String(m.hex || ''))) return e;
                if (view === 'ideal') return { ...e, hex: lower(m.hex) };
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

        /* The line under the view switch, saying what the model now shows. */
        viewHint(view, outCount) {
            if (view === 'ideal') {
                return 'The model shows what each colour would really print as when mixed from these filaments '
                    + '(predicted from measured prints; your spools may differ a little).';
            }
            if (view === 'reach') {
                return outCount
                    ? `Red marks the ${plural(outCount, 'colour')} these filaments can't mix; the rest are greyed out.`
                    : 'Every colour can be mixed from these filaments, so nothing is marked.';
            }
            return 'The model shows the colours it is painted with.';
        },
    };

    window.meshwrightMix = { logic };
})();
