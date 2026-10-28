---
title: "Baton-less는 2026 공공 AI 대전환 챌린지 세션2 '업무바통(인수인계)' 출품작"
author: Yangjiho3
date: 2026-10-28
id: l-dd3467ec
scope: repo
status: active
touches:
  - deploy/cloudrun.sh
---

## Decided
Baton-less(D:\dev_workspace\sje_workspace\Baton-less)는 2026 공공 AI 대전환 챌린지 세션2 지정과제 ① 업무바통(인수인계) 출품작이다.

- 제출 마감 2026-11-11(메일: 참가신청서·구동안내서 PDF·시연영상 mp4·모의데이터 / 공공 GitLab: 소스). 마감 후 GitLab 수정 시 심사 제외 위험 → 11/10 동결 권장. 예선 11/13~17, 결선 11/25.
- 평가: 활용성 40, 완성도 30, 확산용이성 30(모델 비종속).
- 운영사무국 답변(2026-10): 상용 API 사용 가능, 교체 구조는 긍정 반영, 2종 모델 입증은 권장. 공통기반 모델 API 제공 없음. **심사위원이 GitLab 에서 받아 본인 PC(일반 업무 PC, 인터넷 연결)에서 직접 구동**. 웹 배포도 허용(결선 발표까지, 진출 시 대회 종료까지 운영). API 키는 제출 메일로 전달, 비용은 참가자 부담.
- 사용자 방침: 운영본은 상용 API(Claude 또는 ChatGPT), 구동영상·안내서에는 로컬 PC 의 공통기반 모델(Gemma·EXAONE).
- 배포 결정(2026-10-25, docs/03_배포_및_실행환경.md): 주 구동 = 내 PC(run.bat·uv run baton), 단일 exe 대신 run.bat·run-gpu.bat·run.sh,
  웹 체험판 = Cloud Run(도쿄)+Neon 무료(deploy/cloudrun.sh, 카드 등록 필요). 확인한 사실: HF Docker Space 는 2026 현재 유료(PRO),
  Render 무료 512MB·Postgres 30일 만료, Supabase 무료 1주 비활성 정지, Firebase 앞단은 60초 제한. 실제 배포는 아직 안 함.
- 개발·시연은 합성 모의데이터만, 원본은 읽기 전용.

**Why:** 안내서·사무국 답변·사용자의 `기본사항 정리.md`.

## Watch out
심사위원 노트북에서 `git clone` + 명령 한 줄로 돌아가는지를 늘 확인하고, 날짜가 지난 뒤에는 GitLab 커밋을 하지 않도록 상기시킨다. 관련: baton-less-git-rules, baton-less-stack, baton-less-work-style

_From Claude Code's memory of this repo, last updated Oct 25._
