/* Meshwright — updates — Geekatplay Studio

   A few seconds after the window is ready, and at most once a day, the engine asks GitHub
   whether a newer Meshwright is out (engine/updater.py). If one is, a small notice in the
   corner says so, with the release notes and three choices: Update now, Not now, Skip this
   version. The About panel has the same check on a button, and the switch that turns the
   daily check off.

   The release notes come from the web. They are only ever put on the page as text
   (textContent), never as HTML. */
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

    const mb = bytes => (bytes / 1024 / 1024).toFixed(bytes >= 100 * 1024 * 1024 ? 0 : 1);
    const day = iso => {
        const d = iso ? new Date(iso) : null;
        return d && !isNaN(d) ? d.toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' }) : '';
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
        head.appendChild(el('h4', null, `Meshwright ${info.latest} is available`));
        const x = el('button', 'update-x', '×');
        x.title = 'Not now';
        x.addEventListener('click', closeNotice);
        head.appendChild(x);
        box.appendChild(head);

        const released = day(info.published_at);
        box.appendChild(el('div', 'update-sub', `You have ${info.current}${released ? ` · released ${released}` : ''}`));

        if (info.notes) {
            const notes = el('details', 'update-notes');
            notes.appendChild(el('summary', null, "What's new"));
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
            actions.appendChild(button('Skip this version', false, skipVersion));
            actions.appendChild(button('Not now', false, closeNotice));
            actions.appendChild(button('Update now', true, () => startUpdate(false)));
        } else {
            actions.appendChild(button('Skip this version', false, skipVersion));
            actions.appendChild(button('Not now', false, closeNotice));
            if (offer.kind !== 'git') actions.appendChild(button('Open the download page', true, () => openPage(offer.html_url)));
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
        toast('info', `Version ${version} skipped`,
            'Meshwright will tell you again when a newer version than that comes out. '
            + 'About → Check for updates still shows it.');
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
            res = { success: false, error: `The update could not start: ${e.message}` };
        }
        if (res && res.needs_confirm) {
            offerButtons();
            app().openModal(`Close Meshwright to update to ${res.version}?`, `<p>${esc(res.message)}</p>`, [
                { label: 'Not now' },
                { label: 'Update now', primary: true, action: () => startUpdate(true) },
            ]);
            return;
        }
        if (!res || !res.success) {
            offerButtons();
            setMessage((res && res.error) || 'The update could not start.', 'error');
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
            actions.appendChild(button('Cancel', false, async () => { await api().update_cancel(); }));
        }
        setProgress(undefined, 'Starting the download…');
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
            const total = st.total ? ` of ${mb(st.total)} MB` : ' MB';
            setProgress(st.percent != null ? st.percent / 100 : undefined,
                `Downloading… ${mb(st.received || 0)}${total}${st.percent != null ? ` (${Math.floor(st.percent)}%)` : ''}`);
        } else if (st.state === 'verifying') {
            setProgress(undefined, 'Checking the download against the fingerprint GitHub publishes…');
        } else if (st.state === 'preparing') {
            setProgress(undefined, 'Unpacking the new version…');
        } else if (st.state === 'closing') {
            setProgress(1, 'Verified.');
            setMessage(st.message, 'ok');
            if (actions) actions.innerHTML = '';
        } else if (st.state === 'ready') {
            setProgress(1, 'Verified.');
            setMessage(st.message, 'ok');
            if (actions) { actions.innerHTML = ''; actions.appendChild(button('Close', true, closeNotice)); }
        } else if (st.state === 'failed' || st.state === 'cancelled') {
            setProgress(null, '');
            setMessage(st.message || st.error, st.state === 'failed' ? 'error' : null);
            if (actions && offer) {
                actions.innerHTML = '';
                actions.appendChild(button('Close', false, closeNotice));
                actions.appendChild(button('Open the download page', false, () => openPage(offer.html_url)));
                actions.appendChild(button('Try again', true, () => startUpdate(false)));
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
                aboutState(s.last_check ? `Last checked ${new Date(s.last_check * 1000).toLocaleString()}.` : '');
            }
        } catch { /* the rest of About still works */ }
    }

    async function checkNow() {
        if (!api()) return;
        const btn = $('btnUpdateCheck');
        btn.disabled = true;
        aboutState('Asking GitHub…');
        try {
            const info = await api().update_check(true);
            if (!info.success) {
                aboutState(info.error || 'The check did not work. Try again later.', 'error');
            } else if (info.newer) {
                aboutState(`Version ${info.latest} is available.`, 'warn');
                $('about').classList.add('hidden');            // the notice sits under the About overlay
                showNotice(info);
            } else {
                aboutState(`You have the latest version (${info.current}).`, 'ok');
            }
        } catch (e) {
            aboutState(`The check did not work: ${e.message}`, 'error');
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
                if (before.ok) toast('ok', before.message || 'Meshwright was updated.', '', 9000);
                else toast('error', 'The update did not finish',
                    `${before.message || ''}${before.log ? ` Details: ${before.log}` : ''}`);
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
