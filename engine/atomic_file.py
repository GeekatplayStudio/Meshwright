"""
Write a file beside its final name, and move it into place only when it is whole.

A save that fails half-way — the disk fills, the USB stick is pulled, the format
writer raises on the last object — used to leave a broken file under the name the
person chose, in place of the good export that was there before. Written to a
`.part` file first and swapped in with one rename, the earlier file is either
replaced by a complete one or left exactly as it was.

Only for exports that are one file. A multi-file glTF writes its buffers by name
beside it, so it is written in place as before.
"""
import contextlib
import os
import time


def part_path(path: str) -> str:
    """Where the file is written while it is being written."""
    return f"{path}.{os.getpid()}.part"


def move_into_place(part: str, path: str, attempts: int = 5) -> None:
    """
    os.replace, a few times over: on Windows a virus scanner or a file-browser
    preview can hold the old file open for a moment, which is a PermissionError
    that goes away on its own. A file that stays locked (or is read-only) still
    raises after the last attempt.
    """
    for attempt in range(attempts):
        try:
            os.replace(part, path)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


@contextlib.contextmanager
def replacing(path: str):
    """
    Yields the path to write to. When the block finishes, that file becomes `path`;
    when it raises (anything at all), the part file is removed and `path` is left
    as it was.
    """
    part = part_path(path)
    try:
        yield part
        move_into_place(part, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(part)
        raise
