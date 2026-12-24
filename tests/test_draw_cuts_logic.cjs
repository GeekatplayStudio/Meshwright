/*
 * Draw cuts (ui/js/draw_cuts.js), in the Cut card: where a cut lies as it is moved and
 * tilted, its joints on Auto and by hand, what the engine is sent and when, the words for
 * problems, savings and the result, and what the view is given to show; then the view's own
 * part (viewer.js: the shapes, the handles and their drags) and how the page is wired.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const source = read('ui/js/draw_cuts.js');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightDrawCuts;

const viewerContext = vm.createContext({ window: {}, document: { addEventListener() {} }, console });
viewerContext.self = viewerContext.window;
vm.runInContext(read('ui/vendor/three.bundle.min.js'), viewerContext);
viewerContext.THREE = viewerContext.window.THREE;
vm.runInContext(read('ui/js/viewer.js'), viewerContext);
const Viewer = viewerContext.window.ModelViewer;
const THREE = viewerContext.THREE;

const plain = v => JSON.parse(JSON.stringify(v));
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);
const near = (actual, expected, msg, eps = 1e-9) => {
    assert.equal(actual.length, expected.length, msg);
    actual.forEach((v, i) => assert.ok(Math.abs(v - expected[i]) < eps, `${msg || ''} [${actual}] is not [${expected}]`));
};

/* An arm along X, cut across at x = 30: what preview_cuts says of it. */
const CIRCLE = Array.from({ length: 32 }, (_, i) => [30, 10 * Math.cos(i * Math.PI / 16), 120 + 10 * Math.sin(i * Math.PI / 16)]);
const PEG = { vertices: [30, 0, 120, 30, 2, 120, 30, 0, 122, 36, 0, 120], faces: [0, 1, 2, 0, 1, 3, 1, 2, 3, 0, 2, 3] };
const jointSaid = (extra = {}) => ({
    id: 'j1', kind: 'tab', u: 0, v: 0, angle_deg: 0, width_mm: 10, thick_mm: 6, diameter_mm: null, depth_mm: 9,
    clearance_mm: 0.2, ridge: true, flip: false, ok: true, limits: { width_mm: [4, 14], thick_mm: [2, 8], depth_mm: [2, 12] }, shape: PEG, ...extra,
});
const said = (id, extra = {}) => ({
    id, ok: true, problems: [], frame: { origin: [30, 0, 120], u: [0, 1, 0], v: [0, 0, 1], n: [1, 0, 0] },
    outline: [CIRCLE], area_mm2: 314, thickness_mm: 20, joints: [jointSaid()], ...extra,
});
const arm = (id = 'c1', n = 1) => logic.newCut(id, n, { normal: [1, 0, 0], at: [30, 0, 120] });
const answered = (cut, extra) => logic.take({}, [plain(cut)], { cuts: [said(cut.id, extra)] })[cut.id];

/* ---------------------------------------------------------------- numbers and words */
test('lengths read as people write them, and lists as they say them', () => {
    assert.equal(logic.num(12), '12');
    assert.equal(logic.num(1.2000001), '1.2');
    assert.equal(logic.num(0.15), '0.15');
    assert.equal(logic.num(-0.001), '0', 'never "-0"');
    assert.equal(logic.num(null), '');
    assert.equal(logic.listWords(['A', 'B', 'C']), 'A, B and C');
    assert.equal(logic.mmPer('cm'), 10);
    assert.equal(logic.mmPer('in'), 25.4);
    assert.equal(logic.mmPer('furlong'), 1);
});

test('a typed number: a comma is a point, empty can mean Auto, and a refusal says what to type', () => {
    same(logic.typed('2,5'), { ok: true, value: 2.5, error: '' });
    same(logic.typed('', { empty: 0 }), { ok: true, value: 0, error: '' });
    same(logic.typed('', { empty: null }), { ok: true, value: null, error: '' }, 'an empty clearance is the usual');
    same(logic.typed('0', { min: 0, max: 1, empty: null }), { ok: true, value: 0, error: '' }, 'and 0 is a choice');
    assert.equal(logic.typed('x', { name: 'a width' }).error, 'Type a width in millimetres, such as 2.5.');
    assert.equal(logic.typed('').ok, false);
    assert.equal(logic.typed('7', { min: 0, max: 1, name: 'a clearance' }).error, 'Choose a clearance from 0 to 1 millimetres.');
    assert.equal(logic.typed('120', { min: -90, max: 90, name: 'an angle', unit: '°' }).error, 'Choose an angle from -90 to 90 degrees.');
});

test('a name is tidied, at most 40 characters, and never empty', () => {
    assert.equal(logic.name('  Left   wrist ', 'Cut 1'), 'Left wrist');
    assert.equal(logic.name('   ', 'Cut 1'), 'Cut 1');
    assert.equal([...logic.name('x'.repeat(60), 'Cut 1')].length, 40);
});

/* ---------------------------------------------------------------- where a cut lies */
test('a new cut goes through this limb only, with one joint kind on Auto: the locking tab', () => {
    const cut = arm();
    assert.equal(cut.name, 'Cut 1');
    assert.equal(cut.scope, 'limb');
    same(cut.joint, { mode: 'auto', kind: 'tab', items: [] });
    assert.equal(cut.ticked, true);
    same(logic.payload(cut), { id: 'c1', name: 'Cut 1', normal: [1, 0, 0], at: [30, 0, 120], scope: 'limb',
        joint: { mode: 'auto', kind: 'tab', items: [] } }, 'exactly what the engine is sent');
});

test('the tilt lines are square to the cut and to each other, whichever way it faces', () => {
    for (const n of [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, -1], [0.6, 0, 0.8], [1, 2, 0.5], [-0.1, 0.1, -3]]) {
        const a = logic.axes(n);
        for (const [p, q] of [[a.n, a.h], [a.n, a.k], [a.h, a.k]]) assert.ok(Math.abs(p[0] * q[0] + p[1] * q[1] + p[2] * q[2]) < 1e-9, String(n));
        for (const v of [a.n, a.h, a.k]) assert.ok(Math.abs(Math.hypot(...v) - 1) < 1e-9);
    }
    same(logic.tiltWords(arm()), { a: 'Tilt up or down (°)', b: 'Turn left or right (°)' });
    same(logic.tiltWords(logic.newCut('c', 1, { normal: [0, 0, 1], at: [0, 0, 1] })), { a: 'Tilt front to back (°)', b: 'Tilt side to side (°)' });
});

test('moving goes along the way the cut faces, in millimetres whatever the model is made in', () => {
    const cut = arm();
    logic.move(cut, 5, 1);
    near(cut.at, [35, 0, 120]);
    logic.move(cut, 0, 1);
    near(cut.at, [30, 0, 120], 'back where it was drawn');
    logic.move(cut, 5, 10);
    near(cut.at, [30.5, 0, 120], 'a model in centimetres: 5 mm is half a unit');
});

test('tilting turns about the middle of the cut, keeps the first way\'s meaning, and goes back exactly', () => {
    const cut = arm();
    logic.tilt(cut, 'a', 30);
    const n = logic.basis(cut).n;
    near([Math.hypot(...n)], [1]);
    assert.ok(Math.abs(Math.abs(n[2]) - 0.5) < 1e-9, 'up or down by 30 degrees');
    near(cut.at, [30, 0, 120]);
    logic.tilt(cut, 'b', 20);
    const b = logic.basis(cut);
    for (const [p, q] of [[b.n, b.h], [b.n, b.k], [b.h, b.k]]) assert.ok(Math.abs(p[0] * q[0] + p[1] * q[1] + p[2] * q[2]) < 1e-9);
    logic.tilt(cut, 'a', 0);
    logic.tilt(cut, 'b', 0);
    same(logic.basis(cut).n, [1, 0, 0]);
    logic.tilt(cut, 'a', 400);
    assert.equal(cut.tilt.a, 90, 'kept in range');
});

/* ---------------------------------------------------------------- joints */
test('changing a joint on Auto makes the cut by hand, starting from what Auto placed', () => {
    const cut = arm();
    const answer = answered(cut);
    assert.equal(logic.edit(cut, answer, 'j1', { width_mm: 8 }), true);
    same(cut.joint, { mode: 'hand', kind: 'tab', items: [{ id: 'j1', kind: 'tab', u: 0, v: 0, angle_deg: 0, width_mm: 8, thick_mm: 6,
        diameter_mm: 0, depth_mm: 9, clearance_mm: null, ridge: true, flip: false }] }, 'the rest as placed; the clearance still the printer\'s usual');
    assert.ok(!('shape' in cut.joint.items[0]) && !('limits' in cut.joint.items[0]), 'what was only for showing is not sent back');
    logic.toAuto(cut);
    same(cut.joint, { mode: 'auto', kind: 'tab', items: [] }, 'Back to Auto');
});

test('before Auto has said where the joints are, there is nothing to change', () => {
    const cut = arm();
    assert.equal(logic.items(cut, null), null);
    assert.equal(logic.edit(cut, null, 'j1', { u: 1 }), false);
    assert.equal(cut.joint.mode, 'auto');
    const answer = answered(cut);
    logic.move(cut, 3, 1);
    assert.equal(logic.items(cut, answer), null, 'nor from an answer about where the cut was');
    logic.toAuto(cut, 'none');
    same(logic.items(cut, answer), [], 'no joint is known at once');
});

test('a joint\'s kind can change: its sizes are worked out again; a ball\'s depth never is sent', () => {
    const cut = arm();
    const answer = answered(cut);
    logic.edit(cut, answer, 'j1', { kind: 'pin' });
    const j = cut.joint.items[0];
    same([j.kind, j.width_mm, j.diameter_mm, j.depth_mm, j.ridge], ['pin', 0, 0, 0, false]);
    assert.equal(logic.itemOf({ id: 'j1', kind: 'ball', diameter_mm: 8, depth_mm: 5 }).depth_mm, 0);
});

test('a joint is added in free space, inside the outline and clear of the others; a ball stays alone', () => {
    const cut = arm();
    const answer = answered(cut, { joints: [jointSaid({ kind: 'pin', width_mm: 0, thick_mm: 0, diameter_mm: 4 })] });
    assert.equal(logic.add(cut, answer, 1), 'j2');
    const [a, b] = cut.joint.items;
    assert.equal(b.kind, 'pin', 'one like the last');
    assert.ok(Math.hypot(b.u, b.v) < 9, 'on the face');
    assert.ok(Math.hypot(a.u - b.u, a.v - b.v) > 5, 'away from the first');
    same([b.diameter_mm, b.depth_mm, b.clearance_mm], [0, 0, null], 'its size left to the engine');

    const ball = arm();
    const ballSaid = answered(ball, { joints: [jointSaid({ kind: 'ball', diameter_mm: 8 })] });
    assert.equal(logic.addProblem(ball, ballSaid), 'A ball joint has to be the only joint on its cut.');
    assert.equal(logic.add(ball, ballSaid, 1), '');
    assert.equal(ball.joint.mode, 'auto', 'nothing changed');
    assert.match(logic.addProblem(arm(), null), /^Wait until/);
});

test('a free place keeps off a hole in the middle of the face', () => {
    const ring = r => Array.from({ length: 40 }, (_, i) => [r * Math.cos(i * Math.PI / 20), r * Math.sin(i * Math.PI / 20)]);
    const [u, v] = logic.freePlace([ring(20), ring(8)], []);
    assert.ok(Math.hypot(u, v) > 10 && Math.hypot(u, v) < 18);
    same(logic.freePlace([], []), [0, 0]);
});

test('the last joint taken off leaves the cut with none, by hand', () => {
    const cut = arm();
    const answer = answered(cut);
    assert.equal(logic.remove(cut, answer, 'j1'), true);
    same(logic.payload(cut).joint, { mode: 'hand', kind: 'tab', items: [] });
    assert.equal(logic.describe(cut, answer), 'No joint');
});

test('another unit: the joints and the cut stay where they are on the model', () => {
    const cut = arm();
    const answer = answered(cut);
    logic.edit(cut, answer, 'j1', { u: 2 });
    logic.move(cut, 5, 1);
    const at = cut.at.slice();
    logic.rescale([cut], 'mm', 'cm');
    assert.equal(cut.joint.items[0].u, 20);
    assert.equal(cut.moved, 50);
    same(cut.at, at);
});

test('which way a joint\'s place boxes go is said in words, from the face itself', () => {
    same(logic.placeWords({ u: [0, 1, 0], v: [0, 0, 1] }), { u: 'Front to back (mm)', v: 'Up and down (mm)' });
    same(logic.placeWords({ u: [0.7, 0.7, 0], v: [0.6, -0.6, 0.5] }), { u: 'Side to side (mm)', v: 'Front to back (mm)' }, 'never the same word twice');
    assert.equal(logic.sideLine({ kind: 'tab', flip: false }), 'The tab is on the part that stays.');
    assert.equal(logic.sideLine({ kind: 'ball', flip: true }), 'The ball is on the part that moves away.');
});

/* ---------------------------------------------------------------- the posable ball */
const POSABLE = { id: 'j1', kind: 'posable', u: 1.5, v: -0.5, diameter_mm: 9, clearance_mm: 0.15, fit: 'hold', flip: true, depth_mm: 6, ok: true,
    limits: { diameter_mm: [6, 11] }, shape: PEG };
const posable = (change = {}) => {
    const cut = arm();
    logic.toAuto(cut, 'posable');
    Object.assign(cut.joint, change);
    return cut;
};

test('a posable ball on Auto: the fit goes with it, through this limb only, and the fit alone keeps it on Auto', () => {
    const cut = arm();
    cut.scope = 'all';
    logic.toAuto(cut, 'posable');
    assert.equal(cut.scope, 'limb');
    same(logic.payload(cut).joint, { mode: 'auto', kind: 'posable', fit: 'hold', items: [] });
    assert.equal(logic.edit(cut, null, 'j1', { fit: 'free' }), true, 'even before the engine has placed it');
    same(logic.payload(cut).joint, { mode: 'auto', kind: 'posable', fit: 'free', items: [] });
    same(Object.keys(logic.payload(arm()).joint), ['mode', 'kind', 'items'], 'the other kinds are sent as before');
    logic.toAuto(cut, 'tab');
    assert.ok(!('fit' in logic.payload(cut).joint));
});

test('a posable ball by hand keeps only what was chosen: place, size and side stay the engine\'s', () => {
    const cut = posable();
    const answer = answered(cut, { joints: [POSABLE] });
    same(logic.items(cut, answer)[0].u, 1.5, 'shown where it was placed');
    assert.equal(logic.edit(cut, answer, 'j1', { diameter_mm: 8 }), true);
    same(logic.payload(cut).joint, { mode: 'hand', kind: 'posable', items: [{ id: 'j1', kind: 'posable', u: 0, v: 0, placed: false,
        diameter_mm: 8, clearance_mm: null, fit: 'hold', flip: null }] }, 'and nothing that does not apply to a ball');
    same(logic.items(cut, answer).map(j => [j.u, j.v]), [[1.5, -0.5]]);
    logic.edit(cut, answer, 'j1', { flip: false });
    logic.edit(cut, answer, 'j1', { fit: 'free' });
    logic.edit(cut, answer, 'j1', { u: 2 });
    same(logic.payload(cut).joint.items[0], { id: 'j1', kind: 'posable', u: 2, v: -0.5, placed: true, diameter_mm: 8, clearance_mm: null, fit: 'free', flip: false },
        'moved by hand: now it stays there, the other way as it was');
    logic.toAuto(cut);
    same(logic.payload(cut).joint, { mode: 'auto', kind: 'posable', fit: 'free', items: [] }, 'Back to Auto keeps the fit');
});

test('a posable ball dragged across the face goes from where it was placed', () => {
    const cut = posable();
    const answer = answered(cut, { joints: [POSABLE] });
    logic.edit(cut, answer, 'j1', { diameter_mm: 8 });
    const start = plain(cut);
    const was = { ...answer, cutKey: logic.cutKey(cut) };
    logic.drag(cut, start, was, 'joint:j1', [0, 1, 0.5], 1);
    same([cut.joint.items[0].u, cut.joint.items[0].v, cut.joint.items[0].placed], [2.5, 0, true]);
    same(sceneOf([posable()], { c1: answered(posable(), { joints: [POSABLE] }) }, { open: 'c1', picked: 'j1' }).handles.map(h => h.id),
        ['move', 'tilt-a', 'tilt-b', 'joint:j1'], 'nothing to turn it by');
});

test('which part has the ball: the one chosen, or the one Auto picked and why', () => {
    assert.equal(logic.ballLine(null, undefined), 'Auto picks the side that looks to have more room for it.');
    assert.equal(logic.ballLine(null, true), 'Auto picked the part that moves away: there looks to be more room for it that way.');
    assert.doesNotMatch(source, /tilts further/, 'the engine judges it from the shape; it has not measured the tilt');
    assert.equal(logic.ballLine(false, true), 'The ball is on the part that stays.');
});

test('one posable ball to a cut: another joint is refused, and why', () => {
    const cut = posable();
    const answer = answered(cut, { joints: [POSABLE] });
    assert.match(logic.addProblem(cut, answer), /^A posable ball has to be the only joint on its cut/);
    assert.equal(logic.add(cut, answer, 1), '');
    assert.equal(cut.joint.mode, 'auto');
});

test('a joint turned into a posable ball and back is a clean one of its kind', () => {
    const cut = arm();
    cut.scope = 'all';
    const answer = answered(cut);
    logic.edit(cut, answer, 'j1', { kind: 'posable' });
    assert.equal(cut.scope, 'limb');
    same(cut.joint.items[0], { id: 'j1', kind: 'posable', u: 0, v: 0, placed: false, diameter_mm: 0, clearance_mm: null, fit: 'hold', flip: null });
    logic.edit(cut, answer, 'j1', { kind: 'pin' });
    same(cut.joint.items[0], { id: 'j1', kind: 'pin', u: 0, v: 0, angle_deg: 0, width_mm: 0, thick_mm: 0, diameter_mm: 0, depth_mm: 0,
        clearance_mm: null, ridge: false, flip: false });
});

test('a row says it is a posable ball, its size, and that it is free when it is', () => {
    const cut = posable();
    assert.equal(logic.describe(cut, null), 'Posable ball');
    assert.equal(logic.describe(cut, answered(cut, { joints: [POSABLE] })), 'Posable ball, 9 mm across');
    logic.edit(cut, null, 'j1', { fit: 'free' });
    const answer = answered(cut, { joints: [{ ...POSABLE, fit: 'free' }] });
    assert.equal(logic.describe(cut, answer), 'Posable ball, free, 9 mm across');
    logic.edit(cut, answer, 'j1', { flip: true });
    assert.equal(logic.describe(cut, answer), 'Posable ball, free, set by hand');
});

const MOTION = { success: true, state_id: 12, cut_id: 'c1', tilt: { smallest_deg: 22, largest_deg: 46, turns_all_round: true, turn_deg: 360,
    rows: [{ toward: [0, 1, 0], deg: 46 }, { toward: [0, -1, 0], deg: 22 }, { toward: [0, 0, 1], deg: 30 }, { toward: [0, 0, -1], deg: 30 }] },
    pull: { clear: true, needed_mm: 9.5, squeeze_mm: 0.3, message: 'The limb can be pulled straight off.' }, gap_mm: 0.5,
    message: 'Tilts 22 to 46 degrees and turns all the way round.', notes: ['The body is thin here.'] };

test('how far it moves: the engine\'s words, the gap, the pull and the notes', () => {
    const said = logic.motion(MOTION);
    same(said.lines, ['Tilts 22 to 46 degrees and turns all the way round.', 'Widest gap at the edge when it is straight: 0.5 mm.']);
    same(said.pull, { stuck: false, text: 'The limb can be pulled straight off.' });
    same(said.notes, ['The body is thin here.']);
    assert.equal(said.rows.length, 4);
    const bare = logic.motion({ success: true, tilt: { smallest_deg: 10, largest_deg: 20 }, pull: { clear: false } });
    same(bare.lines, ['Tilts 10 to 20 degrees, depending on the way it leans.']);
    assert.equal(bare.pull.stuck, true);
    assert.match(bare.pull.text, /cannot be pulled/);
    same(logic.motion({}), { lines: [], pull: null, notes: [], rows: [] });
    same(logic.motion({ tilt: { smallest_deg: 41.8, largest_deg: 42.3 } }).lines, ['Tilts 42 degrees every way.'], 'a range only when the two differ');
});

test('the ring starts at the middle of the ball, off the face, and opens towards the part that moves whichever part has the ball', () => {
    const cut = posable(), motion = logic.motion(MOTION).rows;
    const fan = (flip, unitMm = 1) => sceneOf([cut], { c1: answered(cut, { joints: [{ ...POSABLE, u: 0, v: 0, diameter_mm: 10, depth_mm: 9.2, clearance_mm: 0.2, flip }] }) },
        { open: 'c1', motion, per: unitMm }).cuts[0].fan;
    // depth = the ball's height off the face + its radius + the clearance: 4 mm here.
    near(fan(false).at, [34, 0, 120], 'on the part that stays, it stands into the part that moves', 1e-9);
    near(fan(true).at, [26, 0, 120], 'on the part that moves, into the part that stays', 1e-9);
    near(fan(false, 10).at, [30.4, 0, 120], 'a model in centimetres', 1e-9);
    for (const f of [fan(false), fan(true)]) f.rim.forEach(p => assert.ok(p[0] > f.at[0], 'the rim is on the side of the part that moves'));
});

test('the ring on the model reaches as far as the limb tilts each way, round in order, only for the open cut', () => {
    const { at, rim } = logic.reach(logic.motion(MOTION).rows, [30, 0, 120], [1, 0, 0], 10);
    same(at, [30, 0, 120]);
    rim.forEach(p => assert.ok(Math.abs(Math.hypot(p[0] - 30, p[1], p[2] - 120) - 10) < 1e-9, 'all as far from the ball'));
    const tilts = rim.map(p => Math.round(Math.acos((p[0] - 30) / 10) * 180 / Math.PI));
    same([tilts.length, tilts[(tilts.indexOf(46) + 2) % 4]], [4, 22], 'opposite ways are opposite: neighbours are next to each other');
    assert.equal(logic.reach([{ toward: [0, 1, 0], deg: 5 }], [0, 0, 0], [1, 0, 0], 10), null);
    const cut = posable(), answers = { c1: answered(cut, { joints: [POSABLE] }) };
    const motion = logic.motion(MOTION).rows;
    assert.ok(sceneOf([cut], answers, { open: 'c1', motion }).cuts[0].fan);
    assert.equal(sceneOf([cut], answers, { open: '', motion }).cuts[0].fan, null);
    assert.equal(sceneOf([cut], answers, { open: 'c1' }).cuts[0].fan, null);
    assert.notEqual(sceneOf([cut], answers, { open: 'c1', motion }).cuts[0].stamp, sceneOf([cut], answers, { open: 'c1' }).cuts[0].stamp);
});

test('after Make, a posable ball: how far it tilts, how to press it in, and nothing promised', () => {
    const cut = posable();
    const { lines } = logic.made({ made: { parts: 2, gap_mm: 5, cuts: [{ id: 'c1', name: 'Wrist', joint: 'posable', notes: [], gap_edge_mm: 0.46,
        tilt: { smallest_deg: 21.7, largest_deg: 46.2 } }] } }, [cut]);
    assert.ok(lines.includes('Wrist: tilts 22 to 46 degrees, and a gap of up to 0.46 mm shows at its edge, worked out from the shapes.'));
    const how = lines.find(l => l.startsWith('Posable balls:'));
    assert.match(how, /press the ball straight into its socket/);
    assert.match(how, /depends on your printer, so try it with a test print first/);
    assert.doesNotMatch(lines.join(' '), /click|will hold|holds its pose/);
    const without = logic.made({ made: { cuts: [{ id: 'c1', joint: 'posable', notes: [] }] } }, [cut]).lines.join(' ');
    assert.doesNotMatch(without, /tilts \d|NaN|undefined/, 'left out when the engine did not say');
    const even = logic.made({ made: { cuts: [{ id: 'c1', name: 'Wrist', joint: 'posable', notes: [], tilt: { smallest_deg: 42.1, largest_deg: 41.9 } }] } }, [cut]).lines;
    assert.ok(even.includes('Wrist: tilts 42 degrees every way, worked out from the shapes.'));
});

/* ---------------------------------------------------------------- asking the engine */
test('only ticked cuts are sent, and an answer counts only for the cut as it was asked about', () => {
    const a = arm('c1', 1), b = arm('c2', 2);
    b.ticked = false;
    same(logic.sent([a, b]).map(c => c.id), ['c1']);
    const answer = answered(a);
    assert.equal(logic.isFresh(a, answer), true);
    a.name = 'Wrist';
    assert.equal(logic.isFresh(a, answer), true, 'a name changes nothing about the cut');
    logic.tilt(a, 'a', 5);
    assert.equal(logic.isFresh(a, answer), false);
    assert.equal(logic.samePlane(a, answer), false);
    const c = arm();
    const was = answered(c);
    logic.edit(c, was, 'j1', { u: 1 });
    assert.equal(logic.isFresh(c, was), false);
    assert.equal(logic.samePlane(c, was), true, 'the face is the same one: its joints can still be dragged');
    const key = logic.askKey('t1#state #1', [a], 'mm', 'p/fdm');
    assert.notEqual(key, logic.askKey('t2#state #1', [a], 'mm', 'p/fdm'), 'another tab');
    assert.notEqual(key, logic.askKey('t1#state #2', [a], 'mm', 'p/fdm'), 'another step of the model');
    assert.notEqual(key, logic.askKey('t1#state #1', [a], 'mm', 'q/resin'), 'another printer: another usual clearance');
});

test('what was said about a cut not asked about again is kept; an answer about no cut of ours is not', () => {
    const a = arm('c1', 1), b = arm('c2', 2);
    const first = logic.take({}, [a, b], { cuts: [said('c1'), said('c2')] });
    const next = logic.take(first, [a], { cuts: [said('c1', { ok: false }), said('zz')] });
    same(Object.keys(next), ['c1', 'c2']);
    assert.equal(next.c1.res.ok, false);
    assert.equal(next.c2, first.c2);
});

/* A clock and an engine the test moves by hand. */
function asking() {
    const timers = new Map(), asked = [], done = [];
    let n = 0;
    const asker = logic.asker({
        later: (fn, ms) => { timers.set(++n, { fn, ms }); return n; },
        cancel: id => timers.delete(id),
        ask: args => new Promise(resolve => asked.push({ args, answer: resolve })),
        done: (key, res, args) => done.push([key, res, args]),
    });
    return {
        asker, asked, done, timers,
        tick: () => { const all = [...timers.values()]; timers.clear(); all.forEach(t => t.fn()); },
        answer: async (i, res) => { asked[i].answer(res); await new Promise(r => setImmediate(r)); },
    };
}

test('quick changes ask once, about the last of them', async () => {
    const t = asking();
    t.asker.want('a', 'A');
    t.asker.want('b', 'B');
    t.asker.want('c', 'C');
    assert.equal(t.timers.size, 1);
    assert.equal([...t.timers.values()][0].ms, logic.ASK_MS);
    t.tick();
    same(t.asked.map(q => q.args), ['C']);
    await t.answer(0, 'yes');
    same(t.done, [['c', 'yes', 'C']]);
    t.asker.want('c', 'C');
    assert.equal(t.timers.size, 0, 'asked already');
});

test('one question is out at a time, and an answer no longer wanted is dropped', async () => {
    const t = asking();
    t.asker.want('a', 'A', 0);
    t.tick();
    t.asker.want('b', 'B', 0);
    t.tick();
    assert.equal(t.asked.length, 1, 'the next waits');
    await t.answer(0, 'old');
    same(t.done, [], 'about the list as it was: dropped');
    same(t.asked.map(q => q.args), ['A', 'B'], 'and the list as it is is asked about');
    await t.answer(1, 'new');
    same(t.done, [['b', 'new', 'B']]);
});

test('a list that goes away and comes back while the first check is out is asked about again', async () => {
    const t = asking();
    t.asker.want('a', 'A', 0);
    t.tick();
    t.asker.want('', null);                     // the only cut unticked
    await t.answer(0, 'old');
    same(t.done, []);
    t.asker.want('a', 'A', 0);                  // and ticked again: it waited for an answer for ever
    t.tick();
    assert.equal(t.asked.length, 2);
    await t.answer(1, 'new');
    same(t.done, [['a', 'new', 'A']]);
});

test('nothing is asked while a handle is dragged; letting go asks once', async () => {
    const t = asking();
    t.asker.want('a', 'A');
    t.asker.hold(true);
    assert.equal(t.timers.size, 0);
    t.asker.want('b', 'B', 0);
    assert.equal(t.timers.size, 0);
    t.asker.hold(false);
    t.asker.want('c', 'C', 0);
    t.tick();
    same(t.asked.map(q => q.args), ['C']);
});

test('another model: whatever is out is never heard of again; a failure can be asked again', async () => {
    const t = asking();
    t.asker.want('a', 'A', 0);
    t.tick();
    t.asker.reset();
    t.asker.want('a', 'A2', 0);
    t.tick();
    await t.answer(0, 'late');
    same(t.done, []);
    await t.answer(1, 'ok');
    same(t.done, [['a', 'ok', 'A2']]);
    t.asker.again();
    assert.equal(t.asked.length, 3);
});

/* ---------------------------------------------------------------- what is said */
test('problems are the engine\'s words; a cut that cannot be made always says something', () => {
    const cut = arm();
    const list = logic.problems(answered(cut, { ok: false, problems: [
        { level: 'stop', code: 'pin_edge', message: 'This pin is too close to the edge. Move it in, or make it narrower.', joint_id: 'j1' },
        { level: 'note', code: 'other', message: 'Thin here.', joint_id: null }, { level: 'stop', message: ' ' }] }));
    same(list, [{ level: 'stop', message: 'This pin is too close to the edge. Move it in, or make it narrower.', joint: 'j1' },
        { level: 'note', message: 'Thin here.', joint: null }]);
    same(logic.problems(answered(cut, { ok: false })), [{ level: 'stop', message: 'This cut cannot be made here. Move it, or untick it.', joint: null }]);
    same(logic.problems(null), []);
});

test('a row says its joint in a line', () => {
    const cut = arm();
    assert.equal(logic.describe(cut, null), 'Locking tab', 'before the engine has answered');
    assert.equal(logic.describe(cut, answered(cut)), 'Locking tab, 10 × 6 mm');
    cut.scope = 'all';
    assert.equal(logic.describe(cut, answered(cut)), 'Locking tab, 10 × 6 mm, through the whole model');
    cut.scope = 'main';
    assert.equal(logic.describe(cut, answered(cut)), 'Locking tab, 10 × 6 mm, through the whole model, small bits left on');
    same(['all', 'main', 'limb', 'else', undefined].map(logic.scopeOf), ['all', 'main', 'limb', 'limb', 'limb']);
    const pins = arm();
    logic.toAuto(pins, 'pin');
    const two = answered(pins, { joints: ['j1', 'j2'].map(id => jointSaid({ id, kind: 'pin', diameter_mm: 5 })) });
    assert.equal(logic.describe(pins, two), '2 pins, 5 mm across');
    logic.edit(pins, two, 'j2', { kind: 'tab' });
    assert.equal(logic.describe(pins, two), '1 pin and 1 locking tab, placed by hand');
    logic.toAuto(pins, 'none');
    assert.equal(logic.describe(pins, two), 'No joint');
    same(logic.jointTitle([{ kind: 'pin' }, { kind: 'tab' }, { kind: 'pin' }], 2), 'Pin 2');
});

test('Make waits for a check, says which cut stops it and why; a note stops nothing', () => {
    const a = arm('c1', 1), b = arm('c2', 2);
    const stop = { ok: false, problems: [{ level: 'stop', message: 'There is not enough material behind this pin. Make it shorter.', joint_id: 'j1' }] };
    const note = { problems: [{ level: 'note', message: 'Thin here.', joint_id: null }] };
    const state = (one, two, extra = {}) => logic.ready({ cuts: [a, b], answers: { c1: answered(a, one), c2: answered(b, two) }, fresh: true, ...extra });
    same(state(note, {}), { ok: true, line: '', kind: '' });
    same(state(stop, {}), { ok: false, line: 'Cut 1 cannot be made yet. There is not enough material behind this pin. Make it shorter.', kind: 'stop' });
    assert.match(state(stop, stop).line, /^Cut 1 and Cut 2 cannot be made yet\. See what to change beside each one/);
    same(state({}, {}, { fresh: false }), { ok: false, line: 'Checking the cuts…', kind: 'wait' });
    same(state({}, {}, { error: 'Run Repair first.' }), { ok: false, line: 'Run Repair first.', kind: 'error' });
    assert.equal(state({}, {}, { busy: true }).ok, false);
    a.ticked = false;
    assert.equal(state(stop, {}).ok, true, 'an unticked cut holds nothing back');
    b.ticked = false;
    assert.equal(state({}, {}).line, 'Tick at least one cut to make it.');
    same([0, 1, 2].map(logic.makeLabel), ['Make the cuts', 'Make 1 cut', 'Make 2 cuts']);
    assert.equal(logic.partsLine(1, 2), 'This cut gives 2 parts.');
    assert.equal(logic.partsLine(3, 4), 'These 3 cuts give 4 parts.');
});

test('the savings: both figures, with the engine\'s note; out of date after a change, not after a new name', () => {
    const res = { before: { support_cm3: 39.8, height_mm: 169 }, after: { support_cm3: 6.7, tallest_mm: 76 }, saved_percent: 83, note: 'Not a slicer\'s figure.' };
    same(logic.savings(res), { lines: ['Space to support: about 83% less (6.7 cm³, was 39.8 cm³).', 'Tallest part: 76 mm (the model is 169 mm tall now).'],
        note: 'Not a slicer\'s figure.' });
    assert.match(logic.savings({ ...res, saved_percent: -12 }).lines[0], /about 12% more/);
    assert.equal(logic.savings({ ...res, before: { support_cm3: 0, height_mm: 50 }, after: { support_cm3: 0, tallest_mm: 50 }, saved_percent: null }).lines[0],
        'Space to support: none, before or after.');
    assert.match(logic.savings({ ...res, note: '' }).note, /space under overhangs.*slicer/, 'the note is never left out');
    const cut = arm();
    const key = logic.savingsKey([cut], 'mm', 'p/fdm');
    cut.name = 'Wrist';
    assert.equal(logic.savingsKey([cut], 'mm', 'p/fdm'), key);
    logic.move(cut, 1, 1);
    assert.notEqual(logic.savingsKey([cut], 'mm', 'p/fdm'), key);
});

test('after Make: what was made, how the parts go together, the notes, and Undo', () => {
    const a = arm('c1', 1), b = arm('c2', 2);
    logic.toAuto(b, 'none');
    const out = logic.made({ made: { parts: 3, gap_mm: 5, cuts: [{ id: 'c1', name: 'Cut 1', joint: 'tab', notes: ['Print it slowly.'] }, { id: 'c2', name: 'Cut 2', joint: 'none', notes: [] }] } }, [a, b]);
    assert.equal(out.status, 'Made 2 cuts: 3 parts.');
    assert.equal(out.lines[0], 'Made 2 cuts: 3 parts. They were moved 5 mm apart.');
    const uneven = logic.made({ made: { parts: 3, gap_mm: 5, cuts: [{ id: 'c1', gap_mm: 5.1 }, { id: 'c2', gap_mm: 6.5 }] } }, [a, b]);
    assert.equal(uneven.lines[0], 'Made 2 cuts: 3 parts. They were moved 5.1 to 6.5 mm apart.', 'a longer peg needs more room');
    assert.match(out.lines.join(' '), /Locking tabs:.*No joint: glue.*Undo puts the model back as it was, and your list of cuts with it\.$/);
    same(out.notes, ['Cut 1: Print it slowly.']);
    assert.equal(logic.made({}, [a]).status, 'Made 1 cut.', 'a short answer still says what was done');
    assert.match(logic.putAway('t1#state #3', 't1#state #4'), /Undo brings them back/);
    assert.match(logic.putAway('t1#state #4', 't1#state #3'), /Redo brings them back/);
});

/* ---------------------------------------------------------------- what the view shows */
const sceneOf = (cuts, answers, extra = {}) => logic.scene({ cuts, open: '', picked: '', answers, per: 1, modelSize: 100, ...extra });

test('ticked cuts are shown, the open one with its sheet and handles; an unticked one only while open', () => {
    const a = arm('c1', 1), b = arm('c2', 2);
    b.ticked = false;
    const answers = { c1: answered(a), c2: answered(b) };
    let scene = sceneOf([a, b], answers);
    same(scene.cuts.map(c => c.id), ['c1']);
    same([scene.cuts[0].sheet, scene.handles], [null, []]);
    same(scene.cuts[0].loops, [CIRCLE], 'the outline as the engine gave it');
    same(scene.cuts[0].shapes.map(s => s.vertices), [PEG.vertices]);
    scene = sceneOf([a, b], answers, { open: 'c2', picked: 'j1' });
    same(scene.cuts.map(c => [c.id, c.faint, !!c.sheet]), [['c1', true, false], ['c2', false, true]]);
    same(scene.handles.map(h => h.id), ['move', 'tilt-a', 'tilt-b', 'joint:j1', 'spin:j1']);
    same(sceneOf([a], answers, { open: 'c1', handles: false }).handles, [], 'none while a line is being drawn');
});

test('the sheet covers the cut face and a little more, not the whole model', () => {
    const a = arm();
    const { sheet } = sceneOf([a], { c1: answered(a) }, { open: 'c1' }).cuts[0];
    near(sheet.at, [30, 0, 120], 'over its middle', 1e-6);
    for (const half of sheet.half) assert.ok(half > 10 && half < 20, String(half));
});

test('until the engine has looked again, the outline and the joints move with the cut', () => {
    const a = arm();
    const answers = { c1: answered(a) };
    logic.move(a, 4, 1);
    let cut = sceneOf([a], answers, { open: 'c1' }).cuts[0];
    near(cut.loops[0][0], [34, 10, 120]);
    near(cut.shapes[0].vertices.slice(9), [40, 0, 120]);
    same(sceneOf([a], answers, { open: 'c1', picked: 'j1' }).handles.map(h => h.id), ['move', 'tilt-a', 'tilt-b'],
        'a joint cannot be dragged on a face not yet described');
    logic.move(a, 0, 1);
    logic.tilt(a, 'b', 90);
    cut = sceneOf([a], answers, { open: 'c1' }).cuts[0];
    const n = logic.basis(a).n;
    for (const p of cut.loops[0]) assert.ok(Math.abs((p[0] - 30) * n[0] + p[1] * n[1] + (p[2] - 120) * n[2]) < 1e-9, 'still lying in the cut');
});

test('a joint moved or turned by hand is drawn there at once', () => {
    const a = arm();
    const answers = { c1: answered(a) };
    logic.edit(a, answers.c1, 'j1', { u: 3, v: -1 });
    near(sceneOf([a], answers).cuts[0].shapes[0].vertices, [30, 3, 119, 30, 5, 119, 30, 3, 121, 36, 3, 119]);
    logic.edit(a, answers.c1, 'j1', { u: 0, v: 0, angle_deg: 90 });
    near(sceneOf([a], answers).cuts[0].shapes[0].vertices.slice(3, 6), [30, 0, 122], 'a quarter turn, from u towards v');
    logic.remove(a, answers.c1, 'j1');
    same(sceneOf([a], answers).cuts[0].shapes, [], 'taken off: gone at once');
});

test('a joint with a problem that stops the cut is marked, until it is changed', () => {
    const a = arm();
    const answers = { c1: answered(a, { ok: false, problems: [{ level: 'stop', message: 'Too close.', joint_id: 'j1' }] }) };
    assert.equal(sceneOf([a], answers).cuts[0].shapes[0].bad, true);
    logic.edit(a, answers.c1, 'j1', { u: -1 });
    assert.equal(sceneOf([a], answers).cuts[0].shapes[0].bad, false);
});

test('a cut is built again only when something about it changed', () => {
    const a = arm('c1', 1), b = arm('c2', 2);
    const answers = { c1: answered(a), c2: answered(b) };
    const one = sceneOf([a, b], answers, { open: 'c1' }), two = sceneOf([a, b], answers, { open: 'c1' });
    same(one.cuts.map(c => c.stamp), two.cuts.map(c => c.stamp));
    logic.move(a, 1, 1);
    const three = sceneOf([a, b], answers, { open: 'c1' });
    assert.notEqual(three.cuts[0].stamp, one.cuts[0].stamp);
    assert.equal(three.cuts[1].stamp, one.cuts[1].stamp);
});

test('handles stand clear of one another however small the cut is on screen', () => {
    const a = arm();
    const answers = { c1: answered(a) };
    for (const pixel of [0.01, 1, 5]) {
        const at = sceneOf([a], answers, { open: 'c1', picked: 'j1', pixel }).handles.map(h => h.at);
        for (let i = 0; i < at.length; i++) {
            for (let j = 0; j < i; j++) assert.ok(Math.hypot(...at[i].map((v, k) => v - at[j][k])) > 30 * pixel, `${i} and ${j} at ${pixel}`);
        }
    }
});

test('a handle dragged changes the cut from how it was when the drag began, never piling up', () => {
    const a = arm();
    const answer = answered(a);
    const start = plain(a);
    for (const mm of [1, 7, 4.04]) logic.drag(a, start, answer, 'move', mm, 1);
    assert.equal(a.moved, 4);
    near(a.at, [34, 0, 120]);
    const turned = arm();
    logic.drag(turned, plain(turned), answer, 'tilt-a', 20 * 180 / Math.PI, 1);
    assert.equal(turned.tilt.a, 87, 'far past the side, it nears a right angle and no more');
    logic.drag(turned, plain(arm()), answer, 'tilt-a', 2, 1);
    assert.equal(turned.tilt.a, 2, 'a small pull is what it says');
});

test('a joint dragged goes where the pointer goes on the face; a press alone changes nothing', () => {
    const a = arm();
    const answer = answered(a);
    const start = plain(a);
    assert.equal(logic.drag(a, start, answer, 'joint:j1', [0, 0, 0], 1), false);
    assert.equal(a.joint.mode, 'auto', 'still Auto');
    logic.drag(a, start, answer, 'joint:j1', [0, 2, 1], 1);
    logic.drag(a, start, answer, 'joint:j1', [0, 3, -1.26], 1);
    assert.equal(a.joint.mode, 'hand');
    same([a.joint.items[0].u, a.joint.items[0].v], [3, -1.3]);
    const b = arm();
    logic.drag(b, { ...plain(b), reach: 10 }, answered(b), 'spin:j1', [0, -10, 10], 1);
    assert.equal(b.joint.items[0].angle_deg, 90, 'the handle that turns the tab is now straight up');
    const c = arm();
    logic.drag(c, plain(c), answered(c), 'joint:j1', [0, 0.1, 0], 10);
    assert.equal(c.joint.items[0].u, 1, 'a model in centimetres: a tenth of a unit is 1 mm');
});

/* ---------------------------------------------------------------- the view's own part */
function viewerWithModel() {
    const viewer = Object.create(Viewer.prototype);
    const handlers = {};
    viewer.handlers = handlers;
    viewer.scene = new THREE.Scene();
    viewer.needsRender = false;
    viewer.controls = { enabled: true, target: new THREE.Vector3() };
    viewer.renderer = { domElement: { style: {}, clientHeight: 600, addEventListener: (type, fn) => { handlers[type] = fn; },
        getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 600 }), setPointerCapture() {}, releasePointerCapture() {} } };
    viewer.camera = new THREE.PerspectiveCamera(40, 800 / 600, 0.1, 20000);
    const box = new THREE.BoxGeometry(80, 20, 20);
    box.rotateX(-Math.PI / 2);
    viewer.modelOffset = new THREE.Vector3(0, 10, 0);
    box.translate(0, 10, 0);
    box.computeBoundingBox();
    viewer.modelGroup = new THREE.Group();
    viewer.mesh = new THREE.Mesh(box, new THREE.MeshBasicMaterial());
    viewer.modelGroup.add(viewer.mesh);
    viewer.scene.add(viewer.modelGroup);
    viewer.camera.position.set(60, 40, 150);
    viewer.camera.lookAt(0, 10, 0);
    viewer.camera.updateMatrixWorld();
    return viewer;
}
const CUT = { id: 'c1', stamp: 'a', loops: [[[10, -5, -5], [10, 5, -5], [10, 5, 5], [10, -5, 5]]], normal: [1, 0, 0], faint: false,
    sheet: { at: [10, 0, 0], u: [0, 1, 0], v: [0, 0, 1], half: [8, 8] }, shapes: [{ id: 'j1', ...PEG, picked: false, bad: false }] };

test('the view: cuts are drawn in the model\'s own coordinates, turn with it, and are built once', () => {
    const viewer = viewerWithModel();
    assert.equal(viewer.showDrawnCuts({ cuts: [CUT], handles: [{ id: 'move', look: 'slide', kind: 'along', at: [18, 0, 0], along: [1, 0, 0], from: [10, 0, 0] }] }), true);
    assert.equal(viewer.needsRender, true);
    const d = viewer.drawnCuts;
    assert.equal(d.group.parent, viewer.modelGroup);
    const p = new THREE.Vector3(18, 2, 3).applyMatrix4(d.group.matrixWorld);
    near(p.toArray(), viewer.toViewer([18, 2, 3]).toArray(), 'as every other point of the model');
    const node = d.cuts.get('c1').node;
    viewer.showDrawnCuts({ cuts: [CUT], handles: [] });
    assert.equal(d.cuts.get('c1').node, node, 'the same stamp: left alone');
    assert.equal(d.handleNodes.size, 0);
    viewer.showDrawnCuts({ cuts: [{ ...CUT, stamp: 'b' }], handles: [] });
    assert.notEqual(d.cuts.get('c1').node, node);
    viewer.hideDrawnCuts();
    assert.equal(d.group.parent, null);
    assert.equal(d.cuts.size, 0);
    viewer.mesh = null;
    assert.equal(viewer.showDrawnCuts({ cuts: [CUT] }), false, 'no model, nothing drawn');
});

test('the view: a point, the line of sight to it, and the pointer over it all agree', () => {
    const viewer = viewerWithModel();
    const point = [10, 3, -4];
    const at = viewer.drawnScreen(point);
    near(viewer.drawnFacePoint({ at: point, normal: [1, 0, 0] }, ...at), point, 'in a plane through it', 1e-6);
    near(viewer.levelPoint(...at, point), point, 'and level with it', 1e-6);
    const look = viewer.lookAlong(point);
    near([Math.hypot(...look)], [1]);
    const further = viewer.drawnScreen(point.map((v, i) => v + look[i] * 20));
    near(further, at, 'further along the line of sight is the same place on screen', 1e-6);
    const ahead = viewer.lookAhead(), centre = viewer.lookAlong(viewer.toModel(new THREE.Vector3(0, 10, 0)));
    near(ahead, centre, 'the way the view faces is the line of sight through its middle', 1e-6);
});

test('the view: a press on a handle drags it and reaches nothing else; elsewhere the view turns', () => {
    const viewer = viewerWithModel();
    viewerContext.requestAnimationFrame = fn => fn();
    viewer.initDrawnCuts();
    const heard = [];
    const handle = { id: 'move', look: 'slide', kind: 'along', at: [18, 0, 0], along: [1, 0, 0] };
    viewer.showDrawnCuts({ cuts: [CUT], handles: [handle], onDrag: (...a) => heard.push(a) });
    const a = viewer.drawnScreen([18, 0, 0]), b = viewer.drawnScreen([18.1, 0, 0]);
    let stopped = 0;
    const send = (type, [x, y], extra = {}) => viewer.handlers[type]({ button: 0, buttons: 0, pointerId: 1, clientX: x, clientY: y,
        preventDefault() {}, stopImmediatePropagation() { stopped++; }, ...extra });
    send('pointerdown', [a[0] + 60, a[1]]);
    assert.equal(stopped, 0, 'off the handle: not taken');
    send('pointerdown', a, { shiftKey: true });
    assert.equal(stopped, 0, 'a key held: not taken');
    send('pointerdown', a);
    assert.equal(stopped, 1);
    assert.equal(viewer.controls.enabled, false, 'the view stays still');
    const to = [a[0] + (b[0] - a[0]) * 50, a[1] + (b[1] - a[1]) * 50];
    send('pointermove', to, { buttons: 1 });
    send('pointerup', to);
    same(heard.map(h => h[2]), ['start', 'move', 'move', 'end']);
    assert.ok(Math.abs(heard.at(-1)[1] - 5) < 0.6, `5 units along it: ${heard.at(-1)[1]}`);
    assert.equal(viewer.controls.enabled, true);

    heard.length = 0;
    send('pointerdown', a);
    viewer.endDrawnDrag(false);
    same(heard.map(h => h[2]), ['start', 'cancel']);
    assert.equal(viewer.endDrawnDrag(false), false, 'a second end finds nothing');
    viewer.pointPicker = () => {};
    stopped = 0;
    send('pointerdown', a);
    assert.equal(stopped, 0, 'while a line is drawn, clicks are for the line');
});

test('the view: a joint\'s handle is put away while its face is seen from the edge', () => {
    const viewer = viewerWithModel();
    const handles = [{ id: 'joint:j1', look: 'joint', kind: 'face', at: [10, 0, 0], normal: [1, 0, 0] }];
    viewer.camera.position.set(10, 10, 150);
    viewer.camera.lookAt(10, 10, 0);
    viewer.showDrawnCuts({ cuts: [], handles, onDrag() {} });
    assert.equal(viewer.drawnHandleAt(...viewer.drawnScreen([10, 0, 0])), null);
    viewer.camera.position.set(120, 40, 100);
    viewer.camera.lookAt(0, 10, 0);
    viewer.turnDrawnHandles();
    assert.equal(viewer.drawnHandleAt(...viewer.drawnScreen([10, 0, 0])).id, 'joint:j1');
});

test('the view: a drag looking straight along a handle\'s line goes up and down the screen', () => {
    const viewer = viewerWithModel();
    viewer.camera.position.set(200, 10, 0);
    viewer.camera.lookAt(0, 10, 0);
    const axis = viewer.drawnScreenAxis({ at: [10, 0, 0], along: [1, 0, 0] });
    assert.equal(axis[0], 0);
    assert.ok(axis[1] < 0, 'up is further');
    assert.equal(Viewer.drawnTravel([3, 4], 3, 4), 1);
    assert.equal(Viewer.drawnTravel([0, 0], 50, 50), 0);
});

test('the view: a click that only just missed the model takes its nearest point', () => {
    const viewer = viewerWithModel();
    viewer.modelPointAt = x => (x >= 100 ? { point: [x, 0, 0], normal: [0, 0, 1] } : null);
    assert.equal(viewer.nearModelPoint(120, 50)[0], 120);
    assert.ok(viewer.nearModelPoint(90, 50)[0] >= 100);
    assert.equal(viewer.nearModelPoint(40, 50), null, 'a clear miss is a miss');
});

test('the view: a point dragged on the far side of a limb stays there, not on the side in front', () => {
    // Found in the window (2.23.0): a curved cut's point at the back of the neck, dragged, went to the chin.
    const viewer = viewerWithModel();
    viewer.mesh.material.side = THREE.DoubleSide;    // as every model's is
    viewer.camera.position.set(0, 10, 150);          // looking straight through the bar, at its near side
    viewer.camera.lookAt(0, 10, 0);
    viewer.camera.updateMatrixWorld();
    const back = [0, 10, 0], to = viewer.drawnScreen([2, 10, 0]);
    near(viewer.modelPointAt(...to).point, [2 * 140 / 160, -10, 0], 'a plain look takes the near side', 1e-6);
    near(viewer.modelPointAt(...to, back, 5).point, [2, 10, 0], 'a point on the far side keeps to it', 1e-6);
    near(viewer.modelPointAt(...to, back).point, [2 * 140 / 160, -10, 0], 'within reach the nearest surface is kept', 1e-6);
    assert.equal(viewer.hitsAt(...to).length, 2);
    const handle = { id: 'point:1', kind: 'surface', look: 'point', at: back };
    let told = null;
    viewer.drawnCuts = { onDrag: (id, value) => { told = value; }, handles: [handle], handleNodes: new Map() };
    viewer.beginDrawnDrag({ pointerId: 1, ...{ clientX: viewer.drawnScreen(back)[0], clientY: viewer.drawnScreen(back)[1] } }, handle);
    viewer.moveDrawnDrag(...to);
    near(told, [2, 10, 0], 'the drag keeps it on the far side', 1e-6);
});

test('the view: drawn cuts stay out of pictures whatever is shown meanwhile, and come back after', () => {
    const viewer = viewerWithModel();
    const capture = () => { viewer.capture = { hidden: [viewer.drawnCuts.group].filter(g => g.visible) }; viewer.capture.hidden.forEach(g => { g.visible = false; }); };
    const end = () => { const c = viewer.capture; viewer.capture = null; c.hidden.forEach(g => { g.visible = true; }); };
    assert.match(read('ui/js/viewer.js'), /c\.hidden\.forEach\(o => \{ o\.visible = true; \}\);/, 'as endCapture puts things back');
    viewer.showDrawnCuts({ cuts: [CUT] });
    const { group } = viewer.drawnCuts;
    capture();
    viewer.showDrawnCuts({ cuts: [{ ...CUT, stamp: 'b' }] });
    assert.equal(group.visible, false, 'a row was pressed while the pictures are taken');
    end();
    assert.equal(group.visible, true);
    capture();
    viewer.hideDrawnCuts();
    end();
    assert.equal(group.visible, false, 'taken away meanwhile: it does not come back');
    viewer.capture = { hidden: [] };
    viewer.showDrawnCuts({ cuts: [CUT] });
    assert.equal(group.visible, false, 'nor does one first shown meanwhile get in');
    end();
    assert.equal(group.visible, true);
    assert.equal(group.parent, viewer.modelGroup);
});

test('the colour brush, or moving a piece, takes the clicks from whatever was using them', () => {
    const viewer = viewerWithModel();
    let told = 0;
    viewer.setPointPicker(() => {}, () => { told++; });
    viewer.setBrush({ mode: 'paint' });
    assert.equal(told, 1);
    assert.equal(viewer.pointPicker, null, 'a click paints, and does nothing else');
    viewer.setBrush({ radius: 2 });
    assert.equal(told, 1);
    const move = read('ui/js/viewer.js');
    assert.match(move.slice(move.indexOf('    beginMove(selected'), move.indexOf('this.moveVerts = vertices')), /this\.releasePointPicker\(\);/);
});

test('clicks are lent to one thing at a time, and the other is told', () => {
    const viewer = viewerWithModel();
    let told = 0;
    viewer.setPointPicker(() => {}, () => { told++; });
    viewer.setPointPicker(() => {});
    assert.equal(told, 1);
    viewer.setPointPicker(null);
    assert.equal(told, 1, 'given back in the ordinary way: nothing to say');
    assert.match(read('ui/js/hollow.js'), /v\.setPointPicker\(onPick, \(\) => \{ picking = false; render\(\); \}\);/);
});

/* ---------------------------------------------------------------- how it is wired */
test('the page: shut until wanted and remembered, in the Cut card, every id there', () => {
    const html = read('ui/index.html');
    const card = html.slice(html.indexOf('id="cardCut"'), html.indexOf('</section>', html.indexOf('id="cardCut"')));
    const fold = card.match(/<details[^>]*id="drawFold"[^>]*>/)[0];
    assert.match(fold, /data-fold="draw-cuts"/);
    assert.ok(!/\sopen\b/.test(fold), 'collapsed by default');
    assert.ok(card.indexOf('id="cutSplitPart"') < card.indexOf('id="drawFold"') && card.indexOf('id="drawFold"') < card.indexOf('id="figureFold"'));
    const ids = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
    for (const [, id] of source.matchAll(/\$\('([A-Za-z0-9_-]+)'\)/g)) assert.ok(ids.has(id), `#${id} is used by draw_cuts.js but missing from index.html`);
    assert.match(card, /id="drawError" role="alert"/);
    assert.match(card, /id="drawState" role="status"/);
    assert.ok(html.indexOf('js/cut.js') < html.indexOf('js/draw_cuts.js'));
    const section = card.slice(card.indexOf('id="cutDrawPart"'), card.indexOf('id="cutFigurePart"'));
    for (const text of [section, source.slice(source.indexOf('*/'))]) {
        assert.doesNotMatch(text, /cut_to_fit|build_mm/, 'nothing of a plate: cuts come from the shape alone');
    }
});

test('a row\'s buttons keep their place: what comes and goes is under them, and nothing slides the list', () => {
    const row = source.slice(source.indexOf('function rowHtml('), source.indexOf('function editorHtml('));
    assert.ok(row.indexOf('data-act="remove"') > 0 && row.indexOf('data-act="remove"') < row.indexOf('data-problems=""'));
    assert.ok(row.indexOf('data-act="remove"') < row.indexOf('dc-unticked'));
    const added = source.slice(source.indexOf('function addCut('), source.indexOf('function addLevel('));
    assert.match(added, /scrollIntoView\(\{ behavior: 'instant'/);
});

test('the bridge: the four calls, named as agreed, and how a tab left behind treats them', () => {
    const app = read('app.py');
    for (const [name, args] of [['cut_from_line', 'a, b, view, scale_unit'], ['preview_cuts', 'cuts, scale_unit, printer_id'],
        ['cuts_savings', 'cuts, scale_unit, printer_id'], ['check_motion', 'cuts, cut_id, scale_unit, printer_id'], ['make_cuts', 'cuts, gap_mm, labels, scale_unit, printer_id']]) {
        assert.ok(app.includes(`svc.${name}(${args})`), name);
        assert.ok(source.includes(`bridge('${name}')`), `${name} is called`);
    }
    assert.match(app, /@_heavy\("make_cuts"\)/);
    assert.match(app, /@_heavy\("check_motion"\)/);
    assert.doesNotMatch(app, /@_heavy\("preview_cuts"\)/, 'a look never waits behind a long job');
    const tabs = read('ui/js/tabs.js');
    const quiet = tabs.slice(tabs.indexOf('const QUIET'), tabs.indexOf(']);', tabs.indexOf('const QUIET')));
    for (const name of ['cut_from_line', 'preview_cuts', 'cuts_savings', 'check_motion']) assert.ok(quiet.includes(`'${name}'`), name);
    assert.ok(!quiet.includes('make_cuts'), 'a change that finished in another tab is announced');
    assert.match(tabs, /make_cuts: 'Making the cuts'/);
    assert.match(tabs, /window\.meshwrightDrawCuts\.leave\(\)/);
});

test('one thing at a time in the view: the Cut card\'s sheet gives way to the cuts drawn', () => {
    const cut = read('ui/js/cut.js');
    const place = cut.slice(cut.indexOf('function placePlane()'), cut.indexOf('function dragged('));
    assert.ok(place.indexOf('drawn.showing()') > 0 && place.indexOf('drawn.showing()') < place.indexOf('v.showCutPlane('));
    assert.match(read('ui/js/figure_split.js'), /'cutDrawPart'/, 'and Split a figure\'s Show does too');
    assert.equal((read('ui/js/app.js').match(/meshwrightDrawCuts\.refresh\(/g) || []).length, 3, 'every model result, a turn, and no model');
});

/* ---------------------------------------------------------------- the page's own part */
/* Enough of a page to run the section on: a node answers for whatever is looked up in it. */
class Node {
    constructor(dataset = {}) {
        Object.assign(this, { dataset: { ...dataset }, on: {}, found: {}, near: {}, attrs: {}, value: '', textContent: '', innerHTML: '', disabled: false,
            inert: false, open: true, checked: false, style: {}, set: new Set() });
        this.classList = { add: c => this.set.add(c), remove: c => this.set.delete(c), contains: c => this.set.has(c),
            toggle: (c, on) => { if (on === undefined ? !this.set.has(c) : on) this.set.add(c); else this.set.delete(c); } };
    }
    querySelector(sel) { return (this.found[sel] = this.found[sel] || new Node()); }
    querySelectorAll() { return []; }
    closest(sel) { return this.near[sel] || null; }
    contains() { return false; }
    matches() { return true; }
    setAttribute(k, v) { this.attrs[k] = v; }
    getAttribute(k) { return this.attrs[k]; }
    removeAttribute(k) { delete this.attrs[k]; }
    addEventListener(t, f) { (this.on[t] = this.on[t] || []).push(f); }
    fire(t, e = {}) { for (const f of this.on[t] || []) f({ target: this, type: t, preventDefault() {}, stopPropagation() {}, ...e }); }
    focus() {}
    scrollIntoView() {}
    getBoundingClientRect() { return { top: 0 }; }
}
const settled = async () => { for (let i = 0; i < 30; i++) await null; };

/* Two models open, a and b, one step each. `later(name)` holds that call until it is let go. */
function section() {
    const nodes = new Proxy({}, { get: (t, id) => (t[id] = t[id] || new Node()) });
    const env = { calls: [], hold: {}, timers: [], toasts: [], tab: 'a', printer: { id: 'p', technology: 'fdm', nozzle_mm: 0.4 }, size: 10, picker: null, shown: 0, problems: [] };
    const doc = new Node(), win = new Node();
    doc.getElementById = id => nodes[id];
    doc.querySelector = () => null;
    doc.createElement = () => new Node();
    doc.body = doc.activeElement = new Node();
    const call = (name, answer) => async (...args) => {
        env.calls.push([name, ...plain(args)]);
        const on = env.tab;
        if (env.hold[name]) await new Promise(r => { env.hold[name] = r; });
        // As tabs.js: an answer for a tab that is no longer on screen is not the page's to draw.
        return env.tab === on ? answer(...args) : { success: false, stale: true };
    };
    Object.assign(win, {
        t: i18n.t, meshwrightI18n: i18n,
        meshwright: { hasModel: true, setStatus() {}, toast: (...a) => env.toasts.push(a), dismissToast() {},
            showModel: res => { nodes.stateBadge.textContent = `state #${res.state_id}`; win.meshwrightDrawCuts.refresh(res); return true; } },
        meshwrightTabs: { get active() { return env.tab; } },
        meshwrightPrinter: { current: () => env.printer },
        viewer: { mesh: {}, modelSize: () => 100, lookAhead: () => [0, 1, 0], setLineHover() {}, hideCutPlane() {}, hideDrawnCuts() {}, showDrawnCuts() { env.shown++; },
            viewPose: () => null, drawnPixel: () => 0.1, setPointPicker(fn, taken) { env.picker = fn; env.taken = taken; } },
        pywebview: { api: {
            cut_from_line: call('cut_from_line', () => ({ success: true, normal: [1, 0, 0], at: [30, 0, 120] })),
            preview_cuts: call('preview_cuts', cuts => ({ success: true, parts: 2, cuts: cuts.map(c => said(c.id, { problems: env.problems, joints: [jointSaid({ width_mm: env.size })] })) })),
            cuts_savings: call('cuts_savings', () => ({ success: true, before: {}, after: {} })),
            check_motion: call('check_motion', () => MOTION),
            make_cuts: call('make_cuts', cuts => ({ success: true, state_id: 2, made: { parts: 2, cuts: cuts.map(c => ({ id: c.id, name: c.name, joint: 'tab' })) } })),
        } },
    });
    nodes.selUnit.value = 'mm';
    nodes.stateBadge.textContent = 'state #1';
    const ctx = vm.createContext({ window: win, document: doc, console, clearTimeout: t => { env.timers[t - 1] = null; }, setTimeout: fn => env.timers.push(fn) });
    vm.runInContext(source, ctx);
    doc.fire('DOMContentLoaded');
    const draw = win.meshwrightDrawCuts;
    draw.refresh({ operation: 'load' });
    const s = {
        env, nodes, win, doc, draw,
        async run() { for (let i = 0; i < 6; i++) { const due = env.timers; env.timers = []; due.forEach(f => f && f()); await settled(); } },
        async cut() {
            nodes.btnDrawCut.fire('click');
            env.picker({ point: [30, -10, 120] });
            env.picker({ point: [30, 10, 120] });
            await s.run();
        },
        /* What a box in the open row holds is changed, as leaving it does. */
        type(f, value, { cut = 'c1', joint } = {}) {
            const n = new Node({ f });
            n.value = value;
            n.near = { 'li[data-id]': new Node({ id: cut }), ...(joint ? { 'li[data-joint]': new Node({ joint }) } : {}) };
            nodes.drawList.fire('change', { target: n });
        },
        act(act, { cut = 'c1', joint } = {}) {
            const b = new Node({ act });
            b.near = { 'button[data-act]': b, 'li[data-id]': new Node({ id: cut }), ...(joint ? { 'li[data-joint]': new Node({ joint }) } : {}) };
            nodes.drawList.fire('click', { target: b });
        },
        /* The pointer goes down on Make, which takes what was being typed, and comes up there. */
        async pressMake(typing = () => {}) {
            assert.equal(nodes.btnDrawMake.disabled, false, 'it can be pressed');
            nodes.btnDrawMake.fire('pointerdown');
            typing();
            const lands = !nodes.btnDrawMake.disabled;
            win.fire('pointerup');
            if (lands) nodes.btnDrawMake.fire('click');
            await settled();
            return lands;
        },
        to(tab) { draw.leave(); env.tab = tab; nodes.stateBadge.textContent = 'state #1'; draw.refresh({ operation: 'load' }, { tabSwitch: true }); },
        called: name => env.calls.filter(c => c[0] === name),
        joints: () => nodes.drawList.querySelector('li[data-id="c1"]').querySelector('.dc-joints').innerHTML,
    };
    return s;
}

test('between two models nothing acts on the list: not Make, not typing, not Draw, and the buttons are off', async () => {
    const s = section();
    await s.cut();
    assert.equal(s.nodes.btnDrawMake.disabled, false);
    s.draw.leave();                             // the tab is being switched or closed; the next model is not here yet
    for (const id of ['btnDrawMake', 'btnDrawCut', 'btnDrawLevel', 'btnDrawSavings']) assert.equal(s.nodes[id].disabled, true, id);
    assert.equal(s.nodes.drawList.inert, true);
    const before = s.env.calls.length;
    for (const id of ['btnDrawMake', 'btnDrawCut', 'btnDrawLevel', 'btnDrawSavings']) s.nodes[id].fire('click');
    s.type('name', 'Neck');
    s.type('moved', '7');
    s.act('motion');
    s.act('remove');
    await s.run();
    assert.equal(s.env.calls.length, before);
    s.draw.refresh({ operation: 'load' }, { tabSwitch: true });          // the same one after all
    await s.run();
    const [sent] = s.called('preview_cuts').at(-1)[1];
    same([sent.name, sent.at], ['Cut 1', [30, 0, 120]], 'nothing was changed either');
    assert.equal(s.nodes.btnDrawMake.disabled, false);
});

test('even without being told: a list whose tab or step is not the one on screen is not made', async () => {
    const s = section();
    await s.cut();
    s.env.tab = 'b';
    s.nodes.btnDrawMake.fire('click');
    s.env.tab = 'a';
    s.nodes.stateBadge.textContent = 'state #3';
    s.nodes.btnDrawMake.fire('click');
    await s.run();
    same(s.called('make_cuts'), []);
});

test('Make names the model it is for, so the engine can refuse another', async () => {
    same(logic.modelOf('t12#state #34'), { tab: 't12', step: 34 });
    same(logic.modelOf(''), { tab: '', step: null });
    const s = section();
    await s.cut();
    await s.pressMake();
    const [call] = s.called('make_cuts');
    same(call.slice(2), [null, null, 'mm', 'p', 'a', 1]);
    assert.match(read('app.py'), /def make_cuts\(self, cuts, gap_mm=None, labels=None, scale_unit: str = "mm", printer_id: str = "",\s+tab_id: str = "", state_id=None\)/);
});

test('cuts drawn and not made are counted for their tab, while its model is as it was', async () => {
    const s = section();
    await s.cut();
    assert.equal(s.draw.unmade('a', 1), 1);
    assert.equal(s.draw.unmade('b', 1), 0);
    s.to('b');
    assert.equal(s.draw.unmade('a', 1), 1, 'from another tab too');
    s.to('a');
    await s.run();
    await s.pressMake();
    assert.equal(s.draw.unmade('a', 2), 0, 'made: nothing is waiting on the model as it is now');
});

test('the same printer edited, or read again, is another question; its size is not', async () => {
    assert.notEqual(logic.printerKey({ id: 'p', technology: 'fdm', nozzle_mm: 0.4 }), logic.printerKey({ id: 'p', technology: 'fdm', nozzle_mm: 0.8 }));
    assert.equal(logic.printerKey({ id: 'p', nozzle_mm: 0.4, build_mm: [1, 2, 3], name: 'A' }), logic.printerKey({ id: 'p', nozzle_mm: 0.4 }));
    assert.match(read('ui/js/printer.js'), /nozzle_mm: chosen\.technology === 'resin' \? null/, 'printer.js gives it');
    const s = section();
    await s.cut();
    s.nodes.btnDrawSavings.fire('click');
    await s.run();
    const old = () => /Out of date/.test(s.nodes.drawSavings.innerHTML);
    assert.equal(old(), false);
    let asked = s.called('preview_cuts').length;
    for (const event of ['meshwright:printer', 'meshwright:my-printers']) {
        s.doc.fire(event);
        assert.equal(s.nodes.btnDrawMake.disabled, true, 'Make waits for the answer');
        await s.run();
        assert.equal(s.called('preview_cuts').length, ++asked, event);
        assert.equal(s.nodes.btnDrawMake.disabled, false);
    }
    assert.equal(old(), false, 'the same answer: the savings still hold');
    s.env.size = 4.5;                                                    // a gap kept for it was changed elsewhere
    s.doc.fire('meshwright:printer');
    await s.run();
    assert.equal(old(), true);
});

test('cuts being made in one tab leave the other tab free', async () => {
    const s = section();
    await s.cut();
    s.to('b');
    await s.run();
    await s.cut();
    s.env.hold.make_cuts = true;
    await s.pressMake();
    await s.run();
    assert.equal(s.nodes.btnDrawMake.textContent, 'Making the cuts…');
    assert.equal(s.nodes.btnDrawCut.disabled, true);
    s.to('a');
    await s.run();
    assert.equal(s.nodes.btnDrawMake.textContent, 'Make 1 cut');
    same(['btnDrawMake', 'btnDrawCut', 'btnDrawSavings'].map(id => s.nodes[id].disabled), [false, false, false]);
    assert.equal(s.nodes.drawList.inert, false);
    await s.cut();
    assert.equal(s.draw.unmade('a', 1), 2);
    s.env.hold.make_cuts();                                              // the other tab's answer comes now
    await s.run();
    assert.equal(s.nodes.btnDrawMake.textContent, 'Make 2 cuts');
});

test('a tab left while a line is being worked out does not keep the next one from drawing', async () => {
    const s = section();
    s.env.hold.cut_from_line = true;
    await s.cut();
    assert.equal(s.nodes.btnDrawCut.disabled, true);
    s.to('b');
    assert.equal(s.nodes.btnDrawCut.disabled, false);
});

test('the brush turned on while a line is drawn stops the drawing', async () => {
    const s = section();
    s.nodes.btnDrawCut.fire('click');
    assert.equal(s.nodes.btnDrawCut.textContent, 'Stop drawing');
    s.env.taken();
    assert.equal(s.nodes.btnDrawCut.textContent, 'Draw a cut');
    assert.ok(s.nodes.drawBanner.set.has('hidden'));
});

test('Make pressed straight after a name is typed: made at once, under that name', async () => {
    const s = section();
    await s.cut();
    const asked = s.called('preview_cuts').length;
    assert.equal(await s.pressMake(() => s.type('name', 'Neck')), true, 'the click lands');
    assert.equal(s.called('make_cuts')[0][1][0].name, 'Neck');
    assert.equal(s.called('preview_cuts').length, asked, 'a name is nothing to check');
});

test('Make pressed straight after a number is typed: checked first, then made by itself', async () => {
    const s = section();
    await s.cut();
    assert.equal(await s.pressMake(() => s.type('moved', '4')), true, 'the click lands');
    same(s.called('make_cuts'), [], 'not before it is checked');
    await s.run();
    same(s.called('preview_cuts').at(-1)[1][0].at, [34, 0, 120]);
    same(s.called('make_cuts').map(c => c[1][0].at), [[34, 0, 120]]);
});

test('that press makes nothing if the check finds something, or if the cuts changed since', async () => {
    const stop = section();
    await stop.cut();
    stop.env.problems = [{ level: 'stop', message: 'The cut misses the limb.', joint_id: null }];
    await stop.pressMake(() => stop.type('moved', '40'));
    await stop.run();
    same(stop.called('make_cuts'), []);
    assert.match(stop.nodes.drawReady.textContent, /The cut misses the limb/);

    for (const then of [s => s.type('moved', '5'), s => s.type('name', 'Neck'), s => s.to('b'), s => s.doc.fire('meshwright:printer'), s => s.nodes.btnDrawCut.fire('click')]) {
        const s = section();
        await s.cut();
        await s.pressMake(() => s.type('moved', '4'));
        then(s);
        await s.run();
        same(s.called('make_cuts'), [], String(then));
    }
});

test('the header of a cut\'s only joint folds and opens', async () => {
    const s = section();
    await s.cut();
    assert.match(s.joints(), /aria-expanded="true"/, 'open to start with');
    s.act('pick', { joint: 'j1' });
    assert.match(s.joints(), /aria-expanded="false"/);
    s.type('name', 'Neck');
    await s.run();
    assert.match(s.joints(), /aria-expanded="false"/, 'and stays so');
    s.act('pick', { joint: 'j1' });
    assert.match(s.joints(), /aria-expanded="true"/);
});

test('a number that cannot be used: said in our words, kept in mind, and Make waits until it is put right', async () => {
    const s = section();
    await s.cut();
    for (const [f, text, joint, words] of [['clearance_mm', '3', 'j1', /Choose a clearance from 0 to 1 millimetres/], ['moved', 'x', '', /Type a distance in millimetres/],
        ['tilt-a', '120', '', /Choose an angle from -90 to 90 degrees/], ['width_mm', '-2', 'j1', /Choose a width from 0 to 100/], ['angle_deg', '500', 'j1', /from -180 to 180 degrees/],
        ['u', 'abc', 'j1', /Type a distance/], ['depth_mm', '1000', 'j1', /Choose a depth/]]) {
        s.type(f, text, { joint });
        assert.equal(s.nodes.btnDrawMake.disabled, true, f);
        assert.match(s.nodes.drawReady.textContent, /^Cut 1 cannot be made yet\. /);
        assert.match(s.nodes.drawReady.textContent, words);
        await s.run();
        s.type('name', `Cut 1`);
        assert.equal(s.nodes.btnDrawMake.disabled, true, 'another change does not let it through');
        s.type(f, f === 'moved' ? '1' : f === 'tilt-a' ? '5' : '0.5', { joint });
        await s.run();
        assert.equal(s.nodes.btnDrawMake.disabled, false, `${f} put right`);
    }
    s.type('moved', '', {});
    s.type('ticked', '');
    s.act('remove');
    assert.equal(s.draw.unmade('a', 1), 0, 'nothing is left of it with its cut');
});

test('a posable ball takes less clearance than the others, in its box and in the words', () => {
    assert.equal(logic.limit('clearance_mm', 'tab').max, 1);
    assert.equal(logic.limit('clearance_mm', 'posable').max, 0.6);
    assert.match(logic.typed('0.8', logic.limit('clearance_mm', 'posable')).error, /from 0 to 0\.6 millimetres/);
    assert.match(source, /data-f="clearance_mm" min="0" max="\$\{logic\.limit\('clearance_mm', j\.kind\)\.max\}"/);
    const typed = { a: { cut: 'c1', joint: 'j1', kind: 'tab', f: 'clearance_mm' }, b: { cut: 'c1', joint: '', f: 'moved' }, c: { cut: 'c9', joint: '', f: 'moved' } };
    const cut = posable();
    same(Object.keys(logic.typedLeft(typed, [cut], {})), ['a', 'b'], 'kept while Auto has not said which joints there are');
    same(Object.keys(logic.typedLeft(typed, [cut], { c1: answered(cut, { joints: [POSABLE] }) })), ['b'], 'the tab it was typed for is a ball now');
});

test('cuts changed while the movement is checked: that answer is dropped, and it stays said once they have been looked at again', async () => {
    const s = section();
    await s.cut();
    const out = () => s.nodes.drawList.querySelector('li[data-id="c1"]').querySelector('.dc-motion').querySelector('.dc-motion-out').innerHTML;
    s.type('kind', 'posable');
    await s.run();
    s.env.hold.check_motion = true;
    s.act('motion');
    s.env.hold.preview_cuts = true;
    s.type('moved', '3');
    s.env.size = 9;
    s.env.hold.check_motion();
    await settled();
    assert.match(out(), /Something changed while this was being checked/);
    await s.run();
    s.env.hold.preview_cuts();
    await s.run();
    assert.match(out(), /Something changed while this was being checked/);
});

/* ================================================================ curved cuts */
/* Eight points round the arm, rising and falling a little: what cut_from_loop settles, and the
   face, the outline and the joint preview_cuts gives for them. */
const ring = (n = 8, wave = 1) => Array.from({ length: n }, (_, i) => {
    const a = i * 2 * Math.PI / n;
    return [30 + wave * Math.cos(2 * a), 10 * Math.cos(a), 120 + 10 * Math.sin(a)];
});
const FACE = { vertices: [[31, 0, 120], [31, 10, 120], [29, 0, 130], [31, -10, 120]], faces: [[0, 1, 2], [0, 2, 3]] };
const settledAs = (points, extra = {}) => ({ success: true, normal: [1, 0, 0], at: [30, 0, 120], loop: points.map(p => p.slice()), notes: [], ...extra });
const curved = (id = 'c1', n = 1, extra = {}) => logic.newLoop(id, n, settledAs(ring(), extra), ring(), false);
const curveSaid = (extra = {}) => ({ outline: [ring(64)], face: FACE, joints: [jointSaid({ at: [31, 0, 120] })], ...extra });

test('a curved cut is sent with its loop, and its loop is part of every question about it; a straight one is sent as before', () => {
    const cut = curved();
    same(logic.payload(cut), { id: 'c1', name: 'Cut 1', normal: [1, 0, 0], at: [30, 0, 120], scope: 'limb', loop: ring(),
        joint: { mode: 'auto', kind: 'tab', items: [] } });
    assert.ok(!('loop' in logic.payload(arm())), 'nothing new on a straight one');
    assert.equal(logic.planeKey(arm()), '[[1,0,0],[30,0,120],"limb"]');
    same(logic.sent([cut])[0].loop, ring());
    const other = curved();
    other.loop[3] = other.loop[3].map(v => v + 0.5);
    for (const key of [logic.cutKey, logic.planeKey]) assert.notEqual(key(cut), key(other));
    assert.notEqual(logic.askKey('a#1', [cut], 'mm', 'p'), logic.askKey('a#1', [other], 'mm', 'p'));
    assert.notEqual(logic.savingsKey([cut], 'mm', 'p'), logic.savingsKey([other], 'mm', 'p'));
    const answer = answered(cut, curveSaid());
    assert.equal(logic.isFresh(cut, answer), true);
    assert.equal(logic.isFresh(other, answer), false, 'an answer about the points as they were');
    assert.equal(logic.samePlane(other, answer), false);
    assert.equal(logic.describe(cut, answer), 'Locking tab, 10 × 6 mm, curved cut');
});

test('an answer is only a loop with the same number of points, each one a place', () => {
    assert.equal(logic.isLoop(settledAs(ring()), 8), true);
    for (const bad of [null, { success: false, error: 'x' }, settledAs(ring(7)), settledAs(ring(), { at: null }), settledAs(ring(), { loop: undefined }),
        settledAs(ring().map((p, i) => (i ? p : [0, NaN, 0])))]) assert.equal(logic.isLoop(bad, 8), false);
});

test('until the engine has drawn a curved cut its loop is shown; then its face, its outline and its joints where they stand on it', () => {
    const cut = curved();
    let shown = sceneOf([cut], {}, { open: 'c1', point: 2 });
    same(shown.cuts[0].loops, [ring()]);
    same([shown.cuts[0].face, shown.cuts[0].sheet, shown.cuts[0].shapes], [null, null, []]);
    same(shown.handles.map(h => h.id), ring().map((_, i) => `point:${i}`), 'no move and no tilt');
    same(shown.handles.map(h => h.label), ['1', '2', '3', '4', '5', '6', '7', '8']);
    same(shown.handles.filter(h => h.picked).map(h => h.id), ['point:2']);
    assert.ok(shown.handles.every(h => h.kind === 'surface' && !h.live && /^Point \d: drag/.test(h.title)));

    const answers = { c1: answered(cut, curveSaid()) };
    shown = sceneOf([cut], answers, { open: 'c1', picked: 'j1' });
    same(shown.cuts[0].loops, [ring(64)]);
    same(shown.cuts[0].face, { ...FACE, old: false });
    assert.equal(shown.cuts[0].shapes.length, 1);
    near(shown.handles.find(h => h.id === 'joint:j1').at, [31, 0, 120], 'at its place on the curve, not on the flat');
    assert.ok(shown.handles.some(h => h.id === 'spin:j1'));
    near(logic.jointAt(answers.c1, { id: 'j1', u: 2, v: -1 }, 10), [31, 0.2, 119.9], 'and from there as it is slid');
    assert.ok(sceneOf([cut], answers).cuts[0].middle.every(Number.isFinite), 'where Show goes');
});

test('while a point is dragged its line follows, the last face stays faintly, and the joints cannot be taken hold of', () => {
    const cut = curved(), answers = { c1: answered(cut, curveSaid()) };
    const before = sceneOf([cut], answers, { open: 'c1' }).cuts[0].stamp;
    const start = plain(cut);
    assert.equal(logic.drag(cut, start, answers.c1, 'point:3', null, 1), false, 'pressed, not dragged');
    assert.equal(cut.draft, null);
    for (const x of [31, 32, 33]) logic.drag(cut, start, answers.c1, 'point:3', [x, -7, 127], 1);
    same(logic.loopPoints(cut).map((p, i) => (i === 3 ? p : 0)), [0, 0, 0, [33, -7, 127], 0, 0, 0, 0]);
    same(cut.loop, ring(), 'not settled yet');
    const shown = sceneOf([cut], answers, { open: 'c1' });
    same(shown.cuts[0].loops, [logic.loopPoints(cut)]);
    assert.equal(shown.cuts[0].face.old, true);
    assert.notEqual(shown.cuts[0].stamp, before, 'so it is drawn again');
    same(shown.handles.filter(h => h.id.startsWith('joint')), []);
});

test('points are moved, added after one and taken away, always from the points as they were put there', () => {
    const cut = curved();
    cut.clicked = ring().map(p => [p[0], p[1] * 1.01, p[2]]);               // the engine moved them onto the full model
    cut.draft = logic.editLoop(cut, { insert: 7, to: [30, 9, 121] });
    same([cut.draft.shown.length, cut.draft.shown[8], cut.draft.clicked[8]], [9, [30, 9, 121], [30, 9, 121]], 'after the last: between it and the first');
    same(cut.draft.clicked[1], cut.clicked[1], 'the others are sent as they were clicked');
    cut.draft = logic.editLoop(cut, { remove: 0 });
    same(cut.draft.shown, [...ring().slice(1), [30, 9, 121]], 'and one change builds on another');
    assert.equal(logic.editLoop(cut, { crease: true }).crease, true);
    assert.equal(cut.crease, false);
});

test('a point added between two lies on the edge of the cut, half way along it, or straight between while that is not known', () => {
    const cut = curved(), answer = answered(cut, curveSaid());
    for (const i of [0, 7]) {
        const p = logic.between(cut, answer, i), a = (i + 0.5) * Math.PI / 4;
        near(p, [30 + Math.cos(2 * a), 10 * Math.cos(a), 120 + 10 * Math.sin(a)], `after point ${i + 1}`, 0.06);
    }
    const [a, b] = ring();
    near(logic.between(cut, null, 0), a.map((v, i) => (v + b[i]) / 2));
});

test('when the points are settled the cut lies where the engine says, and a joint placed by hand stays where it stood', () => {
    const cut = curved(), answer = answered(cut, curveSaid());
    logic.edit(cut, answer, 'j1', { u: 3, v: 1 });
    cut.draft = logic.editLoop(cut, { move: 2, to: [33, 0, 131] });
    const points = cut.draft.shown;
    const was = { ...answer, planeKey: logic.planeKey(cut) };
    logic.settled(cut, was, settledAs(points, { at: [30.5, -1, 120.5], notes: ['No clear crease near 2 points.'] }), 1);
    same([cut.draft, cut.at, cut.loop, cut.notes], [null, [30.5, -1, 120.5], points, ['No clear crease near 2 points.']]);
    // The face is described: its middle is elsewhere, and its directions a quarter turn round.
    const next = answered(cut, curveSaid({ frame: { origin: [30.5, -1, 120.5], u: [0, 0, 1], v: [0, -1, 0], n: [1, 0, 0] } }));
    assert.equal(logic.rehome(cut, next, 1), true, 'so it is looked at again');
    const j = cut.joint.items[0];
    same([j.u, j.v, j.angle_deg], [0.5, -4, -90]);
    assert.equal(logic.rehome(cut, next, 1), false, 'once');
});

test('the line says how many points there are and what to do next; notes are shown; refused points hold Make back', () => {
    assert.match(logic.loopLine(0), /^Click on the limb where the cut should start/);
    assert.match(logic.loopLine(1), /^1 point\. .*at least 3 more/);
    assert.match(logic.loopLine(4), /^4 points\. .*click point 1 or press Done/);
    assert.match(logic.loopLine(60), /the most a curved cut can have/);
    const cut = curved('c1', 1, { notes: ['There is no clear crease near 2 of the points.'] }), answers = { c1: answered(cut, curveSaid()) };
    same(logic.saidOf(cut, answers.c1), [{ level: 'note', message: 'There is no clear crease near 2 of the points.', joint: null }]);
    const ready = () => logic.ready({ cuts: [cut], answers, fresh: true });
    assert.equal(ready().ok, true, 'a note stops nothing');
    cut.draft = logic.editLoop(cut, { remove: 1 });
    same([ready().ok, ready().kind], [false, 'wait']);
    cut.draft.error = 'This loop folds back on itself.';
    same([ready().ok, ready().line], [false, 'Cut 1 cannot be made yet. This loop folds back on itself.']);
    same(logic.saidOf(cut, answers.c1).map(p => p.level), ['stop']);
    cut.ticked = false;
    assert.doesNotMatch(ready().line, /folds back/, 'an unticked cut holds nothing back');
});

/* ---------------------------------------------------------------- the view's own part */
const DOT = (i, at, extra = {}) => ({ id: `point:${i}`, look: 'point', kind: 'surface', at, label: String(i + 1), ...extra });

test('the view: points behind the model are faint and cannot be taken hold of, until the view is turned to them', () => {
    const viewer = viewerWithModel();
    const front = [0, -10, 0], back = [0, 10, 0];
    viewer.showDrawnCuts({ cuts: [], handles: [DOT(0, front), DOT(1, back), DOT(2, [5, -10, 0])], loop: { points: [front, back, [5, -10, 0]] }, onDrag() {} });
    const d = viewer.drawnCuts;
    same(d.handles.map(h => !!h.hidden), [false, true, false]);
    assert.ok(d.handleNodes.get('point:1').children[0].material.opacity < d.handleNodes.get('point:0').children[0].material.opacity);
    assert.equal(viewer.drawnHandleAt(...viewer.drawnScreen(back)), null);
    assert.equal(viewer.drawnHandleAt(...viewer.drawnScreen(front)).id, 'point:0');
    const rods = d.loop.children;
    same(rods.map(m => [m.userData.point, m.userData.closing]), [[0, false], [1, false], [1, false], [2, false], [2, true], [0, true]]);
    same([rods[0].material === d.looks.line, rods[1].material === d.looks.lineHidden, rods[4].material === d.looks.closing], [true, true, true]);
    assert.ok(d.looks.closing.opacity < d.looks.line.opacity, 'the closing side is lighter');
    viewer.camera.position.set(0, 40, -150);
    viewer.camera.lookAt(0, 10, 0);
    viewer.turnDrawnHandles();
    same(d.handles.map(h => !!h.hidden), [true, false, true]);
    same([rods[0].material === d.looks.lineHidden, rods[1].material === d.looks.line], [true, true]);
    viewer.hideDrawnCuts();
    assert.equal(d.loop, null);
});

test('the view: a point is dragged over the model, waits at its edge, and only pressed has not moved', () => {
    const viewer = viewerWithModel();
    viewerContext.requestAnimationFrame = fn => fn();
    viewer.initDrawnCuts();
    const heard = [];
    const from = [0, -10, 0];
    const show = live => viewer.showDrawnCuts({ cuts: [], handles: [DOT(0, from, { live })], onDrag: (...a) => heard.push(a) });
    let stopped = 0;
    const send = (type, [x, y], extra = {}) => viewer.handlers[type]({ button: 0, buttons: 0, pointerId: 1, clientX: x, clientY: y,
        preventDefault() {}, stopImmediatePropagation() { stopped++; }, ...extra });
    show(false);
    const at = viewer.drawnScreen(from), press = [at[0] + 3, at[1] - 2];
    send('pointerdown', press);
    send('pointermove', [press[0] + 2, press[1]], { buttons: 1 });
    send('pointerup', [press[0] + 2, press[1]]);
    same(heard.map(h => h.slice(1)), [[null, 'start'], [null, 'end']], 'a hand is never quite still');

    heard.length = 0;
    const to = viewer.drawnScreen([12, -10, 4]);
    send('pointerdown', press);
    send('pointermove', [to[0] + 3, to[1] - 2], { buttons: 1 });
    near(heard.at(-1)[1], [12, -10, 4], 'on the model, under where it was taken hold of', 1e-3);
    send('pointermove', [5, 5], { buttons: 1 });
    send('pointerup', [5, 5]);
    near(heard.at(-1)[1], [12, -10, 4], 'off the model it stays where it last was on it', 1e-3);
    assert.equal(heard.at(-1)[2], 'end');

    // While clicks are lent, only a point of the loop being drawn is live.
    viewer.setPointPicker(() => {});
    stopped = 0;
    send('pointerdown', press);
    assert.equal(stopped, 0);
    show(true);
    send('pointerdown', press);
    assert.equal(stopped, 1);
    viewer.endDrawnDrag(false);
    assert.equal(viewer.renderer.domElement.style.cursor, 'crosshair', 'clicks are still lent');
});

test('the view: a curved cut is drawn with its face, fainter while that is from before its last change', () => {
    const viewer = viewerWithModel();
    const cut = (stamp, old) => ({ id: 'c1', stamp, loops: [ring()], normal: [1, 0, 0], faint: false, sheet: null, face: { ...FACE, old }, shapes: [] });
    const face = () => viewer.drawnCuts.cuts.get('c1').node.children.find(m => m.geometry.index && m.geometry.index.count === 6);
    viewer.showDrawnCuts({ cuts: [cut('a', false)] });
    assert.equal(face().geometry.getAttribute('position').count, 4);
    assert.equal(face().material, viewer.drawnCuts.looks.face);
    viewer.showDrawnCuts({ cuts: [cut('b', true)] });
    assert.equal(face().material, viewer.drawnCuts.looks.faceFaint);
});

/* ---------------------------------------------------------------- the page */
/* A section whose engine knows curved cuts. `s.env.settle(points, crease)` is its answer. */
function curving({ crease = true, features = true } = {}) {
    const s = section();
    const { env, win, doc, nodes } = s;
    env.settle = points => settledAs(points);
    const held = name => async (args, answer) => {
        env.calls.push([name, ...plain(args)]);
        const on = env.tab;
        if (env.hold[name]) await new Promise(r => { (env.waiting = env.waiting || []).push(r); });
        return env.tab === on ? answer() : { success: false, stale: true };
    };
    const loop = held('cut_from_loop');
    win.pywebview.api.cut_from_loop = (...args) => loop(args, () => env.settle(...args));
    if (features) win.pywebview.api.loop_features = () => held('loop_features')([], () => ({ success: true, follow_crease: crease }));
    win.pywebview.api.preview_cuts = async cuts => {
        env.calls.push(['preview_cuts', plain(cuts)]);
        return { success: true, parts: 2, cuts: cuts.map(c => said(c.id, c.loop ? curveSaid() : {})) };
    };
    win.viewer.showDrawnCuts = spec => { env.view = spec; env.shown++; };
    win.viewer.nearModelPoint = () => null;
    s.draw.refresh({ operation: 'load' });
    return Object.assign(s, {
        click: (p, at) => env.picker(p && { point: p }, at || [p[1] * 20, p[2] * 20]),
        points: (n = 5) => { nodes.btnDrawCurve.fire('click'); ring(n).forEach(p => s.click(p)); },
        key(key, target = { tagName: 'BODY' }, held = {}) {
            let kept = 0;
            doc.fire('keydown', { key, target, ...held, preventDefault() { kept++; }, stopPropagation() {} });
            return kept > 0;
        },
        async curve(n = 5) { s.points(n); nodes.btnDrawDone.fire('click'); await s.run(); },
        drag(handle, value, end = 'end') {
            env.view.onDrag(handle, null, 'start');
            if (value) env.view.onDrag(handle, value, 'move');
            env.view.onDrag(handle, value, end);
        },
        press(act, extra = {}) {
            const b = new Node({ act, ...extra });
            b.near = { 'button[data-act]': b, 'li[data-id]': new Node({ id: 'c1' }) };
            nodes.drawList.fire('click', { target: b, detail: 1 });
        },
        row: () => nodes.drawList.querySelector('li[data-id="c1"]'),
        drawn: () => env.view.handles.map(h => h.at),
        hidden: id => nodes[id].set.has('hidden'),
    });
}

test('an engine without curved cuts: the button is not there, and everything else is as it was', async () => {
    const s = section();
    assert.ok(s.nodes.btnDrawCurve.set.has('hidden'));
    s.nodes.btnDrawCurve.fire('click');
    assert.equal(s.env.picker, null);
    await s.cut();
    assert.equal(s.nodes.btnDrawMake.disabled, false);
    assert.equal(curving().hidden('btnDrawCurve'), false);
});

test('points are clicked round the limb, Done settles them, and the cut is a row like any other, with nothing cut', async () => {
    const s = curving();
    s.env.settle = points => settledAs(points, { notes: ['No clear crease near 1 point.'] });
    s.nodes.btnDrawCurve.fire('click');
    assert.equal(s.nodes.btnDrawCurve.textContent, 'Stop drawing');
    same([s.nodes.btnDrawCut.disabled, s.nodes.btnDrawLevel.disabled], [true, true], 'the points clicked are not lost by pressing another');
    assert.equal(s.hidden('drawLoopTools'), false);
    const points = ring(5);
    points.forEach((p, i) => {
        s.click(p);
        assert.equal(s.nodes.drawState.textContent, logic.loopLine(i + 1));
        assert.equal(s.nodes.btnDrawDone.disabled, i + 1 < 4);
        same(s.env.view.loop.points, points.slice(0, i + 1));
    });
    same(s.env.view.handles.map(h => [h.label, h.live, h.picked]), [['1', true, true], ['2', true, false], ['3', true, false], ['4', true, false], ['5', true, false]],
        'the first stands out: it closes the loop');
    s.click(null, [400, 300]);
    assert.match(s.nodes.drawState.textContent, /missed the model/);
    assert.equal(s.env.view.loop.points.length, 5);
    s.nodes.btnDrawDone.fire('click');
    await s.run();
    same(s.called('cut_from_loop'), [['cut_from_loop', points, false, 'mm']], 'as agreed with the engine');
    const [sent] = s.called('preview_cuts').at(-1)[1];
    same([sent.loop, sent.normal, sent.at, sent.scope], [points, [1, 0, 0], [30, 0, 120], 'limb']);
    assert.equal(s.env.picker, null, 'clicks are given back');
    assert.equal(s.env.view.loop, null);
    assert.match(s.nodes.drawList.innerHTML, /dc-points/);
    assert.doesNotMatch(s.nodes.drawList.innerHTML, /data-f="moved"|data-f="tilt-a"|data-f="scope"/, 'no move, tilt or scope');
    assert.match(s.row().querySelector('[data-problems=""]').innerHTML, /Good to know\. <\/strong>No clear crease near 1 point\./);
    assert.match(s.row().querySelector('.dc-points').innerHTML, /aria-label="Point 5 of 5">5</);
    assert.match(s.joints(), /data-joint="j1"/);
    same(s.called('make_cuts'), []);
    await s.pressMake();
    same(s.called('make_cuts')[0][1][0].loop, points);
});

test('a double click adds one point; two clicks in different places add two', () => {
    const s = curving();
    s.nodes.btnDrawCurve.fire('click');
    const [a, b] = ring();
    s.click(a, [100, 100]);
    s.click(a, [101, 100]);
    assert.equal(s.env.view.loop.points.length, 1);
    s.click(b, [140, 100]);
    assert.equal(s.env.view.loop.points.length, 2);
});

test('the loop is closed by clicking point 1, or with Enter; with too few points it says how many more', async () => {
    let s = curving();
    s.points(3);
    s.drag('point:0', null);
    assert.equal(s.key('Enter'), true);
    assert.equal(s.nodes.drawState.textContent, 'A curved cut needs at least 4 points round the limb. Click 1 more.');
    same(s.called('cut_from_loop'), []);
    s.click(ring(5)[4]);
    s.drag('point:2', null);
    same(s.called('cut_from_loop'), [], 'only the first one closes it');
    s.drag('point:0', null);
    await s.run();
    assert.equal(s.called('cut_from_loop').length, 1);
    assert.equal(s.draw.unmade('a', 1), 1);

    s = curving();
    s.points(4);
    assert.equal(s.key('Enter', { tagName: 'BUTTON' }), false, 'on another button, Enter is that button\'s');
    assert.equal(s.key('Enter', { tagName: 'INPUT', type: 'number' }), false);
    same(s.called('cut_from_loop'), []);
    assert.equal(s.key('Enter', s.nodes.btnDrawCurve), true, 'the button that began it would only stop it');
    await s.run();
    assert.equal(s.draw.unmade('a', 1), 1);
});

test('Backspace takes back the last point and never reaches the window, which would offer to close the model; Esc leaves', () => {
    const s = curving();
    s.points(2);
    for (const left of [1, 0, 0]) {
        assert.equal(s.key('Backspace'), true);
        assert.equal(s.env.view.loop.points.length, left);
    }
    assert.equal(s.key('Backspace', { tagName: 'INPUT', type: 'text' }), false, 'a name being typed keeps its keys');
    s.click(ring()[0]);
    s.nodes.btnDrawBack.fire('click');
    assert.equal(s.env.view.loop.points.length, 0);
    assert.equal(s.nodes.btnDrawBack.disabled, true);
    assert.equal(s.key('Escape'), true);
    assert.equal(s.env.picker, null);
    assert.equal(s.hidden('drawLoopTools'), true);
    assert.equal(s.key('Backspace'), false, 'not drawing: not ours');
});

test('60 points is the most: another click adds nothing and says so', () => {
    const s = curving();
    s.points(60);
    s.click([30, 0, 130], [9999, 0]);
    assert.equal(s.env.view.loop.points.length, 60);
    assert.match(s.nodes.drawState.textContent, /the most a curved cut can have/);
});

test('points the engine refuses stay on the model, with why and what to do, and can be put right and sent again', async () => {
    const s = curving();
    s.env.settle = () => ({ success: false, error: 'This loop folds back on itself.' });
    await s.curve(5);
    assert.equal(s.nodes.drawError.textContent, 'This loop folds back on itself.');
    assert.match(s.nodes.drawState.textContent, /^Your points are still there\. Drag one to move it/);
    same(s.drawn(), ring(5));
    assert.ok(s.env.view.handles.every(h => h.live));
    s.drag('point:2', [30, -8, 126], 'cancel');
    same(s.drawn(), ring(5), 'a drag given up puts it back');
    s.drag('point:2', [30, -8, 126]);
    same(s.drawn()[2], [30, -8, 126]);
    assert.equal(s.nodes.drawError.textContent, '');
    assert.equal(s.draw.unmade('a', 1), 0);
    s.env.settle = points => settledAs(points);
    s.nodes.btnDrawDone.fire('click');
    await s.run();
    same(s.called('cut_from_loop').at(-1)[1][2], [30, -8, 126]);
    assert.equal(s.draw.unmade('a', 1), 1);
});

test('another tab, Undo or Esc leaves the drawing, and an answer still on its way makes no cut', async () => {
    for (const leave of [s => s.to('b'), s => { s.nodes.stateBadge.textContent = 'state #0'; s.draw.refresh({ operation: 'undo' }, {}); }, s => s.key('Escape')]) {
        const s = curving();
        s.env.hold.cut_from_loop = true;
        s.points(5);
        s.nodes.btnDrawDone.fire('click');
        await settled();
        s.drag('point:1', [0, 0, 0]);
        s.click([30, 0, 130]);
        same(s.drawn(), ring(5), 'nothing moves while it is worked out');
        leave(s);
        assert.equal(s.env.picker, null, String(leave));
        assert.ok(s.nodes.drawBanner.set.has('hidden'));
        s.env.waiting.forEach(go => go());
        await s.run();
        assert.equal(s.draw.unmade(s.env.tab, 1), 0);
        assert.equal(s.nodes.btnDrawCurve.disabled, false);
    }
});

test('Follow the crease: offered only if the engine has it, off to start with, and sent when ticked', async () => {
    for (const none of [curving({ crease: false }), curving({ features: false })]) {
        await none.curve();
        none.nodes.btnDrawCurve.fire('click');
        await none.run();
        assert.equal(none.hidden('drawCreaseBox'), true);
        assert.ok(none.row().querySelector('.dc-crease').set.has('hidden'));
    }
    const s = curving();
    s.points(5);
    await settled();
    assert.equal(s.hidden('drawCreaseBox'), false);
    assert.equal(s.nodes.drawCrease.checked, false);
    s.nodes.drawCrease.checked = true;
    s.nodes.drawCrease.fire('change');
    s.env.settle = points => settledAs(points.map(p => [p[0] + 1, p[1], p[2]]));
    s.nodes.btnDrawDone.fire('click');
    await s.run();
    assert.equal(s.called('cut_from_loop').at(-1)[2], true);
    assert.equal(s.called('loop_features').length, 1);
    // Taken off again on the cut: the points go back to where they were clicked.
    const n = new Node({ f: 'crease' });
    n.near = { 'li[data-id]': new Node({ id: 'c1' }) };
    s.nodes.drawList.fire('change', { target: n });
    await s.run();
    same(s.called('cut_from_loop').at(-1).slice(1), [ring(5), false, 'mm']);
});

test('a point of a cut dragged: settled once on letting go, then looked at; a press chooses it; a drag given up changes nothing', async () => {
    const s = curving();
    await s.curve(5);
    const looks = s.called('preview_cuts').length;
    s.drag('point:1', null);
    await s.run();
    assert.equal(s.env.view.handles[1].picked, true);
    s.drag('point:1', [31, 5, 128], 'cancel');
    await s.run();
    same(s.drawn().slice(0, 5), ring(5));
    same([s.called('cut_from_loop').length, s.called('preview_cuts').length], [1, looks], 'nothing to ask about');

    s.env.view.onDrag('point:1', null, 'start');
    s.env.view.onDrag('point:1', [31, 5, 128], 'move');
    s.env.view.onDrag('point:1', [32, 5, 128], 'move');
    await s.run();
    assert.equal(s.called('cut_from_loop').length, 1, 'not while it is held');
    s.env.view.onDrag('point:1', [32, 5, 128], 'end');
    assert.equal(s.nodes.btnDrawMake.disabled, true, 'Make waits');
    await s.run();
    const points = ring(5);
    points[1] = [32, 5, 128];
    same(s.called('cut_from_loop').at(-1), ['cut_from_loop', points, false, 'mm'], 'all the points, with that one changed');
    same(s.called('preview_cuts').at(-1)[1][0].loop, points);
    assert.equal(s.nodes.btnDrawMake.disabled, false);
});

test('without the mouse: choose a point, add one after it, move it along the limb, remove it', async () => {
    const s = curving();
    await s.curve(4);
    s.press('point', { point: '1' });
    assert.equal(s.row().querySelector('.dc-point-acts').set.has('hidden'), false);
    assert.equal(s.row().querySelector('[data-act="point-remove"]').disabled, true, '4 is the least');
    assert.match(s.row().querySelector('.dc-point-what').textContent, /at least 4, so none can be removed/);
    s.press('point-add');
    await s.run();
    const added = s.called('cut_from_loop').at(-1)[1];
    assert.equal(added.length, 5);
    same([added[1], added[3]], [ring(4)[1], ring(4)[2]], 'between the two');
    assert.equal(s.row().querySelector('[data-act="point-remove"]').attrs['aria-label'], 'Remove it: point 3', 'the new one is chosen');
    s.press('point-out');
    await s.run();
    near(s.called('cut_from_loop').at(-1)[1][2], [added[2][0] + 1, added[2][1], added[2][2]], '1 mm along the limb', 1e-9);
    s.press('point-remove');
    await s.run();
    same(s.called('cut_from_loop').at(-1)[1], ring(4));
    same(s.called('make_cuts'), []);
});

test('a change the engine refuses stays in view, holds Make back and says why; the points can be put back', async () => {
    const s = curving();
    await s.curve(5);
    const good = s.env.settle;
    s.env.settle = () => ({ success: false, error: 'The points do not go round one limb.' });
    s.drag('point:1', [40, 5, 128]);
    await s.run();
    same(s.drawn()[1], [40, 5, 128], 'still where it was put');
    assert.match(s.row().querySelector('[data-problems=""]').innerHTML, /Needs a change\. <\/strong>The points do not go round one limb\./);
    assert.equal(s.nodes.btnDrawMake.disabled, true);
    assert.equal(s.row().querySelector('.dc-back').set.has('hidden'), false);
    assert.equal(s.called('cut_from_loop').length, 2, 'asked once, not over and over');
    s.press('points-back');
    await s.run();
    same(s.drawn().slice(0, 5), ring(5));
    assert.equal(s.nodes.btnDrawMake.disabled, false);
    s.env.settle = good;
});

test('points changed again, or a tab left, while they are being settled: only the latest counts, and it is asked about on coming back', async () => {
    const s = curving();
    await s.curve(5);
    s.env.hold.cut_from_loop = true;
    s.drag('point:1', [31, 5, 128]);
    s.drag('point:1', [32, 5, 128]);
    await settled();
    assert.equal(s.called('cut_from_loop').length, 2, 'one at a time');
    s.env.waiting.pop()();
    await settled();
    same(s.called('cut_from_loop').at(-1)[1][1], [32, 5, 128]);
    assert.ok(s.called('preview_cuts').every(c => c[1][0].loop[1][0] !== 31), 'the first answer is dropped');
    s.to('b');
    s.env.waiting.pop()();
    await s.run();
    s.env.hold.cut_from_loop = false;
    s.to('a');
    await s.run();
    assert.equal(s.called('cut_from_loop').length, 4, 'asked again');
    same(s.called('preview_cuts').at(-1)[1][0].loop[1], [32, 5, 128]);
    assert.equal(s.nodes.btnDrawMake.disabled, false);
});

test('the curved cut is kept with its tab and its step, and is back with its points after Undo', async () => {
    const s = curving();
    await s.curve(5);
    await s.pressMake();
    await s.run();
    assert.equal(s.draw.unmade('a', 2), 0);
    s.nodes.stateBadge.textContent = 'state #1';
    s.draw.refresh({ operation: 'undo' }, {});
    await s.run();
    assert.equal(s.draw.unmade('a', 1), 1);
    same(s.called('preview_cuts').at(-1)[1][0].loop, ring(5));
});

test('the two new calls: named as agreed, dropped quietly for a tab left behind, and every control has a name', () => {
    const tabs = read('ui/js/tabs.js');
    const list = name => tabs.slice(tabs.indexOf(`const ${name}`), tabs.indexOf(']);', tabs.indexOf(`const ${name}`)));
    assert.ok(list('QUIET').includes("'cut_from_loop'"));
    assert.ok(list('GLOBAL').includes("'loop_features'"), 'about the engine, not about a model');
    const app = read('app.py');
    assert.match(app, /def cut_from_loop\(self, points, follow_crease: bool = False, scale_unit: str = "mm"\)/);
    assert.match(app, /def loop_features\(self\)/);
    const page = read('ui/index.html');
    for (const id of ['btnDrawCurve', 'btnDrawDone', 'btnDrawBannerDone', 'btnDrawBack']) assert.match(page, new RegExp(`id="${id}"[^>]*>[A-Z]`), id);
    assert.match(page, /id="btnDrawCurve" class="btn wide hidden"/, 'hidden until the engine is known to have it');
    assert.doesNotMatch(page.match(/<input[^>]*id="drawCrease"[^>]*>/)[0], /checked/);
});

test('while points are clicked, Undo and Delete take back a point and never reach the model', () => {
    const s = curving();
    s.points(5);
    assert.equal(s.key('z', undefined, { ctrlKey: true }), true);
    assert.equal(s.env.view.loop.points.length, 4);
    assert.equal(s.key('Delete'), true);
    assert.equal(s.env.view.loop.points.length, 3);
    assert.equal(s.key('y', undefined, { ctrlKey: true }), true, 'Redo would change the model, and lose the points');
    assert.equal(s.key('Z', undefined, { ctrlKey: true, shiftKey: true }), true);
    assert.equal(s.env.view.loop.points.length, 3);
    assert.equal(s.key('Backspace', { tagName: 'INPUT', type: 'range' }), true, 'a slider takes no typing');
    for (let i = 0; i < 4; i++) assert.equal(s.key('z', undefined, { ctrlKey: true }), true, 'also with nothing left');
    assert.equal(s.key('z', { tagName: 'INPUT', type: 'text' }, { ctrlKey: true }), false, 'a box undoes its own typing');
    s.key('Escape');
    assert.equal(s.key('z', undefined, { ctrlKey: true }), false, 'not drawing: the model\'s own Undo');
});

test('Make waits while points are being clicked: pressed for Done, it would throw them away', async () => {
    const s = curving();
    await s.curve();
    assert.equal(s.nodes.btnDrawMake.disabled, false);
    s.points(5);
    assert.equal(s.nodes.btnDrawMake.disabled, true);
    assert.match(s.nodes.drawReady.textContent, /Finish the curved cut first/);
    s.nodes.btnDrawMake.fire('click');
    await s.run();
    same([s.called('make_cuts').length, s.env.view.loop.points.length], [0, 5]);
    s.key('Escape');
    assert.equal(s.nodes.btnDrawMake.disabled, false);
});

test('a ball is not offered on a curved cut, which has no flat face for it', async () => {
    const s = curving();
    await s.curve();
    assert.doesNotMatch(s.nodes.drawList.innerHTML, /value="(ball|posable)"/);
    assert.match(s.nodes.drawList.innerHTML, /value="tab"/);
    assert.doesNotMatch(s.joints(), /value="(ball|posable)"/);
});

test('another tab in the middle of dragging a point: the point is back where it was', async () => {
    const s = curving();
    await s.curve();
    const asked = s.called('cut_from_loop').length, before = plain(s.drawn());
    s.env.view.onDrag('point:2', null, 'start');
    s.env.view.onDrag('point:2', [99, 99, 99], 'move');
    s.to('b');
    s.to('a');
    await s.run();
    same(s.drawn(), before);
    assert.equal(s.called('cut_from_loop').length, asked, 'nothing to work out');
});

/* ---------------- cuts kept in a file ---------------- */
const FILED = { success: true, filename: 'arm_cuts.json', fit: 'same', notes: [], cuts: [
    { id: 'c1', name: 'Wrist', normal: [1, 0, 0], at: [60, 0, 120], scope: 'limb', use: true, joint: { mode: 'auto', kind: 'pin' } },
    { id: 'c2', name: 'Waist', normal: [0, 0, 1], at: [0, 0, 80], scope: 'all', use: false,
        joint: { mode: 'hand', kind: 'none', items: [{ id: 'j1', kind: 'dowel', u: 2, v: 0, diameter_mm: 5, depth_mm: 8, clearance_mm: 0.3, flip: false, ridge: true, angle_deg: 0, width_mm: 0, thick_mm: 0 }] } },
    { id: 'c3', name: 'Collar', normal: [0, 0, 1], at: [0, 0, 140], scope: 'limb', use: true, loop: [[5, 0, 140], [0, 5, 141], [-5, 0, 140], [0, -5, 139]], joint: { mode: 'auto', kind: 'tab' } },
] };

function filing(answer = FILED) {
    const s = section();
    const api = s.win.pywebview.api;
    api.open_cuts = async (...args) => { s.env.calls.push(['open_cuts', ...plain(args)]); return typeof answer === 'function' ? answer() : JSON.parse(JSON.stringify(answer)); };
    api.save_cuts = async (...args) => { s.env.calls.push(['save_cuts', ...plain(args)]); return { success: true, filename: 'arm_cuts.json', path: 'C:/arm_cuts.json', cuts: args[0] ? args[0].length : 1 }; };
    api.cut_from_loop = async () => ({ success: false });
    s.draw.refresh({ operation: 'x', state_id: 1 }, {});
    return s;
}

test('cuts opened from a file go into the list as they were saved, unticked ones too', async () => {
    const s = filing();
    s.nodes.btnDrawOpen.fire('click');
    await s.run();
    same(s.called('open_cuts'), [['open_cuts', 'mm']]);
    const sent = s.called('preview_cuts').at(-1)[1];
    same(sent.map(c => [c.name, c.scope, c.at]), [['Wrist', 'limb', [60, 0, 120]], ['Collar', 'limb', [0, 0, 140]]]);
    same(sent[1].loop, FILED.cuts[2].loop);
    assert.match(s.nodes.drawState.textContent, /^3 cuts opened from arm_cuts\.json\. Nothing is cut yet\.$/);
    s.nodes.btnDrawStore.fire('click');
    await s.run();
    const kept = s.called('save_cuts').at(-1);
    same(kept[1].map(c => [c.name, c.use]), [['Wrist', true], ['Waist', false], ['Collar', true]]);
    same(kept[1][1].joint.items[0], FILED.cuts[1].joint.items[0]);
    assert.equal(kept[2], 'mm');
    assert.match(s.nodes.drawState.textContent, /^3 cuts saved to arm_cuts\.json\./);
});

test('opening the same file twice adds nothing, and no more than 24 cuts come ticked', async () => {
    const s = filing();
    s.nodes.btnDrawOpen.fire('click');
    await s.run();
    s.nodes.btnDrawOpen.fire('click');
    await s.run();
    assert.equal(s.nodes.drawState.textContent, 'These cuts are in the list already.');
    const many = filing({ ...FILED, cuts: Array.from({ length: 24 }, (_, i) => ({ ...FILED.cuts[0], id: `c${i}`, at: [i, 0, 0] })) });
    await many.cut();
    many.nodes.btnDrawOpen.fire('click');
    await many.run();
    assert.match(many.nodes.drawState.textContent, /^24 cuts opened.*Only 24 cuts can be made at once, so 1 was left unticked\./);
    assert.equal(many.called('preview_cuts').at(-1)[1].length, 24);
});

test('what the engine says of a file is shown: a warning, a refusal; a dialog closed says nothing', async () => {
    const s = filing({ ...FILED, fit: 'other', notes: ['This model has another shape. Look at every one.'] });
    s.nodes.btnDrawOpen.fire('click');
    await s.run();
    assert.match(s.nodes.drawState.textContent, /another shape\. Look at every one\. Nothing is cut yet\.$/);
    const bad = filing({ success: false, error: 'This file does not hold saved cuts.' });
    bad.nodes.btnDrawOpen.fire('click');
    await bad.run();
    assert.equal(bad.nodes.drawError.textContent, 'This file does not hold saved cuts.');
    const none = filing({ success: false, canceled: true });
    none.nodes.btnDrawOpen.fire('click');
    await none.run();
    assert.equal(none.nodes.drawError.textContent, '');
    assert.equal(none.nodes.btnDrawOpen.disabled, false);
});

test('a file answered for after its model was left does not reach the next one', async () => {
    let go;
    const s = filing(() => new Promise(r => { go = () => r(FILED); }));
    s.nodes.btnDrawOpen.fire('click');
    await settled();
    s.to('b');
    go();
    await s.run();
    assert.equal(s.called('preview_cuts').length, 0);
    assert.equal(s.nodes.btnDrawOpen.disabled, false);
});

/* ---------------- cuts Meshwright suggests ---------------- */
const SUGGESTED = { success: true, parts: 3, notes: ['Tail: no joint fits there, so it is for gluing. A larger model leaves room for one.'], cuts: [
    { id: 's1', name: 'Base', normal: [0, 0, -1], at: [0, 0, 4], scope: 'main', joint: { mode: 'auto', kind: 'tab' } },
    { id: 's2', name: 'Tail', normal: [0, 1, 0], at: [0, 30, 60], scope: 'limb', joint: { mode: 'auto', kind: 'none' } },
] };

function suggesting(answer = SUGGESTED) {
    const s = filing();
    s.win.pywebview.api.suggest_cuts = async (...args) => { s.env.calls.push(['suggest_cuts', ...plain(args)]); return typeof answer === 'function' ? answer() : JSON.parse(JSON.stringify(answer)); };
    s.draw.refresh({ operation: 'x', state_id: 1 }, {});
    s.press = async () => { s.nodes.btnDrawSuggest.fire('click'); await s.run(); };
    return s;
}

test('suggested cuts go into the list, ticked and looked at, and nothing is cut', async () => {
    const s = suggesting();
    assert.ok(!s.nodes.btnDrawSuggest.classList.contains('hidden'));
    await s.press();
    same(s.called('suggest_cuts').map(c => c.slice(0, 3)), [['suggest_cuts', false, 'mm']]);
    same(s.called('preview_cuts').at(-1)[1].map(c => [c.name, c.scope, c.joint.kind]), [['Base', 'main', 'tab'], ['Tail', 'limb', 'none']]);
    assert.match(s.nodes.drawState.textContent, /^2 cuts suggested\. Tail: no joint fits there.*Keep, change or remove each one below\. Nothing is cut yet\.$/);
    assert.equal(s.called('make_cuts').length, 0);
    assert.equal(s.nodes.btnDrawSuggest.disabled, false);
});

test('asked again, the suggestions nobody touched are replaced and the others stay', async () => {
    let posable = false;
    const s = suggesting(() => JSON.parse(JSON.stringify(posable ? { ...SUGGESTED, cuts: SUGGESTED.cuts.map(c => c.name === 'Tail' ? { ...c, joint: { mode: 'auto', kind: 'posable', fit: 'hold' } } : c) } : SUGGESTED)));
    await s.cut();
    const own = s.called('preview_cuts').at(-1)[1][0].name;
    await s.press();
    posable = true;
    s.nodes.drawPosable.checked = true;
    await s.press();
    assert.equal(s.called('suggest_cuts').at(-1)[1], true);
    same(s.called('preview_cuts').at(-1)[1].map(c => [c.name, c.joint.kind]), [[own, 'tab'], ['Base', 'tab'], ['Tail', 'posable']]);
});

test('a suggestion that was changed is the person\'s own, and is not taken away or given twice', () => {
    const [base, tail] = SUGGESTED.cuts.map((c, i) => { const cut = logic.opened(`c${i + 1}`, i + 1, { ...c, use: true }); cut.suggested = logic.asCame(cut); return cut; });
    tail.name = 'Tail of the cat';
    same(logic.touched([base, tail]).map(c => c.name), ['Tail of the cat']);
    base.ticked = false;
    same(logic.touched([base, tail]).length, 2);
    assert.ok(logic.sameFace(tail, logic.opened('', 0, SUGGESTED.cuts[1]), 100));
});

test('a suggestion that was moved is not suggested beside itself', async () => {
    const s = suggesting();
    await s.press();
    const size = 100, [base, tail] = SUGGESTED.cuts;
    const cut = { ...logic.opened('c1', 1, { ...tail, use: true }), place: { at: tail.at, normal: tail.normal } };
    logic.move(cut, -4, 1);
    assert.ok(!logic.sameFace(cut, logic.opened('', 0, tail), size) && logic.stillThere([cut], tail, size));
    assert.ok(!logic.stillThere([cut], base, size) && !logic.stillThere([logic.opened('c2', 2, tail)], tail, size));
    await s.press();
    assert.equal(s.called('preview_cuts').at(-1)[1].length, 2);
});

test('no place to cut, a refusal and a model left meanwhile are each said or dropped', async () => {
    const none = suggesting({ success: true, cuts: [], parts: 1, notes: ['No natural place to cut was found: nothing narrow parts this model. Draw a line or a loop where you want the cut.'] });
    await none.press();
    assert.match(none.nodes.drawState.textContent, /^No natural place to cut was found/);
    assert.ok(none.nodes.drawBody.classList.contains('hidden'));
    const bad = suggesting({ success: false, error: 'This model is too thin or too open to find places to cut.' });
    await bad.press();
    assert.match(bad.nodes.drawError.textContent, /too thin or too open/);
    let go;
    const left = suggesting(() => new Promise(r => { go = () => r(SUGGESTED); }));
    left.nodes.btnDrawSuggest.fire('click');
    await settled();
    assert.equal(left.nodes.btnDrawSuggest.disabled, true);
    assert.match(left.nodes.btnDrawSuggest.textContent, /Looking/);
    left.to('b');
    go();
    await left.run();
    assert.equal(left.called('preview_cuts').length, 0);
});

test('an engine that cannot suggest cuts is not asked to', () => {
    const s = filing();
    assert.ok(s.nodes.btnDrawSuggest.classList.contains('hidden') && s.nodes.drawPosableBox.classList.contains('hidden'));
    assert.match(read('app.py'), /def suggest_cuts\(self, posable: bool = False, scale_unit: str = "mm", printer_id: str = ""\)/);
    assert.match(read('ui/js/tabs.js'), /suggest_cuts: 'Suggesting cuts'/);
});

test('the cuts just made can be saved from the result, and are the engine\'s to give', async () => {
    const s = filing();
    await s.cut();
    assert.ok(s.nodes.btnDrawStoreMade.classList.contains('hidden'));
    await s.pressMake();
    await s.run();
    assert.ok(!s.nodes.btnDrawStoreMade.classList.contains('hidden'));
    s.nodes.btnDrawStoreMade.fire('click');
    await s.run();
    same(s.called('save_cuts'), [['save_cuts', null, 'mm']]);
});

test('the window and the desktop part agree on the calls for files of cuts', () => {
    const app = read('app.py'), tabs = read('ui/js/tabs.js');
    assert.match(app, /def save_cuts\(self, cuts=None, scale_unit: str = "mm", path: str = ""\)/);
    assert.match(app, /def open_cuts\(self, scale_unit: str = "mm", path: str = ""\)/);
    assert.match(tabs, /save_cuts: 'Saving the cuts'/);
    assert.match(read('engine/draw_service.py'), /^MAX_DRAWN = 24 /m);
});
