// ② 검색: 하이브리드(의미+키워드) · 의미(벡터) · 키워드, 형식·폴더 필터, 검색 연산자, 개인정보 가리기
import { api } from "../api.js";
import { openPreview } from "../preview.js";
import { $, $$, esc, fmtBadge, html, mount, raw, splitPath, toast, highlightTerms } from "../ui.js";

const MODES = [["hybrid", "하이브리드"], ["vector", "의미(벡터)"], ["keyword", "키워드"]];
const EXAMPLES = ["강의실을 빌리는 일정은 언제까지 확정해야 하나", "강사료 단가", "교육생 모집 기간", "성과보고 제출 기한", "학습관리시스템 계정 오류",
  '대관 "10. 31." 형식:한글'];
const OP_LABEL = { phrases: "구문", excludes: "빼기", exts: "형식", paths: "폴더" };

export async function render(main, { project, query }) {
  const pid = project.id;
  const docs = await api.get(`/projects/${pid}/documents`);
  const done = docs.filter((d) => d.status === "done");
  const exts = [...new Set(done.map((d) => d.ext))].sort();
  const folders = [...new Set(done.map((d) => splitPath(d.rel_path)[0]).filter(Boolean))].sort();
  const state = {
    q: query.get("q") || "", mode: query.get("mode") || "hybrid", mask: query.get("mask") !== "0",
    exts: new Set((query.get("ext") || "").split(",").filter(Boolean)), path: query.get("path") || "",
  };

  mount(main, html`
    <div class="page-head">
      <div>
        <h1>검색</h1>
        <p class="sub">올린 자료에서 뜻이 가까운 내용(벡터)과 낱말이 맞는 내용(키워드)을 찾고, 결과마다 파일·쪽·셀 위치를 보여 줍니다.</p>
      </div>
    </div>
    <div class="card" style="margin-bottom:16px">
      <form class="searchbar" id="search-form">
        <input class="input" id="q" type="search" placeholder="예: 강의실을 빌리는 일정은 언제까지 확정해야 하나" value="${state.q}" autocomplete="off" aria-label="검색어">
        <button class="btn primary">검색</button>
      </form>
      <div class="filters">
        <div class="tabs" id="mode-tabs">${MODES.map(([k, l]) => html`<button type="button" data-mode="${k}" class="${state.mode === k ? "on" : ""}">${l}</button>`)}</div>
        <div class="chips" id="ext-chips">${exts.map((e) => html`<button type="button" class="chip ${state.exts.has(e) ? "on" : ""}" data-ext="${e}">${e.toUpperCase()}</button>`)}</div>
        <select class="select input" id="folder" style="height:32px;max-width:260px" aria-label="폴더">
          <option value="">모든 폴더</option>
          ${folders.map((f) => html`<option value="${f}" ${state.path === f ? "selected" : ""}>${f}</option>`)}
        </select>
        <label class="check"><input type="checkbox" id="mask" ${state.mask ? "checked" : ""}> 개인정보 가리기</label>
      </div>
      <div class="row small" style="margin-top:12px"><span class="muted">예시:</span>
        ${EXAMPLES.map((e) => html`<button type="button" class="chip" data-example="${e}">${e}</button>`)}</div>
      <details class="small muted" style="margin-top:10px"><summary>검색 연산자</summary>
        <div style="margin-top:6px"><code>"10. 31."</code> 그대로 들어간 곳만 · <code>-메일</code> 그 낱말이 있는 곳 빼기 ·
          <code>형식:pdf</code> (한글·엑셀·워드·공문(ODT)·파워포인트·메일·텍스트, 쉼표로 여러 개) · <code>폴더:회의</code> 경로에 그 글이 든 문서만</div></details>
    </div>
    <div id="results"></div>`);

  const sync = () => {
    const qs = new URLSearchParams({ q: state.q, mode: state.mode });
    if (!state.mask) qs.set("mask", "0");
    if (state.exts.size) qs.set("ext", [...state.exts].join(","));
    if (state.path) qs.set("path", state.path);
    history.replaceState(null, "", `#/p/${pid}/search?${qs}`);
  };

  async function run() {
    state.q = $("#q").value.trim(); // 방식·필터를 바꿀 때도 지금 입력한 검색어로 찾는다
    const box = $("#results");
    if (!state.q.trim()) {
      return mount(box, html`<div class="card empty">검색어를 넣거나 예시를 눌러 보세요.${done.length ? "" : " (먼저 자료를 올려야 합니다)"}</div>`);
    }
    sync();
    mount(box, html`<div class="card empty">찾는 중…</div>`);
    const qs = new URLSearchParams({ q: state.q, mode: state.mode, mask: state.mask });
    state.exts.forEach((e) => qs.append("ext", e));
    if (state.path) qs.set("path", state.path);
    try {
      const t0 = performance.now();
      const res = await api.get(`/projects/${pid}/search?${qs}`);
      const ms = Math.round(performance.now() - t0);
      mount(box, html`
        ${res.notice ? html`<div class="notice warn" style="margin-bottom:12px">${res.notice}</div>` : ""}
        <div class="row small muted" style="margin-bottom:8px">
          <span>${res.mode_label} · 결과 ${res.hits.length}개 · ${ms}ms</span>
          ${Object.entries(res.operators || {}).map(([k, v]) => html`<span class="badge outline">${OP_LABEL[k]}: ${v.join(", ")}</span>`)}
          ${res.embed_model ? html`<span>· 임베딩 ${res.embed_model}</span>` : ""}
          ${res.masked ? html`<span class="badge info">개인정보 가림</span>` : ""}
        </div>
        <div class="card" style="padding:0">
          ${res.hits.length ? res.hits.map((h, i) => hitView(h, i, (res.terms || []).join(" ") || res.query)) : html`<div class="empty">맞는 내용이 없습니다. 다른 낱말이나 '의미(벡터)' 방식으로 찾아보세요.</div>`}
        </div>`);
    } catch (err) {
      mount(box, html`<div class="notice fail">${err.message}</div>`);
    }
  }

  function hitView(h, i, q) {
    const [dir] = splitPath(h.rel_path);
    const snippet = highlightTerms(esc(h.text.length > 600 ? h.text.slice(0, 600) + "…" : h.text), q)
      .replace(/\[[^\[\]<>]{1,12}\]/g, (m) => `<span class="deid-token">${m}</span>`);
    const href = `#/p/${pid}/doc/${h.document_id}?seg=${h.seg_start}&q=${encodeURIComponent(q)}${state.mask ? "&deid=1" : ""}`;
    const page = h.ext === "pdf" && /^(\d+)쪽/.exec(h.label || "");
    return html`
      <div class="result">
        <div class="result-head">
          <span class="rank">${i + 1}</span>
          ${fmtBadge(h.ext)}
          <a class="result-title" href="${href}">${h.filename}</a>
          <span class="badge info">${h.label || "본문"}</span>
          ${h.via.includes("vector") ? html`<span class="badge ok" title="코사인 유사도">의미 ${h.vector_score !== null ? h.vector_score.toFixed(3) : ""}</span>` : ""}
          ${h.via.includes("keyword") ? html`<span class="badge muted">키워드</span>` : ""}
        </div>
        ${h.heading ? html`<div class="small muted" style="margin-top:4px">§ ${h.heading}</div>` : ""}
        <div class="snippet">${raw(snippet)}</div>
        <div class="result-actions"><button class="btn sm" data-preview="${h.document_id}" data-ext="${h.ext}" data-name="${h.filename}">미리보기</button><a class="btn sm" href="#/p/${pid}/brain?node=d%3A${h.document_id}">관계 보기</a></div>
        <div class="meta"><span>${dir}</span><span>·</span><a href="${href}">원문에서 보기 →</a>
          ${page ? html`<span>·</span><a href="/api/documents/${h.document_id}/original?inline=true#page=${page[1]}" target="_blank" rel="noopener">원본 PDF ${page[1]}쪽 ↗</a>` : ""}</div>
      </div>`;
  }

  $("#results").addEventListener("click", (e) => {
    const b = e.target.closest("[data-preview]");
    if (b) openPreview({ id: Number(b.dataset.preview), ext: b.dataset.ext, name: b.dataset.name, pid });
  });
  $("#search-form").onsubmit = (e) => { e.preventDefault(); run(); };
  $$("#mode-tabs button").forEach((b) => (b.onclick = () => {
    state.mode = b.dataset.mode;
    $$("#mode-tabs button").forEach((x) => x.classList.toggle("on", x === b));
    run();
  }));
  $$("#ext-chips .chip").forEach((c) => (c.onclick = () => {
    const e = c.dataset.ext;
    state.exts.has(e) ? state.exts.delete(e) : state.exts.add(e);
    c.classList.toggle("on");
    run();
  }));
  $("#folder").onchange = (e) => { state.path = e.target.value; run(); };
  $("#mask").onchange = (e) => { state.mask = e.target.checked; run(); };
  $$("[data-example]").forEach((c) => (c.onclick = () => { $("#q").value = c.dataset.example; run(); }));
  if (!done.length) toast("처리된 문서가 없습니다. 먼저 자료를 올리세요.", true);
  run();
  $("#q").focus();
}
