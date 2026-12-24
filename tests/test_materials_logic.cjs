/*
 * Skins and inside (ui/js/materials.js): what material_preview and export_materials are
 * sent, the words for the answers, the card driven with a stand-in page, and the viewer
 * drawing the parts and putting the model back as it was.
 */
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
// The window's words: English, as in the window with no other language chosen.
const i18n = require('../ui/js/i18n.js');
const vm = require('node:vm');

// Git on Windows may check files out with CRLF.
const read = file => fs.readFileSync(path.join(__dirname, '..', file), 'utf8').replace(/\r\n/g, '\n');
const source = read('ui/js/materials.js');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightMaterials;
const same = (a, b, msg) => assert.deepEqual(JSON.parse(JSON.stringify(a)), b, msg);

const PART = { name: 'Skin', mm: 2, filament: 1, material: '', cm3: 14.5, share: 0.222, thinnest_mm: 1.99, made: true };
const INSIDE = { name: 'Inside', mm: null, filament: 2, material: '', cm3: 50.9, share: 0.778, thinnest_mm: null, made: true };
const FOUND = { parts: [PART, INSIDE], add_outside: false, pieces: 1, closed: 0, buried: 0, painted: false, note: '', can_save: true, doubts: [] };

test('a row becomes a part: usual when empty, a comma is a point, refused out of range', () => {
    same(logic.part({}, 'Skin', 0).value, { mm: 2, filament: 1, material: '', colour: '#4FA3C7', nozzle_mm: null, infill: null });
    assert.equal(logic.part({ mm: '2,5' }, 'Skin', 0).value.mm, 2.5);
    assert.equal(logic.part({ mm: '0.6', nozzle_mm: '0.2', infill: '100' }, 'Skin', 0).value.nozzle_mm, 0.2);
    for (const mm of ['0.5', '11', 'two']) assert.match(logic.part({ mm }, 'Skin 2', 1).error, /for Skin 2 from 0\.6 to 10 mm/);
    for (const filament of ['0', '1.5', '33']) assert.match(logic.part({ filament }, 'Inside', 1).error, /for the inside is a whole number from 1 to 32/);
    assert.match(logic.part({ infill: '120' }, 'Coat', 0).error, /infill for the coat from 0 to 100/);
    assert.equal('mm' in logic.part({ mm: '5' }, 'Inside', 1).value, false, 'the inside is all the rest');
});

test('the engine gets what was typed, from the outside in, and nothing is chosen for the person', () => {
    const choice = { outside: true, skins: [{ mm: '1.5', filament: '3', material: 'TPU' }, { mm: '3', filament: '1' }], inside: { filament: '2', infill: '15' } };
    const { args, ok } = logic.exportArgs(choice, 'cm', false);
    assert.ok(ok);
    same(args[0].map(p => [p.mm, p.filament, p.material, p.infill]), [[1.5, 3, 'TPU', null], [3, 1, '', null]]);
    same([args[1].filament, args[1].infill, args[2], args[3], args[4]], [2, 15, true, 'cm', false]);
    same(logic.previewArgs({}, 'mm').args.slice(2), [false, 'mm', true]);
    assert.equal(logic.exportArgs({ ...choice, inside: { filament: 'x' } }, 'mm', true).ok, false);
});

test('the names, sizes, materials and colours are the engine\'s', () => {
    same(logic.names(1, false), ['Skin', 'Inside']);
    same(logic.names(2, false), ['Skin 1', 'Skin 2', 'Inside']);
    same(logic.names(1, true), ['Coat', 'Inside']);
    same(logic.names(2, true), ['Coat', 'Skin', 'Inside']);
    const engine = read('engine/material_areas.py');
    assert.ok(engine.includes(`SKIN_MIN_MM, SKIN_MAX_MM = ${logic.SKIN.min}, ${logic.SKIN.max}.0`));
    assert.ok(engine.includes(`MAX_SKINS = ${logic.MAX_SKINS}\n`) && engine.includes('SKIN_MM = 2.0'));
    const list = name => engine.match(new RegExp(`^${name} = \\((.*)\\)$`, 'm'))[1].replace(/"/g, '').split(', ');
    same(logic.MATERIALS, list('MATERIALS'));
    same(logic.COLOURS, list('COLOURS'));
    same(logic.NOZZLES.map(String), list('NOZZLES'));
});

test('a printer that cannot print it is said, and only then', () => {
    assert.match(logic.printerNote({ technology: 'resin' }), /resin printer/);
    assert.match(logic.printerNote({ technology: 'fdm', holds: 1 }), /holds one filament/);
    assert.equal(logic.printerNote({ technology: 'fdm', holds: 1, filaments: [1, 1] }), '', 'one filament, two infills');
    assert.match(logic.printerNote({ technology: 'fdm', holds: 4, filaments: [1, 6] }), /no filament 6/);
    assert.equal(logic.printerNote({ technology: 'fdm', holds: 4, filaments: [1, 2] }), '');
    assert.equal(logic.printerNote({}), '');
});

test('the answer in words', () => {
    same(logic.summary(FOUND), { lines: ['Skin: 14.5 cm³ (22 %)', 'Inside: 50.9 cm³ (78 %)'], warnings: [], nothing: '', status: 'The parts are shown cut open' });
    const thin = logic.summary({ ...FOUND, parts: [{ ...PART, thinnest_mm: 1.2 }, INSIDE] });
    assert.match(thin.warnings[0], /the skin is 1\.2 mm, not 2 mm/);
    const coat = logic.summary({ ...FOUND, add_outside: true, closed: 1, doubts: ['Look here.'] });
    assert.ok(coat.lines.some(l => /4 mm bigger/.test(l)));
    assert.equal(coat.warnings.length, 2);
    const run = logic.summary({ ...FOUND, overlap_cm3: 1.2 });
    assert.match(run.lines.join(' '), /made one in the file/);
    assert.equal(run.warnings.length, 0);
    assert.match(logic.summary({ ...FOUND, overlap_unknown: true }).warnings[0], /Merge into one solid/);
    assert.match(logic.summary({ ...FOUND, parts: [{ ...PART, share: 0.999 }, { ...INSIDE, cm3: 0.01, share: 0.001 }] }).lines[1], /under 0\.1 cm³ \(under 1 %\)/);
    const none = logic.summary({ ...FOUND, note: 'Too thin.', can_save: false, parts: [PART, { ...INSIDE, made: false }] });
    assert.equal(none.nothing, 'Too thin.');
    assert.equal(none.lines.length, 1, 'a part that is not there has no size');
    assert.equal(logic.summary({ ...FOUND, note: 'Too thin for skin 3.' }).nothing, '', 'what fits can still be saved');
    const said = logic.saved({ filename: 'a.3mf', parts: [{ name: 'Skin (TPU)', filament: 1 }, { name: 'Inside (PLA)', filament: 2 }], advice: ['Do this.'] });
    same(said.lines, ['Saved a.3mf.', 'Skin (TPU): filament 1. Inside (PLA): filament 2.']);
    same(said.steps, ['Do this.']);
});

test('what is remembered is made safe, and a new skin takes a filament and a colour not in use', () => {
    const p = logic.cleanPrefs({ outside: 'yes', skins: [{ mm: 99, filament: -1, material: '<b>', colour: 'x' }, { mm: 3, infill: 40 }], inside: { filament: 4, nozzle_mm: 0.6 } });
    same(p.outside, false);
    same(p.skins[0], { mm: '2', filament: '1', material: '', nozzle_mm: '', infill: '', colour: '#4FA3C7' });
    same([p.skins[1].mm, p.skins[1].infill, p.inside.filament, p.inside.nozzle_mm], ['3', '40', '4', 0.6]);
    const added = logic.newSkin(p);
    assert.equal(added.filament, '3');
    assert.ok(![...p.skins, p.inside].some(r => r.colour === added.colour));
    same(logic.cleanPrefs(null).skins.length, 1);
    same(logic.cleanPrefs({ skins: new Array(20).fill({}) }).skins.length, logic.MAX_SKINS);
});

test('an answer is about the model, the thicknesses and the unit, not the filaments', () => {
    const a = { model: 'm', skins: [{ mm: '2', filament: '1' }], outside: false, unit: 'mm' };
    assert.equal(logic.key(a), logic.key({ ...a, skins: [{ mm: '', filament: '7' }] }));
    assert.equal(new Set([a, { ...a, outside: true }, { ...a, unit: 'cm' }, { ...a, skins: [{ mm: '3' }] }, { ...a, skins: [{ mm: 2 }, {}] }].map(logic.key)).size, 5);
});

test('the page holds the card, the script is loaded, and the app and tabs know it', () => {
    const html = read('ui/index.html'), app = read('ui/js/app.js');
    for (const id of new Set([...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1]))) assert.match(html, new RegExp(`id="${id}"`), `#${id}`);
    const card = html.indexOf('id="cardMaterials"');
    assert.ok(html.indexOf('id="cardColour"') < card && card < html.indexOf('>Before you print<'), 'after Colour printing');
    assert.ok(html.indexOf('js/hollow.js') < html.indexOf('js/materials.js'));
    assert.equal((app.match(/window\.meshwrightMaterials\.refresh\(res\)/g) || []).length, 2);
    assert.equal((app.match(/window\.meshwrightMaterials\.refresh\(null\)/g) || []).length, 1);
    const tabsContext = vm.createContext({ window: {}, document: { addEventListener() {} }, console, setTimeout, clearTimeout });
    vm.runInContext(read('ui/js/tabs.js'), tabsContext);
    const tabs = tabsContext.window.meshwrightTabs.logic;
    assert.ok(tabs.QUIET.has('material_preview') && !tabs.QUIET.has('export_materials'));
    assert.equal(tabs.DOING.export_materials, 'Saving the skins and the inside');
});

/* ---------------------------------------------------------------- the viewer */
const shipped = { window: {} };
shipped.self = shipped.window;
vm.runInNewContext(read('ui/vendor/three.bundle.min.js'), shipped);
const THREE = shipped.window.THREE;
const viewerContext = vm.createContext({ THREE, console: { warn() {} }, window: {}, document: { addEventListener() {} }, atob, Uint8Array, Float32Array, Uint32Array });
vm.runInContext(read('ui/js/viewer.js') + '\nglobalThis.Viewer = ModelViewer;', viewerContext);

function viewerWithModel() {
    const viewer = Object.create(viewerContext.Viewer.prototype);
    viewer.requestRender = () => {};
    viewer.materials = { shaded: new THREE.MeshBasicMaterial(), clay: new THREE.MeshBasicMaterial(), shells: new THREE.MeshBasicMaterial() };
    viewer.mode = 'shaded';
    viewer.modelOffset = new THREE.Vector3(1, 2, 3);
    viewer.mesh = new THREE.Mesh(new THREE.BufferGeometry(), viewer.materials.shaded);
    viewer.modelGroup = new THREE.Group();
    viewer.modelGroup.add(viewer.mesh);
    return viewer;
}
const text = array => Buffer.from(array.buffer).toString('base64');
const SHAPE = [['#4FA3C7', 0], ['#E08A3C', 10]].map(([colour, x]) => ({ colour, count: 1,
    vertices: text(new Float32Array([1 + x, 2, 3, 4 + x, 2, 3, 1 + x, 5, 3])), faces: text(new Uint32Array([0, 1, 2])) }));

test('the parts are drawn where the engine says, turned and moved as the model is, in their colours', () => {
    const viewer = viewerWithModel();
    assert.equal(viewer.showParts(SHAPE), true);
    const drawn = viewer.parts.group.children;
    assert.equal(drawn.length, 2);
    drawn.forEach((mesh, n) => {
        const at = mesh.geometry.getAttribute('position'), want = viewer.toViewer([1 + 10 * n, 2, 3]);
        for (const [got, k] of [[at.getX(0), 'x'], [at.getY(0), 'y'], [at.getZ(0), 'z']]) assert.ok(Math.abs(got - want[k]) < 1e-5, k);
        assert.equal(`#${mesh.material.color.getHexString()}`.toUpperCase(), SHAPE[n].colour);
    });
    assert.equal(viewer.mesh.material.transparent, true, 'the model is a ghost');
    assert.equal(viewer.showParts([]), false);
});

test('put away, by hand or by another look, the model is as it was and the card hears', () => {
    const viewer = viewerWithModel();
    let heard = 0;
    viewer.showParts(SHAPE, () => { heard += 1; });
    viewer.hideParts();
    assert.equal(viewer.mesh.material, viewer.materials.shaded);
    assert.equal(viewer.modelGroup.children.length, 1);
    viewer.showParts(SHAPE, () => { heard += 1; });
    viewer.setMode('clay');
    assert.equal(viewer.mesh.material, viewer.materials.clay);
    assert.equal(viewer.parts, null);
    assert.equal(heard, 2);
    viewer.hideParts();
    assert.equal(heard, 2, 'said once');
});

test('overhangs turned off under the parts put the parts away too', () => {
    const viewer = viewerWithModel();
    let heard = 0;
    viewer.showOverhangs({});
    viewer.showParts(SHAPE, () => { heard += 1; });
    viewer.hideOverhangs();
    assert.equal(viewer.parts, null);
    assert.equal(heard, 1);
    assert.equal(viewer.mesh.material, viewer.materials.shaded);
});

test('the parts take new colours where they are', () => {
    const viewer = viewerWithModel();
    assert.equal(viewer.colourParts(['#ff0000']), false, 'nothing shown');
    viewer.showParts(SHAPE);
    const kept = viewer.parts.group;
    assert.equal(viewer.colourParts(['#ff0000', '#00ff00']), true);
    assert.equal(viewer.parts.group, kept);
    assert.deepEqual([...kept.children].map(m => m.material.color.getHexString()), ['ff0000', '00ff00']);
});

/* ---------------------------------------------------------------- the card, driven */
function driveCard(answers = {}, remembered = null) {
    const state = { hasModel: true, focused: null };
    const make = id => {
        const listeners = {}, classes = new Set();
        const node = {
            id, style: {}, dataset: {}, title: '', disabled: false, checked: true, open: true, children: [], attrs: {}, _text: '', value: '',
            classList: { add: c => classes.add(c), remove: c => classes.delete(c), contains: c => classes.has(c),
                toggle: (c, on) => { if (on) classes.add(c); else classes.delete(c); } },
            get textContent() { return node._text + node.children.map(c => c.textContent).join(' '); },
            set textContent(v) { node._text = String(v); node.children = []; },
            addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
            fire(type, extra = {}) { for (const fn of listeners[type] || []) fn({ type, preventDefault() {}, ...extra }); },
            setAttribute(k, v) { node.attrs[k] = String(v); },
            replaceChildren(...kids) { node.children = kids; node._text = ''; },
            appendChild(kid) { node.children.push(kid); return kid; },
            scrollIntoView() {}, focus() { state.focused = node; }, querySelector() { return null; },
        };
        return node;
    };
    const nodes = new Map([...source.matchAll(/(?:\$\(|\[\[|, \[)'([A-Za-z0-9_]+)'/g)].map(m => [m[1], make(m[1])]));
    const listeners = {}, sent = [], store = new Map(), view = { on: null, shapes: 0 };
    if (remembered) store.set('meshwright.materials', JSON.stringify(remembered));
    const document = { getElementById: id => nodes.get(id) || null, createElement: () => make(''),
        createTextNode: t => ({ textContent: String(t) }), addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); } };
    const call = name => async (...args) => { sent.push([name, ...JSON.parse(JSON.stringify(args))]); return answers[name] ? answers[name](args) : { success: true }; };
    const window = {
        t: i18n.t, meshwrightI18n: i18n,
        pywebview: { api: { material_preview: call('material_preview'), export_materials: call('export_materials') } },
        meshwright: { get hasModel() { return state.hasModel; }, setStatus() {} },
        meshwrightTabs: { active: 't1' },
        meshwrightPrinter: { current: () => ({ technology: 'fdm', holds: 4 }) },
        viewer: { showParts(shapes, gone) { view.on = gone; view.shapes += 1; return true; }, colourParts(list) { view.colours = [...list]; return true; }, hideParts() { const g = view.on; view.on = null; if (g) g(); } },
    };
    for (const id of ['selUnit', 'stateBadge', 'chkAlign', 'materialsWhere']) if (!nodes.has(id)) nodes.set(id, make(id));
    nodes.get('selUnit').value = 'mm';
    nodes.get('stateBadge').textContent = 'state #1';
    const ctx = vm.createContext({ window, document, console, setTimeout,
        localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, v) } });
    vm.runInContext(source, ctx);
    for (const fn of listeners.DOMContentLoaded) fn();
    const every = node => [node, ...node.children.filter(c => c.attrs).flatMap(every)];
    const box = label => every(nodes.get('materialsParts')).find(n => n.attrs['aria-label'] === label);
    const type = (label, value) => { const n = box(label); n.value = value; n.fire('input'); n.fire('change'); };
    const heads = () => nodes.get('materialsParts').children.map(p => p.children[0].children[1].textContent);
    return { $: id => nodes.get(id), sent, state, window, store, view, box, type, heads };
}
const settle = () => new Promise(r => setImmediate(r));
const LOOK = () => ({ success: true, materials: FOUND, shape: SHAPE });

test('skins are added, named from the outside in, and removed', () => {
    const { $, heads, box, store, state } = driveCard();
    same(heads(), ['Skin', 'Inside']);
    $('btnMaterialsAdd').fire('click');
    same(heads(), ['Skin 1', 'Skin 2', 'Inside']);
    assert.equal(box('Skin 2: Filament no.').value, '3', 'a number not in use yet');
    $('btnMaterialsOutside').fire('click');
    same(heads(), ['Coat', 'Skin', 'Inside']);
    assert.match($('materialsWhereHint').textContent, /grows/);
    box('Remove the coat').fire('click');
    same(heads(), ['Coat', 'Inside']);
    assert.equal(state.focused, $('btnMaterialsAdd'), 'no Remove left to go on from');
    assert.equal(JSON.parse(store.get('meshwright.materials')).outside, true, 'remembered');
    for (let n = 0; n < 9; n++) $('btnMaterialsAdd').fire('click');
    assert.equal(heads().length, logic.MAX_SKINS + 1);
    assert.equal($('btnMaterialsAdd').disabled, true);
    box('Remove Skin 2').fire('click');
    assert.equal(state.focused, box('Remove Skin 2'), 'the keyboard stays in its place');
});

test('what was set last time is there again', () => {
    const { heads, box } = driveCard({}, { outside: true, skins: [{ mm: 1.5, material: 'TPU' }, { mm: 3 }], inside: { infill: 15 } });
    same(heads(), ['Coat', 'Skin', 'Inside']);
    assert.equal(box('Coat: Thickness (mm)').value, '1.5');
    assert.equal(box('Coat: Material').value, 'TPU');
    assert.equal(box('Inside: Infill (%)').value, '15');
});

test('show the parts, then change a thickness: the old parts go away; a filament leaves them', async () => {
    const { $, sent, view, type } = driveCard({ material_preview: LOOK });
    $('btnMaterialsShow').fire('click');
    assert.equal($('btnMaterialsShow').disabled, true, 'no second press while it works');
    await settle();
    assert.equal(sent.length, 1);
    same([sent[0][1].length, sent[0][1][0].mm, sent[0][3], sent[0][4], sent[0][5]], [1, 2, false, 'mm', true]);
    assert.ok(view.on && /Inside: 50\.9/.test($('materialsResult').textContent));
    assert.equal($('btnMaterialsShow').textContent, 'Hide the parts');
    type('Skin: Filament no.', '4');
    assert.ok(view.on, 'the shape is the same');
    type('Skin: Thickness (mm)', '3');
    assert.equal(view.on, null);
    assert.ok($('materialsResult').classList.contains('hidden'));
    assert.equal($('btnMaterialsShow').textContent, 'Show the parts');
});

test('a new colour is shown at once', async () => {
    const { $, sent, view, type } = driveCard({ material_preview: LOOK });
    $('btnMaterialsShow').fire('click');
    await settle();
    type('Inside: colour shown', '#ff0000');
    await settle();
    same(view.colours, ['#4FA3C7', '#FF0000']);
    assert.ok(view.on && view.shapes === 1 && sent.length === 1, 'without asking the engine again');
});

test('an answer for a model that has gone is not shown', async () => {
    const { $, view } = driveCard({ material_preview: LOOK });
    $('btnMaterialsShow').fire('click');
    $('stateBadge').textContent = 'state #2';
    await settle();
    assert.equal(view.on, null);
    assert.ok($('materialsResult').classList.contains('hidden'));
});

test('another look put on in the view sets the button back', async () => {
    const { $, window } = driveCard({ material_preview: LOOK });
    $('btnMaterialsShow').fire('click');
    await settle();
    window.viewer.hideParts();
    assert.equal($('btnMaterialsShow').textContent, 'Show the parts');
});

test('a wrong number is said before anything is asked', () => {
    const { $, sent, type } = driveCard();
    type('Skin: Thickness (mm)', '0.1');
    $('btnMaterialsSave').fire('click');
    assert.match($('materialsError').textContent, /thickness for the skin from 0\.6 to 10 mm/);
    assert.equal(sent.length, 0);
});

test('save sends the choices and says what to do in the slicer; cancel says nothing', async () => {
    let cancel = false;
    const { $, sent, type } = driveCard({ export_materials: () => (cancel ? { success: false, canceled: true }
        : { success: true, filename: 'ball.3mf', materials: FOUND, parts: [{ name: 'Skin (TPU)', filament: 1 }], advice: ['Turn on Use beam interlocking.'] }) });
    type('Skin: Material', 'TPU');
    type('Skin: Nozzle (mm)', '0.4');
    type('Inside: Infill (%)', '15');
    $('btnMaterialsSave').fire('click');
    await settle();
    same([sent[0][1][0].material, sent[0][1][0].nozzle_mm, sent[0][2].infill, sent[0][5]], ['TPU', 0.4, 15, true]);
    assert.match($('materialsResult').textContent, /Saved ball\.3mf.*Use beam interlocking/);
    cancel = true;
    $('btnMaterialsSave').fire('click');
    await settle();
    assert.equal($('materialsError').textContent, '');
});

test('a refusal is said in the card; with no model everything rests', async () => {
    const { $, state, window, box } = driveCard({ material_preview: () => ({ success: false, error: 'This model is not a closed solid. Press Repair first.' }) });
    $('btnMaterialsShow').fire('click');
    await settle();
    assert.match($('materialsError').textContent, /not a closed solid/);
    state.hasModel = false;
    window.meshwrightMaterials.refresh(null);
    for (const id of ['btnMaterialsShow', 'btnMaterialsSave', 'btnMaterialsAdd', 'btnMaterialsOutside']) assert.equal($(id).disabled, true, id);
    assert.equal(box('Skin: Material').disabled, true);
    assert.equal($('materialsState').textContent, 'Open a model first.');
});

test('fur follows the model transform, keeps the body visible and releases its instances', () => {
    const viewer = viewerWithModel();
    const area = { roots: [[1, 2, 3]], tips: [[4, 6, 3]], root: 1.2, tip: 0.4, colour: '#975d3b' };
    let hidden = false, disposed = false;
    assert.equal(viewer.showFur([area], () => { hidden = true; }), true);
    assert.equal(viewer.mesh.material, viewer.materials.shaded);
    const brush = viewer.parts.group.children[0];
    brush.addEventListener('dispose', () => { disposed = true; });
    const matrix = new THREE.Matrix4();
    brush.getMatrixAt(0, matrix);
    for (const [y, point] of [[-0.5, area.roots[0]], [0.5, area.tips[0]]]) {
        const got = brush.localToWorld(new THREE.Vector3(0, y, 0).applyMatrix4(matrix));
        assert.ok(got.distanceTo(viewer.toViewer(point)) < 1e-5);
    }
    viewer.hideParts();
    assert.ok(hidden && disposed);
    assert.equal(viewer.modelGroup.children.length, 1);
});

test('bridge hair shows the wall in print view and bends only the cut preview', () => {
    const viewer = viewerWithModel();
    const area = { roots: [[0, 0, 1]], tips: [[12, 0, 1]], wall: [[12, -1, 0], [13, 1, 2]],
        width: 0.45, height: 0.2, colour: '#82451d' };
    const before = JSON.stringify(area);
    viewer.showFur([area]);
    const [wall, bars] = viewer.parts.group.children;
    assert.ok(wall.material.transparent && wall.material.opacity < 1);
    assert.equal(wall.position.x, 12.5);
    assert.equal(bars.geometry.parameters.depth, 0.2);
    assert.equal(bars.geometry.parameters.width, 0.45);
    const matrix = new THREE.Matrix4();
    bars.getMatrixAt(0, matrix);
    assert.ok(new THREE.Vector3(0, 0.5, 0).applyMatrix4(matrix).distanceTo(new THREE.Vector3(12, 0, 1)) < 1e-6);
    viewer.showFur([area], null, true);
    assert.equal(viewer.parts.group.children.length, 1);
    const [cut] = viewer.parts.group.children;
    assert.ok(cut.count > 1);
    let end = new THREE.Vector3(0, 0, 1);
    let length = 0;
    for (let i = 0; i < cut.count; i++) {
        cut.getMatrixAt(i, matrix);
        const start = new THREE.Vector3(0, -0.5, 0).applyMatrix4(matrix);
        assert.ok(end.distanceTo(start) < 1e-5);
        end = new THREE.Vector3(0, 0.5, 0).applyMatrix4(matrix);
        length += end.distanceTo(start);
    }
    assert.ok(end.z < 1 && end.x < 12);
    assert.ok(Math.abs(length - 12) < 1e-5);
    assert.equal(JSON.stringify(area), before);
    viewer.hideParts();
});

test('fuzzy overlay uses the selected triangles and the body transform', () => {
    const viewer = viewerWithModel();
    const area = { ...SHAPE[0], fuzzy: true, unit_mm: 10 };
    assert.ok(viewer.showFur([area]));
    const [surface] = viewer.parts.group.children;
    assert.equal(surface.geometry.index.count, 3);
    const p = new THREE.Vector3().fromBufferAttribute(surface.geometry.getAttribute('position'), 0);
    assert.ok(surface.localToWorld(p).distanceTo(viewer.toViewer([1, 2, 3])) < 1e-6);
    const shader = { ...THREE.ShaderLib.standard, uniforms: {} };
    surface.material.onBeforeCompile(shader);
    assert.equal(shader.uniforms.furScale.value, 50);
    assert.match(shader.vertexShader, /furPosition = position/);
    assert.match(shader.fragmentShader, /vec3 grain/);
    assert.equal(viewer.mesh.material, viewer.materials.shaded);
    viewer.hideParts();
    assert.equal(viewer.modelGroup.children.length, 1);
});
