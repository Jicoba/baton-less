// 지식 그래프 오른쪽 패널: 고른 노드의 상세. 기존 API·화면으로 잇는다. 본문은 개인정보를 가린 글만, 관계자의 전화·메일은 보이지 않는다.
import { api } from "../api.js";
import { $, $$, fmtBadge, fmtBytes, fmtDate, fmtNum, html, modal, mount } from "../ui.js";
import { NODE_TYPES, REL_TYPES } from "./brain_model.js";

const LIST_MAX = 30;
const STATUS_TEXT = { done: "처리 완료", failed: "처리 실패", skipped: "제외(원본 없음)", pending: "처리 대기" };
const TASK_STATE = { ok: ["ok", "확인됨"], fail: ["fail", "충돌"], warn: ["warn", "확인 필요"], open: ["muted", "검토 전"] };
const DATE_LABEL = { modified: "최종 수정일", created: "작성일(수정일 없음)", processed: "처리한 날(문서 속성에 날짜 없음)" };

const dateOnly = (s) => fmtDate(s).slice(0, 10);
const maskContact = (s) => String(s).replace(/\d{2,3}-\d{3,4}-\d{4}/g, "[전화번호]").replace(/[\w.+-]+@[\w.-]+\.\w+/g, "[메일]");

function nodeLink(n, sub = "") {
  return html`<button class="bn-link" data-go="${n.id}" title="${n.full}"><i class="bn-dot t-${n.type}"></i><span class="t">${n.label}</span>${sub ? html`<span class="s">${sub}</span>` : ""}</button>`;
}

function section(title, count, body) {
  return html`<section class="bn-block"><h3>${title}${count !== null && count !== undefined ? html`<span class="n">${fmtNum(count)}</span>` : ""}</h3>${body}</section>`;
}

function linkList(nodes, subOf, empty = "") {
  if (!nodes.length) return empty ? html`<p class="tiny faint">${empty}</p>` : "";
  const more = nodes.length - LIST_MAX;
  return html`<div class="bn-links">${nodes.slice(0, LIST_MAX).map((x) => nodeLink(x, subOf ? subOf(x) : ""))}</div>${more > 0 ? html`<p class="tiny faint">외 ${fmtNum(more)}개</p>` : ""}`;
}

/** 연결 개수: 관계별 알약 */
function relationSummary(g, n) {
  const around = g.adj.get(n.id) || [];
  const live = around.filter(({ other }) => g.nodes.get(other)?.status !== "skipped");
  const counts = {};
  for (const { edge } of live) counts[edge.rel] = (counts[edge.rel] || 0) + 1;
  const parts = Object.keys(REL_TYPES).filter((r) => counts[r]);
  return section("연결", live.length, parts.length
    ? html`<div class="bn-pills">${parts.map((r) => html`<span class="bn-pill" title="${REL_TYPES[r][1]}"><i class="bn-line e-${r}"></i>${REL_TYPES[r][0]} <b>${counts[r]}</b></span>`)}</div>`
    : html`<p class="tiny faint">아직 확인된 연결이 없습니다.</p>`);
}

const othersOf = (g, n, type, rels = null) => (g.adj.get(n.id) || [])
  .filter(({ edge, other }) => g.nodes.get(other)?.type === type && (!rels || rels.includes(edge.rel)))
  .map(({ edge, other }) => ({ node: g.nodes.get(other), edge }));

function kv(rows) {
  return html`<dl class="bn-kv">${rows.filter(([, v]) => v !== "" && v !== null && v !== undefined).map(([k, v]) => html`<dt>${k}</dt><dd>${v}</dd>`)}</dl>`;
}

function head(n, extra = "") {
  return html`<header class="bn-head">
    <div class="row bn-type"><i class="bn-dot t-${n.type}"></i><span>${NODE_TYPES[n.type]}</span>${extra}</div>
    <h2 title="${n.full}">${n.full}</h2>
  </header>`;
}

function focusActions(n, ctx) {
  return html`<button class="btn sm" data-act="focus" title="이 노드와 바로 이어진 것만 보기">${ctx.focusId === n.id ? "집중 끄기" : "집중 보기"}</button>`;
}

// ── 문서 ──
function documentBody(g, n, ctx) {
  const d = n.doc;
  const project = g.nodes.get(`p:${n.pid}`);
  const topics = othersOf(g, n, "topic").map((x) => x.node);
  const tasks = othersOf(g, n, "task").map((x) => x.node);
  const persons = othersOf(g, n, "person").map((x) => x.node);
  const related = (g.adj.get(n.id) || []).filter(({ edge, other }) => g.nodes.get(other)?.type === "document" && ["related_to", "references"].includes(edge.rel));
  const taskTopics = [...new Set(tasks.map((t) => t.parent))].map((id) => g.nodes.get(id)).filter(Boolean);
  const allTopics = [...new Map([...topics, ...taskTopics].map((t) => [t.id, t])).values()];
  const file = d.status !== "skipped";
  const otherProjects = [...new Set(related.map(({ other }) => g.nodes.get(other).pid).filter((pid) => pid !== n.pid))].map((pid) => g.nodes.get(`p:${pid}`));
  const openHref = `#/p/${n.pid}/doc/${d.id}`;
  return html`${head(n, html`${fmtBadge(n.ext)}${n.status === "done" ? html`<span class="flag muted">${n.kindLabel}</span>` : html`<span class="flag ${n.status === "failed" ? "fail" : "warn"}">${STATUS_TEXT[n.status] || n.status}</span>`}`)}
    <div class="row bn-actions">
      ${file ? html`<a class="btn sm primary" href="${openHref}">원문 보기</a><button class="btn sm" data-act="preview">미리보기</button>
        <a class="btn sm" href="/api/documents/${d.id}/original">원본 받기</a>` : ""}
      ${focusActions(n, ctx)}
    </div>
    ${d.status === "failed" && d.error ? html`<div class="notice fail small">${d.error}</div>` : ""}
    ${!file ? html`<div class="notice small">지원하지 않는 형식이거나 임시 파일이라 목록에만 남은 파일입니다.</div>` : ""}
    ${section("정보", null, kv([
      ["문서 제목", d.title && d.title !== n.label ? d.title : ""],
      ["파일 경로", d.rel_path],
      ["프로젝트", project ? nodeLink(project) : ""],
      ["연결된 프로젝트", otherProjects.length ? html`${otherProjects.map((x) => nodeLink(x, "같은 파일"))}` : ""],
      ["형식", `${d.format || n.ext} · ${fmtBytes(d.size)}`],
      [n.date ? DATE_LABEL[n.date.source] : "날짜", n.date ? dateOnly(n.date.at) : ""],
      ["쓰임", d.segment_count ? `추출 ${fmtNum(d.segment_count)}단위 · 개인정보 ${fmtNum(d.pii_count)}건` : ""],
    ]))}
    <div id="bn-doc-summary">${d.meta?.summary ? summaryBlock(d.meta.summary, openHref) : file ? section("내용", null, html`<p class="tiny faint">불러오는 중…</p>`) : ""}</div>
    ${n.keywords.length ? section("주요 키워드", n.keywords.length, html`<div class="chips bn-chips">${n.keywords.slice(0, 12).map((k) => {
      const kw = g.nodes.get(`k:${n.pid}:${k.toLowerCase()}`);
      return kw ? html`<button class="bn-chip" data-go="${kw.id}">${k}</button>` : html`<span class="bn-chip plain">${k}</span>`;
    })}</div>`) : ""}
    ${relationSummary(g, n)}
    ${related.length ? section("관련 문서", related.length, html`<div class="bn-links">${related.map(({ edge, other }) => nodeLink(g.nodes.get(other), edge.reason))}</div>`) : ""}
    ${n.attachments?.length ? section("메일 첨부", n.attachments.length, html`<div class="bn-links">${n.attachments.map((a) => (a.docId
      ? nodeLink(g.nodes.get(`d:${a.docId}`), "자료에 있음")
      : html`<div class="bn-link static"><i class="bn-dot"></i><span class="t">${a.name}</span><span class="s">자료에 없음</span></div>`))}</div>`) : ""}
    ${allTopics.length ? section("근거로 쓰인 장", allTopics.length, linkList(allTopics)) : ""}
    ${tasks.length ? section("이어진 업무", tasks.length, linkList(tasks, (t) => t.taskKind)) : ""}
    ${persons.length ? section("나오는 관계자", persons.length, linkList(persons)) : ""}
    <div id="bn-doc-similar"></div>`;
}

function summaryBlock(s, openHref) {
  return section("요약(AI · 문서에 저장됨)", null, html`
    ${s.one_line ? html`<p class="bn-one">${s.one_line}</p>` : ""}
    ${s.points?.length ? html`<ul class="bn-points">${s.points.slice(0, 5).map((p) => html`<li>${p.text}</li>`)}</ul>` : ""}
    <a class="tiny" href="${openHref}?view=summary">근거와 함께 보기 →</a>`);
}

async function loadDocumentExtras(n, ctx, alive) {
  const d = n.doc;
  if (d.status === "skipped") return;
  if (!d.meta?.summary) {
    try {
      const full = await ctx.cached(`doc:${d.id}`, () => api.get(`/documents/${d.id}?deid=true`));
      if (!alive()) return;
      const lines = (full.segments || []).filter((s) => s.kind !== "table_row" && s.kind !== "sheet_row" && (s.deid_text || s.text || "").trim().length > 8).slice(0, 3);
      const rows = (full.segments || []).filter((s) => s.kind === "table_row" || s.kind === "sheet_row").slice(0, lines.length ? 0 : 3);
      const box = $("#bn-doc-summary");
      if (!box) return;
      const shown = [...lines, ...rows];
      mount(box, section("추출 내용 앞부분(개인정보 가림)", null, shown.length
        ? html`<div class="bn-extract">${shown.map((s) => html`<p>${(s.deid_text || "").slice(0, 160)}</p>`)}</div>
          <a class="tiny" href="#/p/${n.pid}/doc/${d.id}?view=summary">AI 요약은 문서 화면에서 →</a>`
        : html`<p class="tiny faint">추출한 내용이 없습니다.</p>`));
    } catch (e) {
      const box = $("#bn-doc-summary");
      if (alive() && box) mount(box, html`<div class="notice fail small">문서 상세를 불러오지 못했습니다: ${e.message} <button class="btn sm" data-act="retry">다시 시도</button></div>`);
    }
  }
  try {
    const list = await ctx.cached(`similar:${d.id}`, () => api.get(`/documents/${d.id}/similar`));
    if (!alive() || !list.length) return;
    const box = $("#bn-doc-similar");
    if (!box) return;
    mount(box, section("이름이 비슷한 문서", list.length, html`<p class="tiny faint">같은 문서의 다른 판일 수 있습니다(이름만 비슷해 관계선은 긋지 않습니다).</p>
      <div class="bn-links">${list.slice(0, 5).map((s) => {
        const other = ctx.g.nodes.get(`d:${s.id}`);
        const name = other ? other.label : s.rel_path;
        return html`<div class="bn-link static"><i class="bn-dot t-document"></i><span class="t" title="${s.rel_path}">${name}</span>
          <a class="s" href="#/p/${n.pid}/compare/${s.id}/${d.id}">비교</a></div>`;
      })}</div>`));
  } catch { /* 비교 후보는 없어도 된다 */ }
}

function previewModal(n) {
  const d = n.doc;
  const pdf = d.ext === "pdf";
  const src = pdf ? `/api/documents/${d.id}/deidentified?inline=true` : `/api/documents/${d.id}/preview?deid=true`;
  modal(n.full, (body, close) => {
    mount(body, html`<p class="small muted" style="margin-bottom:10px">개인정보를 가린 미리보기입니다. 위치 이동·원본 비교는 <a href="#/p/${n.pid}/doc/${d.id}">원문 보기</a> 에서 합니다.</p>
      ${pdf ? html`<iframe class="preview-frame" src="${src}" title="문서 미리보기"></iframe>`
        : html`<iframe class="preview-frame" src="${src}" title="문서 미리보기" sandbox referrerpolicy="no-referrer"></iframe>`}
      <div class="foot"><button class="btn" id="bn-pv-close">닫기</button></div>`);
    $("#bn-pv-close", body).onclick = close;
    $$("a", body).forEach((a) => a.addEventListener("click", close));
  }, { wide: true });
}

// ── 프로젝트 ──
function projectBody(g, n, ctx) {
  const p = n.project;
  const folders = [...g.nodes.values()].filter((x) => x.pid === n.pid && x.type === "folder" && x.depth === 1);
  const topics = [...g.nodes.values()].filter((x) => x.pid === n.pid && x.type === "topic");
  const h = n.handover;
  const shared = new Set();
  for (const x of g.nodes.values()) {
    if (x.pid !== n.pid || x.type !== "document") continue;
    for (const { edge, other } of g.adj.get(x.id) || []) {
      const o = g.nodes.get(other);
      if (edge.rel === "related_to" && o.pid !== n.pid) shared.add(o.pid);
    }
  }
  return html`${head(n, p.is_demo ? html`<span class="badge muted">데모</span>` : "")}
    <div class="row bn-actions">
      ${ctx.scopePid === null ? html`<a class="btn sm primary" href="#/p/${n.pid}/brain">이 프로젝트만 보기</a>` : ""}
      <a class="btn sm" href="#/p/${n.pid}">자료</a><a class="btn sm" href="#/p/${n.pid}/handover">인수인계서</a>
      ${focusActions(n, ctx)}
    </div>
    ${p.description ? html`<p class="small muted bn-desc">${p.description}</p>` : ""}
    <div class="bn-bento">
      <div><b>${fmtNum(p.stats.done)}</b><span>처리한 문서</span></div>
      <div><b>${fmtNum(folders.length)}</b><span>최상위 폴더</span></div>
      <div><b>${fmtNum(topics.length)}</b><span>주제(장)</span></div>
      <div><b>${fmtNum(p.stats.pii)}</b><span>개인정보 표시</span></div>
    </div>
    ${section("정보", null, kv([
      ["인수인계서", h ? `${h.status_label} · ${h.version_no}판` : "아직 없음"],
      ["처리 상태", p.job ? "처리 중" : `문서 ${fmtNum(p.stats.documents)}개 (제외 ${fmtNum(p.stats.skipped)} · 실패 ${fmtNum(p.stats.failed)})`],
      ["검색 단위", fmtNum(p.stats.chunks)],
      ["연결된 프로젝트", shared.size ? html`${[...shared].map((pid) => nodeLink(g.nodes.get(`p:${pid}`), "같은 파일이 있음"))}` : "없음"],
      ["만든 날", dateOnly(p.created_at)],
    ]))}
    ${relationSummary(g, n)}
    ${topics.length ? section("주제", topics.length, linkList(topics, (t) => `항목 ${t.items.length}`)) : ""}
    ${folders.length ? section("폴더", folders.length, linkList(folders, (f) => `문서 ${f.docCount}`)) : ""}`;
}

// ── 폴더 ──
function folderBody(g, n, ctx) {
  const kids = [...g.nodes.values()].filter((x) => x.parent === n.id && x.status !== "skipped");
  const docs = kids.filter((x) => x.type === "document");
  const subs = kids.filter((x) => x.type === "folder");
  const st = ctx.stateOf(n.id);
  return html`${head(n)}
    <div class="row bn-actions">
      ${st?.canToggle ? html`<button class="btn sm primary" data-act="toggle">${st.collapsed ? "펼치기" : "접기"}</button>` : ""}
      ${focusActions(n, ctx)}
    </div>
    ${section("정보", null, kv([["경로", n.full], ["프로젝트", nodeLink(g.nodes.get(`p:${n.pid}`))], ["문서", `${fmtNum(n.docCount)}개(하위 폴더 포함)`]]))}
    ${relationSummary(g, n)}
    ${subs.length ? section("하위 폴더", subs.length, linkList(subs, (f) => `문서 ${f.docCount}`)) : ""}
    ${docs.length ? section("문서", docs.length, linkList(docs, (d) => d.ext.toUpperCase())) : html`<p class="tiny faint">이 폴더에 바로 든 문서가 없습니다.</p>`}`;
}

// ── 주제(인수인계서 장) ──
function topicBody(g, n, ctx) {
  const tasks = [...g.nodes.values()].filter((x) => x.parent === n.id);
  const counts = new Map();
  for (const it of n.items) {
    for (const did of new Set((it.citations || []).map((c) => c.document_id))) {
      if (g.nodes.has(`d:${did}`)) counts.set(did, (counts.get(did) || 0) + 1);
    }
  }
  const docs = [...counts.entries()].sort((a, b) => b[1] - a[1]).map(([did]) => g.nodes.get(`d:${did}`));
  const confirmed = n.items.filter((it) => it.review === "confirmed").length;
  const st = ctx.stateOf(n.id);
  return html`${head(n)}
    <div class="row bn-actions">
      ${st?.canToggle ? html`<button class="btn sm primary" data-act="toggle">${st.collapsed ? `업무 ${st.kids}개 펼치기` : "접기"}</button>` : ""}
      <a class="btn sm" href="#/p/${n.pid}/handover">인수인계서에서 보기</a>
      ${focusActions(n, ctx)}
    </div>
    <div class="bn-bento three">
      <div><b>${fmtNum(n.items.length)}</b><span>항목</span></div>
      <div><b>${fmtNum(confirmed)}</b><span>확인됨</span></div>
      <div><b>${fmtNum(docs.length)}</b><span>근거 문서</span></div>
    </div>
    ${section("소속", null, kv([["프로젝트", nodeLink(g.nodes.get(`p:${n.pid}`))]]))}
    ${relationSummary(g, n)}
    ${tasks.length ? section("업무·일정", tasks.length, linkList(tasks, (t) => t.when || TASK_STATE[t.state][1]))
      : section("항목", n.items.length, html`<ul class="bn-points">${n.items.slice(0, 6).map((it) => html`<li>${maskContact(it.text).slice(0, 110)}</li>`)}</ul>`)}
    ${section("근거 문서", docs.length, linkList(docs, (d) => `${counts.get(d.doc.id)}번`, "근거 문서가 없습니다."))}`;
}

// ── 업무 ──
function taskBody(g, n, ctx) {
  const [cls, label] = TASK_STATE[n.state];
  const topic = g.nodes.get(n.parent);
  const flags = (n.item.flags || []).map((f) => n.flagLabels?.[f] || f);
  return html`${head(n, html`<span class="flag ${cls}">${label}</span>`)}
    <div class="row bn-actions"><a class="btn sm" href="#/p/${n.pid}/handover">인수인계서에서 보기</a>${focusActions(n, ctx)}</div>
    ${section("정보", null, kv([
      ["구분", n.taskKind],
      ["시기", n.when],
      ["표시", flags.join(", ")],
      ["검토", { confirmed: "확인됨", edited: "고침", draft: "초안" }[n.item.review] || n.item.review],
      ["주제", topic ? nodeLink(topic) : ""],
    ]))}
    ${relationSummary(g, n)}
    ${section("근거", n.citations.length, n.citations.length ? html`<div class="bn-cites">${n.citations.slice(0, 8).map((c) => {
      const dn = g.nodes.get(`d:${c.document_id}`);
      return html`<div class="bn-cite">${dn ? nodeLink(dn, c.label || "") : ""}
        ${c.quote ? html`<blockquote>${c.quote.slice(0, 180)}</blockquote>` : ""}
        ${c.stale ? html`<span class="flag warn">원문이 바뀜</span>` : ""}
        <a class="tiny" href="#/p/${n.pid}/doc/${c.document_id}${c.seg !== undefined ? `?seg=${c.seg}` : ""}">원문에서 보기 →</a></div>`;
    })}</div>` : html`<p class="tiny faint">이 항목에는 출처가 없습니다.</p>`)}`;
}

// ── 관계자 ──
function personBody(g, n, ctx) {
  const pr = n.person;
  const docs = othersOf(g, n, "document").map((x) => x.node);
  return html`${head(n)}
    <div class="row bn-actions"><a class="btn sm" href="#/p/${n.pid}/handover">연락망은 인수인계서에서</a>${focusActions(n, ctx)}</div>
    ${section("정보", null, kv([["이름", pr.name], ["직위", pr.title], ["소속", pr.org], ["프로젝트", nodeLink(g.nodes.get(`p:${n.pid}`))]]))}
    ${pr.roles?.length ? section("맡은 일", pr.roles.length, html`<ul class="bn-points">${pr.roles.slice(0, 5).map((r) => html`<li>${maskContact(r).slice(0, 110)}</li>`)}</ul>`) : ""}
    ${relationSummary(g, n)}
    ${section("나오는 문서", docs.length, linkList(docs, (d) => d.ext.toUpperCase(), "출처가 없습니다."))}`;
}

// ── 키워드 ──
function keywordBody(g, n, ctx) {
  const docs = othersOf(g, n, "document").map((x) => x.node);
  return html`${head(n)}
    <div class="row bn-actions"><button class="btn sm primary" data-act="kw-filter">이 키워드 문서만 보기</button>${focusActions(n, ctx)}</div>
    ${section("정보", null, kv([["근거", "인수인계서 출처의 제목 또는 문서 속성의 키워드"], ["프로젝트", nodeLink(g.nodes.get(`p:${n.pid}`))]]))}
    ${relationSummary(g, n)}
    ${section("쓰인 문서", docs.length, linkList(docs, (d) => d.ext.toUpperCase()))}`;
}

const BODIES = { document: documentBody, project: projectBody, folder: folderBody, topic: topicBody, task: taskBody, person: personBody, keyword: keywordBody };

/** 패널을 그린다. 늦게 도착한 응답이 다른 노드 패널을 덮지 않게 차례 번호로 막는다. */
let seq = 0;
export function renderInspector(el, n, ctx) {
  const my = ++seq;
  const alive = () => my === seq && el.isConnected;
  mount(el, html`<div class="bn-inspect"><button class="close-btn bn-close" data-act="close" aria-label="상세 닫기">✕</button>${BODIES[n.type](ctx.g, n, ctx)}</div>`);
  el.scrollTop = 0;
  el.onclick = (e) => {
    const go = e.target.closest("[data-go]");
    if (go) {
      ctx.go(go.dataset.go);
      return;
    }
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (act === "close") ctx.close();
    else if (act === "focus") ctx.toggleFocus(n.id);
    else if (act === "toggle") ctx.toggle(n.id);
    else if (act === "preview") previewModal(n);
    else if (act === "kw-filter") ctx.keywordFilter(n);
    else if (act === "retry") {
      ctx.forget(`doc:${n.doc.id}`);
      renderInspector(el, n, ctx);
    }
  };
  if (n.type === "document") loadDocumentExtras(n, ctx, alive);
}
