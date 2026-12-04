// 기능 안내: 화면마다 '무엇을 하는가 · 어떻게 쓰는가 · 누르면 무엇이 나오는가'를 보여 준다.
//  - 위쪽 바 [화면 안내] → 안내 시트(설명 · 순서 · 결과 미리보기 · 받을 수 있는 것). 처음 여는 화면에서는 한 번 저절로 열린다(끌 수 있음)
//  - 왼쪽 메뉴에 마우스를 올리면 그 기능의 한 줄 설명과 결과
//  - 단추·링크의 title 설명은 앱 모양의 말풍선으로, data-result 가 있으면 '누르면 →' 결과 줄을 덧붙인다
//  - 안내 시트의 [이 화면 따라 해 보기]는 그 화면의 따라 하기 장을 시작한다(tour.js 가 'baton:tour' 신호를 받는다)
// 미리보기의 글은 모두 지어낸 예시다(실제 자료가 아님). 색은 토큰만 쓴다.
import { capabilities } from "./ai.js";
import { SCREEN_TOUR, screenSteps } from "./tours.js";
import { $, docIcon, esc, html, icon, mount } from "./ui.js";

const PREF_AUTO = "baton.explain.auto";
const PREF_SEEN = "baton.explain.seen";

const pref = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
const setPref = (k, v) => { try { localStorage.setItem(k, v); } catch { /* 저장을 못 해도 지금 화면은 그대로 */ } };
const seenSet = () => new Set((pref(PREF_SEEN) || "").split(",").filter(Boolean));
const autoOn = () => pref(PREF_AUTO) !== "off";
const reduced = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

// ── 결과 미리보기(작은 견본) ──
const src = (kind, text) => html`<span class="mk-src"><i class="src-kind k-${kind}"></i>${text}</span>`;
const PREVIEWS = {
  projects: () => html`<div class="mk mk-stages">
    ${["자료", "초안", "승인", "게시", "인수 확인"].map((s, i) => html`<div class="mk-stage ${i < 3 ? "done" : i === 3 ? "now" : ""}"><span class="n">${i < 3 ? "✓" : i + 1}</span><span>${s}</span></div>`)}
    <div class="mk-note">${icon("spark")}다음 할 일: <b>후임자에게 게시</b></div></div>`,
  documents: () => html`<div class="mk mk-files">
    <div class="mk-folder">${icon("folder")}<b>업무 폴더</b><span>하위 폴더 3 · 파일 24</span></div>
    ${[["hwp", "운영계획.hwp", "공식문서", "info"], ["pdf", "결과보고.pdf", "공식문서", "info"], ["xlsx", "연락처.xlsx", "참고자료", "ready"], ["txt", "업무메모.txt", "개인메모", "warn"]]
      .map(([e, n, k, c]) => html`<div class="mk-file">${docIcon(e)}<span class="t">${n}</span><span class="badge ${c}">${k}</span><span class="mk-ok">${icon("check")}</span></div>`)}</div>`,
  viewer: () => html`<div class="mk mk-doc">
    <div class="mk-summary"><b>요약</b><span>상반기 교육 운영 결과와 하반기 일정·예산을 정리한 문서</span></div>
    <p class="mk-line">3. 추진 일정 — 교육장 대관은 <mark class="hit">행사 4주 전</mark>까지 확정</p>
    <p class="mk-line faint">담당 <mark class="pii pii-PERSON">홍길동</mark> 주무관 · <mark class="pii pii-MOBILE">010-0123-4567</mark></p></div>`,
  search: () => html`<div class="mk mk-search">
    <div class="mk-input">${icon("search")}<span>강의실 대관 기한</span></div>
    <div class="mk-hit"><span class="rank">1</span><div><b>운영계획.hwp</b><p>교육장 <mark class="hit">대관</mark>은 행사 4주 전까지 확정</p><span class="mk-loc">3쪽 · 문단 12</span></div></div>
    <div class="mk-hit"><span class="rank">2</span><div><b>일정표.xlsx</b><p>9월 · <mark class="hit">강의실</mark> 예약 마감</p><span class="mk-loc">시트1 · B12</span></div></div></div>`,
  pii: () => html`<div class="mk mk-pii">
    <p>담당 <mark class="pii pii-PERSON">홍길동</mark> 주무관(<mark class="pii pii-MOBILE">010-0123-4567</mark>)에게 <mark class="pii pii-EMAIL">hong@example.go.kr</mark> 로 회신</p>
    <div class="mk-arrow">${icon("shield")}가린 사본</div>
    <p>담당 <span class="deid-token">[이름1]</span> 주무관(<span class="deid-token">[휴대전화1]</span>)에게 <span class="deid-token">[이메일1]</span> 로 회신</p></div>`,
  handover: () => html`<div class="mk mk-doc">
    <div class="mk-bar"><span class="mk-no">3</span><b>주요 업무 현황</b><span class="mk-prog"><i></i></span></div>
    <div class="mk-item"><span class="mk-check on">${icon("check")}</span><div><p>교육장 대관은 행사 <b>4주 전</b>까지 확정한다</p>${src("official", "운영계획.hwp · 3쪽")}</div></div>
    <div class="mk-item"><span class="mk-check"></span><div><p>위탁 계약은 매년 12월에 갱신 여부를 정한다</p>${src("memo", "업무메모.txt")}<span class="flag warn">검증 필요</span></div></div>
    <div class="mk-item"><span class="mk-check"></span><div><p>운영위원회 위원 명단</p>${src("official", "위원회.xlsx · B3")}</div></div></div>`,
  questions: () => html`<div class="mk mk-qbox">
    <div class="mk-qcard"><span class="badge warn">답 기다림</span><b>장비 유지보수 업체 담당자는 누구인가요?</b><span class="tiny muted">자료에 없어 후임자가 물음</span></div>
    <div class="mk-acard">${icon("inbox")}<div><b>전임자 답변</b><p>○○정보통신 김담당, 월 1회 정기 점검</p></div></div>
    <div class="mk-note ok">${icon("check")}인수인계서 '관계자' 섹션에 반영</div></div>`,
  home: () => html`<div class="mk mk-dday">
    ${[["D-3", "운영위원회 개최", true], ["D-12", "상반기 실적 보고"], ["D-27", "교육장 대관 확정"]].map(([d, t, u]) => html`<div class="mk-dcard ${u ? "urgent" : ""}"><b>${d}</b><span>${t}</span></div>`)}
    <div class="mk-people">${["김", "이", "박"].map((n) => html`<span class="avatar">${n}</span>`)}<span class="tiny muted">관계자 · 연락망</span></div></div>`,
  calendar: () => html`<div class="mk mk-cal">
    <div class="mk-cal-h">${"일월화수목금토".split("").map((d) => html`<span>${d}</span>`)}</div>
    <div class="mk-cal-g">${Array.from({ length: 21 }, (_, i) => {
      const ev = { 3: ["계획 수립", ""], 9: ["위원회", "deadline"], 12: ["대관 확정", ""], 17: ["실적 보고", "deadline"] }[i];
      return html`<span class="${i === 8 ? "today" : ""}"><i>${i + 1}</i>${ev ? html`<em class="${ev[1]}">${ev[0]}</em>` : ""}</span>`;
    })}</div></div>`,
  qa: () => html`<div class="mk mk-chat">
    <div class="mk-q">위원회는 1년에 몇 번 열리나요?</div>
    <div class="mk-a">연 2회(상·하반기) 엽니다 <span class="eid">E1</span> 안건은 2주 전까지 위원에게 보냅니다 <span class="eid">E2</span></div>
    <div class="mk-cites">${src("official", "E1 운영규정.hwp · 제5조")}${src("email", "E2 안건 송부 메일")}</div></div>`,
  manual: () => html`<div class="mk mk-manual">
    <div class="mk-tabs"><span class="on">첫 주</span><span>달별 할 일</span><span>꼭 챙길 점</span></div>
    ${[["1일", "관계자 연락망 받아 두기", true], ["2일", "진행 중 계약 서류 확인", true], ["3일", "다음 달 위원회 안건 준비", false]]
      .map(([d, t, on]) => html`<div class="mk-task ${on ? "on" : ""}"><span class="mk-check ${on ? "on" : ""}">${on ? icon("check") : ""}</span><b>${d}</b><span>${t}</span></div>`)}</div>`,
  brain: () => html`<div class="mk mk-graph"><svg viewBox="0 0 260 120" aria-hidden="true">
    <path class="e" d="M130 60 L50 30 M130 60 L60 95 M130 60 L210 28 M130 60 L205 92 M210 28 L205 92"/>
    <circle class="n-p" cx="130" cy="60" r="13"/><rect class="n-d" x="40" y="21" width="20" height="18" rx="3"/><rect class="n-d" x="50" y="86" width="20" height="18" rx="3"/>
    <rect class="n-t" x="196" y="22" width="28" height="12" rx="6"/><circle class="n-u" cx="205" cy="92" r="8"/>
    <text x="130" y="88">업무</text><text x="50" y="14">계획.hwp</text><text x="210" y="16">주제</text><text x="205" y="114">담당자</text></svg></div>`,
  versions: () => html`<div class="mk mk-diff">
    <div class="mk-dh"><span>v3</span><span>v4</span></div>
    <div class="mk-dr"><span>위탁 계약은 <mark class="del">11월</mark>에 갱신</span><span>위탁 계약은 <mark class="ins">12월</mark>에 갱신</span></div>
    <div class="mk-dr eq"><span>교육장 대관 4주 전 확정</span><span>교육장 대관 4주 전 확정</span></div>
    <div class="mk-dr"><span class="blank"></span><span><mark class="ins">상반기 실적 보고 7월 10일</mark></span></div></div>`,
  lab: () => html`<div class="mk mk-lab">
    ${[["규칙(AI 없음)", 30, 72, "1초"], ["이 PC 모델", 78, 84, "2분"], ["LLM 서버", 52, 94, "40초"]].map(([n, t, s, sec]) => html`<div class="mk-lrow"><b>${n}</b>
      <span class="mk-lbar"><i style="width:${s}%"></i></span><span class="tiny">정확 ${s}%</span><span class="tiny muted">${sec}</span></div>`)}</div>`,
  skills: () => html`<div class="mk mk-skill">
    <div class="mk-rule">${icon("pen")}<div><b>기관 작성 규칙</b><span>개조식으로 · 끝은 '~함' · 날짜는 2026. 3. 2.</span></div></div>
    <p class="mk-before">위원회를 매년 두 번 개최하고 있습니다.</p>
    <p class="mk-after">${icon("check")}위원회 연 2회 개최함</p></div>`,
  settings: () => html`<div class="mk mk-modes">
    ${[["off", "AI 없이", "규칙 초안 · 검색 · 달력"], ["cpu", "이 PC", "자료가 밖으로 안 나감"], ["server", "다른 PC 서버", "가명으로 바꿔 보냄"]].map(([ic, t, d], i) => html`<div class="mk-mode ${i === 1 ? "on" : ""}">${icon(ic)}<b>${t}</b><span>${d}</span></div>`)}</div>`,
  compare: () => PREVIEWS.versions(),
};

// ── 기능 설명 ──
// who: 쓰는 사람 · ai: none(AI 안 씀) | option(있으면 더 좋음) | need(AI 기능) — cap: /ai/capabilities 의 기능 키
export const FEATURES = {
  projects: { name: "프로젝트", who: "모두", ai: "none", auto: false,
    what: "업무 폴더 하나가 프로젝트 하나입니다. 인수인계가 어디까지 왔는지 카드마다 단계로 보여 줍니다.",
    steps: [["새 프로젝트", "이름을 정하고 만듭니다"], ["자료 올리기", "업무 폴더를 통째로 끌어다 놓습니다"], ["단계 따라가기", "카드의 '다음 할 일'을 누르면 그 화면으로 갑니다"]],
    result: "자료 → 초안 → 승인 → 게시 → 인수 확인, 다섯 단계 중 지금 위치와 다음 할 일이 보입니다." },
  documents: { name: "자료", who: "전임자", ai: "none",
    what: "업무 폴더를 통째로 올리면 한글·PDF·엑셀·워드·메일까지 내용을 읽고, 개인정보를 찾고, 검색을 준비합니다.",
    steps: [["폴더 선택", "하위 폴더까지 한 번에 — 지원하지 않는 파일은 목록에만 남깁니다"], ["자동 처리", "이 PC 에서 AI 없이 읽기 · 분류 · 개인정보 찾기"], ["문서 확인", "카드를 누르면 원문 · 요약 · 미리보기"]],
    result: "문서마다 형식 · 성격(공식문서/개인메모/참고자료/메일) · 처리 상태가 붙은 카드가 폴더별로 정리됩니다.",
    outputs: [["doc", "옮기기 파일(.baton.zip) — 다른 PC 의 후임자에게"], ["shield", "개인정보 가린 글 묶음(ZIP)"]] },
  viewer: { name: "문서 보기", who: "모두", ai: "option", cap: "summary",
    what: "올린 문서의 원문을 쪽·문단·셀 위치와 함께 보고, 요약과 개인정보 표시를 확인합니다.",
    steps: [["원문 읽기", "추출한 글을 위치와 함께"], ["미리보기", "원래 모양 그대로 보기"], ["요약", "AI 를 연결하면 한 줄 요약과 핵심"]],
    result: "인수인계서의 출처 칩을 누르면 바로 이 화면의 그 위치가 강조됩니다." },
  search: { name: "검색", who: "모두", ai: "none",
    what: "올린 자료에서 뜻이 가까운 내용(의미)과 낱말이 맞는 내용(키워드)을 함께 찾습니다.",
    steps: [["물어보듯 입력", "'강의실 대관 기한'처럼 문장도 됩니다"], ["거르기", "형식 · 폴더 · 개인정보 가리기"], ["결과 열기", "누르면 원문의 그 위치로"]],
    result: "결과마다 파일 이름과 쪽 · 문단 · 셀 위치가 붙고, 찾은 낱말이 강조됩니다." },
  pii: { name: "개인정보", who: "전임자", ai: "none",
    what: "자료 속 이름 · 전화 · 주민번호 · 계좌 등 15종을 이 PC 에서 찾아 표시하고, 가린 사본을 만듭니다.",
    steps: [["탐지 값 검토", "잘못 찾은 값은 빼기"], ["놓친 값 지정", "직접 더하기"], ["비식별 방식", "가명 · 가림 · 지움 중 고르기"]],
    result: "외부로 나가는 글과 내려받는 사본에서는 값이 [이름1] 같은 가명으로 바뀝니다.",
    outputs: [["shield", "가린 사본 전체(ZIP)"]] },
  handover: { name: "인수인계서", who: "전임자", ai: "option", cap: "draft",
    what: "올린 자료로 인수인계서 초안을 만듭니다. 모든 항목에 출처가 붙고, 전임자가 확인·수정한 뒤 승인해 후임자에게 게시합니다.",
    steps: [["초안 만들기", "AI 없이도 바로 — AI 를 연결하면 문장을 다듬습니다"], ["출처 확인", "칩을 누르면 원문 위치, 맞으면 왼쪽 칸에 표시"], ["승인 · 게시", "버전으로 남고 후임자 화면에 보입니다"]],
    result: "섹션마다 항목 목록이 나오고, 근거가 약한 항목에는 '검증 필요'가 붙어 먼저 볼 곳을 알려 줍니다.",
    outputs: [["doc", "인수인계서 한글(HWPX) · 마크다운"], ["calendar", "업무 달력(ICS)"], ["inbox", "연락망(엑셀) · 완료 보고"]] },
  questions: { name: "질문함", who: "전임자", ai: "none",
    what: "자료에 없는 내용을 후임자나 검토 과정이 전임자에게 묻고, 답을 인수인계서에 반영합니다.",
    steps: [["질문 모으기", "질의응답에서 못 찾은 것 · 검증 필요 항목"], ["전임자 답변", "아는 대로 적기"], ["반영", "답이 인수인계서 섹션에 들어갑니다"]],
    result: "답한 내용은 '전임자 답변' 출처로 남아 후임자가 질의응답에서도 찾을 수 있습니다." },
  home: { name: "후임자 홈", who: "후임자", ai: "none",
    what: "이어받은 사람이 가장 먼저 보는 화면입니다. 기한 지난 일, 30일 안 마감, 현안, 관계자를 한눈에 봅니다.",
    steps: [["급한 일 보기", "D-day 순서로"], ["받아 두기", "내 달력(ICS) · 연락망(엑셀)"], ["인수 확인", "섹션을 읽고 확인 → 완료 보고"]],
    result: "가까운 마감이 위에 오고, 누르면 원문 문장과 출처가 보입니다.",
    outputs: [["calendar", "내 달력에 넣기(ICS)"], ["inbox", "연락망(엑셀)"], ["doc", "완료 보고(한글)"]] },
  calendar: { name: "업무 달력", who: "후임자", ai: "none",
    what: "인수인계서의 '시기별 할 일'을 월 격자 · 연간 · 목록으로 보여 줍니다.",
    steps: [["달 넘기기", "← → 또는 위의 달 띠"], ["일정 누르기", "원문 문장과 출처"], ["내보내기", "Outlook · 구글 · 네이버 달력으로"]],
    result: "마감은 빨갛게, 반복 일정은 해마다 같은 달에 표시됩니다.",
    outputs: [["calendar", "내 달력에 넣기(ICS)"]] },
  qa: { name: "질의응답", who: "후임자", ai: "need", cap: "qa",
    what: "궁금한 것을 물으면 전임자 자료와 인수인계서에서 근거를 찾아 답합니다. 자료에 없으면 없다고 답합니다.",
    steps: [["묻기", "평소 말투 그대로"], ["근거 확인", "답의 [E1] 을 누르면 원문"], ["없으면 질문함으로", "전임자에게 바로 묻기"]],
    result: "답 문장마다 근거 번호가 붙고, 아래에 근거 문서 목록이 나옵니다." },
  manual: { name: "업무매뉴얼", who: "후임자", ai: "option", cap: "manual",
    what: "인수인계서로 후임자 상황(처음 맡음 · 경험 있음 등)에 맞는 할 일 매뉴얼을 만듭니다.",
    steps: [["상황 고르기", "후임자 경험 · 덧붙일 말"], ["만들기", "뒤에서 만들어지니 다른 화면을 써도 됩니다"], ["버전 비교", "모델 · 상황별로 견주기"]],
    result: "첫 주 할 일 · 달별 할 일 · 꼭 챙길 점으로 나뉘고, 항목마다 출처가 붙습니다.",
    outputs: [["doc", "매뉴얼 한글(HWPX) · 마크다운"]] },
  brain: { name: "Brain", who: "모두", ai: "none",
    what: "문서 · 폴더 · 주제 · 사람이 어떻게 이어지는지 지식 그래프로 봅니다. 실제 자료로 확인되는 관계만 잇습니다.",
    steps: [["둘러보기", "끌어서 옮기고 휠로 확대"], ["노드 누르기", "연결된 문서와 관계"], ["거르기", "종류 · 키워드로 좁히기"]],
    result: "출처 · 메일 첨부 · 같은 폴더로 묶인 문서들이 선으로 이어져 업무의 덩어리가 보입니다." },
  versions: { name: "버전 비교", who: "전임자", ai: "none",
    what: "인수인계서나 매뉴얼의 두 버전을 섹션 → 항목 단위로 맞대어 무엇이 바뀌었는지 봅니다.",
    steps: [["문서 고르기", "인수인계서 · 매뉴얼"], ["두 버전 고르기", "예: AI 초안 v3 ↔ 전임자 수정 v4"], ["바뀐 곳 보기", "지운 글 · 더한 글 강조"]],
    result: "바뀐 항목만 모아 보거나, 섹션별로 모델 · 사람이 고친 차이를 확인할 수 있습니다." },
  lab: { name: "기능 시험실", who: "도구", ai: "option",
    what: "같은 자료로 규칙 · 이 PC 모델 · LLM 서버를 나란히 돌려 정확도와 시간을 견줍니다.",
    steps: [["기능 고르기", "초안 · 질의응답 · 요약 등"], ["모델 고르기", "여러 개를 한꺼번에"], ["결과 비교", "시간 · 토큰 · 정답 일치"]],
    result: "모델마다 결과와 호출 기록이 카드로 나와, 이 PC 에 맞는 AI 를 고를 수 있습니다." },
  skills: { name: "작성 규칙", who: "도구", ai: "option",
    what: "기관의 문서 작성 규칙(개조식 · 끝맺음 · 날짜 표기 등)을 AI 글쓰기에 붙입니다.",
    steps: [["규칙 켜기", "기본 규칙 또는 올린 규칙"], ["기능에 연결", "초안 · 질의응답 · 매뉴얼"], ["결과 확인", "답과 내려받는 문서에 적용"]],
    result: "AI 가 쓴 글이 기관 문체로 맞춰집니다(저장한 원문 대조에는 영향 없음)." },
  settings: { name: "설정", who: "모두", ai: "none", auto: false,
    what: "AI 연결 · LLM 서버 · 이 PC 진단 · 앱 실행 상태를 한곳에서 정합니다.",
    steps: [["AI 고르기", "AI 없이 · 이 PC · 다른 PC 의 LLM 서버"], ["기능별 AI", "초안 · 질의응답마다 다른 모델도 가능"], ["이 PC 진단", "메모리 · 처리 장치 · OCR"]],
    result: "AI 를 바꾸면 잠겼던 기능이 바로 열리고, 왼쪽 아래 상태에 지금 쓰는 AI 가 보입니다." },
  compare: { name: "문서 비교", who: "모두", ai: "none",
    what: "같은 문서의 두 판(예: 작년 · 올해 계획)을 신구대조표처럼 나란히 견줍니다.",
    steps: [["두 문서 고르기", "자료 화면에서"], ["나란히 보기", "바뀐 문단만 강조"], ["표 칸까지", "엑셀 셀 변경도 표시"]],
    result: "지운 글은 빨강, 더한 글은 초록으로 표시됩니다." },
};

const WHO_TONE = { 전임자: 2, 후임자: 3, 도구: 6, 모두: 1 };
const ICONS = { projects: "folder", documents: "doc", viewer: "doc", search: "search", pii: "shield", handover: "book", questions: "inbox", home: "home",
  calendar: "calendar", qa: "chat", manual: "guide", brain: "graph", versions: "versions", lab: "lab", skills: "pen", settings: "gear", compare: "versions" };

/** 결과 미리보기 한 장(빈 화면에도 넣어 '하면 이렇게 나온다'를 보여 줄 때) */
export function featurePreview(key, { caption = true } = {}) {
  const f = FEATURES[key];
  const p = PREVIEWS[key];
  if (!f || !p) return "";
  return html`<figure class="fx-preview" aria-label="${f.name} 결과 예시">${p()}${caption ? html`<figcaption>${icon("spark")}<span>예시 — ${f.result}</span></figcaption>` : ""}</figure>`;
}

function aiTag(f, caps) {
  if (f.ai === "none") return html`<span class="fx-tag">${icon("cpu")}AI 없이 동작</span>`;
  const st = f.cap && caps?.features?.[f.cap];
  if (f.ai === "need") {
    if (!st) return html`<span class="fx-tag ai">${icon("spark")}AI 기능</span>`;
    return st.available ? html`<span class="fx-tag ok">${icon("spark")}AI 연결됨 — 쓸 수 있음</span>`
      : html`<span class="fx-tag warn" title="${st.alternative || ""}">${icon("lock")}AI 연결 필요</span>`;
  }
  if (st && !st.available) return html`<span class="fx-tag">${icon("cpu")}AI 없이도 동작 · AI 를 연결하면 더 좋아짐</span>`;
  return html`<span class="fx-tag ai">${icon("spark")}AI 를 쓰면 더 좋아짐(선택)</span>`;
}

function sheetHtml(key, caps) {
  const f = FEATURES[key];
  const tone = WHO_TONE[f.who] || 1;
  const st = f.cap && caps?.features?.[f.cap];
  return html`
    <div class="fx-head">
      <span class="fx-ico tone-${tone}">${icon(ICONS[key] || "doc")}</span>
      <div class="fx-title"><span class="fx-kicker">${f.who === "도구" || f.who === "모두" ? "이 화면" : `${f.who}가 쓰는 화면`}</span><h2 id="fx-name">${f.name}</h2></div>
      <button type="button" class="close-btn" id="fx-close" aria-label="안내 닫기">✕</button>
    </div>
    <p class="fx-what">${f.what}</p>
    <div class="fx-tags">${aiTag(f, caps)}</div>
    ${st && !st.available && st.alternative ? html`<p class="fx-alt tiny">${icon("lock")}<span>${st.alternative}</span></p>` : ""}
    <h3 class="fx-h">이렇게 씁니다</h3>
    <ol class="fx-steps">${f.steps.map(([t, d], i) => html`<li style="--i:${i}"><span class="n">${i + 1}</span><div><b>${t}</b><span>${d}</span></div></li>`)}</ol>
    ${PREVIEWS[key] ? html`<h3 class="fx-h">하면 이렇게 나옵니다</h3>${featurePreview(key)}` : html`<p class="fx-result">${f.result}</p>`}
    ${f.outputs ? html`<h3 class="fx-h">받을 수 있는 것</h3><ul class="fx-outs">${f.outputs.map(([ic, t]) => html`<li>${icon(ic)}<span>${t}</span></li>`)}</ul>` : ""}
    ${SCREEN_TOUR[key] ? html`<button type="button" class="btn primary fx-tour" id="fx-tour" data-result="화면 구성 → 내용 → 기능 순서로 한 곳씩 비추며 설명합니다">${icon("guide")}이 화면 하나씩 익히기 · ${screenSteps(key)}단계</button>` : ""}
    <div class="fx-foot">
      <label class="check tiny"><input type="checkbox" id="fx-auto" ${autoOn() ? "checked" : ""}> 처음 여는 화면마다 안내 보기</label>
      <button type="button" class="linkish small" data-open-guide>사용 안내 →</button>
    </div>`;
}

// ── 안내 시트 ──
let current = "";
let sheet = null;
let sheetKey = "";
let sheetOff = null;

export function closeExplain() {
  if (!sheet) return;
  const el = sheet;
  sheet = null;
  sheetKey = "";
  sheetOff?.();
  sheetOff = null;
  $("#explain-btn")?.setAttribute("aria-expanded", "false");
  if (reduced()) return el.remove();
  el.classList.add("out");
  setTimeout(() => el.remove(), 160);
}

export async function openExplain(key = current) {
  if (!FEATURES[key]) return;
  if (sheet && sheetKey === key) return closeExplain();
  closeExplain();
  markSeen(key);
  const el = document.createElement("section");
  el.className = "fx-sheet";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-labelledby", "fx-name");
  sheet = el;
  sheetKey = key;
  const draw = (caps) => {
    if (sheet !== el) return;
    mount(el, sheetHtml(key, caps));
    $("#fx-close", el).onclick = () => closeExplain();
    $("#fx-auto", el).onchange = (e) => setPref(PREF_AUTO, e.target.checked ? "on" : "off");
    const tour = $("#fx-tour", el);
    if (tour) tour.onclick = () => window.dispatchEvent(new CustomEvent("baton:tour", { detail: { screen: key } }));  // tour.js 가 듣는다(서로 부르지 않게)
  };
  draw(null);
  document.body.append(el);
  $("#explain-btn")?.setAttribute("aria-expanded", "true");
  $("#fx-close", el)?.focus({ preventScroll: true });
  const onKey = (e) => { if (e.key === "Escape") closeExplain(); };
  const onDown = (e) => { if (!el.contains(e.target) && !$("#explain-btn")?.contains(e.target)) closeExplain(); };
  document.addEventListener("keydown", onKey);
  setTimeout(() => { if (sheet === el) document.addEventListener("pointerdown", onDown); }, 0);
  sheetOff = () => { document.removeEventListener("keydown", onKey); document.removeEventListener("pointerdown", onDown); };
  try { draw(await capabilities()); } catch { /* AI 상태를 못 읽어도 설명은 그대로 */ }
}

function markSeen(key) {
  const s = seenSet();
  if (s.has(key)) return;
  s.add(key);
  setPref(PREF_SEEN, [...s].join(","));
  updateButton();
}

function updateButton() {
  const b = $("#explain-btn");
  if (!b) return;
  const f = FEATURES[current];
  b.classList.toggle("hidden", !f);
  b.classList.toggle("fresh", Boolean(f) && !seenSet().has(current));
  if (f) b.setAttribute("aria-label", `${f.name} 화면 안내`);
}

/** 지금 화면의 안내 키(문서 보기 · 문서 비교는 '자료'와 따로) — 사용 안내가 [이 화면 익히기]에 쓴다 */
export const currentScreen = () => current;

/** 화면을 옮길 때: 안내 단추를 그 화면에 맞추고, 다른 화면의 안내는 닫는다 */
export function setScreen(key) {
  if (key !== current) closeExplain();
  current = FEATURES[key] ? key : "";
  updateButton();
}

/** 화면을 다 그린 뒤: 처음 여는 화면이면 안내를 한 번 연다(끄면 단추에 점만 남는다) */
export function screenShown(key) {
  const f = FEATURES[key];
  const touring = () => document.body.classList.contains("touring") || document.querySelector(".tour-pill");  // 따라 하기 중에는 겹쳐 열지 않는다
  if (!f || f.auto === false || !autoOn() || seenSet().has(key) || window.innerWidth < 560 || touring()) return;
  setTimeout(() => { if (current === key && !sheet && !document.querySelector(".modal-back") && !touring()) openExplain(key); }, 650);
}

// ── 왼쪽 메뉴 설명 카드 ──
let fly = null;
let flyTimer = 0;
function hideFly() {
  clearTimeout(flyTimer);
  if (fly) { fly.remove(); fly = null; }
}
function showFly(link) {
  const key = link.dataset.k;
  const f = FEATURES[key];
  if (!f) return;
  hideFly();
  fly = document.createElement("div");
  fly.className = "fx-fly";
  fly.setAttribute("role", "tooltip");
  mount(fly, html`<div class="fx-fly-h">${icon(ICONS[key] || "doc")}<b>${f.name}</b><span class="fx-who">${f.who}</span></div>
    <p>${f.what}</p><div class="fx-fly-r">${icon("spark")}<span>${f.result}</span></div>`);
  document.body.append(fly);
  const r = link.getBoundingClientRect();
  const side = $("#side").getBoundingClientRect();
  const top = Math.max(8, Math.min(r.top - 6, window.innerHeight - fly.offsetHeight - 8));
  fly.style.left = `${side.right + 10}px`;
  fly.style.top = `${top}px`;
  fly.style.setProperty("--ay", `${Math.max(12, r.top + r.height / 2 - top)}px`);
}

// ── 말풍선: title → 앱 모양 말풍선, data-result → '누르면' 줄 ──
let tip = null;
let tipFor = null;
let tipTimer = 0;
function hideTip() {
  clearTimeout(tipTimer);
  if (tipFor) tipFor.removeAttribute("aria-describedby");
  tipFor = null;
  if (tip) { tip.remove(); tip = null; }
}
function tipTarget(node) {
  const el = node?.closest?.("[title], [data-tip], [data-result]");
  if (!el || el.closest("svg, .fx-sheet, .side, iframe") || el.tagName === "IFRAME" || el.tagName === "OPTION") return null;
  return el;
}
function showTip(el) {
  const text = el.dataset.tip || "";
  const result = el.dataset.result || "";
  if (!text && !result) return;
  hideTip();
  tip = document.createElement("div");
  tip.className = "tip";
  tip.id = "tip";
  tip.setAttribute("role", "tooltip");
  tip.innerHTML = `${text ? `<div class="tip-t">${esc(text)}</div>` : ""}${result ? `<div class="tip-r">${icon("spark").__html}<span><b>누르면</b> ${esc(result)}</span></div>` : ""}`;
  document.body.append(tip);
  const r = el.getBoundingClientRect();
  const w = tip.offsetWidth;
  const h = tip.offsetHeight;
  const below = r.bottom + h + 12 < window.innerHeight;
  const left = Math.max(8, Math.min(r.left + r.width / 2 - w / 2, window.innerWidth - w - 8));
  tip.style.left = `${left}px`;
  tip.style.top = `${below ? r.bottom + 8 : r.top - h - 8}px`;
  tip.style.setProperty("--ax", `${Math.max(10, Math.min(w - 10, r.left + r.width / 2 - left))}px`);
  tip.classList.add(below ? "below" : "above");
  tipFor = el;
  el.setAttribute("aria-describedby", "tip");
}
function onOver(e) {
  // 왼쪽 메뉴: 기능 설명 카드
  const link = e.target.closest?.(".side-link[data-k]");
  if (link) {
    if (link.title) link.removeAttribute("title");
    if (fly?.dataset.k !== link.dataset.k) {
      clearTimeout(flyTimer);
      flyTimer = setTimeout(() => { showFly(link); if (fly) fly.dataset.k = link.dataset.k; }, fly ? 60 : 380);
    }
    return;
  }
  if (!e.target.closest?.(".fx-fly")) hideFly();
  const el = tipTarget(e.target);
  if (!el) return hideTip();
  if (el.hasAttribute("title")) {  // 기본 말풍선 대신(다음에 글이 바뀌어도 다시 옮긴다)
    el.dataset.tip = el.getAttribute("title");
    el.removeAttribute("title");
  }
  if (el === tipFor) return;
  hideTip();
  tipTimer = setTimeout(() => { if (el.isConnected && el.matches(":hover")) showTip(el); }, 320);
}

/** 앱을 켤 때 한 번: 안내 단추 · 메뉴 설명 카드 · 말풍선 */
export function initExplain() {
  const b = $("#explain-btn");
  if (b) {
    mount(b, html`${icon("spark")}<span class="t">화면 안내</span>`);
    b.onclick = () => openExplain();
  }
  if (window.matchMedia?.("(hover: hover)").matches) {
    document.addEventListener("mouseover", onOver);
    document.addEventListener("mouseleave", () => { hideTip(); hideFly(); });
  }
  for (const ev of ["scroll", "pointerdown", "keydown", "resize"]) window.addEventListener(ev, () => { hideTip(); hideFly(); }, { passive: true, capture: ev === "scroll" });
  updateButton();
}
