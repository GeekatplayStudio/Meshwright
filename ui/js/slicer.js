/*
 * Open in slicer, in the Export file card: save a copy and start the slicer with it.
 *
 * Meshwright is the step before the slicer, so the last thing most people do is
 * open what they made in Bambu Studio, Orca Slicer or CHITUBOX. The engine finds
 * the slicers on this PC, saves a copy in its own "For slicer" folder (a painted
 * 3MF for a filament slicer, an STL for a resin one) and starts the program with it.
 * This card offers the ones found, picks a sensible one, and says what happened.
 *
 * Exposes window.meshwrightSlicer = { reload }.
 */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const FL = () => (window.meshwrightFilaments && window.meshwrightFilaments.logic) || null;
    const REMEMBER = 'meshwright.slicer';
    const MISSING = 'This copy of Meshwright cannot open slicers yet: its desktop part is older than this '
        + 'window. Close Meshwright and run install.bat again to bring both up to date.';

    let slicers = [];
    let loaded = false;       // the list has been asked for and came back
    let busy = false;
    let lastKind = null;      // the kind of slicer the default was last chosen for

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    function remembered() {
        try { return localStorage.getItem(REMEMBER) || ''; } catch { return ''; }
    }

    /* What kind of slicer the work in hand wants: resin for a resin printer, filament
       for a filament printer or a painted model, '' when nothing says. */
    function kindWanted() {
        const printer = window.meshwrightPrinter && window.meshwrightPrinter.current
            ? window.meshwrightPrinter.current() : null;
        const painted = !!(window.meshwrightColour && window.meshwrightColour.painted && window.meshwrightColour.painted());
        const logic = FL();
        return logic ? logic.slicerKind({ technology: printer ? printer.technology : '', painted })
            : (printer && printer.technology === 'resin' ? 'resin' : 'fdm');
    }

    function label(s) {
        return FL() ? FL().slicerLabel(s) : (s.kind === 'resin' ? `${s.name} (resin)` : s.name);
    }

    function choose(id) {
        const box = $('selSlicer');
        if (id && [...box.options].some(o => o.value === id)) box.value = id;
        box.title = box.selectedOptions[0] ? box.selectedOptions[0].textContent : '';
    }

    /* Offer the right kind again when what is wanted changes (a resin printer chosen,
       the model painted), but leave a choice made by hand alone otherwise. */
    function pickDefault(force) {
        const kind = kindWanted();
        if (!force && kind === lastKind) return;
        lastKind = kind;
        const id = FL() ? FL().pickSlicer(slicers, { remembered: remembered(), kind })
            : (slicers[0] ? slicers[0].id : '');
        choose(id);
    }

    function fill() {
        const box = $('selSlicer');
        box.innerHTML = slicers.map(s => `<option value="${text(s.id)}">${text(label(s))}</option>`).join('');
        $('slicerRow').classList.toggle('hidden', loaded && !slicers.length);
        if (!loaded) {
            $('slicerHint').textContent = 'Looking for slicers on this PC…';
        } else if (!slicers.length) {
            $('slicerHint').textContent = 'No slicer found on this PC. Export the file, then open it in your slicer.';
        } else {
            $('slicerHint').textContent = 'Saves a copy and opens it in the slicer: a painted 3MF for a filament '
                + 'slicer, an STL for a resin one. Export is still the way to keep a file of your own.';
        }
        pickDefault(true);
        updateButton();
    }

    function updateButton() {
        const exportButton = $('btnExport');
        const noModel = !app().hasModel || !exportButton;
        const button = $('btnOpenSlicer');
        button.disabled = busy || noModel || !slicers.length || !$('selSlicer').value;
        $('selSlicer').disabled = busy || !slicers.length;
        button.title = noModel ? 'Open a model first.' : '';
        $('btnSlicerRescan').disabled = busy;
    }

    function showError(message) {
        $('slicerError').innerHTML = message ? `<div class="ring-note">${text(message)}</div>` : '';
    }

    /* One line on a full-colour copy: how it mixes, and where the slicer steps are. */
    function fullLine(res) {
        const n = Array.isArray(res.colours) ? res.colours.length : 0;
        const how = { mixed: 'as Bambu Studio mixed filaments', prusa: 'as PrusaSlicer mixed extruders',
            bands: 'in layer bands', dither: 'in dithered patches' }[res.method] || 'for mixing';
        return `Saved in full colour ${how}${n ? ` (${n} colours)` : ''}. The steps to take in the slicer are `
            + 'under Colour printing, Full colour.';
    }

    function showStatus(message, path) {
        const line = $('slicerStatus');
        line.textContent = message || '';
        line.title = path || '';
        line.classList.toggle('hidden', !message);
    }

    async function load() {
        const fn = bridge('list_slicers');
        if (!fn) {
            loaded = true;
            slicers = [];
            fill();
            if (api()) $('slicerHint').textContent = MISSING;
            return;
        }
        loaded = false;
        fill();
        let res;
        try {
            res = await fn();
        } catch (e) {
            res = { success: false, error: e && e.message ? e.message : String(e) };
        }
        loaded = true;
        if (!res || res.stale) { slicers = []; fill(); return; }
        if (!res.success) {
            slicers = [];
            fill();
            showError(`${res.error || 'The slicers could not be looked for.'} Use Export file and open the file in your slicer.`);
            return;
        }
        showError('');
        slicers = (Array.isArray(res.slicers) ? res.slicers : []).filter(s => s && s.id);
        fill();
    }

    async function open() {
        const fn = bridge('open_in_slicer');
        if (!fn) { showError(MISSING); return; }
        const id = $('selSlicer').value;
        const slicer = slicers.find(s => s.id === id);
        if (!slicer || busy) return;
        busy = true;
        showError('');
        showStatus('');
        const button = $('btnOpenSlicer');
        const was = button.textContent;
        button.textContent = 'Saving a copy…';
        updateButton();
        if (app().setStatus) app().setStatus(`Saving a copy for ${slicer.name}…`);
        try {
            // A full-colour paint is saved for mixing, with the settings chosen under Export full colour.
            const colour = window.meshwrightColour;
            const full = colour && colour.fullForSlicer ? colour.fullForSlicer() : null;
            const res = await fn(id, $('selUnit').value, $('chkAlign').checked, full);
            if (res && res.stale) return;      // finished after its tab was left: tabs.js says so
            if (!res || !res.success) {
                showError((res && res.error) || `${slicer.name} could not be opened. Use Export file and open the file yourself.`);
                if (app().setStatus) app().setStatus('Open in slicer: that did not work, see the Export card for why', 'error', 5000);
                return;
            }
            const name = (res.slicer && res.slicer.name) || slicer.name;
            const mixed = res.full_colour;
            if (mixed && colour && colour.slicerSaved) colour.slicerSaved(mixed);
            // What else to know: how the colours went, or that they did not go at all.
            const more = mixed ? ` ${fullLine(mixed)}` : (res.colour_note ? ` ${res.colour_note}` : '');
            if (res.started) {
                showStatus(`Opened in ${name}.${more}`, res.path);
                if (app().setStatus) app().setStatus(`Opened in ${name}`, 'ok', 4000);
            } else {
                showStatus(`Saved for the slicer: ${res.path}${more}`, res.path);
                if (app().setStatus) app().setStatus('Saved a copy for the slicer', 'ok', 4000);
            }
            if (res.result && app().exportWarnings) app().exportWarnings(res.result);
            if (app().platesNote) app().platesNote(res.plates_note || '');   // clears an earlier note too
        } catch (e) {
            showError(`${slicer.name} could not be opened: ${e && e.message ? e.message : e}. `
                + 'Use Export file and open the file yourself.');
        } finally {
            busy = false;
            button.textContent = was;
            updateButton();
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('slicerOpen')) return;
        $('selSlicer').addEventListener('change', () => {
            try { localStorage.setItem(REMEMBER, $('selSlicer').value); } catch { /* a preference, not a requirement */ }
            choose($('selSlicer').value);
            showStatus('');
            updateButton();
        });
        $('btnOpenSlicer').addEventListener('click', open);
        $('btnSlicerRescan').addEventListener('click', () => { showStatus(''); showError(''); load(); });

        // Same rule as Export: a model to save. app.js switches the Export button on and
        // off with the model, so this one follows it.
        const exportButton = $('btnExport');
        if (exportButton) {
            new MutationObserver(updateButton).observe(exportButton, { attributes: true, attributeFilter: ['disabled'] });
        }
        // A resin printer wants a resin slicer.
        document.addEventListener('meshwright:printer', () => { if (slicers.length) pickDefault(false); });
        fill();

        // The bridge object arrives before its functions: wait for one every build has.
        const ready = setInterval(() => {
            if (bridge('list_printers') || bridge('list_slicers')) {
                clearInterval(ready);
                load();
            }
        }, 300);
    });

    window.meshwrightSlicer = {
        reload: load,
        // The model was painted or its paint taken off: a filament slicer may be wanted now.
        follow: () => { if (slicers.length) pickDefault(false); updateButton(); },
    };
})();
