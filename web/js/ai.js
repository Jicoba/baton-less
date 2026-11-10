// AI 고르기(화면마다 따로 고를 수 있게) · 검토자 이름 · 출처 보기 — 인수인계서·질의응답·업무매뉴얼 화면이 함께 쓴다
import { api } from "./api.js";
import { drawer, highlightTerms, html, icon, mount, raw, esc } from "./ui.js";

// 연결 방식은 둘: 외부 LLM API(Claude · ChatGPT · Gemini) · LLM 서버(이 PC 바로 실행 · 이 PC/다른 PC 에서 켠 서버)
export const KIND_LABEL = { api: "외부 LLM API", server: "LLM 서버", local: "LLM 서버", none: "AI 없이" };

// 고르는 목록은 모델이 도는 곳으로 묶는다 — 자료가 밖으로 나가는지 · 사용료가 드는지가 다르다
export const PLACES = {
  api: { tag: "외부 API", group: "외부 LLM API — 인터넷 · 사용료, 개인정보는 가명으로 바꿔 보냄" },
  pc: { tag: "이 PC", group: "이 PC 에서 도는 LLM — 자료가 밖으로 나가지 않음" },
  remote: { tag: "다른 PC", group: "다른 PC 의 LLM 서버 — 개인정보는 가명으로 바꿔 보냄" },
};
/** 모델이 도는 곳: api(외부 API) · pc(이 PC 바로 실행 · 이 PC LLM 서버) · remote(다른 PC LLM 서버) */
export function placeOf(o) {
  if (!o || o.kind === "none") return "";
  if (o.kind === "api") return "api";
  return o.kind === "local" || /이 PC/.test(o.place || "") ? "pc" : "remote";
}
/** 도는 곳 표시(색 · 글자) */
export const placeChip = (o) => (placeOf(o) ? html`<span class="ai-place ${placeOf(o)}">${PLACES[placeOf(o)].tag}</span>` : "");
/** 목록을 도는 곳 묶음으로: [[묶음 키, 항목들]] */
export const byPlace = (list) => Object.keys(PLACES).map((k) => [k, list.filter((o) => placeOf(o) === k)]).filter(([, l]) => l.length);

/** AI 한 줄 이름: '모델 · 도는 곳'(예: qwen3.5:9b · 이 PC LLM 서버) */
export const aiName = (o) => (o ? `${o.model} · ${o.place}` : "AI 없음");

// AI 기능별로 지금 쓸 수 있는지(/ai/capabilities) — 30초 동안 재사용
let capsCache = null;
let capsAt = 0;
export async function capabilities(force = false) {
  if (!capsCache || force || Date.now() - capsAt > 30000) {
    capsCache = await api.get("/ai/capabilities");
    capsAt = Date.now();
  }
  return capsCache;
}

// AI 설정을 바꾸면 이 이름의 알림이 간다 — 도우미 · 왼쪽 아래 상태 · 열린 화면이 저장해 둔 목록을 버리고 다시 읽는다
export const AI_CHANGED = "baton:ai";
export function aiChanged() {
  capsCache = null;
  cache = null;
  window.dispatchEvent(new CustomEvent(AI_CHANGED));
}

/** AI 기능을 쓸 수 없을 때 그 자리에 보이는 안내(이유 · 대신 쓸 수 있는 것 · AI 설정 바로가기). 쓸 수 있으면 빈 글 */
export function aiLock(caps, feature, { compact = false } = {}) {
  const f = caps?.features?.[feature];
  if (!f || f.available) return "";
  if (compact) return html`<span class="lock" title="${f.reason}">${icon("lock")}AI 연결 필요</span>`;
  return html`<div class="notice dark small" style="display:flex;gap:10px;align-items:flex-start">${icon("lock")}
    <div><b>${f.label} — AI 연결이 필요합니다.</b> <span style="opacity:.8">${f.reason}</span><br>${f.alternative}
      <a href="/settings">AI 설정 →</a></div></div>`;
}
const DOC_KIND = { official: "공식문서", memo: "개인메모", reference: "참고자료", email: "업무메일", external: "외부자료",
  unknown: "미분류", handover: "인수인계서", source: "원문", interview: "전임자 답변" };

let cache = null;
let cacheAt = 0;
export async function aiOptions(force = false) {
  if (!cache || force || Date.now() - cacheAt > 30000) {
    cache = await api.get("/ai/options");
    cacheAt = Date.now();
  }
  return cache;
}

/** 기능(task)이 지금 쓰는 AI 항목(없거나 AI 없이면 null) — 화면마다 '답: …' 을 같은 값으로 보인다 */
export function taskModel(opts, task = "") {
  const key = (task && opts?.tasks?.[task]) || opts?.active;
  return opts?.options?.find((o) => o.key === key && o.kind !== "none") || null;
}

/** AI 고르기 상자. value: ""(지금 설정) | "none"(규칙) | 프로필 이름. task: 기능(draft·review·qa·manual) — 그 기능의 기본 모델을 보인다 */
export function aiSelect(id, opts, value = "", task = "") {
  const key = (task && opts.tasks?.[task]) || opts.active;
  const active = taskModel(opts, task);
  const usable = (o) => o.available !== false && o.state !== "error";
  // 지금 설정한 AI 를 쓸 수 없으면 '지금 설정'을 막고 규칙(AI 없이)을 기본으로 고른다 — 조용히 대신 쓰지 않는다
  const current = active && usable(active);
  if (value === "" && !current) value = "none";
  const note = (o) => (!usable(o) ? " — 아직 쓸 수 없음(AI 설정에서 연결)" : o.state === "missing" ? " — 처음 쓸 때 내려받음" : "");
  // 같은 모델·같은 곳(예: LLM 서버와 Ollama 직접 연결이 같은 모델)이면 프로필 이름을 붙여 구분한다
  const named = (o) => (opts.options.filter((x) => aiName(x) === aiName(o)).length > 1 ? `${aiName(o)} (${o.label})` : aiName(o));
  const picked = value === "" ? active : opts.options.find((o) => o.key === value);
  return html`<select class="select input ai-select" id="${id}" aria-label="쓸 AI" data-place="${value === "none" ? "" : placeOf(picked)}">
    <option value="" ${value === "" ? "selected" : ""} ${current ? "" : "disabled"}>${task && key !== opts.active ? "이 기능 설정" : "AI 설정 따름"}: ${active ? named(active) + (current ? "" : " (쓸 수 없음)") : "AI 없음"}</option>
    <option value="none" ${value === "none" ? "selected" : ""}>AI 없이(자료에서 자동 정리)</option>
    ${byPlace(opts.options).map(([k, list]) => html`<optgroup label="${PLACES[k].group}">${list.map((o) => html`
      <option value="${o.key}" ${value === o.key ? "selected" : ""} ${usable(o) ? "" : "disabled"}>${named(o)}${note(o)}</option>`)}</optgroup>`)}
  </select>`;
}

/** aiSelect 로 고른 값이 바뀌면 상자의 도는 곳 표시(왼쪽 색 띠)도 바꾼다 */
export function bindAiSelect(sel, opts, task = "") {
  if (!sel) return;
  const sync = () => {
    const o = sel.value === "" ? taskModel(opts, task) : sel.value === "none" ? null : opts.options.find((x) => x.key === sel.value);
    sel.dataset.place = placeOf(o);
  };
  sel.addEventListener("change", sync);
  sync();
}

/** 고른 값이 AI 를 쓰는지(규칙만이 아닌지) */
export function picksAI(value, opts, task = "") {
  if (value === "none") return false;
  const key = value || (task && opts.tasks?.[task]) || opts.active;
  return key !== "none";
}

const NAME_KEY = "baton.reviewer";
export function reviewer() {
  try { return localStorage.getItem(NAME_KEY) || ""; } catch { return ""; }
}
export function setReviewer(name) {
  try { localStorage.setItem(NAME_KEY, name || ""); } catch { /* 저장소를 못 쓰면 이번만 */ }
}

/** 출처 하나를 오른쪽 서랍에 보여 준다: 인용문(쓴 문장과 겹치는 낱말 형광) · 파일 · 위치 · 원문 열기 */
export function showSource(pid, c, statement = "") {
  drawer("출처", (body, close) => {
    const name = (c.rel_path || "").split("/").pop();
    const pdfPage = /\.pdf$/i.test(name) && /^(\d+)쪽/.exec(c.label || "");
    const words = (statement || c.quote || "").split(/\s+/).filter((w) => w.length >= 2).slice(0, 6).join(" ");
    const quote = c.quote ? raw(highlightTerms(esc(c.quote), statement)) : "";
    mount(body, html`
      <div class="stack" style="gap:16px">
        <div><div class="row"><span class="badge dark">${DOC_KIND[c.kind] || "원문"}</span><span class="small muted">${c.label || ""}</span></div>
          <h3 style="margin-top:10px;word-break:break-all">${name || c.label}</h3>
          ${c.rel_path ? html`<div class="tiny faint" style="word-break:break-all;margin-top:4px">${c.rel_path}</div>` : ""}
          ${c.heading ? html`<div class="tiny muted" style="margin-top:4px">제목: ${c.heading}</div>` : ""}</div>
        ${c.stale ? html`<div class="notice warn small">${c.stale === "deleted" ? "이 출처를 붙인 뒤 원문 파일이 지워졌습니다."
          : "이 출처를 붙인 뒤 같은 경로에 내용이 다른 파일을 다시 올렸습니다. 위치가 달라졌을 수 있으니 원문에서 인용문을 확인하세요."}</div>` : ""}
        ${c.quote ? html`<blockquote class="quote">${quote}</blockquote>` : html`<div class="muted small">인용문이 없습니다.</div>`}
        ${statement ? html`<div><div class="tiny faint" style="margin-bottom:4px">이 근거로 쓴 문장</div><div class="small">${statement}</div></div>` : ""}
        <div class="stack" style="gap:8px">
          ${c.document_id ? html`<a class="btn primary" id="src-open" data-src-go href="/p/${pid}/doc/${c.document_id}?seg=${c.seg || 0}&q=${encodeURIComponent(words)}">원문에서 보기</a>
            <a class="btn" data-src-go href="/p/${pid}/doc/${c.document_id}?seg=${c.seg || 0}&view=preview">원본 모양으로 보기</a>
            <a class="btn" data-src-go href="/p/${pid}/brain?node=d%3A${c.document_id}">이 문서의 관계 보기</a>` : ""}
          ${pdfPage && c.document_id ? html`<a class="btn" href="/api/documents/${c.document_id}/original?inline=true#page=${pdfPage[1]}" target="_blank" rel="noopener">원본 PDF ${pdfPage[1]}쪽 열기 ↗</a>` : ""}
        </div>
      </div>`);
    body.querySelectorAll("[data-src-go]").forEach((a) => a.addEventListener("click", () => close()));
  });
}

// 예전 기록(trace 에 intent_label 이 없던 때)의 질문 유형 이름 — 지금은 서버가 업무 의미 사전의 이름을 함께 준다
const INTENT_LABEL = { future_tasks: "앞으로 할 일", progress: "진행 중·끝나지 않은 일", schedule: "일정·기한", person: "담당자·연락처", summary: "업무 요약" };

/** 답을 어떻게 만들었는지(질의응답 화면 · 도우미가 같은 말로): { tone, text, title } */
export function answerBy(a) {
  const t = a.trace || {};
  if (a.mode === "llm") {
    return a.found === false
      ? { tone: "warn", text: `AI 가 근거를 읽었지만 답을 찾지 못함 · ${a.model_label}`, title: "찾은 근거가 질문과 같은 뜻이 아니라고 판단했습니다" }
      : { tone: "info", text: `AI 답 · ${a.model_label}`, title: a.model };
  }
  if (a.mode === "skip") {
    return t.status === "NO_RESULTS"
      ? { tone: "muted", text: "검색 결과 없음 — AI 호출 안 함", title: "의미·키워드 검색과 인수인계서에서 근거를 하나도 찾지 못해 AI 에게 보내지 않았습니다" }
      : { tone: "muted", text: "AI 호출 안 함 — 질문 낱말이 자료에 없음", title: "예전 방식의 답입니다. 지금은 근거가 있으면 AI 가 뜻으로 판단합니다" };
  }
  if (a.mode === "fallback") return { tone: "warn", text: `AI 답 못 받음 → ${a.found === false ? "자료에서 못 찾음" : "근거 문장 발췌"} · ${a.model_label}`, title: a.model };
  return t.status === "LOW_RELEVANCE"
    ? { tone: "muted", text: "AI 없이 — 질문 낱말이 자료에 거의 없음", title: "AI 없이는 표현이 다른 자료의 뜻을 판단하지 않습니다. AI 를 연결하면 뜻으로 읽고 답합니다" }
    : { tone: "muted", text: "근거 문장 발췌(AI 없이)", title: "" };
}

/** 근거를 어떻게 찾았는지 한 줄: 질문 유형 · 검색어 수 · 인수인계서 항목 · 원문(의미 · 키워드 검색) */
export function searchSummary(t) {
  if (!t || !t.v) return "";
  const parts = [];
  const kind = t.intent && t.intent !== "general" ? t.intent_label || INTENT_LABEL[t.intent] : "";
  if (kind) parts.push(`질문 유형: ${kind}`);
  if (t.queries > 1) parts.push(`검색어 ${t.queries}개${t.retry ? "(비슷한 말로 다시 찾음)" : ""}`);
  parts.push(`인수인계서 항목 ${t.handover}`);
  if (t.interview) parts.push(`전임자 답변 ${t.interview}`);
  parts.push(`원문 ${t.sources}(의미 검색 ${t.vector} · 키워드 검색 ${t.keyword}${t.rerank ? " · 순위 다시 매김" : ""})`);
  if (t.llm && t.sent) parts.push(`AI 에게 근거 ${t.sent}개`);
  if (t.skills?.length) parts.push(`작성 규칙 ${t.skills.length}개`);
  return `근거 찾기 — ${parts.join(" · ")}${t.search_notice ? ` · ${t.search_notice}` : ""}`;
}

/** 질의응답의 답: 글 속 [E1] 을 근거 단추로 바꾼다(답에 없는 번호는 그대로 둔다). 질의응답 화면·도우미가 함께 쓴다 */
export function answerHtml(text, cites) {
  const ids = new Set((cites || []).map((c) => c.eid));
  return raw(esc(text).replace(/\[(E\d+)\]/g, (m, id) => ids.has(id) ? `<button type="button" class="eid" data-eid="${id}">${id}</button>` : m)
    .replace(/\n/g, "<br>"));
}

/** 출처 위치를 줄여 쓴다(같은 말을 되풀이하지 않을 뿐 위치는 그대로) — 한글 파일의 출처 표시(hwpx_doc.short_loc)와 같은 규칙.
 *  '문단 4 ~ 문단 6' → '문단 4~6' · '1행 ~ 9행' → '1~9행' · '표 1 2행 ~ 표 1 5행' → '표 1 2~5행' · '예산!A1 ~ 예산!A7:D7' → '예산!A1:D7' */
export function shortLoc(label) {
  const s = String(label || "").replace(/\s+/g, " ").trim();
  if (!s.includes(" ~ ")) return s;
  const [a, b] = [s.slice(0, s.indexOf(" ~ ")).trim(), s.slice(s.indexOf(" ~ ") + 3).trim()];
  const ma = /^(.+?)!([A-Z]{1,3}\d+)(?::[A-Z]{1,3}\d+)?$/.exec(a), mb = /^(.+?)!(?:[A-Z]{1,3}\d+:)?([A-Z]{1,3}\d+)$/.exec(b);
  if (ma && mb && ma[1] === mb[1]) return `${ma[1]}!${ma[2]}:${mb[2]}`;
  const pa = a.split(" "), pb = b.split(" ");
  let i = 0;
  while (i < Math.min(pa.length, pb.length) - 1 && pa[i] === pb[i]) i += 1;
  const head = pa.slice(0, i).join(" "), ra = pa.slice(i).join(" "), rb = pb.slice(i).join(" ");
  const na = /^(\d+)(\D*)$/.exec(ra), nb = /^(\d+)(\D*)$/.exec(rb);
  if (na && nb && na[2] === nb[2]) return `${head} ${na[1]}~${nb[1]}${na[2]}`.trim();
  return head ? `${head} ${ra}~${rb}` : `${a}~${b}`;
}

/** 출처 칩 하나의 글: 파일 이름 · 줄인 위치(전체 위치는 title 로) */
export function chipLabel(c) {
  const name = (c.rel_path || c.label || "").split("/").pop();
  return { name, loc: c.label && c.rel_path ? shortLoc(c.label) : "" };
}

/** 출처 칩들 */
export function sourceChips(citations, max = 3) {
  if (!citations?.length) return "";
  const shown = citations.slice(0, max);
  return html`${shown.map((c, i) => { const { name, loc } = chipLabel(c); return html`<button type="button" class="src-chip ${c.stale ? "stale" : ""}" data-src="${i}" title="${c.stale ? "원문이 바뀜 — " : ""}${c.label ? `${c.label} — ` : ""}${c.quote || ""}">
      <span class="src-kind k-${c.kind || "source"}"></span>${name}${loc ? html`<span class="faint"> · ${loc}</span>` : ""}</button>`; })}
    ${citations.length > max ? html`<button type="button" class="src-chip more" data-src-more="1">+${citations.length - max}</button>` : ""}`;
}

/** 후임자 화면 위 안내: 아직 게시하지 않았으면 검토 중인 초안을 미리 보여 준다는 띠(게시했으면 빈 글) */
export function previewNotice(project) {
  const h = project.handover;
  if (h?.published_version) return "";
  return html`<div class="notice warn small" style="margin-bottom:20px">${h
    ? `아직 후임자에게 게시하지 않았습니다 — 전임자가 검토 중인 초안(v${h.version_no})으로 미리 보여 줍니다.`
    : "아직 인수인계서 초안이 없습니다."} <a href="/p/${project.id}/handover">인수인계서로 →</a></div>`;
}
