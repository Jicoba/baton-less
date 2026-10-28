// ⑤ 업무 달력: 인수인계서 '시기별 할 일'을 달별로(후임자에게 게시한 판이 있으면 그 판) — 이번 달을 먼저 보여 준다
import { api } from "../api.js";
import { previewNotice, showSource, sourceChips } from "../ai.js";
import { $, $$, html, mount } from "../ui.js";

const REC = { yearly: "매년", monthly: "매월", quarterly: "분기", half: "반기", weekly: "매주" };
const FLAG = { conflict: ["warn", "충돌"], unverified: ["fail", "검증 필요"], uncertain: ["warn", "불확실"], memo_only: ["ready", "개인메모"] };

export async function render(main, { project }) {
  const pid = project.id;
  const cal = await api.get(`/projects/${pid}/calendar`);
  const now = new Date(cal.today);
  const thisMonth = now.getMonth() + 1;
  const total = Object.values(cal.months).reduce((n, l) => n + l.length, 0) + cal.recurring.length;
  const all = [];

  const entry = (e) => {
    all.push(e);
    const i = all.length - 1;
    return html`<li class="cal-item ${e.deadline ? "deadline" : ""}">
      <span class="cal-day">${e.day ? `${e.day}일` : e.display?.replace(/^.*?월\s*/, "") || "중"}</span>
      <div class="cal-text">
        <div>${e.text}${e.recurrence && REC[e.recurrence] ? html` <span class="badge outline">${REC[e.recurrence]}</span>` : ""}
          ${e.flags.filter((f) => FLAG[f]).map((f) => html` <span class="badge ${FLAG[f][0]}" title="${(e.conflicts || []).join(" · ")}">${FLAG[f][1]}</span>`)}</div>
        <div class="srcs" data-entry="${i}">${sourceChips(e.citations, 2)}</div>
      </div></li>`;
  };

  // 이번 달부터 12개월 순서로
  const order = Array.from({ length: 12 }, (_, i) => ((thisMonth - 1 + i) % 12) + 1);
  mount(main, html`
    <div class="page-head">
      <div><h1>업무 달력</h1>
        <p class="sub">인수인계서의 '시기별 할 일'을 달별로 보여 줍니다. 기준: ${cal.basis || "인수인계서 없음"} · 항목을 누르면 출처가 보입니다.</p></div>
      <div class="actions">
        <a class="btn" href="#/p/${pid}/handover">인수인계서에서 고치기</a>
        <a class="btn" href="/api/projects/${pid}/calendar.ics" title="Outlook·구글·네이버 달력으로 가져오기">달력 파일(ICS)</a>
        <button class="btn" id="cal-print">인쇄</button></div>
    </div>
    ${previewNotice(project)}
    ${!total ? html`<div class="card empty">달력에 넣을 일정이 없습니다. <a href="#/p/${pid}/handover">인수인계서 초안</a>을 먼저 만드세요.</div>` : html`
      ${cal.recurring.length ? html`<div class="card" style="margin-bottom:14px"><div class="card-head"><h2>늘 하는 일(매월·분기 등)</h2></div>
        <ul class="cal-list">${cal.recurring.map(entry)}</ul></div>` : ""}
      <div class="cal-grid">${order.map((m) => html`
        <div class="card cal-month ${m === thisMonth ? "now" : ""} ${cal.months[m].length ? "" : "empty-month"}">
          <div class="card-head"><h2>${m}월</h2>${m === thisMonth ? html`<span class="badge info">이번 달</span>` : ""}
            ${m === (thisMonth % 12) + 1 ? html`<span class="badge outline">다음 달</span>` : ""}
            <span class="right tiny muted">${cal.months[m].length ? `${cal.months[m].length}건` : ""}</span></div>
          ${cal.months[m].length ? html`<ul class="cal-list">${cal.months[m].map(entry)}</ul>` : html`<div class="tiny faint">자료에 적힌 일정이 없습니다.</div>`}
        </div>`)}</div>`}`);

  $("#cal-print").onclick = () => window.print();
  $$("[data-entry]", main).forEach((box) => {
    const e = all[Number(box.dataset.entry)];
    $$("[data-src]", box).forEach((chip) => (chip.onclick = () => showSource(pid, e.citations[Number(chip.dataset.src)], e.text)));
    $$("[data-src-more]", box).forEach((chip) => (chip.onclick = () => showSource(pid, e.citations[2], e.text)));
  });
}
