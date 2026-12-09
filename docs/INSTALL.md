# Installing Meshwright

This guide assumes you have never installed anything from GitHub. Follow it step by step;
every screen you will see is described here. If something goes wrong, find the message you
see under [When something goes wrong](#when-something-goes-wrong). Each heading there is the
words on your screen, so <kbd>Ctrl</kbd>+<kbd>F</kbd> finds it.

**Contents**
- [What you need](#what-you-need)
- [Way 1: the Windows installer (easiest)](#way-1-the-windows-installer-easiest)
- [Way 2: the ZIP and install.bat](#way-2-the-zip-and-installbat)
- [Check that it works](#check-that-it-works)
- [Updating to a new version](#updating-to-a-new-version)
- [Uninstalling](#uninstalling)
- [What the installation changes on your computer](#what-the-installation-changes-on-your-computer)
- [When something goes wrong](#when-something-goes-wrong)
- [Asking for help](#asking-for-help)

---

## What you need

- **Windows 10 or Windows 11, 64-bit.** Not sure? Press <kbd>Win</kbd>+<kbd>I</kbd>, choose
  **System → About**, and look at **System type**. It must say *64-bit operating system*.
- **About 2 GB of free disk space** (1 GB for Way 1).
- **An internet connection** while you install. Afterwards Meshwright works offline.
- **10 to 20 minutes.**

You do **not** need Python, programming knowledge or any other program. You do not need
an administrator account either. If Windows is missing a Microsoft component that Meshwright needs,
Windows may ask *"Do you want to allow this app to make changes?"*, and you click **Yes**.

There are two ways to install. **Way 1 is the easiest**: one file, double-click, Next, Next,
Finish. Way 2 gives you the newest code straight from GitHub; it takes a little longer but is
just as automatic.

---

## Way 1: the Windows installer (easiest)

1. **Open the download page:**
   [github.com/GeekatplayStudio/Meshwright/releases/latest](https://github.com/GeekatplayStudio/Meshwright/releases/latest)
2. Scroll down to **Assets** and click **`Meshwright-Setup-2.4.14.exe`** (the number may be
   higher). It is about 120 MB. Your browser saves it in your **Downloads** folder.
   - If the browser warns that the file *"isn't commonly downloaded"*, choose **Keep**
     (in Edge: the **…** menu next to the warning → **Keep** → **Keep anyway**).
3. **Open the file** (click it in the browser's download list, or double-click it in Downloads).
4. Windows may show a blue box: **"Windows protected your PC"**. Click **More info**, then
   **Run anyway**. ([Why?](#windows-protected-your-pc))
5. **"Select Install Mode"**: choose **Install for me only (recommended)**.
6. **License Agreement**: choose **I accept the agreement** → **Next**.
7. **Select Destination Location**: leave it as it is → **Next**.
8. **Select Additional Tasks**: leave **Create a desktop shortcut** ticked → **Next** → **Install**.
9. Wait a minute. If your Windows lacks Microsoft Edge WebView2 (which Meshwright draws its
   window with), the installer adds it here by itself.
10. **Finish**: leave **Start Meshwright** ticked and click **Finish**.

Meshwright opens. Next: [check that it works](#check-that-it-works).

From now on start it from the **Meshwright** icon on your desktop or in the Start menu.

---

## Way 2: the ZIP and install.bat

### Step 1: download the ZIP

Open [github.com/GeekatplayStudio/Meshwright](https://github.com/GeekatplayStudio/Meshwright),
click the green **`<> Code`** button, then **Download ZIP**. The file
`Meshwright-main.zip` lands in your **Downloads** folder.

### Step 2: extract it. Do not skip this.

A ZIP file is a packed folder. Windows lets you look inside it, but a program started from
inside a ZIP runs from a temporary copy that Windows deletes later. Unpack it first:

1. Open **Downloads**, **right-click** `Meshwright-main.zip` and choose **Extract All…**
   (on Windows 11 it may be under **Show more options**).
2. In the box that appears, replace the folder with **`C:\Meshwright`** and click **Extract**.

A short folder like `C:\Meshwright` avoids the three things that most often break an
install: folders inside OneDrive, very long folder paths, and the Downloads folder being
cleaned up. Your Downloads folder works too if you prefer it.

### Step 3: run install.bat

1. Open the folder you extracted to. Inside is a folder called **Meshwright-main**; open it.
2. Double-click **`install.bat`**. If Windows hides file endings, it shows as **install**
   with the type *Windows Batch File*.
3. If Windows shows **"Windows protected your PC"**, click **More info** → **Run anyway**.

A black window opens and works through seven steps. It takes 5 to 15 minutes, depending on
your internet connection. About 400 MB is downloaded. You can watch, or make a cup of tea.

| Step | What it does |
|---|---|
| **1/7 Checking this computer** | Checks Windows, disk space, the folder, the internet connection and three Microsoft components. Anything missing that can be installed safely is installed now (see below). Anything you have to fix yourself is explained, and the install stops before it changes anything. |
| **2/7 Getting Python** | Downloads Meshwright's own copy of Python (14 MB) into the Meshwright folder. You do not need to install Python. If you already have one, it is left alone. |
| **3/7 Creating the environment** | Makes the `.venv` folder where Meshwright's parts go. |
| **4/7 Updating pip** | Updates the tool that downloads those parts. |
| **5/7 Installing the required packages** | Downloads what Meshwright cannot run without. You will see a lot of text scroll past; that is normal. |
| **6/7 Installing the optional mesh engines** | One line per engine: *installed* or *skipped*. A skipped engine only means one repair method is not offered. |
| **7/7 Checking that Meshwright really works** | Lists every part, then runs Meshwright's own self-test: it opens, repairs, reduces and saves test models exactly as you would, and shows how many of the 21 checks passed. |

**If Windows asks "Do you want to allow this app to make changes to your device?"** during
step 1, it is installing the **Microsoft Visual C++ Runtime**, a free Microsoft component
many programs use. Your computer does not have it yet. Click **Yes**.

At the end you see:

```
========================================================
  INSTALLATION COMPLETE - Meshwright works on this computer
========================================================
```

and the question **Start Meshwright now?** Press <kbd>Enter</kbd>.

The installer also puts a **Meshwright** icon on your desktop and in the Start menu. Use it
from now on. (Double-clicking `start.bat` in the folder does the same.)

> **The black window that opens with Meshwright is its activity log.** Leave it open while
> you work; closing it closes Meshwright.

---

## Check that it works

Meshwright does not come with any 3D models; it works on your own files. To try it straight
away:

1. In the empty window, click **Load demo model**. A small, deliberately broken test object
   appears.
2. On the right you see what is wrong with it. Click **Repair**.
3. The panel shows what was fixed. That's it: Meshwright works.

To open your own model: **Open model** (or <kbd>Ctrl</kbd>+<kbd>O</kbd>), or drag a file onto
the window. STL, OBJ, 3MF, GLB, FBX, PLY and more are supported.

---

## Updating to a new version

**Way 0: Meshwright tells you (version 2.2.0 and later).** A few seconds after it starts, at most
once a day, Meshwright asks GitHub whether a newer version is out. If there is one, a small notice
appears in the bottom-left corner. Click **Update now**. Meshwright downloads the new version,
checks it against the fingerprint (SHA-256) GitHub publishes for it, closes, installs it and starts
again by itself. A download that does not match is deleted, never run. You can also check at any
time: **About** → **Check for updates**.

- Installed with **Meshwright-Setup** (Way 1): the installer runs with a progress bar and asks
  nothing. Windows may ask for permission if you chose "all users" when you first installed. The
  log is `%LOCALAPPDATA%\Meshwright\updates\update-log.txt`.
- Installed from the **ZIP** (Way 2): a black window copies the new files in and installs anything
  new they need, which can take a few minutes. Your `.venv`, `.python` and your own files are not
  touched. If any step fails, every file is put back as it was and the old version starts again.
  The log is `update-log.txt` in the Meshwright folder.
- A **git clone**: Meshwright only tells you the version. Run `git pull`, then `install.bat`.

Either way, when Meshwright starts again it says whether the update worked. If a model was open,
Meshwright asks first, and offers the model's shape back when it starts again. Colours, textures
and undo history are not kept, so export the model first if you need them.

If you used an older version, or the automatic update stops, update by hand:

**Way 1:** download the new `Meshwright-Setup-….exe` from the
[download page](https://github.com/GeekatplayStudio/Meshwright/releases/latest) and run it.
It replaces the old version.

**Way 2:** download the new ZIP and extract it to a **new** folder (for example
`C:\Meshwright-2`). Run `install.bat` there. When the new one works, delete the old folder.
Keep your own models outside the Meshwright folder, so deleting it never touches them.

---

## Uninstalling

**Way 1:** <kbd>Win</kbd>+<kbd>I</kbd> → **Apps** → **Installed apps** → **Meshwright** →
**…** → **Uninstall**.

**Way 2:** delete the Meshwright folder, and the **Meshwright** icons on the desktop and in the
Start menu. Nothing else was installed except the two Microsoft components below, which other
programs use too. Leave those in place.

Neither way deletes your own models. Neither touches Meshwright's crash-recovery snapshots in
`%LOCALAPPDATA%\Meshwright` either; after a crash those can be the only copy of unsaved work.
Delete that folder yourself if you want it gone.

---

## What the installation changes on your computer

| | Way 1 (installer) | Way 2 (ZIP) |
|---|---|---|
| Meshwright itself | `%LOCALAPPDATA%\Programs\Meshwright` | the folder you extracted to |
| Python | none needed: it is built in | its own copy, in `.python` inside the folder |
| Meshwright's parts | built in | `.venv` inside the folder (about 0.8 GB) |
| Shortcuts | desktop (if ticked) and Start menu | desktop and Start menu |
| Microsoft Edge WebView2 | installed only if missing | installed only if missing |
| Microsoft Visual C++ Runtime | not needed: built in | installed only if missing (Windows asks first) |
| Anything else | nothing | nothing: no PATH changes, no registry settings, no other Python touched |

Only installers carrying Microsoft's own digital signature are ever run, and the Python copy
is checked against a fingerprint (SHA-256) written into the installer. A damaged or
tampered download is refused, not run.

---

## When something goes wrong

**First, read the message in the black window.** Every problem the installer knows about is
explained there, with what to do. After you have fixed it, **just run `install.bat`
again**. It continues safely, and nothing you already downloaded is lost. The same text is
saved in **`install-log.txt`** in the Meshwright folder.

### Running install.bat with an option

Some fixes below say *run `install.bat -Recreate`* (or another option). To do that:

1. Open the Meshwright folder (the one with `install.bat` in it).
2. Click the **address bar** at the top of the window, type **`cmd`** and press <kbd>Enter</kbd>.
   A black window opens in that folder.
3. Type the command, for example **`install.bat -Recreate`**, and press <kbd>Enter</kbd>.

| Option | What it does |
|---|---|
| `-Check` | Reports what this computer has and what is installed. Changes nothing. |
| `-Recreate` | Throws the `.venv` folder away and builds it again from scratch. |
| `-SystemPython` | Uses a Python already installed on this computer instead of downloading one. |
| `-NoOptional` | Installs only the required packages. |
| `-NoShortcuts` | Does not create the desktop and Start-menu icons. |

### Windows protected your PC

Windows shows this for programs that are not yet widely downloaded or that do not carry a
paid code-signing certificate. Meshwright is free and open source, and its whole source is
on GitHub. Click **More info** → **Run anyway**.

### My antivirus says the file is dangerous, or deletes files

Antivirus programs are suspicious of new programs made with the same tools Meshwright uses
(PyInstaller for Way 1, Python for Way 2). This is a false alarm. Allow the file, or restore it
from quarantine, then run the installer again. If the antivirus removed files from the
Meshwright folder, extract the ZIP again (Way 2) or run the Setup again (Way 1).

### The black window opens and closes straight away

Start it from a command window, so the message stays on screen: see
[Running install.bat with an option](#running-installbat-with-an-option), and type just
`install.bat`. On a school or work computer that blocks scripts entirely, use
[Way 1](#way-1-the-windows-installer-easiest) instead.

### "Meshwright is running from a temporary folder"

You started `install.bat` from inside the ZIP. Close the window and do
[Step 2: extract it](#step-2-extract-it-do-not-skip-this).

### "The folder's path is … characters long"

Some of Meshwright's files sit deep inside its folder, and Windows refuses paths longer than
260 characters. Move the whole Meshwright folder somewhere short, such as `C:\Meshwright`,
and run `install.bat` from there.

### "This folder is synced by OneDrive"

This is a warning, not a stop. OneDrive uploads every one of Meshwright's ~15,000 files and
can lock them while it does, which may make the install fail. If it does, move the folder to
`C:\Meshwright` and run `install.bat` again.

### "This folder cannot be written to"

The folder is read-only, often because it is inside `Program Files`. Move it to
`C:\Meshwright`.

### "Only … GB is free on this drive"

Free some space: empty the Recycle Bin, or type **Disk Cleanup** in the Start menu and run it.
Or move the Meshwright folder to another drive. Then run `install.bat` again.

### "pypi.org, where Meshwright's parts are downloaded from, did not answer"

- Check that the computer is online: open any web page.
- On a school or company network, a firewall or proxy may block the download. Try from home.
- Some antivirus programs block downloads made by PowerShell. Allow it, or pause the
  antivirus for the few minutes the install takes.

### "Installing the Microsoft Visual C++ Runtime" / "could not be installed"

Your computer lacks this free Microsoft component, and Meshwright's 3D engines need it.
When Windows asks *"Do you want to allow this app to make changes?"*, click **Yes**.

If you clicked No, run `install.bat` again and click Yes. If your account is not allowed to
install programs (common on school and work computers), install it by hand or ask whoever
looks after the computer:

1. Open [aka.ms/vs/17/release/vc_redist.x64.exe](https://aka.ms/vs/17/release/vc_redist.x64.exe);
   the download starts by itself.
2. Run it, tick **I agree**, click **Install**.
3. Run `install.bat` again.

### "Microsoft Edge WebView2 could not be installed"

Meshwright draws its window with WebView2. Get it from
[Microsoft's WebView2 page](https://developer.microsoft.com/microsoft-edge/webview2/): under
**Evergreen Bootstrapper** click **Download** and run the file. Then run `install.bat` again.

### "Meshwright's window needs the Microsoft .NET Framework 4.7.2 or newer"

Your Windows is missing updates. Open **Settings → Windows Update** and install everything
it offers. Repeat until nothing is left, and restart. Or get it from
[Microsoft](https://dotnet.microsoft.com/download/dotnet-framework/net48). Then run
`install.bat` again.

### "This computer runs 32-bit Windows" / "Windows 10 on ARM"

Meshwright's 3D engines exist only for 64-bit Windows 10 and 11 (on ARM: Windows 11 only).
It cannot run on this computer.

### "Meshwright could not download its own Python"

- Check the internet connection and run `install.bat` again; that is usually all it takes.
- If your antivirus warned about `python.exe`, allow it and run `install.bat` again.
- Still failing? Install Python 3.12 yourself from
  [python.org](https://www.python.org/downloads/windows/). In its first screen, tick
  **Add python.exe to PATH**. Then run `install.bat -SystemPython`.

### "The required packages could not be installed"

Look at the last lines before the message. Almost always the connection dropped or was
blocked; run `install.bat` again. If it fails at the same place twice, run
`install.bat -Recreate`.

### "Engines left out: …"

Not a problem. One or two optional engines had no ready-made build for this computer.
Meshwright runs; it just does not offer the methods that need them.

### "DLL load failed"

A Windows component is missing, almost always the Microsoft Visual C++ Runtime. Run
`install.bat` again (it installs it), or see
[the Visual C++ section](#installing-the-microsoft-visual-c-runtime--could-not-be-installed).

### "INSTALLED - BUT THE SELF-TEST FOUND A PROBLEM"

Meshwright is installed and starts, but one of its self-test checks failed, and the window
names it. If it is the *window (WebView2)* check, install WebView2 as described
[above](#microsoft-edge-webview2-could-not-be-installed). Otherwise, ask for help and send
the two files named on screen.

### Meshwright opens but the window is blank or white

WebView2 is missing or broken. Install it as described
[above](#microsoft-edge-webview2-could-not-be-installed). Meshwright also shows a message with
the download link when it notices this itself.

### "Meshwright's environment does not start any more"

`start.bat` says this when the Meshwright folder was **moved or renamed** after it was
installed. Press a key; it runs `install.bat`, which repairs it.

### "Something unexpected went wrong"

Run `install.bat` again; a second run often gets past a hiccup. If it stops at the same place,
[ask for help](#asking-for-help).

### "Python was not found; run without arguments to install from the Microsoft Store"

Older versions of `install.bat` could stop here. The current one downloads its own Python, so
you will not see it. Download the current version and run its `install.bat`.

### My Windows user name has Russian (or other non-English) letters

That is fine. Meshwright installs and runs in folders with any letters in their names.

---

## Asking for help

Open an issue at [github.com/GeekatplayStudio/Meshwright/issues](https://github.com/GeekatplayStudio/Meshwright/issues)
or leave a comment under the video. Attach these files from the Meshwright folder:

- **`install-log.txt`**: everything the installer did and saw.
- **`install-selftest.json`**: the self-test's results, if the install got that far.

If the install did not get far, the output of `install.bat -Check` helps too. It describes
your computer without changing anything.
