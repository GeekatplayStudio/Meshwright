/*
 * Smooth: evens out a bumpy surface in one step (engine/mesh_smooth.py, through
 * smooth_surface).
 *
 * An AI-made model often comes out lumpy, covered in small ripples. The person picks a
 * strength, says whether sharp edges and open edges stay as they are, and presses
 * Smooth surface. The model keeps its size; only its corners move, so its texture and
 * colours stay where they were. The line under the button says how far the surface
 * moved, and stays only while that result is the one on screen. Undo takes it back.
 *
 * To smooth only part of the model, the person paints it with the viewer's brush (the one
 * the colour and fur cards paint with). Each stroke goes to smooth_area, which answers
 * the faces painted so far and their outline, drawn over the model. Smooth then sends
 * those faces, and the engine changes that area alone, fading out towards its edge. The
 * area belongs to the model as it was painted and as Smooth left it (the same faces);
 * any other change of the model clears it.
 *
 * The rules and the words are in `logic`, apart from the page, so they can be tested
 * (tests/test_smooth_logic.cjs).
 *
 * Exposes window.meshwrightSmooth = { logic, refresh }.
 */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const t = (key, params) => window.t(key, params);
    const english = () => !window.meshwrightI18n || window.meshwrightI18n.language() === 'en';
    /* A number as logic.mm writes it, with the language's own decimal mark. */
    const local = text => (english() ? String(text)
        : String(text).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1)));
    const pct = text => t('format.percent', { value: local(text) });

    const logic = {
        /* The slider's 1..100 as the engine's strength, 0.01..1 (anything else: half). */
        strength(slider) {
            const v = Math.round(Number(slider));
            return Number.isFinite(v) && String(slider).trim() !== '' ? Math.min(100, Math.max(1, v)) / 100 : 0.5;
        },
        /* A small length as people read it: 0.12, 0.034, 1.5; never a trail of zeros. */
        mm(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            const a = Math.abs(v);
            const digits = a >= 10 ? 1 : a >= 1 ? 2 : a >= 0.01 ? 3 : 4;
            return String(Number(v.toFixed(digits)));
        },
        /* What is sent for the card's settings. */
        request(slider, keepSharp, keepBorders) {
            return [logic.strength(slider), !!keepSharp, !!keepBorders];
        },
        /* The line under the button: how far the surface moved, and for a closed model how
           little its volume changed. */
        line(info) {
            if (!info) return '';
            const moved = t('app.smooth.line', { max: local(logic.mm(info.max_mm)),
                relative: pct(logic.mm(info.relative_pct)), mean: local(logic.mm(info.mean_mm)) });
            const change = Number(info.volume_change_pct);
            if (info.volume_change_pct == null || !Number.isFinite(change)) return moved;
            return `${moved} · ${t('app.smooth.volume', { change: pct(logic.mm(Math.abs(change))) })}`;
        },
        /* The faces to send: the painted area, or null (the whole model) when none is painted. */
        faces(area) {
            return area && Array.isArray(area.faces) && area.faces.length ? area.faces.slice() : null;
        },
        /* The line under the brush: how big the painted area is, or that there is none. */
        areaLine(area) {
            const n = logic.faces(area) ? area.faces.length : 0;
            if (!n) return t('smooth.area_none');
            const faces = window.meshwrightI18n ? window.meshwrightI18n.number(n) : String(n);
            return t('smooth.area_count', { count: n, faces });
        },
        /* Which model, and which state of it, an answer is about: a tab's states are numbered
           on their own, so the number alone could be another model's. */
        key(res) {
            return res && res.state_id != null ? `${res.tab_id == null ? '' : res.tab_id}:${res.state_id}` : null;
        },
        /* Whether a painted area still fits the model as `key` has it: the state it was
           painted on, or one Smooth made from it (the same faces, in the same order). */
        fits(area, key) {
            return !!area && key != null && area.states.includes(key);
        },
        /* The brush size, a share of the model's largest side, as the colour brush has it. */
        brushSize(value) {
            const v = Number(value);
            return Number.isFinite(v) && v > 0 ? Math.min(15, Math.max(0.5, v)) : 2;
        },
    };

    let busy = false;
    let lineState = null;          // the state the line under the button describes
    // The painted area: {faces, states (where it fits), shape (its outline)}, or null.
    let area = null;
    let shown = false;             // its outline is on the model
    let painting = false;
    let current = null;            // logic.key of the model on screen
    let drawnFor = null;           // the key the outline was drawn for
    let size = logic.brushSize(remembered());

    /* The brush size of the last time, or null: a page without storage starts at the usual one. */
    function remembered() {
        try { return localStorage.getItem('meshwright.smoothBrushSize'); } catch { return null; }
    }
    const remember = value => { try { localStorage.setItem('meshwright.smoothBrushSize', value); } catch { return false; } return true; };

    const viewer = () => window.viewer || null;
    function radius() {
        const s = viewer()?.modelSize?.() || 0;
        const colour = window.meshwrightColour?.logic;
        return colour?.brushRadius ? colour.brushRadius(size, s) : s * size / 100;
    }
    const mine = () => !!viewer()?.brush && viewer().brush.onStroke === stroke;

    function updateButton() {
        const ready = !!app().hasModel && !!api();
        $('btnSmooth').disabled = busy || !ready;
        $('sliderSmooth').disabled = !ready;
        // Another brush (colour, fur) took the viewer's: this one is not painting any more.
        if (painting && !mine()) painting = false;
        $('btnSmoothPaint').disabled = busy || !ready;
        $('btnSmoothPaint').textContent = t(painting ? 'smooth.area_stop' : 'smooth.area_paint');
        $('btnSmoothPaint').setAttribute('aria-pressed', String(painting));
        $('btnSmoothClear').disabled = busy || !logic.faces(area);
        $('smoothArea').textContent = logic.areaLine(area);
        $('btnSmooth').textContent = t(logic.faces(area) ? 'smooth.go_area' : 'smooth.go');
    }

    function showArea() {
        const v = viewer();
        if (!v?.showArea || !area?.shape) return;
        shown = v.showArea(area.shape, () => { shown = false; });
    }

    function hideArea() {
        if (shown && viewer()?.hideParts) viewer().hideParts();
        shown = false;
    }

    function clearArea() {
        hideArea();
        area = null;
        updateButton();
    }

    function stopPainting() {
        if (mine()) viewer().setBrush(null);
        painting = false;
        updateButton();
    }

    function startPainting() {
        const v = viewer();
        if (!v?.setBrush || !(radius() > 0)) return;
        // The viewer has one brush: the colour and fur cards' buttons must stop saying Stop painting.
        window.meshwrightColour?.stopBrush?.();
        window.meshwrightFur?.stopBrush?.();
        v.setBrush({ mode: 'paint', radius: radius(), colour: '#22d3ee', onStroke: stroke });
        painting = true;
        if (app().setStatus) app().setStatus(t('app.smooth.painting'), 'ok', 6000);
        if (area && !shown) showArea();
        updateButton();
    }

    /* One stroke of the brush: the engine adds its faces to the area (or rubs them out). */
    async function stroke(points) {
        const before = current;
        try {
            const res = await api().smooth_area(points, radius(), logic.faces(area), $('chkSmoothErase').checked);
            viewer()?.clearBrushTrail?.();
            if (!res || !res.success) {
                if (app().setStatus) app().setStatus(t('app.smooth.area_failed', { error: (res && res.error) || '?' }), 'error', 6000);
                return;
            }
            const key = logic.key(res);
            if (key !== before || key !== current) return;           // the model changed meanwhile
            const states = area && logic.fits(area, key) ? area.states : [key];
            area = res.count ? { faces: res.faces, states, shape: res.shape } : null;
            drawnFor = key;
            if (area) showArea(); else hideArea();
        } catch (e) {
            viewer()?.clearBrushTrail?.();
            if (app().setStatus) app().setStatus(t('app.smooth.area_failed', { error: e && e.message ? e.message : e }), 'error', 6000);
        }
        updateButton();
    }

    function setSize(value) {
        size = logic.brushSize(value);
        $('smoothBrushSize').value = size;
        $('smoothBrushSizeValue').textContent = `${local(size)}%`;
        if (mine()) viewer().setBrush({ radius: radius() });
    }

    function showValue() {
        $('smoothVal').textContent = english() ? `${$('sliderSmooth').value}%`
            : window.meshwrightI18n.percent(Number($('sliderSmooth').value));
    }

    /* Follows every model result: load, undo, redo, repair; null when no model is open. */
    function refresh(res) {
        if (!$('cardSmooth')) return;
        if (!res || res.state_id == null || res.state_id !== lineState) {
            $('smoothResult').textContent = '';
            lineState = null;
        }
        current = logic.key(res);
        if (area && !logic.fits(area, current)) {
            // Another shape, another model, or none: its faces may be other faces now.
            if (current != null && app().setStatus) app().setStatus(t('app.smooth.area_gone'), 'ok', 5000);
            clearArea();
        } else if (area && drawnFor !== current) {
            redraw();
        }
        if (!res && painting) stopPainting();
        updateButton();
    }

    /* The same faces, where they are now (after Smooth, Undo or Redo moved them). */
    async function redraw() {
        const key = current, faces = logic.faces(area);
        if (!faces) return;
        hideArea();
        drawnFor = key;
        let trouble;
        try {
            const res = await api().smooth_area(null, 0, faces, false);
            if (res && res.success) {
                if (logic.key(res) !== current || !area) return;
                area.shape = res.shape;
                showArea();
                return;
            }
            if (res && res.stale) return;
            trouble = res && res.error;
        } catch (e) {
            trouble = e && e.message ? e.message : e;
        }
        // The faces are still the area, and Smooth would change them: not drawn, it has to be said.
        if (app().setStatus) app().setStatus(t('app.smooth.area_hidden', { error: trouble || '?' }), 'error', 6000);
    }

    async function smooth(force) {
        if (busy || !api()) return;
        busy = true;
        updateButton();
        const [strength, sharp, borders] = logic.request($('sliderSmooth').value, $('chkSmoothSharp').checked,
            $('chkSmoothBorders').checked);
        const faces = logic.faces(area), painted = area;
        if (app().setStatus) app().setStatus(t('app.smooth.busy', { strength: $('smoothVal').textContent }));
        try {
            const res = await api().smooth_surface(strength, sharp, borders, !!force, faces);
            // Smoothing keeps the faces: the area fits what it made, before the window hears of it.
            if (res && res.success && faces && painted === area) area.states.push(logic.key(res));
            if (res && res.stale) return;          // finished after its tab was left: tabs.js keeps it there
            // The guard refused it (a smoothed model with new problems): the app's dialog offers it anyway.
            if (res && !force && app().handleRejected && app().handleRejected(res, () => smooth(true))) return;
            if (!res || !res.success) {
                if (app().setStatus) app().setStatus((res && res.error) || t('app.smooth.failed', { error: '?' }), 'error', 6000);
                return;
            }
            if (app().showModel && !app().showModel(res)) return;     // its tab is not on screen any more
            $('smoothResult').textContent = logic.line(res.info);
            lineState = res.state_id;
            if (app().setStatus) {
                app().setStatus(t('app.smooth.status', { max: local(logic.mm(res.info.max_mm)) }), 'ok', 5000);
            }
        } catch (e) {
            if (app().setStatus) app().setStatus(t('app.smooth.failed', { error: e && e.message ? e.message : e }), 'error', 6000);
        } finally {
            busy = false;
            updateButton();
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardSmooth')) return;
        $('sliderSmooth').addEventListener('input', showValue);
        $('btnSmooth').addEventListener('click', () => smooth(false));
        $('btnSmoothPaint').addEventListener('click', () => (painting && mine() ? stopPainting() : startPainting()));
        $('btnSmoothClear').addEventListener('click', clearArea);
        $('smoothBrushSize').addEventListener('input', () => setSize($('smoothBrushSize').value));
        $('smoothBrushSize').addEventListener('change', () => remember(String(size)));
        // Shut, the card puts its brush and its outline away; open again, the outline comes back.
        $('smoothFold')?.addEventListener('toggle', () => {
            if ($('smoothFold').open) { if (area) showArea(); } else { stopPainting(); hideArea(); }
        });
        document.addEventListener('keydown', e => { if (e.key === 'Escape' && painting && mine()) stopPainting(); });
        setSize(size);
        showValue();
        updateButton();
    });

    window.meshwrightSmooth = { logic, refresh, stopBrush: stopPainting };
})();
