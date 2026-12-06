@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [MailAgent Hub] 还没有运行环境，请先双击 setup.bat
  pause
  exit /b 1
)
if not exist "frontend\dist\index.html" (
  echo [MailAgent Hub] 缺少前端构建产物，请先双击 setup.bat 或 build_frontend.bat
  pause
  exit /b 1
)
rem 带 console 参数时在当前窗口运行并显示日志（排查问题用）：start_desktop.bat console
if /I "%~1"=="console" (
  ".venv\Scripts\python.exe" -m desktop.app --debug
  exit /b %errorlevel%
)
start "" ".venv\Scripts\pythonw.exe" -m desktop.app
exit /b 0
