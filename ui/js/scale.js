/*
 * Fix scale: a model made in centimetres, metres or inches, read as millimetres.
 *
 * No mesh file says what its numbers mean, so a file modelled in metres opens a
 * fraction of a millimetre long and every check on it is about the wrong thing. The
 * engine knows the size and which units would make it a printable one
 * (engine/units.py); this card shows both, the size the model would become, and puts
 * it right in one undoable step. When a model opens at a size that cannot be
 * millimetres, the card opens itself and says what it probably is.
 */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const OTHER = 'other';
    const t = (key, params) => window.t(key, params);
    /* A number as logic.num writes it, with the language's own decimal mark. */
    const local = text => String(text).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1));

    /* Pure, so the Node tests can hold them to their word. */
    const logic = {
        /* 18, 2.54, 0.125: enough figures to tell sizes apart, never a trail of zeros. */
        num(v) {
            const n = Number(v);
            if (!Number.isFinite(n)) return '–';
            const a = Math.abs(n);
            const digits = a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : 3;
            return String(Number(n.toFixed(digits)));
        },
        /* logic.num as the person reads it: "2,54" in Russian. Inputs keep logic.num. */
        shown(v) {
            return local(logic.num(v));
        },
        dims(d) {
            return Array.isArray(d) && d.length === 3 ? t('scale.dims', { dims: d.map(logic.shown).join(' × ') }) : '–';
        },
        after(d, factor) {
            const f = Number(factor);
            return Array.isArray(d) && Number.isFinite(f) && f > 0 ? d.map(v => Number(v) * f) : null;
        },
        /* An engine label as the select shows it, after "The model": short enough for the
           narrow panel, so "likely" is never the part that gets cut off. */
        shortLabel(label, factor, likely) {
            let text = String(label || '').replace(/^It (was|is) /, '').replace(/\s*\([^)]*\)\s*$/, '');
            text = `${text} (${logic.factorText(factor)})`;
            return likely ? t('scale.likely', { text }) : text.charAt(0).toUpperCase() + text.slice(1);
        },
        /* The list, the likeliest fix first and marked, then the rest in their usual order,
           then "another amount". Only a size that cannot be millimetres has a likely fix;
           a believable one gets no hint. The default is the likeliest fix when the size
           looks wrong, otherwise "made in centimetres", the commonest mix-up. */
        options(info) {
            const fixes = (info && info.fixes) || [];
            const best = info && info.looks_wrong && info.suggestions && info.suggestions[0];
            const out = [];
            for (const f of fixes) {
                const likely = !!best && best.key === f.key;
                out.push({ value: f.key, factor: f.factor, label: logic.shortLabel(f.label, f.factor, likely),
                    full: `${f.label} (${logic.factorText(f.factor)})`, likely });
            }
            out.sort((a, b) => (b.likely ? 1 : 0) - (a.likely ? 1 : 0));
            out.push({ value: OTHER, factor: null, label: t('scale.another_amount'), likely: false });
            const chosen = info && info.looks_wrong && best ? best.key : 'cm';
            return { list: out, chosen: out.some(o => o.value === chosen) ? chosen : (out[0] && out[0].value) };
        },
        factorText(f) {
            const n = Number(f);
            if (!(n > 0)) return '';
            if (n >= 1) return `×${logic.shown(n)}`;
            const inv = 1 / n;
            return Math.abs(inv - Math.round(inv * 10) / 10) < 1e-6 ? `÷${local(Number(inv.toFixed(1)))}` : `×${local(n.toPrecision(3))}`;
        },
        /* What the card says about the size now; `warn` when it cannot be millimetres. */
        verdict(info) {
            if (!info || !info.success) return { text: t('scale.open_model'), warn: false };
            const now = t('scale.now', { dims: logic.dims(info.dimensions_mm) });
            if (!info.looks_wrong) return { text: t('scale.believable', { now }), warn: false };
            const best = info.suggestions && info.suggestions[0];
            const small = Number(info.largest_mm) <= 1000;
            // The engine's label ("It was made in metres") is its own English, for now.
            const guess = best ? ' ' + t('scale.guess', { label: best.label.replace(/^It /, 'If it '), mm: logic.shown(best.largest_mm) }) : '';
            return { text: small ? t('scale.wrong_small', { now, guess }) : t('scale.wrong_large', { now, guess }), warn: true };
        },
    };

    let info = null;
    let busy = false;
    let lastModelKey = '';
    let lastSizeKey = '';

    function chosenFactor() {
        const v = $('scaleFix').value;
        if (v === OTHER) return Number($('scaleFactor').value);
        const f = info && (info.fixes || []).find(x => x.key === v);
        return f ? Number(f.factor) : NaN;
    }

    function renderAfter() {
        const d = info && logic.after(info.dimensions_mm, chosenFactor());
        $('scaleAfter').textContent = d ? t('scale.after', { dims: logic.dims(d) }) : '';
        const sel = $('scaleFix');
        const opt = sel.options[sel.selectedIndex];
        sel.title = (opt && (opt.title || opt.textContent)) || '';
        $('scaleFactorRow').classList.toggle('hidden', $('scaleFix').value !== OTHER);
        updateButtons();
    }

    function updateButtons() {
        const has = !!app().hasModel && !!info;
        const f = chosenFactor();
        $('scaleFix').disabled = !has || busy;
        $('scaleFactor').disabled = !has || busy;
        $('scaleLongest').disabled = !has || busy;
        $('btnFixScale').disabled = !has || busy || !(f > 0) || Math.abs(f - 1) < 1e-9;
        $('btnScaleLongest').disabled = !has || busy || !(Number($('scaleLongest').value) > 0);
    }

    function render(fresh) {
        const v = logic.verdict(info);
        const now = $('scaleNow');
        now.textContent = v.text;
        now.classList.toggle('warn', v.warn);
        $('scaleSub').textContent = v.warn ? t('scale.sub_check') : '';
        // A new size (a fix, Undo, Set size) starts the choice over: keeping "made in
        // metres" selected after it was applied would offer to apply it a second time.
        const sizeKey = info && info.success ? logic.dims(info.dimensions_mm) : '';
        const sizeChanged = sizeKey !== lastSizeKey;
        lastSizeKey = sizeKey;
        if (info && info.success) {
            const { list, chosen } = logic.options(info);
            const sel = $('scaleFix');
            const keep = fresh || sizeChanged ? chosen : (sel.value || chosen);
            sel.innerHTML = '';
            for (const o of list) {
                const opt = document.createElement('option');
                opt.value = o.value;
                opt.textContent = o.label;
                if (o.full) opt.title = o.full;
                sel.appendChild(opt);
            }
            sel.value = list.some(o => o.value === keep) ? keep : chosen;
            if (fresh || sizeChanged || !$('scaleLongest').value) $('scaleLongest').value = logic.num(info.largest_mm);
        } else {
            $('scaleFix').innerHTML = '';
            $('scaleLongest').value = '';
        }
        // The "check the size" toast quotes the size it was raised for; once the size has
        // changed, or another model is open, it is out of date.
        if (sizeChanged && app().dismissToast) app().dismissToast('scale-check');
        renderAfter();
    }

    /* Follows every model result: load, undo, redo, repair. */
    async function refresh(res) {
        if (!app().hasModel || !api() || !api().scale_info) {
            info = null;
            render(true);
            return;
        }
        let got;
        try {
            got = await api().scale_info();
        } catch (e) {
            got = null;
        }
        if (got && got.stale) return;          // asked for a model no longer on screen
        info = got && got.success ? got : null;
        const op = String((res && res.operation) || '');
        const opened = /^(load|recover)/.test(op);
        render(opened);
        // A model that has just opened at a size that cannot be millimetres: open the
        // card and say so once, rather than let every check that follows talk about walls.
        if (opened && info && info.looks_wrong) {
            const key = `${res && res.state_id}:${info.largest_mm}`;
            if (key !== lastModelKey) {
                lastModelKey = key;
                const fold = $('scaleFold');
                if (fold && !fold.open) fold.open = true;
                if (app().toast) {
                    const best = info.suggestions && info.suggestions[0];
                    app().toast('scale-check', {
                        kind: 'warn', title: t('scale.toast_title'),
                        body: t('scale.toast_size', { dims: logic.dims(info.dimensions_mm) })
                            + ' ' + (best ? t('scale.toast_fix', { label: best.label.replace(/^It /, 'If it '), mm: logic.shown(best.largest_mm) })
                                : t('scale.toast_card')),
                        ms: 10000,
                    });
                }
            }
        }
    }

    async function apply(button, label, call, done) {
        if (busy) return;
        busy = true;
        const was = button.textContent;
        button.textContent = label;
        updateButtons();
        try {
            const res = await call();
            if (res && res.stale) return;          // finished after its tab was left: tabs.js keeps it there
            if (!res || !res.success) {
                if (app().setStatus) app().setStatus((res && res.error) || t('scale.not_changed'), 'error', 6000);
                return;
            }
            if (res.unchanged) {
                if (app().setStatus) app().setStatus(res.reason || t('scale.nothing'), 'ok', 4000);
                return;
            }
            // A new size: frame the model afresh, or a model ten times larger fills the screen.
            if (app().showModel) app().showModel(res, { fresh: true });
            if (app().setStatus) app().setStatus(done(res), 'ok', 6000);
        } catch (e) {
            if (app().setStatus) app().setStatus(t('scale.failed', { error: e && e.message ? e.message : e }), 'error', 6000);
        } finally {
            busy = false;
            button.textContent = was;
            updateButtons();
        }
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardScale')) return;
        $('scaleFix').addEventListener('change', renderAfter);
        $('scaleFactor').addEventListener('input', renderAfter);
        $('scaleLongest').addEventListener('input', updateButtons);
        $('btnFixScale').addEventListener('click', () => {
            const v = $('scaleFix').value;
            const f = chosenFactor();
            apply($('btnFixScale'), t('scale.fixing'),
                () => api().fix_scale(v === OTHER ? '' : v, v === OTHER ? f : 0),
                () => t('scale.fixed', { factor: logic.factorText(f), dims: logic.dims(logic.after(info.dimensions_mm, f)) }));
        });
        $('btnScaleLongest').addEventListener('click', () => {
            const mm = Number($('scaleLongest').value);
            apply($('btnScaleLongest'), t('scale.setting'), () => api().set_size(mm),
                () => t('scale.set_done', { mm: logic.shown(mm) }));
        });
        $('scaleLongest').addEventListener('keydown', e => { if (e.key === 'Enter') $('btnScaleLongest').click(); });
        render(true);
    });

    window.meshwrightScale = { refresh, logic };
})();
