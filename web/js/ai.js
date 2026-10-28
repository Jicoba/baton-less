// AI 고르기(화면마다 따로 고를 수 있게) · 검토자 이름 · 출처 보기 — 인수인계서·질의응답·업무매뉴얼 화면이 함께 쓴다
import { api } from "./api.js";
import { html, modal, mount } from "./ui.js";

export const KIND_LABEL = { local: "이 PC 모델", server: "로컬 서버", api: "상용 API", none: "AI 없이" };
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
  const groups = ["api", "local", "server"].map((k) => [k, opts.options.filter((o) => o.kind === k)]).filter(([, l]) => l.length);
  const note = (o) => (o.state === "error" ? ` — ${o.message}` : o.state === "missing" ? " — 처음 쓸 때 내려받음" : "");
  return html`<select class="select input" id="${id}" aria-label="쓸 AI">
    <option value="" ${value === "" ? "selected" : ""}>${task && key !== opts.active ? "이 기능 설정" : "지금 설정"}: ${active ? active.label : "AI 없이(규칙 기반)"}</option>
    <option value="none" ${value === "none" ? "selected" : ""}>AI 없이(규칙 기반 — 모델·키 없이)</option>
    ${groups.map(([k, list]) => html`<optgroup label="${KIND_LABEL[k]}">${list.map((o) => html`
      <option value="${o.key}" ${value === o.key ? "selected" : ""} ${o.state === "error" ? "disabled" : ""}>${o.label}${note(o)}</option>`)}</optgroup>`)}
  </select>`;
}

const NAME_KEY = "baton.reviewer";
export function reviewer() {
  try { return localStorage.getItem(NAME_KEY) || ""; } catch { return ""; }
}
export function setReviewer(name) {
  try { localStorage.setItem(NAME_KEY, name || ""); } catch { /* 저장소를 못 쓰면 이번만 */ }
}

/** 출처 하나를 크게 보여 준다: 인용문 · 파일 · 위치 · 원문 열기 */
export function showSource(pid, c, statement = "") {
  modal("출처", (body, close) => {
    const name = (c.rel_path || "").split("/").pop();
    const pdfPage = /\.pdf$/i.test(name) && /^(\d+)쪽/.exec(c.label || "");
    const words = (statement || c.quote || "").split(/\s+/).filter((w) => w.length >= 2).slice(0, 6).join(" ");
    mount(body, html`
      <div class="stack" style="gap:12px">
        <div class="row small"><span class="badge info">${DOC_KIND[c.kind] || "원문"}</span><b style="word-break:break-all">${name || c.label}</b>
          <span class="muted">${c.label || ""}</span></div>
        ${c.rel_path ? html`<div class="tiny faint" style="word-break:break-all">${c.rel_path}</div>` : ""}
        ${c.heading ? html`<div class="tiny muted">제목: ${c.heading}</div>` : ""}
        ${c.stale ? html`<div class="notice warn small">${c.stale === "deleted" ? "이 출처를 붙인 뒤 원문 파일이 지워졌습니다."
          : "이 출처를 붙인 뒤 같은 경로에 내용이 다른 파일을 다시 올렸습니다. 위치가 달라졌을 수 있으니 원문에서 인용문을 확인하세요."}</div>` : ""}
        ${c.quote ? html`<blockquote class="quote">${c.quote}</blockquote>` : html`<div class="muted small">인용문이 없습니다.</div>`}
        ${statement ? html`<div class="small"><span class="muted">이 근거로 쓴 문장:</span> ${statement}</div>` : ""}
        <div class="foot" style="margin-top:4px">
          ${pdfPage && c.document_id ? html`<a class="btn" href="/api/documents/${c.document_id}/original?inline=true#page=${pdfPage[1]}" target="_blank" rel="noopener">원본 PDF ${pdfPage[1]}쪽 ↗</a>` : ""}
          ${c.document_id ? html`<a class="btn" data-src-go href="#/p/${pid}/doc/${c.document_id}?seg=${c.seg || 0}&view=preview">원본 모양으로 보기</a>
            <a class="btn primary" id="src-open" data-src-go href="#/p/${pid}/doc/${c.document_id}?seg=${c.seg || 0}&q=${encodeURIComponent(words)}">원문에서 보기 →</a>` : ""}
          <button class="btn" id="src-close">닫기</button>
        </div>
      </div>`);
    body.querySelector("#src-close").onclick = close;
    body.querySelectorAll("[data-src-go]").forEach((a) => a.addEventListener("click", () => close()));
  });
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
  return html`<div class="notice warn small" style="margin-bottom:12px">${h
    ? `아직 후임자에게 게시하지 않았습니다 — 전임자가 검토 중인 초안(v${h.version_no})으로 미리 보여 줍니다.`
    : "아직 인수인계서 초안이 없습니다."} <a href="#/p/${project.id}/handover">인수인계서로 →</a></div>`;
}
