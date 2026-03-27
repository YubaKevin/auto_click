# PyInstaller runtime hook: 冻结环境下为 HTTPS 指定 CA 包路径
import os
import sys

if getattr(sys, "frozen", False):
    try:
        import certifi

        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
        os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
    except Exception:
        pass
