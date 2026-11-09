// AI 고르기(화면마다 따로 고를 수 있게) · 검토자 이름 · 출처 보기 — 인수인계서·질의응답·업무매뉴얼 화면이 함께 쓴다
import { api } from "./api.js";
import { drawer, highlightTerms, html, icon, mount, raw, esc } from "./ui.js";

// 연결 방식은 둘: 외부 LLM API(Claude · ChatGPT · Gemini) · LLM 서버(이 PC 바로 실행 · 이 PC/다른 PC 에서 켠 서버)
export const KIND_LABEL = { api: "외부 LLM API", server: "LLM 서버", local: "LLM 서버", none: "AI 없이" };
const GROUPS = [["api", ["api"]], ["server", ["server", "local"]]];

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
export async function aiOptions(force = false) {
  if (!cache || force) cache = await api.get("/ai/options");
  return cache;
}

/** AI 고르기 상자. value: ""(지금 설정) | "none"(규칙) | 프로필 이름. task: 기능(draft·review·qa·manual) — 그 기능의 기본 모델을 보인다 */
export function aiSelect(id, opts, value = "", task = "") {
  const key = (task && opts.tasks?.[task]) || opts.active;
  const active = opts.options.find((o) => o.key === key && o.kind !== "none");
  const usable = (o) => o.available !== false && o.state !== "error";
  // 지금 설정한 AI 를 쓸 수 없으면 '지금 설정'을 막고 규칙(AI 없이)을 기본으로 고른다 — 조용히 대신 쓰지 않는다
  const current = active && usable(active);
  if (value === "" && !current) value = "none";
  const groups = GROUPS.map(([k, kinds]) => [k, opts.options.filter((o) => kinds.includes(o.kind))]).filter(([, l]) => l.length);
  const note = (o) => (!usable(o) ? " — 아직 쓸 수 없음(AI 설정에서 연결)" : o.state === "missing" ? " — 처음 쓸 때 내려받음" : "");
  // 같은 모델·같은 곳(예: LLM 서버와 Ollama 직접 연결이 같은 모델)이면 프로필 이름을 붙여 구분한다
  const named = (o) => (opts.options.filter((x) => aiName(x) === aiName(o)).length > 1 ? `${aiName(o)} (${o.label})` : aiName(o));
  return html`<select class="select input" id="${id}" aria-label="쓸 AI">
    <option value="" ${value === "" ? "selected" : ""} ${current ? "" : "disabled"}>${task && key !== opts.active ? "이 기능 설정" : "AI 설정 따름"}: ${active ? named(active) + (current ? "" : " (쓸 수 없음)") : "AI 없음"}</option>
    <option value="none" ${value === "none" ? "selected" : ""}>AI 없이(자료에서 자동 정리)</option>
    ${groups.map(([k, list]) => html`<optgroup label="${KIND_LABEL[k]}">${list.map((o) => html`
      <option value="${o.key}" ${value === o.key ? "selected" : ""} ${usable(o) ? "" : "disabled"}>${named(o)}${note(o)}</option>`)}</optgroup>`)}
  </select>`;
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

/** 질의응답의 답: 글 속 [E1] 을 근거 단추로 바꾼다(답에 없는 번호는 그대로 둔다). 질의응답 화면·도우미가 함께 쓴다 */
export function answerHtml(text, cites) {
  const ids = new Set((cites || []).map((c) => c.eid));
  return raw(esc(text).replace(/\[(E\d+)\]/g, (m, id) => ids.has(id) ? `<button type="button" class="eid" data-eid="${id}">${id}</button>` : m)
    .replace(/\n/g, "<br>"));
}

/** 출처 칩들 */
export function sourceChips(citations, max = 3) {
  if (!citations?.length) return "";
  const shown = citations.slice(0, max);
  return html`${shown.map((c, i) => html`<button type="button" class="src-chip ${c.stale ? "stale" : ""}" data-src="${i}" title="${c.stale ? "원문이 바뀜 — " : ""}${c.quote || ""}">
      <span class="src-kind k-${c.kind || "source"}"></span>${(c.rel_path || c.label || "").split("/").pop()}${c.label && c.rel_path ? html`<span class="faint"> · ${c.label}</span>` : ""}</button>`)}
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
