// 사용 안내: 인계·인수의 흐름을 과정(전임자 · 후임자 · 둘러보기)별 장으로 보여 주고, 장을 누르면 그 화면에서 바로 따라 한다(tour.js).
// 아래에는 화면 밖의 일(켜고 끄기 · 넘기는 방법 · 막힐 때)을 접어 둔다. 장의 내용은 tours.js 한곳에 있다.
import { api } from "../api.js";
import { GUIDE_EVENT, choosePid, chosenPid, doneSet, nextChapterOf, resetProgress, startTour } from "../tour.js";
import { ROLES, chaptersOf } from "../tours.js";
import { $, $$, html, icon, mount, pageChip, ring } from "../ui.js";

const SCREEN_ICON = { projects: "folder", documents: "doc", pii: "shield", handover: "book", questions: "inbox", home: "home",
  calendar: "calendar", qa: "chat", manual: "guide", search: "search", settings: "gear" };

export async function render(main) {
  let projects = [];
  try { projects = await api.get("/projects"); } catch { /* 프로젝트가 없어도 안내는 보인다 */ }
  const demo = projects.find((p) => p.is_demo);
  let pid = [chosenPid(), demo?.id, projects[0]?.id].find((id) => id && projects.some((p) => p.id === id)) || null;

  function draw() {
    const done = doneSet();
    const progress = (role) => {
      const list = chaptersOf(role);
      return { n: list.length, d: list.filter((c) => done.has(c.id)).length };
    };
    const startLabel = (role) => { const p = progress(role); return p.d === 0 ? "시작" : p.d === p.n ? "다시 보기" : "이어서"; };
    mount(main, html`
      <div class="page-head">
        <div>${pageChip("guide")}<h1>사용 안내</h1>
          <p class="sub">인계·인수의 흐름을 실제 화면 위에서 한 단계씩 따라 하며 익힙니다. 빛나는 곳을 보고, 카드의 설명을 읽고, 필요한 곳은 직접 누릅니다.</p></div>
        <div class="actions gd-practice">
          <label class="small muted" for="gd-pid">연습할 프로젝트</label>
          ${projects.length ? html`<select class="select input" id="gd-pid">${projects.map((p) => html`<option value="${p.id}" ${p.id === pid ? "selected" : ""}>${p.is_demo && !p.name.startsWith("데모") ? "데모 · " : ""}${p.name}</option>`)}</select>`
            : html`<span class="flag warn">프로젝트 없음</span>`}
        </div>
      </div>
      ${projects.length ? (projects.find((p) => p.id === pid)?.is_demo ? "" : html`<div class="notice warn small gd-warn">${icon("shield")}<span>데모가 아닌 프로젝트를 골랐습니다. 안내는 화면을 보여 주기만 하고 자료를 바꾸지 않지만, '직접 눌러 보세요' 단계의 결과(탭 · 열린 패널)는 그 프로젝트 화면에 그대로 보입니다.</span></div>`)
        : html`<div class="notice small gd-warn">${icon("folder")}<span>연습할 프로젝트가 없습니다. [프로젝트] 화면에서 새 프로젝트를 만들면(데모가 켜져 있으면 데모가 저절로 생깁니다) 그 프로젝트로 따라 합니다. '화면 둘러보기'의 설정 장은 지금도 됩니다.</span></div>`}

      <section class="bento gd-hero">
        <div class="tile dark span-8 gd-hero-main">
          <span class="gd-kicker">${icon("spark")}따라 하기</span>
          <h2>화면을 직접 눌러 보며, 한 장에 1분</h2>
          <p class="muted">장마다 그 화면으로 옮겨 가 '여기를 보세요'를 비추고, 무엇을 하는 곳인지 · 누르면 무엇이 나오는지 알려 줍니다. 언제든 멈추고(Esc) 이어서 할 수 있으며, 마친 장은 표시됩니다.</p>
          <div class="hero-actions row">
            <button class="btn primary lg" data-role="giver">${icon("book")}전임자 과정 ${startLabel("giver")}</button>
            <button class="btn lg on-tile" data-role="taker">${icon("home")}후임자 과정 ${startLabel("taker")}</button>
          </div>
        </div>
        <div class="card span-4 gd-rings">
          ${ROLES.map((r) => {
            const p = progress(r.id);
            return html`<button type="button" class="gd-ring-row" data-role="${r.id}" title="${r.name} 과정 ${startLabel(r.id)}">
              ${ring(p.n ? p.d / p.n : 0, { size: 40, stroke: 5, label: `${p.d}/${p.n}`, ok: p.d === p.n })}
              <span><b>${r.name}</b><span class="tiny muted">${r.who} · 장 ${p.n}개</span></span>${icon("check", `ico gd-ring-ok ${p.d === p.n ? "" : "hidden"}`)}</button>`;
          })}
        </div>
      </section>

      <h2 class="section-title gd-title">인계·인수 흐름</h2>
      <p class="small muted gd-title-sub">위에서 아래로 일이 흘러갑니다. 장을 누르면 그 화면에서 바로 따라 합니다.</p>
      ${lane(ROLES[0], done)}
      <div class="gd-bridge" role="note">
        <span class="gd-bridge-line" aria-hidden="true"></span>
        <div class="gd-bridge-card">${icon("upload")}<div><b>전임자가 승인 · 게시하면 후임자가 이어받습니다</b>
          <span class="gd-bridge-ways"><span>같은 PC</span><span>옮기기 파일(.baton.zip)</span><span>같은 망 공유</span><span>한글 문서만</span></span></div></div>
        <span class="gd-bridge-line" aria-hidden="true"></span>
      </div>
      ${lane(ROLES[1], done)}
      ${lane(ROLES[2], done)}

      <h2 class="section-title gd-title">더 알아 두기</h2>
      <div class="gd-more">${MORE.map(([ic, title, body], i) => html`<details class="card gd-detail" ${i === 0 ? "open" : ""}>
        <summary>${icon(ic)}<b>${title}</b><span class="gd-chev" aria-hidden="true"></span></summary><div class="gd-detail-body">${body()}</div></details>`)}</div>
      <div class="row gd-foot">
        <button class="btn sm ghost" id="gd-reset" title="이 브라우저에 기억한 '마친 장' 표시를 지웁니다(자료는 그대로)">진행 기록 지우기</button>
        <span class="spacer"></span>
        <span class="tiny faint">본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.</span>
      </div>`);
    bind();
  }

  function lane(role, done) {
    const list = chaptersOf(role.id);
    const nextId = nextChapterOf(role.id);
    const d = list.filter((c) => done.has(c.id)).length;
    return html`<section class="card gd-lane tone-${role.tone}">
      <div class="gd-lane-head">
        <span class="gd-lane-ico">${icon(role.icon)}</span>
        <div class="gd-lane-t"><h3>${role.name}<span class="muted">(${role.who})</span></h3><p class="small muted">${role.lead}</p></div>
        <div class="gd-lane-prog"><span class="small"><b>${d}</b>/${list.length} 마침</span>
          <div class="seg-progress" aria-hidden="true">${list.map((c) => html`<span class="${done.has(c.id) ? "done" : c.id === nextId ? "now" : ""}"></span>`)}</div></div>
        <button class="btn sm" data-role="${role.id}" data-from-start="1">${icon("guide")}처음부터</button>
      </div>
      <ol class="gd-steps">${list.map((c, i) => {
        const isDone = done.has(c.id);
        const isNext = !isDone && c.id === nextId;
        return html`<li style="--i:${i}"><button type="button" class="gd-step ${isDone ? "done" : ""} ${isNext ? "next" : ""}" data-ch="${c.id}">
          <span class="gd-no">${isDone ? icon("check") : i + 1}</span>
          <span class="gd-step-main"><span class="gd-step-h">${icon(SCREEN_ICON[c.screen] || "doc")}<b>${c.title}</b></span>
            <span class="gd-step-d">${c.learn}</span>
            <span class="gd-step-m"><span class="tiny muted">${c.steps.length}단계 · 약 ${c.steps.length > 4 ? 2 : 1}분</span>
              ${isDone ? html`<span class="flag ok">마침</span>` : isNext ? html`<span class="flag info">다음 차례</span>` : ""}<span class="gd-go">따라 하기 →</span></span></span>
        </button></li>`;
      })}</ol>
    </section>`;
  }

  function bind() {
    $("#gd-pid")?.addEventListener("change", (e) => { pid = Number(e.target.value) || null; choosePid(pid); draw(); });
    $$("[data-role]", main).forEach((b) => (b.onclick = () => {
      const role = b.dataset.role;
      startTour({ role, chapter: b.dataset.fromStart ? chaptersOf(role)[0].id : "", pid, chain: true });
    }));
    $$("[data-ch]", main).forEach((b) => (b.onclick = () => startTour({ chapter: b.dataset.ch, pid, chain: true })));
    $("#gd-reset").onclick = () => { if (confirm("마친 장 표시를 모두 지울까요? (프로젝트와 자료는 그대로입니다)")) resetProgress(); };
  }

  const onProgress = () => { if (main.isConnected && location.pathname === "/guide") draw(); };
  window.addEventListener(GUIDE_EVENT, onProgress);
  draw();
  return () => window.removeEventListener(GUIDE_EVENT, onProgress);
}

// ── 더 알아 두기: 화면 밖의 일 ──
const table = (head, rows) => html`<div class="table-wrap"><table class="tbl gd-tbl"><thead><tr>${head.map((h) => html`<th>${h}</th>`)}</tr></thead>
  <tbody>${rows.map((r) => html`<tr>${r.map((c, i) => (i ? html`<td>${c}</td>` : html`<td><b>${c}</b></td>`))}</tr>`)}</tbody></table></div>`;

const MORE = [
  ["window", "켜고 끄기", () => html`
    <ol class="gd-ol">
      <li><b>실행 파일(Baton-less.exe)</b> — 바탕 화면처럼 짧은 위치에 두고 더블클릭합니다. 파란 보안 창이 뜨면 <b>추가 정보 → 실행</b>. 처음 한 번은 준비 화면이 잠시 보이고 옆에 <code>Baton-less-data</code> 폴더가 생깁니다. 끌 때는 창을 닫습니다(X) — 진행 중인 작업이 있으면 먼저 묻습니다.</li>
      <li><b>폴더로 받았다면(run.bat)</b> — 압축을 푼 폴더의 <code>run.bat</code> 을 더블클릭합니다. 처음 한 번은 필요한 것을 이 폴더 안에 받느라 몇 분 걸리고, 준비되면 브라우저가 열립니다. 쓰는 동안 검은 창은 켜 두고, 다 쓰면 그 창을 닫거나 <code>stop.bat</code> 을 누릅니다.</li>
      <li><b>인터넷이 없는 PC</b> — 인터넷이 되는 PC 에서 한 번 켜서 모델 받기가 끝난 뒤(왼쪽 아래 '모델 받는 중'이 사라지면) 폴더째 옮깁니다. 실행 파일이면 <code>Baton-less.exe</code> 와 <code>Baton-less-data</code> 를 함께 옮깁니다.</li>
    </ol>
    <p class="small muted">올린 자료는 프로그램 안 데이터베이스에 복사본으로 저장되고, PC 의 원래 파일은 바뀌지 않습니다. 옮기는 폴더에는 올린 자료와 설정이 함께 들어 있으니 다른 사람에게 그대로 주지 마세요.</p>`],
  ["upload", "후임자에게 넘기는 방법", () => html`
    <p class="small">게시만으로는 후임자에게 알림이 가지 않습니다. 인수인계서 화면의 <b>후임자에게 넘기는 방법</b>에서 고릅니다.</p>
    ${table(["상황", "이렇게 합니다"], [
      ["같은 PC 를 함께 씀", "후임자가 프로젝트를 열고 후임자 홈으로 갑니다."],
      ["후임자 PC 가 따로 있음", "옮기기 파일(.baton.zip)을 받아 전달합니다. 후임자 PC 에도 이 프로그램을 켜 두어야 합니다."],
      ["같은 사무실 망에서 접속", "설정 → 앱에서 같은 망 공유를 켜고 다시 켜면 접속 주소와 접근 코드가 나옵니다. 쓰는 동안 이 PC 를 켜 둡니다."],
      ["문서만 넘김", "한글 문서를 받아 전합니다. 출처 누르기 · 질의응답 · 인수 확인은 쓸 수 없습니다."],
    ])}
    <p class="notice warn small gd-note">옮기기 파일에는 원본과 개인정보가 가려지지 않은 채 들어 있습니다. 메일 · 메신저로 보내지 말고 기관에서 허용한 방법(보안 USB, 내부 저장소 등)으로 전달하세요.</p>`],
  ["chat", "기다리지 않기 · 도우미", () => html`
    <ul class="gd-ul">
      <li>초안 · 매뉴얼 · 질의응답 같은 AI 작업은 <b>화면을 떠나도 계속됩니다</b>. 끝나면 오른쪽 아래 도우미 단추에 알림이 뜹니다.</li>
      <li>도우미의 <b>작업 현황</b>에서 진행을 보고 결과 화면으로 가며, <b>묻고 답하기</b>에서 자료에 바로 묻습니다. '매뉴얼 만들어 줘'처럼 적으면 확인 카드가 나온 뒤에 시작합니다.</li>
      <li>위쪽 바의 <b>화면 안내</b>는 지금 화면이 하는 일 · 쓰는 순서 · 결과 예시를 보여 줍니다. 메뉴에 마우스를 올리면 한 줄 설명이, 단추에 올리면 누르면 무엇이 되는지가 보입니다.</li>
      <li>뒤로 가기를 누르면 보던 화면이 보던 자리와 탭으로 돌아옵니다.</li>
      <li>기관의 문서 작성 규칙(개조식 · 끝맺음 · 날짜 표기)은 도구의 <b>작성 규칙</b>에서 올리거나 적으면 AI 가 그대로 씁니다.</li>
    </ul>`],
  ["shield", "AI 와 자료 안전", () => html`
    <ul class="gd-ul">
      <li>AI 를 연결하지 않아도 초안 · 검색 · 달력 · 개인정보 찾기가 됩니다. 문장 다듬기 · 질의응답 같은 AI 기능만 잠깁니다.</li>
      <li>설정 → AI 에서 <b>이 PC · 바로 실행</b>(Gemma · EXAONE)을 고르면 인터넷 없이 쓰고, 자료는 이 PC 밖으로 나가지 않습니다. 외부 AI 회사의 API 는 쓰지 않습니다.</li>
      <li>다른 PC 의 LLM 서버로 보낼 때는 이름 · 전화 같은 개인정보를 가명으로 바꿔 보냅니다.</li>
    </ul>`],
  ["lock", "막힐 때", () => table(["이런 경우", "이렇게 하세요"], [
    ["접근 코드를 물어요", "운영자가 코드를 정해 둔 경우입니다. 받은 코드를 넣습니다."],
    ["왼쪽 아래 '모델 받는 중'", "처음 한 번 뒤에서 모델을 받는 중입니다. 화면은 그대로 쓰면 되고, 창을 닫으면 다음에 이어서 받습니다."],
    ["'AI 연결 안 됨'", "고장이 아닙니다. AI 없이 되는 기능은 그대로 쓰고, 필요하면 설정 → AI 에서 고릅니다."],
    ["주소가 8001 처럼 달라요", "정상입니다. 다른 프로그램이 8000 번을 쓰면 비어 있는 번호로 켭니다."],
    ["'켜지 못했습니다'", "창을 그대로 캡처해 담당자에게 보냅니다. 실행 파일이면 시작 화면의 기록 열기로 까닭을 봅니다."],
    ["창을 닫은 뒤 바로 안 켜짐", "다시 켜고 조금 기다립니다. 자료를 복구하고 켜집니다."],
    ["다른 PC 에서 이어서 작업", "끈 뒤 폴더째(실행 파일이면 Baton-less-data 와 함께) 복사해 그 PC 에서 켭니다. 그 PC 에 쓰던 자료가 있으면 합쳐지지 않으니 옮기기 파일을 씁니다."],
    ["'이 파일은 열 수 없습니다'", "옮기기 파일 받기로 만든 .baton.zip 인지 확인합니다. 결과물 묶음과 한글 문서는 프로그램으로 열지 않고 그냥 읽습니다."],
    ["더 자세한 설정", "프로그램 폴더의 README.md 에 전산 담당자용 설정이 있습니다."],
  ])],
];
