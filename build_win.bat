@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo === DFS Crawler Windows 打包 ===
echo 说明: 通义 API Key 可在程序界面填写，或设置用户环境变量 DASHSCOPE_API_KEY。
echo.

if not exist ".venv312\Scripts\activate.bat" (
  echo [错误] 未找到 .venv312。请在项目根目录创建虚拟环境并安装依赖:
  echo   py -3.12 -m venv .venv312
  echo   .venv312\Scripts\activate
  echo   pip install -r requirements.txt
  exit /b 1
)

call .venv312\Scripts\activate.bat

if "%PREFLIGHT_SKIP_NETWORK%"=="1" (
  python tools\preflight_check.py --skip-network
) else (
  python tools\preflight_check.py
)
if errorlevel 1 exit /b 1

echo === 清理旧构建 ===
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo === PyInstaller ===
python -m PyInstaller -y gui_qt_win.spec
if errorlevel 1 exit /b 1

echo.
echo === 完成 ===
echo 输出目录: %cd%\dist\DFS Crawler\
echo 运行: dist\DFS Crawler\DFS Crawler.exe
endlocal
