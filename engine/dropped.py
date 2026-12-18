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

from engine.fetch import SIDE_EXTENSIONS
from engine.validation import LOAD_EXTENSIONS

# The most models one drop opens; past this the rest are named, not opened.
MAX_OPEN = 20

KINDS = ", ".join(e.upper().lstrip(".") for e in sorted(LOAD_EXTENSIONS))


def _names(paths, most=4):
    names = [os.path.basename(p.rstrip("\\/")) or p for p in paths]
    shown = ", ".join(names[:most])
    return shown + (f" and {len(names) - most} more" if len(names) > most else "")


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
    if models and lost_models:
        one = len(lost_models) == 1
        note = {"title": f"Could not open {_names(lost_models)}",
                "body": f"Windows did not say where {'it is' if one else 'they are'} saved, so only the other "
                        f"{'model opens' if len(opened) == 1 else 'models open'}. Use Open model for "
                        f"{'it' if one else 'them'}."}
    if len(models) > MAX_OPEN:
        rest = models[MAX_OPEN:]
        note = {"title": f"{len(rest)} more {'model was' if len(rest) == 1 else 'models were'} not opened",
                "body": f"One drop opens up to {MAX_OPEN} models. Not opened: {_names(rest)}. "
                        "Drop them again once these have opened."}
    elif not models and not links:
        if lost:
            one = len(lost) == 1
            note = {"title": f"Could not open {_names(lost)}",
                    "body": f"Windows did not say where {'this file is' if one else 'these files are'} saved. That "
                            "happens when dragging from inside a ZIP, from a web page or from some apps. Save "
                            f"{'it' if one else 'them'} to a folder first and drop {'it' if one else 'them'} from "
                            "there, or use Open model."}
        elif folders:
            note = {"title": f"{_names(folders)} is a folder" if len(folders) == 1 else "Folders cannot be dropped",
                    "body": "Drop the model file from inside it, or use Open model to look through the folder."}
        elif other or paths:
            dropped = other or [p for p in paths if isinstance(p, str)]
            note = {"title": "Nothing here is a model",
                    "body": f"Dropped: {_names(dropped)}. Meshwright opens {KINDS} files, or a ZIP holding one."}
    return {"open": opened, "link": "" if models else (links[0] if links else ""), "note": note}
