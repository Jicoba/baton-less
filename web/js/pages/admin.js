// 관리자: 구현 단계(docs/roadmap.yaml) · 사례 적용 · 기술 스택 · 참고 자료(DB) · 임베딩 모델 · LLM 모델 · 시스템
import { api, waitJob } from "../api.js";
import { $, $$, fmtNum, html, mount, progressBar, toast, pageChip } from "../ui.js";
import { renderCatalog } from "./admin_catalog.js";
import { renderLLM } from "./admin_llm.js";
import { renderModels } from "./admin_models.js";

export const STATUS = { done: ["ok", "구현 완료"], doing: ["warn", "구현 중"], ready: ["ready", "구현 준비"], todo: ["muted", "예정"], skip: ["skip", "채택 안 함"] };
const CHECK = { ok: ["ok", "통과"], warn: ["warn", "확인 필요"], fail: ["fail", "실패"], skip: ["muted", "건너뜀"] };
const OPEN_KEY = "baton.admin.open";
const ALL_TABS = [
  ["map", "기능 지도"], ["roadmap", "구현 단계"], ["cases", "사례 적용"], ["stack", "기술 스택"], ["refs", "참고 자료"], ["checks", "자가 점검"],
  ["models", "임베딩 모델"], ["llm", "LLM 모델"], ["system", "시스템"],
];
const DEV_TABS = new Set(["roadmap", "cases", "stack", "refs"]);  // 개발 관리용 — SHOW_DEV_ADMIN=true 일 때만

export async function render(main, { query, refreshNav }) {
  let dev = false;
  try { dev = !!(await api.get("/session")).dev_admin; } catch { /* 기본은 숨김 */ }
  // 개발 PC: 구현 단계 탭 안에 자가 점검이 있다 · 그 밖: 개발 관리 탭을 숨기고 자가 점검만 따로
  const TABS = ALL_TABS.filter(([k]) => (dev ? k !== "checks" : !DEV_TABS.has(k)));
  let tab = TABS.some(([k]) => k === query.get("tab")) ? query.get("tab") : (dev ? "roadmap" : "map");
  let cleanup = null;
  mount(main, html`
    <div class="page-head">
      <div>
        ${pageChip("admin")}<h1>관리자</h1>
        <p class="sub">기능 지도(단계마다 하는 일·도는 곳·쓰는 기술), ${dev ? "구현 단계와 자가 점검, 참고 사례 기능의 적용 현황, 기술 스택·참고 자료, " : "시스템 상태와 자가 점검, "}이 PC 에 맞는 임베딩 모델과 LLM(외부 LLM API·LLM 서버)을 관리합니다.</p>
      </div>
    </div>
    <nav class="tabbar" id="admin-tabs" role="tablist">
      ${TABS.map(([k, l]) => html`<button role="tab" data-tab="${k}" aria-selected="${k === tab}" class="${k === tab ? "on" : ""}">${l}</button>`)}
    </nav>
    <div id="admin-body"></div>`);

  const views = {
    roadmap: (box) => renderRoadmap(box),
    checks: (box) => renderRoadmap(box, { checksOnly: true }),
    map: (box) => renderCatalog(box, "map", { goTab: show }),
    cases: (box) => renderCatalog(box, "cases", { goTab: show }),
    stack: (box) => renderCatalog(box, "stack", { goTab: show }),
    refs: (box) => renderCatalog(box, "refs", { goTab: show }),
    models: (box) => renderModels(box, { refreshNav }),
    llm: (box) => renderLLM(box),
    system: (box) => renderSystem(box, { refreshNav }),
  };

  async function show(next, anchor = "") {
    tab = next;
    history.replaceState(null, "", `#/admin?tab=${next}`);
    $$("#admin-tabs button").forEach((b) => {
      b.classList.toggle("on", b.dataset.tab === next);
      b.setAttribute("aria-selected", b.dataset.tab === next);
      if (b.dataset.tab === next) b.scrollIntoView({ block: "nearest", inline: "nearest" });  // 좁은 화면에서 고른 탭이 보이게
    });
    if (cleanup) { try { cleanup(); } catch { /* 무시 */ } cleanup = null; }
    const box = $("#admin-body");
    mount(box, html`<div class="loading">불러오는 중…</div>`);
    try {
      cleanup = (await views[next](box)) || null;
      if (anchor) document.getElementById(anchor)?.scrollIntoView({ block: "start" });
    } catch (err) {
      mount(box, html`<div class="notice fail">${err.message}</div>`);
    }
  }

  $$("#admin-tabs button").forEach((b) => (b.onclick = () => show(b.dataset.tab)));
  await show(tab);
  return () => { if (cleanup) cleanup(); };
}

// ───────────────────────── 구현 단계 · 자가 점검 ─────────────────────────

async function renderRoadmap(box, { checksOnly = false } = {}) {
  const roadmap = checksOnly ? null : await api.get("/admin/roadmap");
  let checks = {};
  let open = new Set();
  try { open = new Set(JSON.parse(localStorage.getItem(OPEN_KEY) || "[]")); } catch { /* 저장소를 못 쓰면 기본값 */ }
  if (roadmap && !open.size) roadmap.stages.filter((s) => s.status !== "todo").forEach((s) => open.add(s.id));

  function draw() {
    if (checksOnly) {  // 개발 관리 탭을 숨긴 화면: 점검만
      mount(box, html`
        <div class="card" style="margin-bottom:16px"><div class="row"><b>자가 점검</b>
          <span class="muted small">DB·추출기·검색·개인정보·인수인계서·AI 연결이 이 PC 에서 제대로 도는지 직접 돌려 봅니다.</span>
          <span class="spacer"></span><button class="btn primary sm" id="run-checks">자가 점검 실행</button></div></div>
        ${Object.keys(checks).length ? checksCard() : ""}`);
      return bind();
    }
    const sum = roadmap.summary;
    const c = sum.counts;
    mount(box, html`
      <div class="card" style="margin-bottom:16px">
        <div class="row"><b>전체 진행률</b><span class="muted small">${sum.done} / ${sum.total} 항목 구현 완료 · 갱신일 ${roadmap.updated}</span>
          <span class="spacer"></span><button class="btn primary sm" id="run-checks">자가 점검 실행</button></div>
        <div class="stackbar" style="margin-top:10px">
          ${["done", "doing", "ready", "todo"].map((k) => html`<span class="st-${k}" style="width:${(100 * c[k]) / sum.total}%" title="${STATUS[k][1]} ${c[k]}"></span>`)}
        </div>
        <div class="row small muted" style="margin-top:8px">
          ${["done", "doing", "ready", "todo"].map((k) => html`<span class="legend"><i class="st-${k}"></i>${STATUS[k][1]} ${c[k]}</span>`)}
        </div>
        <div class="chips" style="margin-top:12px">
          ${roadmap.stages.map((s) => html`<span class="badge ${STATUS[s.status][0]}">${s.id} ${s.title} ${s.done_count}/${s.total}</span>`)}
        </div>
      </div>
      ${Object.keys(checks).length ? checksCard() : ""}
      <div class="stack">${roadmap.stages.map(stageView)}</div>`);
    bind();
  }

  function stageView(s) {
    const isOpen = open.has(s.id);
    return html`
      <div class="stage">
        <div class="stage-head" data-stage="${s.id}" role="button" tabindex="0" aria-expanded="${isOpen}">
          <span class="id">${s.id}</span>
          <div style="min-width:0"><h3>${s.title}</h3><div class="goal">${s.goal || ""}</div></div>
          <div class="right">
            <div class="mini-progress">${progressBar(s.total ? s.done_count / s.total : 0, s.status === "done")}</div>
            <span class="badge ${STATUS[s.status][0]}">${STATUS[s.status][1]} ${s.done_count}/${s.total}</span>
            <span class="muted">${isOpen ? "▾" : "▸"}</span>
          </div>
        </div>
        ${isOpen ? html`<div class="stage-body">${s.items.map((it) => {
          const st = it.status || "todo";
          const c = it.check && checks[it.check];
          return html`<div class="stage-item">
            <span class="mark ${st}">${st === "done" ? "✓" : st === "doing" ? "…" : ""}</span>
            <div style="min-width:0">
              <div>${it.title} <span class="tiny faint mono">${it.id}</span></div>
              ${it.note ? html`<div class="tiny muted">${it.note}</div>` : ""}
              ${(it.refs || []).length ? html`<div class="chips" style="margin-top:4px">${it.refs.map((r) => html`<a class="badge outline" href="#/admin?tab=refs">${r.replace(/^ref\./, "참고: ")}</a>`)}</div>` : ""}
              ${c ? html`<div class="tiny" style="margin-top:2px"><span class="badge ${CHECK[c.status][0]}">점검 ${CHECK[c.status][1]}</span> <span class="muted">${c.message}</span></div>` : ""}
            </div>
            <div class="row">
              ${it.check ? html`<span class="badge muted" title="자가 점검 항목">점검: ${it.check}</span>` : ""}
              <span class="badge ${STATUS[st][0]}">${STATUS[st][1]}</span>
              ${it.done ? html`<span class="tiny faint">${it.done}</span>` : ""}
            </div>
          </div>`;
        })}</div>` : ""}
      </div>`;
  }

  function checksCard() {
    const list = Object.values(checks);
    const bad = list.filter((c) => c.status === "fail").length;
    return html`
      <div class="card" style="margin-bottom:16px">
        <div class="card-head"><h2>자가 점검 결과</h2>
          <span class="badge ${bad ? "fail" : "ok"}">${bad ? `실패 ${bad}` : "모두 통과"}</span>
          <span class="muted small">통과 ${list.filter((c) => c.status === "ok").length} · 확인 필요 ${list.filter((c) => c.status === "warn").length} · 건너뜀 ${list.filter((c) => c.status === "skip").length}</span>
        </div>
        <div class="table-wrap"><table class="tbl">
          <thead><tr><th>점검</th><th>결과</th><th>내용</th><th class="num">시간</th></tr></thead>
          <tbody>${list.map((c) => html`<tr><td class="nowrap">${c.title}<div class="tiny faint mono">${c.id}</div></td>
            <td><span class="badge ${CHECK[c.status][0]}">${CHECK[c.status][1]}</span></td>
            <td class="small" style="word-break:break-all">${c.message}</td><td class="num tiny">${c.ms}ms</td></tr>`)}</tbody>
        </table></div>
      </div>`;
  }

  function bind() {
    $$("[data-stage]", box).forEach((h) => {
      const toggle = () => {
        const id = h.dataset.stage;
        open.has(id) ? open.delete(id) : open.add(id);
        try { localStorage.setItem(OPEN_KEY, JSON.stringify([...open])); } catch { /* 무시 */ }
        draw();
      };
      h.onclick = toggle;
      h.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } };
    });
    $("#run-checks", box).onclick = async () => {
      const btn = $("#run-checks", box);
      btn.disabled = true;
      btn.textContent = "점검 중…";
      try {
        const res = await api.post("/admin/checks", { names: [] });
        checks = Object.fromEntries(res.map((c) => [c.id, c]));
        const bad = res.filter((c) => c.status === "fail").length;
        toast(bad ? `점검 실패 ${bad}건` : "자가 점검을 모두 통과했습니다.", !!bad);
      } catch (err) { toast(err.message, true); }
      draw();
    };
  }

  draw();
}

// ───────────────────────── 시스템 ─────────────────────────

async function renderSystem(box, { refreshNav }) {
  let system = await api.get("/admin/system");
  let stopped = false;

  function draw() {
    const e = system.embedding, d = system.database, n = system.counts;
    mount(box, html`
      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h2>시스템</h2></div>
          <dl class="kv">
            <dt>버전</dt><dd>Baton-less ${system.version}</dd>
            <dt>실행 환경</dt><dd>Python ${system.python} · ${system.platform}</dd>
            <dt>DB</dt><dd>${d.mode === "embedded" ? "내장 PostgreSQL(pgserver)" : "외부 PostgreSQL"} ${d.postgres} · pgvector ${d.pgvector}</dd>
            <dt>접근 코드</dt><dd>${system.access_code ? "사용 중" : "사용 안 함"}</dd>
            <dt>오프라인 모드</dt><dd>${system.offline ? "켜짐(모델 내려받기·외부 API 차단)" : "꺼짐"}</dd>
            <dt>LLM</dt><dd><a href="#/admin?tab=llm">${system.llm.label}</a> <span class="muted small">— ${system.llm.status.message}</span></dd>
            <dt>자료</dt><dd>프로젝트 ${fmtNum(n.projects)} · 문서 ${fmtNum(n.documents)} · 청크 ${fmtNum(n.chunks)} · 개인정보 ${fmtNum(n.pii)}</dd>
          </dl>
          <hr class="sep">
          <div class="row">
            <button class="btn" id="reset-demo">데모 다시 불러오기</button>
            <span class="tiny muted">데모 프로젝트를 지우고 모의데이터에서 다시 만듭니다.</span>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h2>벡터(임베딩)</h2><div class="right"><a class="btn sm" href="#/admin?tab=models">모델 고르기 →</a></div></div>
          <dl class="kv">
            <dt>지금 모델</dt><dd><b>${e.active}</b> — ${e.label}</dd>
            <dt>식별자</dt><dd class="mono">${e.model_id || "없음"}${e.dim ? ` · ${e.dim}차원` : ""}</dd>
            <dt>상태</dt><dd>${e.status.message}${e.status.state === "downloading" ? html`<div style="margin-top:6px">${progressBar(e.status.progress)}</div>` : ""}</dd>
            <dt>지금 모델 벡터</dt><dd>${fmtNum(n.vectors_current)} / ${fmtNum(n.chunks)} 청크</dd>
          </dl>
          <div id="embed-job" style="margin-top:10px"></div>
          <hr class="sep">
          <div class="row">
            <button class="btn" id="reembed">빠진 벡터 계산</button>
            <button class="btn danger" id="reembed-full">모든 벡터 다시 만들기</button>
          </div>
        </div>
      </div>`);
    $("#reset-demo", box).onclick = async () => {
      if (!confirm("데모 프로젝트를 지우고 다시 불러올까요? 데모에서 한 검토 기록도 지워집니다.")) return;
      try {
        await api.post("/admin/demo/reset");
        toast("데모를 다시 불러왔습니다.");
        refreshNav();
      } catch (err) { toast(err.message, true); }
    };
    const reembed = async (full) => {
      if (full && !confirm("모든 벡터를 지우고 지금 모델로 다시 계산합니다. 계속할까요?")) return;
      try {
        const { job } = await api.post(`/admin/reembed?full=${full}`);
        const final = await waitJob(job.id, (j) => {
          if (stopped) return false;
          mount($("#embed-job", box), html`<div class="job"><div class="msg">${j.message}</div>${progressBar(j.progress)}</div>`);
        });
        toast(final.message || "완료", final.status === "failed");
        system = await api.get("/admin/system");
        if (!stopped) draw();
      } catch (err) { toast(err.message, true); }
    };
    $("#reembed", box).onclick = () => reembed(false);
    $("#reembed-full", box).onclick = () => reembed(true);
  }

  draw();
  return () => { stopped = true; };
}
