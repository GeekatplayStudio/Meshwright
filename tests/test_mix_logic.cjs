/*
 * Full colour in Colour printing (ui/js/mix.js): the badge beside each colour, the recipe
 * in words, the summary line, the inks that are remembered and sent, and which colour
 * the viewport draws each filament in for the Asked, Ideal, Printed and Out of reach views,
 * the Printed view's bands, fade and distance, and calibrating to a printed card.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
// The window's words: English, as in the window with no other language chosen.
const i18n = require('../ui/js/i18n.js');

const source = fs.readFileSync(path.join(__dirname, '../ui/js/mix.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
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
    assert.equal(logic.viewHint('asked', 2), 'The model shows its own colours: the ones each mix aims for.');
    assert.match(logic.viewHint('ideal', 0), /really print as.*predicted from measured prints/);
    assert.equal(logic.viewHint('reach', 2), 'Red marks the 2 colours these filaments can\'t mix; the rest are greyed out.');
    assert.equal(logic.viewHint('reach', 1), 'Red marks the 1 colour these filaments can\'t mix; the rest are greyed out.');
    assert.match(logic.viewHint('reach', 0), /^Every colour can be mixed/);
});

/* ---------------------------------------------------------------- the printer's tools */
// What cmyk_tools sends for a seven-tool tool changer (the Bambu Lab P3C in printers.json).
const P3C = {
    count: 7,
    change: { kind: 'toolchanger', seconds: 6, purge_g: 0 },
    slots: [
        { role: 'colour', filament: 'cyan', hex: '#009BC3', code: 'C', nozzle_mm: 0.4 },
        { role: 'colour', filament: 'magenta', hex: '#C9378C', code: 'M', nozzle_mm: 0.4 },
        { role: 'colour', filament: 'yellow', hex: '#F6B921', code: 'Y', nozzle_mm: 0.4 },
        { role: 'colour', filament: 'white', hex: '#E4E4E5', code: 'W', nozzle_mm: 0.4 },
        { role: 'colour', filament: 'black', hex: '#252E2E', code: 'K', nozzle_mm: 0.4 },
        { role: 'support', nozzle_mm: 0.4 },
        { role: 'spare', filament: 'tpu' },
    ],
};
const AMS = { count: 4, change: { kind: 'single_nozzle', seconds: 90, purge_g: 0.6 },
    slots: P3C.slots.slice(0, 4).map(s => ({ role: s.role, hex: s.hex })) };

test('the four roles have plain names and say what they mean', () => {
    same(logic.roleOptions().map(o => o.value), ['colour', 'support', 'spare', 'off']);
    same(logic.roleOptions().map(o => o.label), ['Colour', 'Support', 'Spare', 'Off']);
    assert.match(logic.roleTitle('colour'), /mixed with the others/);
    assert.match(logic.roleTitle('spare'), /not used for mixing/);
});

test('with no printer, a resin printer or an older engine, the inks list is used and the card says why', () => {
    const none = logic.toolsSource(null);
    assert.equal(none.use, 'inks');
    assert.equal(none.link, 'Choose printer');
    assert.match(none.note, /^Choose your printer in Print check, and mixing uses the tools it has\./);
    const resin = logic.toolsSource({ id: 'elegoo-saturn', name: 'Elegoo Saturn 4', technology: 'resin' });
    assert.equal(resin.use, 'inks');
    assert.equal(resin.link, 'Change printer');
    assert.match(resin.note, /the Elegoo Saturn 4, prints in resin/);
    same(logic.toolsSource({ id: 'p3c', technology: 'fdm' }, { canAsk: false }), { use: 'inks', note: '', link: '' },
        'an engine without cmyk_tools: the inks, said nothing about');
    same(logic.toolsSource({ id: 'p3c', name: 'Bambu Lab P3C', technology: 'fdm' }), { use: 'tools', note: '', link: '' });
});

test('where the inks come from: the tools once read, the inks list otherwise', () => {
    const fdm = { id: 'p3c', name: 'P3C', technology: 'fdm', layer_mm: 0.2 };
    const tools = logic.cleanTools({ count: 2, slots: [{ role: 'colour', hex: '#009BC3' }, { role: 'colour', hex: '#C9378C' }] });
    const read = { printerId: 'p3c', tools, loading: false, saving: false, failed: false };
    assert.equal(logic.source(null, null).use, 'inks', 'no printer chosen');
    assert.equal(logic.source(fdm, read, { canAsk: false }).use, 'inks', 'an engine without cmyk_tools');
    assert.equal(logic.source({ ...fdm, technology: 'resin' }, read).use, 'inks');
    assert.equal(logic.source(fdm, null).use, 'wait', 'not read yet');
    assert.equal(logic.source(fdm, { ...read, printerId: 'other' }).use, 'wait', 'tools read for another printer');
    assert.equal(logic.source(fdm, { ...read, loading: true, tools: null }).use, 'wait');
    assert.equal(logic.source(fdm, { ...read, saving: true }).use, 'wait', 'a change is being kept');
    same(logic.source(fdm, { ...read, tools: null, failed: true }), { use: 'inks', note: '', link: '', failed: true });
    assert.equal(logic.source(fdm, read).use, 'tools');
    assert.equal(logic.source(fdm, read).tools, tools);
});

test('the source key changes with the printer, a tool, or an ink; not with a layer height', () => {
    const fdm = { id: 'p3c', technology: 'fdm', layer_mm: 0.2 };
    const tools = logic.cleanTools({ count: 2, slots: [{ role: 'colour', hex: '#009BC3' }, { role: 'colour', hex: '#C9378C' }] });
    const src = { use: 'tools', tools };
    const key = logic.sourceKey(src, fdm, []);
    assert.equal(logic.sourceKey(src, { ...fdm, layer_mm: 0.12 }, []), key,
        'the recipes do not depend on the printer\'s layer height: the mix is counted at the one chosen under Export the mix');
    assert.notEqual(logic.sourceKey(src, { ...fdm, id: 'mk4' }, []), key);
    assert.notEqual(logic.sourceKey({ use: 'tools', tools: logic.setSlotColour(tools, 1, '#f6b921') }, fdm, []), key);
    assert.equal(logic.sourceKey({ use: 'wait', tools }, fdm, []), 'wait', 'waiting matches no answer');
    const inks = [{ hex: '#009BC3' }, { hex: '#C9378C' }];
    assert.equal(logic.sourceKey({ use: 'inks' }, null, inks), `inks:${logic.inksKey(inks)}`);
    assert.notEqual(logic.sourceKey({ use: 'inks' }, null, [{ hex: '#009BC3' }, { hex: '#000000' }]),
        logic.sourceKey({ use: 'inks' }, null, inks));
});

test('the tools are cleaned for showing: colours lower case, unknown roles off, a colour tool always has a colour', () => {
    const t = logic.cleanTools(P3C);
    assert.equal(t.count, 7);
    same(t.change, { kind: 'toolchanger', seconds: 6, purge_g: 0 });
    assert.equal(t.slots[0].hex, '#009bc3');
    same(t.slots[6], { role: 'spare', filament: 'tpu' });
    const odd = logic.cleanTools({ count: 3, change: { kind: 'warp drive', seconds: -4 },
        slots: [{ role: 'colour', filament: 'magenta' }, { role: 'colour' }, { role: 'laser' }] });
    assert.equal(odd.slots[0].hex, '#c9378c', 'a named shipped filament gets its colour');
    assert.equal(odd.slots[1].hex, '#009bc3', 'no name: the first colour not used yet');
    assert.equal(odd.slots[2].role, 'off');
    same(odd.change, { kind: 'single_nozzle', seconds: 0, purge_g: 0 });
    assert.equal(logic.cleanTools(null), null);
    assert.equal(logic.cleanTools({ count: 4 }), null, 'no slots: nothing to show');
});

test('the tools key changes when a tool changes role, and ignores case', () => {
    const tpuMixed = logic.setSlotRole(P3C, 6, 'colour');
    assert.notEqual(logic.toolsKey(tpuMixed), logic.toolsKey(P3C));
    assert.equal(logic.toolsKey(logic.cleanTools(P3C)), logic.toolsKey(P3C), 'the key ignores case');
});

test('a tool\'s role and colour can be changed; the tools given are never changed', () => {
    const before = JSON.stringify(P3C);
    const off = logic.setSlotRole(P3C, 4, 'off');
    assert.equal(off.slots[4].role, 'off');
    assert.equal(off.slots[4].hex, '#252e2e', 'kept, so setting it back to Colour brings black back');
    same(logic.setSlotRole(off, 4, 'colour').slots[4], logic.cleanTools(P3C).slots[4]);
    const spareMixed = logic.setSlotRole(P3C, 6, 'colour').slots[6];
    same(spareMixed, { role: 'colour', hex: '#d22b2b' }, 'a spare made a colour gets one not loaded yet, and loses "tpu"');
    const amsSpare = logic.setSlotRole(logic.setSlotRole(AMS, 3, 'spare'), 3, 'colour');
    assert.equal(amsSpare.slots[3].hex, '#e4e4e5');
    const fewer = logic.setSlotRole({ ...AMS, slots: [{ role: 'off' }, ...AMS.slots.slice(1)] }, 0, 'colour');
    same(fewer.slots[0], { role: 'colour', hex: '#009bc3', filament: 'cyan', code: 'C' },
        'the free colour is a shipped one: its name and letter come with it');

    const blue = logic.setSlotColour(P3C, 0, '#1E5BC6');
    same(blue.slots[0], { role: 'colour', hex: '#1e5bc6', nozzle_mm: 0.4 }, 'a new colour is named by the engine');
    same(logic.setSlotColour(blue, 0, '#009bc3').slots[0], logic.cleanTools(P3C).slots[0], 'back to cyan: Cyan, C');
    same(logic.setSlotColour(P3C, 0, 'blue'), logic.cleanTools(P3C), 'not a colour: nothing changes');
    same(logic.setSlotRole(P3C, 9, 'off'), logic.cleanTools(P3C), 'no such tool: nothing changes');
    same(logic.setSlotRole(P3C, 0, 'laser'), logic.cleanTools(P3C), 'no such role: nothing changes');
    assert.equal(JSON.stringify(P3C), before);
});

test('spools loaded in another order: a tool\'s spool moves, its nozzle stays', () => {
    const before = JSON.stringify(P3C);
    const t = logic.cleanTools(P3C);
    // Cyan 1, black 2, magenta 3...: black moved up from tool 5 to tool 2.
    let moved = t;
    for (let i = 4; i > 1; i--) moved = logic.moveSlot(moved, i, -1);
    same(moved.slots.map(s => s.code), ['C', 'K', 'M', 'Y', 'W', undefined, undefined]);
    same(moved.slots.map(s => s.nozzle_mm), t.slots.map(s => s.nozzle_mm), 'each nozzle stays with its tool');
    same(logic.moveSlot(logic.moveSlot(t, 0, 1), 1, -1), t, 'down then up: as it was');
    assert.equal(logic.moveSlot(t, 0, -1), null, 'the first cannot go up');
    assert.equal(logic.moveSlot(t, t.slots.length - 1, 1), null, 'the last cannot go down');
    assert.equal(JSON.stringify(P3C), before, 'the tools given are never changed');

    const inks = logic.moveInk(logic.DEFAULT_INKS, 4, -1);
    same(inks.map(i => i.code), ['C', 'M', 'Y', 'K', 'W']);
    assert.equal(logic.moveInk(logic.DEFAULT_INKS, 0, -1), null);
    assert.equal(logic.moveInk(logic.DEFAULT_INKS, 4, 1), null);
    assert.equal(logic.DEFAULT_INKS[4].code, 'K', 'the defaults themselves are never changed');
});

test('the tops order: spools put in a new order, nozzles and other tools stay', () => {
    const before = JSON.stringify(P3C);
    const t = logic.cleanTools(P3C);
    const colours = t.slots.filter(s => s.role === 'colour').length;
    // Y, C, M, W, K: yellow first.
    const moved = logic.orderSlots(t, [2, 0, 1, 3, 4]);
    same(moved.slots.map(s => s.code), ['Y', 'C', 'M', 'W', 'K', undefined, undefined]);
    same(moved.slots.map(s => s.nozzle_mm), t.slots.map(s => s.nozzle_mm), 'each nozzle stays with its tool');
    same(moved.slots.slice(colours), t.slots.slice(colours), 'tools that are not colours stay');
    same(logic.orderSlots(t, [0, 1, 2, 3, 4]), t, 'the same order: as it was');
    assert.equal(logic.orderSlots(t, [0, 0, 1, 2, 3]), null, 'not an order');
    assert.equal(logic.orderSlots(t, [0, 1, 2]), null, 'not every colour tool');
    assert.equal(JSON.stringify(P3C), before, 'the tools given are never changed');

    same(logic.orderInks(logic.DEFAULT_INKS, [4, 0, 1, 2, 3]).map(i => i.code), ['K', 'C', 'M', 'Y', 'W']);
    assert.equal(logic.orderInks(logic.DEFAULT_INKS, [1, 2]), null);
});

test('the tops advice is said for Bambu\'s mixed filaments only, and only when worth it', () => {
    const inks = logic.DEFAULT_INKS.map(i => ({ hex: i.hex, name: i.name, code: i.code }));
    const tops = { offer: true, now: 32.81, best: 24.98, order: [2, 0, 1, 3, 4], inks };
    const said = logic.topsAdvice(tops, 'mixed', 5);
    same(said.order, [2, 0, 1, 3, 4]);
    same(said.names, ['Y', 'C', 'M', 'W', 'K']);
    assert.match(said.line, /Y, C, M, W, K/);
    assert.match(said.title, /32\.8 now, 25 in this order/);
    assert.equal(logic.topsAdvice(tops, 'bands', 5), null, 'layer bands print one filament a layer');
    assert.equal(logic.topsAdvice(tops, 'dither', 5), null);
    assert.equal(logic.topsAdvice({ ...tops, offer: false }, 'mixed', 5), null, 'not worth reloading spools for');
    assert.equal(logic.topsAdvice({ ...tops, order: [0, 1, 2, 3, 4] }, 'mixed', 5), null, 'already the best');
    assert.equal(logic.topsAdvice(tops, 'mixed', 4), null, 'an answer about other filaments');
    assert.equal(logic.topsAdvice(null, 'mixed', 5), null);
    // After Use this order: what to do on the printer, in plain words.
    assert.match(logic.topsDone(said.names, true), /^Tools renumbered Y, C, M, W, K\. Before you print, move each spool/);
    assert.match(logic.topsDone(said.names, false), /Load your spools in this order/);
});

test('a change is checked before it is sent, and the reason says what to do', () => {
    same(logic.checkTools(logic.cleanTools(P3C)), { ok: true, error: '' });
    let t = logic.cleanTools(AMS);
    for (let i = 0; i < 4; i++) t = logic.setSlotRole(t, i, 'spare');
    same(logic.checkTools(t), { ok: false, error: 'Set at least one tool to Colour. Mixing needs colours to mix.' });
    // Several tools, one left for colour: refused here, in the engine's words, so the row
    // snaps back at once (the engine once answered this with "1 were given").
    assert.equal(logic.checkTools(logic.setSlotRole(t, 2, 'colour')).error,
        'Keep at least two colour tools: mixing needs two or more. To change this one, set another tool to Colour first.');
    assert.ok(logic.checkTools(logic.setSlotRole(logic.setSlotRole(t, 2, 'colour'), 3, 'colour')).ok, 'two is enough');
    const single = { count: 1, change: P3C.change, slots: [{ role: 'colour', hex: '#009BC3' }] };
    assert.ok(logic.checkTools(single).ok, 'a printer that holds one filament keeps its one colour tool');

    const ten = { count: 10, change: P3C.change, slots: new Array(10).fill(0).map((_, i) => ({ role: 'colour', hex: `#00000${i}` })) };
    assert.equal(logic.checkTools(ten).error,
        'Mixing can use up to 9 colour tools, and 10 are set to Colour. Set 1 of them to Spare or Off.');
    assert.equal(logic.checkTools({ ...P3C, count: 9 }).error,
        'This printer has 9 tools, but 7 are listed. Press "Reset to this printer\'s tools".');
    assert.equal(logic.checkTools({ ...P3C, slots: [{ role: 'colour', hex: 'teal' }, ...P3C.slots.slice(1)] }).error,
        'Tool 1 has no colour. Click its swatch and pick the colour of its spool.');
    assert.equal(logic.checkTools({ ...P3C, slots: [...P3C.slots.slice(0, 6), { role: 'rainbow' }] }).error,
        'Tool 7 has no role. Choose Colour, Support, Spare or Off for it.');
    assert.match(logic.checkTools(null).error, /have not arrived yet/);
});

test('what is sent is the cleaned tools, and only that', () => {
    const sent = logic.toolsToSend({ ...P3C, extra: 'no' });
    same(Object.keys(sent), ['count', 'change', 'slots']);
    assert.equal(sent.slots.length, 7);
    assert.equal(sent.slots[1].hex, '#c9378c');
});

test('the summary line says how many tools and what a change costs', () => {
    const tc = logic.toolsSummary(P3C);
    assert.equal(tc.line, '7 tools · tool changer, about 6 s a change');
    assert.equal(tc.tone, 'good');
    assert.match(tc.title, /wastes no plastic\. A change takes about 6 s\./);
    assert.equal(logic.toolsSummary({ ...P3C, change: { kind: 'toolchanger', seconds: 6.5 } }).line,
        '7 tools · tool changer, about 6.5 s a change');
    assert.equal(logic.toolsSummary({ ...P3C, change: { kind: 'toolchanger' } }).line, '7 tools · tool changer',
        'no time known: none made up');
    const one = logic.toolsSummary(AMS);
    assert.equal(one.line, '4 tools · one nozzle, purges every change');
    assert.equal(one.tone, 'warn');
    assert.equal(one.title, 'All filaments share one nozzle, so the old one is pushed out at every change. '
        + 'Each change purges about 0.6 g of plastic. A change takes about 1.5 min.');
    assert.equal(logic.toolsSummary({ ...AMS, slots: AMS.slots.slice(0, 1) }).line, '1 tool · one nozzle, purges every change');
    assert.equal(logic.toolsSummary(null).line, '');
    assert.equal(logic.toolsCount(P3C), '5 of 7 hold colours');
    assert.equal(logic.toolsCount(logic.setSlotRole(AMS, 0, 'off')), '3 of 4 hold colours');
    assert.equal(logic.toolsCount({ slots: [{ role: 'colour' }, { role: 'off' }] }), '1 of 2 holds a colour');
});

test('a tool row names its colour, or what it holds', () => {
    assert.equal(logic.slotName(P3C.slots[0]), 'Cyan');
    assert.equal(logic.slotName({ role: 'colour', hex: '#1e5bc6' }), '#1E5BC6', 'not named yet: its colour');
    assert.equal(logic.slotName({ role: 'colour', hex: '#1e5bc6' }, { hex: '#1E5BC6', name: 'blue' }), 'Blue',
        'the engine\'s name, once an answer is about this colour');
    assert.equal(logic.slotName({ role: 'colour', hex: '#1e5bc6' }, { hex: '#ff0000', name: 'red' }), '#1E5BC6',
        'a name for another colour is not used');
    assert.equal(logic.slotName(P3C.slots[5]), 'Support material');
    assert.equal(logic.slotName(P3C.slots[6]), 'Spare: TPU');
    assert.equal(logic.slotName({ role: 'spare' }), 'Spare, not mixed');
    assert.equal(logic.slotName({ role: 'off' }), 'Not used');
});

test('the stats line: changes a layer, extra time and plastic purged, each an estimate', () => {
    const base = { colours_used: 4, max_swaps_per_layer: 4, mean_swaps_per_layer: 2.6, changes: 1310, layers: 500,
        extra_minutes: 131, purge_g: 0, change_kind: 'toolchanger', layer_mm: 0.2 };
    const tc = logic.statsLine(base);
    assert.equal(tc.line, 'Up to 4 changes a layer · about 2 h 11 min extra · nothing purged');
    assert.equal(tc.tone, '');
    assert.equal(tc.title, '1310 changes of filament in all over 500 layers of 0.2 mm. 4 colour tools are used. '
        + 'Worked out from the usual change time of this printer; your slicer may count a little differently.');

    const single = logic.statsLine({ ...base, change_kind: 'single_nozzle', max_swaps_per_layer: 1, changes: 1,
        layers: 1, colours_used: 1, extra_minutes: 12.4, purge_g: 286.4 });
    assert.equal(single.line, 'Up to 1 change a layer · about 12 min extra · about 286 g purged', 'one: singular');
    assert.equal(single.tone, 'near', 'one nozzle that purges: a warning colour');
    assert.match(single.title, /^1 change of filament in all over 1 layer of 0\.2 mm\. 1 colour tool is used\./);
    assert.match(single.title, /change time and purge of this printer/);

    const say = s => logic.statsLine({ ...base, ...s }).line;
    assert.equal(say({ extra_minutes: 0.4 }), 'Up to 4 changes a layer · under 1 min extra · nothing purged');
    assert.equal(say({ extra_minutes: 59.6 }), 'Up to 4 changes a layer · about 1 h extra · nothing purged', 'rounds to the hour');
    assert.equal(say({ extra_minutes: 7.5 }), 'Up to 4 changes a layer · about 8 min extra · nothing purged');
    assert.equal(say({ purge_g: 0.3 }), 'Up to 4 changes a layer · about 2 h 11 min extra · under 1 g purged');
    assert.equal(say({ purge_g: 2.45 }), 'Up to 4 changes a layer · about 2 h 11 min extra · about 2.5 g purged');
    assert.equal(say({ purge_g: 3 }), 'Up to 4 changes a layer · about 2 h 11 min extra · about 3 g purged');
    assert.equal(say({ purge_g: 1530 }), 'Up to 4 changes a layer · about 2 h 11 min extra · about 1.5 kg purged');

    const none = logic.statsLine({ ...base, max_swaps_per_layer: 0, changes: 0, extra_minutes: 0, colours_used: 1 });
    assert.equal(none.line, 'No changes of filament: each layer prints in one filament.');
    assert.equal(none.tone, 'good');
    assert.equal(logic.statsLine(null), null, 'no stats (not painted): no line');
    assert.equal(logic.statsLine('soon'), null);
});

/* ---------------------------------------------------------------- export the mix */
test('the stats are counted again when the layer heights change; the recipes are not', () => {
    const at = extra => logic.statsKey({ tab: 't1', state: 4, unit: 'mm', layer_mm: 0.12, first_layer_mm: 0.2, ...extra });
    const key = at({});
    assert.equal(key, 't1#4#mm#0.12#0.2');
    assert.notEqual(at({ layer_mm: 0.08 }), key, 'another layer height: other layers counted');
    assert.notEqual(at({ first_layer_mm: 0.3 }), key, 'another first layer: the bands move');
    assert.notEqual(at({ unit: 'cm' }), key, 'another unit: another height in millimetres');
    assert.notEqual(at({ state: 5 }), key, 'another state of the paint');
    assert.notEqual(at({ tab: 't2' }), key, 'another tab');
    assert.equal(at({ layer_mm: '0.12' }), key, 'a select\'s string value is the same height');
    assert.equal(logic.statsKey({ tab: null, state: 1 }), '#1#mm#0.12#0.2', 'nothing chosen: the defaults');
});

test('the export settings offered, and the remembered ones made safe', () => {
    same(logic.LAYER_CHOICES, [0.08, 0.12, 0.16, 0.2]);
    same(logic.FIRST_LAYER_CHOICES, [0.1, 0.15, 0.2, 0.25, 0.3]);
    same(logic.BACKINGS, ['auto', 'white', 'black', 'none', 'matched']);
    same(logic.cleanExport(null), { layer_mm: 0.12, first_layer_mm: 0.2, backing: 'auto', segment_mm: 4 }, 'the defaults');
    same(logic.cleanExport({ layer_mm: '0.08', first_layer_mm: 0.3, backing: 'black', on: true }),
        { layer_mm: 0.08, first_layer_mm: 0.3, backing: 'black', segment_mm: 4 }, 'only the four settings');
    same(logic.cleanExport({ layer_mm: 0.1, first_layer_mm: 'thick', backing: 'grey' }),
        { layer_mm: 0.12, first_layer_mm: 0.2, backing: 'auto', segment_mm: 4 }, 'a value not offered goes back to its default');
    same(logic.cleanExport({ layer_mm: 0, first_layer_mm: '' }).layer_mm, 0.12);
    same(logic.layerOptions().map(o => [o.value, o.label]),
        [['0.08', '0.08 mm'], ['0.12', '0.12 mm'], ['0.16', '0.16 mm'], ['0.2', '0.2 mm']]);
    assert.ok(logic.layerOptions().every(o => o.title.length > 20), 'each height says what it means');
    same(logic.firstLayerOptions().map(o => o.value), ['0.1', '0.15', '0.2', '0.25', '0.3']);
    assert.match(logic.firstLayerOptions()[2].title, /Bambu Studio and Orca Slicer use/);
    same(logic.backingOptions().map(o => o.label), ['Auto', 'White', 'Black', 'None', 'White or black under each colour']);
    assert.match(logic.backingOptions()[0].title, /White inside a light model, black inside a dark one/);
    assert.equal(logic.exportSettingsHint({ layer_mm: 0.16, first_layer_mm: 0.25, backing: 'none' }),
        'Set the same heights in your slicer (0.16 mm, first layer 0.25 mm), or the colours land in the wrong layers. '
        + 'Backing: Nothing chosen: the inside prints in the object\'s own filament in your slicer.');
});

test('Export the mix shows for two or more colour tools, or no printer; never for resin or one filament', () => {
    const p3c = { id: 'p3c', name: 'Bambu Lab P3C', technology: 'fdm' };
    const tools = logic.cleanTools(P3C);
    const ready = logic.exportShows(p3c, { use: 'tools', tools }, []);
    assert.equal(ready.show, true);
    assert.equal(ready.ready, true);
    assert.equal(ready.note, 'Filaments 1 to 7 in the 3MF are the 7 tools of the Bambu Lab P3C, in the same order.');

    const none = logic.exportShows(null, { use: 'inks' }, logic.DEFAULT_INKS);
    same([none.show, none.ready], [true, true]);
    assert.equal(none.note, 'No printer is chosen, so the 3MF has cyan, magenta, yellow, white and black as filaments 1 to 5.');
    const own = logic.exportShows(null, { use: 'inks' }, [{ hex: '#ff0000' }, { hex: '#00ff00' }]);
    assert.equal(own.note, 'No printer is chosen, so the 3MF has the 2 filaments above, in that order, as filaments 1 to 2.',
        'other inks: exported as listed, as the preview mixed them');

    const hidden = { show: false, ready: false, note: '' };
    same(logic.exportShows({ ...p3c, technology: 'resin' }, { use: 'inks' }, []), hidden, 'resin');
    const one = { count: 1, change: P3C.change, slots: [{ role: 'colour', hex: '#009bc3' }] };
    same(logic.exportShows(p3c, { use: 'tools', tools: logic.cleanTools(one) }, []), hidden, 'one filament');
    const oneColour = logic.cleanTools({ ...AMS, slots: [AMS.slots[0], { role: 'support' }, { role: 'off' }, { role: 'spare' }] });
    same(logic.exportShows(p3c, { use: 'tools', tools: oneColour }, []), hidden, 'one colour tool among four');
    same(logic.exportShows(p3c, { use: 'inks', note: '', link: '', failed: true }, []), hidden, 'tools that could not be read');
    same(logic.exportShows(p3c, { use: 'wait', tools: null }, []), hidden, 'tools not read yet');

    const saving = logic.exportShows(p3c, { use: 'wait', tools }, []);
    same([saving.show, saving.ready], [true, false], 'a change being kept: in sight, the buttons wait');
    assert.equal(saving.note, 'Waiting for the printer\'s tools…');
});

test('the filaments are listed as the slicer numbers them', () => {
    const filaments = [
        { tool: 1, role: 'colour', hex: '#009bc3', name: 'Cyan', code: 'C' },
        { tool: 2, role: 'colour', hex: '#c9378c', name: 'magenta', code: 'M' },
        { tool: 3, role: 'colour', hex: '#1e5bc6', name: '', code: '' },
        { tool: 4, role: 'support', hex: '#808080', name: 'Support' },
        { tool: 5, role: 'spare', hex: '#808080' },
        { tool: 6, role: 'off', hex: '#808080' },
    ];
    assert.equal(logic.filamentList(filaments), 'T1 Cyan, T2 Magenta, T3 #1E5BC6, T4 Support, T5 Spare, T6 Not used');
    assert.equal(logic.filamentList([{ name: 'cyan' }, { name: 'yellow' }]), 'T1 Cyan, T2 Yellow', 'no tool number: their order');
    assert.equal(logic.filamentList(null), '');
});

test('the backing says which filament fills the inside, and why', () => {
    assert.equal(logic.backingLine({ tool: 4, hex: '#e4e4e5', name: 'white', why: 'the painted surface is light on average' }, 'auto'),
        'Backing inside the walls: T4 White. The painted surface is light on average.');
    assert.equal(logic.backingLine({ tool: 5, hex: '#252e2e', name: 'Black', why: 'You chose black.' }, 'black'),
        'Backing inside the walls: T5 Black. You chose black.');
    assert.equal(logic.backingLine({ tool: 4, hex: '#e4e4e5', name: 'White' }, 'white'), 'Backing inside the walls: T4 White.');
    assert.equal(logic.backingLine(null, 'none'),
        'No backing, as you chose: the inside prints in the object\'s own filament in your slicer.');
    assert.equal(logic.backingLine(null, 'auto'), 'No backing: the inside prints in the object\'s own filament in your slicer.');
});

// What export_mixed sends back (2410 contract), for a P3C with five colour tools.
const EXPORTED = {
    success: true, path: 'C:\\Users\\Ann\\Prints\\frog-mixed.3mf',
    readme: 'C:\\Users\\Ann\\Prints\\frog-mixed-how-to-print.txt',
    filaments: [
        { tool: 1, role: 'colour', hex: '#009bc3', name: 'Cyan', code: 'C' },
        { tool: 2, role: 'colour', hex: '#c9378c', name: 'Magenta', code: 'M' },
        { tool: 3, role: 'colour', hex: '#f6b921', name: 'Yellow', code: 'Y' },
        { tool: 4, role: 'colour', hex: '#e4e4e5', name: 'White', code: 'W' },
        { tool: 5, role: 'colour', hex: '#252e2e', name: 'Black', code: 'K' },
        { tool: 6, role: 'support', hex: '#808080', name: 'Support', code: '' },
        { tool: 7, role: 'spare', hex: '#808080', name: 'Spare', code: '' },
    ],
    backing: { tool: 4, hex: '#e4e4e5', name: 'White', why: 'The painted surface is light on average, so white keeps it bright.' },
    layer_mm: 0.12, first_layer_mm: 0.2, layers: 512, faces_before: 120000, faces_after: 1453200, mixed_colours: 3,
    stats: {},
    slicer_steps: [
        'Set the layer height to 0.12 mm and the first layer to 0.2 mm. Any other height prints the colours in the wrong layers.',
        'Set the object\'s filament to 4 (White): right-click it, Change filament. That is the backing inside the walls.',
        '  ', 7,
    ],
};

test('a mixed 3MF\'s result or error shows on its own tab only; the card\'s on any', () => {
    assert.ok(logic.exportBelongs('t1', 't1'));
    assert.ok(!logic.exportBelongs('t1', 't2'), 'another model\'s tab: not its save');
    assert.ok(!logic.exportBelongs('t1', null));
    assert.ok(logic.exportBelongs('', 't2'), 'the calibration card is of no model');
    assert.ok(logic.exportBelongs(undefined, null));
});

test('every tab keeps the result of its own mixed 3MF; another tab\'s save does not take its place', () => {
    const frog = { title: 'Mixed 3MF saved', file: 'frog-mixed.3mf', tab: 't1', at: 1 };
    const box = { title: 'Mixed 3MF saved', file: 'box-mixed.3mf', tab: 't2', at: 2 };
    const kept = { t1: frog, t2: box };
    assert.equal(logic.exportShown(kept, 't1'), frog, 'back on the first tab, its own result is still there');
    assert.equal(logic.exportShown(kept, 't2'), box);
    assert.equal(logic.exportShown(kept, 't3'), null, 'a tab that saved nothing shows nothing');
    assert.equal(logic.exportShown(kept, null), null);
    const card = { title: 'Calibration card saved', file: 'mixing-card.3mf', tab: '', at: 3 };
    assert.equal(logic.exportShown({ ...kept, '': card }, 't1'), card, 'the card is of no model: the later save shows');
    assert.equal(logic.exportShown({ ...kept, '': card }, 't3'), card);
    assert.equal(logic.exportShown({ t1: { ...frog, at: 4 }, '': card }, 't1').file, 'frog-mixed.3mf', 'a save after the card shows instead');
    assert.equal(logic.exportShown({ t1: frog }, 't1'), frog);
    assert.equal(logic.exportShown(null, 't1'), null);
    assert.equal(logic.exportShown(undefined, undefined), null);
});

test('what did not go as asked is said in the result box, once', () => {
    const none = 'No tool holds white or black, so there is no backing: the colour fills the part. '
        + 'Load white or black on a tool for brighter or deeper colours.';
    const said = logic.exportResult({ ...EXPORTED, backing: null, notes: [none, '  ', 7] }, 'mixed', 'auto');
    assert.equal(said.lines[1], 'No backing: the inside prints in the object\'s own filament in your slicer.');
    assert.equal(said.lines[2], none, 'why Auto chose nothing, and what to do about it');
    const swapped = 'Auto would take white, but no tool holds white, so black backs the colours instead.';
    const other = logic.exportResult({ ...EXPORTED, backing: { tool: 5, name: 'Black', why: swapped }, notes: [swapped] }, 'mixed', 'auto');
    assert.equal(other.lines.filter(l => l.includes('Auto would take white')).length, 1, 'not said twice');
    assert.equal(logic.exportResult({ ...EXPORTED, notes: undefined }, 'mixed', 'auto').lines.length,
        logic.exportResult(EXPORTED, 'mixed', 'auto').lines.length);
    const card = logic.exportResult({ success: true, path: 'c.3mf', tiles: 4, backing: null, notes: [none] }, 'card', 'auto');
    assert.equal(card.lines[card.lines.length - 1], none);
});

test('after a mixed 3MF is saved: the file, the filaments, the backing, the triangles and the slicer steps', () => {
    const said = logic.exportResult(EXPORTED, 'mixed', 'auto');
    assert.equal(said.title, 'Mixed 3MF saved');
    assert.equal(said.file, 'frog-mixed.3mf');
    assert.equal(said.path, EXPORTED.path, 'the whole path, for the tooltip');
    same(said.lines, [
        'Filaments: T1 Cyan, T2 Magenta, T3 Yellow, T4 White, T5 Black, T6 Support, T7 Spare.',
        'Backing inside the walls: T4 White. The painted surface is light on average, so white keeps it bright.',
        '0.12 mm layers, first layer 0.2 mm, 512 layers in all: 3 mixed colours cut into bands, 120,000 triangles became 1,453,200.',
        'These steps are saved beside it too, in frog-mixed-how-to-print.txt.',
    ]);
    same(said.steps, EXPORTED.slicer_steps.slice(0, 2), 'only the steps that are words');
    assert.equal(said.stepsLabel, 'Before you print, in your slicer:');

    const plain = logic.exportResult({ ...EXPORTED, mixed_colours: 0, faces_after: 120000, backing: null, readme: 'D:/x/read me.txt' }, 'mixed', 'none');
    assert.match(plain.lines[1], /^No backing, as you chose/);
    assert.match(plain.lines[2], /nothing needed cutting, 120,000 triangles became 120,000\.$/);
    assert.equal(plain.lines[3], 'These steps are saved beside it too, in read me.txt.', 'the engine\'s own name for it wins');
    const one = logic.exportResult({ ...EXPORTED, mixed_colours: 1, layers: 1 }, 'mixed', 'auto');
    assert.match(one.lines[2], /1 layer in all: 1 mixed colour cut into bands/);
});

test('after a calibration card is saved: tiles, the legend beside it, filaments and steps', () => {
    const card = {
        success: true, path: 'D:/prints/mixing-card.3mf', legend: 'D:/prints/mixing-card-legend.html',
        data: 'D:/prints/mixing-card-card.json', tiles: 44, rows: 7, cols: 7, size_mm: [82.4, 82.4, 13.2],
        filaments: EXPORTED.filaments.slice(0, 5), slicer_steps: ['Set the layer height to 0.12 mm and the first layer to 0.2 mm.'],
    };
    const said = logic.exportResult(card, 'card', 'auto');
    assert.equal(said.title, 'Calibration card saved');
    assert.equal(said.file, 'mixing-card.3mf');
    same(said.lines, [
        '44 tiles, one for each mix, in 7 rows of 7 · 82.4 × 82.4 mm.',
        'The legend is beside it: mixing-card-legend.html. Open it in your browser to see which tile is which mix, '
            + 'and note what each one really looks like.',
        'Filaments: T1 Cyan, T2 Magenta, T3 Yellow, T4 White, T5 Black.',
    ]);
    assert.equal(said.stepsLabel, 'Before you print the card, in your slicer:');
    assert.equal(logic.exportResult({ ...card, size_mm: 60, rows: 0 }, 'card').lines[0], '44 tiles, one for each mix · 60 mm across.');
    assert.equal(logic.exportResult({ ...card, backing: null }, 'card', 'none').lines[3].slice(0, 26), 'No backing, as you chose: ');
});

test('a failed save says the engine\'s own sentence; only an unexplained one points at the Console', () => {
    const rule = 'This model has 7,200,000 triangles after cutting, more than 6,000,000. Raise the layer height or reduce the model first.';
    assert.equal(logic.exportError({ success: false, error: `  ${rule} ` }, 'mixed'), rule);
    assert.equal(logic.exportError({ success: false, thrown: 'boom' }, 'mixed'),
        'The mixed 3MF could not be saved (boom). Try again. If it keeps happening, the Console has the details.');
    assert.equal(logic.exportError(null, 'card'),
        'The calibration card could not be saved. Try again. If it keeps happening, the Console has the details.');
});

/* ---------------------------------------------------------------- the Printed view */
// mix_preview from the 2.4.13 engine: each colour's repeat as ink indices, each ink's printed colour.
const PRINTED_MIX = {
    inks: [
        { hex: '#009BC3', printed_hex: '#0A9FC0', name: 'Cyan', code: 'C' },
        { hex: '#C9378C', printed_hex: '#C9378C', name: 'Magenta', code: 'M' },
        { hex: '#F6B921', name: 'Yellow', code: 'Y' },
    ],
    colours: [
        { slot: 1, parts: [[0, 1], [2, 3]], pattern: [0, 2, 2, 2], hex: '#6aa84f' },
        { slot: 2, parts: [[1, 1]], pattern: [1], hex: '#c9378c' },
        { slot: 3, parts: [[0, 1], [1, 1]], hex: '#5a5aa0' },                  // an older engine: no pattern
        { slot: 4, parts: [[0, 1], [7, 1]], pattern: [0, 7], hex: '#123456' },  // an ink that is not there
        { slot: 5, pattern: [2, 2], hex: '#f6b921' },
    ],
};

test('Printed is a fourth view, between Ideal and Out of reach, and fades into the Ideal colours', () => {
    same(logic.VIEWS, ['asked', 'ideal', 'printed', 'reach']);
    assert.equal(logic.effectiveView('printed', { on: true, open: true, painted: true, fresh: true }), 'printed');
    assert.equal(logic.effectiveView('printed', { on: true, open: true, painted: true, fresh: false }), 'asked');
    same(logic.viewPalette(PALETTE, MIX, 'printed'), logic.viewPalette(PALETTE, MIX, 'ideal'),
        'the colour underneath the stripes is the predicted one');
});

test('each mix becomes its repeat of printed colours, in layer order', () => {
    same(logic.printedBands(PRINTED_MIX), [
        { slot: 1, pattern: ['#0a9fc0', '#f6b921', '#f6b921', '#f6b921'] },
        { slot: 2, pattern: ['#c9378c'] },
        { slot: 3, pattern: ['#0a9fc0', '#c9378c'] },
        { slot: 5, pattern: ['#f6b921'] },
    ]);
    // The measured colour of an ink when the engine sends one, else the colour as entered.
    assert.equal(logic.printedBands(PRINTED_MIX)[0].pattern[1], '#f6b921');
    same(logic.printedBands(null), []);
    same(logic.printedBands({ inks: PRINTED_MIX.inks, colours: [{ slot: 1, pattern: new Array(11).fill(0) }] }), [],
        'a repeat longer than the shader holds shows its predicted colour instead');
    same(logic.printedBands({ inks: PRINTED_MIX.inks, colours: [{ slot: 300, pattern: [0, 1] }] }), []);
});

test('the band at a height follows the export: first layer, then every layer after it, counted from the bed', () => {
    // 0.2 mm first layer, 0.12 mm after it (engine filament_changes.layer_coordinate).
    assert.equal(logic.layerAt(0.05, 0.12, 0.2), 0);
    assert.equal(logic.layerAt(0.19, 0.12, 0.2), 0);
    assert.equal(logic.layerAt(0.21, 0.12, 0.2), 1);
    assert.equal(logic.layerAt(0.31, 0.12, 0.2), 1);
    assert.equal(logic.layerAt(0.33, 0.12, 0.2), 2);
    assert.equal(logic.layerAt(1.0, 0.2, 0.2), 5);
    const p = ['c', 'y', 'y', 'y'];
    same([0.1, 0.25, 0.4, 0.5, 0.62, 0.75].map(z => logic.bandAt(p, z, 0.12, 0.2)), ['c', 'y', 'y', 'y', 'c', 'y']);
    assert.equal(logic.bandAt([], 1, 0.12, 0.2), null);
    assert.equal(logic.mmPerUnit('in'), 25.4);
    assert.equal(logic.mmPerUnit('cm'), 10);
    assert.equal(logic.mmPerUnit('mm'), 1);
    assert.equal(logic.mmPerUnit('furlongs'), 1);
});

test('the stripes fade by how many cycles fit in a degree of sight, and below a pixel', () => {
    // A 0.2 mm repeat blends at arm's length (about 52 cycles a degree), a 0.4 mm one does not (26).
    assert.equal(logic.SEE_CPD, 25);
    assert.equal(logic.GONE_CPD, 50);
    assert.ok(Math.abs(logic.cyclesPerDegree(2, 0.1, 600) - 52.36) < 0.01);
    assert.equal(logic.printedSee(2, 0.1, 600), 0, '0.1 + 0.1 mm blends at 60 cm');
    assert.ok(logic.printedSee(2, 0.2, 600) > 0.99, '0.2 + 0.2 mm still shows at 60 cm');
    // C1 : Y3 up close: plain.
    assert.equal(logic.printedSee(4, 0.12, 250), 1);
    // As you zoom (no distance): the eye is never the limit.
    assert.equal(logic.printedSee(2, 0.12, 0), 1);
    assert.equal(logic.printedSee(2, 0.12, undefined), 1);
    // On a slope the repeat runs longer along the surface: seen sooner. 60 degrees from upright (up 0.866): half the cycles.
    assert.ok(Math.abs(logic.cyclesPerDegree(2, 0.1, 600, Math.sin(Math.PI / 3)) - 52.36 / 2) < 0.01);
    // Further away, never more visible.
    const at = logic.distanceSteps().slice(1).map(d => logic.printedSee(4, 0.2, d.mm));
    at.forEach((v, i) => { if (i) assert.ok(v <= at[i - 1]); });
    assert.equal(logic.printedSharp(0.2), 1);
    assert.equal(logic.printedSharp(1), 0);
    assert.ok(Math.abs(logic.printedSharp(0.525) - 0.5) < 1e-9);
    assert.equal(logic.printedWeight({ len: 1, layer_mm: 0.12, distance_mm: 4000, layers_per_pixel: 5 }), 1,
        'a colour of one filament is that filament at any distance');
    assert.equal(logic.printedWeight({ len: 4, layer_mm: 0.12, distance_mm: 250, layers_per_pixel: 0.1 }), 1);
    // The pixel limit is a whole repeat: a cycle of four layers at one layer a pixel is four pixels a repeat, drawn.
    assert.equal(logic.printedWeight({ len: 4, layer_mm: 0.12, layers_per_pixel: 1 }), 1);
    assert.equal(logic.printedWeight({ len: 4, layer_mm: 0.12, layers_per_pixel: 4 }), 0, 'a repeat a pixel: the predicted colour');
});

test('a slope is a stair: the steps take up^2 of each layer and show the sublayer on top, or underneath', () => {
    assert.equal(logic.printedTread(0), 0, 'a wall is all sides');
    assert.equal(logic.printedTread(1), 1, 'a flat top is all step');
    assert.equal(logic.printedTread(-1), 1);
    assert.ok(Math.abs(logic.printedTread(Math.sin(40 * Math.PI / 180)) - 0.413) < 0.001, '41% steps at 40 degrees from upright');
    const b = { slot: 1, mode: 'sublayers', pattern: ['#00ffff', '#ff00ff', '#ffff00'], fractions: [0.5, 0.3, 0.2], first: '#ff00ff' };
    // Layer 1 spans 0.2 to 0.32 mm. A wall: 0.5, 0.3, 0.2 of it, bottom up.
    const at = (f, up) => logic.printedInkAt(b, 0.2 + 0.12 * f, 0.12, 0.2, up);
    same([0.1, 0.55, 0.85].map(f => at(f, 0)), ['#00ffff', '#ff00ff', '#ffff00']);
    // Facing half up (up 0.707): the step on top takes the top half, in the last sublayer;
    // the sides squeeze into the bottom half: cyan to 0.25, magenta to 0.4, yellow above.
    const up = Math.SQRT1_2;
    same([0.2, 0.3, 0.45, 0.6, 0.95].map(f => at(f, up)), ['#00ffff', '#ff00ff', '#ffff00', '#ffff00', '#ffff00']);
    // Facing half down: the underside takes the bottom half, in the first sublayer.
    same([0.2, 0.45, 0.55, 0.8, 0.95].map(f => at(f, -up)), ['#00ffff', '#00ffff', '#00ffff', '#ff00ff', '#ffff00']);
    // A flat top is the top sublayer, a flat underside the bottom one; the first layer is still one filament.
    same([0.1, 0.5, 0.9].map(f => at(f, 1)), ['#ffff00', '#ffff00', '#ffff00']);
    same([0.1, 0.5, 0.9].map(f => at(f, -1)), ['#00ffff', '#00ffff', '#00ffff']);
    assert.equal(logic.printedInkAt(b, 0.1, 0.12, 0.2, 1), '#ff00ff');
    // A cycle's step is its own layer's filament: slopes change nothing.
    const c = { slot: 2, pattern: ['#000000', '#ffffff'] };
    same([0.25, 0.35].map(z => logic.printedInkAt(c, z, 0.12, 0.2, 0.9)), ['#ffffff', '#000000']);
    // Far off: the sides read as the predicted colour, the steps stay their filament.
    assert.equal(logic.printedFar(b, '#808080', 0), '#808080');
    assert.equal(logic.printedFar(b, '#808080', 1), '#ffff00');
    assert.equal(logic.printedFar(b, '#808080', -1), '#00ffff');
    assert.equal(logic.printedFar(c, '#808080', 1), '#808080', 'a cycle\'s top is its layer: no one filament stands for it far off');
});

test('the slope warning: said once a twentieth of the mix is flatter than 40 degrees from upright', () => {
    assert.ok(Math.abs(logic.MIX_SLOPE_UP - Math.sin(40 * Math.PI / 180)) < 1e-12);
    assert.equal(logic.slopeHint(0.02, 'sublayers'), '');
    assert.equal(logic.slopeHint(null, 'sublayers'), '');
    assert.equal(logic.slopeHint(0.6, 'dither'), '', 'patches have their own squares for tops');
    assert.match(logic.slopeHint(0.23, 'sublayers'), /^About 25% of the mixed colour is on tops, undersides or slopes more than 40° from upright\. There the print shows the filament printed last in each layer/);
    assert.match(logic.slopeHint(0.06, 'cycle'), /^About 5% .*rings of one filament, layer by layer/);
    assert.match(logic.printedHint({ mode: 'sublayers', slope_share: 0.4 }), /first layer 0\.2 mm, as chosen under Export full colour\. About 40% of the mixed colour/);
    assert.doesNotMatch(logic.printedHint({ mode: 'sublayers', slope_share: 0.01 }), /About/);
});

test('the shader works the fade out exactly as printedWeight does', () => {
    const viewer = fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8');
    assert.match(viewer, new RegExp(`const PRINTED_BANDS = ${logic.MAX_BANDS};`));
    assert.match(viewer, new RegExp(`const PRINTED_GROOVE = ${String(logic.PRINTED_GROOVE).replace('.', '\\.')};`));
    assert.match(viewer, /float printedCpd = printedDistance \* 0\.017453292519943295 \* printedCos \/ \(printedPeriod \* printedLayer\);/,
        'mm × (π/180) × cos ÷ one repeat (texel 0 alpha: the repeat in layers, printedShape period)');
    assert.match(viewer, /float printedCos = sqrt\(max\(1\.0 - printedTread, 0\.0025\)\);/, 'as cyclesPerDegree');
    assert.match(viewer, /1\.0 - smoothstep\(printedSeeCpd, printedGoneCpd, printedCpd\)/);
    assert.match(viewer, /float printedDu = fwidth\(printedU\);/);
    assert.match(viewer, /1\.0 - smoothstep\(printedAaFrom, printedAaTo, printedDu \/ printedPeriod\)/,
        'repeats a pixel: layers a pixel over the repeat');
    assert.match(viewer, /float printedWeight = printedLen > 1\.5 \? printedSee \* printedSharp : 1\.0;/, 'one filament on its own is never faded');
    assert.match(viewer, /float printedTread = clamp\(printedUp \* printedUp, 0\.0, 1\.0\);/, 'as printedTread');
    assert.match(viewer, /float printedO = printedUp < 0\.0 \? printedTread : 0\.0;\s*float printedS = 1\.0 - printedTread;/, 'as printedInkAt');
    assert.match(viewer, /printedFar = mix\(printedFar, diffuse \* printedCap, printedTread\);/, 'as printedFar');
    assert.match(viewer, /printedZ < printedFirst \? printedZ \/ printedFirst\s*: 1\.0 \+ \(printedZ - printedFirst\) \/ printedLayer/);
    assert.ok(Math.abs(Math.PI / 180 - 0.017453292519943295) < 1e-15);
    const opts = logic.printedOptions({ mix: PRINTED_MIX, unit: 'cm', layer_mm: 0.16, first_layer_mm: 0.25, distance_mm: 900 });
    same({ ...opts, bands: opts.bands.length }, { bands: 4, layer_mm: 0.16, first_layer_mm: 0.25, mm_per_unit: 10,
        segment_mm: 4, top_mm: 1, top_nz: 0.7, distance_mm: 1000, see_cpd: 25, gone_cpd: 50, aa_from: 0.35, aa_to: 0.7,
        groove: 0.18 });
    const odd = logic.printedOptions({ mix: PRINTED_MIX, layer_mm: 0.13, first_layer_mm: 9 });
    assert.equal(odd.layer_mm, 0.12, 'a height not offered goes back to the default, as the export does');
    assert.equal(odd.first_layer_mm, 0.2);
    assert.equal(odd.mm_per_unit, 1);
    assert.equal(odd.distance_mm, 0, 'as you zoom unless a distance is chosen');
});

test('the distance slider: as you zoom, then seven log steps from up close to across the room, said in words', () => {
    const steps = logic.distanceSteps();
    same(steps.map(s => s.mm), [0, 250, 400, 600, 1000, 1600, 2500, 4000]);
    steps.forEach((s, i) => { if (i > 1) { const r = s.mm / steps[i - 1].mm; assert.ok(r >= 1.5 && r <= 1.7, `step ${i} is ×${r}`); } });
    assert.equal(logic.DEFAULT_DISTANCE_MM, 0);
    assert.equal(logic.distanceText(0), 'As you zoom');
    assert.equal(logic.distanceText(600), 'Arm\'s length, 60 cm');
    assert.equal(logic.distanceText(250), 'Up close, 25 cm');
    assert.equal(logic.distanceText(1600), 'A few steps away, 1.6 m');
    assert.equal(logic.distanceText(4000), 'Across the room, 4 m');
    assert.equal(logic.distanceText(1000), 'Across a table, 1 m');
    assert.equal(logic.cleanDistance(700), 600, 'a remembered value snaps to the nearest step');
    assert.equal(logic.cleanDistance(9000), 4000);
    assert.equal(logic.cleanDistance(10), 250, 'any distance at all is a distance');
    assert.equal(logic.cleanDistance(-3), 0);
    assert.equal(logic.cleanDistance('nope'), 0);
    assert.equal(logic.cleanDistance(undefined), 0);
    assert.equal(logic.distanceIndex(0), 0);
    assert.equal(logic.distanceIndex(600), 3);
    assert.equal(logic.distanceIndex(4000), 7);
    assert.equal(logic.distanceShort(0), '');
});

test('the hint under the switch says how the layers are seen and the heights the bands are drawn at', () => {
    assert.equal(logic.viewHint('printed', 0, { distance_mm: 600, layer_mm: 0.12, first_layer_mm: 0.2 }),
        'The model shows the layers of each mix as they print, seen from 60 cm away (arm\'s length), however far you zoom. '
        + 'Move the slider to see when the stripes blend. Each layer is one filament, in turn, as the layer bands print. '
        + 'Drawn at 0.12 mm layers, first layer 0.2 mm, as chosen under Export full colour.');
    assert.match(logic.viewHint('printed', 0, { distance_mm: 4000, layer_mm: 0.2, first_layer_mm: 0.3 }),
        /seen from 4 m away \(across the room\).*Drawn at 0\.2 mm layers, first layer 0\.3 mm/);
    assert.match(logic.viewHint('printed', 0), /^The model shows each mix as it really prints\. Zoom in to see its layers; zoom out and they blend into the mixed colour\./,
        'the defaults with nothing given: as you zoom');
    const hidden = logic.viewHint('printed', 0, { distance_mm: 600, layer_mm: 0.12, first_layer_mm: 0.2, exportShown: false });
    assert.match(hidden, /Drawn at 0\.12 mm layers, first layer 0\.2 mm\.$/);
    assert.doesNotMatch(hidden, /Export full colour/, 'no pointer to a block that is hidden');
    assert.match(logic.viewHint('printed', 0, { mode: 'sublayers' }),
        /Each layer is split into thin sublayers of its filaments, as Bambu Studio prints mixed colours with "Mixed color sublayer" turned on, the higher tool on top; the first layer is one filament\./);
    assert.match(logic.viewHint('ideal', 0, { calibrated: true }), /predicted from your own calibration card/);
    assert.match(logic.viewHint('ideal', 0, { calibrated: false }), /predicted from measured prints/);
});

/* ---------------------------------------------------------------- calibrating */
const TILES = [
    { pos: 'A1', label: 'C', inks: 1 }, { pos: 'A2', label: 'M', inks: 1 },
    { pos: 'A3', label: 'C1 : M1', inks: 2 }, { pos: 'A4', label: 'C1 : M3', inks: 2 },
    { pos: 'A5', label: 'C3 : M1', inks: 2 }, { pos: 'B1', label: 'C1 : Y1', inks: 2 },
    { pos: 'B2', label: 'M1 : Y1', inks: 2 }, { pos: 'B3', label: 'C1 : M1 : Y1', inks: 3 },
    { pos: 'B4', label: 'C1 : Y3', inks: 2 }, { pos: 'A9', label: 'Y', inks: 1 },
];
const POSITIONS = TILES.map(t => t.pos);

test('the status line: none kept, kept for these filaments, or kept for others', () => {
    const none = logic.calibrationLine({ kept: false, applies: false, why: '' });
    assert.equal(none.text, 'Predictions use the published mixing model. Print the calibration card, measure its tiles, '
        + 'then calibrate here to match your printer.');
    assert.equal(none.forget, false);
    same(logic.calibrationLine(null), none, 'an older engine says nothing: the same line');
    const kept = logic.calibrationLine({ kept: true, applies: true, fitted: '2026-12-08', before_median: 7.24,
        after_median: 2.06, check_median: 2.81, tiles: 30, layer_mm: 0.12 });
    assert.equal(kept.text, 'Calibrated to your card on 8 Dec 2026: predictions are now ΔE 2.1 off on average '
        + '(were 7.2; ΔE 2.8 on tiles it was not fitted to).');
    assert.equal(kept.tone, 'good');
    assert.equal(kept.forget, true);
    assert.equal(logic.calibrationLine({ kept: true, applies: true, fitted: '2026-01-31T10:00:00', after_median: 3 }).text,
        'Calibrated to your card on 31 Jan 2026: predictions are now ΔE 3.0 off on average.');
    const other = logic.calibrationLine({ kept: true, applies: false,
        why: 'Your calibration is for other filaments (T1 Cyan, T2 Magenta). Load those again, or make and measure a new card.' });
    assert.match(other.text, /^Your calibration is for other filaments \(T1 Cyan, T2 Magenta\)\./);
    assert.equal(other.forget, true, 'it can still be let go of');
    assert.match(logic.calibrationLine({ kept: true, applies: false }).text, /^Your calibration is for other filaments\./);
    const thicker = logic.calibrationLine({ kept: true, applies: true, fitted: '2026-12-08', after_median: 2, layer_mm: 0.16 },
        { layer_mm: 0.12 });
    assert.equal(thicker.tone, 'near');
    assert.match(thicker.text, /Your card was printed at 0\.16 mm layers and Export full colour is set to 0\.12 mm, so the mixes may come out a little differently\. Set 0\.16 mm to match the card\.$/);
    assert.equal(logic.calibrationLine({ kept: true, applies: true, after_median: 2, layer_mm: 0.12 }, { layer_mm: 0.12 }).tone, 'good');
    assert.equal(logic.dateText('not a date'), '');
    assert.equal(logic.dateText('2026-13-01'), '');
});

test('pasted lines are read in every format the engine takes, and the ones it cannot read are named', () => {
    const text = [
        'Tile, Colour',            // 1: a header
        'A1 #5a9e61',              // 2
        'A2,#ABC',                 // 3: short hex
        'b1;aabbcc',               // 4: no hash, small letters
        '# measured on Tuesday',   // 5: a comment
        '',                        // 6
        'A3 lab 100 0 0',          // 7
        'A4 rgb 12 200 34',        // 8
        'A9 #12zz00',              // 9
        'Z9 #112233',              // 10
        'A5 rgb 300 0 0',          // 11
        'B2 lab 53.2408 80.0925 67.2032', // 12: red
        'not a tile #123456',      // 13
    ].join('\r\n');
    const parsed = logic.parseMeasured(text, POSITIONS);
    same(parsed.values, { A1: '#5a9e61', A2: '#aabbcc', B1: '#aabbcc', A3: '#ffffff', A4: '#0cc822', B2: '#ff0000' });
    same(parsed.exact, { A3: 'lab 100 0 0', A4: 'rgb 12 200 34', B2: 'lab 53.2408 80.0925 67.2032' },
        'a measured reading is kept as written, so the fit gets it unrounded');
    assert.equal(parsed.read, 6);
    same(parsed.errors, [
        'Line 9 (A9 #12zz00) is not a colour. Write it as #RRGGBB, then try again.',
        'Line 10 (Z9 #112233) names tile Z9, which is not on this card. Check the position against the card\'s legend, then try again.',
        'Line 11 (A5 rgb 300 0 0) is not a colour. Write it as A5 rgb 12 200 34 (each from 0 to 255), then try again.',
        'Line 13 (not a tile #123456) does not start with a tile position such as A1. Write each tile as A1 #RRGGBB, '
            + 'one a line, then try again.',
    ]);
    assert.equal(logic.pasteNote(parsed), '6 tiles read. 4 lines could not be read: Line 9 (A9 #12zz00) is not a colour. '
        + 'Write it as #RRGGBB, then try again. (and 3 more)');
    assert.equal(logic.pasteNote(logic.parseMeasured('', POSITIONS)), '');
    same(logic.parseMeasured('A3 lab 120 0 0', POSITIONS).errors,
        ['Line 1 (A3 lab 120 0 0) is not a colour. Write it as A3 lab 52.1 -30.2 10.0 (lightness from 0 to 100), then try again.']);
    same(logic.parseMeasured('A1 #000000', []).values, { A1: '#000000' }, 'with no positions known, any tile is taken');
    // The engine's own rules (engine/cmyk/calibrate.py parse_measured).
    same(logic.parseMeasured('A1: #112233\nA2 = 445566\nAB12\t#778899', ['A1', 'A2', 'AB12']).values,
        { A1: '#112233', A2: '#445566', AB12: '#778899' }, 'colons, equals signs and tabs separate too');
    same(logic.parseMeasured('A1 abc', ['A1']).errors, ['Line 1 (A1 abc) is not a colour. Write it as #RRGGBB, then try again.'],
        'three digits need the #');
    same(logic.parseMeasured('A1 #112233\nB1 #000000\na1 #445566', ['A1', 'B1']).errors,
        ['Line 3 (a1 #445566) gives tile A1 a second time (line 1 gave it first). Keep one of them, then try again.']);
    same(logic.parseMeasured('Tile Colour\nWhat Else\nA1 #112233', ['A1']).errors.length, 1, 'one header line, not two');
    same(logic.parseMeasured('Tile 112233', ['A1']).errors.length, 1, 'a line with a colour in it is not a header');
    same(logic.parseMeasured('A1 lab 50 200 0', ['A1']).errors.length, 1, 'a* and b* stay within 150');
    assert.match(logic.parseMeasured(`A1 ${'x'.repeat(60)}`, ['A1']).errors[0], /^Line 1 \(A1 x{34}\.\.\.\) is not a colour/);
});

test('Fit waits for six measured mixed tiles, and for every box to hold a colour', () => {
    const six = { A3: '#111111', A4: '#222222', A5: '#333333', B1: '#444444', B2: '#555555', B3: '#666666' };
    const five = { ...six };
    delete five.B3;
    const short = logic.fitState({ tiles: TILES, typed: { ...five, A1: '#0a9fc0', A2: '#c9378c' } });
    assert.equal(short.enabled, false);
    assert.equal(short.why, 'Measure at least 6 of the mixed tiles (the ones with two or three filaments); 5 are filled in.');
    same(short.count, { mixed: 5, pure: 2, total: 7, invalid: [] });
    assert.equal(logic.fitState({ tiles: TILES, typed: six }).enabled, true);
    assert.equal(logic.fitState({ tiles: TILES, typed: six, busy: true }).enabled, false);
    const bad = logic.fitState({ tiles: TILES, typed: { ...six, B4: '#12zz00', A1: 'blue' } });
    assert.equal(bad.enabled, false);
    assert.equal(bad.why, 'A1 and B4 are not colours. Write them as #RRGGBB, or clear them.');
    assert.equal(logic.fitState({ tiles: TILES, typed: { ...six, A1: 'blue' } }).why, 'A1 is not a colour. Write it as #RRGGBB, or clear it.');
    assert.equal(logic.fitState({ tiles: TILES, typed: { A1: 'x', A2: 'x', A3: 'x', A4: 'x', A5: 'x' } }).why,
        'A1, A2, A3 and 2 more are not colours. Write them as #RRGGBB, or clear them.');
    assert.match(logic.fitState({ tiles: TILES, typed: six, canFit: false }).why, /run install\.bat again/);
    assert.equal(logic.countLine(TILES, { ...six, A1: '#0a9fc0', B4: '' }),
        '7 of 10 tiles measured: 6 of the 7 mixed, 1 single filament. Fit needs 6 mixed.');
    same(logic.measuredToSend(TILES, { a3: '#111111', A3: '#AbC', A4: 'nope', Q1: '#123456' }), { A3: '#aabbcc' },
        'only tiles of this card, written as colours');
    same(logic.measuredToSend(TILES, { A3: '#FFFFFF', A4: '#0CC822' }, { A3: 'lab 100 0 0', A5: 'lab 1 2 3' }),
        { A3: 'lab 100 0 0', A4: '#0cc822' }, 'a pasted reading goes as written; a tile not filled in is not sent');
    assert.equal(logic.fitState({ tiles: TILES, typed: six, minMixed: 7 }).enabled, false, 'the card says how many it needs');
    assert.equal(logic.measuredKey('c.json', { B1: '#1', A1: '#2' }), logic.measuredKey('c.json', { A1: '#2', B1: '#1' }));
    assert.notEqual(logic.measuredKey('c.json', { A1: '#2' }), logic.measuredKey('d.json', { A1: '#2' }));
    assert.equal(logic.hexInput(' #AbC '), '#aabbcc');
    assert.equal(logic.hexInput('12345'), null);
});

test('the fit in words: before, after, the check on tiles left out, and whether it is worth using', () => {
    const res = {
        success: true, better: true,
        before: { median: 7.24, worst: 15.1, count: 30 }, after: { median: 2.06, worst: 5.5, count: 30 },
        check: { median: 2.81, worst: 6, count: 24 }, before_mixed: { median: 8.4, worst: 15.1, count: 24 },
        inks: [{ code: 'C', name: 'cyan', hex: '#009BC3', printed_hex: '#0A9FC0' }, { code: 'M', name: 'Magenta', hex: '#C9378C', printed_hex: '#c9378c' }],
        notes: ['yellow was not measured, so its entered colour is used'],
        per_tile: [{ pos: 'A3', label: 'C1 : M1', predicted_hex: '#5A5AA0', measured_hex: '#55559A', fitted_hex: '#56569B', de_before: 3.2, de_after: 0.6 }],
    };
    const said = logic.fitLines(res);
    assert.equal(said.tone, 'good');
    same(said.lines, [
        'Before: the card\'s own predictions were off by ΔE 7.2 on average (worst 15.1, 30 tiles).',
        'Fitted: off by ΔE 2.1 on average (worst 5.5) on the tiles it was fitted to.',
        'On tiles it was not fitted to: ΔE 2.8, where the card\'s own predictions were off by ΔE 8.4. '
            + 'This is the fairest guide to the colours you have not measured.',
        'Cyan prints as #0A9FC0 on its own (entered as #009BC3).',
        'Yellow was not measured, so its entered colour is used.',
    ]);
    assert.match(said.verdict, /closer to how your printer really prints/);
    assert.match(logic.fitLines({ ...res, check: 3.333, before_mixed: undefined }).lines[2], /^On tiles it was not fitted to: ΔE 3\.3\. /);
    const worse = logic.fitLines({ ...res, better: false });
    assert.equal(worse.tone, 'near');
    assert.match(worse.verdict, /^The fit is no closer than the card's own predictions on tiles it was not fitted to, so it is not offered\./);
    same(logic.fitTiles(res), [{ pos: 'A3', label: 'C1 : M1', predicted: '#5a5aa0', measured: '#55559a', fitted: '#56569b', before: 3.2, after: 0.6 }]);
    same(logic.fitTiles({}), []);
});

test('Use this calibration is offered only for a better fit of these measurements, on a card of these filaments', () => {
    const fit = { path: 'c.json', key: 'k', res: { better: true } };
    same(logic.useState({ fit, key: 'k', card: { matches: true } }), { show: true, enabled: true, why: '' });
    assert.equal(logic.useState({ fit, key: 'k', card: { matches: true }, busy: true }).enabled, false);
    assert.equal(logic.useState({ fit, key: 'other', card: { matches: true } }).show, false, 'a measurement changed since');
    assert.equal(logic.useState({ fit: { ...fit, res: { better: false } }, key: 'k', card: { matches: true } }).show, false);
    assert.equal(logic.useState({ fit: { ...fit, res: { better: true, saved: true } }, key: 'k', card: { matches: true } }).show, false,
        'already in use');
    const mismatch = logic.useState({ fit, key: 'k', card: { matches: false, why: 'This card was printed with T1 Red and T2 Blue' } });
    assert.equal(mismatch.show, false);
    assert.equal(mismatch.why, 'This card was printed with T1 Red and T2 Blue.');
    assert.equal(logic.useState({ fit: null, key: 'k' }).show, false);
    const lateMismatch = logic.useState({ fit: { ...fit, res: { better: true, matches: false, why: 'This card was printed for the Bambu Lab P3C, but the Bambu Lab A1 mini is chosen.' } },
        key: 'k', card: {} });
    assert.equal(lateMismatch.show, false, 'the fit\'s own word on the filaments counts when the card has none');
    assert.match(lateMismatch.why, /^This card was printed for the Bambu Lab P3C/);
    assert.equal(logic.useState({ fit: { ...fit, res: { better: true, matches: false } }, key: 'k', card: { matches: true } }).show,
        true, 'the card read again since (the right printer chosen back) is the fresher word');
    assert.equal(logic.useState({ fit, key: 'k', card: { matches: true }, canSave: false }).show, false);
    assert.equal(logic.calibrationError({ success: false, error: 'This is not a Meshwright calibration card file. Choose the -card.json saved beside the card\'s 3MF.' }, 'Reading the card'),
        'This is not a Meshwright calibration card file. Choose the -card.json saved beside the card\'s 3MF.');
    assert.equal(logic.calibrationError({ success: false, thrown: 'boom' }, 'the fit'),
        'The fit did not work (boom). Try again. If it keeps happening, the Console has the details.');
});

/* ---------------------------------------------------------------- Full colour (2.4.13) */
test('the two ways, the Colours choice and the export method are remembered safely', () => {
    same(logic.WAYS, ['filaments', 'full']);
    assert.equal(logic.cleanWay('full'), 'full');
    assert.equal(logic.cleanWay(undefined), 'filaments', 'One filament per colour unless Full colour was chosen');
    assert.equal(logic.cleanWay('cmyk'), 'filaments');
    same(logic.FULL_COUNTS, [0, 16, 32, 64]);
    assert.equal(logic.cleanFullCount('32'), 32);
    assert.equal(logic.cleanFullCount(48), 0, 'a count not offered is Auto');
    assert.equal(logic.cleanFullCount(null), 0);
    same(logic.fullCountOptions().map(o => [o.value, o.label]), [['0', 'Auto'], ['16', '16'], ['32', '32'], ['64', '64']]);
    assert.ok(logic.fullCountOptions().every(o => o.title.length > 20), 'each says what it gives');
    assert.equal(logic.cleanMethod('bands'), 'bands');
    assert.equal(logic.cleanMethod('mixed'), 'mixed');
    assert.equal(logic.cleanMethod('prusa'), 'prusa');
    assert.equal(logic.cleanMethod(''), 'mixed', 'Bambu Studio mixed filaments by default');
    assert.equal(logic.printedMode('mixed'), 'sublayers');
    assert.equal(logic.printedMode('bands'), 'cycle');
    assert.equal(logic.printedMode('prusa'), 'cycle', 'ColorMix prints whole layers of each filament in turn');
    assert.equal(logic.printedMode(undefined), 'sublayers');
    assert.equal(logic.isFull({ mode: 'full', palette: [] }), true);
    assert.equal(logic.isFull({ palette: [] }), false, 'a paint from Reduce colours');
    assert.equal(logic.isFull(null), false);
});

test('the method hint says which slicer each method is for, and how the mixes come in', () => {
    const mixed = logic.methodHint('mixed');
    assert.match(mixed, /^For Bambu Studio 2\.9\.2 or later \(also Snapmaker Orca FullSpectrum\)/);
    assert.match(mixed, /Open the file on its own, on an empty plate, so the mixes come in; in Snapmaker Orca, import it as geometry instead\.$/);
    const prusaSaved = logic.exportResult({ ...EXPORTED, method: 'prusa', mixes: [{ state: 8 }, { state: 9 }] }, 'full', 'auto');
    assert.equal(prusaSaved.stepsLabel, 'To print it, in PrusaSlicer:');
    assert.ok(prusaSaved.lines.includes('2 mixed colours, each a mixed extruder: PrusaSlicer lists them after the extruders.'));
    assert.ok(!prusaSaved.lines.some(l => /Bambu/.test(l)), 'no Bambu Studio words after a PrusaSlicer export');
    assert.equal(logic.exportResult({ ...EXPORTED, method: 'mixed', mixes: [] }, 'full', 'auto').stepsLabel,
        'To print it, in Bambu Studio:');
    assert.match(logic.printedHint({ mode: 'cycle', method: 'prusa' }), /as PrusaSlicer's ColorMix prints a mix/);
    assert.match(logic.printedHint({ mode: 'cycle', method: 'bands' }), /as the layer bands print\./);
    const prusa = logic.methodHint('prusa');
    assert.match(prusa, /^For PrusaSlicer 2\.9\.6 or later: .*ColorMix/);
    assert.match(prusa, /File > Open Project/);
    assert.match(logic.exportSettingsHint({ layer_mm: 0.12, first_layer_mm: 0.2, backing: 'auto' }, 'prusa'),
        /^The layers are drawn and counted at 0\.12 mm, first layer 0\.2 mm; your slicer's own layer height decides the print\. Prusa's guide asks for 0\.15 mm layers/);
    assert.doesNotMatch(mixed, /not yet tried/);
    assert.match(logic.methodHint('bands'), /^For any slicer that paints by colour: .*Set the same layer heights in your slicer/);
    assert.match(logic.exportSettingsHint({ layer_mm: 0.12, first_layer_mm: 0.2, backing: 'auto' }, 'mixed'),
        /^The layers are drawn and counted at 0\.12 mm, first layer 0\.2 mm; your slicer's own layer height decides the print\. Bambu's guide suggests 0\.2 mm layers with a 0\.4 mm nozzle for mixed colours\. Backing: White inside a light model/);
    assert.match(logic.exportSettingsHint({ layer_mm: 0.12, first_layer_mm: 0.2, backing: 'auto' }, 'bands'),
        /^Set the same heights in your slicer \(0\.12 mm, first layer 0\.2 mm\)/);
});

test('without white or without black the colours are weaker, and the note says what to load', () => {
    assert.equal(logic.weakNote(CMYWK).text, '', 'C, M, Y, white and black: nothing to say');
    const noWhite = logic.weakNote(CMYWK.filter(i => i.code !== 'W'), { tools: true });
    assert.equal(noWhite.white, false);
    assert.equal(noWhite.text, 'There is no white to mix with, so the colours will be weaker: no light tints or pastels. '
        + 'Load white in a tool and set it to Colour to get them.');
    const noBlack = logic.weakNote(CMYWK.filter(i => i.code !== 'K'));
    assert.equal(noBlack.text, 'There is no black to mix with, so the colours will be weaker: no deep darks or shadows. '
        + 'Add a black ink to get them.');
    assert.match(logic.weakNote(CMYWK.slice(0, 3)).text, /^There is no white and no black to mix with/);
    assert.equal(logic.weakNote([{ hex: '#ffffff' }, { hex: '#000000' }, { hex: '#d22b2b' }]).text, '');
    assert.notEqual(logic.weakNote([{ hex: '#f6b921' }, { hex: '#000000' }]).text, '', 'yellow is not white');
    assert.equal(logic.weakNote([]).text, '', 'nothing known yet: nothing said');
});

test('a Full colour recipe reads in percent, and in codes in the compact list', () => {
    assert.equal(logic.partsInWords([[0, 70], [2, 30]], CMYWK), 'Cyan 70 % + Yellow 30 %');
    assert.equal(logic.partsInWords([[0, 40], [1, 30], [3, 30]], CMYWK), 'Cyan 40 % + Magenta 30 % + White 30 %');
    assert.equal(logic.partsInWords([[4, 100]], CMYWK), 'Black on its own');
    assert.equal(logic.partsInWords([[0, 1], [2, 3]], CMYWK), 'Cyan 25 % + Yellow 75 %', 'layers read as shares too');
    same(logic.partsPercent([[0, 1], [1, 1], [2, 1]]), [[0, 34], [1, 33], [2, 33]], 'whole percents that add up to 100');
    assert.equal(logic.partsCodes([[0, 70], [2, 30]], CMYWK), 'C70 Y30');
    assert.equal(logic.partsCodes([[3, 100]], CMYWK), 'W');
    assert.equal(logic.partsInWords([], CMYWK), '');
    const said = logic.describeColour({ parts: [[0, 70], [2, 30]], hex: '#519E5F', asked: '#4FA060', delta_e: 1.2,
        out_of_gamut: false }, CMYWK, 6, true);
    assert.match(said, /^Cyan 70 % \+ Yellow 30 %\. Prints as #519E5F where the model has #4FA060\. The mix matches/);
});

test('a row shows the recipe Make full colour gave it until the preview is in', () => {
    const entry = { slot: 3, hex: '#4FA060', name: 'green', share: 0.2,
        recipe: { parts: [[0, 70], [2, 30]], label: 'C70 Y30', printed_hex: '#519E5F', delta_e: 1.2, out_of_gamut: false } };
    same(logic.recipeColour(entry), { slot: 3, asked: '#4fa060', parts: [[0, 70], [2, 30]], label: 'C70 Y30',
        hex: '#519e5f', delta_e: 1.2, out_of_gamut: false });
    assert.equal(logic.recipeColour({ slot: 1, hex: '#ffffff' }), null, 'a paint from Reduce colours has no recipe');
    assert.equal(logic.recipeColour(null), null);
});

test('the line above a Full colour list names the filaments loaded', () => {
    assert.equal(logic.fullLead(24, CMYWK), '24 colours, each mixed from Cyan, Magenta, Yellow, White and Black. '
        + 'You load only those filaments; every colour is printed by mixing them.');
    assert.equal(logic.fullLead(1, []), '1 colour, each mixed from your filaments. You load only those filaments; '
        + 'every colour is printed by mixing them.');
});

// mix_preview on a Full colour paint (engine 2.4.13): shares in percent, the layer cycle
// Bambu prints with sublayers off, and the sublayers in tool order.
const FULL_MIX = {
    ratios: 'fine',
    inks: [{ hex: '#009BC3', printed_hex: '#0A9FC0', name: 'Cyan', code: 'C' }, { hex: '#C9378C', name: 'Magenta', code: 'M' },
        { hex: '#F6B921', name: 'Yellow', code: 'Y' }],
    colours: [
        { slot: 1, parts: [[0, 70], [2, 30]], pattern: [0, 2, 0, 0, 2, 0, 0, 2, 0, 0], sublayers: [[0, 0.7], [2, 0.3]], hex: '#519e5f' },
        { slot: 2, parts: [[2, 60], [1, 40]], pattern: [2, 1, 2, 1, 2], sublayers: [[1, 0.4], [2, 0.6]], hex: '#e07050' },
        { slot: 3, parts: [[1, 100]], pattern: [1], sublayers: [[1, 1]], hex: '#c9378c' },
        { slot: 4, parts: [[0, 50], [2, 50]], hex: '#7aa070' },                     // no sublayers: from the parts
        { slot: 5, parts: [[0, 50], [9, 50]], sublayers: [[0, 0.5], [9, 0.5]] },  // an ink that is not there
    ],
};

test('sublayers: each layer split by the shares, lowest tool at the bottom; the first layer the pattern\'s first', () => {
    const bands = logic.printedBands(FULL_MIX, 'sublayers');
    same(bands, [
        { slot: 1, mode: 'sublayers', pattern: ['#0a9fc0', '#f6b921'], fractions: [0.7, 0.3], first: '#0a9fc0' },
        { slot: 2, mode: 'sublayers', pattern: ['#c9378c', '#f6b921'], fractions: [0.4, 0.6], first: '#f6b921' },
        { slot: 3, pattern: ['#c9378c'] },
        { slot: 4, mode: 'sublayers', pattern: ['#0a9fc0', '#f6b921'], fractions: [0.5, 0.5], first: '#0a9fc0' },
    ]);
    const b = bands[0];
    // 0.2 mm first layer, then 0.12 mm layers: layer 1 is 0.2 to 0.32 mm, cyan to 0.284, yellow above.
    assert.equal(logic.printedInkAt(b, 0.1, 0.12, 0.2), '#0a9fc0', 'the first layer is never split');
    assert.equal(logic.printedInkAt(bands[1], 0.1, 0.12, 0.2), '#f6b921', 'it prints the first filament of the pattern');
    assert.equal(logic.printedInkAt(b, 0.25, 0.12, 0.2), '#0a9fc0');
    assert.equal(logic.printedInkAt(b, 0.29, 0.12, 0.2), '#f6b921');
    assert.equal(logic.printedInkAt(b, 0.33, 0.12, 0.2), '#0a9fc0', 'the next layer starts at the bottom again');
    assert.equal(logic.sublayerAt([0.4, 0.3, 0.3], 0.39), 0);
    assert.equal(logic.sublayerAt([0.4, 0.3, 0.3], 0.4), 1);
    assert.equal(logic.sublayerAt([0.4, 0.3, 0.3], 0.999), 2);
    assert.equal(logic.sublayerAt([0.4, 0.3, 0.3], 1), 2, 'the very top is the top sublayer');
    same(logic.printedShape(b), { len: 2, sublayers: true, period: 1, thinnest: 0.3 });
    same(logic.printedShape({ slot: 1, pattern: ['#000000', '#ffffff', '#ffffff'] }), { len: 3, sublayers: false, period: 3, thinnest: 1 });
    same(logic.printedShape(bands[2]), { len: 1, sublayers: false, period: 1, thinnest: 1 });
});

test('cycle: the recipe\'s pattern a layer at a time, up to ten layers', () => {
    const bands = logic.printedBands(FULL_MIX, 'cycle');
    same(bands[0], { slot: 1, pattern: ['#0a9fc0', '#f6b921', '#0a9fc0', '#0a9fc0', '#f6b921', '#0a9fc0', '#0a9fc0', '#f6b921', '#0a9fc0', '#0a9fc0'] });
    assert.equal(logic.MAX_BANDS, 10);
    same([0.1, 0.25, 0.37].map(z => logic.printedInkAt(bands[0], z, 0.12, 0.2)), ['#0a9fc0', '#f6b921', '#0a9fc0']);
    assert.equal(logic.printedBands(FULL_MIX, 'cycle').length, 3, 'parts in percent with no pattern give no cycle; a missing ink none');
    const opts = logic.printedOptions({ mix: FULL_MIX, mode: 'sublayers' });
    assert.equal(opts.bands[0].mode, 'sublayers');
    assert.equal(logic.printedOptions({ mix: FULL_MIX, mode: 'nonsense' }).bands[0].mode, undefined, 'anything else draws a cycle');
});

test('the fade of sublayers: one repeat is one layer', () => {
    // C70 Y30 at 0.12 mm from 60 cm: 87 cycles a degree, long blended.
    assert.equal(logic.printedWeight({ len: 2, layer_mm: 0.12, distance_mm: 600, period: 1 }), 0);
    // Up close at 0.2 mm: 21.8 cycles a degree, seen.
    assert.equal(logic.printedWeight({ len: 2, layer_mm: 0.2, distance_mm: 250, period: 1 }), 1);
    // A layer four pixels tall is drawn (each pixel averages its sublayers); a layer a pixel is the predicted colour.
    assert.equal(logic.printedWeight({ len: 2, layer_mm: 0.12, layers_per_pixel: 0.25, period: 1 }), 1);
    assert.equal(logic.printedWeight({ len: 2, layer_mm: 0.12, layers_per_pixel: 1, period: 1 }), 0);
    assert.equal(logic.printedWeight({ len: 1, layer_mm: 0.12, distance_mm: 4000, period: 1 }), 1);
});

test('dithered patches: the same dither numbers as the engine, each filament its share of them', () => {
    // engine/cmyk/dither.py threshold, worked in Python.
    const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} vs ${b}`);
    near(logic.ditherThreshold(3, 5, 7, false), 0.343766846611);
    near(logic.ditherThreshold(3, 5, 7, true), 0.414051815102);
    near(logic.ditherThreshold(12, 0, 40, false), 0.484950359923);
    near(logic.ditherThreshold(0, 9, 2, true), 0.367602643354);
    near(logic.ditherThreshold(3, 5, 7, false, true), 0.163426959112);
    // dither.opposed: a wall running x against y is counted along ix - iy.
    same([[0.7, 0.7], [0.7, -0.7], [1, 0.04], [1, 0.2]].map(([x, y]) => logic.ditherOpposed(x, y)),
        [true, false, false, true]);
    assert.equal(logic.DITHER_OPPOSED, 0.05);
    // Along such a wall (x up, y down by the same) the number moves from cell to cell.
    const along = [0, 1, 2, 3, 4].map(i => logic.ditherThreshold(i, -i, 0, false, true));
    assert.equal(new Set(along.map(v => v.toFixed(6))).size, 5);
    same(logic.ditherGrouped([1, 3, 1, 1, 1, 3, 1, 1, 3, 1]), [1, 1, 1, 1, 1, 1, 1, 3, 3, 3]);
    same(logic.ditherGrouped([2, 0, 2]), [2, 2, 0], 'in the order they first come');
    same(logic.SEGMENTS, [2, 4, 8]);
    assert.equal(logic.CELL_TOP_MM, 1);
    assert.equal(logic.ditherIsTop(0.7), true);
    assert.equal(logic.ditherIsTop(-0.95), true, 'an underside counts too, as the engine takes |normal z|');
    assert.equal(logic.ditherIsTop(0.69), false);
    same(logic.cleanExport({ segment_mm: '8' }).segment_mm, 8);
    same(logic.cleanExport({ segment_mm: 3 }).segment_mm, 4, 'a length not offered goes back to 4 mm');
    same(logic.segmentOptions().map(o => o.label), ['2 mm', '4 mm', '8 mm']);
    assert.ok(logic.segmentOptions().every(o => o.title.length > 20));

    assert.equal(logic.cleanMethod('dither'), 'dither');
    assert.equal(logic.printedMode('dither'), 'dither');
    assert.match(logic.methodHint('dither'), /^For any slicer that paints by colour: .*flat tops too/);
    assert.match(logic.exportSettingsHint({ segment_mm: 2 }, 'dither'),
        /Patches: 2 mm long on the walls, 1 mm squares on flat tops\./);
    assert.doesNotMatch(logic.exportSettingsHint({ segment_mm: 2 }, 'bands'), /Patches/);

    const bands = logic.printedBands(FULL_MIX, 'dither');
    same(bands[0], { slot: 1, mode: 'dither', pattern: [...Array(7).fill('#0a9fc0'), ...Array(3).fill('#f6b921')] });
    same(bands[1], { slot: 2, mode: 'dither', pattern: ['#f6b921', '#f6b921', '#f6b921', '#c9378c', '#c9378c'] },
        'each filament together, in the order the cycle first has it');
    same(bands[2], { slot: 3, pattern: ['#c9378c'] }, 'one filament is not dithered');
    same(logic.printedShape(bands[0]), { len: 10, sublayers: false, dither: true, period: 1, thinnest: 1 });

    // Over a wall of 200 x 200 cells the filaments take their shares, and no row of ten
    // cells along a layer strays from 7 to 3 by more than a cell either way.
    let cyan = 0;
    for (let k = 0; k < 200; k++) {
        let run = 0;
        for (let i = 0; i < 200; i++) {
            const hit = logic.ditherInkAt(bands[0], { x: i * 4 + 2, y: 1, z: 0.2 + k * 0.12 + 0.06, layer_mm: 0.12,
                first_layer_mm: 0.2, segment_mm: 4 }) === '#0a9fc0';
            cyan += hit; run += hit;
            if (i % 10 === 9) { assert.ok(run >= 6 && run <= 8, `layer ${k}: ${run} of 10`); run = 0; }
        }
    }
    assert.ok(Math.abs(cyan / 40000 - 0.7) < 0.005, `${cyan}`);
    // A top: 1 mm squares across x and y.
    let top = 0;
    for (let i = 0; i < 100; i++) {
        for (let j = 0; j < 100; j++) {
            top += logic.ditherInkAt(bands[0], { x: i + 0.5, y: j + 0.5, z: 10, top: true, layer_mm: 0.12,
                first_layer_mm: 0.2 }) === '#0a9fc0';
        }
    }
    assert.ok(Math.abs(top / 10000 - 0.7) < 0.005, `${top}`);
    assert.equal(logic.ditherInkAt({ pattern: ['#123456'] }, { x: 5 }), '#123456');

    // The fade: 4 mm patches are plain at arm's length; 1 mm squares from across the room blend.
    assert.equal(logic.ditherWeight({ len: 10, cell_mm: 4, distance_mm: 600 }), 1);
    // 1 mm squares from 4 m: 35 cycles a degree, between the eye's 25 and 50: partly seen.
    const far = logic.ditherWeight({ len: 10, cell_mm: 1, distance_mm: 4000 });
    assert.ok(far > 0.5 && far < 0.7, `${far}`);
    assert.equal(logic.ditherWeight({ len: 10, cell_mm: 1, distance_mm: 0 }), 1, 'as you zoom: drawn while the screen can');
    assert.equal(logic.ditherWeight({ len: 10, cell_mm: 4, distance_mm: 600, cells_per_pixel: 1 }), 0, 'under a pixel');
    assert.equal(logic.ditherWeight({ len: 1, cell_mm: 1, distance_mm: 4000 }), 1);
    assert.match(logic.printedHint({ mode: 'dither', segment_mm: 8 }), /small patches of its filaments.*8 mm long on the walls, 1 mm squares/);
    const opts = logic.printedOptions({ mix: FULL_MIX, mode: 'dither', segment_mm: 2 });
    same([opts.segment_mm, opts.top_mm, opts.top_nz, opts.bands[0].mode], [2, 1, 0.7, 'dither']);
});

test('the shader picks a dithered cell and fades it as ditherInkAt and ditherWeight do', () => {
    const viewer = fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8');
    const [a, b] = logic.DITHER_STEPS;
    const lit = v => String(v).replace('.', '\\.');
    assert.match(viewer, new RegExp(`fract\\(0\\.5 \\+ printedIx \\* ${lit(a)} \\+ printedIy \\* ${lit(b)} \\+ printedKd \\* ${lit(logic.TOP_LAYER_STEP)}\\)`));
    assert.match(viewer, new RegExp(`fract\\(0\\.5 \\+ printedAlong \\* ${lit(a)} \\+ printedKd \\* ${lit(b)}\\)`));
    assert.match(viewer, /float printedKd = floor\(printedU \+ 1e-4\);/, 'a face on a layer boundary takes the layer above');
    assert.match(viewer, new RegExp(`-printedNormal\\.x \\* printedNormal\\.z\\s*> ${lit(logic.DITHER_OPPOSED)} \\* `),
        'engine nx * ny is -(viewer x * z)');
    assert.match(viewer, /printedOpposed \? printedIx - printedIy : printedIx \+ printedIy/);
    assert.match(viewer, /float printedX = \(vPrintedPos\.x - printedMinX\) \* printedUnit;/, 'engine x from the lowest corner');
    assert.match(viewer, /float printedY = \(printedMaxZ - vPrintedPos\.z\) \* printedUnit;/, 'engine y is viewer -z');
    assert.match(viewer, /abs\(printedNormal\.y\) >= printedTopNz \* printedNormalLen/);
    assert.match(viewer, /float printedNormalLen = max\(length\(printedNormal\), 1e-20\);/);
    assert.match(viewer, /printedDistance \* 0\.017453292519943295 \/ \(2\.0 \* printedCell\)/, 'a pair of cells');
    assert.match(viewer, /smoothstep\(printedAaFrom, printedAaTo, max\(printedDxy \/ printedCell, printedDu\)\)/);
    assert.match(viewer, /data\[row \+ 1\] = b\.dither \? 2 : \(b\.sublayers \? 1 : 0\);/);
});

test('the full-colour export result: mixed filaments for Bambu Studio, or layer bands', () => {
    const mixed = logic.exportResult({
        success: true, method: 'mixed', path: 'C:/prints/frog-full.3mf', readme: 'C:/prints/frog-full-how-to-print.txt',
        filaments: [{ tool: 1, name: 'cyan' }, { tool: 2, name: 'Magenta' }, { tool: 3, name: 'Yellow' }, { tool: 4, name: 'White' }, { tool: 5, name: 'Black' }],
        mixes: [{ state: 6, label: 'C70 Y30' }, { state: 7, label: 'M60 Y40' }],
        backing: { tool: 4, name: 'White', why: 'The model is mostly light.' }, layer_mm: 0.12, layers: 300,
        slicer_steps: ['Open this file on its own in Bambu Studio 2.5.3 or later, on an empty plate.', '  '],
    }, 'full', 'auto');
    assert.equal(mixed.title, 'Full-colour 3MF saved');
    assert.equal(mixed.file, 'frog-full.3mf');
    assert.equal(mixed.stepsLabel, 'To print it, in Bambu Studio:');
    same(mixed.lines, [
        'Filaments: T1 Cyan, T2 Magenta, T3 Yellow, T4 White, T5 Black.',
        '2 mixed colours, each a mixed filament: Bambu Studio lists them after the filaments.',
        'Backing inside the walls: T4 White. The model is mostly light.',
        'These steps are saved beside it too, in frog-full-how-to-print.txt.',
    ]);
    same(mixed.steps, ['Open this file on its own in Bambu Studio 2.5.3 or later, on an empty plate.']);
    // The notes could not be saved: no line pointing at a file that is not there.
    const noReadme = logic.exportResult({ success: true, method: 'mixed', path: 'C:/prints/frog-full.3mf', mixes: [] }, 'full');
    assert.ok(!noReadme.lines.some(l => l.includes('saved beside it')));
    const bands = logic.exportResult({ success: true, method: 'bands', path: 'C:/p/a.3mf', layer_mm: 0.12, first_layer_mm: 0.2,
        layers: 100, faces_before: 1000, faces_after: 5000, mixed_colours: 3, backing: null }, 'full', 'none');
    assert.equal(bands.stepsLabel, 'Before you print, in your slicer:');
    assert.ok(bands.lines.includes('0.12 mm layers, first layer 0.2 mm, 100 layers in all: 3 mixed colours cut into bands, 1,000 triangles became 5,000.'));
    assert.equal(logic.exportResult({ success: true, method: 'mixed', mixes: [] }, 'full').lines[0],
        'No colour needed mixing: each prints in one filament.');
    const dither = logic.exportResult({ success: true, method: 'dither', path: 'C:/p/a.3mf', layer_mm: 0.12, first_layer_mm: 0.2,
        layers: 100, faces_before: 1000, faces_after: 50000, mixed_colours: 3, backing: null, segment_mm: 4 }, 'full', 'none');
    assert.equal(dither.stepsLabel, 'Before you print, in your slicer:');
    assert.ok(dither.lines.includes('0.12 mm layers, first layer 0.2 mm, 100 layers in all: 3 mixed colours cut into patches, 1,000 triangles became 50,000.'));
    assert.ok(dither.lines.includes('Patches 4 mm long on the walls and 1 mm squares on flat tops, each one filament.'));
    assert.equal(logic.exportError({ success: false }, 'full'),
        'The full-colour 3MF could not be saved. Try again. If it keeps happening, the Console has the details.');
});

test('with layer bands chosen, the Printed colours are the colours the bands print as', () => {
    const mix = { colours: [{ slot: 1, hex: '#519E5F', cycle_hex: '#4F9A60' }, { slot: 2, hex: '#C9378C' }] };
    const pal = [{ slot: 1, hex: '#4fa060' }, { slot: 2, hex: '#c9378c' }];
    same(logic.viewPalette(pal, mix, 'ideal', { cycle: true }).map(e => e.hex), ['#4f9a60', '#c9378c'],
        'the cycle\'s own prediction, else the mix\'s');
    same(logic.viewPalette(pal, mix, 'printed').map(e => e.hex), ['#519e5f', '#c9378c'], 'sublayers: the mix\'s');
});

test('the page: two ways at the top of Colour printing, the Use CMYK pieces moved into Full colour, not copied', () => {
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    const ids = [...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]);
    const twice = ids.filter((id, i) => ids.indexOf(id) !== i);
    same(twice, [], 'no id appears twice');
    assert.doesNotMatch(html, /id="chkColourMix"/, 'the Use CMYK checkbox is gone');
    assert.doesNotMatch(html, />Use CMYK</);
    assert.match(html, /To print many more colours by mixing\s+cyan, magenta, yellow, white and black, choose Full colour above\./);
    const card = html.slice(html.indexOf('id="cardColour"'), html.indexOf('</section>', html.indexOf('id="cardColour"')));
    const at = s => { const i = card.indexOf(s); assert.ok(i >= 0, s); return i; };
    assert.ok(at('name="colourWay" value="filaments"') < at('id="colourSource"'), 'the switch is the first thing under the intro');
    assert.ok(at('name="colourWay" value="full"') < at('id="colourWayFilaments"'));
    const fullStart = at('id="colourWayFull"'), detail = at('id="colourDetail"');
    for (const id of ['colourTools', 'colourInksBlock', 'colourFullWeak', 'selFullCount']) {
        const i = at(`id="${id}"`);
        assert.ok(i > fullStart && i < detail, `${id} is in the Full colour block, before the detail and Make full colour`);
    }
    assert.ok(at('id="btnColourFull"') > detail, 'Make full colour comes after the detail, beside Reduce colours');
    for (const id of ['colourMixView', 'colourMixDistance', 'colourMixStats', 'colourMixExport', 'colourFullMethod',
        'btnFullExport', 'colourMixCal', 'btnMixCard']) {
        assert.ok(at(`id="${id}"`) > at('id="colourMix"'), `${id} is in Full colour's result`);
    }
    assert.ok(at('id="btnMixCard"') > at('id="colourMixCal"'), 'the card is made from the calibration block');
    for (const [view, label] of [['asked', 'Model\'s colours'], ['ideal', 'Printed colours'], ['printed', 'Layers'], ['reach', 'Out of reach']]) {
        assert.match(card, new RegExp(`data-view="${view}"[^>]*>${label}</button>`), label);
    }
});

test('a Full colour answer has no shared recipe list: the summary says each colour is its own mix', () => {
    const fine = { ratios: 'fine', inks: CMYWK, colours: MIX.colours };
    const said = logic.summary(fine, PALETTE);
    assert.equal(said.line, logic.summary(MIX, PALETTE).line, 'the same verdict on the colours');
    assert.match(said.small, /^Each colour is its own mix of these 5 filaments, in shares of 5 % or 10 %\. ΔE is how different/);
    assert.doesNotMatch(said.small, /recipe/);
});

test('white and black are judged as the engine judges them', () => {
    assert.equal(logic.weakNote([{ hex: '#d0d0d0' }, { hex: '#000000' }]).white, true, 'a light grey (L* 83) lightens like a white');
    assert.equal(logic.weakNote([{ hex: '#fce300' }, { hex: '#000000' }]).white, false, "Bambu's yellow (L* 89) is not a white");
    assert.equal(logic.weakNote([{ hex: '#ffffff' }, { hex: '#3a3a6a', code: 'K' }]).black, true, 'the ink lettered K is the black');
    assert.equal(logic.weakNote([{ hex: '#ffffff' }, { hex: '#1e3a1e' }]).black, true, 'darker than L* 35');
    assert.equal(logic.weakNote([{ hex: '#ffffff' }, { hex: '#2e9d4b' }]).black, false, 'a mid green is not a black');
});
