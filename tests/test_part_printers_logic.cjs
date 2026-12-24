/*
 * A printer for each part (ui/js/part_printers.js), in Export file: the printers each
 * part can have (My printers first, then any printer by maker), the printer each part
 * starts on (the one chosen in Print check), the line saying which files Save writes, the
 * warning for a part bigger than its printer's plate even turned, what export_by_printer
 * is sent, what is said after saving, and the section driven on a small stand-in page:
 * shown only for a model in two parts or more, never rebuilt while a printer box is in
 * use, and the save said in one sentence rather than the whole result box.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');     // English, as the window starts

const source = fs.readFileSync(path.join(__dirname, '../ui/js/part_printers.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightPartPrinters;
const plain = v => JSON.parse(JSON.stringify(v));
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

// What list_printers gives: two of mine (one resin), and catalogue printers.
const MACHINES = [
    { id: 'my|aa', maker: 'My printers', model: 'Workshop K1', mine: true, based_on: 'creality|k1', technology: 'fdm', build_mm: [220, 220, 250] },
    { id: 'my|bb', maker: 'My printers', model: 'Desk Mars', mine: true, based_on: 'elegoo|mars 5 ultra', technology: 'resin', build_mm: [153, 77, 165] },
    { id: 'anycubic|kobra 2', maker: 'Anycubic', model: 'Kobra 2', technology: 'fdm', build_mm: [220, 220, 250] },
    { id: 'anycubic|photon p1', maker: 'Anycubic', model: 'Photon P1', technology: 'resin', build_mm: [223, 126, 230], installed: true },
    { id: 'creality|k1', maker: 'Creality', model: 'Creality K1', technology: 'fdm', build_mm: [220, 220, 250] },
    { id: 'bambu|p1s', maker: 'Bambu Lab', model: 'P1S', technology: 'fdm', build_mm: [256, 256, 256] },
];
const ORDER = ['my|bb', 'my|aa'];

/* ---------------------------------------------------------------- the printer boxes */
test('each box lists My printers first, in their order, then every printer by maker A to Z', () => {
    const groups = logic.options(MACHINES, ORDER);
    same(groups.map(g => g.group), ['★ My printers', 'Anycubic', 'Bambu Lab', 'Creality']);
    same(groups[0].options, [{ value: 'my|bb', label: 'Desk Mars (resin)' }, { value: 'my|aa', label: 'Workshop K1' }]);
    same(groups[1].options, [
        { value: 'anycubic|kobra 2', label: 'Kobra 2' },
        { value: 'anycubic|photon p1', label: 'Photon P1 (resin) (on this PC)' },
    ]);
    // Nobody has printers of their own yet: the makers only.
    same(logic.options(MACHINES.filter(m => !m.mine), []).map(g => g.group), ['Anycubic', 'Bambu Lab', 'Creality']);
    same(logic.options([], []), []);
});

test('names read as the printer list reads them', () => {
    assert.equal(logic.nameOf(MACHINES[0]), 'Workshop K1', 'one of mine by its nickname');
    assert.equal(logic.nameOf(MACHINES[2]), 'Anycubic Kobra 2');
    assert.equal(logic.nameOf(MACHINES[4]), 'Creality K1', 'not "Creality Creality K1"');
});

/* ---------------------------------------------------------------- where each part starts */
test('every part starts on the printer chosen in Print check; one chosen here stays', () => {
    same(logic.choices(3, [], 'anycubic|kobra 2', MACHINES, ORDER), ['anycubic|kobra 2', 'anycubic|kobra 2', 'anycubic|kobra 2']);
    same(logic.choices(3, [null, 'anycubic|photon p1'], 'anycubic|kobra 2', MACHINES, ORDER),
        ['anycubic|kobra 2', 'anycubic|photon p1', 'anycubic|kobra 2']);
    // A printer since taken off the list (one of mine removed) goes back to Print check's.
    same(logic.choices(2, ['my|gone', 'my|aa'], 'creality|k1', MACHINES, ORDER), ['creality|k1', 'my|aa']);
});

test('before Print check has a printer, a part has none: it says "Choose a printer…", not a guess', () => {
    same(logic.choices(2, [], '', MACHINES), ['', '']);
    same(logic.choices(2, [], 'not|listed', MACHINES), ['', '']);
    same(logic.choices(2, [null, 'my|aa'], '', MACHINES), ['', 'my|aa'], 'one chosen here is still kept');
    same(logic.choices(2, [], 'creality|k1', []), ['', '']);
    same(logic.choices(0, [], 'creality|k1', MACHINES), []);
    same(logic.ready({ hasModel: true, hasBridge: true, loaded: true, choices: logic.choices(2, [], '', MACHINES) }),
        { can: false, state: 'Choose a printer for every part.' });
});

test('choices made here hold for the same list of parts only, and closed tabs are forgotten', () => {
    same(logic.keptFor({ key: 'k1', picked: ['a', 'b'] }, 'k1'), ['a', 'b']);
    same(logic.keptFor({ key: 'k1', picked: ['a', 'b'] }, 'k2'), [], 'renumbered parts start afresh');
    same(logic.keptFor(undefined, 'k1'), []);
    same(logic.keptFor({ key: 'k1', picked: ['a'] }, null), []);
    same(logic.stale(['t1', 't2', 't3'], ['t1', 't3'], 't1'), ['t2']);
    same(logic.stale(['t1', 't2'], [], 't2'), ['t1'], 'the tab on screen is kept even before the bar is drawn');
    same(logic.stale([], ['t1'], 't1'), []);
});

/* ---------------------------------------------------------------- the line under the list */
test('the line says which files Save writes, in the order the printers are first chosen', () => {
    const groups = logic.groups(['anycubic|kobra 2', 'anycubic|photon p1', 'anycubic|photon p1'], MACHINES);
    same(groups.map(g => [g.id, g.name, g.parts]), [
        ['anycubic|kobra 2', 'Anycubic Kobra 2', [1]],
        ['anycubic|photon p1', 'Anycubic Photon P1', [2, 3]],
    ]);
    assert.equal(logic.summary(groups), '2 files: Anycubic Kobra 2 (1 part), Anycubic Photon P1 (2 parts)');
});

test('every part on one printer says how to split them', () => {
    const groups = logic.groups(['my|aa', 'my|aa'], MACHINES);
    assert.equal(logic.summary(groups),
        '1 file: Workshop K1 (2 parts). Choose another printer for a part to print it on a second machine.');
    assert.equal(logic.summary([]), '');
});

test('the line also says how many parts still need a printer and how many are too big', () => {
    const two = logic.groups(['anycubic|kobra 2', 'my|bb', 'my|bb'], MACHINES);
    assert.equal(logic.summary(two, { tooBig: 1 }),
        '2 files: Anycubic Kobra 2 (1 part), Desk Mars (2 parts). 1 part is too big for its printer.');
    assert.equal(logic.summary(two, { tooBig: 2 }),
        '2 files: Anycubic Kobra 2 (1 part), Desk Mars (2 parts). 2 parts are too big for their printers.');
    const one = logic.groups(['my|aa', ''], MACHINES);
    assert.equal(logic.summary(one, { unchosen: 1 }), '1 file: Workshop K1 (1 part). 1 part still needs a printer.');
    assert.equal(logic.summary([], { unchosen: 3 }),
        'Choose a printer for each part, or choose one in Print check for them all.');
    // The count the line uses: parts too big for the printer each one has.
    assert.equal(logic.tooBig([{ size_mm: [170, 100, 50] }, { size_mm: [170, 100, 50] }, { size_mm: [5, 5, 5] }],
        ['my|bb', 'my|aa', 'my|bb'], MACHINES), 1);
});

/* ---------------------------------------------------------------- does it fit */
test('a part fits when it goes on the plate turned whichever way suits', () => {
    assert.equal(logic.fits([82, 40, 35], [220, 220, 250]), true);
    assert.equal(logic.fits([240, 30, 30], [220, 220, 250]), true, 'stood on end, its longest side goes up');
    assert.equal(logic.fits([160, 100, 50], [153, 77, 165]), true, 'turned: 50 ≤ 77, 100 ≤ 153, 160 ≤ 165');
    assert.equal(logic.fits([170, 100, 50], [153, 77, 165]), false, 'longest side longer than any of the plate');
    assert.equal(logic.fits([150, 150, 90], [153, 77, 165]), false, 'its shortest side is still wider than the plate is');
    assert.equal(logic.fits([500, 500, 500], null), true, 'plate not known: nothing to say');
    assert.equal(logic.fits([500, 500, 500], [0, 0, 0]), true);
});

test('a part too big says so beside it, naming the printer, its plate and what to do', () => {
    const part = { size_mm: [170, 100, 50] };
    assert.equal(logic.fitNote(part, MACHINES[1]),
        "Bigger than the Desk Mars's plate (153 × 77 × 165 mm), even turned. "
        + 'Choose a bigger printer for it, scale the model down, or cut this part smaller (Cut card).');
    assert.equal(logic.fitNote({ size_mm: [82, 40, 35] }, MACHINES[1]), '');
    assert.equal(logic.fitNote(part, null), '', 'no printer yet: nothing to say');
    assert.equal(logic.tooBig([part, { size_mm: [10, 10, 10] }], ['my|bb', 'my|bb'], MACHINES), 1);
});

test('sizes read in whole millimetres, small ones with a decimal', () => {
    assert.equal(logic.dims([82.4, 40, 35.6]), '82 × 40 × 36');
    assert.equal(logic.dims([4.25, 0.4, 12]), '4.3 × 0.4 × 12');
    assert.equal(logic.dims(null), '');
});

/* ---------------------------------------------------------------- when it shows */
test('shown for two parts or more; past 64 it says so plainly instead of a list', () => {
    same(logic.overview({ success: true, count: 1, parts: [{}] }), { show: false, tooMany: false, count: 1, message: '' });
    same(logic.overview({ success: false, error: 'x' }), { show: false, tooMany: false, count: 0, message: '' });
    same(logic.overview(null), { show: false, tooMany: false, count: 0, message: '' });
    same(logic.overview({ success: true, count: 3, parts: [{}, {}, {}] }), { show: true, tooMany: false, count: 3, message: '' });
    const many = logic.overview({ success: true, count: 120, too_many: true, parts: [] });
    assert.equal(many.show, true);
    assert.equal(many.tooMany, true);
    assert.equal(many.message, 'This model is in 120 separate parts, too many to give each its own printer (64 at most). '
        + 'Join the small pieces first in Separate pieces, or export the whole model to one printer with Export above.');
});

test('Save waits for the printer list and for a printer on every part', () => {
    const base = { hasModel: true, hasBridge: true, busy: false, loaded: true, choices: ['a', 'b'] };
    same(logic.ready(base), { can: true, state: '' });
    same(logic.ready({ ...base, loaded: false }), { can: false, state: 'Reading the printer list…' });
    same(logic.ready({ ...base, choices: ['a', ''] }), { can: false, state: 'Choose a printer for every part.' });
    same(logic.ready({ ...base, busy: true }), { can: false, state: '' });
    same(logic.ready({ ...base, hasModel: false }), { can: false, state: '' });
});

test('export_by_printer gets one printer per part, the key, Export\'s unit and Rest on build plate', () => {
    same(logic.args({ choices: ['a', 'b', 'a'], key: 'k1', unit: 'cm', align: false }), [['a', 'b', 'a'], 'k1', 'cm', false]);
    same(logic.args({ choices: ['a'], key: null, unit: 'furlong' }), [['a'], '', 'mm', true]);
});

/* ---------------------------------------------------------------- after saving */
const SAVED = {
    success: true, parts: 3,
    files: [
        { printer: 'Anycubic Kobra 2', printer_id: 'anycubic|kobra 2', technology: 'fdm', parts: [1],
          filename: 'Robot - Anycubic Kobra 2 (1 part).3mf', output_path: 'D:\\Prints\\Robot - Anycubic Kobra 2 (1 part).3mf',
          file_size_mb: 1.2, fits: true },
        { printer: 'Anycubic Photon P1', printer_id: 'anycubic|photon p1', technology: 'resin', parts: [2, 3],
          filename: 'Robot - Anycubic Photon P1 (2 parts).stl', output_path: 'D:\\Prints\\Robot - Anycubic Photon P1 (2 parts).stl',
          file_size_mb: 3.4, fits: false },
    ],
    notes: ['Part 3 (240 × 30 × 30 mm) is bigger than the Anycubic Photon P1\'s plate (223 × 126 × 230 mm), even turned: '
        + 'choose a bigger printer for it, scale it down, or cut it smaller (Cut card).'],
};

test('the status after saving names the first file and says the rest are beside it', () => {
    assert.equal(logic.savedText(SAVED),
        'Saved 2 files, one per printer: Robot - Anycubic Kobra 2 (1 part).3mf and the rest beside it');
    assert.equal(logic.savedText({ success: true, files: [SAVED.files[0]] }),
        'Saved Robot - Anycubic Kobra 2 (1 part).3mf, with every part for the Anycubic Kobra 2');
    assert.equal(logic.savedText({ success: true, files: [] }),
        'Nothing was saved. Choose a printer for each part, then save again.');
});

test('the result lists each file with its parts and kind, the engine\'s notes, and the folder', () => {
    const d = logic.describe(SAVED);
    assert.equal(d.folder, 'D:\\Prints');
    same(d.files.map(f => [f.filename, f.what, f.fits]), [
        ['Robot - Anycubic Kobra 2 (1 part).3mf', 'Part 1 for the Anycubic Kobra 2 · 3MF, each part its own object · 1.2 MB', true],
        ['Robot - Anycubic Photon P1 (2 parts).stl', 'Parts 2 and 3 for the Anycubic Photon P1 · STL for a resin slicer · 3.4 MB', false],
    ]);
    same(d.notes, SAVED.notes);
    same(d.replaced, []);
    same(logic.describe(null), { folder: '', files: [], notes: [], replaced: [] });
    same(logic.describe({ ...SAVED, replaced: ['a.3mf', '', 'b.stl'] }).replaced, ['a.3mf', 'b.stl']);
});

test('an error from the engine is said as it was said', () => {
    assert.equal(logic.errorText({ error: ' The model\'s parts have changed. ' }, 'x'), 'The model\'s parts have changed.');
    assert.equal(logic.errorText({}, 'Fallback.'), 'Fallback.');
});

/* ---------------------------------------------------------------- tabs and page */
test('tabs: the parts are a quick look; saving is announced when it finishes in another tab', () => {
    const tabsCtx = vm.createContext({ window: {}, console });
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8'), tabsCtx);
    const tabs = tabsCtx.window.meshwrightTabs.logic;
    assert.ok(tabs.QUIET.has('parts_overview'));
    assert.equal(tabs.DOING.parts_overview, undefined);
    assert.equal(tabs.isGlobal('parts_overview'), false, 'about the model on screen');
    assert.ok(!tabs.QUIET.has('export_by_printer'), 'a save the person asked for');
    assert.equal(tabs.DOING.export_by_printer, 'Saving one file per printer');
    assert.equal(tabs.isGlobal('export_by_printer'), false, 'about the model on screen, like export_model_file');
    assert.equal(tabs.isGlobal('export_model_file'), false);
});

test('the page: shut until wanted and remembered, in Export file, after Print check\'s script', () => {
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    const fold = html.match(/<details[^>]*id="partPrintersFold"[^>]*>/);
    assert.ok(fold, 'the section is there');
    assert.ok(!/\bopen\b/.test(fold[0].replace(/id="[^"]*"/, '')), 'collapsed by default');
    assert.match(fold[0], /data-fold="part-printers"/, 'remembers being opened');
    assert.match(fold[0], /\bhidden\b/, 'hidden until a model in parts is open');
    const exportCard = html.slice(html.indexOf('id="cardExport"'), html.indexOf('id="cardPack"'));
    assert.ok(exportCard.includes('id="partPrintersFold"'), 'inside Export file');
    assert.ok(/id="partPrintersResult"(?![^>]*aria-live)/.test(html), 'the result box is not a live region');
    assert.match(html, /id="partPrintersSaid"[^>]*role="status"/);
    assert.match(html, /<p class="sr-only" id="partPrintersSaid"/);
    assert.match(html, /id="partPrintersSummary"[^>]*aria-live="polite"/, 'the line under the list is said as it changes');
    assert.ok(html.indexOf('js/printer.js') < html.indexOf('js/part_printers.js'));
    assert.match(html, />Save one file per printer</);
});

/* ---------------------------------------------------------------- the section, driven */
function fakePage(tabs = () => []) {
    const nodes = new Map();
    const make = (tag, id) => {
        const listeners = {};
        const classes = new Set();
        const node = {
            tagName: tag.toUpperCase(), id, dataset: {}, style: {}, title: '', disabled: false, value: '', checked: false,
            innerHTML: '', _text: '',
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
            contains: other => !!other && other.parent === node,
            setAttribute() {}, scrollIntoView() {}, focus() {},
            querySelector() { return null; }, querySelectorAll() { return []; },
        };
        return node;
    };
    const ids = [...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1]).concat(['stateBadge', 'selUnit', 'chkAlign']);
    for (const id of new Set(ids)) nodes.set(id, make(/^btn/.test(id) ? 'button' : 'div', id));
    nodes.get('partPrintersFold').classList.add('hidden');
    const listeners = {};
    const document = {
        activeElement: null,
        getElementById: id => nodes.get(id) || null,
        querySelector: () => null,
        // The tab bar: one element per open tab, carrying its id.
        querySelectorAll: sel => (sel === '.tab[data-id]' ? tabs().map(id => ({ dataset: { id } })) : []),
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        fire(type, detail) { for (const fn of listeners[type] || []) fn({ detail }); },
        key(key) { for (const fn of listeners.keydown || []) fn({ key, defaultPrevented: false }); },
    };
    return { nodes, document, make };
}

const PARTS = (n = 3) => ({
    success: true, count: n, too_many: n > 64, key: `key${n}`,
    parts: Array.from({ length: Math.min(n, 64) }, (_, i) => ({
        index: i, faces: 100, size_mm: i === 2 ? [240, 30, 30] : [82, 40, 35],
        corners: [[0, 0, 0], [1, 1, 1]] })),
});

function driveSection({ overview = () => PARTS(), save = () => SAVED, pieces = 3, current = 'anycubic|kobra 2' } = {}) {
    const state = { hasModel: true, current, pieces, tab: 't1', tabs: ['t1'] };
    const page = fakePage(() => state.tabs);
    const $ = id => page.nodes.get(id);
    const asked = [];
    const sent = [];
    const statuses = [];
    const highlights = [];
    let observer = null;
    const window = {
        t: i18n.t, meshwrightI18n: i18n,
        pywebview: { api: {
            parts_overview: async (...args) => { asked.push(args); return overview(args, asked.length); },
            export_by_printer: async (...args) => { sent.push(args); return save(args, sent.length); },
        } },
        meshwright: {
            get hasModel() { return state.hasModel; }, setStatus: (...a) => statuses.push(a),
            pieces: { all: () => Array.from({ length: state.pieces }, (_, i) => i) },
        },
        meshwrightTabs: { get active() { return state.tab; } },
        meshwrightPrinter: { machines: () => MACHINES, current: () => (state.current ? { id: state.current } : null) },
        viewer: { highlight: loc => highlights.push(loc), clearHighlight: () => highlights.push(null) },
    };
    const ctx = vm.createContext({
        window, document: page.document, console, clearTimeout,
        // The section waits a moment after the model changes; here it does not.
        setTimeout: fn => setImmediate(fn),
        MutationObserver: class { constructor(fn) { observer = fn; } observe() {} },
    });
    vm.runInContext(source, ctx);
    $('stateBadge').textContent = 'state #1';
    $('selUnit').value = 'cm';
    $('chkAlign').checked = true;
    page.document.fire('DOMContentLoaded');
    page.document.fire('meshwright:printer-list', { machines: MACHINES, mine: ORDER });
    return {
        $, page, asked, sent, statuses, highlights, state,
        changeModel: text => { $('stateBadge').textContent = text; observer(); },
    };
}

const settle = async () => { for (let i = 0; i < 4; i++) await new Promise(r => setImmediate(r)); };

test('the section: a model in three parts lists them, each on Print check\'s printer', async () => {
    const d = driveSection();
    d.changeModel('state #1');
    await settle();
    same(d.asked, [['cm']], 'sizes in the unit Export file is set to');
    assert.equal(d.$('partPrintersFold').classList.contains('hidden'), false);
    const html = d.$('partPrintersList').innerHTML;
    assert.match(html, /Part 1<\/span><span class="pp-size">82 × 40 × 35 mm/);
    assert.match(html, /Part 3<\/span><span class="pp-size">240 × 30 × 30 mm/);
    assert.equal((html.match(/<select data-part=/g) || []).length, 3);
    assert.ok(html.indexOf('★ My printers') < html.indexOf('label="Anycubic"'), 'My printers first');
    assert.match(html, /aria-label="Printer for part 2"/);
    assert.equal(d.$('partPrintersSummary').textContent, '1 file: Anycubic Kobra 2 (3 parts). '
        + 'Choose another printer for a part to print it on a second machine.');
    assert.equal(d.$('btnPartPrinters').disabled, false);
});

test('the section: one piece asks nothing and stays hidden; past 64 parts it says so instead of a list', async () => {
    const one = driveSection({ pieces: 1 });
    one.changeModel('state #1');
    await settle();
    same(one.asked, [], 'a model in one piece is one part');
    assert.equal(one.$('partPrintersFold').classList.contains('hidden'), true);

    const many = driveSection({ overview: () => PARTS(90), pieces: 90 });
    many.changeModel('state #1');
    await settle();
    assert.equal(many.$('partPrintersFold').classList.contains('hidden'), false);
    assert.equal(many.$('partPrintersBody').classList.contains('hidden'), true);
    assert.match(many.$('partPrintersTooMany').textContent, /^This model is in 90 separate parts/);
    assert.equal(many.$('partPrintersList').innerHTML, '');
});

test('the section: choosing a printer updates the line in place, and the choice goes to the save', async () => {
    const d = driveSection();
    d.changeModel('state #1');
    await settle();
    const before = d.$('partPrintersList').innerHTML;
    for (const i of [1, 2]) {
        const box = { tagName: 'SELECT', dataset: { part: String(i) }, value: 'anycubic|photon p1',
            selectedOptions: [{ textContent: 'Photon P1' }] };
        d.$('partPrintersList').fire('change', { target: { closest: () => box } });
    }
    assert.equal(d.$('partPrintersList').innerHTML, before, 'not rebuilt: a click in progress is not lost');
    assert.equal(d.$('partPrintersSummary').textContent, '2 files: Anycubic Kobra 2 (1 part), Anycubic Photon P1 (2 parts). '
        + '1 part is too big for its printer.', 'part 3 is 240 mm long; the Photon P1 takes 230');

    // Print check moves to another printer: the part not chosen here follows it.
    d.state.current = 'creality|k1';
    d.page.document.fire('meshwright:printer');
    assert.equal(d.$('partPrintersSummary').textContent, '2 files: Creality K1 (1 part), Anycubic Photon P1 (2 parts). '
        + '1 part is too big for its printer.');

    d.$('btnPartPrinters').fire('click');
    assert.equal(d.$('btnPartPrinters').textContent, 'Saving…');
    await settle();
    same(d.sent, [[['creality|k1', 'anycubic|photon p1', 'anycubic|photon p1'], 'key3', 'cm', true]]);
    assert.deepEqual(d.statuses.at(-1).slice(0, 2),
        ['Saved 2 files, one per printer: Robot - Anycubic Kobra 2 (1 part).3mf and the rest beside it', 'ok']);
    const result = d.$('partPrintersResult').innerHTML;
    assert.equal(d.$('partPrintersResult').classList.contains('hidden'), false);
    assert.match(result, /Robot - Anycubic Photon P1 \(2 parts\)\.stl/);
    assert.match(result, /<li class="warn">.*Photon P1 \(2 parts\)/, 'a file with a part too big is marked');
    assert.match(result, /Saved in D:\\Prints\. Open each file in that printer's slicer\./);
    assert.match(result, /even turned: choose a bigger printer/, 'the engine\'s notes');
    assert.equal(d.$('partPrintersSaid').textContent,
        'Saved 2 files, one per printer: Robot - Anycubic Kobra 2 (1 part).3mf and the rest beside it.');
    assert.equal(d.$('btnPartPrinters').textContent, 'Save one file per printer');
});

test('the section: never rebuilt while a printer box is in use; rebuilt once it is left', async () => {
    let n = 0;
    const d = driveSection({ overview: () => (++n === 1 ? PARTS(3) : PARTS(2)) });
    d.changeModel('state #1');
    await settle();
    const box = { tagName: 'SELECT', parent: d.$('partPrintersList') };
    d.page.document.activeElement = box;
    d.changeModel('state #2');
    await settle();
    assert.equal((d.$('partPrintersList').innerHTML.match(/<select/g) || []).length, 3, 'held while the box is open');
    d.page.document.activeElement = null;
    d.$('partPrintersList').fire('focusout');
    await settle();
    assert.equal((d.$('partPrintersList').innerHTML.match(/<select/g) || []).length, 2, 'the new parts once it is left');
});

test('the section: cancelling the Save dialog says nothing; an error is shown where the button is', async () => {
    const cancel = driveSection({ save: () => ({ success: false, canceled: true }) });
    cancel.changeModel('state #1');
    await settle();
    cancel.$('btnPartPrinters').fire('click');
    await settle();
    assert.deepEqual(cancel.statuses.at(-1), ['', 'ok']);
    assert.equal(cancel.$('partPrintersResult').classList.contains('hidden'), true);
    assert.equal(cancel.$('partPrintersError').classList.contains('hidden'), true);

    const why = 'The model\'s parts have changed since the printers were chosen. Choose a printer for each part again, then save.';
    const fail = driveSection({ save: () => ({ success: false, error: why }) });
    fail.changeModel('state #1');
    await settle();
    fail.$('btnPartPrinters').fire('click');
    await settle();
    assert.equal(fail.$('partPrintersError').textContent, why);
    assert.equal(fail.$('partPrintersError').classList.contains('hidden'), false);
    assert.deepEqual(fail.statuses.at(-1).slice(0, 2), [why, 'error']);
    assert.equal(fail.asked.length, 2, 'the parts are read again');
});

test('the section: Show marks the part on the model; a second press or Esc clears it', async () => {
    const d = driveSection();
    d.changeModel('state #1');
    await settle();
    const attrs = {};
    const classes = new Set();
    const button = { dataset: { show: '1' }, setAttribute: (k, v) => { attrs[k] = v; },
        classList: { add: c => classes.add(c), remove: c => classes.delete(c) } };
    const press = () => d.$('partPrintersList').fire('click', { target: { closest: () => button } });
    press();
    same(d.highlights, [{ points: [[0, 0, 0], [1, 1, 1]] }], 'its box corners');
    assert.equal(attrs['aria-pressed'], 'true');
    press();
    same(d.highlights.at(-1), null, 'a second press clears it');
    press();
    d.page.document.key('Escape');
    same(d.highlights.at(-1), null, 'Esc clears it');
    const count = d.highlights.length;
    d.page.document.key('Escape');
    assert.equal(d.highlights.length, count, 'Esc with nothing shown leaves other highlights alone');
});

test('the section: closing the model hides it', async () => {
    const d = driveSection();
    d.changeModel('state #1');
    await settle();
    d.state.hasModel = false;
    d.changeModel('');
    await settle();
    assert.equal(d.$('partPrintersFold').classList.contains('hidden'), true);
    assert.equal(d.$('partPrintersList').innerHTML, '');
});

const pick = (d, i, id) => {
    const box = { tagName: 'SELECT', dataset: { part: String(i) }, value: id, selectedOptions: [{ textContent: id }] };
    d.$('partPrintersList').fire('change', { target: { closest: () => box } });
};
const lastSent = d => d.sent.at(-1)[0];

test('the section: a choice follows the part, not its number; another list of parts starts afresh', async () => {
    let key = 'k1';
    const d = driveSection({ overview: () => ({ ...PARTS(3), key }) });
    d.changeModel('state #1');
    await settle();
    pick(d, 1, 'anycubic|photon p1');
    d.changeModel('state #2');                   // painted, say: the same parts
    await settle();
    d.$('btnPartPrinters').fire('click');
    await settle();
    same(lastSent(d), ['anycubic|kobra 2', 'anycubic|photon p1', 'anycubic|kobra 2'], 'the same key keeps it');

    key = 'k2';                                  // cut differently: still 3 parts, other parts
    d.changeModel('state #3');
    await settle();
    d.$('btnPartPrinters').fire('click');
    await settle();
    same(lastSent(d), ['anycubic|kobra 2', 'anycubic|kobra 2', 'anycubic|kobra 2']);
});

test('the section: choices are kept per tab, and forgotten once the tab is closed', async () => {
    const d = driveSection();
    d.changeModel('state #1');
    await settle();
    pick(d, 0, 'my|aa');
    // Another tab, the first still open: back again, the choice is there.
    d.state.tab = 't2'; d.state.tabs = ['t1', 't2'];
    d.changeModel('state #1');
    await settle();
    d.state.tab = 't1';
    d.changeModel('state #1');
    await settle();
    d.$('btnPartPrinters').fire('click');
    await settle();
    assert.equal(lastSent(d)[0], 'my|aa');
    // t1 closed while t2 is on screen: what was kept for it goes.
    d.state.tab = 't2'; d.state.tabs = ['t2'];
    d.changeModel('state #1');
    await settle();
    d.state.tab = 't1'; d.state.tabs = ['t1', 't2'];      // the same id again cannot bring it back
    d.changeModel('state #1');
    await settle();
    d.$('btnPartPrinters').fire('click');
    await settle();
    assert.equal(lastSent(d)[0], 'anycubic|kobra 2');
});

test('the section: a failed or empty reading of the parts takes the old list and Save away', async () => {
    let mode = 'ok';
    const d = driveSection({ overview: () => {
        if (mode === 'throw') throw new Error('bridge gone');
        return mode === 'empty' ? null : PARTS(3);
    } });
    for (const m of ['throw', 'empty']) {
        mode = 'ok';
        d.changeModel('state #1');
        await settle();
        assert.equal(d.$('partPrintersFold').classList.contains('hidden'), false);
        mode = m;
        d.changeModel('state #2');
        await settle();
        assert.equal(d.$('partPrintersFold').classList.contains('hidden'), true, m);
        assert.equal(d.$('partPrintersList').innerHTML, '', m);
        d.$('btnPartPrinters').fire('click');
        await settle();
        same(d.sent, [], `${m}: nothing saved for a list that is gone`);
    }
});

test('the section: with no printer in Print check each part says "Choose a printer…" and Save waits', async () => {
    const d = driveSection({ current: '' });
    d.changeModel('state #1');
    await settle();
    assert.match(d.$('partPrintersList').innerHTML, /<select data-part="0"[^>]*><option value="">Choose a printer…<\/option>/);
    assert.equal(d.$('partPrintersSummary').textContent,
        'Choose a printer for each part, or choose one in Print check for them all.');
    assert.equal(d.$('btnPartPrinters').disabled, true);
    assert.equal(d.$('partPrintersState').textContent, 'Choose a printer for every part.');
    for (const i of [0, 1, 2]) pick(d, i, 'my|aa');
    assert.equal(d.$('btnPartPrinters').disabled, false);
});

test('the section: each Show button says which part, and a new model state clears the part shown at once', async () => {
    const d = driveSection();
    d.changeModel('state #1');
    await settle();
    assert.match(d.$('partPrintersList').innerHTML, /data-show="1"[^>]*aria-label="Show part 2 on the model"/);
    const button = { dataset: { show: '0' }, setAttribute() {}, classList: { add() {}, remove() {} } };
    d.$('partPrintersList').fire('click', { target: { closest: () => button } });
    assert.ok(d.highlights.at(-1));
    d.changeModel('state #2');
    same(d.highlights.at(-1), null, 'before the parts are even read again');
});

test('the section: focus on a Show button holds the rebuild too', async () => {
    let n = 0;
    const d = driveSection({ overview: () => (++n === 1 ? PARTS(3) : PARTS(2)) });
    d.changeModel('state #1');
    await settle();
    d.page.document.activeElement = { tagName: 'BUTTON', parent: d.$('partPrintersList') };
    d.changeModel('state #2');
    await settle();
    assert.equal((d.$('partPrintersList').innerHTML.match(/<select/g) || []).length, 3, 'held');
    assert.equal(d.$('partPrintersSummary').textContent,
        '1 file: Anycubic Kobra 2 (2 parts). Choose another printer for a part to print it on a second machine.',
        'the line already speaks for the new parts');
    d.page.document.activeElement = null;
    d.$('partPrintersList').fire('focusout');
    await settle();
    assert.equal((d.$('partPrintersList').innerHTML.match(/<select/g) || []).length, 2);
});

test('the section: files that were already there and replaced are named in one line', async () => {
    const d = driveSection({ save: () => ({ ...SAVED, replaced: ['a.3mf', 'b<1>.stl'] }) });
    d.changeModel('state #1');
    await settle();
    d.$('btnPartPrinters').fire('click');
    await settle();
    assert.match(d.$('partPrintersResult').innerHTML, /<p class="hint pp-replaced">Replaced: a\.3mf, b&lt;1&gt;\.stl<\/p>/);
    const plain2 = driveSection();
    plain2.changeModel('state #1');
    await settle();
    plain2.$('btnPartPrinters').fire('click');
    await settle();
    assert.ok(!plain2.$('partPrintersResult').innerHTML.includes('Replaced'), 'nothing replaced, nothing said');
});
