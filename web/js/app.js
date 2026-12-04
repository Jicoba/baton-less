// 앱 시작점: 주소(/...)에 맞는 화면을 그리고, 위쪽 메뉴(전역 · 프로젝트)와 상태 표시를 관리한다.
import { api } from "./api.js";
import { capabilities } from "./ai.js";
import { initAssistant } from "./assistant.js";
import { initDesktop } from "./desktop.js";
import { initExplain, screenShown, setScreen } from "./explain.js";
import { startWatching } from "./jobs.js";
import { NAV_EVENT, arriving, go, leaving, restoreScroll, setUrl } from "./nav.js";
import { renderRail } from "./rail.js";
import { initTour } from "./tour.js";
import { $, closeDrawer, countUp, html, icon, mount, toast } from "./ui.js";
import * as adminPage from "./pages/admin.js";
import * as brainPage from "./pages/brain.js";
import * as calendarPage from "./pages/calendar.js";
import * as comparePage from "./pages/compare.js";
import * as documentsPage from "./pages/documents.js";
import * as guidePage from "./pages/guide.js";
import * as handoverPage from "./pages/handover.js";
import * as labPage from "./pages/lab.js";
import * as manualPage from "./pages/manual.js";
import * as piiPage from "./pages/pii.js";
import * as projectsPage from "./pages/projects.js";
import * as qaPage from "./pages/qa.js";
import * as questionsPage from "./pages/questions.js";
import * as searchPage from "./pages/search.js";
import * as successorPage from "./pages/successor.js";
import * as settingsPage from "./pages/settings.js";
import * as skillsPage from "./pages/skills.js";
import * as versionsPage from "./pages/versions.js";
import * as viewerPage from "./pages/viewer.js";

// 주소 규칙: [정규식, 화면 모듈, 메뉴 키]
const ROUTES = [
  [/^\/$/, projectsPage, "projects"],
  [/^\/p\/(\d+)$/, documentsPage, "documents"],
  [/^\/p\/(\d+)\/doc\/(\d+)$/, viewerPage, "documents"],
  [/^\/p\/(\d+)\/search$/, searchPage, "search"],
  [/^\/p\/(\d+)\/pii$/, piiPage, "pii"],
  [/^\/p\/(\d+)\/compare\/(\d+)\/(\d+)$/, comparePage, "documents"],
  [/^\/p\/(\d+)\/handover$/, handoverPage, "handover"],
  [/^\/p\/(\d+)\/questions$/, questionsPage, "questions"],
  [/^\/p\/(\d+)\/home$/, successorPage, "home"],
  [/^\/p\/(\d+)\/calendar$/, calendarPage, "calendar"],
  [/^\/p\/(\d+)\/qa$/, qaPage, "qa"],
  [/^\/p\/(\d+)\/manual$/, manualPage, "manual"],
  [/^\/p\/(\d+)\/versions$/, versionsPage, "versions"],
  [/^\/p\/(\d+)\/lab$/, labPage, "lab"],
  [/^\/p\/(\d+)\/brain$/, brainPage, "brain"],
  [/^\/p\/(\d+)\/skills$/, skillsPage, "skills"],
  [/^\/brain$/, brainPage, "brain"],
  [/^\/settings$/, settingsPage, "settings"],
  [/^\/guide$/, guidePage, "guide"],
  [/^\/admin$/, adminPage, "admin"],
];

let cleanup = null;
let currentProject = null;

function parseRoute() {
  return { path: location.pathname.replace(/\/+$/, "") || "/", query: new URLSearchParams(location.search) };
}

// 이 앱의 화면 주소인가 — 아니면(/api 내려받기) 브라우저가 그대로 연다
const isScreen = (path) => ROUTES.some(([re]) => re.test(path.replace(/\/+$/, "") || "/"));

// 앱 안의 링크는 쪽 전체를 다시 받지 않고 화면만 바꾼다. 새 탭으로 열기(Ctrl·가운데 단추)와 내려받기는 브라우저에 맡긴다.
function followLink(e) {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const a = e.target.closest?.("a[href]");
  if (!a || a.target || a.hasAttribute("download")) return;
  const url = new URL(a.href, location.href);
  if (url.origin !== location.origin || !isScreen(url.pathname)) return;
  e.preventDefault();
  go(url.pathname + url.search);
}

async function loadProject(pid) {
  if (!pid) return null;
  try {
    return await api.get(`/projects/${pid}`);
  } catch {
    return null;
  }
}

export async function refreshNav() {
  if (currentProject) currentProject = await loadProject(currentProject.id);
  renderNav(parseRoute().path);
}

// 왼쪽 사이드바: 묶음별 화면 목록. 항목: [주소, 이름, 메뉴 키, 숫자(선택)]
const GROUPS = [
  ["준비", [["", "자료", "documents", (p) => p.stats.documents], ["/search", "검색", "search"], ["/pii", "개인정보", "pii", (p) => p.stats.pii]]],
  ["전임자", [["/handover", "인수인계서", "handover"], ["/questions", "질문함", "questions", (p) => p.questions_open || ""]]],
  ["후임자", [["/home", "후임자 홈", "home"], ["/calendar", "업무 달력", "calendar"], ["/qa", "질의응답", "qa"], ["/manual", "업무매뉴얼", "manual"]]],
  ["도구", [["/brain", "Brain", "brain"], ["/versions", "버전 비교", "versions"], ["/lab", "기능 시험실", "lab"], ["/skills", "작성 규칙", "skills"]]],
];
const ICON = { projects: "folder", brain: "graph", documents: "doc", search: "search", pii: "shield", handover: "book", questions: "inbox", home: "home",
  calendar: "calendar", qa: "chat", manual: "guide", versions: "versions", lab: "lab", skills: "pen", settings: "gear", admin: "cpu", guide: "guide" };
// 자체 오른쪽 영역이나 넓은 작업 면이 필요한 화면에는 정보 패널을 두지 않는다
const NO_RAIL = new Set(["search", "handover", "calendar", "lab", "brain", "versions"]);

function readPref(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}
function writePref(key, value) {
  try { localStorage.setItem(key, value); } catch { /* 저장을 못 해도 지금 화면은 바뀐다 */ }
}

function sideLink(href, label, k, on, extra = "") {
  return html`<a class="side-link ${on ? "active" : ""}" href="${href}" data-k="${k}" aria-current="${on ? "page" : null}" title="${label}">${icon(ICON[k])}<span class="t">${label}</span>${extra}</a>`;
}

// 화면 안내의 키: 문서 보기·문서 비교는 메뉴로는 '자료'지만 안내는 따로
const explainKey = (path, key) => (/\/doc\//.test(path) ? "viewer" : /\/compare\//.test(path) ? "compare" : key);

function renderNav(path) {
  const route = ROUTES.find(([re]) => re.test(path));
  const key = route ? route[2] : "";
  const p = currentProject;
  mount($("#side-nav"), html`
    <div class="side-group">
      ${sideLink("/", "프로젝트", "projects", key === "projects")}
      ${sideLink("/brain", "Brain", "brain", key === "brain" && !p)}
    </div>
    ${p ? html`<a class="side-project" href="/p/${p.id}" title="${p.name}"><span class="k">지금 프로젝트</span><span class="t">${p.name}</span></a>
      ${GROUPS.map(([label, items]) => html`<div class="side-group" role="group" aria-label="${label}"><div class="side-label">${label}</div>
        ${items.map(([href, name, k, count]) => {
          const n = count ? count(p) : "";
          const ping = k === "questions" && n;
          const done = k === "home" && p.handover?.status === "acknowledged";
          const extra = ping ? html`<span class="ping" title="답 기다리는 질문 ${n}개"></span><span class="n">${n}</span>` : n ? html`<span class="n">${n}</span>` : done ? html`<span class="n">✓</span>` : "";
          return sideLink(`/p/${p.id}${href}`, name, k, key === k, extra);
        })}</div>`)}` : ""}`);
  mount($("#side-util"), html`
    ${sideLink("/settings", "설정", "settings", key === "settings")}
    ${sideLink("/guide", "사용 안내", "guide", key === "guide")}`);

  const here = p && GROUPS.flatMap(([, items]) => items).find(([, , k]) => k === key);
  // 브라우저 탭·방문 기록에서 화면을 구분할 수 있게: '화면 · 프로젝트 · Baton-less'
  const page = here ? here[1] : { projects: "프로젝트", brain: "Brain", settings: "설정", admin: "관리자", guide: "사용 안내" }[key];
  document.title = [page, p?.name, "Baton-less"].filter(Boolean).join(" · ");
  mount($("#crumb"), p
    ? html`<a href="/p/${p.id}" title="${p.name}">${p.name}</a>${page ? html`<span class="sep">›</span><b>${page}</b>` : ""}`
    : html`<b>${page || ""}</b>`);
  $("#top-search").classList.toggle("hidden", !p);

  applySide(key);
  setScreen(explainKey(path, key));
  document.body.dataset.screen = key;  // 화면마다 도우미 단추 자리를 비켜 준다(style.css)
  const wantsRail = Boolean(p) && !NO_RAIL.has(key) && !/\/(doc|compare)\//.test(path);
  const railOn = wantsRail && readPref("baton.rail") !== "off";
  $("#rail-btn").classList.toggle("hidden", !wantsRail);
  $("#rail").classList.toggle("hidden", !railOn);
  $("#work-body").classList.toggle("has-rail", railOn);
  if (railOn) renderRail($("#rail"), p);
}

// Brain 은 자체 왼쪽 패널이 있으므로 사이드바를 아이콘 폭으로 줄인다(사용자가 정한 폭은 기억)
function applySide(key) {
  const saved = readPref("baton.side");
  const mini = saved === "mini" || (key === "brain" && saved !== "full");
  $("#app").classList.toggle("side-mini", mini);
}

function applyTheme() {
  const dark = document.documentElement.dataset.theme === "dark";
  mount($("#theme-btn"), icon(dark ? "sun" : "moon"));
  $("#theme-btn").title = dark ? "밝은 화면으로" : "어두운 화면으로";
}

// 좁은 화면의 사이드바 서랍은 바깥을 누르거나 Esc 로 닫는다
function closeMenus(e) {
  const side = $("#side");
  if (!side.classList.contains("open")) return;
  if (e?.type === "keydown" && e.key !== "Escape") return;
  if (e?.type === "click" && ($("#menu-btn").contains(e.target) || (side.contains(e.target) && !e.target.closest("a")))) return;
  side.classList.remove("open");
  $("#side-back").classList.remove("open");
  $("#menu-btn").setAttribute("aria-expanded", "false");
}

let statusTimer = null;
async function renderStatus() {
  clearTimeout(statusTimer);
  try {
    const [s, caps] = await Promise.all([api.get("/status"), capabilities(true)]);
    const st = s.embedding.status;
    const cls = { ready: "ok", downloading: "info", missing: "warn", error: "fail", off: "" }[st.state] || "";
    const text = st.state === "downloading" ? `받는 중 ${Math.round((st.progress || 0) * 100)}%`
      : { ready: "준비됨", missing: "모델 없음", error: "오류", off: "꺼짐" }[st.state] || st.state;
    const ai = s.llm || {};
    const aiOn = ai.active && ai.active !== "none";
    const aiCls = caps.all ? "ok" : caps.any ? "warn" : aiOn ? "fail" : "";
    const aiText = caps.all ? `AI · ${ai.name || ai.label}` : caps.any ? `AI 일부 제한 · ${aiOn ? ai.name || ai.label : "기능별 AI"}` : aiOn ? "AI 연결 안 됨" : "AI 없이 쓰는 중";
    // 기능별 AI 로 다른 모델을 쓰는 기능이 있으면 함께 보인다(도우미 · 질의응답의 '답: …' 과 맞춰 볼 수 있게)
    const others = ai.tasks || [];
    const otherText = others.map((t) => `${t.label}: ${t.name}`).join("\n");
    // 검색 모델(임베딩)은 준비되면 숨기고, 받는 중·없음·오류처럼 사람이 알아야 할 때만 보인다
    mount($("#topbar-status"), html`
      ${s.offline ? html`<a class="pill-dark" href="/settings?tab=app" title="인터넷 없이 실행 중입니다 — 모델 내려받기를 쓰지 않습니다. 이 PC 의 모델·같은 망의 LLM 서버는 씁니다."><span class="dot warn"></span>오프라인</a>` : ""}
      ${s.prepare && s.prepare.running ? html`<a class="pill-dark" href="/settings?tab=app" title="이 폴더만으로 인터넷 없이 켜지도록 모델을 뒤에서 받고 있습니다. 화면은 그대로 쓰면 됩니다."><span class="dot info"></span>모델 받는 중${s.prepare.label ? ` · ${s.prepare.label} ${Math.round((s.prepare.progress || 0) * 100)}%` : ""}</a>` : ""}
      ${st.state === "ready" ? "" : html`<span class="pill-dark" title="임베딩 ${s.embedding.active} — ${st.message}"><span class="dot ${cls}"></span>검색 모델 · ${text}</span>`}
      <a class="pill-dark" href="/settings" title="AI 기능: ${caps.all ? "모두 사용 가능" : `제한 — ${caps.blocked.join(", ")}`}${others.length ? `\n기능별로 다른 AI:\n${otherText}` : ""}"><span class="dot ${aiCls}"></span><span class="pill-t">${aiText}</span></a>
      ${others.length ? html`<a class="pill-dark sub" href="/settings" title="기능별로 다른 AI:\n${otherText}">${icon("spark")}<span class="pill-t">${others.length === 1 ? `${others[0].label} · ${others[0].name}` : `기능별 다른 AI ${others.length}개`}</span></a>` : ""}`);
    renderAiStrip(caps, aiOn);
    if (st.state === "downloading" || s.job || (s.prepare && s.prepare.running)) statusTimer = setTimeout(renderStatus, 2500);
  } catch {
    mount($("#topbar-status"), "");
  }
}
export { renderStatus };

// AI 가 없거나 일부만 쓸 수 있으면 화면 위에 '제한' 띠를 보인다(설정 화면에서는 본문이 자세히 보여 주므로 생략).
// 닫으면 이 탭에서는 다시 띄우지 않는다 — 전역 메뉴의 AI 표시와 기능별 🔒 는 그대로 남는다.
const STRIP_KEY = "baton.aiStripClosed";
function stripClosed() {
  try { return sessionStorage.getItem(STRIP_KEY) === "1"; } catch { return false; }
}
function renderAiStrip(caps, aiOn) {
  const box = $("#ai-strip");
  if (caps.all || stripClosed() || parseRoute().path === "/settings") return mount(box, "");
  const names = caps.blocked.map((x) => x.replace(/\(AI.*?\)| AI.*$/g, "")).join("·");
  mount(box, html`<div class="ai-strip"><div class="ai-strip-in">
    <span class="ai-strip-text" title="제한된 AI 기능: ${names}">${icon("lock")} <b>${aiOn ? "선택한 AI 를 지금 쓸 수 없습니다" : "AI 연결 안 됨"}</b>
      <span class="muted"> — AI 기능 ${caps.blocked.length}개는 잠기고, 초안·검색·달력·개인정보는 그대로 씁니다</span></span>
    <a href="/settings">AI 연결하기 →</a>
    <button class="ai-strip-close" id="ai-strip-close" aria-label="안내 닫기" title="닫기(이 탭에서)">✕</button></div></div>`);
  $("#ai-strip-close").onclick = () => {
    try { sessionStorage.setItem(STRIP_KEY, "1"); } catch { /* 저장 못 해도 지금은 닫는다 */ }
    mount(box, "");
  };
}

// 새 화면이 들어올 때: 블록이 차례로 떠오르고(style.css 의 .main.enter) 숫자 칸은 0 에서 올라간다.
// 화면이 데이터를 받아 조금 뒤에 채우는 칸도 같은 움직임을 받도록 잠깐 지켜본다
let enterTimer = 0;
let counter = null;
function animateIn(main) {
  main.classList.remove("enter");
  void main.offsetWidth;  // 같은 화면을 다시 열어도 처음부터
  main.classList.add("enter");
  countUp(main);
  counter?.disconnect();
  counter = new MutationObserver((recs) => recs.forEach((r) => r.addedNodes.forEach((n) => { if (n.nodeType === 1) countUp(n); })));
  counter.observe(main, { childList: true, subtree: true });
  clearTimeout(enterTimer);
  enterTimer = setTimeout(() => { main.classList.remove("enter"); counter?.disconnect(); counter = null; }, 1400);
}

// 메뉴를 빠르게 옮겨 다니면 앞 화면의 render 가 늦게 끝나 새 화면을 덮을 수 있다 — 차례 번호로 늦게 끝난 화면을 버린다
let navSeq = 0;
let shownSeq = 0;
let clobbered = 0;

async function route() {
  const seq = ++navSeq;
  leaving();  // 떠나는 화면의 스크롤·보기 상태를 그 방문 기록에 적어 둔다
  const entry = arriving();  // 뒤로·앞으로 왔으면 적어 둔 상태(없으면 처음 상태로)
  const { path, query } = parseRoute();
  const found = ROUTES.map(([re, mod, key]) => [path.match(re), mod, key]).find(([m]) => m);
  if (cleanup) { try { cleanup(); } catch { /* 무시 */ } cleanup = null; }
  closeMenus();
  closeDrawer();
  const main = $("#main");
  if (!found) {
    mount(main, html`<div class="empty">없는 화면입니다. <a href="/">처음으로</a></div>`);
    return;
  }
  const [m, mod, key] = found;
  const params = m.slice(1).map(Number);
  const pid = path.startsWith("/p/") ? params[0] : null;
  document.body.classList.add("routing");  // 위쪽 바 아래의 가는 진행 줄(늦을 때만 보인다 — style.css)
  if (pid && currentProject?.id !== pid) currentProject = await loadProject(pid);
  if (seq !== navSeq) return;
  if (!pid) currentProject = null;
  if (pid && !currentProject) {
    document.body.classList.remove("routing");
    mount(main, html`<div class="empty">프로젝트를 찾을 수 없습니다. <a href="/">프로젝트 목록</a></div>`);
    renderNav(path);
    return;
  }
  renderNav(path);
  if (!entry.saved) window.scrollTo(0, 0);  // 되살릴 자리가 있으면 그리고 나서 옮긴다(앞 화면이 위로 튀지 않게)
  // 새 화면이 늦게 그려지면(서버 응답 대기) 앞 화면을 흐리게 하고 '불러오는 중' 을 띄운다 — 새 화면이 main 을 채우는 순간 걷힌다
  const slow = setTimeout(() => main.classList.add("pending"), 200);
  let entered = false;
  const settle = () => {
    clearTimeout(slow);
    watch.disconnect();
    main.classList.remove("pending");
    if (seq !== navSeq) return;  // 더 새 화면이 진행 줄·들어오는 움직임을 맡는다
    document.body.classList.remove("routing");
    if (!entered) { entered = true; animateIn(main); }
  };
  const watch = new MutationObserver(settle);
  watch.observe(main, { childList: true });
  try {
    const done = (await mod.render(main, { params, query, project: currentProject, refreshNav,
      saved: entry.saved?.view || null, keepView: entry.keep })) || null;
    settle();
    if (seq !== navSeq || clobbered === seq) {
      try { done?.(); } catch { /* 무시 */ }
      // 늦게 끝난 앞 화면이 새 화면을 덮었다 → 새 화면이 이미 끝났으면 다시 그리고, 아직이면 끝날 때 다시 그린다
      if (seq === navSeq || shownSeq === navSeq) route();
      else clobbered = navSeq;
      return;
    }
    shownSeq = seq;
    cleanup = done;
    entry.drawn();
    if (entry.saved) restoreScroll(entry.saved.y, () => seq === navSeq);
    screenShown(explainKey(path, key));  // 처음 여는 화면이면 화면 안내를 한 번 연다
  } catch (e) {
    settle();
    if (seq !== navSeq) return;
    console.error(e);
    mount(main, html`<div class="notice fail">화면을 그리지 못했습니다: ${e.message}</div>`);
  }
}

async function gate() {
  const s = await api.get("/session");
  const banner = $("#notice-banner");
  if (banner) { banner.textContent = s.notice || ""; banner.classList.toggle("hidden", !s.notice); }
  if (!s.required || s.ok) return true;
  mount($("#main"), html`
    <div class="gate card">
      <h2>접근 코드</h2>
      <p class="muted small" style="margin:6px 0 14px">운영자가 안내한 접근 코드를 입력하세요.</p>
      <form id="gate-form" class="stack">
        <input class="input" id="gate-code" type="password" autocomplete="current-password" required>
        <button class="btn primary">들어가기</button>
      </form>
    </div>`);
  $("#gate-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api.post("/session", { code: $("#gate-code").value });
      location.reload();
    } catch (err) {
      toast(err.message, true);
    }
  };
  return false;
}

async function start() {
  initDesktop();  // 앱 창(Baton-less.exe)이면 제목 줄 밝기·닫기 확인·내려받기 알림을 잇는다
  initExplain();  // 화면 안내 단추 · 메뉴 설명 카드 · 단추 말풍선
  initTour();  // 따라 하기 안내(사용 안내 · 화면 안내에서 시작)
  $("#menu-btn").onclick = () => {
    const open = $("#side").classList.toggle("open");
    $("#side-back").classList.toggle("open", open);
    $("#menu-btn").setAttribute("aria-expanded", String(open));
  };
  $("#side-fold").onclick = () => {
    const mini = !$("#app").classList.contains("side-mini");
    writePref("baton.side", mini ? "mini" : "full");
    $("#app").classList.toggle("side-mini", mini);
  };
  $("#rail-btn").onclick = () => {
    writePref("baton.rail", readPref("baton.rail") === "off" ? "on" : "off");
    renderNav(parseRoute().path);
  };
  $("#theme-btn").onclick = () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    if (dark) document.documentElement.dataset.theme = "dark";
    else delete document.documentElement.dataset.theme;
    writePref("baton.theme", dark ? "dark" : "light");
    applyTheme();
  };
  applyTheme();
  $("#top-search").onsubmit = (e) => {
    e.preventDefault();
    const q = $("#top-q").value.trim();
    if (q && currentProject) go(`/p/${currentProject.id}/search?q=${encodeURIComponent(q)}`);
  };
  document.addEventListener("click", closeMenus);
  document.addEventListener("keydown", closeMenus);
  window.addEventListener("baton:auth-required", () => gate());
  window.addEventListener("baton:status", () => renderStatus());
  if (/^#\//.test(location.hash)) setUrl(location.hash.slice(1));  // 예전 주소(/#/admin)로 저장해 둔 링크도 그대로 열린다
  const moved = () => setTimeout(renderStatus, 0);
  window.addEventListener(NAV_EVENT, moved);
  window.addEventListener("popstate", moved);
  if (!(await gate())) return;
  startWatching();  // 작업 현황: 접근 확인 뒤에(그 전에는 401 이 접근 코드 화면을 다시 띄운다)
  initAssistant({ project: () => currentProject });
  window.addEventListener(NAV_EVENT, route);
  window.addEventListener("popstate", route);
  document.addEventListener("click", followLink);
  renderStatus();
  route();
}

start();
