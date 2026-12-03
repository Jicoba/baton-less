// ② 검색: 하이브리드(의미+키워드) · 의미(벡터) · 키워드, 형식·폴더 필터, 검색 연산자, 개인정보 가리기
import { api } from "../api.js";
import { featurePreview } from "../explain.js";
import { openPreview } from "../preview.js";
import { $, $$, docIcon, esc, fmtBadge, html, mount, raw, splitPath, toast, highlightTerms, pageChip } from "../ui.js";
import { setUrl } from "../nav.js";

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
        ${pageChip("search")}<h1>검색</h1>
        <p class="sub">올린 자료에서 뜻이 가까운 내용(벡터)과 낱말이 맞는 내용(키워드)을 찾고, 결과마다 파일·쪽·셀 위치를 보여 줍니다.</p>
      </div>
    </div>
    <div class="card" style="margin-bottom:16px">
      <form class="searchbar" id="search-form">
        <input class="input" id="q" type="search" placeholder="예: 강의실을 빌리는 일정은 언제까지 확정해야 하나" value="${state.q}" autocomplete="off" aria-label="검색어">
        <button class="btn primary" data-result="결과마다 파일 이름과 쪽 · 문단 · 셀 위치가 붙어 나오고, 누르면 원문의 그 자리로 갑니다">검색</button>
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
      <div class="row small" id="q-examples" style="margin-top:12px"><span class="muted">예시:</span>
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
    setUrl(`/p/${pid}/search?${qs}`);
  };

  async function run() {
    state.q = $("#q").value.trim(); // 방식·필터를 바꿀 때도 지금 입력한 검색어로 찾는다
    const box = $("#results");
    $("#q-examples").classList.toggle("hidden", Boolean(state.q));
    if (!state.q.trim()) {
      return mount(box, html`<div class="card empty empty-fx"><div class="lead-in"><div class="big">무엇을 찾을까요?</div>
        <p>검색어를 넣거나 위의 예시를 눌러 보세요.${done.length ? "" : " (먼저 자료를 올려야 합니다)"} 문장으로 물어도 뜻이 가까운 내용을 찾습니다.</p></div>${featurePreview("search")}</div>`);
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
        ${res.hits.length ? html`<div class="search-split">
            <div class="card search-list" role="listbox" aria-label="검색 결과">${res.hits.map((h, i) => hitView(h, i, (res.terms || []).join(" ") || res.query))}</div>
            <aside class="card search-preview" id="hit-preview" aria-label="고른 결과 미리보기"></aside></div>`
          : html`<div class="card empty">맞는 내용이 없습니다. 다른 낱말이나 '의미(벡터)' 방식으로 찾아보세요.</div>`}`);
      hits = res.hits;
      if (hits.length) showHit(0);
    } catch (err) {
      mount(box, html`<div class="notice fail">${err.message}</div>`);
    }
  }

  let hits = [];
  // 고른 결과: 찾은 구절 + 문서 미리보기(개인정보 가리기를 따른다). 가린 PDF 는 만드는 데 시간이 걸리므로 누를 때 불러온다
  function showHit(i) {
    const h = hits[i];
    const box = $("#hit-preview");
    if (!h || !box) return;
    $$(".result").forEach((el, k) => el.classList.toggle("on", k === i));
    const pdf = h.ext === "pdf";
    const page = pdf && /^(\d+)쪽/.exec(h.label || "");
    const src = pdf ? `/api/documents/${h.document_id}/${state.mask ? "deidentified" : "original"}?inline=true${page ? `#page=${page[1]}` : ""}` : `/api/documents/${h.document_id}/preview?deid=${state.mask}`;
    const frame = () => (pdf ? html`<iframe class="preview-frame" src="${src}" title="문서 미리보기"></iframe>`
      : html`<iframe class="preview-frame" src="${src}" title="문서 미리보기" sandbox referrerpolicy="no-referrer"></iframe>`);
    const href = `/p/${pid}/doc/${h.document_id}?seg=${h.seg_start}${state.mask ? "&deid=1" : ""}`;
    const later = pdf && state.mask;
    mount(box, html`<div class="pv-head">${docIcon(h.ext)}
        <div class="pv-title"><b title="${h.rel_path}">${h.filename}</b><span>${[h.label, h.heading].filter(Boolean).join(" · ")}</span></div></div>
      <div class="row pv-actions"><a class="btn sm primary" href="${href}">원문에서 보기</a><a class="btn sm" href="/p/${pid}/brain?node=d%3A${h.document_id}">관계 보기</a></div>
      <div class="pv-frame" id="pv-frame">${later ? html`<div class="pv-later">
          <blockquote class="quote">${raw(highlightTerms(esc(h.text.slice(0, 700)), state.q).replace(/\[[^\[\]<>]{1,12}\]/g, (m) => `<span class="deid-token">${m}</span>`))}</blockquote>
          <div class="row small"><span class="muted">개인정보를 가린 PDF 는 만드는 데 조금 걸립니다.</span><button class="btn sm" id="pv-load">미리보기 불러오기</button></div></div>` : frame()}</div>`);
    if (later) $("#pv-load").onclick = () => mount($("#pv-frame"), frame());
  }

  function hitView(h, i, q) {
    const [dir] = splitPath(h.rel_path);
    const snippet = highlightTerms(esc(h.text.length > 600 ? h.text.slice(0, 600) + "…" : h.text), q)
      .replace(/\[[^\[\]<>]{1,12}\]/g, (m) => `<span class="deid-token">${m}</span>`);
    const href = `/p/${pid}/doc/${h.document_id}?seg=${h.seg_start}&q=${encodeURIComponent(q)}${state.mask ? "&deid=1" : ""}`;
    const page = h.ext === "pdf" && /^(\d+)쪽/.exec(h.label || "");
    return html`
      <div class="result" data-hit="${i}">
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
        <div class="result-actions"><button class="btn ghost sm" data-preview="${i}">미리보기</button><a class="btn ghost sm" href="/p/${pid}/brain?node=d%3A${h.document_id}">관계 보기</a></div>
        <div class="meta"><span>${dir}</span><span>·</span><a href="${href}">원문에서 보기 →</a>
          ${page ? html`<span>·</span><a href="/api/documents/${h.document_id}/original?inline=true#page=${page[1]}" target="_blank" rel="noopener">원본 PDF ${page[1]}쪽 ↗</a>` : ""}</div>
      </div>`;
  }

  // 넓은 화면은 옆 패널, 좁은 화면은 창으로 미리 본다
  const split = () => matchMedia("(min-width: 1180px)").matches;
  $("#results").addEventListener("click", (e) => {
    const b = e.target.closest("[data-preview]");
    if (b) {
      const i = Number(b.dataset.preview);
      if (split()) showHit(i);
      else openPreview({ id: hits[i].document_id, ext: hits[i].ext, name: hits[i].filename, pid });
      return;
    }
    if (e.target.closest("a, button, summary")) return;
    const card = e.target.closest("[data-hit]");
    if (card && split()) showHit(Number(card.dataset.hit));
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
