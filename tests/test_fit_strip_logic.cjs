/*
 * Fit test strip (ui/js/fit_strip.js), in the Cut card: what is remembered of a strip and for
 * whom, what the engine is asked, the words, and the page's own part run on a small stand-in
 * page; then how it is wired: the bridge, the tab it opens in, Draw cuts asked again.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const source = read('ui/js/fit_strip.js');
const bare = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(source, bare);
const { logic } = bare.window.meshwrightFitStrip;
const drawContext = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, console });
vm.runInContext(read('ui/js/draw_cuts.js'), drawContext);
const draw = drawContext.window.meshwrightDrawCuts.logic;

const plain = v => JSON.parse(JSON.stringify(v));
const same = (actual, expected, msg) => assert.deepEqual(plain(actual), plain(expected), msg);
const NOW = new Date(2026, 11, 15, 16, 30).getTime();
const STEPS = [0.1, 0.15, 0.2, 0.25, 0.3];
const A = { id: 'bambu|a1', name: 'Bambu Lab A1' }, B = { id: 'my|e3', name: 'Old Ender' };
const strip = (over = {}) => ({ kind: 'pin', printer: A.id, name: A.name, steps: STEPS.slice(), made: NOW - 3600000,
    centre: null, gap: 0.2, answer: null, message: '', next: null, how: '', notes: [], warnings: [], ...over });
const keep = (...strips) => ({ kind: 'pin', strips: Object.fromEntries(strips.map(s => [logic.key(s.printer, s.kind), s])) });

/* ---------------------------------------------------------------- what is remembered */
test('the kinds are the engine\'s, a posable ball with its two fits, and every one says how to tell', () => {
    same(logic.KINDS, ['tab', 'pin', 'dowel', 'snap', 'ball', 'posable_hold', 'posable_free']);
    for (const k of logic.KINDS) assert.match(logic.JOINTS[k].best, /^Press the number of the one that /);
});

test('a strip comes back whole after a restart, answered or not', () => {
    const kept = keep(strip(), strip({ kind: 'tab', answer: 3, message: 'Kept.', gap: 0.2 }), strip({ printer: B.id, name: B.name, answer: 'all loose', next: [0.02, 0.05] }));
    same(logic.read(logic.write(kept)), kept);
});

test('what is not a strip is left out, and nothing kept reads as nothing', () => {
    for (const bad of [null, '', 'x{', '[]', '7', '{"strips":5}']) same(logic.read(bad), { kind: 'tab', strips: {} }, String(bad));
    const raw = JSON.stringify({ kind: 'glue', strips: [null, strip({ steps: [] }), strip({ steps: ['0.1'] }), strip({ printer: '' }), strip({ kind: 'glue' }), strip({ made: 0 }), strip({ answer: 9, centre: 'x' })] });
    const got = logic.read(raw);
    assert.equal(got.kind, 'tab');
    same(Object.values(got.strips), [strip()], 'an answer that is not on the strip is no answer');
});

test('only the newest are kept', () => {
    const many = keep(...Array.from({ length: 50 }, (_, i) => strip({ printer: `p${i}`, made: NOW + i })));
    const left = Object.values(logic.read(logic.write(many)).strips);
    assert.equal(left.length, logic.KEEP_MAX);
    assert.ok(left.every(s => s.made >= NOW + 10));
});

test('a strip is for one printer and one joint: never taken for another', () => {
    const kept = keep(strip());
    assert.ok(logic.stripFor(kept, A.id, 'pin'));
    assert.equal(logic.stripFor(kept, B.id, 'pin'), null);
    assert.equal(logic.stripFor(kept, A.id, 'tab'), null);
    assert.equal(logic.stripFor(kept, '', 'pin'), null);
    assert.equal(logic.stripFor(kept, undefined, 'pin'), null);
    // Names that run together are still two.
    assert.notEqual(logic.key('a', 'b|c'), logic.key('a|b', 'c'));
});

/* ---------------------------------------------------------------- asking the engine */
test('what goes in the middle: the gap used now, the same strip again, or the next gaps', () => {
    assert.equal(logic.centreFor(null), null);
    assert.equal(logic.centreFor(strip({ centre: 0.35 })), 0.35, 'made again before an answer: the same numbers mean the same gaps');
    assert.equal(logic.centreFor(strip({ centre: 0.35, answer: 2 })), null);
    assert.equal(logic.centreFor(strip({ answer: 'all tight', next: [0.35, 0.4, 0.45] })), 0.4);
    assert.equal(logic.centreFor(strip({ answer: 'all tight', next: [0.45, 0.35, 0.4, 0.5] })), 0.425);
});

test('a strip made and answered', () => {
    const made = logic.made({ steps: STEPS, printer: 'Bambu Lab A1', current_mm: 0.2 }, { kind: 'pin', printer: A, centre: null, now: NOW });
    same(made, strip({ made: NOW }));
    const good = logic.answered(made, 2, { clearance_mm: 0.15, next_steps: null, message: 'Kept 0.15 mm.' });
    same([good.answer, good.gap, good.next, good.message], [2, 0.15, null, 'Kept 0.15 mm.']);
    const none = logic.answered(made, 'all loose', { clearance_mm: null, next_steps: [0.02, 0.05], message: '' });
    same([none.answer, none.gap, none.next], ['all loose', 0.2, [0.02, 0.05]], 'the gap used stays as it was');
    assert.equal(none.message, 'None of these gaps suits. Try the next strip.');
    assert.equal(made.answer, null, 'the one before is left as it was');
    for (const [a, ok] of [[1, true], [5, true], [0, false], [6, false], [1.5, false], ['1', false], ['all loose', true], ['all tight', true], ['loose', false]]) {
        assert.equal(logic.isAnswer(a, 5), ok, String(a));
    }
});

/* ---------------------------------------------------------------- the words */
test('when it was made, as people say it', () => {
    const at = (...d) => logic.when(new Date(...d).getTime(), NOW);
    assert.equal(at(2026, 11, 15, 9, 5), 'today at 09:05');
    assert.equal(at(2026, 11, 14, 23, 59), 'yesterday at 23:59');
    assert.equal(at(2026, 11, 12, 18, 30), 'on 12 December at 18:30');
    assert.equal(at(2025, 11, 31, 8, 0), 'on 31 December 2025 at 08:00');
});

test('which strip it is about, its numbers, and the gap used now', () => {
    assert.equal(logic.about(strip(), NOW), 'This is about the pin strip for Bambu Lab A1, made today at 15:30.');
    same(logic.numbers(strip()).slice(0, 2), [{ answer: 1, gap: '0.1 mm' }, { answer: 2, gap: '0.15 mm' }]);
    assert.equal(logic.gapLine(strip(), 'pin'), 'Gap used now for the pin: 0.2 mm on each side.');
    assert.equal(logic.gapLine(null, 'tab', { mm: 0.2, remembered: false }), 'Gap used now for the locking tab: 0.2 mm on each side, the usual one.');
    assert.equal(logic.gapLine(strip(), 'pin', { mm: 0.15, remembered: true }), 'Gap used now for the pin: 0.15 mm on each side, from your test strip.', 'the engine has the last word');
    assert.match(logic.gapLine(null, 'posable_free'), /posable ball \(Free fit\): the usual one, until a strip tells/);
    assert.equal(logic.num(0.30000000000000004), '0.3');
    assert.equal(logic.num(0.125), '0.125');
    assert.equal(logic.answerWords(strip({ answer: 2 })), 'You said: number 2, 0.15 mm.');
    assert.equal(logic.answerWords(strip({ answer: 'all tight' })), 'You said: all too tight.');
    same([null, strip(), strip({ answer: 1 })].map(logic.makeLabel), ['Make the strip', 'Make this strip again', 'Make another strip']);
    assert.match(logic.openedLine('C:\\Temp\\x\\fit-strip-pin.stl'), /own tab, fit-strip-pin\.stl\. Save it or open it in your slicer/);
    assert.match(logic.openedLine('/tmp/x/fit-strip-pin.stl'), /own tab, fit-strip-pin\.stl\./);
});

test('strips still waiting are named, those of another printer only named', () => {
    const kept = keep(strip(), strip({ kind: 'tab', made: NOW - 1000 }), strip({ printer: B.id, name: B.name, made: NOW - 2000 }), strip({ kind: 'ball', answer: 1 }));
    const rows = logic.others(kept, A.id, 'pin', NOW);
    same(rows.map(r => [r.kind, r.here]), [['tab', true], ['pin', false]]);
    assert.match(rows[1].text, /the pin strip for Old Ender, made today at 16:29\. Choose that printer to answer\.$/);
    assert.doesNotMatch(rows[0].text, /Choose that printer/);
});

test('plain and kind, and nothing promised about how a joint will hold', () => {
    const html = read('ui/index.html');
    const section = html.slice(html.indexOf('id="cutStripPart"'), html.indexOf('id="cutFigurePart"'));
    const said = `${section} ${source.slice(source.indexOf("'use strict'"))}`;
    assert.doesNotMatch(said, /will hold|guarantee|always fits|perfect|clearance_mm mm/i);
    assert.match(section, /material and print settings you print the strip with\. Another filament or resin may need a strip of its own/);
    assert.doesNotMatch(said, /build_mm|plate/, 'no printer size');
});

/* ---------------------------------------------------------------- the page's part */
class Node {
    constructor(id = '', tag = 'div') {
        Object.assign(this, { id, tag, dataset: {}, attrs: {}, kids: [], on: {}, value: '', disabled: false, open: false, textContent: '', html: '', set: new Set() });
        this.classList = { add: c => this.set.add(c), remove: c => this.set.delete(c), contains: c => this.set.has(c),
            toggle: (c, on) => { if (on === undefined ? !this.set.has(c) : on) this.set.add(c); else this.set.delete(c); } };
    }
    set innerHTML(v) {
        this.html = v;
        this.kids = [...String(v).matchAll(/data-answer="([^"]+)"/g)].map(m => { const n = new Node('', 'button'); n.dataset.answer = m[1]; return n; });
    }
    get innerHTML() { return this.html; }
    addEventListener(t, f) { (this.on[t] = this.on[t] || []).push(f); }
    async fire(t, target = this) { for (const f of this.on[t] || []) await f({ target, type: t }); await settle(); }
    setAttribute(k, v) { this.attrs[k] = v; }
    append(...n) { this.kids.push(...n.filter(x => x instanceof Node)); }
    focus() { this.focused = true; }
    scrollIntoView() {}
    closest(sel) { const k = /data-(\w+)/.exec(sel)[1]; return this.dataset[k] !== undefined ? this : null; }
    querySelector() { return this.kids[0] || null; }
    get hidden() { return this.set.has('hidden'); }
}
const settle = async () => { for (let i = 0; i < 12; i++) await null; };

function page({ store = {}, printer = { ...A, guessed: false }, api = {}, load } = {}) {
    const nodes = {};
    const html = read('ui/index.html');
    for (const m of html.matchAll(/<(\w+)[^>]*\sid="([^"]+)"[^>]*>/g)) {
        nodes[m[2]] = new Node(m[2], m[1]);
        if (/class="[^"]*\bhidden\b/.test(m[0])) nodes[m[2]].set.add('hidden');
    }
    const answers = ['all loose', 'all tight'].map(v => { const n = new Node('', 'button'); n.dataset.answer = v; return n; });
    nodes.stripAsk.querySelectorAll = () => [...nodes.stripNumbers.kids, ...answers];
    const env = { calls: [], printer, changed: [], loads: [], chosen: [], status: [], locked: false };
    const doc = new Node('document');
    doc.getElementById = id => nodes[id] || null;
    doc.createElement = tag => new Node('', tag);
    doc.body = new Node('body');
    doc.activeElement = doc.body;
    const win = new Node('window');
    Object.assign(win, {
        t: i18n.t, meshwrightI18n: i18n,
        meshwright: { setStatus: (...a) => env.status.push(a), load: load || (async (...a) => { env.loads.push(a); return { opened: true, error: '' }; }) },
        meshwrightPrinter: { current: () => env.printer, machines: () => env.machines || [], goTo: () => { env.went = true; }, choose: id => { env.chosen.push(id); } },
        meshwrightDrawCuts: { gapsChanged: k => env.changed.push(k) },
        meshwrightTabs: { explainLock: () => env.locked },
        pywebview: { api: {
            fit_strip: async (...a) => { env.calls.push(['fit_strip', ...a]); return { success: true, kind: a[0], printer: env.printer.name, steps: STEPS, current_mm: 0.2, file: '/tmp/s1/fit-strip.stl' }; },
            fit_strip_answer: async (...a) => { env.calls.push(['fit_strip_answer', ...a]);
                return typeof a[3] === 'number' ? { success: true, clearance_mm: a[2][a[3] - 1], next_steps: null, message: 'Kept.' } : { success: true, clearance_mm: null, next_steps: [0.35, 0.4, 0.45], message: 'Try wider gaps.' }; },
            ...api } },
    });
    const ctx = vm.createContext({ window: win, document: doc, console, Date,
        localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } } });
    vm.runInContext(source, ctx);
    return { nodes, env, store, win, doc,
        start: () => doc.fire('DOMContentLoaded'),
        press: id => nodes[id].fire('click'),
        kind: k => { nodes.stripKind.value = k; return nodes.stripKind.fire('change'); },
        say: v => nodes.stripAsk.fire('click', [...nodes.stripNumbers.kids, ...answers].find(b => b.dataset.answer === String(v))),
        to: p => { env.printer = p; return doc.fire('meshwright:printer'); } };
}

test('made for the chosen printer, opened in a tab of its own in millimetres, and still there after a restart', async () => {
    const p = page();
    await p.start();
    assert.equal(p.nodes.stripAnswer.hidden, true, 'nothing to answer yet');
    await p.kind('pin');
    await p.press('btnStripMake');
    same(p.env.calls, [['fit_strip', 'pin', A.id, null]]);
    same(p.env.loads, [['/tmp/s1/fit-strip.stl', 'incoming', { unit: 'mm' }]]);
    assert.match(p.nodes.stripState.textContent, /own tab, fit-strip\.stl/);
    assert.equal(p.nodes.stripAnswer.hidden, false);
    assert.equal(p.nodes.btnStripMake.textContent, 'Make this strip again');

    const again = page({ store: p.store });
    await again.start();
    assert.equal(again.nodes.stripKind.value, 'pin');
    assert.match(again.nodes.stripAbout.textContent, /the pin strip for Bambu Lab A1, made today at/);
    assert.equal(again.nodes.stripNumbers.kids.length, 5);
    await again.say(2);
    same(again.env.calls, [['fit_strip_answer', 'pin', A.id, STEPS, 2]]);
    same(again.env.changed, ['pin'], 'Draw cuts is told');
    assert.match(again.nodes.stripGap.textContent, /0\.15 mm/);
    assert.equal(again.nodes.stripMessage.textContent, 'You said: number 2, 0.15 mm. Kept.');
    assert.equal(again.nodes.btnStripNext.hidden, true);
    assert.equal(again.nodes.stripAsk.hidden, true);
});

test('all too tight: the next strip is offered, round the next gaps, and Draw cuts has nothing new to hear', async () => {
    const p = page();
    await p.start();
    await p.press('btnStripMake');
    await p.say('all tight');
    same(p.env.changed, []);
    assert.equal(p.nodes.btnStripNext.hidden, false);
    assert.equal(p.nodes.btnStripMake.hidden, true, 'one button to press');
    await p.press('btnStripNext');
    same(p.env.calls.at(-1), ['fit_strip', 'tab', A.id, 0.4]);
    assert.equal(p.nodes.stripAsk.hidden, false, 'the new one waits for its answer');
    await p.press('btnStripMake');
    same(p.env.calls.at(-1), ['fit_strip', 'tab', A.id, 0.4], 'the same strip again');
});

test('another printer: its strip is not this one\'s, and it can still be answered when that printer is back', async () => {
    const p = page();
    await p.start();
    await p.press('btnStripMake');
    await p.to({ ...B });
    assert.equal(p.nodes.stripAnswer.hidden, true);
    assert.equal(p.nodes.stripState.textContent, '', 'what was said was about the other printer');
    assert.equal(p.nodes.stripOthers.hidden, false);
    assert.match(p.nodes.stripOthers.kids[0].textContent, /strip for Bambu Lab A1/);
    await p.to({ ...A });
    assert.equal(p.nodes.stripAnswer.hidden, false);
    await p.say(1);
    assert.equal(p.env.calls.at(-1)[2], A.id);
});

test('the printer changed while the strip was being made: it is kept for the one it was made for', async () => {
    let release;
    const p = page({ api: { fit_strip: () => new Promise(r => { release = () => r({ success: true, printer: A.name, steps: STEPS, current_mm: 0.2, file: '/t/a.stl' }); }) } });
    await p.start();
    const pressed = p.press('btnStripMake');
    await settle();
    await p.to({ ...B });
    release();
    await pressed;
    await settle();
    assert.equal(p.nodes.stripAnswer.hidden, true);
    same(JSON.parse(p.store['meshwright.fit-strip']).strips.map(s => s.printer), [A.id]);
});

test('it could not be made, or not opened: said in words, and nothing waits for an answer', async () => {
    for (const [over, words] of [
        [{ api: { fit_strip: async () => ({ success: false, error: 'This joint is too fine for that printer.' }) } }, /too fine for that printer/],
        [{ api: { fit_strip: async () => { throw new Error('gone'); } } }, /could not be made: gone\. Try again\./],
        [{ load: async () => ({ opened: false, error: 'Too many models are open. Close one and try again.' }) }, /made but could not be opened\. Too many models are open\. Close one/],
        [{ load: async () => undefined }, /could not be opened\. Try again\./]]) {
        const p = page(over);
        await p.start();
        await p.press('btnStripMake');
        assert.match(p.nodes.stripError.textContent, words);
        assert.equal(p.nodes.stripError.hidden, false);
        assert.equal(p.nodes.stripAnswer.hidden, true);
        assert.equal(p.nodes.btnStripMake.disabled, false, 'it can be tried again');
    }
    const p = page();
    p.env.locked = true;
    await p.start();
    await p.press('btnStripMake');
    same(p.env.calls, [], 'not while a model pack has the view');
});

test('an answer that could not be kept leaves the numbers there', async () => {
    const p = page({ api: { fit_strip_answer: async () => ({ success: false, error: 'That printer is gone. Choose another.' }) } });
    await p.start();
    await p.press('btnStripMake');
    await p.say(3);
    assert.match(p.nodes.stripError.textContent, /That printer is gone/);
    assert.equal(p.nodes.stripAsk.hidden, false);
    same(p.env.changed, []);
    assert.equal(JSON.parse(p.store['meshwright.fit-strip']).strips[0].answer, null);
});

test('a wrong button can be put right', async () => {
    const p = page();
    await p.start();
    await p.press('btnStripMake');
    await p.say(5);
    await p.press('btnStripAgain');
    assert.equal(p.nodes.stripAsk.hidden, false);
    assert.equal(p.nodes.stripNumbers.kids[4].attrs['aria-pressed'], 'true');
    await p.say(2);
    assert.match(p.nodes.stripGap.textContent, /0\.15 mm/);
    same(p.env.changed, ['tab', 'tab']);
});

test('no printer, a guessed one, and an older desktop part', async () => {
    const none = page({ printer: null });
    await none.start();
    assert.equal(none.nodes.btnStripMake.disabled, true);
    assert.match(none.nodes.stripGap.textContent, /Choose your printer in Print check first/);
    const guess = page({ printer: { ...A, guessed: true } });
    await guess.start();
    await guess.press('btnStripMake');
    same(guess.env.chosen, [A.id], 'making a strip for it is choosing it');
    const old = page({ api: { fit_strip: undefined } });
    await old.start();
    assert.equal(old.nodes.btnStripMake.disabled, true);
    assert.match(old.nodes.stripState.textContent, /Close Meshwright and open it again/);
});

const HOW = 'Print Fit test - pin.stl on your Bambu Lab A1. It has a bar with 5 holes, numbered 1 to 5, and one peg. Try the pin in each hole, then tell '
    + 'Meshwright which number fits best: choose the lowest number whose pin goes into its hole by hand without a tool and then does not rattle.';
const WARN = 'The strip is 65.3 by 66.2 mm, so it does not fit as it is laid out.';
const NOTES = ['Print every piece as it lies in the file. Nothing needs supports.', 'There is one peg for all the holes: try it in each hole, starting with number 1.'];
const tells = over => ({ api: { fit_strip: async () => ({ success: true, printer: A.name, steps: STEPS, current_mm: 0.2, file: '/t/a.stl', message: HOW, notes: NOTES, warnings: [WARN], ...over }) } });

test('what the engine warns of is shown clearly, its notes small, nothing twice, and all of it is there after a restart', async () => {
    const first = page(tells());
    await first.start();
    await first.press('btnStripMake');
    for (const p of [first, page({ store: first.store })]) {
        if (p !== first) await p.start();
        assert.equal(p.nodes.stripPrint.hidden, false);
        assert.ok(p.nodes.stripPrint.innerHTML.includes(`<div class="print-doubt cut-result-note"><strong>Check this. </strong>${WARN}</div>`));
        assert.ok(p.nodes.stripPrint.innerHTML.includes(`<li>${NOTES[0]}</li>`));
        assert.ok(!p.nodes.stripPrint.innerHTML.includes('one peg for all'), 'the line by the numbers says it');
        assert.match(p.nodes.stripWhich.textContent, /^It has a bar with 5 holes, numbered 1 to 5, and one peg\. Try the pin in each hole/);
    }
    await first.say(3);
    assert.equal(first.nodes.stripPrint.hidden, true, 'printed: no more about printing it');
    const quiet = page(tells({ notes: [], warnings: [] }));
    await quiet.start();
    await quiet.press('btnStripMake');
    assert.equal(quiet.nodes.stripPrint.hidden, true);
    const odd = page(tells({ warnings: ['<b>&'] }));
    await odd.start();
    await odd.press('btnStripMake');
    assert.ok(odd.nodes.stripPrint.innerHTML.includes('&lt;b&gt;&amp;'));
});

test('after the answer, what fits best means is not said again', () => {
    const means = 'the lowest number whose tab goes in by hand. If you feel the ridge pass, that is the click';
    assert.equal(logic.answerSaid(`Number 3 fits best, so use 0.2 mm each side for a tab on this printer. Fits best means ${means.replace('. If', ', and if')}. Meshwright will use 0.2 mm for it.`),
        'Number 3 fits best, so use 0.2 mm each side for a tab on this printer. Meshwright will use 0.2 mm for it.');
    assert.equal(logic.answerSaid('Print another strip with 0.25 to 0.45 mm and choose the number that swings. Number 1 on it repeats number 4 of this strip, to compare.'),
        'Print another strip with 0.25 to 0.45 mm. Number 1 on it repeats number 4 of this strip, to compare.');
    assert.equal(logic.answerSaid('Kept at 0.15 mm.'), 'Kept at 0.15 mm.');
});

test('two windows: each keeps what the other has kept meanwhile, and shows it', async () => {
    const store = {}, one = page({ store }), two = page({ store });
    await one.start();
    await two.start();
    await one.kind('pin');
    await two.kind('tab');
    await one.press('btnStripMake');
    await two.press('btnStripMake');
    const kinds = () => JSON.parse(store['meshwright.fit-strip']).strips.map(s => s.kind).sort();
    same(kinds(), ['pin', 'tab']);
    await one.say(2);
    await two.kind('dowel');
    same(kinds(), ['pin', 'tab']);
    assert.equal(JSON.parse(store['meshwright.fit-strip']).strips.find(s => s.kind === 'pin').answer, 2, 'nor is the other\'s answer undone');
    const key = 'meshwright.fit-strip';
    await one.win.fire('storage', { ...one.win, key, newValue: store[key] });
    for (const f of one.win.on.storage) f({ key, newValue: store[key] });
    assert.match(one.nodes.stripOthers.kids.map(k => k.textContent).join(), /locking tab strip/);
    assert.equal(one.nodes.stripKind.value, 'pin', 'the joint chosen here stays');
});

test('a strip for a printer that is no longer listed is not said to be waiting', () => {
    const kept = keep(strip({ printer: B.id, name: B.name }));
    assert.equal(logic.others(kept, A.id, 'pin', NOW, [A.id, B.id]).length, 1);
    assert.equal(logic.others(kept, A.id, 'pin', NOW, [A.id]).length, 0);
    assert.equal(logic.others(kept, A.id, 'pin', NOW, []).length, 1, 'the list is not here yet');
});

/* ---------------------------------------------------------------- Draw cuts and the gap */
test('Draw cuts asks again only about joints that leave the gap to the engine', () => {
    const cut = (joint, ticked = true) => ({ ticked, joint });
    const hand = (...items) => ({ mode: 'hand', kind: 'none', items });
    same(draw.usualKinds([cut({ mode: 'auto', kind: 'pin', items: [] }), cut({ mode: 'auto', kind: 'none', items: [] })]), ['pin']);
    same(draw.usualKinds([cut(hand({ kind: 'tab', clearance_mm: null }, { kind: 'pin', clearance_mm: 0.2 }))]), ['tab'], 'typed stays typed');
    same(draw.usualKinds([cut(hand({ kind: 'pin', clearance_mm: 0 }))]), [], '0 is a number someone typed');
    same(draw.usualKinds([cut({ mode: 'auto', kind: 'posable', fit: 'free', items: [] }), cut(hand({ kind: 'posable', fit: 'hold', clearance_mm: null }))]), ['posable_free', 'posable_hold']);
    same(draw.usualKinds([cut({ mode: 'auto', kind: 'tab', items: [] }, false)]), [], 'unticked: not asked about');
});

/* ---------------------------------------------------------------- how it is wired */
test('the page: after Draw cuts, shut until wanted and remembered, every id there', () => {
    const html = read('ui/index.html');
    const card = html.slice(html.indexOf('id="cardCut"'), html.indexOf('</section>', html.indexOf('id="cardCut"')));
    const fold = card.match(/<details[^>]*id="stripFold"[^>]*>/)[0];
    assert.match(fold, /data-fold="fit-strip"/);
    assert.ok(!/\sopen\b/.test(fold), 'collapsed by default');
    assert.ok(card.indexOf('id="drawFold"') < card.indexOf('id="stripFold"') && card.indexOf('id="stripFold"') < card.indexOf('id="figureFold"'));
    const ids = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
    for (const [, id] of source.matchAll(/\$\('([A-Za-z0-9_-]+)'\)/g)) assert.ok(ids.has(id), `#${id} is used by fit_strip.js but missing from index.html`);
    assert.ok(html.indexOf('js/draw_cuts.js') < html.indexOf('js/fit_strip.js'));
});

test('the bridge, and the two calls are about the printer, not the model on screen', () => {
    const app = read('app.py');
    assert.match(app, /@_guarded\s+@_heavy\("fit_strip"\)\s+def fit_strip\(self, kind, printer_id: str = "", centre=None\) -> dict:\s+return self\.svc\.fit_strip\(kind, printer_id, centre\)/);
    assert.match(app, /@_guarded\s+def fit_strip_answer\(self, kind, printer_id, steps, answer\) -> dict:\s+return self\.svc\.fit_strip_answer\(kind, printer_id, steps, answer\)/);
    const text = read('ui/js/tabs.js');
    const list = text.slice(text.indexOf('const GLOBAL = new Set('), text.indexOf(']);', text.indexOf('const GLOBAL = new Set(')));
    assert.match(list, /'fit_strip', 'fit_strip_current', 'fit_strip_answer'/);
});

test('opening a file says whether it opened, and a unit that is known goes with it to its tab', () => {
    const app = read('ui/js/app.js');
    const load = app.slice(app.indexOf('async function loadFile('), app.indexOf('function chooseAndOpen('));
    assert.equal((load.match(/return \{ opened: true, error: '' \};/g) || []).length, 2);
    assert.match(load, /return \{ opened: false, error: res\.error \};/);
    assert.match(load, /\{ unit: opts && opts\.unit \}/);
    const tabs = read('ui/js/tabs.js');
    const adopt = tabs.slice(tabs.indexOf('function adopt('), tabs.indexOf('/* ---------- closing'));
    assert.match(adopt, /v\.unit = logic\.unitOf\(unit, unitShown\(\)\)/);
    assert.ok(adopt.indexOf('tellUnit();', adopt.indexOf('await draw()')) > 0, 'and the cards are told once it is drawn');
});

test('Draw cuts: a link by the Clearance box to this section, with that joint chosen', () => {
    const cuts = read('ui/js/draw_cuts.js');
    const joint = cuts.slice(cuts.indexOf('function jointHtml('), cuts.indexOf('function keepFocus('));
    assert.ok(joint.indexOf('data-act="strip"') > joint.indexOf('data-f="clearance_mm"') && joint.indexOf('data-act="strip"') < joint.indexOf('data-f="ridge"'));
    assert.match(cuts, /meshwrightFitStrip\.open\(j\.kind === 'posable' \? `posable_\$\{logic\.fitOf\(cut\)\}` : j\.kind\)/);
    assert.match(cuts, /function gapsChanged\(kind\)/);
});

test('a gap kept can be forgotten, and the button shows only when there is one', async () => {
    let gap = { mm: 0.3, remembered: true };
    const p = page({ api: {
        fit_strip_current: async () => ({ success: true, clearances: { tab: gap } }),
        fit_strip_answer: async (...a) => { p.env.calls.push(['fit_strip_answer', ...a]); gap = { mm: 0.2, remembered: false };
            return { success: true, clearance_mm: 0.2, remembered: false, next_steps: null, message: 'The usual gap again.' }; },
    } });
    p.nodes.stripFold.open = true;
    await p.start();
    await p.kind('tab');
    await p.to(p.env.printer);
    assert.equal(p.nodes.btnStripUsual.hidden, false);
    await p.press('btnStripUsual');
    same(p.env.calls, [['fit_strip_answer', 'tab', A.id, [], 'usual']]);
    same(p.env.changed, ['tab'], 'drawn cuts look again');
    assert.equal(p.nodes.btnStripUsual.hidden, true);
    assert.match(p.nodes.stripState.textContent, /usual gap again/);
});
