/*
 * The printer panel: choose a machine, and see what it can and cannot make.
 *
 * It reports. It never changes the model — what to do about a detail that is too
 * fine is the owner's decision, and there is more than one right answer (print it
 * bigger, print it on the other machine, thicken it, or accept the loss). So the
 * panel offers the facts, points at the places on the model, and stops there.
 *
 * Anything the engine could not confirm is shown as not confirmed, in the same
 * breath as the number it belongs to. A printability check that quietly guesses is
 * worse than none: it sends someone to a six-hour print.
 */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const REMEMBER = 'meshwright.printer';
    // How many filaments each printer really holds, as its owner set it: {printer id: n}.
    const REMEMBER_HOLDS = 'meshwright.printer.holds';
    const FL = () => (window.meshwrightFilaments && window.meshwrightFilaments.logic) || null;
    // My printers (myprinters.js): how the list is grouped, mine first.
    const ML = () => (window.meshwrightMyPrinters && window.meshwrightMyPrinters.logic) || null;

    let machines = [];
    let mineOrder = [];             // list_printers' `mine`: the ids of My printers, in their order
    let chosen = null;
    let guessed = false;            // `chosen` is only a guess: nobody has picked one yet

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const L = () => window.meshwrightI18n;
    const t = (key, params) => L().t(key, params);
    const num = n => L().number(Number(n), 0);
    // A number as String() writes it, with the language's decimal mark (0.4, or 0,4 in Russian).
    const plain = n => { const s = String(n); return L().language() === 'en' ? s : s.replace('.', L().number(0.5, 1).replace(/[05]/g, '')); };

    /* ---------- choosing a machine ---------- */
    /* The Maker box: My printers first (when there are any), then every maker A to Z. */
    function fillMakers() {
        const options = ML() ? ML().makerOptions(machines)
            : [...new Set(machines.map(m => m.maker))].sort((a, b) => a.localeCompare(b)).map(m => ({ value: m, label: m }));
        $('printerMaker').innerHTML = options.map(o => `<option value="${text(o.value)}">${text(o.label)}</option>`).join('');
    }

    function fillModels(maker) {
        // Mine by nickname, with the machine each one is. A machine your own slicer
        // knows about is almost certainly the one you print on, so it is worth saying
        // which those are rather than marking them cryptically.
        const options = ML() ? ML().modelOptions(machines, maker, mineOrder)
            : machines.filter(m => m.maker === maker).map(m => ({ value: m.id, label: m.installed ? t('myp.on_this_pc', { model: m.model }) : m.model }));
        $('printerModel').innerHTML = options.map(o => `<option value="${text(o.value)}">${text(o.label)}</option>`).join('');
    }

    function describe(machine) {
        if (!machine) return '–';
        const plate = Array.isArray(machine.build_mm) && machine.build_mm.some(Number)
            ? ` · ${t('printer.spec.plate', { size: machine.build_mm.map(plain).join(' × ') })}` : '';
        // One of mine says which machine it is first (or that they made it themselves).
        const own = machine.mine ? `${machine.based_on_name || t('myp.own_design')} · ` : '';
        if (machine.technology === 'resin') {
            const pitch = Number(machine.pixel_um);
            // A resin printer of their own design has a pixel size but no screen size.
            const screen = Array.isArray(machine.resolution) && machine.resolution.length === 2
                ? `${t('printer.spec.screen', { width: machine.resolution[0], height: machine.resolution[1] })} · ` : '';
            return `${own}${screen}${t('printer.spec.pixel', { um: plain(pitch) })}`
                + ` · ${t('printer.spec.finest', { mm: L().number(pitch * 2 / 1000, 3) })}` + plate;
        }
        const nozzle = Number(machine.nozzle_mm) || 0.4;
        const system = FL() ? FL().describeSystem(machine) : '';
        return `${own}${t('printer.spec.nozzle', { mm: plain(nozzle) })} · ${t('printer.spec.finest', { mm: L().number(nozzle, 2) })}`
            + plate + (system ? ` · ${system}` : '');
    }

    /* ---------- how many filaments it holds ----------
       The table says how many the printer holds as sold (one AMS: 4); the owner may
       have two units, or load fewer. What they set is remembered for that printer. */
    function savedHolds() {
        try {
            const all = JSON.parse(localStorage.getItem(REMEMBER_HOLDS) || '{}');
            return all && typeof all === 'object' ? all : {};
        } catch { return {}; }
    }

    function baseHolds(machine) {
        return FL() ? FL().printerHolds(machine) : (machine && machine.technology !== 'resin' ? Number(machine.filaments) || 1 : 0);
    }

    function holds() {
        if (!chosen || chosen.technology === 'resin') return 0;
        const base = baseHolds(chosen) || 1;
        const kept = savedHolds()[chosen.id];
        return FL() ? FL().clampHolds(kept, base) : (Number(kept) || base);
    }

    function setHolds(n) {
        if (!chosen || chosen.technology === 'resin') return;
        const base = baseHolds(chosen) || 1;
        const value = FL() ? FL().clampHolds(n, holds()) : Math.max(1, Math.round(Number(n)) || base);
        const all = savedHolds();
        // Back at the printer's own number: nothing to remember.
        if (value === base) delete all[chosen.id];
        else all[chosen.id] = value;
        try { localStorage.setItem(REMEMBER_HOLDS, JSON.stringify(all)); } catch { /* a preference, not a requirement */ }
        renderHolds();
        announce();
    }

    function layer() {
        const v = parseFloat($('printerLayer') ? $('printerLayer').value : '');
        if (Number.isFinite(v) && v >= 0.01 && v <= 2) return v;
        return (chosen && Number(chosen.layer_mm)) || 0.2;
    }

    /* The chosen machine and its tuning, for the other cards; null before the list arrives. */
    function current() {
        if (!chosen) return null;
        const name = FL() ? FL().displayName(chosen) : `${chosen.maker} ${chosen.model}`;
        return {
            id: chosen.id, name, maker: chosen.maker, model: chosen.model,
            technology: chosen.technology,
            // One of My printers: `name` is its nickname, `based_on_name` the machine it is.
            mine: !!chosen.mine, based_on: chosen.based_on || '', based_on_name: chosen.based_on_name || '',
            colour_system: chosen.technology === 'resin' ? null : (chosen.colour_system || null),
            filaments: baseHolds(chosen),
            filaments_max: Number(chosen.filaments_max) || null,
            layer_mm: layer(),
            // How fine it prints, for what is built to suit it: a filament nozzle, or a resin pixel.
            nozzle_mm: chosen.technology === 'resin' ? null : Number(chosen.nozzle_mm) || null,
            pixel_um: chosen.technology === 'resin' ? Number(chosen.pixel_um) || null : null,
            holds: holds(),
            guessed,
        };
    }

    /* Tell the cards that follow the printer (Colour printing, Export's slicer). */
    function announce() {
        try { document.dispatchEvent(new CustomEvent('meshwright:printer', { detail: current() })); }
        catch (e) { console.warn('Telling the cards about the printer:', e); }
    }

    /* The − / + box in Colour printing, with the printer it is for. */
    function renderHolds() {
        const field = $('colourHoldsField');
        if (!field) return;
        const now = current();
        const resin = !!now && now.technology === 'resin';
        $('colourPrinterName').textContent = now
            ? (FL() ? FL().printerLine(now) : now.name)
            : t('printer.none_yet');
        $('btnColourPrinter').textContent = now ? t('common.change_printer') : t('printer.choose_printer');
        $('colourHoldsRow').classList.toggle('hidden', !now || resin);
        $('colourHoldsResin').classList.toggle('hidden', !resin);
        if (!now) {
            $('colourHoldsHint').textContent = t('printer.holds_none');
            return;
        }
        if (resin) { $('colourHoldsHint').textContent = ''; return; }
        const box = $('colourHolds');
        if (document.activeElement !== box || Number(box.value) !== now.holds) box.value = now.holds;
        $('btnHoldsLess').disabled = now.holds <= 1;
        $('btnHoldsMore').disabled = now.holds >= (FL() ? FL().MAX_HOLDS : 64);
        const changed = now.holds !== now.filaments;
        $('btnHoldsReset').classList.toggle('hidden', !changed);
        $('btnHoldsReset').textContent = t('printer.holds_reset', { count: now.filaments });
        $('btnHoldsReset').title = t('printer.holds_reset_tip', { name: now.name });
        $('colourHoldsHint').textContent = FL() ? FL().holdsHint(now) : '';
    }

    /* Open Print check and put the printer list in front of the person. */
    function goToPrinter() {
        const card = $('cardPrinter');
        if (window.meshwrightPanel) window.meshwrightPanel.reveal($('printerModel'));
        if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
        const box = $('printerModel');
        if (box) setTimeout(() => box.focus({ preventScroll: true }), 350);
    }

    /* A long name ends in an ellipsis in the box; the tooltip carries all of it. */
    function nameInTitle(box) {
        const option = box.selectedOptions[0];
        box.title = option ? option.textContent : '';
    }

    function remember() {
        try { localStorage.setItem(REMEMBER, chosen.id); } catch (e) { /* a preference, not a requirement */ }
    }

    function select(id, opts = {}) {
        const before = chosen;
        chosen = machines.find(m => m.id === id) || null;
        guessed = !!opts.guess;
        // An answer about another printer is not an answer about this one. The same
        // printer with the same sizes, after the list is read again, is the same one; so
        // is a printer just added to My printers from the one chosen (keepReport).
        const same = ML() ? ML().sameTuning(before, chosen) : before === chosen;
        if (before && chosen !== before && !same && !opts.keepReport) clear();
        nameInTitle($('printerMaker'));
        nameInTitle($('printerModel'));
        $('printerSpec').textContent = describe(chosen);
        if (!chosen) { renderHolds(); announce(); return; }
        const resin = chosen.technology === 'resin';
        $('printerUnitLabel').textContent = resin ? t('printer.unit.pixel') : t('printer.unit.nozzle');
        $('printerUnit').value = resin ? chosen.pixel_um : chosen.nozzle_mm;
        $('printerUnit').step = resin ? 0.5 : 0.05;
        $('printerLayer').value = chosen.layer_mm;
        if (!guessed) remember();
        renderHolds();
        announce();
    }

    /* ---------- showing what came back ---------- */
    let shown = null;               // the report on screen, for its model's tab to come back to

    function clear() {
        shown = null;
        const box = $('printResult');
        if (box) box.innerHTML = '';
    }

    function show(report) {
        shown = report;
        const box = $('printResult');
        const printer = report.printer;
        const verdictClass = !report.printable ? 'bad' : (report.issues.length ? 'warn' : 'good');

        const lines = [];
        lines.push(`<div class="print-verdict ${verdictClass}">${text(report.verdict)}</div>`);
        lines.push(`<p class="hint">${t('printer.measured', { name: text(printer.name), basis: text(printer.basis),
            mm: L().number(printer.min_feature_mm, 3) })}</p>`);

        if (report.wall) {
            lines.push(`<dl class="stats"><dt>${text(t('printer.wall.thinnest'))}</dt><dd>${L().mm(report.wall.thinnest_mm, 3)}</dd>`
                + `<dt>${text(t('printer.wall.typical'))}</dt><dd>${L().mm(report.wall.median_mm, 2)}</dd></dl>`);
        }

        if (!report.issues.length) {
            lines.push(`<p class="hint">${t('printer.all_survive')}</p>`);
        }

        box.innerHTML = lines.join('');

        // The faults themselves, each one able to point at itself on the model.
        const list = document.createElement('ul');
        list.className = 'issues print-issues';
        for (const issue of report.issues) {
            const item = document.createElement('li');
            item.className = issue.severity;
            const where = issue.location
                ? `<div class="loc">${text(t('printer.spots', { count: Number(issue.location.total),
                    n: num(issue.location.total), extent: plain(issue.location.extent) }))}</div>`
                : '';
            item.innerHTML = `<div><div class="t">${text(issue.title)}</div>`
                + `<div class="d">${text(issue.detail)}</div>${where}</div>`;
            if (issue.location && window.viewer) {
                item.classList.add('locatable');
                item.addEventListener('click', () => {
                    const already = item.classList.contains('active');
                    list.querySelectorAll('li').forEach(x => x.classList.remove('active'));
                    if (already) { window.viewer.clearHighlight(); return; }
                    item.classList.add('active');
                    window.viewer.highlight(issue.location);
                });
            }
            list.appendChild(item);
        }
        if (report.issues.length) box.appendChild(list);

        // Thin detail has a fix, and it lives in another card: take them to it.
        if (report.issues.some(i => i.id === 'unprintable_detail' || i.id === 'fragile_detail')
                && window.meshwrightColour && window.meshwrightColour.checkWalls) {
            const fix = document.createElement('button');
            fix.type = 'button';
            fix.className = 'btn wide';
            fix.textContent = t('printer.thicken');
            fix.title = t('printer.thicken_tip');
            fix.addEventListener('click', () => {
                const card = $('cardWalls');
                if (window.meshwrightPanel) window.meshwrightPanel.reveal($('wallResult'));
                if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
                // Measured against this printer: two lines of its nozzle, the least
                // a wall can be and still print solid. Shown in the box, so it can be changed.
                const nozzle = printer.technology === 'resin' ? 0 : Number(printer.unit_mm) || 0;
                if (nozzle > 0 && $('colourMinWall')) {
                    $('colourMinWall').value = (nozzle * 2).toFixed(2).replace(/\.?0+$/, '');
                }
                window.meshwrightColour.checkWalls();
            });
            box.appendChild(fix);
        }

        if (report.suggested_scale && report.suggested_scale > 1) {
            const fits = report.suggested_scale_fits;
            const note = document.createElement('p');
            note.className = 'hint print-advice';
            const tall = report.suggested_height_mm ? text(t('printer.scale.tall', { mm: plain(report.suggested_height_mm) })) : '';
            const scale = `<strong>${text(plain(report.suggested_scale))}×</strong>`;
            note.innerHTML = fits === false
                ? t('printer.scale.too_big', { scale, tall })
                : t('printer.scale.ok', { scale, tall });
            box.appendChild(note);
        }

        // Anything unconfirmed is said plainly, beside the numbers it applies to.
        if (report.doubts && report.doubts.length) {
            const caution = document.createElement('div');
            caution.className = 'print-doubt';
            caution.innerHTML = `<strong>${text(t('printer.not_confirmed'))}</strong> `
                + report.doubts.map(d => text(d.charAt(0).toUpperCase() + d.slice(1)) + '.').join(' ')
                + ` ${text(t('printer.repair_first'))}`;
            box.appendChild(caution);
        }
    }

    /* ---------- running it ---------- */
    async function run() {
        if (!api() || !chosen) return;
        if (guessed) { guessed = false; remember(); }      // checked against it: it is the one they mean
        const button = $('btnPrintCheck');
        button.disabled = true;
        const previous = button.textContent;
        button.textContent = t('printer.checking');
        try {
            const resin = chosen.technology === 'resin';
            const unit = parseFloat($('printerUnit').value) || 0;
            const result = await api().check_printability(
                chosen.id, chosen.technology,
                resin ? unit : 0, resin ? 0 : unit,
                parseFloat($('printerLayer').value) || 0,
                $('chkThorough').checked);
            if (result && result.stale) return;    // finished after its tab was left: tabs.js keeps it there
            if (!result || !result.success) {
                $('printResult').innerHTML =
                    `<div class="print-doubt">${text((result && result.error) || t('printer.check_failed'))}</div>`;
                return;
            }
            show(result.report);
        } catch (e) {
            $('printResult').innerHTML = `<div class="print-doubt">${text(e.message)}</div>`;
        } finally {
            button.textContent = previous;
            button.disabled = false;
        }
    }

    /* Choose a printer by id, both boxes following: one click on a My printers chip. */
    function choose(id, opts = {}) {
        const machine = machines.find(m => m.id === id);
        if (!machine) return false;
        $('printerMaker').value = machine.maker;
        fillModels(machine.maker);
        $('printerModel').value = id;
        select(id, opts);
        return true;
    }

    /* ---------- wiring ---------- */
    /* Read the list (again, after My printers changed). `opts.choose` picks a printer;
       otherwise the one chosen stays chosen, and if it was one of mine that has gone,
       the catalogue printer it was takes its place. Resolves true once shown. */
    async function load(opts = {}) {
        if (!api()) return false;
        let listed;
        try {
            listed = await api().list_printers();
        } catch (e) {
            return false;
        }
        if (!listed || !listed.success) return false;
        const before = chosen;
        machines = listed.machines || [];
        mineOrder = Array.isArray(listed.mine) ? listed.mine : [];
        try {
            document.dispatchEvent(new CustomEvent('meshwright:printer-list', { detail: { machines, mine: mineOrder } }));
        } catch (e) { console.warn('Telling My printers about the list:', e); }
        if (!machines.length) return false;
        fillMakers();

        let wanted = null;
        try { wanted = localStorage.getItem(REMEMBER); } catch (e) { /* no memory, no matter */ }
        // Failing a remembered choice, start on one of mine, then on a machine this PC's
        // slicer knows about: that is the one they are most likely to be printing on.
        const asked = { choose: opts.choose, current: before && !guessed && before.id,
            fallback: before && before.based_on, remembered: wanted };
        const id = ML() ? ML().startId(machines, asked)
            : (machines.find(m => m.id === wanted) || machines.find(m => m.installed) || machines[0]).id;
        choose(id, { keepReport: !!opts.keepReport, guess: !!ML() && ML().startIsGuess(machines, asked) });
        return true;
    }

    document.addEventListener('DOMContentLoaded', () => {
        $('printerMaker').addEventListener('change', () => {
            fillModels($('printerMaker').value);
            select($('printerModel').value);
        });
        $('printerModel').addEventListener('change', () => select($('printerModel').value));
        $('btnPrintCheck').addEventListener('click', run);
        ['printerUnit', 'printerLayer', 'chkThorough'].forEach(id => {
            if ($(id)) $(id).addEventListener('change', clear);
        });
        // The layer height also sets how often the filament changes (Colour printing).
        if ($('printerLayer')) $('printerLayer').addEventListener('change', announce);

        // Filaments it holds: − / + and the box between them, in Colour printing.
        if ($('colourHoldsField')) {
            $('btnHoldsLess').addEventListener('click', () => setHolds(holds() - 1));
            $('btnHoldsMore').addEventListener('click', () => setHolds(holds() + 1));
            $('btnHoldsReset').addEventListener('click', () => {
                if (chosen) setHolds(baseHolds(chosen) || 1);
                $('colourHolds').focus();
            });
            $('colourHolds').addEventListener('change', () => setHolds($('colourHolds').value));
            $('colourHolds').addEventListener('keydown', e => {
                if (e.key === 'Enter') { e.preventDefault(); setHolds($('colourHolds').value); }
            });
            $('btnColourPrinter').addEventListener('click', goToPrinter);
            renderHolds();
        }

        // The bridge object arrives before its functions: asked too early, the list stayed empty.
        const ready = setInterval(() => {
            if (api() && typeof api().list_printers === 'function') { clearInterval(ready); load(); }
        }, 300);
    });

    window.meshwrightPrinter = {
        clear,
        // Read the list again ({choose: id} picks one, {keepReport} keeps the answer shown).
        reload: load,
        // Choose a printer by id ('my|…' for one of mine); false when it is not listed.
        choose: id => choose(id),
        machines: () => machines.slice(),
        // The chosen machine and its tuning ({id, name, technology, colour_system,
        // filaments, filaments_max, layer_mm, nozzle_mm, pixel_um, holds, guessed}), or null before the list
        // arrives. `guessed`: shown to start with, but nobody has picked it.
        // 'meshwright:printer' on document says when any of it changes.
        current, setHolds, goTo: goToPrinter,
        // Each model tab keeps its own answer (tabs.js): taken when the tab is left,
        // put back when it is shown again (null clears the card).
        snapshot: () => shown,
        restore: report => { if (report && report.printer) show(report); else clear(); },
    };
})();
