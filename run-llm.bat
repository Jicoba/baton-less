@echo off
chcp 65001 >nul
rem Double-click to start the Baton LLM server (AI model admin screen, port 8100 or the next free one) and open it in the browser.
rem   run-llm.bat         used by Baton-less on this PC
rem   run-llm.bat lan     other PCs may use this PC as their LLM server (prints the address and an API key)
rem   run-llm.bat stop    stop it (closing the window does the same)
call "%~dp0llm-server\run.bat" %*
