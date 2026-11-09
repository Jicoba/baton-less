// 도우미(화면 오른쪽 아래 둥근 단추)
//  ① 작업 현황 — 뒤에서 도는 작업(자료 처리·초안·매뉴얼·질의응답·요약…)과 최근에 끝난 작업. 작업은 화면을 떠나도 계속 돈다.
//     끝난 작업은 목록에서 지울 수 있다(✕ · 목록 비우기 — 결과 화면은 그대로 열린다). 오래된 작업 기록은 앱이 켤 때 정리한다.
//  ② 묻고 답하기 — 지금 프로젝트 자료로 답한다(질의응답 화면과 같은 기록·같은 근거 대조). 인수인계서 초안·업무매뉴얼도 맡긴다.
//     최근 RECENT_DAYS 일의 질문만 보이고, [대화 비우기]는 이 브라우저의 도우미에서만 감춘다(기록은 [질의응답]에 남는다).
//     맡기는 일은 화면의 버튼과 같은 API 를 같은 기본값으로 부른다(결과 품질이 같다). 낱말로 알아들은 일은 바로 하지 않고
//     확인 카드를 먼저 보인다 — 잘못 알아들어 버전을 새로 만드는 일을 막는다. 섹션 고르기 같은 세부는 그 화면에서 한다.
import { api } from "./api.js";
import { AI_CHANGED, aiName, aiOptions, answerBy, answerHtml, capabilities, placeChip, reviewer, searchSummary, showSource, taskModel } from "./ai.js";
import * as jobs from "./jobs.js";
import { NAV_EVENT } from "./nav.js";
import { $, $$, dayLabel, fmtDate, html, icon, mount, progressBar, toast } from "./ui.js";

const TAB_KEY = "baton.assistant.tab";
const SEEN_KEY = "baton.jobs.seen";  // 확인한 끝난 작업 번호 중 가장 큰 값(이 브라우저)
const LEVELS = [["new", "이 업무를 처음 맡음"], ["similar", "비슷한 업무 경험 있음"], ["expert", "같은 업무를 해 봄"]];
// 맡길 일 알아듣기(낱말 규칙 — AI 없이). 질문처럼 끝나도 '만들어'가 있으면 맡기는 말로 본다
const INTENTS = [
  ["draft", /(인수인계서|인계서|초안)[^?？]{0,24}(만들|만드|작성|생성|써\s*줘|다시\s*해)/],
  ["manual", /(매뉴얼|메뉴얼)[^?？]{0,24}(만들|만드|작성|생성|써\s*줘|다시\s*해)/],
  ["jobs", /(작업|진행)\s*(현황|상태|상황)|(무엇|뭐)[이가]?\s*(돌|진행)/],
];
const EXAMPLES = ["이번 달에 할 일은?", "지금 진행 중인 현안은?", "협의할 사람과 연락처는?"];
const SHOWN_QA = 6;  // 도우미에 보이는 최근 질문 수(나머지는 질의응답 화면)
const RECENT_DAYS = 7;  // 도우미에는 이 날 수 안의 질문만(오래된 대화가 계속 쌓여 보이지 않게)
const CLEAR_KEY = (pid) => `baton.assistant.cleared.${pid}`;  // 이 브라우저에서 [대화 비우기]를 누른 때 {id: 마지막 질문 번호, at: 시각}

let getProject = () => null;
let open = false;
let tab = "jobs";
let caps = null;
let opts = null;
let lastShape = "";
let popTimer = null;
const threads = new Map();  // 프로젝트 → { history, cards, loading }
let cardSeq = 0;

const readPref = (k, d) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } };
const writePref = (k, v) => { try { localStorage.setItem(k, v); } catch { /* 이번만 */ } };
function clearedOf(pid) {
  try { const v = JSON.parse(readPref(CLEAR_KEY(pid), "null")); return { id: Number(v?.id) || 0, at: Number(v?.at) || 0 }; } catch { return { id: 0, at: 0 }; }
}

function ago(s) {
  if (!s) return "";
  const sec = Math.max(0, (Date.now() - new Date(s).getTime()) / 1000);
  if (sec < 60) return "방금";
  if (sec < 3600) return `${Math.floor(sec / 60)}분 전`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}시간 전`;
  return fmtDate(s);
}
function took(s) {
  const sec = Math.max(0, (Date.now() - new Date(s).getTime()) / 1000);
  return sec < 60 ? `${Math.floor(sec)}초째` : `${Math.floor(sec / 60)}분째`;
}

// ───────── 단추 · 패널 뼈대 ─────────
export function initAssistant({ project }) {
  getProject = project;
  tab = readPref(TAB_KEY, "jobs") === "chat" ? "chat" : "jobs";
  const root = document.createElement("div");
  root.className = "as-root";
  root.innerHTML = `
    <div class="as-pop hidden" id="as-pop" role="status" aria-live="polite"></div>
    <section class="as-panel hidden" id="as-panel" role="dialog" aria-label="도우미">
      <header class="as-head">
        <div class="as-tabs" role="tablist" aria-label="도우미 묶음">
          <button type="button" role="tab" class="as-tab" data-tab="jobs" id="as-tab-jobs">작업 현황<span class="as-tab-n" id="as-run-n"></span></button>
          <button type="button" role="tab" class="as-tab" data-tab="chat" id="as-tab-chat">묻고 답하기</button>
        </div>
        <button type="button" class="close-btn" id="as-close" aria-label="도우미 닫기">✕</button>
      </header>
      <div class="as-body" id="as-body"></div>
      <form class="as-input hidden" id="as-form">
        <textarea class="input" id="as-q" rows="1" maxlength="1000" placeholder="자료에 묻기 · '매뉴얼 만들어 줘'" aria-label="도우미에게 묻기"></textarea>
        <button class="btn primary" id="as-send" aria-label="보내기">보내기</button>
        <div class="as-hint tiny faint" id="as-hint"></div>
      </form>
    </section>
    <button type="button" class="as-fab" id="as-fab" aria-expanded="false" aria-controls="as-panel" title="도우미 — 작업 현황 · 묻고 답하기">
      <span class="as-fab-spin" aria-hidden="true"></span>${icon("chat").__html}<span class="as-fab-n hidden" id="as-fab-n"></span><span class="as-fab-dot hidden" id="as-fab-dot"></span>
      <span class="sr-only" id="as-fab-label">도우미 열기</span>
    </button>`;
  document.body.append(root);

  $("#as-fab").onclick = () => setOpen(!open);
  $("#as-close").onclick = () => setOpen(false);
  $$(".as-tab").forEach((b) => (b.onclick = () => setTab(b.dataset.tab)));
  $("#as-form").onsubmit = (e) => { e.preventDefault(); submit(); };
  $("#as-q").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); } };
  $("#as-q").oninput = (e) => { e.target.style.height = "auto"; e.target.style.height = `${Math.min(120, e.target.scrollHeight)}px`; };
  $("#as-panel").addEventListener("click", (e) => {
    if (e.target.closest("a[href]")) setOpen(false);  // 결과 화면으로 옮기면 패널이 그 화면을 가리지 않게
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && open && !document.querySelector(".modal-back") && !document.body.classList.contains("has-drawer")) setOpen(false);
  });
  const moved = () => { if (open) draw(true); };
  window.addEventListener(NAV_EVENT, moved);
  window.addEventListener("popstate", moved);
  window.addEventListener(jobs.JOBS_EVENT, () => { updateFab(); if (open) draw(false); });
  window.addEventListener(jobs.JOB_ENDED, (e) => ended(e.detail));
  // AI 설정(지금 쓰는 AI · 기능별 AI)을 바꾸면 저장해 둔 목록을 버리고 다시 읽는다 — '답: …' 이 설정 화면과 같게
  window.addEventListener(AI_CHANGED, () => loadAI(true).then(() => { if (open) draw(true); }));
  updateFab();
}

// AI 목록·기능별 사용 가능 여부(ai.js 가 30초 동안 재사용하고, 설정을 바꾸면 버린다)
async function loadAI(force = false) {
  [caps, opts] = await Promise.all([capabilities(force).catch(() => caps), aiOptions(force).catch(() => opts)]);
}

function setOpen(on) {
  open = on;
  $("#as-panel").classList.toggle("hidden", !on);
  $("#as-fab").setAttribute("aria-expanded", String(on));
  $("#as-fab-label").textContent = on ? "도우미 닫기" : "도우미 열기";
  document.body.classList.toggle("as-open", on);
  if (on) {
    hidePop();
    draw(true);
    loadAI().then(() => { if (open) hint(); });  // 다른 탭·창에서 바꾼 AI 설정도 열 때 맞춘다
    (tab === "chat" && getProject() ? $("#as-q") : $(`#as-tab-${tab}`)).focus({ preventScroll: true });
  }
}

function setTab(t) {
  tab = t;
  writePref(TAB_KEY, t);
  draw(true);
  if (t === "chat" && getProject()) $("#as-q").focus({ preventScroll: true });
}

// ───────── 둥근 단추: 도는 작업 수 · 확인하지 않은 결과 ─────────
function seenMax() {
  const v = Number(readPref(SEEN_KEY, ""));
  return Number.isFinite(v) && v > 0 ? v : null;
}
function markSeen() {
  const top = Math.max(0, ...jobs.list().filter((j) => !jobs.isActive(j)).map((j) => j.id));
  if (top > (seenMax() || 0) || seenMax() === null) writePref(SEEN_KEY, String(top || 1));
}

function updateFab() {
  const list = jobs.list();
  const run = list.filter(jobs.isActive).length + (jobs.prepareState()?.running ? 1 : 0);
  if (seenMax() === null && jobs.loaded()) markSeen();  // 처음 쓰는 브라우저: 예전 결과를 새 알림으로 세지 않는다
  const unseen = list.filter((j) => !jobs.isActive(j) && j.id > (seenMax() || 0) && j.kind !== "embed").length;
  $("#as-fab").classList.toggle("busy", run > 0);
  const n = $("#as-fab-n");
  n.textContent = run ? String(run) : "";
  n.classList.toggle("hidden", !run);
  $("#as-fab-dot").classList.toggle("hidden", !unseen || run > 0);
  $("#as-fab").title = run ? `도우미 — 뒤에서 도는 작업 ${run}개` : unseen ? `도우미 — 새로 끝난 작업 ${unseen}개` : "도우미 — 작업 현황 · 묻고 답하기";
  $("#as-run-n").textContent = run ? ` ${run}` : "";
}

// ───────── 그리기 ─────────
// 진행률만 바뀌었으면 그 줄만 고친다(패널 전체를 다시 그리면 고르던 상자·스크롤이 흐트러진다)
function shapeOf() {
  const p = getProject();
  const t = p ? threads.get(p.id) : null;
  return [tab, p?.id || 0, jobs.list().map((j) => `${j.id}:${jobs.isActive(j) ? "a" : j.status}`).join(","),
    jobs.prepareState()?.running ? "prep" : "", t ? `${t.history.length}:${t.cards.map((c) => c.id + c.state).join(".")}:${t.loading}` : ""].join("|");
}

function draw(full) {
  if (!open) return;
  const shape = shapeOf();
  const body = $("#as-body");
  if (!full && shape === lastShape) return patch(body);
  lastShape = shape;
  $$(".as-tab").forEach((b) => { const on = b.dataset.tab === tab; b.classList.toggle("on", on); b.setAttribute("aria-selected", String(on)); });
  const p = getProject();
  $("#as-form").classList.toggle("hidden", tab !== "chat" || !p);
  if (tab === "jobs") {
    mount(body, jobsView());
    $$("[data-hide]", body).forEach((b) => (b.onclick = () => hideJobs([Number(b.dataset.hide)])));
    const all = $("#as-hide-all", body);
    if (all) all.onclick = () => hideJobs(jobs.list().filter((j) => !jobs.isActive(j)).map((j) => j.id));
    markSeen();
    updateFab();
    return;
  }
  if (!p) return mount(body, html`<div class="as-empty"><b>프로젝트를 열면 물어볼 수 있습니다</b>
    <p>그 프로젝트 자료를 근거로 답하고, 인수인계서 초안·업무매뉴얼을 맡길 수 있습니다. 맡긴 일의 진행은 [작업 현황]에서 봅니다.</p></div>`);
  const t = thread(p.id);
  const nearEnd = body.scrollHeight - body.scrollTop - body.clientHeight < 80;
  mount(body, chatView(p, t));
  bindChat(body, p, t);
  if (full || nearEnd) body.scrollTop = body.scrollHeight;
  hint();
}

function patch(root) {
  const byId = new Map(jobs.list().map((j) => [String(j.id), j]));
  $$("[data-job]", root).forEach((el) => {
    const j = byId.get(el.dataset.job);
    if (!j) return;
    const bar = $(".progress", el);
    if (bar) {
      const pct = Math.round((j.progress || 0) * 100);
      bar.setAttribute("aria-valuenow", String(pct));
      bar.firstElementChild.style.width = `${pct}%`;
    }
    const msg = $("[data-msg]", el);
    if (msg) msg.textContent = j.message;
    const pctEl = $("[data-pct]", el);
    if (pctEl) pctEl.textContent = `${Math.round((j.progress || 0) * 100)}%`;
    const tk = $("[data-took]", el);
    if (tk) tk.textContent = took(j.created_at);
  });
}

// ───────── ① 작업 현황 ─────────
function jobsView() {
  const all = jobs.list();
  const run = all.filter(jobs.isActive);
  const done = all.filter((j) => !jobs.isActive(j));
  const prep = jobs.prepareState();
  const busy = run.length || prep?.running;
  return html`
    ${busy ? html`<div class="as-sec">지금 도는 작업</div>` : done.length ? html`<div class="as-sec">지금 도는 작업 없음</div>`
      : html`<div class="as-empty"><b>지금 뒤에서 도는 작업이 없습니다</b>
      <p>인수인계서 초안·업무매뉴얼·질의응답·문서 요약은 화면을 떠나도 계속 돕니다. 진행과 결과는 여기에서 보고, 그 화면을 다시 열면 이어서 보입니다.</p></div>`}
    ${prep?.running ? html`<div class="as-job running"><div class="as-job-top"><span class="dot info"></span><b class="as-job-t">모델 받기${prep.label ? ` · ${prep.label}` : ""}</b>
      <span class="tiny muted">${Math.round((prep.progress || 0) * 100)}%</span></div>${progressBar(prep.progress)}
      <div class="as-job-msg">인터넷 없이도 켜지도록 이 폴더에 모델을 받고 있습니다${prep.waiting ? ` · 남은 ${prep.waiting}개` : ""}.</div>
      <div class="as-job-foot"><span class="tiny faint">이 PC</span><a class="btn sm" href="/settings">AI 설정</a></div></div>` : ""}
    ${run.map(jobRow)}
    ${done.length ? html`<div class="as-sec-row"><span class="as-sec">최근에 끝난 작업</span>
      <button type="button" class="btn ghost sm" id="as-hide-all" title="끝난 작업을 이 목록에서 지웁니다(결과는 그 화면에 그대로 남습니다)">목록 비우기</button></div>${done.map(jobRow)}` : ""}`;
}

// 끝난 작업을 목록에서 지운다 — 질의응답 답·초안·매뉴얼은 그 화면의 기록에 그대로 남는다
async function hideJobs(ids) {
  if (!ids.length) return;
  try {
    await jobs.hide(ids);
  } catch (err) { toast(err.message, true); }
}

function jobRow(j) {
  const act = jobs.isActive(j);
  const href = jobs.jobHref(j);
  const title = jobs.jobTitle(j);
  const dot = act ? "info" : j.status === "done" ? "ok" : "fail";
  const go = act ? "화면에서 보기" : j.status === "done" ? "결과 보기" : "그 화면으로";
  return html`<div class="as-job ${act ? "running" : j.status}" data-job="${j.id}">
    <div class="as-job-top"><span class="dot ${dot}" aria-hidden="true"></span><b class="as-job-t" title="${title}">${title}</b>
      <span class="tiny muted" ${act ? "data-pct" : ""}>${act ? `${Math.round((j.progress || 0) * 100)}%` : ago(j.finished_at)}</span>
      ${act ? "" : html`<button type="button" class="as-x" data-hide="${j.id}" aria-label="목록에서 지우기: ${title}" title="목록에서 지우기">✕</button>`}</div>
    ${act ? progressBar(j.progress) : ""}
    <div class="as-job-msg ${j.status === "failed" ? "fail" : ""}" data-msg>${j.message}</div>
    <div class="as-job-foot"><span class="tiny faint">${j.project_name || (j.project_id == null ? "전체" : getProject()?.id === j.project_id ? getProject().name : "")}${act ? html` · <span data-took>${took(j.created_at)}</span>` : ""}</span>
      ${href ? html`<a class="btn sm" href="${href}">${go}</a>` : ""}</div>
  </div>`;
}

// 끝난 작업 알림: 그 화면을 보고 있거나 패널에서 이미 보이면 띄우지 않는다
function ended(j) {
  if (j.kind === "qa") loadHistory(j.project_id);
  if (j.kind === "embed") return;  // 검색 준비는 왼쪽 상태 표시가 알린다
  const href = jobs.jobHref(j);
  const here = href && location.pathname === href.split("?")[0];
  if (open) return;
  if (here) return;
  pop(j, href);
}

function pop(j, href) {
  const box = $("#as-pop");
  const ok = j.status === "done";
  mount(box, html`<span class="dot ${ok ? "ok" : "fail"}" aria-hidden="true"></span>
    <div class="as-pop-t"><b>${jobs.jobTitle(j)} — ${ok ? "끝났습니다" : "실패했습니다"}</b><div class="tiny muted">${j.message}</div></div>
    ${href ? html`<a class="btn sm" href="${href}" id="as-pop-go">${ok ? "보기" : "확인"}</a>` : ""}
    <button type="button" class="close-btn" id="as-pop-x" aria-label="알림 닫기">✕</button>`);
  box.classList.remove("hidden");
  $("#as-pop-x").onclick = hidePop;
  $("#as-pop-go")?.addEventListener("click", hidePop);
  clearTimeout(popTimer);
  popTimer = setTimeout(hidePop, ok ? 9000 : 15000);
}
function hidePop() {
  clearTimeout(popTimer);
  $("#as-pop")?.classList.add("hidden");
}

// ───────── ② 묻기 · 맡기기 ─────────
function thread(pid) {
  let t = threads.get(pid);
  if (!t) {
    t = { history: [], cards: [], loading: true };
    threads.set(pid, t);
    loadHistory(pid);
  }
  return t;
}

async function loadHistory(pid) {
  const t = threads.get(pid);
  if (!t) return;  // 도우미에서 아직 연 적 없는 프로젝트는 열 때 읽는다
  try {
    const list = await api.get(`/projects/${pid}/qa`);
    const cut = clearedOf(pid);
    const since = Date.now() - RECENT_DAYS * 86400e3;
    const recent = list.filter((a) => a.id > cut.id && new Date(a.created_at).getTime() >= since);
    t.history = recent.slice(0, SHOWN_QA).reverse();
    t.older = list.length > t.history.length;  // 도우미에 안 보이는 기록이 있다(질의응답 화면에서 본다)
  } catch { /* 기록을 못 읽어도 새로 물을 수 있다 */ }
  t.loading = false;
  if (!caps || !opts) await loadAI();
  draw(false);
}

function chatView(p, t) {
  const since = (j) => Date.now() - new Date(j.finished_at).getTime();
  // 기록에 이미 있는 답(같은 질문을 작업이 시작된 뒤에 남김)
  const answered = (j) => t.history.some((a) => a.question === j.meta?.question && new Date(a.created_at) >= new Date(j.created_at) - 5000);
  // 도는 질문 · 막 끝났지만 아직 기록을 다시 받지 않은 질문 · 한 시간 안에 실패한 질문
  const cut = clearedOf(p.id);
  const pending = jobs.list().filter((j) => j.project_id === p.id && j.kind === "qa" && (jobs.isActive(j)
    || (new Date(j.created_at).getTime() > cut.at && ((j.status === "done" && since(j) < 120e3 && !answered(j)) || (j.status === "failed" && since(j) < 3600e3)))));
  const rows = [
    ...t.history.map((a) => [a.created_at, qaEntry(p, a)]),
    ...pending.map((j) => [j.created_at, pendingEntry(j)]),
    ...t.cards.map((c) => [c.at, cardView(p, c)]),
  ].sort((a, b) => new Date(a[0]) - new Date(b[0]));
  // 날이 바뀌는 곳에 날짜 줄
  let lastDay = "";
  const dated = rows.map(([at, el]) => {
    const d = dayLabel(at);
    const line = d !== lastDay ? html`<div class="as-day" role="separator"><span>${d}</span></div>` : "";
    lastDay = d;
    return html`${line}${el}`;
  });
  const any = t.history.length || t.cards.length;
  return html`<div class="as-intro">
      <div class="small">${icon("chat")}<span><b>${p.name}</b> 자료로 답합니다. 답마다 근거가 붙고 [질의응답] 기록에 함께 남습니다.</span></div>
      <div class="as-chips">
        <button type="button" class="chip" data-act="draft">${icon("book")}인수인계서 초안 만들기</button>
        <button type="button" class="chip" data-act="manual">${icon("guide")}업무매뉴얼 만들기</button>
        ${t.history.length ? "" : EXAMPLES.map((e) => html`<button type="button" class="chip" data-ex="${e}">${e}</button>`)}
      </div></div>
    ${t.loading ? html`<div class="tiny muted as-loading">질문 기록을 불러오는 중…</div>` : ""}
    ${dated}
    ${any || t.older ? html`<div class="as-sec-row as-chat-foot">
      ${t.older ? html`<a class="tiny" href="/p/${p.id}/qa">지난 질문 모두 보기(질의응답) →</a>` : html`<span></span>`}
      ${any ? html`<button type="button" class="btn ghost sm" id="as-clear" title="도우미에서만 감춥니다. 질문 기록은 [질의응답]에 그대로 남습니다">대화 비우기</button>` : ""}</div>` : ""}`;
}

function qaEntry(p, a) {
  const b = answerBy(a);
  const how = searchSummary(a.trace);
  const cites = a.citations || [];
  return html`<div class="as-qa" data-qa="${a.id}">
    <div class="as-q">${a.question}</div>
    <div class="as-a">
      <div class="as-a-text">${answerHtml(a.answer, cites)}</div>
      ${a.unverified?.length ? html`<div class="as-warn tiny"><b>검증 필요</b> — 근거에서 확인되지 않는 값: ${a.unverified.join(", ")}</div>` : ""}
      ${cites.length ? html`<div class="as-cites">${cites.slice(0, 4).map((c, k) => html`<button type="button" class="src-chip" data-cite="${k}" title="${c.quote || ""}"><b>${c.eid}</b>&nbsp;${(c.rel_path || c.label || "").split("/").pop()}</button>`)}${cites.length > 4 ? html`<span class="tiny faint">+${cites.length - 4}</span>` : ""}</div>` : ""}
      <div class="as-a-foot tiny faint"><span title="${[b.title, how].filter(Boolean).join(" · ")}">${b.text}</span>${a.found === false ? html`<span class="flag warn">자료에서 못 찾음</span>` : ""}<span class="spacer"></span><span>${ago(a.created_at)}</span></div>
    </div></div>`;
}

function pendingEntry(j) {
  const failed = j.status === "failed";
  if (j.status === "done") {
    return html`<div class="as-qa"><div class="as-q">${j.meta?.question || "질문"}</div><div class="as-a pending"><div class="tiny muted">답을 불러오는 중…</div></div></div>`;
  }
  return html`<div class="as-qa" data-job="${j.id}">
    <div class="as-q">${j.meta?.question || "질문"}</div>
    <div class="as-a ${failed ? "fail" : "pending"}">
      ${failed ? "" : html`<div class="as-typing" aria-hidden="true"><i></i><i></i><i></i></div>`}
      <div class="tiny ${failed ? "" : "muted"}" data-msg>${j.message}</div>
      ${failed ? "" : progressBar(j.progress)}
      ${failed ? "" : html`<div class="tiny faint">다른 화면으로 옮겨도 계속 답합니다. 끝나면 여기와 [질의응답]에 남습니다.</div>`}
    </div></div>`;
}

// 맡기기 확인 카드: ask(고르기) → busy(보내는 중) → started(작업 진행 · 끝) | error
function aiPick(c, feature, task) {
  const f = caps?.features?.[feature];
  const o = taskModel(opts, task);
  const can = Boolean(f?.available && o);
  if (c.ai === undefined) c.ai = can ? "" : "none";
  return html`<label class="as-field"><span>쓸 AI</span><select class="select input" data-ai>
      <option value="" ${c.ai === "" ? "selected" : ""} ${can ? "" : "disabled"}>${can ? `AI 설정 따름: ${aiName(o)}` : "AI 를 쓸 수 없음(AI 설정에서 연결)"}</option>
      <option value="none" ${c.ai === "none" ? "selected" : ""}>AI 없이(자료에서 자동 정리)</option></select></label>`;
}

function cardView(p, c) {
  if (c.kind === "qa") {  // 질문을 보내지 못함(예: 고른 AI 를 쓸 수 없음)
    return html`<div class="as-qa"><div class="as-q">${c.said}</div><div class="as-a fail"><div class="tiny">${c.error}</div></div></div>`;
  }
  const head = c.kind === "draft" ? "인수인계서 초안 만들기" : "업무매뉴얼 만들기";
  const page = c.kind === "draft" ? `/p/${p.id}/handover` : `/p/${p.id}/manual`;
  const said = c.said ? html`<div class="as-q">${c.said}</div>` : "";
  if (c.state === "started" || c.state === "error") {
    const j = jobs.list().find((x) => x.id === c.job);
    const act = j && jobs.isActive(j);
    return html`${said}<div class="as-card" ${j ? html`data-job="${j.id}"` : ""}><div class="as-card-h">${icon(c.kind === "draft" ? "book" : "guide")}<b>${head}</b>
        <span class="spacer"></span>${c.state === "error" ? html`<span class="flag fail">시작 못 함</span>` : act ? html`<span class="tiny muted" data-pct>${Math.round((j.progress || 0) * 100)}%</span>`
          : j ? html`<span class="flag ${j.status === "done" ? "ok" : "fail"}">${j.status === "done" ? "끝남" : "실패"}</span>` : ""}</div>
      ${c.state === "error" ? html`<div class="small">${c.error}</div>` : html`
        ${act ? progressBar(j.progress) : ""}
        <div class="small" data-msg>${j ? j.message : "시작했습니다."}</div>
        ${act ? html`<div class="tiny faint">화면을 옮기거나 닫아도 계속 만듭니다. 진행은 [작업 현황]에서도 보입니다.</div>` : ""}`}
      <div class="as-card-foot"><a class="btn sm ${j && !act && j.status === "done" ? "primary" : ""}" href="${j ? jobs.jobHref(j) || page : page}">${j && !act && j.status === "done" ? "결과 보기" : "그 화면 열기"}</a></div></div>`;
  }
  if (c.kind === "manual" && c.handover === false) {
    return html`${said}<div class="as-card"><div class="as-card-h">${icon("guide")}<b>${head}</b></div>
      <div class="small">업무매뉴얼은 인수인계서로 만듭니다. 이 프로젝트에는 아직 인수인계서 초안이 없습니다.</div>
      <div class="as-card-foot"><button type="button" class="btn sm primary" data-switch="${c.id}">초안부터 만들기</button><button type="button" class="btn sm" data-drop="${c.id}">그만두기</button></div></div>`;
  }
  const desc = c.kind === "draft"
    ? (c.version ? `지금 v${c.version} 다음 버전으로 모든 섹션을 다시 만듭니다. 사람이 고치거나 확인한 항목은 그대로 남습니다.` : "올린 자료로 첫 초안을 만듭니다. 모든 문장에 출처가 붙습니다.")
      + " AI 로 다듬을 때는 규칙 초안이 먼저 저장돼 바로 검토할 수 있습니다."
    : "인수인계서로 후임자에게 맞춘 첫 주 할 일 · 달마다 할 일 · 꼭 챙길 점을 새 버전으로 만듭니다. 이전 버전은 남습니다.";
  return html`${said}<div class="as-card" data-card="${c.id}"><div class="as-card-h">${icon(c.kind === "draft" ? "book" : "guide")}<b>${head}</b></div>
    <div class="small muted">${desc}</div>
    ${c.kind === "manual" ? html`<label class="as-field"><span>후임자 상황</span><select class="select input" data-level>
      ${LEVELS.map(([k, l]) => html`<option value="${k}" ${c.level === k ? "selected" : ""}>${l}</option>`)}</select></label>` : ""}
    ${c.kind === "draft" ? aiPick(c, "draft", "draft") : aiPick(c, "manual", "manual")}
    <div class="as-card-foot"><button type="button" class="btn sm primary" data-start="${c.id}" ${c.state === "busy" ? "disabled" : ""}>${c.state === "busy" ? "보내는 중…" : "만들기"}</button>
      <a class="btn sm" href="${page}">${c.kind === "draft" ? "섹션 골라 만들기" : "그 화면에서"}</a>
      <button type="button" class="btn sm ghost" data-drop="${c.id}">그만두기</button></div></div>`;
}

async function addCard(p, kind, said = "") {
  const t = thread(p.id);
  await loadAI(true);
  const c = { id: ++cardSeq, kind, said, at: new Date().toISOString(), state: "ask", level: "new" };
  try {  // 지금 버전 번호 · 초안이 있는지(다른 화면에서 막 만든 초안도 보이게 늘 새로 읽는다)
    const fresh = await api.get(`/projects/${p.id}`);
    c.version = fresh.handover?.version_no || 0;
    if (kind === "manual") c.handover = Boolean(fresh.handover);
  } catch { /* 버전 번호 없이 묻는다 */ }
  t.cards.push(c);
  draw(true);
}

async function start(p, c) {
  c.state = "busy";
  draw(true);
  try {
    const r = c.kind === "draft"
      ? await api.post(`/projects/${p.id}/handover/generate`, { profile: c.ai || null, sections: [], author: reviewer(), keep_edits: true })
      : await api.post(`/projects/${p.id}/manual`, { level: c.level, note: "", profile: c.ai || null });
    c.job = r.job.id;
    c.state = "started";
  } catch (err) {
    c.state = "error";
    c.error = err.message;
  }
  draw(true);
}

// 대화 비우기: 지금까지의 질문·맡기기 카드를 이 브라우저의 도우미에서 감춘다(질문 기록은 지우지 않는다)
function clearChat(p, t) {
  const top = Math.max(0, ...t.history.map((a) => a.id));
  writePref(CLEAR_KEY(p.id), JSON.stringify({ id: Math.max(top, clearedOf(p.id).id), at: Date.now() }));
  t.history = [];
  t.cards = t.cards.filter((c) => c.state === "busy");
  t.older = true;
  draw(true);
}

function bindChat(body, p, t) {
  const clear = $("#as-clear", body);
  if (clear) clear.onclick = () => clearChat(p, t);
  $$("[data-act]", body).forEach((b) => (b.onclick = () => addCard(p, b.dataset.act)));
  $$("[data-ex]", body).forEach((b) => (b.onclick = () => ask(p, b.dataset.ex)));
  const card = (el, attr) => t.cards.find((c) => c.id === Number(el.dataset[attr] || el.closest("[data-card]")?.dataset.card));
  $$("[data-start]", body).forEach((b) => (b.onclick = () => { const c = card(b, "start"); if (c) start(p, c); }));
  $$("[data-drop]", body).forEach((b) => (b.onclick = () => { t.cards = t.cards.filter((c) => c.id !== Number(b.dataset.drop)); draw(true); }));
  $$("[data-switch]", body).forEach((b) => (b.onclick = () => { t.cards = t.cards.filter((c) => c.id !== Number(b.dataset.switch)); addCard(p, "draft"); }));
  $$("[data-level]", body).forEach((s) => (s.onchange = () => { const c = card(s); if (c) c.level = s.value; }));
  $$("[data-ai]", body).forEach((s) => (s.onchange = () => { const c = card(s); if (c) c.ai = s.value; }));
  $$("[data-qa]", body).forEach((el) => {
    const a = t.history.find((x) => String(x.id) === el.dataset.qa);
    if (!a) return;
    const byEid = Object.fromEntries((a.citations || []).map((c) => [c.eid, c]));
    $$("[data-eid]", el).forEach((b) => (b.onclick = () => showSource(p.id, byEid[b.dataset.eid], a.answer)));
    $$("[data-cite]", el).forEach((b) => (b.onclick = () => showSource(p.id, a.citations[Number(b.dataset.cite)], a.answer)));
  });
}

// 질문에 답할 AI: 기능별 AI(질의응답) → 지금 쓰는 AI. 설정 화면 · 질의응답 화면의 '쓸 AI' 와 같은 값이다
function hint() {
  if (!caps || !opts) return mount($("#as-hint"), "답: 쓸 AI 를 확인하는 중…");  // 아직 못 읽었을 때 'AI 없이'로 잘못 보이지 않게
  const f = caps?.features?.qa;
  const key = opts?.tasks?.qa || opts?.active;
  const o = taskModel(opts, "qa");
  const own = o && opts?.active !== o.key;  // 질의응답만 다른 AI 를 쓰도록 정함
  mount($("#as-hint"), f?.available && o ? html`답: ${placeChip(o)}${aiName(o)}${own ? html` <a href="/settings" title="AI 설정 → 기능별 AI 에서 질의응답에 따로 고른 AI">(기능별 AI)</a>` : ""}`
    : html`답: AI 없이 근거 문장 발췌${f && !f.available && key && key !== "none" ? html` — 고른 AI 를 지금 쓸 수 없습니다. <a href="/settings">AI 설정</a>` : ""}`);
}

async function submit() {
  const p = getProject();
  const box = $("#as-q");
  const text = box.value.trim();
  if (!p || text.length < 2) return;
  box.value = "";
  box.style.height = "auto";
  const intent = INTENTS.find(([, re]) => re.test(text))?.[0];
  if (intent === "jobs") return setTab("jobs");
  if (intent) return addCard(p, intent, text);
  ask(p, text);
}

async function ask(p, question) {
  await loadAI();
  // 고른 AI 를 쓸 수 없으면 근거 문장 발췌로 답하고 그렇게 적는다(아래 안내 줄) — 조용히 바꾸지 않는다
  const profile = caps?.features?.qa?.available ? null : "none";
  const t = thread(p.id);
  try {
    await api.post(`/projects/${p.id}/qa`, { question, profile, background: true });
  } catch (err) {
    t.cards.push({ id: ++cardSeq, kind: "qa", at: new Date().toISOString(), state: "error", error: err.message, said: question });
  }
  draw(true);
}
