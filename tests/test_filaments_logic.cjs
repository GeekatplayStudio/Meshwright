/*
 * Filaments against the chosen printer (ui/js/filaments.js): how many a printer holds,
 * the "How many filaments" buttons, the filament changes report in words, and which
 * slicer Open in slicer offers.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
// The window's words: English, as in the window with no other language chosen.
const i18n = require('../ui/js/i18n.js');

const source = fs.readFileSync(path.join(__dirname, '../ui/js/filaments.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightFilaments;
const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);

const A1_MINI = { id: 'bambu-a1-mini', maker: 'Bambu Lab', model: 'A1 mini', technology: 'fdm',
    colour_system: 'AMS lite', filaments: 4, filaments_max: 4 };
const X1C = { id: 'bambu-x1c', maker: 'Bambu Lab', model: 'X1 Carbon', technology: 'fdm',
    colour_system: 'AMS', filaments: 4, filaments_max: 16 };
const PLAIN = { id: 'ender-3', maker: 'Creality', model: 'Ender-3 V3', technology: 'fdm' };
const RESIN = { id: 'saturn-4', maker: 'Elegoo', model: 'Saturn 4 Ultra', technology: 'resin' };

/* ---------------------------------------------------------------- the printer */
test('a printer holds what its colour system holds, one without, none for resin', () => {
    assert.equal(logic.printerHolds(A1_MINI), 4);
    assert.equal(logic.printerHolds(PLAIN), 1);
    assert.equal(logic.printerHolds(RESIN), 0, 'colour printing does not apply');
    assert.equal(logic.printerHolds(null), 1);
    assert.equal(logic.printerHolds({ technology: 'fdm', filaments: 'x' }), 1, 'nonsense in the table');
});

test('what the owner types is kept to a whole number of filaments, 1 to 64', () => {
    assert.equal(logic.clampHolds(8), 8);
    assert.equal(logic.clampHolds('7.6'), 8);
    assert.equal(logic.clampHolds(200), 64);
    assert.equal(logic.clampHolds(0, 4), 4, 'nothing sensible: the fallback');
    assert.equal(logic.clampHolds('', 4), 4);
    assert.equal(logic.clampHolds('abc', 3), 3);
});

test('the spec line names the colour system and how far it extends', () => {
    assert.equal(logic.describeSystem(X1C), 'AMS: 4 filaments (up to 16 with more units)');
    assert.equal(logic.describeSystem(A1_MINI), 'AMS lite: 4 filaments', 'does not extend: nothing to add');
    assert.equal(logic.describeSystem(PLAIN), '');
    assert.equal(logic.describeSystem({ ...RESIN, colour_system: 'x' }), '', 'never for resin');
});

test('the printer is named the way a person says it', () => {
    assert.equal(logic.displayName(A1_MINI), 'Bambu Lab A1 mini');
    assert.equal(logic.displayName({ maker: 'AnyCubic', model: 'Anycubic Photon P1' }), 'Anycubic Photon P1');
    assert.equal(logic.printerLine({ name: 'Bambu Lab A1 mini', colour_system: 'AMS lite' }), 'Bambu Lab A1 mini · AMS lite');
    assert.equal(logic.printerLine({ name: 'Creality Ender-3 V3', colour_system: null }), 'Creality Ender-3 V3');
});

test('the hint under the box says what to set', () => {
    assert.equal(logic.holdsHint({ ...X1C, technology: 'fdm' }), 'Two AMS units: 8. Add what you have.');
    // A tool-changer is not a unit bought twice: say what it holds and how far it goes.
    const P3C = { name: 'Bambu Lab P3C', technology: 'fdm', colour_system: '7 toolheads', filaments: 7,
        filaments_max: 22, tools: { count: 7, change: { kind: 'toolchanger' } } };
    assert.equal(logic.holdsHint(P3C), 'Holds 7 as sold, up to 22 with add-on units. Set it to what you have.');
    assert.match(logic.holdsHint({ ...P3C, tools: undefined }), /^Holds 7 as sold, up to 22/);
    assert.match(logic.holdsHint(A1_MINI), /fewer than 4/);
    assert.match(logic.holdsHint(PLAIN), /holds one filament/);
    assert.equal(logic.holdsHint({ ...RESIN }), '');
    assert.match(logic.holdsHint(null), /Print check/);
});

/* ---------------------------------------------------------------- the count buttons */
test('the count buttons go from 2 to what the printer holds, with + for more', () => {
    same(logic.countChoices(4, 4, 0), { choices: [2, 3, 4], top: 4, more: true });
    same(logic.countChoices(7, 4, 0), { choices: [2, 3, 4, 5, 6, 7], top: 7, more: true });
    same(logic.countChoices(1, 2, 0), { choices: [2], top: 2, more: true }, 'at least 2, even for one filament');
    same(logic.countChoices(4, 6, 0).choices, [2, 3, 4, 5, 6], 'a count chosen earlier stays on offer');
    same(logic.countChoices(4, 4, 5).choices, [2, 3, 4, 5], 'what + offered stays while on this printer');
    const upTo32 = Array.from({ length: 31 }, (_, i) => i + 2);
    same(logic.countChoices(64, 4, 0), { choices: upTo32, top: 32, more: false },
        'never past the 32 Meshwright can make');
    same(logic.countChoices(4, 99, 0).top, 32);
    same(logic.countChoices(16, 4, 0), { choices: upTo32.slice(0, 15), top: 16, more: true },
        'a printer holding 16 is no longer the end: + offers more');
    same(logic.countChoices(4, 4, 31), { choices: upTo32.slice(0, 30), top: 31, more: true }, '+ pressed up to 31: one more to go');
    same(logic.countChoices(4, 4, 32), { choices: upTo32, top: 32, more: false }, '+ pressed up to 32: no more');
    same(logic.countChoices(4, 24, 0).choices, upTo32.slice(0, 23), '24 chosen earlier stays on offer');
});

test('the most filaments is the engine\'s, and each file says the same', () => {
    const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');
    const engine = /MIN_FILAMENTS,\s*MAX_FILAMENTS\s*=\s*\d+,\s*(\d+)/.exec(read('engine/filament_colours.py'));
    assert.ok(engine, 'MAX_FILAMENTS found in engine/filament_colours.py');
    assert.equal(logic.MAX_FILAMENTS, Number(engine[1]));
    assert.equal(logic.MAX_FILAMENTS, 32);
    const colour = read('ui/js/colour.js');
    assert.equal(Number(/const MAX_COUNT = (\d+);/.exec(colour)[1]), logic.MAX_FILAMENTS, 'colour.js MAX_COUNT');
    assert.equal(Number(/const MAX_OWNED = (\d+);/.exec(colour)[1]), logic.MAX_FILAMENTS,
        'as many spools you own as filaments it can make');
    const holds = /MAX_HOLDS\s*=\s*(\d+)/.exec(read('engine/colour_service.py'));
    assert.equal(logic.MAX_HOLDS, Number(holds[1]), 'MAX_HOLDS as in engine/colour_service.py');
});

test('the count hint and + say when there can be no more', () => {
    assert.equal(logic.countHint(true), 'Up to what your printer holds. + offers more, if you will swap spools by hand.',
        'as it always read');
    assert.equal(logic.countHint(false), '32 filaments is the most Meshwright can make. More than your printer '
        + 'holds means swapping spools by hand.');
    assert.equal(logic.countMoreTitle(4, true), 'Offer 5 filaments. More than your printer holds means swapping spools by hand.');
    assert.equal(logic.countMoreTitle(31, true), 'Offer 32 filaments. More than your printer holds means swapping spools by hand.');
    assert.equal(logic.countMoreTitle(32, false), '32 filaments is the most Meshwright can make.');
});

test('past 16 filaments the list is compact, and its first line says how the numbers are used', () => {
    assert.equal(logic.compactList(4), false);
    assert.equal(logic.compactList(8), false);
    assert.equal(logic.compactList(16), false, 'as many as there could be before: unchanged');
    assert.equal(logic.compactList(17), true);
    assert.equal(logic.compactList(32), true);
    assert.equal(logic.orderLead(24, 4), 'In the slicer these are filaments 1 to 24, numbered as below. Your printer '
        + 'holds 4, so spools are swapped by hand: which to load first is under the list.');
    assert.equal(logic.orderLead(24, 24), 'Load these in your printer in this order: filaments 1 to 24, numbered as below.');
    assert.equal(logic.orderLead(32, 0), 'Load these in your printer in this order: filaments 1 to 32, numbered as below.',
        'no printer known: nothing to compare with');
});

test('more filaments than the printer holds is warned about, plainly', () => {
    assert.equal(logic.countWarning(4, 4), '');
    assert.equal(logic.countWarning(3, 4), '');
    assert.equal(logic.countWarning(6, 4),
        'Your printer holds 4 filaments. With 6, the print stops for spools to be swapped by hand. '
        + 'Reduce the colours to see how many swaps.');
    assert.match(logic.countWarning(2, 1), /holds 1 filament\./);
    assert.equal(logic.countWarning(6, 0), '', 'no printer: nothing to compare with');
    assert.equal(logic.clampCount(1), 2);
    assert.equal(logic.clampCount(40), 32);
    assert.equal(logic.clampCount(33), 32, 'one past the most: the most');
    assert.equal(logic.clampCount(32), 32);
    assert.equal(logic.clampCount(24), 24);
    assert.equal(logic.clampCount('abc', 4), 4);
    assert.match(logic.countWarning(24, 4), /^Your printer holds 4 filaments\. With 24, the print stops/);
    assert.equal(logic.countWarning(32, 32), '', 'a printer set to hold 32 holds them all');
});

/* ---------------------------------------------------------------- heights */
test('swap heights read as people read them, repeats folded together', () => {
    assert.equal(logic.mm(19.5), '19.5');
    assert.equal(logic.mm(29.25), '29.3');
    assert.equal(logic.mm(20), '20');
    assert.equal(logic.mm(0.04), '0.04', 'not rounded away to nothing');
    same(logic.groupHeights([19.5, 29.3, 29.3, 39.5]), [{ mm: 19.5, count: 1 }, { mm: 29.3, count: 2 }, { mm: 39.5, count: 1 }]);
    same(logic.groupHeights([1, 2, 1]), [{ mm: 1, count: 1 }, { mm: 2, count: 1 }, { mm: 1, count: 1 }], 'only neighbours');
    same(logic.groupHeights(null), []);
    assert.equal(logic.heightsText([19.5, 19.5, 29.3, 29.3, 39.5], 5), '19.5 mm (2), 29.3 mm (2), 39.5 mm');
    assert.equal(logic.heightsText([19.5, 19.5, 29.3, 29.3, 39.5], 8), '19.5 mm (2), 29.3 mm (2), 39.5 mm…',
        'more swaps than listed');
    assert.equal(logic.heightsText([1, 2, 3, 4], 4, 2), '1 mm, 2 mm…', 'more heights than shown');
    assert.equal(logic.heightsText([], 0), '');
});

/* ---------------------------------------------------------------- the report */
const PLAN = {
    filaments: 4, used: [1, 2, 3, 4], holds: 4, fits: true, layer_mm: 0.2, layers: 600, height_mm: 120,
    changes: 352, by_hand: 0, swap_heights_mm: [], first_load: [1, 2, 3, 4], layers_with_several: 300,
    by_height_only: false, notes: [], palette: 4, printer: 'Bambu Lab A1 mini', colour_system: 'AMS lite',
};

test('a plan that fits says so, with the automatic changes', () => {
    const said = logic.describePlan(PLAN, { unit: 'mm' });
    assert.equal(said.kind, 'fits');
    assert.equal(said.tone, 'good');
    assert.equal(said.headline, 'Fits your Bambu Lab A1 mini: 4 filaments, the printer holds 4.');
    same(said.lines, ['The filament changes about 352 times while it prints, all automatic.']);
    assert.match(said.about, /^An estimate, counted on the model standing as it is now \(0\.2 mm layers, 600 layers, 120 mm tall\)\./);
    assert.match(said.about, /slicer may order the colours differently/);
    assert.ok(!/centimetres/.test(said.about));
    assert.match(logic.describePlan(PLAN, { unit: 'cm' }).about, /made in centimetres, as set in Export file/);
    assert.equal(logic.describePlan({ ...PLAN, printer: undefined }).headline,
        'Fits your printer: 4 filaments, the printer holds 4.');
    assert.equal(logic.describePlan({ ...PLAN, printer: undefined }, { printer: 'Prusa CORE One' }).headline,
        'Fits your Prusa CORE One: 4 filaments, the printer holds 4.', 'named by the window when the plan is not');
});

test('a plan that does not fit counts the swaps, what to load and where they fall', () => {
    const said = logic.describePlan({ ...PLAN, filaments: 6, holds: 4, fits: false, by_hand: 8,
        swap_heights_mm: [19.5, 19.5, 29.3, 29.3, 39.5, 41, 50, 60], first_load: [2, 1, 3, 4], palette: 6 });
    assert.equal(said.kind, 'swaps');
    assert.equal(said.tone, 'warn');
    assert.equal(said.headline, '6 filaments, your printer holds 4: about 8 spool swaps by hand.');
    assert.equal(said.lines[0], 'Load filaments 2, 1, 3, 4 to start.');
    assert.equal(said.lines[1], 'Swaps at 19.5 mm (2), 29.3 mm (2), 39.5 mm, 41 mm, 50 mm, 60 mm.', 'all of them: not "first"');
    assert.match(said.lines[2], /Reduce to 4 colours to print with none\./);

    const many = logic.describePlan({ ...PLAN, filaments: 6, holds: 4, fits: false, by_hand: 340,
        swap_heights_mm: Array.from({ length: 50 }, (_, i) => i + 1) });
    assert.equal(many.tone, 'bad');
    assert.match(many.lines[1], /^First swaps at 1 mm, 2 mm, .* 8 mm…$/);
    assert.match(many.lines[2], /a lot of standing by the printer/);

    const one = logic.describePlan({ ...PLAN, filaments: 5, holds: 4, fits: false, by_hand: 1, swap_heights_mm: [30] });
    assert.match(one.headline, /about 1 spool swap by hand\.$/);
    assert.equal(one.lines[1], 'The swap is at 30 mm.');
});

test('24 filaments on a printer holding 4: the swaps, said the same way as for 6', () => {
    const said = logic.describePlan({ ...PLAN, filaments: 24, holds: 4, fits: false, by_hand: 21, palette: 24,
        swap_heights_mm: [12.7, 15.1, 17.7, 20.3, 22.7, 25.3, 30.3, 32.9, 35.5, 38.1], first_load: [1, 6, 10, 15] });
    assert.equal(said.kind, 'swaps');
    assert.equal(said.tone, 'warn', '21 swaps is still a handful');
    assert.equal(said.headline, '24 filaments, your printer holds 4: about 21 spool swaps by hand.');
    assert.equal(said.lines[0], 'Load filaments 1, 6, 10, 15 to start.');
    assert.match(said.lines[1], /^First swaps at 12\.7 mm, .* 32\.9 mm…$/);
    assert.equal(said.lines[2], 'The print stops at each one for a spool to be swapped. Reduce to 4 colours to print with none.');
    const fits = logic.describePlan({ ...PLAN, filaments: 32, holds: 32, fits: true, changes: 900, palette: 32 });
    assert.equal(fits.headline, 'Fits your Bambu Lab A1 mini: 32 filaments, the printer holds 32.');
});

test('one filament, each layer one colour: a pause at each height in the slicer', () => {
    const said = logic.describePlan({ ...PLAN, filaments: 3, holds: 1, fits: false, by_hand: 3, changes: 3,
        swap_heights_mm: [10, 20.5, 31], first_load: [2], by_height_only: true, layers_with_several: 0 });
    assert.equal(said.kind, 'pause');
    assert.equal(said.headline, 'Your printer holds one filament, and each layer of this model is one colour, '
        + 'so the colour changes 3 times at set heights.');
    assert.equal(said.lines[0], 'In the slicer, add a filament change (pause) at each of these heights in the '
        + 'layer slider: 10 mm, 20.5 mm, 31 mm.');
    assert.equal(said.lines[1], 'Load filament 2 to start.');

    const long = logic.describePlan({ ...PLAN, filaments: 3, holds: 1, fits: false, by_hand: 60,
        swap_heights_mm: Array.from({ length: 50 }, (_, i) => i + 1), first_load: [1], by_height_only: true });
    assert.match(long.lines[0], /: 1 mm, 2 mm, .* 50 mm, and 10 more after those\.$/, 'every listed height, then how many more');
});

test('one filament with several colours on a layer is honestly not practical', () => {
    const said = logic.describePlan({ ...PLAN, filaments: 4, holds: 1, fits: false, by_hand: 412,
        layers_with_several: 120, by_height_only: false, first_load: [1] });
    assert.equal(said.kind, 'impractical');
    assert.equal(said.tone, 'bad');
    assert.equal(said.headline, 'Not practical by hand: about 412 spool swaps, some in the middle of a layer.');
    assert.match(said.lines[0], /^120 layers of this model have more than one colour/);
    assert.match(said.lines[1], /printer that holds several filaments/);
    assert.equal(logic.describePlan({ ...PLAN, filaments: 2, holds: 1, fits: false, by_hand: 4,
        layers_with_several: 1 }).tone, 'warn', 'a handful is said as a handful');
});

test('one filament on the model, unused filaments and the engine\'s notes', () => {
    const one = logic.describePlan({ ...PLAN, filaments: 1, used: [2], changes: 0, palette: 3 });
    assert.equal(one.kind, 'one');
    assert.match(one.headline, /never changes/);
    assert.equal(one.about, '', 'nothing to estimate');
    const spare = logic.describePlan({ ...PLAN, filaments: 3, palette: 5 });
    assert.ok(spare.lines.includes('Only 3 of the 5 filaments show on the model.'));
    same(logic.describePlan({ ...PLAN, notes: ['This model is only 2 mm tall.'] }).notes, ['This model is only 2 mm tall.']);
    assert.equal(logic.describePlan({ ...PLAN, changes: 1 }).lines[0],
        'The filament changes about once while it prints, all automatic.');
});

/* ---------------------------------------------------------------- load your printer */
// As engine/slots.py load_plan answers for one of My printers (an X1 Carbon with an AMS)
// whose spools are white PLA, green PETG, near-black and red, painting filaments 1-4.
const LOAD_MINE = {
    kind: 'ams_chain', unit: 'AMS', holds: 4, spools_known: true, units_needed: 1, later: [],
    counts: { ready: 2, close: 1, load: 0, replace: 1 },
    rows: [
        { slot: 1, label: 'AMS 1, slot 1', filament: 2, hex: '#ffffff', name: 'white', action: 'ready',
            spool: { hex: '#FFFFFF', material: 'PLA' }, distance: 0 },
        { slot: 2, label: 'AMS 1, slot 2', filament: 4, hex: '#1e5bc6', name: 'blue', action: 'replace',
            spool: { hex: '#2E9E44', material: 'PETG' }, distance: null },
        { slot: 3, label: 'AMS 1, slot 3', filament: 1, hex: '#1a1a1a', name: 'black', action: 'close',
            spool: { hex: '#2a2a35' }, distance: 0.08 },
        { slot: 4, label: 'AMS 1, slot 4', filament: 3, hex: '#d22b2b', name: 'red', action: 'ready',
            spool: { hex: '#c8302a' }, distance: 0.019 },
    ],
};
const LOAD_UNKNOWN = {
    kind: 'ams_chain', unit: 'AMS', holds: 4, spools_known: false, units_needed: 1, later: [],
    counts: { ready: 0, close: 0, load: 4, replace: 0 },
    rows: [1, 2, 3, 4].map(n => ({ slot: n, label: `AMS 1, slot ${n}`, filament: n, hex: '#808080',
        name: 'grey', action: 'load', spool: null, distance: null })),
};

test('colours are named as the engine names them', () => {
    // Checked against engine/filament_colours.py name_of for 3,000 random colours.
    assert.equal(logic.colourWord('#000000'), 'black');
    assert.equal(logic.colourWord('#FFFFFF'), 'white');
    assert.equal(logic.colourWord('#2E9E44'), 'green');
    assert.equal(logic.colourWord('#1e5bc6'), 'blue');
    assert.equal(logic.colourWord('#203040'), 'black', 'a dark slate is black');
    assert.equal(logic.colourWord('#555555'), 'dark grey');
    assert.equal(logic.colourWord('#5c4033'), 'dark brown');
    assert.equal(logic.colourWord('#ffc0cb'), 'light pink');
    assert.equal(logic.colourWord('#808080'), 'grey');
    assert.equal(logic.colourWord('2e9d4b'), 'green', 'no # is still a colour');
    assert.equal(logic.colourWord('red'), '', 'not a colour: no name');
    assert.equal(logic.colourWord(null), '');
});

test('grams read as people read them', () => {
    assert.equal(logic.grams(83.4), '83 g');
    assert.equal(logic.grams(4.24), '4.2 g');
    assert.equal(logic.grams(0.66), '0.7 g');
    assert.equal(logic.grams(0.05), '0.05 g');
    assert.equal(logic.grams(0.004), 'under 0.01 g');
    assert.equal(logic.grams(0), '0 g');
    assert.equal(logic.grams('x'), '0 g');
    assert.equal(logic.grams(1234), '1,234 g');
});

test('with the spools known, each slot says what to do there', () => {
    const said = logic.describeLoad(LOAD_MINE, { mine: true, nickname: 'Shed X1', spoolsListed: 4, canOpen: true });
    assert.equal(said.title, 'Load your printer');
    same(said.rows.map(r => [r.filament, r.label]), [[2, 'AMS 1, slot 1'], [4, 'AMS 1, slot 2'],
        [1, 'AMS 1, slot 3'], [3, 'AMS 1, slot 4']], 'in slot order, numbered as the slicer numbers them');
    same(said.rows.map(r => r.chip.text), ['Already loaded', 'Swap out the green PETG spool',
        'Near shade loaded — check it', 'Already loaded']);
    same(said.rows.map(r => r.chip.tone), ['good', '', 'warn', 'good']);
    assert.equal(said.rows[1].chip.spoolHex, '#2e9e44', 'the spool there, for its swatch');
    assert.equal(said.rows[1].hex, '#1e5bc6', 'the filament wanted');
    assert.match(said.rows[2].chip.title, /^The black spool in this slot is close to this colour\. Check it/);
    assert.equal(said.summary, '2 already loaded, 1 near shade to check, 1 to swap.');
    assert.equal(said.hint, '', 'nothing more to ask for');
    assert.equal(said.action, null);
    assert.equal(said.later, '');
    assert.equal(said.compact, false);

    const all = logic.describeLoad({ ...LOAD_MINE, counts: { ready: 4, close: 0, load: 0, replace: 0 },
        rows: LOAD_MINE.rows.map(r => ({ ...r, action: 'ready' })) }, { mine: true, spoolsListed: 4 });
    assert.equal(all.summary, 'Everything is already loaded.');

    const bare = logic.describeLoad({ ...LOAD_MINE, rows: [{ ...LOAD_MINE.rows[1], spool: { hex: 'nonsense' } }] },
        { mine: true, spoolsListed: 1 });
    assert.equal(bare.rows[0].chip.text, 'Swap out the spool there', 'a spool of no colour is not named');
    const empty = logic.describeLoad({ ...LOAD_MINE, rows: [{ ...LOAD_MINE.rows[1], action: 'load', spool: null }] },
        { mine: true, spoolsListed: 1 });
    assert.equal(empty.rows[0].chip.text, 'Load this colour');
});

test('with the spools not known, one hint instead of a chip on every row', () => {
    const said = logic.describeLoad(LOAD_UNKNOWN, { canOpen: true });
    assert.ok(said.rows.every(r => r.chip === null), 'no guessing what is loaded');
    assert.match(said.hint, /^Choose one of My printers with its spools listed, in slot order/);
    same(said.action, { act: 'open', label: 'Open My printers' });
    assert.equal(said.summary, '');
    assert.equal(logic.describeLoad(LOAD_UNKNOWN, {}).action, null, 'no My printers to open: no button');

    // One of mine with no spools listed: every slot is to load, and it says how to list them.
    const none = logic.describeLoad({ ...LOAD_UNKNOWN, spools_known: true }, { mine: true, nickname: 'Shed X1',
        spoolsListed: 0, canOpen: true });
    assert.ok(none.rows.every(r => r.chip.text === 'Load this colour'));
    assert.match(none.hint, /^List the spools loaded in Shed X1, in slot order/);
    same(none.action, { act: 'edit', label: 'Add its spools' });
});

test('filaments left off the printer, more units, many slots and nothing to list', () => {
    assert.equal(logic.describeLoad({ ...LOAD_UNKNOWN, later: [5] }).later,
        'Filament 5 is not loaded at the start: you swap it in by hand when the printer pauses and asks for it.');
    assert.equal(logic.describeLoad({ ...LOAD_UNKNOWN, later: [5, 6, 7] }).later,
        'Filaments 5, 6 and 7 are not loaded at the start: you swap them in by hand when the printer pauses and asks for them.');
    assert.equal(logic.describeLoad({ ...LOAD_UNKNOWN, units_needed: 2 }).summary, 'Uses 2 AMS units.');
    const many = { ...LOAD_UNKNOWN, rows: Array.from({ length: 12 }, (_, i) => ({ ...LOAD_UNKNOWN.rows[0], slot: i + 1, filament: i + 1 })) };
    assert.equal(logic.describeLoad(many).compact, true, 'past eight slots the list goes tight');
    assert.equal(logic.describeLoad({ ...LOAD_UNKNOWN, rows: [] }), null);
    assert.equal(logic.describeLoad(null), null);
    assert.equal(logic.describeLoad({ kind: 'single', holds: 1, spools_known: false,
        rows: [{ slot: 1, label: 'The spool holder', filament: 2, hex: '#000000', action: 'load' }] }), null,
    'one spool holder: the report already says which to load');
    assert.ok(logic.describeLoad({ kind: 'single', holds: 1, spools_known: true,
        rows: [{ slot: 1, label: 'The spool holder', filament: 2, hex: '#000000', action: 'ready', spool: { hex: '#000000' } }] }),
    'but one of mine can say it is already loaded');
});

/* ---------------------------------------------------------------- purge */
const PALETTE = [{ slot: 1, hex: '#1a1a1a', name: 'black' }, { slot: 2, hex: '#ffffff', name: 'white' },
    { slot: 3, hex: '#d22b2b', name: 'red' }, { slot: 4, hex: '#1e5bc6', name: 'blue' }];
const PURGE = { kind: 'flush', changes: 23, mm3: 8601.1, grams: 10.7, each_g: 0.464, tower_layers: 40, tower_mm: 8,
    pairs: [{ from: 1, to: 2, count: 10, mm3: 530.9, grams: 6.58 }, { from: 2, to: 1, count: 10, mm3: 214.6, grams: 2.66 }],
    notes: ['Each change is priced by its two colours: a pale colour after a dark one flushes the most.', 'Second.'] };

test('the purge: how much in all, the costliest pair in words, and the first note', () => {
    const said = logic.describePurge(PURGE, PALETTE);
    assert.equal(said.line, 'Changes throw away about 11 g (23 changes).');
    assert.equal(said.most.text, 'Most from black → white: 10 × 0.7 g');
    same(said.most.from, { filament: 1, hex: '#1a1a1a', name: 'black' });
    assert.equal(said.most.to.hex, '#ffffff');
    assert.equal(said.note, PURGE.notes[0]);

    const one = logic.describePurge({ ...PURGE, changes: 1, grams: 0.6,
        pairs: [{ from: 1, to: 2, count: 1, grams: 0.6 }] }, PALETTE);
    assert.equal(one.line, 'Changes throw away about 0.6 g (1 change).');
    assert.equal(one.most.text, 'All from black → white: 1 × 0.6 g', 'the only pair is all of it');

    const unnamed = logic.describePurge({ ...PURGE, pairs: [{ from: 7, to: 2, count: 3, grams: 1.5 }] }, PALETTE);
    assert.equal(unnamed.most.from.name, 'filament 7', 'a filament the palette lacks is still said');
});

test('tool changes barely purge, and no changes says nothing', () => {
    const said = logic.describePurge({ kind: 'toolchanger', changes: 40, grams: 0.7, pairs: PURGE.pairs, notes: [] }, PALETTE);
    assert.equal(said.line, 'Tool changes barely purge: about 0.7 g in all (40 changes).');
    assert.equal(said.most, null);
    assert.equal(said.note, '');
    assert.equal(logic.describePurge({ ...PURGE, changes: 0 }, PALETTE), null);
    assert.equal(logic.describePurge(null), null);
});

/* ---------------------------------------------------------------- spools as filaments I own */
const MINE = { id: 'my|abc', name: 'Shed X1', mine: true, technology: 'fdm' };
const SPOOLS = [{ hex: '#FFFFFF', material: 'PLA' }, { hex: '#2E9E44' }, { hex: '#ffffff' }, { hex: 'bad' }, { hex: '#1A1A1A' }];

test('the spools of one of mine become the filaments owned, each colour once', () => {
    same(logic.ownedFromSpools(SPOOLS), ['#ffffff', '#2e9e44', '#1a1a1a']);
    same(logic.ownedFromSpools(SPOOLS, 2), ['#ffffff', '#2e9e44'], 'no more than there is room for');
    same(logic.ownedFromSpools(null), []);
});

test('the Use the spools button shows only for one of mine with spools, and says when it is done', () => {
    const b = logic.spoolsButton(MINE, SPOOLS, ['#ff0000'], true);
    assert.equal(b.show, true);
    assert.equal(b.label, 'Use my loaded spools');
    assert.match(b.title, /loaded in Shed X1/);
    assert.equal(b.disabled, false);
    assert.match(b.title, /^Replaces the list below with the 3 colours loaded in Shed X1/);
    const done = logic.spoolsButton(MINE, SPOOLS, ['#1A1A1A', '#ffffff', '#2e9e44'], true);
    assert.equal(done.disabled, true, 'already that list');
    assert.match(done.title, /already is the spools/);
    assert.equal(logic.spoolsButton(MINE, SPOOLS, ['#1a1a1a', '#ffffff', '#2e9e44'], false).disabled, false,
        'the list without "only these" ticked is not done yet');
    assert.equal(logic.spoolsButton({ ...MINE, mine: false }, SPOOLS, [], false).show, false, 'not one of mine');
    assert.equal(logic.spoolsButton(MINE, [], [], false).show, false, 'no spools listed');
    assert.equal(logic.spoolsButton({ ...MINE, technology: 'resin' }, SPOOLS, [], false).show, false);
    assert.equal(logic.spoolsButton(null, SPOOLS, [], false).show, false);
});

/* ---------------------------------------------------------------- open in slicer */
const SLICERS = [
    { id: 'bambu', name: 'Bambu Studio', kind: 'fdm', format: '3mf' },
    { id: 'orca', name: 'OrcaSlicer', kind: 'fdm', format: '3mf' },
    { id: 'chitubox', name: 'CHITUBOX', kind: 'resin', format: 'stl' },
];

test('slicers are labelled, resin ones said to be resin', () => {
    assert.equal(logic.slicerLabel(SLICERS[0]), 'Bambu Studio');
    assert.equal(logic.slicerLabel(SLICERS[2]), 'CHITUBOX (resin)');
});

test('the slicer offered suits the printer, and remembers the last choice of that kind', () => {
    assert.equal(logic.slicerKind({ technology: 'resin', painted: true }), 'resin', 'the printer decides');
    assert.equal(logic.slicerKind({ technology: 'fdm' }), 'fdm');
    assert.equal(logic.slicerKind({ painted: true }), 'fdm', 'paint wants a filament slicer');
    assert.equal(logic.slicerKind({}), '');

    assert.equal(logic.pickSlicer(SLICERS, { kind: 'fdm' }), 'bambu');
    assert.equal(logic.pickSlicer(SLICERS, { kind: 'fdm', remembered: 'orca' }), 'orca');
    assert.equal(logic.pickSlicer(SLICERS, { kind: 'resin', remembered: 'orca' }), 'chitubox');
    assert.equal(logic.pickSlicer(SLICERS, { kind: 'fdm', remembered: 'chitubox' }), 'bambu');
    assert.equal(logic.pickSlicer(SLICERS, { kind: '', remembered: 'chitubox' }), 'chitubox', 'nothing says: as last time');
    assert.equal(logic.pickSlicer(SLICERS.slice(0, 2), { kind: 'resin' }), 'bambu', 'none of that kind: still something');
    assert.equal(logic.pickSlicer(SLICERS, { kind: 'fdm', remembered: 'gone' }), 'bambu', 'uninstalled since');
    assert.equal(logic.pickSlicer([], { kind: 'fdm' }), '');
});

test('"Put my list back" stands while the list is what the spools made it', () => {
    const after = ['#FF0000', '#00ff00'];
    assert.equal(logic.spoolsUndoStands(['#ff0000', '#00FF00'], after), true, 'case and the tick do not matter');
    assert.equal(logic.spoolsUndoStands(['#ff0000', '#00ff01'], after), false, 'a swatch nudged by hand');
    assert.equal(logic.spoolsUndoStands(['#ff0000'], after), false, 'a colour removed');
    assert.equal(logic.spoolsUndoStands([], []), false);
    assert.equal(logic.spoolsUndoStands(null, after), false);
});
