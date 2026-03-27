# -*- mode: python ; coding: utf-8 -*-
# 生成带窗口的 macOS .app：python -m PyInstaller dfs_crawler_app.spec
import os

rapidocr_path = os.path.join(
    os.path.dirname(__import__('rapidocr_onnxruntime').__file__)
)

a = Analysis(
    ['gui_app.py'],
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
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='DFS Crawler',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
app = BUNDLE(
    exe,
    name='DFS Crawler.app',
    icon=None,
    bundle_identifier='com.dfs.crawler.gui',
    info_plist={
        'NSPrincipalClass': 'NSApplication',
        'NSHighResolutionCapable': True,
    },
)
