@echo off
chcp 65001 >nul
where pythonw.exe >nul 2>&1
if not errorlevel 1 (
    start "" pythonw.exe "%~dp0capslock_plus.pyw" %*
    exit /b 0
)
where pyw.exe >nul 2>&1
if not errorlevel 1 (
    start "" pyw.exe -3 "%~dp0capslock_plus.pyw" %*
    exit /b 0
)
echo [错误] 未在 PATH 中找到 pythonw.exe，请先安装 Python 或检查环境变量。
pause
exit /b 1
