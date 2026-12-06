"""
The installer's checks of the computer, on computers that lack something.

This machine has everything, so each test replaces one probe in scripts/Prerequisites.ps1
with a fake and looks at what the installer would decide and say: install it, stop with
instructions, or carry on. The fixes themselves only download and run installers that
carry Microsoft's signature, or a Python whose SHA-256 is pinned; both checks are tested
here without running anything that was downloaded.
"""
import hashlib
import json
import os
import subprocess
import sys
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREREQ = os.path.join(ROOT, "scripts", "Prerequisites.ps1")
FIND_PYTHON = os.path.join(ROOT, "scripts", "Find-Python.ps1")
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                          "System32", "WindowsPowerShell", "v1.0", "powershell.exe")

pytestmark = pytest.mark.skipif(sys.platform != "win32" or not os.path.exists(POWERSHELL),
                                reason="the installer is Windows PowerShell")

# A healthy computer; each test breaks one thing.
HEALTHY = {
    "Get-MWOSInfo": "[pscustomobject]@{ Name='Windows 11 Pro'; Major=10; Build=22631; Is64Bit=$true; Arch='AMD64' }",
    "Get-MWFreeGB": "param($p) 50",
    "Get-MWLongPathsEnabled": "$false",
    "Test-MWInternet": "$null",
    "Get-MWVCRuntime": "[Version]'14.42.34433.0'",
    "Get-MWWebView2Version": "'131.0.2903.70'",
    "Get-MWDotNetRelease": "533320",
}
GOOD_ROOT = r"C:\Meshwright"


def run_ps(body: str, tmp_path, fakes=None) -> dict | list:
    """Dot-source the scripts, swap in the fakes, run body; body must print JSON last."""
    script = [f". '{FIND_PYTHON}'", f". '{PREREQ}'"]
    for name, code in {**HEALTHY, **(fakes or {})}.items():
        script.append(f"function {name} {{ {code} }}")
    script.append(body)
    path = tmp_path / "case.ps1"
    path.write_text("\n".join(script), encoding="utf-8-sig")     # 5.1 needs the BOM for UTF-8
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                           "-File", str(path)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=180, check=False)
    assert done.returncode == 0, done.stderr or done.stdout
    return json.loads(done.stdout.strip().splitlines()[-1])


def findings(tmp_path, root=GOOD_ROOT, extra="", **fakes) -> dict:
    out = run_ps(f"$f = @(Get-MWPrerequisites -Root '{root}' {extra}); "
                 "ConvertTo-Json -InputObject $f -Depth 4 -Compress", tmp_path,
                 {k.replace("_", "-"): v for k, v in fakes.items()})
    return {f["Name"]: f for f in out}


def test_a_healthy_computer_passes_every_check(tmp_path):
    got = findings(tmp_path)
    assert {f["Status"] for f in got.values()} == {"ok"}, got
    assert set(got) == {"Windows", "Free disk space", "Folder", "Internet", "Microsoft Visual C++ Runtime",
                        "Microsoft Edge WebView2", ".NET Framework 4.7.2 or newer"}


def test_a_missing_or_old_visual_cpp_runtime_is_installed_not_reported(tmp_path):
    missing = findings(tmp_path, Get_MWVCRuntime="$null")["Microsoft Visual C++ Runtime"]
    assert (missing["Status"], missing["Fix"], missing["Detail"]) == ("fix", "vcredist", "missing")
    old = findings(tmp_path, Get_MWVCRuntime="[Version]'14.29.30139.0'")["Microsoft Visual C++ Runtime"]
    assert old["Status"] == "fix" and "too old" in old["Detail"]


def test_missing_webview2_is_installed(tmp_path):
    got = findings(tmp_path, Get_MWWebView2Version="$null")["Microsoft Edge WebView2"]
    assert (got["Status"], got["Fix"]) == ("fix", "webview2")


@pytest.mark.parametrize("os_info, words", [
    ("[pscustomobject]@{ Name='Windows 10 Home'; Major=10; Build=19045; Is64Bit=$false; Arch='x86' }", "32-bit"),
    ("[pscustomobject]@{ Name='Windows 8.1'; Major=6; Build=9600; Is64Bit=$true; Arch='AMD64' }", "Windows 10 or Windows 11"),
    ("[pscustomobject]@{ Name='Windows 10 Pro'; Major=10; Build=19045; Is64Bit=$true; Arch='ARM64' }", "Windows 11 on ARM can"),
])
def test_windows_that_cannot_run_it_stops_with_the_reason(tmp_path, os_info, words):
    got = findings(tmp_path, Get_MWOSInfo=os_info)["Windows"]
    assert got["Status"] == "stop" and words in " ".join(got["Lines"])


def test_windows_11_on_arm_is_fine(tmp_path):
    arm = "[pscustomobject]@{ Name='Windows 11 Pro'; Major=10; Build=26100; Is64Bit=$true; Arch='ARM64' }"
    assert findings(tmp_path, Get_MWOSInfo=arm)["Windows"]["Status"] == "ok"


def test_disk_space(tmp_path):
    full = findings(tmp_path, Get_MWFreeGB="param($p) 1.2")["Free disk space"]
    assert full["Status"] == "stop" and "Recycle Bin" in " ".join(full["Lines"])
    assert findings(tmp_path, Get_MWFreeGB="param($p) 3.1")["Free disk space"]["Status"] == "warn"
    assert findings(tmp_path, Get_MWFreeGB="param($p) $null")["Free disk space"]["Status"] == "ok"


def test_no_internet_stops_a_first_install_but_not_a_repeat(tmp_path):
    offline = {"Test_MWInternet": "'The remote name could not be resolved'"}
    first = findings(tmp_path, **offline)["Internet"]
    assert first["Status"] == "stop" and "could not be resolved" in " ".join(first["Lines"])
    assert findings(tmp_path, extra="-HaveEnv", **offline)["Internet"]["Status"] == "warn"


def test_an_old_dotnet_stops_with_the_download_link(tmp_path):
    got = findings(tmp_path, Get_MWDotNetRelease="394802")[".NET Framework 4.7.2 or newer"]
    assert got["Status"] == "stop" and "dotnet.microsoft.com" in " ".join(got["Lines"])


@pytest.mark.parametrize("root, status, words", [
    (r"C:\Users\Anna\AppData\Local\Temp\Temp1_Meshwright-main.zip\Meshwright-main", "stop", "Extract All"),
    (r"C:\Users\Anna\OneDrive\Documents\Meshwright", "warn", "OneDrive"),
    (r"C:\Users\Anna\OneDrive - Contoso\Meshwright", "warn", "OneDrive"),
    ("C:\\" + "\\".join(["a-rather-long-folder-name"] * 5), "stop", "260 characters"),
    (r"C:\Users\Anna\Downloads\Meshwright-main\Meshwright-main", "ok", ""),
])
def test_folder_problems(tmp_path, root, status, words):
    got = findings(tmp_path, root=root)["Folder"]
    assert got["Status"] == status and words in " ".join(got["Lines"]), got


def test_a_long_path_is_fine_once_windows_allows_long_paths(tmp_path):
    root = "C:\\" + "\\".join(["a-rather-long-folder-name"] * 5)
    assert findings(tmp_path, root=root, Get_MWLongPathsEnabled="$true")["Folder"]["Status"] == "ok"


def test_only_a_microsoft_signed_file_counts_as_microsofts(tmp_path):
    unsigned = tmp_path / "vc_redist.x64.exe"
    unsigned.write_bytes(b"MZ" + b"\0" * 2000)
    out = run_ps(f"ConvertTo-Json @((Test-MWSignedBy '{POWERSHELL}' 'Microsoft Corporation'), "
                 f"(Test-MWSignedBy '{unsigned}' 'Microsoft Corporation'), "
                 f"(Test-MWSignedBy '{POWERSHELL}' 'Python Software Foundation')) -Compress", tmp_path)
    assert out == [True, False, False]


def _fake_python_package(path, files):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("python.nuspec", "<package/>")
        for name, data in files.items():
            z.writestr(name, data)
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def test_meshwrights_python_is_unpacked_only_when_its_hash_matches(tmp_path):
    package = tmp_path / "python.zip"
    digest = _fake_python_package(package, {"tools/python.exe": b"MZ", "tools/Lib/os.py": b"#",
                                            "tools/Lib/site-packages/a%20b.txt": b"x"})
    root = tmp_path / "Meshwright"
    root.mkdir()
    fetch = f"function Save-MWDownload {{ param($Url, $OutFile) Copy-Item '{package}' $OutFile; return $null }}"

    wrong = run_ps(fetch + f"\n$r = Install-MWPrivatePython -Root '{root}'; ConvertTo-Json @{{e=$r.Error}} -Compress",
                   tmp_path)
    assert "not the one Meshwright expects" in wrong["e"]
    assert not (root / ".python").exists() and not (root / ".python.partial").exists()

    right = run_ps(fetch + f"\n$script:MW_PythonSha256 = '{digest}'\n"
                   f"$r = Install-MWPrivatePython -Root '{root}'; ConvertTo-Json @{{e=$r.Error; p=$r.Path}} -Compress",
                   tmp_path)
    assert right["e"] is None and right["p"] == str(root / ".python" / "python.exe")
    assert sorted(p.relative_to(root / ".python").as_posix() for p in (root / ".python").rglob("*") if p.is_file()) \
        == ["Lib/os.py", "Lib/site-packages/a b.txt", "python.exe"]          # nothing of NuGet's own
    assert not (root / ".python.partial").exists()


def test_a_moved_folder_gets_its_environment_pointed_at_the_new_place(tmp_path):
    root = tmp_path / "Новая папка" / "Meshwright"          # moved, and into a Cyrillic folder
    (root / ".python").mkdir(parents=True)
    (root / ".python" / "python.exe").write_bytes(b"MZ")
    (root / ".venv").mkdir()
    old = r"C:\Users\Anna\Downloads\Meshwright-main\.python"
    (root / ".venv" / "pyvenv.cfg").write_text(
        f"home = {old}\ninclude-system-site-packages = false\nversion = 3.12.10\n"
        f"executable = {old}\\python.exe\ncommand = {old}\\python.exe -m venv C:\\old\\.venv\n", encoding="utf-8")
    out = run_ps(f"ConvertTo-Json @(Repair-MWVenvHome -Venv '{root / '.venv'}' -PythonDir '{root / '.python'}') -Compress",
                 tmp_path)
    assert out == [True]
    raw = (root / ".venv" / "pyvenv.cfg").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")                 # Python's reader does not want a BOM
    cfg = dict(line.split(" = ", 1) for line in raw.decode("utf-8").splitlines())
    assert cfg["home"] == str(root / ".python")
    assert cfg["executable"] == str(root / ".python" / "python.exe")
    assert cfg["version"] == "3.12.10" and cfg["include-system-site-packages"] == "false"


def test_python_output_with_cyrillic_comes_back_intact(tmp_path):
    """A user folder like C:\\Users\\Vladimir in Cyrillic used to come back garbled."""
    code = "print('\\u0412\\u043b\\u0430\\u0434\\u0438\\u043c\\u0438\\u0440')"     # Python escapes, ASCII on the way in
    out = run_ps(f"$r = Invoke-MWNative -Exe '{sys.executable}' -Arguments @('-c', \"{code}\"); "
                 "ConvertTo-Json @{o=$r.Output.Trim(); c=$r.ExitCode} -Compress", tmp_path)
    assert out == {"o": "Владимир", "c": 0}


@pytest.mark.parametrize("path_env", ["", r"C:\Windows\system32;C:\Windows"])
def test_install_bat_finds_windows_powershell_whatever_the_path(tmp_path, path_env):
    """It used to ask 'where' about a full path, which 'where' rejects, and then looked
    only for PowerShell 7: on a Windows without it, every install stopped at once."""
    with open(os.path.join(ROOT, "install.bat"), encoding="ascii") as fh:
        lines = fh.read().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith('set "PS='))
    end = next(i for i, line in enumerate(lines) if line.startswith("if not defined PS ("))
    probe = tmp_path / "probe.bat"
    probe.write_text("@echo off\r\n" + "\r\n".join(lines[start:end]) + "\r\necho PS=[%PS%]\r\n", encoding="ascii")
    env = {**os.environ, "PATH": path_env}
    done = subprocess.run([os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe"), "/c", str(probe)],
                          capture_output=True, text=True, env=env, timeout=60, check=False)
    assert done.stdout.strip().lower() == f"ps=[{POWERSHELL.lower()}]", done.stdout + done.stderr


def test_a_shortcut_points_at_start_bat_with_the_icon(tmp_path):
    link = tmp_path / "Meshwright.lnk"
    target = os.path.join(ROOT, "start.bat")
    out = run_ps(f"New-MWShortcut -Link '{link}' -Target '{target}' -WorkDir '{ROOT}' "
                 f"-Icon '{os.path.join(ROOT, 'ui', 'assets', 'icon.ico')}' -Description 'Meshwright'; "
                 f"ConvertTo-Json @(Get-MWShortcutTarget '{link}') -Compress", tmp_path)
    assert link.exists() and out == [target]


@pytest.mark.parametrize("name", ["install.ps1", "scripts/Prerequisites.ps1", "scripts/Find-Python.ps1",
                                  "start.ps1", "install.bat", "start.bat", "scripts/Run-SetupUpdate.ps1"])
def test_installer_scripts_are_plain_ascii(name):
    """Windows PowerShell 5.1 and cmd.exe read these in the computer's code page."""
    with open(os.path.join(ROOT, name), "rb") as fh:
        data = fh.read()
    bad = [(i, data[i]) for i in range(len(data)) if data[i] > 127]
    assert not bad, f"{name}: non-ASCII byte at {bad[:3]}"
