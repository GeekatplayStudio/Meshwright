"""
The handful of things Meshwright remembers between runs.

Not preferences in the usual sense — those live with the controls that set them.
This is for the answers that are about *this machine*: where Blender was installed,
which printer sits on the bench. Getting them wrong costs the person a hunt through
folders, so once told, Meshwright should not ask again.

Kept beside the crash-recovery snapshots in %LOCALAPPDATA%\\Meshwright, as one small
JSON file. Failing to read or write it is never fatal: a locked-down profile or a
full disk should cost someone a remembered setting, not the ability to open a model.
"""
import json
import os
import threading
import time

_lock = threading.Lock()


def settings_file() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "Meshwright")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "settings.json")


def _load():
    """The file's contents, {} when there is none yet, None when it cannot be read just now."""
    for attempt in range(10):
        try:
            with open(settings_file(), "r", encoding="utf-8") as handle:
                found = json.load(handle)
            return found if isinstance(found, dict) else {}
        except FileNotFoundError:
            return {}
        except ValueError:
            return {}           # damaged beyond reading: start again rather than fail for ever
        except OSError:
            # Windows refuses a read in the instant another process swaps the file in.
            time.sleep(0.01 * (attempt + 1))
    return None


def read() -> dict:
    return _load() or {}


def get(key: str, default=None):
    return read().get(key, default)


def put(key: str, value) -> dict:
    """Store one setting. Returns everything, as it now stands."""
    with _lock:
        current = _load()
        if current is None:
            # Unreadable for now (not missing): saving would replace everything
            # remembered with this one setting. Lose this one instead.
            return {key: value} if value is not None else {}
        if value is None:
            current.pop(key, None)
        else:
            current[key] = value
        # Written beside the file and swapped in whole: a reader (this window, or the MCP
        # server, which is another process) never finds it empty or half written, and
        # would otherwise write that emptiness back over everything remembered.
        path = settings_file()
        temp = f"{path}.{os.getpid()}.part"
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(current, handle, indent=1)
            for attempt in range(10):
                try:
                    os.replace(temp, path)
                    break
                except PermissionError:      # the other process is reading it this instant
                    time.sleep(0.01 * (attempt + 1))
        except (OSError, TypeError, ValueError):
            pass                # remembering is a convenience, never a requirement
        finally:
            try:
                os.remove(temp)
            except OSError:
                pass
        return current
