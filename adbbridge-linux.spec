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
