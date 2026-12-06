@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0frontend"
where npm >nul 2>nul
if errorlevel 1 (
  echo [MailAgent Hub] 没有找到 Node.js / npm。请先安装 Node.js 18 或更高版本：https://nodejs.org
  if /I not "%~1"=="nopause" pause
  exit /b 1
)
if not exist "node_modules" (
  echo [MailAgent Hub] 安装前端依赖，首次约需 1 分钟 ...
  call npm install --no-audit --no-fund
  if errorlevel 1 goto :fail
)
echo [MailAgent Hub] 构建前端 ...
call npm run build
if errorlevel 1 goto :fail
echo [MailAgent Hub] 前端构建完成：frontend\dist
if /I not "%~1"=="nopause" pause
exit /b 0
:fail
echo [MailAgent Hub] 前端构建失败，请查看上面的报错。
if /I not "%~1"=="nopause" pause
exit /b 1
