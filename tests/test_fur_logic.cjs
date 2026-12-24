const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const i18n = require('../ui/js/i18n.js');   // the words, in English

function editor() {
    const read = name => fs.readFileSync(path.join(__dirname, '..', 'ui', name), 'utf8');
    const elements = {};
    const make = (type = 'text', value = '') => ({
        type, value, classList: { toggle() {}, add() {}, remove() {} }, style: {}, dataset: {}, children: [],
        replaceChildren(...children) { this.children = children; this.options = children; },
        append(...children) { this.children.push(...children); },
        addEventListener(event, fn) { this[event] = fn; }, checkValidity() { return true; },
        setAttribute(name, value) { this[name] = value; }, focus() {},
    });
    for (const [, tag, id] of read('index.html').matchAll(/<([^>]*?id="(fur\w+|selUnit|printerUnit)"[^>]*)>/g)) {
        elements[id] = make(tag.includes('type="number"') ? 'number' : tag.includes('type="range"') ? 'range' : 'text',
            id === 'selUnit' ? 'mm' : '');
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
        setBrush(b) { this.brush = b; }, clearBrushTrail() {}, modelSize() { return 100; },
        showFur(shapes, hidden) { this.hideParts = hidden; return true; },
    };
    const window = { t: i18n.t, meshwrightI18n: i18n, viewer, pywebview: { api }, meshwright: { hasModel: true, showModel: res => window.meshwrightFur.refresh(res), setStatus() {} },
        meshwrightColour: { palette: () => [{ slot: 1, name: 'White' }, { slot: 2, name: 'Black' }], stopBrush() {} } };
    const document = {
        getElementById: id => elements[id],
        createElement: () => make(), createTextNode: text => ({ textContent: text }),
        listeners: {},
        addEventListener(event, fn) {
            if (event === 'DOMContentLoaded') this.ready = fn;
            else (this.listeners[event] ||= []).push(fn);
        },
    };
    vm.runInNewContext(read('js/fur.js'), { document, window, structuredClone,
        Option: class { constructor(text, value) { this.textContent = text; this.value = value; } } });
    document.ready();
    window.meshwrightFur.refresh({ state_id: 7 });
    const change = (id, value) => { elements[id].value = value; elements[id].change(); };
    // A click on the chip of area `i`, as the browser would deliver it.
    const pick = i => elements.furAreas.click({ target: { closest: () => elements.furAreas.children[i] } });
    const key = k => document.listeners.keydown.forEach(fn => fn({ key: k, target: null, preventDefault() {} }));
    return { el: elements, change, pick, key, calls, viewer, fur: window.meshwrightFur, window };
}

test('placement and length sliders reach the engine as numbers, and each style starts as it prints', async () => {
    const { el, change, calls, fur } = editor();
    assert.deepEqual([fur.snapshot().areas[0].spread, fur.snapshot().areas[0].vary], [0.3, 0.3]);
    change('furSpread', '0.25');
    el.furSpread.input();
    assert.equal(el.furSpreadText.textContent, '25% random');
    change('furVary', '0.4');
    assert.equal(el.furVaryText.textContent, 'up to 40% shorter');
    await el.furPreview.click();
    assert.deepEqual([calls[0][0].spread, calls[0][0].vary], [0.25, 0.4]);
    change('furStyle', 'toothbrush');
    assert.equal(fur.snapshot().areas[0].spread, 0);              // bristles start on an even grid
    assert.equal(el.furSpreadText.textContent, 'even');
    change('furStyle', 'hair');
    change('furSide', '+x');
    await el.furPreview.click();
    assert.ok(!('spread' in calls.at(-1)[0]) && !('vary' in calls.at(-1)[0]));   // hair lies in rows
});

test('the density slider runs from few to many in even steps of ten, and shows again when let go', async () => {
    const { el, change, calls } = editor();
    assert.equal(Number(el.furDensitySlide.value), 84);          // 40 per cm² sits at 84 of 119
    change('furDensitySlide', '20');
    assert.equal(calls.length, 0);                               // nothing shown yet, so nothing redrawn
    await el.furPreview.click();
    assert.equal(calls[0][0].density, 1);
    change('furDensitySlide', '100');
    await new Promise(resolve => setTimeout(resolve));
    assert.equal(calls.at(-1)[0].density, 100);                  // the fur was shown: shown again
    el.furDensitySlide.value = '0';
    el.furDensitySlide.input();
    assert.equal(el.furDensity.value, 0.32);
});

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
    assert.equal(el.furAreas.children.length, 1);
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
    const settled = () => new Promise(resolve => setTimeout(resolve));   // previews run one at a time
    viewer.brush.onStroke([[1, 2, 3]]);
    await settled();
    el.furBrushSize.value = '7';                                    // 7 % of a model 100 mm across
    el.furBrushSize.input();
    assert.equal(viewer.brush.radius, 7);                           // the ring follows the slider at once
    el.furBrush.click();
    el.furBrush.click();
    viewer.brush.onStroke([[4, 5, 6]]);
    await settled();
    assert.deepEqual(calls[1][0].strokes.map(s => s.radius_mm), [2, 7]);
    el.furUndo.click();
    await settled();
    assert.equal(calls[2][0].strokes.length, 1);
    await el.furApply.click();
    assert.equal(el.furSide.value, 'brush');
    assert.equal(el.furUndo.disabled, false);
});

test('hair on an upright side keeps it, and preview mode changes reuse the same placement', async () => {
    const { el, calls, change, viewer } = editor();
    const views = [];
    viewer.showFur = (shapes, hidden, cut) => {
        if (viewer.hideParts) viewer.hideParts();
        viewer.hideParts = hidden;
        views.push(cut);
        return true;
    };
    change('furStyle', 'hair');
    change('furSide', '+x');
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
        assert.deepEqual([a.length_mm, a.density, a.line_mm, a.layer_mm, a.first_layer_mm], [span, 150, .4, .2, .2]);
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

test('an apply that finishes after the card was closed is still shown', async () => {
    const { el, fur, window } = editor();
    let release;
    window.pywebview.api.apply_fur = async (areas, scale_unit, id) => {
        await new Promise(resolve => { release = resolve; });
        return { success: true, state_id: id + 1, fur_recipe: { areas, scale_unit } };
    };
    const applying = el.furApply.click();
    el.furFold.open = false;
    el.furFold.toggle();
    release();
    await applying;
    assert.equal(fur.applied(), true);
    let sent;
    window.pywebview.api.apply_fur = async (areas, scale_unit, id) => { sent = id; return { success: false, error: 'x' }; };
    await el.furApply.click();
    assert.equal(sent, 8);
});

test('quick strokes are previewed one at a time and the last draft is the one drawn', async () => {
    const { el, change, viewer, window } = editor();
    let running = 0, most = 0;
    const sent = [];
    window.pywebview.api.fur_preview = async areas => {
        sent.push(areas[0].strokes.length);
        most = Math.max(most, ++running);
        await new Promise(resolve => setTimeout(resolve, 5));
        running--;
        return { success: true, shape: [], areas: [], warnings: [] };
    };
    change('furSide', 'brush');
    el.furBrush.click();
    for (let i = 0; i < 6; i++) viewer.brush.onStroke([[i, 0, 0]]);
    await new Promise(resolve => setTimeout(resolve, 40));
    assert.equal(most, 1);
    assert.deepEqual(sent, [1, 6]);
});

test('a recipe applied outside the window reads as the engine prints it', async () => {
    const { el, change, calls, fur } = editor();
    fur.refresh({ state_id: 9, fur_recipe: { scale_unit: 'mm', areas: [
        { side: '+z', style: 'bumps' },
        { part: 1, style: 'hair', strokes: [{ points: [[0, 0, 0]], radius_mm: 3 }] }] } });
    assert.deepEqual([el.furLength.value, el.furRoot.value, el.furTip.value], [1, 1.6, 0.6]);
    const [bumps, hair] = fur.snapshot().areas;
    assert.deepEqual([bumps.name, hair.name, hair.length_mm, hair.density], ['Fur 1', 'Fur 2', 20, 150]);
    // Left out, the engine leans nothing and mixes no lengths: so it reads here, not as a new area would.
    assert.deepEqual([bumps.lift, bumps.vary, bumps.spread, bumps.density], [0, 0, 1, 40]);
    el.furAdd.click();
    change('furSide', '+x');
    await el.furPreview.click();
    assert.ok(calls.at(-1).every(a => Number.isInteger(a.order)));
});

test('the density slider walks all the way down with the arrow keys and says what it means', () => {
    const { el } = editor();
    const slide = el.furDensitySlide;
    for (let v = Number(slide.value); v > 0; v = Number(slide.value)) {
        slide.value = String(v - 1);                               // one press of the Left arrow
        slide.input();
        slide.change();
        assert.equal(Number(slide.value), v - 1, 'the slider stayed where the arrow put it');
    }
    assert.equal(el.furDensity.value, 0.32);
    assert.equal(slide['aria-valuetext'], '0.32 strands per cm\u00b2');
    el.furDensity.value = '-5';
    el.furDensity.change();
    assert.equal(Number(slide.value), 0);                          // not NaN
});

test('an area an assistant chose by part keeps working here, until a side is chosen', async () => {
    const { el, change, calls, fur } = editor();
    fur.refresh({ state_id: 8, fur_recipe: { scale_unit: 'mm', areas: [{ style: 'bumps', part: 1 }] } });
    assert.equal(el.furSide.value, '');                            // "Chosen by an assistant"
    await el.furApply.click();
    assert.equal(calls[0].areas[0].part, 1);
    assert.ok(!('side' in calls[0].areas[0]));
    change('furSide', '+z');
    await el.furApply.click();
    assert.equal(calls[1].areas[0].side, '+z');
    assert.ok(!('part' in calls[1].areas[0]));                     // Top means the top, not the top of part 1
});

test('a draft outlives an edit that leaves the model in place, but not a turn', () => {
    const { change, fur } = editor();
    fur.refresh({ state_id: 10, place: 10 });
    change('furLength', '9');
    fur.refresh({ state_id: 11, place: 10 });                      // Repair: same place, no fur applied
    assert.equal(fur.snapshot().areas[0].length_mm, 9);
    fur.refresh({ state_id: 12, place: 12 });                      // turned
    assert.equal(fur.snapshot().areas[0].length_mm, 6);
});

test('apply keeps the area being edited selected', async () => {
    const { el, fur, pick } = editor();
    el.furAdd.click();
    el.furAdd.click();
    pick(2);
    for (const area of fur.snapshot().areas) area.side = '+x';
    fur.restore({ ...fur.snapshot(), areas: fur.snapshot().areas.map(a => ({ ...a, side: '+x' })), selected: 2 });
    await el.furApply.click();
    assert.equal(fur.snapshot().selected, 2);
});

test('a double click on Preview places the strands once', async () => {
    const { el, calls } = editor();
    el.furPreview.click();
    await el.furPreview.click();
    await new Promise(resolve => setTimeout(resolve));
    assert.equal(calls.length, 1);
});

test('[ and ] resize the brush ring while painting, as the colour brush does, and only then', () => {
    const { el, key, viewer } = editor();
    key(']');
    assert.equal(el.furBrushSizeValue.textContent, '2%');           // not painting: the keys are left alone
    el.furBrush.click();
    key(']');
    key(']');
    assert.equal(el.furBrushSizeValue.textContent, '3%');
    assert.equal(viewer.brush.radius, 3);
    key('[');
    assert.equal(viewer.brush.radius, 2.5);
});

test('painting an area chosen by side makes it a painted one, and a chip changes what is painted', async () => {
    const { el, change, pick, calls, viewer, fur } = editor();
    el.furAdd.click();
    change('furSide', '+x');                                        // Fur 2 on a side, for now
    pick(0);                                                        // back to Fur 1, the top
    assert.equal(el.furSide.value, '+z');
    el.furBrush.click();
    viewer.brush.onStroke([[1, 2, 3]]);
    await new Promise(resolve => setTimeout(resolve));
    assert.ok(!('side' in calls[0][0]));                            // a painted area: strokes, no side
    assert.equal(calls[0][0].strokes.length, 1);
    pick(1);
    assert.equal(viewer.brush.colour, el.furColour.value);          // still painting, with Fur 2's colour
    assert.equal(fur.snapshot().areas[1].name, 'Fur 2');
    assert.equal(el.furBannerText.textContent.startsWith('Painting Fur 2'), true);
});

const chip = (el, slot) => el.furOn.click({ target: { closest: () => el.furOn.children.find(b => b.dataset.slot === String(slot)) } });
const tick = () => new Promise(resolve => setTimeout(resolve));

test('a colour chip keeps the fur to that filament, and Any colour lets it go anywhere', async () => {
    const { el, calls } = editor();
    assert.deepEqual(el.furOn.children.map(b => b.dataset.slot), ['0', '1', '2']);
    assert.equal(el.furFill.disabled, true);                        // no colour chosen yet
    chip(el, 2);
    assert.equal(el.furFill.disabled, false);
    await el.furPreview.click();
    assert.deepEqual(calls[0][0].only, { filament: 2 });
    assert.equal(calls[0][0].side, '+z');                           // the top, where it is filament 2
    chip(el, 0);                                                    // the shown fur is put away and shown again
    await tick();
    assert.ok(!('only' in calls.at(-1)[0]));
});

test('grow fur on all of a colour: the fill stays, and strokes add to it anywhere', async () => {
    const { el, calls, viewer, fur } = editor();
    chip(el, 1);
    el.furFill.click();
    await tick();
    let sent = calls.at(-1)[0];
    assert.deepEqual(sent.fill, { filament: 1 });
    assert.ok(!('side' in sent) && !('strokes' in sent) && !('only' in sent));
    assert.equal(el.furSide.value, 'colour');
    assert.equal(el.furOn.children[0]['aria-checked'], 'true');     // the brush is back on Any colour
    assert.equal(el.furFill.disabled, true);                        // filament 1 is filled already
    assert.match(el.furOnHint.textContent, /all of filament 1 \(White\)\. Paint on the model to add more anywhere/);
    el.furBrush.click();
    assert.equal(el.furPreview.textContent, 'Hide fur');            // starting the brush leaves the fur shown
    assert.match(el.furBannerText.textContent, /^Painting Fur 1:/);
    viewer.brush.onStroke([[0, 0, 0]]);
    assert.equal(el.furPreview.textContent, 'Hide fur');            // and so does a stroke while it is placed
    await tick();
    sent = calls.at(-1)[0];
    assert.deepEqual([sent.fill, sent.strokes.length], [{ filament: 1 }, 1]);
    assert.match(el.furOnHint.textContent, /and your strokes/);
    el.furUndo.click();                                             // the last stroke back: the fill is left
    await tick();
    assert.deepEqual([calls.at(-1)[0].fill, 'strokes' in calls.at(-1)[0]], [{ filament: 1 }, false]);
    assert.equal(fur.snapshot().areas[0].side, 'colour');
});

test('a fill made after painting keeps the strokes, and another Where takes the fill away', async () => {
    const { el, change, calls, viewer, fur } = editor();
    change('furSide', 'brush');
    el.furBrush.click();
    viewer.brush.onStroke([[0, 0, 0]]);
    await tick();
    chip(el, 2);
    el.furFill.click();
    await tick();
    assert.deepEqual([calls.at(-1)[0].fill, calls.at(-1)[0].strokes.length], [{ filament: 2 }, 1]);
    change('furSide', '+x');
    assert.ok(!('fill' in fur.snapshot().areas[0]));
});

test('choosing All of one colour under Where fills the chosen colour, or the first', () => {
    const { el, change, fur } = editor();
    change('furSide', 'colour');
    assert.deepEqual(fur.snapshot().areas[0].fill, { filament: 1 });
    change('furSide', '+z');
    chip(el, 2);
    change('furSide', 'colour');
    const a = fur.snapshot().areas[0];
    assert.deepEqual([a.fill, 'only' in a], [{ filament: 2 }, false]);
});

test('a colour fill reads back as All of one colour, also one saved as a filament limit', () => {
    const { el, fur } = editor();
    fur.refresh({ state_id: 9, fur_recipe: { scale_unit: 'mm', areas: [{ only: { filament: 2 }, style: 'bumps' }] } });
    let a = fur.snapshot().areas[0];
    assert.deepEqual([a.side, a.fill, 'only' in a], ['colour', { filament: 2 }, false]);
    fur.refresh({ state_id: 10, fur_recipe: { scale_unit: 'mm', areas: [
        { fill: { filament: 1 }, strokes: [{ points: [[0, 0, 0]], radius_mm: 3, order: 4 }] }] } });
    a = fur.snapshot().areas[0];
    assert.deepEqual([a.side, a.fill], ['brush', { filament: 1 }]);
});

test('a setting changed while the fur is shown places it again without putting it away or stopping the brush', async () => {
    const { el, change, calls, viewer } = editor();
    await el.furPreview.click();
    el.furBrush.click();
    change('furDensity', '20');
    assert.equal(el.furPreview.textContent, 'Hide fur');
    assert.equal(el.furBrush.textContent, 'Stop painting');
    await tick();
    assert.equal(calls.at(-1)[0].density, 20);
});

test('a draft over the strand limit is previewed at the density that fits, and the slider shows it', async () => {
    const { el, change, window, fur } = editor();
    window.pywebview.api.fur_preview = async () => ({ success: true, shape: [], areas: [{ name: 'Fur 1', count: 4970, filament: 2 }],
        warnings: ['Fur 1 is set to 6.2 strands per cm\u00b2, the most that fits the 5,000-strand limit.'],
        fitted: [{ index: 0, density: 6.2 }], strands: 4970, limit: 5000 });
    assert.match(el.furCount.textContent, /^Up to 25,000 strands/);
    change('furDensity', '40');
    await el.furPreview.click();
    assert.equal(el.furDensity.value, 6.2);
    assert.equal(el.furCount.textContent, '4,970 of 5,000 strands in all areas.');
    assert.match(el.furNote.textContent, /6\.2 strands per cm/);
    assert.equal(fur.snapshot().areas[0].density, 6.2);             // a snapshot puts the preview away: last
});

test('the density slider reaches 300 strands per cm², and each position reads back to itself', () => {
    const { el, fur } = editor();
    const { toDensity, toSlider, SLIDER_MAX } = fur.logic;
    const page = fs.readFileSync(path.join(__dirname, '..', 'ui', 'index.html'), 'utf8');
    assert.equal(Number(page.match(/id="furDensitySlide"[^>]*max="(\d+)"/)[1]), SLIDER_MAX);   // the page and the script agree
    assert.equal(toDensity(SLIDER_MAX), 300);
    assert.equal(toSlider(300), SLIDER_MAX);
    assert.equal(toSlider(1000), SLIDER_MAX);                       // typed past the end: the slider sits at the end
    assert.equal(toDensity(0), 0.32);
    for (let v = 0; v <= SLIDER_MAX; v++) {
        const d = toDensity(v);
        assert.equal(toDensity(toSlider(d)), d, 'position ' + v);   // a density's own position shows that density
    }
    for (const d of [0.5, 1, 10, 40, 150, 300]) assert.ok(Math.abs(toDensity(toSlider(d)) - d) / d < 0.04, String(d));
});

test('the density slider walks all the way up with the arrow keys', () => {
    const { el, fur } = editor();
    const slide = el.furDensitySlide;
    for (let v = Number(slide.value); v < fur.logic.SLIDER_MAX; v = Number(slide.value)) {
        slide.value = String(v + 1);                               // one press of the Right arrow
        slide.input();
        slide.change();
        assert.equal(Number(slide.value), v + 1, 'the slider stayed where the arrow put it');
    }
    assert.equal(el.furDensity.value, 300);
    assert.equal(slide['aria-valuetext'], '300 strands per cm\u00b2');
});

test('a new spike area starts fine, dense, mixed and leaning up; hair starts denser still', async () => {
    const { el, change, calls, fur } = editor();
    const [a] = fur.snapshot().areas;
    assert.deepEqual([a.style, a.length_mm, a.root_mm, a.tip_mm, a.density, a.spread, a.vary, a.lift],
        ['porcupine', 6, 0.8, 0.4, 40, 0.3, 0.3, 0.5]);
    assert.equal(el.furLiftText.textContent, 'leaning up 50%');
    assert.equal(el.furLift['aria-valuetext'], 'leaning up 50%');
    await el.furPreview.click();
    assert.equal(calls[0][0].lift, 0.5);
    assert.ok(!('fuzz' in calls[0][0]));                            // a drawn spike has no fuzzy texture
    change('furStyle', 'hair');
    assert.equal(fur.snapshot().areas[0].density, 150);
    change('furStyle', 'porcupine');
    assert.equal(fur.snapshot().areas[0].density, 40);              // back to spikes: spike density again
});

test('Stand up follows the slider in words and reaches the engine for spikes only', async () => {
    const { el, change, calls, fur } = editor();
    const { liftWords } = fur.logic;
    assert.deepEqual([liftWords(0), liftWords(0.25), liftWords(1)], ['straight out', 'leaning up 25%', 'standing up']);
    el.furLift.value = '1';
    el.furLift.input();
    assert.equal(el.furLiftText.textContent, 'standing up');
    change('furLift', '0');
    await el.furPreview.click();
    assert.equal(calls[0][0].lift, 0);
    for (const style of ['bumps', 'toothbrush']) {
        change('furStyle', style);
        await el.furPreview.click();
        assert.equal(calls.at(-1)[0].lift, 0, style);
    }
    change('furStyle', 'fuzzy');
    await el.furPreview.click();
    assert.ok(!('lift' in calls.at(-1)[0]));
});

test('each style sends only its own settings: lean for spikes, texture for fuzzy', () => {
    const { fur } = editor();
    const { clean } = fur.logic;
    const area = { name: 'Fur 1', side: '+x', strokes: [], length_mm: 6, root_mm: 0.8, tip_mm: 0.4, density: 40,
        spread: 0.3, vary: 0.3, lift: 0.5, fuzz: 'shaggy', line_mm: 0.45, layer_mm: 0.2, first_layer_mm: 0.2 };
    const spike = clean({ ...area, style: 'bumps' });
    assert.equal(spike.lift, 0.5);
    for (const key of ['fuzz', 'line_mm', 'strokes']) assert.ok(!(key in spike), key);
    const hair = clean({ ...area, style: 'hair' });
    for (const key of ['lift', 'spread', 'vary', 'fuzz', 'root_mm', 'tip_mm']) assert.ok(!(key in hair), key);
    assert.deepEqual([hair.density, hair.line_mm], [40, 0.45]);
    const fuzzy = clean({ ...area, style: 'fuzzy' });
    assert.equal(fuzzy.fuzz, 'shaggy');
    for (const key of ['lift', 'spread', 'vary', 'length_mm', 'density', 'root_mm']) assert.ok(!(key in fuzzy), key);
    assert.equal(clean({ ...area, style: 'fuzzy', fuzz: undefined }).fuzz, 'fur');   // none given means Fur
    assert.deepEqual([area.lift, area.fuzz, area.strokes], [0.5, 'shaggy', []]);   // the draft itself is left alone
});

test('fuzzy texture is chosen with the style, starts at Fur and is kept through Apply', async () => {
    const { el, change, calls, fur } = editor();
    change('furStyle', 'fuzzy');
    assert.equal(el.furFuzz.value, 'fur');
    change('furFuzz', 'felt');
    await el.furApply.click();
    assert.equal(calls[0].areas[0].fuzz, 'felt');
    assert.equal(el.furFuzz.value, 'felt');                         // the applied recipe reads back as Felt
    fur.refresh({ state_id: 20, fur_recipe: { scale_unit: 'mm', areas: [{ side: '+x', style: 'fuzzy' }] } });
    assert.equal(el.furFuzz.value, 'fur');                          // saved before textures: Fur
});

test('hair goes all round: a painted area stays painted, and the top becomes a painted area', async () => {
    const { el, change, calls, viewer, fur } = editor();
    change('furStyle', 'hair');                                     // Fur 1 was on the top
    assert.match(el.furNote.textContent, /Paint the sides of the shape, not its top/);
    assert.equal(el.furSide.value, 'brush');
    await el.furPreview.click();
    assert.equal(calls.length, 0);
    assert.match(el.furNote.textContent, /Paint the sides of Fur 1/);
    el.furBrush.click();
    viewer.brush.onStroke([[1, 2, 3]]);
    await tick();
    assert.equal(calls.at(-1)[0].strokes.length, 1);
    assert.ok(!('side' in calls.at(-1)[0]));
    change('furStyle', 'porcupine');
    change('furStyle', 'hair');
    assert.equal(fur.snapshot().areas[0].side, 'brush');            // a painted area is never moved to one side
    assert.equal(fur.snapshot().areas[0].strokes.length, 1);
    fur.refresh({ state_id: 21, fur_recipe: { scale_unit: 'mm', areas: [{ part: 1, style: 'bumps' }] } });
    change('furStyle', 'hair');
    assert.equal(el.furSide.value, '');                             // a part an assistant chose: any upright skin in it
});

test('the strand limit shown is the engine\'s once a preview has told it', async () => {
    const { el, change, window, fur } = editor();
    assert.equal(fur.logic.countWords(0), 'Up to 25,000 strands in all areas. Painting starts at a density that fits, and you can raise it after.');
    assert.match(fur.logic.countWords(30000), /^Up to 30,000 strands/);
    window.pywebview.api.fur_preview = async () => ({ success: true, shape: [], areas: [], warnings: [], strands: 900, limit: 40000 });
    await el.furPreview.click();
    assert.equal(el.furCount.textContent, '900 of 40,000 strands in all areas.');
    change('furStyle', 'bumps');                                    // the shown fur no longer matches: put away
    el.furPreview.click();                                          // hide
    assert.match(el.furCount.textContent, /^Up to 40,000 strands/);
});
