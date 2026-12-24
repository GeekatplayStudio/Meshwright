/* Meshwright — updates — Geekatplay Studio

   A few seconds after the window is ready, and at most once a day, the engine asks GitHub
   whether a newer Meshwright is out (engine/updater.py). If one is, a small notice in the
   corner says so, with the release notes and three choices: Update now, Not now, Skip this
   version. The About panel has the same check on a button, and the switch that turns the
   daily check off.

   The release notes come from the web. They are only ever put on the page as text
   (textContent), never as HTML. */
/* global t */   // i18n.js: the window's words in the language in use
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => window.pywebview && window.pywebview.api;
    const app = () => window.meshwright || {};
    const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    const STARTUP_DELAY_MS = 4000;
    const POLL_MS = 500;
    let offer = null;          // the last check's answer, while a notice is up
    let polling = null;

    // English writes its numbers and dates as it always has; another language through i18n.js.
    const words = () => window.meshwrightI18n || null;
    const english = () => !words() || words().language() === 'en';
    const locale = () => (english() ? undefined : words().language());
    const mb = bytes => {
        const digits = bytes >= 100 * 1024 * 1024 ? 0 : 1;
        return english() ? (bytes / 1024 / 1024).toFixed(digits) : words().number(bytes / 1024 / 1024, digits);
    };
    const percentOf = x => (english() ? `${x}%` : words().percent(x));
    const day = iso => {
        const d = iso ? new Date(iso) : null;
        return d && !isNaN(d) ? d.toLocaleDateString(locale(), { day: 'numeric', month: 'long', year: 'numeric' }) : '';
    };

    function toast(kind, title, body, ms = 9000) {
        if (app().toast) app().toast('update', { kind, title, body, ms, sticky: kind === 'error' });
    }

    /* ---------- the notice ---------- */
    function el(tag, cls, text) {
        const e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text != null) e.textContent = text;
        return e;
    }

    function closeNotice() {
        const n = $('updateNotice');
        if (n) n.remove();
        offer = null;
    }

    function button(label, primary, onClick) {
        const b = el('button', 'btn' + (primary ? ' btn-primary' : ''), label);
        b.addEventListener('click', onClick);
        return b;
    }

    function showNotice(info) {
        closeNotice();
        offer = info;
        const box = el('div', 'update-notice');
        box.id = 'updateNotice';
        box.setAttribute('role', 'status');

        const head = el('div', 'update-head');
        head.appendChild(el('h4', null, t('updater.available', { version: info.latest })));
        const x = el('button', 'update-x', '×');
        x.title = t('updater.not_now');
        x.addEventListener('click', closeNotice);
        head.appendChild(x);
        box.appendChild(head);

        const released = day(info.published_at);
        box.appendChild(el('div', 'update-sub', released
            ? t('updater.you_have_released', { version: info.current, date: released })
            : t('updater.you_have', { version: info.current })));

        if (info.notes) {
            const notes = el('details', 'update-notes');
            notes.appendChild(el('summary', null, t('updater.whats_new')));
            notes.appendChild(el('div', 'update-notes-body', info.notes));     // text, never HTML
            box.appendChild(notes);
        }
        box.appendChild(el('div', 'update-how', info.how || ''));

        const progress = el('div', 'update-progress hidden');
        progress.id = 'updateProgress';
        const bar = el('div', 'update-bar');
        bar.appendChild(el('i'));
        progress.appendChild(bar);
        progress.appendChild(el('div', 'update-progress-text'));
        box.appendChild(progress);

        const message = el('div', 'update-message hidden');
        message.id = 'updateMessage';
        box.appendChild(message);

        const actions = el('div', 'update-actions');
        actions.id = 'updateActions';
        box.appendChild(actions);
        // Inside the 3D view, after the console: it then never covers the resource panel
        // on the left or the side panel, and CSS lifts it above the console when that opens.
        (document.getElementById('dropZone') || document.body).appendChild(box);
        offerButtons();
    }

    function offerButtons() {
        const actions = $('updateActions');
        if (!actions || !offer) return;
        actions.innerHTML = '';
        if (offer.can_update) {
            actions.appendChild(button(t('updater.skip'), false, skipVersion));
            actions.appendChild(button(t('updater.not_now'), false, closeNotice));
            actions.appendChild(button(t('updater.update_now'), true, () => startUpdate(false)));
        } else {
            actions.appendChild(button(t('updater.skip'), false, skipVersion));
            actions.appendChild(button(t('updater.not_now'), false, closeNotice));
            if (offer.kind !== 'git') actions.appendChild(button(t('updater.open_page'), true, () => openPage(offer.html_url)));
        }
    }

    function openPage(url) {
        if (api()) api().update_open_page(url || '');
    }

    async function skipVersion() {
        const version = offer && offer.latest;
        closeNotice();
        if (!api() || !version) return;
        await api().update_settings(null, version);
        toast('info', t('updater.skipped_title', { version }), t('updater.skipped_body'));
    }

    function setMessage(text, kind) {
        const m = $('updateMessage'), box = $('updateNotice');
        if (!m || !box) return;
        m.textContent = text || '';
        m.classList.toggle('hidden', !text);
        box.classList.toggle('failed', kind === 'error');
        box.classList.toggle('done', kind === 'ok');
    }

    function setProgress(fraction, text) {
        const p = $('updateProgress');
        if (!p) return;
        p.classList.toggle('hidden', fraction === null && !text);
        const bar = p.querySelector('.update-bar');
        bar.classList.toggle('indeterminate', fraction === undefined);
        bar.querySelector('i').style.width = fraction ? `${Math.min(100, fraction * 100).toFixed(1)}%` : '';
        p.querySelector('.update-progress-text').textContent = text || '';
    }

    /* ---------- updating ---------- */
    async function startUpdate(confirmed) {
        if (!api()) return;
        const actions = $('updateActions');
        if (actions) actions.querySelectorAll('button').forEach(b => { b.disabled = true; });
        setMessage('');
        let res;
        try {
            res = await api().update_start(!!confirmed);
        } catch (e) {
            res = { success: false, error: t('updater.could_not_start_because', { error: e.message }) };
        }
        if (res && res.needs_confirm) {
            offerButtons();
            app().openModal(t('updater.confirm_title', { version: res.version }), `<p>${esc(res.message)}</p>`, [
                { label: t('updater.not_now') },
                { label: t('updater.update_now'), primary: true, action: () => startUpdate(true) },
            ]);
            return;
        }
        if (!res || !res.success) {
            offerButtons();
            setMessage((res && res.error) || t('updater.could_not_start'), 'error');
            return;
        }
        if (!$('updateNotice') && offer) showNotice(offer);
        follow();
    }

    function follow() {
        clearInterval(polling);
        const actions = $('updateActions');
        if (actions) {
            actions.innerHTML = '';
            actions.appendChild(button(t('common.cancel'), false, async () => { await api().update_cancel(); }));
        }
        setProgress(undefined, t('updater.starting'));
        polling = setInterval(async () => {
            let st;
            try { st = await api().update_status(false); } catch { return; }
            if (!st || !st.success) return;
            show(st);
            if (!st.active) clearInterval(polling);
        }, POLL_MS);
    }

    function show(st) {
        const actions = $('updateActions');
        if (st.state === 'downloading') {
            const got = st.total ? t('updater.downloading_of', { received: mb(st.received || 0), total: mb(st.total) })
                : t('updater.downloading', { received: mb(st.received || 0) });
            setProgress(st.percent != null ? st.percent / 100 : undefined,
                st.percent != null ? t('updater.with_percent', { text: got, percent: percentOf(Math.floor(st.percent)) }) : got);
        } else if (st.state === 'verifying') {
            setProgress(undefined, t('updater.verifying'));
        } else if (st.state === 'preparing') {
            setProgress(undefined, t('updater.preparing'));
        } else if (st.state === 'closing') {
            setProgress(1, t('updater.verified'));
            setMessage(st.message, 'ok');
            if (actions) actions.innerHTML = '';
        } else if (st.state === 'ready') {
            setProgress(1, t('updater.verified'));
            setMessage(st.message, 'ok');
            if (actions) { actions.innerHTML = ''; actions.appendChild(button(t('common.close'), true, closeNotice)); }
        } else if (st.state === 'failed' || st.state === 'cancelled') {
            setProgress(null, '');
            setMessage(st.message || st.error, st.state === 'failed' ? 'error' : null);
            if (actions && offer) {
                actions.innerHTML = '';
                actions.appendChild(button(t('common.close'), false, closeNotice));
                actions.appendChild(button(t('updater.open_page'), false, () => openPage(offer.html_url)));
                actions.appendChild(button(t('updater.try_again'), true, () => startUpdate(false)));
            }
        }
    }

    /* ---------- About panel ---------- */
    function aboutState(text, kind) {
        const s = $('aboutUpdateState');
        if (!s) return;
        s.textContent = text || '';
        s.className = `update-state${kind ? ` ${kind}` : ''}`;
    }

    async function refreshAbout() {
        if (!api() || !$('aboutUpdates')) return;
        try {
            const s = await api().update_settings();
            if (s && s.success) {
                $('aboutUpdateVersion').textContent = s.current || '';
                $('chkUpdateAuto').checked = !!s.auto_check;
                aboutState(s.last_check ? t('updater.last_checked', { when: new Date(s.last_check * 1000).toLocaleString(locale()) }) : '');
            }
        } catch { /* the rest of About still works */ }
    }

    async function checkNow() {
        if (!api()) return;
        const btn = $('btnUpdateCheck');
        btn.disabled = true;
        aboutState(t('updater.asking'));
        try {
            const info = await api().update_check(true);
            if (!info.success) {
                aboutState(info.error || t('updater.check_failed'), 'error');
            } else if (info.newer) {
                aboutState(t('updater.version_available', { version: info.latest }), 'warn');
                $('about').classList.add('hidden');            // the notice sits under the About overlay
                showNotice(info);
            } else {
                aboutState(t('updater.latest', { version: info.current }), 'ok');
            }
        } catch (e) {
            aboutState(t('updater.check_failed_because', { error: e.message }), 'error');
        } finally {
            btn.disabled = false;
        }
    }

    /* ---------- on start ---------- */
    async function onStart() {
        if (window.meshwrightDetached) return;      // a model's own window: the main one checks
        if (!api() || !api().update_check) return;
        try {
            const st = await api().update_status(true);
            const before = st && st.previous;
            if (before) {
                if (before.ok) toast('ok', before.message || t('updater.updated'), '', 9000);
                else toast('error', t('updater.did_not_finish'),
                    `${before.message || ''}${before.log ? t('updater.details', { log: before.log }) : ''}`);
            }
            if (st && st.active) { follow(); return; }
            const info = await api().update_check(false);
            if (info && info.success && info.checked && info.newer && !info.skipped) showNotice(info);
        } catch { /* a check that cannot run says nothing on start; About -> Check for updates says why */ }
    }

    document.addEventListener('DOMContentLoaded', () => {
        const check = $('btnUpdateCheck');
        if (check) check.addEventListener('click', checkNow);
        const auto = $('chkUpdateAuto');
        if (auto) auto.addEventListener('change', () => { if (api()) api().update_settings(auto.checked, null); });
        const about = $('btnAbout');
        if (about) about.addEventListener('click', refreshAbout);

        let started = false;
        const begin = () => { if (!started) { started = true; setTimeout(onStart, STARTUP_DELAY_MS); } };
        if (api()) begin();
        else window.addEventListener('pywebviewready', begin, { once: true });
    });
})();
