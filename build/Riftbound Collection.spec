# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['C:/Users/k0s/Desktop/TCG project/app.py'],
    pathex=[],
    binaries=[],
    datas=[('C:/Users/k0s/Desktop/TCG project/ui', 'ui'), ('C:/Users/k0s/Desktop/TCG project/build/seed', 'seed')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'unittest'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Riftbound Collection',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:/Users/k0s/Desktop/TCG project/ui/icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Riftbound Collection',
)
