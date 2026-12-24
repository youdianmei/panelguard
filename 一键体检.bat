@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY="
where py >nul 2>nul
if %errorlevel%==0 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if %errorlevel%==0 set "PY=python"
)
if not defined PY (
  echo 未找到 Python 3。请先安装 https://www.python.org/downloads/ （勾选 Add Python to PATH），再重新双击本文件。
  pause
  exit /b 1
)
%PY% -m panelguard.quickstart %*
echo.
pause
