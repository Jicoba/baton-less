// ⑦ 후임자 업무매뉴얼: 후임자 상황에 맞춘 첫 주 할 일 · 달마다 할 일 · 꼭 챙길 점. 만들 때마다 버전으로 남고 한글 파일로 받는다
import { api, waitJob } from "../api.js";
import { aiLock, aiOptions, aiSelect, bindAiSelect, capabilities, previewNotice, shortLoc, showSource } from "../ai.js";
import { docStyleDialog } from "../docstyle.js";
import { featurePreview } from "../explain.js";
import * as jobs from "../jobs.js";
import { setUrl } from "../nav.js";
import { $, $$, fmtDate, html, icon, mount, pageChip, progressBar, ring, toast } from "../ui.js";

const LEVELS = [["new", "이 업무를 처음 맡음(신규)"], ["similar", "비슷한 업무 경험 있음"], ["expert", "같은 업무를 해 봄(경력자)"]];
const LEVEL_SHORT = { new: "처음 맡음", similar: "비슷한 경험", expert: "같은 업무 경력" };
const doneKey = (pid, v) => `baton.manual.${pid}.v${v}`;

function loadDone(pid, v) {
  try { return new Set(JSON.parse(localStorage.getItem(doneKey(pid, v)) || "[]")); } catch { return new Set(); }
}

export async function render(main, { project, query, saved, keepView }) {
  const pid = project.id;
  const [opts, caps, data] = await Promise.all([aiOptions(true), capabilities(), api.get(`/projects/${pid}/manual`)]);
  let stopped = false;
  let versions = data.versions;
  let manual = data.latest;
  const wanted = Number(query.get("v"));
  if (wanted && wanted !== manual?.version_no) {
    manual = await api.get(`/projects/${pid}/manual/versions/${wanted}`).catch(() => manual);
  }
  let done = manual ? loadDone(pid, manual.version_no) : new Set();
  let panel = saved?.panel || "week";  // 지금 보이는 묶음: week | month | faq (인쇄하면 모두 나온다) — 뒤로 오면 보던 묶음
  let month = saved?.month || 0;       // 달 고르기: 0 은 전체
  const refMap = {};
  const thisMonth = new Date().getMonth() + 1;

  mount(main, html`
    <div class="page-head">
      <div>${pageChip("manual")}<h1>후임자 업무매뉴얼</h1>
        <p class="sub">인수인계서로 후임자 상황에 맞는 할 일을 정리합니다. 만들 때마다 버전으로 남아 파일로 받거나 모델별로 비교할 수 있습니다.</p></div>
      <div class="actions" id="m-actions"></div>
    </div>
    ${previewNotice(project)}
    ${caps.features.manual.available ? "" : html`<div style="margin-bottom:16px">${aiLock(caps, "manual")}</div>`}
    <details class="card m-make" id="m-make" ${manual ? "" : "open"}>
      <summary><b>${manual ? "새로 만들기" : "매뉴얼 만들기"}</b><span class="small muted">후임자 상황이나 AI 를 바꿔 새 버전을 만듭니다. 이전 버전은 그대로 남습니다.</span></summary>
      <div class="m-make-body">
        <form id="m-form" class="grid-3" style="align-items:end">
          <div class="field"><label for="m-level">후임자 상황</label>
            <select class="select input" id="m-level">${LEVELS.map(([k, l]) => html`<option value="${k}" ${manual?.level === k ? "selected" : ""}>${l}</option>`)}</select></div>
          <div class="field"><label for="m-note">덧붙일 말(선택)</label><input class="input" id="m-note" maxlength="300" placeholder="예: 예산 업무는 처음, 위탁 계약 경험 있음"></div>
          <div class="field"><label for="m-ai">쓸 AI</label>${aiSelect("m-ai", opts, "", "manual")}</div>
          <div class="row"><button class="btn primary" id="m-make-btn" data-result="첫 주 할 일 · 달별 할 일 · 꼭 챙길 점으로 나뉜 매뉴얼 새 버전이 만들어집니다(뒤에서 진행)">매뉴얼 만들기</button></div>
        </form>
        <div id="m-job"></div>
      </div>
    </details>
    <div id="m-out"></div>`);
  bindAiSelect($("#m-ai"), opts, "manual");

  const reg = (key, list) => { refMap[key] = list || []; return key; };

  function chips(key, refs) {
    reg(key, (refs || []).filter((r) => r.document_id));
    return html`<div class="srcs" data-refs="${key}">${refMap[key].slice(0, 2).map((r, i) => html`<button type="button" class="src-chip" data-ref="${i}" title="${r.label || ""}">${(r.rel_path || "").split("/").pop()}<span class="faint"> · ${shortLoc(r.label)}</span></button>`)}</div>`;
  }

  // 제목이 없는 예전 버전: 첫 쉼표·마침표 앞까지를 제목처럼 쓰지 않고 본문만 보인다
  const stepBody = (s, key) => html`<div class="m-body">
      ${s.title ? html`<div class="m-title">${s.title}</div>` : ""}
      <div class="m-text">${s.text}</div>
      ${chips(key, s.refs)}</div>`;

  function weekCard(s, i) {
    const key = `w${i}`;
    return html`<li class="m-card ${done.has(key) ? "done" : ""}" data-step="${key}">
      <label class="m-tick" title="다 했으면 표시"><input type="checkbox" ${done.has(key) ? "checked" : ""} aria-label="${i + 1}번 다 함"><span class="m-no">${i + 1}</span></label>
      ${stepBody(s, key)}</li>`;
  }

  function monthCard(mo, mi) {
    return html`<section class="m-month ${mo.month === thisMonth ? "now" : ""}" data-m="${mo.month}">
      <div class="m-month-h"><h3>${mo.month}월</h3>${mo.month === thisMonth ? html`<span class="badge info">이번 달</span>` : ""}<span class="tiny faint">${mo.tasks.length}건</span></div>
      <ul class="m-tasks">${mo.tasks.map((t, i) => {
        const key = `m${mi}-${i}`;
        return html`<li class="m-task ${done.has(key) ? "done" : ""}" data-step="${key}"><input type="checkbox" ${done.has(key) ? "checked" : ""} aria-label="다 함">${stepBody(t, key)}</li>`;
      })}</ul></section>`;
  }

  function drawMonths() {
    const m = manual;
    const counts = Object.fromEntries(m.monthly.map((mo) => [mo.month, mo.tasks.length]));
    return html`<div class="m-year" id="m-year" role="group" aria-label="달 고르기">
        <button type="button" class="m-y-all ${month === 0 ? "on" : ""}" data-month="0" aria-pressed="${month === 0}"><b>전체</b></button>
        ${Array.from({ length: 12 }, (_, i) => i + 1).map((n) => html`<button type="button" class="${month === n ? "on" : ""} ${n === thisMonth ? "now" : ""}" data-month="${n}" aria-pressed="${month === n}" ${counts[n] ? "" : "disabled"}><b>${n}월</b><span>${counts[n] ? `${counts[n]}건` : "-"}</span></button>`)}
      </div>
      <div class="m-months" id="m-months">${m.monthly.map((mo, mi) => (month === 0 || month === mo.month ? monthCard(mo, mi) : ""))}</div>`;
  }

  function progress() {
    const m = manual;
    const total = m.first_week.length;
    const d = m.first_week.filter((_, i) => done.has(`w${i}`)).length;
    return { total, d, html: ring(total ? d / total : 0, { size: 62, stroke: 6, label: `${d}/${total}` }) };
  }

  function drawActions() {
    if (!manual) return mount($("#m-actions"), "");
    const v = manual.version_no;
    mount($("#m-actions"), html`
      <a class="btn primary" href="/api/projects/${pid}/manual/export?version=${v}&format=hwpx">${icon("doc")}한글 파일 받기</a>
      <button class="btn" id="m-style" title="한글 파일의 글꼴·크기·앞 기호(□ - *) — 인수인계서와 같은 서식, 기관 양식을 올려 맞출 수 있습니다">한글 서식</button>
      <a class="btn" href="/api/projects/${pid}/manual/export?version=${v}&format=md">마크다운</a>
      <button class="btn" id="m-print">인쇄</button>`);
    $("#m-print").onclick = () => window.print();
    $("#m-style").onclick = () => docStyleDialog(pid, { doc: "manual" });
  }

  function draw() {
    drawActions();
    const box = $("#m-out");
    if (!manual) return mount(box, html`<div class="card empty empty-fx"><div class="lead-in"><div class="big">아직 만든 매뉴얼이 없습니다</div>
      <p>위에서 후임자 상황을 고르고 [매뉴얼 만들기]를 누르세요. 인수인계서 초안이 먼저 있어야 합니다. 만들면 이렇게 할 일이 시기별로 나뉩니다.</p></div>${featurePreview("manual")}</div>`);
    const m = manual;
    const tasks = m.monthly.reduce((n, mo) => n + mo.tasks.length, 0);
    const tabs = [["week", "첫 주에 할 일", m.first_week.length], ["month", "달마다 할 일", tasks], ["faq", "꼭 챙길 점", m.faq.length]];
    const pane = (k) => (panel === k ? "" : "hidden");
    const p = progress();
    mount(box, html`
      <section class="card m-hero">
        <div class="m-hero-main">
          <div class="m-meta">
            ${m.mode === "llm" ? html`<span class="badge info" title="${m.model}">AI · ${m.model_label}</span>` : html`<span class="badge muted">규칙 기반</span>`}
            <span>대상 <b>${m.who}</b></span><span>근거 <b>${m.basis}</b></span></div>
          ${m.summary ? html`<p class="m-summary">${m.summary}</p>` : ""}
          ${m.notice ? html`<div class="notice warn small" style="margin-bottom:10px">${m.notice}</div>` : ""}
          <div class="m-verbar">
            <label class="tiny muted" for="m-ver">버전</label>
            <select class="select input" id="m-ver">${versions.map((x) => html`<option value="${x.version_no}" ${x.version_no === m.version_no ? "selected" : ""}>v${x.version_no} · ${x.main_model.label} · ${LEVEL_SHORT[x.level] || ""} · ${fmtDate(x.created_at)}</option>`)}</select>
            ${versions.length > 1 ? html`<a class="small" href="/p/${pid}/versions?doc=manual&b=${m.version_no}">다른 버전과 비교 →</a>` : ""}
          </div>
        </div>
        <div class="m-hero-side">
          <div class="m-ring" id="m-ring">${p.html}<span class="tiny muted">첫 주 진행</span></div>
          ${tabs.map(([k, l, n]) => html`<button type="button" class="m-stat" data-go="${k}"><b>${n}</b><span>${l}</span></button>`)}
        </div>
      </section>
      <div class="tabs m-tabs" id="m-tabs" role="group" aria-label="매뉴얼 내용">
        ${tabs.map(([k, l, n]) => html`<button type="button" class="${panel === k ? "on" : ""}" data-panel="${k}" aria-pressed="${panel === k ? "true" : "false"}">${l} ${n}</button>`)}
      </div>
      <section class="m-panel" data-pane="week" ${pane("week")}>
        <h3 class="m-panel-title">첫 주에 할 일</h3>
        ${m.first_week.length ? html`<ol class="m-cards">${m.first_week.map(weekCard)}</ol>` : html`<div class="card empty">첫 주 항목이 없습니다.</div>`}
      </section>
      <section class="m-panel" data-pane="month" ${pane("month")}>
        <h3 class="m-panel-title">달마다 할 일</h3>
        ${m.monthly.length ? html`<div id="m-month-box">${drawMonths()}</div>` : html`<div class="card empty">일정 항목이 없습니다.</div>`}
      </section>
      <section class="m-panel" data-pane="faq" ${pane("faq")}>
        <h3 class="m-panel-title">자주 묻는 것 · 꼭 챙길 점</h3>
        ${m.faq.length ? html`<div class="m-faq">${m.faq.map((f, i) => html`<details class="m-qa" ${i === 0 ? "open" : ""}><summary>${f.q}</summary>
          <div class="m-qa-body"><div class="m-text">${f.a}</div>${chips(`f${i}`, f.refs)}</div></details>`)}</div>` : html`<div class="card empty">꼭 챙길 점이 없습니다.</div>`}
      </section>`);
    bind(box);
  }

  function showPanel(box, next) {
    panel = next;
    $$("#m-tabs button", box).forEach((x) => {
      const on = x.dataset.panel === next;
      x.classList.toggle("on", on);
      x.setAttribute("aria-pressed", on ? "true" : "false");
    });
    $$(".m-panel", box).forEach((el) => (el.hidden = el.dataset.pane !== next));
  }

  function bindSteps(root) {
    $$("[data-step]", root).forEach((el) => {
      const cb = $("input[type=checkbox]", el);
      if (!cb) return;
      cb.onchange = () => {
        cb.checked ? done.add(el.dataset.step) : done.delete(el.dataset.step);
        el.classList.toggle("done", cb.checked);
        try { localStorage.setItem(doneKey(pid, manual.version_no), JSON.stringify([...done])); } catch { /* 이번 화면에서만 기억 */ }
        const ring_ = $("#m-ring", main);
        if (ring_ && el.dataset.step.startsWith("w")) mount(ring_, html`${progress().html}<span class="tiny muted">첫 주 진행</span>`);
      };
    });
  }

  function bindYear() {
    $$("#m-year button", main).forEach((b) => (b.onclick = () => {
      month = Number(b.dataset.month);
      mount($("#m-month-box", main), drawMonths());
      bindYear();
      bindSteps($("#m-months", main));
    }));
  }

  function bind(box) {
    $$("#m-tabs button", box).forEach((b) => (b.onclick = () => showPanel(box, b.dataset.panel)));
    $$(".m-stat", box).forEach((b) => (b.onclick = () => showPanel(box, b.dataset.go)));
    bindSteps(box);
    bindYear();
    box.onclick = (e) => {
      const b = e.target.closest("[data-ref]");
      if (!b) return;
      e.preventDefault();
      const key = b.closest("[data-refs]")?.dataset.refs;
      const step = b.closest(".m-body, .m-qa-body")?.querySelector(".m-text")?.textContent || "";
      showSource(pid, refMap[key][Number(b.dataset.ref)], step);
    };
    const ver = $("#m-ver", box);
    if (ver) ver.onchange = async () => {
      try {
        manual = await api.get(`/projects/${pid}/manual/versions/${ver.value}`);
        done = loadDone(pid, manual.version_no);
        month = 0;
        setUrl(`/p/${pid}/manual?v=${manual.version_no}`);
        draw();
      } catch (err) { toast(err.message, true); }
    };
  }

  // 인쇄할 때는 접은 답도 펼친다
  const openAll = () => $$(".m-qa", main).forEach((d) => (d.open = true));
  window.addEventListener("beforeprint", openAll);

  // 만드는 중인 매뉴얼을 지켜본다 — 이 화면에서 시작했든, 도우미에서 맡겼든, 떠났다 돌아왔든 같다
  let following = 0;
  async function follow(job) {
    if (stopped || following === job.id) return;
    following = job.id;
    const btn = $("#m-make-btn");
    if (btn) btn.disabled = true;
    const show = (j) => {
      if (stopped) return false;  // 화면을 떠나면 그만 받는다(작업은 서버에서 계속)
      const box = $("#m-job");
      if (!box) return;
      mount(box, html`<div class="job" style="margin-top:12px"><div class="row"><b>업무매뉴얼 만드는 중</b><span class="spacer"></span>
        <span class="small muted">${Math.round((j.progress || 0) * 100)}%</span></div>${progressBar(j.progress)}<div class="msg">${j.message}</div>
        <div class="tiny faint">다른 화면으로 옮겨도 계속 만듭니다. 진행은 오른쪽 아래 도우미에서도 보입니다.</div></div>`);
    };
    $("#m-make").open = true;
    show(job);
    try {
      const final = await waitJob(job.id, show, 900);
      if (stopped) return;
      if ($("#m-job")) mount($("#m-job"), "");
      if (final.status !== "done") return toast(final.message, true);
      manual = final.result.manual;
      versions = (await api.get(`/projects/${pid}/manual`)).versions;
      done = new Set();
      panel = "week";
      month = 0;
      $("#m-make").open = false;
      setUrl(`/p/${pid}/manual`);
      draw();
      toast(final.message);
    } catch (err) { toast(err.message, true); } finally {
      following = 0;
      if ($("#m-make-btn")) $("#m-make-btn").disabled = false;
    }
  }
  const onStarted = (e) => { if (e.detail.project_id === pid && e.detail.kind === "manual") follow(e.detail); };
  window.addEventListener(jobs.JOB_STARTED, onStarted);

  $("#m-form").onsubmit = async (e) => {
    e.preventDefault();
    const btn = $("#m-make-btn");
    btn.disabled = true;
    try {
      const r = await api.post(`/projects/${pid}/manual`, { level: $("#m-level").value, note: $("#m-note").value, profile: $("#m-ai").value || null });
      follow(r.job);
    } catch (err) { toast(err.message, true); btn.disabled = false; }
  };
  draw();
  keepView?.(() => ({ panel, month }));
  jobs.fresh().then(() => { const [j] = jobs.activeOf(pid, "manual"); if (j) follow(j); });  // 떠난 사이에도 만들고 있었다
  return () => {
    stopped = true;
    window.removeEventListener("beforeprint", openAll);
    window.removeEventListener(jobs.JOB_STARTED, onStarted);
  };
}
