# -*- mode: python ; coding: utf-8 -*-
# Windows 打包：在 Windows 上执行 PyInstaller -y gui_qt_win.spec
# （macOS 无法交叉编译出 .exe，需在 Win 本机或 CI 的 windows runner 上构建。）
import os
import importlib.util
import shutil

_spec = globals().get("SPEC")
SPEC_ROOT = os.path.dirname(os.path.abspath(_spec)) if _spec else os.getcwd()

rapidocr_path = os.path.dirname(__import__("rapidocr_onnxruntime").__file__)

import paddlex

_pdx_root = os.path.dirname(paddlex.__file__)
_pdx_configs = os.path.join(_pdx_root, "configs")

datas = [(rapidocr_path, "rapidocr_onnxruntime")]
if os.path.isdir(_pdx_configs):
    datas.append((_pdx_configs, "paddlex/configs"))

hiddenimports = [
    "rapidocr_onnxruntime",
    "paddleocr",
    "paddleocr._pipelines.ocr",
    "paddlex.inference.pipelines.ocr",
    "paddlex.inference.pipelines.paddleocr_vl",
    "paddlex.inference.pipelines.paddleocr_vl.pipeline",
    "ssl",
    "_ssl",
    "certifi",
]

_binaries = []
_adb = shutil.which("adb")
if _adb and os.path.isfile(_adb):
    _binaries.append((_adb, "."))

_ssl_spec = importlib.util.find_spec("_ssl")
if _ssl_spec and getattr(_ssl_spec, "origin", None) and os.path.isfile(_ssl_spec.origin):
    _binaries.append((_ssl_spec.origin, "."))

a = Analysis(
    ["gui_qt.py"],
    pathex=[],
    binaries=_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[
        os.path.join(SPEC_ROOT, "pyi_rth_ssl_first.py"),
        os.path.join(SPEC_ROOT, "pyi_rth_certifi.py"),
    ],
    excludes=[],
    noarchive=True,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DFS Crawler",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="DFS Crawler",
)
