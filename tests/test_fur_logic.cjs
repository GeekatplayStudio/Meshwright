const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

function editor() {
    const read = name => fs.readFileSync(path.join(__dirname, '..', 'ui', name), 'utf8');
    const elements = {};
    for (const [, tag, id] of read('index.html').matchAll(/<([^>]*?id="(fur\w+|selUnit|printerUnit)"[^>]*)>/g)) {
        elements[id] = {
            type: tag.includes('type="number"') ? 'number' : 'text',
            value: id === 'selUnit' ? 'mm' : '', classList: { toggle() {} },
            replaceChildren(...options) { this.options = options; },
            addEventListener(event, fn) { this[event] = fn; }, checkValidity() { return true; },
        };
    }
    const calls = [];
    const api = {
        async fur_preview(areas) {
            calls.push(structuredClone(areas));
            return { success: true, shape: [], areas: [], warnings: [] };
        },
        async apply_fur(areas, scale_unit, id) {
            calls.push({ areas: structuredClone(areas), scale_unit, id });
            return { success: true, state_id: id + 1, fur_recipe: { areas, scale_unit } };
        },
    };
    const viewer = {
        setBrush(b) { this.brush = b; }, clearBrushTrail() {},
        showFur(shapes, hidden) { this.hideParts = hidden; return true; },
    };
    const window = { viewer, pywebview: { api }, meshwright: { hasModel: true, showModel: res => window.meshwrightFur.refresh(res) } };
    const document = {
        getElementById: id => elements[id],
        addEventListener(event, fn) { if (event === 'DOMContentLoaded') this.ready = fn; },
    };
    vm.runInNewContext(read('js/fur.js'), { document, window, structuredClone, Option: class {} });
    document.ready();
    window.meshwrightFur.refresh({ state_id: 7 });
    const change = (id, value) => { elements[id].value = value; elements[id].change(); };
    return { el: elements, change, calls, viewer, fur: window.meshwrightFur, window };
}

test('nozzle adjustment is opt-in, local to one draft and rounds up', async () => {
    const { el, change, calls, fur } = editor();
    el.furAdd.click();
    change('furSide', '+x');
    el.printerUnit.value = '0.61';
    el.printerUnit.input();
    assert.match(el.furSizing.textContent, /tip to 1.3/);
    assert.equal(fur.snapshot().areas[1].tip_mm, .4);
    el.furFit.click();
    assert.equal(el.furFit.disabled, true);
    assert.equal(calls.length, 0);
    await el.furPreview.click();
    assert.equal(calls[0][0].tip_mm, .4);
    assert.equal(calls[0][1].root_mm, 1.3);
    assert.equal(calls[0][1].tip_mm, 1.3);
});

test('brush grid keeps a nozzle gap and resin, hair and fuzzy have no adjustment', () => {
    const { el, change, window } = editor();
    change('furStyle', 'toothbrush');
    change('furDensity', '100');
    el.furFit.click();
    assert.ok(Math.sqrt(100 / el.furDensity.value) >= 1.4);
    assert.equal(el.furRoot.value, 1);
    for (const style of ['hair', 'fuzzy']) {
        change('furStyle', style);
        assert.equal(el.furFit.disabled, true);
    }
    window.meshwrightPrinter = { current: () => ({ technology: 'resin' }) };
    change('furStyle', 'bumps');
    assert.equal(el.furFit.disabled, true);
});

test('spool overrides follow applied solid areas and clear for fuzzy paint', async () => {
    const { el, change, calls, fur } = editor();
    change('furMaterial', 'PETG');
    change('furPrice', '34.25');
    assert.equal(fur.applied(), false);
    await el.furApply.click();
    assert.equal(fur.applied(), true);
    assert.equal(calls[0].areas[0].material, 'PETG');
    assert.equal(calls[0].areas[0].price_per_kg, 34.25);
    change('furStyle', 'fuzzy');
    await el.furPreview.click();
    assert.ok(!('material' in calls[1][0]));
    assert.ok(!('price_per_kg' in calls[1][0]));
});

test('two separate areas survive tab changes and Apply commits the intended state', async () => {
    const { el, change, calls, fur } = editor();
    change('furName', 'Mane');
    el.furAdd.click();
    change('furSide', '+x');
    change('furName', 'Tail');
    change('furStyle', 'bumps');
    const draft = fur.snapshot();
    fur.refresh({ state_id: 8 });
    assert.equal(el.furArea.options.length, 1);
    fur.refresh({ state_id: 7 });
    fur.restore(draft);
    assert.equal(el.furName.value, 'Tail');
    await el.furApply.click();
    assert.equal(calls[0].id, 7);
    assert.deepEqual(calls[0].areas.map(a => a.name), ['Mane', 'Tail']);
    assert.equal(calls[0].areas[1].length_mm, 1);
    el.furRemove.click();
    await el.furPreview.click();
    assert.equal(calls[1].length, 1);
});

test('each stroke keeps its radius and returning to the brush preserves earlier strokes', async () => {
    const { el, change, calls, viewer } = editor();
    change('furSide', 'brush');
    el.furBrush.click();
    viewer.brush.onStroke([[1, 2, 3]]);
    change('furRadius', '7');
    el.furBrush.click();
    viewer.brush.onStroke([[4, 5, 6]]);
    assert.deepEqual(calls[1][0].strokes.map(s => s.radius_mm), [3, 7]);
    el.furUndo.click();
    assert.equal(calls[2][0].strokes.length, 1);
    await el.furApply.click();
    assert.equal(el.furSide.value, 'brush');
    assert.equal(el.furUndo.disabled, false);
});

test('hair uses an upright side and preview mode changes reuse the same placement', async () => {
    const { el, calls, change, viewer } = editor();
    const views = [];
    viewer.showFur = (shapes, hidden, cut) => {
        if (viewer.hideParts) viewer.hideParts();
        viewer.hideParts = hidden;
        views.push(cut);
        return true;
    };
    change('furStyle', 'hair');
    change('furLayer', '0.16');
    change('furFirst', '0.24');
    change('furLine', '0.48');
    await el.furPreview.click();
    change('furView', 'cut');
    change('furView', 'printed');
    assert.deepEqual(views, [false, true, false]);
    assert.equal(calls.length, 1);
    const [area] = calls[0];
    assert.equal(area.side, '+x');
    assert.equal(area.length_mm, 20);
    assert.equal(area.layer_mm, 0.16);
    assert.equal(area.first_layer_mm, 0.24);
    assert.equal(area.line_mm, 0.48);
    assert.ok(!('root_mm' in area));
    change('furStyle', 'porcupine');
    await el.furPreview.click();
    assert.ok(!('line_mm' in calls[1][0]));
});

test('bridge samples preserve brush strokes and spool, and leave other areas alone', async () => {
    const { el, calls, change, viewer, fur } = editor();
    change('furStyle', 'hair');
    change('furSide', 'brush');
    change('furMaterial', 'PETG');
    el.furBrush.click();
    viewer.brush.onStroke([[4, 5, 6]]);
    for (const span of [10, 20, 30]) {
        change('furSample', String(span));
        await el.furPreview.click();
        const [a] = calls.at(-1);
        assert.deepEqual([a.length_mm, a.density, a.line_mm, a.layer_mm, a.first_layer_mm], [span, 25, .4, .2, .2]);
        assert.equal(a.material, 'PETG');
        assert.deepEqual(a.strokes[0].points, [[4, 5, 6]]);
    }
    change('furFirst', '0.24');
    el.furAdd.click();
    change('furStyle', 'hair');
    change('furSample', '10');
    assert.match(el.furNote.textContent, /matching layers/);
    const [first, second] = fur.snapshot().areas;
    assert.equal(first.first_layer_mm, .24);
    assert.equal(second.length_mm, 20);
});

test('fuzzy skin uses face paint and leaves the strand settings out of the recipe', async () => {
    const { calls, change, el } = editor();
    change('furStyle', 'fuzzy');
    await el.furPreview.click();
    const [area] = calls[0];
    assert.equal(area.style, 'fuzzy');
    assert.equal(area.side, '+x');
    for (const key of ['root_mm', 'tip_mm', 'length_mm', 'density', 'line_mm']) assert.ok(!(key in area));
    await el.furApply.click();
    assert.equal(el.furStyle.value, 'fuzzy');
    change('furStyle', 'bumps');
    await el.furPreview.click();
    assert.equal(calls[2][0].length_mm, 1);
});
