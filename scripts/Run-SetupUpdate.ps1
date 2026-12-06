<#
  Meshwright updater helper for the installed copy (Meshwright-Setup) - Geekatplay Studio.

  Meshwright copies this file into a temporary folder, starts it and closes. It then:
    1. waits for Meshwright to close;
    2. runs the new, already-verified Meshwright-Setup with a progress window and no
       questions (/SILENT), into the same folder as before;
    3. starts Meshwright again - the new version, or the old one if the installer stopped;
    4. leaves a log, and a short result Meshwright reads when it starts.

  The installer's own [Run] entry does not start Meshwright after a silent install
  (skipifsilent), so the restart is done here: it also runs as the person, not as an
  administrator, even when the installer had to ask Windows for permission.

  Plain ASCII on purpose: Windows PowerShell 5.1 reads a file without a BOM in the
  computer's own code page.
#>
param(
    [int]$AppPid = 0,
    [Parameter(Mandatory = $true)][string]$Installer,
    [Parameter(Mandatory = $true)][string]$Exe,
    [string]$Scope = "",
    [string]$Version = "",
    [string]$FromVersion = "",
    [string]$Log = "",
    [string]$SetupLog = "",
    [string]$Result = ""
)

$ErrorActionPreference = "Stop"

function Note([string]$text) {
    if (-not $Log) { return }
    try { Add-Content -LiteralPath $Log -Value ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $text) -Encoding UTF8 } catch { }
}

function Write-Outcome([bool]$Ok, [string]$Message, [int]$Code) {
    Note $Message
    if (-not $Result) { return }
    $o = [ordered]@{
        ok = $Ok; kind = 'installer'; version = $Version; from_version = $FromVersion
        message = $Message; code = $Code; log = $Log; setup_log = $SetupLog
        time = (Get-Date).ToString('s')
    }
    try { ConvertTo-Json -InputObject $o -Compress | Set-Content -LiteralPath $Result -Encoding UTF8 } catch { }
}

function Start-Meshwright {
    if (Test-Path -LiteralPath $Exe) {
        try {
            Start-Process -FilePath $Exe -WorkingDirectory (Split-Path -Parent $Exe)
            Note "Started Meshwright again: $Exe"
        } catch {
            Note "Could not start Meshwright again: $($_.Exception.Message)"
        }
    } else {
        Note "Not restarting: $Exe is missing"
    }
}

function Remove-Installer {
    try { Remove-Item -LiteralPath $Installer -Force -ErrorAction Stop } catch { Note "Could not delete $Installer" }
}

trap {
    Note ($_ | Out-String)
    Write-Outcome $false "The update to $Version did not finish: $($_.Exception.Message)" -1
    Remove-Installer
    Start-Meshwright
    exit 1
}

Note "Meshwright update: $FromVersion -> $Version"
Note "Installer: $Installer"

# ---------------------------------------------------------------- 1. wait for Meshwright
if ($AppPid -gt 0) {
    $proc = Get-Process -Id $AppPid -ErrorAction SilentlyContinue
    if ($proc -and -not $proc.WaitForExit(120000)) {
        Write-Outcome $false "Meshwright did not close within two minutes, so the update was not installed. Close Meshwright and try again." -1
        Remove-Installer
        exit 1
    }
}
Note "Meshwright has closed"

# ---------------------------------------------------------------- 2. the installer
# Start-Process joins an argument array with bare spaces, so the one value that can hold a
# space - the log's path - is quoted by hand.
$argLine = "/SILENT /SP- /NORESTART /CLOSEAPPLICATIONS"
if ($Scope -eq 'AllUsers') { $argLine += " /ALLUSERS" }
elseif ($Scope -eq 'CurrentUser') { $argLine += " /CURRENTUSER" }
if ($SetupLog) { $argLine += " /LOG=`"$SetupLog`"" }
Note "Running: $Installer $argLine"

$setup = Start-Process -FilePath $Installer -ArgumentList $argLine -PassThru
$null = $setup.Handle          # keeps the handle, or ExitCode comes back empty
$setup.WaitForExit()
$code = $setup.ExitCode
Note "Installer finished with code $code"

# Inno Setup's exit codes: 0 done (with /NORESTART, also when a restart would be
# needed), 2 and 5 cancelled, 7 and 8 its Preparing to Install step refused to go on and
# NOTHING was installed - 8 because Windows must restart first.
if ($code -eq 0) {
    Write-Outcome $true "Meshwright was updated to $Version." 0
} elseif ($code -eq 8) {
    Write-Outcome $false "Windows must restart before the update to $Version can install. Restart the computer, open Meshwright and choose Update now again. Meshwright $FromVersion is unchanged." 8
} elseif ($code -eq 7) {
    Write-Outcome $false "The installer for $Version could not get ready to install (a Meshwright file may still be in use). Close every Meshwright window and choose Update now again. Meshwright $FromVersion is unchanged." 7
} elseif ($code -eq 2 -or $code -eq 5) {
    Write-Outcome $false "The update to $Version was cancelled. Meshwright $FromVersion is unchanged." $code
} else {
    $where = ""
    if ($SetupLog) { $where = " The installer's log is $SetupLog." }
    Write-Outcome $false "The installer for $Version stopped (code $code). The installer puts back what it changed, so Meshwright $FromVersion should still work.$where" $code
}

Remove-Installer
Start-Meshwright
exit 0
