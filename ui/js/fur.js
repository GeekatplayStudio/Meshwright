/* Solid fur drafts live with the tab. Apply commits the ordered recipe to model history. */
(function () {
    'use strict';
    // A filament colour's name as the person reads it (colour.js: "blue" is «синий» in Russian).
    const colourWord = name => {
        const c = typeof window !== 'undefined' && window.meshwrightColour;
        return c && c.logic && typeof c.logic.colourName === 'function' ? c.logic.colourName(name) : name;
    };
    const $ = id => document.getElementById(id);
    const t = (key, params) => window.t(key, params);
    /* A number as it comes ("0.4", "2.5"), with the language's own decimal mark; and with its thousands. */
    const local = v => String(v).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1));
    const group = n => window.meshwrightI18n.number(n, 0);
    const unit = () => $('selUnit').value || 'mm';
    const note = text => { $('furNote').textContent = text; };
    // Each style's length, root and tip (mm) and placement, 0 even to 1 random: as engine/fur.py.
    const defaults = { porcupine: [6, 0.8, 0.4], bumps: [1, 1.6, 0.6], toothbrush: [5, 1, 1], hair: [20, 1, 1] };
    const spreads = { porcupine: 0.3, bumps: 1, toothbrush: 0 };
    const fields = { Name: 'name', Style: 'style', Side: 'side', Colour: 'colour', Length: 'length_mm',
        Root: 'root_mm', Tip: 'tip_mm', Density: 'density',
        Line: 'line_mm', Layer: 'layer_mm', First: 'first_layer_mm', Material: 'material', Price: 'price_per_kg',
        Spread: 'spread', Vary: 'vary', Lift: 'lift', Fuzz: 'fuzz' };
    // Strands per cm² an area starts with when the engine is given none (engine/fur.py DENSITY,
    // bridge_hair.py): hair lies in close rows, so it starts far denser than spikes.
    const DENSITY = 40, HAIR_DENSITY = 150;
    // Strands in all areas together, until a preview says what the engine allows (engine/fur.py MAX_STRANDS).
    const STRAND_LIMIT = 25000;
    /* The density slider runs from 0.3 to 300 strands per cm², evenly in steps of ten (40 steps
       each): most fur is between 1 and 150, and a straight slider would spend most of its length
       on the dense end. Position 119 is 300. */
    const SLIDER_MAX = 119;
    const toDensity = v => Number((10 ** (v / 40 - 0.5)).toPrecision(2));
    const toSlider = d => d > 0 ? Math.max(0, Math.min(SLIDER_MAX, Math.round((Math.log10(d) + 0.5) * 40))) : 0;
    const densityWords = d => t('fur.words.density', { d: local(d) });
    const countWords = limit => t('fur.words.count', { n: group(limit > 0 ? limit : STRAND_LIMIT) });
    const spreadWords = v => v <= 0 ? t('fur.words.even') : v >= 1 ? t('fur.words.random') : t('fur.words.random_share', { p: Math.round(v * 100) });
    const varyWords = v => v <= 0 ? t('fur.words.same') : t('fur.words.shorter', { p: Math.round(v * 100) });
    const liftWords = v => v <= 0 ? t('fur.words.straight') : v >= 1 ? t('fur.words.standing') : t('fur.words.leaning', { p: Math.round(v * 100) });
    const FUZZ = ['felt', 'fur', 'shaggy'];
    // The engine's strand limit, once a preview has told it.
    let limit = 0;
    let applied = false;
    let preview = null;
    let model, stateId, areas = [], selected = 0, order = 0, revision = 0, visible = false, busy = false;
    let previewing = false, again = false, previewToken = 0;
    // What the draft was made for: the tab, where the model is (engine/service.py, _State.place)
    // and the fur applied to it. While all three hold, an edit such as Repair leaves the draft alone.
    let tab, place, appliedKey;
    /* The brush is sized as the colour brush is (colour.js): a share of the model's largest side,
       0.5 to 15 %, and [ ] or Shift + wheel step it while painting. */
    const colourLogic = () => window.meshwrightColour?.logic;
    let brushSize = 2;
    try { brushSize = Math.min(15, Math.max(0.5, Number(localStorage.getItem('meshwright.furBrushSize')) || 2)); } catch (e) { /* no storage */ }
    const unitMm = () => ({ mm: 1, cm: 10, in: 25.4 }[unit()] || 1);
    function brushRadius() {
        const size = window.viewer?.modelSize?.() || 0;
        return colourLogic()?.brushRadius ? colourLogic().brushRadius(brushSize, size) : size * brushSize / 100;
    }
    const painting = () => window.viewer?.brush?.onStroke === stroke;
    const current = () => areas[selected];

    function fresh() {
        let i = areas.length + 1;
        while (areas.some(a => a.name === t('fur.default_name', { n: i }))) i++;
        return { name: t('fur.default_name', { n: i }), side: areas.length ? 'brush' : '+z', style: 'porcupine',
            colour: ['#975d3b', '#d9ad69', '#495266', '#bb593e'][areas.length % 4],
            // Fine, close spikes of mixed length, leaning up so the ones on the sides print without supports.
            length_mm: 6, root_mm: 0.8, tip_mm: 0.4, density: DENSITY, spread: 0.3, vary: 0.3, lift: 0.5, fuzz: 'fur',
            strokes: [], order: ++order,
            line_mm: 0.45, layer_mm: 0.2, first_layer_mm: 0.2, material: '', price_per_kg: 0 };
    }

    /* What the engine uses for a setting an area leaves out (engine/fur.py, bridge_hair.py):
       a recipe applied by an assistant must read here as it prints, and apply again unchanged. */
    function engineDefaults(a, i) {
        const style = a.style || 'porcupine';
        const [length_mm, root_mm, tip_mm] = defaults[style] || defaults.porcupine;
        return { name: 'Fur ' + (i + 1), style, colour: '#975D3B', length_mm, root_mm,
            tip_mm: Math.min(a.root_mm ?? root_mm, tip_mm), density: style === 'hair' ? HAIR_DENSITY : DENSITY,
            spread: spreads[style] ?? 1, vary: 0, lift: 0, fuzz: 'fur',
            first_layer_mm: a.layer_mm ?? 0.2 };
    }

    /* What one area sends to the engine: only the settings its style uses. Fuzzy skin is the
       slicer's texture (how rough, no strands); hair lies in rows to its wall (no placement,
       length spread or lean); a drawn spike has no fuzzy texture. */
    function clean(area) {
        const a = { ...area };
        if (a.side === 'brush') delete a.side;
        else delete a.strokes;
        // All of one colour is its `only` alone; an area an assistant chose by part, colour or
        // points has no side of its own either.
        if (!a.side || a.side === 'colour') delete a.side;
        if (!a.fill) delete a.fill;
        if (a.style === 'fuzzy') {
            delete a.length_mm; delete a.density;
            if (!FUZZ.includes(a.fuzz)) a.fuzz = 'fur';
        } else delete a.fuzz;
        if (!a.material || a.style === 'fuzzy') delete a.material;
        if (!a.price_per_kg || a.style === 'fuzzy') delete a.price_per_kg;
        if (a.style === 'hair' || a.style === 'fuzzy') {
            delete a.root_mm; delete a.tip_mm; delete a.spread; delete a.vary; delete a.lift;
        }
        if (a.style !== 'hair') { delete a.line_mm; delete a.layer_mm; delete a.first_layer_mm; }
        return a;
    }

    // What to say when an area is to be painted but has no strokes yet.
    const unpainted = a => a.style === 'hair'
        ? t('fur.note.paint_hair', { name: a.name })
        : t('fur.note.paint', { name: a.name });

    /* A side chosen here is the whole selection: what an assistant chose the area by (a part,
       a colour, points) is dropped, so "Top" means the top, not the top of that part. */
    function chosen(a) {
        a.order = ++order;
        for (const key of ['part', 'points']) delete a[key];
    }

    function stop() {
        if (painting()) window.viewer.setBrush(null);
        $('furBrush').textContent = t('fur.paint_on_model');
        $('furBrush').setAttribute('aria-pressed', 'false');
        $('furBanner').classList.add('hidden');
    }

    /* While painting: the banner over the view says which area, and the viewer gets the ring. */
    function pushBrush() {
        if (!painting()) return;
        const area = current();
        window.viewer.setBrush({ mode: 'paint', radius: brushRadius(), colour: area.colour, onStroke: stroke });
        $('furBannerDot').style.background = area.colour;
        const slot = onSlot(area);
        const name = area.name || t('fur.the_area');
        $('furBannerText').textContent = slot > 0 ? t('fur.banner_on', { name, filament: filamentWords(slot) }) : t('fur.banner', { name });
        $('furBanner').classList.remove('hidden');
    }

    function setBrushSize(percent) {
        brushSize = Math.min(15, Math.max(0.5, Number(percent) || 2));
        $('furBrushSize').value = brushSize;
        $('furBrushSizeValue').textContent = local(brushSize) + '%';
        $('furBrushSize').title = t('fur.brush_size_tip', { n: local(brushSize) });
        pushBrush();
    }

    function stepBrushSize(direction) {
        if (!painting()) return false;
        const logic = colourLogic();
        setBrushSize(logic?.brushStep ? logic.brushStep(brushSize, direction) : brushSize + direction * 0.5);
        try { localStorage.setItem('meshwright.furBrushSize', String(brushSize)); } catch (e) { /* no storage */ }
        window.meshwright?.setStatus?.(t('fur.brush_size', { n: local(brushSize) }), 'ok', 1200);
        return true;
    }

    /* The filament an area keeps to: 0 for any colour, -1 for a limit an assistant chose by
       colour range or swatches (shown, not offered). */
    function onSlot(area) {
        const only = area?.only;
        return only && Object.keys(only).length === 1 && Number.isInteger(only.filament) ? only.filament : only ? -1 : 0;
    }
    const filaments = () => window.meshwrightColour?.palette?.() || [];
    const filamentWords = slot => {
        const e = filaments().find(f => Number(f.slot) === slot);
        return e ? t('fur.filament_named', { slot, name: colourWord(e.name) }) : t('fur.filament_n', { slot });
    };

    /* "On colour": the body's filaments as chips, as Replace colour shows them in Filament colours.
       A chip keeps the brush to that colour; the button grows fur on all of it at once, and that
       fill stays the area's own while strokes add to it. */
    function renderOn(area, disabled) {
        const list = filaments();
        const box = $('furOn');
        const slot = onSlot(area);
        const fill = area?.fill?.filament;
        const sig = list.map(e => e.slot + ':' + e.hex + ':' + e.name).join(',') + '|' + (slot === -1);
        if (box.dataset.sig !== sig) {
            const chip = (value, hex, label, title) => {
                const b = document.createElement('button');
                b.type = 'button';
                b.dataset.slot = String(value);
                b.setAttribute('role', 'radio');
                b.title = title;
                if (hex) {
                    const dot = document.createElement('span');
                    dot.className = 'fil-swatch';
                    dot.style.background = hex;
                    const num = document.createElement('span');
                    num.className = 'fil-num';
                    num.textContent = String(value);
                    b.append(dot, num);
                }
                b.append(document.createTextNode(label));
                return b;
            };
            box.replaceChildren(...(list.length ? [chip(0, '', t('fur.any_colour'), t('fur.any_colour_tip'))] : []),
                ...list.map(e => chip(Number(e.slot), e.hex, colourWord(e.name), t('fur.filament_tip', { slot: e.slot, name: colourWord(e.name) }))),
                ...(slot === -1 ? [chip(-1, '', t('fur.side.assistant'), t('fur.assistant_tip'))] : []));
            box.dataset.sig = sig;
        }
        for (const b of box.children) {
            const value = Number(b.dataset.slot);
            const on = value === slot;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
            // An assistant's range is only shown.
            b.disabled = disabled || value === -1;
        }
        $('furFill').disabled = disabled || slot < 1 || fill === slot;
        const option = $('furSide').querySelector?.('option[value="colour"]');
        if (option) option.disabled = !list.length;
        const covers = () => {
            const words = { fill: filamentWords(fill), on: slot > 0 ? filamentWords(slot) : '' };
            if (area.strokes.length) return slot > 0 ? t('fur.on_hint.fill_strokes_on', words) : t('fur.on_hint.fill_strokes', words);
            return slot > 0 ? t('fur.on_hint.fill_on', words) : t('fur.on_hint.fill', words);
        };
        $('furOnHint').textContent = !list.length
            ? t('fur.on_hint.none')
            : fill ? covers()
                : t('fur.on_hint.pick');
    }

    /* The areas as chips, as the colour brush shows filaments: rebuilt only when they change. */
    function renderAreas(disabled) {
        const box = $('furAreas');
        const sig = areas.map(a => a.name + '\u0001' + a.colour).join('\u0002');
        if (box.dataset.sig !== sig) {
            box.replaceChildren(...areas.map((a, i) => {
                const b = document.createElement('button');
                b.type = 'button';
                b.dataset.index = String(i);
                b.setAttribute('role', 'radio');
                b.title = t('fur.area_title', { name: a.name || t('fur.unnamed'), style: t(`fur.style.${a.style || 'porcupine'}`) });
                const dot = document.createElement('span');
                dot.className = 'fil-swatch';
                dot.style.background = a.colour;
                const num = document.createElement('span');
                num.className = 'fil-num';
                num.textContent = String(i + 1);
                b.append(dot, num, document.createTextNode(a.name || t('fur.unnamed')));
                return b;
            }));
            box.dataset.sig = sig;
        }
        for (const b of box.children) {
            const on = Number(b.dataset.index) === selected;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
            b.disabled = disabled;
        }
    }

    /* The draft changed. With `keep`, fur on screen stays there until the next preview replaces
       it, so painting and settings never blink it away; without, it is put away now. */
    function invalidate(keep) {
        revision++;
        if (keep && visible) return;
        preview = null;
        if (visible) window.viewer.hideParts();
        $('furPreview').textContent = t('fur.preview');
        $('furCount').textContent = countWords(limit);
        note('');
    }

    function sizing(area) {
        const printer = window.meshwrightPrinter?.current();
        if (printer?.technology === 'resin') return { hint: t('fur.sizing.resin') };
        const nozzle = Number($('printerUnit')?.value) || printer?.nozzle_mm || 0.4;
        if (!(nozzle > 0 && nozzle <= 5)) return { hint: t('fur.sizing.nozzle') };
        const minimum = Math.ceil(nozzle * 20 - 1e-9) / 10;
        const tip = Math.max(area.tip_mm, minimum);
        const root = Math.max(area.root_mm, tip);
        const changes = [];
        if (root !== area.root_mm) changes.push(t('fur.sizing.root', { mm: local(root) }));
        if (tip !== area.tip_mm) changes.push(t('fur.sizing.tip', { mm: local(tip) }));
        // Grid pitch is sqrt(100 / density) mm. Leave one line between neighbouring roots.
        let density = area.density;
        if (area.style === 'toothbrush') {
            density = Math.min(density, Math.floor(10000 / (root + nozzle) ** 2) / 100);
            if (density !== area.density) changes.push(t('fur.sizing.density', { n: local(density) }));
        }
        const hint = changes.length ? t('fur.sizing.adjust', { nozzle: local(nozzle), changes: changes.join(', ') })
            : t('fur.sizing.fine', { nozzle: local(nozzle) });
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
        // Settings worked out for areas that have changed since are not shown as theirs.
        if (shownFor !== null && shownFor !== revision) hideSettings();
        $('furSlicerShow').disabled = disabled || !areas.length;
        const hair = area?.style === 'hair';
        const fuzzy = area?.style === 'fuzzy';
        $('furFuzzyGuide').classList.toggle('hidden', !fuzzy);
        $('furLengthRow').classList.toggle('hidden', fuzzy);
        $('furDensityRow').classList.toggle('hidden', fuzzy);
        // Bridge hair lies in rows on the layers, and fuzzy skin is the slicer's: neither is placed, cut or leant here.
        $('furSpreadRow').classList.toggle('hidden', hair || fuzzy);
        $('furVaryRow').classList.toggle('hidden', hair || fuzzy);
        $('furLiftRow').classList.toggle('hidden', hair || fuzzy);
        $('furFuzzRow').classList.toggle('hidden', !fuzzy);
        $('furSpool').classList.toggle('hidden', fuzzy);
        $('furHairGuide').classList.toggle('hidden', !areas.some(a => a.style === 'hair'));
        $('furHairSettings').classList.toggle('hidden', !hair);
        $('furSample').disabled = disabled || !hair;
        $('furDiameters').classList.toggle('hidden', hair || fuzzy);
        showSizing();
        $('furLength').min = hair ? 10 : 0.2;
        $('furLength').max = hair ? 60 : 30;
        $('furEditor').classList.toggle('hidden', !area);
        renderAreas(disabled);
        renderOn(area, disabled || !area);
        $('furBrushSize').disabled = disabled || !area;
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
            $('furLiftText').textContent = liftWords(area.lift);
            $('furLift').setAttribute('aria-valuetext', liftWords(area.lift));
        }
        for (const id of ['furPreview', 'furSave', 'furBrush', 'furRemove']) $(id).disabled = disabled || !area;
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
            const initial = recipe ? recipe.areas.map((a, i) => {
                const area = { ...fresh(), ...engineDefaults(a, i), ...a };
                // A colour area saved by 2.30.3 was its filament as `only`: the same faces as a fill.
                if (!a.fill && !a.strokes && !a.side && !('part' in a) && !('points' in a) && onSlot(a) > 0) {
                    area.fill = a.only;
                    delete area.only;
                }
                area.side = a.strokes ? 'brush' : a.side || (area.fill ? 'colour' : '');
                return area;
            }) : [fresh()];
            for (const a of initial) {
                order = Math.max(order, a.order, ...a.strokes.map(s => s.order || 0));
            }
            // After Apply or Undo on the same model, the area being edited stays selected.
            restore({ areas: initial, selected: Math.max(0, Math.min(keep, initial.length - 1)), order });
            if (recipe && recipe.scale_unit !== unit()) note(t('fur.note.applied_in', { unit: recipe.scale_unit }));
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
            note(t('fur.note.stroke_long', { n: group(2000) }));
            return;
        }
        // Painting an area makes it a painted one: from a side, its strokes start here. A colour
        // fill stays, and the strokes add to it.
        if (area.side === 'colour') area.side = 'brush';
        else if (area.side !== 'brush') {
            area.side = 'brush';
            area.strokes = [];
            chosen(area);
        }
        // The ring's radius, in the millimetres the engine reads.
        const radius_mm = Number((brushRadius() * unitMm()).toPrecision(4));
        area.strokes.push({ points, radius_mm, order: ++order });
        render();
        run('preview');
    }

    function start() {
        if (painting()) { stop(); return; }
        if (!(brushRadius() > 0)) { note(t('fur.note.open_model')); return; }
        window.meshwrightColour?.stopBrush();
        window.meshwrightSmooth?.stopBrush?.();
        window.viewer.setBrush({ mode: 'paint', radius: brushRadius(), colour: current().colour, onStroke: stroke });
        $('furBrush').textContent = t('fur.stop_painting');
        $('furBrush').setAttribute('aria-pressed', 'true');
        pushBrush();
    }

    function recipe() {
        return areas.map(clean);
    }

    function draw(shape) {
        visible = window.viewer.showFur(shape, () => {
            visible = false;
            preview = null;
            $('furPreview').textContent = t('fur.preview');
        }, $('furView').value === 'cut');
        if (visible) { preview = shape; $('furPreview').textContent = t('fur.hide'); }
    }

    async function run(action) {
        if (busy) return;
        // One preview at a time: strokes made while one is counted are drawn together by the next.
        if (action === 'preview' && previewing) { again = true; return; }
        const empty = areas.find(a => a.side === 'brush' && !a.strokes.length);
        if (empty) { invalidate(); note(unpainted(empty)); return; }
        invalidate(action === 'preview');
        const token = revision;
        const list = recipe();
        if (action === 'preview') { previewing = true; previewToken = token; }
        else { stop(); busy = true; render(); }
        note({ save: t('fur.note.saving'), apply: t('fur.note.applying'), preview: t('fur.note.placing') }[action]);
        try {
            const api = window.pywebview.api;
            const res = action === 'apply' ? await api.apply_fur(list, unit(), stateId)
                : action === 'save' ? await api.export_fur(list, unit()) : await api.fur_preview(list, unit());
            // An apply changed the model whatever became of the draft meanwhile: always shown.
            if (res?.stale || (action !== 'apply' && revision !== token)) return;
            if (res?.canceled) { note(''); return; }
            if (!res?.success) {
                if (action === 'preview') invalidate();     // the fur shown no longer matches the draft
                note(res?.error || t('fur.note.failed'));
                return;
            }
            if (action === 'apply') {
                window.meshwright.showModel(res, { keepView: true, paintOnly: true });
                note(list.length ? t('fur.note.applied') : t('fur.note.removed'));
                return;
            }
            if (action === 'preview') {
                // An area denser than the strand limit allows was shown at the most that fits:
                // the draft takes that density, and the slider starts from there.
                for (const f of res.fitted || []) if (areas[f.index]) areas[f.index].density = f.density;
                if (res.fitted?.length) render();
                if (res.limit) {
                    limit = res.limit;
                    $('furCount').textContent = t('fur.count_of', { strands: group(res.strands), limit: group(res.limit) });
                }
                draw(res.shape);
            }
            const span = list => (list.length === 2
                ? t('fur.span_range', { a: local(list[0].toFixed(1)), b: local(list[1].toFixed(1)) })
                : t('fur.span', { list: list.map(n => local(n.toFixed(1))).join(' to ') }));
            note([action === 'save' ? t('fur.note.saved', { path: res.output_path }) : '',
                ...res.areas.map(a => a.style === 'fuzzy'
                    ? t('fur.note.covers', { name: a.name, cm2: local((a.area_mm2 / 100).toFixed(2)), filament: a.filament })
                    : t('fur.note.has', { name: a.name, n: group(a.count), filament: a.filament })
                    + (a.span_mm ? ' ' + span(a.span_mm) : '')),
                ...res.warnings].filter(Boolean).join(' '));
        } catch (err) {
            if (revision === token || action === 'apply') {
                if (action === 'preview') invalidate();
                note(err.message || t('fur.note.failed'));
            }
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
                note(t('fur.note.matching_layers', { mm: local(0.2) }));
                return;
            }
            invalidate();
            stop();
            Object.assign(current(), { length_mm: span, density: HAIR_DENSITY, line_mm: .4, layer_mm: .2, first_layer_mm: .2 });
            render();
            note(t('fur.note.loaded', { span }));
        });
        $('printerUnit')?.addEventListener('input', showSizing);
        $('furFit').addEventListener('click', () => {
            const patch = showSizing();
            if (!patch || $('furFit').disabled) return;
            invalidate();
            stop();
            Object.assign(current(), patch);
            render();
            note(t('fur.note.adjusted'));
        });
        for (const [id, field] of Object.entries(fields)) {
            const input = $('fur' + id);
            input.addEventListener('change', () => {
                // A change while the fur is shown shows it again with the new setting, and painting goes on.
                const again = visible;
                invalidate(again);
                const a = current();
                const was = a[field];
                a[field] = ['number', 'range'].includes(input.type) ? Number(input.value) : input.value;
                let told = '';
                if (field === 'style') {
                    if (defaults[a.style]) [a.length_mm, a.root_mm, a.tip_mm] = defaults[a.style];
                    if (a.style in spreads) a.spread = spreads[a.style];
                    // Hair lies in close rows and spikes stand apart: each starts at a density of its own.
                    if (a.style === 'hair' && was !== 'hair') a.density = HAIR_DENSITY;
                    else if (was === 'hair' && a.style in spreads) a.density = DENSITY;
                    if (!FUZZ.includes(a.fuzz)) a.fuzz = 'fur';
                    // Fuzzy skin roughens the walls as they print, so it goes on a side wall.
                    if (a.style === 'fuzzy' && (!a.side || a.side.endsWith('z'))) {
                        a.side = '+x';
                        chosen(a);
                    }
                    // Hair grows out all round from upright skin, never from a top or an underside.
                    if (a.style === 'hair' && a.side?.endsWith('z')) {
                        a.side = 'brush';
                        chosen(a);
                        told = t('fur.note.hair_sides');
                    }
                }
                if (field === 'side') {
                    chosen(a);
                    if (a.side === 'colour') {
                        // All of one colour: the chip's colour, or the first filament until a chip says which.
                        const slot = onSlot(a) > 0 ? onSlot(a) : Number(filaments()[0]?.slot);
                        if (slot > 0) { a.fill = { filament: slot }; delete a.only; }
                        else a.side = '+z';
                    } else delete a.fill;
                }
                render();
                pushBrush();
                if (told) note(told);
                if (again) run('preview');
            });
        }
        // The words beside a slider follow it while it moves; the draft changes when it is let go.
        $('furSpread').addEventListener('input', () => { $('furSpreadText').textContent = spreadWords(Number($('furSpread').value)); });
        $('furVary').addEventListener('input', () => { $('furVaryText').textContent = varyWords(Number($('furVary').value)); });
        $('furLift').addEventListener('input', () => { $('furLiftText').textContent = liftWords(Number($('furLift').value)); });
        $('furDensitySlide').addEventListener('input', () => {
            const density = toDensity(Number($('furDensitySlide').value));
            $('furDensity').value = density;
            $('furDensitySlide').setAttribute('aria-valuetext', densityWords(density));
        });
        $('furDensitySlide').addEventListener('change', () => {
            const again = visible;
            invalidate(again);
            current().density = toDensity(Number($('furDensitySlide').value));
            render();
            if (again) run('preview');
        });
        $('furView').addEventListener('change', () => { if (visible && preview) draw(preview); });
        // A chip picks the area to change and to paint: painting goes on, with that area's colour.
        $('furAreas').addEventListener('click', e => {
            const b = e.target.closest?.('button[data-index]');
            if (!b || b.disabled) return;
            selected = Number(b.dataset.index);
            render();
            pushBrush();
        });
        $('furAreas').addEventListener('keydown', e => {
            const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            if (!step || !areas.length) return;
            e.preventDefault();
            selected = (selected + step + areas.length) % areas.length;
            render();
            pushBrush();
            $('furAreas').children[selected]?.focus();
        });
        $('furBrushSize').addEventListener('input', () => setBrushSize($('furBrushSize').value));
        $('furBrushSize').addEventListener('change', () => {
            try { localStorage.setItem('meshwright.furBrushSize', String(brushSize)); } catch (e) { /* no storage */ }
        });
        $('furOn').addEventListener('click', e => {
            const b = e.target.closest?.('button[data-slot]');
            const slot = Number(b?.dataset.slot);
            if (!b || b.disabled || slot < 0) return;
            const again = visible;
            invalidate(again);
            const a = current();
            if (slot) a.only = { filament: slot };
            else delete a.only;
            render();
            pushBrush();
            if (again) run('preview');
        });
        // Grow fur on all of the chosen colour. The fill is the area's own: strokes made before or
        // after add to it, and the chips go back to Any colour, so painting can add anywhere.
        $('furFill').addEventListener('click', () => {
            const a = current();
            const slot = onSlot(a);
            if ($('furFill').disabled || slot < 1) return;
            invalidate(true);
            chosen(a);
            a.fill = { filament: slot };
            delete a.only;
            a.side = a.strokes.length ? 'brush' : 'colour';
            render();
            pushBrush();
            run('preview');
        });
        $('furBannerStop').addEventListener('click', stop);
        // [ and ] and Shift + mouse wheel, while this brush is on (the colour brush has its own).
        document.addEventListener('keydown', e => {
            if ((e.key !== '[' && e.key !== ']') || e.ctrlKey || e.altKey || e.metaKey) return;
            const target = e.target;
            if (target && (target.isContentEditable || /^(TEXTAREA|SELECT)$/.test(target.tagName)
                || (target.tagName === 'INPUT' && !/^(range|radio|checkbox|button)$/.test(target.type)))) return;
            if (stepBrushSize(e.key === ']' ? 1 : -1)) e.preventDefault();
        });
        $('dropZone')?.addEventListener('wheel', e => {
            if (!e.shiftKey || !painting()) return;
            const delta = e.deltaY || e.deltaX;
            if (!delta) return;
            e.preventDefault();
            e.stopPropagation();
            stepBrushSize(delta < 0 ? 1 : -1);
        }, { capture: true, passive: false });
        setBrushSize(brushSize);
        $('furAdd').addEventListener('click', () => {
            invalidate();
            stop();
            selected = areas.push(fresh()) - 1;
            render();
        });
        $('furRemove').addEventListener('click', () => {
            const again = visible && areas.length > 1;
            invalidate(again);
            areas.splice(selected, 1);
            selected = Math.max(0, Math.min(selected, areas.length - 1));
            if (!areas.length) stop();
            render();
            pushBrush();
            if (again) run('preview');
        });
        $('furFold').addEventListener('toggle', () => {
            if (!$('furFold').open) { stop(); invalidate(); again = false; }
            render();
        });
        $('selUnit').addEventListener('change', () => { invalidate(); stop(); });
        $('furBrush').addEventListener('click', start);
        $('furUndo').addEventListener('click', () => {
            const a = current();
            a.strokes.pop();
            // The last stroke taken back from a fill leaves the fill.
            if (!a.strokes.length && a.fill) a.side = 'colour';
            const again = a.strokes.length > 0 || !!a.fill;
            invalidate(again);
            render();
            if (again) run('preview');
        });
        // A second click while the same draft is being placed is not a second preview.
        $('furPreview').addEventListener('click', () => {
            if (visible) invalidate();
            else if (!(previewing && previewToken === revision)) return run('preview');
        });
        $('furSave').addEventListener('click', () => run('save'));
        $('furSlicerFold').addEventListener('toggle', () => { if ($('furSlicerFold').open) loadSlicers(); });
        $('furSlicer').addEventListener('change', () => { hideSettings(); slicerNote(''); });
        $('furSlicerShow').addEventListener('click', () => slicerSettings(false));
        $('furSlicerSave').addEventListener('click', () => slicerSettings(true));
        $('furApply').addEventListener('click', () => run('apply'));
        document.addEventListener('keydown', e => { if (e.key === 'Escape' && painting()) stop(); });
        render();
    });
    /* ---------- what the slicer must be told (engine/fur_slicer.py) ---------- */
    const SLICER_KEY = 'meshwright.furSlicer';
    let slicersAsked = false, shownFor = null, asking = false;
    const slicerNote = text => { $('furSlicerNote').textContent = text; };

    async function loadSlicers() {
        const api = window.pywebview?.api;
        if (slicersAsked || !api?.list_slicers) return;
        slicersAsked = true;
        let res = null;
        try { res = await api.list_slicers(); } catch { /* none found: set by hand */ }
        const sel = $('furSlicer');
        const fdm = (res?.slicers || []).filter(s => s.kind === 'fdm');
        sel.innerHTML = '';
        for (const s of fdm) sel.add(new Option(s.name, s.id));
        sel.add(new Option(fdm.length ? t('fur.slicer.another') : t('fur.slicer.mine'), ''));
        let kept = null;
        try { kept = localStorage.getItem(SLICER_KEY); } catch { /* not kept */ }
        if (kept !== null && [...sel.options].some(o => o.value === kept)) sel.value = kept;
        else sel.value = fdm.length ? fdm[0].id : '';
    }

    function hideSettings() {
        shownFor = null;
        $('furSlicerRows').classList.add('hidden');
        $('furSlicerNotes').classList.add('hidden');
        $('furSlicerSave').disabled = true;
    }

    function showSettings(res) {
        const rows = $('furSlicerRows'), notes = $('furSlicerNotes');
        rows.innerHTML = '';
        notes.innerHTML = '';
        for (const r of res.rows || []) {
            const dt = document.createElement('dt');
            dt.textContent = r.label;
            const dd = document.createElement('dd');
            const value = r.value === '1' && !r.unit ? t('fur.slicer.on') : r.value === '0' && !r.unit ? t('fur.slicer.off') : r.unit === 'mm' ? t('format.mm', { value: local(r.value) }) : r.value + (r.unit ? ' ' + r.unit : '');
            const strong = document.createElement('strong');
            strong.textContent = value;
            const why = document.createElement('span');
            why.className = 'fur-settings-why';
            why.textContent = r.why;
            dd.append(strong, why);
            rows.append(dt, dd);
        }
        for (const n of res.notes || []) {
            const li = document.createElement('li');
            li.textContent = n;
            notes.append(li);
        }
        rows.classList.toggle('hidden', !(res.rows || []).length);
        notes.classList.toggle('hidden', !(res.notes || []).length);
        $('furSlicerSave').disabled = !res.preset || !!res.conflict;
        shownFor = revision;
        const where = res.slicer;
        const said = () => (res.preset
            ? (where ? t('fur.slicer.save_for', { where }) : t('fur.slicer.save_yours'))
            : (where ? t('fur.slicer.set_in', { where }) : t('fur.slicer.set_yours')));
        slicerNote(res.conflict || ((res.rows || []).length ? said() : t('fur.slicer.none_needed')));
    }

    async function slicerSettings(save) {
        if (asking || busy) return;
        const empty = areas.find(a => a.side === 'brush' && !a.strokes.length);
        if (empty) { slicerNote(unpainted(empty)); return; }
        const list = recipe();
        if (!list.length) { slicerNote(t('fur.slicer.add_first')); return; }
        const api = window.pywebview?.api;
        if (!api?.fur_slicer_settings) return;
        const slicer = $('furSlicer').value;
        try { localStorage.setItem(SLICER_KEY, slicer); } catch { /* not kept */ }
        const token = revision;
        asking = true;
        $('furSlicerShow').disabled = $('furSlicerSave').disabled = true;
        slicerNote(save ? t('fur.slicer.looking') : t('fur.slicer.working'));
        try {
            if (save) {
                const printer = window.meshwrightPrinter?.current?.();
                const res = await api.export_fur_settings(list, unit(), slicer, printer?.id || '');
                if (res?.canceled) { slicerNote(''); return; }
                if (!res?.success) { slicerNote(res?.error || t('fur.slicer.save_failed')); return; }
                slicerNote(t('fur.slicer.saved', { path: res.output_path }) + ' ' + (res.steps || []).join(' '));
            } else {
                const res = await api.fur_slicer_settings(list, unit(), slicer);
                if (revision !== token) return;
                if (!res?.success) { hideSettings(); slicerNote(res?.error || t('fur.slicer.failed')); return; }
                showSettings(res);
            }
        } catch (err) {
            slicerNote(err.message || t('fur.slicer.failed'));
        } finally {
            asking = false;
            $('furSlicerShow').disabled = !areas.length;
            // After a save, Save is ready again for the settings still shown (a show set it itself).
            if (save) $('furSlicerSave').disabled = shownFor !== revision;
        }
    }

    window.meshwrightFur = { refresh, snapshot, restore, applied: () => applied, stopBrush: stop,
        // Pure helpers, for tests/test_fur_logic.cjs.
        logic: { toDensity, toSlider, SLIDER_MAX, densityWords, countWords, liftWords, clean, engineDefaults,
            DENSITY, HAIR_DENSITY, STRAND_LIMIT } };
})();
