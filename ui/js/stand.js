/*
 * Stand for printing, in Before you print: what would need supports with the model
 * standing as it is, and the three best ways to stand it instead (engine/overhang.py and
 * engine/orient_print.py, through overhang_map, orient_options and orient_for_print).
 *
 * A surface that faces down and is flatter than the printer's limit from level (45° for
 * filament, 30° for resin) prints on thin air, so the slicer holds it up with supports.
 * Show overhangs colours those surfaces on the model (viewer.showOverhangs, worked out
 * on the graphics card from each face, so it follows every turn at once), marks the
 * islands (points that start in mid-air), and says how much there is to support. Find
 * the best ways up asks the engine to try many ways to stand the model and shows the
 * three best beside how it stands now; Use this turns the model that way, one Undo step,
 * through the same path as the rotate buttons (window.meshwright.turned).
 *
 * Looking changes nothing. The printer is the one chosen in Print check, the unit Export's
 * "Model made in". The ways found are about one model, in one state, for one printer and
 * unit: after Undo, Redo, any other change, or another printer or unit, they are marked
 * out of date and Use this waits for Find again; another tab or another model clears them.
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_orient_logic.cjs).
 *
 * Exposes window.meshwrightStand = { logic, refresh, leave }.
 */
(function () {
    'use strict';

    // engine/overhang.py THRESHOLD_DEG: the printer's own limit, from level.
    const THRESHOLD = { fdm: 45, resin: 30 };
    // What one model unit is, in millimetres (Export's "Model made in").
    const MM_PER = { mm: 1, cm: 10, in: 25.4 };
    const t = (key, params) => window.t(key, params);
    // Why each way is offered (engine/orient_print.py), in the card's words: read when
    // said, so they come in the language in use.
    const REASONS = {
        fewest_supports: { get title() { return t('stand.reason.fewest'); }, get why() { return t('stand.reason.fewest_why'); } },
        balanced: { get title() { return t('stand.reason.balanced'); }, get why() { return t('stand.reason.balanced_why'); } },
        steadiest: { get title() { return t('stand.reason.steadiest'); }, get why() { return t('stand.reason.steadiest_why'); } },
        gentlest_layers: { get title() { return t('stand.reason.gentlest'); }, get why() { return t('stand.reason.gentlest_why'); } },
    };
    // Two numbers closer than this share of the larger are the same, for better or worse.
    const SAME = 0.02;

    const finite = v => Number.isFinite(Number(v)) && v !== null && v !== '';
    const trim = text => text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
    /* A number as toFixed wrote it, with the language's own decimal mark. */
    const local = v => String(v).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1));
    const group = n => window.meshwrightI18n.number(n, 0);

    const logic = {
        THRESHOLD, MM_PER, REASONS,

        /* 'resin' or 'fdm': filament unless the printer says resin. */
        technology(value) {
            return String(value || '').toLowerCase() === 'resin' ? 'resin' : 'fdm';
        },

        /* What the printer is called in a sentence: "filament" or "resin". */
        kind(technology) {
            return logic.technology(technology) === 'resin' ? 'resin' : 'filament';
        },

        /* The printer's own limit, before the engine has said: 45 for filament, 30 for resin. */
        threshold(technology) {
            return THRESHOLD[logic.technology(technology)];
        },

        /* Export's "Model made in", made safe: mm, cm or in. */
        unit(value) {
            return Object.prototype.hasOwnProperty.call(MM_PER, value) ? value : 'mm';
        },

        mmPerUnit(value) {
            return MM_PER[logic.unit(value)];
        },

        /* The printer chosen in Print check, as the engine is sent it ('' before the list arrives). */
        printerArg(printer) {
            return printer && printer.id ? String(printer.id) : '';
        },

        /* What overhang_map and orient_options are sent: the printer, its own threshold
           (0), and the unit. orient_for_print must be sent the same, or the engine finds
           its three ways afresh and "way 2" could be another way. */
        lookArgs({ printer = null, unit = 'mm' } = {}) {
            return [logic.printerArg(printer), 0, logic.unit(unit), logic.layerArg(printer)];
        },

        /* The layer height typed in Print check (printer.current().layer_mm), which is
           how close to the plate counts as on it, in the colours and the numbers alike;
           0 (the printer's own) when there is none. */
        layerArg(printer) {
            const v = Number(printer && printer.layer_mm);
            return Number.isFinite(v) && v >= 0.01 && v <= 2 ? v : 0;
        },

        /* What orient_for_print is sent for the `choice`th way (1, 2 or 3), found with
           `asked` ({printerId, unit, layer, stateId}): {ok, args} or {ok: false, error}.
           The state they were found for goes too: the engine refuses if the model has
           changed since, rather than turn it a way nobody was shown. */
        useArgs(choice, asked) {
            const k = Number(choice);
            if (!Number.isInteger(k) || k < 1 || k > 3) {
                return { ok: false, error: t('stand.err.choose_way') };
            }
            const a = asked || {};
            return { ok: true, args: [k, String(a.printerId || ''), 0, logic.unit(a.unit), Number(a.layer) || 0,
                a.stateId == null ? null : a.stateId] };
        },

        /* What one look is about: the model (tab and state), the printer, the unit and the layer. */
        askKey(model, printerId, unit, layer = 0) {
            return JSON.stringify([String(model || ''), String(printerId || ''), logic.unit(unit), Number(layer) || 0]);
        },

        /* What becomes of what the card shows, when the model on screen changes.
           'clear': another tab, another file, or no model: nothing said applies.
           'stale': the same model, changed (Undo, Redo, an edit, a turn).
           'keep': the same model in the same state. */
        follow(before, now) {
            const b = before || {}, n = now || {};
            if (!n.hasModel) return 'clear';
            if (String(b.tab || '') !== String(n.tab || '')) return 'clear';
            if (!b.key) return 'clear';
            // A file opened in the same tab can start again at state #1: not the same model.
            if (/^(load|recover)/.test(String(n.operation || ''))) return 'clear';
            if (b.key === n.key) return 'keep';
            return 'stale';
        },

        /* Whether ways found can still be used: 'fresh', 'model' (the model changed since)
           or 'printer' (another printer or unit chosen since). */
        foundState(found, now) {
            if (!found) return 'none';
            const n = now || {};
            if (found.model !== n.model) return 'model';
            if (found.printerId !== String(n.printerId || '') || found.unit !== logic.unit(n.unit)
                || (Number(found.layer) || 0) !== (Number(n.layer) || 0)) return 'printer';
            return 'fresh';
        },

        /* ---------- numbers ---------- */
        /* "12.4 cm²", "0.35 cm²", "under 0.01 cm²", "1,234 cm²", "0 cm²". */
        cm2(value) {
            if (!finite(value) || Number(value) < 0) return '?';
            const v = Number(value);
            let text;
            if (v === 0) text = '0';
            else if (v < 0.01) text = t('stand.under', { n: local('0.01') });
            else if (v < 1) text = local(trim(v.toFixed(2)));
            else if (v < 100) text = local(trim(v.toFixed(1)));
            else text = group(Math.round(v));
            return t('stand.cm2', { n: text });
        },

        /* "82.5 mm", "60 mm", "1,250 mm". */
        mm(value) {
            if (!finite(value)) return '?';
            const v = Number(value);
            const text = Math.abs(v) >= 1000 ? group(Math.round(v)) : local(trim(v.toFixed(1)));
            return t('format.mm', { value: text });
        },

        /* "no islands", "1 island", "3 islands". Islands are all the card counts. */
        count(n, word) {
            const k = Math.max(0, Math.round(Number(n) || 0));
            if (word === 'island') return k === 0 ? t('stand.no_islands') : t('stand.islands', { count: k, n: group(k) });
            if (k === 0) return `no ${word}s`;
            return `${k.toLocaleString('en-GB')} ${word}${k === 1 ? '' : 's'}`;
        },

        /* "To support: 12.4 cm² · 3 islands · 82.5 mm tall". */
        numbersLine(o) {
            const m = o || {};
            const area = Number(m.support_area_cm2) || 0;
            const islands = Number(m.islands) || 0;
            const tall = t('stand.tall', { mm: logic.mm(m.height_mm) });
            if (area <= 0 && islands <= 0) return t('stand.nothing_line', { tall });
            const parts = [];
            if (area > 0) parts.push(logic.cm2(area));
            parts.push(logic.count(islands, 'island'));
            return t('stand.support_line', { parts: parts.join(' · '), tall });
        },

        /* The rule the numbers and the colours follow, said beside them. `chosen`: a
           printer is chosen in Print check (else filament is only assumed, and that is said). */
        thresholdLine(o, chosen) {
            const m = o || {};
            const deg = finite(m.threshold_deg) ? local(trim(Number(m.threshold_deg).toFixed(1))) : String(logic.threshold(m.technology));
            const resin = logic.kind(m.technology) === 'resin';
            const words = { deg, printer: m.printer };
            if (m.printer) return resin ? t('stand.rule.printer_resin', words) : t('stand.rule.printer_fdm', words);
            if (!chosen) return resin ? t('stand.rule.assumed_resin', words) : t('stand.rule.assumed_fdm', words);
            return resin ? t('stand.rule.resin', words) : t('stand.rule.fdm', words);
        },

        /* The printer line at the top of the card. */
        printerLine(printer) {
            if (!printer) return t('stand.no_printer');
            const kind = logic.kind(printer.technology) === 'resin' ? t('stand.kind_resin') : t('stand.kind_fdm');
            return `${printer.name || t('stand.printer')} · ${kind}`;
        },

        /* The islands as a finding, in the shape every finding has, so clicking it lights
           them up (viewer.highlight). Null when there are none. */
        islandsFinding(o) {
            const m = o || {};
            const n = Math.max(0, Math.round(Number(m.islands) || 0));
            const points = Array.isArray(m.island_points)
                ? m.island_points.filter(p => Array.isArray(p) && p.length === 3 && p.every(v => Number.isFinite(Number(v))))
                    .map(p => p.map(Number))
                : [];
            if (!n) return null;
            const marked = points.length && points.length < n ? ' ' + t('stand.islands_marked', { count: points.length }) : '';
            const finding = {
                id: 'overhang_islands', severity: 'warning',
                title: t('stand.islands_title', { count: n, n: group(n) }),
                detail: t('stand.islands_detail') + marked,
                count: n,
                location: null,
            };
            if (points.length) {
                const centre = [0, 1, 2].map(i => points.reduce((s, p) => s + p[i], 0) / points.length);
                finding.location = { points, center: centre };
            }
            return finding;
        },

        /* ---------- the ways up ---------- */
        optionTitle(reason) {
            return REASONS[reason] ? REASONS[reason].title : t('stand.reason.other');
        },

        /* Why a way is offered. Balanced is always shorter than the fewest; it says so
           when that costs no more support. */
        optionWhy(reason, option, options) {
            if (reason === 'balanced' && Array.isArray(options)) {
                const fewest = options.find(o => o && o.reason === 'fewest_supports');
                const area = Number((option || {}).support_area_mm2);
                if (fewest && Number.isFinite(area) && area <= Number(fewest.support_area_mm2) * (1 + SAME)) {
                    return t('stand.reason.balanced_same');
                }
            }
            return REASONS[reason] ? REASONS[reason].why : '';
        },

        /* Said when the way it stands now barely touches the plate (the engine's `held`). */
        toppleLine(current) {
            return current && current.held === false
                ? t('stand.topple')
                : '';
        },

        /* Whether `value` beats `now`: 'better', 'worse' or '' (the same, or unknown). */
        compare(value, now, lowerIsBetter) {
            if (!finite(value) || !finite(now)) return '';
            const a = Number(value), b = Number(now);
            if (Math.abs(a - b) <= SAME * Math.max(Math.abs(a), Math.abs(b)) || a === b) return '';
            return (a < b) === !!lowerIsBetter ? 'better' : 'worse';
        },

        /* An option's numbers beside how it stands now: [{key, label, value, now, mark}].
           Filament shows what rests on the plate (more holds it down); resin the flat
           layers it has to peel off the film (less is gentler). */
        rows(option, current, technology) {
            const o = option || {}, c = current || {};
            const rows = [
                { key: 'support', label: t('stand.row.support'), value: logic.cm2(o.support_area_cm2), now: logic.cm2(c.support_area_cm2),
                    mark: logic.compare(o.support_area_cm2, c.support_area_cm2, true) },
                { key: 'height', label: t('stand.row.height'), value: logic.mm(o.height_mm), now: logic.mm(c.height_mm),
                    mark: logic.compare(o.height_mm, c.height_mm, true) },
                { key: 'islands', label: t('stand.row.islands'), hint: t('stand.row.islands_tip'), value: String(Math.round(Number(o.islands) || 0)),
                    now: String(Math.round(Number(c.islands) || 0)), mark: logic.compare(o.islands, c.islands, true) },
            ];
            if (logic.technology(technology) === 'resin') {
                rows.push({ key: 'flat', label: t('stand.row.flat'), value: logic.cm2(o.flat_area_cm2), now: logic.cm2(c.flat_area_cm2),
                    mark: logic.compare(o.flat_area_cm2, c.flat_area_cm2, true) });
            } else {
                rows.push({ key: 'contact', label: t('stand.row.contact'), value: logic.cm2(o.contact_area_cm2), now: logic.cm2(c.contact_area_cm2),
                    mark: logic.compare(o.contact_area_cm2, c.contact_area_cm2, false) });
            }
            return rows;
        },

        /* The line above the three ways. */
        findLine(orient) {
            const o = orient || {};
            const n = Array.isArray(o.options) ? o.options.length : 0;
            const tried = Math.round(Number(o.tried) || 0);
            const resin = logic.kind(o.technology) === 'resin';
            const topple = logic.toppleLine(o.current);
            const tail = ` ${t('stand.find.tail')}${topple ? ` ${topple}` : ''}`;
            const triedWords = tried > 0 ? t('stand.find.tried', { count: tried, tried: group(tried) }) : '';
            const tries = tried > 0 ? `${triedWords}. ` : '';
            if (n === 1) return `${tries}${resin ? t('stand.find.one_resin') : t('stand.find.one_fdm')}${tail}`;
            const best = n === 3 ? t('stand.find.best_three') : n === 2 ? t('stand.find.best_two') : t('stand.find.best_n', { n });
            const lead = tried > 0 ? `${triedWords}: ${best}` : best.charAt(0).toUpperCase() + best.slice(1);
            return `${resin ? t('stand.find.many_resin', { lead }) : t('stand.find.many_fdm', { lead })}${tail}`;
        },

        /* Why the ways shown cannot be used, for a `foundState`. */
        staleLine(state) {
            if (state === 'model') return t('stand.stale_model');
            if (state === 'printer') return t('stand.stale_printer');
            return '';
        },

        /* What the button says. */
        findLabel({ finding = false, state = 'none' } = {}) {
            if (finding) return t('stand.finding');
            return state === 'model' || state === 'printer' ? t('stand.find_again') : t('stand.find_button');
        },

        /* What is said once the model is turned: {text (the card), status (the status line)}. */
        turnSummary(option) {
            const o = option || {};
            const title = logic.optionTitle(o.reason);
            const numbers = [];
            const area = Number(o.support_area_cm2) || 0;
            numbers.push(area > 0 ? t('stand.to_support', { area: logic.cm2(area) }) : t('stand.nothing_to_support'));
            if (Number(o.islands) > 0) numbers.push(logic.count(o.islands, 'island'));
            numbers.push(t('stand.tall', { mm: logic.mm(o.height_mm) }));
            return {
                text: t('stand.turned', { way: title.toLowerCase(), numbers: numbers.join(', ') }),
                status: t('stand.stood', { way: title.toLowerCase() }),
            };
        },

        /* An engine refusal in words, or `fallback`. */
        errorText(res, fallback) {
            const e = res && typeof res === 'object' ? res.error : '';
            return e ? String(e) : fallback;
        },
    };

    /* ================================================================ the card */
    if (typeof document === 'undefined') {
        window.meshwrightStand = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const MISSING = () => t('stand.missing');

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

    /* ---------- what the card is about ---------- */
    let tab = '';              // the tab whose model it is about: another tab starts it over
    let model = '';            // that model and its state
    // The overhang numbers: one question at a time, the latest wanted asked next.
    const look = { seq: 0, inflight: false, asked: '', answer: null };
    let found = null;          // {model, printerId, unit, orient}: the ways found
    let foundSeq = 0;          // which ways are drawn in the card (rebuilt only when this moves)
    let finding = false;
    let turning = 0;           // the way being turned to (1, 2 or 3), 0 when none
    let error = '';
    let result = null;         // {text, model}: what Use this did

    const hasModel = () => !!app().hasModel;
    const viewer = () => window.viewer || null;
    const showing = () => !!($('standShow') && $('standShow').checked);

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
        return (p && p.current ? p.current() : null) || null;
    }

    const unitNow = () => logic.unit($('selUnit') ? $('selUnit').value : 'mm');
    const lookKey = () => logic.askKey(model, logic.printerArg(printerNow()), unitNow(), logic.layerArg(printerNow()));
    const stateNow = () => logic.foundState(found, { model, printerId: logic.printerArg(printerNow()), unit: unitNow(),
        layer: logic.layerArg(printerNow()) });

    /* ---------- the overlay ---------- */
    /* The colours on the model: the engine's threshold once it has said, the printer's
       own until then. */
    function putOverlay() {
        const v = viewer();
        if (!v || !v.showOverhangs) return;
        if (!showing() || !hasModel()) return;
        const said = look.answer && look.answer.key === lookKey() && look.answer.overhang;
        const threshold = said ? said.threshold_deg : logic.threshold((printerNow() || {}).technology);
        const layer = logic.layerArg(printerNow());
        v.showOverhangs({ threshold_deg: threshold, mm_per_unit: logic.mmPerUnit(unitNow()),
            plate_mm: layer });
        if (said) v.showOverhangIslands(said.island_points);
        else v.clearOverhangIslands();
    }

    function takeOverlay() {
        const v = viewer();
        if (v && v.hideOverhangs) v.hideOverhangs();
    }

    /* ---------- asking the engine ---------- */
    /* The numbers for the model as it stands, while Show overhangs is on. */
    function askLook() {
        if (!showing() || !hasModel()) return;
        if (!bridge('overhang_map')) { render(); return; }
        const key = lookKey();
        if (look.answer && look.answer.key === key) return;
        if (look.inflight) return;               // asked again when this one comes back
        sendLook(key);
    }

    async function sendLook(key) {
        const fn = bridge('overhang_map');
        if (!fn) return;
        const mine = ++look.seq;
        look.inflight = true;
        look.asked = key;
        render();
        let res;
        try {
            res = await fn(...logic.lookArgs({ printer: printerNow(), unit: unitNow() }));
        } catch (e) {
            res = { success: false, error: t('stand.err.look_error', { error: e && e.message ? e.message : e }) };
        }
        if (mine !== look.seq) return;           // the card started over meanwhile
        look.inflight = false;
        if (!res || res.stale) { render(); return; }   // its tab was left; showing it again asks again
        look.answer = res.success && res.overhang
            ? { key, overhang: res.overhang }
            : { key, error: logic.errorText(res, t('stand.err.look_failed')) };
        if (key !== lookKey()) { look.answer = null; askLook(); return; }   // moved on meanwhile
        putOverlay();
        render();
    }

    /* Find the best ways up. */
    async function find() {
        if (finding || turning || !hasModel()) return;
        const fn = bridge('orient_options');
        if (!fn) { error = MISSING(); render(); return; }
        finding = true;
        error = '';
        result = null;
        render();
        await settled();                         // a turn from the rings first, so it is measured too
        const printer = printerNow(), unit = unitNow(), forModel = model, forTab = tab;
        let res;
        try {
            res = await fn(...logic.lookArgs({ printer, unit }));
        } catch (e) {
            res = { success: false, error: t('stand.err.find_error', { error: e && e.message ? e.message : e }) };
        } finally {
            finding = false;
        }
        if (forTab !== tab) { render(); return; }            // another model since: not a word applies
        if (!res || res.stale) { render(); return; }
        if (!res.success || !res.orient || !Array.isArray(res.orient.options)) {
            error = logic.errorText(res, t('stand.err.find_failed'));
            setStatus(error, 'error', 8000);
            render();
            return;
        }
        found = { model: forModel, printerId: logic.printerArg(printer), unit, layer: logic.layerArg(printer),
            stateId: res.state_id == null ? null : res.state_id, orient: res.orient };
        foundSeq++;
        render();
    }

    /* Use this: stand the model the `choice`th way, with turns from the buttons and the
       rings held until it is done. */
    async function use(choice) {
        const v = viewer();
        if (v && v.holdTurns) v.holdTurns(true);
        try { await useNow(choice); } finally { if (v && v.holdTurns) v.holdTurns(false); }
    }

    async function useNow(choice) {
        if (finding || turning || !found || stateNow() !== 'fresh') return;
        const fn = bridge('orient_for_print');
        if (!fn) { error = MISSING(); render(); return; }
        const v = logic.useArgs(choice, found);
        if (!v.ok) { error = v.error; render(); return; }
        const option = found.orient.options[choice - 1];
        turning = choice;
        error = '';
        result = null;
        render();
        await settled();
        // A turn from the rings got there first: these ways were for how it stood before.
        if (!found || stateNow() !== 'fresh') { turning = 0; render(); return; }
        setStatus(t('stand.standing'));
        let res;
        try {
            res = await fn(...v.args);
        } catch (e) {
            res = { success: false, error: t('stand.err.turn_error', { error: e && e.message ? e.message : e }) };
        } finally {
            turning = 0;
        }
        if (res && res.stale) { setStatus('', 'ok'); render(); return; }   // its tab was left: tabs.js keeps it there
        if (!res || !res.success) {
            error = logic.errorText(res, t('stand.err.turn_failed'));
            // The engine found the model changed since: these ways are gone with it.
            if (/changed since/.test(error)) { found = null; foundSeq++; }
            setStatus(error, 'error', 8000);
            render();
            return;
        }
        if (res.unchanged) {
            result = { text: res.reason || t('stand.already'), model };
            setStatus(result.text, 'ok', 4000);
            render();
            return;
        }
        const chosen = res.orient || option;
        const said = logic.turnSummary(chosen);
        // The ways found were measured from how it stood; they go with it.
        found = null;
        foundSeq++;
        if (app().turned) app().turned(res, chosen.matrix);        // calls refresh(res)
        result = { text: said.text, model };
        setStatus(said.status, 'ok', 5000);
        render();
    }

    /* Every turn from the rings or the buttons has reached the engine. */
    async function settled() {
        try { if (app().turnsSettled) await app().turnsSettled(); } catch { /* the turn said so itself */ }
    }

    /* ---------- drawing the card ---------- */
    let islandsFor = null;     // the answer whose islands are listed

    function renderNow() {
        const box = $('standNow');
        const on = showing() && hasModel();
        box.classList.toggle('hidden', !on);
        $('standKey').classList.toggle('hidden', !on);
        if (!on) { box.replaceChildren(); islandsFor = null; return; }
        const answer = look.answer && look.answer.key === lookKey() ? look.answer : null;
        if (!answer) {
            if (islandsFor !== 'waiting') {
                box.replaceChildren(el('p', 'hint', bridge('overhang_map') ? t('stand.measuring') : MISSING()));
                islandsFor = 'waiting';
            }
            return;
        }
        if (islandsFor === answer) return;        // drawn already: clicks on it stay where they are
        islandsFor = answer;
        if (answer.error) { box.replaceChildren(el('div', 'print-doubt', answer.error)); return; }
        const o = answer.overhang;
        const nodes = [
            el('div', 'stand-numbers', logic.numbersLine(o)),
            el('p', 'hint stand-rule', logic.thresholdLine(o, !!printerNow())),
        ];
        if ((Number(o.support_area_cm2) || 0) > 0 || (Number(o.islands) || 0) > 0) {
            nodes.push(el('p', 'hint', t('stand.look_below')));
        }
        const islands = logic.islandsFinding(o);
        if (islands) {
            const list = el('ul', 'issues stand-islands');
            const item = el('li', islands.severity);
            const body = el('div');
            body.append(el('div', 't', islands.title), el('div', 'd', islands.detail));
            if (islands.location) body.append(el('div', 'loc', t('stand.click_to_show')));
            item.append(body);
            if (islands.location && viewer()) {
                item.classList.add('locatable');
                item.addEventListener('click', () => {
                    const v = viewer();
                    const already = item.classList.contains('active');
                    item.classList.toggle('active', !already);
                    if (already) v.clearHighlight();
                    else v.highlight(islands.location);
                });
            }
            list.append(item);
            nodes.push(list);
        }
        box.replaceChildren(...nodes);
    }

    let optionsDrawn = -1;     // foundSeq of the ways drawn

    /* The three ways: built when new ones arrive, then only switched on and off, so a
       click is never lost to a rebuild. */
    function renderOptions() {
        const box = $('standOptions');
        const state = stateNow();
        box.classList.toggle('hidden', !found);
        if (!found) { if (optionsDrawn !== -1) { box.replaceChildren(); optionsDrawn = -1; } return; }
        if (optionsDrawn !== foundSeq) {
            optionsDrawn = foundSeq;
            const orient = found.orient;
            const technology = orient.technology;
            box.replaceChildren(...orient.options.map((option, i) => {
                const card = el('div', 'stand-option');
                card.dataset.choice = String(i + 1);
                if (option.current) card.classList.add('current');
                const head = el('div', 'stand-option-head');
                head.append(el('span', 'stand-option-title', logic.optionTitle(option.reason)));
                if (option.current) head.append(el('span', 'stand-option-now', t('stand.how_now')));
                card.append(head);
                const why = logic.optionWhy(option.reason, option, orient.options);
                if (why) card.append(el('p', 'hint', why));
                const table = el('table', 'stand-compare');
                const top = el('tr');
                top.append(el('th', '', ''), el('th', '', t('stand.this_way')), el('th', '', t('stand.now')));
                table.append(top);
                for (const row of logic.rows(option, orient.current, technology)) {
                    const tr = el('tr');
                    tr.dataset.row = row.key;
                    const th = el('th', '', row.label);
                    if (row.hint) th.title = row.hint;
                    tr.append(th, el('td', row.mark, row.value), el('td', 'now', row.now));
                    table.append(tr);
                }
                card.append(table);
                const button = el('button', 'btn wide stand-use', t('stand.use'));
                button.type = 'button';
                button.addEventListener('click', () => use(i + 1));
                card.append(button);
                return card;
            }));
        }
        // Switched in place.
        box.querySelectorAll('.stand-option').forEach(card => {
            const k = Number(card.dataset.choice);
            const option = found.orient.options[k - 1] || {};
            card.classList.toggle('stale', state !== 'fresh');
            const button = card.querySelector('.stand-use');
            button.disabled = state !== 'fresh' || finding || !!turning || !!option.current;
            button.textContent = turning === k ? t('stand.turning') : option.current ? t('stand.stands_now') : t('stand.use');
            button.title = option.current ? t('stand.use_already_tip')
                : state !== 'fresh' ? t('stand.use_stale_tip')
                    : t('stand.use_tip');
        });
    }

    function render() {
        if (!$('cardStand')) return;
        const printer = printerNow();
        $('standPrinterName').textContent = logic.printerLine(printer);
        $('standPrinterName').title = $('standPrinterName').textContent;
        const canPick = !!(window.meshwrightPrinter && window.meshwrightPrinter.goTo);
        $('btnStandPrinter').classList.toggle('hidden', !canPick);
        $('btnStandPrinter').textContent = printer ? t('common.change_printer') : t('stand.choose_printer');

        const can = hasModel() && !!bridge('overhang_map');
        $('standShow').disabled = !can;

        const state = stateNow();
        const findable = hasModel() && !!bridge('orient_options');
        $('btnStandFind').disabled = !findable || finding || !!turning;
        $('btnStandFind').textContent = logic.findLabel({ finding, state });

        let line = '', warn = false;
        if (!hasModel()) line = t('stand.open_model');
        else if (!bridge('orient_options')) { line = MISSING(); warn = true; }
        else if (found && state === 'fresh') line = logic.findLine(found.orient);
        else if (found) { line = logic.staleLine(state); warn = true; }
        $('standState').textContent = line;
        $('standState').classList.toggle('hidden', !line);
        $('standState').classList.toggle('warn', warn);

        $('standError').textContent = error;
        $('standError').classList.toggle('hidden', !error);
        $('standResult').textContent = result ? result.text : '';
        $('standResult').classList.toggle('hidden', !result);

        renderNow();
        renderOptions();
    }

    /* ---------- following the model ---------- */
    /* Every model result (load, undo, any edit, a turn, a tab shown) and a model closed (null). */
    function refresh(res) {
        if (!$('cardStand')) return;
        const nowTab = currentTab();
        const nowModel = hasModel() ? modelKey() : '';
        const verdict = logic.follow({ tab, key: model },
            { tab: nowTab, key: nowModel, hasModel: hasModel(), operation: res && res.operation });
        tab = nowTab;
        model = nowModel;
        if (verdict === 'clear') {
            look.seq++;
            look.inflight = false;
            look.answer = null;
            if (found) foundSeq++;
            found = null;
            error = '';
            result = null;
        } else if (verdict === 'stale') {
            // What was said about the state before no longer holds; the ways found stay,
            // marked out of date, and the numbers are asked for again.
            error = '';
            if (result && result.model !== model) result = null;
        }
        if (showing() && hasModel()) putOverlay();
        render();
        askLook();
    }

    /* Another tab is about to show: a question out about the model leaving is let go. */
    function leave() {
        look.seq++;
        look.inflight = false;
        const v = viewer();
        if (v && v.clearOverhangIslands) v.clearOverhangIslands();
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardStand')) return;

        $('standShow').addEventListener('change', () => {
            if (showing()) { putOverlay(); askLook(); } else takeOverlay();
            render();
        });
        $('btnStandFind').addEventListener('click', find);
        $('btnStandPrinter').addEventListener('click', () => {
            if (window.meshwrightPrinter && window.meshwrightPrinter.goTo) window.meshwrightPrinter.goTo();
        });

        // Another printer in Print check: its own limit, and the ways found are for the last one.
        document.addEventListener('meshwright:printer', () => {
            if (showing() && hasModel()) { putOverlay(); askLook(); }
            render();
        });
        // "Model made in" changed under Export: the sizes in millimetres changed with it.
        if ($('selUnit')) {
            $('selUnit').addEventListener('change', () => {
                if (showing() && hasModel()) { putOverlay(); askLook(); }
                render();
            });
        }
        render();
    });

    window.meshwrightStand = { logic, refresh, leave };
})();
