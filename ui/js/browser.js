/*
 * Meshwright's own Open dialog.
 *
 * Windows' dialog cannot show what a model looks like — Windows draws 3D
 * thumbnails through an app that is no longer part of it — so the standard
 * Open box is a list of identical icons and a filename to guess from. This one
 * asks the engine for a picture of whichever file is highlighted, which costs a
 * fraction of a second because nothing is loaded to make it (see
 * engine/quicklook.py).
 *
 * Two rules shape the code below:
 *   - Nothing waits for a picture. Rows appear at once, the picture arrives
 *     when it arrives, and every answer carries the request number it belongs
 *     to, so a slow file that the user has already moved past is dropped rather
 *     than drawn over what they are looking at now.
 *   - One request at a time. The engine is reached through a single bridge, so
 *     row thumbnails are fetched in a queue that stops the moment the folder
 *     changes — a folder of two hundred models never becomes two hundred
 *     outstanding calls.
 *
 * When there is any, the dialog opens on the history rather than a folder: the
 * models worked on and the files saved from Meshwright, as cards with a picture
 * of each. Most of the time the file wanted is one of those, and finding it again
 * should be one click. The pictures are taken from the 3D view itself, a moment
 * after a model is opened and again right after it is saved (pictureOfOpened,
 * pictureOfSaved below), so a card looks like the model did on screen, textures
 * and colours included. A file with no such picture yet gets the engine's quick
 * look instead. The same two rules hold: the cards appear at once, and their
 * pictures are fetched one at a time, only for the cards scrolled into view.
 */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;

    const MODEL_ICON = '<svg viewBox="0 0 24 24" class="row-icon"><path d="M12 2 3 7v10l9 5 9-5V7l-9-5Z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/><path d="M3 7l9 5 9-5M12 12v10" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>';
    const FOLDER_ICON = '<svg viewBox="0 0 24 24" class="row-icon"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>';
    const THUMB_ROWS = 80;          // rows thumbnailed on their own; the rest when clicked

    let entries = [];               // what is on screen, folders first
    let selected = -1;
    let folder = '';
    let parent = null;
    let atHistory = false;
    let token = 0;                 // bumped on every navigation: older answers are stale
    let lookToken = 0;
    let thumbRun = 0;
    let places = null;
    let opening = null;             // the callback that actually loads a file
    let looked = new Map();         // path -> what the engine said, so a second look is free
    let waiting = 0;                // engine calls the user is actually waiting on

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const t = (key, params) => window.t(key, params);
    const count = n => window.meshwrightI18n.number(n, 0);
    const pause = ms => new Promise(r => setTimeout(r, ms));

    /*
     * Anything the user is waiting for goes through here, and the background
     * thumbnail queue stands aside while it does. Calls into the engine cross a
     * single bridge, so without this a folder of large models could leave a click
     * queued behind a dozen pictures nobody asked for yet.
     */
    async function foreground(work) {
        waiting++;
        try {
            return await work();
        } finally {
            waiting--;
        }
    }

    /* ---------- places down the left ---------- */
    function drawPlaces() {
        if (!places) return;
        const item = (label, path, kind, active) =>
            `<button class="place${active ? ' active' : ''}" data-path="${text(path)}" data-kind="${kind}">
                ${kind === 'history' ? '&#9733;' : kind === 'drive' ? '&#128190;' : '&#128193;'}
                <span>${text(label)}</span>
             </button>`;
        const parts = [item(t('browser.history'), '', 'history', atHistory)];
        for (const f of places.folders) parts.push(item(f.label, f.path, 'folder', !atHistory && sameFolder(f.path, folder)));
        if (places.drives.length) parts.push(`<div class="place-head">${text(t('browser.this_pc'))}</div>`);
        for (const d of places.drives) parts.push(item(d.label, d.path, 'drive', !atHistory && sameFolder(d.path, folder)));
        $('browserPlaces').innerHTML = parts.join('');
        for (const b of $('browserPlaces').querySelectorAll('.place')) {
            b.addEventListener('click', () => b.dataset.kind === 'history' ? showHistory() : go(b.dataset.path));
        }
    }

    const sameFolder = (a, b) => (a || '').replace(/\\+$/, '').toLowerCase() === (b || '').replace(/\\+$/, '').toLowerCase();

    /* ---------- the list in the middle ---------- */
    function rowHtml(entry, index) {
        const meta = entry.is_dir ? text(t('browser.folder'))
            : (entry.folder ? text(entry.folder) : `${entry.ext.replace('.', '').toUpperCase()} · ${entry.size_text}`);
        return `<div class="browse-row${index === selected ? ' selected' : ''}" data-i="${index}">
                    <span class="row-thumb" data-thumb="${text(entry.path)}">${entry.is_dir ? FOLDER_ICON : MODEL_ICON}</span>
                    <span class="row-name">${text(entry.name)}</span>
                    <span class="row-meta">${meta}</span>
                </div>`;
    }

    function draw() {
        const filter = $('browserFilter').value.trim().toLowerCase();
        const shown = [];
        entries.forEach((e, i) => { if (!filter || e.name.toLowerCase().includes(filter)) shown.push([e, i]); });
        const list = $('browserList');
        if (!shown.length) {
            list.innerHTML = `<p class="browse-empty">${text(t(filter ? 'browser.no_match' : 'browser.no_models'))}</p>`;
        } else {
            list.innerHTML = shown.map(([e, i]) => rowHtml(e, i)).join('');
            for (const row of list.querySelectorAll('.browse-row')) {
                const index = +row.dataset.i;
                row.addEventListener('click', () => select(index));
                row.addEventListener('dblclick', () => activate(index));
            }
            // Pictures already in hand survive a redraw (filtering, mostly).
            for (const [e] of shown) {
                const known = looked.get(e.path);
                if (known && known.picture) paintThumb(e.path, known.picture);
            }
        }
        // With "Show every file" ticked, what Meshwright cannot open (a ZIP with no model
        // included) is counted as other files, not models.
        const files = entries.filter(e => !e.is_dir);
        const models = files.filter(e => e.known !== false).length;
        const others = files.length - models;
        const folders = entries.length - files.length;
        $('browserCount').textContent =
            t('browser.count.models', { count: models, n: count(models) })
            + `${others ? `, ${t('browser.count.other_files', { count: others, n: count(others) })}` : ''}`
            + `${folders ? `, ${t('browser.count.folders', { count: folders, n: count(folders) })}` : ''}`;
    }

    function select(index) {
        selected = index;
        for (const row of $('browserList').querySelectorAll('.browse-row')) {
            row.classList.toggle('selected', +row.dataset.i === index);
        }
        const entry = entries[index];
        $('btnBrowserOpen').disabled = !entry || entry.is_dir;
        if (!entry) return showPreview(null);
        if (entry.is_dir) return showPreview({ folderName: entry.name });
        lookAt(entry);
    }

    function activate(index) {
        const entry = entries[index];
        if (!entry) return;
        if (entry.is_dir) go(entry.path);
        else openFile(entry.path);
    }

    function scrollToSelected() {
        const row = $('browserList').querySelector('.browse-row.selected');
        if (row) row.scrollIntoView({ block: 'nearest' });
    }

    function move(step) {
        const rows = [...$('browserList').querySelectorAll('.browse-row')].map(r => +r.dataset.i);
        if (!rows.length) return;
        const at = rows.indexOf(selected);
        select(rows[Math.min(rows.length - 1, Math.max(0, (at < 0 ? 0 : at + step)))]);
        scrollToSelected();
    }

    /* ---------- the preview on the right ---------- */
    function showPreview(info) {
        const box = $('browserPreview');
        if (!info) {
            box.innerHTML = `<p class="browse-empty">${text(t('browser.preview.pick'))}</p>`;
            return;
        }
        if (info.folderName) {
            box.innerHTML = `<div class="preview-shot folder">${FOLDER_ICON}</div>
                             <div class="preview-name">${text(info.folderName)}</div>
                             <p class="hint">${text(t('browser.preview.folder'))}</p>`;
            return;
        }
        if (info.pending) {
            box.innerHTML = `<div class="preview-shot"><div class="preview-spin"></div></div>
                             <div class="preview-name">${text(info.name)}</div>
                             <p class="hint">${text(t('browser.preview.looking'))}</p>`;
            return;
        }
        if (info.success === false || (!info.format && !info.note)) {
            // The engine answers every file, so this is the unexpected case: say so
            // plainly rather than showing an empty panel that looks like a hang.
            box.innerHTML = `<div class="preview-shot"><div class="preview-none">${MODEL_ICON}</div></div>
                             <div class="preview-name">${text(info.name || '')}</div>
                             <p class="preview-note">${text(info.error || t('browser.preview.unreadable'))}</p>`;
            return;
        }
        const d = info.dimensions;
        const rows = [];
        const fact = key => text(t(`browser.fact.${key}`));
        if (info.format) rows.push([fact('kind'), text(info.format)]);
        rows.push([fact('size'), text(info.size_text || '')]);
        if (info.faces) rows.push([fact('triangles'), count(info.faces)]);
        if (d) {
            rows.push([fact('dimensions'), `${d.approx ? '≈ ' : ''}${d.x} × ${d.y} × ${d.z} ${d.unit}`
                + (d.odd_scale ? ` <span class="preview-flag" title="${text(t('browser.fact.units_tip'))}">${text(t('browser.fact.units'))}</span>` : '')]);
        }
        if (info.textures) rows.push([fact('textures'), count(info.textures)]);
        if (info.modified) rows.push([fact('changed'), text(info.modified)]);
        if (info.load_estimate) rows.push([fact('opens_in'), text(info.load_estimate)]);

        box.innerHTML = `
            <div class="preview-shot">${info.picture
                ? `<img src="${info.picture}" alt="">`
                : `<div class="preview-none">${MODEL_ICON}</div>`}</div>
            <div class="preview-name" title="${text(info.path)}">${text(info.name)}</div>
            <table class="preview-facts">${rows.map(([k, v]) => `<tr><td>${k}</td><td>${v}</td></tr>`).join('')}</table>
            ${info.note ? `<p class="preview-note">${text(info.note)}</p>` : ''}`;
    }

    async function lookAt(entry) {
        const mine = ++lookToken;
        const known = looked.get(entry.path);
        if (known) return showPreview(known);           // its row was drawn already
        showPreview({ pending: true, name: entry.name });
        let info = null;
        try {
            info = await foreground(() => api().browse_look(entry.path));
        } catch (e) {
            info = { name: entry.name, path: entry.path, note: t('browser.preview.unreadable') };
        }
        if (mine !== lookToken) return;                 // the user has moved on
        looked.set(entry.path, info);
        showPreview(info);
        if (info && info.picture) paintThumb(entry.path, info.picture);
    }

    /* ---------- row thumbnails, one at a time ---------- */
    function paintThumb(path, picture) {
        const cell = $('browserList').querySelector(`.row-thumb[data-thumb="${CSS.escape(path)}"]`);
        if (cell) cell.innerHTML = `<img src="${picture}" alt="">`;
    }

    async function fillThumbs(mine) {
        const wanted = entries.filter(e => !e.is_dir && !looked.has(e.path)).slice(0, THUMB_ROWS);
        for (const entry of wanted) {
            if (mine !== thumbRun) return;              // folder changed: stop asking
            while (waiting > 0) {                       // someone is waiting; they go first
                await pause(60);
                if (mine !== thumbRun) return;
            }
            let info;
            try {
                // Full size, shrunk by the stylesheet. Asking for a small one would
                // cost a second reading of the same file the moment it is clicked:
                // the picture is cheap, getting at the geometry is not.
                info = await api().browse_look(entry.path);
            } catch (e) {
                return;
            }
            if (mine !== thumbRun) return;
            looked.set(entry.path, info);
            if (info && info.picture) paintThumb(entry.path, info.picture);
        }
    }

    /* ---------- navigating ---------- */
    async function go(path) {
        const mine = ++token;
        thumbRun++;
        leaveHistory();
        looked = new Map();
        $('browserList').innerHTML = `<p class="browse-empty">${text(t('browser.reading'))}</p>`;
        let listed;
        try {
            listed = await foreground(() => api().browse_folder(path || '', $('browserShowAll').checked));
        } catch (e) {
            listed = { error: t('browser.folder_unreadable') };
        }
        if (mine !== token) return;
        if (listed.error) {
            $('browserList').innerHTML = `<p class="browse-empty">${text(listed.error)}</p>`;
            $('browserCrumbs').innerHTML = `<span class="crumb-current">${text(path)}</span>`;
            entries = [];
            selected = -1;
            $('btnBrowserOpen').disabled = true;
            showPreview(null);
            return;
        }
        folder = listed.path;
        parent = listed.parent;
        entries = listed.folders.concat(listed.files);
        selected = -1;
        $('btnBrowserOpen').disabled = true;
        $('btnBrowseUp').disabled = !parent;
        drawCrumbs(listed);
        draw();
        drawPlaces();
        showPreview(null);
        if (!listed.files.length && !listed.folders.length && listed.other_files && !$('browserShowAll').checked) {
            $('browserList').innerHTML = `<p class="browse-empty">${text(t('browser.no_models_here'))}<br>
                <span class="muted">${text(t('browser.others_hidden', { count: listed.other_files, n: count(listed.other_files) }))}</span></p>`;
        }
        fillThumbs(++thumbRun);
    }

    function drawCrumbs(listed) {
        const crumbs = listed.crumbs || [];
        $('browserCrumbs').innerHTML = crumbs.map((c, i) =>
            i === crumbs.length - 1
                ? `<span class="crumb-current">${text(c.label)}</span>`
                : `<button class="crumb" data-path="${text(c.path)}">${text(c.label)}</button><span class="crumb-sep">›</span>`
        ).join('');
        for (const b of $('browserCrumbs').querySelectorAll('.crumb')) {
            b.addEventListener('click', () => go(b.dataset.path));
        }
    }

    /* ---------- history: what was worked on, and what was saved ---------- */
    /* Each group's heading and what it says when empty: browser.group.<id> and browser.group.<id>_empty. */
    const GROUPS = [{ id: 'opened' }, { id: 'saved' }];
    const groupTitle = g => t(`browser.group.${g.id}`);
    const groupEmpty = g => t(`browser.group.${g.id}_empty`);
    const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];   // browser.month.<m>
    const DAYS = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];        // browser.day.<d>
    const PICTURES_KEPT = 300;      // pictures held in memory between openings of the dialog
    const THUMB_W = 256, THUMB_H = 192;

    let hist = [];                  // every card in the history view; a forgotten one is marked `gone`
    let historyRun = 0;             // bumped whenever the cards change: pictures still on their way are dropped
    let watcher = null;             // notices cards scrolled into view, so only those fetch a picture
    const pictures = new Map();     // path|picture token -> data URL, or '' for "there is none"
    let clearArmed = 0;

    /* "Opened 5 minutes ago", "Saved yesterday at 14:05", "Opened on 3 Nov". `when` is
       in seconds, as the engine keeps it; entries from before the history kept a time
       have none, and say so without inventing one. */
    function whenText(when, now = Date.now(), verb = 'Opened') {
        // 'Opened' or 'Saved': each has its own words (browser.when.opened.*, browser.when.saved.*).
        const say = (form, params) => t(`browser.when.${verb === 'Saved' ? 'saved' : 'opened'}.${form}`, params);
        if (typeof when !== 'number' || !isFinite(when)) return say('earlier');
        const then = new Date(when * 1000), today = new Date(now);
        const ago = (now - then.getTime()) / 1000;
        if (ago < 60) return say('just_now');
        if (ago < 3600) return say('minutes', { count: Math.floor(ago / 60) });
        const dayStart = back => new Date(today.getFullYear(), today.getMonth(), today.getDate() - back).getTime();
        const clock = `${String(then.getHours()).padStart(2, '0')}:${String(then.getMinutes()).padStart(2, '0')}`;
        if (then.getTime() >= dayStart(0)) return say('today', { time: clock });
        if (then.getTime() >= dayStart(1)) return say('yesterday', { time: clock });
        if (then.getTime() >= dayStart(6)) return say('on', { when: t(`browser.day.${DAYS[then.getDay()]}`) });
        const date = { day: then.getDate(), month: t(`browser.month.${MONTHS[then.getMonth()]}`), year: then.getFullYear() };
        return say('on', { when: t(then.getFullYear() === today.getFullYear() ? 'browser.date' : 'browser.date_year', date) });
    }

    /* The small lines under a card's name. */
    function cardLines(e, now = Date.now()) {
        const saved = e.group === 'saved';
        const lines = [whenText(e.when, now, saved ? 'Saved' : 'Opened') + (e.size_text ? ` · ${e.size_text}` : '')];
        if (saved) {
            const kind = e.format || (e.ext || '').replace('.', '').toUpperCase();
            lines.push(`${kind}${e.source_name ? ` · ${t('browser.card.from', { name: e.source_name })}` : ''}`);
        }
        // A ZIP of several models: History opens the one chosen last time.
        if (!saved && e.model) lines.push(t('browser.card.opens_model', { model: e.model }));
        return lines;
    }

    function cardNote(e) {
        if (e.missing) return t('browser.card.missing');
        if (e.unreachable) return t('browser.card.unreachable');
        return '';
    }

    const canOpen = e => !!e && !e.gone && !e.missing;
    const matches = (e, filter) => !filter
        || String(e.name || '').toLowerCase().includes(filter)
        || String(e.folder || '').toLowerCase().includes(filter)
        || String(e.model || '').toLowerCase().includes(filter);
    const pictureKey = e => `${e.path}|${e.picture}`;

    function cardHtml(e, i) {
        const note = cardNote(e);
        return `<div class="history-card${e.missing ? ' missing' : ''}" data-k="${i}" role="button" title="${text(e.path)}">
                    <div class="history-shot">${MODEL_ICON}</div>
                    <div class="history-info">
                        <div class="history-name">${text(e.name)}</div>
                        <div class="history-folder">${text(e.folder)}</div>
                        ${cardLines(e).map(l => `<div class="history-meta">${text(l)}</div>`).join('')}
                        ${note ? `<div class="history-gone">${text(note)}</div>` : ''}
                        ${e.missing ? `<button class="btn small history-forget-text" data-forget="1" title="${text(t('browser.card.forget_missing_tip'))}">${text(t('browser.card.forget'))}</button>` : ''}
                    </div>
                    ${e.missing ? '' : `<button class="history-forget" data-forget="1" title="${text(t('browser.card.forget_tip'))}">&times;</button>`}
                </div>`;
    }

    function keepPicture(key, picture) {
        pictures.delete(key);
        pictures.set(key, picture);
        while (pictures.size > PICTURES_KEPT) pictures.delete(pictures.keys().next().value);
    }

    function paintCard(card, picture) {
        if (!picture) return;
        const img = document.createElement('img');
        img.alt = '';
        img.src = picture;
        card.querySelector('.history-shot').replaceChildren(img);
    }

    function stopHistoryPictures() {
        historyRun++;
        if (watcher) { watcher.disconnect(); watcher = null; }
    }

    function leaveHistory() {
        if (!atHistory) return;
        atHistory = false;
        stopHistoryPictures();
        disarmClear();
        $('browser').classList.remove('at-history');
        $('btnBrowserClearHistory').classList.add('hidden');
    }

    /* Pictures for the cards on screen, fetched one at a time and only once scrolled
       near: a history of a hundred files costs a handful of calls, not a hundred. */
    function watchPictures(run) {
        const list = $('browserList');
        const queue = [];
        let busy = false;
        const pump = async () => {
            if (busy) return;
            busy = true;
            try {
                while (queue.length) {
                    if (run !== historyRun) return;
                    while (waiting > 0) {                   // someone is waiting; they go first
                        await pause(60);
                        if (run !== historyRun) return;
                    }
                    const card = queue.shift();
                    const e = hist[+card.dataset.k];
                    if (!e || e.gone) continue;
                    const key = pictureKey(e);
                    if (pictures.has(key)) { paintCard(card, pictures.get(key)); continue; }
                    let got = null;
                    try {
                        got = await api().browse_history_picture(e.path);
                    } catch (err) {
                        got = null;
                    }
                    if (run !== historyRun) return;
                    keepPicture(key, (got && got.picture) || '');
                    paintCard(card, got && got.picture);
                }
            } finally {
                busy = false;
            }
        };
        const wanted = [...list.querySelectorAll('.history-card')].filter(card => {
            const e = hist[+card.dataset.k];
            return e && e.picture && !e.unreachable && !pictures.has(pictureKey(e));
        });
        if (typeof IntersectionObserver === 'undefined') {
            queue.push(...wanted);
            pump();
            return;
        }
        watcher = new IntersectionObserver((seen, me) => {
            for (const s of seen) {
                if (!s.isIntersecting) continue;
                me.unobserve(s.target);                     // each card asks once
                queue.push(s.target);
            }
            pump();
        }, { root: list, rootMargin: '240px' });
        for (const card of wanted) watcher.observe(card);
    }

    function updateHistoryCount() {
        const live = hist.filter(e => !e.gone);
        const opened = live.filter(e => e.group === 'opened').length;
        $('browserCount').textContent = t('browser.history_count', { opened: count(opened), saved: count(live.length - opened) });
        $('btnBrowserClearHistory').classList.toggle('hidden', !atHistory || !live.length);
    }

    function drawHistory() {
        stopHistoryPictures();
        const run = historyRun;
        const list = $('browserList');
        if (!hist.some(e => !e.gone)) {
            list.innerHTML = `<p class="browse-empty">${text(t('browser.history_empty'))}<br>
                <span class="muted">${text(t('browser.history_empty_hint'))}<br>
                ${text(t('browser.pick_folder'))}</span></p>`;
            selected = -1;
            $('btnBrowserOpen').disabled = true;
            updateHistoryCount();
            return;
        }
        list.innerHTML = GROUPS.map(g => {
            const cards = [];
            hist.forEach((e, i) => { if (e.group === g.id && !e.gone) cards.push(cardHtml(e, i)); });
            return `<section class="history-group" data-group="${g.id}">
                        <h3 class="history-head">${text(groupTitle(g))}</h3>
                        <div class="history-grid">${cards.join('')}</div>
                        <p class="history-empty${cards.length ? ' hidden' : ''}">${text(groupEmpty(g))}</p>
                    </section>`;
        }).join('');
        for (const card of list.querySelectorAll('.history-card')) {
            const known = pictures.get(pictureKey(hist[+card.dataset.k]));
            if (known) paintCard(card, known);                  // already in hand: no call at all
        }
        filterHistory();
        updateHistoryCount();
        watchPictures(run);
    }

    /* Typing in the filter hides cards rather than redrawing them, so pictures
       already shown stay put and a click in progress is not lost. */
    function filterHistory() {
        const filter = $('browserFilter').value.trim().toLowerCase();
        for (const section of $('browserList').querySelectorAll('.history-group')) {
            let any = 0, shown = 0;
            for (const card of section.querySelectorAll('.history-card')) {
                any++;
                const ok = matches(hist[+card.dataset.k], filter);
                card.classList.toggle('hidden', !ok);
                if (ok) shown++;
                else if (+card.dataset.k === selected) historySelect(-1);
            }
            const note = section.querySelector('.history-empty');
            const group = GROUPS.find(g => g.id === section.dataset.group);
            note.textContent = any ? t('browser.no_match') : groupEmpty(group);
            note.classList.toggle('hidden', shown > 0);
        }
    }

    function historyCard(i) {
        return $('browserList').querySelector(`.history-card[data-k="${i}"]`);
    }

    function historySelect(i) {
        selected = i;
        for (const card of $('browserList').querySelectorAll('.history-card.selected')) card.classList.remove('selected');
        const card = i >= 0 ? historyCard(i) : null;
        if (card) {
            card.classList.add('selected');
            card.scrollIntoView({ block: 'nearest' });
        }
        $('btnBrowserOpen').disabled = !canOpen(hist[i]);
    }

    /* Arrow keys move through the cards as they are laid out: left and right along
       the reading order, up and down to the nearest card in the row above or below. */
    function historyMove(dx, dy) {
        const cards = [...$('browserList').querySelectorAll('.history-card:not(.hidden)')];
        if (!cards.length) return;
        const at = cards.findIndex(c => +c.dataset.k === selected);
        if (at < 0) return historySelect(+cards[0].dataset.k);
        let next = at;
        if (dx) {
            next = Math.min(cards.length - 1, Math.max(0, at + dx));
        } else {
            const here = cards[at].getBoundingClientRect();
            let best = -1, bestScore = Infinity;
            cards.forEach((c, n) => {
                const r = c.getBoundingClientRect();
                const ahead = dy > 0 ? r.top - here.top : here.top - r.top;
                if (ahead <= 4) return;
                const score = ahead * 1000 + Math.abs(r.left - here.left);   // nearest row, then nearest column
                if (score < bestScore) { bestScore = score; best = n; }
            });
            if (best >= 0) next = best;
        }
        historySelect(+cards[next].dataset.k);
    }

    async function forgetCard(i) {
        const e = hist[i];
        if (!e || e.gone) return;
        let res = null;
        try {
            res = await foreground(() => api().browse_forget(e.path, e.group));
        } catch (err) {
            res = null;
        }
        if (!res || res.success === false) {
            $('browserCount').textContent = t('browser.forget_failed', { name: e.name });
            return;
        }
        e.gone = true;
        const card = historyCard(i);
        if (selected === i) {
            const cards = [...$('browserList').querySelectorAll('.history-card:not(.hidden)')];
            const at = cards.indexOf(card);
            const neighbour = cards[at + 1] || cards[at - 1];
            historySelect(neighbour ? +neighbour.dataset.k : -1);
        }
        if (!hist.some(x => !x.gone)) { drawHistory(); return; }
        const section = card && card.closest('.history-group');
        if (card) card.remove();
        if (section) filterHistory();
        updateHistoryCount();
    }

    function disarmClear() {
        if (clearArmed) clearTimeout(clearArmed);
        clearArmed = 0;
        const b = $('btnBrowserClearHistory');
        b.textContent = t('browser.clear_history');
        b.classList.remove('armed');
    }

    /* Asked twice, in place: the first click says what the second will do. */
    async function clearHistory() {
        const b = $('btnBrowserClearHistory');
        if (!clearArmed) {
            b.textContent = t('browser.clear_confirm');
            b.classList.add('armed');
            clearArmed = setTimeout(disarmClear, 4000);
            return;
        }
        disarmClear();
        let res = null;
        try {
            res = await foreground(() => api().browse_forget_recent());
        } catch (err) {
            res = null;
        }
        if (!res || res.success === false) {
            $('browserCount').textContent = t('browser.clear_failed');
            return;
        }
        for (const e of hist) e.gone = true;
        drawHistory();
    }

    async function showHistory() {
        const mine = ++token;
        thumbRun++;
        atHistory = true;
        stopHistoryPictures();
        disarmClear();
        $('browser').classList.add('at-history');
        $('browserList').innerHTML = `<p class="browse-empty">${text(t('browser.looking'))}</p>`;
        let res;
        try {
            res = await foreground(() => api().browse_history());
        } catch (e) {
            res = null;
        }
        if (mine !== token) return;
        hist = [];
        for (const g of GROUPS) {
            for (const e of (res && res[g.id]) || []) hist.push(Object.assign({}, e, { group: g.id }));
        }
        entries = [];
        selected = -1;
        folder = '';
        parent = null;
        $('btnBrowserOpen').disabled = true;
        $('btnBrowseUp').disabled = true;
        $('browserCrumbs').innerHTML = `<span class="crumb-current">${text(t('browser.history'))}</span>`;
        drawPlaces();
        if (!res || res.success === false) {
            $('browserList').innerHTML = `<p class="browse-empty">${text(t('browser.history_unreadable'))}<br>
                <span class="muted">${text(t('browser.history_unreadable_hint'))} ${text(t('browser.pick_folder'))}</span></p>`;
            $('browserCount').textContent = '';
            return;
        }
        drawHistory();
    }

    /* ---------- pictures for the history, taken from the 3D view ---------- */
    let onScreen = 0;               // bumped each time a different model is put on screen

    function pictureLater(path, delay, generation) {
        setTimeout(() => requestAnimationFrame(() => {
            if (generation !== onScreen) return;            // another model has the view now
            const mw = window.meshwright, view = window.viewer;
            if (!api() || !view || typeof view.thumbnail !== 'function' || (mw && !mw.hasModel)) return;
            const picture = view.thumbnail(THUMB_W, THUMB_H);
            if (!picture) return;
            Promise.resolve(api().browse_keep_picture(path, picture)).catch(() => {});
        }), delay);
    }

    /* Called once a model just opened is on screen. Taken twice: once the first frame
       has settled, and again after the textures, which arrive after the model, have
       had time to be drawn. */
    function pictureOfOpened(path) {
        if (!path) return;
        const generation = ++onScreen;
        pictureLater(path, 1200, generation);
        pictureLater(path, 6000, generation);
    }

    /* Called right after a save: what is on screen is what was saved. */
    function pictureOfSaved(path) {
        if (path) pictureLater(path, 60, onScreen);
    }

    /* ---------- opening ---------- */
    /* `opts.model`: for a ZIP from History, the model in it opened last time. */
    function openFile(path, opts) {
        close();
        if (opening) opening(path, opts || {});
    }

    const openEntry = e => openFile(e.path, e.model ? { model: e.model } : {});

    /* ---------- the dialog itself ---------- */
    const isOpen = () => !$('browser').classList.contains('hidden');

    function close() {
        token++;
        thumbRun++;
        lookToken++;
        stopHistoryPictures();
        disarmClear();
        $('browser').classList.add('hidden');
    }

    async function open(onPick) {
        opening = onPick;
        if (!api()) return;
        $('browser').classList.remove('hidden');
        $('browserFilter').value = '';
        showPreview(null);
        try {
            // Asked for every time: `start` is wherever the last model came from.
            places = await foreground(() => api().browse_places());
        } catch (e) {
            places = { folders: [], drives: [], start: '' };
        }
        drawPlaces();
        // The history first, when there is one: the file wanted is usually in it.
        if (places.history_count > 0) await showHistory();
        else await go(places.start || '');
        $('browserList').focus();
    }

    function openChosen() {
        if (atHistory) {
            if (canOpen(hist[selected])) openEntry(hist[selected]);
        } else if (entries[selected]) {
            openFile(entries[selected].path);
        }
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        $('btnBrowserClose').addEventListener('click', close);
        $('btnBrowserCancel').addEventListener('click', close);
        $('btnBrowserOpen').addEventListener('click', openChosen);
        $('btnBrowseUp').addEventListener('click', () => { if (parent) go(parent); });
        $('browserShowAll').addEventListener('change', () => { if (!atHistory) go(folder); });
        $('browserFilter').addEventListener('input', () => {
            if (atHistory) { filterHistory(); return; }
            selected = -1; draw(); $('btnBrowserOpen').disabled = true;
        });
        $('browser').addEventListener('click', e => { if (e.target === $('browser')) close(); });
        $('btnBrowserClearHistory').addEventListener('click', clearHistory);

        // One listener for every card, however often the cards are drawn: a card
        // redrawn between press and release would otherwise swallow the click.
        $('browserList').addEventListener('click', e => {
            if (!atHistory) return;
            const card = e.target.closest('.history-card');
            if (!card) return;
            const i = +card.dataset.k;
            if (e.target.closest('[data-forget]')) { e.stopPropagation(); forgetCard(i); return; }
            historySelect(i);
            if (canOpen(hist[i])) openEntry(hist[i]);
        });

        $('btnBrowseWindows').addEventListener('click', async () => {
            close();
            const path = await api().select_file_dialog();
            if (path && opening) opening(path);
        });

        // Capture, so the dialog answers the arrow keys before the viewport does.
        document.addEventListener('keydown', e => {
            if (!isOpen()) return;
            const typing = e.target === $('browserFilter');
            if (e.key === 'Escape') { e.stopPropagation(); e.preventDefault(); close(); return; }
            if (atHistory) {
                const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
                const step = arrows[e.key];
                if (step && !(typing && step[0])) {         // left and right still move the caret in the filter
                    e.stopPropagation(); e.preventDefault(); historyMove(step[0], step[1]); return;
                }
                if (e.key === 'Enter') {
                    e.stopPropagation(); e.preventDefault();
                    if (selected < 0) historyMove(0, 0); else openChosen();
                    return;
                }
                if (e.key === 'Delete' && !typing) {
                    e.stopPropagation(); e.preventDefault();
                    if (selected >= 0) forgetCard(selected);
                    return;
                }
            }
            if (e.key === 'ArrowDown') { e.stopPropagation(); e.preventDefault(); move(1); return; }
            if (e.key === 'ArrowUp') { e.stopPropagation(); e.preventDefault(); move(-1); return; }
            if (e.key === 'Enter') { e.stopPropagation(); e.preventDefault(); if (selected >= 0) activate(selected); return; }
            if (e.key === 'Backspace' && !typing) { e.stopPropagation(); e.preventDefault(); $('btnBrowseUp').click(); return; }
            if (!typing && e.key.length === 1 && !e.ctrlKey && !e.altKey) {
                $('browserFilter').focus();             // start typing anywhere to filter
                return;
            }
            e.stopPropagation();                        // nothing else reaches the app behind
        }, true);
    });

    window.meshwrightBrowser = {
        open, close, isOpen, pictureOfOpened, pictureOfSaved,
        // Another model's tab is now on screen: a picture still to be taken of the
        // last one opened would be of the wrong model, so it is not taken.
        otherModel: () => { onScreen++; },
        // The wording of the history cards, without the page. tests/test_history_view.cjs.
        words: { whenText, cardLines, cardNote, canOpen, matches },
    };
})();
