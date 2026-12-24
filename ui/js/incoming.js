/*
 * Models that arrive by themselves, and the folder they can arrive from.
 *
 * The engine pushes models the person did not pick in the window: a watched folder
 * found them, ComfyUI's Send to Meshwright node or an AI assistant sent them, or
 * Windows' "Open with" named them (app.py `incoming`). They queue here and open one
 * after another, as if each had been dropped in, through app.js's loadFile with the
 * "incoming" target: a file saved over since its tab opened it opens beside it.
 *
 * Nothing opens over a dialog, while a model pack or a batch has the view, or while a
 * model is being opened: the queue waits and tries again, with one quiet toast saying
 * how many are waiting, rather than a "tabs are paused" toast for every model.
 *
 * Also here: the "Watch a folder" dialog (with Send to Meshwright's on/off), the
 * "Watching: folder" chip in the top bar, and the engine's notes about the watch.
 *
 * window.meshwrightIncoming.logic is the part without a page (tests/test_incoming_logic.cjs).
 */
/* global t */   // i18n.js: the window's words in the language in use
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};

    /* ---------------------------------------------------------------- the logic */

    const CAP = 20;                     // models waiting at most; more are not opened
    const RETRY_MS = 700;               // how often a waiting queue looks again

    /* The same file, however its path was written: case and slashes do not count on Windows. */
    const keyOf = path => String(path == null ? '' : path).trim().replace(/\//g, '\\').replace(/\\+$/, '').toLowerCase();

    /* The last part of a path: "dragon.glb"; a drive on its own stays "D:". */
    function baseName(path) {
        const s = String(path == null ? '' : path).trim().replace(/[\\/]+$/, '');
        return s.split(/[\\/]/).pop() || s;
    }

    /**
     * Put `paths` from `source` at the back of `items` (changed in place): a path
     * already waiting is not added twice, and nothing goes past `cap`.
     * Returns {added, duplicates, dropped}.
     */
    function enqueue(items, paths, source, cap = CAP) {
        const out = { added: 0, duplicates: 0, dropped: 0 };
        const waiting = new Set(items.map(it => keyOf(it.path)));
        for (const raw of Array.isArray(paths) ? paths : [paths]) {
            const path = String(raw == null ? '' : raw).trim();
            if (!path) continue;
            const key = keyOf(path);
            if (waiting.has(key)) { out.duplicates += 1; continue; }
            if (items.length >= cap) { out.dropped += 1; continue; }
            items.push({ path, source: source || 'other' });
            waiting.add(key);
            out.added += 1;
        }
        return out;
    }

    // English writes its numbers as it always has; another language through i18n.js.
    const whole = n => (typeof window !== 'undefined' && window.meshwrightI18n && window.meshwrightI18n.language() !== 'en'
        ? window.meshwrightI18n.number(n) : Number(n).toLocaleString());

    /* Why a model cannot open now, or '' when it can. `lock` is tabs.js's lockReason(). */
    function blockedBy({ bridge = true, dialog = false, lock = '', opening = false } = {}) {
        if (!bridge) return 'bridge';
        if (lock) return /batch/i.test(lock) ? 'batch' : 'pack';
        if (dialog) return 'dialog';
        if (opening) return 'opening';
        return '';
    }

    /* The quiet toast while models wait: {title, body}, or null when none wait. */
    function waitingText(count, reason) {
        const n = Math.max(0, Math.floor(Number(count) || 0));
        if (!n) return null;
        const title = t('incoming.waiting', { count: n, n: whole(n) });
        const one = n === 1 ? 1 : 0;        // "it" or "they": one model, or several
        const when = {
            bridge: () => t('incoming.when.bridge', { count: one }),
            pack: () => t('incoming.when.pack', { count: one }),
            batch: () => t('incoming.when.batch', { count: one }),
            dialog: () => t('incoming.when.dialog', { count: one }),
            opening: () => t('incoming.when.opening', { count: one }),
        }[reason];
        const body = when ? when() : t('incoming.when.other', { count: one });
        return { title, body };
    }

    /* Where a model came from, said as it opens; '' for "Open with" (the person chose it). */
    function arrivalText(source, name) {
        const what = name || t('incoming.a_model');
        switch (source) {
            case 'watch': return t('incoming.from.watch', { name: what });
            case 'comfyui': return t('incoming.from.comfyui', { name: what });
            case 'assistant': return t('incoming.from.assistant', { name: what });
            case 'open-with': return '';
            case 'drop': case 'drop-tab': return '';     // dropped in by the person: nothing to explain
            default: return t('incoming.from.other', { name: what });
        }
    }

    /* The tab a model from `source` opens in (app.js loadFile's `target`). */
    function targetFor(source) {
        return { drop: 'new', 'drop-tab': 'new_tab' }[source] || 'incoming';
    }

    function droppedText(n, cap = CAP) {
        const k = Math.max(0, Math.floor(Number(n) || 0));
        if (!k) return '';
        return t('incoming.dropped', { count: k, n: whole(k), cap });
    }

    /* The top bar's chip: {show, label, title}. */
    function chipText(status) {
        const s = status || {};
        if (!s.watching || !s.folder) return { show: false, label: '', title: '' };
        return {
            show: true,
            label: t('incoming.chip', { name: baseName(s.folder) }),
            title: s.subfolders ? t('incoming.chip_title_sub', { folder: s.folder }) : t('incoming.chip_title', { folder: s.folder }),
        };
    }

    /* The line under the folder box in the dialog. */
    function stateText(status) {
        const s = status || {};
        if (s.watching && s.folder) {
            const n = Math.max(0, Math.floor(Number(s.opened) || 0));
            const sofar = n ? t('incoming.opened_so_far', { count: n, n: whole(n) })
                : t('incoming.open_by_themselves');
            return s.subfolders ? t('incoming.watching_sub', { folder: s.folder, sofar })
                : t('incoming.watching', { folder: s.folder, sofar });
        }
        if (s.stopped_because) return t('incoming.stopped_because', { reason: s.stopped_because });
        return t('incoming.not_watching');
    }

    /* Send to Meshwright's state: {state, note}. */
    function receiveText(status) {
        const s = status || {};
        if (s.receive_on == null) return { state: '', note: '' };
        if (!s.receive_on) return { state: t('incoming.receive_off'), note: '' };
        if (s.receiving) return { state: t('incoming.receive_listening'), note: '' };
        return {
            state: t('incoming.receive_off'),
            note: t('incoming.receive_refused'),
        };
    }

    /* ComfyUI's output folder from the path typed into the nodes installer, or ''. Best
       effort: "…\ComfyUI", "…\ComfyUI_windows_portable" and "…\custom_nodes" are known. */
    function comfyOutput(path) {
        const s = String(path == null ? '' : path).trim().replace(/^"|"$/g, '').replace(/[\\/]+$/, '');
        if (!s) return '';
        const sep = s.includes('/') && !s.includes('\\') ? '/' : '\\';
        const last = baseName(s).toLowerCase();
        if (last === 'custom_nodes') return `${s.slice(0, -'custom_nodes'.length).replace(/[\\/]+$/, '')}${sep}output`;
        if (last === 'comfyui_windows_portable') return `${s}${sep}ComfyUI${sep}output`;
        if (last === 'comfyui') return `${s}${sep}output`;
        return '';
    }

    /**
     * The queue itself, with the page passed in so it can be tested without one:
     *   open(item) -> promise   opens one model (loadFile)
     *   blocked() -> reason     why not now ('' when it may open)
     *   arrived(item)           says where it came from, as it starts to open
     *   wait({title, body}|null) the quiet "waiting" toast, or null to take it away
     *   note(text)              a model was not taken (the queue was full)
     *   later(fn, ms)           setTimeout
     */
    function createQueue(deps) {
        const items = [];
        const cap = deps.cap || CAP;
        let running = false;            // one of ours is opening
        let timer = null;               // a look again is due
        let shown = '';                 // the waiting toast's words, as last shown

        function showWait(reason) {
            const w = waitingText(items.length, reason);
            const words = w ? `${w.title}\n${w.body}` : '';
            if (words === shown) return;     // not shown again after the person closed it
            shown = words;
            deps.wait(w);
        }

        function pump() {
            if (timer) return;
            if (running) { showWait('opening'); return; }       // dropped while one opens: say it is waiting
            if (!items.length) { showWait(''); return; }
            const why = deps.blocked();
            if (why) {
                showWait(why);
                timer = deps.later(() => { timer = null; pump(); }, deps.retryMs || RETRY_MS);
                return;
            }
            const item = items.shift();
            running = true;
            showWait(items.length ? 'opening' : '');
            try { deps.arrived(item); } catch { /* a word unsaid stops nothing */ }
            let done;
            try { done = Promise.resolve(deps.open(item)); } catch (e) { done = Promise.reject(e); }
            return done.catch(() => {}).then(() => { running = false; pump(); });
        }

        function add(paths, source) {
            const got = enqueue(items, paths, source, cap);
            if (got.dropped) deps.note(droppedText(got.dropped, cap));
            pump();
            return got;
        }

        return {
            add, pump,
            get size() { return items.length; },
            get running() { return running; },
            paths: () => items.map(it => it.path),
        };
    }

    const logic = {
        CAP, RETRY_MS, keyOf, baseName, enqueue, blockedBy, waitingText, arrivalText, targetFor, droppedText,
        chipText, stateText, receiveText, comfyOutput, createQueue,
    };

    /* ------------------------------------------------------------- the queue */
    const anyDialog = () => !!document.querySelector('.modal:not(.hidden)');

    const queue = createQueue({
        // A dropped file opens as Open does (an untouched tab gives it its place); the
        // others dropped with it each in a tab of their own.
        open: item => (app().load ? app().load(item.path, targetFor(item.source)) : null),
        blocked: () => {
            const tabsMod = window.meshwrightTabs;
            return blockedBy({
                bridge: !!api() && typeof api().load_model_file === 'function',
                dialog: anyDialog(),
                // What holds the view, not its words: those are in the language in use.
                lock: tabsMod && tabsMod.lockKind ? tabsMod.lockKind() : (tabsMod && tabsMod.lockReason ? tabsMod.lockReason() : ''),
                opening: !!app().opening,
            });
        },
        arrived: item => {
            const words = arrivalText(item.source, baseName(item.path));
            if (words && app().toast) app().toast('incoming-from', { kind: 'info', title: words, ms: 5000 });
        },
        wait: w => {
            const mw = app();
            if (w && mw.toast) mw.toast('incoming-wait', { kind: 'info', title: w.title, body: w.body, sticky: true });
            else if (!w && mw.dismissToast) mw.dismissToast('incoming-wait');
        },
        note: text => {
            if (app().toast) app().toast('incoming-dropped', { kind: 'warn', title: t('incoming.dropped_title'), body: text, ms: 14000 });
        },
        later: (fn, ms) => setTimeout(fn, ms),
    });

    /* ------------------------------------------------- the watch and its chip */
    let last = {};                       // the latest watch_status, merged with any note's

    function apply(status) {
        if (!status) return;
        last = Object.assign({}, last, status);
        const chip = chipText(last);
        const btn = $('btnWatching');
        if (btn) {
            btn.classList.toggle('hidden', !chip.show);
            $('watchingLabel').textContent = chip.label;
            btn.title = chip.title;
            if (chip.show) btn.setAttribute('aria-label', t('incoming.chip_aria', { label: chip.label }));
            else btn.removeAttribute('aria-label');
        }
        if (watchUp()) drawDialog();
    }

    async function refresh() {
        const a = api();
        if (!a || typeof a.watch_status !== 'function') return null;
        try {
            const res = await a.watch_status();
            if (res && res.success) apply(res);
            return res;
        } catch { return null; }
    }

    /* ----------------------------------------------------- the watch dialog */
    let opener = null;                   // what had focus before the dialog, to go back to
    let typed = false;                   // the person has changed the folder box
    let calling = false;                 // a call to the engine is under way

    const watchUp = () => !$('watchFolder').classList.contains('hidden');

    function watchError(message) {
        const box = $('watchError');
        box.textContent = message || '';
        box.classList.toggle('hidden', !message);
    }

    function drawDialog() {
        $('watchState').textContent = stateText(last);
        $('btnWatchStop').classList.toggle('hidden', !last.watching);
        const r = receiveText(last);
        $('receiveOn').checked = last.receive_on !== false;
        $('receiveState').textContent = r.state;
        $('receiveState').classList.toggle('on', !!(last.receive_on && last.receiving));
        $('receiveNote').textContent = r.note;
        $('receiveNote').classList.toggle('hidden', !r.note);
    }

    function fill(prefill) {
        const folder = prefill || (last.watching ? last.folder : last.remembered) || '';
        $('watchPath').value = folder;
        if (last.watching) $('watchSub').checked = !!last.subfolders;
    }

    /* The dialog, with `prefill` in the folder box (else the folder watched, or last chosen). */
    function openWatch(prefill) {
        if (!api()) { if (app().setStatus) app().setStatus(t('app.no_bridge'), 'error', 4000); return; }
        if (window.meshwrightBrowser && window.meshwrightBrowser.isOpen()) window.meshwrightBrowser.close();
        const active = document.activeElement;
        opener = active && active !== document.body ? active : null;
        typed = false;
        watchError('');
        fill(prefill);
        drawDialog();
        $('watchFolder').classList.remove('hidden');
        $('watchPath').focus();
        $('watchPath').select();
        // What the engine says now; the box is only refilled if nothing was typed in it yet.
        refresh().then(() => { if (watchUp() && !typed && !prefill) fill(''); });
    }

    function closeWatch() {
        $('watchFolder').classList.add('hidden');
        const back = opener;
        opener = null;
        // Back to where the person was, if that is still on screen (not the Open dialog it came from).
        if (back && back.isConnected && back.offsetParent !== null && !anyDialog()) {
            try { back.focus(); } catch { /* nothing to go back to */ }
        }
    }

    async function chooseFolder() {
        const a = api();
        if (!a || calling) return;
        let folder = '';
        try { folder = await a.select_folder_dialog(); } catch { folder = ''; }
        if (folder) { $('watchPath').value = folder; typed = true; watchError(''); }
        $('watchPath').focus();
    }

    function busy(on) {
        calling = on;
        for (const id of ['btnWatchStart', 'btnWatchStop', 'btnWatchChoose', 'receiveOn']) $(id).disabled = on;
        $('watchFolder').setAttribute('aria-busy', on ? 'true' : 'false');
    }

    async function startWatch() {
        if (calling) return;
        const folder = $('watchPath').value.trim();
        watchError('');
        if (!folder) { watchError(t('incoming.type_folder')); $('watchPath').focus(); return; }
        const a = api();
        if (!a) { watchError(t('link.lost_touch')); return; }
        busy(true);
        let res;
        try {
            res = await a.watch_start(folder, $('watchSub').checked);
        } catch (e) {
            res = { success: false, error: t('incoming.start_failed_because', { error: e.message }) };
        } finally {
            busy(false);
        }
        if (!res || !res.success) {
            // The engine words its refusals for the person: shown as they are.
            watchError((res && res.error) || t('incoming.start_failed'));
            $('watchPath').focus();
            return;
        }
        apply(res);
        closeWatch();
        const mw = app();
        if (mw.toast) {
            mw.toast('watch-on', {
                kind: 'ok', title: t('incoming.watching_title', { name: baseName(res.folder) }),
                body: t('incoming.watching_body'),
                ms: 8000,
            });
        }
    }

    async function stopWatch() {
        if (calling) return;
        const a = api();
        if (!a) { watchError(t('link.lost_touch')); return; }
        const was = last.folder;
        busy(true);
        let res;
        try {
            res = await a.watch_stop();
        } catch (e) {
            res = { success: false, error: t('incoming.stop_failed_because', { error: e.message }) };
        } finally {
            busy(false);
        }
        if (!res || !res.success) { watchError((res && res.error) || t('incoming.stop_failed')); return; }
        apply(res);
        closeWatch();
        if (app().setStatus) app().setStatus(was ? t('incoming.stopped_watching', { name: baseName(was) }) : t('incoming.not_watching_short'), 'ok', 4000);
    }

    async function setReceive() {
        const a = api();
        const want = $('receiveOn').checked;
        if (!a) { $('receiveOn').checked = !want; return; }
        busy(true);
        let res;
        try {
            res = await a.receive_set(want);
        } catch (e) {
            res = { success: false, error: t('incoming.change_failed_because', { error: e.message }) };
        } finally {
            busy(false);
        }
        if (!res || !res.success) {
            $('receiveOn').checked = !want;
            $('receiveNote').textContent = (res && res.error) || t('incoming.change_failed');
            $('receiveNote').classList.remove('hidden');
            return;
        }
        apply(res);
    }

    /* --------------------------------------------- what the engine pushes */
    function incoming(msg) {
        const m = msg || {};
        const paths = Array.isArray(m.paths) ? m.paths : (m.paths ? [m.paths] : []);
        queue.add(paths, m.source || 'other');
        // A watched folder found it: the chip's count moves on.
        if (m.source === 'watch') refresh();
    }

    function incomingNote(msg) {
        const m = msg || {};
        if (m.watch) apply(m.watch);
        const text = String(m.text || '').trim();
        if (!text) return;
        const mw = app();
        if (m.kind === 'error') {
            if (watchUp()) watchError(text);
            if (mw.toast) {
                mw.toast('watch-note', {
                    kind: 'error', title: t('incoming.stopped_title'),
                    body: t('incoming.stopped_body', { text }),
                    ms: 16000,
                });
            }
        } else if (mw.toast) {
            mw.toast('watch-note', { kind: 'info', title: String(m.title || t('incoming.watched_folder')), body: text, ms: 12000 });
        }
    }

    /* ---------------------------------------------------------------- wiring */
    document.addEventListener('DOMContentLoaded', () => {
        // app.js made window.meshwright in its own DOMContentLoaded, which ran first.
        if (window.meshwright) Object.assign(window.meshwright, { incoming, incomingNote });

        $('btnWatchStart').addEventListener('click', startWatch);
        $('btnWatchStop').addEventListener('click', stopWatch);
        $('btnWatchCancel').addEventListener('click', closeWatch);
        $('btnWatchClose').addEventListener('click', closeWatch);
        $('btnWatchChoose').addEventListener('click', chooseFolder);
        $('watchFolder').addEventListener('click', e => { if (e.target === $('watchFolder')) closeWatch(); });
        $('watchPath').addEventListener('input', () => { typed = true; watchError(''); });
        $('receiveOn').addEventListener('change', setReceive);
        $('btnReceiveInstall').addEventListener('click', () => {
            closeWatch();
            if (app().showComfyUIInstaller) app().showComfyUIInstaller();
        });
        $('btnWatching').addEventListener('click', () => openWatch(''));
        const fromBrowser = $('btnBrowseWatch');
        if (fromBrowser) fromBrowser.addEventListener('click', () => openWatch(''));

        // Keys, in the capture phase like the other dialogs: the dialog answers first,
        // and nothing reaches the shortcuts of the app behind it.
        document.addEventListener('keydown', e => {
            if (!watchUp()) return;
            if (e.key === 'Escape') { e.preventDefault(); closeWatch(); }
            else if (e.key === 'Enter' && e.target === $('watchPath')) { e.preventDefault(); startWatch(); }
            e.stopPropagation();
        }, true);

        // The chip, once the engine can answer. A folder watched last time is taken up
        // again just after the page is ready, so it is asked a couple more times early on.
        let started = false;
        const begin = () => {
            if (started) return;
            if (!api() || typeof api().watch_status !== 'function') return;
            started = true;
            refresh();
            setTimeout(refresh, 1500);
            setTimeout(refresh, 5000);
        };
        begin();
        window.addEventListener('pywebviewready', () => setTimeout(begin, 0));
        const ready = setInterval(() => { begin(); if (started) clearInterval(ready); }, 300);
        setTimeout(() => clearInterval(ready), 60000);
    });

    window.meshwrightIncoming = {
        logic, openWatch, refresh,
        get waiting() { return queue.size; },
        isOpen: () => watchUp(),
    };
})();
