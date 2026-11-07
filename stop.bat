@echo off
chcp 65001 >nul
title Baton-less stop
cd /d "%~dp0"
rem Stops a running Baton-less (data stays), wherever its port moved to. Closing the window does the same.
set "MSG=%~dp0scripts\launcher_messages.txt"
call "%~dp0scripts\use_runtime.bat"
if exist ".venv\Scripts\baton.exe" goto direct
uv run --no-sync baton %* stop
goto done
:direct
".venv\Scripts\baton.exe" %* stop
:done
for /f "usebackq tokens=1* delims=|" %%a in ("%MSG%") do if "%%a"=="close" echo(%%b
pause >nul
