// ⑦ 업무 달력: 인수인계서 '시기별 할 일'(게시판이 있으면 게시판)을 실제 달력으로 — 월 보기(요일 격자) · 연간 보기 · 목록.
//    칸에는 짧은 제목만, 누르면 오른쪽 서랍에 원문 문장·표시(충돌·검증 필요)·출처가 보인다.
import { api } from "../api.js";
import { previewNotice, showSource, sourceChips } from "../ai.js";
import { $, $$, drawer, html, icon, mount, pageChip } from "../ui.js";

const REC = { yearly: "매년", monthly: "매월", quarterly: "분기마다", half: "반기마다", weekly: "매주" };
const FLAG = {
  conflict: ["warn", "충돌", "문서마다 날짜가 다릅니다 — 원문을 대조하세요."],
  unverified: ["fail", "검증 필요", "근거 원문에 없는 날짜·숫자가 있습니다."],
  uncertain: ["warn", "불확실", "'미정·예정·것 같음' 같은 표현이 있습니다."],
  memo_only: ["ready", "개인메모", "공식문서가 아니라 개인 메모에서만 나온 일정입니다."],
};
const DOW = ["일", "월", "화", "수", "목", "금", "토"];
const VIEW_KEY = "baton.calendar.view";

export async function render(main, { project }) {
  const pid = project.id;
  const cal = await api.get(`/projects/${pid}/calendar`);
  const today = new Date(`${cal.today}T00:00:00`);
  let view = "month";
  try { view = localStorage.getItem(VIEW_KEY) || "month"; } catch { /* 기본 보기 */ }
  let year = today.getFullYear();
  let month = today.getMonth() + 1;
  const total = Object.values(cal.months).reduce((n, l) => n + l.length, 0) + cal.recurring.length;
  const flagged = (e) => e.flags.some((f) => f !== "memo_only" && FLAG[f]);

  // 그 해·그 달의 항목(연도가 적힌 항목은 그해에만, 연도가 없으면 해마다)
  const inMonth = (y, m) => (cal.months[m] || []).filter((e) => !e.year || Number(e.year) === y);

  function evChip(e, i) {
    const rec = e.recurrence && REC[e.recurrence];
    return html`<button type="button" class="ev ${e.deadline ? "deadline" : ""} ${flagged(e) ? "flagged" : ""} ${rec && !e.day ? "rec" : ""}"
      data-ev="${i}" title="${e.display ? e.display + " · " : ""}${e.text}"><span class="t">${e.title || e.text}</span></button>`;
  }

  const pool = [];
  const put = (e) => { pool.push(e); return pool.length - 1; };

  function monthView() {
    const first = new Date(year, month - 1, 1);
    const days = new Date(year, month, 0).getDate();
    const lead = first.getDay();
    const items = inMonth(year, month);
    const dated = items.filter((e) => e.day);
    const undated = items.filter((e) => !e.day);
    const cells = [];
    const prevDays = new Date(year, month - 1, 0).getDate();
    for (let i = 0; i < lead; i++) cells.push({ out: true, d: prevDays - lead + i + 1 });
    for (let d = 1; d <= days; d++) cells.push({ d, items: dated.filter((e) => Number(e.day) === d) });
    while (cells.length % 7) cells.push({ out: true, d: cells.length - lead - days + 1 });
    const isToday = (d) => year === today.getFullYear() && month === today.getMonth() + 1 && d === today.getDate();
    return html`<div class="cal-layout">
      <div class="month">
        <div class="month-head">${DOW.map((d) => html`<div>${d}</div>`)}</div>
        <div class="month-grid">${cells.map((c, i) => c.out ? html`<div class="day out"><span class="dnum">${c.d}</span></div>` : html`
          <div class="day ${i % 7 === 0 ? "sun" : ""} ${isToday(c.d) ? "today" : ""}" aria-label="${month}월 ${c.d}일 ${c.items.length}건">
            <span class="dnum">${c.d}</span>
            ${c.items.slice(0, 3).map((e) => evChip(e, put(e)))}
            ${c.items.length > 3 ? html`<button type="button" class="ev-more" data-day="${c.d}">+${c.items.length - 3}건</button>` : ""}
          </div>`)}</div>
        ${undated.length ? html`<div class="month-lane"><span class="lbl">이 달 중(날짜 미정)</span>${undated.map((e) => evChip(e, put(e)))}</div>` : ""}
      </div>
      ${sidePanel(items)}
    </div>`;
  }

  function agendaRows(list, m) {
    return list.map((e) => {
      const i = put(e);
      return html`<button type="button" class="agenda-item ${e.deadline ? "deadline" : ""}" data-ev="${i}">
        <span class="agenda-date"><div class="m">${m ? `${m}월` : ""}</div><div class="d">${e.day || (e.display || "").replace(/^.*?월\s*/, "").slice(0, 2) || "중"}</div></span>
        <span><div class="agenda-text">${e.text}</div>
          <div class="agenda-sub">${e.deadline ? html`<span class="flag fail">마감</span>` : ""}${e.recurrence && REC[e.recurrence] ? html`<span>${REC[e.recurrence]}</span>` : ""}
            ${e.flags.filter((f) => FLAG[f]).map((f) => html`<span class="flag ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}
            <span>출처 ${e.citations.length}</span></div></span></button>`;
    });
  }

  function sidePanel(items) {
    const sorted = [...items].sort((a, b) => (a.day || 40) - (b.day || 40));
    return html`<aside class="side-card">
      <div class="card">
        <div class="card-head"><h2>${month}월 할 일</h2><span class="right count">${items.length}건</span></div>
        ${sorted.length ? html`<div class="agenda">${agendaRows(sorted, month)}</div>` : html`<div class="small muted">자료에 적힌 일정이 없습니다.</div>`}
      </div>
      ${cal.recurring.length ? html`<div class="card"><div class="card-head"><h2>늘 하는 일</h2><span class="right count">${cal.recurring.length}건</span></div>
        <div class="agenda">${agendaRows(cal.recurring, 0)}</div></div>` : ""}
      <div class="card"><div class="legend-box">
        <span><span class="ev deadline"><span class="t">마감</span></span> 기한이 있는 일</span>
        <span><span class="ev flagged"><span class="t">충돌·불확실</span></span> 원문 대조가 필요한 일</span>
        <span><span class="ev"><span class="t">일정</span></span> 그 밖의 일정</span>
      </div></div>
    </aside>`;
  }

  function yearView() {
    const cur = today.getMonth() + 1;
    return html`<div class="year-grid">${Array.from({ length: 12 }, (_, k) => k + 1).map((m) => {
      const items = inMonth(year, m);
      const byDay = {};
      items.forEach((e) => { if (e.day) { byDay[e.day] = byDay[e.day] || []; byDay[e.day].push(e); } });
      const lead = new Date(year, m - 1, 1).getDay();
      const days = new Date(year, m, 0).getDate();
      const top = items.find((e) => e.deadline) || items[0];
      return html`<button type="button" class="mini-month ${m === cur && year === today.getFullYear() ? "now" : ""}" data-month="${m}">
        <h3>${m}월 <small>${items.length ? `${items.length}건` : ""}</small></h3>
        <div class="mini-grid">${Array.from({ length: lead }, () => html`<span></span>`)}
          ${Array.from({ length: days }, (_, i) => {
            const list = byDay[i + 1] || [];
            const heat = list.length >= 3 ? "h3" : list.length === 2 ? "h2" : list.length ? "h1" : "";
            const td = year === today.getFullYear() && m === cur && i + 1 === today.getDate();
            return html`<span class="${heat} ${list.some((e) => e.deadline) ? "dl" : ""} ${td ? "td" : ""}">${i + 1}</span>`;
          })}</div>
        <div class="mini-top">${top ? top.title || top.text : "일정 없음"}</div></button>`;
    })}</div>`;
  }

  function listView() {
    const order = Array.from({ length: 12 }, (_, i) => ((today.getMonth() + i) % 12) + 1);
    return html`<div class="grid-2">${order.map((m) => {
      const items = inMonth(m < today.getMonth() + 1 ? year + 1 : year, m).sort((a, b) => (a.day || 40) - (b.day || 40));
      return items.length ? html`<div class="card"><div class="card-head"><h2>${m}월</h2>${m === today.getMonth() + 1 ? html`<span class="badge dark">이번 달</span>` : ""}
        <span class="right count">${items.length}건</span></div><div class="agenda">${agendaRows(items, m)}</div></div>` : "";
    })}</div>`;
  }

  function draw() {
    pool.length = 0;
    const title = view === "year" ? `${year}년` : view === "list" ? "이번 달부터 12개월" : `${year}년 ${month}월`;
    mount(main, html`
      <div class="page-head">
        <div>${pageChip("calendar")}<h1>업무 달력</h1>
          <p class="sub">인수인계서의 '시기별 할 일'을 달력으로 보여 줍니다. 기준: ${cal.basis || "인수인계서 없음"} · 일정을 누르면 원문 문장과 출처가 보입니다.</p></div>
        <div class="actions">
          <a class="btn" href="/api/projects/${pid}/calendar.ics" title="Outlook·구글·네이버 달력으로 가져오기">${icon("calendar")}내 달력에 넣기(ICS)</a>
          <a class="btn" href="#/p/${pid}/handover" title="전임자가 일정을 고치는 곳입니다">전임자: 인수인계서에서 고치기</a>
          <button class="btn" id="cal-print">인쇄</button></div>
      </div>
      ${previewNotice(project)}
      ${!total ? html`<div class="card empty"><div class="big">달력에 넣을 일정이 없습니다</div><a href="#/p/${pid}/handover">인수인계서 초안</a>을 먼저 만드세요.</div>` : html`
        <div class="cal-toolbar">
          ${view !== "list" ? html`<button class="nav-round" id="cal-prev" aria-label="이전">‹</button><button class="nav-round" id="cal-next" aria-label="다음">›</button>` : ""}
          <span class="cal-title">${title}</span>
          ${view !== "list" ? html`<button class="btn sm" id="cal-today">오늘</button>` : ""}
          <span class="spacer"></span>
          <div class="tabs" id="cal-view">${[["month", "월"], ["year", "연간"], ["list", "목록"]].map(([k, l]) => html`<button class="${view === k ? "on" : ""}" data-view="${k}">${l}</button>`)}</div>
        </div>
        ${view === "year" ? yearView() : view === "list" ? listView() : monthView()}`}`);
    bind();
  }

  function detail(e) {
    drawer(e.display || "일정", (body) => {
      mount(body, html`<div class="stack" style="gap:16px">
        <div class="row">${e.deadline ? html`<span class="badge dark">마감</span>` : ""}${e.recurrence && REC[e.recurrence] ? html`<span class="badge outline">${REC[e.recurrence]}</span>` : ""}
          ${e.flags.filter((f) => FLAG[f]).map((f) => html`<span class="badge ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}</div>
        <p style="font-size:19px;line-height:1.45">${e.text}</p>
        ${e.flags.filter((f) => FLAG[f]).map((f) => html`<div class="notice ${FLAG[f][0] === "fail" ? "fail" : "warn"} small">${FLAG[f][2]}</div>`)}
        ${e.conflicts?.length ? html`<div><div class="tiny faint" style="margin-bottom:6px">문서마다 다른 값</div><ul class="small" style="margin:0;padding-left:18px">${e.conflicts.map((c) => html`<li>${c}</li>`)}</ul></div>` : ""}
        <div><div class="tiny faint" style="margin-bottom:8px">출처 ${e.citations.length}건 — 눌러서 원문 보기</div><div class="srcs" id="d-srcs">${sourceChips(e.citations, 20)}</div></div>
        <a class="btn" href="#/p/${pid}/handover" title="전임자가 일정을 고치는 곳입니다">전임자: 인수인계서에서 고치기</a>
      </div>`);
      $$("[data-src]", body).forEach((chip) => (chip.onclick = () => showSource(pid, e.citations[Number(chip.dataset.src)], e.text)));
    });
  }

  function bind() {
    if (!total) return;
    $("#cal-print").onclick = () => window.print();
    $$("#cal-view button").forEach((b) => (b.onclick = () => {
      view = b.dataset.view;
      try { localStorage.setItem(VIEW_KEY, view); } catch { /* 이번만 */ }
      draw();
    }));
    const step = (k) => {
      if (view === "year") year += k;
      else { month += k; if (month < 1) { month = 12; year -= 1; } if (month > 12) { month = 1; year += 1; } }
      draw();
    };
    if ($("#cal-prev")) { $("#cal-prev").onclick = () => step(-1); $("#cal-next").onclick = () => step(1); }
    if ($("#cal-today")) $("#cal-today").onclick = () => { year = today.getFullYear(); month = today.getMonth() + 1; draw(); };
    $$("[data-ev]", main).forEach((b) => (b.onclick = () => detail(pool[Number(b.dataset.ev)])));
    $$("[data-month]", main).forEach((b) => (b.onclick = () => { month = Number(b.dataset.month); view = "month"; draw(); }));
    $$("[data-day]", main).forEach((b) => (b.onclick = () => {
      const list = inMonth(year, month).filter((e) => Number(e.day) === Number(b.dataset.day));
      drawer(`${month}월 ${b.dataset.day}일`, (body) => {
        mount(body, html`<div class="agenda">${agendaRows(list, month)}</div>`);
        $$("[data-ev]", body).forEach((x) => (x.onclick = () => detail(pool[Number(x.dataset.ev)])));
      });
    }));
  }

  draw();
}
