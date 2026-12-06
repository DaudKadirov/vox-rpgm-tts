@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==============================================================
echo  VOX Studio — Автоматическая установка (Windows)
echo ==============================================================

:: 1. Create Python venv
if not exist ".venv\Scripts\python.exe" (
    echo [1/5] Создаю виртуальное окружение Python ^(.venv^)...
    python -m venv .venv
    if errorlevel 1 (
        echo [ОШИБКА] Python 3.10+ не найден в PATH. Установи Python с python.org.
        pause
        exit /b 1
    )
) else (
    echo [1/5] Виртуальное окружение .venv уже существует.
)

:: 2. Install Python dependencies + CPU PyTorch for Silero v4
echo [2/5] Устанавливаю Python-зависимости и CPU-версию PyTorch...
".venv\Scripts\pip.exe" install --upgrade pip
".venv\Scripts\pip.exe" install -r requirements.txt
".venv\Scripts\pip.exe" install --index-url https://download.pytorch.org/whl/cpu torch

:: 3. Download Silero v5 (default, ~139 MB) and v4 (~38 MB) Russian models over IPv4
echo [3/5] Скачиваю русские модели Silero v5 и v4...
if not exist "models" mkdir models
if not exist "models\v5_ru.pt" (
    curl.exe -4 -L --retry 5 --retry-delay 2 -o "models\v5_ru.pt" "https://models.silero.ai/models/tts/ru/v5_ru.pt"
)
if not exist "models\v4_ru.pt" (
    curl.exe -4 -L --retry 5 --retry-delay 2 -o "models\v4_ru.pt" "https://models.silero.ai/models/tts/ru/v4_ru.pt"
)

:: 4. Create default openai-edge-tts/.env if missing
if not exist "openai-edge-tts\.env" (
    (
        echo PORT=5050
        echo API_KEY=local-tts-key
        echo REQUIRE_API_KEY=False
        echo DEFAULT_VOICE=ru-RU-SvetlanaNeural
        echo DEFAULT_RESPONSE_FORMAT=mp3
        echo DEFAULT_SPEED=1.0
        echo DEFAULT_LANGUAGE=ru-RU
        echo REMOVE_FILTER=True
        echo EXPAND_API=True
        echo DETAILED_ERROR_LOGGING=True
    ) > "openai-edge-tts\.env"
)

:: 5. Build React Arc UI frontend & compile VOX Studio.exe
echo [4/5] Собираю интерфейс VOX Studio ^(React + uiarc.dev^)...
pushd frontend
call npm install
call npm run build
popd

echo [5/5] Собираю десктопный лаунчер VOX Studio.exe...
".venv\Scripts\pyinstaller.exe" --onefile --noconsole --name "VOX Studio" --icon "%~dp0vox_icon.ico" --distpath . --workpath build_tmp --specpath build_tmp launcher.py
if exist "build_tmp" rmdir /s /q build_tmp

echo.
echo ==============================================================
echo  Готово! Запускай "VOX Studio.exe"
echo ==============================================================
pause
