/* Meshwright — batch fix — Geekatplay Studio

   Fixes every model in a folder, one after another, and saves each fixed copy next to
   its original. The engine does the work in a helper process of its own; this asks
   which folder and what to do to each model, then shows how far it has got, with
   Pause and Stop.

   While a batch runs the cover hides the 3D view and the view stops drawing
   (viewer.setIdle): nobody is looking at it, and the batch wants the machine. The open
   model is left exactly as it was. */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    const REMEMBER = 'meshwright.batch.choices';
    const DEFAULTS = { slivers: true, strict: true, reduce: 'none', percent: 50, faces: 100000, quads: false, format: 'same' };
    const REDUCE = ['none', 'percent', 'faces'];
    const FORMATS = ['same', 'stl', '3mf', 'obj', 'glb'];
    const FORMAT_HINTS = {
        same: 'STL, OBJ, PLY, OFF, 3MF and GLB/glTF stay as they are. FBX, DAE, BLEND and 3DS are saved as GLB, so their textures come too.',
        stl: 'For printing. An STL has no textures, so they are left behind.',
        '3mf': 'For printing: slicers such as Bambu Studio, Orca Slicer and PrusaSlicer open it.',
        obj: 'For other 3D programs.',
        glb: 'One file with its textures inside, for the web and other 3D programs.',
    };
    const TYPES = 'OBJ, FBX, GLB/glTF, STL, PLY, 3MF, DAE, OFF, BLEND and 3DS';
    const BUTTON_TITLE = 'Fix every model in a folder, one after another, and save each fixed copy next to its original';
    const POLL_MS = 700, POLL_SLOW_MS = 3000;
    const LIVE = new Set(['running', 'paused', 'stopping']);
    const STATE_WORDS = { running: 'Working', paused: 'Paused', stopping: 'Stopping…', done: 'Finished', stopped: 'Stopped', idle: 'Not running' };
    const MARKS = {
        waiting: ['·', 'Waiting'],
        working: ['<span class="batch-spin"></span>', 'Being fixed now'],
        fixed: ['✓', 'Fixed'],
        failed: ['✗', 'Failed'],
        stopped: ['–', 'Stopped'],
    };

    let prefs = { ...DEFAULTS };
    let scan = null;              // the last batch_scan answer
    let subfolders = false;       // the person's answer to "Include subfolders?"
    let picking = false;          // from the button until Start or Cancel
    let running = false;          // the cover is up for a batch that has not ended
    let packBusy = false;         // a model pack is being made
    let folder = '';              // the folder of the batch on the cover
    let pollTimer = null, polling = false, misses = 0;
    let rows = [];                // one {el, sig} per item, in order
    let lastWorking = -1, listTouched = 0;
    let workingRel = null;        // the last model seen being worked on
    let logged = new Set();
    let ended = false;
    let asking = false;           // a Pause, Resume or Stop is on its way

    /* ---------- words and numbers ---------- */
    const num = n => Number(n).toLocaleString();
    const plural = (n, one, many) => `${num(n)} ${n === 1 ? one : many}`;
    const models = n => plural(n, 'model', 'models');

    function size(mb) {
        mb = Number(mb) || 0;
        if (mb >= 1024) return `${(mb / 1024).toFixed(1)} GB`;
        if (mb >= 10) return `${Math.round(mb)} MB`;
        if (mb >= 0.1) return `${mb.toFixed(1)} MB`;
        return 'under 0.1 MB';
    }

    /* The running clock, as the progress toasts write it: 42s, 3m 12s, 1h 05m. */
    function clock(s) {
        s = Math.max(0, Math.round(Number(s) || 0));
        if (s < 60) return `${s}s`;
        if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
        return `${Math.floor(s / 3600)}h ${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}m`;
    }

    const score = v => (v == null || v === '' ? null : Math.round(Number(v)));

    function stamp() {
        const d = new Date(), p = n => String(n).padStart(2, '0');
        return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
    }

    function setStatus(text, kind, ms) { if (app().setStatus) app().setStatus(text, kind, ms); }
    function toast(title, body, kind, ms) {
        if (app().toast) app().toast('batch', { kind, title, body, ms: ms || 10000 });
    }

    /* ---------- remembered choices ---------- */
    function whole(v, lo, hi, fallback) {
        const n = Math.round(Number(v));
        return Number.isFinite(n) && String(v).trim() !== '' ? Math.min(hi, Math.max(lo, n)) : fallback;
    }

    function loadPrefs() {
        try { prefs = { ...DEFAULTS, ...JSON.parse(localStorage.getItem(REMEMBER) || '{}') }; } catch { prefs = { ...DEFAULTS }; }
        prefs.slivers = prefs.slivers !== false;
        prefs.strict = prefs.strict !== false;
        prefs.quads = prefs.quads === true;
        if (!REDUCE.includes(prefs.reduce)) prefs.reduce = 'none';
        if (!FORMATS.includes(prefs.format)) prefs.format = 'same';
        prefs.percent = whole(prefs.percent, 1, 99, DEFAULTS.percent);
        prefs.faces = whole(prefs.faces, 20, 1e9, DEFAULTS.faces);
    }
    function savePrefs() {
        try { localStorage.setItem(REMEMBER, JSON.stringify(prefs)); } catch { /* a preference, not a requirement */ }
    }

    function showPrefs() {
        $('chkBatchSlivers').checked = prefs.slivers;
        $('chkBatchStrict').checked = prefs.strict;
        document.querySelectorAll('input[name="batchReduce"]').forEach(r => { r.checked = r.value === prefs.reduce; });
        $('numBatchPercent').value = prefs.percent;
        $('numBatchFaces').value = prefs.faces;
        $('chkBatchQuads').checked = prefs.quads;
        $('selBatchFormat').value = prefs.format;
        syncOptions();
    }

    function readPrefs() {
        prefs.slivers = $('chkBatchSlivers').checked;
        prefs.strict = $('chkBatchStrict').checked;
        const r = document.querySelector('input[name="batchReduce"]:checked');
        prefs.reduce = r && REDUCE.includes(r.value) ? r.value : 'none';
        prefs.percent = whole($('numBatchPercent').value, 1, 99, prefs.percent);
        prefs.faces = whole($('numBatchFaces').value, 20, 1e9, prefs.faces);
        prefs.quads = $('chkBatchQuads').checked;
        prefs.format = FORMATS.includes($('selBatchFormat').value) ? $('selBatchFormat').value : 'same';
    }

    /* The hints follow the choices: quads decide the format, and what quads come out
       as depends on whether a triangle count was asked for. */
    function syncOptions() {
        const reduce = prefs.reduce;
        $('radBatchReducePercent').closest('label').classList.toggle('off', reduce !== 'percent');
        $('radBatchReduceFaces').closest('label').classList.toggle('off', reduce !== 'faces');
        $('selBatchFormat').disabled = prefs.quads;
        $('selBatchFormat').title = prefs.quads ? 'Quads are always saved as OBJ' : '';
        $('batchQuadsHint').textContent = !prefs.quads
            ? 'Four-sided faces, for Blender and other modelling programs. Leave it off for printing.'
            : reduce === 'faces'
                ? 'Each model is rebuilt as clean four-sided faces by Smart retopology, at about the number you chose.'
                : reduce === 'percent'
                    ? 'After the reduction, only pairs of triangles that make a square are joined, so some triangles stay. '
                      + 'For clean quads all over, choose "Reduce to … triangles" instead.'
                    : 'Only pairs of triangles that already make a square are joined, so some triangles stay. '
                      + 'For clean quads all over, also choose "Reduce to … triangles".';
        $('batchFormatHint').textContent = prefs.quads
            ? 'Quads are always saved as OBJ, so this choice does not apply.'
            : FORMAT_HINTS[prefs.format];
    }

    /* ---------- the button in the toolbar ---------- */
    function sync() {
        const b = $('btnBatch');
        if (!b) return;
        b.disabled = running || picking || packBusy;
        b.title = running ? 'A batch fix is running: its progress is over the view'
            : packBusy ? 'Wait for the model pack to finish, then try again' : BUTTON_TITLE;
    }

    /* ---------- the dialog ---------- */
    function dialog(step) {
        for (const [id, name] of [['batchNone', 'none'], ['batchScope', 'scope'], ['batchOptions', 'options']]) {
            $(id).classList.toggle('hidden', step !== name);
        }
        $('batchDialog').classList.toggle('hidden', !step);
        if (!step) {
            picking = false;
            sync();
            return;
        }
        const first = { none: 'btnBatchNoneAgain', scope: $('btnBatchAll').disabled ? 'btnBatchScopeCancel' : 'btnBatchAll', options: 'btnBatchStart' }[step];
        setTimeout(() => { const b = $(first); if (b) b.focus(); }, 0);
    }

    function failed(message) {
        dialog(null);
        toast('Batch fix could not start', message, 'error');
        setStatus(message, 'error', 8000);
    }

    async function choose() {
        if (running || packBusy) return;
        const a = api();
        if (!a || typeof a.batch_choose_folder !== 'function' || typeof a.batch_scan !== 'function') {
            failed('Batch fix is not in this copy of Meshwright. Install the latest version from the ZIP (run install.bat again), then open Meshwright and try once more.');
            return;
        }
        picking = true;
        sync();
        let picked;
        try { picked = await a.batch_choose_folder(); } catch (e) { picked = { success: false, error: `The folder window did not open (${e.message || e}). Try again.` }; }
        if (!picked || !picked.success) { failed((picked && picked.error) || 'The folder window did not open. Try again.'); return; }
        if (!picked.folder) { dialog(null); return; }            // the person cancelled

        setStatus('Looking for models in the folder…');
        let found;
        try { found = await a.batch_scan(picked.folder); } catch (e) { found = { success: false, error: `The folder could not be read (${e.message || e}). Try again, or choose another folder.` }; }
        if (!found || !found.success) { failed((found && found.error) || 'The folder could not be read. Try again, or choose another folder.'); return; }
        setStatus(`Found ${models((found.all && found.all.count) || 0)}`, 'ok', 2500);
        scan = found;
        try { ask(); } catch (e) { failed(`Something went wrong reading what is in the folder (${e.message || e}). Try again.`); }
    }

    function skippedLine() {
        const n = Number(scan.skipped_fixed) || 0;
        return n > 0 ? `${plural(n, 'file', 'files')} already fixed by Meshwright ${n === 1 ? 'is' : 'are'} skipped.` : '';
    }

    function ask() {
        const here = scan.here || { count: 0, mb: 0 }, all = scan.all || { count: 0, mb: 0 };
        $('batchDialogFolder').textContent = scan.folder || '';
        $('batchDialogFolder').title = scan.folder || '';

        if (!all.count) {
            const skipped = Number(scan.skipped_fixed) || 0;
            if (skipped) {
                $('batchNoneText').textContent = `Every model in that folder has been fixed by Meshwright already (${plural(skipped, 'file', 'files')} ending in -fixed).`;
                $('batchNoneHint').textContent = 'Batch fix leaves fixed copies alone, so there is nothing left to do here. Choose another folder, or put the originals in this one.';
            } else {
                $('batchNoneText').textContent = scan.has_subfolders
                    ? 'No 3D models in that folder or its subfolders.'
                    : 'No 3D models in that folder.';
                $('batchNoneHint').textContent = `Batch fix opens ${TYPES} files. Choose the folder the models are in, or one above it.`;
            }
            dialog('none');
            return;
        }

        // Asked only when the answer makes a difference.
        if (scan.has_subfolders && all.count > here.count) {
            $('batchCounts').textContent = `This folder: ${models(here.count)} (${size(here.mb)}) · With subfolders: ${models(all.count)} (${size(all.mb)})`;
            $('btnBatchHere').disabled = !here.count;
            $('btnBatchHere').title = here.count ? '' : 'There are no models directly in this folder';
            const notes = [];
            if (!here.count) notes.push('The models are all in subfolders, so "Only this folder" would have nothing to fix.');
            const skipped = skippedLine();
            if (skipped) notes.push(skipped);
            $('batchScopeNote').textContent = notes.join(' ');
            dialog('scope');
            return;
        }
        options(false);
    }

    function options(withSubfolders) {
        subfolders = withSubfolders;
        const pick = (withSubfolders ? scan.all : scan.here) || { count: 0, mb: 0 };
        const skipped = skippedLine();
        $('batchChosen').innerHTML = `<strong>${esc(models(pick.count))}</strong> (${esc(size(pick.mb))})`
            + `${withSubfolders ? ', including subfolders' : ''}, fixed one after another.`
            + (skipped ? ` <span class="hint">${esc(skipped)}</span>` : '');
        $('batchNameNote').innerHTML = `Saved next to each original as <span class="mono">name-GS-${stamp()}-fixed</span>. Originals are never changed.`;
        $('btnBatchStart').textContent = `Fix ${models(pick.count)}`;
        $('btnBatchStart').disabled = false;
        $('batchStartError').classList.add('hidden');
        showPrefs();
        dialog('options');
    }

    async function start() {
        readPrefs();
        savePrefs();
        showPrefs();
        const options = {
            slivers: prefs.slivers,
            strict_watertight: prefs.strict,
            reduce: prefs.reduce,
            reduce_value: prefs.reduce === 'faces' ? prefs.faces : prefs.percent,
            quads: prefs.quads,
            format: prefs.format,
        };
        const button = $('btnBatchStart'), problem = $('batchStartError');
        button.disabled = true;
        problem.classList.add('hidden');
        let res;
        try {
            res = await api().batch_start(scan.folder, subfolders, options);
        } catch (e) {
            res = { success: false, error: `The batch did not start (${e.message || e}). Close Meshwright, open it again and try once more.` };
        } finally {
            button.disabled = false;
        }
        if (!res || !res.success) {
            problem.textContent = (res && res.error) || 'The batch did not start. Try again.';
            problem.classList.remove('hidden');
            return;
        }
        dialog(null);
        begin(scan.folder, res.total);
        toast('Batch fix started', `${models(Number(res.total) || 0)}, one after another. The view rests until it is done.`, 'info', 6000);
    }

    /* ---------- the cover ---------- */
    function begin(where, total) {
        running = true;
        ended = false;
        folder = where || '';
        misses = 0;
        asking = false;
        logged = new Set();
        rows = [];
        lastWorking = -1;
        workingRel = null;
        $('batchList').innerHTML = '';
        $('batchSummary').classList.add('hidden');
        $('batchSummary').textContent = '';
        $('batchNow').innerHTML = '';
        $('batchCoverFolder').textContent = folder;
        $('batchCoverFolder').title = folder;
        $('btnBatchPause').classList.remove('hidden');
        $('btnBatchStop').classList.remove('hidden');
        $('btnBatchPause').disabled = false;
        $('btnBatchStop').disabled = false;
        $('btnBatchOpenFolder').classList.add('hidden');
        $('btnBatchClose').classList.add('hidden');
        progress(0, Number(total) || 0, 'running');
        $('batchCover').classList.remove('hidden');
        if (window.viewer && window.viewer.setIdle) window.viewer.setIdle(true);
        setStatus(`Batch fix: 0 of ${num(Number(total) || 0)}`);
        sync();
        poll();
    }

    function progress(finished, total, state) {
        const bar = $('batchBar');
        bar.className = `batch-bar ${state}`;
        bar.setAttribute('aria-valuemax', String(total));
        bar.setAttribute('aria-valuenow', String(Math.min(finished, total)));
        bar.setAttribute('aria-valuetext', `${num(finished)} of ${num(total)} models finished`);
        $('batchBarFill').style.width = `${total ? Math.min(100, 100 * finished / total) : 0}%`;
        $('batchCount').textContent = `${num(finished)} of ${num(total)}`;
    }

    function poll() {
        clearTimeout(pollTimer);
        pollTimer = null;
        if (polling) return;                  // the answer on its way will schedule the next
        polling = true;
        Promise.resolve()
            .then(() => api().batch_status())
            .catch(e => ({ success: false, error: e && e.message ? e.message : String(e) }))
            .then(s => {
                polling = false;
                if (!running) return;         // closed meanwhile
                if (!s || !s.success) {
                    misses += 1;
                    if (misses >= 3) lostTouch((s && s.error) || 'no answer');
                    pollTimer = setTimeout(poll, POLL_SLOW_MS);
                    return;
                }
                if (misses) { misses = 0; if (!ended) $('batchSummary').classList.add('hidden'); }
                render(s);
                if (LIVE.has(s.state)) pollTimer = setTimeout(poll, POLL_MS);
                else finish(s);
            });
    }

    /* The batch does not answer. It may well still be working, so keep asking, slowly,
       and let the person close the cover meanwhile. */
    function lostTouch(error) {
        const box = $('batchSummary');
        box.className = 'batch-summary warn';
        box.innerHTML = `Meshwright is not getting answers from the batch (${esc(error)}). Still trying&hellip;`
            + '<span class="hint">Models already finished are saved next to their originals. If this does not clear in a minute, '
            + 'close Meshwright and open it again.</span>';
        $('btnBatchClose').classList.remove('hidden');
    }

    function render(s) {
        const items = Array.isArray(s.items) ? s.items : [];
        const total = Number(s.total) || items.length;
        const finished = Number(s.finished) || 0;
        const state = s.state || 'idle';
        const live = LIVE.has(state);

        const badge = $('batchState');
        badge.className = `batch-state ${state}`;
        badge.textContent = STATE_WORDS[state] || '';
        $('batchCover').classList.toggle('paused', state === 'paused');
        progress(finished, total, state);

        const elapsed = Number(s.elapsed_s) || 0;
        let times;
        if (!live) times = `Took ${clock(elapsed)}`;
        else if (state === 'paused') times = `${clock(elapsed)} so far · paused`;
        else if (s.eta_s != null && Number.isFinite(Number(s.eta_s))) times = `${clock(elapsed)} so far · ${clock(s.eta_s)} left (estimate)`;
        else times = `${clock(elapsed)} so far · time left known after the first model`;
        $('batchTimes').textContent = times;

        const c = s.current;
        const now = $('batchNow');
        if (live && c && c.rel) {
            const t = Number(c.step_elapsed_s) || 0;
            const slow = state === 'running' && t > 300
                ? '<span class="batch-now-note">a big model can take several minutes on one step</span>' : '';
            now.innerHTML = `<span class="batch-now-label">${state === 'paused' ? 'Paused at' : 'Now'}</span>`
                + `<span class="batch-now-name" title="${esc(c.rel)}">${esc(c.rel)}</span>`
                + `<span class="batch-now-step">${esc(c.step || 'Working')}</span>`
                + `<span class="batch-now-time mono">${clock(t)}</span>${slow}`;
        } else if (state === 'stopping') {
            now.innerHTML = '<span class="batch-now-label">Stopping: putting the model in hand aside and writing the report…</span>';
        } else {
            now.innerHTML = '';
        }

        const pause = $('btnBatchPause'), stop = $('btnBatchStop');
        pause.textContent = state === 'paused' ? 'Resume' : 'Pause';
        pause.title = state === 'paused' ? 'Carry on from where it stopped' : 'Hold the batch where it is; nothing is lost';
        pause.disabled = asking || !(state === 'running' || state === 'paused');
        stop.disabled = asking || !(state === 'running' || state === 'paused');

        renderList(items, c);
        if (live) setStatus(`Batch fix: ${num(finished)} of ${num(total)}${state === 'paused' ? ' (paused)' : ''}`);
    }

    /* Rows are made once and changed only when their item changes, so the list keeps
       its scroll and does not flicker under the pointer every 700 ms. */
    function renderList(items, current) {
        const list = $('batchList');
        let working = -1;
        items.forEach((it, i) => {
            const isWorking = it.status === 'working';
            if (isWorking && working < 0) { working = i; workingRel = it.rel; }
            const step = isWorking && current ? current.step || '' : '';
            const sig = `${JSON.stringify(it)}|${step}`;
            if (!rows[i]) {
                const li = document.createElement('li');
                list.appendChild(li);
                rows[i] = { el: li, sig: '' };
            }
            if (rows[i].sig !== sig) {
                rows[i].el.className = `batch-row ${MARKS[it.status] ? it.status : 'waiting'}`;
                rows[i].el.innerHTML = rowHtml(it, step);
                rows[i].sig = sig;
            }
            note(it);
        });
        while (rows.length > items.length) rows.pop().el.remove();

        // Keep the model being fixed in sight, unless the person is reading elsewhere.
        if (working >= 0 && working !== lastWorking && Date.now() - listTouched > 5000) {
            const el = rows[working].el;
            if (el.offsetTop < list.scrollTop) list.scrollTop = el.offsetTop - 4;
            else if (el.offsetTop + el.offsetHeight > list.scrollTop + list.clientHeight) {
                list.scrollTop = el.offsetTop + el.offsetHeight - list.clientHeight + 4;
            }
        }
        if (working >= 0) lastWorking = working;
    }

    function rowHtml(it, step) {
        const status = MARKS[it.status] ? it.status : 'waiting';
        const [glyph, label] = MARKS[status];
        const meta = [];
        if (status === 'working') meta.push(`${esc(step || 'Working')}…`);
        if (status !== 'waiting' && status !== 'working') {
            if (it.faces_before != null && it.faces_after != null) meta.push(`${num(it.faces_before)} → ${num(it.faces_after)} faces`);
            const sb = score(it.score_before), sa = score(it.score_after);
            if (sb != null && sa != null) meta.push(`score ${sb} → ${sa}`);
            if (it.seconds != null) meta.push(clock(it.seconds));
        }
        let detail = '';
        if (status === 'fixed' && it.output_rel) detail = `Saved as ${esc(it.output_rel)}`;
        else if (status === 'failed') detail = esc(it.message || 'This model could not be fixed. Open it on its own to see what is wrong with it.');
        else if (status === 'stopped') {
            detail = esc(it.message || (it.rel === workingRel || it.seconds != null || it.faces_before != null
                ? 'Stopped part-way, so nothing was saved for it.'
                : 'Not reached: the batch was stopped first.'));
        }
        const warnings = Array.isArray(it.warnings) ? it.warnings.filter(Boolean) : [];
        return `<span class="batch-mark" role="img" aria-label="${label}" title="${label}">${glyph}</span>`
            + `<span class="batch-name" title="${esc(it.rel)}">${esc(it.rel)}</span>`
            + `<span class="batch-meta">${meta.join(' · ')}</span>`
            + (detail ? `<span class="batch-detail">${detail}</span>` : '')
            + warnings.map(w => `<span class="batch-warn"><b aria-hidden="true">!</b>${esc(w)}</span>`).join('');
    }

    /* The engine writes every finished model, and the end of the batch, into the Console
       itself; writing them here as well put each line there twice. */
    function note(it) {
        if (['fixed', 'failed'].includes(it.status)) logged.add(it.rel);
    }

    function finish(s) {
        clearTimeout(pollTimer);
        pollTimer = null;
        if (ended) return;
        ended = true;
        running = false;
        withdrawStopQuestion();
        sync();

        const counts = s.counts || {};
        const fixed = Number(counts.fixed) || 0, broken = Number(counts.failed) || 0, left = Number(counts.waiting) || 0;
        const stopped = s.state === 'stopped';
        const took = clock(s.elapsed_s);           // the same form as the timer above it
        let head;
        if (s.state === 'idle' && !fixed && !broken) head = 'The batch is not running any more.';
        else if (!fixed && !broken) head = `Stopped before any model was finished (${took}).`;
        else {
            const parts = [`${num(fixed)} fixed`];
            if (broken) parts.push(`${num(broken)} failed`);
            head = `${stopped ? 'Stopped: ' : ''}${parts.join(', ')} in ${took}.`;
        }
        const more = [];
        if (stopped && left) more.push(`${models(left)} not done.`);
        if (fixed) more.push('Each fixed copy is next to its original.');
        if (broken) more.push('The list says why each failed one could not be fixed.');
        if (s.report) more.push('A report (CSV) is in the folder.');

        const box = $('batchSummary');
        box.className = `batch-summary${broken || stopped ? ' warn' : ''}`;
        box.innerHTML = `<strong>${esc(head)}</strong>${more.length ? `<span class="hint">${esc(more.join(' '))}</span>` : ''}`;
        $('batchNow').innerHTML = '';
        $('btnBatchPause').classList.add('hidden');
        $('btnBatchStop').classList.add('hidden');
        $('btnBatchOpenFolder').classList.toggle('hidden', !(s.folder || folder));
        if (s.folder) folder = s.folder;
        $('btnBatchClose').classList.remove('hidden');
        $('btnBatchClose').focus();

        toast(stopped ? 'Batch fix stopped' : 'Batch fix finished',
            `${head}${s.report ? ' A report (CSV) is in the folder.' : ''}`,
            broken || stopped ? 'warn' : 'ok', 15000);
        setStatus(head, broken || stopped ? 'rejected' : 'ok', 8000);
    }

    function close() {
        clearTimeout(pollTimer);
        pollTimer = null;
        running = false;
        $('batchCover').classList.add('hidden');
        $('batchCover').classList.remove('paused');
        if (window.viewer && window.viewer.setIdle) window.viewer.setIdle(false);
        sync();
        const b = $('btnBatch');
        if (b && !b.disabled) b.focus();
    }

    /* ---------- Pause, Resume, Stop ---------- */
    async function send(name, failure) {
        asking = true;
        $('btnBatchPause').disabled = true;
        $('btnBatchStop').disabled = true;
        let res;
        try { res = await api()[name](); } catch (e) { res = { success: false, error: `${failure} (${e.message || e}). Try again.` }; }
        asking = false;
        if (!res || !res.success) {
            const message = (res && res.error) || `${failure}. Try again.`;
            toast(failure, message, 'error');
            setStatus(message, 'error', 6000);
        }
        poll();
    }

    function pauseOrResume() {
        if ($('btnBatchPause').textContent === 'Resume') send('batch_resume', 'The batch did not carry on');
        else send('batch_pause', 'The batch did not pause');
    }

    const STOP_QUESTION = 'Stop the batch?';

    /* The batch can end on its own while the question is up; then it no longer applies. */
    function withdrawStopQuestion() {
        if ($('modal') && !$('modal').classList.contains('hidden') && $('modalTitle').textContent === STOP_QUESTION) {
            $('modal').classList.add('hidden');
        }
    }

    function askStop() {
        const go = () => { if (running && !ended) send('batch_stop', 'The batch did not stop'); };
        const text = 'The model being worked on now is not saved; finished ones are kept.';
        if (app().openModal) {
            app().openModal(STOP_QUESTION, `<p>${text}</p>`, [
                { label: 'Keep going' },
                { label: 'Stop the batch', primary: true, action: go },
            ]);
        } else if (window.confirm(`Stop the batch? ${text}`)) {
            go();
        }
    }

    async function openFolder() {
        if (!folder) return;
        let res;
        try { res = await api().open_folder(folder); } catch (e) { res = { success: false, error: `The folder did not open (${e.message || e}). It is ${folder}` }; }
        if (res && res.success === false) toast('The folder did not open', res.error || `Open it in Explorer: ${folder}`, 'warn');
    }

    /* After a reload, a batch already under way shows again. */
    async function resumeIfRunning() {
        const a = api();
        if (!a || typeof a.batch_status !== 'function' || running) return;
        let s;
        try { s = await a.batch_status(); } catch { return; }
        if (!s || !s.success || !LIVE.has(s.state) || running) return;
        begin(s.folder, s.total);
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        loadPrefs();
        $('btnBatch').addEventListener('click', choose);

        $('btnBatchDialogClose').addEventListener('click', () => dialog(null));
        $('btnBatchNoneClose').addEventListener('click', () => dialog(null));
        $('btnBatchNoneAgain').addEventListener('click', () => { dialog(null); choose(); });
        $('btnBatchScopeCancel').addEventListener('click', () => dialog(null));
        $('btnBatchHere').addEventListener('click', () => options(false));
        $('btnBatchAll').addEventListener('click', () => options(true));
        $('btnBatchCancel').addEventListener('click', () => dialog(null));
        $('btnBatchStart').addEventListener('click', start);
        $('batchDialog').addEventListener('click', e => { if (e.target === $('batchDialog')) dialog(null); });
        window.addEventListener('keydown', e => {
            if (e.key === 'Escape' && !$('batchDialog').classList.contains('hidden')) dialog(null);
        });

        // Every choice is remembered the moment it is made.
        const changed = () => { readPrefs(); savePrefs(); syncOptions(); };
        ['chkBatchSlivers', 'chkBatchStrict', 'chkBatchQuads', 'selBatchFormat'].forEach(id => $(id).addEventListener('change', changed));
        document.querySelectorAll('input[name="batchReduce"]').forEach(r => r.addEventListener('change', changed));
        // Clicking or typing in a number chooses the line it is on. (Not on focus: tabbing
        // past the box must not change the choice.)
        for (const [box, radio] of [['numBatchPercent', 'radBatchReducePercent'], ['numBatchFaces', 'radBatchReduceFaces']]) {
            $(box).addEventListener('pointerdown', () => { if (!$(radio).checked) { $(radio).checked = true; changed(); } });
            $(box).addEventListener('input', () => { $(radio).checked = true; changed(); });
            $(box).addEventListener('change', () => { changed(); showPrefs(); });   // shows the number as it will be used
        }

        $('btnBatchPause').addEventListener('click', pauseOrResume);
        $('btnBatchStop').addEventListener('click', askStop);
        $('btnBatchOpenFolder').addEventListener('click', openFolder);
        $('btnBatchClose').addEventListener('click', close);
        const list = $('batchList');
        ['wheel', 'pointerdown', 'keydown'].forEach(ev => list.addEventListener(ev, () => { listTouched = Date.now(); }, { passive: true }));

        // Not while a model pack is being made: its button turns into Cancel (and loses
        // btn-primary) for exactly as long as it works.
        const pack = $('btnPack');
        if (pack) {
            const watch = () => { packBusy = !pack.classList.contains('btn-primary'); sync(); };
            new MutationObserver(watch).observe(pack, { attributes: true, attributeFilter: ['class'] });
            watch();
        }
        sync();

        const ready = setInterval(() => {
            if (api()) { clearInterval(ready); resumeIfRunning(); }
        }, 300);
    });
})();
