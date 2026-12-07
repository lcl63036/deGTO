@echo off
chcp 65001 >nul
echo ============================================
echo   GTO策略学习 DEV mode starting...
echo   Backend:  http://127.0.0.1:8003  (hot reload)
echo   Frontend: http://127.0.0.1:5173  (hot reload)
echo ============================================

start "CardTable Dev Backend :8003" cmd /k "cd /d d:\MyProject\de-poker\backend && .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8003"

timeout /t 3 /nobreak >nul

start "CardTable Dev Frontend :5173" cmd /k "cd /d d:\MyProject\de-poker\frontend && npm run dev"

echo.
echo Dev environment started!
echo   Backend:  http://127.0.0.1:8003
echo   Frontend: http://127.0.0.1:5173
echo.
echo Close the two popup windows to stop.
pause >nul
