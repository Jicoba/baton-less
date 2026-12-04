// 따라 하기 안내의 내용: 인계·인수 과정을 실제 화면 위에서 단계별로 보여 준다(움직이는 쪽은 tour.js, 고르는 화면은 pages/guide.js).
// DOM 을 쓰지 않는 데이터만 둔다(tests/tour_check.mjs 가 node 로 읽어 화면 주소 · 요소 · 단추 이름을 대조한다).
//
// 장(chapter): { id, role, title, screen(화면 안내 키), route, learn(한 줄), steps }
// 단계(step):
//   t        강조할 요소(선택자 또는 목록 — 처음 찾은 것). 없거나 못 찾으면 가운데 카드로 설명한다
//   title · body   카드 글. [이름] 은 화면의 단추·메뉴 이름(시험이 실제 화면에 있는지 확인한다)
//   result   '누르면' 줄 · note  덧붙임(연습에서 누르지 않아도 되는 단추 등) · list  [제목, 설명] 목록 · preview  화면 안내의 결과 예시 키
//   do: "click"  사람이 그 요소를 직접 누르면 다음으로(그동안 그 요소만 누를 수 있다)
//   prep     보이기 전에 누를 요소(탭 고르기처럼 자료를 바꾸지 않는 것만) · leave  떠날 때 누를 요소(연 패널 닫기)
//   optional 요소가 없으면 이 단계를 건너뛴다 · closeDrawer  보이기 전에 오른쪽 패널을 닫는다 · route  장의 화면과 다를 때
// 주소의 {pid} 는 연습할 프로젝트(보통 데모 — 합성 자료)로 바뀐다.

export const ROLES = [
  { id: "giver", name: "넘겨주는 분", who: "전임자", tone: 2, icon: "book",
    lead: "업무 폴더를 올려 출처가 붙은 인수인계서를 만들고, 확인·승인해 후임자에게 넘깁니다." },
  { id: "taker", name: "이어받는 분", who: "후임자", tone: 3, icon: "home",
    lead: "받은 인수인계서로 급한 일 · 달력 · 관계자를 챙기고, 모르는 것은 묻고, 인수 확인을 마칩니다." },
  { id: "basics", name: "화면 둘러보기", who: "모두", tone: 6, icon: "spark",
    lead: "메뉴 · 화면 안내 · 도우미 · 검색 · 설정처럼 어느 화면에서나 쓰는 것을 익힙니다." },
];

export const CHAPTERS = [
  // ───────── 넘겨주는 분(전임자) ─────────
  { id: "g-start", role: "giver", title: "프로젝트 만들기", screen: "projects", route: "/", learn: "업무 하나 = 프로젝트 하나, 카드로 단계 보기",
    steps: [
      { t: "#new-project", title: "업무 폴더 하나 = 프로젝트 하나",
        body: "인수인계할 업무마다 프로젝트를 하나 만듭니다. [새 프로젝트]를 누르고 이름을 적어 [만들기]를 누르면 자료를 올리는 화면으로 갑니다.",
        note: "연습은 데모 프로젝트(합성 자료)로 하니 지금 누르지 않아도 됩니다." },
      { t: "[data-pid='{pid}']", title: "카드 한 장에 진행 단계",
        body: "카드 아래 다섯 칸이 인수인계 단계입니다 — 자료 → 초안 → 승인 → 게시 → 인수 확인. 지금 단계와 다음 할 일이 적혀 있고, 카드를 누르면 그 단계의 화면이 열립니다." },
    ] },
  { id: "g-docs", role: "giver", title: "자료 올리기", screen: "documents", route: "/p/{pid}", learn: "폴더째 올리고 처리 결과 확인",
    steps: [
      { t: "#dropzone", title: "업무 폴더를 통째로",
        body: "폴더를 여기로 끌어다 놓거나 [폴더 선택]을 누릅니다. 하위 폴더까지 한 번에 읽고, 한글 · PDF · 엑셀 · 워드 · 메일 · 그림을 처리합니다. 원본 파일은 바뀌지 않습니다.",
        result: "파일 수 · 형식 · 제외할 파일 요약이 먼저 나오고, [올리고 처리 시작]을 눌러야 올라갑니다." },
      { t: "#stats", optional: true, title: "이 PC 에서 AI 없이 처리",
        body: "올린 문서를 읽고, 성격(공식문서 · 개인메모 · 참고자료 · 메일)을 나누고, 개인정보를 찾고, 검색을 준비합니다. 숫자가 그 결과입니다." },
      { t: "#doc-table", title: "문서마다 카드",
        body: "형식 · 성격 · 처리 상태가 붙습니다. 문서를 누르면 원문(쪽 · 문단 · 셀 위치) · 요약 · 원래 모양 미리보기가 열립니다." },
      { t: "#next-step .next-step", optional: true, title: "다음 할 일",
        body: "처리가 끝나면 여기서 다음 화면([개인정보 살펴보기] · 초안 만들기)으로 이어집니다." },
    ] },
  { id: "g-pii", role: "giver", title: "개인정보 살펴보기", screen: "pii", route: "/p/{pid}/pii", learn: "잘못 찾은 값 빼기 · 놓친 값 지정 · 가리는 방식",
    steps: [
      { t: ".pii-stats", title: "찾은 개인정보",
        body: "이름 · 전화 · 주민번호 · 계좌 같은 개인정보를 이 PC 에서 찾았습니다. 같은 값은 한 줄로 묶어 보여 줍니다." },
      { t: "#values", prep: "#pii-tabs [data-panel='values']", title: "잘못 찾은 값 빼기",
        body: "기관명이나 업무 용어처럼 개인정보가 아닌 값은 [개인정보 아님]으로 뺍니다. 위의 칩을 누르면 그 종류만 봅니다. 검토한 결과는 프로젝트 전체에 적용됩니다." },
      { t: "#pii-tabs [data-panel='include']", do: "click", title: "놓친 값 직접 지정",
        body: "탐지기가 놓친 값이 있으면 직접 적습니다. 눌러 보세요." },
      { t: "#include-form", title: "값과 종류를 적으면",
        body: "모든 문서에서 같은 값을 함께 가립니다. 지정한 값은 [검토 기록]에 남아 언제든 되돌릴 수 있습니다." },
      { t: "#pii-tabs [data-panel='policy']", title: "가리는 방식",
        body: "종류마다 가명([인물1]) · 일부 가림(홍*동) · 지움 중 고릅니다. 내려받는 사본과 다른 PC 의 AI 로 보내는 글에 쓰입니다.",
        note: "인수인계서를 만드는 데는 꼭 필요하지 않습니다 — 자료를 남에게 줄 때 씁니다." },
    ] },
  { id: "g-draft", role: "giver", title: "초안 만들기", screen: "handover", route: "/p/{pid}/handover", learn: "출처가 붙은 초안 · 진행 상태 · 섹션 구성",
    steps: [
      { t: ["#generate", "#generate2"], title: "초안은 몇 초면",
        body: "누르면 섹션마다 항목이 정리되고 모든 항목에 출처가 붙습니다. AI 없이도 바로 되고, AI 를 연결하면 문장을 다듬습니다. 다시 만들어도 이전 버전은 [버전 기록]에 남습니다.",
        note: "데모에는 초안이 이미 있으니 누르지 않아도 됩니다.", preview: "handover" },
      { t: ".ho-status", title: "어디까지 왔나",
        body: "단계(초안 → 검토·수정 → 승인 → 게시)와 출처가 붙은 항목 · 확인한 항목 비율이 보입니다." },
      { t: "#info-open", title: "인계·인수 정보",
        body: "기관 · 부서 · 전임자 · 후임자 · 인계일을 적습니다. 한글 문서의 머리와 후임자 홈에 쓰입니다." },
      { t: "#ho-nav", title: "섹션 목록",
        body: "[한눈에 보기] · [확인할 곳] · 섹션 목록입니다. 고리는 확인한 만큼 차고, 주황 숫자는 먼저 볼 곳의 수입니다." },
      { t: "#plan", title: "업무에 맞는 섹션",
        body: "표준 서식(사무 인계·인수서)에 자료의 단서로 업무별 섹션(계약 · 위원회 · 정보시스템 등)을 더합니다. [섹션 구성]에서 끄거나 직접 더합니다." },
    ] },
  { id: "g-review", role: "giver", title: "확인하고 고치기", screen: "handover", route: "/p/{pid}/handover", learn: "확인할 곳부터 · 출처 눌러 원문과 대조 · 고치고 저장",
    steps: [
      { t: "#ho-nav [data-view='queue:flagged']", do: "click", title: "확인할 곳부터",
        body: "근거가 약하거나(검증 필요) 자료끼리 다른(충돌) 항목만 모아 봅니다. 승인 전에 꼭 정리할 곳입니다. 눌러 보세요." },
      { t: ["#ho-pane .ho-item .src-chip", "#ho-pane .src-chip"], do: "click", title: "출처 눌러 보기",
        body: "항목 아래 파일 이름이 출처입니다. 눌러서 원문과 맞춰 보세요." },
      { t: ".drawer", optional: true, title: "원문 문장 그대로",
        body: "근거가 된 인용문과 쓴 문장을 견줍니다. [원문에서 보기]를 누르면 문서의 그 위치가 강조되어 열립니다." },
      { t: "#ho-pane .ho-item", closeDrawer: true, title: "맞으면 표시, 틀리면 고치기",
        body: "맞으면 왼쪽 칸에 체크합니다. 글자를 누르면 바로 고칠 수 있고, 고치면 아래에 [저장] 막대가 나옵니다. 저장할 때마다 새 버전이 남습니다." },
      { t: "#doc-style", title: "한글 서식",
        body: "내려받을 한글(HWPX) 파일의 글꼴 · 기호 · 꾸밈을 고릅니다. 기관에서 쓰던 한글 파일을 올리면 서식만 읽어 맞춥니다(글은 남기지 않습니다)." },
    ] },
  { id: "g-questions", role: "giver", title: "질문함에 답하기", screen: "questions", route: "/p/{pid}/questions", learn: "자료에 없는 것을 답해 인수인계서에 반영",
    steps: [
      { t: "#q-tabs", title: "답을 기다리는 질문",
        body: "초안에서 자료로 채우지 못한 빈 곳과 후임자가 물은 것이 모입니다." },
      { t: "#q-list", optional: true, title: "질문 고르기",
        body: "왼쪽에서 질문을 고르면 오른쪽에 답을 적는 칸이 열립니다." },
      { t: "#q-detail", optional: true, title: "아는 대로 답하기",
        body: "답을 적고 [답하고 인수인계서에 반영]을 누르면 그 섹션에 '전임자 답변' 출처로 들어갑니다. 필요 없는 질문은 [묻지 않음]." },
      { t: "#q-copy", title: "따로 쓰는 PC 라면",
        body: "후임자가 다른 PC 에서 쓰면 질문이 저절로 오가지 않습니다. [질문 복사]로 메일 · 메신저에 붙여 보내고, 받은 답은 그 칸에 적어 [답 저장]을 누릅니다." },
    ] },
  { id: "g-publish", role: "giver", title: "승인하고 넘기기", screen: "handover", route: "/p/{pid}/handover", learn: "승인 · 게시 · 버전 · 내려받기 · 넘기는 방법",
    steps: [
      { t: [".ho-hero-act [data-action]", ".ho-hero-act"], title: "승인 → 게시",
        body: "다 확인했으면 [승인] → 점검 창 확인 → [승인], 이어서 [후임자에게 게시]를 누릅니다. 게시해야 후임자 홈 · 달력 · 질의응답에 보입니다.",
        note: "게시한 뒤에 고치면 '검토 중'으로 돌아가고, 다시 게시할 때까지 후임자 화면은 그대로입니다." },
      { t: "#history", optional: true, title: "버전 기록",
        body: "만들고 고친 버전이 모두 남습니다. 버전끼리 비교하거나 되돌릴 수 있습니다." },
      { t: "#downloads", optional: true, title: "내려받기",
        body: "인수인계서 한글(HWPX) · 마크다운, 업무 달력(ICS), 연락망(엑셀), 완료 보고, 옮기기 파일을 받습니다." },
      { title: "후임자에게 넘기는 방법",
        body: "게시만으로는 알림이 가지 않습니다. 게시한 뒤 [후임자에게 넘기는 방법]에서 상황에 맞게 고릅니다.",
        list: [["같은 PC 를 함께 씀", "후임자가 프로젝트를 열고 [후임자 홈]으로 갑니다."],
          ["후임자 PC 가 따로 있음", "[옮기기 파일 받기]로 .baton.zip 을 받아 보안 USB 같은 허용된 방법으로 전합니다(원본이 가려지지 않은 채 들어 있습니다)."],
          ["같은 사무실 망", "[설정] → 앱에서 같은 망 공유를 켜면 접속 주소와 접근 코드가 나옵니다."],
          ["문서만 넘김", "[한글 문서 받기] — 프로그램 없이 읽지만 출처 누르기 · 질의응답 · 인수 확인은 못 씁니다."]] },
    ] },

  // ───────── 이어받는 분(후임자) ─────────
  { id: "t-open", role: "taker", title: "받은 것 열기", screen: "projects", route: "/", learn: "옮기기 파일 열기 · 프로젝트 고르기",
    steps: [
      { t: "#open-pkg", title: "받은 파일 열기",
        body: "전임자가 준 .baton.zip 을 고르면 원본 · 인수인계서(버전 기록) · 질의응답 · 질문함이 그대로 든 프로젝트로 열립니다.",
        note: "같은 PC 면 프로젝트 카드를, 같은 망이면 전임자가 알려 준 주소로 들어갑니다." },
      { t: "[data-pid='{pid}']", title: "카드를 누르면",
        body: "게시된 프로젝트는 카드를 누르면 바로 [후임자 홈]이 열립니다." },
    ] },
  { id: "t-home", role: "taker", title: "후임자 홈", screen: "home", route: "/p/{pid}/home", learn: "급한 일 · 출처 · 달력과 연락망 받아 두기",
    steps: [
      { t: "#su-tabs", title: "숫자 칸이 곧 탭",
        body: "할 일 · 진행 중인 현안 · 먼저 인사할 관계자 · 인수 확인. 칸을 누르면 그 묶음만 보입니다." },
      { t: [".dday-row .dday", ".su-panel[data-pane='todo'] .cal-item"], prep: "#su-tabs [data-tab='todo']", do: "click", title: "가까운 마감부터",
        body: "오늘부터 30일 안의 일이 D-day 순서로 놓입니다. 하나를 눌러 보세요." },
      { t: ".drawer", optional: true, title: "원문 문장과 출처",
        body: "어느 문서의 어느 문장에서 왔는지 바로 보입니다. 출처를 누르면 원문이 열립니다." },
      { t: "#su-tabs [data-tab='people']", closeDrawer: true, do: "click", title: "먼저 인사할 관계자",
        body: "연락망 섹션의 관계자를 명함처럼 봅니다. 눌러 보세요." },
      { t: [".person-grid", ".su-panel[data-pane='people']"], title: "연락처 확인",
        body: "'번호가 문서마다 다릅니다'가 붙은 연락처는 확인하고 쓰세요." },
      { t: ".page-head .actions", title: "받아 두기",
        body: "[내 달력에 넣기]로 받은 파일은 Outlook 에서는 그냥 열고, 구글 · 네이버 달력에서는 '가져오기'로 고릅니다. [연락망(엑셀)]도 받아 둡니다." },
    ] },
  { id: "t-calendar", role: "taker", title: "업무 달력", screen: "calendar", route: "/p/{pid}/calendar", learn: "월 · 연간 · 목록으로 시기별 할 일 보기",
    steps: [
      { t: "#cal-view", title: "월 · 연간 · 목록",
        body: "인수인계서의 '시기별 할 일'을 달력으로 봅니다. 마감은 눈에 띄게, 해마다 하는 일은 같은 달에 표시됩니다." },
      { t: ["#cal-prev", "#cal-view"], title: "달 넘기기",
        body: "‹ › 단추나 키보드 ← → 로 넘깁니다. [오늘]은 이번 달로 돌아옵니다." },
      { t: ["[data-ev]"], do: "click", optional: true, title: "일정 누르기",
        body: "일정을 누르면 오른쪽에 원문 문장과 출처가 보입니다. 눌러 보세요." },
      { t: "#cal-panel", title: "고른 일정의 근거",
        body: "일정마다 근거 문서가 붙어 있어, 왜 그날 해야 하는지 바로 확인합니다." },
    ] },
  { id: "t-qa", role: "taker", title: "질의응답", screen: "qa", route: "/p/{pid}/qa", learn: "자료에 묻고 근거 확인 · 없으면 전임자에게",
    steps: [
      { t: "#qa-form", title: "평소 말투 그대로",
        body: "'위원회는 1년에 몇 번 열리나요?'처럼 적고 [묻기]를 누릅니다. 전임자 자료와 인수인계서에서 근거를 찾아 답합니다.",
        result: "답 문장마다 [E1] 같은 근거 번호가 붙고, 번호를 누르면 원문이 열립니다." },
      { t: ".notice.dark", optional: true, title: "AI 연결이 필요한 기능",
        body: "쓸 AI 가 없으면 이 화면이 잠겨 있습니다. [설정] → AI 에서 이 PC 모델(인터넷 없이)이나 LLM 서버를 고르면 열립니다." },
      { t: "#qa-list", optional: true, title: "답과 근거",
        body: "자료에 없으면 없다고 답합니다. 그럴 때는 [전임자에게 묻기]로 질문함에 넣어 둡니다." },
    ] },
  { id: "t-manual", role: "taker", title: "업무매뉴얼", screen: "manual", route: "/p/{pid}/manual", learn: "내 상황에 맞는 첫 주 · 달별 할 일",
    steps: [
      { t: "#m-level", title: "내 상황 고르기",
        body: "이 업무를 처음 맡았는지, 비슷한 경험이 있는지에 따라 설명의 깊이가 달라집니다." },
      { t: "#m-make-btn", title: "매뉴얼 만들기",
        body: "첫 주 할 일 · 달별 할 일 · 꼭 챙길 점으로 정리합니다. 뒤에서 만들어지니 다른 화면을 써도 되고, 끝나면 오른쪽 아래 도우미에 알림이 뜹니다.",
        note: "만든 매뉴얼은 버전으로 남고 [한글 파일 받기]로 내려받습니다.", preview: "manual" },
      { t: "#m-tabs", optional: true, title: "만든 매뉴얼 보기",
        body: "묶음을 바꿔 보며 항목마다 붙은 출처를 확인합니다." },
    ] },
  { id: "t-ack", role: "taker", title: "인수 확인 · 완료 보고", screen: "home", route: "/p/{pid}/home", learn: "섹션별로 읽고 확인 · 완료 보고 내려받기",
    steps: [
      { t: "#su-tabs [data-tab='acks']", do: "click", title: "인수 확인 칸",
        body: "넘겨받은 내용을 섹션별로 확인하는 곳입니다. 눌러 보세요." },
      { t: ["#ack-card", ".su-panel[data-pane='acks']"], title: "읽고 체크하기",
        body: "이름을 적고, 섹션마다 [읽기]로 읽은 뒤 체크합니다. 전임자가 게시하기 전이면 여기는 비어 있습니다." },
      { title: "마지막 한 걸음",
        body: "다 체크하면 [인수 확인 완료] → [완료 보고 내려받기(한글)]. 인수 확인은 인수인계서 버전 기록에 남습니다.",
        note: "메뉴의 [인수인계서]는 전임자가 고치는 화면입니다. 읽기는 후임자 홈의 [읽기]를 쓰세요." },
    ] },

  // ───────── 화면 둘러보기(모두) ─────────
  { id: "b-shell", role: "basics", title: "화면 틀", screen: "documents", route: "/p/{pid}", learn: "메뉴 묶음 · 자료 찾기 · 화면 안내 · 현황 패널",
    steps: [
      { t: "#side-nav", title: "메뉴 묶음",
        body: "프로젝트를 열면 준비 │ 전임자 │ 후임자 │ 도구 순서로 화면이 묶여 보입니다. 위에서 아래로 내려가면 인수인계 순서입니다." },
      { t: "#top-search", optional: true, title: "자료 찾기",
        body: "어느 화면에서든 이 프로젝트의 자료를 찾습니다. 문장으로 물어도 됩니다." },
      { t: "#explain-btn", optional: true, title: "화면 안내",
        body: "지금 화면이 하는 일 · 쓰는 순서 · 결과 예시를 봅니다. 그 안의 [이 화면 따라 해 보기]로 이 안내를 바로 시작합니다." },
      { t: "#rail:not(.hidden)", optional: true, title: "인수인계 현황",
        body: "다음 할 일과 단계가 늘 오른쪽에 보입니다. 위쪽 바의 패널 단추로 접고 펼칩니다." },
      { t: "#side-util", title: "설정 · 사용 안내",
        body: "[설정]에서 AI · LLM 서버 · 이 PC · 앱을 정하고, [사용 안내]에서 언제든 이 안내로 돌아옵니다. 그 아래에는 지금 쓰는 AI 상태가 보입니다." },
    ] },
  { id: "b-assistant", role: "basics", title: "도우미 · 기다리지 않기", screen: "documents", route: "/p/{pid}", learn: "작업 현황 · 묻고 답하기 · 뒤에서 도는 AI 작업",
    steps: [
      { t: "#as-fab", do: "click", title: "오른쪽 아래 도우미",
        body: "뒤에서 도는 작업이 있으면 숫자와 도는 테두리가, 새로 끝난 결과가 있으면 점이 보입니다. 눌러 보세요." },
      { t: "#as-panel", leave: "#as-close", title: "작업 현황 · 묻고 답하기",
        body: "초안 · 매뉴얼 · 질의응답 같은 AI 작업은 화면을 떠나도 계속됩니다. [결과 보기]로 그 화면에 가고, [묻고 답하기]에서 자료에 바로 묻습니다." },
    ] },
  { id: "b-search", role: "basics", title: "자료 찾기", screen: "search", route: "/p/{pid}/search", learn: "뜻으로 찾기 · 낱말로 찾기 · 거르기",
    steps: [
      { t: "#search-form", title: "물어보듯 입력",
        body: "'강의실 대관 기한'처럼 적으면 뜻이 가까운 내용과 낱말이 맞는 내용을 함께 찾습니다." },
      { t: "#mode-tabs", title: "찾는 방식",
        body: "[하이브리드]가 기본입니다. 뜻으로만 찾거나 낱말로만 찾을 수도 있고, 형식 · 폴더로 거릅니다." },
      { t: "#results", optional: true, title: "결과에서 원문으로",
        body: "결과마다 파일 이름과 쪽 · 문단 · 셀 위치가 붙습니다. 누르면 원문의 그 자리로 갑니다." },
    ] },
  { id: "b-settings", role: "basics", title: "설정 한곳", screen: "settings", route: "/settings", learn: "쓸 AI 고르기 · LLM 서버 · 이 PC 진단",
    steps: [
      { t: "#set-tabs", title: "설정은 여기 한곳",
        body: "AI(쓸 AI · 기능별 AI) · LLM 서버(켜기 · 모델 받기) · 이 PC(사양 진단 · 글자 읽기) · 앱(실행 상태 · 같은 망 공유 · 자료 폴더)." },
      { title: "AI 가 없어도 됩니다",
        body: "초안 · 검색 · 달력 · 개인정보 찾기는 AI 없이 됩니다. 문장 다듬기 · 질의응답 같은 AI 기능만 잠기고, AI 를 고르면 바로 열립니다.",
        list: [["이 PC · 바로 실행", "받아 둔 Gemma · EXAONE 을 인터넷 없이 — 자료가 이 PC 밖으로 나가지 않습니다."],
          ["이 PC 의 LLM 서버", "GPU 가 있으면 더 큰 모델을 빠르게."],
          ["다른 PC 의 LLM 서버", "같은 망의 서버 — 개인정보는 가명으로 바꿔 보냅니다."]] },
    ] },
];

/** 화면 안내 키 → 그 화면을 다루는 장(화면 안내의 [이 화면 따라 해 보기]) */
export const SCREEN_CHAPTER = {
  projects: "g-start", documents: "g-docs", pii: "g-pii", handover: "g-review", questions: "g-questions",
  home: "t-home", calendar: "t-calendar", qa: "t-qa", manual: "t-manual", search: "b-search", settings: "b-settings",
};

export const chaptersOf = (role) => CHAPTERS.filter((c) => c.role === role);
export const chapterById = (id) => CHAPTERS.find((c) => c.id === id);
