/*
 * Draw cuts, in the Cut card: a line drawn across a limb, or points clicked round it, become
 * a cut, each cut is a row in a list, and all the ticked ones are made together in one step
 * (docs/design/PART_CUTTING.md; the engine's cut_from_line, cut_from_loop, preview_cuts,
 * cuts_savings and make_cuts; check_motion for how far a posable ball tilts).
 *
 * Draw a cut: click one side of a limb, then the other; a line follows the pointer in
 * between, and a drag still turns the view. The cut appears on the model as it would be
 * made: the outline of its face, the sheet it lies in and its joints, see-through and in
 * place. Handles move and tilt the cut and slide a joint across the face, and every
 * handle has a box to type the same thing in.
 *
 * Draw a curved cut: click points round the limb, turning the model between clicks, and
 * close the loop on the first. The engine settles the points on the full model (cut.loop);
 * from then on it is a cut like any other, with its points to drag, add and take away in
 * place of the move and tilt. Points changed and not settled yet, or refused, are the cut's
 * `draft`: shown, and nothing is made until they are settled or put back.
 *
 * Joints start on Auto (the engine places them). Changing one makes that cut's joints
 * by hand, starting from what Auto placed; Back to Auto gives them back.
 *
 * Nothing is cut before Make. The engine looks at the list each time it changes
 * (preview_cuts) and says what is wrong in words; that is shown beside the cut and the
 * joint it is about. One question is out at a time, none while something is dragged, and
 * an answer about the list as it was a moment ago is dropped.
 *
 * A list belongs to one tab and one step of its model. Another step puts it away and
 * coming back to that step (Undo, or Redo) brings it back, which is also how the list
 * returns when the cuts it made are undone. Whatever acts on a list first makes sure that
 * its model is the one on screen (`usable`), and Make names that model to the engine, which
 * refuses if it has another one by then. Work under way belongs to the list it was asked for.
 *
 * The rules, the words and the geometry are in `logic`, apart from the page, so they can
 * be tested (tests/test_draw_cuts_logic.cjs). Drawing on the model is viewer.js
 * (showDrawnCuts).
 *
 * Exposes window.meshwrightDrawCuts = { logic, showing, refresh, leave, gapsChanged, unmade }.
 */
(function () {
    'use strict';

    // The joints, in the order the boxes list them: one and many of them in a sentence, the name
    // in a box (one joint, and Auto's), and `peg`, the side of it that goes into the other part.
    const KINDS = ['tab', 'pin', 'dowel', 'snap', 'ball', 'posable'];
    const JOINT = {
        tab: { one: 'locking tab', many: 'locking tabs', label: 'Locking tab', auto: 'Locking tab', peg: 'tab' },
        pin: { one: 'pin', many: 'pins', label: 'Pin', auto: 'Pins', peg: 'pin' },
        dowel: { one: 'dowel', many: 'dowels', label: 'Dowel', auto: 'Dowels', peg: 'dowel' },
        snap: { one: 'snap pin', many: 'snap pins', label: 'Snap pin', auto: 'Snap pins', peg: 'snap pin' },
        ball: { one: 'ball joint', many: 'ball joints', label: 'Ball joint', auto: 'Ball joint', peg: 'ball' },
        posable: { one: 'posable ball', many: 'posable balls', label: 'Posable ball', auto: 'Posable ball', peg: 'ball' },
    };
    // A posable ball's two fits: made to stay where it is put, or to swing.
    const FITS = { hold: 'Poseable', free: 'Free' };
    const FIT_WHAT = { hold: 'A close fit, meant to hold a pose.', free: 'A loose fit, so the limb swings.' };
    const TURNS = ['ball', 'posable'];       // what turns needs a flat cut: not offered on a curved one
    const AUTO = [...KINDS, 'none'];
    const WHAT = {
        tab: 'A flat tab that fits a slot in the other part. It goes in one way only and cannot turn.',
        pin: 'Round pegs on one part that fit holes in the other.',
        dowel: 'Holes in both parts, and loose dowels printed beside the model to push into them.',
        snap: 'Pegs with a ridge that click into their holes and hold without glue.',
        ball: 'A ball that clicks into a socket, so the part can turn.',
        posable: 'For an arm, a head or a leg you want to pose. A ball on a neck, with both faces rounded so the limb can tilt and turn.',
        none: 'Flat faces with nothing between them. Glue the parts together.',
    };
    const HOW = {
        tab: 'Locking tabs: each goes in one way round only.',
        pin: 'Pins: push the parts together, with a little glue if you like.',
        dowel: 'Dowels: they are printed beside the model. Push them into the holes in both parts.',
        snap: 'Snap pins: press the parts together until they click.',
        ball: 'Ball joints: press the ball into its socket until it clicks.',
        posable: 'Posable balls: the limb tilts and turns on the ball. To put it together, press the ball straight into its socket. '
            + 'How firmly it goes in and stays in a pose depends on your printer, so try it with a test print first.',
        none: 'No joint: glue the parts together where they were cut.',
    };
    const UNIT_MM = { mm: 1, cm: 10, in: 25.4 };
    const NAME_MAX = 40;
    const TILT_MAX = 90;
    const CLEARANCE_MAX = 1, BALL_CLEARANCE_MAX = 0.6;     // as the engine takes them
    // What each number box takes.
    const LIMITS = {
        moved: { min: -5000, max: 5000, name: 'a distance' },
        'tilt-a': { min: -TILT_MAX, max: TILT_MAX, name: 'an angle', unit: '°' }, 'tilt-b': { min: -TILT_MAX, max: TILT_MAX, name: 'an angle', unit: '°' },
        u: { min: -5000, max: 5000, name: 'a distance' }, v: { min: -5000, max: 5000, name: 'a distance' },
        angle_deg: { min: -180, max: 180, name: 'an angle', unit: '°' },
        // 0, like an empty box, is "work it out"; what suits each kind of joint is the engine's to say.
        width_mm: { min: 0, max: 100, empty: 0, name: 'a width' }, thick_mm: { min: 0, max: 100, empty: 0, name: 'a thickness' },
        diameter_mm: { min: 0, max: 100, empty: 0, name: 'a size' }, depth_mm: { min: 0, max: 100, empty: 0, name: 'a depth' },
        clearance_mm: { min: 0, max: CLEARANCE_MAX, empty: null, name: 'a clearance' },
    };
    const ASK_MS = 250;         // a box or a tick changed: a breath before asking again
    const LOOP_MIN = 4, LOOP_MAX = 60;      // the points of a curved cut, as the engine takes them
    const CUTS_MAX = 24;                    // made together, as the engine takes them (draw_service.MAX_DRAWN)
    const RAD = Math.PI / 180;

    const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
    const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
    const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
    const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
    const unit = v => { const n = Math.hypot(...v); return n > 0 ? v.map(x => x / n) : [0, 0, 1]; };
    const point3 = v => Array.isArray(v) && v.length === 3 && v.every(x => typeof x === 'number' && Number.isFinite(x));
    const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
    const words = s => (typeof s === 'string' ? s.trim() : '');

    const logic = {
        KINDS, JOINT, AUTO, FITS, NAME_MAX, TILT_MAX, ASK_MS, LOOP_MIN, LOOP_MAX,

        /* ---------------- numbers and words ---------------- */

        mmPer(scaleUnit) { return UNIT_MM[scaleUnit] || 1; },

        /* A length as people read it: "12", "1.2", "0.15"; never "1.20". */
        num(value) {
            const v = Number(value);
            if (value == null || !Number.isFinite(v)) return '';
            return String(Math.round(v * 100) / 100 || 0);
        },

        /* "A", "A and B", "A, B and C". */
        listWords(list) {
            const w = list.map(String);
            return w.length < 2 ? w.join('') : `${w.slice(0, -1).join(', ')} and ${w[w.length - 1]}`;
        },

        count(n, one, many) { return `${n} ${n === 1 ? one : (many || `${one}s`)}`; },

        /* A number typed in a box. {ok, value, error}; an empty box is `empty` where there is one. */
        typed(text, { min = -Infinity, max = Infinity, empty, name = 'a number', unit: u = 'mm' } = {}) {
            const t = String(text == null ? '' : text).trim().replace(',', '.');
            if (t === '' && empty !== undefined) return { ok: true, value: empty, error: '' };
            const v = t === '' ? NaN : Number(t);
            const say = u === '°' ? 'degrees' : 'millimetres';
            if (!Number.isFinite(v)) return { ok: false, value: null, error: `Type ${name} in ${say}, such as ${u === '°' ? '15' : '2.5'}.` };
            if (v < min || v > max) {
                const range = max === Infinity ? `more than ${logic.num(min)}` : `from ${logic.num(min)} to ${logic.num(max)}`;
                return { ok: false, value: null, error: `Choose ${name} ${range} ${say}.` };
            }
            return { ok: true, value: v, error: '' };
        },

        /* What a number box takes, for this kind of joint. */
        limit(f, kind) { return f === 'clearance_mm' && kind === 'posable' ? { ...LIMITS[f], max: BALL_CLEARANCE_MAX } : LIMITS[f]; },

        /* ---------------- numbers that cannot be used ----------------
           A list keeps them, by box, until they are put right: {cut, joint, kind, f, text, error}. */
        typedKey(cutId, jointId, f) { return JSON.stringify([cutId, jointId || '', f]); },

        /* Those whose box is still there: not of a cut or a joint taken away, or of another kind now. */
        typedLeft(typed, cuts, answers) {
            return Object.fromEntries(Object.entries(typed).filter(([, t]) => {
                const cut = cuts.find(c => c.id === t.cut);
                if (!cut || !t.joint) return !!cut;
                const items = logic.items(cut, answers[cut.id]);
                return !items || items.some(j => j.id === t.joint && j.kind === t.kind);
            }));
        },

        /* A cut's name as typed: tidied, at most 40 characters; empty keeps the one it had. */
        name(text, before) {
            const t = String(text == null ? '' : text).split(/\s+/).filter(Boolean).join(' ');
            return [...t].slice(0, NAME_MAX).join('').trim() || before;
        },

        /* ---------------- where a cut lies ---------------- */

        /* The two lines in a cut it can be tilted about, worked out from the direction it was
           drawn in and kept, so that tilting one way never changes what the other means.
           A cut lying nearly level turns about left-right and front-back; an upright one
           about a level line and an upright one. */
        axes(normal) {
            const n = unit(normal);
            const level = Math.abs(n[2]) > 0.7;
            const h = level ? unit(sub([1, 0, 0], n.map(v => v * n[0]))) : unit(cross([0, 0, 1], n));
            return { n, h, k: cross(n, h), level };
        },

        turn(v, axis, degrees) {
            const c = Math.cos(degrees * RAD), s = Math.sin(degrees * RAD);
            const x = cross(axis, v), d = dot(axis, v) * (1 - c);
            return [0, 1, 2].map(i => v[i] * c + x[i] * s + axis[i] * d);
        },

        /* The cut's own directions as it stands now: n across it, h and k in it. */
        basis(cut) {
            const { n, h, k, level } = logic.axes(cut.drawn.normal);
            const { a, b } = cut.tilt;
            if (!a && !b) return { n, h, k, level, kAxis: k };
            const both = v => logic.turn(logic.turn(v, k, b), h, a);
            return { n: both(n), h: both(h), k: both(k), level, kAxis: logic.turn(k, h, a) };
        },

        /* What the two tilt boxes are called: it depends on how the cut was drawn. */
        tiltWords(cut) {
            return logic.axes(cut.drawn.normal).level
                ? { a: 'Tilt front to back (°)', b: 'Tilt side to side (°)' }
                : { a: 'Tilt up or down (°)', b: 'Turn left or right (°)' };
        },

        /* How far a cut goes: one limb; everything but small bits, which stay on; everything. */
        scopeOf(value) { return value === 'all' || value === 'main' ? value : 'limb'; },

        newCut(id, number, found) {
            return {
                id, name: `Cut ${number}`, ticked: true,
                drawn: { normal: unit(found.normal.map(Number)), at: found.at.map(Number) },
                at: found.at.map(Number), moved: 0, tilt: { a: 0, b: 0 },
                scope: 'limb', joint: { mode: 'auto', kind: 'tab', items: [] },
            };
        },

        /* Moved along the way it faces, in mm from where it was drawn. */
        move(cut, mm, per) {
            cut.at = add(cut.at, logic.basis(cut).n, (mm - cut.moved) / per);
            cut.moved = mm;
        },

        /* Tilted about its own middle point, so many degrees from how it was drawn. */
        tilt(cut, which, degrees) {
            cut.tilt = { ...cut.tilt, [which]: clamp(degrees, -TILT_MAX, TILT_MAX) };
        },

        /* ---------------- a curved cut: the points round the limb ----------------
           cut.loop: the points as the engine settled them; cut.clicked: the same ones as they were
           put there, which is what it is sent again, so that settling twice never drifts and Follow
           the crease can be taken off. cut.draft: {shown, clicked, crease, error} while a change is
           not settled; error: why it was refused. */

        /* cut_from_loop gave an answer that can be used, for as many points as it was sent. */
        isLoop(res, n) {
            return !!res && !!res.success && point3(res.normal) && point3(res.at) && Array.isArray(res.loop)
                && res.loop.length === n && res.loop.every(point3);
        },

        newLoop(id, number, found, clicked, crease) {
            return { ...logic.newCut(id, number, found), loop: found.loop.map(p => p.slice()), clicked: clicked.map(p => p.slice()),
                crease: !!crease, notes: logic.notesOf(found), draft: null, anchors: null };
        },

        /* ---------------- cuts saved in a file (save_cuts, open_cuts) ---------------- */
        /* Every cut of the list, the unticked ones marked as such. */
        stored(cuts) { return cuts.map(c => ({ ...logic.payload(c), use: !!c.ticked })); },

        /* A cut from a file as one of the list, as it was. */
        opened(id, number, c) {
            const cut = c.loop ? logic.newLoop(id, number, c, c.loop, false) : logic.newCut(id, number, c);
            const j = c.joint || {}, items = (Array.isArray(j.items) ? j.items : []).map(x => ({ ...x }));
            cut.name = logic.name(c.name, cut.name);
            cut.ticked = c.use !== false;
            cut.scope = logic.scopeOf(c.scope);
            cut.joint = j.mode === 'hand' ? { mode: 'hand', kind: items.length ? items[0].kind : 'none', items }
                : { mode: 'auto', kind: j.kind || 'none', items: [], ...(j.kind === 'posable' ? { fit: j.fit === 'free' ? 'free' : 'hold' } : {}) };
            return cut;
        },

        /* ---------------- cuts Meshwright suggests (suggest_cuts) ---------------- */
        /* How a suggested cut came, to tell whether it has been changed since. */
        asCame(cut) { return JSON.stringify({ ...logic.payload(cut), id: '' }); },

        /* The list without the suggestions nobody has touched: asked for again, they are given again. */
        touched(cuts) { return cuts.filter(c => !c.suggested || !c.ticked || c.suggested !== logic.asCame(c)); },

        /* Whether a suggestion is in the list already, though it was moved or tilted since. */
        stillThere(cuts, c, size) {
            const near = (p, q) => Math.hypot(...p.map((v, i) => v - q[i])) <= size * 1e-4;
            return cuts.some(h => h.place && near(h.place.at, c.at) && h.place.normal.every((v, i) => Math.abs(v - c.normal[i]) < 1e-4));
        },

        suggestedLine(added, had, res, left = 0) {
            const again = had ? ` ${had === 1 ? 'One more is' : `${had} more are`} in the list already.` : '';
            const spare = left ? [`Only ${CUTS_MAX} cuts can be made at once, so ${left === 1 ? '1 was' : `${left} were`} left unticked.`] : [];
            return [`${added === 1 ? '1 cut' : `${added} cuts`} suggested.${again}`, ...spare, ...logic.notesOf(res),
                'Keep, change or remove each one below. Nothing is cut yet.'].join(' ');
        },

        /* Whether a cut from a file is in the list already: opened twice, or saved from it. */
        sameFace(a, b, size) {
            const near = (p, q) => Math.hypot(...p.map((v, i) => v - q[i])) <= size * 1e-4;
            return (a.loop ? a.loop.length : 0) === (b.loop ? b.loop.length : 0) && a.scope === b.scope && near(a.at, b.at)
                && logic.basis(a).n.every((v, i) => Math.abs(v - logic.basis(b).n[i]) < 1e-4)
                && (!a.loop || a.loop.every((p, i) => near(p, b.loop[i])));
        },

        /* No more ticked than can be made at once (`max`): the rest of what is opened comes unticked.
           How many that left unticked. */
        tickNoMore(had, fresh, max) {
            let room = max - had.filter(c => c.ticked).length, left = 0;
            for (const c of fresh) {
                if (c.use === false) continue;
                c.use = room-- > 0;
                if (!c.use) left++;
            }
            return left;
        },

        openedLine(added, had, res, left = 0) {
            const from = res.filename ? ` from ${res.filename}` : '';
            const again = !had ? '' : had === 1 ? ' One is in the list already.' : ` ${had} are in the list already.`;
            const spare = left ? [`Only ${CUTS_MAX} cuts can be made at once, so ${left === 1 ? '1 was' : `${left} were`} left unticked.`] : [];
            return [`${added === 1 ? '1 cut' : `${added} cuts`} opened${from}.${again}`, ...spare, ...logic.notesOf(res), 'Nothing is cut yet.'].join(' ');
        },

        notesOf(res) { return (Array.isArray(res.notes) ? res.notes : []).map(words).filter(Boolean); },

        /* The points to show, and whether they follow the crease: changed ones before they are settled. */
        loopPoints(cut) { return cut.draft ? cut.draft.shown : cut.loop; },
        creaseOf(cut) { return !!(cut.draft || cut).crease; },

        /* The draft a change gives: {move: i, to}, {insert: i, to} (after point i), {remove: i} or {crease}. */
        editLoop(cut, change) {
            const from = cut.draft || { shown: cut.loop, clicked: cut.clicked, crease: cut.crease };
            const points = list => {
                const out = list.map(p => p.slice());
                if ('move' in change) out[change.move] = change.to.slice();
                else if ('insert' in change) out.splice(change.insert + 1, 0, change.to.slice());
                else if ('remove' in change) out.splice(change.remove, 1);
                return out;
            };
            return { shown: points(from.shown), clicked: points(from.clicked), crease: 'crease' in change ? !!change.crease : !!from.crease, error: '' };
        },

        /* The draft was settled: the cut lies where the engine says. Its middle and its directions
           have moved a little, and a joint placed by hand is measured from them, so where each one
           stands on the model is kept (`anchors`) until the new face is described (rehome). */
        settled(cut, answer, res, per) {
            const f = logic.samePlane(cut, answer) && answer.res.frame;
            if (f && cut.joint.mode === 'hand') {
                cut.anchors = cut.joint.items.filter(j => j.placed !== false).map(j => {
                    const a = (j.angle_deg || 0) * RAD;
                    return { id: j.id, at: add(add(f.origin, f.u, j.u / per), f.v, j.v / per), along: add(f.u.map(v => v * Math.cos(a)), f.v, Math.sin(a)) };
                });
            }
            const normal = unit(res.normal.map(Number));
            // The other part is the one that moves now: the pegs stay on the part they were on.
            if (dot(normal, cut.drawn.normal) < 0 && cut.joint.mode === 'hand') {
                cut.joint.items = cut.joint.items.map(j => (j.flip == null ? j : { ...j, flip: !j.flip }));
            }
            cut.drawn = { normal, at: res.at.map(Number) };
            cut.at = cut.drawn.at.slice();
            cut.loop = res.loop.map(p => p.slice());
            cut.clicked = cut.draft.clicked;
            cut.crease = cut.draft.crease;
            cut.notes = logic.notesOf(res);
            cut.draft = null;
        },

        /* The face of a changed curved cut has been described: its joints placed by hand go back to
           where they stood. True if that changed any, so the cut has to be looked at again. */
        rehome(cut, answer, per) {
            const kept = cut.anchors, f = logic.samePlane(cut, answer) && answer.res.frame;
            if (!kept || !f) return false;
            cut.anchors = null;
            if (cut.joint.mode !== 'hand') return false;
            let moved = false;
            cut.joint.items = cut.joint.items.map(j => {
                const was = kept.find(a => a.id === j.id);
                if (!was) return j;
                const d = sub(was.at, f.origin), tenth = v => Math.round(v * 10) / 10 || 0;
                const u = tenth(dot(d, f.u) * per), v = tenth(dot(d, f.v) * per);
                const angle = j.kind === 'tab' ? Math.round(Math.atan2(dot(was.along, f.v), dot(was.along, f.u)) / RAD) || 0 : j.angle_deg;
                // No more than the rounding: left as it was typed.
                if (Math.abs(u - j.u) < 0.06 && Math.abs(v - j.v) < 0.06 && (angle === j.angle_deg || Math.abs(angle - j.angle_deg) <= 1)) return j;
                moved = true;
                return { ...j, u, v, ...(j.kind === 'tab' ? { angle_deg: angle } : {}) };
            });
            return moved;
        },

        /* Where a new point goes between point i and the next: half way along the edge of the cut
           as it was drawn, or straight between them while that is not known. */
        between(cut, answer, i) {
            const points = logic.loopPoints(cut), a = points[i], b = points[(i + 1) % points.length];
            const far = (p, q) => Math.hypot(...sub(p, q));
            const straight = add(a, sub(b, a), 0.5);
            if (cut.draft || !logic.samePlane(cut, answer)) return straight;
            let best = null;
            for (const edge of answer.res.outline || []) {
                const near = p => edge.reduce((k, q, n) => (far(q, p) < far(edge[k], p) ? n : k), 0);
                const from = near(a), to = near(b), off = far(edge[from], a) + far(edge[to], b);
                if (from !== to && (!best || off < best.off)) best = { edge, from, to, off };
            }
            if (!best || best.off > far(a, b)) return straight;
            const way = step => {
                const line = [];
                for (let k = best.from; ; k = (k + step + best.edge.length) % best.edge.length) {
                    line.push(best.edge[k]);
                    if (k === best.to) return { line, length: line.slice(1).reduce((sum, p, n) => sum + far(p, line[n]), 0) };
                }
            };
            const one = way(1), other = way(-1), { line, length } = one.length <= other.length ? one : other;
            let left = length / 2;
            for (let k = 1; k < line.length; k++) {
                const step = far(line[k], line[k - 1]);
                if (step >= left && step > 0) return add(line[k - 1], sub(line[k], line[k - 1]), left / step);
                left -= step;
            }
            return straight;
        },

        /* What to do next while the points are being clicked, under the button and over the model. */
        loopLine(n) {
            if (!n) return 'Click on the limb where the cut should start, then go on round it. Drag to turn the model between clicks. Esc stops.';
            if (n < LOOP_MIN) return `${logic.count(n, 'point')}. Go on round the limb, turning the model as you go: at least ${LOOP_MIN - n} more.`;
            if (n >= LOOP_MAX) return `${n} points, the most a curved cut can have. Click point 1 or press Done.`;
            return `${n} points. Go on round the limb until you are back at the start, then click point 1 or press Done.`;
        },
        loopBanner(n) {
            return !n ? 'Click where the cut should start' : n < LOOP_MIN ? `${logic.count(n, 'point')}: go on round the limb`
                : n >= LOOP_MAX ? `${n} points: click point 1 to finish` : `${n} points: go on, or click point 1 to finish`;
        },

        /* The numbered points on the model. While drawing they can be dragged too, and the first
           closes the loop once there are enough. */
        pointHandles(points, { picked = -1, drawing = false, live = false } = {}) {
            return points.map((p, i) => {
                const closes = drawing && i === 0 && points.length >= LOOP_MIN;
                return { id: `point:${i}`, look: 'point', kind: 'surface', at: p.slice(), label: String(i + 1), picked: closes || i === picked, live,
                    title: closes ? 'Click to close the loop. Drag to move this point.' : drawing ? 'Drag to move this point'
                        : `Point ${i + 1}: drag to move it, click to choose it` };
            });
        },

        /* ---------------- joints ---------------- */

        /* A joint as the engine takes it, from one it placed: what it measured and drew is left
           out. The clearance goes back to "the usual", so it still follows the printer. */
        itemOf(j) {
            // A posable ball keeps only what the person chooses: its place, its size and its side
            // stay the engine's until then, and are worked out again as the cut moves.
            if (j.kind === 'posable') {
                return { id: String(j.id), kind: 'posable', u: Number(j.u) || 0, v: Number(j.v) || 0, placed: false, diameter_mm: 0,
                    clearance_mm: null, fit: j.fit === 'free' ? 'free' : 'hold', flip: null };
            }
            const tab = j.kind === 'tab';
            return {
                id: String(j.id), kind: j.kind, u: Number(j.u) || 0, v: Number(j.v) || 0, angle_deg: Number(j.angle_deg) || 0,
                width_mm: tab ? Number(j.width_mm) || 0 : 0, thick_mm: tab ? Number(j.thick_mm) || 0 : 0,
                diameter_mm: tab ? 0 : Number(j.diameter_mm) || 0, depth_mm: j.kind === 'ball' ? 0 : Number(j.depth_mm) || 0,
                clearance_mm: null, ridge: tab ? j.ridge !== false : false, flip: !!j.flip,
            };
        },

        /* The joints of a cut now: by hand, the person's; on Auto, those the engine placed for
           the cut as it stands (null while it has not said). */
        items(cut, answer) {
            if (cut.joint.mode === 'hand') {
                // One the engine places is where it last put it.
                return cut.joint.items.map(j => {
                    const said = j.placed === false && answer ? (answer.res.joints || []).find(x => x.id === j.id && x.kind === j.kind) : null;
                    return said ? { ...j, u: Number(said.u) || 0, v: Number(said.v) || 0 } : j;
                });
            }
            if (cut.joint.kind === 'none') return [];
            return logic.isFresh(cut, answer) ? (answer.res.joints || []).map(logic.itemOf) : null;
        },

        /* From Auto to by hand, starting from what Auto placed. False if it has not said yet. */
        toHand(cut, answer) {
            if (cut.joint.mode === 'hand') return true;
            const items = logic.items(cut, answer);
            if (!items) return false;
            cut.joint = { mode: 'hand', kind: cut.joint.kind, items };
            return true;
        },

        toAuto(cut, kind) {
            const fit = logic.fitOf(cut);
            const to = AUTO.includes(kind) ? kind : logic.isPosable(cut) ? 'posable' : cut.joint.kind;
            cut.joint = { mode: 'auto', kind: to, items: [] };
            if (to === 'posable') { cut.joint.fit = fit; cut.scope = 'limb'; }
        },

        /* Whether the cut's joint is a posable ball, and which fit it has. */
        isPosable(cut) {
            return cut.joint.mode === 'hand' ? cut.joint.items.some(j => j.kind === 'posable') : cut.joint.kind === 'posable';
        },
        fitOf(cut) {
            const j = cut.joint.mode === 'hand' ? cut.joint.items.find(x => x.kind === 'posable') : cut.joint;
            return j && j.fit === 'free' ? 'free' : 'hold';
        },

        /* Change one joint. A new kind starts with its sizes worked out again. */
        edit(cut, answer, jointId, change) {
            // The fit is a choice Auto takes too.
            if (cut.joint.mode === 'auto' && cut.joint.kind === 'posable' && Object.keys(change).join() === 'fit') {
                cut.joint = { ...cut.joint, fit: change.fit };
                return true;
            }
            if (!logic.toHand(cut, answer)) return false;
            const at = cut.joint.items.findIndex(j => j.id === jointId);
            if (at < 0) return false;
            const was = logic.items(cut, answer)[at];
            let now = { ...was, ...change };
            if (change.kind && change.kind !== was.kind) {
                if (change.kind === 'posable') {
                    now = logic.itemOf({ id: was.id, kind: 'posable' });
                    cut.scope = 'limb';
                } else {
                    now = { ...logic.itemOf({ id: was.id, kind: change.kind, u: was.u, v: was.v }), angle_deg: was.angle_deg || 0, flip: !!was.flip };
                }
            } else if (was.kind === 'posable' && ('u' in change || 'v' in change)) now.placed = true;
            // Placed again by hand: where it stood before the loop was changed no longer counts.
            if (cut.anchors && ['u', 'v', 'angle_deg'].some(k => k in change)) cut.anchors = cut.anchors.filter(a => a.id !== jointId);
            cut.joint.items = cut.joint.items.map((j, i) => (i === at ? now : j));
            return true;
        },

        remove(cut, answer, jointId) {
            if (!logic.toHand(cut, answer)) return false;
            cut.joint.items = cut.joint.items.filter(j => j.id !== jointId);
            return true;
        },

        /* Why another joint cannot be added, or ''. */
        addProblem(cut, answer) {
            if (logic.isPosable(cut)) return 'A posable ball has to be the only joint on its cut, so the limb can turn round it.';
            if (!logic.isFresh(cut, answer) || !(answer.res.outline || []).length) return 'Wait until this cut has been checked, then add a joint.';
            const items = logic.items(cut, answer) || [];
            return items.some(j => j.kind === 'ball') ? 'A ball joint has to be the only joint on its cut.' : '';
        },

        /* Add one like the last, in the roomiest free place on the face. Its id, or ''. */
        add(cut, answer, per) {
            if (logic.addProblem(cut, answer) || !logic.toHand(cut, answer)) return '';
            const items = cut.joint.items;
            const last = items[items.length - 1];
            const auto = cut.joint.kind;
            const kind = last ? last.kind : (auto === 'none' ? 'tab' : auto);
            let n = 1;
            while (items.some(j => j.id === `j${n}`)) n++;
            const [u, v] = logic.freePlace(logic.flat(answer.res, per), items);
            cut.joint.items = [...items, { id: `j${n}`, kind, u, v, angle_deg: last ? last.angle_deg : 0, width_mm: 0, thick_mm: 0,
                diameter_mm: 0, depth_mm: 0, clearance_mm: null, ridge: kind === 'tab', flip: last ? last.flip : false }];
            return `j${n}`;
        },

        /* The outline on the face itself: loops of [u, v] in mm, as a joint's place is given. */
        flat(res, per) {
            const f = res.frame;
            return (res.outline || []).map(loop => loop.map(p => {
                const d = sub(p, f.origin);
                return [dot(d, f.u) * per, dot(d, f.v) * per];
            }));
        },

        /* The place inside the outline farthest from its edge and from the joints there. */
        freePlace(loops, items) {
            const points = loops.flat();
            if (!points.length) return [0, 0];
            const us = points.map(p => p[0]), vs = points.map(p => p[1]);
            const lo = [us.reduce((a, b) => Math.min(a, b)), vs.reduce((a, b) => Math.min(a, b))];
            const hi = [us.reduce((a, b) => Math.max(a, b)), vs.reduce((a, b) => Math.max(a, b))];
            // A long outline is thinned: where there is most room does not need every corner.
            const thin = loops.map(loop => loop.filter((_, i) => i % Math.ceil(loop.length / 120) === 0));
            let best = [0, 0], most = -Infinity;
            const STEPS = 24;
            for (let i = 1; i < STEPS; i++) {
                for (let j = 1; j < STEPS; j++) {
                    const p = [lo[0] + (hi[0] - lo[0]) * i / STEPS, lo[1] + (hi[1] - lo[1]) * j / STEPS];
                    let inside = false, room = Infinity;
                    for (const loop of thin) {
                        for (let k = 0, m = loop.length - 1; k < loop.length; m = k++) {
                            const a = loop[m], b = loop[k];
                            if ((a[1] > p[1]) !== (b[1] > p[1])
                                && p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]) inside = !inside;
                            const ex = b[0] - a[0], ey = b[1] - a[1], l = ex * ex + ey * ey;
                            const t = l > 0 ? clamp(((p[0] - a[0]) * ex + (p[1] - a[1]) * ey) / l, 0, 1) : 0;
                            room = Math.min(room, Math.hypot(p[0] - a[0] - ex * t, p[1] - a[1] - ey * t));
                        }
                    }
                    if (!inside) continue;
                    for (const o of items) room = Math.min(room, Math.hypot(p[0] - o.u, p[1] - o.v) / 2);
                    if (room > most + 1e-9) { most = room; best = p; }
                }
            }
            return best.map(v => Math.round(v * 10) / 10);
        },

        /* The unit changed ("Model made in"): the joints stay where they are on the model. */
        rescale(cuts, from, to) {
            const k = logic.mmPer(to) / logic.mmPer(from);
            for (const cut of cuts) {
                cut.moved *= k;
                if (cut.joint.mode === 'hand') cut.joint.items = cut.joint.items.map(j => ({ ...j, u: j.u * k, v: j.v * k }));
            }
        },

        /* Where a joint stands in the model: on a curved face, where the engine said, and from there as
           it is slid; on a flat one, its place on the plane. */
        jointAt(answer, j, per) {
            const f = answer.res.frame;
            const said = (answer.res.joints || []).find(x => x.id === j.id);
            if (said && point3(said.at)) return add(add(said.at, f.u, (j.u - (Number(said.u) || 0)) / per), f.v, (j.v - (Number(said.v) || 0)) / per);
            return add(add(f.origin, f.u, j.u / per), f.v, j.v / per);
        },

        /* Which way a joint's two place boxes move it, in words, from the face's own frame. */
        placeWords(frame) {
            const NAMES = ['Side to side', 'Front to back', 'Up and down'];
            const most = (v, not) => [0, 1, 2].filter(i => i !== not).reduce((a, b) => (Math.abs(v[b]) > Math.abs(v[a]) ? b : a));
            if (!frame) return { u: 'Place, one way (mm)', v: 'Place, the other way (mm)' };
            const u = most(frame.u, -1);
            return { u: `${NAMES[u]} (mm)`, v: `${NAMES[most(frame.v, u)]} (mm)` };
        },

        /* Which part has the peg. */
        sideLine(joint) {
            return joint.flip ? `The ${JOINT[joint.kind].peg} is on the part that moves away.`
                : `The ${JOINT[joint.kind].peg} is on the part that stays.`;
        },

        /* Under a posable ball's "The ball is on": the side Auto picked, or the one chosen. */
        ballLine(flip, said) {
            if (flip != null) return logic.sideLine({ kind: 'posable', flip });
            return said == null ? 'Auto picks the side that looks to have more room for it.'
                : `Auto picked the part that ${said ? 'moves away' : 'stays'}: there looks to be more room for it that way.`;
        },

        /* ---------------- asking the engine ---------------- */

        /* A cut as the engine takes it. */
        payload(cut) {
            const hand = cut.joint.mode === 'hand';
            const auto = !hand && cut.joint.kind === 'posable' ? { fit: logic.fitOf(cut) } : {};
            return {
                id: cut.id, name: cut.name, normal: logic.basis(cut).n, at: cut.at.slice(), scope: cut.scope,
                ...(cut.loop ? { loop: cut.loop.map(p => p.slice()) } : {}),
                joint: { mode: cut.joint.mode, kind: cut.joint.kind, ...auto,
                    items: hand ? cut.joint.items.map(j => (j.placed === false ? { ...j, u: 0, v: 0 } : { ...j })) : [] },
            };
        },

        sent(cuts) { return cuts.filter(c => c.ticked).map(logic.payload); },

        /* What a question is about. An answer counts only while this has not changed. The name
           is left out of `cutKey`: it changes nothing about the cut. */
        cutKey(cut) { return JSON.stringify({ ...logic.payload(cut), name: '' }); },
        planeKey(cut) { return JSON.stringify([logic.basis(cut).n, cut.at, cut.scope, ...(cut.loop ? [cut.loop] : [])]); },
        /* The joints of the ticked cuts whose clearance is left to the engine, as the fit test
           strip names them (a posable ball by its fit). A clearance typed in is not among them. */
        usualKinds(cuts) {
            const kinds = new Set();
            const name = (kind, fit) => (kind === 'posable' ? `posable_${fit === 'free' ? 'free' : 'hold'}` : kind);
            for (const c of cuts) {
                if (!c.ticked) continue;
                if (c.joint.mode === 'hand') for (const j of c.joint.items) { if (j.clearance_mm == null) kinds.add(name(j.kind, j.fit)); }
                else if (c.joint.kind !== 'none') kinds.add(name(c.joint.kind, logic.fitOf(c)));
            }
            return [...kinds].sort();
        },

        /* `turn`: how often the printer has been chosen, changed or read again. The gaps kept for it
           may be others by then, so it is another question, even about the same cuts. */
        askKey(model, cuts, scaleUnit, printer, turn = 0) {
            return JSON.stringify([model, scaleUnit, printer, turn, logic.sent(cuts).map(c => ({ ...c, name: '' }))]);
        },

        /* What the engine made of the joints of the ticked cuts. The same cuts on a printer with
           another gap kept give others, and what was worked out before is then out of date. */
        fitted(cuts, answers) {
            return JSON.stringify(cuts.filter(c => c.ticked).map(c => (((answers[c.id] || {}).res || {}).joints || [])
                .map(j => [j.id, j.kind, j.u, j.v, j.angle_deg, j.width_mm, j.thick_mm, j.diameter_mm, j.depth_mm, j.clearance_mm, j.flip])));
        },

        /* The finest line a printer makes, with its kind: what the engine makes joints to suit.
           Never its size. */
        printerKey(p) { return p ? `${p.id || ''}/${p.technology || ''}/${p.nozzle_mm || ''}/${p.pixel_um || ''}` : ''; },

        /* The tab and the step of a list's key: {tab, step}. */
        modelOf(key) {
            const m = /^([^#]*)#\D*(\d+)\D*$/.exec(String(key));
            return m ? { tab: m[1], step: Number(m[2]) } : { tab: '', step: null };
        },

        /* The engine's word on a cut still holds for it as it is now. */
        isFresh(cut, answer) { return !!answer && answer.cutKey === logic.cutKey(cut); },
        samePlane(cut, answer) { return !!answer && answer.planeKey === logic.planeKey(cut); },

        /* A preview_cuts answer, kept per cut with what it was asked about. Cuts not asked about
           (unticked) keep what was last said. */
        take(answers, asked, res) {
            const out = { ...answers };
            for (const r of Array.isArray(res.cuts) ? res.cuts : []) {
                const cut = asked.find(c => c.id === r.id);
                if (cut) out[r.id] = { cutKey: logic.cutKey(cut), planeKey: logic.planeKey(cut), cut, res: r };
            }
            return out;
        },

        /* Ask about the latest list, one question at a time. `ask(args)` returns a promise;
           `done(key, res, args)` is called only for an answer that is still wanted. While held (a
           handle is being dragged) nothing is asked; letting go asks once. */
        asker({ ask, done, later, cancel }) {
            let wanted = '', args = null, asked = '', timer = null, out = false, held = false, run = 0;
            const send = async () => {
                timer = null;
                if (out || held || !wanted || wanted === asked) return;
                const key = asked = wanted, mine = run, what = args;
                out = true;
                const res = await ask(what);
                if (mine !== run) return;
                out = false;
                if (key === wanted) { done(key, res, what); return; }
                asked = '';                 // dropped: if the list goes back to this, it has to be asked again
                if (!timer) send();
            };
            return {
                want(key, what, ms = ASK_MS) {
                    wanted = key;
                    args = what;
                    if (timer) cancel(timer);
                    timer = null;
                    if (!held && wanted !== asked) timer = later(send, ms);
                },
                hold(on) {
                    held = on;
                    if (on && timer) { cancel(timer); timer = null; }
                },
                /* Ask again even if nothing changed: the last answer was a failure. */
                again() { asked = ''; send(); },
                /* Another model: whatever is out is about the last one. */
                reset() {
                    run++;
                    if (timer) cancel(timer);
                    wanted = asked = '';
                    args = timer = null;
                    out = held = false;
                },
            };
        },

        /* ---------------- what is said ---------------- */

        /* The problems of a cut, in the engine's words. A cut it says cannot be made always has
           at least one that stops it. */
        problems(answer) {
            const r = answer && answer.res;
            if (!r) return [];
            const list = (Array.isArray(r.problems) ? r.problems : []).filter(p => p && words(p.message))
                .map(p => ({ level: p.level === 'stop' ? 'stop' : 'note', message: words(p.message), joint: p.joint_id || null }));
            if (r.ok === false && !list.some(p => p.level === 'stop')) {
                list.push({ level: 'stop', message: 'This cut cannot be made here. Move it, or untick it.', joint: null });
            }
            return list;
        },

        /* What a row says is wrong, or good to know: for points that were refused, why; for a curved
           cut, what the engine noted when it settled them as well. */
        saidOf(cut, answer) {
            if (cut.draft && cut.draft.error) return [{ level: 'stop', message: cut.draft.error, joint: null }];
            const list = logic.problems(answer);
            return [...list, ...(cut.notes || []).filter(n => !list.some(p => p.message === n)).map(message => ({ level: 'note', message, joint: null }))];
        },

        jointTitle(items, i) {
            const kind = items[i].kind;
            const same = items.filter(j => j.kind === kind);
            return same.length > 1 ? `${JOINT[kind].label} ${same.indexOf(items[i]) + 1}` : JOINT[kind].label;
        },

        size(j) {
            return j.kind === 'tab' ? (j.width_mm > 0 && j.thick_mm > 0 ? `${logic.num(j.width_mm)} × ${logic.num(j.thick_mm)} mm` : '')
                : (j.diameter_mm > 0 ? `${logic.num(j.diameter_mm)} mm across` : '');
        },

        /* The line under a cut's name: its joint, and whether it goes through everything. */
        describe(cut, answer) {
            const all = cut.loop ? ', curved cut' : cut.scope === 'all' ? ', through the whole model'
                : cut.scope === 'main' ? ', through the whole model, small bits left on' : '';
            const hand = cut.joint.mode === 'hand';
            const items = logic.items(cut, answer);
            if (!hand && cut.joint.kind === 'none') return `No joint${all}`;
            if (hand && !items.length) return `No joint${all}`;
            if (!items || !items.length) return `${JOINT[cut.joint.kind].auto}${all}`;
            const kinds = [...new Set(items.map(j => j.kind))];
            let text = logic.listWords(kinds.map(k => {
                const n = items.filter(j => j.kind === k).length;
                return n === 1 && kinds.length === 1 ? JOINT[k].label : logic.count(n, JOINT[k].one, JOINT[k].many);
            }));
            if (logic.isPosable(cut) && logic.fitOf(cut) === 'free') text += ', free';
            const said = (answer && logic.isFresh(cut, answer) && answer.res.joints) || [];
            const sizes = new Set(items.map(j => logic.size(j.diameter_mm ? j : { ...j, diameter_mm: (said.find(x => x.id === j.id) || {}).diameter_mm || 0 })));
            const size = kinds.length === 1 && sizes.size === 1 ? [...sizes][0] : '';
            if (size) text += `, ${size}`;
            return `${text}${hand ? (logic.isPosable(cut) ? ', set by hand' : ', placed by hand') : ''}${all}`;
        },

        /* Whether Make can be pressed, and what to say if not: {ok, line, kind}. */
        ready({ cuts = [], answers = {}, fresh = false, error = '', busy = false, typed = {}, pressed = false } = {}) {
            const ticked = cuts.filter(c => c.ticked);
            if (busy) return { ok: false, line: '', kind: '' };
            if (!ticked.length) return { ok: false, line: cuts.length ? 'Tick at least one cut to make it.' : '', kind: '' };
            const wrong = Object.values(typed).find(t => ticked.some(c => c.id === t.cut));
            if (wrong) return { ok: false, line: `${ticked.find(c => c.id === wrong.cut).name} cannot be made yet. ${wrong.error}`, kind: 'stop' };
            const refused = ticked.find(c => c.draft && c.draft.error);
            if (refused) return { ok: false, line: `${refused.name} cannot be made yet. ${refused.draft.error}`, kind: 'stop' };
            if (ticked.some(c => c.draft)) return { ok: false, line: 'Working out the cut from its points…', kind: 'wait' };
            if (error) return { ok: false, line: error, kind: 'error' };
            if (!fresh) return { ok: false, line: pressed ? 'Checking the cuts. They are made as soon as that is done.' : 'Checking the cuts…', kind: 'wait' };
            const stopped = ticked.filter(c => !answers[c.id] || logic.problems(answers[c.id]).some(p => p.level === 'stop'));
            if (stopped.length === 1) {
                const why = logic.problems(answers[stopped[0].id]).find(p => p.level === 'stop');
                return { ok: false, line: `${stopped[0].name} cannot be made yet. ${why ? why.message : 'Move it, or untick it.'}`, kind: 'stop' };
            }
            if (stopped.length) {
                return { ok: false, line: `${logic.listWords(stopped.map(c => c.name))} cannot be made yet. See what to change beside each one, or untick them.`, kind: 'stop' };
            }
            return { ok: true, line: '', kind: '' };
        },

        makeLabel(n) { return n > 0 ? `Make ${logic.count(n, 'cut')}` : 'Make the cuts'; },

        partsLine(n, parts) {
            return n > 0 && parts > 0 ? `${n === 1 ? 'This cut gives' : `These ${n} cuts give`} ${logic.count(parts, 'part')}.` : '';
        },

        /* ---------------- what the cuts save ---------------- */

        savingsKey(cuts, scaleUnit, printer, fitted = '') {
            return JSON.stringify([scaleUnit, printer, fitted, logic.sent(cuts).map(c => ({ ...c, name: '' }))]);
        },

        /* {lines, note}. The space under overhangs, with the engine's own note saying so. */
        savings(res) {
            const before = res.before || {}, after = res.after || {};
            const was = Number(before.support_cm3), now = Number(after.support_cm3);
            const lines = [];
            const cm = v => (v > 0 && v < 0.1 ? 'under 0.1' : String(Math.round(v * 10) / 10));
            if (Number.isFinite(was) && Number.isFinite(now)) {
                const p = res.saved_percent == null ? NaN : Math.round(Number(res.saved_percent));
                const change = Number.isFinite(p) && p !== 0 ? `about ${Math.abs(p)}% ${p > 0 ? 'less' : 'more'}` : 'about the same';
                lines.push(was > 0 || now > 0 ? `Space to support: ${change} (${cm(now)} cm³, was ${cm(was)} cm³).`
                    : 'Space to support: none, before or after.');
            }
            const tall = Number(after.tallest_mm), height = Number(before.height_mm);
            if (tall > 0 && height > 0) lines.push(`Tallest part: ${Math.round(tall)} mm (the model is ${Math.round(height)} mm tall now).`);
            return { lines, note: words(res.note) || 'This is the space under overhangs, with each part laid its best way up. Your slicer\'s own figure will differ.' };
        },

        /* ---------------- how far a posable ball moves ---------------- */

        /* "22 to 46 degrees", or "42 degrees every way" when it is the same all round. */
        tiltRange(least, most) {
            const a = Math.round(least), b = Math.round(most);
            return a === b ? `${b} degrees every way` : `${a} to ${b} degrees`;
        },

        /* What check_motion answered, as it is shown: {lines, pull: {text, stuck}, notes, rows}. */
        motion(res) {
            const tilt = res.tilt || {}, pull = res.pull || null;
            const lines = [];
            const least = Number(tilt.smallest_deg), most = Number(tilt.largest_deg);
            if (words(res.message)) lines.push(words(res.message));
            else if (least >= 0 && most > 0) lines.push(`Tilts ${logic.tiltRange(least, most)}${Math.round(least) === Math.round(most) ? '' : ', depending on the way it leans'}.`);
            const gap = Number(res.gap_mm);
            if (gap > 0) lines.push(`Widest gap at the edge when it is straight: ${logic.num(gap)} mm.`);
            return {
                lines,
                pull: pull && { stuck: pull.clear === false, text: words(pull.message) || (pull.clear === false
                    ? 'The limb cannot be pulled straight off: something is in the way.' : 'The limb can be pulled straight off.') },
                notes: (Array.isArray(res.notes) ? res.notes : []).map(words).filter(Boolean),
                rows: (Array.isArray(tilt.rows) ? tilt.rows : []).filter(r => r && point3(r.toward) && Number(r.deg) >= 0)
                    .map(r => ({ toward: unit(r.toward), deg: Number(r.deg) })),
            };
        },

        /* The middle of a posable ball, where the limb turns, from its place on the cut face. The ball
           stands clear of the part it is on, inside the other: past the face on the side of the part
           that moves, or, when that part has the ball, on the side of the part that stays. `said`: the
           joint as the engine gave it; its depth goes to the bottom of the socket. */
        ballCentre(place, normal, said, per) {
            const off = Number(said.depth_mm) - Number(said.diameter_mm) / 2 - Number(said.clearance_mm);
            return off > 0 ? add(place, unit(normal), (said.flip ? -off : off) / per) : place;
        },

        /* The ring the limb's own line can reach when it leans every way, from the middle of the
           ball: {at, rim}. null with too few directions to go round. */
        reach(rows, at, normal, length) {
            if (!rows || rows.length < 3 || !at) return null;
            const n = unit(normal);
            // Round the cut in order, whatever order they came in.
            const first = unit(sub(rows[0].toward, n.map(v => v * dot(rows[0].toward, n)))), second = cross(n, first);
            const turn = r => Math.atan2(dot(r.toward, second), dot(r.toward, first));
            const rim = rows.slice().sort((a, b) => turn(a) - turn(b)).map(r => {
                const out = unit(sub(r.toward, n.map(v => v * dot(r.toward, n))));
                return add(add(at, n, length * Math.cos(r.deg * RAD)), out, length * Math.sin(r.deg * RAD));
            });
            return { at: at.slice(), rim };
        },

        /* ---------------- after Make ---------------- */

        made(res, asked) {
            const m = (res && res.made) || {};
            const cuts = Array.isArray(m.cuts) ? m.cuts : [];
            const n = cuts.length || asked.length;
            const parts = Number(m.parts) || 0;
            // A longer peg needs more room to come clear, so each cut has a gap of its own.
            const gaps = cuts.map(c => Number(c.gap_mm)).filter(g => g > 0);
            const gap = gaps.length ? Math.min(...gaps) : Number(m.gap_mm), most = gaps.length ? Math.max(...gaps) : gap;
            const status = `Made ${logic.count(n, 'cut')}${parts ? `: ${logic.count(parts, 'part')}` : ''}.`;
            const undo = 'Undo puts the model back as it was, and your list of cuts with it.';
            const lines = [status + (gap > 0 ? ` They were moved ${logic.num(gap)}${logic.num(most) !== logic.num(gap) ? ` to ${logic.num(most)}` : ''} mm apart.` : '')];
            const notes = [], kinds = new Set(), moves = [];
            for (const c of cuts) {
                const was = asked.find(a => a.id === c.id);
                const name = words(c.name) || (was ? was.name : 'A cut');
                for (const k of was && was.joint.mode === 'hand' ? was.joint.items.map(j => j.kind) : [was ? was.joint.kind : c.joint]) {
                    if (AUTO.includes(k)) kinds.add(k);
                }
                if (was && was.joint.mode === 'hand' && !was.joint.items.length) kinds.add('none');
                const tilt = c.tilt || {}, edge = Number(c.gap_edge_mm);
                const says = [Number(tilt.largest_deg) > 0 ? `tilts ${logic.tiltRange(tilt.smallest_deg, tilt.largest_deg)}` : '',
                    edge > 0 ? `a gap of up to ${logic.num(edge)} mm shows at its edge` : ''].filter(Boolean);
                if (says.length) moves.push(`${name}: ${says.join(', and ')}, worked out from the shapes.`);
                for (const note of Array.isArray(c.notes) ? c.notes : []) if (words(note)) notes.push(`${name}: ${words(note)}`);
            }
            lines.push(...moves);
            for (const k of AUTO) if (kinds.has(k)) lines.push(HOW[k]);
            if ([...kinds].some(k => k !== 'none')) lines.push('Print one joint first to check the fit on your printer.');
            lines.push(undo);
            return { status, undo, lines, notes };
        },

        /* The model moved to another step with cuts in the list. */
        putAway(before, after) {
            const step = k => Number((/#(\d+)\D*$/.exec(String(k)) || [])[1]);
            const back = step(after) < step(before);
            return `The model has changed, so the cuts you drew were put away. ${back ? 'Redo' : 'Undo'} brings them back.`;
        },

        /* ---------------- what the view shows ---------------- */

        /* What was drawn for a cut, carried to where the cut is now: the face turned and moved
           with its sheet, until the engine has looked again. null when it has not moved. */
        carry(cut, answer) {
            // A curved cut is not moved as a whole: what was drawn stays until it is drawn again.
            if (cut.loop || logic.samePlane(cut, answer)) return null;
            const a = logic.basis(answer.cut), b = logic.basis(cut);
            return p => {
                const d = sub(p, answer.cut.at);
                return add(add(add(cut.at, b.h, dot(d, a.h)), b.k, dot(d, a.k)), b.n, dot(d, a.n));
            };
        },

        /* A joint's shape, as it was drawn, slid and turned to where the joint is now. */
        place(shape, frame, from, to, per) {
            const turned = (to.angle_deg || 0) - (from.angle_deg || 0);
            const old = add(add(frame.origin, frame.u, from.u / per), frame.v, from.v / per);
            const now = add(add(frame.origin, frame.u, to.u / per), frame.v, to.v / per);
            if (!turned && from.u === to.u && from.v === to.v) return shape.vertices;
            const out = new Array(shape.vertices.length);
            for (let i = 0; i < out.length; i += 3) {
                const d = sub([shape.vertices[i], shape.vertices[i + 1], shape.vertices[i + 2]], old);
                const p = add(now, turned ? logic.turn(d, frame.n, turned) : d);
                out[i] = p[0]; out[i + 1] = p[1]; out[i + 2] = p[2];
            }
            return out;
        },

        /* How the sheet lies over the cut face: its middle, its two directions, its half sizes. */
        sheet(cut, loops, modelSize) {
            const { h, k, n } = logic.basis(cut);
            const small = modelSize * 0.12;
            let lo = [-small, -small], hi = [small, small];
            if (loops.length) {
                lo = [Infinity, Infinity]; hi = [-Infinity, -Infinity];
                for (const loop of loops) {
                    for (const p of loop) {
                        const d = sub(p, cut.at), x = dot(d, h), y = dot(d, k);
                        lo = [Math.min(lo[0], x), Math.min(lo[1], y)];
                        hi = [Math.max(hi[0], x), Math.max(hi[1], y)];
                    }
                }
            }
            const pad = modelSize * 0.025 + Math.max(hi[0] - lo[0], hi[1] - lo[1]) * 0.12;
            return {
                at: add(add(cut.at, h, (lo[0] + hi[0]) / 2), k, (lo[1] + hi[1]) / 2), u: h, v: k, n,
                half: [(hi[0] - lo[0]) / 2 + pad, (hi[1] - lo[1]) / 2 + pad],
            };
        },

        /* The joints of the open cut that can be dragged now: their place is measured on the
           face the engine described, so only while the cut is still on that plane. */
        movable(cut, answer) {
            return logic.samePlane(cut, answer) && !cut.draft && answer.res.frame ? logic.items(cut, answer) || [] : [];
        },

        /* The handles of the open cut, at the edges of its sheet. `pixel` is one pixel of the
           screen in model units there: on a thin limb seen from far away the handles stand
           further out, on a line, so they are never on top of one another. */
        handles(cut, answer, sheet, picked, per, modelSize, pixel = 0, point = -1) {
            const b = logic.basis(cut);
            const clear = half => Math.max(half, pixel * 52);
            const reach = Math.max(modelSize * 0.09, Math.max(...sheet.half) * 0.5, pixel * 56);
            const low = add(sheet.at, b.k, -clear(sheet.half[1]));
            const high = add(sheet.at, b.k, clear(sheet.half[1])), side = add(sheet.at, b.h, clear(sheet.half[0]));
            // A curved cut has its points in place of the move and the tilts.
            const out = cut.loop ? logic.pointHandles(logic.loopPoints(cut), { picked: point }) : [
                { id: 'move', look: 'slide', kind: 'along', at: add(low, b.n, reach), from: low, along: b.n.map(v => v / per),
                  title: 'Drag to move the cut' },
                { id: 'tilt-a', look: 'tilt', kind: 'along', at: high, from: add(sheet.at, b.k, sheet.half[1]),
                  along: cross(logic.axes(cut.drawn.normal).h, sub(high, cut.at)).map(v => v * RAD), title: 'Drag to tilt the cut' },
                { id: 'tilt-b', look: 'tilt', kind: 'along', at: side, from: add(sheet.at, b.h, sheet.half[0]),
                  along: cross(b.kAxis, sub(side, cut.at)).map(v => v * RAD), title: 'Drag to tilt the cut the other way' },
            ];
            const f = answer && answer.res.frame;
            for (const j of logic.movable(cut, answer)) {
                const at = logic.jointAt(answer, j, per);
                out.push({ id: `joint:${j.id}`, look: 'joint', kind: 'face', at, normal: f.n, picked: j.id === picked,
                    title: `Drag to move the ${JOINT[j.kind].one}` });
                if (j.kind === 'tab' && j.id === picked) {
                    // Clear of the sheet, so it is never on top of the handles at its edges.
                    const c = Math.cos(j.angle_deg * RAD), s = Math.sin(j.angle_deg * RAD);
                    const far = clear(Math.max(...sheet.half)) + Math.max(modelSize * 0.05, pixel * 34);
                    out.push({ id: `spin:${j.id}`, look: 'spin', kind: 'face', from: at,
                        at: add(add(at, f.u, c * far), f.v, s * far), normal: f.n, title: 'Drag to turn the tab' });
                }
            }
            return out;
        },

        /* Everything the view shows for a list: what viewer.showDrawnCuts takes. An unticked
           cut is shown only while its row is open. */
        scene({ cuts, open, picked, point = -1, answers, per, modelSize, pixel = 0, handles = true, motion = null }) {
            const out = { cuts: [], handles: [], line: null };
            for (const cut of cuts) {
                const isOpen = cut.id === open;
                if (!cut.ticked && !isOpen) continue;
                const answer = answers[cut.id] || null;
                const res = answer && answer.res;
                const carry = answer ? logic.carry(cut, answer) : null;
                let loops = res && Array.isArray(res.outline) ? res.outline.map(l => (carry ? l.map(carry) : l)) : [];
                // Of a curved cut the engine has not drawn as it is now: the line through its points.
                const old = !!cut.loop && (!!cut.draft || !logic.samePlane(cut, answer));
                if (cut.loop && (old || !loops.length)) loops = [logic.loopPoints(cut)];
                const face = cut.loop && res && res.face && Array.isArray(res.face.vertices) && Array.isArray(res.face.faces)
                    ? { vertices: res.face.vertices, faces: res.face.faces, old } : null;
                const items = logic.items(cut, answer);
                const bad = new Set(logic.isFresh(cut, answer)
                    ? logic.problems(answer).filter(p => p.level === 'stop' && p.joint).map(p => p.joint) : []);
                const shapes = [];
                for (const j of (res && res.joints) || []) {
                    // On Auto with the cut moved the last shapes are carried along; by hand, only those still there.
                    const now = items ? items.find(x => x.id === j.id) : (cut.joint.kind === j.kind ? logic.itemOf(j) : null);
                    if (!now || now.kind !== j.kind || !j.shape || !Array.isArray(j.shape.vertices) || !res.frame) continue;
                    let vertices = logic.place(j.shape, res.frame, logic.itemOf(j), now, per);
                    if (carry) {
                        const moved = [];
                        for (let i = 0; i < vertices.length; i += 3) moved.push(...carry([vertices[i], vertices[i + 1], vertices[i + 2]]));
                        vertices = moved;
                    }
                    shapes.push({ id: j.id, vertices, faces: j.shape.faces, picked: isOpen && j.id === picked, bad: bad.has(j.id) });
                }
                const sheet = logic.sheet(cut, loops, modelSize);
                const normal = logic.basis(cut).n;
                // How far it moves, while that holds for the cut as it is: from the ball's place.
                const ball = isOpen && motion && res && res.frame && logic.samePlane(cut, answer) && !cut.draft ? (items || [])[0] : null;
                const joint = ball && (res.joints || []).find(j => j.id === ball.id);
                const fan = joint ? logic.reach(motion, logic.ballCentre(logic.jointAt(answer, ball, per), normal, joint, per), normal, Math.max(...sheet.half) * 2.2) : null;
                out.cuts.push({
                    id: cut.id, loops, normal, faint: !isOpen && !!open, sheet: isOpen && !cut.loop ? sheet : null, middle: sheet.at, face, shapes, fan,
                    stamp: JSON.stringify([logic.cutKey(cut), answer && answer.cutKey, isOpen, !!open, isOpen && picked, per, [...bad], fan && fan.rim,
                        ...(old ? loops : [])]),
                });
                if (isOpen && handles) out.handles = logic.handles(cut, answer, sheet, picked, per, modelSize, pixel, point);
            }
            return out;
        },

        /* A handle dragged: the cut as it was when the drag began, changed by how far the handle
           has gone. False if there was nothing to change. Rounded to what the boxes show.
           `start.reach`: how far the handle that turns a tab is from its middle, in the model. */
        drag(cut, start, answer, handle, value, per) {
            const tenth = v => Math.round(v * 10) / 10;
            if (handle === 'move') {
                cut.at = start.at.slice();
                cut.moved = start.moved;
                logic.move(cut, tenth(start.moved + value), per);
                return true;
            }
            if (handle === 'tilt-a' || handle === 'tilt-b') {
                const which = handle.slice(-1);
                // The handle goes round, the pointer goes straight: the angle it has swung to.
                const swung = Math.atan(value * RAD) / RAD;
                logic.tilt(cut, which, Math.round((start.tilt[which] + swung) * 2) / 2);
                return true;
            }
            const [what, id] = handle.split(/:(.*)/);
            if (what === 'point') {
                if (!cut.loop || !value) return false;       // pressed, not dragged
                cut.draft = logic.editLoop(start, { move: Number(id), to: value });
                return true;
            }
            const was = (logic.items(start, answer) || []).find(j => j.id === id);
            const f = answer && answer.res.frame;
            if (!was || !f) return false;
            if (!value.some(v => v)) return false;       // pressed, not dragged: nothing is changed yet
            const du = dot(value, f.u) * per, dv = dot(value, f.v) * per;
            if (what === 'joint') return logic.edit(cut, answer, id, { u: tenth(was.u + du), v: tenth(was.v + dv) });
            const far = start.reach * per;
            const a = was.angle_deg * RAD;
            const x = Math.cos(a) * far + du, y = Math.sin(a) * far + dv;
            if (!(Math.hypot(x, y) > 1e-9)) return false;
            return logic.edit(cut, answer, id, { angle_deg: Math.round(Math.atan2(y, x) / RAD) });
        },

        samePose(a, b) {
            if (!a || !b) return false;
            const close = (p, q) => p.every((v, i) => Math.abs(v - q[i]) <= 1e-6 * Math.max(1, Math.abs(q[i])));
            return close(a.position, b.position) && close(a.target, b.target);
        },
    };

    /* ================================================================ the section */
    if (typeof document === 'undefined') {
        window.meshwrightDrawCuts = { logic };
        return;
    }

    const $ = id => document.getElementById(id);
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const app = () => window.meshwright || {};
    const setStatus = (...a) => (app().setStatus || (() => {}))(...a);
    const NO_MOTION = 'This copy of Meshwright cannot check how far a joint moves yet: its desktop part is older than this window. '
        + 'Close Meshwright and run install.bat again to bring both up to date.';
    const CALLS = ['cut_from_line', 'preview_cuts', 'cuts_savings', 'make_cuts'];
    const MISSING = 'This copy of Meshwright cannot draw cuts yet: its desktop part is older than this window. '
        + 'Close Meshwright and run install.bat again to bring both up to date.';
    const FIRST = 'Click one side of the limb you want to cut. You can still turn and zoom the view. Esc stops.';
    const SECOND = 'Now click the other side. The cut goes through where the line is. Esc stops.';
    const REFUSED = 'Your points are still there. Drag one to move it, or take back the last one, then press Done. Esc stops.';

    const html = s => String(s == null ? '' : s).replace(/[&<>"']/g,
        c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

    function bridge(name) {
        const a = api();
        return a && typeof a[name] === 'function' ? a[name] : null;
    }

    const hasModel = () => !!app().hasModel;
    const viewer = () => window.viewer || null;
    const tabNow = () => (window.meshwrightTabs && window.meshwrightTabs.active ? String(window.meshwrightTabs.active) : '');
    const modelKey = () => (hasModel() ? `${tabNow()}#${$('stateBadge') ? $('stateBadge').textContent : ''}` : '');
    const unitNow = () => {
        const u = $('selUnit') ? $('selUnit').value : 'mm';
        return UNIT_MM[u] ? u : 'mm';
    };
    const gapTurns = {};        // joint kind -> how often a fit test strip has set its gap since the window opened
    /* Sent with every question, so that the engine uses the gaps kept for the printer on screen. */
    const printerId = () => {
        const p = window.meshwrightPrinter && window.meshwrightPrinter.current ? window.meshwrightPrinter.current() : null;
        return (p && p.id) || '';
    };
    /* The printer sets the usual clearance and the wall round a joint, so another one is
       another question. Its size is never looked at. */
    const printerNow = cuts => {
        const p = window.meshwrightPrinter && window.meshwrightPrinter.current ? window.meshwrightPrinter.current() : null;
        // A fit test strip answered since: cuts that leave that joint's gap to the engine are asked about again.
        const gaps = logic.usualKinds(cuts).filter(k => gapTurns[k]).map(k => `/${k}:${gapTurns[k]}`).join('');
        return logic.printerKey(p) + gaps;
    };
    const isOpen = () => !!$('cutFold') && $('cutFold').open && $('drawFold').open;
    const modelSize = () => { const v = viewer(); return (v && v.modelSize && v.modelSize()) || 100; };

    const lists = new Map();    // model key -> its list: the cuts, the open row, what the engine said
    let listKey = '';           // the model the list on screen is for
    let list = null;            // that list, or null while nothing is drawn on it
    let front = true;           // this section's cuts are what the view shows, not the Cut card's sheet
    let away = false;           // a tab is being left: nothing is shown until the next model is
    let drawing = null;         // {a, b, asked} while a line is being drawn; asked: it is being worked out.
                                // {loop: [points], asked, last} while the points of a curved cut are clicked
    let crease = false;         // Follow the crease, for the next curved cut drawn
    let features = null;        // {crease}: what this engine can do with a curved cut, once asked
    let visit = 0;              // goes up as the model on screen changes: an answer from before is dropped
    let drag = null;            // a handle being dragged: the cut, as it was, and the engine's word then
    let handlesNow = [];        // the handles the view has now
    let paintedPixel = 0;       // how big a pixel was, in the model, when they were set out
    let watching = null;        // the view's controls, once listened to for zooming
    let shownId = '';           // the cut Show has framed
    let poseBefore = null, poseShown = null;
    let printerTurn = 0;        // how often the printer was chosen, changed or read again
    let pressed = null;         // Make, pressed before a number just typed was checked: {of, key}
    let holding = false;        // the pointer is down on Make: nothing is redrawn, so the click lands
    let painted = false;        // the view has something of this section's on it
    let resultKey = '';         // the model the result box is about
    let message = '';           // the state line, until the model or the list changes
    let filing = false;         // a file of cuts is being chosen, saved or read, or cuts are being suggested
    let suggesting = false;     // the second of those
    let checking = false;       // the "Checking the model" toast is up
    let pressing = false, again = false;   // a press under way: nothing it is on is rebuilt

    const cutOf = id => (list ? list.cuts.find(c => c.id === id) : null);
    const openCut = () => (list ? cutOf(list.open) : null) || null;
    const ticked = () => (list ? list.cuts.filter(c => c.ticked) : []);
    const copy = v => JSON.parse(JSON.stringify(v));
    /* The list on screen is of the model on screen. Not while a tab is being switched or closed. */
    const usable = () => !away && hasModel() && listKey === modelKey();
    const making = () => !!list && list.making;
    const busy = () => making() || (!!drawing && drawing.asked);
    const looping = () => !!drawing && !!drawing.loop;
    const canCrease = () => !!features && features.crease;
    const per = () => logic.mmPer(unitNow());
    const askKeyNow = () => logic.askKey(listKey, list.cuts, unitNow(), printerNow(list.cuts), printerTurn);
    const isFresh = () => !!list && list.freshKey === askKeyNow();
    /* Also while it says what it has just made: the Cut card's sheet across the new parts would look like one more cut. */
    const showing = () => front && !away && hasModel() && isOpen()
        && !!(drawing || (list && list.cuts.length) || (resultKey && resultKey === listKey));

    /* ---------- asking the engine ---------- */
    const ofAnotherStep = (res, key = listKey) => !!res && !!res.success && res.state_id != null
        && logic.modelOf(key).step !== null && Number(res.state_id) !== logic.modelOf(key).step;

    const asker = logic.asker({
        later: (fn, ms) => setTimeout(fn, ms),
        cancel: t => clearTimeout(t),
        ask: async asked => {
            const fn = bridge('preview_cuts');
            if (!fn) return { success: false, error: MISSING };
            try {
                return await fn(logic.sent(asked.cuts), asked.unit, printerId());
            } catch (e) {
                return { success: false, error: `The cuts could not be checked: ${e && e.message ? e.message : e}. Press Check again.` };
            }
        },
        done: (key, res, asked) => {
            if (!list || (res && res.stale)) return;
            // Worked out on another step (an Undo got in first): not about what is on screen.
            if (ofAnotherStep(res)) {
                const mine = list;
                setTimeout(() => { if (list === mine && !isFresh()) asker.again(); }, 1000);
                return;
            }
            if (res && res.success) {
                list.answers = logic.take(list.answers, asked.cuts, res);
                list.parts = Number(res.parts) || 0;
                list.error = '';
            } else list.error = words(res && res.error) || 'The cuts could not be checked. Press Check again.';
            list.freshKey = key;
            const rehomed = list.cuts.filter(c => logic.rehome(c, list.answers[c.id], per())).length;
            render();
            paint();
            if (rehomed) ask(0);
            goOn();
        },
    });

    function ask(ms) {
        if (!list || !usable() || drag || !isOpen()) return;
        if (!ticked().length) { asker.want('', null); return; }
        asker.want(askKeyNow(), { cuts: copy(ticked()), unit: unitNow() }, ms);
    }

    /* The list changed: say so everywhere, and ask about it. */
    function changed(ms) {
        message = '';
        pressed = null;
        clearError();
        render();
        paint();
        ask(ms);
    }

    /* ---------- the view ---------- */
    /* One pixel of the screen in model units, at the open cut. */
    function pixelNow() {
        const v = viewer(), cut = openCut();
        paintedPixel = v && cut && v.drawnPixel && v.mesh ? v.drawnPixel(cut.at) : 0;
        return paintedPixel;
    }

    /* Zoomed: the handles are set out again for the size things are on screen now. */
    function zoomed() {
        if (!painted || drag || drawing || !openCut()) return;
        const was = paintedPixel;
        const k = viewer().drawnPixel(openCut().at) / (was || 1);
        if (k > 1.1 || k < 0.9) paint();
    }

    function paint() {
        const v = viewer();
        if (!v || !v.showDrawnCuts) return;
        if (!showing()) {
            if (!painted) return;
            painted = false;
            clearShown(false);
            v.hideDrawnCuts();
            // The Cut card's own sheet comes back, if it has one to show.
            if (!away && window.meshwrightCut && window.meshwrightCut.place) window.meshwrightCut.place();
            return;
        }
        if (!painted && v.hideCutPlane) v.hideCutPlane();
        painted = true;
        if (v.controls && watching !== v.controls && v.controls.addEventListener) {
            watching = v.controls;
            watching.addEventListener('change', zoomed);
        }
        const scene = list ? logic.scene({ cuts: list.cuts, open: list.open, picked: list.picked, point: list.point, answers: list.answers,
            per: per(), modelSize: modelSize(), pixel: pixelNow(), handles: !drawing && !making(), motion: motionRows() }) : { cuts: [], handles: [] };
        if (looping()) scene.handles = logic.pointHandles(drawing.loop, { drawing: true, live: !drawing.asked });
        handlesNow = scene.handles;
        v.showDrawnCuts({ ...scene, line: drawing && drawing.a ? { a: drawing.a, b: drawing.b } : null,
            loop: looping() ? { points: drawing.loop } : null, onDrag });
    }

    function comeForward() {
        if (front || away) return;
        front = true;
        paint();
        ask(0);
    }

    function stepBack() {
        if (!front) return;
        stopDrawing();
        front = false;
        paint();
    }

    /* A drag given up: the cut is as it was when it began. */
    function putBack(was) {
        const before = { ...was.start };
        delete before.reach;
        Object.assign(was.cut, before);
    }

    function onDrag(handle, value, phase) {
        if (looping() || (drag && drag.drawing)) { onLoopDrag(handle, value, phase); return; }
        const cut = openCut();
        if (phase === 'start') {
            if (!cut || !usable() || making()) return;
            pressed = null;
            const joint = /^(?:joint|spin):(.*)/.exec(handle);
            const point = /^point:(\d+)/.exec(handle);
            const turner = /^spin:/.test(handle) ? handlesNow.find(h => h.id === handle) : null;
            drag = { cut, start: { ...copy(cut), reach: turner ? Math.hypot(...sub(turner.at, turner.from)) : 0 },
                answer: list.answers[cut.id] || null };
            asker.hold(true);
            if (joint && list.picked !== joint[1]) { list.picked = joint[1]; render(); paint(); }
            if (point && list.point !== Number(point[1])) { list.point = Number(point[1]); render(); paint(); }
            return;
        }
        if (!drag) return;
        const was = drag;
        if (phase === 'cancel') putBack(was);
        else logic.drag(was.cut, was.start, was.answer, handle, value, per());
        if (phase !== 'move') {
            drag = null;
            asker.hold(false);
            // Where it is now is where it was dragged to, whatever its boxes held.
            list.typed = Object.fromEntries(Object.entries(list.typed)
                .filter(([, t]) => t.cut !== was.cut.id || !['moved', 'tilt-a', 'tilt-b', 'u', 'v', 'angle_deg'].includes(t.f)));
            changed(0);
            settle(list);
            return;
        }
        renderValues();
        paint();
    }

    /* ---------- drawing a line ---------- */
    function startDrawing(curved) {
        const v = viewer();
        if (!usable() || busy() || !v || !v.setPointPicker || !bridge(curved ? 'cut_from_loop' : 'cut_from_line')) return;
        if (v.brushActive && v.brushActive()) {
            showError(`The colour brush is on, so a click would paint. Turn the brush off in Colour printing, then press ${curved ? 'Draw a curved cut' : 'Draw a cut'} again.`);
            return;
        }
        clearError();
        clearResult();
        clearShown(true);
        front = true;
        pressed = null;
        drawing = curved ? { loop: [], asked: false, last: null } : { a: null, b: null, asked: false };
        message = curved ? logic.loopLine(0) : FIRST;
        v.setPointPicker(curved ? onLoopClick : onClick, () => { drawing = null; message = ''; hideBanner(); render(); paint(); });
        v.setLineHover(curved ? null : onHover);
        if (curved) askFeatures();
        if (v.pickTree) setTimeout(() => { if (drawing && v.mesh) v.pickTree(); }, 30);
        render();
        paint();
    }

    function stopDrawing() {
        if (!drawing) return;
        drawing = null;
        if (drag && drag.drawing) drag = null;
        message = '';
        const v = viewer();
        if (v && v.setPointPicker) { v.setPointPicker(null); v.setLineHover(null); }
        render();
        paint();
    }

    function hideBanner() {
        const v = viewer();
        if (v && v.setLineHover) v.setLineHover(null);
        $('drawBanner').classList.add('hidden');
    }

    function onHover(x, y) {
        if (!drawing || !drawing.a || drawing.asked) return;
        const v = viewer();
        drawing.b = v.nearModelPoint(x, y) || v.levelPoint(x, y, drawing.a);
        paint();
    }

    async function onClick(pick, at) {
        if (!drawing || drawing.asked || !usable()) return;
        const v = viewer();
        const p = pick ? pick.point : v.nearModelPoint(at[0], at[1]);
        if (!p) {
            message = `That click missed the model. Click on the model itself, at ${drawing.a ? 'the other' : 'one'} side of the limb.`;
            render();
            return;
        }
        if (!drawing.a) {
            drawing.a = p;
            drawing.b = null;
            message = SECOND;
            clearError();
            render();
            paint();
            return;
        }
        drawing.b = p;
        const { a, b } = drawing;
        drawing.asked = true;
        message = 'Working out the cut…';
        render();
        paint();
        const forModel = modelKey();
        const mine = drawing;
        let res;
        try {
            res = await bridge('cut_from_line')(a, b, v.lookAhead(), unitNow());
        } catch (e) {
            res = { success: false, error: `The cut could not be worked out: ${e && e.message ? e.message : e}. Draw it again.` };
        }
        mine.asked = false;
        if (drawing !== mine || forModel !== modelKey() || (res && res.stale)) { render(); paint(); return; }
        if (!res || !res.success || !point3(res.normal) || !point3(res.at)) {
            // Straight back to the first click: what was said is the reason to draw it differently.
            drawing.a = drawing.b = null;
            message = FIRST;
            showError(words(res && res.error) || 'The cut could not be worked out from that line. Draw it again, right across the limb.');
            render();
            paint();
            return;
        }
        stopDrawing();
        addCut(res);
    }

    /* ---------- clicking points round a limb ---------- */

    /* What this engine can do with a curved cut. Asked once, when the first one is drawn. */
    async function askFeatures() {
        const fn = bridge('loop_features');
        if (!fn || features) return;
        features = { crease: false };
        let res = null;
        try { res = await fn(); } catch { /* not offered, then */ }
        features = res && res.success ? { crease: res.follow_crease === true } : null;      // null: asked again next time
        render();
    }

    /* The points changed: what was wrong with them no longer holds. */
    function loopChanged() {
        clearError();
        message = logic.loopLine(drawing.loop.length);
        render();
        paint();
    }

    function onLoopClick(pick, at) {
        if (!looping() || drawing.asked || !usable()) return;
        // The second click of a double click is not another point.
        const last = drawing.last, now = Date.now();
        drawing.last = at ? { x: at[0], y: at[1], t: now } : null;
        if (last && at && now - last.t < 500 && Math.hypot(at[0] - last.x, at[1] - last.y) < 8) return;
        const p = pick ? pick.point : at && viewer().nearModelPoint(at[0], at[1]);
        if (!p) {
            message = 'That click missed the model. Click on the limb itself. Drag to turn the model.';
            render();
            return;
        }
        if (drawing.loop.length < LOOP_MAX) drawing.loop.push(p.slice());
        loopChanged();
    }

    function takeBack() {
        if (!looping() || drawing.asked || drag || !drawing.loop.length) return;
        const on = document.activeElement === $('btnDrawBack');
        drawing.loop.pop();
        drawing.last = null;
        loopChanged();
        if (on && !drawing.loop.length) $('btnDrawCurve').focus({ preventScroll: true });   // it is off now
    }

    /* A point moved before the loop is closed; pressed and let go, the first one closes it. */
    function onLoopDrag(handle, value, phase) {
        if (phase === 'start') {
            const i = Number(handle.split(':')[1]);
            if (!drawing.asked && usable() && drawing.loop[i]) drag = { drawing, i, was: drawing.loop[i] };
            return;
        }
        if (!drag) return;
        const { drawing: mine, i, was } = drag;
        if (phase !== 'move') drag = null;
        if (mine !== drawing) return;
        if (phase === 'cancel') mine.loop[i] = was;
        else if (value) mine.loop[i] = value.slice();
        if (phase === 'move') { paint(); return; }
        if (phase === 'end' && value) loopChanged();
        else if (phase === 'end' && i === 0) finishLoop();
        else paint();
        ask(0);                 // nothing was asked while it was held
    }

    async function finishLoop() {
        const mine = drawing;
        if (!looping() || mine.asked || drag || !usable()) return;
        const n = mine.loop.length;
        if (n < LOOP_MIN) {
            message = `A curved cut needs at least ${LOOP_MIN} points round the limb. Click ${LOOP_MIN - n} more.`;
            render();
            return;
        }
        mine.asked = true;
        clearError();
        message = 'Working out the cut…';
        render();
        paint();
        const forModel = modelKey(), points = copy(mine.loop), follow = canCrease() && crease;
        let res;
        try {
            res = await bridge('cut_from_loop')(points, follow, unitNow());
        } catch (e) {
            res = { success: false, error: `The cut could not be worked out: ${e && e.message ? e.message : e}.` };
        }
        mine.asked = false;
        if (drawing !== mine || forModel !== modelKey() || (res && res.stale)) { render(); paint(); return; }
        if (!logic.isLoop(res, n)) {
            message = REFUSED;
            showError((res && !res.success && words(res.error)) || 'The cut could not be worked out from these points. Click them closer together, all the way round the limb.');
            render();
            paint();
            return;
        }
        const on = document.activeElement === $('btnDrawDone');
        stopDrawing();
        addCut(res, { clicked: points, crease: follow });
        // Done is hidden now: for the keyboard, go on from the new cut.
        const next = on && $('drawList').querySelector(`li[data-id="${list.open}"] [data-act="open"]`);
        if (next) next.focus({ preventScroll: true });
    }

    /* Enter, and the keys that take back a point (Backspace, Delete, Ctrl+Z): while the points are
       being clicked, wherever the keyboard is but in a box that takes typing. They are kept here
       even with nothing to take back: elsewhere they offer to close the model, or undo its last
       step and lose the points with it (app.js). Redo is kept too. True if it was ours. */
    const LOOP_KEYS = ['Enter', 'Backspace', 'Delete'];
    const undoKey = e => (e.ctrlKey || e.metaKey) && !e.altKey && ['z', 'y'].includes(String(e.key).toLowerCase());
    function loopKey(e) {
        const on = e.target, tag = String((on && on.tagName) || '').toLowerCase();
        const typing = tag === 'select' || tag === 'textarea' || (tag === 'input' && !['checkbox', 'radio', 'range', 'button'].includes(on.type));
        if (typing) return false;
        if (undoKey(e)) {
            if (!e.shiftKey && String(e.key).toLowerCase() === 'z') takeBack();
            return true;
        }
        if (e.ctrlKey || e.altKey || e.metaKey) return false;
        if (e.key !== 'Enter') { takeBack(); return true; }
        // On another button Enter presses that one. The button that began this would only stop it.
        if (!drawing.loop.length || (['button', 'summary', 'a'].includes(tag) && on !== $('btnDrawCurve'))) return false;
        if (!e.repeat) finishLoop();
        return true;
    }

    /* ---------- changing the points of a curved cut ---------- */
    function changeLoop(cut, change) {
        cut.draft = logic.editLoop(cut, change);
        changed(0);
        settle(list);
    }

    /* Have the engine settle changed points, one cut at a time and always the latest of them. What
       comes back about another model, or about points changed or put back since, is dropped, and
       what is still waiting is asked about next. */
    async function settle(mine) {
        const waits = c => !!c.draft && !c.draft.error && !(drag && drag.cut === c);
        const cut = mine && mine === list && !mine.settling && usable() && !making() ? mine.cuts.find(waits) : null;
        const fn = cut && bridge('cut_from_loop');
        if (!fn) return;
        const draft = cut.draft, then = visit;
        mine.settling = true;
        render();
        let res;
        try {
            res = await fn(copy(draft.clicked), draft.crease, unitNow());
        } catch (e) {
            res = { success: false, error: `The cut could not be worked out: ${e && e.message ? e.message : e}.` };
        }
        mine.settling = false;
        if (mine === list && then === visit && usable() && !(res && res.stale) && mine.cuts.includes(cut) && cut.draft === draft && waits(cut)) {
            if (logic.isLoop(res, draft.clicked.length)) {
                logic.settled(cut, mine.answers[cut.id], res, per());
                changed(0);
            } else {
                draft.error = (res && !res.success && words(res.error)) || 'The cut could not be worked out from these points.';
                setStatus(draft.error, 'error', 9000);
                render();
                paint();
            }
        }
        settle(list);
    }

    /* The list of the model on screen, begun with its first cut. */
    function begin() {
        if (!list) {
            list = { cuts: [], open: '', picked: '', point: -1, settling: false, last: 0, answers: {}, parts: 0, freshKey: '', error: '', savings: null, motion: {}, unit: unitNow(),
                typed: {}, folded: false, making: false, working: false, moving: '' };
            lists.set(listKey, list);
            for (const k of [...lists.keys()].slice(0, Math.max(0, lists.size - 40))) if (k !== listKey) lists.delete(k);
        }
    }

    function addCut(found, loop) {
        begin();
        const n = ++list.last;
        const cut = loop ? logic.newLoop(`c${n}`, n, found, loop.clicked, loop.crease) : logic.newCut(`c${n}`, n, found);
        list.cuts.push(cut);
        list.open = cut.id;
        unpick();
        changed(0);
        message = `${cut.name} added. Change it below, or draw another. Nothing is cut yet.`;
        setStatus(`${cut.name} added. Nothing is cut yet.`, 'ok', 4000);
        render();
        // Only its name line, and at once: a slow slide would carry "Draw another cut" out from
        // under the pointer of someone drawing one cut after another.
        const head = $('drawList').querySelector(`li[data-id="${cut.id}"] .dc-name`);
        if (head && head.scrollIntoView) head.scrollIntoView({ behavior: 'instant', block: 'nearest' });
    }

    /* ---------- cuts kept in a file ---------- */
    /* `made`: the cuts just made, which the engine still has; else the whole list as it is. */
    async function storeCuts(made) {
        const fn = bridge('save_cuts');
        if (!fn || !usable() || busy() || drag || filing || (!made && !(list && list.cuts.length))) return;
        const mine = listKey;
        clearError();
        filing = true;
        render();
        let res;
        try {
            res = await fn(made ? null : logic.stored(list.cuts), unitNow());
        } catch (e) {
            res = { success: false, error: `The cuts could not be saved: ${e && e.message ? e.message : e}. Try again.` };
        }
        filing = false;
        if (!res || res.canceled || res.stale) { render(); return; }
        // Said even if the model changed meanwhile: that is why they were not saved.
        if (!res.success) showError(words(res.error) || 'The cuts could not be saved. Try again.');
        else if (mine !== listKey) setStatus(`Saved ${res.filename}.`, 'ok', 5000);
        else {
            message = `${res.cuts === 1 ? '1 cut' : `${res.cuts} cuts`} saved to ${res.filename}. Open saved cuts puts ${res.cuts === 1 ? 'it' : 'them'} on a model again.`;
            setStatus(`Saved ${res.filename}.`, 'ok', 5000);
        }
        render();
    }

    async function openCuts() {
        const fn = bridge('open_cuts');
        if (!fn || !usable() || busy() || drag || filing) return;
        stopDrawing();
        const mine = listKey;
        clearError();
        filing = true;
        render();
        let res;
        try {
            res = await fn(unitNow());
        } catch (e) {
            res = { success: false, error: `The saved cuts could not be opened: ${e && e.message ? e.message : e}. Try again.` };
        }
        filing = false;
        if (!res || res.canceled || res.stale || mine !== listKey || !usable()) { render(); return; }
        const found = res.success && Array.isArray(res.cuts) ? res.cuts.filter(c => point3(c.normal) && point3(c.at)) : [];
        if (!found.length) {
            message = '';
            showError(words(res.error) || 'The saved cuts could not be opened. Try another file.');
            render();
            return;
        }
        const { added, left } = addAll(found);
        if (!added.length) {
            message = 'These cuts are in the list already.';
            render();
            return;
        }
        message = logic.openedLine(added.length, found.length - added.length, res, left);
        setStatus(message, res.fit === 'same' ? 'ok' : 'rejected', res.fit === 'same' ? 5000 : 9000);
        render();
    }

    /* Whole cuts into the list, those not there yet: {added, left: how many of them came unticked}. */
    function addAll(found) {
        const had = list ? list.cuts : [];
        const fresh = found.map(c => logic.opened('', 0, c)).map((c, i) => [c, found[i]])
            .filter(([c]) => !had.some(h => logic.sameFace(h, c, modelSize()))).map(([, c]) => c);
        if (!fresh.length) return { added: [], left: 0 };
        const left = logic.tickNoMore(had, fresh, CUTS_MAX);
        clearResult();
        front = true;
        begin();
        const added = fresh.map(c => {
            const n = ++list.last;
            return { ...logic.opened(`c${n}`, n, c), ticked: c.use };
        });
        list.cuts.push(...added);
        list.open = '';
        unpick();
        changed(0);
        return { added, left };
    }

    /* ---------- cuts Meshwright suggests ---------- */
    async function suggestCuts() {
        const fn = bridge('suggest_cuts');
        if (!fn || !usable() || busy() || drag || filing) return;
        stopDrawing();
        const mine = listKey;
        clearError();
        filing = suggesting = true;
        message = 'Looking at the model from every side for places to cut. A large model can take a minute.';
        render();
        let res;
        try {
            res = await fn($('drawPosable').checked, unitNow(), printerId());
        } catch (e) {
            res = { success: false, error: `No cuts could be suggested: ${e && e.message ? e.message : e}. Try again.` };
        }
        filing = suggesting = false;
        if (mine === listKey) message = '';
        if (res && res.success && mine !== listKey) {
            setStatus('Another model is open now, so the cuts suggested for the last one are not shown. Press Suggest cuts again there.', 'rejected', 6000);
        }
        if (!res || res.canceled || res.stale || mine !== listKey || !usable()) { render(); return; }
        if (!res.success) {
            showError(words(res.error) || 'No cuts could be suggested. Try again.');
            render();
            return;
        }
        const found = (Array.isArray(res.cuts) ? res.cuts : []).filter(c => point3(c.normal) && point3(c.at));
        if (list) list.cuts = logic.touched(list.cuts);
        const fresh = found.filter(c => !logic.stillThere(list ? list.cuts : [], c, modelSize()));
        const { added, left } = addAll(fresh.map(c => ({ ...c, use: true })));
        for (const c of added) {
            c.suggested = logic.asCame(c);
            c.place = { at: c.at.slice(), normal: logic.basis(c).n.slice() };
        }
        if (!added.length) changed(0);
        message = added.length ? logic.suggestedLine(added.length, found.length - added.length, res, left)
            : found.length ? 'The cuts Meshwright suggests are in the list already.'
                : logic.notesOf(res).join(' ') || 'No natural place to cut was found. Use Draw a cut where you want one.';
        setStatus(added.length ? `${added.length === 1 ? '1 cut' : `${added.length} cuts`} suggested. Nothing is cut yet.` : message,
            added.length ? 'ok' : 'rejected', 6000);
        render();
    }

    /* No joint is open and no point chosen; the only joint of a cut opens by itself (renderJoints). */
    function unpick() {
        list.picked = '';
        list.point = -1;
        list.folded = false;
    }

    /* For the keyboard: a level cut through the middle of the model, to move and tilt by typing. */
    function addLevel() {
        const v = viewer();
        if (!usable() || busy() || !v || !v.mesh) return;
        stopDrawing();
        clearResult();
        front = true;
        const box = v.mesh.geometry.boundingBox;
        const middle = box.getCenter(box.min.clone());
        v.mesh.updateWorldMatrix(true, false);
        addCut({ normal: [0, 0, 1], at: v.toModel(v.mesh.localToWorld(middle)) });
        const box1 = $('drawList').querySelector('[data-f="moved"]');
        if (box1) box1.focus();
    }

    /* ---------- Show: the view goes to a cut, and back ---------- */
    function clearShown(restore) {
        if (!shownId) return;
        const v = viewer();
        shownId = '';
        if (restore && v && poseBefore && logic.samePose(v.viewPose(), poseShown)) v.setViewPose(poseBefore);
        poseBefore = poseShown = null;
        renderShown();
    }

    function toggleShown(cut) {
        const v = viewer();
        if (!v || !v.highlight) return;
        if (shownId === cut.id) { clearShown(true); return; }
        const pose = shownId && logic.samePose(v.viewPose(), poseShown) ? poseBefore : v.viewPose();
        clearShown(false);
        const scene = logic.scene({ cuts: [{ ...cut, ticked: true }], open: cut.id, picked: '', answers: list.answers, per: per(), modelSize: modelSize() });
        // Framed as any finding is; its own outline marks it, so the marker would only hide the joint.
        v.highlight({ points: [scene.cuts[0].middle] });
        v.clearHighlight();
        shownId = cut.id;
        poseBefore = pose;
        poseShown = v.viewPose();
        // The outline of an unticked or folded cut is shown by opening its row.
        if (list.open !== cut.id && !cut.ticked) { list.open = cut.id; unpick(); }
        render();
        paint();
    }

    function renderShown() {
        $('drawList').querySelectorAll('button[data-act="show"]').forEach(b => {
            const on = b.closest('li[data-id]').dataset.id === shownId;
            b.classList.toggle('active', on);
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
    }

    /* ---------- errors, the result ---------- */
    function showError(text) {
        $('drawError').textContent = text;
        $('drawError').classList.remove('hidden');
        setStatus(text, 'error', 9000);
    }

    function clearError() {
        $('drawError').textContent = '';
        $('drawError').classList.add('hidden');
    }

    function clearResult() {
        resultKey = '';
        $('drawResult').innerHTML = '';
        $('drawResult').classList.add('hidden');
    }

    /* ---------- the rows ---------- */
    const box = (f, label, extra = '') => `<label class="cut-inline"><span>${html(label)}</span>`
        + `<input type="number" data-f="${f}" step="0.5" autocomplete="off" ${extra}></label>`;

    function rowHtml(cut) {
        const open = list.open === cut.id;
        return `<li class="fs-row dc-row${open ? ' open' : ''}" data-id="${cut.id}">`
            + '<div class="dc-head">'
            + '<input type="checkbox" data-f="ticked">'
            + `<input type="text" class="dc-name" data-f="name" maxlength="${NAME_MAX}" autocomplete="off" spellcheck="false" aria-label="Name of this cut" title="Click to rename">`
            + '</div>'
            + '<p class="dc-what"></p>'
            + '<div class="dc-acts">'
            + `<button type="button" class="btn small" data-act="open" aria-expanded="${open}">${open ? 'Close' : 'Change'}</button>`
            + '<button type="button" class="btn small" data-act="show" aria-pressed="false" title="Take the view to this cut. Press again, or Esc, to go back.">Show</button>'
            + '<button type="button" class="btn small" data-act="remove">Remove</button>'
            // What is wrong comes and goes as the engine answers: under the buttons, so they
            // never move from under the pointer of someone about to press one.
            + `</div><p class="dc-unticked hidden">Not ticked, so it will not be made.</p><ul class="dc-problems" data-problems=""></ul>${open ? editorHtml(cut) : ''}</li>`;
    }

    /* In place of the move and tilt boxes of a straight cut: its points, as numbered on the model. */
    function loopHtml() {
        const act = (name, label, title) => `<button type="button" class="btn small" data-act="${name}" title="${title}">${label}</button>`;
        return '<div class="dc-loop"><p class="hint">Drag a numbered point on the model, or choose it here.</p>'
            + '<div class="dc-points" role="group" aria-label="Points of this cut, in order round the limb"></div>'
            + '<p class="hint dc-point-what" aria-live="polite"></p>'
            + '<div class="dc-point-acts hidden"><div class="dc-acts">'
            + act('point-add', 'Add a point after it', 'Puts a new point half way to the next one')
            + act('point-remove', 'Remove it', 'Takes this point away. A curved cut needs at least 4.')
            + '</div><div class="dc-acts">'
            + act('point-out', '1 mm towards the part that moves', 'Moves this point 1 mm along the limb')
            + act('point-in', '1 mm towards the part that stays', 'Moves this point 1 mm back along the limb')
            + '</div></div>'
            + `<div class="dc-acts dc-back hidden">${act('points-back', 'Put the points back', 'Back to the points as they were when the cut last worked')}</div>`
            + '<label class="check dc-crease hidden"><input type="checkbox" data-f="crease"><span>Follow the crease</span></label></div>';
    }

    function editorHtml(cut) {
        const t = logic.tiltWords(cut);
        const radio = (value, label) => `<label class="check"><input type="radio" name="dcScope" data-f="scope" value="${value}"><span>${label}</span></label>`;
        return `<div class="dc-edit" role="group" aria-label="Change this cut">`
            + (cut.loop ? loopHtml() : '<p class="hint">Drag the round handles on the model, or type here.</p>'
                + box('moved', 'Move from where it was drawn (mm)') + box('tilt-a', t.a, 'min="-90" max="90" ') + box('tilt-b', t.b, 'min="-90" max="90" ')
                + `<div class="dc-scope" role="radiogroup" aria-label="How far the cut goes">${radio('limb', 'Through this limb only')}${radio('main', 'Through the whole model, small bits left on')}${radio('all', 'Through the whole model')}</div>`
                + '<p class="hint dc-limb-only hidden">A posable ball joins one limb, so its cut goes through this limb only.</p>')
            + '<label class="cut-inline"><span>Joint</span><select data-f="kind">'
            + '<option value="hand" hidden>Placed by hand</option>'
            + AUTO.filter(k => !cut.loop || !TURNS.includes(k)).map(k => `<option value="${k}">${k === 'none' ? 'None' : `Auto: ${JOINT[k].auto.toLowerCase()}`}</option>`).join('')
            + '</select></label>'
            + '<p class="hint dc-kind"></p>'
            + '<ul class="dc-joints" aria-label="Joints on this cut"></ul>'
            + '<div class="dc-motion hidden"><button type="button" class="btn small" data-act="motion" title="Measures how far the limb tilts each way before anything touches. Changes nothing.">Check how far it moves</button>'
            + '<div class="dc-motion-out" aria-live="polite"></div></div>'
            + '<div class="dc-acts"><button type="button" class="btn small" data-act="add">Add a joint</button>'
            + '<button type="button" class="btn small hidden" data-act="auto" title="Let Meshwright place the joints again. Your own placing is dropped.">Back to Auto</button></div>'
            + '<p class="hint dc-add-why hidden"></p></div>';
    }

    function jointHtml(items, i, frame, curved) {
        const j = items[i];
        const open = list.picked === j.id;
        const p = logic.placeWords(frame);
        const J = JOINT[j.kind];
        const size = (f, label) => `<label class="cut-inline"><span>${label} (mm) <small class="dc-fits" data-fits="${f}"></small></span>`
            + `<input type="number" data-f="${f}" min="0" step="0.5" placeholder="Auto" autocomplete="off"></label>`;
        return `<li class="dc-joint${open ? ' open' : ''}" data-joint="${html(j.id)}">`
            + `<button type="button" class="dc-joint-head" data-act="pick" aria-expanded="${open}"><span>${html(logic.jointTitle(items, i))}</span><span class="dc-joint-size"></span></button>`
            + `<ul class="dc-problems" data-problems="${html(j.id)}"></ul>`
            + (open ? '<div class="dc-joint-edit">'
                + `<label class="cut-inline"><span>Kind</span><select data-f="j-kind">${KINDS.filter(k => !curved || !TURNS.includes(k)).map(k => `<option value="${k}">${JOINT[k].label}</option>`).join('')}</select></label>`
                + (j.kind === 'posable' ? `<label class="cut-inline"><span>Fit</span><select data-f="fit">${Object.entries(FITS).map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select></label><p class="hint dc-fit"></p>` : '')
                + box('u', p.u) + box('v', p.v)
                + (j.kind === 'tab' ? box('angle_deg', 'Turn (°)', 'min="-180" max="180" ') + size('width_mm', 'Width') + size('thick_mm', 'Thickness')
                    : size('diameter_mm', j.kind === 'posable' ? 'Ball size' : 'Size across'))
                + (j.kind === 'ball' || j.kind === 'posable' ? '' : size('depth_mm', 'Depth'))
                + `<label class="cut-inline"><span>Clearance, each side (mm)</span><input type="number" data-f="clearance_mm" min="0" max="${logic.limit('clearance_mm', j.kind).max}" step="0.05" autocomplete="off" title="The room left round the ${J.peg} so it goes in. Empty: the gap a fit test strip gave for your printer, or the usual for its kind."></label>`
                + '<button type="button" class="link dc-strip" data-act="strip">Find your gap with a test strip</button>'
                + (j.kind === 'tab' ? '<label class="check"><input type="checkbox" data-f="ridge"><span>Click ridge, so it holds without glue</span></label>' : '')
                + (j.kind === 'posable' ? '<label class="cut-inline"><span>The ball is on</span><select data-f="side"><option value="">Auto</option>'
                    + '<option value="stays">Part that stays</option><option value="moves">Part that moves</option></select></label>' : '')
                + (j.kind === 'dowel' ? '' : `<p class="hint dc-side"></p>`)
                + `<div class="dc-acts">${j.kind === 'dowel' || j.kind === 'posable' ? '' : `<button type="button" class="btn small" data-act="flip">Swap which part has the ${J.peg}</button>`}`
                + `<button type="button" class="btn small" data-act="drop">Remove this ${J.one}</button></div></div>` : '')
            + '</li>';
    }

    /* Put back the focus a rebuild took, on the same control. */
    function keepFocus(root, rebuild) {
        const on = document.activeElement;
        const mark = on && root.contains(on) ? {
            row: (on.closest('li[data-id]') || { dataset: {} }).dataset.id, joint: (on.closest('li[data-joint]') || { dataset: {} }).dataset.joint,
            what: on.dataset.f ? `[data-f="${on.dataset.f}"]` : `[data-act="${on.dataset.act}"]${on.dataset.point ? `[data-point="${on.dataset.point}"]` : ''}`, value: on.type === 'radio' ? on.value : '',
        } : null;
        rebuild();
        if (!mark) return;
        let scope = mark.row ? root.querySelector(`li[data-id="${mark.row}"]`) || root : root;
        if (mark.joint) scope = scope.querySelector(`li[data-joint="${mark.joint}"]`) || scope;
        const back = scope.querySelector(mark.what + (mark.value ? `[value="${mark.value}"]` : ''));
        if (back) back.focus({ preventScroll: true });
    }

    let rowsDrawn = '', jointsDrawn = '';

    /* Opening one cut shuts the one above it: the button just pressed stays under the pointer
       instead of going up by everything that closed. Says how to put it back. */
    function keepPlace(root) {
        const on = document.activeElement;
        const panel = on && root.contains(on) && root.closest('.panel-scroll');
        if (!panel) return () => {};
        const top = on.getBoundingClientRect().top;
        return () => {
            const now = document.activeElement;
            if (root.contains(now)) panel.scrollTop += now.getBoundingClientRect().top - top;
        };
    }

    /* Built again only when a row comes, goes, opens or shuts; everything else is changed in
       place, and never under a press that has not been let go, so no click is lost. */
    function renderRows() {
        const root = $('drawList');
        let putBack = null;
        const cuts = list ? list.cuts : [];
        const sign = JSON.stringify([listKey, cuts.map(c => c.id), list && list.open]);
        if (sign !== rowsDrawn) {
            if (pressing) { again = true; return; }
            rowsDrawn = sign;
            jointsDrawn = '';
            putBack = keepPlace(root);
            keepFocus(root, () => { root.innerHTML = cuts.map(rowHtml).join(''); });
        }
        const cut = openCut();
        if (cut) renderJoints(root.querySelector(`li[data-id="${cut.id}"]`), cut);
        renderValues();
        renderShown();
        if (putBack) putBack();
    }

    function renderJoints(row, cut) {
        if (!row) return;
        const answer = list.answers[cut.id];
        const items = logic.items(cut, answer);
        if (!items) return;                  // Auto has not said yet: what was there stays, waiting
        // The only joint of a cut is open to start with, until it is folded.
        if (items.length === 1 && !list.folded && !items.some(j => j.id === list.picked)) list.picked = items[0].id;
        if (list.picked && !items.some(j => j.id === list.picked)) list.picked = '';
        const frame = answer && answer.res.frame;
        const sign = JSON.stringify([items.map(j => [j.id, j.kind]), list.picked, logic.placeWords(frame)]);
        if (sign === jointsDrawn) return;
        if (pressing) { again = true; return; }
        jointsDrawn = sign;
        keepFocus(row, () => { row.querySelector('.dc-joints').innerHTML = items.map((_, i) => jointHtml(items, i, frame, !!cut.loop)).join(''); });
    }

    /* A box is never written over while it is being typed in. */
    function put(node, value) {
        if (!node) return;
        const text = String(value);
        if (node.type === 'checkbox') node.checked = !!value;
        else if (node.value !== text && !(document.activeElement === node && node.dataset.typing)) node.value = text;
    }

    function putText(node, text) { if (node && node.textContent !== text) node.textContent = text; }

    function putProblems(node, problems, waiting) {
        if (!node) return;
        const text = problems.map(p => `<li class="dc-${p.level}"><strong>${p.level === 'stop' ? 'Needs a change. ' : 'Good to know. '}</strong>${html(p.message)}</li>`).join('');
        if (node.dataset.said !== text) { node.dataset.said = text; node.innerHTML = text; }
        node.classList.toggle('pending', waiting);
    }

    /* The points of the open curved cut. Built again only when their number changes. */
    function renderLoop(row, cut) {
        const points = logic.loopPoints(cut), n = points.length, holder = row.querySelector('.dc-points');
        if (list.point >= n) list.point = -1;
        if (holder.dataset.n !== String(n)) {
            if (pressing) again = true;
            else {
                holder.dataset.n = String(n);
                keepFocus(row, () => {
                    holder.innerHTML = points.map((_, i) => `<button type="button" class="btn small" data-act="point" data-point="${i}" aria-pressed="false" `
                        + `aria-label="Point ${i + 1} of ${n}">${i + 1}</button>`).join('');
                });
            }
        }
        const at = list.point, chosen = at >= 0, draft = cut.draft;
        holder.querySelectorAll('[data-point]').forEach(b => b.setAttribute('aria-pressed', Number(b.dataset.point) === at ? 'true' : 'false'));
        const what = row.querySelector('.dc-point-what');
        what.classList.toggle('pending', !!draft && !draft.error);
        putText(what, draft && draft.error ? 'Move, add or remove a point, or put them back as they were.'
            : !chosen ? `${n} points. Choose one to move it, remove it, or add another after it.`
            : n <= LOOP_MIN ? `Point ${at + 1} of ${n}. A curved cut needs at least ${LOOP_MIN}, so none can be removed.`
            : n >= LOOP_MAX ? `Point ${at + 1} of ${n}, the most a curved cut can have.` : `Point ${at + 1} of ${n}.`);
        row.querySelector('.dc-point-acts').classList.toggle('hidden', !chosen);
        const label = (act, text, off) => {
            const b = row.querySelector(`[data-act="${act}"]`);
            b.setAttribute('aria-label', text);
            b.disabled = off;
        };
        label('point-add', `Add a point after it: point ${at + 1}`, !chosen || n >= LOOP_MAX);
        label('point-remove', `Remove it: point ${at + 1}`, !chosen || n <= LOOP_MIN);
        label('point-out', `1 mm towards the part that moves: point ${at + 1}`, !chosen);
        label('point-in', `1 mm towards the part that stays: point ${at + 1}`, !chosen);
        row.querySelector('.dc-back').classList.toggle('hidden', !draft || !draft.error);
        row.querySelector('.dc-crease').classList.toggle('hidden', !canCrease());
        put(row.querySelector('[data-f="crease"]'), logic.creaseOf(cut));
    }

    function renderValues() {
        for (const cut of list ? list.cuts : []) {
            const row = $('drawList').querySelector(`li[data-id="${cut.id}"]`);
            if (!row) continue;
            const f = name => row.querySelector(`[data-f="${name}"]`);
            const answer = list.answers[cut.id] || null;
            const fresh = logic.isFresh(cut, answer);
            const open = list.open === cut.id;
            const items = logic.items(cut, answer);
            const problems = cut.ticked || open || (cut.draft && cut.draft.error) ? logic.saidOf(cut, answer) : [];
            const title = id => { const i = (items || []).findIndex(j => j.id === id); return i >= 0 ? logic.jointTitle(items, i) : ''; };

            // A box with a number that cannot be used keeps it, and says why, until it is put right.
            const putNumber = (node, jointId, value) => {
                if (node && !list.typed[logic.typedKey(cut.id, jointId, node.dataset.f)]) put(node, value);
            };
            if (open) renderTyped(row, cut);

            row.classList.toggle('off', !cut.ticked);
            put(f('ticked'), cut.ticked);
            f('ticked').setAttribute('aria-label', `Make ${cut.name}`);
            put(f('name'), cut.name);
            putText(row.querySelector('.dc-what'), logic.describe(cut, answer));
            row.querySelector('.dc-unticked').classList.toggle('hidden', cut.ticked);
            for (const [act, label] of [['open', open ? 'Close' : 'Change'], ['show', 'Show'], ['remove', 'Remove']]) {
                row.querySelector(`[data-act="${act}"]`).setAttribute('aria-label', `${label} ${cut.name}`);
            }
            // A joint's problem is said beside the joint; with the row shut, here, with its name.
            const listed = new Set(open ? [...row.querySelectorAll('li[data-joint]')].map(n => n.dataset.joint) : []);
            putProblems(row.querySelector('[data-problems=""]'), problems.filter(p => !listed.has(p.joint))
                .map(p => (p.joint && title(p.joint) ? { ...p, message: `${title(p.joint)}: ${p.message}` } : p)), !fresh && !(cut.draft && cut.draft.error));
            if (!open) continue;

            const posable = logic.isPosable(cut);
            if (cut.loop) renderLoop(row, cut);
            else {
                putNumber(f('moved'), '', logic.num(cut.moved));
                putNumber(f('tilt-a'), '', logic.num(cut.tilt.a));
                putNumber(f('tilt-b'), '', logic.num(cut.tilt.b));
                row.querySelectorAll('[data-f="scope"]').forEach(r => { r.checked = r.value === cut.scope; r.disabled = posable && r.value !== 'limb'; });
                row.querySelector('.dc-limb-only').classList.toggle('hidden', !posable);
            }
            const hand = cut.joint.mode === 'hand';
            put(f('kind'), hand ? 'hand' : cut.joint.kind);
            const waiting = !items && cut.ticked;
            putText(row.querySelector('.dc-kind'), hand && posable ? 'You changed this joint. Boxes left empty are still worked out for you.'
                : hand ? 'You placed these joints. They stay where you put them.'
                : !cut.ticked && !fresh ? 'Tick this cut to have it checked and see its joints.'
                    : waiting ? 'Placing the joints…' : WHAT[cut.joint.kind]);
            row.querySelector('[data-act="auto"]').classList.toggle('hidden', !hand);
            const why = waiting || !cut.ticked ? '' : logic.addProblem(cut, answer);
            const addButton = row.querySelector('[data-act="add"]');
            addButton.disabled = !!logic.addProblem(cut, answer);
            addButton.classList.toggle('hidden', posable);
            renderMotion(row, cut, answer, fresh);
            const note = row.querySelector('.dc-add-why');
            putText(note, fresh ? why : '');
            note.classList.toggle('hidden', !fresh || !why);

            const joints = row.querySelector('.dc-joints');
            joints.classList.toggle('pending', !items);
            joints.querySelectorAll('input, select, button').forEach(n => { n.disabled = !items; });
            (items || []).forEach(j => {
                const li = joints.querySelector(`li[data-joint="${j.id}"]`);
                if (!li) return;
                const g = name => li.querySelector(`[data-f="${name}"]`);
                const said = ((answer && answer.res.joints) || []).find(x => x.id === j.id && x.kind === j.kind) || {};
                const sized = { ...j };
                for (const k of ['width_mm', 'thick_mm', 'diameter_mm', 'depth_mm']) if (!sized[k]) sized[k] = said[k];
                putText(li.querySelector('.dc-joint-size'), logic.size(sized));
                putProblems(li.querySelector('[data-problems]'), problems.filter(p => p.joint === j.id), !fresh);
                put(g('j-kind'), j.kind);
                for (const k of ['u', 'v', 'angle_deg']) putNumber(g(k), j.id, logic.num(j[k]));
                put(g('fit'), logic.fitOf(cut));
                put(g('side'), j.flip == null ? '' : j.flip ? 'moves' : 'stays');
                for (const k of ['width_mm', 'thick_mm', 'diameter_mm', 'depth_mm']) {
                    if (!g(k)) continue;
                    putNumber(g(k), j.id, j[k] ? logic.num(j[k]) : '');
                    g(k).placeholder = logic.num(said[k]) || 'Auto';
                    const fit = said.limits && said.limits[k];
                    putText(li.querySelector(`[data-fits="${k}"]`), Array.isArray(fit) && fit[1] >= fit[0] ? `${logic.num(fit[0])} to ${logic.num(fit[1])} fits` : '');
                }
                putNumber(g('clearance_mm'), j.id, j.clearance_mm == null ? '' : logic.num(j.clearance_mm));
                if (g('clearance_mm')) g('clearance_mm').placeholder = logic.num(said.clearance_mm) || 'Usual';
                put(g('ridge'), j.ridge);
                if (li.querySelector('.dc-side')) putText(li.querySelector('.dc-side'), j.kind === 'posable' ? logic.ballLine(j.flip, said.flip) : logic.sideLine(j));
                putText(li.querySelector('.dc-fit'), FIT_WHAT[logic.fitOf(cut)]);
            });
        }
    }

    /* What is wrong with a number, under the box it was typed in. */
    function renderTyped(row, cut) {
        row.querySelectorAll('input[type="number"][data-f]').forEach(node => {
            const joint = (node.closest('li[data-joint]') || { dataset: {} }).dataset.joint;
            const said = list.typed[logic.typedKey(cut.id, joint, node.dataset.f)];
            const label = node.closest('label'), next = label.nextElementSibling;
            const note = next && next.classList.contains('dc-typed') ? next : null;
            if (said ? note && note.textContent === said.error : !note) return;
            if (pressing) { again = true; return; }      // it would move what is being pressed
            if (!said) {
                node.removeAttribute('aria-invalid');
                note.remove();
                return;
            }
            node.setAttribute('aria-invalid', 'true');
            // Built again, the box has what was typed in it. Words in it are gone: the browser never says them.
            if (said.text && node.value !== said.text && document.activeElement !== node) node.value = said.text;
            if (note) { note.textContent = said.error; return; }
            const line = document.createElement('p');
            line.className = 'cut-note dc-typed';
            line.setAttribute('role', 'alert');
            line.textContent = said.error;
            label.after(line);
        });
    }

    /* ---------- the rest of the section ---------- */
    const verdict = fresh => logic.ready({ cuts: list.cuts, answers: list.answers, fresh, error: fresh ? list.error : '', busy: making(),
        typed: list.typed, pressed: !!pressed });

    function render() {
        if (holding) { again = true; return; }
        const able = CALLS.every(bridge), here = usable(), ready = here && able;
        if (list) list.typed = logic.typedLeft(list.typed, list.cuts, list.answers);
        const button = $('btnDrawCut'), curve = $('btnDrawCurve'), loop = looping();
        button.disabled = !ready || busy() || loop;
        putText(button, drawing && !loop ? 'Stop drawing' : list && list.cuts.length ? 'Draw another cut' : 'Draw a cut');
        button.setAttribute('aria-pressed', drawing && !loop ? 'true' : 'false');
        button.classList.toggle('active', !!drawing && !loop);
        // Not offered by an engine older than this window.
        curve.classList.toggle('hidden', !able || !bridge('cut_from_loop'));
        curve.disabled = !ready || busy() || (!!drawing && !loop);
        putText(curve, loop ? 'Stop drawing' : 'Draw a curved cut');
        curve.setAttribute('aria-pressed', loop ? 'true' : 'false');
        curve.classList.toggle('active', loop);
        // Not offered by an engine older than this window.
        $('btnDrawSuggest').classList.toggle('hidden', !able || !bridge('suggest_cuts'));
        $('drawPosableBox').classList.toggle('hidden', !able || !bridge('suggest_cuts'));
        $('btnDrawSuggest').disabled = !ready || busy() || loop || filing;
        $('drawPosable').disabled = suggesting;
        putText($('btnDrawSuggest'), suggesting ? 'Looking for places to cut…' : 'Suggest cuts');
        $('btnDrawLevel').disabled = !ready || busy() || loop;
        $('btnDrawOpen').classList.toggle('hidden', !able || !bridge('open_cuts'));
        $('btnDrawOpen').disabled = !ready || busy() || loop || filing;
        $('btnDrawStore').classList.toggle('hidden', !able || !bridge('save_cuts') || !(list && list.cuts.length));
        $('btnDrawStore').disabled = !ready || busy() || loop || filing;
        $('btnDrawStoreMade').classList.toggle('hidden', !bridge('save_cuts') || !resultKey || resultKey !== listKey);
        $('btnDrawStoreMade').disabled = !ready || busy() || loop || filing;
        renderTools(loop);
        putText($('drawState'), message || (!hasModel() ? 'Open a model, then draw a cut on it.'
            : api() && !able ? MISSING : ''));
        $('drawBanner').classList.toggle('hidden', !drawing);
        putText($('drawBannerText'), drawing && drawing.asked ? 'Working out the cut…' : loop ? logic.loopBanner(drawing.loop.length) : drawing && drawing.a ? 'Now click the other side' : 'Click one side of the limb');

        const some = !!list && list.cuts.length > 0;
        $('drawBody').classList.toggle('hidden', !some);
        $('drawList').inert = making() || (some && !here);
        renderRows();
        if (!some) return;

        const n = ticked().length;
        const fresh = isFresh();
        const now = verdict(fresh);
        putText($('drawParts'), n ? logic.partsLine(n, list.parts) : '');
        $('drawParts').classList.toggle('pending', !fresh);
        // Pressed for Done, Make would drop the points being clicked.
        putText($('drawReady'), loop ? 'Finish the curved cut first: press Done, or Stop drawing.' : now.line);
        $('drawReady').className = `dc-ready${now.kind && !loop ? ` ${now.kind}` : ''}`;
        $('btnDrawAgain').classList.toggle('hidden', now.kind !== 'error' || loop);
        $('btnDrawMake').disabled = loop || !here || !now.ok || !bridge('make_cuts');
        putText($('btnDrawMake'), making() ? 'Making the cuts…' : logic.makeLabel(n));
        renderSavings(n, now);
    }

    /* Done, Take back and Follow the crease, while the points of a curved cut are being clicked. */
    function renderTools(loop) {
        const n = loop && !drawing.asked ? drawing.loop.length : 0;
        $('drawLoopTools').classList.toggle('hidden', !loop);
        $('btnDrawDone').disabled = $('btnDrawBannerDone').disabled = n < LOOP_MIN;
        $('btnDrawBannerDone').classList.toggle('hidden', !loop);
        $('btnDrawBack').disabled = !n;
        $('drawCreaseBox').classList.toggle('hidden', !canCrease());
        $('drawCreaseHint').classList.toggle('hidden', !canCrease());
        $('drawCrease').checked = crease;
        $('drawCrease').disabled = !!drawing && drawing.asked;
    }

    function renderSavings(n, now) {
        const s = list.savings;
        const old = outOfDate(list, s);
        $('btnDrawSavings').disabled = !usable() || list.working || busy() || !now.ok;
        putText($('btnDrawSavings'), list.working ? 'Working out the savings…' : s ? 'Work out the savings again' : 'Work out the savings');
        const lines = !s ? '' : (old && !s.error ? '<p class="cut-note dc-old">Out of date: something has changed since. Work them out again.</p>' : '')
            + (s.error ? (old ? '' : `<p class="cut-note">${html(s.error)}</p>`)
                : `<div class="cut-line${old ? ' pending' : ''}">${s.said.lines.map(l => `<div>${html(l)}</div>`).join('')}<div class="dc-said">${html(s.said.note)}</div></div>`);
        const out = $('drawSavings');
        if (out.dataset.said !== lines) { out.dataset.said = lines; out.innerHTML = lines; }
    }

    /* What the savings, or how far a ball moves, were worked out for. */
    const workedKey = of => logic.savingsKey(of.cuts, unitNow(), printerNow(of.cuts), logic.fitted(of.cuts, of.answers));
    /* What went wrong is said until the cuts change; the joints being looked at again does not unsay it. */
    const failedKey = of => logic.savingsKey(of.cuts, unitNow(), printerNow(of.cuts));
    const outOfDate = (of, worked) => !!worked && worked.key !== (worked.error ? failedKey(of) : workedKey(of));

    async function workOutSavings() {
        const fn = bridge('cuts_savings');
        const mine = list;
        if (!fn || !mine || !usable() || mine.working || busy() || !ticked().length) return;
        const key = workedKey(mine), failed = failedKey(mine), model = listKey;
        mine.working = true;
        render();
        let res;
        try {
            res = await fn(logic.sent(mine.cuts), unitNow(), printerId());
        } catch (e) {
            res = { success: false, error: `The savings could not be worked out: ${e && e.message ? e.message : e}. Try again.` };
        }
        mine.working = false;
        if (ofAnotherStep(res, model)) res = { success: false, error: 'The model changed while the savings were being worked out. Work them out again.' };
        // Kept with the list it was asked for, whichever is on screen by now.
        if (res && !res.stale) {
            mine.savings = res.success ? { key, said: logic.savings(res) }
                : { key: failed, error: words(res.error) || 'The savings could not be worked out. Try again.' };
        }
        render();
    }

    /* ---------- how far a posable ball moves ---------- */
    /* The directions found for the open cut, while they still hold. */
    function motionRows() {
        const cut = openCut(), m = cut && cut.ticked ? list.motion[cut.id] : null;
        return m && m.said && m.key === workedKey(list) ? m.said.rows : null;
    }

    function renderMotion(row, cut, answer, fresh) {
        const box = row.querySelector('.dc-motion');
        const posable = logic.isPosable(cut);
        box.classList.toggle('hidden', !posable);
        if (!posable) return;
        const m = list.motion[cut.id];
        const mine = list.moving === cut.id;
        const button = box.querySelector('[data-act="motion"]');
        button.disabled = !usable() || !!list.moving || busy() || !!cut.draft || Object.values(list.typed).some(t => t.cut === cut.id) || !cut.ticked || !fresh || !bridge('check_motion')
            || logic.problems(answer).some(p => p.level === 'stop');
        putText(button, mine ? 'Checking how far it moves…' : m && m.said ? 'Check again how far it moves' : 'Check how far it moves');
        const old = outOfDate(list, m);
        let out = '';
        if (!bridge('check_motion')) out = `<p class="cut-note">${html(NO_MOTION)}</p>`;
        else if (m && m.error) out = old ? '' : `<p class="cut-note">${html(m.error)}</p>`;
        else if (m) {
            const s = m.said;
            out = (old ? '<p class="cut-note dc-old">Out of date: something has changed since. Check it again.</p>' : '')
                + `<div class="cut-line${old ? ' pending' : ''}">${s.lines.map(l => `<div>${html(l)}</div>`).join('')}`
                + (s.pull ? `<div${s.pull.stuck ? ' class="dc-stuck"' : ''}>${html(s.pull.text)}</div>` : '')
                + s.notes.map(l => `<div class="dc-said">${html(l)}</div>`).join('')
                + '<div class="dc-said">Worked out from the shapes, not from a print.</div></div>';
        }
        const node = box.querySelector('.dc-motion-out');
        if (node.dataset.said !== out) { node.dataset.said = out; node.innerHTML = out; }
    }

    async function checkMotion(cut) {
        const fn = bridge('check_motion');
        const mine = list;
        if (!fn || !mine || !usable() || mine.moving || busy()) return;
        const key = workedKey(mine), failed = failedKey(mine);
        mine.moving = cut.id;
        render();
        let res;
        try {
            res = await fn(logic.sent(mine.cuts), cut.id, unitNow(), printerId());
        } catch (e) {
            res = { success: false, error: `How far it moves could not be checked: ${e && e.message ? e.message : e}. Try again.` };
        }
        mine.moving = '';
        // Kept with the list it was asked for. An answer about the cuts as they were is dropped.
        if (res && !res.stale && mine.cuts.includes(cut) && list === mine) {
            if (workedKey(mine) !== key) mine.motion[cut.id] = { key: failedKey(mine), error: 'Something changed while this was being checked. Check it again.' };
            else mine.motion[cut.id] = res.success ? { key, said: logic.motion(res) }
                : { key: failed, error: words(res.error) || 'How far it moves could not be checked. Try again.' };
        }
        render();
        paint();
    }

    /* ---------- making the cuts ---------- */
    function stopChecking() {
        if (!checking) return;
        checking = false;
        if (app().dismissToast) app().dismissToast('draw-after');
    }

    /* The cuts exactly as they are, names and all. */
    const listNow = () => JSON.stringify([askKeyNow(), logic.sent(list.cuts)]);

    /* Make, pressed straight after typing, goes on once the check of what was typed is back, if
       nothing has changed since the press. With something wrong, that is shown and nothing is made. */
    function goOn() {
        const was = pressed;
        if (!was) return;
        pressed = null;
        if (usable() && was.of === list && was.key === listNow() && isFresh()) make();
        render();
    }

    async function make() {
        const fn = bridge('make_cuts');
        if (!fn || !list || !usable() || busy() || drag || looping()) return;
        stopDrawing();
        const mine = list;
        const now = verdict(isFresh());
        if (!now.ok) {
            if (now.kind === 'wait' && !ticked().some(c => c.draft)) { pressed = { of: mine, key: listNow() }; ask(0); }
            render();
            return;
        }
        pressed = null;
        const asked = copy(ticked());
        const { tab, step } = logic.modelOf(listKey);
        clearError();
        clearResult();
        clearShown(true);
        mine.making = true;
        message = '';
        render();
        paint();
        setStatus('Making the cuts…');
        let res;
        try {
            res = await fn(logic.sent(asked), null, null, unitNow(), printerId(), tab, step);
        } catch (e) {
            res = { success: false, error: `Making the cuts stopped: ${e && e.message ? e.message : e}. Nothing was changed.` };
        }
        stopChecking();
        // Its tab was left: tabs.js says what came of it, and the tab on screen is none of its business.
        if (res && res.stale) { mine.making = false; setStatus('', 'ok'); render(); paint(); return; }
        if (!res || !res.success) {
            mine.making = false;
            showError(words(res && res.error) || 'The cuts could not be made. Nothing was changed. Untick one and try again.');
            render();
            paint();
            return;
        }
        // The list stays with the step it was drawn on: Undo goes back there and finds it.
        if (window.meshwrightCut && window.meshwrightCut.restart) window.meshwrightCut.restart();
        const shown = !app().showModel || app().showModel(res);
        mine.making = false;
        if (!shown) { render(); paint(); return; }
        follow();
        const said = logic.made(res, asked);
        resultKey = listKey;
        message = `${said.status} ${said.undo}`;
        $('drawResult').innerHTML = said.lines.map((line, i) => `<div class="cut-result-line${i ? ' muted' : ''}">${html(line)}</div>`).join('')
            + said.notes.map(note => `<div class="print-doubt cut-result-note"><strong>Check this. </strong>${html(note)}</div>`).join('');
        $('drawResult').classList.remove('hidden');
        setStatus(`${said.status} Undo puts it back.`, said.notes.length ? 'rejected' : 'ok', said.notes.length ? 8000 : 5000);
        render();
        paint();
        $('drawResult').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        // The button pressed has gone with the list: the keyboard carries on from Draw a cut.
        if (!document.activeElement || document.activeElement === document.body) $('btnDrawCut').focus({ preventScroll: true });
    }

    /* ---------- following the model ---------- */
    /* The list on screen is always the one for the tab and the step on screen. */
    function follow() {
        if (away) return;
        const key = modelKey();
        if (key !== listKey) {
            const before = listKey, had = list;
            stopDrawing();
            visit++;
            drag = null;
            pressed = null;
            shownId = '';
            poseBefore = poseShown = null;
            asker.reset();
            listKey = key;
            list = lists.get(key) || null;
            clearError();
            if (resultKey !== key) clearResult();
            message = '';
            const sameTab = before && key && before.split('#')[0] === key.split('#')[0];
            if (sameTab && !(had && had.making)) {
                if (list && list.cuts.length) message = `Your ${list.cuts.length === 1 ? 'cut is' : `${list.cuts.length} cuts are`} back in the list.`;
                else if (had && had.cuts.length) message = logic.putAway(before, key);
            }
            const u = unitNow();
            if (list && list.unit !== u) { logic.rescale(list.cuts, list.unit, u); list.unit = u; }
        }
        render();
        paint();
        ask(0);
        settle(list);           // points changed before the model was left are still to be settled
    }

    /* Every model result, and a model closed (null). `view` is how it is being shown: a file
       just opened has none, and starts its tab's steps over. */
    function refresh(res, view) {
        if (!$('drawFold')) return;
        away = false;
        if (res && !view && /^(load|recover)/.test(String(res.operation || ''))) {
            const mine = `${tabNow()}#`;
            for (const k of [...lists.keys()]) if (k.startsWith(mine)) lists.delete(k);
            if (listKey.startsWith(mine)) { listKey = ''; list = null; }
        }
        follow();
    }

    /* Another tab is about to show. Its list stays with it; nothing of it stays in the view. */
    function leave() {
        stopDrawing();
        clearShown(true);
        visit++;
        if (drag && drag.cut) putBack(drag);
        drag = null;
        pressed = null;
        holding = false;
        asker.reset();
        away = true;
        painted = false;
        const v = viewer();
        if (v && v.hideDrawnCuts) v.hideDrawnCuts();
        render();               // its buttons stay off until the next model is here
    }

    /* How many cuts are drawn on this tab's model as it is, and not made: for tabs.js, which asks
       before it closes the tab, and app.js, before another file takes its place. */
    function unmade(tab, step) {
        const of = lists.get(`${tab}#state #${step}`);
        return of ? of.cuts.length : 0;
    }

    /* ---------- what the person does in the list ---------- */

    function onChange(e) {
        const node = e.target;
        const row = node.closest && node.closest('li[data-id]');
        const cut = row && cutOf(row.dataset.id);
        const f = node.dataset && node.dataset.f;
        if (!cut || !f || !usable() || making()) return;
        delete node.dataset.typing;
        const jointId = (node.closest('li[data-joint]') || { dataset: {} }).dataset.joint;
        const answer = list.answers[cut.id] || null;
        if (f === 'ticked') { cut.ticked = node.checked; changed(0); return; }
        if (f === 'name') { cut.name = logic.name(node.value, cut.name); node.value = cut.name; changed(); return; }
        if (f === 'scope') { cut.scope = logic.scopeOf(node.value); changed(0); return; }
        if (f === 'crease') { if (cut.loop) changeLoop(cut, { crease: node.checked }); return; }
        if (f === 'kind') { logic.toAuto(cut, node.value); unpick(); changed(0); return; }
        let ok = true;
        if (f === 'fit') ok = logic.edit(cut, answer, jointId, { fit: node.value === 'free' ? 'free' : 'hold' });
        else if (f === 'side') ok = logic.edit(cut, answer, jointId, { flip: node.value === '' ? null : node.value === 'moves' });
        else if (f === 'j-kind') ok = logic.edit(cut, answer, jointId, { kind: node.value });
        else if (f === 'ridge') ok = logic.edit(cut, answer, jointId, { ridge: node.checked });
        else {
            // A number box that holds something else reads as empty: the browser knows better.
            const bad = !!(node.validity && node.validity.badInput);
            const kind = jointId ? ((logic.items(cut, answer) || []).find(j => j.id === jointId) || {}).kind : '';
            const got = logic.typed(bad ? 'x' : node.value, logic.limit(f, kind));
            const key = logic.typedKey(cut.id, jointId, f);
            if (!got.ok) {
                list.typed[key] = { cut: cut.id, joint: jointId || '', kind, f, text: bad ? '' : node.value, error: got.error };
                pressed = null;
                render();
                return;
            }
            delete list.typed[key];
            if (f === 'moved') logic.move(cut, got.value, per());
            else if (f === 'tilt-a' || f === 'tilt-b') logic.tilt(cut, f.slice(-1), got.value);
            else ok = logic.edit(cut, answer, jointId, { [f]: got.value });
        }
        if (ok) changed();
        else render();
    }

    function onAct(e) {
        const b = e.target.closest && e.target.closest('button[data-act]');
        const row = b && b.closest('li[data-id]');
        const cut = row && cutOf(row.dataset.id);
        if (!cut || !usable() || making()) return;
        const act = b.dataset.act;
        const answer = list.answers[cut.id] || null;
        const jointId = (b.closest('li[data-joint]') || { dataset: {} }).dataset.joint;
        const open = () => $('drawList').querySelector(`li[data-id="${cut.id}"]`);
        if (act === 'open') {
            list.open = list.open === cut.id ? '' : cut.id;
            unpick();
            render();
            paint();
        } else if (act === 'remove' && e.detail > 1) {
            // The second click of a double click: the next cut's Remove is under the pointer by now.
        } else if (act === 'show') toggleShown(cut);
        else if (act === 'motion') checkMotion(cut);
        else if (act === 'remove') {
            if (shownId === cut.id) clearShown(true);
            const at = list.cuts.indexOf(cut);
            list.cuts.splice(at, 1);
            delete list.answers[cut.id];
            delete list.motion[cut.id];
            if (list.open === cut.id) { list.open = ''; unpick(); }
            changed(0);
            message = `${cut.name} removed.`;
            render();
            const next = list.cuts[Math.min(at, list.cuts.length - 1)];
            const to = next ? $('drawList').querySelector(`li[data-id="${next.id}"] [data-act="remove"]`) : $('btnDrawCut');
            if (to) to.focus({ preventScroll: true });
        } else if (act.startsWith('point')) actOnPoint(cut, act, b, e);
        else if (act === 'pick') {
            list.folded = list.picked === jointId;
            list.picked = list.folded ? '' : jointId;
            render();
            paint();
        } else if (act === 'add') {
            const id = logic.add(cut, answer, per());
            if (id) { list.picked = id; changed(0); }
        } else if (act === 'auto') {
            logic.toAuto(cut);
            unpick();
            changed(0);
            const to = open().querySelector('[data-f="kind"]');
            if (to) to.focus({ preventScroll: true });
        } else if (act === 'flip') {
            const j = (logic.items(cut, answer) || []).find(x => x.id === jointId);
            if (j && logic.edit(cut, answer, jointId, { flip: !j.flip })) changed(0);
        } else if (act === 'strip') {
            const j = (logic.items(cut, answer) || []).find(x => x.id === jointId);
            if (j && window.meshwrightFitStrip) window.meshwrightFitStrip.open(j.kind === 'posable' ? `posable_${logic.fitOf(cut)}` : j.kind);
        } else if (act === 'drop') {
            if (!logic.remove(cut, answer, jointId)) return;
            unpick();
            changed(0);
            const to = open().querySelector('[data-act="pick"], [data-act="add"]');
            if (to) to.focus({ preventScroll: true });
        }
    }

    function actOnPoint(cut, act, b, e) {
        if (!cut.loop || drag) return;
        const i = list.point, n = logic.loopPoints(cut).length;
        if (act === 'points-back') {
            cut.draft = null;
            list.point = -1;
            changed(0);
            focusPoint(cut, 0);
            return;
        }
        if (act === 'point') {
            const to = Number(b.dataset.point);
            list.point = i === to ? -1 : to;
            render();
            paint();
            return;
        }
        if (i < 0 || i >= n) return;
        // The second click of a double click does not add, or remove, another.
        const twice = e.detail > 1;
        if (act === 'point-remove') { if (!twice) removePoint(cut, i); }
        else if (act === 'point-add') {
            if (n >= LOOP_MAX || twice) return;
            const to = logic.between(cut, list.answers[cut.id], i);
            list.point = i + 1;
            changeLoop(cut, { insert: i, to });
        } else changeLoop(cut, { move: i, to: add(logic.loopPoints(cut)[i], cut.drawn.normal, (act === 'point-out' ? 1 : -1) / per()) });
    }

    function removePoint(cut, i) {
        const n = logic.loopPoints(cut).length;
        if (!(i >= 0 && i < n) || n <= LOOP_MIN) return;
        list.point = -1;
        changeLoop(cut, { remove: i });
        focusPoint(cut, Math.min(i, n - 2));
    }

    function focusPoint(cut, i) {
        const to = $('drawList').querySelector(`li[data-id="${cut.id}"] [data-act="point"][data-point="${i}"]`);
        if (to) to.focus({ preventScroll: true });
    }

    /* ---------- wiring ---------- */
    document.addEventListener('DOMContentLoaded', () => {
        if (!$('drawFold')) return;
        $('btnDrawCut').addEventListener('click', () => { if (drawing) stopDrawing(); else startDrawing(false); });
        $('btnDrawCurve').addEventListener('click', () => { if (looping()) stopDrawing(); else if (!drawing) startDrawing(true); });
        $('btnDrawDone').addEventListener('click', finishLoop);
        $('btnDrawBannerDone').addEventListener('click', finishLoop);
        $('btnDrawBack').addEventListener('click', takeBack);
        $('drawCrease').addEventListener('change', () => { crease = $('drawCrease').checked; });
        $('btnDrawLevel').addEventListener('click', addLevel);
        $('btnDrawSuggest').addEventListener('click', suggestCuts);
        $('btnDrawOpen').addEventListener('click', openCuts);
        $('btnDrawStore').addEventListener('click', () => storeCuts(false));
        $('btnDrawStoreMade').addEventListener('click', () => storeCuts(true));
        $('btnDrawStop').addEventListener('click', stopDrawing);
        $('btnDrawAgain').addEventListener('click', () => { if (!list || !usable()) return; list.error = ''; list.freshKey = ''; render(); ask(0); asker.again(); });
        $('btnDrawSavings').addEventListener('click', workOutSavings);
        $('btnDrawMake').addEventListener('click', make);
        // A number just typed is taken as the pointer goes down here. Nothing is switched off or
        // moved until it is let go, or the click would be lost.
        $('btnDrawMake').addEventListener('pointerdown', () => { holding = true; });
        window.addEventListener('blur', () => { if (holding) { holding = false; render(); } });

        const root = $('drawList');
        root.addEventListener('change', onChange);
        root.addEventListener('click', onAct);
        root.addEventListener('input', e => { if (e.target.dataset.f) e.target.dataset.typing = '1'; });
        root.addEventListener('focusout', e => { if (e.target.dataset.f) delete e.target.dataset.typing; });
        root.addEventListener('keydown', e => {
            // Enter in a box takes what was typed, as leaving it does.
            if (e.key === 'Enter' && e.target.matches('input[type="text"], input[type="number"]')) {
                e.preventDefault();
                // Nothing typed, nothing to take: the joints Meshwright placed stay its own.
                if (e.target.dataset.typing) onChange(e);
            }
            // On a numbered point these take that point away; elsewhere they offer to close the model.
            if ((e.key === 'Delete' || e.key === 'Backspace') && e.target.dataset.act === 'point') {
                e.preventDefault();
                e.stopPropagation();
                const cut = openCut();
                if (cut && cut.loop && usable() && !making() && !drag && !e.repeat) removePoint(cut, Number(e.target.dataset.point));
            }
        });
        root.addEventListener('pointerdown', () => { pressing = true; });
        for (const type of ['pointerup', 'pointercancel']) {
            window.addEventListener(type, () => setTimeout(() => {
                pressing = holding = false;
                if (again) { again = false; render(); }
            }, 0));
        }

        // One thing at a time in the view: what is being worked in is what it shows.
        for (const type of ['focusin', 'pointerdown']) {
            $('cutDrawPart').addEventListener(type, comeForward);
            for (const id of ['cutSplitPart', 'cutFigurePart', 'cutFlatPart']) if ($(id)) $(id).addEventListener(type, stepBack);
        }
        for (const id of ['drawFold', 'cutFold']) {
            $(id).addEventListener('toggle', () => {
                if (!isOpen()) stopDrawing();
                paint();
                ask(0);
            });
        }
        document.addEventListener('keydown', e => {
            const ours = e.key === 'Escape' || (looping() && (LOOP_KEYS.includes(e.key) || undoKey(e)));
            if (!ours || e.defaultPrevented) return;
            if (document.querySelector('.modal:not(.hidden), .ctx-menu')) return;
            if (e.key !== 'Escape') {
                if (!loopKey(e)) return;
                e.preventDefault();
                e.stopPropagation();
                return;
            }
            const v = viewer();
            if (drag && v) v.endDrawnDrag(false);
            else if (drawing) stopDrawing();
            else if (shownId) clearShown(true);
            else return;
            e.preventDefault();
            e.stopPropagation();
        }, true);

        if ($('selUnit')) $('selUnit').addEventListener('change', newUnit);
        // Another printer, the same one edited, or one whose kept gaps were changed elsewhere.
        for (const type of ['meshwright:printer', 'meshwright:my-printers']) {
            document.addEventListener(type, () => {
                printerTurn++;
                pressed = null;
                if (list) { render(); ask(0); }
            });
        }
        document.addEventListener('meshwright:progress', e => {
            const ev = (e && e.detail) || {};
            if (!making() || ev.operation !== 'make_cuts' || (ev.tab_id && String(ev.tab_id) !== tabNow()) || ev.state !== 'done' || checking || !app().toast) return;
            checking = true;
            app().toast('draw-after', { kind: 'busy', sticky: true, title: 'Checking the parts',
                body: 'Measuring the model again and redrawing the view. A large model takes a little while.' });
        });
        // A step of the model that comes by no model result (a filament added, say).
        if ($('stateBadge') && typeof MutationObserver === 'function') {
            new MutationObserver(follow).observe($('stateBadge'), { childList: true, characterData: true, subtree: true });
        }
        render();
    });

    /* "Model made in" changed: the cuts stay where they are, their millimetres do not. */
    function newUnit() {
        const u = unitNow();
        if (list && usable() && list.unit !== u) {
            logic.rescale(list.cuts, list.unit, u);
            list.unit = u;
            changed(0);
        }
    }

    /* A fit test strip set the gap of this kind of joint (fit_strip.js): whatever leaves that gap
       to the engine is looked at again, here now and in other tabs when they are shown. */
    function gapsChanged(kind) {
        gapTurns[kind] = (gapTurns[kind] || 0) + 1;
        if (list) { render(); ask(0); }
    }

    window.meshwrightDrawCuts = { logic, showing, refresh, leave, gapsChanged, unmade };
})();
