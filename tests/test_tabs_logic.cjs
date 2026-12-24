/*
 * Model tabs (ui/js/tabs.js), the part without a page: which tab an answer belongs
 * to, the order of the tabs, which one is on screen after a close, the keyboard, when
 * closing asks first, and how the strip behaves when there are more tabs than room.
 * docs/design/MODEL_TABS.md §4.5 and §7.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const { t } = require('../ui/js/i18n.js');

const source = fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8');
const context = vm.createContext({ window: {}, document: { addEventListener() {} }, console, t, setTimeout, clearTimeout });
vm.runInContext(source, context);
const logic = context.window.meshwrightTabs.logic;

// Arrays made inside the vm have another Array prototype; compare them as plain JSON.
const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);

/* ---------------------------------------------------------------- the stale-result guard */
test('an answer for the tab on screen is drawn', () => {
    assert.equal(logic.route({ resultTab: 't1', startTab: 't1', activeTab: 't1' }), 'pass');
    assert.equal(logic.route({ resultTab: null, startTab: 't2', activeTab: 't2' }), 'pass');
});

test('a Repair started on A that finishes while B is shown never draws on B', () => {
    // The engine stamps the tab the call began on; the person has moved to t2 since.
    assert.equal(logic.route({ resultTab: 't1', startTab: 't1', activeTab: 't2' }), 'stale');
    // An answer that carries no tab (a failure, an export, a check) goes by where it started.
    assert.equal(logic.route({ resultTab: null, startTab: 't1', activeTab: 't2' }), 'stale');
    // Started on A, the person went to B and back to A: it is A's, and A is shown.
    assert.equal(logic.route({ resultTab: 't1', startTab: 't1', activeTab: 't1' }), 'pass');
    // The engine's stamp wins over where the page thought it was.
    assert.equal(logic.route({ resultTab: 't3', startTab: 't1', activeTab: 't1' }), 'stale');
});

test('a tab on screen that still waits for its model takes nothing piecemeal', () => {
    // It is fetched whole once the model is free; a lone answer would leave it half drawn.
    assert.equal(logic.route({ resultTab: 't2', startTab: 't2', activeTab: 't2', waitingTab: 't2' }), 'stale');
    assert.equal(logic.route({ resultTab: 't2', startTab: 't2', activeTab: 't2', waitingTab: 't9' }), 'pass');
});

test('with nothing open when asked, there is nothing to protect', () => {
    assert.equal(logic.route({ resultTab: null, startTab: null, activeTab: null }), 'pass');
    assert.equal(logic.route({}), 'pass');
});

test('calls not about the model on screen are left alone', () => {
    for (const name of ['tab_switch', 'tabs_list', 'tab_close', 'browse_places', 'batch_start', 'update_check',
        'resource_usage', 'workspace_memory', 'load_model_file', 'load_demo_model', 'recover_session',
        'select_file_dialog', 'open_url', 'list_printers', 'inspect_model_parts', 'mcp_setup',
        'preview_base64', 'preview_transport']) {
        assert.ok(logic.isGlobal(name), name);
    }
    for (const name of ['auto_fix_mesh', 'retopologize', 'unwrap_model_uvs', 'reduce_colours', 'brush_colours',
        'check_printability', 'fix_ring', 'export_model_file', 'undo', 'redo', 'apply_rotation',
        'set_preview_detail', 'get_texture_maps', 'move_pieces', 'pack_start', 'scale_info']) {
        assert.ok(!logic.isGlobal(name), name);
    }
});

test('the cost estimate stays with its model; forgetting a slicer match is about the printer', () => {
    assert.ok(!logic.isGlobal('estimate_cost'), 'an estimate is of the model on screen');
    assert.ok(!logic.isGlobal('calibrate_cost'));
    assert.ok(logic.isGlobal('reset_cost_calibration'));
    assert.ok(logic.QUIET.has('estimate_cost'), 'a late estimate for another tab is dropped quietly');
    assert.ok(!logic.QUIET.has('auto_fix_mesh'), 'a change that finished elsewhere is still announced');
    assert.equal(logic.DOING.calibrate_cost, 'Matching your slicer');
});

test('the mixing preview stays with its model, and a late one for another tab is dropped quietly', () => {
    assert.ok(!logic.isGlobal('mix_preview'), 'it is about the paint of the model on screen');
    assert.ok(logic.QUIET.has('mix_preview'), 'it changes nothing: no toast, the tab is not marked as changed');
    assert.equal(logic.DOING.mix_preview, undefined, 'never announced as finished work');
});

test('Fit your printer stays with its model: the plan is a quiet look, the cut and the lay-out are announced', () => {
    for (const name of ['fit_plan', 'cut_to_fit', 'lay_out']) {
        assert.ok(!logic.isGlobal(name), `${name}: about the model on screen when it was asked`);
    }
    assert.ok(logic.QUIET.has('fit_plan'), 'it changes nothing: a late plan for another tab is dropped quietly');
    assert.equal(logic.DOING.fit_plan, undefined, 'never announced as finished work');
    assert.ok(!logic.QUIET.has('cut_to_fit') && !logic.QUIET.has('lay_out'), 'a change that finished elsewhere is announced');
    assert.equal(logic.DOING.cut_to_fit, 'Cutting to fit the printer');
    assert.equal(logic.DOING.lay_out, 'Laying out the parts');
});

test('Make printable stays with its model; Stop reaches it on whichever tab it runs', () => {
    assert.ok(!logic.isGlobal('make_printable'), 'a run is about the model on screen when it was asked');
    assert.equal(logic.DOING.make_printable, 'Make printable', 'named in the "finished in another tab" toast');
    assert.ok(logic.isGlobal('cancel_make_printable'), 'Stop is never held back as an answer for another tab');
});

test('the model pack background and logo are app settings, not about the model on screen', () => {
    for (const name of ['pack_brand', 'set_pack_background', 'set_pack_logo', 'clear_pack_brand']) {
        assert.ok(logic.isGlobal(name), name);
        assert.ok(!logic.QUIET.has(name), `${name}: a change is never dropped quietly`);
        assert.equal(logic.DOING[name], undefined, `${name}: never announced as work finished in another tab`);
    }
    for (const name of ['pack_start', 'pack_picture', 'pack_frame', 'pack_finish']) {
        assert.ok(!logic.isGlobal(name), `${name}: a pack is made of the model on screen`);
    }
});

test('a printer\'s tools for Use CMYK are an app setting; the preview that uses them stays with its model', () => {
    for (const name of ['cmyk_tools', 'set_cmyk_tools']) {
        assert.ok(logic.isGlobal(name), `${name}: about the printer, not the model on screen`);
        assert.ok(!logic.QUIET.has(name), `${name}: a change is never dropped quietly`);
        assert.equal(logic.DOING[name], undefined, `${name}: never announced as work finished in another tab`);
    }
    assert.ok(!logic.isGlobal('mix_preview'), 'the recipes are still about the paint of the model on screen');
    assert.ok(logic.QUIET.has('mix_preview'));
});

test('a mixed 3MF is saved from its own tab\'s model; the calibration card belongs to no model', () => {
    assert.ok(!logic.isGlobal('export_full_colour'), 'the full-colour 3MF is of the model on screen when it was asked');
    assert.ok(!logic.QUIET.has('export_full_colour'), 'a save that finished elsewhere is announced, not dropped');
    assert.equal(logic.DOING.export_full_colour, 'Saving the full-colour 3MF', 'named in the "finished in another tab" toast');
    assert.ok(logic.isGlobal('mixing_card'), 'made from the tools alone, never held back for another tab');
    assert.ok(!logic.QUIET.has('mixing_card'));
    assert.equal(logic.DOING.mixing_card, undefined, 'never announced as work finished in another tab');
    for (const name of ['read_mixing_card', 'fit_mixing_calibration', 'mixing_calibration', 'forget_mixing_calibration']) {
        assert.ok(logic.isGlobal(name), `${name}: calibrating is about the printer, so no tab holds it back`);
        assert.ok(!logic.QUIET.has(name));
    }
});

test('a mixed 3MF saved while its tab was away is kept for its result box', () => {
    assert.ok(logic.keeps('export_full_colour', { success: true, state_id: 4, path: 'C:/x/frog-full.3mf', slicer_steps: ['a'] }));
    assert.ok(!logic.keeps('export_full_colour', { success: false, error: 'no' }), 'a failure is said in the toast');
    assert.ok(!logic.keeps('export_full_colour', { success: false, canceled: true }));
    assert.ok(logic.keeps('check_printability', { success: true, report: {} }));
    assert.ok(!logic.keeps('undo', { success: true, state_id: 5 }), 'a change is fetched with the tab, not kept');
    assert.ok(!logic.keeps('undo', null));
});

test('what a tab keeps of an answer it did not draw has no geometry in it', () => {
    const res = { success: true, tab_id: 't1', state_id: 4, preview: { vertices: 'AAAA' }, uv_layout: { lines: [1] },
        analysis: { score: 90 } };
    const kept = logic.strip(res);
    assert.equal(kept.preview, undefined);
    assert.equal(kept.uv_layout, undefined);
    const unfetched = logic.strip({ success: true, preview_url: 'http://127.0.0.1:5/preview/t1/1?t=x', preview_layout: { bytes: 4 } });
    assert.equal(unfetched.preview_url, undefined, 'nor a URL for it (binary transport)');
    assert.equal(unfetched.preview_layout, undefined);
    assert.equal(kept.state_id, 4);
    assert.equal(kept.analysis.score, 90);
    assert.ok(res.preview, 'the answer itself is not changed');
});

/* ---------------------------------------------------------------- order */
test('dragging a tab moves it and nothing else', () => {
    same(logic.reorder(['a', 'b', 'c', 'd'], 'a', 2), ['b', 'c', 'a', 'd']);
    same(logic.reorder(['a', 'b', 'c', 'd'], 'd', 0), ['d', 'a', 'b', 'c']);
    same(logic.reorder(['a', 'b', 'c'], 'b', 1), ['a', 'b', 'c']);
    same(logic.reorder(['a', 'b', 'c'], 'c', 99), ['a', 'b', 'c'], 'past the end is the end');
    same(logic.reorder(['a', 'b', 'c'], 'c', -4), ['c', 'a', 'b'], 'before the start is the start');
    same(logic.reorder(['a', 'b'], 'zz', 0), ['a', 'b'], 'a tab that is not there changes nothing');
});

test('where a dragged tab lands is decided by the other tabs\' middles', () => {
    const centres = [50, 150, 250];           // the other three tabs
    assert.equal(logic.dropIndex(centres, 10), 0);
    assert.equal(logic.dropIndex(centres, 149), 1);
    assert.equal(logic.dropIndex(centres, 151), 2);
    assert.equal(logic.dropIndex(centres, 400), 3);
    assert.equal(logic.dropIndex([], 400), 0);
    // Dropped at index 2 among the others = reorder(..., 2).
    same(logic.reorder(['a', 'b', 'c', 'd'], 'a', logic.dropIndex(centres, 200)), ['b', 'c', 'a', 'd']);
});

/* ---------------------------------------------------------------- closing */
test('closing the tab on screen shows the one to its right, else the one to its left', () => {
    assert.equal(logic.nextActive(['a', 'b', 'c'], 'b', 'b'), 'c');
    assert.equal(logic.nextActive(['a', 'b', 'c'], 'c', 'c'), 'b');
    assert.equal(logic.nextActive(['a', 'b', 'c'], 'a', 'a'), 'b');
    assert.equal(logic.nextActive(['a'], 'a', 'a'), null, 'the last tab: back to no model');
});

test('closing another tab leaves the one on screen where it is', () => {
    assert.equal(logic.nextActive(['a', 'b', 'c'], 'a', 'c'), 'c');
    assert.equal(logic.nextActive(['a', 'b', 'c'], 'c', 'a'), 'a');
    assert.equal(logic.nextActive(['a', 'b'], 'zz', 'a'), 'a');
});

test('the page and the engine agree on the tab shown after a close', () => {
    // engine/workspace.py close_tab: order[min(at, len(order) - 1)] after removal.
    const engine = (order, closing) => {
        const at = order.indexOf(closing);
        const rest = order.filter(x => x !== closing);
        return rest.length ? rest[Math.min(at, rest.length - 1)] : null;
    };
    const order = ['t1', 't2', 't3', 't4', 't5'];
    for (const closing of order) assert.equal(logic.nextActive(order, closing, closing), engine(order, closing), closing);
});

test('closing asks first only when the engine says the model has been changed', () => {
    assert.equal(logic.needsConfirm({ modified: false, state_id: 1 }), false, 'as opened: nothing to lose');
    assert.equal(logic.needsConfirm({ modified: true, state_id: 3 }), true);
    assert.equal(logic.needsConfirm({ modified: true, state_id: 1 }), true, 'undone back to the start, with a redo to lose');
    assert.equal(logic.needsConfirm(null), false, 'a tab still opening has nothing to lose');
    assert.equal(logic.needsConfirm({ state_id: null }), false);
});

test('a file opened in place of an untouched tab is not "changed" for its state number', () => {
    // Open a.stl (state #1), open b.stl: it replaces a.stl in the same tab at state #2.
    // The engine reads the history and says unchanged; no dot, and Ctrl+W asks nothing.
    assert.equal(logic.needsConfirm({ modified: false, state_id: 2 }), false);
    assert.equal(logic.needsConfirm({ modified: false, state_id: 17 }), false);
    assert.ok(logic.describe({ modified: false, state_id: 2 }).lines.includes('As it was opened'));
});

/* ---------------------------------------------------------------- keyboard */
const key = (k, extra = {}) => logic.shortcut({ key: k, ctrlKey: true, shiftKey: false, altKey: false, ...extra });

test('Ctrl+Tab and Ctrl+Shift+Tab step through the tabs, round the ends', () => {
    same(key('Tab'), { action: 'next' });
    same(key('Tab', { shiftKey: true }), { action: 'prev' });
    same(key('PageDown'), { action: 'next' });
    same(key('PageUp'), { action: 'prev' });
    assert.equal(logic.neighbour(['a', 'b', 'c'], 'c', 1), 'a');
    assert.equal(logic.neighbour(['a', 'b', 'c'], 'a', -1), 'c');
    assert.equal(logic.neighbour(['a', 'b', 'c'], 'b', 1), 'c');
    assert.equal(logic.neighbour(['a'], 'a', 1), 'a');
    assert.equal(logic.neighbour([], null, 1), null);
});

test('Ctrl+1 to Ctrl+8 pick that tab and Ctrl+9 the last, by key position', () => {
    same(key('1', { code: 'Digit1' }), { action: 'nth', n: 1 });
    same(key('&', { code: 'Digit1' }), { action: 'nth', n: 1 }, 'AZERTY: the 1 key types &');
    same(key('9', { code: 'Numpad9' }), { action: 'nth', n: 9 });
    same(key('4'), { action: 'nth', n: 4 }, 'no key code: the character');
    const order = ['a', 'b', 'c'];
    assert.equal(logic.byNumber(order, 2), 'b');
    assert.equal(logic.byNumber(order, 9), 'c');
    assert.equal(logic.byNumber(order, 5), null, 'no fifth tab: nothing happens');
    assert.equal(logic.byNumber([], 1), null);
});

test('Ctrl+W closes, Ctrl+N (and Ctrl+T) open a new tab', () => {
    same(key('w'), { action: 'close' });
    same(key('W'), { action: 'close' }, 'Caps Lock on');
    same(key('n'), { action: 'new' });
    same(key('t'), { action: 'new' });
});

test('the other shortcuts are not taken', () => {
    for (const k of ['z', 'y', 's', 'o', 'r', 'u', 'a', '`', '0']) assert.equal(key(k), null, `Ctrl+${k}`);
    assert.equal(key('s', { shiftKey: true }), null, 'Ctrl+Shift+S saves the report');
    assert.equal(key('z', { shiftKey: true }), null, 'Ctrl+Shift+Z is redo');
    assert.equal(logic.shortcut({ key: '1', code: 'Digit1' }), null, 'plain 1 is the Top view');
    assert.equal(logic.shortcut({ key: 'Tab' }), null, 'plain Tab moves the focus');
    assert.equal(key('w', { altKey: true }), null);
    same(key('w', { ctrlKey: false, metaKey: true }), { action: 'close' }, 'the Mac command key counts as Ctrl');
    assert.equal(logic.shortcut(null), null);
});

/* ---------------------------------------------------------------- many tabs */
test('tabs share the strip, down to a floor; below it the strip scrolls', () => {
    assert.equal(logic.tabWidth(1, 1000), 220, 'never wider than the ceiling');
    assert.equal(logic.tabWidth(5, 1000), 200);
    assert.equal(logic.tabWidth(20, 1000), 110, 'never narrower than the floor');
    assert.equal(logic.tabWidth(0, 1000), 220);
    assert.equal(logic.tabWidth(3, 0), 110);
});

test('the scroll arrows appear only when there is somewhere to scroll', () => {
    same(logic.overflow(0, 500, 500), { scrolls: false, left: false, right: false });
    same(logic.overflow(0, 900, 500), { scrolls: true, left: false, right: true });
    same(logic.overflow(200, 900, 500), { scrolls: true, left: true, right: true });
    same(logic.overflow(400, 900, 500), { scrolls: true, left: true, right: false });
    same(logic.overflow(0, 500.5, 500), { scrolls: false, left: false, right: false }, 'sub-pixel rounding is not overflow');
});

test('the tab on screen is scrolled into view, moving as little as possible', () => {
    assert.equal(logic.scrollFor(100, 280, 0, 500), 0, 'already in view');
    assert.equal(logic.scrollFor(700, 880, 0, 500, 24), 404, 'off to the right: just far enough');
    assert.equal(logic.scrollFor(50, 230, 300, 500, 24), 26, 'off to the left');
    assert.equal(logic.scrollFor(10, 190, 300, 500, 24), 0, 'never before the start');
});

/* ---------------------------------------------------------------- words */
test('a tab\'s card says what it holds, in words', () => {
    const hot = logic.describe({ faces: 1313280, status: 'hot', bytes: 230 * 1024 * 1024, modified: true, state_id: 4 });
    assert.ok(hot.lines.some(l => /1[,.\s ]?313[,.\s ]?280 triangles/.test(l)), hot.lines.join(' | '));
    assert.ok(hot.lines.includes('Uses about 230 MB of memory'), hot.lines.join(' | '));
    assert.ok(hot.lines.includes('Changed since it was opened'));
    assert.ok(logic.describe({ status: 'hot', bytes: 1000 }).lines.includes('Uses less than 1 MB of memory'));
    assert.ok(!logic.describe({ status: 'hot', bytes: 1000 }).lines.some(l => /About less|About under/.test(l)));
    const parked = logic.describe({ faces: 10, status: 'parked', bytes: 0, modified: false, state_id: 1 });
    assert.ok(parked.lines.some(l => /Put away on disk to save memory/.test(l)));
    assert.ok(parked.lines.includes('As it was opened'));
    const undone = logic.describe({ status: 'hot', modified: true, undone: true, state_id: 1 });
    assert.ok(undone.lines.includes('As it was opened, with changes to Redo'), undone.lines.join(' | '));
    assert.ok(logic.needsConfirm({ modified: true, undone: true }), 'closing still asks: Redo would be lost');
    assert.ok(logic.describe({ busy: true, status: 'hot' }).lines.includes('Working on it now'));
    same(logic.describe(null, true).lines, ['Opening…']);
});

test('a tab\'s card shows the file name, then its folder', () => {
    same(logic.pathParts('C:\\Users\\Ann\\Models\\big.stl'), { name: 'big.stl', folder: 'C:\\Users\\Ann\\Models' });
    same(logic.pathParts('D:/prints/ring.glb'), { name: 'ring.glb', folder: 'D:/prints' });
    same(logic.pathParts('demo'), { name: 'demo', folder: '' });
    same(logic.pathParts(null), { name: '', folder: '' });
});

test('a job\'s toast names the model it works on when that may not be the one on screen', () => {
    assert.equal(logic.jobTitle('Repairing mesh', 'big.stl', true), 'Repairing mesh in big.stl');
    assert.equal(logic.jobTitle('Decimating to 50,000 faces…', 'big.stl', true), 'Decimating to 50,000 faces in big.stl…');
    assert.equal(logic.jobTitle('Repairing mesh', 'big.stl', false), 'Repairing mesh', 'one model, on screen');
    assert.equal(logic.jobTitle('Exporting big.stl', 'big.stl', true), 'Exporting big.stl', 'already named');
    assert.equal(logic.jobTitle('', 'big.stl', true), '');
});

test('each model\'s operations get a toast of their own', () => {
    assert.equal(logic.progressKey({ operation: 'repair', tab_id: 't2' }), 'repair@t2');
    assert.equal(logic.progressKey({ operation: 'repair', tab_id: 't3' }), 'repair@t3');
    assert.equal(logic.progressKey({ operation: 'load' }), 'load', 'the page\'s own events keep the plain key');
    assert.equal(logic.progressKey({}), 'job');
});

test('a recovery offer brings back every model of the last run, in the order they were opened', () => {
    const sessions = [       // as SessionStore.find_recoverable lists them: newest name first
        { session: '20261207-101502-4242-t3' }, { session: '20261207-101500-4242-t2' },
        { session: '20261207-101455-4242' }, { session: '20261206-090000-1111' },
    ];
    const { now, older } = logic.sessionGroups(sessions);
    same(now.map(s => s.session), ['20261207-101455-4242', '20261207-101500-4242-t2', '20261207-101502-4242-t3']);
    same(older.map(s => s.session), ['20261206-090000-1111']);
    same(logic.sessionGroups([]), { now: [], older: [] });
    same(logic.sessionGroups([{ session: 'odd-name' }]).now.map(s => s.session), ['odd-name']);
});

test('sizes read as people say them', () => {
    assert.equal(logic.bytes(1000), 'less than 1 MB');
    assert.equal(logic.bytes(5 * 1024 * 1024), '5 MB');
    assert.equal(logic.bytes(2.5 * 1024 ** 3), '2.5 GB');
});

test('Full colour is of its own tab\'s model: the paint and the full-colour 3MF both', () => {
    for (const name of ['full_colour', 'export_full_colour']) {
        assert.ok(!logic.isGlobal(name), `${name}: about the model on screen when it was asked`);
        assert.ok(!logic.QUIET.has(name), `${name}: a change or a save that finished elsewhere is announced`);
    }
    assert.equal(logic.DOING.full_colour, 'Full colour', 'named in the "finished in another tab" toast');
    assert.equal(logic.DOING.export_full_colour, 'Saving the full-colour 3MF');
    assert.ok(logic.keeps('export_full_colour', { success: true, path: 'C:/x/frog-full.3mf', slicer_steps: ['a'] }),
        'its slicer steps wait for its tab');
    assert.ok(!logic.keeps('export_full_colour', { success: false, canceled: true }));
    assert.ok(!logic.keeps('full_colour', { success: true, state_id: 7 }), 'the paint is fetched with the tab, not kept');
});

/* ---------------------------------------------------------------- what one unit of each model is */
test('each tab has its own unit; one without starts with what the box says', () => {
    assert.equal(logic.unitOf('cm', 'mm'), 'cm');
    assert.equal(logic.unitOf('mm', 'cm'), 'mm', 'never the last tab\'s');
    assert.equal(logic.unitOf(undefined, 'in'), 'in');
    assert.equal(logic.unitOf('furlong', ''), 'mm');
});

test('wherever another tab comes on screen its unit is put back before anything is asked, and the cards told after', () => {
    const page = source.slice(source.indexOf('const views = new Map()'));
    const between = (from, to) => page.slice(page.indexOf(from), page.indexOf(to, page.indexOf(from)));
    for (const [from, to] of [['function switchTo(', 'async function resync('], ['async function resync(', '/* ---------- opening'],
        ['async function doClose(', '/* ---------- new / open']]) {
        const body = between(from, to);
        const shown = body.lastIndexOf('active = '), put = body.indexOf('putUnit(', shown), fetched = body.indexOf('fetchTab(', shown);
        assert.ok(shown > 0 && put > shown && put < fetched, from);
    }
    const fetchTab = between('async function fetchTab(', 'function switchTo(');
    assert.ok(fetchTab.indexOf('await present(') < fetchTab.indexOf('tellUnit()'));
    const adopt = between('function adopt(', '/* ---------- closing');
    assert.match(adopt, /if \(!res\.focused_existing\) v\.unit = logic\.unitOf\(unit, unitShown\(\)\);\s*putUnit\(id\);/);
    assert.equal(logic.unitOf('', 'cm'), 'cm', 'a file whose unit is not known takes what the box says');
    assert.match(page, /\$\('selUnit'\)\.addEventListener\('change', unitChosen\)/);
});

test('the unit box is the tabs\' to set: no card sets it or keeps it for another model', () => {
    const dir = path.join(__dirname, '../ui/js');
    for (const name of fs.readdirSync(dir).filter(f => f.endsWith('.js') && f !== 'tabs.js')) {
        assert.doesNotMatch(fs.readFileSync(path.join(dir, name), 'utf8'), /\$\('selUnit'\)\.value\s*=[^=]/, name);
    }
});

/* ---------------------------------------------------------------- units, kept; and closing */
test('a tab has its unit again after the page is loaded again, or the tabs come back numbered afresh', () => {
    const kept = logic.keepUnits([], [{ id: 't1', file: '/m/a.stl', unit: 'cm' }, { id: 't2', file: '/m/b.stl', unit: 'in' }]);
    const back = logic.readUnits(JSON.stringify(kept));
    assert.equal(logic.recallUnit(back, { id: 't1', file_path: '/m/a.stl' }), 'cm');
    assert.equal(logic.recallUnit(back, { id: 't1', file_path: '/m/b.stl' }), 'in', 'by its file when it has another number');
    assert.equal(logic.recallUnit(back, { id: 't1', file_path: '/m/new.stl' }), '', 'another file in that tab has nothing kept');
    assert.equal(logic.recallUnit(back, { id: 't9', name: 'Demo' }), '');
    const later = logic.keepUnits(back, [{ id: 't1', file: '/m/a.stl', unit: 'mm' }]);
    assert.equal(logic.recallUnit(later, { id: 't1', file_path: '/m/a.stl' }), 'mm', 'the last choice');
    assert.equal(later.length, 2, 'another window\'s tabs stay');
    assert.equal(JSON.stringify(logic.readUnits('{"x":1}')), '[]');
    assert.equal(JSON.stringify(logic.readUnits('[{"id":"t1","file":"a","unit":"miles"},null]')), '[]');
    assert.equal(JSON.stringify(logic.readUnits('not json')), '[]');
    const many = Array.from({ length: 80 }, (_, i) => ({ id: `t${i}`, file: `/${i}`, unit: 'cm' }));
    assert.equal(logic.keepUnits(many, []).length, 60);
});

test('the unit kept is put back before the model is asked for, kept when chosen, and a new file says when it is not millimetres', () => {
    const page = fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8');
    const part = (from, to) => page.slice(page.indexOf(from), page.indexOf(to, page.indexOf(from)));
    assert.match(part('async function refreshList(', 'function onEvent('), /unit: logic\.recallUnit\(units, info\) \|\| unitShown\(\)/);
    assert.match(part('const greet = ', 'greet();'), /active = res\.active;\s*putUnit\(active\);[\s\S]*fetchTab\(res\.active\)/);
    assert.match(part('function unitChosen(', '/* Kept with'), /saveUnits\(\);/);
    const adopt = part('function adopt(', '/* ---------- closing');
    assert.match(adopt, /if \(!res\.focused_existing && !unit\) sayUnit\(\);/);
    assert.match(adopt, /await refreshList\(\);\s*saveUnits\(\);/);
    assert.match(part('function sayUnit(', '/* ---------- what the strip'), /box\.value === 'mm'\) return;[\s\S]*t\('tabs\.unit_title', \{ unit: label\.trim\(\)\.toLowerCase\(\) \}\)/);
    assert.equal(t('tabs.unit_title', { unit: 'centimetres' }), 'Opened as centimetres, like the last model');
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    assert.match(html, />Model made in(?:<\/span>)?\s*<select id="selUnit">/, 'the box is called what the message calls it');
    assert.match(html, /<h2 data-i18n="card\.export\.title">Export file<\/h2>/);
    const app = fs.readFileSync(path.join(__dirname, '../ui/js/app.js'), 'utf8');
    const demo = app.slice(app.indexOf("$('btnDemo')"), app.indexOf("title: window.t('app.demo.title')"));
    assert.match(demo, /adopt\(res, \(\) => \{ showModel\(res\); \}, \{ unit: 'mm' \}\)/, 'the demo model is built in millimetres');
});

test('closing asks about cuts drawn and not made, and says how many', () => {
    assert.equal(logic.closeLoses({ modified: false }, 0).length, 0);
    assert.match(logic.closeLoses({ modified: false }, 1).join(), /^The cut you drew has not been made, and is lost\. To make it first, keep working/);
    assert.match(logic.closeLoses({ modified: false }, 3).join(), /^The 3 cuts you drew have not been made, and are lost\./);
    assert.equal(logic.closeLoses({ modified: true }, 2).length, 2, 'changes and cuts are both named');
    assert.match(logic.closeLoses({ modified: true, undone: true }).join(), /Redo could bring back/);
    const page = fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8');
    const close = page.slice(page.indexOf('function close('), page.indexOf('async function doClose('));
    assert.match(close, /logic\.closeLoses\(info, drawn && drawn\.unmade \? drawn\.unmade\(id, info\.state_id\) : 0\)/);
    const doClose = page.slice(page.indexOf('async function doClose('), page.indexOf('/* ---------- new / open'));
    assert.ok(doClose.indexOf('leave(id, { picture: false })') > 0 && doClose.indexOf('leave(id, { picture: false })') < doClose.indexOf('await a.tab_close(id)'),
        'the tab is left before the engine is asked to close it');
    assert.match(doClose, /if \(left && active === id\) await fetchTab\(id\);/, 'and shown again if it could not be closed');
    const app = fs.readFileSync(path.join(__dirname, '../ui/js/app.js'), 'utf8');
    assert.match(app, /target = keepingCuts\(target\);/, 'nor does another file take the place of a tab with cuts drawn on it');
    assert.match(app, /load_demo_model\(keepingCuts\('new'\)\)/);
});

/* ---------------------------------------------------------------- a window of its own */
test('a tab dragged well above or below the strip, or out of the window, is torn off', () => {
    const box = { top: 40, bottom: 71, left: 0, right: 1200 };
    const view = { w: 1380, h: 860 };
    assert.equal(logic.tornOff(box, 300, 60, view), false, 'along the strip: a reorder');
    assert.equal(logic.tornOff(box, 300, 130, view), false, 'just below: still a reorder');
    assert.equal(logic.tornOff(box, 300, 160, view), true, 'down into the view');
    assert.equal(logic.tornOff(box, 300, -5, view), true, 'above the window');
    assert.equal(logic.tornOff(box, 1400, 60, view), true, 'off the right edge');
    assert.equal(logic.tornOff(null, 300, 500, view), false);
});
