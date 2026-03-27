#!/bin/bash
# DFS Crawler 打包脚本
set -e

cd "$(dirname "$0")"

echo "=== 激活虚拟环境 ==="
source .venv312/bin/activate

echo "=== 打包前自检（SSL / 通义域名 HTTPS / 项目模块 / PyQt6）==="
if [[ "${PREFLIGHT_SKIP_NETWORK:-}" == "1" ]]; then
  python tools/preflight_check.py --skip-network
else
  python tools/preflight_check.py
fi

echo "=== 清理旧的构建文件 ==="
rm -rf build dist ~/Library/Application\ Support/pyinstaller

echo "=== 开始打包 ==="
python -m PyInstaller -y gui_qt.spec

if [[ "$(uname -s)" == "Darwin" && -d "dist/DFS Crawler.app" ]]; then
    echo "=== 修复 macOS App 内 HTTPS/SSL（OpenSSL @loader_path + 重签）==="
    python tools/fix_mac_app_ssl.py "dist/DFS Crawler.app"
fi

echo "=== 打包完成 ==="
echo "App 位置: $(pwd)/dist/DFS Crawler.app"
echo "（仅自检、不打包：python tools/preflight_check.py）"

# 可选：直接打开
read -p "是否打开 App? (y/n) " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    open "dist/DFS Crawler.app"
fi
