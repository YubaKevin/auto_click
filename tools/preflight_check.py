#!/usr/bin/env python3
"""
打包前自检：SSL、HTTPS、项目模块、PyQt6（不启动窗口）。
失败则 exit 1，供 build.sh 中止打包。
"""
from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

# 项目根 = tools/ 上一级
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ok(msg: str) -> None:
    print(f"  [OK] {msg}")


def _fail(msg: str) -> None:
    print(f"  [FAIL] {msg}", file=sys.stderr)


def check_ssl() -> bool:
    try:
        import ssl

        v = ssl.OPENSSL_VERSION
        _ok(f"ssl: {v}")
        import _ssl  # noqa: F401

        _ok("_ssl 扩展可加载")
        return True
    except Exception as e:
        _fail(f"ssl/_ssl: {e}")
        return False


def check_requests() -> bool:
    try:
        import requests

        # 与 perceive 一致，走 requests 的 HTTPS
        r = requests.get("https://dashscope.aliyuncs.com/", timeout=15)
        _ok(f"requests + HTTPS: {r.status_code} (dashscope)")
        return True
    except Exception as e:
        _fail(f"requests: {e}")
        return False


def check_crawler_imports() -> bool:
    ok = True
    for mod in (
        "crawler.config",
        "crawler.device",
        "crawler.state",
        "crawler.manifest",
        "crawler.perceive",
        "crawler.crawler",
    ):
        try:
            importlib.import_module(mod)
            _ok(f"import {mod}")
        except Exception as e:
            _fail(f"import {mod}: {e}")
            ok = False
    return ok


def check_pyqt6() -> bool:
    try:
        import PyQt6.QtCore  # noqa: F401
        import PyQt6.QtWidgets  # noqa: F401

        _ok("PyQt6 可导入")
        return True
    except Exception as e:
        _fail(f"PyQt6: {e}")
        return False


def main() -> int:
    p = argparse.ArgumentParser(description="打包前自检")
    p.add_argument(
        "--skip-network",
        action="store_true",
        help="跳过 HTTPS / requests 外网检测（离线环境）",
    )
    args = p.parse_args()

    print("preflight_check: 环境", sys.executable)
    print("preflight_check: 项目根", ROOT)

    ok = True
    ok = check_ssl() and ok
    if not args.skip_network:
        ok = check_requests() and ok
    else:
        print("  [--skip-network] 已跳过外网 HTTPS")

    ok = check_crawler_imports() and ok
    ok = check_pyqt6() and ok

    if ok:
        print("preflight_check: 全部通过，可继续打包。")
        return 0
    print("preflight_check: 存在失败项，请修复后再打包。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
