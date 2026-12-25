/*
 * Follow the shape in Colour printing (ui/js/colour.js logic.cleanShape, shapeDefaults,
 * shapeChoices, detailsReady, detailsGone and the messages): the remembered settings made
 * safe, the filaments it starts with, which choices survive new filaments, and what it says.
 * Then how the page and the bridge are wired to it.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');
const i18n = require('../ui/js/i18n.js');   // the words, in English
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} }, console });
vm.runInContext(read('ui/js/colour.js'), context);
const { logic } = context.window.meshwrightColour;
const plain = v => JSON.parse(JSON.stringify(v));

// The purple demon after Reduce: purple body, grey letters, a little black.
const DEMON = [
    { slot: 1, hex: '#202020', name: 'Black', share: 0.04 },
    { slot: 2, hex: '#6a3d9a', name: 'Purple', share: 0.81 },
    { slot: 3, hex: '#8a8f98', name: 'Grey', share: 0.15 },
];

/* ---------------------------------------------------------------- remembered settings */
test('the remembered settings start at 40°, 20 triangles and both boxes on', () => {
    assert.deepEqual(plain(logic.cleanShape(undefined)), { steep: 40, maxFaces: 20, follow: true, sides: true });
    assert.deepEqual(plain(logic.cleanShape('junk')), { steep: 40, maxFaces: 20, follow: true, sides: true });
});

test('a steepness or patch size out of range is brought inside it; nonsense falls back', () => {
    assert.equal(logic.cleanShape({ steep: 5 }).steep, 20);
    assert.equal(logic.cleanShape({ steep: 90 }).steep, 75);
    assert.equal(logic.cleanShape({ steep: '52.6' }).steep, 53);
    assert.equal(logic.cleanShape({ steep: 'steep' }).steep, 40);
    assert.equal(logic.cleanShape({ maxFaces: 0 }).maxFaces, 1);
    assert.equal(logic.cleanShape({ maxFaces: 5e6 }).maxFaces, 100000);
    assert.equal(logic.cleanShape({ maxFaces: '250' }).maxFaces, 250);
    assert.equal(logic.cleanShape({ maxFaces: null }).maxFaces, 1, 'null reads as 0, kept to the lowest');
});

test('a box turned off stays off; "Sides" keeps its choice while the first box is off', () => {
    assert.equal(logic.cleanShape({ follow: false }).follow, false);
    assert.equal(logic.cleanShape({ follow: false, sides: true }).sides, true);
    assert.equal(logic.cleanShape({ sides: false }).sides, false);
});

/* ---------------------------------------------------------------- the filaments it starts with */
test('details now in the largest filament, raised in the next largest, carved left as is', () => {
    assert.deepEqual(plain(logic.shapeDefaults(DEMON)), { only: 2, raised: 3, carved: 0 });
});

test('with one filament there is nothing to raise into; with none, all is left as is', () => {
    assert.deepEqual(plain(logic.shapeDefaults([DEMON[1]])), { only: 2, raised: 0, carved: 0 });
    assert.deepEqual(plain(logic.shapeDefaults([])), { only: 0, raised: 0, carved: 0 });
    assert.deepEqual(plain(logic.shapeDefaults(null)), { only: 0, raised: 0, carved: 0 });
});

test('equal shares go to the lower filament number, so the choice does not flicker', () => {
    const even = [{ slot: 2, share: 0.5 }, { slot: 1, share: 0.5 }];
    assert.deepEqual(plain(logic.shapeDefaults(even)), { only: 1, raised: 2, carved: 0 });
});

test('choices made by hand are kept while they still name a filament, else become the default', () => {
    assert.deepEqual(plain(logic.shapeChoices(DEMON, null)), { only: 2, raised: 3, carved: 0 });
    assert.deepEqual(plain(logic.shapeChoices(DEMON, { only: 0, raised: 1, carved: 3 })), { only: 0, raised: 1, carved: 3 });
    // Merging two filaments renumbered them: filament 3 is gone.
    const merged = DEMON.slice(0, 2);
    assert.deepEqual(plain(logic.shapeChoices(merged, { only: 3, raised: 3, carved: 0 })), { only: 2, raised: 1, carved: 0 });
    assert.deepEqual(plain(logic.shapeChoices(DEMON, { only: 'x', raised: -1, carved: 0 })), { only: 2, raised: 3, carved: 0 });
});

test('Colour the details needs a filament for raised, carved, or both', () => {
    assert.equal(logic.detailsReady(0, 0), false);
    assert.equal(logic.detailsReady(3, 0), true);
    assert.equal(logic.detailsReady(0, 1), true);
    assert.equal(logic.detailsReady('2', '0'), true);
});

test('a new painting, or none, ends clicking the old details out; hand edits and undo do not', () => {
    for (const op of ['load', 'load_obj', 'recover', 'revert', 'reduce_colours', 'colours_from_picture', 'full_colour', 'clear_colours']) {
        assert.equal(logic.detailsGone(op, true), true, op);
    }
    for (const op of ['colour_details', 'add_detail', 'leave_detail', 'fix_stray_colours', 'brush_colours', 'undo', 'redo', '']) {
        assert.equal(logic.detailsGone(op, true), false, op);
    }
    assert.equal(logic.detailsGone('colour_details', false), true, 'no paint, nothing to click');
});

/* ---------------------------------------------------------------- what it says */
test('Fix stray colours says how many faces, and the sides only when some moved', () => {
    assert.equal(logic.strayDone({ repainted: 12345, stray: { patches: 830, faces: 830, sides: 0, moved: 11515, kept: 3 } }),
        "Moved the colour edges onto the shape's edges and fixed stray patches: 12,345 faces. Undo takes it back.");
    assert.equal(logic.strayDone({ repainted: 1, stray: { patches: 1, faces: 1, sides: 0 } }),
        'Fixed 1 face in stray patches. Undo takes it back.');
    assert.equal(logic.strayDone({ stray: { faces: 40 } }), 'Fixed 40 faces in stray patches. Undo takes it back.');
});

test('Colour the details says how many, in how many faces, and how to leave one out', () => {
    assert.equal(logic.detailsDone({ details: 1998, repainted: 258759 }),
        'Coloured 1,998 details (258,759 faces). Click Pick details on the model to leave one out. Undo takes it all back.');
    assert.match(logic.detailsDone({ details: 1, repainted: 1 }), /^Coloured 1 detail \(1 face\)\./);
});

test('a click on a detail says which way it went', () => {
    assert.match(logic.toggleDone({ left_out: true }), /^That detail is back to how it was\./);
    assert.match(logic.toggleDone({ left_out: false }), /^That detail is coloured again\./);
});

/* ---------------------------------------------------------------- the page and the bridge */
test('the fold sits after the brush, before Tidy, with every control colour.js runs', () => {
    const html = read('ui/index.html');
    const brush = html.indexOf('id="colourBrushFold"');
    const shape = html.indexOf('id="colourShapeFold"');
    const tidy = html.indexOf('id="btnColourTidy"');
    assert.ok(brush > 0 && shape > brush && tidy > shape, 'Brush, then Follow the shape, then Tidy');
    assert.match(html, /<details class="colour-sub" id="colourShapeFold">\s*<summary[^>]*>Follow the shape<\/summary>/);
    for (const id of ['colourShapeSteep', 'colourShapeSteepValue', 'colourStrayMax', 'chkStrayFollow', 'chkStraySides',
        'btnColourStray', 'colourDetailOnly', 'colourDetailRaised', 'colourDetailCarved', 'btnColourDetails',
        'colourDetailPickRow', 'btnColourDetailPick']) {
        assert.match(html, new RegExp(`id="${id}"`), id);
    }
    assert.match(html, /id="colourShapeSteep" min="20" max="75" step="1" value="40"/);
    assert.match(html, /id="colourStrayMax"[^>]*data-step="1"[\s\S]*?min="1" max="100000"/);
    assert.match(html, /id="btnColourDetails" class="btn btn-primary wide" disabled/);
    assert.match(html, /id="btnColourDetailPick" class="btn wide" aria-pressed="false"/);
});

test('colour.js calls the three bridge methods with the settings, in the order app.py takes them', () => {
    const js = read('ui/js/colour.js');
    assert.match(js, /bridge\('fix_stray_colours'\)[\s\S]*?fn\(s\.maxFaces, s\.follow, s\.follow && s\.sides, s\.steep\)/);
    assert.match(js, /bridge\('colour_details'\)[\s\S]*?fn\(target\.raised, target\.carved, detailOnly, prefs\.shape\.steep, 12\)/);
    assert.match(js, /bridge\('toggle_detail'\)[\s\S]*?send: \(\) => fn\(point\)/);
    const py = read('app.py');
    assert.match(py, /def fix_stray_colours\(self, max_faces: int = 20, follow_shape: bool = True, sides: bool = True,\s+steep_deg/);
    assert.match(py, /def colour_details\(self, raised_slot: int = 0, carved_slot: int = 0, only_slot: int = 0,\s+steep_deg: float = 40\.0, smallest: int = 12\)/);
    assert.match(py, /def toggle_detail\(self, point\)/);
});
