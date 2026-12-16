/*
 * "For my model" in the filament and resin guide: the person says what the part is for,
 * and the engine's plain rules (engine/filament_fit.py) put every kind and product in one
 * of three groups with the reasons: it fits, it fits with care, or it does not fit.
 *
 * Each group runs from A to Z. Nothing is ranked, nothing is picked for the person, and
 * nothing here changes the model, the printer or a setting.
 *
 * What the printer can do is filled in from its maker's page where we have it. The person
 * can change it or fill in what is missing; that is kept on this PC for each printer.
 *
 * Exposes window.meshwrightFilamentFit = { logic, draw }; knowledge.js shows the tab.
 */
(function () {
    'use strict';

    const KEPT = 'meshwright.printer.limits';     // {printer id: {limit: value}}, only what the person typed
    const LIMITS = {
        nozzle_max: { label: 'Nozzle, hottest', unit: '°C' },
        bed_max: { label: 'Bed, hottest', unit: '°C' },
        chamber_max: { label: 'Heated chamber', unit: '°C', missing: 'We know of none. Type its heat if yours has one.' },
        enclosure: { label: 'Enclosure', words: { enclosed: 'Closed', open: 'Open', optional: 'Enclosure sold separately' } },
        hardened_nozzle: { label: 'Nozzle fitted', words: { fitted: 'Hardened', 'not fitted': 'Brass or other soft one', optional: 'Soft, hardened one sold separately' } },
        extruder: { label: 'Filament drive', words: { 'direct drive': 'Direct: motor on the print head', bowden: 'Through a long tube (Bowden)' } },
        wavelength: { label: 'Light', unit: 'nm' },
    };
    const FOR = { fdm: ['nozzle_max', 'bed_max', 'chamber_max', 'enclosure', 'hardened_nozzle', 'extruder'], resin: ['wavelength'] };
    const GROUP = {
        fits: { hint: 'Every rule passes, and every fact it rests on is known.', count: 'fit' },
        care: { hint: 'Something to do or to check first. Each one says what.', count: 'fit with care' },
        no: { hint: 'At least one rule says no.', count: 'fit' },
    };

    const logic = {
        LIMITS, FOR, GROUP,

        /* What the person typed for this printer, from what was kept. */
        kept(raw, printerId) {
            let all = {};
            try { all = JSON.parse(raw || '{}'); } catch { all = {}; }
            const mine = all && typeof all === 'object' && !Array.isArray(all) ? all[printerId] : null;
            const out = {};
            for (const k of Object.keys(LIMITS)) if (mine && mine[k] != null && mine[k] !== '') out[k] = mine[k];
            return out;
        },

        /* The same store with one limit changed; an empty value goes back to the maker's. */
        keep(raw, printerId, key, value) {
            let all = {};
            try { all = JSON.parse(raw || '{}'); } catch { all = {}; }
            if (!all || typeof all !== 'object' || Array.isArray(all)) all = {};
            const mine = { ...(all[printerId] || {}) };
            if (value == null || value === '') delete mine[key]; else mine[key] = value;
            if (Object.keys(mine).length) all[printerId] = mine; else delete all[printerId];
            return JSON.stringify(all);
        },

        /* "70" or "70,5" as a number; null for an empty or unreadable box. */
        number(v) {
            const s = String(v == null ? '' : v).trim().replace(',', '.');
            return s && Number.isFinite(Number(s)) ? Number(s) : null;
        },

        /* What a kind shows under its name: only what decides its group. */
        deciding(kind, group) {
            return group === 'fits' ? [] : kind.reasons.filter(r => r.level === group).map(r => r.why);
        },

        /* "3 of 18 products fit", or that we hold none. */
        count(kind, group) {
            const all = kind.products.length;
            if (!all) return 'No product held';
            const n = kind.counts[group === 'no' ? 'no' : group];
            if (group === 'no') return all === 1 ? '1 product, which does not fit' : `None of ${all} products fits`;
            return `${n} of ${all} ${all === 1 ? 'product' : 'products'} ${n === 1 ? GROUP[group].count.replace('fit', 'fits') : GROUP[group].count}`;
        },

        /* The reasons a product has beyond those its whole kind shares. */
        own(product, kind) {
            const shared = new Set(kind.reasons.map(r => `${r.level}|${r.why}`));
            return product.reasons.filter(r => r.level !== 'fits' && !shared.has(`${r.level}|${r.why}`)).map(r => r.why);
        },

        /* What differs between a kind's products, as a sentence, or ''. */
        varies(kind, group) {
            if (!kind.varies.length) return '';
            return `${group === 'fits' ? 'The others differ in' : 'Differs by product'}: ${kind.varies.join(', ')}.`;
        },

        /* Maker and name, without saying the maker twice. */
        full: p => (p.name.toLowerCase().startsWith(p.maker.toLowerCase()) ? p.name : `${p.maker} ${p.name}`),

        /* The open model in plain facts: a list of sentences. */
        model(m) {
            if (!m) return ['No model is open, so its size and walls are not looked at.'];
            const out = [`Your model is ${m.size_mm.map(v => v.toLocaleString('en-GB')).join(' × ')} mm${m.parts > 1 ? `, in ${m.parts} parts` : ''}.`];
            if (m.unit_doubtful) out.push('That is an unusual size for a print: check its unit in Export file.');
            if (m.fits_plate === true) out.push('It fits the plate.');
            if (m.fits_plate === false) out.push(`It does not fit the plate (${m.build_mm.join(' × ')} mm), whatever the material.`);
            if (m.thin === null) out.push('Its walls could not be measured: it is not a closed solid. Press Repair first.');
            else if (m.thin) out.push(`Walls under ${m.thin_below_mm} mm cover ${Math.max(1, Math.round(m.thin_share * 100))} % of it: thin enough to break.`);
            return out;
        },

        /* What is not known of the printer, as one sentence, or ''. */
        unknown(keys) {
            if (!keys || !keys.length) return '';
            return `Not known for your printer: ${keys.map(k => LIMITS[k].label.toLowerCase()).join(', ')}. Fill it in to get a firmer answer.`;
        },
    };

    if (typeof document === 'undefined') {
        window.meshwrightFilamentFit = { logic };
        return;
    }

    /* ======================================================================= the page */
    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const printerNow = () => (window.meshwrightPrinter ? window.meshwrightPrinter.current() : null);
    const store = () => { try { return localStorage.getItem(KEPT); } catch { return null; } };

    let asked = { feel: 'any', needs: [], hottest: '' };     // the answers, for as long as the app is open
    let ctx = null;                       // from knowledge.js: questions, link(), tick(), sync()
    let formFor = null;                   // the printer the form was drawn for
    let last = null;                      // the engine's last answer
    let ticket = 0;
    let timer = 0;

    function drawForm() {
        const p = printerNow();
        formFor = p ? p.id : '';
        const q = ctx.questions;
        $('knFitForm').innerHTML = `
            <section><h4>Printer</h4><p class="kf-printer">${p ? text(p.name) : 'None chosen yet'}</p>
                ${p && p.guessed ? '<p class="kf-hint">Shown to start with. Choose yours if it is another one.</p>' : ''}
                <button type="button" class="btn small" id="btnKfPrinter">${p ? 'Choose another printer' : 'Choose your printer'}</button></section>
            <fieldset><legend>What should it feel like?</legend>${q.feel.map(f =>
                `<label class="kf-row"><input type="radio" name="kfFeel" value="${text(f.id)}" ${asked.feel === f.id ? 'checked' : ''}><span>${text(f.label)}</span></label>`).join('')}</fieldset>
            <fieldset><legend>What will it go through?</legend>${q.needs.map(n =>
                `<label class="kf-row"><input type="checkbox" data-need="${text(n.id)}" ${asked.needs.includes(n.id) ? 'checked' : ''}><span>${text(n.label)}<small>${text(n.hint)}</small></span></label>`).join('')}
                <label class="kf-row kf-heat"><span>Hottest it gets<small>Leave empty if it stays cool. Think of a car in the sun, a lamp or a motor.</small></span><span class="kf-num"><input type="text" inputmode="decimal" id="kfHeat" value="${text(asked.hottest)}" aria-label="Hottest it gets, in °C"> °C</span></label></fieldset>
            <section id="kfLimits"></section>`;
        drawLimits();
    }

    /* What the printer can do: the maker's figures, or the person's own. */
    function drawLimits() {
        const p = printerNow();
        const box = $('kfLimits');
        if (!box) return;
        if (!p) { box.innerHTML = ''; return; }
        const mine = logic.kept(store(), p.id);
        const facts = (last && last.printer && last.printer.id === p.id && last.printer.facts) || {};
        box.innerHTML = `<h4>What your printer can do</h4>${FOR[p.technology === 'resin' ? 'resin' : 'fdm'].map(key => {
            const def = LIMITS[key], fact = facts[key];
            const value = mine[key] != null ? mine[key] : fact ? fact.value : '';
            const from = mine[key] != null ? `Yours. <button type="button" class="kn-link" data-reset="${key}">Undo</button>`
                : fact ? `${ctx.link(fact.url, "Maker's page")}${fact.note ? `: ${text(fact.note)}` : ''}` : text(def.missing || 'Not known. Fill it in if you know it.');
            const field = def.words
                ? `<select data-limit="${key}" id="kf-${key}"><option value="">Not known</option>${Object.entries(def.words).map(([v, w]) => `<option value="${text(v)}" ${v === value ? 'selected' : ''}>${text(w)}</option>`).join('')}</select>`
                : `<span class="kf-num"><input type="text" inputmode="decimal" data-limit="${key}" id="kf-${key}" value="${text(value)}"> ${def.unit}</span>`;
            return `<div class="kf-limit"><label for="kf-${key}">${text(def.label)}</label>${field}<small>${from}</small></div>`;
        }).join('')}`;
    }

    const reasonList = (rows, cls = '') => (rows.length ? `<ul class="kf-why ${cls}">${rows.map(r => `<li class="kf-${r.level}">${text(r.why)}</li>`).join('')}</ul>` : '');

    function kindHtml(kind, group) {
        const why = logic.deciding(kind, group);
        const varies = logic.varies(kind, group);
        const order = ['no', 'care', 'fits'];
        const products = [...kind.products].sort((a, b) => order.indexOf(b.level) - order.indexOf(a.level));
        return `<details class="kf-kind"><summary><span class="kf-name">${text(kind.name)}</span><span class="kf-count">${text(logic.count(kind, group))}</span>${
            why.length || varies ? `<span class="kf-short">${text([...why, varies].filter(Boolean).join(' '))}</span>` : ''}</summary>
            ${reasonList(kind.reasons)}
            ${products.length ? `<ul class="kf-products">${products.map(p => `<li><div><button type="button" class="kn-link" data-product="${text(p.id)}">${text(logic.full(p))}</button>
                <span class="kf-tag kf-${p.level}">${{ fits: 'fits', care: 'with care', no: 'does not fit' }[p.level]}</span>${logic.own(p, kind).map(w => `<small>${text(w)}</small>`).join('')}</div>${ctx.tick(p)}</li>`).join('')}</ul>` : ''}
            <button type="button" class="kn-link" data-kind="${text(kind.id)}">Read about ${text(kind.name)}</button></details>`;
    }

    function drawAnswer() {
        const page = $('knFitPage');
        if (!last) return;
        if (!last.success) { page.innerHTML = `<p class="kn-none">${text(last.error || 'The rules could not be read.')}</p>`; return; }
        const facts = [...logic.model(last.model), logic.unknown(last.printer.unknown)].filter(Boolean);
        const form = last.printer.technology === 'resin' ? 'resins' : 'filaments';
        page.innerHTML = `<h3>What suits this part on ${text(last.printer.name)}</h3>
            <p class="kf-facts">${facts.map(text).join(' ')}</p>
            ${last.groups.map(g => `<details class="kf-group" ${g.id === 'no' ? '' : 'open'}><summary><h4 class="kf-${g.id}">${text(g.name)} <span>${g.kinds.length}</span></h4><small>${text(GROUP[g.id].hint)}</small></summary>
                ${g.kinds.map(k => kindHtml(k, g.id)).join('') || `<p class="kn-none">No ${form} here. ${g.id === 'fits' ? 'Look under “Fits with care”, or ask for less.' : ''}</p>`}</details>`).join('')}
            <p class="kn-sources">From A to Z, not best first: you choose. These are fixed rules and the makers' own figures, not a test of your part. Print a small piece first when it matters.</p>`;
        ctx.sync();
    }

    async function ask() {
        const p = printerNow();
        const a = api();
        const mine = ++ticket;
        if (!p) { last = { success: false, error: 'Choose your printer first. Its limits decide much of the answer.' }; drawAnswer(); return; }
        if (!a || !a.filament_fit) { last = { success: false, error: 'This needs the newest Meshwright. Please restart it.' }; drawAnswer(); return; }
        if (!last || !last.success || last.printer.id !== p.id) $('knFitPage').innerHTML = '<p class="kn-none">Checking…</p>';
        const unit = $('selUnit') ? $('selUnit').value : 'mm';
        const heat = logic.number(asked.hottest);
        if (asked.hottest.trim() && heat === null) { last = { success: false, error: 'The hottest it gets must be a number, such as 70.' }; drawAnswer(); return; }
        const result = await a.filament_fit(p.id, asked.needs, asked.feel, heat, logic.kept(store(), p.id), unit);
        if (mine !== ticket) return;                        // asked again meanwhile
        last = result || { success: false, error: 'The rules could not be read.' };
        if (!$('kfLimits').contains(document.activeElement)) drawLimits();
        drawAnswer();
    }

    const soon = () => { clearTimeout(timer); timer = setTimeout(ask, 120); };

    /* Shown by knowledge.js each time the tab opens: the model or the printer may have changed. */
    function draw(context) {
        ctx = context;
        const p = printerNow();
        if (formFor !== (p ? p.id : '') || !$('knFitForm').children.length) drawForm();
        ask();
    }

    document.addEventListener('DOMContentLoaded', () => {
        const form = $('knFitForm');
        if (!form) return;
        if ($('btnPrinterFit')) $('btnPrinterFit').addEventListener('click', () => window.meshwrightKnowledge.open({ view: 'fit' }));
        form.addEventListener('input', e => { if (e.target.id === 'kfHeat') { asked.hottest = e.target.value; soon(); } });
        form.addEventListener('change', e => {
            const t = e.target;
            if (t.name === 'kfFeel') asked.feel = t.value;
            else if (t.dataset.need) asked.needs = [...form.querySelectorAll('[data-need]:checked')].map(b => b.dataset.need);
            else if (t.dataset.limit) {
                const key = t.dataset.limit;
                const value = LIMITS[key].words ? t.value : (logic.number(t.value) === null ? '' : logic.number(t.value));
                try { localStorage.setItem(KEPT, logic.keep(store(), printerNow().id, key, value)); } catch { /* kept for this answer only */ }
                t.blur();
            } else return;
            soon();
        });
        form.addEventListener('click', e => {
            const b = e.target.closest('button');
            if (!b) return;
            if (b.id === 'btnKfPrinter') { window.meshwrightKnowledge.close(); window.meshwrightPrinter.goTo(); }
            else if (b.dataset.reset) {
                try { localStorage.setItem(KEPT, logic.keep(store(), printerNow().id, b.dataset.reset, '')); } catch { /* nothing was kept */ }
                b.blur();
                ask();
            }
        });
    });

    window.meshwrightFilamentFit = { logic, draw };
})();
