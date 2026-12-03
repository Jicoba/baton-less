// ④ 인수인계서: 초안 만들기(규칙 · LLM 서버) → 항목 검토·수정(출처 확인) → 승인 → 후임자에게 게시
//    → 버전 기록(비교·복원) → 내려받기(한글 HWPX · 마크다운). 섹션마다 AI 검토(출처 대조 제안),
//    같은 망의 다른 PC 에서 새 버전을 저장하면 알려 준다(덮어쓰기는 서버가 base_version 으로 막는다).
//    화면: 왼쪽 섹션 목록 + 오른쪽은 한 번에 하나(한눈에 보기 · 확인할 곳 · 섹션 하나) — 내용은 유형에 맞게(달력·표·명함·폴더).
//    계산은 handover_model.js(DOM 없음).
import { api, waitJob } from "../api.js";
import { aiOptions, aiSelect, bindAiSelect, capabilities, picksAI, reviewer, setReviewer, showSource, sourceChips } from "../ai.js";
import { docStyleDialog, docStyleLine } from "../docstyle.js";
import { featurePreview } from "../explain.js";
import { handoffDialog, packageDialog } from "../handoff.js";
import * as jobs from "../jobs.js";
import { setUrl } from "../nav.js";
import { $, $$, docIcon, drawer, esc, fmtDate, html, icon, modal, mount, progressBar, raw, ring, stepper, toast, toneOf, pageChip } from "../ui.js";
import { budgetTotal, dateTile, groupSections, issueGroups, issueParts, leadOf, monthGroups, parseBudget, parseDocRow, parseFolder, personOf, roleOf, spendRate, upcomingItems } from "./handover_model.js";

const FLAG = {
  unverified: ["fail", "검증 필요", "AI 가 쓴 숫자·날짜·이름이 근거 원문에 없습니다. 원문과 대조하세요."],
  conflict: ["warn", "충돌", "문서마다 날짜·연락처가 다릅니다."],
  uncertain: ["warn", "불확실", "'~것 같음', '미정', '확인 필요' 같은 표현이 있습니다."],
  memo_only: ["ready", "개인메모 근거", "공식 문서가 아니라 개인 메모에서만 나온 내용입니다."],
  missing: ["muted", "누락", "자료에서 근거를 찾지 못했습니다. 직접 채우거나 '해당사항 없음'으로 고치세요."],
};
const ORIGIN = { llm: ["info", "AI"], user: ["ok", "직접 작성"] };
const KIND_LABEL = { official: "공식 문서", reference: "참고 자료", email: "업무 메일", memo: "개인 메모", external: "외부 자료", unknown: "미분류" };
const EDIT_AFTER_PUBLISH = "이미 후임자에게 게시한 인수인계서입니다.\n\n계속하면 '검토 중'으로 돌아갑니다. 후임자 화면은 다시 승인·게시할 때까지 지금 게시한 버전 그대로입니다.\n\n이어받은 분(후임자)이라면 [취소]를 누르고 후임자 홈을 쓰세요.";
const STATUS = { draft: ["muted", "초안"], in_review: ["warn", "검토 중"], approved: ["ok", "승인"], published: ["info", "게시"],
  acknowledged: ["ok", "인수 확인"] };
const INFO = [["org", "기관"], ["dept", "부서"], ["task", "담당 업무"], ["predecessor", "전임자(인계자)"], ["successor", "후임자(인수자)"], ["witness", "입회자(감독자)"], ["date", "인계일"]];
const STEPS = [["draft", "초안"], ["in_review", "전임자 검토·수정"], ["approved", "승인"], ["published", "후임자에게 게시"],
  ["acknowledged", "후임자 인수 확인"]];
const NO_MONTH = "늘 하는 일 · 시기 미정";
const OVERVIEW = "overview:all";
const QUEUE = "queue:flagged";

export async function render(main, { project, refreshNav, query, saved, keepView }) {
  const pid = project.id;
  const viewKey = `baton.handover.view.${pid}`;
  let h = null;
  let sections = [];
  let info = {};
  let dirty = false;
  let filter = saved?.filter || "all";  // 섹션 안에서: all | flagged | todo (뒤로 오면 보던 상태)
  let month = saved?.month || 0;        // 시기별 할 일에서 고른 달(0: 전체 · -1: 늘 하는 일)
  let view = OVERVIEW;    // OVERVIEW | QUEUE | 섹션 키
  let stopped = false;
  let caps = null;
  let pointerDown = false;
  const onPointerDown = () => { pointerDown = true; };
  const onPointerUp = () => { pointerDown = false; };
  document.addEventListener("pointerdown", onPointerDown, true);
  document.addEventListener("pointerup", onPointerUp, true);
  const expanded = new Set();
  const clone = (x) => JSON.parse(JSON.stringify(x));
  try { view = saved?.view || sessionStorage.getItem(viewKey) || OVERVIEW; } catch { /* 처음 화면으로 */ }

  async function load() {
    [h, caps] = await Promise.all([api.get(`/projects/${pid}/handover`), capabilities().catch(() => null)]);
    sections = h.exists ? clone(h.content.sections) : [];
    info = clone(h.info || {});
    dirty = false;
    if (![OVERVIEW, QUEUE].includes(view) && !sections.some((s) => s.key === view)) view = OVERVIEW;
    draw();
  }

  function markDirty() {
    dirty = true;
    const bar = $("#save-bar");
    if (bar) bar.classList.remove("hidden");
  }

  const secInfo = (key) => h.section_info?.[key] || {};

  // ───────── 그리기 ─────────
  function draw() {
    mount(main, html`
      <div class="page-head">
        <div>
          ${pageChip("handover")}<h1>인수인계서</h1>
          ${h.exists ? "" : html`<p class="sub">자료에 근거한 초안을 만들고, 전임자가 항목마다 출처를 확인·수정한 뒤 승인해 후임자에게 게시합니다.</p>`}
        </div>
        <div class="actions">
          <button class="btn" id="plan" title="이 업무에 맞는 섹션을 고르거나 직접 더합니다" data-result="자료에서 찾은 단서로 추천한 섹션 목록이 열리고, 켜고 끄거나 직접 더할 수 있습니다">섹션 구성</button>
          <button class="btn" id="doc-style" title="한글 파일의 글꼴·크기·앞 기호(□ - *) — 기관 양식을 올려 맞출 수 있습니다" data-result="서식 목록과 종이 견본이 열려 내려받을 한글 파일 모양을 미리 봅니다">한글 서식</button>
          ${h.exists ? html`
            <button class="btn" id="history" data-result="만들고 고친 버전 목록이 열리고, 버전끼리 비교하거나 되돌릴 수 있습니다">버전 기록 ${h.revisions.length}</button>
            <button class="btn" id="downloads" title="인수인계서(한글·마크다운) · 업무 달력 · 연락망 · 완료 보고 · 옮기기 파일" data-result="받을 파일을 고르는 창이 열립니다 — 한글(HWPX) 인수인계서, 달력(ICS), 연락망(엑셀) 등">내려받기</button>` : ""}
          <button class="btn primary" id="generate" data-result="${h.exists ? "지금 자료로 새 버전 초안을 만듭니다 — 이전 버전은 버전 기록에 그대로 남습니다" : "섹션마다 항목이 정리되고 모든 항목에 출처가 붙은 초안이 나옵니다(뒤에서 진행되니 다른 화면을 써도 됩니다)"}">${h.exists ? "다시 만들기" : "초안 만들기"}</button>
        </div>
      </div>
      <div id="job"></div>
      <div id="remote"></div>
      ${h.exists ? statusCard() : emptyCard()}
      ${h.exists ? handoffCard() : ""}
      ${h.exists ? html`
        <div class="ho-work" id="ho-work">
          <nav class="ho-nav" id="ho-nav" aria-label="인수인계서 섹션">${navHtml()}</nav>
          <div class="ho-pane" id="ho-pane">${paneHtml()}</div>
        </div>
        <div class="save-bar ${dirty ? "" : "hidden"}" id="save-bar" role="region" aria-label="저장">
          <span>저장하지 않은 수정이 있습니다.</span>
          <input class="input" id="save-comment" placeholder="수정 내용(선택)" style="max-width:260px">
          <button class="btn" id="revert">되돌리기</button>
          <button class="btn primary" id="save">저장</button>
        </div>` : ""}`);
    bind();
  }

  function emptyCard() {
    return html`<div class="card empty empty-fx">
      <div class="lead-in">
        <div class="big">아직 인수인계서 초안이 없습니다</div>
        <p>표준 서식(사무 인계·인수서)에 이 자료에 맞는 업무별 섹션을 더해 정리합니다.
          AI 없이도 바로 만들 수 있고(자료의 문장·날짜·연락처를 그대로 정리), AI 를 연결하면 문장을 다듬습니다.</p>
        <div class="row"><button class="btn primary lg" id="generate2" data-result="섹션마다 항목이 정리되고 모든 항목에 출처가 붙은 초안이 나옵니다">초안 만들기</button></div>
      </div>
      ${featurePreview("handover")}</div>`;
  }

  // 확인할 곳: 아직 확인하지 않은 표시(개인메모 근거 말고)가 있거나, 출처 원문이 바뀐 항목
  const needsLook = (it) => it.flags.some((f) => f === "missing" || (f !== "memo_only" && it.review !== "confirmed")) || (it.citations || []).some((c) => c.stale);

  function flaggedCount() {
    return sections.reduce((n, s) => n + s.items.filter(needsLook).length, 0);
  }

  // 게시한 뒤: 후임자에게 넘기는 방법(게시만으로는 알림이 가지 않는다)
  function handoffCard() {
    if (!h.published_version) return "";
    const editing = !["published", "acknowledged"].includes(h.status);
    const [title, note] = h.status === "acknowledged" ? ["후임자가 인수 확인을 마쳤습니다", "완료 보고는 [내려받기]에 있습니다."]
      : editing ? ["고친 내용은 아직 후임자에게 보이지 않습니다", `다시 승인·게시할 때까지 후임자 화면은 v${h.published_version} 그대로입니다.`]
        : ["게시했습니다 — 이제 후임자에게 넘겨 주세요", "게시만으로는 후임자에게 알림이 가지 않습니다."];
    return html`<div class="next-step" style="margin:12px 0 4px">
      <div><b>${title}</b><span class="muted"> — ${note} 이어받은 분은 이 화면을 고치지 말고 [후임자 홈]을 쓰세요.</span></div>
      <div class="row" style="gap:8px"><button class="btn ${h.status === "published" ? "primary" : ""}" id="handoff">후임자에게 넘기는 방법</button><a class="btn" href="/p/${pid}/home">후임자 홈</a></div></div>`;
  }

  // 진행 상태: 한 장에 — 단계 · 다음 할 일 · 숫자 몇 개 · 인계 정보(눌러서 고침)
  function statusCard() {
    const st = h.stats;
    const [cls, label] = STATUS[h.status] || ["muted", h.status];
    const pct = (a, b) => (b ? a / b : 0);
    const who = [info.predecessor && `전임자 ${info.predecessor}`, info.successor && `후임자 ${info.successor}`, info.date && `인계일 ${info.date}`].filter(Boolean).join(" · ");
    return html`<section class="card ho-status">
      <div class="ho-hero">
        <div>${stepper(STEPS, h.status, { complete: h.status === "acknowledged", compact: true })}</div>
        <div class="row ho-hero-act">
          <label class="small muted" for="reviewer">검토자</label>
          <input class="input" id="reviewer" value="${reviewer()}" placeholder="이름" style="width:104px;height:34px">
          ${h.status === "approved" ? html`<button class="btn primary" data-action="publish" data-result="후임자 홈 · 달력 · 질의응답에 이 버전이 보입니다(알림은 가지 않으니 넘기는 방법을 안내합니다)">후임자에게 게시</button>` : ""}
          ${["draft", "in_review"].includes(h.status) ? html`<button class="btn primary" data-action="approve" title="저장한 내용을 전임자가 확인했다고 표시" data-result="상태가 '승인'으로 바뀌고 [후임자에게 게시] 단추가 나타납니다">승인</button>` : ""}
          ${["approved", "published", "acknowledged"].includes(h.status) ? html`<button class="btn" data-action="reopen">검토 다시 열기</button>` : ""}
        </div>
      </div>
      <div class="ho-facts">
        <span class="ho-fact" title="출처가 붙은 항목">${ring(pct(st.cited, st.items), { size: 20, stroke: 3 })}출처 <b>${st.cited}/${st.items}</b></span>
        <span class="ho-fact" title="전임자가 확인한 항목">${ring(pct(st.confirmed, st.items), { size: 20, stroke: 3 })}확인 <b>${st.confirmed}/${st.items}</b></span>
        <span class="ho-fact" title="검토를 끝낸 섹션">${ring(pct(st.reviewed, st.sections), { size: 20, stroke: 3 })}검토 끝낸 섹션 <b>${st.reviewed}/${st.sections}</b></span>
        <span class="ho-sep"></span>
        <span class="badge ${cls}">${label}</span><b class="small">v${h.version_no}</b>
        ${h.published_version ? html`<span class="badge info">후임자 화면: v${h.published_version}</span>` : html`<span class="tiny muted">아직 게시 전</span>`}
        ${h.approved_by ? html`<span class="tiny muted">승인 ${h.approved_by} · ${fmtDate(h.approved_at)}</span>` : ""}
        <span class="spacer"></span>
        <button type="button" class="btn ghost sm" id="info-open" title="기관 · 부서 · 전임자 · 후임자 · 인계일">${icon("doc")}인계·인수 정보${who ? html`<span class="tiny muted"> ${who}</span>` : html`<span class="flag warn">이름 비어 있음</span>`}</button>
      </div>
    </section>`;
  }

  function secProgress(sec) {
    const n = sec.items.length;
    const done = sec.items.filter((it) => it.review === "confirmed").length;
    return { n, done, look: sec.items.filter(needsLook).length, pct: sec.review === "reviewed" ? 1 : n ? done / n : 0 };
  }

  // 왼쪽 목록: 한눈에 보기 · 확인할 곳 · 묶음별 섹션(진행 고리 · 확인할 곳 수)
  function navHtml() {
    const flagged = flaggedCount();
    return html`
      <button type="button" class="ho-nav-item ${view === OVERVIEW ? "on" : ""}" data-view="${OVERVIEW}" aria-current="${view === OVERVIEW ? "page" : null}">${icon("graph")}<span class="t">한눈에 보기</span></button>
      <button type="button" class="ho-nav-item look ${view === QUEUE ? "on" : ""}" data-view="${QUEUE}" aria-current="${view === QUEUE ? "page" : null}">${icon("shield")}<span class="t">확인할 곳</span>${flagged ? html`<span class="ho-count warn">${flagged}</span>` : html`<span class="ho-count">0</span>`}</button>
      ${groupSections(sections, h.section_info).map((g) => html`<div class="ho-nav-group">${g.name}</div>
        ${g.rows.map(({ sec }) => {
          const p = secProgress(sec);
          const on = view === sec.key;
          return html`<button type="button" class="ho-nav-item ${on ? "on" : ""} ${sec.review === "reviewed" ? "done" : ""}" data-view="${sec.key}" aria-current="${on ? "page" : null}" title="${sec.title}">
            ${ring(p.pct, { size: 18, stroke: 3 })}<span class="t">${sec.title}</span>
            ${p.look ? html`<span class="ho-count warn">${p.look}</span>` : html`<span class="ho-count">${p.n}</span>`}</button>`;
        })}`)}`;
  }

  function paneHtml() {
    if (view === OVERVIEW) return overviewPane();
    if (view === QUEUE) return queuePane();
    const si = sections.findIndex((s) => s.key === view);
    return si < 0 ? overviewPane() : sectionPane(sections[si], si);
  }

  // ───────── 한눈에 보기 ─────────
  function overviewPane() {
    const flagged = flaggedCount();
    const total = sections.reduce((n, s) => n + s.items.filter((it) => !it.flags.includes("missing")).length, 0);
    return html`<div class="ho-glance">
      <div class="ho-glance-head">
        <div><h2>한눈에 보기</h2><p class="small muted">섹션 ${sections.length}개 · 항목 ${total}개. 카드를 누르면 그 섹션을 봅니다. 맞으면 왼쪽 칸에 표시하세요.</p></div>
        ${flagged ? html`<button type="button" class="btn primary" data-view="${QUEUE}">먼저 확인할 곳 ${flagged}개 보기 →</button>` : html`<span class="flag ok">확인할 곳이 없습니다</span>`}
      </div>
      ${project.questions_open ? html`<a class="ho-glance-note small" href="/p/${pid}/questions">전임자 질문 ${project.questions_open}개가 답을 기다립니다 →</a>` : ""}
      ${groupSections(sections, h.section_info).map((g) => html`<h3 class="ho-group-title">${g.name}</h3>
        <div class="ho-cards">${g.rows.map(({ sec }) => glanceCard(sec))}</div>`)}
    </div>`;
  }

  function glanceCard(sec) {
    const p = secProgress(sec);
    const real = sec.items.filter((it) => !it.flags.includes("missing"));
    return html`<button type="button" class="ho-card ${sec.review === "reviewed" ? "done" : ""} ${real.length ? "" : "empty"}" data-view="${sec.key}">
      <span class="ho-card-head">${ring(p.pct, { size: 22, stroke: 3 })}<b>${sec.title}</b>
        <span class="ho-card-n">${p.look ? html`<span class="flag warn">${p.look}</span>` : ""}<span class="tiny muted">${real.length}개</span></span></span>
      <span class="ho-card-body">${real.length ? preview(sec, real) : html`<span class="small muted">자료에서 찾지 못했습니다 — 직접 적거나 '해당사항 없음'으로 두세요</span>`}</span>
    </button>`;
  }

  function preview(sec, real) {
    const builder = secInfo(sec.key).builder || "cue";
    if (builder === "schedule") {
      const next = upcomingItems(real, new Date(), 3);
      const list = next.length ? next : real.slice(0, 3);
      return html`${list.map((it) => html`<span class="ho-pv-row"><span class="when">${it.data?.display || ""}</span><span class="clip">${it.text}</span></span>`)}`;
    }
    if (builder === "contacts") {
      const people = real.map(personOf).filter(Boolean);
      return html`<span class="ho-avatars">${people.slice(0, 6).map((x) => html`<span class="avatar sm tone-${toneOf(x.name)}">${x.name.slice(0, 1)}</span>`)}</span>
        <span class="small muted clip">${people.slice(0, 3).map((x) => x.name).join(", ")}${people.length > 3 ? ` 외 ${people.length - 3}명` : ""}</span>`;
    }
    if (builder === "budget") {
      const rows = real.map((it) => parseBudget(it.text)).filter(Boolean);
      if (rows.length) return html`${(budgetTotal(rows) ? [budgetTotal(rows)] : rows.slice(0, 3)).map((r) => html`<span class="ho-pv-row"><span class="clip">${r.name}</span>${meter(spendRate(r))}</span>`)}`;
    }
    if (builder === "issues") {
      return html`${issueGroups(real.map((it, i) => [it, i])).slice(0, 3).map((g) => html`<span class="ho-pv-row"><span class="flag ${g.cls}">${g.label} ${g.rows.length}</span></span>`)}`;
    }
    if (builder === "documents") {
      const kinds = {};
      real.forEach((it) => { const k = it.data?.kind || "unknown"; kinds[k] = (kinds[k] || 0) + 1; });
      return html`<span class="chips">${Object.entries(kinds).map(([k, n]) => html`<span class="badge muted">${KIND_LABEL[k] || k} ${n}</span>`)}</span>`;
    }
    if (builder === "folders") {
      return html`${real.slice(0, 3).map((it) => html`<span class="ho-pv-row"><span class="clip">${it.data?.folder || it.text}</span><span class="tiny muted">${it.data?.files ?? ""}</span></span>`)}`;
    }
    return html`${real.slice(0, 2).map((it) => html`<span class="clip2 small">${it.text}</span>`)}`;
  }

  const meter = (rate) => (rate === null ? "" : html`<span class="ho-meter ${rate > 1 ? "over" : ""}" title="집행률 ${Math.round(rate * 100)}%"><span style="width:${Math.min(100, Math.round(rate * 100))}%"></span></span><span class="tiny nowrap ${rate > 1 ? "ho-over" : "muted"}">${Math.round(rate * 100)}%</span>`);

  // ───────── 확인할 곳: 섹션을 넘나들며 볼 곳만 ─────────
  function queuePane() {
    const groups = sections.map((sec, si) => ({ sec, si, rows: sec.items.map((it, ii) => [it, ii]).filter(([it]) => needsLook(it)) })).filter((g) => g.rows.length);
    return html`<section class="card ho-sec">
      <div class="card-head"><h2>확인할 곳</h2><span class="count">${groups.reduce((n, g) => n + g.rows.length, 0)}개</span></div>
      <p class="small muted" style="margin-bottom:12px">충돌·검증 필요·불확실·누락과 원문이 바뀐 항목만 모았습니다. 출처를 눌러 원문과 대조하고, 맞으면 왼쪽 칸에 표시하거나 눌러서 고치세요.</p>
      ${groups.length ? groups.map((g) => html`<div class="ho-group"><button type="button" class="ho-group-link" data-view="${g.sec.key}">${g.sec.title} <span class="tiny muted">${g.rows.length}개 →</span></button>
        <div class="ho-items">${g.rows.map(([it, ii]) => plainRow(g.sec, g.si, it, ii))}</div></div>`)
        : html`<div class="empty small muted">확인할 곳이 모두 정리되었습니다. 이제 [승인]할 수 있습니다.</div>`}
    </section>`;
  }

  // ───────── 섹션 하나 ─────────
  function visible(it) {
    if (filter === "flagged") return needsLook(it);
    if (filter === "todo") return it.review !== "confirmed";
    return true;
  }

  function sectionPane(sec, si) {
    const rows = sec.items.map((it, ii) => [it, ii]).filter(([it]) => visible(it));
    const by = sec.generated_by && sec.generated_by !== "rules" ? sec.generated_by.split(":")[0] : "";
    const meta = secInfo(sec.key);
    const p = secProgress(sec);
    const order = groupSections(sections, h.section_info).flatMap((g) => g.rows.map((r) => r.sec.key));
    const at = order.indexOf(sec.key);
    const prev = sections.find((s) => s.key === order[at - 1]);
    const next = sections.find((s) => s.key === order[at + 1]);
    return html`<section class="card ho-sec ${sec.review === "reviewed" ? "reviewed" : ""}" id="sec-${sec.key}">
      <div class="card-head ho-sec-head">
        <h2>${sec.title}</h2>
        ${by ? html`<span class="badge info" title="${sec.generated_by}">AI · ${by}</span>` : html`<span class="badge muted" title="자료의 문장·표·날짜를 AI 없이 그대로 정리했습니다">자동 정리</span>`}
        ${meta.core === false ? html`<span class="badge outline" title="이 자료에 맞춰 더한 섹션입니다. [섹션 구성]에서 끌 수 있습니다">업무별</span>` : ""}
        <div class="right">
          <button class="btn ghost sm" data-review="${sec.key}" title="항목을 출처 원문과 대조해 맞지 않는 곳·고칠 문장을 제안합니다(저장된 버전 기준)">${caps?.features?.review?.available ? "AI 검토" : "숫자·날짜 대조"}</button>
          ${meta.title ? html`<button class="btn ghost sm" data-regen="${sec.key}" title="이 섹션만 다시 만듭니다(다른 섹션은 그대로)">이 섹션 다시 만들기</button>` : ""}
        </div>
      </div>
      ${meta.desc ? html`<p class="small muted ho-desc">${meta.desc}</p>` : ""}
      ${sec.notice ? html`<div class="notice warn small" style="margin-bottom:10px">${sec.notice}</div>` : ""}
      <div class="row ho-sec-tools">
        <div class="tabs" id="filter">${[["all", `전체 ${p.n}`], ["flagged", `확인할 곳 ${p.look}`], ["todo", `미확인 ${p.n - p.done}`]].map(([k, l]) =>
          html`<button class="${filter === k ? "on" : ""}" data-filter="${k}">${l}</button>`)}</div>
        <span class="spacer"></span>
        <span class="tiny muted">항목을 누르면 고칩니다 · 출처를 누르면 원문이 옆에 열립니다</span>
      </div>
      ${rows.length ? sectionBody(sec, si, rows, meta.builder) : html`<div class="tiny muted" style="padding:12px 0">이 조건에 맞는 항목이 없습니다.</div>`}
      <div class="ho-sec-foot">
        <button class="btn ghost sm" data-add="${si}">+ 항목 추가</button>
        <span class="spacer"></span>
        <label class="check small"><input type="checkbox" data-sec-review="${si}" ${sec.review === "reviewed" ? "checked" : ""}> 이 섹션 검토 완료</label>
        ${prev ? html`<button class="btn sm" data-view="${prev.key}" title="${prev.title}">← 이전</button>` : ""}
        ${next ? html`<button class="btn primary sm" data-next="${next.key}" data-next-si="${si}" title="${next.title}">${sec.review === "reviewed" ? "다음 섹션 →" : "검토 완료하고 다음 →"}</button>` : html`<button class="btn primary sm" data-view="${OVERVIEW}">한눈에 보기로 →</button>`}
      </div>
    </section>`;
  }

  function sectionBody(sec, si, rows, builder) {
    if (builder === "schedule") return scheduleBody(sec, si, rows);
    if (builder === "contacts") return peopleBody(sec, si, rows);
    if (builder === "budget") return budgetBody(sec, si, rows);
    if (builder === "issues") return issuesBody(sec, si, rows);
    if (builder === "documents") return documentsBody(sec, si, rows);
    if (builder === "folders") return foldersBody(sec, si, rows);
    if (builder === "roles") return rolesBody(sec, si, rows);
    return html`<div class="ho-items">${rows.map(([it, ii]) => plainRow(sec, si, it, ii))}</div>`;
  }

  // 항목 틀: 확인 칸 + 내용(눌러서 고침) + 표시·출처·동작
  function shell(si, it, ii, inner, cls = "", extra = "") {
    const key = `${si}:${ii}`;
    return html`<div class="ho-item ${cls} ${it.flags.includes("missing") ? "missing" : ""} ${it.review === "confirmed" ? "confirmed" : ""}" data-item="${key}">
      <input type="checkbox" class="ho-check" data-confirm="${key}" ${it.review === "confirmed" ? "checked" : ""} title="확인함" aria-label="확인함">
      <div class="ho-body">
        <div class="ho-text" tabindex="0" role="button" data-edit="${key}" title="눌러서 고치기">${inner}</div>
        ${metaRow(it, key, extra)}
      </div></div>`;
  }

  function metaRow(it, key, extra = "") {
    const notes = [it.data?.unverified, it.data?.uncertain, ...(it.data?.conflicts || [])].filter(Boolean);
    return html`<div class="row ho-meta">
        ${ORIGIN[it.origin] ? html`<span class="badge ${ORIGIN[it.origin][0]}">${ORIGIN[it.origin][1]}</span>` : ""}
        ${it.review === "edited" || it.data?.original_text ? html`<span class="badge outline" title="${it.data?.original_text ? "원래 문장: " + it.data.original_text : ""}">고침</span>` : ""}
        ${it.flags.map((f) => (FLAG[f] ? html`<span class="badge ${FLAG[f][0]}" title="${FLAG[f][2]}">${FLAG[f][1]}</span>` : ""))}
        ${it.data?.citation_repaired ? html`<span class="badge outline" title="AI 가 붙인 근거 번호가 문장과 맞지 않아 가장 많이 겹치는 근거로 바로잡았습니다">출처 보정</span>` : ""}
        ${(it.citations || []).some((c) => c.stale) ? html`<span class="badge warn" title="출처를 붙인 뒤 원문 파일이 바뀌었거나 지워졌습니다. 원문과 다시 대조하세요.">원문 바뀜</span>` : ""}
        <span class="srcs">${sourceChips(it.citations, expanded.has(key) ? 99 : 1)}</span>
        ${extra}
        <span class="spacer"></span>
        <span class="ho-acts"><button class="btn ghost sm" data-cite="${key}" title="검색해서 출처 붙이기">출처 추가</button>
        <button class="btn ghost sm" data-del="${key}" title="항목 지우기" aria-label="항목 지우기">✕</button></span>
      </div>
      ${notes.length ? html`<div class="tiny ho-note">${notes.join(" · ")}</div>` : ""}`;
  }

  // 글 항목: '머리말: 본문' 이면 머리말을 굵게
  function plainRow(sec, si, it, ii) {
    if (it.flags.includes("missing")) return shell(si, it, ii, it.text);
    const when = sec.key === "schedule" ? (it.data?.display || "시기 미정") : "";
    const parts = leadOf(it.text);
    return shell(si, it, ii, html`${when ? html`<span class="when">${when}</span>` : ""}${parts ? html`<b class="ho-lead">${parts.lead}</b> ${parts.body}` : it.text}`);
  }

  // 시기별 할 일: 달 고르기 + 달별 묶음 + 날짜 칸
  function scheduleBody(sec, si, rows) {
    const groups = monthGroups(rows);
    const each = monthGroups(rows, true);
    const picked = each.filter((g) => (g.month || -1) === month);
    const shown = month && picked.length ? picked : groups;
    return html`<div class="ho-months" role="group" aria-label="달 고르기">
        <button type="button" class="chip ${month ? "" : "on"}" data-month="0">전체</button>
        ${each.map((g) => html`<button type="button" class="chip ${month === (g.month || -1) ? "on" : ""}" data-month="${g.month || -1}">${g.month ? `${g.month}월` : NO_MONTH} <span class="n">${g.rows.length}</span></button>`)}
        <span class="spacer"></span><a class="btn ghost sm" href="/p/${pid}/calendar">${icon("calendar")}달력으로 보기</a>
      </div>
      <div class="ho-timeline">${(shown.length ? shown : groups).map((g) => html`<div class="ho-month">
        <div class="ho-month-h"><b>${g.month ? `${g.month}월` : NO_MONTH}</b><span class="tiny muted">${g.rows.length}건</span></div>
        <div class="ho-items">${g.rows.map(([it, ii]) => schedRow(si, it, ii))}</div></div>`)}</div>`;
  }

  function schedRow(si, it, ii) {
    const t = dateTile(it);
    const rec = it.data?.recurrence && it.data.recurrence !== "once";
    return html`<div class="ho-sched">
      <div class="ho-date ${it.data?.deadline ? "deadline" : ""}" title="${it.data?.display || "시기 미정"}"><b>${t.big}</b><span>${t.small}</span></div>
      ${shell(si, it, ii, html`${it.data?.deadline ? html`<span class="flag fail">마감</span> ` : ""}${rec ? html`<span class="tiny muted">↻ ${it.data.display?.split(" ")[0] || "반복"}</span> ` : ""}${it.text}`)}
    </div>`;
  }

  // 연락망: 명함
  function peopleBody(sec, si, rows) {
    return html`<div class="ho-people">${rows.map(([it, ii]) => {
      const x = personOf(it);
      if (!x) return plainRow(sec, si, it, ii);
      return shell(si, it, ii, html`<span class="ho-person"><span class="avatar tone-${toneOf(x.name)}">${x.name.slice(0, 1)}</span>
        <span class="ho-person-main"><span class="nm">${x.name}${x.title ? html` <span class="muted small">${x.title}</span>` : ""}</span>
          ${x.org ? html`<span class="small muted clip">${x.org}</span>` : ""}
          ${x.phones.map((p) => html`<span class="small mono">${p}</span>`)}
          ${x.emails.map((e) => html`<span class="tiny muted clip">${e}</span>`)}
          ${x.role ? html`<span class="tiny muted clip2">${x.role}</span>` : ""}</span></span>`, "card-like");
    })}</div>`;
  }

  // 예산: 표(합계 줄이 있으면 전체 집행률)
  function budgetBody(sec, si, rows) {
    const parsed = rows.map(([it, ii]) => [it, ii, parseBudget(it.text)]);
    const table = parsed.filter(([, , r]) => r);
    const rest = parsed.filter(([, , r]) => !r);
    const total = budgetTotal(table.map(([, , r]) => r));
    const won = (n) => (n === null ? "-" : n.toLocaleString("ko-KR"));
    return html`${total ? html`<div class="ho-budget-sum"><span class="small muted">전체 집행률</span><b>${Math.round((spendRate(total) || 0) * 100)}%</b>${meter(spendRate(total))}<span class="tiny muted">예산 ${won(total.budget)} · 집행 ${won(total.spent)}</span></div>` : ""}
      ${table.length ? html`<div class="ho-budget"><div class="ho-budget-h" aria-hidden="true"><span>항목</span><span class="num">예산</span><span class="num">집행</span><span class="num">잔액</span><span>집행률</span></div>
        ${table.map(([it, ii, r]) => shell(si, it, ii, html`<span class="ho-bud-row"><span class="ho-bud-name"><b>${r.name}</b>${r.note ? html`<span class="tiny muted clip2">${r.note}</span>` : ""}</span>
          <span class="num">${won(r.budget)}</span><span class="num">${won(r.spent)}</span><span class="num">${won(r.rest)}</span><span class="ho-bud-rate">${meter(spendRate(r))}</span></span>`, "bud"))}</div>` : ""}
      ${rest.length ? html`<div class="ho-items">${rest.map(([it, ii]) => plainRow(sec, si, it, ii))}</div>` : ""}`;
  }

  // 현안: 급한 묶음부터, 지금 상태 → 다음 조치
  function issuesBody(sec, si, rows) {
    return html`${issueGroups(rows).map((g) => html`<div class="ho-group">
      <div class="ho-group-h"><span class="flag ${g.cls}">${g.label}</span><span class="tiny muted">${g.rows.length}건</span></div>
      <div class="ho-items">${g.rows.map(([it, ii]) => {
        const p = issueParts(it.text);
        return shell(si, it, ii, html`${p.now}${p.next ? html`<span class="ho-next"><b>다음</b> ${p.next}</span>` : ""}${it.data?.deadline ? html` <span class="badge fail">기한 ${it.data.deadline}</span>` : ""}`);
      })}</div></div>`)}`;
  }

  // 문서 목록: 성격별
  function documentsBody(sec, si, rows) {
    const groups = new Map();
    rows.forEach((row) => {
      const k = row[0].data?.kind || "unknown";
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(row);
    });
    return html`${[...groups.entries()].map(([k, list]) => html`<div class="ho-group">
      <div class="ho-group-h"><b class="small">${KIND_LABEL[k] || k}</b><span class="tiny muted">${list.length}건</span></div>
      <div class="ho-items">${list.map(([it, ii]) => {
        const d = parseDocRow(it);
        const open = it.data?.document_id ? html`<a class="btn ghost sm" href="/p/${pid}/doc/${it.data.document_id}">원문 보기</a>` : "";
        return shell(si, it, ii, html`<span class="ho-doc">${docIcon(d.ext)}<span class="ho-doc-main"><b class="clip">${d.title}</b><span class="tiny muted clip">${d.path}</span></span></span>`, "", open);
      })}</div></div>`)}`;
  }

  // 폴더: 카드
  function foldersBody(sec, si, rows) {
    return html`<div class="ho-people">${rows.map(([it, ii]) => {
      const f = parseFolder(it);
      if (!f) return plainRow(sec, si, it, ii);
      return shell(si, it, ii, html`<span class="ho-folder"><span class="ho-folder-h">${icon("folder")}<b class="clip" title="${f.path}">${f.path}</b><span class="tiny muted nowrap">${f.files}개</span></span>
        <span class="chips">${f.exts.map((e) => html`<span class="badge muted">${e}</span>`)}</span>
        ${f.names ? html`<span class="tiny muted clip2">${f.names}</span>` : ""}</span>`, "card-like");
    })}</div>`;
  }

  // 업무 분장: 주체 → 역할
  function rolesBody(sec, si, rows) {
    return html`<div class="ho-items">${rows.map(([it, ii]) => {
      const r = roleOf(it);
      if (!r) return plainRow(sec, si, it, ii);
      return shell(si, it, ii, html`<span class="ho-role"><span class="ho-role-org tone-${toneOf(r.org)}">${r.org}</span><span>${r.duty}</span></span>`);
    })}</div>`;
  }

  // ───────── 동작 ─────────
  const at = (key) => { const [si, ii] = key.split(":").map(Number); return [sections[si], sections[si].items[ii], si, ii]; };

  function redrawSections() {
    const pane = $("#ho-pane");
    if (pane) mount(pane, paneHtml());
    const nav = $("#ho-nav");
    if (nav) mount(nav, navHtml());
    bindItems();
  }

  function go(next) {
    view = next;
    filter = "all";
    month = 0;
    try { sessionStorage.setItem(viewKey, view); } catch { /* 이번만 */ }
    redrawSections();
    $("#ho-work")?.scrollIntoView({ block: "start" });
  }

  function openInfo(focus = "") {
    drawer("인계·인수 정보", (body, close) => {
      mount(body, html`<div class="stack" style="gap:12px">
        <p class="small muted">한글 문서의 머리말과 서명란에 들어갑니다. 고친 뒤 [저장]하면 새 버전으로 남습니다.</p>
        ${INFO.map(([k, l]) => html`<div class="field"><label for="info-${k}">${l}</label><input class="input" id="info-${k}" data-info="${k}" value="${info[k] || ""}" type="${k === "date" ? "date" : "text"}"></div>`)}
        <button type="button" class="btn" id="info-done">닫기</button></div>`);
      $$("[data-info]", body).forEach((el) => (el.oninput = () => { info[el.dataset.info] = el.value; markDirty(); }));
      $("#info-done", body).onclick = close;
      if (focus) $(`#info-${focus}`, body)?.focus();
    });
  }

  function bind() {
    if ($("#handoff")) $("#handoff").onclick = () => handoffDialog(pid, project.stats?.pii);
    // AI 목록을 받는 동안(서버 응답 확인) 누른 버튼에 '준비 중' 을 보인다
    const gen = async (e) => {
      const b = e.currentTarget;
      const label = b.textContent;
      b.disabled = true;
      b.textContent = "준비 중…";
      try { await generateDialog(); } finally { b.disabled = false; b.textContent = label; }
    };
    $("#generate").onclick = gen;
    if ($("#generate2")) $("#generate2").onclick = gen;
    $("#plan").onclick = planDialog;
    $("#doc-style").onclick = () => docStyleDialog(pid);
    if (!h.exists) return;
    $("#history").onclick = historyDialog;
    $("#downloads").onclick = downloadsDialog;
    $("#reviewer").onchange = (e) => setReviewer(e.target.value.trim());
    $("#info-open").onclick = () => openInfo();
    $$("[data-action]").forEach((b) => (b.onclick = () => setStatus(b.dataset.action)));
    $("#save").onclick = save;
    $("#revert").onclick = () => { if (confirm("저장하지 않은 수정을 버릴까요?")) load(); };
    bindItems();
  }

  function bindItems() {
    $$("[data-view]").forEach((b) => (b.onclick = () => go(b.dataset.view)));
    $$("#filter button").forEach((b) => (b.onclick = () => { filter = b.dataset.filter; redrawSections(); }));
    $$("[data-month]").forEach((b) => (b.onclick = () => { month = Number(b.dataset.month); redrawSections(); }));
    $$("[data-next]").forEach((b) => (b.onclick = () => {
      const sec = sections[Number(b.dataset.nextSi)];
      if (sec.review !== "reviewed") { sec.review = "reviewed"; markDirty(); }
      go(b.dataset.next);
    }));
    $$("[data-sec-review]").forEach((c) => (c.onchange = () => {
      sections[Number(c.dataset.secReview)].review = c.checked ? "reviewed" : "pending";
      markDirty();
      redrawSections();
    }));
    $$("[data-confirm]").forEach((c) => (c.onchange = () => {
      const [, it] = at(c.dataset.confirm);
      it.review = c.checked ? "confirmed" : (it.data?.original_text ? "edited" : "draft");
      c.closest(".ho-item").classList.toggle("confirmed", c.checked);
      markDirty();
      const nav = $("#ho-nav");  // 고리·수만 맞춘다(목록을 다시 그리면 보던 자리를 잃는다)
      if (nav) { mount(nav, navHtml()); $$("[data-view]", nav).forEach((b) => (b.onclick = () => go(b.dataset.view))); }
    }));
    $$("[data-edit]").forEach((el) => {
      el.onclick = () => startEdit(el.dataset.edit);
      el.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); startEdit(el.dataset.edit); } };
    });
    $$("[data-del]").forEach((b) => (b.onclick = () => {
      const [sec, it, , ii] = at(b.dataset.del);
      if (!confirm(`이 항목을 지울까요?\n\n${it.text.slice(0, 120)}`)) return;
      sec.items.splice(ii, 1);
      markDirty();
      redrawSections();
    }));
    $$("[data-add]").forEach((b) => (b.onclick = () => {
      const sec = sections[Number(b.dataset.add)];
      sec.items.push({ text: "", origin: "user", certainty: "high", flags: [], review: "edited", data: {}, citations: [], _new: true });
      filter = "all";
      month = 0;
      redrawSections();
      startEdit(`${Number(b.dataset.add)}:${sec.items.length - 1}`);
    }));
    $$("[data-cite]").forEach((b) => (b.onclick = () => citeDialog(b.dataset.cite)));
    $$(".ho-item").forEach((row) => {
      const key = row.dataset.item;
      $$("[data-src]", row).forEach((chip) => (chip.onclick = () => {
        const [, it] = at(key);
        showSource(pid, it.citations[Number(chip.dataset.src)], it.text);
      }));
      $$("[data-src-more]", row).forEach((chip) => (chip.onclick = () => { expanded.add(key); redrawSections(); }));
    });
    $$("[data-regen]").forEach((b) => (b.onclick = () => generateDialog([b.dataset.regen])));
    $$("[data-review]").forEach((b) => (b.onclick = () => reviewDialog(b.dataset.review)));
  }

  // ───────── 섹션 구성: 표준 서식 + 자료에 맞춘 추천 + 직접 더하기 ─────────
  async function planDialog() {
    let plan;
    try { plan = await api.get(`/projects/${pid}/handover/plan`); } catch (err) { return toast(err.message, true); }
    const before = new Set(plan.sections.filter((s) => s.on).map((s) => s.key));
    const rows = plan.sections.map((s) => ({ ...s }));
    let newKey = 0;
    modal("섹션 구성", (body, close) => {
      const group = (name, list) => (list.length ? html`<div class="pl-group"><h3>${name}</h3>${list.map((s) => planRow(s))}</div>` : "");
      const planRow = (s) => html`<label class="pl-row ${s.on ? "on" : ""}">
        <input type="checkbox" data-plan="${s.key}" ${s.on ? "checked" : ""}>
        <span class="pl-main"><b>${s.title}</b>${s.recommended ? html`<span class="badge info" title="${s.samples.join(", ")}">추천 · 문서 ${s.docs}개</span>` : s.docs && !s.core && !s.custom ? html`<span class="tiny muted">문서 ${s.docs}개에 나옴</span>` : ""}
          ${s.custom ? html`<button type="button" class="btn ghost sm" data-plan-del="${s.key}">지우기</button>` : ""}
          <span class="tiny muted pl-desc">${s.custom ? `찾을 말: ${s.keywords.join(", ")}` : s.desc}</span></span></label>`;
      const draw = () => {
        mount(body, html`<div class="stack pl-dialog" style="gap:12px">
          <p class="small muted">표준 서식(사무 인계·인수서)은 늘 들어가고, 올린 문서의 파일 이름·제목·본문을 보고 이 업무에 맞는 섹션을 추천합니다. AI·인터넷 없이 이 PC 안에서 계산합니다.
            ${plan.chosen ? "" : "아직 고르지 않아 자료가 바뀌면 추천도 바뀝니다."}</p>
          <div class="pl-cols">
            ${group("표준 서식", rows.filter((s) => s.core))}
            <div>${group("이 업무에 더할 섹션", rows.filter((s) => !s.core && !s.custom))}${group("직접 더한 섹션", rows.filter((s) => s.custom))}</div>
          </div>
          <form id="pl-add" class="row pl-add" style="gap:8px">
            <input class="input" id="pl-title" maxlength="40" placeholder="섹션 이름 (예: 재난 대응)" style="flex:1 1 180px;min-width:0" aria-label="섹션 이름">
            <input class="input" id="pl-words" maxlength="120" placeholder="찾을 말, 쉼표로 (예: 재난, 비상연락, 대피)" style="flex:2 1 240px;min-width:0" aria-label="찾을 말">
            <button class="btn">섹션 더하기</button></form>
          <div class="foot pl-foot"><button type="button" class="btn" id="pl-cancel">취소</button><button type="button" class="btn primary" id="pl-save">저장</button></div></div>`);
        $$("[data-plan]", body).forEach((c) => (c.onchange = () => { rows.find((s) => s.key === c.dataset.plan).on = c.checked; c.closest(".pl-row").classList.toggle("on", c.checked); }));
        $$("[data-plan-del]", body).forEach((b) => (b.onclick = (e) => { e.preventDefault(); rows.splice(rows.findIndex((s) => s.key === b.dataset.planDel), 1); draw(); }));
        $("#pl-cancel", body).onclick = close;
        $("#pl-add", body).onsubmit = (e) => {
          e.preventDefault();
          const title = $("#pl-title", body).value.trim();
          if (title.length < 2) return toast("섹션 이름을 두 글자 이상 적어 주세요.", true);
          if (rows.some((s) => s.title === title)) return toast("같은 이름의 섹션이 있습니다.", true);
          const keywords = $("#pl-words", body).value.split(/[,，、]/).map((w) => w.trim()).filter((w) => w.length >= 2).slice(0, 10);
          rows.push({ key: `new-${newKey++}`, title, custom: true, core: false, on: true, keywords: keywords.length ? keywords : [title], docs: 0, samples: [], desc: "" });
          draw();
        };
        $("#pl-save", body).onclick = async () => {
          const on = rows.filter((s) => !s.core && !s.custom && s.on).map((s) => s.key);
          const off = rows.filter((s) => s.core && !s.on).map((s) => s.key);
          const custom = rows.filter((s) => s.custom && s.on).map((s) => ({ title: s.title, keywords: s.keywords }));
          if (!rows.some((s) => s.on)) return toast("섹션을 하나 이상 켜 주세요.", true);
          try {
            const saved = await api.put(`/projects/${pid}/handover/plan`, { on, off, custom });
            close();
            const added = saved.sections.filter((s) => s.on && !before.has(s.key)).map((s) => s.key);
            const dropped = [...before].filter((k) => !saved.sections.some((s) => s.key === k && s.on));
            const fresh = await api.get(`/projects/${pid}/handover`);  // 섹션 목록만 새로 — 고치던 내용은 그대로 둔다
            h.sections = fresh.sections;
            h.section_info = fresh.section_info;
            if (!h.exists) return toast("섹션 구성을 저장했습니다. [초안 만들기]에 반영됩니다.");
            redrawSections();
            if (added.length) return generateDialog(added);
            toast(dropped.length ? "저장했습니다. 끈 섹션은 다음에 [다시 만들기] 할 때 빠집니다." : "섹션 구성을 저장했습니다.");
          } catch (err) { toast(err.message, true); }
        };
      };
      draw();
    }, { wide: true });
  }

  // ───────── AI 검토(출처 대조 제안) ─────────
  const VERDICT = { ok: ["ok", "맞음"], partial: ["warn", "일부만 맞음"], unsupported: ["fail", "근거 없음"], uncited: ["muted", "출처 없음"] };
  async function reviewDialog(key, existing = null) {
    let opts;
    try { opts = await aiOptions(true); } catch (err) { return toast(err.message, true); }
    const sec = sections.find((x) => x.key === key);
    modal(`${caps?.features?.review?.available ? "AI 검토" : "숫자·날짜 대조"} — ${sec?.title || "모든 섹션"}`, (body, close) => {
      let alive = true;
      const closeAll = () => { alive = false; close(); };
      mount(body, html`<div class="stack" style="gap:10px">
        <p class="small muted">저장된 v${h.version_no} 의 항목을 출처 원문과 대조합니다. 규칙(숫자·날짜·금액·이름)은 늘 보고, AI 는 문장 뜻을 봅니다. 결과는 제안이며 바로 저장되지 않습니다.
          ${dirty ? html`<b>저장하지 않은 수정은 검토에 들어가지 않습니다.</b>` : ""}</p>
        <div class="row"><div style="flex:1;min-width:0">${aiSelect("rv-ai", opts, "", "review")}</div><button class="btn primary" id="rv-run">검토</button></div>
        <div id="rv-job"></div><div id="rv-out" class="stack" style="gap:6px"></div>
        <div class="foot"><button class="btn" id="rv-close">닫기</button></div></div>`);
      $("#rv-close", body).onclick = closeAll;
      bindAiSelect($("#rv-ai", body), opts, "review");
      // 검토는 작업으로 돈다 — 창을 닫거나 화면을 옮겨도 계속하고, 도우미의 [결과 보기](?review=번호)로 이 창을 다시 연다
      const watch = async (job) => {
        const btn = $("#rv-run", body);
        btn.disabled = true;
        const show = (j) => mount($("#rv-job", body), html`<div class="job"><div class="msg">${j.message}</div>${progressBar(j.progress)}
          <div class="tiny faint">창을 닫거나 다른 화면으로 옮겨도 계속 검토합니다. 결과는 오른쪽 아래 도우미에서 다시 엽니다.</div></div>`);
        try {
          const ended = job.status === "done" || job.status === "failed";
          if (!ended) show(job);
          const final = ended ? job : await waitJob(job.id, (j) => (alive && !stopped ? show(j) : false), 900);
          if (!alive) return;
          mount($("#rv-job", body), "");
          if (final.status !== "done") return toast(final.message, true);
          showReview(body, final.result.review);
          if (!ended) toast(final.message);
        } catch (err) { toast(err.message, true); } finally { btn.disabled = false; }
      };
      $("#rv-run", body).onclick = async () => {
        try {
          watch((await api.post(`/projects/${pid}/handover/review`, { section: key, profile: $("#rv-ai", body).value || null })).job);
        } catch (err) { toast(err.message, true); }
      };
      if (existing) watch(existing);
    }, { wide: true });
  }

  function showReview(body, rv) {
    const out = $("#rv-out", body);
    const c = rv.counts;
    mount(out, html`<div class="row small">${Object.entries(VERDICT).map(([k, [cls, l]]) => html`<span class="badge ${cls}">${l} ${c[k] || 0}</span>`)}
        <span class="tiny muted">${rv.mode === "llm" ? `AI ${rv.calls}회 · ${rv.model}` : "규칙 대조만"}</span></div>
      ${rv.notice ? html`<div class="tiny muted">${rv.notice}</div>` : ""}
      ${rv.items.map((it, i) => {
        const [cls, l] = VERDICT[it.verdict] || ["muted", it.verdict];
        return html`<div class="rv-item ${it.verdict}"><div><span class="badge ${cls}">${l}</span>${it.disagree ? html` <span class="badge outline" title="숫자·날짜 대조(규칙)와 AI 판정이 다릅니다 — 원문을 보세요">규칙과 다름</span>` : ""} ${it.text}</div>
          ${it.rule.missing?.length ? html`<div class="tiny muted">출처에 없는 값: ${it.rule.missing.join(", ")}</div>` : ""}
          ${it.ai?.reason ? html`<div class="tiny">AI: ${it.ai.reason}</div>` : ""}
          ${it.ai?.fix ? html`<div class="lab-fix tiny">고칠 문장: ${it.ai.fix}${it.ai.fix_unverified?.length ? html` <span class="badge warn">근거에 없는 값 ${it.ai.fix_unverified.join(", ")}</span>` : ""}
            <button class="btn sm" data-fix="${i}" style="margin-left:6px">이 문장으로 고치기</button></div>` : ""}</div>`;
      })}`);
    $$("[data-fix]", out).forEach((b) => (b.onclick = () => {
      const it = rv.items[Number(b.dataset.fix)];
      const target = sections.flatMap((s) => s.items).find((x) => x.id && x.id === it.item_id);
      if (!target) return toast("그 항목을 찾지 못했습니다(그사이 지웠거나 다시 만들었을 수 있음).", true);
      target.data = { ...(target.data || {}), original_text: target.data?.original_text || target.text };
      target.text = it.ai.fix;
      target.flags = target.flags.filter((f) => f !== "missing");
      if (target.review !== "confirmed") target.review = "edited";
      markDirty();
      redrawSections();
      b.disabled = true;
      b.textContent = "고침(저장 전)";
      toast("항목을 고쳤습니다. [저장]하면 새 버전으로 남습니다.");
    }));
  }

  // ───────── 같은 망의 다른 PC 에서 저장한 새 버전 알림 ─────────
  let jobRunning = false;
  let headTimer = null;
  async function watchHead() {
    clearTimeout(headTimer);
    if (stopped) return;
    try {
      const head = await api.get(`/projects/${pid}/handover/head`);
      const box = $("#remote");
      if (box && h?.exists && head.exists && head.version_no !== h.version_no && !jobRunning) {
        mount(box, html`<div class="notice warn small" style="margin-bottom:12px">다른 곳에서 새 버전 <b>v${head.version_no}</b>을(를) 남겼습니다
          (${head.author || "이름 없음"} · ${fmtDate(head.at)}).${dirty ? " 지금 고친 내용을 저장하면 덮어쓰지 않도록 다시 불러오라고 묻습니다." : ""}
          <button class="btn sm" id="remote-load" style="margin-left:6px">새 버전 불러오기</button></div>`);
        $("#remote-load").onclick = () => { if (!dirty || confirm("저장하지 않은 수정을 버리고 새 버전을 불러올까요?")) load(); };
      } else if (box) mount(box, "");
    } catch { /* 연결이 잠깐 끊겨도 다음에 다시 본다 */ }
    headTimer = setTimeout(watchHead, 15000);
  }

  function startEdit(key) {
    const [sec, it] = at(key);
    const row = $(`[data-item="${key}"] .ho-text`);
    if (!row) return;
    const ta = document.createElement("textarea");
    ta.className = "input ho-edit";
    ta.value = it.flags.includes("missing") ? "" : it.text;
    ta.placeholder = it.flags.includes("missing") ? "직접 적거나 '해당사항 없음'" : "";
    ta.rows = Math.min(8, Math.max(2, Math.ceil(it.text.length / 60)));
    row.replaceWith(ta);
    ta.focus();
    const done = (commit, byPointer = false) => {
      const v = ta.value.trim();
      if (commit && v && v !== it.text) {
        it.text = v;
        it.flags = it.flags.filter((f) => f !== "missing");
        if (it.review !== "confirmed") it.review = "edited";
        markDirty();
      } else if (it._new && !v) {
        sec.items.splice(sec.items.indexOf(it), 1);
      }
      delete it._new;
      // 다른 곳을 누르느라 편집이 끝난 경우: 지금 다시 그리면 누른 단추가 사라져 그 클릭이 먹히지 않는다
      if (byPointer && pointerDown) document.addEventListener("pointerup", () => setTimeout(redrawSections, 80), { once: true, capture: true });
      else redrawSections();
    };
    ta.oninput = () => markDirty();  // 고치기 시작하면 저장 막대를 보이고, 작업이 끝나도 다시 불러와 지우지 않는다
    ta.onblur = () => done(true, true);
    ta.onkeydown = (e) => {
      if (e.key === "Escape") { ta.onblur = null; done(false); }
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { ta.onblur = null; done(true); }
    };
  }

  async function save() {
    const edited = JSON.stringify(sections) !== JSON.stringify(h.content.sections);
    const published = h.published_version && ["published", "acknowledged"].includes(h.status);
    if (edited && published && !confirm(EDIT_AFTER_PUBLISH)) return;
    const btn = $("#save");
    btn.disabled = true;
    try {
      const body = {
        sections: sections.map((s) => ({ key: s.key, review: s.review, note: s.note || "",
          items: s.items.filter((it) => it.text.trim()).map((it) => ({ id: it.id, text: it.text, flags: it.flags, review: it.review,
            citations: it.citations, data: s.key === "schedule" ? { month: it.data?.month, day: it.data?.day } : undefined })) })),
        info, author: reviewer(), comment: $("#save-comment")?.value || "", base_version: h.version_no,
      };
      const saved = await api.put(`/projects/${pid}/handover`, body);
      const merged = (saved.revisions?.[0]?.comment || "").includes("AI 초안과 합쳐");
      toast(merged ? "AI 가 다듬은 초안에 고친 내용을 합쳐 저장했습니다."
        : !edited ? "인계·인수 정보를 저장했습니다."
          : h.published_version ? `저장했습니다. 후임자 화면은 다시 승인·게시할 때까지 v${h.published_version} 그대로입니다.` : "저장했습니다(새 버전이 남았습니다).");
      await load();
    } catch (err) {
      btn.disabled = false;
      if (err.status === 409 && confirm(`${err.message}\n\n지금 버전을 다시 불러올까요? (저장하지 않은 수정은 사라집니다)`)) return load();
      toast(err.message, true);
    }
  }

  async function setStatus(action) {
    if (dirty && !confirm("저장하지 않은 수정이 있습니다. 저장하지 않고 진행할까요?")) return;
    if (action === "reopen" && h.published_version && !confirm(EDIT_AFTER_PUBLISH)) return;
    let name = reviewer();
    if (action === "approve" && !name) {
      name = (prompt("승인하는 전임자 이름을 적어 주세요.") || "").trim();
      if (!name) return;
      setReviewer(name);
    }
    let override = "";
    if (action === "approve") {
      let ready;
      try { ready = await api.get(`/projects/${pid}/handover/readiness`); } catch (err) { return toast(err.message, true); }
      override = await approveDialog(ready);
      if (override === null) return;
    }
    if (action === "publish" && !confirm("후임자 화면(업무 달력·질의응답·업무매뉴얼)에 이 버전을 게시합니다.")) return;
    try {
      await api.post(`/projects/${pid}/handover/status`, { action, author: name, base_version: h.version_no, override });
      toast({ approve: "승인했습니다.", publish: "후임자에게 게시했습니다.", reopen: "검토를 다시 열었습니다." }[action]);
      await load();
      refreshNav();
    } catch (err) { toast(err.message, true); }
  }

  // 승인 전 점검: 확인하지 않은 검증 필요·충돌·누락이 있으면 목록을 보여 주고(눌러서 그 항목으로), 그대로 승인하려면 사유를 받는다.
  // 돌려주는 값: 사유(없으면 "") · 취소하면 null
  function approveDialog(ready) {
    return new Promise((resolve) => {
      const w = ready.warnings;
      modal("승인 전 점검", (body, close) => {
        mount(body, html`<div class="stack" style="gap:10px">
          ${ready.blocking.length ? html`
            <div class="notice warn small">확인하지 않은 항목이 <b>${ready.blocking.length}개</b> 있습니다. 눌러서 그 항목으로 가 확인하거나 고치세요.</div>
            <div class="stack" style="gap:4px;max-height:260px;overflow:auto">${ready.blocking.map((b, i) => html`
              <button type="button" class="hit-pick" data-go="${i}"><div class="small"><b>${b.section_title}</b>
                ${b.flags.map((f) => html` <span class="badge ${FLAG[f]?.[0] || "muted"}">${FLAG[f]?.[1] || f}</span>`)}</div>
                <div class="tiny muted">${b.text}</div></button>`)}</div>
            <div class="field"><label for="ap-reason">그래도 지금 승인하려면 사유를 적으세요(버전 기록과 한글 문서에 남습니다)</label>
              <input class="input" id="ap-reason" maxlength="300" placeholder="예: 충돌한 기한은 후임자와 함께 확인 예정"></div>`
          : html`<div class="notice ok small">확인할 곳(검증 필요·충돌·누락)이 모두 정리되었습니다.</div>`}
          <div class="tiny muted">참고: 확인함 표시 안 한 항목 ${w.unconfirmed}개 · 검토 완료 안 한 섹션 ${w.unreviewed_sections.length}개 · 출처 없는 자동 항목 ${w.uncited}개${w.stale ? ` · 원문이 바뀐 출처가 있는 항목 ${w.stale}개` : ""}${ready.questions_open ? ` · 답 기다리는 질문 ${ready.questions_open}개` : ""}</div>
          ${info.predecessor && info.successor ? "" : html`<div class="notice small">전임자·후임자 이름이 비어 있으면 한글 문서의 서명란도 비어 나옵니다. <button type="button" class="btn ghost sm" id="ap-info">지금 적기</button></div>`}
          <div class="foot"><button type="button" class="btn" id="ap-cancel">취소</button><button type="button" class="btn primary" id="ap-ok">승인</button></div></div>`);
        if ($("#ap-info", body)) $("#ap-info", body).onclick = () => {
          close();
          resolve(null);
          openInfo("predecessor");
        };
        $("#ap-cancel", body).onclick = () => { close(); resolve(null); };
        $("#ap-ok", body).onclick = () => {
          const reason = ($("#ap-reason", body)?.value || "").trim();
          if (ready.blocking.length && !reason) return toast("확인하지 않은 항목을 남기고 승인하려면 사유를 적어 주세요.", true);
          close();
          resolve(reason);
        };
        $$("[data-go]", body).forEach((b) => (b.onclick = () => {
          const item = ready.blocking[Number(b.dataset.go)];
          close();
          resolve(null);
          goToItem(item.section, item.id);
        }));
      });
    });
  }

  function goToItem(key, id) {
    go(key);
    const si = sections.findIndex((s) => s.key === key);
    const ii = si < 0 ? -1 : sections[si].items.findIndex((it) => it.id === id);
    const row = ii < 0 ? null : $(`[data-item="${si}:${ii}"]`);
    if (!row) return;
    row.scrollIntoView({ block: "center" });
    row.classList.add("flash");
    setTimeout(() => row.classList.remove("flash"), 2000);
  }

  // ───────── 초안 만들기 ─────────
  async function generateDialog(only = null) {
    if (dirty && !confirm("저장하지 않은 수정이 있습니다. 버리고 다시 만들까요?")) return;
    if (h.published_version && ["published", "acknowledged"].includes(h.status) && !confirm(EDIT_AFTER_PUBLISH)) return;
    let opts;
    try { opts = await aiOptions(true); } catch (err) { return toast(err.message, true); }
    modal(only ? (only.length > 1 || !sections.some((x) => x.key === only[0]) ? "섹션 만들기" : "섹션 다시 만들기") : (h.exists ? "초안 다시 만들기" : "인수인계서 초안 만들기"), (body, close) => {
      mount(body, html`<form id="gen-form" class="stack" style="gap:12px">
        ${caps?.features?.draft && !caps.features.draft.available ? html`<div class="notice small"><b>AI 없이 바로 만들 수 있습니다.</b> 자료의 문장·날짜·연락처를 그대로 정리합니다. 문장 다듬기만 AI 연결이 필요합니다. <a href="/settings">AI 설정 →</a></div>` : ""}
        <div class="field"><label for="gen-ai">쓸 AI</label>${aiSelect("gen-ai", opts, "", "draft")}
          <div class="tiny muted" id="gen-ai-note"></div></div>
        ${only ? html`<div class="small">만들 섹션: <b>${only.map((k) => h.section_info?.[k]?.title || k).join(", ")}</b> — 다른 섹션(고친 내용 포함)은 그대로 둡니다.</div>` : html`
          <div class="field"><label>섹션 ${h.sections.length}개 <span class="tiny muted" style="font-weight:400">— 표준 서식에 이 자료에 맞춰 추천한 섹션을 더했습니다</span></label>
            <div class="chips">${h.sections.map((s) => html`<label class="chip on" style="cursor:pointer"><input type="checkbox" data-gsec="${s.key}" checked hidden>${s.title}${s.mode === "rules" ? html`<span class="faint">(자료 그대로)</span>` : ""}${s.core === false ? html`<span class="faint">(업무별)</span>` : ""}</label>`)}</div>
            <div class="tiny muted">연락망·문서 목록·폴더·예산은 정확성을 위해 늘 자료 그대로 정리합니다. 섹션을 더하거나 빼려면 <button type="button" class="link-btn" id="gen-plan">섹션 구성</button>을 여세요.</div></div>
          <details><summary class="small">인계·인수 정보</summary>
            <div class="info-grid" style="margin-top:8px">${INFO.map(([k, l]) => html`<div class="field"><label>${l}</label><input class="input" data-ginfo="${k}" value="${info[k] || ""}" type="${k === "date" ? "date" : "text"}"></div>`)}</div></details>`}
        ${h.exists ? html`<label class="check small"><input type="checkbox" id="gen-keep" checked> 고치거나 확인한 항목은 그대로 두기</label>
          <div class="notice small">지금 내용은 버전 기록에 남아 있어 언제든 복원할 수 있습니다. AI 를 고르면 자동 정리한 초안이 먼저 나오고, AI 가 다듬는 사이에도 검토할 수 있습니다.</div>` : ""}
        <div class="foot"><button type="button" class="btn" id="gen-cancel">취소</button><button class="btn primary">만들기</button></div>
      </form>`);
      const note = () => {
        const v = $("#gen-ai", body).value || opts.tasks?.draft || opts.active;  // 비우면 기능별 AI(초안) → 지금 쓰는 AI
        const o = opts.options.find((x) => x.key === v);
        const txt = !picksAI($("#gen-ai", body).value, opts, "draft") || !o || o.kind === "none" ? "자료에서 찾은 문장·표·날짜·연락처를 그대로 정리합니다(몇 초 · AI 없이)."
          : o.kind === "local" ? "이 PC 에서 실행합니다(자료가 밖으로 나가지 않음). CPU 는 섹션마다 약 1분, GPU 는 10~20초 걸립니다. 처음이면 모델을 내려받습니다."
            : o.external ? "다른 PC 의 LLM 서버로 보냅니다. 개인정보를 [인물1] 같은 가명으로 바꿔 보내고 답에서 되돌립니다(섹션마다 몇 초~십여 초)."
              : "이 PC 의 LLM 서버(GPU)로 보냅니다. 자료가 이 PC 밖으로 나가지 않습니다(섹션마다 몇 초~십여 초).";
        $("#gen-ai-note", body).textContent = txt;
      };
      $("#gen-ai", body).onchange = note;
      bindAiSelect($("#gen-ai", body), opts, "draft");
      note();
      $$("[data-gsec]", body).forEach((c) => (c.closest("label").onclick = (e) => { e.preventDefault(); c.checked = !c.checked; c.closest("label").classList.toggle("on", c.checked); }));
      $("#gen-cancel", body).onclick = close;
      if ($("#gen-plan", body)) $("#gen-plan", body).onclick = () => { close(); planDialog(); };
      $("#gen-form", body).onsubmit = async (e) => {
        e.preventDefault();
        const keys = only || $$("[data-gsec]", body).filter((c) => c.checked).map((c) => c.dataset.gsec);
        if (!keys.length) return toast("섹션을 하나 이상 고르세요.", true);
        const all = !only && keys.length === h.sections.length;
        $$("[data-ginfo]", body).forEach((el) => (info[el.dataset.ginfo] = el.value));
        close();
        dirty = false;  // 앞에서 '버리고 다시 만들기'에 동의했다 — 끝나면 결과를 불러온다(그사이 고치면 다시 수정 상태가 된다)
        try {
          const r = await api.post(`/projects/${pid}/handover/generate`, { profile: $("#gen-ai", body).value || null,
            sections: all ? [] : keys, info, author: reviewer(), keep_edits: $("#gen-keep", body)?.checked ?? true });
          follow(r.job);
        } catch (err) { toast(err.message, true); }
      };
    });
  }

  // 만드는 중인 초안을 지켜본다 — 이 화면에서 시작했든, 도우미에서 맡겼든, 떠났다 돌아왔든 같다
  let followId = 0;
  async function follow(job) {
    if (stopped || followId === job.id) return;
    followId = job.id;
    jobRunning = true;
    let ruled = false;
    const show = (j) => {
      const box = $("#job");
      if (box) mount(box, html`<div class="job" style="margin-bottom:12px"><div class="row"><b>인수인계서 초안</b><span class="spacer"></span>
        <span class="small muted">${Math.round((j.progress || 0) * 100)}%</span></div>${progressBar(j.progress)}<div class="msg">${j.message}</div>
        <div class="tiny faint">다른 화면으로 옮기거나 창을 닫아도 계속 만듭니다. 진행은 오른쪽 아래 도우미에서도 보입니다.</div></div>`);
      if (!ruled && (j.message || "").startsWith("규칙 초안 저장")) {  // 규칙 초안을 먼저 보여 줘 AI 가 도는 사이 검토하게 한다
        ruled = true;
        if (!dirty) load().then(() => show(j));
      }
    };
    show(job);
    const final = await waitJob(job.id, (j) => (stopped ? false : show(j)), 900);
    jobRunning = false;
    followId = 0;
    if (stopped) return;
    toast(final.status === "done" ? final.message : `초안 만들기 실패: ${final.message}`, final.status !== "done");
    if (dirty) {  // 고치던 내용은 그대로 두고, 저장하면 서버가 AI 결과와 합친다(작업이 실패해도 지우지 않는다)
      if (final.status === "done") toast("AI 다듬기가 끝났습니다. [저장]하면 지금 고친 내용이 AI 결과와 합쳐집니다.");
      $("#job") && mount($("#job"), "");
      return refreshNav();
    }
    await load();
    refreshNav();
  }

  // ───────── 출처 붙이기 ─────────
  function citeDialog(key) {
    const [, it] = at(key);
    modal("출처 붙이기", (body, close) => {
      mount(body, html`<div class="stack" style="gap:10px">
        <form class="searchbar" id="cs-form"><input class="input" id="cs-q" placeholder="근거가 될 내용을 찾아보세요" value="${it.text.slice(0, 40)}"><button class="btn primary">찾기</button></form>
        <div id="cs-hits" class="stack" style="gap:6px"></div>
        <div class="foot"><button class="btn" id="cs-close">닫기</button></div></div>`);
      $("#cs-close", body).onclick = close;
      const run = async () => {
        const q = $("#cs-q", body).value.trim();
        if (!q) return;
        const box = $("#cs-hits", body);
        mount(box, html`<div class="muted small">찾는 중…</div>`);
        try {
          const r = await api.get(`/projects/${pid}/search?${new URLSearchParams({ q, mode: "hybrid", mask: "false" })}`);
          mount(box, r.hits.length ? html`${r.hits.slice(0, 8).map((x, i) => html`<button type="button" class="hit-pick" data-pick="${i}">
            <div class="small"><b>${x.filename}</b> <span class="muted">${x.label}</span></div><div class="tiny muted">${x.text.slice(0, 160)}</div></button>`)}`
            : html`<div class="muted small">맞는 내용이 없습니다.</div>`);
          $$("[data-pick]", box).forEach((b) => (b.onclick = () => {
            const x = r.hits[Number(b.dataset.pick)];
            it.citations.push({ document_id: x.document_id, chunk_id: x.chunk_id, seg: x.seg_start, label: x.label, rel_path: x.rel_path,
              quote: x.text.slice(0, 220), kind: "" });
            markDirty();
            close();
            redrawSections();
            toast("출처를 붙였습니다. 저장하면 남습니다.");
          }));
        } catch (err) { mount(box, html`<div class="notice fail">${err.message}</div>`); }
      };
      $("#cs-form", body).onsubmit = (e) => { e.preventDefault(); run(); };
      run();
    }, { wide: true });
  }

  // ───────── 내려받기 ─────────
  function downloadsDialog() {
    const base = `/api/projects/${pid}`;
    // 게시 뒤 다시 만들거나 고쳤으면(지금 버전 > 게시한 버전) 어느 버전으로 받을지 고른다 — 기본은 지금 버전
    const newer = h.published_version && h.version_no > h.published_version;
    const files = (current) => {
      const v = (url) => url + (url.includes("?") ? "&" : "?") + (current ? "current=true" : "published=true");
      return [
        [v(`${base}/handover/export?format=hwpx`), "인수인계서 — 한글(HWPX)", "사무 인계·인수서 서식, 항목마다 출처, 끝에 인계자·인수자·입회자 서명란"],
        [v(`${base}/handover/export?format=md`), "인수인계서 — 마크다운", "다른 문서·AI 도구에 붙여 넣기 좋은 글"],
        [v(`${base}/calendar.ics`), "업무 달력 — iCalendar(ICS)", "Outlook·구글·네이버 달력으로 가져오기(해마다 하는 일은 반복, 마감은 사흘 전 알림)"],
        [v(`${base}/handover/contacts.xlsx`), "연락망 — 엑셀", "소속·직·성명·전화·이메일·담당 업무·출처"],
        [v(`${base}/handover/report?format=hwpx`), "인수인계 완료 보고 — 기안문 초안(한글)", "인계·인수 내용, 주요 인계 사항, 현안, 미해결 사항, 붙임"],
        [v(`${base}/handover/package`), "결과물 묶음 — ZIP", "위 파일을 한 번에. 압축을 풀어 읽는 파일이라 프로그램으로 가져올 수는 없습니다"],
      ];
    };
    modal("내려받기", (body, close) => {
      mount(body, html`<div class="stack" style="gap:8px">
        ${newer ? html`<div class="row small" style="gap:12px;flex-wrap:wrap" role="radiogroup" aria-label="내려받을 버전">
            <label class="check small"><input type="radio" name="dl-ver" value="current" checked>지금 버전 v${h.version_no}</label>
            <label class="check small"><input type="radio" name="dl-ver" value="published">후임자에게 게시한 버전 v${h.published_version}</label></div>` : ""}
        <div class="small muted" id="dl-basis"></div>
        <div id="dl-style"></div>
        <button type="button" class="hit-pick" id="dl-move" style="text-align:left"><div class="small"><b>후임자 PC 로 옮기는 파일 — 옮기기 파일(.baton.zip)</b></div><div class="tiny muted">후임자가 프로그램에서 이어 씁니다. 원본·개인정보가 함께 담깁니다</div></button>
        <div class="stack" style="gap:8px" id="dl-files"></div>
        <div class="foot"><button class="btn" id="dl-close">닫기</button></div></div>`);
      const draw = () => {
        const current = !h.published_version || ($('input[name="dl-ver"]:checked', body)?.value || "current") === "current";
        $("#dl-basis", body).textContent = !h.published_version ? `지금 버전 v${h.version_no} 기준입니다(아직 게시 전).`
          : current ? `지금 버전 v${h.version_no} 기준입니다${newer ? `(후임자 화면은 다시 게시할 때까지 v${h.published_version})` : ""}.`
          : `게시한 버전 v${h.published_version} 기준입니다(후임자가 보는 내용).`;
        mount($("#dl-files", body), html`${files(current).map(([href, label, desc]) => html`<a class="hit-pick" href="${href}"><div class="small"><b>${label}</b></div><div class="tiny muted">${desc}</div></a>`)}`);
      };
      body.querySelectorAll('input[name="dl-ver"]').forEach((r) => { r.onchange = draw; });
      draw();
      $("#dl-close", body).onclick = close;
      docStyleLine($("#dl-style", body), pid);
      $("#dl-move", body).onclick = () => { close(); packageDialog(pid, project.stats?.pii); };
    });
  }

  // ───────── 버전 기록 · 비교 · 복원 ─────────
  function historyDialog() {
    modal("버전 기록", (body, close) => {
      mount(body, html`<div class="stack" style="gap:10px">
        <div class="small muted">생성·저장·승인·게시·복원 때마다 그때의 내용 전체를 남깁니다. 지금 내용과 비교하거나 이전 버전으로 되돌릴 수 있습니다.
          <a href="/p/${pid}/versions?doc=handover" data-close-hist>모델별 차이를 나란히 보기 →</a></div>
        <div class="table-wrap"><table class="tbl"><thead><tr><th>버전</th><th>한 일</th><th>누가</th><th>언제</th><th></th></tr></thead><tbody>
          ${h.revisions.map((r) => html`<tr><td><b>v${r.version_no}</b>${r.version_no === h.published_version ? html` <span class="badge info">게시</span>` : ""}</td>
            <td class="small">${r.action_label}<div class="tiny faint">${r.comment}</div><div class="tiny muted">${(r.models || []).map((m) => m.label).join(" + ")}</div></td><td class="small">${r.author || "-"}</td>
            <td class="tiny nowrap">${fmtDate(r.created_at)}</td>
            <td class="nowrap">${r.version_no !== h.version_no ? html`<button class="btn sm" data-diff="${r.version_no}">지금과 비교</button>
              <a class="btn ghost sm" href="/p/${pid}/versions?doc=handover&a=${r.version_no}&b=${h.version_no}" data-close-hist>나란히</a>
              <button class="btn ghost sm" data-restore="${r.version_no}">복원</button>` : html`<span class="tiny muted">지금</span>`}</td></tr>`)}
        </tbody></table></div>
        <div id="diff-box"></div>
        <div class="foot"><button class="btn" id="hist-close">닫기</button></div></div>`);
      $("#hist-close", body).onclick = close;
      $$("[data-close-hist]", body).forEach((a) => a.addEventListener("click", () => close()));
      $$("[data-diff]", body).forEach((b) => (b.onclick = async () => {
        const d = await api.get(`/projects/${pid}/handover/diff?a=${b.dataset.diff}`);
        mount($("#diff-box", body), diffView(d));
      }));
      $$("[data-restore]", body).forEach((b) => (b.onclick = async () => {
        if (!confirm(`v${b.dataset.restore} 버전으로 되돌릴까요? 지금 내용도 버전 기록에 남습니다.`)) return;
        try {
          await api.post(`/projects/${pid}/handover/restore`, { version_no: Number(b.dataset.restore), author: reviewer() });
          close();
          toast("복원했습니다.");
          load();
        } catch (err) { toast(err.message, true); }
      }));
    }, { wide: true });
  }

  function diffView(d) {
    const s = d.summary;
    const ops = (r) => {
      // 문장을 거의 새로 쓴 경우 글자 단위 표시는 읽기 어렵다 → 이전·이후를 나란히
      const same = r.ops.filter(([t]) => t === "equal").reduce((n, [, x]) => n + x.length, 0);
      if (same < 0.4 * Math.max(r.old.length, r.new.length)) {
        return html`<s class="faint">${r.old}</s><br>${r.new}`;
      }
      return raw(r.ops.map(([t, x]) => t === "equal" ? esc(x) : t === "insert" ? `<mark class="ins">${esc(x)}</mark>` : `<mark class="del">${esc(x)}</mark>`).join(""));
    };
    return html`<div class="card" style="padding:12px">
      <div class="row small" style="margin-bottom:8px"><b>v${d.a} → v${d.b}</b><span class="badge warn">바뀜 ${s.changed}</span><span class="badge ok">추가 ${s.added}</span>
        <span class="badge fail">삭제 ${s.removed}</span><span class="muted">그대로 ${s.unchanged}</span></div>
      ${d.sections.filter((sec) => sec.rows.some((r) => r.type !== "unchanged")).map((sec) => html`
        <div class="small" style="font-weight:700;margin:10px 0 4px">${sec.title}</div>
        ${sec.rows.filter((r) => r.type !== "unchanged").map((r) => html`<div class="diff-row ${r.type}">
          <span class="badge ${{ changed: "warn", added: "ok", removed: "fail" }[r.type]}">${{ changed: "바뀜", added: "추가", removed: "삭제" }[r.type]}</span>
          <span>${r.type === "changed" ? ops(r) : r.type === "added" ? r.new : html`<s>${r.old}</s>`}</span></div>`)}`)}
      ${s.changed + s.added + s.removed === 0 ? html`<div class="muted small">차이가 없습니다.</div>` : ""}</div>`;
  }

  const onLeave = (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } };
  window.addEventListener("beforeunload", onLeave);
  await load();
  keepView?.(() => ({ view, filter, month }));
  try {
    const p = await api.get(`/projects/${pid}`);
    if (p.job && p.job.kind === "handover") follow(p.job);
  } catch { /* 상태를 못 읽어도 화면은 쓸 수 있다 */ }
  // 도우미의 [결과 보기]·[화면에서 보기]: 그 검토 작업의 창을 다시 연다(진행 중이면 이어서, 끝났으면 결과를)
  const reviewJob = Number(query.get("review"));
  if (reviewJob) {
    setUrl(`/p/${pid}/handover`);
    api.get(`/jobs/${reviewJob}`).then((j) => { if (!stopped && j.kind === "review" && j.project_id === pid) reviewDialog(j.meta?.section || "", j); })
      .catch((err) => toast(err.message, true));
  }
  const onStarted = (e) => { if (e.detail.project_id === pid && e.detail.kind === "handover") follow(e.detail); };  // 도우미에서 맡긴 초안
  window.addEventListener(jobs.JOB_STARTED, onStarted);
  headTimer = setTimeout(watchHead, 15000);
  return () => {
    stopped = true;
    clearTimeout(headTimer);
    window.removeEventListener(jobs.JOB_STARTED, onStarted);
    window.removeEventListener("beforeunload", onLeave);
    document.removeEventListener("pointerdown", onPointerDown, true);
    document.removeEventListener("pointerup", onPointerUp, true);
  };
}
