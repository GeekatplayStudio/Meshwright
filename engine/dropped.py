"""
Files dropped on the window, sorted into what to open and what to leave.

Windows hands over everything that was selected when the drag started, in no
order Meshwright can count on. An OBJ is often dragged with its .mtl and its
textures; opening the first file of those once opened nothing, because the first
was the .mtl. So: every model and ZIP among them opens, an OBJ's side files go
quietly, and when nothing can open the person is told what was dropped and what
Meshwright opens instead.
"""
import os

from engine import i18n
from engine.fetch import SIDE_EXTENSIONS
from engine.validation import LOAD_EXTENSIONS

# The most models one drop opens; past this the rest are named, not opened.
MAX_OPEN = 20

KINDS = ", ".join(e.upper().lstrip(".") for e in sorted(LOAD_EXTENSIONS))


def _names(paths, most=4):
    names = [os.path.basename(p.rstrip("\\/")) or p for p in paths]
    shown = ", ".join(names[:most])
    return shown + (i18n.t("engine.dropped.and_more", count=len(names) - most) if len(names) > most else "")


def sort_dropped(paths, without_path=()):
    """
    `paths`: full paths of the dropped files. `without_path`: names of dropped files
    Windows gave no path for (from inside a ZIP shown in Explorer, a web page, or some
    other apps). Returns
        {"open": [paths to open, in the order dropped, at most MAX_OPEN],
         "link": a .url file to hand to the window's link box, or "",
         "note": {"title", "body"} to show, or None}
    """
    models, links, folders, other = [], [], [], []
    for p in paths:
        if not isinstance(p, str) or not p.strip():
            continue
        ext = os.path.splitext(p)[1].lower()
        if os.path.isdir(p):
            folders.append(p)
        elif ext in LOAD_EXTENSIONS or ext == ".zip":
            if p not in models:
                models.append(p)
        elif ext == ".url":
            links.append(p)
        elif ext not in SIDE_EXTENSIONS:
            other.append(p)
    # A web browser's link drag can bring an Internet shortcut with no path: the
    # link box deals with the address, so that is not a file that went missing.
    lost = [n for n in without_path if isinstance(n, str) and n and not n.lower().endswith(".url")]

    note = None
    opened = models[:MAX_OPEN]
    lost_models = [n for n in lost if os.path.splitext(n)[1].lower() in LOAD_EXTENSIONS | {".zip"}]
    # One thing or several: `count` is 1 or 2, so a language with many plural forms
    # still says "it" or "them" rather than agreeing with a number nobody sees.
    if models and lost_models:
        lost_n = 1 if len(lost_models) == 1 else 2
        note = {"title": i18n.t("engine.dropped.not_opened", names=_names(lost_models)),
                "body": i18n.t("engine.dropped.lost_where", count=lost_n)
                        + i18n.t("engine.dropped.lost_others", count=1 if len(opened) == 1 else 2)
                        + i18n.t("engine.dropped.lost_use_open", count=lost_n)}
    if len(models) > MAX_OPEN:
        rest = models[MAX_OPEN:]
        note = {"title": i18n.t("engine.dropped.more_title", count=len(rest)),
                "body": i18n.t("engine.dropped.more_body", limit=MAX_OPEN, names=_names(rest))}
    elif not models and not links:
        if lost:
            note = {"title": i18n.t("engine.dropped.not_opened", names=_names(lost)),
                    "body": i18n.t("engine.dropped.lost_only", count=1 if len(lost) == 1 else 2)}
        elif folders:
            note = {"title": (i18n.t("engine.dropped.a_folder", name=_names(folders)) if len(folders) == 1
                              else i18n.t("engine.dropped.folders")),
                    "body": i18n.t("engine.dropped.folder_body")}
        elif other or paths:
            dropped = other or [p for p in paths if isinstance(p, str)]
            note = {"title": i18n.t("engine.dropped.no_model"),
                    "body": i18n.t("engine.dropped.no_model_body", names=_names(dropped), kinds=KINDS)}
    return {"open": opened, "link": "" if models else (links[0] if links else ""), "note": note}
