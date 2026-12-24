/*
 * Hollow (ui/js/hollow.js): what hollow_preview, hollow_model and add_drain_hole are
 * sent, how the card tells a hollow model (the engine's own rule), the words for the
 * saving and the holes, the click on the model turned into the engine's coordinates
 * (viewer.modelPointAt), and the card itself driven on a small stand-in page: the
 * saving shown and dropped when it no longer holds, Hollow refused while the model is
 * hollow, and Add a drain hole turning clicks into holes until it is pressed again or
 * Esc is.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const source = fs.readFileSync(path.join(__dirname, '../ui/js/hollow.js'), 'utf8');
// Cost and time's logic words the ml and the money, as on the page.
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/cost.js'), 'utf8'), context);
vm.runInContext(source, context);
const { logic } = context.window.meshwrightHollow;
const costLogic = context.window.meshwrightCost.logic;
const plain = v => JSON.parse(JSON.stringify(v));   // out of the vm context, so arrays compare as arrays
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

// What engine/hollow_service.py sends for a figure at a 2 mm wall.
const PREVIEW = {
    solid_ml: 195.0, hollow_ml: 55.3, saved_ml: 139.7, saved_share: 0.716, saved_cost: null,
    wall_mm: 2, thinnest_mm: 1.984, mean_mm: 2.001, cavities: 1, holes: 2, cups: 0, cup_warning: '',
    note: '', voxel_mm: 0.5, relevelled: false, seconds: 8.3,
};
const CUP = 'The model is hollow underneath, open towards the build plate, in one place (the biggest 3.1 ml). On a resin '
    + 'printer that pulls like a suction cup each time a layer peels and can tear the print off. Stand it another way '
    + 'up (Stand for printing), or add a drain hole into that hollow to let the air in.';
const THIN = 'The model is nowhere thicker than two 2 mm walls, so there is nothing to hollow. Try a thinner wall, or '
    + 'print it solid.';

/* ---------------------------------------------------------------- what is sent */
test('the usual: a 2 mm wall, 3 mm holes, two per hollow, no plugs, no price', () => {
    same(logic.previewArgs({}), { ok: true, args: [2, 'mm', 0, 2] });
    same(logic.hollowArgs({}), { ok: true, args: [2, 3, 2, false, 'mm', 0] });
});

test('every box goes in its place, in the order the bridge takes them', () => {
    same(logic.previewArgs({ wall: '1,5', unit: 'cm', price: '35', holes: 1 }).args, [1.5, 'cm', 35, 1]);
    same(logic.hollowArgs({ wall: '2.5', drain: '4', holes: '1', plugs: true, unit: 'in', price: '42,50' }).args,
        [2.5, 4, 1, true, 'in', 42.5]);
    same(logic.hollowArgs({ unit: 'furlong', holes: 7, price: 'free' }).args, [2, 3, 2, false, 'mm', 0],
        'anything not offered falls back to what is');
});

test('wall 1 to 10 mm and drain holes 1.5 to 10 mm, refused in words outside', () => {
    same(logic.size('', 'wall'), { ok: true, value: 2, error: '' });
    same(logic.size('', 'drain'), { ok: true, value: 3, error: '' });
    assert.equal(logic.size('0.5', 'wall').error, 'Choose a wall from 1 to 10 mm.');
    assert.equal(logic.size('1', 'drain').error, 'Choose a drain hole size from 1.5 to 10 mm.');
    assert.match(logic.size('thick', 'wall').error, /^Type a wall in millimetres, from 1 to 10\.$/);
    const bad = logic.hollowArgs({ drain: '12' });
    assert.equal(bad.ok, false);
    assert.match(bad.error, /drain hole size from 1\.5 to 10 mm/);
    assert.equal(logic.previewArgs({ wall: '11' }).ok, false);
    // A box left is brought inside the range, not refused.
    assert.equal(logic.clampSize('0.2', 'wall'), 1);
    assert.equal(logic.clampSize('25', 'drain'), 10);
    assert.equal(logic.clampSize('2.26', 'wall'), 2.3);
    assert.equal(logic.clampSize('x', 'wall'), null);
});

test('a click: the point and the outward normal as they are, the normal made length 1', () => {
    const v = logic.drainArgs({ point: [10, -4, 22.5], normal: [0, 0, 2] }, { drain: '4', plug: true, unit: 'cm' });
    same(v, { ok: true, args: [10, -4, 22.5, 0, 0, 1, 4, true, 'cm'] });
    same(logic.drainArgs({ point: [1, 2, 3], normal: [3, 4, 0] }).args, [1, 2, 3, 0.6, 0.8, 0, 3, false, 'mm']);
    for (const missed of [null, {}, { point: [1, 2], normal: [0, 0, 1] }, { point: [1, 2, 3], normal: [0, 0, 0] },
        { point: [1, NaN, 3], normal: [0, 0, 1] }]) {
        assert.equal(logic.drainArgs(missed).ok, false);
        assert.match(logic.drainArgs(missed).error, /^That click missed the model\. Click on the model itself/);
    }
    assert.match(logic.drainArgs({ point: [0, 0, 0], normal: [1, 0, 0] }, { drain: '20' }).error, /from 1\.5 to 10 mm/);
});

/* ---------------------------------------------------------------- is it hollow */
test('the step on screen says it when it can: hollowed or drilled yes, a file opened no', () => {
    assert.equal(logic.hollowFromOperation('hollow'), true);
    assert.equal(logic.hollowFromOperation('add_drain'), true);
    for (const op of ['load', 'revert', 'recover']) assert.equal(logic.hollowFromOperation(op), false, op);
    for (const op of ['paint', 'rotate', 'add_plinth', '', undefined]) assert.equal(logic.hollowFromOperation(op), null, String(op));
});

test('otherwise the list of steps decides, as the engine does', () => {
    const steps = (...ops) => ops.map((operation, i) => ({ id: i + 1, operation }));
    assert.equal(logic.hollowFromStates(steps('load', 'auto_fix', 'hollow', 'paint', 'add_drain', 'rotate')), true);
    assert.equal(logic.hollowFromStates(steps('load', 'hollow', 'revert', 'paint')), false, 'reverted since');
    assert.equal(logic.hollowFromStates(steps('load', 'paint')), false);
    assert.equal(logic.hollowFromStates(steps('recover', 'hollow')), true);
    assert.equal(logic.hollowFromStates([]), false);
    assert.equal(logic.hollowFromStates(null), null, 'no answer: it cannot say');
    // The engine's rule, word for word.
    const engine = fs.readFileSync(path.join(__dirname, '../engine/hollow_service.py'), 'utf8');
    assert.match(engine, /if state\.operation in \("load", "revert", "recover"\):\s+return False\s+if state\.operation == "hollow":/);
    assert.match(engine, /_commit_drilled\(st, out, "hollow"/);
    assert.match(engine, /_commit_drilled\(st, out, "add_drain"/);
});

/* ---------------------------------------------------------------- what a saving is about */
test('a saving shown holds only for the model, wall, unit, holes and price it was worked out for', () => {
    const base = { model: 't1#state 3', wall: '2', unit: 'mm', holes: 2, price: 0 };
    const key = logic.previewKey(base);
    assert.equal(logic.previewKey({ ...base, wall: '2.0' }), key, 'the same wall typed another way');
    assert.equal(logic.previewKey({ ...base, wall: '' }), key, 'empty is the usual 2 mm');
    for (const change of [{ model: 't1#state 4' }, { wall: '2.5' }, { unit: 'cm' }, { holes: 1 }, { price: '30' }, { wall: 'x' }]) {
        assert.notEqual(logic.previewKey({ ...base, ...change }), key, JSON.stringify(change));
    }
});

/* ---------------------------------------------------------------- the words */
test('the saving: resin before and after, how much it saves, the thinnest wall, the hollows and holes', () => {
    const said = logic.summary(PREVIEW);
    same(said.lines, [
        'Uses 55 ml instead of 195 ml, before supports: saves 140 ml (72%).',
        'Thinnest wall: 1.98 mm.',
        '1 hollow inside, with 2 drain holes.',
    ]);
    assert.equal(said.warning, '');
    assert.equal(said.nothing, '');
    assert.equal(said.status, 'Hollowing would save 140 ml of resin');
});

test('with a resin price in Cost and time: what the saving is worth, beside the price it is worked from', () => {
    const said = logic.summary({ ...PREVIEW, saved_cost: 4.89 }, { symbol: '£', price: 35 });
    assert.equal(said.lines[0], 'Uses 55 ml instead of 195 ml, before supports: saves 140 ml (72%), about £4.89 of resin at £35.00 a litre.');
    assert.equal(logic.summary({ ...PREVIEW, saved_cost: 4.89 }, { symbol: '₽', price: 3500 }).lines[0].slice(-36),
        'about 4.89 ₽ of resin at 3,500 ₽ a litre.'.slice(-36));
    assert.doesNotMatch(logic.summary(PREVIEW, { symbol: '£', price: 35 }).lines[0], /£/, 'no price sent back, no money');
});

test('parts hidden inside the model are said to be taken out', () => {
    assert.equal(logic.summary({ ...PREVIEW, buried: 1 }).lines[3],
        '1 part hidden inside the model is taken out: in the hollow it would be loose.');
    assert.equal(logic.summary({ ...PREVIEW, buried: 2 }, { done: true }).lines[3],
        '2 parts hidden inside the model were taken out: in the hollow they would be loose.');
    assert.equal(logic.summary(PREVIEW).lines.length, 3);
});

test('a thinnest wall under the one asked for is said beside it', () => {
    assert.equal(logic.summary({ ...PREVIEW, thinnest_mm: 1.9 }).lines[1], 'Thinnest wall: 1.9 mm (you asked for 2 mm).');
    assert.equal(logic.summary({ ...PREVIEW, thinnest_mm: 1.97 }).lines[1], 'Thinnest wall: 1.97 mm.');
});

test('several hollows, one hole each; and the engine\'s warning about a hollow open underneath', () => {
    const said = logic.summary({ ...PREVIEW, cavities: 3, holes: 3, cups: 1, cup_warning: CUP });
    assert.equal(said.lines[2], '3 hollows inside, with 3 drain holes.');
    assert.equal(said.warning, CUP);
    assert.equal(logic.errorAction(said.warning), 'stand', 'it points at Stand for printing');
});

test('nothing to hollow: the engine\'s own note, and Hollow says why it cannot', () => {
    const said = logic.summary({ ...PREVIEW, cavities: 0, holes: 0, saved_ml: 0, note: THIN });
    same(said.lines, [THIN]);
    assert.equal(said.nothing, THIN);
    same(logic.hollowButton({ nothing: THIN }), { label: 'Hollow', title: THIN, disabled: true });
    assert.match(logic.summary({ cavities: 0 }).nothing, /nothing to hollow/, 'no note: still words');
});

test('after hollowing: what it uses now, that Undo puts it back, the holes made and the plugs', () => {
    const done = { ...PREVIEW, holes: 2, drain_mm: 3, plugs: 2 };
    const said = logic.summary(done, { done: true });
    same(said.lines, [
        'Hollowed. It now uses 55 ml instead of 195 ml, before supports: saves 140 ml (72%). Undo puts it back solid.',
        'Thinnest wall: 1.98 mm.',
        '1 hollow inside, drained by 2 holes 3 mm across. 2 plugs stand beside the model, to glue in after curing.',
    ]);
    assert.equal(said.status, 'Hollowed: saves 140 ml of resin');
    assert.equal(logic.summary({ ...done, holes: 1, plugs: 1 }, { done: true }).lines[2],
        '1 hollow inside, drained by 1 hole 3 mm across. 1 plug stands beside the model, to glue in after curing.');
    assert.equal(logic.summary({ ...done, plugs: 0 }, { done: true }).lines[2], '1 hollow inside, drained by 2 holes 3 mm across.');
});

test('a drain hole made: its size, the wall it goes through, and its plug', () => {
    same(logic.drainSummary({ drain_mm: 3, depth_mm: 2.13, plug: false }).lines,
        ['Drain hole made, 3 mm across, through a 2.13 mm wall. Undo takes it back.']);
    same(logic.drainSummary({ drain_mm: 4.5, depth_mm: 0, plug: true }).lines,
        ['Drain hole made, 4.5 mm across. Undo takes it back.', 'Its plug stands beside the model, to glue in after curing.']);
});

test('a filament printer is told hollowing is for resin, but nothing is taken away', () => {
    assert.match(logic.printerNote('fdm'), /^Your printer in Print check prints with filament\. Hollowing is for resin printers/);
    assert.match(logic.printerNote('FDM'), /sparse infill/);
    assert.equal(logic.printerNote('resin'), '');
    assert.equal(logic.printerNote(''), '', 'no printer chosen: nothing to say');
});

test('the line above the buttons, and the buttons, say what to do', () => {
    assert.equal(logic.stateLine({}).text, 'Open a model to hollow it.');
    assert.equal(logic.stateLine({ hasModel: true, bridge: false }).warn, true);
    assert.match(logic.stateLine({ hasModel: true, bridge: false }).text, /run install\.bat again/);
    assert.equal(logic.stateLine({ hasModel: true }).text, '');
    assert.match(logic.stateLine({ hasModel: true, hollow: true }).text, /^The model is hollow\. To change the wall, Undo/);
    assert.match(logic.stateLine({ hasModel: true, hollow: true, picking: true }).text,
        /^Click on the model where you want the hole\..*Press Esc or Done adding holes/);
    const hollow = logic.hollowButton({ hollow: true });
    assert.equal(hollow.disabled, true);
    assert.match(hollow.title, /hollow already\. To change the wall, Undo/);
    same(logic.hollowButton({ busy: 'hollow' }).label, 'Hollowing…');
    assert.equal(logic.hollowButton({ busy: 'preview' }).disabled, true, 'one thing at a time');
    assert.equal(logic.hollowButton({}).disabled, false);
    assert.equal(logic.previewLabel('preview'), 'Working it out…');
    assert.equal(logic.drainLabel({}), 'Add a drain hole');
    assert.equal(logic.drainLabel({ picking: true }), 'Done adding holes');
    assert.equal(logic.drainLabel({ picking: true, busy: 'drain' }), 'Drilling the hole…');
});

test('a refusal that names another card points there', () => {
    assert.equal(logic.errorAction('This model is not a closed solid, so it has no inside to hollow. Press Repair first, then hollow it.'), 'repair');
    assert.equal(logic.errorAction(CUP), 'stand');
    assert.equal(logic.errorAction('There is no hollow behind that spot.'), '');
    assert.equal(logic.errorText({ success: false, error: 'No.' }, 'fallback'), 'No.');
    assert.equal(logic.errorText(null, 'fallback'), 'fallback');
});

test('what is remembered: the wall, the holes and the plugs, made safe', () => {
    same(logic.cleanPrefs(null), { wall: 2, drain: 3, holes: 2, plugs: false });
    same(logic.cleanPrefs({ wall: 3.5, drain: 5, holes: 1, plugs: true }), { wall: 3.5, drain: 5, holes: 1, plugs: true });
    same(logic.cleanPrefs({ wall: 50, drain: 'big', holes: 9, plugs: 'yes' }), { wall: 2, drain: 3, holes: 2, plugs: false });
});

test('the words are Cost and time\'s: ml and money the same as on that card', () => {
    assert.equal(logic.ml(139.7), costLogic.ml(139.7));
    assert.equal(logic.ml(4.25), '4.3 ml');
    assert.equal(logic.ml(1250), '1,250 ml');
    assert.equal(logic.money(4.89, '£'), costLogic.money(4.89, '£'));
});

/* ---------------------------------------------------------------- the page */
test('every element the card uses is on the page, in Fix & shape right after Plinth', () => {
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    const ids = new Set([...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1]));
    for (const id of ids) assert.match(html, new RegExp(`id="${id}"`), `#${id}`);
    assert.match(html, /<details id="hollowFold" data-fold="hollow">/, 'shut until wanted, then remembered');
    assert.match(html, /<h2><span data-i18n="card\.hollow\.title">Hollow<\/span> <span class="card-sub"/);
    for (const n of logic.HOLES) assert.match(html, new RegExp(`data-holes="${n}"`));
    assert.match(html, /id="hollowWall" min="1" max="10" step="0.5" value="2"/);
    assert.match(html, /id="hollowDrain" min="1.5" max="10" step="0.5" value="3"/);
    assert.match(html, /Add plugs beside the model to glue in after curing/);
    const plinth = html.indexOf('id="cardPlinth"');
    const hollow = html.indexOf('id="cardHollow"');
    const scale = html.indexOf('id="cardScale"');
    const surface = html.indexOf('Surface &amp; colour');
    assert.ok(plinth > 0 && plinth < hollow && hollow < scale && scale < surface, 'right after Plinth, in Fix & shape');
    const plinthScript = html.indexOf('<script src="js/plinth.js"></script>');
    const hollowScript = html.indexOf('<script src="js/hollow.js"></script>');
    assert.ok(plinthScript > 0 && hollowScript > plinthScript, 'hollow.js after plinth.js');
    // Make printable offers the step, unticked.
    assert.match(html, /<input type="checkbox" id="flowStep_hollow"><span[^>]*>/);
});

test('the app tells the card about every model: shown, closed and turned', () => {
    const app = fs.readFileSync(path.join(__dirname, '../ui/js/app.js'), 'utf8');
    assert.equal((app.match(/window\.meshwrightHollow\.refresh\(res\)/g) || []).length, 2);
    assert.equal((app.match(/window\.meshwrightHollow\.refresh\(null\)/g) || []).length, 1);
    const plinth = app.indexOf('window.meshwrightPlinth.refresh(res);');
    const hollow = app.indexOf('window.meshwrightHollow.refresh(res);');
    assert.ok(plinth > 0 && hollow > plinth);
    const runner = fs.readFileSync(path.join(__dirname, '../scripts/test.js'), 'utf8');
    assert.match(runner, /readdirSync\(.*'tests'\).*endsWith\('\.cjs'\)/, 'npm test runs every file like this one');
});

test('the saving is a quiet look; hollowing and a hole are announced when they finish in another tab', () => {
    const tabsContext = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} }, console, setTimeout, clearTimeout });
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8'), tabsContext);
    const tabs = tabsContext.window.meshwrightTabs.logic;
    assert.ok(tabs.QUIET.has('hollow_preview'), 'it changes nothing: a late answer for another tab is dropped quietly');
    assert.equal(tabs.DOING.hollow_preview, undefined, 'never announced as finished work');
    for (const name of ['hollow_model', 'add_drain_hole']) {
        assert.ok(!tabs.QUIET.has(name), `${name}: a change the person asked for`);
        assert.ok(!tabs.isGlobal(name), `${name}: about the model on screen`);
    }
    assert.equal(tabs.DOING.hollow_model, 'Hollowing the model');
    assert.equal(tabs.DOING.add_drain_hole, 'Drilling the drain hole');
});

/* ---------------------------------------------------------------- the click, in the engine's terms */
const shipped = { window: { t: i18n.t, meshwrightI18n: i18n } };
shipped.self = shipped.window;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../ui/vendor/three.bundle.min.js'), 'utf8'), shipped);
const THREE = shipped.window.THREE;
const viewerContext = vm.createContext({ THREE, console: { warn() {} }, window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} } });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8') + '\nglobalThis.Viewer = ModelViewer;', viewerContext);
const Viewer = viewerContext.Viewer;

/* A viewer holding one square in the engine's plane x = 5 (Z up), facing +x, drawn the
   way loadGeometry draws it: turned Y-up and moved by modelOffset. */
function squareViewer() {
    const viewer = Object.create(Viewer.prototype);
    viewer.renderer = { domElement: { getBoundingClientRect: () => ({ left: 0, top: 0, width: 400, height: 400 }), style: {} } };
    viewer.modelOffset = new THREE.Vector3(-3, 7, 2);
    const engine = [[5, -2, 10], [5, 2, 10], [5, 2, 14], [5, -2, 14]];   // counter-clockwise seen from +x
    const at = engine.map(p => viewer.toViewer(p));
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(at.flatMap(v => [v.x, v.y, v.z]), 3));
    geometry.setIndex([0, 1, 2, 0, 2, 3]);
    viewer.mesh = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
    viewer.camera = new THREE.PerspectiveCamera(40, 1, 0.1, 500);
    const centre = viewer.toViewer([5, 0, 12]);
    viewer.camera.position.copy(centre).add(new THREE.Vector3(30, 0, 0));   // engine +x is viewer +x
    viewer.camera.lookAt(centre);
    return { viewer, centre };
}

const close = (a, b, msg) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-4, `${msg}: ${a} vs ${b}`));

test('a click on the model comes back in the engine\'s coordinates, with the outward normal', () => {
    const { viewer } = squareViewer();
    const pick = viewer.modelPointAt(200, 200);
    close(pick.point, [5, 0, 12], 'the middle of the square, Z up');
    close(pick.normal, [1, 0, 0], 'facing out, towards the viewer');
    assert.equal(viewer.modelPointAt(2, 2), null, 'a click beside the model');
    // Through the logic, it is what add_drain_hole takes.
    same(logic.drainArgs(pick).args.slice(3, 6).map(c => Math.round(c * 1e6) / 1e6), [1, 0, 0]);
});

test('the click is the same spot on the model when the view has turned it (an unsaved gizmo turn)', () => {
    const { viewer, centre } = squareViewer();
    const group = new THREE.Group();
    group.add(viewer.mesh);
    group.rotation.y = Math.PI / 2;                 // the model turned a quarter on screen
    group.updateMatrixWorld(true);
    const world = centre.clone().applyMatrix4(viewer.mesh.matrixWorld);
    const out = new THREE.Vector3(1, 0, 0).applyQuaternion(group.quaternion);
    viewer.camera.position.copy(world).addScaledVector(out, 30);
    viewer.camera.lookAt(world);
    const pick = viewer.modelPointAt(200, 200);
    close(pick.point, [5, 0, 12], 'still the middle of the square in the model');
    close(pick.normal, [1, 0, 0], 'still facing +x in the model');
});

test('while a point is wanted, a click hands it over and picks no piece; drags still turn the view', () => {
    const viewer = Object.create(Viewer.prototype);
    const handlers = {};
    viewer.renderer = { domElement: { addEventListener: (type, fn) => { handlers[type] = fn; }, style: {} } };
    viewer.requestRender = () => {};
    viewer.mesh = {};
    viewer.shellFaceCounts = [1];
    viewer.pieceAt = () => 0;
    viewer.modelPointAt = (x, y) => ({ point: [x, y, 0], normal: [0, 0, 1] });
    const picks = [], points = [];
    viewer.onPiecePick = (...args) => picks.push(args);
    viewer.initPiecePicking();
    const send = (type, extra = {}) => handlers[type]({ pointerId: 1, button: 0, clientX: 20, clientY: 30, ...extra });
    viewer.setPointPicker(p => points.push(p));
    assert.equal(viewer.renderer.domElement.style.cursor, 'crosshair');
    send('pointerdown'); send('pointerup');
    same(points, [{ point: [20, 30, 0], normal: [0, 0, 1] }]);
    assert.equal(picks.length, 0, 'no piece picked');
    send('pointerdown'); send('pointermove', { clientX: 60 }); send('pointerup', { clientX: 60 });
    assert.equal(points.length, 1, 'a drag turns the view, it makes no hole');
    viewer.brush = {};
    send('pointerdown'); send('pointerup');
    assert.equal(points.length, 1, 'the colour brush, when on, keeps its clicks');
    viewer.brush = null;
    viewer.setPointPicker(null);
    assert.equal(viewer.renderer.domElement.style.cursor, '');
    send('pointerdown'); send('pointerup');
    same(picks, [[0, undefined]], 'piece picking is back');
});

/* ---------------------------------------------------------------- the card, driven */
/* A stand-in page: just enough of the DOM for hollow.js, built from the ids it uses. */
function fakePage() {
    const nodes = new Map();
    const make = (tag, id) => {
        const listeners = {};
        const classes = new Set();
        const node = {
            tagName: tag.toUpperCase(), id, dataset: {}, style: {}, title: '', disabled: false, tabIndex: 0,
            checked: false, open: true, children: [], attrs: {}, _text: '', value: '',
            classList: {
                add: c => classes.add(c), remove: c => classes.delete(c), contains: c => classes.has(c),
                toggle: (c, on) => { const want = on === undefined ? !classes.has(c) : !!on; if (want) classes.add(c); else classes.delete(c); return want; },
            },
            get className() { return [...classes].join(' '); },
            set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach(c => classes.add(c)); },
            get textContent() { return node._text + node.children.map(c => c.textContent).join(''); },
            set textContent(v) { node._text = String(v); node.children = []; },
            addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
            fire(type, extra = {}) {
                const e = { type, target: extra.target || node, key: extra.key, preventDefault() {}, stopPropagation() {} };
                for (const fn of listeners[type] || []) fn(e);
            },
            setAttribute(k, v) { node.attrs[k] = String(v); },
            replaceChildren(...kids) { node.children = kids; node._text = ''; },
            appendChild(kid) { node.children.push(kid); return kid; },
            scrollIntoView() {}, focus() {},
            closest() { return node; },
            querySelector() { return null; },
        };
        return node;
    };
    const ids = [...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1]).concat(['stateBadge', 'selUnit']);
    for (const id of new Set(ids)) nodes.set(id, make(/^btn/.test(id) ? 'button' : 'div', id));
    nodes.get('hollowWall').value = '2';
    nodes.get('hollowDrain').value = '3';
    nodes.get('selUnit').value = 'mm';
    nodes.get('hollowFold').open = false;
    const holes = logic.HOLES.map(n => { const b = make('button', ''); b.dataset.holes = String(n); return b; });
    const listeners = {};
    const document = {
        getElementById: id => nodes.get(id) || null,
        createElement: tag => make(tag, ''),
        createTextNode: text => ({ textContent: String(text), children: [] }),
        body: make('body', ''),
        querySelectorAll: sel => (/^#hollowHoles button/.test(sel) ? holes : []),
        querySelector: sel => {
            const m = sel.match(/^#hollowHoles button\[data-holes="(\d)"\]/);
            return m ? holes.find(b => b.dataset.holes === m[1]) || null : null;
        },
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        fire(type, detail) {
            const e = { detail, key: detail && detail.key, preventDefault() {}, stopPropagation() {} };
            for (const fn of listeners[type] || []) fn(e);
        },
    };
    return { nodes, holes, document };
}

function driveCard({ answers = {}, states = null } = {}) {
    const page = fakePage();
    const sent = [];
    const state = { hasModel: false, printer: { technology: 'resin', id: 'elegoo|saturn 4 ultra' }, statuses: [], picker: null };
    const store = new Map();
    const call = name => async (...args) => {
        sent.push([name, ...args]);
        return answers[name] ? answers[name](args, sent.length) : { success: true };
    };
    const api = { hollow_preview: call('hollow_preview'), hollow_model: call('hollow_model'), add_drain_hole: call('add_drain_hole') };
    if (states) api.list_states = async () => { sent.push(['list_states']); return { success: true, states: states() }; };
    const window = {
        t: i18n.t, meshwrightI18n: i18n,
        pywebview: { api },
        meshwright: {
            get hasModel() { return state.hasModel; },
            setStatus: (text, kind) => state.statuses.push([text, kind]),
            showModel(res) {
                page.nodes.get('stateBadge').textContent = `state #${res.state_id}`;
                window.meshwrightHollow.refresh(res);
                return true;
            },
        },
        meshwrightTabs: { active: 't1' },
        meshwrightPrinter: { current: () => state.printer },
        meshwrightCost: { logic: costLogic },
        viewer: { setPointPicker: fn => { state.picker = fn; }, brushActive: () => false },
    };
    const ctx = vm.createContext({
        window, document: page.document, console, setTimeout, clearTimeout,
        localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) },
    });
    vm.runInContext(source, ctx);
    page.document.fire('DOMContentLoaded');
    const $ = id => page.nodes.get(id);
    const open = (operation, id) => {
        state.hasModel = true;
        $('stateBadge').textContent = `state #${id}`;
        window.meshwrightHollow.refresh({ success: true, operation, state_id: id });
    };
    return { page, $, sent, state, window, open, store };
}

const settle = () => new Promise(r => setImmediate(r));
const HOLLOWED = (args, n) => ({ success: true, operation: 'hollow', state_id: 10 + n,
    hollow: { ...PREVIEW, wall_mm: args[0], holes: 2, drain_mm: args[1], plugs: args[3] ? 2 : 0 } });

test('the card: nothing to do until a model is open, and it says so', () => {
    const { $ } = driveCard();
    for (const id of ['btnHollowPreview', 'btnHollow', 'btnHollowDrain', 'hollowWall', 'hollowDrain', 'hollowPlugs']) {
        assert.equal($(id).disabled, true, id);
    }
    assert.equal($('hollowState').textContent, 'Open a model to hollow it.');
});

test('the card: Work out saving sends the boxes and shows the saving, which goes when the wall changes', async () => {
    const { $, sent, open, store, state } = driveCard({ answers: { hollow_preview: () => ({ success: true, state_id: 1, hollow: { ...PREVIEW, saved_cost: 4.89 } }) } });
    store.set('meshwright.cost', JSON.stringify({ perLitre: '35', symbol: '£' }));
    open('load', 1);
    assert.equal($('btnHollow').disabled, false);
    assert.equal($('btnHollowDrain').disabled, true, 'no holes to add to a solid model');
    $('btnHollowPreview').fire('click');
    assert.equal($('btnHollowPreview').textContent, 'Working it out…');
    assert.equal($('btnHollow').disabled, true, 'one thing at a time');
    await settle();
    same(sent[0], ['hollow_preview', 2, 'mm', 35, 2]);
    assert.equal($('hollowResult').classList.contains('hidden'), false);
    assert.match($('hollowResult').textContent, /^Uses 55 ml instead of 195 ml, before supports: saves 140 ml \(72%\), about £4\.89 of resin at £35\.00 a litre\./);
    assert.match($('hollowResult').textContent, /Thinnest wall: 1\.98 mm\./);
    same(state.statuses.at(-1), ['Hollowing would save 140 ml of resin', 'ok']);
    // Another wall: the saving no longer holds.
    $('hollowWall').value = '3';
    $('hollowWall').fire('input');
    assert.equal($('hollowResult').classList.contains('hidden'), true);
    // Holes per hollow sent as chosen.
    $('hollowHoles').fire('click', { target: { closest: () => ({ dataset: { holes: '1' }, disabled: false }) } });
    $('btnHollowPreview').fire('click');
    await settle();
    same(sent[1], ['hollow_preview', 3, 'mm', 35, 1]);
    // Another unit in Export: gone again.
    $('selUnit').value = 'cm';
    $('selUnit').fire('change');
    assert.equal($('hollowResult').classList.contains('hidden'), true);
});

test('the card: nothing to hollow at this wall turns Hollow off, with the engine\'s note as the reason', async () => {
    const { $, open } = driveCard({ answers: { hollow_preview: () => ({ success: true, state_id: 1,
        hollow: { ...PREVIEW, cavities: 0, holes: 0, saved_ml: 0, note: THIN } }) } });
    open('load', 1);
    $('btnHollowPreview').fire('click');
    await settle();
    assert.equal($('hollowResult').textContent, THIN);
    assert.equal($('btnHollow').disabled, true);
    assert.equal($('btnHollow').title, THIN);
    $('hollowWall').value = '1';
    $('hollowWall').fire('input');
    assert.equal($('btnHollow').disabled, false, 'a thinner wall may leave room: worth trying');
});

test('the card: Hollow sends the boxes, says the saving, then refuses a second hollow and offers drain holes', async () => {
    const { $, sent, open, state } = driveCard({ answers: { hollow_model: HOLLOWED } });
    open('load', 1);
    $('hollowDrain').value = '4';
    $('hollowDrain').fire('change');
    $('hollowPlugs').checked = true;
    $('hollowPlugs').fire('change');
    $('btnHollow').fire('click');
    assert.equal($('btnHollow').textContent, 'Hollowing…');
    await settle();
    same(sent[0], ['hollow_model', 2, 4, 2, true, 'mm', 0]);
    assert.match($('hollowResult').textContent, /^Hollowed\. It now uses 55 ml instead of 195 ml.*Undo puts it back solid\./);
    assert.match($('hollowResult').textContent, /drained by 2 holes 4 mm across\. 2 plugs stand beside the model/);
    same(state.statuses.at(-1), ['Hollowed: saves 140 ml of resin', 'ok']);
    assert.equal($('btnHollow').disabled, true, 'hollow already');
    assert.match($('btnHollow').title, /Undo the hollowing and hollow it again/);
    assert.equal($('btnHollowPreview').disabled, true);
    assert.match($('hollowState').textContent, /^The model is hollow\./);
    assert.equal($('btnHollowDrain').disabled, false);
    // Undo back to the file as opened: solid again.
    open('load', 1);
    assert.equal($('btnHollow').disabled, false);
    assert.equal($('btnHollowDrain').disabled, true);
    assert.equal($('hollowResult').classList.contains('hidden'), true, 'what was said is about another state');
});

test('the card: a hollow cup is shown as something to check, with the way to Stand for printing', async () => {
    const { $, open, state } = driveCard({ answers: { hollow_model: (args, n) => {
        const res = HOLLOWED(args, n);
        res.hollow.cup_warning = CUP;
        return res;
    } } });
    open('load', 1);
    $('btnHollow').fire('click');
    await settle();
    const note = $('hollowResult').children.at(-1);
    assert.match(note.className, /print-doubt/);
    assert.match(note.textContent, /^Check this\. The model is hollow underneath.*Go to Stand for printing$/);
    same(state.statuses.at(-1), [CUP, 'rejected']);
});

test('the card: a refusal is said in the card, with the way to put it right', async () => {
    const { $, open } = driveCard({ answers: { hollow_model: () => ({ success: false,
        error: 'This model is not a closed solid, so it has no inside to hollow. Press Repair first, then hollow it.' }) } });
    open('load', 1);
    $('btnHollow').fire('click');
    await settle();
    assert.equal($('hollowError').classList.contains('hidden'), false);
    assert.match($('hollowError').textContent, /Press Repair first.*Go to Repair$/);
    assert.equal($('btnHollow').disabled, false, 'ready to try again');
    $('hollowWall').value = '0.2';
    $('btnHollow').fire('click');
    await settle();
    assert.match($('hollowError').textContent, /^Choose a wall from 1 to 10 mm\./, 'said before anything is sent');
});

test('the card: a step after hollowing is looked up in the list of steps, as the engine decides', async () => {
    let list = [{ operation: 'load' }, { operation: 'hollow' }, { operation: 'paint' }];
    const { $, sent, open } = driveCard({ states: () => list });
    open('paint', 3);
    await settle();
    assert.deepEqual(sent.at(-1), ['list_states']);
    assert.equal($('btnHollow').disabled, true, 'painted, but still hollow');
    assert.equal($('btnHollowDrain').disabled, false);
    list = [{ operation: 'load' }, { operation: 'paint' }];
    open('paint', 2);
    await settle();
    assert.equal($('btnHollow').disabled, false, 'undone back before the hollowing');
    assert.equal($('btnHollowDrain').disabled, true);
});

test('the card: Add a drain hole turns clicks into holes, one Undo step each, until pressed again or Esc', async () => {
    const answers = {
        hollow_model: HOLLOWED,
        add_drain_hole: (args, n) => (args[0] > 100
            ? { success: false, error: 'There is no hollow behind that spot. Click on the model where it is hollow inside (Hollow it first).' }
            : { success: true, operation: 'add_drain', state_id: 20 + n, drain: { drain_mm: args[6], depth_mm: 2.13, plug: args[7] } }),
    };
    const { $, sent, open, state } = driveCard({ answers });
    open('load', 1);
    $('btnHollow').fire('click');
    await settle();
    $('hollowFold').open = true;
    $('btnHollowDrain').fire('click');
    assert.equal(typeof state.picker, 'function', 'the viewer hands over the next click');
    assert.equal($('btnHollowDrain').textContent, 'Done adding holes');
    assert.equal($('btnHollowDrain').attrs['aria-pressed'], 'true');
    assert.match($('hollowState').textContent, /^Click on the model where you want the hole\./);

    await state.picker({ point: [10, 0, 5], normal: [0, 0, 2] });
    await settle();
    same(sent.at(-1), ['add_drain_hole', 10, 0, 5, 0, 0, 1, 3, false, 'mm']);
    assert.match($('hollowResult').textContent, /^Drain hole made, 3 mm across, through a 2\.13 mm wall\. Undo takes it back\./);
    assert.equal(typeof state.picker, 'function', 'still on for another hole');

    // A miss is said, and nothing is sent.
    const before = sent.length;
    await state.picker(null);
    assert.equal(sent.length, before);
    assert.match($('hollowError').textContent, /^That click missed the model/);

    // Refused where there is no hollow: said, still on.
    await state.picker({ point: [500, 0, 5], normal: [1, 0, 0] });
    await settle();
    assert.match($('hollowError').textContent, /^There is no hollow behind that spot/);
    assert.equal(typeof state.picker, 'function', 'still on: the next click may land on the hollow');

    // Plugs ticked: the hole's plug is asked for, in the drain size set.
    $('hollowPlugs').checked = true;
    $('hollowDrain').value = '5';
    await state.picker({ point: [1, 2, 3], normal: [-1, 0, 0] });
    await settle();
    same(sent.at(-1), ['add_drain_hole', 1, 2, 3, -1, 0, 0, 5, true, 'mm']);
    assert.match($('hollowResult').textContent, /Its plug stands beside the model/);
});

test('the card: Esc, a second press, the card shut, undoing the hollowing or closing the model each stop the clicks', async () => {
    const answers = { hollow_model: HOLLOWED };
    const { $, open, state, page, window } = driveCard({ answers });
    open('load', 1);
    $('btnHollow').fire('click');
    await settle();
    $('hollowFold').open = true;
    const on = () => { $('btnHollowDrain').fire('click'); assert.equal(typeof state.picker, 'function'); };

    on();
    page.document.fire('keydown', { key: 'Escape' });
    assert.equal(state.picker, null, 'Esc');
    assert.equal($('btnHollowDrain').textContent, 'Add a drain hole');
    same(state.statuses.at(-1), ['Finished adding drain holes', 'ok']);

    on();
    $('btnHollowDrain').fire('click');
    assert.equal(state.picker, null, 'a second press');

    on();
    $('hollowFold').open = false;
    $('hollowFold').fire('toggle');
    assert.equal(state.picker, null, 'the card shut');

    $('hollowFold').open = true;
    on();
    open('load', 1);
    assert.equal(state.picker, null, 'undone back to solid');

    open('hollow', 12);
    on();
    window.meshwrightTabs.active = 't2';
    open('hollow', 30);
    assert.equal(state.picker, null, 'another tab');

    on();
    state.hasModel = false;
    window.meshwrightHollow.refresh(null);
    assert.equal(state.picker, null, 'the model closed');
    assert.equal($('btnHollowDrain').disabled, true);
});

test('the card: a filament printer is told, and can still hollow', () => {
    const { $, open, state, page } = driveCard();
    state.printer = { technology: 'fdm', id: 'bambu lab|a1 mini' };
    open('load', 1);
    page.document.fire('meshwright:printer', state.printer);
    assert.equal($('hollowPrinterNote').classList.contains('hidden'), false);
    assert.match($('hollowPrinterNote').textContent, /Hollowing is for resin printers/);
    assert.equal($('btnHollow').disabled, false);
    state.printer = { technology: 'resin' };
    page.document.fire('meshwright:printer', state.printer);
    assert.equal($('hollowPrinterNote').classList.contains('hidden'), true);
});

test('the card: the wall, holes and plugs chosen are remembered, written back tidily', () => {
    const { $, store, open } = driveCard();
    open('load', 1);
    $('hollowWall').value = '2,26';
    $('hollowWall').fire('change');
    assert.equal($('hollowWall').value, '2.3');
    $('hollowPlugs').checked = true;
    $('hollowPlugs').fire('change');
    same(JSON.parse(store.get('meshwright.hollow')), { wall: 2.3, drain: 3, holes: 2, plugs: true });
});
