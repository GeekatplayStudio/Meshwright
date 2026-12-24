/*
 * The words on the Open dialog's history cards, from ui/js/browser.js.
 *
 * A card has room for two short lines, so they have to be right: when it was
 * opened or saved in words a person uses ("yesterday at 14:05", not a timestamp),
 * what was saved and from which model, and a plain note when the file has gone.
 * An entry from before the history kept times must not pretend to know one.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const i18n = require('../ui/js/i18n.js');   // the words, in English

const source = fs.readFileSync(path.join(__dirname, '../ui/js/browser.js'), 'utf8');
const context = vm.createContext({ window: { t: i18n.t, meshwrightI18n: i18n }, document: { addEventListener() {}, getElementById() { return null; } } });
vm.runInContext(source, context);
const { whenText, cardLines, cardNote, canOpen, matches } = context.window.meshwrightBrowser.words;

// Local time throughout, as the dialog shows it: a Saturday afternoon.
const NOW = new Date(2026, 11, 5, 15, 30, 0).getTime();
const at = (...parts) => new Date(...parts).getTime() / 1000;

test('a moment ago reads as just now, and minutes are counted', () => {
    assert.equal(whenText(NOW / 1000 - 20, NOW), 'Opened just now');
    assert.equal(whenText(NOW / 1000 - 60, NOW), 'Opened 1 minute ago');
    assert.equal(whenText(NOW / 1000 - 59 * 60, NOW, 'Saved'), 'Saved 59 minutes ago');
});

test('earlier today and yesterday give the time of day', () => {
    assert.equal(whenText(at(2026, 11, 5, 9, 5), NOW), 'Opened today at 09:05');
    assert.equal(whenText(at(2026, 11, 4, 23, 59), NOW, 'Saved'), 'Saved yesterday at 23:59');
});

test('this week gives the day, older gives the date, another year adds it', () => {
    assert.equal(whenText(at(2026, 11, 1, 12, 0), NOW), 'Opened on Tuesday');
    assert.equal(whenText(at(2026, 10, 3, 12, 0), NOW), 'Opened on 3 Nov');
    assert.equal(whenText(at(2025, 6, 14, 12, 0), NOW), 'Opened on 14 Jul 2025');
});

test('no time recorded says so rather than inventing one', () => {
    assert.equal(whenText(null, NOW), 'Opened earlier');
    assert.equal(whenText(undefined, NOW, 'Saved'), 'Saved earlier');
});

test('a clock set wrong cannot produce "in the future"', () => {
    assert.equal(whenText(NOW / 1000 + 3600, NOW), 'Opened just now');
});

test('an opened card shows when and how big', () => {
    const e = { group: 'opened', when: NOW / 1000 - 120, size_text: '4.2 MB', ext: '.glb' };
    assert.deepEqual([...cardLines(e, NOW)], ['Opened 2 minutes ago · 4.2 MB']);
});

test('a saved card also shows the format and the model it came from', () => {
    const e = { group: 'saved', when: NOW / 1000 - 120, size_text: '1.1 MB', ext: '.3mf',
                format: '3MF', source_name: 'dragon.fbx' };
    assert.deepEqual([...cardLines(e, NOW)], ['Saved 2 minutes ago · 1.1 MB', '3MF · from dragon.fbx']);
});

test('a saved card with no known source or format still reads cleanly', () => {
    const e = { group: 'saved', when: null, size_text: '', ext: '.stl', format: '', source_name: '' };
    assert.deepEqual([...cardLines(e, NOW)], ['Saved earlier', 'STL']);
});

test('a moved file says so, can be forgotten but not opened', () => {
    const gone = { missing: true };
    assert.equal(cardNote(gone), 'Moved or deleted');
    assert.equal(canOpen(gone), false);
    assert.equal(cardNote({ unreachable: true }), 'Its network drive is not answering right now');
    assert.equal(canOpen({ unreachable: true }), true, 'not answering now is not gone: let them try');
    assert.equal(cardNote({}), '');
    assert.equal(canOpen({ gone: true }), false, 'a card already forgotten does nothing');
});

test('the filter looks at the name and the folder, ignoring case', () => {
    const e = { name: 'Dragon.glb', folder: 'C:\\Users\\me\\Prints' };
    assert.equal(matches(e, ''), true);
    assert.equal(matches(e, 'dragon'), true);
    assert.equal(matches(e, 'prints'), true);
    assert.equal(matches(e, 'ring'), false);
});
