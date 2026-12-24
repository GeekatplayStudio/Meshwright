// The window's words in other languages (ui/js/i18n.js): plurals, numbers, the fallback,
// and the tagged text of the page. The Python side is tests/test_i18n.py.
const test = require('node:test');
const assert = require('node:assert/strict');
const i18n = require('../ui/js/i18n.js');
const en = require('../ui/locales/en.json');
const ru = require('../ui/locales/ru.json');

const NBSP = '\u00a0';
const english = () => i18n.setCatalogue('en', en);
const russian = (catalogue = ru) => i18n.setCatalogue('ru', catalogue, en);

// The same table as tests/test_i18n.py, which checks engine/i18n.py's own rule gives it.
const RUSSIAN = [[0, 'many'], [1, 'one'], [2, 'few'], [3, 'few'], [4, 'few'], [5, 'many'], [10, 'many'],
    [11, 'many'], [12, 'many'], [14, 'many'], [15, 'many'], [20, 'many'], [21, 'one'], [22, 'few'], [25, 'many'],
    [101, 'one'], [111, 'many'], [112, 'many'], [122, 'few'], [1001, 'one'], [1.5, 'other'], [0.5, 'other'],
    [2.0, 'few'], [-1, 'one'], [-5, 'many']];
const ENGLISH = [[0, 'other'], [1, 'one'], [2, 'other'], [11, 'other'], [21, 'other'], [1.0, 'one'],
    [1.5, 'other'], [-1, 'one']];

test('the tests read it in English, from en.json', () => {
    assert.equal(i18n.language(), 'en');
    assert.equal(i18n.t('count.models', { count: 1 }), '1 model');
    assert.equal(i18n.t('count.models', { count: 5 }), '5 models');
    assert.equal(i18n.t('language.label'), 'Language');
});

test('the Russian plural rule', () => {
    for (const [n, form] of RUSSIAN) assert.equal(i18n.pluralForm('ru', n), form, String(n));
});

test('the English plural rule', () => {
    for (const [n, form] of ENGLISH) assert.equal(i18n.pluralForm('en', n), form, String(n));
    assert.equal(i18n.pluralForm('en', NaN), 'other');
});

test('Russian messages choose their form by the count', () => {
    russian();
    try {
        assert.deepEqual([1, 2, 5, 11, 21, 22, 1234, 1235].map(n => i18n.t('count.models', { count: n })),
            ['1 модель', '2 модели', '5 моделей', '11 моделей', '21 модель', '22 модели', '1234 модели', '1235 моделей']);
    } finally { english(); }
});

test('numbers as each language writes them', () => {
    assert.equal(i18n.number(1234.5, 1), '1,234.5');
    assert.equal(i18n.number(1234), '1,234');
    assert.equal(i18n.number(-1234.5, 1), '-1,234.5');
    assert.equal(i18n.mm(0.4), '0.4 mm');
    assert.equal(i18n.percent(12.34, 1), '12.3%');
    russian();
    try {
        assert.equal(i18n.number(1234.5, 1), `1${NBSP}234,5`);
        assert.equal(i18n.number(1234567.891, 1), `1${NBSP}234${NBSP}567,9`);
        assert.equal(i18n.number(0.4, 2), '0,40');
        assert.equal(i18n.number(-1234.5, 1), `-1${NBSP}234,5`);
        assert.equal(i18n.mm(1234.5), `1${NBSP}234,5${NBSP}мм`);
        assert.equal(i18n.percent(12.34, 1), `12,3${NBSP}%`);
    } finally { english(); }
});

test('what is missing falls back to English, then to the id', () => {
    russian({ 'common.ok': 'Хорошо' });
    try {
        assert.equal(i18n.t('common.ok'), 'Хорошо');
        assert.equal(i18n.t('common.cancel'), 'Cancel');
        assert.equal(i18n.t('count.parts', { count: 3 }), '3 parts', "English's own rule for an English message");
        assert.equal(i18n.t('no.such.message', { name: 'x' }), 'no.such.message');
    } finally { english(); }
});

test('placeholders', () => {
    assert.equal(i18n.t('format.mm', { value: '0.4' }), '0.4 mm');
    assert.equal(i18n.t('format.mm'), '{value} mm', 'a placeholder not given stays, rather than vanishing');
    assert.equal(i18n.t('format.mm', { value: 3, extra: 'ignored' }), '3 mm');
    assert.equal(i18n.t('count.models'), '{count} models', 'no count: the general form');
});

/* A stand-in for a piece of the page: just what applyStatic uses. */
function fakeElement(attrs, text = '') {
    return {
        attrs: { ...attrs }, textContent: text,
        getAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null; },
        setAttribute(name, value) { this.attrs[name] = String(value); },
        hasAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attrs, name); },
    };
}
function fakeRoot(elements) {
    return {
        querySelectorAll(selector) {
            const attr = selector.slice(1, -1);
            return elements.filter(el => el.hasAttribute(attr));
        },
    };
}

test('tagged text in the page changes language, and English leaves the page as written', () => {
    const label = fakeElement({ 'data-i18n': 'language.label' }, 'Language');
    const close = fakeElement({ 'data-i18n-title': 'common.close', title: 'Close' });
    const box = fakeElement({ 'data-i18n-placeholder': 'common.cancel', placeholder: 'Cancel' });
    const unknown = fakeElement({ 'data-i18n': 'not.in.any.catalogue' }, 'Kept as written');
    const root = fakeRoot([label, close, box, unknown]);

    assert.equal(i18n.applyStatic(root), 0, 'English: nothing is touched');
    assert.equal(label.textContent, 'Language');

    russian();
    try {
        assert.equal(i18n.applyStatic(root), 3);
        assert.equal(label.textContent, 'Язык');
        assert.equal(close.attrs.title, 'Закрыть');
        assert.equal(box.attrs.placeholder, 'Отмена');
        assert.equal(unknown.textContent, 'Kept as written', 'an id no catalogue has keeps the English text');
        assert.equal(i18n.applyStatic(null), 0);
    } finally { english(); }
});

test('a catalogue that is not one is ignored, and English is always there', () => {
    i18n.setCatalogue('', null, null);
    try {
        assert.equal(i18n.language(), 'en');
        assert.equal(i18n.t('language.label'), 'language.label', 'no catalogue: the id');
    } finally { english(); }
    assert.equal(i18n.t('language.label'), 'Language');
});

/* ------------------------------------------------ in the window: i18n.js as the page runs it */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const SOURCE = fs.readFileSync(path.join(__dirname, '../ui/js/i18n.js'), 'utf8');

function runInPage({ served = true, answer = null, ready = false, search = '', store = undefined, failing = 0 } = {}) {
    const reloads = { count: 0 };
    const listeners = {};
    const asked = [];
    const win = { addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); } };
    const bridge = { i18n: async () => { asked.push('i18n'); return answer; } };
    if (ready) win.pywebview = { api: bridge };
    class XMLHttpRequest {
        open(method, url, async) { this.url = url; this.async = async; }
        send() {
            if (!served || failing-- > 0) throw new Error('not served');
            assert.match(this.url, /^locales\/(en|ru)\.json$/);
            assert.equal(this.async, false, 'read before the next script runs');
            this.status = 200;
            this.responseText = JSON.stringify(this.url.includes('ru') ? ru : en);
        }
    }
    const tagged = fakeElement({ 'data-i18n': 'language.label' }, 'Language');
    const document = fakeRoot([tagged]);
    document.documentElement = fakeElement({ lang: 'en' });
    const timers = [];
    const context = vm.createContext({
        window: win, document, location: { search, reload: () => { reloads.count++; } }, sessionStorage: store, XMLHttpRequest, console, Intl, Promise,
        setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
    });
    vm.runInContext(SOURCE, context);
    const start = () => { win.pywebview = { api: bridge }; for (const fn of listeners.pywebviewready || []) fn(); };
    return { win, reloads, asked, tagged, start, timers, html: document.documentElement, i18n: win.meshwrightI18n };
}

test('in the window: English at once, before the engine is ready', () => {
    const page = runInPage();
    assert.equal(page.i18n.t('count.models', { count: 2 }), '2 models');
    assert.equal(page.win.t('language.label'), 'Language', 'window.t is the same t');
    assert.deepEqual(page.asked, [], 'no call before pywebview is ready');
});

test('in the window: one call at pywebviewready brings the language, and the tagged text follows', async () => {
    const page = runInPage({ answer: { success: true, language: 'ru', catalogue: ru, fallback: en } });
    page.start();
    page.start();                                       // a second ready event asks nothing more
    assert.equal(await page.i18n.ready, 'ru');
    assert.deepEqual(page.asked, ['i18n']);
    assert.equal(page.i18n.t('count.models', { count: 5 }), '5 моделей');
    assert.equal(page.tagged.textContent, 'Язык');
});

test('in the window: English from the engine leaves the page as written', async () => {
    const page = runInPage({ ready: true, answer: { success: true, language: 'en', catalogue: en, fallback: {} } });
    assert.equal(await page.i18n.ready, 'en');
    assert.equal(page.tagged.textContent, 'Language');
    assert.equal(page.html.attrs.lang, 'en');
});

test('in the window: the page says which language it is in, and About can read the choices', async () => {
    const languages = [{ id: 'en', name: 'English' }, { id: 'ru', name: 'Русский' }];
    const before = runInPage();
    assert.equal(before.i18n.choices(), null, 'nothing to say before the engine has answered');

    const page = runInPage({ answer: { success: true, language: 'ru', catalogue: ru, fallback: en,
        choice: '', next: 'ru', system: 'ru', languages } });
    page.start();
    assert.equal(await page.i18n.ready, 'ru');
    assert.equal(page.html.attrs.lang, 'ru', '<html lang="ru">, for screen readers and spelling');
    const choices = page.i18n.choices();
    assert.deepEqual({ ...choices, languages: [...choices.languages] }, { choice: '', next: 'ru', system: 'ru', languages });
    choices.languages.push({ id: 'xx', name: 'changed' });
    assert.equal(page.i18n.choices().languages.length, 2, 'a copy: the page cannot change what the engine said');

    const english = runInPage({ ready: true, answer: { success: true, language: 'en', catalogue: en, fallback: {},
        choice: 'ru', next: 'ru', system: 'en', languages } });
    assert.equal(await english.i18n.ready, 'en');
    assert.equal(english.html.attrs.lang, 'en');
    assert.equal(english.i18n.choices().next, 'ru', 'a change waiting for the next start');
});

test('in the window: a failed call, or no engine, stays English and does not hang', async () => {
    const failed = runInPage({ ready: true, answer: { success: false, error: 'no' } });
    assert.equal(await failed.i18n.ready, 'en');
    assert.equal(failed.i18n.t('common.close'), 'Close');

    const alone = runInPage({ served: false });
    assert.equal(alone.i18n.t('common.close'), 'common.close', 'not served and no engine: the ids');
    const late = alone.timers.find(timer => timer.ms >= 10000);
    assert.ok(late, 'a last-resort timer');
    late.fn();
    assert.equal(await alone.i18n.ready, 'en');

    const missing = runInPage({ served: false, answer: { success: true, language: 'ru', catalogue: { 'common.ok': 'Хорошо' }, fallback: {} } });
    missing.start();
    assert.equal(await missing.i18n.ready, 'ru');
    assert.equal(missing.i18n.t('common.close'), 'common.close', 'no English anywhere: the id');
});

test('in the window: the language in the page address is there before any other script, on the very first start', async () => {
    const page = runInPage({ search: '?lang=ru', answer: { success: true, language: 'ru', catalogue: ru, fallback: en } });
    assert.equal(page.win.t('language.label'), 'Язык', 'nothing kept, no answer yet');
    assert.equal(page.tagged.textContent, 'Язык');
    page.tagged.textContent = 'changed by a script';
    page.start();
    assert.equal(await page.i18n.ready, 'ru');
    assert.equal(page.tagged.textContent, 'changed by a script', 'the answer is the same words: nothing is put back');

    assert.equal(runInPage({ search: '?lang=en' }).win.t('language.label'), 'Language');
    assert.equal(runInPage({ search: '?lang=../../x' }).win.t('language.label'), 'Language', 'only a language id');
});

test('in the window: words that could not be read are asked for again, then the page is read again once', async () => {
    const memory = new Map();
    const store = { getItem: (k) => memory.get(k) ?? null, setItem: (k, v) => memory.set(k, v) };
    const answer = { success: true, language: 'ru', catalogue: ru, fallback: en };

    const slow = runInPage({ search: '?lang=ru', failing: 2, store, answer });
    assert.equal(slow.win.t('language.label'), 'Язык', 'the third try');
    slow.start();
    await slow.i18n.ready;
    assert.equal(slow.reloads.count, 0);

    const never = runInPage({ search: '?lang=ru', served: false, store, answer });
    never.start();
    await new Promise((r) => setImmediate(r));
    assert.equal(never.reloads.count, 1);

    const again = runInPage({ search: '?lang=ru', served: false, store, answer });
    again.start();
    assert.equal(await again.i18n.ready, 'ru', 'never a second time');
    assert.equal(again.reloads.count, 0);
});
