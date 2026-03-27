# -*- mode: python ; coding: utf-8 -*-
import os

# 冻结 App 内 requests/urllib3 需要 ssl；_ssl.so 依赖 Homebrew OpenSSL 动态库，需一并打入
def _openssl_dylibs():
    out = []
    for base in (
        "/opt/homebrew/opt/openssl@3/lib",
        "/usr/local/opt/openssl@3/lib",
    ):
        ssl_lib = os.path.join(base, "libssl.3.dylib")
        crypto = os.path.join(base, "libcrypto.3.dylib")
        if os.path.isfile(ssl_lib) and os.path.isfile(crypto):
            out.append((ssl_lib, "."))
            out.append((crypto, "."))
            break
    return out


_spec = globals().get("SPEC")
SPEC_ROOT = os.path.dirname(os.path.abspath(_spec)) if _spec else os.getcwd()

rapidocr_path = os.path.dirname(__import__('rapidocr_onnxruntime').__file__)

# PaddleOCR 3.x 走 PaddleX，必须带上 configs（含 pipelines/OCR.yaml），否则报 pipeline (OCR) does not exist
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
    'ssl',
    '_ssl',
    'certifi',
]

_binaries = []
for _adb in ("/opt/homebrew/bin/adb", "/usr/local/bin/adb"):
    if os.path.isfile(_adb):
        _binaries.append((_adb, "."))
        break
_binaries.extend(_openssl_dylibs())

# 确保 _ssl 扩展打入（部分环境下仅靠 Analysis 会缺链）
import importlib.util

_ssl_spec = importlib.util.find_spec("_ssl")
if _ssl_spec and getattr(_ssl_spec, "origin", None) and os.path.isfile(_ssl_spec.origin):
    _binaries.append((_ssl_spec.origin, "."))

a = Analysis(
    ['gui_qt.py'],
    pathex=[],
    binaries=_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[
        os.path.join(SPEC_ROOT, 'pyi_rth_ssl_first.py'),
        os.path.join(SPEC_ROOT, 'pyi_rth_certifi.py'),
    ],
    excludes=[],
    noarchive=True,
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
