"""
The words Meshwright shows, in the person's language.

One catalogue per language in ui/locales/<language>.json, read by this module and by
the window (ui/js/i18n.js) alike, so a message reads the same wherever it is made:

    "count.models": {"one": "{count} model", "other": "{count} models"}

Ids are flat and dotted. `{name}` is a placeholder, filled from the keywords given to
t(); a value is put in as it is (str()), so a number to show with its thousands is
passed through number() first. A message that depends on a count is an object of
plural forms, chosen by the `count` keyword: English has one and other, Russian
one, few, many and other (1 модель, 2 модели, 5 моделей, 1,5 модели).

What is missing falls back: the language's own catalogue, then English, then the id
itself, so a gap shows as a readable id rather than as nothing.

The language is one for the whole process. The window sets it at start
(startup_language: the person's choice, else the Windows display language) and a
change waits for the next start. The MCP server always speaks English: an AI
assistant reads it and answers the person in their own language. Helper processes
inherit MESHWRIGHT_LANG, which set_language() keeps up to date.
"""
import json
import os
import re
import threading

DEFAULT = "en"
# Each language under its own name: that is how a person looks for theirs.
LANGUAGES = {"en": "English", "ru": "Русский"}
ENV = "MESHWRIGHT_LANG"
SETTING = "language"

_lock = threading.Lock()
_catalogues: dict = {}
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def known(lang) -> str | None:
    """`lang` as one of LANGUAGES ("ru-RU" is "ru"), or None when Meshwright does not speak it."""
    lang = str(lang or "").strip().lower().replace("_", "-").split("-")[0]
    return lang if lang in LANGUAGES else None


_language = known(os.environ.get(ENV)) or DEFAULT


def language() -> str:
    """The language this process speaks: "en" or "ru"."""
    return _language


def set_language(lang, export: bool = True) -> str:
    """
    Speak `lang` from now on (anything not known: English). Returns the one set.
    `export`: helper processes started from here speak it too (MESHWRIGHT_LANG).
    """
    global _language
    _language = known(lang) or DEFAULT
    if export:
        os.environ[ENV] = _language
    return _language


def catalogue(lang=None) -> dict:
    """The messages of `lang` (this process's language by default). {} when its file cannot be read."""
    lang = known(lang) or (DEFAULT if lang else _language)
    with _lock:
        found = _catalogues.get(lang)
        if found is None:
            found = _catalogues[lang] = _read(lang)
        return found


def _read(lang: str) -> dict:
    from engine.runtime import resource_path
    try:
        with open(resource_path("ui", "locales", f"{lang}.json"), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}               # no words of its own: English, then the ids, still say something
    return found if isinstance(found, dict) else {}


def plural_form(lang, n) -> str:
    """
    Which plural form `n` takes in `lang`: "one", "few", "many" or "other".
    The same answers as the window's Intl.PluralRules (CLDR), written out by hand.
    A whole number held as a float (2.0) counts as whole, as it does in JavaScript.
    """
    try:
        n = abs(float(n))
    except (TypeError, ValueError):
        return "other"
    whole = n.is_integer()
    lang = known(lang) or DEFAULT
    if lang == "ru":
        if not whole:
            return "other"
        i = int(n)
        if i % 10 == 1 and i % 100 != 11:
            return "one"
        if 2 <= i % 10 <= 4 and not 12 <= i % 100 <= 14:
            return "few"
        return "many"
    return "one" if whole and n == 1 else "other"


def _pick(entry, lang: str, params: dict):
    if isinstance(entry, dict):
        count = params.get("count")
        form = plural_form(lang, count) if isinstance(count, (int, float)) and not isinstance(count, bool) else "other"
        text = entry.get(form, entry.get("other"))
        return text if isinstance(text, str) else None
    return entry if isinstance(entry, str) else None


def _fill(text: str, params: dict) -> str:
    if not params:
        return text
    return _PLACEHOLDER.sub(lambda m: str(params[m.group(1)]) if m.group(1) in params else m.group(0), text)


def t(key: str, **params) -> str:
    """The message `key` in this process's language, its {placeholders} filled from `params`."""
    lang = _language
    text = _pick(catalogue(lang).get(key), lang, params)
    if text is None and lang != DEFAULT:
        text = _pick(catalogue(DEFAULT).get(key), DEFAULT, params)
    return _fill(key if text is None else text, params)


def number(x, digits: int = 0, lang=None) -> str:
    """
    `x` with `digits` decimals and its thousands grouped: "1,234.5" in English,
    "1 234,5" in Russian (a no-break space, as the window's Intl.NumberFormat writes).
    English is exactly Python's own `f"{x:,.{digits}f}"`, rounding included.
    """
    lang = known(lang) or _language
    text = format(x, f",.{max(0, int(digits))}f")
    if lang == "ru":
        text = text.replace(",", "\u00a0").replace(".", ",")
    return text


def mm(x, digits: int = 1) -> str:
    """A length in millimetres, in words: "0.4 mm", "0,4 мм"."""
    return t("format.mm", value=number(x, digits))


def percent(x, digits: int = 0) -> str:
    """A percentage (`x` already out of 100), in words: "12%", "12 %"."""
    return t("format.percent", value=number(x, digits))


# ---------------------------------------------------------------- choosing the language

def system_language() -> str:
    """The Windows display language, when it is one Meshwright speaks; else English."""
    if os.name != "nt":
        return DEFAULT
    try:
        import ctypes
        langid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
    except Exception:                           # noqa: BLE001 - an unknown language is English
        return DEFAULT
    return {0x19: "ru"}.get(langid & 0x3FF, DEFAULT)


def saved_choice() -> str:
    """The language the person chose ("en", "ru"), or "" for the same as Windows."""
    from engine import settings
    return known(settings.get(SETTING)) or ""


def save_choice(lang) -> str:
    """Keep the person's choice for the next start. "" (or "auto"): the same as Windows."""
    from engine import settings
    chosen = known(lang) or ""
    settings.put(SETTING, chosen or None)
    return chosen


def startup_language() -> str:
    """The language a start of the window uses: the person's choice, else Windows's."""
    return saved_choice() or system_language()
