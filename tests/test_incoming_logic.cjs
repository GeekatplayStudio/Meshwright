/*
 * Models that arrive by themselves (ui/js/incoming.js), the part without a page: the
 * queue (one at a time, no path twice, a cap), waiting while a dialog is open, tabs
 * are paused or a model is opening, the words for where a model came from and for the
 * watch, and ComfyUI's output folder. Also that tabs.js lets the watch calls through,
 * and the page carries the dialog, its entry points and the script.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const { t } = require('../ui/js/i18n.js');

const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const context = vm.createContext({ window: {}, document: { addEventListener() {} }, console, t, setTimeout, clearTimeout });
vm.runInContext(read('ui/js/incoming.js'), context);
const { logic } = context.window.meshwrightIncoming;

/* A queue driven by hand: `state.block` says why not, timers run when `tick()` is called. */
function harness(opts = {}) {
    const state = { block: '', opened: [], arrived: [], waits: [], notes: [], timers: [], finish: [] };
    const q = logic.createQueue({
        cap: opts.cap,
        blocked: () => state.block,
        open: item => {
            state.opened.push(item.path);
            if (opts.manual) return new Promise(resolve => state.finish.push(resolve));
            return Promise.resolve();
        },
        arrived: item => state.arrived.push(logic.arrivalText(item.source, logic.baseName(item.path))),
        wait: w => state.waits.push(w),
        note: text => state.notes.push(text),
        later: (fn, ms) => { state.timers.push({ fn, ms }); return state.timers.length; },
    });
    state.tick = () => { const due = state.timers.splice(0); for (const t of due) t.fn(); };
    return { q, state };
}
const settle = () => new Promise(resolve => setImmediate(resolve));

/* ---------------------------------------------------------------- the queue */
test('a path already waiting is not queued twice, however it is written', () => {
    const items = [];
    const got = logic.enqueue(items, ['D:\\out\\a.glb', 'd:/OUT/A.glb', 'D:\\out\\b.glb', '', null], 'watch');
    assert.deepEqual({ ...got }, { added: 2, duplicates: 1, dropped: 0 });
    assert.deepEqual(items.map(i => i.path), ['D:\\out\\a.glb', 'D:\\out\\b.glb']);
    const again = logic.enqueue(items, 'D:\\OUT\\B.GLB', 'comfyui');
    assert.equal(again.duplicates, 1);
    assert.equal(items.length, 2);
});

test('no more than the cap wait; the rest are counted as not opened', () => {
    const items = [];
    const paths = Array.from({ length: 25 }, (_, i) => `C:\\m\\${i}.stl`);
    const got = logic.enqueue(items, paths, 'watch', 20);
    assert.equal(got.added, 20);
    assert.equal(got.dropped, 5);
    assert.equal(items.length, 20);
    assert.equal(logic.CAP, 20);
    assert.match(logic.droppedText(5, 20), /^5 more models arrived while 20 were already waiting, and were not opened\. Open them with Open model/);
    assert.match(logic.droppedText(1, 20), /^1 more model arrived .* and was not opened\. Open it with Open model/);
    assert.equal(logic.droppedText(0), '');
});

test('models open one after another, in the order they came, each saying where from', async () => {
    const { q, state } = harness({ manual: true });
    q.add(['D:\\ComfyUI\\output\\a.glb', 'D:\\ComfyUI\\output\\b.glb'], 'comfyui');
    assert.deepEqual(state.opened, ['D:\\ComfyUI\\output\\a.glb'], 'only the first starts');
    assert.equal(q.size, 1);
    assert.deepEqual(state.arrived, ['From ComfyUI: a.glb']);
    assert.equal(state.waits.at(-1).title, '1 model waiting to open');
    assert.match(state.waits.at(-1).body, /when this one has finished opening/);
    q.add('D:\\ComfyUI\\output\\b.glb', 'comfyui');
    assert.equal(q.size, 1, 'b is already waiting');
    state.finish.shift()();
    await settle();
    assert.deepEqual(state.opened, ['D:\\ComfyUI\\output\\a.glb', 'D:\\ComfyUI\\output\\b.glb']);
    assert.equal(state.waits.at(-1), null, 'the waiting toast goes once none wait');
    state.finish.shift()();
    await settle();
    assert.equal(q.running, false);
});

test('a file dropped while another is opening is said to be waiting, and the words go when it opens', async () => {
    const { q, state } = harness({ manual: true });
    q.add('C:\\m\\big.obj', 'drop');
    assert.ok(!state.waits.some(Boolean), 'one on its own is not waiting');
    q.add('C:\\m\\next.fbx', 'drop');
    assert.equal(state.waits.at(-1).title, '1 model waiting to open');
    assert.match(state.waits.at(-1).body, /when this one has finished opening/);
    state.finish.shift()();
    await settle();
    assert.deepEqual(state.opened, ['C:\\m\\big.obj', 'C:\\m\\next.fbx']);
    assert.equal(state.waits.at(-1), null);
});

test('a drop shows that it is opening before the file is looked into', () => {
    const app = read('ui/js/app.js').replace(/\r\n/g, '\n');
    const body = app.slice(app.indexOf('async function loadFile('), app.indexOf('function chooseAndOpen('));
    const said = body.indexOf('opening();');
    assert.ok(said > 0 && said < body.indexOf('modelFromZip(') && said < body.indexOf('meshwrightParts.choose('));
});

test('nothing opens while something is in the way; it looks again, quietly', async () => {
    const { q, state } = harness();
    state.block = 'dialog';
    q.add(['C:\\w\\a.obj', 'C:\\w\\b.obj'], 'watch');
    assert.deepEqual(state.opened, []);
    assert.equal(state.timers.length, 1);
    assert.equal(state.timers[0].ms, logic.RETRY_MS);
    assert.deepEqual({ ...state.waits.at(-1) }, { title: '2 models waiting to open', body: 'They open, one after another, when you close this dialog.' });
    const shown = state.waits.length;
    state.tick();
    state.tick();
    assert.equal(state.waits.length, shown, 'the same words are not shown again on every look');
    assert.equal(state.timers.length, 1, 'one look at a time');
    q.add('C:\\w\\c.obj', 'watch');
    assert.equal(state.timers.length, 1, 'a new arrival does not start a second timer');
    state.block = 'pack';
    state.tick();
    assert.match(state.waits.at(-1).body, /when the model pack is finished/);
    state.block = '';
    state.tick();
    await settle(); await settle(); await settle();
    assert.deepEqual(state.opened, ['C:\\w\\a.obj', 'C:\\w\\b.obj', 'C:\\w\\c.obj']);
    assert.deepEqual(state.arrived, ['New in the watched folder: a.obj', 'New in the watched folder: b.obj', 'New in the watched folder: c.obj']);
    assert.equal(state.waits.at(-1), null);
});

test('a failed open does not stop the queue', async () => {
    const opened = [];
    const q = logic.createQueue({
        blocked: () => '', arrived() {}, wait() {}, note() {}, later: setTimeout,
        open: item => { opened.push(item.path); if (item.path === 'a.stl') throw new Error('boom'); return Promise.reject(new Error('no')); },
    });
    q.add(['a.stl', 'b.stl', 'c.stl'], 'assistant');
    for (let i = 0; i < 6; i++) await settle();
    assert.deepEqual(opened, ['a.stl', 'b.stl', 'c.stl']);
    assert.equal(q.size, 0);
});

test('a full queue says so once per arrival that did not fit', () => {
    const { q, state } = harness({ cap: 2 });
    state.block = 'batch';
    q.add(['1.stl', '2.stl', '3.stl', '4.stl'], 'watch');
    assert.equal(q.size, 2);
    assert.equal(state.notes.length, 1);
    assert.match(state.notes[0], /^2 more models arrived while 2 were already waiting/);
    assert.match(state.waits.at(-1).body, /when you close the batch fix panel/);
});

test('what is in the way, in order: the bridge, paused tabs, a dialog, an open', () => {
    assert.equal(logic.blockedBy({}), '');
    assert.equal(logic.blockedBy({ bridge: false, dialog: true }), 'bridge');
    assert.equal(logic.blockedBy({ lock: 'A batch fix is running over the view. Tabs come back when you close its panel.', dialog: true }), 'batch');
    assert.equal(logic.blockedBy({ lock: 'The model pack is being made from the model on screen.' }), 'pack');
    assert.equal(logic.blockedBy({ dialog: true, opening: true }), 'dialog');
    assert.equal(logic.blockedBy({ opening: true }), 'opening');
    assert.equal(logic.waitingText(0, 'dialog'), null);
    assert.equal(logic.waitingText(1, 'bridge').body, 'It opens once Meshwright has finished starting.');
});

/* ---------------------------------------------------------------- words */
test('where a model came from, in words', () => {
    assert.equal(logic.arrivalText('watch', 'dragon.glb'), 'New in the watched folder: dragon.glb');
    assert.equal(logic.arrivalText('comfyui', 'dragon.glb'), 'From ComfyUI: dragon.glb');
    assert.equal(logic.arrivalText('assistant', 'dragon.glb'), 'From your AI assistant: dragon.glb');
    assert.equal(logic.arrivalText('other', 'dragon.glb'), 'Sent to Meshwright: dragon.glb');
    assert.equal(logic.arrivalText('something new', 'dragon.glb'), 'Sent to Meshwright: dragon.glb');
    assert.equal(logic.arrivalText('open-with', 'dragon.glb'), '', 'the person chose it: nothing to explain');
    assert.equal(logic.baseName('D:\\ComfyUI\\output\\mesh_00001_.glb'), 'mesh_00001_.glb');
    assert.equal(logic.baseName('D:\\'), 'D:');
});

test('the chip and the dialog say what is watched', () => {
    assert.deepEqual({ ...logic.chipText({ watching: false, folder: '' }) }, { show: false, label: '', title: '' });
    const chip = logic.chipText({ watching: true, folder: 'D:\\ComfyUI\\output', subfolders: true });
    assert.equal(chip.show, true);
    assert.equal(chip.label, 'Watching: output');
    assert.match(chip.title, /^Watching D:\\ComfyUI\\output and its subfolders for new models\. Click to change or stop\.$/);
    assert.equal(logic.stateText({ watching: true, folder: 'D:\\x', opened: 0 }), 'Watching D:\\x. New models saved there open here by themselves.');
    assert.equal(logic.stateText({ watching: true, folder: 'D:\\x', opened: 3 }), 'Watching D:\\x. 3 models opened from it so far.');
    assert.equal(logic.stateText({ watching: false }), 'Not watching a folder.');
    assert.match(logic.stateText({ watching: false, stopped_because: 'D:\\x is no longer there. Watching stopped.' }),
        /^Not watching\. D:\\x is no longer there\. Watching stopped\. Choose the folder again, or another, and press Watch\.$/);
});

test('Send to Meshwright: listening, off, or not allowed this time', () => {
    assert.deepEqual({ ...logic.receiveText({ receive_on: true, receiving: true }) }, { state: 'Listening', note: '' });
    assert.deepEqual({ ...logic.receiveText({ receive_on: false, receiving: false }) }, { state: 'Off', note: '' });
    const refused = logic.receiveText({ receive_on: true, receiving: false });
    assert.equal(refused.state, 'Off');
    assert.match(refused.note, /Windows did not allow it\. Close Meshwright and start it again/);
    assert.deepEqual({ ...logic.receiveText({}) }, { state: '', note: '' });
});

test('ComfyUI\'s output folder from the installer\'s path, best effort', () => {
    assert.equal(logic.comfyOutput('D:\\ComfyUI'), 'D:\\ComfyUI\\output');
    assert.equal(logic.comfyOutput('D:\\AI\\comfyui\\'), 'D:\\AI\\comfyui\\output');
    assert.equal(logic.comfyOutput('C:\\ComfyUI_windows_portable'), 'C:\\ComfyUI_windows_portable\\ComfyUI\\output');
    assert.equal(logic.comfyOutput('D:\\ComfyUI\\custom_nodes'), 'D:\\ComfyUI\\output');
    assert.equal(logic.comfyOutput('"D:\\ComfyUI"'), 'D:\\ComfyUI\\output');
    assert.equal(logic.comfyOutput('/home/me/ComfyUI'), '/home/me/ComfyUI/output');
    assert.equal(logic.comfyOutput('D:\\Stuff'), '');
    assert.equal(logic.comfyOutput(''), '');
    assert.equal(logic.comfyOutput(null), '');
});

/* ---------------------------------------------------------------- around it */
test('the watch calls are about no model: tabs pass them through, and say why tabs are paused', () => {
    const ctx = vm.createContext({ window: {}, document: { addEventListener() {} }, console, t, setTimeout, clearTimeout });
    vm.runInContext(read('ui/js/tabs.js'), ctx);
    const tabs = ctx.window.meshwrightTabs;
    for (const name of ['watch_status', 'watch_start', 'watch_stop', 'receive_set']) assert.ok(tabs.logic.isGlobal(name), name);
    // Exported with the page (not to this page-less run): the queue waits on it without a toast.
    assert.match(read('ui/js/tabs.js'), /\n\s+lockReason,\r?\n\s+explainLock,/);
});

test('the page carries the dialog, its ways in, and the script after app.js', () => {
    const html = read('ui/index.html');
    for (const id of ['watchFolder', 'watchPath', 'btnWatchChoose', 'watchSub', 'watchState', 'watchError',
        'btnWatchStart', 'btnWatchStop', 'btnWatchCancel', 'btnWatchClose', 'receiveOn', 'receiveState',
        'receiveNote', 'btnReceiveInstall', 'btnBrowseWatch', 'btnWatching', 'watchingLabel']) {
        assert.match(html, new RegExp(`id="${id}"`), id);
    }
    assert.match(html, /id="watchError" role="alert"/);
    assert.match(html, /Include subfolders \(3 levels\)/);
    assert.ok(html.indexOf('id="btnWatching"') < html.indexOf('id="btnComfyUI"'), 'the chip sits before ComfyUI Nodes');
    assert.ok(html.indexOf('js/incoming.js') > html.indexOf('js/app.js'));
    const app = read('ui/js/app.js');
    assert.match(app, /id="btnComfyWatch"/);
    assert.match(app, /showComfyUIInstaller: \(\) => showComfyUIInstaller\(\)/);
    assert.match(app, /get opening\(\)/);
});

test('a dropped file opens as Open does, the others dropped with it each in a tab of their own, and nothing is said', () => {
    assert.equal(logic.targetFor('drop'), 'new');
    assert.equal(logic.targetFor('drop-tab'), 'new_tab');
    assert.equal(logic.targetFor('watch'), 'incoming');
    assert.equal(logic.targetFor('comfyui'), 'incoming');
    assert.equal(logic.arrivalText('drop', 'cube.obj'), '');
    assert.equal(logic.arrivalText('drop-tab', 'cube.obj'), '');
});
