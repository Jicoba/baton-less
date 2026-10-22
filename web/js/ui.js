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

export const fmtNum = (n) => Number(n || 0).toLocaleString("ko-KR");

const STATUS = {
  done: ["ok", "완료"], failed: ["fail", "실패"], skipped: ["muted", "제외"], pending: ["info", "대기"],
  running: ["info", "진행 중"], queued: ["info", "대기"],
};
export function statusBadge(status) {
  const [cls, label] = STATUS[status] || ["muted", status];
  return html`<span class="badge ${cls}">${label}</span>`;
}

export function fmtBadge(ext) {
  return html`<span class="badge fmt fmt-${ext}">${ext || "?"}</span>`;
}

export function splitPath(relPath) {
  const i = relPath.lastIndexOf("/");
  return i < 0 ? ["", relPath] : [relPath.slice(0, i), relPath.slice(i + 1)];
}

let toastTimer;
export function toast(msg, isError = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.className = `toast show${isError ? " error" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.className = "toast"), isError ? 5000 : 2600);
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
