#!/usr/bin/env python3
"""
PyInstaller 在 macOS 上打的 .app 常出现「SSL module is not available」：
从 Finder 启动时 DYLD_* 被忽略，_ssl.so 若仍指向 /opt/homebrew/... 可能加载失败。

将 Homebrew 的 libssl.3 / libcrypto.3 拷到与 _ssl*.so 同目录，并把对 OpenSSL 的引用改为
@loader_path/...（含 @rpath/...：.app 主程序常无 LC_RPATH，@rpath 无法解析会导致 ssl 模块不可用）。
最后对 .app 做 ad-hoc 重签。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

OPENSSL_LIB_DIRS = (
    Path("/opt/homebrew/opt/openssl@3/lib"),
    Path("/usr/local/opt/openssl@3/lib"),
)


def _run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True)


def _parse_otool_dep_paths(otool_out: str) -> list[str]:
    paths: list[str] = []
    for line in otool_out.splitlines():
        line = line.strip()
        if not line or line.endswith(":"):
            continue
        part = line.split()[0]
        if part.endswith(".dylib"):
            paths.append(part)
    return paths


def _chmod_rw(p: Path) -> None:
    if p.is_file():
        p.chmod(p.stat().st_mode | 0o200)


def _safe_install_name_change(target: Path, old: str, new: str) -> None:
    try:
        _run(["install_name_tool", "-change", old, new, str(target)])
    except subprocess.CalledProcessError:
        pass


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: fix_mac_app_ssl.py path/to/App.app", file=sys.stderr)
        return 1
    app = Path(sys.argv[1]).resolve()
    if not app.is_dir() or not str(app).endswith(".app"):
        print("not an .app bundle:", app, file=sys.stderr)
        return 1

    # 所有 _ssl 副本都要能加载 OpenSSL；Homebrew 构建的 _ssl 常带 @rpath，而 .app 主程序往往无 LC_RPATH，必须改为 @loader_path
    ssl_sos = sorted(app.rglob("_ssl*.so"))
    if not ssl_sos:
        print("fix_mac_app_ssl: no _ssl*.so under bundle, skip")
        return 0

    odir = None
    for d in OPENSSL_LIB_DIRS:
        s, c = d / "libssl.3.dylib", d / "libcrypto.3.dylib"
        if s.is_file() and c.is_file():
            odir = d
            break
    if odir is None:
        print("fix_mac_app_ssl: openssl@3 not found under Homebrew paths, skip", file=sys.stderr)
        return 0

    src_ssl = odir / "libssl.3.dylib"
    src_crypto = odir / "libcrypto.3.dylib"

    by_parent: dict[Path, list[Path]] = defaultdict(list)
    for ssl_so in ssl_sos:
        by_parent[ssl_so.parent].append(ssl_so)

    for parent, sos in sorted(by_parent.items(), key=lambda x: str(x[0])):
        dst_ssl = parent / "libssl.3.dylib"
        dst_crypto = parent / "libcrypto.3.dylib"
        for dst in (dst_ssl, dst_crypto):
            if dst.exists():
                _chmod_rw(dst)
                dst.unlink()
        shutil.copy2(src_ssl, dst_ssl)
        shutil.copy2(src_crypto, dst_crypto)

        _run(["install_name_tool", "-id", "@loader_path/libcrypto.3.dylib", str(dst_crypto)])
        _run(["install_name_tool", "-id", "@loader_path/libssl.3.dylib", str(dst_ssl)])

        ssl_ot = subprocess.check_output(["otool", "-L", str(dst_ssl)], text=True)
        for old in _parse_otool_dep_paths(ssl_ot):
            if "libcrypto" in old and old.startswith("/"):
                _safe_install_name_change(dst_ssl, old, "@loader_path/libcrypto.3.dylib")

        for ssl_so in sos:
            _chmod_rw(ssl_so)
            so_ot = subprocess.check_output(["otool", "-L", str(ssl_so)], text=True)
            for old in _parse_otool_dep_paths(so_ot):
                if old.startswith("@rpath/") and "libssl.3.dylib" in old:
                    _safe_install_name_change(ssl_so, old, "@loader_path/libssl.3.dylib")
                elif old.startswith("@rpath/") and "libcrypto.3.dylib" in old:
                    _safe_install_name_change(ssl_so, old, "@loader_path/libcrypto.3.dylib")
                elif old.startswith("/") and "libssl.3.dylib" in old:
                    _safe_install_name_change(ssl_so, old, "@loader_path/libssl.3.dylib")
                elif old.startswith("/") and "libcrypto.3.dylib" in old:
                    _safe_install_name_change(ssl_so, old, "@loader_path/libcrypto.3.dylib")
            print("fix_mac_app_ssl: patched", ssl_so.relative_to(app))

    try:
        _run(["codesign", "--force", "--deep", "-s", "-", str(app)])
        print("fix_mac_app_ssl: codesign --force --deep -s -", app.name)
    except subprocess.CalledProcessError as e:
        print("fix_mac_app_ssl: codesign failed (可手动执行):", e, file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
