// 한글 서식: 인수인계서·업무매뉴얼 한글(HWPX) 파일의 글꼴·크기·앞 기호(□ - *)·들여쓰기·꾸밈·출처 표시를 고른다.
// 고를 수 있는 것: 기본 서식 · 개조식 보고서 · 기관 보고서 · 기관 양식 올리기(HWPX, 한컴오피스가 있는 PC 면 HWP) · 다른 프로젝트에 올린 양식.
// 양식은 서버가 글자 모양·문단 모양·기호·꾸밈(제목 선 · 장 번호 상자 · 요약 상자 · 표 머리행 바탕)만 읽는다(글은 남기지 않음).
// [정하기]를 눌러야 프로젝트에 저장된다.
import { api } from "./api.js";
import { $, $$, html, icon, modal, mount, toast } from "./ui.js";

const ROLE_ORDER = ["title", "chapter", "item", "sub", "note", "table", "table_head"];
const sig = (s) => JSON.stringify([s.name, s.source, s.desc, s.roles]);
const pxOf = (pt) => Math.max(9.5, pt * 0.92).toFixed(1); // 견본 글자 크기(종이를 줄여 보이므로 작은 글자는 읽을 수 있게)
const mmPx = (mm) => (mm * 2.1).toFixed(1);

/** 견본 한 줄의 글꼴 스타일(색은 넣지 않는다 — 종이 면의 글자 색을 쓴다) */
function fontCss(r, extra = "") {
  const family = String(r.font || "").replace(/[^0-9A-Za-z가-힣ㄱ-ㆎ \-_.]/g, "");
  return `font-family:'${family}',serif;font-size:${pxOf(r.size)}px;font-weight:${r.bold ? 700 : 400};${extra}`;
}

/** 한글의 내어쓰기(첫 줄은 left, 둘째 줄부터 left + |indent|)를 CSS 로 */
function indentCss(r) {
  const hang = Math.max(0, -Number(r.indent || 0));
  const pad = Number(r.left || 0) + hang;
  return `padding-left:${mmPx(Math.max(0, pad))}px;text-indent:${mmPx(Number(r.indent || 0) < 0 ? -hang : Number(r.indent || 0))}px;`;
}

function chapterNo(n, kind) {
  if (kind === "arabic") return `${n}.`;
  if (kind === "hangul") return `${"가나다라마바사아자차"[n - 1]}.`;
  return `${["Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ"][n - 1]}.`;
}

/** 출처 한 개의 견본: ① 파일 · 위치(서식의 출처 표시에 따라) */
function srcSample(st, no, file, loc) {
  const mode = st.cite || "detail";
  return html`<span class="ds-no">${no}</span>${mode !== "end" ? ` ${file}` : ""}${mode === "detail" ? html`<span class="ds-loc"> · ${loc}</span>` : ""}`;
}

/** 종이 견본: 제목 · 요약 상자 · 장 제목 · □ 항목 · - 세부 · ※ 출처 · 표 */
function paper(st) {
  const r = st.roles;
  const mark = (role) => (r[role].mark ? `${" ".repeat(r[role].lead || 0)}${r[role].mark} ` : "");
  const item = st.labels ? "(업무명) 공무원 디지털 역량 교육 운영 — 상·하반기 2회" : "업무명: 공무원 디지털 역량 교육 운영 — 상·하반기 2회";
  const line = (role, text, extra = "") => html`<p class="ds-line" style="${fontCss(r[role], indentCss(r[role]) + extra)}">${mark(role)}${text}</p>`;
  const kind = st.chapter_style || (st.band ? "band" : "plain");
  const title = st.title_style || (st.title_fill ? "box" : "plain");
  const chapter = kind === "band"
    ? html`<div class="ds-band" style="${fontCss(r.chapter)}"><b>${chapterNo(1, "roman").replace(".", "")}</b><span>담당 사무</span></div>`
    : kind === "box"
      ? html`<div class="ds-chbox ${st.chapter_line ? "" : "noline"}" style="${fontCss(r.chapter)}"><b>${chapterNo(1, st.chapter_num).replace(".", "")}</b><span>담당 사무</span></div>`
      : html`<p class="ds-line ds-ch" style="${fontCss(r.chapter)}">${chapterNo(1, st.chapter_num)} 담당 사무</p>`;
  return html`<div class="ds-paper" aria-label="서식 견본">
    <div class="ds-title ${title === "box" ? "fill" : title}" style="${fontCss(r.title)}">사무 인계·인수서</div>
    <div class="ds-sum ${String(st.summary_line || "DASH").toLowerCase()}" style="${fontCss(r.table)}">이 인수인계서는 전임자 업무 자료 12건에서 만든 초안을 전임자가 검토·수정한 것입니다.</div>
    ${chapter}
    ${line("item", item)}
    ${line("sub", "위탁운영사와 함께 운영하고, 결과 보고는 과정이 끝난 뒤 2주 안에 합니다")}
    <p class="ds-line" style="${fontCss(r.note, indentCss(r.note))}">${mark("note")}${srcSample(st, "①", "교육_추진계획.hwpx", "2쪽")}
      <span class="ds-src2">${srcSample(st, "②", "운영위원회_회의록.pdf", "문단 4~6")}</span></p>
    ${line("item", st.labels ? "(현재 상태) 계정 연동 오류 — 정보통신과 회신 대기" : "현재 상태: 계정 연동 오류 — 정보통신과 회신 대기")}
    <table class="ds-table ${st.table_open ? "open" : ""}"><thead><tr>${["시기", "할 일", "출처"].map((t) => html`<th class="${r.table_head.fill ? "fill" : ""}" style="${fontCss(r.table_head)}">${t}</th>`)}</tr></thead>
      <tbody><tr><td style="${fontCss(r.table)}">1월 31일까지</td><td style="${fontCss(r.table)}">연간 교육 추진계획 수립·결재</td>
        <td style="${fontCss(r.table)}"><span class="ds-no">①</span>${st.cite === "detail" || !st.cite ? html`<span class="ds-loc"> 2쪽</span>` : ""}</td></tr></tbody></table>
  </div>`;
}

/** 견본 종이에 서식의 색을 넣는다(문서의 색이라 테마 토큰이 아니라 서식 값) */
function paperColors(el, st) {
  if (!el) return;
  const set = (k, v) => (v ? el.style.setProperty(k, v) : el.style.removeProperty(k));
  set("--ds-accent", st.accent);
  set("--ds-chfill", st.chapter_fill);
  set("--ds-chline", st.chapter_line);
  set("--ds-sum", st.summary_fill);
  set("--ds-head", st.roles?.table_head?.fill);
}

/** 세부 조정 표: 역할마다 글꼴 · 크기 · 굵게 · 기호 */
function tuneTable(st, labels, fonts) {
  return html`<datalist id="ds-fonts">${fonts.map((f) => html`<option value="${f}"></option>`)}</datalist>
    <div class="table-wrap"><table class="tbl ds-tune"><thead><tr><th>부분</th><th>글꼴</th><th>크기(pt)</th><th>굵게</th><th>기호</th></tr></thead><tbody>
    ${ROLE_ORDER.map((k) => {
      const r = st.roles[k];
      const markable = ["item", "sub", "note"].includes(k);
      return html`<tr data-role="${k}">
        <td class="small nowrap">${labels[k]}${st.found?.includes(k) ? html` <span class="flag ok" title="올린 양식에서 읽음">양식</span>` : ""}</td>
        <td><input class="input sm" data-f="font" list="ds-fonts" value="${r.font}" aria-label="${labels[k]} 글꼴"></td>
        <td><input class="input sm num" data-f="size" type="number" min="6" max="40" step="0.5" value="${r.size}" aria-label="${labels[k]} 크기"></td>
        <td><input type="checkbox" data-f="bold" ${r.bold ? "checked" : ""} aria-label="${labels[k]} 굵게"></td>
        <td>${markable ? html`<input class="input sm mark" data-f="mark" maxlength="3" value="${r.mark}" aria-label="${labels[k]} 앞 기호">` : html`<span class="tiny muted">-</span>`}</td>
      </tr>`;
    })}</tbody></table></div>`;
}

/** 서식 고르기 창. doc: 견본으로 받을 문서(handover | manual). onSaved(서식) — 저장한 뒤 */
export async function docStyleDialog(pid, { doc = "handover", onSaved } = {}) {
  let data;
  try { data = await api.get(`/projects/${pid}/doc-style`); } catch (err) { return toast(err.message, true); }
  let uploaded = null;
  let pick = structuredClone(data.current);
  let tuned = false;

  const choices = () => {
    const list = [...data.presets.map((p) => ({ st: p, tag: "" }))];
    if (!data.presets.some((p) => p.key === data.current.key)) list.push({ st: data.current, tag: "지금 쓰는 서식" });
    if (uploaded) list.push({ st: uploaded, tag: "방금 올린 양식" });
    for (const o of data.others) if (!list.some((c) => sig(c.st) === sig(o))) list.push({ st: o, tag: `'${o.project}' 프로젝트` });
    return list;
  };

  modal("한글 서식", (body, close) => {
    const draw = () => {
      const list = choices();
      const on = list.findIndex((c) => sig(c.st) === sig(pick));
      mount(body, html`<div class="ds-wrap">
        <div class="ds-side">
          <p class="small muted">인수인계서와 업무매뉴얼을 <b>한글 파일로 받을 때</b> 쓰는 글꼴·크기·앞 기호(□ - *)입니다. 내용은 바뀌지 않습니다.</p>
          <div class="ds-list" role="radiogroup" aria-label="서식">
            ${list.map((c, i) => html`<label class="ds-pick ${i === on && !tuned ? "on" : ""}">
              <input type="radio" name="ds-pick" value="${i}" ${i === on && !tuned ? "checked" : ""}>
              <span><b>${c.st.name}</b>${c.tag ? html` <span class="badge muted">${c.tag}</span>` : ""}
                <span class="tiny muted ds-desc">${c.st.desc}</span></span></label>`)}
            ${tuned ? html`<div class="ds-pick on"><span></span><span><b>${pick.name}</b> <span class="badge info">직접 고침</span>
              <span class="tiny muted ds-desc">아래 [세부 조정]에서 바꾼 서식</span></span></div>` : ""}
          </div>
          <label class="btn ds-upload">${icon("doc")}기관 양식 올리기<input type="file" id="ds-file" accept=".hwpx,.hwp" hidden></label>
          <p class="tiny muted">쓰고 있는 인수인계서·보고서 한글 파일을 올리면 □ · ○ · - · * 문단과 표의 글꼴·크기·들여쓰기를 읽어 그대로 씁니다.
            글은 저장하지 않고 서식만 남깁니다. ${data.hwp_ok ? "HWP 도 됩니다." : "HWP 는 한글에서 [다른 이름으로 저장 → HWPX]로 바꿔 올려 주세요."}</p>
          <div id="ds-busy"></div>
        </div>
        <div class="ds-main">
          <div class="ds-head"><b class="small">견본</b><span class="tiny muted">${pick.name}${pick.source ? ` · ${pick.source}` : ""}</span></div>
          ${paper(pick)}
          <div class="ds-cite" role="radiogroup" aria-label="출처 표시"><span class="small"><b>출처 표시</b></span>
            ${Object.entries(data.cite_modes || {}).map(([k, label]) => html`<label class="check small"><input type="radio" name="ds-cite" value="${k}" ${(pick.cite || "detail") === k ? "checked" : ""}>${label}</label>`)}</div>
          <p class="tiny muted">출처 파일마다 번호(① ②)를 붙이고, 끝의 [출처 자료] 목록에 파일·폴더를 한 번씩 적습니다. 여러 출처는 한 줄에 다 안 들어가면 파일마다 한 줄씩 나눕니다.</p>
          ${pick.notes?.length ? html`<ul class="ds-notes tiny muted">${pick.notes.map((n) => html`<li>${n}</li>`)}</ul>` : ""}
          <details class="ds-more" ${tuned ? "open" : ""}><summary class="small">세부 조정 — 글꼴·크기·기호</summary>
            ${tuneTable(pick, data.roles, data.fonts)}
            <label class="check tiny"><input type="checkbox" id="ds-labels" ${pick.labels ? "checked" : ""}>'현재 상태: …' 같은 머리말을 '(현재 상태) …' 말머리로</label>
          </details>
        </div>
        <div class="foot ds-foot">
          <button class="btn ghost" id="ds-sample" title="이 서식으로 만든 한글 파일을 받아 한글에서 열어 봅니다">${icon("doc")}견본 한글 파일 받기</button>
          <span class="spacer"></span>
          <button class="btn" id="ds-cancel">닫기</button>
          <button class="btn primary" id="ds-save">이 서식으로 정하기</button>
        </div></div>`);
      paperColors($(".ds-paper", body), pick);
      bind(list);
    };

    const bind = (list) => {
      $$('input[name="ds-pick"]', body).forEach((r) => (r.onchange = () => { pick = { ...structuredClone(list[Number(r.value)].st), cite: pick.cite || "detail" }; tuned = false; draw(); }));
      $$('input[name="ds-cite"]', body).forEach((r) => (r.onchange = () => { pick.cite = r.value; draw(); }));
      $("#ds-file", body).onchange = async (e) => {
        const file = e.target.files[0];
        if (!file) return;
        const form = new FormData();
        form.append("file", file);
        mount($("#ds-busy", body), html`<p class="tiny muted">양식을 읽는 중…${file.name.toLowerCase().endsWith(".hwp") ? " (HWP 는 한글로 바꾸느라 몇 초 걸립니다)" : ""}</p>`);
        try {
          uploaded = await api.upload(`/projects/${pid}/doc-style/learn`, form);
          pick = structuredClone(uploaded);
          tuned = false;
          draw();
          toast(`양식에서 서식을 읽었습니다: ${uploaded.desc}`);
        } catch (err) {
          mount($("#ds-busy", body), html`<p class="tiny flag fail">${err.message}</p>`);
        }
      };
      $$(".ds-tune [data-f]", body).forEach((el) => (el.onchange = () => {
        const role = el.closest("[data-role]").dataset.role;
        const f = el.dataset.f;
        pick.roles[role][f] = f === "bold" ? el.checked : f === "size" ? Number(el.value) : el.value;
        if (!tuned) { pick = { ...pick, name: `${pick.name} (고침)`, key: data.presets.some((p) => p.key === pick.key) ? "custom" : pick.key }; tuned = true; }
        draw();
        $(`[data-role="${role}"] [data-f="${f}"]`, body)?.focus();
      }));
      $("#ds-labels", body).onchange = (e) => { pick.labels = e.target.checked; if (!tuned) { pick.name = `${pick.name} (고침)`; tuned = true; } draw(); };
      $("#ds-cancel", body).onclick = close;
      $("#ds-sample", body).onclick = () => sampleFile(pid, pick, doc);
      $("#ds-save", body).onclick = async () => {
        try {
          const isDefault = pick.key === "default" && !tuned && (pick.cite || "detail") === "detail";
          const saved = await api.put(`/projects/${pid}/doc-style`, { style: isDefault ? {} : pick });
          close();
          toast(`한글 서식을 '${saved.current.name}'(으)로 정했습니다. 다음에 받는 한글 파일부터 적용됩니다.`);
          onSaved?.(saved.current);
        } catch (err) { toast(err.message, true); }
      };
    };
    draw();
  }, { wide: true });
}

/** 견본 한글 파일: 이 프로젝트 내용(없으면 모의 내용)을 고른 서식으로 받아 저장 창을 띄운다 */
async function sampleFile(pid, style, doc) {
  try {
    const res = await fetch(`/api/projects/${pid}/doc-style/sample`, {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ style, doc }),
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `견본을 만들지 못했습니다(${res.status})`);
    const cd = res.headers.get("content-disposition") || "";
    const name = decodeURIComponent((/filename\*=UTF-8''([^;]+)/i.exec(cd) || [])[1] || "서식_견본.hwpx");
    const url = URL.createObjectURL(await res.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  } catch (err) { toast(err.message, true); }
}

/** 지금 서식 한 줄(내려받기 창 등): '한글 서식: 개조식 보고서 · 휴먼명조 15pt …' + [바꾸기] */
export async function docStyleLine(el, pid, opts = {}) {
  try {
    const d = await api.get(`/projects/${pid}/doc-style`);
    mount(el, html`<div class="ds-now"><span class="small">한글 서식 <b>${d.current.name}</b></span><span class="tiny muted">${d.current.desc}</span>
      <button type="button" class="btn ghost sm" id="ds-change">바꾸기</button></div>`);
    $("#ds-change", el).onclick = () => docStyleDialog(pid, { ...opts, onSaved: (st) => { docStyleLine(el, pid, opts); opts.onSaved?.(st); } });
  } catch { mount(el, ""); }
}
