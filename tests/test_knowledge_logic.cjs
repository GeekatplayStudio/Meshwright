/*
 * The filament and resin guide (ui/js/knowledge.js): how a figure is written, what the
 * lists show for a search, and which rows of a comparison are shown.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');     // English, as the window starts

const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/knowledge.js'), 'utf8'), context);
const { logic } = context.window.meshwrightKnowledge;
const value = (...a) => logic.value(...a).replace(/\u00a0/g, ' ');      // the unit never wraps onto its own line
const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);

const C = { key: 'nozzle_temp', unit: '°C', group: 'printing' };
const MPA = { key: 'tensile_max', unit: 'MPa', group: 'strength', test: true };

test('a figure is written with its unit, spread and range', () => {
    assert.equal(value({ value: 49.8, pm: 0.4 }, MPA), '49.8 ± 0.4 MPa');
    assert.equal(value({ min: 190, max: 230 }, C), '190 to 230 °C');
    assert.equal(value({ min: 700 }, { unit: '%' }), '700 % or more');
    assert.equal(value({ max: 80 }, { unit: 'mm/s' }), '80 mm/s or less');
    assert.equal(value({ value: 2300 }, MPA), '2,300 MPa');
    assert.equal(value({ value: 0 }, C), '0 °C');
    assert.equal(value({ text: 'recommended' }, {}), 'recommended');
    assert.equal(value({ text: '1.75, 2.85' }, { unit: 'mm' }), '1.75, 2.85 mm');
    assert.equal(value({ text: '1.75 mm, or 2.85 mm to order' }, { unit: 'mm' }), '1.75 mm, or 2.85 mm to order');
    assert.equal(value({ text: '1.75 mm ± 0.05' }, { unit: 'mm' }), '1.75 mm ± 0.05');
    assert.equal(logic.number(1e12), '10^12');
    assert.equal(logic.number(2.5e7), '2.5 × 10^7');
});

test('a test result says what was tested, and says when the test is not named', () => {
    assert.equal(logic.how({ test: 'ISO 527', direction: 'flat', specimen: 'printed' }, MPA), 'ISO 527 · printed lying flat');
    assert.equal(logic.how({ specimen: 'moulded', state: 'dry' }, MPA), 'test not named · moulded · dry');
    assert.equal(logic.how({ min: 1 }, C), '');
});

const TYPES = [
    { id: 'pla', name: 'PLA', family: 'PLA', form: 'filament', summary: 'easy', good_for: ['toys'] },
    { id: 'pei', name: 'PEI', family: 'Very high heat', form: 'filament', also: ['Ultem 9085'], summary: 'aircraft' },
    { id: 'resin-clear', name: 'Clear resin', family: 'Resin', form: 'resin', summary: 'see-through' },
];
const byId = Object.fromEntries(TYPES.map(t => [t.id, t]));
const PRODUCTS = [{ id: 'a', name: 'Galaxy', type: 'pla', maker: 'm', form: 'filament', figures: [] },
    { id: 'b', name: 'X9', type: 'pei', maker: 'n', form: 'filament', figures: [] }];
const MAKERS = { m: { id: 'm', name: 'Maker One' }, n: { id: 'n', name: 'Other' } };

test('the guide finds a kind by its other names and what it is good for', () => {
    same(logic.families(TYPES, { search: 'ultem' }).map(f => f.types.map(t => t.id)), [['pei']]);
    same(logic.families(TYPES, { search: 'TOYS' }).map(f => f.name), ['PLA']);
    same(logic.families(TYPES, { form: 'resin' }).map(f => f.name), ['Resin']);
    same(logic.families(TYPES, { search: 'nothing' }), []);
});

test('products are found by maker, name and kind, and by every filter at once', () => {
    const ids = f => logic.products(PRODUCTS, byId, MAKERS, f).map(p => p.id);
    same(ids({}), ['a', 'b']);
    same(ids({ search: 'maker galaxy' }), ['a']);
    same(ids({ search: 'ultem' }), ['b']);
    same(ids({ maker: 'm', type: 'pei' }), []);
});

test('ticking adds, ticking again takes out, and there is a limit', () => {
    same(logic.toggle([], 'a'), { ids: ['a'], full: false });
    same(logic.toggle(['a', 'b'], 'a'), { ids: ['b'], full: false });
    const many = Array.from({ length: logic.MOST }, (_, i) => `p${i}`);
    same(logic.toggle(many, 'x'), { ids: many, full: true });
    same(logic.kept('["a","gone"]', PRODUCTS), ['a']);
    same(logic.kept('not json', PRODUCTS), []);
});

test('the comparison can be cut down to rows with two figures that compare', () => {
    const ok = { state: 'ok', figures: [{ value: 1 }] }, different = { state: 'different', figures: [{ value: 2 }] };
    const result = { rows: [{ field: 'nozzle_temp', cells: [ok, ok] }, { field: 'tensile_max', cells: [different, different] }] };
    const groups = [['strength', 'Strength'], ['printing', 'Printing']];
    same(logic.table(result, [C, MPA], groups).map(g => g.group), ['Strength', 'Printing']);
    same(logic.table(result, [C, MPA], groups, true).map(g => g.group), ['Printing']);
});

test('the page has every part the script looks for', () => {
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    const js = fs.readFileSync(path.join(__dirname, '../ui/js/knowledge.js'), 'utf8');
    for (const [, id] of js.matchAll(/\$\('(\w+)'\)/g)) assert.ok(html.includes(`id="${id}"`), id);
});
