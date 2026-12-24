/*
 * Stand for printing (ui/js/stand.js and the overhang view in ui/js/viewer.js): what
 * overhang_map, orient_options and orient_for_print are sent, the words beside the
 * numbers, when the ways found go out of date, and how the overhang colours sit over
 * the paint, the pieces and the Printed view and come back after a reload, a turn and
 * another tab.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const source = fs.readFileSync(path.join(__dirname, '../ui/js/stand.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightStand;
const plain = v => JSON.parse(JSON.stringify(v));   // out of the vm context, so arrays compare as arrays
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

const MAP = {
    threshold_deg: 45, technology: 'fdm', printer: '', support_area_cm2: 12.4, overhang_area_cm2: 15.1,
    support_volume_cm3: 20.3, contact_area_cm2: 2.1, flat_area_cm2: 5.5, height_mm: 82.5, islands: 3,
    island_points: [[0, 0, 5], [10, 0, 6], [20, 0, 7]], overhang_faces: 1234,
};

/* ---------------------------------------------------------------- what is sent */
test('the printer\'s own limit: 45° for filament, 30° for resin, filament when unsure', () => {
    assert.equal(logic.threshold('fdm'), 45);
    assert.equal(logic.threshold('resin'), 30);
    assert.equal(logic.threshold('RESIN'), 30);
    assert.equal(logic.threshold(''), 45);
    assert.equal(logic.threshold(undefined), 45);
    assert.equal(logic.kind('resin'), 'resin');
    assert.equal(logic.kind('fdm'), 'filament');
});

test('the unit is Export\'s "Model made in", and anything else is millimetres', () => {
    assert.equal(logic.unit('cm'), 'cm');
    assert.equal(logic.unit('in'), 'in');
    assert.equal(logic.unit('m'), 'mm');
    assert.equal(logic.unit('toString'), 'mm', 'not a property of every object');
    assert.equal(logic.mmPerUnit('cm'), 10);
    assert.equal(logic.mmPerUnit('in'), 25.4);
    assert.equal(logic.mmPerUnit(undefined), 1);
});

test('overhang_map and orient_options are sent the printer, its own threshold and the unit', () => {
    same(logic.lookArgs({ printer: { id: 'bambu-x1c', technology: 'fdm' }, unit: 'cm' }), ['bambu-x1c', 0, 'cm', 0]);
    same(logic.lookArgs({ printer: null, unit: 'mm' }), ['', 0, 'mm', 0], 'no printer yet: the engine uses the last one');
    same(logic.lookArgs({}), ['', 0, 'mm', 0]);
    same(logic.lookArgs({ printer: { id: 7 }, unit: 'feet' }), ['7', 0, 'mm', 0]);
});

test('orient_for_print is sent the way chosen with the printer and unit the ways were found for', () => {
    same(logic.useArgs(2, { printerId: 'elegoo-saturn-4', unit: 'in' }), { ok: true, args: [2, 'elegoo-saturn-4', 0, 'in', 0, null] });
    same(logic.useArgs(1, null), { ok: true, args: [1, '', 0, 'mm', 0, null] });
    for (const bad of [0, 4, 1.5, 'two', null, undefined, NaN]) {
        const r = logic.useArgs(bad, { printerId: 'x', unit: 'mm' });
        assert.equal(r.ok, false, `way ${bad}`);
        assert.match(r.error, /three ways/);
    }
});

test('a look is about one model, printer and unit', () => {
    const a = logic.askKey('t1#state #4', 'bambu-x1c', 'mm');
    assert.equal(a, logic.askKey('t1#state #4', 'bambu-x1c', 'mm'));
    assert.notEqual(a, logic.askKey('t1#state #5', 'bambu-x1c', 'mm'), 'another state');
    assert.notEqual(a, logic.askKey('t1#state #4', 'prusa-mk4', 'mm'), 'another printer');
    assert.notEqual(a, logic.askKey('t1#state #4', 'bambu-x1c', 'cm'), 'another unit');
    assert.notEqual(a, logic.askKey('t2#state #4', 'bambu-x1c', 'mm'), 'another tab');
});

/* ---------------------------------------------------------------- staleness */
test('another tab, another file or no model clears what the card says', () => {
    const before = { tab: 't1', key: 't1#state #4' };
    assert.equal(logic.follow(before, { tab: 't2', key: 't2#state #1', hasModel: true }), 'clear');
    assert.equal(logic.follow(before, { tab: 't1', key: 't1#state #1', hasModel: true, operation: 'load' }), 'clear');
    assert.equal(logic.follow(before, { tab: 't1', key: 't1#state #1', hasModel: true, operation: 'recover_session' }), 'clear');
    assert.equal(logic.follow(before, { tab: '', key: '', hasModel: false }), 'clear');
    assert.equal(logic.follow({ tab: '', key: '' }, { tab: '', key: '#state #1', hasModel: true }), 'clear', 'nothing before');
});

test('Undo, Redo, an edit or a turn on the same model leaves the ways found, out of date', () => {
    const before = { tab: 't1', key: 't1#state #4' };
    for (const operation of ['undo', 'redo', 'rotate', 'auto_fix_mesh', undefined]) {
        assert.equal(logic.follow(before, { tab: 't1', key: 't1#state #5', hasModel: true, operation }), 'stale', String(operation));
    }
    assert.equal(logic.follow(before, { tab: 't1', key: 't1#state #4', hasModel: true, operation: 'undo' }), 'keep',
        'a result about the state already shown');
    // Without tabs (an older window) the key is the state alone.
    assert.equal(logic.follow({ tab: '', key: '#state #2' }, { tab: '', key: '#state #3', hasModel: true }), 'stale');
});

test('ways found can be used only for the model, printer and unit they were found for', () => {
    const found = { model: 't1#state #4', printerId: 'bambu-x1c', unit: 'mm' };
    assert.equal(logic.foundState(null, {}), 'none');
    assert.equal(logic.foundState(found, { model: 't1#state #4', printerId: 'bambu-x1c', unit: 'mm' }), 'fresh');
    assert.equal(logic.foundState(found, { model: 't1#state #5', printerId: 'bambu-x1c', unit: 'mm' }), 'model');
    assert.equal(logic.foundState(found, { model: 't1#state #4', printerId: 'prusa-mk4', unit: 'mm' }), 'printer');
    assert.equal(logic.foundState(found, { model: 't1#state #4', printerId: 'bambu-x1c', unit: 'cm' }), 'printer');
    assert.match(logic.staleLine('model'), /changed since these were found\. Find them again/);
    assert.match(logic.staleLine('printer'), /another printer, unit or layer height\. Find them again/);
    assert.equal(logic.staleLine('fresh'), '');
    assert.equal(logic.findLabel({ state: 'none' }), 'Find the best ways up');
    assert.equal(logic.findLabel({ state: 'fresh' }), 'Find the best ways up');
    assert.equal(logic.findLabel({ state: 'model' }), 'Find again');
    assert.equal(logic.findLabel({ state: 'printer' }), 'Find again');
    assert.equal(logic.findLabel({ finding: true, state: 'model' }), 'Trying ways to stand it…');
});

/* ---------------------------------------------------------------- the words */
test('areas, lengths and counts as people read them', () => {
    assert.equal(logic.cm2(12.4), '12.4 cm²');
    assert.equal(logic.cm2(12), '12 cm²');
    assert.equal(logic.cm2(0.35), '0.35 cm²');
    assert.equal(logic.cm2(0.3), '0.3 cm²');
    assert.equal(logic.cm2(0.004), 'under 0.01 cm²');
    assert.equal(logic.cm2(0), '0 cm²');
    assert.equal(logic.cm2(1234.4), '1,234 cm²');
    assert.equal(logic.cm2(-1), '?');
    assert.equal(logic.cm2(null), '?');
    assert.equal(logic.mm(82.5), '82.5 mm');
    assert.equal(logic.mm(60), '60 mm');
    assert.equal(logic.mm(1250.2), '1,250 mm');
    assert.equal(logic.mm('x'), '?');
    assert.equal(logic.count(0, 'island'), 'no islands');
    assert.equal(logic.count(1, 'island'), '1 island');
    assert.equal(logic.count(3, 'island'), '3 islands');
    assert.equal(logic.count(1200, 'island'), '1,200 islands');
});

test('the numbers line: what to support, the islands and the height', () => {
    assert.equal(logic.numbersLine(MAP), 'To support: 12.4 cm² · 3 islands · 82.5 mm tall');
    assert.equal(logic.numbersLine({ ...MAP, islands: 1 }), 'To support: 12.4 cm² · 1 island · 82.5 mm tall');
    assert.equal(logic.numbersLine({ ...MAP, islands: 0 }), 'To support: 12.4 cm² · no islands · 82.5 mm tall');
    assert.equal(logic.numbersLine({ ...MAP, support_area_cm2: 0, islands: 2 }), 'To support: 2 islands · 82.5 mm tall');
    assert.equal(logic.numbersLine({ ...MAP, support_area_cm2: 0, islands: 0 }), 'Nothing to support · 82.5 mm tall');
});

test('the rule is said beside the numbers, and an assumed printer says so', () => {
    assert.equal(logic.thresholdLine(MAP, true), 'Overhangs flatter than 45° from level, for a filament printer.');
    assert.equal(logic.thresholdLine({ ...MAP, technology: 'resin', threshold_deg: 30, printer: 'Elegoo Saturn 4' }, true),
        'Overhangs flatter than 30° from level, for the Elegoo Saturn 4, a resin printer.');
    const assumed = logic.thresholdLine(MAP, false);
    assert.match(assumed, /^Overhangs flatter than 45° from level, for a filament printer\./);
    assert.match(assumed, /No printer is chosen in Print check yet, so filament is assumed\./);
    assert.match(logic.thresholdLine({ ...MAP, threshold_deg: 37.5 }, true), /flatter than 37\.5°/);
});

test('the printer line names the printer and what kind it is', () => {
    assert.equal(logic.printerLine(null), 'No printer chosen yet.');
    assert.equal(logic.printerLine({ name: 'Bambu Lab X1 Carbon', technology: 'fdm' }), 'Bambu Lab X1 Carbon · filament');
    assert.equal(logic.printerLine({ name: 'Elegoo Saturn 4', technology: 'resin' }), 'Elegoo Saturn 4 · resin');
});

test('islands are a finding in the shape every finding has, so clicking one lights them up', () => {
    const f = plain(logic.islandsFinding(MAP));
    assert.deepEqual(Object.keys(f).sort(), ['count', 'detail', 'id', 'location', 'severity', 'title']);
    assert.equal(f.id, 'overhang_islands');
    assert.equal(f.severity, 'warning');
    assert.equal(f.count, 3);
    assert.equal(f.title, '3 islands start in mid-air');
    assert.match(f.detail, /support of its own/);
    assert.doesNotMatch(f.detail, /are marked/, 'every one of them is marked');
    assert.deepEqual(f.location.points, MAP.island_points);
    assert.deepEqual(f.location.center, [10, 0, 6]);
    assert.equal(logic.islandsFinding({ ...MAP, islands: 0, island_points: [] }), null);
    assert.equal(plain(logic.islandsFinding({ ...MAP, islands: 1, island_points: [[1, 2, 3]] })).title, '1 island starts in mid-air');
    const capped = plain(logic.islandsFinding({ ...MAP, islands: 450 }));
    assert.match(capped.detail, /The lowest 3 are marked\./, 'the engine sends up to 200: said when there are more');
    const nowhere = plain(logic.islandsFinding({ ...MAP, island_points: [[1, 'x', 3], 'bad'] }));
    assert.equal(nowhere.location, null, 'nothing to point at: no location rather than a broken one');
});

/* ---------------------------------------------------------------- the ways up */
const CURRENT = { support_area_cm2: 12.4, height_mm: 82.5, islands: 3, contact_area_cm2: 2.1, flat_area_cm2: 5.5 };
const OPTIONS = [
    { reason: 'fewest_supports', support_area_cm2: 4.2, height_mm: 60, islands: 0, contact_area_cm2: 18, flat_area_cm2: 22, current: false, matrix: [[1, 0, 0], [0, 0, -1], [0, 1, 0]] },
    { reason: 'balanced', support_area_cm2: 6, height_mm: 50, islands: 1, contact_area_cm2: 9, flat_area_cm2: 9, current: false, matrix: [[0, -1, 0], [1, 0, 0], [0, 0, 1]] },
    { reason: 'steadiest', support_area_cm2: 12.4, height_mm: 82.5, islands: 3, contact_area_cm2: 2.1, flat_area_cm2: 5.5, current: true, matrix: [[1, 0, 0], [0, 1, 0], [0, 0, 1]] },
];

test('each way is titled from why it is offered', () => {
    assert.equal(logic.optionTitle('fewest_supports'), 'Fewest supports');
    assert.equal(logic.optionTitle('balanced'), 'Balanced');
    assert.equal(logic.optionTitle('steadiest'), 'Steadiest');
    assert.equal(logic.optionTitle('gentlest_layers'), 'Gentlest layers');
    assert.equal(logic.optionTitle('something_new'), 'Another way');
    assert.match(logic.optionWhy('balanced'), /shorter, quicker print for a few more supports/);
    assert.match(logic.optionWhy('steadiest'), /on the plate/);
    assert.match(logic.optionWhy('gentlest_layers'), /flat layers.*peels/);
    assert.equal(logic.optionWhy('something_new'), '');
});

test('a way\'s numbers sit beside how it stands now, better and worse marked', () => {
    const rows = plain(logic.rows(OPTIONS[0], CURRENT, 'fdm'));
    assert.deepEqual(rows.map(r => r.label), ['To support', 'Height', 'Islands', 'On the plate']);
    assert.deepEqual(rows.map(r => r.value), ['4.2 cm²', '60 mm', '0', '18 cm²']);
    assert.deepEqual(rows.map(r => r.now), ['12.4 cm²', '82.5 mm', '3', '2.1 cm²']);
    assert.deepEqual(rows.map(r => r.mark), ['better', 'better', 'better', 'better'], 'more on the plate holds it down');
    const resin = plain(logic.rows(OPTIONS[0], CURRENT, 'resin'));
    assert.deepEqual(resin.map(r => r.label), ['To support', 'Height', 'Islands', 'Flat layers']);
    assert.equal(resin[3].mark, 'worse', 'bigger flat layers are harder to peel');
    const now = plain(logic.rows(OPTIONS[2], CURRENT, 'fdm'));
    assert.deepEqual(now.map(r => r.mark), ['', '', '', ''], 'the way it stands is neither');
});

test('better or worse ignores a hair\'s difference', () => {
    assert.equal(logic.compare(10, 10.1, true), '');
    assert.equal(logic.compare(9, 10, true), 'better');
    assert.equal(logic.compare(11, 10, true), 'worse');
    assert.equal(logic.compare(11, 10, false), 'better');
    assert.equal(logic.compare(0, 0, true), '');
    assert.equal(logic.compare(0, 2, true), 'better');
    assert.equal(logic.compare(null, 2, true), '');
});

test('the line above the ways says how many were tried and that nothing has changed yet', () => {
    const line = logic.findLine({ options: OPTIONS, technology: 'fdm', tried: 146 });
    assert.equal(line, 'Tried 146 ways to stand it: the three best for a filament printer, each next to how it stands now. '
        + 'Nothing changes until you choose.');
    assert.match(logic.findLine({ options: OPTIONS.slice(0, 1), technology: 'resin', tried: 0 }),
        /^One stands out for a resin printer, shown next to how it stands now\. Nothing changes until you choose\.$/);
    // Standing on a point now: said, so "nothing to support" is not mistaken for steady.
    assert.match(logic.findLine({ options: OPTIONS, technology: 'fdm', tried: 9, current: { held: false } }),
        /could topple or come loose/);
    assert.doesNotMatch(line, /topple/);
});

test('balanced says when its shorter print costs no more support', () => {
    const fewest = { reason: 'fewest_supports', support_area_mm2: 0 };
    const balanced = { reason: 'balanced', support_area_mm2: 350 };
    assert.match(logic.optionWhy('balanced', balanced, [fewest, balanced]), /few more supports/);
    const even = { reason: 'balanced', support_area_mm2: 0 };
    assert.match(logic.optionWhy('balanced', even, [fewest, even]), /^Just as few supports/);
});

test('the layer typed in Print check goes with every question and the use', () => {
    same(logic.lookArgs({ printer: { id: 'a1', layer_mm: 0.28 }, unit: 'mm' }).slice(2), ['mm', 0.28]);
    assert.equal(logic.layerArg({ layer_mm: 7 }), 0);
    assert.equal(logic.layerArg(null), 0);
    const used = logic.useArgs(2, { printerId: 'a1', unit: 'cm', layer: 0.28, stateId: 7 });
    same(used.args, [2, 'a1', 0, 'cm', 0.28, 7]);
    assert.notEqual(logic.askKey('t#1', 'a1', 'mm', 0.2), logic.askKey('t#1', 'a1', 'mm', 0.28));
    assert.equal(logic.foundState({ model: 'm', printerId: 'a1', unit: 'mm', layer: 0.2 },
        { model: 'm', printerId: 'a1', unit: 'mm', layer: 0.28 }), 'printer');
});

test('a file opened again in the same tab is not the same model, though its state number is', () => {
    assert.equal(logic.follow({ tab: 't', key: 't#1' }, { hasModel: true, tab: 't', key: 't#1', operation: 'load' }), 'clear');
    assert.equal(logic.follow({ tab: 't', key: 't#1' }, { hasModel: true, tab: 't', key: 't#1' }), 'keep');
});

test('after a turn, the card says what it stands like now and how to take it back', () => {
    const said = logic.turnSummary(OPTIONS[0]);
    assert.equal(said.text, 'Turned to stand for printing: fewest supports. Now 4.2 cm² to support, 60 mm tall. Undo turns it back.');
    assert.equal(said.status, 'Stood for printing: fewest supports');
    assert.equal(logic.turnSummary(OPTIONS[1]).text,
        'Turned to stand for printing: balanced. Now 6 cm² to support, 1 island, 50 mm tall. Undo turns it back.');
    assert.match(logic.turnSummary({ ...OPTIONS[0], support_area_cm2: 0 }).text, /Now nothing to support, 60 mm tall/);
});

test('an engine refusal is said in its own words', () => {
    assert.equal(logic.errorText({ success: false, error: 'Open a model first.' }, 'x'), 'Open a model first.');
    assert.equal(logic.errorText({ success: false }, 'Try again.'), 'Try again.');
    assert.equal(logic.errorText(null, 'Try again.'), 'Try again.');
});

/* ---------------------------------------------------------------- the page */
test('every element the card uses is on the page, and the script is loaded', () => {
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    const ids = new Set([...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1]));
    for (const id of ids) {
        if (id === 'stateBadge' || id === 'selUnit') continue;       // the app's own, elsewhere on the page
        assert.match(html, new RegExp(`id="${id}"`), `#${id}`);
    }
    assert.match(html, /<script src="js\/stand\.js"><\/script>/);
    // A specialist card: shut until someone opens it, then remembered (panel.js).
    assert.match(html, /<details id="standFold" data-fold="stand">/);
    // In Before you print, right after Print check.
    const before = html.indexOf('Before you print');
    const check = html.indexOf('id="cardPrinter"');
    const stand = html.indexOf('id="cardStand"');
    const flow = html.indexOf('id="cardFlow"');
    assert.ok(before < check && check < stand && stand < flow, 'between Print check and Make printable');
});

test('the looks are dropped quietly for a tab left; the turn is announced', () => {
    const tabsContext = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} }, console, setTimeout, clearTimeout });
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8'), tabsContext);
    const tabs = tabsContext.window.meshwrightTabs.logic;
    assert.ok(tabs.QUIET.has('overhang_map'));
    assert.ok(tabs.QUIET.has('orient_options'));
    assert.ok(!tabs.QUIET.has('orient_for_print'), 'a change that finished elsewhere is announced');
    assert.equal(tabs.DOING.overhang_map, 'Finding overhangs');
    assert.equal(tabs.DOING.orient_options, 'Trying ways to stand it');
    assert.equal(tabs.DOING.orient_for_print, 'Standing it for printing');
});

/* ================================================================ the overhang view */
const shipped = { window: { t: i18n.t, meshwrightI18n: i18n } };
shipped.self = shipped.window;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../ui/vendor/three.bundle.min.js'), 'utf8'), shipped);
const THREE = shipped.window.THREE;
const warnings = [];
const vctx = vm.createContext({ THREE, console: { warn: m => warnings.push(String(m)) }, window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} } });
const viewerSource = fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8');
vm.runInContext(viewerSource + '\nglobalThis.Viewer = ModelViewer;', vctx);
const Viewer = vctx.Viewer;

function bareViewer() {
    const v = Object.create(Viewer.prototype);
    v.scene = new THREE.Scene();
    v.camera = new THREE.PerspectiveCamera(40, 1, 0.1, 20000);
    v.controls = { target: new THREE.Vector3(), update() {} };
    v.key = new THREE.DirectionalLight();
    v.lightAz = 45; v.lightEl = 55; v.lightDist = 300;
    v.grid = Viewer.makeGrid(256, 16);
    v.scene.add(v.grid);
    v.mode = 'shaded'; v.showWire = false; v.showEdges = true; v.displaceMm = 0;
    v.paintSlots = null; v.paintColours = null; v.paintKey = ''; v.paintMode = false;
    v.printed = null; v.printedLook = null;
    v.overhang = null; v.overhangLook = null; v.overhangIslands = null;
    v.materials = {
        shaded: new THREE.MeshStandardMaterial(), clay: new THREE.MeshStandardMaterial(), pbr: new THREE.MeshStandardMaterial(),
        albedo: new THREE.MeshBasicMaterial(),
        shells: new THREE.MeshStandardMaterial({ vertexColors: true }),
        paint: new THREE.MeshStandardMaterial({ vertexColors: true }),
    };
    return v;
}

// Two separate triangles, one per piece, painted filament 1 and 2.
function twoTriangles(slots) {
    return {
        vertices: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 5, 0, 0, 6, 0, 0, 5, 1, 0]).buffer,
        faces: new Uint32Array([0, 1, 2, 3, 4, 5]).buffer,
        boundary_edges: new Uint32Array([]).buffer,
        uvs: null,
        paint_slots: slots,
    };
}

function cube(size) {
    const g = new THREE.BoxGeometry(size, size, size).toNonIndexed();
    const pos = g.getAttribute('position').array;
    const faces = new Uint32Array(pos.length / 3).map((_, i) => i);
    return { vertices: new Float32Array(pos).buffer, faces: faces.buffer, boundary_edges: new Uint32Array([]).buffer };
}

const PALETTE = [{ slot: 1, hex: '#FF0000' }, { slot: 2, hex: '#808080' }];
const colourOf = (v, i) => {
    const c = v.mesh.geometry.getAttribute('color');
    return [c.getX(i), c.getY(i), c.getZ(i)];
};
const overhangs = v => v.overhangLook && v.mesh.material === v.overhangLook.material;
const BANDS = { bands: [{ slot: 1, pattern: ['#ff0000', '#0000ff'] }], layer_mm: 0.2, mm_per_unit: 1, distance_mm: 600 };

/* The shader's rule, line for line (OVERHANG_FRAGMENT_BODY), for a face whose outside
   points `up` of the way up, `low` its distance above the plate. */
function shaderSays(limits, up, low = 10, tol = 0.05) {
    const onPlate = up < -0.98 && low <= tol;
    if (!onPlate && up < -limits.limit + 2e-3) return 'overhang';
    if (!onPlate && up < -limits.near) return 'near';
    return 'fine';
}
test('the mirror above is the shader\'s own rule', () => {
    const shader = fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8');
    assert.ok(shader.includes('overhangUp < -overhangLimit + 2e-3'));
    assert.ok(shader.includes('overhangUp < -overhangNear'));
});
const tilt = (deg) => -Math.cos(deg * Math.PI / 180);   // a face facing down, `deg` from level

test('the view uses the engine\'s threshold: an overhang is flatter than it from level', () => {
    const fdm = plain(Viewer.overhangLimits(45));
    assert.equal(fdm.threshold_deg, 45);
    assert.ok(Math.abs(fdm.limit - Math.cos(Math.PI / 4)) < 1e-12);
    assert.ok(Math.abs(fdm.near - Math.cos(55 * Math.PI / 180)) < 1e-12, '10° steeper is close to the limit');
    assert.equal(plain(Viewer.overhangLimits(0)).threshold_deg, 45, 'the printer\'s own when not given');
    assert.equal(plain(Viewer.overhangLimits('x')).threshold_deg, 45);
    assert.equal(plain(Viewer.overhangLimits(2)).threshold_deg, 5, 'engine/overhang.py keeps it from 5...');
    assert.equal(plain(Viewer.overhangLimits(120)).threshold_deg, 85, '...to 85 degrees');
    // engine/overhang.py: needs support when nz < -cos(threshold). The same faces here.
    for (const threshold of [30, 45]) {
        const limits = Viewer.overhangLimits(threshold);
        for (let deg = 0; deg <= 90; deg += 1) {
            const nz = tilt(deg);
            if (Math.abs(deg - threshold) < 0.5) continue;     // the boundary itself
            const engine = nz < -Math.cos(threshold * Math.PI / 180);
            assert.equal(shaderSays(limits, nz) === 'overhang', engine, `${deg}° from level at ${threshold}°`);
        }
        // Exactly at the limit (a 45° chamfer): an overhang, as the engine's EDGE has it.
        assert.equal(shaderSays(limits, tilt(threshold)), 'overhang', `a ${threshold}° face`);
        assert.equal(shaderSays(limits, tilt(threshold + 5)), 'near');
        assert.equal(shaderSays(limits, tilt(threshold + 15)), 'fine');
        assert.equal(shaderSays(limits, 0), 'fine', 'a wall');
        assert.equal(shaderSays(limits, 1), 'fine', 'a top');
        assert.equal(shaderSays(limits, -1, 0.01), 'fine', 'the bottom resting on the plate');
        assert.equal(shaderSays(limits, -1, 5), 'overhang', 'a ceiling in mid-air');
    }
});

test('the rule goes into the standard shader at anchors this Three.js has', () => {
    const lib = THREE.ShaderLib.standard;
    const uniforms = { overhangLimit: { value: 0.7 } };
    const shader = Viewer.overhangShader({ vertexShader: lib.vertexShader, fragmentShader: lib.fragmentShader, uniforms: {} }, uniforms);
    assert.match(shader.vertexShader, /#include <begin_vertex>\s*vOverhangWorld = \(modelMatrix \* vec4\(transformed, 1\.0\)\)\.xyz;/);
    assert.match(shader.vertexShader, /^\s*varying vec3 vOverhangWorld;/);
    assert.match(shader.fragmentShader, /#include <color_fragment>\s*\{\s*vec3 overhangFace = cross\(dFdx\(vOverhangWorld\), dFdy\(vOverhangWorld\)\);/);
    assert.match(shader.fragmentShader, /gl_FrontFacing \? 1\.0 : -1\.0/, 'the face\'s own outside, not the side seen');
    assert.match(shader.fragmentShader, /overhangFace\.y/, 'world up is +Y in the view: the engine\'s +Z');
    assert.equal(shader.uniforms.overhangLimit, uniforms.overhangLimit);
    // Moved anchors: the shader is left alone and the Console says why.
    warnings.length = 0;
    const odd = { vertexShader: 'void main() {}', fragmentShader: 'void main() {}', uniforms: {} };
    assert.equal(Viewer.overhangShader(odd, uniforms).fragmentShader, 'void main() {}');
    assert.match(warnings[0], /Overhangs could not be drawn/);
});

test('the overhang view goes over the shading mode and gives it back', () => {
    const v = bareViewer();
    v.loadGeometry(cube(10), null, { fresh: true });
    assert.equal(v.showOverhangs({ threshold_deg: 30, mm_per_unit: 1 }), true);
    assert.ok(overhangs(v));
    assert.ok(v.overhangActive());
    assert.ok(Math.abs(v.overhangLook.uniforms.overhangLimit.value - Math.cos(Math.PI / 6)) < 1e-12, 'resin: 30°');
    assert.equal(v.mesh.geometry.getAttribute('color'), undefined, 'the colour buffer is not touched');
    v.setMode('clay');
    assert.ok(overhangs(v), 'a shading mode waits behind it');
    v.hideOverhangs();
    assert.equal(v.mesh.material, v.materials.clay, 'and shows once it is off');
    assert.equal(v.overhangActive(), false);
    assert.equal(v.needsRender, true);
});

test('over the paint: the paint keeps its colours underneath and comes back', () => {
    const v = bareViewer();
    v.loadGeometry(twoTriangles(new Uint8Array([1, 1, 1, 2, 2, 2])), null, { fresh: true });
    v.showPaint(PALETTE);
    v.showOverhangs({ threshold_deg: 45 });
    assert.ok(overhangs(v));
    // Paint asked for while the overhangs are up is remembered and written, not shown.
    assert.equal(v.showPaint([{ slot: 1, hex: '#0000ff' }, { slot: 2, hex: '#808080' }]), false);
    assert.ok(overhangs(v));
    assert.deepEqual(colourOf(v, 0), [0, 0, 1]);
    v.hidePaint();
    assert.ok(overhangs(v), 'hiding the paint does not take the overhangs off');
    v.showPaint();
    v.hideOverhangs();
    assert.equal(v.mesh.material, v.materials.paint);
    assert.deepEqual(colourOf(v, 0), [0, 0, 1]);
});

test('over the pieces: picking goes on underneath and the selection shows again', () => {
    const v = bareViewer();
    v.loadGeometry(twoTriangles(new Uint8Array([1, 1, 1, 2, 2, 2])), [1, 1], { fresh: true });
    v.showPaint(PALETTE);
    v.showShells(new Set());
    v.showOverhangs({ threshold_deg: 45 });
    assert.ok(overhangs(v));
    v.showShells(new Set([0]));                // a piece picked while the overhangs are up
    assert.ok(overhangs(v), 'the overhangs still win');
    v.hideOverhangs();
    assert.equal(v.mesh.material, v.materials.shells);
    const red = Viewer.shellColor(0, true);
    colourOf(v, 0).forEach((x, i) => assert.ok(Math.abs(x - [red.r, red.g, red.b][i]) < 1e-6, 'with the piece picked meanwhile'));
    // Pieces put away while the overhangs were up: the paint is what comes back.
    v.showOverhangs({ threshold_deg: 45 });
    v.hideShells();
    assert.ok(overhangs(v));
    v.hideOverhangs();
    assert.equal(v.mesh.material, v.materials.paint);
    assert.deepEqual(colourOf(v, 0), [1, 0, 0], 'the buffer holds the paint again, not the pieces');
});

test('over the Printed view: its bands come back with it', () => {
    const v = bareViewer();
    v.loadGeometry(twoTriangles(new Uint8Array([1, 1, 1, 2, 2, 2])), null, { fresh: true });
    v.showPrinted(BANDS);
    v.showPaint(PALETTE);
    assert.ok(v.printedActive());
    v.showOverhangs({ threshold_deg: 45 });
    assert.ok(overhangs(v));
    assert.equal(v.printedActive(), false, 'not on screen while the overhangs are');
    assert.equal(v.showPrinted(BANDS), false);
    v.hideOverhangs();
    assert.ok(v.printedActive());
    assert.equal(v.mesh.material, v.printedLook.material);
});

test('a reload, an undo or a change of detail draws it again; reset leaves the switch alone', () => {
    const v = bareViewer();
    v.loadGeometry(cube(10), null, { fresh: true });
    v.showOverhangs({ threshold_deg: 45 });
    v.loadGeometry(cube(12), null, {});
    assert.ok(overhangs(v), 'a plain reload');
    v.showPaint(PALETTE);
    v.loadGeometry(twoTriangles(new Uint8Array([1, 1, 1, 2, 2, 2])), null, {});
    assert.ok(overhangs(v), 'a reload with the paint on');
    v.hideOverhangs();
    assert.equal(v.mesh.material, v.materials.paint);
});

test('another tab and back: the switch is the viewer\'s, drawn on whichever model shows', () => {
    const v = bareViewer();
    v.loadGeometry(cube(10), null, { gpuKey: [3, null], fresh: true });
    const first = v.detachModel();
    v.loadGeometry(cube(20), null, { gpuKey: [4, null], fresh: true });
    v.showOverhangs({ threshold_deg: 45 });
    const second = v.detachModel();
    assert.ok(v.attachModel(first));
    assert.ok(overhangs(v), 'turned on while this model was away');
    v.hideOverhangs();
    assert.ok(v.attachModel(second));
    assert.equal(v.mesh.material, v.materials.shaded, 'turned off while that one was away');
});

test('the plate is the model\'s lowest point this frame, within a layer or a share of its size', () => {
    const v = bareViewer();
    v.loadGeometry(cube(10), null, { fresh: true });
    v.showOverhangs({ threshold_deg: 45, mm_per_unit: 10 });          // made in centimetres
    const look = v.overhangLook, u = look.uniforms;
    assert.equal(v.mesh.onBeforeRender, look.hook);
    v.mesh.updateMatrixWorld(true);
    look.hook.call(v.mesh, null, null, null, v.mesh.geometry, look.material);
    assert.ok(Math.abs(u.overhangFloor.value) < 1e-9, 'the model stands on y = 0');
    assert.ok(Math.abs(u.overhangTol.value - 0.02) < 1e-12, 'no printer: 0.2 mm is 0.02 cm');
    v.showOverhangs({ threshold_deg: 45, mm_per_unit: 10, plate_mm: 0.05 });  // a resin layer
    look.hook.call(v.mesh, null, null, null, v.mesh.geometry, look.material);
    assert.ok(Math.abs(u.overhangTol.value - 0.005) < 1e-12, 'the printer layer: 0.05 mm is 0.005 cm');
    v.showOverhangs({ threshold_deg: 45, mm_per_unit: 0.001 });       // made in microns: 0.2 mm is 200 units
    look.hook.call(v.mesh, null, null, null, v.mesh.geometry, look.material);
    assert.ok(Math.abs(u.overhangTol.value - 200) < 1e-9, String(u.overhangTol.value));
    v.showOverhangs({ threshold_deg: 45, mm_per_unit: 1e9, plate_mm: 0.2 });  // a huge unit: the share of its size wins
    look.hook.call(v.mesh, null, null, null, v.mesh.geometry, look.material);
    assert.ok(u.overhangTol.value > 0.2 / 1e9 && u.overhangTol.value < 0.01, String(u.overhangTol.value));
    // Lifted by the rings, the plate follows the model.
    v.modelGroup.position.set(0, 3, 0);
    v.modelGroup.updateMatrixWorld(true);
    look.hook.call(v.mesh, null, null, null, v.mesh.geometry, look.material);
    assert.ok(Math.abs(u.overhangFloor.value - 3) < 1e-9);
    // Another material on the mesh: left alone.
    u.overhangFloor.value = 99;
    look.hook.call(v.mesh, null, null, null, v.mesh.geometry, v.materials.shaded);
    assert.equal(u.overhangFloor.value, 99);
});

test('a turn from Stand for printing turns the view as the rotate buttons do', () => {
    const turns = {
        x: [[1, 0, 0], [0, 0, -1], [0, 1, 0]],
        y: [[0, 0, 1], [0, 1, 0], [-1, 0, 0]],
        z: [[0, -1, 0], [1, 0, 0], [0, 0, 1]],
    };
    for (const [axis, matrix] of Object.entries(turns)) {
        const a = bareViewer(), b = bareViewer();
        a.loadGeometry(cube(10), null, { fresh: true });
        b.loadGeometry(cube(10), null, { fresh: true });
        a.rotateModel(axis, 90);
        assert.equal(b.turnModel(matrix), true);
        assert.ok(a.modelGroup.quaternion.angleTo(b.modelGroup.quaternion) < 1e-9, `about ${axis}`);
        const back = plain(b.modelMatrix());
        back.forEach((row, i) => row.forEach((x, j) => assert.ok(Math.abs(x - matrix[i][j]) < 1e-9, `${axis} [${i}][${j}]`)));
        assert.equal(b.drawn, null, 'turned here: not the copy the engine sent');
    }
    const v = bareViewer();
    v.loadGeometry(cube(10), null, { fresh: true });
    assert.equal(v.turnModel([[1, 0], [0, 1]]), false);
    assert.equal(v.turnModel([[1, 0, 0], [0, 'x', 0], [0, 0, 1]]), false);
    assert.ok(v.modelGroup.quaternion.equals(new THREE.Quaternion()), 'nothing turned by a bad matrix');
});

test('islands are marked while the overhangs show, and go when the shape or the tab changes', () => {
    const v = bareViewer();
    v.loadGeometry(cube(10), null, { fresh: true });
    assert.equal(v.showOverhangIslands([[0, 0, 5]]), false, 'not without the overhang view');
    v.showOverhangs({ threshold_deg: 45 });
    assert.equal(v.showOverhangIslands([[0, 0, 5], [1, 'x', 2], [2, 2, 6]]), true);
    assert.ok(v.modelGroup.children.includes(v.overhangIslands));
    assert.equal(v.overhangIslands.geometry.getAttribute('position').count, 2, 'a broken point is left out');
    const at = v.toViewer([0, 0, 5]);
    const p = v.overhangIslands.geometry.getAttribute('position');
    assert.ok(Math.abs(p.getY(0) - at.y) < 1e-6, 'engine Z up is the view\'s Y');
    v.bakeGroupRotation([[-5, -5, -5], [5, 5, 5]]);
    assert.equal(v.overhangIslands, null, 'a turn moves them: the card asks again');
    v.showOverhangIslands([[0, 0, 5]]);
    v.loadGeometry(cube(10), null, {});
    assert.equal(v.overhangIslands, null, 'a reload');
    v.showOverhangIslands([[0, 0, 5]]);
    const slot = v.detachModel();
    assert.equal(v.overhangIslands, null, 'another tab');
    assert.ok(!slot.modelGroup.children.some(o => o.name === 'overhang-islands'), 'not kept with the model either');
    v.attachModel(slot);
    v.showOverhangIslands([[0, 0, 5]]);
    v.hideOverhangs();
    assert.equal(v.overhangIslands, null, 'turned off');
});

test('pictures for the model pack are taken without the overhang colours', () => {
    const v = bareViewer();
    v.loadGeometry(twoTriangles(new Uint8Array([1, 1, 1, 2, 2, 2])), null, { fresh: true });
    v.showPaint(PALETTE);
    v.showOverhangs({ threshold_deg: 45 });
    v.showOverhangIslands([[0, 0, 0]]);
    v.renderer = { getSize: s => s.set(100, 100), getPixelRatio: () => 1, setPixelRatio() {}, setSize() {} };
    v.resize = () => {};
    assert.ok(v.beginCapture());
    assert.equal(v.mesh.material, v.materials.paint);
    assert.equal(v.overhangIslands.visible, false);
    v.endCapture();
    assert.ok(overhangs(v));
    assert.equal(v.overhangIslands.visible, true);
});

test('on a million-face view copy it is a change of material: nothing per face, well under 200 ms', () => {
    const v = bareViewer();
    // A 708 × 708 grid of squares, two triangles each: 1,002,528 faces.
    const n = 708, verts = new Float32Array((n + 1) * (n + 1) * 3), faces = new Uint32Array(n * n * 6);
    for (let i = 0, k = 0; i <= n; i++) for (let j = 0; j <= n; j++, k += 3) { verts[k] = i; verts[k + 1] = j; verts[k + 2] = Math.sin(i * 0.1) * Math.cos(j * 0.1) * 5; }
    for (let i = 0, k = 0; i < n; i++) {
        for (let j = 0; j < n; j++, k += 6) {
            const a = i * (n + 1) + j, b = a + 1, c = a + n + 1, d = c + 1;
            faces[k] = a; faces[k + 1] = c; faces[k + 2] = b; faces[k + 3] = b; faces[k + 4] = c; faces[k + 5] = d;
        }
    }
    v.loadGeometry({ vertices: verts.buffer, faces: faces.buffer, boundary_edges: new Uint32Array([]).buffer }, null, { fresh: true });
    assert.ok(v.mesh.geometry.index.count / 3 > 1e6);
    const attributes = Object.keys(v.mesh.geometry.attributes).sort().join(',');
    const t = performance.now();
    v.showOverhangs({ threshold_deg: 45 });
    v.overhangLook.hook.call(v.mesh, null, null, null, v.mesh.geometry, v.overhangLook.material);
    v.hideOverhangs();
    v.showOverhangs({ threshold_deg: 30 });
    const ms = performance.now() - t;
    assert.ok(ms < 200, `took ${ms.toFixed(1)} ms`);
    assert.equal(Object.keys(v.mesh.geometry.attributes).sort().join(','), attributes, 'no array added to the geometry');
});
