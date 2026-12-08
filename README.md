# adbBridge

Phone and PC, one click, no cable.

<p align="center"><img src="docs/screenshot.png" alt="adbBridge main window: device, send, install, activity" width="520"></p>

A small Windows and Linux app that talks to your Android phone over the local network. GUI version of adb CLI with file transfer and apk install/launch from computer.

## Requirements

| | |
| --- | --- |
| **Computer** | Windows 10/11, or an X11 Linux desktop (tested on Cinnamon) |
| **Phone** | Android with Developer options → **Wireless debugging** on. USB debugging works too |
| **Needed** | `adb` from Android platform-tools: on PATH, in `~/Android/Sdk/platform-tools`, or `ANDROID_HOME` set |
| **Optional** | `aapt2` (Android build-tools). Without it the APK version line and **Launch app** are skipped |
| **Not needed** | Python, an installer, an account, or an internet connection |

## Install

**Windows** — take `adbBridge-…-windows-x86_64.exe` from the
[latest release](https://github.com/FBBF64/adbBridge/releases/latest)
and double-click it. There is nothing to install.

**Linux** — take `adbBridge-…-linux-x86_64`, make it executable, run it:

    chmod +x adbBridge-0.6.0-linux-x86_64
    ./adbBridge-0.6.0-linux-x86_64

To get a menu entry (user level, no sudo):

    install -Dm755 adbBridge-0.6.0-linux-x86_64 ~/.local/bin/adbBridge
    cp adbBridge.desktop ~/.local/share/applications/
    cp app.png ~/.local/share/icons/hicolor/256x256/apps/adbBridge.png

**From source** — see [Building the exe](#building-the-exe) for Windows and
[Running on Linux](#running-on-linux) below.

**Staying current** — the **about** link in the top-right corner opens a small dialog that
says which release you are on and offers **check for updates**. That check reads the release
list from github.com and is the only network call the app makes; it uploads nothing, and every
other feature works without internet. When a check finds something newer, a
`v0.6.0 available` button appears at the bottom of the window until you update.

## Why it exists

For everyone who does not like to input `adb` commands in a terminal. adbBridge puts a window on it:

- it finds the phone and shows it automatically once it's paired and adb is turned on on the phone
- it remembers the folder your builds land in and always offers the newest APK first
- it remembers which phone you meant

## Using it

Double-click `adbBridge.exe` (or `python adbbridge.py` while developing).

1. Turn on **Wireless debugging** on the phone (Developer options). The phone shows up in
   the app within a few seconds.
2. **Send files:** drag them onto the window, or click the drop box to choose.
3. **Install a build:** pick one from the dropdown — the newest is preselected — then
   press **Install on phone**.

The Activity log shows what happened, in plain language, so there is a record of the
failure instead of a console window that vanishes.

If adb loses track of the phone — which happens whenever wireless debugging re-randomises
its port — the app reconnects by itself and logs "reconnected to the phone".

### Sending files

Files land in whatever folder the **Save to** dropdown shows. It has the usual Android
folders, and **Browse phone…** lists the real folders on the device so you don't have to
type a path. The chosen folder is remembered.

**"Sent" means the file is on the phone**.

**Fast mode** is ticked by default: the file is streamed, which measured about 1.4x faster,
but the progress bar then updates rarely because the phone is saturated. Untick it to use
`adb push`, which reports progress about once a second. The choice is remembered.

### Copying files from the phone

**Browse phone…** opens a browser of the device's real folders and files. Double-click a
folder to enter it, select one or more files, and press **Copy to PC…** to pull them to a
folder of your choosing.

Buttons:

| Button | What it does |
|---|---|
| about | Version and license, and the update check — bottom left |
| Refresh (Device) | Re-scan for the phone |
| Pair phone… | Pair this PC with the phone (6-digit code) |
| Save to | Where files go on the phone (remembered) |
| Browse phone… | See the phone's folders and files; pick a destination, or copy files to the PC |
| Drop box | Drop files on it, or click to choose files |
| Folder… | Point at the folder where your builds land (remembered) |
| File… | Pick one specific .apk from anywhere |
| Refresh (Install a build) | Rescan the build folder — a new build appears without pressing Folder… again |
| Install on phone | Install the selected .apk |
| Launch app | Start the app on the phone after installing |
| Exit | Quit |

Closing the window with the X also sends it to the tray. The tray icon's menu holds
**Show adbBridge** and **Exit…** — and Exit asks first, because one careless click should
not end the app. On Windows a single click on the icon shows the window; on Linux the tray
protocol cannot tell left from right, so both clicks open that menu.

## Pairing the phone once

Wireless debugging needs a one-time pairing so this PC is allowed to talk to the phone.
On the phone: Developer options → Wireless debugging → *Pair device with pairing code*.
Then in the app: **Pair phone…** → type the 6 digits → **Pair**. No terminal.

The app watches adb's mDNS discovery, so it fills in the pairing address by itself as soon
as the phone shows that dialog. The dialog closes after about two minutes; if it expires,
just open it again.

That pairing is permanent. The port used for *connecting* does change whenever wireless
debugging is toggled, and adb re-discovers it by itself, which is why the phone usually
just appears.

### When the phone does not appear

The Device box explains which of the three situations you are in, because they look
identical but need different fixes:

| What it says | What it means |
|---|---|
| No phone found on this network | Wireless debugging is off, or the phone is on another Wi-Fi |
| Phone advertises … but nothing answers there | The port went stale — toggle Wireless debugging |
| Phone answers at … but adb is refused | The pairing was revoked (e.g. USB debugging was switched off). Press **Pair phone…** |

## Building the exe

Once, to set up:

    py -3 -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt pyinstaller

Then, every time:

    build_exe.bat

Produces `dist\adbBridge.exe`, a single file you can copy anywhere.
`build_exe.bat` uses `.venv\Scripts\python.exe` when the venv exists, so it
always builds with the Python that actually has PyInstaller. PyInstaller does
not need to be in `requirements.txt` — nothing the app imports at runtime
comes from it.

`requirements.txt` also brings in `tkinterdnd2`, which the app only imports on
Linux: on Windows, files dragged from Explorer are caught by a Win32 drop target
registered with ctypes, so that package is along for the ride and nothing is
missing without it.

## Running on Linux

From source:

    python3 -m venv --system-site-packages .venv   # keep the distro's Tk
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python adbbridge.py

Or build the single-file binary:

    ./build_linux.sh        # produces dist/adbBridge

Needs `adb` on PATH or in `~/Android/Sdk/platform-tools` (or `ANDROID_HOME` set).
`aapt2` (Android build-tools) is optional: without it the version line and
**Launch app** after an install are skipped; everything else works.

## Where it keeps things

    %APPDATA%\adbBridge\config.json          (Windows)
    ~/.config/adbBridge/config.json          (Linux)

## Notes

- No relay, no cloud: every transfer happens on your LAN. The one exception is the optional
  update check in the about dialog, which only reads the release list from github.com.
- Pairing is one-time and pinned to the peer's key; nothing else is trusted.
- Received filenames are sanitised before they touch the disk.
