/*
 * Compare printers, in Before you print: the model on screen on several printers side by
 * side (compare_printers, engine/compare.py), and which one to print it on, with why.
 *
 * For each printer: whether the model fits its plate, how much of its detail is finer
 * than the printer can make, whether its colours fit the printer's slots (a painted
 * model), and the material, money and time. The engine picks the best and says why in a
 * sentence; that sentence heads the answer and the best printer's block is marked.
 *
 * The printers: all of My printers unless the person chooses others (up to 8), in the
 * small "Choose the printers" fold: My printers ticked, and any printer from the list
 * added beside them. The material and infill are Cost and time's, and the size unit is
 * Export file's, as the other cards take them; nothing new to set.
 *
 * Comparing changes nothing (no Undo step). It runs when Compare is pressed, not by
 * itself: the first time on a big model it measures the walls for a few seconds. An
 * answer for a model that has since changed is dropped; one for choices that have since
 * changed stays, dimmed, with a line saying so. "Use this printer" chooses it in Print
 * check (meshwrightPrinter.choose).
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_compare_logic.cjs). Cost and time's logic (cost.js) words the grams,
 * millilitres, money and durations, so they read the same in both cards.
 *
 * Exposes window.meshwrightCompare = { logic }.
 */
(function () {
    'use strict';

    const MAX = 8;                     // engine/compare.py MAX_PRINTERS
    const PREFIX = 'my|';
    const HEADING = 'My printers';     // the maker the engine gives My printers
    const UNITS = ['mm', 'cm', 'in'];
    const UNIT_WORDS = { cm: 'centimetres', in: 'inches' };
    const NOISE = 0.001;               // engine/compare.py LOST_NOISE: less than this is noise at the edges

    const costLogic = () => (typeof window !== 'undefined' && window.meshwrightCost && window.meshwrightCost.logic) || null;

    const isMine = m => !!m && (typeof m === 'string'
        ? m.toLowerCase().startsWith(PREFIX)
        : (m.mine === true || String(m.id || '').toLowerCase().startsWith(PREFIX)));
    const uniq = list => [...new Set(list)];
    const ids = v => (Array.isArray(v) ? uniq(v.map(x => String(x == null ? '' : x).trim().slice(0, 120)).filter(Boolean)) : []);
    const plural = (n, one, many) => `${n} ${Number(n) === 1 ? one : (many || `${one}s`)}`;
    const num = v => (v == null || v === '' ? NaN : Number(v));

    const logic = {
        MAX, HEADING,

        /* What is remembered: {custom: null | [ids ticked], extra: [ids added from the list]}.
           custom null means "all of My printers", so one added later is compared too. */
        cleanPrefs(saved) {
            const s = saved && typeof saved === 'object' ? saved : {};
            return {
                custom: Array.isArray(s.custom) ? ids(s.custom).slice(0, 64) : null,
                extra: ids(s.extra).filter(id => !isMine(id)).slice(0, 32),
            };
        },

        /* A printer as the list calls it: one of mine by its nickname, others by maker
           and model ("Creality K1", not "Creality Creality K1"). */
        nameOf(machine) {
            if (!machine) return '';
            const maker = String(machine.maker || '').trim();
            const model = String(machine.model || '').trim();
            if (isMine(machine)) return model || String(machine.id || '');
            if (maker && model.toLowerCase().startsWith(maker.toLowerCase())) return model;
            return `${maker} ${model}`.trim() || String(machine.id || '');
        },

        /* Mine, in the order they are kept (list_printers `mine`), else as listed. */
        mine(machines, order) {
            const list = (machines || []).filter(m => isMine(m));
            if (!Array.isArray(order) || !order.length) return list;
            const at = id => { const i = order.indexOf(id); return i < 0 ? order.length : i; };
            return list.map((m, i) => [m, i]).sort((a, b) => (at(a[0].id) - at(b[0].id)) || (a[1] - b[1])).map(p => p[0]);
        },

        /* The chooser: every printer of mine, then those added, each ticked or not, and
           the ids ticked (at most MAX, in the order listed). `loaded`: the printer list
           has arrived (before it, the engine is asked for My printers itself). */
        selection(machines, order, prefs) {
            const all = machines || [];
            const p = logic.cleanPrefs(prefs);
            const byId = new Map(all.map(m => [m.id, m]));
            const mine = logic.mine(all, order);
            const extras = p.extra.map(id => byId.get(id)).filter(m => m && !isMine(m));
            const listed = [...mine, ...extras];
            const wanted = new Set(p.custom || mine.map(m => m.id));
            const ticked = listed.map(m => m.id).filter(id => wanted.has(id)).slice(0, MAX);
            const on = new Set(ticked);
            return {
                loaded: all.length > 0, custom: !!p.custom, mineCount: mine.length, ticked,
                rows: listed.map(m => {
                    const mineToo = isMine(m);
                    const what = mineToo ? String(m.based_on_name || (m.based_on ? m.based_on : 'Your own design')) : '';
                    const name = logic.nameOf(m);
                    return { id: m.id, name, mine: mineToo, extra: !mineToo, ticked: on.has(m.id),
                        machine: what && what.toLowerCase() !== name.toLowerCase() ? what : '',
                        resin: m.technology === 'resin' };
                }),
            };
        },

        /* Ticking or unticking one: {prefs} or {prefs, error} (the 9th is refused). */
        tick(prefs, sel, id, on) {
            const p = logic.cleanPrefs(prefs);
            let now = (sel && sel.ticked ? sel.ticked : []).slice();
            if (on) {
                if (now.includes(id)) return { prefs: p };
                if (now.length >= MAX) return { prefs: p, error: `Compare up to ${MAX} printers at a time. Untick one first.` };
                now.push(id);
            } else {
                now = now.filter(x => x !== id);
            }
            return { prefs: { ...p, custom: now } };
        },

        /* Adding one from the list: listed and ticked; {prefs} or {prefs, error}. */
        add(prefs, sel, id, machines) {
            const p = logic.cleanPrefs(prefs);
            const machine = (machines || []).find(m => m.id === id);
            if (!machine) return { prefs: p, error: 'That printer is not in the list any more. Choose another.' };
            const ticked = (sel && sel.ticked ? sel.ticked : []).slice();
            if (ticked.includes(id)) return { prefs: p };
            if (ticked.length >= MAX) return { prefs: p, error: `Compare up to ${MAX} printers at a time. Untick one first.` };
            const extra = isMine(machine) ? p.extra : [...p.extra.filter(x => x !== id), id];
            return { prefs: { extra, custom: [...ticked, id] } };
        },

        /* Taking an added printer off the list. */
        remove(prefs, sel, id) {
            const p = logic.cleanPrefs(prefs);
            return { prefs: { extra: p.extra.filter(x => x !== id),
                custom: (sel && sel.ticked ? sel.ticked : []).filter(x => x !== id) } };
        },

        /* "Add a printer…": every other printer, grouped by maker A to Z. */
        addOptions(machines, listedIds) {
            const listed = new Set(listedIds || []);
            const groups = new Map();
            for (const m of machines || []) {
                if (isMine(m) || listed.has(m.id)) continue;
                const maker = String(m.maker || 'Other');
                if (!groups.has(maker)) groups.set(maker, []);
                const model = String(m.model || m.id);
                groups.get(maker).push({ value: m.id, label: `${model}${m.installed ? ' (on this PC)' : ''}` });
            }
            return [...groups.keys()].sort((a, b) => a.localeCompare(b)).map(maker => ({ maker, options: groups.get(maker) }));
        },

        /* The line under the hint: which printers Compare uses. */
        whichLine(sel) {
            if (!sel || !sel.loaded) return 'Compares all of My printers.';
            if (!sel.rows.length) return 'No printers to compare yet.';
            const names = sel.rows.filter(r => r.ticked).map(r => r.name);
            if (!names.length) return 'No printers ticked.';
            const shown = names.length > 3 ? `${names.slice(0, 2).join(', ')} and ${names.length - 2} more` : logic.and(names);
            if (!sel.custom) {
                return sel.mineCount > MAX ? `The first ${MAX} of My printers: ${shown}.` : `My printers: ${shown}.`;
            }
            return `${shown}.`;
        },

        and(list) {
            if (list.length <= 1) return list.join('');
            return `${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}`;
        },

        /* Whether Compare can be pressed, and what to say when it cannot. */
        ready({ sel, hasModel, hasBridge, busy } = {}) {
            if (!hasModel) return { can: false, state: 'Open a model to compare printers for it.' };
            if (!hasBridge) return { can: false, state: '' };
            if (busy) return { can: false, state: '' };
            // Until the printer list arrives, the printers ticked are not known yet.
            if (sel && !sel.loaded) return { can: false, state: 'Reading the printer list…' };
            if (sel && sel.loaded && !sel.rows.length) {
                return { can: false, state: 'You have no printers in My printers yet. Add the printers to compare under '
                    + 'Choose the printers, or add your own in Print check with ☆ Add to My printers.' };
            }
            if (sel && sel.loaded && !sel.ticked.length) {
                return { can: false, state: 'Tick at least one printer under Choose the printers.' };
            }
            return { can: true, state: '' };
        },

        /* What compare_printers is sent, in its order: the printer ids (null before the
           printer list arrives: the engine then takes My printers), Cost and time's
           material and infill, Export file's unit, and the prices typed in Cost and time
           (used for printers with no price of their own). */
        args({ sel, material, infill, unit, perKg = 0, perLitre = 0 } = {}) {
            const c = costLogic();
            const m = c ? c.material(material) : (String(material || '').toUpperCase() || 'PLA');
            const i = c ? c.clampInfill(infill) : Math.max(0, Math.min(100, Math.round(num(infill)) || 15));
            const price = v => { const n = Number(String(v == null ? '' : v).replace(',', '.')); return Number.isFinite(n) && n > 0 ? Math.min(100000, n) : 0; };
            return [sel && sel.loaded ? sel.ticked.slice() : null, m, i, UNITS.includes(unit) ? unit : 'mm',
                price(perKg), price(perLitre)];
        },

        /* The settings line: what the filament is counted as, and the unit when it is not mm. */
        settingsLine({ material, infill, unit, anyFilament = true } = {}) {
            const a = logic.args({ material, infill, unit });
            const parts = [];
            if (anyFilament) parts.push(`Filament counted as ${a[1]} at ${a[2]} % infill, as set in Cost and time.`);
            if (UNIT_WORDS[a[3]]) parts.push(`Sized as made in ${UNIT_WORDS[a[3]]}, as set in Export file.`);
            return parts.join(' ');
        },

        /* A share of the surface as people read it: "12 %", "3 %", "0.4 %". */
        pct(share) {
            const p = (Number(share) || 0) * 100;
            if (p >= 1) return `${Math.round(p)} %`;
            return `${Math.max(0.1, Math.round(p * 10) / 10)} %`;
        },

        mm(value) {
            const v = Number(value);
            return Number.isFinite(v) ? String(Math.round(v * 1000) / 1000) : '?';
        },

        dims(list) {
            return (Array.isArray(list) ? list : []).map(v => String(Math.round(Number(v) || 0))).join(' × ');
        },

        /* How far off an estimate may be, beside it; or that it follows the slicer. */
        band(fraction, calibrated) {
            if (calibrated) return { text: 'matched to your slicer', tone: 'good' };
            const p = Math.round((Number(fraction) || 0) * 100);
            return p > 0 ? { text: `give or take ${p} %`, tone: 'warn' } : null;
        },

        /* ---------- one printer's figures, each {key, label, value, tone, sub, band, title} ---------- */
        fitCell(fit) {
            const cell = { key: 'fit', label: 'Fits', sub: '', band: null, title: '' };
            if (!fit) return { ...cell, value: 'plate size not known', tone: 'muted' };
            const parts = Number(fit.parts) || 1;
            const where = `${logic.dims(fit.size_mm)} mm on a ${logic.dims(fit.build_mm)} mm plate`;
            if (fit.fits) {
                return { ...cell, value: '✓ fits', tone: 'good', sub: parts > 1 ? `all ${parts} parts` : '',
                    title: `${parts > 1 ? 'Its largest part is ' : ''}${where}` };
            }
            const scale = Math.min(0.99, Math.max(0.01, Number(fit.largest_scale) || 0));
            return { ...cell, value: `too big: fits at ${scale.toFixed(2)}×`, tone: 'bad',
                sub: `${parts > 1 ? 'largest part ' : ''}${where}`,
                title: `Printed at ${Math.round(scale * 100)} % of this size it fits. Or cut it into parts (Cut card).` };
        },

        detailCell(d, fit) {
            const cell = { key: 'detail', label: 'Detail', band: null,
                title: 'A quick measurement for choosing between printers. Print check measures the one you choose exactly.' };
            if (!d) return { ...cell, value: 'not measured', tone: 'muted', sub: '' };
            // Measured at the model's size, which this printer cannot hold: say so, or
            // "keeps all detail" next to "too big" reads as a contradiction.
            if (fit && fit.fits === false) {
                return { ...cell, value: 'not judged', tone: 'muted', sub: 'the model does not fit at this size' };
            }
            const lost = Number(d.lost_share) || 0;
            const fragile = Number(d.fragile_share) || 0;
            if (!d.keeps_all && lost >= NOISE) {
                return { ...cell, value: `about ${logic.pct(lost)} too fine`, tone: 'bad',
                    sub: `finer than the ${logic.mm(d.min_feature_mm)} mm it can make` };
            }
            if (fragile >= NOISE) {
                return { ...cell, value: `about ${logic.pct(fragile)} fragile`, tone: 'warn', sub: 'thin enough to break' };
            }
            return { ...cell, value: 'keeps all detail', tone: 'good', sub: `down to ${logic.mm(d.min_feature_mm)} mm` };
        },

        coloursCell(c) {
            if (!c) return null;
            const cell = { key: 'colours', label: 'Colours', band: null, title: '' };
            if (c.note) return { ...cell, value: 'one colour', tone: 'muted', sub: 'paint it afterwards', title: String(c.note) };
            const used = Math.max(0, Math.round(Number(c.used) || 0));
            const holds = Math.max(0, Math.round(Number(c.holds) || 0));
            const byHand = Math.max(0, Math.round(Number(c.by_hand) || 0));
            const changes = Math.max(0, Math.round(Number(c.changes) || 0));
            if (used <= 1) return { ...cell, value: 'one filament', tone: 'good', sub: '' };
            if (!byHand) {
                return { ...cell, value: `holds all ${used}`, tone: 'good',
                    sub: changes ? plural(changes, 'filament change') : '' };
            }
            return { ...cell, value: plural(byHand, 'swap', 'swaps') + ' by hand', tone: 'warn',
                sub: `${used} filaments, it holds ${holds}`,
                title: 'You stop the print and change the spool yourself this many times.' };
        },

        materialCell(e) {
            if (!e) return null;
            const c = costLogic();
            const resin = e.technology === 'resin';
            const purge = Number(e.purge_g) || 0;
            const band = logic.band(e.band && e.band.material, e.calibrated);
            if (resin) {
                return { key: 'material', label: 'Resin', value: c ? c.ml(e.ml) : `${e.ml} ml`, tone: '', sub: '', band, title: '' };
            }
            const grams = (Number(e.grams) || 0) + purge;
            return { key: 'material', label: 'Filament', value: c ? c.grams(grams) : `${Math.round(grams)} g`, tone: '',
                sub: purge > 0 ? `${c ? c.grams(purge) : `${purge} g`} of it purged` : '', band, title: '' };
        },

        costCell(e, symbol) {
            if (!e || e.cost == null || e.cost === '') return null;
            const c = costLogic();
            return { key: 'cost', label: 'Cost', value: c ? c.money(e.cost, symbol) : String(e.cost), tone: '', sub: '',
                band: logic.band(e.band && e.band.material, e.calibrated), title: '' };
        },

        timeCell(e) {
            if (!e) return null;
            const c = costLogic();
            const value = e.duration || (c ? c.duration(e.seconds) : '');
            return { key: 'time', label: 'Time', value: value || '?', tone: '', sub: '',
                band: logic.band(e.band && e.band.time, e.calibrated), title: '' };
        },

        /* One printer in words. `ctx`: {symbol, best (id), current (id chosen in Print check)}. */
        describeRow(row, ctx = {}) {
            const r = row || {};
            const base = { id: String(r.id || ''), name: String(r.name || r.id || 'Printer'), mine: isMine(r),
                best: !!ctx.best && ctx.best === r.id, current: !!ctx.current && ctx.current === r.id };
            if (r.error) return { ...base, error: String(r.error), cells: [], note: '' };
            const e = r.estimate || null;
            const cells = [logic.fitCell(r.fit), logic.detailCell(r.detail, r.fit), logic.coloursCell(r.colours),
                logic.materialCell(e), logic.costCell(e, ctx.symbol), logic.timeCell(e)].filter(Boolean);
            return { ...base, error: '', cells, resin: r.technology === 'resin',
                note: e ? '' : String(r.estimate_error || 'Material, cost and time could not be estimated on this printer.') };
        },

        /* The status line once the printers are compared: the outcome in one sentence. */
        doneText(res) {
            const r = res || {};
            const rows = Array.isArray(r.rows) ? r.rows : [];
            const best = r.best ? rows.find(x => x && x.id === r.best) : null;
            const usable = rows.filter(x => x && !x.error).length;
            if (best) {
                return `Printers compared: the ${String(best.name || best.id)} suits this model`
                    + `${usable > 1 ? ' best' : ''}.`;
            }
            if (r.best) return 'Printers compared.';
            return 'Printers compared: none of them suits as it is.';
        },

        /* The whole answer in words: the recommendation, one block per printer (the best
           first, the rest in the order asked), the engine's notes, and a hint when some
           printers have no price. */
        describe(res, ctx = {}) {
            const r = res || {};
            const rows = (Array.isArray(r.rows) ? r.rows : []).map(row => logic.describeRow(row, { ...ctx, best: r.best }));
            const best = rows.filter(x => x.best);
            const ordered = [...best, ...rows.filter(x => !x.best)];
            const usable = (Array.isArray(r.rows) ? r.rows : []).filter(x => !x.error && x.estimate);
            const priced = usable.filter(x => x.estimate.cost != null);
            const notes = (Array.isArray(r.notes) ? r.notes : []).map(String).filter(Boolean);
            let costHint = '';
            if (usable.length && priced.length < usable.length) {
                costHint = priced.length
                    ? 'Cost shows only for printers with a price: kept in My printers, or typed in Cost and time (a 1 kg spool for filament, a litre for resin).'
                    : 'Type what your filament or resin costs in Cost and time, or keep it in My printers, to compare money too.';
            }
            return {
                why: String(r.why || ''), tone: r.best ? 'good' : 'warn', rows: ordered, notes, costHint,
                anyFilament: !rows.length || rows.some(x => !x.error && !x.resin),
            };
        },

        /* An error the engine gave, or the words for one the page met. */
        errorText(res, fallback) {
            const e = res && res.error ? String(res.error).trim() : '';
            return e || fallback;
        },
    };

    /* ================================================================ the card */
    if (typeof document === 'undefined') {
        window.meshwrightCompare = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const REMEMBER = 'meshwright.compare';
    const MISSING = 'This copy of Meshwright cannot compare printers yet: its desktop part is older than this '
        + 'window. Close Meshwright and run install.bat again to bring both up to date.';
    const CACHE = 8;                   // answers kept for models looked at before (another tab)

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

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

    /* Cost and time's choices: its boxes, or what it keeps (meshwright.cost) before they are filled. */
    function costPrefs() {
        try {
            const saved = JSON.parse(localStorage.getItem('meshwright.cost') || '{}');
            return saved && typeof saved === 'object' ? saved : {};
        } catch { return {}; }
    }

    function material() {
        const box = $('costMaterial');
        return box && box.value ? box.value : costPrefs().material;
    }

    function infill() {
        const box = $('costInfill');
        return box && box.value !== '' ? box.value : costPrefs().infill;
    }

    function symbol() {
        const s = costPrefs().symbol;
        if (s) return s;
        const c = costLogic();
        return c ? c.currencyFor(typeof navigator !== 'undefined' ? navigator.language : '') : '$';
    }

    const unit = () => ($('selUnit') ? $('selUnit').value : 'mm');

    /* ---------- the printers ---------- */
    let mineOrder = [];

    const machines = () => (window.meshwrightPrinter && window.meshwrightPrinter.machines
        ? window.meshwrightPrinter.machines() : []);
    const currentId = () => {
        const p = window.meshwrightPrinter && window.meshwrightPrinter.current ? window.meshwrightPrinter.current() : null;
        return p ? p.id : '';
    };
    const selectionNow = () => logic.selection(machines(), mineOrder, prefs);
    const hasModel = () => !!app().hasModel;

    function modelKey() {
        const tabs = window.meshwrightTabs;
        const tab = tabs && tabs.active ? tabs.active : '';
        const badge = $('stateBadge') ? $('stateBadge').textContent : '';
        return `${tab}#${badge}`;
    }

    function argsNow(sel) {
        const p = costPrefs();
        return logic.args({ sel: sel || selectionNow(), material: material(), infill: infill(), unit: unit(),
            perKg: p.perKg, perLitre: p.perLitre });
    }

    /* ---------- the chooser ---------- */
    function chooseNote(message) {
        const line = $('compareChooseNote');
        line.textContent = message || '';
        line.classList.toggle('hidden', !message);
    }

    function renderChooser() {
        const sel = selectionNow();
        const focused = document.activeElement && document.activeElement.closest
            && document.activeElement.closest('#compareList') ? document.activeElement : null;
        const focusId = focused ? focused.dataset.id : '';
        const focusKind = focused ? (focused.matches('input') ? 'input' : 'button') : '';

        $('compareList').innerHTML = sel.rows.map(r => `<div class="compare-pick">`
            + `<label class="check"><input type="checkbox" data-id="${text(r.id)}"${r.ticked ? ' checked' : ''}>`
            + `<span>${r.mine ? '<i class="compare-star" role="img" aria-label="One of My printers">★</i> ' : ''}${text(r.name)}`
            + `${r.machine ? ` <small>${text(r.machine)}</small>` : ''}${r.resin ? ' <small>resin</small>' : ''}</span></label>`
            + (r.extra ? `<button type="button" class="link compare-drop" data-id="${text(r.id)}" `
                + `title="Take it off this list" aria-label="Take ${text(r.name)} off this list">✕</button>` : '')
            + '</div>').join('');
        $('compareList').classList.toggle('hidden', !sel.rows.length);

        const groups = logic.addOptions(machines(), sel.rows.map(r => r.id));
        $('compareAdd').innerHTML = '<option value="">Add a printer…</option>'
            + groups.map(g => `<optgroup label="${text(g.maker)}">`
                + g.options.map(o => `<option value="${text(o.value)}">${text(o.label)}</option>`).join('')
                + '</optgroup>').join('');
        $('compareAdd').disabled = !groups.length;
        $('btnCompareMine').classList.toggle('hidden', !sel.custom && !prefs.extra.length);

        $('compareWhich').textContent = logic.whichLine(sel);
        // Nothing of mine and nothing added: the chooser is where to start.
        if (sel.loaded && !sel.rows.length) $('compareChooseFold').open = true;

        if (focusId) {
            const back = [...$('compareList').querySelectorAll(focusKind === 'input' ? 'input' : 'button')]
                .find(n => n.dataset.id === focusId);
            if (back) back.focus({ preventScroll: true });
        }
        renderReady();
    }

    function changePrefs(result) {
        prefs = logic.cleanPrefs(result.prefs);
        savePrefs();
        chooseNote(result.error || '');
        renderChooser();
        renderOutdated();
    }

    /* ---------- the button and the line under it ---------- */
    let busy = false;

    function renderReady() {
        const sel = selectionNow();
        const ready = logic.ready({ sel, hasModel: hasModel(), hasBridge: !!bridge('compare_printers'), busy });
        $('btnCompare').disabled = !ready.can;
        $('btnCompare').textContent = busy ? 'Comparing…' : 'Compare';
        const missing = hasModel() && api() && !bridge('compare_printers');
        state(missing ? MISSING : ready.state);
        const rows = sel.rows.length ? sel.rows.filter(r => r.ticked) : [];
        const line = logic.settingsLine({ material: material(), infill: infill(), unit: unit(),
            anyFilament: !sel.loaded || !rows.length || rows.some(r => !r.resin) });
        $('compareSettingsText').textContent = line;
        $('compareSettings').classList.toggle('hidden', !line);
    }

    function state(message) {
        const line = $('compareState');
        line.textContent = message || '';
        line.classList.toggle('hidden', !message);
    }

    function showError(message) {
        const box = $('compareError');
        box.textContent = message || '';
        box.classList.toggle('hidden', !message);
    }

    /* ---------- the answer ---------- */
    let shown = null;              // {model, key, res}: what the result box shows
    const kept = new Map();        // model key -> {key, res}: answers for models looked at before

    function clearResult() {
        shown = null;
        $('compareResult').innerHTML = '';
        $('compareResult').classList.add('hidden');
        $('compareResult').classList.remove('outdated');
    }

    function cellHtml(c) {
        return `<div class="compare-cell ${text(c.tone || '')} compare-cell-${text(c.key)}"${c.title ? ` title="${text(c.title)}"` : ''}>`
            + `<span class="cost-label">${text(c.label)}</span>`
            + `<span class="compare-val">${text(c.value)}</span>`
            + (c.sub ? `<span class="compare-sub">${text(c.sub)}</span>` : '')
            + (c.band ? `<span class="compare-band ${text(c.band.tone)}">${text(c.band.text)}</span>` : '')
            + '</div>';
    }

    function useButton(r) {
        return r.current
            ? '<button type="button" class="btn small compare-use" disabled aria-pressed="true" '
                + `data-use="${text(r.id)}">Chosen in Print check</button>`
            : `<button type="button" class="btn small compare-use" data-use="${text(r.id)}" `
                + `title="Choose the ${text(r.name)} in Print check">Use this printer</button>`;
    }

    function show(res, key, model) {
        shown = { res, key, model };
        kept.delete(model);
        kept.set(model, { res, key });
        while (kept.size > CACHE) kept.delete(kept.keys().next().value);
        const d = logic.describe(res, { symbol: symbol(), current: currentId() });
        const html = [];
        if (d.why) {
            html.push(`<div class="compare-why ${d.tone}"><span class="cost-label">`
                + `${d.tone !== 'good' ? 'No clear choice'
                    : (d.rows.filter(x => !x.error).length > 1 ? 'Best for this model' : 'For this model')}</span>`
                + `<span>${text(d.why)}</span></div>`);
        }
        html.push('<p class="hint compare-outdated-note hidden" id="compareOutdated">Your choices have changed since this '
            + 'was worked out. Press Compare again to see them.</p>');
        for (const r of d.rows) {
            const head = `<div class="compare-head"><span class="compare-name">`
                + `${r.mine ? '<i class="compare-star" role="img" aria-label="One of My printers">★</i> ' : ''}${text(r.name)}</span>`
                + (r.best ? '<span class="compare-badge">Best</span>' : '') + '</div>';
            if (r.error) {
                html.push(`<div class="compare-row failed" data-row="${text(r.id)}">${head}`
                    + `<p class="compare-row-error">${text(r.error)}</p></div>`);
                continue;
            }
            html.push(`<div class="compare-row${r.best ? ' best' : ''}" data-row="${text(r.id)}">${head}`
                + `<div class="compare-cells">${r.cells.map(cellHtml).join('')}</div>`
                + (r.note ? `<p class="compare-row-note">${text(r.note)}</p>` : '')
                + useButton(r) + '</div>');
        }
        if (d.notes.length || d.costHint) {
            html.push('<ul class="cost-notes compare-notes">'
                + d.notes.map(n => `<li>${text(n)}</li>`).join('')
                + (d.costHint ? `<li>${text(d.costHint)} <button type="button" class="link" id="btnCompareMyPrinters">`
                    + 'Open My printers</button></li>' : '')
                + '</ul>');
        }
        if (d.notes.some(n => /\bRepair\b/.test(n)) && $('btnRepair')) {
            html.push('<button type="button" class="btn small compare-to-repair" id="btnCompareRepair">Go to Repair</button>');
        }
        const box = $('compareResult');
        box.innerHTML = html.join('');
        box.classList.remove('hidden');
        renderOutdated();
    }

    /* What is on screen no longer answers the question as it stands: dimmed, with a line. */
    function renderOutdated() {
        if (!shown) return;
        const stale = shown.key !== JSON.stringify([modelKey(), argsNow()]);
        $('compareResult').classList.toggle('outdated', stale);
        const note = $('compareOutdated');
        if (note) note.classList.toggle('hidden', !stale);
    }

    /* The printer chosen in Print check moved: the buttons follow, in place. */
    function markCurrent() {
        if (!shown) return;
        const now = currentId();
        $('compareResult').querySelectorAll('[data-use]').forEach(b => {
            const on = b.dataset.use === now;
            b.disabled = on;
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
            b.textContent = on ? 'Chosen in Print check' : 'Use this printer';
        });
    }

    /* Another model (or another state of it): its own answer if there was one, else nothing. */
    function followModel() {
        const model = modelKey();
        if (shown && shown.model === model) { renderOutdated(); renderReady(); return; }
        clearResult();
        showError('');
        const before = hasModel() ? kept.get(model) : null;
        if (before) show(before.res, before.key, model);
        renderReady();
    }

    /* ---------- comparing ---------- */
    async function compare() {
        if (busy || !hasModel()) return;
        const fn = bridge('compare_printers');
        if (!fn) { renderReady(); return; }
        const sel = selectionNow();
        const ready = logic.ready({ sel, hasModel: true, hasBridge: true });
        if (!ready.can) { state(ready.state); return; }
        const a = argsNow(sel);
        const model = modelKey();
        const key = JSON.stringify([model, a]);
        busy = true;
        showError('');
        chooseNote('');
        renderReady();
        setStatus('Comparing printers…');
        let res = null;
        try {
            res = await fn(...a);
        } catch (e) {
            res = { success: false, error: `The printers could not be compared: ${e && e.message ? e.message : e}. Try again.` };
        } finally {
            busy = false;
        }
        renderReady();
        if (res && res.stale) { setStatus('', 'ok'); return; }       // its tab was left: compare again there
        if (model !== modelKey()) {
            setStatus('', 'ok');
            if (hasModel()) state('The model changed while the printers were compared. Press Compare again.');
            return;
        }
        if (!res || !res.success) {
            const why = logic.errorText(res, 'The printers could not be compared. Try again.');
            showError(why);
            setStatus(why, 'error', 9000);
            return;
        }
        show(res, key, model);
        // The answer box is not read out as it is drawn (every row, every time): the
        // status line says the outcome in one sentence instead.
        const said = logic.doneText(res);
        setStatus(said, res.best ? 'ok' : 'rejected', 5000);
        if ($('compareSaid')) {
            $('compareSaid').textContent = '';
            setTimeout(() => { $('compareSaid').textContent = said; }, 50);   // said again when the same
        }
        const box = $('compareResult');
        if (window.meshwrightPanel && window.meshwrightPanel.reveal) window.meshwrightPanel.reveal(box);
        box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function usePrinter(id, button) {
        const p = window.meshwrightPrinter;
        const row = shown && (shown.res.rows || []).find(r => r.id === id);
        const name = row ? row.name : 'printer';
        if (!p || !p.choose || !p.choose(id)) {
            setStatus(`The ${name} is not in the printer list any more. Choose it in Print check.`, 'error', 9000);
            return;
        }
        markCurrent();
        setStatus(`Print check now uses the ${name}.`, 'ok', 5000);
        if (button) button.focus({ preventScroll: true });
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

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardCompare')) return;
        loadPrefs();

        $('btnCompare').addEventListener('click', compare);
        $('compareList').addEventListener('change', e => {
            const box = e.target.closest('input[type=checkbox][data-id]');
            if (!box) return;
            const result = logic.tick(prefs, selectionNow(), box.dataset.id, box.checked);
            if (result.error) box.checked = false;
            changePrefs(result);
        });
        $('compareList').addEventListener('click', e => {
            const drop = e.target.closest('button[data-id]');
            if (!drop) return;
            changePrefs(logic.remove(prefs, selectionNow(), drop.dataset.id));
            $('compareAdd').focus({ preventScroll: true });
        });
        $('compareAdd').addEventListener('change', () => {
            const id = $('compareAdd').value;
            if (!id) return;
            changePrefs(logic.add(prefs, selectionNow(), id, machines()));
            $('compareAdd').value = '';
        });
        $('btnCompareMine').addEventListener('click', () => {
            changePrefs({ prefs: logic.cleanPrefs(null) });
        });
        $('btnCompareCost').addEventListener('click', () => goTo('cardCost', 'costMaterial'));

        $('compareResult').addEventListener('click', e => {
            const use = e.target.closest('button[data-use]');
            if (use && !use.disabled) { usePrinter(use.dataset.use, use); return; }
            if (e.target.closest('#btnCompareMyPrinters') && window.meshwrightMyPrinters && window.meshwrightMyPrinters.open) {
                window.meshwrightMyPrinters.open();
                return;
            }
            if (e.target.closest('#btnCompareRepair')) goTo('cardRepair', 'btnRepair');
        });

        // The printer list read (again): My printers may have changed.
        document.addEventListener('meshwright:printer-list', e => {
            const detail = (e && e.detail) || {};
            mineOrder = Array.isArray(detail.mine) ? detail.mine.slice() : [];
            renderChooser();
            renderOutdated();
        });
        document.addEventListener('meshwright:printer', markCurrent);
        // Cost and time's material and infill, Export file's unit: what an answer was for.
        const follow = () => { renderReady(); renderOutdated(); };
        ['costMaterial', 'costInfill', 'selUnit'].forEach(id => {
            if ($(id)) { $(id).addEventListener('change', follow); $(id).addEventListener('input', follow); }
        });
        // Every new state of the model, a tab shown, a model closed: app.js rewrites the badge.
        if ($('stateBadge') && typeof MutationObserver === 'function') {
            new MutationObserver(followModel)
                .observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
        renderChooser();
    });

    window.meshwrightCompare = { logic };
})();
