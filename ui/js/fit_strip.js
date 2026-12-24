/*
 * Fit test strip, in the Cut card: one small print that has the same joint at several gaps,
 * each with its number, to find the gap that suits a printer (the engine's fit_strip and
 * fit_strip_answer).
 *
 * The strip opens as a model in a tab of its own, so saving it and opening it in the slicer
 * are what they are for any model; the tab it was asked for from stays as it was. The person
 * prints it, tries each joint, and presses the number that fits best. The engine keeps that
 * gap for that joint on that printer, and the cuts in Draw cuts that leave the gap to it are
 * looked at again.
 *
 * A print takes hours, so what was made is remembered with the window's other small things
 * (localStorage): for which printer and joint, its gaps, when, and what was answered. A strip
 * belongs to one printer and one joint, and is only ever shown, and answered, for those.
 * Two windows share that memory: each change is made to what is there at that moment.
 *
 * The printer is the one chosen in Print check. The words and the rules are in `logic`, apart
 * from the page (tests/test_fit_strip_logic.cjs).
 *
 * Exposes window.meshwrightFitStrip = { logic, open }.
 */
(function () {
    'use strict';

    const REMEMBER = 'meshwright.fit-strip';
    const KEEP_MAX = 40;        // strips remembered: the newest ones
    const STEPS_MAX = 20, SAID_MAX = 12;
    const LOOSE = 'all loose', TIGHT = 'all tight';
    const t = (key, params) => window.t(key, params);
    // As fit_strip names them. `best`: how to tell which one it is, in the hand. `one`: the
    // joint after "the strip for the…" (in Russian the form that follows «для»). Getters, so
    // they are said in the language in use whenever they are read.
    const PUSH = () => t('strip.best_push');
    const CLICK = () => t('strip.best_click');
    const JOINTS = {
        tab: { get label() { return t('strip.joint_tab'); }, get one() { return t('strip.one_tab'); }, get best() { return PUSH(); } },
        pin: { get label() { return t('strip.joint_pin'); }, get one() { return t('strip.one_pin'); }, get best() { return PUSH(); } },
        dowel: { get label() { return t('strip.joint_dowel'); }, get one() { return t('strip.one_dowel'); }, get best() { return PUSH(); } },
        snap: { get label() { return t('strip.joint_snap'); }, get one() { return t('strip.one_snap'); }, get best() { return CLICK(); } },
        ball: { get label() { return t('strip.joint_ball'); }, get one() { return t('strip.one_ball'); }, get best() { return CLICK(); } },
        posable_hold: { get label() { return t('strip.joint_posable_hold'); }, get one() { return t('strip.one_posable_hold'); },
            get best() { return t('strip.best_posable_hold'); } },
        posable_free: { get label() { return t('strip.joint_posable_free'); }, get one() { return t('strip.one_posable_free'); },
            get best() { return t('strip.best_posable_free'); } },
    };
    const KINDS = Object.keys(JOINTS);
    const MONTHS = () => [t('strip.month_1'), t('strip.month_2'), t('strip.month_3'), t('strip.month_4'),
        t('strip.month_5'), t('strip.month_6'), t('strip.month_7'), t('strip.month_8'), t('strip.month_9'),
        t('strip.month_10'), t('strip.month_11'), t('strip.month_12')];
    /* logic.num as the person reads it, with the language's own decimal mark. */
    const shown = v => logic.num(v).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1));

    const words = s => (typeof s === 'string' ? s.trim() : '');
    const length = v => typeof v === 'number' && Number.isFinite(v) && v >= 0;
    const lines = v => (Array.isArray(v) ? v : []).map(words).filter(Boolean).slice(0, SAID_MAX);
    const gaps = v => Array.isArray(v) && v.length > 0 && v.length <= STEPS_MAX && v.every(length);

    const logic = {
        JOINTS, KINDS, LOOSE, TIGHT, KEEP_MAX,

        /* A gap as people read it: "0.2", "0.15"; never "0.150". */
        num(v) { return String(Math.round(Number(v) * 1000) / 1000); },

        key(printerId, kind) { return JSON.stringify([printerId, kind]); },

        /* ---------------- what is remembered ---------------- */

        /* What localStorage holds, as {kind, strips}; whatever is not a strip is left out. */
        read(text) {
            let raw = null;
            try { raw = JSON.parse(text || 'null'); } catch { /* not ours: start afresh */ }
            const out = { kind: KINDS[0], strips: {} };
            if (!raw || typeof raw !== 'object') return out;
            if (KINDS.includes(raw.kind)) out.kind = raw.kind;
            for (const s of Array.isArray(raw.strips) ? raw.strips : []) {
                if (!s || !KINDS.includes(s.kind) || !words(s.printer) || !gaps(s.steps) || !(Number(s.made) > 0)) continue;
                out.strips[logic.key(s.printer, s.kind)] = {
                    kind: s.kind, printer: s.printer, name: words(s.name), steps: s.steps.slice(), made: Number(s.made),
                    centre: length(s.centre) ? s.centre : null, gap: length(s.gap) ? s.gap : null,
                    answer: logic.isAnswer(s.answer, s.steps.length) ? s.answer : null,
                    message: words(s.message), next: gaps(s.next) ? s.next.slice() : null,
                    how: words(s.how), notes: lines(s.notes), warnings: lines(s.warnings),
                };
            }
            return out;
        },

        write(kept) {
            const strips = Object.values(kept.strips).sort((a, b) => b.made - a.made).slice(0, KEEP_MAX);
            return JSON.stringify({ kind: kept.kind, strips });
        },

        isAnswer(answer, count) {
            return answer === LOOSE || answer === TIGHT || (Number.isInteger(answer) && answer >= 1 && answer <= count);
        },

        /* The strip for this printer and this joint, or null: never another printer's. */
        stripFor(kept, printerId, kind) {
            const s = printerId ? kept.strips[logic.key(printerId, kind)] : null;
            return s && s.printer === printerId && s.kind === kind ? s : null;
        },

        /* A strip just made, from fit_strip's answer. */
        made(res, { kind, printer, centre, now }) {
            return {
                kind, printer: printer.id, name: words(res.printer) || printer.name, steps: res.steps.slice(), made: now,
                centre: length(centre) ? centre : null, gap: length(res.current_mm) ? res.current_mm : null,
                answer: null, message: '', next: null,
                // `how`: what to do once it is printed, said by the engine apart from "print it", in
                // whatever language it speaks (an answer without one: its whole message).
                how: words(res.how) || words(res.message), notes: lines(res.notes), warnings: lines(res.warnings),
            };
        },

        /* The same strip with what was said about it, from fit_strip_answer. */
        answered(strip, answer, res) {
            return { ...strip, answer, gap: length(res.clearance_mm) ? res.clearance_mm : strip.gap,
                next: gaps(res.next_steps) ? res.next_steps.slice() : null,
                message: words(res.said) || words(res.message) || logic.fallback(strip, answer, res) };
        },

        /* What the engine says of an answer, without what "fits best" means: that stood above the
           numbers when they were pressed. The engine says it that way itself (`said`, kept as the
           message); this trims an English message kept before it did. */
        answerSaid(message) {
            return words(message).replace(/\s*Fits best means .+?\.(?=\s|$)/, '').replace(/( mm) and choose .+?\.(?=\s|$)/, '$1.').trim();
        },

        /* What to do with the printed strip: the engine's own words, from what the strip has on it
           (that it is to be printed is said above), or, for a strip made before they were kept, ours.
           `how` is the engine's field for exactly that, in any language; the pattern only trims the
           English message a strip kept from before the field existed holds in its place. */
        howTo(strip) { return strip.how.replace(/^Print .+?\. (?=It has )/, '') || t('strip.try_each', { best: JOINTS[strip.kind].best }); },

        /* What to know about printing it. One peg for all the holes is already in `how`: the engine's
           own sentence for it, from the catalogue both share, so in any language. */
        printNotes(strip) { return strip.notes.filter(n => !(strip.how && n === t('engine.fit_strip.one_peg'))); },

        fallback(strip, answer, res) {
            if (length(res.clearance_mm)) {
                return t('strip.gap_now_for', { mm: shown(res.clearance_mm), joint: JOINTS[strip.kind].one });
            }
            return gaps(res.next_steps) ? t('strip.none_suits') : t('strip.answer_kept');
        },

        /* What fit_strip is to put in the middle: the middle of the gaps to try next; those of the
           same strip again; or null, round the gap used now. */
        centreFor(strip) {
            if (!strip) return null;
            if (strip.answer === null) return strip.centre;
            if (!strip.next) return null;
            const s = strip.next.slice().sort((a, b) => a - b), n = s.length;
            return Math.round((s[(n - 1) >> 1] + s[n >> 1]) / 2 * 1000) / 1000;
        },

        /* ---------------- what is said ---------------- */

        /* "today at 14:05", "yesterday at 09:10", "on 12 December at 18:30". */
        when(made, now) {
            const a = new Date(made), b = new Date(now);
            const at = `${String(a.getHours()).padStart(2, '0')}:${String(a.getMinutes()).padStart(2, '0')}`;
            const day = d => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
            const days = Math.round((day(b) - day(a)) / 86400000);
            if (days === 0) return t('strip.today_at', { at });
            if (days === 1) return t('strip.yesterday_at', { at });
            const date = { day: a.getDate(), month: MONTHS()[a.getMonth()], year: a.getFullYear(), at };
            return a.getFullYear() === b.getFullYear() ? t('strip.on_day_at', date) : t('strip.on_day_year_at', date);
        },

        about(strip, now) {
            return t('strip.about', { joint: JOINTS[strip.kind].one, printer: strip.name || t('strip.this_printer'), when: logic.when(strip.made, now) });
        },

        /* The gap used now: what the engine says is in use (fit_strip_current), or, until it has said,
           what it said with the last strip or answer. */
        gapLine(strip, kind, inUse) {
            const joint = JOINTS[kind].one;
            if (inUse && length(inUse.mm)) {
                return inUse.remembered ? t('strip.gap_used_strip', { joint, mm: shown(inUse.mm) })
                    : t('strip.gap_used_usual', { joint, mm: shown(inUse.mm) });
            }
            return strip && strip.gap !== null ? t('strip.gap_used', { joint, mm: shown(strip.gap) })
                : t('strip.gap_used_none', { joint });
        },

        numbers(strip) { return strip.steps.map((mm, i) => ({ answer: i + 1, gap: t('strip.gap_mm', { mm: shown(mm) }) })); },

        answerWords(strip) {
            if (strip.answer === LOOSE) return t('strip.said_loose');
            if (strip.answer === TIGHT) return t('strip.said_tight');
            return t('strip.said_number', { n: strip.answer, mm: shown(strip.steps[strip.answer - 1]) });
        },

        makeLabel(strip) {
            return !strip ? t('strip.make') : strip.answer === null ? t('strip.make_again') : t('strip.make_another');
        },

        openedLine(file) {
            const name = words(file).split(/[\\/]/).pop();
            return name ? t('strip.opened_named', { name }) : t('strip.opened');
        },

        /* Strips not answered yet, other than the one shown: the newest first, three at most.
           {kind, here, text}; `here`: for the printer chosen now. `listed`: the printers there are to
           choose; a strip for one that has gone could never be answered, so it is left out. */
        others(kept, printerId, kind, now, listed = null) {
            return Object.values(kept.strips).filter(s => s.answer === null && !(s.printer === printerId && s.kind === kind))
                .filter(s => !listed || !listed.length || s.printer === printerId || listed.includes(s.printer))
                .sort((a, b) => b.made - a.made).slice(0, 3)
                .map(s => ({ kind: s.kind, here: s.printer === printerId,
                    text: t('strip.also_waiting', { joint: JOINTS[s.kind].one, printer: s.name || t('strip.another_printer'), when: logic.when(s.made, now) })
                        + (s.printer === printerId ? '' : ' ' + t('strip.choose_that_printer')) }));
        },
    };

    if (typeof document === 'undefined') {
        window.meshwrightFitStrip = { logic };
        return;
    }

    /* ------------------------------------------------------------------ the page */
    const $ = id => document.getElementById(id);
    const app = () => window.meshwright || {};
    const bridge = name => {
        const api = window.pywebview && window.pywebview.api;
        return api && typeof api[name] === 'function' ? (...args) => api[name](...args) : null;
    };
    const printerNow = () => {
        const p = window.meshwrightPrinter && window.meshwrightPrinter.current ? window.meshwrightPrinter.current() : null;
        return p && p.id ? p : null;
    };
    const MISSING = () => t('strip.missing');

    let kept = logic.read(null);
    let busy = '';              // 'make' or 'answer'
    let message = '', error = '';   // about the printer and joint in `saidFor`
    let saidFor = '';
    let asking = false;         // Change my answer: the numbers are back
    let inUse = { printer: '', gaps: {} };   // what the engine uses for this printer now, by joint

    const here = () => { const p = printerNow(); return logic.key(p ? p.id : '', kept.kind); };
    const current = () => { const p = printerNow(); return logic.stripFor(kept, p && p.id, kept.kind); };

    const stored = () => { try { return localStorage.getItem(REMEMBER); } catch { return null; } };

    /* Keeps the joint chosen, and the strip under `key` when that is what changed. Read again
       first: another window may have kept strips of its own since. */
    function save(key) {
        const now = stored();
        if (now !== null) {
            const there = logic.read(now);
            if (key) there.strips[key] = kept.strips[key];
            kept = { kind: kept.kind, strips: there.strips };
        }
        try { localStorage.setItem(REMEMBER, logic.write(kept)); } catch { /* a preference, not a requirement */ }
    }

    /* Asked when the printer changes, the section is opened or an answer is given. Nothing waits for it. */
    async function askInUse() {
        const fn = bridge('fit_strip_current'), p = printerNow();
        if (!fn || !p || !$('stripFold').open) return;
        try {
            const res = await fn(p.id), now = printerNow();
            if (!res || !res.success || !now || now.id !== p.id) return;
            inUse = { printer: p.id, gaps: res.clearances || {} };
            render();
        } catch { /* the line says what it knew */ }
    }

    function putText(node, text) { if (node.textContent !== text) node.textContent = text; }

    function say(text, wrong) {
        message = wrong ? '' : text;
        error = wrong ? text : '';
        saidFor = here();
    }

    function render() {
        if (!$('stripFold')) return;
        // Another printer or another joint: what was said is not about it.
        if (saidFor !== here()) { message = error = ''; asking = false; saidFor = here(); }
        const printer = printerNow(), strip = current(), now = Date.now();
        const ready = !!bridge('fit_strip') && !!bridge('fit_strip_answer');
        const hasApi = !!(window.pywebview && window.pywebview.api);

        $('stripKind').value = kept.kind;
        $('stripKind').disabled = !!busy;
        putText($('stripPrinter'), printer ? t('strip.for_printer', { printer: printer.name }) : t('strip.no_printer'));
        putText($('btnStripPrinter'), printer ? t('common.change_printer') : t('strip.choose_printer'));
        putText($('stripGap'), printer ? logic.gapLine(strip, kept.kind, inUse.printer === printer.id ? inUse.gaps[kept.kind] : null) : t('strip.choose_printer_first'));

        const used = printer && inUse.printer === printer.id ? inUse.gaps[kept.kind] : null;
        $('btnStripUsual').classList.toggle('hidden', !used || !used.remembered || !ready);
        $('btnStripUsual').disabled = !!busy;

        const next = !!strip && strip.answer !== null && !!strip.next && !asking;
        const make = $('btnStripMake');
        make.disabled = !printer || !ready || !!busy;
        make.classList.toggle('hidden', next || asking);
        make.classList.toggle('btn-primary', !strip);
        putText(make, busy === 'make' ? t('strip.making') : logic.makeLabel(strip));
        putText($('stripState'), message || (hasApi && !ready ? MISSING() : ''));
        putText($('stripError'), error);
        $('stripError').classList.toggle('hidden', !error);

        $('stripAnswer').classList.toggle('hidden', !strip);
        if (strip) renderAnswer(strip, next, now);
        renderPrint(strip);
        renderOthers(printer, now);
    }

    /* Before it is printed: what the engine warns of, clearly, and what to know, small. */
    function renderPrint(strip) {
        const box = $('stripPrint'), waits = !!strip && strip.answer === null;
        const warnings = waits ? strip.warnings : [], notes = waits ? logic.printNotes(strip) : [];
        const sign = JSON.stringify([warnings, notes]);
        box.classList.toggle('hidden', !warnings.length && !notes.length);
        if (box.dataset.sign === sign) return;
        box.dataset.sign = sign;
        const html = s => s.replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
        box.innerHTML = warnings.map(w => `<div class="print-doubt cut-result-note"><strong>${html(t('strip.check_this'))} </strong>${html(w)}</div>`).join('')
            + (notes.length ? `<ul aria-label="${html(t('strip.printing_aria'))}">${notes.map(n => `<li>${html(n)}</li>`).join('')}</ul>` : '');
    }

    function renderAnswer(strip, next, now) {
        const ask = strip.answer === null || asking;
        putText($('stripAnswerTitle'), ask ? t('strip.printed_it') : t('strip.your_answer'));
        putText($('stripAbout'), logic.about(strip, now));
        $('stripAsk').classList.toggle('hidden', !ask);
        $('stripSaid').classList.toggle('hidden', ask);
        putText($('stripWhich'), logic.howTo(strip));
        const list = $('stripNumbers'), sign = JSON.stringify(strip.steps);
        if (list.dataset.sign !== sign) {
            list.dataset.sign = sign;
            list.innerHTML = logic.numbers(strip).map(n => `<button type="button" class="btn" data-answer="${n.answer}" aria-label="${t('strip.number_aria', { n: n.answer, gap: n.gap })}">`
                + `<strong>${n.answer}</strong><span>${n.gap}</span></button>`).join('');
        }
        $('stripAsk').querySelectorAll('button[data-answer]').forEach(b => {
            b.disabled = !!busy;
            b.setAttribute('aria-pressed', strip.answer !== null && b.dataset.answer === String(strip.answer) ? 'true' : 'false');
        });
        if (ask) return;
        putText($('stripMessage'), `${logic.answerWords(strip)} ${logic.answerSaid(strip.message)}`);
        $('btnStripNext').classList.toggle('hidden', !next);
        $('btnStripNext').disabled = !!busy || !bridge('fit_strip');
        putText($('btnStripNext'), busy === 'make' ? t('strip.making') : t('strip.make_next'));
        $('btnStripAgain').disabled = !!busy;
    }

    function renderOthers(printer, now) {
        const list = $('stripOthers');
        const all = window.meshwrightPrinter && window.meshwrightPrinter.machines ? window.meshwrightPrinter.machines() : [];
        const rows = logic.others(kept, printer ? printer.id : '', kept.kind, now, all.map(m => m.id));
        const sign = JSON.stringify(rows);
        list.classList.toggle('hidden', !rows.length);
        if (list.dataset.sign === sign) return;
        list.dataset.sign = sign;
        list.textContent = '';
        for (const row of rows) {
            const li = document.createElement('li');
            li.textContent = row.text;
            if (row.here) {
                const b = document.createElement('button');
                b.type = 'button';
                b.className = 'link';
                b.dataset.kind = row.kind;
                b.textContent = t('strip.answer_it');
                li.append(' ', b);
            }
            list.append(li);
        }
    }

    /* ---------- making a strip ---------- */
    async function make() {
        const fn = bridge('fit_strip'), printer = printerNow(), kind = kept.kind;
        if (!fn || !printer || busy) return;
        // Not while a model pack or a batch has the view: nothing could be opened.
        const tabs = window.meshwrightTabs;
        if (tabs && tabs.explainLock && tabs.explainLock()) return;
        const centre = logic.centreFor(logic.stripFor(kept, printer.id, kind));
        busy = 'make';
        say('');
        render();
        // What went wrong is about this printer and joint: not shown if another is chosen by now.
        const fail = text => { if (here() === logic.key(printer.id, kind)) say(text, true); else if (app().setStatus) app().setStatus(text, 'error', 8000); };
        try {
            const res = await fn(kind, printer.id, centre);
            if (!res || !res.success || !gaps(res.steps) || !words(res.file)) {
                fail(words(res && res.error) || t('strip.make_failed'));
                return;
            }
            // A tab of its own whatever is on screen, and always in millimetres, whatever that model is made in.
            const opened = await app().load(res.file, 'incoming', { unit: 'mm' });
            if (!opened || !opened.opened) {
                fail(t('strip.open_failed', { error: words(opened && opened.error) || t('strip.try_again') }));
                return;
            }
            // A printer that was only a guess is theirs now: they made a strip for it.
            const p = printerNow();
            if (p && p.id === printer.id && p.guessed) window.meshwrightPrinter.choose(printer.id);
            kept.strips[logic.key(printer.id, kind)] = logic.made(res, { kind, printer, centre, now: Date.now() });
            asking = false;
            save(logic.key(printer.id, kind));
            if (here() === logic.key(printer.id, kind)) say(logic.openedLine(res.file));
        } catch (e) {
            fail(t('strip.make_error', { error: e && e.message ? e.message : e }));
        } finally {
            busy = '';
            render();
        }
    }

    /* The cuts use the gap kept: what they show of it is looked at again. */
    function gapsChanged(kind) {
        for (const card of [window.meshwrightDrawCuts, window.meshwrightCut]) if (card && card.gapsChanged) card.gapsChanged(kind);
    }

    /* ---------- the usual gap again ---------- */
    /* Forgets the gap kept for this joint on this printer. The strip keeps its answer, so the
       number can be pressed again. */
    async function usual() {
        const fn = bridge('fit_strip_answer'), printer = printerNow(), kind = kept.kind;
        if (!fn || !printer || busy) return;
        busy = 'answer';
        say('');
        render();
        const key = logic.key(printer.id, kind);
        let text = '', wrong = '';
        try {
            const res = await fn(kind, printer.id, [], 'usual');
            if (res && res.success) {
                text = words(res.message);
                if (kept.strips[key]) {
                    kept.strips[key].gap = length(res.clearance_mm) ? res.clearance_mm : null;
                    if (here() === key) asking = true;
                    save(key);
                }
                inUse = { printer: '', gaps: {} };
                askInUse();
                gapsChanged(kind);
            } else wrong = words(res && res.error) || t('strip.gap_failed');
        } catch (e) {
            wrong = t('strip.gap_error', { error: e && e.message ? e.message : e });
        } finally {
            busy = '';
            if (here() === key) say(wrong || text, !!wrong);
            render();
        }
        if (document.activeElement === document.body) $('stripKind').focus({ preventScroll: true });
    }

    /* ---------- which one fitted ---------- */
    async function answer(said) {
        const fn = bridge('fit_strip_answer'), strip = current();
        if (!fn || !strip || busy || !logic.isAnswer(said, strip.steps.length)) return;
        busy = 'answer';
        say('');
        render();
        const key = logic.key(strip.printer, strip.kind);
        let wrong = '';
        try {
            const res = await fn(strip.kind, strip.printer, strip.steps, said);
            if (res && res.success) {
                kept.strips[key] = logic.answered(strip, said, res);
                if (here() === key) asking = false;
                save(key);
                inUse = { printer: '', gaps: {} };
                askInUse();
                if (length(res.clearance_mm)) gapsChanged(strip.kind);
            } else wrong = words(res && res.error) || t('strip.answer_failed');
        } catch (e) {
            wrong = t('strip.answer_error', { error: e && e.message ? e.message : e });
        } finally {
            busy = '';
            if (wrong) { if (here() === key) say(wrong, true); else if (app().setStatus) app().setStatus(wrong, 'error', 8000); }
            render();
        }
        if (!wrong && here() === key && document.activeElement === document.body) {
            const to = $(kept.strips[key].next ? 'btnStripNext' : 'btnStripAgain');
            to.focus({ preventScroll: true });
        }
    }

    function choose(kind) {
        if (busy || !KINDS.includes(kind)) return;
        kept.kind = kind;
        save();
        render();
    }

    /* From a joint in Draw cuts: this section opened, with that joint chosen. */
    function open(kind) {
        if (!$('stripFold')) return;
        choose(kind);
        if ($('cutFold')) $('cutFold').open = true;
        $('stripFold').open = true;
        render();
        $('stripFold').scrollIntoView({ behavior: 'smooth', block: 'start' });
        $('stripKind').focus({ preventScroll: true });
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        if (!$('stripFold')) return;
        kept = logic.read(stored());
        $('stripKind').innerHTML = KINDS.map(k => `<option value="${k}">${JOINTS[k].label}</option>`).join('');
        $('stripKind').addEventListener('change', () => choose($('stripKind').value));
        $('btnStripPrinter').addEventListener('click', () => {
            if (window.meshwrightPrinter && window.meshwrightPrinter.goTo) window.meshwrightPrinter.goTo();
        });
        $('btnStripMake').addEventListener('click', make);
        $('btnStripNext').addEventListener('click', make);
        $('btnStripUsual').addEventListener('click', usual);
        $('btnStripAgain').addEventListener('click', () => {
            asking = true;
            say('');
            render();
            const first = $('stripNumbers').querySelector('button');
            if (first) first.focus({ preventScroll: true });
        });
        $('stripAsk').addEventListener('click', e => {
            const b = e.target.closest('button[data-answer]');
            if (b) answer(b.dataset.answer === LOOSE || b.dataset.answer === TIGHT ? b.dataset.answer : Number(b.dataset.answer));
        });
        $('stripOthers').addEventListener('click', e => {
            const b = e.target.closest('button[data-kind]');
            if (!b) return;
            choose(b.dataset.kind);
            $('stripKind').focus({ preventScroll: true });
        });
        // "Today" is a moving thing: said afresh whenever it is looked at.
        const look = () => { render(); askInUse(); };
        $('stripFold').addEventListener('toggle', look);
        document.addEventListener('meshwright:printer', look);
        document.addEventListener('meshwright:printer-list', render);
        // Another window kept something: its strips are there to answer here too.
        window.addEventListener('storage', e => {
            if (e.key !== REMEMBER) return;
            kept = { kind: kept.kind, strips: logic.read(e.newValue).strips };
            render();
        });
        window.addEventListener('pywebviewready', look);
        render();
    });

    window.meshwrightFitStrip = { logic, open };
})();
