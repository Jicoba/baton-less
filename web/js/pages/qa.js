// ⑥ 질의응답(후임자): 전임자 자료와 인수인계서를 근거로 답한다. 답의 [E1] 을 누르면 근거 원문이 보인다
// 질문은 작업으로 돈다(background) — 다른 화면으로 옮겨도 답이 기록에 남고, 돌아오면 '답하는 중' 을 이어 보여 준다.
import { api } from "../api.js";
import { aiLock, aiOptions, aiSelect, answerBy, answerHtml, bindAiSelect, capabilities, previewNotice, searchSummary, showSource } from "../ai.js";
import { featurePreview } from "../explain.js";
import * as jobs from "../jobs.js";
import { $, $$, dayLabel, docIcon, fmtDate, html, modal, mount, progressBar, toast, pageChip } from "../ui.js";

const DEMO_EXAMPLES = ["11월에 할 일은 무엇인가요?", "대강당 대관은 언제까지 확정해야 하나요?", "성과보고는 누구에게 언제까지 내나요?",
  "강사료 단가는 얼마인가요?", "위탁운영사 담당자 연락처는?", "'가온배움' 계정 오류는 누구에게 문의하나요?"];
const EXAMPLES = ["이번 달에 할 일은 무엇인가요?", "지금 진행 중인 현안은?", "협의할 사람과 연락처는?", "꼭 챙길 점은 무엇인가요?"];
const PAGE = 30;  // 한 번에 읽는 기록 수(더 오래된 기록은 '이전 기록 더 보기')


export async function render(main, { project, query }) {
  const pid = project.id;
  const [opts, history, caps] = await Promise.all([aiOptions(true), api.get(`/projects/${pid}/qa`), capabilities()]);
  let items = history;
  let more = history.length >= PAGE;  // 더 오래된 기록이 있을 수 있다
  let busy = false;
  let stopped = false;
  const pending = new Map();  // 작업 번호 → 답하는 중인 질문(이 화면에서 물었든 도우미에서 물었든)

  mount(main, html`
    <div class="page-head">
      <div>${pageChip("qa")}<h1>질의응답</h1>
        <p class="sub">후임자가 묻는 말에 전임자 자료와 인수인계서(게시했으면 게시한 버전)를 근거로 답합니다. 의미 검색과 키워드 검색으로 함께 찾고, 질문 낱말이 자료에 그대로 없어도 AI 가 뜻으로 판단합니다. 자료에 없으면 없다고 답합니다.</p></div>
      <div class="actions"><button type="button" class="btn sm" id="qa-tidy" title="오래된 질문 기록을 지웁니다">기록 정리</button></div>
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
            <button class="btn primary" id="qa-ask" data-result="자료에서 근거를 찾아 답하고, 답 문장마다 [E1] 같은 근거 번호가 붙습니다 — 누르면 원문">묻기</button>
          </div>
        </form>
      </div>
    </div>`);

  // 한 번의 묻고 답하기: 질문 말풍선 + 답 카드(근거는 문서 카드로)
  function card(a, i) {
    const b = answerBy(a);
    const by = html`<span class="badge ${b.tone}" title="${b.title || ""}">${b.text}</span>`;
    const how = searchSummary(a.trace);
    const ext = (c) => ((c.rel_path || "").split(".").pop() || "").toLowerCase();
    return html`<article class="qa-card" data-i="${i}">
      <div class="qa-bubble">${a.question}</div>
      <div class="card qa-answer">
        <div class="qa-a">${answerHtml(a.answer, a.citations || [])}</div>
        ${a.unverified?.length ? html`<div class="notice warn small" style="margin-top:10px"><b>검증 필요</b> — 근거에서 확인되지 않는 값: ${a.unverified.join(", ")}. 근거 원문과 대조하세요.</div>` : ""}
        ${a.notice ? html`<div class="tiny muted" style="margin-top:6px">${a.notice}</div>` : ""}
        ${how ? html`<div class="tiny faint qa-trace">${how}</div>` : ""}
        ${(a.citations || []).length ? html`<div class="qa-evidence"><div class="side-group-label">근거 <span class="n">${a.citations.length}</span></div>
          <div class="qa-cites">${a.citations.map((c, k) => html`<button type="button" class="qa-cite" data-cite="${k}" title="${c.quote || ""}">
            ${c.kind === "handover" ? html`<span class="doc-ico fmt-txt" aria-hidden="true">인수</span>` : docIcon(ext(c))}
            <span class="qa-cite-t"><b>${c.eid}</b> ${c.kind === "handover" ? "인수인계서" : (c.rel_path || c.label).split("/").pop()}<span class="faint"> ${c.kind === "handover" ? c.label.replace("인수인계서 · ", "") : c.label}</span></span></button>`)}</div></div>` : ""}
        <div class="row tiny muted qa-foot">${by}<span>${a.basis ? `근거: ${a.basis}` : ""}</span>
          ${a.found === false ? html`<span class="badge warn">자료에서 못 찾음</span>` : ""}
          <span class="spacer"></span><span>${fmtDate(a.created_at)}</span>
          ${a.id ? html`<button class="btn ghost sm ${a.feedback === "up" ? "on" : ""}" data-fb="up" title="도움이 됐어요">도움됨</button>
            <button class="btn ghost sm ${a.feedback === "down" ? "on" : ""}" data-fb="down" title="틀렸거나 부족해요">아님</button>` : ""}
          ${a.id && (a.found === false || a.feedback === "down") ? html`<button class="btn sm" data-ask="1" title="자료로 답을 얻지 못한 질문을 전임자 질문함에 넣습니다">전임자에게 묻기</button>` : ""}
          ${a.id ? html`<button class="btn ghost sm" data-del="1" title="이 질문과 답을 기록에서 지웁니다">지우기</button>` : ""}</div>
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
    // 날이 바뀌는 곳에 날짜 줄을 넣는다(기록이 쌓여도 언제 물은 것인지 바로 보이게)
    let lastDay = "";
    const dated = (a, i) => {
      const d = dayLabel(a.created_at);
      const line = d !== lastDay ? html`<div class="qa-day" role="separator"><span>${d}</span></div>` : "";
      lastDay = d;
      return html`${line}${card(a, i)}`;
    };
    mount($("#qa-list"), items.length || wait.length
      ? html`${more ? html`<button type="button" class="btn ghost sm qa-older" id="qa-older">이전 기록 더 보기</button>` : ""}
        ${items.map((a, i) => [a, i]).reverse().map(([a, i]) => dated(a, i))}${wait.map(waiting)}`
      : html`<div class="card qa-empty"><b>무엇이든 물어보세요</b><p class="small muted">전임자 자료와 인수인계서에서 근거를 찾아 답합니다. 자료에 없으면 없다고 답합니다.</p>
          <div class="chips qa-examples">${examples.map((e) => html`<button type="button" class="chip" data-ex="${e}">${e}</button>`)}</div>
          <div class="qa-empty-fx">${featurePreview("qa", { caption: false })}</div></div>`);
    $$("[data-ex]").forEach((b) => (b.onclick = () => { $("#qa-q").value = b.dataset.ex; ask(); }));
    const older = $("#qa-older");
    if (older) older.onclick = () => loadOlder(older);
    $$(".qa-card[data-i]").forEach((el) => {  // 답하는 중인 질문(data-job)은 아직 기록이 없다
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
      $$("[data-del]", el).forEach((b) => (b.onclick = async () => {
        if (!confirm("이 질문과 답을 기록에서 지울까요? 되돌릴 수 없습니다.")) return;
        try {
          await api.del(`/qa/${a.id}`);
          items = items.filter((x) => x.id !== a.id);
          draw();
        } catch (err) { toast(err.message, true); }
      }));
      $$("[data-fb]", el).forEach((b) => (b.onclick = async () => {
        const v = a.feedback === b.dataset.fb ? "" : b.dataset.fb;
        try { await api.post(`/qa/${a.id}/feedback`, { value: v }); a.feedback = v; draw(); } catch (err) { toast(err.message, true); }
      }));
    });
    if (toEnd) window.scrollTo(0, document.documentElement.scrollHeight);
  }

  // 이전 기록 더 보기: 지금 보이는 가장 오래된 기록보다 앞의 것을 위에 붙인다(보던 자리는 그대로)
  async function loadOlder(btn) {
    const oldest = items[items.length - 1];
    if (!oldest) return;
    btn.disabled = true;
    try {
      const page = await api.get(`/projects/${pid}/qa?before=${oldest.id}&limit=${PAGE}`);
      more = page.length >= PAGE;
      const keep = document.documentElement.scrollHeight - window.scrollY;
      items = [...items, ...page];
      draw();
      window.scrollTo(0, document.documentElement.scrollHeight - keep);
    } catch (err) { toast(err.message, true); btn.disabled = false; }
  }

  // 기록 정리: 오래된 기록만 · 모두. 지운 기록은 되돌릴 수 없고, 전임자 질문함에 넣은 질문은 남는다
  async function tidy() {
    let st;
    try { st = await api.get(`/projects/${pid}/qa/stats`); } catch (err) { return toast(err.message, true); }
    modal("질문 기록 정리", (body, close) => {
      mount(body, html`<p class="small">이 프로젝트의 질문 기록 <b>${st.total}</b>개. 지운 기록은 되돌릴 수 없습니다.
          전임자 질문함에 넣은 질문과 인수인계서·업무매뉴얼은 그대로 남습니다.</p>
        <div class="stack" style="gap:8px;margin-top:12px">
          <button type="button" class="btn" data-clear="${st.older_days}" ${st.older ? "" : "disabled"}>${st.older_days}일 지난 기록 지우기 (${st.older}개)</button>
          <button type="button" class="btn danger" data-clear="all" ${st.total ? "" : "disabled"}>모두 지우기 (${st.total}개)</button>
          <button type="button" class="btn ghost" data-close="1">닫기</button>
        </div>`);
      $("[data-close]", body).onclick = close;
      $$("[data-clear]", body).forEach((b) => (b.onclick = async () => {
        const all = b.dataset.clear === "all";
        if (all && !confirm(`질문 기록 ${st.total}개를 모두 지울까요?`)) return;
        try {
          const r = await api.del(`/projects/${pid}/qa${all ? "" : `?older_than_days=${b.dataset.clear}`}`);
          close();
          toast(`질문 기록 ${r.deleted}개를 지웠습니다.`);
          items = await api.get(`/projects/${pid}/qa?limit=${PAGE}`);
          more = items.length >= PAGE;
          draw({ toEnd: true });
        } catch (err) { toast(err.message, true); }
      }));
    });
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
    try { items = mergeNew(await api.get(`/projects/${pid}/qa?limit=${PAGE}`)); } catch { /* 다음에 다시 읽는다 */ }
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

  // 새로 받은 최근 기록 + '더 보기'로 읽어 둔 오래된 기록(겹치는 것은 새로 받은 쪽)
  function mergeNew(fresh) {
    const ids = new Set(fresh.map((a) => a.id));
    const floor = fresh.length ? fresh[fresh.length - 1].id : Infinity;
    return [...fresh, ...items.filter((a) => !ids.has(a.id) && a.id < floor)];
  }

  $("#qa-tidy").onclick = tidy;
  $("#qa-form").onsubmit = (e) => { e.preventDefault(); ask(); };
  bindAiSelect($("#qa-ai"), opts, "qa");
  $("#qa-q").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(); } };
  draw({ toEnd: items.length > 0 });
  const asked = query?.get?.("q");  // 다른 화면(작성 규칙)이 넘긴 질문 — 묻기 전에 고칠 수 있게 칸에만 넣는다
  if (asked) $("#qa-q").value = asked.slice(0, 1000);
  $("#qa-q").focus({ preventScroll: true });
  jobs.fresh().then(onJobs);  // 떠나 있는 사이에 물어 둔 질문이 아직 답하는 중이면 이어 보인다
  return () => {
    stopped = true;
    window.removeEventListener(jobs.JOBS_EVENT, onJobs);
    window.removeEventListener(jobs.JOB_STARTED, onStarted);
    window.removeEventListener(jobs.JOB_ENDED, onEnded);
  };
}
