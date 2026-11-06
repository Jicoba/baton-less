// ⑥ 질의응답(후임자): 전임자 자료와 인수인계서를 근거로 답한다. 답의 [E1] 을 누르면 근거 원문이 보인다
import { api } from "../api.js";
import { aiLock, aiOptions, aiSelect, capabilities, previewNotice, showSource } from "../ai.js";
import { $, $$, esc, fmtDate, html, mount, raw, toast } from "../ui.js";

const DEMO_EXAMPLES = ["11월에 할 일은 무엇인가요?", "대강당 대관은 언제까지 확정해야 하나요?", "성과보고는 누구에게 언제까지 내나요?",
  "강사료 단가는 얼마인가요?", "위탁운영사 담당자 연락처는?", "'가온배움' 계정 오류는 누구에게 문의하나요?"];
const EXAMPLES = ["이번 달에 할 일은 무엇인가요?", "지금 진행 중인 현안은?", "협의할 사람과 연락처는?", "꼭 챙길 점은 무엇인가요?"];

export async function render(main, { project }) {
  const pid = project.id;
  const [opts, history, caps] = await Promise.all([aiOptions(true), api.get(`/projects/${pid}/qa`), capabilities()]);
  let items = history;
  let busy = false;

  mount(main, html`
    <div class="page-head">
      <div><h1>질의응답</h1>
        <p class="sub">후임자가 묻는 말에 전임자 자료와 인수인계서(게시했으면 게시한 판)를 근거로 답합니다. 자료에 없으면 없다고 답합니다.</p></div>
    </div>
    ${previewNotice(project)}
    ${caps.features.qa.available ? "" : html`<div style="margin-bottom:16px">${aiLock(caps, "qa")}</div>`}
    <div class="card" style="margin-bottom:20px">
      <form id="qa-form" class="stack" style="gap:10px">
        <textarea class="input" id="qa-q" rows="2" maxlength="1000" placeholder="예: ${project.is_demo ? DEMO_EXAMPLES[1] : EXAMPLES[0]}" aria-label="질문"></textarea>
        <div class="row">
          <div style="flex:1 1 240px;min-width:0;max-width:420px">${aiSelect("qa-ai", opts, "", "qa")}</div>
          <span class="spacer"></span>
          <button class="btn primary" id="qa-ask">묻기</button>
        </div>
        <div class="row small"><span class="muted">예시:</span>
          ${(project.is_demo ? DEMO_EXAMPLES : EXAMPLES).map((e) => html`<button type="button" class="chip" data-ex="${e}">${e}</button>`)}</div>
      </form>
    </div>
    <div id="qa-list" class="stack"></div>`);

  function answerHtml(text, cites) {
    // [E1] 을 근거 칩으로 바꾼다(답에 없는 번호는 그대로 둔다)
    const ids = new Set(cites.map((c) => c.eid));
    return raw(esc(text).replace(/\[(E\d+)\]/g, (m, id) => ids.has(id) ? `<button type="button" class="eid" data-eid="${id}">${id}</button>` : m)
      .replace(/\n/g, "<br>"));
  }

  function card(a, i) {
    const by = a.mode === "llm" ? html`<span class="badge info" title="${a.model}">AI 답 · ${a.model_label}</span>`
      : a.mode === "skip" ? html`<span class="badge muted" title="질문의 핵심 낱말이 자료에 없으면 AI 를 부르지 않습니다(지어낸 답을 막음)">AI 호출 안 함 — 자료에 없음 · ${a.model_label}</span>`
      : a.mode === "fallback" ? html`<span class="badge warn" title="${a.model}">AI 답 못 받음 → 근거 문장 발췌 · ${a.model_label}</span>`
      : html`<span class="badge muted">근거 문장 발췌(AI 없이)</span>`;
    return html`<div class="card qa-card" data-i="${i}">
      <div class="qa-q">Q. ${a.question}</div>
      <div class="qa-a">${answerHtml(a.answer, a.citations || [])}</div>
      ${a.unverified?.length ? html`<div class="notice warn small" style="margin-top:8px"><b>검증 필요</b> — 근거에서 확인되지 않는 값: ${a.unverified.join(", ")}. 근거 원문과 대조하세요.</div>` : ""}
      ${a.notice ? html`<div class="tiny muted" style="margin-top:6px">${a.notice}</div>` : ""}
      ${(a.citations || []).length ? html`<div class="qa-cites">${a.citations.map((c, k) => html`<button type="button" class="qa-cite" data-cite="${k}">
        <b>${c.eid}</b> ${c.kind === "handover" ? "인수인계서" : (c.rel_path || c.label).split("/").pop()}<span class="faint"> · ${c.kind === "handover" ? c.label.replace("인수인계서 · ", "") : c.label}</span></button>`)}</div>` : ""}
      <div class="row tiny muted" style="margin-top:8px">${by}<span>${a.basis ? `근거: ${a.basis}` : ""}</span>
        ${a.found === false ? html`<span class="badge warn">자료에서 못 찾음</span>` : ""}
        <span class="spacer"></span><span>${fmtDate(a.created_at)}</span>
        ${a.id ? html`<button class="btn ghost sm ${a.feedback === "up" ? "on" : ""}" data-fb="up" title="도움이 됐어요">도움됨</button>
          <button class="btn ghost sm ${a.feedback === "down" ? "on" : ""}" data-fb="down" title="틀렸거나 부족해요">아님</button>` : ""}
        ${a.id && (a.found === false || a.feedback === "down") ? html`<button class="btn sm" data-ask="1" title="자료로 답을 얻지 못한 질문을 전임자 질문함에 넣습니다">전임자에게 묻기</button>` : ""}</div>
    </div>`;
  }

  function draw() {
    mount($("#qa-list"), items.length ? html`${items.map(card)}` : html`<div class="card empty">아직 질문이 없습니다. 위에서 물어보세요.</div>`);
    $$(".qa-card").forEach((el) => {
      const a = items[Number(el.dataset.i)];
      const byEid = Object.fromEntries((a.citations || []).map((c) => [c.eid, c]));
      $$("[data-eid]", el).forEach((b) => (b.onclick = () => showSource(pid, byEid[b.dataset.eid])));
      $$("[data-cite]", el).forEach((b) => (b.onclick = () => showSource(pid, a.citations[Number(b.dataset.cite)])));
      $$("[data-ask]", el).forEach((b) => (b.onclick = async () => {
        try {
          await api.post(`/qa/${a.id}/ask-predecessor`, { by: "" });
          toast("질문함에 적어 두었습니다. 같은 PC·같은 망이 아니면 전임자에게 자동으로 가지 않으니 [질문함]에서 복사해 보내세요.");
          b.disabled = true;
        } catch (err) { toast(err.message, true); }
      }));
      $$("[data-fb]", el).forEach((b) => (b.onclick = async () => {
        const v = a.feedback === b.dataset.fb ? "" : b.dataset.fb;
        try { await api.post(`/qa/${a.id}/feedback`, { value: v }); a.feedback = v; draw(); } catch (err) { toast(err.message, true); }
      }));
    });
  }

  async function ask() {
    const q = $("#qa-q").value.trim();
    if (q.length < 2 || busy) return;
    busy = true;
    const btn = $("#qa-ask");
    const profile = $("#qa-ai").value || null;
    const o = opts.options.find((x) => x.key === (profile || opts.active));
    btn.disabled = true;
    btn.textContent = o ? `${o.model} 이(가) 답하는 중…` : "답하는 중…";
    try {
      const a = await api.post(`/projects/${pid}/qa`, { question: q, profile });
      items = [a, ...items];
      $("#qa-q").value = "";
      draw();
    } catch (err) { toast(err.message, true); } finally {
      busy = false;
      btn.disabled = false;
      btn.textContent = "묻기";
    }
  }

  $("#qa-form").onsubmit = (e) => { e.preventDefault(); ask(); };
  $("#qa-q").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } };
  $$("[data-ex]").forEach((b) => (b.onclick = () => { $("#qa-q").value = b.dataset.ex; ask(); }));
  draw();
  $("#qa-q").focus();
}
