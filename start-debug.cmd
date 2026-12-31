@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [错误] 未找到程序虚拟环境：.venv\Scripts\python.exe
    echo 请先运行一次：py -3 -m venv .venv 然后安装依赖，或查看 README.md。
    pause
    exit /b 1
)
"%PY%" "%~dp0main.py" %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
    echo [信息] 程序已正常退出。
 ) else (
    echo [错误] 程序已退出，代码 %RC%。请查看上方错误信息。
)
pause
exit /b %RC%
