"""
What a model's numbers mean, and putting it right when a file meant something else.

No mesh format records its unit. STL, OBJ and PLY are bare numbers, and Meshwright reads
every one of them as millimetres, as slicers do. A file modelled in centimetres therefore
arrives a tenth of its size, one in metres a thousandth, one in inches 25.4 times too
small. Some go the other way: a model exported "in centimetres" from a program working in
millimetres arrives ten times too large.

Nothing here guesses silently. The size is shown, the likely unit is suggested, and the
person chooses; changing it is one undoable step.
"""
from engine import i18n
from engine.mesh_analysis import TINY_MODEL_MM

# Millimetres in one of each unit a file's numbers might have been written in.
UNITS = {
    "mm": ("millimetres", 1.0),
    "cm": ("centimetres", 10.0),
    "m": ("metres", 1000.0),
    "in": ("inches", 25.4),
}

# Over this, the largest side is not millimetres either (the Diagnostics card and the
# file browser use the same line, so all three agree about the same model).
HUGE_MODEL_MM = 1000.0

# The size range a guess has to land in to be believed: what people actually print on
# a desktop machine. The order of FIXES is the order of preference when more than one
# lands in it, the same order the wall check has always used for a model too small.
LIKELY_MM = (20.0, 400.0)

# Every fix offered, as (key, what it says, factor). "Made in X" multiplies; "too large"
# divides by the same factors for the opposite mistake. The English here is the words;
# fix_words() says them in the person's language, with the short and "If it" forms the
# Fix scale card shows (it used to cut those out of the English with a regex).
FIXES = (
    ("m", "It was made in metres", 1000.0),
    ("in", "It was made in inches", 25.4),
    ("cm", "It was made in centimetres", 10.0),
    ("mm-from-cm", "It is 10 times too large", 0.1),
    ("mm-from-in", "It is 25.4 times too large (inches read as mm)", 1 / 25.4),
    ("mm-from-m", "It is 1000 times too large", 0.001),
)
FIX_FACTORS = {key: factor for key, _, factor in FIXES}


def fix_words(key: str) -> dict:
    """
    How a fix reads: "label" ("It was made in metres"), "short" for the card's list, after
    "The model" ("made in metres"), and "if_label" for a guess ("If it was made in metres").
    """
    base = "engine.units.fix." + key.replace("-", "_")
    return {"label": i18n.t(base), "short": i18n.t(base + ".short"), "if_label": i18n.t(base + ".if")}


def fixes() -> list[dict]:
    """Every fix as the card lists it: {"key", "label", "short", "if_label", "factor"}."""
    return [{"key": key, **fix_words(key), "factor": factor} for key, _, factor in FIXES]


def looks_wrong(largest_mm: float) -> bool:
    """True when a largest side this size is almost certainly not millimetres."""
    largest = float(largest_mm)
    return largest > 0 and (largest <= TINY_MODEL_MM or largest > HUGE_MODEL_MM)


def suggestions(largest_mm: float, likely=LIKELY_MM) -> list[dict]:
    """
    The fixes that would turn this model into a size people print, best first.

    Each is {"key", "label", "factor", "largest_mm"}. Empty when nothing lands in the
    range, which says "set the size by hand" rather than offering a guess.
    """
    largest = float(largest_mm)
    if largest <= 0:
        return []
    low, high = likely
    out = []
    for key, _, factor in FIXES:
        after = largest * factor
        if low <= after <= high:
            out.append({"key": key, **fix_words(key), "factor": factor, "largest_mm": round(after, 1)})
    return out


def describe_factor(factor: float) -> str:
    """'×10', '÷25.4', '×1.5' — how a factor reads on a button or in the log."""
    factor = float(factor)
    if factor >= 1:
        return f"×{factor:g}"
    inverse = 1.0 / factor
    return f"÷{round(inverse, 4):g}" if abs(inverse - round(inverse, 1)) < 1e-6 else f"×{factor:.4g}"
