# Meshwright - what Windows itself has to provide, and fixing what can be fixed.
# Geekatplay Studio, Vladimir Chopine. Dot-source this file (install.ps1 does).
#
# Plain ASCII on purpose: Windows PowerShell 5.1 reads a script without a byte-order
# mark in the computer's own code page, so one typographic dash becomes garbage on a
# Russian or Greek Windows.
#
# Every probe is a small function of its own, so the tests can replace one and see
# exactly what the installer tells a person whose computer lacks that thing.

# --- PowerShell's own modules -----------------------------------------------------------
# Started from a PowerShell 7 window (install.bat typed there, say), Windows PowerShell
# inherits that one's module folders, finds its copies first and cannot load them:
# Get-FileHash and Get-AuthenticodeSignature are then missing, and Meshwright's Python is
# refused as if the download were bad. Its own folder goes first, for this process only.
if ($PSVersionTable.PSVersion.Major -le 5) {
    $env:PSModulePath = (Join-Path $PSHOME 'Modules') + ';' + $env:PSModulePath
}

# --- Meshwright's own Python ---------------------------------------------------------
# The official CPython from the Python Software Foundation, as the plain zip they publish
# on nuget.org: no installer, no administrator, no PATH, no registry. It lives in .python
# next to install.bat and goes away with the folder. 3.12 is the series every engine has
# a ready-made build for. The hash pins the exact file, so nothing else can be run.
$script:MW_PythonVersion = '3.12.10'
$script:MW_PythonUrl     = 'https://www.nuget.org/api/v2/package/python/3.12.10'
$script:MW_PythonSha256  = '0EB85C2DFCCCCF1B17352DE4C397F69194035B7D37149EACC16F1147D93DE3B8'
$script:MW_PythonMB      = 14

# --- Microsoft components --------------------------------------------------------------
# xatlas, rtree, QuadriFlow, MeshLab and scikit-image all need msvcp140.dll (and MeshLab
# vcomp140.dll) from the Visual C++ runtime, and none of them carries its own copy.
# 14.40 is the first runtime that code built with Visual Studio 17.10 or later can rely on;
# an older msvcp140.dll can crash it.
$script:MW_VCRedistUrl   = 'https://aka.ms/vs/17/release/vc_redist.x64.exe'
$script:MW_MinVCRuntime  = [Version]'14.40.0.0'
$script:MW_WebView2Url   = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703'
$script:MW_WebView2Page  = 'https://developer.microsoft.com/microsoft-edge/webview2/'
$script:MW_DotNetPage    = 'https://dotnet.microsoft.com/download/dotnet-framework/net48'
$script:MW_MinDotNet     = 461808        # .NET Framework 4.7.2, which the window library needs

# --- the folder ------------------------------------------------------------------------
$script:MW_NeedGB        = 2.0           # .venv is about 0.8 GB, plus the downloads
$script:MW_ComfortGB     = 4.0
$script:MW_MaxRootChars  = 110           # the deepest installed file sits ~135 characters below it


# ======================================================================== probes
function Get-MWSystem32 {
    # A 32-bit PowerShell on 64-bit Windows is shown SysWOW64 as System32.
    if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
        return (Join-Path $env:SystemRoot 'Sysnative')
    }
    return (Join-Path $env:SystemRoot 'System32')
}

function Get-MWOSInfo {
    $v = [Environment]::OSVersion.Version
    $arch = $env:PROCESSOR_ARCHITEW6432
    if (-not $arch) { $arch = $env:PROCESSOR_ARCHITECTURE }
    $name = 'Windows'
    try { $name = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -ErrorAction Stop).ProductName } catch { }
    # Windows 11 still calls itself "Windows 10" in that registry value.
    if ($v.Build -ge 22000) { $name = $name -replace 'Windows 10', 'Windows 11' }
    return [pscustomobject]@{ Name = $name; Major = $v.Major; Build = $v.Build
                              Is64Bit = [Environment]::Is64BitOperatingSystem; Arch = "$arch" }
}

function Get-MWFreeGB([string]$Path) {
    try {
        $full = (Resolve-Path -LiteralPath $Path -ErrorAction Stop).ProviderPath
        $drive = New-Object System.IO.DriveInfo ([System.IO.Path]::GetPathRoot($full))
        return [math]::Round($drive.AvailableFreeSpace / 1GB, 1)
    } catch { return $null }      # a network share: nothing reliable to say
}

function Get-MWLongPathsEnabled {
    try {
        return ((Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -ErrorAction Stop).LongPathsEnabled -eq 1)
    } catch { return $false }
}

function Get-MWVCRuntime {
    <#  The Visual C++ runtime's version, or $null when any of its files is missing. #>
    $dir = Get-MWSystem32
    foreach ($dll in 'msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll', 'vcomp140.dll') {
        if (-not (Test-Path -LiteralPath (Join-Path $dir $dll))) { return $null }
    }
    try {
        $i = (Get-Item -LiteralPath (Join-Path $dir 'msvcp140.dll')).VersionInfo
        return [Version]('{0}.{1}.{2}.{3}' -f $i.FileMajorPart, $i.FileMinorPart, $i.FileBuildPart, $i.FilePrivatePart)
    } catch { return [Version]'0.0.0.0' }
}

function Get-MWWebView2Version {
    <#  The Edge WebView2 runtime's version, or $null. Per-machine and per-user installs. #>
    $id = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    foreach ($key in "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\$id",
                     "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$id",
                     "HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients\$id") {
        try {
            $pv = (Get-ItemProperty -LiteralPath $key -ErrorAction Stop).pv
            if ($pv -and $pv -ne '0.0.0.0') { return "$pv" }
        } catch { }
    }
    return $null
}

function Get-MWDotNetRelease {
    try {
        return [int](Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full' -ErrorAction Stop).Release
    } catch { return 0 }
}

function Enable-MWTls {
    # Windows PowerShell 5.1 on an older Windows 10 still offers TLS 1.0 first, which
    # pypi.org and nuget.org refuse.
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    } catch { }
}

function Test-MWInternet {
    <#  $null when the package server answers, otherwise the reason. #>
    Enable-MWTls
    try {
        Invoke-WebRequest -Uri 'https://pypi.org/simple/pip/' -Method Head -UseBasicParsing -TimeoutSec 20 -ErrorAction Stop | Out-Null
        return $null
    } catch { return $_.Exception.Message }
}


# ======================================================================== the report
function New-MWFinding {
    <#  Status: ok | warn | fix (Meshwright can install it) | stop (the person has to act). #>
    param([string]$Name, [string]$Status, [string]$Detail, [string[]]$Lines = @(), [string]$Fix = '')
    return [pscustomobject]@{ Name = $Name; Status = $Status; Detail = $Detail; Lines = $Lines; Fix = $Fix }
}

function Get-MWFolderFindings {
    param([string]$Root, [bool]$LongPaths)
    $out = @()
    if ($Root -match '(?i)\\AppData\\Local\\Temp\\' -or $Root -match '(?i)\\Temp\\(Rar\$|7z|Temp1_)') {
        $out += New-MWFinding 'Folder' 'stop' 'inside the ZIP' @(
            "Meshwright is running from a temporary folder:",
            "  $Root",
            "",
            "That happens when install.bat is started from inside the downloaded ZIP.",
            "Windows unpacks a throwaway copy that it deletes later.",
            "",
            "Close this window. Right-click the ZIP file, choose 'Extract All...',",
            "pick a normal folder such as C:\Meshwright, and run install.bat from there.")
        return $out
    }
    if ($Root.Length -gt $script:MW_MaxRootChars -and -not $LongPaths) {
        $out += New-MWFinding 'Folder' 'stop' 'path too long' @(
            "The folder's path is $($Root.Length) characters long:",
            "  $Root",
            "",
            "Some of Meshwright's files sit deep inside it, and Windows refuses paths",
            "longer than 260 characters. Move the Meshwright folder somewhere short,",
            "such as C:\Meshwright, and run install.bat from there.")
        return $out
    }
    if ($Root -match '(?i)\\OneDrive( - [^\\]+)?\\') {
        $out += New-MWFinding 'Folder' 'warn' 'inside OneDrive' @(
            "This folder is synced by OneDrive. OneDrive will upload all ~15,000 of",
            "Meshwright's files and may lock them while it does, which can make the",
            "install fail. A plain folder such as C:\Meshwright works best.")
        return $out
    }
    $out += New-MWFinding 'Folder' 'ok' 'OK'
    return $out
}

function Get-MWPrerequisites {
    <#  Everything install.bat needs from Windows, as a list of findings.
        -HaveEnv: an environment exists already, so being offline is not fatal.
        -Offline: skip the internet test.  #>
    param([string]$Root, [switch]$HaveEnv, [switch]$Offline)
    $out = @()

    $os = Get-MWOSInfo
    if (-not $os.Is64Bit) {
        $out += New-MWFinding 'Windows' 'stop' "$($os.Name), 32-bit" @(
            "This computer runs 32-bit Windows. Meshwright's 3D engines exist only for",
            "64-bit Windows 10 or 11, so it cannot run here.")
    } elseif ($os.Major -lt 10) {
        $out += New-MWFinding 'Windows' 'stop' "$($os.Name)" @(
            "Meshwright needs Windows 10 or Windows 11. This computer runs an older",
            "Windows that Microsoft no longer updates, and its window cannot be drawn there.")
    } elseif ($os.Arch -eq 'ARM64' -and $os.Build -lt 22000) {
        $out += New-MWFinding 'Windows' 'stop' "$($os.Name), ARM" @(
            "Windows 10 on ARM cannot run 64-bit Intel programs, which Meshwright's",
            "engines are. Windows 11 on ARM can: update Windows, then install again.")
    } else {
        $out += New-MWFinding 'Windows' 'ok' "$($os.Name) (64-bit, build $($os.Build))"
    }

    $free = Get-MWFreeGB $Root
    if ($null -eq $free) {
        $out += New-MWFinding 'Free disk space' 'ok' 'not measured (network folder)'
    } elseif ($free -lt $script:MW_NeedGB) {
        $out += New-MWFinding 'Free disk space' 'stop' "$free GB" @(
            "Only $free GB is free on this drive. Meshwright needs about $($script:MW_NeedGB) GB",
            "while it installs. Free some space (empty the Recycle Bin, or run Disk",
            "Cleanup from the Start menu), or move the Meshwright folder to another",
            "drive, then run install.bat again.")
    } elseif ($free -lt $script:MW_ComfortGB) {
        $out += New-MWFinding 'Free disk space' 'warn' "$free GB - tight" @(
            "There is enough room, but not much more. Meshwright also needs space for",
            "the models you save.")
    } else {
        $out += New-MWFinding 'Free disk space' 'ok' "$free GB"
    }

    $out += Get-MWFolderFindings -Root $Root -LongPaths (Get-MWLongPathsEnabled)

    if (-not $Offline) {
        $why = Test-MWInternet
        if ($why) {
            $lines = @("pypi.org, where Meshwright's parts are downloaded from, did not answer:",
                       "  $why",
                       "",
                       "  * Check that this computer is online (open any web page).",
                       "  * On a school or company network, a firewall or proxy may block it -",
                       "    try from a home connection.",
                       "  * Some antivirus programs block downloads from PowerShell; allow it,",
                       "    or switch the antivirus off for the few minutes the install takes.")
            if ($HaveEnv) { $out += New-MWFinding 'Internet' 'warn' 'not reachable' $lines }
            else { $out += New-MWFinding 'Internet' 'stop' 'not reachable' $lines }
        } else {
            $out += New-MWFinding 'Internet' 'ok' 'OK'
        }
    }

    $vc = Get-MWVCRuntime
    if ($null -eq $vc) {
        $out += New-MWFinding 'Microsoft Visual C++ Runtime' 'fix' 'missing' -Fix 'vcredist'
    } elseif ($vc -lt $script:MW_MinVCRuntime) {
        $out += New-MWFinding 'Microsoft Visual C++ Runtime' 'fix' "$vc - too old" -Fix 'vcredist'
    } else {
        $out += New-MWFinding 'Microsoft Visual C++ Runtime' 'ok' "$vc"
    }

    $wv = Get-MWWebView2Version
    if ($wv) { $out += New-MWFinding 'Microsoft Edge WebView2' 'ok' $wv }
    else { $out += New-MWFinding 'Microsoft Edge WebView2' 'fix' 'missing' -Fix 'webview2' }

    $net = Get-MWDotNetRelease
    if ($net -lt $script:MW_MinDotNet) {
        $out += New-MWFinding '.NET Framework 4.7.2 or newer' 'stop' 'missing' @(
            "Meshwright's window needs the Microsoft .NET Framework 4.7.2 or newer.",
            "Windows Update normally installs it. Either run Windows Update until it",
            "has nothing left to install, or get it free from Microsoft:",
            "  $($script:MW_DotNetPage)",
            "Restart the computer afterwards, then run install.bat again.")
    } else {
        $out += New-MWFinding '.NET Framework 4.7.2 or newer' 'ok' 'OK'
    }
    return $out
}


# ======================================================================== fixes
function Save-MWDownload {
    <#  $null on success, otherwise the reason. #>
    param([string]$Url, [string]$OutFile, [int]$TimeoutSec = 600)
    Enable-MWTls
    $old = $ProgressPreference
    $ProgressPreference = 'SilentlyContinue'      # the progress bar makes 5.1 downloads crawl
    try {
        Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing -TimeoutSec $TimeoutSec -ErrorAction Stop
        return $null
    } catch {
        Remove-Item -LiteralPath $OutFile -Force -ErrorAction SilentlyContinue
        return $_.Exception.Message
    } finally { $ProgressPreference = $old }
}

function Test-MWSignedBy {
    <#  True only for a file with a valid Authenticode signature from this publisher. #>
    param([string]$Path, [string]$Publisher)
    try {
        $s = Get-AuthenticodeSignature -LiteralPath $Path -ErrorAction Stop
        if ($s.Status -ne 'Valid' -or -not $s.SignerCertificate) { return $false }
        return ($s.SignerCertificate.Subject -match ('(^|,\s*)(CN|O)=' + [regex]::Escape($Publisher) + '(,|$)'))
    } catch { return $false }
}

function Get-MWDownloadedInstaller {
    <#  Download a Microsoft installer and prove it is Microsoft's. Path, or "!reason". #>
    param([string]$Url, [string]$Name)
    $file = Join-Path ([System.IO.Path]::GetTempPath()) $Name
    $err = Save-MWDownload -Url $Url -OutFile $file
    if ($err) { return "!The download did not work: $err" }
    if (-not (Test-MWSignedBy -Path $file -Publisher 'Microsoft Corporation')) {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
        return "!The downloaded file does not carry Microsoft's signature, so it was not run."
    }
    return $file
}

function Install-MWVCRuntime {
    <#  Install the Visual C++ runtime. $null on success, otherwise the reason.
        It goes into Windows itself, so Windows asks for permission first.  #>
    $file = Get-MWDownloadedInstaller -Url $script:MW_VCRedistUrl -Name 'meshwright-vc_redist.x64.exe'
    if ($file.StartsWith('!')) { return $file.Substring(1) }
    try {
        $p = Start-Process -FilePath $file -ArgumentList '/install /quiet /norestart' -Verb RunAs -Wait -PassThru -ErrorAction Stop
        $code = $p.ExitCode
    } catch {
        return "Windows was not given permission to install it ('Yes' was not pressed, or this account may not install programs)."
    } finally {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    }
    # 1638: a newer version is already there. 3010: installed, restart recommended.
    if ($code -eq 0 -or $code -eq 1638 -or $code -eq 3010) { return $null }
    return "Microsoft's installer stopped with code $code."
}

function Install-MWWebView2 {
    <#  Install the Edge WebView2 runtime (for this user; no permission needed). #>
    $file = Get-MWDownloadedInstaller -Url $script:MW_WebView2Url -Name 'meshwright-MicrosoftEdgeWebview2Setup.exe'
    if ($file.StartsWith('!')) { return $file.Substring(1) }
    try {
        $p = Start-Process -FilePath $file -ArgumentList '/silent /install' -Wait -PassThru -ErrorAction Stop
        $code = $p.ExitCode
    } catch {
        return "It could not be started: $($_.Exception.Message)"
    } finally {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    }
    if ($code -eq 0) { return $null }
    return "Microsoft's installer stopped with code $code."
}

function Get-MWFixHelp([string]$Fix) {
    <#  What to do by hand when Meshwright could not install a component itself. #>
    if ($Fix -eq 'vcredist') {
        return @("Install it yourself - it is free, from Microsoft, and takes a minute:",
                 "  1. Open  $($script:MW_VCRedistUrl)",
                 "     (the download starts by itself: vc_redist.x64.exe)",
                 "  2. Run it, tick 'I agree', press Install, and answer Yes when Windows asks.",
                 "  3. Run install.bat again.",
                 "On a school or work computer you may need whoever looks after it to do step 2.")
    }
    if ($Fix -eq 'webview2') {
        return @("Install it yourself - it is free, from Microsoft:",
                 "  1. Open  $($script:MW_WebView2Page)",
                 "  2. Under 'Evergreen Bootstrapper' press Download, and run the file.",
                 "  3. Run install.bat again.")
    }
    return @()
}

function Install-MWPrivatePython {
    <#  Put Meshwright's own Python in <Root>\.python. Returns @{ Path; Error }. #>
    param([string]$Root)
    $target = Join-Path $Root '.python'
    $partial = Join-Path $Root '.python.partial'
    $file = Join-Path ([System.IO.Path]::GetTempPath()) "meshwright-python.$($script:MW_PythonVersion).zip"
    $err = Save-MWDownload -Url $script:MW_PythonUrl -OutFile $file
    if ($err) { return @{ Path = $null; Error = "the download did not work: $err" } }
    try {
        $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
        if ($hash -ne $script:MW_PythonSha256) {
            return @{ Path = $null; Error = "the downloaded file is not the one Meshwright expects (it may have been damaged on the way)" }
        }
        Remove-Item -LiteralPath $partial -Recurse -Force -ErrorAction SilentlyContinue
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [System.IO.Compression.ZipFile]::OpenRead($file)
        try {
            foreach ($entry in $zip.Entries) {
                # The package keeps Python itself under tools/; the rest is NuGet's own bookkeeping.
                if (-not $entry.FullName.StartsWith('tools/') -or $entry.FullName.EndsWith('/')) { continue }
                $rel = [Uri]::UnescapeDataString($entry.FullName.Substring(6)) -replace '/', '\'
                $dest = Join-Path $partial $rel
                $dir = Split-Path -Parent $dest
                if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
                [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $dest, $true)
            }
        } finally { $zip.Dispose() }
        if (-not (Test-Path -LiteralPath (Join-Path $partial 'python.exe'))) {
            return @{ Path = $null; Error = "python.exe was not in the download" }
        }
        Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction SilentlyContinue
        Rename-Item -LiteralPath $partial -NewName '.python' -ErrorAction Stop
        return @{ Path = (Join-Path $target 'python.exe'); Error = $null }
    } catch {
        Remove-Item -LiteralPath $partial -Recurse -Force -ErrorAction SilentlyContinue
        return @{ Path = $null; Error = "it could not be unpacked: $($_.Exception.Message)" }
    } finally {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    }
}

function Repair-MWVenvHome {
    <#  A .venv records where its Python lives. When the whole Meshwright folder is moved
        or renamed, Meshwright's own Python moves with it and that record goes stale;
        pointing it at the new place is all the repair there is. True if it was rewritten. #>
    param([string]$Venv, [string]$PythonDir)
    $cfg = Join-Path $Venv 'pyvenv.cfg'
    if (-not (Test-Path -LiteralPath $cfg) -or -not (Test-Path -LiteralPath (Join-Path $PythonDir 'python.exe'))) { return $false }
    $lines = Get-Content -LiteralPath $cfg -Encoding UTF8
    $out = foreach ($l in $lines) {
        if ($l -match '^\s*home\s*=') { "home = $PythonDir" }
        elseif ($l -match '^\s*executable\s*=') { "executable = $(Join-Path $PythonDir 'python.exe')" }
        elseif ($l -match '^\s*command\s*=') { "command = $(Join-Path $PythonDir 'python.exe') -m venv $Venv" }
        else { $l }
    }
    # pyvenv.cfg is read as UTF-8; Windows PowerShell's "UTF8" would add a byte-order mark.
    [System.IO.File]::WriteAllLines($cfg, [string[]]$out, (New-Object System.Text.UTF8Encoding($false)))
    return $true
}

function New-MWShortcut {
    param([string]$Link, [string]$Target, [string]$WorkDir, [string]$Icon, [string]$Description)
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut($Link)
    $lnk.TargetPath = $Target
    $lnk.WorkingDirectory = $WorkDir
    if ($Icon -and (Test-Path -LiteralPath $Icon)) { $lnk.IconLocation = "$Icon,0" }
    $lnk.Description = $Description
    $lnk.Save()
}

function Get-MWShortcutTarget([string]$Link) {
    try { return (New-Object -ComObject WScript.Shell).CreateShortcut($Link).TargetPath } catch { return '' }
}
