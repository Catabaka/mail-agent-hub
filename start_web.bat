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
echo [MailAgent Hub] 网页模式：http://127.0.0.1:8000  ^(关闭本窗口或按 Ctrl+C 即退出并清理后台进程^)
".venv\Scripts\python.exe" -m desktop.app --no-window --port 8000 --open-browser
if errorlevel 1 pause
exit /b %errorlevel%
