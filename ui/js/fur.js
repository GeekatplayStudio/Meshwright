/* Solid fur drafts live with the tab. Apply commits the ordered recipe to model history. */
(function () {
    'use strict';
    const $ = id => document.getElementById(id);
    const unit = () => $('selUnit').value || 'mm';
    const note = text => { $('furNote').textContent = text; };
    // Each style's length, root and tip (mm) and placement, 0 even to 1 random: as engine/fur.py.
    const defaults = { porcupine: [6, 1.2, 0.4], bumps: [1, 1.6, 0.6], toothbrush: [5, 1, 1], hair: [20, 1, 1] };
    const spreads = { porcupine: 1, bumps: 1, toothbrush: 0 };
    const fields = { Name: 'name', Style: 'style', Side: 'side', Colour: 'colour', Length: 'length_mm',
        Root: 'root_mm', Tip: 'tip_mm', Density: 'density', Radius: 'radius_mm',
        Line: 'line_mm', Layer: 'layer_mm', First: 'first_layer_mm', Material: 'material', Price: 'price_per_kg',
        Spread: 'spread', Vary: 'vary' };
    /* The density slider runs from 0.3 to 100 strands per cm², evenly in steps of ten: most fur
       is between 1 and 50, and a straight slider would spend most of its length on the dense end. */
    const toDensity = v => Number((10 ** (v / 40 - 0.5)).toPrecision(2));
    const toSlider = d => d > 0 ? Math.max(0, Math.min(100, Math.round((Math.log10(d) + 0.5) * 40))) : 0;
    const densityWords = d => d + ' strands per cm\u00b2';
    const spreadWords = v => v <= 0 ? 'even' : v >= 1 ? 'random' : Math.round(v * 100) + '% random';
    const varyWords = v => v <= 0 ? 'all the same' : 'up to ' + Math.round(v * 100) + '% shorter';
    let applied = false;
    let preview = null;
    let model, stateId, areas = [], selected = 0, order = 0, revision = 0, visible = false, busy = false;
    let previewing = false, again = false, previewToken = 0;
    // What the draft was made for: the tab, where the model is (engine/service.py, _State.place)
    // and the fur applied to it. While all three hold, an edit such as Repair leaves the draft alone.
    let tab, place, appliedKey;
    const painting = () => window.viewer?.brush?.onStroke === stroke;
    const current = () => areas[selected];

    function fresh() {
        let i = areas.length + 1;
        while (areas.some(a => a.name === 'Fur ' + i)) i++;
        return { name: 'Fur ' + i, side: areas.length ? 'brush' : '+z', style: 'porcupine',
            colour: ['#975d3b', '#d9ad69', '#495266', '#bb593e'][areas.length % 4],
            length_mm: 6, root_mm: 1.2, tip_mm: 0.4, density: 10, spread: 1, vary: 0, radius_mm: 3, strokes: [], order: ++order,
            line_mm: 0.45, layer_mm: 0.2, first_layer_mm: 0.2, material: '', price_per_kg: 0 };
    }

    /* What the engine uses for a setting an area leaves out (engine/fur.py, bridge_hair.py):
       a recipe applied by an assistant must read here as it prints, and apply again unchanged. */
    function engineDefaults(a, i) {
        const style = a.style || 'porcupine';
        const [length_mm, root_mm, tip_mm] = defaults[style] || defaults.porcupine;
        return { name: 'Fur ' + (i + 1), style, colour: '#975D3B', length_mm, root_mm,
            tip_mm: Math.min(a.root_mm ?? root_mm, tip_mm), density: style === 'hair' ? 25 : 10,
            spread: spreads[style] ?? 1, vary: 0,
            first_layer_mm: a.layer_mm ?? 0.2 };
    }

    /* A side chosen here is the whole selection: what an assistant chose the area by (a part,
       a colour, points) is dropped, so "Top" means the top, not the top of that part. */
    function chosen(a) {
        a.order = ++order;
        for (const key of ['part', 'only', 'points']) delete a[key];
    }

    function stop() {
        if (painting()) window.viewer.setBrush(null);
        $('furBrush').textContent = 'Start painting';
    }

    function invalidate() {
        revision++;
        preview = null;
        if (visible) window.viewer.hideParts();
        $('furPreview').textContent = 'Preview fur';
        note('');
    }

    function sizing(area) {
        const printer = window.meshwrightPrinter?.current();
        if (printer?.technology === 'resin') return { hint: 'Choose a filament printer to size strands.' };
        const nozzle = Number($('printerUnit')?.value) || printer?.nozzle_mm || 0.4;
        if (!(nozzle > 0 && nozzle <= 5)) return { hint: 'Check the nozzle diameter in Print check.' };
        const minimum = Math.ceil(nozzle * 20 - 1e-9) / 10;
        const tip = Math.max(area.tip_mm, minimum);
        const root = Math.max(area.root_mm, tip);
        const changes = [];
        if (root !== area.root_mm) changes.push('root to ' + root + ' mm');
        if (tip !== area.tip_mm) changes.push('tip to ' + tip + ' mm');
        // Grid pitch is sqrt(100 / density) mm. Leave one line between neighbouring roots.
        let density = area.density;
        if (area.style === 'toothbrush') {
            density = Math.min(density, Math.floor(10000 / (root + nozzle) ** 2) / 100);
            if (density !== area.density) changes.push('density to ' + density + ' per cm²');
        }
        const hint = nozzle + ' mm nozzle. ' + (changes.length ? 'Adjust ' + changes.join(', ') + '.'
            : 'Root and tip are at least two nozzle widths.');
        return { hint, patch: changes.length ? { root_mm: root, tip_mm: tip, density } : null };
    }

    function showSizing() {
        const area = current();
        const result = area && !['hair', 'fuzzy'].includes(area.style) ? sizing(area) : {};
        $('furSizing').textContent = result.hint || '';
        $('furFit').disabled = busy || !window.meshwright?.hasModel || !result.patch;
        return result.patch;
    }

    function render() {
        const disabled = busy || !window.meshwright?.hasModel;
        const area = current();
        const hair = area?.style === 'hair';
        const fuzzy = area?.style === 'fuzzy';
        $('furFuzzyGuide').classList.toggle('hidden', !fuzzy);
        $('furLengthRow').classList.toggle('hidden', fuzzy);
        $('furDensityRow').classList.toggle('hidden', fuzzy);
        // Bridge hair lies in rows on the layers, and fuzzy skin is the slicer's: neither is placed or cut here.
        $('furSpreadRow').classList.toggle('hidden', hair || fuzzy);
        $('furVaryRow').classList.toggle('hidden', hair || fuzzy);
        $('furSpool').classList.toggle('hidden', fuzzy);
        $('furHairGuide').classList.toggle('hidden', !areas.some(a => a.style === 'hair'));
        $('furHairSettings').classList.toggle('hidden', !hair);
        $('furSample').disabled = disabled || !hair;
        $('furDiameters').classList.toggle('hidden', hair || fuzzy);
        showSizing();
        $('furLength').min = hair ? 10 : 0.2;
        $('furLength').max = hair ? 60 : 30;
        $('furEditor').classList.toggle('hidden', !area);
        $('furBrushTools').classList.toggle('hidden', area?.side !== 'brush');
        $('furArea').replaceChildren(...areas.map((a, i) => new Option(a.name || 'Unnamed area', String(i))));
        $('furArea').value = String(selected);
        for (const [id, field] of Object.entries(fields)) {
            const input = $('fur' + id);
            input.disabled = disabled;
            if (area) input.value = id === 'Price' && !area[field] ? '' : area[field];
        }
        $('furDensitySlide').disabled = disabled;
        if (area) {
            // Written back only when it shows another density: several positions round to one
            // value, and moving the slider back to that value's own position would pin the arrow keys.
            const slide = $('furDensitySlide');
            if (toDensity(Number(slide.value)) !== area.density) slide.value = toSlider(area.density);
            slide.setAttribute('aria-valuetext', densityWords(area.density));
            $('furSpreadText').textContent = spreadWords(area.spread);
            $('furSpread').setAttribute('aria-valuetext', spreadWords(area.spread));
            $('furVaryText').textContent = varyWords(area.vary);
            $('furVary').setAttribute('aria-valuetext', varyWords(area.vary));
        }
        for (const id of ['furPreview', 'furSave', 'furBrush', 'furArea', 'furRemove']) $(id).disabled = disabled || !area;
        $('furApply').disabled = disabled;
        $('furAdd').disabled = disabled || areas.length >= 31;
        $('furUndo').disabled = disabled || !area?.strokes.length;
        if (!painting()) stop();
    }

    function restore(draft) {
        invalidate();
        stop();
        areas = structuredClone(draft.areas);
        selected = draft.selected;
        order = draft.order;
        render();
    }

    function refresh(res) {
        if (!$('furFold')) return;
        const active = window.meshwrightTabs?.active;
        const key = [active, res?.state_id].join('#');
        const recipe = res?.fur_recipe;
        const recipeKey = JSON.stringify(recipe ?? null);
        const hasModel = !!window.meshwright?.hasModel;
        const sameTab = model !== undefined && hasModel && tab === active;
        if (model !== key && sameTab && res?.place != null && res.place === place && recipeKey === appliedKey) {
            // Repair, Simplify, a colour change: the model is where it was and so is its fur, and the
            // draft still fits. Only a preview of the old shape is put away.
            model = key;
            stateId = res.state_id;
            invalidate();
            render();
        } else if (model !== key || !hasModel) {
            const keep = sameTab ? selected : 0;
            model = key;
            tab = active;
            place = res?.place;
            appliedKey = recipeKey;
            stateId = res?.state_id;
            applied = !!recipe?.areas.length;
            areas = [];
            order = 0;
            const initial = recipe ? recipe.areas.map((a, i) => ({ ...fresh(), ...engineDefaults(a, i), ...a,
                side: a.strokes ? 'brush' : a.side || '' })) : [fresh()];
            for (const a of initial) {
                order = Math.max(order, a.order, ...a.strokes.map(s => s.order || 0));
            }
            // After Apply or Undo on the same model, the area being edited stays selected.
            restore({ areas: initial, selected: Math.max(0, Math.min(keep, initial.length - 1)), order });
            if (recipe && recipe.scale_unit !== unit()) note('Applied in ' + recipe.scale_unit + '. Check the model unit before saving.');
        } else render();
    }

    function snapshot() {
        again = false;
        stop();
        invalidate();
        return structuredClone({ areas, selected, order });
    }

    function stroke(points) {
        window.viewer.clearBrushTrail();
        const area = current();
        if (area.strokes.reduce((n, s) => n + s.points.length, points.length) > 2000) {
            note('This stroke exceeds 2,000 points. Use a larger brush or undo a stroke.');
            return;
        }
        area.strokes.push({ points, radius_mm: area.radius_mm, order: ++order });
        render();
        run('preview');
    }

    function start() {
        if (painting()) { stop(); return; }
        if (!$('furRadius').checkValidity() || !current().radius_mm) { note('Enter a brush radius.'); return; }
        window.meshwrightColour?.stopBrush();
        const radius = current().radius_mm / ({ mm: 1, cm: 10, in: 25.4 }[unit()] || 1);
        window.viewer.setBrush({ mode: 'paint', radius, colour: current().colour, onStroke: stroke });
        $('furBrush').textContent = 'Stop painting';
    }

    function recipe() {
        return areas.map(area => {
            const a = { ...area };
            if (a.side === 'brush') delete a.side;
            else delete a.strokes;
            // An area an assistant chose by part, colour or points has no side of its own.
            if (!a.side) delete a.side;
            if (a.style === 'fuzzy') { delete a.length_mm; delete a.density; }
            if (!a.material || a.style === 'fuzzy') delete a.material;
            if (!a.price_per_kg || a.style === 'fuzzy') delete a.price_per_kg;
            if (a.style === 'hair' || a.style === 'fuzzy') { delete a.root_mm; delete a.tip_mm; delete a.spread; delete a.vary; }
            if (a.style !== 'hair') { delete a.line_mm; delete a.layer_mm; delete a.first_layer_mm; }
            return a;
        });
    }

    function draw(shape) {
        visible = window.viewer.showFur(shape, () => {
            visible = false;
            preview = null;
            $('furPreview').textContent = 'Preview fur';
        }, $('furView').value === 'cut');
        if (visible) { preview = shape; $('furPreview').textContent = 'Hide fur'; }
    }

    async function run(action) {
        if (busy) return;
        // One preview at a time: strokes made while one is counted are drawn together by the next.
        if (action === 'preview' && previewing) { again = true; return; }
        const empty = areas.find(a => a.side === 'brush' && !a.strokes.length);
        if (empty) { note('Paint ' + empty.name + ' or choose a side first.'); return; }
        invalidate();
        const token = revision;
        const list = recipe();
        if (action === 'preview') { previewing = true; previewToken = token; }
        else { stop(); busy = true; render(); }
        note({ save: 'Saving fur...', apply: 'Applying areas...', preview: 'Placing strands...' }[action]);
        try {
            const api = window.pywebview.api;
            const res = action === 'apply' ? await api.apply_fur(list, unit(), stateId)
                : action === 'save' ? await api.export_fur(list, unit()) : await api.fur_preview(list, unit());
            // An apply changed the model whatever became of the draft meanwhile: always shown.
            if (res?.stale || (action !== 'apply' && revision !== token)) return;
            if (res?.canceled) { note(''); return; }
            if (!res?.success) { note(res?.error || 'Could not generate fur.'); return; }
            if (action === 'apply') {
                window.meshwright.showModel(res, { keepView: true, paintOnly: true });
                note(list.length ? 'Areas applied. Use Undo to restore the previous settings.' : 'All fur removed.');
                return;
            }
            if (action === 'preview') draw(res.shape);
            note([action === 'save' ? 'Saved ' + res.output_path : '',
                ...res.areas.map(a => a.style === 'fuzzy'
                    ? a.name + ' covers ' + (a.area_mm2 / 100).toFixed(2) + ' cm\u00b2 on filament ' + a.filament + '.'
                    : a.name + ' has ' + a.count + ' strands on filament ' + a.filament + '.'
                    + (a.span_mm ? ' Span ' + a.span_mm.map(n => n.toFixed(1)).join(' to ') + ' mm.' : '')),
                ...res.warnings].filter(Boolean).join(' '));
        } catch (err) {
            if (revision === token || action === 'apply') note(err.message || 'Could not generate fur.');
        } finally {
            if (action !== 'preview') { busy = false; render(); }
            else {
                previewing = false;
                if (again) { again = false; run('preview'); }
            }
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('furFold')) return;
        document.addEventListener('meshwright:printer', showSizing);
        $('furSample').addEventListener('change', () => {
            const span = Number($('furSample').value);
            $('furSample').value = '';
            if ($('furSample').disabled || ![10, 20, 30].includes(span)) return;
            if (areas.some(a => a !== current() && a.style === 'hair' &&
                (a.layer_mm !== .2 || a.first_layer_mm !== .2))) {
                note('All hair areas need matching layers. Set the other hair areas to 0.2 mm for both layers first.');
                return;
            }
            invalidate();
            stop();
            Object.assign(current(), { length_mm: span, density: 25, line_mm: .4, layer_mm: .2, first_layer_mm: .2 });
            render();
            note('Loaded ' + span + ' mm bridge settings. Preview the wall and check the slicer profile before printing.');
        });
        $('printerUnit')?.addEventListener('input', showSizing);
        $('furFit').addEventListener('click', () => {
            const patch = showSizing();
            if (!patch || $('furFit').disabled) return;
            invalidate();
            stop();
            Object.assign(current(), patch);
            render();
            note('Draft adjusted. Preview the spacing, then apply the areas to keep the change.');
        });
        for (const [id, field] of Object.entries(fields)) {
            const input = $('fur' + id);
            input.addEventListener('change', () => {
                // A slider let go while the fur was shown shows it again with the new setting.
                const again = visible && input.type === 'range';
                invalidate();
                stop();
                const a = current();
                a[field] = ['number', 'range'].includes(input.type) ? Number(input.value) : input.value;
                if (field === 'style') {
                    if (defaults[a.style]) [a.length_mm, a.root_mm, a.tip_mm] = defaults[a.style];
                    if (a.style in spreads) a.spread = spreads[a.style];
                    if ((a.style === 'hair' || a.style === 'fuzzy') && (!a.side || a.side.endsWith('z'))) {
                        a.side = '+x';
                        chosen(a);
                    }
                }
                if (field === 'side') chosen(a);
                render();
                if (again) run('preview');
            });
        }
        // The words beside a slider follow it while it moves; the draft changes when it is let go.
        $('furSpread').addEventListener('input', () => { $('furSpreadText').textContent = spreadWords(Number($('furSpread').value)); });
        $('furVary').addEventListener('input', () => { $('furVaryText').textContent = varyWords(Number($('furVary').value)); });
        $('furDensitySlide').addEventListener('input', () => {
            const density = toDensity(Number($('furDensitySlide').value));
            $('furDensity').value = density;
            $('furDensitySlide').setAttribute('aria-valuetext', densityWords(density));
        });
        $('furDensitySlide').addEventListener('change', () => {
            const again = visible;
            invalidate();
            stop();
            current().density = toDensity(Number($('furDensitySlide').value));
            render();
            if (again) run('preview');
        });
        $('furView').addEventListener('change', () => { if (visible && preview) draw(preview); });
        $('furArea').addEventListener('change', () => { stop(); selected = Number($('furArea').value); render(); });
        $('furAdd').addEventListener('click', () => {
            invalidate();
            stop();
            selected = areas.push(fresh()) - 1;
            render();
        });
        $('furRemove').addEventListener('click', () => {
            invalidate();
            stop();
            areas.splice(selected, 1);
            selected = Math.max(0, Math.min(selected, areas.length - 1));
            render();
        });
        $('furFold').addEventListener('toggle', () => {
            if (!$('furFold').open) { stop(); invalidate(); again = false; }
            render();
        });
        $('selUnit').addEventListener('change', () => { invalidate(); stop(); });
        $('furBrush').addEventListener('click', start);
        $('furUndo').addEventListener('click', () => {
            current().strokes.pop();
            invalidate();
            render();
            if (current().strokes.length) run('preview');
        });
        // A second click while the same draft is being placed is not a second preview.
        $('furPreview').addEventListener('click', () => {
            if (visible) invalidate();
            else if (!(previewing && previewToken === revision)) return run('preview');
        });
        $('furSave').addEventListener('click', () => run('save'));
        $('furApply').addEventListener('click', () => run('apply'));
        document.addEventListener('keydown', e => { if (e.key === 'Escape' && painting()) stop(); });
        render();
    });
    window.meshwrightFur = { refresh, snapshot, restore, applied: () => applied, stopBrush: stop };
})();
