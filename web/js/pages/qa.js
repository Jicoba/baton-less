// ⑥ 질의응답(후임자): 전임자 자료와 인수인계서를 근거로 답한다. 답의 [E1] 을 누르면 근거 원문이 보인다
// 질문은 작업으로 돈다(background) — 다른 화면으로 옮겨도 답이 기록에 남고, 돌아오면 '답하는 중' 을 이어 보여 준다.
import { api } from "../api.js";
import { aiLock, aiOptions, aiSelect, answerHtml, capabilities, previewNotice, showSource } from "../ai.js";
import * as jobs from "../jobs.js";
import { $, $$, docIcon, fmtDate, html, mount, progressBar, toast, pageChip } from "../ui.js";

const DEMO_EXAMPLES = ["11월에 할 일은 무엇인가요?", "대강당 대관은 언제까지 확정해야 하나요?", "성과보고는 누구에게 언제까지 내나요?",
  "강사료 단가는 얼마인가요?", "위탁운영사 담당자 연락처는?", "'가온배움' 계정 오류는 누구에게 문의하나요?"];
const EXAMPLES = ["이번 달에 할 일은 무엇인가요?", "지금 진행 중인 현안은?", "협의할 사람과 연락처는?", "꼭 챙길 점은 무엇인가요?"];

export async function render(main, { project }) {
  const pid = project.id;
  const [opts, history, caps] = await Promise.all([aiOptions(true), api.get(`/projects/${pid}/qa`), capabilities()]);
  let items = history;
  let busy = false;
  let stopped = false;
  const pending = new Map();  // 작업 번호 → 답하는 중인 질문(이 화면에서 물었든 도우미에서 물었든)

  mount(main, html`
    <div class="page-head">
      <div>${pageChip("qa")}<h1>질의응답</h1>
        <p class="sub">후임자가 묻는 말에 전임자 자료와 인수인계서(게시했으면 게시한 판)를 근거로 답합니다. 자료에 없으면 없다고 답합니다.</p></div>
    </div>
    ${previewNotice(project)}
    ${caps.features.qa.available ? "" : html`<div style="margin-bottom:16px">${aiLock(caps, "qa")}</div>`}
    <div class="qa-shell">
      <div id="qa-list" class="qa-list"></div>
      <div class="qa-composer card">
        <form id="qa-form" class="stack" style="gap:8px">
          <textarea class="input" id="qa-q" rows="2" maxlength="1000" placeholder="예: ${project.is_demo ? DEMO_EXAMPLES[1] : EXAMPLES[0]}" aria-label="질문"></textarea>
          <div class="row">
            <div style="flex:1 1 200px;min-width:0;max-width:340px">${aiSelect("qa-ai", opts, "", "qa")}</div>
            <span class="tiny faint">Enter 로 묻기 · Shift+Enter 로 줄 바꿈</span>
            <span class="spacer"></span>
            <button class="btn primary" id="qa-ask">묻기</button>
          </div>
        </form>
      </div>
    </div>`);

  // 한 번의 묻고 답하기: 질문 말풍선 + 답 카드(근거는 문서 카드로)
  function card(a, i) {
    const by = a.mode === "llm" ? html`<span class="badge info" title="${a.model}">AI 답 · ${a.model_label}</span>`
      : a.mode === "skip" ? html`<span class="badge muted" title="질문의 핵심 낱말이 자료에 없으면 AI 를 부르지 않습니다(지어낸 답을 막음)">AI 호출 안 함 — 자료에 없음 · ${a.model_label}</span>`
      : a.mode === "fallback" ? html`<span class="badge warn" title="${a.model}">AI 답 못 받음 → 근거 문장 발췌 · ${a.model_label}</span>`
      : html`<span class="badge muted">근거 문장 발췌(AI 없이)</span>`;
    const ext = (c) => ((c.rel_path || "").split(".").pop() || "").toLowerCase();
    return html`<article class="qa-card" data-i="${i}">
      <div class="qa-bubble">${a.question}</div>
      <div class="card qa-answer">
        <div class="qa-a">${answerHtml(a.answer, a.citations || [])}</div>
        ${a.unverified?.length ? html`<div class="notice warn small" style="margin-top:10px"><b>검증 필요</b> — 근거에서 확인되지 않는 값: ${a.unverified.join(", ")}. 근거 원문과 대조하세요.</div>` : ""}
        ${a.notice ? html`<div class="tiny muted" style="margin-top:6px">${a.notice}</div>` : ""}
        ${(a.citations || []).length ? html`<div class="qa-evidence"><div class="side-group-label">근거 <span class="n">${a.citations.length}</span></div>
          <div class="qa-cites">${a.citations.map((c, k) => html`<button type="button" class="qa-cite" data-cite="${k}" title="${c.quote || ""}">
            ${c.kind === "handover" ? html`<span class="doc-ico fmt-txt" aria-hidden="true">인수</span>` : docIcon(ext(c))}
            <span class="qa-cite-t"><b>${c.eid}</b> ${c.kind === "handover" ? "인수인계서" : (c.rel_path || c.label).split("/").pop()}<span class="faint"> ${c.kind === "handover" ? c.label.replace("인수인계서 · ", "") : c.label}</span></span></button>`)}</div></div>` : ""}
        <div class="row tiny muted qa-foot">${by}<span>${a.basis ? `근거: ${a.basis}` : ""}</span>
          ${a.found === false ? html`<span class="badge warn">자료에서 못 찾음</span>` : ""}
          <span class="spacer"></span><span>${fmtDate(a.created_at)}</span>
          ${a.id ? html`<button class="btn ghost sm ${a.feedback === "up" ? "on" : ""}" data-fb="up" title="도움이 됐어요">도움됨</button>
            <button class="btn ghost sm ${a.feedback === "down" ? "on" : ""}" data-fb="down" title="틀렸거나 부족해요">아님</button>` : ""}
          ${a.id && (a.found === false || a.feedback === "down") ? html`<button class="btn sm" data-ask="1" title="자료로 답을 얻지 못한 질문을 전임자 질문함에 넣습니다">전임자에게 묻기</button>` : ""}</div>
      </div>
    </article>`;
  }

  // 답하는 중인 질문: 질문 말풍선 + 진행(작업 메시지)
  function waiting(j) {
    return html`<article class="qa-card" data-job="${j.id}">
      <div class="qa-bubble">${j.meta?.question || ""}</div>
      <div class="card qa-answer"><div class="small muted" data-msg>${j.message}</div>${progressBar(j.progress)}
        <div class="tiny faint qa-foot">다른 화면으로 옮겨도 계속 답합니다. 끝나면 이 기록과 오른쪽 아래 도우미에 남습니다.</div></div>
    </article>`;
  }

  // 오래된 것부터 위에서 아래로(새 답이 입력 칸 바로 위에 온다)
  function draw({ toEnd = false } = {}) {
    if (stopped || !$("#qa-list")) return;
    const examples = project.is_demo ? DEMO_EXAMPLES : EXAMPLES;
    const wait = [...pending.values()].sort((a, b) => a.id - b.id);
    mount($("#qa-list"), items.length || wait.length
      ? html`${items.map((a, i) => [a, i]).reverse().map(([a, i]) => card(a, i))}${wait.map(waiting)}`
      : html`<div class="card qa-empty"><b>무엇이든 물어보세요</b><p class="small muted">전임자 자료와 인수인계서에서 근거를 찾아 답합니다. 자료에 없으면 없다고 답합니다.</p>
          <div class="chips qa-examples">${examples.map((e) => html`<button type="button" class="chip" data-ex="${e}">${e}</button>`)}</div></div>`);
    $$("[data-ex]").forEach((b) => (b.onclick = () => { $("#qa-q").value = b.dataset.ex; ask(); }));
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
    if (toEnd) window.scrollTo(0, document.documentElement.scrollHeight);
  }

  // 답하는 중인 질문을 지켜본다 — 끝나면 기록을 다시 읽는다(답은 서버가 기록에 남겼다)
  function follow(j) {
    if (stopped || pending.has(j.id)) return;
    pending.set(j.id, j);
    draw({ toEnd: true });
  }
  async function settle(j) {
    if (stopped || !pending.delete(j.id)) return;
    if (j.status === "failed") toast(`답하지 못했습니다: ${j.message}`, true);
    try { items = await api.get(`/projects/${pid}/qa`); } catch { /* 다음에 다시 읽는다 */ }
    draw({ toEnd: true });
  }
  const onJobs = () => {
    for (const j of jobs.list()) {
      if (j.project_id !== pid || j.kind !== "qa") continue;
      if (!jobs.isActive(j)) { if (pending.has(j.id)) settle(j); continue; }
      if (!pending.has(j.id)) { follow(j); continue; }
      pending.set(j.id, j);  // 진행 글만 고친다(입력 칸·스크롤을 흔들지 않게)
      const el = $(`[data-job="${j.id}"]`);
      if (!el) continue;
      $("[data-msg]", el).textContent = j.message;
      const bar = $(".progress > span", el);
      if (bar) bar.style.width = `${Math.round((j.progress || 0) * 100)}%`;
    }
  };
  const onStarted = (e) => { if (e.detail.project_id === pid && e.detail.kind === "qa") follow(e.detail); };
  const onEnded = (e) => { if (e.detail.project_id === pid && e.detail.kind === "qa") settle(e.detail); };
  window.addEventListener(jobs.JOBS_EVENT, onJobs);
  window.addEventListener(jobs.JOB_STARTED, onStarted);
  window.addEventListener(jobs.JOB_ENDED, onEnded);

  async function ask() {
    const q = $("#qa-q").value.trim();
    if (q.length < 2 || busy) return;
    busy = true;
    const btn = $("#qa-ask");
    btn.disabled = true;
    try {
      // 작업으로 묻는다 — '답하는 중' 은 작업 알림(JOB_STARTED)으로 붙고, 그사이 다른 질문도 할 수 있다
      await api.post(`/projects/${pid}/qa`, { question: q, profile: $("#qa-ai").value || null, background: true });
      $("#qa-q").value = "";
    } catch (err) { toast(err.message, true); } finally {
      busy = false;
      btn.disabled = false;
    }
  }

  $("#qa-form").onsubmit = (e) => { e.preventDefault(); ask(); };
  $("#qa-q").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(); } };
  draw({ toEnd: items.length > 0 });
  $("#qa-q").focus({ preventScroll: true });
  jobs.fresh().then(onJobs);  // 떠나 있는 사이에 물어 둔 질문이 아직 답하는 중이면 이어 보인다
  return () => {
    stopped = true;
    window.removeEventListener(jobs.JOBS_EVENT, onJobs);
    window.removeEventListener(jobs.JOB_STARTED, onStarted);
    window.removeEventListener(jobs.JOB_ENDED, onEnded);
  };
}
