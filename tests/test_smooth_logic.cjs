/*
 * The Smooth card (ui/js/smooth.js): what its settings send to the engine, and the line
 * under the button that says how far the surface moved. The figures are the engine's
 * (engine/mesh_smooth.py); the card must say them, never invent them.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const root = path.join(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'ui/js/smooth.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} }, console });
vm.runInContext(source, context);
const logic = context.window.meshwrightSmooth.logic;

test('the slider is a strength from 0.01 to 1, half when it says nothing', () => {
    assert.equal(logic.strength('50'), 0.5);
    assert.equal(logic.strength(1), 0.01);
    assert.equal(logic.strength(100), 1);
    assert.equal(logic.strength(250), 1);
    assert.equal(logic.strength(0), 0.01);
    assert.equal(logic.strength(''), 0.5);
    assert.equal(logic.strength('lots'), 0.5);
    assert.deepEqual([...logic.request('80', 1, 0)], [0.8, true, false]);
});

test('lengths read cleanly, small ones with enough figures to see', () => {
    assert.equal(logic.mm(0.21462), '0.215');
    assert.equal(logic.mm(0.004), '0.004');
    assert.equal(logic.mm(0.00042), '0.0004');
    assert.equal(logic.mm(1.5), '1.5');
    assert.equal(logic.mm(12.34), '12.3');
    assert.equal(logic.mm(undefined), '?');
});

test('the line says how far the surface moved, and the volume for a closed model', () => {
    const closed = { max_mm: 0.21462, mean_mm: 0.04433, relative_pct: 1.0731, volume_change_pct: -0.0001 };
    assert.equal(logic.line(closed),
        'The surface moved up to 0.215 mm (1.07% of its size), 0.044 mm on average · volume changed by 0.0001%');
    const open = { max_mm: 0.3, mean_mm: 0.05, relative_pct: 1.5, volume_change_pct: null };
    assert.equal(logic.line(open), 'The surface moved up to 0.3 mm (1.5% of its size), 0.05 mm on average');
    assert.equal(logic.line(null), '');
});

test('the card is in the page, in both languages, with every id the script uses', () => {
    const html = fs.readFileSync(path.join(root, 'ui/index.html'), 'utf8');
    for (const id of ['cardSmooth', 'sliderSmooth', 'smoothVal', 'chkSmoothSharp', 'chkSmoothBorders', 'btnSmooth', 'smoothResult']) {
        assert.ok(html.includes(`id="${id}"`), id);
    }
    assert.ok(html.indexOf('src="js/smooth.js"') > html.indexOf('src="js/app.js"'));
    for (const lang of ['en', 'ru']) {
        const words = JSON.parse(fs.readFileSync(path.join(root, `ui/locales/${lang}.json`), 'utf8'));
        for (const key of ['card.smooth.title', 'smooth.go', 'app.smooth.line', 'app.smooth.volume', 'app.smooth.status']) {
            assert.ok(words[key], `${lang}: ${key}`);
        }
    }
    assert.match(fs.readFileSync(path.join(root, 'app.py'), 'utf8'), /def smooth_surface\(/);
});
