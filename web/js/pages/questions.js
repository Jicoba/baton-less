// 전임자 질문함: 초안의 빈 곳(누락·충돌·불확실·연락처)과 후임자가 자료에서 답을 못 얻은 질문을 전임자에게 묻고,
//   답을 인수인계서에 반영한다(출처: 전임자 답변). 반영하지 않은 답도 후임자 질의응답의 근거로 쓰인다.
//   왼쪽 목록에서 고른 질문 하나만 오른쪽에 펼친다.
import { api } from "../api.js";
import { reviewer, setReviewer } from "../ai.js";
import { $, $$, fmtDate, html, mount, toast, pageChip } from "../ui.js";

const KIND = { missing: "muted", conflict: "warn", uncertain: "warn", contact: "info", fixed: "ready", qa: "ok", ask: "ok" };
const TABS = [["open", "답 기다림"], ["answered", "답함"], ["applied", "반영함"], ["dismissed", "묻지 않음"]];
const STATUS = Object.fromEntries(TABS);
const pressed = (on) => (on ? "true" : "false");
const isNarrow = () => matchMedia("(max-width: 734px)").matches;  // 목록이 답 칸 위로 올라가는 폭(style.css .q-work)

export async function render(main, { project, refreshNav, saved, keepView }) {
  const pid = project.id;
  let data = null;
  let tab = saved?.tab || "open";  // 뒤로 오면 보던 묶음·질문
  let who = "all";  // all | successor(후임자가 물은 것) | draft(초안 확인용)
  let selected = saved?.selected ?? null;  // 오른쪽에 펼친 질문 번호
  keepView?.(() => ({ tab, selected }));
  let askDraft = "";  // 질문 넣기 칸에 쓰던 글
  const drafts = new Map();  // 질문 번호 → 쓰던 답(다른 질문을 봐도 남는다)

  // 머리말·안내는 한 번만 그린다(안내를 펼친 채 탭을 바꿀 수 있게)
  mount(main, html`
    <div class="page-head">
      <div>${pageChip("questions")}<h1>전임자 질문함</h1>
        <p class="sub">초안에서 자료로 채우지 못한 곳(누락·충돌·불확실)과 후임자가 자료에서 답을 얻지 못한 질문을 모았습니다.
          전임자가 답하면 인수인계서에 반영하고(출처: 전임자 답변), 후임자 질의응답도 그 답을 근거로 씁니다.</p></div>
    </div>
    <details class="notice small q-notice">
      <summary>전임자에게 자동으로 전달되지는 않습니다 — 전하는 방법</summary>
      이 질문함은 이 프로그램 안에만 저장됩니다. 같은 PC·같은 망을 함께 쓰면 전임자가 여기서 바로 봅니다.
      파일(.baton.zip)로 옮겨 따로 쓰고 있다면 <b>자동으로 전달되지 않으니</b> [질문 복사]로 메일·메신저에 붙여 보내고, 받은 답을 그 칸에 적어 [답 저장]을 누르세요.
    </details>
    <div id="q-body"></div>`);

  async function load() {
    data = await api.get(`/projects/${pid}/questions`);
    draw();
  }

  const shown = () => data.questions.filter((q) => q.status === tab && (who === "all" || (who === "successor") === (q.source === "successor")));

  function draw() {
    const inTab = data.questions.filter((q) => q.status === tab);
    const mine = inTab.filter((q) => q.source === "successor").length;
    const list = shown();
    if (!list.some((q) => q.id === selected)) selected = list[0]?.id ?? null;
    const same = {};  // 글이 같은 질문(충돌·불확실)은 목록에서 맥락으로 구분한다
    list.forEach((q) => { same[q.question] = (same[q.question] || 0) + 1; });
    mount($("#q-body"), html`
      <div class="row q-tools">
        <div class="tabs" id="q-tabs">${TABS.map(([k, l]) => html`<button class="${tab === k ? "on" : ""}" data-tab="${k}" aria-pressed="${pressed(tab === k)}">${l} ${data.counts[k] || 0}</button>`)}</div>
        <div class="tabs" id="q-who">${[["all", `전체 ${inTab.length}`], ["successor", `후임자가 물은 것 ${mine}`], ["draft", `초안 확인용 ${inTab.length - mine}`]].map(([k, l]) => html`<button class="${who === k ? "on" : ""}" data-who="${k}" aria-pressed="${pressed(who === k)}">${l}</button>`)}</div>
        <button type="button" class="btn sm" id="q-copy" title="답을 기다리는 질문을 복사합니다(후임자가 물은 것이 있으면 그것만)">질문 복사</button>
      </div>
      <div class="q-work">
        <div class="q-side">
          <div class="q-list" id="q-list">${list.map((q) => row(q, same[q.question] > 1 && q.context ? q.context : q.question))}</div>
          <form id="ask-form" class="q-ask">
            <label class="tiny muted" for="ask-q">후임자가 묻는 칸 — 전임자에게 직접 물을 것</label>
            <div class="q-ask-row">
              <input class="input" id="ask-q" maxlength="1000" value="${askDraft}" placeholder="예: 위탁운영사 정산 서류는 어디에 있나요?">
              <button class="btn sm">질문함에 넣기</button>
            </div>
          </form>
        </div>
        <div class="card q-card q-detail" id="q-detail"></div>
      </div>`);
    bind();
    drawDetail();
  }

  function row(q, line) {
    const on = q.id === selected;
    return html`<button type="button" class="q-row ${on ? "on" : ""} ${(drafts.get(q.id) || "").trim() ? "has-draft" : ""}" data-q="${q.id}" aria-current="${pressed(on)}" title="${q.question}${q.context ? ` — ${q.context}` : ""}">
      <span class="badge ${KIND[q.kind] || "muted"}">${q.kind_label}</span>
      <span class="clip">${line}</span>
      <span class="tiny q-draft">쓰는 중</span>
      <span class="q-dot ${q.status}" role="img" aria-label="${STATUS[q.status] || q.status}" title="${STATUS[q.status] || q.status}"></span>
    </button>`;
  }

  // 고른 질문 하나만 그린다. 쓰던 답은 drafts 에 있어 다시 고르면 돌아온다
  function drawDetail() {
    const box = $("#q-detail");
    const list = shown();
    const q = list.find((x) => x.id === selected);
    if (!q) return mount(box, html`<div class="empty">${tab === "open" ? "답을 기다리는 질문이 없습니다." : "해당하는 질문이 없습니다."}</div>`);
    const next = html`<button type="button" class="btn sm" id="q-next" ${list.length > 1 ? "" : "disabled"}>다음 질문 →</button>`;
    const who = html`<span class="q-name"><label class="tiny muted" for="q-name">답하는 사람</label>
      <input class="input" id="q-name" value="${reviewer()}" placeholder="이름"></span>`;
    mount(box, html`
      <div class="row small q-head">
        <span class="badge ${KIND[q.kind] || "muted"}">${q.kind_label}</span>
        ${q.source === "successor" ? html`<span class="badge outline">후임자${q.asked_by ? ` · ${q.asked_by}` : ""}</span>` : ""}
        <span class="spacer"></span><span class="tiny faint">${list.indexOf(q) + 1} / ${list.length} · ${fmtDate(q.created_at)}</span>
      </div>
      <div class="qa-q">Q. ${q.question}</div>
      ${q.context ? html`<div class="q-context small muted">${q.context}</div>` : ""}
      ${q.status === "open" ? html`
        <div class="q-answer-head"><label class="tiny muted" for="q-answer">전임자 답</label>${who}</div>
        <textarea class="input" id="q-answer" rows="6" data-answer="${q.id}" placeholder="전임자 답(자료에 없는 사실·노하우)">${drafts.get(q.id) ?? q.answer ?? ""}</textarea>
        <div class="row q-foot">
          <button class="btn ghost sm" data-dismiss="${q.id}" title="이 질문은 묻지 않습니다">묻지 않음</button>
          <span class="spacer"></span>
          <button class="btn sm" data-save="${q.id}">답 저장</button>
          <button class="btn primary sm" data-save-apply="${q.id}">답하고 인수인계서에 반영</button>
          ${next}
        </div>` : html`
        ${q.answer ? html`<div class="qa-a">A. ${q.answer}</div>` : ""}
        ${q.answered_by || q.answered_at ? html`<div class="row tiny muted q-by">${q.answered_by ? html`<span>${q.answered_by}</span>` : ""}
          ${q.answered_at ? html`<span>${fmtDate(q.answered_at)}</span>` : ""}</div>` : ""}
        <div class="row q-foot">${q.status === "answered" ? who : ""}<span class="spacer"></span>
          ${q.status === "answered" ? html`<button class="btn primary sm" data-apply="${q.id}">인수인계서에 반영</button>` : ""}
          ${q.status === "applied" ? html`<a class="btn ghost sm" href="/p/${pid}/handover">인수인계서에서 보기 →</a>` : ""}
          ${next}</div>`}`);
    bindDetail(q, box);
  }

  // 목록을 다시 그리지 않고 고른 줄만 바꾼다(목록 스크롤이 그대로 남는다)
  function pick(id) {
    selected = id;
    $$(".q-row").forEach((r) => {
      const on = Number(r.dataset.q) === id;
      r.classList.toggle("on", on);
      r.setAttribute("aria-current", pressed(on));
    });
    drawDetail();
  }

  // 고른 줄이 목록 안에서 보이게 하고, 좁은 화면이면 아래 답 칸으로 데려간다
  function reveal(focus) {
    const box = $("#q-list");
    const r = $(".q-row.on", box);
    if (r) {
      if (r.offsetTop < box.scrollTop) box.scrollTop = r.offsetTop;
      else if (r.offsetTop + r.offsetHeight > box.scrollTop + box.clientHeight) box.scrollTop = r.offsetTop + r.offsetHeight - box.clientHeight;
    }
    if (isNarrow()) $("#q-detail").scrollIntoView({ block: "start", behavior: "smooth" });
    else if (focus) $("#q-answer")?.focus({ preventScroll: true });
  }

  // 처리한 질문은 이 탭에서 빠지므로 그다음 질문을 이어서 보여 준다
  async function moveOn(id) {
    const list = shown();
    const i = list.findIndex((q) => q.id === id);
    selected = (list[i + 1] || list[i - 1])?.id ?? null;
    await load();
    reveal(true);
  }

  const name = () => ($("#q-name")?.value ?? reviewer()).trim();  // 답 칸이 없는 탭에서는 마지막에 적은 이름

  async function answer(id, alsoApply) {
    const text = ($(`[data-answer="${id}"]`)?.value || "").trim();
    if (!text) return toast("답을 적어 주세요.", true);
    if (alsoApply && project.handover?.published_version && !confirm("이미 게시한 인수인계서입니다. 반영하면 '검토 중'으로 돌아가고, 후임자 화면은 다시 승인·게시할 때까지 그대로입니다.")) return;
    const q = data.questions.find((x) => String(x.id) === String(id));
    try {
      await api.post(`/questions/${id}/answer`, { answer: text, by: name() });
      if (alsoApply) await api.post(`/questions/${id}/apply`, { by: name() });
      toast(!alsoApply ? "답을 저장했습니다. 질의응답 근거로도 쓰입니다."
        : q?.kind === "conflict" ? "답을 반영했습니다. 달력 날짜는 그대로이니 인수인계서에서 항목의 날짜도 고쳐 주세요." : "답을 인수인계서에 반영했습니다(새 버전).");
      drafts.delete(Number(id));
      await moveOn(Number(id));
      refreshNav();
    } catch (err) { toast(err.message, true); }
  }

  function bind() {
    $$("#q-tabs button").forEach((b) => (b.onclick = () => { tab = b.dataset.tab; draw(); }));
    $$("#q-who button").forEach((b) => (b.onclick = () => { who = b.dataset.who; draw(); }));
    $$(".q-row").forEach((b) => (b.onclick = () => { pick(Number(b.dataset.q)); reveal(false); }));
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
    $("#ask-q").oninput = (e) => { askDraft = e.target.value; };
    $("#ask-form").onsubmit = async (e) => {
      e.preventDefault();
      const q = $("#ask-q").value.trim();
      if (q.length < 2) return;
      try {
        const made = await api.post(`/projects/${pid}/questions`, { question: q, asked_by: name() });
        toast("질문함에 넣었습니다. 전임자에게 자동으로 가지는 않습니다.");
        tab = "open";
        if (who === "draft") who = "all";  // 방금 넣은 질문이 걸러지지 않게
        askDraft = "";
        selected = made.id;
        await load();
        reveal(false);
        refreshNav();
      } catch (err) { toast(err.message, true); }
    };
  }

  function bindDetail(q, box) {
    const nameBox = $("#q-name", box);
    if (nameBox) nameBox.onchange = (e) => setReviewer(e.target.value.trim());
    const area = $("#q-answer", box);
    if (area) area.oninput = () => {
      drafts.set(q.id, area.value);
      $(`.q-row[data-q="${q.id}"]`)?.classList.toggle("has-draft", Boolean(area.value.trim()));
    };
    const next = $("#q-next", box);
    if (next) next.onclick = () => {
      const list = shown();
      pick(list[(list.indexOf(q) + 1) % list.length].id);
      reveal(true);
    };
    $$("[data-save]", box).forEach((b) => (b.onclick = () => answer(b.dataset.save, false)));
    $$("[data-save-apply]", box).forEach((b) => (b.onclick = () => answer(b.dataset.saveApply, true)));
    $$("[data-apply]", box).forEach((b) => (b.onclick = async () => {
      try {
        await api.post(`/questions/${b.dataset.apply}/apply`, { by: name() });
        toast("인수인계서에 반영했습니다(새 버전).");
        await moveOn(q.id);
      } catch (err) { toast(err.message, true); }
    }));
    $$("[data-dismiss]", box).forEach((b) => (b.onclick = async () => {
      try {
        await api.post(`/questions/${b.dataset.dismiss}/dismiss`);
        await moveOn(q.id);
        refreshNav();
      } catch (err) { toast(err.message, true); }
    }));
  }

  await load();
}
