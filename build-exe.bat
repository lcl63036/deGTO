@echo off
chcp 65001 >nul
setlocal

REM ============================================
REM   GTO策略学习 - 打包为免安装 Windows 可执行目录
REM   产物: backend\dist\CardTable\CardTable.exe
REM ============================================

set PROJ=%~dp0
set PY=%PROJ%backend\.venv\Scripts\python.exe
set OUT=%PROJ%backend\dist\CardTable

echo [1/4] 构建前端...
cd /d "%PROJ%frontend"
call npm run build
if errorlevel 1 (
    echo [ERROR] 前端构建失败
    pause
    exit /b 1
)

echo [2/4] PyInstaller 打包 exe...
cd /d "%PROJ%backend"
"%PY%" -m PyInstaller --noconfirm --clean --onedir --name CardTable --paths . run.py
if errorlevel 1 (
    echo [ERROR] PyInstaller 打包失败
    pause
    exit /b 1
)

echo [3/4] 拷贝前端静态资源...
if exist "%OUT%\frontend" rmdir /s /q "%OUT%\frontend"
mkdir "%OUT%\frontend"
xcopy "%PROJ%frontend\dist" "%OUT%\frontend\dist" /e /i /y >nul
if errorlevel 1 (
    echo [ERROR] 前端资源拷贝失败
    pause
    exit /b 1
)

echo [4/4] 打包完成
echo.
echo 产物目录: %OUT%
echo 启动方式: %OUT%\CardTable.exe
echo 本机访问: http://127.0.0.1:8003
echo 注意: 拷走部署时请完整拷贝整个 CardTable 文件夹
pause
