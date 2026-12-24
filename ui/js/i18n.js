/* Meshwright — Geekatplay Studio
   The window's words in the person's language. Loaded before every other script.

   The catalogues are ui/locales/<language>.json, the same files engine/i18n.py reads:
   flat dotted ids, {name} placeholders, and plural forms as an object chosen by the
   `count` parameter ({one, other} in English; {one, few, many, other} in Russian).
   What is missing falls back to English, then to the id itself.

     t('count.models', { count: 5 })    "5 models" / "5 моделей"
     number(1234.5, 1)                  "1,234.5"  / "1 234,5"
     mm(0.4, 1)                         "0.4 mm"   / "0,4 мм"

   A placeholder's value is put in as it is (String()): a number to show with its
   thousands goes through number() first.

   The engine says which language at start, with one call (api.i18n()) once
   pywebview is ready; `ready` settles when it has. Until then, and wherever the
   engine is not there (the Node tests), it is English. A change of language waits
   for the next start; choices() keeps what the engine said about choosing (About's
   Language box reads it). In another language the page's <html lang> says which.

   Text written in index.html stays there, in English, as its own fallback. An
   element that should change language says which message it is:
     <span data-i18n="language.label">Language</span>
     <button data-i18n-title="common.close" title="Close">
   and applyStatic(root) puts in the words of the language in use. In English the
   page is left exactly as written. data-i18n goes on an element holding only text:
   its content is replaced whole.

   window.meshwrightI18n is the whole of it; window.t is t, for short. In Node
   (tests/*.cjs) module.exports has the same, with English loaded. */
/* global module, require */
(function () {
    'use strict';
    const EN = 'en';
    const own = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k);
    const state = { language: EN, catalogue: {}, fallback: {}, choices: null };
    const rules = new Map(), formats = new Map();

    /* "one", "few", "many" or "other": CLDR's answer, through Intl.PluralRules. */
    function pluralForm(language, n) {
        const x = Math.abs(Number(n));
        if (!Number.isFinite(x)) return 'other';
        let rule = rules.get(language);
        if (rule === undefined) {
            try { rule = new Intl.PluralRules(language); } catch { rule = null; }
            rules.set(language, rule);
        }
        return rule ? rule.select(x) : (x === 1 ? 'one' : 'other');
    }

    function pick(entry, language, params) {
        if (typeof entry === 'string') return entry;
        if (entry && typeof entry === 'object') {
            const count = params && params.count;
            const form = typeof count === 'number' ? pluralForm(language, count) : 'other';
            const text = own(entry, form) ? entry[form] : entry.other;
            return typeof text === 'string' ? text : null;
        }
        return null;
    }

    function fill(text, params) {
        if (!params) return text;
        return text.replace(/\{([A-Za-z_][A-Za-z0-9_]*)\}/g,
            (whole, name) => (own(params, name) ? String(params[name]) : whole));
    }

    /* The message `key` in the language in use, its {placeholders} filled from `params`. */
    function t(key, params) {
        let text = own(state.catalogue, key) ? pick(state.catalogue[key], state.language, params) : null;
        if (text === null && own(state.fallback, key)) text = pick(state.fallback[key], EN, params);
        return fill(text === null ? String(key) : text, params);
    }

    /* `x` with `digits` decimals and its thousands grouped, as the language writes it. */
    function number(x, digits = 0) {
        const d = Math.max(0, Math.min(20, Math.trunc(Number(digits) || 0)));
        const tag = `${state.language}:${d}`;
        let f = formats.get(tag);
        if (f === undefined) {
            try {
                f = new Intl.NumberFormat(state.language, { minimumFractionDigits: d, maximumFractionDigits: d });
            } catch {
                f = null;
            }
            formats.set(tag, f);
        }
        return f ? f.format(Number(x)) : Number(x).toFixed(d);
    }

    const mm = (x, digits = 1) => t('format.mm', { value: number(x, digits) });
    const percent = (x, digits = 0) => t('format.percent', { value: number(x, digits) });

    /* Use these messages from now on. `fallback`: the English ones, for anything missing. */
    function setCatalogue(language, catalogue, fallback) {
        state.language = typeof language === 'string' && language ? language : EN;
        state.catalogue = catalogue && typeof catalogue === 'object' ? catalogue : {};
        state.fallback = state.language === EN ? {} : (fallback && typeof fallback === 'object' ? fallback : {});
        formats.clear();
    }

    /* Swap the text of every tagged element under `root` for the language in use. */
    const STATIC = [['data-i18n', null], ['data-i18n-title', 'title'],
        ['data-i18n-placeholder', 'placeholder'], ['data-i18n-aria-label', 'aria-label']];
    function applyStatic(root) {
        if (state.language === EN || !root || typeof root.querySelectorAll !== 'function') return 0;
        let changed = 0;
        for (const [attr, target] of STATIC) {
            const found = [...root.querySelectorAll(`[${attr}]`)];
            if (root.hasAttribute && root.hasAttribute(attr)) found.unshift(root);
            for (const el of found) {
                const key = el.getAttribute(attr);
                if (!key || !(own(state.catalogue, key) || own(state.fallback, key))) continue;
                const text = t(key);
                if (target === null) el.textContent = text;
                else el.setAttribute(target, text);
                changed++;
            }
        }
        return changed;
    }

    const language = () => state.language;
    const has = (key) => own(state.catalogue, key) || own(state.fallback, key);
    /* What the engine said about choosing (About, Language): {choice, next, system,
       languages: [{id, name}]}, or null before it has answered (or without it). */
    const choices = () => (state.choices ? { ...state.choices, languages: [...state.choices.languages] } : null);

    /* The language and its words, kept in the page's storage for the next start: the
       engine answers only once pywebview is ready, and the scripts write their text long
       before that. The page's address says the language too (told, below) and comes first;
       these serve a page opened without it.
       set_language's answer brings the next start's words, so a change is right at once. */
    const KEPT = 'mw.i18n';
    function kept() {
        try {
            const saved = JSON.parse(localStorage.getItem(KEPT) || 'null');
            if (saved && typeof saved.language === 'string' && saved.catalogue && typeof saved.catalogue === 'object') return saved;
        } catch { /* no storage, or not ours: English until the engine answers */ }
        return null;
    }
    function remember(language, catalogue) {
        try {
            if (!language || language === EN) localStorage.removeItem(KEPT);
            else if (catalogue && typeof catalogue === 'object') localStorage.setItem(KEPT, JSON.stringify({ language, catalogue }));
        } catch { /* storage full or off: the next start waits for the engine, as before */ }
    }

    const api = { t, number, mm, percent, pluralForm, language, has, choices, setCatalogue, applyStatic, remember, ready: null };

    /* The language the engine put in the page's address (app.py _page_url): index.html?lang=ru.
       Null when the page was opened some other way. */
    function told() {
        const found = /[?&]lang=([a-z]{2,3})(?:&|$)/.exec(typeof location !== 'undefined' ? location.search || '' : '');
        return found ? found[1] : null;
    }

    /* English, from the page's own folder, before anything else runs: the scripts after
       this one can say things at once, long before pywebview is ready. A small file from
       the local server, read in a moment; without it (the page opened some other way)
       English comes with the engine's answer, and until then t() gives the ids. */
    function readWords(lang) {
        if (typeof XMLHttpRequest === 'undefined') return null;
        // Seen once, on a computer nearly out of memory: both files failed at the first start
        // and were there a moment later. The window then showed ids, so it asks again.
        for (let tries = 0; tries < 3; tries++) {
            try {
                const xhr = new XMLHttpRequest();
                xhr.open('GET', `locales/${lang}.json`, false);
                xhr.send(null);
                if ((xhr.status === 200 || xhr.status === 0) && xhr.responseText) return JSON.parse(xhr.responseText);
                if (xhr.status === 404) break;
            } catch { /* not served: the engine's answer brings it */ }
        }
        return null;
    }

    if (typeof window !== 'undefined') {
        const base = readWords(EN);
        if (base) setCatalogue(EN, base);
        // The language in the page's address decides, read fresh from its file: right on the
        // very first start, and after an update. The kept words serve when it is not there.
        const lang = told();
        const words = lang && lang !== EN ? readWords(lang) : null;
        const before = words ? { language: lang, catalogue: words }
            : lang === EN || typeof localStorage === 'undefined' ? null : kept();
        if (before && before.language !== EN) {
            setCatalogue(before.language, before.catalogue, base || {});
            if (typeof document !== 'undefined' && document.documentElement) {
                document.documentElement.setAttribute('lang', before.language);
                // Now, not at DOMContentLoaded: this script comes after the page's markup and
                // before the others, which then write their own text over it in this language.
                applyStatic(document);
            }
        }
        // True the first time only in this window's life, so a page can never reload for ever.
        const onceMore = () => {
            try {
                if (typeof location === 'undefined' || sessionStorage.getItem(KEPT)) return false;
                sessionStorage.setItem(KEPT, '1');
                return true;
            } catch { return false; }
        };
        let settle;
        api.ready = new Promise((resolve) => { settle = resolve; });
        let asked = false;
        const begin = async () => {
            const bridge = window.pywebview && window.pywebview.api;
            if (asked || !bridge || typeof bridge.i18n !== 'function') return;
            asked = true;
            try {
                const res = await bridge.i18n();
                if (res && res.success) {
                    const fallback = res.fallback && Object.keys(res.fallback).length ? res.fallback : base;
                    setCatalogue(res.language, res.catalogue, fallback);
                    remember(res.language, res.catalogue);
                    if (((!base && !before) || (lang && lang !== EN && !before)) && onceMore()) {
                        // The words' own file could not be read, so the scripts have written ids (or
                        // English) by now: read the page again, once.
                        location.reload();
                        return;
                    }
                    if (before && before.language !== EN && state.language === EN && typeof location !== 'undefined') {
                        // Kept words of another language, but this start is in English (Windows
                        // changed language under "Same as Windows"): the page has its English back
                        // only from the file, so read it again, once; nothing is kept now.
                        location.reload();
                        return;
                    }
                    state.choices = {
                        choice: typeof res.choice === 'string' ? res.choice : '',
                        next: typeof res.next === 'string' ? res.next : state.language,
                        system: typeof res.system === 'string' ? res.system : EN,
                        languages: Array.isArray(res.languages) ? res.languages : [],
                    };
                    if (typeof document !== 'undefined') {
                        // Screen readers and the spell checker read the page in its language;
                        // English leaves the page's own lang="en" as written.
                        const html = document.documentElement;
                        if (html && state.language !== EN) html.setAttribute('lang', state.language);
                        // The kept words were these: the page has them already, and tagging again
                        // would put back text the scripts have changed since (a status, a count).
                        const same = before && before.language === res.language
                            && JSON.stringify(before.catalogue) === JSON.stringify(res.catalogue);
                        if (!same) applyStatic(document);
                    }
                }
            } catch (err) {
                console.warn('[i18n] the language could not be read; the window stays in English', err);
            }
            settle(state.language);
        };
        window.addEventListener('pywebviewready', begin);
        begin();
        // Opened with no engine at all (a plain browser): English, and nothing waits for ever.
        setTimeout(() => { if (!asked) settle(state.language); }, 15000);
        window.meshwrightI18n = api;
        window.t = t;
    }
    if (typeof module !== 'undefined' && module.exports) {
        // The Node tests: English, from the same file the window reads.
        try { setCatalogue(EN, require('../locales/en.json')); } catch { /* the ids then */ }
        module.exports = api;
    }
})();
