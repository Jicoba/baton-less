// 전임자 질문함: 초안의 빈 곳(누락·충돌·불확실·연락처)과 후임자가 자료에서 답을 못 얻은 질문을 전임자에게 묻고,
//   답을 인수인계서에 반영한다(출처: 전임자 답변). 반영하지 않은 답도 후임자 질의응답의 근거로 쓰인다.
import { api } from "../api.js";
import { reviewer, setReviewer } from "../ai.js";
import { $, $$, fmtDate, html, mount, toast, pageChip } from "../ui.js";

const KIND = { missing: "muted", conflict: "warn", uncertain: "warn", contact: "info", fixed: "ready", qa: "ok", ask: "ok" };
const TABS = [["open", "답 기다림"], ["answered", "답함"], ["applied", "반영함"], ["dismissed", "묻지 않음"]];

export async function render(main, { project, refreshNav }) {
  const pid = project.id;
  let data = null;
  let tab = "open";
  let who = "all";  // all | successor(후임자가 물은 것) | draft(초안 확인용)

  async function load() {
    data = await api.get(`/projects/${pid}/questions`);
    draw();
  }

  function draw() {
    const inTab = data.questions.filter((q) => q.status === tab);
    const mine = inTab.filter((q) => q.source === "successor").length;
    const list = inTab.filter((q) => who === "all" || (who === "successor") === (q.source === "successor"));
    mount(main, html`
      <div class="page-head">
        <div>${pageChip("questions")}<h1>전임자 질문함</h1>
          <p class="sub">초안에서 자료로 채우지 못한 곳(누락·충돌·불확실)과 후임자가 자료에서 답을 얻지 못한 질문을 모았습니다.
            전임자가 답하면 인수인계서에 반영하고(출처: 전임자 답변), 후임자 질의응답도 그 답을 근거로 씁니다.</p></div>
      </div>
      <div class="notice small" style="margin-bottom:14px">이 질문함은 이 프로그램 안에만 저장됩니다. 같은 PC·같은 망을 함께 쓰면 전임자가 여기서 바로 봅니다.
        파일(.baton.zip)로 옮겨 따로 쓰고 있다면 <b>자동으로 전달되지 않으니</b> [질문 복사]로 메일·메신저에 붙여 보내고, 받은 답을 그 칸에 적어 [답 저장]을 누르세요.</div>
      <div class="row" style="margin-bottom:10px">
        <div class="tabs" id="q-tabs">${TABS.map(([k, l]) => html`<button class="${tab === k ? "on" : ""}" data-tab="${k}">${l} ${data.counts[k] || 0}</button>`)}</div>
        <div class="tabs" id="q-who">${[["all", `전체 ${inTab.length}`], ["successor", `후임자가 물은 것 ${mine}`], ["draft", `초안 확인용 ${inTab.length - mine}`]].map(([k, l]) => html`<button class="${who === k ? "on" : ""}" data-who="${k}">${l}</button>`)}</div>
        <button type="button" class="btn sm" id="q-copy" title="답을 기다리는 질문을 복사합니다(후임자가 물은 것이 있으면 그것만)">질문 복사</button>
        <span class="spacer"></span>
        <label class="small muted" for="q-name">답하는 사람</label>
        <input class="input" id="q-name" value="${reviewer()}" placeholder="이름" style="width:120px;height:32px">
      </div>
      <div class="stack" id="q-list">${list.length ? list.map(card) : html`<div class="card empty">${tab === "open" ? "답을 기다리는 질문이 없습니다." : "해당하는 질문이 없습니다."}</div>`}</div>
      <div class="card" style="margin-top:14px">
        <div class="small muted" style="margin-bottom:8px">후임자가 묻는 칸 — 전임자에게 직접 물을 것을 적어 두세요.</div>
        <form id="ask-form" class="row" style="gap:8px">
          <input class="input" id="ask-q" maxlength="1000" placeholder="예: 위탁운영사 정산 서류는 어디에 있나요?" style="flex:1 1 280px;min-width:0" aria-label="전임자에게 물을 것">
          <button class="btn">질문함에 넣기</button>
        </form>
      </div>`);
    bind();
  }

  function card(q) {
    return html`<div class="card q-card" data-q="${q.id}">
      <div class="row small" style="margin-bottom:6px">
        <span class="badge ${KIND[q.kind] || "muted"}">${q.kind_label}</span>
        ${q.source === "successor" ? html`<span class="badge outline">후임자${q.asked_by ? ` · ${q.asked_by}` : ""}</span>` : ""}
        <span class="spacer"></span><span class="tiny faint">${fmtDate(q.created_at)}</span>
      </div>
      <div class="qa-q">Q. ${q.question}</div>
      ${q.context ? html`<div class="tiny muted" style="margin:4px 0 8px">${q.context}</div>` : ""}
      ${q.status === "open" ? html`
        <textarea class="input" rows="2" data-answer="${q.id}" placeholder="전임자 답(자료에 없는 사실·노하우)">${q.answer || ""}</textarea>
        <div class="row" style="margin-top:8px">
          <button class="btn ghost sm" data-dismiss="${q.id}" title="이 질문은 묻지 않습니다">묻지 않음</button>
          <span class="spacer"></span>
          <button class="btn sm" data-save="${q.id}">답 저장</button>
          <button class="btn primary sm" data-save-apply="${q.id}">답하고 인수인계서에 반영</button>
        </div>` : html`
        ${q.answer ? html`<div class="qa-a">A. ${q.answer}</div>` : ""}
        <div class="row tiny muted" style="margin-top:8px">${q.answered_by ? html`<span>${q.answered_by}</span>` : ""}
          ${q.answered_at ? html`<span>${fmtDate(q.answered_at)}</span>` : ""}<span class="spacer"></span>
          ${q.status === "answered" ? html`<button class="btn primary sm" data-apply="${q.id}">인수인계서에 반영</button>` : ""}
          ${q.status === "applied" ? html`<a class="btn ghost sm" href="#/p/${pid}/handover">인수인계서에서 보기 →</a>` : ""}</div>`}
    </div>`;
  }

  const name = () => ($("#q-name")?.value || "").trim();

  async function answer(id, alsoApply) {
    const text = ($(`[data-answer="${id}"]`)?.value || "").trim();
    if (!text) return toast("답을 적어 주세요.", true);
    if (alsoApply && project.handover?.published_version && !confirm("이미 게시한 인수인계서입니다. 반영하면 '검토 중'으로 돌아가고, 후임자 화면은 다시 승인·게시할 때까지 그대로입니다.")) return;
    const q = data.questions.find((x) => String(x.id) === String(id));
    try {
      await api.post(`/questions/${id}/answer`, { answer: text, by: name() });
      if (alsoApply) await api.post(`/questions/${id}/apply`, { by: name() });
      toast(!alsoApply ? "답을 저장했습니다. 질의응답 근거로도 쓰입니다."
        : q?.kind === "conflict" ? "답을 반영했습니다. 달력 날짜는 그대로이니 인수인계서에서 항목의 날짜도 고쳐 주세요." : "답을 인수인계서에 반영했습니다(새 판).");
      await load();
      refreshNav();
    } catch (err) { toast(err.message, true); }
  }

  function bind() {
    $$("#q-tabs button").forEach((b) => (b.onclick = () => { tab = b.dataset.tab; draw(); }));
    $$("#q-who button").forEach((b) => (b.onclick = () => { who = b.dataset.who; draw(); }));
    $("#q-copy").onclick = async () => {
      const open = data.questions.filter((q) => q.status === "open");
      const asked = open.filter((q) => q.source === "successor");
      const text = (asked.length ? asked : open).map((q, i) => `${i + 1}. ${q.question}`).join("\n");
      if (!text) return toast("답을 기다리는 질문이 없습니다.", true);
      try {
        await navigator.clipboard.writeText(text);
        toast(`질문 ${(asked.length ? asked : open).length}개를 복사했습니다. 메일·메신저에 붙여 넣으세요.`);
      } catch { prompt("아래 글을 복사하세요", text); }  // 내부망 주소(http)에서는 클립보드를 쓸 수 없다
    };
    $("#q-name").onchange = (e) => setReviewer(e.target.value.trim());
    $("#ask-form").onsubmit = async (e) => {
      e.preventDefault();
      const q = $("#ask-q").value.trim();
      if (q.length < 2) return;
      try {
        await api.post(`/projects/${pid}/questions`, { question: q, asked_by: name() });
        toast("질문함에 넣었습니다. 전임자에게 자동으로 가지는 않습니다.");
        tab = "open";
        await load();
        refreshNav();
      } catch (err) { toast(err.message, true); }
    };
    $$("[data-save]").forEach((b) => (b.onclick = () => answer(b.dataset.save, false)));
    $$("[data-save-apply]").forEach((b) => (b.onclick = () => answer(b.dataset.saveApply, true)));
    $$("[data-apply]").forEach((b) => (b.onclick = async () => {
      try {
        await api.post(`/questions/${b.dataset.apply}/apply`, { by: name() });
        toast("인수인계서에 반영했습니다(새 판).");
        await load();
      } catch (err) { toast(err.message, true); }
    }));
    $$("[data-dismiss]").forEach((b) => (b.onclick = async () => {
      try {
        await api.post(`/questions/${b.dataset.dismiss}/dismiss`);
        await load();
        refreshNav();
      } catch (err) { toast(err.message, true); }
    }));
  }

  await load();
}
