// ⑦ 후임자 업무매뉴얼: 후임자 상황(처음 맡음 · 비슷한 경력 · 같은 업무 경력)에 맞춰 첫 주 할 일 · 달마다 할 일 · 꼭 챙길 점을 만든다
import { api, waitJob } from "../api.js";
import { aiLock, aiOptions, aiSelect, capabilities, previewNotice, showSource } from "../ai.js";
import { $, $$, html, mount, progressBar, toast, pageChip } from "../ui.js";

const LEVELS = [["new", "이 업무를 처음 맡음(신규)"], ["similar", "비슷한 업무 경험 있음"], ["expert", "같은 업무를 해 봄(경력자)"]];
const keyOf = (pid) => `baton.manual.${pid}`;

export async function render(main, { project }) {
  const pid = project.id;
  const [opts, caps] = await Promise.all([aiOptions(true), capabilities()]);
  let stopped = false;
  let manual = null;
  try { manual = JSON.parse(localStorage.getItem(keyOf(pid)) || "null"); } catch { manual = null; }
  const done = new Set();
  let panel = "week";  // 지금 보이는 묶음: week | month | faq (인쇄하면 모두 나온다)
  const weekProgress = (m) => `${m.first_week.filter((_, i) => done.has(`w${i}`)).length}/${m.first_week.length} 완료`;

  mount(main, html`
    <div class="page-head">
      <div>${pageChip("manual")}<h1>후임자 업무매뉴얼</h1>
        <p class="sub">인수인계서(게시했으면 게시한 판)로 후임자 상황에 맞춘 첫 주 할 일 · 달마다 할 일 · 꼭 챙길 점을 만듭니다. 항목마다 근거가 붙습니다.</p></div>
      <div class="actions"><button class="btn" id="m-print">인쇄</button></div>
    </div>
    ${previewNotice(project)}
    ${caps.features.manual.available ? "" : html`<div style="margin-bottom:16px">${aiLock(caps, "manual")}</div>`}
    <div class="card" style="margin-bottom:20px">
      <form id="m-form" class="grid-3" style="align-items:end">
        <div class="field"><label for="m-level">후임자 상황</label>
          <select class="select input" id="m-level">${LEVELS.map(([k, l]) => html`<option value="${k}" ${manual?.level === k ? "selected" : ""}>${l}</option>`)}</select></div>
        <div class="field"><label for="m-note">덧붙일 말(선택)</label><input class="input" id="m-note" maxlength="300" placeholder="예: 예산 업무는 처음, 위탁 계약 경험 있음"></div>
        <div class="field"><label for="m-ai">쓸 AI</label>${aiSelect("m-ai", opts, "", "manual")}</div>
        <div class="row" style="grid-column:1/-1"><span class="spacer"></span><button class="btn primary" id="m-make">매뉴얼 만들기</button></div>
      </form>
      <div id="m-job"></div>
    </div>
    <div id="m-out"></div>`);

  function refs(list) {
    return (list || []).filter((r) => r.document_id).slice(0, 2).map((r, i) => html`<button type="button" class="src-chip" data-ref="${i}">${(r.rel_path || "").split("/").pop()}<span class="faint"> · ${r.label}</span></button>`);
  }

  function step(s, key) {
    return html`<li class="m-step ${done.has(key) ? "done" : ""}" data-step="${key}"><label class="check"><input type="checkbox" ${done.has(key) ? "checked" : ""}> <span>${s.text}</span></label>
      <span class="srcs">${refs(s.refs)}</span></li>`;
  }

  function draw() {
    const box = $("#m-out");
    if (!manual) return mount(box, html`<div class="card empty">후임자 상황을 고르고 [매뉴얼 만들기]를 누르세요. 인수인계서 초안이 먼저 있어야 합니다.</div>`);
    const m = manual;
    const refMap = {};
    const reg = (key, list) => { refMap[key] = list; return key; };
    const tabs = [["week", "첫 주에 할 일", m.first_week.length], ["month", "달마다 할 일", m.monthly.reduce((n, mo) => n + mo.tasks.length, 0)], ["faq", "꼭 챙길 점", m.faq.length]];
    const pane = (k) => (panel === k ? "" : "hidden");
    mount(box, html`
      <div class="card m-doc">
        <div class="row" style="margin-bottom:6px"><h2>${project.name} — 후임자 업무매뉴얼</h2><span class="spacer"></span>
          ${m.mode === "llm" ? html`<span class="badge info" title="${m.model}">AI · ${m.model_label || m.model}</span>` : html`<span class="badge muted">규칙 기반</span>`}
          <span class="tiny muted">${m.who} · 근거 ${m.basis}</span></div>
        ${m.notice ? html`<div class="tiny muted">${m.notice}</div>` : ""}
        ${m.summary ? html`<p class="small" style="margin:8px 0 4px">${m.summary}</p>` : ""}
        <div class="tabs m-tabs" id="m-tabs" role="group" aria-label="매뉴얼 내용">
          ${tabs.map(([k, l, n]) => html`<button type="button" class="${panel === k ? "on" : ""}" data-panel="${k}" aria-pressed="${panel === k ? "true" : "false"}">${l} ${n}${k === "week" && n ? html`<span class="m-prog" id="m-prog">${weekProgress(m)}</span>` : ""}</button>`)}
        </div>
        <section class="m-panel" data-pane="week" ${pane("week")}>
          <h3 class="m-panel-title">첫 주에 할 일</h3>
          ${m.first_week.length ? html`<ul class="m-steps">${m.first_week.map((s, i) => step(s, reg(`w${i}`, s.refs)))}</ul>` : html`<div class="tiny muted">첫 주 항목이 없습니다.</div>`}
        </section>
        <section class="m-panel" data-pane="month" ${pane("month")}>
          <h3 class="m-panel-title">달마다 할 일</h3>
          ${m.monthly.length ? html`<div class="m-months">${m.monthly.map((mo, mi) => html`<div class="m-month"><div class="m-month-h"><b>${mo.month}월</b><span class="tiny faint">${mo.tasks.length}건</span></div>
            <ul class="m-steps">${mo.tasks.map((s, i) => step(s, reg(`m${mi}-${i}`, s.refs)))}</ul></div>`)}</div>` : html`<div class="tiny muted">일정 항목이 없습니다.</div>`}
        </section>
        <section class="m-panel" data-pane="faq" ${pane("faq")}>
          <h3 class="m-panel-title">자주 묻는 것 · 꼭 챙길 점</h3>
          ${m.faq.length ? html`<dl class="m-faq">${m.faq.map((f, i) => html`<dt>${f.q}</dt><dd>${f.a} <span class="srcs" data-step="${reg(`f${i}`, f.refs)}">${refs(f.refs)}</span></dd>`)}</dl>` : html`<div class="tiny muted">꼭 챙길 점이 없습니다.</div>`}
        </section>
      </div>`);
    $$("#m-tabs button", box).forEach((b) => (b.onclick = () => {
      panel = b.dataset.panel;
      $$("#m-tabs button", box).forEach((x) => {
        x.classList.toggle("on", x === b);
        x.setAttribute("aria-pressed", x === b ? "true" : "false");
      });
      $$(".m-panel", box).forEach((p) => (p.hidden = p.dataset.pane !== panel));
    }));
    $$("[data-step]", box).forEach((el) => {
      const key = el.dataset.step;
      $$("[data-ref]", el).forEach((b) => (b.onclick = (e) => { e.preventDefault(); showSource(pid, refMap[key][Number(b.dataset.ref)]); }));
      const cb = $("input[type=checkbox]", el);
      if (cb) cb.onchange = () => {
        cb.checked ? done.add(key) : done.delete(key);
        el.classList.toggle("done", cb.checked);
        const prog = $("#m-prog", box);
        if (prog) prog.textContent = weekProgress(m);
      };
    });
  }

  $("#m-print").onclick = () => window.print();
  $("#m-form").onsubmit = async (e) => {
    e.preventDefault();
    const btn = $("#m-make");
    btn.disabled = true;
    try {
      const r = await api.post(`/projects/${pid}/manual`, { level: $("#m-level").value, note: $("#m-note").value, profile: $("#m-ai").value || null });
      const show = (j) => mount($("#m-job"), html`<div class="job" style="margin-top:12px"><div class="msg">${j.message}</div>${progressBar(j.progress)}</div>`);
      show(r.job);
      const final = await waitJob(r.job.id, (j) => (stopped ? false : show(j)), 900);
      if (stopped) return;
      mount($("#m-job"), "");
      if (final.status !== "done") return toast(final.message, true);
      manual = final.result.manual;
      try { localStorage.setItem(keyOf(pid), JSON.stringify(manual)); } catch { /* 저장소를 못 쓰면 이번만 보여 준다 */ }
      done.clear();
      panel = "week";
      draw();
      toast(final.message);
    } catch (err) { toast(err.message, true); } finally { btn.disabled = false; }
  };
  draw();
  return () => { stopped = true; };
}
