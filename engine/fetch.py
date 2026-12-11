"""
Opening a model that comes in a ZIP, or from a link on the web.

Models are shared as ZIPs (Printables, Thingiverse, a friend's e-mail) and as links.
Both end here as an ordinary model file on disk, which is then opened the way any
other file is. Nothing in a ZIP or a download is ever run: only model files and the
pictures and side files a model reads (textures, .mtl, .bin) are taken out, each
checked for type and size, and everything else is left in the archive.

Where things go: %LOCALAPPDATA%\\Meshwright\\imports (one folder per ZIP) and
...\\downloads (one file per link). Both are tidied when something new arrives:
anything older than KEEP_DAYS goes, and then the oldest until the two together are
under KEEP_BYTES. The person's own ZIP is never touched.

Links: only http and https, only to the internet (an address inside this computer
or the home network is refused, so a link can never be used to poke at a router or
a local service), redirects checked the same way at every step, a size cap, and a
web page where a file was expected is explained rather than opened.
"""
import contextlib
import hashlib
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from engine.validation import LOAD_EXTENSIONS, MAX_FILE_MB, ValidationError
from engine.version import __version__

# What a model may read from beside it. Anything else in a ZIP stays in the ZIP.
SIDE_EXTENSIONS = {".mtl", ".bin", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga", ".tif", ".tiff",
                   ".ktx2", ".dds", ".exr", ".hdr", ".gif"}
# Which of several copies of one model to suggest: the formats that carry the most.
PREFERENCE = (".glb", ".gltf", ".3mf", ".fbx", ".obj", ".blend", ".ply", ".dae", ".stl", ".3ds", ".off")

MAX_ENTRIES = 20_000                    # names in one ZIP
MAX_ONE_BYTES = MAX_FILE_MB * 1024 ** 2  # one file taken out (the same limit as opening a file)
MAX_TOTAL_BYTES = 4 * 1024 ** 3         # everything taken out of one ZIP
MAX_RATIO = 400                         # unpacked / packed, for a file over RATIO_FLOOR
RATIO_FLOOR = 64 * 1024 ** 2
MAX_DOWNLOAD_BYTES = 2 * 1024 ** 3
TIMEOUT_S = 30
MAX_SECONDS = 30 * 60                   # one download, however slowly it trickles in
MAX_REDIRECTS = 8
CHUNK = 256 * 1024

KEEP_DAYS = 30
KEEP_BYTES = 8 * 1024 ** 3
DONE_MARK = ".meshwright-unpacked.json"

# The window and an AI assistant may open the same ZIP at once: one unpacks, the other
# then finds it done.
_unpacking = threading.Lock()


class FetchError(ValidationError):
    """Something the person can act on, in a sentence fit to show them (shown as it is)."""


class ChooseModel(FetchError):
    """The ZIP holds more than one model and none was named. `models` lists them."""

    def __init__(self, message: str, found: dict):
        super().__init__(message)
        self.found = found


# ---------------------------------------------------------------------- folders
def _base(kind: str) -> str:
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(root, "Meshwright", kind)
    os.makedirs(folder, exist_ok=True)
    return folder


def imports_folder() -> str:
    return _base("imports")


def downloads_folder() -> str:
    return _base("downloads")


def _size_of(path: str) -> int:
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for folder, _, files in os.walk(path):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(folder, name))
    return total


def _remove(path: str) -> bool:
    """Delete a file or an unpacked folder; False when Windows would not (it stays for next time)."""
    try:
        if os.path.isdir(path):
            # The mark first: a folder half-removed (a file in it locked) is then never
            # taken for a whole one and opened without its textures.
            with contextlib.suppress(FileNotFoundError):
                os.remove(os.path.join(path, DONE_MARK))
            shutil.rmtree(path)
        else:
            os.remove(path)
        return True
    except OSError:
        return False


def touch(path: str) -> None:
    """`path` (or the unpacked folder it is in) is in use: the tidy leaves it for KEEP_DAYS more."""
    with contextlib.suppress(OSError, ValueError):
        here = os.path.normcase(os.path.abspath(path))
        for folder in (imports_folder(), downloads_folder()):
            root = os.path.normcase(os.path.abspath(folder))
            if here.startswith(root + os.sep):
                os.utime(os.path.join(root, here[len(root) + 1:].split(os.sep)[0]))
                return


def tidy(keep=(), now: float | None = None) -> int:
    """
    Remove old unpacked ZIPs and downloads: older than KEEP_DAYS, then, among those not
    used for a day, the oldest until the rest fit KEEP_BYTES (a model open in a tab was
    touched when it was opened, so it is not pulled from under it). Work left by a crash
    (".part") goes after a day. `keep` (paths) are never removed. Returns how many went.
    Never raises: a file still open in another program just stays for next time.
    """
    now = time.time() if now is None else now
    keep = {os.path.normcase(os.path.abspath(p)) for p in keep if p}
    entries, gone = [], 0
    for folder in (imports_folder(), downloads_folder()):
        with contextlib.suppress(OSError):
            for name in os.listdir(folder):
                path = os.path.join(folder, name)
                if os.path.normcase(os.path.abspath(path)) in keep:
                    continue
                with contextlib.suppress(OSError):
                    when = os.path.getmtime(path)
                    if _LEFTOVER.search(name):
                        if now - when > 86400 and _remove(path):
                            gone += 1
                        continue
                    entries.append([when, _size_of(path), path])
    entries.sort()
    total = sum(e[1] for e in entries)
    for when, size, path in entries:
        age = now - when
        if age < KEEP_DAYS * 86400 and (total <= KEEP_BYTES or age < 86400):
            continue
        if _remove(path):
            total -= size
            gone += 1
    return gone


# ---------------------------------------------------------------------- names
_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')
_LEFTOVER = re.compile(r"\.part(-\d+)*$")
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}


def _safe_part(part: str) -> str:
    """
    One name Windows will write as a plain file: no forbidden characters, no trailing
    dots or spaces, not a device name (NUL.stl is the NUL device on Windows 10), and
    shortened from the middle so the extension, which says what it is, survives.
    """
    cleaned = _BAD.sub("_", part).strip()
    while cleaned.endswith((".", " ")):
        cleaned = cleaned[:-1]
    if cleaned.split(".")[0].upper() in _RESERVED:
        cleaned = "_" + cleaned
    if len(cleaned) > 120:
        stem, ext = os.path.splitext(cleaned)
        ext = ext if len(ext) <= 12 else ""
        cleaned = stem[:120 - len(ext)].rstrip(". ") + ext
    return cleaned


def safe_member(name: str):
    """
    The relative path a ZIP name may be unpacked to, as a tuple of parts, or None when
    it must not be: an absolute path, a drive, a step up out of the folder, or junk
    from a Mac (__MACOSX, ._ files).
    """
    text = str(name or "").replace("\\", "/")
    if not text or text.startswith("/") or re.match(r"^[a-zA-Z]:", text):
        return None
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    if parts[0] == "__MACOSX" or parts[-1].startswith("._"):
        return None
    cleaned = tuple(_safe_part(p) for p in parts)
    if any(not p for p in cleaned):
        return None
    return cleaned


def _rank(path: str):
    ext = os.path.splitext(path)[1].lower()
    return (PREFERENCE.index(ext) if ext in PREFERENCE else len(PREFERENCE), path.count(os.sep), path.lower())


def suggest(models: list) -> str | None:
    """Which of `models` (paths) to offer first: the richest format, the shallowest, by name."""
    return min(models, key=_rank) if models else None


# ---------------------------------------------------------------------- ZIP
def _stamp(path: str) -> str:
    st = os.stat(path)
    key = f"{os.path.abspath(path).lower()}|{st.st_size}|{int(st.st_mtime)}"
    return hashlib.blake2b(key.encode("utf-8"), digest_size=5).hexdigest()


def _listing(folder: str) -> dict:
    models, skipped = [], 0
    for root, _, files in os.walk(folder):
        for name in files:
            if name == DONE_MARK:
                continue
            path = os.path.join(root, name)
            if os.path.splitext(name)[1].lower() in LOAD_EXTENSIONS:
                models.append(path)
    models.sort(key=_rank)
    with contextlib.suppress(OSError, ValueError):
        with open(os.path.join(folder, DONE_MARK), encoding="utf-8") as fh:
            skipped = int(json.load(fh).get("skipped", 0))
    return {"folder": folder, "skipped": skipped,
            "models": [{"path": p, "name": os.path.relpath(p, folder).replace(os.sep, "/"),
                        "size": os.path.getsize(p)} for p in models],
            "suggested": suggest(models)}


def unpack(zip_path: str) -> dict:
    """
    Take the models (and what they read) out of a ZIP into a folder of their own.
    Returns {folder, models: [{path, name, size}], suggested, skipped}. The same ZIP,
    unchanged, unpacks to the same folder, so opening it twice finds the open tab.
    Raises FetchError with what to do.
    """
    with _unpacking:
        found = _unpack(zip_path)
    tidy(keep=[found["folder"]])
    return found


def _plain(exc: OSError) -> str:
    """An OSError in words a person can act on."""
    if getattr(exc, "errno", None) == 28:
        return "the disk is full. Free some space and try again"
    if isinstance(exc, PermissionError):
        return ("Windows did not allow it (security software may be checking the files). Try again in a "
                "moment")
    return (f"Windows said \"{exc.strerror or exc}\". Unpack it in Windows instead (right-click, Extract All) "
            "and open the model from the folder")


def _unpack(zip_path: str) -> dict:
    name = os.path.basename(zip_path)
    if not os.path.isfile(zip_path):
        raise FetchError(f"{zip_path} was not found. It may have been moved or deleted.")
    stem = _safe_part(os.path.splitext(name)[0])[:40] or "zip"
    final = os.path.join(imports_folder(), f"{stem}-{_stamp(zip_path)}")
    if os.path.isfile(os.path.join(final, DONE_MARK)):
        found = _listing(final)
        if found["models"]:
            with contextlib.suppress(OSError):
                os.utime(final)        # in use again: the tidy keeps it
            return found
    try:
        archive = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as exc:
        raise FetchError(f"{name} is not a ZIP Meshwright can read; it may be damaged or only partly "
                         "downloaded. Download it again, or unpack it in Windows (right-click, Extract All) "
                         "and open the model from the folder.") from exc
    except OSError as exc:
        raise FetchError(f"{name} could not be read: {_plain(exc)}.") from exc
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ENTRIES:
            raise FetchError(f"{name} holds {len(infos):,} files, more than Meshwright will unpack "
                             f"({MAX_ENTRIES:,}). Unpack it in Windows and open the model from the folder.")
        wanted, skipped, nested = [], 0, 0
        for info in infos:
            if info.is_dir():
                continue
            parts = safe_member(info.filename)
            # The name it will have on disk decides what it is, so a long name cut short
            # can never turn into something else.
            ext = os.path.splitext(parts[-1] if parts else info.filename)[1].lower()
            if ext == ".zip":
                nested += 1
            if parts is None or (ext not in LOAD_EXTENSIONS and ext not in SIDE_EXTENSIONS):
                skipped += 1
                continue
            wanted.append((info, parts))
        if not any(os.path.splitext(p[-1])[1].lower() in LOAD_EXTENSIONS for _, p in wanted):
            inner = (f" It holds {nested} other ZIP{'s' if nested != 1 else ''}: unpack it in Windows "
                     "(right-click, Extract All) and open the ZIP inside." if nested else "")
            raise FetchError(f"{name} has no model Meshwright can open ({KINDS}).{inner}")
        if any(info.flag_bits & 0x1 for info, _ in wanted):
            raise FetchError(f"{name} is protected by a password. Unpack it in Windows (right-click, "
                             "Extract All, type the password) and open the model from the folder.")
        total = 0
        for info, _ in wanted:
            if info.file_size > MAX_ONE_BYTES:
                raise FetchError(f"{info.filename} in {name} is {info.file_size / 1e9:.1f} GB unpacked, "
                                 f"more than Meshwright opens ({MAX_FILE_MB / 1024:.0f} GB).")
            if info.file_size > RATIO_FLOOR and info.file_size > MAX_RATIO * max(info.compress_size, 1):
                raise FetchError(f"{name} would grow far larger than any real model when unpacked, which "
                                 "is how ZIPs built to fill a disk work. It was not unpacked.")
            total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise FetchError(f"{name} would take {total / 1e9:.1f} GB unpacked, more than Meshwright will "
                             f"unpack ({MAX_TOTAL_BYTES / 1024 ** 3:.0f} GB). Unpack it in Windows and open "
                             "the model from the folder.")
        # Per process: the window and an AI assistant's Meshwright may unpack the same ZIP.
        work = f"{final}.part-{os.getpid()}"
        with contextlib.suppress(FileNotFoundError):
            shutil.rmtree(work)
        try:
            os.makedirs(work)
            seen = set()
            for info, parts in wanted:
                target = os.path.join(work, *parts)
                if len(target) > 250:
                    raise FetchError(f"The names inside {name} are too long for Windows to unpack here. Unpack "
                                     "it in Windows (right-click, Extract All) into a short folder such as "
                                     "C:\\Models and open the model from there.")
                key = os.path.normcase(target)
                if key in seen:
                    continue            # two names that are one on Windows: the first stays
                seen.add(key)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                written = 0
                with archive.open(info) as src, open(target, "wb") as out:
                    while True:
                        block = src.read(CHUNK)
                        if not block:
                            break
                        written += len(block)
                        if written > info.file_size:      # the header said less than there is
                            raise FetchError(f"{name} is damaged inside, so it was not unpacked. "
                                             "Download it again.")
                        out.write(block)
            with open(os.path.join(work, DONE_MARK), "w", encoding="utf-8") as fh:
                json.dump({"zip": os.path.abspath(zip_path), "skipped": skipped, "time": time.time()}, fh)
            if os.path.isfile(os.path.join(final, DONE_MARK)) and _listing(final)["models"]:
                shutil.rmtree(work, ignore_errors=True)       # another Meshwright finished it first
                return _listing(final)
            if os.path.exists(final):
                _remove(final)
            for attempt in range(6):
                try:
                    os.replace(work, final)
                    break
                except PermissionError:
                    if attempt == 5:     # security software still reading the new files
                        raise
                    time.sleep(0.25)
        except FetchError:
            shutil.rmtree(work, ignore_errors=True)
            raise
        except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, NotImplementedError, RuntimeError) as exc:
            shutil.rmtree(work, ignore_errors=True)
            raise FetchError(f"{name} could not be unpacked: it is damaged or uses a kind of compression "
                             "Meshwright does not read. Unpack it in Windows (right-click, Extract All) and open "
                             "the model from the folder.") from exc
        except OSError as exc:
            shutil.rmtree(work, ignore_errors=True)
            raise FetchError(f"{name} could not be unpacked: {_plain(exc)}.") from exc
    return _listing(final)


def peek(zip_path: str) -> list:
    """The model names in a ZIP, without unpacking it ([] when it has none or is no ZIP)."""
    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = [i.filename for i in archive.infolist()[:MAX_ENTRIES] if not i.is_dir()]
    except (zipfile.BadZipFile, OSError, ValueError):
        return []
    return sorted((n.replace("\\", "/") for n in names
                   if safe_member(n) and os.path.splitext(n)[1].lower() in LOAD_EXTENSIONS), key=_rank)


_held: dict = {}                       # (path, size, mtime) -> whether the ZIP holds a model
_held_lock = threading.Lock()
HELD_KEEP = 2000


def has_models(zip_path: str, stat=None) -> bool:
    """
    Whether a ZIP holds a model Meshwright opens, read from its table of contents only
    (nothing is unpacked). Remembered per file and version, so a folder of ZIPs is read
    once. A ZIP that cannot be read counts as holding none.
    """
    try:
        st = stat or os.stat(zip_path)
        key = (os.path.normcase(os.path.abspath(zip_path)), st.st_size, st.st_mtime_ns)
    except (OSError, ValueError):
        return False
    with _held_lock:
        if key in _held:
            return _held[key]
    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = [i.filename for i in archive.infolist()[:MAX_ENTRIES] if not i.is_dir()]
    except (zipfile.BadZipFile, ValueError):
        answer = False                       # not a ZIP that can be read: that will not change
    except OSError:
        return True                          # locked for a moment (a virus check, a copy): offered, asked again next time
    else:
        answer = any(safe_member(n) and os.path.splitext(n)[1].lower() in LOAD_EXTENSIONS for n in names)
    with _held_lock:
        if len(_held) >= HELD_KEEP:
            _held.clear()
        _held[key] = answer
    return answer


def known_models(zip_path: str, stat) -> bool | None:
    """`has_models` as already found for this version of the file, or None if not asked yet."""
    try:
        key = (os.path.normcase(os.path.abspath(zip_path)), stat.st_size, stat.st_mtime_ns)
    except (AttributeError, ValueError):
        return None
    with _held_lock:
        return _held.get(key)


def pick(found: dict, model: str | None = None) -> str:
    """
    The model to open from an unpacked ZIP: the one named (by its name inside the ZIP or
    its file name, case ignored), the only one, or ChooseModel listing them.
    """
    models = found["models"]
    if model:
        want = str(model).replace("\\", "/").strip().lower()
        for m in models:
            if m["name"].lower() == want:
                return m["path"]
        hits = [m for m in models if os.path.basename(m["path"]).lower() == os.path.basename(want)]
        if len(hits) == 1:
            return hits[0]["path"]
        raise FetchError(f"The ZIP has no model called '{model}'. It holds: "
                         f"{', '.join(m['name'] for m in models[:20])}{' …' if len(models) > 20 else ''}.")
    if len(models) == 1:
        return models[0]["path"]
    shown = ", ".join(m["name"] for m in models[:12]) + (" …" if len(models) > 12 else "")
    raise ChooseModel(f"The ZIP holds {len(models)} models: {shown}. Say which one to open.", found)


# ---------------------------------------------------------------------- links
def tidy_link(url: str) -> str:
    """
    The address to download from. Spaces and accented letters are written the way the
    web expects them, and share links of a few common places are turned into their
    download link (Dropbox, GitHub, Google Drive); everything else is left alone.
    """
    text = str(url or "").strip().strip('"').strip("'").strip()
    if text and "://" not in text and re.match(r"^[\w.-]+\.[a-z]{2,}(/|$)", text, re.IGNORECASE):
        text = "https://" + text
    try:
        parts = urllib.parse.urlsplit(text)
        parts = parts._replace(path=urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;=~-._"),
                               query=urllib.parse.quote(parts.query, safe="/%:@!$&'()*+,;=~-._?"))
    except (ValueError, TypeError):
        return text
    host = (parts.hostname or "").lower()
    if host == "dropbox.com" or host.endswith(".dropbox.com"):
        query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if k != "dl"]
        query.append(("dl", "1"))
        return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))
    if host == "github.com":
        m = re.match(r"^/([^/]+)/([^/]+)/blob/(.+)$", parts.path)
        if m:
            return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}"
    if host == "drive.google.com":
        m = re.match(r"^/file/d/([\w-]+)", parts.path)
        found = m.group(1) if m else dict(urllib.parse.parse_qsl(parts.query)).get("id", "")
        if found and re.fullmatch(r"[\w-]+", found):
            return f"https://drive.google.com/uc?export=download&id={found}"
    return urllib.parse.urlunsplit(parts)


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _public(ip) -> bool:
    """Whether an address is on the internet (not this computer, the home network or the like)."""
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    if ip.version == 6 and ip in _NAT64:
        ip = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast


def _vetted_ip(host: str, port: int) -> str:
    """The first of _vetted_ips."""
    return _vetted_ips(host, port)[0]


def _vetted_ips(host: str, port: int) -> list:
    """
    The addresses to connect to for `host`: looked up once, every answer checked, and
    only those checked are connected to, so a name that answers differently the second
    time (DNS rebinding) cannot lead anywhere else. Raises FetchError.
    """
    try:
        found = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError) as exc:
        raise FetchError(f"{host} could not be found. Check the link, and that this computer is online.") from exc
    chosen = []
    for family, _, _, _, address in found:
        try:
            ip = ipaddress.ip_address(str(address[0]).split("%")[0])
        except ValueError:
            ip = None
        if ip is None or not _public(ip):
            raise FetchError(f"{host} is on this computer or the local network, and Meshwright only downloads "
                             "from the internet. If the file is on your network, open it from its folder with "
                             "Open model.")
        if str(address[0]) not in chosen:
            chosen.append(str(address[0]))
    if not chosen:
        raise FetchError(f"{host} could not be found. Check the link, and that this computer is online.")
    return chosen


def _check_address(url: str) -> str:
    """Raise FetchError unless `url` is an http(s) address on the internet. Returns the host."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise FetchError("That is not a web address Meshwright can read. Copy the link again.") from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise FetchError("Only web links (starting with https:// or http://) can be opened this way. "
                         "For a file on this computer, use Open model.")
    _vetted_ip(parts.hostname, port or (443 if parts.scheme.lower() == "https" else 80))
    return parts.hostname


def _connect(host: str, port: int, timeout):
    """A socket to `host`, made only to addresses checked by _vetted_ip, each in turn."""
    last = None
    for ip in _vetted_ips(host, port):
        try:
            return socket.create_connection((ip, port), timeout)
        except OSError as exc:
            last = exc
    raise last or OSError(f"{host} could not be reached")


class _VettedHTTP(http.client.HTTPConnection):
    def connect(self):
        self.sock = _connect(self.host, self.port, self.timeout)


class _VettedHTTPS(http.client.HTTPSConnection):
    def connect(self):
        self.sock = self._context.wrap_socket(_connect(self.host, self.port, self.timeout),
                                              server_hostname=self.host)


class _VettedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_VettedHTTP, req)


class _VettedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_VettedHTTPS, req, context=ssl.create_default_context())


class _Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_address(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener():
    # No proxy: what a proxy fetched could not be checked, and the address that is
    # connected to must be the one checked.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _VettedHTTPHandler(),
                                       _VettedHTTPSHandler(), _Redirects())


def _disposition_name(header: str) -> str:
    if not header:
        return ""
    m = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", header, re.IGNORECASE)
    if m:
        return urllib.parse.unquote(m.group(1).strip().strip('"'))
    m = re.search(r'filename\s*=\s*"?([^";]+)"?', header, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def sniff(head: bytes) -> str | None:
    """The kind of file `head` (its first bytes) starts like, as an extension, or None."""
    if head.startswith(b"glTF"):
        return ".glb"
    if head.startswith(b"PK\x03\x04"):
        return ".zip"
    if head.startswith(b"Kaydara FBX Binary"):
        return ".fbx"
    if head.startswith(b"BLENDER"):
        return ".blend"
    if head[:4].lower() == b"ply\n" or head[:5].lower() == b"ply\r\n":
        return ".ply"
    return None


def settle_name(name: str, head: bytes):
    """
    (name, extension) for a download called `name` that starts with `head`. The bytes
    win (sniff only knows certain signatures): a GLB, a ZIP or an FBX is named for what it is, so a
    link ending in ".stl" that sends a ZIP is unpacked, not read as broken triangles.
    A 3MF is a ZIP too and keeps its name, or gets it when its first entries say so.
    """
    ext = os.path.splitext(name)[1].lower()
    seen = sniff(head)
    if seen == ".zip" and ext != ".zip" and (b"3D/3dmodel.model" in head or b"[Content_Types].xml" in head[:200]):
        seen = ".3mf"
    if seen is None or seen == ext or (seen == ".zip" and ext == ".3mf"):
        return name, ext
    return os.path.splitext(name)[0] + seen, seen


def looks_like_page(head: bytes, content_type: str = "") -> bool:
    if "html" in (content_type or "").lower():
        return True
    text = head[:512].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return text.startswith((b"<!doctype html", b"<html", b"<head", b"<body"))


def _page_advice(host: str) -> str:
    h = host.lower()
    if "drive.google" in h or "usercontent.google" in h:
        return ("Google Drive showed a web page instead of the file (it does this for large files and for files "
                "that are not shared with everyone). Download it in the web browser and open the file with Open "
                "model.")
    if any(site in h for site in ("printables.com", "thingiverse.com", "makerworld.com", "cults3d.com",
                                  "myminifactory.com", "sketchfab.com", "thangs.com")):
        return ("That link is the model's web page, not the file. On the page, use its Download button; then "
                "open the downloaded file (a ZIP works too) with Open model, or right-click the download button, "
                "copy that link and paste it here.")
    return ("That link opens a web page, not a model file. Find the download link on the page (right-click it, Copy "
            "link) and paste that here, or download the file and open it with Open model.")


def _network_advice(exc, host: str) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (401, 403):
            return (f"{host} refused the download (error {exc.code}): the file may need you to be signed in. "
                    "Download it in the web browser and open it with Open model.")
        if exc.code == 404:
            return f"{host} has no file at that address (error 404). Check the link."
        if exc.code == 429:
            return f"{host} is asking for fewer downloads just now (error 429). Try again in a few minutes."
        if exc.code >= 500:
            return f"{host} is having trouble (error {exc.code}). Try again later."
        return f"{host} refused the download (error {exc.code})."
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, FetchError):
        return str(reason)
    if isinstance(reason, (ssl.SSLError, ssl.CertificateError)) or isinstance(exc, ssl.SSLError):
        return (f"A secure connection to {host} could not be made. Security software, a company network, or a "
                "wrong date and time on this computer can cause this.")
    if isinstance(reason, TimeoutError) or isinstance(exc, TimeoutError):
        return f"{host} did not answer in time. Try again in a minute."
    return f"Meshwright could not reach {host}. Check that this computer is online; a firewall may also block it."


KINDS = ", ".join(e.upper().lstrip(".") for e in sorted(LOAD_EXTENSIONS))


def _whole_gltf(path: str) -> None:
    """A lone .gltf that reads other files (its .bin, its textures) cannot open: say so."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return                    # the loader says what is wrong with it
    uris = [entry.get("uri", "") for key in ("buffers", "images") for entry in data.get(key) or []
            if isinstance(entry, dict)] if isinstance(data, dict) else []
    if any(u and not str(u).startswith("data:") for u in uris):
        raise FetchError("This model comes in several files (a .gltf with its .bin and textures beside it), and "
                         "the link gives only one of them. Download the ZIP or the .glb version instead.")


def download(url: str, progress=None, cancelled=None) -> dict:
    """
    Download a model (or a ZIP of models) from a web link. Returns {path, name, size,
    url}; `path` is the downloaded file. `progress(received, total)` is called as it
    arrives; `cancelled()` returning True stops it. Raises FetchError; nothing is left
    behind on failure.
    """
    address = tidy_link(url)
    host = _check_address(address)
    request = urllib.request.Request(address, headers={"User-Agent": f"Meshwright/{__version__}",
                                                       "Accept": "*/*"})
    part = None
    try:
        try:
            response = _opener().open(request, timeout=TIMEOUT_S)
        except (http.client.InvalidURL, ValueError, UnicodeError) as exc:
            if isinstance(exc, FetchError):
                raise
            raise FetchError("That is not a web address Meshwright can read. Copy the link again.") from exc
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError,
                ssl.SSLError) as exc:
            raise FetchError(_network_advice(exc, host)) from exc
        with response:
            final_host = urllib.parse.urlsplit(response.geturl()).hostname or host
            length = response.headers.get("Content-Length")
            total = int(length) if length and length.isdigit() else None
            if total and total > MAX_DOWNLOAD_BYTES:
                raise FetchError(f"The file is {total / 1e9:.1f} GB, more than Meshwright downloads "
                                 f"({MAX_DOWNLOAD_BYTES / 1024 ** 3:.0f} GB). Download it in the web browser and "
                                 "open it with Open model.")
            name = (_disposition_name(response.headers.get("Content-Disposition", ""))
                    or urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(response.geturl()).path)))
            name = _safe_part(os.path.basename(name.replace("\\", "/"))) or "download"
            content_type = response.headers.get("Content-Type", "")
            try:
                head = response.read(CHUNK)
            except (http.client.HTTPException, ConnectionError, TimeoutError, ssl.SSLError) as exc:
                raise FetchError(f"The connection to {final_host} broke off. Try again.") from exc
            if not head:
                raise FetchError(f"{final_host} sent an empty file. Check the link.")
            if looks_like_page(head, content_type if not sniff(head) else ""):
                raise FetchError(_page_advice(f"{host} {final_host}"))
            name, ext = settle_name(name, head)
            if ext not in LOAD_EXTENSIONS and ext != ".zip":
                raise FetchError(f"The link gave a file Meshwright cannot open ({name}). It opens "
                                 f"{KINDS} and ZIPs of them. If the file is one of those, download it in the web "
                                 "browser and open it with Open model.")
            # A folder per download, so the file keeps its own name (it names the tab).
            stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-{threading.get_ident() % 100000}"
            holder = os.path.join(downloads_folder(), stamp)
            os.makedirs(holder, exist_ok=True)
            final = os.path.join(holder, name[-100:])
            part = f"{final}.part"
            received = 0
            started = time.monotonic()
            with open(part, "wb") as out:
                block = head
                while block:
                    if cancelled and cancelled():
                        raise FetchError("The download was cancelled.")
                    if time.monotonic() - started > MAX_SECONDS:
                        raise FetchError(f"{final_host} is sending the file too slowly to finish "
                                         f"({received / 1e6:.0f} MB in {MAX_SECONDS // 60} minutes). Download it in "
                                         "the web browser and open it with Open model.")
                    received += len(block)
                    if received > MAX_DOWNLOAD_BYTES or (total and received > total):
                        raise FetchError(f"The file from {final_host} turned out larger than it said it was, so "
                                         "it was not used.")
                    out.write(block)
                    if progress:
                        progress(received, total)
                    try:
                        block = response.read(CHUNK)
                    except (http.client.HTTPException, ConnectionError, TimeoutError, ssl.SSLError) as exc:
                        raise FetchError(f"The connection to {final_host} broke off during the download. "
                                         "Try again.") from exc
            if total and received != total:
                raise FetchError(f"The download stopped early ({received:,} of {total:,} bytes). Try again.")
        if ext == ".gltf":
            _whole_gltf(part)
        os.replace(part, final)
        part = None
    except OSError as exc:
        raise FetchError(f"The download could not be saved: {_plain(exc)}.") from exc
    finally:
        if part:
            with contextlib.suppress(OSError):
                os.remove(part)
            with contextlib.suppress(OSError, NameError):
                os.rmdir(holder)
    tidy(keep=[holder])
    return {"path": final, "name": name, "size": received, "url": address}


def origin(path: str) -> str:
    """
    The file to remember in History for `path`: the person's own ZIP when `path` was
    unpacked from one that is still there, else `path` itself. An unpacked copy is
    tidied away after KEEP_DAYS; the ZIP it came from is not.
    """
    return source_of(path)[0]


def source_of(path: str) -> tuple:
    """
    (file, model): `origin(path)`, and when that is a ZIP, the name inside it of the
    model `path` is ("figure/bust.glb"), so History can open that one again without
    asking which. (path, None) for a file that did not come out of a ZIP.
    """
    try:
        root = os.path.abspath(imports_folder())
        here = os.path.abspath(path)
        if not os.path.normcase(here).startswith(os.path.normcase(root) + os.sep):
            return path, None
        inside = here[len(root) + 1:].split(os.sep)
        with open(os.path.join(root, inside[0], DONE_MARK), encoding="utf-8") as fh:
            source = json.load(fh).get("zip") or ""
    except (OSError, ValueError, AttributeError):
        return path, None
    if not source or not os.path.isfile(source):
        return path, None
    return source, "/".join(inside[1:]) or None


def resolve(path: str, model: str | None = None) -> str:
    """A model file to open for `path`: itself, or the chosen one out of a ZIP."""
    if os.path.splitext(str(path or ""))[1].lower() == ".zip":
        path = pick(unpack(path), model)
    touch(path)
    return path
