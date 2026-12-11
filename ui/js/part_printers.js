/*
 * A printer for each part, in Export file: a model cut into parts printed on several
 * machines (the face on a resin printer for its detail, the body on a filament printer
 * for its size). Each part gets a printer, and one Save writes one file per printer
 * (export_by_printer, engine/part_printers.py): a 3MF for a filament printer, each part
 * its own object with its colours, and an STL for a resin printer.
 *
 * The parts are the engine's (parts_overview): the model's pieces grouped where their
 * boxes touch, numbered as listed here, with a `key` naming the list so a save for an
 * older list is refused. The section shows only when a model is open and it has two
 * parts or more; it follows the model by watching #stateBadge, as compare.js does.
 *
 * The printers are Print check's (meshwrightPrinter): My printers first, then every
 * printer by maker. A part nobody has chosen a printer for follows the one chosen in
 * Print check, or says "Choose a printer…" when there is none; one chosen here stays
 * chosen for that list of parts (the same key), in that tab, and is forgotten after.
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_part_printers_logic.cjs).
 *
 * Exposes window.meshwrightPartPrinters = { logic, refresh }.
 */
(function () {
    'use strict';

    const MAX_PARTS = 64;              // engine/part_printers.py MAX_PARTS
    const PREFIX = 'my|';
    const HEADING = 'My printers';     // the maker the engine gives My printers
    const UNITS = ['mm', 'cm', 'in'];

    const isMine = m => !!m && (typeof m === 'string'
        ? m.toLowerCase().startsWith(PREFIX)
        : (m.mine === true || String(m.id || '').toLowerCase().startsWith(PREFIX)));
    const plural = (n, one, many) => `${n} ${Number(n) === 1 ? one : (many || `${one}s`)}`;

    const logic = {
        MAX_PARTS, HEADING,

        /* A printer as the list calls it: one of mine by its nickname, others by maker
           and model ("Creality K1", not "Creality Creality K1"). */
        nameOf(machine) {
            if (!machine) return '';
            const maker = String(machine.maker || '').trim();
            const model = String(machine.model || '').trim();
            if (isMine(machine)) return model || String(machine.id || '');
            if (maker && model.toLowerCase().startsWith(maker.toLowerCase())) return model;
            return `${maker} ${model}`.trim() || String(machine.id || '');
        },

        /* Mine, in the order they are kept (list_printers `mine`), else as listed. */
        mine(machines, order) {
            const list = (machines || []).filter(m => isMine(m));
            if (!Array.isArray(order) || !order.length) return list;
            const at = id => { const i = order.indexOf(id); return i < 0 ? order.length : i; };
            return list.map((m, i) => [m, i]).sort((a, b) => (at(a[0].id) - at(b[0].id)) || (a[1] - b[1])).map(p => p[0]);
        },

        /* What each part's printer box lists: My printers first, then every other
           printer grouped by maker, A to Z. [{group, options: [{value, label}]}] */
        options(machines, order) {
            const groups = [];
            const mine = logic.mine(machines, order);
            if (mine.length) {
                groups.push({ group: `★ ${HEADING}`, options: mine.map(m => ({
                    value: m.id, label: `${logic.nameOf(m)}${m.technology === 'resin' ? ' (resin)' : ''}` })) });
            }
            const byMaker = new Map();
            for (const m of machines || []) {
                if (isMine(m)) continue;
                const maker = String(m.maker || 'Other');
                if (!byMaker.has(maker)) byMaker.set(maker, []);
                byMaker.get(maker).push({ value: m.id,
                    label: `${String(m.model || m.id)}${m.technology === 'resin' ? ' (resin)' : ''}${m.installed ? ' (on this PC)' : ''}` });
            }
            [...byMaker.keys()].sort((a, b) => a.localeCompare(b))
                .forEach(maker => groups.push({ group: maker, options: byMaker.get(maker) }));
            return groups;
        },

        /* The printer for each part: the one chosen for it here when it is still listed,
           otherwise the one chosen in Print check. '' (the box says "Choose a printer…")
           when Print check has none: a printer picked for the person would be a guess. */
        choices(count, picked, currentId, machines) {
            const known = new Set((machines || []).map(m => m.id));
            const fallback = (currentId && known.has(currentId)) ? currentId : '';
            const out = [];
            for (let i = 0; i < Math.max(0, Number(count) || 0); i++) {
                const p = Array.isArray(picked) ? picked[i] : null;
                out.push(p && known.has(p) ? p : fallback);
            }
            return out;
        },

        /* The parts each printer gets, in the order the printers are first chosen (the
           engine's order): [{id, name, technology, parts: [1-based numbers]}]. */
        groups(choices, machines) {
            const byId = new Map((machines || []).map(m => [m.id, m]));
            const out = new Map();
            (choices || []).forEach((id, i) => {
                if (!id) return;
                if (!out.has(id)) {
                    const m = byId.get(id);
                    out.set(id, { id, name: m ? logic.nameOf(m) : id, technology: m ? m.technology : '', parts: [] });
                }
                out.get(id).parts.push(i + 1);
            });
            return [...out.values()];
        },

        /* The live line under the list: which files Save will write, then how many parts
           still need a printer and how many are too big for the one they have. */
        summary(groups, { unchosen = 0, tooBig = 0 } = {}) {
            const g = groups || [];
            const said = [];
            const each = g.map(x => `${x.name} (${plural(x.parts.length, 'part')})`).join(', ');
            if (g.length === 1 && !unchosen) {
                said.push(`1 file: ${each}. Choose another printer for a part to print it on a second machine.`);
            } else if (g.length) {
                said.push(`${plural(g.length, 'file')}: ${each}.`);
            }
            const open = Math.max(0, Number(unchosen) || 0);
            const big = Math.max(0, Number(tooBig) || 0);
            if (open) said.push(g.length ? `${plural(open, 'part')} still ${open === 1 ? 'needs' : 'need'} a printer.`
                : 'Choose a printer for each part, or choose one in Print check for them all.');
            if (big) said.push(big === 1 ? '1 part is too big for its printer.' : `${big} parts are too big for their printers.`);
            // The plain list of files reads as a list, without a closing full stop.
            if (said.length === 1 && g.length > 1) return said[0].replace(/\.$/, '');
            return said.join(' ');
        },

        /* Which tabs' choices to forget: tabs no longer open (the one on screen stays). */
        stale(kept, open, active) {
            const live = new Set([...(open || []), active].filter(Boolean).map(String));
            return [...(kept || [])].filter(id => !live.has(String(id)));
        },

        /* The choices made here, for this list of parts only: the same key, or none. */
        keptFor(kept, key) {
            return kept && key && kept.key === key && Array.isArray(kept.picked) ? kept.picked.slice() : [];
        },

        /* A size as people read it: "82 × 40 × 35 mm"; small ones keep a decimal. */
        dims(size) {
            const list = Array.isArray(size) ? size : [];
            return list.map(v => {
                const n = Number(v) || 0;
                return n >= 10 ? String(Math.round(n)) : String(Math.round(n * 10) / 10);
            }).join(' × ');
        },

        /* Whether a part of `size` goes on a plate of `build`, turned whichever way
           suits: both sorted, side by side. A plate not known says nothing (true). */
        fits(size, build) {
            const b = (Array.isArray(build) ? build : []).map(Number).sort((x, y) => x - y);
            if (b.length !== 3 || !b.every(Number.isFinite) || b[0] <= 0) return true;
            const s = (Array.isArray(size) ? size : []).map(v => Number(v) || 0).sort((x, y) => x - y);
            if (s.length !== 3) return true;
            return s.every((v, i) => v <= b[i] + 1e-6);
        },

        /* What to say beside a part too big for its printer, or '' when it fits. */
        fitNote(part, machine) {
            if (!part || !machine || logic.fits(part.size_mm, machine.build_mm)) return '';
            return `Bigger than the ${logic.nameOf(machine)}'s plate (${logic.dims(machine.build_mm)} mm), even turned. `
                + 'Choose a bigger printer for it, scale the model down, or cut this part smaller (Cut card).';
        },

        /* How many parts are too big for the printer chosen, for the line under the list. */
        tooBig(parts, choices, machines) {
            const byId = new Map((machines || []).map(m => [m.id, m]));
            return (parts || []).filter((p, i) => logic.fitNote(p, byId.get((choices || [])[i]))).length;
        },

        /* What parts_overview said, for the page: {show, tooMany, count, message}. */
        overview(res) {
            if (!res || !res.success) return { show: false, tooMany: false, count: 0, message: '' };
            const count = Math.max(0, Number(res.count) || 0);
            if (count < 2) return { show: false, tooMany: false, count, message: '' };
            if (res.too_many || count > MAX_PARTS) {
                return { show: true, tooMany: true, count, message: `This model is in ${count} separate parts, too many to `
                    + `give each its own printer (${MAX_PARTS} at most). Join the small pieces first in Separate pieces, `
                    + 'or export the whole model to one printer with Export above.' };
            }
            return { show: true, tooMany: false, count, message: '' };
        },

        /* Whether Save can be pressed, and what to say when it cannot. */
        ready({ hasModel, hasBridge, busy, loaded, choices } = {}) {
            if (!hasModel) return { can: false, state: '' };
            if (!hasBridge) return { can: false, state: '' };
            if (busy) return { can: false, state: '' };
            if (!loaded) return { can: false, state: 'Reading the printer list…' };
            if (!Array.isArray(choices) || !choices.length || choices.some(id => !id)) {
                return { can: false, state: 'Choose a printer for every part.' };
            }
            return { can: true, state: '' };
        },

        /* What export_by_printer is sent, in its order. */
        args({ choices, key, unit, align } = {}) {
            return [(choices || []).slice(), String(key || ''), UNITS.includes(unit) ? unit : 'mm', align !== false];
        },

        /* The status line after saving. */
        savedText(res) {
            const files = (res && Array.isArray(res.files)) ? res.files : [];
            if (!files.length) return 'Nothing was saved. Choose a printer for each part, then save again.';
            if (files.length === 1) return `Saved ${files[0].filename}, with every part for the ${files[0].printer}`;
            return `Saved ${files.length} files, one per printer: ${files[0].filename} and the rest beside it`;
        },

        /* The folder the files went to, from the first file's full name. */
        folderOf(res) {
            const files = (res && Array.isArray(res.files)) ? res.files : [];
            const full = files.length ? String(files[0].output_path || '') : '';
            const cut = Math.max(full.lastIndexOf('\\'), full.lastIndexOf('/'));
            return cut > 0 ? full.slice(0, cut) : '';
        },

        /* The result box in words: one line per file, the engine's notes, the folder. */
        describe(res) {
            const files = (res && Array.isArray(res.files)) ? res.files : [];
            return {
                folder: logic.folderOf(res),
                files: files.map(f => {
                    const parts = Array.isArray(f.parts) ? f.parts : [];
                    const resin = f.technology === 'resin';
                    const size = Number(f.file_size_mb);
                    return {
                        filename: String(f.filename || ''),
                        printer: String(f.printer || ''),
                        what: `${parts.length === 1 ? 'Part' : 'Parts'} ${logic.and(parts.map(String))}`
                            + ` for the ${String(f.printer || 'printer')}`
                            + ` · ${resin ? 'STL for a resin slicer' : '3MF, each part its own object'}`
                            + (Number.isFinite(size) ? ` · ${size} MB` : ''),
                        fits: f.fits !== false,
                    };
                }),
                notes: (res && Array.isArray(res.notes) ? res.notes : []).map(String).filter(Boolean),
                // Files of the same name that were already there, and were replaced.
                replaced: (res && Array.isArray(res.replaced) ? res.replaced : []).map(String).filter(Boolean),
            };
        },

        and(list) {
            if (list.length <= 1) return list.join('');
            return `${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}`;
        },

        /* An error the engine gave, or the words for one the page met. */
        errorText(res, fallback) {
            const e = res && res.error ? String(res.error).trim() : '';
            return e || fallback;
        },
    };

    /* ================================================================ the section */
    if (typeof document === 'undefined') {
        window.meshwrightPartPrinters = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const MISSING = 'This copy of Meshwright cannot save a file per printer yet: its desktop part is older than this '
        + 'window. Close Meshwright and run install.bat again to bring both up to date.';

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    const machines = () => (window.meshwrightPrinter && window.meshwrightPrinter.machines
        ? window.meshwrightPrinter.machines() : []);
    const currentId = () => {
        const p = window.meshwrightPrinter && window.meshwrightPrinter.current ? window.meshwrightPrinter.current() : null;
        return p ? p.id : '';
    };
    const hasModel = () => !!app().hasModel;
    const unit = () => ($('selUnit') ? $('selUnit').value : 'mm');
    const tabNow = () => (window.meshwrightTabs && window.meshwrightTabs.active) || '';

    let mineOrder = [];
    let overview = null;               // parts_overview's answer on screen
    let picked = [];                   // printer ids chosen here, by part (null: follow Print check)
    const pickedByTab = new Map();     // tab -> {key, picked}: kept for that list of parts only
    let showing = null;                // the part shown on the model, or null
    let busy = false;
    let deferred = false;              // a rebuild waiting for focus to leave the list
    let shownKey = null;               // the key of the parts the rows on screen are for
    let asked = 0;                     // the latest parts_overview asked, so an older answer is dropped

    const choicesNow = () => logic.choices(overview ? overview.parts.length : 0, picked, currentId(), machines());
    const byId = () => new Map(machines().map(m => [m.id, m]));

    /* Focus is in the list (a printer box, open or not, or a Show button): rebuilding
       it would lose the choice, or throw the keyboard back to the top of the page. */
    function listInUse() {
        const el = document.activeElement;
        return !!(el && $('partPrintersList') && $('partPrintersList').contains(el));
    }

    /* The tabs still open, by the tab bar (tabs.js has no word for a tab closing). */
    function openTabs() {
        if (typeof document.querySelectorAll !== 'function') return [];
        return [...document.querySelectorAll('.tab[data-id]')].map(el => el.dataset.id);
    }

    /* ---------- showing a part on the model ---------- */
    function clearShown() {
        if (showing === null) return;
        showing = null;
        if (window.viewer && window.viewer.clearHighlight) window.viewer.clearHighlight();
        $('partPrintersList').querySelectorAll('button[data-show]').forEach(b => {
            b.classList.remove('active');
            b.setAttribute('aria-pressed', 'false');
        });
    }

    function toggleShown(i, button) {
        const part = overview && overview.parts[i];
        if (!part || !window.viewer) return;
        if (showing === i) { clearShown(); return; }
        clearShown();
        showing = i;
        window.viewer.highlight({ points: part.corners });
        button.classList.add('active');
        button.setAttribute('aria-pressed', 'true');
    }

    /* ---------- the list ---------- */
    function optionsHtml() {
        // First, the box with no printer yet: when Print check has none, or to go back to its.
        return '<option value="">Choose a printer…</option>'
            + logic.options(machines(), mineOrder).map(g => `<optgroup label="${text(g.group)}">`
            + g.options.map(o => `<option value="${text(o.value)}">${text(o.label)}</option>`).join('')
            + '</optgroup>').join('');
    }

    function render() {
        const fold = $('partPrintersFold');
        const said = logic.overview(overview);
        fold.classList.toggle('hidden', !hasModel() || !said.show);
        if (!hasModel() || !said.show) {
            clearShown();
            $('partPrintersList').innerHTML = '';
            shownKey = null;
            return;
        }
        $('partPrintersTooMany').textContent = said.message;
        $('partPrintersTooMany').classList.toggle('hidden', !said.tooMany);
        $('partPrintersBody').classList.toggle('hidden', said.tooMany);
        if (said.tooMany) { clearShown(); $('partPrintersList').innerHTML = ''; shownKey = null; return; }
        if (listInUse()) { deferred = true; renderFits(); return; }
        deferred = false;
        clearShown();
        shownKey = overview.key;

        const options = optionsHtml();
        const choices = choicesNow();
        $('partPrintersList').innerHTML = overview.parts.map((p, i) => `<li class="pp-row" data-i="${i}">`
            + `<div class="pp-head"><span class="pp-name">Part ${i + 1}</span>`
            + `<span class="pp-size">${text(logic.dims(p.size_mm))} mm</span>`
            + `<button type="button" class="btn small pp-show" data-show="${i}" aria-pressed="false" `
            + `aria-label="Show part ${i + 1} on the model" `
            + `title="Show where part ${i + 1} is on the model. Press again, or Esc, to stop showing it.">Show</button></div>`
            + `<select data-part="${i}" aria-label="Printer for part ${i + 1}">${options}</select>`
            + '<p class="pp-fit hidden" role="note"></p>'
            + '</li>').join('');
        $('partPrintersList').querySelectorAll('select[data-part]').forEach(box => {
            box.value = choices[Number(box.dataset.part)] || '';
            box.title = box.selectedOptions[0] ? box.selectedOptions[0].textContent : '';
        });
        renderFits();
    }

    /* The boxes follow Print check where nothing was chosen here; the warnings and the
       line under the list follow the boxes. In place: nothing is rebuilt. */
    function renderFits() {
        if (!overview || !overview.parts) return;
        const choices = choicesNow();
        const known = byId();
        // Rows for an older list (held while focus is in it) are left as they are.
        const rows = shownKey === overview.key ? $('partPrintersList').querySelectorAll('li.pp-row') : [];
        rows.forEach(row => {
            const i = Number(row.dataset.i);
            const box = row.querySelector('select');
            if (box && document.activeElement !== box && box.value !== choices[i]) {
                box.value = choices[i] || '';
                box.title = box.selectedOptions[0] ? box.selectedOptions[0].textContent : '';
            }
            const note = logic.fitNote(overview.parts[i], known.get(choices[i]));
            const line = row.querySelector('.pp-fit');
            line.textContent = note;
            line.classList.toggle('hidden', !note);
            row.classList.toggle('too-big', !!note);
        });
        const groups = logic.groups(choices, machines());
        const line = logic.summary(groups, { unchosen: choices.filter(id => !id).length,
            tooBig: logic.tooBig(overview.parts, choices, machines()) });
        // Written only when it changes: it is a live region, and saying it again is noise.
        if ($('partPrintersSummary').textContent !== line) $('partPrintersSummary').textContent = line;
        renderReady();
    }

    function renderReady() {
        const fn = bridge('export_by_printer');
        const ready = logic.ready({ hasModel: hasModel(), hasBridge: !!fn, busy,
            loaded: machines().length > 0, choices: choicesNow() });
        $('btnPartPrinters').disabled = !ready.can;
        $('btnPartPrinters').textContent = busy ? 'Saving…' : 'Save one file per printer';
        const missing = hasModel() && api() && !fn;
        const message = missing ? MISSING : ready.state;
        $('partPrintersState').textContent = message;
        $('partPrintersState').classList.toggle('hidden', !message);
    }

    function clearResult() {
        $('partPrintersResult').innerHTML = '';
        $('partPrintersResult').classList.add('hidden');
        $('partPrintersError').textContent = '';
        $('partPrintersError').classList.add('hidden');
    }

    /* ---------- following the model ---------- */
    let timer = null;

    function refreshSoon() {
        clearTimeout(timer);
        timer = setTimeout(refresh, 200);
    }

    async function refresh() {
        const tab = tabNow();
        const fn = bridge('parts_overview');
        // Parts are pieces grouped where their boxes touch: a model in one piece is one part.
        const pieces = app().pieces && app().pieces.all ? app().pieces.all().length : 0;
        if (!hasModel() || !fn || pieces < 2) {
            if (overview) clearResult();
            overview = null;
            render();
            return;
        }
        const ticket = ++asked;
        let res = null;
        try {
            res = await fn(unit());
        } catch (e) {
            res = null;
        }
        if (ticket !== asked || (res && res.stale)) return;    // asked again since, or another tab is on screen
        const before = overview;
        // No answer, or an error: no list, so no Save for a list that is not the model's.
        overview = res && res.success ? { parts: Array.isArray(res.parts) ? res.parts : [], key: String(res.key || ''),
            count: res.count, too_many: res.too_many, success: true } : null;
        // A choice made here holds for this list of parts only: a cut, a weld or a
        // repair renumbers them, and part 2 may be another part now.
        for (const gone of logic.stale(pickedByTab.keys(), openTabs(), tab)) pickedByTab.delete(gone);
        picked = logic.keptFor(pickedByTab.get(tab), overview && overview.key);
        if (overview) pickedByTab.set(tab, { key: overview.key, picked: picked.slice() });
        else pickedByTab.delete(tab);
        if (!before || !overview || before.key !== overview.key) clearResult();
        render();
    }

    /* ---------- saving ---------- */
    async function save() {
        if (busy || !overview) return;
        const fn = bridge('export_by_printer');
        if (!fn) { renderReady(); return; }
        const choices = choicesNow();
        const ready = logic.ready({ hasModel: hasModel(), hasBridge: true, loaded: machines().length > 0, choices });
        if (!ready.can) { renderReady(); return; }
        busy = true;
        clearResult();
        renderReady();
        setStatus('Saving one file per printer…');
        let res = null;
        try {
            res = await fn(...logic.args({ choices, key: overview.key, unit: unit(),
                align: $('chkAlign') ? $('chkAlign').checked : true }));
        } catch (e) {
            res = { success: false, error: `The files could not be saved: ${e && e.message ? e.message : e}. Try again.` };
        } finally {
            busy = false;
        }
        renderReady();
        if (res && res.stale) { setStatus('', 'ok'); return; }          // its tab was left: tabs.js says where it went
        if (res && res.canceled) { setStatus('', 'ok'); return; }
        if (!res || !res.success) {
            const why = logic.errorText(res, 'The files could not be saved. Try again.');
            $('partPrintersError').textContent = why;
            $('partPrintersError').classList.remove('hidden');
            setStatus(why, 'error', 9000);
            // The parts changed under the choice: read them again so the list is current.
            refreshSoon();
            return;
        }
        showResult(res);
        const said = logic.savedText(res);
        setStatus(said, 'ok', 8000);
        // The result box is not read out whole: one sentence says it.
        $('partPrintersSaid').textContent = '';
        setTimeout(() => { $('partPrintersSaid').textContent = `${said}.`; }, 50);
    }

    function showResult(res) {
        const d = logic.describe(res);
        const html = [];
        html.push('<ul class="pp-files">' + d.files.map(f => `<li class="${f.fits ? '' : 'warn'}">`
            + `<span class="pp-file">${text(f.filename)}</span>`
            + `<span class="pp-what">${text(f.what)}</span></li>`).join('') + '</ul>');
        if (d.folder) html.push(`<p class="hint pp-folder">Saved in ${text(d.folder)}. Open each file in that printer's slicer.</p>`);
        if (d.replaced.length) html.push(`<p class="hint pp-replaced">Replaced: ${text(d.replaced.join(', '))}</p>`);
        if (d.notes.length) html.push('<ul class="cost-notes pp-notes">' + d.notes.map(n => `<li>${text(n)}</li>`).join('') + '</ul>');
        const box = $('partPrintersResult');
        box.innerHTML = html.join('');
        box.classList.remove('hidden');
        box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        if (!$('partPrintersFold')) return;

        $('partPrintersList').addEventListener('change', e => {
            const box = e.target.closest('select[data-part]');
            if (!box || !overview) return;
            // A box from a list the model has moved on from: its part number means another part now.
            if (shownKey !== overview.key) { deferred = true; return; }
            const i = Number(box.dataset.part);
            picked[i] = box.value;
            pickedByTab.set(tabNow(), { key: overview.key, picked: picked.slice() });
            box.title = box.selectedOptions[0] ? box.selectedOptions[0].textContent : '';
            renderFits();
        });
        $('partPrintersList').addEventListener('click', e => {
            const b = e.target.closest('button[data-show]');
            if (b && overview && shownKey === overview.key) toggleShown(Number(b.dataset.show), b);
        });
        // A rebuild held back while focus was in the list happens once it leaves.
        $('partPrintersList').addEventListener('focusout', () => {
            setTimeout(() => { if (deferred && !listInUse()) render(); }, 0);
        });
        document.addEventListener('keydown', e => {
            if (e.key !== 'Escape' || showing === null || e.defaultPrevented) return;
            if (document.querySelector('.modal:not(.hidden)')) return;
            clearShown();
        });
        $('btnPartPrinters').addEventListener('click', save);

        // The printer list read (again): My printers may have changed.
        document.addEventListener('meshwright:printer-list', e => {
            const detail = (e && e.detail) || {};
            mineOrder = Array.isArray(detail.mine) ? detail.mine.slice() : [];
            render();
        });
        // Another printer in Print check: the parts not chosen here follow it.
        document.addEventListener('meshwright:printer', renderFits);
        // The unit changes every size.
        if ($('selUnit')) $('selUnit').addEventListener('change', refreshSoon);
        // Every new state of the model, a tab shown, a model closed: app.js rewrites the badge.
        if ($('stateBadge') && typeof MutationObserver === 'function') {
            // The part shown belongs to the model as it was: it goes at once, not after the wait.
            new MutationObserver(() => { clearShown(); refreshSoon(); })
                .observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
        render();
    });

    window.meshwrightPartPrinters = { logic, refresh };
})();
