"""
Puts a new Meshwright in place of the old one, for a copy installed from the ZIP.

A program cannot safely replace its own files while it is running them, so Meshwright
copies this file into a temporary folder, starts it, and closes. From there it:

  1. waits for Meshwright to close;
  2. works out which files the new version brings (the plan) - never anything under
     .venv or .python, never the installer's own records, never a file the person made;
  3. backs up every file it is about to overwrite, before changing any;
  4. copies the new files in;
  5. runs `install.ps1 -Update`, so packages the new version needs get installed;
  6. if any of that fails, puts every file back from the backup;
  7. starts Meshwright again, and leaves a log and a short result Meshwright reads on start.

Standard library only, and nothing imported from Meshwright itself: it runs from a copy
outside the folder it changes, with `python -I`, while that folder is being rewritten.

    python -I update_helper.py <plan.json>
"""
import json
import os
import shutil
import subprocess
import sys
import time

# Top-level folders that belong to this computer's installation, not to the release.
# A release archive never carries them, but if one ever did, copying it over would
# break the environment the person has spent ten minutes building.
PROTECTED_TOP = {".venv", "venv", ".python", ".python.partial", ".git", "node_modules", "dist", "build"}
# Top-level files the installer and the updater write for the person to read.
PROTECTED_FILES = {"install-selftest.json", "install-log.txt", "update-log.txt", ".meshwright-write-test"}

WAIT_FOR_EXIT_S = 120
PACKAGE_STEP_TIMEOUT_S = 3600


class UpdateFailed(Exception):
    """A step failed; the message is meant for the person, not for a developer."""


# ---------------------------------------------------------------- the plan
def is_protected(rel: str) -> bool:
    """True for a path (relative to the Meshwright folder) the updater must never write."""
    parts = [p for p in rel.replace("\\", "/").split("/") if p]
    low = [p.lower() for p in parts]
    if not low:
        return True
    if low[0] in PROTECTED_TOP:
        return True
    if len(low) == 1 and low[0] in PROTECTED_FILES:
        return True
    return "__pycache__" in low or low[-1].endswith((".pyc", ".pyo"))


def _is_safe_rel(rel: str) -> bool:
    """Relative, inside the folder, and without a drive letter or a step upwards."""
    if not rel or os.path.isabs(rel) or ":" in rel:
        return False
    parts = rel.replace("\\", "/").split("/")
    return all(p not in ("", ".", "..") for p in parts)


def build_plan(new_dir: str, root: str) -> list:
    """
    Every file of the new version that will be written into `root`, as relative paths.

    Only what the release brings is touched: a file the person added to the folder is
    not in the release, so it is not in the plan. Nothing is deleted either; a file the
    old version had and the new one dropped is left where it is, because from here there
    is no way to tell it apart from one the person made.
    """
    plan = []
    for folder, dirs, files in os.walk(new_dir):
        dirs.sort()
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(folder, name), new_dir).replace("\\", "/")
            if not _is_safe_rel(rel):
                raise UpdateFailed(f"The new version contains a file with an unusable name: {rel}")
            if is_protected(rel):
                continue
            target = os.path.join(root, *rel.split("/"))
            if os.path.isdir(target):
                raise UpdateFailed(f"The new version has a file where this copy has a folder: {rel}. "
                                   "Nothing was changed.")
            # A parent that exists as a file would make the copy fail half-way through.
            parent = os.path.dirname(target)
            while len(parent) > len(root):
                if os.path.isfile(parent):
                    raise UpdateFailed(f"The new version needs a folder where this copy has a file: "
                                       f"{os.path.relpath(parent, root)}. Nothing was changed.")
                parent = os.path.dirname(parent)
            plan.append(rel)
    if not plan:
        raise UpdateFailed("The downloaded update is empty. Nothing was changed.")
    return plan


# ---------------------------------------------------------------- applying it
def _replace_file(src: str, target: str, attempts: int = 5):
    """Copy beside the target, then swap it in, so a target is never left half-written.

    An antivirus scanner or a search indexer can hold a file for a moment just after
    it changes; a few short retries ride that out.
    """
    tmp = target + ".mw-new"
    for attempt in range(attempts):
        try:
            shutil.copyfile(src, tmp)
            os.replace(tmp, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(1.0)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass


class Transaction:
    """Copies the plan in, remembering enough to undo every step of it."""

    def __init__(self, root: str, backup_dir: str, log=print):
        self.root = root
        self.backup_dir = backup_dir
        self.log = log
        self.replaced = []      # existing files, now in the backup
        self.added = []         # files that did not exist before
        self.made_dirs = []     # folders created for the added files

    def _target(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def back_up(self, plan):
        """Copy every file about to be overwritten. Nothing in the folder changes until this is done."""
        os.makedirs(self.backup_dir, exist_ok=True)
        for rel in plan:
            target = self._target(rel)
            if os.path.isfile(target):
                keep = os.path.join(self.backup_dir, *rel.split("/"))
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                shutil.copy2(target, keep)
                self.replaced.append(rel)
        self.log(f"Backed up {len(self.replaced)} file(s) to {self.backup_dir}")

    def copy_in(self, new_dir, plan):
        existing = set(self.replaced)
        for rel in plan:
            target = self._target(rel)
            parent = os.path.dirname(target)
            missing = []
            while not os.path.isdir(parent):
                missing.append(parent)
                parent = os.path.dirname(parent)
            for folder in reversed(missing):
                os.mkdir(folder)
                self.made_dirs.append(folder)
            if rel not in existing:
                self.added.append(rel)      # recorded first, so a half-written one is removed too
            _replace_file(os.path.join(new_dir, *rel.split("/")), target)
        self.log(f"Copied {len(plan)} file(s): {len(self.replaced)} replaced, {len(self.added)} new")

    def roll_back(self):
        """Put every replaced file back and remove every added one. Keeps going past errors."""
        problems = []
        for rel in self.replaced:
            try:
                _replace_file(os.path.join(self.backup_dir, *rel.split("/")), self._target(rel))
            except OSError as exc:
                problems.append(f"{rel}: {exc}")
        for rel in self.added:
            try:
                os.remove(self._target(rel))
            except FileNotFoundError:
                pass
            except OSError as exc:
                problems.append(f"{rel}: {exc}")
        for folder in reversed(self.made_dirs):
            try:
                os.rmdir(folder)
            except OSError:
                pass        # not empty: something else lives there now, so it stays
        if problems:
            self.log("Some files could not be put back:")
            for line in problems:
                self.log(f"  {line}")
        else:
            self.log(f"Rolled back: {len(self.replaced)} file(s) restored, {len(self.added)} removed")
        return problems


# ---------------------------------------------------------------- outside steps
def wait_for_exit(pid: int, timeout_s: float = WAIT_FOR_EXIT_S) -> bool:
    """True once process `pid` has ended (or was never there)."""
    if not pid:
        return True
    if os.name == "nt":
        import ctypes
        SYNCHRONIZE, WAIT_OBJECT_0 = 0x00100000, 0
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not handle:
            return True                     # already gone
        try:
            return kernel.WaitForSingleObject(handle, int(timeout_s * 1000)) == WAIT_OBJECT_0
        finally:
            kernel.CloseHandle(handle)
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.5)
    return False


def powershell_exe() -> str:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def run_package_step(root: str, log=print) -> None:
    """install.ps1 -Update: installs whatever packages the new version needs. Raises UpdateFailed."""
    script = os.path.join(root, "install.ps1")
    if not os.path.isfile(script):
        raise UpdateFailed("The new version has no install.ps1, so its packages could not be installed.")
    log("Installing the packages the new version needs (install.ps1 -Update) ...")
    try:
        done = subprocess.run([powershell_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
                               "-Update"], cwd=root, timeout=PACKAGE_STEP_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UpdateFailed(f"The package step could not run: {exc}") from exc
    if done.returncode != 0:
        raise UpdateFailed("Installing the new version's packages stopped "
                           f"(install.ps1 ended with code {done.returncode}). Its own log, with the reason, "
                           f"is {os.path.join(root, 'install-log.txt')}. If Claude Desktop or another AI app "
                           "uses Meshwright, quit it and try again.")


def relaunch(root: str, log=print) -> None:
    """Start Meshwright the way its shortcut does: start.bat, in a console window of its own."""
    start = os.path.join(root, "start.bat")
    if not os.path.isfile(start):
        log(f"Not restarting: {start} is missing")
        return
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    comspec = os.environ.get("ComSpec", "cmd.exe")
    subprocess.Popen([comspec, "/c", start], cwd=root, creationflags=flags, close_fds=True)
    log("Started Meshwright again")


# ---------------------------------------------------------------- the whole run
def _write_result(path: str, outcome: dict):
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(outcome, fh, indent=1)
    except OSError:
        pass


def run(plan: dict, package_step=None, restart=None, wait=None, say=None) -> dict:
    """
    Do the update described by `plan` and return the outcome (also written to plan["result"]).

    `package_step`, `restart` and `wait` are the three steps that reach outside the folder;
    tests replace them so nothing real is installed or started.
    """
    root = os.path.abspath(plan["root"])
    new_dir = os.path.abspath(plan["new_dir"])
    log_path = plan.get("log")
    package_step = package_step or run_package_step
    restart = restart or relaunch
    wait = wait or wait_for_exit

    def log(text):
        line = f"[{time.strftime('%H:%M:%S')}] {text}"
        if say:
            say(text)
        if log_path:
            try:
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass

    version, old = plan.get("version", "?"), plan.get("from_version", "?")
    log(f"Meshwright update: {old} -> {version}, in {root}")
    outcome = {"ok": False, "kind": "zip", "version": version, "from_version": old, "log": log_path,
               "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
    tx = None
    closed = False
    packages_touched = False
    try:
        if not wait(plan.get("pid") or 0):
            raise UpdateFailed("Meshwright did not close within two minutes, so nothing was changed. "
                               "Close it and try the update again.")
        closed = True
        log("Meshwright has closed")
        files = build_plan(new_dir, root)
        log(f"{len(files)} file(s) to write")
        tx = Transaction(root, os.path.abspath(plan["backup_dir"]), log)
        tx.back_up(files)
        tx.copy_in(new_dir, files)
        if plan.get("package", True):
            packages_touched = True
            package_step(root, log)
        outcome.update(ok=True, message=f"Meshwright was updated to {version}.")
        log("Update finished")
        shutil.rmtree(plan["backup_dir"], ignore_errors=True)
        shutil.rmtree(new_dir, ignore_errors=True)
    except Exception as exc:                # noqa: BLE001 - whatever happened, the folder goes back as it was
        reason = str(exc) if isinstance(exc, UpdateFailed) else f"{type(exc).__name__}: {exc}"
        log(f"FAILED: {reason}")
        problems = tx.roll_back() if tx is not None else []
        back = (f"Meshwright was put back to {old}." if not problems else
                f"Some files could not be put back; the backup is in {plan['backup_dir']}.")
        # The files are back, but install.ps1 -Update may already have changed .venv (which
        # is never part of the backup). The old version's own install.ps1 -Update, run now
        # that its files are back, puts the packages it needs right again.
        if packages_touched and not problems:
            log(f"Checking the packages again for {old}")
            try:
                package_step(root, log)
            except Exception as again:      # noqa: BLE001 - say so plainly; the files are back
                log(f"The package check for {old} failed too: {again}")
                back = (f"Meshwright's files were put back to {old}, but its Python packages may not match "
                        f"them any more. If Meshwright does not start, run install.bat in {root}.")
        outcome.update(ok=False, message=f"The update to {version} did not finish. {reason} {back}",
                       rolled_back=not problems)
    _write_result(plan.get("result"), outcome)
    # Still running means still open on screen: a second copy would only confuse.
    if plan.get("relaunch", True) and closed:
        try:
            restart(root, log)
        except Exception as exc:            # noqa: BLE001 - the result is written; say why and stop
            log(f"Could not start Meshwright again: {exc}")
    return outcome


def main(argv) -> int:
    if len(argv) < 2:
        print("usage: update_helper.py <plan.json>")
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        plan = json.load(fh)
    print("=" * 60)
    print(f"  Updating Meshwright to {plan.get('version', '')}")
    print("  Please leave this window open. Meshwright starts again by itself.")
    print("=" * 60)
    outcome = run(plan, say=lambda text: print(f"  {text}", flush=True))
    print()
    if outcome["ok"]:
        print(f"  {outcome['message']}")
        time.sleep(3)
        return 0
    print(f"  {outcome['message']}")
    print(f"  The full log is {plan.get('log')}")
    try:
        input("  Press Enter to close this window.")
    except (EOFError, OSError):
        pass
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
