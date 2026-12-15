/*
 * The alert when a model opens: what would go wrong in the slicer, in one card over the
 * view, with the fix one click away.
 *
 * A model from a generator often has open holes, faces turned the wrong way, or a base
 * that only touches the plate (round feet, a lumpy bottom). The Health card lists all of
 * that, but someone who has just opened a model looks at the model, not at the panel.
 * So when a file opens with a problem that matters to the print, a card says so in a
 * sentence each, and offers:
 *
 *   Fix it            Repair, and Flat base when it needs one (Make printable's own
 *                     steps, run through flow.js runSteps: no printer needed, each change
 *                     its own Undo step). The card then says what was done.
 *   Export as it is   the Export card, for someone who wants the file anyway.
 *   Show me where     every problem spot lit up on the model at once.
 *
 * It shows only for a file just opened (not a tab shown again, not after a change),
 * only for problems worth stopping for (not duplicate vertices), and not at all once
 * "Don't show this when a model opens" is clicked (Health card's tick brings it back).
 * Opening another model, another tab or any other change to the model puts it away.
 *
 * The Health card's Save checkup report is here too: every check on the model, as a
 * web page to keep, send or print (export_checkup, engine/checkup.py), for the printer
 * chosen in Print check and the material and price of Cost and time. The card offers it
 * after Fix it as well.
 *
 * The wording and the rules are in `logic` (tests/test_alert_logic.cjs); the base is
 * measured by the engine (check_base, engine/base.py).
 * Exposes window.meshwrightAlert = { logic, opened, hide, saveCheckup }.
 */
(function () {
    'use strict';

    // Findings worth an alert, in the order they are named; and what each one does to the print.
    const MESH = {
        holes: {
            short: it => (it.count === 1 ? '1 open hole' : `${it.count || 'some'} open holes`),
            line: 'Where the surface is open the slicer cannot tell inside from outside, so those parts may print '
                + 'wrong or not at all.',
        },
        nonmanifold: {
            short: () => 'tangled edges',
            line: 'Some edges are shared by three or more faces, which leaves the slicer guessing what is solid.',
        },
        inverted: {
            short: () => 'an inside-out model',
            line: 'Every face points inward, so the slicer would print it as a hole.',
        },
        inside_out: {
            short: it => (it.count === 1 ? 'an inside-out piece' : 'inside-out pieces'),
            line: 'A piece that is inside out is printed as a hole, or left out.',
        },
        winding: {
            short: () => 'faces turned the wrong way',
            line: 'Faces turned the wrong way leave the slicer guessing which side is solid.',
        },
    };
    const REPAIRS = Object.keys(MESH);
    const OFF_KEY = 'meshwright.alert';

    /* 18, 2.5, 0.06: enough figures to tell sizes apart, never a trail of zeros. */
    function num(v) {
        const n = Number(v);
        if (!Number.isFinite(n)) return '?';
        const a = Math.abs(n);
        if (a >= 100) return String(Math.round(n));
        if (a >= 10) return String(Number(n.toFixed(1)));
        if (a >= 1) return String(Number(n.toFixed(2)));
        return a === 0 ? '0' : String(Number(n.toPrecision(2)));
    }

    const logic = {
        MESH, REPAIRS,

        /* What is worth saying, in order: [{id, short, line, location}]. `analysis` is the
           engine's (issues), `base` check_base's base (or null when not measured); `resin`:
           the printer chosen is a resin one, whose prints stand on supports, so the base is
           not a problem there (Make printable's Flat base leaves it too). */
        findings(analysis, base, { resin = false } = {}) {
            const issues = (analysis && Array.isArray(analysis.issues)) ? analysis.issues : [];
            const out = [];
            const scale = issues.find(i => i && i.id === 'scale');
            if (scale) {
                const longest = analysis.stats && analysis.stats.max_dimension_mm;
                out.push({
                    id: 'scale', short: 'a size that looks wrong',
                    line: `It is ${num(longest)} mm on its longest side, so it was probably made in other units. `
                        + 'Put the size right first: the other checks mean little until then.',
                    location: null,
                });
            }
            for (const id of REPAIRS) {
                const it = issues.find(i => i && i.id === id);
                if (it) out.push({ id, short: MESH[id].short(it), line: MESH[id].line, location: it.location || null });
            }
            if (base && base.uneven && !resin) {
                out.push({ id: 'base', short: 'an uneven base', line: String(base.words || ''), location: base.location || null });
            }
            return out;
        },

        /* "3 open holes and an uneven base found" */
        title(findings) {
            const names = (findings || []).map(f => f.short);
            if (!names.length) return '';
            let said;
            if (names.length === 1) said = names[0];
            else if (names.length === 2) said = `${names[0]} and ${names[1]}`;
            else if (names.length === 3) said = `${names[0]}, ${names[1]} and ${names[2]}`;
            else said = `${names[0]}, ${names[1]} and ${names.length - 2} more problems`;
            return `${said.charAt(0).toUpperCase()}${said.slice(1)} found`;
        },

        /* The Make printable steps Fix it runs (empty: nothing it can fix by itself). */
        fixSteps(findings, base) {
            const ids = new Set((findings || []).map(f => f.id));
            if (ids.has('scale')) return [];                 // a wrong size first: base and walls mean nothing yet
            const steps = [];
            if (REPAIRS.some(id => ids.has(id))) steps.push('repair');
            if (ids.has('base') && base && (base.flatten_mm != null || base.level_matrix)) steps.push('base');
            return steps;
        },

        /* The main button: {act, label, title}, or null. */
        primary(findings, base) {
            const ids = new Set((findings || []).map(f => f.id));
            if (ids.has('scale')) {
                return { act: 'scale', label: 'Put the size right', title: 'Open Fix scale, to give the model its real size' };
            }
            const steps = logic.fixSteps(findings, base);
            if (steps.length) {
                // A flat base a few degrees off is levelled by a cut or a small turn (engine/base.py);
                // which one is decided again after Repair, so the title promises neither.
                const fix = base && base.tilt_deg != null ? 'level its base' : 'cut a flat base';
                const what = steps.length === 2 ? `Repair it and ${fix}`
                    : steps[0] === 'repair' ? 'Repair it' : fix.charAt(0).toUpperCase() + fix.slice(1);
                return { act: 'fix', label: 'Fix it',
                    title: `${what}. Each change is its own step, so Undo takes it back.` };
            }
            if (ids.has('base')) {
                return { act: 'stand', label: 'Stand it another way',
                    title: 'Open Stand for printing, to find a side it stands on' };
            }
            return null;
        },

        /* Every problem spot as one highlight for the viewer ({points, total, center, extent}), or null. */
        where(findings) {
            const points = [];
            let total = 0;
            for (const f of findings || []) {
                const loc = f.location;
                if (!loc || !Array.isArray(loc.points)) continue;
                for (const p of loc.points) if (Array.isArray(p) && p.length === 3 && p.every(Number.isFinite)) points.push(p);
                total += Number(loc.total) || loc.points.length;
            }
            if (!points.length) return null;
            const lo = [0, 1, 2].map(k => Math.min(...points.map(p => p[k])));
            const hi = [0, 1, 2].map(k => Math.max(...points.map(p => p[k])));
            const step = Math.max(1, Math.ceil(points.length / 800));
            return {
                points: points.filter((_, i) => i % step === 0), total,
                center: lo.map((v, k) => (v + hi[k]) / 2),
                extent: Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]),
            };
        },

        /* What Fix it did, from Make printable's answer: {title, tone, lines}. */
        fixed(res) {
            const flow = res && res.flow;
            if (!res || !res.success || !flow) {
                return { title: 'Not fixed', tone: 'bad',
                    lines: [String((res && res.error) || 'The fix could not run. Try again, or open Repair.')] };
            }
            const steps = Array.isArray(flow.steps) ? flow.steps : [];
            const lines = steps.map(s => `${s.title}: ${s.detail || ''}`.trim());
            const after = flow.after || {};
            const left = steps.some(s => s.status === 'failed' || s.status === 'kept' || s.status === 'advice');
            const good = !left && after.watertight && !after.critical;
            return {
                title: good ? 'Fixed: ready to export' : 'Partly fixed',
                tone: good ? 'good' : 'warn',
                lines: good ? lines : lines.concat(['The Health card lists what is left.']),
            };
        },

        /* The printer, if somebody picked it: the one shown before anybody has is no printer
           here (it may be a resin one, and the base would go unsaid). */
        picked(printer) {
            return printer && !printer.guessed ? printer : null;
        },

        /* export_checkup's arguments: the printer of Print check, the unit of Export, Cost and
           time's material and price (the price that suits the printer's kind), its money sign. */
        checkupArgs({ printer = null, unit = 'mm', cost = {}, symbol = '' } = {}) {
            const prefs = cost && typeof cost === 'object' ? cost : {};
            const resin = !!printer && printer.technology === 'resin';
            const price = v => (Number.isFinite(Number(v)) && Number(v) > 0 ? Number(v) : 0);
            const infill = Number(prefs.infill);
            return [
                (printer && printer.id) || '',
                ['mm', 'cm', 'in'].includes(unit) ? unit : 'mm',
                typeof prefs.material === 'string' && prefs.material ? prefs.material : 'PLA',
                Number.isFinite(infill) ? Math.min(100, Math.max(0, infill)) : 15,
                resin ? 0 : price(prefs.perKg),
                resin ? price(prefs.perLitre) : 0,
                resin ? 0 : (Number(printer && printer.holds) || 0),
                String(symbol || '').slice(0, 4),
            ];
        },

        /* Show it at all: a file just opened (not a tab shown again, nor Undo back to how it
           opened, which says "load" too but can redo), not turned off, something to say. */
        shouldShow({ operation = '', tabSwitch = false, canUndo = false, canRedo = false, off = false, findings = [] } = {}) {
            return !off && !tabSwitch && !canUndo && !canRedo && /^load/.test(String(operation || ''))
                && findings.length > 0;
        },
        /* The same test before asking the engine about the base. */
        fresh(res, view) {
            return !!res && /^load/.test(String(res.operation || '')) && !(view && view.tabSwitch)
                && !res.can_undo && !res.can_redo;
        },
    };

    if (typeof document === 'undefined') {
        window.meshwrightAlert = { logic };
        return;
    }

    /* ================================================================ the card */
    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const activeTab = () => (window.meshwrightTabs && window.meshwrightTabs.active) || null;
    const unit = () => ($('selUnit') ? $('selUnit').value : 'mm');
    const badgeState = () => Number((($('stateBadge') && $('stateBadge').textContent) || '').match(/#(\d+)/)?.[1]);

    let shown = null;          // {tab, state, findings, base} while the card is up
    let fixing = false;
    let ask = 0;               // the newest opening, so a slow base check for an older one is dropped

    function off() {
        try { return localStorage.getItem(OFF_KEY) === 'off'; } catch { return false; }
    }

    function setOff(value) {
        try {
            if (value) localStorage.setItem(OFF_KEY, 'off'); else localStorage.removeItem(OFF_KEY);
        } catch { /* a preference, not a requirement */ }
        if ($('chkOpenAlert')) $('chkOpenAlert').checked = !value;
    }

    function costPrefs() {
        try {
            const saved = JSON.parse(localStorage.getItem('meshwright.cost') || '{}');
            return saved && typeof saved === 'object' ? saved : {};
        } catch { return {}; }
    }

    async function saveCheckup() {
        const a = api();
        const say = (msg, kind) => { if (app().setStatus) app().setStatus(msg, kind, 5000); };
        if (!a || typeof a.export_checkup !== 'function') {
            say('This copy of Meshwright cannot save a checkup report yet: run install.bat again to bring it up to date.', 'error');
            return;
        }
        const printer = logic.picked(window.meshwrightPrinter && window.meshwrightPrinter.current
            ? window.meshwrightPrinter.current() : null);
        const C = window.meshwrightCost && window.meshwrightCost.logic;
        const prefs = costPrefs();
        const symbol = prefs.symbol || (C ? C.currencyFor(navigator.language) : '');
        const button = $('btnCheckup');
        if (button) { button.disabled = true; button.textContent = 'Checking…'; }
        try {
            const res = await a.export_checkup(...logic.checkupArgs({ printer, unit: unit(), cost: prefs, symbol }));
            if (!res || res.canceled) return;
            if (!res.success) { say(res.error || 'The checkup report could not be saved. Try again.', 'error'); return; }
            say(`Checkup report saved: ${String(res.path).split(/[\\/]/).pop()}`, 'ok');
        } catch (e) {
            say(`The checkup report could not be saved: ${e && e.message ? e.message : e}. Try again.`, 'error');
        } finally {
            if (button) { button.disabled = !app().hasModel; button.textContent = 'Save checkup report…'; }
        }
    }

    function hide() {
        shown = null;
        const card = $('printAlert');
        if (!card) return;
        card.classList.add('hidden');
        card.innerHTML = '';
        if (window.viewer && window.viewer.clearHighlight) window.viewer.clearHighlight();
    }

    function goTo(cardId) {
        const card = $(cardId);
        if (!card) return;
        const fold = card.querySelector(':scope > details');
        if (fold && !fold.open) fold.open = true;
        card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    /* Below the view's toolbar, however many rows it has wrapped into. */
    function place(card) {
        const tools = document.querySelector('.viewport-tools');
        const view = $('dropZone');
        if (!tools || !view) return;
        const below = tools.getBoundingClientRect().bottom - view.getBoundingClientRect().top;
        card.style.top = `${Math.max(0, Math.round(below + 12))}px`;
    }

    function draw({ title, tone, lines, buttons, links }) {
        const card = $('printAlert');
        card.className = `print-alert ${tone}`;
        card.innerHTML = '<div class="print-alert-head">'
            + `<span class="print-alert-title" id="printAlertTitle">${text(title)}</span>`
            + '<button type="button" class="toast-x" data-act="close" title="Close" aria-label="Close">×</button></div>'
            + `<ul class="print-alert-lines">${lines.map(l => `<li>${text(l)}</li>`).join('')}</ul>`
            + (buttons.length ? `<div class="print-alert-buttons">${buttons.map(b =>
                `<button type="button" class="btn ${b.primary ? 'btn-primary' : ''}" data-act="${text(b.act)}"`
                + ` title="${text(b.title || '')}"${b.disabled ? ' disabled' : ''}>${text(b.label)}</button>`).join('')}</div>` : '')
            + (links.length ? `<div class="print-alert-links">${links.map(l =>
                `<button type="button" class="link" data-act="${text(l.act)}">${text(l.label)}</button>`).join('')}</div>` : '');
        place(card);
    }

    function drawFindings() {
        const { findings, base } = shown;
        const main = logic.primary(findings, base);
        const buttons = [];
        if (main) buttons.push({ ...main, primary: true, disabled: fixing });
        buttons.push({ act: 'export', label: 'Export as it is', title: 'Open Export file: the model saves as it is' });
        const links = [];
        if (logic.where(findings)) links.push({ act: 'where', label: 'Show me where' });
        links.push({ act: 'never', label: 'Don’t show this when a model opens' });
        draw({
            title: fixing ? 'Fixing…' : logic.title(findings), tone: 'warn',
            lines: ['Your slicer will open it as it is, but:', ...findings.map(f => f.line)],
            buttons, links,
        });
    }

    async function fix() {
        if (!shown || fixing) return;
        const steps = logic.fixSteps(shown.findings, shown.base);
        const flow = window.meshwrightFlow;
        if (!steps.length || !flow || !flow.runSteps) return;
        fixing = true;
        drawFindings();
        let res;
        try { res = await flow.runSteps(steps); } catch (e) { res = { success: false, error: String(e && e.message || e) }; }
        fixing = false;
        if (!shown) return;                                   // put away meanwhile (another model)
        if (res && res.stale) { hide(); return; }
        if (!res) {
            // Make printable was busy, or could not start: say so where the button was.
            res = { success: false, error: 'Make printable is busy with another run. Try again when it has finished.' };
        }
        const said = logic.fixed(res);
        shown.state = badgeState();
        shown.done = true;
        draw({
            title: said.title, tone: said.tone, lines: said.lines,
            buttons: [{ act: 'export', label: 'Export…', primary: said.tone === 'good', title: 'Open Export file' },
                { act: 'flow', label: 'Make printable…', title: 'Every step for your printer: walls, print check, cost' }],
            links: [{ act: 'checkup', label: 'Save checkup report…' }],
        });
    }

    function onClick(e) {
        const b = e.target.closest('button[data-act]');
        if (!b || !shown) return;
        const act = b.dataset.act;
        if (act === 'close') hide();
        else if (act === 'fix') fix();
        else if (act === 'export') { hide(); goTo('cardExport'); }
        else if (act === 'flow') { hide(); goTo('cardFlow'); }
        else if (act === 'scale') { hide(); goTo('cardScale'); }
        else if (act === 'stand') { hide(); goTo('cardStand'); }
        else if (act === 'checkup') saveCheckup();
        else if (act === 'never') { setOff(true); hide(); if (app().setStatus) app().setStatus('The alert is off. The Health card can turn it back on.', 'ok', 5000); }
        else if (act === 'where') {
            const loc = logic.where(shown.findings);
            if (loc && window.viewer && window.viewer.highlight) window.viewer.highlight(loc);
        }
    }

    /* app.js, after a model is drawn: a file just opened is checked; anything else puts the card away. */
    async function opened(res, view) {
        const tabSwitch = !!(view && view.tabSwitch);
        const operation = res && res.operation;
        if (!logic.fresh(res, view)) {
            ask++;                                            // a base check under way was for another model
            if (shown && !fixing && (tabSwitch || shown.tab !== activeTab())) hide();
            return;
        }
        hide();
        if (off() || !res || !res.analysis) return;
        const mine = ++ask;
        const tab = activeTab();
        let base = null;
        const fn = api() && typeof api().check_base === 'function' ? api().check_base : null;
        const state = badgeState();
        if (fn) {
            try {
                const answer = await fn(unit());
                // Measured on the model this card is about, not one shown since.
                if (answer && answer.success && answer.state_id === state) base = answer.base || null;
            } catch { /* the base is a nicety: the mesh findings still stand */ }
        }
        if (mine !== ask || activeTab() !== tab || badgeState() !== state) return;   // another model meanwhile
        const printer = logic.picked(window.meshwrightPrinter && window.meshwrightPrinter.current
            ? window.meshwrightPrinter.current() : null);
        const findings = logic.findings(res.analysis, base, { resin: !!printer && printer.technology === 'resin' });
        if (!logic.shouldShow({ operation, tabSwitch, canUndo: !!res.can_undo, canRedo: !!res.can_redo,
            off: off(), findings })) return;
        shown = { tab, state: badgeState(), findings, base };
        drawFindings();
    }

    document.addEventListener('DOMContentLoaded', () => {
        const card = $('printAlert');
        if (!card) return;
        card.addEventListener('click', onClick);
        if ($('btnCheckup')) $('btnCheckup').addEventListener('click', saveCheckup);
        if ($('chkOpenAlert')) {
            $('chkOpenAlert').checked = !off();
            $('chkOpenAlert').addEventListener('change', () => setOff(!$('chkOpenAlert').checked));
        }
        // Any change to the model, Undo, another tab: the card was about the model as it opened.
        if ($('stateBadge')) {
            new MutationObserver(() => {
                if (!shown || fixing) return;
                if (shown.tab !== activeTab() || badgeState() !== shown.state) hide();
            }).observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
    });

    window.meshwrightAlert = { logic, opened, hide, saveCheckup };
})();
