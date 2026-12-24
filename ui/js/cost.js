/*
 * Cost and time, in Before you print: how much filament or resin the model takes,
 * what that costs, and roughly how long it prints, on the printer chosen in Print check.
 *
 * Meshwright does not slice, so these are estimates from the model's volume and
 * surface (engine/cost.py), and every number carries how far off it may be, beside
 * it. Typing in what a slicer said for one model ("Match my slicer") calibrates the
 * printer, and later estimates come much closer.
 *
 * The estimate is quick and changes nothing, so the card asks for it by itself while
 * it is open: when it opens, when the model, its tab or the printer changes, and a
 * moment after an input is typed. An answer about anything that has since changed is
 * dropped.
 *
 * The wording and number formatting live in `logic` (tests/test_cost_logic.cjs).
 * Exposes window.meshwrightCost = { logic, refresh }.
 */
(function () {
    'use strict';

    const MATERIALS = ['PLA', 'PETG', 'ABS', 'ASA', 'TPU', 'PC', 'PA'];
    const DEFAULT_INFILL = 15;
    // Grams of resin in a millilitre, as the engine counts them (engine/cost.py RESIN_DENSITY).
    const RESIN_DENSITY = 1.10;
    const UNIT_WORDS = { mm: 'millimetres', cm: 'centimetres', in: 'inches' };
    // Symbols written after the amount, as people who use them write it: 120 ₽.
    const AFTER = new Set(['₽', '₴', '₸', 'zł', 'kr', 'Kč', 'Ft', 'lei', 'R$']);
    const EURO_LANGS = new Set(['de', 'fr', 'es', 'it', 'nl']);

    const L = () => window.meshwrightI18n;
    const t = (key, params) => L().t(key, params);
    // Thousands grouped and `digits` decimals, as the language writes them: 1,250.5 or 1 250,5.
    const group = (n, digits = 0) => L().number(Number(n), digits);
    // A number as String() writes it, with the language's decimal mark (0.4, or 0,4 in Russian).
    const dec = n => { const s = String(n); return L().language() === 'en' ? s : s.replace('.', L().number(0.5, 1).replace(/[05]/g, '')); };
    const finite = v => (v === '' || v == null ? NaN : Number(v));

    const logic = {
        MATERIALS, DEFAULT_INFILL, RESIN_DENSITY,

        /* The currency symbol to start with, from the browser's language. */
        currencyFor(language) {
            const tag = String(language || '').trim().toLowerCase().replace('_', '-');
            const base = tag.split('-')[0];
            if (base === 'ru') return '₽';
            if (tag === 'en-gb') return '£';
            if (EURO_LANGS.has(base)) return '€';
            return '$';
        },

        /* What is kept of a typed symbol: trimmed, at most four characters. */
        cleanSymbol(value) {
            return String(value == null ? '' : value).trim().slice(0, 4);
        },

        /* Infill as a whole percentage 0..100; `fallback` for anything else. */
        clampInfill(value, fallback = DEFAULT_INFILL) {
            const n = Math.round(finite(value));
            if (!Number.isFinite(n) || n < 0) return fallback;
            return Math.min(100, n);
        },

        /* A price as a number, 0 when empty or nonsense (no money shown then). */
        price(value) {
            const n = finite(String(value == null ? '' : value).replace(',', '.'));
            return Number.isFinite(n) && n > 0 ? Math.min(100000, n) : 0;
        },

        /* The material to ask about: one of the list, PLA otherwise. */
        material(value) {
            const m = String(value || '').toUpperCase();
            return MATERIALS.includes(m) ? m : 'PLA';
        },

        /* "3.6 g", "36 g", "1.42 kg". */
        grams(value) {
            const g = Number(value);
            if (!Number.isFinite(g)) return '?';
            if (g >= 1000) return t('cost.unit.kg', { value: group(g / 1000, 2) });
            if (g < 10) return t('cost.unit.g', { value: group(g, 1) });
            return t('cost.unit.g', { value: group(g) });
        },

        /* "0.45 m", "12.1 m", "212 m". */
        metres(value) {
            const m = Number(value);
            if (!Number.isFinite(m)) return '?';
            return t('cost.unit.m', { value: group(m, m < 10 ? 2 : m < 100 ? 1 : 0) });
        },

        /* "4.2 ml", "38 ml", "1,250 ml". */
        ml(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            return t('cost.unit.ml', { value: group(v, v < 10 ? 1 : 0) });
        },

        /* Money with its symbol, where people who use it put it: "£0.90", "45.50 ₽",
           "1,240 ₽". Two decimals under 100, whole numbers above. '' with no amount. */
        money(amount, symbol) {
            if (amount == null || amount === '') return '';
            const a = Number(amount);
            if (!Number.isFinite(a)) return '';
            const n = group(a, a < 100 ? 2 : 0);
            const s = logic.cleanSymbol(symbol);
            if (!s) return n;
            return AFTER.has(s) ? `${n} ${s}` : `${s}${n}`;
        },

        /* Seconds as the engine words them (engine/cost.py _duration): "7 min",
           "1 h 05 min", "2 d 3 h". */
        duration(seconds) {
            const minutesAll = Math.round((Number(seconds) || 0) / 60);
            const [min, h, d] = [t('unit.min'), t('unit.h'), t('unit.d')];
            if (minutesAll < 60) return `${Math.max(1, minutesAll)} ${min}`;
            let hours = Math.floor(minutesAll / 60);
            const minutes = minutesAll % 60;
            if (hours >= 24) {
                const days = Math.floor(hours / 24);
                hours %= 24;
                return `${days} ${d} ${hours} ${h}`;
            }
            return `${hours} ${h} ${String(minutes).padStart(2, '0')} ${min}`;
        },

        /* How far off a number may be, in words: "could be 25 % more or less". */
        band(fraction) {
            const p = Math.round((Number(fraction) || 0) * 100);
            return p > 0 ? t('cost.band', { pct: p }) : '';
        },

        /* The numbers to show for one estimate from the engine, in words.
           `ctx`: {symbol} (currency), {unit} (Export file's "Model made in").
           Returns {figures: [{key, label, value, detail, band}], changes, about,
           notes: [], calibrated, calibration, noPrice, priceHint}. */
        describe(estimate, ctx = {}) {
            const e = estimate || {};
            const resin = e.technology === 'resin';
            const band = e.band || {};
            const materialBand = logic.band(band.material);
            const timeBand = logic.band(band.time);
            const figures = [];
            const symbol = ctx.symbol;
            const changes = Math.max(0, Math.round(Number(e.changes) || 0));
            const purge = Number(e.purge_g) || 0;

            if (resin) {
                const share = Math.round((Number(e.supports_share) || 0) * 100);
                figures.push({
                    key: 'material', label: t('cost.label.resin'), value: logic.ml(e.ml),
                    detail: share ? t('cost.resin.about_supports', { grams: logic.grams(e.grams), pct: share })
                        : t('cost.resin.about', { grams: logic.grams(e.grams) }),
                    band: materialBand,
                });
            } else {
                const total = e.total_g != null ? e.total_g : e.grams;
                const material = e.fur?.areas.some(a => a.material !== e.material) ? t('cost.mixed') : e.material || t('cost.filament_word');
                figures.push({
                    key: 'material', label: t('cost.label.filament'), value: logic.grams(total),
                    detail: changes && purge > 0
                        ? t('cost.filament.purged', { grams: logic.grams(e.grams), metres: logic.metres(e.metres), material,
                            purge: logic.grams(purge) })
                        : t('cost.filament.length', { metres: logic.metres(e.metres), material }),
                    band: materialBand,
                });
            }

            const noPrice = e.cost == null;
            if (!noPrice) {
                const per = resin ? e.price_per_litre : e.price_per_kg;
                figures.push({
                    key: 'cost', label: t('cost.label.cost'), value: logic.money(e.cost, symbol),
                    detail: e.fur?.areas.some(a => a.price_per_kg !== per) ? t('cost.fur_prices')
                        : per ? t(resin ? 'cost.at_litre' : 'cost.at_kg', { money: logic.money(per, symbol) }) : '',
                    band: materialBand,
                });
            }

            const layer = Number(e.layer_mm);
            const layerWords = [];
            if (e.layers) layerWords.push(t('cost.layers', { count: Number(e.layers), n: group(e.layers) }));
            if (Number.isFinite(layer) && layer > 0) {
                const first = e.fur?.first_layer_mm;
                layerWords.push(first && first !== layer ? t('cost.layer.first', { first: dec(first), layer: dec(layer) })
                    : t('cost.layer.each', { layer: dec(layer) }));
            }
            let pace = '';
            if (!resin && !e.calibrated) {
                pace = e.speed === 'classic' ? t('cost.pace.classic') : t('cost.pace.fast');
            }
            figures.push({
                key: 'time', label: t('cost.label.time'), value: t('cost.about', { value: e.duration || logic.duration(e.seconds) }),
                detail: [layerWords.join(', '), pace].filter(Boolean).join('; '),
                band: timeBand,
            });

            let changesLine = '';
            if (!resin && changes > 0) {
                const swaps = Number(e.swap_seconds) || 0;
                changesLine = t(e.change_kind === 'toolchanger' ? 'cost.changes.tools' : 'cost.changes.swaps',
                    { count: changes, n: group(changes), purge: logic.grams(purge), time: logic.duration(swaps) });
            }

            const parts = [];
            if (e.height_mm != null) parts.push(t('cost.tall', { mm: group(e.height_mm, Number(e.height_mm) < 10 ? 1 : 0) }));
            const unit = !e.fur && ctx.unit && ctx.unit !== 'mm' && UNIT_WORDS[ctx.unit]
                ? ` ${t(`cost.sized.${ctx.unit}`)}` : '';
            const size = parts.length ? ` (${parts.join(', ')})` : '';
            const about = (e.printer ? t('cost.counted.for', { printer: e.printer, size }) : t('cost.counted', { size })) + unit;

            const calibration = e.calibrated
                ? t('cost.calibrated_line', { printer: e.printer || t('compare.printer_word') })
                : t('cost.rough');

            const notes = (Array.isArray(e.notes) ? e.notes : []).map(String).filter(Boolean);
            for (const row of e.fur?.load?.rows || []) {
                notes.push(t('cost.fur_row', { label: row.label, name: row.name, hex: row.hex, filament: row.filament }));
            }
            return {
                figures, changes: changesLine, about,
                notes,
                calibrated: !!e.calibrated, calibration, noPrice,
                priceHint: noPrice
                    ? (resin ? t('cost.no_price.litre') : t('cost.no_price.kg'))
                    : '',
            };
        },

        /* What "Match my slicer" sends: {grams, minutes} for calibrate_cost, or {error}.
           For resin the box takes millilitres, as resin slicers show them; they are sent
           as grams the way the engine counts them, so the comparison is like for like. */
        calibrationInput({ amount = '', hours = '', minutes = '', resin = false } = {}) {
            const read = v => {
                const s = String(v == null ? '' : v).trim().replace(',', '.');
                if (!s) return 0;
                const n = Number(s);
                return Number.isFinite(n) && n >= 0 ? n : NaN;
            };
            const a = read(amount), h = read(hours), m = read(minutes);
            if (Number.isNaN(a) || Number.isNaN(h) || Number.isNaN(m)) {
                return { error: t('cost.cal.plain') };
            }
            const total = h * 60 + m;
            if (!a && !total) {
                return { error: resin ? t('cost.cal.empty_resin') : t('cost.cal.empty') };
            }
            const grams = resin ? a * RESIN_DENSITY : a;
            return { grams: Math.round(grams * 100) / 100, minutes: Math.round(total * 100) / 100 };
        },
    };

    /* ================================================================ the card */
    if (typeof document === 'undefined') {
        window.meshwrightCost = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const FL = () => (window.meshwrightFilaments && window.meshwrightFilaments.logic) || null;
    const REMEMBER = 'meshwright.cost';
    const WAIT_MS = 350;
    const MISSING = () => t('cost.missing');

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    /* ---------- what is remembered ---------- */
    let prefs = { material: 'PLA', infill: DEFAULT_INFILL, perKg: '', perLitre: '', symbol: '', purge: {} };

    function loadPrefs() {
        try {
            const saved = JSON.parse(localStorage.getItem(REMEMBER) || '{}');
            if (saved && typeof saved === 'object') prefs = { ...prefs, ...saved };
        } catch { /* no memory, no matter */ }
        if (!prefs.purge || typeof prefs.purge !== 'object') prefs.purge = {};
        if (!prefs.symbol) prefs.symbol = logic.currencyFor(navigator.language);
        prefs.material = logic.material(prefs.material);
        prefs.infill = logic.clampInfill(prefs.infill);
    }

    function savePrefs() {
        try { localStorage.setItem(REMEMBER, JSON.stringify(prefs)); } catch { /* a preference, not a requirement */ }
    }

    /* ---------- what the estimate is about ---------- */
    const printerNow = () => (window.meshwrightPrinter && window.meshwrightPrinter.current
        ? window.meshwrightPrinter.current() : null);
    // The price kept for this printer in My printers ({value, nickname, id} or null): the
    // engine uses it when the price box here is left empty, so the box says so.
    const keptPrice = printer => (window.meshwrightMyPrinters && window.meshwrightMyPrinters.priceFor
        ? window.meshwrightMyPrinters.priceFor(printer) : null);
    const painted = () => !!(window.meshwrightColour?.painted?.() || window.meshwrightFur?.applied?.());
    const hasModel = () => !!app().hasModel;

    /* The model on screen and its state: another tab or another state is another model. */
    function modelKey() {
        const tabs = window.meshwrightTabs;
        const tab = tabs && tabs.active ? tabs.active : '';
        const badge = $('stateBadge') ? $('stateBadge').textContent : '';
        return `${tab}#${badge}`;
    }

    function nozzle(printer) {
        if (!printer || printer.technology === 'resin') return 0;
        const v = parseFloat($('printerUnit') ? $('printerUnit').value : '');
        return Number.isFinite(v) && v > 0 && v <= 5 ? v : 0;
    }

    function unit() { return $('selUnit') ? $('selUnit').value : 'mm'; }

    let changeKind = 'single_nozzle';     // the last estimate's, for the purge box

    function purgeArg(printer) {
        if (!printer || printer.technology === 'resin' || !painted()) return -1;
        const kept = prefs.purge[changeKind];
        return Number.isFinite(Number(kept)) && kept !== '' && kept != null ? Number(kept) : -1;
    }

    /* Everything the engine is asked, in its order. */
    function args(printer) {
        const resin = printer.technology === 'resin';
        return [
            printer.id || '', logic.material(prefs.material), logic.clampInfill(prefs.infill),
            resin ? 0 : logic.price(prefs.perKg), resin ? logic.price(prefs.perLitre) : 0,
            resin ? 0 : (Number(printer.holds) || 0), Number(printer.layer_mm) || 0, nozzle(printer),
            unit(), purgeArg(printer),
        ];
    }

    /* ---------- the inputs ---------- */
    function renderInputs() {
        const printer = printerNow();
        const resin = !!printer && printer.technology === 'resin';
        $('costPrinterName').textContent = printer
            ? (FL() ? FL().printerLine(printer) : printer.name) : t('printer.none_yet');
        $('btnCostPrinter').textContent = printer ? t('common.change_printer') : t('printer.choose_printer');
        $('costMaterialRow').classList.toggle('hidden', resin);
        $('costInfillField').classList.toggle('hidden', resin);
        $('costPriceLabel').textContent = resin ? t('cost.price.litre') : t('cost.price.kg');
        const priceBox = $('costPrice');
        const wanted = resin ? prefs.perLitre : prefs.perKg;
        if (document.activeElement !== priceBox) priceBox.value = wanted == null ? '' : wanted;
        const kept = keptPrice(printer);
        priceBox.placeholder = kept ? logic.money(kept.value, prefs.symbol) || String(kept.value) : t('cost.optional');
        $('costPriceHint').textContent = kept
            ? t(resin ? 'cost.price_hint.kept_litre' : 'cost.price_hint.kept_kg', { money: logic.money(kept.value, prefs.symbol), name: kept.nickname })
            : (resin ? t('cost.price_hint.litre') : t('cost.price_hint.kg'));
        if ($('btnCostMyPrice')) {
            $('btnCostMyPrice').classList.toggle('hidden', !kept);
            $('btnCostMyPrice').dataset.id = kept ? kept.id : '';
        }
        if (document.activeElement !== $('costCurrency')) $('costCurrency').value = prefs.symbol;
        $('costMaterial').value = prefs.material;
        if (document.activeElement !== $('costInfill')) $('costInfill').value = prefs.infill;
        const showPurge = !!printer && !resin && painted() && hasModel();
        $('costPurgeField').classList.toggle('hidden', !showPurge);
        // Calibration: the box is in ml for resin.
        $('costCalAmountLabel').textContent = resin ? t('cost.cal.label_resin') : t('cost.cal.label');
        $('costCalAmountHint').textContent = resin ? t('cost.cal.hint_resin') : t('cost.cal.hint');
    }

    function renderPurge(estimate) {
        const box = $('costPurge');
        if (!estimate || estimate.technology !== 'fdm' || document.activeElement === box) return;
        const kept = prefs.purge[estimate.change_kind || changeKind];
        box.value = kept != null && kept !== '' ? kept : (estimate.purge_g_each != null ? estimate.purge_g_each : '');
        $('btnCostPurgeReset').classList.toggle('hidden', kept == null || kept === '');
    }

    /* ---------- showing it ---------- */
    let shownKey = '';      // what the figures on screen answer
    let askedKey = '';      // what was last asked (shown, failed or waiting)
    let seq = 0;
    let timer = null;
    let shown = null;       // the last estimate on screen
    let noteModel = '';     // the model the Match my slicer note is about

    function state(message) {
        const line = $('costState');
        line.textContent = message || '';
        line.classList.toggle('hidden', !message);
    }

    // The engine's refusals that Repair puts right, by code: their words are in the
    // window's language, so "Repair" is not searched for in them.
    const REPAIR_FIRST = new Set(['engine.cost.not_closed', 'engine.cost.no_volume']);

    function showError(message, code) {
        const box = $('costError');
        if (!message) { box.innerHTML = ''; return; }
        const repair = REPAIR_FIRST.has(String(code || '')) && $('btnRepair');
        box.innerHTML = `<div class="print-doubt">${text(message)}</div>`
            + (repair ? `<button type="button" class="btn small cost-to-repair" id="btnCostRepair">${text(t('compare.to_repair'))}</button>` : '');
    }

    function clearResult() {
        shown = null;
        shownKey = '';
        $('costResult').innerHTML = '';
        $('costResult').classList.add('hidden');
        $('costResult').classList.remove('pending');
        renderCalibration(null);
    }

    function show(estimate, key) {
        shown = estimate;
        shownKey = key;
        if (estimate.change_kind) changeKind = estimate.change_kind;
        const d = logic.describe(estimate, { symbol: prefs.symbol, unit: unit() });
        const parts = [];
        parts.push('<div class="cost-figures">');
        for (const f of d.figures) {
            parts.push(`<div class="cost-fig cost-fig-${f.key}">`
                + `<span class="cost-label">${text(f.label)}</span>`
                + `<span class="cost-big" id="costFig_${f.key}">${text(f.value)}</span>`
                + (f.detail ? `<span class="cost-detail">${text(f.detail)}</span>` : '')
                + (f.band ? `<span class="cost-band">${text(f.band)}</span>` : '')
                + '</div>');
        }
        parts.push('</div>');
        if (d.noPrice) parts.push(`<p class="hint cost-price-missing">${text(d.priceHint)}</p>`);
        if (d.changes) parts.push(`<p class="cost-changes" id="costChanges">${text(d.changes)}</p>`);
        if (d.notes.length) {
            parts.push(`<ul class="cost-notes">${d.notes.map(n => `<li>${text(n)}</li>`).join('')}</ul>`);
        }
        parts.push(`<p class="hint cost-about">${text(d.about)}</p>`);
        parts.push(`<p class="cost-cal-line ${d.calibrated ? 'good' : ''}" id="costCalLine">${text(d.calibration)}`
            + (d.calibrated ? '' : ` <button type="button" class="link" id="btnCostCalOpen">${text(t('cost.match'))}</button>`)
            + '</p>');
        const box = $('costResult');
        box.innerHTML = parts.join('');
        box.classList.remove('hidden', 'pending');
        renderPurge(estimate);
        renderCalibration(estimate);
    }

    /* The calibration fold says whether this printer is matched, and offers to forget it. */
    function renderCalibration(estimate) {
        const on = !!(estimate && estimate.calibrated);
        const printer = printerNow();
        $('costCalState').textContent = on
            ? t('cost.calibrated_for', { printer: estimate.printer || (printer ? printer.name : t('compare.printer_word')) }) : '';
        $('costCalState').classList.toggle('hidden', !on);
        $('btnCostForget').classList.toggle('hidden', !on);
        $('btnCostCalibrate').disabled = calBusy || !estimate;
        $('btnCostCalibrate').title = estimate ? '' : t('cost.cal.first');
    }

    /* ---------- asking ---------- */
    /* Ask again if anything the estimate depends on changed. `now`: no wait (the card
       just opened, or the model changed); otherwise a moment after the last keypress. */
    function schedule(now) {
        renderInputs();
        // What Match my slicer said was about the model it was said under.
        const which = hasModel() ? modelKey() : '';
        if (which !== noteModel) { noteModel = which; calNote(''); }
        if (!$('costFold').open) return;              // opening the card asks then
        const fn = bridge('estimate_cost');
        const printer = printerNow();
        if (!hasModel()) {
            clearTimeout(timer); seq++; askedKey = '';
            clearResult(); showError('');
            state(t('cost.state.no_model'));
            return;
        }
        if (!fn) {
            clearTimeout(timer); seq++; askedKey = '';
            clearResult(); showError(api() ? MISSING() : '');
            state('');
            return;
        }
        if (!printer) {
            clearTimeout(timer); seq++; askedKey = '';
            clearResult(); showError('');
            state(t('cost.state.no_printer'));
            return;
        }
        const model = modelKey();
        const a = args(printer);
        // The price kept in My printers is part of the question: the engine uses it when the box is empty.
        const kept = keptPrice(printer);
        const key = JSON.stringify([model, a, painted(), kept ? kept.value : null]);
        if (key === askedKey) return;
        askedKey = key;
        state('');
        // Another model: what is on screen is about something else.
        if (shown && JSON.parse(shownKey || '[]')[0] !== model) clearResult();
        if (shown) $('costResult').classList.add('pending');
        else state(t('cost.state.estimating'));
        clearTimeout(timer);
        const mine = ++seq;
        timer = setTimeout(() => ask(fn, mine, key, model, a), now ? 0 : WAIT_MS);
    }

    async function ask(fn, mine, key, model, a) {
        let res;
        try {
            res = await fn(...a);
        } catch (e) {
            res = { success: false, error: t('cost.failed_why', { why: e && e.message ? e.message : e }) };
        }
        if (mine !== seq || model !== modelKey()) return;      // something changed since: a newer ask follows
        if (!res || res.stale) { askedKey = ''; return; }      // its tab was left; showing the tab asks again
        state('');
        if (!res.success) {
            clearResult();
            showError(res.error || t('cost.failed'), res.error_code);
            return;
        }
        showError('');
        const kind = changeKind;
        show(res.estimate || {}, key);
        // A printer of the other kind (tool changer or single nozzle): its own purge
        // amount, so ask once more with that.
        if (kind !== changeKind && printerNow() && purgeArg(printerNow()) !== a[9]) refresh();
    }

    function refresh() {
        askedKey = '';
        schedule(true);
    }

    /* ---------- Match my slicer ---------- */
    let calBusy = false;

    function calNote(message, ok) {
        const line = $('costCalNote');
        line.textContent = message || '';
        line.classList.toggle('hidden', !message);
        line.classList.toggle('good', !!ok);
    }

    async function calibrate() {
        const fn = bridge('calibrate_cost');
        const printer = printerNow();
        if (!fn) { calNote(MISSING()); return; }
        if (!printer || !hasModel() || calBusy) return;
        const resin = printer.technology === 'resin';
        const input = logic.calibrationInput({
            amount: $('costCalAmount').value, hours: $('costCalHours').value,
            minutes: $('costCalMinutes').value, resin,
        });
        if (input.error) { calNote(input.error); return; }
        calBusy = true;
        calNote('');
        const button = $('btnCostCalibrate');
        const was = button.textContent;
        button.textContent = t('partp.saving');
        button.disabled = true;
        const model = modelKey();
        const a = args(printer);
        try {
            const res = await fn(input.grams, input.minutes, ...a);
            if (!res || res.stale) return;
            if (!res.success) { calNote(res.error || t('cost.cal.not_saved')); return; }
            if (model === modelKey()) {
                seq++;
                askedKey = JSON.stringify([model, a, painted()]);
                show(res.estimate || {}, askedKey);
            } else {
                refresh();
            }
            $('costCalAmount').value = '';
            $('costCalHours').value = '';
            $('costCalMinutes').value = '';
            calNote(t('cost.cal.saved', { printer: printer.name }), true);
            if (app().setStatus) app().setStatus(t('cost.cal.status'), 'ok', 3000);
        } catch (e) {
            calNote(t('cost.cal.not_saved_why', { why: e && e.message ? e.message : e }));
        } finally {
            calBusy = false;
            button.textContent = was;
            renderCalibration(shown);
        }
    }

    async function forget() {
        const fn = bridge('reset_cost_calibration');
        const printer = printerNow();
        if (!fn || !printer) return;
        try {
            const res = await fn(printer.id || '');
            if (!res || !res.success) {
                calNote((res && res.error) || t('cost.forget.failed'));
                return;
            }
            calNote(t('cost.forget.done', { printer: printer.name }));
            refresh();
        } catch (e) {
            calNote(t('cost.forget.failed_why', { why: e && e.message ? e.message : e }));
        }
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardCost')) return;
        loadPrefs();

        const fill = $('costMaterial');
        fill.innerHTML = MATERIALS.map(m => `<option value="${m}">${m}</option>`).join('');

        $('costFold').addEventListener('toggle', () => { if ($('costFold').open) refresh(); });
        $('btnCostPrinter').addEventListener('click', () => {
            if (window.meshwrightPrinter && window.meshwrightPrinter.goTo) window.meshwrightPrinter.goTo();
        });
        fill.addEventListener('change', () => { prefs.material = logic.material(fill.value); savePrefs(); schedule(true); });

        const typed = (id, apply) => {
            const box = $(id);
            box.addEventListener('input', () => { apply(box.value); savePrefs(); schedule(false); });
            box.addEventListener('change', () => { apply(box.value); savePrefs(); renderInputs(); schedule(true); });
        };
        typed('costInfill', v => { prefs.infill = logic.clampInfill(v, prefs.infill); });
        typed('costPrice', v => {
            const printer = printerNow();
            if (printer && printer.technology === 'resin') prefs.perLitre = String(v).trim();
            else prefs.perKg = String(v).trim();
        });
        typed('costCurrency', v => {
            prefs.symbol = logic.cleanSymbol(v);
            if (shown) show(shown, shownKey);            // the symbol needs no new estimate
        });
        $('costCurrency').addEventListener('change', () => {
            // Emptied: back to the symbol for this language, in the box too.
            if (!prefs.symbol) {
                prefs.symbol = logic.currencyFor(navigator.language);
                savePrefs();
                $('costCurrency').value = prefs.symbol;
                if (shown) show(shown, shownKey);
            }
        });
        typed('costPurge', v => {
            const n = Number(String(v).replace(',', '.'));
            if (String(v).trim() === '' || !Number.isFinite(n) || n < 0) delete prefs.purge[changeKind];
            else prefs.purge[changeKind] = Math.min(50, n);
        });
        $('btnCostPurgeReset').addEventListener('click', () => {
            delete prefs.purge[changeKind];
            savePrefs();
            $('costPurge').value = '';
            refresh();
        });

        $('costResult').addEventListener('click', e => {
            if (e.target.closest('#btnCostCalOpen')) {
                $('costCalibrateFold').open = true;
                $('costCalibrateFold').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                setTimeout(() => $('costCalAmount').focus({ preventScroll: true }), 300);
            }
        });
        $('costError').addEventListener('click', e => {
            if (!e.target.closest('#btnCostRepair')) return;
            if (window.meshwrightPanel) window.meshwrightPanel.reveal($('btnRepair'));
            const card = $('cardRepair');
            if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
            setTimeout(() => { if ($('btnRepair')) $('btnRepair').focus({ preventScroll: true }); }, 350);
        });
        $('btnCostCalibrate').addEventListener('click', calibrate);
        $('btnCostForget').addEventListener('click', forget);
        ['costCalAmount', 'costCalHours', 'costCalMinutes'].forEach(id => $(id).addEventListener('keydown', e => {
            if (e.key === 'Enter') { e.preventDefault(); calibrate(); }
        }));

        // My printers read again (a price changed there): the hint, and a new estimate.
        document.addEventListener('meshwright:my-printers', () => schedule(true));
        if ($('btnCostMyPrice')) {
            $('btnCostMyPrice').addEventListener('click', () => {
                const id = $('btnCostMyPrice').dataset.id;
                if (id && window.meshwrightMyPrinters) window.meshwrightMyPrinters.edit(id);
            });
        }
        // The printer, what it holds or its layer (printer.js); the nozzle box is not announced.
        document.addEventListener('meshwright:printer', () => { calNote(''); schedule(true); });
        if ($('printerUnit')) $('printerUnit').addEventListener('change', () => schedule(true));
        if ($('selUnit')) $('selUnit').addEventListener('change', () => schedule(true));
        // Every new state of the model, a tab shown, a model closed: app.js rewrites the badge.
        if ($('stateBadge')) {
            new MutationObserver(() => schedule(true))
                .observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
        renderInputs();
        renderCalibration(null);
        schedule(true);
    });

    window.meshwrightCost = { logic, refresh };
})();
