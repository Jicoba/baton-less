@echo off
chcp 65001 >nul
rem 같은 망(내부망)의 다른 PC 에서도 들어올 수 있게 실행한다. 창에 뜨는 http://내부IP:8000 주소를 동료에게 알려 주세요.
rem 공용으로 쓸 때는 .env 에 APP_ACCESS_CODE(접근 코드)와 ISOLATE_PROJECTS=false(같은 프로젝트를 함께 보기)를 정하세요.
call "%~dp0run.bat" --host 0.0.0.0 %*
