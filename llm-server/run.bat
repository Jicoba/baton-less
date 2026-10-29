@echo off
chcp 65001 >nul
title Baton LLM 서버
cd /d "%~dp0"
echo.
echo   Baton LLM 서버를 시작합니다(내 PC 의 모델을 OpenAI 호환 API 로 제공).
echo   상태 화면: http://127.0.0.1:8100   끝내려면 이 창에서 Ctrl+C (다른 창에서는 uv run baton-llm stop).
echo   다른 PC 도 이 PC 를 LLM 서버로 쓰게 하려면: run.bat lan  (API 키가 없으면 만들어 주고 접속 주소를 보여 줍니다)
echo.
set "PATH=%USERPROFILE%\.local\bin;%LOCALAPPDATA%\Programs\Ollama;%PATH%"
where ollama >nul 2>nul || (
  echo   [주의] Ollama 가 없습니다. https://ollama.com/download 에서 설치하거나: winget install Ollama.Ollama
  echo          C: 여유가 적으면 먼저 setx OLLAMA_MODELS D:\ollama\models 로 모델 저장 위치를 바꾸세요.
  echo.
)
if "%OLLAMA_MODELS%"=="" echo   [안내] 모델은 기본 위치(C:\Users\%USERNAME%\.ollama)에 저장됩니다. 바꾸려면 setx OLLAMA_MODELS D:\ollama\models
powershell -NoProfile -Command "try { Invoke-RestMethod -TimeoutSec 2 http://127.0.0.1:11434/api/version | Out-Null; exit 0 } catch { exit 1 }" >nul 2>nul || (
  where ollama >nul 2>nul && (
    echo   [준비] Ollama 엔진을 켭니다 ...
    start "" /min ollama serve
    timeout /t 3 >nul
  )
)
where uv >nul 2>nul || (
  echo   [준비] uv 설치 중 ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$f = Join-Path $env:TEMP 'uv-install.ps1'; Invoke-WebRequest -UseBasicParsing 'https://astral.sh/uv/0.13.4/install.ps1' -OutFile $f; & $f"
)
if not exist .env if exist .env.example copy .env.example .env >nul
uv run baton-llm %*
if errorlevel 1 pause
