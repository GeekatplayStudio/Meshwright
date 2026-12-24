/*
 * Export file and a full-colour paint (ui/js/mix.js exportAsk): before a 3MF is saved
 * of a model painted in full colour, Export asks whether to save it for mixing (Export
 * full colour), reduce it, or save a plain 3MF; and the engine's refusal of more than
 * 32 colours brings up the same question rather than a line in the status bar. Then how
 * the page is wired to it (app.js, colour.js, index.html).
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
// The window's words: English, as in the window with no other language chosen.
const i18n = require('../ui/js/i18n.js');

const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(read('ui/js/mix.js'), context);
const { logic } = context.window.meshwrightMix;
const plain = v => JSON.parse(JSON.stringify(v));

const CMYWK = [
    { hex: '#009bc3', name: 'Cyan', code: 'C' }, { hex: '#c9378c', name: 'Magenta', code: 'M' },
    { hex: '#f6b921', name: 'Yellow', code: 'Y' }, { hex: '#e4e4e5', name: 'White', code: 'W' },
    { hex: '#252e2e', name: 'Black', code: 'K' },
];
const palette = n => Array.from({ length: n }, (_, i) => ({ slot: i + 1, hex: '#808080', name: 'grey', share: 1 / n }));
const fullPaint = (n, inks = CMYWK) => ({ mode: 'full', palette: palette(n), inks });
const filamentPaint = n => ({ mode: 'families', palette: palette(n) });
// The engine's refusal as the window gets it: known by its code and its numbers, since its
// words are in the person's language.
const REFUSAL = {
    error: 'This model has 41 colours, more than the 32 filaments a 3MF can hold. Use Export full colour '
        + 'under Full colour to print them by mixing, or reduce the colours to 32 or fewer.',
    code: 'engine.service.too_many_filaments', params: { colours: 41, most: 32 },
};
const ids = ask => plain(ask.actions).map(a => a.id);
const primary = ask => plain(ask.actions).filter(a => a.primary).map(a => a.id);

test('a full-colour paint of 32 colours or fewer: Export full colour first, a plain 3MF still possible', () => {
    const ask = logic.exportAsk({ format: '3mf', paint: fullPaint(12) });
    assert.equal(ask.ask, true);
    assert.equal(ask.kind, 'full');
    assert.equal(ask.colours, 12);
    assert.equal(ask.title, 'Save the full-colour model?');
    assert.deepEqual(ids(ask), ['full', 'plain', 'cancel']);
    assert.deepEqual(primary(ask), ['full'], 'Export full colour is the button the keyboard starts on');
    assert.deepEqual(plain(ask.actions).map(a => a.label), ['Export full colour', 'Save a plain 3MF', 'Cancel']);
    assert.deepEqual(plain(ask.body), [
        'This model is painted in full colour: 12 colours, each mixed from your filaments '
            + '(cyan, magenta, yellow, white and black).',
        'A plain 3MF would ask for 12 separate spools. Export full colour saves it so the slicer mixes them.',
    ]);
});

test('a full-colour paint of more than 32: Reduce to 32 colours instead of a plain 3MF', () => {
    const ask = logic.exportAsk({ format: '3mf', paint: fullPaint(41) });
    assert.equal(ask.ask, true);
    assert.equal(ask.kind, 'full');
    assert.equal(ask.colours, 41);
    assert.equal(ask.max, 32);
    assert.deepEqual(ids(ask), ['full', 'reduce', 'cancel'], 'a plain 3MF of 41 is not offered: the engine refuses it');
    assert.deepEqual(primary(ask), ['full']);
    assert.equal(plain(ask.actions)[1].label, 'Reduce to 32 colours');
    assert.match(ask.body[1], /holds at most 32, so it cannot take all 41\./);
    assert.match(ask.body[2], /means 32 spools\.$/, 'what reducing costs is said beside it');
});

test('exactly 32 is still a plain 3MF; 33 is not', () => {
    assert.deepEqual(ids(logic.exportAsk({ format: '3mf', paint: fullPaint(32) })), ['full', 'plain', 'cancel']);
    assert.deepEqual(ids(logic.exportAsk({ format: '3mf', paint: fullPaint(33) })), ['full', 'reduce', 'cancel']);
});

test('a filament paint of more than 32 (one the engine would refuse): reduce, there is nothing to mix', () => {
    const ask = logic.exportAsk({ format: '3mf', paint: filamentPaint(40) });
    assert.equal(ask.ask, true);
    assert.equal(ask.kind, 'over');
    assert.equal(ask.title, 'Too many colours for a 3MF');
    assert.deepEqual(ids(ask), ['reduce', 'cancel']);
    assert.deepEqual(primary(ask), ['reduce']);
    assert.ok(!ask.body.join(' ').includes('mix'), 'no talk of mixing for a paint that is not mixed');
});

test('a filament paint of 32 or fewer, or no paint, saves without a question', () => {
    assert.equal(logic.exportAsk({ format: '3mf', paint: filamentPaint(4) }).ask, false);
    assert.equal(logic.exportAsk({ format: '3mf', paint: filamentPaint(32) }).ask, false);
    assert.equal(logic.exportAsk({ format: '3mf', paint: null }).ask, false);
    assert.equal(logic.exportAsk({ format: '3mf' }).ask, false);
    assert.equal(logic.exportAsk().ask, false);
    assert.equal(logic.exportAsk({ format: '3mf', paint: fullPaint(0) }).ask, false, 'a paint of no colours');
});

test('other formats never ask: OBJ keeps the colours as it did, STL and the rest have none for a slicer', () => {
    for (const format of ['stl', 'obj', 'obj_colours', 'obj_quads', 'ply', 'off', 'glb', 'gltf']) {
        assert.equal(logic.exportAsk({ format, paint: fullPaint(41) }).ask, false, format);
        assert.equal(logic.exportAsk({ format, paint: fullPaint(8) }).ask, false, format);
    }
    assert.equal(logic.exportAsk({ format: '3MF', paint: fullPaint(8) }).ask, true, 'the format in capitals');
});

test('the engine refusing a 3MF asks the same question, with its own count', () => {
    const ask = logic.exportAsk({ format: '3mf', paint: fullPaint(41), ...REFUSAL });
    assert.deepEqual(plain(ask), plain(logic.exportAsk({ format: '3mf', paint: fullPaint(41) })));
    // The panel had not caught up with the paint: the engine's numbers are used.
    const blind = logic.exportAsk({ format: '3mf', paint: null, ...REFUSAL });
    assert.equal(blind.ask, true);
    assert.equal(blind.kind, 'full');
    assert.equal(blind.colours, 41);
    assert.deepEqual(ids(blind), ['full', 'reduce', 'cancel']);
    assert.match(blind.body[0], /41 colours, each mixed from your filaments\.$/, 'no inks named when none are known');
    // A paint the panel knows is not full colour: reduce only.
    assert.deepEqual(ids(logic.exportAsk({ format: '3mf', paint: filamentPaint(41), ...REFUSAL })), ['reduce', 'cancel']);
    // engine/service.py's own id for it, with the count as its plural message names it.
    const asIds = logic.exportAsk({ format: '3mf', paint: null, error: REFUSAL.error,
        code: 'engine.service.export.too_many_colours', params: { count: 41, n: 41, most: 32 } });
    assert.deepEqual(plain(asIds), plain(blind));
});

test('any other failure is not this question: it is shown as the engine said it', () => {
    assert.equal(logic.exportAsk({ format: '3mf', paint: fullPaint(41), error: 'The disk is full.' }).ask, false);
    assert.equal(logic.exportAsk({ format: '3mf', paint: fullPaint(8), error: 'Permission denied' }).ask, false);
    // Another refusal with a code of its own, and the same words in another language: not this question.
    assert.equal(logic.exportAsk({ format: '3mf', paint: fullPaint(41), error: 'x', code: 'engine.service.no_colours' }).ask, false);
    assert.equal(logic.exportAsk({ format: '3mf', paint: fullPaint(8), error: REFUSAL.error }).ask, false,
        'the words alone are not the refusal');
});

test('the filaments are named as the paint has them', () => {
    const tools = [{ name: 'PLA Basic Cyan' }, { name: 'PLA Basic Magenta' }, { name: 'Yellow' }];
    assert.match(logic.exportAsk({ format: '3mf', paint: fullPaint(5, tools) }).body[0],
        /\(PLA Basic Cyan, PLA Basic Magenta and yellow\)\.$/);
    assert.match(logic.exportAsk({ format: '3mf', paint: fullPaint(5, []) }).body[0], /from your filaments\.$/);
    assert.match(logic.exportAsk({ format: '3mf', paint: fullPaint(1) }).body[0], /: 1 colour, /);
    assert.match(logic.exportAsk({ format: '3mf', paint: fullPaint(1) }).body[1], /1 separate spool\./);
});

test('the count is the engine\'s and colour.js\'s 32, passed in rather than guessed', () => {
    const ask = logic.exportAsk({ format: '3mf', paint: fullPaint(20), max: 16 });
    assert.deepEqual(ids(ask), ['full', 'reduce', 'cancel']);
    assert.equal(plain(ask.actions)[1].label, 'Reduce to 16 colours');
    assert.match(read('ui/js/colour.js'), /max: MAX_COUNT \}\)/, 'colour.js asks with its MAX_COUNT');
});

/* ---------------------------------------------------------------- the page */
test('Export asks before sending a 3MF, and again when the engine refuses', () => {
    const app = read('ui/js/app.js');
    const fn = app.slice(app.indexOf('async function exportFile('), app.indexOf("$('btnExport').addEventListener('click'"));
    assert.ok(fn.length > 0, 'exportFile is wired to the button');
    assert.ok(fn.indexOf('colourExportAsk(format)') < fn.indexOf('export_model_file'), 'asked before the engine is');
    assert.match(fn, /colourExportAsk\(format, res\)/, 'the refusal brings up the same question, by its code');
    assert.match(app, /plain: \(\) => exportFile\(true\)/, 'Save a plain 3MF does not ask again');
    assert.match(app, /focus: !!a\.primary/, 'the primary button takes the keyboard');
});

test('colour.js runs the answers, and the dialog is a labelled dialog that Esc closes', () => {
    const colour = read('ui/js/colour.js');
    const face = colour.slice(colour.indexOf('window.meshwrightColour = {'));
    for (const name of ['exportAsk', 'exportFull', 'reduceTo']) assert.match(face, new RegExp(`\\b${name}\\b`), name);
    assert.match(colour, /const res = await exportMix\('full'\);/, 'the same save as the Full colour button');
    const html = read('ui/index.html');
    const tag = /<div class="modal hidden" id="modal"[^>]*>/.exec(html)[0];
    assert.match(tag, /role="dialog"/);
    assert.match(tag, /aria-modal="true"/);
    assert.match(tag, /aria-labelledby="modalTitle"/);
    assert.match(read('ui/js/app.js'), /else if \(!\$\('modal'\)\.classList\.contains\('hidden'\)\) closeModal\(\);/, 'Esc');
});
