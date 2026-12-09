/*
 * Cut (ui/js/cut.js and the cut sheet in ui/js/viewer.js): the three directions and
 * what each side is called, keeping the numbers in range, what is remembered, where
 * the sheet goes in the view and how a drag moves it, when the engine is asked again
 * and which answers count, what cut_plane and cut_flat_bottom are sent, and the
 * sentences that say what the cut face is and what was done.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '../ui/js/cut.js'), 'utf8');
const context = vm.createContext({ window: {}, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightCut;
const plain = v => JSON.parse(JSON.stringify(v));   // out of the vm context, so arrays compare as arrays
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

// The viewer, with the Three.js bundle the window really loads.
const shipped = { window: {} };
shipped.self = shipped.window;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../ui/vendor/three.bundle.min.js'), 'utf8'), shipped);
const THREE = shipped.window.THREE;
const viewerContext = vm.createContext({ THREE, console: { warn() {} }, window: {}, document: { addEventListener() {} } });
vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/viewer.js'), 'utf8') +
    '\nglobalThis.Viewer = ModelViewer;', viewerContext);
const Viewer = viewerContext.Viewer;

/* ---------------------------------------------------------------- directions */
test('three directions, each with its engine normal and its sides named as the view shows them', () => {
    same(logic.dir('across').normal, [0, 0, 1]);
    same(logic.dir('side').normal, [1, 0, 0]);
    same(logic.dir('front').normal, [0, 1, 0]);
    assert.equal(logic.dir('nonsense').key, 'across', 'anything else is Across');
    same(logic.ORDER, ['across', 'side', 'front']);
    // The viewer's compass: engine X is viewer +x (to the right), engine Y is viewer -z
    // (away from the home camera, which sits at +z: the back), engine Z is viewer +y (up).
    same(logic.viewerDir([1, 0, 0]), [1, 0, 0]);
    same(logic.viewerDir([0, 1, 0]), [0, 0, -1]);
    same(logic.viewerDir([0, 0, 1]), [0, 1, 0]);
    // The positive side of the normal is "above": right, back, top.
    same(plain(logic.keepOptions('across')).map(o => o.label), ['Both parts', 'Top part only', 'Bottom part only']);
    same(plain(logic.keepOptions('side')).map(o => o.label), ['Both parts', 'Right part only', 'Left part only']);
    same(plain(logic.keepOptions('front')).map(o => o.label), ['Both parts', 'Back part only', 'Front part only']);
    same(plain(logic.keepOptions('front')).map(o => o.value), ['both', 'above', 'below']);
});

test('a normal is told back to its direction', () => {
    assert.equal(logic.dirOfNormal([0, 0, 1]), 'across');
    assert.equal(logic.dirOfNormal([1.0, 0.0, 0.0]), 'side');
    assert.equal(logic.dirOfNormal([0, 1, 0]), 'front');
    assert.equal(logic.dirOfNormal([0, 0, -1]), '');
    assert.equal(logic.dirOfNormal(null), '');
});

/* ---------------------------------------------------------------- numbers */
test('lengths and areas are said the way people read them', () => {
    assert.equal(logic.mm(80), '80');
    assert.equal(logic.mm(12.34), '12.3');
    assert.equal(logic.mm(0.05), '0.05');
    assert.equal(logic.mm('x'), '?');
    assert.equal(logic.area(1234.4), '1,234 mm²');
    assert.equal(logic.area(1234567), '1,234,567 mm²');
    assert.equal(logic.area(312), '312 mm²');
    assert.equal(logic.area(56.34), '56.3 mm²');
    assert.equal(logic.area(4), '4 mm²');
    assert.equal(logic.area(0.35), '0.35 mm²');
    assert.equal(logic.area(0.001), 'under 0.01 mm²');
    assert.equal(logic.area(0), '0 mm²');
    assert.equal(logic.area(-1), '?');
    assert.equal(logic.parse(' 12,5 '), 12.5);
    assert.ok(Number.isNaN(logic.parse('')));
    assert.ok(Number.isNaN(logic.parse('abc')));
});

test('the cut stays on the model, to a tenth of a millimetre, and starts halfway', () => {
    assert.equal(logic.clampPosition(12.345, 80), 12.3);
    assert.equal(logic.clampPosition(-3, 80), 0);
    assert.equal(logic.clampPosition(95, 80), 80);
    assert.equal(logic.clampPosition(79.98, 79.97), 79.97, 'never past the far side, even rounded');
    assert.equal(logic.clampPosition('abc', 80), 0);
    assert.equal(logic.clampPosition(5, 0), 0, 'nothing measured yet');
    assert.equal(logic.halfway(80), 40);
    assert.equal(logic.halfway(33.33), 16.7);
    assert.equal(logic.halfway(0), 0);
});

test('a cut at either end is refused in words that say which end and what to do', () => {
    assert.equal(logic.positionProblem(40, 80, 'across'), '');
    assert.match(logic.positionProblem(0, 80, 'across'), /right at the bottom of the model.*Move it further in/);
    assert.match(logic.positionProblem(80, 80, 'across'), /right at the top/);
    assert.match(logic.positionProblem(0, 60, 'side'), /right at the left side/);
    assert.match(logic.positionProblem(60, 60, 'front'), /right at the back/);
    assert.match(logic.positionProblem(NaN, 60, 'front'), /how far from the front/);
    assert.equal(logic.positionProblem(0, 0, 'across'), '', 'nothing measured: nothing to say yet');
});

test('the gap is 1 to 200 mm, 5 when the box makes no sense', () => {
    assert.equal(logic.clampGap(5), 5);
    assert.equal(logic.clampGap('0.2'), 1);
    assert.equal(logic.clampGap('2,5'), 2.5);
    assert.equal(logic.clampGap(999), 200);
    assert.equal(logic.clampGap(''), 5);
    assert.equal(logic.clampGap('lots'), 5);
});

test('a flat bottom takes 0.1 to 5 mm, and never the whole model', () => {
    assert.equal(logic.flatMax(80), 5);
    assert.equal(logic.flatMax(3), 2.9);
    assert.equal(logic.flatMax(0.15), 0.1);
    assert.equal(logic.flatMax(0.1), 0, 'too thin to take any');
    assert.equal(logic.flatMax(0), 5, 'not measured yet: the usual most');
    assert.equal(logic.clampFlat(1, 80), 1);
    assert.equal(logic.clampFlat(9, 80), 5);
    assert.equal(logic.clampFlat(4, 3), 2.9);
    assert.equal(logic.clampFlat(0, 80), 0.1);
    assert.equal(logic.clampFlat('', 80), 1);
    assert.equal(logic.clampFlat('', 0.5), 0.4);
    assert.equal(logic.clampFlat(1, 0.1), 0);
});

test('what is remembered is cleaned on the way in, and never includes the position', () => {
    same(logic.cleanPrefs(null), { dir: 'across', keep: 'both', gap: 5, flat: 1 });
    same(logic.cleanPrefs({ dir: 'front', keep: 'below', gap: '12', flat: 2.25, position: 40 }),
        { dir: 'front', keep: 'below', gap: 12, flat: 2.3 });
    same(logic.cleanPrefs({ dir: 'up', keep: 'all', gap: -4, flat: 50 }),
        { dir: 'across', keep: 'both', gap: 1, flat: 5 });
});

/* ---------------------------------------------------------------- the sheet */
// What cut_preview sends back (engine/service.py cut_preview): the plane's point is the
// normal times (lowest point along it + offset).
const PREVIEW = { success: true, normal: [0, 1, 0], origin: [0, 12, 0], offset_mm: 20, length_mm: 45, area_mm2: 812.5 };

test('the lowest point and the length are read back from a preview, and the level from both', () => {
    assert.equal(logic.lowOf(PREVIEW), -8);
    same(logic.measure(PREVIEW), { low: -8, length: 45 });
    assert.equal(logic.level(-8, 20), 12);
    assert.equal(logic.offsetAt(12, -8), 20);
    assert.equal(logic.measure({}), null);
    assert.ok(Number.isNaN(logic.lowOf({ origin: [0, 0], normal: [0, 0, 1], offset_mm: 1 })));
});

function viewerWithModel() {
    const viewer = Object.create(Viewer.prototype);
    viewer.scene = new THREE.Scene();
    viewer.needsRender = false;
    viewer.controls = { enabled: true };
    viewer.renderer = { domElement: { style: {} } };
    // A box 40 wide (x), 30 deep (engine y) and 60 tall (engine z), its lowest corner at
    // engine (-20, -5, 2): drawn as loadGeometry draws it, Z up turned to Y up, then
    // centred on the plate.
    const engine = new THREE.BoxGeometry(40, 30, 60);
    engine.translate(0, 10, 32);
    engine.rotateX(-Math.PI / 2);
    engine.computeBoundingBox();
    const bb = engine.boundingBox;
    const centre = new THREE.Vector3();
    bb.getCenter(centre);
    viewer.modelOffset = new THREE.Vector3(-centre.x, -bb.min.y, -centre.z);
    engine.translate(viewer.modelOffset.x, viewer.modelOffset.y, viewer.modelOffset.z);
    engine.computeBoundingBox();
    viewer.modelGroup = new THREE.Group();
    viewer.mesh = new THREE.Mesh(engine, new THREE.MeshBasicMaterial());
    viewer.modelGroup.add(viewer.mesh);
    viewer.scene.add(viewer.modelGroup);
    return viewer;
}

test('the sheet lies where the engine would cut, across the whole model and a little beyond', () => {
    const viewer = viewerWithModel();
    for (const [normal, low, offset] of [[[0, 0, 1], 2, 25], [[1, 0, 0], -20, 10], [[0, 1, 0], -5, 22.5]]) {
        assert.equal(viewer.showCutPlane({ normal, low, offset, min: 0, max: 60, onDrag() {} }), true);
        const sheet = viewer.cutPlane.group;
        assert.equal(sheet.visible, true);
        assert.equal(viewer.needsRender, true, 'a frame is asked for');
        viewer.needsRender = false;
        // The engine's plane point (normal x (low + offset)), as the viewer places points.
        const at = normal.map(v => v * (low + offset));
        const expected = viewer.toViewer(at);
        const d = new THREE.Vector3(...logic.viewerDir(normal));
        assert.ok(Math.abs(sheet.position.dot(d) - expected.dot(d)) < 1e-9, `level along ${normal}`);
        // Facing along the normal.
        const facing = new THREE.Vector3(0, 0, 1).applyQuaternion(sheet.quaternion);
        assert.ok(facing.distanceTo(d) < 1e-9, `facing ${normal}`);
        // Wider than the model in both directions of the sheet.
        const box = viewer.mesh.geometry.boundingBox;
        const size = box.getSize(new THREE.Vector3());
        const u = new THREE.Vector3(1, 0, 0).applyQuaternion(sheet.quaternion);
        const v = new THREE.Vector3(0, 1, 0).applyQuaternion(sheet.quaternion);
        const reach = a => Math.abs(a.x) * size.x + Math.abs(a.y) * size.y + Math.abs(a.z) * size.z;
        const most = Math.max(reach(u), reach(v));
        assert.ok(sheet.scale.x > reach(u) && sheet.scale.x < reach(u) + most * 0.2, 'a little wider');
        assert.ok(sheet.scale.y > reach(v) && sheet.scale.y < reach(v) + most * 0.2, 'a little longer');
        // Centred on the model across the sheet.
        const centre = box.getCenter(new THREE.Vector3());
        assert.ok(Math.abs(sheet.position.dot(u) - centre.dot(u)) < 1e-9);
        assert.ok(Math.abs(sheet.position.dot(v) - centre.dot(v)) < 1e-9);
    }
    // The fill is see-through, both sides, and writes no depth; the outline shows through.
    const fill = viewer.cutPlane.fill.material, outline = viewer.cutPlane.outline.material;
    assert.equal(fill.transparent, true);
    assert.ok(fill.opacity < 0.3);
    assert.equal(fill.side, THREE.DoubleSide);
    assert.equal(fill.depthWrite, false);
    assert.equal(outline.depthTest, false);
});

test('the sheet goes when asked, when there is no model, and when the model leaves', () => {
    const viewer = viewerWithModel();
    viewer.showCutPlane({ normal: [0, 0, 1], low: 2, offset: 10, min: 0, max: 60 });
    assert.equal(viewer.cutPlaneShown(), true);
    viewer.hideCutPlane();
    assert.equal(viewer.cutPlaneShown(), false);
    assert.equal(viewer.cutPlane.group.visible, false);
    viewer.showCutPlane({ normal: [0, 0, 1], low: 2, offset: 10, min: 0, max: 60 });
    viewer.mesh = null;
    assert.equal(viewer.showCutPlane({ normal: [0, 0, 1], low: 2, offset: 10 }), false, 'no model, no sheet');
    assert.equal(viewer.cutPlane.group.visible, false);
    const again = viewerWithModel();
    assert.equal(again.showCutPlane({ normal: [0, 0, 0], low: 0, offset: 1 }), false, 'no direction, no sheet');
    assert.equal(again.showCutPlane({ normal: [0, 0, 1], low: 0, offset: NaN }), false);
});

test('hiding the sheet mid-drag lets the view turn again', () => {
    const viewer = viewerWithModel();
    viewer.showCutPlane({ normal: [0, 0, 1], low: 2, offset: 10, min: 0, max: 60, onDrag() {} });
    viewer.cutDrag = { id: 1, start: 10, offset: 12 };
    viewer.controls.enabled = false;
    viewer.hideCutPlane();
    assert.equal(viewer.cutDrag, null);
    assert.equal(viewer.controls.enabled, true);
});

test('a drag moves the sheet by the pointer travel along the normal on screen, within its range', () => {
    // 4 pixels per mm straight up the screen (screen y grows downwards).
    const drag = { x: 100, y: 200, start: 30, min: 0, max: 60, axis: [0, -4] };
    assert.equal(Viewer.cutDragOffset(drag, 100, 160), 40, '40 px up is 10 mm');
    assert.equal(Viewer.cutDragOffset(drag, 140, 200), 30, 'sideways moves nothing');
    assert.equal(Viewer.cutDragOffset(drag, 100, 0), 60, 'kept to the far side');
    assert.equal(Viewer.cutDragOffset(drag, 100, 900), 0, 'kept to the near side');
    // A slanted normal, 5 px per mm along (3, 4): only the travel along it counts.
    const slant = { x: 0, y: 0, start: 1, min: 0.1, max: 5, axis: [3, 4] };
    assert.equal(Viewer.cutDragOffset(slant, 3, 4), 2, '5 px along it is 1 mm');
    assert.equal(Viewer.cutDragOffset(slant, 4, -3), 1, 'across it is nothing');
    assert.equal(Viewer.cutDragOffset({ ...slant, axis: [0, 0] }, 50, 50), 1, 'no axis: no move');
});

test('ending a drag says so once, and a cancelled one goes back to where it began', () => {
    const viewer = viewerWithModel();
    const heard = [];
    viewer.showCutPlane({ normal: [0, 0, 1], low: 2, offset: 10, min: 0, max: 60, onDrag: (o, phase) => heard.push([o, phase]) });
    viewer.cutDrag = { id: 1, x: 0, y: 0, start: 10, offset: 10, min: 0, max: 60, axis: [0, -2], onDrag: viewer.cutPlane.opts.onDrag };
    viewer.controls.enabled = false;
    viewer.moveCutDrag(0, -20);
    same(heard, [[20, 'move']]);
    viewer.endCutDrag(false);
    same(heard, [[20, 'move'], [10, 'cancel']]);
    assert.equal(viewer.controls.enabled, true);
    assert.equal(viewer.cutPlane.opts.offset, 10, 'the sheet is back where it began');
    viewer.endCutDrag(true);
    assert.equal(heard.length, 2, 'a second end finds nothing to end');
});

/* ---------------------------------------------------------------- asking */
test('one question at a time, and only the latest is asked', () => {
    const k1 = logic.askKey('t1#state #3', [0, 0, 1], 40);
    const k2 = logic.askKey('t1#state #3', [0, 0, 1], 40.1);
    assert.notEqual(k1, k2);
    assert.equal(logic.askKey('t1#state #3', [0, 0, 1], 40.00001), k1, 'the same to a ten-thousandth');
    assert.notEqual(logic.askKey('t1#state #4', [0, 0, 1], 40), k1, 'another state is another question');
    assert.notEqual(logic.askKey('t1#state #3', [1, 0, 0], 40), k1, 'another direction too');
    assert.equal(logic.askKey('t1', [0, 0, 1], null), logic.askKey('t1', [0, 0, 1], undefined), 'halfway');
    assert.equal(logic.nextAsk({ inflight: true, asked: k1, wanted: k2 }), 'wait');
    assert.equal(logic.nextAsk({ inflight: false, asked: k1, wanted: k2 }), 'send');
    assert.equal(logic.nextAsk({ inflight: false, asked: k1, wanted: k1 }), 'none');
    assert.equal(logic.nextAsk({ inflight: false, asked: '', wanted: '' }), 'none');
    assert.equal(logic.fits(k1, k1), true);
    assert.equal(logic.fits(k1, k2), false, 'an answer about where the cut was is dropped');
    assert.equal(logic.fits('', ''), false);
    assert.equal(logic.delay('input'), logic.SLIDE_MS);
    assert.equal(logic.delay('move'), logic.SLIDE_MS);
    assert.equal(logic.delay('end'), 0);
    assert.equal(logic.delay('open'), 0);
});

/* ---------------------------------------------------------------- words */
test('the line under the cut says the cut face and the size, worded for the direction', () => {
    const p = { area_mm2: 1234.2, length_mm: 80 };
    same(logic.cutLine(p, 'across'), { text: 'Cut face: 1,234 mm² · the model is 80 mm tall', kind: '' });
    assert.match(logic.cutLine(p, 'side').text, /80 mm wide$/);
    assert.match(logic.cutLine(p, 'front').text, /80 mm deep$/);
    const miss = logic.cutLine({ area_mm2: 0, length_mm: 80 }, 'across');
    assert.equal(miss.kind, 'warn');
    assert.match(miss.text, /misses the model here: move it to where the model is/);
    same(logic.cutLine(null, 'across'), { text: '', kind: '' });
});

test('the flat-bottom line says what it stands on, and gently when that is small', () => {
    const big = logic.flatLine({ area_mm2: 312 });
    assert.equal(big.text, 'Stands on 312 mm², about as much as an 18 × 18 mm square.');
    assert.match(logic.flatLine({ area_mm2: 400 }).text, /as much as a 20 × 20 mm square/);
    for (const [n, a] of [['8', 'an'], ['8.5', 'an'], ['11', 'an'], ['18', 'an'], ['80', 'an'], ['110', 'a'], ['180', 'a'], ['6.5', 'a'], ['1', 'a']]) {
        assert.equal(logic.article(n), a, n);
    }
    assert.equal(big.note, '');
    const small = logic.flatLine({ area_mm2: 42 });
    assert.equal(small.kind, 'warn');
    assert.match(small.note, /small: add a brim in your slicer, or cut a little higher/);
    assert.match(small.text, /about as much as a 6\.5 × 6\.5 mm square/);
    assert.match(logic.flatLine({ area_mm2: 0 }).text, /misses the model\. Cut a little higher/);
});

test('what cut_plane is sent, and what stops it', () => {
    same(logic.validateCut({ dir: 'front', position: 22.5, length: 45, keep: 'both', gap: '8' }),
        { ok: true, error: '', args: [[0, 1, 0], 22.5, 'both', 8] });
    same(logic.validateCut({ dir: 'across', position: 10, length: 45, keep: 'above', gap: 8 }).args,
        [[0, 0, 1], 10, 'above', null], 'no gap when one part is kept');
    same(logic.validateCut({ dir: 'side', position: 10, length: 45, keep: 'sideways', gap: 0 }).args,
        [[1, 0, 0], 10, 'both', 1], 'an unknown keep is both; the gap at least 1 mm');
    assert.match(logic.validateCut({ dir: 'across', position: 0, length: 45 }).error, /right at the bottom/);
    assert.match(logic.validateCut({ dir: 'across', position: 10, length: 0 }).error, /still being measured/);
});

test('what cut_flat_bottom is sent, and what stops it', () => {
    same(logic.validateFlat({ height: 1, length: 80 }), { ok: true, error: '', args: [1] });
    assert.match(logic.validateFlat({ height: 6, length: 80 }).error, /from 0\.1 to 5 mm/);
    assert.match(logic.validateFlat({ height: 2, length: 1.5 }).error, /from 0\.1 to 1\.4 mm/);
    assert.match(logic.validateFlat({ height: 0.1, length: 0.1 }).error, /too thin/);
    assert.match(logic.validateFlat({ height: NaN, length: 80 }).error, /Type how much to cut off/);
    assert.match(logic.validateFlat({ height: 1, length: 0 }).error, /still being measured/);
});

test('a refusal that Repair puts right is recognised', () => {
    assert.equal(logic.suggestsRepair('The model is open where the cut goes: run Repair first. Nothing was changed.'), true);
    assert.equal(logic.suggestsRepair('The cut must pass through the model.'), false);
    assert.equal(logic.suggestsRepair(null), false);
});

test('what was done is said in plain words, with what Undo does', () => {
    const both = logic.summary({ cut: { keep: 'both', gap_mm: 5, area_mm2: 812.5 } }, { kind: 'cut', dir: 'across' });
    assert.equal(both.status, 'Cut in two: the top part was moved 5 mm up, so the parts are separate pieces.');
    assert.equal(both.kind, 'ok');
    assert.ok(both.lines.some(l => /813 mm²/.test(l)));
    assert.ok(both.lines.some(l => /lay each part on its flat cut face/.test(l)));
    assert.equal(both.lines[both.lines.length - 1], 'Undo puts the model back together.');
    assert.match(logic.summary({ cut: { keep: 'both', gap_mm: 5 } }, { dir: 'side' }).status, /right-hand part was moved 5 mm to the right/);
    assert.match(logic.summary({ cut: { keep: 'both', gap_mm: 5 } }, { dir: 'front' }).status, /back part was moved 5 mm back/);
    assert.equal(logic.summary({ cut: { keep: 'above', area_mm2: 50 } }, { dir: 'across' }).status, 'Cut: the top part was kept.');
    assert.equal(logic.summary({ cut: { keep: 'below', area_mm2: 50 } }, { dir: 'side' }).status, 'Cut: the left-hand part was kept.');
    assert.ok(logic.summary({ cut: { keep: 'below' } }, { dir: 'front' }).lines.includes('Undo brings the other part back.'));
    const flat = logic.summary({ cut: { keep: 'above', height_mm: 1, area_mm2: 312 } }, { kind: 'flat' });
    assert.equal(flat.status, 'Bottom cut flat 1 mm up: the model now stands on 312 mm².');
    assert.equal(flat.kind, 'ok');
    const tiny = logic.summary({ cut: { keep: 'above', height_mm: 0.5, area_mm2: 30 } }, { kind: 'flat' });
    assert.equal(tiny.kind, 'warn');
    assert.match(tiny.notes[0], /add a brim in your slicer, or undo and cut a little higher/);
});
