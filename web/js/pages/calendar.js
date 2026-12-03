// ⑦ 업무 달력: 인수인계서 '시기별 할 일'(게시한 버전이 있으면 그 버전)을 한눈에 — 다음 마감 · 거르기 · 12개월 띠 · 월/연간/목록.
//    날짜를 누르면 오른쪽 패널이 그날 일정으로 바뀌고, 일정을 누르면 서랍에 원문 문장·표시(충돌·검증 필요)·출처가 보인다.
//    계산은 calendar_model.js(DOM 없음).
import { api } from "../api.js";
import { previewNotice, showSource, sourceChips } from "../ai.js";
import { featurePreview } from "../explain.js";
import { $, $$, drawer, html, icon, mount, pageChip } from "../ui.js";
import { DOW, FILTERS, FLAG, REC, dateIn, dayIn, daysFrom, ddayLabel, entriesOf, isFlagged, isRepeat, matches, monthItems, nearbyMonth, parseToday, summarize } from "./calendar_model.js";

const VIEW_KEY = "baton.calendar.view";
const VIEWS = [["month", "월"], ["year", "연간"], ["list", "목록"]];
const dateText = (d) => `${d.getMonth() + 1}월 ${d.getDate()}일(${DOW[d.getDay()]})`;

export async function render(main, { project, saved, keepView }) {
  const pid = project.id;
  const cal = await api.get(`/projects/${pid}/calendar`);
  const today = parseToday(cal.today);
  const entries = entriesOf(cal);
  const facts = summarize(entries, cal.recurring, today);
  const total = facts.counts.all;
  let view = "month";
  try { view = localStorage.getItem(VIEW_KEY) || "month"; } catch { /* 기본 보기 */ }
  let year = today.getFullYear();
  let month = today.getMonth() + 1;
  let filter = "all";
  let picked = 0;   // 고른 날(0: 고르지 않음 — 패널은 이 달 전체)
  if (saved) ({ view = view, year = year, month = month, filter = filter, picked = picked } = saved);  // 뒤로 오면 보던 달·보기
  keepView?.(() => ({ view, year, month, filter, picked }));

  const pool = [];
  const put = (e) => { pool.push(e); return pool.length - 1; };
  const isThisMonth = (y, m) => y === today.getFullYear() && m === today.getMonth() + 1;

  // ── 조각 ──
  function evChip(e) {
    const rep = isRepeat(e);
    return html`<button type="button" class="ev ${e.deadline ? "deadline" : ""} ${isFlagged(e) ? "flagged" : ""}" data-ev="${put(e)}"
      title="${e.display ? e.display + " · " : ""}${e.text}">${rep ? html`<span class="rep" aria-label="${REC[e.recurrence]}">↻</span>` : ""}<span class="t">${e.title || e.text}</span></button>`;
  }

  function whenBadge(e, y) {
    const d = dateIn(e, y);
    if (!d) return "";
    const days = daysFrom(d, today);
    const cls = days < 0 ? "past" : days <= 7 ? "near" : "";
    return html`<span class="dday-tag ${cls}">${ddayLabel(days)}</span>`;
  }

  function agendaRows(list, y) {
    return list.map((e) => {
      const d = e.month ? dateIn(e, y) : null;
      const past = d && daysFrom(d, today) < 0;
      return html`<button type="button" class="agenda-item ${e.deadline ? "deadline" : ""} ${past ? "past" : ""}" data-ev="${put(e)}">
        <span class="agenda-date">${d ? html`<span class="d">${d.getDate()}</span><span class="m">${DOW[d.getDay()]}</span>` : html`<span class="m">${e.month ? "이달 중" : (REC[e.recurrence] || "수시")}</span>`}</span>
        <span class="agenda-main"><span class="agenda-text">${e.title || e.text}</span>
          <span class="agenda-sub">${e.deadline ? html`<span class="flag fail">마감</span>` : ""}${isRepeat(e) ? html`<span>↻ ${REC[e.recurrence]}</span>` : ""}
            ${e.flags.filter((f) => FLAG[f]).map((f) => html`<span class="flag ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}
            <span>출처 ${e.citations.length}</span></span></span>
        ${d ? whenBadge(e, y) : ""}</button>`;
    });
  }

  // ── 머리 칸: 다음 마감(가장 크게) + 거르기 칸 ──
  function bento() {
    const lead = facts.nextDeadline || facts.next;
    const kind = facts.nextDeadline ? "다음 마감" : "다음 일정";
    return html`<div class="cal-bento">
      ${lead ? html`<button type="button" class="cal-hero ${lead.days <= 7 ? "near" : ""}" data-ev="${put(lead.e)}" title="눌러서 원문과 출처 보기">
          <span class="cal-hero-d">${ddayLabel(lead.days)}</span>
          <span class="cal-hero-body"><span class="k">${kind} · ${dateText(lead.date)}</span><span class="t">${lead.e.title || lead.e.text}</span></span>
        </button>` : html`<div class="cal-hero"><span class="cal-hero-body"><span class="k">다음 일정</span><span class="t">앞으로 잡힌 일정이 없습니다</span></span></div>`}
      <div class="cal-tile soon"><span class="n">${facts.soon}</span><span class="l">앞으로 30일</span></div>
      ${FILTERS.map(([k, label]) => html`<button type="button" class="cal-tile ${filter === k ? "on" : ""} ${k}" data-filter="${k}" aria-pressed="${filter === k}" title="${k === "all" ? "모든 일정 보기" : `${label} 일정만 보기`}">
        <span class="n">${facts.counts[k]}</span><span class="l">${label}</span></button>`)}
    </div>`;
  }

  // 12개월 띠: 달마다 일정 수와 마감 유무가 보이고, 누르면 그 달로 간다
  function strip() {
    return html`<nav class="cal-strip" aria-label="달 고르기">${Array.from({ length: 12 }, (_, i) => i + 1).map((m) => {
      const items = monthItems(entries, year, m, filter);
      const dl = items.some((e) => e.deadline);
      return html`<button type="button" class="${m === month && view === "month" ? "on" : ""} ${isThisMonth(year, m) ? "now" : ""}" data-month="${m}" aria-label="${m}월 ${items.length}건"
        aria-current="${m === month && view === "month" ? "true" : null}"><span class="m">${m}월</span><span class="c ${dl ? "dl" : ""}">${items.length || "·"}</span></button>`;
    })}</nav>`;
  }

  // ── 월 보기 ──
  function monthView() {
    const lead = new Date(year, month - 1, 1).getDay();
    const days = new Date(year, month, 0).getDate();
    const items = monthItems(entries, year, month, filter);
    const undated = items.filter((e) => !e.day);
    const cells = [];
    const prevDays = new Date(year, month - 1, 0).getDate();
    for (let i = 0; i < lead; i++) cells.push({ out: true, d: prevDays - lead + i + 1 });
    for (let d = 1; d <= days; d++) cells.push({ d, items: items.filter((e) => dayIn(e, year) === d) });
    while (cells.length % 7) cells.push({ out: true, d: cells.length - lead - days + 1 });
    const isToday = (d) => isThisMonth(year, month) && d === today.getDate();
    return html`<div class="cal-layout">
      <div class="month">
        <div class="month-head">${DOW.map((d) => html`<div>${d}</div>`)}</div>
        <div class="month-grid">${cells.map((c, i) => c.out ? html`<div class="day out"><span class="dnum">${c.d}</span></div>` : html`
          <div class="day ${i % 7 === 0 ? "sun" : i % 7 === 6 ? "sat" : ""} ${isToday(c.d) ? "today" : ""} ${c.d === picked ? "picked" : ""} ${c.items.length ? "has" : ""} ${new Date(year, month - 1, c.d) < today ? "gone" : ""}"
            data-day="${c.d}" aria-label="${month}월 ${c.d}일 ${c.items.length}건" aria-current="${isToday(c.d) ? "date" : null}">
            <span class="dnum">${c.d}</span>
            ${c.items.slice(0, 3).map((e) => evChip(e))}
            ${c.items.length > 3 ? html`<span class="ev-more">+${c.items.length - 3}건</span>` : ""}
          </div>`)}</div>
        <div class="cal-legend"><span class="ev deadline"><span class="t">마감</span></span><span class="ev"><span class="t">일정</span></span>
          <span class="lg"><span class="flag warn"></span>원문 대조 필요</span><span class="lg">↻ 반복</span>
          <span class="spacer"></span><span class="tiny faint">← → 달 넘기기 · T 오늘</span></div>
      </div>
      <aside class="cal-side" id="cal-panel">${panel(items, undated)}</aside>
    </div>`;
  }

  function panel(items, undated) {
    const dayList = picked ? items.filter((e) => dayIn(e, year) === picked) : items.filter((e) => e.day);
    const when = picked ? new Date(year, month - 1, picked) : null;
    const near = !items.length && (nearbyMonth(entries, year, month, filter) || nearbyMonth(entries, year, month, filter, -1));
    return html`<div class="card">
        <div class="card-head"><h2>${picked ? `${month}월 ${picked}일 ${DOW[when.getDay()]}요일` : `${month}월 할 일`}</h2>
          <span class="right count">${picked ? dayList.length : items.length}건</span>
          ${picked ? html`<button type="button" class="btn ghost sm" id="cal-unpick">이 달 전체</button>` : ""}</div>
        ${dayList.length ? html`<div class="agenda">${agendaRows(dayList, year)}</div>`
          : picked ? html`<div class="small muted">이 날 일정이 없습니다.</div>`
            : !undated.length ? html`<div class="small muted">${filter === "all" ? "이 달에는 자료에 적힌 일정이 없습니다." : "이 달에는 고른 종류의 일정이 없습니다."}
              ${near ? html`<div style="margin-top:10px"><button type="button" class="btn sm" data-go="${near.year}-${near.month}">가까운 일정 ${near.month}월로 가기</button></div>` : ""}</div>` : ""}
        ${undated.length && !picked ? html`<div class="agenda-group">날짜 미정(이 달 중)</div><div class="agenda">${agendaRows(undated, year)}</div>` : ""}
      </div>
      ${cal.recurring.length && matches({ recurrence: "monthly", flags: [], deadline: false }, filter) ? html`<details class="card cal-always"><summary><b>늘 하는 일</b><span class="right count">${cal.recurring.length}건</span></summary>
        <div class="agenda">${agendaRows(cal.recurring, year)}</div></details>` : ""}`;
  }

  // ── 연간 보기: 달마다 무슨 일이 있는지 글로 읽는다 ──
  function yearView() {
    return html`<div class="year-grid">${Array.from({ length: 12 }, (_, i) => i + 1).map((m) => {
      const items = monthItems(entries, year, m, filter);
      const gone = year < today.getFullYear() || (year === today.getFullYear() && m < today.getMonth() + 1);
      return html`<section class="year-card ${isThisMonth(year, m) ? "now" : ""} ${gone ? "gone" : ""}">
        <button type="button" class="year-head" data-month="${m}" title="${m}월 달력 보기"><b>${m}월</b>${isThisMonth(year, m) ? html`<span class="badge info">이번 달</span>` : ""}<span class="right count">${items.length ? `${items.length}건` : ""}</span></button>
        ${items.length ? html`<div class="year-items">${items.slice(0, 5).map((e) => html`<button type="button" class="year-row ${e.deadline ? "deadline" : ""}" data-ev="${put(e)}" title="${e.text}">
            <span class="dd">${dayIn(e, year) || "중"}</span><span class="t">${e.title || e.text}</span>${isFlagged(e) ? html`<span class="flag warn" aria-label="원문 대조 필요"></span>` : ""}</button>`)}
          ${items.length > 5 ? html`<button type="button" class="ev-more" data-month="${m}">+${items.length - 5}건 더 보기</button>` : ""}</div>` : html`<div class="tiny faint year-none">일정 없음</div>`}
      </section>`;
    })}</div>`;
  }

  // ── 목록 보기: 이번 달부터 12개월 ──
  function listView() {
    const start = today.getMonth();
    const groups = Array.from({ length: 12 }, (_, i) => {
      const m = ((start + i) % 12) + 1;
      const y = today.getFullYear() + (start + i >= 12 ? 1 : 0);
      return { y, m, items: monthItems(entries, y, m, filter) };
    }).filter((g) => g.items.length);
    if (!groups.length) return html`<div class="card empty small muted">고른 종류의 일정이 없습니다.</div>`;
    return html`<div class="grid-2">${groups.map((g) => html`<div class="card"><div class="card-head"><h2>${g.y !== today.getFullYear() ? `${g.y}년 ` : ""}${g.m}월</h2>
      ${isThisMonth(g.y, g.m) ? html`<span class="badge info">이번 달</span>` : ""}<span class="right count">${g.items.length}건</span></div>
      <div class="agenda">${agendaRows(g.items, g.y)}</div></div>`)}</div>`;
  }

  // ── 그리기 ──
  function draw() {
    pool.length = 0;
    const title = view === "year" ? `${year}년` : view === "list" ? "이번 달부터 12개월" : `${year}년 ${month}월`;
    mount(main, html`
      <div class="page-head">
        <div>${pageChip("calendar")}<h1>업무 달력</h1>
          <p class="sub">인수인계서의 '시기별 할 일'을 달력으로 보여 줍니다. 기준: ${cal.basis || "인수인계서 없음"} · 일정을 누르면 원문 문장과 출처가 보입니다.</p></div>
        <div class="actions">
          <a class="btn" href="/api/projects/${pid}/calendar.ics" title="Outlook·구글·네이버 달력으로 가져오기" data-result="일정이 든 .ics 파일을 내려받습니다 — 열면 내 달력에 일정이 들어갑니다">${icon("calendar")}내 달력에 넣기(ICS)</a>
          <a class="btn" href="/p/${pid}/handover" title="전임자가 일정을 고치는 곳입니다">전임자: 인수인계서에서 고치기</a>
          <button class="btn" id="cal-print">인쇄</button></div>
      </div>
      ${previewNotice(project)}
      ${!total ? html`<div class="card empty empty-fx"><div class="lead-in"><div class="big">달력에 넣을 일정이 없습니다</div>
        <p>인수인계서의 '시기별 할 일'이 이 달력이 됩니다. 초안을 만들면 마감은 빨갛게, 반복 일정은 해마다 같은 달에 놓입니다.</p>
        <div class="row"><a class="btn primary" href="/p/${pid}/handover">인수인계서 초안 만들러 가기</a></div></div>${featurePreview("calendar")}</div>` : html`
        ${bento()}
        <div class="cal-toolbar">
          ${view !== "list" ? html`<button class="nav-round" id="cal-prev" aria-label="이전" title="이전(←)">‹</button><button class="nav-round" id="cal-next" aria-label="다음" title="다음(→)">›</button>` : ""}
          <span class="cal-title" aria-live="polite">${title}</span>
          ${view !== "list" ? html`<button class="btn sm" id="cal-today" title="오늘로(T)">오늘</button>` : ""}
          <span class="spacer"></span>
          <div class="tabs" id="cal-view">${VIEWS.map(([k, l]) => html`<button class="${view === k ? "on" : ""}" data-view="${k}" aria-pressed="${view === k}">${l}</button>`)}</div>
        </div>
        ${view === "month" ? strip() : ""}
        ${view === "year" ? yearView() : view === "list" ? listView() : monthView()}`}`);
    bind();
  }

  function detail(e) {
    const d = e.month ? dateIn(e, e.year ? Number(e.year) : year) : null;
    drawer(e.display || "일정", (body) => {
      mount(body, html`<div class="stack" style="gap:16px">
        <div class="row">${d ? whenBadge(e, e.year ? Number(e.year) : year) : ""}${e.deadline ? html`<span class="badge fail">마감</span>` : ""}${isRepeat(e) ? html`<span class="badge outline">↻ ${REC[e.recurrence]}</span>` : ""}
          ${e.flags.filter((f) => FLAG[f]).map((f) => html`<span class="badge ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}</div>
        <p style="font-size:19px;line-height:1.45">${e.text}</p>
        ${e.flags.filter((f) => FLAG[f]).map((f) => html`<div class="notice ${FLAG[f][0] === "fail" ? "fail" : "warn"} small">${FLAG[f][2]}</div>`)}
        ${e.conflicts?.length ? html`<div><div class="tiny faint" style="margin-bottom:6px">문서마다 다른 값</div><ul class="small" style="margin:0;padding-left:18px">${e.conflicts.map((c) => html`<li>${c}</li>`)}</ul></div>` : ""}
        <div><div class="tiny faint" style="margin-bottom:8px">출처 ${e.citations.length}건 — 눌러서 원문 보기</div><div class="srcs" id="d-srcs">${sourceChips(e.citations, 20)}</div></div>
        <a class="btn" href="/p/${pid}/handover" title="전임자가 일정을 고치는 곳입니다">전임자: 인수인계서에서 고치기</a>
      </div>`);
      $$("[data-src]", body).forEach((chip) => (chip.onclick = () => showSource(pid, e.citations[Number(chip.dataset.src)], e.text)));
    });
  }

  // 날짜를 고르면 패널과 칸 표시만 바꾼다(달력 전체를 다시 그리지 않아 초점·스크롤이 그대로)
  function pick(d) {
    picked = picked === d ? 0 : d;
    $$(".day[data-day]", main).forEach((c) => c.classList.toggle("picked", Number(c.dataset.day) === picked));
    const items = monthItems(entries, year, month, filter);
    mount($("#cal-panel"), panel(items, items.filter((e) => !e.day)));
    bindPanel();
  }

  function step(k) {
    picked = 0;
    if (view === "year") year += k;
    else {
      month += k;
      if (month < 1) { month = 12; year -= 1; }
      if (month > 12) { month = 1; year += 1; }
    }
    draw();
  }

  function goToday() {
    year = today.getFullYear();
    month = today.getMonth() + 1;
    picked = view === "month" ? today.getDate() : 0;
    draw();
  }

  function bindEvents(root) {
    $$("[data-ev]", root).forEach((b) => (b.onclick = (ev) => { ev.stopPropagation(); detail(pool[Number(b.dataset.ev)]); }));
  }

  function bindPanel() {
    const box = $("#cal-panel");
    if (!box) return;
    bindEvents(box);
    if ($("#cal-unpick", box)) $("#cal-unpick", box).onclick = () => pick(picked);
    $$("[data-go]", box).forEach((b) => (b.onclick = () => {
      const [y, m] = b.dataset.go.split("-").map(Number);
      year = y;
      month = m;
      picked = 0;
      draw();
    }));
  }

  function bind() {
    $("#cal-print").onclick = () => window.print();
    if (!total) return;
    bindEvents(main);
    bindPanel();
    $$("#cal-view button").forEach((b) => (b.onclick = () => {
      view = b.dataset.view;
      picked = 0;
      try { localStorage.setItem(VIEW_KEY, view); } catch { /* 이번만 */ }
      draw();
    }));
    $$("[data-filter]", main).forEach((b) => (b.onclick = () => {
      filter = filter === b.dataset.filter ? "all" : b.dataset.filter;
      picked = 0;
      draw();
    }));
    if ($("#cal-prev")) { $("#cal-prev").onclick = () => step(-1); $("#cal-next").onclick = () => step(1); }
    if ($("#cal-today")) $("#cal-today").onclick = goToday;
    $$("[data-month]", main).forEach((b) => (b.onclick = () => { month = Number(b.dataset.month); view = "month"; picked = 0; draw(); }));
    $$(".day[data-day]", main).forEach((c) => (c.onclick = () => pick(Number(c.dataset.day))));
  }

  function onKey(e) {
    if (e.target.closest?.("input, textarea, select, [contenteditable]") || e.ctrlKey || e.metaKey || e.altKey || document.querySelector(".drawer")) return;
    if (view === "list" || !total) return;
    if (e.key === "ArrowLeft") step(-1);
    else if (e.key === "ArrowRight") step(1);
    else if (e.key === "t" || e.key === "T") goToday();
    else if (e.key === "Escape" && picked) pick(picked);
  }

  draw();
  document.addEventListener("keydown", onKey);
  return () => document.removeEventListener("keydown", onKey);
}
