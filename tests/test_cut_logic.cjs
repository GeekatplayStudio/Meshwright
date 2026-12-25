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
const i18n = require('../ui/js/i18n.js');   // the words, in English

const source = fs.readFileSync(path.join(__dirname, '../ui/js/cut.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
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

const NO_LABEL = { label: false, labelText: '', labelSize: '', fitLabel: false };

test('what is remembered is cleaned on the way in, and never includes the position', () => {
    const NO_JOIN = { join: 'none', joinSize: '', joinClearance: '', joinKey: true, ...NO_LABEL };
    same(logic.cleanPrefs(null), { dir: 'across', keep: 'both', gap: 5, flat: 1, ...NO_JOIN });
    same(logic.cleanPrefs({ dir: 'front', keep: 'below', gap: '12', flat: 2.25, position: 40 }),
        { dir: 'front', keep: 'below', gap: 12, flat: 2.3, ...NO_JOIN });
    same(logic.cleanPrefs({ dir: 'up', keep: 'all', gap: -4, flat: 50 }),
        { dir: 'across', keep: 'both', gap: 1, flat: 5, ...NO_JOIN });
    // What joins the parts is remembered too, and cleaned: a size or clearance out of
    // range is forgotten (Auto, the printer's usual), a clearance of 0 is kept.
    same(logic.cleanPrefs({ join: 'dowel', joinSize: 8.25, joinClearance: 0.15, joinKey: false }),
        { dir: 'across', keep: 'both', gap: 5, flat: 1, join: 'dowel', joinSize: 8.3, joinClearance: 0.15, joinKey: false, ...NO_LABEL });
    same(logic.cleanPrefs({ join: 'glue', joinSize: 40, joinClearance: 3 }), { dir: 'across', keep: 'both', gap: 5, flat: 1, ...NO_JOIN });
    assert.equal(logic.cleanPrefs({ join: 'pin', joinClearance: 0 }).joinClearance, 0);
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
        { ok: true, error: '', args: [[0, 1, 0], 22.5, 'both', 8, null, null] });
    same(logic.validateCut({ dir: 'across', position: 10, length: 45, keep: 'above', gap: 8 }).args,
        [[0, 0, 1], 10, 'above', null, null, null], 'no gap when one part is kept');
    same(logic.validateCut({ dir: 'side', position: 10, length: 45, keep: 'sideways', gap: 0 }).args,
        [[1, 0, 0], 10, 'both', 1, null, null], 'an unknown keep is both; the gap at least 1 mm');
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

/* ---------------------------------------------------------------- pins and dowels */
const AT = { dir: 'across', position: 10, length: 45, keep: 'both', gap: 5 };

test('pins and dowels are sent as the fifth thing cut_plane takes, or null for none', () => {
    same(logic.validateCut({ ...AT, join: 'none', size: '6', clearance: '0.3' }).args,
        [[0, 0, 1], 10, 'both', 5, null, null], 'None: nothing, whatever the boxes hold');
    same(logic.validateCut({ ...AT }).args[4], null, 'nothing chosen is None');
    same(logic.validateCut({ ...AT, join: 'pin', size: '', clearance: '', keyed: true }).args,
        [[0, 0, 1], 10, 'both', 5, { kind: 'pin', diameter_mm: 0, clearance_mm: null, count: 2 }, null],
        'empty boxes: Auto size, the printer\'s usual clearance; a key pin by default');
    same(logic.validateCut({ ...AT, join: 'pin', size: '0', clearance: '' }).args[4].diameter_mm, 0, '0 is Auto too');
    same(logic.validateCut({ ...AT, dir: 'side', join: 'dowel', size: '8,5', clearance: '0.15', keyed: false }).args,
        [[1, 0, 0], 10, 'both', 5, { kind: 'dowel', diameter_mm: 8.5, clearance_mm: 0.15, count: 1 }, null]);
    same(logic.validateCut({ ...AT, join: 'dowel', size: 20, clearance: 0, keyed: true }).args[4],
        { kind: 'dowel', diameter_mm: 20, clearance_mm: 0, count: 2 }, 'the ends of the range, and a clearance of 0');
    same(logic.validateCut({ ...AT, join: 'nails', size: '6' }).args[4], null, 'an unknown join is none');
});

test('with one part kept there is nothing to join: pins are not sent and their boxes not read', () => {
    for (const keep of ['above', 'below']) {
        const v = logic.validateCut({ ...AT, keep, join: 'pin', size: '99', clearance: '5' });
        assert.equal(v.ok, true, keep);
        same(v.args, [[0, 0, 1], 10, keep, null, null, null], keep);
    }
});

test('a size or clearance out of range is refused, saying the range and how to get Auto back', () => {
    for (const size of ['1', '1.9', '20.5', '-3', 25]) {
        const v = logic.validateCut({ ...AT, join: 'pin', size, clearance: '' });
        assert.equal(v.ok, false, String(size));
        assert.equal(v.error, 'Choose a size from 2 to 20 mm across, or leave the box empty for Auto.');
    }
    assert.equal(logic.validateCut({ ...AT, join: 'pin', size: 'big' }).error,
        'Type the size across in millimetres, or leave the box empty for Auto.');
    for (const clearance of ['1.5', '-0.1', 2]) {
        const v = logic.validateCut({ ...AT, join: 'dowel', size: '', clearance });
        assert.equal(v.ok, false, String(clearance));
        assert.equal(v.error, 'Choose a clearance from 0 to 1 mm, or leave the box empty for your printer\'s usual '
            + '(0.2 mm for filament, 0.1 mm for resin).');
    }
    assert.match(logic.validateCut({ ...AT, join: 'pin', clearance: '?' }).error, /^Type the clearance in millimetres/);
    // The place of the cut is still checked first.
    assert.match(logic.validateCut({ ...AT, position: 0, join: 'pin', size: '1' }).error, /right at the bottom/);
});

test('the boxes read as typed: Auto and the usual when empty, tidied when not', () => {
    same(logic.joinSize(''), { ok: true, value: 0, error: '' });
    same(logic.joinSize(null), { ok: true, value: 0, error: '' });
    same(logic.joinSize(' 7,25 '), { ok: true, value: 7.3, error: '' });
    same(logic.joinClearance(''), { ok: true, value: null, error: '' });
    same(logic.joinClearance('0.125'), { ok: true, value: 0.13, error: '' });
    assert.equal(logic.clearanceUsual('resin'), 0.1);
    assert.equal(logic.clearanceUsual('fdm'), 0.2);
    assert.equal(logic.clearanceUsual(undefined), 0.2, 'no printer chosen: filament');
    assert.equal(logic.fine(0.15), '0.15');
    assert.equal(logic.fine(0.2), '0.2');
    assert.equal(logic.fine(0), '0');
});

test('the line under the choice says what each does, and why it waits for Both parts', () => {
    assert.match(logic.joinHint({ join: 'none' }), /^Pins: a peg on one part fits a hole in the other\. Dowels: holes in both parts/);
    assert.equal(logic.joinHint({ join: 'pin', dir: 'across' }),
        'A pin on the bottom part fits a hole in the top part. The gap between the parts grows by itself to clear the pins.');
    assert.match(logic.joinHint({ join: 'pin', dir: 'side' }), /on the left-hand part fits a hole in the right-hand part/);
    assert.match(logic.joinHint({ join: 'dowel' }), /separate dowels printed beside the model/);
    assert.equal(logic.joinHint({ join: 'pin', keep: 'above' }),
        'Pins, dowels and joints join two parts: choose Both parts under Keep to add them.');
});

const PINS = { kind: 'pin', count: 2, keyed: true, diameter_mm: 10, key_diameter_mm: 7.5, depth_mm: 15,
    clearance_mm: 0.2, wall_mm: 1.2, outlines_without: 0, pin_length_mm: 15, dowel_length_mm: null, gap_mm: 20, printer: 'Bambu Lab P1S' };

test('what pins and dowels were added is said, and how to print and join the parts', () => {
    const pins = logic.summary({ cut: { keep: 'both', gap_mm: 20, area_mm2: 812.5, connectors: PINS } }, { kind: 'cut', dir: 'across' });
    assert.equal(pins.status, 'Cut in two: the top part was moved 20 mm up, so the parts are separate pieces.', 'the gap actually used');
    assert.equal(pins.kind, 'ok');
    same(pins.notes, []);
    assert.ok(pins.lines.includes('Added 2 pins, 10 and 7.5 mm across, 15 mm deep, 0.2 mm clearance.'));
    assert.ok(pins.lines.includes('The smaller key pin means the parts only go together one way.'));
    assert.ok(pins.lines.some(l => /stand the bottom part with its pins pointing up, and lay the top part on its cut face/.test(l)));
    assert.ok(!pins.lines.some(l => /lay each part on its flat cut face/.test(l)), 'a part with pins cannot lie on them');
    assert.equal(pins.lines[pins.lines.length - 1], 'Undo puts the model back together.');

    const one = logic.summary({ cut: { keep: 'both', gap_mm: 12, connectors: { ...PINS, count: 1, keyed: false, key_diameter_mm: null, diameter_mm: 6, depth_mm: 9, clearance_mm: 0.15 } } }, { dir: 'side' });
    assert.ok(one.lines.includes('Added 1 pin, 6 mm across, 9 mm deep, 0.15 mm clearance.'));
    assert.ok(!one.lines.some(l => /key pin/.test(l)), 'no key pin, nothing said of one');
    assert.ok(one.lines.some(l => /stand the left-hand part with its pins pointing up/.test(l)));

    const dowels = logic.summary({ cut: { keep: 'both', gap_mm: 5, area_mm2: 400,
        connectors: { ...PINS, kind: 'dowel', pin_length_mm: null, dowel_length_mm: 30 } } }, { dir: 'across' });
    assert.ok(dowels.lines.includes('Added 2 dowels (10 and 7.5 mm across, 30 mm long) beside the model: print them standing up.'));
    assert.ok(dowels.lines.includes('The holes in both parts are 15 mm deep, with 0.2 mm clearance.'));
    assert.ok(dowels.lines.includes('The smaller key dowel means the parts only go together one way.'));
    assert.ok(dowels.lines.some(l => /lay each part on its flat cut face.*Push the dowels into the holes/.test(l)));

    // Parts of the cut face too small for a pin: said as something to check.
    const some = logic.summary({ cut: { keep: 'both', gap_mm: 20, connectors: { ...PINS, outlines_without: 2 } } }, { dir: 'across' });
    assert.equal(some.kind, 'warn');
    same(some.notes, ['2 parts of the cut face were too small for a pin, so they have none: glue them where the parts meet.']);
    const single = logic.summary({ cut: { keep: 'both', gap_mm: 5, connectors: { ...PINS, kind: 'dowel', outlines_without: 1 } } }, { dir: 'across' });
    same(single.notes, ['1 part of the cut face was too small for a dowel, so it has none: glue it where the parts meet.']);
    // The engine's own notes (no key pin, thin pins) come through as things to check.
    const keyless = logic.summary({ cut: { keep: 'both', gap_mm: 17, connectors: { ...PINS, count: 1, keyed: false, key_diameter_mm: null,
        notes: ['There is no room for a second, smaller key pin on this cut face.', '', 7] } } }, { dir: 'across' });
    assert.equal(keyless.kind, 'warn');
    same(keyless.notes, ['There is no room for a second, smaller key pin on this cut face.']);
    assert.ok(!keyless.lines.some(l => /key pin means/.test(l)));
    // No connectors: said exactly as before.
    const plainCut = logic.summary({ cut: { keep: 'both', gap_mm: 5, area_mm2: 812.5 } }, { dir: 'across' });
    assert.ok(plainCut.lines.some(l => /lay each part on its flat cut face/.test(l)));
    assert.ok(!plainCut.lines.some(l => /^Added/.test(l)));
});

/* ---------------------------------------------------------------- part labels */
test('labels are sent as the sixth thing cut_plane takes, or null for none', () => {
    same(logic.validateCut({ ...AT, label: false, labelText: 'HEAD', labelSize: '12' }).args[5], null, 'unticked: nothing, whatever the boxes hold');
    same(logic.validateCut({ ...AT }).args[5], null, 'nothing ticked is no labels');
    same(logic.validateCut({ ...AT, label: true, labelText: '', labelSize: '' }).args,
        [[0, 0, 1], 10, 'both', 5, null, { text: '', height_mm: 0 }], 'empty boxes: the next free letter, the largest size that fits');
    same(logic.validateCut({ ...AT, label: true, labelText: '  Left   arm ', labelSize: '12,25' }).args[5],
        { text: 'Left arm', height_mm: 12.3 }, 'spaces tidied, the size to a tenth');
    same(logic.validateCut({ ...AT, label: true, labelText: 'A', labelSize: '0' }).args[5], { text: 'A', height_mm: 0 }, '0 is Auto too');
    // With pins as well: both are sent, the pins fifth and the labels sixth.
    same(logic.validateCut({ ...AT, join: 'pin', size: '', clearance: '', label: true, labelText: 'B', labelSize: 40 }).args.slice(4),
        [{ kind: 'pin', diameter_mm: 0, clearance_mm: null, count: 2 }, { text: 'B', height_mm: 40 }]);
});

test('with one part kept there is nothing to label: no labels are sent and their boxes are not read', () => {
    for (const keep of ['above', 'below']) {
        const v = logic.validateCut({ ...AT, keep, label: true, labelText: 'MUCH TOO LONG', labelSize: '99' });
        assert.equal(v.ok, true, keep);
        same(v.args[5], null, keep);
    }
    assert.equal(logic.labelHint({ keep: 'above' }), 'Labels mark the two faces that go together: choose Both parts under Keep to add them.');
    assert.equal(logic.labelHint({ keep: 'both' }),
        'The same letters are cut into both faces, so you can tell which go together. They are cut in, not raised, so the faces still meet flat.');
});

test('a label too long, or letters too small or too big for the printer, are refused in plain words', () => {
    const long = logic.validateCut({ ...AT, label: true, labelText: 'ABCDEFGHI' });
    assert.equal(long.ok, false);
    assert.equal(long.error, 'A label can be up to 8 characters, so it stays big enough to read. '
        + 'Shorten it, or leave the box empty for the next free letter.');
    assert.equal(logic.validateCut({ ...AT, label: true, labelText: 'ABCD EFG' }).ok, true, '8 with the space');
    for (const labelSize of ['4', '4.9', '40.5', '-3', 100]) {
        const v = logic.validateCut({ ...AT, label: true, labelSize, technology: 'fdm' });
        assert.equal(v.ok, false, String(labelSize));
        assert.equal(v.error, 'Choose letters from 5 to 40 mm tall, or leave the box empty for Auto. '
            + 'Smaller letters do not print clearly on a filament printer.');
    }
    // Resin makes smaller letters: 3 mm is fine there, 2.5 mm is not.
    same(logic.validateCut({ ...AT, label: true, labelSize: '3', technology: 'resin' }).args[5], { text: '', height_mm: 3 });
    assert.equal(logic.validateCut({ ...AT, label: true, labelSize: '2.5', technology: 'resin' }).error,
        'Choose letters from 3 to 40 mm tall, or leave the box empty for Auto. Smaller letters do not print clearly on a resin printer.');
    assert.equal(logic.validateCut({ ...AT, label: true, labelSize: '3' }).ok, false, 'no printer chosen: filament');
    assert.equal(logic.validateCut({ ...AT, label: true, labelSize: 'big' }).error,
        'Type the letter size in millimetres, or leave the box empty for Auto.');
    // The place of the cut, then the pins, are still checked first.
    assert.match(logic.validateCut({ ...AT, position: 0, label: true, labelSize: '1' }).error, /right at the bottom/);
    assert.match(logic.validateCut({ ...AT, join: 'pin', size: '1', label: true, labelSize: '1' }).error, /^Choose a size from 2 to 20 mm/);
});

test('the label boxes read as typed, and the hint under them names the printer\'s smallest letters', () => {
    same(logic.labelText(''), { ok: true, value: '', error: '' });
    same(logic.labelText(null), { ok: true, value: '', error: '' });
    same(logic.labelText('  C  '), { ok: true, value: 'C', error: '' });
    same(logic.labelSize('', 'fdm'), { ok: true, value: 0, error: '' });
    same(logic.labelSize(' 7,25 ', 'fdm'), { ok: true, value: 7.3, error: '' });
    assert.equal(logic.labelMin('resin'), 3);
    assert.equal(logic.labelMin('fdm'), 5);
    assert.equal(logic.labelMin(undefined), 5);
    assert.match(logic.labelBoxHint('fdm'), /next free letter: A, then B.*smaller than 5 mm do not print clearly in filament\.$/);
    assert.match(logic.labelBoxHint('resin'), /smaller than 3 mm do not print clearly in resin\.$/);
});

test('label choices are remembered, and cleaned on the way in', () => {
    const kept = logic.cleanPrefs({ label: true, labelText: ' B2 ', labelSize: 12.25, fitLabel: true });
    // The typed text is never brought back: it marked one cut, not the next.
    same([kept.label, kept.labelText, kept.labelSize, kept.fitLabel], [true, '', 12.3, true]);
    const resin = logic.cleanPrefs({ labelSize: 3 });
    assert.equal(resin.labelSize, 3, 'a size some printer makes is kept; the one chosen is checked at the cut');
    const junk = logic.cleanPrefs({ label: 'yes', labelText: 'FAR TOO LONG', labelSize: 90, fitLabel: 1 });
    same([junk.label, junk.labelText, junk.labelSize, junk.fitLabel], [false, '', '', false]);
});

test('what labels were cut is said, with the size and depth, and the engine notes to check', () => {
    const one = logic.summary({ cut: { keep: 'both', gap_mm: 5, area_mm2: 812.5,
        labels: { text: 'A', labels: [{ text: 'A', height_mm: 15, depth_mm: 0.6, turned: false }], notes: [] } } }, { dir: 'across' });
    assert.equal(one.kind, 'ok');
    same(one.notes, []);
    assert.equal(one.lines[2], 'Labelled both cut faces A (15 mm letters, 0.6 mm deep).', 'after the closed faces');
    assert.ok(one.lines.some(l => /lay each part on its flat cut face/.test(l)), 'the usual slicer advice still');
    assert.equal(one.lines[one.lines.length - 1], 'Undo puts the model back together.');

    const two = logic.summary({ cut: { keep: 'both', gap_mm: 5, labels: { text: 'C', labels: [
        { text: 'C1', height_mm: 15, depth_mm: 0.6, turned: false },
        { text: 'C2', height_mm: 15, depth_mm: 0.6, turned: true }], notes: [] } } }, { dir: 'side' });
    assert.ok(two.lines.includes('Labelled both cut faces C1 and C2 (15 mm letters, 0.6 mm deep).'));
    assert.ok(two.lines.includes('Label C2 is turned on its side to fit.'));
    const mixed = logic.summary({ cut: { keep: 'both', gap_mm: 5, labels: { text: 'D', labels: [
        { text: 'D1', height_mm: 15, depth_mm: 0.4 }, { text: 'D2', height_mm: 8, depth_mm: 0.4, turned: true },
        { text: 'D3', height_mm: 10, depth_mm: 0.4, turned: true }] } } }, { dir: 'across' });
    assert.ok(mixed.lines.includes('Labelled both cut faces D1, D2 and D3 (8 to 15 mm letters, 0.4 mm deep).'));
    assert.ok(mixed.lines.includes('Labels D2 and D3 are turned on their side to fit.'));

    // No room on part of the face: the engine's note, as something to check.
    const note = 'No room for the label E2 on that part of the cut face (even 5 mm tall): write on it by hand, or cut somewhere wider.';
    const some = logic.summary({ cut: { keep: 'both', gap_mm: 5, labels: { text: 'E',
        labels: [{ text: 'E1', height_mm: 6, depth_mm: 0.6 }], notes: [note, '', 3] } } }, { dir: 'across' });
    assert.equal(some.kind, 'warn');
    same(some.notes, [note]);
    // No room anywhere: no "Labelled" line, only the note.
    const none = logic.summary({ cut: { keep: 'both', gap_mm: 5, labels: { text: 'F', labels: [], notes: [note] } } }, { dir: 'across' });
    assert.ok(!none.lines.some(l => /^Labelled/.test(l)));
    same(none.notes, [note]);
    assert.equal(none.kind, 'warn');

    // With pins: the label line, then the pins, and the notes of both.
    const pinned = logic.summary({ cut: { keep: 'both', gap_mm: 20, connectors: { ...PINS, outlines_without: 1 },
        labels: { text: 'A', labels: [{ text: 'A', height_mm: 10, depth_mm: 0.6 }], notes: [note] } } }, { dir: 'across' });
    const at = s => pinned.lines.findIndex(l => l.startsWith(s));
    assert.ok(at('Labelled both cut faces A (10 mm letters') > 0 && at('Labelled') < at('Added 2 pins'));
    assert.equal(pinned.notes.length, 2);
    assert.equal(pinned.notes[1], note);
    assert.equal(pinned.kind, 'warn');
    // No labels: said exactly as before.
    assert.ok(!logic.summary({ cut: { keep: 'both', gap_mm: 5 } }, { dir: 'across' }).lines.some(l => /Label/.test(l)));
    assert.equal(logic.listWords(['A']), 'A');
    assert.equal(logic.listWords(['A', 'B']), 'A and B');
    assert.equal(logic.listWords(['A', 'B', 'C', 'D']), 'A, B, C and D');
    assert.equal(logic.listWords([]), '');
});

/* ---------------------------------------------------------------- fit your printer */
const P1S = { printer: 'Bambu Lab P1S', build_mm: [256, 256, 256], margin_mm: 5 };

test('the engine axes are named as the card names its directions', () => {
    assert.equal(logic.axisWord('x'), 'side to side');
    assert.equal(logic.axisWord('y'), 'front to back');
    assert.equal(logic.axisWord('z'), 'across');
    assert.equal(logic.axisWord('w'), '');
    // The same words as the direction buttons, so the plan and the buttons agree.
    assert.equal(logic.axisWord('x'), logic.dir('side').label.toLowerCase());
    assert.equal(logic.axisWord('y'), logic.dir('front').label.toLowerCase());
    assert.equal(logic.axisWord('z'), logic.dir('across').label.toLowerCase());
});

test('how the parts are cut is said one way or several', () => {
    assert.equal(logic.howCut([2, 1, 1]), 'side to side');
    assert.equal(logic.howCut([1, 1, 3]), 'across');
    assert.equal(logic.howCut([2, 2, 1]), '(2 side to side × 2 front to back)');
    assert.equal(logic.howCut([2, 3, 2]), '(2 side to side × 3 front to back × 2 across)');
    assert.equal(logic.howCut([1, 1, 1]), '');
    assert.equal(logic.howCut(null), '');
    assert.equal(logic.size([256, 256, 256]), '256 × 256 × 256 mm');
    assert.equal(logic.size([180, 180.5, 180]), '180 × 180.5 × 180 mm');
    assert.equal(logic.size(null), '');
    assert.equal(logic.count(1, 'part'), '1 part');
    assert.equal(logic.count(4, 'plate'), '4 plates');
});

test('the plan line says whether the model fits, and how it would be cut', () => {
    same(logic.planLine({ ...P1S, fits: true, parts: 1, counts: [1, 1, 1] }),
        { text: 'Fits the Bambu Lab P1S as it stands.', note: '', kind: '' });
    const big = logic.planLine({ ...P1S, fits: false, parts: 4, counts: [2, 2, 1], size_mm: [400, 300, 100] });
    assert.equal(big.text, 'Too big for the Bambu Lab P1S (256 × 256 × 256 mm): cut into 4 parts (2 side to side × 2 front to back).');
    assert.equal(big.kind, 'warn');
    assert.equal(big.note, '', 'one piece: nothing more to say');
    assert.equal(logic.planLine({ ...P1S, fits: false, parts: 2, counts: [1, 1, 2], size_mm: [100, 100, 400] }).text,
        'Too big for the Bambu Lab P1S (256 × 256 × 256 mm): cut into 2 parts across.');
    // Smaller than the plate, but not with the edge kept clear: the margin is the reason.
    assert.equal(logic.planLine({ ...P1S, fits: false, parts: 2, counts: [2, 1, 1], size_mm: [254, 100, 100] }).text,
        'Too big for the Bambu Lab P1S (256 × 256 × 256 mm, keeping 5 mm clear at the edge): cut into 2 parts side to side.');
    // Pieces that are one part (an eye in a head): the whole is cut, nothing more to say.
    const pieces = logic.planLine({ ...P1S, fits: false, parts: 2, counts: [2, 1, 1], size_mm: [400, 100, 100] }, { pieces: 3 });
    assert.equal(pieces.note, '');
    // Already in parts: how many are too big, how those are cut, and that the rest are not.
    const part = { part: 1, parts: 2, counts: [2, 1, 1], size_mm: [400, 100, 100] };
    const parts = { ...P1S, fits: false, parts: 4, size_mm: [800, 300, 100], parts_now: 3, to_cut: [part] };
    same(logic.planLine(parts), {
        text: '1 of its 3 parts is too big for the Bambu Lab P1S (256 × 256 × 256 mm): cut it into 2 parts side to side.',
        note: 'Parts that fit are not cut.', kind: 'warn' });
    same(logic.planLine({ ...parts, parts: 5, parts_now: 2, to_cut: [part, { ...part, part: 2, parts: 3, counts: [3, 1, 1] }] }), {
        text: '2 of its 2 parts are too big for the Bambu Lab P1S (256 × 256 × 256 mm): cut them into 5 parts.', note: '', kind: 'warn' });
    // The margin is the reason for the part, whatever the size of the whole layout.
    assert.match(logic.planLine({ ...parts, to_cut: [{ ...part, size_mm: [254, 100, 100] }] }).text, /keeping 5 mm clear at the edge/);
    // Each part fits already (cut before, or brought back by Redo): no cut is offered.
    same(logic.planLine({ ...P1S, fits: true, parts: 1, counts: [1, 1, 1], parts_now: 4 }),
        { text: 'Each of its 4 parts fits the Bambu Lab P1S.', note: '', kind: '' });
    same(logic.planLine(null), { text: '', note: '', kind: '' });
});

test('a state the card made is said as what was done, not planned again', () => {
    assert.equal(logic.recordLine({ kind: 'fit', printer: 'Bambu Lab P1S', parts: 4 }).text,
        'Cut into 4 parts that each fit the Bambu Lab P1S. Lay them out next.');
    assert.equal(logic.recordLine({ kind: 'layout', printer: 'Bambu Lab P1S', parts: 4, plates: 1 }).text,
        'Laid out: 4 parts on 1 plate of the Bambu Lab P1S.');
    same(logic.recordLine(null), { text: '', note: '', kind: '' });
});

test('Cut to fit only when the model does not fit; Lay out whenever there is a model', () => {
    const big = { fits: false }, fine = { fits: true };
    same(logic.fitButtons({ hasModel: true, plan: big }), { cut: true, lay: true });
    same(logic.fitButtons({ hasModel: true, plan: { fits: false, parts_now: 3 } }), { cut: true, lay: true }, 'in parts already: those too big are cut');
    same(logic.fitButtons({ hasModel: true, plan: fine }), { cut: false, lay: true }, 'it fits: nothing to cut');
    same(logic.fitButtons({ hasModel: true, plan: null }), { cut: false, lay: true }, 'no answer yet, or no printer');
    same(logic.fitButtons({ hasModel: true, plan: big, record: { kind: 'fit' } }), { cut: false, lay: true },
        'just cut to fit: the parts spread apart are not cut again');
    same(logic.fitButtons({ hasModel: true, plan: big, busy: true }), { cut: false, lay: false }, 'not while busy');
    same(logic.fitButtons({ hasModel: false, plan: big }), { cut: false, lay: false });
    same(logic.fitButtons({ hasModel: true, plan: big, canCut: false, canLay: false }), { cut: false, lay: false },
        'an older desktop part without the bridges');
});

test('the printer sent is the one chosen in Print check; no printer is not a fault', () => {
    assert.equal(logic.printerArg({ id: 'bambu-p1s', name: 'Bambu Lab P1S' }), 'bambu-p1s');
    assert.equal(logic.printerArg(null), '', 'empty: the engine uses the one it last checked against');
    assert.equal(logic.printerArg({}), '');
    assert.notEqual(logic.fitKey('t1#state #2', 'a'), logic.fitKey('t1#state #2', 'b'), 'another printer is asked again');
    assert.notEqual(logic.fitKey('t1#state #2', 'a'), logic.fitKey('t1#state #3', 'a'), 'another state is asked again');
    // Told apart by the engine's code, not its words (which are in the person's language).
    const noPrinter = { success: false, error_code: 'engine.fit_plate.no_printer',
        error: 'Choose your printer in Print check first, so Meshwright knows the size of its plate. '
            + 'A printer not in the list: type its build size.' };
    assert.equal(logic.needsPrinter(noPrinter), true);
    assert.equal(logic.needsPrinter({ success: false, error: 'Choose your printer in Print check first.' }), false,
        'the words alone do not count');
    assert.equal(logic.needsPrinter({ success: false, error: 'The model has no size to fit.' }), false);
    assert.equal(logic.needsPrinter(null), false);
    // The window has no box for a build size: it says the refusal without that part.
    assert.equal(logic.printerLine(noPrinter),
        'Choose your printer in Print check first, so Meshwright knows the size of its plate.');
    assert.equal(logic.printerLine({ success: false, error: 'The model has no size to fit. ' }), 'The model has no size to fit.');
    assert.equal(logic.printerLine(null), '');
});

test('what Cut to fit and Lay out did is said in plain words, with what Undo does', () => {
    const cut = logic.fitSummary({ fit: { printer: 'Bambu Lab P1S', parts: 4, counts: [2, 2, 1], gap_mm: 5 } });
    assert.equal(cut.status, 'Cut into 4 parts so each fits the Bambu Lab P1S. Lay them out next.');
    same(cut.lines, [cut.status, 'The parts are 5 mm apart, and every cut face is closed flat.', 'Undo puts the model back together.']);
    assert.equal(cut.kind, 'ok');
    same(cut.notes, []);
    const some = { printer: 'Bambu Lab P1S', parts: 4, parts_before: 3, to_cut: [{ part: 1 }], gap_mm: 5 };
    same(logic.fitSummary({ fit: some }).lines, [
        'Cut 1 of the 3 parts: 4 parts now, and each fits the Bambu Lab P1S. Lay them out next.',
        'The new parts are 5 mm apart, and every cut face is closed flat.',
        'Parts that already fitted are as they were.', 'Undo puts the cut parts back together.']);

    const one = logic.layoutSummary({ layout: { printer: 'Bambu Lab P1S', parts: 4, plates: 1, turned: 0 } });
    assert.equal(one.status, 'Laid out: 4 parts on 1 plate of the Bambu Lab P1S.');
    assert.ok(!one.lines.some(l => /second plate|Arrange/.test(l)), 'one plate: nothing about others');
    assert.ok(one.lines.includes('To print, export as 3MF with Each part its own object ticked, so your slicer can move each part on its own.'));
    assert.equal(one.lines[one.lines.length - 1], 'Undo puts the parts back where they were.');

    const two = logic.layoutSummary({ layout: { printer: 'Bambu Lab P1S', parts: 7, plates: 2, turned: 2 } });
    assert.equal(two.status, 'Laid out: 7 parts on 2 plates of the Bambu Lab P1S.');
    assert.ok(two.lines.includes('The second plate is beside the first.'));
    assert.ok(two.lines.includes('2 parts were turned a quarter to fit better.'));
    const three = logic.layoutSummary({ layout: { printer: 'X', parts: 9, plates: 3, turned: 1 } });
    assert.ok(three.lines.includes('The other 2 plates are beside the first.'));
    assert.ok(three.lines.includes('1 part was turned a quarter to fit better.'));
    assert.ok(three.lines.includes('To print, export as 3MF with Each part its own object ticked: you get 3 files, one per plate, to open and print one at a time.'));
    assert.ok(!three.lines.some(l => /Arrange/.test(l)), 'plates are kept as files, not left to Arrange');
    const single = logic.layoutSummary({ layout: { printer: 'X', parts: 1, plates: 1, turned: 1 } });
    assert.equal(single.status, 'Laid out: 1 part on 1 plate of the X.');
    assert.ok(single.lines.includes('It was turned a quarter to fit better.'));
    assert.ok(!single.lines.some(l => /Each part its own object/.test(l)), 'one part: no export advice about parts');
});

test('Cut to fit sends labels as its sixth argument when the box is ticked, and says what was labelled', () => {
    const P = { id: 'bambu-p1s', name: 'Bambu Lab P1S', technology: 'fdm' };
    same(logic.fitArgs({ printer: P, unit: 'cm', labels: false }), ['bambu-p1s', null, null, null, 'cm', null], 'unticked: no labels');
    same(logic.fitArgs({ printer: P, unit: 'mm', labels: true }), ['bambu-p1s', null, null, null, 'mm', true]);
    same(logic.fitArgs(), ['', null, null, null, 'mm', null]);

    const fit = { printer: 'Bambu Lab P1S', parts: 3, counts: [3, 1, 1], gap_mm: 5 };
    const labelled = logic.fitSummary({ fit: { ...fit, label_notes: [], labels: [
        { text: 'A', height_mm: 15, depth_mm: 0.6, turned: false }, { text: 'A', height_mm: 15, depth_mm: 0.6, turned: false },
        { text: 'B', height_mm: 12, depth_mm: 0.6, turned: true }, { text: 'C', height_mm: 15, depth_mm: 0.6, turned: false }] } });
    same(labelled.lines, [labelled.status, 'The parts are 5 mm apart, and every cut face is closed flat.',
        'Labelled the cut faces A, B and C.', 'Undo puts the model back together.']);
    assert.equal(labelled.kind, 'ok');
    same(labelled.notes, []);
    const note = 'No room for the label B on that part of the cut face (even 5 mm tall): write on it by hand, or cut somewhere wider.';
    const tight = logic.fitSummary({ fit: { ...fit, labels: [{ text: 'A', height_mm: 6, depth_mm: 0.6 }], label_notes: [note, null] } });
    assert.ok(tight.lines.includes('Labelled the cut faces A.'));
    same(tight.notes, [note]);
    assert.equal(tight.kind, 'warn');
    assert.ok(!logic.fitSummary({ fit }).lines.some(l => /Labelled/.test(l)), 'no labels asked: nothing said of them');
});

test('Export offers "Each part its own object" for 3MF of a model in pieces, off unless ticked', () => {
    same(logic.exportParts({ format: '3mf', pieces: 4, ticked: false }), { shown: true, send: false });
    same(logic.exportParts({ format: '3mf', pieces: 4, ticked: true }), { shown: true, send: true });
    same(logic.exportParts({ format: '3mf', pieces: 1, ticked: true }), { shown: false, send: false }, 'one piece: an ordinary 3MF');
    same(logic.exportParts({ format: 'stl', pieces: 4, ticked: true }), { shown: false, send: false }, '3MF only');
    same(logic.exportParts({ format: '3MF', pieces: 2, ticked: true }), { shown: true, send: true });
    same(logic.exportParts(), { shown: false, send: false });
});

/* ---------------------------------------------------------------- the page */
test('every element the card uses is on the page, and Fit your printer sits under Flat bottom', () => {
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    const ids = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
    const used = new Set([...source.matchAll(/\$\('([A-Za-z0-9_-]+)'\)/g)].map(m => m[1]));
    for (const name of ['btnRepair', 'cardRepair']) used.delete(name);    // another card's, looked up only if there
    for (const id of used) assert.ok(ids.has(id), `#${id} is used by cut.js but missing from index.html`);
    for (const id of ['cutFitLine', 'cutFitNote', 'cutFitError', 'btnCutFit', 'btnLayOut', 'btnFitPrinter']) {
        assert.ok(source.includes(`'${id}'`), `cut.js drives #${id}`);
        assert.ok(ids.has(id), `#${id} is on the page`);
    }
    const card = html.slice(html.indexOf('id="cardCut"'), html.indexOf('</section>', html.indexOf('id="cardCut"')));
    const at = s => { const i = card.indexOf(s); assert.ok(i >= 0, s); return i; };
    assert.ok(at('id="cutFlatPart"') < at('id="cutFitPart"'), 'below the existing parts');
    assert.ok(at('id="cutFitPart"') < at('id="cutResult"'), 'the result box stays last, under all three');
    assert.match(card, />Fit your printer</);
    assert.match(card, /id="btnCutFit"[^>]*disabled[^>]*>Cut to fit</);
    assert.match(card, /id="btnLayOut"[^>]*disabled[^>]*>Lay out on the plate</);
    // Join the parts with: in Cut into parts, after the gap and before the Cut button;
    // None chosen, everything shut until a model is open, the details put away.
    const split = card.slice(card.indexOf('id="cutSplitPart"'), card.indexOf('id="cutFlatPart"'));
    const inSplit = s => { const i = split.indexOf(s); assert.ok(i >= 0, s); return i; };
    assert.ok(inSplit('id="cutGapRow"') < inSplit('id="cutJoin"') && inSplit('id="cutJoin"') < inSplit('id="btnCut"'));
    assert.match(split, /<span id="cutJoinLabel"[^>]*>Join the parts with<\/span>/);
    for (const [join, text] of [['none', 'None'], ['pin', 'Pins'], ['dowel', 'Dowels']]) {
        assert.match(split, new RegExp(`data-join="${join}"[^>]*disabled[^>]*>${text}<`), join);
    }
    assert.match(split, /data-join="none" role="radio" aria-checked="true" class="active"/);
    assert.match(split, /class="cut-join-more hidden" id="cutJoinMore"/);
    for (const id of ['cutJoinSize', 'cutJoinClear', 'cutJoinKey']) assert.match(split, new RegExp(`id="${id}"[^>]*disabled`), id);
    assert.match(split, /id="cutJoinKey" checked/, 'a key pin unless taken off');
    // Label both cut faces: under Join, before the Cut button; unticked and shut until a
    // model is open, its boxes put away until it is ticked.
    assert.ok(inSplit('id="cutJoinRow"') < inSplit('id="cutLabelRow"') && inSplit('id="cutLabelRow"') < inSplit('id="btnCut"'));
    assert.match(split, /<input type="checkbox" id="cutLabel" disabled[^>]*><span[^>]*>Label both cut faces<\/span>/);
    assert.match(split, /id="cutLabelHint"[^>]*>The same letters are cut into both faces, so you can tell which go together\. They are cut in, not raised, so the faces still meet flat\.</);
    assert.match(split, /class="cut-label-more hidden" id="cutLabelMore"/);
    assert.match(split, /<span[^>]*>Label<\/span>\s*<input type="text" id="cutLabelText" maxlength="8" placeholder="Auto: A, B, C…" disabled/);
    assert.match(split, /<span[^>]*>Letter size \(mm\)<\/span>\s*<input type="number" id="cutLabelSize"[^>]*placeholder="Auto" disabled/);
    // Fit your printer: its own box, unticked, before Cut to fit.
    const fitPart = card.slice(card.indexOf('id="cutFitPart"'), card.indexOf('id="cutResult"'));
    assert.match(fitPart, /<input type="checkbox" id="cutFitLabel" disabled><span[^>]*>Label the cut faces A, B, C… so you know which go together<\/span>/);
    assert.ok(fitPart.indexOf('id="cutFitLabel"') < fitPart.indexOf('id="btnCutFit"'));
    for (const id of ['cutLabel', 'cutLabelHint', 'cutLabelMore', 'cutLabelText', 'cutLabelSize', 'cutLabelMoreHint', 'cutFitLabel']) {
        assert.ok(source.includes(`$('${id}')`), `cut.js drives #${id}`);
    }
    // Export: the box is hidden and unticked until wanted, and app.js sends it only then.
    assert.match(html, /<label class="check hidden" id="exportPartsRow"[\s\S]*?<input type="checkbox" id="chkExportParts"><span[^>]*>Each part its own object<\/span>/);
    const app = fs.readFileSync(path.join(__dirname, '../ui/js/app.js'), 'utf8');
    assert.match(app, /if \(exportParts\(\)\.send\) args\.push\(true\);/, 'unticked, export is called exactly as before');
    assert.match(app, /api\(\)\.export_model_file\(\.\.\.args\)/);
    // Open in slicer sends the same box, and both say what the engine said of the parts.
    const slicer = fs.readFileSync(path.join(__dirname, '../ui/js/slicer.js'), 'utf8');
    assert.match(slicer, /const parts = !!\(app\(\)\.exportParts && app\(\)\.exportParts\(\)\.send\);/);
    assert.match(slicer, /fn\(id, \$\('selUnit'\)\.value, \$\('chkAlign'\)\.checked, full, parts\)/);
    assert.match(slicer, /app\(\)\.partsNote\(\(res\.result && res\.result\.parts_note\) \|\| ''\)/);
    assert.match(app, /exportParts: \(\) => exportParts\(\),/);
    assert.match(app, /showPartsNote\(res\.result\.parts_note\);/);
});

test('snap pins and a ball joint: chosen, sent and described', () => {
    const ok = logic.validateCut({ dir: 'across', position: 30, length: 60, keep: 'both', join: 'ball', size: '', clearance: '', keyed: true });
    assert.ok(ok.ok);
    assert.equal(ok.args[4].kind, 'ball');
    assert.equal(ok.args[4].count, 1, 'a ball turns anyway: no key');
    const snap = logic.validateCut({ dir: 'across', position: 30, length: 60, keep: 'both', join: 'snap', size: '', clearance: '', keyed: true });
    assert.equal(snap.args[4].kind, 'snap');
    assert.equal(snap.args[4].count, 2);
    assert.match(logic.joinHint({ join: 'snap', keep: 'both' }), /click/);
    assert.match(logic.joinHint({ join: 'ball', keep: 'both' }), /turns and tilts/);
    const ball = logic.summary({ cut: { keep: 'both', gap_mm: 14, connectors: { kind: 'ball', count: 1, diameter_mm: 10,
        ball_diameter_mm: 10, socket_depth_mm: 7.1, depth_mm: 7.1, clearance_mm: 0.2, apart_mm: 1.5, tilt_deg: 34, notes: [] } } },
    { kind: 'cut', dir: 'across' });
    const text = ball.lines.join(' ');
    assert.match(text, /10 mm ball joint/);
    assert.match(text, /1\.5 mm apart/);
    assert.match(text, /about 34°/);
    assert.match(text, /clicks/);
    const snapped = logic.summary({ cut: { keep: 'both', gap_mm: 17, connectors: { kind: 'snap', count: 2, keyed: true, diameter_mm: 10,
        key_diameter_mm: 7.5, depth_mm: 15, clearance_mm: 0.2, notes: [] } } }, { kind: 'cut', dir: 'across' });
    assert.match(snapped.lines.join(' '), /2 snap pins/);
    assert.match(snapped.lines.join(' '), /key snap pin/);
    assert.match(snapped.lines.join(' '), /until they click/);
});

test('an empty Clearance box shows the gap kept for this joint on this printer, else the usual', () => {
    const gaps = { printer: 'a', by: { pin: { mm: 0.275, remembered: true }, dowel: { mm: 0.2, remembered: false } } };
    const fdm = { id: 'a', technology: 'fdm' };
    assert.equal(logic.clearanceEmpty(fdm, 'pin', gaps), '0.275');
    assert.equal(logic.clearanceEmpty(fdm, 'dowel', gaps), '0.2');
    assert.equal(logic.clearanceEmpty(fdm, 'none', gaps), '0.2');
    assert.equal(logic.clearanceEmpty({ id: 'b', technology: 'resin' }, 'pin', gaps), '0.1', 'kept for another printer');
    assert.equal(logic.clearanceEmpty(null, 'pin', null), '0.2');
});
