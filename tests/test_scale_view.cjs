/*
 * The Fix scale card (ui/js/scale.js): what it says about the size, which fix it offers
 * first, and the size the model would become. The guess itself is the engine's
 * (engine/units.py); the card must show it first and never invent one.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const source = fs.readFileSync(path.join(__dirname, '../ui/js/scale.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} }, console });
vm.runInContext(source, context);
const logic = context.window.meshwrightScale.logic;

// As engine/units.py fix_words says them in English.
const FIXES = [
    { key: 'm', label: 'It was made in metres', short: 'made in metres', if_label: 'If it was made in metres', factor: 1000 },
    { key: 'in', label: 'It was made in inches', short: 'made in inches', if_label: 'If it was made in inches', factor: 25.4 },
    { key: 'cm', label: 'It was made in centimetres', short: 'made in centimetres', if_label: 'If it was made in centimetres', factor: 10 },
    { key: 'mm-from-cm', label: 'It is 10 times too large', short: '10 times too large', if_label: 'If it is 10 times too large', factor: 0.1 },
    { key: 'mm-from-in', label: 'It is 25.4 times too large (inches read as mm)', short: '25.4 times too large',
        if_label: 'If it is 25.4 times too large (inches read as mm)', factor: 1 / 25.4 },
    { key: 'mm-from-m', label: 'It is 1000 times too large', short: '1000 times too large', if_label: 'If it is 1000 times too large', factor: 0.001 },
];
const fix = key => FIXES.find(f => f.key === key);
const info = over => ({ success: true, dimensions_mm: [1.8, 1.2, 0.6], largest_mm: 1.8, looks_wrong: true,
    suggestions: [{ ...fix('in'), largest_mm: 45.7 }],
    fixes: FIXES, ...over });

test('sizes read cleanly', () => {
    assert.equal(logic.dims([1.8, 1.2, 0.6]), '1.8 × 1.2 × 0.6 mm');
    assert.equal(logic.dims([45.72, 30.48, 15.24]), '45.7 × 30.5 × 15.2 mm');
    assert.equal(logic.dims([1800, 900, 300]), '1800 × 900 × 300 mm');
    assert.equal(logic.dims(null), '–');
    assert.deepEqual([...logic.after([1, 2, 3], 10)], [10, 20, 30]);
    assert.equal(logic.after([1, 2, 3], 0), null);
});

test('factors read the way people say them', () => {
    assert.equal(logic.factorText(10), '×10');
    assert.equal(logic.factorText(25.4), '×25.4');
    assert.equal(logic.factorText(0.1), '÷10');
    assert.equal(logic.factorText(1 / 25.4), '÷25.4');
    assert.equal(logic.factorText(0.001), '÷1000');
});

test('the likely fix comes first, marked, and is chosen when the size looks wrong', () => {
    const { list, chosen } = logic.options(info());
    assert.equal(list[0].value, 'in');
    assert.equal(list[0].label, 'Likely: made in inches (×25.4)', '"likely" comes first, where a narrow select cannot cut it off');
    assert.equal(list[1].label, 'Made in metres (×1000)');
    assert.equal(list.find(o => o.value === 'mm-from-in').label, '25.4 times too large (÷25.4)');
    assert.equal(chosen, 'in');
    assert.equal(list[list.length - 1].value, 'other', '"another amount" is always last');
    assert.equal(list.filter(o => o.likely).length, 1);
});

test('a believable size offers centimetres by default and calls nothing likely', () => {
    const { list, chosen } = logic.options(info({ looks_wrong: false, suggestions: [],
        dimensions_mm: [40, 30, 20], largest_mm: 40 }));
    assert.equal(chosen, 'cm');
    assert.equal(list.some(o => o.likely), false);
    // The engine still lists units that would land in the usual range (40 mm in cm is
    // 400 mm); a believable model must not be told one of them is "likely".
    const fine = logic.options(info({ looks_wrong: false, dimensions_mm: [40, 30, 20], largest_mm: 40,
        suggestions: [{ ...fix('cm'), largest_mm: 400 }] }));
    assert.equal(fine.list.some(o => o.likely || /likely/i.test(o.label)), false);
    assert.equal(fine.chosen, 'cm');
});

test('the card says what the size is, and when it cannot be millimetres, what it probably is', () => {
    const wrong = logic.verdict(info());
    assert.equal(wrong.warn, true);
    assert.match(wrong.text, /^Now 1\.8 × 1\.2 × 0\.6 mm\. That is very small for a print/);
    assert.match(wrong.text, /If it was made in inches, it is 45\.7 mm along its longest side\./);
    const big = logic.verdict(info({ dimensions_mm: [1800, 900, 300], largest_mm: 1800,
        suggestions: [{ ...fix('mm-from-cm'), largest_mm: 180 }] }));
    assert.match(big.text, /very large for a print/);
    assert.match(big.text, /If it is 10 times too large, it is 180 mm/);
    const fine = logic.verdict(info({ looks_wrong: false, dimensions_mm: [40, 30, 20], largest_mm: 40 }));
    assert.equal(fine.warn, false);
    assert.match(fine.text, /believable size in millimetres/);
    assert.equal(logic.verdict(null).text, 'Open a model to see its size.');
});
