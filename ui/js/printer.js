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

    let machines = [];
    let chosen = null;

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const num = n => Number(n).toLocaleString();

    /* ---------- choosing a machine ---------- */
    function fillMakers() {
        const makers = [...new Set(machines.map(m => m.maker))].sort((a, b) => a.localeCompare(b));
        $('printerMaker').innerHTML = makers.map(m => `<option value="${text(m)}">${text(m)}</option>`).join('');
    }

    function fillModels(maker) {
        const mine = machines.filter(m => m.maker === maker);
        // A machine your own slicer knows about is almost certainly the one you print
        // on, so it is worth saying which those are rather than marking them cryptically.
        $('printerModel').innerHTML = mine.map(m =>
            `<option value="${text(m.id)}">${text(m.model)}${m.installed ? ' — on this PC' : ''}</option>`).join('');
    }

    function describe(machine) {
        if (!machine) return '–';
        if (machine.technology === 'resin') {
            const pitch = machine.pixel_um;
            return `${machine.resolution[0]} × ${machine.resolution[1]} screen · ${pitch} µm per pixel`
                + ` · finest detail about ${(pitch * 2 / 1000).toFixed(3)} mm`
                + ` · plate ${machine.build_mm.join(' × ')} mm`;
        }
        const system = FL() ? FL().describeSystem(machine) : '';
        return `${machine.nozzle_mm} mm nozzle · finest detail about ${machine.nozzle_mm.toFixed(2)} mm`
            + ` · plate ${machine.build_mm.join(' × ')} mm` + (system ? ` · ${system}` : '');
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
            colour_system: chosen.technology === 'resin' ? null : (chosen.colour_system || null),
            filaments: baseHolds(chosen),
            filaments_max: Number(chosen.filaments_max) || null,
            layer_mm: layer(),
            holds: holds(),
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
            : 'No printer chosen yet.';
        $('btnColourPrinter').textContent = now ? 'Change printer' : 'Choose printer';
        $('colourHoldsRow').classList.toggle('hidden', !now || resin);
        $('colourHoldsResin').classList.toggle('hidden', !resin);
        if (!now) {
            $('colourHoldsHint').textContent = 'Choose the printer in Print check to see how many filaments it holds.';
            return;
        }
        if (resin) { $('colourHoldsHint').textContent = ''; return; }
        const box = $('colourHolds');
        if (document.activeElement !== box || Number(box.value) !== now.holds) box.value = now.holds;
        $('btnHoldsLess').disabled = now.holds <= 1;
        $('btnHoldsMore').disabled = now.holds >= (FL() ? FL().MAX_HOLDS : 64);
        const changed = now.holds !== now.filaments;
        $('btnHoldsReset').classList.toggle('hidden', !changed);
        $('btnHoldsReset').textContent = `Reset to ${now.filaments}`;
        $('btnHoldsReset').title = `Back to what the ${now.name} holds as sold`;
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

    function select(id) {
        const before = chosen;
        chosen = machines.find(m => m.id === id) || null;
        // An answer about another printer is not an answer about this one.
        if (before && chosen !== before) clear();
        nameInTitle($('printerMaker'));
        nameInTitle($('printerModel'));
        $('printerSpec').textContent = describe(chosen);
        if (!chosen) { renderHolds(); announce(); return; }
        const resin = chosen.technology === 'resin';
        $('printerUnitLabel').textContent = resin ? 'Pixel (µm)' : 'Nozzle (mm)';
        $('printerUnit').value = resin ? chosen.pixel_um : chosen.nozzle_mm;
        $('printerUnit').step = resin ? 0.5 : 0.05;
        $('printerLayer').value = chosen.layer_mm;
        try { localStorage.setItem(REMEMBER, id); } catch (e) { /* a preference, not a requirement */ }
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
        lines.push(`<p class="hint">Measured against ${text(printer.name)} — ${text(printer.basis)},`
            + ` so the finest thing it can make is about ${printer.min_feature_mm.toFixed(3)} mm.</p>`);

        if (report.wall) {
            lines.push(`<dl class="stats"><dt>Thinnest wall</dt><dd>${report.wall.thinnest_mm.toFixed(3)} mm</dd>`
                + `<dt>Typical wall</dt><dd>${report.wall.median_mm.toFixed(2)} mm</dd></dl>`);
        }

        if (!report.issues.length) {
            lines.push('<p class="hint">Every detail in this model is larger than this printer\'s '
                + 'smallest feature. Nothing will be lost.</p>');
        }

        box.innerHTML = lines.join('');

        // The faults themselves, each one able to point at itself on the model.
        const list = document.createElement('ul');
        list.className = 'issues print-issues';
        for (const issue of report.issues) {
            const item = document.createElement('li');
            item.className = issue.severity;
            const where = issue.location
                ? `<div class="loc">${num(issue.location.total)} spot${issue.location.total === 1 ? '' : 's'}`
                  + ` · region ≈ ${issue.location.extent} mm · click to show them</div>`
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
            fix.textContent = 'Check and thicken thin walls';
            fix.title = 'Opens Wall thickness, measures the walls and offers to thicken the thin ones';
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
            const tall = report.suggested_height_mm ? ` — about ${report.suggested_height_mm} mm tall` : '';
            note.innerHTML = fits === false
                ? `Every detail would survive at <strong>${report.suggested_scale}×</strong> this size`
                  + `${tall}, but that is larger than this printer's plate.`
                : `Printed at <strong>${report.suggested_scale}×</strong> this size${tall}, every detail `
                  + `would survive. Nothing has been changed — that is a size to print at, not an edit.`;
            box.appendChild(note);
        }

        // Anything unconfirmed is said plainly, beside the numbers it applies to.
        if (report.doubts && report.doubts.length) {
            const caution = document.createElement('div');
            caution.className = 'print-doubt';
            caution.innerHTML = '<strong>Not confirmed.</strong> '
                + report.doubts.map(d => text(d.charAt(0).toUpperCase() + d.slice(1)) + '.').join(' ')
                + ' Repairing the model first makes this check exact.';
            box.appendChild(caution);
        }
    }

    /* ---------- running it ---------- */
    async function run() {
        if (!api() || !chosen) return;
        const button = $('btnPrintCheck');
        button.disabled = true;
        const previous = button.textContent;
        button.textContent = 'Checking…';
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
                    `<div class="print-doubt">${text((result && result.error) || 'The check could not be made.')}</div>`;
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

    /* ---------- wiring ---------- */
    async function load() {
        if (!api()) return;
        let listed;
        try {
            listed = await api().list_printers();
        } catch (e) {
            return;
        }
        if (!listed || !listed.success) return;
        machines = listed.machines || [];
        if (!machines.length) return;
        fillMakers();

        let wanted = null;
        try { wanted = localStorage.getItem(REMEMBER); } catch (e) { /* no memory, no matter */ }
        // Failing a remembered choice, start on a machine this PC's slicer knows
        // about: that is the one they are most likely to be printing on.
        const start = machines.find(m => m.id === wanted)
            || machines.find(m => m.installed)
            || machines[0];
        $('printerMaker').value = start.maker;
        fillModels(start.maker);
        $('printerModel').value = start.id;
        select(start.id);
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

        const ready = setInterval(() => {
            if (api()) { clearInterval(ready); load(); }
        }, 300);
    });

    window.meshwrightPrinter = {
        clear, reload: load,
        // The chosen machine and its tuning ({id, name, technology, colour_system,
        // filaments, filaments_max, layer_mm, holds}), or null before the list arrives.
        // 'meshwright:printer' on document says when any of it changes.
        current, setHolds, goTo: goToPrinter,
        // Each model tab keeps its own answer (tabs.js): taken when the tab is left,
        // put back when it is shown again (null clears the card).
        snapshot: () => shown,
        restore: report => { if (report && report.printer) show(report); else clear(); },
    };
})();
