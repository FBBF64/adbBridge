# -*- mode: python ; coding: utf-8 -*-
# Linux build of adbBridge. tkinterdnd2 ships the tkdnd shared library inside
# the package, so it must be collected wholesale or drag-and-drop dies at run.
from PyInstaller.utils.hooks import collect_all

dtn_datas, dtn_binaries, dtn_hidden = collect_all("tkinterdnd2")

a = Analysis(
    ['adbbridge.py'],
    pathex=[],
    binaries=dtn_binaries,
    datas=[('app.png', '.')] + dtn_datas,
    hiddenimports=dtn_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

# The gi/Gtk3 hook (pulled in by pystray's AppIndicator backend) collects the
# whole system icon/cursor theme collection — hundreds of MB of 34 MB cursors.
# The app draws its own icon with PIL and needs none of it.
_JUNK_PREFIXES = ("share/icons", "share/cursors", "share/themes", "share/gtk-3.0",
                  "share/glib-2.0", "share/sounds", "share/backgrounds")
a.datas = [d for d in a.datas if not str(d[0]).startswith(_JUNK_PREFIXES)]
a.binaries = [d for d in a.binaries if not str(d[0]).startswith(_JUNK_PREFIXES)]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='adbBridge',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['app.png'],
)
