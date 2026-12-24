/* Meshwright — Geekatplay Studio
   One number field for the whole app. Every <input type="number"> gets a box with
   − and + buttons big enough to hit, in place of the browser's tiny arrows. The
   input itself stays: its id, type, value, limits, listeners and disabled state are
   the ones the other scripts already use, so no module needs to know about this.

     data-num="off"    leave this input alone (it has its own buttons)
     data-num="plain"  the box and the keys, no buttons (a tight grid)
     data-num="wide"   a wider box, for six digits
     data-num="fill"   a box as wide as its column
     data-step="100"   the step for − and +, when the input's own step is "any" or too fine

   Click − or +: one step. Hold: it repeats. Shift-click: ten steps.
   Up and Down: one step; Shift, or Page Up and Page Down: ten.
   The mouse wheel never changes a number: it scrolls the panel, so a value cannot
   change by accident while someone scrolls past it. */
/* global t */   // i18n.js: the window's words in the language in use
(function () {
    'use strict';
    const SEL = 'input[type="number"]:not([data-num="off"])';
    const HOLD_AFTER = 400, HOLD_EVERY = 60;

    const num = v => parseFloat(String(v).replace(',', '.'));
    const places = v => { const s = String(v); const i = s.indexOf('.'); return i < 0 ? 0 : s.length - i - 1; };

    /* data-step first: it lets a box step by 100 while it still takes any number. */
    function stepOf(input) {
        const d = num(input.dataset.step);
        if (Number.isFinite(d) && d > 0) return d;
        const s = num(input.step);
        return Number.isFinite(s) && s > 0 ? s : 1;
    }

    /* The value `count` steps on, inside the limits, as the text the box shows.
       An empty box starts from its hint when the hint is a number, else from its
       lowest value. Kept apart from the page so it can be tested. */
    function stepped(value, count, step, min, max, placeholder) {
        let v = num(value);
        if (Number.isFinite(v)) v += count * step;
        else {
            const hint = num(placeholder);
            v = Number.isFinite(hint) ? hint + count * step : (Number.isFinite(min) ? min : 0);
        }
        if (Number.isFinite(min) && v < min) v = min;
        if (Number.isFinite(max) && v > max) v = max;
        const keep = Math.min(6, Math.max(places(step), places(value || '')));
        return String(+v.toFixed(keep));
    }

    /* Move the value and tell the page, as typing would. */
    function nudge(input, count) {
        if (input.disabled || input.readOnly || !count) return false;
        const text = stepped(input.value, count, stepOf(input), num(input.min), num(input.max), input.placeholder);
        if (text === input.value) return false;
        input.value = text;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        ends(input);
        return true;
    }
    const commit = input => input.dispatchEvent(new Event('change', { bubbles: true }));

    /* Grey the button that has nowhere left to go. */
    function ends(input) {
        const box = input && input.parentElement;
        if (!box || !box.classList.contains('num') || input.dataset.num === 'off') return;
        const v = num(input.value), min = num(input.min), max = num(input.max);
        const less = box.querySelector('.num-btn[data-dir="-1"]'), more = box.querySelector('.num-btn[data-dir="1"]');
        if (less) less.classList.toggle('end', Number.isFinite(v) && Number.isFinite(min) && v <= min);
        if (more) more.classList.toggle('end', Number.isFinite(v) && Number.isFinite(max) && v >= max);
    }

    function button(dir, sign, what) {
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'num-btn'; b.dataset.dir = String(dir); b.textContent = sign;
        b.tabIndex = -1; b.setAttribute('aria-hidden', 'true'); b.title = t(what); b.dataset.i18nTitle = what;
        return b;
    }

    function upgrade(input) {
        if (input.dataset.num === 'off' || (input.parentElement && input.parentElement.classList.contains('num'))) return;
        const kind = input.dataset.num;
        const box = document.createElement('span');
        box.className = 'num' + (kind ? ` num-${kind}` : '');
        const focused = document.activeElement === input;
        input.before(box);
        if (typeof box.moveBefore === 'function') {
            try { box.moveBefore(input, null); } catch (e) { box.append(input); }
        } else box.append(input);
        if (focused && document.activeElement !== input) input.focus();
        box.append(button(-1, '\u2212', 'numfield.less'), button(1, '+', 'numfield.more'));
        ends(input);
    }
    const upgradeIn = root => {
        if (root.matches && root.matches(SEL)) upgrade(root);
        if (root.querySelectorAll) root.querySelectorAll(SEL).forEach(upgrade);
    };

    function start() {
        /* Press, and press and hold. */
        document.addEventListener('pointerdown', e => {
            const b = e.target.closest && e.target.closest('.num-btn[data-dir]');
            if (!b || e.button !== 0) return;
            const input = b.parentElement.querySelector('input');
            if (!input || input.disabled || input.dataset.num === 'off') return;
            e.preventDefault();                                   // focus stays where it was
            const count = Number(b.dataset.dir) * (e.shiftKey ? 10 : 1);
            let moved = nudge(input, count);
            let timer = setTimeout(function again() {
                if (nudge(input, count)) moved = true;
                timer = setTimeout(again, HOLD_EVERY);
            }, HOLD_AFTER);
            const stop = () => {
                clearTimeout(timer);
                if (moved) commit(input);
                ['pointerup', 'pointercancel', 'blur'].forEach(t => window.removeEventListener(t, stop));
            };
            ['pointerup', 'pointercancel', 'blur'].forEach(t => window.addEventListener(t, stop));
        });

        /* Keys: arrows one step, Shift or Page ten. */
        document.addEventListener('keydown', e => {
            const input = e.target;
            if (!input.matches || !input.matches(SEL) || e.ctrlKey || e.altKey || e.metaKey) return;
            const dir = e.key === 'ArrowUp' || e.key === 'PageUp' ? 1 : e.key === 'ArrowDown' || e.key === 'PageDown' ? -1 : 0;
            if (!dir) return;
            e.preventDefault();
            if (nudge(input, dir * (e.shiftKey || e.key.startsWith('Page') ? 10 : 1))) commit(input);
        });

        /* The wheel scrolls the panel. It never changes a number. */
        document.addEventListener('wheel', e => {
            const a = document.activeElement;
            if (a && a.matches && a.matches('input[type="number"]') && a.contains(e.target)) a.blur();
        }, { passive: true, capture: true });

        /* Values set by other scripts, and typing: keep the end marks right. */
        const mark = e => { if (e.target.matches && e.target.matches(SEL)) ends(e.target); };
        document.addEventListener('input', mark);
        document.addEventListener('focusin', mark);
        document.addEventListener('pointerover', e => {
            const box = e.target.closest && e.target.closest('.num');
            if (box) ends(box.querySelector('input'));
        });

        upgradeIn(document);
        new MutationObserver(records => {
            for (const r of records) for (const n of r.addedNodes) {
                if (n.nodeType === 1 && !n.classList.contains('num')) upgradeIn(n);
            }
        }).observe(document.body, { childList: true, subtree: true });
    }

    if (typeof document !== 'undefined') {
        if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
        else start();
    }
    if (typeof window !== 'undefined') window.meshwrightNum = { upgrade, nudge, stepped };
    if (typeof module !== 'undefined') module.exports = { stepped };
})();
