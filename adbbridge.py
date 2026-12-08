#!/usr/bin/env python3
"""
adbBridge - a small Windows app that talks to your Android phone.

v0.1.1
  * finds the phone over adb (Wi-Fi or USB) and shows it as ONE device,
    even when adb lists it twice (once by IP, once by mDNS)
  * survives adb renaming the phone to "name (2)..." when wireless debugging
    re-randomises its port, and reconnects by itself when adb loses track
  * remembers the folder your builds land in
  * installs the newest .apk on the phone with two clicks
  * lives in the tray when you minimise it

No terminal required. Close the window -> it goes to the tray. Exit -> it quits.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, font as tkfont, ttk

APP_NAME = "adbBridge"
VERSION = "0.6.0"
IS_WINDOWS = sys.platform == "win32"

# Windows needs CREATE_NO_WINDOW so no console flashes behind the GUI. On POSIX
# there is no console to suppress and `creationflags` raises ValueError there,
# so the argument is passed only where it exists.
NO_WINDOW = {"creationflags": 0x08000000} if IS_WINDOWS else {}


def _config_home() -> Path:
    """Where persistent settings live: %APPDATA on Windows, XDG config elsewhere."""
    if IS_WINDOWS:
        return Path(os.environ.get("APPDATA", Path.home()))
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))


CONFIG_DIR = _config_home() / APP_NAME
CONFIG_FILE = CONFIG_DIR / "config.json"
# The app was called PhoneBridge until 0.4.0. Its settings are migrated once so
# the build folder, destination and transport are not silently lost.
LEGACY_CONFIG_DIR = _config_home() / "PhoneBridge"
LEGACY_CONFIG_FILE = LEGACY_CONFIG_DIR / "config.json"

DEFAULT_DEST = "/sdcard/Download/adbBridge"
PHONE_FOLDERS = [
    ("Download/adbBridge", DEFAULT_DEST),
    ("Download", "/sdcard/Download"),
    ("Pictures", "/sdcard/Pictures"),
    ("Camera (DCIM)", "/sdcard/DCIM/Camera"),
    ("Movies", "/sdcard/Movies"),
    ("Documents", "/sdcard/Documents"),
    ("Music", "/sdcard/Music"),
]

# Font stacks per platform. Segoe/Consolas only exist on Windows; Tk silently
# substitutes, which throws off the window-fit maths, so ask for real fonts.
if IS_WINDOWS:
    MONO = ("Consolas", 9)
    MONO_BIG = ("Consolas", 14)
    UI_BOLD = ("Segoe UI Semibold", 9)
    UI_BOLD_10 = ("Segoe UI Semibold", 10)
    UI_BOLD_15 = ("Segoe UI Semibold", 15)
    UI_LIST_10 = ("Segoe UI", 10)
else:
    MONO = ("DejaVu Sans Mono", 9)
    MONO_BIG = ("DejaVu Sans Mono", 14)
    UI_BOLD = ("DejaVu Sans", 9, "bold")
    UI_BOLD_10 = ("DejaVu Sans", 10, "bold")
    UI_BOLD_15 = ("DejaVu Sans", 15, "bold")
    UI_LIST_10 = ("DejaVu Sans", 10)
PAD = 12

# One line of "adb devices -l". The serial may contain spaces (adb appends
# " (2)" to repeated mDNS names), so it is everything before the state word.
_DEVICE_LINE = re.compile(
    r"^(?P<serial>.+?)\s+"
    r"(?P<state>device|offline|unauthorized|authorizing|connecting|bootloader"
    r"|recovery|sideload|host|no permissions)\b"
    r"(?P<rest>.*)$"
)
_IPV4 = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})\b")


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def run(cmd: list[str], timeout: int = 25) -> tuple[int, str]:
    """Run a command, never raise, return (returncode, combined output)."""
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            **NO_WINDOW,
        )
        out = (p.stdout or "") + (p.stderr or "")
        return p.returncode, out.strip()
    except FileNotFoundError:
        return 127, f"not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, f"timed out: {' '.join(cmd)}"
    except Exception as exc:  # noqa: BLE001 - a GUI must never die here
        return 1, f"{type(exc).__name__}: {exc}"


def resource_path(name: str) -> Path:
    """Locate a bundled data file, both when run from source and from a PyInstaller exe."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / name
    return Path(__file__).with_name(name)


def migrate_legacy_config() -> None:
    """Carry settings over from the pre-rename name, once, and never overwrite."""
    try:
        if CONFIG_FILE.exists() or not LEGACY_CONFIG_FILE.exists():
            return
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(LEGACY_CONFIG_FILE, CONFIG_FILE)
    except Exception:
        pass


def load_config() -> dict:
    migrate_legacy_config()
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg: dict) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


# --------------------------------------------------------------------------
# releases - the only part of the app that touches the internet, and only
# when the user asks for it in the about dialog. Nothing is sent up: this reads.
# --------------------------------------------------------------------------

# Change this (or set ADDBRIDGE_REPO) to follow your own fork's releases.
RELEASE_REPO = (os.environ.get("ADDBRIDGE_REPO") or "FBBF64/adbBridge").strip("/")
RELEASES_PAGE = f"https://github.com/{RELEASE_REPO}/releases"


def version_parts(tag: str) -> tuple[int, ...]:
    """'v0.4.1' or '0.4.1-beta' -> (0, 4, 1). A non-numeric piece ends the parse."""
    core = re.sub(r"^[vV]", "", (tag or "").strip()).split("-")[0]
    parts: list[int] = []
    for chunk in core.split("."):
        if not chunk.isdigit():
            break
        parts.append(int(chunk))
    return tuple(parts) or (0,)


def is_newer(tag: str, than: str = VERSION) -> bool:
    """Compare release tags as numbers, so '0.10.0' beats '0.9.0'."""
    a, b = version_parts(tag), version_parts(than)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def github_token() -> str | None:
    """
    A token is only needed when the repo is private. It is taken from the
    environment, or from an `gh` that is already signed in on this machine,
    used for one request and never written to disk.
    """
    for var in ("ADDBRIDGE_TOKEN", "GITHUB_TOKEN", "GH_TOKEN"):
        value = (os.environ.get(var) or "").strip()
        if value:
            return value
    code, out = run(["gh", "auth", "token"], timeout=8)
    if code == 0:
        for line in reversed(out.splitlines()):
            if line.strip():
                return line.strip()
    return None


def _api_release(url: str, token: str | None) -> tuple[bool, object]:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{APP_NAME}/{VERSION}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            return True, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001 - offline, DNS, TLS, proxy
        return False, f"{type(exc).__name__}: {exc}"


def _gh_release() -> tuple[bool, object]:
    """Last resort for a private repo: ask `gh`, which is already authenticated."""
    code, out = run(["gh", "api", f"repos/{RELEASE_REPO}/releases/latest"], timeout=20)
    if code != 0:
        # gh prints a JSON blob and then a short human line; the line is what to show.
        for line in reversed(out.splitlines()):
            text = line.strip()
            if text and text[0] not in '{["' and len(text) < 120:
                return False, text
        return False, f"gh exited {code}"
    try:
        return True, json.loads(out)
    except Exception:
        return False, "gh returned no JSON"


def update_error_hint(reason: str) -> str:
    """Turn a raw failure into one readable line for the Activity log."""
    text = str(reason or "").strip()
    lowered = text.lower()
    if "404" in lowered:
        return (f"{text} - the releases of {RELEASE_REPO} are not visible without a token. "
                "This is normal while the repo is private.")
    if "403" in lowered:
        return f"{text} - GitHub rate-limits anonymous release checks; try again later."
    if "timed out" in lowered or "timeout" in lowered:
        return f"{text} - GitHub did not answer in time. Check the connection."
    if "name or service not known" in lowered or "getaddrinfo" in lowered or "temporary failure" in lowered:
        return f"{text} - no internet right now. Transfers are unaffected."
    return text or "no answer from GitHub"


def latest_release() -> dict:
    """
    Newest published release as a plain dict. Never raises: a failed check comes
    back as {"ok": False, "error": "..."} so the window can say so in words.
    """
    api = f"https://api.github.com/repos/{RELEASE_REPO}/releases/latest"
    ok, data = _api_release(api, None)
    via = "github.com"

    if not ok and str(data) in ("HTTP 401", "HTTP 403", "HTTP 404"):
        # 404 on a repo that exists means it is private; 403 is usually rate-limiting.
        token = github_token()
        if token:
            ok, data = _api_release(api, token)
            via = "github.com (token)"
        if not ok:
            ok, data = _gh_release()
            via = "gh cli"

    if not ok:
        return {"ok": False, "error": str(data), "via": via}

    data = data or {}
    tag = (data.get("tag_name") or "").strip()
    return {
        "ok": True,
        "tag": tag,
        "url": data.get("html_url") or RELEASES_PAGE,
        "newer": bool(tag) and is_newer(tag),
        "via": via,
    }


def open_in_browser(url: str) -> bool:
    """Hand a URL to the desktop's default browser. True if the attempt went out."""
    if not url:
        return False
    try:
        import webbrowser

        return bool(webbrowser.open(url))
    except Exception:  # noqa: BLE001
        return False


def find_adb() -> str | None:
    exe = "adb.exe" if IS_WINDOWS else "adb"
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(env)
        if root:
            cand = Path(root) / "platform-tools" / exe
            if cand.is_file():
                return str(cand)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cand = Path(local) / "Android" / "Sdk" / "platform-tools" / exe
        if cand.is_file():
            return str(cand)
    guesses = [
        Path.home() / "Android" / "Sdk" / "platform-tools" / exe,
        Path("/opt/android-sdk/platform-tools") / exe,
    ]
    if IS_WINDOWS:
        guesses.append(Path(r"C:\Android\platform-tools") / "adb.exe")
    else:
        guesses.append(Path("/usr/bin/adb"))
    for guess in guesses:
        if guess.is_file():
            return str(guess)
    return shutil.which(exe)


def find_aapt2() -> str | None:
    """Newest aapt2 in build-tools, used only to read an APK's package name."""
    exe = "aapt2.exe" if IS_WINDOWS else "aapt2"
    roots = []
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(env)
        if root:
            roots.append(Path(root) / "build-tools")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(Path(local) / "Android" / "Sdk" / "build-tools")
    roots.append(Path.home() / "Android" / "Sdk" / "build-tools")
    roots.append(Path(r"C:\Android\build-tools"))
    for root in roots:
        if not root.is_dir():
            continue
        versions = sorted((d for d in root.iterdir() if d.is_dir()), reverse=True)
        for v in versions:
            exe_path = v / exe
            if exe_path.is_file():
                return str(exe_path)
    return shutil.which("aapt2")


def autodetect_build_dir() -> str | None:
    """Look for the *\\dist folder holding the most recent .apk."""
    bases = [
        Path(os.path.expanduser("~")) / "Downloads" / "Deepseek workspace",
        Path(os.path.expanduser("~")) / "Downloads",
    ]
    best: tuple[float, Path] | None = None
    for base in bases:
        if not base.is_dir():
            continue
        try:
            dists = list(base.glob("*/dist"))
        except Exception:
            continue
        for d in dists:
            try:
                apks = list(d.glob("*.apk"))
            except Exception:
                continue
            for apk in apks:
                m = apk.stat().st_mtime
                if best is None or m > best[0]:
                    best = (m, d)
        if best:
            break
    return str(best[1]) if best else None


def scan_apks(folder: str | None, limit: int = 8) -> list[Path]:
    if not folder:
        return []
    d = Path(folder)
    if not d.is_dir():
        return []
    try:
        apks = [p for p in d.glob("*.apk") if p.is_file()]
    except Exception:
        return []
    apks.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return apks[:limit]


def human_time(ts: float) -> str:
    import datetime as _dt

    return _dt.datetime.fromtimestamp(ts).strftime("%d.%m. %H:%M")


def build_icon_image(size: int = 256):
    """Draw the app/tray icon. Returns a PIL image."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = size * 0.22
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=r, fill=(37, 99, 235, 255))

    # two arrows, one each way
    w = size * 0.10
    top_y = size * 0.36
    bot_y = size * 0.64
    left, right = size * 0.20, size * 0.80
    head = size * 0.13

    d.line([(left, top_y), (right - head * 0.4, top_y)], fill="white", width=int(w))
    d.polygon(
        [(right, top_y), (right - head, top_y - head * 0.62), (right - head, top_y + head * 0.62)],
        fill="white",
    )
    d.line([(right, bot_y), (left + head * 0.4, bot_y)], fill="white", width=int(w))
    d.polygon(
        [(left, bot_y), (left + head, bot_y - head * 0.62), (left + head, bot_y + head * 0.62)],
        fill="white",
    )
    return img


def save_ico(path: str) -> None:
    img = build_icon_image(256)
    img.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


# --------------------------------------------------------------------------
# device discovery
# --------------------------------------------------------------------------

class Device:
    def __init__(self, serial: str, state: str, model: str, transport: str, real: str):
        self.serial = serial          # what we pass to adb -s
        self.state = state
        self.model = model or "Android device"
        self.transport = transport    # "Wi-Fi" or "USB"
        self.real = real              # real hardware serial, the dedupe key

    @property
    def label(self) -> str:
        return f"{self.model}  ({self.transport})"


def _pick_best(group: list[Device]) -> Device:
    """When adb shows one phone twice, keep the most self-maintaining entry."""
    def score(d: Device) -> int:
        if "_adb-tls-connect" in d.serial:
            return 3   # mDNS: adb keeps this alive by itself
        if ":" in d.serial:
            return 2   # manual adb connect ip:port
        return 1       # usb
    return sorted(group, key=score, reverse=True)[0]


def mdns_phone_addresses(adb: str) -> list[str]:
    """Addresses adb's mDNS discovery currently advertises for wireless debugging."""
    rc, out = run([adb, "mdns", "services"], timeout=8)
    if rc != 0:
        return []
    addresses: list[str] = []
    for line in out.splitlines():
        if "_adb-tls-connect" not in line:
            continue
        for match in _IPV4.finditer(line):
            addr = match.group(0)
            if addr not in addresses:
                addresses.append(addr)
    return addresses


def reconnect_over_mdns(adb: str) -> bool:
    """Connect to whatever port the phone's wireless debugging is on right now.

    The port re-randomises every time wireless debugging is toggled, so a stale
    connection is normal rather than exceptional. Emulators are never touched.
    """
    connected = False
    for addr in mdns_phone_addresses(adb):
        rc, out = run([adb, "connect", addr], timeout=10)
        low = out.lower()
        if "connected to" in low and "failed" not in low:
            connected = True
    return connected


def mdns_services(adb: str) -> list[dict]:
    """Everything adb's mDNS client currently sees, split by service kind."""
    rc, out = run([adb, "mdns", "services"], timeout=8)
    if rc != 0:
        return []
    services: list[dict] = []
    for line in out.splitlines():
        if "_adb-tls" not in line:
            continue
        match = _IPV4.search(line)
        if not match:
            continue
        services.append({
            "kind": "pairing" if "_adb-tls-pairing" in line else "connect",
            "host": match.group(1),
            "port": int(match.group(2)),
            "addr": match.group(0),
        })
    return services


def tcp_open(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def diagnose(adb: str) -> dict:
    """Work out why no phone is listed, and say it in plain language.

    The three failure modes look identical from the outside but have different
    fixes: nothing on the network, a port that went stale, or a phone that is
    reachable but no longer trusts this PC's key.
    """
    info: dict = {"verdict": "", "hint": "", "need_pair": False, "advertised": None}

    services = mdns_services(adb)
    pairing = next((s for s in services if s["kind"] == "pairing"), None)
    connects = [s for s in services if s["kind"] == "connect"]

    if pairing:
        info["advertised"] = pairing
        info["verdict"] = "The pairing dialog is open on your phone."
        info["hint"] = "Type the 6-digit code in the Pair window and press Pair."
        info["need_pair"] = True
        return info

    if connects:
        addr = connects[0]
        info["advertised"] = addr
        if tcp_open(addr["host"], addr["port"]):
            info["verdict"] = f"Phone answers at {addr['addr']}, but adb is refused."
            info["hint"] = ("The pairing has probably been revoked (for example by "
                            "switching USB debugging off). Press 'Pair phone' and enter "
                            "the 6-digit code.")
            info["need_pair"] = True
        else:
            info["verdict"] = f"Phone advertises {addr['addr']}, but nothing answers there."
            info["hint"] = ("That port has gone stale — usually because wireless "
                            "debugging was just switched on or off. Toggle it, then Refresh.")
        return info

    info["verdict"] = "No phone found on this network."
    info["hint"] = ("Check that Wireless debugging is on and that the phone is on the "
                    "same Wi-Fi as this PC.")
    return info


# --------------------------------------------------------------------------
# sending files to the phone
# --------------------------------------------------------------------------

def shq(value: str) -> str:
    """Quote a path for the *device* shell.

    `adb shell` joins its arguments with spaces and hands the result to the
    device's shell, so a device path containing a space silently turns into two
    words. Everything that builds a device command must go through here.
    """
    return "'" + str(value).replace("'", "'\\''") + "'"


def device_dirs(adb: str, serial: str, path: str) -> list[tuple[str, str]]:
    """Sub-folders of `path` on the phone, as (name, full path)."""
    rc, out = run([adb, "-s", serial, "shell", f"ls -p {shq(path)}"], timeout=20)
    if rc != 0:
        return []
    folder = path.rstrip("/")
    found = []
    for line in out.splitlines():
        name = line.strip()
        if not name or not name.endswith("/") or name in ("/", "./", "../"):
            continue
        name = name.rstrip("/")
        if name.startswith("."):
            continue
        found.append((name, f"{folder}/{name}"))
    return sorted(found, key=lambda item: item[0].lower())


def device_stat(adb: str, serial: str, path: str) -> tuple[int, int] | None:
    """(size, mtime) of a file on the phone, or None if it isn't there yet.

    The mtime matters: if the destination already exists at exactly the right
    size, size alone can't tell "already sent" from "just finished sending".
    """
    rc, out = run([adb, "-s", serial, "shell", f"stat -c '%s %Y' {shq(path)}"],
                  timeout=20)
    if rc != 0:
        return None
    lines = out.strip().splitlines()
    if not lines:
        return None
    parts = lines[-1].split()
    if len(parts) < 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


def device_size(adb: str, serial: str, path: str) -> int | None:
    got = device_stat(adb, serial, path)
    return got[0] if got else None


def enable_file_drop(root, sink) -> tuple[int, object] | None:
    """Accept files dragged from Explorer onto the window.

    tkinter has no drag-and-drop of its own, and the tkdnd based helpers may not
    have Tk 9 builds yet (Python 3.14 ships Tk 9.0), so this registers a classic
    Win32 drop target with ctypes instead.

    `sink(paths)` is called from the window procedure, i.e. on the UI thread but
    inside Tk's own message dispatch: it must not touch Tcl. Append to a list and
    let a normal `after` loop act on it.

    Returns (hwnd, wndproc). The caller must keep the wndproc reference alive or
    Windows will jump into freed memory.
    """
    if not IS_WINDOWS:
        return None
    import ctypes
    from ctypes import wintypes

    WM_DROPFILES = 0x0233
    GWL_WNDPROC = -4

    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32

    user32.GetWindowLongPtrW.restype = ctypes.c_void_p
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user32.CallWindowProcW.restype = ctypes.c_void_p
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, ctypes.c_uint,
                                       ctypes.c_size_t, ctypes.c_ssize_t]
    shell32.DragQueryFileW.restype = wintypes.UINT
    shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT,
                                       wintypes.LPWSTR, wintypes.UINT]
    shell32.DragFinish.argtypes = [wintypes.HANDLE]

    # Tk's winfo_id() is the client window; the frame with the title bar is its
    # parent, and that is the one Explorer hands drops to.
    client = root.winfo_id()
    hwnd = user32.GetParent(client) or client
    hwnd = ctypes.wintypes.HWND(hwnd)

    old_proc = user32.GetWindowLongPtrW(hwnd, GWL_WNDPROC)
    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_void_p, wintypes.HWND, ctypes.c_uint,
                                 ctypes.c_size_t, ctypes.c_ssize_t)

    def handler(h, msg, wparam, lparam):
        if msg == WM_DROPFILES:
            paths: list[str] = []
            try:
                count = shell32.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)
                for index in range(count):
                    length = shell32.DragQueryFileW(wparam, index, None, 0)
                    buf = ctypes.create_unicode_buffer(length + 1)
                    shell32.DragQueryFileW(wparam, index, buf, length + 1)
                    paths.append(buf.value)
            except Exception:  # noqa: BLE001
                pass
            finally:
                try:
                    shell32.DragFinish(wparam)
                except Exception:  # noqa: BLE001
                    pass
            if paths:
                # This runs *inside* Tk's Windows message dispatch. Touching Tcl
                # here (root.after, widget calls) re-enters the interpreter from
                # the message proc and kills the process, so the sink must be
                # plain Python only - it just records the paths.
                try:
                    sink(paths)
                except Exception:  # noqa: BLE001
                    pass
            return 0
        return user32.CallWindowProcW(old_proc, h, msg, wparam, lparam)

    proc = WNDPROC(handler)
    user32.SetWindowLongPtrW(hwnd, GWL_WNDPROC, ctypes.cast(proc, ctypes.c_void_p))
    shell32.DragAcceptFiles(hwnd, True)
    return int(hwnd.value or hwnd), proc


STREAM_CHUNK = 1024 * 1024
PROGRESS_MIN_BYTES = 4 * 1024 * 1024


def supports_exec_in(adb: str, serial: str) -> bool:
    """exec-in is an undocumented adb command; check once rather than assume."""
    rc, _out = run([adb, "-s", serial, "exec-in", "true"], timeout=15)
    return rc == 0


def stream_to_phone(adb: str, serial: str, local: str, target: str, log,
                    cancel=None, active=None) -> bool:
    """Send one file by streaming it through `cat` on the device.

    Do not read anything into how long this takes: it returns as soon as adb has
    accepted the last byte, which can be a minute before the phone has written
    it. Completion and progress are measured from the destination file instead.

    Writes straight to the destination: a .part file plus rename was measured
    slower and left the file invisible for longer afterwards.
    """
    cmd = [adb, "-s", serial, "exec-in", f"cat > {shq(target)}"]
    name = os.path.basename(local)

    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, **NO_WINDOW)
    except Exception as exc:  # noqa: BLE001
        log(f"{name}: {exc}")
        return False

    if active is not None:
        active.add(proc)

    sent = 0
    try:
        with open(local, "rb") as fh:
            while True:
                if cancel is not None and cancel.is_set():
                    proc.kill()
                    log(f"{name}: cancelled after {human_size(sent)}")
                    remove_device_file_later(adb, serial, target, log)
                    return False
                chunk = fh.read(STREAM_CHUNK)
                if not chunk:
                    break
                proc.stdin.write(chunk)
                sent += len(chunk)
        proc.stdin.close()
    except (BrokenPipeError, ConnectionResetError):
        if cancel is not None and cancel.is_set():
            log(f"{name}: cancelled after {human_size(sent)}")
        else:
            log(f"{name}: connection lost after {human_size(sent)}")
        proc.kill()
        # Async: a cancel usually lands while this write is blocked, so the
        # phone is mid-flush and a synchronous rm here costs ~15 seconds.
        remove_device_file_later(adb, serial, target, log)
        return False
    except Exception as exc:  # noqa: BLE001
        log(f"{name}: {exc}")
        proc.kill()
        remove_device_file_later(adb, serial, target, log)
        return False
    finally:
        if active is not None:
            active.discard(proc)

    code = proc.wait()
    err = (proc.stderr.read() or b"").decode(errors="replace").strip()
    if code != 0:
        if cancel is not None and cancel.is_set():
            log(f"{name}: cancelled")
        else:
            detail = err.splitlines()[-1] if err else f"exit {code}"
            log(f"{name}: failed — {detail}")
        remove_device_file_later(adb, serial, target, log)
        return False
    return True


def wait_for_landing(adb: str, serial: str, target: str, size: int, started_wall: float,
                     log, progress=None, stop_event=None, cancel=None,
                     appear_seconds: float = 180.0, stall_seconds: float = 180.0,
                     limit_seconds: float = 3600.0) -> bool:
    """Wait until the file is really on the phone at the expected size.

    adb's exec-in returns as soon as it has accepted our bytes - measured at 13
    seconds when the phone needed 103.6 for the same 810 MB file - so process
    exit is not a completion signal. The destination file is. This also feeds the
    progress bar, so "how far along" and "is it done" come from one number.

    The caller removes any previous copy first, so a file at the right size here
    can only be the one we just sent.
    """
    name = os.path.basename(target)
    started = time.monotonic()
    seen_at: float | None = None
    last_size = -1
    last_change = started
    warned = False

    while True:
        if stop_event is not None and stop_event.is_set():
            return False
        if cancel is not None and cancel.is_set():
            return False

        got = device_stat(adb, serial, target)
        now = time.monotonic()

        if got is None:
            if seen_at is None and now - started > appear_seconds:
                log(f"{name}: the file never appeared on the phone")
                return False
        else:
            landed_size, _mtime = got
            if seen_at is None:
                seen_at = now
                last_change = now
            if progress:
                progress(min(landed_size, size), size)
            if landed_size != last_size:
                last_size = landed_size
                last_change = now
            if landed_size == size:
                return True
            if landed_size > size:
                log(f"{name}: phone has {landed_size} bytes, more than the "
                    f"{size} we sent")
                return False
            if not warned and now - started > 3.0:
                warned = True
                log("waiting for the phone to finish writing…")
            if now - last_change > stall_seconds:
                log(f"{name}: stopped making progress at "
                    f"{max(last_size, 0)} of {size} bytes")
                return False

        if now - started > limit_seconds:
            log(f"{name}: not confirmed after {limit_seconds:.0f}s "
                f"({max(last_size, 0)} of {size} bytes)")
            return False

        time.sleep(1.0)


def remove_device_file(adb: str, serial: str, path: str) -> None:
    try:
        run([adb, "-s", serial, "shell", f"rm -f {shq(path)}"], timeout=15)
    except Exception:  # noqa: BLE001
        pass


def remove_device_file_later(adb: str, serial: str, path: str, log=None) -> None:
    """Delete a partial file off the critical path.

    Straight after a cancel the phone is still flushing whatever adb buffered, so
    a synchronous `rm` can block the UI for fifteen seconds. The file still needs
    to go, so it happens off to the side.
    """
    def work() -> None:
        remove_device_file(adb, serial, path)
        if log:
            log(f"removed the partial file {os.path.basename(path)}")

    threading.Thread(target=work, daemon=True).start()


def push_files_to_phone(adb: str, serial: str, files: list[str], dest: str, log,
                        progress=None, prefer_stream: bool = False,
                        cancel=None, active=None) -> int:
    """Send files to the phone and return how many arrived intact.

    Default is `adb push`, not streaming. Streaming is about 1.4x faster
    (measured 6.6 vs 4.7 MB/s), but it saturates the phone so completely that
    progress updates stop arriving: 4 samples over 45 seconds, and a dedicated
    once-a-second ticker stream died at 32 MB and left the device unresponsive
    for over a minute. `adb push` paces itself, which keeps the device answering
    - 56 samples with a 1.1 second gap on the same file - and its exit is a
    genuine completion signal. Set transport "stream" in the config to use the
    faster, blind version.
    """
    rc, _out = run([adb, "-s", serial, "shell", f"mkdir -p {shq(dest)}"], timeout=25)
    if rc != 0:
        log(f"could not create {dest} on the phone")
        return 0

    streaming = prefer_stream and supports_exec_in(adb, serial)
    if prefer_stream and not streaming:
        log("this adb has no exec-in — falling back to adb push")

    ok_count = 0
    for local in files:
        if cancel is not None and cancel.is_set():
            log("cancelled — nothing more will be sent")
            break
        name = os.path.basename(local)
        target = dest.rstrip("/") + "/" + name
        try:
            size = os.path.getsize(local)
        except OSError as exc:
            log(f"{name}: cannot read ({exc})")
            continue
        log(f"sending {name} ({human_size(size)}) …")

        # Remove any previous copy first. Otherwise a file that already exists at
        # exactly the right size is indistinguishable from one that just landed,
        # and the watcher declares victory before a byte has moved.
        remove_device_file(adb, serial, target)

        # A bar on a fast link flashes more than it informs for small files.
        reporter = progress if (progress and size >= PROGRESS_MIN_BYTES) else None

        # The destination file is the only honest signal, so watch it from the
        # moment we start rather than trusting adb's exit - it returns as soon
        # as it has swallowed our bytes, which can be a minute or more early.
        started_wall = time.time()
        stop_watch = threading.Event()
        landed = {"ok": False}

        def watch(_target=target, _size=size, _reporter=reporter,
                  _started=started_wall, _stop=stop_watch, _box=landed) -> None:
            _box["ok"] = wait_for_landing(adb, serial, _target, _size, _started, log,
                                          _reporter, _stop, cancel)

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()

        if streaming:
            good = stream_to_phone(adb, serial, local, target, log, cancel, active)
        else:
            good = _push_with_adb(adb, serial, local, target, log, cancel, active)

        if good:
            watcher.join()          # returns when the file has really landed
            good = landed["ok"]
        else:
            stop_watch.set()
            # It is a daemon thread and it checks `cancel` itself, so there is no
            # reason to wait for it: when the phone is still flushing, a single
            # in-flight stat call can take ten seconds or more.
            watcher.join(timeout=1)

        if not good:
            continue

        if reporter:
            reporter(size, size)
        log(f"sent {name} ({human_size(size)}) → {target}")
        ok_count += 1
    return ok_count


def _push_with_adb(adb: str, serial: str, local: str, target: str, log,
                   cancel=None, active=None) -> bool:
    """Fallback path for adb builds without exec-in."""
    name = os.path.basename(local)
    proc = None
    try:
        proc = subprocess.Popen(
            [adb, "-s", serial, "push", local, target],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
            **NO_WINDOW,
        )
        if active is not None:
            active.add(proc)
        assert proc.stdout is not None
        tail = ""
        for line in proc.stdout:
            line = line.strip()
            if line:
                tail = line
        code = proc.wait()
    except Exception as exc:  # noqa: BLE001
        log(f"{name}: {exc}")
        return False
    finally:
        if active is not None and proc is not None:
            active.discard(proc)
    if code != 0:
        if cancel is not None and cancel.is_set():
            log(f"{name}: cancelled")
            remove_device_file_later(adb, serial, target, log)
        else:
            log(f"{name}: failed — {tail or 'adb push error'}")
        return False
    return True


def pull_files_from_phone(adb: str, serial: str, remotes: list[str], local_dir: str,
                          log) -> int:
    """Copy files off the phone into `local_dir`. Returns how many arrived."""
    os.makedirs(local_dir, exist_ok=True)
    ok_count = 0
    for remote in remotes:
        name = os.path.basename(remote)
        log(f"copying {name} from the phone …")
        rc, out = run([adb, "-s", serial, "pull", remote, local_dir], timeout=1800)
        local = os.path.join(local_dir, name)
        if rc != 0:
            log(f"{name}: failed — {out.splitlines()[-1] if out else 'adb pull error'}")
            continue
        expected = device_size(adb, serial, remote)
        try:
            got = os.path.getsize(local)
        except OSError:
            got = None
        if expected is not None and got is not None and expected != got:
            log(f"{name}: size mismatch — got {got} of {expected} bytes")
            continue
        log(f"copied {name} → {local}")
        ok_count += 1
    return ok_count


def device_entries(adb: str, serial: str, path: str) -> list[tuple[str, str, bool]]:
    """Contents of a phone folder as (name, full path, is_dir). Folders first."""
    rc, out = run([adb, "-s", serial, "shell", f"ls -p {shq(path)}"], timeout=20)
    if rc != 0:
        return []
    folder = path.rstrip("/") or ""
    dirs: list[tuple[str, str, bool]] = []
    files: list[tuple[str, str, bool]] = []
    for line in out.splitlines():
        name = line.strip()
        if not name or name in ("/", "./", "../") or name.startswith("."):
            continue
        if name.endswith("/"):
            clean = name.rstrip("/")
            if clean and "/" not in clean:
                dirs.append((clean + "/", f"{folder}/{clean}", True))
        else:
            files.append((name, f"{folder}/{name}", False))
    return sorted(dirs, key=lambda item: item[0].lower()) + sorted(
        files, key=lambda item: item[0].lower()
    )


def human_size(num: int) -> str:
    value = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{num} B"



def probe_devices(adb: str) -> list[Device]:
    rc, out = run([adb, "devices", "-l"])
    if rc != 0:
        raise RuntimeError(out)

    raw: list[Device] = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith("*"):
            continue
        # adb puts a space in the serial when it has to disambiguate a repeated
        # mDNS name, e.g. "adb-1093f27c-VZIC21 (2)._adb-tls-connect._tcp".
        # Splitting on whitespace therefore reads the state wrong and silently
        # drops a perfectly good phone, so find the state token explicitly and
        # treat everything before it as the serial.
        match = _DEVICE_LINE.match(line)
        if not match:
            continue
        serial = match.group("serial").strip()
        state = match.group("state")
        rest = match.group("rest")
        if state != "device":
            continue
        model = ""
        found_model = re.search(r"\bmodel:(\S+)", rest)
        if found_model:
            model = found_model.group(1).replace("_", " ")
        if serial.startswith("emulator-"):
            transport = "Emulator"
        elif ":" in serial or "_adb-tls-connect" in serial:
            transport = "Wi-Fi"
        else:
            transport = "USB"
        raw.append(Device(serial, state, model, transport, serial))

    if not raw:
        return []

    # One adb shell call per entry to learn the real hardware serial, so a phone
    # that appears twice collapses to one row.
    def identify(dev: Device) -> None:
        rc2, out2 = run(
            [adb, "-s", dev.serial, "shell", "getprop ro.serialno;getprop ro.product.model"],
            timeout=12,
        )
        lines = [ln.strip() for ln in out2.splitlines() if ln.strip()]
        if lines:
            dev.real = lines[0]
        if len(lines) > 1 and not dev.model:
            dev.model = lines[1]

    threads = [threading.Thread(target=identify, args=(d,), daemon=True) for d in raw]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=14)

    groups: dict[str, list[Device]] = {}
    for d in raw:
        groups.setdefault(d.real or d.serial, []).append(d)
    return [_pick_best(g) for g in groups.values()]


# --------------------------------------------------------------------------
# the app
# --------------------------------------------------------------------------

class AdbBridge(tk.Tk):
    def __init__(self) -> None:
        # className sets WM_CLASS so the desktop environment can match this
        # window to adbBridge.desktop ("Tk" would collide with every Tk app).
        super().__init__(className=APP_NAME)
        self.cfg = load_config()
        self.adb = self.cfg.get("adb") or find_adb()
        self.aapt2 = find_aapt2()

        if not self.cfg.get("build_dir"):
            found = autodetect_build_dir()
            if found:
                self.cfg["build_dir"] = found
                save_config(self.cfg)

        self.devices: list[Device] = []
        self.current: Device | None = None
        self.apk_paths: list[Path] = []
        self._known_apks: set[str] = set()
        self.selected_apk: Path | None = None
        self.last_pkg: str | None = None
        self.busy = False
        self._probe_busy = False
        self._last_reconnect = 0.0
        self._drop_proc = None
        self._pending_drops: list[str] = []
        self._cancel = threading.Event()
        self._cancel_armed = False
        self._active_procs: set = set()
        self.q: queue.Queue = queue.Queue()

        if not self.cfg.get("dest"):
            self.cfg["dest"] = DEFAULT_DEST
            save_config(self.cfg)

        # v0.3.4: streaming is the default now. It measured 35 MB/s against
        # push's 10 on a good link, where a coarse progress bar no longer hurts.
        # Configs written when push was the default are migrated once.
        if self.cfg.get("defaults_version", 1) < 2:
            self.cfg["transport"] = "stream"
            self.cfg["defaults_version"] = 2
            save_config(self.cfg)

        self.title(f"{APP_NAME} {VERSION}")
        self._set_icon()
        self.protocol("WM_DELETE_WINDOW", self.minimize_to_tray)
        self._build_ui()
        self._fit_window()
        self._start_tray()
        self._enable_drop()
        self.after(80, self._drain_queue)
        self.after(200, self.refresh_devices)
        self.after(4000, self._auto_refresh)

        if not self.adb:
            self.log("adb not found. Install Android platform-tools, or set ANDROID_HOME.")
        else:
            self.log("Ready.")
        self.refresh_builds()

    # ---------------- UI ----------------

    def _set_icon(self) -> None:
        ico = resource_path("app.ico")
        if IS_WINDOWS and ico.is_file():
            try:
                self.iconbitmap(str(ico))
                return
            except Exception:
                pass
        # X11/GTK wants a PhotoImage; the icon is already drawn with PIL for the
        # tray, so reuse it. Keep a reference or Tk garbage-collects the image.
        try:
            from PIL import ImageTk

            self._icon_photo = ImageTk.PhotoImage(build_icon_image(64))
            self.iconphoto(True, self._icon_photo)
        except Exception:
            pass

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except Exception:
            pass
        style.configure("Head.TLabel", font=UI_BOLD_15)
        style.configure("Sub.TLabel", foreground="#666")
        style.configure("Sect.TLabel", font=UI_BOLD, foreground="#555")
        style.configure("Go.TButton", font=UI_BOLD_10)
        # A link, not a button: same family and size as the dialog's other text,
        # only underlined and coloured, so it reads as optional rather than primary.
        base = tkfont.nametofont("TkDefaultFont")
        style.configure("Link.TLabel",
                        font=(base.actual("family"), base.actual("size"), "underline"),
                        foreground="#1b5e9c")

        outer = ttk.Frame(self, padding=PAD)
        outer.pack(fill="both", expand=True)

        # --- device ---
        dev_box = ttk.LabelFrame(outer, text=" Device ", padding=10)
        dev_box.pack(fill="x")
        self.dev_frame = ttk.Frame(dev_box)
        self.dev_frame.pack(fill="x")
        self.dev_hint = ttk.Label(self.dev_frame, text="Looking for your phone…", style="Sub.TLabel")
        self.dev_hint.pack(anchor="w")
        row = ttk.Frame(dev_box)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Refresh", command=self.refresh_devices).pack(side="left")
        self.pair_btn = ttk.Button(row, text="Pair phone…", command=self.open_pair_dialog)
        self.pair_btn.pack(side="left", padx=(8, 0))
        self.dev_status = ttk.Label(row, text="", style="Sub.TLabel")
        self.dev_status.pack(side="left", padx=10)

        # --- send ---
        send_box = ttk.LabelFrame(outer, text=" Send to phone ", padding=10)
        send_box.pack(fill="x", pady=(10, 0))

        dest_row = ttk.Frame(send_box)
        dest_row.pack(fill="x")
        ttk.Label(dest_row, text="Save to:").pack(side="left")
        self.dest_var = tk.StringVar()
        self.dest_combo = ttk.Combobox(dest_row, textvariable=self.dest_var, state="readonly")
        self.dest_combo.pack(side="left", fill="x", expand=True, padx=(8, 6))
        self.dest_combo.bind("<<ComboboxSelected>>", self._on_dest_selected)
        ttk.Button(dest_row, text="Browse phone…", command=self.open_folder_picker).pack(side="left")
        self._refresh_dest_choices()

        self.drop_zone = tk.Label(
            send_box,
            text="Drop files here   —   or click to choose",
            height=3,
            relief="groove",
            bd=1,
            bg="#f5f8ff",
            fg="#40506b",
            cursor="hand2",
        )
        self.drop_zone.pack(fill="x", pady=(8, 0))
        self.drop_zone.bind("<Button-1>", lambda _e: self.pick_files())
        self.drop_zone.bind("<Enter>", lambda _e: self.drop_zone.configure(bg="#e8f0ff"))
        self.drop_zone.bind("<Leave>", lambda _e: self.drop_zone.configure(bg="#f5f8ff"))

        # Streaming is ~1.4x faster but saturates the phone, so progress updates
        # stop arriving. Both are offered because the trade-off is the user's.
        # The label stays bare: _on_fast_toggled spells out the trade-off in the
        # Activity log at the moment the choice is actually made.
        self.fast_var = tk.BooleanVar(value=self.cfg.get("transport", "stream") == "stream")
        self.fast_check = ttk.Checkbutton(
            send_box,
            text="Fast mode",
            variable=self.fast_var,
            command=self._on_fast_toggled,
        )
        self.fast_check.pack(anchor="w", pady=(6, 0))

        # progress row is packed on demand, so it takes no space when idle
        self.prog_row = ttk.Frame(send_box)
        self.prog = ttk.Progressbar(self.prog_row, mode="determinate", maximum=1000)
        self.prog.pack(side="left", fill="x", expand=True)
        self.prog_label = ttk.Label(self.prog_row, text="", style="Sub.TLabel", width=26)
        self.prog_label.pack(side="left", padx=(8, 0))
        self.cancel_btn = ttk.Button(self.prog_row, text="Cancel", width=9,
                                     command=self.cancel_transfer)
        self.cancel_btn.pack(side="left", padx=(8, 0))

        # --- build ---
        build_box = ttk.LabelFrame(outer, text=" Install a build ", padding=10)
        build_box.pack(fill="x", pady=(10, 0))

        pick = ttk.Frame(build_box)
        pick.pack(fill="x")
        self.apk_combo = ttk.Combobox(pick, state="readonly", values=[])
        self.apk_combo.pack(side="left", fill="x", expand=True)
        self.apk_combo.bind("<<ComboboxSelected>>", self._on_apk_selected)
        ttk.Button(pick, text="Folder…", command=self.choose_folder, width=9).pack(side="left", padx=(6, 0))
        ttk.Button(pick, text="File…", command=self.choose_apk_file, width=8).pack(side="left", padx=(6, 0))
        ttk.Button(pick, text="Refresh", command=self.reload_builds, width=9).pack(side="left", padx=(6, 0))

        act = ttk.Frame(build_box)
        act.pack(fill="x", pady=(8, 0))
        self.install_btn = ttk.Button(act, text="Install on phone", style="Go.TButton", command=self.install)
        self.install_btn.pack(side="left")
        self.launch_btn = ttk.Button(act, text="Launch app", command=self.launch_app, state="disabled")
        self.launch_btn.pack(side="left", padx=(8, 0))
        # Packed only when there is something to say about the build folder.
        self.folder_label = ttk.Label(build_box, text="", style="Sub.TLabel")

        # --- log ---
        log_box = ttk.LabelFrame(outer, text=" Activity ", padding=8)
        log_box.pack(fill="both", expand=True, pady=(10, 0))
        wrap = ttk.Frame(log_box)
        wrap.pack(fill="both", expand=True)
        self.log_text = tk.Text(
            wrap, width=58, height=6, wrap="word", font=MONO, relief="flat",
            background="#fbfbfb", foreground="#222", padx=6, pady=4,
        )
        self.log_text.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(wrap, command=self.log_text.yview)
        sb.pack(side="right", fill="y")
        self.log_text.configure(yscrollcommand=sb.set, state="disabled")

        # --- bottom ---
        bottom = ttk.Frame(outer)
        bottom.pack(fill="x", pady=(10, 0))
        # The link is where the version, the license and the update check live.
        # It took the place of the Minimize to tray button, which only repeated
        # what closing the window already does: WM_DELETE_WINDOW calls the same
        # minimize_to_tray, and the tray menu brings the window back. Pack
        # centres it against the taller Exit button, so no padding is needed.
        about_link = ttk.Label(bottom, text="about", style="Link.TLabel", cursor="hand2")
        about_link.pack(side="left")
        about_link.bind("<Button-1>", lambda _e: self.open_about())
        # At 125/150/175% display scaling Tk 9 measures ttk button labels a
        # pixel or two short and clips the final glyph. A trailing space costs
        # nothing and gives the layout the slack it needs.
        ttk.Button(bottom, text="Exit ", width=8, padding=(10, 5),
                   command=self.quit_app).pack(side="right")
        # Deliberately not packed: _offer_update() shows it only when a check
        # found something newer, and the check itself lives in the tray menu.
        self.update_offer = ttk.Button(bottom, text="", padding=(10, 5),
                                       command=self._open_release_page)

        # Last, because it writes to the Activity log built above.
        self._restore_update_note()

    def _max_height(self) -> int:
        return max(420, self.winfo_screenheight() - 90)

    def _shrink_log_to_fit(self) -> None:
        """Give the Activity box fewer lines when the form would leave the screen."""
        limit = self._max_height()
        for lines in (6, 5, 4, 3):
            self.log_text.configure(height=lines)
            self.update_idletasks()
            if self.winfo_reqheight() <= limit:
                return

    def _fit_window(self) -> None:
        """Size to content instead of hard-coding pixels.

        With display scaling above 100% a fixed 580x560 clips the bottom of the
        form, so let the layout decide and then remember that as the minimum.
        """
        self.update_idletasks()
        self._shrink_log_to_fit()
        w = max(self.winfo_reqwidth(), 520)
        h = min(max(self.winfo_reqheight(), 460), self._max_height())
        self.geometry(f"{w}x{h}")
        self.minsize(w, min(h, self._max_height()))
        try:
            self.update_idletasks()
            x = (self.winfo_screenwidth() - self.winfo_width()) // 2
            y = max(0, (self.winfo_screenheight() - self.winfo_height()) // 3)
            self.geometry(f"+{x}+{y}")
        except Exception:
            pass

    def _grow_to_fit(self) -> None:
        """Enlarge if the content outgrew the window.

        The window is sized at startup, before any device has been found. When
        a second device row appears the form grows and the footer buttons get
        clipped, so grow on demand. Never shrinks, to avoid jitter.
        """
        try:
            self.update_idletasks()
            self._shrink_log_to_fit()
            need_w = max(self.winfo_reqwidth(), 520)
            need_h = min(max(self.winfo_reqheight(), 460), self._max_height())
            if need_w > self.winfo_width() or need_h > self.winfo_height():
                self.geometry(f"{max(need_w, self.winfo_width())}x{max(need_h, self.winfo_height())}")
        except Exception:
            pass

    # ---------------- logging ----------------

    def log(self, msg: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{stamp}  {msg}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def log_threadsafe(self, msg: str) -> None:
        self.q.put(("log", msg))

    def _drain_queue(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.log(payload)
                elif kind == "devices":
                    self._apply_devices(payload)
                elif kind == "installed":
                    self._on_installed(payload)
                elif kind == "busy":
                    self._set_busy(payload)
                elif kind == "progress":
                    self._on_progress(payload)
                elif kind == "pair_result":
                    self._on_pair_result(payload)
                elif kind == "update":
                    self._on_update(payload)
                elif kind == "pair_found":
                    self._on_pair_found(payload)
                elif kind == "ui_show":
                    self.show_window()
                elif kind == "ui_quit":
                    self._confirm_exit()
        except queue.Empty:
            pass
        self._drain_drops()
        self.after(80, self._drain_queue)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.install_btn.configure(state="disabled" if busy else "normal")
        # The transport is decided when a transfer starts, so flipping this
        # mid-flight does nothing. Grey it out rather than invite the click.
        check = getattr(self, "fast_check", None)
        if check is not None:
            check.configure(state="disabled" if busy else "normal")
        if not busy:
            self._active_procs.clear()
            self._cancel_armed = False
            self._hide_progress()

    def _on_fast_toggled(self) -> None:
        self.cfg["transport"] = "stream" if self.fast_var.get() else "push"
        save_config(self.cfg)
        if self.fast_var.get():
            self.log("fast mode on: streaming, progress will update rarely")
        else:
            self.log("fast mode off: adb push, progress updates about once a second")

    def _show_progress(self) -> None:
        try:
            if not self.prog_row.winfo_ismapped():
                self.prog_row.pack(fill="x", pady=(8, 0), after=self.drop_zone)
            self.cancel_btn.configure(state="normal")
        except Exception:
            pass

    def cancel_transfer(self) -> None:
        """Stop the transfer that is running, if any.

        Two mechanisms on purpose: the event stops the writing loop at the next
        chunk boundary, and killing the adb process unblocks anything that is
        already waiting on a write or a read.
        """
        if not self._cancel_armed:
            return
        if self._cancel.is_set():
            return
        self._cancel.set()
        try:
            self.cancel_btn.configure(state="disabled")
            self.prog_label.configure(text="cancelling…")
        except Exception:
            pass
        for proc in list(self._active_procs):
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
        self.log("cancelling…")

    def _hide_progress(self) -> None:
        try:
            if self.prog_row.winfo_ismapped():
                self.prog_row.pack_forget()
            self.prog["value"] = 0
            self.prog_label.configure(text="")
        except Exception:
            pass

    def _on_progress(self, payload) -> None:
        done, total = payload
        if total <= 0:
            return
        self._show_progress()
        self.prog["value"] = int(done * 1000 / total)
        percent = int(done * 100 / total)
        self.prog_label.configure(
            text=f"{human_size(done)} / {human_size(total)}   {percent}%"
        )

    # ---------------- devices ----------------

    def _auto_refresh(self) -> None:
        if not self.busy:
            self.refresh_devices(quiet=True)
        self.after(4000, self._auto_refresh)

    def refresh_devices(self, quiet: bool = False) -> None:
        if self._probe_busy or not self.adb:
            return
        self._probe_busy = True
        if not quiet:
            self.dev_status.configure(text="looking…")

        def work() -> None:
            try:
                found = probe_devices(self.adb)
                if not found:
                    # Wireless debugging re-randomises its port every time it is
                    # toggled, so "phone present but adb lost it" is the normal
                    # case. Ask adb to reconnect, at most every 15 seconds.
                    now = time.monotonic()
                    if now - self._last_reconnect > 15:
                        self._last_reconnect = now
                        if reconnect_over_mdns(self.adb):
                            found = probe_devices(self.adb)
                            if found:
                                self.q.put(("log", "reconnected to the phone"))
                # carry the diagnosis with the device list: posting it separately
                # meant the next refresh rebuilt the label and erased it
                diag = None if found else diagnose(self.adb)
                self.q.put(("devices", (found, diag)))
            except Exception as exc:  # noqa: BLE001
                self.q.put(("log", f"device scan failed: {exc}"))
                self.q.put(("devices", []))
            finally:
                self._probe_busy = False

        threading.Thread(target=work, daemon=True).start()

    def _apply_devices(self, payload) -> None:
        found, diag = payload
        # a real phone first; the other instance's emulator, if running, after
        found = sorted(found, key=lambda d: (d.transport == "Emulator",))
        self.devices = found
        for child in self.dev_frame.winfo_children():
            child.destroy()

        if not found:
            text = "Looking for your phone…"
            need_pair = False
            if diag:
                verdict = (diag.get("verdict") or "").strip()
                hint = (diag.get("hint") or "").strip()
                text = "\n".join(p for p in (verdict, hint) if p) or text
                need_pair = bool(diag.get("need_pair"))
            self.diag_label = ttk.Label(
                self.dev_frame,
                text=text,
                style="Sub.TLabel",
                wraplength=520,
                justify="left",
            )
            self.diag_label.pack(anchor="w")
            self.pair_btn.configure(
                text="Pair phone… (needed)" if need_pair else "Pair phone…"
            )
            self.dev_status.configure(text="")
            self.current = None
            self._grow_to_fit()
            return

        self.diag_label = None
        self.pair_btn.configure(text="Pair phone…")

        # the hardware serial survives port changes, IP changes and adb's
        # " (2)" renames, so remember that rather than the transport serial
        keep = self.cfg.get("device")
        self.dev_var = tk.StringVar()
        chosen = None
        for d in found:
            ttk.Radiobutton(
                self.dev_frame, text=d.label, value=d.serial, variable=self.dev_var,
                command=self._on_device_selected,
            ).pack(anchor="w")
            if d.real == keep or d.serial == keep:
                chosen = d
        if chosen is None:
            real_phones = [d for d in found if d.transport != "Emulator"]
            chosen = (real_phones or found)[0]
        self.dev_var.set(chosen.serial)
        self.current = chosen
        extra = "" if len(found) == 1 else f"{len(found)} devices"
        self.dev_status.configure(text=extra)
        self._grow_to_fit()

    def _on_device_selected(self) -> None:
        for d in self.devices:
            if d.serial == self.dev_var.get():
                self.current = d
                self.cfg["device"] = d.real   # hardware serial: stable identity
                save_config(self.cfg)
                break

    # ---------------- pairing ----------------

    def open_pair_dialog(self) -> None:
        if not self.adb:
            self.log("Cannot pair: adb not found.")
            return
        existing = getattr(self, "_pair_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            return

        win = tk.Toplevel(self)
        self._pair_win = win
        win.title("Pair with your phone")
        win.transient(self)
        win.resizable(False, False)
        win.withdraw()

        outer = ttk.Frame(win, padding=PAD)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Pair with your phone", style="Head.TLabel").pack(anchor="w")
        ttk.Label(
            outer,
            justify="left",
            text=("1.  On the phone: Developer options → Wireless debugging\n"
                  "     → Pair device with pairing code\n"
                  "2.  Type the 6-digit code below.\n"
                  "3.  Press Pair."),
        ).pack(anchor="w", pady=(8, 10))

        addr_row = ttk.Frame(outer)
        addr_row.pack(fill="x")
        ttk.Label(addr_row, text="Pairing address:", width=16).pack(side="left")
        self._pair_addr = tk.StringVar()
        self._pair_addr_auto = ""
        ttk.Entry(addr_row, textvariable=self._pair_addr, width=24).pack(
            side="left", fill="x", expand=True
        )

        self._pair_state = ttk.Label(outer, text="", style="Sub.TLabel", wraplength=460,
                                     justify="left")
        self._pair_state.pack(anchor="w", pady=(4, 8))

        code_row = ttk.Frame(outer)
        code_row.pack(fill="x")
        ttk.Label(code_row, text="6-digit code:", width=16).pack(side="left")
        self._pair_code = tk.StringVar()
        check = (win.register(self._pair_code_ok), "%P")
        entry = ttk.Entry(code_row, textvariable=self._pair_code, width=10,
                          font=MONO_BIG, validate="key", validatecommand=check)
        entry.pack(side="left")

        self._pair_msg = ttk.Label(outer, text="", wraplength=460, justify="left")
        self._pair_msg.pack(anchor="w", pady=(10, 6))

        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(6, 0))
        self._pair_go = ttk.Button(btns, text="Pair", style="Go.TButton",
                                   state="disabled", command=self._start_pair)
        self._pair_go.pack(side="left")
        ttk.Button(btns, text="Close", command=win.destroy).pack(side="right")

        self._pair_code.trace_add("write", lambda *_: self._pair_sync_button())

        # Let Tk size the dialog to its contents; computing the height by hand
        # clipped the button row at 175% display scaling. Only place it.
        self._place_dialog(win, 500)

        entry.focus_set()
        win.after(150, self._pair_poll)

    @staticmethod
    def _pair_code_ok(proposed: str) -> bool:
        return len(proposed) <= 6 and (proposed.isdigit() or proposed == "")

    def _pair_sync_button(self) -> None:
        go = getattr(self, "_pair_go", None)
        if not go or not go.winfo_exists():
            return
        ready = (
            len(self._pair_code.get()) == 6
            and bool(self._pair_addr.get().strip())
        )
        go.configure(state="normal" if ready else "disabled")

    def _pair_poll(self) -> None:
        win = getattr(self, "_pair_win", None)
        if not win or not win.winfo_exists():
            return

        def work() -> None:
            try:
                services = mdns_services(self.adb)
            except Exception:  # noqa: BLE001
                services = []
            pairing = next((s for s in services if s["kind"] == "pairing"), None)
            self.q.put(("pair_found", pairing))

        threading.Thread(target=work, daemon=True).start()
        win.after(1800, self._pair_poll)

    def _on_pair_found(self, pairing: dict | None) -> None:
        win = getattr(self, "_pair_win", None)
        if not win or not win.winfo_exists():
            return
        if pairing:
            current = self._pair_addr.get().strip()
            # auto-fill unless the user has typed their own address
            if not current or current == self._pair_addr_auto:
                self._pair_addr.set(pairing["addr"])
                self._pair_addr_auto = pairing["addr"]
            self._pair_state.configure(
                text=f"Pairing dialog detected at {pairing['addr']}."
            )
        else:
            self._pair_state.configure(
                text=("Waiting for the pairing dialog.\nOn the phone: Wireless debugging "
                      "→ Pair device with pairing code.")
            )
        self._pair_sync_button()

    def _start_pair(self) -> None:
        addr = self._pair_addr.get().strip()
        code = self._pair_code.get().strip()
        if not addr or len(code) != 6:
            return
        self._pair_go.configure(state="disabled")
        self._pair_msg.configure(text="Pairing…")

        def work() -> None:
            rc, out = run([self.adb, "pair", addr, code], timeout=30)
            ok = "successfully paired" in out.lower()
            self.q.put(("pair_result", {"ok": ok, "out": out.strip()}))

        threading.Thread(target=work, daemon=True).start()

    def _on_pair_result(self, payload: dict) -> None:
        ok = bool(payload.get("ok"))
        out = payload.get("out", "")
        win = getattr(self, "_pair_win", None)
        alive = bool(win and win.winfo_exists())

        if ok:
            self.log("paired with the phone")
            if alive:
                self._pair_msg.configure(text="Paired. Connecting…")
                win.after(700, win.destroy)
            self._last_reconnect = 0.0
            self.refresh_devices()
        else:
            self.log(f"pairing failed: {out}")
            if alive:
                self._pair_msg.configure(text=f"Pairing failed.\n{out}")
                self._pair_go.configure(state="normal")

    # ---------------- sending files ----------------

    def _enable_drop(self) -> None:
        if IS_WINDOWS:
            installed = enable_file_drop(self, self._drop_sink)
            if installed:
                self._drop_hwnd, self._drop_proc = installed
            return
        # Linux: tkdnd via tkinterdnd2. _require bolts the mixin onto a plain
        # tk.Tk root, so no base-class change is needed.
        try:
            from tkinterdnd2 import DND_FILES, TkinterDnD

            TkinterDnD._require(self)
        except Exception as exc:  # noqa: BLE001
            self.log(f"drag-and-drop unavailable, use click to choose: {exc}")
            return
        self._dnd_ok = False
        for widget in (self.drop_zone, self):
            try:
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self._on_tkdnd_drop)
                self._dnd_ok = True
            except Exception:  # noqa: BLE001
                pass
        if not self._dnd_ok:
            self.log("drag-and-drop unavailable, use click to choose")

    def _on_tkdnd_drop(self, event) -> None:
        # A normal Tk virtual-event callback (main thread, Tk already idle),
        # unlike the Win32 window procedure — but keep the same discipline:
        # record, and let the after-loop act.
        try:
            paths = list(self.tk.splitlist(event.data))
        except Exception:  # noqa: BLE001
            paths = [str(event.data)]
        self._drop_sink(paths)

    def _drop_sink(self, paths: list[str]) -> None:
        # Called from the Windows message procedure, inside Tk's dispatch loop.
        # Nothing here may touch Tcl - just record and let the main loop act.
        self._pending_drops.extend(paths)

    def _drain_drops(self) -> None:
        if not self._pending_drops:
            return
        pending = list(self._pending_drops)
        self._pending_drops.clear()
        self.send_files(pending)

    def pick_files(self) -> None:
        if self.busy:
            return
        paths = filedialog.askopenfilenames(
            title="Choose files to send",
            initialdir=str(Path.home() / "Downloads"),
        )
        if paths:
            self.send_files(list(paths))

    def _refresh_dest_choices(self) -> None:
        dest = self.cfg.get("dest") or DEFAULT_DEST
        labels = [label for label, _path in PHONE_FOLDERS]
        mapping = {label: path for label, path in PHONE_FOLDERS}
        current = next((lab for lab, path in mapping.items() if path == dest), None)
        if current is None:
            current = dest
            labels.insert(0, current)
            mapping[current] = dest
        self._dest_map = mapping
        self.dest_combo.configure(values=labels)
        self.dest_var.set(current)

    def _on_dest_selected(self, _evt=None) -> None:
        dest = getattr(self, "_dest_map", {}).get(self.dest_var.get())
        if dest:
            self.cfg["dest"] = dest
            save_config(self.cfg)
            self._refresh_dest_choices()

    def open_folder_picker(self) -> None:
        if not self.adb or not self.current:
            self.log("Cannot browse the phone right now — no device connected.")
            return
        dev = self.current

        win = tk.Toplevel(self)
        win.title("Phone files")
        win.transient(self)
        outer = ttk.Frame(win, padding=PAD)
        outer.pack(fill="both", expand=True)

        path_var = tk.StringVar(value=self.cfg.get("dest") or DEFAULT_DEST)
        ttk.Label(outer, textvariable=path_var, style="Sub.TLabel",
                  wraplength=520, justify="left").pack(anchor="w")

        list_frame = ttk.Frame(outer)
        list_frame.pack(fill="both", expand=True, pady=8)
        listing = tk.Listbox(list_frame, height=14, width=48, font=UI_LIST_10,
                             activestyle="none", selectmode="extended")
        listing.pack(side="left", fill="both", expand=True)
        bar = ttk.Scrollbar(list_frame, command=listing.yview)
        bar.pack(side="right", fill="y")
        listing.configure(yscrollcommand=bar.set)

        hint = ttk.Label(outer, text="Folders end with a slash. Double-click a folder to open.",
                         style="Sub.TLabel")
        hint.pack(anchor="w")

        state: dict = {"entries": [], "path": path_var.get()}

        def load(path: str) -> None:
            path = path.rstrip("/") or "/"
            state["path"] = path
            path_var.set(path)
            listing.delete(0, "end")
            entries = device_entries(self.adb, dev.serial, path)
            state["entries"] = entries
            if not entries:
                listing.insert("end", "(empty folder)")
            for name, _full, _is_dir in entries:
                listing.insert("end", name)

        def enter(_evt=None) -> None:
            sel = listing.curselection()
            if not sel or not state["entries"]:
                return
            name, full, is_dir = state["entries"][sel[0]]
            if is_dir:
                load(full)
            else:
                copy_to_pc()

        def up() -> None:
            parent = state["path"].rsplit("/", 1)[0] or "/"
            load(parent)

        def use_here() -> None:
            self.cfg["dest"] = state["path"]
            save_config(self.cfg)
            self._refresh_dest_choices()
            self.log(f"files will be saved to {state['path']}")
            win.destroy()

        def copy_to_pc() -> None:
            picked = [
                state["entries"][i]
                for i in listing.curselection()
                if i < len(state["entries"]) and not state["entries"][i][2]
            ]
            if not picked:
                self.log("Select one or more files (not folders) to copy to the PC.")
                return
            target = filedialog.askdirectory(
                title="Copy to which folder on the PC?",
                initialdir=str(Path.home() / "Downloads"),
                mustexist=False,
            )
            if not target:
                return
            remotes = [full for _n, full, _d in picked]
            win.destroy()
            self.start_pull(remotes, target)

        listing.bind("<Double-Button-1>", enter)
        row = ttk.Frame(outer)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Up", command=up).pack(side="left")
        ttk.Button(row, text="Open", command=enter).pack(side="left", padx=(8, 0))
        ttk.Button(row, text="Use this folder", command=use_here).pack(side="left", padx=(8, 0))
        ttk.Button(row, text="Copy to PC…", style="Go.TButton",
                   command=copy_to_pc).pack(side="left", padx=(8, 0))
        ttk.Button(row, text="Close", command=win.destroy).pack(side="right")

        win.geometry(f"+{self.winfo_rootx() + 60}+{self.winfo_rooty() + 70}")
        load(state["path"])

    def start_pull(self, remotes: list[str], target_dir: str) -> None:
        if self.busy:
            self.log("Busy with another job — try again in a moment.")
            return
        if not self.adb or not self.current:
            self.log("Cannot copy: no phone connected.")
            return
        dev = self.current
        self.q.put(("busy", True))

        def work() -> None:
            try:
                ok = pull_files_from_phone(self.adb, dev.serial, remotes,
                                           target_dir, self.log_threadsafe)
                self.log_threadsafe(
                    f"done — {ok} of {len(remotes)} file(s) copied to {target_dir}"
                )
            except Exception as exc:  # noqa: BLE001
                self.log_threadsafe(f"copy failed: {exc}")
            finally:
                self.q.put(("busy", False))

        threading.Thread(target=work, daemon=True).start()

    def send_files(self, paths: list[str]) -> None:
        if self.busy:
            self.log("Busy with another job — try again in a moment.")
            return
        if not self.adb:
            self.log("Cannot send: adb not found.")
            return
        if not self.current:
            self.log("Cannot send: no phone connected.")
            return

        files = [p for p in paths if os.path.isfile(p)]
        for p in paths:
            if os.path.isdir(p):
                self.log(f"skipped folder “{os.path.basename(p)}” "
                         "(v0.2 sends files, not folders)")
            elif not os.path.isfile(p):
                self.log(f"skipped “{p}” (not a file)")
        if not files:
            return

        dest = self.cfg.get("dest") or DEFAULT_DEST
        dev = self.current
        self._cancel = threading.Event()
        self._active_procs.clear()
        self._cancel_armed = True
        self.q.put(("busy", True))

        # Show the bar straight away so Cancel exists for the whole transfer,
        # not just once the first progress sample arrives.
        self._show_progress()
        try:
            batch = sum(os.path.getsize(f) for f in files)
            self.prog["value"] = 0
            self.prog_label.configure(text=f"0 B / {human_size(batch)}   0%")
        except OSError:
            pass

        cancel = self._cancel
        active = self._active_procs

        def report(done: int, total: int) -> None:
            self.q.put(("progress", (done, total)))

        def work() -> None:
            try:
                ok = push_files_to_phone(self.adb, dev.serial, files, dest,
                                         self.log_threadsafe, report,
                                         prefer_stream=self.cfg.get("transport") == "stream",
                                         cancel=cancel, active=active)
                if cancel.is_set():
                    self.log_threadsafe(
                        f"cancelled — {ok} of {len(files)} file(s) sent"
                    )
                else:
                    self.log_threadsafe(
                        f"done — {ok} of {len(files)} file(s) now in {dest}"
                    )
            except Exception as exc:  # noqa: BLE001
                self.log_threadsafe(f"send failed: {exc}")
            finally:
                self.q.put(("busy", False))

        threading.Thread(target=work, daemon=True).start()

    # ---------------- builds ----------------

    def refresh_builds(self, preserve: bool = True) -> None:
        folder = self.cfg.get("build_dir")
        previous = self.selected_apk
        self.apk_paths = scan_apks(folder)
        # Remember everything in the folder, not just the newest few shown in the
        # dropdown, so "what is new" can be answered accurately later.
        self._known_apks = {str(p) for p in scan_apks(folder, limit=500)}
        if not self.apk_paths:
            self.apk_combo.configure(values=[])
            # One message per state, not the same one twice: the dropdown says
            # what is missing, the line below says only where it looked.
            if folder:
                self.apk_combo.set("No .apk found")
                self.folder_label.configure(text=f"Nothing found in {folder}")
                self.folder_label.pack(anchor="w", pady=(8, 0))
            else:
                self.apk_combo.set("No build folder yet")
                self.folder_label.pack_forget()
            self.selected_apk = None
            # This can run after _fit_window has already sized the window, and
            # the line we just packed makes the form taller than that size.
            self._grow_to_fit()
            return
        labels = [f"{p.name}   ·   {human_time(p.stat().st_mtime)}" for p in self.apk_paths]
        self.apk_combo.configure(values=labels)

        index = 0
        if preserve and previous is not None:
            for i, path in enumerate(self.apk_paths):
                if Path(path) == Path(previous):
                    index = i
                    break
        self.apk_combo.current(index)
        self.selected_apk = self.apk_paths[index]
        # A folder that works needs no label: the dropdown is the answer. The
        # path is in the Activity log whenever it changed.
        self.folder_label.pack_forget()

    def reload_builds(self) -> None:
        """Rescan the build folder on demand; a new build appears without touching Folder…"""
        folder = self.cfg.get("build_dir")
        if not folder:
            self.log("No build folder set yet — press Folder… once.")
            return
        # Diff against everything the app knew before, not against the capped
        # list in the dropdown, otherwise the file that just fell off the end
        # looks newly added.
        before = set(self._known_apks)
        self.refresh_builds(preserve=False)     # an explicit refresh selects the newest
        new = self._known_apks - before
        if not self.apk_paths:
            self.log("Rescanned — no .apk files in that folder.")
        elif new:
            names = ", ".join(sorted(Path(p).name for p in new))
            self.log(f"Rescanned — {len(self.apk_paths)} APK(s); new: {names}")
        else:
            self.log(f"Rescanned — {len(self.apk_paths)} APK(s), nothing new.")

    def _on_apk_selected(self, _evt=None) -> None:
        idx = self.apk_combo.current()
        if 0 <= idx < len(self.apk_paths):
            self.selected_apk = self.apk_paths[idx]

    def choose_folder(self) -> None:
        start = self.cfg.get("build_dir") or str(Path.home())
        folder = filedialog.askdirectory(title="Folder where your builds land", initialdir=start)
        if folder:
            self.cfg["build_dir"] = folder
            save_config(self.cfg)
            self.log(f"build folder is now {folder}")
            self.refresh_builds()

    def choose_apk_file(self) -> None:
        start = self.cfg.get("build_dir") or str(Path.home())
        path = filedialog.askopenfilename(
            title="Pick an APK", initialdir=start, filetypes=[("Android package", "*.apk")]
        )
        if not path:
            return
        self.cfg["build_dir"] = str(Path(path).parent)
        save_config(self.cfg)
        self.selected_apk = Path(path)
        self.apk_combo.set(f"{Path(path).name}   ·   (chosen file)")
        self.log(f"selected {Path(path).name} from {Path(path).parent}")

    # ---------------- actions ----------------

    def install(self) -> None:
        if self.busy:
            return
        if not self.adb:
            self.log("Cannot install: adb not found.")
            return
        if not self.current:
            self.log("Cannot install: no phone detected.")
            return
        apk = self.selected_apk
        if not apk or not Path(apk).is_file():
            self.log("Cannot install: no APK selected.")
            return

        dev = self.current
        self.q.put(("busy", True))
        self.log(f"installing {Path(apk).name} on {dev.model} …")

        def work() -> None:
            try:
                pkg = None
                if self.aapt2:
                    rc, out = run([self.aapt2, "dump", "packagename", str(apk)])
                    if rc == 0 and out.strip():
                        pkg = out.strip().splitlines()[-1].strip()

                cmd = [self.adb, "-s", dev.serial, "install", "-r", "-d", str(apk)]
                p = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace",
                    **NO_WINDOW,
                )
                assert p.stdout is not None
                for line in p.stdout:
                    line = line.strip()
                    if line:
                        self.log_threadsafe("  " + line)
                code = p.wait(timeout=300)

                if code == 0:
                    if pkg:
                        rc2, out2 = run(
                            [self.adb, "-s", dev.serial, "shell", "dumpsys", "package", pkg]
                        )
                        for ln in out2.splitlines():
                            if "versionName=" in ln:
                                self.log_threadsafe("installed " + ln.strip().split()[-1])
                                break
                    self.log_threadsafe("done.")
                    self.q.put(("installed", pkg))
                else:
                    self.log_threadsafe(f"install failed (exit {code})")
                    self.q.put(("installed", None))
            except Exception as exc:  # noqa: BLE001
                self.log_threadsafe(f"install error: {exc}")
                self.q.put(("installed", None))
            finally:
                self.q.put(("busy", False))

        threading.Thread(target=work, daemon=True).start()

    def _on_installed(self, pkg: str | None) -> None:
        self.last_pkg = pkg
        if pkg:
            self.launch_btn.configure(state="normal")
        else:
            self.launch_btn.configure(state="disabled")
        self.refresh_builds()

    def launch_app(self) -> None:
        if not (self.adb and self.current and self.last_pkg):
            return
        dev, pkg = self.current, self.last_pkg

        def work() -> None:
            run([self.adb, "-s", dev.serial, "shell",
                 "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"])
            self.log_threadsafe(f"launched {pkg}")

        threading.Thread(target=work, daemon=True).start()

    # ---------------- updates ----------------

    def _restore_update_note(self) -> None:
        """Offer the release the last check found. Never goes online by itself."""
        tag = self.cfg.get("latest_release")
        stamp = self.cfg.get("update_checked")
        if tag and stamp and is_newer(tag):
            self._offer_update(tag)

    def _offer_update(self, tag: str, url: str = "") -> None:
        """The only trace a check leaves in the window: one footer button, and
        only while there is something to offer. Steady state shows nothing."""
        self._release_url = url or RELEASES_PAGE
        self.update_offer.configure(text=f"{tag} available ")
        if not self.update_offer.winfo_ismapped():
            self.update_offer.pack(side="right", padx=(0, 8))
        self._grow_to_fit()

    def _hide_update_offer(self) -> None:
        self.update_offer.pack_forget()

    def _open_release_page(self) -> None:
        self._open_release(getattr(self, "_release_url", RELEASES_PAGE))

    def check_updates(self) -> None:
        """Ask GitHub for the newest release. The one deliberate network call.
        Reached from the About dialog, which is where its answer is written."""
        if getattr(self, "_updating", False):
            return
        self._updating = True
        self._about_check_ready(running=True)
        self.log("checking github.com for a newer release…")

        def work() -> None:
            try:
                info = latest_release()
            except Exception as exc:  # noqa: BLE001 - defensive: latest_release should not raise
                info = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "via": ""}
            self.q.put(("update", info))

        threading.Thread(target=work, daemon=True).start()

    def _on_update(self, info: dict) -> None:
        self._updating = False
        via = info.get("via") or "github.com"
        self._about_check_ready()

        if not info.get("ok"):
            reason = update_error_hint(info.get("error"))
            self.log(f"update check failed: {reason} (via {via})")
            self._set_about_verdict(f"Could not reach GitHub: {reason}")
            return

        tag = info.get("tag") or f"v{VERSION}"
        url = info.get("url") or RELEASES_PAGE
        self.cfg["latest_release"] = tag
        self.cfg["update_checked"] = int(time.time())
        save_config(self.cfg)

        # The verdict is one line, and it lives in the About dialog. The release
        # page has the files, the notes and the dates; the link goes there.
        if info.get("newer"):
            self.log(f"update available: {tag} (you are on v{VERSION}, via {via})")
            self._offer_update(tag, url)
            self._set_about_verdict(f"A newer version is ready ({tag}).")
        else:
            self.log(f"no update needed: {tag} is the newest release (via {via})")
            self._hide_update_offer()
            # Your own version, not the tag: while a dev build runs ahead of
            # everything published, "up to date (v0.5.0)" reads like a downgrade.
            self._set_about_verdict(f"You are up to date (v{VERSION}).")

    def _place_dialog(self, win: tk.Toplevel, min_w: int) -> None:
        """Measure, place, then show - in that order.

        Placing after the window is mapped let the WM draw it once in its own
        spot before our position took effect: a hop too quick to read but real.
        Held withdrawn until then, so nothing is ever drawn in the wrong place.
        Only the position is set - the size stays Tk's, because these dialogs
        change their own text and a fixed size would clip what comes next.
        """
        win.update_idletasks()
        w = max(win.winfo_reqwidth(), min_w)
        x = self.winfo_rootx() + max(0, (self.winfo_width() - w) // 2)
        y = self.winfo_rooty() + 60
        win.geometry(f"+{x}+{y}")
        win.deiconify()
        win.lift()

    def open_about(self) -> None:
        """Everything there is to know about this app, in one small dialog."""
        existing = getattr(self, "_about_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            return

        if self.state() == "withdrawn":
            self.deiconify()

        win = tk.Toplevel(self)
        self._about_win = win
        win.title(f"{APP_NAME} {VERSION} · about")
        win.transient(self)
        win.resizable(False, False)
        win.withdraw()

        outer = ttk.Frame(win, padding=PAD)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text=f"{APP_NAME} {VERSION}", style="Head.TLabel").pack(anchor="w")
        ttk.Label(outer, text="Phone and PC, one click, no cable.",
                  style="Sub.TLabel").pack(anchor="w", pady=(2, 0))
        ttk.Label(outer, text="MIT license. No relay, no cloud: transfers stay on your LAN.",
                  style="Sub.TLabel", wraplength=400, justify="left").pack(anchor="w", pady=(2, 0))

        self._about_verdict = ttk.Label(outer, text="", style="Sub.TLabel",
                                        wraplength=400, justify="left")
        self._about_verdict.pack(anchor="w", pady=(12, 0))
        self._set_about_verdict()          # from the cache: opening this never goes online

        row = ttk.Frame(outer)
        row.pack(fill="x", pady=(10, 0))
        self._about_check = ttk.Label(row, text="check for updates", style="Link.TLabel",
                                      cursor="hand2")
        self._about_check.pack(side="left")
        self._about_check.bind("<Button-1>", lambda _e: self.check_updates())
        release_link = ttk.Label(row, text="release page", style="Link.TLabel", cursor="hand2")
        release_link.pack(side="left", padx=(18, 0))
        release_link.bind("<Button-1>", lambda _e: self._open_release(RELEASES_PAGE))
        ttk.Button(row, text="Close", command=win.destroy).pack(side="right")

        self._place_dialog(win, 380)

    def _set_about_verdict(self, text: str | None = None) -> None:
        """The release line inside About. Read from config unless told otherwise."""
        if text is None:
            tag = self.cfg.get("latest_release")
            stamp = self.cfg.get("update_checked")
            if not tag or not stamp:
                text = "Never checked for a newer release."
            elif is_newer(tag):
                text = f"A newer version is ready ({tag})."
            else:
                text = f"You are up to date (v{VERSION})."
        verdict = getattr(self, "_about_verdict", None)
        if verdict is not None and verdict.winfo_exists():
            verdict.configure(text=text)

    def _about_check_ready(self, running: bool = False) -> None:
        """The link that starts the check, in both of its states."""
        link = getattr(self, "_about_check", None)
        if link is None or not link.winfo_exists():
            return
        link.configure(text="checking…" if running else "check for updates",
                       cursor="watch" if running else "hand2")

    def _open_release(self, url: str) -> None:
        if open_in_browser(url):
            self.log("opened the release page in your browser")
        else:
            self.log(f"no browser opened - the link is {url}")

    # ---------------- tray / lifecycle ----------------

    def _start_tray(self) -> None:
        try:
            import pystray
            from PIL import Image
        except Exception as exc:  # noqa: BLE001
            self.log(f"tray unavailable: {exc}")
            self.tray = None
            return

        image = build_icon_image(64)
        # Two items, and on Linux both clicks open this menu: the appindicator
        # backend sets HAS_DEFAULT_ACTION = False, so a tray icon there cannot
        # tell left from right. "Show" therefore has to stay in the menu - a
        # window minimised to the tray with only "Exit" to come back to could
        # never be restored except by starting a second instance. On Windows a
        # single left click activates the default item, which is this one.
        menu = pystray.Menu(
            pystray.MenuItem("Show adbBridge", self._tray_show, default=True),
            pystray.MenuItem("Exit…", self._tray_exit),
        )
        self.tray = pystray.Icon(APP_NAME, image, APP_NAME, menu)
        threading.Thread(target=self.tray.run, daemon=True).start()

    # Tray callbacks arrive on pystray's thread; touching Tk from there can
    # crash, so they only post a message and the main loop does the work.
    def _tray_show(self, *_args) -> None:
        self.q.put(("ui_show", None))

    def _tray_exit(self, *_args) -> None:
        # The tray is one careless click from ending the app, so it asks first.
        self.q.put(("ui_quit", None))

    def minimize_to_tray(self) -> None:
        if not getattr(self, "tray", None):
            # No tray icon to come back from: hiding the window would lose the
            # app. Minimise to the desktop's taskbar/window list instead.
            self.iconify()
            return
        self.withdraw()
        try:
            self.tray.notify("Still running in the tray.", APP_NAME)
        except Exception:
            pass

    def show_window(self) -> None:
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass
        self.refresh_devices(quiet=True)
        # Coming back from the tray is usually "I built something new" — rescan,
        # but keep the current pick if it is still there.
        self.refresh_builds(preserve=True)

    def _confirm_exit(self) -> None:
        """The tray's Exit… asks first: one careless click should not end the app."""
        existing = getattr(self, "_exit_win", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            return

        win = tk.Toplevel(self)
        self._exit_win = win
        win.title(f"{APP_NAME} · exit")
        win.transient(self)
        win.resizable(False, False)
        win.withdraw()

        outer = ttk.Frame(win, padding=PAD)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Exit adbBridge?", style="Head.TLabel").pack(anchor="w")
        if self.busy:
            # The one case where the answer is not obvious: something is mid-flight.
            ttk.Label(outer, text="A transfer is in progress - exiting will stop it.",
                      style="Sub.TLabel", wraplength=360, justify="left").pack(
                      anchor="w", pady=(4, 0))

        row = ttk.Frame(outer)
        row.pack(fill="x", pady=(14, 0))
        ttk.Button(row, text="Stay", command=win.destroy).pack(side="left")
        ttk.Button(row, text="Exit ", style="Go.TButton", command=self._do_exit).pack(side="right")

        self._place_dialog(win, 300)

    def _do_exit(self) -> None:
        win = getattr(self, "_exit_win", None)
        if win is not None and win.winfo_exists():
            win.destroy()
        self.quit_app()

    def quit_app(self) -> None:
        save_config(self.cfg)
        if getattr(self, "tray", None):
            try:
                self.tray.stop()
            except Exception:
                pass
        self.destroy()


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------

def main() -> None:
    if IS_WINDOWS:
        # Tk 9 does its own DPI handling. Forcing system-DPI awareness on top of
        # it made ttk buttons measure their label a glyph short at 175% scaling
        # and clip the last letter, so the default here is to leave it alone.
        mode = os.environ.get("PHONEBRIDGE_DPI", "auto").lower()
        try:
            import ctypes

            if mode == "system":
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            elif mode == "pmv2":
                ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)
        except Exception:
            pass
    app = AdbBridge()
    app.mainloop()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--make-icon":
        # .ico for Windows, .png for the Linux desktop entry.
        out = sys.argv[2] if len(sys.argv) > 2 else ("app.ico" if IS_WINDOWS else "app.png")
        if out.lower().endswith(".png"):
            build_icon_image(256).save(out)
        else:
            save_ico(out)
        print(f"icon written: {out}")
    else:
        main()
