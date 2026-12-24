/*
 * Compare printers (ui/js/compare.js): which printers are compared (all of My printers
 * unless others are chosen, never more than 8), what compare_printers is sent (Cost and
 * time's material and infill, Export file's unit), each printer's answer in words, the
 * recommendation, and the card driven on a small stand-in page: the answer shown with the
 * names escaped, dropped when the model changed while it was asked, and "Use this
 * printer" choosing it in Print check.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');     // English, as the window starts

const source = fs.readFileSync(path.join(__dirname, '../ui/js/compare.js'), 'utf8');
const costSource = fs.readFileSync(path.join(__dirname, '../ui/js/cost.js'), 'utf8');
// Cost and time's logic words the grams, millilitres, money and durations, as on the page.
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(costSource, context);
vm.runInContext(source, context);
const { logic } = context.window.meshwrightCompare;
const plain = v => JSON.parse(JSON.stringify(v));
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

// What list_printers gives: two of mine (one resin), and catalogue printers.
const MACHINES = [
    { id: 'my|aa', maker: 'My printers', model: 'Workshop K1', mine: true, based_on: 'creality|k1', based_on_name: 'Creality K1', technology: 'fdm' },
    { id: 'my|bb', maker: 'My printers', model: 'Elegoo Mars 5 Ultra', mine: true, based_on: 'elegoo|mars 5 ultra', based_on_name: 'Elegoo Mars 5 Ultra', technology: 'resin' },
    { id: 'bambu|p1s', maker: 'Bambu Lab', model: 'P1S', technology: 'fdm', installed: true },
    { id: 'creality|k1', maker: 'Creality', model: 'Creality K1', technology: 'fdm' },
    { id: 'anycubic|kobra 3', maker: 'Anycubic', model: 'Kobra 3', technology: 'fdm' },
];
const ORDER = ['my|bb', 'my|aa'];

/* ---------------------------------------------------------------- choosing printers */
test('by default: all of My printers, in the order they are kept', () => {
    const sel = logic.selection(MACHINES, ORDER, null);
    same(sel.ticked, ['my|bb', 'my|aa']);
    assert.equal(sel.custom, false);
    assert.equal(sel.mineCount, 2);
    same(sel.rows.map(r => [r.id, r.name, r.machine, r.mine, r.ticked, r.resin]), [
        ['my|bb', 'Elegoo Mars 5 Ultra', '', true, true, true],
        ['my|aa', 'Workshop K1', 'Creality K1', true, true, false],
    ], 'a nickname that already says the machine does not say it twice');
    assert.equal(logic.whichLine(sel), 'My printers: Elegoo Mars 5 Ultra and Workshop K1.');
    same(logic.args({ sel, material: 'petg', infill: '20', unit: 'cm' }), [['my|bb', 'my|aa'], 'PETG', 20, 'cm', 0, 0]);
});

test('before the printer list arrives Compare waits; the engine would take My printers', () => {
    const sel = logic.selection([], [], null);
    assert.equal(sel.loaded, false);
    same(logic.args({ sel }), [null, 'PLA', 15, 'mm', 0, 0]);
    // Prices typed in Cost and time go along, for printers with none of their own.
    same(logic.args({ sel, perKg: '22,5', perLitre: 'x' }), [null, 'PLA', 15, 'mm', 22.5, 0]);
    assert.equal(logic.whichLine(sel), 'Compares all of My printers.');
    // Compare waits for the list, so the printers ticked are the ones sent.
    same(logic.ready({ sel, hasModel: true, hasBridge: true }), { can: false, state: 'Reading the printer list…' });
});

test('adding a printer from the list ticks it beside mine; unticking and taking it off again', () => {
    let sel = logic.selection(MACHINES, ORDER, null);
    let r = logic.add(null, sel, 'bambu|p1s', MACHINES);
    assert.equal(r.error, undefined);
    sel = logic.selection(MACHINES, ORDER, r.prefs);
    same(sel.ticked, ['my|bb', 'my|aa', 'bambu|p1s']);
    assert.equal(sel.rows[2].extra, true);
    assert.equal(logic.whichLine(sel), 'Elegoo Mars 5 Ultra, Workshop K1 and Bambu Lab P1S.');

    r = logic.tick(r.prefs, sel, 'my|bb', false);
    sel = logic.selection(MACHINES, ORDER, r.prefs);
    same(sel.ticked, ['my|aa', 'bambu|p1s']);
    assert.equal(sel.rows.length, 3, 'an unticked printer stays on the list to tick again');

    r = logic.remove(r.prefs, sel, 'bambu|p1s');
    sel = logic.selection(MACHINES, ORDER, r.prefs);
    same(sel.ticked, ['my|aa']);
    same(sel.rows.map(x => x.id), ['my|bb', 'my|aa']);

    // Back to all of My printers.
    sel = logic.selection(MACHINES, ORDER, logic.cleanPrefs(null));
    same(sel.ticked, ['my|bb', 'my|aa']);
});

test('never more than 8: the ninth is refused in words', () => {
    const many = Array.from({ length: 10 }, (_, i) => ({ id: `my|${i}`, maker: 'My printers', model: `Printer ${i}`, mine: true, technology: 'fdm' }));
    const all = [...many, ...MACHINES.slice(2)];
    let sel = logic.selection(all, [], null);
    assert.equal(sel.ticked.length, 8, 'the first 8 of My printers');
    assert.equal(sel.rows.filter(r => r.ticked).length, 8);
    assert.match(logic.whichLine(sel), /^The first 8 of My printers: Printer 0, Printer 1 and 6 more\.$/);
    const r = logic.tick(null, sel, 'my|9', true);
    assert.equal(r.error, 'Compare up to 8 printers at a time. Untick one first.');
    assert.equal(logic.add(null, sel, 'bambu|p1s', all).error, 'Compare up to 8 printers at a time. Untick one first.');
    sel = logic.selection(all, [], logic.tick(null, sel, 'my|0', false).prefs);
    assert.equal(sel.ticked.length, 7);
    assert.equal(logic.tick(null, sel, 'my|9', true).error, undefined);
});

test('no printers of mine: Compare waits and says where to add them', () => {
    const catalogue = MACHINES.slice(2);
    const sel = logic.selection(catalogue, [], null);
    same(sel.ticked, []);
    const r = logic.ready({ sel, hasModel: true, hasBridge: true });
    assert.equal(r.can, false);
    assert.match(r.state, /^You have no printers in My printers yet\. Add the printers to compare under Choose the printers/);
    assert.match(r.state, /☆ Add to My printers/);
    assert.equal(logic.ready({ sel: logic.selection(MACHINES, [], { custom: [] }), hasModel: true, hasBridge: true }).state,
        'Tick at least one printer under Choose the printers.');
    assert.equal(logic.ready({ sel, hasModel: false, hasBridge: true }).state, 'Open a model to compare printers for it.');
});

test('"Add a printer…" lists every other printer by maker, A to Z, without mine or those listed', () => {
    const groups = logic.addOptions(MACHINES, ['bambu|p1s']);
    same(groups, [
        { maker: 'Anycubic', options: [{ value: 'anycubic|kobra 3', label: 'Kobra 3' }] },
        { maker: 'Creality', options: [{ value: 'creality|k1', label: 'Creality K1' }] },
    ]);
    assert.equal(logic.addOptions(MACHINES, [])[1].options[0].label, 'P1S (on this PC)');
    assert.equal(logic.add(null, logic.selection(MACHINES, [], null), 'gone|x', MACHINES).error,
        'That printer is not in the list any more. Choose another.');
});

test('what is remembered is cleaned: ids only, mine never kept as added', () => {
    same(logic.cleanPrefs({ custom: ['a', 'a', '', 7], extra: ['my|aa', 'x', 'x'] }), { custom: ['a', '7'], extra: ['x'] });
    same(logic.cleanPrefs('nonsense'), { custom: null, extra: [] });
    const gone = logic.selection(MACHINES, [], { custom: ['my|aa', 'gone|x'], extra: ['gone|x'] });
    same(gone.ticked, ['my|aa'], 'a printer no longer listed is left out');
});

test('the settings line says what the filament is counted as, and the unit when not mm', () => {
    assert.equal(logic.settingsLine({ material: 'petg', infill: 25, unit: 'mm' }),
        'Filament counted as PETG at 25 % infill, as set in Cost and time.');
    assert.equal(logic.settingsLine({ material: 'wood', infill: 'lots', unit: 'cm' }),
        'Filament counted as PLA at 15 % infill, as set in Cost and time. Sized as made in centimetres, as set in Export file.');
    assert.equal(logic.settingsLine({ unit: 'in', anyFilament: false }), 'Sized as made in inches, as set in Export file.');
    assert.equal(logic.settingsLine({ anyFilament: false }), '');
});

/* ---------------------------------------------------------------- one printer in words */
const EST = { grams: 48.2, ml: null, cost: 1.2, seconds: 11100, duration: '3 h 05 min', purge_g: 3.8,
    band: { material: 0.25, time: 0.3 }, calibrated: false, technology: 'fdm' };

test('fits: a tick, or how much smaller it would fit, with the sizes beside it', () => {
    same(logic.fitCell({ fits: true, largest_scale: 1.6, size_mm: [80.2, 60, 120.4], build_mm: [220, 220, 250], parts: 1 }), {
        key: 'fit', label: 'Fits', sub: '', band: null, title: '80 × 60 × 120 mm on a 220 × 220 × 250 mm plate',
        value: '✓ fits', tone: 'good' });
    const big = logic.fitCell({ fits: false, largest_scale: 0.85, size_mm: [140, 90, 300], build_mm: [143, 89, 165], parts: 3 });
    assert.equal(big.value, 'too big: fits at 0.85×');
    assert.equal(big.tone, 'bad');
    assert.equal(big.sub, 'largest part 140 × 90 × 300 mm on a 143 × 89 × 165 mm plate');
    assert.match(big.title, /Printed at 85 % of this size it fits\. Or cut it into parts \(Cut card\)\./);
    assert.equal(logic.fitCell({ fits: false, largest_scale: 1.0, size_mm: [1, 1, 1], build_mm: [1, 1, 1] }).value,
        'too big: fits at 0.99×', 'never says it fits at full size when it does not');
    assert.equal(logic.fitCell(null).value, 'plate size not known');
});

test('detail: keeps all, a share too fine, or a share fragile; a quick measurement says so', () => {
    const keeps = logic.detailCell({ lost_share: 0.0004, fragile_share: 0, min_feature_mm: 0.4, keeps_all: true });
    assert.equal(keeps.value, 'keeps all detail');
    assert.equal(keeps.sub, 'down to 0.4 mm');
    assert.match(keeps.title, /quick measurement.*Print check measures the one you choose exactly/);
    const lost = logic.detailCell({ lost_share: 0.032, fragile_share: 0.1, min_feature_mm: 0.05, keeps_all: false });
    assert.equal(lost.value, 'about 3 % too fine');
    assert.equal(lost.tone, 'bad');
    assert.equal(lost.sub, 'finer than the 0.05 mm it can make');
    assert.equal(logic.detailCell({ lost_share: 0, fragile_share: 0.004, min_feature_mm: 0.4, keeps_all: true }).value,
        'about 0.4 % fragile');
    assert.equal(logic.detailCell(null).value, 'not measured');
    assert.equal(logic.pct(0.1234), '12 %');
    assert.equal(logic.pct(0.00001), '0.1 %');
});

test('colours: holds all, swaps by hand, or one colour on resin', () => {
    assert.equal(logic.coloursCell(undefined), null, 'no colours for a model that is not painted');
    const all = logic.coloursCell({ used: 6, holds: 8, by_hand: 0, changes: 412, purge_g: 30 });
    assert.equal(all.value, 'holds all 6');
    assert.equal(all.sub, '412 filament changes');
    const hand = logic.coloursCell({ used: 6, holds: 4, by_hand: 4, changes: 300 });
    assert.equal(hand.value, '4 swaps by hand');
    assert.equal(hand.sub, '6 filaments, it holds 4');
    assert.equal(logic.coloursCell({ used: 3, holds: 1, by_hand: 1 }).value, '1 swap by hand');
    const resin = logic.coloursCell({ used: 1, holds: 1, by_hand: 0, changes: 0, note: 'A resin printer prints one colour: paint it afterwards.' });
    assert.equal(resin.value, 'one colour');
    assert.equal(resin.sub, 'paint it afterwards');
    assert.equal(logic.coloursCell({ used: 1, holds: 4, by_hand: 0, changes: 0 }).value, 'one filament');
});

test('material, cost and time: Cost and time\'s numbers, each with how far off it may be', () => {
    const m = logic.materialCell(EST);
    assert.equal(m.label, 'Filament');
    assert.equal(m.value, '52 g', 'the model and what is purged');
    assert.equal(m.sub, '3.8 g of it purged');
    same(m.band, { text: 'give or take 25 %', tone: 'warn' });
    same(logic.costCell(EST, '£').value, '£1.20');
    assert.equal(logic.costCell({ ...EST, cost: null }, '£'), null);
    const t = logic.timeCell(EST);
    assert.equal(t.value, '3 h 05 min');
    same(t.band, { text: 'give or take 30 %', tone: 'warn' });
    same(logic.timeCell({ ...EST, calibrated: true }).band, { text: 'matched to your slicer', tone: 'good' });
    const r = logic.materialCell({ grams: 41.8, ml: 38, cost: null, seconds: 5400, duration: '1 h 30 min', band: { material: 0.2, time: 0.2 }, technology: 'resin' });
    assert.equal(r.label, 'Resin');
    assert.equal(r.value, '38 ml');
    assert.equal(logic.timeCell({ seconds: 420, band: {} }).value, '7 min');
});

test('a row: its figures in order, the best and the one in Print check marked; an error says only its sentence', () => {
    const row = { id: 'my|aa', name: 'Workshop K1', technology: 'fdm', mine: true,
        fit: { fits: true, largest_scale: 2, size_mm: [50, 50, 50], build_mm: [220, 220, 250], parts: 1 },
        detail: { lost_share: 0, fragile_share: 0, min_feature_mm: 0.4, keeps_all: true },
        colours: { used: 4, holds: 4, by_hand: 0, changes: 20, purge_g: 6 }, estimate: EST };
    const d = logic.describeRow(row, { symbol: '$', best: 'my|aa', current: 'my|aa' });
    same(d.cells.map(c => c.key), ['fit', 'detail', 'colours', 'material', 'cost', 'time']);
    assert.equal(d.best, true);
    assert.equal(d.current, true);
    assert.equal(d.mine, true);
    const failed = logic.describeRow({ id: 'gone|x', name: 'gone|x', error: 'That printer is not in the list. Choose it again in Print check.' });
    same([failed.error, failed.cells], ['That printer is not in the list. Choose it again in Print check.', []]);
    const noEst = logic.describeRow({ ...row, colours: undefined, estimate: null, estimate_error: 'Repair the model first.' }, {});
    same(noEst.cells.map(c => c.key), ['fit', 'detail']);
    assert.equal(noEst.note, 'Repair the model first.');
});

test('the answer: the recommendation, the best printer first, notes, and a hint when a price is missing', () => {
    const res = {
        success: true, best: 'bambu|p1s', why: 'Bambu Lab P1S: fits, keeps all its detail and is quickest (2 h 10 min).',
        notes: ['Detail could not be measured: the model is not a closed solid. Press Repair, then compare again.'],
        rows: [
            { id: 'my|aa', name: 'Workshop K1', mine: true, technology: 'fdm', fit: null, detail: null, estimate: EST },
            { id: 'bambu|p1s', name: 'Bambu Lab P1S', mine: false, technology: 'fdm', fit: null, detail: null, estimate: { ...EST, cost: null } },
            { id: 'gone|x', name: 'gone|x', error: 'That printer is not in the list.' },
        ],
    };
    const d = logic.describe(res, { symbol: '$' });
    same(d.rows.map(r => r.id), ['bambu|p1s', 'my|aa', 'gone|x']);
    assert.equal(d.tone, 'good');
    assert.equal(d.why, res.why);
    same(d.notes, res.notes);
    assert.equal(d.repairFirst, false, 'Repair is offered when the engine says so, not when a note says "Repair"');
    assert.equal(logic.describe({ ...res, repair_first: true }).repairFirst, true);
    assert.match(d.costHint, /^Cost shows only for printers with a price: kept in My printers, or typed in Cost and time/);
    assert.equal(logic.describe({ ...res, rows: res.rows.slice(0, 1) }).costHint, '', 'every printer priced: nothing to add');
    const none = logic.describe({ success: true, best: null, why: 'The model is larger than every one of these printers.', rows: [] });
    assert.equal(none.tone, 'warn');
});

/* ---------------------------------------------------------------- the card, driven */
function fakePage() {
    const nodes = new Map();
    const make = (tag, id) => {
        const listeners = {};
        const classes = new Set();
        const node = {
            tagName: tag.toUpperCase(), id, dataset: {}, style: {}, title: '', disabled: false, value: '', open: false,
            innerHTML: '', _text: '', firstChild: null,
            classList: {
                add: (...c) => c.forEach(x => classes.add(x)), remove: (...c) => c.forEach(x => classes.delete(x)),
                contains: c => classes.has(c),
                toggle: (c, on) => { const want = on === undefined ? !classes.has(c) : !!on; if (want) classes.add(c); else classes.delete(c); return want; },
            },
            get textContent() { return node._text; },
            set textContent(v) { node._text = String(v); },
            addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
            fire(type, extra = {}) {
                const e = { type, target: extra.target || node, preventDefault() {}, stopPropagation() {} };
                for (const fn of listeners[type] || []) fn(e);
            },
            setAttribute() {}, scrollIntoView() {}, focus() {},
            querySelector() { return null; }, querySelectorAll() { return []; },
        };
        return node;
    };
    const ids = [...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1])
        .concat(['stateBadge', 'selUnit', 'costMaterial', 'costInfill', 'cardCompare']);
    for (const id of new Set(ids)) nodes.set(id, make(/^btn/.test(id) ? 'button' : 'div', id));
    const listeners = {};
    const document = {
        activeElement: null,
        getElementById: id => nodes.get(id) || null,
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        fire(type, detail) { for (const fn of listeners[type] || []) fn({ detail }); },
    };
    return { nodes, document };
}

function driveCard({ answer } = {}) {
    const page = fakePage();
    const $ = id => page.nodes.get(id);
    const sent = [];
    const chosen = [];
    const statuses = [];
    const state = { hasModel: true, current: 'my|aa' };
    let observer = null;
    const window = {
        t: i18n.t, meshwrightI18n: i18n,
        pywebview: { api: { compare_printers: async (...args) => { sent.push(args); return answer(args, sent.length); } } },
        meshwright: { get hasModel() { return state.hasModel; }, setStatus: (...a) => statuses.push(a) },
        meshwrightTabs: { active: 't1' },
        meshwrightPrinter: {
            machines: () => MACHINES,
            current: () => ({ id: state.current }),
            choose: id => { chosen.push(id); if (!MACHINES.some(m => m.id === id)) return false; state.current = id; return true; },
        },
    };
    const ctx = vm.createContext({
        window, document: page.document, console, setTimeout, clearTimeout, navigator: { language: 'en-GB' },
        localStorage: { getItem: () => null, setItem: () => {} },
        MutationObserver: class { constructor(fn) { observer = fn; } observe() {} },
    });
    vm.runInContext(costSource, ctx);
    vm.runInContext(source, ctx);
    $('stateBadge').textContent = 'state #1';
    $('costMaterial').value = 'PETG';
    $('costInfill').value = '20';
    $('selUnit').value = 'mm';
    page.document.fire('DOMContentLoaded');
    page.document.fire('meshwright:printer-list', { machines: MACHINES, mine: ORDER });
    return { $, sent, chosen, statuses, state, changeModel: text => { $('stateBadge').textContent = text; observer(); } };
}

const settle = () => new Promise(r => setImmediate(r));
const ANSWER = () => ({
    success: true, state_id: 1, best: 'my|aa', why: 'Workshop K1: fits and keeps all its detail.', notes: [],
    rows: [
        { id: 'my|bb', name: 'Elegoo <b>Mars</b>', mine: true, technology: 'resin', fit: null, detail: null,
          estimate: { ml: 38, grams: 41.8, cost: null, seconds: 5400, duration: '1 h 30 min', band: {}, technology: 'resin' } },
        { id: 'my|aa', name: 'Workshop K1', mine: true, technology: 'fdm', fit: null, detail: null, estimate: EST },
    ],
});

test('the card: Compare sends My printers with Cost and time\'s material and infill, and shows the answer', async () => {
    const { $, sent, statuses } = driveCard({ answer: ANSWER });
    assert.equal($('btnCompare').disabled, false);
    assert.equal($('compareWhich').textContent, 'My printers: Elegoo Mars 5 Ultra and Workshop K1.');
    assert.equal($('compareSettingsText').textContent, 'Filament counted as PETG at 20 % infill, as set in Cost and time.');
    $('btnCompare').fire('click');
    assert.equal($('btnCompare').textContent, 'Comparing…');
    assert.equal($('btnCompare').disabled, true);
    await settle();
    same(sent, [[['my|bb', 'my|aa'], 'PETG', 20, 'mm', 0, 0]]);
    assert.equal($('btnCompare').textContent, 'Compare');
    const html = $('compareResult').innerHTML;
    assert.ok(!$('compareResult').classList.contains('hidden'));
    assert.ok(html.indexOf('Workshop K1') < html.indexOf('Elegoo'), 'the best printer first');
    assert.match(html, /Best for this model/);
    assert.match(html, /Elegoo &lt;b&gt;Mars&lt;\/b&gt;/, 'names are escaped');
    assert.ok(!html.includes('<b>Mars'));
    assert.match(html, /Chosen in Print check/, 'the printer already chosen says so');
    assert.match(html, /data-use="my\|bb"[^>]*>Use this printer/);
    assert.deepEqual(statuses.at(-1).slice(0, 2), ['Printers compared: the Workshop K1 suits this model best.', 'ok']);
});

test('the card: an answer for a model that changed meanwhile is dropped, and a new model clears the old answer', async () => {
    let release;
    const gate = new Promise(r => { release = r; });
    const drive = driveCard({ answer: async () => { await gate; return ANSWER(); } });
    drive.$('btnCompare').fire('click');
    drive.changeModel('state #2');
    release();
    await settle(); await settle();
    assert.equal(drive.$('compareResult').innerHTML, '');
    assert.equal(drive.$('compareState').textContent, 'The model changed while the printers were compared. Press Compare again.');

    const again = driveCard({ answer: ANSWER });
    again.$('btnCompare').fire('click');
    await settle();
    assert.notEqual(again.$('compareResult').innerHTML, '');
    again.changeModel('state #3');
    assert.equal(again.$('compareResult').innerHTML, '');
    again.changeModel('state #1');
    assert.notEqual(again.$('compareResult').innerHTML, '', 'back on the model it was for: shown again');
});

test('the card: changing Cost and time\'s infill dims the answer until Compare is pressed again', async () => {
    const { $, sent } = driveCard({ answer: ANSWER });
    $('btnCompare').fire('click');
    await settle();
    assert.equal($('compareResult').classList.contains('outdated'), false);
    $('costInfill').value = '40';
    $('costInfill').fire('change');
    assert.equal($('compareResult').classList.contains('outdated'), true);
    assert.equal($('compareSettingsText').textContent, 'Filament counted as PETG at 40 % infill, as set in Cost and time.');
    $('btnCompare').fire('click');
    await settle();
    same(sent[1], [['my|bb', 'my|aa'], 'PETG', 40, 'mm', 0, 0]);
    assert.equal($('compareResult').classList.contains('outdated'), false);
});

test('the card: Use this printer chooses it in Print check', async () => {
    const { $, chosen, statuses, state } = driveCard({ answer: ANSWER });
    $('btnCompare').fire('click');
    await settle();
    const button = { dataset: { use: 'my|bb' }, disabled: false, focus() {} };
    $('compareResult').fire('click', { target: { closest: sel => (sel.includes('data-use') ? button : null) } });
    same(chosen, ['my|bb']);
    assert.equal(state.current, 'my|bb');
    same(statuses.at(-1).slice(0, 2), ['Print check now uses the Elegoo <b>Mars</b>.', 'ok']);
});

test('the card: an error from the engine is shown as it is said', async () => {
    const { $ } = driveCard({ answer: () => ({ success: false, error: 'Choose the printers to compare, or add your own printers to My printers.' }) });
    $('btnCompare').fire('click');
    await settle();
    assert.equal($('compareError').textContent, 'Choose the printers to compare, or add your own printers to My printers.');
    assert.equal($('compareError').classList.contains('hidden'), false);
});

test('tabs: comparing changes nothing, so a late answer for another tab is dropped quietly', () => {
    const tabsCtx = vm.createContext({ window: {}, console });
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8'), tabsCtx);
    const tabs = tabsCtx.window.meshwrightTabs.logic;
    assert.ok(tabs.QUIET.has('compare_printers'));
    assert.equal(tabs.DOING.compare_printers, undefined);
    assert.equal(tabs.isGlobal('compare_printers'), false, 'about the model on screen');
});

test('a printer the model does not fit says nothing about its detail', () => {
    const d = { lost_share: 0, fragile_share: 0, min_feature_mm: 0.4, keeps_all: true };
    assert.equal(logic.detailCell(d, { fits: true }).value, 'keeps all detail');
    const big = logic.detailCell(d, { fits: false, largest_scale: 0.75 });
    assert.equal(big.value, 'not judged');
    assert.equal(big.sub, 'the model does not fit at this size');
});

test('the outcome is said in one sentence, not the whole answer box', () => {
    const rows = [{ id: 'k1', name: 'Creality K1' }, { id: 'p1', name: 'Bambu P1S' }];
    assert.equal(logic.doneText({ best: 'k1', rows }), 'Printers compared: the Creality K1 suits this model best.');
    assert.equal(logic.doneText({ best: 'k1', rows: [rows[0], { id: 'x', error: 'no' }] }),
        'Printers compared: the Creality K1 suits this model.');
    assert.equal(logic.doneText({ best: null, rows }), 'Printers compared: none of them suits as it is.');
    assert.equal(logic.doneText(null), 'Printers compared: none of them suits as it is.');
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    assert.ok(/id="compareResult"(?![^>]*aria-live)/.test(html), 'the answer box is not a live region');
    assert.ok(/id="compareSaid"[^>]*aria-live="polite"/.test(html));
});
