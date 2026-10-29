// ⑥ 후임자 홈: 게시된 인수인계서로 지금 할 일을 한 화면에 — 인계일부터 30일 안 마감(D-day) · 이번 달·다음 달 할 일 ·
//   진행 중인 현안 · 먼저 인사할 관계자 · 전임자 질문함 · 섹션별 인수 확인(모두 확인하면 '인수 확인')
import { api } from "../api.js";
import { previewNotice, reviewer, setReviewer, showSource, sourceChips } from "../ai.js";
import { $, $$, drawer, fmtDate, html, icon, mount, toast } from "../ui.js";

const FLAG = { conflict: ["warn", "충돌"], unverified: ["fail", "검증 필요"], uncertain: ["warn", "불확실"], memo_only: ["ready", "개인메모"] };

export async function render(main, { project, refreshNav }) {
  const pid = project.id;
  let home = null;
  const all = [];

  async function load() {
    home = await api.get(`/projects/${pid}/successor`);
    draw();
  }

  const dday = (n) => (n === 0 ? "D-day" : n > 0 ? `D-${n}` : `D+${-n}`);

  function row(it, when = "") {
    const i = put(it);
    return html`<li class="cal-item ${it.deadline ? "deadline" : ""} ${when ? "" : "plain"}">
      ${when ? html`<span class="cal-day">${when}</span>` : ""}
      <div class="cal-text"><div>${it.text}${(it.flags || []).filter((f) => FLAG[f]).map((f) => html` <span class="badge ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}</div>
        <div class="srcs" data-entry="${i}">${sourceChips(it.citations, 2)}</div></div></li>`;
  }

  function draw() {
    all.length = 0;
    const h = home;
    const acks = h.acks;
    const info = h.info || {};
    const start = new Date(`${h.start}T00:00:00`);
    const todayD = new Date(`${h.today}T00:00:00`);
    const urgent = h.soon.filter((it) => it.d_day <= 7);
    const doneAcks = acks?.sections?.filter((x) => x.acked_by).length || 0;
    mount(main, html`
      <div class="page-head">
        <div><div class="eyebrow">${info.task || project.name}${info.predecessor ? ` · 전임자 ${info.predecessor}` : ""}</div>
          <h1>후임자 홈</h1>
          <p class="sub">인계일 ${h.start} 기준, 게시된 인수인계서로 지금 할 일을 모았습니다. 항목을 누르면 원문과 출처가 보입니다.</p></div>
        <div class="actions"><a class="btn" href="/api/projects/${pid}/calendar.ics" title="Outlook·구글·네이버 달력으로 가져오기">${icon("calendar")}내 달력에 넣기</a>
          <a class="btn" href="/api/projects/${pid}/handover/contacts.xlsx">연락망(엑셀)</a>
          <a class="btn" href="#/p/${pid}/qa">질의응답</a><a class="btn" href="#/p/${pid}/manual">업무매뉴얼</a></div>
      </div>
      ${previewNotice({ ...project, handover: h.published ? { published_version: 1 } : project.handover })}
      <div class="stats">
        <div class="stat dark"><span class="label">30일 안에 할 일</span><span class="value">${h.soon.length}<small>건</small></span>
          <span class="detail">${urgent.length ? `일주일 안 ${urgent.length}건` : "일주일 안 마감 없음"}</span></div>
        <div class="stat"><span class="label">진행 중인 현안</span><span class="value">${h.issues.length}<small>건</small></span><span class="detail">전임자에게 이어받을 일</span></div>
        <div class="stat"><span class="label">먼저 인사할 관계자</span><span class="value">${h.contacts.length}<small>명</small></span><span class="detail">연락망 섹션 기준</span></div>
        <div class="stat"><span class="label">인수 확인</span><span class="value">${doneAcks}<small>/${acks?.sections?.length || 0}</small></span>
          <span class="detail">${acks?.acknowledged ? "인수 확인 완료" : "섹션별로 읽고 확인"}</span></div>
      </div>
      ${h.soon.length ? html`<section class="card" style="margin-bottom:20px">
        <div class="card-head"><h2>앞으로 30일</h2><span class="right count">인계일 ${h.start} → ${addDays(start, 30)}</span></div>
        ${timeline(h.soon, start)}
        <div class="dday-row" style="margin-top:18px">${h.soon.slice(0, 8).map((it) => {
          const i = put(it);
          return html`<button type="button" class="dday ${it.d_day <= 7 ? "urgent" : ""}" data-item="${i}">
            <span class="big">${dday(it.d_day)}</span><span class="when">${it.date.slice(5).replace("-", "월 ")}일${it.deadline ? " · 마감" : ""}</span>
            <span class="what">${it.text}</span>
            ${(it.flags || []).filter((f) => FLAG[f]).length ? html`<span class="row">${it.flags.filter((f) => FLAG[f]).map((f) => html`<span class="flag ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}</span>` : ""}
          </button>`;
        })}</div>
      </section>` : ""}
      <div class="grid-2">
        <section class="card"><div class="card-head"><h2>진행 중인 현안</h2><span class="right count">${h.issues.length}건</span></div>
          ${h.issues.length ? html`<div class="issue-list">${h.issues.map((it) => html`<div class="issue">${it.text}
            ${(it.flags || []).filter((f) => FLAG[f]).map((f) => html` <span class="flag ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}
            <div class="srcs" style="margin-top:8px" data-entry="${put(it)}">${sourceChips(it.citations, 2)}</div></div>`)}</div>`
            : html`<div class="small muted">현안이 없습니다.</div>`}</section>
        <section class="card"><div class="card-head"><h2>먼저 인사할 관계자</h2><span class="right count">${h.contacts.length}명</span></div>
          ${h.contacts.length ? html`<div class="person-grid">${h.contacts.map(person)}</div>` : html`<div class="small muted">연락망이 없습니다.</div>`}</section>
        ${h.months.map((m, k) => html`<section class="card"><div class="card-head"><h2>${m.month}월</h2><span class="badge ${k === 0 ? "dark" : "outline"}">${k === 0 ? "이번 달" : "다음 달"}</span>
            <span class="right count">${m.items.length}건</span><a class="btn ghost sm" href="#/p/${pid}/calendar">달력 →</a></div>
          ${m.items.length ? html`<ul class="cal-list">${m.items.map((it) => row(it, it.display?.replace(/^.*?월\s*/, "") || ""))}</ul>` : html`<div class="small muted">자료에 적힌 일정이 없습니다.</div>`}</section>`)}
        <section class="card"><div class="card-head"><h2>전임자 질문함</h2><a class="right btn ghost sm" href="#/p/${pid}/questions">열기 →</a></div>
          <div class="grid-3" style="gap:10px">${[["답 기다림", h.questions.open], ["답함", h.questions.answered], ["반영", h.questions.applied]].map(([l, n]) => html`
            <div class="ho-metric" style="display:grid;gap:2px"><b>${n}</b><span>${l}</span></div>`)}</div>
          <div class="small muted" style="margin-top:12px">자료에 없는 것은 질의응답에서 [전임자에게 묻기]로 넣거나 질문함에 직접 적습니다.</div></section>
      </div>
      ${acks?.sections?.length ? ackCard(acks) : ""}`);
    bind();
  }

  // 30일 띠: 날마다 점(마감은 검은 점), 누르면 그 일
  function timeline(list, start) {
    const pos = (it) => Math.max(0, Math.min(30, Math.round((new Date(`${it.date}T00:00:00`) - start) / 86400000)));
    return html`<div class="timeline" role="img" aria-label="앞으로 30일 일정 ${list.length}건">${list.map((it) => html`
        <button type="button" class="tl-dot ${it.deadline ? "deadline" : ""}" style="grid-column:${pos(it) + 1}" data-item="${put(it)}" title="${it.date} ${it.text}"></button>`)}</div>
      <div class="tl-ticks"><span>인계일</span><span>+7일</span><span>+14일</span><span>+21일</span><span>+30일</span></div>`;
  }

  function person(it) {
    const d = it.data || {};
    const name = d.name || it.text.split(/[\s·,(]/)[0] || "?";
    const phone = (d.phones || [])[0] || "";
    const i = put(it);
    return html`<button type="button" class="person" data-item="${i}" style="border:0;text-align:left;cursor:pointer;font:inherit;color:inherit">
      <span class="avatar">${name.slice(0, 1)}</span>
      <span style="min-width:0"><div class="nm">${name}${d.title ? html` <span class="muted" style="font-weight:400">${d.title}</span>` : ""}</div>
        <div class="rl">${d.org || it.text}</div>${phone ? html`<div class="ph">${phone}</div>` : ""}</span></button>`;
  }

  function put(it) { all.push(it); return all.length - 1; }
  function addDays(d, n) { const x = new Date(d); x.setDate(x.getDate() + n); return `${x.getMonth() + 1}월 ${x.getDate()}일`; }

  function detail(it) {
    drawer(it.date ? `${it.date.slice(5).replace("-", "월 ")}일 · ${dday(it.d_day)}` : "항목", (body) => {
      mount(body, html`<div class="stack" style="gap:16px">
        <p style="font-size:19px;line-height:1.45">${it.text}</p>
        ${(it.flags || []).filter((f) => FLAG[f]).map((f) => html`<span class="flag ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}
        <div><div class="tiny faint" style="margin-bottom:8px">출처 — 눌러서 원문 보기</div><div class="srcs">${sourceChips(it.citations, 20)}</div></div></div>`);
      $$("[data-src]", body).forEach((chip) => (chip.onclick = () => showSource(pid, it.citations[Number(chip.dataset.src)], it.text)));
    });
  }

  function ackCard(acks) {
    const done = acks.sections.filter((s) => s.acked_by).length;
    return html`<div class="card" style="margin-top:20px">
      <div class="card-head"><h2>인수 확인</h2>
        <span class="badge ${acks.acknowledged ? "ok" : done === acks.sections.length ? "info" : "muted"}">${acks.acknowledged ? "인수 확인 완료" : `${done}/${acks.sections.length} 섹션 확인`}</span>
        <div class="right row"><label class="small muted" for="ack-name">후임자</label>
          <input class="input" id="ack-name" value="${home.info?.successor || reviewer()}" placeholder="이름" style="width:120px;height:32px"></div></div>
      <div class="tiny muted" style="margin-bottom:8px">게시판 v${acks.version_no} 의 섹션을 읽고 확인합니다. 물을 것이 있으면 전임자 질문함에 남기세요.</div>
      <div class="ack-grid">${acks.sections.map((s) => html`<label class="check small"><input type="checkbox" data-ack="${s.key}" ${s.acked_by ? "checked" : ""} ${acks.acknowledged ? "disabled" : ""}>
        ${s.title} <span class="faint">(${s.items})</span>${s.acked_by ? html` <span class="tiny faint">${s.acked_by} · ${fmtDate(s.acked_at)}</span>` : ""}</label>`)}</div>
      ${acks.acknowledged ? "" : html`<div class="row" style="margin-top:10px"><span class="spacer"></span>
        <button class="btn primary sm" id="ack-done" ${done === acks.sections.length ? "" : "disabled"}>인수 확인 완료</button></div>`}
    </div>`;
  }

  function bind() {
    $$("[data-item]", main).forEach((b) => (b.onclick = () => detail(all[Number(b.dataset.item)])));
    $$("[data-entry]", main).forEach((box) => {
      const it = all[Number(box.dataset.entry)];
      $$("[data-src]", box).forEach((chip) => (chip.onclick = () => showSource(pid, it.citations[Number(chip.dataset.src)], it.text)));
      $$("[data-src-more]", box).forEach((chip) => (chip.onclick = () => showSource(pid, it.citations[2], it.text)));
    });
    const name = () => ($("#ack-name")?.value || "").trim();
    $("#ack-name") && ($("#ack-name").onchange = (e) => setReviewer(e.target.value.trim()));
    $$("[data-ack]").forEach((c) => (c.onchange = async () => {
      if (c.checked && !name()) { c.checked = false; return toast("확인하는 후임자 이름을 적어 주세요.", true); }
      try {
        home.acks = await api.post(`/projects/${pid}/handover/acks`, { section_key: c.dataset.ack, by: name(), undo: !c.checked });
        draw();
      } catch (err) { toast(err.message, true); c.checked = !c.checked; }
    }));
    if ($("#ack-done")) $("#ack-done").onclick = async () => {
      if (!confirm("모든 섹션을 확인했습니다. 인수 확인을 마칠까요? (인수인계서 판 기록에 남습니다)")) return;
      try {
        await api.post(`/projects/${pid}/handover/status`, { action: "acknowledge", author: name() });
        toast("인수 확인을 마쳤습니다.");
        await load();
        refreshNav();
      } catch (err) { toast(err.message, true); }
    };
  }

  await load();
}
