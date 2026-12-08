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

test('the source key changes with the printer, its layer height, a tool, or an ink', () => {
    const fdm = { id: 'p3c', technology: 'fdm', layer_mm: 0.2 };
    const tools = logic.cleanTools({ count: 2, slots: [{ role: 'colour', hex: '#009BC3' }, { role: 'colour', hex: '#C9378C' }] });
    const src = { use: 'tools', tools };
    const key = logic.sourceKey(src, fdm, []);
    assert.notEqual(logic.sourceKey(src, { ...fdm, layer_mm: 0.12 }, []), key);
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
