/*
 * Two skins for Full colour (ui/js/mix.js backingChoice, whiteAndBlack, skinsLine): the
 * backing "White or black under each colour" ("matched": the colour outside, white or
 * black under it, then the inside) is the default for Bambu Studio's mixed filaments when
 * the tools hold a white and a black; a backing picked by hand is kept; the other methods
 * and the calibration card never send it and fall back to Auto; and after a save the
 * result box says what the parts are. Then how colour.js is wired to it.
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
    { hex: '#009bc3', code: 'C' }, { hex: '#c9378c', code: 'M' }, { hex: '#f6b921', code: 'Y' },
    { hex: '#e4e4e5', code: 'W' }, { hex: '#252e2e', code: 'K' },
];
const CMY = CMYWK.slice(0, 3);
const choose = (over = {}) => plain(logic.backingChoice({ saved: 'auto', chosen: false, method: 'mixed', inks: CMYWK, kind: 'full', ...over }));

/* ---------------------------------------------------------------- white and black */
test('the white and the black are picked as the engine picks them', () => {
    assert.deepEqual(plain(logic.whiteAndBlack(CMYWK)), { white: 3, black: 4, both: true });
    assert.deepEqual(plain(logic.whiteAndBlack(CMY)), { white: null, black: null, both: false });
    // No letters: the lightest above L* 80 and the darkest below L* 35.
    assert.deepEqual(plain(logic.whiteAndBlack([{ hex: '#009bc3' }, { hex: '#ffffff' }, { hex: '#111111' }])),
        { white: 1, black: 2, both: true });
    // A W that is not light is not the white; a K is the black whatever its colour.
    assert.deepEqual(plain(logic.whiteAndBlack([{ hex: '#777777', code: 'W' }, { hex: '#3355aa', code: 'K' }])),
        { white: null, black: 1, both: false });
    assert.equal(logic.whiteAndBlack([...CMY, { hex: '#e4e4e5', code: 'W' }]).both, false, 'white alone');
    assert.equal(logic.whiteAndBlack([...CMY, { hex: '#252e2e', code: 'K' }]).both, false, 'black alone');
    assert.equal(logic.whiteAndBlack(null).both, false);
    assert.equal(logic.whiteAndBlack(['#ffffff', '#000000']).both, true, 'plain hex strings too');
});

/* ---------------------------------------------------------------- the default */
test('Bambu mixed filaments with a white and a black tool: two skins by default', () => {
    const said = choose();
    assert.equal(said.value, 'matched');
    assert.equal(said.matched.enabled, true);
    assert.equal(said.matched.label, 'White or black under each colour');
    assert.equal(said.note, '');
    assert.equal(choose({ saved: undefined }).value, 'matched', 'nothing kept yet');
    assert.equal(choose({ saved: 'matched' }).value, 'matched');
});

test('a backing picked by hand is kept, Auto included', () => {
    assert.equal(choose({ saved: 'auto', chosen: true }).value, 'auto');
    assert.equal(choose({ saved: 'none', chosen: true }).value, 'none');
    assert.equal(choose({ saved: 'matched', chosen: true }).value, 'matched');
    // Kept before this choice existed: White, Black and None were never the default.
    assert.equal(choose({ saved: 'white' }).value, 'white');
    assert.equal(choose({ saved: 'black' }).value, 'black');
    assert.equal(choose({ saved: 'none' }).value, 'none');
});

/* ---------------------------------------------------------------- where it cannot be used */
test('the other methods never send it: Auto instead, and the option says why it is off', () => {
    for (const method of ['prusa', 'bands', 'dither']) {
        const quiet = choose({ method });
        assert.equal(quiet.value, 'auto', `${method}: the default`);
        assert.equal(quiet.note, '', `${method}: nothing to explain when it was not chosen`);
        assert.equal(quiet.matched.enabled, false);
        assert.equal(quiet.matched.label, 'White or black under each colour (Bambu Studio mixed filaments only)');
        const asked = choose({ method, saved: 'matched', chosen: true });
        assert.equal(asked.value, 'auto', `${method}: chosen, but not sent`);
        assert.equal(asked.note, 'White or black under each colour works with Bambu Studio mixed filaments only, so Auto is used.');
        assert.equal(choose({ method, saved: 'black', chosen: true }).value, 'black', 'the single backings still go');
    }
    assert.equal(choose({ method: 'nonsense' }).value, 'matched', 'an unknown method is mixed filaments, as cleanMethod says');
});

test('without both a white and a black tool: Auto, and how to get them', () => {
    const quiet = choose({ inks: CMY });
    assert.equal(quiet.value, 'auto');
    assert.equal(quiet.matched.enabled, false);
    assert.equal(quiet.matched.label, 'White or black under each colour (needs a white tool and a black tool)');
    const asked = choose({ inks: CMY, saved: 'matched', chosen: true });
    assert.equal(asked.value, 'auto');
    assert.match(asked.note, /needs a tool holding white and one holding black, so Auto is used\. Set them under What each tool holds\.$/);
    // While the printer's tools are read: not offered yet, and nothing said about it.
    const waiting = choose({ inks: null, saved: 'matched', chosen: true });
    assert.equal(waiting.value, 'auto');
    assert.equal(waiting.matched.enabled, false);
    assert.equal(waiting.note, '');
    assert.equal(choose({ inks: null }).value, 'auto');
});

test('the calibration card never takes two skins', () => {
    assert.equal(choose({ kind: 'card' }).value, 'auto', 'the default for the card stays Auto');
    const asked = choose({ kind: 'card', saved: 'matched', chosen: true });
    assert.equal(asked.value, 'auto');
    assert.equal(asked.note, logic.CARD_BACKING_NOTE);
    assert.equal(logic.CARD_BACKING_NOTE, 'The calibration card is backed with Auto: white or black under each colour is for the model only.');
    assert.equal(choose({ kind: 'card', saved: 'white', chosen: true }).value, 'white', 'a single backing still goes');
    assert.equal(choose({ kind: 'card', saved: 'auto', chosen: true }).value, 'auto');
});

test('the remembered settings keep it, and the hint says what it is', () => {
    assert.equal(logic.cleanExport({ backing: 'matched' }).backing, 'matched');
    const option = plain(logic.backingOptions()).find(o => o.value === 'matched');
    assert.equal(option.title, 'A second skin under the colours: white under the light ones, black under the dark. '
        + 'It can make pale colours a little brighter and dark ones a little deeper. Bambu Studio needs '
        + 'one setting changed; the steps after saving say which.');
    assert.match(logic.exportSettingsHint({ layer_mm: 0.12, first_layer_mm: 0.2, backing: 'matched' }, 'mixed'),
        /Backing: A second skin under the colours/);
});

/* ---------------------------------------------------------------- after the save */
const SKINS = { colour_mm: 0.8, backing_mm: 0.8, white_share: 0.58, inside: 'white', zone: 'black',
    white: { tool: 4, hex: '#e4e4e5', name: 'White' }, black: { tool: 5, hex: '#252e2e', name: 'Black' },
    parts: ['White backing and inside', 'Black backing'] };
const TWO = 'Saved as two parts: white under 58% of the surface and all through the inside, '
    + 'and black 1.6 mm deep under the other 42%.';

test('the parts in one line', () => {
    assert.equal(logic.skinsLine(SKINS), TWO);
    assert.equal(logic.skinsLine({ ...SKINS, white_share: 0.3, inside: 'black', zone: 'white' }),
        'Saved as two parts: black under 70% of the surface and all through the inside, '
        + 'and white 1.6 mm deep under the other 30%.');
    assert.equal(logic.skinsLine({ ...SKINS, colour_mm: 1, backing_mm: 1.2 }).includes('white 2.2 mm deep') ||
        logic.skinsLine({ ...SKINS, colour_mm: 1, backing_mm: 1.2 }).includes('black 2.2 mm deep'), true);
    assert.equal(logic.skinsLine({ ...SKINS, white_share: 1, zone: null }),
        'Saved as one part: white under all the colours and inside.');
    assert.equal(logic.skinsLine({ ...SKINS, white_share: 0.004, inside: 'black', zone: null }),
        'Saved as one part: black under all the colours and inside.');
    assert.equal(logic.skinsLine({ inside: 'grey' }),
        'Saved with white under the light colours and black under the dark.');
    assert.ok(!/three parts/.test(logic.skinsLine(SKINS)));
    assert.equal(logic.skinsLine(null), '');
    assert.equal(logic.skinsLine(undefined), '');
});

test('the result box says the parts where the backing line would be, not "No backing"', () => {
    const res = { success: true, method: 'mixed', path: 'D:/out/fox full colour.3mf', backing: null, skins: SKINS,
        filaments: [{ tool: 1, name: 'cyan' }, { tool: 4, name: 'white' }, { tool: 5, name: 'black' }],
        mixes: [{}, {}], slicer_steps: ['Open it.'] };
    const out = plain(logic.exportResult(res, 'full', 'matched'));
    assert.equal(out.title, 'Full-colour 3MF saved');
    assert.ok(out.lines.includes(TWO), out.lines.join(' | '));
    assert.ok(!out.lines.some(l => /^No backing/.test(l)), out.lines.join(' | '));
    assert.equal(out.lines.filter(l => l.startsWith('Saved as')).length, 1);
    // Without skins, as before.
    const single = plain(logic.exportResult({ ...res, skins: undefined }, 'full', 'auto'));
    assert.ok(single.lines.some(l => /^No backing/.test(l)));
    assert.ok(!single.lines.some(l => l.startsWith('Saved as')));
});

/* ---------------------------------------------------------------- the page */
test('colour.js sends the backing backingChoice gives, for the model and the card alike', () => {
    const colour = read('ui/js/colour.js');
    assert.match(colour, /backing_set: !!mixSaved\.backing_set/, 'a backing picked by hand is remembered as picked');
    assert.match(colour, /if \(key === 'backing'\) prefs\.mix\.backing_set = true;/);
    assert.match(colour, /const s = \{ \.\.\.L\.cleanExport\(prefs\.mix\), backing: backingNow\(kind\)\.value \};/,
        'exportMix sends the backing for its kind');
    assert.match(colour, /put\('selMixBacking', backing\.value\)/, 'the select shows what will be sent');
    assert.match(colour, /matchedOpt\.disabled = !backing\.matched\.enabled/);
});
