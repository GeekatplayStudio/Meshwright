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
    const DIRECTION = { flat: 'printed lying flat', 'on edge': 'printed on its long edge', upright: 'printed standing: pulls the layers apart' };
    const SOURCE = { 'maker sheet': "the maker's data sheet", 'maker page': "the maker's web page", 'copy of maker sheet': "a shop's copy of the maker's data sheet" };

    const logic = {
        MOST,

        /* 1800 as "1,800", 0.35 as "0.35"; very large ones as a power of ten. */
        number(v) {
            const n = Number(v);
            if (!Number.isFinite(n)) return '';
            if (Math.abs(n) >= 1e6) {
                const p = Math.floor(Math.log10(Math.abs(n)));
                const m = Math.round((n / 10 ** p) * 10) / 10;
                return m === 1 ? `10^${p}` : `${m} × 10^${p}`;
            }
            return n.toLocaleString('en-GB', { maximumFractionDigits: 3 });
        },

        /* A figure as a person reads it: "49.8 ± 0.4 MPa", "190 to 230 °C", "over 700 %". */
        value(fig, field) {
            if (!fig) return '';
            const unit = field && field.unit ? `\u00a0${field.unit}` : '';
            // Words may name their unit themselves: "1.75, 2.85" needs one, "1.75 mm only" does not.
            if (fig.text != null) return /\d$/.test(fig.text) && !fig.text.includes(unit.trim() || '\n') ? `${fig.text}${unit}` : String(fig.text);
            const n = logic.number;
            if (fig.min != null && fig.max != null) return `${n(fig.min)} to ${n(fig.max)}${unit}`;
            if (fig.min != null) return `${n(fig.min)}${unit} or more`;
            if (fig.max != null) return `${n(fig.max)}${unit} or less`;
            return `${n(fig.value)}${fig.pm != null ? ` ± ${n(fig.pm)}` : ''}${unit}`;
        },

        /* What was tested and how, for a figure that comes from a test. */
        how(fig, field) {
            if (!fig) return '';
            const parts = [];
            if (field && field.test) parts.push(fig.test || 'test not named');
            if (fig.direction) parts.push(DIRECTION[fig.direction] || fig.direction);
            else if (fig.specimen) parts.push(fig.specimen);
            if (fig.state) parts.push(fig.state);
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
            return `${n(c.products)} products (${n(c.filaments)} filaments, ${n(c.resins)} resins) from ${n(c.makers)} makers, with ${n(c.figures)} figures, each with its source.`;
        },

        source(s) {
            if (!s) return '';
            return [SOURCE[s.kind] || s.kind, s.version ? `version ${s.version}` : '', s.checked ? `read ${s.checked}` : ''].filter(Boolean).join(', ');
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
        return `<a href="${text(url)}" data-url="${text(url)}" title="Opens in your web browser: ${text(url)}">${text(words)}</a>`;
    }
    const list = (title, items, cls = '') => (items && items.length
        ? `<section class="${cls}"><h4>${title}</h4><ul>${items.map(x => `<li>${text(x)}</li>`).join('')}</ul></section>` : '');

    function tick(p) {
        return `<label class="check kn-tick"><input type="checkbox" data-compare="${text(p.id)}" ${chosen.includes(p.id) ? 'checked' : ''}><span>Compare</span></label>`;
    }

    /* ---------------------------------------------------------------- the guide */
    function drawKinds() {
        const families = logic.families(data.types, filters());
        $('knList').innerHTML = families.map(f => `<h4>${text(f.name)}</h4>${f.types.map(t =>
            `<button type="button" data-kind="${text(t.id)}" ${t.id === kind ? 'aria-current="true"' : ''}>${text(t.name)}</button>`).join('')}`).join('')
            || '<p class="kn-none">Nothing matches. Try a shorter word, or clear the search.</p>';
    }

    function drawKind() {
        const t = types[kind];
        if (!t) return;
        const made = data.products.filter(p => p.type === t.id);
        const spread = data.typical[t.id] || [];
        const range = s => { const f = fields[s.field]; return logic.value(s.low === s.high ? { value: s.low } : { min: s.low, max: s.high }, f); };
        $('knPage').innerHTML = `
            <h3>${text(t.name)}</h3>
            ${(t.also || []).length ? `<p class="kn-also">Also sold as: ${t.also.map(text).join(', ')}</p>` : ''}
            <p class="kn-lead">${text(t.summary)}</p>
            <div class="kn-pair">${list('Good for', t.good_for)}${list('Not for', t.avoid_for)}</div>
            <div class="kn-pair">${list('Benefits', t.benefits, 'kn-plus')}${list('Drawbacks', t.drawbacks, 'kn-minus')}</div>
            ${list('How to print it', t.how_to_print)}
            ${list('Safety', t.safety, 'kn-safety')}
            ${spread.length ? `<section><h4>What our products of this kind show</h4>
                <table class="kn-spread"><tbody>${spread.map(s => `<tr><th scope="row">${text(fields[s.field].label)}</th>
                <td>${shown(range(s))}</td><td class="kn-how">${text([s.test, `${s.products} products`].filter(Boolean).join(' · '))}</td></tr>`).join('')}</tbody></table></section>` : ''}
            <section><h4>Products of this kind</h4>${made.length ? `<ul class="kn-products">${made.map(p =>
                `<li><button type="button" class="kn-link" data-product="${text(p.id)}">${text(makerName(p))} ${text(p.name)}</button>${tick(p)}</li>`).join('')}</ul>`
                : '<p class="kn-none">We hold no product of this kind yet.</p>'}</section>
            ${(t.sources || []).length ? `<p class="kn-sources">Written from: ${t.sources.map(s => link(data.guides[s].url, data.guides[s].title)).join(', ')}.</p>` : ''}`;
        $('knPage').scrollTop = 0;
    }

    /* ------------------------------------------------------------- the products */
    function drawProducts() {
        const found = logic.products(data.products, types, makers, filters());
        if (found.length && !found.some(p => p.id === product)) product = found[0].id;
        $('knList').innerHTML = `<p class="kn-count" role="status">${found.length} of ${data.products.length} products</p>${found.map(p =>
            `<div class="kn-item"><input type="checkbox" data-compare="${text(p.id)}" ${chosen.includes(p.id) ? 'checked' : ''} aria-label="Compare ${text(makerName(p))} ${text(p.name)}" title="Tick to compare">
             <button type="button" data-product="${text(p.id)}" ${p.id === product ? 'aria-current="true"' : ''}><span>${text(p.name)}</span><small>${text(makerName(p))} · ${text(types[p.type].name)}</small></button></div>`).join('')
            || '<p class="kn-none">Nothing matches. Clear a filter or the search.</p>'}`;
        if (found.length) drawProduct(); else $('knPage').innerHTML = '';
    }

    function figureHtml(fig, field, sources) {
        const s = sources[fig.source];
        const how = logic.how(fig, field);
        const given = fig.as_given ? ` · the sheet says ${fig.as_given}` : '';
        return `<div class="kn-fig"><span class="kn-val">${shown(logic.value(fig, field))}</span>${how || given ? `<span class="kn-how">${shown(how + given)}</span>` : ''}${
            Object.keys(sources).length > 1 && s ? `<span class="kn-how">from ${text(logic.source(s))}</span>` : ''}</div>`;
    }

    function drawProduct() {
        const p = data.products.find(x => x.id === product);
        if (!p) return;
        const t = types[p.type];
        const sheet = logic.sheet(p, data.fields, data.groups);
        $('knPage').innerHTML = `
            <div class="kn-title"><div><h3>${text(makerName(p))} ${text(p.name)}</h3>
            <p class="kn-also">Kind: <button type="button" class="kn-link" data-kind="${text(t.id)}">${text(t.name)}</button>${p.discontinued ? ' · no longer sold' : ''}</p></div>${tick(p)}</div>
            ${p.note ? `<p class="kn-lead">${text(p.note)}</p>` : ''}
            ${sheet.map(g => `<section><h4>${text(g.group)}</h4><table class="kn-sheet"><tbody>${g.rows.map(r =>
                `<tr><th scope="row">${label(r.field)}</th><td>${r.figures.map(f => figureHtml(f, r.field, p.sources)).join('')}</td></tr>`).join('')}</tbody></table></section>`).join('')}
            <p class="kn-sources">Figures from ${Object.values(p.sources).map(s => `${link(s.url, s.title || 'the source')} (${text(logic.source(s))})`).join('; ')}. They describe the maker's test pieces. Your print depends on your printer and settings.</p>`;
        $('knPage').scrollTop = 0;
    }

    /* A field's name that opens to say what it means. */
    const label = f => `<details class="kn-label"><summary>${text(f.label)}</summary><span>${text(f.hint)}</span></details>`;

    /* ------------------------------------------------------------- side by side */
    async function drawCompare() {
        const page = $('knCompare');
        const chips = chosen.map(id => data.products.find(p => p.id === id)).filter(Boolean);
        if (chips.length < 2) {
            page.innerHTML = `<div class="kn-empty"><h3>Compare side by side</h3><p>Tick <strong>Compare</strong> on ${chips.length ? 'one more product' : 'two or more products'}, under Guide or Products. Up to ${MOST} at a time.</p>${
                chips.length ? `<p>Ticked so far: ${text(makerName(chips[0]))} ${text(chips[0].name)}.</p>` : ''}<button type="button" class="btn" data-go="products">Choose products</button></div>`;
            return;
        }
        const key = chosen.join(',');
        if (comparedFor !== key) {
            page.innerHTML = '<p class="kn-none">Comparing…</p>';
            const result = await api().knowledge_compare(chosen);
            if (chosen.join(',') !== key) return;           // ticked another one meanwhile
            if (!result || !result.success) {
                page.innerHTML = `<p class="kn-none">${text((result && result.error) || 'The comparison did not work.')}</p>`;
                return;
            }
            compared = result;
            comparedFor = key;
        }
        const groups = logic.table(compared, data.fields, data.groups, $('knFair').checked);
        const cell = (c, r) => {
            if (c.state === 'unknown') return '<td class="kn-unknown"><span title="The maker does not give this figure, or we did not find it">no figure</span></td>';
            const [first, ...rest] = c.figures;
            const one = f => `<span class="kn-val">${shown(logic.value(f, r.def))}</span>${logic.how(f, r.def) ? `<span class="kn-how">${shown(logic.how(f, r.def))}</span>` : ''}`;
            return `<td class="${c.state === 'different' ? 'kn-different' : ''}">${one(first)}${c.state === 'different' ? '<span class="kn-badge warn">different test</span>' : ''}${
                c.highest ? '<span class="kn-badge">highest</span>' : ''}${rest.length ? `<details class="kn-more"><summary>${rest.length} more</summary>${rest.map(f => `<div>${one(f)}</div>`).join('')}</details>` : ''}</td>`;
        };
        page.innerHTML = `<table class="kn-table" style="--kn-n:${compared.products.length}"><thead><tr><td></td>${compared.products.map(p =>
            `<th scope="col"><button type="button" class="kn-x" data-drop="${text(p.id)}" title="Take out" aria-label="Take out ${text(p.maker)} ${text(p.name)}">&times;</button><small>${text(p.maker)}</small><button type="button" class="kn-link" data-product="${text(p.id)}">${text(p.name)}</button><small>${text(types[p.type].name)}</small></th>`).join('')}</tr></thead>
            ${groups.map(g => `<tbody><tr class="kn-group"><th colspan="${compared.products.length + 1}" scope="colgroup">${text(g.group)}</th></tr>${g.rows.map(r =>
                `<tr><th scope="row">${label(r.def)}${r.note ? `<small class="kn-note">${text(r.note)}</small>` : ''}</th>${r.cells.map(c => cell(c, r)).join('')}</tr>`).join('')}</tbody>`).join('')}</table>
            ${groups.length ? '' : '<p class="kn-none">No figure of these products was tested the same way. Untick “Only what can be compared” to see them all.</p>'}`;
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
        if (next.full) say(`You can compare up to ${MOST} products. Take one out first.`);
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
        $('knType').innerHTML = option('', 'Every kind') + data.types.filter(t => kinds.has(t.id)).map(t => option(t.id, t.name)).join('');
        $('knMaker').innerHTML = option('', 'Every maker') + data.makers.filter(m => used.has(m.id)).map(m => option(m.id, m.name)).join('');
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
        if (!ready) { $('knPage').innerHTML = '<p class="kn-none">The guide could not be opened. Please restart Meshwright.</p>'; return; }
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
