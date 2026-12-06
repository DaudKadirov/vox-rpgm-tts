@echo off
echo Stopping VOX Studio TTS servers...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'openai-edge-tts|router\.py|desktop_app\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
echo Done.
timeout /t 2 /nobreak >nul
