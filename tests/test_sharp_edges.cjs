/* The light on the model: hard at a sharp edge, smooth over a rounded surface.
   One normal per corner smeared light round every edge, so raised letters looked melted. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const shipped = { window: {} };
shipped.self = shipped.window;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../ui/vendor/three.bundle.min.js'), 'utf8'), shipped);
const THREE = shipped.window.THREE;
const context = vm.createContext({ THREE, console: { warn() {} }, window: {}, document: { addEventListener() {} } });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8') +
    '\nglobalThis.Viewer = ModelViewer;', context);
const Viewer = context.Viewer;

const CUBE = new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 0, 0, 1, 1, 0, 1, 1, 1, 1, 0, 1, 1]);
const CUBE_FACES = new Uint32Array([0, 2, 1, 0, 3, 2, 4, 5, 6, 4, 6, 7, 0, 1, 5, 0, 5, 4,
    1, 2, 6, 1, 6, 5, 2, 3, 7, 2, 7, 6, 3, 0, 4, 3, 4, 7]);

const faceNormal = (verts, faces, f) => {
    const p = i => new THREE.Vector3().fromArray(verts, faces[f * 3 + i] * 3);
    const a = p(0);
    return p(1).sub(a).cross(p(2).sub(a)).normalize();
};

// A wall of `sides` flat strips round a circle, without ends.
const tube = (sides) => {
    const verts = [], faces = [];
    for (let i = 0; i < sides; i++) {
        const t = i / sides * 2 * Math.PI;
        verts.push(Math.cos(t), Math.sin(t), 0, Math.cos(t), Math.sin(t), 1);
    }
    for (let i = 0; i < sides; i++) {
        const a = i * 2, b = ((i + 1) % sides) * 2;
        faces.push(a, b, b + 1, a, b + 1, a + 1);
    }
    return [new Float32Array(verts), new Uint32Array(faces)];
};

test('every corner of a cube is lit by its own side only', () => {
    const lit = Viewer.creased(CUBE, CUBE_FACES);
    assert.equal(lit.from.length, 16);              // three sides meet at each of 8 corners
    const verts = Viewer.grown(CUBE, lit.from, 3);
    assert.equal(lit.normals.length, verts.length);
    for (let f = 0; f < 12; f++) {
        const n = faceNormal(verts, lit.faces, f);
        for (let k = 0; k < 3; k++) {
            const at = new THREE.Vector3().fromArray(lit.normals, lit.faces[f * 3 + k] * 3);
            assert.ok(at.dot(n) > 0.9999, `side ${f}, corner ${k}`);
        }
    }
});

test('the faces keep their order and places, and the old corners their numbers', () => {
    const before = CUBE_FACES.slice();
    const lit = Viewer.creased(CUBE, CUBE_FACES);
    assert.deepEqual(Array.from(CUBE_FACES), Array.from(before));       // the array given is not written to
    lit.faces.forEach((v, c) => assert.equal(v < 8 ? v : lit.from[v - 8], before[c]));
});

test('a rounded surface stays smooth and costs no new corners', () => {
    const [verts, faces] = tube(24);                // 15 degrees a step
    const lit = Viewer.creased(verts, faces);
    assert.equal(lit.from.length, 0);
    assert.equal(lit.faces, faces);
    for (let v = 0; v < verts.length; v += 3) {
        const out = verts[v] * lit.normals[v] + verts[v + 1] * lit.normals[v + 1];
        assert.ok(out > 0.99);
    }
});

test('a tube with few sides shows them', () => {
    const [verts, faces] = tube(6);                 // 60 degrees a step
    assert.equal(Viewer.creased(verts, faces).from.length, 12);
});

test('faces without any area neither break the light nor add corners', () => {
    const faces = new Uint32Array([...CUBE_FACES, 0, 0, 1, 2, 2, 2]);
    const lit = Viewer.creased(CUBE, faces);
    assert.equal(lit.from.length, 16);
    assert.ok(lit.normals.every(Number.isFinite));
    assert.deepEqual(Array.from(lit.faces.slice(36)), [0, 0, 1, 2, 2, 2]);
});

test('colours and picture places go to the new corners with them', () => {
    const lit = Viewer.creased(CUBE, CUBE_FACES);
    const slots = Viewer.grown(Uint8Array.from([0, 1, 2, 3, 4, 5, 6, 7]), lit.from, 1);
    assert.equal(slots.length, 24);
    lit.from.forEach((v, i) => assert.equal(slots[8 + i], v));
    const uv = Viewer.grown(Float32Array.from({ length: 16 }, (_, i) => i), lit.from, 2);
    lit.from.forEach((v, i) => assert.deepEqual([uv[16 + i * 2], uv[17 + i * 2]], [v * 2, v * 2 + 1]));
});

test('a model opened in the viewer has its sharp edges and all its own data', () => {
    const viewer = Object.create(Viewer.prototype);
    Object.assign(viewer, {
        mesh: null, shapeBox: null, mode: 'shaded', materials: { shaded: new THREE.MeshStandardMaterial() },
        scene: new THREE.Scene(), requestRender() {}, clear() {}, clearTextures() {}, paintActive: () => false,
        placeDrawnCuts() {}, fit() {},
    });
    viewer.loadGeometry({
        vertices: CUBE.slice(), faces: CUBE_FACES.slice(), boundary_edges: new Uint32Array(0),
        paint_slots: Uint8Array.from([0, 1, 2, 3, 4, 5, 6, 7]),
        uvs: Float32Array.from({ length: 16 }, (_, i) => i / 16),
    });
    const g = viewer.mesh.geometry;
    for (const [name, width] of [['position', 3], ['normal', 3], ['uv', 2]]) {
        assert.equal(g.getAttribute(name).array.length, 24 * width, name);
    }
    assert.equal(viewer.paintSlots.length, 24);
    const index = g.getIndex().array, pos = g.getAttribute('position').array, nor = g.getAttribute('normal').array;
    for (let f = 0; f < 12; f++) {                  // turned upright with the model
        const n = faceNormal(pos, index, f);
        assert.ok(new THREE.Vector3().fromArray(nor, index[f * 3] * 3).dot(n) > 0.9999);
    }
});

test('a corner thousands of flat faces share with a wall is not smeared', () => {
    // A cut face closed as one fan from corner 0, and a wall standing on two of its edges there.
    const sides = 3000, verts = [0, 0, 0], faces = [];
    for (let i = 0; i <= sides; i++) {
        const t = i / sides * Math.PI / 2;
        verts.push(Math.cos(t), Math.sin(t), 0);
    }
    for (let i = 1; i <= sides; i++) faces.push(0, i, i + 1);
    const up = verts.length / 3;
    verts.push(0, 0, 1, 1, 0, 1);
    faces.push(0, up + 1, 1, 0, up, up + 1);        // faces -y or +y, square to the fan
    const v = new Float32Array(verts), f = new Uint32Array(faces);
    const lit = Viewer.creased(v, f), grown = Viewer.grown(v, lit.from, 3);
    assert.equal(lit.normals.length, grown.length);
    for (let face = 0; face < f.length / 3; face++) {
        const n = faceNormal(grown, lit.faces, face);
        for (let k = 0; k < 3; k++) {
            const at = new THREE.Vector3().fromArray(lit.normals, lit.faces[face * 3 + k] * 3);
            assert.ok(at.dot(n) > 0.999, `face ${face}, corner ${k}`);
        }
    }
});
