# PyInstaller runtime hook: 在任意代码 import cv2（OpenCV 自带 OpenSSL）之前先初始化 stdlib ssl。
import sys

if getattr(sys, "frozen", False):
    try:
        import ssl  # noqa: F401
    except ImportError:
        pass
