/*
 * Models kept on the graphics card for tabs not on screen (ui/js/slots.js): which copy
 * a key names, how many are kept and which go first. docs/design/MODEL_TABS.md §4.4–4.5.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../ui/js/slots.js'), 'utf8');
const context = vm.createContext({ window: {}, console });
vm.runInContext(source, context);
const { logic, SlotCache } = context.window.meshwrightSlots;
const same = (actual, expected, msg) => assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected, msg);
const MB = 1024 * 1024;
const GB = 1024 * MB;

/* ---------------------------------------------------------------- the key */
test('a key names one state of the model, drawn at one detail', () => {
    assert.ok(logic.keyMatches([4, null], [4, null]), 'Meshwright chose the detail both times');
    assert.ok(logic.keyMatches([4, 0.25], [4, 0.25]));
    assert.ok(logic.keyMatches([4, 0.25], [4, 0.25 + 1e-12]), 'the same number after a trip through JSON');
    assert.ok(!logic.keyMatches([4, null], [5, null]), 'another state: an undo, a repair');
    assert.ok(!logic.keyMatches([4, 0.25], [4, 0.5]), 'the same state at another detail');
    assert.ok(!logic.keyMatches([4, null], [4, 1.0]), 'chosen by Meshwright is not the same as 100 %');
    assert.ok(!logic.keyMatches(null, [4, null]), 'no copy kept');
    assert.ok(!logic.keyMatches([4], [4, null]));
    assert.ok(!logic.keyMatches(['x', null], ['x', null]), 'not a state number');
});

/* ---------------------------------------------------------------- how many */
test('the computer\'s memory sets how many models the graphics card keeps', () => {
    // §4.4: 8 GB keeps 2 including the one on screen, more keeps 3.
    same(logic.limits(7.8 * GB), { slots: 1, bytes: 384 * MB }, 'Windows reports 7.8 GB for 8');
    same(logic.limits(15.9 * GB), { slots: 2, bytes: 768 * MB });
    same(logic.limits(96 * GB), { slots: 2, bytes: 1536 * MB });
    same(logic.limits(0), { slots: 2, bytes: 768 * MB }, 'not known yet');
});

test('the oldest go first, until the rest fit in number and size', () => {
    const limits = { slots: 2, bytes: 300 };
    same(logic.plan([{ id: 'a', bytes: 100 }, { id: 'b', bytes: 100 }], limits), []);
    same(logic.plan([{ id: 'a', bytes: 100 }, { id: 'b', bytes: 100 }, { id: 'c', bytes: 100 }], limits), ['a']);
    same(logic.plan([{ id: 'a', bytes: 250 }, { id: 'b', bytes: 100 }], limits), ['a'], 'too big together');
    same(logic.plan([{ id: 'a', bytes: 400 }], limits), [], 'one big model alone is still kept');
    same(logic.plan([{ id: 'a', bytes: 700 }], limits), ['a'], 'but not one over twice the budget');
    same(logic.plan([], limits), []);
    same(logic.plan([{ id: 'a', bytes: 1 }], { slots: 0, bytes: 300 }), ['a'], 'no slots at all');
});

/* ---------------------------------------------------------------- the cache */
function cache(limits) {
    const freed = [];
    const c = new SlotCache({ limits, dispose: s => freed.push(s.name) });
    return { c, freed };
}

test('a tab left keeps its model; switching back takes it out again', () => {
    const { c, freed } = cache({ slots: 2, bytes: 1000 });
    assert.ok(c.put('t1', [3, null], { name: 'a@3' }, 100));
    same(c.peek('t1').key, [3, null], 'the key is sent with the switch');
    const back = c.take('t1', [3, null]);
    assert.equal(back.name, 'a@3');
    assert.equal(c.peek('t1'), null, 'on screen now, so no longer kept');
    same(freed, [], 'nothing freed: it is on screen');
});

test('a copy that is not the model\'s state any more is not put back', () => {
    const { c } = cache({ slots: 2, bytes: 1000 });
    c.put('t1', [3, null], { name: 'a@3' }, 100);
    assert.equal(c.take('t1', [4, null]), null);
    assert.ok(c.peek('t1'), 'still kept until the page lets it go');
    assert.ok(c.drop('t1'));
    assert.equal(c.peek('t1'), null);
});

test('one copy per tab: leaving it again replaces the old one', () => {
    const { c, freed } = cache({ slots: 2, bytes: 1000 });
    c.put('t1', [3, null], { name: 'a@3' }, 100);
    c.put('t1', [5, null], { name: 'a@5' }, 100);
    same(freed, ['a@3']);
    same(c.stats(), { count: 1, bytes: 100, tabs: ['t1'] });
});

test('past the limit the least recently left goes, and is freed', () => {
    const { c, freed } = cache({ slots: 2, bytes: 1000 });
    c.put('t1', [1, null], { name: 'a' }, 100);
    c.put('t2', [1, null], { name: 'b' }, 100);
    c.put('t3', [1, null], { name: 'c' }, 100);
    same(freed, ['a']);
    same(c.stats().tabs, ['t2', 't3']);
    // Shown and left again, t2 is now the most recent.
    const b = c.take('t2', [1, null]);
    c.put('t2', [1, null], b, 100);
    c.put('t4', [1, null], { name: 'd' }, 100);
    same(freed, ['a', 'c']);
    same(c.stats().tabs, ['t2', 't4']);
});

test('the size budget lets go of the oldest too', () => {
    const { c, freed } = cache({ slots: 3, bytes: 500 });
    c.put('t1', [1, null], { name: 'a' }, 300);
    c.put('t2', [1, null], { name: 'b' }, 300);
    same(freed, ['a']);
    assert.ok(c.put('t3', [1, null], { name: 'huge' }, 800), 'alone it is kept even over the budget');
    same(freed, ['a', 'b']);
    assert.ok(!c.put('t4', [1, null], { name: 'far too big' }, 1200), 'over twice the budget: not kept');
    same(freed, ['a', 'b', 'huge', 'far too big']);
});

test('a copy with no key (turned or moved on screen) is never kept', () => {
    const { c, freed } = cache({ slots: 2, bytes: 1000 });
    assert.ok(!c.put('t1', null, { name: 'turned' }, 100));
    same(freed, ['turned']);
    assert.equal(c.peek('t1'), null);
});

test('a lost graphics card, a closed tab or fewer slots let go of what is kept', () => {
    const { c, freed } = cache({ slots: 3, bytes: 1000 });
    c.put('t1', [1, null], { name: 'a' }, 100);
    c.put('t2', [1, null], { name: 'b' }, 100);
    c.put('t3', [1, null], { name: 'c' }, 100);
    c.drop('t2');
    same(freed, ['b']);
    c.setLimits({ slots: 1, bytes: 1000 });
    same(freed, ['b', 'a']);
    c.clear();
    same(freed, ['b', 'a', 'c']);
    same(c.stats(), { count: 0, bytes: 0, tabs: [] });
});

test('a slot that fails to free does not stop the rest', () => {
    const c = new SlotCache({ limits: { slots: 1, bytes: 1000 }, dispose: () => { throw new Error('gone'); } });
    const warn = console.warn;
    console.warn = () => {};
    try {
        c.put('t1', [1, null], {}, 1);
        c.put('t2', [1, null], {}, 1);
        same(c.stats().tabs, ['t2']);
    } finally {
        console.warn = warn;
    }
});

/* ---------------------------------------------------------------- the viewer's side */
// The bundle the window really loads, and viewer.js itself, without a graphics card:
// taking a model off the screen and putting it back moves objects, it draws nothing.
const shipped = { window: {} };
shipped.self = shipped.window;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../ui/vendor/three.bundle.min.js'), 'utf8'), shipped);
const THREE = shipped.window.THREE;
const vctx = vm.createContext({ THREE, console: { warn() {} }, window: {}, document: { addEventListener() {} } });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8') +
    '\nglobalThis.Viewer = ModelViewer;', vctx);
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
    v.materials = {
        shaded: new THREE.MeshStandardMaterial(), pbr: new THREE.MeshStandardMaterial(),
        albedo: new THREE.MeshBasicMaterial(), normal_map: new THREE.MeshBasicMaterial(),
        shells: new THREE.MeshStandardMaterial({ vertexColors: true }),
        paint: new THREE.MeshStandardMaterial({ vertexColors: true }),
    };
    return v;
}

function box(size) {
    const g = new THREE.BoxGeometry(size, size, size).toNonIndexed();
    const pos = g.getAttribute('position').array;
    const faces = new Uint32Array(pos.length / 3).map((_, i) => i);
    return { vertices: new Float32Array(pos).buffer, faces: faces.buffer, boundary_edges: new Uint32Array([0, 1]).buffer };
}

function disposed(obj) {
    let n = 0;
    obj.addEventListener('dispose', () => { n++; });
    return () => n;
}

test('a model taken off the screen keeps everything, and comes back as it was', () => {
    const v = bareViewer();
    v.loadGeometry(box(10), [12], { gpuKey: [3, null], detail: { fraction: 1 }, fresh: true });
    const mesh = v.mesh, group = v.modelGroup;
    const albedo = new THREE.Texture(), normal = new THREE.Texture();
    v.materials.pbr.map = albedo; v.materials.albedo.map = albedo; v.materials.pbr.normalMap = normal;
    v.materials.pbr.roughness = 1.0;
    const meshGone = disposed(mesh.geometry), albedoGone = disposed(albedo);

    const slot = v.detachModel();
    same(slot.key, [3, null]);
    assert.equal(slot.detail.fraction, 1);
    assert.ok(slot.bytes > 0, 'its size is estimated');
    assert.equal(v.mesh, null, 'the viewer is empty');
    assert.ok(!v.scene.children.includes(group), 'and the scene with it');
    assert.equal(v.materials.pbr.map, null, 'the shared materials hold none of its maps');
    assert.equal(v.materials.albedo.map, null);
    assert.equal(v.materials.pbr.roughness, 0.5);
    assert.equal(meshGone(), 0, 'nothing freed');

    // Another model is drawn and freed meanwhile; the kept one is not touched.
    v.loadGeometry(box(50), null, { gpuKey: [9, null], fresh: true });
    const other = v.mesh, otherGone = disposed(other.geometry);
    v.clearTextures();
    assert.equal(albedoGone(), 0, 'the viewer\'s own clearing cannot free a kept map');

    assert.ok(v.attachModel(slot));
    assert.equal(v.mesh, mesh, 'the very same geometry: nothing rebuilt');
    assert.ok(v.scene.children.includes(group));
    assert.equal(v.materials.pbr.map, albedo);
    assert.equal(v.materials.albedo.map, albedo, 'shared between two materials as before');
    assert.equal(v.materials.pbr.normalMap, normal);
    assert.equal(v.materials.pbr.roughness, 1.0);
    same(v.drawn.key, [3, null]);
    same(v.shellFaceCounts, [12]);
    assert.equal(otherGone(), 1, 'what was on screen is freed');
    assert.equal(v.grid.userData.size, 100, 'the plate is sized for this model again');
});

test('a kept model, let go, frees its geometry and each map once', () => {
    const v = bareViewer();
    v.loadGeometry(box(10), null, { gpuKey: [1, 0.5], fresh: true });
    v.buildWire();
    const tex = new THREE.Texture();
    v.materials.pbr.map = tex; v.materials.albedo.map = tex;
    const meshGone = disposed(v.mesh.geometry), wireGone = disposed(v.wire.geometry);
    const edgesGone = disposed(v.edgeLines.geometry), texGone = disposed(tex);
    const slot = v.detachModel();
    Viewer.disposeSlot(slot);
    same([meshGone(), wireGone(), edgesGone(), texGone()], [1, 1, 1, 1]);
    assert.equal(slot.mesh, null);
});

test('a model turned or moved on screen is not kept under the engine\'s key', () => {
    const v = bareViewer();
    v.loadGeometry(box(10), null, { gpuKey: [2, null], fresh: true });
    v.rotateModel('z', 90);
    const slot = v.detachModel();
    assert.equal(slot.key, null, 'its triangles are not the copy the engine sent');
    assert.ok(slot.modelGroup.quaternion.equals(new THREE.Quaternion()), 'an unsent turn is dropped, as before tabs');

    v.loadGeometry(box(10), null, { fresh: true });
    assert.equal(v.detachModel().key, null, 'a copy drawn without a key is never reused');
    assert.equal(v.detachModel(), null, 'nothing on screen: nothing to keep');
});

test('a tab left in the Printed view comes back in it, with its own bands', () => {
    const v = bareViewer();
    const g = box(10);
    const count = new Float32Array(g.vertices).length / 3;
    const slots = new Uint8Array(count).fill(1);
    v.loadGeometry({ ...g, paint_slots: slots }, null, { gpuKey: [3, null], fresh: true });
    v.showPaint([{ slot: 1, hex: '#808080' }]);
    const bands = [{ slot: 1, pattern: ['#ff0000', '#0000ff'] }];
    v.showPrinted({ bands, layer_mm: 0.12, first_layer_mm: 0.2, mm_per_unit: 1, distance_mm: 600 });
    const mine = v.printedLook.material;
    const slot = v.detachModel();
    assert.equal(v.printed, null, 'the empty viewer shows nothing in Printed');

    // Another model, painted and shown plain, meanwhile.
    const other = box(20);
    v.loadGeometry({ ...other, paint_slots: new Uint8Array(new Float32Array(other.vertices).length / 3).fill(2) }, null,
        { gpuKey: [9, null], fresh: true });
    v.showPaint([{ slot: 2, hex: '#00ff00' }]);
    assert.equal(v.mesh.material, v.materials.paint);

    assert.ok(v.attachModel(slot));
    assert.equal(v.mesh.material, mine, 'back in Printed');
    assert.equal(v.mesh.geometry.getAttribute('paintSlot').array, slots);
    const data = v.printedLook.texture.image.data;
    assert.equal(data[1 * 12 * 4], 2, 'its own bands are in the texture again');
});
