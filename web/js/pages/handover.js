// ④ 인수인계서: 초안 만들기(규칙 · LLM 서버 · 외부 LLM API) → 항목 검토·수정(출처 확인) → 승인 → 후임자에게 게시
//    → 판 기록(비교·복원) → 내려받기(한글 HWPX · 마크다운). 섹션마다 AI 검토(출처 대조 제안),
//    같은 망의 다른 PC 에서 새 판을 저장하면 알려 준다(덮어쓰기는 서버가 base_version 으로 막는다)
import { api, waitJob } from "../api.js";
import { aiOptions, aiSelect, capabilities, picksAI, reviewer, setReviewer, showSource, sourceChips } from "../ai.js";
import { handoffDialog, packageDialog } from "../handoff.js";
import { $, $$, esc, fmtDate, html, icon, modal, mount, progressBar, raw, ring, stepper, toast, pageChip } from "../ui.js";

const FLAG = {
  unverified: ["fail", "검증 필요", "AI 가 쓴 숫자·날짜·이름이 근거 원문에 없습니다. 원문과 대조하세요."],
  conflict: ["warn", "충돌", "문서마다 날짜·연락처가 다릅니다."],
  uncertain: ["warn", "불확실", "'~것 같음', '미정', '확인 필요' 같은 표현이 있습니다."],
  memo_only: ["ready", "개인메모 근거", "공식 문서가 아니라 개인 메모에서만 나온 내용입니다."],
  missing: ["muted", "누락", "자료에서 근거를 찾지 못했습니다. 직접 채우거나 '해당사항 없음'으로 고치세요."],
};
const ORIGIN = { llm: ["info", "AI"], rule: ["muted", "자동 정리"], user: ["ok", "직접 작성"] };
const EDIT_AFTER_PUBLISH = "이미 후임자에게 게시한 인수인계서입니다.\n\n계속하면 '검토 중'으로 돌아갑니다. 후임자 화면은 다시 승인·게시할 때까지 지금 게시한 판 그대로입니다.\n\n이어받은 분(후임자)이라면 [취소]를 누르고 후임자 홈을 쓰세요.";
const STATUS = { draft: ["muted", "초안"], in_review: ["warn", "검토 중"], approved: ["ok", "승인"], published: ["info", "게시"],
  acknowledged: ["ok", "인수 확인"] };
const INFO = [["org", "기관"], ["dept", "부서"], ["task", "담당 업무"], ["predecessor", "전임자(인계자)"], ["successor", "후임자(인수자)"], ["witness", "입회자(감독자)"], ["date", "인계일"]];
const STEPS = [["draft", "초안"], ["in_review", "전임자 검토·수정"], ["approved", "승인"], ["published", "후임자에게 게시"],
  ["acknowledged", "후임자 인수 확인"]];

export async function render(main, { project, refreshNav }) {
  const pid = project.id;
  let h = null;
  let sections = [];
  let info = {};
  let dirty = false;
  let filter = "all";
  let stopped = false;
  let caps = null;
  const expanded = new Set();
  const clone = (x) => JSON.parse(JSON.stringify(x));

  async function load() {
    [h, caps] = await Promise.all([api.get(`/projects/${pid}/handover`), capabilities().catch(() => null)]);
    sections = h.exists ? clone(h.content.sections) : [];
    info = clone(h.info || {});
    dirty = false;
    draw();
  }

  function markDirty() {
    dirty = true;
    const bar = $("#save-bar");
    if (bar) bar.classList.remove("hidden");
  }

  // ───────── 그리기 ─────────
  function draw() {
    mount(main, html`
      <div class="page-head">
        <div>
          ${pageChip("handover")}<h1>인수인계서</h1>
          <p class="sub">자료에 근거한 초안을 만들고, 전임자가 항목마다 출처를 확인·수정한 뒤 승인해 후임자에게 게시합니다.</p>
        </div>
        <div class="actions">
          ${h.exists ? html`
            <button class="btn" id="history">판 기록 ${h.revisions.length}</button>
            <button class="btn" id="downloads" title="인수인계서(한글·마크다운) · 업무 달력 · 연락망 · 완료 보고 · 옮기기 파일">내려받기</button>` : ""}
          <button class="btn primary" id="generate">${h.exists ? "다시 만들기" : "초안 만들기"}</button>
        </div>
      </div>
      <div id="job"></div>
      <div id="remote"></div>
      ${h.exists ? statusCard() : emptyCard()}
      ${h.exists ? handoffCard() : ""}
      ${h.exists ? html`
        <div class="ho-layout">
          <nav class="ho-toc" id="toc" aria-label="섹션 목차">${tocHtml()}</nav>
          <div class="stack" style="gap:16px">
            ${infoCard()}
            <div class="row">
              <div class="tabs" id="filter">
                ${[["all", "전체"], ["flagged", `확인할 곳 ${flaggedCount()}`], ["todo", "확인 안 한 항목"]].map(([k, l]) =>
                  html`<button class="${filter === k ? "on" : ""}" data-filter="${k}">${l}</button>`)}
              </div>
              <span class="spacer"></span>
              <span class="tiny muted">꼭 볼 곳은 [확인할 곳]입니다. 나머지는 훑어보고, 맞으면 왼쪽 칸에 표시하세요 · 항목을 누르면 고칩니다 · 출처를 누르면 원문이 옆에 열립니다
                ${project.questions_open ? html` · <a href="#/p/${pid}/questions">전임자 질문 ${project.questions_open}개가 답을 기다립니다 →</a>` : ""}</span>
            </div>
            <div class="stack" style="gap:16px" id="sections">${sections.map(sectionCard)}</div>
          </div>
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
    return html`<div class="card empty" style="padding:40px 20px">
      <div style="font-size:16px;font-weight:700;margin-bottom:6px">아직 인수인계서 초안이 없습니다</div>
      <div class="muted small" style="margin-bottom:14px">올린 자료에서 담당 사무·현안·시기별 할 일·관계자·노하우를 찾아 사무 인계·인수서 서식으로 정리합니다.<br>
        AI 없이도 바로 만들 수 있습니다(자료의 문장·날짜·연락처를 그대로 정리). AI 를 연결하면 문장을 다듬습니다.</div>
      <button class="btn primary" id="generate2">초안 만들기</button></div>`;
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
      <div class="row" style="gap:8px"><button class="btn ${h.status === "published" ? "primary" : ""}" id="handoff">후임자에게 넘기는 방법</button><a class="btn" href="#/p/${pid}/home">후임자 홈</a></div></div>`;
  }

  function statusCard() {
    const st = h.stats;
    const [cls, label] = STATUS[h.status] || ["muted", h.status];
    const flagChips = Object.entries(st.flags).filter(([, n]) => n);
    const pct = (a, b) => (b ? a / b : 0);
    return html`<section class="card" style="margin-bottom:4px">
      <div class="ho-hero">
        <div>${stepper(STEPS, h.status, { complete: h.status === "acknowledged" })}</div>
        <div class="row" style="justify-content:flex-end">
          <label class="small muted" for="reviewer">검토자</label>
          <input class="input" id="reviewer" value="${reviewer()}" placeholder="이름" style="width:120px;height:36px">
          ${h.status === "approved" ? html`<button class="btn primary" data-action="publish">후임자에게 게시</button>` : ""}
          ${["draft", "in_review"].includes(h.status) ? html`<button class="btn primary" data-action="approve" title="저장한 내용을 전임자가 확인했다고 표시">승인</button>` : ""}
          ${["approved", "published", "acknowledged"].includes(h.status) ? html`<button class="btn" data-action="reopen">검토 다시 열기</button>` : ""}
        </div>
      </div>
      <div class="ho-metrics">
        <div class="ho-metric">${ring(pct(st.cited, st.items), { label: `${Math.round(100 * pct(st.cited, st.items))}` })}<div><b>${st.cited}<small class="muted" style="font-size:14px">/${st.items}</small></b><span>출처가 붙은 항목(%)</span></div></div>
        <div class="ho-metric">${ring(pct(st.confirmed, st.items), { label: `${Math.round(100 * pct(st.confirmed, st.items))}` })}<div><b>${st.confirmed}</b><span>전임자가 확인한 항목</span></div></div>
        <div class="ho-metric">${ring(pct(st.reviewed, st.sections), { label: `${st.reviewed}` })}<div><b>${st.reviewed}<small class="muted" style="font-size:14px">/${st.sections}</small></b><span>검토 끝낸 섹션</span></div></div>
        <div class="ho-metric"><div style="display:grid;gap:4px">${flagChips.length ? flagChips.map(([f, n]) => html`<span class="flag ${FLAG[f][0]}" title="${FLAG[f][2]}">${FLAG[f][1]} ${n}</span>`)
          : html`<span class="flag muted">표시 없음</span>`}</div></div>
      </div>
      <div class="row tiny faint" style="margin-top:14px"><span class="badge ${cls}">${label}</span><b class="small" style="color:var(--ink)">v${h.version_no}</b>
        ${h.published_version ? html`<span class="badge info">후임자 화면: 게시한 판 v${h.published_version}</span>` : html`<span class="badge outline">아직 게시 전</span>`}
        ${h.approved_by ? html`<span>승인 ${h.approved_by} · ${fmtDate(h.approved_at)}</span>` : ""}
        <span>· AI 작성 ${st.ai_items}개 · 만든 방법: ${(h.generated_with || "-").split(", ").map((x) => (x === "rules" ? "자동 정리" : x.split(":")[0])).join(" + ")}</span></div>
    </section>`;
  }

  // 오른쪽 목차: 섹션마다 확인 진행 고리 · 확인할 곳 수(누르면 그 섹션으로)
  function tocHtml() {
    return html`<h3>섹션</h3>${sections.map((sec, si) => {
      const n = sec.items.length;
      const done = sec.items.filter((it) => it.review === "confirmed").length;
      const look = sec.items.filter(needsLook).length;
      return html`<a class="toc-link ${sec.review === "reviewed" ? "done" : ""}" href="#sec-${sec.key}" data-toc="${sec.key}">
        <span class="toc-ring">${ring(sec.review === "reviewed" ? 1 : n ? done / n : 0, { size: 22, stroke: 3 })}</span>
        <span class="t">${si + 1}. ${sec.title}</span>
        <span class="c">${look ? html`<span class="flag warn">${look}</span>` : ""}${n}</span></a>`;
    })}`;
  }

  function infoCard() {
    return html`<details class="card" id="info-card" style="padding:12px 16px" ${info.predecessor && info.successor ? "" : "open"}>
      <summary class="small" style="cursor:pointer;font-weight:700">인계·인수 정보 <span class="muted" style="font-weight:400">${INFO.map(([k]) => info[k]).filter(Boolean).join(" · ")}</span></summary>
      <div class="info-grid" style="margin-top:10px">${INFO.map(([k, l]) => html`
        <div class="field"><label for="info-${k}">${l}</label><input class="input" id="info-${k}" data-info="${k}" value="${info[k] || ""}" type="${k === "date" ? "date" : "text"}"></div>`)}
      </div></details>`;
  }

  function visible(it) {
    if (filter === "flagged") return needsLook(it);
    if (filter === "todo") return it.review !== "confirmed";
    return true;
  }

  function sectionCard(sec, si) {
    const items = sec.items.map((it, ii) => [it, ii]).filter(([it]) => visible(it));
    const by = sec.generated_by && sec.generated_by !== "rules" ? sec.generated_by.split(":")[0] : "";
    return html`<section class="card ho-sec ${sec.review === "reviewed" ? "reviewed" : ""}" id="sec-${sec.key}">
      <div class="card-head">
        <span class="sec-no">${si + 1}</span><h2>${sec.title}</h2>
        ${by ? html`<span class="badge info" title="${sec.generated_by}">AI · ${by}</span>` : html`<span class="badge muted" title="자료의 문장·표·날짜를 AI 없이 그대로 정리했습니다">자동 정리</span>`}
        <span class="count">${sec.items.length}개</span>
        <div class="right">
          <button class="btn ghost sm" data-review="${sec.key}" title="항목을 출처 원문과 대조해 맞지 않는 곳·고칠 문장을 제안합니다(저장된 판 기준)">${caps?.features?.review?.available ? "AI 검토" : "숫자·날짜 대조"}</button>
          <button class="btn ghost sm" data-regen="${sec.key}" title="이 섹션만 다시 만듭니다(다른 섹션은 그대로)">다시 만들기</button>
          <label class="check small"><input type="checkbox" data-sec-review="${si}" ${sec.review === "reviewed" ? "checked" : ""}> 검토 완료</label>
        </div>
      </div>
      ${sec.notice ? html`<div class="notice warn small" style="margin-bottom:10px">${sec.notice}</div>` : ""}
      <div class="ho-items">${items.length ? items.map(([it, ii]) => itemRow(sec, si, it, ii)) : html`<div class="tiny muted" style="padding:6px 0">이 조건에 맞는 항목이 없습니다.</div>`}</div>
      <div class="row" style="margin-top:8px"><button class="btn ghost sm" data-add="${si}">+ 항목 추가</button></div>
    </section>`;
  }

  function itemRow(sec, si, it, ii) {
    const when = sec.key === "schedule" ? (it.data?.display || "시기 미정") : "";
    const notes = [it.data?.unverified, it.data?.uncertain, ...(it.data?.conflicts || [])].filter(Boolean);
    const key = `${si}:${ii}`;
    return html`<div class="ho-item ${it.flags.includes("missing") ? "missing" : ""} ${it.review === "confirmed" ? "confirmed" : ""}" data-item="${key}">
      <input type="checkbox" class="ho-check" data-confirm="${key}" ${it.review === "confirmed" ? "checked" : ""} title="확인함" aria-label="확인함">
      <div class="ho-body">
        <div class="ho-text" tabindex="0" role="button" data-edit="${key}" title="눌러서 고치기">${when ? html`<span class="when">${when}</span>` : ""}${it.text}</div>
        <div class="row ho-meta">
          <span class="badge ${ORIGIN[it.origin]?.[0] || "muted"}">${ORIGIN[it.origin]?.[1] || it.origin}</span>
          ${it.review === "edited" || it.data?.original_text ? html`<span class="badge outline" title="${it.data?.original_text ? "원래 문장: " + it.data.original_text : ""}">고침</span>` : ""}
          ${it.flags.map((f) => FLAG[f] ? html`<span class="badge ${FLAG[f][0]}" title="${FLAG[f][2]}">${FLAG[f][1]}</span>` : "")}
          ${it.data?.citation_repaired ? html`<span class="badge outline" title="AI 가 붙인 근거 번호가 문장과 맞지 않아 가장 많이 겹치는 근거로 바로잡았습니다">출처 보정</span>` : ""}
          ${(it.citations || []).some((c) => c.stale) ? html`<span class="badge warn" title="출처를 붙인 뒤 원문 파일이 바뀌었거나 지워졌습니다. 원문과 다시 대조하세요.">원문 바뀜</span>` : ""}
          <span class="srcs">${sourceChips(it.citations, expanded.has(key) ? 99 : 3)}</span>
          <span class="spacer"></span>
          <button class="btn ghost sm" data-cite="${key}" title="검색해서 출처 붙이기">출처 추가</button>
          <button class="btn ghost sm" data-del="${key}" title="항목 지우기" aria-label="항목 지우기">✕</button>
        </div>
        ${notes.length ? html`<div class="tiny ho-note">${notes.join(" · ")}</div>` : ""}
      </div>
    </div>`;
  }

  // ───────── 동작 ─────────
  const at = (key) => { const [si, ii] = key.split(":").map(Number); return [sections[si], sections[si].items[ii], si, ii]; };

  function redrawSections() {
    const box = $("#sections");
    if (box) mount(box, html`${sections.map(sectionCard)}`);
    const toc = $("#toc");
    if (toc) mount(toc, tocHtml());
    bindItems();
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
    if (!h.exists) return;
    $("#history").onclick = historyDialog;
    $("#downloads").onclick = downloadsDialog;
    $("#reviewer").onchange = (e) => setReviewer(e.target.value.trim());
    $$("[data-action]").forEach((b) => (b.onclick = () => setStatus(b.dataset.action)));
    $$("[data-info]").forEach((el) => (el.oninput = () => { info[el.dataset.info] = el.value; markDirty(); }));
    $$("#filter button").forEach((b) => (b.onclick = () => { filter = b.dataset.filter; $$("#filter button").forEach((x) => x.classList.toggle("on", x === b)); redrawSections(); }));
    $("#save").onclick = save;
    $("#toc").onclick = (e) => {
      const a = e.target.closest("[data-toc]");
      if (!a) return;
      e.preventDefault();  // 주소(#/p/…)는 그대로 두고 그 섹션으로만 움직인다
      $(`#sec-${a.dataset.toc}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    $("#revert").onclick = () => { if (confirm("저장하지 않은 수정을 버릴까요?")) load(); };
    bindItems();
  }

  function bindItems() {
    $$("[data-sec-review]").forEach((c) => (c.onchange = () => {
      sections[Number(c.dataset.secReview)].review = c.checked ? "reviewed" : "pending";
      markDirty();
      c.closest(".ho-sec").classList.toggle("reviewed", c.checked);
    }));
    $$("[data-confirm]").forEach((c) => (c.onchange = () => {
      const [, it] = at(c.dataset.confirm);
      it.review = c.checked ? "confirmed" : (it.data?.original_text ? "edited" : "draft");
      c.closest(".ho-item").classList.toggle("confirmed", c.checked);
      markDirty();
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

  // ───────── AI 검토(출처 대조 제안) ─────────
  const VERDICT = { ok: ["ok", "맞음"], partial: ["warn", "일부만 맞음"], unsupported: ["fail", "근거 없음"], uncited: ["muted", "출처 없음"] };
  async function reviewDialog(key) {
    let opts;
    try { opts = await aiOptions(true); } catch (err) { return toast(err.message, true); }
    const sec = sections.find((x) => x.key === key);
    modal(`${caps?.features?.review?.available ? "AI 검토" : "숫자·날짜 대조"} — ${sec?.title || ""}`, (body, close) => {
      let alive = true;
      const closeAll = () => { alive = false; close(); };
      mount(body, html`<div class="stack" style="gap:10px">
        <p class="small muted">저장된 v${h.version_no} 의 항목을 출처 원문과 대조합니다. 규칙(숫자·날짜·금액·이름)은 늘 보고, AI 는 문장 뜻을 봅니다. 결과는 제안이며 바로 저장되지 않습니다.
          ${dirty ? html`<b>저장하지 않은 수정은 검토에 들어가지 않습니다.</b>` : ""}</p>
        <div class="row"><div style="flex:1;min-width:0">${aiSelect("rv-ai", opts, "", "review")}</div><button class="btn primary" id="rv-run">검토</button></div>
        <div id="rv-job"></div><div id="rv-out" class="stack" style="gap:6px"></div>
        <div class="foot"><button class="btn" id="rv-close">닫기</button></div></div>`);
      $("#rv-close", body).onclick = closeAll;
      $("#rv-run", body).onclick = async () => {
        const btn = $("#rv-run", body);
        btn.disabled = true;
        try {
          const r = await api.post(`/projects/${pid}/handover/review`, { section: key, profile: $("#rv-ai", body).value || null });
          const show = (j) => mount($("#rv-job", body), html`<div class="job"><div class="msg">${j.message}</div>${progressBar(j.progress)}</div>`);
          show(r.job);
          const final = await waitJob(r.job.id, (j) => (alive && !stopped ? show(j) : false), 900);
          if (!alive) return;
          mount($("#rv-job", body), "");
          if (final.status !== "done") return toast(final.message, true);
          showReview(body, final.result.review);
          toast(final.message);
        } catch (err) { toast(err.message, true); } finally { btn.disabled = false; }
      };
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
      toast("항목을 고쳤습니다. [저장]하면 새 판으로 남습니다.");
    }));
  }

  // ───────── 같은 망의 다른 PC 에서 저장한 새 판 알림 ─────────
  let jobRunning = false;
  let headTimer = null;
  async function watchHead() {
    clearTimeout(headTimer);
    if (stopped) return;
    try {
      const head = await api.get(`/projects/${pid}/handover/head`);
      const box = $("#remote");
      if (box && h?.exists && head.exists && head.version_no !== h.version_no && !jobRunning) {
        mount(box, html`<div class="notice warn small" style="margin-bottom:12px">다른 곳에서 새 판 <b>v${head.version_no}</b>을(를) 남겼습니다
          (${head.author || "이름 없음"} · ${fmtDate(head.at)}).${dirty ? " 지금 고친 내용을 저장하면 덮어쓰지 않도록 다시 불러오라고 묻습니다." : ""}
          <button class="btn sm" id="remote-load" style="margin-left:6px">새 판 불러오기</button></div>`);
        $("#remote-load").onclick = () => { if (!dirty || confirm("저장하지 않은 수정을 버리고 새 판을 불러올까요?")) load(); };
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
    const done = (commit) => {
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
      redrawSections();
    };
    ta.oninput = () => $("#save-bar")?.classList.remove("hidden");  // 고치기 시작하면 저장 막대를 보인다
    ta.onblur = () => done(true);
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
          : h.published_version ? `저장했습니다. 후임자 화면은 다시 승인·게시할 때까지 v${h.published_version} 그대로입니다.` : "저장했습니다(새 판이 남았습니다).");
      await load();
    } catch (err) {
      btn.disabled = false;
      if (err.status === 409 && confirm(`${err.message}\n\n지금 판을 다시 불러올까요? (저장하지 않은 수정은 사라집니다)`)) return load();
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
    if (action === "publish" && !confirm("후임자 화면(업무 달력·질의응답·업무매뉴얼)에 이 판을 게시합니다.")) return;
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
            <div class="field"><label for="ap-reason">그래도 지금 승인하려면 사유를 적으세요(판 기록과 한글 문서에 남습니다)</label>
              <input class="input" id="ap-reason" maxlength="300" placeholder="예: 충돌한 기한은 후임자와 함께 확인 예정"></div>`
          : html`<div class="notice ok small">확인할 곳(검증 필요·충돌·누락)이 모두 정리되었습니다.</div>`}
          <div class="tiny muted">참고: 확인함 표시 안 한 항목 ${w.unconfirmed}개 · 검토 완료 안 한 섹션 ${w.unreviewed_sections.length}개 · 출처 없는 자동 항목 ${w.uncited}개${w.stale ? ` · 원문이 바뀐 출처가 있는 항목 ${w.stale}개` : ""}${ready.questions_open ? ` · 답 기다리는 질문 ${ready.questions_open}개` : ""}</div>
          ${info.predecessor && info.successor ? "" : html`<div class="notice small">전임자·후임자 이름이 비어 있으면 한글 문서의 서명란도 비어 나옵니다. <button type="button" class="btn ghost sm" id="ap-info">지금 적기</button></div>`}
          <div class="foot"><button type="button" class="btn" id="ap-cancel">취소</button><button type="button" class="btn primary" id="ap-ok">승인</button></div></div>`);
        if ($("#ap-info", body)) $("#ap-info", body).onclick = () => {
          close();
          resolve(null);
          $("#info-card").open = true;
          $("#info-card").scrollIntoView({ block: "center" });
          $("#info-predecessor")?.focus();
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
    filter = "all";
    $$("#filter button").forEach((x) => x.classList.toggle("on", x.dataset.filter === "all"));
    redrawSections();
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
    modal(only ? "섹션 다시 만들기" : (h.exists ? "초안 다시 만들기" : "인수인계서 초안 만들기"), (body, close) => {
      mount(body, html`<form id="gen-form" class="stack" style="gap:12px">
        ${caps?.features?.draft && !caps.features.draft.available ? html`<div class="notice small"><b>AI 없이 바로 만들 수 있습니다.</b> 자료의 문장·날짜·연락처를 그대로 정리합니다. 문장 다듬기만 AI 연결이 필요합니다. <a href="#/settings">AI 설정 →</a></div>` : ""}
        <div class="field"><label for="gen-ai">쓸 AI</label>${aiSelect("gen-ai", opts, "", "draft")}
          <div class="tiny muted" id="gen-ai-note"></div></div>
        ${only ? html`<div class="small">다시 만들 섹션: <b>${h.sections.find((s) => s.key === only[0])?.title}</b> — 다른 섹션(고친 내용 포함)은 그대로 둡니다.</div>` : html`
          <div class="field"><label>섹션</label>
            <div class="chips">${h.sections.map((s) => html`<label class="chip on" style="cursor:pointer"><input type="checkbox" data-gsec="${s.key}" checked hidden>${s.title}${s.mode === "rules" ? html`<span class="faint">(자료 그대로)</span>` : ""}</label>`)}</div>
            <div class="tiny muted">연락망·문서 목록·폴더·예산은 정확성을 위해 늘 자료 그대로 정리합니다.</div></div>
          <details><summary class="small">인계·인수 정보</summary>
            <div class="info-grid" style="margin-top:8px">${INFO.map(([k, l]) => html`<div class="field"><label>${l}</label><input class="input" data-ginfo="${k}" value="${info[k] || ""}" type="${k === "date" ? "date" : "text"}"></div>`)}</div></details>`}
        ${h.exists ? html`<label class="check small"><input type="checkbox" id="gen-keep" checked> 고치거나 확인한 항목은 그대로 두기</label>
          <label class="check small" title="같은 자료·같은 AI 면 저장한 응답을 다시 써서 사용료가 들지 않습니다. 다른 결과를 받아 보려면 켜세요."><input type="checkbox" id="gen-fresh"> 상용 API 를 새로 부르기(사용료가 다시 듭니다)</label>
          <div class="notice small">지금 내용은 판 기록에 남아 있어 언제든 복원할 수 있습니다. AI 를 고르면 자동 정리한 초안이 먼저 나오고, AI 가 다듬는 사이에도 검토할 수 있습니다.</div>` : ""}
        <div class="foot"><button type="button" class="btn" id="gen-cancel">취소</button><button class="btn primary">만들기</button></div>
      </form>`);
      const note = () => {
        const v = $("#gen-ai", body).value || opts.active;
        const o = opts.options.find((x) => x.key === v);
        const txt = !picksAI($("#gen-ai", body).value, opts, "draft") || !o || o.kind === "none" ? "자료에서 찾은 문장·표·날짜·연락처를 그대로 정리합니다(몇 초 · AI 없이)."
          : o.kind === "api" ? "외부 API 로는 개인정보를 [인물1] 같은 가명으로 바꿔 보내고 답에서 되돌립니다. 섹션을 함께 보내 1분 안팎 걸립니다(사용료 발생)."
            : o.kind === "local" ? "이 PC 에서 실행합니다(자료가 밖으로 나가지 않음). CPU 는 섹션마다 약 1분, GPU 는 10~20초 걸립니다. 처음이면 모델을 내려받습니다."
              : o.external ? "다른 PC 의 LLM 서버로 보냅니다. 외부 API 처럼 개인정보를 [인물1] 같은 가명으로 바꿔 보내고 답에서 되돌립니다(섹션마다 몇 초~십여 초)."
                : "이 PC 의 LLM 서버(GPU)로 보냅니다. 자료가 이 PC 밖으로 나가지 않습니다(섹션마다 몇 초~십여 초).";
        $("#gen-ai-note", body).textContent = txt;
      };
      $("#gen-ai", body).onchange = note;
      note();
      $$("[data-gsec]", body).forEach((c) => (c.closest("label").onclick = (e) => { e.preventDefault(); c.checked = !c.checked; c.closest("label").classList.toggle("on", c.checked); }));
      $("#gen-cancel", body).onclick = close;
      $("#gen-form", body).onsubmit = async (e) => {
        e.preventDefault();
        const keys = only || $$("[data-gsec]", body).filter((c) => c.checked).map((c) => c.dataset.gsec);
        if (!keys.length) return toast("섹션을 하나 이상 고르세요.", true);
        const all = !only && keys.length === h.sections.length;
        $$("[data-ginfo]", body).forEach((el) => (info[el.dataset.ginfo] = el.value));
        close();
        try {
          const r = await api.post(`/projects/${pid}/handover/generate`, { profile: $("#gen-ai", body).value || null,
            sections: all ? [] : keys, info, author: reviewer(), keep_edits: $("#gen-keep", body)?.checked ?? true, fresh: $("#gen-fresh", body)?.checked ?? false });
          follow(r.job);
        } catch (err) { toast(err.message, true); }
      };
    });
  }

  async function follow(job) {
    jobRunning = true;
    let ruled = false;
    const show = (j) => {
      const box = $("#job");
      if (box) mount(box, html`<div class="job" style="margin-bottom:12px"><div class="row"><b>인수인계서 초안</b><span class="spacer"></span>
        <span class="small muted">${Math.round((j.progress || 0) * 100)}%</span></div>${progressBar(j.progress)}<div class="msg">${j.message}</div></div>`);
      if (!ruled && (j.message || "").startsWith("규칙 초안 저장")) {  // 규칙 초안을 먼저 보여 줘 AI 가 도는 사이 검토하게 한다
        ruled = true;
        if (!dirty) load().then(() => show(j));
      }
    };
    show(job);
    const final = await waitJob(job.id, (j) => (stopped ? false : show(j)), 900);
    jobRunning = false;
    if (stopped) return;
    toast(final.status === "done" ? final.message : `초안 만들기 실패: ${final.message}`, final.status !== "done");
    if (dirty && final.status === "done") {  // 고치던 내용은 그대로 두고, 저장하면 서버가 AI 결과와 합친다
      toast("AI 다듬기가 끝났습니다. [저장]하면 지금 고친 내용이 AI 결과와 합쳐집니다.");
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
    const files = [
      [`${base}/handover/export?format=hwpx`, "인수인계서 — 한글(HWPX)", "사무 인계·인수서 서식, 항목마다 출처, 끝에 인계자·인수자·입회자 서명란"],
      [`${base}/handover/export?format=md`, "인수인계서 — 마크다운", "다른 문서·AI 도구에 붙여 넣기 좋은 글"],
      [`${base}/calendar.ics`, "업무 달력 — iCalendar(ICS)", "Outlook·구글·네이버 달력으로 가져오기(해마다 하는 일은 반복, 마감은 사흘 전 알림)"],
      [`${base}/handover/contacts.xlsx`, "연락망 — 엑셀", "소속·직·성명·전화·이메일·담당 업무·출처"],
      [`${base}/handover/report?format=hwpx`, "인수인계 완료 보고 — 기안문 초안(한글)", "인계·인수 내용, 주요 인계 사항, 현안, 미해결 사항, 붙임"],
      [`${base}/handover/package`, "결과물 묶음 — ZIP", "위 파일을 한 번에. 압축을 풀어 읽는 파일이라 프로그램으로 가져올 수는 없습니다"],
    ];
    modal("내려받기", (body, close) => {
      mount(body, html`<div class="stack" style="gap:8px">
        <div class="small muted">${h.published_version ? `게시한 판 v${h.published_version} 기준입니다(인수인계서 한글·마크다운은 지금 판 v${h.version_no}).` : `지금 판 v${h.version_no} 기준입니다(아직 게시 전).`}</div>
        <button type="button" class="hit-pick" id="dl-move" style="text-align:left"><div class="small"><b>후임자 PC 로 옮기는 파일 — 옮기기 파일(.baton.zip)</b></div><div class="tiny muted">후임자가 프로그램에서 이어 씁니다. 원본·개인정보가 함께 담깁니다</div></button>
        ${files.map(([href, label, desc]) => html`<a class="hit-pick" href="${href}"><div class="small"><b>${label}</b></div><div class="tiny muted">${desc}</div></a>`)}
        <div class="foot"><button class="btn" id="dl-close">닫기</button></div></div>`);
      $("#dl-close", body).onclick = close;
      $("#dl-move", body).onclick = () => { close(); packageDialog(pid, project.stats?.pii); };
    });
  }

  // ───────── 판 기록 · 비교 · 복원 ─────────
  function historyDialog() {
    modal("판 기록", (body, close) => {
      mount(body, html`<div class="stack" style="gap:10px">
        <div class="small muted">생성·저장·승인·게시·복원 때마다 그때의 내용 전체를 남깁니다. 지금 내용과 비교하거나 이전 판으로 되돌릴 수 있습니다.</div>
        <div class="table-wrap"><table class="tbl"><thead><tr><th>판</th><th>한 일</th><th>누가</th><th>언제</th><th></th></tr></thead><tbody>
          ${h.revisions.map((r) => html`<tr><td><b>v${r.version_no}</b>${r.version_no === h.published_version ? html` <span class="badge info">게시</span>` : ""}</td>
            <td class="small">${r.action_label}<div class="tiny faint">${r.comment}</div></td><td class="small">${r.author || "-"}</td>
            <td class="tiny nowrap">${fmtDate(r.created_at)}</td>
            <td class="nowrap">${r.version_no !== h.version_no ? html`<button class="btn sm" data-diff="${r.version_no}">지금과 비교</button>
              <button class="btn ghost sm" data-restore="${r.version_no}">복원</button>` : html`<span class="tiny muted">지금</span>`}</td></tr>`)}
        </tbody></table></div>
        <div id="diff-box"></div>
        <div class="foot"><button class="btn" id="hist-close">닫기</button></div></div>`);
      $("#hist-close", body).onclick = close;
      $$("[data-diff]", body).forEach((b) => (b.onclick = async () => {
        const d = await api.get(`/projects/${pid}/handover/diff?a=${b.dataset.diff}`);
        mount($("#diff-box", body), diffView(d));
      }));
      $$("[data-restore]", body).forEach((b) => (b.onclick = async () => {
        if (!confirm(`v${b.dataset.restore} 판으로 되돌릴까요? 지금 내용도 판 기록에 남습니다.`)) return;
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
  try {
    const p = await api.get(`/projects/${pid}`);
    if (p.job && p.job.kind === "handover") follow(p.job);
  } catch { /* 상태를 못 읽어도 화면은 쓸 수 있다 */ }
  headTimer = setTimeout(watchHead, 15000);
  return () => { stopped = true; clearTimeout(headTimer); window.removeEventListener("beforeunload", onLeave); };
}
