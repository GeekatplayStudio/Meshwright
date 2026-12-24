/*
 * Make printable (ui/js/flow.js): what the card sends the engine, what it remembers,
 * and how a run's report is put into words.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

// Cost and time's logic words the money and cleans the cost inputs; it loads first, as on the page.
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
for (const file of ['cost.js', 'flow.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js', file), 'utf8'), context);
}
const { logic } = context.window.meshwrightFlow;
const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);

const FDM = { id: 'bambu lab|a1 mini', name: 'Bambu Lab A1 mini', technology: 'fdm', layer_mm: 0.2, holds: 4 };
const RESIN = { id: 'elegoo|saturn 4 ultra', name: 'Elegoo Saturn 4 Ultra', technology: 'resin', layer_mm: 0.05, holds: 0 };

const summary = (id, extra = {}) => ({ state_id: id, score: 40, verdict: 'Needs repair', watertight: false,
    issues: 3, critical: 1, faces: 1000, size_mm: [60, 40, 20], ...extra });

// What engine/flow.py sends for the demo model on an A1 mini.
const DEMO = {
    printer: 'Bambu Lab A1 mini',
    steps: [
        { id: 'repair', title: 'Repair', status: 'done', detail: 'Closed 2 holes; fixed normals',
            before: summary(1), after: summary(2, { score: 96, watertight: true, issues: 0, critical: 0 }) },
        { id: 'scale', title: 'Size', status: 'skipped', detail: '60 mm on its longest side looks right.',
            before: summary(2, { score: 96, watertight: true }), after: summary(2, { score: 96, watertight: true }) },
        { id: 'walls', title: 'Walls', status: 'skipped', detail: 'Every wall is at least 0.8 mm (thinnest 1.20 mm).',
            before: summary(2, { score: 96, watertight: true }), after: summary(2, { score: 96, watertight: true }) },
        { id: 'check', title: 'Print check', status: 'done', detail: 'Printable on the Bambu Lab A1 mini.',
            report: { printable: true, verdict: 'Printable', issues: [] },
            before: summary(2, { score: 96, watertight: true }), after: summary(2, { score: 96, watertight: true }) },
        { id: 'cost', title: 'Cost and time', status: 'done', detail: 'About 26.7 g of PLA, 1 h 20 min.',
            estimate: { technology: 'fdm', material: 'PLA', grams: 26.7, total_g: 26.7, metres: 8.96, cost: 0.53,
                price_per_kg: 20, seconds: 4800, duration: '1 h 20 min', band: { material: 0.25, time: 0.35 },
                printer: 'Bambu Lab A1 mini' },
            before: summary(2, { score: 96, watertight: true }), after: summary(2, { score: 96, watertight: true }) },
    ],
    before: summary(1), after: summary(2, { score: 96, watertight: true, issues: 0, critical: 0 }),
    stopped: null, changed: ['Repair'], seconds: 3.24,
};

/* ---------------------------------------------------------------- remembering */
test('every step starts ticked, and only a step turned off stays off', () => {
    same(logic.readChoices(null).steps,
        { repair: true, scale: true, walls: true, orient: false, base: true, fit: false, hollow: false, colours: true,
          check: true, cost: true, slicer: false });
    same(logic.readChoices({ steps: { walls: false, nonsense: false } }).steps,
        { repair: true, scale: true, walls: false, orient: false, base: true, fit: false, hollow: false, colours: true,
          check: true, cost: true, slicer: false });
    same(logic.readChoices({ steps: { orient: true } }).steps.orient, true, 'Stand for printing only when turned on');
    same(logic.readChoices({ steps: { hollow: true } }).steps.hollow, true, 'Hollow only when turned on');
    same(logic.readChoices({ steps: { hollow: 'yes' } }).steps.hollow, false, 'only a real tick turns it on');
    same(logic.chosen({ steps: { hollow: true, orient: true } }),
        ['repair', 'scale', 'walls', 'orient', 'base', 'hollow', 'colours', 'check', 'cost'], 'after the turn, before the check and the cost');
    same(logic.chosen({ steps: { orient: true, check: false } }), ['repair', 'scale', 'walls', 'orient', 'base', 'colours', 'cost']);
    same(logic.readChoices({ steps: 'garbage' }).steps.cost, true, 'a broken memory is ignored');
    same(logic.chosen(logic.readChoices({ steps: { repair: false, cost: false } })), ['scale', 'walls', 'base', 'colours', 'check']);
    same(logic.chosen({ steps: { cost: true, repair: true } }), ['repair', 'scale', 'walls', 'base', 'colours', 'check', 'cost'],
        'always in the order the engine runs them');
    same(logic.chosen({ steps: { slicer: true, fit: true, orient: true } }),
        ['repair', 'scale', 'walls', 'orient', 'base', 'fit', 'colours', 'check', 'cost', 'slicer'],
        'cut to fit after the turn; the slicer last');
    same([logic.readChoices({ steps: { fit: 1, slicer: 'yes' } }).steps.fit,
        logic.readChoices({ steps: { fit: 1, slicer: 'yes' } }).steps.slicer], [false, false],
        'only a real tick turns on Cut to fit and Open in slicer');
});

test('the longest side is a size in millimetres, or empty', () => {
    same(logic.longest(''), { mm: 0 });
    same(logic.longest('  '), { mm: 0 });
    same(logic.longest('120'), { mm: 120 });
    same(logic.longest('62,5'), { mm: 62.5 }, 'a decimal comma, as in Russian');
    assert.match(logic.longest('0').error, /^Type the longest side in millimetres/);
    assert.match(logic.longest('-4').error, /^Type the longest side/);
    assert.match(logic.longest('abc').error, /^Type the longest side/);
    assert.match(logic.longest('200000').error, /more than 100 metres/);
});

/* ---------------------------------------------------------------- what is sent */
test('a filament printer: its nozzle, layer and holds, and the cost card\'s choices', () => {
    const a = logic.args({
        printer: FDM, steps: ['repair', 'scale', 'walls', 'check', 'cost'], fixScale: false, longestMm: 0,
        nozzle: 0.4, unit: 'mm', cost: { material: 'petg', infill: '22', perKg: '24,99', perLitre: '40' },
    });
    same(a, ['bambu lab|a1 mini', ['repair', 'scale', 'walls', 'check', 'cost'], false, 0, 0.4, 0.2, 'mm',
        'PETG', 22, 24.99, 0, 4, '', true]);
    assert.equal(logic.args({ printer: FDM, steps: ['slicer'], slicer: 'orca' })[12], 'orca', 'the slicer chosen in Export file');
});

test('a resin printer: no nozzle, no holds, and its price by the litre', () => {
    const a = logic.args({ printer: RESIN, steps: ['check'], fixScale: true, longestMm: 80, nozzle: 0.4,
        unit: 'cm', cost: { perKg: '25', perLitre: '35' } });
    same(a, ['elegoo|saturn 4 ultra', ['check'], true, 80, 0, 0.05, 'cm', 'PLA', 15, 0, 35, 0, '', true]);
    assert.equal(logic.args({ printer: RESIN, steps: ['slicer'], align: false })[13], false, 'Align to origin unticked');
});

test('nothing remembered: the usual material and infill, no money', () => {
    const a = logic.args({ printer: FDM, steps: ['cost'], unit: 'parsecs', cost: null });
    same(a.slice(6), ['mm', 'PLA', 15, 0, 0, 4, '', true]);
    same(logic.args({ printer: FDM, steps: ['repair', 'paint'] })[1], ['repair'], 'only steps the engine knows');
});

test('the nozzle is read as the cost card reads it', () => {
    assert.equal(logic.nozzle(FDM, '0.6'), 0.6);
    assert.equal(logic.nozzle(FDM, ''), 0);
    assert.equal(logic.nozzle(FDM, '9'), 0, 'not a nozzle');
    assert.equal(logic.nozzle(RESIN, '35'), 0, 'resin: the box holds the pixel size');
});

test('the printer line says the machine, its nozzle and its layers', () => {
    assert.equal(logic.printerLine(FDM, 0.4), 'Bambu Lab A1 mini · 0.4 mm nozzle · 0.2 mm layers');
    assert.equal(logic.printerLine(RESIN, 0), 'Elegoo Saturn 4 Ultra · resin · 0.05 mm layers');
    assert.equal(logic.printerLine(null), 'No printer chosen yet.');
});

test('why the button cannot be pressed, in the order to put it right', () => {
    const ok = { bridge: true, model: true, printer: FDM, steps: ['repair'], longest: { mm: 0 } };
    assert.equal(logic.blocked(ok), '');
    assert.equal(logic.blocked({ ...ok, bridge: false }), 'missing');
    assert.equal(logic.blocked({ ...ok, model: false }), 'Open a model first.');
    assert.equal(logic.blocked({ ...ok, printer: null }), 'Choose your printer in Print check first.');
    assert.equal(logic.blocked({ ...ok, steps: [] }), 'Tick at least one step.');
    assert.match(logic.blocked({ ...ok, longest: logic.longest('x') }), /^Type the longest side/);
});

/* ---------------------------------------------------------------- the report */
test('a broken model repaired: a row per step, the change beside Repair, and the cost figures', () => {
    const rows = logic.rows(DEMO, { symbol: '£', unit: 'mm' });
    same(rows.map(r => [r.id, r.word, r.tone]), [
        ['repair', 'Done', 'good'], ['scale', 'Nothing needed', 'quiet'], ['walls', 'Nothing needed', 'quiet'],
        ['check', 'Done', 'good'], ['cost', 'Done', 'good'],
    ]);
    same(rows[0].change, ['Score 40 → 96', 'Watertight: no → yes']);
    same(rows[1].change, [], 'a step that changed nothing shows no before and after');
    assert.equal(rows[0].detail, 'Closed 2 holes; fixed normals');
    const cost = rows[4];
    same(cost.figures.map(f => [f.key, f.value, f.band]), [
        ['material', '27 g', 'could be 25 % more or less'],
        ['cost', '£0.53', 'could be 25 % more or less'],
        ['time', 'about 1 h 20 min', 'could be 35 % more or less'],
    ], 'each figure carries how far off it may be');
    same(cost.actions, [{ act: 'cost', label: 'Open Cost and time' }]);
    same(logic.headline(DEMO), { text: 'Ready to print on the Bambu Lab A1 mini.', tone: 'good' });
    const fragile = { ...DEMO, steps: DEMO.steps.map(s => (s.id === 'check'
        ? { ...s, report: { printable: true, verdict: 'Prints, with fragile detail', issues: ['Fragile detail'] } } : s)) };
    same(logic.headline(fragile), { text: 'Prints on the Bambu Lab A1 mini, with something to look at in Print check below.', tone: 'good' },
        'printable with listed problems is not simply "ready"');
    same(logic.summary(DEMO), ['Changed: Repair. Undo takes back one step at a time.'],
        'one step changed it: its own row already says how');
    const passes = { ...DEMO, changed: ['Repair', 'Walls'], steps: DEMO.steps.map(s => (s.id === 'walls'
        ? { ...s, status: 'done', before: summary(2), after: summary(4) } : s)) };
    assert.equal(logic.summary(passes)[0], 'Changed: Repair, Walls. Undo takes back one change at a time. '
        + 'Walls made 2 changes, so it takes 2 presses.', 'thickened in two passes: two presses of Undo');
    // States undone before the run: numbers carry on from the highest ever made (here 9).
    const afterUndo = { ...DEMO, changed: ['Repair', 'Walls'], steps: [
        { ...DEMO.steps[0], before: summary(1), after: summary(10) },
        { ...DEMO.steps[2], status: 'done', detail: 'Thin surface 100.0% → 0.0% in 2 steps (walls of at least 0.8 mm).',
            before: summary(10), after: summary(12) }] };
    same(logic.presses(afterUndo).map(p => [p.id, p.n]), [['repair', 1], ['walls', 2]]);
    const wallsFirst = { steps: [{ id: 'walls', status: 'done', before: summary(1), after: summary(9),
        detail: 'Thin surface 12.0% → 0.0% in 3 steps (walls of at least 0.8 mm).' }] };
    same(logic.presses(wallsFirst).map(p => p.n), [3], 'walls first after an undo: its own pass count');
    same(logic.presses({ steps: [{ id: 'walls', status: 'done', before: summary(1), after: summary(9), detail: '' }] })
        .map(p => p.n), [null], 'unknown, and then nothing is claimed');
    const two = { ...DEMO, changed: ['Repair', 'Walls'] };
    assert.equal(logic.summary(two)[1], 'Overall: Score 40 → 96 · Watertight: no → yes.');
    assert.equal(logic.took(DEMO.seconds), 'Took 3.2 s.');
    assert.equal(logic.took(0.04), 'Took under a second.');
});

test('a model in the wrong units: the size is pointed out, the box and the Scale card offered', () => {
    const flow = {
        printer: 'Bambu Lab A1 mini', stopped: null, changed: [], seconds: 0.4,
        before: summary(1, { size_mm: [0.06, 0.06, 0.06] }), after: summary(1, { size_mm: [0.06, 0.06, 0.06] }),
        steps: [
            { id: 'scale', title: 'Size', status: 'advice',
                detail: "0.06 mm on its longest side is probably the wrong units. If it was made in metres, it is 60 mm. Tick 'Put the size right' or use the Scale card.",
                before: summary(1), after: summary(1) },
            { id: 'check', title: 'Print check', status: 'skipped', reason: 'size_wrong', detail: 'Not measured: ...', before: summary(1), after: summary(1) },
        ],
    };
    const rows = logic.rows(flow);
    assert.equal(rows[0].word, 'Your call');
    same([rows[1].word, rows[1].tone], ['Not measured', 'warn'], 'skipped for the size, not because it was fine');
    // Size unticked: the engine still says why it did not measure.
    same(logic.rows({ steps: [flow.steps[1]] })[0].word, 'Not measured');
    same(rows[0].actions, [{ act: 'tick', label: 'Tick Put the size right' }, { act: 'scale', label: 'Open Fix scale' }]);
    same(logic.headline(flow), { text: 'Finished, with something for you to decide.', tone: 'warn' });
    same(logic.summary(flow), ['Nothing was changed.'], 'not "nothing needed": something does');
});

test('the size put right: the before and after size beside the step', () => {
    const step = { id: 'scale', title: 'Size', status: 'done', detail: 'It was made in metres: now 60 mm on its longest side.',
        before: summary(1, { size_mm: [0.06, 0.06, 0.06] }), after: summary(2, { size_mm: [60, 60, 60] }) };
    same(logic.rows({ steps: [step] })[0].change, ['Size 0.06 × 0.06 × 0.06 mm → 60 × 60 × 60 mm']);
});

test('a model already fine: nothing needed changing', () => {
    const flow = { ...DEMO, changed: [], after: DEMO.before,
        steps: DEMO.steps.map(s => ({ ...s, status: s.id === 'repair' ? 'skipped' : s.status, after: s.before })) };
    flow.steps[0] = { ...flow.steps[0], after: flow.steps[0].before };
    same(logic.summary(flow), ['Nothing needed changing.']);
});

test('a change refused, a failed step and a check that is not printable each point somewhere', () => {
    const rows = logic.rows({ steps: [
        { id: 'repair', status: 'kept', detail: 'Repair would have made it worse (lost detail), so the model was kept as it was.' },
        { id: 'walls', status: 'kept', detail: '12.0% of the surface is thinner than 0.8 mm...' },
        { id: 'check', status: 'advice', detail: 'Detail too fine for this printer.',
            report: { printable: false, verdict: 'Detail too fine', issues: ['Detail finer than this printer can make'] } },
        { id: 'cost', status: 'failed', detail: 'The model is not closed, so its volume is unknown. Repair it first.' },
    ] });
    same(rows.map(r => [r.title, r.word, r.tone]), [['Repair', 'Kept as it was', 'warn'], ['Walls', 'Kept as it was', 'warn'],
        ['Print check', 'Your call', 'warn'], ['Cost and time', 'Failed', 'bad']]);
    same(rows[0].actions.map(a => a.act), ['repair']);
    same(rows[1].actions.map(a => a.act), ['walls']);
    same(rows[2].actions.map(a => a.act), ['printer']);
    same(rows[2].issues, ['Detail finer than this printer can make']);
    same(rows[3].actions, []);
    same(logic.headline({ steps: [{ id: 'cost', status: 'failed' }] }).tone, 'bad');
    same(logic.headline({ printer: 'X1', steps: [{ id: 'check', status: 'advice' }] }),
        { text: 'Not ready for the X1 yet. See Print check below.', tone: 'warn' });
});

test('stopped between steps: where it stopped, and what was kept', () => {
    const flow = { ...DEMO, steps: DEMO.steps.slice(0, 2), stopped: 'walls' };
    same(logic.headline(flow), { text: 'Stopped before Walls.', tone: 'warn' });
    same(logic.summary(flow), [
        'Changed: Repair. Undo takes back one step at a time.',
        'Stopped before Walls. Press Make printable to carry on.',
    ]);
});

test('stopped part-way through thickening: the walls it had done are said to be kept', () => {
    const flow = { ...DEMO, steps: DEMO.steps.slice(0, 2), stopped: 'walls', changed: ['Repair'],
        after: summary(3, { score: 96, watertight: true }) };
    same(logic.headline(flow), { text: 'Stopped during Walls.', tone: 'warn' });
    const lines = logic.summary(flow);
    assert.equal(lines[0], 'Changed: Repair, Walls (part of it). Undo takes back one step at a time.');
    assert.equal(lines[1], 'Stopped during Walls: what it had done by then is kept. Press Make printable to carry on.');
    const none = logic.summary({ steps: [], before: summary(1), after: summary(2), stopped: 'walls', changed: [] });
    assert.equal(none[0], 'Changed: Walls (part of it). Undo takes back one step at a time.');
});

test('while it runs: the steps, then the one under way, then stopping', () => {
    assert.equal(logic.running(['repair', 'scale', 'walls'], null), 'Working through Repair, Size and Walls.');
    assert.equal(logic.running(['cost'], null), 'Working on Cost and time.');
    assert.equal(logic.running(['repair', 'scale', 'walls', 'check', 'cost'], 'walls'), 'Now: Walls (step 3 of 5).');
    assert.equal(logic.stopping('walls'), 'Stopping after Walls. The steps already done stay done.');
    assert.equal(logic.stopping(null), 'Stopping. The steps already done stay done.');
    same(logic.STEP_OF_JOB, { repair: 'repair', walls: 'walls', orient: 'orient', cut_flat_bottom: 'base', cut_to_fit: 'fit', hollow: 'hollow',
        colours: 'colours', printability: 'check' });
});

test('Hollow: off unless ticked, sent only when ticked, and its row opens the card when it hollowed', () => {
    const hollow = logic.STEPS.find(s => s.id === 'hollow');
    assert.ok(hollow && hollow.optIn, 'opt-in, like Stand for printing');
    assert.equal(logic.STEPS.map(s => s.id).join(' '),
        'repair scale walls orient base fit hollow colours check cost slicer', 'the engine\'s order');
    same(logic.args({ printer: RESIN, steps: undefined })[1], ['repair', 'scale', 'walls', 'base', 'colours', 'check', 'cost'],
        'nothing ticked: the engine\'s own steps, without the opt-in ones');
    same(logic.args({ printer: RESIN, steps: ['hollow', 'cost'] })[1], ['hollow', 'cost']);
    const rows = logic.rows({ steps: [
        { id: 'hollow', title: 'Hollow', status: 'done', detail: 'Hollowed to a 2 mm wall with 2 drain holes: 195 → 55 ml of resin.' },
    ] });
    same([rows[0].title, rows[0].word, rows[0].tone], ['Hollow', 'Done', 'good']);
    same(rows[0].actions, [{ act: 'hollow', label: 'Open Hollow' }]);
    const skipped = logic.rows({ steps: [{ id: 'hollow', status: 'skipped',
        detail: 'Hollowing is for resin printers. A filament printer fills the inside with sparse infill by itself.' }] });
    same([skipped[0].word, skipped[0].actions], ['Nothing needed', []], 'a filament printer: nothing to open');
    assert.equal(logic.running(['repair', 'hollow', 'cost'], 'hollow'), 'Now: Hollow for resin (step 2 of 3).');
});

test('numbers as people read them', () => {
    assert.equal(logic.dims([60, 40.04, 2.5]), '60 × 40 × 2.5 mm');
    assert.equal(logic.dims([0.06, 0.0004, 123.4]), '0.06 × 0.0004 × 123 mm');
    assert.equal(logic.dims(null), '?');
    assert.equal(logic.took(75), 'Took 1 min 15 s.');
    assert.equal(logic.took(12.6), 'Took 13 s.');
    assert.equal(logic.took(undefined), '');
});

test('every word the card writes is plain text apart from arrows, dots and currency', () => {
    const all = [
        ...logic.rows(DEMO, { symbol: '$' }).flatMap(r => [r.title, r.word, ...r.change, ...r.actions.map(a => a.label)]),
        logic.headline(DEMO).text, ...logic.summary(DEMO), logic.printerLine(FDM, 0.4),
    ].join(' ');
    assert.match(all, /^[\x20-\x7e→×·]*$/);
});

test('Cut to fit, Colours and Open in slicer: each row opens the card to carry on', () => {
    const rows = logic.rows({ steps: [
        { id: 'fit', title: 'Cut to fit', status: 'done', detail: 'Cut into 2 parts (2 side to side) so each fits the Bambu Lab A1 mini.' },
        { id: 'colours', title: 'Colours', status: 'done', detail: 'Painted with 4 filaments.' },
        { id: 'slicer', title: 'Open in slicer', status: 'advice', detail: 'No filament slicer was found on this PC.' },
        { id: 'colours', title: 'Colours', status: 'skipped', detail: 'A resin printer prints in one colour.' },
    ] });
    same(rows.map(r => r.actions.map(a => a.act)), [['cut'], ['colours'], ['export'], []]);
    const unknown = logic.rows({ steps: [
        { id: 'fit', status: 'advice', need: 'printer', detail: 'Not cut: Meshwright does not know how big your printer is.' },
        { id: 'colours', status: 'advice', need: 'printer', detail: 'Not painted: choose your printer in Print check.' },
    ] });
    same(unknown.map(r => r.actions), [[{ act: 'printer', label: 'Open Print check' }], [{ act: 'printer', label: 'Open Print check' }]],
        'the printer is not known: Print check, not the Cut or Colours card');
    same(rows.map(r => r.word), ['Done', 'Done', 'Your call', 'Nothing needed']);
});

test('the engine says how many presses of Undo a step takes', () => {
    const summary = id => ({ state_id: id, score: 90, watertight: true, size_mm: [10, 10, 10] });
    const flow = { steps: [
        { id: 'fit', status: 'done', before: summary(3), after: summary(9), changes: 2, detail: 'Cut into 2 parts' },
        { id: 'colours', status: 'done', before: summary(9), after: summary(10), changes: 1, detail: '' },
    ], changed: ['Cut to fit', 'Colours'], before: summary(3), after: summary(10) };
    same(logic.presses(flow).map(p => [p.id, p.n]), [['fit', 2], ['colours', 1]],
        'states undone before the run do not count');
    assert.match(logic.summary(flow)[0], /Cut to fit made 2 changes, so it takes 2 presses\./);
});
