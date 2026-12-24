/*
 * The filament and resin guide, opened from Pick the right filament (pickfilament.js) and
 * from the ? (Help) button: what each kind of
 * material is good for, the products we hold figures for, and those products side by
 * side (engine/knowledge.py, through knowledge_library and knowledge_compare).
 *
 * All of it is on this PC, so it works offline. The engine decides which figures may be
 * compared; this only draws its answer. A figure is always shown with what was tested and
 * how, and a figure nobody published is shown as missing, never as a zero or a guess.
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_knowledge_logic.cjs).
 *
 * Exposes window.meshwrightKnowledge = { logic, open, close }.
 */
(function () {
    'use strict';

    const MOST = 8;                       // engine/knowledge.py MAX_COMPARED
    const KEPT = 'meshwright.knowledge';
    // The engine's words for how a piece was printed and where a figure comes from: the message for each.
    const DIRECTION = { flat: 'kn.direction.flat', 'on edge': 'kn.direction.edge', upright: 'kn.direction.upright' };
    const SOURCE = { 'maker sheet': 'kn.source.sheet', 'maker page': 'kn.source.page', 'copy of maker sheet': 'kn.source.copy' };
    // What was tested and in what state (engine/knowledge.py SPECIMENS, STATES), and the answers of a choice field.
    const SPECIMEN = { printed: 'kn.specimen.printed', moulded: 'kn.specimen.moulded', cast: 'kn.specimen.cast',
        'raw filament': 'kn.specimen.raw_filament', 'resin, cured': 'kn.specimen.resin_cured' };
    const STATE = { 'as printed': 'kn.state.as_printed', annealed: 'kn.state.annealed', dry: 'kn.state.dry',
        conditioned: 'kn.state.conditioned', 'post-cured': 'kn.state.post_cured', 'not post-cured': 'kn.state.not_post_cured' };
    const CHOICE = { 'not needed': 'kn.choice.not_needed', recommended: 'kn.choice.recommended', required: 'kn.choice.required',
        works: 'kn.choice.works', 'with limits': 'kn.choice.with_limits', 'not supported': 'kn.choice.not_supported' };
    const word = (words, v) => (own(words, v) ? t(words[v]) : v);
    const L = () => window.meshwrightI18n;
    const t = (key, params) => L().t(key, params);
    const own = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

    const logic = {
        MOST,

        /* 1800 as "1,800", 0.35 as "0.35"; very large ones as a power of ten. */
        number(v) {
            const n = Number(v);
            if (!Number.isFinite(n)) return '';
            if (Math.abs(n) >= 1e6) {
                const p = Math.floor(Math.log10(Math.abs(n)));
                const m = Math.round((n / 10 ** p) * 10) / 10;
                const lang = L().language();
                return m === 1 ? `10^${p}` : `${lang === 'en' ? m : m.toLocaleString(lang)} × 10^${p}`;
            }
            const lang = L().language();
            return n.toLocaleString(lang === 'en' ? 'en-GB' : lang, { maximumFractionDigits: 3 });
        },

        /* A figure as a person reads it: "49.8 ± 0.4 MPa", "190 to 230 °C", "over 700 %". */
        value(fig, field) {
            if (!fig) return '';
            const unit = field && field.unit ? `\u00a0${field.unit}` : '';
            // Words may name their unit themselves: "1.75, 2.85" needs one, "1.75 mm only" does not.
            if (fig.text != null && field && field.kind === 'choice') return word(CHOICE, fig.text);
            if (fig.text != null) return /\d$/.test(fig.text) && !fig.text.includes(unit.trim() || '\n') ? `${fig.text}${unit}` : String(fig.text);
            const n = logic.number;
            if (fig.min != null && fig.max != null) return t('kn.range', { min: n(fig.min), max: n(fig.max), unit });
            if (fig.min != null) return t('kn.or_more', { value: `${n(fig.min)}${unit}` });
            if (fig.max != null) return t('kn.or_less', { value: `${n(fig.max)}${unit}` });
            return `${n(fig.value)}${fig.pm != null ? ` ± ${n(fig.pm)}` : ''}${unit}`;
        },

        /* What was tested and how, for a figure that comes from a test. */
        how(fig, field) {
            if (!fig) return '';
            const parts = [];
            if (field && field.test) parts.push(fig.test || t('kn.untested'));
            if (fig.direction) parts.push(word(DIRECTION, fig.direction));
            else if (fig.specimen) parts.push(word(SPECIMEN, fig.specimen));
            if (fig.state) parts.push(word(STATE, fig.state));
            if (fig.load) parts.push(fig.load);
            if (fig.cond) parts.push(fig.cond);
            if (fig.note) parts.push(fig.note);
            return parts.join(' · ');
        },

        /* Every word asked for is somewhere in the text. */
        matches(hay, search) {
            const text = String(hay || '').toLowerCase();
            return String(search || '').toLowerCase().split(/\s+/).filter(Boolean).every(w => text.includes(w));
        },

        /* The kinds to list for a search and a form ('', 'filament', 'resin'), in families. */
        families(types, { search = '', form = '' } = {}) {
            const out = [];
            for (const t of types || []) {
                if (form && t.form !== form) continue;
                const hay = [t.name, t.family, ...(t.also || []), t.summary, ...(t.good_for || [])].join(' ');
                if (!logic.matches(hay, search)) continue;
                let f = out.find(x => x.name === t.family);
                if (!f) out.push(f = { name: t.family, types: [] });
                f.types.push(t);
            }
            return out;
        },

        /* The products to list for the filters. `types` and `makers` are maps by id. */
        products(all, types, makers, { search = '', form = '', type = '', maker = '' } = {}) {
            return (all || []).filter(p => {
                const t = types[p.type] || {};
                if ((form && p.form !== form) || (type && p.type !== type) || (maker && p.maker !== maker)) return false;
                const m = makers[p.maker] || {};
                return logic.matches([m.name, p.name, t.name, t.family, ...(t.also || [])].join(' '), search);
            });
        },

        /* Tick or untick a product: {ids, full} ('full' when there is no room for another). */
        toggle(ids, id) {
            const now = [...(ids || [])];
            const i = now.indexOf(id);
            if (i >= 0) { now.splice(i, 1); return { ids: now, full: false }; }
            if (now.length >= MOST) return { ids: now, full: true };
            return { ids: [...now, id], full: false };
        },

        /* What was kept from last time, without products that are no longer in the list. */
        kept(raw, products) {
            let ids = [];
            try { ids = JSON.parse(raw || '[]'); } catch { ids = []; }
            const known = new Set((products || []).map(p => p.id));
            return (Array.isArray(ids) ? ids : []).filter(id => known.has(id)).slice(0, MOST);
        },

        /* A product's figures in the order of the fields: [{group, rows: [{field, figures}]}]. */
        sheet(product, fields, groups) {
            const out = [];
            for (const [key, name] of groups || []) {
                const rows = (fields || []).filter(f => f.group === key)
                    .map(field => ({ field, figures: (product.figures || []).filter(x => x.field === field.key) }))
                    .filter(r => r.figures.length);
                if (rows.length) out.push({ group: name, rows });
            }
            return out;
        },

        /* The comparison's rows in their groups. `fair` keeps only rows where at least two
           products can be compared. */
        table(result, fields, groups, fair = false) {
            const byKey = Object.fromEntries((fields || []).map(f => [f.key, f]));
            const out = [];
            for (const [key, name] of groups || []) {
                const rows = (result.rows || []).filter(r => byKey[r.field] && byKey[r.field].group === key)
                    .filter(r => !fair || r.cells.filter(c => c.state === 'ok').length >= 2)
                    .map(r => ({ ...r, def: byKey[r.field] }));
                if (rows.length) out.push({ group: name, rows });
            }
            return out;
        },

        /* "3 products from 2 makers" under the window's name. */
        coverage(c) {
            if (!c) return '';
            const n = logic.number;
            const count = (key, v) => t(key, { count: Number(v), n: n(v) });
            return t('kn.coverage', { products: count('kn.count.products', c.products), filaments: count('kn.count.filaments', c.filaments),
                resins: count('kn.count.resins', c.resins), makers: count('kn.count.makers', c.makers),
                figures: count('kn.count.figures', c.figures) });
        },

        source(s) {
            if (!s) return '';
            return [own(SOURCE, s.kind) ? t(SOURCE[s.kind]) : s.kind, s.version ? t('kn.version', { version: s.version }) : '',
                s.checked ? t('kn.checked', { date: s.checked }) : ''].filter(Boolean).join(', ');
        },
    };

    if (typeof document === 'undefined') {
        window.meshwrightKnowledge = { logic };
        return;
    }

    /* ======================================================================= the page */
    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    /* 10^12 with the power raised. */
    const shown = s => text(s).replace(/10\^(\d+)/g, '10<sup>$1</sup>');

    let data = null;                      // knowledge_library's answer, once
    let types = {}, makers = {}, fields = {};
    let view = 'guide';
    let kind = 'pla', product = '';
    let chosen = [];                      // product ids to compare
    let compared = null;                  // knowledge_compare's answer, and for which ids
    let comparedFor = '';
    let cameFrom = null;                  // what had the focus before

    const isOpen = () => !$('knowledge').classList.contains('hidden');
    const makerName = p => (makers[p.maker] || {}).name || p.maker;
    const filters = () => ({ search: $('knSearch').value, form: $('knForm').value, type: $('knType').value, maker: $('knMaker').value });

    function link(url, words) {
        return `<a href="${text(url)}" data-url="${text(url)}" title="${text(t('common.opens_in_browser'))}: ${text(url)}">${text(words)}</a>`;
    }
    const list = (title, items, cls = '') => (items && items.length
        ? `<section class="${cls}"><h4>${text(title)}</h4><ul>${items.map(x => `<li>${text(x)}</li>`).join('')}</ul></section>` : '');

    function tick(p) {
        return `<label class="check kn-tick"><input type="checkbox" data-compare="${text(p.id)}" ${chosen.includes(p.id) ? 'checked' : ''}><span>${text(t('kn.compare'))}</span></label>`;
    }

    /* ---------------------------------------------------------------- the guide */
    function drawKinds() {
        const families = logic.families(data.types, filters());
        $('knList').innerHTML = families.map(f => `<h4>${text(f.name)}</h4>${f.types.map(t =>
            `<button type="button" data-kind="${text(t.id)}" ${t.id === kind ? 'aria-current="true"' : ''}>${text(t.name)}</button>`).join('')}`).join('')
            || `<p class="kn-none">${text(t('kn.none_kinds'))}</p>`;
    }

    function drawKind() {
        const type = types[kind];
        if (!type) return;
        const made = data.products.filter(p => p.type === type.id);
        const spread = data.typical[type.id] || [];
        const range = s => { const f = fields[s.field]; return logic.value(s.low === s.high ? { value: s.low } : { min: s.low, max: s.high }, f); };
        $('knPage').innerHTML = `
            <h3>${text(type.name)}</h3>
            ${(type.also || []).length ? `<p class="kn-also">${text(t('kn.also', { list: type.also.join(', ') }))}</p>` : ''}
            <p class="kn-lead">${text(type.summary)}</p>
            <div class="kn-pair">${list(t('kn.good_for'), type.good_for)}${list(t('kn.not_for'), type.avoid_for)}</div>
            <div class="kn-pair">${list(t('kn.benefits'), type.benefits, 'kn-plus')}${list(t('kn.drawbacks'), type.drawbacks, 'kn-minus')}</div>
            ${list(t('kn.how_to_print'), type.how_to_print)}
            ${list(t('kn.safety'), type.safety, 'kn-safety')}
            ${spread.length ? `<section><h4>${text(t('kn.spread'))}</h4>
                <table class="kn-spread"><tbody>${spread.map(s => `<tr><th scope="row">${text(fields[s.field].label)}</th>
                <td>${shown(range(s))}</td><td class="kn-how">${text([s.test, t('kn.count.products', { count: Number(s.products), n: s.products })].filter(Boolean).join(' · '))}</td></tr>`).join('')}</tbody></table></section>` : ''}
            <section><h4>${text(t('kn.of_this_kind'))}</h4>${made.length ? `<ul class="kn-products">${made.map(p =>
                `<li><button type="button" class="kn-link" data-product="${text(p.id)}">${text(makerName(p))} ${text(p.name)}</button>${tick(p)}</li>`).join('')}</ul>`
                : `<p class="kn-none">${text(t('kn.none_of_kind'))}</p>`}</section>
            ${(type.sources || []).length ? `<p class="kn-sources">${t('kn.written_from', { list: type.sources.map(s => link(data.guides[s].url, data.guides[s].title)).join(', ') })}</p>` : ''}`;
        $('knPage').scrollTop = 0;
    }

    /* ------------------------------------------------------------- the products */
    function drawProducts() {
        const found = logic.products(data.products, types, makers, filters());
        if (found.length && !found.some(p => p.id === product)) product = found[0].id;
        $('knList').innerHTML = `<p class="kn-count" role="status">${text(t('kn.found', { count: data.products.length, found: found.length, total: data.products.length }))}</p>${found.map(p =>
            `<div class="kn-item"><input type="checkbox" data-compare="${text(p.id)}" ${chosen.includes(p.id) ? 'checked' : ''} aria-label="${text(t('kn.compare_aria', { name: `${makerName(p)} ${p.name}` }))}" title="${text(t('kn.tick_tip'))}">
             <button type="button" data-product="${text(p.id)}" ${p.id === product ? 'aria-current="true"' : ''}><span>${text(p.name)}</span><small>${text(makerName(p))} · ${text(types[p.type].name)}</small></button></div>`).join('')
            || `<p class="kn-none">${text(t('kn.none_products'))}</p>`}`;
        if (found.length) drawProduct(); else $('knPage').innerHTML = '';
    }

    function figureHtml(fig, field, sources) {
        const s = sources[fig.source];
        const how = logic.how(fig, field);
        const given = fig.as_given ? ` · ${t('kn.as_given', { value: fig.as_given })}` : '';
        return `<div class="kn-fig"><span class="kn-val">${shown(logic.value(fig, field))}</span>${how || given ? `<span class="kn-how">${shown(how + given)}</span>` : ''}${
            Object.keys(sources).length > 1 && s ? `<span class="kn-how">${text(t('kn.from', { source: logic.source(s) }))}</span>` : ''}</div>`;
    }

    function drawProduct() {
        const p = data.products.find(x => x.id === product);
        if (!p) return;
        const type = types[p.type];
        const sheet = logic.sheet(p, data.fields, data.groups);
        $('knPage').innerHTML = `
            <div class="kn-title"><div><h3>${text(makerName(p))} ${text(p.name)}</h3>
            <p class="kn-also">${text(t('kn.kind'))} <button type="button" class="kn-link" data-kind="${text(type.id)}">${text(type.name)}</button>${p.discontinued ? ` · ${text(t('kn.discontinued'))}` : ''}</p></div>${tick(p)}</div>
            ${p.note ? `<p class="kn-lead">${text(p.note)}</p>` : ''}
            ${sheet.map(g => `<section><h4>${text(g.group)}</h4><table class="kn-sheet"><tbody>${g.rows.map(r =>
                `<tr><th scope="row">${label(r.field)}</th><td>${r.figures.map(f => figureHtml(f, r.field, p.sources)).join('')}</td></tr>`).join('')}</tbody></table></section>`).join('')}
            <p class="kn-sources">${t('kn.figures_from', { list: Object.values(p.sources).map(s => `${link(s.url, s.title || t('kn.the_source'))} (${text(logic.source(s))})`).join('; ') })}</p>`;
        $('knPage').scrollTop = 0;
    }

    /* A field's name that opens to say what it means. */
    const label = f => `<details class="kn-label"><summary>${text(f.label)}</summary><span>${text(f.hint)}</span></details>`;

    /* ------------------------------------------------------------- side by side */
    async function drawCompare() {
        const page = $('knCompare');
        const chips = chosen.map(id => data.products.find(p => p.id === id)).filter(Boolean);
        if (chips.length < 2) {
            page.innerHTML = `<div class="kn-empty"><h3>${text(t('kn.side_by_side'))}</h3><p>${t(chips.length ? 'kn.tick_one_more' : 'kn.tick_two', { compare: `<strong>${text(t('kn.compare'))}</strong>`, count: MOST })}</p>${
                chips.length ? `<p>${text(t('kn.ticked_so_far', { name: `${makerName(chips[0])} ${chips[0].name}` }))}</p>` : ''}<button type="button" class="btn" data-go="products">${text(t('kn.choose_products'))}</button></div>`;
            return;
        }
        const key = chosen.join(',');
        if (comparedFor !== key) {
            page.innerHTML = `<p class="kn-none">${text(t('compare.comparing'))}</p>`;
            const result = await api().knowledge_compare(chosen);
            if (chosen.join(',') !== key) return;           // ticked another one meanwhile
            if (!result || !result.success) {
                page.innerHTML = `<p class="kn-none">${text((result && result.error) || t('kn.compare_failed'))}</p>`;
                return;
            }
            compared = result;
            comparedFor = key;
        }
        const groups = logic.table(compared, data.fields, data.groups, $('knFair').checked);
        const cell = (c, r) => {
            if (c.state === 'unknown') return `<td class="kn-unknown"><span title="${text(t('kn.no_figure_tip'))}">${text(t('kn.no_figure'))}</span></td>`;
            const [first, ...rest] = c.figures;
            const one = f => `<span class="kn-val">${shown(logic.value(f, r.def))}</span>${logic.how(f, r.def) ? `<span class="kn-how">${shown(logic.how(f, r.def))}</span>` : ''}`;
            return `<td class="${c.state === 'different' ? 'kn-different' : ''}">${one(first)}${c.state === 'different' ? `<span class="kn-badge warn">${text(t('kn.different'))}</span>` : ''}${
                c.highest ? `<span class="kn-badge">${text(t('kn.highest'))}</span>` : ''}${rest.length ? `<details class="kn-more"><summary>${text(t('kn.more', { count: rest.length }))}</summary>${rest.map(f => `<div>${one(f)}</div>`).join('')}</details>` : ''}</td>`;
        };
        page.innerHTML = `<table class="kn-table" style="--kn-n:${compared.products.length}"><thead><tr><td></td>${compared.products.map(p =>
            `<th scope="col"><button type="button" class="kn-x" data-drop="${text(p.id)}" title="${text(t('kn.take_out'))}" aria-label="${text(t('kn.take_out_aria', { name: `${p.maker} ${p.name}` }))}">&times;</button><small>${text(p.maker)}</small><button type="button" class="kn-link" data-product="${text(p.id)}">${text(p.name)}</button><small>${text(types[p.type].name)}</small></th>`).join('')}</tr></thead>
            ${groups.map(g => `<tbody><tr class="kn-group"><th colspan="${compared.products.length + 1}" scope="colgroup">${text(g.group)}</th></tr>${g.rows.map(r =>
                `<tr><th scope="row">${label(r.def)}${r.note ? `<small class="kn-note">${text(r.note)}</small>` : ''}</th>${r.cells.map(c => cell(c, r)).join('')}</tr>`).join('')}</tbody>`).join('')}</table>
            ${groups.length ? '' : `<p class="kn-none">${text(t('kn.none_comparable'))}</p>`}`;
    }

    /* ------------------------------------------------------------- the window */
    function draw() {
        for (const b of $('knTabs').querySelectorAll('[role="tab"]')) {
            const on = b.dataset.view === view;
            b.setAttribute('aria-selected', String(on));
            b.tabIndex = on ? 0 : -1;
        }
        $('knCount').textContent = chosen.length ? ` (${chosen.length})` : '';
        $('knBrowse').classList.toggle('hidden', view === 'compare' || view === 'fit');
        $('knCompare').classList.toggle('hidden', view !== 'compare');
        $('knFit').classList.toggle('hidden', view !== 'fit');
        $('knFairBox').classList.toggle('hidden', view !== 'compare' || chosen.length < 2);
        $('btnKnClear').classList.toggle('hidden', view !== 'compare' || !chosen.length);
        for (const id of ['knSearch', 'knForm']) $(id).classList.toggle('hidden', view === 'compare' || view === 'fit');
        for (const id of ['knType', 'knMaker']) $(id).classList.toggle('hidden', view !== 'products');
        if (view === 'guide') { drawKinds(); drawKind(); }
        else if (view === 'products') drawProducts();
        else if (view === 'fit') window.meshwrightFilamentFit.draw({ questions: data.fit, link, tick, sync });
        else drawCompare();
    }

    function say(words) { $('knSay').textContent = words; }

    function choose(id) {
        const next = logic.toggle(chosen, id);
        if (next.full) say(t('kn.full', { count: MOST }));
        else say('');
        chosen = next.ids;
        try { localStorage.setItem(KEPT, JSON.stringify(chosen)); } catch { /* not kept */ }
        sync();
    }

    /* The Compare ticks and the count, wherever they are shown. */
    function sync() {
        for (const box of $('knowledge').querySelectorAll('[data-compare]')) box.checked = chosen.includes(box.dataset.compare);
        $('knCount').textContent = chosen.length ? ` (${chosen.length})` : '';
    }

    const option = (value, words) => `<option value="${text(value)}">${text(words)}</option>`;

    async function load() {
        if (data) return true;
        const a = api();
        const result = a && a.knowledge_library ? await a.knowledge_library() : null;
        if (!result || !result.success) return false;
        data = result;
        types = Object.fromEntries(data.types.map(t => [t.id, t]));
        makers = Object.fromEntries(data.makers.map(m => [m.id, m]));
        fields = Object.fromEntries(data.fields.map(f => [f.key, f]));
        const used = new Set(data.products.map(p => p.maker));
        const kinds = new Set(data.products.map(p => p.type));
        $('knType').innerHTML = option('', t('kn.every_kind')) + data.types.filter(t => kinds.has(t.id)).map(t => option(t.id, t.name)).join('');
        $('knMaker').innerHTML = option('', t('kn.every_maker')) + data.makers.filter(m => used.has(m.id)).map(m => option(m.id, m.name)).join('');
        $('knCoverage').textContent = logic.coverage(data.coverage);
        let raw = null;
        try { raw = localStorage.getItem(KEPT); } catch { /* nothing kept */ }
        chosen = logic.kept(raw, data.products);
        return true;
    }

    async function open(where = {}) {
        if (!isOpen()) cameFrom = where.from || document.activeElement;
        $('knowledge').classList.remove('hidden');
        let ready = false;
        try { ready = await load(); } catch { /* said below */ }
        if (!ready) { $('knPage').innerHTML = `<p class="kn-none">${text(t('kn.not_opened'))}</p>`; return; }
        if (where.view) view = where.view;
        if (where.kind && types[where.kind]) {
            kind = where.kind;
            $('knSearch').value = $('knForm').value = '';           // or the list might not hold it
        }
        draw();
        const now = where.kind && $('knList').querySelector('[aria-current]');
        if (now) now.scrollIntoView({ block: 'nearest' });
        $(view === 'compare' ? 'knTabCompare' : view === 'fit' ? 'knTabFit' : 'knSearch').focus({ preventScroll: true });
    }

    function close() {
        $('knowledge').classList.add('hidden');
        if (cameFrom && cameFrom.isConnected) cameFrom.focus({ preventScroll: true });
        cameFrom = null;
    }

    document.addEventListener('DOMContentLoaded', () => {
        const box = $('knowledge');
        if (!box) return;
        $('btnKnClose').addEventListener('click', close);
        box.addEventListener('click', e => {
            if (e.target === box) { close(); return; }
            const a = e.target.closest('a[data-url]');
            if (a) {
                e.preventDefault();
                const go = window.meshwright && window.meshwright.openExternal;
                if (go) go(a.dataset.url);
                return;
            }
            const b = e.target.closest('button');
            if (!b || !data) return;
            if (b.dataset.view) { view = b.dataset.view; say(''); draw(); }
            else if (b.dataset.go) { view = b.dataset.go; draw(); }
            else if (b.dataset.drop) { choose(b.dataset.drop); draw(); }
            else if (b.dataset.kind) { kind = b.dataset.kind; if (view !== 'guide') { view = 'guide'; $('knSearch').value = ''; } draw(); }
            else if (b.dataset.product) {
                product = b.dataset.product;
                if (view !== 'products') { view = 'products'; for (const id of ['knSearch', 'knForm', 'knType', 'knMaker']) $(id).value = ''; }
                draw();
                const now = $('knList').querySelector('[aria-current]');
                if (now) now.scrollIntoView({ block: 'nearest' });
            }
        });
        box.addEventListener('change', e => { if (e.target.dataset.compare) choose(e.target.dataset.compare); });
        $('knSearch').addEventListener('input', () => { if (data) (view === 'products' ? drawProducts : drawKinds)(); });
        for (const id of ['knForm', 'knType', 'knMaker']) $(id).addEventListener('change', () => { if (data) draw(); });
        $('knFair').addEventListener('change', () => { if (data) drawCompare(); });
        $('btnKnClear').addEventListener('click', () => { for (const id of [...chosen]) choose(id); draw(); });
        $('knTabs').addEventListener('keydown', e => {
            const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
            if (!step) return;
            const all = [...$('knTabs').querySelectorAll('[role="tab"]')];
            const next = all[(all.findIndex(b => b.dataset.view === view) + step + all.length) % all.length];
            next.click();
            next.focus();
        });

        // Keys stay in this window: Esc closes it, and nothing typed here reaches the viewport's shortcuts.
        document.addEventListener('keydown', e => {
            if (!isOpen()) return;
            if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
            if (box.contains(e.target)) return;
            e.stopPropagation();
            if (e.key === 'Tab') { e.preventDefault(); $('btnKnClose').focus(); }
        }, true);
        box.addEventListener('keydown', e => {
            e.stopPropagation();
            if (e.key !== 'Tab') return;
            const all = [...box.querySelectorAll('button, input, select, a[href], summary')].filter(el => !el.disabled && el.offsetParent !== null && el.tabIndex >= 0);
            if (!all.length) return;
            const first = all[0], last = all[all.length - 1];
            if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
            else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        });
    });

    window.meshwrightKnowledge = { logic, open, close };
})();
