/* A model with no texture that was re-baked has a normal map and nothing else. The view
   shows it in full PBR, where the normal map is read, and the model keeps its own grey:
   with no colour map the PBR material's white would light up the model instead. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const shipped = { window: {} };
shipped.self = shipped.window;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../ui/vendor/three.bundle.min.js'), 'utf8'), shipped);
// No pictures can be decoded here: a loader that hands back an empty texture stands in.
const THREE = Object.assign({}, shipped.window.THREE, {
    TextureLoader: class { load() { return new shipped.window.THREE.Texture(); } },
});
const context = vm.createContext({ THREE, console: { warn() {} }, window: {}, document: { addEventListener() {} } });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8') +
    '\nglobalThis.Viewer = ModelViewer;', context);
const Viewer = context.Viewer;

function viewer() {
    const v = Object.create(Viewer.prototype);
    const basic = () => new THREE.MeshBasicMaterial({ color: 0xffffff });
    v.materials = {
        shaded: new THREE.MeshStandardMaterial({ color: 0x336699 }),
        pbr: new THREE.MeshStandardMaterial({ color: 0xffffff }),
        albedo: basic(), normal_map: basic(), roughness_map: basic(), metallic_map: basic(), ao_map: basic(), height_map: basic(),
    };
    v.mode = 'pbr';
    v.mesh = null;
    v.displaceMm = 0;
    return v;
}

test('a normal map alone is shown on the model in its own grey', () => {
    const v = viewer();
    v.applyPBRTextures({ albedo: null, normal: 'data:image/png;base64,AAAA' });
    assert.ok(v.materials.pbr.normalMap, 'the normal map is on the PBR material');
    assert.equal(v.materials.pbr.map, null);
    assert.equal(v.materials.pbr.color.getHex(), v.materials.shaded.color.getHex());
});

test('a colour map is shown as it is, on white', () => {
    const v = viewer();
    v.applyPBRTextures({ albedo: null, normal: 'data:image/png;base64,AAAA' });
    v.applyPBRTextures({ albedo: 'data:image/png;base64,AAAA', normal: 'data:image/png;base64,AAAA' });
    assert.ok(v.materials.pbr.map);
    assert.equal(v.materials.pbr.color.getHex(), 0xffffff);
});
