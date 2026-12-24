/*
 * Cost and time (ui/js/cost.js): the currency to start with, numbers as people read
 * them, how far off each may be in words, and what "Match my slicer" sends.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');     // English, as the window starts

const source = fs.readFileSync(path.join(__dirname, '../ui/js/cost.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightCost;
const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);

const RUB = '₽', GBP = '£', EUR = '€';

// What the engine sends (engine/cost.py estimate, plus the printer's name).
const FDM = {
    technology: 'fdm', material: 'PLA', density: 1.24, volume_cm3: 40.1, shell_cm3: 18.2, infill_cm3: 3.3,
    infill_percent: 15, grams: 26.7, metres: 8.96, changes: 0, purge_g_each: 0.3, purge_g: 0, total_g: 26.7,
    cost: 0.67, price_per_kg: 25, change_kind: 'single_nozzle', swap_seconds: 0, speed: 'fast', flow_mm3_s: 4,
    height_mm: 48.2, layer_mm: 0.2, layers: 241, seconds: 4800, duration: '1 h 20 min',
    band: { material: 0.25, time: 0.35 }, calibrated: false,
    notes: ['Supports are not counted: an overhanging model takes more.'], printer: 'Bambu Lab A1 mini',
};
const PAINTED = { ...FDM, changes: 352, purge_g: 105.6, total_g: 132.3, cost: 3.31, swap_seconds: 21120,
    seconds: 25920, duration: '7 h 12 min' };
const RESIN = {
    technology: 'resin', volume_cm3: 12.3, ml: 13.5, grams: 14.9, cost: null, price_per_litre: null,
    supports_share: 0.1, height_mm: 30, layer_mm: 0.05, layers: 600, seconds: 4200, duration: '1 h 10 min',
    band: { material: 0.15, time: 0.2 }, calibrated: false,
    notes: ['Printed solid. Hollowing a large model saves most of this resin.'], printer: 'Elegoo Saturn 4 Ultra',
};

test('fur explains the spool plan, mixed prices and first layer', () => {
    const fur = { first_layer_mm: .28, areas: [{ material: 'PETG', price_per_kg: 40 }],
        load: { rows: [{ label: 'Slot 2', name: 'Mane', hex: '#996633', filament: 2 }] } };
    const d = logic.describe({ ...FDM, fur }, { symbol: '$' });
    const figures = JSON.stringify(d.figures);
    assert.match(figures, /mixed filaments/);
    assert.match(figures, /body and fur spool prices/);
    assert.match(JSON.stringify(d), /0.28 mm first, then 0.2 mm/);
    assert.match(d.notes.join(' '), /Slot 2.*Mane.*filament 2/);
});

/* ---------------------------------------------------------------- the currency */
test('the currency starts from the language of the browser', () => {
    assert.equal(logic.currencyFor('ru-RU'), RUB);
    assert.equal(logic.currencyFor('ru'), RUB);
    assert.equal(logic.currencyFor('en-GB'), GBP);
    assert.equal(logic.currencyFor('en_GB'), GBP);
    for (const lang of ['de-DE', 'fr-FR', 'es-ES', 'it-IT', 'nl-NL', 'de-AT']) assert.equal(logic.currencyFor(lang), EUR, lang);
    assert.equal(logic.currencyFor('en-US'), '$');
    assert.equal(logic.currencyFor('ja-JP'), '$');
    assert.equal(logic.currencyFor(''), '$');
    assert.equal(logic.currencyFor(undefined), '$');
});

test('a typed symbol is trimmed and kept short', () => {
    assert.equal(logic.cleanSymbol('  kr '), 'kr');
    assert.equal(logic.cleanSymbol('dollars'), 'doll');
    assert.equal(logic.cleanSymbol(null), '');
});

/* ---------------------------------------------------------------- the inputs */
test('infill is a whole percentage, prices are positive or nothing', () => {
    assert.equal(logic.clampInfill(20), 20);
    assert.equal(logic.clampInfill('17.6'), 18);
    assert.equal(logic.clampInfill(150), 100);
    assert.equal(logic.clampInfill(''), 15, 'empty: the usual 15 %');
    assert.equal(logic.clampInfill(-5, 30), 30);
    assert.equal(logic.clampInfill(0), 0, 'hollow is allowed');
    assert.equal(logic.price('25'), 25);
    assert.equal(logic.price('24,99'), 24.99, 'a comma for the decimal point, as in Russian');
    assert.equal(logic.price(''), 0);
    assert.equal(logic.price('-3'), 0);
    assert.equal(logic.price('abc'), 0);
    assert.equal(logic.material('petg'), 'PETG');
    assert.equal(logic.material('wood'), 'PLA');
});

/* ---------------------------------------------------------------- numbers */
test('weights, lengths and volumes as people read them', () => {
    assert.equal(logic.grams(3.62), '3.6 g');
    assert.equal(logic.grams(36.4), '36 g');
    assert.equal(logic.grams(1423), '1.42 kg');
    assert.equal(logic.grams('x'), '?');
    assert.equal(logic.metres(0.452), '0.45 m');
    assert.equal(logic.metres(12.14), '12.1 m');
    assert.equal(logic.metres(212.4), '212 m');
    assert.equal(logic.ml(4.24), '4.2 ml');
    assert.equal(logic.ml(1250), '1,250 ml');
});

test('money carries its symbol where people put it', () => {
    assert.equal(logic.money(0.9, GBP), `${GBP}0.90`);
    assert.equal(logic.money(3.31, '$'), '$3.31');
    assert.equal(logic.money(45.5, RUB), `45.50 ${RUB}`);
    assert.equal(logic.money(1240.4, RUB), `1,240 ${RUB}`);
    assert.equal(logic.money(2, ''), '2.00');
    assert.equal(logic.money(null, '$'), '', 'no price, no money');
});

test('durations are worded as the engine words them', () => {
    assert.equal(logic.duration(20), '1 min', 'never "0 min"');
    assert.equal(logic.duration(7 * 60), '7 min');
    assert.equal(logic.duration(65 * 60), '1 h 05 min');
    assert.equal(logic.duration(21120), '5 h 52 min');
    assert.equal(logic.duration(27 * 3600), '1 d 3 h');
});

test('how far off a number may be is said in words', () => {
    assert.equal(logic.band(0.25), 'could be 25 % more or less');
    assert.equal(logic.band(0.1), 'could be 10 % more or less');
    assert.equal(logic.band(0), '');
});

/* ---------------------------------------------------------------- an estimate in words */
test('a filament estimate: grams and metres, money, time, each with its band beside it', () => {
    const d = logic.describe(FDM, { symbol: GBP, unit: 'mm' });
    same(d.figures.map(f => f.key), ['material', 'cost', 'time']);
    const [material, cost, time] = d.figures;
    assert.equal(material.value, '27 g');
    assert.equal(material.detail, '8.96 m of PLA');
    assert.equal(material.band, 'could be 25 % more or less');
    assert.equal(cost.value, `${GBP}0.67`);
    assert.equal(cost.detail, `at ${GBP}25.00 a kg`);
    assert.equal(cost.band, 'could be 25 % more or less', 'the money is as rough as the plastic');
    assert.equal(time.value, 'about 1 h 20 min');
    assert.equal(time.band, 'could be 35 % more or less');
    assert.match(time.detail, /241 layers, 0\.2 mm each; counted as a fast, modern printer/);
    assert.equal(d.changes, '', 'one filament: no changes line');
    same(d.notes, ['Supports are not counted: an overhanging model takes more.']);
    assert.equal(d.calibrated, false);
    assert.equal(d.calibration, 'Rough until you compare it with your slicer once.');
    assert.equal(d.noPrice, false);
    assert.equal(d.about, 'Counted for the Bambu Lab A1 mini, on the model as it stands now (48 mm tall).');
});

test('an older printer is said to be counted as one, beside the time', () => {
    const d = logic.describe({ ...FDM, speed: 'classic' }, { symbol: '$' });
    assert.match(d.figures.find(f => f.key === 'time').detail, /older, slower printer/);
});

test('no price: no money figure, and a line saying how to get one', () => {
    const d = logic.describe({ ...FDM, cost: null, price_per_kg: null }, { symbol: '$' });
    same(d.figures.map(f => f.key), ['material', 'time']);
    assert.equal(d.noPrice, true);
    assert.equal(d.priceHint, 'Type what a 1 kg spool costs you to see the money.');
});

test('a painted model: purge counted in the weight, and the changes said in one line', () => {
    const d = logic.describe(PAINTED, { symbol: '$' });
    const material = d.figures[0];
    assert.equal(material.value, '132 g', 'the whole weight, purge included');
    assert.equal(material.detail, '27 g in the model (8.96 m of PLA) and 106 g purged');
    assert.equal(d.changes, '352 filament changes: about 106 g purged and 5 h 52 min of swaps.');
    assert.equal(d.figures[2].value, 'about 7 h 12 min');
    const tool = logic.describe({ ...PAINTED, changes: 1, change_kind: 'toolchanger', purge_g: 0.05, swap_seconds: 8 });
    assert.equal(tool.changes, '1 filament change: about 0.1 g purged and 1 min of tool changes.');
});

test('a resin estimate: millilitres with supports, no infill or material', () => {
    const d = logic.describe(RESIN, { symbol: EUR });
    same(d.figures.map(f => f.key), ['material', 'time']);
    assert.equal(d.figures[0].label, 'Resin');
    assert.equal(d.figures[0].value, '14 ml');
    assert.equal(d.figures[0].detail, 'about 15 g, with 10 % added for supports');
    assert.equal(d.figures[0].band, 'could be 15 % more or less');
    assert.equal(d.figures[1].detail, '600 layers, 0.05 mm each', 'resin time is the layers, not the printer speed');
    assert.equal(d.priceHint, 'Type what a litre of resin costs you to see the money.');
    const priced = logic.describe({ ...RESIN, cost: 0.54, price_per_litre: 40 }, { symbol: EUR });
    assert.equal(priced.figures[1].value, `${EUR}0.54`);
    assert.equal(priced.figures[1].detail, `at ${EUR}40.00 a litre`);
});

test('calibrated: the narrower band, and it says whose slicer it follows', () => {
    const d = logic.describe({ ...FDM, calibrated: true, band: { material: 0.1, time: 0.15 } }, { symbol: '$' });
    assert.equal(d.figures[0].band, 'could be 10 % more or less');
    assert.equal(d.figures[2].band, 'could be 15 % more or less');
    assert.doesNotMatch(d.figures[2].detail, /counted as/, 'the slicer has replaced the guess about speed');
    assert.equal(d.calibration, 'Matched to what your slicer said for the Bambu Lab A1 mini.');
});

test('a model made in another unit says so', () => {
    const d = logic.describe(FDM, { symbol: '$', unit: 'cm' });
    assert.match(d.about, /Sized as made in centimetres, as set in Export file\.$/);
});

/* ---------------------------------------------------------------- Match my slicer */
test('what Match my slicer sends: grams and minutes, with plain errors', () => {
    same(logic.calibrationInput({ amount: '36.5', hours: '1', minutes: '20' }), { grams: 36.5, minutes: 80 });
    same(logic.calibrationInput({ amount: '', hours: '', minutes: '95' }), { grams: 0, minutes: 95 });
    same(logic.calibrationInput({ amount: '36,5' }), { grams: 36.5, minutes: 0 }, 'a decimal comma');
    same(logic.calibrationInput({ amount: '10', resin: true }), { grams: 11, minutes: 0 }, 'resin ml, sent as the engine weighs them');
    assert.match(logic.calibrationInput({}).error, /^Type the grams or the print time/);
    assert.match(logic.calibrationInput({ resin: true }).error, /^Type the resin or the print time/);
    assert.match(logic.calibrationInput({ amount: '-4' }).error, /plain numbers/);
    assert.match(logic.calibrationInput({ hours: 'two' }).error, /plain numbers/);
});

test('every word the card shows is plain ASCII apart from the currency symbols', () => {
    const d = logic.describe(PAINTED, { symbol: '$', unit: 'in' });
    const all = [d.changes, d.about, d.calibration, ...d.figures.flatMap(f => [f.label, f.value, f.detail, f.band])].join(' ');
    assert.match(all, /^[\x20-\x7e]*$/);
});
