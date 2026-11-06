---
title: "게시 뒤 저장해도 인수 확인을 막지 않고, 창을 닫거나 강제로 꺼도 다시 켜지게 하며, 끄기 파일은 강제 종료를 쓰지 않는다"
author: Yangjiho3
date: 2026-11-06
branch: main
cost: { minutes: 104, tokens: 938291 }
id: l-d7967201
scope: repo
status: active
src: agent
touches:
  - CLAUDE.md
  - README.md
  - app/api/projects.py
  - app/demo.py
  - app/package.py
  - app/roadmap.py
  - docs/02_구동안내서_초안.md
  - docs/06_사용자_점검_반영_계획.md
  - docs/roadmap.yaml
  - tests/test_package.py
---

## Decided
- 인수 확인은 게시한 판에 대한 사실이다. 그래서 상태(status)가 아니라 게시 뒤의 acknowledge 판 기록으로 판단한다. 전임자가 새 판을 고치거나 승인해 둔 중이면 상태를 덮어쓰지 않는다(덮어쓰면 재게시가 막혔다).
- 인계·인수 정보(info)만 바뀐 저장은 상태를 되돌리지 않는다. 내용 비교는 사람이 바꿀 수 있는 값만 한다. 저장 때 출처 모양이 정리되어 통째로 비교하면 늘 달라 보이기 때문이다.
- 연도 없는 날짜는 석 달(92일) 안쪽일 때만 해를 넘겨 본다. 12월의 '1월 15일'은 내년, 1월의 '12월 20일'은 지난해, 11월의 '3월 15일'은 올해의 지난 일이다.
- 비개발자 안내는 저장소 맨 위 HTML 한 파일이다. ZIP 을 푼 사람이 더블클릭으로 볼 수 있어야 해서 .md 대신 HTML 로 두고, 앱은 같은 파일을 /guide 로 보여 준다.
- 전임자에게 묻기는 다른 PC 로 전달되지 않는다. 자동 전달을 만들지 않고 사실대로 알리고 복사 버튼을 둔다(11/10 동결).

## Tried and ruled out
- 끄기 파일에 stop --force: 앱이 꺼져 있고 8000 번을 다른 프로그램이 쓰면 그 프로그램을 죽인다. 끄기 파일은 --force 없이 쓴다.
- UV_NATIVE_TLS: 폐기 예정 경고가 뜬다. UV_SYSTEM_CERTS 를 쓰되 내려받기가 실패했을 때만 켠다. 윈도 저장소에는 공개 루트가 늦게 채워질 수 있어 처음부터 켜면 멀쩡한 PC 가 실패할 수 있다.
- pgserver 기본값 그대로 복구 기대: pg_ctl 제한 10초가 비정상 종료 뒤 복구(data/pg/log 공유 위반으로 약 30초 재시도)보다 짧아 창 X 로 닫은 뒤 다시 켜지지 않았다.

## Watch out
- 켜져 있는 앱의 data 폴더를 지우면 끄기 열쇠 파일도 사라져 baton stop 이 거절된다(앱의 올바른 동작). 시험할 때는 앱을 끈 뒤 지운다.
- Git Bash heredoc 으로 파이썬을 쓰면 백슬래시가 제어문자로 깨진다(README 의 .local 경로, 달력 제목 정규식이 그렇게 깨져 있었다). 수정 스크립트는 파일로 쓰고, 끝나면 제어문자를 검사한다.
- 윈도 기본 Proactor 는 연결이 곧바로 끊기면(WinError 64) 듣기 소켓을 닫아 창은 켜져 있는데 접속이 안 된다. 그래서 SelectorEventLoop 로 띄운다.

In the code: app/handover/store.py(acknowledgement, _human_view, check_base), app/handover/dates.py(upcoming, overdue_date, _yearless), app/db.py(_patch_pg_ctl), app/__main__.py(serve, _running_port, _stop_db_on_window_close, _no_quick_edit), app/hf.py(_verify), run.bat, stop.bat, web/js/handoff.js, 사용안내.html, tests/test_guide.py
