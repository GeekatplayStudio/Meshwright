"""
Finding out whether a newer Meshwright exists, and putting it in place.

Most people who use Meshwright found it through a video and installed it once. Nobody
will think to go back to GitHub for a fix, so Meshwright looks for them: at most once a
day, a few seconds after it starts, it asks GitHub for the latest release. That one
request carries nothing about the person - no identifier, no cookie - only the version
in the User-Agent, which GitHub asks every client for.

How the update itself is done depends on how this copy was installed:

  installer  Meshwright-Setup.exe put it in Program Files or %LOCALAPPDATA%\\Programs.
             The new Setup.exe is downloaded, checked, and run with a progress window
             but no questions, by a small script that waits for Meshwright to close.
  zip        The ZIP and install.bat. The new source archive is downloaded, checked and
             unpacked; a helper (engine/update_helper.py) copies it in once Meshwright
             has closed, installs any new packages, and puts the old files back if any
             of that fails.
  git        A developer's checkout. Changing it would fight with git, so Meshwright only
             says which version is out and leaves `git pull` to them.

A download is used only if its SHA-256 matches the one GitHub publishes for the asset.
Without a published fingerprint there is no way to tell a complete, genuine file from a
truncated or altered one, so the update is refused rather than run on trust.

Nothing in here raises into the interface: every failure becomes a sentence saying what
happened and what the person can do about it.

Two environment variables exist for testing the interface without updating anything:

  MESHWRIGHT_UPDATE_FEED     a path to a JSON file shaped like GitHub's
                             releases/latest answer, read instead of asking GitHub.
                             Its download URLs may then be local file paths.
  MESHWRIGHT_UPDATE_DRY_RUN  when set, an update downloads and verifies, then stops
                             before closing Meshwright or starting anything.
                             MESHWRIGHT_UPDATE_KIND (installer/zip) is honoured only
                             together with it, to see each kind's wording.
"""
import contextlib
import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

from engine import settings, update_helper
from engine.runtime import FROZEN, resource_path
from engine.version import __version__

REPO = "GeekatplayStudio/Meshwright"
FEED_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
PAGE_PREFIX = f"https://github.com/{REPO}/releases/"

FEED_ENV = "MESHWRIGHT_UPDATE_FEED"
DRY_RUN_ENV = "MESHWRIGHT_UPDATE_DRY_RUN"
KIND_ENV = "MESHWRIGHT_UPDATE_KIND"

CHECK_INTERVAL_S = 24 * 3600
CHECK_TIMEOUT_S = 8
DOWNLOAD_TIMEOUT_S = 30
MAX_DOWNLOAD_BYTES = 2 * 1024 ** 3
CHUNK = 256 * 1024

# What is kept in settings.json.
K_AUTO = "update_auto_check"
K_LAST = "update_last_check"
K_SKIP = "update_skip_version"


class UpdateError(Exception):
    """A failure worded for the person reading it."""


# ================================================================ versions
_VERSION = re.compile(r"^\s*[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?\s*$")


def parse_version(text):
    """
    "v2.1.0" -> (2, 1, 0, ()); "2.2.0-rc.1" -> (2, 2, 0, ("rc", 1)); nonsense -> None.

    Missing minor and patch numbers count as 0, so a tag written "v3" still compares.
    """
    found = _VERSION.match(str(text or ""))
    if not found:
        return None
    major, minor, patch, pre = found.groups()
    tags = ()
    if pre:
        tags = tuple(int(p) if p.isdigit() else p for p in pre.split("."))
    return int(major), int(minor or 0), int(patch or 0), tags


def _sort_key(parsed):
    """Semantic-versioning order: a pre-release sorts before its release, and within
    pre-release labels numbers sort before words."""
    major, minor, patch, tags = parsed
    if not tags:
        return major, minor, patch, 1, ()
    return major, minor, patch, 0, tuple((0, t, "") if isinstance(t, int) else (1, 0, t) for t in tags)


def compare_versions(a, b):
    """-1, 0 or 1 as `a` is older than, the same as, or newer than `b`; None if either is unreadable."""
    pa, pb = parse_version(a), parse_version(b)
    if pa is None or pb is None:
        return None
    ka, kb = _sort_key(pa), _sort_key(pb)
    return (ka > kb) - (ka < kb)


def is_prerelease(text) -> bool:
    parsed = parse_version(text)
    return bool(parsed and parsed[3])


def clean_version(text) -> str:
    return str(text or "").strip().lstrip("vV")


# ================================================================ notes
def plain_text(body, limit: int = 6000) -> str:
    """Release notes as plain text. They come from the web and are shown as text, never as HTML."""
    text = str(body or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)          # images: keep the description
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)            # links: keep the words
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.MULTILINE)        # headings
    text = re.sub(r"^(\s*)[-*+]\s+", "\\1\u2022 ", text, flags=re.MULTILINE)  # bullets
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > limit:
        text = text[:limit].rstrip() + "\u2026"
    return text


# ================================================================ this copy
def _project_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def install_kind(root=None, frozen=None, exe=None) -> dict:
    """
    How this copy was installed: installer, zip, git, portable or other.

      installer  frozen, with Inno Setup's uninstaller (unins000.exe) beside the exe
      portable   frozen, without one: a build folder run directly, which a Setup.exe
                 would not update (it installs to its own folder)
      git        from source, with a .git folder
      zip        from source, with install.ps1, start.bat and the .venv install.bat makes
      other      from source any other way, e.g. run with a system Python
    """
    if os.environ.get(DRY_RUN_ENV) and os.environ.get(KIND_ENV) in ("installer", "zip"):
        return {"kind": os.environ[KIND_ENV], "root": root or _project_root(), "exe": sys.executable,
                "simulated": True}
    frozen = FROZEN if frozen is None else frozen
    if frozen:
        exe = os.path.abspath(exe or sys.executable)
        folder = os.path.dirname(exe)
        try:
            names = os.listdir(folder)
        except OSError:
            names = []
        has_uninstaller = any(re.fullmatch(r"unins\d{3}\.exe", n, re.IGNORECASE) for n in names)
        return {"kind": "installer" if has_uninstaller else "portable", "root": folder, "exe": exe}
    root = os.path.abspath(root or _project_root())
    if os.path.exists(os.path.join(root, ".git")):
        kind = "git"
    elif all(os.path.isfile(os.path.join(root, *p)) for p in
             (("install.ps1",), ("start.bat",), (".venv", "Scripts", "python.exe"))):
        kind = "zip"
    else:
        kind = "other"
    return {"kind": kind, "root": root, "exe": sys.executable}


# ================================================================ settings
def settings_state() -> dict:
    last = settings.get(K_LAST)
    return {"auto_check": bool(settings.get(K_AUTO, True)),
            "last_check": last if isinstance(last, (int, float)) else None,
            "skipped_version": settings.get(K_SKIP) or None}


def change_settings(auto_check=None, skip_version=None) -> dict:
    """Change what was given; an empty skip_version forgets the skipped version."""
    if auto_check is not None:
        settings.put(K_AUTO, bool(auto_check))
    if skip_version is not None:
        settings.put(K_SKIP, clean_version(skip_version) or None)
    return settings_state()


def should_auto_check(now=None):
    """(True, "") when an automatic check is due; otherwise (False, why)."""
    now = time.time() if now is None else now
    state = settings_state()
    if not state["auto_check"]:
        return False, "off"
    last = state["last_check"]
    # A last check "in the future" means the clock was changed; do not wait on it.
    if last is not None and 0 <= now - last < CHECK_INTERVAL_S:
        return False, "recent"
    return True, ""


def record_check(now=None):
    settings.put(K_LAST, time.time() if now is None else now)


# ================================================================ asking GitHub
def _headers(accept="application/vnd.github+json") -> dict:
    return {"User-Agent": f"Meshwright/{__version__}", "Accept": accept}


def _local_feed():
    path = os.environ.get(FEED_ENV)
    return os.path.abspath(path) if path else None


def explain_network_error(exc, what="check for updates") -> str:
    """One sentence for each way asking GitHub can fail, with what to do about it."""
    page = f"You can also look yourself: {RELEASES_PAGE}"
    if isinstance(exc, urllib.error.HTTPError):
        remaining = exc.headers.get("X-RateLimit-Remaining") if exc.headers else None
        if exc.code in (403, 429) and (remaining == "0" or exc.code == 429):
            when = ""
            with contextlib.suppress(TypeError, ValueError, OverflowError, OSError):
                when = f" after {time.strftime('%H:%M', time.localtime(int(exc.headers.get('X-RateLimit-Reset'))))}"
            return (f"GitHub limits how often one internet connection can ask it (60 times an hour), "
                    f"and that limit is used up for now. Try again{when or ' in an hour'}. {page}")
        if exc.code == 404:
            return f"GitHub has no published Meshwright release to compare with. {page}"
        if exc.code >= 500:
            return f"GitHub is having trouble right now (error {exc.code}). Try again later. {page}"
        return f"GitHub refused the request (error {exc.code}). Try again later. {page}"
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, (ssl.SSLError, ssl.CertificateError)) or isinstance(exc, ssl.SSLError):
        return ("A secure connection to GitHub could not be made. Security software or a company "
                "network that inspects web traffic can cause this; so can a wrong date and time on "
                f"this computer. {page}")
    if isinstance(reason, TimeoutError) or isinstance(exc, TimeoutError):     # socket.timeout is TimeoutError
        return f"GitHub did not answer in time, so Meshwright could not {what}. Try again in a minute. {page}"
    return (f"Meshwright could not reach GitHub to {what}. Check that this computer is online; "
            f"a firewall may also be blocking it. {page}")


def fetch_release(timeout: float = CHECK_TIMEOUT_S) -> dict:
    """GitHub's answer for the latest release, as a dict. Raises UpdateError."""
    local = _local_feed()
    try:
        if local:
            with open(local, encoding="utf-8") as fh:
                data = json.load(fh)
        else:
            request = urllib.request.Request(FEED_URL, headers=_headers())
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read(4 * 1024 * 1024).decode("utf-8"))
    except (urllib.error.URLError, OSError, ssl.SSLError, http.client.HTTPException) as exc:
        if local and not isinstance(exc, urllib.error.URLError):
            raise UpdateError(f"The test feed {local} could not be read: {exc}") from exc
        raise UpdateError(explain_network_error(exc)) from exc
    except (ValueError, UnicodeDecodeError) as exc:
        raise UpdateError("GitHub's answer could not be read, so Meshwright cannot tell whether "
                          f"there is a newer version. Try again later, or look yourself: {RELEASES_PAGE}") from exc
    if not isinstance(data, dict):
        raise UpdateError(f"GitHub's answer was not what Meshwright expects. Look yourself: {RELEASES_PAGE}")
    return data


def parse_digest(value):
    """'sha256:<64 hex>' -> the hex in lower case; anything else -> None."""
    if not isinstance(value, str):
        return None
    found = re.fullmatch(r"\s*sha256:([0-9a-fA-F]{64})\s*", value)
    return found.group(1).lower() if found else None


def _asset(entry) -> dict:
    size = entry.get("size")
    return {"name": str(entry.get("name") or ""), "url": str(entry.get("browser_download_url") or ""),
            "size": int(size) if isinstance(size, int) and size >= 0 else None,
            "sha256": parse_digest(entry.get("digest"))}


def setup_asset_name(version: str) -> str:
    return f"Meshwright-Setup-{version}.exe"


def source_asset_name(version: str) -> str:
    return f"Meshwright-{version}-source.zip"


def parse_release(data: dict, current: str = __version__) -> dict:
    """What the interface needs from GitHub's release JSON. Raises UpdateError for a release it cannot read."""
    if not isinstance(data, dict):
        raise UpdateError(f"GitHub's answer was not what Meshwright expects. Look yourself: {RELEASES_PAGE}")
    latest = clean_version(data.get("tag_name") or data.get("name"))
    if parse_version(latest) is None:
        raise UpdateError(f"The latest release's version ('{data.get('tag_name')}') could not be read. "
                          f"Look yourself: {RELEASES_PAGE}")
    assets = [_asset(a) for a in (data.get("assets") or []) if isinstance(a, dict)]
    by_name = {a["name"].lower(): a for a in assets}
    setup = by_name.get(setup_asset_name(latest).lower())
    if setup is None:
        # Any full-edition Setup.exe, in case the file name drifts from the tag.
        setup = next((a for a in assets
                      if re.fullmatch(r"meshwright-setup-[0-9][^-]*\.exe", a["name"], re.IGNORECASE)), None)
    source = by_name.get(source_asset_name(latest).lower())

    prerelease = bool(data.get("prerelease")) or is_prerelease(latest)
    order = compare_versions(latest, current)
    newer = bool(order and order > 0)
    # Someone on a stable version is never offered a test build; someone already
    # testing one is offered the next.
    if prerelease and not is_prerelease(current):
        newer = False
    html_url = str(data.get("html_url") or "")
    if not html_url.startswith(PAGE_PREFIX):
        html_url = RELEASES_PAGE
    return {"success": True, "checked": True, "current": clean_version(current), "latest": latest,
            "newer": newer, "prerelease": prerelease, "title": str(data.get("name") or f"Meshwright {latest}"),
            "notes": plain_text(data.get("body")), "published_at": data.get("published_at"),
            "html_url": html_url, "setup": setup, "source": source}


def _how(kind: str, info: dict) -> dict:
    """Whether this copy can update itself, and the sentence that says how."""
    version = info["latest"]
    mb = lambda a: f"{a['size'] / 1024 / 1024:.0f} MB" if a and a.get("size") else "a download"
    if kind == "installer":
        return {"can_update": True,
                "how": f"Update now downloads the new installer ({mb(info['setup'])}), checks it, closes "
                       "Meshwright and installs it. Meshwright starts again by itself."}
    if kind == "zip":
        return {"can_update": True,
                "how": f"Update now downloads the new files ({mb(info['source'])}), checks them and closes "
                       "Meshwright. A window then puts them in place and installs anything new they need; "
                       "Meshwright starts again by itself."}
    if kind == "git":
        return {"can_update": False,
                "how": f"This copy is a git checkout: run git pull to get version {version}."}
    return {"can_update": False,
            "how": f"This copy of Meshwright cannot update itself. Download version {version} from "
                   f"the download page: {info['html_url']}"}


def check(force: bool = False, now=None, current: str = __version__, fetch=None, kind=None) -> dict:
    """
    Ask GitHub about the latest release. Never raises.

    Unforced (the automatic check on start) it does nothing when checking is turned off or
    the last check was less than 24 hours ago, and it reports a newer version the person
    chose to skip as skipped. Forced (the About panel's button) it always asks.
    """
    now = time.time() if now is None else now
    try:
        if not force:
            due, why = should_auto_check(now)
            if not due:
                return {"success": True, "checked": False, "reason": why, "current": clean_version(current)}
        record_check(now)
        info = parse_release((fetch or fetch_release)(), current)
    except UpdateError as exc:
        return {"success": False, "checked": True, "error": str(exc), "page": RELEASES_PAGE,
                "current": clean_version(current)}
    except Exception as exc:                          # noqa: BLE001 - a shape nobody foresaw
        return {"success": False, "checked": True, "page": RELEASES_PAGE, "current": clean_version(current),
                "error": f"Meshwright could not tell whether there is a newer version ({type(exc).__name__}). "
                         f"Look yourself: {RELEASES_PAGE}"}
    where = kind or install_kind()
    info["kind"] = where["kind"]
    info.update(_how(where["kind"], info))
    info["skipped"] = bool(info["newer"] and settings_state()["skipped_version"] == info["latest"])
    return info


# ================================================================ downloading
def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_file(path: str, expected) -> tuple:
    """
    (True, "") if the file's SHA-256 is `expected`. Otherwise (False, why) and the file is deleted:
    a download that does not match is not something to keep lying around to be run by hand.
    """
    name = os.path.basename(path)
    text = str(expected or "")
    want = parse_digest(text if ":" in text else f"sha256:{text}")
    if not want:
        _remove(path)
        return False, (f"GitHub did not publish a fingerprint (SHA-256) for {name}, so Meshwright cannot "
                       "check that the download is complete and genuine. It was not used. Download it "
                       f"yourself from {RELEASES_PAGE}")
    try:
        got = sha256_of(path)
    except OSError as exc:
        _remove(path)
        return False, f"The downloaded {name} could not be read back ({exc}). Try the update again."
    if got != want:
        _remove(path)
        return False, (f"The downloaded {name} does not match the fingerprint GitHub published for it, so it "
                       "was deleted and not used. The download was probably damaged on the way; try again. "
                       f"If it keeps happening, download it yourself from {RELEASES_PAGE}")
    return True, ""


def _remove(path):
    with contextlib.suppress(OSError):
        os.remove(path)


def _open_download(url: str):
    """(stream, size or None). Local paths are allowed only when the feed itself is a local test file."""
    if url.startswith(DOWNLOAD_PREFIX):
        request = urllib.request.Request(url, headers=_headers("application/octet-stream"))
        response = urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_S)
        length = response.headers.get("Content-Length")
        return response, int(length) if length and length.isdigit() else None
    feed = _local_feed()
    is_file_url = url.lower().startswith("file:///")
    looks_local = (not re.match(r"^[a-z][a-z0-9+.-]*:", url, re.IGNORECASE)
                   or re.match(r"^[a-z]:[\\/]", url, re.IGNORECASE))       # "C:\..." is a path, not a scheme
    if feed and (is_file_url or looks_local):
        path = url[len("file:///"):] if is_file_url else url
        path = path if os.path.isabs(path) else os.path.join(os.path.dirname(feed), path)
        return open(path, "rb"), os.path.getsize(path)
    raise UpdateError(f"The download address for this update is not Meshwright's own release page, so it was "
                      f"not used. Download the update yourself from {RELEASES_PAGE}")


def download(asset: dict, folder: str, progress=None, cancelled=None) -> str:
    """
    Fetch an asset into `folder`, checking its SHA-256 as it arrives. Returns the file's path.
    Raises UpdateError; nothing is left behind on failure.
    """
    name = os.path.basename(asset.get("name") or "")
    if not name or name != asset.get("name"):
        raise UpdateError(f"The update's file name is not usable. Download it yourself from {RELEASES_PAGE}")
    if not asset.get("sha256"):
        raise UpdateError(f"GitHub did not publish a fingerprint (SHA-256) for {name}, so Meshwright cannot "
                          "check that a download is complete and genuine, and will not use one. Download it "
                          f"yourself from {RELEASES_PAGE}")
    final = os.path.join(folder, name)
    part = final + ".part"
    digest = hashlib.sha256()
    received = 0
    try:
        os.makedirs(folder, exist_ok=True)
        try:
            stream, size = _open_download(asset.get("url") or "")
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError,
                ssl.SSLError) as exc:
            raise UpdateError(explain_network_error(exc, "download the update")) from exc
        total = asset.get("size") or size
        with stream, open(part, "wb") as out:
            while True:
                if cancelled and cancelled():
                    raise UpdateError("The download was cancelled. Nothing was changed.")
                try:
                    block = stream.read(CHUNK)
                except (http.client.HTTPException, ConnectionError, TimeoutError, ssl.SSLError) as exc:
                    raise UpdateError("The connection to GitHub broke off during the download. Check the "
                                      "internet connection and try again.") from exc
                if not block:
                    break
                received += len(block)
                if received > MAX_DOWNLOAD_BYTES or (total and received > total):
                    raise UpdateError(f"{name} turned out larger than GitHub said it is, so it was not used. "
                                      "Try the update again later.")
                digest.update(block)
                out.write(block)
                if progress:
                    progress(received, total)
        if total and received != total:
            raise UpdateError(f"The download of {name} stopped early ({received:,} of {total:,} bytes). "
                              "Check the internet connection and try again.")
        if digest.hexdigest() != asset["sha256"]:
            raise UpdateError(f"The downloaded {name} does not match the fingerprint GitHub published for it, so "
                              "it was deleted and not used. The download was probably damaged on the way; try "
                              f"again. If it keeps happening, download it yourself from {RELEASES_PAGE}")
        os.replace(part, final)
        return final
    except UpdateError:
        _remove(part)
        raise
    except OSError as exc:              # the network ones were turned into UpdateError above
        _remove(part)
        raise UpdateError(f"The update could not be saved in {folder}: {exc}. Free some disk space and "
                          "try again.") from exc


# ================================================================ the ZIP kind
def _version_in(folder: str):
    try:
        with open(os.path.join(folder, "engine", "version.py"), encoding="utf-8") as fh:
            found = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", fh.read())
    except OSError:
        return None
    return found.group(1) if found else None


def unpack_source(zip_path: str, work: str, version: str) -> str:
    """
    Unpack a verified source archive into `work`/new and return the folder that holds app.py.
    `git archive --prefix=...` puts everything in one top folder; without a prefix it does not.
    Raises UpdateError.
    """
    target = os.path.join(work, "new")
    shutil.rmtree(target, ignore_errors=True)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for member in archive.infolist():
                name = member.filename.replace("\\", "/")
                if name.startswith("/") or ":" in name or ".." in name.split("/"):
                    raise UpdateError(f"The update contains a file with an unsafe name ({member.filename}), so "
                                      "it was not used.")
            archive.extractall(target)
    except (zipfile.BadZipFile, OSError) as exc:
        raise UpdateError(f"The downloaded update could not be unpacked: {exc}") from exc
    top = target
    entries = os.listdir(target)
    if len(entries) == 1 and os.path.isdir(os.path.join(target, entries[0])):
        top = os.path.join(target, entries[0])
    for needed in ("app.py", "install.ps1", "start.bat", os.path.join("engine", "version.py")):
        if not os.path.isfile(os.path.join(top, needed)):
            raise UpdateError(f"The downloaded update is not a complete Meshwright ({needed} is missing), so it "
                              "was not used.")
    found = _version_in(top)
    if compare_versions(found, version) != 0:
        raise UpdateError(f"The downloaded files say they are version {found}, not {version}, so they were "
                          "not used.")
    return top


def _writable(folder: str) -> bool:
    probe = os.path.join(folder, ".meshwright-write-test")
    try:
        with open(probe, "w", encoding="ascii") as fh:
            fh.write("x")
        os.remove(probe)
        return True
    except OSError:
        return False


# ================================================================ handing over
def data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "Meshwright", "updates")
    os.makedirs(folder, exist_ok=True)
    return folder


def outcome_path() -> str:
    return os.path.join(data_dir(), "last-update.json")


def work_dir(version: str) -> str:
    return os.path.join(tempfile.gettempdir(), "Meshwright-update", clean_version(version))


def take_outcome(current: str = __version__):
    """What the last update attempt left behind, read once and then forgotten. None if nothing."""
    path = outcome_path()
    try:
        with open(path, encoding="utf-8-sig") as fh:
            found = json.load(fh)
    except (OSError, ValueError):
        return None
    finally:
        _remove(path)
    if not isinstance(found, dict):
        return None
    if found.get("ok") and compare_versions(found.get("version"), current) not in (0, None):
        found["ok"] = False
        found["message"] = (f"The installer finished, but this is still Meshwright {clean_version(current)}, "
                            f"not {found.get('version')}. Download it yourself from {RELEASES_PAGE}")
    return found


def _powershell() -> str:
    return update_helper.powershell_exe()


def _console_python() -> str:
    """The Python to run the ZIP helper with: the base interpreter, which lives outside .venv.

    If install.ps1 decides the environment has to be rebuilt it deletes .venv, which it
    cannot do while a python.exe inside it is running.
    """
    base = getattr(sys, "_base_executable", None) or sys.executable
    if not os.path.isfile(base):
        base = sys.executable
    folder, name = os.path.split(base)
    if name.lower() == "pythonw.exe" and os.path.isfile(os.path.join(folder, "python.exe")):
        base = os.path.join(folder, "python.exe")       # a window that shows its progress
    return base


def _spawn(cmd, flags: int, cwd: str):
    """Start a process that outlives this one, even inside a job that would end it with us."""
    breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
    kwargs = {"cwd": cwd, "close_fds": True, "stdin": subprocess.DEVNULL}
    try:
        return subprocess.Popen(cmd, creationflags=flags | breakaway, **kwargs)
    except OSError:
        return subprocess.Popen(cmd, creationflags=flags, **kwargs)


def install_scope(exe: str) -> str:
    """AllUsers for a copy in Program Files, CurrentUser otherwise - the way it was installed."""
    exe = os.path.normcase(os.path.abspath(exe))
    for var in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(var)
        if base and exe.startswith(os.path.normcase(os.path.abspath(base)) + os.sep):
            return "AllUsers"
    return "CurrentUser"


def launch_installer_update(installer: str, version: str, exe: str, pid: int, work: str) -> dict:
    """Start the helper that waits for us to close, runs Setup.exe and restarts Meshwright."""
    script = os.path.join(work, "Run-SetupUpdate.ps1")
    shutil.copyfile(resource_path("scripts", "Run-SetupUpdate.ps1"), script)
    log = os.path.join(data_dir(), "update-log.txt")
    setup_log = os.path.join(data_dir(), "update-setup-log.txt")
    with open(log, "w", encoding="utf-8") as fh:
        fh.write(f"[{time.strftime('%H:%M:%S')}] Prepared the update to {version}; handing over to {script}\n")
    cmd = [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", script,
           "-AppPid", str(pid), "-Installer", installer, "-Exe", exe, "-Scope", install_scope(exe),
           "-Version", version, "-FromVersion", __version__, "-Log", log, "-SetupLog", setup_log,
           "-Result", outcome_path()]
    proc = _spawn(cmd, getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                  work)
    return {"log": log, "process": proc}


def launch_zip_update(new_dir: str, root: str, version: str, pid: int, work: str) -> dict:
    """Start the helper that waits for us to close, copies the new files in and restarts Meshwright."""
    helper = os.path.join(work, "update_helper.py")
    shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "update_helper.py"), helper)
    log = os.path.join(root, "update-log.txt")
    plan = {"root": root, "new_dir": new_dir, "backup_dir": os.path.join(work, "backup"), "pid": pid,
            "version": version, "from_version": __version__, "log": log, "result": outcome_path(),
            "package": True, "relaunch": True}
    plan_path = os.path.join(work, "plan.json")
    with open(plan_path, "w", encoding="utf-8") as fh:
        json.dump(plan, fh, indent=1)
    with open(log, "w", encoding="utf-8") as fh:
        fh.write(f"[{time.strftime('%H:%M:%S')}] Prepared the update to {version}; handing over to {helper}\n")
    cmd = [_console_python(), "-I", "-X", "utf8", helper, plan_path]
    proc = _spawn(cmd, getattr(subprocess, "CREATE_NEW_CONSOLE", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                  work)
    return {"log": log, "process": proc}


def closing_words(version: str, open_models) -> str:
    """
    What closing to update does to the models that are open, asked before it happens.
    `open_models`: True for one model, or how many are open (a bool is one).
    """
    count = 1 if isinstance(open_models, bool) else max(1, int(open_models or 0))
    head = f"Meshwright will close to install version {version}, and start again by itself. "
    if count == 1:
        return head + ("Your model's shape after your last change is kept as a recovery copy, and "
                       "Meshwright offers it back when it starts. Colours, textures and the undo "
                       "history are not part of that copy, so export the model first if you need them.")
    return head + (f"Each of your {count} open models is kept as a recovery copy of its shape after "
                   "your last change, and Meshwright offers them back when it starts, each in its own "
                   "tab. Colours, textures and the undo history are not part of those copies, so "
                   "export any model first if you need them.")


# ================================================================ the whole job
class UpdateManager:
    """
    One update at a time, run in the background and watched by the interface through status().

        idle -> downloading -> verifying -> [preparing] -> closing        (or ready, in a dry run)
                            \\-> failed / cancelled

    `busy` returns why an update cannot start now (a batch is running), or None.
    `has_model` says whether closing would take an open model away: a bool, or
    how many models are open (the window passes the count, for the wording).
    `quit_app` closes Meshwright; it is called once the helper has been started.
    """

    ACTIVE = ("downloading", "verifying", "preparing", "closing")

    def __init__(self, busy=None, has_model=None, quit_app=None, kind=None, current: str = __version__):
        self._busy = busy or (lambda: None)
        self._has_model = has_model or (lambda: False)
        self._quit = quit_app or (lambda: None)
        self._kind = kind
        self.current = current
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._info = None
        self._starting = False
        self._state = {"state": "idle", "version": None, "received": 0, "total": None, "message": "",
                       "error": None, "log": None}

    # ---------------------------------------------------------------- reading
    def kind(self) -> dict:
        if self._kind is None:
            self._kind = install_kind()
        return self._kind

    def check(self, force: bool = False, fetch=None, now=None) -> dict:
        info = check(force=force, now=now, current=self.current, fetch=fetch, kind=self.kind())
        if info.get("checked") and info.get("success"):
            self._info = info
        return info

    def status(self) -> dict:
        with self._lock:
            out = dict(self._state)
        total, received = out.get("total"), out.get("received") or 0
        out["percent"] = round(100.0 * received / total, 1) if total else None
        out["success"] = True
        out["active"] = out["state"] in self.ACTIVE
        return out

    def _set(self, **changes):
        with self._lock:
            self._state.update(changes)

    # ---------------------------------------------------------------- starting
    def start(self, confirmed: bool = False, fetch=None) -> dict:
        # Claimed under the lock, so two calls at once (a double click, the window and an
        # assistant) cannot both download into the same folder.
        with self._lock:
            if self._state["state"] in self.ACTIVE or self._starting:
                return {"success": True, "started": False, "already": True, "message": "The update is already under way."}
            self._starting = True
        try:
            return self._start(confirmed, fetch)
        finally:
            with self._lock:
                self._starting = False

    def _start(self, confirmed, fetch):
        why = self._busy()
        if why:
            return {"success": False, "error": why}
        info = self._info
        if not info or not info.get("newer"):
            info = self.check(force=True, fetch=fetch)
            if not info.get("success"):
                return info
            if not info.get("newer"):
                return {"success": False, "error": f"This is already the latest version ({info['current']})."}
        kind = self.kind()["kind"]
        if not info.get("can_update"):
            return {"success": False, "error": info["how"], "page": info["html_url"], "kind": kind}
        asset = info["setup"] if kind == "installer" else info["source"]
        wanted = setup_asset_name(info["latest"]) if kind == "installer" else source_asset_name(info["latest"])
        if not asset:
            return {"success": False, "page": info["html_url"], "kind": kind,
                    "error": f"Version {info['latest']} has no {wanted} to update from. Download it from the "
                             f"release page instead: {info['html_url']}"}
        if not asset.get("sha256"):
            return {"success": False, "page": info["html_url"], "kind": kind,
                    "error": f"GitHub did not publish a fingerprint (SHA-256) for {asset['name']}, so Meshwright "
                             "cannot check that a download is complete and genuine, and will not use one. "
                             f"Download it from the release page instead: {info['html_url']}"}
        open_models = self._has_model()
        if open_models and not confirmed:
            return {"success": False, "needs_confirm": True, "version": info["latest"],
                    "message": closing_words(info["latest"], open_models)}
        self._cancel.clear()
        self._set(state="downloading", version=info["latest"], received=0, total=asset.get("size"),
                  message=f"Downloading {asset['name']}", error=None, log=None)
        threading.Thread(target=self._run, args=(info, asset, kind, bool(confirmed)), daemon=True,
                         name="mw-update").start()
        return {"success": True, "started": True, "version": info["latest"]}

    def cancel(self) -> dict:
        with self._lock:
            if self._state["state"] not in ("downloading", "verifying", "preparing"):
                return {"success": True, "cancelled": False}
        self._cancel.set()
        return {"success": True, "cancelled": True}

    # ---------------------------------------------------------------- the work
    def _run(self, info, asset, kind, confirmed=False):
        version = info["latest"]
        work = work_dir(version)
        try:
            shutil.rmtree(work, ignore_errors=True)
            os.makedirs(work, exist_ok=True)
            path = download(asset, work, progress=lambda got, total: self._set(received=got, total=total),
                            cancelled=self._cancel.is_set)
            self._set(state="verifying", message="Checking the download against GitHub's fingerprint")
            ok, why = verify_file(path, asset["sha256"])           # once more, from the disk
            if not ok:
                raise UpdateError(why)
            new_dir = None
            root = self.kind()["root"]
            if kind == "zip":
                self._set(state="preparing", message="Unpacking the new version")
                new_dir = unpack_source(path, work, version)
                try:
                    update_helper.build_plan(new_dir, root)           # fails here, before closing, if it would fail
                except update_helper.UpdateFailed as exc:
                    raise UpdateError(str(exc)) from exc
                if not _writable(root):
                    raise UpdateError(f"Meshwright's folder cannot be written to ({root}), so the new files "
                                      "cannot be put in. Move the folder somewhere like C:\\Meshwright and "
                                      "run install.bat there.")
            if self._cancel.is_set():
                raise UpdateError("The update was cancelled. Nothing was changed.")
            why = self._busy()
            if why:
                raise UpdateError(why)
            # Nothing was open when Update now was pressed, so nobody was asked about
            # closing; a model opened during the download must not be closed unasked.
            if self._has_model() and not confirmed:
                self._cancel.set()               # shown as a pause, not as an error
                raise UpdateError(f"A model was opened while version {version} downloaded, so Meshwright "
                                  "did not close to install it. Choose Try again when you are ready: "
                                  "Meshwright asks before it closes.")
            if os.environ.get(DRY_RUN_ENV):
                self._set(state="ready", message=f"Dry run: version {version} was downloaded and verified, "
                                                 f"and nothing was installed ({DRY_RUN_ENV} is set).")
                return
            if kind == "installer":
                handed = launch_installer_update(path, version, self.kind()["exe"], os.getpid(), work)
                closing = (f"Closing Meshwright to install version {version}. The installer shows its "
                           "progress, then Meshwright starts again.")
            else:
                handed = launch_zip_update(new_dir, root, version, os.getpid(), work)
                closing = (f"Closing Meshwright to put version {version} in place. A window shows the "
                           "progress, then Meshwright starts again.")
            self._set(state="closing", message=closing, log=handed["log"])
            time.sleep(1.5)                      # long enough to read why the window is closing
            # The helper waits for this process, so it must still be running. If it has already
            # ended (a security policy that blocks scripts, say), closing would leave the person
            # with no Meshwright and no update.
            proc = handed.get("process")
            if proc is not None and proc.poll() is not None:
                raise UpdateError(f"The update helper stopped straight away (code {proc.returncode}), so "
                                  f"Meshwright stays open and nothing was changed. Its log: {handed['log']}. "
                                  f"You can update by hand from {RELEASES_PAGE}")
            self._quit()
        except UpdateError as exc:
            cancelled = self._cancel.is_set()
            self._set(state="cancelled" if cancelled else "failed", error=str(exc), message=str(exc))
            shutil.rmtree(work, ignore_errors=True)
        except Exception as exc:                # noqa: BLE001 - the interface must hear of it either way
            self._set(state="failed", message=f"The update stopped unexpectedly: {exc}. Nothing was changed.",
                      error=f"{type(exc).__name__}: {exc}")
            shutil.rmtree(work, ignore_errors=True)
