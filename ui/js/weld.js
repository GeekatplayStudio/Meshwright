/*
 * Weld selected: attach a loose detail to the piece it belongs to, like a spot of
 * hot glue (engine/weld.py, through weld_pieces).
 *
 * An AI-made figure often arrives with an ear or a tassel as a separate piece sitting
 * a hair away from the body. Printed like that it falls off. The person selects the
 * detail and the body in Separate pieces, presses Weld selected (or right-clicks,
 * Weld together…), and a small panel asks the four things that matter: what to
 * attach to, whether to bridge the gap or move the detail closer first, how thick the
 * weld is, and how many spots.
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_weld_logic.cjs): which piece is attached to by default, the sizes for a
 * nozzle, what is sent, and the sentence that says what was done.
 *
 * Exposes window.meshwrightWeld = { logic, open, close, reset, selectionChanged }.
 */
(function () {
    'use strict';

    // engine/weld.py: min_diameter() is two nozzle widths (FDM_MIN_NOZZLES x
    // FRAGILE_MULTIPLE), default_diameter() half as much again; MAX_SPOTS 3. The
    // engine reads nozzle_mm 0..2 and diameter_mm 0..20 (anything outside is clamped).
    const DEFAULT_NOZZLE = 0.4;
    const MIN_NOZZLES = 2;
    const AUTO_MULTIPLE = 1.5;
    const MAX_NOZZLE = 2;
    const MAX_DIAMETER = 20;
    const MAX_SPOTS = 3;
    const MAX_BRIDGE_MM = 20;

    const round3 = v => Math.round(v * 1000) / 1000;
    const plural = (n, one, many) => `${n} ${Number(n) === 1 ? one : (many || `${one}s`)}`;

    const logic = {
        DEFAULT_NOZZLE, MAX_SPOTS, MAX_DIAMETER, MAX_BRIDGE_MM,

        /* A length as people read it: "1.2", "0.05", "12.5"; never "1.20" or "1.0". */
        mm(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            const a = Math.abs(v);
            const text = a > 0 && a < 0.1 ? v.toFixed(2) : v.toFixed(1);
            return text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
        },

        /* The nozzle of the printer chosen in Print check, as Cost and time reads it
           (the Nozzle box can have been changed by hand); 0 for resin, nothing chosen
           or a number that is not a nozzle. */
        nozzleOf(printer, boxValue) {
            if (!printer || printer.technology === 'resin') return 0;
            const v = parseFloat(boxValue);
            return Number.isFinite(v) && v > 0 && v <= MAX_NOZZLE ? v : 0;
        },

        /* The weld sizes for a nozzle (0: the common 0.4 mm), as the engine works them out. */
        sizes(nozzle) {
            const n = Number(nozzle) > 0 ? Number(nozzle) : DEFAULT_NOZZLE;
            const min = round3(n * MIN_NOZZLES);
            return { nozzle: n, min, auto: round3(min * AUTO_MULTIPLE), known: Number(nozzle) > 0 };
        },

        /* The label of the Automatic choice: "Automatic: 1.2 mm". */
        autoLabel(nozzle) {
            return `Automatic: ${logic.mm(logic.sizes(nozzle).auto)} mm`;
        },

        /* The line under Weld size: what the sizes are measured against, and the least. */
        sizeHint(nozzle, printerName, resin = false) {
            const s = logic.sizes(nozzle);
            const which = s.known
                ? `the ${logic.mm(s.nozzle)} mm nozzle${printerName ? ` of the ${printerName}` : ''} chosen in Print check`
                : resin
                    ? `a ${logic.mm(s.nozzle)} mm nozzle, which a resin printer makes easily too`
                    : `a ${logic.mm(s.nozzle)} mm nozzle; choose your printer in Print check to match yours`;
            return `Sized for ${which}. The thinnest weld that holds is ${logic.mm(s.min)} mm.`;
        },

        /* The pieces chosen, by number, each with what the engine counts it by. */
        chosen(selected, infoOf) {
            return [...(selected || [])].map(Number).filter(Number.isInteger).sort((a, b) => a - b)
                .map(index => {
                    const info = (infoOf && infoOf(index)) || {};
                    const size = Array.isArray(info.size_mm) && info.size_mm.length === 3
                        ? info.size_mm.reduce((a, v) => a * (Number(v) || 0), 1) : 0;
                    return { index, faces: Number(info.faces) || 0, size };
                });
        },

        /* The piece the others go onto when nobody says: the biggest selected, as the
           engine picks it (the largest box round it; then most triangles; then the lower
           number). A flat slab of twelve triangles is bigger than a finely meshed pin. */
        defaultTarget(selected, infoOf) {
            const list = logic.chosen(selected, infoOf);
            if (!list.length) return -1;
            const bigger = (p, best) => p.size > best.size || (p.size === best.size && p.faces > best.faces);
            return list.reduce((best, p) => (bigger(p, best) ? p : best)).index;
        },

        /* "Attach to": every selected piece, by number, the biggest said as such. */
        targetOptions(selected, infoOf) {
            const biggest = logic.defaultTarget(selected, infoOf);
            return logic.chosen(selected, infoOf).map(p => ({
                value: p.index,
                label: `Piece ${p.index + 1}${p.index === biggest ? ' (the biggest)' : ''}`,
            }));
        },

        /* The button beside Remove selected. */
        buttonLabel(count) {
            return count >= 2 ? `Weld ${count} selected` : 'Weld selected';
        },

        canWeld(count) {
            return Number(count) >= 2;
        },

        /* What the button and the right-click menu say when one piece is selected. */
        needsTwo() {
            return 'Select the loose detail and the piece it belongs to (Shift-click adds a piece), then weld.';
        },

        /* Check what the panel holds and put it as weld_pieces takes it:
           {ok, error, args: [indices, target, mode, diameter_mm, spots, nozzle_mm]}. */
        validate({ selected, target, mode = 'bridge', custom = false, size = '', spots = 1, nozzle = 0 } = {}) {
            const indices = [...(selected || [])].map(Number).filter(Number.isInteger).sort((a, b) => a - b);
            if (indices.length < 2) return { ok: false, error: logic.needsTwo() };
            const into = indices.includes(Number(target)) ? Number(target) : -1;
            const how = mode === 'move' ? 'move' : 'bridge';
            const count = Math.round(Number(spots));
            if (!(count >= 1 && count <= MAX_SPOTS)) {
                return { ok: false, error: `Choose 1, 2 or 3 weld spots.` };
            }
            const s = logic.sizes(nozzle);
            let diameter = 0;
            if (custom) {
                const text = String(size == null ? '' : size).trim().replace(',', '.');
                const v = Number(text);
                if (!text || !Number.isFinite(v) || v <= 0) {
                    return { ok: false, error: `Type the weld size in millimetres, such as ${logic.mm(s.auto)}, or choose Automatic.` };
                }
                if (v < s.min - 1e-9) {
                    return { ok: false, error: `A weld thinner than ${logic.mm(s.min)} mm would not hold with a `
                        + `${logic.mm(s.nozzle)} mm nozzle. Choose ${logic.mm(s.min)} mm or more.` };
                }
                if (v > MAX_DIAMETER) {
                    return { ok: false, error: `A weld can be at most ${MAX_DIAMETER} mm thick. Choose a smaller size.` };
                }
                diameter = v;
            }
            return { ok: true, error: '', args: [indices, into, how, diameter, count, s.known ? s.nozzle : 0] };
        },

        /* An engine refusal that "Move it closer" would get round, asked in Bridge mode. */
        suggestsMove(error, mode) {
            return mode !== 'move' && /move (it )?closer/i.test(String(error || ''));
        },

        /* "1.1 mm" or "1.1 to 1.3 mm" for the spots of one piece. */
        span(values) {
            const list = values.map(Number).filter(Number.isFinite);
            if (!list.length) return '?';
            const lo = Math.min(...list), hi = Math.max(...list);
            return logic.mm(lo) === logic.mm(hi) ? `${logic.mm(lo)} mm` : `${logic.mm(lo)} to ${logic.mm(hi)} mm`;
        },

        /* One sentence per welded piece: "Piece 2 welded to piece 1: 1 weld, 1.1 mm wide,
           0.5 mm long." With "moved 2.3 mm closer first" when it was. */
        pieceSentence(entry, into) {
            const made = (entry && entry.spots) || [];
            const who = `Piece ${Number(entry.piece) + 1} welded to piece ${Number(into) + 1}`;
            const moved = Number(entry.moved_mm) > 0 ? ` It was moved ${logic.mm(entry.moved_mm)} mm closer first.` : '';
            if (!made.length) return `${who}.${moved}`;
            return `${who}: ${plural(made.length, 'weld')}, ${logic.span(made.map(s => s.width_mm))} wide, `
                + `${logic.span(made.map(s => s.length_mm))} long.${moved}`;
        },

        /* What the result says, in parts the page lays out:
           {lines, skipped, notes, warnings, status, kind, onePiece}. */
        summary(res) {
            const weld = (res && res.weld) || {};
            const into = Number(weld.into);
            const pieces = Array.isArray(weld.pieces) ? weld.pieces : [];
            const lines = pieces.map(p => logic.pieceSentence(p, into));
            const skipped = [];
            const warnings = [];
            for (const p of pieces) {
                for (const why of p.skipped || []) {
                    const said = `Piece ${Number(p.piece) + 1}: ${why}`;
                    if (!skipped.includes(said)) skipped.push(said);
                }
                if (p.seam_closed === false) {
                    warnings.push(`The weld on piece ${Number(p.piece) + 1} did not close all round, so the model `
                        + 'may not be a closed solid there. Run Repair before printing.');
                }
            }
            const notes = (Array.isArray(weld.notes) ? weld.notes : []).map(String);
            // As the piece list decides it (app.js renderShells): no list, or one piece.
            const onePiece = !Array.isArray(res && res.shells) || res.shells.length < 2;
            const status = pieces.length === 1 ? lines[0]
                : `${plural(pieces.length, 'piece')} welded to piece ${into + 1}.`;
            return {
                lines, skipped, notes, warnings, onePiece, status,
                kind: notes.length || warnings.length ? 'warn' : 'ok',
            };
        },

        /* Where the welds are, in the shape every finding uses, so it can be shown
           on the model with viewer.highlight (null when nothing was built). */
        location(weld) {
            const points = [];
            for (const p of (weld && weld.pieces) || []) {
                for (const s of p.spots || []) {
                    if (Array.isArray(s.at) && s.at.length === 3 && s.at.every(Number.isFinite)) points.push(s.at.map(Number));
                }
            }
            if (!points.length) return null;
            const centre = [0, 1, 2].map(k => points.reduce((sum, q) => sum + q[k], 0) / points.length);
            const far = Math.max(...points.map(q => Math.hypot(q[0] - centre[0], q[1] - centre[1], q[2] - centre[2])));
            const widest = Math.max(...((weld.pieces || []).flatMap(p => (p.spots || []).map(s => Number(s.width_mm) || 0))), 0);
            return {
                points, total: points.length,
                center: centre.map(v => Math.round(v * 100) / 100),
                extent: Math.round(Math.max(far * 2, widest) * 100) / 100,
            };
        },
    };

    /* ================================================================ the page */
    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const pieces = () => app().pieces || null;
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);

    let target = -1;          // what the person chose in Attach to, kept while it stays selected
    let busy = false;
    let checking = false;     // the "Checking the welded model" toast is up

    /* The engine's weld job ends once the weld is built, and its toast says Finished;
       on a five-million-face model the model is then measured again and redrawn for
       another half a minute. Until the answer is here, that is said too, so the
       window never looks done while it is still working. */
    function startChecking() {
        if (checking || !app().toast) return;
        checking = true;
        app().toast('weld-after', {
            kind: 'busy', sticky: true, title: 'Checking the welded model',
            body: 'Measuring it again and redrawing the view. A large model takes a little while.',
        });
        // After app.js has finished with the job's own "done", which takes the class off.
        setTimeout(() => { if (checking) document.body.classList.add('working'); }, 0);
    }

    function stopChecking() {
        if (!checking) return;
        checking = false;
        if (app().dismissToast) app().dismissToast('weld-after');
        document.body.classList.remove('working');
    }

    const el = (tag, cls, text) => {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text != null) node.textContent = text;
        return node;
    };

    function printer() {
        return window.meshwrightPrinter && window.meshwrightPrinter.current ? window.meshwrightPrinter.current() : null;
    }

    function nozzle() {
        return logic.nozzleOf(printer(), $('printerUnit') ? $('printerUnit').value : '');
    }

    const isOpen = () => !!$('weldPanel') && !$('weldPanel').classList.contains('hidden');
    const mode = () => (document.querySelector('input[name="weldHow"]:checked') || {}).value || 'bridge';
    const custom = () => !!($('weldSizeOwn') && $('weldSizeOwn').checked);
    const spots = () => {
        const on = document.querySelector('#weldSpots button.active');
        return Number(on && on.dataset.spots) || 1;
    };

    function form() {
        const sel = pieces() ? pieces().selected() : new Set();
        return {
            selected: sel, target: Number($('weldTarget').value), mode: mode(), custom: custom(),
            size: $('weldSize').value, spots: spots(), nozzle: nozzle(),
        };
    }

    /* The words that follow the nozzle: Automatic's size and the least that holds. */
    function renderSizes() {
        const n = nozzle();
        const p = printer();
        $('weldSizeAutoText').textContent = logic.autoLabel(n);
        $('weldSizeHint').textContent = logic.sizeHint(n, p && p.name, !!p && p.technology === 'resin');
        const s = logic.sizes(n);
        $('weldSize').min = String(s.min);
        $('weldSize').placeholder = logic.mm(s.auto);
        // Not disabled: clicking into the box is how most people will choose My own.
        $('weldSize').classList.toggle('off', !custom());
    }

    /* Attach to: rebuilt only when the selection really changed, so a choice being made
       is never swept away under the pointer. */
    function renderTargets() {
        const box = $('weldTarget');
        const sel = pieces() ? pieces().selected() : new Set();
        const info = i => (pieces() ? pieces().info(i) : null);
        const options = logic.targetOptions(sel, info);
        const key = options.map(o => `${o.value}:${o.label}`).join('|');
        if (box.dataset.key !== key) {
            box.innerHTML = '';
            for (const o of options) box.appendChild(Object.assign(el('option', null, o.label), { value: String(o.value) }));
            box.dataset.key = key;
        }
        if (!options.some(o => o.value === target)) target = logic.defaultTarget(sel, info);
        box.value = String(target);
        box.title = box.selectedOptions[0] ? box.selectedOptions[0].textContent : '';
    }

    function check() {
        const v = logic.validate(form());
        const line = $('weldProblem');
        // Only a size typed wrong is said while typing; the rest is said on Weld.
        const sizeWrong = !v.ok && custom();
        line.textContent = sizeWrong ? v.error : '';
        line.classList.toggle('hidden', !sizeWrong);
        $('btnWeldGo').disabled = busy || !v.ok;
        return v;
    }

    function clearError() {
        $('weldError').innerHTML = '';
        $('weldError').classList.add('hidden');
    }

    function showError(message, how) {
        const box = $('weldError');
        box.innerHTML = '';
        box.appendChild(el('span', null, message));
        if (logic.suggestsMove(message, how)) {
            const b = el('button', 'btn small', 'Switch to Move it closer');
            b.type = 'button';
            b.addEventListener('click', () => {
                $('weldHowMove').checked = true;
                clearError();
                check();
                $('btnWeldGo').focus();
            });
            box.appendChild(el('div', 'weld-error-act')).appendChild(b);
        }
        box.classList.remove('hidden');
    }

    function open() {
        const sel = pieces() ? pieces().selected() : new Set();
        if (!logic.canWeld(sel.size)) { setStatus(logic.needsTwo(), 'error', 6000); return; }
        clearResult();
        target = -1;
        clearError();
        // A size typed for an earlier weld is not offered again unless it is in use.
        if (!custom()) $('weldSize').value = '';
        renderTargets();
        renderSizes();
        check();
        $('weldPanel').classList.remove('hidden');
        $('btnShellsWeld').classList.add('active');
        if (window.meshwrightPanel) window.meshwrightPanel.reveal($('weldPanel'));
        $('weldPanel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        setTimeout(() => $('weldTarget').focus({ preventScroll: true }), 50);
    }

    function close() {
        if (!$('weldPanel')) return;
        $('weldPanel').classList.add('hidden');
        $('btnShellsWeld').classList.remove('active');
        clearError();
    }

    /* A new set of pieces (any model result, a tab shown again): nothing said about
       the last one still applies. Called by app.js before it draws the list. */
    function reset() {
        // Also while a weld runs: then another tab has come on screen, and the panel
        // was about that tab's pieces. The weld's own answer is drawn after busy ends.
        close();
        clearResult();
    }

    function clearResult() {
        const box = $('weldResult');
        if (!box) return;
        box.innerHTML = '';
        box.classList.add('hidden');
        const card = $('cardShells');
        if (card && card.classList.contains('one-piece')) {
            card.classList.remove('one-piece');
            card.classList.add('hidden');
        }
    }

    /* The selection moved (a click in the view, the list, the right-click menu). */
    function selectionChanged() {
        if (!$('weldPanel')) return;
        const n = pieces() ? pieces().selected().size : 0;
        if (!isOpen()) return;
        if (!logic.canWeld(n)) { close(); return; }
        renderTargets();
        check();
    }

    function wallsButton() {
        const b = el('button', 'btn wide', 'Check and thicken thin walls');
        b.type = 'button';
        b.title = 'Opens Wall thickness, measures the walls and offers to thicken the thin ones';
        b.addEventListener('click', () => {
            if (window.meshwrightPanel) window.meshwrightPanel.reveal($('wallResult'));
            const card = $('cardWalls');
            if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
            // Two lines of the nozzle, as Print check's own button sets it.
            const n = nozzle();
            if (n > 0 && $('colourMinWall')) $('colourMinWall').value = logic.mm(logic.sizes(n).min);
            if (window.meshwrightColour && window.meshwrightColour.checkWalls) window.meshwrightColour.checkWalls();
        });
        return b;
    }

    function showResult(res, said) {
        const box = $('weldResult');
        box.innerHTML = '';
        for (const line of said.lines) box.appendChild(el('div', 'weld-line', line));
        if (said.onePiece) box.appendChild(el('div', 'weld-line muted', 'The model is one piece now. Undo takes the weld off.'));
        else box.appendChild(el('div', 'weld-line muted', 'Undo takes the weld off.'));
        for (const why of said.skipped) box.appendChild(el('div', 'weld-skip', why));
        for (const warn of said.warnings.concat(said.notes)) {
            const note = el('div', 'print-doubt weld-note');
            note.appendChild(el('strong', null, 'Check this. '));
            note.appendChild(document.createTextNode(warn));
            box.appendChild(note);
        }
        if (said.notes.length) box.appendChild(wallsButton());
        const where = logic.location(res.weld);
        if (where && window.viewer) {
            const b = el('button', 'btn wide', where.total === 1 ? 'Show the weld' : `Show the ${where.total} welds`);
            b.type = 'button';
            b.addEventListener('click', () => {
                const on = b.classList.toggle('active');
                if (on) window.viewer.highlight(where); else window.viewer.clearHighlight();
            });
            box.appendChild(b);
        }
        box.classList.remove('hidden');

        // Welded down to one piece, the list has nothing left to show; the card stays
        // for what was done, without the list or its buttons.
        const card = $('cardShells');
        if (card.classList.contains('hidden')) {
            card.classList.add('one-piece');
            card.classList.remove('hidden');
        }
        if (window.meshwrightPanel) window.meshwrightPanel.reveal(box);
        box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    async function weld() {
        if (busy || !api()) return;
        const v = check();
        if (!v.ok) { showError(v.error, mode()); return; }
        const [indices, into, how] = v.args;
        clearError();
        busy = true;
        const go = $('btnWeldGo');
        go.disabled = true;
        go.textContent = 'Welding…';
        const details = indices.length - 1;
        const onto = into >= 0 ? into : logic.defaultTarget(new Set(indices), i => (pieces() ? pieces().info(i) : null));
        setStatus(`Welding ${plural(details, 'piece')} to piece ${onto + 1}…`);
        let res = null;
        try {
            res = await api().weld_pieces(...v.args);
        } catch (e) {
            res = { success: false, error: `Welding stopped: ${e.message}. Nothing was changed.` };
        } finally {
            busy = false;
            stopChecking();
            go.textContent = 'Weld';
        }
        if (res && res.stale) { setStatus('', 'ok'); close(); return; }   // finished after its tab was left: tabs.js keeps it there
        if (!res || !res.success) {
            const why = (res && res.error) || 'Welding did not work. Nothing was changed.';
            setStatus(why, 'error', 9000);
            if (isOpen()) { showError(why, how); check(); }
            return;
        }
        if (res.unchanged) { setStatus('Nothing to change', 'ok', 2500); close(); return; }
        if (app().showModel && !app().showModel(res)) return;      // its tab is not on screen any more
        const said = logic.summary(res);
        close();
        showResult(res, said);
        setStatus(said.status, said.kind === 'warn' ? 'rejected' : 'ok', said.kind === 'warn' ? 8000 : 5000);
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('weldPanel')) return;
        $('btnShellsWeld').addEventListener('click', () => (isOpen() ? close() : open()));
        $('btnWeldCancel').addEventListener('click', close);
        $('btnWeldGo').addEventListener('click', weld);
        $('weldTarget').addEventListener('change', () => {
            target = Number($('weldTarget').value);
            $('weldTarget').title = $('weldTarget').selectedOptions[0] ? $('weldTarget').selectedOptions[0].textContent : '';
        });
        document.querySelectorAll('input[name="weldHow"]').forEach(r => r.addEventListener('change', () => { clearError(); check(); }));
        document.querySelectorAll('input[name="weldSizeKind"]').forEach(r => r.addEventListener('change', () => {
            renderSizes();
            if (custom()) {
                if (!$('weldSize').value) $('weldSize').value = logic.mm(logic.sizes(nozzle()).auto);
                $('weldSize').focus();
                $('weldSize').select();
            }
            check();
        }));
        $('weldSize').addEventListener('focus', () => {
            if (custom()) return;
            $('weldSizeOwn').checked = true;
            if (!$('weldSize').value) $('weldSize').value = logic.mm(logic.sizes(nozzle()).auto);
            renderSizes();
            check();
        });
        $('weldSize').addEventListener('input', check);
        $('weldSize').addEventListener('keydown', e => {
            if (e.key === 'Enter') { e.preventDefault(); weld(); }
        });
        $('weldSpots').addEventListener('click', e => {
            const b = e.target.closest('button[data-spots]');
            if (!b) return;
            $('weldSpots').querySelectorAll('button').forEach(x => {
                x.classList.toggle('active', x === b);
                x.setAttribute('aria-checked', x === b ? 'true' : 'false');
            });
            check();
        });
        $('weldPanel').addEventListener('keydown', e => {
            if (e.key === 'Escape') { e.stopPropagation(); close(); }
        });
        document.addEventListener('meshwright:progress', e => {
            const ev = (e && e.detail) || {};
            if (busy && ev.operation === 'weld_pieces' && ev.state === 'done') startChecking();
        });
        // The nozzle can change while the panel is open (Print check).
        document.addEventListener('meshwright:printer', () => { if (isOpen()) { renderSizes(); check(); } });
        if ($('printerUnit')) $('printerUnit').addEventListener('change', () => { if (isOpen()) { renderSizes(); check(); } });
    });

    window.meshwrightWeld = { logic, open, close, reset, selectionChanged };
})();
