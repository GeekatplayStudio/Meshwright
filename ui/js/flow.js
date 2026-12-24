/*
 * Make printable, in Before you print: the steps that turn a model from a generator
 * into one the chosen printer can make, run one after another by the engine
 * (engine/flow.py): Repair, Size, Walls, Stand for printing (only when ticked: which
 * way up is a judgement), Flat base (a sliver off a bottom that only touches the
 * plate), Cut to fit (only when ticked: a smaller size may be wanted
 * instead), Hollow (only when ticked: resin only, and it drills the model), Colours,
 * Print check, Cost and time, Open in slicer (only when ticked: it starts another program).
 *
 * The card gathers what the run needs (the printer from Print check, material, infill
 * and price from Cost and time, the unit from Export file), runs it, offers Stop while
 * it runs, and shows one row per step: what happened, in words, and what changed.
 * Every change the run makes is its own undo state, so Undo takes back one step at a
 * time.
 *
 * Choosing the steps is remembered. "Put the size right" and a size of one's own are
 * about one model, so they start over when another model is on screen.
 *
 * The wording and the arguments live in `logic` (tests/test_flow_logic.cjs); the
 * cost figures are worded by Cost and time's own logic (cost.js, loaded first).
 * The alert shown when a model opens (alert.js) runs some steps through `runSteps`,
 * without a printer and without changing the steps ticked here.
 * Exposes window.meshwrightFlow = { logic, snapshot, restore, refresh, runSteps }.
 */
(function () {
    'use strict';

    const t = (key, params) => window.t(key, params);
    // The words are getters: read when said, so they come in the language in use.
    const STEPS = [
        { id: 'repair', get label() { return t('card.repair.title'); }, get tip() { return t('flow.tip.repair'); } },
        { id: 'scale', get label() { return t('measure.size'); }, get tip() { return t('flow.tip.scale'); } },
        { id: 'walls', get label() { return t('flow.step.walls'); }, get tip() { return t('flow.tip.walls'); } },
        { id: 'orient', get label() { return t('card.stand.title'); }, optIn: true, get tip() { return t('flow.tip.orient'); } },
        { id: 'base', get label() { return t('flow.step.base'); }, get tip() { return t('flow.tip.base'); } },
        { id: 'fit', get label() { return t('fit.go'); }, optIn: true, get tip() { return t('flow.tip.fit'); } },
        { id: 'hollow', get label() { return t('flow.step.hollow'); }, optIn: true, get tip() { return t('flow.tip.hollow'); } },
        { id: 'colours', get label() { return t('colour.colours'); }, get tip() { return t('flow.tip.colours'); } },
        { id: 'check', get label() { return t('card.check.title'); }, get tip() { return t('flow.tip.check'); } },
        { id: 'cost', get label() { return t('card.cost.title'); }, get tip() { return t('flow.tip.cost'); } },
        { id: 'slicer', get label() { return t('flow.step.slicer'); }, optIn: true, get tip() { return t('flow.tip.slicer'); } },
    ];
    const IDS = STEPS.map(s => s.id);
    // Steps that start unticked and run only when ticked.
    const OPT_IN = new Set(STEPS.filter(s => s.optIn).map(s => s.id));
    const ticked = (steps, id) => (steps[id] === undefined ? !OPT_IN.has(id) : steps[id] !== false);

    // How each outcome is said beside the step, and the colour of its mark.
    const STATUS = {
        done: { get word() { return t('flow.status.done'); }, tone: 'good' },
        skipped: { get word() { return t('flow.status.skipped'); }, tone: 'quiet' },
        // Skipped because the size is plainly wrong, so a measurement would mean nothing.
        unmeasured: { get word() { return t('flow.status.unmeasured'); }, tone: 'warn' },
        kept: { get word() { return t('flow.status.kept'); }, tone: 'warn' },
        advice: { get word() { return t('flow.status.advice'); }, tone: 'warn' },
        failed: { get word() { return t('flow.status.failed'); }, tone: 'bad' },
    };

    // The engine's progress events that belong to a step (engine/service.py _job).
    const STEP_OF_JOB = {
        repair: 'repair', walls: 'walls', orient: 'orient', cut_flat_bottom: 'base', cut_to_fit: 'fit', hollow: 'hollow',
        colours: 'colours',
        printability: 'check',
    };

    const C = () => (typeof window !== 'undefined' && window.meshwrightCost && window.meshwrightCost.logic) || null;
    const titleOf = id => (STEPS.find(s => s.id === id) || {}).label || String(id || '');

    /* 18, 2.54, 0.06: enough figures to tell sizes apart, never a trail of zeros. */
    function num(v) {
        const n = Number(v);
        if (!Number.isFinite(n)) return '?';
        const a = Math.abs(n);
        if (a >= 100) return String(Math.round(n));
        if (a >= 10) return String(Number(n.toFixed(1)));
        if (a >= 1) return String(Number(n.toFixed(2)));
        return a === 0 ? '0' : String(Number(n.toPrecision(2)));
    }
    /* num as the person reads it, with the language's own decimal mark. */
    const shownNum = v => num(v).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1));

    const logic = {
        STEPS, STATUS, STEP_OF_JOB,

        num,

        /* Stopped part-way through a step (the walls between two passes): the model
           moved on after the last step reported, and what that step had done is kept. */
        partway(flow) {
            if (!flow || !flow.stopped || !flow.after) return false;
            const steps = flow.steps || [];
            const last = steps.length ? steps[steps.length - 1].after : flow.before;
            return !!last && last.state_id !== flow.after.state_id;
        },

        /* "60 × 40 × 20 mm". */
        dims(d) {
            return Array.isArray(d) && d.length === 3 ? t('format.mm', { value: d.map(shownNum).join(' × ') }) : '?';
        },

        /* What is remembered, made safe: every step on unless it was turned off, but
           Stand for printing off unless it was turned on. */
        readChoices(saved) {
            const steps = {};
            const kept = saved && typeof saved === 'object' && saved.steps && typeof saved.steps === 'object'
                ? saved.steps : {};
            for (const id of IDS) steps[id] = OPT_IN.has(id) ? kept[id] === true : kept[id] !== false;
            return { steps };
        },

        /* The steps ticked, in the order the engine runs them. */
        chosen(choices) {
            const steps = (choices && choices.steps) || {};
            return IDS.filter(id => ticked(steps, id));
        },

        /* The "Longest side (mm)" box: {mm} (0 when empty) or {error}. */
        longest(value) {
            const s = String(value == null ? '' : value).trim().replace(',', '.');
            if (!s) return { mm: 0 };
            const n = Number(s);
            if (!Number.isFinite(n) || n <= 0) {
                return { error: t('flow.err.longest') };
            }
            if (n > 100000) return { error: t('flow.err.longest_huge') };
            return { mm: n };
        },

        /* The nozzle as Cost and time reads it from Print check: 0 for resin or nonsense. */
        nozzle(printer, value) {
            if (!printer || printer.technology === 'resin') return 0;
            const v = parseFloat(value);
            return Number.isFinite(v) && v > 0 && v <= 5 ? v : 0;
        },

        /* The printer as the card names it: "Bambu Lab A1 mini · 0.4 mm nozzle · 0.2 mm layers". */
        printerLine(printer, nozzle) {
            if (!printer) return t('flow.no_printer');
            const parts = [printer.name || t('flow.printer')];
            if (printer.technology === 'resin') parts.push(t('flow.resin'));
            else if (Number(nozzle) > 0) parts.push(t('flow.nozzle', { mm: shownNum(nozzle) }));
            const layer = Number(printer.layer_mm);
            if (Number.isFinite(layer) && layer > 0) parts.push(t('flow.layers', { mm: shownNum(layer) }));
            return parts.join(' · ');
        },

        /* Everything make_printable is asked, in its order:
           printer_id, steps, fix_scale, longest_mm, nozzle_mm, layer_mm, scale_unit,
           material, infill_percent, price_per_kg, price_per_litre, holds, slicer_id, align_origin.
           `cost` is what Cost and time remembers (localStorage meshwright.cost); `slicer`
           the slicer chosen in Export file (the engine passes it over if it is the wrong kind),
           `align` that card's Align to origin, as its own Open in slicer sends it. */
        args({ printer, steps, fixScale = false, longestMm = 0, nozzle = 0, unit = 'mm', cost = {}, slicer = '',
            align = true } = {}) {
            const c = C();
            const resin = !!printer && printer.technology === 'resin';
            const prefs = cost && typeof cost === 'object' ? cost : {};
            const material = c ? c.material(prefs.material) : 'PLA';
            const infill = c ? c.clampInfill(prefs.infill) : 15;
            const price = v => (c ? c.price(v) : 0);
            return [
                (printer && printer.id) || '',
                Array.isArray(steps) ? steps.filter(s => IDS.includes(s)) : IDS.filter(id => !OPT_IN.has(id)),
                !!fixScale,
                Number(longestMm) > 0 ? Number(longestMm) : 0,
                resin ? 0 : (Number(nozzle) || 0),
                (printer && Number(printer.layer_mm)) || 0,
                ['mm', 'cm', 'in'].includes(unit) ? unit : 'mm',
                material,
                infill,
                resin ? 0 : price(prefs.perKg),
                resin ? price(prefs.perLitre) : 0,
                resin ? 0 : (Number(printer && printer.holds) || 0),
                String(slicer || ''),
                align !== false,
            ];
        },

        /* What a step changed, in short: ["Score 42 → 96", "Watertight: no → yes",
           "Size 0.06 × 0.06 × 0.06 mm → 60 × 60 × 60 mm"]. Nothing when it changed nothing. */
        change(before, after) {
            if (!before || !after) return [];
            if (before.state_id != null && before.state_id === after.state_id) return [];
            const out = [];
            if (before.score != null && after.score != null && before.score !== after.score) {
                out.push(t('flow.change.score', { was: before.score, now: after.score }));
            }
            if (typeof before.watertight === 'boolean' && typeof after.watertight === 'boolean'
                    && before.watertight !== after.watertight) {
                const yes = v => (v ? t('flow.change.yes') : t('flow.change.no'));
                out.push(t('flow.change.watertight', { was: yes(before.watertight), now: yes(after.watertight) }));
            }
            const was = logic.dims(before.size_mm), now = logic.dims(after.size_mm);
            if (was !== now) out.push(t('flow.change.size', { was, now }));
            return out;
        },

        /* The cost step's figures, worded by Cost and time: [{key, label, value, detail, band}]. */
        costFigures(estimate, ctx = {}) {
            const c = C();
            if (!estimate || !c) return [];
            return c.describe(estimate, ctx).figures;
        },

        /* One row per step: {id, title, status, word, tone, detail, change, issues,
           figures, actions: [{act, label}]}. `ctx`: {symbol, unit} for the money. */
        rows(flow, ctx = {}) {
            const steps = (flow && Array.isArray(flow.steps)) ? flow.steps : [];
            // A size that is plainly wrong: the measuring steps after it were skipped for
            // that, not because nothing was needed (the engine marks each such step's `reason`).
            const sizeWrong = steps.some(s => s.id === 'scale' && s.status === 'advice');
            return steps.map(step => {
                const unmeasured = step.status === 'skipped' && ['walls', 'check', 'cost'].includes(step.id)
                    && (sizeWrong || step.reason === 'size_wrong');
                const known = unmeasured ? STATUS.unmeasured : (STATUS[step.status] || STATUS.failed);
                const row = {
                    id: step.id, title: step.title || titleOf(step.id), status: step.status,
                    word: known.word, tone: known.tone, detail: String(step.detail || ''),
                    change: logic.change(step.before, step.after),
                    issues: [], figures: [], actions: [],
                };
                if (step.id === 'scale' && step.status === 'advice') {
                    row.actions.push({ act: 'tick', label: t('flow.act.tick') });
                    row.actions.push({ act: 'scale', label: t('flow.act.scale') });
                }
                if (step.id === 'scale' && step.status === 'kept') row.actions.push({ act: 'scale', label: t('flow.act.scale') });
                if (step.id === 'repair' && step.status === 'kept') row.actions.push({ act: 'repair', label: t('flow.act.repair') });
                if (step.id === 'walls' && (step.status === 'kept' || step.status === 'advice')) row.actions.push({ act: 'walls', label: t('flow.act.walls') });
                // Hollowed: the Hollow card is where more drain holes are added.
                if (step.id === 'hollow' && step.status === 'done') row.actions.push({ act: 'hollow', label: t('flow.act.hollow') });
                // The printer is not known (its size, how many filaments): Print check is where to choose it.
                if (step.need === 'printer') row.actions.push({ act: 'printer', label: t('flow.act.printer') });
                // Too round underneath for a small cut: standing it another way, or a plinth.
                else if (step.need === 'stand') {
                    row.actions.push({ act: 'stand', label: t('flow.act.stand') });
                    row.actions.push({ act: 'plinth', label: t('flow.act.plinth') });
                }
                // Cut, or not cut because it would take too many parts: the Cut card cuts, moves and labels them.
                else if (step.id === 'fit' && (step.status === 'done' || step.status === 'advice')) {
                    row.actions.push({ act: 'cut', label: t('flow.act.cut') });
                } else if (step.id === 'colours' && (step.status === 'done' || step.status === 'advice')) {
                    row.actions.push({ act: 'colours', label: t('flow.act.colours') });
                }
                if (step.id === 'slicer' && step.status === 'advice') row.actions.push({ act: 'export', label: t('flow.act.export') });
                if (step.id === 'check' && step.report) {
                    row.issues = (step.report.issues || []).map(String).filter(Boolean);
                    if (step.status === 'advice') row.actions.push({ act: 'printer', label: t('flow.act.show_check') });
                }
                if (step.id === 'cost' && step.estimate) {
                    row.figures = logic.costFigures(step.estimate, ctx);
                    row.actions.push({ act: 'cost', label: t('flow.act.cost') });
                }
                return row;
            });
        },

        /* The line at the top of the report: {text, tone}. */
        headline(flow) {
            const steps = (flow && flow.steps) || [];
            // "for" and "on" a printer: one wording in English, two cases in Russian.
            const named = flow && flow.printer ? t('flow.the_printer', { name: flow.printer }) : '';
            const printerFor = named || t('flow.this_printer_for');
            const printerOn = named || t('flow.this_printer_on');
            if (flow && flow.stopped) {
                const step = titleOf(flow.stopped);
                return { text: logic.partway(flow) ? t('flow.head.stopped_during', { step }) : t('flow.head.stopped_before', { step }), tone: 'warn' };
            }
            if (steps.some(s => s.status === 'failed')) return { text: t('flow.head.failed'), tone: 'bad' };
            const check = steps.find(s => s.id === 'check');
            if (check && check.status === 'advice') return { text: t('flow.head.not_ready', { printer: printerFor }), tone: 'warn' };
            if (steps.some(s => s.status === 'advice' || s.status === 'kept')) {
                return { text: t('flow.head.decide'), tone: 'warn' };
            }
            if (check && check.status === 'done') {
                const issues = (check.report && check.report.issues) || [];
                if (issues.length) return { text: t('flow.head.prints_look', { printer: printerOn }), tone: 'good' };
                return { text: t('flow.head.ready', { printer: printerOn }), tone: 'good' };
            }
            return { text: t('flow.head.finished', { printer: printerFor }), tone: 'good' };
        },

        /* How many presses of Undo each step that changed the model takes: [{id, title, n}],
           n null when it cannot be told. The engine says (`changes`, from 2.14). Before
           that: Repair and Size make one state each; Walls one per pass. State numbers
           keep counting past states that were undone, so a step's own count is read from
           the run's states, which follow one another: from the state the step before it
           made. Walls changing first: from the passes it reports. */
        presses(flow) {
            const out = [];
            let last = null;
            for (const s of (flow && flow.steps) || []) {
                const before = Number(s.before && s.before.state_id), after = Number(s.after && s.after.state_id);
                if (!Number.isFinite(after) || before === after) continue;
                let n;
                if (Number.isInteger(s.changes) && s.changes > 0) n = s.changes;
                else if (last != null) n = after - last;
                else if (s.id === 'repair' || s.id === 'scale') n = 1;
                else {
                    const said = /\bin (\d+) steps?\b/.exec(String(s.detail || ''));
                    n = said ? Number(said[1]) : null;
                }
                out.push({ id: s.id, title: s.title || titleOf(s.id), n });
                last = after;
            }
            return out;
        },

        /* The lines under the rows: what changed, Undo, and where it stopped. */
        summary(flow) {
            const lines = [];
            if (!flow) return lines;
            const steps = flow.steps || [];
            const changed = Array.isArray(flow.changed) ? flow.changed : [];
            const partway = logic.partway(flow);
            if (changed.length || partway) {
                const names = changed.slice();
                if (partway) names.push(t('flow.sum.part_of', { step: titleOf(flow.stopped) }));
                const several = logic.presses(flow).filter(s => s.n > 1);
                const presses = several.map(s => ' ' + t('flow.sum.presses', { count: s.n, step: s.title, n: s.n })).join('');
                const list = names.join(', ');
                lines.push((several.length ? t('flow.sum.changed_changes', { list }) : t('flow.sum.changed_steps', { list })) + presses);
            } else if (steps.some(s => s.status === 'advice' || s.status === 'failed' || s.status === 'kept')) {
                lines.push(t('flow.sum.nothing_changed'));
            } else {
                lines.push(t('flow.sum.nothing_needed'));
            }
            if (flow.stopped) {
                const step = titleOf(flow.stopped);
                lines.push(partway ? t('flow.sum.stopped_during', { step }) : t('flow.sum.stopped_before', { step }));
            }
            // More than one step changed it: the whole run's before and after, once.
            const overall = logic.change(flow.before, flow.after);
            if (overall.length && changed.length + (partway ? 1 : 0) > 1) lines.push(t('flow.sum.overall', { list: overall.join(' · ') }));
            return lines;
        },

        /* "Took 4.2 s." / "Took 1 min 05 s." */
        took(seconds) {
            const s = Number(seconds);
            if (!Number.isFinite(s) || s < 0) return '';
            if (s < 1) return t('flow.took.under');
            if (s < 60) return t('flow.took.seconds', { s: s < 10 ? window.meshwrightI18n.number(s, 1) : Math.round(s) });
            const m = Math.floor(s / 60);
            return t('flow.took.minutes', { m, s: String(Math.round(s % 60)).padStart(2, '0') });
        },

        /* While it runs: "Working through Repair, Size and Walls." or, once a step is
           known, "Now: Walls (step 3 of 5)." */
        running(steps, now) {
            const list = (steps || []).map(titleOf);
            const at = now ? (steps || []).indexOf(now) : -1;
            if (at >= 0) return t('flow.run.now', { step: titleOf(now), at: at + 1, n: list.length });
            if (list.length <= 1) return list[0] ? t('flow.run.on', { step: list[0] }) : t('flow.run.on_it');
            return t('flow.run.through', { list: list.slice(0, -1).join(', '), last: list[list.length - 1] });
        },

        /* Stop pressed: what to say while the step under way finishes. */
        stopping(running) {
            return running
                ? t('flow.stopping_after', { step: titleOf(running) })
                : t('flow.stopping');
        },

        /* Why the button cannot be pressed, or '' when it can. */
        blocked({ bridge = true, model = false, printer = null, steps = [], longest = { mm: 0 } } = {}) {
            if (!bridge) return 'missing';
            if (!model) return t('flow.blocked.model');
            if (!printer) return t('flow.blocked.printer');
            if (!steps.length) return t('flow.blocked.steps');
            if (longest && longest.error) return longest.error;
            return '';
        },
    };

    /* ================================================================ the card */
    if (typeof document === 'undefined') {
        window.meshwrightFlow = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const REMEMBER = 'meshwright.flow';
    const MISSING = () => t('flow.missing');

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    let choices = logic.readChoices(null);
    let running = false;       // a run is under way (for any tab: there is one at a time)
    let runSteps = [];
    let runTab = null;
    let stopAsked = false;
    let shown = null;          // the flow on screen, for its tab to come back to
    let shownTab = null;       // the tab whose model it is about
    let modelKey = '';

    function loadChoices() {
        try { choices = logic.readChoices(JSON.parse(localStorage.getItem(REMEMBER) || '{}')); }
        catch { choices = logic.readChoices(null); }
    }

    function saveChoices() {
        try { localStorage.setItem(REMEMBER, JSON.stringify(choices)); } catch { /* a preference, not a requirement */ }
    }

    function costPrefs() {
        try {
            const saved = JSON.parse(localStorage.getItem('meshwright.cost') || '{}');
            return saved && typeof saved === 'object' ? saved : {};
        } catch { return {}; }
    }

    function symbol() {
        const s = costPrefs().symbol;
        if (s) return s;
        return C() ? C().currencyFor(navigator.language) : '$';
    }

    const printerNow = () => (window.meshwrightPrinter && window.meshwrightPrinter.current
        ? window.meshwrightPrinter.current() : null);
    const unit = () => ($('selUnit') ? $('selUnit').value : 'mm');
    const nozzleNow = printer => logic.nozzle(printer, $('printerUnit') ? $('printerUnit').value : '');
    const activeTab = () => (window.meshwrightTabs && window.meshwrightTabs.active) || null;

    /* ---------- the inputs ---------- */
    function render() {
        const printer = printerNow();
        $('flowPrinterName').textContent = logic.printerLine(printer, nozzleNow(printer));
        $('flowPrinterName').title = $('flowPrinterName').textContent;
        $('btnFlowPrinter').textContent = printer ? t('common.change_printer') : t('flow.choose_printer');
        for (const s of STEPS) {
            const box = $(`flowStep_${s.id}`);
            box.checked = ticked(choices.steps, s.id);
            box.disabled = running;
        }
        const sizeOn = choices.steps.scale !== false;
        $('flowFixScale').disabled = running || !sizeOn;
        $('flowLongest').disabled = running || !sizeOn;
        $('flowSizeBox').classList.toggle('off', !sizeOn);
        $('flowSizeBox').title = sizeOn ? '' : t('flow.size_off_tip');

        const longest = logic.longest($('flowLongest').value);
        const why = logic.blocked({
            bridge: !!bridge('make_printable'), model: !!app().hasModel, printer,
            steps: logic.chosen(choices), longest,
        });
        $('btnFlowRun').disabled = running || !!why;
        $('btnFlowRun').textContent = running ? t('flow.working') : t('card.flow.title');
        $('btnFlowStop').classList.toggle('hidden', !running);
        if (!running) state(why === 'missing' ? MISSING() : why, why === 'missing' || !!longest.error);
    }

    function state(message, warn) {
        const line = $('flowState');
        line.textContent = message || '';
        line.classList.toggle('hidden', !message);
        line.classList.toggle('warn', !!warn);
    }

    /* Another model on screen: the size choices were about the last one. */
    function followModel() {
        // A report about a model no longer on screen goes (its tab keeps it, tabs.js).
        if (shown && (!app().hasModel || shownTab !== activeTab())) clearReport();
        const key = app().hasModel ? `${activeTab() || ''}|${$('fileName') ? $('fileName').textContent : ''}` : '';
        if (key !== modelKey) {
            modelKey = key;
            if (!running) {
                $('flowFixScale').checked = false;
                $('flowLongest').value = '';
            }
        }
        markOld();
        render();
    }

    /* ---------- the report ---------- */
    function clearReport() {
        shown = null;
        shownTab = null;
        $('flowReport').innerHTML = '';
        $('flowReport').classList.add('hidden');
    }

    function show(flow, tab = activeTab()) {
        shown = flow;
        shownTab = tab;
        const head = logic.headline(flow);
        const rows = logic.rows(flow, { symbol: symbol(), unit: unit() });
        const parts = [`<div class="print-verdict ${head.tone === 'good' ? 'good' : head.tone === 'bad' ? 'bad' : 'warn'}" id="flowHeadline">${text(head.text)}</div>`];
        parts.push('<ul class="flow-rows" id="flowRows">');
        for (const r of rows) {
            parts.push(`<li class="flow-row ${r.tone}" id="flowRow_${text(r.id)}" data-status="${text(r.status)}">`
                + '<div class="flow-row-head">'
                + `<span class="flow-title">${text(r.title)}</span><span class="flow-word">${text(r.word)}</span></div>`
                + (r.detail ? `<div class="flow-detail">${text(r.detail)}</div>` : '')
                + (r.change.length ? `<div class="flow-change">${r.change.map(c => `<span>${text(c)}</span>`).join('')}</div>` : '')
                + (r.issues.length ? `<ul class="flow-issues">${r.issues.map(i => `<li>${text(i)}</li>`).join('')}</ul>` : '')
                + (r.figures.length ? `<div class="flow-figures">${r.figures.map(f => '<div class="cost-fig cost-fig-' + text(f.key) + '">'
                    + `<span class="cost-label">${text(f.label)}</span>`
                    + `<span class="flow-fig-value">${text(f.value)}</span>`
                    + (f.band ? `<span class="cost-band">${text(f.band)}</span>` : '')
                    + '</div>').join('')}</div>` : '')
                + (r.actions.length ? `<div class="flow-actions">${r.actions.map(a =>
                    `<button type="button" class="btn small" data-act="${text(a.act)}">${text(a.label)}</button>`).join('')}</div>` : '')
                + '</li>');
        }
        parts.push('</ul>');
        const lines = logic.summary(flow);
        parts.push(`<div class="flow-summary" id="flowSummary">${lines.map(l => `<p>${text(l)}</p>`).join('')}</div>`);
        const took = logic.took(flow.seconds);
        parts.push(`<p class="hint flow-took">${text(took)}</p>`);
        parts.push(`<p class="hint flow-old hidden" id="flowOld">${text(t('flow.old'))}</p>`);
        const box = $('flowReport');
        box.innerHTML = parts.join('');
        box.classList.remove('hidden');
        markOld();
    }

    /* Undone or changed since: the report still says what the run did, and says that too. */
    function markOld() {
        const note = $('flowOld');
        if (!note || !shown || !shown.after) return;
        const badge = $('stateBadge') ? $('stateBadge').textContent : '';
        const now = Number((badge.match(/#(\d+)/) || [])[1]);
        note.classList.toggle('hidden', !Number.isFinite(now) || now === shown.after.state_id);
    }

    /* ---------- going to another card ---------- */
    function goTo(cardId, focusId) {
        const card = $(cardId);
        if (!card) return;
        const fold = card.querySelector(':scope > details');
        if (fold && !fold.open) fold.open = true;
        card.scrollIntoView({ behavior: 'smooth', block: 'start' });
        if (focusId && $(focusId)) setTimeout(() => $(focusId).focus({ preventScroll: true }), 350);
    }

    function act(which) {
        if (which === 'tick') {
            if (choices.steps.scale === false) { choices.steps.scale = true; saveChoices(); }
            $('flowFixScale').checked = true;
            render();
            const label = $('flowFixScale').closest('label');
            label.scrollIntoView({ behavior: 'smooth', block: 'center' });
            label.classList.remove('flow-flash');
            void label.offsetWidth;          // start the flash again
            label.classList.add('flow-flash');
            state(t('flow.ticked'), false);
            setTimeout(() => $('flowFixScale').focus({ preventScroll: true }), 300);
        } else if (which === 'scale') {
            goTo('cardScale', 'scaleFix');
        } else if (which === 'repair') {
            goTo('cardRepair', 'btnRepair');
        } else if (which === 'walls') {
            goTo('cardWalls', 'btnWallCheck');
        } else if (which === 'hollow') {
            goTo('cardHollow', 'btnHollowDrain');
        } else if (which === 'cost') {
            goTo('cardCost');
        } else if (which === 'cut') {
            goTo('cardCut');
        } else if (which === 'stand') {
            goTo('cardStand');
        } else if (which === 'plinth') {
            goTo('cardPlinth');
        } else if (which === 'colours') {
            goTo('cardColour', 'btnColourReduce');
        } else if (which === 'export') {
            goTo('cardExport');
        } else if (which === 'printer') {
            goTo('cardPrinter', 'btnPrintCheck');
            // The full check lists each problem and can light it up on the model.
            const button = $('btnPrintCheck');
            if (button && !button.disabled) setTimeout(() => button.click(), 400);
        }
    }

    /* ---------- running it ---------- */
    function progressDone(ok) {
        if (!app().progress) return;
        app().progress(ok
            ? { state: 'done', operation: 'make_printable', label: t('card.flow.title'), elapsed: '' }
            : { state: 'error', operation: 'make_printable', label: t('card.flow.title'), error: '' });
    }

    /* `only`: the steps to run instead of the ones ticked, with or without a printer (the
       alert's Fix it: Repair and Flat base need none). Returns the engine's answer. */
    async function run(only) {
        const fn = bridge('make_printable');
        // The alert's steps go by a printer somebody picked, or by none (printer.js, guessed).
        const listed = printerNow();
        const printer = Array.isArray(only) && listed && listed.guessed ? null : listed;
        const steps = Array.isArray(only) ? only.filter(s => IDS.includes(s)) : logic.chosen(choices);
        const longest = Array.isArray(only) ? { mm: 0 } : logic.longest($('flowLongest').value);
        if (running || !fn || (!printer && !Array.isArray(only)) || !app().hasModel || !steps.length || longest.error) {
            render();
            return null;
        }

        running = true;
        stopAsked = false;
        runSteps = steps;
        runTab = activeTab();
        const name = $('fileName') ? $('fileName').textContent : '';
        const args = logic.args({
            printer, steps, fixScale: !Array.isArray(only) && $('flowFixScale').checked && steps.includes('scale'),
            longestMm: steps.includes('scale') ? longest.mm : 0,
            nozzle: nozzleNow(printer), unit: unit(), cost: costPrefs(),
            slicer: $('selSlicer') ? $('selSlicer').value : '',
            align: $('chkAlign') ? $('chkAlign').checked : true,
        });
        render();
        state(logic.running(steps, null), false);
        if (app().progress) {
            app().progress({ state: 'start', operation: 'make_printable', label: t('card.flow.title'),
                eta: 0, eta_text: t('flow.eta') });
        }

        let res;
        try {
            res = await fn(...args);
        } catch (e) {
            res = { success: false, error: t('flow.err.run_error', { error: e && e.message ? e.message : e }) };
        }
        running = false;
        runTab = null;
        $('btnFlowStop').disabled = false;
        $('btnFlowStop').textContent = t('flow.stop');

        if (res && res.stale) {
            // Finished on a model no longer on screen: tabs.js keeps it with its tab.
            progressDone(true);
            if (app().dismissToast) app().dismissToast('make_printable');
            render();
            state(name ? t('flow.finished_on', { name }) : t('flow.finished_other'), false);
            return res;
        }
        if (!res || !res.success || !res.flow) {
            progressDone(false);
            if (app().dismissToast) app().dismissToast('make_printable');
            render();
            state((res && res.error) || t('flow.err.run_failed'), true);
            return res || null;
        }

        const flow = res.flow;
        const moved = !!flow.before && !!flow.after && flow.before.state_id !== flow.after.state_id;
        if (moved) {
            // A new size frames the model afresh; anything else leaves the camera be.
            const resized = logic.dims(flow.before.size_mm) !== logic.dims(flow.after.size_mm);
            if (app().showModel) app().showModel(res, { fresh: resized });
            // A Print check answer on screen was about the model before the run.
            if (window.meshwrightPrinter && window.meshwrightPrinter.clear) window.meshwrightPrinter.clear();
        } else if (app().updateState) {
            app().updateState(res);
        }
        show(flow, res.tab_id ? String(res.tab_id) : activeTab());
        render();
        state('', false);
        progressDone(true);
        const head = logic.headline(flow);
        const lines = logic.summary(flow);
        // Run from the alert (only), the alert's own card says what was done.
        if (app().toast && !Array.isArray(only)) {
            app().toast('make_printable', { kind: head.tone === 'good' ? 'ok' : head.tone === 'bad' ? 'error' : 'warn',
                title: head.text, body: lines[0] || '', ms: 9000 });
        }
        if (app().setStatus && !Array.isArray(only)) {
            app().setStatus(t('flow.status_line', { text: lines[0] || head.text }), head.tone === 'bad' ? 'error' : 'ok', 5000);
        }
        // Run from the alert, the alert says what was done where the person is looking.
        if (!Array.isArray(only)) $('flowReport').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        return res;
    }

    async function stop() {
        if (!running || stopAsked) return;
        stopAsked = true;
        const button = $('btnFlowStop');
        button.disabled = true;
        button.textContent = t('flow.stopping_button');
        state(logic.stopping(null), false);
        const fn = bridge('cancel_make_printable');
        if (!fn) return;
        try {
            const res = await fn();
            if (running) state(logic.stopping(res && res.running), false);
        } catch (e) {
            if (running) {
                stopAsked = false;
                button.disabled = false;
                button.textContent = t('flow.stop');
                state(t('flow.err.stop_error', { error: e && e.message ? e.message : e }), true);
            }
        }
    }

    /* A step's own job started (Repair, Walls, Print check): say which step it is. */
    function onProgress(e) {
        const ev = e && e.detail;
        if (!running || stopAsked || !ev || ev.state !== 'start') return;
        if (runTab && ev.tab_id && String(ev.tab_id) !== String(runTab)) return;
        const step = STEP_OF_JOB[ev.operation];
        if (step && runSteps.includes(step)) {
            state(logic.running(runSteps, step), false);
            if (app().progress) {
                app().progress({ state: 'progress', operation: 'make_printable', label: t('card.flow.title'),
                    body: logic.running(runSteps, step) });
            }
        }
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardFlow')) return;
        loadChoices();
        for (const s of STEPS) {
            const box = $(`flowStep_${s.id}`);
            box.closest('label').title = s.tip;
            box.addEventListener('change', () => {
                choices.steps[s.id] = box.checked;
                saveChoices();
                render();
            });
        }
        $('flowFixScale').addEventListener('change', () => { state('', false); render(); });
        $('flowLongest').addEventListener('input', render);
        $('flowLongest').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); run(); } });
        $('btnFlowRun').addEventListener('click', () => run());
        $('btnFlowStop').addEventListener('click', stop);
        $('btnFlowPrinter').addEventListener('click', () => {
            if (window.meshwrightPrinter && window.meshwrightPrinter.goTo) window.meshwrightPrinter.goTo();
        });
        // One listener for every button the report draws, however often it is redrawn.
        $('flowReport').addEventListener('click', e => {
            const button = e.target.closest('button[data-act]');
            if (button) act(button.dataset.act);
        });

        document.addEventListener('meshwright:printer', render);
        document.addEventListener('meshwright:progress', onProgress);
        if ($('printerUnit')) $('printerUnit').addEventListener('change', render);
        // Every new state of the model, a tab shown, a model closed: app.js rewrites the badge.
        if ($('stateBadge')) {
            new MutationObserver(followModel)
                .observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
        followModel();
    });

    window.meshwrightFlow = {
        logic,
        refresh: render,
        // Each model tab keeps its own report (tabs.js): taken when the tab is left,
        // put back when it is shown again (null clears the card).
        snapshot: () => shown,
        restore: flow => { if (flow && Array.isArray(flow.steps)) show(flow); else clearReport(); },
        get running() { return running; },
        runSteps: steps => run(steps),
    };
})();
