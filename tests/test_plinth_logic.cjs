/*
 * Plinth (ui/js/plinth.js): what add_plinth is sent, the button's Add or Update and
 * the replace that goes with it, the filament choices, the words after it is on, and
 * the card itself driven on a small stand-in page: a click sends what the boxes say,
 * a plinth step turns the button into Update, any other step turns it back, and the
 * filament lists are not rebuilt under the pointer.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const source = fs.readFileSync(path.join(__dirname, '../ui/js/plinth.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, context);
const { logic } = context.window.meshwrightPlinth;
const plain = v => JSON.parse(JSON.stringify(v));   // out of the vm context, so arrays compare as arrays
const PRINTER_ID = 'bambu lab|a1 mini';
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);

const PALETTE = [
    { slot: 1, hex: '#d03030', name: 'Red', area_mm2: 12 },
    { slot: 2, hex: '#f0f0f0', name: 'White' },
];

/* ---------------------------------------------------------------- what is sent */
test('the usual plinth: round, 5 mm beyond, 5 mm tall, no name, the model\'s colour', () => {
    const v = logic.validate({});
    assert.ok(v.ok);
    same(v.args, ['round', 5, 5, 0, '', 0, 'raised', 0, 0, 'mm', false, '', 'top'], 'sink 0: the engine\'s own 0.5 mm');
});

test('every box goes in its place, in the order the bridge takes them', () => {
    const v = logic.validate({
        shape: 'outline', margin: '8', height: '3,5', sink: '2.04', text: '  Hero  of   Time ', textMm: '7.25', style: 'engraved',
        plinthSlot: '2', textSlot: '1', unit: 'cm', technology: 'fdm', palette: PALETTE, replace: true,
        printerId: 'bambu lab|a1 mini', place: 'side',
    });
    assert.ok(v.ok);
    same(v.args, ['outline', 8, 3.5, 2, 'Hero of Time', 7.3, 'engraved', 2, 1, 'cm', true, 'bambu lab|a1 mini', 'side']);
});

test('the name goes on the top or the front side; anything else, or no name, is the top', () => {
    assert.equal(logic.validate({ text: 'Hero', place: 'side' }).args[12], 'side');
    assert.equal(logic.validate({ text: 'Hero', place: 'top' }).args[12], 'top');
    assert.equal(logic.validate({ text: 'Hero', place: 'back' }).args[12], 'top');
    assert.equal(logic.validate({ text: '', place: 'side' }).args[12], 'top', 'no name, nowhere to put it');
    same(logic.PLACES, ['top', 'side']);
});

test('the hint says where the name goes, and on the side how tall the plinth must be for it', () => {
    assert.match(logic.letterHint('fdm', 'top'), /^Set on the top of the plinth, in front of the model\./);
    assert.equal(logic.letterHint('fdm', 'side', { name: 'Hero', letterMm: 6, height: 5 }),
        'Set on the front side of the plinth, which needs to be about 9.5 mm tall for these letters (it is 5 mm now). '
        + 'Letters smaller than 5 mm do not print clearly in filament.');
    assert.match(logic.letterHint('fdm', 'side', { name: 'Gary', letterMm: 6, height: 12 }),
        /about 11\.5 mm tall for these letters\. Letters/, 'tall enough already: nothing said of now');
    assert.match(logic.letterHint('resin', 'side', { name: 'Hi' }), /about 10 mm tall.*smaller than 3 mm do not print clearly in resin/);
});

test('the side height in the hint is never lower than the engine needs, and at most half a millimetre more', () => {
    // engine/plinth.py's own answers: the lowest plinth, in half millimetres, each name
    // is built on at these letter sizes (a 150 x 40 mm model, the usual 5 mm margin).
    const engine = { 'Hero|5': 8.5, 'Hero|6': 9.5, 'Hero|8': 11.5, 'Hi|5': 9, 'Hi|6': 10, 'Hi|8': 12.5,
        'Gary|5': 9.5, 'Gary|6': 11, 'Gary|8': 13.5, 'Quay|5': 9.5, 'Quay|6': 11, 'Quay|8': 13.5,
        'Émile|5': 10, 'Émile|6': 11.5, 'Émile|8': 14, 'Zoë|5': 8.5, 'Zoë|6': 10, 'Zoë|8': 12,
        'A&B|5': 8.5, 'A&B|6': 9.5, 'A&B|8': 12, 'jojo|5': 10, 'jojo|6': 11.5, 'jojo|8': 14.5,
        'Bob 8|5': 8.5, 'Bob 8|6': 9.5, 'Bob 8|8': 11.5 };
    for (const [key, need] of Object.entries(engine)) {
        const [name, size] = key.split('|');
        const said = logic.sideHeight(name, Number(size));
        assert.ok(said >= need && said <= need + 0.5, `${key}: said ${said}, the engine needs ${need}`);
    }
    assert.equal(logic.sideHeight('Hero', 0), 9.5, 'no size: the usual 6 mm letters');
});

test('anything not offered falls back to what is', () => {
    const v = logic.validate({ shape: 'hexagon', style: 'embossed', unit: 'furlong' });
    same([v.args[0], v.args[6], v.args[9]], ['round', 'raised', 'mm']);
});

test('margin and height: 1 to 50 mm, empty is the usual 5, words for anything else', () => {
    same(logic.size('', 'margin'), { ok: true, value: 5, error: '' });
    same(logic.size(12, 'height'), { ok: true, value: 12, error: '' });
    assert.equal(logic.size('0.5', 'margin').ok, false);
    assert.match(logic.size('0.5', 'margin').error, /^Choose a margin from 1 to 50 mm\.$/);
    assert.match(logic.size('60', 'height').error, /^Choose a height from 1 to 50 mm\.$/);
    assert.match(logic.size('lots', 'height').error, /Type a height in millimetres/);
    const bad = logic.validate({ margin: '99' });
    assert.equal(bad.ok, false);
    assert.match(bad.error, /margin/);
    // A box left is brought inside the range, not refused.
    assert.equal(logic.clampSize('80', 'margin'), 50);
    assert.equal(logic.clampSize('0', 'height'), 1);
    assert.equal(logic.clampSize('4.26', 'height'), 4.3);
    assert.equal(logic.clampSize('x', 'height'), null);
});

test('sink: 0.2 to 20 mm; empty sends 0, the engine\'s own 0.5 mm', () => {
    same(logic.size('', 'sink'), { ok: true, value: 0.5, error: '' });
    same(logic.size('1.25', 'sink'), { ok: true, value: 1.3, error: '' });
    assert.equal(logic.validate({ sink: '' }).args[3], 0);
    assert.equal(logic.validate({ sink: '0.2' }).args[3], 0.2);
    assert.equal(logic.validate({ sink: 20 }).args[3], 20);
    const shallow = logic.validate({ sink: '0.1' });
    assert.equal(shallow.ok, false);
    assert.equal(shallow.error, 'Choose how far it sinks from 0.2 to 20 mm.');
    assert.equal(logic.validate({ sink: '21' }).ok, false);
    assert.match(logic.validate({ sink: 'deep' }).error, /Type how far it sinks in millimetres/);
    assert.equal(logic.clampSize('0', 'sink'), 0.2);
    assert.equal(logic.clampSize('35', 'sink'), 20);
});

test('letters: empty or 0 is the usual 6 mm (sent as 0); the printer sets the smallest', () => {
    same(logic.letterSize('', 'fdm'), { ok: true, value: 0, error: '' });
    same(logic.letterSize('0', 'fdm'), { ok: true, value: 0, error: '' });
    assert.equal(logic.letterSize('4', 'fdm').ok, false);
    assert.match(logic.letterSize('4', 'fdm').error, /from 5 to 40 mm tall.*filament printer/);
    assert.equal(logic.letterSize('4', 'resin').ok, true);
    assert.equal(logic.letterSize('2', 'resin').ok, false);
    assert.match(logic.letterSize('2', 'resin').error, /resin printer/);
    assert.equal(logic.letterSize('41', 'resin').ok, false);
    assert.equal(logic.textMin('RESIN'), 3);
    assert.equal(logic.textMin(''), 5, 'filament when no printer is chosen');
    assert.match(logic.letterHint('resin'), /smaller than 3 mm do not print clearly in resin/);
    assert.match(logic.letterHint(undefined), /smaller than 5 mm do not print clearly in filament/);
});

test('the letter size only matters when there is a name', () => {
    const none = logic.validate({ text: '   ', textMm: '2', textSlot: 2, palette: PALETTE });
    assert.ok(none.ok, 'no name: the size box is not looked at');
    same([none.args[4], none.args[5], none.args[8]], ['', 0, 0], 'and no name filament is sent');
    const small = logic.validate({ text: 'Hero', textMm: '2', technology: 'fdm' });
    assert.equal(small.ok, false);
    assert.match(small.error, /from 5 to 40 mm/);
});

test('a name longer than 24 characters is refused in words', () => {
    const v = logic.validate({ text: 'A'.repeat(25) });
    assert.equal(v.ok, false);
    assert.match(v.error, /up to 24 characters/);
    assert.ok(logic.validate({ text: 'A'.repeat(24) }).ok);
});

/* ---------------------------------------------------------------- filaments */
test('filaments are offered only when the model has some', () => {
    assert.equal(logic.hasFilaments([]), false);
    assert.equal(logic.hasFilaments(null), false);
    assert.equal(logic.hasFilaments(PALETTE), true);
    // A slot is never sent for a model without filaments: the engine would refuse it.
    const v = logic.validate({ plinthSlot: 2, textSlot: 1, text: 'Hi', palette: [] });
    same([v.args[7], v.args[8]], [0, 0]);
});

test('the choices: the model\'s colour (or the plinth\'s) first, then each filament', () => {
    same(logic.slotOptions(PALETTE, 'plinth'), [
        { value: 0, label: 'The model\'s colour', hex: '' },
        { value: 1, label: 'Filament 1 · Red', hex: '#d03030' },
        { value: 2, label: 'Filament 2 · White', hex: '#f0f0f0' },
    ]);
    same(logic.slotOptions(PALETTE, 'text')[0], { value: 0, label: 'Same as the plinth', hex: '' });
    assert.equal(logic.slotOptions([{ slot: 3, hex: 'red' }], 'plinth')[1].label, 'Filament 3');
    assert.equal(logic.slotOptions([{ slot: 3, hex: 'red' }], 'plinth')[1].hex, '', 'only a real colour is drawn');
});

test('a filament that has gone falls back to the model\'s colour', () => {
    assert.equal(logic.keepSlot('2', PALETTE), 2);
    assert.equal(logic.keepSlot(3, PALETTE), 0);
    assert.equal(logic.keepSlot('x', PALETTE), 0);
    assert.equal(logic.keepSlot(-1, PALETTE), 0);
    const v = logic.validate({ plinthSlot: 5, palette: PALETTE });
    assert.equal(v.args[7], 0);
});

test('the swatch beside each choice: the filament, the plinth\'s for "same", none for the model\'s', () => {
    assert.equal(logic.swatch(1, PALETTE, 'plinth'), '#d03030');
    assert.equal(logic.swatch(0, PALETTE, 'plinth'), '');
    assert.equal(logic.swatch(0, PALETTE, 'text', 2), '#f0f0f0', 'same as the plinth');
    assert.equal(logic.swatch(1, PALETTE, 'text', 2), '#d03030');
    assert.equal(logic.swatch(0, PALETTE, 'text', 0), '');
});

/* ---------------------------------------------------------------- Add or Update */
test('Update only when the step on screen is known to be a plinth', () => {
    assert.equal(logic.onPlinth({ key: 't1#state #4', operation: 'add_plinth' }, 't1#state #4'), true);
    assert.equal(logic.onPlinth({ key: 't1#state #4', operation: 'add_plinth' }, 't1#state #5'), false, 'a step since');
    assert.equal(logic.onPlinth({ key: 't1#state #4', operation: 'add_plinth' }, 't2#state #4'), false, 'another tab');
    assert.equal(logic.onPlinth({ key: 't1#state #4', operation: 'cut_plane' }, 't1#state #4'), false);
    assert.equal(logic.onPlinth(null, 't1#state #4'), false);
    assert.equal(logic.buttonLabel({ plinth: false }), 'Add plinth');
    assert.equal(logic.buttonLabel({ plinth: true }), 'Update plinth');
    assert.equal(logic.buttonLabel({ plinth: false, busy: true }), 'Adding the plinth…');
    assert.equal(logic.buttonLabel({ plinth: true, busy: true }), 'Changing the plinth…');
    assert.match(logic.buttonTitle(true), /Swaps the plinth.*old one stays/);
    assert.match(logic.buttonTitle(false), /Undo takes it off/);
});

test('the line above the button says what to do', () => {
    same(logic.stateLine({ hasModel: false }), { text: 'Open a model to stand it on a plinth.', warn: false });
    const old = logic.stateLine({ hasModel: true, bridge: false });
    assert.equal(old.warn, true);
    assert.match(old.text, /run install\.bat again/);
    assert.match(logic.stateLine({ hasModel: true, plinth: true }).text, /Update plinth/);
    assert.equal(logic.stateLine({ hasModel: true }).text, '');
});

/* ---------------------------------------------------------------- the words */
const ROUND = { shape: 'round', width_mm: 37.02, depth_mm: 37.0, height_mm: 5, margin_mm: 5, sink_mm: 0.5,
    chamfer_mm: 0.6, contact_mm2: 200.4, outlines: 1, plinth_slot: 0, text_slot: 0 };

test('after it is on: the plinth\'s size, what the model stands on, and that Undo takes it off', () => {
    const said = logic.summary(ROUND);
    assert.equal(said.lines[0], 'On a round plinth 37 mm across, 5 mm tall, standing on 200 mm². Undo takes it off.');
    assert.equal(said.lines[1], 'The model sinks 0.5 mm into it, so the two print as one piece.');
    assert.equal(said.status, 'Stood on a plinth');
});

test('the name is said with how it is set', () => {
    const said = logic.summary({ ...ROUND, shape: 'rectangle', width_mm: 52.25, depth_mm: 41, contact_mm2: 88.04,
        text: 'Hero', text_mm: 6, style: 'raised' });
    assert.equal(said.lines[0], 'On a rectangular plinth 52.3 × 41 mm, 5 mm tall, standing on 88 mm², '
        + 'with “Hero” raised in front. Undo takes it off.');
    const engraved = logic.summary({ ...ROUND, shape: 'outline', width_mm: 1234.5, depth_mm: 60, contact_mm2: 4321,
        text: 'Ann', style: 'engraved' }, true);
    assert.equal(engraved.lines[0], 'Now on a plinth that follows its outline, 1,235 × 60 mm, 5 mm tall, standing on '
        + '4,321 mm², with “Ann” engraved in front. Undo takes it off.');
    const side = logic.summary({ ...ROUND, text: 'Ann', style: 'raised', name_on: 'side' });
    assert.match(side.lines[0], /with “Ann” raised on its front side\. Undo takes it off\.$/);
    assert.equal(engraved.status, 'Plinth changed');
});

test('the engine\'s warning about how it stands is passed on as it is said', () => {
    const warning = 'Only 3 mm² of the model touches the plinth: it could snap off. Sink it deeper.';
    const said = logic.summary({ ...ROUND, warning: `  ${warning} ` });
    assert.equal(said.warning, warning);
    assert.equal(said.lines.length, 2, 'beside the result, not in place of it');
    assert.equal(logic.summary(ROUND).warning, '');
    assert.equal(logic.summary({ ...ROUND, warning: { not: 'words' } }).warning, '');
});

test('numbers the engine did not give are not made up', () => {
    const said = logic.summary({});
    assert.match(said.lines[0], /\? × \? mm, \? mm tall, standing on \? mm²/);
    assert.equal(said.lines.length, 1, 'no sink line without a sink');
});

test('a refusal says where to go next', () => {
    assert.equal(logic.errorAction('The model is open. Run Repair first, then try again.'), 'repair');
    assert.equal(logic.errorAction('Two of the parts overlap. Keep only the parts you want (Pieces), then try again.'),
        'pieces');
    assert.equal(logic.errorAction('Choose letters at least 5 mm tall'), '');
    assert.equal(logic.errorText({ success: false, error: 'No.' }, 'fallback'), 'No.');
    assert.equal(logic.errorText(null, 'fallback'), 'fallback');
});

test('what is remembered: shape, sizes, letters; never a name', () => {
    same(logic.cleanPrefs(null), { shape: 'round', margin: 5, height: 5, sink: 0.5, style: 'raised', place: 'top', textMm: 6 });
    same(logic.cleanPrefs({ shape: 'outline', margin: 12, height: 99, sink: 3, style: 'engraved', place: 'side', textMm: 4,
        text: 'Hero' }), { shape: 'outline', margin: 12, height: 5, sink: 3, style: 'engraved', place: 'side', textMm: 4 });
    assert.equal(logic.cleanPrefs({ place: 'underneath' }).place, 'top');
    assert.equal(logic.cleanPrefs({ sink: 50 }).sink, 0.5, 'a sink out of range is not brought back');
});

/* ---------------------------------------------------------------- the page */
test('every element the card uses is on the page, in Fix & shape right after Cut', () => {
    const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
    const ids = new Set([...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1]));
    for (const id of ids) {
        if (['stateBadge', 'selUnit', 'btnRepair', 'cardRepair', 'cardShells', 'shellList'].includes(id)) {
            assert.match(html, new RegExp(`id="${id}"`), `#${id}, the app's own`);
            continue;
        }
        assert.match(html, new RegExp(`id="${id}"`), `#${id}`);
    }
    // Also the ones it reaches through a string.
    for (const id of ['plinthShape', 'plinthStyle', 'plinthPlace', 'plinthSlotSwatch', 'plinthTextSlotSwatch']) {
        assert.match(html, new RegExp(`id="${id}"`), `#${id}`);
    }
    for (const shape of logic.SHAPES) assert.match(html, new RegExp(`data-shape="${shape}"`));
    for (const style of logic.STYLES) assert.match(html, new RegExp(`data-style="${style}"`));
    assert.match(html, /<details id="plinthFold" data-fold="plinth">/, 'shut until wanted, then remembered');
    assert.match(html, /<h2><span data-i18n="card\.plinth\.title">Plinth<\/span> <span class="card-sub" data-i18n="card\.plinth\.sub">a base with a name<\/span><\/h2>/);
    assert.match(html, /id="plinthText" maxlength="24" placeholder="Leave empty for none"/);
    const fix = html.indexOf('Fix &amp; shape');
    const cut = html.indexOf('id="cardCut"');
    const plinth = html.indexOf('id="cardPlinth"');
    const scale = html.indexOf('id="cardScale"');
    const surface = html.indexOf('Surface &amp; colour');
    assert.ok(fix < cut && cut < plinth && plinth < scale && scale < surface, 'right after Cut, in Fix & shape');
    // Loaded after cut.js, before anything that follows it.
    const cutScript = html.indexOf('<script src="js/cut.js"></script>');
    const plinthScript = html.indexOf('<script src="js/plinth.js"></script>');
    assert.ok(cutScript > 0 && plinthScript > cutScript, 'plinth.js after cut.js');
});

test('the app tells the card about every model, and Colour printing shares its filaments', () => {
    const app = fs.readFileSync(path.join(__dirname, '../ui/js/app.js'), 'utf8');
    assert.ok((app.match(/meshwrightPlinth\.refresh\(/g) || []).length >= 3, 'shown, closed and turned');
    // In showModel, after Colour printing has the new result.
    const colour = app.indexOf('window.meshwrightColour.refresh(res);');
    const plinth = app.indexOf('window.meshwrightPlinth.refresh(res);');
    assert.ok(colour > 0 && plinth > colour);
    const colourJs = fs.readFileSync(path.join(__dirname, '../ui/js/colour.js'), 'utf8');
    assert.match(colourJs, /palette: \(\) => \(hasModel\(\) \? palette\(\)/);
});

test('the plinth job has a name, and is announced when it finishes in another tab', () => {
    const tabsContext = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} }, console, setTimeout, clearTimeout });
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8'), tabsContext);
    const tabs = tabsContext.window.meshwrightTabs.logic;
    assert.equal(tabs.DOING.add_plinth, 'Adding the plinth');
    assert.ok(!tabs.QUIET.has('add_plinth'), 'a change the person asked for, not a quiet look');
});

/* ---------------------------------------------------------------- the card, driven */
/* A stand-in page: just enough of the DOM for plinth.js, built from the ids it uses. */
function fakePage() {
    const nodes = new Map();
    const make = (tag, id) => {
        const listeners = {};
        const classes = new Set();
        const node = {
            tagName: tag.toUpperCase(), id, dataset: {}, style: {}, title: '', disabled: false, tabIndex: 0,
            children: [], attrs: {}, rebuilt: 0, _text: '', _value: '',
            classList: {
                add: c => classes.add(c), remove: c => classes.delete(c), contains: c => classes.has(c),
                toggle: (c, on) => { const want = on === undefined ? !classes.has(c) : !!on; if (want) classes.add(c); else classes.delete(c); return want; },
            },
            get className() { return [...classes].join(' '); },
            set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach(c => classes.add(c)); },
            get textContent() { return node._text + node.children.map(c => c.textContent).join(''); },
            set textContent(v) { node._text = String(v); node.children = []; },
            get value() {
                if (node.tagName !== 'SELECT') return node._value;
                const hit = node.children.find(o => o.value === node._value);
                return hit ? hit.value : (node.children[0] ? node.children[0].value : '');
            },
            set value(v) { node._value = String(v); },
            addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
            fire(type, extra = {}) {
                const e = { type, target: extra.target || node, key: extra.key, preventDefault() {} };
                for (const fn of listeners[type] || []) fn(e);
            },
            setAttribute(k, v) { node.attrs[k] = String(v); },
            replaceChildren(...kids) { node.children = kids; node._text = ''; node.rebuilt++; },
            appendChild(kid) { node.children.push(kid); return kid; },
            append(...kids) { node.children.push(...kids); },
            scrollIntoView() {}, focus() {},
            closest() { return node; },
        };
        return node;
    };
    const ids = [...source.matchAll(/\$\('([A-Za-z0-9_]+)'\)/g)].map(m => m[1])
        .concat(['plinthShape', 'plinthStyle', 'plinthPlace', 'plinthSlotSwatch', 'plinthTextSlotSwatch']);
    for (const id of new Set(ids)) {
        const tag = /^btn/.test(id) ? 'button' : /^plinth(Text)?Slot$/.test(id) ? 'select' : 'div';
        nodes.set(id, make(tag, id));
    }
    nodes.get('plinthMargin').value = '5';
    nodes.get('plinthHeight').value = '5';
    nodes.get('plinthSink').value = '0.5';
    nodes.get('plinthTextSize').value = '6';
    nodes.get('selUnit').value = 'mm';
    nodes.get('stateBadge').textContent = '';
    const seg = { plinthShape: ['shape', logic.SHAPES], plinthStyle: ['style', logic.STYLES], plinthPlace: ['place', logic.PLACES] };
    const buttons = {};
    for (const [box, [attr, list]] of Object.entries(seg)) {
        buttons[box] = list.map(v => { const b = make('button', ''); b.dataset[attr] = v; return b; });
    }
    const listeners = {};
    const document = {
        getElementById: id => nodes.get(id) || null,
        createElement: tag => make(tag, ''),
        createTextNode: text => ({ textContent: String(text), children: [] }),
        body: make('body', ''),
        querySelectorAll(sel) {
            return sel.split(',').map(s => s.trim()).flatMap(s => {
                const m = s.match(/^#(\w+) button/);
                return m && buttons[m[1]] ? buttons[m[1]] : [];
            });
        },
        querySelector(sel) {
            const m = sel.match(/^#(\w+) button\[data-(\w+)="(\w+)"\]/);
            return m ? buttons[m[1]].find(b => b.dataset[m[2]] === m[3]) || null : null;
        },
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        fire(type, detail) { for (const fn of listeners[type] || []) fn({ detail }); },
    };
    return { nodes, buttons, document };
}

function driveCard({ palette = [], answer } = {}) {
    const page = fakePage();
    const sent = [];
    const state = { hasModel: false, palette, printer: { technology: 'fdm', id: PRINTER_ID }, statuses: [] };
    const store = new Map();
    const window = {
        t: i18n.t, meshwrightI18n: i18n,
        pywebview: { api: { add_plinth: async (...args) => { sent.push(args); return answer(args, sent.length); } } },
        meshwright: {
            get hasModel() { return state.hasModel; },
            setStatus: (text, kind) => state.statuses.push([text, kind]),
            showModel(res) {
                page.nodes.get('stateBadge').textContent = `state #${res.state_id}`;
                window.meshwrightPlinth.refresh(res);
                return true;
            },
        },
        meshwrightTabs: { active: 't1' },
        meshwrightColour: { palette: () => state.palette.map(e => ({ ...e })) },
        meshwrightPrinter: { current: () => state.printer },
    };
    const ctx = vm.createContext({
        window, document: page.document, console, setTimeout, clearTimeout,
        localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) },
    });
    vm.runInContext(source, ctx);
    page.document.fire('DOMContentLoaded');
    const $ = id => page.nodes.get(id);
    const open = (operation, id) => {
        state.hasModel = true;
        $('stateBadge').textContent = `state #${id}`;
        window.meshwrightPlinth.refresh({ success: true, operation, state_id: id, colours: null });
    };
    return { page, $, sent, state, window, open, store };
}

const settle = () => new Promise(r => setImmediate(r));

test('the card: nothing to do until a model is open, and it says so', () => {
    const { $ } = driveCard({ answer: () => ({ success: true }) });
    assert.equal($('btnPlinth').disabled, true);
    assert.equal($('plinthText').disabled, true);
    assert.equal($('plinthState').textContent, 'Open a model to stand it on a plinth.');
    assert.equal($('plinthState').classList.contains('hidden'), false);
});

test('the card: Add sends the boxes; the plinth step turns it into Update with replace; another step turns it back', async () => {
    const answer = (args, n) => ({ success: true, operation: 'add_plinth', state_id: 1 + n,
        plinth: { ...ROUND, text: args[4], style: args[6] } });
    const { $, page, sent, open, state } = driveCard({ answer });
    open('load', 1);
    assert.equal($('btnPlinth').disabled, false);
    assert.equal($('btnPlinth').textContent, 'Add plinth');
    assert.equal($('plinthTextMore').classList.contains('hidden'), true, 'no letter settings without a name');
    assert.equal($('plinthFilaments').classList.contains('hidden'), true, 'no filaments, no choices');

    // A name, engraved, on a rectangle.
    $('plinthText').value = 'Hero';
    $('plinthText').fire('input');
    assert.equal($('plinthTextMore').classList.contains('hidden'), false);
    $('plinthStyle').fire('click', { target: page.buttons.plinthStyle[1] });
    $('plinthShape').fire('click', { target: page.buttons.plinthShape[1] });
    assert.equal(page.buttons.plinthShape[1].attrs['aria-checked'], 'true');
    $('btnPlinth').fire('click');
    assert.equal($('btnPlinth').textContent, 'Adding the plinth…');
    assert.equal($('btnPlinth').disabled, true, 'not twice at once');
    await settle();
    same(sent[0], ['rectangle', 5, 5, 0.5, 'Hero', 6, 'engraved', 0, 0, 'mm', false, PRINTER_ID, 'top']);
    assert.equal($('btnPlinth').textContent, 'Update plinth');
    assert.match($('plinthResult').textContent, /^On a round plinth 37 mm across.*with “Hero” engraved in front\. Undo takes it off\./);
    assert.equal($('plinthResult').classList.contains('hidden'), false);
    assert.match($('plinthState').textContent, /Update plinth/);

    // Another size: the plinth is swapped, not stacked.
    $('plinthMargin').value = '9';
    $('plinthMargin').fire('change');
    $('btnPlinth').fire('click');
    assert.equal($('btnPlinth').textContent, 'Changing the plinth…');
    await settle();
    same(sent[1], ['rectangle', 9, 5, 0.5, 'Hero', 6, 'engraved', 0, 0, 'mm', true, PRINTER_ID, 'top']);
    assert.match($('plinthResult').textContent, /^Now on a round plinth/);
    assert.deepEqual(state.statuses.at(-1), ['Plinth changed', 'ok']);

    // Any other step since (a paint stroke, a turn): Add again, and the result line goes.
    $('stateBadge').textContent = 'state #4';
    open('paint', 4);
    assert.equal($('btnPlinth').textContent, 'Add plinth');
    assert.equal($('plinthResult').classList.contains('hidden'), true);
    // Undo back onto the plinth: Update again.
    open('add_plinth', 3);
    assert.equal($('btnPlinth').textContent, 'Update plinth');
});

test('the card: a step the card was not told about is not taken for a plinth', async () => {
    const { $, open } = driveCard({ answer: () => ({ success: true }) });
    open('add_plinth', 2);
    assert.equal($('btnPlinth').textContent, 'Update plinth');
    // The badge moves with no model result (a filament added in Colour printing).
    $('stateBadge').textContent = 'state #3';
    $('plinthFold').fire('toggle');
    assert.equal($('btnPlinth').textContent, 'Add plinth');
});

test('the card: a refusal is said in the card, with the way to put it right', async () => {
    const { $, sent, open } = driveCard({ answer: () => ({ success: false,
        error: 'The model has holes. Run Repair first, then try again. Nothing was changed.' }) });
    open('load', 1);
    $('btnPlinth').fire('click');
    await settle();
    assert.equal(sent.length, 1);
    assert.equal($('plinthError').classList.contains('hidden'), false);
    assert.match($('plinthError').textContent, /Run Repair first/);
    assert.match($('plinthError').textContent, /Go to Repair/);
    assert.equal($('btnPlinth').textContent, 'Add plinth');
    assert.equal($('btnPlinth').disabled, false, 'ready to try again');
});

test('the card: a box out of range is said before anything is sent', async () => {
    const { $, sent, open } = driveCard({ answer: () => ({ success: true }) });
    open('load', 1);
    $('plinthText').value = 'Hi';
    $('plinthText').fire('input');
    $('plinthTextSize').value = '3';
    $('btnPlinth').fire('click');
    await settle();
    assert.equal(sent.length, 0);
    assert.match($('plinthError').textContent, /from 5 to 40 mm tall/);
});

test('the card: filaments appear with the palette, and are not rebuilt under the pointer', async () => {
    const answer = () => ({ success: true, operation: 'add_plinth', state_id: 2, plinth: ROUND });
    const { $, sent, open, state } = driveCard({ palette: PALETTE, answer });
    open('load', 1);
    assert.equal($('plinthFilaments').classList.contains('hidden'), false);
    assert.equal($('plinthSlot').children.length, 3);
    assert.equal($('plinthTextSlotRow').classList.contains('hidden'), true, 'no name, no name filament');
    const built = $('plinthSlot').rebuilt;
    $('plinthSlot').value = '2';
    $('plinthSlot').fire('change');
    $('plinthText').value = 'Hero';
    $('plinthText').fire('input');
    $('plinthText').fire('input');
    assert.equal($('plinthSlot').rebuilt, built, 'the same palette is not drawn again');
    assert.equal($('plinthSlot').value, '2', 'the choice stays');
    assert.equal($('plinthTextSlotRow').classList.contains('hidden'), false);
    assert.equal($('plinthSlotSwatch').style.background, '#f0f0f0');
    assert.equal($('plinthTextSlotSwatch').style.background, '#f0f0f0', 'same as the plinth');
    $('plinthTextSlot').value = '1';
    $('plinthTextSlot').fire('change');
    $('btnPlinth').fire('click');
    await settle();
    same(sent[0].slice(7, 9), [2, 1]);

    // A filament taken away in Colour printing: the list follows, the choice falls back.
    state.palette = PALETTE.slice(0, 1);
    open('remove_filament', 3);
    assert.equal($('plinthSlot').children.length, 2);
    assert.equal($('plinthSlot').value, '0');
    // None at all: the choices go.
    state.palette = [];
    open('clear_paint', 4);
    assert.equal($('plinthFilaments').classList.contains('hidden'), true);
});

test('the card: a warning is shown after the result, and on the status line in the warning tone', async () => {
    const warning = 'Part of the model hangs just above the plinth. Sink it deeper so it rests on it.';
    const answer = () => ({ success: true, operation: 'add_plinth', state_id: 2, plinth: { ...ROUND, warning } });
    const { $, open, state, sent } = driveCard({ answer });
    open('load', 1);
    $('plinthSink').value = '1.5';
    $('btnPlinth').fire('click');
    await settle();
    assert.equal(sent[0][3], 1.5);
    const box = $('plinthResult');
    assert.equal(box.children.length, 3, 'the result, the sink line, then the warning');
    const note = box.children[2];
    assert.match(note.className, /print-doubt/);
    assert.equal(note.textContent, `Check this. ${warning}`);
    same(state.statuses.at(-1), [warning, 'rejected']);
});

test('the card: a model closed clears what was said and the plinth it knew of', async () => {
    const answer = () => ({ success: true, operation: 'add_plinth', state_id: 2, plinth: ROUND });
    const { $, open, state, window } = driveCard({ answer });
    open('load', 1);
    $('btnPlinth').fire('click');
    await settle();
    assert.equal($('plinthResult').classList.contains('hidden'), false);
    state.hasModel = false;
    window.meshwrightPlinth.refresh(null);
    assert.equal($('plinthResult').classList.contains('hidden'), true);
    assert.equal($('btnPlinth').disabled, true);
    assert.equal($('btnPlinth').textContent, 'Add plinth');
});

test('the card: the sizes chosen are remembered, the name is not', async () => {
    const { $, store, open } = driveCard({ answer: () => ({ success: true }) });
    open('load', 1);
    $('plinthHeight').value = '12.34';
    $('plinthHeight').fire('change');
    assert.equal($('plinthHeight').value, '12.3', 'written back tidily');
    $('plinthText').value = 'Hero';
    $('plinthText').fire('input');
    const saved = JSON.parse(store.get('meshwright.plinth'));
    assert.equal(saved.height, 12.3);
    assert.equal('text' in saved, false);
});

test('the card: a name is about one model, so another file or another tab starts it afresh', () => {
    const { $, open, window } = driveCard({ answer: () => ({ success: true }) });
    open('load', 1);
    $('plinthText').value = 'Hero';
    $('plinthText').fire('input');
    open('rotate', 2);                                   // an edit of the same model: kept
    assert.equal($('plinthText').value, 'Hero');
    open('load', 1);                                     // another file in this tab
    assert.equal($('plinthText').value, '');
    $('plinthText').value = 'Hero';
    window.meshwrightTabs.active = 't2';                 // another tab
    open('rotate', 5);
    assert.equal($('plinthText').value, '');
});

test('the card: Front side is sent, said in the hint, remembered, and Update swaps it back to the top', async () => {
    const answer = (args, n) => ({ success: true, operation: 'add_plinth', state_id: 1 + n,
        plinth: { ...ROUND, text: args[4], style: args[6], name_on: args[12] } });
    const { $, page, sent, open, store } = driveCard({ answer });
    open('load', 1);
    $('plinthText').value = 'Hero';
    $('plinthText').fire('input');
    $('plinthPlace').fire('click', { target: page.buttons.plinthPlace[1] });
    assert.equal(page.buttons.plinthPlace[1].attrs['aria-checked'], 'true');
    assert.match($('plinthTextHint').textContent, /^Set on the front side of the plinth, which needs to be about 9\.5 mm tall for these letters \(it is 5 mm now\)\./);
    $('plinthHeight').value = '10';
    $('plinthHeight').fire('input');
    assert.doesNotMatch($('plinthTextHint').textContent, /now/, 'followed as the height is typed');
    assert.equal(JSON.parse(store.get('meshwright.plinth')).place, 'side');
    $('btnPlinth').fire('click');
    await settle();
    assert.equal(sent[0][12], 'side');
    assert.match($('plinthResult').textContent, /with “Hero” raised on its front side\./);
    $('plinthPlace').fire('click', { target: page.buttons.plinthPlace[0] });
    $('btnPlinth').fire('click');
    await settle();
    same([sent[1][10], sent[1][12]], [true, 'top'], 'swapped in place, back on the top');
    assert.match($('plinthResult').textContent, /with “Hero” raised in front\./);
});
