// ④ 인수인계서: 초안 만들기(규칙 · 이 PC 모델 · 상용 API) → 항목 검토·수정(출처 확인) → 승인 → 후임자에게 게시
//    → 판 기록(비교·복원) → 내려받기(한글 HWPX · 마크다운)
import { api, waitJob } from "../api.js";
import { aiOptions, aiSelect, reviewer, setReviewer, showSource, sourceChips } from "../ai.js";
import { $, $$, esc, fmtDate, html, modal, mount, progressBar, raw, toast } from "../ui.js";

const FLAG = {
  unverified: ["fail", "검증 필요", "AI 가 쓴 숫자·날짜·이름이 근거 원문에 없습니다. 원문과 대조하세요."],
  conflict: ["warn", "충돌", "문서마다 날짜·연락처가 다릅니다."],
  uncertain: ["warn", "불확실", "'~것 같음', '미정', '확인 필요' 같은 표현이 있습니다."],
  memo_only: ["ready", "개인메모 근거", "공식 문서가 아니라 개인 메모에서만 나온 내용입니다."],
  missing: ["muted", "누락", "자료에서 근거를 찾지 못했습니다. 직접 채우거나 '해당사항 없음'으로 고치세요."],
};
const ORIGIN = { llm: ["info", "AI"], rule: ["muted", "규칙"], user: ["ok", "직접 작성"] };
const STATUS = { draft: ["muted", "초안"], in_review: ["warn", "검토 중"], approved: ["ok", "승인"], published: ["info", "게시"] };
const INFO = [["org", "기관"], ["dept", "부서"], ["task", "담당 업무"], ["predecessor", "전임자(인계자)"], ["successor", "후임자(인수자)"], ["date", "인계일"]];
const STEPS = [["draft", "① 초안"], ["in_review", "② 전임자 검토·수정"], ["approved", "③ 승인"], ["published", "④ 후임자에게 게시"]];

export async function render(main, { project, refreshNav }) {
  const pid = project.id;
  let h = null;
  let sections = [];
  let info = {};
  let dirty = false;
  let filter = "all";
  let stopped = false;
  const expanded = new Set();
  const clone = (x) => JSON.parse(JSON.stringify(x));

  async function load() {
    h = await api.get(`/projects/${pid}/handover`);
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
          <h1>인수인계서</h1>
          <p class="sub">자료에 근거한 초안을 만들고, 전임자가 항목마다 출처를 확인·수정한 뒤 승인해 후임자에게 게시합니다.</p>
        </div>
        <div class="actions">
          ${h.exists ? html`
            <button class="btn" id="history">판 기록 ${h.revisions.length}</button>
            <a class="btn" href="/api/projects/${pid}/handover/export?format=hwpx" title="사무 인계·인수서 서식의 한글 문서">한글(HWPX)</a>
            <a class="btn" href="/api/projects/${pid}/handover/export?format=md">마크다운</a>` : ""}
          <button class="btn primary" id="generate">${h.exists ? "다시 만들기" : "초안 만들기"}</button>
        </div>
      </div>
      <div id="job"></div>
      ${h.exists ? statusCard() : emptyCard()}
      ${h.exists ? html`
        ${infoCard()}
        <div class="row" style="margin:14px 0 10px">
          <div class="tabs" id="filter">
            ${[["all", "전체"], ["flagged", `확인할 곳 ${flaggedCount()}`], ["todo", "확인 안 한 항목"]].map(([k, l]) =>
              html`<button class="${filter === k ? "on" : ""}" data-filter="${k}">${l}</button>`)}
          </div>
          <span class="spacer"></span>
          <span class="tiny muted">항목을 누르면 고칠 수 있습니다 · 출처를 누르면 원문 위치가 보입니다</span>
        </div>
        <div class="stack" id="sections">${sections.map(sectionCard)}</div>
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
        AI 없이(규칙 기반)도 만들 수 있고, AI(이 PC 모델 · 상용 API)를 쓰면 문장을 다듬습니다.</div>
      <button class="btn primary" id="generate2">초안 만들기</button></div>`;
  }

  function flaggedCount() {
    return sections.reduce((n, s) => n + s.items.filter((it) => it.flags.some((f) => f !== "memo_only")).length, 0);
  }

  function statusCard() {
    const st = h.stats;
    const [cls, label] = STATUS[h.status] || ["muted", h.status];
    const cur = STEPS.findIndex(([k]) => k === h.status);
    const flagChips = Object.entries(st.flags).filter(([, n]) => n);
    return html`<div class="card" style="margin-bottom:12px">
      <div class="steps">${STEPS.map(([k, l], i) => html`<div class="step ${i < cur ? "done" : i === cur ? "now" : ""}">${l}</div>`)}</div>
      <div class="row" style="margin-top:12px">
        <span class="badge ${cls}">${label}</span><b>v${h.version_no}</b>
        ${h.published_version ? html`<span class="badge info">후임자 화면: 게시판 v${h.published_version}</span>` : html`<span class="badge outline">아직 게시 전</span>`}
        ${h.approved_by ? html`<span class="small muted">승인 ${h.approved_by} · ${fmtDate(h.approved_at)}</span>` : ""}
        <span class="spacer"></span>
        <label class="small muted" for="reviewer">검토자</label>
        <input class="input" id="reviewer" value="${reviewer()}" placeholder="이름" style="width:120px;height:32px">
        ${h.status === "approved" ? html`<button class="btn primary sm" data-action="publish">후임자에게 게시</button>` : ""}
        ${["draft", "in_review"].includes(h.status) ? html`<button class="btn sm" data-action="approve" title="저장한 내용을 전임자가 확인했다고 표시">승인</button>` : ""}
        ${["approved", "published"].includes(h.status) ? html`<button class="btn ghost sm" data-action="reopen">검토 다시 열기</button>` : ""}
      </div>
      <div class="row small" style="margin-top:10px">
        <span>항목 <b>${st.items}</b></span><span class="faint">·</span>
        <span>출처 연결 <b>${st.cited}</b>(${st.items ? Math.round(100 * st.cited / st.items) : 0}%)</span><span class="faint">·</span>
        <span>AI 작성 <b>${st.ai_items}</b></span><span class="faint">·</span>
        <span>확인함 <b>${st.confirmed}</b></span><span class="faint">·</span>
        <span>검토 완료 섹션 <b>${st.reviewed}/${st.sections}</b></span>
        ${flagChips.map(([f, n]) => html`<span class="badge ${FLAG[f][0]}" title="${FLAG[f][2]}">${FLAG[f][1]} ${n}</span>`)}
      </div>
      <div class="tiny faint" style="margin-top:6px">만든 방법: ${h.generated_with || "-"}</div>
    </div>`;
  }

  function infoCard() {
    return html`<details class="card" style="padding:12px 16px" ${Object.values(info).some(Boolean) ? "" : "open"}>
      <summary class="small" style="cursor:pointer;font-weight:700">인계·인수 정보 <span class="muted" style="font-weight:400">${INFO.map(([k]) => info[k]).filter(Boolean).join(" · ")}</span></summary>
      <div class="info-grid" style="margin-top:10px">${INFO.map(([k, l]) => html`
        <div class="field"><label for="info-${k}">${l}</label><input class="input" id="info-${k}" data-info="${k}" value="${info[k] || ""}" ${k === "date" ? 'type="date"' : ""}></div>`)}
      </div></details>`;
  }

  function visible(it) {
    if (filter === "flagged") return it.flags.some((f) => f !== "memo_only");
    if (filter === "todo") return it.review !== "confirmed";
    return true;
  }

  function sectionCard(sec, si) {
    const items = sec.items.map((it, ii) => [it, ii]).filter(([it]) => visible(it));
    const by = sec.generated_by && sec.generated_by !== "rules" ? sec.generated_by.split(":")[0] : "";
    return html`<section class="card ho-sec ${sec.review === "reviewed" ? "reviewed" : ""}" id="sec-${sec.key}">
      <div class="card-head">
        <h2>${si + 1}. ${sec.title}</h2>
        ${by ? html`<span class="badge info" title="${sec.generated_by}">AI · ${by}</span>` : html`<span class="badge muted">규칙</span>`}
        <div class="right">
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
    bindItems();
  }

  function bind() {
    const gen = () => generateDialog();
    $("#generate").onclick = gen;
    if ($("#generate2")) $("#generate2").onclick = gen;
    if (!h.exists) return;
    $("#history").onclick = historyDialog;
    $("#reviewer").onchange = (e) => setReviewer(e.target.value.trim());
    $$("[data-action]").forEach((b) => (b.onclick = () => setStatus(b.dataset.action)));
    $$("[data-info]").forEach((el) => (el.oninput = () => { info[el.dataset.info] = el.value; markDirty(); }));
    $$("#filter button").forEach((b) => (b.onclick = () => { filter = b.dataset.filter; $$("#filter button").forEach((x) => x.classList.toggle("on", x === b)); redrawSections(); }));
    $("#save").onclick = save;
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
    const btn = $("#save");
    btn.disabled = true;
    try {
      const body = {
        sections: sections.map((s) => ({ key: s.key, review: s.review, note: s.note || "",
          items: s.items.filter((it) => it.text.trim()).map((it) => ({ id: it.id, text: it.text, flags: it.flags, review: it.review,
            citations: it.citations, data: s.key === "schedule" ? { month: it.data?.month, day: it.data?.day } : undefined })) })),
        info, author: reviewer(), comment: $("#save-comment")?.value || "",
      };
      await api.put(`/projects/${pid}/handover`, body);
      toast("저장했습니다(새 판이 남았습니다).");
      await load();
    } catch (err) { toast(err.message, true); btn.disabled = false; }
  }

  async function setStatus(action) {
    if (dirty && !confirm("저장하지 않은 수정이 있습니다. 저장하지 않고 진행할까요?")) return;
    let name = reviewer();
    if (action === "approve" && !name) {
      name = (prompt("승인하는 전임자 이름을 적어 주세요.") || "").trim();
      if (!name) return;
      setReviewer(name);
    }
    if (action === "publish" && !confirm("후임자 화면(업무 달력·질의응답·업무매뉴얼)에 이 판을 게시합니다.")) return;
    try {
      await api.post(`/projects/${pid}/handover/status`, { action, author: name });
      toast({ approve: "승인했습니다.", publish: "후임자에게 게시했습니다.", reopen: "검토를 다시 열었습니다." }[action]);
      await load();
      refreshNav();
    } catch (err) { toast(err.message, true); }
  }

  // ───────── 초안 만들기 ─────────
  async function generateDialog(only = null) {
    if (dirty && !confirm("저장하지 않은 수정이 있습니다. 버리고 다시 만들까요?")) return;
    let opts;
    try { opts = await aiOptions(true); } catch (err) { return toast(err.message, true); }
    modal(only ? "섹션 다시 만들기" : (h.exists ? "초안 다시 만들기" : "인수인계서 초안 만들기"), (body, close) => {
      mount(body, html`<form id="gen-form" class="stack" style="gap:12px">
        <div class="field"><label for="gen-ai">쓸 AI</label>${aiSelect("gen-ai", opts)}
          <div class="tiny muted" id="gen-ai-note"></div></div>
        ${only ? html`<div class="small">다시 만들 섹션: <b>${h.sections.find((s) => s.key === only[0])?.title}</b> — 다른 섹션(고친 내용 포함)은 그대로 둡니다.</div>` : html`
          <div class="field"><label>섹션</label>
            <div class="chips">${h.sections.map((s) => html`<label class="chip on" style="cursor:pointer"><input type="checkbox" data-gsec="${s.key}" checked hidden>${s.title}${s.mode === "rules" ? html`<span class="faint">(규칙)</span>` : ""}</label>`)}</div>
            <div class="tiny muted">연락망·문서 목록·폴더·예산은 정확성을 위해 늘 규칙으로 만듭니다(config.yaml 의 handover.sections).</div></div>
          <details><summary class="small">인계·인수 정보</summary>
            <div class="info-grid" style="margin-top:8px">${INFO.map(([k, l]) => html`<div class="field"><label>${l}</label><input class="input" data-ginfo="${k}" value="${info[k] || ""}" ${k === "date" ? 'type="date"' : ""}></div>`)}</div></details>`}
        ${h.exists ? html`<div class="notice small">지금 내용은 판 기록에 남아 있어 언제든 복원할 수 있습니다.</div>` : ""}
        <div class="foot"><button type="button" class="btn" id="gen-cancel">취소</button><button class="btn primary">만들기</button></div>
      </form>`);
      const note = () => {
        const v = $("#gen-ai", body).value || opts.active;
        const o = opts.options.find((x) => x.key === v);
        const txt = v === "none" || !o || o.kind === "none" ? "자료에서 찾은 문장·표를 그대로 정리합니다(몇 초)."
          : o.kind === "api" ? "외부 API 로는 개인정보를 [인물1] 같은 가명으로 바꿔 보내고 답에서 되돌립니다. 섹션 8개를 함께 보내 1분 안팎 걸립니다(사용료 발생)."
            : o.kind === "local" ? "이 PC 에서 실행합니다(자료가 밖으로 나가지 않음). CPU 는 섹션마다 1~2분, GPU 는 10~20초 걸립니다. 처음이면 모델을 내려받습니다."
              : "로컬 서버(Ollama 등)로 보냅니다.";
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
            sections: all ? [] : keys, info, author: reviewer() });
          follow(r.job);
        } catch (err) { toast(err.message, true); }
      };
    });
  }

  async function follow(job) {
    const show = (j) => {
      const box = $("#job");
      if (box) mount(box, html`<div class="job" style="margin-bottom:12px"><div class="row"><b>인수인계서 초안</b><span class="spacer"></span>
        <span class="small muted">${Math.round((j.progress || 0) * 100)}%</span></div>${progressBar(j.progress)}<div class="msg">${j.message}</div></div>`);
    };
    show(job);
    const final = await waitJob(job.id, (j) => (stopped ? false : show(j)), 900);
    if (stopped) return;
    toast(final.status === "done" ? final.message : `초안 만들기 실패: ${final.message}`, final.status !== "done");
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
  return () => { stopped = true; window.removeEventListener("beforeunload", onLeave); };
}
