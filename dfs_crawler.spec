# -*- mode: python ; coding: utf-8 -*-
import os, sys

rapidocr_path = os.path.join(
    os.path.dirname(__import__('rapidocr_onnxruntime').__file__)
)

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[('/opt/homebrew/bin/adb', '.')],
    datas=[
        (rapidocr_path, 'rapidocr_onnxruntime'),
    ],
    hiddenimports=['rapidocr_onnxruntime'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas,
    [],
    name='dfs_crawler',
    debug=False,
    strip=False,
    upx=False,
    console=True,
)
