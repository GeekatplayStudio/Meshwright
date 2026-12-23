"""
Where the window was when it closed, so it opens there next time.

The window keeps its place, its size and whether it was maximized. They are kept in
settings.json under the window's key, in the screen units Windows hands the window
(pywebview makes the process DPI aware, so what is read back is what was saved).

A remembered place can stop making sense: a second monitor unplugged, a laptop on
its own screen, a lower resolution. `placement` checks the place against the screens
there are now. A window that would come back partly off every screen is moved onto
the screen it overlapped most, shrunk to fit if it must be. One that spans two
screens that are still there stays as it was.
"""
from __future__ import annotations

from engine import settings

KEY = "window"


def _rect(saved) -> tuple[int, int, int, int] | None:
    try:
        x, y, w, h = (int(saved[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def _inside(px: int, py: int, screens) -> bool:
    return any(sx <= px < sx + sw and sy <= py < sy + sh for sx, sy, sw, sh in screens)


def _overlap(a, b) -> int:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    w = min(ax + aw, bx + bw) - max(ax, bx)
    h = min(ay + ah, by + bh) - max(ay, by)
    return w * h if w > 0 and h > 0 else 0


def placement(saved, screens, min_size=(0, 0)) -> dict | None:
    """
    The place to open at: {x, y, w, h, maximized}, or None for the usual centred
    window (nothing saved, or nothing usable). `screens` are the work areas there
    are now, (x, y, w, h), the main screen first.
    """
    if not isinstance(saved, dict):
        return None
    rect = _rect(saved)
    screens = [tuple(int(v) for v in s) for s in screens or () if s and s[2] > 0 and s[3] > 0]
    if rect is None or not screens:
        return None
    x, y, w, h = rect
    w, h = max(w, int(min_size[0])), max(h, int(min_size[1]))
    corners = ((x, y), (x + w - 1, y), (x, y + h - 1), (x + w - 1, y + h - 1))
    if not all(_inside(px, py, screens) for px, py in corners):
        # Onto the screen it overlapped most, or the main one if it is on none now.
        best = max(screens, key=lambda s: _overlap((x, y, w, h), s))
        if _overlap((x, y, w, h), best) == 0:
            best = screens[0]
            x, y = best[0] + (best[2] - min(w, best[2])) // 2, best[1] + (best[3] - min(h, best[3])) // 2
        sx, sy, sw, sh = best
        w, h = min(w, sw), min(h, sh)
        x = min(max(x, sx), sx + sw - w)
        y = min(max(y, sy), sy + sh - h)
    return {"x": x, "y": y, "w": w, "h": h, "maximized": bool(saved.get("maximized"))}


def saved(key: str = KEY):
    return settings.get(key)


def remember(rect, maximized: bool, key: str = KEY) -> None:
    """Keep the window's normal (not maximized) place and whether it was maximized."""
    found = _rect(dict(zip(("x", "y", "w", "h"), rect))) if rect else None
    if found is None:
        return
    x, y, w, h = found
    settings.put(key, {"x": x, "y": y, "w": w, "h": h, "maximized": bool(maximized)})
