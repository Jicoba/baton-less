@echo off
chcp 65001 >nul
title Baton-less
cd /d "%~dp0"
echo.
echo   Baton-less 업무 인수인계 도우미를 시작합니다.
echo   처음 한 번은 실행 도구(uv)와 파이썬 패키지를 내려받느라 몇 분 걸립니다(인터넷 필요).
echo   준비되면 브라우저가 열립니다. 끝내려면 이 창을 닫으세요.
echo.
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul || (
  echo   [준비] uv 설치 중 ...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$f = Join-Path $env:TEMP 'uv-install.ps1'; Invoke-WebRequest -UseBasicParsing 'https://astral.sh/uv/0.13.4/install.ps1' -OutFile $f; & $f"
)
where uv >nul 2>nul || (
  echo.
  echo   uv 를 설치하지 못했습니다. https://docs.astral.sh/uv/ 에서 설치한 뒤 다시 실행하세요.
  pause
  exit /b 1
)
uv run baton --open %*
if errorlevel 1 pause
