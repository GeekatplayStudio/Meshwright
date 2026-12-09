/*
 * The side panel: every card folds shut on its title, and comes back the way it
 * was left.
 *
 * The panel had grown past several screens, and on any one model most people use
 * three or four of its cards. So each card is a <details>. The cards needed first
 * start open, the specialist ones shut, and whatever someone opens stays open next
 * time. Jewellery and Colour printing remember themselves in ring.js and colour.js,
 * as they always have; every other card carries a data-fold name and is remembered
 * here.
 *
 * A result must never land inside a shut card where nobody can see it — Ctrl+R
 * repairs with the Repair card closed, for one. So the places results are written
 * are watched, and the card holding one opens when something appears in it. The
 * Separate pieces card, which only shows itself when a model is in pieces, opens
 * each time it appears for the same reason.
 */
(function () {
    'use strict';

    const $ = id => document.getElementById(id);
    const KEY = name => `meshwright.fold.${name}`;
    // Where the cards write what came back from the engine.
    const RESULTS = ['report', 'reduceResult', 'uvStats', 'printResult', 'flowReport', 'wallResult', 'ringReport', 'ringResult', 'weldResult', 'cutResult'];

    /* The card's own fold, not one of the smaller folds inside it. */
    function foldOf(el) {
        const card = el && el.closest('.card');
        return card ? card.querySelector(':scope > details') : null;
    }

    /* Open the card that holds `target` (an element or an id). */
    function reveal(target) {
        const fold = foldOf(typeof target === 'string' ? $(target) : target);
        if (fold && !fold.open) fold.open = true;
    }

    const hasSomething = el => !el.classList.contains('hidden')
        && (el.children.length > 0 || el.textContent.trim() !== '');

    function remember(fold) {
        const key = KEY(fold.dataset.fold);
        let saved = null;
        try { saved = localStorage.getItem(key); } catch { /* no memory, no matter */ }
        if (saved === '1') fold.open = true;
        else if (saved === '0') fold.open = false;
        fold.addEventListener('toggle', () => {
            try { localStorage.setItem(key, fold.open ? '1' : '0'); } catch { /* a preference, not a requirement */ }
        });
    }

    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('.panel details[data-fold]').forEach(remember);

        const boxes = RESULTS.map($).filter(Boolean);
        const results = new MutationObserver(records => {
            const touched = new Set();
            for (const r of records) {
                const node = r.target.nodeType === 1 ? r.target : r.target.parentElement;
                const box = node && boxes.find(b => b.contains(node));
                if (box) touched.add(box);
            }
            touched.forEach(box => { if (hasSomething(box)) reveal(box); });
        });
        boxes.forEach(box => results.observe(box, {
            childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ['class'],
        }));

        const shells = $('cardShells');
        if (shells) {
            new MutationObserver(records => {
                const appeared = records.some(r => /\bhidden\b/.test(r.oldValue || '') && !shells.classList.contains('hidden'));
                if (appeared) reveal(shells);
            }).observe(shells, { attributes: true, attributeFilter: ['class'], attributeOldValue: true });
        }
    });

    window.meshwrightPanel = { reveal };
})();
