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
    // The words are read when shown (getters), so they are in the language in use.
    const tr = key => window.t(`filamentfit.limit.${key}`);
    const LIMITS = {
        nozzle_max: { get label() { return tr('nozzle_max'); }, unit: '°C' },
        bed_max: { get label() { return tr('bed_max'); }, unit: '°C' },
        chamber_max: { get label() { return tr('chamber_max'); }, unit: '°C', get missing() { return tr('chamber_max_missing'); } },
        enclosure: { get label() { return tr('enclosure'); },
            get words() { return { enclosed: tr('enclosure_closed'), open: tr('enclosure_open'), optional: tr('enclosure_optional') }; } },
        hardened_nozzle: { get label() { return tr('hardened_nozzle'); },
            get words() { return { fitted: tr('nozzle_hardened'), 'not fitted': tr('nozzle_soft'), optional: tr('nozzle_optional') }; } },
        extruder: { get label() { return tr('extruder'); },
            get words() { return { 'direct drive': tr('extruder_direct'), bowden: tr('extruder_bowden') }; } },
        wavelength: { get label() { return tr('wavelength'); }, unit: 'nm', get missing() { return tr('wavelength_missing'); } },
    };
    const FOR = { fdm: ['nozzle_max', 'bed_max', 'chamber_max', 'enclosure', 'hardened_nozzle', 'extruder'], resin: ['wavelength'] };
    const GROUP = {
        fits: { get hint() { return window.t('filamentfit.group.fits_hint'); }, count: 'fit' },
        care: { get hint() { return window.t('filamentfit.group.care_hint'); }, count: 'fit with care' },
        no: { get hint() { return window.t('filamentfit.group.no_hint'); }, count: 'fit' },
    };

    // A unit as the language writes it (nm is нм in Russian); °C is the same everywhere.
    const unitWord = unit => (unit === 'nm' ? window.t('filamentfit.unit_nm') : unit);
    // Numbers as the language groups them: en-GB as before in English.
    const locale = () => {
        const lang = window.meshwrightI18n ? window.meshwrightI18n.language() : 'en';
        return lang === 'en' ? 'en-GB' : lang;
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

        /* Why what was typed for a limit cannot be used, or ''. `range`: the lowest and highest it may be. */
        refused(key, typed, range) {
            if (LIMITS[key].words || !String(typed == null ? '' : typed).trim() || !Array.isArray(range)) return '';
            const n = logic.number(typed);
            return n !== null && n >= range[0] && n <= range[1] ? '' : window.t('filamentfit.refused', { low: range[0], high: range[1], unit: unitWord(LIMITS[key].unit) });
        },

        /* Said above the groups when the model is larger than the printer. */
        tooBig(m) {
            return m && m.fits_plate === false
                ? window.t('filamentfit.too_big', { size: m.build_mm.join(' × ') }) : '';
        },

        /* What a kind shows under its name: only what decides its group. */
        deciding(kind, group) {
            return group === 'fits' ? [] : kind.reasons.filter(r => r.level === group).map(r => r.why);
        },

        /* "3 of 18 products fit", or that we hold none. */
        count(kind, group) {
            const all = kind.products.length;
            if (!all) return window.t('filamentfit.count.none');
            const n = kind.counts[group === 'no' ? 'no' : group];
            if (group === 'no') return all === 1 ? window.t('filamentfit.count.one_no') : window.t('filamentfit.count.none_fit', { count: all });
            const products = window.t('filamentfit.count.products', { count: all });
            return window.t(group === 'care' ? 'filamentfit.count.care' : 'filamentfit.count.fits', { count: n, products });
        },

        /* The reasons a product has beyond those its whole kind shares. */
        own(product, kind) {
            const shared = new Set(kind.reasons.map(r => `${r.level}|${r.why}`));
            return product.reasons.filter(r => r.level !== 'fits' && !shared.has(`${r.level}|${r.why}`)).map(r => r.why);
        },

        /* What differs between a kind's products, as a sentence, or ''. */
        varies(kind, group) {
            if (!kind.varies.length) return '';
            return window.t(group === 'fits' ? 'filamentfit.varies_others' : 'filamentfit.varies_product', { what: kind.varies.join(', ') });
        },

        /* Maker and name, without saying the maker twice. */
        full: p => (p.name.toLowerCase().startsWith(p.maker.toLowerCase()) ? p.name : `${p.maker} ${p.name}`),

        /* The open model in plain facts: a list of sentences. */
        model(m) {
            if (!m) return [window.t('filamentfit.model.none')];
            const size = m.size_mm.map(v => v.toLocaleString(locale())).join(' × ');
            const out = [m.parts > 1 ? window.t('filamentfit.model.size_parts', { size, count: m.parts }) : window.t('filamentfit.model.size', { size })];
            if (m.unit_doubtful) out.push(window.t('filamentfit.model.unit_doubtful'));
            if (m.fits_plate === true) out.push(window.t('filamentfit.model.fits_plate'));
            if (m.thin === null) out.push(window.t('filamentfit.model.not_closed'));
            else if (m.thin) out.push(window.t('filamentfit.model.thin', { mm: m.thin_below_mm, share: Math.max(1, Math.round(m.thin_share * 100)) }));
            return out;
        },

        /* What is not known of the printer, as one sentence, or ''. */
        unknown(keys) {
            if (!keys || !keys.length) return '';
            return window.t('filamentfit.unknown', { what: keys.map(k => LIMITS[k].label.replace(/^\p{Lu}(?=\p{Ll})/u, c => c.toLowerCase())).join(', ') });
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
    // One shown to start with, that nobody has picked, is no answer to "your printer".
    const printerNow = () => {
        const p = window.meshwrightPrinter ? window.meshwrightPrinter.current() : null;
        return p && !p.guessed ? p : null;
    };
    const modelKey = () => {
        const tabs = window.meshwrightTabs;
        return `${(tabs && tabs.active) || ''}#${$('stateBadge') ? $('stateBadge').textContent : ''}`;
    };
    const store = () => { try { return localStorage.getItem(KEPT); } catch { return null; } };

    let asked = { feel: 'any', needs: [], hottest: '' };     // the answers, for as long as the app is open
    let ctx = null;                       // from knowledge.js: questions, link(), tick(), sync()
    let formFor = null;                   // the printer the form was drawn for
    let last = null;                      // the engine's last answer
    let lastModel = '';                   // and the model it is about
    let facts = { id: '', of: {} };       // what the printer's maker says, from the last answer that had it
    let ticket = 0;
    let timer = 0;

    function drawForm() {
        const p = printerNow();
        formFor = p ? p.id : '';
        const q = ctx.questions;
        $('knFitForm').innerHTML = `
            <section><h4>${text(window.t('filamentfit.form.printer'))}</h4><p class="kf-printer">${p ? text(p.name) : text(window.t('filamentfit.form.none_chosen'))}</p>
                <button type="button" class="btn small" id="btnKfPrinter">${text(p ? window.t('filamentfit.form.another_printer') : window.t('filamentfit.form.choose_printer'))}</button></section>
            <fieldset><legend>${text(window.t('filamentfit.form.feel'))}</legend>${q.feel.map(f =>
                `<label class="kf-row"><input type="radio" name="kfFeel" value="${text(f.id)}" ${asked.feel === f.id ? 'checked' : ''}><span>${text(f.label)}</span></label>`).join('')}</fieldset>
            <fieldset><legend>${text(window.t('filamentfit.form.needs'))}</legend>${q.needs.map(n =>
                `<label class="kf-row"><input type="checkbox" data-need="${text(n.id)}" ${asked.needs.includes(n.id) ? 'checked' : ''}><span>${text(n.label)}<small>${text(n.hint)}</small></span></label>`).join('')}
                <label class="kf-row kf-heat"><span>${text(window.t('filamentfit.form.hottest'))}<small>${text(window.t('filamentfit.form.hottest_hint'))}</small></span><span class="kf-num"><input type="text" inputmode="decimal" id="kfHeat" value="${text(asked.hottest)}" aria-label="${text(window.t('filamentfit.form.hottest_aria'))}"> °C</span></label></fieldset>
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
        const held = facts.id === p.id ? facts.of : {};
        const focus = box.contains(document.activeElement) ? document.activeElement.id || `kf-${document.activeElement.dataset.reset}` : '';
        box.innerHTML = `<h4>${text(window.t('filamentfit.form.can_do'))}</h4>${FOR[p.technology === 'resin' ? 'resin' : 'fdm'].map(key => {
            const def = LIMITS[key], fact = held[key];
            const value = mine[key] != null ? mine[key] : fact ? fact.value : '';
            const from = mine[key] != null ? `${text(window.t('filamentfit.form.yours'))} <button type="button" class="kn-link" data-reset="${key}">${text(window.t('filamentfit.form.undo'))}</button>`
                : fact ? `${ctx.link(fact.url, window.t('filamentfit.form.makers_page'))}${fact.note ? `: ${text(fact.note)}` : ''}` : text(def.missing || window.t('filamentfit.form.not_known_fill'));
            const field = def.words
                ? `<select data-limit="${key}" id="kf-${key}"><option value="">${text(window.t('filamentfit.form.not_known'))}</option>${Object.entries(def.words).map(([v, w]) => `<option value="${text(v)}" ${v === value ? 'selected' : ''}>${text(w)}</option>`).join('')}</select>`
                : `<span class="kf-num"><input type="text" inputmode="decimal" data-limit="${key}" id="kf-${key}" value="${text(value)}"> ${text(unitWord(def.unit))}</span>`;
            return `<div class="kf-limit"><label for="kf-${key}">${text(def.label)}</label>${field}<small>${from}</small></div>`;
        }).join('')}`;
        if (focus && $(focus)) $(focus).focus({ preventScroll: true });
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
                <span class="kf-tag kf-${p.level}">${text(window.t(`filamentfit.tag.${p.level}`))}</span>${logic.own(p, kind).map(w => `<small>${text(w)}</small>`).join('')}</div>${ctx.tick(p)}</li>`).join('')}</ul>` : ''}
            <button type="button" class="kn-link" data-kind="${text(kind.id)}">${text(window.t('filamentfit.read_about', { name: kind.name }))}</button></details>`;
    }

    function drawAnswer() {
        const page = $('knFitPage');
        if (!last) return;
        if (!last.success) { page.innerHTML = `<p class="kn-none">${text(last.error || window.t('filamentfit.error.rules'))}</p>`; return; }
        const told = [...logic.model(last.model), logic.unknown(last.printer.unknown)].filter(Boolean), big = logic.tooBig(last.model);
        const resin = last.printer.technology === 'resin';
        const stops = () => [...page.querySelectorAll('summary, button, a, input')];
        const place = stops().indexOf(document.activeElement);       // the keyboard stays where it was in the list
        page.innerHTML = `<h3>${text(window.t('filamentfit.answer_title', { name: last.printer.name }))}</h3>
            ${big ? `<p class="kf-big">${text(big)}</p>` : ''}<p class="kf-facts">${told.map(text).join(' ')}</p>
            ${last.groups.map(g => `<details class="kf-group" ${g.id === 'no' ? '' : 'open'}><summary><h4 class="kf-${g.id}">${text(g.name)} <span>${g.kinds.length}</span></h4><small>${text(GROUP[g.id].hint)}</small></summary>
                ${g.kinds.map(k => kindHtml(k, g.id)).join('') || `<p class="kn-none">${text(window.t(resin ? 'filamentfit.none_here_resins' : 'filamentfit.none_here_filaments'))} ${g.id === 'fits' ? text(window.t('filamentfit.none_here_fits')) : ''}</p>`}</details>`).join('')}
            <p class="kn-sources">${text(window.t('filamentfit.sources'))}</p>`;
        ctx.sync();
        const there = place < 0 ? null : stops()[Math.min(place, stops().length - 1)];
        if (there) there.focus({ preventScroll: true });
    }

    async function ask() {
        const p = printerNow();
        const a = api();
        const mine = ++ticket;
        if (!p) { last = { success: false, error: window.t('filamentfit.error.no_printer') }; drawAnswer(); return; }
        if (!a || !a.filament_fit) { last = { success: false, error: window.t('filamentfit.error.old') }; drawAnswer(); return; }
        if (!last || !last.success || last.printer.id !== p.id || lastModel !== modelKey()) $('knFitPage').innerHTML = `<p class="kn-none">${text(window.t('filamentfit.checking'))}</p>`;
        const unit = $('selUnit') ? $('selUnit').value : 'mm';
        const heat = logic.number(asked.hottest);
        if (asked.hottest.trim() && heat === null) { last = { success: false, error: window.t('filamentfit.error.heat') }; drawAnswer(); return; }
        const forModel = modelKey();
        let result = null;
        try { result = await a.filament_fit(p.id, asked.needs, asked.feel, heat, logic.kept(store(), p.id), unit); } catch { /* said below */ }
        if (mine !== ticket) return;                        // asked again meanwhile
        last = result || { success: false, error: window.t('filamentfit.error.rules') };
        lastModel = forModel;
        if (last.printer && last.printer.facts) facts = { id: last.printer.id, of: last.printer.facts };
        const at = document.activeElement;                  // a number being typed is left alone
        if (!($('kfLimits').contains(at) && at.value !== undefined && at.defaultValue !== undefined && at.value !== at.defaultValue)) drawLimits();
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
                const why = logic.refused(key, t.value, ctx.questions.limits && ctx.questions.limits[key]);
                t.setAttribute('aria-invalid', why ? 'true' : 'false');
                if (why) {
                    // Put before what is there: Undo may be where Tab is about to go.
                    const note = t.closest('.kf-limit').querySelector('small');
                    const said = note.querySelector('.kf-no') || document.createElement('span');
                    said.className = 'kf-no';
                    said.setAttribute('role', 'alert');
                    said.textContent = `${why} `;
                    note.prepend(said);
                    return;
                }
                const value = LIMITS[key].words ? t.value : (logic.number(t.value) === null ? '' : logic.number(t.value));
                try { localStorage.setItem(KEPT, logic.keep(store(), printerNow().id, key, value)); } catch { /* kept for this answer only */ }
                setTimeout(drawLimits);                     // once Tab has moved on, so the next box keeps the focus
            } else return;
            soon();
        });
        form.addEventListener('click', e => {
            const b = e.target.closest('button');
            if (!b) return;
            if (b.id === 'btnKfPrinter') { window.meshwrightKnowledge.close(); window.meshwrightPrinter.goTo(); }
            else if (b.dataset.reset) {
                try { localStorage.setItem(KEPT, logic.keep(store(), printerNow().id, b.dataset.reset, '')); } catch { /* nothing was kept */ }
                drawLimits();
                ask();
            }
        });
    });

    window.meshwrightFilamentFit = { logic, draw };
})();
