/*
 * The alert when a model opens (ui/js/alert.js): what it names, in what words, what its
 * buttons do, and the checkup report's arguments.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const { t } = require('../ui/js/i18n.js');

const context = vm.createContext({ window: {}, console, t });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/alert.js'), 'utf8'), context);
const { logic } = context.window.meshwrightAlert;
const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);

const spot = (x, y, z, total = 1) => ({ points: [[x, y, z]], total, center: [x, y, z], extent: 0 });
const HOLES = { id: 'holes', severity: 'critical', title: '3 open holes', detail: '…', count: 3, location: spot(0, 0, 10, 12) };
const DUPS = { id: 'dupverts', severity: 'info', title: 'Duplicate vertices', detail: '…', count: 40, location: spot(1, 1, 1) };
const UNEVEN = { uneven: true, flatten_mm: 0.4, contact_mm2: 4.6, words: 'It touches the plate on only 4.6 mm²…',
    location: spot(0, 0, 0, 5) };
const ROUND = { uneven: true, flatten_mm: null, contact_mm2: 0.1, words: 'Stand it another way…', location: null };

test('it names the problems that matter to the print, in order, and leaves the small ones to the Health card', () => {
    const found = logic.findings({ issues: [DUPS, HOLES] }, UNEVEN);
    same(found.map(f => f.id), ['holes', 'base']);
    assert.equal(logic.title(found), '3 open holes and an uneven base found');
    assert.match(found[0].line, /cannot tell inside from outside/);
    assert.equal(found[1].line, UNEVEN.words, 'the engine says how it stands');
    same(logic.findings({ issues: [DUPS] }, { uneven: false }), [], 'nothing worth stopping for: no alert');
    same(logic.findings({ issues: [HOLES] }, UNEVEN, { resin: true }).map(f => f.id), ['holes'],
        'a resin print stands on supports: its base is not promised a cut');
    assert.equal(logic.findings({ issues: [{ ...HOLES, count: 1 }] }, null)[0].short, '1 open hole');
});

test('the title says up to three, then how many more', () => {
    const f = ids => ids.map(id => ({ id, short: id }));
    assert.equal(logic.title(f(['a'])), 'A found');
    assert.equal(logic.title(f(['a', 'b', 'c'])), 'A, b and c found');
    assert.equal(logic.title(f(['a', 'b', 'c', 'd', 'e'])), 'A, b and 3 more problems found');
    assert.equal(logic.title([]), '');
});

test('Fix it repairs and cuts a flat base; a wrong size comes first; a round base is sent to Stand for printing', () => {
    const both = logic.findings({ issues: [HOLES] }, UNEVEN);
    same(logic.fixSteps(both, UNEVEN), ['repair', 'base']);
    assert.equal(logic.primary(both, UNEVEN).act, 'fix');
    assert.match(logic.primary(both, UNEVEN).title, /^Repair it and cut a flat base\. .*Undo/);

    const round = logic.findings({ issues: [] }, ROUND);
    same(logic.fixSteps(round, ROUND), [], 'no cut small enough: nothing to fix by itself');
    assert.equal(logic.primary(round, ROUND).act, 'stand');

    const holesOnly = logic.findings({ issues: [HOLES] }, ROUND);
    same(logic.fixSteps(holesOnly, ROUND), ['repair']);

    const scale = { id: 'scale', severity: 'info', title: 'Unusual scale', detail: '…' };
    const wrong = logic.findings({ issues: [scale, HOLES], stats: { max_dimension_mm: 0.99 } }, null);
    same(wrong.map(f => f.id), ['scale', 'holes']);
    assert.match(wrong[0].line, /^It is 0\.99 mm on its longest side/);
    same(logic.fixSteps(wrong, null), [], 'a wrong size first: the rest means little until then');
    assert.equal(logic.primary(wrong, null).act, 'scale');
});

test('Show me where lights every spot at once', () => {
    const loc = logic.where(logic.findings({ issues: [HOLES] }, UNEVEN));
    same(loc.points, [[0, 0, 10], [0, 0, 0]]);
    assert.equal(loc.total, 17);
    same(loc.center, [0, 0, 5]);
    assert.equal(loc.extent, 10);
    assert.equal(logic.where(logic.findings({ issues: [] }, ROUND)), null, 'nothing to point at: no link');
});

test('after Fix it: fixed, partly fixed, or not run', () => {
    const step = (id, status, detail) => ({ id, title: id === 'repair' ? 'Repair' : 'Flat base', status, detail });
    const good = logic.fixed({ success: true, flow: { steps: [step('repair', 'done', 'Closed 3 holes'),
        step('base', 'done', 'Cut 0.4 mm off')], after: { watertight: true, critical: 0 } } });
    assert.equal(good.title, 'Fixed: ready to export');
    same(good.lines, ['Repair: Closed 3 holes', 'Flat base: Cut 0.4 mm off']);
    const part = logic.fixed({ success: true, flow: { steps: [step('repair', 'kept', 'Repair would have made it worse')],
        after: { watertight: false, critical: 1 } } });
    assert.equal(part.title, 'Partly fixed');
    assert.equal(part.lines.at(-1), 'The Health card lists what is left.');
    const failed = logic.fixed({ success: false, error: 'Busy.' });
    assert.equal(failed.title, 'Not fixed');
    same(failed.lines, ['Busy.']);
});

test('only a file just opened, and only when not turned off', () => {
    const findings = [{ id: 'holes' }];
    assert.equal(logic.shouldShow({ operation: 'load', findings }), true);
    assert.equal(logic.shouldShow({ operation: 'load', canRedo: true, findings }), false,
        'Undo back to how it opened says "load" too, but can redo: not a file just opened');
    assert.equal(logic.fresh({ operation: 'load', can_undo: false, can_redo: true }, null), false);
    assert.equal(logic.fresh({ operation: 'load', can_undo: false, can_redo: false }, null), true);
    assert.equal(logic.fresh({ operation: 'load' }, { tabSwitch: true }), false);
    assert.equal(logic.shouldShow({ operation: 'repair', findings }), false, 'not after a change');
    assert.equal(logic.shouldShow({ operation: 'load', tabSwitch: true, findings }), false, 'not a tab shown again');
    assert.equal(logic.shouldShow({ operation: 'load', off: true, findings }), false);
    assert.equal(logic.shouldShow({ operation: 'load', findings: [] }), false);
});

test('the checkup report is for the printer, unit, material and price chosen elsewhere', () => {
    const fdm = { id: 'bambu lab|a1 mini', technology: 'fdm', holds: 4 };
    same(logic.checkupArgs({ printer: fdm, unit: 'cm', cost: { material: 'PETG', infill: 20, perKg: 22.5, perLitre: 40 },
        symbol: '€' }), ['bambu lab|a1 mini', 'cm', 'PETG', 20, 22.5, 0, 4, '€']);
    same(logic.checkupArgs({ printer: { id: 'elegoo|mars 5 ultra', technology: 'resin' }, cost: { perKg: 22, perLitre: 35 } }),
        ['elegoo|mars 5 ultra', 'mm', 'PLA', 15, 0, 35, 0, ''], 'resin is priced by the litre');
    same(logic.checkupArgs({ unit: 'parsecs', cost: null }), ['', 'mm', 'PLA', 15, 0, 0, 0, ''], 'no printer: still a report');
    same(logic.checkupArgs({ cost: { infill: 400, perKg: -3 } }).slice(3, 5), [100, 0]);
});

test('A flat base a few degrees off is turned, and Fix it says so', () => {
    const TILTED = { uneven: true, flatten_mm: null, level_matrix: [[1, 0, 0], [0, 1, 0], [0, 0, 1]], tilt_deg: 3,
        words: 'It stands on a flat base of 2500 mm² that is tilted by 3°…' };
    const f = logic.findings({ issues: [] }, TILTED);
    same(logic.fixSteps(f, TILTED), ['base']);
    assert.equal(logic.primary(f, TILTED).act, 'fix');
    assert.match(logic.primary(f, TILTED).title, /^Level its base\. /);
    const both = logic.findings({ issues: [HOLES] }, TILTED);
    assert.match(logic.primary(both, TILTED).title, /^Repair it and level its base\. /);
});

test('a printer nobody picked is no printer: its kind does not hide the base', () => {
    assert.equal(logic.picked(null), null);
    assert.equal(logic.picked({ id: 'a', technology: 'resin', guessed: true }), null);
    assert.equal(logic.picked({ id: 'a', technology: 'resin', guessed: false }).id, 'a');
});
