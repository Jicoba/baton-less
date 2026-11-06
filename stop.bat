@echo off
chcp 65001 >nul
title Baton-less 끄기
cd /d "%~dp0"
rem 켜 둔 Baton-less 를 끈다(자료는 남음). 검은 창을 닫아도 같다.
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
uv run --no-sync baton %* stop
echo.
echo   아무 키나 누르면 이 창이 닫힙니다.
pause >nul
