// 관리자: 업무 의미 사전 — 질의응답이 질문의 뜻(앞으로 할 일 · 정기 업무 · 주의할 일 …)을 가리고 자료의 표현으로 넓혀 찾는 낱말 목록.
//   기본값은 app/handover/lexicon.json, 여기서 고친 것은 DB 에 따로 저장되어 다음 질문부터 쓰인다(AI 없이 동작).
import { api } from "../api.js";
import { $, $$, fmtDate, html, modal, mount, toast } from "../ui.js";

const MISS = { NO_RESULTS: "근거 없음", LOW_RELEVANCE: "낱말이 자료에 거의 없음", INSUFFICIENT_EVIDENCE: "AI 가 답을 찾지 못함" };
const lines = (v) => String(v || "").split("\n").map((x) => x.trim()).filter(Boolean);
const words = (v) => String(v || "").split(/[\n,]/).map((x) => x.trim()).filter(Boolean);

function chips(list, max = 8) {
  if (!list?.length) return html`<span class="tiny faint">없음</span>`;
  return html`<span class="chips">${list.slice(0, max).map((x) => html`<span class="badge muted">${x}</span>`)}${list.length > max ? html`<span class="tiny faint">+${list.length - max}</span>` : ""}</span>`;
}

function stateBadge(c) {
  if (c.enabled === false) return html`<span class="badge skip">끔</span>`;
  if (!c.builtin) return html`<span class="badge info">직접 더함</span>`;
  return c.changed ? html`<span class="badge warn">고침</span>` : html`<span class="badge muted">기본</span>`;
}

export async function renderLexicon(box) {
  let lex = await api.get("/admin/lexicon");
  let misses = [];
  let lastTry = "";

  async function loadMisses() {
    try { misses = await api.get("/admin/lexicon/misses"); } catch { misses = []; }
    const el = $("#lx-misses");
    if (el) mount(el, missesView());
  }

  function draw() {
    const labels = Object.fromEntries(lex.categories.map((c) => [c.id, c.label]));
    mount(box, html`
      <div class="card" style="margin-bottom:16px">
        <div class="row"><b>업무 의미 사전</b><span class="tiny faint">버전 ${lex.version}</span></div>
        <p class="small muted" style="margin:6px 0 12px">질의응답이 '앞으로 해야 할 일' · '주기적으로 하는 일' · '주의할 일'처럼 자료에 그대로 없는 말로 물어도
          뜻을 가리고(질문 표현), 자료가 쓰는 말(자료 표현)로 넓혀 찾아 인수인계서의 현안·일정 항목부터 근거로 씁니다.
          AI 없이 규칙으로 돌고, 고친 내용은 다음 질문부터 바로 쓰입니다. 사전은 찾는 데만 쓰고 답의 근거는 늘 원문입니다.</p>
        <form id="lx-try" class="row" style="gap:8px;flex-wrap:wrap">
          <input class="input" id="lx-q" style="flex:1 1 260px" maxlength="300" placeholder="질문을 넣어 지금 사전으로 살펴보기 — 예: 추후 확인해야 할 사항은?" value="${lastTry}">
          <button class="btn primary">살펴보기</button>
        </form>
        <div id="lx-try-out"></div>
      </div>

      <div class="card" style="margin-bottom:16px">
        <div class="card-head"><h2>질문 유형(카테고리)</h2><span class="spacer"></span><button class="btn sm" id="lx-new">카테고리 더하기</button></div>
        <p class="tiny faint" style="margin:0 0 10px">위에서부터 맞춰 보고 처음 맞은 것이 질문 유형입니다. 직접 더한 카테고리는 기본 카테고리보다 먼저 봅니다.</p>
        <div class="table-wrap"><table class="tbl">
          <thead><tr><th>유형</th><th>질문 표현</th><th>자료 표현</th><th>연관</th><th>상태</th><th></th></tr></thead>
          <tbody>${lex.categories.map((c) => html`<tr>
            <td style="min-width:9em"><b>${c.label}</b><div class="tiny faint">${c.id}${c.broad ? " · 업무 전체 질문" : ""}</div>${c.description ? html`<div class="tiny muted">${c.description}</div>` : ""}</td>
            <td>${chips(c.user_expressions)}</td>
            <td>${chips(c.document_expressions)}</td>
            <td class="small" style="min-width:8em">${(c.related || []).map((r) => labels[r] || r).join(", ") || html`<span class="tiny faint">-</span>`}</td>
            <td style="white-space:nowrap">${stateBadge(c)}</td>
            <td style="white-space:nowrap"><button class="btn sm" data-edit="${c.id}">고치기</button>
              ${c.changed ? html`<button class="btn sm ghost" data-reset="${c.id}">${c.builtin ? "기본값으로" : "지우기"}</button>` : ""}</td>
          </tr>`)}</tbody></table></div>
      </div>

      <div class="card" style="margin-bottom:16px">
        <div class="card-head"><h2>자료의 상태 표현(업무 신호)</h2></div>
        <p class="tiny faint" style="margin:0 0 10px">근거 문장이 어떤 상태로 적혔는지 가립니다. AI 없이 답할 때 이 이름으로 묶어 보이고, 할 일을 물으면 '완료로 적힌 일'을 뒤로 미룹니다.
          위에서부터 처음 맞은 것 하나를 씁니다('완료'는 늘 먼저).</p>
        <div class="table-wrap"><table class="tbl">
          <thead><tr><th>상태</th><th>표현</th><th></th></tr></thead>
          <tbody>${lex.statuses.map((s) => html`<tr><td><b>${s.label}</b><div class="tiny faint">${s.id}</div></td><td>${chips(s.expressions, 14)}</td>
            <td style="white-space:nowrap"><button class="btn sm" data-status="${s.id}">고치기</button>
              ${s.changed ? html`<button class="btn sm ghost" data-status-reset="${s.id}">기본값으로</button>` : ""}</td></tr>`)}</tbody></table></div>
      </div>

      <div class="card" style="margin-bottom:16px">
        <div class="card-head"><h2>비슷한 말 · 주제가 아닌 말</h2><span class="spacer"></span>
          <button class="btn sm" id="lx-words">고치기</button>${lex.words_changed ? html`<button class="btn sm ghost" id="lx-words-reset">기본값으로</button>` : ""}</div>
        <p class="tiny faint" style="margin:0 0 8px">질문의 낱말이 자료에 없으면 비슷한 말로 한 번 더 찾습니다. 주제가 아닌 말('내가' · '있는' …)은 질문의 주제로 세지 않습니다.</p>
        <div class="small" style="margin-bottom:6px"><b>비슷한 말</b> ${Object.keys(lex.synonyms).length}개 —
          ${Object.entries(lex.synonyms).slice(0, 8).map(([k, v]) => `${k} → ${v.join("·")}`).join(" / ")}${Object.keys(lex.synonyms).length > 8 ? " …" : ""}</div>
        <div class="small"><b>주제가 아닌 말</b> ${chips(lex.ignore_words, 16)}</div>
      </div>

      <div class="card">
        <div class="card-head"><h2>최근 찾지 못한 질문</h2><span class="spacer"></span><button class="btn sm ghost" id="lx-miss-reload">새로 고침</button></div>
        <p class="tiny faint" style="margin:0 0 10px">질의응답에서 자료를 찾지 못한 질문입니다. [살펴보기]로 유형이 맞게 잡히는지 보고, 안 잡히면 질문 표현이나 비슷한 말을 더하세요.</p>
        <div id="lx-misses">${missesView()}</div>
      </div>`);
    bind();
  }

  function missesView() {
    if (!misses.length) return html`<div class="small muted">찾지 못한 질문이 없습니다.</div>`;
    return html`<div class="table-wrap"><table class="tbl"><thead><tr><th>질문</th><th>프로젝트</th><th>유형</th><th>결과</th><th>날짜</th><th></th></tr></thead>
      <tbody>${misses.map((m, i) => html`<tr><td>${m.question}</td><td class="small">${m.project}</td><td class="small">${m.intent && m.intent !== "general" ? m.intent_label : "일반"}</td>
        <td class="small">${MISS[m.status] || "찾지 못함"}</td><td class="tiny faint" style="white-space:nowrap">${fmtDate(m.created_at).slice(0, 10)}</td>
        <td><button class="btn sm ghost" data-miss="${i}">살펴보기</button></td></tr>`)}</tbody></table></div>`;
  }

  async function tryQuestion(q) {
    lastTry = q;
    const out = $("#lx-try-out");
    try {
      const r = await api.post("/admin/lexicon/try", { question: q });
      const hit = r.matched[0];
      mount(out, html`<div class="notice small" style="margin-top:12px">
        <div><b>질문 유형:</b> ${r.intent === "general" ? "일반 질문(사전에 맞는 표현 없음 — 그대로 검색)" : r.label}
          ${hit ? html`<span class="tiny faint">· 맞은 표현 '${hit.expression}'</span>` : ""}</div>
        ${r.secondary.length ? html`<div><b>함께 보는 유형:</b> ${r.secondary.map((s) => s.label).join(", ")}</div>` : ""}
        <div><b>업무 전체 질문:</b> ${r.broad ? "예 — 인수인계서 항목을 먼저 넣고 넓혀 찾습니다" : "아니요"}
          · <b>주제 낱말:</b> ${r.topic.length ? r.topic.join(", ") : "없음"}${r.months.length ? ` · 묻는 달: ${r.months.join(", ")}월` : ""}</div>
        <div><b>검색어 ${r.queries.length}개:</b> ${r.queries.join(" │ ")}</div>
        ${!r.broad && r.topic.length && r.intent !== "general" ? html`<div class="tiny faint">주제 낱말 중 질문의 주제가 아닌 말이 있으면 [주제가 아닌 말]에 더하면 업무 전체 질문으로 봅니다.</div>` : ""}
      </div>`);
    } catch (err) { mount(out, html`<div class="notice fail small" style="margin-top:12px">${err.message}</div>`); }
  }

  const save = async (fn, msg) => {
    try { lex = await fn(); toast(msg); draw(); return true; } catch (err) { toast(err.message, true); return false; }
  };

  function bind() {
    $("#lx-try").onsubmit = (e) => { e.preventDefault(); const q = $("#lx-q").value.trim(); if (q) tryQuestion(q); };
    $("#lx-new").onclick = () => editCategory(null);
    $$("[data-edit]").forEach((b) => (b.onclick = () => editCategory(lex.categories.find((c) => c.id === b.dataset.edit))));
    $$("[data-reset]").forEach((b) => (b.onclick = () => {
      const c = lex.categories.find((x) => x.id === b.dataset.reset);
      if (confirm(c.builtin ? `'${c.label}' 을(를) 기본값으로 되돌릴까요?` : `'${c.label}' 카테고리를 지울까요?`)) {
        save(() => api.del(`/admin/lexicon/categories/${encodeURIComponent(c.id)}`), c.builtin ? "기본값으로 되돌렸습니다." : "지웠습니다.");
      }
    }));
    $$("[data-status]").forEach((b) => (b.onclick = () => editStatus(lex.statuses.find((s) => s.id === b.dataset.status))));
    $$("[data-status-reset]").forEach((b) => (b.onclick = () => save(() => api.del(`/admin/lexicon/statuses/${b.dataset.statusReset}`), "기본값으로 되돌렸습니다.")));
    $("#lx-words").onclick = editWords;
    const wr = $("#lx-words-reset");
    if (wr) wr.onclick = () => confirm("비슷한 말 · 주제가 아닌 말을 기본값으로 되돌릴까요?") && save(() => api.del("/admin/lexicon/words"), "기본값으로 되돌렸습니다.");
    $("#lx-miss-reload").onclick = loadMisses;
    $("#lx-misses").onclick = (e) => {
      const b = e.target.closest("[data-miss]");
      if (!b) return;
      const q = misses[Number(b.dataset.miss)].question;
      $("#lx-q").value = q;
      tryQuestion(q);
      $("#lx-q").scrollIntoView({ block: "center" });
    };
  }

  const area = (id, label, value, hint, rows = 4) => html`<div class="field"><label for="${id}">${label}</label>
    <textarea class="input" id="${id}" rows="${rows}">${value}</textarea>${hint ? html`<span class="tiny faint">${hint}</span>` : ""}</div>`;
  const check = (id, label, on) => html`<label class="check"><input type="checkbox" id="${id}" ${on ? "checked" : ""}> ${label}</label>`;

  function editCategory(c) {
    const isNew = !c;
    c = c || { id: "", label: "", description: "", enabled: true, broad: true, guide_with_topic: false, skip_done: true, user_expressions: [],
      document_expressions: [], search_queries: [], related: [], sections: {}, guide: "" };
    const others = lex.categories.filter((x) => x.id !== c.id);
    modal(isNew ? "질문 유형 더하기" : `질문 유형 고치기 — ${c.label}`, (body, close) => {
      mount(body, html`<form id="lc-form" class="stack">
        <div class="grid-2">
          <div class="field"><label for="lc-label">이름</label><input class="input" id="lc-label" maxlength="40" required value="${c.label}"></div>
          <div class="field"><label for="lc-id">ID</label><input class="input" id="lc-id" maxlength="40" ${isNew ? "" : "disabled"} value="${c.id}" placeholder="예: audit_prep">
            <span class="tiny faint">영문 소문자로 시작 · 영문·숫자·-·_</span></div>
        </div>
        <div class="field"><label for="lc-desc">설명</label><input class="input" id="lc-desc" maxlength="200" value="${c.description || ""}"></div>
        ${area("lc-user", "질문 표현(한 줄에 하나)", c.user_expressions.join("\n"), "질문에 이 말이 있으면 이 유형으로 봅니다. 띄어 쓴 자리는 붙여 써도 맞습니다('해야 할 일' = '해야할일'). 're:' 로 시작하면 정규식.", 5)}
        ${area("lc-doc", "자료 표현(한 줄에 하나)", c.document_expressions.join("\n"), "자료가 같은 뜻으로 쓰는 말. 이 말이 든 문장·항목을 먼저 근거로 고릅니다.", 5)}
        ${area("lc-queries", "넓혀 찾을 검색어(선택, 한 줄이 검색 한 번)", c.search_queries.join("\n"), `비우면 자료 표현을 ${lex.limits.pack}개씩 묶어 찾습니다. 질문마다 앞의 3개(+ 연관 유형 1개)까지 씁니다.`, 3)}
        <div class="field"><label>연관 유형(함께 찾기)</label><div class="chips">${others.map((o) => check(`lc-rel-${o.id}`, o.label, (c.related || []).includes(o.id)))}</div></div>
        <div class="field"><label>인수인계서에서 먼저 볼 섹션</label><div class="chips">${lex.sections.map((s) => check(`lc-sec-${s.key}`, s.title, s.key in (c.sections || {})))}</div></div>
        <div class="stack" style="gap:6px">
          ${check("lc-enabled", "이 유형 쓰기", c.enabled !== false)}
          ${check("lc-broad", "주제 없이 물으면 업무 전체에서 찾기(인수인계서 항목 먼저 · 넓혀 찾기)", c.broad)}
          ${check("lc-skip", "완료로 적힌 일은 뒤로 미루기", c.skip_done)}
          ${check("lc-topic", "주제가 있는 질문에도 아래 정리 방식을 AI 에게 알리기", c.guide_with_topic)}
        </div>
        ${area("lc-guide", "AI 에게 알려 줄 정리 방식(선택)", c.guide || "", "{표현} 은 자료 표현 앞 10개로 바뀝니다. AI 를 쓸 때만 쓰입니다.", 4)}
        <div class="foot"><button type="button" class="btn" id="lc-cancel">취소</button><button class="btn primary">저장</button></div>
      </form>`);
      $("#lc-cancel", body).onclick = close;
      $("#lc-form", body).onsubmit = async (e) => {
        e.preventDefault();
        const id = isNew ? $("#lc-id", body).value.trim() : c.id;
        const sections = {};
        lex.sections.forEach((s) => { if ($(`#lc-sec-${s.key}`, body).checked) sections[s.key] = (c.sections || {})[s.key] ?? 0.4; });
        const data = {
          label: $("#lc-label", body).value, description: $("#lc-desc", body).value, enabled: $("#lc-enabled", body).checked,
          broad: $("#lc-broad", body).checked, skip_done: $("#lc-skip", body).checked, guide_with_topic: $("#lc-topic", body).checked,
          user_expressions: lines($("#lc-user", body).value), document_expressions: lines($("#lc-doc", body).value),
          search_queries: lines($("#lc-queries", body).value), related: others.filter((o) => $(`#lc-rel-${o.id}`, body).checked).map((o) => o.id),
          sections, guide: $("#lc-guide", body).value,
        };
        if (!id) return toast("ID 를 적으세요.", true);
        if (isNew && lex.categories.some((x) => x.id === id)) return toast("이미 있는 ID 입니다.", true);
        if (await save(() => api.put(`/admin/lexicon/categories/${encodeURIComponent(id)}`, data), "저장했습니다. 다음 질문부터 쓰입니다.")) close();
      };
    }, { wide: true });
  }

  function editStatus(s) {
    modal(`상태 표현 고치기 — ${s.label}`, (body, close) => {
      mount(body, html`<form id="ls-form" class="stack">
        <div class="field"><label for="ls-label">이름</label><input class="input" id="ls-label" maxlength="30" required value="${s.label}"></div>
        ${area("ls-exprs", "표현(한 줄에 하나)", s.expressions.join("\n"), "띄어 쓴 자리는 붙여 써도 맞습니다. 're:' 로 시작하면 정규식.", 8)}
        <div class="foot"><button type="button" class="btn" id="ls-cancel">취소</button><button class="btn primary">저장</button></div></form>`);
      $("#ls-cancel", body).onclick = close;
      $("#ls-form", body).onsubmit = async (e) => {
        e.preventDefault();
        const data = { label: $("#ls-label", body).value, expressions: lines($("#ls-exprs", body).value) };
        if (await save(() => api.put(`/admin/lexicon/statuses/${s.id}`, data), "저장했습니다.")) close();
      };
    });
  }

  function editWords() {
    const syn = Object.entries(lex.synonyms).map(([k, v]) => `${k} = ${v.join(", ")}`).join("\n");
    modal("비슷한 말 · 주제가 아닌 말", (body, close) => {
      mount(body, html`<form id="lw-form" class="stack">
        ${area("lw-syn", "비슷한 말(한 줄에 '질문 낱말 = 자료 표현, 자료 표현')", syn, "질문 낱말이 이 말로 시작하고 자료에 없으면, 오른쪽 표현으로 한 번 더 찾습니다.", 10)}
        ${area("lw-ign", "주제가 아닌 말(쉼표나 줄바꿈으로)", lex.ignore_words.join(", "), "질문의 주제로 세지 않는 말입니다(띄어 쓰지 않은 낱말 하나씩).", 4)}
        <div class="foot"><button type="button" class="btn" id="lw-cancel">취소</button><button class="btn primary">저장</button></div></form>`);
      $("#lw-cancel", body).onclick = close;
      $("#lw-form", body).onsubmit = async (e) => {
        e.preventDefault();
        const synonyms = {};
        for (const ln of lines($("#lw-syn", body).value)) {
          const [k, v] = ln.split("=");
          if (k && v) synonyms[k.trim()] = words(v);
        }
        if (await save(() => api.put("/admin/lexicon/words", { synonyms, ignore_words: words($("#lw-ign", body).value) }), "저장했습니다.")) close();
      };
    }, { wide: true });
  }

  draw();
  loadMisses();
}
