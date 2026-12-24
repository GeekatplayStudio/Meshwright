/*
 * Open from a ZIP or a link (ui/js/link.js), the part without a page: what counts as a
 * web link when one is dropped or pasted, the first address of a browser's drag, which
 * model of a ZIP starts chosen, and the words the dialogs use. Also that tabs.js lets
 * the ZIP and download calls through, and the page carries the dialogs.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');
const { t } = require('../ui/js/i18n.js');

const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const context = vm.createContext({ window: {}, document: { addEventListener() {} }, console, t });
vm.runInContext(read('ui/js/link.js'), context);
const { logic } = context.window.meshwrightLink;

/* ---------------------------------------------------------------- links */
test('http and https addresses are links, trimmed', () => {
    assert.equal(logic.asLink('https://www.printables.com/model/3161-benchy'), 'https://www.printables.com/model/3161-benchy');
    assert.equal(logic.asLink('  http://example.com/a.stl \n'), 'http://example.com/a.stl');
    assert.equal(logic.asLink('HTTPS://Example.com'), 'HTTPS://Example.com');
    assert.equal(logic.asLink('https://example.com:8443/files/a.zip?dl=1#x'), 'https://example.com:8443/files/a.zip?dl=1#x');
    assert.equal(logic.asLink('https://cdn.thingiverse.com/zipfiles/a.zip'), 'https://cdn.thingiverse.com/zipfiles/a.zip');
});

test('anything else is not a link', () => {
    for (const s of ['', '   ', null, undefined, 'benchy', 'hello world', 'printables.com/model/1',
        'javascript:alert(1)', 'JavaScript://example.com/%0Aalert(1)', 'file:///C:/models/a.stl', 'file://server/share/a.stl',
        'C:\\models\\a.stl', 'ftp://example.com/a.stl', 'data:text/html,hi', 'mailto:a@b.c',
        'https://', 'http:///a.stl', 'https://.../', 'https://example.com/a b.stl',
        'see https://example.com/a.stl', 'https://example.com/a.stl\nhttps://example.com/b.stl']) {
        assert.equal(logic.asLink(s), '', String(s));
    }
});

test('a browser drag gives the first address of its uri-list, comments skipped', () => {
    assert.equal(logic.fromUriList('# a comment\r\nhttps://example.com/a.zip\r\nhttps://example.com/b.zip'), 'https://example.com/a.zip');
    assert.equal(logic.fromUriList('\nhttps://example.com/a.stl\n'), 'https://example.com/a.stl');
    assert.equal(logic.fromUriList('file:///C:/a.stl'), '', 'a file is not offered as a link');
    assert.equal(logic.fromUriList(''), '');
    assert.equal(logic.fromUriList(null), '');
});

/* ---------------------------------------------------------------- ZIPs */
test('a ZIP is told by its name, whatever the case', () => {
    assert.ok(logic.isZip('D:\\Downloads\\Benchy.zip'));
    assert.ok(logic.isZip('C:/a/B.ZIP'));
    assert.ok(!logic.isZip('C:/a/b.zip.stl'));
    assert.ok(!logic.isZip('C:/a/zip'));
    assert.ok(!logic.isZip(''));
});

test('the ZIP or download is named by the last part of its path or address', () => {
    assert.equal(logic.baseName('D:\\Downloads\\Benchy.zip'), 'Benchy.zip');
    assert.equal(logic.baseName('https://example.com/files/My%20Dragon.zip?dl=1'), 'My Dragon.zip');
    assert.equal(logic.baseName('https://example.com/files/'), 'files');
    assert.equal(logic.baseName('https://example.com/%E0%A4%A.zip'), '%E0%A4%A.zip', 'a bad escape is left as it was');
});

test('the suggested model starts chosen, else the first', () => {
    const models = [{ path: 'a/x.stl' }, { path: 'a/y.3mf' }, { path: 'a/z.obj' }];
    assert.equal(logic.startIndex(models, 'a/y.3mf'), 1);
    assert.equal(logic.startIndex(models, 'a/gone.stl'), 0);
    assert.equal(logic.startIndex(models, null), 0);
    assert.equal(logic.startIndex([], 'a/y.3mf'), 0);
});

test('sizes and the files left in the ZIP, in words', () => {
    assert.equal(logic.sizeText(512), '512 bytes');
    assert.equal(logic.sizeText(2048), '2 KB');
    assert.equal(logic.sizeText(3.2 * 1024 ** 2), '3.2 MB');
    assert.equal(logic.sizeText(1.5 * 1024 ** 3), '1.5 GB');
    assert.equal(logic.skippedLine(0), '');
    assert.equal(logic.skippedLine(undefined), '');
    assert.match(logic.skippedLine(1), /^1 other file in the ZIP was left in it\./);
    assert.match(logic.skippedLine(4), /^4 other files in the ZIP were left in it\./);
});

test('the download line follows the engine\'s progress', () => {
    assert.equal(logic.progressText({ state: 'start' }), 'Connecting…');
    assert.equal(logic.progressText({ state: 'progress', percent: 31.6, body: '3.2 of 10.0 MB' }), '32% · 3.2 of 10.0 MB');
    assert.equal(logic.progressText({ state: 'progress', percent: null, body: '3.2 MB so far' }), '3.2 MB so far');
    assert.equal(logic.progressText({ state: 'done' }), 'Downloaded. Opening it…');
    assert.equal(logic.progressText({ state: 'error', error: 'x' }), '');
});

/* ---------------------------------------------------------------- around it */
test('the ZIP and download calls are about no model: tabs pass them through', () => {
    const ctx = vm.createContext({ window: {}, document: { addEventListener() {} }, console, t, setTimeout, clearTimeout });
    vm.runInContext(read('ui/js/tabs.js'), ctx);
    const tabs = ctx.window.meshwrightTabs.logic;
    for (const name of ['unpack_zip', 'fetch_link', 'fetch_cancel']) assert.ok(tabs.isGlobal(name), name);
});

test('the page carries both dialogs, the buttons that open them, and the script', () => {
    const html = read('ui/index.html');
    for (const id of ['zipPick', 'zipPickList', 'btnZipPickOpen', 'linkOpen', 'linkUrl', 'linkError',
        'btnLinkOpen', 'btnLinkCancel', 'btnBrowseLink', 'btnEmptyLink']) {
        assert.match(html, new RegExp(`id="${id}"`), id);
    }
    assert.match(html, /id="linkError" role="alert"/);
    assert.match(html, /right-click the Download button and copy its link\./);
    assert.match(html, /DAE · OFF · ZIP/);
    assert.ok(html.indexOf('js/link.js') > html.indexOf('js/app.js'));
});
