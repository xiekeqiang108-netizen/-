@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if not exist ".venv\Scripts\python.exe" (
  echo 未找到虚拟环境。请先按照安装指南安装 Python 3.12 并运行安装脚本。
  pause
  exit /b 2
)
set PYTHONIOENCODING=utf-8
".venv\Scripts\python.exe" -m app.preflight_zh
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
