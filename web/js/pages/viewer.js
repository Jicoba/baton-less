// 원문 보기: 원본 모양 미리보기(PDF·HWPX·엑셀·워드 — 출처 위치로 이동), 추출 단위(문단·표 행·시트 행)와 위치, 개인정보 강조,
// 비식별 보기, 마크다운, 놓친 개인정보 직접 지정, 다른 버전과 비교(신구대조), PDF 원본 해당 쪽 열기
import { api, waitJob } from "../api.js";
import { aiLock, capabilities, showSource } from "../ai.js";
import { $, $$, esc, fmtBadge, fmtBytes, highlightTerms, html, icon, modal, mount, progressBar, raw, splitPath, toast, pageChip, fmtDate, fmtNum } from "../ui.js";
import { buildGraph, docDate, docLinks } from "./brain_model.js";
import * as jobs from "../jobs.js";
import { go, setUrl } from "../nav.js";

const DEID_LABEL = { pdf: "비식별 PDF", hwp: "비식별 한글(HWPX)", hwpx: "비식별 한글(HWPX)", docx: "비식별 한글(HWPX)", odt: "비식별 한글(HWPX)", pptx: "비식별 한글(HWPX)",
  xlsx: "비식별 엑셀", xlsm: "비식별 엑셀", csv: "비식별 CSV" };
const DEID_HINT = { pdf: "개인정보 자리를 검게 칠하고 글자 층을 없앤 그림 PDF", hwp: "문단·표를 살린 한글 문서", hwpx: "문단·표를 살린 한글 문서",
  docx: "문단·표를 살린 한글 문서", odt: "문단·표를 살린 한글 문서", pptx: "문단·표를 살린 한글 문서", xlsx: "서식을 유지한 엑셀", xlsm: "서식을 유지한 엑셀", csv: "같은 형식의 CSV" };

const TYPES = [["PERSON", "이름"], ["MOBILE", "휴대전화"], ["PHONE", "전화번호"], ["EMAIL", "이메일"], ["RRN", "주민등록번호"],
  ["FRN", "외국인등록번호"], ["ACCOUNT", "계좌번호"], ["CARD", "카드번호"], ["PASSPORT", "여권번호"], ["DRIVER", "운전면허번호"],
  ["BIZNO", "사업자등록번호"], ["CAR", "차량번호"], ["IP", "IP주소"], ["ADDRESS", "주소"]];

export async function render(main, { params, query, project, refreshNav }) {
  const [pid, did] = params;
  // 연결 패널: 기존 API 로 만든 그래프에서 이 문서의 연결을 읽는다(한 번만 불러온다)
  let graphLoad = null;
  const graph = () => (graphLoad ||= Promise.all([api.get(`/projects/${pid}/documents`), api.get(`/projects/${pid}/handover`)])
    .then(([documents, handover]) => buildGraph([{ project, documents, handover }])));
  const targetSeg = query.has("seg") ? Number(query.get("seg")) : null;
  const q = query.get("q") || "";
  // 목록에서 열면 원본 모양(미리보기), 출처·검색에서 열면 추출 단위(그 위치 강조)부터 보여 준다
  const asked = query.get("view");
  let view = ["md", "preview", "raw", "summary"].includes(asked) ? asked : query.get("deid") === "1" ? "deid"
    : targetSeg === null && !q ? "preview" : "raw";
  let deid = view === "deid";
  let mdDeid = true;
  let pvDeid = query.get("pvdeid") === "1";
  let doc;

  async function load() {
    deid = view === "deid";
    doc = await api.get(`/documents/${did}?deid=${deid}`);
    draw();
    if (view === "md") loadMarkdown();
    if (view === "summary") loadSummary();
  }

  // 오른쪽 패널: 정보(통계) · 개요 · 연결 · 내려받기
  function objectSide(piiTypes) {
    const meta = doc.meta || {};
    const when = docDate(doc);
    const heads = doc.segments.filter((s) => s.kind === "heading"
      || (s.kind === "paragraph" && s.text.trim().length < 44 && /^(?:[□■◆▶◇]\s*|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\.\s*|\d{1,2}\.\s)/.test(s.text.trim()))).slice(0, 24);
    const rows = [
      ["형식", `${doc.format || doc.ext} · ${fmtBytes(doc.size)}`],
      meta.page_count ? ["쪽", `${meta.page_count}쪽`] : null,
      meta.sheets ? ["시트", `${meta.sheets.length}개`] : null,
      ["추출 단위", `${fmtNum(doc.segment_count)}개`],
      ["글자", fmtNum(doc.char_count)],
      when ? [{ modified: "최종 수정", created: "작성", processed: "처리" }[when.source], fmtDate(when.at).slice(0, 10)] : null,
      meta.hwp_version ? ["HWP", meta.hwp_version] : null,
    ].filter(Boolean);
    return html`<aside class="obj-side" aria-label="문서 정보">
      <section class="side-sec"><h3>정보</h3>
        <dl class="side-kv">${rows.map(([k, v]) => html`<dt>${k}</dt><dd>${v}</dd>`)}<dt>경로</dt><dd class="wrap">${doc.rel_path}</dd></dl></section>
      <section class="side-sec"><h3>개인정보 <span class="n">${fmtNum(doc.pii_count)}</span></h3>
        ${Object.keys(piiTypes).length ? html`<div class="chips">${Object.entries(piiTypes).map(([t, n]) => html`<span class="badge pii-${t}">${(TYPES.find((x) => x[0] === t) || [t, t])[1]} ${n}</span>`)}</div>` : html`<span class="tiny faint">찾은 값이 없습니다.</span>`}</section>
      ${heads.length ? html`<section class="side-sec"><h3>개요 <span class="n">${heads.length}</span></h3>
        <div class="side-links">${heads.map((s) => html`<button class="side-a" data-outline="${s.ord}" title="${s.text}">${s.text.trim().replace(/^[□■◆▶◇]\s*/, "")}</button>`)}</div></section>` : ""}
      <section class="side-sec" id="obj-links"><h3>연결</h3><span class="tiny faint">불러오는 중…</span></section>
      <section class="side-sec"><h3>내려받기</h3>
        <div class="side-links">
          ${doc.ext === "pdf" ? html`<a class="side-a" href="/api/documents/${did}/original?inline=true" target="_blank" rel="noopener">원본 PDF 열기 ↗</a>` : ""}
          <a class="side-a" href="/api/documents/${did}/original">원본 내려받기</a>
          ${doc.ext === "hwp" ? html`<a class="side-a" href="/api/documents/${did}/hwpx" title="HWP 를 HWPX 로 바꾼 변환본(원본은 그대로)">HWPX 로 내려받기</a>` : ""}
          <a class="side-a" href="/api/documents/${did}/deidentified" title="${DEID_HINT[doc.ext] || "개인정보를 바꾼 텍스트"}">${DEID_LABEL[doc.ext] || "비식별 텍스트"} 내려받기</a>
        </div></section>
    </aside>`;
  }

  // 이 문서를 근거로 쓰는 곳(유형별로 묶어서)
  async function fillLinks() {
    const paint = (tpl) => { const el = $("#obj-links"); if (el) mount(el, tpl); };
    try {
      const g = await graph();
      const l = docLinks(g, `d:${did}`);
      const group = (title, nodes, sub) => (nodes.length ? html`<div class="side-group-label">${title} <span class="n">${nodes.length}</span></div>
        <div class="side-links">${nodes.slice(0, 8).map((n) => html`<a class="side-a" href="/p/${pid}/brain?node=${encodeURIComponent(n.id)}" title="${n.full}">${n.label}${sub ? html`<span class="s">${sub(n)}</span>` : ""}</a>`)}</div>
        ${nodes.length > 8 ? html`<span class="tiny faint">외 ${nodes.length - 8}개</span>` : ""}` : "");
      const total = l.topics.length + l.tasks.length + l.persons.length + l.related.length;
      paint(html`<h3>연결 <span class="n">${total}</span></h3>
        ${total ? "" : html`<span class="tiny faint">아직 이 문서를 근거로 쓴 항목이 없습니다.</span>`}
        ${group("근거로 쓰인 장", l.topics)}${group("이어진 업무", l.tasks, (t) => t.taskKind)}${group("나오는 관계자", l.persons)}
        ${l.related.length ? html`<div class="side-group-label">관련 문서 <span class="n">${l.related.length}</span></div>
          <div class="side-links">${l.related.slice(0, 6).map((r) => html`<a class="side-a" href="/p/${pid}/doc/${r.node.doc.id}" title="${r.reason}">${r.node.label}</a>`)}</div>` : ""}
        <a class="tiny" href="/p/${pid}/brain?node=d%3A${did}">Brain 에서 전체 보기 →</a>`);
    } catch {
      paint(html`<h3>연결</h3><span class="tiny faint">연결 정보를 불러오지 못했습니다.</span>`);
    }
  }

  /** 미리보기 안에서 갈 위치: PDF 는 쪽(#page=), 나머지는 추출기 번호와 같은 요소 id(app/preview) */
  function anchorOf(s) {
    const loc = s?.loc || {};
    if (doc.ext === "pdf") return loc.page ? `page=${loc.page}` : "";
    if (loc.sheet !== undefined && loc.row) return `x${Math.max(0, (doc.meta?.sheets || []).indexOf(loc.sheet))}-r-${loc.row}`;
    if (loc.table && loc.row) return `t-${loc.table}-r-${loc.row}`;
    if (loc.para && !loc.attachment) return `p-${loc.para}`;
    return s ? `seg-${s.ord}` : "";
  }

  function previewBox() {
    const target = targetSeg !== null ? doc.segments.find((s) => s.ord === targetSeg) : null;
    const anchor = anchorOf(target);
    const pdf = doc.ext === "pdf";
    const src = (pdf ? `/api/documents/${did}/${pvDeid ? "deidentified" : "original"}?inline=true`
      : `/api/documents/${did}/preview?deid=${pvDeid}`) + (anchor ? `#${anchor}` : "");
    const converted = doc.meta?.converted === "hwpx" || doc.ext === "hwp";
    const partial = ["pptx", "eml", "txt", "md", "odt"].includes(doc.ext);
    return html`<div class="card preview-card">
      <div class="row small" style="margin-bottom:8px">
        <label class="check"><input type="checkbox" id="pv-deid" ${pvDeid ? "checked" : ""}> 개인정보 가리기</label>
        <span class="muted">${pdf ? "브라우저의 PDF 보기로 엽니다." : converted ? `HWP 를 HWPX 로 바꾼 변환본으로 그립니다(${doc.meta?.convert_method === "hancom" ? "한컴오피스 — 서식 포함" : "내장 변환기 — 문단·표 구조, 글꼴·그림 제외"}).`
          : partial ? "이 형식은 추출한 문단·표로 문서 모양을 만듭니다(원본 서식과 다를 수 있음)."
          : "원본의 글자 모양·표·칸 합치기·그림을 그대로 그립니다."}${target ? html` <b>${target.label}</b> 위치를 노랗게 표시했습니다.` : ""}</span>
        <span class="spacer"></span>
        <a class="btn sm" href="${src}" target="_blank" rel="noopener">새 창으로 ↗</a>
      </div>
      ${pdf ? html`<iframe class="preview-frame" src="${src}" title="원본 미리보기"></iframe>`
        : html`<iframe class="preview-frame" src="${src}" title="원본 미리보기" sandbox referrerpolicy="no-referrer"></iframe>`}
    </div>`;
  }

  // AI 요약: 문서마다 저장해 두고(다시 만들 수 있음), 문장마다 근거(S 번호 → 추출 단위)를 붙인다
  async function loadSummary(make = false) {
    const box = $("#sum-box");
    if (!box) return;
    let caps = null;
    let saved = null;
    try { [caps, saved] = await Promise.all([capabilities(), api.get(`/documents/${did}/summary`)]); } catch (err) { return mount(box, html`<div class="notice fail">${err.message}</div>`); }
    const s = saved.summary;
    const can = caps.features.summary.available;
    // 요약은 작업으로 돈다 — 화면을 떠났다 돌아와도 진행 중이면 이어서 보인다
    const follow = async (job) => {
      const show = (j) => mount(box, html`<div class="job"><div class="msg">${j.message}</div>${progressBar(j.progress)}
        <div class="tiny faint">다른 화면으로 옮겨도 계속 요약합니다.</div></div>`);
      show(job);
      const final = await waitJob(job.id, (j) => (box.isConnected ? show(j) : false), 900);
      if (!box.isConnected) return;
      toast(final.message, final.status !== "done");
      return loadSummary();
    };
    if (make && can) {
      try {
        return await follow((await api.post(`/documents/${did}/summary`, {})).job);
      } catch (err) { toast(err.message, true); }
    } else if (!make) {
      const running = (await jobs.fresh()).find((j) => j.kind === "summary" && jobs.isActive(j) && j.meta?.document_id === did);
      if (running) return follow(running);
    }
    const point = (pt, i, list) => html`<li>${pt.text}
      ${pt.flags.includes("unverified") ? html` <span class="flag fail" title="근거에 없는 값: ${pt.missing.join(", ")}">검증 필요</span>` : ""}
      ${pt.flags.includes("uncited") ? html` <span class="flag muted">근거 없음</span>` : ""}
      <span class="srcs" style="margin-left:6px">${pt.citations.slice(0, 3).map((c, k) => html`<button type="button" class="src-chip" data-sum="${list}:${i}:${k}">${c.label}</button>`)}</span></li>`;
    mount(box, html`
      ${can ? "" : aiLock(caps, "summary")}
      ${s ? html`<div class="card summary-card">
          <div class="one">${s.one_line || doc.title}</div>
          <ul>${s.points.map((pt, i) => point(pt, i, "p"))}</ul>
          ${s.actions?.length ? html`<h3 style="margin:20px 0 8px">후임자가 할 일</h3><ul>${s.actions.map((pt, i) => point(pt, i, "a"))}</ul>` : ""}
          <div class="row tiny faint" style="margin-top:16px"><span>${s.model} · ${(s.elapsed_ms / 1000).toFixed(1)}초 · 추출 단위 ${s.read_segments}/${s.total_segments}개를 읽음</span>
            <span class="spacer"></span><button class="btn sm" id="sum-make" ${can ? "" : "disabled"}>${can ? "" : icon("lock")}다시 요약</button></div>
        </div>` : html`<div class="card empty"><div class="big">아직 요약이 없습니다</div>
          <p class="small muted" style="margin-bottom:16px">AI 가 이 문서의 목적·주요 내용·일정·후속 조치를 근거 위치와 함께 요약합니다.</p>
          <button class="btn primary" id="sum-make" ${can ? "" : "disabled"}>${can ? icon("spark") : icon("lock")}AI 로 요약</button></div>`}`);
    if ($("#sum-make")) $("#sum-make").onclick = () => loadSummary(true);
    $$("[data-sum]", box).forEach((b) => (b.onclick = () => {
      const [list, i, k] = b.dataset.sum.split(":");
      const pt = (list === "p" ? s.points : s.actions)[Number(i)];
      const c = pt.citations[Number(k)];
      showSource(pid, { document_id: did, seg: c.seg, label: c.label, rel_path: doc.rel_path, quote: c.quote, kind: doc.meta?.kind }, pt.text);
    }));
  }

  async function loadMarkdown() {
    const box = $("#md-box");
    if (!box) return;
    mount(box, html`<div class="loading">마크다운으로 바꾸는 중…</div>`);
    try {
      const md = await api.get(`/documents/${did}/markdown?deid=${mdDeid}`);
      mount(box, html`
        <div class="row small" style="margin-bottom:10px">
          <label class="check"><input type="checkbox" id="md-deid" ${mdDeid ? "checked" : ""}> 개인정보 가리기</label>
          <span class="muted">표는 마크다운 표로, 쪽·시트는 소제목으로 바꿉니다. 다른 AI 도구에 넣을 때는 가린 글을 쓰세요.</span>
          <span class="spacer"></span>
          <button class="btn sm" id="md-copy">복사</button>
          <a class="btn sm" href="/api/documents/${did}/markdown?deid=${mdDeid}&download_file=true">.md 내려받기</a>
        </div>
        <pre class="md" id="md-text">${md.markdown}</pre>`);
      $("#md-deid").onchange = (e) => { mdDeid = e.target.checked; loadMarkdown(); };
      $("#md-copy").onclick = async () => {
        try { await navigator.clipboard.writeText(md.markdown); toast("복사했습니다."); } catch { toast("복사하지 못했습니다(브라우저 권한).", true); }
      };
    } catch (err) { mount(box, html`<div class="notice fail">${err.message}</div>`); }
  }

  function segText(s) {
    if (deid) {
      const t = esc(s.deid_text ?? s.text).replace(/\[[^\[\]]{1,12}\]/g, (m) => `<span class="deid-token">${m}</span>`);
      return highlightTerms(t, q);
    }
    let out = "", pos = 0;
    for (const m of s.pii) {
      if (m.start < pos) continue;
      out += esc(s.text.slice(pos, m.start));
      out += `<mark class="pii pii-${m.type}${m.method === "manual" ? " manual" : ""}" data-fid="${m.id}" title="${esc(m.label)}${m.method === "manual" ? " (사람 지정)" : ""}">${esc(s.text.slice(m.start, m.end))}</mark>`;
      pos = m.end;
    }
    out += esc(s.text.slice(pos));
    return highlightTerms(out, q);
  }

  function groupKey(s) {
    const loc = s.loc || {};
    if (loc.page) return `${loc.page}쪽`;
    if (loc.sheet) return `시트: ${loc.sheet}`;
    if (loc.attachment) return `첨부: ${loc.attachment}`;
    return "";
  }

  function draw() {
    const meta = doc.meta || {};
    let lastGroup = null;
    const piiTypes = {};
    doc.segments.forEach((s) => s.pii.forEach((m) => (piiTypes[m.type] = (piiTypes[m.type] || 0) + 1)));
    const pageLink = (g) => {
      const m = doc.ext === "pdf" && /^(\d+)쪽$/.exec(g);
      return m ? html` <a class="tiny" href="/api/documents/${did}/original?inline=true#page=${m[1]}" target="_blank" rel="noopener">원본 ${m[1]}쪽 열기 ↗</a>` : "";
    };
    mount(main, html`
      <div class="page-head obj-head">
        <div style="min-width:0">
          <div class="row obj-crumb">${pageChip("viewer")}${fmtBadge(doc.ext)}
            <a href="/p/${pid}">← 문서 목록</a>${q ? html`<a href="/p/${pid}/search?q=${encodeURIComponent(q)}">검색 결과로</a>` : ""}</div>
          <h1 class="obj-title">${doc.filename}</h1>
        </div>
        <div class="actions">
          <div class="tabs" id="view-tabs">
            <button class="${view === "preview" ? "on" : ""}" data-v="preview">미리보기</button>
            <button class="${view === "raw" ? "on" : ""}" data-v="raw">추출 원문</button>
            <button class="${view === "deid" ? "on" : ""}" data-v="deid">비식별 보기</button>
            <button class="${view === "md" ? "on" : ""}" data-v="md">마크다운</button>
            <button class="${view === "summary" ? "on" : ""}" data-v="summary">AI 요약</button>
          </div>
          <a class="btn" href="/p/${doc.project_id}/brain?node=d%3A${did}" title="이 문서가 어떤 주제·업무·문서와 이어지는지 봅니다">관계 보기</a>
          <button class="btn" id="compare-btn">다른 버전과 비교</button>
        </div>
      </div>
      <div class="obj-layout"><div class="obj-main">
      <div id="similar-box"></div>
      ${doc.warnings.length ? html`<div class="notice warn" style="margin-bottom:12px">${doc.warnings.join(" · ")}</div>` : ""}
      ${view === "raw" || view === "deid" ? html`<div class="notice small" style="margin-bottom:12px">${deid ? "프로젝트의 비식별 방식으로 바꾼 모습입니다." : "강조된 값을 누르면 '개인정보 아님'으로 뺄 수 있고, 글자를 끌어 선택하면 개인정보로 지정할 수 있습니다."}</div>` : ""}
      ${view === "preview" ? previewBox() : view === "md" ? html`<div class="card" id="md-box"></div>` : view === "summary" ? html`<div id="sum-box" class="stack"></div>` : html`<div class="card">
        <div class="segments" id="segments">
          ${doc.segments.map((s) => {
            const g = groupKey(s);
            const brk = g && g !== lastGroup ? html`<div class="page-break">${g}${pageLink(g)}</div>` : "";
            if (g) lastGroup = g;
            return html`${brk}<div class="seg ${s.kind}" id="seg-${s.ord}" data-sid="${s.id}">
              <div class="loc">${s.label}</div><div class="txt">${raw(segText(s))}</div></div>`;
          })}
        </div>
      </div>`}
      </div>${objectSide(piiTypes)}</div>`);

    $$("[data-outline]", main).forEach((b) => (b.onclick = () => {
      const ord = Number(b.dataset.outline);
      const el = document.getElementById(`seg-${ord}`);
      if (el) {
        el.scrollIntoView({ block: "center", behavior: "smooth" });
        el.classList.remove("flash");
        el.getBoundingClientRect();
        el.classList.add("flash");
      } else go(`/p/${pid}/doc/${did}?seg=${ord}&view=raw`);
    }));
    fillLinks();
    $$("#view-tabs button").forEach((b) => (b.onclick = () => {
      view = b.dataset.v;
      const qs = new URLSearchParams(q ? { q } : {});
      if (view === "deid") qs.set("deid", "1");
      if (view === "md" || view === "preview" || view === "raw") qs.set("view", view);
      if (targetSeg !== null) qs.set("seg", targetSeg);
      setUrl(`/p/${pid}/doc/${did}${qs.toString() ? "?" + qs : ""}`);
      load();
    }));
    $("#compare-btn").onclick = compareDialog;
    const pv = $("#pv-deid");
    if (pv) pv.onchange = (e) => { pvDeid = e.target.checked; draw(); };
    showSimilar();
    if (view === "raw") bindReview();
    if (targetSeg !== null) {
      const el = document.getElementById(`seg-${targetSeg}`);
      if (el) {
        el.scrollIntoView({ block: "center" });
        el.classList.add("flash");
        const go = document.createElement("button");
        go.className = "btn sm seg-preview";
        go.textContent = "이 위치를 원본 모양으로 보기";
        go.onclick = () => { view = "preview"; setUrl(`/p/${pid}/doc/${did}?seg=${targetSeg}&view=preview`); draw(); };
        el.querySelector(".txt")?.appendChild(go);
      }
    }
  }

  let similar = null;
  async function showSimilar() {
    if (similar === null) {
      try { similar = await api.get(`/documents/${did}/similar`); } catch { similar = []; }
    }
    const box = $("#similar-box");
    if (!box || !similar.length) return;
    mount(box, html`<div class="notice" style="margin-bottom:12px">이름이 비슷한 문서가 있습니다(다른 버전일 수 있음):
      ${similar.map((d, i) => html`${i ? " · " : " "}<a href="/p/${pid}/compare/${d.id}/${did}">${splitPath(d.rel_path)[1]}와 비교</a>`)}</div>`);
  }

  async function compareDialog() {
    const docs = (await api.get(`/projects/${pid}/documents`)).filter((d) => d.status === "done" && d.id !== did);
    const sims = new Set((similar || []).map((d) => d.id));
    modal("다른 버전과 비교", (body, close) => {
      mount(body, html`
        <form class="stack" id="cmp-form">
          <p class="small muted">고른 문서를 '이전 버전'(왼쪽), 지금 문서를 '이후 버전'(오른쪽)으로 맞대어 바뀐 문단·글자·표 칸을 보여 줍니다.</p>
          <div class="field"><label for="cmp-doc">비교할 문서</label>
            <select class="select input" id="cmp-doc">
              ${docs.sort((x, y) => (sims.has(y.id) - sims.has(x.id)) || x.rel_path.localeCompare(y.rel_path)).map((d) => html`<option value="${d.id}">${sims.has(d.id) ? "★ " : ""}${d.rel_path}</option>`)}
            </select></div>
          <label class="check"><input type="checkbox" id="cmp-deid"> 개인정보를 가리고 비교</label>
          <div class="foot"><button type="button" class="btn" id="cmp-cancel">취소</button><button class="btn primary">비교</button></div>
        </form>`);
      $("#cmp-cancel", body).onclick = close;
      $("#cmp-form", body).onsubmit = (e) => {
        e.preventDefault();
        close();
        go(`/p/${pid}/compare/${$("#cmp-doc", body).value}/${did}?deid=${$("#cmp-deid", body).checked ? 1 : 0}`);
      };
    });
  }

  async function addRule(payload) {
    try {
      await api.post(`/projects/${pid}/pii/rules`, payload);
      toast(payload.action === "exclude" ? "개인정보 아님으로 뺐습니다(프로젝트 전체에 반영)." : "개인정보로 지정했습니다(프로젝트 전체에 반영).");
      await load();
      refreshNav();
    } catch (err) { toast(err.message, true); }
  }

  let floating = null;
  const closeFloating = () => { floating?.remove(); floating = null; };

  function showFloating(x, y, content, bind) {
    closeFloating();
    floating = document.createElement("div");
    floating.className = "floating";
    floating.style.left = `${x}px`;
    floating.style.top = `${y}px`;
    floating.innerHTML = content;
    document.body.appendChild(floating);
    bind(floating);
  }

  function bindReview() {
    const box = $("#segments");
    box.addEventListener("click", (e) => {
      const mark = e.target.closest("mark.pii");
      if (!mark) return;
      const r = mark.getBoundingClientRect();
      showFloating(r.left + window.scrollX, r.bottom + window.scrollY + 6,
        `<span class="small" style="align-self:center;padding:0 4px">${esc(mark.title)}</span>
         <button class="btn sm danger" data-act="exclude">개인정보 아님</button>
         <button class="btn sm ghost" data-act="close">닫기</button>`,
        (f) => {
          f.querySelector('[data-act="exclude"]').onclick = () => { closeFloating(); addRule({ action: "exclude", finding_id: Number(mark.dataset.fid) }); };
          f.querySelector('[data-act="close"]').onclick = closeFloating;
        });
      e.stopPropagation();
    });
    box.addEventListener("mouseup", () => {
      const sel = window.getSelection();
      const text = sel?.toString().trim();
      if (!text || text.length < 2 || text.length > 100) return;
      const seg = sel.anchorNode?.parentElement?.closest(".seg");
      if (!seg || seg !== sel.focusNode?.parentElement?.closest(".seg")) return;
      const r = sel.getRangeAt(0).getBoundingClientRect();
      showFloating(r.left + window.scrollX, r.bottom + window.scrollY + 6,
        `<button class="btn sm primary" data-act="include">개인정보로 지정</button><button class="btn sm ghost" data-act="close">닫기</button>`,
        (f) => {
          f.querySelector('[data-act="include"]').onclick = () => { closeFloating(); includeDialog(text); };
          f.querySelector('[data-act="close"]').onclick = closeFloating;
        });
    });
    document.addEventListener("mousedown", onDocDown);
  }
  const onDocDown = (e) => { if (floating && !floating.contains(e.target)) closeFloating(); };

  function includeDialog(value) {
    modal("개인정보로 지정", (body, close) => {
      mount(body, html`
        <form class="stack" id="inc-form">
          <p class="small muted">이 값이 나오는 모든 문서에서 개인정보로 처리합니다.</p>
          <div class="field"><label>값</label><input class="input" id="inc-value" value="${value}" maxlength="300" required></div>
          <div class="field"><label>유형</label><select class="select input" id="inc-type">${TYPES.map(([k, l]) => html`<option value="${k}">${l}</option>`)}</select></div>
          <div class="foot"><button type="button" class="btn" id="inc-cancel">취소</button><button class="btn primary">지정</button></div>
        </form>`);
      $("#inc-cancel", body).onclick = close;
      $("#inc-form", body).onsubmit = (e) => {
        e.preventDefault();
        close();
        addRule({ action: "include", pii_type: $("#inc-type", body).value, value: $("#inc-value", body).value });
      };
    });
  }

  await load();
  return () => { closeFloating(); document.removeEventListener("mousedown", onDocDown); };
}
