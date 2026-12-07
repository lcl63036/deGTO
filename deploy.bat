@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

REM ============================================
REM   GTO策略学习 - 一键打包发布到生产环境
REM   前端构建 + 重启 CardTable 服务 + 健康检查
REM ============================================

set NSSM=D:\nssm\nssm-2.24\win64\nssm.exe
set PROJ=d:\MyProject\de-poker
set BACKEND_PORT=8003
set SERVICE=CardTable

echo.
echo [1/3] 正在打包前端 (npm run build)...
cd /d "%PROJ%\frontend"
call npm run build
if errorlevel 1 (
    echo [ERROR] 前端构建失败！
    pause
    exit /b 1
)
echo [OK] 前端打包完成。

echo.
echo [2/3] 正在重启生产服务 (%SERVICE%)...
"%NSSM%" restart %SERVICE% >nul 2>&1
echo 等待服务启动 (6秒)...
timeout /t 6 /nobreak >nul

echo.
echo [3/3] 健康检查...

REM 检查前端页面
for /f "delims=" %%a in ('curl -s -o nul -w "%%{http_code}" "http://127.0.0.1:%BACKEND_PORT%/"') do set FRONT_CODE=%%a
echo 前端页面: HTTP %FRONT_CODE%

REM 检查后端 API
for /f "delims=" %%a in ('curl -s -o nul -w "%%{http_code}" "http://127.0.0.1:%BACKEND_PORT%/api/health"') do set API_CODE=%%a
echo 后端 API: HTTP %API_CODE%

echo.
if "%FRONT_CODE%"=="200" if "%API_CODE%"=="200" (
    echo ============================================
    echo   [SUCCESS] 发布完成！
    echo   本地访问: http://127.0.0.1:%BACKEND_PORT%
    echo ============================================
) else (
    echo [WARN] 健康检查未通过，请手动检查服务状态。
    echo   可用命令: "%NSSM%" status %SERVICE%
)

echo.
pause
