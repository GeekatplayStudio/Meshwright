/*
 * My printers: the printers this person owns, kept at the top of the printer list.
 *
 * The catalogue says what a model of printer is; My printers says what *this* one is:
 * the name its owner calls it, the nozzle fitted today, the spools loaded and what they
 * cost (engine/my_printers.py). How long its prints really take is Cost and time's
 * "Match my slicer", kept per printer, so there is no second time factor here.
 * They come first in list_printers as `my|<id>` machines, and a `my|` id works as the
 * printer everywhere, so choosing one in Print check is all the other cards need.
 *
 * Three places on the page:
 *   - in Print check, a row of chips (one click chooses one of mine) and, under the
 *     Model box, "☆ Add to My printers" for the catalogue printer chosen, or "★" when
 *     it is already one of mine, with Edit;
 *   - the My printers dialog: the list, each with Choose, Edit and Remove, and
 *     "Create your own printer" for a machine the catalogue does not have;
 *   - Cost and time, whose price box, left empty, uses the price kept here (priceFor).
 *
 * Kept in settings, not in the model, so there is no undo: removing asks first, as
 * the app does for every step it cannot take back (meshwright.confirm).
 *
 * The rules (grouping and ordering the list, what is sent, checking what was typed)
 * are in `logic`, apart from the page, so they can be tested
 * (tests/test_my_printers_logic.cjs).
 *
 * Exposes window.meshwrightMyPrinters = { logic, open, edit, create, add, entry, priceFor }.
 */
(function () {
    'use strict';

    const PREFIX = 'my|';
    const HEADING = 'My printers';           // the maker name the engine gives them (printers.MINE_MAKER)
    // engine/my_printers.py: what it keeps, and the ranges it accepts.
    const LIMITS = {
        printers: 24, spools: 32, name: 40, material: 24,
        nozzle: [0.1, 2], layer: [0.01, 1], price: [0, 100000], time: [0.2, 5],    // time_factor: kept as it is, never shown
        build: [1, 5000], pixel: [5, 500],
    };
    const MATERIALS = ['PLA', 'PETG', 'ABS', 'ASA', 'TPU', 'PC', 'PA', 'PLA Silk', 'PLA Matte'];
    // Filament colours offered for a new spool: the first one not loaded already.
    const SPOOL_COLOURS = ['#FFFFFF', '#1A1A1A', '#D7322D', '#2F6FE0', '#F2C230', '#3DAE6A', '#8E4FC2', '#EE7F2D'];
    const BUILD_KEYS = [['width', 'width'], ['depth', 'depth'], ['height', 'height']];

    const finite = v => typeof v === 'number' && Number.isFinite(v);
    // A number as a person would type it: 0.4, 22, 0.05; '' for none.
    const shown = v => (v == null || v === '' || !Number.isFinite(Number(v)) ? ''
        : String(Math.round(Number(v) * 10000) / 10000));
    const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || `${one}s`)}`;

    const logic = {
        PREFIX, HEADING, LIMITS, MATERIALS,

        /* One of mine: a machine from list_printers, or its id. */
        isMine(machine) {
            if (!machine) return false;
            if (typeof machine === 'string') return machine.toLowerCase().startsWith(PREFIX);
            return machine.mine === true || String(machine.id || '').toLowerCase().startsWith(PREFIX);
        },

        /* The id kept in settings ('7a2f3687') from a machine id ('my|7a2f3687'). */
        entryId(machineId) {
            const id = String(machineId || '');
            return id.toLowerCase().startsWith(PREFIX) ? id.slice(PREFIX.length) : id;
        },

        machineId(entryId) { return PREFIX + String(entryId || ''); },

        /* A number typed in a box: a comma is a point; '' and anything else are NaN. */
        parse(text) {
            if (typeof text === 'number') return text;
            const t = String(text == null ? '' : text).trim().replace(',', '.');
            return t === '' ? NaN : Number(t);
        },

        /* A hex colour as the engine keeps it ('#FF8800'), from '#ff8800', 'ff8800' or
           'f80'; '' when it is not a colour. */
        hex(value) {
            let t = String(value == null ? '' : value).trim().replace(/^#/, '');
            if (/^[0-9a-f]{3}$/i.test(t)) t = t.split('').map(c => c + c).join('');
            return /^[0-9a-f]{6}$/i.test(t) ? `#${t.toUpperCase()}` : '';
        },

        /* Mine, in the order they are kept (list_printers `mine`), else as listed. */
        mine(machines, order) {
            const list = (machines || []).filter(m => logic.isMine(m));
            if (!Array.isArray(order) || !order.length) return list;
            const at = id => { const i = order.indexOf(id); return i < 0 ? order.length : i; };
            return list.map((m, i) => [m, i]).sort((a, b) => (at(a[0].id) - at(b[0].id)) || (a[1] - b[1])).map(p => p[0]);
        },

        /* The machine one of mine is, in small words: "Creality K1", or for one they
           made themselves "Your own design". */
        machineOf(machine) {
            if (!machine) return '';
            return machine.based_on_name || (machine.based_on ? machine.based_on : 'Your own design');
        },

        /* The machine, for the small text beside a nickname: '' when the nickname already
           says it ("Creality K1" kept as it was added). */
        alsoMachine(machine) {
            const what = logic.machineOf(machine);
            return String(machine && machine.model || '').trim().toLowerCase() === what.toLowerCase() ? '' : what;
        },

        /* The Maker box: My printers first when there are any, then every maker A to Z. */
        makerOptions(machines) {
            const all = machines || [];
            const makers = [...new Set(all.filter(m => !logic.isMine(m)).map(m => m.maker))]
                .sort((a, b) => String(a).localeCompare(String(b)));
            const out = makers.map(m => ({ value: m, label: m }));
            if (all.some(m => logic.isMine(m))) out.unshift({ value: HEADING, label: `★ ${HEADING}` });
            return out;
        },

        /* The Model box for one maker. Mine by nickname with the machine after it; a
           machine this PC's slicer knows about says so. */
        modelOptions(machines, maker, order) {
            const all = machines || [];
            if (maker === HEADING) {
                return logic.mine(all, order).map(m => {
                    const what = logic.alsoMachine(m);
                    return { value: m.id, label: what ? `${m.model} — ${what}` : m.model };
                });
            }
            return all.filter(m => !logic.isMine(m) && m.maker === maker)
                .map(m => ({ value: m.id, label: `${m.model}${m.installed ? ' — on this PC' : ''}` }));
        },

        /* The chips above the list: one per printer of mine, the chosen one pressed. */
        chips(machines, chosenId, order) {
            return logic.mine(machines, order).map(m => ({
                id: m.id, name: m.model, machine: logic.alsoMachine(m), pressed: m.id === chosenId,
                title: `${m.model}: ${logic.spec(m)}`,
            }));
        },

        /* A machine's working sizes in a few words, for a tooltip. */
        spec(machine) {
            if (!machine) return '';
            const parts = [logic.machineOf(machine)];
            if (machine.technology === 'resin') {
                if (finite(Number(machine.pixel_um))) parts.push(`${shown(machine.pixel_um)} µm pixels`);
            } else if (finite(Number(machine.nozzle_mm))) parts.push(`${shown(machine.nozzle_mm)} mm nozzle`);
            if (Array.isArray(machine.build_mm) && machine.build_mm.some(Number)) parts.push(`plate ${machine.build_mm.map(shown).join(' × ')} mm`);
            return parts.join(', ');
        },

        /* What the star beside the Model box says for the printer chosen:
           'none' (nothing chosen), 'mine' (it is one of mine), 'owned' (a catalogue printer
           already in My printers, as `twin`), or 'add'. */
        star(chosen, machines, order) {
            if (!chosen || !chosen.id) return { state: 'none' };
            if (logic.isMine(chosen)) return { state: 'mine', id: chosen.id, nickname: chosen.model || chosen.nickname || '' };
            const twin = logic.mine(machines, order).find(m => m.based_on === chosen.id);
            if (twin) return { state: 'owned', twin: { id: twin.id, nickname: twin.model } };
            return { state: 'add' };
        },

        /* What "Add to My printers" sends for a catalogue printer: its id, and the nozzle
           and layer typed in Print check when they differ from the printer's own (and the
           engine would take them). The engine names it after the printer. */
        addPayload(machine, tuning = {}) {
            if (!machine || !machine.id || logic.isMine(machine)) return null;
            const out = { printer_id: machine.id, nickname: '' };
            const near = (a, b) => Math.abs(a - b) < 1e-6;
            if (machine.technology !== 'resin') {
                const n = logic.parse(tuning.unit);
                const [lo, hi] = LIMITS.nozzle;
                if (finite(n) && n >= lo && n <= hi && !near(n, Number(machine.nozzle_mm))) out.nozzle_mm = n;
            }
            const l = logic.parse(tuning.layer);
            const [llo, lhi] = LIMITS.layer;
            if (finite(l) && l >= llo && l <= lhi && !near(l, Number(machine.layer_mm))) out.layer_mm = l;
            return out;
        },

        /* Which printer Print check starts on, or stays on after the list changes: the one
           just asked for, the one already chosen, the catalogue printer a removed one of
           mine was, the one remembered, then the first of mine, one this PC's slicer knows,
           or the first of all. null for an empty list. */
        startId(machines, { choose, current, fallback, remembered } = {}) {
            const all = machines || [];
            const has = id => !!id && all.some(m => m.id === id);
            for (const id of [choose, current, fallback, remembered]) if (has(id)) return id;
            const first = all.find(m => logic.isMine(m)) || all.find(m => m.installed) || all[0];
            return first ? first.id : null;
        },

        /* Whether the printer startId gives is a guess: nobody chose it, and it is not one of
           mine nor the only one this PC's slicer knows (CHITUBOX lists every machine it
           ships with, dozens of them, which says nothing about the one they own). The alert and the checkup
           report then go by no printer, not by a machine the person may never have seen. */
        startIsGuess(machines, asked = {}) {
            const all = machines || [];
            const has = id => !!id && all.some(m => m.id === id);
            if ([asked.choose, asked.current, asked.fallback, asked.remembered].some(has)) return false;
            return !all.some(m => logic.isMine(m)) && all.filter(m => m.installed).length !== 1;
        },

        /* The same printer with the same sizes: an answer about one is an answer about the other. */
        sameTuning(a, b) {
            if (!a || !b || a.id !== b.id || a.technology !== b.technology) return false;
            const keys = ['nozzle_mm', 'pixel_um', 'layer_mm'];
            if (keys.some(k => Number(a[k] || 0) !== Number(b[k] || 0))) return false;
            return String(a.build_mm || '') === String(b.build_mm || '');
        },

        /* A blank form for "Create your own printer". */
        blankForm(technology = 'fdm') {
            return {
                id: '', printer_id: '', technology: technology === 'resin' ? 'resin' : 'fdm', machine: '',
                nickname: '', nozzle: '0.4', pixel: '', layer: '', width: '', depth: '', height: '',
                spools: [], price: '', time: '', usualLayer: technology === 'resin' ? 0.05 : 0.2,
            };
        },

        /* The form for one of mine, from list_my_printers (and its machine from
           list_printers, for the usual layer height). Every value as text, as typed. */
        formFrom(entry, machine) {
            const e = entry || {};
            const resin = e.technology === 'resin';
            const build = Array.isArray(e.build_mm) ? e.build_mm : [];
            const usual = machine && finite(Number(machine.layer_mm)) && !finite(Number(e.layer_mm)) ? Number(machine.layer_mm)
                : (resin ? 0.05 : 0.2);
            return {
                id: String(e.id || ''), printer_id: String(e.printer_id || ''), technology: resin ? 'resin' : 'fdm',
                machine: String(e.machine || ''), nickname: String(e.nickname || ''),
                nozzle: resin ? '' : shown(e.nozzle_mm), pixel: resin ? shown(e.pixel_um) : '',
                layer: shown(e.layer_mm),
                width: shown(build[0]), depth: shown(build[1]), height: shown(build[2]),
                spools: resin ? [] : (Array.isArray(e.spools) ? e.spools : []).map(s => ({
                    hex: logic.hex(s && s.hex) || '#FFFFFF', material: String((s && s.material) || ''), price: shown(s && s.price),
                })),
                price: shown(resin ? e.price_per_litre : e.price_per_kg),
                // Not shown or changed here (Match my slicer does that job); sent back as it was,
                // so editing in the window never resets one set another way (the MCP server).
                time: shown(e.time_factor),
                usualLayer: machine && finite(Number(machine.layer_mm)) ? Number(machine.layer_mm) : usual,
            };
        },

        /* A spool for the Add a spool button: a colour not loaded yet. */
        newSpool(spools) {
            const used = new Set((spools || []).map(s => logic.hex(s && s.hex)));
            return { hex: SPOOL_COLOURS.find(c => !used.has(c)) || SPOOL_COLOURS[0], material: 'PLA', price: '' };
        },

        /* Check the form and build what save_my_printer is sent:
           {ok: true, payload} or {ok: false, field, error} with the box to fix. */
        validate(form) {
            const f = form || {};
            const bad = (field, error) => ({ ok: false, field, error });
            const own = !String(f.printer_id || '').trim();
            const resin = f.technology === 'resin';
            const name = String(f.nickname == null ? '' : f.nickname).trim();
            if (own && !name) return bad('nickname', 'Give your printer a name, such as "Workshop Ender".');
            if (name.length > LIMITS.name) return bad('nickname', `Keep the name to ${LIMITS.name} characters or fewer.`);

            const payload = { printer_id: own ? '' : String(f.printer_id).trim(), nickname: name };
            if (f.id) payload.id = String(f.id);

            // An optional number in a range: null when empty.
            const optional = (text, [lo, hi], field, error) => {
                if (String(text == null ? '' : text).trim() === '') return { value: null };
                const v = logic.parse(text);
                if (!finite(v) || v < lo || v > hi) return { error: bad(field, error) };
                return { value: v };
            };

            if (own) {
                payload.technology = resin ? 'resin' : 'fdm';
                const build = [];
                for (const [key, word] of BUILD_KEYS) {
                    const v = logic.parse(f[key]);
                    const [lo, hi] = LIMITS.build;
                    if (!finite(v) || v < lo || v > hi) {
                        return bad(key, `Type the build ${word} in millimetres, from ${lo} to ${hi}. It is in the printer's specifications.`);
                    }
                    build.push(v);
                }
                payload.build_mm = build;
            }

            if (resin) {
                if (own) {
                    const v = logic.parse(f.pixel);
                    const [lo, hi] = LIMITS.pixel;
                    if (!finite(v) || v < lo || v > hi) {
                        return bad('pixel', `Type the pixel size in µm, from ${lo} to ${hi}. The specifications give it, often as "XY resolution".`);
                    }
                    payload.pixel_um = v;
                }
            } else {
                const n = optional(f.nozzle, LIMITS.nozzle, 'nozzle',
                    `Type the nozzle fitted in millimetres, from ${LIMITS.nozzle[0]} to ${LIMITS.nozzle[1]}. Most printers come with 0.4.`);
                if (n.error) return n.error;
                payload.nozzle_mm = n.value;
            }

            const layer = optional(f.layer, LIMITS.layer, 'layer',
                `Type a layer height from ${LIMITS.layer[0]} to ${LIMITS.layer[1]} mm, or leave it empty for the usual one.`);
            if (layer.error) return layer.error;
            payload.layer_mm = layer.value;

            const spools = resin ? [] : (Array.isArray(f.spools) ? f.spools : []);
            if (spools.length > LIMITS.spools) return bad('spools', `Up to ${LIMITS.spools} spools per printer. Remove the ones not loaded.`);
            payload.spools = [];
            for (let i = 0; i < spools.length; i++) {
                const s = spools[i] || {};
                const hex = logic.hex(s.hex);
                if (!hex) return bad(`spool-${i}-hex`, `Spool ${i + 1}: type its colour as a hex code such as #FF8800, or pick it from the swatch.`);
                const spool = { hex };
                const material = String(s.material || '').trim();
                if (material.length > LIMITS.material) return bad(`spool-${i}-material`, `Spool ${i + 1}: keep the material to ${LIMITS.material} characters.`);
                if (material) spool.material = material;
                const p = optional(s.price, LIMITS.price, `spool-${i}-price`,
                    `Spool ${i + 1}: type its price as a number from 0 to ${LIMITS.price[1]}, or leave it empty.`);
                if (p.error) return p.error;
                if (p.value != null) spool.price = p.value;
                payload.spools.push(spool);
            }

            const price = optional(f.price, LIMITS.price, 'price',
                `Type the price as a number from 0 to ${LIMITS.price[1]}, or leave it empty.`);
            if (price.error) return price.error;
            payload.price_per_kg = resin ? null : price.value;
            payload.price_per_litre = resin ? price.value : null;

            const time = logic.parse(f.time);
            if (finite(time) && time >= LIMITS.time[0] && time <= LIMITS.time[1]) payload.time_factor = time;
            return { ok: true, payload };
        },

        /* Money as Cost and time writes it, when its logic is on the page. */
        money(amount, symbol) {
            const cost = typeof window !== 'undefined' && window.meshwrightCost && window.meshwrightCost.logic;
            if (cost && cost.money) return cost.money(amount, symbol);
            return `${symbol || ''}${shown(amount)}`;
        },

        /* One line under a printer's name in the list. */
        summary(entry, symbol) {
            const e = entry || {};
            const resin = e.technology === 'resin';
            const parts = [];
            const build = Array.isArray(e.build_mm) ? e.build_mm : null;
            parts.push(e.printer_id ? (e.machine || e.printer_id)
                : `Your own design${build ? `, ${build.map(shown).join(' × ')} mm` : ''}`);
            if (resin) { if (e.pixel_um != null) parts.push(`${shown(e.pixel_um)} µm pixels`); }
            else if (e.nozzle_mm != null) parts.push(`${shown(e.nozzle_mm)} mm nozzle`);
            if (e.layer_mm != null) parts.push(`${shown(e.layer_mm)} mm layers`);
            if (!resin) {
                const n = (e.spools || []).length;
                if (n) parts.push(plural(n, 'spool'));
            }
            const per = resin ? e.price_per_litre : e.price_per_kg;
            if (per != null && per !== '') parts.push(`${logic.money(per, symbol)} ${resin ? 'a litre' : 'a kg'}`);
            return parts.join(' · ');
        },

        /* The question before removing, and what it means. */
        removeQuestion(nickname) {
            return `Remove ${nickname || 'this printer'} from My printers?`;
        },
        /* `own`: a printer they made themselves (not from the list). */
        removeDetail(own = false) {
            return own
                ? 'This printer you made yourself is forgotten, with its sizes, spools and prices. Your models are '
                    + 'not changed. This cannot be undone.'
                : 'Its nickname, nozzle, spools and prices are forgotten. The printer itself stays in the printer '
                    + 'list, so you can add it again. Your models are not changed. This cannot be undone.';
        },

        /* The price kept for one of mine, for Cost and time: {value, nickname, id} or null. */
        priceFor(entry) {
            if (!entry) return null;
            const per = entry.technology === 'resin' ? entry.price_per_litre : entry.price_per_kg;
            const v = Number(per);
            return per != null && per !== '' && finite(v) && v >= 0 ? { value: v, nickname: entry.nickname, id: logic.machineId(entry.id) } : null;
        },
    };

    if (typeof document === 'undefined') {
        window.meshwrightMyPrinters = { logic };
        return;
    }

    /* ======================================================================= the page */
    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const printer = () => window.meshwrightPrinter || null;
    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    function toast(key, opts) { if (app().toast) app().toast(key, opts); }

    let machines = [];            // list_printers' machines, as Print check has them
    let order = [];               // list_printers' `mine`
    let entries = [];             // list_my_printers' printers
    let adding = false;

    const chosenNow = () => {
        const p = printer();
        const now = p && p.current ? p.current() : null;
        return now ? machines.find(m => m.id === now.id) || null : null;
    };

    /* The currency symbol Cost and time uses. */
    function symbol() {
        try {
            const kept = JSON.parse(localStorage.getItem('meshwright.cost') || '{}');
            if (kept && kept.symbol) return String(kept.symbol).slice(0, 4);
        } catch { /* fall through */ }
        const cost = window.meshwrightCost && window.meshwrightCost.logic;
        return cost && cost.currencyFor ? cost.currencyFor(navigator.language) : '';
    }

    /* ---------- what is kept ---------- */
    async function fetchEntries() {
        const fn = bridge('list_my_printers');
        if (!fn) return;
        try {
            const res = await fn();
            if (res && res.success) entries = Array.isArray(res.printers) ? res.printers : [];
        } catch (e) { console.warn('Reading My printers:', e); }
        document.dispatchEvent(new CustomEvent('meshwright:my-printers', { detail: { printers: entries } }));
        renderList();
    }

    function entry(machineId) {
        const id = logic.entryId(machineId);
        return entries.find(e => e.id === id) || null;
    }

    /* Print check's list again, choosing `choose` when given. */
    async function reloadPrinters(opts) {
        const p = printer();
        if (p && p.reload) await p.reload(opts || {});
        else await fetchEntries();
    }

    /* ---------- Print check: the chips and the star ---------- */
    function renderChips() {
        const box = $('myPrinterChips');
        const list = $('myPrinterChipList');
        if (!box || !list) return;
        const now = chosenNow();
        const chips = logic.chips(machines, now ? now.id : null, order);
        box.classList.toggle('hidden', !chips.length);
        list.innerHTML = chips.map(c => `<button type="button" class="myp-chip" data-id="${text(c.id)}"`
            + ` aria-pressed="${c.pressed}" title="${text(c.title)}">`
            + `<span class="myp-chip-name">${text(c.name)}</span>${c.machine ? `<small>${text(c.machine)}</small>` : ''}</button>`).join('');
    }

    /* The chosen one pressed; the chips themselves stay, so a click is never lost to a rebuild. */
    function pressChips() {
        const now = chosenNow();
        document.querySelectorAll('#myPrinterChipList .myp-chip').forEach(b => {
            b.setAttribute('aria-pressed', String(!!now && b.dataset.id === now.id));
        });
    }

    function renderStar() {
        const box = $('myPrinterStar');
        if (!box) return;
        const s = logic.star(chosenNow(), machines, order);
        const create = '<button type="button" class="link myp-create" data-act="create">Not in the list? Create your own</button>';
        const full = entries.length >= LIMITS.printers;
        const fullNote = `My printers holds up to ${LIMITS.printers}. Remove one you no longer have first.`;
        let html = '';
        if (s.state === 'add') {
            html = `<button type="button" class="btn small myp-add" data-act="add"${full ? ' disabled' : ''}`
                + ` title="${text(full ? fullNote : 'Puts this printer at the top of the list, under My printers, where you can give it a name, its nozzle, spools and prices')}">`
                + `${adding ? 'Adding…' : '☆ Add to My printers'}</button>`;
        } else if (s.state === 'mine') {
            html = '<span class="myp-on"><span aria-hidden="true">★</span> One of My printers</span>'
                + `<button type="button" class="btn small" data-act="edit" data-id="${text(s.id)}"`
                + ` aria-label="Edit ${text(s.nickname)}">Edit…</button>`;
        } else if (s.state === 'owned') {
            html = `<span class="myp-on"><span aria-hidden="true">★</span> In My printers as `
                + `<button type="button" class="link myp-twin" data-act="use" data-id="${text(s.twin.id)}"`
                + ` title="Choose ${text(s.twin.nickname)}">${text(s.twin.nickname)}</button></span>`
                + `<button type="button" class="btn small" data-act="add"${full ? ' disabled' : ''}`
                + ` title="${text(full ? fullNote : 'You have two of these? The second one is numbered, such as "Creality K1 (2)"')}">${adding ? 'Adding…' : '☆ Add another'}</button>`;
        }
        box.innerHTML = s.state === 'none' ? create : html + create;
    }

    function renderPicker() {
        renderStar();
        pressChips();
    }

    /* ---------- adding the printer chosen ---------- */
    async function add() {
        const fn = bridge('save_my_printer');
        const machine = chosenNow();
        if (!fn || !machine || adding) return;
        const payload = logic.addPayload(machine, {
            unit: $('printerUnit') ? $('printerUnit').value : '',
            layer: $('printerLayer') ? $('printerLayer').value : '',
        });
        if (!payload) return;
        adding = true;
        renderStar();
        let res;
        try {
            res = await fn(payload);
        } catch (e) {
            res = { success: false, error: e && e.message };
        }
        adding = false;
        if (!res || !res.success) {
            renderStar();
            toast('myp-add', { kind: 'error', title: 'Not added to My printers',
                body: (res && res.error) || 'The printer could not be kept. Try again; if it keeps failing, restart Meshwright.', ms: 10000 });
            return;
        }
        const id = logic.machineId(res.printer.id);
        await reloadPrinters({ choose: id, keepReport: true });
        toast('myp-add', { kind: 'ok', title: `${res.printer.nickname} is in My printers`,
            body: 'It is at the top of the printer list now. Press Edit to give it your own name, spools and prices.', ms: 7000 });
        const edit = document.querySelector('#myPrinterStar [data-act="edit"]');
        if (edit) edit.focus({ preventScroll: true });
    }

    /* ======================================================================= the dialog */
    let form = null;              // the form being edited, as text
    let fromList = false;         // Back goes to the list (else it closes)
    let returnFocus = null;
    let saving = false;

    const isOpen = () => !!$('myPrinters') && !$('myPrinters').classList.contains('hidden');

    function show(view) {
        $('mypListView').classList.toggle('hidden', view !== 'list');
        $('mypForm').classList.toggle('hidden', view !== 'form');
    }

    function openDialog() {
        if (!isOpen()) {
            returnFocus = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
            $('myPrinters').classList.remove('hidden');
        }
    }

    function close() {
        if (!isOpen()) return;
        $('myPrinters').classList.add('hidden');
        form = null;
        const back = returnFocus && document.contains(returnFocus) && returnFocus.offsetParent !== null ? returnFocus : $('printerModel');
        if (back && back.focus) back.focus({ preventScroll: true });
        returnFocus = null;
    }

    /* The list of mine, opened from Print check. */
    function open() {
        openDialog();
        form = null;
        $('mypTitle').textContent = HEADING;
        show('list');
        renderList();
        fetchEntries();
        const first = $('mypItems').querySelector('button') || $('btnMypCreate');
        if (first) first.focus({ preventScroll: true });
    }

    function renderList() {
        const list = $('mypItems');
        if (!list) return;
        const now = chosenNow();
        const sym = symbol();
        $('mypEmpty').classList.toggle('hidden', entries.length > 0);
        list.classList.toggle('hidden', !entries.length);
        list.innerHTML = entries.map(e => {
            const id = logic.machineId(e.id);
            const using = !!now && now.id === id;
            const dots = (e.spools || []).slice(0, 8).map(s => `<i style="background:${text(logic.hex(s.hex) || '#FFFFFF')}"></i>`).join('');
            return `<li class="myp-item${using ? ' chosen' : ''}" data-id="${text(id)}">`
                + `<div class="myp-item-text"><strong>${text(e.nickname)}</strong>`
                + `<small>${text(logic.summary(e, sym))}</small>`
                + (dots ? `<span class="myp-dots" aria-hidden="true">${dots}</span>` : '') + '</div>'
                + '<div class="myp-item-acts">'
                + (using ? '<span class="myp-using">In use</span>'
                    : `<button type="button" class="btn small" data-act="use" aria-label="Choose ${text(e.nickname)} in Print check">Choose</button>`)
                + `<button type="button" class="btn small" data-act="edit" aria-label="Edit ${text(e.nickname)}">Edit</button>`
                + `<button type="button" class="btn small myp-remove" data-act="remove" aria-label="Remove ${text(e.nickname)} from My printers">Remove</button>`
                + '</div></li>';
        }).join('');
        $('btnMypCreate').disabled = entries.length >= LIMITS.printers;
        $('btnMypCreate').title = entries.length >= LIMITS.printers
            ? `My printers holds up to ${LIMITS.printers}. Remove one you no longer have first.` : '';
    }

    /* ---------- the form ---------- */
    async function edit(machineId, { back = false } = {}) {
        if (!entries.length || !entry(machineId)) await fetchEntries();
        const e = entry(machineId);
        if (!e) {
            toast('myp-edit', { kind: 'warn', title: 'That printer is no longer in My printers',
                body: 'It may have been removed. Choose another one, or add it again.' });
            return;
        }
        openDialog();
        fromList = back;
        form = logic.formFrom(e, machines.find(m => m.id === logic.machineId(e.id)));
        $('mypTitle').textContent = `Edit ${e.nickname}`;
        fillForm();
        show('form');
        $('mypName').focus({ preventScroll: true });
        $('mypName').select();
    }

    function create({ back = false } = {}) {
        if (entries.length >= LIMITS.printers) {
            toast('myp-full', { kind: 'warn', title: 'My printers is full',
                body: `It holds up to ${LIMITS.printers} printers. Remove one you no longer have first.` });
            return;
        }
        openDialog();
        fromList = back;
        form = logic.blankForm('fdm');
        $('mypTitle').textContent = 'Create your own printer';
        fillForm();
        show('form');
        $('mypName').focus({ preventScroll: true });
    }

    function fillForm() {
        const f = form;
        const own = !f.printer_id;
        const resin = f.technology === 'resin';
        $('mypBased').textContent = own
            ? 'For a printer that is not in the list. Its build size and nozzle (or pixel size) are in its specifications or manual.'
            : `A ${f.machine}. Its build size comes from the printer list; the rest is yours to set.`;
        $('mypName').value = f.nickname;
        $('mypName').placeholder = own ? 'For example: Workshop Ender' : f.machine;
        $('mypKind').classList.toggle('hidden', !own);
        $('mypBuild').classList.toggle('hidden', !own);
        $('mypTechFdm').checked = !resin;
        $('mypTechResin').checked = resin;
        $('mypWidth').value = f.width;
        $('mypDepth').value = f.depth;
        $('mypHeight').value = f.height;
        $('mypNozzle').value = f.nozzle;
        $('mypPixel').value = f.pixel;
        $('mypLayer').value = f.layer;
        $('mypPrice').value = f.price;
        $('btnMypSave').textContent = f.id ? 'Save' : 'Create printer';
        $('btnMypBack').textContent = fromList ? 'Back' : 'Cancel';
        error('');
        syncKind();
        renderSpools();
    }

    /* The boxes that depend on filament or resin. */
    function syncKind() {
        const own = !form.printer_id;
        const resin = form.technology === 'resin';
        $('mypNozzleField').classList.toggle('hidden', resin);
        // A catalogue resin printer's pixel is the catalogue's; one made here needs one typed.
        $('mypPixelField').classList.toggle('hidden', !resin || !own);
        $('mypSpoolsField').classList.toggle('hidden', resin);
        $('mypLayer').placeholder = `usual: ${shown(form.usualLayer || (resin ? 0.05 : 0.2))}`;
        const sym = symbol();
        $('mypPriceLabel').textContent = resin ? `Price of 1 litre of resin${sym ? ` (${sym})` : ''}`
            : `Price of a 1 kg spool${sym ? ` (${sym})` : ''}`;
        $('mypUnitHint').textContent = resin
            ? (own ? 'Pixel size sets the finest detail it can print. Layer height is optional.' : 'Layer height is optional: empty uses the usual one.')
            : 'The nozzle fitted now sets the finest detail it can print. Layer height is optional.';
    }

    function renderSpools() {
        const list = $('mypSpools');
        const spools = form.spools;
        list.innerHTML = spools.map((s, i) => {
            const n = i + 1;
            const hex = logic.hex(s.hex);
            return `<li class="myp-spool" data-i="${i}">`
                + `<input type="color" class="myp-swatch" data-f="pick" value="${text((hex || '#FFFFFF').toLowerCase())}" aria-label="Spool ${n} colour" title="Pick the colour">`
                + `<input type="text" class="mono myp-hex" data-f="hex" id="myp-spool-${i}-hex" value="${text(s.hex)}" maxlength="7" spellcheck="false" aria-label="Spool ${n} colour as a hex code"${hex ? '' : ' aria-invalid="true"'}>`
                + `<input type="text" class="myp-mat" data-f="material" id="myp-spool-${i}-material" value="${text(s.material)}" maxlength="${LIMITS.material}" list="mypMaterials" placeholder="Material" aria-label="Spool ${n} material">`
                + `<input type="text" class="myp-sprice" data-f="price" id="myp-spool-${i}-price" value="${text(s.price)}" inputmode="decimal" placeholder="Price" aria-label="Spool ${n} price of a 1 kg spool">`
                + `<button type="button" class="myp-x" data-f="remove" aria-label="Remove spool ${n}" title="Remove this spool">×</button>`
                + '</li>';
        }).join('');
        $('mypSpoolsNone').classList.toggle('hidden', spools.length > 0);
        $('btnMypSpoolAdd').disabled = spools.length >= LIMITS.spools;
    }

    /* What was typed, into `form`; the boxes are never rebuilt while typing. */
    function readForm() {
        if (!form) return;
        form.nickname = $('mypName').value;
        form.width = $('mypWidth').value;
        form.depth = $('mypDepth').value;
        form.height = $('mypHeight').value;
        form.nozzle = $('mypNozzle').value;
        form.pixel = $('mypPixel').value;
        form.layer = $('mypLayer').value;
        form.price = $('mypPrice').value;
    }

    const FIELD_BOX = { nickname: 'mypName', width: 'mypWidth', depth: 'mypDepth', height: 'mypHeight',
        nozzle: 'mypNozzle', pixel: 'mypPixel', layer: 'mypLayer', price: 'mypPrice', spools: 'btnMypSpoolAdd' };

    function error(message, field) {
        const line = $('mypError');
        line.textContent = message || '';
        line.classList.toggle('hidden', !message);
        document.querySelectorAll('#mypForm [aria-invalid="true"]').forEach(el => {
            if (!el.classList.contains('myp-hex') || logic.hex(el.value)) el.removeAttribute('aria-invalid');
        });
        if (!field) return;
        const box = $(FIELD_BOX[field] || `myp-${field}`);
        if (box) {
            if (box.tagName === 'INPUT') box.setAttribute('aria-invalid', 'true');
            box.focus({ preventScroll: false });
        }
    }

    async function save() {
        if (!form || saving) return;
        readForm();
        const checked = logic.validate(form);
        if (!checked.ok) { error(checked.error, checked.field); return; }
        const fn = bridge('save_my_printer');
        if (!fn) { error('Meshwright is still starting. Wait a moment and press Save again.'); return; }
        const isNew = !form.id;
        saving = true;
        $('btnMypSave').disabled = true;
        let res;
        try {
            res = await fn(checked.payload);
        } catch (e) {
            res = { success: false, error: e && e.message };
        }
        saving = false;
        $('btnMypSave').disabled = false;
        if (!res || !res.success) {
            error((res && res.error) || 'The printer could not be kept. Try again; if it keeps failing, restart Meshwright.');
            return;
        }
        if (Array.isArray(res.printers)) entries = res.printers;
        const id = logic.machineId(res.printer.id);
        const now = chosenNow();
        // A new printer is chosen at once; an edited one stays chosen if it was.
        await reloadPrinters(isNew ? { choose: id } : {});
        const renamed = res.printer.nickname !== checked.payload.nickname && checked.payload.nickname;
        toast('myp-save', { kind: 'ok',
            title: isNew ? `${res.printer.nickname} is in My printers` : `${res.printer.nickname} saved`,
            body: (isNew ? 'It is at the top of the printer list, and chosen in Print check.'
                : (now && now.id === id ? 'Print check uses it as changed.' : ''))
                + (renamed ? ` You already have one called ${checked.payload.nickname}, so this one is numbered.` : ''),
            ms: 6000 });
        if (isNew || !fromList) { close(); return; }
        form = null;
        $('mypTitle').textContent = HEADING;
        show('list');
        renderList();
        const item = $('mypItems').querySelector(`li[data-id="${CSS.escape(id)}"] [data-act="edit"]`);
        if (item) item.focus({ preventScroll: true });
    }

    function back() {
        if (!fromList) { close(); return; }
        form = null;
        $('mypTitle').textContent = HEADING;
        show('list');
        renderList();
        const first = $('mypItems').querySelector('button') || $('btnMypCreate');
        if (first) first.focus({ preventScroll: true });
    }

    /* ---------- removing ---------- */
    function askRemove(machineId) {
        const e = entry(machineId);
        if (!e) return;
        const ask = app().confirm;
        const go = () => remove(machineId, e.nickname);
        if (ask) ask(logic.removeQuestion(e.nickname), `<p>${text(logic.removeDetail(!e.printer_id))}</p>`, 'Remove', go);
        else if (window.confirm(logic.removeQuestion(e.nickname))) go();
    }

    async function remove(machineId, nickname) {
        const fn = bridge('remove_my_printer');
        if (!fn) return;
        const items = [...$('mypItems').querySelectorAll('li')];
        const at = items.findIndex(li => li.dataset.id === machineId);
        let res;
        try {
            res = await fn(logic.entryId(machineId));
        } catch (e) {
            res = { success: false, error: e && e.message };
        }
        if (!res || !res.success) {
            toast('myp-remove', { kind: 'error', title: `${nickname} was not removed`,
                body: (res && res.error) || 'Try again; if it keeps failing, restart Meshwright.', ms: 10000 });
            return;
        }
        if (Array.isArray(res.printers)) entries = res.printers;
        renderList();
        await reloadPrinters({});
        toast('myp-remove', { kind: 'ok', title: `${nickname} removed from My printers`,
            body: 'The printer itself is still in the printer list.', ms: 5000 });
        // Focus to the printer that took its place, else Create.
        if (isOpen()) {
            const left = [...$('mypItems').querySelectorAll('li')];
            const next = left[Math.min(Math.max(at, 0), left.length - 1)];
            const target = next ? next.querySelector('[data-act="edit"]') : $('btnMypCreate');
            if (target) target.focus({ preventScroll: true });
        }
    }

    function choose(machineId) {
        const p = printer();
        if (p && p.choose) p.choose(machineId);
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        if (!$('myPrinters')) return;

        // Print check's list arrived or changed: the chips, the star, and what is kept.
        document.addEventListener('meshwright:printer-list', e => {
            const d = (e && e.detail) || {};
            machines = Array.isArray(d.machines) ? d.machines : [];
            order = Array.isArray(d.mine) ? d.mine : [];
            renderChips();
            renderStar();
            fetchEntries();
        });
        document.addEventListener('meshwright:printer', () => {
            renderPicker();
            if (isOpen() && !form) renderList();
        });

        $('myPrinterChipList').addEventListener('click', e => {
            const chip = e.target.closest('.myp-chip');
            if (chip) choose(chip.dataset.id);
        });
        $('btnMyPrintersManage').addEventListener('click', open);
        $('myPrinterStar').addEventListener('click', e => {
            const b = e.target.closest('button');
            if (!b || b.disabled) return;
            const act = b.dataset.act;
            if (act === 'add') add();
            else if (act === 'edit') edit(b.dataset.id);
            else if (act === 'use') {
                choose(b.dataset.id);
                // The star is drawn again for the printer now chosen: focus its Edit.
                const ed = $('myPrinterStar').querySelector('[data-act="edit"]');
                if (ed) ed.focus({ preventScroll: true });
            } else if (act === 'create') create();
        });

        // The list.
        $('mypItems').addEventListener('click', e => {
            const b = e.target.closest('button[data-act]');
            const li = e.target.closest('li[data-id]');
            if (!b || !li) return;
            const id = li.dataset.id;
            if (b.dataset.act === 'use') {
                choose(id);
                renderList();
                // Choose has become "In use": focus moves to the same printer's Edit.
                const ed = $('mypItems').querySelector(`li[data-id="${CSS.escape(id)}"] [data-act="edit"]`);
                if (ed) ed.focus({ preventScroll: true });
            } else if (b.dataset.act === 'edit') edit(id, { back: true });
            else if (b.dataset.act === 'remove') askRemove(id);
        });
        $('btnMypCreate').addEventListener('click', () => create({ back: true }));
        $('btnMypDone').addEventListener('click', close);
        $('btnMypClose').addEventListener('click', close);
        $('myPrinters').addEventListener('click', e => { if (e.target === $('myPrinters')) close(); });

        // The form.
        $('mypForm').addEventListener('submit', e => { e.preventDefault(); save(); });
        $('btnMypBack').addEventListener('click', back);
        ['mypTechFdm', 'mypTechResin'].forEach(id => $(id).addEventListener('change', () => {
            if (!form) return;
            readForm();
            form.technology = $('mypTechResin').checked ? 'resin' : 'fdm';
            form.usualLayer = form.technology === 'resin' ? 0.05 : 0.2;
            if (form.technology === 'fdm' && !String(form.nozzle).trim()) { form.nozzle = '0.4'; $('mypNozzle').value = '0.4'; }
            syncKind();
            error('');
        }));
        $('btnMypSpoolAdd').addEventListener('click', () => {
            if (!form || form.spools.length >= LIMITS.spools) return;
            readForm();
            form.spools.push(logic.newSpool(form.spools));
            renderSpools();
            const added = $('mypSpools').lastElementChild;
            if (added) added.querySelector('.myp-hex').focus({ preventScroll: false });
        });
        $('mypSpools').addEventListener('input', e => {
            const li = e.target.closest('li[data-i]');
            if (!li || !form) return;
            const s = form.spools[Number(li.dataset.i)];
            if (!s) return;
            const f = e.target.dataset.f;
            if (f === 'pick') {
                s.hex = e.target.value.toUpperCase();
                const hexBox = li.querySelector('.myp-hex');
                hexBox.value = s.hex;
                hexBox.removeAttribute('aria-invalid');
            } else if (f === 'hex') {
                s.hex = e.target.value;
                const hex = logic.hex(s.hex);
                if (hex) { li.querySelector('.myp-swatch').value = hex.toLowerCase(); e.target.removeAttribute('aria-invalid'); }
            } else if (f === 'material') s.material = e.target.value;
            else if (f === 'price') s.price = e.target.value;
        });
        // A hex typed loosely ("f80") is written out in full when the box is left.
        $('mypSpools').addEventListener('change', e => {
            if (e.target.dataset.f !== 'hex' || !form) return;
            const li = e.target.closest('li[data-i]');
            const s = li && form.spools[Number(li.dataset.i)];
            const hex = logic.hex(e.target.value);
            if (s && hex) { s.hex = hex; e.target.value = hex; }
            else e.target.setAttribute('aria-invalid', 'true');
        });
        $('mypSpools').addEventListener('click', e => {
            const b = e.target.closest('[data-f="remove"]');
            if (!b || !form) return;
            const i = Number(b.closest('li[data-i]').dataset.i);
            readForm();
            form.spools.splice(i, 1);
            renderSpools();
            const rows = $('mypSpools').querySelectorAll('li');
            const next = rows[Math.min(i, rows.length - 1)];
            (next ? next.querySelector('[data-f="remove"]') : $('btnMypSpoolAdd')).focus({ preventScroll: true });
        });

        // Keys: Esc goes back (or closes); nothing typed here reaches the viewport's
        // shortcuts (Delete would offer to close the model, F would frame it). The small
        // question on top (#modal) keeps its own Esc.
        document.addEventListener('keydown', e => {
            if (!isOpen()) return;
            const question = $('modal') && !$('modal').classList.contains('hidden');
            if (question) return;
            if (e.key === 'Escape') {
                e.preventDefault();
                e.stopPropagation();
                if (form) back(); else close();
                return;
            }
            if (!$('myPrinters').contains(e.target)) {
                // Focus fell outside (the page behind): bring it back, and keep the key from the page.
                e.stopPropagation();
                if (e.key === 'Tab') { e.preventDefault(); const first = $('myPrinters').querySelector('button:not([disabled]), input:not([disabled])'); if (first) first.focus(); }
            }
        }, true);
        $('myPrinters').addEventListener('keydown', e => {
            e.stopPropagation();
            // Tab stays inside the dialog.
            if (e.key !== 'Tab') return;
            const all = [...$('myPrinters').querySelectorAll('button, input, select, a[href]')]
                .filter(el => !el.disabled && el.offsetParent !== null && el.tabIndex >= 0);
            if (!all.length) return;
            const first = all[0], last = all[all.length - 1];
            if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
            else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        });

        const materials = $('mypMaterials');
        if (materials) materials.innerHTML = MATERIALS.map(m => `<option value="${text(m)}"></option>`).join('');
        renderStar();
    });

    window.meshwrightMyPrinters = {
        logic,
        open,
        edit: machineId => edit(machineId),
        create: () => create(),
        add,
        // One of mine as list_my_printers has it, by machine id ('my|…'), or null.
        entry,
        // The price kept for the printer chosen (meshwrightPrinter.current()): what Cost and
        // time uses when its own price box is empty.
        priceFor: current => (current && logic.isMine(current.id) ? logic.priceFor(entry(current.id)) : null),
    };
})();
