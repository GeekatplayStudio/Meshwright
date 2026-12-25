/*
 * The Smooth card (ui/js/smooth.js): what its settings send to the engine, and the line
 * under the button that says how far the surface moved. The figures are the engine's
 * (engine/mesh_smooth.py); the card must say them, never invent them.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const root = path.join(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'ui/js/smooth.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {} }, console });
vm.runInContext(source, context);
const logic = context.window.meshwrightSmooth.logic;

test('the slider is a strength from 0.01 to 1, half when it says nothing', () => {
    assert.equal(logic.strength('50'), 0.5);
    assert.equal(logic.strength(1), 0.01);
    assert.equal(logic.strength(100), 1);
    assert.equal(logic.strength(250), 1);
    assert.equal(logic.strength(0), 0.01);
    assert.equal(logic.strength(''), 0.5);
    assert.equal(logic.strength('lots'), 0.5);
    assert.deepEqual([...logic.request('80', 1, 0)], [0.8, true, false]);
});

test('lengths read cleanly, small ones with enough figures to see', () => {
    assert.equal(logic.mm(0.21462), '0.215');
    assert.equal(logic.mm(0.004), '0.004');
    assert.equal(logic.mm(0.00042), '0.0004');
    assert.equal(logic.mm(1.5), '1.5');
    assert.equal(logic.mm(12.34), '12.3');
    assert.equal(logic.mm(undefined), '?');
});

test('the line says how far the surface moved, and the volume for a closed model', () => {
    const closed = { max_mm: 0.21462, mean_mm: 0.04433, relative_pct: 1.0731, volume_change_pct: -0.0001 };
    assert.equal(logic.line(closed),
        'The surface moved up to 0.215 mm (1.07% of its size), 0.044 mm on average · volume changed by 0.0001%');
    const open = { max_mm: 0.3, mean_mm: 0.05, relative_pct: 1.5, volume_change_pct: null };
    assert.equal(logic.line(open), 'The surface moved up to 0.3 mm (1.5% of its size), 0.05 mm on average');
    assert.equal(logic.line(null), '');
});

test('the card is in the page, in both languages, with every id the script uses', () => {
    const html = fs.readFileSync(path.join(root, 'ui/index.html'), 'utf8');
    for (const id of ['cardSmooth', 'sliderSmooth', 'smoothVal', 'chkSmoothSharp', 'chkSmoothBorders', 'btnSmooth', 'smoothResult']) {
        assert.ok(html.includes(`id="${id}"`), id);
    }
    assert.ok(html.indexOf('src="js/smooth.js"') > html.indexOf('src="js/app.js"'));
    for (const lang of ['en', 'ru']) {
        const words = JSON.parse(fs.readFileSync(path.join(root, `ui/locales/${lang}.json`), 'utf8'));
        for (const key of ['card.smooth.title', 'smooth.go', 'app.smooth.line', 'app.smooth.volume', 'app.smooth.status']) {
            assert.ok(words[key], `${lang}: ${key}`);
        }
    }
    assert.match(fs.readFileSync(path.join(root, 'app.py'), 'utf8'), /def smooth_surface\(/);
});

test('a painted area is sent as its faces, and only while it fits the model it was painted on', () => {
    assert.equal(logic.faces(null), null);
    assert.equal(logic.faces({ faces: [], states: [] }), null);
    assert.deepEqual([...logic.faces({ faces: [3, 4, 9], states: ['t1:2'] })], [3, 4, 9]);
    assert.equal(logic.areaLine(null), 'No area painted: Smooth evens out the whole model.');
    assert.equal(logic.areaLine({ faces: [7] }), 'Painted area: 1 face. Smooth changes only this area.');
    assert.equal(logic.areaLine({ faces: Array.from({ length: 1250 }, (_, i) => i) }),
        'Painted area: 1,250 faces. Smooth changes only this area.');
    // A tab's states are numbered on their own: state 2 of another model is not this one's.
    assert.equal(logic.key({ tab_id: 't1', state_id: 2 }), 't1:2');
    assert.equal(logic.key({ state_id: 0 }), ':0');
    assert.equal(logic.key(null), null);
    const area = { faces: [1], states: ['t1:2', 't1:3'] };
    assert.ok(logic.fits(area, 't1:3'));
    assert.ok(!logic.fits(area, 't2:3') && !logic.fits(area, 't1:4') && !logic.fits(area, null));
    assert.equal(logic.brushSize('4'), 4);
    assert.equal(logic.brushSize(40), 15);
    assert.equal(logic.brushSize(null), 2);
});

/* The card on a page of stand-ins: the viewer's brush, the engine's two calls, the app. */
function card() {
    const elements = new Map();
    const element = id => {
        if (!elements.has(id)) {
            elements.set(id, { id, textContent: '', disabled: false, checked: ['chkSmoothSharp', 'chkSmoothBorders'].includes(id),
                value: { sliderSmooth: '50', smoothBrushSize: '2' }[id] || '', attributes: {}, handlers: {}, open: true,
                setAttribute(name, value) { this.attributes[name] = value; },
                addEventListener(type, fn) { this.handlers[type] = fn; } });
        }
        return elements.get(id);
    };
    const calls = [];
    let state = 2;
    const viewer = {
        brush: null, shown: null,
        setBrush(b) { this.brush = b ? { ...(this.brush || {}), ...b } : null; },
        showArea(shape, onHidden) { this.shown = { shape, onHidden }; return true; },
        hideParts() { const was = this.shown; this.shown = null; if (was && was.onHidden) was.onHidden(); },
        modelSize: () => 20, clearBrushTrail() {},
    };
    const listeners = {};
    const window = { t: i18n.t, meshwrightI18n: i18n, viewer };
    window.pywebview = { api: {
        async smooth_area(points, radius, faces, erase) {
            calls.push(['smooth_area', points, radius, faces, erase]);
            const all = new Set(faces || []);
            if (points) for (const f of [10, 11, 12]) { if (erase) all.delete(f); else all.add(f); }
            const list = [...all].sort((a, b) => a - b);
            return { success: true, tab_id: 't1', state_id: state, faces: list, count: list.length,
                shape: list.length ? { vertices: 'AAAA', faces: 'AAAA', count: list.length } : null };
        },
        async smooth_surface(strength, sharp, borders, force, faces) {
            calls.push(['smooth_surface', strength, sharp, borders, force, faces]);
            state += 1;
            return { success: true, tab_id: 't1', state_id: state, info: { max_mm: 0.2, mean_mm: 0.05, relative_pct: 1 } };
        },
    } };
    const said = [];
    window.meshwright = { hasModel: true, setStatus(text) { said.push(text); }, showModel(res) { window.meshwrightSmooth.refresh(res); return true; } };
    const document = { getElementById: element, addEventListener(type, fn) { listeners[type] = fn; } };
    const page = vm.createContext({ window, document, console, setTimeout, localStorage: { getItem: () => null, setItem() {} } });
    vm.runInContext(source, page);
    listeners.DOMContentLoaded();
    window.meshwrightSmooth.refresh({ tab_id: 't1', state_id: 2 });
    const settle = () => new Promise(resolve => setTimeout(resolve, 0));
    return { element, calls, viewer, listeners, window, settle, said };
}

test('painting with the brush makes the area, Smooth sends it, and the area stays with the faces', async () => {
    const { element, calls, viewer, window, settle } = card();
    assert.equal(element('btnSmooth').textContent, 'Smooth surface');
    element('btnSmoothPaint').handlers.click();
    assert.ok(viewer.brush && viewer.brush.mode === 'paint' && viewer.brush.radius > 0);
    assert.equal(element('btnSmoothPaint').attributes['aria-pressed'], 'true');
    await viewer.brush.onStroke([[0, 0, 10]]);
    assert.deepEqual(calls[0][1], [[0, 0, 10]]);
    assert.ok(viewer.shown, 'the painted area is drawn on the model');
    assert.equal(element('smoothArea').textContent, 'Painted area: 3 faces. Smooth changes only this area.');
    assert.equal(element('btnSmooth').textContent, 'Smooth the painted area');
    element('btnSmooth').handlers.click();
    await settle(); await settle(); await settle();
    const sent = calls.find(c => c[0] === 'smooth_surface');
    assert.deepEqual([...sent[5]], [10, 11, 12]);
    // Smoothing kept the faces: the area is still there, drawn again where the faces are now.
    assert.equal(element('smoothArea').textContent, 'Painted area: 3 faces. Smooth changes only this area.');
    assert.ok(calls.some(c => c[0] === 'smooth_area' && c[1] === null), 'the outline is fetched again');
    assert.ok(viewer.shown);
    // Undo goes back to the state it was painted on: still the same area.
    window.meshwrightSmooth.refresh({ tab_id: 't1', state_id: 2 });
    assert.equal(element('smoothArea').textContent, 'Painted area: 3 faces. Smooth changes only this area.');
    // Any other change of the model, or another model, clears it: its faces may be other faces.
    window.meshwrightSmooth.refresh({ tab_id: 't2', state_id: 3 });
    assert.equal(element('smoothArea').textContent, 'No area painted: Smooth evens out the whole model.');
    assert.equal(viewer.shown, null);
    assert.equal(element('btnSmooth').textContent, 'Smooth surface');
});

test('an area that cannot be drawn again is said, not left invisible', async () => {
    const { element, viewer, window, settle, said } = card();
    element('btnSmoothPaint').handlers.click();
    await viewer.brush.onStroke([[0, 0, 10]]);
    element('btnSmooth').handlers.click();
    await settle(); await settle(); await settle();
    for (const answer of [async () => ({ success: false, error: 'No memory' }), async () => { throw new Error('No memory'); }]) {
        window.pywebview.api.smooth_area = answer;
        window.meshwrightSmooth.refresh({ tab_id: 't1', state_id: 2 });          // Undo: the outline is fetched again
        await settle(); await settle();
        assert.equal(viewer.shown, null);
        assert.match(said.at(-1), /No memory/);
        said.length = 0;
        window.pywebview.api.smooth_area = async () => ({ success: true, stale: true });
        window.meshwrightSmooth.refresh({ tab_id: 't1', state_id: 3 });
        await settle(); await settle();
    }
    assert.equal(element('smoothArea').textContent, 'Painted area: 3 faces. Smooth changes only this area.');
});

test('rubbing out, clearing, and the whole model when nothing is painted', async () => {
    const { element, calls, viewer, listeners, settle } = card();
    element('btnSmooth').handlers.click();
    await settle();
    assert.equal(calls.find(c => c[0] === 'smooth_surface')[5], null);
    element('btnSmoothPaint').handlers.click();
    await viewer.brush.onStroke([[0, 0, 10]]);
    element('chkSmoothErase').checked = true;
    await viewer.brush.onStroke([[0, 0, 10]]);
    assert.equal(calls.at(-1)[4], true);
    assert.equal(element('smoothArea').textContent, 'No area painted: Smooth evens out the whole model.');
    element('chkSmoothErase').checked = false;
    await viewer.brush.onStroke([[0, 0, 10]]);
    element('btnSmoothClear').handlers.click();
    assert.equal(viewer.shown, null);
    assert.equal(element('smoothArea').textContent, 'No area painted: Smooth evens out the whole model.');
    // Esc puts the brush away, as the other brushes do.
    listeners.keydown({ key: 'Escape' });
    assert.equal(viewer.brush, null);
    assert.equal(element('btnSmoothPaint').textContent, 'Paint an area');
});

test('the area controls are in the page and in both languages', () => {
    const html = fs.readFileSync(path.join(root, 'ui/index.html'), 'utf8');
    for (const id of ['btnSmoothPaint', 'smoothBrushSize', 'smoothBrushSizeValue', 'chkSmoothErase', 'smoothArea', 'btnSmoothClear']) {
        assert.ok(html.includes(`id="${id}"`), id);
    }
    for (const lang of ['en', 'ru']) {
        const words = JSON.parse(fs.readFileSync(path.join(root, `ui/locales/${lang}.json`), 'utf8'));
        for (const key of ['smooth.area_hint', 'smooth.area_paint', 'smooth.area_stop', 'smooth.area_count', 'smooth.go_area',
            'app.smooth.painting', 'app.smooth.area_gone', 'app.smooth.area_hidden', 'engine.mesh_smooth.area_small', 'engine.service.smooth.no_faces']) {
            assert.ok(words[key], `${lang}: ${key}`);
        }
    }
    // The viewer draws the area, and the other two brushes put this one away when they start.
    assert.match(fs.readFileSync(path.join(root, 'ui/js/viewer.js'), 'utf8'), /\n {4}showArea\(shape, onHidden\) \{/);
    for (const file of ['colour.js', 'fur.js']) {
        assert.match(fs.readFileSync(path.join(root, 'ui/js', file), 'utf8'), /meshwrightSmooth\??\.stopBrush/, file);
    }
    assert.match(fs.readFileSync(path.join(root, 'app.py'), 'utf8'), /def smooth_area\(/);
});
