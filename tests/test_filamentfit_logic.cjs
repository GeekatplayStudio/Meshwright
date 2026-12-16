/*
 * "For my model" in the filament guide (ui/js/filamentfit.js): what is kept for a printer,
 * and how a kind, a product and the open model are put in words.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const context = vm.createContext({ window: {}, console });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/filamentfit.js'), 'utf8'), context);
const { logic } = context.window.meshwrightFilamentFit;
const same = (actual, expected) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected);

test('a limit is kept for its own printer, and an empty one goes back to the maker', () => {
    let raw = logic.keep(null, 'a|b', 'nozzle_max', 280);
    raw = logic.keep(raw, 'c|d', 'enclosure', 'open');
    same(logic.kept(raw, 'a|b'), { nozzle_max: 280 });
    same(logic.kept(raw, 'c|d'), { enclosure: 'open' });
    raw = logic.keep(raw, 'a|b', 'nozzle_max', '');
    same(JSON.parse(raw), { 'c|d': { enclosure: 'open' } });
});

test('a damaged store is an empty one', () => {
    for (const raw of ['{', '[]', 'null', '7', null]) {
        same(logic.kept(raw, 'a|b'), {});
        same(JSON.parse(logic.keep(raw, 'a|b', 'bed_max', 90)), { 'a|b': { bed_max: 90 } });
    }
    same(logic.kept('{"a|b":{"speed":3}}', 'a|b'), {});
});

test('a number may have a comma, and an empty box is no number', () => {
    assert.equal(logic.number('70,5'), 70.5);
    assert.equal(logic.number(' 70 '), 70);
    assert.equal(logic.number(''), null);
    assert.equal(logic.number('warm'), null);
});

const KIND = {
    id: 'petg', name: 'PETG', varies: ['heat'], counts: { fits: 1, care: 2, no: 1 },
    reasons: [{ level: 'fits', why: 'Takes knocks well.' }, { level: 'care', why: 'Yours is open.' }],
    products: [{}, {}, {}, {}],
};

test('a kind says how many of its products are in its group', () => {
    assert.equal(logic.count(KIND, 'fits'), '1 of 4 products fits');
    assert.equal(logic.count(KIND, 'care'), '2 of 4 products fit with care');
    assert.equal(logic.count(KIND, 'no'), 'None of 4 products fits');
    assert.equal(logic.count({ ...KIND, products: [] }, 'care'), 'No product held');
    assert.equal(logic.varies(KIND, 'fits'), 'The others differ in: heat.');
    assert.equal(logic.varies({ varies: [] }, 'care'), '');
});

test('only what decides is shown first, and a product shows only what is its own', () => {
    same(logic.deciding(KIND, 'care'), ['Yours is open.']);
    same(logic.deciding(KIND, 'fits'), []);
    const product = { reasons: [...KIND.reasons, { level: 'care', why: 'It softens at 69 °C.' }, { level: 'fits', why: 'Hot enough.' }] };
    same(logic.own(product, KIND), ['It softens at 69 °C.']);
    assert.equal(logic.full({ maker: 'Anycubic', name: 'Anycubic PETG' }), 'Anycubic PETG');
    assert.equal(logic.full({ maker: 'Sunlu', name: 'PETG' }), 'Sunlu PETG');
});

test('the model is told in plain facts, with what could not be measured', () => {
    assert.match(logic.model(null)[0], /No model is open/);
    const m = { size_mm: [160, 80, 40], parts: 1, fits_plate: true, thin: false };
    same(logic.model(m), ['Your model is 160 × 80 × 40 mm.', 'It fits the plate.']);
    assert.match(logic.model({ ...m, fits_plate: false, build_mm: [100, 100, 100] }).join(' '), /does not fit the plate \(100 × 100 × 100 mm\)/);
    assert.match(logic.model({ ...m, thin: null }).join(' '), /could not be measured/);
    assert.match(logic.model({ ...m, thin: true, thin_share: 0.034, thin_below_mm: 0.8 }).join(' '), /Walls under 0\.8 mm cover 3 %/);
    assert.equal(logic.unknown([]), '');
    assert.match(logic.unknown(['enclosure', 'bed_max']), /enclosure, bed, hottest/);
});
