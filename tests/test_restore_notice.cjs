/*
 * What the window says when the tabs of last time come back at start (ui/js/tabs.js
 * logic.restoreNotice). After a normal quit or an update the tabs are simply there and
 * only the status line says so; after a crash a toast explains, and says how to get rid
 * of a model that is not wanted. A tab that could not come back is named, with why.
 * docs/design/MODEL_TABS.md §5f.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const { t } = require('../ui/js/i18n.js');

const source = fs.readFileSync(path.join(__dirname, '../ui/js/tabs.js'), 'utf8');
const context = vm.createContext({ window: {}, document: { addEventListener() {} }, console, t, setTimeout, clearTimeout });
vm.runInContext(source, context);
const logic = context.window.meshwrightTabs.logic;
const plain = (v) => JSON.parse(JSON.stringify(v));

test('after a normal quit only the status line speaks', () => {
    const say = plain(logic.restoreNotice({ restored: 3, reason: 'quit', skipped: [] }));
    assert.equal(say.toasts.length, 0, 'no toast: the tabs are simply there, as a browser\'s are');
    assert.equal(say.status.text, 'Your 3 models are back from last time');
    assert.equal(say.status.kind, 'ok');
    assert.equal(plain(logic.restoreNotice({ restored: 1, reason: 'quit' })).status.text,
        'Your model is back from last time');
});

test('after an update the status line says so, still without a toast', () => {
    const say = plain(logic.restoreNotice({ restored: 2, reason: 'update', skipped: [] }));
    assert.equal(say.toasts.length, 0);
    assert.match(say.status.text, /^Updated\. Your 2 models are back as they were$/);
});

test('after a crash a toast explains, with the way to close what is not wanted', () => {
    const say = plain(logic.restoreNotice({ restored: 2, reason: 'crash', skipped: [] }));
    assert.equal(say.toasts.length, 1);
    const [t] = say.toasts;
    assert.equal(t.title, 'Meshwright stopped unexpectedly last time');
    assert.match(t.body, /Your 2 models are back as they were when it stopped, with their undo history\./);
    assert.match(t.body, /\u00d7 on its tab/);
    assert.ok(t.ms >= 10000, 'long enough to read');
    const one = plain(logic.restoreNotice({ restored: 1, reason: 'crash' })).toasts[0];
    assert.match(one.body, /^Your model is back as it was when it stopped/);
});

test('a tab that could not come back is named, with why, and where its files are', () => {
    const say = plain(logic.restoreNotice({
        restored: 1, reason: 'quit',
        skipped: [
            { name: 'ring.stl', why: 'its saved copy is incomplete or damaged (v_3.npy is cut short).',
              folder: 'C:\\Users\\x\\AppData\\Local\\Meshwright\\sessions\\run\\tab-2', kept: true },
            { name: 'cup.glb', why: 'it had not been saved yet when Meshwright stopped. Open D:\\cup.glb again.',
              folder: 'C:\\gone', kept: false },
        ],
    }));
    assert.equal(say.status.text, 'Your model is back from last time');
    assert.equal(say.toasts.length, 2);
    const [a, b] = say.toasts;
    assert.equal(a.kind, 'error');
    assert.equal(a.title, 'ring.stl could not be brought back');
    assert.match(a.body, /^Its saved copy is incomplete or damaged \(v_3\.npy is cut short\)\./);
    assert.match(a.body, /Its files are kept in C:\\Users\\x\\AppData\\Local\\Meshwright\\sessions\\run\\tab-2$/);
    assert.equal(b.title, 'cup.glb could not be brought back');
    assert.match(b.body, /Open D:\\cup\.glb again\.$/);
    assert.doesNotMatch(b.body, /kept in/, 'a folder that was removed is not offered');
    assert.notEqual(a.key, b.key, 'one toast each');
});

test('nothing restored and nothing skipped says nothing', () => {
    for (const info of [null, undefined, {}, { restored: 0, reason: 'quit', skipped: [] }]) {
        const say = plain(logic.restoreNotice(info));
        assert.equal(say.status, null);
        assert.equal(say.toasts.length, 0);
    }
});

test('only skipped tabs: no status line claiming models are back', () => {
    const say = plain(logic.restoreNotice({ restored: 0, reason: 'crash', skipped: [{ name: 'a.stl', why: 'x', kept: true, folder: 'f' }] }));
    assert.equal(say.status, null);
    assert.equal(say.toasts.length, 1);
    assert.equal(say.toasts[0].kind, 'error');
});
