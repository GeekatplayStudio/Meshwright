/*
 * Pick the right filament, in Before you print: what matters most for the part, the
 * material that answers it, and the ways into the filament and resin guide (knowledge.js),
 * which was only behind ? (Help). For a printer in My printers it shows the spools loaded,
 * so the colours at hand are seen before the model is coloured.
 *
 * It reads only. The short answers name a kind in engine/data/knowledge/types.json and say
 * no more than its page does (tests/test_pickfilament_logic.cjs checks each one exists).
 *
 * Exposes window.meshwrightPickFilament = { logic }.
 */
(function () {
    'use strict';

    // [what the person wants, the kind of material, its name, what to know before buying it]
    const FILAMENT = [
        ['Easy to print, for looks', 'pla', 'PLA', 'The widest choice of colours. Softens in a hot car.'],
        ['A useful part that takes knocks', 'petg', 'PETG', 'Tougher than PLA and almost as easy.'],
        ['Outdoors, in sun and rain', 'asa', 'ASA', 'Keeps its colour and strength outside.'],
        ['Good in heat', 'abs', 'ABS', 'Tough. Needs a closed, warm printer and fresh air.'],
        ['Bends like rubber', 'tpu-95a', 'TPU 95A', 'The place to start with flexible parts.'],
    ];
    const RESIN = [
        ['Sharp detail, for display', 'resin-standard', 'Standard resin', 'Smooth, hard and brittle.'],
        ['Takes knocks better', 'resin-abs', 'ABS-like resin', 'Less brittle than standard resin.'],
        ['A part that works', 'resin-tough', 'Tough resin', 'Bends before it breaks.'],
        ['Bends like rubber', 'resin-flex', 'Flexible resin', 'Like a firm rubber sole.'],
        ['Easier cleaning', 'resin-water', 'Water-washable resin', 'Washes off in water instead of alcohol.'],
        ['Jewellery to cast in metal', 'resin-cast', 'Castable resin', 'Burns away cleanly.'],
    ];
    const FINE = ['Small, with very fine detail', 'resin-standard', 'Standard resin', 'Needs a resin printer.'];
    /* An answer in the language in use: the English above is the guide's own names, which
       the tests check; the words shown come from the catalogue. Filament names stay. */
    const say = ([, kind, name], group) => {
        const id = group === 'fine' ? 'pick.fine' : `pick.${group}.${kind.replace(/-/g, '_')}`;
        return [window.t(`${id}.want`), kind, group === 'filament' ? name : window.t(`${id}.name`), window.t(`${id}.note`)];
    };

    const logic = {
        FILAMENT, RESIN, FINE,

        isResin: printer => !!printer && printer.technology === 'resin',

        /* The answers to offer: those the chosen printer can use, and for filament also
           the one that takes the other kind of printer. */
        needs(printer) {
            return logic.isResin(printer) ? RESIN.map(r => say(r, 'resin')) : [...FILAMENT.map(r => say(r, 'filament')), say(FINE, 'fine')];
        },

        title: printer => (logic.isResin(printer) ? window.t('pick.title_resin') : window.t('pick.title_filament')),

        /* The words under the spools, for the printer chosen and what is known of it. */
        spoolsHint(printer, spools) {
            if (!printer) return window.t('pick.spools_hint.none');
            if (spools.length) return window.t('pick.spools_hint.loaded');
            return printer.mine ? window.t('pick.spools_hint.empty')
                : window.t('pick.spools_hint.not_mine');
        },

        spoolsButton(printer, spools) {
            if (!printer) return window.t('pick.spools_button.choose');
            if (!printer.mine) return window.t('pick.spools_button.add_printer');
            return spools.length ? window.t('pick.spools_button.change') : window.t('pick.spools_button.add');
        },

        /* What a spool is called for someone who cannot see its colour. */
        spoolName(spool, number) {
            return window.t('pick.spool_name', { number, what: [spool.material, spool.name, String(spool.hex || '').toUpperCase()].filter(Boolean).join(' ') });
        },
    };

    if (typeof document === 'undefined') {           // the tests load only the logic
        window.meshwrightPickFilament = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    // The one shown to start with, that nobody has picked, is no answer to "your printer".
    const printerNow = () => {
        const p = window.meshwrightPrinter ? window.meshwrightPrinter.current() : null;
        return p && !p.guessed ? p : null;
    };
    const spoolsOf = printer => {
        const mine = printer && printer.mine && window.meshwrightMyPrinters ? window.meshwrightMyPrinters.entry(printer.id) : null;
        return (mine && Array.isArray(mine.spools) ? mine.spools : []).filter(s => /^#[0-9a-f]{6}$/i.test(s.hex || ''));
    };

    function render() {
        if (!$('cardFilament')) return;
        const printer = printerNow();
        $('pickTitle').textContent = logic.title(printer);
        $('pickPrinterName').textContent = printer ? printer.name : window.t('pick.no_printer');
        $('pickPrinterName').title = $('pickPrinterName').textContent;
        $('btnPickPrinter').textContent = printer ? window.t('common.change_printer') : window.t('pick.choose_printer');
        $('pickNeeds').innerHTML = logic.needs(printer).map(([want, kind, name, note]) =>
            `<button type="button" data-pick="${text(kind)}" title="${text(window.t('pick.open_in_guide', { name }))}">`
            + `<span>${text(want)}</span><strong>${text(name)}</strong><small>${text(note)}</small></button>`).join('');

        const spools = spoolsOf(printer);
        $('pickSpools').classList.toggle('hidden', logic.isResin(printer));
        $('pickSpoolList').classList.toggle('hidden', !spools.length);
        $('pickSpoolList').innerHTML = spools.map((s, i) => {
            const name = text(logic.spoolName(s, i + 1));
            return `<i role="listitem" style="background:${text(s.hex)}" title="${name}" aria-label="${name}"></i>`;
        }).join('');
        $('pickSpoolsHint').textContent = logic.spoolsHint(printer, spools);
        $('btnPickSpools').textContent = logic.spoolsButton(printer, spools);
        $('btnPickColours').classList.toggle('hidden', !spools.length);
    }

    function changeSpools() {
        const printer = printerNow();
        if (!printer) window.meshwrightPrinter.goTo();
        else if (printer.mine) window.meshwrightMyPrinters.edit(printer.id);
        else window.meshwrightMyPrinters.add();
    }

    /* Colour printing, at "Only use filaments I own", where the spools are put in with one click. */
    function toColours() {
        const reduce = document.querySelector('input[name="colourWay"][value="filaments"]');
        if (reduce && !reduce.checked) reduce.click();
        const fold = $('colourOwnedFold');
        if (window.meshwrightPanel) window.meshwrightPanel.reveal(fold);
        fold.open = true;
        fold.scrollIntoView({ behavior: 'smooth', block: 'center' });
        fold.querySelector('summary').focus({ preventScroll: true });
    }

    document.addEventListener('DOMContentLoaded', () => {
        if (!$('cardFilament')) return;
        const guide = where => window.meshwrightKnowledge.open(where);
        $('pickNeeds').addEventListener('click', e => {
            const b = e.target.closest('[data-pick]');
            if (b) guide({ view: 'guide', kind: b.dataset.pick });
        });
        $('btnPickFit').addEventListener('click', () => guide({ view: 'fit' }));
        $('btnPickGuide').addEventListener('click', () => guide({ view: 'guide' }));
        $('btnPickProducts').addEventListener('click', () => guide({ view: 'products' }));
        $('btnPickPrinter').addEventListener('click', () => window.meshwrightPrinter.goTo());
        $('btnPickSpools').addEventListener('click', changeSpools);
        $('btnPickColours').addEventListener('click', toColours);
        for (const type of ['meshwright:printer', 'meshwright:my-printers']) document.addEventListener(type, render);
        render();
    });

    window.meshwrightPickFilament = { logic };
})();
