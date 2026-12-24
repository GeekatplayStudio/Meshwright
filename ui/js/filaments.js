/*
 * Filaments against the chosen printer: the rules, kept apart from the page so they
 * can be tested (tests/test_filaments_logic.cjs).
 *
 * Three cards share them. Print check owns the printer and how many filaments it
 * holds; Colour printing offers filament counts up to that number and reports how
 * often the filament changes while the model prints; Export file opens the model in
 * a slicer. Every sentence a person reads about filament changes is chosen here, so
 * the wording can be checked without a window.
 *
 * Exposes window.meshwrightFilaments = { logic }.
 */
(function () {
    'use strict';

    // The most filaments a reduction can make (engine/filament_colours.py MAX_FILAMENTS).
    const MAX_FILAMENTS = 32;
    // The fewest that is still "colour".
    const MIN_FILAMENTS = 2;
    // The most a printer can be said to hold (engine/colour_service.py MAX_HOLDS).
    const MAX_HOLDS = 64;
    // Swaps by hand past this many are more standing by the printer than anyone wants.
    const MANY_SWAPS = 30;
    // Heights listed in a sentence; the rest are "…".
    const HEIGHTS_SHOWN = 8;
    // Past this many filaments (the most there could be before 2.4.3) the Colour printing
    // card lists them compactly, so 32 rows do not bury the filament changes report.
    const COMPACT_PAST = 16;

    // Past this many slots the "Load your printer" list goes tight and scrolls, as the
    // filament list does past COMPACT_PAST.
    const LOAD_ROWS_SHOWN = 8;

    const UNIT_WORDS = { mm: 'millimetres', cm: 'centimetres', in: 'inches' };

    // Every word below is the catalogue's (ui/locales), in the language in use.
    const t = (key, params) => window.t(key, params);
    const I18N = () => window.meshwrightI18n;
    const num = n => (I18N() ? I18N().number(Math.round(Number(n) || 0), 0) : Math.round(Number(n) || 0).toLocaleString('en-GB'));
    /* A number written with a point ("19.5") as the language writes it ("19,5"). */
    const dot = v => {
        const said = String(v);
        const lang = I18N() ? I18N().language() : 'en';
        return lang === 'en' ? said : said.replace('.', I18N().number(1.5, 1).charAt(1));
    };
    const mmText = v => t('format.mm', { value: dot(v) });
    const times = n => (Number(n) === 1 ? t('filaments.once') : Number(n) === 2 ? t('filaments.twice')
        : t('filaments.times', { count: Number(n), n: num(n) }));
    /* `key` a plural message whose number is {n}, written with its thousands. */
    const plural = (n, key) => t(key, { count: Math.round(Number(n) || 0), n: num(n) });
    /* "5", "5 and 6", "5, 6 and 7". */
    const andList = items => (items.length <= 1 ? items.join('')
        : t('filaments.and_list', { first: items.slice(0, -1).join(', '), last: items[items.length - 1] }));
    const HEX = /^#?([0-9a-f]{6})$/i;
    /* '#rrggbb', or '' for anything that is not a colour. */
    const hexOf = h => { const m = HEX.exec(String(h == null ? '' : h).trim()); return m ? `#${m[1].toLowerCase()}` : ''; };

    /* ---------- colour names (engine/filament_colours.py name_of, in the window) ---------- */
    const PRIMARY = {
        black: '#1A1A1A', white: '#FFFFFF', grey: '#8E9089',
        red: '#D9281C', orange: '#F5841F', yellow: '#F7D11E', green: '#2E9E44',
        cyan: '#18A5B8', blue: '#1F5FD0', purple: '#7B3FB5', pink: '#EE6FA8',
        brown: '#7A4A2B',
    };
    function oklab(hex) {
        const h = hexOf(hex).slice(1);
        const c = [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16) / 255)
            .map(v => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
        const l = Math.cbrt(0.4122214708 * c[0] + 0.5363325363 * c[1] + 0.0514459929 * c[2]);
        const m = Math.cbrt(0.2119034982 * c[0] + 0.6806995451 * c[1] + 0.1073969566 * c[2]);
        const s = Math.cbrt(0.0883024619 * c[0] + 0.2817188376 * c[1] + 0.6299787005 * c[2]);
        return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s];
    }
    function family([light, a, b]) {
        const chroma = Math.hypot(a, b);
        const hue = ((Math.atan2(b, a) * 180 / Math.PI) % 360 + 360) % 360;
        let out;
        if (hue >= 15 && hue < 50) out = 'red';
        else if (hue >= 50 && hue < 80) out = 'orange';
        else if (hue >= 80 && hue < 118) out = 'yellow';
        else if (hue >= 118 && hue < 170) out = 'green';
        else if (hue >= 170 && hue < 225) out = 'cyan';
        else if (hue >= 225 && hue < 285) out = 'blue';
        else if (hue >= 285 && hue < 335) out = 'purple';
        else out = 'pink';
        if ((hue < 50 || hue >= 300) && light > 0.72 && chroma < 0.16) out = 'pink';
        const vivid = chroma / Math.max(light, 1e-6);
        const warm = hue >= 25 && hue < 100;
        if (warm && (hue < 45 ? vivid < 0.28 : (light < 0.62 || chroma < 0.09))) out = 'brown';
        const neutral = chroma < 0.035 || (light < 0.22 && chroma < 0.08) || (light > 0.93 && chroma < 0.06)
            || (light < 0.68 && chroma < 0.075 && vivid < 0.125);
        if (neutral) out = light < 0.36 ? 'black' : (light <= 0.80 ? 'grey' : 'white');
        return { name: out, light, chroma, hue };
    }

    const logic = {
        MAX_FILAMENTS, MIN_FILAMENTS, MAX_HOLDS, MANY_SWAPS, COMPACT_PAST, LOAD_ROWS_SHOWN,

        /* A plain name for a colour, as the engine names filaments: 'dark blue',
           'light grey', 'red'. '' when `hex` is not a colour. */
        colourWord(hex) {
            const word = logic.colourWordEnglish(hex);
            return word ? t(`filaments.colour.${word.replace(' ', '_')}`) : '';
        },

        /* The same in English, as the engine names it (the id of the word shown). */
        colourWordEnglish(hex) {
            if (!hexOf(hex)) return '';
            const { name, light, chroma, hue } = family(oklab(hex));
            if ((name === 'black' || name === 'grey') && hue >= 20 && hue < 100
                && chroma >= 0.035 && chroma / Math.max(light, 1e-6) >= 0.07) {
                return light < 0.45 ? 'dark brown' : 'brown';
            }
            if (name === 'black' || name === 'white') return name;
            if (name === 'grey') return light < 0.5 ? 'dark grey' : (light > 0.7 ? 'light grey' : 'grey');
            const middle = oklab(PRIMARY[name])[0];
            if (light < middle - 0.13) return `dark ${name}`;
            if (light > middle + 0.13) return `light ${name}`;
            return name;
        },

        /* A whole number of filaments a printer holds, 1..64, or `fallback`. */
        clampHolds(value, fallback = 1) {
            const n = Math.round(Number(value));
            if (!Number.isFinite(n) || n < 1) return fallback;
            return Math.min(MAX_HOLDS, n);
        },

        /* How many filaments a machine holds as sold: its colour system's number, or 1.
           0 for a resin printer, where colour printing does not apply. */
        printerHolds(machine) {
            if (!machine) return 1;
            if (machine.technology === 'resin') return 0;
            return logic.clampHolds(machine.filaments, 1);
        },

        /* The colour system in the spec line: "AMS lite: 4 filaments (up to 16 with more units)". */
        describeSystem(machine) {
            if (!machine || machine.technology === 'resin' || !machine.colour_system) return '';
            const holds = logic.printerHolds(machine);
            const most = Math.round(Number(machine.filaments_max) || 0);
            const more = most > holds ? t('filaments.system_more', { most }) : '';
            return t('filaments.system', { system: machine.colour_system, filaments: plural(holds, 'filaments.n_filaments') }) + more;
        },

        /* The machine as a person would say it, the maker said once (engine/printers.py
           display_name): "Anycubic Photon P1" under maker "AnyCubic" stays as it is. */
        displayName(machine) {
            if (!machine) return '';
            const maker = String(machine.maker || '').trim();
            const model = String(machine.model || '').trim();
            // One of My printers is called by its nickname (its maker is "My printers").
            if (machine.mine) return model;
            if (maker && model.toLowerCase().startsWith(maker.toLowerCase())) return model;
            return `${maker} ${model}`.trim();
        },

        /* The printer as the Colour printing card names it: "Bambu Lab A1 mini · AMS lite". */
        printerLine(current) {
            if (!current) return '';
            return current.colour_system ? `${current.name} · ${current.colour_system}` : current.name;
        },

        /* What to say under the − / + box, for the machine chosen. */
        holdsHint(current) {
            if (!current) return t('filaments.holds.choose');
            if (current.technology === 'resin') return '';
            const base = logic.clampHolds(current.filaments, 1);
            const system = current.colour_system;
            const most = Math.round(Number(current.filaments_max) || 0);
            if (!system) {
                return t('filaments.holds.single');
            }
            /* A tool-changer (the Bambu P3C's "7 toolheads") is not a unit you buy
               twice: it holds what it holds, and add-on units take it further. */
            const change = current.tools && current.tools.change;
            const changer = (change && change.kind === 'toolchanger') || /toolhead/i.test(system);
            if (most > base && changer) {
                return t('filaments.holds.changer', { base, most });
            }
            if (most > base) {
                return t('filaments.holds.two_units', { system, n: Math.min(most, base * 2) });
            }
            return t('filaments.holds.fewer', { base });
        },

        /* The "How many filaments" buttons: 2 up to what the printer holds, and further
           to the count already chosen or shown, never past MAX_FILAMENTS. `more` says
           whether a + button can still offer one more. */
        countChoices(holds, count, shownTop) {
            const lo = MIN_FILAMENTS, hi = MAX_FILAMENTS;
            const h = Math.round(Number(holds)) || 0;
            const c = Math.round(Number(count)) || 0;
            const s = Math.round(Number(shownTop)) || 0;
            const top = Math.min(hi, Math.max(lo, h, c, s));
            const choices = [];
            for (let n = lo; n <= top; n++) choices.push(n);
            return { choices, top, more: top < hi };
        },

        /* A count kept in range. */
        clampCount(value, fallback = 4) {
            const n = Math.round(Number(value));
            if (!Number.isFinite(n)) return fallback;
            return Math.min(MAX_FILAMENTS, Math.max(MIN_FILAMENTS, n));
        },

        /* The hint under the count buttons. Once + can offer no more, it says why. */
        countHint(more) {
            return more ? t('filaments.count_hint') : t('filaments.count_hint_most', { max: MAX_FILAMENTS });
        },

        /* The + button's tooltip. */
        countMoreTitle(top, more) {
            return more ? t('filaments.count_more', { n: Math.round(Number(top) || 0) + 1 })
                : t('filaments.count_most', { max: MAX_FILAMENTS });
        },

        /* Whether the filament list is long enough to be shown compactly. */
        compactList(count) {
            return Math.round(Number(count) || 0) > COMPACT_PAST;
        },

        /* The line above a compact filament list, which no longer names every colour
           (the rows below do). `holds` is what the printer holds, 0 when not known. */
        orderLead(count, holds) {
            const n = Math.round(Number(count) || 0), h = Math.round(Number(holds) || 0);
            if (h >= 1 && n > h) {
                return t('filaments.order_swapped', { n, holds: h });
            }
            return t('filaments.order_lead', { n });
        },

        /* The warning under the count, or '' when the printer holds them all. */
        countWarning(count, holds) {
            const c = Math.round(Number(count)) || 0, h = Math.round(Number(holds)) || 0;
            if (!(h >= 1) || c <= h) return '';
            return t('filaments.count_warning', { count: h, n: num(h), c });
        },

        /* A height as people read it: 19.5, 20, 0.4. */
        mm(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            const one = Math.round(v * 10) / 10;
            return one === 0 && v > 0 ? String(Math.round(v * 100) / 100) : String(one);
        },

        /* Repeated heights folded together, in order: [19.5, 29.3, 29.3] ->
           [{mm: 19.5, count: 1}, {mm: 29.3, count: 2}]. Heights equal when written. */
        groupHeights(heights) {
            const out = [];
            for (const h of Array.isArray(heights) ? heights : []) {
                const v = Number(h);
                if (!Number.isFinite(v)) continue;
                const last = out[out.length - 1];
                if (last && logic.mm(last.mm) === logic.mm(v)) last.count += 1;
                else out.push({ mm: v, count: 1 });
            }
            return out;
        },

        /* "19.5 mm (2), 29.3 mm (2), 39.5 mm…": the first few heights, … when more follow.
           `total` is how many swaps there are in all (the list stops at 50). */
        heightsText(heights, total, shown = HEIGHTS_SHOWN) {
            const groups = logic.groupHeights(heights);
            if (!groups.length) return '';
            const listed = groups.slice(0, shown);
            const counted = listed.reduce((sum, g) => sum + g.count, 0);
            const more = groups.length > listed.length || Number(total) > counted;
            return listed.map(g => `${mmText(logic.mm(g.mm))}${g.count > 1 ? ` (${g.count})` : ''}`).join(', ')
                + (more ? '…' : '');
        },

        /* What the report says about one plan from the engine, in words.
           `ctx`: {unit} (the Export card's "Model made in"), {printer} (its name, when the
           plan does not carry one).
           Returns {kind, tone, headline, lines: [], about, notes: []}:
             kind 'one' (a single filament), 'fits', 'swaps', 'pause' (one filament,
             each layer one colour), 'impractical' (one filament, layers of several). */
        describePlan(plan, ctx = {}) {
            const p = plan || {};
            const used = Math.max(0, Math.round(Number(p.filaments) || 0));
            const holds = Math.max(1, Math.round(Number(p.holds) || 1));
            const changes = Math.max(0, Math.round(Number(p.changes) || 0));
            const byHand = Math.max(0, Math.round(Number(p.by_hand) || 0));
            const heights = Array.isArray(p.swap_heights_mm) ? p.swap_heights_mm : [];
            const first = Array.isArray(p.first_load) ? p.first_load : [];
            const printer = p.printer ? String(p.printer) : (ctx.printer ? String(ctx.printer) : '');
            const palette = Math.round(Number(p.palette) || 0);
            const lines = [];
            let kind, tone, headline;

            const heightList = logic.heightsText(heights, byHand);
            const loadLine = first.length
                ? t('filaments.plan.load_first', { count: first.length, list: first.join(', ') }) : '';

            if (used <= 1) {
                kind = 'one';
                tone = 'good';
                headline = used === 1 ? t('filaments.plan.one') : t('filaments.plan.none');
            } else if (p.fits || used <= holds) {
                kind = 'fits';
                tone = 'good';
                headline = printer ? t('filaments.plan.fits_named', { printer, used, holds })
                    : t('filaments.plan.fits', { used, holds });
                lines.push(changes
                    ? t('filaments.plan.changes', { times: times(changes) })
                    : t('filaments.plan.never'));
            } else if (holds === 1 && p.by_height_only) {
                kind = 'pause';
                tone = 'warn';
                headline = t('filaments.plan.pause', { times: times(byHand) });
                // Every height is wanted here, one pause each: all the engine listed.
                const all = logic.heightsText(heights, byHand, heights.length || 1);
                const rest = byHand - heights.length;
                lines.push((all ? t('filaments.plan.pause_at', { list: all.replace(/…$/, '') }) : t('filaments.plan.pause_add'))
                    + (rest > 0 ? t('filaments.plan.pause_rest', { n: num(rest) }) : '.'));
                if (first.length) lines.push(t('filaments.plan.load_one', { n: first[0] }));
            } else if (holds === 1) {
                kind = 'impractical';
                tone = byHand > MANY_SWAPS ? 'bad' : 'warn';
                const several = Math.round(Number(p.layers_with_several) || 0);
                headline = plural(byHand, byHand > MANY_SWAPS ? 'filaments.plan.not_practical' : 'filaments.plan.by_hand');
                lines.push(several ? plural(several, 'filaments.plan.several') : t('filaments.plan.several_unknown'));
                lines.push(t('filaments.plan.print_elsewhere'));
            } else {
                kind = 'swaps';
                tone = byHand > MANY_SWAPS ? 'bad' : 'warn';
                headline = t('filaments.plan.swaps', { count: byHand, n: num(byHand), used, holds });
                if (loadLine) lines.push(loadLine);
                // "First swaps" only when more follow than are listed.
                const more = /…$/.test(heightList);
                if (heightList) {
                    lines.push(t(byHand === 1 ? 'filaments.plan.swap_at' : (more ? 'filaments.plan.first_swaps_at' : 'filaments.plan.swaps_at'),
                        { list: heightList }));
                }
                lines.push(byHand > MANY_SWAPS ? t('filaments.plan.a_lot', { holds }) : t('filaments.plan.stops', { holds }));
            }

            if (palette > used && used >= 1) {
                lines.push(t('filaments.plan.only', { used, palette }));
            }

            const layer = Number(p.layer_mm);
            const parts = [];
            if (Number.isFinite(layer) && layer > 0) parts.push(t('filaments.plan.layers_of', { mm: dot(layer) }));
            if (p.layers) parts.push(plural(p.layers, 'filaments.n_layers'));
            if (p.height_mm != null) parts.push(t('filaments.plan.tall', { mm: dot(logic.mm(p.height_mm)) }));
            const unit = ctx.unit && ctx.unit !== 'mm' && UNIT_WORDS[ctx.unit]
                ? ` ${t(`filaments.plan.sized_${ctx.unit}`)}` : '';
            const about = kind === 'one' ? ''
                : (parts.length ? t('filaments.plan.about_parts', { parts: parts.join(', ') }) : t('filaments.plan.about'))
                + unit + ` ${t('filaments.plan.slicer_order')}`;

            const notes = (Array.isArray(p.notes) ? p.notes : []).map(String).filter(Boolean);
            return { kind, tone, headline, lines, about, notes };
        },

        /* ---------- Load your printer: which filament goes in which slot ---------- */

        /* Grams as people read them: "83 g", "4.2 g", "0.7 g", "0.05 g". */
        grams(value) {
            const g = Math.max(0, Number(value) || 0);
            if (g >= 10) return t('filaments.grams', { g: num(g) });
            if (g >= 0.1 || g === 0) return t('filaments.grams', { g: dot(Math.round(g * 10) / 10) });
            return g >= 0.01 ? t('filaments.grams', { g: dot(Math.round(g * 100) / 100) }) : t('filaments.grams_under');
        },

        /* The engine's plan.load in words, for the list under the filament changes report.
           `ctx`: {mine (the printer is one of My printers), nickname, spoolsListed (how many
           spools it lists), canOpen (My printers can be opened from here)}.
           Returns null when there is nothing worth listing, else
             {title, summary, rows: [{slot, label, filament, hex, name, chip}], compact,
              hint, action: null | {act: 'open'|'edit', label}, later}
           where chip is null (what is loaded is not known) or {action, tone, text, title,
           spoolHex}. Every string is plain text: the page escapes it. */
        describeLoad(load, ctx = {}) {
            const l = load || {};
            const rows = (Array.isArray(l.rows) ? l.rows : []).filter(r => r && Number(r.filament) >= 1);
            if (!rows.length) return null;
            const known = !!l.spools_known;
            // One spool holder and nothing known about it: the report above already says
            // which filament to load, and there is no slot to choose.
            if (l.kind === 'single' && Number(l.holds) <= 1 && !known) return null;
            const nickname = String(ctx.nickname || '').trim() || t('filaments.your_printer');
            const listed = Math.max(0, Math.round(Number(ctx.spoolsListed) || 0));

            const chipFor = r => {
                const spool = r.spool && hexOf(r.spool.hex) ? r.spool : null;
                const spoolHex = spool ? hexOf(spool.hex) : '';
                const word = spool ? logic.colourWord(spoolHex) : '';
                const material = spool && spool.material ? String(spool.material).trim() : '';
                const what = [word, material].filter(Boolean).join(' ');
                switch (r.action) {
                case 'ready':
                    return { action: 'ready', tone: 'good', text: t('filaments.chip.ready'), spoolHex,
                        title: t('filaments.chip.ready_tip') };
                case 'close':
                    return { action: 'close', tone: 'warn', text: t('filaments.chip.close'), spoolHex,
                        title: what ? t('filaments.chip.close_tip_what', { what }) : t('filaments.chip.close_tip') };
                case 'replace':
                    return { action: 'replace', tone: '', text: what ? t('filaments.chip.replace_what', { what }) : t('filaments.chip.replace'),
                        spoolHex, title: t('filaments.chip.replace_tip') };
                default:
                    return { action: 'load', tone: '', text: t('filaments.chip.load'), spoolHex: '',
                        title: t('filaments.chip.load_tip') };
                }
            };
            const out = {
                title: t('filaments.load.title'),
                summary: '',
                rows: rows.map(r => ({
                    slot: Math.round(Number(r.slot) || 0), label: String(r.label || ''),
                    filament: Math.round(Number(r.filament)), hex: hexOf(r.hex) || '#808080',
                    name: String(r.name || ''), chip: known ? chipFor(r) : null,
                })),
                compact: rows.length > LOAD_ROWS_SHOWN,
                hint: '', action: null, later: '',
            };

            const bits = [];
            const units = Math.round(Number(l.units_needed) || 0);
            if (l.kind === 'ams_chain' && units > 1 && l.unit) bits.push(t('filaments.load.units', { count: units, unit: l.unit }));
            if (known && listed > 0) {
                const c = l.counts || {};
                const n = k => Math.max(0, Math.round(Number(c[k]) || 0));
                if (n('ready') === rows.length) bits.push(t('filaments.load.all_ready'));
                else {
                    const parts = [];
                    if (n('ready')) parts.push(plural(n('ready'), 'filaments.load.ready'));
                    if (n('close')) parts.push(plural(n('close'), 'filaments.load.close'));
                    if (n('load')) parts.push(plural(n('load'), 'filaments.load.to_load'));
                    if (n('replace')) parts.push(plural(n('replace'), 'filaments.load.to_swap'));
                    if (parts.length) bits.push(`${parts.join(', ')}.`);
                }
            }
            out.summary = bits.join(' ');

            const order = l.kind === 'toolchanger' ? 'tool' : 'slot';
            if (!known) {
                out.hint = t(`filaments.load.hint_choose_${order}`);
                if (ctx.canOpen) out.action = { act: 'open', label: t('filaments.load.open_my_printers') };
            } else if (ctx.mine && listed === 0) {
                out.hint = t(`filaments.load.hint_list_${order}`, { nickname });
                if (ctx.canOpen) out.action = { act: 'edit', label: t('filaments.load.add_spools') };
            }

            const later = (Array.isArray(l.later) ? l.later : []).map(n => Math.round(Number(n)))
                .filter(n => Number.isFinite(n) && n >= 1);
            if (later.length) {
                out.later = later.length === 1
                    ? t('filaments.load.later_one', { n: later[0] })
                    : t('filaments.load.later_many', { list: andList(later.map(String)) });
            }
            return out;
        },

        /* The engine's plan.purge in words. `palette`: [{slot, hex, name}] (the paint's
           filaments), to name the colours of the costliest pair.
           Returns null with no changes, else {line, most, note} where most is null or
           {from: {filament, hex, name}, to: {...}, lead: 'Most'|'All', amount: '10 × 0.7 g',
           text} (text is the whole sentence without swatches). */
        describePurge(purge, palette = []) {
            const p = purge || {};
            const changes = Math.max(0, Math.round(Number(p.changes) || 0));
            if (!changes) return null;
            const grams = Math.max(0, Number(p.grams) || 0);
            const count = plural(changes, 'filaments.n_changes');
            if (p.kind === 'toolchanger') {
                return { line: t('filaments.purge.toolchanger', { grams: logic.grams(grams), changes: count }),
                    most: null, note: '' };
            }
            const byNumber = new Map((Array.isArray(palette) ? palette : [])
                .filter(e => e && e.slot != null).map(e => [Math.round(Number(e.slot)), e]));
            const side = n => {
                const e = byNumber.get(Math.round(Number(n))) || {};
                const hex = hexOf(e.hex);
                return { filament: Math.round(Number(n)), hex: hex || '#808080',
                    name: String(e.name || (hex ? logic.colourWord(hex) : '') || t('filaments.purge.filament_n', { n })) };
            };
            const pairs = Array.isArray(p.pairs) ? p.pairs : [];
            const top = pairs[0];
            let most = null;
            // An MMU3 purges the same on every change: no pair costs more than another.
            if (top && Number(top.count) > 0 && p.kind !== 'mmu3') {
                const n = Math.round(Number(top.count));
                const lead = pairs.length === 1 && n === changes ? 'All' : 'Most';
                const from = side(top.from), to = side(top.to);
                const amount = `${num(n)} × ${logic.grams((Number(top.grams) || 0) / n)}`;
                most = { from, to, lead, amount,
                    text: t(lead === 'All' ? 'filaments.purge.all' : 'filaments.purge.most', { from: from.name, to: to.name, amount }) };
            }
            const notes = (Array.isArray(p.notes) ? p.notes : []).map(String).filter(Boolean);
            const line = p.material
                ? t('filaments.purge.line_of', { grams: logic.grams(grams), material: String(p.material), changes: count })
                : t('filaments.purge.line', { grams: logic.grams(grams), changes: count });
            return { line, most, note: notes[0] || '' };
        },

        /* The spools of one of My printers as the "Filaments I own" list: their colours in
           slot order, each once, at most `max`. */
        ownedFromSpools(spools, max = 32) {
            const out = [];
            for (const s of Array.isArray(spools) ? spools : []) {
                const hex = hexOf(s && s.hex);
                if (hex && !out.includes(hex)) out.push(hex);
            }
            return out.slice(0, Math.max(0, Math.round(Number(max) || 0)));
        },

        /* Whether the "Put my list back" offer still stands: the list is still exactly what
           "Use my loaded spools" made it (ticking "only these" on or off does not matter). */
        spoolsUndoStands(owned, after) {
            const a = (Array.isArray(owned) ? owned : []).map(hexOf);
            const b = (Array.isArray(after) ? after : []).map(hexOf);
            return b.length > 0 && a.length === b.length && a.every((h, i) => !!h && h === b[i]);
        },

        /* The "Use the spools loaded in …" button in Filaments I own, for the printer chosen
           (`current`, meshwrightPrinter.current()) and its spools.
           {show, label, disabled, title}. */
        spoolsButton(current, spools, owned, ownedOnly, max = 32) {
            const from = logic.ownedFromSpools(spools, max);
            if (!current || !current.mine || current.technology === 'resin' || !from.length) {
                return { show: false, label: '', disabled: true, title: '' };
            }
            const name = String(current.name || '').trim() || t('filaments.your_printer');
            const now = (Array.isArray(owned) ? owned : []).map(hexOf).filter(Boolean);
            const same = !!ownedOnly && now.length === from.length && from.every(h => now.includes(h));
            return {
                show: true,
                label: t('filaments.spools.use'),
                disabled: same,
                title: same ? t('filaments.spools.same', { name })
                    : t('filaments.spools.replace', { count: from.length, n: num(from.length), name }),
            };
        },

        /* ---------- Open in slicer ---------- */

        /* "CHITUBOX (resin)" for a resin slicer, the plain name for a filament one. */
        slicerLabel(slicer) {
            if (!slicer) return '';
            return slicer.kind === 'resin' ? t('filaments.slicer_resin', { name: slicer.name }) : String(slicer.name || slicer.id);
        },

        /* The kind of slicer wanted: 'resin' for a resin printer, 'fdm' for a filament
           printer or a painted model, '' when nothing says (no printer chosen yet). */
        slicerKind({ technology = '', painted = false } = {}) {
            if (technology === 'resin') return 'resin';
            if (technology || painted) return 'fdm';
            return '';
        },

        /* Which slicer to offer: the one chosen last time if it is the kind wanted,
           else the first of that kind; failing that, the one chosen last time, else the
           first found (filament slicers come first). Returns an id, or '' with none. */
        pickSlicer(slicers, { remembered = '', kind = '' } = {}) {
            const list = Array.isArray(slicers) ? slicers.filter(s => s && s.id) : [];
            if (!list.length) return '';
            const mine = list.find(s => s.id === remembered);
            if (mine && (!kind || mine.kind === kind)) return mine.id;
            const first = kind ? list.find(s => s.kind === kind) : null;
            if (first) return first.id;
            return mine ? mine.id : list[0].id;
        },
    };

    window.meshwrightFilaments = { logic };
})();
