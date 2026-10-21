// 원문 보기: 추출 단위(문단·표 행·시트 행)와 위치, 개인정보 강조, 비식별 보기, 놓친 개인정보 직접 지정
import { api } from "../api.js";
import { $, $$, esc, fmtBadge, fmtBytes, highlightTerms, html, modal, mount, raw, toast } from "../ui.js";

const TYPES = [["PERSON", "이름"], ["MOBILE", "휴대전화"], ["PHONE", "전화번호"], ["EMAIL", "이메일"], ["RRN", "주민등록번호"],
  ["FRN", "외국인등록번호"], ["ACCOUNT", "계좌번호"], ["CARD", "카드번호"], ["PASSPORT", "여권번호"], ["DRIVER", "운전면허번호"],
  ["BIZNO", "사업자등록번호"], ["CAR", "차량번호"], ["IP", "IP주소"], ["ADDRESS", "주소"]];

export async function render(main, { params, query, project, refreshNav }) {
  const [pid, did] = params;
  const targetSeg = query.has("seg") ? Number(query.get("seg")) : null;
  const q = query.get("q") || "";
  let deid = query.get("deid") === "1";
  let doc;

  async function load() {
    doc = await api.get(`/documents/${did}?deid=${deid}`);
    draw();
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
    mount(main, html`
      <div class="page-head">
        <div style="min-width:0">
          <div class="small"><a href="#/p/${pid}">← 문서 목록</a>${q ? html` · <a href="#/p/${pid}/search?q=${encodeURIComponent(q)}">검색 결과로</a>` : ""}</div>
          <h1 style="margin-top:6px;word-break:break-all">${doc.filename}</h1>
          <div class="doc-meta" style="margin-top:6px">
            ${fmtBadge(doc.ext)}<span>${doc.rel_path}</span><span>${fmtBytes(doc.size)}</span>
            ${meta.page_count ? html`<span>${meta.page_count}쪽</span>` : ""}
            ${meta.sheets ? html`<span>시트 ${meta.sheets.length}개</span>` : ""}
            <span>추출 단위 ${doc.segment_count}개</span>
            ${meta.hwp_version ? html`<span>HWP ${meta.hwp_version}</span>` : ""}
          </div>
        </div>
        <div class="actions">
          <div class="tabs" id="view-tabs">
            <button class="${deid ? "" : "on"}" data-v="0">원문</button>
            <button class="${deid ? "on" : ""}" data-v="1">비식별 보기</button>
          </div>
          <a class="btn" href="/api/documents/${did}/original">원본 내려받기</a>
          <a class="btn" href="/api/documents/${did}/deidentified">비식별본 내려받기</a>
        </div>
      </div>
      ${doc.warnings.length ? html`<div class="notice warn" style="margin-bottom:12px">${doc.warnings.join(" · ")}</div>` : ""}
      <div class="card" style="margin-bottom:12px">
        <div class="row small">
          <b>개인정보 ${doc.pii_count}건</b>
          ${Object.entries(piiTypes).map(([t, n]) => html`<span class="badge pii-${t}">${(TYPES.find((x) => x[0] === t) || [t, t])[1]} ${n}</span>`)}
          <span class="spacer"></span>
          <span class="muted tiny">${deid ? "프로젝트의 비식별 방식으로 바꾼 모습입니다." : "강조된 값을 누르면 '개인정보 아님'으로 뺄 수 있고, 글자를 끌어 선택하면 개인정보로 지정할 수 있습니다."}</span>
        </div>
      </div>
      <div class="card">
        <div class="segments" id="segments">
          ${doc.segments.map((s) => {
            const g = groupKey(s);
            const brk = g && g !== lastGroup ? html`<div class="page-break">${g}</div>` : "";
            if (g) lastGroup = g;
            return html`${brk}<div class="seg ${s.kind}" id="seg-${s.ord}" data-sid="${s.id}">
              <div class="loc">${s.label}</div><div class="txt">${raw(segText(s))}</div></div>`;
          })}
        </div>
      </div>`);

    $$("#view-tabs button").forEach((b) => (b.onclick = () => { deid = b.dataset.v === "1"; load(); }));
    if (!deid) bindReview();
    if (targetSeg !== null) {
      const el = document.getElementById(`seg-${targetSeg}`);
      if (el) { el.scrollIntoView({ block: "center" }); el.classList.add("flash"); }
    }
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
