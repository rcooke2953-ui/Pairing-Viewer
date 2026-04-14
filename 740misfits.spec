# -*- mode: python ; coding: utf-8 -*-
#
# 740 Misfits Race Manager — PyInstaller spec
#
# Build with:
#   pyinstaller 740misfits.spec
#
# Output: dist/740 Misfits Race Manager.exe

import os

block_cipher = None

a = Analysis(
    ['launcher.py'],
    pathex=['.'],
    binaries=[],
    datas=[
        # Bundle the entire templates folder
        ('templates', 'templates'),
    ],
    hiddenimports=[
        'flask',
        'flask.templating',
        'jinja2',
        'jinja2.ext',
        'werkzeug',
        'werkzeug.serving',
        'werkzeug.routing',
        'werkzeug.exceptions',
        'sqlite3',
        'click',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'matplotlib',
        'numpy',
        'PIL',
        'test',
        'unittest',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='740 Misfits Race Manager',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,            # compress the exe (UPX must be installed, or set False)
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,       # no console window — silent background server
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # icon='icon.ico',   # uncomment and add an .ico file to use a custom icon
)
