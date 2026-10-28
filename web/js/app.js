// 앱 시작점: 주소(#/...)에 맞는 화면을 그리고, 왼쪽 메뉴·상단 상태를 관리한다.
import { api } from "./api.js";
import { $, html, mount, toast } from "./ui.js";
import * as adminPage from "./pages/admin.js";
import * as calendarPage from "./pages/calendar.js";
import * as comparePage from "./pages/compare.js";
import * as documentsPage from "./pages/documents.js";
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
  [/^\/p\/(\d+)\/lab$/, labPage, "lab"],
  [/^\/settings$/, settingsPage, "settings"],
  [/^\/admin$/, adminPage, "admin"],
];

let cleanup = null;
let currentProject = null;

function parseHash() {
  const hash = location.hash.replace(/^#/, "") || "/";
  const [path, qs] = hash.split("?");
  return { path: path.replace(/\/+$/, "") || "/", query: new URLSearchParams(qs || "") };
}

export function go(path) {
  location.hash = `#${path}`;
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
  renderNav(parseHash().path);
}

function renderNav(path) {
  const route = ROUTES.find(([re]) => re.test(path));
  const key = route ? route[2] : "";
  const p = currentProject;
  const link = (href, label, k, extra = "") => html`<a class="nav-link ${key === k ? "active" : ""}" href="#${href}">${label}${extra}</a>`;
  const step = (n) => html`<span class="nav-step">${n}</span>`;
  mount($("#sidebar"), html`
    <div class="nav-group">
      ${link("/", "프로젝트 목록", "projects")}
    </div>
    ${p ? html`
      <div class="nav-group">
        <div class="nav-title">현재 프로젝트</div>
        <div class="nav-project">${p.name}</div>
        <a class="nav-link ${key === "documents" ? "active" : ""}" href="#/p/${p.id}">${step(1)}자료 투입·문서<span class="num">${p.stats.documents}</span></a>
        <a class="nav-link ${key === "search" ? "active" : ""}" href="#/p/${p.id}/search">${step(2)}검색<span class="num">${p.stats.vectors ? "벡터 " + p.stats.vectors : ""}</span></a>
        <a class="nav-link ${key === "pii" ? "active" : ""}" href="#/p/${p.id}/pii">${step(3)}개인정보<span class="num">${p.stats.pii}</span></a>
        <div class="nav-title" style="margin-top:10px">전임자 · 인수인계서</div>
        <a class="nav-link ${key === "handover" ? "active" : ""}" href="#/p/${p.id}/handover">${step(4)}인수인계서 초안·검토</a>
        <a class="nav-link ${key === "questions" ? "active" : ""}" href="#/p/${p.id}/questions">${step(5)}전임자 질문함<span class="num">${p.questions_open ? `답 기다림 ${p.questions_open}` : ""}</span></a>
        <div class="nav-title" style="margin-top:10px">후임자</div>
        <a class="nav-link ${key === "home" ? "active" : ""}" href="#/p/${p.id}/home">${step(6)}후임자 홈${p.handover?.status === "acknowledged" ? html`<span class="num">인수 확인</span>` : ""}</a>
        <a class="nav-link ${key === "calendar" ? "active" : ""}" href="#/p/${p.id}/calendar">${step(7)}업무 달력</a>
        <a class="nav-link ${key === "qa" ? "active" : ""}" href="#/p/${p.id}/qa">${step(8)}질의응답</a>
        <a class="nav-link ${key === "manual" ? "active" : ""}" href="#/p/${p.id}/manual">${step(9)}업무매뉴얼</a>
        <div class="nav-title" style="margin-top:10px">시험</div>
        <a class="nav-link ${key === "lab" ? "active" : ""}" href="#/p/${p.id}/lab">기능 시험실<span class="num">모델 비교</span></a>
      </div>` : ""}
    <div class="nav-group">
      <div class="nav-title">운영</div>
      ${link("/settings", "AI 설정", "settings")}
      ${link("/admin", "관리자", "admin")}
    </div>`);
}

let statusTimer = null;
async function renderStatus() {
  clearTimeout(statusTimer);
  try {
    const s = await api.get("/admin/system");
    const st = s.embedding.status;
    const cls = { ready: "ok", downloading: "info", missing: "warn", error: "fail", off: "muted" }[st.state] || "muted";
    const text = st.state === "downloading" ? `모델 내려받는 중 ${Math.round((st.progress || 0) * 100)}%`
      : { ready: "준비됨", missing: "모델 없음", error: "오류", off: "꺼짐" }[st.state] || st.state;
    const ai = s.llm || {};
    mount($("#topbar-status"), html`
      <a class="badge ${ai.active && ai.active !== "none" ? "ai" : "muted"}" href="#/settings" title="인수인계서 초안·질의응답에 쓸 AI — 눌러서 바꾸기">${ai.active && ai.active !== "none" ? `AI · ${ai.label}` : "AI 없이(규칙 기반)"}</a>
      <a class="badge ${cls}" href="#/admin?tab=models" title="${st.message} — 눌러서 모델 고르기">임베딩 ${s.embedding.active} · ${text}</a>
      <span class="badge muted" title="DB">${s.database.mode === "embedded" ? "내장 DB" : "외부 DB"}</span>`);
    if (st.state === "downloading" || s.job) statusTimer = setTimeout(renderStatus, 2500);
  } catch {
    mount($("#topbar-status"), "");
  }
}
export { renderStatus };

async function route() {
  const { path, query } = parseHash();
  const found = ROUTES.map(([re, mod, key]) => [path.match(re), mod, key]).find(([m]) => m);
  if (cleanup) { try { cleanup(); } catch { /* 무시 */ } cleanup = null; }
  $("#sidebar").classList.remove("open");
  const main = $("#main");
  if (!found) {
    mount(main, html`<div class="empty">없는 화면입니다. <a href="#/">처음으로</a></div>`);
    return;
  }
  const [m, mod] = found;
  const params = m.slice(1).map(Number);
  const pid = path.startsWith("/p/") ? params[0] : null;
  if (pid && currentProject?.id !== pid) currentProject = await loadProject(pid);
  if (pid && !currentProject) {
    mount(main, html`<div class="empty">프로젝트를 찾을 수 없습니다. <a href="#/">프로젝트 목록</a></div>`);
    renderNav(path);
    return;
  }
  renderNav(path);
  main.scrollTop = 0;
  window.scrollTo(0, 0);
  try {
    cleanup = (await mod.render(main, { params, query, project: currentProject, refreshNav })) || null;
  } catch (e) {
    console.error(e);
    mount(main, html`<div class="notice fail">화면을 그리지 못했습니다: ${e.message}</div>`);
  }
}

async function gate() {
  const s = await api.get("/session");
  const banner = $("#notice-banner");
  if (banner) { banner.textContent = s.notice || ""; banner.classList.toggle("hidden", !s.notice); }
  if (!s.required || s.ok) return true;
  mount($("#sidebar"), "");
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
  $("#menu-btn").onclick = () => $("#sidebar").classList.toggle("open");
  window.addEventListener("baton:auth-required", () => gate());
  window.addEventListener("baton:status", () => renderStatus());
  window.addEventListener("hashchange", () => setTimeout(renderStatus, 0), { once: false });
  if (!(await gate())) return;
  window.addEventListener("hashchange", route);
  renderStatus();
  route();
}

start();
