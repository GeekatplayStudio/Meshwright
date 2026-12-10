/*
 * The start-up splash (ui/index.html, #splash and its inline script) and the About
 * box's YouTube channels. The splash must be drawn with the first frame, so its markup
 * opens <body> and nothing it needs is a separate file; its three links must be
 * exactly right; a click on a link opens it and leaves the splash up, a click anywhere
 * else (and Esc or Enter) closes it; and automation never has to click it away.
 * The script is run on a small stand-in page.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

const html = fs.readFileSync(path.join(__dirname, '../ui/index.html'), 'utf8');
const appJs = fs.readFileSync(path.join(__dirname, '../ui/js/app.js'), 'utf8');

const COFFEE = 'https://geekatplay.gumroad.com/coffee';
const YT_EN = 'https://www.youtube.com/@geekatplay';
const YT_RU = 'https://www.youtube.com/@geekatplay-ru';

const head = html.slice(0, html.indexOf('</head>'));
const bodyAt = html.search(/^<body>/m);
const splashStart = html.indexOf('<div id="splash"');
const scriptMatch = html.match(/<script id="splashScript">([\s\S]*?)<\/script>/);
const splashMarkup = html.slice(splashStart, html.indexOf('<script id="splashScript">'));
const aboutMarkup = html.slice(html.indexOf('<div class="modal hidden" id="about">'), html.indexOf('<div class="modal hidden" id="modal">'));
const linksIn = markup => [...markup.matchAll(/<a\b[^>]*>/g)].map(m => m[0]);
const attr = (tag, name) => { const m = tag.match(new RegExp(`\\s${name}="([^"]*)"`)); return m ? m[1] : null; };

/* ---------------------------------------------------------------- the markup */
test('the splash opens <body>: nothing but comments comes before it', () => {
    assert.ok(bodyAt > 0 && splashStart > bodyAt, 'the splash is in <body>');
    const before = html.slice(bodyAt + '<body>'.length, splashStart).replace(/<!--[\s\S]*?-->/g, '').trim();
    assert.equal(before, '', 'no markup ahead of the splash');
    const tag = html.slice(splashStart, html.indexOf('>', splashStart) + 1);
    assert.equal(attr(tag, 'role'), 'dialog');
    assert.equal(attr(tag, 'aria-modal'), 'true');
    assert.ok(attr(tag, 'aria-label'), 'it has a name for screen readers');
    assert.equal(attr(tag, 'tabindex'), '-1', 'it can take the focus, so Esc and Enter reach it');
});

test('it paints at once: its CSS is inline in <head>, its script inline after it, and no script file blocks <head>', () => {
    assert.match(head, /<style>[\s\S]*#splash\s*\{[\s\S]*<\/style>/, 'the splash style is in <head>');
    assert.doesNotMatch(head, /<script[^>]*\ssrc=/, 'no script file holds back the first paint');
    assert.doesNotMatch(head, /@import|@font-face|url\(/, 'the inline style fetches nothing');
    assert.ok(scriptMatch, 'the splash script is inline, by id');
    assert.ok(html.indexOf('<script id="splashScript">') > splashStart, 'and comes after the markup it wires');
    const firstFile = html.search(/<script[^>]*\ssrc=/);
    assert.ok(firstFile > html.indexOf('<script id="splashScript">'), 'every script file comes after the splash');
    // Three.js still comes before the code that uses it.
    assert.ok(html.indexOf('vendor/three.bundle.min.js') < html.indexOf('js/viewer.js'));
    // The only image is the brand mark the top bar already loads, sized so nothing moves.
    const imgs = [...splashMarkup.matchAll(/<img\b[^>]*>/g)].map(m => m[0]);
    assert.equal(imgs.length, 1);
    assert.equal(attr(imgs[0], 'src'), 'assets/icon.png');
    assert.ok(attr(imgs[0], 'width') && attr(imgs[0], 'height'));
});

test('the splash says what Meshwright is and who makes it', () => {
    const text = splashMarkup.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
    assert.match(text, /Meshwright/);
    assert.match(text, /Made by Geekatplay Studio/);
    for (const word of ['OBJ', 'FBX', 'GLB', 'STL', 'filament', 'resin', 'colour']) assert.match(text, new RegExp(word));
    assert.match(text, /Buy me a coffee/);
    assert.match(text, /Click anywhere to start/);
    assert.match(splashMarkup, /id="splashVersion"/, 'the version has a place to arrive in');
});

test('the splash has exactly the three links, with the exact addresses', () => {
    const links = linksIn(splashMarkup);
    assert.equal(links.length, 3);
    assert.deepEqual(links.map(l => attr(l, 'data-url')), [COFFEE, YT_EN, YT_RU]);
    for (const l of links) assert.equal(attr(l, 'href'), attr(l, 'data-url'), 'href and data-url agree');
    assert.match(splashMarkup, />@geekatplay</);
    assert.match(splashMarkup, />@geekatplay-ru</);
});

test('About asks to subscribe to both channels, and its links open in the browser', () => {
    assert.match(aboutMarkup, /Subscribe on YouTube/);
    const urls = linksIn(aboutMarkup).map(l => attr(l, 'data-url'));
    assert.ok(urls.includes(YT_EN), '@geekatplay');
    assert.ok(urls.includes(YT_RU), '@geekatplay-ru');
    assert.ok(urls.includes(COFFEE), 'the coffee link is still there');
    for (const l of linksIn(aboutMarkup)) assert.equal(attr(l, 'href'), attr(l, 'data-url'));
    assert.match(aboutMarkup, />@geekatplay</);
    assert.match(aboutMarkup, />@geekatplay-ru</);
    assert.match(aboutMarkup, /in English/);
    assert.match(aboutMarkup, /in Russian/);
    // app.js opens every #about a[data-url] outside the window, falling back to window.open
    assert.match(appJs, /#about a\[data-url\]/);
    assert.match(appJs, /if \(!r \|\| !r\.success\) browser\(\)/);
});

/* ---------------------------------------------------------------- a stand-in page */
function makeNode(tag, attrs = {}, children = []) {
    const classes = new Set();
    const node = {
        tagName: tag.toUpperCase(), attrs, children, parentNode: null, listeners: {}, textContent: '',
        classList: { add: c => classes.add(c), remove: c => classes.delete(c), contains: c => classes.has(c) },
        getAttribute(name) { return name in this.attrs ? this.attrs[name] : null; },
        addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
        removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter(f => f !== fn); },
        removeChild(child) { this.children = this.children.filter(c => c !== child); child.parentNode = null; },
        contains(other) { for (let n = other; n; n = n.parentNode) if (n === this) return true; return false; },
        querySelectorAll(selector) {
            assert.equal(selector, 'a[data-url]');
            const out = [];
            const walk = n => n.children.forEach(c => { if (c.tagName === 'A' && c.attrs['data-url']) out.push(c); walk(c); });
            walk(this);
            return out;
        },
        focus() { page.document.activeElement = this; },
    };
    children.forEach(c => { c.parentNode = node; });
    return node;
}

let page;
function makePage({ search = '', hash = '', api = null, errsAlready = false } = {}) {
    const link = url => makeNode('a', { 'data-url': url, href: url }, [
        makeNode('svg', {}, [makeNode('path')]), makeNode('span', {}, [makeNode('strong')]),
    ]);
    const version = makeNode('span', { id: 'splashVersion' });
    const card = makeNode('div', { class: 'splash-card' }, [
        makeNode('h1', {}, [version]), makeNode('p'),
        makeNode('div', {}, [link(COFFEE), makeNode('div', {}, [link(YT_EN), link(YT_RU)])]),
        makeNode('p', { class: 'splash-hint' }),
    ]);
    const root = makeNode('div', { id: 'splash' }, [card]);
    const body = makeNode('body', {}, [root]);
    const btnOpen = makeNode('button', { id: 'btnOpen' });
    const byId = { splash: root, splashVersion: version, btnOpen };
    const opened = [];
    const win = {
        location: { search, hash }, listeners: {}, opened,
        addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
        removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter(f => f !== fn); },
        matchMedia: () => ({ matches: true }),            // less motion: closing is immediate
        open: url => { opened.push(url); return null; },
    };
    if (api) win.pywebview = { api };
    if (errsAlready) win.__errs = [];
    const document = {
        activeElement: body, body,
        getElementById: id => byId[id] || null,
        contains: n => body.contains(n) || n === btnOpen,
    };
    page = { win, document, root, body, card, btnOpen, version, links: root.querySelectorAll('a[data-url]') };
    const context = vm.createContext({ window: win, document, location: win.location, setTimeout, console });
    vm.runInContext(scriptMatch[1], context);
    return page;
}

function fire(target, type, props = {}) {
    const e = {
        type, target, defaultPrevented: false, stopped: false, immediate: false, ...props,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this.stopped = true; },
        stopImmediatePropagation() { this.stopped = true; this.immediate = true; },
    };
    for (let n = target; n && !e.stopped; n = n.parentNode) (n.listeners[type] || []).slice().forEach(fn => fn(e));
    return e;
}
function key(k, mods = {}) {
    const e = { type: 'keydown', key: k, target: page.document.activeElement, defaultPrevented: false, immediate: false,
        ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...mods,
        preventDefault() { this.defaultPrevented = true; }, stopPropagation() {}, stopImmediatePropagation() { this.immediate = true; } };
    (page.win.listeners.keydown || []).slice().forEach(fn => fn(e));
    return e;
}
const isUp = p => p.root.parentNode === p.body && p.win.meshwrightSplash.open;
const flush = () => new Promise(r => setTimeout(r, 0));

/* ---------------------------------------------------------------- what closes it */
test('the pure rule: a click on a link (or anything inside one) keeps it, anywhere else closes it', () => {
    const p = makePage();
    const { dismisses } = p.win.meshwrightSplash;
    const [coffee, en] = p.links;
    assert.equal(dismisses(coffee, p.root), false);
    assert.equal(dismisses(en.children[0].children[0], p.root), false, 'the play icon inside the link');
    assert.equal(dismisses(en.children[1].children[0], p.root), false, 'the channel name inside the link');
    assert.equal(dismisses(p.card, p.root), true);
    assert.equal(dismisses(p.root, p.root), true, 'the dimmed backdrop');
    assert.equal(dismisses(p.card.children[0], p.root), true, 'the title');
    assert.equal(dismisses(makeNode('a', { href: '#' }), p.root), true, 'a plain anchor with no data-url is not one of its links');
});

test('the pure rule for keys', () => {
    const { keyAction } = makePage().win.meshwrightSplash;
    assert.equal(keyAction({ key: 'Escape' }, false), 'close');
    assert.equal(keyAction({ key: 'Escape' }, true), 'close');
    assert.equal(keyAction({ key: 'Enter' }, false), 'close');
    assert.equal(keyAction({ key: 'Enter' }, true), 'link', 'Enter on a link opens it');
    assert.equal(keyAction({ key: 'Tab' }, false), 'trap');
    assert.equal(keyAction({ key: 'Shift' }, false), 'pass');
    assert.equal(keyAction({ key: 'Alt' }, false), 'pass', 'Alt+Tab to another program leaves it up');
    assert.equal(keyAction({ key: 'o', ctrlKey: true }, false), 'close-pass', 'Ctrl+O still opens a model');
});

test('it is up after the script runs, and has the focus', () => {
    const p = makePage();
    assert.ok(isUp(p));
    assert.equal(p.document.activeElement, p.root);
});

test('a click on a link opens it outside and leaves the splash up', async () => {
    const asked = [];
    const p = makePage({ api: { open_url: url => { asked.push(url); return Promise.resolve({ success: true }); } } });
    for (const link of p.links) {
        const e = fire(link.children[1] || link, 'click');
        assert.ok(e.defaultPrevented, 'the window itself never follows the link');
    }
    await flush();
    assert.deepEqual(asked, [COFFEE, YT_EN, YT_RU]);
    assert.deepEqual(p.win.opened, [], 'the bridge opened them');
    assert.ok(isUp(p), 'still up');
});

test('an address the bridge turns down still opens in the browser', async () => {
    const p = makePage({ api: { open_url: url => Promise.resolve(url === COFFEE ? { success: true } : { success: false, error: 'URL not allowed.' }) } });
    fire(p.links[0], 'click');
    fire(p.links[2], 'click');
    await flush();
    assert.deepEqual(p.win.opened, [YT_RU]);
    assert.ok(isUp(p));
});

test('with no bridge yet, a link opens through window.open', () => {
    const p = makePage();
    fire(p.links[1], 'click');
    assert.deepEqual(p.win.opened, [YT_EN]);
    assert.ok(isUp(p));
});

test('a click anywhere else closes it, gives the focus back to the app, and it is gone from the page', () => {
    const p = makePage();
    const e = fire(p.card.children[1], 'click');
    assert.ok(e.stopped, 'the click goes no further than the splash');
    assert.equal(p.root.parentNode, null, 'removed');
    assert.equal(p.win.meshwrightSplash.open, false);
    assert.equal(p.document.activeElement, p.btnOpen);
    assert.deepEqual(p.win.listeners.keydown, [], 'its key listener is gone too');
});

test('pressing on the splash does not reach the 3D view or the page under it', () => {
    const p = makePage();
    for (const type of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'wheel']) {
        assert.ok(fire(p.root, type).stopped, type);
    }
    assert.ok(fire(p.root, 'contextmenu').defaultPrevented);
});

test('a model dragged onto the window moves it aside at once', () => {
    const p = makePage();
    const e = fire(p.root, 'dragenter');
    assert.ok(e.defaultPrevented, 'the window does not open the file itself');
    assert.equal(p.root.parentNode, null);
});

test('Esc and Enter close it; Enter on a focused link opens the link instead', () => {
    let p = makePage();
    let e = key('Escape');
    assert.ok(e.immediate && e.defaultPrevented, 'the app does not also act on Esc');
    assert.equal(p.root.parentNode, null);

    p = makePage();
    key('Enter');
    assert.equal(p.root.parentNode, null);

    p = makePage();
    p.links[0].focus();
    e = key('Enter');
    assert.equal(e.defaultPrevented, false, 'the link gets its own Enter');
    assert.ok(isUp(p));
});

test('Tab stays inside the splash, going round its links', () => {
    const p = makePage();
    key('Tab');
    assert.equal(p.document.activeElement, p.links[0]);
    key('Tab'); key('Tab');
    assert.equal(p.document.activeElement, p.links[2]);
    key('Tab');
    assert.equal(p.document.activeElement, p.links[0], 'round again');
    key('Tab', { shiftKey: true });
    assert.equal(p.document.activeElement, p.links[2]);
    assert.ok(isUp(p));
});

test('a shortcut closes it and still reaches the app', () => {
    const p = makePage();
    const e = key('o', { ctrlKey: true });
    assert.equal(e.immediate, false);
    assert.equal(e.defaultPrevented, false);
    assert.equal(p.root.parentNode, null);
    const shift = makePage();
    key('Shift');
    assert.ok(isUp(shift), 'a lone Shift leaves it up');
});

test('the version arrives from the engine when the bridge is there', async () => {
    const p = makePage({ api: { about_info: () => Promise.resolve({ success: true, version: '2.7.1' }) } });
    await flush();
    assert.equal(p.version.textContent, 'v2.7.1');
});

test('the version also arrives when the bridge comes later', async () => {
    const p = makePage();
    p.win.pywebview = { api: { about_info: () => Promise.resolve({ success: true, version: '9.9.9' }) } };
    (p.win.listeners.pywebviewready || []).forEach(fn => fn({}));
    await flush();
    assert.equal(p.version.textContent, 'v9.9.9');
});

/* ---------------------------------------------------------------- automation */
test('?nosplash and #nosplash keep it away', () => {
    for (const where of [{ search: '?nosplash' }, { hash: '#nosplash' }, { search: '?x=1&nosplash=1' }]) {
        const p = makePage(where);
        assert.equal(p.root.parentNode, null, JSON.stringify(where));
        assert.equal(p.win.meshwrightSplash.open, false);
        assert.deepEqual(p.win.listeners.keydown || [], [], 'and listens to nothing');
    }
    assert.ok(isUp(makePage({ search: '?nosplashy' })), 'only the flag itself counts');
    assert.match(head, /nosplash[\s\S]*classList\.add\('nosplash'\)/, '<head> hides it before it can be drawn');
    assert.match(head, /\.nosplash #splash \{ display: none; \}/);
});

test('an app-driver installing window.__errs closes it, and keeps what it installed', () => {
    const p = makePage();
    assert.ok(isUp(p));
    assert.equal(p.win.__errs, undefined, 'reads as not there yet');
    p.win.__errs = p.win.__errs || [];
    assert.equal(p.root.parentNode, null, 'closed before the first real click');
    p.win.__errs.push('kept');
    assert.deepEqual(p.win.__errs, ['kept']);
    assert.ok(Object.getOwnPropertyDescriptor(p.win, '__errs').writable, 'a plain property again');

    const already = makePage({ errsAlready: true });
    assert.equal(already.root.parentNode, null, 'a page already being driven never shows it');
});

test('closed by a person, window.__errs is left as it was', () => {
    const p = makePage();
    fire(p.root, 'click');
    assert.equal(Object.getOwnPropertyDescriptor(p.win, '__errs'), undefined);
});

test('window.meshwrightSplash.close() closes it at once, and twice is harmless', () => {
    const p = makePage();
    p.win.meshwrightSplash.close();
    assert.equal(p.root.parentNode, null);
    p.win.meshwrightSplash.close();
    assert.equal(p.win.meshwrightSplash.open, false);
});

test('without reduced motion it fades for 150 ms, then leaves the page', async () => {
    const p = makePage();
    p.win.matchMedia = () => ({ matches: false });
    fire(p.card, 'click');
    assert.ok(p.root.classList.contains('splash-out'), 'fading');
    assert.equal(p.root.parentNode, p.body, 'still there while it fades, catching a second click');
    await new Promise(r => setTimeout(r, 200));
    assert.equal(p.root.parentNode, null);
});
