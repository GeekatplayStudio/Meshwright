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
    const t = (key, params) => window.t(key, params);

    const REMEMBER = 'meshwright.batch.choices';
    const DEFAULTS = { slivers: true, strict: true, reduce: 'none', percent: 50, faces: 100000, quads: false, format: 'same' };
    const REDUCE = ['none', 'percent', 'faces'];
    const FORMATS = ['same', 'stl', '3mf', 'obj', 'glb'];       // each has its batch.format_hint.<format>
    const POLL_MS = 700, POLL_SLOW_MS = 3000;
    const LIVE = new Set(['running', 'paused', 'stopping']);
    const STATES = new Set(['running', 'paused', 'stopping', 'done', 'stopped', 'idle']);   // batch.state.<state>
    /* Each row's mark, and the id of what it means (batch.mark.<status>). */
    const MARKS = {
        waiting: '·',
        working: '<span class="batch-spin"></span>',
        fixed: '✓',
        failed: '✗',
        stopped: '–',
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
    let paused = false;           // the last answer said paused, so the button says Resume

    /* ---------- words and numbers ---------- */
    const number = (x, digits) => window.meshwrightI18n.number(x, digits);
    const num = n => number(Number(n), 0);
    const models = n => t('batch.models', { count: Number(n), n: num(n) });

    function size(mb) {
        mb = Number(mb) || 0;
        if (mb >= 1024) return t('batch.size.gb', { value: number(mb / 1024, 1) });
        if (mb >= 10) return t('batch.size.mb', { value: number(Math.round(mb), 0) });
        if (mb >= 0.1) return t('batch.size.mb', { value: number(mb, 1) });
        return t('batch.size.under');
    }

    /* The running clock, as the progress toasts write it: 42s, 3m 12s, 1h 05m. */
    function clock(s) {
        s = Math.max(0, Math.round(Number(s) || 0));
        if (s < 60) return t('batch.clock.s', { s });
        if (s < 3600) return t('batch.clock.ms', { m: Math.floor(s / 60), s: s % 60 });
        return t('batch.clock.hm', { h: Math.floor(s / 3600), m: String(Math.floor((s % 3600) / 60)).padStart(2, '0') });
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
        $('selBatchFormat').title = prefs.quads ? t('batch.quads.format_tip') : '';
        $('batchQuadsHint').textContent = !prefs.quads
            ? t('batch.quads.off')
            : reduce === 'faces'
                ? t('batch.quads.faces')
                : reduce === 'percent'
                    ? t('batch.quads.percent')
                    : t('batch.quads.none');
        $('batchFormatHint').textContent = prefs.quads
            ? t('batch.quads.format_note')
            : t(`batch.format_hint.${prefs.format}`);
    }

    /* ---------- the button in the toolbar ---------- */
    function sync() {
        const b = $('btnBatch');
        if (!b) return;
        b.disabled = running || picking || packBusy;
        b.title = running ? t('batch.button.running')
            : packBusy ? t('batch.button.pack_busy') : t('chrome.batch_tip');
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
        toast(t('batch.failed_title'), message, 'error');
        setStatus(message, 'error', 8000);
    }

    async function choose() {
        if (running || packBusy) return;
        const a = api();
        if (!a || typeof a.batch_choose_folder !== 'function' || typeof a.batch_scan !== 'function') {
            failed(t('batch.missing'));
            return;
        }
        picking = true;
        sync();
        let picked;
        try { picked = await a.batch_choose_folder(); } catch (e) { picked = { success: false, error: t('batch.choose_failed_detail', { error: e.message || e }) }; }
        if (!picked || !picked.success) { failed((picked && picked.error) || t('batch.choose_failed')); return; }
        if (!picked.folder) { dialog(null); return; }            // the person cancelled

        setStatus(t('batch.looking'));
        let found;
        try { found = await a.batch_scan(picked.folder); } catch (e) { found = { success: false, error: t('batch.scan_failed_detail', { error: e.message || e }) }; }
        if (!found || !found.success) { failed((found && found.error) || t('batch.scan_failed')); return; }
        setStatus(t('batch.found', { models: models((found.all && found.all.count) || 0) }), 'ok', 2500);
        scan = found;
        try { ask(); } catch (e) { failed(t('batch.ask_failed', { error: e.message || e })); }
    }

    function skippedLine() {
        const n = Number(scan.skipped_fixed) || 0;
        return n > 0 ? t('batch.skipped', { count: n, n: num(n) }) : '';
    }

    function ask() {
        const here = scan.here || { count: 0, mb: 0 }, all = scan.all || { count: 0, mb: 0 };
        $('batchDialogFolder').textContent = scan.folder || '';
        $('batchDialogFolder').title = scan.folder || '';

        if (!all.count) {
            const skipped = Number(scan.skipped_fixed) || 0;
            if (skipped) {
                $('batchNoneText').textContent = t('batch.none.all_fixed', { count: skipped, n: num(skipped) });
                $('batchNoneHint').textContent = t('batch.none.all_fixed_hint');
            } else {
                $('batchNoneText').textContent = scan.has_subfolders
                    ? t('batch.none.with_subfolders')
                    : t('batch.none.here');
                $('batchNoneHint').textContent = t('batch.none.hint');
            }
            dialog('none');
            return;
        }

        // Asked only when the answer makes a difference.
        if (scan.has_subfolders && all.count > here.count) {
            $('batchCounts').textContent = t('batch.scope.counts', {
                here: models(here.count), here_size: size(here.mb), all: models(all.count), all_size: size(all.mb) });
            $('btnBatchHere').disabled = !here.count;
            $('btnBatchHere').title = here.count ? '' : t('batch.scope.none_here_tip');
            const notes = [];
            if (!here.count) notes.push(t('batch.scope.none_here'));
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
        // The words are the catalogue's own; only what is filled in comes from outside.
        $('batchChosen').innerHTML = t(withSubfolders ? 'batch.chosen_sub' : 'batch.chosen',
            { models: `<strong>${esc(models(pick.count))}</strong>`, size: esc(size(pick.mb)) })
            + (skipped ? ` <span class="hint">${esc(skipped)}</span>` : '');
        $('batchNameNote').innerHTML = `${esc(t('batch.dlg.name_1'))} <span class="mono">${esc(t('batch.name_stem'))}-GS-${stamp()}-fixed</span>`
            + esc(t('batch.dlg.name_2'));
        $('btnBatchStart').textContent = t('batch.start', { count: Number(pick.count), n: num(pick.count) });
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
            res = { success: false, error: t('batch.start_failed_detail', { error: e.message || e }) };
        } finally {
            button.disabled = false;
        }
        if (!res || !res.success) {
            problem.textContent = (res && res.error) || t('batch.start_failed');
            problem.classList.remove('hidden');
            return;
        }
        dialog(null);
        begin(scan.folder, res.total);
        toast(t('batch.started'), t('batch.started_body', { models: models(Number(res.total) || 0) }), 'info', 6000);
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
        setStatus(t('batch.status', { finished: num(0), total: num(Number(total) || 0) }));
        sync();
        poll();
    }

    function progress(finished, total, state) {
        const bar = $('batchBar');
        bar.className = `batch-bar ${state}`;
        bar.setAttribute('aria-valuemax', String(total));
        bar.setAttribute('aria-valuenow', String(Math.min(finished, total)));
        bar.setAttribute('aria-valuetext', t('batch.bar_text', { count: total, finished: num(finished), total: num(total) }));
        $('batchBarFill').style.width = `${total ? Math.min(100, 100 * finished / total) : 0}%`;
        $('batchCount').textContent = t('batch.count', { finished: num(finished), total: num(total) });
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
        box.innerHTML = esc(t('batch.lost', { error }))
            + `<span class="hint">${esc(t('batch.lost_hint'))}</span>`;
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
        badge.textContent = STATES.has(state) ? t(`batch.state.${state}`) : '';
        $('batchCover').classList.toggle('paused', state === 'paused');
        progress(finished, total, state);

        const elapsed = Number(s.elapsed_s) || 0;
        let times;
        if (!live) times = t('batch.time.took', { time: clock(elapsed) });
        else if (state === 'paused') times = t('batch.time.paused', { time: clock(elapsed) });
        else if (s.eta_s != null && Number.isFinite(Number(s.eta_s))) times = t('batch.time.left', { time: clock(elapsed), left: clock(s.eta_s) });
        else times = t('batch.time.unknown', { time: clock(elapsed) });
        $('batchTimes').textContent = times;

        const c = s.current;
        const now = $('batchNow');
        if (live && c && c.rel) {
            const took = Number(c.step_elapsed_s) || 0;
            const slow = state === 'running' && took > 300
                ? `<span class="batch-now-note">${esc(t('batch.now.slow'))}</span>` : '';
            now.innerHTML = `<span class="batch-now-label">${esc(t(state === 'paused' ? 'batch.now.paused_at' : 'batch.now.now'))}</span>`
                + `<span class="batch-now-name" title="${esc(c.rel)}">${esc(c.rel)}</span>`
                + `<span class="batch-now-step">${esc(c.step || t('batch.working'))}</span>`
                + `<span class="batch-now-time mono">${clock(took)}</span>${slow}`;
        } else if (state === 'stopping') {
            now.innerHTML = `<span class="batch-now-label">${esc(t('batch.now.stopping'))}</span>`;
        } else {
            now.innerHTML = '';
        }

        const pause = $('btnBatchPause'), stop = $('btnBatchStop');
        paused = state === 'paused';
        pause.textContent = paused ? t('batch.resume') : t('batch.pause');
        pause.title = paused ? t('batch.resume_tip') : t('batch.pause_tip');
        pause.disabled = asking || !(state === 'running' || state === 'paused');
        stop.disabled = asking || !(state === 'running' || state === 'paused');

        renderList(items, c);
        if (live) setStatus(t(state === 'paused' ? 'batch.status_paused' : 'batch.status', { finished: num(finished), total: num(total) }));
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
        const glyph = MARKS[status], label = esc(t(`batch.mark.${status}`));
        const meta = [];
        if (status === 'working') meta.push(`${esc(step || t('batch.working'))}…`);
        if (status !== 'waiting' && status !== 'working') {
            if (it.faces_before != null && it.faces_after != null) {
                meta.push(esc(t('batch.row.faces', { before: num(it.faces_before), after: num(it.faces_after) })));
            }
            const sb = score(it.score_before), sa = score(it.score_after);
            if (sb != null && sa != null) meta.push(esc(t('batch.row.score', { before: sb, after: sa })));
            if (it.seconds != null) meta.push(esc(clock(it.seconds)));
        }
        let detail = '';
        if (status === 'fixed' && it.output_rel) detail = esc(t('batch.row.saved_as', { file: it.output_rel }));
        else if (status === 'failed') detail = esc(it.message || t('batch.row.failed'));
        else if (status === 'stopped') {
            detail = esc(it.message || (it.rel === workingRel || it.seconds != null || it.faces_before != null
                ? t('batch.row.stopped_part_way')
                : t('batch.row.not_reached')));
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
        if (s.state === 'idle' && !fixed && !broken) head = t('batch.end.idle');
        else if (!fixed && !broken) head = t('batch.end.none_finished', { time: took });
        else {
            const parts = [t('batch.end.fixed', { count: fixed, n: num(fixed) })];
            if (broken) parts.push(t('batch.end.failed', { count: broken, n: num(broken) }));
            head = t(stopped ? 'batch.end.stopped' : 'batch.end.done', { parts: parts.join(', '), time: took });
        }
        const more = [];
        if (stopped && left) more.push(t('batch.end.left', { count: left, n: num(left) }));
        if (fixed) more.push(t('batch.end.where'));
        if (broken) more.push(t('batch.end.why'));
        if (s.report) more.push(t('batch.end.report'));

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

        toast(t(stopped ? 'batch.stopped_title' : 'batch.finished_title'),
            `${head}${s.report ? ` ${t('batch.end.report')}` : ''}`,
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
        try { res = await api()[name](); } catch (e) { res = { success: false, error: t('batch.ask.failed_detail', { failure, error: e.message || e }) }; }
        asking = false;
        if (!res || !res.success) {
            const message = (res && res.error) || t('batch.ask.failed', { failure });
            toast(failure, message, 'error');
            setStatus(message, 'error', 6000);
        }
        poll();
    }

    function pauseOrResume() {
        if (paused) send('batch_resume', t('batch.ask.resume_failed'));
        else send('batch_pause', t('batch.ask.pause_failed'));
    }

    const stopQuestion = () => t('batch.stop.title');

    /* The batch can end on its own while the question is up; then it no longer applies. */
    function withdrawStopQuestion() {
        if ($('modal') && !$('modal').classList.contains('hidden') && $('modalTitle').textContent === stopQuestion()) {
            $('modal').classList.add('hidden');
        }
    }

    function askStop() {
        const go = () => { if (running && !ended) send('batch_stop', t('batch.ask.stop_failed')); };
        const text = t('batch.stop.text');
        if (app().openModal) {
            app().openModal(stopQuestion(), `<p>${esc(text)}</p>`, [
                { label: t('batch.stop.keep_going') },
                { label: t('batch.stop.go'), primary: true, action: go },
            ]);
        } else if (window.confirm(`${stopQuestion()} ${text}`)) {
            go();
        }
    }

    async function openFolder() {
        if (!folder) return;
        let res;
        try { res = await api().open_folder(folder); } catch (e) { res = { success: false, error: t('batch.folder.failed_detail', { error: e.message || e, folder }) }; }
        if (res && res.success === false) toast(t('batch.folder.failed'), res.error || t('batch.folder.explorer', { folder }), 'warn');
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
            if (api() && typeof api().batch_status === 'function') { clearInterval(ready); resumeIfRunning(); }
        }, 300);
    });
})();
