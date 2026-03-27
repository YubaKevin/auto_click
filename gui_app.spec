# -*- mode: python ; coding: utf-8 -*-
import os

rapidocr_path = os.path.dirname(__import__('rapidocr_onnxruntime').__file__)

import paddlex
_pdx_root = os.path.dirname(paddlex.__file__)
_pdx_configs = os.path.join(_pdx_root, 'configs')

datas = [(rapidocr_path, 'rapidocr_onnxruntime')]
if os.path.isdir(_pdx_configs):
    datas.append((_pdx_configs, 'paddlex/configs'))

hiddenimports = [
    'rapidocr_onnxruntime',
    'paddleocr',
    'paddleocr._pipelines.ocr',
    'paddlex.inference.pipelines.ocr',
    'paddlex.inference.pipelines.paddleocr_vl',
    'paddlex.inference.pipelines.paddleocr_vl.pipeline',
]

a = Analysis(
    ['gui_app.py'],
    pathex=[],
    binaries=[('/opt/homebrew/bin/adb', '.')],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='DFS Crawler',
    debug=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False,
    upx=False,
    name='DFS Crawler',
)
app = BUNDLE(
    coll,
    name='DFS Crawler.app',
    icon=None,
    bundle_identifier='com.dfs.crawler',
    info_plist={
        'CFBundleName': 'DFS Crawler',
        'CFBundleDisplayName': 'DFS Crawler',
        'CFBundleVersion': '1.0.0',
        'CFBundleShortVersionString': '1.0.0',
        'NSHighResolutionCapable': True,
    },
)
