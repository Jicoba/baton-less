// 화면 공통 도우미: 안전한 HTML 템플릿, 형식 표시, 알림, 모달

/** html`...` 안의 값은 자동으로 이스케이프된다. 이미 만든 조각(html`` 결과)이나 raw()는 그대로 넣는다. */
export function html(strings, ...values) {
  let out = "";
  strings.forEach((s, i) => {
    out += s;
    if (i < values.length) out += render(values[i]);
  });
  return { __html: out };
}
export const raw = (s) => ({ __html: String(s) });

function render(v) {
  if (v === null || v === undefined || v === false) return "";
  if (Array.isArray(v)) return v.map(render).join("");
  if (typeof v === "object" && "__html" in v) return v.__html;
  return esc(v);
}

export function esc(v) {
  return String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function mount(el, tpl) {
  el.innerHTML = render(tpl);
  return el;
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function fmtBytes(n) {
  if (!n) return "0B";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n >= 10 || i === 0 ? Math.round(n) : n.toFixed(1)}${u[i]}`;
}

export function fmtDate(s) {
  if (!s) return "";
  const d = new Date(s);
  const p = (x) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 날짜 줄: 오늘 · 어제 · 11월 3일(월) · 해가 다르면 2025년 11월 3일(월) */
export function dayLabel(s, now = new Date()) {
  const d = new Date(s);
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 86400000);
  if (diff === 0) return "오늘";
  if (diff === 1) return "어제";
  const wd = "일월화수목금토"[d.getDay()];
  return `${d.getFullYear() === now.getFullYear() ? "" : `${d.getFullYear()}년 `}${d.getMonth() + 1}월 ${d.getDate()}일(${wd})`;
}

export const fmtNum = (n) => Number(n || 0).toLocaleString("ko-KR");

const STATUS = {
  done: ["ok", "완료"], failed: ["fail", "실패"], skipped: ["muted", "제외"], pending: ["info", "대기"],
  running: ["info", "진행 중"], queued: ["info", "대기"],
};
export function statusBadge(status) {
  const [cls, label] = STATUS[status] || ["muted", status];
  return html`<span class="badge ${cls}">${label}</span>`;
}

// 화면 머리의 유형 칩: 어느 묶음의 화면인지(제목 위)
const PAGE_TYPES = {
  documents: ["doc", "준비", 1], search: ["search", "준비", 1], pii: ["shield", "준비", 1], compare: ["doc", "준비 · 문서 비교", 1], viewer: ["doc", "문서", 1],
  handover: ["book", "전임자", 2], questions: ["inbox", "전임자", 2],
  home: ["home", "후임자", 3], calendar: ["calendar", "후임자", 3], qa: ["chat", "후임자", 3], manual: ["guide", "후임자", 3],
  lab: ["lab", "도구", 6], versions: ["versions", "도구", 6], skills: ["pen", "도구", 6], admin: ["cpu", "운영", 6],
  settings: ["gear", "설정", 6], guide: ["guide", "사용 안내", 5],
};
export function pageChip(key) {
  const [ic, label, tone] = PAGE_TYPES[key] || ["doc", "", 1];
  return html`<span class="type-chip tone-${tone}">${icon(ic)}${label}</span>`;
}

/** 폴더 색 번호(1~6): 같은 이름이면 언제나 같은 색 */
export function toneOf(text) {
  let h = 0;
  for (const ch of String(text)) h = (h * 31 + ch.codePointAt(0)) % 9973;
  return (h % 6) + 1;
}

const FORMAT_TAG = { hwp: "HWP", hwpx: "HWP", pdf: "PDF", xlsx: "XLS", xls: "XLS", csv: "CSV", docx: "DOC", doc: "DOC", odt: "ODT", pptx: "PPT", ppt: "PPT", eml: "EML", msg: "MSG",
  txt: "TXT", md: "MD", png: "IMG", jpg: "IMG", jpeg: "IMG", gif: "IMG", tif: "IMG", tiff: "IMG", bmp: "IMG" };
/** 문서 아이콘: 형식별 색 */
export function docIcon(ext) {
  const e = (ext || "").toLowerCase();
  return html`<span class="doc-ico fmt-${e}" aria-hidden="true">${FORMAT_TAG[e] || e.slice(0, 3).toUpperCase() || "?"}</span>`;
}

export function fmtBadge(ext) {
  return html`<span class="badge fmt fmt-${ext}">${ext || "?"}</span>`;
}

export function splitPath(relPath) {
  const i = relPath.lastIndexOf("/");
  return i < 0 ? ["", relPath] : [relPath.slice(0, i), relPath.slice(i + 1)];
}

let toastTimer;
/** 아래쪽 알림. action({ label, run })을 주면 단추 하나를 붙이고 조금 더 오래 보인다(예: 저장한 파일 → 폴더에서 보기). */
export function toast(msg, isError = false, action = null) {
  const el = $("#toast");
  const ico = document.createElement("span");
  ico.className = "toast-ico";
  ico.setAttribute("aria-hidden", "true");
  ico.innerHTML = isError ? "!" : icon("check").__html;
  const text = document.createElement("span");
  text.className = "toast-msg";
  text.textContent = msg;
  el.replaceChildren(ico, text);
  if (action) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "toast-act";
    b.textContent = action.label;
    b.onclick = () => { el.className = "toast"; action.run(); };
    el.append(b);
  }
  const ms = action ? 7000 : isError ? 5000 : 2600;
  el.style.setProperty("--toast-ms", `${ms}ms`);
  el.className = "toast";
  void el.offsetWidth;  // 잇달아 띄워도 나타나는 움직임·남은 시간 줄을 처음부터
  el.className = `toast show${isError ? " error" : ""}${action ? " act" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.className = "toast"), ms);
}

/** 숫자 올라가기: root 안의 숫자 칸(통계 값 등)을 0 에서 그 값까지 짧게 센다. 글은 끝나면 원래대로 */
const COUNTED = new WeakSet();
const COUNT_SEL = ".stat .value, .num-big, .project-card .facts b, .ho-metric b, .rail-bento b, .cal-tile .n, .su-tab b, [data-count]";
export function countUp(root) {
  if (!root?.querySelectorAll || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  const els = [...(root.matches?.(COUNT_SEL) ? [root] : []), ...root.querySelectorAll(COUNT_SEL)];
  for (const el of els) {
    if (COUNTED.has(el)) continue;
    COUNTED.add(el);
    const node = [...el.childNodes].find((n) => n.nodeType === 3 && /\d/.test(n.nodeValue));
    const m = node?.nodeValue.match(/^(\s*)(\d{1,3}(?:,\d{3})+|\d+)(\s*)$/);
    if (!m) continue;
    const target = Number(m[2].replace(/,/g, ""));
    if (target < 2 || target > 1e9) continue;
    const comma = m[2].includes(",") || target >= 1000;
    const fmt = (v) => `${m[1]}${comma ? v.toLocaleString("ko-KR") : v}${m[3]}`;
    const t0 = performance.now();
    const dur = Math.min(900, 420 + Math.log10(target) * 160);
    const step = (now) => {
      if (!node.isConnected) return;
      const p = Math.min(1, (now - t0) / dur);
      node.nodeValue = fmt(Math.round(target * (1 - (1 - p) ** 3)));
      if (p < 1) requestAnimationFrame(step);
    };
    node.nodeValue = fmt(0);
    requestAnimationFrame(step);
  }
}

/** 모달을 띄운다. build(body, close) 안에서 내용을 채운다. */
export function modal(title, build, { wide = false } = {}) {
  const back = document.createElement("div");
  back.className = "modal-back";
  back.innerHTML = `<div class="modal${wide ? " wide" : ""}" role="dialog" aria-modal="true"><h2></h2><div class="body"></div></div>`;
  back.querySelector("h2").textContent = title;
  const close = () => { back.remove(); document.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  back.addEventListener("click", (e) => { if (e.target === back) close(); });
  document.addEventListener("keydown", onKey);
  document.body.appendChild(back);
  build(back.querySelector(".body"), close);
  return close;
}

/** 오른쪽 패널(출처·항목 상세). 본문을 가리거나 막지 않아 연 채로 다른 출처를 눌러 이어 볼 수 있다. build(body, close) 안에서 내용을 채운다.
 *  다시 부르면 내용만 바뀐다. 빈 곳을 누르거나 Esc·✕ 로 닫고, 화면을 옮기면 닫힌다(closeDrawer). */
let drawerClose = null;
export function closeDrawer() {
  if (drawerClose) drawerClose();
}
export function drawer(title, build) {
  if (drawerClose) drawerClose();
  const panel = document.createElement("aside");
  panel.className = "drawer";
  panel.setAttribute("role", "complementary");
  panel.setAttribute("aria-label", title);
  panel.innerHTML = `<div class="drawer-head"><h2></h2><button class="close-btn" aria-label="닫기">✕</button></div><div class="drawer-body"></div>`;
  panel.querySelector("h2").textContent = title;
  const onKey = (e) => { if (e.key === "Escape") close(); };
  const onOutside = (e) => {
    if (panel.contains(e.target) || !e.target.isConnected) return;
    if (e.target.closest("button, a, input, select, textarea, label, summary, .modal-back")) return; // 다른 출처·입력을 누른 것
    close();
  };
  let closed = false;
  const anchor = document.activeElement; // 누른 출처 칩(본문이 비켜나도 그 자리를 놓치지 않게)
  const close = () => {
    closed = true;
    panel.remove();
    document.body.classList.remove("has-drawer");
    document.removeEventListener("keydown", onKey);
    document.removeEventListener("click", onOutside);
    drawerClose = null;
  };
  panel.querySelector(".close-btn").onclick = close;
  document.addEventListener("keydown", onKey);
  setTimeout(() => { if (!closed) document.addEventListener("click", onOutside); }, 0); // 지금 누른 클릭으로 바로 닫히지 않게
  document.body.append(panel);
  document.body.classList.add("has-drawer");
  if (anchor && anchor !== document.body) anchor.scrollIntoView({ block: "nearest" });
  drawerClose = close;
  build(panel.querySelector(".drawer-body"), close);
  panel.querySelector(".close-btn").focus({ preventScroll: true });
  return close;
}

/** 작은 선 아이콘(외부 글꼴·이미지 없이). name: doc·search·shield·book·inbox·home·calendar·chat·guide·lab·cpu·cloud·server·off·lock·upload·spark·check */
const ICONS = {
  pen: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13 7 4 4"/><path d="M14 20h6"/>',
  doc: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 12h6M9 16h6"/>',
  search: '<circle cx="11" cy="11" r="6"/><path d="m20 20-4.2-4.2"/>',
  shield: '<path d="M12 3 5 6v6c0 4 3 7 7 9 4-2 7-5 7-9V6z"/>',
  book: '<path d="M5 4h10a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z"/><path d="M5 17a3 3 0 0 1 3-3h10"/>',
  inbox: '<path d="M4 13 6.5 5h11L20 13v6H4z"/><path d="M4 13h5l1 2h4l1-2h5"/>',
  home: '<path d="m4 11 8-7 8 7"/><path d="M6 9.5V20h12V9.5"/>',
  calendar: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',
  chat: '<path d="M5 5h14v10H9l-4 4z"/>',
  guide: '<path d="M4 6h7v13H4zM13 6h7v13h-7z"/>',
  lab: '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3"/>',
  cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M10 10h4v4h-4zM9 3v3M15 3v3M9 18v3M15 18v3M3 9h3M3 15h3M18 9h3M18 15h3"/>',
  cloud: '<path d="M7 18a4 4 0 0 1-.5-8A6 6 0 0 1 18 9a4.5 4.5 0 0 1 0 9z"/>',
  server: '<rect x="4" y="4" width="16" height="7" rx="1.5"/><rect x="4" y="13" width="16" height="7" rx="1.5"/><path d="M8 7.5h.01M8 16.5h.01"/>',
  off: '<circle cx="12" cy="12" r="8"/><path d="m6.5 6.5 11 11"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  upload: '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M18 6l-2.5 2.5M8.5 15.5 6 18"/>',
  gear: '<circle cx="12" cy="12" r="2.6"/><path d="M10.6 3h2.8l.5 2.3 1.6.7 2-1.3 2 2-1.3 2 .7 1.6 2.3.5v2.8l-2.3.5-.7 1.6 1.3 2-2 2-2-1.3-1.6.7-.5 2.3h-2.8l-.5-2.3-1.6-.7-2 1.3-2-2 1.3-2-.7-1.6L3 13.4v-2.8l2.3-.5.7-1.6-1.3-2 2-2 2 1.3 1.6-.7z"/>',
  window: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  versions: '<rect x="3" y="5" width="8" height="14" rx="1.5"/><rect x="13" y="5" width="8" height="14" rx="1.5"/><path d="M6 9h2M6 13h2M16 9h2M16 13h2"/>',
  folder: '<path d="M4 6h6l2 2.5h8V19H4z"/>',
  graph: '<circle cx="12" cy="12" r="2.6"/><circle cx="5" cy="6" r="2"/><circle cx="19" cy="7" r="2"/><circle cx="7" cy="19" r="2"/><circle cx="18" cy="18" r="2"/><path d="m10 10.4-3.5-3M14.2 10.6l3.2-2.3M10.3 14l-2.2 3.3M14.1 13.9l2.5 2.6"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4"/>',
  moon: '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
  trash: '<path d="M4 7h16"/><path d="M9 7V4.5h6V7"/><path d="M6.5 7l1 13h9l1-13"/><path d="M10 11v5.5M14 11v5.5"/>',
};
export function icon(name, cls = "ico") {
  return raw(`<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`);
}

/** 진행 고리(SVG). pct: 0~1, label: 가운데 글자(없으면 비움) */
export function ring(pct, { size = 44, stroke = 5, label = "", ok = false } = {}) {
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(1, pct || 0));
  return raw(`<span class="ring${ok || v >= 1 ? " ok" : ""}" style="width:${size}px;height:${size}px"><svg width="${size}" height="${size}" aria-hidden="true">
    <circle class="track" cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke-width="${stroke}"/>
    <circle class="val" cx="${size / 2}" cy="${size / 2}" r="${r}" fill="none" stroke-width="${stroke}" stroke-linecap="round"
      stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${(c * (1 - v)).toFixed(1)}" style="--c:${c.toFixed(1)}"/></svg>${label ? `<span class="lbl">${esc(label)}</span>` : ""}</span>`);
}

/** 분포 막대: parts = [{label, value, cls}] → 막대 + 범례 */
export function stackBar(parts, { legend = true } = {}) {
  const total = parts.reduce((n, p) => n + (p.value || 0), 0) || 1;
  const shown = parts.filter((p) => p.value);
  return html`<div class="stackbar" role="img" aria-label="${shown.map((p) => `${p.label} ${p.value}`).join(", ")}">
      ${shown.map((p) => html`<span class="${p.cls}" style="width:${(100 * p.value) / total}%" title="${p.label} ${p.value}"></span>`)}</div>
    ${legend ? html`<div class="legend-row">${shown.map((p) => html`<span class="legend"><i class="${p.cls}"></i>${p.label} <b>${p.value}</b></span>`)}</div>` : ""}`;
}

/** 단계 표시: steps = [[키, 이름]], current: 지금 단계 키(없으면 -1) */
export function stepper(steps, current, { compact = false, complete = false, vertical = false } = {}) {
  const cur = complete ? steps.length : steps.findIndex(([k]) => k === current);
  return html`<ol class="stepper ${compact ? "compact" : ""} ${vertical ? "vert" : ""}">${steps.map(([, label], i) => html`
    <li class="${i < cur ? "done" : i === cur ? "now" : ""}"><span class="node">${i < cur ? "✓" : i + 1}</span><span class="cap">${label}</span></li>`)}</ol>`;
}

export function progressBar(p, ok = false) {
  const pct = Math.round((p || 0) * 100);
  return html`<div class="progress${ok ? " ok" : ""}" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><span style="width:${pct}%"></span></div>`;
}

/** 검색어 강조: 낱말(2글자 이상)을 찾아 <mark class="hit"> 로 감싼다. text 는 이스케이프된 문자열이어야 한다. */
export function highlightTerms(escapedText, query) {
  const terms = [...new Set((query || "").split(/\s+/).map((t) => t.replace(/[^\p{L}\p{N}]/gu, "")).filter((t) => t.length >= 2))];
  if (!terms.length) return escapedText;
  terms.sort((a, b) => b.length - a.length); // 긴 낱말부터 맞춘다
  return escapedText.split(/(<[^>]+>)/).map((part) => (part.startsWith("<") ? part : markTerms(part, terms))).join("");
}

// 정규식을 만들지 않고 앞에서부터 낱말을 찾아 감싼다(&amp; 같은 문자 참조 안은 건너뛴다).
function markTerms(text, terms) {
  let out = "";
  let i = 0;
  while (i < text.length) {
    if (text[i] === "&") {
      const end = text.indexOf(";", i);
      if (end > i && end - i <= 8) { out += text.slice(i, end + 1); i = end + 1; continue; }
    }
    const t = terms.find((x) => text.startsWith(x, i));
    if (t) { out += `<mark class="hit">${t}</mark>`; i += t.length; } else { out += text[i]; i += 1; }
  }
  return out;
}

export function debounce(fn, ms = 250) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}
