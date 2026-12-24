/*
 * The window finds the card a refusal sends the person to (cut.js, hollow.js, plinth.js,
 * weld.js) by the card's own label, which the engine quotes from the same catalogue. Read in
 * Russian, the engine's Russian sentences must still find it; read in English, the English.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');
const en = require('../ui/locales/en.json');
const ru = require('../ui/locales/ru.json');

function logicOf(file, name, extra = []) {
    const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} }, console });
    for (const f of [...extra, file]) vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js', f), 'utf8'), context);
    return context.window[name].logic;
}

const cut = logicOf('cut.js', 'meshwrightCut');
const hollow = logicOf('hollow.js', 'meshwrightHollow', ['cost.js']);
const plinth = logicOf('plinth.js', 'meshwrightPlinth');
const weld = logicOf('weld.js', 'meshwrightWeld');

// Every form of an engine message, filled with something for each placeholder.
const said = (catalogue, key) => {
    const v = catalogue[key];
    return (typeof v === 'string' ? [v] : Object.values(v)).map(s => s.replace(/\{\w+\}/g, '3'));
};

function both(check) {
    for (const [language, catalogue] of [['ru', ru], ['en', en]]) {
        i18n.setCatalogue(language, catalogue, en);
        try { check(catalogue, language); } finally { i18n.setCatalogue('en', en); }
    }
}

test('a refusal that says to run Repair points at Repair in either language', () => both(c => {
    for (const key of ['engine.cut.open', 'engine.cut.faces_inwards']) {
        for (const s of said(c, key)) assert.equal(cut.suggestsRepair(s), true, `${key}: ${s}`);
    }
    for (const s of said(c, 'engine.weld.tangled_detail')) assert.equal(cut.suggestsRepair(s), true, s);
    assert.equal(cut.suggestsRepair(said(c, 'engine.cut.misses')[0]), false);
}));

test('hollowing sends the person to Repair or to Stand for printing in either language', () => both(c => {
    for (const s of said(c, 'engine.hollow_service.not_closed')) assert.equal(hollow.errorAction(s), 'repair', s);
    for (const s of said(c, 'engine.hollow.cups')) assert.equal(hollow.errorAction(s), 'stand', s);
    assert.equal(hollow.errorAction(said(c, 'engine.hollow_service.hollow_already')[0]), '');
}));

test('a plinth over overlapping parts points at the pieces card in either language', () => both(c => {
    const key = Object.keys(c).find(k => k.startsWith('engine.plinth') && /«Отдельные части»|\(Pieces\)/.test(
        typeof c[k] === 'string' ? c[k] : Object.values(c[k]).join(' ')));
    assert.ok(key, 'the engine names the card');
    for (const s of said(c, key)) assert.equal(plinth.errorAction(s), 'pieces', s);
}));

test('a weld too far for a bridge offers Move it closer in either language', () => both(c => {
    for (const key of ['engine.weld.too_far', 'engine.weld.through']) {
        for (const s of said(c, key)) {
            assert.equal(weld.suggestsMove(s, 'bridge'), true, s);
            assert.equal(weld.suggestsMove(s, 'move'), false, s);
        }
    }
    assert.equal(weld.suggestsMove(said(c, 'engine.weld.overlap')[0], 'bridge'), false);
}));
