@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo ===== MailAgent Hub 一次性安装 =====
if not exist ".venv\Scripts\python.exe" (
  echo [1/3] 创建 Python 虚拟环境 .venv ...
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3.10 -m venv .venv 2>nul
    if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
  ) else (
    python -m venv .venv
  )
) else (
  echo [1/3] 已存在 .venv，跳过创建
)
if not exist ".venv\Scripts\python.exe" (
  echo [MailAgent Hub] 创建虚拟环境失败。请先安装 Python 3.10 或更高版本：https://www.python.org
  pause
  exit /b 1
)
echo [2/3] 安装 Python 依赖 ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo [MailAgent Hub] 依赖安装失败。国内网络可先执行：set PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple 再重试
  pause
  exit /b 1
)
echo [3/3] 构建前端界面 ...
call "%~dp0build_frontend.bat" nopause
if errorlevel 1 (
  pause
  exit /b 1
)
echo.
echo ===== 安装完成。双击 start_desktop.bat 启动桌面应用 =====
pause
exit /b 0
