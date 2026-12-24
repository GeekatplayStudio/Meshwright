/*
 * Open from a ZIP or a link.
 *
 * Models are shared as ZIPs (Printables, Thingiverse, a friend's e-mail) and as links.
 * The engine takes the models out of a ZIP and downloads a link (engine/fetch.py);
 * this is the window's side of it:
 *
 *   - "Which model in this ZIP?", asked when a ZIP holds more than one. app.js's
 *     loadFile asks it for every way a ZIP arrives (Open, a dropped file, the Windows
 *     dialog), and the link dialog asks it with the answer the download already gave.
 *   - "Open from a link", with the link pasted, dropped from a web browser, or copied
 *     and pasted into the window with Ctrl+V. Nothing is downloaded until Open is
 *     pressed: a link that arrives by itself only fills the box.
 *
 * window.meshwrightLink.logic is the part without a page (tests/test_link_logic.cjs).
 */
/* global t */   // i18n.js: the window's words in the language in use
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};

    /* ---------------------------------------------------------------- the logic */

    /* A web link worth offering to open, or '' when `text` is not one. Only http and
       https, one address and nothing else: "javascript:", "file:", a path on this
       computer and ordinary words are not links. */
    function asLink(text) {
        const s = String(text == null ? '' : text).trim();
        if (!/^https?:\/\/[^\s/?#@]+(?:[/?#]\S*)?$/i.test(s)) return '';
        // "https://" followed by nothing but punctuation is not an address.
        const host = s.replace(/^https?:\/\//i, '').split(/[/?#]/)[0].replace(/^[^@]*@/, '').replace(/:\d*$/, '');
        return /[a-z0-9]/i.test(host) ? s : '';
    }

    /* The first link in what a web browser puts on a drag: text/uri-list holds one
       address a line, with "#" lines as comments. */
    function fromUriList(text) {
        for (const line of String(text == null ? '' : text).split(/\r?\n/)) {
            const s = line.trim();
            if (!s || s.startsWith('#')) continue;
            return asLink(s);
        }
        return '';
    }

    const isZip = path => /\.zip$/i.test(String(path == null ? '' : path).trim());

    /* The last part of a path or an address, for a title: "Benchy.zip". */
    function baseName(path) {
        let s = String(path == null ? '' : path).trim().replace(/[?#].*$/, '').replace(/[\\/]+$/, '');
        s = s.split(/[\\/]/).pop() || '';
        try { s = decodeURIComponent(s); } catch { /* left as it was */ }
        return s;
    }

    // English writes its numbers as it always has; another language through i18n.js.
    const words = () => (typeof window !== 'undefined' && window.meshwrightI18n) || null;
    const english = () => !words() || words().language() === 'en';
    const dec = (x, digits) => (english() ? Number(x).toFixed(digits) : words().number(x, digits));
    const whole = n => (english() ? Number(n).toLocaleString() : words().number(n));

    function sizeText(bytes) {
        const n = Number(bytes) || 0;
        if (n >= 1024 ** 3) return t('link.size_gb', { value: dec(n / 1024 ** 3, 1) });
        if (n >= 1024 ** 2) return t('link.size_mb', { value: dec(n / 1024 ** 2, 1) });
        if (n >= 1024) return t('link.size_kb', { value: dec(Math.round(n / 1024), 0) });
        return t('link.size_bytes', { count: n, value: english() ? String(n) : words().number(n) });
    }

    function skippedLine(skipped) {
        const n = Math.max(0, Math.floor(Number(skipped) || 0));
        if (!n) return '';
        return t('link.zip_skipped', { count: n, n: whole(n) });
    }

    /* Which model starts chosen: the one the engine suggests, else the first. */
    function startIndex(models, suggested) {
        const list = models || [];
        const at = list.findIndex(m => m && suggested && m.path === suggested);
        return at >= 0 ? at : 0;
    }

    /* What the download line in the link dialog says for one progress event. */
    function progressText(ev) {
        if (!ev) return '';
        if (ev.state === 'start') return t('link.connecting');
        if (ev.state === 'done') return t('link.downloaded');
        if (ev.state === 'progress') {
            const pct = ev.percent != null && isFinite(ev.percent)
                ? (english() ? `${Math.round(ev.percent)}%` : words().percent(Math.round(ev.percent))) : '';
            return [pct, ev.body || ''].filter(Boolean).join(' · ') || t('link.downloading');
        }
        return '';
    }

    const logic = { asLink, fromUriList, isZip, baseName, sizeText, skippedLine, startIndex, progressText };

    /* ------------------------------------------------- which model in the ZIP */
    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    let zipModels = [];
    let zipSettle = null;               // resolves the promise the caller is waiting on

    const zipOpen = () => !$('zipPick').classList.contains('hidden');

    function zipClose(answer) {
        $('zipPick').classList.add('hidden');
        const done = zipSettle;
        zipSettle = null;
        if (done) done(answer);
    }

    function zipChosen() {
        const input = $('zipPickList').querySelector('input[type=radio]:checked');
        const model = input ? zipModels[+input.value] : null;
        if (model) zipClose(model.path);
    }

    /**
     * Ask which model of an unpacked ZIP to open. `found` is unpack_zip's answer (or
     * fetch_link's for a ZIP); `title` names the ZIP. Resolves to the path of the
     * model chosen, or `false` if the person backed out.
     */
    function chooseFromZip(found, title) {
        if (zipSettle) zipClose(false);              // never two questions at once
        zipModels = (found && found.models) || [];
        const name = title || t('link.this_zip');
        $('zipPickTitle').textContent = t('link.zip_holds', { name, count: zipModels.length, n: whole(zipModels.length) });
        const first = startIndex(zipModels, found && found.suggested);
        // Drawn once per question; picking a row only moves the radio, so nothing is
        // rebuilt under the pointer.
        $('zipPickList').innerHTML = zipModels.map((m, i) => `
            <label class="parts-row zip-row">
                <input type="radio" name="zipPickModel" value="${i}" ${i === first ? 'checked' : ''}>
                <span class="parts-name" title="${text(m.name)}">${text(m.name)}</span>
                <span class="parts-meta">${text(sizeText(m.size))}</span>
            </label>`).join('');
        const skipped = skippedLine(found && found.skipped);
        $('zipPickSkipped').textContent = skipped;
        $('zipPickSkipped').classList.toggle('hidden', !skipped);
        $('zipPick').classList.remove('hidden');
        const checked = $('zipPickList').querySelector('input:checked');
        if (checked) { checked.focus(); checked.closest('.zip-row').scrollIntoView({ block: 'nearest' }); }
        return new Promise(resolve => { zipSettle = resolve; });
    }

    /* ------------------------------------------------------- open from a link */
    let busy = false;                   // a download is under way
    let stopped = false;                // ...and the person asked for it to stop
    let running = null;                 // the fetch_link call, until it has answered

    const linkOpen = () => !$('linkOpen').classList.contains('hidden');

    function linkError(message) {
        const box = $('linkError');
        box.textContent = message || '';
        box.classList.toggle('hidden', !message);
    }

    function linkProgress(message, pct) {
        $('linkProgress').textContent = message || '';
        $('linkProgress').classList.toggle('hidden', !message);
        const bar = $('linkBar');
        bar.classList.toggle('hidden', pct == null);
        if (pct != null) bar.firstElementChild.style.width = `${Math.max(0, Math.min(100, pct))}%`;
    }

    function linkBusy(on) {
        busy = on;
        $('linkUrl').disabled = on;
        $('btnLinkOpen').disabled = on;
        $('btnLinkCancel').textContent = on ? t('link.cancel_download') : t('common.cancel');
        $('linkOpen').setAttribute('aria-busy', on ? 'true' : 'false');
    }

    /* The dialog, with `prefill` in the box (a link dropped or pasted), waiting for Open. */
    function openLink(prefill) {
        const tabsMod = window.meshwrightTabs;
        if (tabsMod && tabsMod.explainLock()) return;      // a model pack or a batch has the view
        if (!api()) { if (app().setStatus) app().setStatus(t('app.no_bridge'), 'error', 4000); return; }
        if (window.meshwrightBrowser && window.meshwrightBrowser.isOpen()) window.meshwrightBrowser.close();
        if (!busy) {
            if (prefill) $('linkUrl').value = prefill;
            linkError('');
            linkProgress('');
        }
        $('linkOpen').classList.remove('hidden');
        if (!busy) {
            $('linkUrl').focus();
            $('linkUrl').select();
        }
    }

    function stopDownload() {
        if (!busy) return;
        stopped = true;
        $('btnLinkCancel').disabled = true;
        linkProgress(t('link.stopping'), null);
        try { api().fetch_cancel(); } catch { /* it ends by itself if the bridge is gone */ }
    }

    /* Close the dialog; a download still running is stopped. */
    function closeLink() {
        if (busy) stopDownload();
        $('linkOpen').classList.add('hidden');
    }

    async function startLink() {
        if (busy) return;
        const url = $('linkUrl').value.trim();
        linkError('');
        if (!url) { linkError(t('link.paste_first')); $('linkUrl').focus(); return; }
        if (!api()) { linkError(t('link.lost_touch')); return; }
        // The last download may still be winding down after a Cancel: let it finish first.
        // Busy from here, so a second press of Open meanwhile starts nothing.
        linkBusy(true);
        if (running) {
            linkProgress(t('link.finishing_last'), null);
            try { await running; } catch { /* it has said what went wrong already */ }
            if (stopped) {
                // Cancelled again while waiting: this one never starts.
                stopped = false;
                linkBusy(false);
                $('btnLinkCancel').disabled = false;
                if (linkOpen()) linkProgress(t('link.cancelled_try_again'), null);
                return;
            }
        }
        stopped = false;
        linkProgress(t('link.connecting'), 0);
        let res;
        try {
            running = Promise.resolve(api().fetch_link(url));
            res = await running;
        } catch (e) {
            res = { success: false, error: t('link.stopped_unexpectedly', { error: e.message }) };
        } finally {
            running = null;
            linkBusy(false);
            $('btnLinkCancel').disabled = false;
        }
        const mw = app();
        if (stopped) {
            // Stopped on purpose: no red toast for it, and whatever did arrive is not opened.
            stopped = false;
            if (mw.dismissToast) setTimeout(() => mw.dismissToast('download'), 0);
            if (linkOpen()) { linkProgress(t('link.cancelled_try_again'), null); $('linkUrl').focus(); }
            else if (mw.setStatus) mw.setStatus(t('link.cancelled'), 'ok', 3000);
            return;
        }
        if (!res || !res.success) {
            linkProgress('');
            linkError((res && res.error) || t('link.failed'));
            if (!linkOpen()) $('linkOpen').classList.remove('hidden');
            $('linkUrl').focus();
            return;
        }
        $('linkOpen').classList.add('hidden');
        linkProgress('');
        if (!mw.load) return;
        if (res.path) mw.load(res.path, 'new');
        else mw.load((res.name || baseName(res.url || url)) || t('link.the_download'), 'new', { unpacked: res });
    }

    /* A link arriving by itself (dropped, or pasted into the window) only fills the box. */
    function offer(url) {
        if (!url) return false;
        openLink(url);
        return true;
    }

    const anyDialog = () => !!document.querySelector('.modal:not(.hidden)');
    const typingIn = el => !!el && (el.isContentEditable
        || (el.tagName === 'INPUT' && !['checkbox', 'radio', 'range', 'button', 'submit'].includes(el.type))
        || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT');

    /* ---------------------------------------------------------------- wiring */
    document.addEventListener('DOMContentLoaded', () => {
        // Which model in the ZIP.
        $('btnZipPickOpen').addEventListener('click', zipChosen);
        $('btnZipPickCancel').addEventListener('click', () => zipClose(false));
        $('btnZipPickClose').addEventListener('click', () => zipClose(false));
        $('zipPick').addEventListener('click', e => { if (e.target === $('zipPick')) zipClose(false); });
        $('zipPickList').addEventListener('dblclick', e => {
            const row = e.target.closest('.zip-row');
            if (!row) return;
            row.querySelector('input').checked = true;
            zipChosen();
        });

        // From a link.
        $('btnLinkOpen').addEventListener('click', startLink);
        $('btnLinkCancel').addEventListener('click', () => { if (busy) stopDownload(); else closeLink(); });
        $('btnLinkClose').addEventListener('click', closeLink);
        $('linkOpen').addEventListener('click', e => { if (e.target === $('linkOpen')) closeLink(); });
        $('linkUrl').addEventListener('input', () => linkError(''));
        const fromBrowser = $('btnBrowseLink');
        if (fromBrowser) fromBrowser.addEventListener('click', () => openLink(''));
        const fromEmpty = $('btnEmptyLink');
        if (fromEmpty) fromEmpty.addEventListener('click', () => openLink(''));

        // The download's own progress, inside the dialog: the toast is behind it.
        document.addEventListener('meshwright:progress', e => {
            const ev = e.detail;
            if (!ev || ev.operation !== 'download' || !busy || stopped) return;
            const words = progressText(ev);
            if (words) linkProgress(words, ev.state === 'progress' && ev.percent != null ? ev.percent : (ev.state === 'done' ? 100 : 0));
        });

        // Keys, in the capture phase like the other dialogs: the dialog answers first,
        // and nothing reaches the shortcuts of the app behind it (Delete, F, 1…7).
        document.addEventListener('keydown', e => {
            if (zipOpen()) {
                if (e.key === 'Escape') { e.preventDefault(); zipClose(false); }
                else if (e.key === 'Enter' && !(e.target && e.target.tagName === 'BUTTON')) { e.preventDefault(); zipChosen(); }
                e.stopPropagation();
                return;
            }
            if (linkOpen()) {
                if (e.key === 'Escape') { e.preventDefault(); closeLink(); }
                else if (e.key === 'Enter' && e.target === $('linkUrl')) { e.preventDefault(); startLink(); }
                e.stopPropagation();
            }
        }, true);

        // A link dragged in from a web browser: no file comes with it, only its address.
        // Anywhere in the window, as files are (app.js).
        document.addEventListener('drop', e => {
            const dt = e.dataTransfer;
            if (!dt) return;
            // Dragged from inside the page, or over another dialog: not a link arriving.
            if (document.body.classList.contains('inner-drag') || (anyDialog() && !linkOpen())) return;
            // Text let go over a text box went into it.
            if (typingIn(e.target)) return;
            const files = [...(dt.files || [])];
            // Some browsers send a link as an Internet shortcut (.url) as well; that
            // is not a model, so the address is what counts.
            if (files.some(f => !/\.url$/i.test(f.name || ''))) return;
            let url = '';
            try { url = fromUriList(dt.getData('text/uri-list')) || asLink(dt.getData('text/plain')); } catch { url = ''; }
            if (url) offer(url);
        });

        // Ctrl+V of a copied link anywhere that is not a text box.
        document.addEventListener('paste', e => {
            if (typingIn(e.target) || typingIn(document.activeElement) || anyDialog()) return;
            let url = '';
            try { url = asLink(e.clipboardData && e.clipboardData.getData('text/plain')); } catch { url = ''; }
            if (!url) return;
            e.preventDefault();
            offer(url);
        });
    });

    window.meshwrightLink = {
        logic, chooseFromZip, openLink,
        // A dropped link sometimes also arrives as an Internet shortcut file through the
        // engine's drop handler; app.js leaves it alone while the link dialog is up.
        dialogUp: () => linkOpen(),
    };
})();
