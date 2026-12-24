/* Meshwright — Geekatplay Studio */
document.addEventListener('DOMContentLoaded', () => {
    const $ = (id) => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;

    let current = null; // last analysis

    /* ---------- status ---------- */
    const status = $('status'), statusText = $('statusText');
    let statusTimer = null;
    function setStatus(text, kind = 'busy', autohide = 0) {
        // An answer kept for another tab (tabs.js) comes back with an empty error. The
        // line still says what was under way ("Repairing…") for a model no longer on
        // screen, so it goes; the toast from tabs.js says where the result is.
        if (!text) {
            clearTimeout(statusTimer);
            status.classList.add('hidden');
            return;
        }
        clearTimeout(statusTimer);
        statusText.textContent = text;
        status.className = `status ${kind}`;
        if (autohide) statusTimer = setTimeout(() => status.classList.add('hidden'), autohide);
    }

    /* ---------- helpers ---------- */
    const fmt = (n) => (n == null ? '–' : Number(n).toLocaleString());
    const yesno = (b) => (b ? 'Yes' : 'No');

    function b64ToBuffer(b64) {
        const bin = atob(b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        return bytes.buffer;
    }

    /* A preview array as the viewer takes it. Over the binary transport it is already a
       typed array (preview_transport.js); the base64 form is decoded here as before. */
    const asArray = (value) => (typeof value === 'string' ? b64ToBuffer(value) : value);

    /* The geometry of a preview, for viewer.loadGeometry. */
    const previewGeometry = (p) => ({
        vertices: asArray(p.vertices),
        faces: asArray(p.faces),
        boundary_edges: asArray(p.boundary_edges),
        uvs: p.uvs ? asArray(p.uvs) : null,
        paint_slots: paintSlots(p),
    });

    /* An answer whose preview is still a URL: it reached the page by a way the
       transport did not wrap. Fetched now, then shown as it would have been. */
    function fetchedFirst(res, then) {
        const transport = window.meshwrightPreview;
        if (!res || !res.preview_url || res.preview || !transport) return false;
        transport.resolve(res).then(then, (e) => setStatus(`Could not show the model: ${e.message}`, 'error', 6000));
        return true;
    }

    /* Filament of each display vertex, one byte each, when the model is painted. */
    const paintSlots = (preview) => {
        if (!preview || !preview.paint_slots) return null;
        const slots = preview.paint_slots;
        return typeof slots === 'string' ? new Uint8Array(b64ToBuffer(slots)) : slots;
    };

    /* Viewport detail. A dense model is drawn simplified so it appears quickly;
       the mesh itself, the diagnostics and every export use all of it. */
    const detailSlider = $('viewDetail'), detailSeg = $('segDetail'), detailValue = $('valDetail');
    let detailPending = null;

    function showDetail(detail, quiet = false) {
        if (!detail || !detailSlider) return;
        const pct = Math.round(detail.fraction * 100);
        detailSlider.disabled = false;
        detailSlider.value = Math.max(5, Math.min(100, pct));
        detailValue.textContent = `${pct}%`;
        detailSeg.classList.toggle('reduced', !!detail.reduced);

        // Not again each time its tab is shown: it was said when the model opened.
        if (detail.reduced && !quiet) {
            toast('lod', { kind: 'info', title: `Viewport showing ${pct}% of this model`,
                // Toast bodies are plain text, so no markup here.
                body: `${fmt(detail.faces_total)} triangles is a lot to draw, so the view is simplified `
                    + `to ${fmt(detail.faces_shown)} to keep things quick. Drag the Detail slider up for `
                    + `the full mesh — diagnostics, repair, Simplify and export always use every triangle.`,
                ms: 14000 });
        }
    }

    async function applyDetail(percent) {
        if (!api() || !current) return;
        detailSlider.disabled = true;
        try {
            const res = await api().set_preview_detail(percent >= 100 ? 1.0 : percent / 100);
            if (res && res.stale) return;            // that model's tab is not on screen any more
            if (!res || !res.success) { setStatus((res && res.error) || 'Could not change detail', 'error', 5000); return; }
            if (res.preview_url && !res.preview && window.meshwrightPreview) await window.meshwrightPreview.resolve(res);
            if (window.viewer && res.preview) {
                window.viewer.loadGeometry(previewGeometry(res.preview),
                    res.shell_face_counts || null, { gpuKey: res.gpu_key || null, detail: res.detail || null });
                if (shellHighlight) window.viewer.showShells(shellSelection);
            }
            showDetail(res.detail);
        } catch (e) {
            setStatus(`Could not change detail: ${e.message}`, 'error', 5000);
        } finally {
            detailSlider.disabled = false;
        }
    }

    if (detailSlider) {
        detailSlider.addEventListener('input', () => { detailValue.textContent = `${detailSlider.value}%`; });
        detailSlider.addEventListener('change', () => {
            clearTimeout(detailPending);
            const wanted = +detailSlider.value;
            detailPending = setTimeout(() => applyDetail(wanted), 150);
        });
    }

    /* `view` (optional) is passed to the viewer: {keepView, paintOnly}. Colour edits
       keep the camera where it is; everything else frames the model as before.
       `view.tabSwitch`: a tab is being shown again, so what was said when it opened
       is not said again. `view.attached`: its model was put back from the graphics card
       (tabs.js), so the result carries no geometry; `view.detail` is what that copy shows.

       A result about a model whose tab is not on screen is not drawn: tabs.js keeps it
       with that tab and says so (the stale-result guard, MODEL_TABS.md §4.5). Returns
       false then, true when it was shown. */
    function showModel(res, view) {
        if (!res) return false;
        const tabs = window.meshwrightTabs;
        if (tabs && !tabs.accepts(res)) return false;
        if (fetchedFirst(res, () => showModel(res, view))) return true;
        const quiet = !!(view && view.tabSwitch);
        if (res.preview && window.viewer) {
            const t = performance.now();
            const p = res.preview;
            window.viewer.loadGeometry(previewGeometry(p), res.shell_face_counts || null, {
                // A file just opened is framed afresh; anything done to it afterwards
                // leaves the camera where the person put it.
                ...(view || { fresh: /^(load|recover)/.test(String(res.operation || 'load')) }),
                // Which copy this is: a tab left keeps it on the graphics card under it.
                gpuKey: res.gpu_key || null, detail: p.detail || null,
            });
            logLine(`Viewport updated in ${Math.round(performance.now() - t)} ms`, 'info');
        }
        $('emptyState').classList.add('hidden');
        hasModel = true;
        if (res.preview && res.preview.detail) showDetail(res.preview.detail, quiet);
        else if (view && view.attached && view.detail) showDetail(view.detail, true);
        if (res.analysis) renderAnalysis(res.analysis);
        renderShells(res.shells || null, quiet);
        renderExportParts();
        updateStateUI(res);
        for (const id of ['btnRepair', 'btnReduce', 'btnExport', 'btnPack', 'sliderReduce', 'targetInput', 'btnUnwrapUV', 'btnLoadTexture', 'btnOpenUv', 'btnPrintCheck', 'btnRingMeasure']) {
            if ($(id)) $(id).disabled = false;
        }
        document.querySelectorAll('.rot').forEach(b => b.disabled = false);
        if (window.meshwrightRing) window.meshwrightRing.refresh();
        if (window.meshwrightScale) window.meshwrightScale.refresh(res);
        if (window.meshwrightCut) window.meshwrightCut.refresh(res);
        // The cuts drawn on this model come with it (draw_cuts.js); `view` tells a tab shown from a file opened.
        if (window.meshwrightDrawCuts) window.meshwrightDrawCuts.refresh(res, view);
        if (window.meshwrightStand) window.meshwrightStand.refresh(res);
        // A file just opened with problems for the slicer: the alert over the view (alert.js).
        if (window.meshwrightAlert) window.meshwrightAlert.opened(res, view);
        updateTarget();

        // A textured model opens showing its texture, not the piece colours.
        if (res.textures && res.textures.has_textures) dropShellHighlight();

        if (res.textures && window.meshwrightTexture) {
            // Cheap: a summary, not the pixels. The texture panel re-fetches the maps
            // itself only when their version has actually moved.
            const summary = res.uv_layout ? { ...res.textures, uv_layout: res.uv_layout } : res.textures;
            window.meshwrightTexture.applyTextureState(summary);
        }

        // The colour panel follows every model result: load, undo, redo, repair.
        if (window.meshwrightColour) window.meshwrightColour.refresh(res);
        // After Colour printing, so the filaments it offers are this result's.
        if (window.meshwrightPlinth) window.meshwrightPlinth.refresh(res);
        if (window.meshwrightHollow) window.meshwrightHollow.refresh(res);
        if (window.meshwrightMaterials) window.meshwrightMaterials.refresh(res);
        if (window.meshwrightFur) window.meshwrightFur.refresh(res);
        return true;
    }

    /* ---------- toasts & progress ----------
       Long operations announce themselves with an estimate, tick a progress bar
       while they run, and report the real elapsed time when they finish. */
    const toastBox = $('toasts');
    const toasts = new Map();          // key -> {el, timer, started, eta, raf}
    const globalProgressEl = $('globalProgress');
    const globalProgressBar = $('globalProgressBar');
    let globalProgressHideTimer = null;

    function showGlobalProgress(pct) {
        if (!globalProgressEl) return;
        clearTimeout(globalProgressHideTimer);
        globalProgressEl.classList.remove('hidden');
        if (pct != null && globalProgressBar) {
            globalProgressBar.style.width = `${Math.max(0, Math.min(100, pct))}%`;
        }
    }

    function hideGlobalProgress(now = false) {
        if (!globalProgressEl) return;
        clearTimeout(globalProgressHideTimer);
        if (now) {
            globalProgressEl.classList.add('hidden');
            if (globalProgressBar) globalProgressBar.style.width = '0%';
        } else {
            if (globalProgressBar) globalProgressBar.style.width = '100%';
            globalProgressHideTimer = setTimeout(() => {
                globalProgressEl.classList.add('hidden');
                if (globalProgressBar) globalProgressBar.style.width = '0%';
            }, 350);
        }
    }

    function setLoadingUI(loading, label) {
        const spinner = $('emptySpinner');
        const svg = $('emptySvg');
        const prompt = $('emptyPrompt');
        const demo = $('btnDemo');
        const link = $('btnEmptyLink');
        if (spinner && svg && prompt) {
            if (loading) {
                spinner.classList.remove('hidden');
                svg.classList.add('hidden');
                if (label) prompt.textContent = label;
                if (demo) demo.disabled = true;
                if (link) link.classList.add('hidden');
            } else {
                spinner.classList.add('hidden');
                svg.classList.remove('hidden');
                prompt.textContent = window.t('chrome.empty_prompt');
                if (demo) demo.disabled = false;
                if (link) link.classList.remove('hidden');
            }
        }
    }

    function dismissToast(key) {
        const t = toasts.get(key);
        if (!t) return;
        clearTimeout(t.timer);
        cancelAnimationFrame(t.raf);
        t.el.classList.add('leaving');
        setTimeout(() => t.el.remove(), 200);
        toasts.delete(key);
        activeOps.delete(key);
    }

    function toast(key, { kind = 'info', title, body = '', sticky = false, ms = 6000, progress = false } = {}) {
        let t = toasts.get(key);
        if (!t) {
            const el = document.createElement('div');
            el.className = `toast ${kind}`;
            el.innerHTML = `<div class="toast-head">
                    <span class="mark"></span>
                    <span class="toast-title"></span>
                    <span class="toast-time"></span>
                    <button class="toast-x" title="Dismiss">&times;</button>
                </div>
                <div class="toast-body"></div>
                <div class="toast-bar hidden"><i></i></div>`;
            el.querySelector('.toast-x').addEventListener('click', () => dismissToast(key));
            toastBox.appendChild(el);
            t = { el, timer: null, raf: 0 };
            toasts.set(key, t);
        }
        clearTimeout(t.timer);
        cancelAnimationFrame(t.raf);
        t.el.className = `toast ${kind}`;
        t.el.querySelector('.mark').innerHTML =
            kind === 'busy' ? '<span class="spin"></span>' :
            kind === 'ok' ? '<span class="tick">✓</span>' :
            kind === 'error' ? '<span class="bang">!</span>' :
            kind === 'warn' ? '<span class="warnmark">!</span>' : '';
        t.el.querySelector('.toast-title').textContent = title;
        const bodyEl = t.el.querySelector('.toast-body');
        bodyEl.textContent = body;
        bodyEl.classList.toggle('hidden', !body);
        t.el.querySelector('.toast-bar').classList.toggle('hidden', !progress);
        if (!sticky) t.timer = setTimeout(() => dismissToast(key), ms);
        return t;
    }

    /* Runs the elapsed-time counter and the estimate bar for a running job. */
    function runProgress(key, etaSeconds) {
        const t = toasts.get(key);
        if (!t) return;
        t.started = performance.now();
        const timeEl = t.el.querySelector('.toast-time');
        const bar = t.el.querySelector('.toast-bar i');
        showGlobalProgress(0);
        const tick = () => {
            if (!toasts.has(key)) return;
            const s = (performance.now() - t.started) / 1000;
            timeEl.textContent = s < 60 ? `${s.toFixed(0)}s` : `${Math.floor(s / 60)}m ${(s % 60).toFixed(0)}s`;
            if (etaSeconds > 0) {
                // asymptotic: approaches but never reaches 100% until it really finishes
                const frac = 1 - Math.exp(-s / etaSeconds);
                const pct = Math.min(95, frac * 95);
                bar.style.width = `${pct.toFixed(1)}%`;
                showGlobalProgress(pct);
            }
            t.raf = requestAnimationFrame(tick);
        };
        tick();
    }

    /* Called from Python for every long operation. */
    /* The cup who walks along the bottom while the engine works.

       He turns out for the two waits that are about the model as a whole — opening
       one and writing one out — and not for the rest. Every long job emits progress,
       and putting him on all of them meant he was walking most of the time a model
       was open, which makes him scenery rather than a signal. The repairs, reductions
       and unwraps still have their progress toast, which is the thing you watch when
       you are waiting on a step rather than on the file. */
    const walker = () => window.meshwrightWalker;
    const WALKS_FOR = new Set(['load', 'export', 'bake_glb']);
    const activeOps = new Set();
    let isModelLoading = false;

    function onProgress(ev) {
        // Cards that run several jobs as one (Make printable) follow which is under way.
        try { document.dispatchEvent(new CustomEvent('meshwright:progress', { detail: ev })); } catch { /* a listener's fault, not the job's */ }
        // While the page opens a model it runs that toast itself; the engine's own load
        // events for the same model would only start a second one. Waiting in the
        // queue is still said, on the page's toast.
        const pageLoad = ev.operation === 'load' && isModelLoading;
        if (ev.tab_id && pageLoad && ev.state !== 'queued') return;
        // Each model's operations have toasts of their own (two can wait at once).
        const tabsMod = window.meshwrightTabs;
        const key = tabsMod && ev.tab_id && !pageLoad ? tabsMod.logic.progressKey(ev) : (ev.operation || 'job');
        if (ev.state === 'queued') {
            const t = toasts.get(key);
            if (pageLoad && t) {
                const bodyEl = t.el.querySelector('.toast-body');
                bodyEl.textContent = 'Waiting for another model\'s work to finish first. It opens by itself straight after.';
                bodyEl.classList.remove('hidden');
            } else {
                // The engine words it: "Queued: Simplify on b.stl" / "It starts by itself as
                // soon as Repair on big.stl has finished."
                toast(key, { kind: 'info', title: ev.title || 'Queued',
                    body: `${ev.body || 'It starts by itself as soon as the job before it has finished.'} You can keep working on your other models meanwhile.`,
                    sticky: true });
            }
            return;
        }
        if (ev.state === 'begun') {                      // its turn has come: the notice that it waits goes
            if (!pageLoad) dismissToast(key);
            return;
        }
        // start and stop have to agree on the set, or a job he ignored would still
        // count down the one he is actually walking for.
        if (walker() && WALKS_FOR.has(ev.operation)) {
            if (ev.state === 'start') {
                if (!activeOps.has(key)) walker().start(ev.label);
            } else if (activeOps.has(key) && !(ev.operation === 'load' && isModelLoading)) {
                walker().stop();
            }
        }
        // A job on a model that is not on screen (or any job while several are open)
        // says which model it is working on: "Repairing mesh in big.stl".
        const label = tabsMod && ev.tab_id && ev.label ? tabsMod.jobTitle(ev) : ev.label;
        if (ev.state === 'start') {
            activeOps.add(key);
            const faces = ev.faces ? `${fmt(ev.faces)} faces · ` : '';
            toast(key, { kind: 'busy', title: label, body: `${faces}${ev.eta_text}`, sticky: true, progress: true });
            runProgress(key, ev.eta || 0);
            document.body.classList.add('working');
            logLine(`${ev.label} — ${ev.eta_text}`, 'info', ev.tab_id);
        } else if (ev.state === 'progress') {
            const t = toasts.get(key);
            if (t) {
                if (ev.label) t.el.querySelector('.toast-title').textContent = label;
                if (ev.body) {
                    const bodyEl = t.el.querySelector('.toast-body');
                    bodyEl.textContent = ev.body;
                    bodyEl.classList.remove('hidden');
                }
                if (ev.percent != null) {
                    const bar = t.el.querySelector('.toast-bar i');
                    if (bar) bar.style.width = `${Math.max(0, Math.min(100, ev.percent))}%`;
                    showGlobalProgress(ev.percent);
                }
            }
        } else if (ev.state === 'done') {
            if (ev.operation === 'load' && isModelLoading) {
                const el = toasts.get(key);
                if (el) {
                    cancelAnimationFrame(el.raf);
                    const bar = el.el.querySelector('.toast-bar i');
                    if (bar) bar.style.width = '92%';
                    el.el.querySelector('.toast-title').textContent = (ev.label || 'Loading').replace(/…$/, '') + '…';
                    const bodyEl = el.el.querySelector('.toast-body');
                    bodyEl.textContent = 'Rendering 3D viewport…';
                    bodyEl.classList.remove('hidden');
                }
                showGlobalProgress(92);
                return;
            }
            activeOps.delete(key);
            const el = toasts.get(key);
            if (el) { cancelAnimationFrame(el.raf); el.el.querySelector('.toast-bar i').style.width = '100%'; }
            hideGlobalProgress(false);
            // A run of several jobs (Make printable) has no one time of its own to say.
            toast(key, { kind: 'ok', title: (label || '').replace(/…$/, ''),
                body: ev.elapsed !== '' && ev.elapsed != null ? `Finished in ${ev.elapsed}s` : 'Finished', ms: 5000 });
            document.body.classList.remove('working');
        } else if (ev.state === 'cancelled') {
            // Stopped on purpose: the toast simply goes.
            dismissToast(key);
            hideGlobalProgress(true);
            document.body.classList.remove('working');
            logLine(`${ev.label || 'Job'}: cancelled`, 'info', ev.tab_id);
        } else if (ev.state === 'error') {
            activeOps.delete(key);
            const el = toasts.get(key);
            if (el) cancelAnimationFrame(el.raf);
            hideGlobalProgress(true);
            toast(key, { kind: 'error', title: label, body: ev.error || 'Failed', ms: 10000 });
            document.body.classList.remove('working');
        }
    }

    /* ---------- state / undo / redo ---------- */
    // The Simplify result line describes one state of the model. Once the model is
    // anything else — undone, redone, repaired — the line would be describing a
    // reduction that is not on screen, so it goes.
    let reduceLineState = null;
    function updateStateUI(res) {
        if (res.state_id != null) $('stateBadge').textContent = `state #${res.state_id}`;
        if (res.state_id != null && reduceLineState != null && res.state_id !== reduceLineState) {
            $('reduceResult').textContent = '';
            reduceLineState = null;
        }
        if ('can_undo' in res) $('btnUndo').disabled = !res.can_undo;
        if ('can_redo' in res) $('btnRedo').disabled = !res.can_redo;
    }
    async function step(which) {
        try {
            const res = await api()[which]();
            if (!res.success) { setStatus(res.error, 'error', 4000); return; }
            // Undoing a brush stroke must not throw the view back home; undoing
            // something that changed the model's size still frames it afresh.
            if (!showModel(res, { keepView: 'same-shape' })) return;   // another tab is on screen now
            $('report').classList.add('hidden');
            setStatus(`${which === 'undo' ? 'Undo' : 'Redo'} → state #${res.state_id} (${res.operation})`, 'ok', 3000);
        } catch (e) {
            setStatus(`${which} failed: ${e.message}`, 'error', 4000);
        }
    }
    $('btnUndo').addEventListener('click', () => step('undo'));
    $('btnRedo').addEventListener('click', () => step('redo'));

    /* A mutating result that was rejected by the safety guard. */
    function handleRejected(res, retry) {
        if (!res.rejected) return false;
        openModal('Change rejected',
            `<p>${res.reason.charAt(0).toUpperCase() + res.reason.slice(1)}.</p>
             <p>The previous state (#${res.state_id}) was kept. The result would have been
             <strong>${res.would_be.verdict}</strong> (score ${res.would_be.score}).</p>`,
            [{ label: 'Keep current', primary: true }, { label: 'Apply anyway', action: retry }]);
        setStatus(`Rejected: ${res.reason}`, 'rejected', 6000);
        toast('rejected', { kind: 'warn', title: 'Change rejected — previous state kept',
                            body: res.reason, ms: 12000 });
        return true;
    }

    /* ---------- modal ---------- */
    /* An action with `focus: true` takes the keyboard when the dialog opens, and the
       keyboard goes back where it was when it closes. Opt-in: some dialogs have a
       primary button that closes the model, which a stray Enter must not press. */
    let modalReturnFocus = null;
    function openModal(title, bodyHtml, actions) {
        $('modalTitle').textContent = title;
        $('modalBody').innerHTML = bodyHtml;
        const box = $('modalActions');
        box.innerHTML = '';
        let focus = null;
        for (const act of actions) {
            const b = document.createElement('button');
            b.type = 'button';
            b.className = 'btn' + (act.primary ? ' btn-primary' : '');
            b.textContent = act.label;
            b.addEventListener('click', () => { closeModal(); if (act.action) act.action(); });
            box.appendChild(b);
            if (act.focus && !focus) focus = b;
        }
        const wasHidden = $('modal').classList.contains('hidden');
        $('modal').classList.remove('hidden');
        if (focus) {
            if (wasHidden) modalReturnFocus = document.activeElement;
            focus.focus();
        }
    }
    function closeModal() {
        $('modal').classList.add('hidden');
        const back = modalReturnFocus;
        modalReturnFocus = null;
        if (back && back.isConnected && typeof back.focus === 'function' && document.activeElement !== back
            && (!document.activeElement || document.activeElement === document.body || $('modal').contains(document.activeElement))) {
            back.focus();
        }
    }
    $('modal').addEventListener('click', e => { if (e.target === $('modal')) closeModal(); });

    /* ---------- crash recovery ---------- */
    /* The tabs of last time are already open when the window starts (§5f); this only
       says so: the status line after a quit or an update, a toast after a crash. */
    function tabsRestored(info) {
        const tabsMod = window.meshwrightTabs;
        if (!tabsMod || !tabsMod.logic.restoreNotice) return;
        const say = tabsMod.logic.restoreNotice(info);
        if (say.status) setStatus(say.status.text, say.status.kind, say.status.ms);
        for (const t of say.toasts) toast(t.key, { kind: t.kind, title: t.title, body: t.body, ms: t.ms });
    }

    /* Sessions left by version 2.2.0 (journal.json + snapshots): every model the last
       run left behind comes back, each in a tab of its own, as its shape after the last
       change. Older runs are discarded, as before. */
    function offerRecovery(sessions) {
        if (!sessions || !sessions.length) return;
        const tabsMod = window.meshwrightTabs;
        const groups = tabsMod ? tabsMod.logic.sessionGroups(sessions)
            : { now: [sessions[0]], older: sessions.slice(1) };
        const now = groups.now.length ? groups.now : [sessions[0]];
        const older = sessions.filter(o => !now.includes(o));
        const nameOf = s => escapeHtml(s.source_file ? s.source_file.split(/[\\/]/).pop() : 'unknown file');
        const what = s => `<strong>${nameOf(s)}</strong> (state #${s.last.id}, ${escapeHtml(s.last.operation)}, `
            + `${fmt(s.last.faces)} faces${s.last.verdict ? `, ${escapeHtml(s.last.verdict)}` : ''})`;
        const many = now.length > 1;
        const why = now[0].reason === 'update'
            ? `Meshwright closed to update itself, and kept your ${many ? `${now.length} models` : 'model'}.`
            : 'Meshwright did not close cleanly last time.';
        const list = many
            ? `<ul class="recover-list">${now.map(s => `<li>${what(s)}</li>`).join('')}</ul>
               <p>Each comes back in a tab of its own, as its shape after the last change.</p>`
            : `<p>A snapshot of ${what(now[0])} is available.</p>`;
        openModal(many ? `Recover ${now.length} models?` : 'Recover previous session?',
            `<p>${why}</p>${list}
             ${older.length ? `<p>${older.length} older session(s) will be discarded.</p>` : ''}`,
            [{ label: many ? `Recover all ${now.length}` : 'Recover', primary: true, action: async () => {
                let back = 0;
                for (const s of now) {
                    setStatus(many ? `Recovering ${back + 1} of ${now.length}…` : 'Recovering…');
                    let res;
                    try { res = await api().recover_session(s.session, 'new_tab'); } catch (e) { res = { success: false, error: e.message }; }
                    if (!res || !res.success) {
                        toast(`recover-${s.session}`, { kind: 'error', title: `${nameOf(s).replace(/<[^>]+>/g, '')} could not be recovered`,
                            body: (res && res.error) || 'The snapshot could not be read.', ms: 12000 });
                        continue;
                    }
                    back++;
                    if (tabsMod) await tabsMod.adopt(res, () => { showModel(res); }, { file: s.source_file || '' });
                    else showModel(res);
                }
                if (back) setStatus(back > 1 ? `${back} models recovered` : 'Session recovered', 'ok', 3000);
                for (const o of older) api().discard_session(o.session);
            } },
            { label: 'Discard', action: () => sessions.forEach(o => api().discard_session(o.session)) }]);
    }

    /* ---------- console ---------- */
    const consoleEl = $('console'), consoleBody = $('consoleBody');
    function logLine(msg, level = 'info', tabId = null) {
        // A line about a model whose tab is not on screen says which model.
        const tabsMod = window.meshwrightTabs;
        if (tabId && tabsMod && tabId !== tabsMod.active && tabsMod.count() > 1) {
            const who = tabsMod.nameOf(tabId);
            if (who && !String(msg).startsWith(`${who}:`)) msg = `${who}: ${msg}`;
        }
        const d = document.createElement('div');
        d.className = level;
        const t = new Date();
        const hh = [t.getHours(), t.getMinutes(), t.getSeconds()].map(n => String(n).padStart(2, '0')).join(':');
        d.innerHTML = `<span class="time">${hh}</span>`;
        d.appendChild(document.createTextNode(msg));
        consoleBody.appendChild(d);
        if (consoleBody.children.length > 500) consoleBody.removeChild(consoleBody.firstChild);
        consoleBody.scrollTop = consoleBody.scrollHeight;
        if (level === 'error') openConsole(true);
    }
    function openConsole(open) {
        consoleEl.classList.toggle('open', open);
        $('btnConsole').classList.toggle('active', open);
    }
    $('btnConsole').addEventListener('click', () => openConsole(!consoleEl.classList.contains('open')));
    $('btnConsoleClose').addEventListener('click', () => openConsole(false));
    $('btnConsoleClear').addEventListener('click', () => { consoleBody.innerHTML = ''; });

    /* ---------- shells ---------- */
    let shellSelection = new Set();
    // renderShells builds its own sync function each time; these keep a handle on
    // the current one so the right-click menu can drive the same selection the
    // Separate pieces panel does, instead of a second one that disagrees with it.
    let syncShells = () => {};
    let shellList = [];
    let shellHighlight = true;

    /* Piece colours and a shading mode cannot both be on the mesh — the shell overlay
       paints vertex colours straight onto it, and viewer.setMode() will not fight that,
       so it quietly does nothing while the overlay is up.

       That is fine while somebody is picking pieces to delete, and wrong the rest of
       the time. A model in 49 pieces with an 8192px texture opened flat grey: the map
       was loaded, the UVs were there, the button said PBR, and the overlay was on top
       of all of it. So anything that asks for a shading mode takes the overlay down
       first, and the Highlight button puts it back whenever it is wanted. */
    function dropShellHighlight() {
        if (!shellHighlight) return;
        shellHighlight = false;
        const btn = $('btnShellsHighlight');
        if (btn) btn.classList.remove('active');
        if (window.viewer) window.viewer.hideShells();
    }
    function renderShells(shells, quiet = false) {
        const card = $('cardShells');
        shellSelection = new Set();
        window.viewer.onPiecePick = null;
        // Whatever the weld panel said was about the pieces before these (weld.js).
        if (window.meshwrightWeld) window.meshwrightWeld.reset();
        if (!shells || shells.length < 2) {
            card.classList.add('hidden');
            $('shellCount').textContent = '';
            $('shellList').innerHTML = '';
            // Nothing left to act on: the last list's handlers and buttons go with it,
            // or Ctrl+A and Delete would reach pieces that are not there any more.
            shellList = [];
            syncShells = () => {};
            $('btnShellsAll').onclick = null;
            $('btnShellsRemove').disabled = true;
            $('btnShellsRemove').textContent = 'Remove selected';
            $('btnShellsWeld').disabled = true;
            $('btnShellsWeld').textContent = 'Weld selected';
            window.viewer.hideShells();
            return;
        }
        card.classList.remove('hidden');
        $('shellCount').textContent = shells.length;
        const list = $('shellList');
        list.innerHTML = '';
        const syncShellButtons = () => {
            list.querySelectorAll('li').forEach(li => {
                const cb = li.querySelector('input');
                cb.checked = shellSelection.has(Number(cb.dataset.i));
                li.classList.toggle('selected', cb.checked);
            });
            $('btnShellsRemove').disabled = shellSelection.size === 0 || shellSelection.size === shells.length;
            $('btnShellsRemove').textContent = shellSelection.size ? `Remove ${shellSelection.size} selected` : 'Remove selected';
            const weld = window.meshwrightWeld;
            $('btnShellsWeld').disabled = !(weld ? weld.logic.canWeld(shellSelection.size) : shellSelection.size >= 2);
            $('btnShellsWeld').textContent = weld ? weld.logic.buttonLabel(shellSelection.size) : 'Weld selected';
            $('btnShellsAll').textContent = shellSelection.size === shells.length ? 'Select none' : 'Select all';
            if (shellHighlight) window.viewer.showShells(shellSelection);
            if (weld) weld.selectionChanged();
        };
        syncShells = syncShellButtons;
        shellList = shells;
        window.viewer.onPiecePick = (piece, toggle) => {
            shellSelection = window.viewer.constructor.pickSelection(shellSelection, piece, toggle);
            if (piece !== null) {
                shellHighlight = true;
                $('btnShellsHighlight').classList.add('active');
            }
            syncShellButtons();
        };
        $('btnShellsAll').onclick = () => {
            const all = shellSelection.size !== shells.length;
            shellSelection = new Set(all ? shells.map(sh => sh.index) : []);
            list.querySelectorAll('li').forEach(li => {
                const cb = li.querySelector('input');
                cb.checked = all;
                li.classList.toggle('selected', all);
            });
            syncShellButtons();
        };
        shells.forEach(sh => {
            const li = document.createElement('li');
            const c = window.viewer.constructor.shellColor(sh.index, false);
            const size = sh.size_mm.map(v => v.toFixed(1)).join('×');
            li.innerHTML = `<input type="checkbox" data-i="${sh.index}"><span class="sw" style="background:#${c.getHexString()}"></span>` +
                `<span>Piece ${sh.index + 1}${sh.watertight ? '' : ' (open)'}</span><span class="meta">${fmt(sh.faces)} tri · ${size} mm</span>`;
            li.addEventListener('click', e => {
                const cb = li.querySelector('input');
                if (e.target !== cb) cb.checked = !cb.checked;
                li.classList.toggle('selected', cb.checked);
                if (cb.checked) shellSelection.add(sh.index); else shellSelection.delete(sh.index);
                syncShellButtons();
            });
            list.appendChild(li);
        });
        syncShellButtons();
        if (!quiet) logLine(`${shells.length} separate pieces found — review them in the Separate pieces panel`, 'warn');
    }
    $('btnShellsHighlight').addEventListener('click', e => {
        shellHighlight = !shellHighlight;
        e.currentTarget.classList.toggle('active', shellHighlight);
        if (shellHighlight) window.viewer.showShells(shellSelection); else window.viewer.hideShells();
    });
    $('btnShellsRemove').addEventListener('click', async () => {
        if (!shellSelection.size) return;
        const n = shellSelection.size;
        setStatus(`Removing ${n} piece(s)…`);
        try {
            const res = await api().remove_shells([...shellSelection]);
            if (!res.success) { setStatus(res.error, 'error', 6000); return; }
            if (!showModel(res)) return;          // its tab is not on screen any more
            setStatus(`Removed ${n} piece(s)`, 'ok', 3000);
        } catch (e) {
            setStatus(`Remove failed: ${e.message}`, 'error', 6000);
        }
    });

    /* ---------- about ---------- */
    const LIB_ROLES = {
        'trimesh': 'loading, geometry, analysis, export', 'NumPy': 'array maths', 'SciPy': 'graph / spatial queries',
        'PyMeshLab': 'non-manifold repair, hole closing, decimation', 'Manifold3D': 'manifold solid reconstruction',
        'pymeshfix (MeshFix)': 'hole filling and self-intersection repair', 'fast-simplification': 'fast quadric decimation', 'pyQuadriFlow': 'smart quad retopology (QuadriFlow)',
        'scikit-image': 'marching cubes (voxel remesh)', 'pywebview': 'desktop window', 'mcp': 'MCP server', 'ufbx': 'FBX fallback loader',
    };
    async function showAbout() {
        $('about').classList.remove('hidden');
        showLanguage();
        if (!api()) return;
        try {
            const info = await api().about_info();
            if (!info.success) return;
            $('aboutVersion').textContent = `v${info.version}`;
            $('aboutThree').textContent = info.three;
            $('aboutPython').textContent = info.python;
            $('aboutPlatform').textContent = info.platform;
            const t = $('aboutLibs');
            t.innerHTML = '';
            for (const [name, ver] of Object.entries(info.libraries)) {
                const tr = document.createElement('tr');
                tr.innerHTML = `<td>${name}</td><td class="${ver ? '' : 'missing'}">${ver || 'not installed'}</td><td>${LIB_ROLES[name] || ''}</td>`;
                t.appendChild(tr);
            }
        } catch { /* static content is still useful offline */ }
    }
    /* The window's language (About): "" is the same as Windows, named with the language
       that gives. A change is kept by the engine and used from the next start, so the
       note beside the choice says so until then. */
    let languageChoice = null;              // what the person picked, once the engine has said
    function languageNote(text, kind) {
        const note = $('languageNote');
        if (!note) return;
        note.textContent = text || '';
        note.className = 'update-state' + (text && kind ? ` ${kind}` : '');
    }
    async function showLanguage() {
        const box = $('selLanguage');
        const i18n = window.meshwrightI18n;
        if (!box || !i18n) return;
        if (i18n.ready) await i18n.ready;
        const info = i18n.choices();
        box.disabled = !info || !api() || typeof api().set_language !== 'function';
        if (!info) return;
        if (languageChoice === null) languageChoice = info.choice;
        const names = new Map(info.languages.map(l => [l.id, l.name]));
        if (names.size) {
            // The languages the engine speaks, each under its own name; the first: as Windows.
            const wanted = ['', ...names.keys()];
            const have = [...box.options].map(o => o.value);
            if (wanted.join('|') !== have.join('|')) {
                box.replaceChildren(...wanted.map(id => new Option(names.get(id) || '', id)));
            }
            for (const option of box.options) if (option.value) option.textContent = names.get(option.value);
        }
        box.options[0].textContent = window.t('language.auto_named', { name: names.get(info.system) || info.system });
        box.value = languageChoice;
        const next = languageChoice || info.system;
        languageNote(next !== i18n.language() ? window.t('language.restart_note') : '', 'warn');
    }
    if ($('selLanguage')) $('selLanguage').addEventListener('change', async e => {
        const box = e.currentTarget;
        const wanted = box.value;
        box.disabled = true;
        try {
            const res = await api().set_language(wanted);
            if (!res || !res.success) {
                box.value = languageChoice || '';
                languageNote(window.t('language.not_saved', { error: (res && res.error) || window.t('language.try_again') }), 'error');
                return;
            }
            languageChoice = res.choice;
            languageNote(res.restart ? res.message : '', 'warn');
        } catch {
            box.value = languageChoice || '';
            languageNote(window.t('language.not_saved', { error: window.t('language.try_again') }), 'error');
        } finally {
            box.disabled = false;
        }
    });
    function closeAbout() { $('about').classList.add('hidden'); }
    $('btnAbout').addEventListener('click', showAbout);
    $('btnAboutClose').addEventListener('click', closeAbout);
    $('about').addEventListener('click', e => { if (e.target === $('about')) closeAbout(); });
    // In the web browser, never in this window: the bridge opens the addresses it knows,
    // and anything it turns down goes through window.open, which the desktop window also
    // hands to the web browser (pywebview's OPEN_EXTERNAL_LINKS_IN_BROWSER).
    function openExternal(url) {
        const browser = () => window.open(url, '_blank', 'noopener');
        if (!api() || !api().open_url) { browser(); return; }
        Promise.resolve(api().open_url(url)).then(r => { if (!r || !r.success) browser(); }, browser);
    }
    document.querySelectorAll('#about a[data-url]').forEach(link => link.addEventListener('click', e => {
        e.preventDefault();
        openExternal(link.dataset.url);
    }));

    /* ---------- ComfyUI installer modal ---------- */
    async function showComfyUIInstaller() {
        if ($('about')) closeAbout();
        let detected = [];
        try {
            if (api() && api().detect_comfyui) {
                const det = await api().detect_comfyui();
                if (det && det.success) detected = det.paths || [];
            }
        } catch { /* ignore */ }

        const defaultPath = detected.length ? detected[0] : '';
        const bodyHtml = `
            <p>Install the <strong>Geekatplay-3D-MeshFix</strong> nodes into ComfyUI, to repair a model, prepare it for your printer, turn its colours into filaments, hollow it or give it a plinth inside a workflow. The nodes use this Meshwright in the background.</p>
            <div style="margin: 16px 0;">
                <label style="display:block;margin-bottom:6px;font-size:13px;font-weight:600;">ComfyUI Directory (or custom_nodes folder):</label>
                <div style="display:flex;gap:8px;margin-bottom:8px;">
                    <input id="comfyPathInput" type="text" style="flex:1;padding:8px 10px;background:rgba(255,255,255,0.06);color:inherit;border:1px solid rgba(255,255,255,0.15);border-radius:4px;font-family:monospace;font-size:12px;" value="${defaultPath.replace(/"/g, '&quot;')}" placeholder="e.g. D:\\ComfyUI">
                    <button id="btnBrowseComfy" class="btn">Browse…</button>
                </div>
                ${detected.length > 1 ? `
                    <div style="margin-top:6px;font-size:12px;color:rgba(255,255,255,0.7);">
                        Detected installs:
                        ${detected.map(p => `<button class="link btn-preset-comfy" data-p="${p.replace(/"/g, '&quot;')}" style="margin-right:8px;text-decoration:underline;">${p}</button>`).join('')}
                    </div>
                ` : ''}
            </div>
            <p class="hint">Creates <code>Geekatplay-3D-MeshFix</code> in <code>custom_nodes</code>, with six ready workflows.</p>
            <div class="comfy-watch">
                <p class="hint">Want every model ComfyUI makes to open here by itself? Watch its output folder while Meshwright is open.</p>
                <button type="button" id="btnComfyWatch" class="btn small">Watch ComfyUI's output folder…</button>
            </div>
        `;

        openModal('Install ComfyUI 3D Nodes', bodyHtml, [
            { label: 'Cancel' },
            {
                label: 'Install Nodes',
                primary: true,
                action: async () => {
                    const chosen = ($('comfyPathInput').value || '').trim();
                    if (!chosen) {
                        toast('comfy-err', { kind: 'error', title: 'Path required', body: 'Please specify your ComfyUI path.' });
                        return;
                    }
                    setStatus('Installing ComfyUI custom nodes…');
                    try {
                        const res = await api().install_comfyui_nodes(chosen);
                        if (res && res.success) {
                            setStatus('ComfyUI nodes installed successfully', 'ok', 5000);
                            toast('comfy-ok', {
                                kind: 'ok',
                                title: 'ComfyUI Nodes Installed',
                                body: `Installed to ${res.destination}. Restart ComfyUI, then open Templates and choose Geekatplay-3D-MeshFix to try a workflow.`,
                                ms: 12000
                            });
                        } else {
                            setStatus(res.error || 'Installation failed', 'error', 6000);
                            toast('comfy-fail', { kind: 'warn', title: 'Installation failed', body: res.error || 'Unknown error' });
                        }
                    } catch (e) {
                        setStatus(`Error: ${e.message}`, 'error', 6000);
                    }
                }
            }
        ]);

        const browseBtn = $('btnBrowseComfy');
        if (browseBtn) {
            browseBtn.addEventListener('click', async () => {
                try {
                    if (api() && api().select_folder_dialog) {
                        const folder = await api().select_folder_dialog();
                        if (folder) $('comfyPathInput').value = folder;
                    }
                } catch { /* ignore */ }
            });
        }
        document.querySelectorAll('.btn-preset-comfy').forEach(b => {
            b.addEventListener('click', () => {
                $('comfyPathInput').value = b.dataset.p;
            });
        });
        // From here to the watch dialog (incoming.js), with ComfyUI's output folder
        // filled in when the path above looks like ComfyUI's own.
        const watchBtn = $('btnComfyWatch');
        const incomingMod = window.meshwrightIncoming;
        if (watchBtn && !incomingMod) watchBtn.closest('.comfy-watch').remove();
        else if (watchBtn) {
            watchBtn.addEventListener('click', () => {
                const typed = (($('comfyPathInput') || {}).value || '').trim();
                closeModal();
                incomingMod.openWatch(incomingMod.logic.comfyOutput(typed));
            });
        }
    }

    $('btnComfyUI').addEventListener('click', showComfyUIInstaller);
    const btnAboutComfy = $('btnAboutComfyUI');
    if (btnAboutComfy) btnAboutComfy.addEventListener('click', showComfyUIInstaller);

    /* ---------- connecting AI assistants (MCP) ---------- */
    const escapeHtml = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    async function copyText(id, label) {
        const box = $(id);
        if (!box) return;
        // Copying the selection answers at once; the clipboard API can wait indefinitely for
        // permission in WebView2, so it is only the fallback, and only for a moment.
        box.focus(); box.select();
        let copied = false;
        try { copied = document.execCommand('copy'); } catch { copied = false; }
        if (!copied && navigator.clipboard) {
            const late = new Promise(resolve => setTimeout(() => resolve(false), 800));
            copied = await Promise.race([navigator.clipboard.writeText(box.value).then(() => true, () => false), late]);
        }
        toast('mcp-copy', copied
            ? { kind: 'ok', title: 'Copied', body: `${label} copied. Paste it into the assistant's settings.`, ms: 4000 }
            : { kind: 'warn', title: 'Select and copy', body: 'The text is selected: press Ctrl+C to copy it.' });
    }

    async function showMcpSetup() {
        if ($('about')) closeAbout();
        let info = null;
        try { info = await api().mcp_setup(); } catch (e) { info = { success: false, error: e.message }; }
        if (!info || !info.success) {
            toast('mcp-err', { kind: 'error', title: 'Could not prepare the setup', body: (info && info.error) || 'Unknown error' });
            return;
        }
        const box = 'width:100%;box-sizing:border-box;padding:8px 10px;background:rgba(255,255,255,0.06);color:inherit;border:1px solid rgba(255,255,255,0.15);border-radius:4px;font-family:monospace;font-size:12px;resize:vertical;';
        const found = info.claude_desktop || [];
        const body = `
            <p>Let an AI assistant use Meshwright: it can open a model, look at it, repair it, check it against your
            printer, paint it for colour printing and save it &mdash; with the same safety checks and undo as here.
            The assistant starts its own copy of Meshwright in the background; this window is not affected.</p>
            ${info.ready ? '' : `<p class="hint" style="color:#f0b04a;">${escapeHtml(info.problem)}</p>`}
            <h4 style="margin:14px 0 6px;">Claude Desktop</h4>
            <p class="hint">${found.length
                ? 'Claude Desktop is installed. This puts Meshwright in its settings (the old settings are kept as a backup); then restart Claude Desktop.'
                : 'Claude Desktop was not found on this PC. Install it from claude.ai/download and open it once, or use one of the other ways below.'}</p>
            ${found.length && info.ready ? '<p style="margin:8px 0 0;"><button id="btnMcpAdd" class="btn btn-primary">Add to Claude Desktop</button></p>' : ''}
            <details style="margin-top:14px;">
                <summary style="cursor:pointer;font-weight:600;">Claude Code</summary>
                <p class="hint">Run this once in a terminal:</p>
                <textarea id="mcpClaudeCode" readonly rows="3" style="${box}">${escapeHtml(info.claude_code)}</textarea>
                <p style="margin:6px 0 0;"><button id="btnCopyMcpCode" class="btn">Copy command</button></p>
            </details>
            <details style="margin-top:10px;">
                <summary style="cursor:pointer;font-weight:600;">Other AI apps (Cursor, VS Code, Windsurf, LM Studio&hellip;)</summary>
                <p class="hint">Paste this into the app's MCP settings file:</p>
                <textarea id="mcpJson" readonly rows="8" style="${box}">${escapeHtml(info.json)}</textarea>
                <p style="margin:6px 0 0;"><button id="btnCopyMcpJson" class="btn">Copy settings</button></p>
            </details>
            <p class="hint" style="margin-top:14px;">Then ask, for example: <em>&ldquo;Use Meshwright to fix D:\\models\\dragon.fbx for printing on my Bambu A1 and save a 3MF.&rdquo;</em></p>`;
        openModal('Connect an AI assistant', body, [{ label: 'Close' }]);
        $('btnCopyMcpCode').addEventListener('click', () => copyText('mcpClaudeCode', 'The Claude Code command'));
        $('btnCopyMcpJson').addEventListener('click', () => copyText('mcpJson', 'The MCP settings'));
        const add = $('btnMcpAdd');
        if (add) add.addEventListener('click', async () => {
            closeModal();
            let res;
            try { res = await api().mcp_add_to_claude_desktop(); } catch (e) { res = { success: false, error: e.message }; }
            if (res && res.success) {
                const already = !res.written.length;
                toast('mcp-ok', {
                    kind: 'ok', ms: 15000,
                    title: already ? 'Claude Desktop already has Meshwright' : 'Added to Claude Desktop',
                    body: res.next,
                });
                setStatus(already ? 'Claude Desktop already has Meshwright' : 'Meshwright added to Claude Desktop', 'ok', 6000);
            } else {
                toast('mcp-fail', { kind: 'warn', title: 'Claude Desktop was not changed', body: (res && res.error) || 'Unknown error', ms: 15000 });
            }
        });
    }

    const btnAboutMcp = $('btnAboutMcp');
    if (btnAboutMcp) btnAboutMcp.addEventListener('click', showMcpSetup);

    /* ---------- keyboard shortcuts ---------- */
    const SHORTCUTS = [
        ['Ctrl+O', 'Open a model (in a new tab, or in this one if it is still as opened)'],
        ['Ctrl+N', 'Open a model in a new tab'], ['Ctrl+V', 'Open a copied web link to a model or a ZIP'],
        ['Ctrl+W', 'Close this tab'],
        ['Ctrl+Tab / Ctrl+Shift+Tab', 'Next / previous tab'], ['Ctrl+1 – 8, Ctrl+9', 'Go to that tab, or the last one'],
        ['Middle-click a tab', 'Close that tab'], ['Drag a tab', 'Put the tabs in another order'],
        ['Ctrl+S', 'Export model'], ['Ctrl+Shift+S', 'Save the report (JSON)'],
        ['Ctrl+Z', 'Undo'], ['Ctrl+Y / Ctrl+Shift+Z', 'Redo'], ['Ctrl+R', 'Repair mesh'], ['Ctrl+U', 'Re-analyse'],
        ['Click', 'Select a piece'], ['Shift+click', 'Add or remove a piece'],
        ['Ctrl+A', 'Select all pieces'], ['Alt+drag', 'Select pieces inside a box'],
        ['Right-click', 'What can be done to this piece'], ['R', 'Rotation gizmo'],
        ['F', 'Fit view'], ['W', 'Wireframe'], ['E', 'Open-edge highlight'], ['G', 'Build plate'],
        ['1 – 7', 'Top · Front · Right · Iso · Bottom · Back · Left'], ['Esc', 'Clear highlight / close dialog'],
        ['[  ]  or  Shift+wheel', 'Colour brush smaller / larger, while painting'],
        ['Ctrl+`', 'Console'],
        ['Del', 'Remove selected pieces, or close this tab'], ['?', 'This list'],
    ];
    function showHelp() {
        openModal('Help',
            `<button type="button" class="btn" id="btnGuide">Filament and resin guide…</button>
             <p class="kn-keys">Keyboard shortcuts</p><div class="keys">${SHORTCUTS.map(([k, d]) => `<kbd>${k}</kbd><span>${d}</span>`).join('')}</div>`,
            [{ label: 'Close', primary: true }]);
        $('btnGuide').addEventListener('click', () => { closeModal(); window.meshwrightKnowledge.open({ from: $('btnHelp') }); });
    }
    $('btnHelp').addEventListener('click', showHelp);
    const VIEWS = ['top', 'front', 'right', 'iso', 'bottom', 'back', 'left'];
    window.addEventListener('keydown', e => {
        // The tab keys first (Ctrl+Tab, Ctrl+1…9, Ctrl+W, Ctrl+N): they work from
        // anywhere, a number box included, but not while a dialog is up (tabs.js).
        const tabsMod = window.meshwrightTabs;
        if (tabsMod && tabsMod.shortcut(e)) return;
        const tag = (e.target.tagName || '').toLowerCase();
        // Any box that takes typing keeps its keys: Backspace in a number box deletes a
        // digit rather than offering to close the model, and "1" is a digit, not Top.
        if (tag === 'input' && !['checkbox', 'radio', 'range', 'button'].includes(e.target.type)) return;
        if (tag === 'select' || tag === 'textarea') return;
        const ctrl = e.ctrlKey || e.metaKey;
        const k = e.key.toLowerCase();
        const fire = id => { const b = $(id); if (b && !b.disabled && !b.classList.contains('hidden')) b.click(); };
        // While a tab is coming back, or waits for its model to be free, nothing may
        // act on a model: the one on screen is not the one the engine has yet.
        if (tabsMod && tabsMod.busy && (ctrl ? k !== '`' && k !== 'o' : ['delete', 'backspace', 'r'].includes(k))) {
            e.preventDefault();
            return;
        }
        if (ctrl && !e.shiftKey && k === 'z') { e.preventDefault(); fire('btnUndo'); }
        else if (ctrl && (k === 'y' || (e.shiftKey && k === 'z'))) { e.preventDefault(); fire('btnRedo'); }
        else if (ctrl && k === 'o') { e.preventDefault(); if (!window.meshwrightDetached) fire('btnOpen'); }   // a model's own window opens nothing
        else if (ctrl && e.shiftKey && k === 's') { e.preventDefault(); fire('btnReport'); }
        else if (ctrl && k === 's') { e.preventDefault(); fire('btnExport'); }
        else if (ctrl && k === 'r') { e.preventDefault(); fire('btnRepair'); }
        else if (ctrl && k === 'u') { e.preventDefault(); fire('btnReanalyse'); }
        else if (ctrl && k === 'a') { if (!$('cardShells').classList.contains('hidden')) { e.preventDefault(); fire('btnShellsAll'); } }
        else if (ctrl && k === '`') { e.preventDefault(); fire('btnConsole'); }
        // With tabs, Ctrl+N reaches here only while a dialog is up, which keeps it.
        else if (ctrl && k === 'n') { e.preventDefault(); if (!tabsMod) requestReset(false); }
        else if (ctrl) { return; }
        else if (k === 'delete' || k === 'backspace') {
            e.preventDefault();
            // Delete removes the ticked pieces when there are any; otherwise it
            // closes the whole model, always after a confirmation.
            if (!$('cardShells').classList.contains('hidden') && !$('btnShellsRemove').disabled) fire('btnShellsRemove');
            else requestReset(true);
        }
        else if (k === 'escape') {
            if (!$('about').classList.contains('hidden')) closeAbout();
            else if (!$('modal').classList.contains('hidden')) closeModal();
            else fire('btnClearHl');
        }
        else if (k === '?') { showHelp(); }
        else if (k === 'f') { fire('btnFit'); }
        else if (k === 'w') { fire('btnWire'); }
        else if (k === 'e') { fire('btnIssues'); }
        else if (k === 'g') { fire('btnGrid'); }
        else if (k === 'r') { fire('btnGizmo'); }
        else if (/^[1-7]$/.test(k)) { window.viewer.setView(VIEWS[+k - 1]); }
    });

    /* ---------- resizable panel ---------- */
    const workspace = document.querySelector('.workspace');
    const MIN_W = 280, MAX_W = 640;
    let panelW = MIN_W + 60;
    try { const s = parseInt(localStorage.getItem('mw.panelW')); if (s >= MIN_W && s <= MAX_W) panelW = s; } catch { /* ignore */ }
    // Only the panel's width: the columns themselves are in style.css, where the
    // resource monitor (resources.js) has the first one.
    const applyPanel = () => { workspace.style.setProperty('--panel-w', `${panelW}px`); };
    applyPanel();
    $('splitter').addEventListener('pointerdown', e => {
        e.preventDefault();
        const startX = e.clientX, startW = panelW;
        document.body.classList.add('resizing');
        const move = ev => { panelW = Math.min(MAX_W, Math.max(MIN_W, startW + (startX - ev.clientX))); applyPanel(); };
        const up = () => {
            document.body.classList.remove('resizing');
            window.removeEventListener('pointermove', move);
            window.removeEventListener('pointerup', up);
            try { localStorage.setItem('mw.panelW', String(panelW)); } catch { /* ignore */ }
        };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', up);
    });
    $('splitter').addEventListener('dblclick', () => { panelW = MIN_W + 60; applyPanel(); });

    /* Rotate cached issue locations the same way the backend rotated the mesh. */
    function rotateLocations(R, c) {
        if (!current) return;
        const rot = p => [
            R[0][0] * (p[0] - c[0]) + R[0][1] * (p[1] - c[1]) + R[0][2] * (p[2] - c[2]) + c[0],
            R[1][0] * (p[0] - c[0]) + R[1][1] * (p[1] - c[1]) + R[1][2] * (p[2] - c[2]) + c[1],
            R[2][0] * (p[0] - c[0]) + R[2][1] * (p[1] - c[1]) + R[2][2] * (p[2] - c[2]) + c[2],
        ];
        for (const it of current.issues) {
            if (!it.location) continue;
            it.location.points = it.location.points.map(rot);
            it.location.center = rot(it.location.center);
        }
    }

    /* ---------- orientation ----------
       The viewport rotates instantly; the backend bakes the same rotation into
       the mesh afterwards, so no geometry is shipped back and forth. */
    let rotateSync = Promise.resolve();

    /* A turn the engine has made (`res` from apply_rotation, or orient_for_print), with
       the viewport group already turned by `matrix`: bake it in and bring the panels up
       to date. */
    function afterTurn(res, matrix) {
        if (!res.unchanged) {
            window.viewer.bakeGroupRotation(res.bounds);
            rotateLocations(matrix, res.centre);
        }
        if (res.stats && current) { current.stats = res.stats; renderStats(res.stats); }
        updateStateUI(res);
        // Turning swaps which side is which; the Fix scale card shows the sides.
        if (window.meshwrightScale) window.meshwrightScale.refresh(res);
        // ...and which way is up, so the cut sheet is measured again...
        if (window.meshwrightCut) window.meshwrightCut.refresh(res);
        // ...and the cuts drawn on it were for how it stood before...
        if (window.meshwrightDrawCuts) window.meshwrightDrawCuts.refresh(res, { turned: true });
        // ...and what would need supports.
        if (window.meshwrightStand) window.meshwrightStand.refresh(res);
        // ...and a turned model is no longer the plinth step it may have been.
        if (window.meshwrightPlinth) window.meshwrightPlinth.refresh(res);
        // ...and whether it is hollow is looked up again.
        if (window.meshwrightHollow) window.meshwrightHollow.refresh(res);
        if (window.meshwrightMaterials) window.meshwrightMaterials.refresh(res);
        if (window.meshwrightFur) window.meshwrightFur.refresh(res);
        document.querySelectorAll('#issueList li').forEach(x => x.classList.remove('active'));
    }

    /* Stand for printing (stand.js): the engine turned the model by `matrix`; the view
       turns the same way, about the same centre, as the rotate buttons turn it. */
    function standTurned(res, matrix) {
        if (!res || !res.success) return false;
        if (!res.unchanged && !window.viewer.turnModel(matrix)) {
            // The turn is made but cannot be shown as a turn: draw the model afresh.
            updateStateUI(res);
            applyDetail(detailSlider ? +detailSlider.value : 100);
            if (window.meshwrightStand) window.meshwrightStand.refresh(res);
            // The fur draft was for the model as it stood (and Apply checks the step it was made on).
            if (window.meshwrightFur) window.meshwrightFur.refresh(res);
            return true;
        }
        afterTurn(res, matrix);
        // A tall model laid down (or the other way) can leave the view: frame it again,
        // from where the camera already looks.
        if (!res.unchanged) window.viewer.fit(true);
        return true;
    }

    window.viewer.onRotate = (matrix) => {
        rotateSync = rotateSync.then(async () => {
            try {
                const res = await api().apply_rotation(matrix);
                if (res && res.success) {
                    afterTurn(res, matrix);
                } else if (res) {
                    setStatus(res.error, 'error', 5000);
                }
            } catch (e) {
                setStatus(`Rotate failed: ${e.message}`, 'error', 5000);
            }
        });
    };
    document.querySelectorAll('.rot').forEach(b =>
        b.addEventListener('click', () => window.viewer.rotateModel(b.dataset.axis, 90)));
    $('btnGizmo').addEventListener('click', e =>
        e.currentTarget.classList.toggle('active', window.viewer.attachGizmo(!window.viewer.gizmoOn)));

    /* ---------- analysis panel ---------- */
    let reportShown = null;                // the repair report on screen, for its tab to come back to
    function renderAnalysis(a) {
        current = a;
        const s = a.stats;
        $('fileName').textContent = s.filename || '';
        $('fileName').title = s.filename || '';      // the whole name, when the bar is too narrow for it

        // score ring
        const ring = $('scoreRing');
        const color = a.score >= 80 ? 'var(--good)' : a.score >= 50 ? 'var(--warn)' : 'var(--bad)';
        ring.style.setProperty('--pct', a.score);
        ring.style.setProperty('--ring-color', color);
        $('scoreValue').textContent = a.score;
        $('verdict').textContent = a.verdict;
        const crit = a.issues.filter(i => i.severity === 'critical').length;
        const warn = a.issues.filter(i => i.severity === 'warning').length;
        $('verdictSub').textContent = a.issues.length === 0
            ? 'Closed, consistently oriented solid. Ready to slice.'
            : `${crit} critical · ${warn} ${warn === 1 ? 'warning' : 'warnings'} · `
              + `${a.issues.length - crit - warn} ${a.issues.length - crit - warn === 1 ? 'note' : 'notes'}`;

        // issues
        const list = $('issueList');
        list.innerHTML = '';
        $('issueCount').textContent = a.issues.length || '';
        $('issueCount').classList.toggle('count-bad', crit > 0);
        $('issueCount').classList.toggle('count-warn', crit === 0 && warn > 0);
        // Markers left from the last analysis point at problems that may be gone.
        if (window.viewer.clearHighlight) window.viewer.clearHighlight();
        // Problems must never land in a card somebody shut on an earlier model.
        if (a.issues.length && window.meshwrightPanel) window.meshwrightPanel.reveal(list);
        if (a.issues.length === 0) {
            list.innerHTML = '<li class="ok"><div><div class="t">No problems found</div><div class="d">Mesh is watertight, manifold and correctly oriented.</div></div></li>';
        }
        for (const it of a.issues) {
            const li = document.createElement('li');
            li.className = it.severity;
            const loc = it.location;
            const where = loc ? `<div class="loc">${loc.total === 1 ? '1 spot' : fmt(loc.total) + ' spots'} · region ≈ ${loc.extent} mm</div>` : '';
            li.innerHTML = `<div><div class="t">${it.title}</div><div class="d">${it.detail}</div>${where}</div>`;
            if (loc) {
                li.classList.add('locatable');
                li.addEventListener('click', () => {
                    const on = li.classList.contains('active');
                    list.querySelectorAll('li').forEach(x => x.classList.remove('active'));
                    if (on) { window.viewer.clearHighlight(); return; }
                    li.classList.add('active');
                    window.viewer.highlight(loc);
                    logLine(`Located ${it.title}: ${loc.total} spot(s) around (${loc.center.join(', ')}) mm`);
                });
            }
            if (it.id === 'slivers') {
                // The fix, beside the finding that asks for it.
                const fix = document.createElement('button');
                fix.type = 'button';
                fix.className = "btn issue-fix";
                fix.textContent = 'Fix slivers';
                fix.addEventListener('click', e => { e.stopPropagation(); $('btnSlivers').click(); });
                li.firstElementChild.appendChild(fix);
            }
            list.appendChild(li);
        }
        $('btnSlivers').classList.toggle('hidden', !a.issues.some(i => i.id === 'slivers'));
        $('btnReport').disabled = false;
        if ($('btnCheckup')) $('btnCheckup').disabled = false;
        $('btnReanalyse').disabled = false;
        $('btnRevert').disabled = false;

        renderStats(s);
    }

    function renderStats(s) {
        $('sFaces').textContent = fmt(s.face_count);
        $('sVerts').textContent = fmt(s.vertex_count);
        $('sEdges').textContent = fmt(s.edge_count);
        $('sBodies').textContent = fmt(s.body_count);
        $('sDims').textContent = s.dimensions_mm ? `${s.dimensions_mm[0]} × ${s.dimensions_mm[1]} × ${s.dimensions_mm[2]} mm` : '–';
        $('sVolume').textContent = s.is_watertight ? `${s.volume_cm3} cm³` : 'n/a (open)';
        $('sArea').textContent = `${s.surface_area_cm2} cm²`;
        flag('sWater', s.is_watertight, yesno(s.is_watertight));
        flag('sWinding', s.is_winding_consistent, s.is_winding_consistent ? 'Consistent' : 'Mixed');
        flag('sBoundary', s.boundary_edges === 0, fmt(s.boundary_edges));
        flag('sNonMan', s.nonmanifold_edges === 0, fmt(s.nonmanifold_edges));
        $('sGenus').textContent = s.genus == null ? '–' : s.genus;
    }

    function flag(id, good, text) {
        const el = $(id);
        el.textContent = text;
        el.className = good ? 'good' : 'bad';
    }

    function renderReport(report) {
        reportShown = report || null;
        const fixList = $('fixList');
        fixList.innerHTML = '';
        if (!report.fixes || report.fixes.length === 0) {
            fixList.innerHTML = '<li class="none">Nothing needed changing.</li>';
        }
        for (const f of report.fixes || []) {
            const li = document.createElement('li');
            li.innerHTML = `<strong>${f.stage}</strong> — ${f.description}`;
            fixList.appendChild(li);
        }
        if (report.passes > 1) {
            const li = document.createElement('li');
            li.className = 'none';
            li.textContent = `Repair ran ${report.passes} passes until the mesh stopped changing.`;
            fixList.appendChild(li);
        }
        if (report.after && report.after.issues.length) {
            const li = document.createElement('li');
            li.className = 'warn';
            li.textContent = `${report.after.issues.length} issue(s) remain — see Diagnostics (verified on the repaired mesh).`;
            fixList.appendChild(li);
        }
        const table = $('changeTable');
        table.innerHTML = '';
        const show = (v) => (typeof v === 'boolean' ? yesno(v) : fmt(v));
        for (const c of report.changes || []) {
            const tr = document.createElement('tr');
            tr.innerHTML = `<td>${c.label}</td><td>${show(c.before)} →</td><td class="${c.improved ? 'good' : 'neutral'}">${show(c.after)}</td>`;
            table.appendChild(tr);
        }
        if (!report.changes || report.changes.length === 0) {
            table.innerHTML = '<tr><td class="muted">No measurable change.</td></tr>';
        }
        $('report').classList.remove('hidden');
    }

    /* ---------- loading ----------
       Where a model goes (§7): `target` "new" (Open, Ctrl+O, a dropped file) gives it a
       new tab, or the tab on screen if that is still exactly as opened; "new_tab" (New,
       Ctrl+N, the strip's "+") always gives it a tab of its own. A file already open is
       switched to rather than opened twice. A tab appears in the strip as soon as the
       open starts, and goes again if the file cannot be opened. Opens happen one after
       another, so two never mix their progress. */
    let openTurn = Promise.resolve();
    // Opens started and not yet finished (waiting their turn included): models sent to
    // the window (incoming.js) wait while this is above nought.
    let opensUnderWay = 0;

    /* The model to open out of a ZIP: the one there is, or the one chosen from several
       (link.js asks). `found`: an answer already in hand (a ZIP just downloaded), so it
       is not unpacked twice. Resolves to a path, or null when there is nothing to open
       (the person backed out, or the ZIP could not be read, and that has been said). */
    async function modelFromZip(path, found, wanted) {
        const linkMod = window.meshwrightLink;
        const name = linkMod ? linkMod.logic.baseName(path) : path.split(/[\\/]/).pop();
        if (!found) {
            setStatus(`Looking inside ${name}…`);
            setLoadingUI(true, `Looking inside ${name}…`);
            try {
                found = await api().unpack_zip(path);
            } catch (e) {
                found = { success: false, error: `${name} could not be read (${e.message}). Try opening it again.` };
            } finally {
                setLoadingUI(false);
            }
        }
        if (!found || !found.success) {
            // The engine words its errors for the person: shown as they are.
            const error = (found && found.error) || `${name} could not be read. Try opening it again.`;
            setStatus(error, 'error', 8000);
            toast('zip', { kind: 'error', title: `Could not open ${name}`, body: error, ms: 12000 });
            return null;
        }
        const models = found.models || [];
        if (!models.length) {
            const error = `${name} holds no model Meshwright can open. Unzip it in Windows to see what is in it.`;
            setStatus(error, 'error', 8000);
            toast('zip', { kind: 'error', title: `Nothing to open in ${name}`, body: error, ms: 12000 });
            return null;
        }
        if (models.length === 1) {
            if (found.skipped && linkMod) logLine(`${name}: ${linkMod.logic.skippedLine(found.skipped)}`, 'info');
            return models[0].path;
        }
        // From History: the model chosen in it last time, without asking again.
        if (wanted) {
            const want = String(wanted).toLowerCase();
            const hit = models.find(m => String(m.name || '').toLowerCase() === want);
            if (hit) {
                const said = `${name}: opening ${hit.name}, the model chosen in it last time. `
                    + 'To open another, open the ZIP from its folder.';
                logLine(said, 'info');
                setStatus(said, 'ok', 8000);
                return hit.path;
            }
            logLine(`${name} no longer holds ${wanted}: choose which model to open.`, 'info');
        }
        if (!linkMod) {
            setStatus(`${name} holds ${models.length} models. Unzip it in Windows and open the one you want.`, 'error', 8000);
            return null;
        }
        setStatus('');
        const chosen = await linkMod.chooseFromZip(found, name);
        if (!chosen) { setStatus('Cancelled', 'ok', 2000); return null; }
        return chosen;
    }

    /* `opts.unpacked`: `path` names a ZIP already unpacked (a download), and this is
       unpack_zip's answer for it. `opts.unit`: what the file is made in, where that is known.
       Resolves to {opened, error}; undefined when it was cancelled or could not start. */
    /* A tab nothing was done to gives its place to the next file. One with cuts drawn on it that
       are not made yet (draw_cuts.js) keeps it, and the file opens beside it. */
    function keepingCuts(target) {
        const cuts = window.meshwrightDrawCuts, tabsMod = window.meshwrightTabs;
        const open = tabsMod && tabsMod.info ? tabsMod.info() : null;
        return target === 'new' && open && cuts && cuts.unmade && cuts.unmade(tabsMod.active, open.state_id) ? 'new_tab' : target;
    }

    async function loadFile(path, target = 'new', opts = {}) {
        if (!api()) { setStatus('Desktop bridge not available', 'error', 4000); return; }
        // A link dropped from a web browser can come with an Internet shortcut too
        // (through the engine's drop handler); the link dialog is already dealing with it.
        if (/\.url$/i.test(path) && window.meshwrightLink && window.meshwrightLink.dialogUp()) return;
        let name = path.split(/[\\/]/).pop();
        const tabsMod = window.meshwrightTabs;
        // Not while a model pack or a batch has the view (a dropped file included).
        if (tabsMod && tabsMod.explainLock()) return;
        target = keepingCuts(target);
        const before = openTurn;
        let finished = () => {};
        openTurn = new Promise(resolve => { finished = resolve; });
        let placeholder = null;
        opensUnderWay += 1;
        try {
            await before;
            // Said at once: looking inside a large file takes a while, and a drop that
            // shows nothing looks like a drop that did not work.
            const opening = () => {
                setStatus(`Opening ${name}…`);
                setLoadingUI(true, `Opening ${name}…`);
                if (tabsMod) { tabsMod.endOpen(placeholder); placeholder = tabsMod.beginOpen(`Opening ${name}…`); }
            };
            opening();
            // A ZIP is opened as the model inside it, whichever way it arrived.
            const unpacked = opts && opts.unpacked;
            if (unpacked || /\.zip$/i.test(path.trim())) {
                const inside = await modelFromZip(path, unpacked || null, opts && opts.model);
                if (!inside) return;
                path = inside;
                name = path.split(/[\\/]/).pop();
                opening();
            }
            // A file holding more than one object is asked about before anything is
            // welded together; a Blender scene arrives with its studio floor otherwise.
            let keep = null;
            if (window.meshwrightParts) {
                const chosen = await window.meshwrightParts.choose(path);
                if (chosen === false) { setStatus('Cancelled', 'ok', 2000); return; }
                keep = chosen;
            }

            setStatus(`Loading ${name}…`);
            setLoadingUI(true, `Loading ${name}…`);
            isModelLoading = true;
            const t0 = performance.now();
            onProgress({
                state: 'start',
                operation: 'load',
                label: `Loading ${name}`,
                eta: 4.0,
                eta_text: 'reading model…'
            });
            const res = await api().load_model_file(path, keep, target);
            if (tabsMod) tabsMod.endOpen(placeholder);
            placeholder = null;
            if (!res.success) {
                isModelLoading = false;
                onProgress({ state: 'error', operation: 'load', label: `Failed loading ${name}`, error: res.error });
                setStatus(res.error, 'error', 6000);
                return { opened: false, error: res.error };
            }
            if (res.focused_existing) {
                // Already open: its tab comes to the front as it was left, nothing reloads.
                isModelLoading = false;
                if (tabsMod) await tabsMod.adopt(res); else showModel(res);
                onProgress({ state: 'done', operation: 'load', label: `${name} was already open`,
                             elapsed: ((performance.now() - t0) / 1000).toFixed(2) });
                setStatus(`${name} is already open — showing its tab`, 'ok', 4000);
                return { opened: true, error: '' };
            }
            onProgress({
                state: 'progress',
                operation: 'load',
                label: `Rendering ${name}…`,
                percent: 92,
                body: 'Preparing 3D geometry…'
            });
            await new Promise(r => requestAnimationFrame(r));
            // A new model on screen: what was being looked at is kept with its own tab first.
            wantedFaces = 0;                   // a target chosen for the last model is not one for this
            $('reduceResult').textContent = '';
            $('report').classList.add('hidden');
            if (tabsMod) await tabsMod.adopt(res, () => { showModel(res); }, { unit: opts && opts.unit });
            else showModel(res);
            isModelLoading = false;
            const elapsed = ((performance.now() - t0) / 1000).toFixed(2);
            onProgress({
                state: 'done',
                operation: 'load',
                label: `Loaded ${name}`,
                elapsed: elapsed
            });
            setStatus(`Analysed ${name}`, 'ok', 2500);
            // A picture of it for the Open dialog's history, once the view has settled.
            if (window.meshwrightBrowser) window.meshwrightBrowser.pictureOfOpened(path);
            return { opened: true, error: '' };
        } catch (e) {
            isModelLoading = false;
            onProgress({ state: 'error', operation: 'load', label: `Failed loading ${name}`, error: e.message });
            setStatus(`Failed: ${e.message}`, 'error', 6000);
            return { opened: false, error: e.message };
        } finally {
            if (tabsMod && placeholder) tabsMod.endOpen(placeholder);
            isModelLoading = false;
            setLoadingUI(false);
            opensUnderWay -= 1;
            finished();
        }
    }

    /* Open: Meshwright's own browser, which can show what a file holds before it is
       opened; it offers the Windows dialog as a way out. If it is somehow not there,
       fall straight back to Windows rather than leaving the button dead. */
    function chooseAndOpen(target) {
        if (!api()) return;
        const open = (path, opts) => loadFile(path, target, opts && opts.model ? { model: opts.model } : {});
        if (window.meshwrightBrowser) window.meshwrightBrowser.open(open);
        else Promise.resolve(api().select_file_dialog()).then(path => { if (path) open(path); });
    }
    $('btnOpen').addEventListener('click', () => {
        const tabsMod = window.meshwrightTabs;
        if (tabsMod && tabsMod.explainLock()) return;     // a model pack or a batch has the view
        chooseAndOpen('new');
    });

    /* ---------- close the model / start over ---------- */
    let hasModel = false;

    /* Back to "no model". `opts.waiting`: a tab is on screen whose model is still busy
       (tabs.js); its panels empty out, and the view shows why instead of the welcome. */
    function clearWorkspaceUI(opts) {
        const waitingForTab = !!(opts && opts.waiting);
        current = null;
        hasModel = false;
        reportShown = null;
        if (!waitingForTab) {
            isModelLoading = false;
            setLoadingUI(false);
            hideGlobalProgress(true);
            if (walker()) walker().reset();
        }
        if (window.meshwrightScale) window.meshwrightScale.refresh(null);

        if (window.viewer) window.viewer.reset();
        if (window.meshwrightCut) window.meshwrightCut.refresh(null);
        if (window.meshwrightDrawCuts) window.meshwrightDrawCuts.refresh(null);
        if (window.meshwrightStand) window.meshwrightStand.refresh(null);
        if (window.meshwrightPlinth) window.meshwrightPlinth.refresh(null);
        if (window.meshwrightHollow) window.meshwrightHollow.refresh(null);
        if (window.meshwrightMaterials) window.meshwrightMaterials.refresh(null);
        if (window.meshwrightFur) window.meshwrightFur.refresh(null);
        if (window.meshwrightTexture) window.meshwrightTexture.resetTextureState();

        $('emptyState').classList.toggle('hidden', waitingForTab);
        $('report').classList.add('hidden');
        if (window.meshwrightWeld) window.meshwrightWeld.reset();
        $('cardShells').classList.add('hidden');
        $('shellList').innerHTML = '';
        $('shellCount').textContent = '';
        renderExportParts();
        $('fileName').textContent = '';
        $('fileName').title = '';
        $('stateBadge').textContent = '';
        $('reduceResult').textContent = '';
        if (window.meshwrightPrinter) window.meshwrightPrinter.clear();
        if (window.meshwrightRing) window.meshwrightRing.clear();
        if (window.meshwrightColour) window.meshwrightColour.clear();
        $('issueCount').textContent = '';
        $('issueList').innerHTML = '<li class="muted">—</li>';
        $('btnSlivers').classList.add('hidden');

        const ring = $('scoreRing');
        ring.style.setProperty('--pct', 0);
        ring.style.setProperty('--ring-color', 'var(--line)');
        $('scoreValue').textContent = '–';
        $('verdict').textContent = waitingForTab ? 'Still being worked on' : 'No model loaded';
        $('verdictSub').textContent = waitingForTab
            ? 'This model appears here as soon as the work on it has finished.'
            : 'Open a file to run diagnostics. Drag to orbit, scroll to zoom, right-drag to pan.';
        for (const id of ['sFaces', 'sVerts', 'sEdges', 'sBodies', 'sDims', 'sVolume',
                          'sArea', 'sWater', 'sWinding', 'sBoundary', 'sNonMan', 'sGenus']) {
            if ($(id)) $(id).textContent = '–';
        }

        for (const id of ['btnRepair', 'btnReduce', 'btnExport', 'sliderReduce', 'targetInput',
                          'btnUndo', 'btnRedo', 'btnRevert', 'btnReanalyse', 'btnReport', 'btnCheckup',
                          'btnShellsRemove', 'btnShellsWeld', 'viewDetail', 'btnPrintCheck', 'btnRingMeasure', 'btnRingFix', 'btnPack']) {
            if ($(id)) $(id).disabled = true;
        }
        if (detailSeg) detailSeg.classList.remove('reduced');
        if (detailValue) detailValue.textContent = '100%';
        if (detailSlider) detailSlider.value = 100;
        document.querySelectorAll('.rot').forEach(b => b.disabled = true);
        if (!waitingForTab) status.classList.add('hidden');
    }

    async function resetWorkspace() {
        if (api()) {
            try {
                const res = await api().close_model();
                if (res && res.success === false) {
                    setStatus(res.error || 'Could not close the model', 'error', 5000);
                    return;
                }
            } catch (e) {
                setStatus(`Could not close the model: ${e.message}`, 'error', 5000);
                return;
            }
        }
        clearWorkspaceUI();
        setStatus('Workspace cleared — open a model to start', 'ok', 3000);
    }

    /* Close the tab on screen. tabs.js asks first when the model has been changed
       (an unmodified one costs nothing to reopen); `force` asks either way (Delete,
       which is easy to press by accident). */
    function requestReset(force) {
        const tabsMod = window.meshwrightTabs;
        if (tabsMod) {
            if (tabsMod.count()) tabsMod.close(tabsMod.active, force);
            else if (!hasModel) clearWorkspaceUI();
            return;
        }
        if (!hasModel) { clearWorkspaceUI(); return; }
        const modified = current && $('stateBadge').textContent !== 'state #1';
        if (!force && !modified) { resetWorkspace(); return; }
        const name = $('fileName').textContent || 'the current model';
        openModal('Close the model?',
            `<p><strong>${escapeHtml(name)}</strong> will be removed from the workspace.</p>
             <p>${modified ? 'Unsaved changes and the whole undo history are discarded.'
                           : 'Nothing has been changed, so nothing is lost.'}
             Export first if you want to keep the result.</p>`,
            [{ label: 'Keep working' }, { label: 'Close model', primary: true, action: resetWorkspace }]);
    }

    // New: an empty tab with the Open dialog. Cancelling the dialog leaves no tab
    // behind: the tab only appears once a file has been chosen.
    $('btnNew').addEventListener('click', () => {
        const tabsMod = window.meshwrightTabs;
        if (tabsMod) tabsMod.openNew(); else requestReset(false);
    });

    /* The demo model is built in memory by Python — nothing is downloaded and
       no file is written. It exists so a fresh install can be tried at once. */
    $('btnDemo').addEventListener('click', async () => {
        if (!api()) { setStatus('Desktop bridge not available', 'error', 4000); return; }
        const tabsMod = window.meshwrightTabs;
        setStatus('Building the demo model…');
        setLoadingUI(true, 'Building demo model…');
        isModelLoading = true;
        const t0 = performance.now();
        onProgress({
            state: 'start',
            operation: 'load',
            label: 'Building demo model',
            eta: 1.0,
            eta_text: 'a moment…'
        });
        try {
            const res = await api().load_demo_model(keepingCuts('new'));
            if (!res.success) {
                isModelLoading = false;
                onProgress({ state: 'error', operation: 'load', label: 'Failed loading demo model', error: res.error });
                setStatus(res.error, 'error', 6000);
                return;
            }
            onProgress({
                state: 'progress',
                operation: 'load',
                label: 'Rendering demo model…',
                percent: 92,
                body: 'Preparing 3D geometry…'
            });
            await new Promise(r => requestAnimationFrame(r));
            wantedFaces = 0;
            $('reduceResult').textContent = '';
            $('report').classList.add('hidden');
            if (tabsMod) await tabsMod.adopt(res, () => { showModel(res); }, { unit: 'mm' });   // it is built in millimetres
            else showModel(res);
            isModelLoading = false;
            const elapsed = ((performance.now() - t0) / 1000).toFixed(2);
            onProgress({
                state: 'done',
                operation: 'load',
                label: 'Loaded demo model',
                elapsed: elapsed
            });
            setStatus('Demo model loaded — press Repair to see it fixed', 'ok', 5000);
            toast('demo', { kind: 'info', title: 'Built-in demo model',
                body: 'A sphere with a hole, a patch of flipped faces and a loose second piece. ' +
                      'This is a test object, not a printable part.', ms: 9000 });
        } catch (e) {
            isModelLoading = false;
            onProgress({ state: 'error', operation: 'load', label: 'Failed loading demo model', error: e.message });
            setStatus(`Failed: ${e.message}`, 'error', 6000);
        } finally {
            isModelLoading = false;
            setLoadingUI(false);
        }
    });

    const overlay = $('dropOverlay');
    // A link dragged from a web browser brings no file, only its address (link.js).
    const draggingLink = e => {
        const types = [...((e.dataTransfer && e.dataTransfer.types) || [])];
        return !types.includes('Files') && (types.includes('text/uri-list') || types.includes('text/plain'));
    };
    // The whole window takes a drop, not only the 3D view: a file let go over the panel
    // opens too, and the page is never replaced by the file. Entering and leaving each
    // element inside fire their own events, so a count says when the drag has left.
    // A drag that starts inside the page (a picture, a link, selected text) is not a
    // file arriving: no overlay, and link.js leaves it alone (body.inner-drag).
    let dragDepth = 0;
    const innerDrag = () => document.body.classList.contains('inner-drag');
    const hasFiles = e => [...((e.dataTransfer && e.dataTransfer.types) || [])].includes('Files');
    const textBox = el => !!el && (el.isContentEditable || el.tagName === 'TEXTAREA'
        || (el.tagName === 'INPUT' && !['checkbox', 'radio', 'range', 'button', 'submit', 'file'].includes(el.type)));
    const dropDone = () => { dragDepth = 0; overlay.classList.add('hidden'); };
    document.addEventListener('dragstart', () => document.body.classList.add('inner-drag'));
    document.addEventListener('dragend', () => { document.body.classList.remove('inner-drag'); dropDone(); });
    document.addEventListener('dragenter', e => {
        if (innerDrag()) return;
        e.preventDefault();
        dragDepth += 1;
        overlay.firstElementChild.textContent = draggingLink(e) ? window.t('chrome.drop_link') : window.t('chrome.drop_release');
        overlay.classList.remove('hidden');
    });
    document.addEventListener('dragover', e => {
        if (innerDrag()) return;
        e.preventDefault();
        overlay.classList.remove('hidden');
    });
    document.addEventListener('dragleave', () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) dropDone(); });
    document.addEventListener('drop', e => {
        // Text let go over a text box goes into it, as anywhere else; a file never
        // replaces the page.
        if (!(textBox(e.target) && !hasFiles(e))) e.preventDefault();
        dropDone();
    });
    window.addEventListener('blur', dropDone);
    // The actual file paths arrive via the Python-side drop handler (app.py), which
    // picks out the models among them and opens each.
    /* What a tab keeps of how its model was being looked at (tabs.js), and puts back. */
    const VIEW_MODES = '.viewport-tools button[data-mode]';
    const viewState = {
        get: () => ({
            shells: [...shellSelection],
            highlight: shellHighlight,
            wantedFaces,
            reduceMode,
            reduceLine: reduceLineState != null ? { state: reduceLineState, html: $('reduceResult').innerHTML } : null,
            report: !$('report').classList.contains('hidden') ? reportShown : null,
            wire: !!(window.viewer && window.viewer.showWire),
        }),
        set: (s, res) => {
            if (!s) return;
            // Only a model in several pieces has a piece list (and a live syncShells).
            const many = !$('cardShells').classList.contains('hidden');
            if (!s.highlight) dropShellHighlight();
            else if (many) {
                shellHighlight = true;
                $('btnShellsHighlight').classList.add('active');
            }
            if (many) {
                shellSelection = new Set((s.shells || []).filter(i => shellList.some(sh => sh.index === i)));
                syncShells();
            }
            const mode = document.querySelector(`#reduceMode button[data-reduce="${s.reduceMode}"]`);
            if (mode && s.reduceMode !== reduceMode) mode.click();
            wantedFaces = Number(s.wantedFaces) || 0;
            updateTarget();
            if (s.reduceLine && res && s.reduceLine.state === res.state_id) {
                $('reduceResult').innerHTML = s.reduceLine.html;
                reduceLineState = s.reduceLine.state;
            }
            if (s.report) renderReport(s.report); else $('report').classList.add('hidden');
            if (window.viewer && !!s.wire !== !!window.viewer.showWire) $('btnWire').click();
        },
        // A shading mode, as the toolbar would choose it but without taking the piece
        // colours or the paint off: that was the tab's own choice, kept with it.
        mode: m => {
            const button = document.querySelector(`${VIEW_MODES}[data-mode="${m}"]`);
            if (!button || button.disabled || !window.viewer) return;
            document.querySelectorAll(VIEW_MODES).forEach(x => x.classList.toggle('active', x === button));
            window.viewer.setMode(m);
        },
    };

    window.meshwright = {
        load: loadFile, log: logLine, offerRecovery, tabsRestored, progress: onProgress, toast, dismissToast, showModel,
        setStatus,
        // A web address in the system browser (only ones app.py's open_url allows).
        openExternal,
        // The engine says a tab opened, closed, was put away on disk or came back.
        tabEvent: ev => { if (window.meshwrightTabs) window.meshwrightTabs.onEvent(ev); },
        // For the tab strip: no model on screen (or one still busy, with {waiting: true}).
        clearWorkspace: opts => clearWorkspaceUI(opts),
        viewState,
        showReport: report => renderReport(report),
        closeModal,
        // The app's one small dialog: a title, some HTML and a row of buttons
        // ({label, primary, action}). Batch fix asks "Stop the batch?" through it.
        openModal,
        // For results that change only the state, not the geometry (a filament's colour).
        updateState: updateStateUI,
        // The "check this before printing" toast for a saved copy (Open in slicer).
        exportWarnings: result => { if (result) showExportWarnings(result); },
        platesNote: note => { dismissToast('export-plates'); showPlatesNote(note); },
        // The "change rejected" dialog, offering to apply anyway through `retry`.
        handleRejected,
        // Take the piece colours off the model so another view (filament paint) can show.
        dropPieceHighlight: () => dropShellHighlight(),
        // Stand for printing: the engine turned the model (orient_for_print's answer and
        // the option's matrix); the view turns with it, as after the rotate buttons.
        turned: (res, matrix) => standTurned(res, matrix),
        // Settles once every turn from the rings or buttons has reached the engine.
        turnsSettled: () => rotateSync,
        get hasModel() { return hasModel; },
        // A model is being opened, or is waiting its turn to be (incoming.js waits for it).
        get opening() { return opensUnderWay > 0 || isModelLoading; },
        // The ComfyUI nodes installer (the watch dialog offers it for Send to Meshwright).
        showComfyUIInstaller: () => showComfyUIInstaller(),
        // Redraw the viewport from what the engine actually holds. Used after a
        // cancelled piece drag, where the buffer on screen was nudged about and no
        // longer matches the model.
        refreshViewport: () => applyDetail(detailSlider ? +detailSlider.value : 100),
        // The model pack draws its pictures from every triangle, then puts the slider back.
        detail: {
            get: () => (detailSlider ? +detailSlider.value : 100),
            set: percent => applyDetail(percent),
        },
        pieces: {
            selected: () => new Set(shellSelection),
            all: () => shellList.map(sh => sh.index),
            info: index => shellList.find(sh => sh.index === index) || null,
            choose: (ids, highlight = true) => {
                shellSelection = new Set(ids);
                if (highlight) {
                    shellHighlight = true;
                    $('btnShellsHighlight').classList.add('active');
                }
                syncShells();
            },
        },
        confirm: (title, bodyHtml, confirmLabel, onConfirm) => openModal(title, bodyHtml,
            [{ label: 'Cancel' }, { label: confirmLabel, primary: true, action: onConfirm }]),
    };

    /* ---------- repair ---------- */
    $('btnRepair').addEventListener('click', async () => {
        setStatus('Repairing…');
        $('btnRepair').disabled = true;
        try {
            const res = await api().auto_fix_mesh($('chkStrict').checked, false);
            if (handleRejected(res, () => forceRepair())) return;
            if (!res.success) { setStatus(res.error, 'error', 6000); return; }
            if (!showModel(res)) return;          // its tab is not on screen any more
            renderReport(res.report);
            const ok = res.analysis && res.analysis.stats.is_watertight;
            const fixes = (res.report.fixes || []).length;
            toast('repair-result', { kind: ok ? 'ok' : 'warn',
                title: ok ? 'Repair complete — watertight' : 'Repair finished — open edges remain',
                body: fixes ? `${fixes} fix(es) applied over ${res.report.passes} pass(es)` : 'Nothing needed changing',
                ms: 12000 });
            setStatus(ok ? 'Repair complete — mesh is watertight' : 'Repair finished — open edges remain', ok ? 'ok' : 'error', 4000);
        } catch (e) {
            setStatus(`Repair failed: ${e.message}`, 'error', 6000);
        } finally {
            $('btnRepair').disabled = false;
        }
    });

    /* ---------- re-analyse / revert ---------- */
    $('btnReanalyse').addEventListener('click', async () => {
        setStatus('Re-analysing current mesh…');
        try {
            const res = await api().analyze_current();
            if (!res.success) { setStatus(res.error, 'error', 5000); return; }
            renderAnalysis(res.analysis);
            setStatus(`Re-analysed: ${res.analysis.verdict}`, res.analysis.score >= 80 ? 'ok' : 'error', 4000);
        } catch (e) {
            setStatus(`Analysis failed: ${e.message}`, 'error', 5000);
        }
    });
    $('btnRevert').addEventListener('click', () => openModal('Revert to original?',
        '<p>All changes in this session will be discarded and the file reloaded as it was opened. You can still undo this.</p>',
        [{ label: 'Cancel' }, { label: 'Revert', primary: true, action: doRevert }]));
    async function doRevert() {
        setStatus('Reverting to the file as loaded…');
        isModelLoading = true;
        const t0 = performance.now();
        onProgress({
            state: 'start',
            operation: 'load',
            label: 'Reverting to original',
            eta: 1.0,
            eta_text: 'restoring model…'
        });
        try {
            const res = await api().revert_to_original();
            if (res.stale) {                           // finished after its tab was left: kept there
                isModelLoading = false;
                dismissToast('load');
                hideGlobalProgress(true);
                return;
            }
            if (!res.success) {
                isModelLoading = false;
                onProgress({ state: 'error', operation: 'load', label: 'Revert failed', error: res.error });
                setStatus(res.error, 'error', 5000);
                return;
            }
            $('report').classList.add('hidden');
            onProgress({
                state: 'progress',
                operation: 'load',
                label: 'Rendering original…',
                percent: 92,
                body: 'Updating 3D viewport…'
            });
            await new Promise(r => requestAnimationFrame(r));
            if (!showModel(res)) {                // its tab is not on screen any more
                dismissToast('load');
                hideGlobalProgress(true);
                return;
            }
            isModelLoading = false;
            const elapsed = ((performance.now() - t0) / 1000).toFixed(2);
            onProgress({
                state: 'done',
                operation: 'load',
                label: 'Reverted to original',
                elapsed: elapsed
            });
            setStatus('Reverted to original', 'ok', 3000);
        } catch (e) {
            isModelLoading = false;
            onProgress({ state: 'error', operation: 'load', label: 'Revert failed', error: e.message });
            setStatus(`Revert failed: ${e.message}`, 'error', 5000);
        } finally {
            isModelLoading = false;
        }
    }

    async function forceRepair() {
        setStatus('Repairing (forced)…');
        const res = await api().auto_fix_mesh($('chkStrict').checked, true);
        if (!res.success) { setStatus(res.error, 'error', 6000); return; }
        if (!showModel(res)) return;          // its tab is not on screen any more
        renderReport(res.report);
        setStatus('Repair applied (forced)', 'ok', 4000);
    }

    /* ---------- slivers ---------- */
    $('btnSlivers').addEventListener('click', async () => {
        setStatus('Fixing sliver triangles…');
        $('btnSlivers').disabled = true;
        try {
            const res = await api().fix_sliver_faces(1.0, false);
            if (handleRejected(res, async () => { const r = await api().fix_sliver_faces(1.0, true); if (r.success) showModel(r); })) return;
            if (!res.success) { setStatus(res.error, 'error', 6000); return; }
            if (!showModel(res)) return;          // its tab is not on screen any more
            const i = res.info;
            const left = i.after ? ` · ${i.after} left in place (removing them would tear the surface)` : '';
            toast('slivers', { kind: i.after ? 'warn' : 'ok',
                title: `Slivers ${i.before} → ${i.after}`,
                body: `merged ${i.collapsed}, flipped ${i.flipped}${left}`, ms: 12000 });
            setStatus(`Slivers ${i.before} → ${i.after} (merged ${i.collapsed}, flipped ${i.flipped})`, i.after ? 'rejected' : 'ok', 5000);
        } catch (e) {
            setStatus(`Sliver fix failed: ${e.message}`, 'error', 6000);
        } finally {
            $('btnSlivers').disabled = false;
        }
    });

    /* ---------- report ---------- */
    $('btnReport').addEventListener('click', async () => {
        try {
            const res = await api().export_report();
            if (res.canceled) return;
            if (!res.success) { setStatus(res.error, 'error', 5000); return; }
            setStatus(`Report saved: ${res.path.split(/[\\/]/).pop()}`, 'ok', 4000);
        } catch (e) {
            setStatus(`Report failed: ${e.message}`, 'error', 5000);
        }
    });

    /* ---------- views / compass ---------- */
    document.querySelectorAll('.views button[data-view]').forEach(b => b.addEventListener('click', () => window.viewer.setView(b.dataset.view)));
    $('btnClearHl').addEventListener('click', () => {
        window.viewer.clearHighlight();
        document.querySelectorAll('#issueList li').forEach(x => x.classList.remove('active'));
    });
    window.viewer.compassCtx = $('compass').getContext('2d');

    /* ---------- reduce (decimate / smart retopo) ---------- */
    const slider = $('sliderReduce');
    const targetInput = $('targetInput');
    let reduceMode = 'quadriflow';

    function currentFaces() { return current ? current.stats.face_count : 0; }
    // The face count the person asked for. The slider is a share of whatever model
    // is loaded now, so without this the field was recomputed from the slider after
    // every change: reduce to 50,000 at 99% and it then read 500.
    let wantedFaces = 0;
    function setTargetFromSlider() {
        if (!current) return;
        const keep = 1 - slider.value / 100;
        const t = Math.max(20, Math.round(currentFaces() * keep));
        targetInput.value = t;
        $('reduceVal').textContent = `${slider.value}%`;
    }
    function setTargetFaces(n) {
        if (!current) return;
        const t = Math.max(20, Math.min(currentFaces(), Math.round(n)));
        targetInput.value = t;
        const pct = Math.max(5, Math.min(99.5, 100 * (1 - t / currentFaces())));
        slider.value = pct.toFixed(1);
        $('reduceVal').textContent = `${(+slider.value).toFixed(1)}%`;
    }
    function updateTarget() {
        if (!current) return;
        targetInput.max = currentFaces();
        if (wantedFaces) setTargetFaces(wantedFaces); else setTargetFromSlider();
    }
    slider.addEventListener('input', () => { setTargetFromSlider(); wantedFaces = +targetInput.value || 0; });
    targetInput.addEventListener('change', () => {
        wantedFaces = Math.max(20, Math.round(+targetInput.value || 20));
        setTargetFaces(wantedFaces);
    });
    document.querySelectorAll('.presets button').forEach(b => b.addEventListener('click', () => {
        if (!current) return;
        wantedFaces = +b.dataset.faces;
        setTargetFaces(wantedFaces);
    }));
    document.querySelectorAll('#reduceMode button').forEach(b => b.addEventListener('click', () => {
        document.querySelectorAll('#reduceMode button').forEach(x => x.classList.remove('active'));
        b.classList.add('active');
        reduceMode = b.dataset.reduce;
        $('rowSharp').style.visibility = reduceMode === 'quadriflow' ? 'visible' : 'hidden';
    }));

    $('btnReduce').addEventListener('click', async () => {
        if (!current) return;
        const target = Math.max(20, +targetInput.value || 20);
        const label = { quadriflow: 'Smart retopology', quadric: 'Decimating', isotropic: 'Uniform remeshing' }[reduceMode];
        setStatus(`${label} to ${fmt(target)} faces…`);
        $('reduceResult').textContent = '';
        $('btnReduce').disabled = true;
        try {
            const rebake = $('chkRebake').checked && !$('chkRebake').disabled;
            const res = await api().retopologize(target, reduceMode, $('chkSharp').checked, true, rebake);
            if (!res.success) { setStatus(res.error, 'error', 6000); return; }
            if (!showModel(res)) return;          // its tab is not on screen any more
            const i = res.info, d = i.deviation;
            toast('reduce-result', { kind: d.relative_pct < 5 ? 'ok' : 'warn',
                title: `Reduced to ${fmt(i.final_faces)} faces`,
                body: `${i.reduction_percentage}% fewer · ${i.method_used} · deviation max ${d.max_mm} mm (${d.relative_pct}%)`,
                ms: 12000 });
            const cls = d.relative_pct < 2 ? 'dev-ok' : 'dev-warn';
            // Measured both ways since 2.4.6: "lost" is original surface the result no longer covers.
            const lost = (d.lost_pct || 0) >= 5 && (d.lost_pct || 0) >= (d.strayed_pct || 0);
            $('reduceResult').innerHTML = `${fmt(i.initial_faces)} → <strong>${fmt(i.final_faces)}</strong> faces (${escapeHtml(i.method_used)}) · ` +
                `<span class="${cls}">deviation max ${d.max_mm} mm (${d.relative_pct}% of size), mean ${d.mean_mm} mm</span>` +
                (lost ? '<br><span class="dev-warn">Detail was lost — thin parts such as fingers or edges may have melted away. ' +
                        'Undo (Ctrl+Z) and try a higher face count.</span>' : '') +
                (i.rebake ? ` · texture re-baked at ${i.rebake.size}×${i.rebake.size}` : '') +
                (reduceMode === 'quadriflow' && /quadriflow/.test(i.method_used)
                    ? '<br>Built from quads. To keep them, export as <strong>OBJ — quads</strong>.' : '');
            reduceLineState = res.state_id;
            setStatus(`Reduced ${i.reduction_percentage}% → ${fmt(i.final_faces)} faces`, 'ok', 4000);
        } catch (e) {
            setStatus(`Reduction failed: ${e.message}`, 'error', 6000);
        } finally {
            $('btnReduce').disabled = false;
        }
    });

    /* A file that is not a closed solid slices as a single-wall shell with no
       infill, which is invisible until the print is half done — so say it here. */
    function showExportWarnings(result) {
        const warnings = result.warnings || [];
        if (warnings.length === 0) return;   // Python already logged them to the console
        toast('export-warning', {
            kind: 'warn',
            title: result.is_solid ? 'Saved — check this before printing'
                                   : 'Saved, but this is not a printable solid',
            body: warnings.join(' '),
            sticky: true
        });
    }

    /* Why a layout over several plates was not saved one file per plate, or what
       became of the name chosen: said beside the "Saved" status, not over it. */
    function showPlatesNote(note) {
        if (!note) return;
        toast('export-plates', { kind: 'warn', title: 'About the plates', body: String(note), sticky: true });
    }

    /* ---------- export ---------- */
    /* "Each part its own object": for 3MF, when the model is in more than one piece
       (the rule is cut.js's, next to Lay out on the plate, which leads here). */
    function exportParts() {
        const box = $('chkExportParts');
        const ask = {
            format: $('selExportFormat').value,
            pieces: hasModel ? shellList.length : 0,
            ticked: !!(box && box.checked),
        };
        const rule = window.meshwrightCut && window.meshwrightCut.logic && window.meshwrightCut.logic.exportParts;
        if (rule) return rule(ask);
        const shown = ask.format === '3mf' && ask.pieces > 1;
        return { shown, send: shown && ask.ticked };
    }
    function renderExportParts() {
        const row = $('exportPartsRow');
        if (row) row.classList.toggle('hidden', !exportParts().shown);
    }
    $('selExportFormat').addEventListener('change', renderExportParts);

    /* A 3MF of a full-colour paint would want a spool for every mixed colour (and the
       engine refuses one of more than 32): ask first, in a dialog, and do what is
       chosen. The question and its words are mix.js exportAsk's; colour.js runs the
       answers. `error` is the engine's refusal, when it came anyway. */
    function colourExportAsk(format, error) {
        const colourMod = window.meshwrightColour;
        return colourMod && colourMod.exportAsk ? colourMod.exportAsk(format, error || '') : { ask: false };
    }
    function offerColourExport(ask) {
        const colourMod = window.meshwrightColour;
        const run = {
            full: async () => {
                const done = await colourMod.exportFull();
                if (!done.done && done.why) setStatus(done.why, 'rejected', 9000);
            },
            reduce: async () => {
                setStatus(`Reducing to ${ask.max} colours…`, 'busy');
                const done = await colourMod.reduceTo(ask.max);
                if (done.done) {
                    setStatus(`Colours reduced to ${done.colours} filaments, shown under Colour printing. `
                        + 'Press Export to save the 3MF.', 'ok', 9000);
                } else {
                    setStatus(done.why || 'The colours were not reduced. Colour printing says why.', 'error', 9000);
                }
            },
            plain: () => exportFile(true),
        };
        const safely = work => async () => {
            try { await work(); } catch (e) { setStatus(`That did not finish (${e && e.message ? e.message : e}). Try again; if it keeps happening, the Console has the details.`, 'error', 9000); }
        };
        openModal(ask.title, ask.body.map(p => `<p>${escapeHtml(p)}</p>`).join(''),
            ask.actions.map(a => ({ label: a.label, primary: !!a.primary, focus: !!a.primary,
                action: run[a.id] ? safely(run[a.id]) : null })));
    }

    async function exportFile(plain) {
        const format = $('selExportFormat').value;
        if (!plain) {
            const ask = colourExportAsk(format);
            if (ask.ask) { offerColourExport(ask); return; }
        }
        dismissToast('export-plates');                     // a note about an earlier save
        setStatus(`Exporting ${format.split('_')[0].toUpperCase()}…`);
        $('btnExport').disabled = true;
        try {
            const args = [format, $('selUnit').value, $('chkAlign').checked];
            if (exportParts().send) args.push(true);           // 3MF only: each part its own object
            const res = await api().export_model_file(...args);
            if (res.canceled) { status.classList.add('hidden'); return; }
            if (!res.success) {
                // Refused for too many colours by a way not foreseen above: the same question.
                const ask = colourExportAsk(format, res.error);
                if (ask.ask) { status.classList.add('hidden'); offerColourExport(ask); return; }
                setStatus(res.error, 'error', 6000);
                return;
            }
            const plates = Array.isArray(res.result.plates) ? res.result.plates : [];
            const parts = Number(res.result.parts) > 1 ? ` · ${res.result.parts} parts, each its own object` : '';
            if (plates.length > 1) {
                setStatus(`Saved ${plates.length} files, one per plate (${res.result.file_size_mb} MB): `
                    + `${plates[0].filename} and the rest beside it${parts}`, 'ok', 8000);
            } else {
                setStatus(`Saved ${res.result.filename} (${res.result.file_size_mb} MB)${parts}`, 'ok', 4000);
            }
            showPlatesNote(res.result.plates_note);
            showExportWarnings(res.result);
            // A picture of the whole layout would be wrong for one plate's file.
            if (window.meshwrightBrowser && plates.length < 2) window.meshwrightBrowser.pictureOfSaved(res.result.output_path);
        } catch (e) {
            setStatus(`Export failed: ${e.message}`, 'error', 6000);
        } finally {
            $('btnExport').disabled = false;
        }
    }
    $('btnExport').addEventListener('click', () => exportFile(false));

    /* ---------- view ---------- */
    document.querySelectorAll('.viewport-tools button[data-mode]').forEach(b => b.addEventListener('click', () => {
        document.querySelectorAll('.viewport-tools button[data-mode]').forEach(x => x.classList.remove('active'));
        b.classList.add('active');
        dropShellHighlight();          // or the mode would light up and change nothing
        if (window.meshwrightColour) window.meshwrightColour.dropPaintView();   // likewise
        window.viewer.setMode(b.dataset.mode);
    }));
    $('btnWire').addEventListener('click', e => {
        const heavy = current && current.stats.face_count > 800000;
        if (heavy && !window.viewer.showWire) setStatus('Building wireframe for a very dense mesh…', 'busy');
        const on = window.viewer.toggleWire();
        e.currentTarget.classList.toggle('active', on);
        if (heavy) {
            if (on) setStatus(`Wireframe on ${fmt(current.stats.face_count)} faces — this slows the viewport`, 'rejected', 5000);
            else status.classList.add('hidden');
        }
    });
    $('btnIssues').addEventListener('click', e => e.currentTarget.classList.toggle('active', window.viewer.toggleEdges()));
    $('btnGrid').addEventListener('click', e => e.currentTarget.classList.toggle('active', window.viewer.toggleGrid()));
    $('btnFit').addEventListener('click', () => window.viewer.fit());

    // The toolbar wraps onto more rows in a narrow viewport; what sits under it
    // (the brush banner) follows its height rather than a fixed guess.
    const tools = document.querySelector('.viewport-tools');
    if (tools && window.ResizeObserver) {
        new ResizeObserver(() => {
            $('dropZone').style.setProperty('--tools-h', `${tools.offsetHeight}px`);
        }).observe(tools);
    }

    const light = () => {
        $('valLightAz').textContent = `${$('lightAz').value}°`;
        $('valLightEl').textContent = `${$('lightEl').value}°`;
        $('valLightPow').textContent = (+$('lightPow').value).toFixed(1);
        window.viewer.setLight(+$('lightAz').value, +$('lightEl').value, +$('lightPow').value);
    };
    ['lightAz', 'lightEl', 'lightPow'].forEach(id => $(id).addEventListener('input', light));
});
