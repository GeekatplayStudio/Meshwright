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

    const UNIT_WORDS = { mm: 'millimetres', cm: 'centimetres', in: 'inches' };

    const num = n => Math.round(Number(n) || 0).toLocaleString('en-GB');
    const times = n => (Number(n) === 1 ? 'once' : Number(n) === 2 ? 'twice' : `${num(n)} times`);
    const plural = (n, one, many) => `${num(n)} ${Number(n) === 1 ? one : (many || `${one}s`)}`;

    const logic = {
        MAX_FILAMENTS, MIN_FILAMENTS, MAX_HOLDS, MANY_SWAPS, COMPACT_PAST,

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
            const more = most > holds ? ` (up to ${most} with more units)` : '';
            return `${machine.colour_system}: ${plural(holds, 'filament')}${more}`;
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
            if (!current) return 'Choose your printer in Print check.';
            if (current.technology === 'resin') return '';
            const base = logic.clampHolds(current.filaments, 1);
            const system = current.colour_system;
            const most = Math.round(Number(current.filaments_max) || 0);
            if (!system) {
                return 'This printer holds one filament as sold. If you have added a multi-filament unit, '
                    + 'set how many it holds.';
            }
            if (most > base) {
                return `Two ${system} units: ${Math.min(most, base * 2)}. Add what you have.`;
            }
            return `Set it to the filaments you will load, if that is fewer than ${base}.`;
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
            return more
                ? 'Up to what your printer holds. + offers more, if you will swap spools by hand.'
                : `${MAX_FILAMENTS} filaments is the most Meshwright can make. More than your printer holds `
                  + 'means swapping spools by hand.';
        },

        /* The + button's tooltip. */
        countMoreTitle(top, more) {
            return more
                ? `Offer ${Math.round(Number(top) || 0) + 1} filaments. More than your printer holds means swapping spools by hand.`
                : `${MAX_FILAMENTS} filaments is the most Meshwright can make.`;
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
                return `In the slicer these are filaments 1 to ${n}, numbered as below. Your printer holds ${h}, `
                    + 'so spools are swapped by hand: which to load first is under the list.';
            }
            return `Load these in your printer in this order: filaments 1 to ${n}, numbered as below.`;
        },

        /* The warning under the count, or '' when the printer holds them all. */
        countWarning(count, holds) {
            const c = Math.round(Number(count)) || 0, h = Math.round(Number(holds)) || 0;
            if (!(h >= 1) || c <= h) return '';
            return `Your printer holds ${plural(h, 'filament')}. With ${c}, the print stops for spools to be `
                + 'swapped by hand. Reduce the colours to see how many swaps.';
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
            return listed.map(g => `${logic.mm(g.mm)} mm${g.count > 1 ? ` (${g.count})` : ''}`).join(', ')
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
                ? `Load filament${first.length === 1 ? '' : 's'} ${first.join(', ')} to start.` : '';

            if (used <= 1) {
                kind = 'one';
                tone = 'good';
                headline = used === 1
                    ? 'The model prints in one filament, so the filament never changes.'
                    : 'No filament shows on the model yet.';
            } else if (p.fits || used <= holds) {
                kind = 'fits';
                tone = 'good';
                headline = `Fits your ${printer || 'printer'}: ${used} filaments, the printer holds ${holds}.`;
                lines.push(changes
                    ? `The filament changes about ${times(changes)} while it prints, all automatic.`
                    : 'The filament never changes while it prints.');
            } else if (holds === 1 && p.by_height_only) {
                kind = 'pause';
                tone = 'warn';
                headline = `Your printer holds one filament, and each layer of this model is one colour, so the `
                    + `colour changes ${times(byHand)} at set heights.`;
                // Every height is wanted here, one pause each: all the engine listed.
                const all = logic.heightsText(heights, byHand, heights.length || 1);
                const rest = byHand - heights.length;
                lines.push('In the slicer, add a filament change (pause) at each of these heights in the layer '
                    + `slider${all ? `: ${all.replace(/…$/, '')}` : ''}`
                    + (rest > 0 ? `, and ${num(rest)} more after those.` : '.'));
                if (first.length) lines.push(`Load filament ${first[0]} to start.`);
            } else if (holds === 1) {
                kind = 'impractical';
                tone = byHand > MANY_SWAPS ? 'bad' : 'warn';
                const several = Math.round(Number(p.layers_with_several) || 0);
                headline = byHand > MANY_SWAPS
                    ? `Not practical by hand: about ${plural(byHand, 'spool swap')}, some in the middle of a layer.`
                    : `About ${plural(byHand, 'spool swap')} by hand, some in the middle of a layer.`;
                lines.push(`${several ? `${plural(several, 'layer')} of this model ${several === 1 ? 'has' : 'have'}`
                    : 'Layers of this model have'} more than one colour, and a pause in the slicer's layer `
                    + 'slider cannot change colour part-way through a layer.');
                lines.push('Print it on a printer that holds several filaments, or merge colours until each layer '
                    + 'is one colour.');
            } else {
                kind = 'swaps';
                tone = byHand > MANY_SWAPS ? 'bad' : 'warn';
                headline = `${used} filaments, your printer holds ${holds}: about ${plural(byHand, 'spool swap')} by hand.`;
                if (loadLine) lines.push(loadLine);
                // "First swaps" only when more follow than are listed.
                const more = /…$/.test(heightList);
                if (heightList) lines.push(`${byHand === 1 ? 'The swap is' : (more ? 'First swaps' : 'Swaps')} at `
                    + `${heightList}${more ? '' : '.'}`);
                lines.push(byHand > MANY_SWAPS
                    ? `That is a lot of standing by the printer. Reduce to ${holds} colours for a print with no `
                      + 'swaps, or set how many filaments your printer holds if you have more units.'
                    : `The print stops at each one for a spool to be swapped. Reduce to ${holds} colours to print with none.`);
            }

            if (palette > used && used >= 1) {
                lines.push(`Only ${used} of the ${palette} filaments show on the model.`);
            }

            const layer = Number(p.layer_mm);
            const parts = [];
            if (Number.isFinite(layer) && layer > 0) parts.push(`${layer} mm layers`);
            if (p.layers) parts.push(plural(p.layers, 'layer'));
            if (p.height_mm != null) parts.push(`${logic.mm(p.height_mm)} mm tall`);
            const unit = ctx.unit && ctx.unit !== 'mm' && UNIT_WORDS[ctx.unit]
                ? ` Sized as made in ${UNIT_WORDS[ctx.unit]}, as set in Export file.` : '';
            const about = kind === 'one' ? '' : 'An estimate, counted on the model standing as it is now'
                + (parts.length ? ` (${parts.join(', ')})` : '') + '.' + unit
                + ' Your slicer may order the colours differently.';

            const notes = (Array.isArray(p.notes) ? p.notes : []).map(String).filter(Boolean);
            return { kind, tone, headline, lines, about, notes };
        },

        /* ---------- Open in slicer ---------- */

        /* "CHITUBOX (resin)" for a resin slicer, the plain name for a filament one. */
        slicerLabel(slicer) {
            if (!slicer) return '';
            return slicer.kind === 'resin' ? `${slicer.name} (resin)` : String(slicer.name || slicer.id);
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
