/*
 * Use CMYK in Colour printing (ui/js/mix.js): the badge beside each colour, the recipe
 * in words, the summary line, the inks that are remembered and sent, and which colour
 * the viewport draws each filament in for the Asked, Ideal and Out of reach views.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../ui/js/mix.js'), 'utf8');
const context = vm.createContext({ window: {}, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightMix;
const plain = v => JSON.parse(JSON.stringify(v));   // out of the vm context, so arrays compare as arrays
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

const CMYWK = [
    { hex: '#009BC3', name: 'Cyan', code: 'C' }, { hex: '#C9378C', name: 'Magenta', code: 'M' },
    { hex: '#F6B921', name: 'Yellow', code: 'Y' }, { hex: '#E4E4E5', name: 'White', code: 'W' },
    { hex: '#252E2E', name: 'Black', code: 'K' },
];
// What mix_preview sends back for a painted model of four filaments (engine/cmyk/plan.py).
const MIX = {
    inks: CMYWK, candidates: 45, merged: 1, limit: 6, out_of_gamut: 2, out_of_gamut_share: 0.3, worst: 16.5,
    palette: new Array(44).fill({ parts: [[0, 1]], label: 'C', hex: '#009BC3', lab: [59, -19, -30], layers: 1 }),
    colours: [
        { slot: 1, asked: '#519E5F', label: 'C1 : Y1', parts: [[0, 1], [2, 1]], hex: '#519E5F', delta_e: 0.2, out_of_gamut: false, share: 0.5 },
        { slot: 2, asked: '#FAFAFA', label: 'W', parts: [[3, 1]], hex: '#E4E4E5', delta_e: 4.6, out_of_gamut: false, share: 0.2 },
        { slot: 3, asked: '#22CC22', label: 'C1 : Y1', parts: [[0, 1], [2, 1]], hex: '#519E5F', delta_e: 16.5, out_of_gamut: true, share: 0.22 },
        { slot: 4, asked: '#2222DD', label: 'C1 : K1', parts: [[0, 1], [4, 1]], hex: '#2A4C58', delta_e: 15.4, out_of_gamut: true, share: 0.08 },
    ],
};
const PALETTE = [
    { slot: 1, hex: '#519e5f', name: 'green', share: 0.5 }, { slot: 2, hex: '#fafafa', name: 'white', share: 0.2 },
    { slot: 3, hex: '#22cc22', name: 'green', share: 0.22 }, { slot: 4, hex: '#2222dd', name: 'blue', share: 0.08 },
];

/* ---------------------------------------------------------------- the badge */
test('the badge says matches up to 2.3, close up to 6, out of reach past it, with ΔE beside the word', () => {
    same(logic.badge(0.4, false).tone, 'good');
    assert.equal(logic.badge(0.4, false).text, 'matches, ΔE 0.4');
    assert.equal(logic.badge(2.3, false).tone, 'good', '2.3 itself still matches');
    assert.equal(logic.badge(2.4, false).tone, 'near');
    assert.equal(logic.badge(6, false).text, 'close, ΔE 6.0');
    assert.equal(logic.badge(6.1).tone, 'far', 'past the limit with no verdict from the engine');
    const far = logic.badge(11.6, true);
    assert.equal(far.word, 'out of reach');
    assert.equal(far.text, 'out of reach, ΔE 11.6');
    assert.match(far.title, /^Can't be mixed from these filaments: the nearest mix is off by ΔE 11\.6/);
    assert.equal(logic.badge(5.96, true).tone, 'far', 'the engine judges before rounding: its verdict wins');
});

/* ---------------------------------------------------------------- the recipe */
test('a recipe reads as layers, in the order they are printed', () => {
    assert.equal(logic.recipeInWords([[0, 1], [2, 1]], CMYWK), '1 layer of Cyan, then 1 of Yellow, repeated.');
    assert.equal(logic.recipeInWords([[0, 1], [2, 3]], CMYWK), '1 layer of Cyan, then 3 of Yellow, repeated.');
    assert.equal(logic.recipeInWords([[1, 3], [3, 1]], CMYWK), '3 layers of Magenta, then 1 of White, repeated.');
    assert.equal(logic.recipeInWords([[0, 1], [1, 1], [2, 1]], CMYWK),
        '1 layer of Cyan, 1 of Magenta, then 1 of Yellow, repeated.');
    assert.equal(logic.recipeInWords([[4, 1]], CMYWK), 'Black on its own, no mixing.');
    assert.equal(logic.recipeInWords([[0, 1]], [{ hex: '#ff0000', name: 'red', code: 'R' }]), 'Red on its own, no mixing.',
        'a name the engine gave is written as a name');
    assert.equal(logic.recipeInWords([], CMYWK), '');
});

test('a colour\'s tooltip says the recipe, what it prints as and how near that is', () => {
    const said = logic.describeColour(MIX.colours[2], CMYWK);
    assert.match(said, /^C1 : Y1: 1 layer of Cyan, then 1 of Yellow, repeated\. Prints as #519E5F where you asked for #22CC22\./);
    assert.match(said, /Can't be mixed from these filaments/);
});

/* ---------------------------------------------------------------- the summary */
test('the summary counts the colours that can be mixed and says how much of the surface cannot', () => {
    const said = logic.summary(MIX, PALETTE);
    assert.equal(said.line, '2 of 4 colours can be mixed from 5 filaments; 2 (30% of the surface) are out of reach.');
    assert.equal(said.tone, 'far');
    assert.match(said.small, /^44 recipes from these 5 filaments \(1 more looked the same as another, so it was left out\)\./);
    assert.match(said.small, /ΔE is how different two colours look/);
});

test('the summary follows the surface the model has now, not the one asked about', () => {
    // Undo changed how much each covers, not the colours: the answer still stands.
    const now = PALETTE.map(e => (e.slot === 4 ? { ...e, share: 0.004 } : e.slot === 3 ? { ...e, share: 0.0 } : e));
    assert.equal(logic.summary(MIX, now).line,
        '2 of 4 colours can be mixed from 5 filaments; 2 (0.4% of the surface) are out of reach.');
    // A share it does not know is left out rather than guessed.
    assert.equal(logic.summary(MIX, []).line, '2 of 4 colours can be mixed from 5 filaments; 2 are out of reach.');
});

test('the summary has words for all, none, one and one out of reach', () => {
    const only = (colours, extra = {}) => ({ ...MIX, ...extra, colours });
    const good = MIX.colours.slice(0, 2);
    assert.equal(logic.summary(only(good), PALETTE).line, 'All 2 colours can be mixed from 5 filaments.');
    assert.equal(logic.summary(only(good), PALETTE).tone, 'good');
    assert.equal(logic.summary(only([MIX.colours[0]]), PALETTE).line, 'The one colour can be mixed from 5 filaments.');
    assert.equal(logic.summary(only(MIX.colours.slice(2)), PALETTE).line,
        'None of the 2 colours can be mixed from these 5 filaments; the nearest mixes are off by up to ΔE 16.5.');
    assert.equal(logic.summary(only(MIX.colours.slice(1, 4)), PALETTE).line,
        '1 of 3 colours can be mixed from 5 filaments; 2 (30% of the surface) are out of reach.');
    assert.equal(logic.summary(only(MIX.colours.slice(0, 3)), PALETTE).line,
        '2 of 3 colours can be mixed from 5 filaments; 1 (22% of the surface) is out of reach.');
    assert.equal(logic.summary(only([MIX.colours[2]], { merged: 0, palette: [1, 2] }), PALETTE).small.slice(0, 31),
        '2 recipes from these 5 filament', 'nothing merged: nothing said about it');
});

/* ---------------------------------------------------------------- the inks */
test('remembered inks are cleaned: bad colours dropped, at most nine, never fewer than two', () => {
    same(logic.cleanInks(null), logic.DEFAULT_INKS);
    same(logic.cleanInks(['#FF0000']), logic.DEFAULT_INKS, 'one ink cannot mix: the defaults');
    same(logic.cleanInks(['#FF0000', 'red', { hex: '#0000ff', name: '  Blue  ', code: 'b!' }, 7]),
        [{ hex: '#ff0000' }, { hex: '#0000ff', name: 'Blue', code: 'B' }]);
    assert.equal(logic.cleanInks(new Array(12).fill('#123456')).length, 9);
    assert.equal(logic.DEFAULT_INKS.map(i => i.code).join(''), 'CMYWK');
    same(logic.DEFAULT_INKS.map(i => i.hex), CMYWK.map(i => i.hex.toLowerCase()), 'the engine\'s own defaults');
});

test('an ink can be changed, added up to nine, removed down to two, and reset', () => {
    const changed = logic.setInk(logic.DEFAULT_INKS, 0, '#1E5BC6');
    same(changed[0], { hex: '#1e5bc6' }, 'a new colour loses the old name: the engine names it');
    same(changed.slice(1), logic.DEFAULT_INKS.slice(1));
    same(logic.setInk(changed, 0, '#009BC3')[0], { hex: '#009bc3', name: 'Cyan', code: 'C' },
        'back to a shipped colour: its name and letter come back');
    same(logic.setInk(changed, 9, '#ffffff'), changed, 'no such ink: nothing changes');
    same(logic.setInk(changed, 1, 'pink'), changed);
    assert.equal(logic.DEFAULT_INKS[0].hex, '#009bc3', 'the defaults themselves are never changed');

    let inks = logic.DEFAULT_INKS;
    const added = logic.addInk(inks);
    same(added[5], { hex: '#d22b2b' });
    while (inks.length < 9) inks = logic.addInk(inks);
    assert.equal(new Set(inks.map(i => i.hex)).size, 9, 'each one added is a colour not loaded yet');
    assert.equal(logic.addInk(inks), null, 'nine is the most');

    let few = logic.removeInk(logic.DEFAULT_INKS, 4);
    same(few.map(i => i.code), ['C', 'M', 'Y', 'W']);
    few = logic.removeInk(logic.removeInk(few, 0), 0);
    assert.equal(few.length, 2);
    assert.equal(logic.removeInk(few, 0), null, 'two is the fewest that mix');

    assert.ok(logic.isDefault(logic.cleanInks(logic.DEFAULT_INKS)));
    assert.ok(logic.isDefault(CMYWK), 'upper or lower case, the same colours');
    assert.ok(!logic.isDefault(changed));
    assert.ok(!logic.isDefault(few));
});

test('the inks are sent with colour, name and letter; blank ones are named by the engine', () => {
    same(logic.toSend([{ hex: '#FF0000' }, { hex: '#00ff00', name: 'Lime', code: 'L' }]),
        [{ hex: '#ff0000', name: '', code: '' }, { hex: '#00ff00', name: 'Lime', code: 'L' }]);
    assert.equal(logic.inksKey(CMYWK), logic.inksKey(logic.DEFAULT_INKS), 'the key ignores case');
});

/* ---------------------------------------------------------------- answers and the viewport */
test('an answer counts only for the colours it was about', () => {
    assert.equal(logic.answerKey(MIX), logic.coloursKey(PALETTE));
    const recoloured = PALETTE.map(e => (e.slot === 2 ? { ...e, hex: '#ff00ff' } : e));
    assert.notEqual(logic.answerKey(MIX), logic.coloursKey(recoloured));
    assert.notEqual(logic.answerKey(MIX), logic.coloursKey(PALETTE.slice(0, 3)), 'merged: one fewer');
    assert.equal(logic.coloursKey(PALETTE.map(e => ({ ...e, share: 0 }))), logic.coloursKey(PALETTE),
        'only the colours count: undo that moved paint keeps the same answer');
});

test('the viewport shows mixes only while mixing is on, in sight, painted and up to date', () => {
    const all = { on: true, open: true, painted: true, fresh: true };
    assert.equal(logic.effectiveView('ideal', all), 'ideal');
    assert.equal(logic.effectiveView('reach', all), 'reach');
    for (const off of ['on', 'open', 'painted', 'fresh']) {
        assert.equal(logic.effectiveView('ideal', { ...all, [off]: false }), 'asked', off);
    }
    assert.equal(logic.effectiveView('sideways', all), 'asked');
});

test('Ideal draws each filament in its mix; Out of reach marks the far ones and fades the rest', () => {
    assert.equal(logic.viewPalette(PALETTE, MIX, 'asked'), PALETTE, 'Asked is the paint\'s own palette, untouched');
    const ideal = logic.viewPalette(PALETTE, MIX, 'ideal');
    same(ideal.map(e => e.hex), ['#519e5f', '#e4e4e5', '#519e5f', '#2a4c58']);
    same(ideal.map(e => e.slot), [1, 2, 3, 4]);
    assert.equal(ideal[0].name, 'green', 'only the colour changes');
    assert.equal(PALETTE[2].hex, '#22cc22', 'the palette it was given is not changed');

    const reach = logic.viewPalette(PALETTE, MIX, 'reach', { warn: '#E5534B', dim: '#808080', fade: 0.5 });
    same(reach.map(e => e.hex), [logic.blend('#519e5f', '#808080', 0.5), logic.blend('#e4e4e5', '#808080', 0.5), '#e5534b', '#e5534b']);
    assert.equal(logic.blend('#000000', '#ffffff', 0.5), '#808080');
    assert.equal(logic.blend('#102030', '#ffffff', 0), '#102030');
    assert.equal(logic.blend('nope', '#ffffff', 0.5), '#808080');

    // A filament the answer does not cover keeps its own colour.
    const more = [...PALETTE, { slot: 5, hex: '#123456', share: 0 }];
    assert.equal(logic.viewPalette(more, MIX, 'ideal')[4].hex, '#123456');
});

test('the line under the view switch says what the model shows', () => {
    assert.equal(logic.viewHint('asked', 2), 'The model shows the colours it is painted with.');
    assert.match(logic.viewHint('ideal', 0), /really print as.*predicted from measured prints/);
    assert.equal(logic.viewHint('reach', 2), 'Red marks the 2 colours these filaments can\'t mix; the rest are greyed out.');
    assert.equal(logic.viewHint('reach', 1), 'Red marks the 1 colour these filaments can\'t mix; the rest are greyed out.');
    assert.match(logic.viewHint('reach', 0), /^Every colour can be mixed/);
});
