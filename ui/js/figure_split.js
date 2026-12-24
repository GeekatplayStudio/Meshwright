/*
 * Split a figure, in the Cut card: a character cut into its body, head, arms and legs,
 * each with a join so the figure goes back together (engine/split_service.py, through
 * figure_cuts and split_figure).
 *
 * "Find the head, arms and legs" asks the engine where to cut (figure_cuts, about a
 * second, nothing changed). Each place it finds is a row: ticked, its name ("Arm
 * (left)", left as seen from the front), about how thick the limb is there, the join
 * (the engine suggests a ball for the head and arms, pins for the legs), and Show, which
 * puts the Cut card's see-through sheet where that cut goes and marks the limb it goes
 * through. "Split into N parts" makes every ticked cut in one step (split_figure); one
 * Undo takes them all back.
 *
 * The list belongs to the model it was found on: another state of the model (any edit,
 * Undo, a tab shown) drops it, so it is never applied to a different shape. The rows are
 * built once per find and changed in place after, so a click is never lost to a rebuild.
 *
 * The sheet is the Cut card's (viewer.showCutPlane). While a cut is shown here, cut.js
 * leaves the sheet alone (it asks `showing`), and gets it back through
 * meshwrightCut.place once the cut shown here is cleared.
 *
 * The words and the rules are in `logic`, apart from the page, so they can be tested
 * (tests/test_figure_split_logic.cjs).
 *
 * Exposes window.meshwrightFigureSplit = { logic, showing, leave }.
 */
(function () {
    'use strict';

    // The words are read when they are said (getters and functions), so they come in the
    // language in use, which the engine may only have said after this script ran.
    const t = (key, params) => window.t(key, params);
    // The joins, in the order the box lists them, and what each is called there.
    const JOINS = ['none', 'pin', 'snap', 'ball', 'posable', 'dowel'];
    const JOIN_LABEL = {
        get none() { return t('cut.join.none'); }, get pin() { return t('cut.join.pin'); },
        get snap() { return t('figure.join.snap'); }, get ball() { return t('figure.join.ball'); },
        get posable() { return t('figure.join.posable'); }, get dowel() { return t('cut.join.dowel'); },
    };
    // What one of each is called in a sentence: with a size, and on its own.
    const BALL = {
        ball: mm => (mm ? t('figure.ball_sized', { mm }) : t('figure.ball')),
        posable: mm => (mm ? t('figure.posable_sized', { mm }) : t('figure.posable')),
    };
    // "2 pins", and "pins" when the engine did not say how many.
    const COUNTED = {
        pin: n => (n > 0 ? t('figure.count_pin', { count: n }) : t('figure.pins')),
        snap: n => (n > 0 ? t('figure.count_snap', { count: n }) : t('figure.snaps')),
        dowel: n => (n > 0 ? t('figure.count_dowel', { count: n }) : t('figure.dowels')),
    };
    // How to put the parts together, once per kind of join made.
    const HOW = {
        get ball() { return t('figure.how.ball'); },
        get posable() { return t('figure.how.posable'); },
        get snap() { return t('figure.how.snap'); },
        get pin() { return t('figure.how.pin'); },
        get dowel() { return t('figure.how.dowel'); },
        get none() { return t('figure.how.none'); },
    };
    const UNITS = ['mm', 'cm', 'in'];
    const UNDO = () => t('figure.undo');
    const PRINTERS = () => t('figure.printers');
    const NOTHING = () => t('figure.nothing');
    const FAILED_FIND = () => t('figure.failed_find');
    const FAILED_SPLIT = () => t('figure.failed_split');
    /* logic.mm as the person reads it, with the language's own decimal mark. */
    const shownMm = v => logic.mm(v).replace('.', window.meshwrightI18n.number(1.5, 1).charAt(1));

    const finite3 = v => Array.isArray(v) && v.length === 3 && v.every(x => Number.isFinite(Number(x)));

    const logic = {
        JOINS, JOIN_LABEL,
        get UNDO() { return UNDO(); },
        get PRINTERS() { return PRINTERS(); },
        get NOTHING() { return NOTHING(); },

        /* A length as people read it: "1.2", "12", "0.05"; never "1.20" or "6.0". */
        mm(value) {
            const v = Number(value);
            if (!Number.isFinite(v)) return '?';
            const a = Math.abs(v);
            const text = a > 0 && a < 0.1 ? v.toFixed(2) : v.toFixed(1);
            return text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '');
        },

        /* How thick the limb is where it is cut: "about 12 mm across", "about 4.5 mm
           across"; '' when the engine did not say. */
        across(diameter) {
            const v = Number(diameter);
            if (!(v > 0) || !Number.isFinite(v)) return '';
            return t('figure.across', { mm: v >= 10 ? Math.round(v) : shownMm(v) });
        },

        /* A join the engine takes; anything else is none. */
        joinOf(value) {
            const j = String(value == null ? '' : value).toLowerCase();
            return JOINS.includes(j) ? j : 'none';
        },

        /* What each join box lists: [{value, label}], None first. */
        joinOptions() {
            return JOINS.map(value => ({ value, label: JOIN_LABEL[value] }));
        },

        /* The rows for a figure_cuts answer, in the diagnostics shape every finding has
           ({id, severity, title, detail, count, location}), plus what the cut needs.
           A cut without a direction or a point is left out: it could not be made. */
        rows(res) {
            const cuts = res && Array.isArray(res.cuts) ? res.cuts : [];
            const out = [];
            cuts.forEach((c, i) => {
                if (!c || !finite3(c.normal) || !finite3(c.at)) return;
                const normal = c.normal.map(Number), at = c.at.map(Number);
                if (!(Math.hypot(...normal) > 0)) return;
                const name = String(c.name || t('figure.part_n', { n: out.length + 1 }));
                const detail = logic.across(c.diameter_mm);
                const join = logic.joinOf(c.joint);
                out.push({
                    id: `figure-cut-${i}`, severity: 'info', title: name, detail, count: 1,
                    location: { points: [at] },
                    name, kind: String(c.kind || ''), side: String(c.side || ''), normal, at,
                    offset: Number.isFinite(Number(c.offset_mm)) ? Number(c.offset_mm) : null,
                    join, suggested: join, ticked: true,
                });
            });
            return out;
        },

        /* What a figure_cuts answer means for the card: {rows, message, kind}. `kind` is
           'error' (it did not work), 'note' (nothing found) or '' (a list to show; `message` then
           says what was left out of it, or is empty). */
        found(res) {
            if (!res || typeof res !== 'object') return { rows: [], message: FAILED_FIND(), kind: 'error' };
            if (!res.success) return { rows: [], message: String(res.error || '').trim() || FAILED_FIND(), kind: 'error' };
            const rows = logic.rows(res);
            if (!rows.length) return { rows: [], message: String(res.note || '').trim() || NOTHING(), kind: 'note' };
            return { rows, message: String(res.note || '').trim(), kind: '' };
        },

        /* The status line once the places are found. */
        foundLine(count) {
            const n = Math.max(0, Math.round(Number(count) || 0));
            if (n === 1) return t('figure.found_one');
            return t('figure.found_many', { count: n });
        },

        /* How many rows are ticked. */
        ticked(rows) {
            return (Array.isArray(rows) ? rows : []).filter(r => r && r.ticked).length;
        },

        /* The Split button: "Split into 3 parts" (the cuts ticked and the body). */
        buttonLabel(ticked) {
            const n = Math.max(0, Math.round(Number(ticked) || 0));
            return n > 0 ? t('figure.split_into', { count: n + 1 }) : t('figure.split_parts');
        },

        /* Whether Split can be pressed. */
        canSplit({ hasModel = false, hasBridge = false, busy = false, ticked = 0 } = {}) {
            return !!hasModel && !!hasBridge && !busy && Number(ticked) > 0;
        },

        /* What to say while Split cannot be pressed for want of a tick. */
        readyLine({ rows = null } = {}) {
            if (!Array.isArray(rows) || !rows.length) return '';
            return logic.ticked(rows) ? '' : t('figure.tick_one');
        },

        /* What split_figure is sent: the ticked cuts, the engine's own gap, the unit the
           model is made in (Export's "Model made in"), which sizes the joins. */
        args(rows, unit) {
            const cuts = (Array.isArray(rows) ? rows : []).filter(r => r && r.ticked).map(r => ({
                name: r.name, normal: r.normal.slice(), at: r.at.slice(), joint: logic.joinOf(r.join),
            }));
            return [cuts, null, UNITS.includes(unit) ? unit : 'mm'];
        },

        /* Two camera poses (viewer.viewPose) the same, to a hair: the camera was not moved
           in between. Either missing: not the same. */
        samePose(a, b) {
            if (!a || !b) return false;
            const close = (p, q) => Array.isArray(p) && Array.isArray(q) && p.length === 3 && q.length === 3
                && p.every((v, k) => Math.abs(Number(v) - Number(q[k])) <= 1e-6 * Math.max(1, Math.abs(Number(q[k]))));
            return close(a.position, b.position) && close(a.target, b.target);
        },

        /* Where the Cut card's sheet goes to show a row's cut: the plane through `at`,
           square to the normal, as viewer.showCutPlane takes it ({normal, low, offset}:
           the plane lies `offset` beyond `low` along the normal). null when it cannot. */
        plane(row) {
            if (!row || !finite3(row.normal) || !finite3(row.at)) return null;
            const n = row.normal.map(Number);
            const length = Math.hypot(...n);
            if (!(length > 0)) return null;
            const unit = n.map(v => v / length);
            const level = row.at.reduce((s, v, i) => s + Number(v) * unit[i], 0);
            const offset = Number.isFinite(Number(row.offset)) && row.offset !== null ? Number(row.offset) : 0;
            return { normal: unit, low: level - offset, offset };
        },

        /* What a row's text is, for the list: {name, detail}. */
        rowText(row) {
            return { name: String((row && row.name) || ''), detail: String((row && row.detail) || '') };
        },

        /* "1 pin", "2 snap pins". */
        count(n, word) {
            const v = Math.max(0, Math.round(Number(n) || 0));
            return `${v} ${word}${v === 1 ? '' : 's'}`;
        },

        /* The join made at one cut, after its name: "6 mm ball joint, tilts about 17°",
           "2 pins, 5 mm across", "no join: glue it on". */
        joinMade(cut) {
            const c = cut || {};
            const kind = logic.joinOf(c.joint);
            if (kind === 'none') return t('figure.no_join');
            if (kind === 'ball' || kind === 'posable') {
                const size = Number(c.ball_diameter_mm) > 0 ? c.ball_diameter_mm : c.diameter_mm;
                const ball = BALL[kind](Number(size) > 0 ? shownMm(size) : '');
                const least = Number(c.tilt && c.tilt.smallest_deg), most = Number(c.tilt && c.tilt.largest_deg);
                if (most > 0) {
                    const a = Math.round(least), b = Math.round(most);
                    return a === b ? t('figure.tilts_every_way', { ball, a }) : t('figure.tilts_range', { ball, a, b });
                }
                const tilt = Number(c.tilt_deg);
                return Number.isFinite(tilt) && tilt > 0 ? t('figure.tilts_about', { ball, deg: Math.round(tilt) }) : ball;
            }
            const n = Math.round(Number(c.count) || 0);
            const many = COUNTED[kind](n);
            const size = Number(c.diameter_mm) > 0 ? ', ' + t('figure.size_across', { mm: shownMm(c.diameter_mm) }) : '';
            return `${many}${size}${kind === 'dowel' ? ', ' + t('figure.beside_model') : ''}`;
        },

        /* What the split says: {status, lines, notes, kind}. Each cut's notes carry its
           name, so a note is never read as being about another cut. */
        summary(res) {
            const split = (res && res.split) || {};
            const cuts = Array.isArray(split.cuts) ? split.cuts : [];
            const parts = Math.round(Number(split.parts) || 0) || cuts.length + 1;
            const gap = Number(split.gap_mm);
            const status = t('figure.status', { count: parts });
            const lines = [Number.isFinite(gap) && gap > 0
                ? t('figure.split_moved', { count: parts, mm: shownMm(gap) })
                : t('figure.split_apart', { count: parts })];
            const kinds = [];
            const notes = [];
            for (const c of cuts) {
                const name = String((c && c.name) || t('figure.a_cut'));
                lines.push(`${name}: ${logic.joinMade(c)}`);
                const kind = logic.joinOf(c && c.joint);
                if (!kinds.includes(kind)) kinds.push(kind);
                for (const note of Array.isArray(c && c.notes) ? c.notes : []) {
                    if (typeof note === 'string' && note.trim()) notes.push(`${name}: ${note.trim()}`);
                }
            }
            for (const kind of ['ball', 'posable', 'snap', 'pin', 'dowel', 'none']) if (kinds.includes(kind)) lines.push(HOW[kind]);
            lines.push(UNDO());
            lines.push(PRINTERS());
            return { status, lines, notes, kind: notes.length ? 'warn' : 'ok' };
        },

        /* The status line after the split: one sentence, said for screen readers too. */
        doneLine(said) {
            return `${(said && said.status) || t('figure.split_done')} ${UNDO()}`;
        },

        /* What the list is about: the tab and the state of its model. */
        key(tab, badge) {
            return `${String(tab || '')}#${String(badge || '')}`;
        },
    };

    /* ================================================================ the section */
    if (typeof document === 'undefined') {
        window.meshwrightFigureSplit = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const MISSING = () => t('figure.missing');

    const text = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    const hasModel = () => !!app().hasModel;
    const unitNow = () => {
        const u = $('selUnit') ? $('selUnit').value : 'mm';
        return UNITS.includes(u) ? u : 'mm';
    };
    const tabNow = () => (window.meshwrightTabs && window.meshwrightTabs.active ? String(window.meshwrightTabs.active) : '');
    const modelKey = () => logic.key(tabNow(), $('stateBadge') ? $('stateBadge').textContent : '');

    let rows = null;           // the places found, for the model in `listKey`
    let listKey = '';
    let shown = -1;            // the row whose cut is on the sheet, or -1
    let busy = '';             // 'find' or 'split' while one is out
    let asked = 0;             // the latest find, so an older answer is dropped
    let saidFor = '';          // the model state the result and error are about
    let doneSaid = '';         // the status line after a split, while its result is shown
    let checking = false;      // the "Checking the split model" toast is up
    let poseBefore = null;     // the camera before Show framed a limb, to go back to
    let poseShown = null;      // the camera as Show left it: moved since, it is left alone

    /* ---------- the sheet and the mark ---------- */
    function pressShow(i, on) {
        const b = $('figureList').querySelector(`button[data-show="${i}"]`);
        if (!b) return;
        b.classList.toggle('active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
    }

    /* Clear the cut shown. `giveBack` hands the sheet back to the Cut card, which puts
       its own cut where it was (or nothing, when the card is shut). `restore` puts the
       camera back where it was before Show framed the limb (not when going straight on
       to another limb), unless it was moved since. */
    function clearShown(giveBack, restore = true) {
        if (shown < 0) return;
        const was = shown;
        shown = -1;
        const v = window.viewer;
        if (v && v.clearHighlight) v.clearHighlight();
        if (v && v.hideCutPlane) v.hideCutPlane();
        // Show framed the limb: put the camera back, unless it was moved since. (An orbit
        // still coasting when Show was pressed counts as moved: the camera is left be.)
        if (restore && v && poseBefore && v.viewPose && v.setViewPose
                && logic.samePose(v.viewPose(), poseShown)) v.setViewPose(poseBefore);
        if (restore) { poseBefore = null; poseShown = null; }
        pressShow(was, false);
        if (giveBack && window.meshwrightCut && window.meshwrightCut.place) window.meshwrightCut.place();
    }

    function toggleShown(i) {
        const row = rows && rows[i];
        const v = window.viewer;
        if (!row || !v || !v.showCutPlane) return;
        if (shown === i) { clearShown(true); return; }
        const plane = logic.plane(row);
        if (!plane) return;
        // From one limb straight to another: the camera to go back to is the one before the first.
        const pose = v.viewPose && (shown < 0 || !logic.samePose(v.viewPose(), poseShown)) ? v.viewPose() : poseBefore;
        clearShown(false, false);
        shown = i;
        // No onDrag: this sheet shows where the cut goes, it is not moved.
        v.showCutPlane({ normal: plane.normal, low: plane.low, offset: plane.offset, min: plane.offset, max: plane.offset });
        if (v.highlight) v.highlight(row.location);
        poseBefore = pose || null;
        poseShown = v.viewPose ? v.viewPose() : null;
        pressShow(i, true);
    }

    /* ---------- drawing ---------- */
    function say(line) {
        const node = $('figureState');
        // Written only when it changes: it is a live region, and saying it again is noise.
        if (node.textContent !== line) node.textContent = line;
    }

    function stateLine() {
        if (busy === 'find') return t('figure.finding');
        if (busy === 'split') return t('figure.splitting');
        if (!hasModel()) return t('figure.open_model');
        if (api() && (!bridge('figure_cuts') || !bridge('split_figure'))) return MISSING();
        return '';
    }

    function renderButtons() {
        const ready = hasModel() && !!bridge('figure_cuts');
        $('btnFigureFind').disabled = !ready || !!busy;
        $('btnFigureFind').textContent = busy === 'find' ? t('figure.finding_short') : t('figure.find');
        const n = logic.ticked(rows);
        $('btnFigureSplit').disabled = !logic.canSplit({ hasModel: hasModel(), hasBridge: !!bridge('split_figure'),
            busy: !!busy, ticked: n });
        $('btnFigureSplit').textContent = busy === 'split' ? t('figure.splitting_short') : logic.buttonLabel(n);
    }

    /* The list, built once per find. */
    function renderList() {
        const list = $('figureList');
        if (!rows || !rows.length) {
            list.innerHTML = '';
            $('figureBody').classList.add('hidden');
            return;
        }
        const options = logic.joinOptions();
        list.innerHTML = rows.map((r, i) => {
            const said = logic.rowText(r);
            const name = text(said.name);
            const words = { name: said.name };
            return `<li class="fs-row" data-i="${i}">`
                + '<div class="fs-head">'
                + `<label class="check fs-pick"><input type="checkbox" data-pick="${i}" checked aria-label="${text(t('figure.row.pick_aria', words))}">`
                + `<span class="fs-name">${name}</span></label>`
                + `<span class="fs-size">${text(said.detail)}</span>`
                + `<button type="button" class="btn small fs-show" data-show="${i}" aria-pressed="false" `
                + `aria-label="${text(t('figure.row.show_aria', words))}" `
                + `title="${text(t('figure.row.show_tip', words))}">${text(t('figure.row.show'))}</button></div>`
                + `<label class="fs-join"><span aria-hidden="true">${text(t('figure.row.join'))}</span>`
                + `<select data-join="${i}" aria-label="${text(t('figure.row.join_aria', words))}">`
                + options.map(o => `<option value="${o.value}"${o.value === r.join ? ' selected' : ''}>${text(o.label)}</option>`).join('')
                + '</select></label>'
                + '</li>';
        }).join('');
        $('figureBody').classList.remove('hidden');
    }

    /* After a tick or a join changes: in place, nothing rebuilt. */
    function renderPicks() {
        if (!busy) {
            const ready = logic.readyLine({ rows });
            const done = doneSaid && saidFor === modelKey() ? doneSaid : '';
            say(ready || (rows && rows.length ? logic.foundLine(rows.length) : done || stateLine()));
        }
        renderButtons();
    }

    /* ---------- errors and results ---------- */
    function clearError() {
        $('figureError').textContent = '';
        $('figureError').classList.add('hidden');
    }

    function showError(message) {
        $('figureError').textContent = message;
        $('figureError').classList.remove('hidden');
        saidFor = modelKey();
    }

    function clearResult() {
        doneSaid = '';
        $('figureResult').innerHTML = '';
        $('figureResult').classList.add('hidden');
    }

    function showResult(said) {
        const html = said.lines.map((line, i) => `<div class="cut-result-line${i === 0 ? '' : ' muted'}">${text(line)}</div>`);
        for (const note of said.notes) {
            html.push(`<div class="print-doubt cut-result-note"><strong>${text(t('figure.check_this'))} </strong>${text(note)}</div>`);
        }
        const box = $('figureResult');
        box.innerHTML = html.join('');
        box.classList.remove('hidden');
        saidFor = modelKey();
        box.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    /* The list goes: another model, another state, another tab. */
    function dropList(giveBack) {
        clearShown(giveBack);
        rows = null;
        listKey = '';
        renderList();
    }

    /* ---------- the engine's split job, then the model redrawn ---------- */
    function startChecking() {
        if (checking || !app().toast) return;
        checking = true;
        app().toast('figure-after', {
            kind: 'busy', sticky: true, title: t('figure.checking_title'),
            body: t('figure.checking_body'),
        });
    }

    function stopChecking() {
        if (!checking) return;
        checking = false;
        if (app().dismissToast) app().dismissToast('figure-after');
    }

    /* ---------- finding ---------- */
    async function find() {
        const fn = bridge('figure_cuts');
        if (busy || !fn || !hasModel()) return;
        dropList(true);
        clearError();
        clearResult();
        busy = 'find';
        const ticket = ++asked;
        const forModel = modelKey();
        say(stateLine());
        renderButtons();
        setStatus(t('figure.finding'));
        let res = null;
        try {
            res = await fn(unitNow());
        } catch (e) {
            res = { success: false, error: t('figure.find_error', { error: e && e.message ? e.message : e }) };
        } finally {
            if (busy === 'find') busy = '';
        }
        // Another find since, the tab left, or another state of the model: not a word of it applies.
        if (ticket !== asked || (res && res.stale) || forModel !== modelKey() || !hasModel()) {
            setStatus('', 'ok');
            renderPicks();
            return;
        }
        const said = logic.found(res);
        if (said.kind) {
            showError(said.message);
            setStatus(said.message, said.kind === 'error' ? 'error' : 'rejected', 9000);
            say('');
            renderButtons();
            return;
        }
        rows = said.rows;
        listKey = forModel;
        $('figureNote').textContent = said.message;
        $('figureNote').classList.toggle('hidden', !said.message);
        renderList();
        setStatus(logic.foundLine(rows.length), 'ok', 5000);
        renderPicks();
    }

    /* ---------- splitting ---------- */
    async function split() {
        const fn = bridge('split_figure');
        if (busy || !fn || !rows || listKey !== modelKey()) return;
        const n = logic.ticked(rows);
        if (!logic.canSplit({ hasModel: hasModel(), hasBridge: true, busy: false, ticked: n })) { renderPicks(); return; }
        const args = logic.args(rows, unitNow());
        clearShown(true);
        clearError();
        clearResult();
        busy = 'split';
        say(stateLine());
        renderButtons();
        setStatus(t('figure.splitting'));
        let res = null;
        try {
            res = await fn(...args);
        } catch (e) {
            res = { success: false, error: t('figure.split_error', { error: e && e.message ? e.message : e }) };
        } finally {
            busy = '';
            stopChecking();
        }
        if (res && res.stale) { setStatus('', 'ok'); renderPicks(); return; }   // finished after its tab was left: tabs.js says so
        if (!res || !res.success) {
            const why = (res && String(res.error || '').trim()) || FAILED_SPLIT();
            showError(why);
            setStatus(why, 'error', 9000);
            // The list stays: untick the cut named, or choose another join, and try again.
            renderPicks();
            return;
        }
        // A new shape: the list was for the one before, and the Cut card starts from halfway.
        dropList(false);
        if (window.meshwrightCut && window.meshwrightCut.restart) window.meshwrightCut.restart();
        if (app().showModel && !app().showModel(res)) { renderPicks(); return; }   // its tab is not on screen any more
        const said = logic.summary(res);
        showResult(said);
        const done = logic.doneLine(said);
        doneSaid = done;
        say(done);
        renderButtons();
        setStatus(done, said.kind === 'warn' ? 'rejected' : 'ok', said.kind === 'warn' ? 8000 : 5000);
    }

    /* ---------- following the model ---------- */
    function follow() {
        const key = modelKey();
        if (!hasModel()) {
            dropList(false);
            clearError();
            clearResult();
            saidFor = '';
        } else {
            if (rows && listKey !== key) dropList(true);
            if (saidFor && saidFor !== key) { clearError(); clearResult(); saidFor = ''; }
        }
        renderPicks();
    }

    /* Another tab is about to show: the list and the sheet belong to the model leaving.
       (The Cut card takes the sheet away itself.) */
    function leave() {
        asked++;
        dropList(false);
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        if (!$('figureFold')) return;

        $('btnFigureFind').addEventListener('click', find);
        $('btnFigureSplit').addEventListener('click', split);

        $('figureList').addEventListener('change', e => {
            const box = e.target && e.target.closest ? e.target.closest('[data-pick], [data-join]') : null;
            if (!box || !rows) return;
            if (box.dataset.pick != null) {
                const row = rows[Number(box.dataset.pick)];
                if (!row) return;
                row.ticked = !!box.checked;
                // An unticked cut is not made, so it has no join to choose.
                const join = $('figureList').querySelector(`select[data-join="${box.dataset.pick}"]`);
                if (join) join.disabled = !row.ticked;
                const li = $('figureList').querySelector(`li[data-i="${box.dataset.pick}"]`);
                if (li) li.classList.toggle('off', !row.ticked);
            } else {
                const row = rows[Number(box.dataset.join)];
                if (!row) return;
                row.join = logic.joinOf(box.value);
            }
            renderPicks();
        });
        $('figureList').addEventListener('click', e => {
            const b = e.target && e.target.closest ? e.target.closest('button[data-show]') : null;
            if (b && rows) toggleShown(Number(b.dataset.show));
        });
        document.addEventListener('keydown', e => {
            if (e.key !== 'Escape' || shown < 0 || e.defaultPrevented) return;
            if (document.querySelector('.modal:not(.hidden)')) return;
            clearShown(true);
        });

        // This fold shut: the cut shown goes, and the Cut card's sheet comes back.
        $('figureFold').addEventListener('toggle', () => { if (!$('figureFold').open) clearShown(true); });
        // The Cut card shut: cut.js has taken the sheet away already.
        if ($('cutFold')) $('cutFold').addEventListener('toggle', () => { if (!$('cutFold').open) clearShown(false); });
        // Working in Cut into parts, Draw cuts or Flat bottom: what they show is wanted now.
        for (const id of ['cutSplitPart', 'cutDrawPart', 'cutFlatPart']) {
            if (!$(id)) continue;
            $(id).addEventListener('focusin', () => clearShown(true));
            $(id).addEventListener('pointerdown', () => clearShown(true));
        }

        document.addEventListener('meshwright:progress', e => {
            const ev = (e && e.detail) || {};
            if (busy === 'split' && ev.operation === 'split_figure' && ev.state === 'done') startChecking();
        });

        // Every new state of the model, a tab shown, a model closed: app.js rewrites the badge.
        if ($('stateBadge') && typeof MutationObserver === 'function') {
            new MutationObserver(follow).observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
        follow();
    });

    window.meshwrightFigureSplit = { logic, showing: () => shown >= 0, leave };
})();
