// ⑥ 후임자 홈: 게시된 인수인계서로 지금 할 일을 한 화면에 — 인계일부터 30일 안 마감(D-day) · 이번 달·다음 달 할 일 ·
//   진행 중인 현안 · 먼저 인사할 관계자 · 전임자 질문함 · 섹션별 인수 확인(모두 확인하면 '인수 확인')
import { api } from "../api.js";
import { previewNotice, reviewer, setReviewer, showSource, sourceChips } from "../ai.js";
import { $, $$, fmtDate, html, mount, toast } from "../ui.js";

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
    all.push(it);
    const i = all.length - 1;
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
    mount(main, html`
      <div class="page-head">
        <div><h1>후임자 홈</h1>
          <p class="sub">${info.task || project.name}${info.predecessor ? ` · 전임자 ${info.predecessor}` : ""} · 인계일 ${h.start} — 게시된 인수인계서로 지금 할 일을 모았습니다. 항목의 출처를 누르면 원문이 보입니다.</p></div>
        <div class="actions"><a class="btn" href="/api/projects/${pid}/calendar.ics" title="Outlook·구글·네이버 달력으로 가져오기">내 달력에 넣기(ICS)</a>
          <a class="btn" href="/api/projects/${pid}/handover/contacts.xlsx">연락망(엑셀)</a>
          <a class="btn" href="#/p/${pid}/qa">질의응답</a><a class="btn" href="#/p/${pid}/manual">업무매뉴얼</a></div>
      </div>
      ${previewNotice({ ...project, handover: h.published ? { published_version: 1 } : project.handover })}
      <div class="grid-2">
        <div class="card"><div class="card-head"><h2>인계일부터 30일 안에 할 일</h2><span class="right tiny muted">${h.soon.length}건</span></div>
          ${h.soon.length ? html`<ul class="cal-list">${h.soon.map((it) => row(it, dday(it.d_day)))}</ul>` : html`<div class="tiny faint">날짜가 적힌 일정이 없습니다.</div>`}</div>
        <div class="card"><div class="card-head"><h2>진행 중인 현안</h2><span class="right tiny muted">${h.issues.length}건</span></div>
          ${h.issues.length ? html`<ul class="cal-list">${h.issues.map((it) => row(it))}</ul>` : html`<div class="tiny faint">현안이 없습니다.</div>`}</div>
        ${h.months.map((m, k) => html`<div class="card"><div class="card-head"><h2>${m.month}월 ${k === 0 ? "(이번 달)" : "(다음 달)"}</h2><span class="right tiny muted">${m.items.length}건</span></div>
          ${m.items.length ? html`<ul class="cal-list">${m.items.map((it) => row(it, it.display?.replace(/^.*?월\s*/, "") || ""))}</ul>` : html`<div class="tiny faint">자료에 적힌 일정이 없습니다.</div>`}</div>`)}
        <div class="card"><div class="card-head"><h2>먼저 인사할 관계자</h2></div>
          ${h.contacts.length ? html`<ul class="cal-list">${h.contacts.map((it) => row(it))}</ul>` : html`<div class="tiny faint">연락망이 없습니다.</div>`}</div>
        <div class="card"><div class="card-head"><h2>전임자 질문함</h2><a class="right btn ghost sm" href="#/p/${pid}/questions">열기 →</a></div>
          <div class="small">답 기다림 <b>${h.questions.open}</b> · 답함 <b>${h.questions.answered}</b> · 반영 <b>${h.questions.applied}</b></div>
          <div class="tiny muted" style="margin-top:6px">자료에 없는 것은 질의응답에서 [전임자에게 묻기]로 넣거나 질문함에 직접 적습니다.</div></div>
      </div>
      ${acks?.sections?.length ? ackCard(acks) : ""}`);
    bind();
  }

  function ackCard(acks) {
    const done = acks.sections.filter((s) => s.acked_by).length;
    return html`<div class="card" style="margin-top:16px">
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
