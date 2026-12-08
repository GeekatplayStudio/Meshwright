"""
The slicers on this PC, and handing a model to one of them.

Meshwright is the step before the slicer, so the last thing most people do is open
what they made in Bambu Studio, Orca Slicer, PrusaSlicer or CHITUBOX. Saving a file,
finding it again and dragging it in is three steps where one will do: "Open in"
saves a copy and starts the slicer with it.

Finding them: every Windows installer registers its program for Add or remove
programs, with the program's name and usually its icon, which is the program
itself. That is read first, because it finds a slicer wherever it was installed.
The usual Program Files folders are looked in as well, for a portable copy or an
installer that registered nothing useful.

Nothing here changes a slicer's settings or its files. It starts the program with
one file to open, the way a double-click in Explorer would.

Two switches, for tests and for driving the window without touching real programs:
* MESHWRIGHT_SLICER_DIRS (folders separated by ;) — look only in these folders, and
  not in the registry;
* MESHWRIGHT_SLICER_DRY_RUN=1 — say what would have been started, start nothing.
"""
import glob
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass


class SlicerError(Exception):
    """A slicer could not be found or started; the message says what to do."""


@dataclass(frozen=True)
class Slicer:
    id: str
    name: str
    kind: str                      # "fdm" or "resin"
    pattern: str                   # how its Add or remove programs entry is named
    exes: tuple                    # its program file, as each version has called it
    folders: tuple                 # where it installs itself, under Program Files

    @property
    def format(self) -> str:
        # A filament slicer opens a 3MF, colours included. Resin slicers all read STL
        # and some read nothing else reliably; a resin print has no colours to carry.
        return "3mf" if self.kind == "fdm" else "stl"


KNOWN = (
    Slicer("bambu", "Bambu Studio", "fdm", r"bambu\s*studio", ("bambu-studio.exe",), ("Bambu Studio",)),
    Slicer("orca", "OrcaSlicer", "fdm", r"orca\s*slicer", ("orca-slicer.exe", "OrcaSlicer.exe"), ("OrcaSlicer",)),
    Slicer("snapmaker", "Snapmaker Orca", "fdm", r"snapmaker[\s_-]*orca",
           ("snapmaker-orca.exe", "Snapmaker_Orca.exe", "Snapmaker Orca.exe"), ("Snapmaker Orca", "Snapmaker_Orca")),
    Slicer("prusa", "PrusaSlicer", "fdm", r"prusa\s*slicer", ("prusa-slicer.exe",),
           (os.path.join("Prusa3D", "PrusaSlicer"), "PrusaSlicer")),
    Slicer("creality", "Creality Print", "fdm", r"creality\s*print", ("CrealityPrint.exe", "Creality Print.exe"),
           (os.path.join("Creality", "Creality Print*"), "Creality Print*")),
    Slicer("elegoo", "ElegooSlicer", "fdm", r"elegoo\s*slicer", ("elegoo-slicer.exe", "ElegooSlicer.exe"),
           ("ElegooSlicer", "Elegoo Slicer")),
    Slicer("anycubic", "Anycubic Slicer Next", "fdm", r"anycubic\s*slicer",
           ("AnycubicSlicerNext.exe", "anycubic-slicer-next.exe"), ("AnycubicSlicerNext", "Anycubic Slicer Next")),
    Slicer("qidi", "QIDI Studio", "fdm", r"qidi\s*studio", ("qidi-studio.exe", "QIDIStudio.exe"),
           ("QIDIStudio", "QIDI Studio")),
    Slicer("flashforge", "Orca-Flashforge", "fdm", r"orca[\s-]*flashforge",
           ("orca-flashforge.exe", "Orca-Flashforge.exe"), ("Orca-Flashforge",)),
    Slicer("cura", "UltiMaker Cura", "fdm", r"^(ulti\s*maker\s*)?cura\b", ("UltiMaker-Cura.exe", "Cura.exe"),
           ("UltiMaker Cura*", "Ultimaker Cura*")),
    Slicer("chitubox", "CHITUBOX", "resin", r"chitubox", ("CHITUBOX.exe", "CHITUBOX_Basic.exe"),
           ("CHITUBOX", os.path.join("CBD", "CHITUBOX*"))),
    Slicer("lychee", "Lychee Slicer", "resin", r"lychee", ("Lychee Slicer.exe", "LycheeSlicer.exe", "Lychee.exe"),
           ("Lychee Slicer*", os.path.join("Mango3D", "Lychee*"))),
    Slicer("photon", "Photon Workshop", "resin", r"photon\s*workshop", ("PhotonWorkshop.exe", "Photon Workshop.exe"),
           (os.path.join("ANYCUBIC", "Photon Workshop*"), "Photon Workshop*")),
)

# An uninstaller's icon is not the program. Neither is a setup or update helper.
_NOT_THE_PROGRAM = re.compile(r"(unins|uninstall|setup|update|crash|helper)", re.I)
UNINSTALL_KEYS = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
# Copies handed to a slicer are kept this long, then cleared away.
KEEP_DAYS = 14


def _registry() -> list[tuple]:
    """(name, install folder, icon) of every program registered for Add or remove programs."""
    if sys.platform != "win32":
        return []
    import winreg
    found = []
    places = ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
              (winreg.HKEY_CURRENT_USER, 0))
    for hive, view in places:
        try:
            root = winreg.OpenKey(hive, UNINSTALL_KEYS, 0, winreg.KEY_READ | view)
        except OSError:
            continue
        with root:
            index = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                try:
                    with winreg.OpenKey(root, sub) as key:
                        def value(name):
                            try:
                                return str(winreg.QueryValueEx(key, name)[0] or "")
                            except OSError:
                                return ""
                        name = value("DisplayName")
                        if name:
                            found.append((name, value("InstallLocation"), value("DisplayIcon")))
                except OSError:
                    continue
    return found


def _clean(path: str) -> str:
    """A registry path as a plain path: no quotes, no ",0" icon index."""
    path = (path or "").strip().strip('"')
    path = re.sub(r",\s*-?\d+$", "", path).strip().strip('"')
    return os.path.normpath(path) if path else ""


def _program_in(folder: str, slicer: Slicer) -> str:
    for exe in slicer.exes:
        candidate = os.path.join(folder, exe)
        if os.path.isfile(candidate):
            return candidate
    return ""


def _from_entry(slicer: Slicer, location: str, icon: str) -> str:
    icon = _clean(icon)
    if icon.lower().endswith(".exe") and os.path.isfile(icon):
        if os.path.basename(icon).lower() in {e.lower() for e in slicer.exes}:
            return icon
        if not _NOT_THE_PROGRAM.search(os.path.basename(icon)):
            return icon
    for folder in (_clean(location), os.path.dirname(icon) if icon else ""):
        if folder and os.path.isdir(folder):
            found = _program_in(folder, slicer)
            if found:
                return found
    return ""


def _program_folders() -> list[str]:
    folders = []
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        value = os.environ.get(name)
        if value and value not in folders:
            folders.append(value)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        folders.append(os.path.join(local, "Programs"))
    return folders


def find(search=None, registry=None) -> list[dict]:
    """
    Every slicer found, filament first: [{id, name, kind, format, exe}].

    `search` (folders) and `registry` (entries as _registry gives them) replace
    what is looked through, for tests. Two copies of one slicer, such as CHITUBOX
    and CHITUBOX Basic, are both listed.
    """
    override = os.environ.get("MESHWRIGHT_SLICER_DIRS")
    if search is None and override is not None:
        search = [p for p in override.split(os.pathsep) if p]
        registry = [] if registry is None else registry
    if registry is None:
        try:
            registry = _registry()
        except Exception:                  # noqa: BLE001 - a registry that cannot be read finds nothing
            registry = []
    folders = _program_folders() if search is None else list(search)

    found, seen = [], set()

    def add(slicer, exe, label):
        exe = os.path.normpath(os.path.abspath(exe))
        key = os.path.normcase(exe)
        if key in seen:
            return
        seen.add(key)
        same = sum(1 for f in found if f["slicer"] == slicer.id)
        found.append({"id": slicer.id if not same else f"{slicer.id}-{same + 1}", "slicer": slicer.id,
                      "name": (label or slicer.name).replace("_", " "), "kind": slicer.kind, "format": slicer.format,
                      "exe": exe})

    for slicer in KNOWN:
        pattern = re.compile(slicer.pattern, re.I)
        for name, location, icon in registry:
            if pattern.search(name):
                exe = _from_entry(slicer, location, icon)
                if exe:
                    add(slicer, exe, name.strip())
        for base in folders:
            for pattern_folder in slicer.folders:
                for folder in sorted(glob.glob(os.path.join(base, pattern_folder))):
                    exe = _program_in(folder, slicer)
                    if exe:
                        add(slicer, exe, "")
    found.sort(key=lambda f: (f["kind"] != "fdm", [s.id for s in KNOWN].index(f["slicer"]), f["id"]))
    return found


def get(slicer_id: str, **where) -> dict | None:
    return next((f for f in find(**where) if f["id"] == slicer_id), None)


def handoff_folder() -> str:
    """Where the copies handed to a slicer are written, cleared of old ones."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "Meshwright", "For slicer")
    os.makedirs(folder, exist_ok=True)
    cutoff = time.time() - KEEP_DAYS * 86400
    for path in glob.glob(os.path.join(folder, "*")):
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            pass                           # open in a slicer, most likely: next time
    return folder


def _child_environment() -> dict:
    """Our environment without what belongs to Meshwright's own Python."""
    env = dict(os.environ)
    for key in list(env):
        upper = key.upper()
        if upper.startswith(("PYTHON", "_MEI", "_PYI", "TCL_", "TK_", "QT_")) or upper == "VIRTUAL_ENV":
            env.pop(key, None)
    return env


def launch(slicer: dict, path: str) -> dict:
    """Start `slicer` with the file at `path`. Returns {started, command}."""
    exe = slicer.get("exe", "")
    if not os.path.isfile(exe):
        raise SlicerError(f"{slicer.get('name', 'The slicer')} is no longer at {exe}. It may have been "
                          "uninstalled or moved: install it again, or export the file and open it yourself.")
    if not os.path.isfile(path):
        raise SlicerError("The file for the slicer was not written. Export it with Export file instead.")
    command = [exe, path]
    if os.environ.get("MESHWRIGHT_SLICER_DRY_RUN") == "1":
        return {"started": False, "dry_run": True, "command": command}
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(command, cwd=os.path.dirname(exe), env=_child_environment(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True, creationflags=flags)
    except OSError as why:
        raise SlicerError(f"{slicer.get('name', 'The slicer')} could not be started ({why.strerror or why}). "
                          f"The file is saved at {path}: open it from the slicer's own File menu.") from why
    return {"started": True, "command": command}
