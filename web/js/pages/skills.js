// 작성 규칙(스킬): 기관의 문서 작성 규칙을 SKILL.md 한 장으로 적어 두면 AI 기능(초안 · 업무매뉴얼 · 질의응답)이 그 규칙대로 쓴다.
//   규칙은 모든 프로젝트에 쓰인다. 기능(tasks)에 늘 쓰거나, 요청·질문에 낱말(keywords)이 있을 때만 쓴다.
//   AI 가 없어도 '고쳐 쓰기'(개조식 끝맺음 · 날짜 · 연도 · 「」)는 질의응답의 답과 내려받는 문서에 적용된다.
//   [시험해 보기]는 AI 를 부르지 않고 쓰일 규칙 · AI 에게 줄 규칙 글(모델 크기별) · 고쳐 쓴 글을 보여 준다.
import { api } from "../api.js";
import { $, $$, html, icon, modal, mount, pageChip, toast } from "../ui.js";

const SIZES = [["api", "외부 API"], ["server", "LLM 서버(문맥 긴)"], ["server_small", "LLM 서버(문맥 짧은)"], ["local", "이 PC 작은 모델"]];
const SAMPLE_Q = "이 자료로 보고서 초안을 작성해 주세요";
const SAMPLE_TEXT = "2026년 3월 15일까지 '개인정보 보호법' 제29조에 따라 점검합니다.\n교육은 상·하반기 2회 운영합니다. 결과 보고는 2026-12-05 까지입니다.";

export async function render(main, { project, saved, keepView }) {
  const pid = project.id;
  let data = await api.get("/skills");
  let trial = saved?.trial || { task: "qa", query: SAMPLE_Q, size: "local", text: SAMPLE_TEXT };
  let result = null;
  keepView?.(() => ({ trial }));

  const chip = (label, cls = "outline") => html`<span class="badge ${cls}">${label}</span>`;

  function skillCard(s) {
    const when = [...s.tasks.map((t) => data.tasks[t] || t)];
    return html`<div class="card sk-card ${s.enabled ? "" : "off"}" data-slug="${s.slug}">
      <div class="sk-top">
        <div class="sk-name"><b>${s.name}</b> ${chip(s.source === "builtin" ? "기본" : "올린 규칙", s.source === "builtin" ? "muted" : "info")}
          ${s.enabled ? chip("켜짐", "ok") : chip("꺼짐", "muted")}</div>
        <label class="check small"><input type="checkbox" data-on="${s.slug}" ${s.enabled ? "checked" : ""} ${data.can_edit ? "" : "disabled"}>쓰기</label>
      </div>
      ${s.description ? html`<p class="small muted sk-desc">${s.description}</p>` : ""}
      <dl class="sk-meta small">
        <dt>쓰는 때</dt><dd>${when.length ? when.join(" · ") : ""}${when.length && s.keywords.length ? " · " : ""}${s.keywords.length
          ? html`요청에 ${s.keywords.map((k) => html`<span class="sk-kw">${k}</span>`)} 이(가) 있을 때` : when.length ? "" : html`<span class="muted">정하지 않음(쓰이지 않음)</span>`}</dd>
        <dt>고쳐 쓰기</dt><dd>${s.fix.length ? s.fix.map((f) => data.fixes[f] || f).join(" · ") : html`<span class="muted">없음(AI 에게 주는 규칙만)</span>`}</dd>
        <dt>규칙</dt><dd>${s.rules}줄 · ${s.chars.toLocaleString()}글자</dd>
      </dl>
      <div class="row sk-acts">
        <button type="button" class="btn sm" data-open="${s.slug}">${s.source === "user" && data.can_edit ? "보기·고치기" : "보기"}</button>
        <a class="btn ghost sm" href="/api/skills/${encodeURIComponent(s.slug)}/file" download>${icon("doc")}SKILL.md 받기</a>
        ${s.source === "user" && data.can_edit ? html`<button type="button" class="btn ghost sm" data-del="${s.slug}">${icon("trash")}지우기</button>` : ""}
      </div>
    </div>`;
  }

  function trialBox() {
    return html`<div class="card sk-try">
      <div class="card-head"><h2>시험해 보기</h2><span class="tiny muted">AI 를 부르지 않고 미리 봅니다</span></div>
      <div class="sk-try-form">
        <label class="small">기능<select class="select input" id="sk-task">${Object.entries(data.tasks).map(([k, v]) => html`<option value="${k}" ${trial.task === k ? "selected" : ""}>${v}</option>`)}</select></label>
        <label class="small">모델 크기<select class="select input" id="sk-size">${SIZES.map(([k, v]) => html`<option value="${k}" ${trial.size === k ? "selected" : ""}>${v}</option>`)}</select></label>
        <label class="small sk-wide">요청·질문<input class="input" id="sk-query" value="${trial.query}" placeholder="${SAMPLE_Q}"></label>
        <label class="small sk-wide">고쳐 쓸 글(AI 가 쓴 답이나 문서 문장)<textarea class="input" id="sk-text" rows="3">${trial.text}</textarea></label>
      </div>
      <div class="row"><button type="button" class="btn primary sm" id="sk-run">미리 보기</button>
        <a class="btn ghost sm" id="sk-ask" href="/p/${pid}/qa?q=${encodeURIComponent(trial.query || SAMPLE_Q)}">질의응답에서 물어보기 →</a></div>
      <div id="sk-result"></div>
    </div>`;
  }

  function resultView(r) {
    if (!r) return "";
    return html`<div class="sk-res">
      <div class="small"><b>쓰인 규칙</b> ${r.used.length ? r.used.map((s) => chip(s.name, "info")) : html`<span class="muted">없음 — 기능을 '늘 쓰기'로 정하거나 요청에 낱말을 넣어 보세요</span>`}</div>
      ${r.fixed ? html`<div><div class="small"><b>고쳐 쓴 글</b> <span class="tiny muted">AI 없이도 적용</span></div><pre class="sk-pre">${r.fixed}</pre></div>` : ""}
      ${r.prompt ? html`<div><div class="small"><b>AI 에게 줄 규칙 글</b> <span class="tiny muted">${r.prompt.length.toLocaleString()} / ${r.limit.toLocaleString()}글자 — 작은 모델은 규칙 줄과 예시 하나만</span></div><pre class="sk-pre">${r.prompt}</pre></div>` : ""}
    </div>`;
  }

  function draw() {
    mount(main, html`
      <div class="page-head">
        <div>${pageChip("skills")}<h1>작성 규칙</h1>
          <p class="sub">기관의 문서 작성 규칙(개조식 · 「」 표기 · '26. 연도 · 표 구성 등)을 <b>SKILL.md</b> 한 장으로 적어 두면, 인수인계서 초안 · 업무매뉴얼 · 질의응답에서 AI 가 그 규칙대로 씁니다.
            작은 모델에는 규칙 줄과 예시만 짧게 주고, 끝맺음·날짜 같은 표기는 AI 가 없어도 프로그램이 고쳐 씁니다.</p></div>
        <div class="actions">${data.can_edit ? html`<label class="btn sm">${icon("upload")}SKILL.md 올리기<input type="file" id="sk-file" accept=".md,.txt,text/markdown" hidden></label>
          <button type="button" class="btn primary sm" id="sk-new">새 규칙 쓰기</button>` : html`<span class="tiny muted">규칙은 이 PC 에서 연 화면이나 관리자만 바꿀 수 있습니다.</span>`}</div>
      </div>
      <details class="notice small sk-how"><summary>SKILL.md 쓰는 법</summary>
        <p>머리말(--- 사이)에 <code>name</code>(이름)과 <code>description</code>(언제 쓰는 규칙인지)을 적고, 본문에 규칙을 한 줄에 하나씩 <code>- </code>로 적습니다. 덧붙여 정할 수 있는 것:</p>
        <ul><li><code>tasks</code> — 늘 쓰는 기능: ${Object.entries(data.tasks).map(([k, v]) => html`<code>${k}</code> ${v}`).reduce((a, b) => html`${a} · ${b}`)}</li>
          <li><code>keywords</code> — 요청·질문에 이 낱말이 있을 때만 씀(예: 보고서, 계획서)</li>
          <li><code>fix</code> — AI 없이 고쳐 쓰기: ${Object.entries(data.fixes).map(([k, v]) => html`<code>${k}</code> ${v}`).reduce((a, b) => html`${a} · ${b}`)}</li>
          <li><code>## 예시</code> 아래 '고치기 전: … / 고친 뒤: …' 한 쌍을 두면 작은 모델이 따라 하기 쉽습니다.</li></ul>
        <p>고쳐 쓰기는 보이는 답과 내려받는 문서에만 적용하고, 저장한 인수인계서는 그대로 둡니다(출처 대조가 원문 문장을 읽도록).</p>
      </details>
      <div class="sk-grid">${data.skills.map(skillCard)}</div>
      ${trialBox()}`);
    mount($("#sk-result"), resultView(result));
    bind();
  }

  async function reload() { data = await api.get("/skills"); draw(); }

  function readTrial() {
    trial = { task: $("#sk-task").value, size: $("#sk-size").value, query: $("#sk-query").value, text: $("#sk-text").value };
    const ask = $("#sk-ask");
    if (ask) ask.href = `/p/${pid}/qa?q=${encodeURIComponent(trial.query || SAMPLE_Q)}`;
  }

  function editor(slug, text, readonly) {
    modal(readonly ? "작성 규칙 보기" : slug ? "작성 규칙 고치기" : "새 작성 규칙", (body, close) => {
      mount(body, html`<div class="stack" style="gap:10px">
        <textarea class="input sk-edit" id="sk-src" rows="18" spellcheck="false" ${readonly ? "readonly" : ""}>${text}</textarea>
        <div id="sk-err"></div>
        <div class="foot"><span class="spacer"></span><button class="btn" id="sk-close">닫기</button>
          ${readonly ? "" : html`<button class="btn primary" id="sk-save">저장</button>`}</div></div>`);
      $("#sk-close", body).onclick = close;
      const save = $("#sk-save", body);
      if (save) save.onclick = async () => {
        try {
          const src = $("#sk-src", body).value;
          const s = slug ? await api.put(`/skills/${encodeURIComponent(slug)}`, { text: src }) : await api.post("/skills", { text: src });
          close();
          toast(`작성 규칙 '${s.name}'을(를) 저장했습니다.`);
          reload();
        } catch (err) { mount($("#sk-err", body), html`<p class="small flag fail">${err.message}</p>`); }
      };
    }, { wide: true });
  }

  function bind() {
    $$("[data-on]").forEach((el) => (el.onchange = async () => {
      try { await api.put(`/skills/${encodeURIComponent(el.dataset.on)}`, { enabled: el.checked }); reload(); } catch (err) { toast(err.message, true); el.checked = !el.checked; }
    }));
    $$("[data-open]").forEach((b) => (b.onclick = async () => {
      const s = await api.get(`/skills/${encodeURIComponent(b.dataset.open)}`);
      editor(s.slug, s.text, s.source === "builtin" || !data.can_edit);
    }));
    $$("[data-del]").forEach((b) => (b.onclick = async () => {
      if (!confirm("이 작성 규칙을 지울까요?")) return;
      try { await api.del(`/skills/${encodeURIComponent(b.dataset.del)}`); toast("지웠습니다."); reload(); } catch (err) { toast(err.message, true); }
    }));
    const nw = $("#sk-new");
    if (nw) nw.onclick = () => editor("", data.template, false);
    const file = $("#sk-file");
    if (file) file.onchange = async (e) => {
      const f = e.target.files[0];
      if (!f) return;
      if (f.size > 100_000) return toast("SKILL.md 가 너무 큽니다.", true);
      try {
        const s = await api.post("/skills", { text: await f.text() });
        toast(`'${s.name}' 규칙을 올렸습니다.`);
        reload();
      } catch (err) { toast(err.message, true); }
    };
    $("#sk-run").onclick = async () => {
      readTrial();
      try {
        result = await api.post("/skills/try", trial);
        mount($("#sk-result"), resultView(result));
      } catch (err) { toast(err.message, true); }
    };
    ["#sk-task", "#sk-size", "#sk-query", "#sk-text"].forEach((id) => ($(id).oninput = readTrial));
  }

  draw();
}
