"""
The updater: asking GitHub, checking what it downloads, and replacing files safely.

Nothing here touches the network or runs an installer. GitHub's answer comes from a saved
copy of the real releases/latest response (tests/fixtures/github_release_latest.json);
downloads come from files in a temporary folder; the steps that would start a process
(the package step, restarting Meshwright, the hand-over to a helper) are replaced.
"""
import copy
import hashlib
import http.client
import itertools
import json
import os
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import zipfile
from pathlib import Path

import pytest

from engine import update_helper as H
from engine import updater as U

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "github_release_latest.json")
POWERSHELL = H.powershell_exe()


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """Settings and outcome files go to a fresh folder; no test hook leaks in from outside."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    for name in (U.FEED_ENV, U.DRY_RUN_ENV, U.KIND_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(U, "work_dir", lambda version: str(tmp_path / "work" / version))
    return tmp_path


def release(**changes) -> dict:
    with open(FIXTURE, encoding="utf-8") as fh:
        data = json.load(fh)
    data.update(changes)
    return data


def newer_release(version="2.2.0", source_digest=True) -> dict:
    """The real 2.1.0 answer, relabelled as a newer release that also carries the source ZIP."""
    data = release(tag_name=f"v{version}", name=f"Meshwright {version}",
                   html_url=f"https://github.com/GeekatplayStudio/Meshwright/releases/tag/v{version}")
    setup = data["assets"][0]
    setup["name"] = f"Meshwright-Setup-{version}.exe"
    setup["browser_download_url"] = f"{U.DOWNLOAD_PREFIX}v{version}/{setup['name']}"
    source = copy.deepcopy(setup)
    source.update(name=f"Meshwright-{version}-source.zip", size=4_000_000,
                  browser_download_url=f"{U.DOWNLOAD_PREFIX}v{version}/Meshwright-{version}-source.zip",
                  digest=("sha256:" + "ab" * 32) if source_digest else None)
    data["assets"].append(source)
    return data


INSTALLER = {"kind": "installer", "root": r"C:\Users\Anna\AppData\Local\Programs\Meshwright",
             "exe": r"C:\Users\Anna\AppData\Local\Programs\Meshwright\Meshwright.exe"}


# ================================================================ versions
@pytest.mark.parametrize("a, b, order", [
    ("2.2.0", "2.1.0", 1),
    ("v2.1.0", "2.1.0", 0),
    ("V2.1.0", "v2.1", 0),
    ("2.10.0", "2.9.9", 1),                 # numbers, not text
    ("3", "2.99.99", 1),
    ("2.2.0-rc.1", "2.2.0", -1),            # a pre-release comes before its release
    ("2.2.0-rc.2", "2.2.0-rc.10", -1),
    ("2.2.0-alpha", "2.2.0-beta", -1),
    ("2.2.0-1", "2.2.0-alpha", -1),         # numbers before words
    ("2.2.0-rc", "2.2.0-rc.1", -1),         # fewer labels first
    ("2.2.0+build.5", "2.2.0", 0),          # build metadata does not count
    ("2.1.0", "2.2.0-rc.1", -1),
])
def test_versions_compare_the_semantic_way(a, b, order):
    assert U.compare_versions(a, b) == order
    assert U.compare_versions(b, a) == -order


@pytest.mark.parametrize("junk", ["", None, "latest", "2.x", "v", "2.1.0 beta"])
def test_an_unreadable_version_compares_as_unknown(junk):
    assert U.parse_version(junk) is None
    assert U.compare_versions(junk, "2.1.0") is None


# ================================================================ GitHub's answer
def test_the_real_release_answer_is_read():
    info = U.parse_release(release(), current="2.0.0")
    assert (info["latest"], info["current"], info["newer"], info["prerelease"]) == ("2.1.0", "2.0.0", True, False)
    assert info["html_url"] == "https://github.com/GeekatplayStudio/Meshwright/releases/tag/v2.1.0"
    assert info["published_at"] == "2026-12-06T15:19:19Z"
    assert info["setup"] == {
        "name": "Meshwright-Setup-2.1.0.exe", "size": 123588755,
        "url": "https://github.com/GeekatplayStudio/Meshwright/releases/download/v2.1.0/Meshwright-Setup-2.1.0.exe",
        "sha256": "c10284d65dc0c3bd496e60bcc6440d50069be0bab97ccd04b7bf68f31f929384"}
    assert info["source"] is None                      # 2.1.0 was published before the source asset
    # The notes are plain text: no Markdown left to be mistaken for markup.
    assert info["notes"].startswith("Swap one colour for another")
    assert "**" not in info["notes"] and "](" not in info["notes"] and "##" not in info["notes"]
    assert "Meshwright-Setup-2.1.0.exe" in info["notes"]


def test_the_same_version_is_not_newer():
    assert U.parse_release(release(), current="2.1.0")["newer"] is False
    assert U.parse_release(release(), current="2.2.0")["newer"] is False


def test_a_newer_release_brings_its_source_zip():
    info = U.parse_release(newer_release("2.2.0"), current="2.1.0")
    assert info["newer"] and info["source"]["name"] == "Meshwright-2.2.0-source.zip"
    assert info["source"]["sha256"] == "ab" * 32


def test_a_prerelease_is_offered_only_to_someone_already_testing_one():
    test_build = newer_release("2.3.0-rc.1")
    test_build["prerelease"] = True
    assert U.parse_release(test_build, current="2.2.0")["newer"] is False
    assert U.parse_release(test_build, current="2.3.0-beta.2")["newer"] is True


def test_a_release_page_elsewhere_is_replaced_by_meshwrights_own():
    info = U.parse_release(release(html_url="https://example.com/fake"), current="2.0.0")
    assert info["html_url"] == U.RELEASES_PAGE


def test_notes_markup_is_only_ever_text():
    text = U.plain_text("## New\n\n- **Bold** and [a link](https://x.y)\n<script>alert(1)</script>\n![pic](a.png)")
    assert text == "New\n\n\u2022 Bold and a link\nalert(1)\npic"


@pytest.mark.parametrize("odd", [{}, {"tag_name": "banana"}, {"tag_name": None, "name": None}])
def test_an_odd_answer_is_a_message_not_an_exception(odd):
    with pytest.raises(U.UpdateError):
        U.parse_release(odd)
    out = U.check(force=True, fetch=lambda: odd, kind=INSTALLER)
    assert out["success"] is False and U.RELEASES_PAGE in out["error"]


def test_assets_that_are_not_dicts_are_ignored():
    data = release(assets=["nonsense", 7, None])
    info = U.parse_release(data, current="2.0.0")
    assert info["setup"] is None and info["source"] is None


def test_a_check_that_blows_up_unexpectedly_still_answers():
    def broken():
        raise KeyError("boom")
    out = U.check(force=True, fetch=broken, kind=INSTALLER)
    assert out["success"] is False and "KeyError" in out["error"]


# ---------------------------------------------------------------- network failures
def _http_error(code, **headers):
    msg = http.client.HTTPMessage()
    for k, v in headers.items():
        msg[k.replace("_", "-")] = v
    return urllib.error.HTTPError(U.FEED_URL, code, "x", msg, None)


@pytest.mark.parametrize("exc, words", [
    (_http_error(403, X_RateLimit_Remaining="0", X_RateLimit_Reset=str(int(time.time()) + 600)), "60 times an hour"),
    (_http_error(429), "60 times an hour"),
    (_http_error(404), "no published Meshwright release"),
    (_http_error(502), "having trouble"),
    (urllib.error.URLError(OSError(11001, "getaddrinfo failed")), "Check that this computer is online"),
    (urllib.error.URLError(TimeoutError("timed out")), "did not answer in time"),
    (TimeoutError("timed out"), "did not answer in time"),
    (urllib.error.URLError(ssl.SSLCertVerificationError("bad cert")), "secure connection"),
])
def test_each_network_failure_says_what_to_do(exc, words):
    text = U.explain_network_error(exc)
    assert words in text and U.RELEASES_PAGE in text


def test_the_request_carries_nothing_but_the_version(monkeypatch):
    seen = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return json.dumps(release()).encode()

    def fake_urlopen(request, timeout):
        seen.update(url=request.full_url, headers=dict(request.header_items()), timeout=timeout,
                    data=request.data)
        return Response()

    monkeypatch.setattr(U.urllib.request, "urlopen", fake_urlopen)
    assert U.fetch_release()["tag_name"] == "v2.1.0"
    assert seen["url"] == U.FEED_URL and seen["data"] is None
    assert seen["timeout"] <= 10
    assert {k.lower() for k in seen["headers"]} == {"user-agent", "accept"}
    assert seen["headers"]["User-agent"] == f"Meshwright/{U.__version__}"


def test_offline_is_a_message(monkeypatch):
    def offline(request, timeout):
        raise urllib.error.URLError(OSError(11001, "getaddrinfo failed"))
    monkeypatch.setattr(U.urllib.request, "urlopen", offline)
    out = U.check(force=True, kind=INSTALLER)
    assert out["success"] is False and "could not reach GitHub" in out["error"]


def test_a_garbled_answer_is_a_message(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return b"<html>not json</html>"

    monkeypatch.setattr(U.urllib.request, "urlopen", lambda request, timeout: Response())
    out = U.check(force=True, kind=INSTALLER)
    assert out["success"] is False and "could not be read" in out["error"]


def test_the_local_feed_replaces_github(monkeypatch, tmp_path):
    feed = tmp_path / "feed.json"
    feed.write_text(json.dumps(newer_release("9.0.0")), encoding="utf-8")
    monkeypatch.setenv(U.FEED_ENV, str(feed))
    monkeypatch.setattr(U.urllib.request, "urlopen", lambda *a, **k: pytest.fail("asked the network"))
    info = U.check(force=True, kind=INSTALLER)
    assert info["latest"] == "9.0.0" and info["newer"] and info["can_update"]


# ================================================================ fingerprints
def test_digest_parsing():
    good = "sha256:" + "AB" * 32
    assert U.parse_digest(good) == "ab" * 32
    for bad in (None, "", "sha256:", "sha1:" + "ab" * 20, "sha256:" + "zz" * 32, "ab" * 32, 5):
        assert U.parse_digest(bad) is None


def test_a_matching_file_is_accepted(tmp_path):
    f = tmp_path / "Meshwright-Setup-2.2.0.exe"
    f.write_bytes(b"installer bytes")
    digest = hashlib.sha256(b"installer bytes").hexdigest()
    assert U.verify_file(str(f), digest) == (True, "")
    assert U.verify_file(str(f), "sha256:" + digest.upper()) == (True, "")
    assert f.exists()


def test_a_mismatched_file_is_refused_and_deleted(tmp_path):
    f = tmp_path / "Meshwright-Setup-2.2.0.exe"
    f.write_bytes(b"tampered")
    ok, why = U.verify_file(str(f), hashlib.sha256(b"original").hexdigest())
    assert not ok and "does not match" in why and "deleted" in why
    assert not f.exists()


@pytest.mark.parametrize("missing", [None, "", "sha256:short"])
def test_a_file_without_a_published_digest_is_refused_and_deleted(tmp_path, missing):
    f = tmp_path / "Meshwright-Setup-2.2.0.exe"
    f.write_bytes(b"anything")
    ok, why = U.verify_file(str(f), missing)
    assert not ok and "fingerprint" in why
    assert not f.exists()


def _local_asset(tmp_path, monkeypatch, payload=b"x" * 600_000, digest=None, name="Meshwright-Setup-9.0.0.exe"):
    """An asset served from a file beside a local feed."""
    (tmp_path / "files").mkdir(exist_ok=True)
    (tmp_path / "files" / name).write_bytes(payload)
    feed = tmp_path / "feed.json"
    feed.write_text("{}", encoding="utf-8")
    monkeypatch.setenv(U.FEED_ENV, str(feed))
    return {"name": name, "url": f"files/{name}", "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest() if digest is None else digest}


def test_a_download_is_checked_as_it_arrives(tmp_path, monkeypatch):
    asset = _local_asset(tmp_path, monkeypatch)
    seen = []
    path = U.download(asset, str(tmp_path / "dl"), progress=lambda got, total: seen.append((got, total)))
    assert os.path.basename(path) == asset["name"] and os.path.getsize(path) == 600_000
    assert seen[-1] == (600_000, 600_000) and len(seen) > 1
    assert not os.path.exists(path + ".part")


def test_a_download_that_does_not_match_leaves_nothing(tmp_path, monkeypatch):
    asset = _local_asset(tmp_path, monkeypatch, digest="00" * 32)
    with pytest.raises(U.UpdateError, match="does not match"):
        U.download(asset, str(tmp_path / "dl"))
    assert os.listdir(tmp_path / "dl") == []


def test_no_published_digest_means_no_download(tmp_path, monkeypatch):
    asset = _local_asset(tmp_path, monkeypatch)
    asset["sha256"] = None
    with pytest.raises(U.UpdateError, match="fingerprint"):
        U.download(asset, str(tmp_path / "dl"))
    assert not (tmp_path / "dl").exists()


def test_a_download_can_be_cancelled(tmp_path, monkeypatch):
    asset = _local_asset(tmp_path, monkeypatch)
    with pytest.raises(U.UpdateError, match="cancelled"):
        U.download(asset, str(tmp_path / "dl"), cancelled=lambda: True)
    assert os.listdir(tmp_path / "dl") == []


def test_only_meshwrights_release_downloads_are_fetched(tmp_path):
    asset = {"name": "Meshwright-Setup-9.0.0.exe", "url": "https://example.com/Meshwright-Setup-9.0.0.exe",
             "size": 10, "sha256": "ab" * 32}
    with pytest.raises(U.UpdateError, match="not Meshwright's own release page"):
        U.download(asset, str(tmp_path / "dl"))
    asset["url"] = r"C:\Windows\notepad.exe"                    # local paths only with a local test feed
    with pytest.raises(U.UpdateError):
        U.download(asset, str(tmp_path / "dl"))


# A backslash only separates folders on Windows; elsewhere "..\\x.exe" is one odd file name.
@pytest.mark.parametrize("name", ["../Meshwright-Setup.exe",
                                  pytest.param(r"..\Meshwright-Setup.exe",
                                               marks=pytest.mark.skipif(os.name != "nt", reason="a backslash is a folder mark only on Windows"))])
def test_a_name_with_a_folder_in_it_is_refused(tmp_path, name):
    asset = {"name": name, "url": U.DOWNLOAD_PREFIX + "x", "size": 1, "sha256": "ab" * 32}
    with pytest.raises(U.UpdateError, match="file name"):
        U.download(asset, str(tmp_path / "dl"))


# ================================================================ which kind of copy
def test_install_kind_installer_and_portable(tmp_path):
    folder = tmp_path / "Programs" / "Meshwright"
    folder.mkdir(parents=True)
    exe = folder / "Meshwright.exe"
    exe.write_bytes(b"MZ")
    assert U.install_kind(frozen=True, exe=str(exe))["kind"] == "portable"
    (folder / "unins000.exe").write_bytes(b"MZ")
    got = U.install_kind(frozen=True, exe=str(exe))
    assert got == {"kind": "installer", "root": str(folder), "exe": str(exe)}


def test_install_kind_from_source(tmp_path):
    root = tmp_path / "Meshwright-main"
    root.mkdir()
    assert U.install_kind(root=str(root), frozen=False)["kind"] == "other"
    (root / "install.ps1").write_text("#")
    (root / "start.bat").write_text("@echo off")
    (root / ".venv" / "Scripts").mkdir(parents=True)
    assert U.install_kind(root=str(root), frozen=False)["kind"] == "other"     # no environment yet
    (root / ".venv" / "Scripts" / "python.exe").write_bytes(b"MZ")
    assert U.install_kind(root=str(root), frozen=False)["kind"] == "zip"
    (root / ".git").mkdir()
    assert U.install_kind(root=str(root), frozen=False)["kind"] == "git"


def test_this_checkout_is_a_git_checkout():
    assert U.install_kind(frozen=False)["kind"] == "git"


def test_the_kind_can_be_pretended_only_in_a_dry_run(monkeypatch):
    monkeypatch.setenv(U.KIND_ENV, "zip")
    assert U.install_kind(frozen=False)["kind"] == "git"
    monkeypatch.setenv(U.DRY_RUN_ENV, "1")
    assert U.install_kind(frozen=False)["kind"] == "zip"


@pytest.mark.parametrize("kind, can, words", [
    ("installer", True, "installs it"),
    ("zip", True, "puts them in place"),
    ("git", False, "This copy is a git checkout: run git pull to get version 2.2.0."),
    ("portable", False, "cannot update itself"),
    ("other", False, "cannot update itself"),
])
def test_each_kind_says_how_it_updates(kind, can, words):
    info = U.check(force=True, current="2.1.0", fetch=lambda: newer_release("2.2.0"),
                   kind={"kind": kind, "root": ROOT, "exe": sys.executable})
    assert info["newer"] and info["can_update"] is can and words in info["how"]


def test_install_scope_follows_where_it_lives(monkeypatch, tmp_path):
    # Folders under tmp_path stand in for C:\Program Files and the rest, so the same rule is
    # checked with this machine's own kind of path.
    program_files = tmp_path / "Program Files"
    monkeypatch.setenv("ProgramFiles", str(program_files))
    monkeypatch.setenv("ProgramW6432", str(program_files))
    assert U.install_scope(str(program_files / "Meshwright" / "Meshwright.exe")) == "AllUsers"
    assert U.install_scope(str(tmp_path / "Users" / "Anna" / "AppData" / "Local" / "Programs" / "Meshwright" / "Meshwright.exe")) == "CurrentUser"
    assert U.install_scope(str(tmp_path / "Program Files Extra" / "Meshwright.exe")) == "CurrentUser"


# ================================================================ settings and the daily check
def test_settings_default_and_change():
    assert U.settings_state() == {"auto_check": True, "last_check": None, "skipped_version": None}
    assert U.change_settings(auto_check=False)["auto_check"] is False
    assert U.change_settings(skip_version="v2.2.0")["skipped_version"] == "2.2.0"
    assert U.change_settings(skip_version="")["skipped_version"] is None
    assert U.settings_state()["auto_check"] is False                   # untouched by the other changes


def test_at_most_one_automatic_check_a_day():
    now = 1_800_000_000.0
    assert U.should_auto_check(now) == (True, "")
    U.record_check(now)
    assert U.should_auto_check(now + 3600) == (False, "recent")
    assert U.should_auto_check(now + 23.9 * 3600) == (False, "recent")
    assert U.should_auto_check(now + 24 * 3600) == (True, "")
    assert U.should_auto_check(now - 3600) == (True, "")             # the clock went back: do not wait on it
    U.change_settings(auto_check=False)
    assert U.should_auto_check(now + 48 * 3600) == (False, "off")


def test_an_unforced_check_does_not_ask_when_not_due():
    now = 1_800_000_000.0
    calls = []
    def fetch():
        calls.append(1)
        return newer_release()

    first = U.check(now=now, current="2.1.0", fetch=fetch, kind=INSTALLER)
    assert first["checked"] and first["newer"] and len(calls) == 1
    again = U.check(now=now + 60, current="2.1.0", fetch=fetch, kind=INSTALLER)
    assert again == {"success": True, "checked": False, "reason": "recent", "current": "2.1.0"}
    forced = U.check(force=True, now=now + 120, current="2.1.0", fetch=fetch, kind=INSTALLER)
    assert forced["newer"] and len(calls) == 2
    assert U.settings_state()["last_check"] == now + 120


def test_a_failed_check_still_counts_towards_the_day():
    """Otherwise an offline computer would ask GitHub on every start."""
    def offline():
        raise U.UpdateError("offline")
    U.check(now=1_800_000_000.0, fetch=offline, kind=INSTALLER)
    assert U.should_auto_check(1_800_000_000.0 + 60) == (False, "recent")


def test_turned_off_means_no_automatic_check():
    U.change_settings(auto_check=False)
    out = U.check(fetch=lambda: pytest.fail("asked GitHub"), kind=INSTALLER)
    assert out["checked"] is False and out["reason"] == "off"


def test_a_skipped_version_is_marked_but_a_newer_one_is_not():
    U.change_settings(skip_version="2.2.0")
    skipped = U.check(force=True, current="2.1.0", fetch=lambda: newer_release("2.2.0"), kind=INSTALLER)
    assert skipped["newer"] and skipped["skipped"]
    later = U.check(force=True, current="2.1.0", fetch=lambda: newer_release("2.3.0"), kind=INSTALLER)
    assert later["newer"] and not later["skipped"]


# ================================================================ the ZIP update: the plan
def _tree(base, files: dict):
    for rel, data in files.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())


@pytest.fixture
def install(tmp_path):
    """An installed ZIP copy (old version) and the unpacked new version beside it."""
    root, new = tmp_path / "Meshwright", tmp_path / "new"
    _tree(root, {
        "app.py": "old app", "engine/version.py": '__version__ = "2.1.0"\n', "engine/old_only.py": "old",
        "install.ps1": "old installer", "start.bat": "@echo off",
        ".venv/Scripts/python.exe": "MZ venv", ".venv/Lib/site-packages/numpy/x.py": "numpy",
        ".python/python.exe": "MZ private", "install-selftest.json": "{\"mine\": 1}",
        "install-log.txt": "old log", "my-model.stl": "a person's own model", "notes/todo.txt": "mine",
    })
    _tree(new, {
        "app.py": "new app", "engine/version.py": '__version__ = "2.2.0"\n', "engine/new_module.py": "new",
        "install.ps1": "new installer", "start.bat": "@echo off", "ui/js/new.js": "//",
        # Things a release must never be allowed to overwrite, should one ever carry them:
        ".venv/Scripts/python.exe": "EVIL", ".VENV/pyvenv.cfg": "EVIL", ".python/python.exe": "EVIL",
        "install-selftest.json": "EVIL", "install-log.txt": "EVIL", ".git/config": "EVIL",
        "engine/__pycache__/app.cpython-312.pyc": "EVIL", "engine/stale.pyc": "EVIL",
    })
    return root, new


def test_the_plan_never_touches_the_environment_or_the_persons_files(install):
    root, new = install
    plan = H.build_plan(str(new), str(root))
    assert sorted(plan) == ["app.py", "engine/new_module.py", "engine/version.py", "install.ps1", "start.bat",
                    "ui/js/new.js"]


@pytest.mark.parametrize("rel, protected", [
    (".venv/Scripts/python.exe", True), (".Python/python.exe", True), ("venv/x", True),
    ("install-selftest.json", True), ("Install-Log.txt", True), ("update-log.txt", True),
    ("node_modules/three/x.js", True), (".git/HEAD", True), ("engine/__pycache__/a.pyc", True),
    ("x.pyc", True), ("", True),
    ("docs/install-selftest.json", False), ("engine/venv.py", False), ("app.py", False),
    ("scripts/Run-SetupUpdate.ps1", False),
])
def test_what_is_protected(rel, protected):
    assert H.is_protected(rel) is protected


def test_a_file_where_a_folder_is_stops_before_anything_changes(install):
    root, new = install
    (new / "notes").write_text("a file where the person has a folder")
    with pytest.raises(H.UpdateFailed, match="folder"):
        H.build_plan(str(new), str(root))


def test_applying_the_plan_changes_only_the_release_files(install, tmp_path):
    root, new = install
    keep = {p: (root / p).read_bytes() for p in (".venv/Scripts/python.exe", ".venv/Lib/site-packages/numpy/x.py",
                                                  ".python/python.exe", "install-selftest.json", "install-log.txt",
                                                  "my-model.stl", "notes/todo.txt", "engine/old_only.py")}
    out = H.run({"root": str(root), "new_dir": str(new), "backup_dir": str(tmp_path / "backup"),
                 "version": "2.2.0", "from_version": "2.1.0", "log": str(tmp_path / "update-log.txt"),
                 "result": str(tmp_path / "result.json")},
                package_step=lambda root, log: None, restart=lambda root, log: None, wait=lambda pid: True)
    assert out["ok"], out
    assert (root / "app.py").read_text() == "new app"
    assert (root / "engine" / "new_module.py").read_text() == "new"
    assert (root / "ui" / "js" / "new.js").exists()
    for p, data in keep.items():
        assert (root / p).read_bytes() == data, p                  # untouched, byte for byte
    assert not (root / ".git").exists() and not (root / "engine" / "__pycache__").exists()
    assert not (tmp_path / "backup").exists() and not new.exists()  # tidied after success
    assert json.loads((tmp_path / "result.json").read_text())["ok"] is True
    assert "Update finished" in (tmp_path / "update-log.txt").read_text()


# ================================================================ the ZIP update: rolling back
def _snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_a_failed_package_step_puts_every_file_back(install, tmp_path):
    root, new = install
    before = _snapshot(root)
    restarted = []
    calls = []

    def package_step(root, log):
        calls.append(_snapshot(Path(root)) == before)
        if len(calls) == 1:
            raise H.UpdateFailed("pip could not reach pypi.org")

    out = H.run({"root": str(root), "new_dir": str(new), "backup_dir": str(tmp_path / "backup"),
                 "version": "2.2.0", "from_version": "2.1.0", "log": str(tmp_path / "update-log.txt"),
                 "result": str(tmp_path / "result.json")},
                package_step=package_step, restart=lambda root, log: restarted.append(root),
                wait=lambda pid: True)
    assert out["ok"] is False and out["rolled_back"] is True
    assert "pip could not reach pypi.org" in out["message"] and "Meshwright was put back to 2.1.0" in out["message"]
    # The packages are checked again with the OLD files in place, since .venv is not in the backup.
    assert calls == [False, True]
    assert _snapshot(root) == before                       # exactly as it was, new files and folders gone
    assert not (root / "ui").exists()
    assert restarted == [str(root)]                        # the old version comes back up
    saved = json.loads((tmp_path / "result.json").read_text())
    assert saved["ok"] is False and saved["version"] == "2.2.0"
    log = (tmp_path / "update-log.txt").read_text()
    assert "FAILED" in log and "Rolled back" in log


def test_packages_that_cannot_be_put_right_are_admitted(install, tmp_path):
    root, new = install

    def package_step(root, log):
        raise H.UpdateFailed("pip could not reach pypi.org")

    out = H.run({"root": str(root), "new_dir": str(new), "backup_dir": str(tmp_path / "backup"),
                 "version": "2.2.0", "from_version": "2.1.0", "result": str(tmp_path / "result.json")},
                package_step=package_step, restart=lambda root, log: None, wait=lambda pid: True)
    assert out["ok"] is False
    assert "packages may not match" in out["message"] and "install.bat" in out["message"]
    assert "Meshwright was put back" not in out["message"]


def test_a_failure_half_way_through_copying_is_rolled_back(install, tmp_path, monkeypatch):
    root, new = install
    before = _snapshot(root)
    real, calls = H._replace_file, []

    def flaky(src, target, attempts=5):
        calls.append(target)
        if len(calls) == 3:
            raise PermissionError(13, "The process cannot access the file", target)
        return real(src, target, attempts)

    monkeypatch.setattr(H, "_replace_file", flaky)
    out = H.run({"root": str(root), "new_dir": str(new), "backup_dir": str(tmp_path / "backup"),
                 "version": "2.2.0", "from_version": "2.1.0", "log": str(tmp_path / "log.txt")},
                package_step=lambda root, log: pytest.fail("must not get this far"),
                restart=lambda root, log: None, wait=lambda pid: True)
    assert out["ok"] is False and "PermissionError" in out["message"]
    assert _snapshot(root) == before


def test_nothing_changes_if_meshwright_does_not_close(install, tmp_path):
    root, new = install
    before = _snapshot(root)
    restarted = []
    out = H.run({"root": str(root), "new_dir": str(new), "backup_dir": str(tmp_path / "backup"),
                 "version": "2.2.0", "from_version": "2.1.0", "pid": 4242},
                package_step=lambda root, log: pytest.fail("no"), restart=lambda root, log: restarted.append(1),
                wait=lambda pid: False)
    assert out["ok"] is False and "did not close" in out["message"]
    assert _snapshot(root) == before and restarted == []   # it is still open: no second copy


def test_waiting_for_a_process_that_has_ended():
    done = subprocess.run([sys.executable, "-c", "pass"], check=True)
    assert done.returncode == 0
    assert H.wait_for_exit(0) is True
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert H.wait_for_exit(proc.pid, timeout_s=5) is True


# ================================================================ unpacking the source ZIP
def _source_zip(path, version="2.2.0", prefix="Meshwright-2.2.0/", extra=None):
    files = {"app.py": "", "install.ps1": "", "start.bat": "", "engine/version.py": f'__version__ = "{version}"\n',
             **(extra or {})}
    with zipfile.ZipFile(path, "w") as z:
        for rel, data in files.items():
            z.writestr(prefix + rel, data)
    return path


def test_the_source_zip_is_unpacked_with_or_without_a_top_folder(tmp_path):
    top = U.unpack_source(str(_source_zip(tmp_path / "a.zip")), str(tmp_path / "w1"), "2.2.0")
    assert os.path.basename(top) == "Meshwright-2.2.0" and os.path.isfile(os.path.join(top, "app.py"))
    flat = U.unpack_source(str(_source_zip(tmp_path / "b.zip", prefix="")), str(tmp_path / "w2"), "v2.2.0")
    assert os.path.isfile(os.path.join(flat, "engine", "version.py"))


def test_a_source_zip_of_another_version_is_refused(tmp_path):
    with pytest.raises(U.UpdateError, match="say they are version 2.1.9"):
        U.unpack_source(str(_source_zip(tmp_path / "a.zip", version="2.1.9")), str(tmp_path / "w"), "2.2.0")


def test_an_incomplete_source_zip_is_refused(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        z.writestr("Meshwright/app.py", "")
    with pytest.raises(U.UpdateError, match="not a complete Meshwright"):
        U.unpack_source(str(tmp_path / "a.zip"), str(tmp_path / "w"), "2.2.0")


def test_a_source_zip_that_climbs_out_is_refused(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as z:
        z.writestr("../evil.py", "")
    with pytest.raises(U.UpdateError, match="unsafe name"):
        U.unpack_source(str(tmp_path / "a.zip"), str(tmp_path / "w"), "2.2.0")


# ================================================================ the manager
def _wait_for(manager, states, seconds=20):
    deadline = time.time() + seconds
    while time.time() < deadline:
        st = manager.status()
        if st["state"] in states:
            return st
        time.sleep(0.05)
    pytest.fail(f"still {manager.status()}")


def _feed(tmp_path, monkeypatch, version, kind_asset, payload, digest=True):
    files = tmp_path / "files"
    files.mkdir(exist_ok=True)
    name = (U.setup_asset_name if kind_asset == "setup" else U.source_asset_name)(version)
    (files / name).write_bytes(payload)
    data = newer_release(version)
    data["assets"] = [{"name": name, "size": len(payload), "browser_download_url": f"files/{name}",
                       "digest": f"sha256:{hashlib.sha256(payload).hexdigest()}" if digest else None}]
    feed = tmp_path / "feed.json"
    feed.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv(U.FEED_ENV, str(feed))
    monkeypatch.setattr(U.urllib.request, "urlopen", lambda *a, **k: pytest.fail("asked the network"))


def _no_handover(monkeypatch):
    for name in ("launch_installer_update", "launch_zip_update"):
        monkeypatch.setattr(U, name, lambda *a, **k: pytest.fail("started a helper"))


def test_an_update_is_refused_while_a_batch_runs(tmp_path, monkeypatch):
    _feed(tmp_path, monkeypatch, "9.0.0", "setup", b"MZ" * 100)
    m = U.UpdateManager(busy=lambda: "A batch fix is running.", kind=INSTALLER, current="2.1.0")
    out = m.start()
    assert out == {"success": False, "error": "A batch fix is running."}
    assert m.status()["state"] == "idle"


def test_an_open_model_is_asked_about_first(tmp_path, monkeypatch):
    _feed(tmp_path, monkeypatch, "9.0.0", "setup", b"MZ" * 100)
    _no_handover(monkeypatch)
    monkeypatch.setenv(U.DRY_RUN_ENV, "1")
    m = U.UpdateManager(has_model=lambda: True, kind=INSTALLER, current="2.1.0")
    ask = m.start()
    assert ask["needs_confirm"] and "kept as it is" in ask["message"] and "undo history" in ask["message"]
    assert m.status()["state"] == "idle"
    assert m.start(confirmed=True)["started"]
    assert _wait_for(m, ("ready", "failed"))["state"] == "ready"


def test_a_model_opened_during_the_download_is_not_closed_unasked(tmp_path, monkeypatch):
    _feed(tmp_path, monkeypatch, "9.0.0", "setup", b"MZ" * 1000)
    _no_handover(monkeypatch)
    quits = []
    model = {"open": False}
    m = U.UpdateManager(has_model=lambda: model["open"], kind=INSTALLER,
                        quit_app=lambda: quits.append(1), current="2.1.0")
    real_verify = U.verify_file

    def verify_after_opening(*a, **k):
        model["open"] = True                 # the person opened a model while it downloaded
        return real_verify(*a, **k)

    monkeypatch.setattr(U, "verify_file", verify_after_opening)
    assert m.start()["started"]
    st = _wait_for(m, ("failed", "cancelled", "closing", "ready"))
    assert st["state"] == "cancelled", st
    assert "a model was opened" in st["message"].lower() and "asks before it closes" in st["message"]
    assert quits == []
    ask = m.start()                          # Try again now asks first
    assert ask.get("needs_confirm")


def test_two_starts_at_once_begin_one_update(tmp_path, monkeypatch):
    _feed(tmp_path, monkeypatch, "9.0.0", "setup", b"MZ" * 1000)
    _no_handover(monkeypatch)
    monkeypatch.setenv(U.DRY_RUN_ENV, "1")
    gate = threading.Event()
    m = U.UpdateManager(kind=INSTALLER, current="2.1.0")
    real_busy = m._busy
    m._busy = lambda: (gate.wait(2), real_busy())[1]     # hold the first call inside start()
    results = []
    threads = [threading.Thread(target=lambda: results.append(m.start())) for _ in range(2)]
    for t in threads:
        t.start()
    time.sleep(0.2)
    gate.set()
    for t in threads:
        t.join(5)
    assert sorted(bool(r.get("started")) for r in results) == [False, True], results
    assert any(r.get("already") for r in results)
    assert _wait_for(m, ("ready", "failed"))["state"] == "ready"


def test_a_plan_that_cannot_be_made_says_why_in_plain_words(tmp_path, monkeypatch, install):
    root, _ = install
    _feed(tmp_path, monkeypatch, "9.0.0", "source", _source_zip(tmp_path / "src.zip", version="9.0.0").read_bytes())
    _no_handover(monkeypatch)

    def refuse(new_dir, where):
        raise H.UpdateFailed("A folder is in the way of engine/x.py.")

    monkeypatch.setattr(U.update_helper, "build_plan", refuse)
    m = U.UpdateManager(kind={"kind": "zip", "root": str(root), "exe": sys.executable}, current="2.1.0")
    m.start()
    st = _wait_for(m, ("failed", "ready", "closing"))
    assert st["state"] == "failed" and st["message"] == "A folder is in the way of engine/x.py."
    assert "unexpectedly" not in st["message"]


def test_a_git_checkout_is_only_told(tmp_path, monkeypatch):
    _feed(tmp_path, monkeypatch, "9.0.0", "source", b"PK")
    m = U.UpdateManager(kind={"kind": "git", "root": ROOT, "exe": sys.executable}, current="2.1.0")
    out = m.start()
    assert out["success"] is False and out["error"] == "This copy is a git checkout: run git pull to get version 9.0.0."


def test_a_zip_copy_without_the_source_asset_points_to_the_page(tmp_path, monkeypatch):
    _feed(tmp_path, monkeypatch, "9.0.0", "setup", b"MZ")          # only the Setup.exe was attached
    m = U.UpdateManager(kind={"kind": "zip", "root": str(tmp_path), "exe": sys.executable}, current="2.1.0")
    out = m.start()
    assert out["success"] is False and "Meshwright-9.0.0-source.zip" in out["error"]
    assert out["page"].startswith(U.PAGE_PREFIX)


def test_an_asset_without_a_digest_is_never_downloaded(tmp_path, monkeypatch):
    _feed(tmp_path, monkeypatch, "9.0.0", "setup", b"MZ", digest=False)
    m = U.UpdateManager(kind=INSTALLER, current="2.1.0")
    out = m.start()
    assert out["success"] is False and "fingerprint" in out["error"]
    assert m.status()["state"] == "idle"


def test_the_latest_version_is_not_updated_to_itself(tmp_path, monkeypatch):
    _feed(tmp_path, monkeypatch, "2.1.0", "setup", b"MZ")
    out = U.UpdateManager(kind=INSTALLER, current="2.1.0").start()
    assert out["success"] is False and "already the latest" in out["error"]


def test_installer_update_hands_over_and_closes(tmp_path, monkeypatch):
    payload = b"MZ" + os.urandom(300_000)
    _feed(tmp_path, monkeypatch, "9.0.0", "setup", payload)
    handed, quits = [], []
    monkeypatch.setattr(U, "launch_installer_update",
                        lambda path, version, exe, pid, work: handed.append((path, version, exe, pid)) or {"log": "L"})
    monkeypatch.setattr(U.time, "sleep", lambda s: None)
    m = U.UpdateManager(kind=INSTALLER, quit_app=lambda: quits.append(1), current="2.1.0")
    assert m.start()["started"]
    st = _wait_for(m, ("closing", "failed"))
    assert st["state"] == "closing", st
    deadline = time.time() + 5
    while not quits and time.time() < deadline:
        time.sleep(0.02)
    assert quits == [1]
    path, version, exe, pid = handed[0]
    assert version == "9.0.0" and exe == INSTALLER["exe"] and pid == os.getpid()
    with open(path, "rb") as fh:
        assert fh.read() == payload                         # the verified file is what gets run


def test_meshwright_stays_open_if_the_helper_dies_at_once(tmp_path, monkeypatch):
    """A policy that blocks scripts must not leave the person with no Meshwright and no update."""
    _feed(tmp_path, monkeypatch, "9.0.0", "setup", b"MZ" * 1000)

    class Dead:
        returncode = 1

        def poll(self):
            return 1

    monkeypatch.setattr(U, "launch_installer_update", lambda *a: {"log": "L", "process": Dead()})
    monkeypatch.setattr(U.time, "sleep", lambda s: None)
    quits = []
    m = U.UpdateManager(kind=INSTALLER, quit_app=lambda: quits.append(1), current="2.1.0")
    m.start()
    st = _wait_for(m, ("failed",))
    assert "stopped straight away (code 1)" in st["message"] and "stays open" in st["message"]
    assert quits == []


def test_a_tampered_download_fails_with_a_reason(tmp_path, monkeypatch):
    _feed(tmp_path, monkeypatch, "9.0.0", "setup", b"MZ" * 1000)
    (tmp_path / "files" / "Meshwright-Setup-9.0.0.exe").write_bytes(b"XX" * 1000)    # changed after publishing
    _no_handover(monkeypatch)
    m = U.UpdateManager(kind=INSTALLER, current="2.1.0")
    m.start()
    st = _wait_for(m, ("failed", "closing", "ready"))
    assert st["state"] == "failed" and "does not match" in st["message"]
    assert not os.path.exists(U.work_dir("9.0.0"))


def test_zip_dry_run_downloads_verifies_and_plans_but_changes_nothing(tmp_path, monkeypatch, install):
    root, _ = install
    before = _snapshot(root)
    _feed(tmp_path, monkeypatch, "9.0.0", "source", _source_zip(tmp_path / "src.zip", version="9.0.0").read_bytes())
    monkeypatch.setenv(U.DRY_RUN_ENV, "1")
    _no_handover(monkeypatch)
    quits = []
    m = U.UpdateManager(kind={"kind": "zip", "root": str(root), "exe": sys.executable},
                        quit_app=lambda: quits.append(1), current="2.1.0")
    assert m.start()["started"]
    st = _wait_for(m, ("ready", "failed"))
    assert st["state"] == "ready" and "Dry run" in st["message"], st
    assert quits == [] and _snapshot(root) == before


def test_the_zip_hand_over_writes_a_plan_and_starts_the_helper_outside_the_folder(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(U, "_spawn", lambda cmd, flags, cwd: started.append((cmd, flags, cwd)))
    root, work, new = tmp_path / "Meshwright", tmp_path / "work", tmp_path / "work" / "new"
    root.mkdir()
    new.mkdir(parents=True)
    out = U.launch_zip_update(str(new), str(root), "9.0.0", 4242, str(work))
    cmd, flags, cwd = started[0]
    assert cmd[1:4] == ["-I", "-X", "utf8"] and cmd[4] == str(work / "update_helper.py") and cwd == str(work)
    if os.name == "nt":                     # the flags are Windows's; elsewhere there are none to set
        assert flags & subprocess.CREATE_NEW_CONSOLE
    with open(H.__file__, "rb") as fh:
        assert (work / "update_helper.py").read_bytes() == fh.read()
    plan = json.loads((work / "plan.json").read_text(encoding="utf-8"))
    assert plan["pid"] == 4242 and plan["root"] == str(root) and plan["new_dir"] == str(new)
    assert plan["log"] == out["log"] == str(root / "update-log.txt")
    assert plan["result"] == U.outcome_path() and plan["package"] and plan["relaunch"]
    assert ".venv" not in os.path.dirname(cmd[0]).lower().split(os.sep)


def test_the_installer_hand_over_runs_the_script_from_a_temporary_copy(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(U, "_spawn", lambda cmd, flags, cwd: started.append((cmd, flags, cwd)))
    work = tmp_path / "work"
    work.mkdir()
    U.launch_installer_update(str(work / "Meshwright-Setup-9.0.0.exe"), "9.0.0", INSTALLER["exe"], 4242, str(work))
    cmd, flags, _ = started[0]
    args = dict(itertools.pairwise(cmd))                   # each switch -> the value after it
    assert cmd[0].lower().endswith("powershell.exe") and args["-File"] == str(work / "Run-SetupUpdate.ps1")
    assert args["-AppPid"] == "4242" and args["-Scope"] == "CurrentUser" and args["-Version"] == "9.0.0"
    assert args["-Exe"] == INSTALLER["exe"] and args["-Result"] == U.outcome_path()
    if os.name == "nt":
        assert flags & subprocess.CREATE_NO_WINDOW


# ================================================================ after the restart
def test_the_outcome_is_told_once(tmp_path):
    with open(U.outcome_path(), "w", encoding="utf-8-sig") as fh:           # PowerShell writes a BOM
        json.dump({"ok": True, "version": "2.2.0", "message": "Meshwright was updated to 2.2.0."}, fh)
    assert U.take_outcome(current="2.2.0")["ok"] is True
    assert U.take_outcome(current="2.2.0") is None


def test_an_update_that_did_not_take_says_so(tmp_path):
    with open(U.outcome_path(), "w", encoding="utf-8") as fh:
        json.dump({"ok": True, "version": "2.2.0", "message": "Meshwright was updated to 2.2.0."}, fh)
    got = U.take_outcome(current="2.1.0")
    assert got["ok"] is False and "still Meshwright 2.1.0" in got["message"]


def test_closing_to_update_keeps_the_model_for_recovery(tmp_path, monkeypatch):
    from engine import session_store as SS
    from engine.service import MeshService
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    svc = MeshService(autosave=True)
    svc.load_demo()
    svc.close(keep_recovery=True)
    found = SS.restorable_runs()
    assert len(found) == 1 and found[0]["reason"] == "update"
    assert SS.tabs_to_restore(found[0]), "its tab is there to come back"
    SS.SessionStore.discard(found[0]["session"])
    assert SS.find_runs() == []
    plain = MeshService(autosave=True)
    plain.load_demo()
    plain.close()
    assert SS.find_runs() == []                                  # closed on purpose: nothing left


# ================================================================ the installer helper script
@pytest.mark.skipif(sys.platform != "win32" or not os.path.exists(POWERSHELL), reason="Windows PowerShell")
@pytest.mark.parametrize("code, ok, words", [(0, True, "updated to 9.0.0"), (2, False, "cancelled"),
                                             (4, False, "stopped (code 4)"),
                                             # 8: Setup refused and installed nothing until Windows restarts
                                             (8, False, "Windows must restart before the update"),
                                             (7, False, "could not get ready to install")])
def test_the_installer_helper_runs_setup_quietly_and_reports(tmp_path, code, ok, words):
    """A stand-in "installer" (a .bat that records its arguments) - no real installer runs."""
    fake = tmp_path / "Meshwright-Setup-9.0.0.bat"
    fake.write_text(f'@echo %* > "{tmp_path / "args.txt"}"\r\n@exit /b {code}\r\n', encoding="ascii")
    result, log = tmp_path / "result.json", tmp_path / "update log.txt"
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                           os.path.join(ROOT, "scripts", "Run-SetupUpdate.ps1"),
                           "-AppPid", "0", "-Installer", str(fake), "-Exe", str(tmp_path / "missing.exe"),
                           "-Scope", "CurrentUser", "-Version", "9.0.0", "-FromVersion", "2.2.0",
                           "-Log", str(log), "-SetupLog", str(tmp_path / "setup log.txt"), "-Result", str(result)],
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    outcome = json.loads(result.read_text(encoding="utf-8-sig"))
    assert outcome["ok"] is ok and words in outcome["message"] and outcome["code"] == code
    args = (tmp_path / "args.txt").read_text()
    assert "/SILENT" in args and "/CURRENTUSER" in args and "/CLOSEAPPLICATIONS" in args and "/NORESTART" in args
    assert f'/LOG="{tmp_path / "setup log.txt"}"' in args
    assert not fake.exists()                                   # the downloaded installer is not left behind
    assert "Not restarting" in log.read_text(encoding="utf-8-sig")
