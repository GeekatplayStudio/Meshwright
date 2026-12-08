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

const source = fs.readFileSync(path.join(__dirname, '../ui/js/filaments.js'), 'utf8');
const context = vm.createContext({ window: {}, console });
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
    same(logic.countChoices(64, 4, 0), { choices: [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16], top: 16, more: false },
        'never past the 16 Meshwright can make');
    same(logic.countChoices(4, 99, 0).top, 16);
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
    assert.equal(logic.clampCount(40), 16);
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
