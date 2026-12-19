<#
  Meshwright installer - Geekatplay Studio, Vladimir Chopine

  Double-click install.bat; it runs this. Everything goes into this folder:
    .python   Meshwright's own copy of Python (downloaded, about 14 MB)
    .venv     the packages Meshwright uses (about 0.8 GB)
  Nothing else on the computer changes, apart from two free Microsoft components that
  some computers lack and Meshwright cannot run without: the Visual C++ Runtime and
  Edge WebView2. Those are installed only when missing, and only an installer that
  carries Microsoft's signature is ever run.

  Usage
    install.bat                        normal install
    install.bat -Check                 report what this computer has; change nothing
    install.bat -Recreate              throw the old .venv away and build it again
    install.bat -NoOptional            required packages only, skip the extra mesh engines
    install.bat -SystemPython          use a Python already installed on this computer
    install.bat -Python "C:\Path\to\python.exe"   use exactly this Python
    install.bat -NoShortcuts           no shortcuts on the desktop or in the Start menu
    install.bat -Unattended            ask no questions (for scripts)
    install.bat -ComfyUI "D:\ComfyUI"  also install the ComfyUI custom nodes there
    install.bat -SkipComfyUI           do not offer the ComfyUI custom nodes
    install.bat -Global                install into a system Python (not recommended)
    install.ps1 -Update                used by Meshwright's own updater after it has copied in
                                       new files: no questions, no shortcuts, no ComfyUI,
                                       no self-test; installs whatever packages are new

  Plain ASCII on purpose: Windows PowerShell reads this file in the computer's own code
  page, and a typographic dash turns into garbage on a Russian Windows.
#>
param(
    [switch]$Global,
    [string]$Python = "",
    [switch]$SystemPython,
    [switch]$Recreate,
    [switch]$NoOptional,
    [switch]$Check,
    [switch]$NoShortcuts,
    [switch]$Unattended,
    [string]$ComfyUI = "",
    [switch]$SkipComfyUI,
    [switch]$Update
)

$ErrorActionPreference = "Stop"

# The updater runs this in a window of its own while nobody is necessarily watching, and
# the person already has their shortcuts and their answer about ComfyUI from the first install.
if ($Update) {
    $Unattended = $true
    $NoShortcuts = $true
    $SkipComfyUI = $true
}

$root = $PSScriptRoot
if (-not $root) { $root = Split-Path -Parent $MyInvocation.MyCommand.Definition }
$logFile = Join-Path $root "install-log.txt"
$venv = Join-Path $root ".venv"
$venvPy = Join-Path $venv "Scripts\python.exe"
$privateDir = Join-Path $root ".python"
$privatePy = Join-Path $privateDir "python.exe"

. (Join-Path $root "scripts\Find-Python.ps1")
. (Join-Path $root "scripts\Prerequisites.ps1")

# ---------------------------------------------------------------- output helpers
try {
    "Meshwright install log - $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" |
        Set-Content -Path $logFile -Encoding utf8
} catch { }

function Note([string]$text) {
    try { Add-Content -Path $logFile -Value $text -Encoding utf8 } catch { }
}
function Say([string]$text, [string]$color = "Gray") {
    Write-Host $text -ForegroundColor $color
    Note $text
}
function Fail([string[]]$lines) {
    Write-Host ""
    Say "========================================================" Red
    Say "  INSTALLATION STOPPED" Red
    Say "========================================================" Red
    foreach ($l in $lines) { Say "  $l" Yellow }
    Say ""
    Say "  Nothing is lost: fix the problem above and run install.bat again." Gray
    Say "  Full log: $logFile" DarkGray
    exit 1
}
function Show-Finding($f) {
    $color = @{ ok = 'Green'; warn = 'Yellow'; fix = 'Yellow'; stop = 'Red' }[$f.Status]
    Write-Host ("      {0,-32} " -f $f.Name) -NoNewline
    Write-Host $f.Detail -ForegroundColor $color
    Note ("      {0,-32} {1}   [{2}]" -f $f.Name, $f.Detail, $f.Status)
}
function Read-MWYesNo([string]$Question, [bool]$Default) {
    if ($Unattended) { return $Default }
    if ($Default) { $hint = "(press Enter for Yes, or type N and Enter for No)" }
    else { $hint = "(press Enter for No, or type Y and Enter for Yes)" }
    Write-Host ""
    $answer = Read-Host "  $Question $hint"
    Note "Asked: $Question  Answer: '$answer'"
    $a = "$answer".Trim().ToLowerInvariant()
    if (-not $a) { return $Default }
    # On a Russian keyboard layout the Y and N keys type the Cyrillic letters en and te.
    $en = [string][char]0x43D
    if ($a[0] -eq 'y' -or $a[0] -eq [char]0x434 -or $a -eq $en) { return $true }
    if ($a[0] -eq 'n' -or $a[0] -eq [char]0x442 -or $a.StartsWith($en + [char]0x435)) { return $false }
    return $Default
}
function Test-MWVenv([string]$Exe) {
    if (-not (Test-Path -LiteralPath $Exe)) { return $false }
    $r = Invoke-MWNative -Exe $Exe -Arguments @('-c', 'import sys') -TimeoutSeconds 120
    return ($r.ExitCode -eq 0)
}

# Anything nobody foresaw still ends with a message a person can act on.
trap {
    Note ($_ | Out-String)
    Fail @("Something unexpected went wrong:",
           "  $($_.Exception.Message)",
           "",
           "Run install.bat again - a second run often gets past a hiccup.",
           "If it stops at the same place, send install-log.txt from this folder",
           "with your question.")
}

Say "========================================================" Cyan
Say "  Meshwright (TM) Studio Installer" Cyan
Say "  Copyright (c) 2026 Geekatplay Studio" Cyan
Say "========================================================" Cyan
Note "PowerShell $($PSVersionTable.PSVersion) on $([System.Environment]::OSVersion.VersionString)"
Note "Project folder: $root"
Note "Options: $($PSBoundParameters.Keys -join ', ')"
Say ""

# ---------------------------------------------------------------- 1. this computer
Say "[1/7] Checking this computer ..." Yellow
$haveEnv = (Test-Path $venvPy) -and -not $Recreate
$findings = @(Get-MWPrerequisites -Root $root -HaveEnv:$haveEnv)
foreach ($f in $findings) { Show-Finding $f }

foreach ($f in @($findings | Where-Object { $_.Status -eq 'warn' })) {
    Say ""
    Say "      [!] $($f.Name): $($f.Detail)" Yellow
    foreach ($l in $f.Lines) { Say "          $l" DarkYellow }
}
$stops = @($findings | Where-Object { $_.Status -eq 'stop' })
if ($stops.Count -gt 0) {
    $lines = @()
    foreach ($f in $stops) { $lines += "$($f.Name): $($f.Detail)"; $lines += ""; $lines += $f.Lines; $lines += "" }
    if ($Check) {
        Say ""
        foreach ($l in $lines) { Say "      $l" Yellow }
    } else {
        Fail $lines
    }
}

if (-not $Check) {
    # The folder is written to from here on; make sure it can be.
    $probeFile = Join-Path $root ".meshwright-write-test"
    try {
        New-Item -Path $probeFile -ItemType File -Force | Out-Null
        Remove-Item $probeFile -Force
    } catch {
        Fail @("This folder cannot be written to:",
               "  $root",
               "",
               "Meshwright installs into this folder, so it needs to be able to write here.",
               "Move the Meshwright folder somewhere like C:\Meshwright (not inside",
               "Program Files) and run install.bat again.")
    }

    foreach ($f in @($findings | Where-Object { $_.Status -eq 'fix' })) {
        Say ""
        if ($f.Fix -eq 'vcredist') {
            Say "      Installing the Microsoft Visual C++ Runtime (free, from Microsoft) ..." Yellow
            Say "      Windows will ask: 'Do you want to allow this app to make changes" Cyan
            Say "      to your device?' - that is Microsoft's installer. Click Yes." Cyan
            $why = Install-MWVCRuntime
            $now = Get-MWVCRuntime
            if (-not $why -and $now -and $now -ge $script:MW_MinVCRuntime) {
                Say "      Installed (version $now)." Green
            } else {
                if (-not $why) { $why = "It finished, but the runtime's files are still not there." }
                Fail (@("The Microsoft Visual C++ Runtime could not be installed.", "  $why", "",
                        "Meshwright's 3D engines cannot start without it.", "") + (Get-MWFixHelp 'vcredist'))
            }
        } elseif ($f.Fix -eq 'webview2') {
            Say "      Installing Microsoft Edge WebView2 (free, from Microsoft) ..." Yellow
            Say "      Meshwright draws its window with it. This takes a minute or two." DarkGray
            $why = Install-MWWebView2
            if (-not $why -and (Get-MWWebView2Version)) {
                Say "      Installed." Green
            } else {
                if (-not $why) { $why = "It finished, but Windows still does not list it." }
                Fail (@("Microsoft Edge WebView2 could not be installed.", "  $why", "",
                        "Meshwright cannot draw its window without it.", "") + (Get-MWFixHelp 'webview2'))
            }
        }
    }
}

# ---------------------------------------------------------------- -Check stops here
if ($Check) {
    Say ""
    Say "[Check] Meshwright's own Python:" Yellow
    if (Test-Path $privatePy) {
        $i = Test-MWPython -Path $privatePy
        if ($i) { Say "      $($i.Version)  $($i.Path)" } else { Say "      present but does not start: $privatePy" Red }
    } else {
        Say "      not downloaded yet (install.bat gets it)" DarkGray
    }
    Say ""
    Say "[Check] Other Pythons on this computer:" Yellow
    foreach ($p in Get-MWPythonCandidatePaths) {
        $i = Test-MWPython -Path $p
        if ($i) { Say ("      {0,-10} {1}" -f $i.Version, $i.Path) }
        else { Say ("      {0,-10} {1}" -f "unusable", $p) DarkGray }
    }
    Say ""
    if (Test-Path $venvPy) {
        Say "[Check] Packages in the existing .venv:" Yellow
        $r = Invoke-MWNative -Exe $venvPy -Arguments @((Join-Path $root "scripts\check_install.py")) -TimeoutSeconds 180
        Write-Host $r.Output
        Note $r.Output
    } else {
        Say "[Check] No .venv yet - run install.bat to create one." DarkGray
    }
    Say ""
    Say "Report saved to: $logFile" DarkGray
    exit 0
}

# ---------------------------------------------------------------- 2. Python
Say ""
$reuse = $false
$usingPrivate = $false
$interp = $null

if (-not $Global -and -not $Recreate -and (Test-Path $venvPy)) {
    if (Test-MWVenv $venvPy) {
        $reuse = $true
    } elseif ((Test-Path $privatePy) -and (Repair-MWVenvHome -Venv $venv -PythonDir $privateDir) -and (Test-MWVenv $venvPy)) {
        $reuse = $true
        Say "      The Meshwright folder was moved or renamed since the last install;" DarkGray
        Say "      the environment has been pointed at its new place." DarkGray
    } else {
        Say "      The environment from the last install no longer starts (the Python it" DarkYellow
        Say "      was built from was removed or moved). Building a fresh one." DarkYellow
        $Recreate = $true
    }
}

if ($reuse) {
    Say "[2/7] Python: using the environment from the last install." Yellow
} else {
    Say "[2/7] Getting Python ..." Yellow
    if ($Python) {
        $interp = Find-MWPython -Explicit $Python
        if (-not $interp) { Fail (@("'$Python' is not a working Python 3.10 or newer.", "") + (Get-MWPythonHelp)) }
    } elseif ($SystemPython -or $Global) {
        $interp = Find-MWPython
        if (-not $interp) {
            Note "Candidates examined: $((Get-MWPythonCandidatePaths) -join '; ')"
            Fail (@("No usable Python was found on this computer.", "") + (Get-MWPythonHelp))
        }
    } else {
        if (Test-Path $privatePy) { $interp = Test-MWPython -Path $privatePy }
        if (-not $interp) {
            Say "      Downloading Meshwright's own copy of Python $($script:MW_PythonVersion) (about $($script:MW_PythonMB) MB) ..." Gray
            Say "      It stays inside this folder; no other program is affected." DarkGray
            $got = Install-MWPrivatePython -Root $root
            if ($got.Error) {
                Say "      Could not get it: $($got.Error)" DarkYellow
            } else {
                $interp = Test-MWPython -Path $got.Path
                if (-not $interp) {
                    Say "      The downloaded Python does not start on this computer." DarkYellow
                    Say "      (An antivirus program may have blocked it.)" DarkYellow
                }
            }
        }
        if ($interp) {
            $usingPrivate = $true
        } else {
            Say "      Looking for a Python already installed on this computer instead ..." Gray
            $interp = Find-MWPython
            if (-not $interp) {
                Note "Candidates examined: $((Get-MWPythonCandidatePaths) -join '; ')"
                Fail (@("Meshwright could not download its own Python, and there is no usable",
                        "Python on this computer to use instead.",
                        "",
                        "  * Check the internet connection and run install.bat again.",
                        "  * If an antivirus program warned about python.exe, allow it, then run",
                        "    install.bat again.",
                        "") + (Get-MWPythonHelp))
            }
        }
    }
    if ($usingPrivate) {
        Say "      Using Meshwright's own Python $($interp.Version)" Green
    } else {
        Say "      Using Python $($interp.Version)  -  $($interp.Path)" Green
        if (-not $interp.Is64Bit) {
            Say "      [!] This is a 32-bit Python. Several mesh engines only ship 64-bit" Yellow
            Say "          builds, so parts of Meshwright will be unavailable." Yellow
        }
        if (-not $interp.Preferred) {
            Say "      [!] Python $($interp.Version) is outside the tested range (3.10 - 3.13)." Yellow
            Say "          Meshwright should still run, but some mesh engines have no ready-made" Yellow
            Say "          package for it yet and will be skipped." Yellow
        }
    }
    Note "Python: $($interp.Path)  $($interp.Version)  64-bit: $($interp.Is64Bit)  private: $usingPrivate"
}

# ---------------------------------------------------------------- 3. environment
Say ""
if ($Global) {
    Say "[3/7] -Global was given: installing into your system Python." Yellow
    Say "      This can change package versions other projects rely on (numpy, scipy...)." Yellow
    $py = $interp.Path
} elseif ($reuse) {
    Say "[3/7] Environment: .venv is already there." Yellow
    $py = $venvPy
} else {
    if (Test-Path $venv) {
        Say "[3/7] Removing the old .venv ..." Yellow
        try {
            Remove-Item $venv -Recurse -Force
        } catch {
            Fail @("Could not delete the old environment:",
                   "  $venv",
                   "",
                   "Close Meshwright (and its black activity-log window) and any other window",
                   "that uses this folder, then run install.bat again.")
        }
    }
    Say "[3/7] Creating the environment in .venv ..." Yellow
    $r = Invoke-MWNative -Exe $interp.Path -Arguments @('-m', 'venv', $venv) -TimeoutSeconds 600
    Note $r.Output
    if ($r.ExitCode -ne 0 -or -not (Test-Path $venvPy)) {
        Fail @("Could not create the environment in:",
               "  $venv",
               "",
               "Python reported:",
               "  $($r.Output.Trim())",
               "",
               "Usual causes:",
               "  * OneDrive is syncing this folder right now, or the folder is read-only.",
               "    Move Meshwright to a plain local folder such as C:\Meshwright and retry.",
               "  * An antivirus program blocked copying python.exe into .venv - allow it.",
               "  * A half-finished .venv is in the way - run:  install.bat -Recreate")
    }
    $py = $venvPy
}
Note "Installing with: $py"

# ---------------------------------------------------------------- 4. pip
Say ""
Say "[4/7] Updating pip (the package installer) ..." Yellow
& $py -m pip install --upgrade pip --disable-pip-version-check --quiet
if ($LASTEXITCODE -ne 0) {
    Say "      Could not update pip - continuing with the version already there." DarkYellow
    Note "pip self-update failed with exit code $LASTEXITCODE"
}

# ---------------------------------------------------------------- 5. required
Say ""
Say "[5/7] Installing the required packages (a few minutes; about 300 MB to download) ..." Yellow
& $py -m pip install --disable-pip-version-check -r (Join-Path $root "requirements.txt")
if ($LASTEXITCODE -ne 0) {
    $why = @("The required packages could not be installed.",
             "",
             "Look at the messages just above. The usual causes are:",
             "  * The internet connection dropped, or a school/company firewall or proxy",
             "    blocks pypi.org and files.pythonhosted.org. Try again, or from home.",
             "  * An antivirus program quarantined a download - simply run install.bat again.",
             "  * The disk filled up - free some space and run install.bat again.")
    if ($interp -and -not $interp.Preferred) {
        $why += "  * Python $($interp.Version) is newer than these packages support yet -"
        $why += "    run  install.bat -Recreate  to use Meshwright's own Python 3.12 instead."
    }
    Fail $why
}

# ---------------------------------------------------------------- 6. engines
$optionalFile = Join-Path $root "requirements-optional.txt"
$skipped = @()
Say ""
if ($NoOptional) {
    Say "[6/7] Skipping the optional mesh engines (-NoOptional was given)." Yellow
} elseif (-not (Test-Path $optionalFile)) {
    Say "[6/7] No optional package list found - skipping." DarkGray
} else {
    Say "[6/7] Installing the optional mesh engines ..." Yellow
    Say "      One at a time on purpose: if one has no build for this computer, only" DarkGray
    Say "      that engine is left out - the install carries on." DarkGray
    # Strip trailing comments: pip rejects "pymeshlab>=2023.12   # repair" as one spec.
    $specs = Get-Content -LiteralPath $optionalFile -Encoding UTF8 |
             ForEach-Object { ($_ -replace '\s+#.*$', '').Trim() } |
             Where-Object { $_ -and -not $_.StartsWith("#") }
    foreach ($spec in $specs) {
        $name = ($spec -split '[<>=!~;\[]')[0].Trim()
        Write-Host ("      {0,-22} " -f $name) -NoNewline
        $r = Invoke-MWNative -Exe $py -TimeoutSeconds 900 -Arguments @(
            '-m', 'pip', 'install', '--disable-pip-version-check', '--quiet', $spec)
        Note "pip install $spec -> exit $($r.ExitCode)"
        Note $r.Output
        if ($r.ExitCode -eq 0) {
            Write-Host "installed" -ForegroundColor Green
        } else {
            Write-Host "skipped" -ForegroundColor DarkYellow
            $skipped += $name
        }
    }
}

# ---------------------------------------------------------------- 7. does it work?
Say ""
Say "[7/7] Checking that Meshwright really works ..." Yellow
$checkResult = Invoke-MWNative -Exe $py -Arguments @((Join-Path $root "scripts\check_install.py")) -TimeoutSeconds 300
Write-Host $checkResult.Output
Note $checkResult.Output
if ($checkResult.ExitCode -ne 0) {
    $lines = @("Meshwright cannot start yet - see the report just above.", "")
    if ($checkResult.Output -match 'DLL load failed') {
        $lines += "'DLL load failed' means a Windows component is missing - almost always the"
        $lines += "Microsoft Visual C++ Runtime."
        $lines += ""
        $lines += Get-MWFixHelp 'vcredist'
    } else {
        $lines += "Run  install.bat -Recreate  to build the environment again from scratch."
    }
    Fail $lines
}

$problems = @()
$report = $null
if ($Update) {
    # The check just above already proved Meshwright starts; the full self-test would keep
    # the person waiting another minute or two for Meshwright to come back.
    Say "      Self-test skipped (-Update)." DarkGray
} else {
    Say "      Running Meshwright's self-test: it opens, repairs, reduces and saves" Gray
    Say "      test models exactly as you would. This takes a minute or two ..." Gray
    $selftestReport = Join-Path $root "install-selftest.json"
    Remove-Item -LiteralPath $selftestReport -Force -ErrorAction SilentlyContinue
    $code = "import os, sys; os.chdir(sys.argv[1]); sys.path.insert(0, sys.argv[1]); from engine import selftest; sys.exit(selftest.run(sys.argv[2]))"
    $r = Invoke-MWNative -Exe $py -Arguments @('-c', $code, $root, $selftestReport) -TimeoutSeconds 1800
    Note $r.Output
    try { $report = Get-Content -LiteralPath $selftestReport -Raw -Encoding UTF8 | ConvertFrom-Json } catch { }
}
if (-not $report) {
    if (-not $Update) {
        $tail = (($r.Output -split "`n") | Where-Object { $_.Trim() } | Select-Object -Last 4) -join ' / '
        $problems += "The self-test did not finish: $tail"
    }
} else {
    $passed = @($report.steps | Where-Object { $_.status -eq 'passed' }).Count
    $skip = @($report.steps | Where-Object { $_.status -eq 'skipped' }).Count
    foreach ($s in $report.steps) {
        if ($s.status -eq 'FAILED') {
            Say ("        FAILED   {0}" -f $s.name) Red
            $first = ("$($s.detail)" -split "`n")[0]
            Say "                 $first" DarkYellow
            $problems += "Self-test step failed: $($s.name)"
            if ($s.name -like 'window*') {
                $problems += "  The window cannot be drawn: Microsoft Edge WebView2 is missing or broken."
                $problems += "  Get it from $($script:MW_WebView2Page) ('Evergreen Bootstrapper')."
            }
        }
    }
    $color = 'Green'
    if ($problems.Count -gt 0) { $color = 'Yellow' }
    $summary = "      Self-test: $passed passed"
    if ($skip -gt 0) { $summary += ", $skip skipped (their engine is not installed)" }
    Say $summary $color
}

# ---------------------------------------------------------------- node (optional)
$npm = Get-Command npm -ErrorAction SilentlyContinue
if ($npm) {
    Note "Refreshing the viewport libraries with npm (optional) ..."
    $r = Invoke-MWNative -Exe $npm.Source -Arguments @('install', '--silent') -TimeoutSeconds 600
    Note "npm install -> exit $($r.ExitCode)"
    Note $r.Output
} else {
    Note "npm not found - using the bundled Three.js files in ui/vendor."
}

# ---------------------------------------------------------------- shortcuts
$startBat = Join-Path $root "start.bat"
$madeShortcut = $false
if (-not $NoShortcuts -and -not $Global) {
    $icon = Join-Path $root "ui\assets\icon.ico"
    foreach ($place in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
        if (-not $place -or -not (Test-Path -LiteralPath $place)) { continue }
        $link = Join-Path $place "Meshwright.lnk"
        # The Windows installer (Meshwright-Setup) makes a shortcut of the same name; keep it.
        if ((Test-Path -LiteralPath $link) -and ((Get-MWShortcutTarget $link) -notlike '*\start.bat')) {
            $link = Join-Path $place "Meshwright (from ZIP).lnk"
        }
        try {
            New-MWShortcut -Link $link -Target $startBat -WorkDir $root -Icon $icon -Description "Meshwright - mesh repair for 3D printing"
            Note "Shortcut: $link"
            $madeShortcut = $true
        } catch {
            Note "Could not create the shortcut $link : $($_.Exception.Message)"
        }
    }
}

# ---------------------------------------------------------------- ComfyUI (optional)
if (-not $SkipComfyUI -and -not $Global) {
    $comfyScript = Join-Path $root "scripts\install_comfyui_nodes.py"
    if ($ComfyUI) {
        Say ""
        Say "Installing the ComfyUI custom nodes into $ComfyUI ..." Yellow
        & $py $comfyScript --comfy-path $ComfyUI
    } elseif (-not $Unattended -and (Test-Path $comfyScript)) {
        # Only worth a question for someone who has ComfyUI.
        $probe = "import sys; sys.path.insert(0, sys.argv[1]); from scripts.install_comfyui_nodes import detect_comfyui_installations as d; print('MWCOMFY|' + str(len(d())))"
        $r = Invoke-MWNative -Exe $py -Arguments @('-c', $probe, $root) -TimeoutSeconds 120
        $found = 0
        if ($r.Output -match 'MWCOMFY\|(\d+)') { $found = [int]$Matches[1] }
        Note "ComfyUI installations found: $found"
        if ($found -gt 0) {
            Say ""
            Say "  ComfyUI is installed on this computer. Meshwright can add its custom nodes" Cyan
            Say "  to it, so you can repair and reduce 3D meshes inside ComfyUI workflows." Cyan
            if (Read-MWYesNo "Add Meshwright's nodes to ComfyUI?" $false) {
                & $py $comfyScript
            } else {
                Say "  Skipped. To add them later:  .venv\Scripts\python.exe scripts\install_comfyui_nodes.py" DarkGray
            }
        }
    }
}

# ---------------------------------------------------------------- done
Say ""
if ($problems.Count -gt 0) {
    Say "========================================================" Yellow
    Say "  INSTALLED - BUT THE SELF-TEST FOUND A PROBLEM" Yellow
    Say "========================================================" Yellow
    foreach ($p in $problems) { Say "  $p" Yellow }
    Say ""
    Say "  Meshwright will start, but the part named above may not work." Yellow
    Say "  If you ask for help, send install-log.txt and install-selftest.json" Yellow
    Say "  from this folder." Yellow
} else {
    Say "========================================================" Green
    Say "  INSTALLATION COMPLETE - Meshwright works on this computer" Green
    Say "========================================================" Green
}
if ($skipped.Count -gt 0) {
    Say "  Engines left out: $($skipped -join ', ')" Yellow
    Say "  Meshwright runs without them; only the methods that need them are not offered." Yellow
}
Say ""
if ($madeShortcut) {
    Say "  To start Meshwright: double-click 'Meshwright' on your desktop" Green
    Say "  (it is in the Start menu too, and start.bat in this folder does the same)." Green
} else {
    Say "  To start Meshwright: double-click start.bat in this folder." Green
}
Say "  A black window opens with it - that is its activity log. Leave it open." Gray
Say ""
Say "  Meshwright does not come with 3D models - it works on your own files." Cyan
Say "  Press 'Open model', drop a file on the window, or click 'Load demo model'" Cyan
Say "  in the empty window to try it on a built-in test object." Cyan
Note "Finished. Problems: $($problems.Count)"

if (-not $Unattended -and (Read-MWYesNo "Start Meshwright now?" $true)) {
    Start-Process -FilePath $startBat -WorkingDirectory $root
}
exit 0
