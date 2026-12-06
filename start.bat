@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==============================================================
echo  RPG Maker Universal TTS (Direct In-Game Russian Voiceover)
echo ==============================================================

:: 1. Start openai-edge-tts on port 5050 if not already listening
powershell -NoProfile -Command "exit ([int]!(Test-NetConnection -ComputerName 127.0.0.1 -Port 5050 -WarningAction SilentlyContinue).TcpTestSucceeded)" >nul 2>&1
if errorlevel 1 (
    echo [1/2] Starting openai-edge-tts ^(port 5050^)...
    start "openai-edge-tts (5050)" /min cmd /c "cd /d "%~dp0openai-edge-tts\app" && "%~dp0.venv\Scripts\python.exe" server.py"
    timeout /t 2 /nobreak >nul
) else (
    echo [1/2] openai-edge-tts already running on port 5050.
)

:: 2. Start TTS Voice Router + RPGM Auto-Watcher on port 5055 if not already listening
powershell -NoProfile -Command "exit ([int]!(Test-NetConnection -ComputerName 127.0.0.1 -Port 5055 -WarningAction SilentlyContinue).TcpTestSucceeded)" >nul 2>&1
if errorlevel 1 (
    echo [2/2] Starting RPGM TTS Router + Auto-Watcher ^(port 5055^)...
    start "RPGM TTS Router (5055)" /min cmd /c "cd /d "%~dp0" && "%~dp0.venv\Scripts\python.exe" router.py"
    timeout /t 2 /nobreak >nul
) else (
    echo [2/2] RPGM TTS Router already running on port 5055.
)

echo.
echo Ready! Just open any RPG Maker MV/MZ game — Russian voices will play automatically!
echo Voice settings panel: http://127.0.0.1:5055 (open_panel.bat)
timeout /t 3 /nobreak >nul
