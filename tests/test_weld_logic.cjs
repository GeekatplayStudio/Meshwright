/*
 * Weld selected (ui/js/weld.js): which piece the others go onto, the sizes for a
 * nozzle and how they are said, what is checked before anything is sent, what
 * weld_pieces is sent, and the sentence that says what was done.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const source = fs.readFileSync(path.join(__dirname, '../ui/js/weld.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightWeld;
const plain = v => JSON.parse(JSON.stringify(v));   // out of the vm context, so arrays compare as arrays
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

// The pieces list as app.js keeps it: index (0 = Piece 1) and triangles.
const PIECES = { 0: { index: 0, faces: 4_800_000 }, 1: { index: 1, faces: 1200 }, 2: { index: 2, faces: 9000 } };
const info = i => PIECES[i] || null;

/* ---------------------------------------------------------------- numbers */
test('lengths are said the way people read them', () => {
    assert.equal(logic.mm(1.2), '1.2');
    assert.equal(logic.mm(1.0), '1');
    assert.equal(logic.mm(0.8), '0.8');
    assert.equal(logic.mm(0.05), '0.05');
    assert.equal(logic.mm(0.449), '0.4');
    assert.equal(logic.mm(12.34), '12.3');
    assert.equal(logic.mm('x'), '?');
});

/* ---------------------------------------------------------------- the nozzle */
test('the nozzle comes from Print check, and only a filament printer has one', () => {
    const fdm = { technology: 'fdm', name: 'Bambu Lab A1' };
    assert.equal(logic.nozzleOf(fdm, '0.6'), 0.6);
    assert.equal(logic.nozzleOf(fdm, ''), 0, 'an empty box: the engine takes 0.4');
    assert.equal(logic.nozzleOf(fdm, '7'), 0, 'not a nozzle');
    assert.equal(logic.nozzleOf({ technology: 'resin' }, '35'), 0, 'resin: the box holds a pixel size');
    assert.equal(logic.nozzleOf(null, '0.4'), 0, 'no printer chosen');
});

test('sizes follow the engine: the least is two nozzles, Automatic half as much again', () => {
    same(logic.sizes(0.4), { nozzle: 0.4, min: 0.8, auto: 1.2, known: true });
    same(logic.sizes(0.6), { nozzle: 0.6, min: 1.2, auto: 1.8, known: true });
    same(logic.sizes(0), { nozzle: 0.4, min: 0.8, auto: 1.2, known: false });
    assert.equal(logic.autoLabel(0.4), 'Automatic: 1.2 mm');
    assert.equal(logic.autoLabel(0.6), 'Automatic: 1.8 mm');
});

test('the size hint says what the sizes are measured against, and the least that holds', () => {
    assert.equal(logic.sizeHint(0.4, 'Bambu Lab A1'),
        'Sized for the 0.4 mm nozzle of the Bambu Lab A1 chosen in Print check. The thinnest weld that holds is 0.8 mm.');
    assert.match(logic.sizeHint(0), /a 0\.4 mm nozzle; choose your printer in Print check/);
    assert.match(logic.sizeHint(0, 'Elegoo Mars', true), /resin printer/);
});

/* ---------------------------------------------------------------- Attach to */
test('the piece attached to is the biggest selected, as the engine picks it', () => {
    assert.equal(logic.defaultTarget(new Set([1, 0]), info), 0);
    assert.equal(logic.defaultTarget(new Set([1, 2]), info), 2);
    assert.equal(logic.defaultTarget(new Set([]), info), -1);
    // Level: the lower number, as max() over the list in order keeps the first.
    const level = i => ({ faces: 10 });
    assert.equal(logic.defaultTarget(new Set([2, 1]), level), 1);
});

test('Attach to lists the selected pieces by number and names the biggest', () => {
    same(logic.targetOptions(new Set([1, 0]), info), [
        { value: 0, label: 'Piece 1 (the biggest)' },
        { value: 1, label: 'Piece 2' },
    ]);
});

test('the button needs two pieces and says how many', () => {
    assert.equal(logic.canWeld(1), false);
    assert.equal(logic.canWeld(2), true);
    assert.equal(logic.buttonLabel(0), 'Weld selected');
    assert.equal(logic.buttonLabel(1), 'Weld selected');
    assert.equal(logic.buttonLabel(3), 'Weld 3 selected');
});

/* ---------------------------------------------------------------- what is sent */
test('Automatic sends 0 and the nozzle only when Print check knows it', () => {
    const v = logic.validate({ selected: new Set([1, 0]), target: 0, mode: 'bridge', spots: 1, nozzle: 0.4 });
    assert.equal(v.ok, true);
    same(v.args, [[0, 1], 0, 'bridge', 0, 1, 0.4]);
    const unknown = logic.validate({ selected: new Set([0, 1]), target: 0, nozzle: 0 });
    same(unknown.args, [[0, 1], 0, 'bridge', 0, 1, 0], 'no nozzle known: the engine takes 0.4');
});

test('a size of their own is checked against the nozzle before anything is sent', () => {
    const base = { selected: new Set([0, 1]), target: 0, mode: 'move', custom: true, spots: 2, nozzle: 0.4 };
    same(logic.validate({ ...base, size: '1.5' }).args, [[0, 1], 0, 'move', 1.5, 2, 0.4]);
    same(logic.validate({ ...base, size: '0,9' }).args[3], 0.9, 'a decimal comma is a decimal point');
    const thin = logic.validate({ ...base, size: '0.5' });
    assert.equal(thin.ok, false);
    assert.equal(thin.error, 'A weld thinner than 0.8 mm would not hold with a 0.4 mm nozzle. Choose 0.8 mm or more.');
    assert.equal(logic.validate({ ...base, size: '0.8' }).ok, true, 'the least itself is allowed');
    assert.match(logic.validate({ ...base, size: '' }).error, /Type the weld size in millimetres, such as 1\.2/);
    assert.match(logic.validate({ ...base, size: 'abc' }).error, /or choose Automatic/);
    assert.match(logic.validate({ ...base, size: '25' }).error, /at most 20 mm/);
    assert.match(logic.validate({ ...base, size: '1', nozzle: 0.6 }).error, /thinner than 1\.2 mm .* 0\.6 mm nozzle/);
});

test('one piece, a target not selected, an odd mode or spot count are caught or put right', () => {
    assert.match(logic.validate({ selected: new Set([0]) }).error, /Select the loose detail and the piece it belongs to/);
    const v = logic.validate({ selected: new Set([0, 1]), target: 2, mode: 'glue', spots: 1 });
    same(v.args.slice(1, 3), [-1, 'bridge'], 'a target outside the selection: the engine picks the biggest');
    assert.equal(logic.validate({ selected: new Set([0, 1]), spots: 4 }).ok, false);
    assert.equal(logic.validate({ selected: new Set([0, 1]), spots: 3 }).ok, true);
});

test('a refusal that Move it closer gets round offers it, only in Bridge mode', () => {
    const far = 'Piece 2 could not be welded: The detail is 25.0 mm from the piece it should join - too far for a '
        + "bridge, which is limited to 20.0 mm. Use 'Move it closer, then weld' to bring it up against the surface first, then weld. "
        + 'Nothing was changed.';
    assert.equal(logic.suggestsMove(far, 'bridge'), true);
    assert.equal(logic.suggestsMove(far, 'move'), false);
    assert.equal(logic.suggestsMove('The surface of the detail is too tangled', 'bridge'), false);
});

/* ---------------------------------------------------------------- the result */
const RESULT = {
    success: true, state_id: 3,
    shells: [{ index: 0, faces: 4_800_100 }],
    weld: {
        into: 0, diameter_mm: 1.2, nozzle_mm: 0.4,
        notes: ['Piece 2 is only about 0.12 mm thick, thinner than a 0.4 mm nozzle can print. It is attached now, '
            + 'but it may still not come out: Thicken thin walls in the Wall thickness card can help.'],
        pieces: [{
            piece: 1, gap_mm: 0.02, moved_mm: 0, watertight: true, seam_closed: true,
            spots: [{ at: [1, 2, 3], length_mm: 0.48, width_mm: 1.11, gap_mm: 0.02 }],
            skipped: [],
        }],
    },
};

test('the result says which piece went where, how many welds, how wide and how long', () => {
    const said = logic.summary(RESULT);
    same(said.lines, ['Piece 2 welded to piece 1: 1 weld, 1.1 mm wide, 0.5 mm long.']);
    assert.equal(said.status, 'Piece 2 welded to piece 1: 1 weld, 1.1 mm wide, 0.5 mm long.');
    assert.equal(said.onePiece, true);
    assert.equal(said.kind, 'warn', 'a thin-detail note is a warning');
    assert.equal(said.notes.length, 1);
});

test('several welds give a range; moving first and skipped spots are said', () => {
    const res = plain(RESULT);
    res.weld.notes = [];
    res.shells = [{ index: 0 }, { index: 1 }];
    Object.assign(res.weld.pieces[0], {
        moved_mm: 2.34,
        spots: [{ at: [0, 0, 0], length_mm: 0.3, width_mm: 1.1 }, { at: [4, 0, 0], length_mm: 0.6, width_mm: 1.3 }],
        skipped: ['A further weld would overlap one already placed, so it was left out.'],
    });
    const said = logic.summary(res);
    same(said.lines, ['Piece 2 welded to piece 1: 2 welds, 1.1 to 1.3 mm wide, 0.3 to 0.6 mm long. '
        + 'It was moved 2.3 mm closer first.']);
    same(said.skipped, ['Piece 2: A further weld would overlap one already placed, so it was left out.']);
    assert.equal(said.onePiece, false);
    assert.equal(said.kind, 'ok');
});

test('several details welded at once are each said, and an open seam is a warning', () => {
    const res = plain(RESULT);
    res.weld.notes = [];
    res.weld.pieces.push({ piece: 2, moved_mm: 0, seam_closed: false,
                           spots: [{ at: [9, 9, 9], length_mm: 1, width_mm: 1.2 }], skipped: [] });
    const said = logic.summary(res);
    assert.equal(said.lines.length, 2);
    assert.equal(said.lines[1], 'Piece 3 welded to piece 1: 1 weld, 1.2 mm wide, 1 mm long.');
    assert.equal(said.status, '2 pieces welded to piece 1.');
    assert.match(said.warnings[0], /piece 3 did not close all round.*Run Repair/);
    assert.equal(said.kind, 'warn');
});

test('the welds can be shown on the model in the shape every finding uses', () => {
    const where = logic.location(RESULT.weld);
    same(where, { points: [[1, 2, 3]], total: 1, center: [1, 2, 3], extent: 1.11 });
    const two = logic.location({ pieces: [{ spots: [{ at: [0, 0, 0], width_mm: 1 }, { at: [4, 0, 0], width_mm: 1 }] }] });
    same(two.center, [2, 0, 0]);
    assert.equal(two.extent, 4);
    assert.equal(logic.location({ pieces: [{ spots: [] }] }), null);
});

test('the biggest piece is the largest one, not the one with most triangles', () => {
    // A flat slab of twelve triangles and a finely meshed pin lying on it.
    const pieces = { 0: { index: 0, faces: 1152, size_mm: [24, 2, 2] }, 1: { index: 1, faces: 12, size_mm: [50, 30, 8] } };
    assert.equal(logic.defaultTarget(new Set([0, 1]), i => pieces[i]), 1);
    const labels = plain(logic.targetOptions(new Set([0, 1]), i => pieces[i])).map(o => o.label);
    assert.deepEqual(labels, ['Piece 1', 'Piece 2 (the biggest)']);
});
