/*
 * Split a figure (ui/js/figure_split.js), in the Cut card: the rows for the places the
 * engine finds (name, about how thick, the join suggested), the join box, the Split
 * button's count, what split_figure is sent, where the sheet goes to show a cut, the
 * result in words, and the section driven on a small stand-in page: the list built once
 * and changed in place, dropped when the model changes, Show and Esc, and the split.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const source = fs.readFileSync(path.join(__dirname, '../ui/js/figure_split.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightFigureSplit;
const plain = v => JSON.parse(JSON.stringify(v));
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

// What figure_cuts gives for a standing figure.
const FOUND = {
    success: true, parts: 6, note: '',
    cuts: [
        { name: 'Head', kind: 'Head', side: '', normal: [0, 0, 1], offset_mm: 150, at: [0, 0, 150], diameter_mm: 12.3, joint: 'ball' },
        { name: 'Arm (left)', kind: 'Arm', side: 'left', normal: [-1, 0, 0], offset_mm: 20, at: [-30, 0, 120], diameter_mm: 6.46, joint: 'ball' },
        { name: 'Arm (right)', kind: 'Arm', side: 'right', normal: [1, 0, 0], offset_mm: 20, at: [30, 0, 120], diameter_mm: 6.5, joint: 'ball' },
        { name: 'Leg (left)', kind: 'Leg', side: 'left', normal: [0, 0, -1], offset_mm: 40, at: [-10, 0, 60], diameter_mm: 14, joint: 'pin' },
        { name: 'Leg (right)', kind: 'Leg', side: 'right', normal: [0, 0, -1], offset_mm: 40, at: [10, 0, 60], diameter_mm: 14, joint: 'pin' },
    ],
};

// What split_figure gives back: the usual commit, plus `split`.
const SPLIT = {
    success: true, state_id: 2, operation: 'split_figure',
    split: {
        parts: 4, gap_mm: 5,
        cuts: [
            { name: 'Head', joint: 'ball', count: 1, diameter_mm: 6, ball_diameter_mm: 6, tilt_deg: 17.4, apart_mm: 1.2, notes: [] },
            { name: 'Leg (left)', joint: 'pin', count: 2, diameter_mm: 5, notes: ['No room for a key pin, so the leg goes on two ways.'] },
            { name: 'Arm (right)', joint: 'none' },
        ],
    },
};

/* ---------------------------------------------------------------- the rows */
test('how thick a limb is reads "about 12 mm across"; small ones keep a decimal', () => {
    assert.equal(logic.across(12.3), 'about 12 mm across');
    assert.equal(logic.across(6.46), 'about 6.5 mm across');
    assert.equal(logic.across(6), 'about 6 mm across');
    assert.equal(logic.across(0), '', 'not said, rather than "about 0 mm"');
    assert.equal(logic.across(null), '');
    assert.equal(logic.across('x'), '');
});

test('the join box lists None, Pins, Snap pins, Ball joint, Posable ball and Dowels; anything else is none', () => {
    same(logic.joinOptions(), [
        { value: 'none', label: 'None' }, { value: 'pin', label: 'Pins' }, { value: 'snap', label: 'Snap pins' },
        { value: 'ball', label: 'Ball joint' }, { value: 'posable', label: 'Posable ball' }, { value: 'dowel', label: 'Dowels' },
    ]);
    assert.equal(logic.joinOf('BALL'), 'ball');
    assert.equal(logic.joinOf('glue'), 'none');
    assert.equal(logic.joinOf(undefined), 'none');
});

test('each place found is a row, ticked, with the join the engine suggests, in the diagnostics shape', () => {
    const rows = logic.rows(FOUND);
    same(rows.map(r => [r.name, r.detail, r.join, r.ticked]), [
        ['Head', 'about 12 mm across', 'ball', true],
        ['Arm (left)', 'about 6.5 mm across', 'ball', true],
        ['Arm (right)', 'about 6.5 mm across', 'ball', true],
        ['Leg (left)', 'about 14 mm across', 'pin', true],
        ['Leg (right)', 'about 14 mm across', 'pin', true],
    ]);
    const head = rows[0];
    same([head.id, head.severity, head.title, head.detail, head.count, head.location],
        ['figure-cut-0', 'info', 'Head', 'about 12 mm across', 1, { points: [[0, 0, 150]] }],
        'clicking it highlights it like every other finding');
    // A cut with no point, or no direction, could not be made: it is left out.
    const odd = logic.rows({ cuts: [{ name: 'Part (a)', normal: [0, 0, 1] }, { name: 'Part (b)', normal: [0, 0, 0], at: [0, 0, 0] },
        { name: 'Part (c)', normal: [0, 1, 0], at: [1, 2, 3], joint: 'magnet' }] });
    same(odd.map(r => [r.name, r.join]), [['Part (c)', 'none']]);
    same(logic.rows(null), []);
});

test('what an answer means: a list, the engine\'s note when nothing is found, or its error', () => {
    const ok = logic.found(FOUND);
    assert.equal(ok.kind, '');
    assert.equal(ok.rows.length, 5);
    const note = 'No head, arms or legs were found to cut off: the figure may be one solid shape. Cut it by hand on the Cut card.';
    same(logic.found({ success: true, cuts: [], parts: 1, note }), { rows: [], message: note, kind: 'note' });
    assert.equal(logic.found({ success: true, cuts: [] }).message, logic.NOTHING, 'no note: still says what to do');
    assert.match(logic.NOTHING, /Try Suggest cuts under Draw cuts above, or cut it by hand/);
    same(logic.found({ success: false, error: 'Open a model first.' }), { rows: [], message: 'Open a model first.', kind: 'error' });
    const none = logic.found(null);
    assert.equal(none.kind, 'error');
    assert.match(none.message, /Try Find again/, 'an error says what to do');
});

test('the line once found, and the Split button counts the body too', () => {
    assert.equal(logic.foundLine(1), 'Found 1 place to cut. Choose its join, then Split.');
    assert.equal(logic.foundLine(5), 'Found 5 places to cut. Untick any you would rather leave on, choose a join for each, then Split.');
    assert.equal(logic.buttonLabel(5), 'Split into 6 parts');
    assert.equal(logic.buttonLabel(1), 'Split into 2 parts');
    assert.equal(logic.buttonLabel(0), 'Split into parts');
    const rows = logic.rows(FOUND);
    assert.equal(logic.ticked(rows), 5);
    assert.equal(logic.readyLine({ rows }), '');
    rows.forEach(r => { r.ticked = false; });
    assert.equal(logic.readyLine({ rows }), 'Tick at least one cut to split the figure.');
    assert.equal(logic.readyLine({ rows: null }), '');
});

test('Split waits for a model, the bridge, a tick, and nothing else running', () => {
    const base = { hasModel: true, hasBridge: true, busy: false, ticked: 2 };
    assert.equal(logic.canSplit(base), true);
    assert.equal(logic.canSplit({ ...base, ticked: 0 }), false);
    assert.equal(logic.canSplit({ ...base, busy: true }), false);
    assert.equal(logic.canSplit({ ...base, hasBridge: false }), false);
    assert.equal(logic.canSplit({ ...base, hasModel: false }), false);
    assert.equal(logic.canSplit(), false);
});

test('split_figure gets the ticked cuts with their joins, the engine\'s own gap, and the unit', () => {
    const rows = logic.rows(FOUND);
    rows[1].ticked = false;
    rows[2].join = 'snap';
    rows[3].join = 'nonsense';
    same(logic.args(rows, 'cm'), [[
        { name: 'Head', normal: [0, 0, 1], at: [0, 0, 150], joint: 'ball' },
        { name: 'Arm (right)', normal: [1, 0, 0], at: [30, 0, 120], joint: 'snap' },
        { name: 'Leg (left)', normal: [0, 0, -1], at: [-10, 0, 60], joint: 'none' },
        { name: 'Leg (right)', normal: [0, 0, -1], at: [10, 0, 60], joint: 'pin' },
    ], null, 'cm']);
    assert.equal(logic.args(rows, 'furlong')[2], 'mm');
    same(logic.args(null, 'mm'), [[], null, 'mm']);
});

/* ---------------------------------------------------------------- the sheet */
test('Show puts the sheet through the cut\'s point, square to its direction', () => {
    const rows = logic.rows(FOUND);
    same(logic.plane(rows[2]), { normal: [1, 0, 0], low: 10, offset: 20 }, 'arm: the plane at x = 30, 20 beyond the model\'s left');
    same(logic.plane(rows[3]), { normal: [0, 0, -1], low: -100, offset: 40 }, 'leg: pointing down');
    // A direction not of length one is made so; the plane still goes through the point.
    const p = logic.plane({ normal: [0, 0, 2], at: [0, 0, 50], offset: 30 });
    same(p, { normal: [0, 0, 1], low: 20, offset: 30 });
    assert.equal(p.low + p.offset, 50);
    same(logic.plane({ normal: [0, 0, 1], at: [0, 0, 7], offset: null }), { normal: [0, 0, 1], low: 7, offset: 0 });
    assert.equal(logic.plane({ normal: [0, 0, 0], at: [0, 0, 0] }), null);
    assert.equal(logic.plane(null), null);
});

/* ---------------------------------------------------------------- after the split */
test('the join made at each cut, with its size', () => {
    assert.equal(logic.joinMade(SPLIT.split.cuts[0]), '6 mm ball joint, tilts about 17°');
    assert.equal(logic.joinMade({ joint: 'posable', ball_diameter_mm: 8, tilt: { smallest_deg: 21.6, largest_deg: 45.8 } }), '8 mm posable ball, tilts 22 to 46°');
    assert.equal(logic.joinMade({ joint: 'posable', ball_diameter_mm: 8, tilt: { smallest_deg: 41.8, largest_deg: 42.2 } }), '8 mm posable ball, tilts 42° every way');
    assert.equal(logic.joinMade({ joint: 'posable', diameter_mm: 8 }), '8 mm posable ball', 'no tilt said: none made up');
    assert.equal(logic.joinMade(SPLIT.split.cuts[1]), '2 pins, 5 mm across');
    assert.equal(logic.joinMade({ joint: 'snap', count: 1, diameter_mm: 4.5 }), '1 snap pin, 4.5 mm across');
    assert.equal(logic.joinMade({ joint: 'dowel', count: 2, diameter_mm: 5 }), '2 dowels, 5 mm across, printed beside the model');
    assert.equal(logic.joinMade({ joint: 'ball', diameter_mm: 8 }), '8 mm ball joint', 'no tilt given: none said');
    assert.equal(logic.joinMade({ joint: 'pin' }), 'pins', 'no sizes given: the join still named');
    assert.equal(logic.joinMade({ joint: 'none' }), 'no join: glue it on');
});

test('the result: one line per cut, how to put each kind together, Undo, and a printer for each part', () => {
    const said = logic.summary(SPLIT);
    assert.equal(said.status, 'Split into 4 parts.');
    same(said.lines, [
        'Split into 4 parts: each limb was moved 5 mm out, so the parts stand apart.',
        'Head: 6 mm ball joint, tilts about 17°',
        'Leg (left): 2 pins, 5 mm across',
        'Arm (right): no join: glue it on',
        'Ball joints: print one first to check the fit, then press each ball into its socket until it clicks.',
        'Pins: push each limb onto its pins, with a little glue if you like.',
        'No join: glue those parts on where the cut faces meet.',
        'Undo takes the whole split back in one step.',
        'To print parts on different printers, see A printer for each part on the Export card.',
    ]);
    same(said.notes, ['Leg (left): No room for a key pin, so the leg goes on two ways.'], 'a note names its cut');
    assert.equal(said.kind, 'warn');
    assert.equal(logic.doneLine(said), 'Split into 4 parts. Undo takes the whole split back in one step.');
    const bare = logic.summary({ success: true, split: { cuts: [{ name: 'Head', joint: 'ball' }] } });
    assert.equal(bare.status, 'Split into 2 parts.', 'parts not given: the cuts and the body');
    assert.equal(bare.kind, 'ok');
    assert.equal(bare.lines.at(-1), logic.PRINTERS);
});

/* ---------------------------------------------------------------- tabs, the Cut card and the page */
test('tabs: finding is a quiet look; splitting is announced when it finishes in another tab', () => {
    const tabsCtx = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8'), tabsCtx);
    const tabs = tabsCtx.window.meshwrightTabs.logic;
    assert.equal(tabs.DOING.figure_cuts, 'Finding the head, arms and legs');
    assert.equal(tabs.DOING.split_figure, 'Splitting the figure');
    assert.ok(tabs.QUIET.has('figure_cuts'), 'its list goes with its tab: a toast would point at nothing');
    assert.ok(!tabs.QUIET.has('split_figure'), 'a change the person asked for');
    assert.equal(tabs.DOING.cut_plane, 'Cutting');
    assert.equal(tabs.isGlobal('figure_cuts'), false, 'about the model on screen');
    assert.equal(tabs.isGlobal('split_figure'), false);
    const tabsSource = fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8');
    assert.match(tabsSource, /window\.meshwrightFigureSplit\.leave\(\)/, 'leaving a tab drops the list');
});

test('the Cut card leaves its sheet to a cut shown here, and takes it back through place', () => {
    const cut = fs.readFileSync(path.join(__dirname, '../ui/js/cut.js'), 'utf8');
    const place = cut.slice(cut.indexOf('function placePlane()'), cut.indexOf('function dragged('));
    assert.match(place, /meshwrightFigureSplit/);
    assert.ok(place.indexOf('figure.showing()') < place.indexOf('v.showCutPlane('), 'asked before the sheet is placed');
    assert.match(cut, /window\.meshwrightCut = \{ logic, refresh, leave, place: placePlane, restart, gapsChanged \};/);
});

test('the page: shut until wanted and remembered, in the Cut card under Cut into parts, every id there', () => {
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    const fold = html.match(/<details[^>]*id="figureFold"[^>]*>/);
    assert.ok(fold, 'the section is there');
    assert.ok(!/\bopen\b/.test(fold[0].replace(/id="[^"]*"/, '')), 'collapsed by default');
    assert.match(fold[0], /data-fold="figure-split"/, 'remembers being opened');
    const card = html.slice(html.indexOf('id="cardCut"'), html.indexOf('</section>', html.indexOf('id="cardCut"')));
    const at = s => { const i = card.indexOf(s); assert.ok(i >= 0, s); return i; };
    assert.ok(at('id="cutSplitPart"') < at('id="figureFold"') && at('id="figureFold"') < at('id="cutFlatPart"'));
    assert.ok(at('id="cutFitPart"') < at('id="cutResult"'), 'the card\'s own result box stays last');
    const ids = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
    const used = new Set([...source.matchAll(/\$\('([A-Za-z0-9_-]+)'\)/g)].map(m => m[1]));
    for (const id of used) assert.ok(ids.has(id), `#${id} is used by figure_split.js but missing from index.html`);
    assert.match(card, /id="btnFigureFind"[^>]*disabled[^>]*>Find the head, arms and legs</);
    assert.match(card, /id="btnFigureSplit"[^>]*disabled[^>]*>Split into parts</);
    assert.match(card, /<p class="hint fs-state" id="figureState" role="status"><\/p>/);
    assert.match(card, /id="figureError" role="alert"/);
    assert.match(card, /class="cut-error print-doubt hidden" id="figureError"/, 'the card\'s own alert style');
    assert.match(card, /id="figureHint"[^>]*>Each cut goes through that limb only, and the limb moves a little away so the parts stand apart\. A ball joint lets an arm or the head turn\. A posable ball tilts further, for a limb you want to pose\. Pins suit legs, which carry the figure's weight\.</);
    assert.ok(/id="figureResult"(?![^>]*aria-live)/.test(card), 'the result box is not read out whole');
    assert.ok(html.indexOf('js/cut.js') < html.indexOf('js/figure_split.js'));
});

/* ---------------------------------------------------------------- the section, driven */
function fakePage() {
    const nodes = new Map();
    const make = (tag, id) => {
        const listeners = {};
        const classes = new Set();
        const node = {
            tagName: tag.toUpperCase(), id, dataset: {}, style: {}, title: '', disabled: false, value: '', checked: false,
            open: false, innerHTML: '', _text: '',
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
    const ids = [...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1]).concat(['stateBadge', 'selUnit', 'cutSplitPart', 'cutFlatPart']);
    for (const id of new Set(ids)) nodes.set(id, make(/^btn/.test(id) ? 'button' : 'div', id));
    nodes.get('figureBody').classList.add('hidden');
    nodes.get('figureError').classList.add('hidden');
    nodes.get('figureResult').classList.add('hidden');
    const listeners = {};
    const document = {
        activeElement: null,
        getElementById: id => nodes.get(id) || null,
        querySelector: () => null,
        querySelectorAll: () => [],
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        fire(type, detail) { for (const fn of listeners[type] || []) fn({ detail }); },
        key(key) { for (const fn of listeners.keydown || []) fn({ key, defaultPrevented: false }); },
    };
    return { nodes, document };
}

function drive({ found = () => FOUND, split = () => SPLIT, bridges = true } = {}) {
    const state = { hasModel: true, tab: 't1', badge: 'state #1' };
    const page = fakePage();
    const $ = id => page.nodes.get(id);
    const asked = [];
    const sent = [];
    const statuses = [];
    const viewer = [];
    const cut = [];
    const shown = [];
    let observer = null;
    const window = {
        t: i18n.t, meshwrightI18n: i18n,
        pywebview: { api: bridges ? {
            figure_cuts: async (...args) => { asked.push(args); return found(args, asked.length); },
            split_figure: async (...args) => { sent.push(args); return split(args, sent.length); },
        } : {} },
        meshwright: {
            get hasModel() { return state.hasModel; }, setStatus: (...a) => statuses.push(a),
            showModel: res => { shown.push(res); state.badge = `state #${res.state_id}`; $('stateBadge').textContent = state.badge; return true; },
            toast() {}, dismissToast() {},
        },
        meshwrightTabs: { get active() { return state.tab; } },
        meshwrightCut: { place: () => cut.push('place'), restart: () => cut.push('restart') },
        viewer: {
            showCutPlane: o => viewer.push(['plane', o]), hideCutPlane: () => viewer.push(['hide']),
            highlight: loc => viewer.push(['highlight', loc]), clearHighlight: () => viewer.push(['clear']),
        },
    };
    const ctx = vm.createContext({
        window, document: page.document, console, clearTimeout, setTimeout: fn => setImmediate(fn),
        MutationObserver: class { constructor(fn) { observer = fn; } observe() {} },
    });
    vm.runInContext(source, ctx);
    $('stateBadge').textContent = state.badge;
    $('selUnit').value = 'cm';
    page.document.fire('DOMContentLoaded');
    const box = (attrs, value, checked) => ({ dataset: attrs, value, checked });
    return {
        $, page, asked, sent, statuses, viewer, cut, shown, state, window: ctx.window,
        changeModel: badge => { state.badge = badge; $('stateBadge').textContent = badge; observer(); },
        tick: (i, on) => $('figureList').fire('change', { target: { closest: () => box({ pick: String(i) }, 'on', on) } }),
        join: (i, value) => $('figureList').fire('change', { target: { closest: () => box({ join: String(i) }, value) } }),
        show: i => $('figureList').fire('click', { target: { closest: () => ({ dataset: { show: String(i) } }) } }),
        find: () => $('btnFigureFind').fire('click'),
        split: () => $('btnFigureSplit').fire('click'),
    };
}

const settle = async () => { for (let i = 0; i < 4; i++) await new Promise(r => setImmediate(r)); };
const rowsIn = html => (html.match(/<li class="fs-row"/g) || []).length;

test('the section: Find shows it is working, then lists each place with its tick, size, join and Show', async () => {
    const d = drive();
    assert.equal(d.$('btnFigureFind').disabled, false);
    assert.equal(d.$('btnFigureSplit').disabled, true, 'nothing found yet');
    d.find();
    assert.equal(d.$('btnFigureFind').textContent, 'Finding…');
    assert.equal(d.$('btnFigureFind').disabled, true);
    assert.equal(d.$('figureState').textContent, 'Finding the head, arms and legs…');
    await settle();
    same(d.asked, [['cm']], 'sizes in the unit Export file is set to');
    assert.equal(d.$('btnFigureFind').textContent, 'Find the head, arms and legs');
    const html = d.$('figureList').innerHTML;
    assert.equal(rowsIn(html), 5);
    assert.equal(d.$('figureBody').classList.contains('hidden'), false);
    assert.match(html, /<input type="checkbox" data-pick="0" checked aria-label="Cut off the Head">/);
    assert.match(html, /<span class="fs-name">Arm \(left\)<\/span><\/label><span class="fs-size">about 6\.5 mm across<\/span>/);
    assert.match(html, /data-show="0" aria-pressed="false" aria-label="Show the Head cut"/);
    assert.match(html, /<select data-join="3" aria-label="Join for the Leg \(left\) cut">/);
    assert.match(html, /data-join="0"[^>]*>(?:(?!<\/select>).)*<option value="ball" selected>Ball joint<\/option>/, 'the head: a ball');
    assert.match(html, /data-join="3"[^>]*>(?:(?!<\/select>).)*<option value="pin" selected>Pins<\/option>/, 'a leg: pins');
    assert.equal(d.$('btnFigureSplit').textContent, 'Split into 6 parts');
    assert.equal(d.$('btnFigureSplit').disabled, false);
    assert.equal(d.$('figureState').textContent, logic.foundLine(5));
});

test('the section: ticks and joins change in place, never rebuilding the list; none ticked waits', async () => {
    const d = drive();
    d.find();
    await settle();
    const before = d.$('figureList').innerHTML;
    d.tick(1, false);
    assert.equal(d.$('btnFigureSplit').textContent, 'Split into 5 parts');
    d.join(2, 'snap');
    assert.equal(d.$('figureList').innerHTML, before, 'not rebuilt: a click in progress is not lost');
    for (const i of [0, 2, 3, 4]) d.tick(i, false);
    assert.equal(d.$('btnFigureSplit').disabled, true);
    assert.equal(d.$('btnFigureSplit').textContent, 'Split into parts');
    assert.equal(d.$('figureState').textContent, 'Tick at least one cut to split the figure.');
    d.split();
    await settle();
    same(d.sent, [], 'nothing sent with nothing ticked');
    d.tick(2, true);
    d.split();
    await settle();
    same(d.sent, [[[{ name: 'Arm (right)', normal: [1, 0, 0], at: [30, 0, 120], joint: 'snap' }], null, 'cm']]);
});

test('the section: Split makes the cuts, then says what was made, Undo, and the Export card', async () => {
    const d = drive();
    d.find();
    await settle();
    d.split();
    assert.equal(d.$('btnFigureSplit').textContent, 'Splitting…');
    assert.equal(d.$('figureState').textContent, 'Splitting the figure…');
    await settle();
    assert.equal(d.sent.length, 1);
    assert.equal(d.sent[0][0].length, 5);
    assert.equal(d.shown.length, 1, 'the new model drawn, as after a cut');
    same(d.cut, ['restart'], 'the Cut card starts from halfway on the new shape');
    const result = d.$('figureResult').innerHTML;
    assert.equal(d.$('figureResult').classList.contains('hidden'), false);
    assert.match(result, /Head: 6 mm ball joint, tilts about 17°/);
    assert.match(result, /Leg \(left\): 2 pins, 5 mm across/);
    assert.match(result, /<strong>Check this\. <\/strong>Leg \(left\): No room for a key pin/);
    assert.match(result, /Undo takes the whole split back in one step\./);
    assert.match(result, /To print parts on different printers, see A printer for each part on the Export card\./);
    assert.equal(d.$('figureList').innerHTML, '', 'the list was for the figure before the split');
    assert.equal(d.$('figureBody').classList.contains('hidden'), true);
    assert.equal(d.$('figureState').textContent, 'Split into 4 parts. Undo takes the whole split back in one step.');
    assert.deepEqual(d.statuses.at(-1).slice(0, 2), ['Split into 4 parts. Undo takes the whole split back in one step.', 'rejected'],
        'a note to check: said as a warning');
    // The badge moves to the new state: the result is about that state, so it stays.
    d.changeModel('state #2');
    assert.equal(d.$('figureResult').classList.contains('hidden'), false);
    assert.equal(d.$('figureState').textContent, 'Split into 4 parts. Undo takes the whole split back in one step.');
    // Undo: the result no longer holds.
    d.changeModel('state #1');
    assert.equal(d.$('figureResult').classList.contains('hidden'), true);
    assert.equal(d.$('figureState').textContent, '');
});

test('the section: a refusal is said as an alert and the list stays to put it right', async () => {
    const why = 'Arm (left): The cut face is too narrow for a ball joint. Choose pins or no join for it. Nothing was changed.';
    const d = drive({ split: () => ({ success: false, error: why }) });
    d.find();
    await settle();
    d.split();
    await settle();
    assert.equal(d.$('figureError').textContent, why);
    assert.equal(d.$('figureError').classList.contains('hidden'), false);
    assert.deepEqual(d.statuses.at(-1).slice(0, 2), [why, 'error']);
    assert.equal(rowsIn(d.$('figureList').innerHTML), 5, 'kept');
    assert.equal(d.$('btnFigureSplit').disabled, false);
    same(d.cut, [], 'nothing changed, nothing restarted');
    // A thrown bridge error is said too, with what to do.
    const t = drive({ split: () => { throw new Error('bridge gone'); } });
    t.find();
    await settle();
    t.split();
    await settle();
    assert.equal(t.$('figureError').textContent, 'Splitting stopped: bridge gone. Nothing was changed.');
});

test('the section: a limb left out of the list is said above it', async () => {
    const note = 'Arm (left) is joined to the figure in more than one place.';
    const d = drive({ found: () => ({ ...FOUND, note }) });
    d.find();
    await settle();
    assert.equal(d.$('figureNote').textContent, note);
    assert.equal(d.$('figureNote').classList.contains('hidden'), false);
    assert.equal(d.$('figureBody').classList.contains('hidden'), false, 'with the cuts that were found');
    const none = drive({ found: () => FOUND });
    none.find();
    await settle();
    assert.equal(none.$('figureNote').classList.contains('hidden'), true);
});

test('the section: nothing found says the engine\'s note in the alert; an error the same', async () => {
    const note = 'No head, arms or legs were found to cut off: the figure may be one solid shape. Cut it by hand on the Cut card.';
    const d = drive({ found: () => ({ success: true, cuts: [], parts: 1, note }) });
    d.find();
    await settle();
    assert.equal(d.$('figureError').textContent, note);
    assert.equal(d.$('figureError').classList.contains('hidden'), false);
    assert.equal(d.$('figureBody').classList.contains('hidden'), true);
    assert.equal(d.$('btnFigureSplit').disabled, true);

    const e = drive({ found: () => ({ success: false, error: 'The model is open where the cuts go: run Repair first.' }) });
    e.find();
    await settle();
    assert.equal(e.$('figureError').textContent, 'The model is open where the cuts go: run Repair first.');
    assert.equal(e.$('btnFigureFind').disabled, false, 'Find can be pressed again');
});

test('the section: the list is dropped when the model changes, and never applied to another', async () => {
    const d = drive();
    d.find();
    await settle();
    d.changeModel('state #3');
    assert.equal(d.$('figureList').innerHTML, '');
    assert.equal(d.$('figureBody').classList.contains('hidden'), true);
    assert.equal(d.$('btnFigureSplit').disabled, true);
    d.split();
    await settle();
    same(d.sent, []);

    // Another tab, same state number: still another model.
    const t = drive();
    t.find();
    await settle();
    t.state.tab = 't2';
    t.changeModel('state #1');
    assert.equal(t.$('figureList').innerHTML, '');

    // An answer that comes back after the model changed is dropped.
    let release;
    const late = drive({ found: () => new Promise(r => { release = r; }) });
    late.find();
    await settle();
    late.changeModel('state #4');
    release(FOUND);
    await settle();
    assert.equal(late.$('figureList').innerHTML, '', 'found on the shape before');
    assert.equal(late.$('btnFigureFind').disabled, false);

    // Leaving the tab (tabs.js) drops it too.
    const l = drive();
    l.find();
    await settle();
    l.window.meshwrightFigureSplit.leave();
    assert.equal(l.$('figureList').innerHTML, '');
});

test('the section: Show puts the sheet and the mark on that cut; again or Esc clears it and gives the sheet back', async () => {
    const d = drive();
    d.find();
    await settle();
    const fs = d.window.meshwrightFigureSplit;
    d.show(2);
    same(d.viewer, [['plane', { normal: [1, 0, 0], low: 10, offset: 20, min: 20, max: 20 }], ['highlight', { points: [[30, 0, 120]] }]]);
    assert.ok(!('onDrag' in d.viewer[0][1]), 'shown, not dragged');
    assert.equal(fs.showing(), true, 'the Cut card leaves the sheet alone meanwhile');
    d.show(2);
    same(d.viewer.slice(2), [['clear'], ['hide']]);
    same(d.cut, ['place'], 'the Cut card puts its own sheet back');
    assert.equal(fs.showing(), false);
    d.show(0);
    d.show(3);
    same(d.cut, ['place'], 'one cut to another: the sheet is not handed back in between');
    d.page.document.key('Escape');
    same(d.cut, ['place', 'place']);
    assert.equal(fs.showing(), false);
    const count = d.viewer.length;
    d.page.document.key('Escape');
    assert.equal(d.viewer.length, count, 'Esc with nothing shown leaves other highlights alone');
    // Working in Cut into parts: its own sheet is wanted again.
    d.show(1);
    d.$('cutSplitPart').fire('pointerdown');
    assert.equal(fs.showing(), false);
    // A new state of the model clears the cut shown, with the list.
    d.show(1);
    d.changeModel('state #9');
    assert.equal(fs.showing(), false);
    assert.equal(d.cut.at(-1), 'place');
});

test('the section: no model, or a desktop part too old, says what to do', async () => {
    const d = drive();
    d.state.hasModel = false;
    d.changeModel('');
    assert.equal(d.$('btnFigureFind').disabled, true);
    assert.equal(d.$('figureState').textContent, 'Open a model, then find where to cut it.');
    const old = drive({ bridges: false });
    assert.equal(old.$('btnFigureFind').disabled, true);
    assert.match(old.$('figureState').textContent, /run install\.bat again/);
});

test('the section: a split that finished after its tab was left shows nothing here', async () => {
    const d = drive({ split: () => ({ success: true, stale: true }) });
    d.find();
    await settle();
    d.split();
    await settle();
    assert.equal(d.$('figureResult').classList.contains('hidden'), true);
    same(d.shown, []);
    assert.deepEqual(d.statuses.at(-1), ['', 'ok']);
});

test('Show puts the camera back only when it was not moved in between', () => {
    const pose = { position: [10, 20, 30], target: [0, 0, 5] };
    assert.ok(logic.samePose(pose, { position: [10, 20, 30.0000000001], target: [0, 0, 5] }), 'a hair is the same');
    assert.ok(!logic.samePose(pose, { position: [10, 20, 31], target: [0, 0, 5] }), 'orbited: moved');
    assert.ok(!logic.samePose(pose, { position: [10, 20, 30], target: [0, 1, 5] }), 'panned: moved');
    assert.ok(!logic.samePose(pose, null) && !logic.samePose(null, pose), 'nothing to compare: not the same');
});

test('a posable ball: sent as chosen, never suggested here, and worded as something to try', () => {
    const rows = logic.rows(FOUND);
    assert.ok(rows.every(r => r.join !== 'posable'), 'what is suggested is the engine\'s, as before');
    rows[0].join = 'posable';
    assert.equal(logic.args(rows, 'mm')[0][0].joint, 'posable');
    const said = logic.summary({ split: { parts: 2, gap_mm: 5, cuts: [{ name: 'Head', joint: 'posable', diameter_mm: 8, notes: [] }] } });
    const how = said.lines.find(l => l.startsWith('Posable balls:'));
    assert.match(how, /Press each ball straight into its socket/);
    assert.match(how, /try it with a test print first/);
    assert.doesNotMatch(how, /click/);
});
