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
 * With a filament printer chosen in Print check, the inks are that printer's tools
 * (engine cmyk_tools): each tool is set to Colour, Support, Spare or Off, and the
 * Colour ones are mixed. The tools' words live here too: the roles, the summary
 * line, the checks made before a change is sent, and the stats line (changes a
 * layer, extra minutes, plastic purged).
 *
 * The usual Export still prints each colour as its own filament. "Export the mix"
 * (engine export_mixed) writes a 3MF in which each mixed colour is cut into layer
 * bands, one filament a band, and mixing_card a card of test tiles. Its words live
 * here too: which settings are offered, when the block shows, the result after a
 * save (file, filaments, backing, triangles) and the steps to take in the slicer.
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
    // Export the mix (engine/cmyk/export.py): the layer heights offered, and the backing,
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
    ];
    const EXPORT_DEFAULTS = { layer_mm: 0.12, first_layer_mm: 0.2, backing: 'auto' };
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
           the layer heights chosen under Export the mix. Any of them changed, the stats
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
        EXPORT_DEFAULTS: { ...EXPORT_DEFAULTS },

        /* The remembered export settings, made safe to send: a value not offered goes
           back to its default (0.12 mm, first layer 0.2 mm, Auto). */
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
            };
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

        /* The line under the settings: what the heights mean, and what the backing is. */
        exportSettingsHint(settings) {
            const s = logic.cleanExport(settings);
            const backing = BACKINGS.find(b => b.value === s.backing);
            return `Set the same heights in your slicer (${s.layer_mm} mm, first layer ${s.first_layer_mm} mm), `
                + `or the colours land in the wrong layers. Backing: ${backing.title}`;
        },

        /* Whether the Export the mix block shows, and what it says above its buttons.
           Shown for a filament printer with two or more colour tools, and with no
           printer chosen (the engine then exports cyan, magenta, yellow, white and black
           as five filaments); hidden for a resin printer or one with fewer than two
           colour tools, which the notes above already explain. `src` is source().
           Returns {show, ready, note}: `ready` false while the tools are being read. */
        exportShows(printer, src, inks) {
            const hidden = { show: false, ready: false, note: '' };
            if (!printer) {
                const own = Array.isArray(inks) && inks.length && !logic.isDefault(inks);
                return { show: true, ready: true,
                    note: 'No printer is chosen, so the 3MF has cyan, magenta, yellow, white and black as filaments 1 to 5.'
                        + (own ? ' That is not the inks above: choose your printer in Print check to export with your own filaments.' : '') };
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
           `kind` is 'mixed' (export_mixed) or 'card' (mixing_card); `asked` the backing
           chosen. Every string the engine sent stays a string: the page escapes it. */
        exportResult(res, kind, asked) {
            const r = res && typeof res === 'object' ? res : {};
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
                const readme = r.readme || (r.path ? `${baseName(r.path).replace(/\.3mf$/i, '')}-how-to-print.txt` : '');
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
            const what = kind === 'card' ? 'The calibration card' : 'The mixed 3MF';
            return `${what} could not be saved${why}. Try again. If it keeps happening, the Console has the details.`;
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
