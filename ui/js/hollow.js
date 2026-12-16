/*
 * Hollow, in Fix & shape: the model hollowed for a resin printer, leaving a skin of
 * resin all round and drain holes so the liquid resin inside can run out
 * (engine/hollow.py, through hollow_preview, hollow_model and add_drain_hole).
 *
 * "Work out saving" asks what hollowing would save and changes nothing. "Hollow" does
 * it, holes and plugs included, as one Undo step. Once the model is hollow, "Add a
 * drain hole" turns the next clicks on the model into holes, each its own Undo step,
 * until it is pressed again or Esc is.
 *
 * Whether the model on screen is hollow is the engine's rule (MeshService
 * _hollowed_already): looking back from the step on screen, a hollowing comes before
 * the file was opened again. The `operation` a model result carries settles it when it
 * can (a hollowing or a drain hole: yes; the file opened: no); any other step is looked
 * up in the list of steps (list_states).
 *
 * The click is turned into the engine's coordinates by the viewer: viewer.modelPointAt
 * (the brush's ray, through viewer.toModel, the same conversion paint strokes use).
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_hollow_logic.cjs).
 *
 * Exposes window.meshwrightHollow = { logic, refresh }.
 */
(function () {
    'use strict';

    // engine/hollow.py: the sizes it takes and its defaults.
    const WALL = { min: 1, max: 10, fallback: 2 };
    const DRAIN = { min: 1.5, max: 10, fallback: 3 };
    const HOLES = [1, 2];
    const HOLES_DEFAULT = 2;
    const WALL_TOLERANCE = 0.05;          // the thinnest wall may be this share under the one asked for
    const UNITS = ['mm', 'cm', 'in'];
    const RANGES = { wall: WALL, drain: DRAIN };
    const WHAT = { wall: 'a wall', drain: 'a drain hole size' };
    // Steps after which the model is hollow, and steps that start it afresh
    // (MeshService._hollowed_already).
    const HOLLOWING = new Set(['hollow', 'add_drain']);
    const FRESH = new Set(['load', 'revert', 'recover']);

    const trim = text => text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
    const round1 = v => Math.round(v * 10) / 10;
    const group = (n, digits = 0) => Number(n).toLocaleString('en-GB',
        { minimumFractionDigits: digits, maximumFractionDigits: digits });
    const plural = (n, one, many) => `${n} ${Number(n) === 1 ? one : (many || `${one}s`)}`;
    const costLogic = () => (typeof window !== 'undefined' && window.meshwrightCost && window.meshwrightCost.logic) || null;

    const logic = {
        WALL, DRAIN, HOLES, HOLES_DEFAULT,

        /* A number typed in a box: '' and anything not a number are NaN; a comma is a point. */
        parse(text) {
            if (typeof text === 'number') return text;
            const t = String(text == null ? '' : text).trim().replace(',', '.');
            return t === '' ? NaN : Number(t);
        },

        /* 'resin' or 'fdm' as Print check names it; '' when no printer is chosen. */
        technology(value) {
            const t = String(value || '').toLowerCase();
            return t === 'resin' ? 'resin' : t ? 'fdm' : '';
        },

        /* Export's "Model made in", made safe: mm, cm or in. */
        unit(value) {
            return UNITS.includes(value) ? value : 'mm';
        },

        /* Holes per hollow: 1 or 2 (2 unless 1 is asked for). */
        holes(value) {
            return Number(value) === 1 ? 1 : HOLES_DEFAULT;
        },

        /* The resin price Cost and time keeps (meshwright.cost perLitre): a number, 0 for none. */
        price(value) {
            const c = costLogic();
            if (c) return c.price(value);
            const n = logic.parse(value);
            return Number.isFinite(n) && n > 0 ? Math.min(100000, n) : 0;
        },

        /* A wall or drain hole box ('wall' or 'drain'): {ok, value, error}. Empty is the usual. */
        size(value, which) {
            const range = RANGES[which] || WALL;
            const what = WHAT[which] || 'a wall';
            if (value == null || (typeof value === 'string' && value.trim() === '')) {
                return { ok: true, value: range.fallback, error: '' };
            }
            const v = logic.parse(value);
            if (!Number.isFinite(v)) {
                return { ok: false, value: range.fallback, error: `Type ${what} in millimetres, from ${range.min} to ${range.max}.` };
            }
            if (v < range.min - 1e-9 || v > range.max + 1e-9) {
                return { ok: false, value: range.fallback, error: `Choose ${what} from ${range.min} to ${range.max} mm.` };
            }
            return { ok: true, value: round1(v), error: '' };
        },

        /* A box left: a number brought inside the range and tidied, or null to leave it as it is. */
        clampSize(value, which) {
            const range = RANGES[which] || WALL;
            const v = logic.parse(value);
            if (!Number.isFinite(v)) return null;
            return round1(Math.min(range.max, Math.max(range.min, v)));
        },

        /* What hollow_preview is sent: {ok, args: [wall_mm, scale_unit, price_per_litre,
           holes_per_cavity]} or {ok: false, error}. */
        previewArgs({ wall = '', unit = 'mm', price = 0, holes = HOLES_DEFAULT } = {}) {
            const w = logic.size(wall, 'wall');
            if (!w.ok) return { ok: false, error: w.error };
            return { ok: true, args: [w.value, logic.unit(unit), logic.price(price), logic.holes(holes)] };
        },

        /* What hollow_model is sent: {ok, args: [wall_mm, drain_mm, holes_per_cavity, plugs,
           scale_unit, price_per_litre]} or {ok: false, error}. */
        hollowArgs({ wall = '', drain = '', holes = HOLES_DEFAULT, plugs = false, unit = 'mm', price = 0 } = {}) {
            const w = logic.size(wall, 'wall');
            if (!w.ok) return { ok: false, error: w.error };
            const d = logic.size(drain, 'drain');
            if (!d.ok) return { ok: false, error: d.error };
            return { ok: true, args: [w.value, d.value, logic.holes(holes), !!plugs, logic.unit(unit), logic.price(price)] };
        },

        /* What add_drain_hole is sent for a click (`pick` from viewer.modelPointAt):
           {ok, args: [x, y, z, nx, ny, nz, drain_mm, plug, scale_unit]} or {ok: false, error}. */
        drainArgs(pick, { drain = '', plug = false, unit = 'mm' } = {}) {
            const p = pick && Array.isArray(pick.point) ? pick.point.map(Number) : [];
            const n = pick && Array.isArray(pick.normal) ? pick.normal.map(Number) : [];
            const finite = a => a.length === 3 && a.every(Number.isFinite);
            const length = finite(n) ? Math.hypot(n[0], n[1], n[2]) : 0;
            if (!finite(p) || !(length > 1e-9)) {
                return { ok: false, error: 'That click missed the model. Click on the model itself, where you want the hole.' };
            }
            const d = logic.size(drain, 'drain');
            if (!d.ok) return { ok: false, error: d.error };
            return { ok: true, args: [...p, ...n.map(c => c / length), d.value, !!plug, logic.unit(unit)] };
        },

        /* What a worked-out saving is about: the model state, and every setting that changes
           the answer. Another key and the saving shown no longer holds. */
        previewKey({ model = '', wall = '', unit = 'mm', holes = HOLES_DEFAULT, price = 0 } = {}) {
            const w = logic.size(wall, 'wall');
            return [model, w.ok ? w.value : `?${wall}`, logic.unit(unit), logic.holes(holes), logic.price(price)].join('|');
        },

        /* ---------- whether the model is hollow ---------- */
        /* From the step on screen alone: true (a hollowing or a drain hole), false (the
           file opened, reverted or recovered), or null (it cannot say). */
        hollowFromOperation(operation) {
            const op = String(operation || '');
            if (HOLLOWING.has(op)) return true;
            if (FRESH.has(op)) return false;
            return null;
        },

        /* From the list of steps up to the one on screen (list_states), as the engine
           decides it: looking back, a hollowing before the file was opened again. */
        hollowFromStates(states) {
            if (!Array.isArray(states)) return null;
            for (let i = states.length - 1; i >= 0; i--) {
                const op = String((states[i] && states[i].operation) || '');
                if (FRESH.has(op)) return false;
                if (op === 'hollow') return true;
            }
            return false;
        },

        /* ---------- what the card says ---------- */
        /* Beside the controls when the printer in Print check is not a resin printer. */
        printerNote(technology) {
            if (logic.technology(technology) !== 'fdm') return '';
            return 'Your printer in Print check prints with filament. Hollowing is for resin printers: for filament, '
                + 'the slicer already fills the inside with sparse infill. You can still hollow the model, '
                + 'for example to print it on a resin printer.';
        },

        /* The line above the buttons: {text, warn}. */
        stateLine({ hasModel = false, bridge = true, hollow = null, picking = false } = {}) {
            if (!hasModel) return { text: 'Open a model to hollow it.', warn: false };
            if (!bridge) return { text: MISSING_TEXT, warn: true };
            if (picking) {
                return { text: 'Click on the model where you want the hole. Each hole is one Undo step. '
                    + 'Press Esc or Done adding holes when you have finished.', warn: false };
            }
            if (hollow === true) {
                return { text: 'The model is hollow. To change the wall, Undo the hollowing and hollow it again. '
                    + 'To add another drain hole, press Add a drain hole.', warn: false };
            }
            return { text: '', warn: false };
        },

        /* The Hollow button: {label, title, disabled}. `nothing`: the saving worked out for
           these settings says there is nothing to hollow (its note). */
        hollowButton({ busy = '', hollow = null, nothing = '' } = {}) {
            if (busy === 'hollow') return { label: 'Hollowing…', title: 'Hollowing the model.', disabled: true };
            if (hollow === true) {
                return { label: 'Hollow', disabled: true,
                    title: 'The model is hollow already. To change the wall, Undo the hollowing and hollow it again.' };
            }
            if (nothing) return { label: 'Hollow', title: nothing, disabled: true };
            return { label: 'Hollow', disabled: !!busy,
                title: 'Hollows the model, with its drain holes. Undo puts it back solid.' };
        },

        previewLabel(busy) {
            return busy === 'preview' ? 'Working it out…' : 'Work out saving';
        },

        drainLabel({ picking = false, busy = '' } = {}) {
            if (busy === 'drain') return 'Drilling the hole…';
            return picking ? 'Done adding holes' : 'Add a drain hole';
        },

        /* ---------- numbers ---------- */
        /* "2", "1.5", "1.98". */
        mm(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            return trim(v.toFixed(Math.abs(v) < 10 ? 2 : 1));
        },

        /* "4.2 ml", "38 ml", "1,250 ml": as Cost and time says them. */
        ml(value) {
            const c = costLogic();
            if (c) return c.ml(value);
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            return `${group(v, v < 10 ? 1 : 0)} ml`;
        },

        /* Money as Cost and time says it: "£1.20". */
        money(amount, symbol) {
            const c = costLogic();
            if (c) return c.money(amount, symbol);
            const a = Number(amount);
            if (amount == null || amount === '' || !Number.isFinite(a)) return '';
            return `${symbol || ''}${group(a, a < 100 ? 2 : 0)}`;
        },

        /* What the engine says about a hollow, in words: {lines, warning, nothing, status}.
           `done`: it has been hollowed (else it is the saving worked out beforehand).
           `money`: {symbol, price} for the saving's worth. `nothing` is the engine's note
           when there is nothing to hollow at this wall, or ''. */
        summary(h, { done = false, symbol = '', price = 0 } = {}) {
            const s = h || {};
            const cavities = Number(s.cavities) || 0;
            const note = typeof s.note === 'string' ? s.note.trim() : '';
            const warning = typeof s.cup_warning === 'string' ? s.cup_warning.trim() : '';
            if (!cavities) {
                const said = note || 'There is nothing to hollow in this model at this wall. Try a thinner wall, or print it solid.';
                return { lines: [said], warning, nothing: said, status: said };
            }
            const share = Math.round((Number(s.saved_share) || 0) * 100);
            let first = `${done ? 'Hollowed. It now uses' : 'Uses'} ${logic.ml(s.hollow_ml)} instead of ${logic.ml(s.solid_ml)}, `
                + `before supports: saves ${logic.ml(s.saved_ml)} (${share}%)`;
            const worth = s.saved_cost != null ? logic.money(s.saved_cost, symbol) : '';
            if (worth) {
                const per = Number(price) > 0 ? logic.money(price, symbol) : '';
                first += `, about ${worth} of resin${per ? ` at ${per} a litre` : ''}`;
            }
            first += done ? '. Undo puts it back solid.' : '.';
            const lines = [first];
            let wall = `Thinnest wall: ${logic.mm(s.thinnest_mm)} mm`;
            const asked = Number(s.wall_mm), thinnest = Number(s.thinnest_mm);
            if (Number.isFinite(asked) && Number.isFinite(thinnest) && Math.abs(asked - thinnest) >= 0.05) {
                wall += ` (you asked for ${logic.mm(asked)} mm)`;
            }
            lines.push(`${wall}.`);
            const holes = Number(s.holes) || 0;
            let count = `${plural(cavities, 'hollow')} inside, `;
            if (done) {
                count += `drained by ${plural(holes, 'hole')}`;
                if (Number(s.drain_mm) > 0) count += ` ${logic.mm(s.drain_mm)} mm across`;
                count += '.';
                const plugs = Number(s.plugs) || 0;
                if (plugs) count += ` ${plural(plugs, 'plug')} stand${plugs === 1 ? 's' : ''} beside the model, to glue in after curing.`;
            } else {
                count += `with ${plural(holes, 'drain hole')}.`;
            }
            lines.push(count);
            const buried = Number(s.buried) || 0;
            if (buried) {
                lines.push(`${plural(buried, 'part')} hidden inside the model ${done ? (buried === 1 ? 'was' : 'were') : (buried === 1 ? 'is' : 'are')} `
                    + `taken out: in the hollow ${buried === 1 ? 'it' : 'they'} would be loose.`);
            }
            const status = done ? `Hollowed: saves ${logic.ml(s.saved_ml)} of resin` : `Hollowing would save ${logic.ml(s.saved_ml)} of resin`;
            return { lines, warning, nothing: '', status };
        },

        /* Said after a drain hole is made: {lines, status}. */
        drainSummary(d) {
            const s = d || {};
            let first = `Drain hole made, ${logic.mm(s.drain_mm)} mm across`;
            if (Number(s.depth_mm) > 0) first += `, through a ${logic.mm(s.depth_mm)} mm wall`;
            first += '. Undo takes it back.';
            const lines = [first];
            if (s.plug) lines.push('Its plug stands beside the model, to glue in after curing.');
            return { lines, status: 'Drain hole made' };
        },

        /* An engine refusal in words, or `fallback`. */
        errorText(res, fallback) {
            const e = res && typeof res === 'object' ? res.error : '';
            return e ? String(e) : fallback;
        },

        /* Where a message sends the person: 'repair', 'stand' or ''. */
        errorAction(message) {
            const m = String(message || '');
            if (/\bRepair\b/.test(m)) return 'repair';
            if (/\bStand for printing\b/.test(m)) return 'stand';
            return '';
        },

        /* What is remembered between visits. */
        cleanPrefs(saved) {
            const s = saved && typeof saved === 'object' ? saved : {};
            const w = logic.size(s.wall, 'wall');
            const d = logic.size(s.drain, 'drain');
            return {
                wall: w.ok ? w.value : WALL.fallback,
                drain: d.ok ? d.value : DRAIN.fallback,
                holes: logic.holes(s.holes),
                plugs: s.plugs === true,
            };
        },
    };

    const MISSING_TEXT = 'This copy of Meshwright cannot hollow a model yet: its desktop part is older than this window. '
        + 'Close Meshwright and run install.bat again to bring both up to date.';

    /* ================================================================ the card */
    if (typeof document === 'undefined') {
        window.meshwrightHollow = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const viewer = () => window.viewer || null;
    const REMEMBER = 'meshwright.hollow';

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    const el = (tag, cls, text) => {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text != null) node.textContent = text;
        return node;
    };

    /* ---------- what is remembered ---------- */
    let prefs = logic.cleanPrefs(null);

    function loadPrefs() {
        let saved = null;
        try { saved = JSON.parse(localStorage.getItem(REMEMBER) || 'null'); } catch { /* no memory, no matter */ }
        prefs = logic.cleanPrefs(saved);
    }

    function savePrefs() {
        try { localStorage.setItem(REMEMBER, JSON.stringify(prefs)); } catch { /* a preference, not a requirement */ }
    }

    /* Cost and time's choices (meshwright.cost): the resin price and the currency. */
    function costPrefs() {
        try {
            const saved = JSON.parse(localStorage.getItem('meshwright.cost') || '{}');
            return saved && typeof saved === 'object' ? saved : {};
        } catch { return {}; }
    }

    const priceNow = () => logic.price(costPrefs().perLitre);

    function symbolNow() {
        const s = costPrefs().symbol;
        if (s) return s;
        const c = costLogic();
        return c ? c.currencyFor(typeof navigator !== 'undefined' ? navigator.language : '') : '$';
    }

    /* ---------- what the card is about ---------- */
    let known = null;          // {key, hollow: true | false | null}: whether the model on screen is hollow
    let asking = '';           // the model state list_states was asked about
    let busy = '';             // '', 'preview', 'hollow' or 'drain'
    let picking = false;       // Add a drain hole is on: a click on the model makes a hole
    let checking = false;
    let shown = null;          // {kind: 'preview' | 'done' | 'drain', key, nothing}: what the result box says
    let errorFor = '';         // the model state the error box is about
    let tabFor = null;         // the tab the card last followed

    const hasModel = () => !!app().hasModel;

    function currentTab() {
        const tabs = window.meshwrightTabs;
        return tabs && tabs.active ? String(tabs.active) : '';
    }

    function modelKey() {
        const badge = $('stateBadge') ? $('stateBadge').textContent : '';
        return `${currentTab()}#${badge}`;
    }

    function printerNow() {
        const p = window.meshwrightPrinter;
        return (p && p.current ? p.current() : null) || {};
    }

    const unitNow = () => logic.unit($('selUnit') ? $('selUnit').value : 'mm');
    const hollowNow = () => (hasModel() && known && known.key === modelKey() ? known.hollow : null);

    function previewKeyNow() {
        return logic.previewKey({ model: modelKey(), wall: $('hollowWall').value, unit: unitNow(),
            holes: prefs.holes, price: priceNow() });
    }

    /* Whether what the result box says still holds. */
    function shownHolds() {
        if (!shown) return false;
        return shown.kind === 'preview' ? shown.key === previewKeyNow() : shown.key === modelKey();
    }

    /* ---------- drawing the card ---------- */
    function renderSeg() {
        document.querySelectorAll('#hollowHoles button[data-holes]').forEach(b => {
            const on = Number(b.dataset.holes) === prefs.holes;
            b.classList.toggle('active', on);
            b.setAttribute('aria-checked', on ? 'true' : 'false');
            b.tabIndex = on ? 0 : -1;
        });
    }

    function render() {
        if (!$('cardHollow')) return;
        const can = hasModel() && !!bridge('hollow_model');
        const hollow = hollowNow();
        if (picking && (!hasModel() || hollow === false)) stopPicking(true);
        if (shown && !shownHolds()) clearResult();
        if (errorFor && errorFor !== modelKey()) clearError();

        renderSeg();
        document.querySelectorAll('#hollowHoles button').forEach(b => { b.disabled = !can || !!busy; });
        for (const id of ['hollowWall', 'hollowDrain', 'hollowPlugs']) $(id).disabled = !can || !!busy;

        const note = logic.printerNote(printerNow().technology);
        $('hollowPrinterNote').textContent = note;
        $('hollowPrinterNote').classList.toggle('hidden', !note);

        const line = logic.stateLine({ hasModel: hasModel(), bridge: !!bridge('hollow_model'), hollow, picking });
        $('hollowState').textContent = line.text;
        $('hollowState').classList.toggle('hidden', !line.text);
        $('hollowState').classList.toggle('warn', line.warn);

        const preview = $('btnHollowPreview');
        preview.disabled = !can || !!busy || hollow === true || !bridge('hollow_preview');
        preview.textContent = logic.previewLabel(busy);
        preview.title = hollow === true
            ? 'The model is hollow already.'
            : 'Works out how much resin hollowing would save. Changes nothing.';

        const nothing = shown && shown.kind === 'preview' && shownHolds() ? shown.nothing : '';
        const b = logic.hollowButton({ busy, hollow, nothing });
        $('btnHollow').disabled = !can || b.disabled;
        $('btnHollow').textContent = b.label;
        $('btnHollow').title = b.title;

        const drain = $('btnHollowDrain');
        const drainCan = hasModel() && !!bridge('add_drain_hole') && hollow !== false;
        drain.disabled = !drainCan || (!!busy && !picking);
        drain.textContent = logic.drainLabel({ picking, busy });
        drain.setAttribute('aria-pressed', picking ? 'true' : 'false');
        drain.classList.toggle('active', picking);
        drain.title = hollow === false
            ? 'Hollow the model first. It makes its own drain holes, and you can add more after.'
            : picking ? 'Stop adding drain holes.' : 'Then click on the model where you want another drain hole.';
    }

    /* ---------- errors and results ---------- */
    function clearResult() {
        $('hollowResult').replaceChildren();
        $('hollowResult').classList.add('hidden');
        shown = null;
    }

    function clearError() {
        $('hollowError').replaceChildren();
        $('hollowError').classList.add('hidden');
        errorFor = '';
    }

    function goTo(cardId, focusId) {
        const card = $(cardId);
        if (!card) return;
        const fold = card.querySelector ? card.querySelector(':scope > details') : null;
        if (fold && !fold.open) fold.open = true;
        if (window.meshwrightPanel && window.meshwrightPanel.reveal) window.meshwrightPanel.reveal($(focusId) || card);
        card.scrollIntoView({ behavior: 'smooth', block: 'start' });
        setTimeout(() => { const f = $(focusId); if (f) f.focus({ preventScroll: true }); }, 350);
    }

    /* A "Go to …" button for a message that names another card, or null. */
    function actionFor(message) {
        const action = logic.errorAction(message);
        let b = null;
        if (action === 'repair' && $('btnRepair')) {
            b = el('button', 'btn small', 'Go to Repair');
            b.addEventListener('click', () => goTo('cardRepair', 'btnRepair'));
        } else if (action === 'stand' && $('cardStand')) {
            b = el('button', 'btn small', 'Go to Stand for printing');
            b.addEventListener('click', () => goTo('cardStand'));
        }
        if (!b) return null;
        b.type = 'button';
        const row = el('div', 'cut-error-act');
        row.appendChild(b);
        return row;
    }

    function showError(message) {
        const box = $('hollowError');
        box.replaceChildren(el('span', null, message));
        const act = actionFor(message);
        if (act) box.appendChild(act);
        box.classList.remove('hidden');
        errorFor = modelKey();
    }

    function showResult(said, kind, key) {
        const box = $('hollowResult');
        box.replaceChildren(...said.lines.map((line, i) => el('div', i === 0 ? 'cut-result-line' : 'cut-result-line muted', line)));
        if (said.warning) {
            // Cut's idiom for something to look at before printing.
            const n = el('div', 'print-doubt cut-result-note');
            n.appendChild(el('strong', null, 'Check this. '));
            n.appendChild(document.createTextNode(said.warning));
            const act = actionFor(said.warning);
            if (act) n.appendChild(act);
            box.appendChild(n);
        }
        box.classList.remove('hidden');
        shown = { kind, key, nothing: said.nothing || '' };
        if (window.meshwrightPanel && window.meshwrightPanel.reveal) window.meshwrightPanel.reveal(box);
        box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    /* The engine's job ends once the model is made; it is then measured again and
       redrawn for a while longer on a large one. Until the answer is here, that is said. */
    function startChecking() {
        if (checking || !app().toast) return;
        checking = true;
        app().toast('hollow-after', {
            kind: 'busy', sticky: true,
            title: busy === 'drain' ? 'Checking the model with its new hole' : 'Checking the hollowed model',
            body: 'Measuring it again and redrawing the view. A large model takes a little while.',
        });
        setTimeout(() => { if (checking) document.body.classList.add('working'); }, 0);
    }

    function stopChecking() {
        if (!checking) return;
        checking = false;
        if (app().dismissToast) app().dismissToast('hollow-after');
        document.body.classList.remove('working');
    }

    /* ---------- working out the saving ---------- */
    async function preview() {
        if (busy || !hasModel()) return;
        const fn = bridge('hollow_preview');
        if (!fn) { showError(MISSING_TEXT); return; }
        const v = logic.previewArgs({ wall: $('hollowWall').value, unit: unitNow(), price: priceNow(), holes: prefs.holes });
        clearError();
        clearResult();
        if (!v.ok) { showError(v.error); return; }
        const key = previewKeyNow();
        busy = 'preview';
        render();
        setStatus('Working out what hollowing would save…');
        let res = null;
        try {
            res = await fn(...v.args);
        } catch (e) {
            res = { success: false, error: `The saving could not be worked out: ${e && e.message ? e.message : e}.` };
        } finally {
            busy = '';
            render();
        }
        if (res && res.stale) { setStatus('', 'ok'); return; }
        if (!res || !res.success) {
            const why = logic.errorText(res, 'The saving could not be worked out. Nothing was changed.');
            setStatus(why, 'error', 9000);
            showError(why);
            return;
        }
        if (previewKeyNow() !== key) { setStatus('', 'ok'); return; }   // the model or a setting moved on meanwhile
        const said = logic.summary(res.hollow, { symbol: symbolNow(), price: v.args[2] });
        showResult(said, 'preview', key);
        render();
        setStatus(said.status, said.nothing ? 'rejected' : 'ok', 6000);
    }

    /* ---------- hollowing ---------- */
    async function hollow() {
        if (busy || !hasModel()) return;
        const fn = bridge('hollow_model');
        if (!fn) { showError(MISSING_TEXT); return; }
        const price = priceNow();
        const v = logic.hollowArgs({ wall: $('hollowWall').value, drain: $('hollowDrain').value, holes: prefs.holes,
            plugs: $('hollowPlugs').checked, unit: unitNow(), price });
        clearError();
        if (!v.ok) { showError(v.error); return; }
        clearResult();
        busy = 'hollow';
        render();
        setStatus('Hollowing the model…');
        let res = null;
        try {
            res = await fn(...v.args);
        } catch (e) {
            res = { success: false, error: `The model could not be hollowed: ${e && e.message ? e.message : e}.` };
        } finally {
            stopChecking();
            busy = '';
            render();
        }
        if (res && res.stale) { setStatus('', 'ok'); return; }     // finished after its tab was left: tabs.js keeps it there
        if (!res || !res.success) {
            const why = logic.errorText(res, 'The model could not be hollowed. Nothing was changed.');
            setStatus(why, 'error', 9000);
            showError(why);
            return;
        }
        if (app().showModel && !app().showModel(res)) return;      // its tab is not on screen any more
        known = { key: modelKey(), hollow: true };
        const said = logic.summary(res.hollow, { done: true, symbol: symbolNow(), price });
        showResult(said, 'done', modelKey());
        render();
        if (said.warning) setStatus(said.warning, 'rejected', 9000);
        else setStatus(said.status, 'ok', 5000);
    }

    /* ---------- drain holes where the person clicks ---------- */
    function startPicking() {
        const v = viewer();
        if (!v || typeof v.setPointPicker !== 'function') {
            showError('This window cannot place a hole by clicking yet. Close Meshwright and run install.bat again to bring it up to date.');
            return;
        }
        if (typeof v.brushActive === 'function' && v.brushActive()) {
            showError('The colour brush is on, so a click would paint. Turn the brush off in Colour printing, then press Add a drain hole again.');
            return;
        }
        clearError();
        picking = true;
        // Something else placed with a click (a cut being drawn) takes over: placing stops.
        v.setPointPicker(onPick, () => { picking = false; render(); });
        render();
        setStatus('Click on the model where you want the drain hole', 'ok', 5000);
    }

    function stopPicking(quiet) {
        if (!picking) return;
        picking = false;
        const v = viewer();
        if (v && typeof v.setPointPicker === 'function') v.setPointPicker(null);
        if (!quiet) setStatus('Finished adding drain holes', 'ok', 2500);
        render();
    }

    async function onPick(pick) {
        if (!picking || busy || !hasModel()) return;
        const fn = bridge('add_drain_hole');
        if (!fn) { showError(MISSING_TEXT); return; }
        const v = logic.drainArgs(pick, { drain: $('hollowDrain').value, plug: $('hollowPlugs').checked, unit: unitNow() });
        clearError();
        if (!v.ok) { showError(v.error); return; }
        busy = 'drain';
        render();
        setStatus('Drilling the drain hole…');
        let res = null;
        try {
            res = await fn(...v.args);
        } catch (e) {
            res = { success: false, error: `The drain hole could not be made: ${e && e.message ? e.message : e}.` };
        } finally {
            stopChecking();
            busy = '';
            render();
        }
        if (res && res.stale) { setStatus('', 'ok'); return; }
        if (!res || !res.success) {
            const why = logic.errorText(res, 'The drain hole could not be made. Nothing was changed.');
            setStatus(why, 'error', 9000);
            showError(why);
            return;
        }
        if (app().showModel && !app().showModel(res)) return;
        known = { key: modelKey(), hollow: true };
        const said = logic.drainSummary(res.drain);
        showResult(said, 'drain', modelKey());
        render();
        setStatus(said.status, 'ok', 4000);
    }

    /* ---------- following the model ---------- */
    /* Asks the engine for the steps up to the one on screen, to tell whether it is hollow. */
    async function lookUp(key) {
        const fn = bridge('list_states');
        if (!fn) { known = { key, hollow: null }; return; }
        if (asking === key) return;
        asking = key;
        known = { key, hollow: null };
        let res = null;
        try { res = await fn(); } catch { res = null; }
        if (asking === key) asking = '';
        if (modelKey() !== key || !known || known.key !== key) return;    // moved on meanwhile
        known = { key, hollow: res && res.success ? logic.hollowFromStates(res.states) : null };
        render();
    }

    /* The model on screen moved to `key`; `operation` is the step's, when a result said it. */
    function follow(operation) {
        const key = modelKey();
        const said = logic.hollowFromOperation(operation);
        if (said !== null) { known = { key, hollow: said }; return; }
        if (known && known.key === key && operation === undefined) return;
        lookUp(key);
    }

    /* Every model result (load, undo, any edit, a turn, a tab shown) and a model closed (null). */
    function refresh(res) {
        if (!$('cardHollow')) return;
        if (!hasModel()) {
            known = null;
            asking = '';
            stopPicking(true);
            clearResult();
            clearError();
            render();
            return;
        }
        // A click placing a hole belongs to the model it was turned on for.
        const tab = currentTab();
        if (tabFor !== null && tabFor !== tab) stopPicking(true);
        tabFor = tab;
        if (res && res.operation) follow(String(res.operation));
        else follow();
        render();
    }

    /* ---------- wiring ---------- */
    function chooseHoles(n, focus) {
        prefs.holes = logic.holes(n);
        savePrefs();
        render();
        if (focus) { const b = document.querySelector(`#hollowHoles button[data-holes="${prefs.holes}"]`); if (b) b.focus(); }
    }

    function sizeBox(id, which) {
        const v = logic.clampSize($(id).value, which);
        if (v == null) return;                       // said when a button is pressed, where it can be put right
        prefs[which] = v;
        savePrefs();
        $(id).value = logic.mm(v);
        render();
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardHollow')) return;
        loadPrefs();
        $('hollowWall').value = logic.mm(prefs.wall);
        $('hollowDrain').value = logic.mm(prefs.drain);
        $('hollowPlugs').checked = prefs.plugs;

        $('hollowHoles').addEventListener('click', e => {
            const b = e.target.closest('button[data-holes]');
            if (b && !b.disabled) chooseHoles(b.dataset.holes, false);
        });
        $('hollowHoles').addEventListener('keydown', e => {
            if (['ArrowRight', 'ArrowDown', 'ArrowLeft', 'ArrowUp', 'Home', 'End'].includes(e.key)) {
                e.preventDefault();
                const next = e.key === 'Home' ? 1 : e.key === 'End' ? 2 : (prefs.holes === 1 ? 2 : 1);
                chooseHoles(next, true);
            }
        });
        // Typing a new wall makes the saving shown no longer hold, at once.
        $('hollowWall').addEventListener('input', render);
        $('hollowWall').addEventListener('change', () => sizeBox('hollowWall', 'wall'));
        $('hollowDrain').addEventListener('change', () => sizeBox('hollowDrain', 'drain'));
        $('hollowPlugs').addEventListener('change', () => { prefs.plugs = !!$('hollowPlugs').checked; savePrefs(); });
        $('hollowWall').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); preview(); } });
        $('btnHollowPreview').addEventListener('click', preview);
        $('btnHollow').addEventListener('click', hollow);
        $('btnHollowDrain').addEventListener('click', () => {
            if (picking) stopPicking(false);
            else if (!busy) startPicking();
        });
        // Shut, the card cannot say a click makes a hole: placing stops.
        $('hollowFold').addEventListener('toggle', () => {
            if (!$('hollowFold').open) stopPicking(true);
            render();
        });
        // Esc stops placing holes, unless something on top (a menu, a dialog) is what it closes.
        document.addEventListener('keydown', e => {
            if (e.key !== 'Escape' || !picking) return;
            if (document.querySelector('.ctx-menu')) return;
            const open = id => { const node = $(id); return node && !node.classList.contains('hidden'); };
            if (open('modal') || open('about')) return;
            e.preventDefault();
            e.stopPropagation();
            stopPicking(false);
        }, true);
        if ($('selUnit')) $('selUnit').addEventListener('change', render);

        // Any change of state shows in the badge, including ones that come by no model
        // result (a filament added in Colour printing): whether it is hollow is looked up.
        if ($('stateBadge') && typeof MutationObserver === 'function') {
            new MutationObserver(() => { if (hasModel()) follow(); render(); })
                .observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
        // Another printer in Print check: the note about filament printers follows it.
        document.addEventListener('meshwright:printer', render);
        document.addEventListener('meshwright:progress', e => {
            const ev = (e && e.detail) || {};
            if (ev.state !== 'done') return;
            if ((busy === 'hollow' && ev.operation === 'hollow') || (busy === 'drain' && ev.operation === 'add_drain')) startChecking();
        });
        render();
    });

    window.meshwrightHollow = { logic, refresh };
})();
