/*
 * The colour of the mesh lines (Wire) in ui/js/viewer.js, run against the shipped
 * Three.js bundle: what a kept choice means, and that a change reaches the lines on
 * screen, lines built later, and those of a tab that was put away.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const read = file => fs.readFileSync(path.join(__dirname, '../ui', file), 'utf8');
const shipped = { window: {} };
shipped.self = shipped.window;
vm.runInNewContext(read('vendor/three.bundle.min.js'), shipped);
const THREE = shipped.window.THREE;
const context = vm.createContext({ THREE, console, window: {}, document: { addEventListener() {} } });
vm.runInContext(read('js/viewer.js')
    + '\nglobalThis.out = { Viewer: ModelViewer, name: wireColourName, swatch: wireSwatch, names: Object.keys(WIRE_LOOKS) };', context);
const { Viewer, name, swatch, names } = context.out;

function makeViewer() {
    const viewer = Object.create(Viewer.prototype);
    viewer.modelGroup = new THREE.Group();
    viewer.mesh = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1));
    viewer.wire = null;
    viewer.showWire = false;
    viewer.requestRender = () => { viewer.asked = true; };
    return viewer;
}
const drawn = viewer => `#${viewer.wire.material.color.getHexString()}`;

test('a kept colour is used, and anything unknown is grey', () => {
    for (const n of names) assert.equal(name(n), n);
    for (const bad of [null, undefined, '', 'purple', 'White', 'toString', '__proto__', 3, {}]) assert.equal(name(bad), 'grey');
});

test('every colour in the toolbar is one the viewer knows, and the other way round', () => {
    const group = read('index.html').match(/id="wireColours"[\s\S]*?<\/div>/)[0];
    assert.deepEqual([...group.matchAll(/value="(\w+)"/g)].map(m => m[1]), [...names]);
    assert.equal(new Set(names.map(swatch)).size, names.length, 'no two look the same');
});

test('grey is exactly the lines as they always were', () => {
    const viewer = makeViewer();
    viewer.toggleWire();
    const m = viewer.wire.material;
    assert.equal(m.color.getHex(THREE.LinearSRGBColorSpace), 0x6b7280);
    assert.equal(m.opacity, 0.35);
    assert.equal(m.toneMapped, true);
});

test('a change shows at once on the same lines, and asks for a new picture', () => {
    const viewer = makeViewer();
    viewer.toggleWire();
    const lines = viewer.wire;
    viewer.asked = false;
    assert.equal(viewer.setWireColour('red'), 'red');
    assert.equal(viewer.wire, lines, 'the lines are not built again');
    assert.equal(drawn(viewer), swatch('red'));
    assert.equal(viewer.asked, true);
    assert.equal(viewer.setWireColour('nonsense'), 'grey');
    assert.equal(drawn(viewer), swatch('grey'));
});

test('a colour chosen before the lines are on is used when they are built', () => {
    const viewer = makeViewer();
    viewer.setWireColour('black');
    viewer.toggleWire();
    assert.equal(drawn(viewer), '#000000');
});

test('a tab put away with other lines comes back in the colour chosen since', () => {
    const viewer = makeViewer();
    const away = makeViewer();
    away.toggleWire();
    Object.assign(viewer, { scene: new THREE.Scene(), materials: { pbr: {}, shaded: new THREE.MeshBasicMaterial() },
        mode: 'shaded', showWire: true, clear() {}, clearTextures() {}, paintActive: () => false, sizeStage() {}, worldSphere() {} });
    viewer.setWireColour('green');
    assert.equal(viewer.attachModel({ mesh: away.mesh, wire: away.wire, modelGroup: away.modelGroup, pbr: {} }), true);
    assert.equal(drawn(viewer), swatch('green'));
});
