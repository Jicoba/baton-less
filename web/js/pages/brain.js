// Brain(지식 그래프) 화면: 왼쪽 탐색·필터 · 가운데 그래프 · 오른쪽 상세. 기존 API 만 읽는다(저장하는 것은 브라우저의 노드 위치뿐).
// 주소: #/brain(전체 프로젝트) · #/p/{id}/brain(한 프로젝트) · ?node=d:3(고른 노드). 설계·매핑: docs/09_지식그래프_구현기록.md
import { api } from "../api.js";
import { $, debounce, fmtDate, fmtNum, html, icon, mount, toast } from "../ui.js";
import { createCanvas } from "./brain_canvas.js";
import { renderInspector } from "./brain_inspector.js";
import { layoutView } from "./brain_layout.js";
import { ancestorsOf, buildGraph, computeView, keywordList, NODE_TYPES, recentDocs, REL_TYPES, searchNodes, summarize } from "./brain_model.js";

const CACHE_MS = 20000;
const LOAD_AT_ONCE = 4;
const BODY_SEARCH_PROJECTS = 8;
const NARROW = "(max-width: 1068px)";
const TYPE_ORDER = ["document", "folder", "topic", "task", "person", "keyword"];

const defaults = () => ({
  scope: "core", hiddenTypes: new Set(["person", "keyword"]), hiddenRels: new Set(), hiddenExts: new Set(), hiddenKinds: new Set(),
  showSkipped: false, expanded: new Map(),
});
let prefs = defaults(); // 프로젝트를 오가도 필터는 유지한다
const closedSecs = new Set();

const dataCache = new Map();
const stampOf = (p) => `${p.stats.documents}:${p.stats.done}:${p.handover?.version_no ?? ""}:${p.handover?.status ?? ""}`;

async function loadProjectData(p) {
  const hit = dataCache.get(p.id);
  if (hit && hit.stamp === stampOf(p) && Date.now() - hit.at < CACHE_MS) return hit.value;
  let kindLabels = null;
  if (!p.job) { // 처리 중에는 성격 채우기를 건드리지 않는다
    kindLabels = await api.get(`/projects/${p.id}/kinds`).then((r) => r.labels).catch(() => null);
  }
  const [documents, handover] = await Promise.all([api.get(`/projects/${p.id}/documents`), api.get(`/projects/${p.id}/handover`)]);
  const value = { project: p, documents, handover, kindLabels };
  dataCache.set(p.id, { at: Date.now(), stamp: stampOf(p), value });
  return value;
}

async function loadAll(projects) {
  const out = [];
  const failed = [];
  for (let i = 0; i < projects.length; i += LOAD_AT_ONCE) {
    const batch = projects.slice(i, i + LOAD_AT_ONCE);
    const results = await Promise.allSettled(batch.map(loadProjectData));
    results.forEach((r, j) => {
      if (r.status === "fulfilled") out.push(r.value);
      else failed.push({ name: batch[j].name, message: r.reason?.message || "응답을 받지 못했습니다." });
    });
  }
  return { inputs: out, failed };
}

function readPins(key) {
  try { return JSON.parse(localStorage.getItem(key) || "{}") || {}; } catch { return {}; }
}
function writePins(key, pins) {
  try {
    if (Object.keys(pins).length) localStorage.setItem(key, JSON.stringify(pins));
    else localStorage.removeItem(key);
  } catch { /* 저장 못 해도 이번 화면에서는 그대로 쓴다 */ }
}

export function render(main, { params, query }) {
  const scopePid = params[0] ?? null;
  const path = scopePid === null ? "/brain" : `/p/${scopePid}/brain`;
  const pinKey = `baton.brain.pins.${scopePid ?? "all"}`;
  const S = { g: null, projects: [], failed: [], view: null, sel: null, focus: null, focusStack: [], keyword: null, pins: readPins(pinKey), focusPins: {}, summary: null, ready: false, busy: false };
  let alive = true;
  const ctrl = new AbortController();

  main.classList.add("main-brain");
  mount(main, html`<div class="bn" id="bn">
    <aside class="bn-left" id="bn-left" aria-label="탐색과 필터"></aside>
    <section class="bn-center" aria-label="지식 그래프">
      <div class="bn-canvas" id="bn-canvas"></div>
      <div class="bn-top" id="bn-top">
        <button class="bn-round" id="bn-toggle-left" aria-label="탐색·필터 열고 닫기" title="탐색·필터 열고 닫기"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M7 12h10M10 18h4"/></svg></button>
        <div class="bn-search" role="search">
          ${icon("search", "ico bn-search-ico")}
          <input id="bn-q" type="search" placeholder="프로젝트·문서·키워드 찾기" aria-label="프로젝트·문서·키워드 찾기" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="bn-results">
          <div class="bn-results hidden" id="bn-results" role="listbox" aria-label="찾은 결과"></div>
        </div>
        <span class="bn-stat" id="bn-stat"></span>
        <button class="bn-round" id="bn-toggle-right" aria-label="상세 패널 열고 닫기" title="상세 패널 열고 닫기"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="5" width="16" height="14" rx="2"/><path d="M15 5v14"/></svg></button>
      </div>
      <div class="bn-focusbar hidden" id="bn-focusbar"></div>
      <div class="bn-notes" id="bn-notes"></div>
      <div class="bn-empty hidden" id="bn-empty"></div>
      <details class="bn-legend" id="bn-legend"></details>
      <div class="bn-tools" role="toolbar" aria-label="그래프 도구">
        <button class="bn-tool" id="bn-focus-btn" title="고른 노드와 이어진 것만 봅니다">집중 보기</button>
        <span class="bn-tool-sep"></span>
        <button class="bn-tool ico-only" id="bn-zoom-out" aria-label="축소" title="축소">−</button>
        <span class="bn-zoom" id="bn-zoom" aria-live="off">100%</span>
        <button class="bn-tool ico-only" id="bn-zoom-in" aria-label="확대" title="확대">+</button>
        <button class="bn-tool" id="bn-fit" title="그래프 전체가 보이게 맞춥니다">화면 맞춤</button>
        <button class="bn-tool" id="bn-reset" title="필터·펼침·옮긴 자리를 처음 상태로 되돌립니다">처음으로</button>
      </div>
    </section>
    <aside class="bn-right" id="bn-right" aria-label="노드 상세"></aside>
  </div>`);

  const bn = $("#bn");
  const fitHeight = () => {
    const top = main.getBoundingClientRect().top + window.scrollY;
    bn.style.height = `${Math.max(420, window.innerHeight - top)}px`;
  };
  fitHeight();
  window.addEventListener("resize", fitHeight, { signal: ctrl.signal });
  const chrome = new ResizeObserver(fitHeight);
  ["#topbar", "#ai-strip", "#notice-banner"].forEach((sel) => { const el = $(sel); if (el) chrome.observe(el); });

  const canvas = createCanvas($("#bn-canvas"), {
    getNode: (id) => S.g?.nodes.get(id),
    onZoom: (k) => { const z = $("#bn-zoom"); if (z) z.textContent = `${Math.round(k * 100)}%`; },
    onSelect: (id) => select(id),
    onOpen: (id) => setFocus(id),
    onToggle: (id) => toggleNode(id),
    onPin: (id, dx, dy) => {
      const pins = S.focus ? S.focusPins : S.pins;
      const old = pins[id] || { dx: 0, dy: 0 };
      pins[id] = { dx: old.dx + dx, dy: old.dy + dy };
      if (!S.focus) writePins(pinKey, S.pins);
    },
  });

  // ───────── 보기 계산 ─────────
  function applyView({ fitView = false, animate = true } = {}) {
    if (!S.g) return;
    const opts = {
      pid: scopePid, scope: prefs.scope, hiddenTypes: prefs.hiddenTypes, hiddenRels: prefs.hiddenRels, hiddenExts: prefs.hiddenExts,
      hiddenKinds: prefs.hiddenKinds, showSkipped: prefs.showSkipped, expanded: prefs.expanded, keywordDocs: S.keyword?.docIds || null, focus: S.focus,
    };
    let view = computeView(S.g, opts);
    if (S.focus && !view.nodes.length) { // 필터로 집중 노드가 사라짐
      S.focus = null;
      S.focusStack = [];
      view = computeView(S.g, { ...opts, focus: null });
    }
    S.view = view;
    canvas.setView(view, layoutView(view, S.focus ? S.focusPins : S.pins), { animate, fitView });
    canvas.select(S.sel);
    renderChrome();
  }

  function renderChrome() {
    renderLeft();
    renderStat();
    renderFocusBar();
    renderNotes();
    renderLegend();
    renderEmpty();
    const btn = $("#bn-focus-btn");
    btn.disabled = !S.sel && !S.focus;
    btn.textContent = S.focus ? "집중 끄기" : "집중 보기";
    btn.classList.toggle("on", Boolean(S.focus));
    const active = prefs.hiddenExts.size + prefs.hiddenKinds.size + prefs.hiddenRels.size + (S.keyword ? 1 : 0)
      + [...prefs.hiddenTypes].filter((t) => t !== "person" && t !== "keyword").length;
    const toggle = $("#bn-toggle-left");
    toggle.dataset.count = active || "";
    toggle.classList.toggle("has-count", Boolean(active));
    toggle.title = active ? `탐색·필터 — 켠 필터 ${active}개` : "탐색·필터 열고 닫기";
  }

  function renderStat() {
    const lines = S.view ? S.view.edges.filter((e) => !e.hidden).length : 0;
    mount($("#bn-stat"), S.view ? html`노드 <b>${fmtNum(S.view.nodes.length)}</b> · 연결 <b>${fmtNum(lines)}</b>` : "");
  }

  function renderFocusBar() {
    const bar = $("#bn-focusbar");
    bar.classList.toggle("hidden", !S.focus);
    if (!S.focus) return mount(bar, "");
    const n = S.g.nodes.get(S.focus.id);
    mount(bar, html`<span class="muted">집중</span> <b title="${n.full}">${n.label}</b>
      <div class="tabs bn-depth" role="group" aria-label="이웃 범위">
        <button class="${S.focus.depth === 1 ? "on" : ""}" data-depth="1">1칸</button><button class="${S.focus.depth === 2 ? "on" : ""}" data-depth="2">2칸</button></div>
      ${S.focusStack.length ? html`<button class="btn ghost sm" id="bn-focus-back">이전</button>` : ""}
      <button class="btn ghost sm" id="bn-focus-off">전체로</button>`);
    bar.querySelectorAll("[data-depth]").forEach((b) => (b.onclick = () => {
      S.focus = { ...S.focus, depth: Number(b.dataset.depth) };
      S.focusPins = {};
      applyView({ fitView: true });
    }));
    const back = $("#bn-focus-back");
    if (back) back.onclick = () => {
      S.focus = S.focusStack.pop();
      S.focusPins = {};
      select(S.focus.id, { fromFocus: true });
      applyView({ fitView: true });
    };
    $("#bn-focus-off").onclick = () => clearFocus();
  }

  function renderNotes() {
    const notes = [];
    const scopeNodes = S.g ? [...S.g.nodes.values()].filter((n) => n.type === "project" && (scopePid === null || n.pid === scopePid)) : [];
    const noHandover = scopeNodes.filter((n) => !n.hasHandover);
    if (S.g && noHandover.length && scopeNodes.some((n) => n.project.stats.documents)) {
      if (scopePid !== null) {
        notes.push(html`<div class="bn-note">인수인계서 초안이 아직 없어 프로젝트·폴더·문서만 보입니다. 초안을 만들면 주제·업무·관계자 연결이 생깁니다. <a href="#/p/${scopePid}/handover">인수인계서로</a></div>`);
      } else if (noHandover.length === scopeNodes.length) {
        notes.push(html`<div class="bn-note">아직 인수인계서 초안이 없어 프로젝트·폴더·문서만 보입니다.</div>`);
      }
    }
    if (scopeNodes.some((n) => n.project.job)) notes.push(html`<div class="bn-note warn">자료 처리 중인 프로젝트가 있습니다. 끝나면 이 화면을 다시 열어 주세요.</div>`);
    if (S.failed.length) notes.push(html`<div class="bn-note fail">프로젝트 ${S.failed.length}개를 불러오지 못했습니다: ${S.failed.map((p) => p.name).join(", ").slice(0, 80)}</div>`);
    if (S.view?.autoCollapsed) notes.push(html`<div class="bn-note">자료가 많아 큰 폴더 ${fmtNum(S.view.autoCollapsed)}개를 접어 두었습니다. 폴더의 <b>+</b> 를 누르면 펼칩니다.</div>`);
    if (S.view?.capped) notes.push(html`<div class="bn-note">이웃이 많아 연결이 강한 쪽만 보입니다(${fmtNum(S.view.capped)}개 생략).</div>`);
    if (S.keyword) notes.push(html`<div class="bn-note">키워드 <b>${S.keyword.label}</b> — 문서 ${fmtNum(S.keyword.docIds.size)}개만 보는 중 <button class="btn ghost sm" data-note="kw-clear">풀기</button></div>`);
    const box = $("#bn-notes");
    mount(box, notes);
    box.querySelector("[data-note=kw-clear]")?.addEventListener("click", clearKeyword);
  }

  function renderLegend() {
    const box = $("#bn-legend");
    if (!S.view || !S.view.nodes.length) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");
    const open = box.open;
    const types = new Set(S.view.nodes.map((n) => n.type));
    const rels = new Set(S.view.edges.filter((e) => !e.hidden).map((e) => e.rel));
    mount(box, html`<summary>범례</summary>
      <div class="bn-legend-in">
        <div>${["project", "folder", "document", "topic", "task", "person", "keyword"].filter((t) => types.has(t)).map((t) => html`<span><i class="bn-dot t-${t}"></i>${NODE_TYPES[t]}</span>`)}</div>
        <div>${Object.keys(REL_TYPES).filter((r) => rels.has(r)).map((r) => html`<span title="${REL_TYPES[r][1]}"><i class="bn-line e-${r}"></i>${REL_TYPES[r][0]}</span>`)}</div>
        ${types.has("document") ? html`<div class="tiny faint">문서 테두리: <i class="bn-k k-official"></i>공식 <i class="bn-k k-memo"></i>메모 <i class="bn-k k-email"></i>메일 <i class="bn-k k-reference"></i>참고</div>` : ""}
      </div>`);
    box.open = open;
  }

  function showEmpty(content) {
    const box = $("#bn-empty");
    box.classList.toggle("hidden", !content);
    mount(box, content || "");
  }

  function renderEmpty() {
    if (!S.g) return;
    if (!S.projects.length) {
      return showEmpty(html`<div class="big">등록된 프로젝트가 없습니다</div><p>업무 폴더를 올리면 자료 사이의 관계가 여기에 그려집니다.</p><a class="btn primary" href="#/">프로젝트 만들기</a>`);
    }
    const total = (S.summary?.types.document || 0) + (S.summary?.skipped || 0);
    if (!total) {
      return showEmpty(html`<div class="big">문서가 없습니다</div><p>자료를 올리고 처리가 끝나면 폴더·문서가 그래프에 나타납니다.</p>
        ${scopePid !== null ? html`<a class="btn primary" href="#/p/${scopePid}">자료 올리러 가기</a>` : html`<a class="btn primary" href="#/">프로젝트 목록</a>`}`);
    }
    if (!S.view.nodes.length) {
      return showEmpty(html`<div class="big">조건에 맞는 노드가 없습니다</div><p>필터를 풀면 다시 보입니다.</p><button class="btn" id="bn-clear-filters">필터 풀기</button>`), $("#bn-clear-filters").addEventListener("click", resetFilters);
    }
    const visibleLinks = S.view.edges.some((e) => !e.hidden);
    if (!visibleLinks && S.view.nodes.length > 1 && prefs.hiddenRels.size) {
      return showEmpty(html`<p class="small">켜 둔 관계 유형에 해당하는 연결이 없습니다. 왼쪽 <b>관계 유형</b>을 켜 보세요.</p>`);
    }
    return showEmpty(null);
  }

  // ───────── 왼쪽 패널 ─────────
  function sec(key, title, body) {
    return html`<details class="bn-sec" data-sec="${key}" ${closedSecs.has(key) ? "" : "open"}><summary>${title}</summary><div class="bn-sec-in">${body}</div></details>`;
  }

  function renderLeft() {
    const left = $("#bn-left");
    const top = left.scrollTop;
    const s = S.summary;
    const kwNow = $("#bn-kw")?.value ?? S.keyword?.typed ?? ""; // 다시 그려도 입력하던 글자는 그대로 둔다
    const brand = html`<div class="bn-brand"><h2>Brain</h2><span>지식 그래프</span><button class="close-btn bn-close" data-left-close aria-label="탐색·필터 닫기">✕</button></div>`;
    const docTotal = S.projects.reduce((n, p) => n + (p.stats?.documents || 0), 0);
    const projectList = html`<div class="bn-projects">
      <a class="bn-project ${scopePid === null ? "on" : ""}" href="#/brain" aria-current="${scopePid === null ? "page" : null}"><span class="t">전체 프로젝트</span><span class="n">${fmtNum(docTotal)}</span></a>
      ${S.projects.map((p) => html`<a class="bn-project ${scopePid === p.id ? "on" : ""}" href="#/p/${p.id}/brain" aria-current="${scopePid === p.id ? "page" : null}" title="${p.name}">
        <span class="t">${p.name}</span><span class="n">${fmtNum(p.stats?.documents)}</span></a>`)}
    </div>`;
    if (!s) {
      mount(left, html`${brand}${sec("projects", "프로젝트", projectList)}`);
      return;
    }
    const typeRow = (t) => {
      const on = !prefs.hiddenTypes.has(t);
      return html`<label class="bn-check"><input type="checkbox" data-type="${t}" ${on ? "checked" : ""}><i class="bn-dot t-${t}"></i><span class="t">${NODE_TYPES[t]}</span><span class="n">${fmtNum(s.types[t])}</span></label>`;
    };
    const relRow = (r) => {
      const on = !prefs.hiddenRels.has(r);
      return html`<label class="bn-check" title="${REL_TYPES[r][1]}"><input type="checkbox" data-rel="${r}" ${on ? "checked" : ""}><i class="bn-line e-${r}"></i><span class="t">${REL_TYPES[r][0]}</span><span class="n">${fmtNum(s.rels[r])}</span></label>`;
    };
    const kinds = Object.entries(s.kinds).sort((a, b) => b[1].n - a[1].n);
    const exts = Object.entries(s.exts).sort((a, b) => b[1] - a[1]);
    const kws = keywordList(S.g, scopePid, 10);
    const recent = recentDocs(S.g, scopePid, 5);
    mount(left, html`${brand}
      ${sec("projects", "프로젝트", projectList)}
      ${sec("scope", "표시 범위", html`<div class="tabs bn-scope" role="group" aria-label="표시 범위">
          <button class="${prefs.scope === "core" ? "on" : ""}" data-scope="core" title="프로젝트·주제·폴더·문서만">핵심</button>
          <button class="${prefs.scope === "full" ? "on" : ""}" data-scope="full" title="업무·관계자·키워드까지">전체</button></div>
        ${s.skipped ? html`<label class="bn-check bn-skipped"><input type="checkbox" data-skipped ${prefs.showSkipped ? "checked" : ""}><span class="t">제외된 파일도 보기</span><span class="n">${fmtNum(s.skipped)}</span></label>` : ""}`)}
      ${sec("types", "노드 유형", html`${TYPE_ORDER.filter((t) => s.types[t]).map(typeRow)}`)}
      ${s.types.document ? sec("docs", "문서 유형", html`
        <div class="bn-chips">${kinds.map(([k, v]) => html`<button class="bn-chip ${prefs.hiddenKinds.has(k) ? "off" : ""}" data-kind="${k}" aria-pressed="${!prefs.hiddenKinds.has(k)}"><i class="bn-k k-${k}"></i>${v.label} <b>${fmtNum(v.n)}</b></button>`)}</div>
        <div class="bn-chips">${exts.map(([x, n]) => html`<button class="bn-chip mono ${prefs.hiddenExts.has(x) ? "off" : ""}" data-ext="${x}" aria-pressed="${!prefs.hiddenExts.has(x)}">${x.toUpperCase()} <b>${fmtNum(n)}</b></button>`)}</div>`) : ""}
      ${Object.keys(s.rels).length ? sec("rels", "관계 유형", html`${Object.keys(REL_TYPES).filter((r) => s.rels[r]).map(relRow)}`) : ""}
      ${sec("keyword", "키워드", html`<form id="bn-kw-form" class="bn-kw-form"><input class="input" id="bn-kw" placeholder="본문에 쓰인 낱말" value="${kwNow}" aria-label="본문 키워드"><button class="btn sm" ${S.busy ? "disabled" : ""}>적용</button></form>
        ${kws.length ? html`<div class="bn-chips">${kws.map((k) => html`<button class="bn-chip ${S.keyword?.nodeId === k.id ? "sel" : ""}" data-kw="${k.id}" title="${k.full} — 문서 ${k.docIds.length}개">${k.label.length > 16 ? `${k.label.slice(0, 15)}…` : k.label}</button>`)}</div>`
        : html`<p class="tiny faint">인수인계서 출처에 쓰인 제목이 생기면 여기에 나옵니다.</p>`}
        ${S.keyword ? html`<button class="btn ghost sm" data-kw-clear>키워드 풀기</button>` : ""}`)}
      ${recent.length ? sec("recent", "최근 수정 자료", html`<div class="bn-links">${recent.map((n) => html`<button class="bn-link" data-go="${n.id}" title="${n.path}"><i class="bn-dot t-document"></i><span class="t">${n.label}</span><span class="s">${fmtDate(n.date.at).slice(2, 10)}</span></button>`)}</div>`) : ""}
    `);
    left.scrollTop = top;
  }

  function bindLeft() {
    const left = $("#bn-left");
    left.addEventListener("toggle", (e) => {
      const key = e.target.dataset?.sec;
      if (!key) return;
      if (e.target.open) closedSecs.delete(key);
      else closedSecs.add(key);
    }, { capture: true, signal: ctrl.signal });
    left.addEventListener("change", (e) => {
      const t = e.target;
      if (t.dataset.type) {
        if (t.checked) prefs.hiddenTypes.delete(t.dataset.type);
        else prefs.hiddenTypes.add(t.dataset.type);
        applyView({ fitView: true });
      } else if (t.dataset.rel) {
        if (t.checked) prefs.hiddenRels.delete(t.dataset.rel);
        else prefs.hiddenRels.add(t.dataset.rel);
        applyView();
      } else if ("skipped" in t.dataset) {
        prefs.showSkipped = t.checked;
        applyView({ fitView: true });
      }
    }, { signal: ctrl.signal });
    left.addEventListener("click", (e) => {
      const b = e.target.closest("button, a");
      if (!b) return;
      if ("leftClose" in b.dataset) bn.classList.remove("left-open");
      else if (b.dataset.scope) setScope(b.dataset.scope);
      else if (b.dataset.kind) { flip(prefs.hiddenKinds, b.dataset.kind); applyView({ fitView: true }); }
      else if (b.dataset.ext) { flip(prefs.hiddenExts, b.dataset.ext); applyView({ fitView: true }); }
      else if (b.dataset.go) { closeLeftIfNarrow(); select(b.dataset.go, { reveal: true, center: true, pulse: true }); }
      else if (b.dataset.kw) keywordFilter(S.g.nodes.get(b.dataset.kw));
      else if ("kwClear" in b.dataset) clearKeyword();
    }, { signal: ctrl.signal });
    left.addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = $("#bn-kw").value.trim();
      if (!q) return clearKeyword();
      S.busy = true;
      renderLeft();
      try {
        const { hits, notices } = await searchBody(q, { mode: "keyword", limit: 100 });
        if (!alive) return;
        const ids = new Set(hits.map((h) => h.document_id));
        if (!ids.size) {
          toast(notices[0] || `'${q}' 가 쓰인 문서를 찾지 못했습니다.`, true);
        } else {
          S.keyword = { label: q, typed: q, docIds: ids };
          if (S.focus) { S.focus = null; S.focusStack = []; }
        }
      } catch (err) {
        toast(err.message, true);
      } finally {
        S.busy = false;
      }
      if (alive) applyView({ fitView: true });
    }, { signal: ctrl.signal });
  }

  const flip = (set, v) => { if (set.has(v)) set.delete(v); else set.add(v); };

  function closeLeftIfNarrow() {
    if (matchMedia(NARROW).matches) bn.classList.remove("left-open");
  }

  function setScope(scope) {
    prefs.scope = scope;
    if (scope === "full") {
      prefs.hiddenTypes.delete("person");
      prefs.hiddenTypes.delete("keyword");
    } else {
      prefs.hiddenTypes.add("person");
      prefs.hiddenTypes.add("keyword");
    }
    for (const id of [...prefs.expanded.keys()]) if (id.startsWith("t:")) prefs.expanded.delete(id);
    applyView({ fitView: true });
  }

  function keywordFilter(node) {
    if (S.keyword?.nodeId === node.id) return clearKeyword();
    const docs = node.docIds.map((id) => S.g.nodes.get(`d:${id}`)?.doc?.id).filter(Boolean);
    S.keyword = { label: node.label, nodeId: node.id, docIds: new Set(docs) };
    S.focus = null;
    S.focusStack = [];
    applyView({ fitView: true });
    closeLeftIfNarrow();
  }

  function clearKeyword() {
    S.keyword = null;
    applyView({ fitView: true });
  }

  function resetFilters() {
    prefs.hiddenExts.clear();
    prefs.hiddenKinds.clear();
    prefs.hiddenRels.clear();
    prefs.hiddenTypes.delete("document");
    prefs.hiddenTypes.delete("task");
    prefs.hiddenTypes.delete("topic");
    S.keyword = null;
    S.focus = null;
    applyView({ fitView: true });
  }

  // ───────── 고르기 · 집중 · 펼치기 ─────────
  function toggleNode(id) {
    const st = S.view?.state.get(id);
    if (!st?.canToggle) return;
    prefs.expanded.set(id, st.collapsed);
    applyView({ fitView: "auto" });
    if (S.sel === id) renderRight();
  }

  /** 가려진 노드를 보이게 한다(검색·링크로 왔을 때). 무엇이 바뀌면 true */
  function reveal(id) {
    const n = S.g.nodes.get(id);
    if (!n) return false;
    let changed = false;
    if (S.focus && !S.view?.hop.has(id)) { S.focus = null; S.focusStack = []; changed = true; }
    if (prefs.hiddenTypes.has(n.type)) { prefs.hiddenTypes.delete(n.type); changed = true; }
    if (n.type === "document") {
      if (n.status === "skipped" && !prefs.showSkipped) { prefs.showSkipped = true; changed = true; }
      if (prefs.hiddenExts.delete(n.ext)) changed = true;
      if (prefs.hiddenKinds.delete(n.kind)) changed = true;
      if (S.keyword && !S.keyword.docIds.has(n.doc.id)) { S.keyword = null; changed = true; }
    }
    const inView = S.view?.nodes.some((x) => x.id === id);
    if (!inView || changed) {
      for (const up of ancestorsOf(S.g, id)) {
        const st = S.view?.state.get(up);
        if ((up.startsWith("f:") || up.startsWith("t:")) && (!st || st.collapsed)) {
          prefs.expanded.set(up, true);
          changed = true;
        }
      }
    }
    return changed;
  }

  function select(id, { reveal: doReveal = false, center = false, pulse = false, fromFocus = false } = {}) {
    if (id && !S.g.nodes.has(id)) id = null;
    S.sel = id;
    if (id && doReveal && reveal(id)) applyView();
    canvas.select(id);
    history.replaceState(null, "", `#${path}${id ? `?node=${encodeURIComponent(id)}` : ""}`);
    renderRight();
    const narrow = matchMedia(NARROW).matches;
    if (id && narrow) bn.classList.add("right-open");
    if (!id) bn.classList.remove("right-open");
    // 좁은 화면: 상세 시트에 가려지지 않는 위쪽에 고른 노드를 놓는다
    canvas.setInsets({ b: id && narrow ? $("#bn-right").offsetHeight + 8 : 56 });
    if (id && (center || narrow)) canvas.centerOn(id);
    if (id && pulse) canvas.pulse(id);
    if (!fromFocus) {
      const btn = $("#bn-focus-btn");
      btn.disabled = !S.sel && !S.focus;
    }
  }

  function setFocus(id, depth) {
    if (!S.g.nodes.has(id)) return;
    if (S.focus && S.focus.id !== id) S.focusStack.push(S.focus);
    S.focus = { id, depth: depth || S.focus?.depth || 1 };
    S.focusPins = {};
    S.sel = id;
    applyView({ fitView: true });
    history.replaceState(null, "", `#${path}?node=${encodeURIComponent(id)}`);
    renderRight();
  }

  function clearFocus() {
    S.focus = null;
    S.focusStack = [];
    S.focusPins = {};
    applyView({ fitView: true });
    renderRight();
  }

  const detail = new Map();
  const cached = (key, make) => {
    if (detail.has(key)) return detail.get(key);
    const p = make().catch((e) => { detail.delete(key); throw e; });
    detail.set(key, p);
    if (detail.size > 40) detail.delete(detail.keys().next().value);
    return p;
  };

  function renderRight() {
    const box = $("#bn-right");
    if (!S.g) return;
    const n = S.sel ? S.g.nodes.get(S.sel) : null;
    if (!n) return renderOverview(box);
    renderInspector(box, n, {
      g: S.g, scopePid, focusId: S.focus?.id || null,
      stateOf: (id) => S.view?.state.get(id),
      go: (id) => select(id, { reveal: true, center: true, pulse: true }),
      close: () => select(null),
      toggleFocus: (id) => (S.focus?.id === id ? clearFocus() : setFocus(id)),
      toggle: toggleNode,
      keywordFilter: (node) => { keywordFilter(node); renderRight(); },
      cached,
      forget: (key) => detail.delete(key),
    });
  }

  function renderOverview(box) {
    box.onclick = null;
    const s = S.summary;
    const scoped = scopePid === null ? null : S.projects.find((p) => p.id === scopePid);
    const tiles = [["document", "문서"], ["topic", "주제"], ["task", "업무"], ["person", "관계자"]].filter(([t]) => s?.types[t]);
    const links = s ? Object.entries(s.rels).filter(([r]) => r !== "belongs_to" && r !== "contains").reduce((n, [, v]) => n + v, 0) : 0;
    mount(box, html`<div class="bn-inspect">
      <button class="close-btn bn-close" data-act="close-overview" aria-label="패널 닫기">✕</button>
      <header class="bn-head"><div class="row bn-type"><span>${scoped ? "프로젝트" : "전체 프로젝트"}</span></div><h2>${scoped ? scoped.name : `프로젝트 ${fmtNum(S.projects.length)}개`}</h2></header>
      ${tiles.length ? html`<div class="bn-bento">${tiles.map(([t, label]) => html`<div><b>${fmtNum(s.types[t])}</b><span>${label}</span></div>`)}${links ? html`<div><b>${fmtNum(links)}</b><span>의미 연결</span></div>` : ""}</div>` : ""}
      <section class="bn-block"><h3>이렇게 봅니다</h3>
        <ul class="bn-help">
          <li><b>누르기</b> 상세와 이어진 노드 강조</li>
          <li><b>두 번 누르기</b> 그 노드 중심으로 다시 배치</li>
          <li><b>끌기</b> 노드·폴더 옮기기, 빈 곳을 끌면 화면 이동</li>
          <li><b>휠</b> 확대·축소, <b>+</b> 표시는 펼치기</li>
        </ul></section>
      <section class="bn-block"><h3>선은 무엇인가요</h3>
        <p class="small muted">주제·업무에서 문서로 가는 선은 인수인계서 항목의 <b>실제 출처</b>입니다. 이름이 비슷하다는 이유만으로는 잇지 않습니다.</p></section>
    </div>`);
    box.onclick = (e) => {
      if (e.target.closest("[data-act=close-overview]")) bn.classList.remove("right-open");
    };
  }

  // ───────── 위쪽 찾기 ─────────
  async function searchBody(q, { mode = "", limit = 10 } = {}) {
    const pids = scopePid !== null ? [scopePid] : S.projects.slice(0, BODY_SEARCH_PROJECTS).map((p) => p.id);
    const qs = `q=${encodeURIComponent(q)}&limit=${limit}${mode ? `&mode=${mode}` : ""}`;
    const results = await Promise.all(pids.map((pid) => api.get(`/projects/${pid}/search?${qs}`)));
    return { hits: results.flatMap((r) => r.hits), notices: results.map((r) => r.notice).filter(Boolean) };
  }

  let activeIndex = -1;
  const input = $("#bn-q");
  const results = $("#bn-results");

  function closeResults() {
    results.classList.add("hidden");
    input.setAttribute("aria-expanded", "false");
    activeIndex = -1;
  }

  function renderResults(q) {
    const list = S.g ? searchNodes(S.g, q, scopePid, 12) : [];
    activeIndex = -1;
    results.classList.remove("hidden");
    input.setAttribute("aria-expanded", "true");
    mount(results, html`${list.length ? list.map((n) => html`<button class="bn-result" role="option" data-go="${n.id}" title="${n.full}">
        <i class="bn-dot t-${n.type}"></i><span class="t">${n.label}</span><span class="s">${NODE_TYPES[n.type]}${n.path && n.type === "document" ? ` · ${n.ext.toUpperCase()}` : ""}</span></button>`)
      : html`<div class="bn-result-empty">이름이 맞는 노드가 없습니다.</div>`}
      <button class="bn-result body" role="option" data-body="1">${icon("search")}<span class="t">본문에서 ‘${q}’ 찾기</span><span class="s">Enter</span></button>
      <div id="bn-body-results"></div>`);
  }

  async function runBodySearch(q) {
    const box = $("#bn-body-results");
    if (!box) return;
    mount(box, html`<div class="bn-result-empty">본문을 찾는 중…</div>`);
    try {
      const { hits, notices } = await searchBody(q);
      if (!alive || !$("#bn-body-results")) return;
      const seen = new Set();
      const uniqueHits = hits.filter((h) => !seen.has(h.document_id) && seen.add(h.document_id) && S.g.nodes.has(`d:${h.document_id}`));
      mount($("#bn-body-results"), html`
        ${notices[0] ? html`<div class="bn-result-empty">${notices[0]}</div>` : ""}
        ${uniqueHits.length ? uniqueHits.map((h) => {
          const n = S.g.nodes.get(`d:${h.document_id}`);
          return html`<button class="bn-result hit" role="option" data-go="${n.id}"><i class="bn-dot t-document"></i><span class="t">${n.label}</span><span class="s">${h.heading || h.label || ""}</span>
            <span class="snip">${(h.text || "").slice(0, 90)}</span></button>`;
        }) : html`<div class="bn-result-empty">본문에서도 찾지 못했습니다.</div>`}`);
    } catch (e) {
      const el = $("#bn-body-results");
      if (el) mount(el, html`<div class="bn-result-empty">찾지 못했습니다: ${e.message}</div>`);
    }
  }

  const onInput = debounce(() => {
    const q = input.value.trim();
    if (!q) return closeResults();
    renderResults(q);
  }, 110);
  input.addEventListener("input", onInput, { signal: ctrl.signal });
  input.addEventListener("focus", () => { if (input.value.trim()) renderResults(input.value.trim()); }, { signal: ctrl.signal });
  input.addEventListener("keydown", (e) => {
    const opts = [...results.querySelectorAll("[role=option]")];
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!opts.length) return;
      activeIndex = (activeIndex + (e.key === "ArrowDown" ? 1 : -1) + opts.length) % opts.length;
      opts.forEach((o, i) => o.classList.toggle("active", i === activeIndex));
      opts[activeIndex].scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (activeIndex >= 0) opts[activeIndex]?.click();
      else if (input.value.trim()) {
        renderResults(input.value.trim());
        runBodySearch(input.value.trim());
      }
    } else if (e.key === "Escape") {
      closeResults();
      input.blur();
    }
  }, { signal: ctrl.signal });
  results.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.body) return void runBodySearch(input.value.trim());
    if (b.dataset.go) {
      closeResults();
      select(b.dataset.go, { reveal: true, center: true, pulse: true });
    }
  }, { signal: ctrl.signal });
  document.addEventListener("pointerdown", (e) => {
    if (!e.target.closest?.(".bn-search")) closeResults();
  }, { signal: ctrl.signal });

  // ───────── 도구 ─────────
  $("#bn-fit").onclick = () => canvas.fit();
  $("#bn-zoom-in").onclick = () => canvas.zoomBy(1.25);
  $("#bn-zoom-out").onclick = () => canvas.zoomBy(0.8);
  $("#bn-focus-btn").onclick = () => {
    if (S.focus) clearFocus();
    else if (S.sel) setFocus(S.sel);
  };
  $("#bn-reset").onclick = () => {
    prefs = defaults();
    S.keyword = null;
    S.focus = null;
    S.focusStack = [];
    S.focusPins = {};
    S.pins = {};
    writePins(pinKey, S.pins);
    input.value = "";
    closeResults();
    select(null);
    applyView({ fitView: true });
  };
  $("#bn-canvas").addEventListener("pointerdown", () => bn.classList.remove("left-open"), { signal: ctrl.signal }); // 좁은 화면: 캔버스를 누르면 왼쪽 패널을 닫는다
  $("#bn-toggle-left").onclick = () => {
    if (matchMedia(NARROW).matches) {
      bn.classList.toggle("left-open");
      bn.classList.remove("right-open");
    } else bn.classList.toggle("no-left");
  };
  $("#bn-toggle-right").onclick = () => {
    if (matchMedia(NARROW).matches) {
      bn.classList.toggle("right-open");
      bn.classList.remove("left-open");
    } else bn.classList.toggle("no-right");
  };
  bindLeft();

  // ───────── 불러오기 ─────────
  async function load() {
    showEmpty(html`<div class="bn-loading">그래프를 불러오는 중…</div>`);
    renderLeft();
    try {
      const all = await api.get("/projects");
      if (!alive) return;
      S.projects = all;
      renderLeft();
      const targets = scopePid === null ? all : all.filter((p) => p.id === scopePid);
      const { inputs, failed } = await loadAll(targets);
      if (!alive) return;
      if (targets.length && !inputs.length) throw new Error(failed[0]?.message || "자료를 받지 못했습니다.");
      S.failed = failed;
      S.g = buildGraph(inputs);
      S.summary = summarize(S.g, scopePid);
      S.ready = true;
      const wanted = query?.get("node");
      if (wanted && S.g.nodes.has(wanted)) {
        S.sel = wanted;
        S.view = computeView(S.g, {
          pid: scopePid, scope: prefs.scope, hiddenTypes: prefs.hiddenTypes, hiddenRels: prefs.hiddenRels, hiddenExts: prefs.hiddenExts,
          hiddenKinds: prefs.hiddenKinds, showSkipped: prefs.showSkipped, expanded: prefs.expanded, keywordDocs: null, focus: null,
        });
        reveal(wanted);
      }
      applyView({ fitView: true, animate: false });
      renderRight();
      if (wanted && S.sel && matchMedia(NARROW).matches) bn.classList.add("right-open");
    } catch (e) {
      if (!alive) return;
      S.g = null;
      showEmpty(html`<div class="big">그래프를 불러오지 못했습니다</div><p>${e.message}</p><button class="btn primary" id="bn-retry">다시 시도</button>`);
      $("#bn-retry").onclick = () => { dataCache.clear(); load(); };
    }
  }
  load();

  return () => {
    alive = false;
    ctrl.abort();
    chrome.disconnect();
    canvas.destroy();
    main.classList.remove("main-brain");
  };
}
