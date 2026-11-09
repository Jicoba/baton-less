// 기능 시험실: 기능 하나(초안 섹션 · 초안 AI 검토 · 질의응답 · 업무매뉴얼)를 고른 모델 여러 개로 같은 입력에 돌려
// 결과 · 시간 · 토큰 · 실행 장치(규칙/CPU/GPU/LLM 서버/외부 API)를 나란히 비교한다. 저장된 인수인계서·질문 기록은 바꾸지 않는다.
import { api, waitJob } from "../api.js";
import { showSource } from "../ai.js";
import * as jobs from "../jobs.js";
import { setUrl } from "../nav.js";
import { $, $$, fmtDate, fmtNum, html, mount, progressBar, toast, pageChip } from "../ui.js";

const LEVELS = [["new", "처음 맡는 사람(신규·전입)"], ["similar", "비슷한 업무를 해 본 사람"], ["expert", "같은 업무 경험자"]];
const FEATURE_HINT = {
  draft: "섹션 하나의 초안을 만듭니다. 규칙 항목에 AI 항목을 합친 결과와 출처를 봅니다(데모는 정답셋으로 채점).",
  review: "지금 초안 항목을 출처 원문과 대조합니다 — 규칙(숫자·날짜·이름)은 늘, AI 는 문장 뜻을 봅니다.",
  qa: "후임자 질문 하나에 답합니다(질문 기록에 남기지 않음). 데모는 정답셋 질문을 골라 채점할 수 있습니다.",
  manual: "인수인계서 항목으로 후임자 맞춤 업무매뉴얼을 만듭니다.",
};
const VERDICT = { ok: ["ok", "맞음"], partial: ["warn", "일부만 맞음"], unsupported: ["fail", "근거 없음"], uncited: ["muted", "출처 없음"] };
const sec = (ms) => (ms == null ? "-" : ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}초`);

export async function render(main, { project, query }) {
  const pid = project.id;
  let info = await api.get(`/projects/${pid}/lab`);
  let feature = "draft";
  let result = null;
  let busy = false;
  let stopped = false;
  const form = { section: info.sections.find((s) => s.mode === "ai")?.key || info.sections[0]?.key || "", reviewSection: "", question: "", level: "new", note: "" };
  const picked = new Set(["none", info.tasks.draft?.profile].filter((k) => k && (k === "none" || info.profiles.some((p) => p.key === k && p.available !== false))));

  function profileBox() {
    const groups = ["local", "server", "api"].map((k) => [k, info.profiles.filter((p) => p.kind === k)]).filter(([, l]) => l.length);
    const chip = (key, label, sub, disabled, title = "") => html`<label class="lab-model ${picked.has(key) ? "on" : ""} ${disabled ? "off" : ""}" title="${title}">
      <input type="checkbox" data-prof="${key}" ${picked.has(key) ? "checked" : ""} ${disabled ? "disabled" : ""}><span><b>${label}</b><span class="tiny muted">${sub}</span></span></label>`;
    return html`<div class="lab-models">
      ${chip("none", "AI 없이(규칙)", "모델·키 없이", false)}
      ${groups.map(([, list]) => list.map((p) => chip(p.key, p.label, `${p.place}${p.kind === "local" ? ` · ${p.device}` : ` · ${p.model}`}${p.state === "missing" ? " · 처음에 내려받음" : ""}`,
        p.state === "error" || p.available === false, p.available === false ? `쓸 수 없음 — ${p.reason}` : p.message)))}
    </div>`;
  }

  function inputs() {
    const secOpts = (cur, allowAll) => html`${allowAll ? html`<option value="" ${cur === "" ? "selected" : ""}>모든 섹션</option>` : ""}
      ${info.sections.map((s) => html`<option value="${s.key}" ${cur === s.key ? "selected" : ""}>${s.title}${s.mode === "rules" ? " (늘 규칙)" : s.cpu === "rules" ? " (CPU 는 규칙)" : ""}${s.golds ? ` · 정답 ${s.golds}` : ""}</option>`)}`;
    if (feature === "draft") {
      return html`<div class="field"><label for="lab-sec">섹션</label><select class="select input" id="lab-sec">${secOpts(form.section, false)}</select>
        <div class="tiny muted">'늘 규칙' 섹션(연락망·문서 목록 등)은 정확성을 위해 AI 를 쓰지 않습니다. 'CPU 는 규칙' 섹션은 이 PC 바로 실행 모델이 GPU 로 돌 때만 AI 를 씁니다.</div></div>`;
    }
    if (feature === "review") {
      return html`<div class="field"><label for="lab-rsec">검토할 섹션</label><select class="select input" id="lab-rsec">${secOpts(form.reviewSection, true)}</select>
        ${info.has_handover ? "" : html`<div class="notice warn small">먼저 [인수인계서]에서 초안을 만드세요.</div>`}</div>`;
    }
    if (feature === "qa") {
      return html`<div class="field"><label for="lab-q">질문</label>
        <input class="input" id="lab-q" maxlength="1000" value="${form.question}" placeholder="예: 대강당 대관은 언제까지 확정해야 하나요?">
        ${info.questions.length ? html`<select class="select input" id="lab-gold" style="margin-top:6px" aria-label="정답셋 질문 고르기">
          <option value="">정답셋 질문 고르기(채점됨) …</option>
          ${info.questions.map((q) => html`<option value="${q.question}" ${form.question === q.question ? "selected" : ""}>${q.id} — ${q.question}</option>`)}</select>` : ""}</div>`;
    }
    return html`<div class="grid-2" style="gap:10px">
      <div class="field"><label for="lab-level">후임자 상황</label><select class="select input" id="lab-level">${LEVELS.map(([k, l]) => html`<option value="${k}" ${form.level === k ? "selected" : ""}>${l}</option>`)}</select></div>
      <div class="field"><label for="lab-note">더 알릴 점(선택)</label><input class="input" id="lab-note" maxlength="300" value="${form.note}" placeholder="예: 예산 업무는 처음"></div>
      ${info.has_handover ? "" : html`<div class="notice warn small" style="grid-column:1/-1">먼저 인수인계서 초안을 만드세요.</div>`}</div>`;
  }

  function draw() {
    const external = [...picked].some((k) => info.profiles.find((p) => p.key === k)?.external);
    mount(main, html`
      <div class="page-head">
        <div>${pageChip("lab")}<h1>기능 시험실</h1>
          <p class="sub">기능 하나를 모델 여러 개로 같은 입력에 돌려 결과·속도·토큰을 나란히 봅니다. 시험 결과는 인수인계서·질문 기록에 저장하지 않습니다.
            비교해 본 뒤 <a href="/settings">AI 설정 → 기능별 AI</a>에서 기능마다 쓸 모델을 고르세요.</p></div>
      </div>
      <div class="card" style="margin-bottom:14px">
        <div class="tabs lab-tabs" role="tablist">${Object.entries(info.features).map(([k, l]) => html`
          <button type="button" class="${feature === k ? "on" : ""}" data-feature="${k}" role="tab" aria-selected="${feature === k}">${l}</button>`)}</div>
        <p class="small muted" style="margin:10px 0">${FEATURE_HINT[feature]} <span class="tiny">지금 이 기능의 기본 모델: <b>${labelOf(info.tasks[feature]?.profile)}</b></span></p>
        <form id="lab-form" class="stack" style="gap:12px">
          ${inputs()}
          <div class="field"><label>비교할 모델 <span class="muted">(최대 6개, 이 PC 바로 실행 모델은 차례로 돕니다)</span></label>${profileBox()}</div>
          ${external ? html`<div class="notice small">외부 API·다른 PC 의 LLM 서버로는 개인정보를 [인물1] 같은 가명으로 바꾼 글만 보냅니다(보낸 글은 결과의 '보낸 글'에서 확인).
            ${info.demo ? "" : html`<b>실제 업무자료는 기관 정책을 확인한 뒤 외부 API 로 시험하세요.</b>`}</div>` : ""}
          <div class="row"><span class="spacer"></span><button class="btn primary" id="lab-run" ${busy ? "disabled" : ""}>시험 실행</button></div>
        </form>
        <div id="lab-job"></div>
      </div>
      <div id="lab-out">${result ? resultView(result) : ""}</div>
      ${recentView()}`);
    bind();
  }

  function labelOf(key) {
    if (!key || key === "none") return "AI 없이(규칙)";
    return info.profiles.find((p) => p.key === key)?.label || key;
  }

  function recentView() {
    if (!info.runs.length) return "";
    return html`<div class="card" style="margin-top:14px"><div class="card-head"><h2>최근 시험</h2></div>
      <ul class="lab-recent">${info.runs.map((r) => html`<li><button type="button" class="linkish" data-run="${r.id}" ${r.status !== "done" ? "disabled" : ""}>
        <span class="tiny faint">${fmtDate(r.created_at)}</span> <b>${r.feature_label || r.feature}</b>
        ${r.params?.section ? html`<span class="muted small"> · ${info.sections.find((s) => s.key === r.params.section)?.title || r.params.section}</span>` : ""}
        ${r.params?.question ? html`<span class="muted small"> · ${r.params.question}</span>` : ""}
        <span class="small"> — ${(r.profiles || []).join(" · ") || r.message}</span>${r.status === "failed" ? html` <span class="badge fail">실패</span>` : ""}</button></li>`)}</ul></div>`;
  }

  // ── 결과 ──
  function metrics(r) {
    const a = r.ai || {};
    return html`<dl class="lab-metrics">
      <div><dt>걸린 시간</dt><dd>${sec(r.elapsed_ms)}</dd></div>
      <div><dt>AI 호출</dt><dd>${a.calls || 0}회${a.failed ? html` <span class="badge fail">실패 ${a.failed}</span>` : ""}</dd></div>
      <div><dt>토큰(입력/출력)</dt><dd>${a.calls ? `${fmtNum(a.input_tokens)} / ${fmtNum(a.output_tokens)}` : "-"}</dd></div>
      <div><dt>생성 속도</dt><dd>${a.tokens_per_s ? `초당 ${a.tokens_per_s}토큰` : "-"}</dd></div>
      ${a.cost_usd != null ? html`<div><dt>사용료(어림)</dt><dd>$${a.cost_usd.toFixed(4)}${a.cached_tokens ? ` · 캐시 ${fmtNum(a.cached_tokens)}토큰` : ""}</dd></div>` : ""}
      ${a.external ? html`<div><dt>가명처리</dt><dd>${a.pii_replaced}건</dd></div>` : ""}
    </dl>`;
  }

  function scoreView(r) {
    const s = r.score;
    if (!s) return "";
    if ("total" in s) {
      return html`<div class="lab-score"><b>정답 ${s.found}/${s.total}</b> <span class="tiny muted">출처 일치 ${s.cited}</span>
        ${s.leaked?.length ? html` <span class="badge fail">민감정보 노출 ${s.leaked.length}</span>` : ""}
        <details class="tiny"><summary>정답별</summary>${s.rows.map((x) => html`<div>${x.found ? "✔" : "✘"} ${x.id}${x.found && !x.cited ? " (출처 다름)" : ""}</div>`)}</details></div>`;
    }
    return html`<div class="lab-score"><b>${s.ok ? "정답" : "오답"}</b> ${s.ok ? html`<span class="tiny muted">${s.cited ? "근거 문서 일치" : "근거 문서 다름"}</span>` : ""}
      ${s.unverified ? html` <span class="badge warn">검증 필요 값</span>` : ""}</div>`;
  }

  function cites(list, idx) {
    return (list || []).slice(0, 4).map((c, k) => html`<button type="button" class="src-chip" data-cite="${idx}:${k}" title="${c.quote || ""}">
      ${(c.rel_path || c.label || "").split("/").pop()}<span class="faint"> · ${c.label || ""}</span></button>`);
  }

  function outputView(r, ri) {
    const o = r.output;
    if (r.error) return html`<div class="notice fail small">${r.error}</div>`;
    if (!o) return "";
    const f = result.feature;
    if (f === "draft") {
      return html`${o.notice ? html`<div class="tiny muted">${o.notice}</div>` : ""}
        <div class="tiny muted">${o.ai_used ? `AI 사용 · ${o.generated_by === "rules" ? "AI 결과 없음(규칙)" : o.generated_by}` : "이 모델·섹션은 규칙으로 만듦"}</div>
        <ol class="lab-items">${o.items.map((it, k) => html`<li>
          <span class="badge ${it.origin === "llm" ? "info" : "muted"}">${it.origin === "llm" ? "AI" : "규칙"}</span>
          ${(it.flags || []).map((fl) => html`<span class="badge warn">${{ missing: "누락", conflict: "충돌", uncertain: "불확실", unverified: "검증 필요", draft_doc: "초안 문서" }[fl] || fl}</span>`)}
          ${it.data?.display ? html`<b class="small">${it.data.display}</b> ` : ""}${it.text}
          <div class="srcs">${cites(it.citations, `${ri}-${k}`)}</div></li>`)}</ol>`;
    }
    if (f === "review") {
      const c = o.counts || {};
      return html`<div class="row small">${Object.entries(VERDICT).map(([k, [cls, l]]) => html`<span class="badge ${cls}">${l} ${c[k] || 0}</span>`)}
        <span class="tiny muted">${o.mode === "llm" ? `AI ${o.calls}회 · ${o.model}` : "규칙 대조만"}</span></div>
        ${o.notice ? html`<div class="tiny muted">${o.notice}</div>` : ""}
        <ol class="lab-items">${o.items.map((it) => {
          const [cls, l] = VERDICT[it.verdict] || ["muted", it.verdict];
          return html`<li><span class="badge ${cls}">${l}</span>${it.disagree ? html` <span class="badge outline" title="숫자·날짜 대조(규칙)와 AI 판정이 다릅니다 — 원문을 보세요">규칙과 다름</span>` : ""} <span class="tiny faint">${it.section_title}</span> ${it.text}
            ${it.rule.missing?.length ? html`<div class="tiny muted">규칙: 출처에 없는 값 — ${it.rule.missing.join(", ")}</div>` : ""}
            ${it.ai ? html`${it.ai.reason ? html`<div class="tiny">AI: ${it.ai.reason}</div>` : ""}${it.ai.fix ? html`<div class="lab-fix tiny">고칠 문장: ${it.ai.fix}
              ${it.ai.fix_unverified?.length ? html` <span class="badge warn">근거에 없는 값 ${it.ai.fix_unverified.join(", ")}</span>` : ""}</div>` : ""}` : ""}</li>`;
        })}</ol>`;
    }
    if (f === "qa") {
      return html`<div class="lab-answer">${o.answer}</div>
        ${o.unverified?.length ? html`<div class="notice warn small">검증 필요 — 근거에서 확인되지 않는 값: ${o.unverified.join(", ")}</div>` : ""}
        ${o.notice ? html`<div class="tiny muted">${o.notice}</div>` : ""}
        <div class="tiny muted">${o.mode === "llm" ? `AI 답 · ${o.model_label || o.model}` : o.mode === "skip" ? "AI 호출 안 함(자료에 없음)"
          : o.mode === "fallback" ? `AI 답 못 받음 → 근거 문장 발췌 · ${o.model_label}` : "근거 문장 발췌(AI 없이)"}${o.found === false ? " · 자료에서 못 찾음" : ""}</div>
        <div class="srcs">${cites(o.citations, `${ri}-a`)}</div>`;
    }
    const step = (s) => html`<li>${s.text}</li>`;
    return html`${o.notice ? html`<div class="tiny muted">${o.notice}</div>` : ""}
      <div class="tiny muted">${o.mode === "llm" ? `AI · ${o.model_label || o.model}` : "규칙 기반"}</div>
      ${o.summary ? html`<p class="small">${o.summary}</p>` : ""}
      <b class="small">첫 주에 할 일</b><ul class="lab-items">${o.first_week.map(step)}</ul>
      <b class="small">달마다 할 일</b>${o.monthly.map((m) => html`<div class="small"><b>${m.month}월</b><ul class="lab-items">${m.tasks.map(step)}</ul></div>`)}
      ${o.faq?.length ? html`<b class="small">자주 묻는 것</b><dl class="small">${o.faq.map((x) => html`<dt><b>${x.q}</b></dt><dd>${x.a}</dd>`)}</dl>` : ""}`;
  }

  function callsView(r) {
    if (!r.calls?.length) return "";
    return html`<details class="lab-calls"><summary class="tiny">보낸 글·응답 보기 (${r.calls.length}회)</summary>
      ${r.calls.map((c, i) => html`<div class="lab-call"><div class="tiny"><b>#${i + 1}</b> ${c.task || ""} · ${c.profile}${c.model ? ` (${c.model})` : ""}
        ${c.ok ? ` · ${sec(c.elapsed_ms)} · ${fmtNum(c.input_tokens)}/${fmtNum(c.output_tokens)}토큰${c.device ? ` · ${c.device === "cuda" ? "GPU" : c.device.toUpperCase()}` : ""}${c.external ? ` · 가명 ${c.pii_replaced}건` : ""}`
          : html` <span class="badge fail">실패</span> ${c.error}`}</div>
        ${c.ok ? html`<pre class="lab-pre">${(c.sent || []).filter(Boolean).join("\n\n──────────\n\n")}</pre><div class="tiny muted">응답</div><pre class="lab-pre">${c.text}</pre>` : ""}</div>`)}
    </details>`;
  }

  function resultView(res) {
    const p = res.params || {};
    const what = res.feature === "draft" || res.feature === "review" ? (info.sections.find((s) => s.key === (p.section || ""))?.title || "모든 섹션")
      : res.feature === "qa" ? p.question : (LEVELS.find(([k]) => k === p.level) || ["", ""])[1];
    return html`<div class="card-head" style="margin-bottom:8px"><h2>${res.feature_label} — ${what}</h2></div>
      <div class="lab-grid">${res.runs.map((r, ri) => html`<div class="card lab-run">
        <div class="row"><h3>${r.label}</h3><span class="spacer"></span><span class="badge ${r.device === "GPU" ? "ok" : r.device === "외부 API" ? "ai" : "outline"}">${r.device}</span></div>
        ${metrics(r)}${scoreView(r)}
        <div class="lab-output">${outputView(r, ri)}</div>
        ${callsView(r)}
      </div>`)}</div>`;
  }

  function bindResult() {
    if (!result) return;
    $$("[data-cite]").forEach((b) => (b.onclick = () => {
      const [ri, k] = b.dataset.cite.split(":");
      const [run, item] = ri.split("-");
      const o = result.runs[Number(run)].output;
      const list = item === "a" ? o.citations : o.items[Number(item)].citations;
      showSource(pid, list[Number(k)], item === "a" ? o.answer : o.items[Number(item)].text);
    }));
  }

  function readForm() {
    if ($("#lab-sec")) form.section = $("#lab-sec").value;
    if ($("#lab-rsec")) form.reviewSection = $("#lab-rsec").value;
    if ($("#lab-q")) form.question = $("#lab-q").value.trim();
    if ($("#lab-level")) form.level = $("#lab-level").value;
    if ($("#lab-note")) form.note = $("#lab-note").value;
  }

  function bind() {
    $$("[data-feature]").forEach((b) => (b.onclick = () => {
      readForm();
      feature = b.dataset.feature;
      const d = info.tasks[feature]?.profile;
      if (d && (d === "none" || info.profiles.some((p) => p.key === d))) picked.add(d);
      draw();
    }));
    $$("[data-prof]").forEach((cb) => (cb.onchange = () => {
      if (cb.checked && picked.size >= 6) { cb.checked = false; return toast("모델은 6개까지 고를 수 있습니다.", true); }
      cb.checked ? picked.add(cb.dataset.prof) : picked.delete(cb.dataset.prof);
      readForm();
      draw();
    }));
    const gold = $("#lab-gold");
    if (gold) gold.onchange = () => { if (gold.value) $("#lab-q").value = gold.value; };
    $$("[data-run]").forEach((b) => (b.onclick = async () => {
      try {
        const j = await api.get(`/projects/${pid}/lab/runs/${b.dataset.run}`);
        result = j.result;
        draw();
        $("#lab-out")?.scrollIntoView({ block: "start", behavior: "smooth" });
      } catch (err) { toast(err.message, true); }
    }));
    $("#lab-form").onsubmit = (e) => { e.preventDefault(); run(); };
    bindResult();
  }

  async function run() {
    if (busy) return;
    readForm();
    if (!picked.size) return toast("비교할 모델을 하나 이상 고르세요.", true);
    const body = { feature, profiles: [...picked], section: feature === "review" ? form.reviewSection : form.section,
      question: form.question, level: form.level, note: form.note };
    if (feature === "qa" && body.question.length < 2) return toast("질문을 넣으세요.", true);
    busy = true;
    $("#lab-run").disabled = true;
    try {
      await followRun((await api.post(`/projects/${pid}/lab/run`, body)).job);
    } catch (err) {
      toast(err.message, true);
      busy = false;
      if (!stopped) draw();
    }
  }

  // 시험은 작업으로 돈다 — 화면을 떠났다 돌아오거나(진행 중) 도우미의 [결과 보기](?job=번호)로 열어도 이어서 보인다
  async function followRun(job) {
    busy = true;
    if ($("#lab-run")) $("#lab-run").disabled = true;
    try {
      const show = (j) => { const el = $("#lab-job"); if (el) mount(el, html`<div class="job" style="margin-top:12px"><div class="msg">${j.message}</div>${progressBar(j.progress)}</div>`); };
      const ended = job.status === "done" || job.status === "failed";
      if (!ended) show(job);
      const final = ended ? job : await waitJob(job.id, (j) => (stopped ? false : show(j)), 900);
      if (stopped) return;
      if (final.status !== "done") { toast(final.message, true); return; }
      if (final.meta?.feature && FEATURE_HINT[final.meta.feature]) feature = final.meta.feature;
      result = final.result;
      info = await api.get(`/projects/${pid}/lab`);
      if (!ended) toast(final.message);
    } catch (err) { toast(err.message, true); } finally {
      busy = false;
      if (!stopped) { draw(); if (result) $("#lab-out")?.scrollIntoView({ block: "start", behavior: "smooth" }); }
    }
  }

  draw();
  const runId = Number(query.get("job"));
  if (runId) {
    setUrl(`/p/${pid}/lab`);
    api.get(`/projects/${pid}/lab/runs/${runId}`).then(followRun).catch((err) => toast(err.message, true));
  } else {
    jobs.fresh().then(() => { const [j] = jobs.activeOf(pid, "lab"); if (j && !stopped && !busy) followRun(j); });
  }
  return () => { stopped = true; };
}
