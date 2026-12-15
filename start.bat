@echo off
setlocal
set "ROOT=%~dp0"

if not exist "%ROOT%backend\.venv\Scripts\python.exe" (
  echo Backend virtual environment missing. Follow the Backend setup in README.md first.
  exit /b 1
)
if not exist "%ROOT%frontend\node_modules\.bin\vite.cmd" (
  echo Frontend dependencies missing. Run npm install in frontend first.
  exit /b 1
)

start "Weather Routing API" powershell.exe -NoExit -Command "Set-Location -LiteralPath '%ROOT%backend'; & '.\.venv\Scripts\python.exe' manage.py runserver 127.0.0.1:8000"
start "Weather Routing Frontend" powershell.exe -NoExit -Command "Set-Location -LiteralPath '%ROOT%frontend'; npm run dev -- --host 127.0.0.1"

echo Backend: http://127.0.0.1:8000
echo Frontend: http://127.0.0.1:5173
endlocal
