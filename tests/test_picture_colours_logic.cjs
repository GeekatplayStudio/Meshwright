/*
 * Colours from a picture in Colour printing (ui/js/colour.js logic.picture*): the counts
 * offered, the line saying how the colours were put on (with the outline fit beside it,
 * and why when they were not placed), the overlay's caption and alternative text, and the
 * picture's colours. Then how the page and the bridge are wired to it.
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

// What colours_from_picture sends back for the raccoon (engine/colour_service.py).
const PLACED = {
    file: 'raccoon.jpeg', method: 'place', fit_iou: 0.953, colour_consistency: 0.74, visible_share: 0.412,
    // Which note says how the colours were put on, and what became of the rest: the window
    // reads these, never the note's words, which are in the person's language.
    note: 0,
    placed_rest: 'The rest (59%: its back and whatever is hidden) took the colour of the part of the model it belongs to.',
    colours: [
        { hex: '#24C7DB', name: 'Cyan', share_of_picture: 0.41 },
        { hex: '#141416', name: 'Black', share_of_picture: 0.27 },
        { hex: '#ECECEC', name: 'White', share_of_picture: 0.0004 },
    ],
};
const PLACED_NOTES = [
    'Colours were placed from the picture: the model\'s outline agrees with the figure\'s to 95%, and the picture '
        + 'shows 41% of its surface. The rest (59%: its back and whatever is hidden) took the colour of the part of '
        + 'the model it belongs to.',
    '1,204 faces in specks smaller than 0.8 mm, or sticking out of a colour\'s edge, were repainted to match their surroundings.',
];
const LIKENESS = { ...PLACED, method: 'likeness', fit_iou: 0.62, colour_consistency: null };
const LIKENESS_NOTES = [
    'The model and the picture are not the same shape, or not seen the same way round (their outlines agree only '
        + '62%), so each of the model\'s colours was given the most alike colour of the picture, not the colour in '
        + 'the same place. Use a picture of this very figure, whole, on a plain background.',
];

/* ---------------------------------------------------------------- how many colours */
test('the count is As in the picture (0) or 2 to 16, whatever was remembered', () => {
    assert.equal(logic.cleanPictureCount(0), 0);
    assert.equal(logic.cleanPictureCount(undefined), 0);
    assert.equal(logic.cleanPictureCount('abc'), 0);
    assert.equal(logic.cleanPictureCount(-3), 0);
    assert.equal(logic.cleanPictureCount(1), 2, 'one colour is nothing to place');
    assert.equal(logic.cleanPictureCount('5'), 5);
    assert.equal(logic.cleanPictureCount(40), 16);
});

test('the counts offered follow the printer, as Reduce colours does, with As in the picture first', () => {
    assert.deepEqual(plain(logic.pictureCountChoices(4, 0).choices), [0, 2, 3, 4]);
    assert.deepEqual(plain(logic.pictureCountChoices(0, 0).choices), [0, 2, 3, 4, 5, 6, 7], 'no printer yet: up to seven');
    assert.deepEqual(plain(logic.pictureCountChoices(4, 6).choices), [0, 2, 3, 4, 5, 6], 'the count chosen stays offered');
    assert.equal(logic.pictureCountChoices(32, 0).top, 16, 'never past what a picture can be said to have');
    for (const [holds, chosen] of [[64, 0], [32, 40], [0, 20], [16, 16]]) {
        assert.ok(Math.max(...logic.pictureCountChoices(holds, chosen).choices) <= 16, `${holds} held, ${chosen} chosen`);
    }
    assert.equal(logic.pictureCountTitle(), 'Every colour the picture has, up to 16', 'the tooltip says the same cap');
    assert.match(read('ui/index.html'), /every colour it has, up to\s+16\./, 'and so does the hint');
    assert.equal(logic.pictureCountLabel(0), 'As in the picture');
    assert.equal(logic.pictureCountLabel(5), '5');
});

/* ---------------------------------------------------------------- how they were put on */
test('placed colours say so with the outline fit beside, and the rest of the engine\'s note under it', () => {
    const how = logic.pictureMethod(PLACED, PLACED_NOTES);
    assert.equal(how.kind, 'place');
    assert.equal(how.headline, 'Placed where the picture shows them — outline fit 95%');
    assert.equal(how.detail, 'The picture shows 41% of the model. The rest (59%: its back and whatever is hidden) '
        + 'took the colour of the part of the model it belongs to.');
    assert.equal(how.noteIndex, 0, 'that note is not said twice in the list');
});

test('a placing note with no rest sent beside it is shown whole, and with none the share seen is said', () => {
    const other = ['Colours were placed from the picture, somehow differently.'];
    assert.equal(logic.pictureMethod({ ...PLACED, placed_rest: null }, other).detail, other[0]);
    const none = logic.pictureMethod(PLACED, []);
    assert.equal(none.detail, 'The picture shows 41% of the model.');
    assert.equal(none.noteIndex, -1);
});

test('matched by likeness says why beside the fit, and keeps the engine\'s advice', () => {
    const how = logic.pictureMethod({ ...LIKENESS, note: 1 }, ['A note before it.', ...LIKENESS_NOTES]);
    assert.equal(how.kind, 'likeness');
    assert.equal(how.headline, 'Matched by likeness, not by place — outline fit 62%, too low to place them by where they are');
    assert.equal(how.detail, LIKENESS_NOTES[0]);
    assert.equal(how.noteIndex, 1);
    // The outline agreed, but the model's own colours did not line up with the picture's.
    const flipped = logic.pictureMethod({ ...LIKENESS, fit_iou: 0.91, colour_consistency: 0.2 }, []);
    assert.match(flipped.headline, /outline fit 91%, but the model's own colours do not line up/);
    assert.match(flipped.detail, /most alike colour of the picture/);
    assert.equal(flipped.noteIndex, -1);
});

test('no IoU or other jargon reaches the page; a missing fit says it was not measured', () => {
    for (const [block, notes] of [[PLACED, PLACED_NOTES], [LIKENESS, LIKENESS_NOTES]]) {
        const how = logic.pictureMethod(block, notes);
        assert.doesNotMatch(how.headline + how.detail, /iou|consistency|intersection/i);
    }
    assert.match(logic.pictureMethod({ method: 'likeness' }, []).headline, /outline fit not measured$/);
});

/* ---------------------------------------------------------------- the overlay and colours */
test('the overlay has a one-line caption for red and blue, and alternative text naming the picture', () => {
    const caption = logic.pictureCaption();
    assert.match(caption, /Red: the figure where the model is not/);
    assert.match(caption, /Blue: the model where the figure is not/);
    assert.doesNotMatch(caption, /\n/);
    assert.equal(logic.pictureAlt(PLACED), 'The picture raccoon.jpeg with the model\'s outline drawn over it, outline fit 95%.');
});

test('the picture\'s colours come with their names and share of the figure, unsafe colours made safe', () => {
    const list = plain(logic.pictureColours({ colours: [...PLACED.colours, { hex: 'red;}', name: '' }] }));
    assert.equal(list.length, 4);
    assert.deepEqual(list[0], { hex: '#24c7db', name: 'Cyan', share: '41%', label: 'Cyan, 41% of the figure' });
    assert.equal(list[2].share, 'under 0.1%', 'a tiny share is still said, not rounded to nothing');
    assert.equal(list[3].hex, '#808080', 'never a style injection');
    assert.equal(list[3].name, '#808080');
    assert.equal(logic.pictureColoursLead(PLACED), 'The 3 colours in raccoon.jpeg');
    assert.deepEqual(plain(logic.pictureColours(null)), []);
});

test('the result shows for a paint taken from a picture, and an overlay only beside that very paint', () => {
    assert.ok(logic.pictureShows({ mode: 'picture', picture: PLACED }));
    assert.ok(!logic.pictureShows({ mode: 'families', picture: PLACED }));
    assert.ok(!logic.pictureShows({ mode: 'picture' }));
    assert.ok(!logic.pictureShows(null));
    assert.equal(logic.pictureSig(PLACED), logic.pictureSig({ ...PLACED, overlay_png: 'data:image/png;base64,AA' }),
        'the answer (with its image) and the paint kept on the model (without) are the same taking');
    assert.notEqual(logic.pictureSig(PLACED), logic.pictureSig(LIKENESS));
});

test('the same picture taken again with another count redraws its colours, even when nothing else moved', () => {
    // Matched by likeness: the fit, the share seen (none) and the consistency (none) are the
    // same whatever the count; only the colours differ.
    const five = { file: 'raccoon.jpeg', method: 'likeness', fit_iou: 0.62, colour_consistency: null, visible_share: 0,
        colours: PLACED.colours.concat([{ hex: '#E42DC5', name: 'Magenta', share_of_picture: 0.1 },
            { hex: '#EEDE1A', name: 'Yellow', share_of_picture: 0.05 }]) };
    const three = { ...five, colours: five.colours.slice(0, 3) };
    const joined = { ...five, colours: [{ hex: '#1C8F9E', name: 'Teal', share_of_picture: 0.68 }, ...five.colours.slice(1, 3)] };
    assert.notEqual(logic.pictureSig(five), logic.pictureSig(three), 'another count is another taking');
    assert.notEqual(logic.pictureSig(three), logic.pictureSig(joined), 'as are other colours of the same count');
    const key = b => logic.pictureDrawKey(b, LIKENESS_NOTES, 'data:image/png;base64,AAAA');
    assert.notEqual(key(five), key(three));
    assert.notEqual(key(three), key(joined));
    assert.equal(key(five), key({ ...five }), 'and the same answer is not rebuilt');
    assert.notEqual(key(five), logic.pictureDrawKey(five, LIKENESS_NOTES, ''), 'the overlay arriving redraws it');
});

/* ---------------------------------------------------------------- the wiring */
test('the card has the button, the count and the result, and colour.js runs them', () => {
    const html = read('ui/index.html');
    for (const id of ['colourPictureFold', 'colourPictureCount', 'btnColourPicture', 'colourPictureResult',
        'colourPictureOverlay', 'colourPictureCaption', 'colourPictureMethod', 'colourPictureColours']) {
        assert.match(html, new RegExp(`id="${id}"`), id);
    }
    assert.match(html, /Paint the model in the colours of the picture it was\s+made from, in the same places\./);
    assert.match(html, /role="radiogroup"\s+aria-labelledby="colourPictureCountLabel"/);
    const colour = read('ui/js/colour.js');
    assert.match(colour, /bridge\('colours_from_picture'\)/);
    assert.match(colour, /await fn\('', count, prefs\.detail\)/, 'no path: the desktop asks with its Open dialog');
    assert.match(colour, /res && res\.canceled\) return;/, 'cancelling says nothing');
});

test('the overlay opens larger from a button, in a labelled dialog that Esc closes', () => {
    const html = read('ui/index.html');
    assert.match(html, /<button type="button" class="colour-picture-zoom" id="btnColourPictureZoom"[\s\S]*?<img id="colourPictureOverlay"/,
        'a button, so a click, Enter and Space all open it');
    assert.match(html, /<div class="modal hidden" id="pictureFit" role="dialog" aria-modal="true" aria-labelledby="pictureFitTitle"/);
    assert.match(html, /id="btnPictureFitClose"[^>]*aria-label="Close"/);
    const colour = read('ui/js/colour.js');
    assert.match(colour, /\$\('btnColourPictureZoom'\)\.addEventListener\('click', openPictureFit\)/);
    assert.match(colour, /e\.key === 'Escape'\) \{ e\.preventDefault\(\); closePictureFit\(\); \}/);
    assert.match(colour, /big\.alt = small\.alt;/, 'the larger picture keeps the alternative text');
});

test('the bridge asks for the picture before it takes the heavy-operation gate, and takes a path as given', () => {
    const app = read('app.py');
    assert.match(app, /def colours_from_picture\(self, path: str = "", count: int = 0, min_detail_mm: float = 0\.8\)/);
    assert.match(app, /@_heavy\("colours_from_picture"\)\s+def _paint_from_picture/);
    assert.match(app, /_PICTURE_FILES = \('Pictures \(\*\.png;\*\.jpg;\*\.jpeg;\*\.webp\)'/);
});

test('in a narrow panel the result stacks, and a long file name never widens it', () => {
    const css = read('ui/css/style.css');
    const rule = sel => {
        const m = new RegExp(`(?:^|\\n)${sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} \\{([^}]*)\\}`).exec(css);
        assert.ok(m, `no rule for ${sel}`);
        return m[1];
    };
    const result = rule('.colour-picture-result');
    assert.match(result, /flex-direction: column/, 'the overlay on its own row, the words full width below it');
    assert.match(result, /overflow-wrap: anywhere/);
    assert.match(result, /min-width: 0/);
    assert.doesNotMatch(css, /\.colour-picture-result \{[^}]*grid-template-columns/, 'no narrow column beside the picture');
    assert.match(rule('.colour-picture-used'), /text-overflow: ellipsis/);
    assert.match(rule('.colour-picture-used'), /max-width: 100%/);
    assert.match(rule('.colour-picture-colours li'), /minmax\(0, 1fr\)/);
    const colour = read('ui/js/colour.js');
    assert.match(colour, /used\.title = block && block\.file \?/, 'the whole name is in the tooltip');
});

/* The colour names the engine gives are English data (kept in the paint, matched by name,
   written into the 3MF); the window says them in the person's language. */
test('engine colour names are said in Russian, and English and a person\'s own names are left as they are', () => {
    assert.equal(logic.colourName('dark blue'), 'dark blue');
    assert.equal(logic.colourName('Cyan'), 'Cyan');
    delete require.cache[require.resolve('../ui/js/i18n.js')];
    const ru = require('../ui/js/i18n.js');
    ru.setCatalogue('ru', require('../ui/locales/ru.json'), require('../ui/locales/en.json'));
    const box = vm.createContext({ window: { t: ru.t, meshwrightI18n: ru }, document: { addEventListener() {} }, console });
    vm.runInContext(read('ui/js/colour.js'), box);
    const said = box.window.meshwrightColour.logic;
    assert.equal(said.colourName('dark blue'), 'тёмно-синий');
    assert.equal(said.colourName('Cyan'), 'Голубой');
    assert.equal(said.colourName('darker red'), 'красный потемнее');
    assert.equal(said.colourName('green 2'), 'зелёный 2');
    assert.equal(said.colourName('Galaxy Black PLA'), 'Galaxy Black PLA');
    assert.equal(said.colourName(''), '');
    const shown = plain(said.pictureColours(PLACED)).map(c => c.name);
    assert.deepEqual(shown, ['Голубой', 'Чёрный', 'Белый']);
});
