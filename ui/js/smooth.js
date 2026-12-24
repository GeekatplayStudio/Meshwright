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
    };

    let busy = false;
    let lineState = null;          // the state the line under the button describes

    function updateButton() {
        const ready = !!app().hasModel && !!api();
        $('btnSmooth').disabled = busy || !ready;
        $('sliderSmooth').disabled = !ready;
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
        updateButton();
    }

    async function smooth(force) {
        if (busy || !api()) return;
        busy = true;
        updateButton();
        const [strength, sharp, borders] = logic.request($('sliderSmooth').value, $('chkSmoothSharp').checked,
            $('chkSmoothBorders').checked);
        if (app().setStatus) app().setStatus(t('app.smooth.busy', { strength: $('smoothVal').textContent }));
        try {
            const res = await api().smooth_surface(strength, sharp, borders, !!force);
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
        showValue();
        updateButton();
    });

    window.meshwrightSmooth = { logic, refresh };
})();
