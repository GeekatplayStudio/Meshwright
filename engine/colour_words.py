"""
Numbers and colour names in the words of colour printing's messages.

The colour modules wrote their numbers with Python's own format specs ("{x:.3g}",
"{n:,}", "{share:.0%}"), and in English every message must still read exactly as it
did. i18n.number() would not do: it always groups thousands, so a 1500 mm model
written "{:.3g}" or a "{:.1f}" length would change. These keep each spec as it was and
only change what a Russian reader writes differently: a decimal comma, a no-break
space between thousands, and a space before the per cent sign.

Colour names are data as well as words. The engine names a colour in English ("dark
blue", "lighter cyan", "grey 2") and that name is stored in the paint, compared, and
written into 3MF files as the filament's name, so it stays English; `name()` turns it
into words for a message at the moment it is said.
"""
import re

from engine import i18n

NBSP = "\u00a0"


def num(x, spec: str = "") -> str:
    """`x` formatted by `spec` exactly as f"{x:spec}" in English; in Russian with its own separators."""
    text = format(x, spec)
    if i18n.language() == "ru":
        text = text.replace(",", NBSP).replace(".", ",")
    return text


def pct(x, spec: str = ".0%") -> str:
    """A share (0..1) as f"{x:.0%}" writes it in English: "95%"; "95 %" in Russian."""
    text = format(x, spec)
    if i18n.language() == "ru":
        text = text[:-1].replace(",", NBSP).replace(".", ",") + NBSP + "%"
    return text


def mm(x, spec: str = "g") -> str:
    """A length as "{x:spec} mm" wrote it: "0.8 mm", "0,8 мм"."""
    return i18n.t("format.mm", value=num(x, spec))


# The families filament_colours names, each with a shade before it or none: the ids of
# the words the window already shows for them (filaments.colour.*).
_FAMILIES = ("black", "white", "grey", "red", "orange", "yellow", "green", "cyan", "blue", "purple",
             "pink", "brown")
_SHADE = re.compile(r"^(?:(dark|light) )?(" + "|".join(_FAMILIES) + r")$")
# Inks are named with a capital, as the five shipped with full colour are (mix.js DEFAULT_INKS).
_INKS = {"cyan": "c", "magenta": "m", "yellow": "y", "white": "w", "black": "k"}


def _plain(name: str) -> str | None:
    found = _SHADE.match(name)
    if not found:
        return None
    return i18n.t(f"filaments.colour.{found[1]}_{found[2]}" if found[1] else f"filaments.colour.{found[2]}")


def name(value) -> str:
    """
    An engine colour name in this process's language: "dark blue" -> "тёмно-синий".
    A name it did not make (one a person typed, a spool's own name) is said as it is.
    picture_colours.distinct_names adds "darker"/"lighter" or a number to tell two apart;
    those are said with the colour they qualify.
    """
    text = str(value if value is not None else "")
    if i18n.language() == "en" or not text:
        return text
    if text in ("Cyan", "Magenta", "Yellow", "White", "Black"):
        return i18n.t(f"mix.ink.{_INKS[text.lower()]}")
    plain = _plain(text)
    if plain is not None:
        return plain
    found = re.match(r"^(darker|lighter) (.+)$", text)
    if found and _plain(found[2]) is not None:
        return i18n.t(f"engine.colour_words.{found[1]}", colour=_plain(found[2]))
    found = re.match(r"^(.+) (\d+)$", text)
    if found and _plain(found[1]) is not None:
        return f"{_plain(found[1])} {found[2]}"
    return text


def names(values, joiner: str = ", ") -> str:
    """Several engine colour names, joined as the English messages join them."""
    return joiner.join(name(v) for v in values)


_SHARE = re.compile(r"^(.+) (\d+) %$")


def mix(words) -> str:
    """
    A mix as cmyk/palette.words wrote it ("Cyan 70 % + Yellow 30 %"), its filament
    names in this process's language. The English words are kept as they are: they are
    also stored in the paint and in the 3MF's own record of the mixes.
    """
    text = str(words or "")
    if i18n.language() == "en" or not text:
        return text
    out = []
    for part in text.split(" + "):
        found = _SHARE.match(part)
        out.append(f"{name(found[1])} {found[2]}{NBSP}%" if found else name(part))
    return " + ".join(out)
