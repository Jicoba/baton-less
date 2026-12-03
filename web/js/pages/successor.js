// ⑥ 후임자 홈: 게시된 인수인계서로 지금 할 일을 한 화면에 — 인계일부터 30일 안 마감(D-day) · 이번 달·다음 달 할 일 ·
//   진행 중인 현안 · 먼저 인사할 관계자 · 전임자 질문함 · 섹션별 인수 확인(모두 확인하면 '인수 확인')
//   위쪽 숫자 칸 넷이 곧 탭이다 — 고른 묶음 하나만 보인다.
import { api } from "../api.js";
import { previewNotice, reviewer, setReviewer, showSource, sourceChips } from "../ai.js";
import { $, $$, drawer, fmtDate, html, icon, mount, toast, pageChip } from "../ui.js";

const FLAG = { conflict: ["warn", "충돌"], unverified: ["fail", "검증 필요"], uncertain: ["warn", "불확실"], memo_only: ["ready", "개인메모"] };

export async function render(main, { project, refreshNav, saved, keepView }) {
  const pid = project.id;
  let home = null;
  let tab = saved?.tab || "todo";  // 지금 보이는 묶음(다시 그려도 그대로 · 뒤로 오면 보던 묶음): todo | issues | people | acks
  keepView?.(() => ({ tab }));
  const all = [];

  async function load() {
    home = await api.get(`/projects/${pid}/successor`);
    draw();
  }

  const dday = (n) => (n === 0 ? "오늘" : n > 0 ? `D-${n}` : `${-n}일 지남`);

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
    const start = new Date(`${h.today}T00:00:00`);  // 30일 띠는 오늘부터
    const urgent = h.soon.filter((it) => it.d_day <= 7);
    const doneAcks = acks?.sections?.filter((x) => x.acked_by).length || 0;
    const tiles = [
      ["todo", "할 일", h.soon.length, "건", `${urgent.length ? `일주일 안 ${urgent.length}건` : "30일 안"}${h.overdue.length ? ` · 기한 지남 ${h.overdue.length}건` : ""}`],
      ["issues", "진행 중인 현안", h.issues.length, "건", "전임자에게 이어받을 일"],
      ["people", "먼저 인사할 관계자", h.contacts.length, "명", "연락망 섹션 기준"],
      ["acks", "인수 확인", doneAcks, `/${acks?.sections?.length || 0}`, acks?.acknowledged ? "인수 확인 완료" : "섹션을 읽고 확인합니다"],
    ];
    const pane = (k) => (tab === k ? "" : "hidden");
    mount(main, html`
      <div class="page-head">
        <div>${pageChip("home")}<div class="eyebrow">${info.task || project.name}${info.predecessor ? ` · 전임자 ${info.predecessor}` : ""}</div>
          <h1>후임자 홈</h1>
          <p class="sub">오늘(${h.today}) 기준으로 게시된 인수인계서에서 할 일을 모았습니다. ${h.has_date ? `인계일은 ${h.start} 입니다.` : "인계일은 아직 적혀 있지 않습니다."} 카드나 출처를 누르면 원문이 보입니다.</p>
          <a class="tiny" href="/p/${pid}/handover">전임자이신가요? 인수인계서 고치기 →</a></div>
        <div class="actions"><a class="btn" href="/api/projects/${pid}/calendar.ics" title="Outlook·구글·네이버 달력으로 가져오기" data-result="일정이 든 .ics 파일을 내려받습니다 — 열면 내 달력에 일정이 들어갑니다">${icon("calendar")}내 달력에 넣기</a>
          <a class="btn" href="/api/projects/${pid}/handover/contacts.xlsx" data-result="관계자 이름 · 역할 · 연락처가 정리된 엑셀 파일을 내려받습니다">연락망(엑셀)</a>
          <a class="btn" href="/p/${pid}/qa">질의응답</a><a class="btn" href="/p/${pid}/manual">업무매뉴얼</a></div>
      </div>
      ${previewNotice({ ...project, handover: h.published ? { published_version: 1 } : project.handover })}
      ${acks?.acknowledged ? html`<div class="next-step"><div><b>인수 확인을 마쳤습니다</b><span class="muted"> — ${acks.acknowledged_by} · ${acks.acknowledged_at}. 이제 완료 보고를 올리세요.</span></div>
        <a class="btn primary" href="/api/projects/${pid}/handover/report?format=hwpx" data-result="섹션별 인수 확인 결과가 든 완료 보고 한글 파일(.hwpx)을 내려받습니다">완료 보고 내려받기(한글)</a></div>` : ""}
      <div class="stats su-tabs" id="su-tabs" role="group" aria-label="후임자 홈 보기">
        ${tiles.map(([k, label, n, unit, detail]) => html`<button type="button" class="stat su-tab ${tab === k ? "on" : ""}" data-tab="${k}" aria-pressed="${tab === k ? "true" : "false"}">
          <span class="label">${label}</span><span class="value">${n}<small>${unit}</small></span><span class="detail">${detail}</span></button>`)}
      </div>
      <div class="su-panel" data-pane="todo" ${pane("todo")}><div class="bento home-bento">
        ${h.overdue.length ? html`<section class="card ${h.soon.length ? "span-5" : "span-12"} tile-danger"><div class="card-head"><h2>기한이 지난 일</h2><span class="flag fail">${h.overdue.length}건</span>
          <span class="right count">처리됐는지 확인하세요</span></div>
          <ul class="cal-list scroll-list">${h.overdue.map((it) => row(it, `${it.days}일 전`))}</ul></section>` : ""}
        ${h.soon.length ? html`<section class="card ${h.overdue.length ? "span-7" : "span-12"}">
          <div class="card-head"><h2>앞으로 30일</h2><span class="right count">오늘 → ${addDays(start, 30)}</span></div>
          ${timeline(h.soon, start)}
          <div class="dday-row" style="margin-top:14px">${h.soon.slice(0, 6).map((it) => {
            const i = put(it);
            return html`<button type="button" class="dday ${it.d_day <= 7 ? "urgent" : ""}" data-item="${i}">
              <span class="big">${dday(it.d_day)}</span><span class="when">${it.date.slice(5).replace("-", "월 ")}일${it.deadline ? " · 마감" : ""}</span>
              <span class="what">${it.text}</span>
              ${(it.flags || []).filter((f) => FLAG[f]).length ? html`<span class="row">${it.flags.filter((f) => FLAG[f]).map((f) => html`<span class="flag ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}</span>` : ""}
            </button>`;
          })}</div>
        </section>` : ""}
        ${h.months.map((m, k) => html`<section class="card span-4"><div class="card-head"><h2>${m.month}월</h2><span class="badge ${k === 0 ? "dark" : "outline"}">${k === 0 ? "이번 달" : "다음 달"}</span>
            <span class="right count">${m.items.length}건</span><a class="btn ghost sm" href="/p/${pid}/calendar">달력 →</a></div>
          ${m.items.length ? html`<ul class="cal-list scroll-list">${m.items.map((it) => row(it, it.display?.replace(/^.*?월\s*/, "") || "중"))}</ul>` : html`<div class="small muted">자료에 적힌 일정이 없습니다.</div>`}</section>`)}
        <section class="card span-4"><div class="card-head"><h2>전임자 질문함</h2><a class="right btn ghost sm" href="/p/${pid}/questions">열기 →</a></div>
          <div class="grid-3" style="gap:8px">${[["답 기다림", h.questions.open], ["답함", h.questions.answered], ["반영", h.questions.applied]].map(([l, n]) => html`
            <div class="ho-metric" style="display:grid;gap:2px"><b>${n}</b><span>${l}</span></div>`)}</div>
          <div class="tiny muted" style="margin-top:10px">자료에 없는 것은 질의응답에서 [전임자에게 묻기]로 넣거나 질문함에 직접 적습니다. 같은 PC·같은 망이 아니면 전임자에게 따로 전해 주세요.</div></section>
      </div></div>
      <div class="su-panel" data-pane="issues" ${pane("issues")}>
        <section class="card"><div class="card-head"><h2>진행 중인 현안</h2><span class="right count">${h.issues.length}건</span></div>
          ${h.issues.length ? html`<div class="issue-list su-issues">${h.issues.map((it) => html`<div class="issue">${it.text}
            ${(it.flags || []).filter((f) => FLAG[f]).map((f) => html` <span class="flag ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}
            <div class="srcs" style="margin-top:8px" data-entry="${put(it)}">${sourceChips(it.citations, 2)}</div></div>`)}</div>`
            : html`<div class="small muted">현안이 없습니다.</div>`}</section>
      </div>
      <div class="su-panel" data-pane="people" ${pane("people")}>
        <section class="card"><div class="card-head"><h2>먼저 인사할 관계자</h2><span class="right count">${h.contacts.length}명</span></div>
          ${h.contacts.length ? html`<div class="person-grid">${h.contacts.map(person)}</div>` : html`<div class="small muted">연락망이 없습니다.</div>`}</section>
      </div>
      <div class="su-panel" data-pane="acks" ${pane("acks")}>
        ${acks?.sections?.length ? ackCard(acks) : html`<div class="card empty">인수 확인할 섹션이 아직 없습니다. 전임자가 인수인계서를 게시하면 여기서 섹션별로 읽고 확인합니다.</div>`}
      </div>`);
    bind();
  }

  // 30일 띠: 날마다 점(마감은 검은 점), 누르면 그 일
  function timeline(list, start) {
    const pos = (it) => Math.max(0, Math.min(30, Math.round((new Date(`${it.date}T00:00:00`) - start) / 86400000)));
    return html`<div class="timeline" role="img" aria-label="앞으로 30일 일정 ${list.length}건">${list.map((it) => html`
        <button type="button" class="tl-dot ${it.deadline ? "deadline" : ""}" style="grid-column:${pos(it) + 1}" data-item="${put(it)}" title="${it.date} ${it.text}"></button>`)}</div>
      <div class="tl-ticks"><span>오늘</span><span>+7일</span><span>+14일</span><span>+21일</span><span>+30일</span></div>`;
  }

  function person(it) {
    const d = it.data || {};
    const name = d.name || it.text.split(/[\s·,(]/)[0] || "?";
    const conflict = (it.flags || []).includes("conflict");  // 문서마다 번호가 다르면 모두 보인다
    const phone = conflict ? (d.phones || []).join(" / ") : (d.phones || [])[0] || "";
    const i = put(it);
    return html`<button type="button" class="person" data-item="${i}" style="border:0;text-align:left;cursor:pointer;font:inherit;color:inherit">
      <span class="avatar">${name.slice(0, 1)}</span>
      <span style="min-width:0"><div class="nm">${name}${d.title ? html` <span class="muted" style="font-weight:400">${d.title}</span>` : ""}</div>
        <div class="rl">${d.org || (d.name ? "" : it.text)}</div>${phone ? html`<div class="ph">${phone}</div>` : ""}${conflict ? html`<span class="flag warn">번호가 문서마다 다릅니다</span>` : ""}</span></button>`;
  }

  function put(it) { all.push(it); return all.length - 1; }
  function addDays(d, n) { const x = new Date(d); x.setDate(x.getDate() + n); return `${x.getMonth() + 1}월 ${x.getDate()}일`; }

  function detail(it) {
    drawer(it.date && it.d_day != null ? `${it.date.slice(5).replace("-", "월 ")}일 · ${dday(it.d_day)}` : it.data?.name || "항목", (body) => {
      mount(body, html`<div class="stack" style="gap:16px">
        <p style="font-size:16px;line-height:1.5">${it.text}</p>
        ${(it.flags || []).filter((f) => FLAG[f]).map((f) => html`<span class="flag ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}
        <div><div class="tiny faint" style="margin-bottom:8px">출처 — 눌러서 원문 보기</div><div class="srcs">${sourceChips(it.citations, 20)}</div></div></div>`);
      $$("[data-src]", body).forEach((chip) => (chip.onclick = () => showSource(pid, it.citations[Number(chip.dataset.src)], it.text)));
    });
  }

  // 인수 확인할 섹션을 읽기 전용으로(게시한 버전)
  function readSection(key) {
    const sec = home.sections.find((s) => s.key === key);
    if (!sec) return;
    drawer(sec.title, (body) => {
      mount(body, html`<div class="stack" style="gap:16px">${sec.items.length ? sec.items.map((it, i) => html`<div data-read="${i}">
        <div>${it.text}${(it.flags || []).filter((f) => FLAG[f]).map((f) => html` <span class="flag ${FLAG[f][0]}">${FLAG[f][1]}</span>`)}</div>
        <div class="srcs" style="margin-top:6px">${sourceChips(it.citations, 3)}</div></div>`) : html`<div class="small muted">이 섹션에는 내용이 없습니다.</div>`}</div>`);
      $$("[data-read]", body).forEach((box) => {
        const it = sec.items[Number(box.dataset.read)];
        $$("[data-src]", box).forEach((chip) => (chip.onclick = () => showSource(pid, it.citations[Number(chip.dataset.src)], it.text)));
        $$("[data-src-more]", box).forEach((chip) => (chip.onclick = () => showSource(pid, it.citations[3], it.text)));
      });
    });
  }

  function ackCard(acks) {
    const done = acks.sections.filter((s) => s.acked_by).length;
    return html`<div class="card" id="ack-card">
      <div class="card-head"><h2>인수 확인</h2>
        <span class="badge ${acks.acknowledged ? "ok" : done === acks.sections.length ? "info" : "muted"}">${acks.acknowledged ? "인수 확인 완료" : `${done}/${acks.sections.length} 섹션 확인`}</span>
        <div class="right row"><label class="small muted" for="ack-name">후임자</label>
          <input class="input" id="ack-name" value="${home.info?.successor || reviewer()}" placeholder="이름" style="width:120px;height:32px"></div></div>
      <div class="tiny muted" style="margin-bottom:8px">게시한 버전 v${acks.version_no} 의 섹션을 [읽기]로 읽고 체크합니다('읽고 넘겨받았다'는 표시). 다 체크하면 [인수 확인 완료]를 누르세요.</div>
      <div class="ack-grid">${acks.sections.map((s) => html`<div class="row" style="gap:6px;flex-wrap:nowrap"><label class="check small" style="flex:1;min-width:0"><input type="checkbox" data-ack="${s.key}" ${s.acked_by ? "checked" : ""} ${acks.acknowledged ? "disabled" : ""}>
        ${s.title} <span class="faint">(${s.items})</span>${s.acked_by ? html` <span class="tiny faint">${s.acked_by} · ${fmtDate(s.acked_at)}</span>` : ""}</label><button type="button" class="btn ghost sm" data-read-sec="${s.key}">읽기</button></div>`)}</div>
      ${acks.acknowledged ? "" : html`<div class="row" style="margin-top:10px"><span class="spacer"></span>
        <button class="btn primary sm" id="ack-done" ${done === acks.sections.length ? "" : "disabled"}>인수 확인 완료</button></div>`}
    </div>`;
  }

  function bind() {
    // 묶음을 바꿀 때는 다시 그리지 않고 보이기만 바꾼다(적던 후임자 이름이 남는다)
    $$("#su-tabs button").forEach((b) => (b.onclick = () => {
      tab = b.dataset.tab;
      $$("#su-tabs button").forEach((x) => {
        x.classList.toggle("on", x === b);
        x.setAttribute("aria-pressed", x === b ? "true" : "false");
      });
      $$(".su-panel", main).forEach((p) => (p.hidden = p.dataset.pane !== tab));
    }));
    $$("[data-item]", main).forEach((b) => (b.onclick = () => detail(all[Number(b.dataset.item)])));
    $$("[data-entry]", main).forEach((box) => {
      const it = all[Number(box.dataset.entry)];
      $$("[data-src]", box).forEach((chip) => (chip.onclick = () => showSource(pid, it.citations[Number(chip.dataset.src)], it.text)));
      $$("[data-src-more]", box).forEach((chip) => (chip.onclick = () => showSource(pid, it.citations[2], it.text)));
    });
    $$("[data-read-sec]", main).forEach((b) => (b.onclick = () => readSection(b.dataset.readSec)));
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
      if (!confirm("모든 섹션을 확인했습니다. 인수 확인을 마칠까요? (인수인계서 버전 기록에 남습니다)")) return;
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
