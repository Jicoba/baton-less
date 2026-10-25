@echo off
chcp 65001 >nul
title Baton-less (GPU)
cd /d "%~dp0"
echo.
echo   Baton-less 를 GPU(NVIDIA CUDA) 로 시작합니다 - 이 PC 의 공통기반 모델(Gemma·EXAONE)이 CPU 보다 약 7배 빠릅니다.
echo   처음 한 번은 GPU 판 런타임(약 2GB)을 내려받습니다. NVIDIA 그래픽 드라이버가 필요합니다.
echo   GPU 가 없으면 run.bat 을 쓰세요(같은 기능, CPU).
echo.
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul || (
  echo   [준비] uv 설치 중 ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$f = Join-Path $env:TEMP 'uv-install.ps1'; Invoke-WebRequest -UseBasicParsing 'https://astral.sh/uv/0.13.4/install.ps1' -OutFile $f; & $f"
)
where uv >nul 2>nul || (
  echo   uv 를 설치하지 못했습니다. https://docs.astral.sh/uv/ 에서 설치한 뒤 다시 실행하세요.
  pause
  exit /b 1
)
uv run --with "onnxruntime-gpu[cuda,cudnn]==1.31.0" baton --open %*
if errorlevel 1 pause
