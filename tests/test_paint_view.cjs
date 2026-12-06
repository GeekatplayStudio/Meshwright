/*
 * The filament paint view in ui/js/viewer.js, run against the shipped Three.js bundle.
 *
 * Three display states share one mesh — a shading mode, the piece overlay, and the
 * filament paint — and both overlays write the same 'color' buffer. These tests hold
 * the rules between them: pieces win while they are up, paint comes back when they
 * are put away, a reload never shows the previous model's colours, and a swatch is
 * converted from sRGB the way the renderer expects.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const shipped = { window: {} };
shipped.self = shipped.window;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../ui/vendor/three.bundle.min.js'), 'utf8'), shipped);
const THREE = shipped.window.THREE;
const source = fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8');
const context = vm.createContext({ THREE, console: { warn() {} }, window: {}, document: { addEventListener() {} } });
vm.runInContext(source + '\nglobalThis.Viewer = ModelViewer;', context);
const Viewer = context.Viewer;

function makeViewer() {
    const viewer = Object.create(Viewer.prototype);
    viewer.scene = new THREE.Scene();
    viewer.mode = 'shaded';
    viewer.showWire = false;
    viewer.showEdges = true;
    viewer.paintSlots = null;
    viewer.paintColours = null;
    viewer.paintKey = '';
    viewer.paintMode = false;
    const standard = () => new THREE.MeshStandardMaterial();
    viewer.materials = {
        shaded: standard(), clay: standard(), pbr: standard(),
        shells: new THREE.MeshStandardMaterial({ vertexColors: true }),
        paint: new THREE.MeshStandardMaterial({ vertexColors: true }),
    };
    viewer.fit = () => {};
    return viewer;
}

// Two separate triangles: piece 0 is filament 1, piece 1 is filament 2.
function preview(slots) {
    return {
        vertices: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 5, 0, 0, 6, 0, 0, 5, 1, 0]).buffer,
        faces: new Uint32Array([0, 1, 2, 3, 4, 5]).buffer,
        boundary_edges: new Uint32Array([]).buffer,
        uvs: null,
        paint_slots: slots,
    };
}
const PALETTE = [{ slot: 1, hex: '#FF0000', name: 'red' }, { slot: 2, hex: '#808080', name: 'grey' }];
const colourOf = (viewer, v) => {
    const c = viewer.mesh.geometry.getAttribute('color');
    return [c.getX(v), c.getY(v), c.getZ(v)];
};

test('the real viewer has a vertex-colour material for the paint', () => {
    assert.match(source, /paint:\s*new THREE\.MeshStandardMaterial\(\{\s*vertexColors:\s*true/);
});

test('showPaint colours each vertex by its slot, converted from sRGB to linear', () => {
    const viewer = makeViewer();
    viewer.loadGeometry(preview(new Uint8Array([1, 1, 1, 2, 2, 2])), [1, 1]);
    assert.equal(viewer.hasPaint(), true);
    assert.equal(viewer.showPaint(PALETTE), true);
    assert.equal(viewer.mesh.material, viewer.materials.paint);
    assert.deepEqual(colourOf(viewer, 0), [1, 0, 0]);
    const grey = colourOf(viewer, 4);
    // sRGB 0x80 is about 0.216 in linear light, not 0.5.
    assert.ok(Math.abs(grey[0] - 0.2158) < 0.002, `grey came out as ${grey[0]}`);
    assert.equal(viewer.needsRender, true);
});

test('pieces win while they are up, and the paint comes back when they are put away', () => {
    const viewer = makeViewer();
    viewer.loadGeometry(preview(new Uint8Array([1, 1, 1, 2, 2, 2])), [1, 1]);
    viewer.showPaint(PALETTE);
    viewer.showShells(new Set([0]));
    assert.equal(viewer.mesh.material, viewer.materials.shells);
    // Asking for paint while the pieces are up remembers it but does not take over.
    assert.equal(viewer.showPaint(PALETTE), false);
    assert.equal(viewer.mesh.material, viewer.materials.shells);
    viewer.hideShells();
    assert.equal(viewer.mesh.material, viewer.materials.paint);
    // The buffer held piece colours a moment ago; it must hold the paint again.
    assert.deepEqual(colourOf(viewer, 0), [1, 0, 0]);
});

test('a shading mode waits behind the paint and shows once the paint is hidden', () => {
    const viewer = makeViewer();
    viewer.loadGeometry(preview(new Uint8Array([1, 1, 1, 2, 2, 2])), null);
    viewer.showPaint(PALETTE);
    viewer.setMode('clay');
    assert.equal(viewer.mesh.material, viewer.materials.paint);
    viewer.hidePaint();
    assert.equal(viewer.mesh.material, viewer.materials.clay);
    viewer.hideShells();
    assert.equal(viewer.mesh.material, viewer.materials.clay, 'hidden paint must not come back with the pieces');
});

test('a reload drops the old colours, and keeps the paint view for new paint', () => {
    const viewer = makeViewer();
    viewer.loadGeometry(preview(new Uint8Array([1, 1, 1, 2, 2, 2])), null);
    viewer.showPaint(PALETTE);
    // Undo to a state with no paint: plain model, no colour buffer.
    viewer.loadGeometry(preview(null), null);
    assert.equal(viewer.hasPaint(), false);
    assert.equal(viewer.mesh.material, viewer.materials.shaded);
    assert.equal(viewer.mesh.geometry.getAttribute('color'), undefined);
    // Redo: the paint view was still wanted, so it is back without being asked.
    viewer.loadGeometry(preview(new Uint8Array([2, 2, 2, 1, 1, 1])), null);
    assert.equal(viewer.mesh.material, viewer.materials.paint);
    assert.deepEqual(colourOf(viewer, 3), [1, 0, 0]);
});

test('slots that do not match the geometry are left off rather than smeared across it', () => {
    const viewer = makeViewer();
    viewer.loadGeometry(preview(new Uint8Array([1, 2])), null);
    assert.equal(viewer.hasPaint(), false);
    assert.equal(viewer.showPaint(PALETTE), false);
    assert.equal(viewer.mesh.material, viewer.materials.shaded);
});

test('a new palette repaints the same geometry; reset forgets everything', () => {
    const viewer = makeViewer();
    viewer.loadGeometry(preview(new Uint8Array([1, 1, 1, 2, 2, 2])), null);
    viewer.showPaint(PALETTE);
    viewer.showPaint([{ slot: 1, hex: '#0000ff' }, { slot: 2, hex: '#808080' }]);
    assert.deepEqual(colourOf(viewer, 0), [0, 0, 1]);
    viewer.clearTextures = () => {};
    viewer.reset();
    assert.equal(viewer.paintMode, false);
    assert.equal(viewer.paintSlots, null);
    assert.equal(viewer.hasPaint(), false);
});

/* ---------------------------------------------------------------- hand painting
 * The brush sends the engine points in the model's own coordinates — the ones the
 * preview vertices arrive in — so the viewer has to undo everything it does to them
 * on the way to the screen. These tests take a point the engine knows, push it
 * through the viewer the way a click would, and expect the same point back.
 */
const colourSource = fs.readFileSync(path.join(__dirname, '../ui/js/colour.js'), 'utf8');
const colourContext = vm.createContext({ window: {}, document: { addEventListener() {} }, console });
vm.runInContext(colourSource, colourContext);
const logic = colourContext.window.meshwrightColour.logic;

// A model that is not centred and not at the origin, in Z-up engine coordinates,
// so the recentring offset and the quarter turn both matter.
function offsetPreview(extraVertices = 0) {
    const base = [10, 20, 5, 14, 20, 5, 10, 26, 9, 12, 23, 30];
    const verts = base.concat(new Array(extraVertices * 3).fill(0).map((_, i) => base[i % base.length]));
    return {
        vertices: new Float32Array(verts).buffer,
        faces: new Uint32Array([0, 1, 2, 0, 1, 3, 1, 2, 3, 0, 2, 3]).buffer,
        boundary_edges: new Uint32Array([]).buffer,
        uvs: null,
        paint_slots: null,
    };
}

function screenViewer(viewer) {
    // The real materials are all double-sided; the ray has to see the faces from either side.
    for (const m of Object.values(viewer.materials)) m.side = THREE.DoubleSide;
    viewer.renderer = { domElement: { getBoundingClientRect: () => ({ left: 0, top: 0, width: 400, height: 400 }), style: {} } };
    viewer.camera = new THREE.PerspectiveCamera(50, 1, 0.01, 1000);
    viewer.camera.up.set(0, 0, 1);   // these tests look straight up, which the default up would make degenerate
    return viewer;
}

test('toModel turns a viewer point back into the engine coordinates it came from, rotation included', () => {
    const viewer = makeViewer();
    viewer.loadGeometry(offsetPreview(), null);
    const corners = [[10, 20, 5], [14, 20, 5], [10, 26, 9], [12, 23, 30]];
    for (const turn of [0, 0.7]) {
        // An unsaved gizmo rotation turns the group, not the vertices.
        viewer.modelGroup.rotation.set(turn, turn * 0.5, -turn);
        viewer.modelGroup.updateMatrixWorld(true);
        for (const p of corners) {
            const world = viewer.mesh.localToWorld(viewer.toViewer(p));
            const back = viewer.toModel(world);
            back.forEach((v, i) => assert.ok(Math.abs(v - p[i]) < 1e-4, `${p} came back as ${back}`));
        }
    }
});

test('a brush hit under the cursor is reported in model coordinates, on the surface facing the camera', () => {
    const viewer = screenViewer(makeViewer());
    viewer.loadGeometry(offsetPreview(), null);
    // Aim from straight below at the middle of the bottom face (corners 0, 1, 2).
    const centre = [34 / 3, 22, 19 / 3];
    const target = viewer.mesh.localToWorld(viewer.toViewer(centre));
    viewer.camera.position.set(target.x, target.y - 50, target.z);
    viewer.camera.lookAt(target);
    viewer.camera.updateMatrixWorld();
    const hit = viewer.brushHitAt(200, 200);
    assert.ok(hit, 'the ray through the centre should meet the model');
    hit.model.forEach((v, i) => assert.ok(Math.abs(v - centre[i]) < 1e-3, `hit at ${hit.model}, wanted ${centre}`));
    assert.ok(hit.normal.y < -0.8, `the normal should point back down at the camera, got ${hit.normal.toArray()}`);
    assert.equal(viewer.brushHitAt(2, 2), null, 'a corner of the screen is empty space');
});

test('modelSize is the largest side of the model, in model units', () => {
    const viewer = makeViewer();
    viewer.loadGeometry(offsetPreview(), null);
    assert.ok(Math.abs(viewer.modelSize() - 25) < 1e-4, `size ${viewer.modelSize()}`);
});

test('a stroke keeps points a quarter-brush apart, thins past the cap, and never gaps wider than the brush', () => {
    const radius = 1;
    const stroke = { points: [], spacing: radius * 0.25 };
    assert.equal(Viewer.sampleStroke(stroke, [0, 0, 0], radius), true);
    assert.equal(Viewer.sampleStroke(stroke, [0.1, 0, 0], radius), false, 'too close to the last point');
    assert.equal(Viewer.sampleStroke(stroke, [0.3, 0, 0], radius), true);

    // A long stroke: 200 brush-widths of drag in tiny steps.
    const long = { points: [], spacing: radius * 0.25 };
    for (let x = 0; x <= 400; x += 0.01) Viewer.sampleStroke(long, [x, 0, 0], radius);
    assert.ok(long.points.length <= 500, `${long.points.length} points kept`);
    assert.deepEqual(long.points[0], [0, 0, 0], 'the start of the stroke is kept');
    assert.ok(long.points[long.points.length - 1][0] > 399, 'the end of the stroke is kept');
    for (let i = 1; i < long.points.length; i++) {
        const gap = long.points[i][0] - long.points[i - 1][0];
        assert.ok(gap <= radius * 1.05, `gap of ${gap} between points ${i - 1} and ${i}`);
    }

    // A stroke so long that keeping the band solid needs more than the cap stops at the engine's limit.
    const huge = { points: [], spacing: radius * 0.25 };
    for (let x = 0; x <= 5000; x += 0.05) Viewer.sampleStroke(huge, [x, 0, 0], radius);
    assert.ok(huge.points.length <= 2000, `${huge.points.length} points kept`);
});

test('the brush radius is a share of the model, whatever its units', () => {
    assert.ok(Math.abs(logic.brushRadius(2, 0.15) - 0.003) < 1e-12, 'a 0.15-unit model, 2%');
    assert.equal(logic.brushRadius(10, 200), 20);
    assert.equal(logic.brushRadius(50, 100), 15, 'capped at 15%');
    assert.equal(logic.brushRadius(0.1, 100), 0.5, 'at least 0.5%');
    assert.equal(logic.brushRadius('x', 100), 2, 'nonsense falls back to 2%');
    assert.equal(logic.brushRadius(2, 0), 0, 'no model, no radius');
});

test('a colour range becomes the engine\'s `only`, leaving out what does not limit anything', () => {
    const plain = obj => JSON.parse(JSON.stringify(obj));
    assert.deepEqual(plain(logic.rangeOnly({ hueOn: true, hue: [330, 30], sat: [0, 100], bright: [0, 100] })), { hue: [330, 30] });
    assert.deepEqual(plain(logic.rangeOnly({ hueOn: false, hue: [0, 360], sat: [0, 20], bright: [75, 100] })),
        { saturation: [0, 20], brightness: [75, 100] });
    assert.deepEqual(plain(logic.rangeOnly({ hueOn: true, hue: [200, 260], sat: [80, 25], bright: [0, 100] })),
        { hue: [200, 260], saturation: [25, 80] }, 'a reversed pair is put in order');
    assert.equal(logic.rangeOnly({ hueOn: false, hue: [0, 360], sat: [0, 100], bright: [0, 100] }), null);
});

test('the brush limit picks the right `only`, or says what to do instead', () => {
    const plain = obj => JSON.parse(JSON.stringify(obj));
    const range = { hueOn: true, hue: [330, 30], sat: [25, 100], bright: [0, 100] };
    const ctx = { range, swatches: new Set([7, 3]), filaments: 4 };
    assert.deepEqual(plain(logic.brushOnly('all', ctx)), { only: null });
    assert.deepEqual(plain(logic.brushOnly('range', ctx)), { only: { hue: [330, 30], saturation: [25, 100] } });
    assert.deepEqual(plain(logic.brushOnly('swatches', ctx)), { only: { swatches: [3, 7] } });
    assert.deepEqual(plain(logic.brushOnly('f:2', ctx)), { only: { filament: 2 } });
    assert.match(logic.brushOnly('f:9', ctx).problem, /filament is gone/);
    assert.match(logic.brushOnly('swatches', { ...ctx, swatches: new Set() }).problem, /No model colours are selected/);
    assert.match(logic.brushOnly('range', { ...ctx, range: { hueOn: false, hue: [0, 360], sat: [0, 100], bright: [0, 100] } }).problem,
        /every colour/);
});

test('replace colour limits the stroke to the colour being replaced, or says what to choose', () => {
    const plain = v => JSON.parse(JSON.stringify(v));
    assert.deepEqual(plain(logic.replaceOnly(2, 1, 3)), { only: { filament: 2 } });
    assert.deepEqual(plain(logic.replaceOnly(3, 0, 3)), { only: { filament: 3 } }, 'replace with "put back" is fine');
    assert.match(logic.replaceOnly(2, 2, 3).problem, /same colour/);
    assert.match(logic.replaceOnly(0, 1, 3).problem, /Choose the colour to replace/);
    assert.match(logic.replaceOnly(4, 1, 3).problem, /Choose the colour to replace/, 'a filament merged away');
});

test('[ ] and Shift + wheel step the brush size on the slider grid, inside its range', () => {
    assert.equal(logic.brushStep(2, 1), 2.5, 'half a percent while small');
    assert.equal(logic.brushStep(2.5, -1), 2);
    assert.equal(logic.brushStep(3, 1), 4, 'a whole percent once large');
    assert.equal(logic.brushStep(4, -1), 3);
    assert.equal(logic.brushStep(3, -1), 2.5, 'and back down the same way');
    assert.equal(logic.brushStep(15, 1), 15, 'never past the largest');
    assert.equal(logic.brushStep(0.5, -1), 0.5, 'never below the smallest');
    assert.equal(logic.brushStep(7.3, 1), 8.5, 'an odd value lands back on the half-percent grid');
    assert.equal(logic.brushStep(5, 0), 5, 'no direction, no change');
    // Up and down retrace each other, so a key held then released ends where it began.
    for (let p = 0.5; p <= 14; p += 0.5) {      // from 14.5 the step up is cut short at 15
        assert.equal(logic.brushStep(logic.brushStep(p, 1), -1), p, `up then down from ${p}`);
    }
});

test('hue ranges wrap through red and never take in greys; the colour list sorts like a colour wheel', () => {
    assert.equal(logic.inHue(350, 330, 30), true);
    assert.equal(logic.inHue(10, 330, 30), true);
    assert.equal(logic.inHue(180, 330, 30), false);
    assert.equal(logic.inHue(200, 170, 260), true);
    const reds = { hueOn: true, hue: [330, 30], sat: [0, 100], bright: [0, 100] };
    assert.equal(logic.swatchInRange({ hue: 0, saturation: 0, brightness: 50 }, reds), false, 'grey has no hue');
    assert.equal(logic.swatchInRange({ hue: 5, saturation: 80, brightness: 50 }, reds), true);
    const sorted = Array.from(logic.sortSwatches([
        { id: 1, hue: 0, saturation: 2, brightness: 10 },     // black
        { id: 2, hue: 220, saturation: 70, brightness: 60 },  // blue
        { id: 3, hue: 5, saturation: 90, brightness: 40 },    // dark red
        { id: 4, hue: 0, saturation: 3, brightness: 95 },     // white
        { id: 5, hue: 8, saturation: 60, brightness: 90 },    // light red
    ]), s => s.id);
    assert.deepEqual(sorted, [5, 3, 2, 4, 1]);
});

test('one switch shows the filaments once reduced, and the model\'s own colours before that', () => {
    const painted = logic.viewSwitch(true, false);
    assert.equal(painted.enabled, true);
    assert.equal(painted.shows, 'paint');
    assert.match(painted.label, /filament colours/);
    // Painted wins: an own-colour list cannot be there alongside paint, but if it were, paint is what shows.
    assert.equal(logic.viewSwitch(true, true).shows, 'paint');
    const own = logic.viewSwitch(false, true);
    assert.equal(own.enabled, true);
    assert.equal(own.shows, 'own');
    assert.match(own.label, /model's colours/);
    const none = logic.viewSwitch(false, false);
    assert.equal(none.enabled, false);
    assert.equal(none.shows, null);
});

test('opening a file, new paint, or going back to the original colours ticks the switch; nothing else does', () => {
    assert.equal(logic.showsAfter('load', false, false), true, 'a file just opened shows its colours');
    assert.equal(logic.showsAfter('load_model', true, true), true);
    assert.equal(logic.showsAfter('recover', false, false), true);
    assert.equal(logic.showsAfter('reduce_colours', false, true), true, 'new paint shows');
    assert.equal(logic.showsAfter('clear_colours', true, false), true, 'back to the model\'s own colours');
    assert.equal(logic.showsAfter('repair', false, false), false, 'a hidden view stays hidden through a repair');
    assert.equal(logic.showsAfter('brush_colours', true, true), false, 'or a brush stroke');
    assert.equal(logic.showsAfter(undefined, false, false), false);
});

test('a paint result keeps the camera; a load or a changed shape frames the model', () => {
    const viewer = makeViewer();
    let fits = 0;
    viewer.fit = () => { fits++; };
    viewer.loadGeometry(offsetPreview(), null);
    assert.equal(fits, 1, 'a first load frames the model');
    viewer.loadGeometry(offsetPreview(), null, { keepView: true, paintOnly: true });
    assert.equal(fits, 1, 'a brush result leaves the camera alone');
    viewer.loadGeometry(offsetPreview(), null, { keepView: 'same-shape' });
    assert.equal(fits, 1, 'undoing a stroke leaves the camera alone');
    const bigger = offsetPreview();
    bigger.vertices = new Float32Array([0, 0, 0, 40, 0, 0, 0, 40, 0, 0, 0, 40]).buffer;
    viewer.loadGeometry(bigger, null, { keepView: 'same-shape' });
    assert.equal(fits, 2, 'undoing something that changed the size frames it again');
    viewer.loadGeometry(offsetPreview(), null);
    assert.equal(fits, 3, 'anything else frames it as before');
});

test('a paint-only reload keeps the search tree when the triangles are the same, and only then', () => {
    const viewer = screenViewer(makeViewer());
    viewer.loadGeometry(offsetPreview(), null);
    const tree = viewer.pickTree();
    assert.ok(tree, 'the bundle builds a tree');
    // Colour boundaries add duplicate vertices; the faces stay where they were.
    const painted = offsetPreview(4);
    viewer.loadGeometry(painted, null, { keepView: true, paintOnly: true });
    const carried = viewer.mesh.geometry.boundsTree;
    assert.ok(carried && carried !== tree, 'the new geometry has a tree without building one');
    assert.equal(carried.geometry, viewer.mesh.geometry, 'and it describes the new geometry');
    const target = viewer.mesh.localToWorld(viewer.toViewer([34 / 3, 22, 19 / 3]));
    viewer.camera.position.set(target.x, target.y - 50, target.z);
    viewer.camera.lookAt(target);
    const hit = viewer.brushHitAt(200, 200);
    assert.ok(hit && Math.abs(hit.model[2] - 19 / 3) < 1e-3, 'picks still land on the model');

    const moved = offsetPreview();
    moved.vertices = new Float32Array([10, 20, 5, 14, 20, 5, 10, 26, 9, 12, 23, 31]).buffer;
    viewer.loadGeometry(moved, null, { keepView: true, paintOnly: true });
    assert.equal(viewer.mesh.geometry.boundsTree, undefined, 'a moved corner means a fresh tree, built when needed');
});

/* The brush's share of the pointer: it takes a plain left press that lands on the
   model, and nothing else, and it keeps that press from the orbit controls. */
function brushRig(onModel = true) {
    const viewer = Object.create(Viewer.prototype);
    const handlers = {};
    viewer.renderer = { domElement: {
        addEventListener: (type, fn, capture) => { (handlers[type] = handlers[type] || []).push({ fn, capture }); },
        setPointerCapture() {}, releasePointerCapture() {}, style: {},
    } };
    viewer.controls = { enabled: true };
    viewer.mesh = {};
    viewer.scene = new THREE.Scene();
    viewer.requestRender = () => {};
    viewer.showBrushRing = () => {};
    viewer.hideBrushRing = () => {};
    viewer.addTrailDisc = () => {};
    viewer.clearBrushTrail = () => {};
    let x = 0;
    viewer.brushHitAt = (cx) => (onModel ? { model: [cx / 10, 0, 0], world: new THREE.Vector3(), normal: new THREE.Vector3(0, 1, 0) } : null);
    viewer.initPiecePicking();
    viewer.initBrush();
    const send = (type, extra = {}) => {
        const event = { pointerId: 1, button: 0, buttons: 1, clientX: x, clientY: 10, isPrimary: true, stopped: false,
            preventDefault() {}, stopPropagation() { this.stopped = true; }, ...extra };
        if (extra.clientX !== undefined) x = extra.clientX;
        for (const h of handlers[type] || []) h.fn(event);
        return event;
    };
    return { viewer, send };
}

test('with the brush on, a press on the model paints instead of orbiting, and the stroke goes out on release', () => {
    const { viewer, send } = brushRig(true);
    const strokes = [];
    viewer.setBrush({ mode: 'paint', radius: 0.5, colour: '#ff0000', onStroke: p => strokes.push(p) });
    const down = send('pointerdown', { clientX: 10 });
    assert.equal(down.stopped, true, 'the orbit controls never see the press');
    assert.equal(viewer.controls.enabled, false);
    send('pointermove', { clientX: 40 });
    send('pointermove', { clientX: 80 });
    send('pointerup', { clientX: 80 });
    assert.equal(viewer.controls.enabled, true);
    assert.equal(strokes.length, 1, 'one stroke, one call');
    assert.deepEqual(strokes[0][0], [1, 0, 0]);
    assert.ok(strokes[0].length > 3, 'points in between were filled in');
    assert.deepEqual(strokes[0][strokes[0].length - 1], [8, 0, 0]);
});

test('empty space, other buttons, modifier keys and a gizmo handle are left to their owners', () => {
    const strokes = [];
    const offModel = brushRig(false);
    offModel.viewer.setBrush({ mode: 'paint', radius: 0.5, onStroke: p => strokes.push(p) });
    assert.equal(offModel.send('pointerdown', { clientX: 10 }).stopped, false, 'empty space orbits');

    const { viewer, send } = brushRig(true);
    viewer.setBrush({ mode: 'paint', radius: 0.5, onStroke: p => strokes.push(p) });
    assert.equal(send('pointerdown', { button: 2 }).stopped, false, 'right button');
    assert.equal(send('pointerdown', { button: 1 }).stopped, false, 'middle button');
    assert.equal(send('pointerdown', { shiftKey: true }).stopped, false, 'Shift-drag pans');
    assert.equal(send('pointerdown', { altKey: true }).stopped, false, 'Alt-drag is the area select');
    viewer.gizmoOn = true; viewer.gizmo = { axis: 'X' };
    assert.equal(send('pointerdown').stopped, false, 'a gizmo handle under the pointer wins');
    viewer.gizmoOn = false;
    viewer.setBrush(null);
    assert.equal(send('pointerdown').stopped, false, 'brush off: nothing is taken');
    send('pointerup');
    assert.equal(strokes.length, 0);
});

test('while the brush is on a click on the model never picks a piece, and a cancelled stroke sends nothing', () => {
    const { viewer, send } = brushRig(true);
    const picks = [], strokes = [];
    viewer.shellFaceCounts = [1];
    viewer.pieceAt = () => 0;
    viewer.onPiecePick = (...a) => picks.push(a);
    viewer.setBrush({ mode: 'paint', radius: 0.5, onStroke: p => strokes.push(p) });
    send('pointerdown', { clientX: 10 });
    send('pointerup', { clientX: 10 });
    assert.equal(picks.length, 0);
    assert.equal(strokes.length, 1);
    send('pointerdown', { clientX: 10 });
    send('pointercancel');
    send('pointerup', { clientX: 10 });
    assert.equal(strokes.length, 1, 'the cancelled stroke is dropped');
    assert.equal(viewer.controls.enabled, true, 'and the view can turn again');
});

test('Fill patch sends the clicked point, but not for a drag', () => {
    const { viewer, send } = brushRig(true);
    const fills = [];
    viewer.setBrush({ mode: 'fill', radius: 0.5, onFill: p => fills.push(p) });
    send('pointerdown', { clientX: 30 });
    send('pointerup', { clientX: 30 });
    assert.deepEqual(fills, [[3, 0, 0]]);
    send('pointerdown', { clientX: 30 });
    send('pointermove', { clientX: 90 });
    send('pointerup', { clientX: 90 });
    assert.equal(fills.length, 1);
});
