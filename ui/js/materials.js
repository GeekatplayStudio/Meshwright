/*
 * Skins and inside, in Surface & colour: the model printed in different filaments from its
 * outside to its inside (engine/material_areas.py, through material_preview and
 * export_materials). One to six skins, each with its thickness, then the inside; the first
 * skin can be added on the outside instead, so the model grows by it.
 *
 * "Show the parts" asks how much of the model each part is and draws them cut open in the
 * view. "Save 3MF" writes them as one object, each part with its filament. Neither
 * changes the model.
 *
 * The person types every thickness and says which filament prints what: nothing here
 * chooses for them, and nothing changes what they typed. Infill and nozzle size are notes:
 * a slicer drops them from a file that does not bring its own printer settings, so the
 * card repeats them as things to set there.
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_materials_logic.cjs).
 *
 * Exposes window.meshwrightMaterials = { logic, refresh }.
 */
(function () {
    'use strict';

    // engine/material_areas.py: what it takes, its materials, and the colours parts start with.
    const SKIN = { min: 0.6, max: 10, fallback: 2 };
    const FILAMENT = { min: 1, max: 32 };
    const MAX_SKINS = 6;
    const MATERIALS = ['PLA', 'PETG', 'ABS', 'ASA', 'TPU', 'PA', 'PC', 'Other'];
    const NOZZLES = [0.2, 0.4, 0.6, 0.8];
    const COLOURS = ['#4FA3C7', '#E08A3C', '#7DB46C', '#C66B9E', '#D9C24E', '#8C7BD1', '#B9BEC6'];
    const TOLERANCE = 0.06;               // the thinnest place may be this share under the thickness asked for
    const UNITS = ['mm', 'cm', 'in'];

    const trim = text => text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
    const group = (n, digits = 0) => (window.meshwrightI18n ? window.meshwrightI18n.number(n, digits)
        : Number(n).toLocaleString('en-GB', { minimumFractionDigits: digits, maximumFractionDigits: digits }));
    const empty = value => value == null || String(value).trim() === '';
    /* The engine's part names ('Coat', 'Skin', 'Skin 2', 'Inside') stay the names in the
       code; these are the words shown for them. `form`: 'part' as a name, 'of' inside a
       sentence ("for the skin"), 'acc' as what is acted on ("Remove the skin"). */
    const partKey = name => (name === 'Inside' ? 'inside' : name === 'Coat' ? 'coat' : name === 'Skin' ? 'skin'
        : /^Skin \d+$/.test(String(name)) ? 'skin_n' : '');
    const say = (name, form) => {
        const key = partKey(name);
        return key ? window.t(`materials.${form}.${key}`, { n: String(name).replace(/^Skin /, '') }) : String(name);
    };
    const label = name => say(name, 'part');
    const inSentence = name => say(name, 'of');

    const logic = {
        SKIN, FILAMENT, MAX_SKINS, MATERIALS, NOZZLES, COLOURS,

        /* A number typed in a box: '' and anything not a number are NaN; a comma is a point. */
        parse(text) {
            if (typeof text === 'number') return text;
            const t = String(text == null ? '' : text).trim().replace(',', '.');
            return t === '' ? NaN : Number(t);
        },

        mm(v) { return trim(Number(v).toFixed(2)); },

        unit(value) { return UNITS.includes(value) ? value : 'mm'; },

        /* One of MATERIALS, or '' when the person has not said. */
        material(value) { return MATERIALS.includes(value) ? value : ''; },

        nozzle(value) { return NOZZLES.includes(Number(value)) ? Number(value) : null; },

        colour(value, place) {
            return /^#[0-9a-f]{6}$/i.test(String(value || '')) ? String(value).toUpperCase() : COLOURS[place % COLOURS.length];
        },

        /* The parts' names from the outside in, as the engine names them: `skins` of them and the inside. */
        names(skins, outside) {
            const coats = outside ? 1 : 0;
            const out = [];
            for (let k = 0; k < skins; k++) out.push(k < coats ? 'Coat' : skins - coats === 1 ? 'Skin' : `Skin ${k + 1 - coats}`);
            return out.concat('Inside');
        },

        /* A row's boxes as a part for the engine: {ok, value, error}. `mm` is left out for the inside.
           An empty thickness is the usual, an empty filament number its place from the outside. */
        part(row, name, place) {
            const r = row || {}, of = inSentence(name), value = {};
            const bad = error => ({ ok: false, value: null, error });
            if (name !== 'Inside') {
                const mm = empty(r.mm) ? SKIN.fallback : logic.parse(r.mm);
                if (!(mm >= SKIN.min - 1e-9 && mm <= SKIN.max + 1e-9)) {
                    return bad(window.t('materials.error.thickness', { part: of, min: SKIN.min, max: SKIN.max }));
                }
                value.mm = Math.round(mm * 100) / 100;
            }
            const filament = empty(r.filament) ? place + 1 : logic.parse(r.filament);
            if (!Number.isInteger(filament) || filament < FILAMENT.min || filament > FILAMENT.max) {
                return bad(window.t('materials.error.filament', { part: of, min: FILAMENT.min, max: FILAMENT.max }));
            }
            value.filament = filament;
            value.material = logic.material(r.material);
            value.colour = logic.colour(r.colour, place);
            value.nozzle_mm = logic.nozzle(r.nozzle_mm);
            value.infill = empty(r.infill) ? null : logic.parse(r.infill);
            if (value.infill !== null && !(value.infill >= 0 && value.infill <= 100)) return bad(window.t('materials.error.infill', { part: of }));
            return { ok: true, value, error: '' };
        },

        /* What material_preview and export_materials are sent first: {ok, args: [skins, inside,
           add_outside], names} or {ok: false, error}. */
        parts({ skins = [{}], inside = {}, outside = false } = {}) {
            const names = logic.names(skins.length, outside);
            const read = [...skins, inside].map((row, k) => logic.part(row, names[k], k));
            const wrong = read.find(r => !r.ok);
            if (wrong) return { ok: false, error: wrong.error };
            const values = read.map(r => r.value);
            return { ok: true, args: [values.slice(0, -1), values[values.length - 1], !!outside], names };
        },

        previewArgs(choice, unit) {
            const p = logic.parts(choice);
            return p.ok ? { ok: true, args: [...p.args, logic.unit(unit), true] } : p;
        },

        exportArgs(choice, unit, align) {
            const p = logic.parts(choice);
            return p.ok ? { ok: true, args: [...p.args, logic.unit(unit), !!align] } : p;
        },

        /* The note under the hint when the chosen printer cannot print it as it is set, or ''. */
        printerNote({ technology = '', holds = 0, filaments = [1, 2] } = {}) {
            if (String(technology).toLowerCase() === 'resin') {
                return window.t('materials.printer.resin');
            }
            const n = Number(holds) || 0;
            const used = new Set(filaments.map(Number).filter(Number.isFinite));
            if (n === 1 && used.size > 1) {
                return window.t('materials.printer.one');
            }
            const most = Math.max(0, ...used);
            if (n > 1 && most > n) return window.t('materials.printer.too_few', { count: n, most });
            return '';
        },

        /* What the engine found: {lines, warnings, nothing, status}. */
        summary(m) {
            const r = m || {};
            const parts = Array.isArray(r.parts) ? r.parts : [];
            const lines = parts.filter(p => p.made).map(p => window.t('materials.line', { name: label(p.name),
                cm3: p.cm3 < 0.05 ? window.t('materials.under_cm3') : group(p.cm3, 1),
                share: p.share < 0.005 ? window.t('materials.under_share') : p.share > 0.995 && p.share < 1 ? window.t('materials.over_share') : Math.round(p.share * 100) }));
            if (r.add_outside && parts.length) lines.push(window.t('materials.coat_bigger', { mm: logic.mm(parts[0].mm * 2) }));
            if (Number(r.pieces) > 1) lines.push(window.t('materials.inside_places', { count: Number(r.pieces) }));
            if (Number(r.buried) > 0) lines.push(window.t('materials.buried', { count: Number(r.buried) }));
            if (r.painted) lines.push(window.t('materials.painted'));
            const warnings = [];
            if (r.note) warnings.push(r.note);
            if (Number(r.closed) > 0) warnings.push(window.t('materials.closed'));
            for (const p of parts) {
                if (p.made && p.mm && p.thinnest_mm && p.thinnest_mm < p.mm * (1 - TOLERANCE)) {
                    warnings.push(window.t('materials.thinnest', { part: inSentence(p.name), thin: logic.mm(p.thinnest_mm), mm: logic.mm(p.mm) }));
                }
            }
            if (Number(r.overlap_cm3) > 0) lines.push(window.t('materials.overlap'));
            if (r.overlap_unknown) warnings.push(window.t('materials.overlap_unknown'));
            for (const d of r.doubts || []) warnings.push(String(d));
            return { lines, warnings, nothing: r.can_save === false ? r.note || window.t('materials.nothing') : '',
                status: r.can_save === false ? r.note : window.t('materials.shown') };
        },

        /* What is said once the file is saved: {lines, steps, status}. */
        saved(res) {
            const r = res || {};
            const parts = (r.parts || []).map(p => window.t('materials.saved_part', { name: label(p.name), filament: p.filament })).join('. ');
            const file = r.filename || window.t('materials.the_3mf');
            return { lines: [window.t('materials.saved_line', { file })].concat(parts ? [`${parts}.`] : []),
                steps: Array.isArray(r.advice) ? r.advice.map(String) : [], status: window.t('materials.saved_status', { file }) };
        },

        errorText(res, fallback) {
            const e = res && typeof res === 'object' ? res.error : '';
            return e ? String(e) : fallback;
        },

        /* A row kept as text for its boxes; what is not one is left empty. */
        cleanRow(row, name, place) {
            const r = row && typeof row === 'object' ? row : {};
            const ok = field => logic.part({ [field]: r[field] }, name, place).ok && !empty(r[field]);
            return {
                mm: name === 'Inside' ? '' : ok('mm') ? logic.mm(logic.parse(r.mm)) : String(SKIN.fallback),
                filament: String(ok('filament') ? logic.parse(r.filament) : place + 1),
                material: logic.material(r.material), nozzle_mm: logic.nozzle(r.nozzle_mm) || '',
                infill: ok('infill') ? logic.mm(logic.parse(r.infill)) : '', colour: logic.colour(r.colour, place),
            };
        },

        /* What is remembered between visits. */
        cleanPrefs(saved) {
            const s = saved && typeof saved === 'object' ? saved : {};
            const rows = Array.isArray(s.skins) && s.skins.length ? s.skins.slice(0, MAX_SKINS) : [{}];
            return { outside: s.outside === true,
                skins: rows.map((r, k) => logic.cleanRow(r, 'Skin', k)), inside: logic.cleanRow(s.inside, 'Inside', rows.length) };
        },

        /* A new skin, added between the last skin and the inside: a filament number and a colour not in use yet. */
        newSkin(choice) {
            const rows = [...choice.skins, choice.inside];
            const used = new Set(rows.map(r => Number(r.filament))), colours = new Set(rows.map(r => r.colour));
            let filament = 1;
            while (used.has(filament) && filament < FILAMENT.max) filament += 1;
            return { ...logic.cleanRow({}, 'Skin', 0), filament: String(filament),
                colour: COLOURS.find(c => !colours.has(c)) || COLOURS[0] };
        },

        /* Which model, shape and unit an answer is about: a filament or a colour changes neither. */
        key({ model = '', skins = [], outside = false, unit = 'mm' } = {}) {
            return [model, outside ? 'out' : 'in', ...skins.map(s => (empty(s.mm) ? SKIN.fallback : logic.parse(s.mm))), logic.unit(unit)].join('|');
        },
    };

    const missingText = () => window.t('materials.missing');

    /* ================================================================ the card */
    if (typeof document === 'undefined') {
        window.meshwrightMaterials = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const REMEMBER = 'meshwright.materials';

    function bridge(name) {
        const a = window.pywebview && window.pywebview.api;
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    const el = (tag, cls, text) => {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text != null) node.textContent = text;
        return node;
    };

    let choice = logic.cleanPrefs(null);      // {outside, skins: [row], inside: row}: what the boxes say, as text
    let controls = [];                        // every box and button in the rows, for shutting them while working
    let removes = [];                         // the rows' Remove buttons, in order
    let busy = '';                            // '', 'preview' or 'save'
    let shown = null;                         // {kind: 'preview' | 'saved', key, nothing}: what the result box says
    let drawn = '';                           // what the parts in the view are about, or '' when they are not shown
    let errorFor = '';                        // what the error box is about

    const hasModel = () => !!app().hasModel;
    const unitNow = () => logic.unit($('selUnit') ? $('selUnit').value : 'mm');

    function modelKey() {
        const tabs = window.meshwrightTabs;
        return `${tabs && tabs.active ? tabs.active : ''}#${$('stateBadge') ? $('stateBadge').textContent : ''}`;
    }

    const keyNow = () => logic.key({ model: modelKey(), skins: choice.skins, outside: choice.outside, unit: unitNow() });

    function savePrefs() {
        try { localStorage.setItem(REMEMBER, JSON.stringify(logic.cleanPrefs(choice))); } catch { /* a preference, not a requirement */ }
    }

    /* ---------- the rows ---------- */
    /* One labelled box. `name` is the part's, so a screen reader hears "Skin 1: Infill (%)". */
    function field(row, key, label, name, node) {
        const wrap = el('label', 'materials-field');
        wrap.appendChild(el('span', null, label));
        node.value = row[key];
        node.setAttribute('aria-label', `${name}: ${label}`);
        node.dataset.field = key;
        node.addEventListener('input', () => { row[key] = node.value; if (key === 'mm') render(); });
        node.addEventListener('change', () => { row[key] = node.value; changed(key); });
        controls.push(node);
        wrap.appendChild(node);
        return wrap;
    }

    function number(min, max, step, hint) {
        const n = el('input');
        n.type = 'number';
        n.min = min; n.max = max; n.step = step;
        if (hint) n.placeholder = hint;
        return n;
    }

    /* A number box drops a comma ("3,5" becomes 35), so this one takes text; logic.parse reads both. */
    function decimal(hint) {
        const n = el('input');
        n.type = 'text';
        n.inputMode = 'decimal';
        n.placeholder = hint;
        return n;
    }

    function select(options) {
        const n = el('select');
        for (const [value, text] of options) {
            const o = el('option', null, text);
            o.value = value;
            n.appendChild(o);
        }
        return n;
    }

    function rowFor(row, name, place) {
        const box = el('div', 'materials-part');
        const head = el('div', 'materials-head');
        const colour = el('input', 'materials-colour');
        colour.type = 'color';
        colour.value = row.colour.toLowerCase();
        colour.title = window.t('materials.colour_tip');
        colour.setAttribute('aria-label', window.t('materials.colour_aria', { name: label(name) }));
        colour.addEventListener('change', () => { row.colour = logic.colour(colour.value, place); changed('colour'); });
        controls.push(colour);
        head.appendChild(colour);
        head.appendChild(el('strong', null, label(name)));
        if (name === 'Inside') head.appendChild(el('span', 'materials-rest', window.t('materials.all_the_rest')));
        else if (choice.skins.length > 1) {
            const remove = el('button', 'link materials-remove', window.t('materials.remove'));
            remove.type = 'button';
            remove.setAttribute('aria-label', window.t('materials.remove_aria', { part: say(name, 'acc') }));
            remove.addEventListener('click', () => {
                choice.skins.splice(place, 1);
                rebuild();
                // The button pressed is gone with its row: the keyboard goes on from the one in its place.
                (removes[Math.min(place, removes.length - 1)] || $('btnMaterialsAdd')).focus();
            });
            controls.push(remove);
            removes.push(remove);
            head.appendChild(remove);
        }
        box.appendChild(head);
        const grid = el('div', 'materials-grid');
        const shown = label(name);
        if (name !== 'Inside') grid.appendChild(field(row, 'mm', window.t('materials.field.thickness'), shown, decimal(String(SKIN.fallback))));
        grid.appendChild(field(row, 'material', window.t('materials.field.material'), shown,
            select([['', window.t('materials.field.not_said')], ...MATERIALS.map(m => [m, m === 'Other' ? window.t('materials.field.other') : m])])));
        grid.appendChild(field(row, 'filament', window.t('materials.field.filament'), shown, number(FILAMENT.min, FILAMENT.max, 1)));
        grid.appendChild(field(row, 'infill', window.t('materials.field.infill'), shown, number(0, 100, 5, window.t('materials.field.slicer'))));
        grid.appendChild(field(row, 'nozzle_mm', window.t('materials.field.nozzle'), shown, select([['', window.t('materials.field.any')], ...NOZZLES.map(n => [n, String(n)])])));
        box.appendChild(grid);
        return box;
    }

    function rebuild() {
        controls = [];
        removes = [];
        const names = logic.names(choice.skins.length, choice.outside);
        $('materialsParts').replaceChildren(...[...choice.skins, choice.inside].map((row, k) => rowFor(row, names[k], k)));
        savePrefs();
        render();
    }

    /* A box was left with something new in it. */
    function changed(key) {
        savePrefs();
        clearError();
        if (shown && shown.kind === 'saved') clearResult();     // it was about the choices as they were
        if (key === 'colour' && drawn && window.viewer.colourParts) {
            window.viewer.colourParts([...choice.skins, choice.inside].map(r => r.colour));
        }
        render();
    }

    function setOutside(on) {
        if (choice.outside === on) return;
        choice.outside = on;
        rebuild();
    }

    /* ---------- what is shown ---------- */
    function clearResult() {
        $('materialsResult').replaceChildren();
        $('materialsResult').classList.add('hidden');
        shown = null;
    }

    function clearError() {
        $('materialsError').replaceChildren();
        $('materialsError').classList.add('hidden');
        errorFor = '';
    }

    function hideParts() {
        drawn = '';
        const v = window.viewer;
        if (v && typeof v.hideParts === 'function') v.hideParts();
    }

    function render() {
        if (!$('cardMaterials')) return;
        const key = keyNow();
        if (shown && shown.key !== key) clearResult();
        if (drawn && (!hasModel() || drawn !== key)) hideParts();
        if (errorFor && errorFor !== key) clearError();

        const can = hasModel() && !!bridge('export_materials');
        controls.forEach(c => { c.disabled = !can || !!busy; });
        for (const [id, on] of [['btnMaterialsWithin', !choice.outside], ['btnMaterialsOutside', choice.outside]]) {
            $(id).disabled = !can || !!busy;
            $(id).classList.toggle('active', on);
            $(id).setAttribute('aria-checked', on ? 'true' : 'false');
            $(id).tabIndex = on ? 0 : -1;
        }
        $('materialsWhereHint').textContent = choice.outside
            ? window.t('materials.where.outside')
            : window.t('materials.where.within');
        $('btnMaterialsAdd').disabled = !can || !!busy || choice.skins.length >= MAX_SKINS;

        const p = (window.meshwrightPrinter && window.meshwrightPrinter.current ? window.meshwrightPrinter.current() : null) || {};
        const note = logic.printerNote({ technology: p.technology, holds: p.holds,
            filaments: [...choice.skins, choice.inside].map((r, k) => (empty(r.filament) ? k + 1 : logic.parse(r.filament))) });
        $('materialsPrinterNote').textContent = note;
        $('materialsPrinterNote').classList.toggle('hidden', !note);

        const state = !hasModel() ? window.t('materials.open_first') : bridge('export_materials') ? '' : missingText();
        $('materialsState').textContent = state;
        $('materialsState').classList.toggle('hidden', !state);

        const nothing = shown ? shown.nothing : '';
        $('btnMaterialsShow').disabled = !can || !!busy;
        $('btnMaterialsShow').textContent = busy === 'preview' ? window.t('materials.finding') : drawn ? window.t('materials.hide') : window.t('materials.show');
        $('btnMaterialsShow').setAttribute('aria-pressed', drawn ? 'true' : 'false');
        $('btnMaterialsShow').classList.toggle('active', !!drawn);
        $('btnMaterialsSave').disabled = !can || !!busy || !!nothing;
        $('btnMaterialsSave').textContent = busy === 'save' ? window.t('materials.saving') : window.t('materials.save');
        $('btnMaterialsSave').title = nothing || window.t('materials.save_tip');
    }

    /* The engine's refusals that Repair puts right (engine/material_areas.py _WHY), by their
       code: the words are in the person's language, so they are not read. */
    const REPAIR_FIRST = new Set(['engine.materials.why.open', 'engine.materials.why.inside_out']);

    function showError(message, code) {
        const box = $('materialsError');
        box.replaceChildren(el('span', null, message));
        if (REPAIR_FIRST.has(String(code || '')) && $('btnRepair')) {
            const b = el('button', 'btn small', window.t('materials.go_repair'));
            b.type = 'button';
            b.addEventListener('click', () => {
                const card = $('cardRepair');
                const fold = card && card.querySelector(':scope > details');
                if (fold) fold.open = true;
                if (window.meshwrightPanel && window.meshwrightPanel.reveal) window.meshwrightPanel.reveal($('btnRepair'));
                $('btnRepair').scrollIntoView({ behavior: 'smooth', block: 'center' });
            });
            const row = el('div', 'cut-error-act');
            row.appendChild(b);
            box.appendChild(row);
        }
        box.classList.remove('hidden');
        errorFor = keyNow();
        setStatus(message, 'error', 9000);
    }

    function noteBox(title, items) {
        const n = el('div', 'print-doubt cut-result-note');
        n.appendChild(el('strong', null, title));
        const list = el('ul', 'materials-steps');
        items.forEach(item => list.appendChild(el('li', null, item)));
        n.appendChild(list);
        return n;
    }

    function showResult(said, kind, key) {
        const box = $('materialsResult');
        box.replaceChildren(...said.lines.map(line => el('div', 'cut-result-line', line)));
        if (said.warnings && said.warnings.length) box.appendChild(noteBox(window.t('materials.check_this'), said.warnings));
        if (said.steps && said.steps.length) box.appendChild(noteBox(window.t('materials.then_slicer'), said.steps));
        box.classList.remove('hidden');
        shown = { kind, key, nothing: said.nothing || '' };
        if (window.meshwrightPanel && window.meshwrightPanel.reveal) window.meshwrightPanel.reveal(box);
        box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    /* ---------- asking the engine ---------- */
    /* Calls the engine with the card shut to other presses. null: the answer is not wanted any more. */
    async function ask(kind, name, args, key, failed) {
        busy = kind;
        render();
        let res = null;
        try {
            res = await bridge(name)(...args);
        } catch (e) {
            res = { success: false, error: `${failed} ${e && e.message ? e.message : e}` };
        } finally {
            busy = '';
            render();
        }
        if (res && (res.stale || res.canceled)) { setStatus('', 'ok'); return null; }
        if (!res || !res.success) {
            if (keyNow() === key) showError(logic.errorText(res, failed), res && res.error_code);
            return null;
        }
        return res;
    }

    async function showParts() {
        if (busy || !hasModel()) return;
        if (!bridge('material_preview')) { showError(missingText()); return; }
        const v = logic.previewArgs(choice, unitNow());
        clearError();
        clearResult();
        if (!v.ok) { showError(v.error); return; }
        const key = keyNow();
        setStatus(window.t('materials.finding'));
        const res = await ask('preview', 'material_preview', v.args, key, window.t('materials.error.find'));
        if (!res) return;
        if (keyNow() !== key) { setStatus('', 'ok'); return; }      // the model or a thickness moved on meanwhile
        const said = logic.summary(res.materials);
        const view = window.viewer;
        if (res.shape && view && typeof view.showParts === 'function'
            && view.showParts(res.shape, () => { drawn = ''; render(); })) drawn = key;
        showResult(said, 'preview', key);
        render();
        setStatus(said.status, said.nothing ? 'rejected' : 'ok', 6000);
    }

    async function save() {
        if (busy || !hasModel()) return;
        if (!bridge('export_materials')) { showError(missingText()); return; }
        const v = logic.exportArgs(choice, unitNow(), $('chkAlign') ? $('chkAlign').checked : true);
        clearError();
        if (!v.ok) { showError(v.error); return; }
        const key = keyNow();
        const res = await ask('save', 'export_materials', v.args, key, window.t('materials.error.save'));
        if (!res) return;
        const said = logic.saved(res);
        if (keyNow() === key) {
            const more = logic.summary(res.materials);
            showResult({ ...said, lines: said.lines.concat(more.lines), warnings: more.warnings }, 'saved', key);
            render();
        }
        setStatus(said.status, 'ok', 6000);
    }

    /* Every model result (load, undo, any edit, a turn, a tab shown) and a model closed (null). */
    function refresh() { render(); }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardMaterials')) return;
        let saved = null;
        try { saved = JSON.parse(localStorage.getItem(REMEMBER) || 'null'); } catch { /* no memory, no matter */ }
        choice = logic.cleanPrefs(saved);

        $('btnMaterialsWithin').addEventListener('click', () => setOutside(false));
        $('btnMaterialsOutside').addEventListener('click', () => setOutside(true));
        $('materialsWhere').addEventListener('keydown', e => {
            if (!['ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp'].includes(e.key)) return;
            e.preventDefault();
            setOutside(!choice.outside);
            $(choice.outside ? 'btnMaterialsOutside' : 'btnMaterialsWithin').focus();
        });
        $('btnMaterialsAdd').addEventListener('click', () => {
            if (choice.skins.length >= MAX_SKINS) return;
            choice.skins.push(logic.newSkin(choice));
            rebuild();
        });
        $('btnMaterialsShow').addEventListener('click', () => {
            if (busy) return;
            if (drawn) { hideParts(); render(); } else showParts();
        });
        $('btnMaterialsSave').addEventListener('click', save);
        // Shut, the card cannot say why the model is cut open.
        $('materialsFold').addEventListener('toggle', () => { if (!$('materialsFold').open && drawn) hideParts(); render(); });
        if ($('selUnit')) $('selUnit').addEventListener('change', render);
        if ($('stateBadge') && typeof MutationObserver === 'function') {
            new MutationObserver(render).observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
        document.addEventListener('meshwright:printer', render);
        rebuild();
    });

    window.meshwrightMaterials = { logic, refresh };
})();
