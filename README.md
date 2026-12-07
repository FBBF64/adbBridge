# adbBridge

Phone and PC, one click.

<p align="center"><img src="docs/screenshot.png" alt="adbBridge main window: device, send, install, activity" width="520"></p>

A small Windows and Linux app that talks to your Android phone over the local network. It exists
because sending a freshly built APK to the phone should not involve opening another app,
waiting for a device to be discovered, and confirming twice on two devices.

## Requirements

| | |
| --- | --- |
| **Computer** | Windows 10/11, or an X11 Linux desktop (tested on Cinnamon) |
| **Phone** | Android with Developer options → **Wireless debugging** on. USB debugging works too |
| **Needed** | `adb` from Android platform-tools: on PATH, in `~/Android/Sdk/platform-tools`, or `ANDROID_HOME` set |
| **Optional** | `aapt2` (Android build-tools). Without it the APK version line and **Launch app** are skipped |
| **Not needed** | Python, an installer, an account, or an internet connection |

## Install

**Windows** — take `adbBridge-…-windows-x86_64.exe` from the [latest release](releases/latest)
and double-click it. There is nothing to install.

**Linux** — take `adbBridge-…-linux-x86_64`, make it executable, run it:

    chmod +x adbBridge-0.5.0-linux-x86_64
    ./adbBridge-0.5.0-linux-x86_64

To get a menu entry (user level, no sudo):

    install -Dm755 adbBridge-0.5.0-linux-x86_64 ~/.local/bin/adbBridge
    cp adbBridge.desktop ~/.local/share/applications/
    cp app.png ~/.local/share/icons/hicolor/256x256/apps/adbBridge.png

**From source** — see [Building the exe](#building-the-exe) for Windows and
[Running on Linux](#running-on-linux) below.

**Staying current** — the **Check for updates** button in the top-right corner reads the
release list from github.com and offers the release page. It is the only network call the app
makes, it uploads nothing, and every other feature works without internet.

## Why it exists

`adb` already does the hard part, but `adb` lives in a terminal and the terminal is not a
friendly place. adbBridge puts a window on it:

- it finds the phone and shows it as **one** device, even when adb lists it twice
  (once by IP address, once by mDNS name) and then refuses to act because "more than one
  device/emulator" is attached
- it remembers the folder your builds land in and always offers the newest APK first
- it remembers which phone you meant
- it lives in the tray when you minimise it, and quits when you tell it to

## Using it

Double-click `adbBridge.exe` (or `python adbbridge.py` while developing).

1. Turn on **Wireless debugging** on the phone (Developer options). The phone shows up in
   the app within a few seconds.
2. **Send files:** drag them onto the window, or click the drop box to choose.
3. **Install a build:** pick one from the dropdown — the newest is preselected — then
   press **Install on phone**.

The Activity log shows what happened, in plain language, so there is a record of the
failure instead of a console window that vanishes.

If an Android emulator is running it appears as a second device, clearly labelled
**(Emulator)**; your real phone is selected by default. If adb loses track of the phone —
which happens whenever wireless debugging re-randomises its port — the app reconnects by
itself and logs "reconnected to the phone".

### Sending files

Files land in whatever folder the **Save to** dropdown shows. It has the usual Android
folders, and **Browse phone…** lists the real folders on the device so you never have to
type a path. The chosen folder is remembered.

(The default for a *fresh* install is `/sdcard/Download/adbBridge`. Yours still points at
`/sdcard/Download/PhoneBridge`, which is deliberate: that is where your existing files are.
Press **Browse phone…** if you want to move it.)

**"Sent" means the file is on the phone**, not that adb accepted it. Those are different
events: `adb exec-in` returns as soon as it has swallowed the bytes, which was measured at
13 seconds for a file the phone needed 103.6 seconds to write. So the app ignores the
process exit and watches the destination file until its size matches, then reports success.
A stall (no growth for three minutes), a file that never appears, or a size mismatch all
fail the transfer and say why.

That same number drives the progress bar, so "how far along" and "is it done" can't
disagree.

Files over 4 MB show a progress bar while they go. Smaller ones skip it on purpose — on a
fast LAN they land in well under a second and the bar would only flicker.

v0.2 sends **files**, not folders — dropping a folder logs a polite refusal rather than
pushing a partial mess.

### Copying files from the phone

**Browse phone…** opens a browser of the device's real folders and files. Double-click a
folder to enter it, select one or more files, and press **Copy to PC…** to pull them to a
folder of your choosing. Sizes are checked after the copy, same as sending.

This is also how you set the destination: browse to the folder you want and press
**Use this folder**.

Buttons:

| Button | What it does |
|---|---|
| Refresh | Re-scan for the phone |
| Pair phone… | Pair this PC with the phone (6-digit code) |
| Save to | Where files go on the phone (remembered) |
| Browse phone… | See the phone's folders and files; pick a destination, or copy files to the PC |
| Drop box | Drop files on it, or click to choose files |
| Folder… | Point at the folder where your builds land (remembered) |
| File… | Pick one specific .apk from anywhere |
| Refresh | Rescan the build folder — a new build appears without pressing Folder… again |
| Install on phone | Install the selected .apk |
| Launch app | Start the app on the phone after installing |
| Minimize to tray | Close the window, keep running in the notification area |
| Exit | Quit for real |

Closing the window with the X also sends it to the tray. Right-click the tray icon for
Show / Install newest build / Exit.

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

Revocation is the common one, and it is not a network problem. Note that switching
**USB debugging** off on the phone can drop the stored authorisations. Turning on
*Disable adb authorization timeout* in Developer options stops the 7-day expiry from
doing the same thing.

## Building the exe

    build_exe.bat

Produces `dist\adbBridge.exe`, a single file you can copy anywhere.

## Running on Linux

Same app, same phone-side steps — everything above applies unchanged.

From source:

    python3 -m venv --system-site-packages .venv   # keep the distro's Tk
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python adbbridge.py

Or build the single-file binary:

    ./build_linux.sh        # produces dist/adbBridge

Needs `adb` on PATH or in `~/Android/Sdk/platform-tools` (or `ANDROID_HOME` set).
`aapt2` (Android build-tools) is optional: without it the version line and
**Launch app** after an install are skipped; everything else works.

Linux notes:

- Drag-and-drop uses `tkdnd` (via `tkinterdnd2`) instead of the Win32 drop
  target; if it is unavailable the app says so and click-to-choose still works.
- The tray uses AppIndicator/XEmbed through `pystray`. On a desktop without a
  tray, **Minimize to tray** and the X button minimise to the taskbar instead,
  so the window can never get lost.
- X11 sessions are the supported target (tested on Cinnamon). Under Wayland,
  Tk runs through XWayland and tray/drag-and-drop behaviour varies.

## Where it keeps things

    %APPDATA%\adbBridge\config.json          (Windows)
    ~/.config/adbBridge/config.json          (Linux)

Build folder, chosen phone, destination folder, adb path. Delete it to start fresh.

## Transfer speed, measured

Measured on 2026-11-06 over one Wi-Fi network with an 810 MB video and a 300 MB slice.
Absolute speeds vary with the network; the *ratio* is the useful part.

| Method | Throughput | 810 MB takes |
|---|---|---|
| `adb push` | ~5.5 MB/s | ~2.5 min |
| `adb exec-in "cat > file"` | ~52 MB/s | ~17 s |
| `adb pull` | ~3.3 MB/s | ~4 min |
| `adb exec-out "cat file"` | ~1.9 MB/s | ~7 min |

A controlled alternating test (warm radio, same file, same folder) gave push 4.6 / 5.6 / 5.9
MB/s against streaming 50.8 / 54.5 MB/s — so the gap is real, not a warm-up artefact.
Streamed content was verified byte-identical by SHA-256 (849,356,934 bytes).

Conclusion: streaming is faster — but how much faster depends entirely on the link.

| Link quality | `exec-in` | `adb push` | Ratio |
|---|---|---|---|
| Phone next to the router | 35 MB/s | 10 MB/s | 3.5× |
| Phone a room away | 6.6 MB/s | 4.7 MB/s | 1.4× |

**Decision (v0.3.4): `exec-in` streaming is the default, with `adb push` a checkbox away.**
At 35 MB/s the coarse progress bar costs nothing real — an 810 MB file lands in about 23
seconds. At 6.6 MB/s it costs a lot, which is exactly when to untick Fast mode.

The trade-off being handled: streaming saturates the phone so thoroughly that progress
reporting stops working — 4 samples over 45 seconds. `adb push` paces itself, so polling
stays cheap (240 samples, 1.25 s apart). A dedicated once-a-second ticker stream was tried
as a way to have both; it delivered 47 lines at a 1.08 s spacing, then stopped dead at 32 MB
with a 41 s gap, and afterwards the device took over a minute to answer a plain `ls`. The
same ticker idle was fine (~1.9 s per line), so it is contention on the device, not adb
buffering.

The checkbox is greyed out during a transfer, because the transport is chosen when the
transfer starts — flipping it mid-flight does nothing.

Two further findings from building it:

- **The size check is the slow part, not the transfer.** After a streamed write the
  destination was not `stat`-able for up to **39.7 seconds**, and each check is a fresh
  `adb shell` that can block while the phone flushes. Doing that inline made a 6-second
  transfer look like 7 MB/s.
- **A `.part` file plus rename is worse**: 28 MB/s instead of 49, and the renamed file
  stayed invisible for over 10 seconds. Straight `cat > target` wins.

## The completion bug (found and fixed in 0.3.1)

`adb exec-in` returns when it has accepted the bytes, not when the phone has written them.
Measured on an 810 MB file: all bytes handed over in **13.0 s**, adb exited `rc=0`, and the
file only became complete on the phone at **103.6 s**. The app reported "sent" 90 seconds
early, drove the progress bar from the wrong number, and released `busy` while data was
still arriving.

Fixed by treating the destination file as the only completion signal: the app removes any
previous copy, then polls the device size until it matches what was sent. Progress uses the
same number. A second send of the same file used to report success in 7.7 s because the old
copy looked like the new one — removing the old copy first fixes that.

## Quoting bug (found and fixed in 0.3.0)

`adb shell` joins its arguments with spaces, so any device path containing a space broke.
The old size check therefore failed for such files: the progress bar never moved, and the
post-transfer verification was silently skipped. Confirmed: `stat -c %s '/sdcard/.../a b.txt'`
returned `14`, while the unquoted form returned `stat: '/sdcard/Download/PhoneBridge/_a':
No such file or directory`.

Every device path is now quoted through `shq()` — `stat`, `ls`, `mkdir`, `rm` and the
`cat >` target.

## Status

v0.5.0 — **Check for updates** in the top-right corner. It reads the newest release from
github.com, compares it with the version you are running and lists the files you can
download. It tries anonymously first, so a public repo works for anyone; if the repo is
private it uses a token from the environment or a `gh` that is already signed in on that
machine. Failures come back as plain words — offline, rate-limited, private — because the
check is optional and nothing else about the app needs internet. The last result is kept,
so the window opens showing `up to date · checked 07.12. 16:45` without going online again.

v0.4.1 — Linux port. Same app on X11 desktops: `build_linux.sh` produces
`dist/adbBridge`, settings live in `~/.config/adbBridge`. Drag-and-drop moves
from the Win32 drop target to `tkdnd`, the tray to AppIndicator, and the fonts
to DejaVu; the adb side (streaming, completion-by-size, pairing, dedupe) is
unchanged and was re-verified against a real phone on Linux.

v0.4.0 — renamed from PhoneBridge, and a Refresh button for the build list.

Renamed to **adbBridge** because that is what it is: a window around `adb`, as opposed to
the FileBridge project, which speaks its own protocol. What moved: the window title, the tray
name, the source file (`adbbridge.py`), the exe (`adbBridge.exe`) and the config folder
(`%APPDATA%\adbBridge`). Settings are migrated once from the old folder, so the build folder,
destination and transport survive. **Your desktop shortcut still points at the old
`PhoneBridge.exe` and needs re-creating.**

Also in 0.4.0: **Refresh** next to the build dropdown rescans the folder, so a newly built
APK shows up without pressing Folder… again. Restoring the window from the tray rescans too.
An explicit Refresh selects the newest build; an automatic rescan keeps whatever you had
picked, if it is still there.

v0.3.5 — a Cancel button while a transfer is running.

New in 0.3.5: the progress bar only appears during a transfer, and it now carries **Cancel**.
Pressing it stops the data immediately — the stream is killed at the next chunk and the
window is back to idle within about a second — and the partial file is removed from the
phone afterwards, in the background, with a log line when it's gone.

That last part has to be asynchronous: a cancel almost always lands while the phone is
mid-flush, so a synchronous `rm` there blocked the window for a measured **15 seconds**. The
bug was only in the *exception* path (cancelling blocks a write, which raises); the normal
path had already been made async, which is why the delay survived the first fix.

v0.3.4 — Fast mode is the default, and the checkbox locks during a transfer.

New in 0.3.4: streaming (`exec-in`) is the default transport because it measured **35 MB/s
against push's 10** with the phone next to the router. Untick **Fast mode** to get a smooth
progress bar at roughly a third of the speed. The checkbox is greyed out while a transfer
runs, since the transport is chosen when the transfer starts. Existing configs are migrated
once.

v0.3.3 — Fast mode is a checkbox in the window, no config editing needed.

New in 0.3.3: **Fast mode — streams the file, progress updates rarely** under the drop area.
Tick it to use `exec-in` (~1.4× faster, progress every 10 s or so), untick for `adb push`
(slower, progress about once a second). It is remembered between runs.

v0.3.2 — smooth progress. `adb push` is the default transport; streaming is opt-in via
`"transport": "stream"` in the config.

New in 0.3.2: progress updates roughly once a second instead of four times per transfer. A
once-a-second ticker stream was prototyped as a way to keep the faster transport; it works
when idle and collapses under load, so the transport itself had to change.

v0.3.1 — "sent" now means the file is on the phone.

New in 0.3.1: completion is measured from the destination file instead of adb's exit, so
the app can no longer claim success ~90 seconds early; progress comes from that same number,
so the bar and the finish line agree; a re-send of the same filename no longer reports
instant success off the previous copy.

v0.3.0 — streaming upload, quoted device paths.

New in 0.3.0: uploads stream through `adb exec-in` instead of `adb push` — measured 43–50
MB/s against 5.5, so a 300 MB file takes about 6 seconds rather than a minute. The progress
bar now tracks bytes we actually hand over, so it moves. Size verification moved into a
background thread because the destination can stay unreadable for tens of seconds after a
write. Falls back to `adb push` automatically if an adb build has no `exec-in`.

Fixed in 0.3.0: device paths with spaces (your movie's name!) broke every `adb shell`
command — the size check silently skipped such files, which is why the progress bar sat at
0%. All device paths are quoted now.

v0.2.1 — device detection, in-app pairing, plain-language diagnosis, send files, copy files
back, APK install.

New in 0.2.1: drag-and-drop no longer crashes (the Windows window procedure was calling
Tcl re-entrantly from inside Tk's message dispatch — it now only records dropped paths and
the normal event loop does the work); a progress bar for files over 4 MB; **Browse phone…**
now lists files as well as folders and can copy them to the PC.

New in 0.2.0: drag files onto the window (or click to choose) and they land on the phone;
a remembered destination folder with a device folder picker; every transfer size-checked
after the copy.

Fixed in 0.1.2: pairing no longer needs a terminal; the app names the actual failure
instead of showing nothing; a device list that grows now resizes the window instead of
clipping the footer.

Fixed in 0.1.1: adb renames a repeated wireless-debugging entry to `name (2)…`, and the
space in that name made the parser drop the phone silently. The device is now remembered
by hardware serial, which survives port changes, IP changes and renames.

Planned:

- **v0.3** Android app: phone → PC by share sheet, landing in `Downloads\from-phone\`
- **v0.4** APK arrives on the phone with an *Install* action, so adb is optional
- folders as well as files (recursive send)

## Notes

- No relay, no cloud: every transfer happens on your LAN. The one exception is the optional
  **Check for updates** button, which only reads the release list from github.com.
- Pairing is one-time and pinned to the peer's key; nothing else is trusted.
- Received filenames are sanitised before they touch the disk.
