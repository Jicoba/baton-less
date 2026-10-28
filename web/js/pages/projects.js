// 프로젝트 목록 · 새 프로젝트
import { api } from "../api.js";
import { $, fmtDate, fmtNum, html, modal, mount, toast } from "../ui.js";

export async function render(main) {
  const projects = await api.get("/projects");
  const demo = projects.find((p) => p.is_demo && p.handover);
  mount(main, html`
    <div class="page-head">
      <div>
        <h1>프로젝트</h1>
        <p class="sub">전임자 업무 폴더 하나를 프로젝트 하나로 다룹니다. 폴더를 올리면 문서를 추출해 출처가 붙은 인수인계서 초안을 만듭니다.</p>
      </div>
      <div class="actions"><button class="btn primary" id="new-project">새 프로젝트</button></div>
    </div>
    <div class="notice" style="margin-bottom:16px">
      <b>진행 순서</b> — ① 자료 투입: 업무 폴더를 통째로 올리기 → ② 검색 → ③ 개인정보 검토 → ④ 인수인계서 초안(출처 연결)을 전임자가 검토·승인·게시
      · ⑤ 전임자 질문함(자료에 없는 것은 전임자에게) → 후임자는 ⑥ 업무 달력 · ⑦ 질의응답 · ⑧ 업무매뉴얼로 이어받기. AI 는 [AI 설정]에서 고릅니다(없어도 규칙으로 동작).
    </div>
    ${demo ? tour(demo) : ""}
    ${projects.length ? html`<div class="grid-3">${projects.map(card)}</div>`
      : html`<div class="card empty">아직 프로젝트가 없습니다. [새 프로젝트]를 눌러 시작하세요.</div>`}
  `);
  main.querySelectorAll("[data-pid]").forEach((el) => {
    const p = projects.find((x) => String(x.id) === el.dataset.pid);
    el.onclick = () => (location.hash = p?.handover ? `#/p/${p.id}/handover` : `#/p/${el.dataset.pid}`);  // 초안이 있으면 인수인계서부터
    el.onkeydown = (e) => { if (e.key === "Enter") el.click(); };
  });
  $("#new-project").onclick = () => createDialog();
}

// 데모를 처음 보는 사람을 위한 순서(눌러서 바로 그 화면으로)
function tour(p) {
  const steps = [
    [`/p/${p.id}/handover`, "인수인계서 초안", "섹션마다 항목과 출처 칩 — 칩을 누르면 원문 위치"],
    [`/p/${p.id}/handover`, "확인할 곳", "검증 필요·충돌·불확실·누락 표시를 모아 보기"],
    [`/p/${p.id}/handover`, "판 기록", "규칙 초안 v1 ↔ 이 PC 모델(AI) 초안 v2 비교"],
    [`/p/${p.id}/questions`, "전임자 질문함", "자료에 없는 것을 전임자에게 묻고 반영"],
    [`/p/${p.id}/home`, "후임자 홈", "30일 안 마감·현안·관계자 → 인수 확인"],
    [`/p/${p.id}/qa`, "질의응답", "답의 [E1] → 근거, 자료에 없으면 '없음'"],
  ];
  return html`<div class="card" style="margin-bottom:16px">
    <div class="card-head"><h2>데모 3분 둘러보기</h2><span class="tiny muted">합성 모의데이터 · 모델·키·GPU 없이</span></div>
    <div class="tour">${steps.map(([href, label, desc], i) => html`<a class="hit-pick" href="#${href}"><div class="small"><b>${i + 1}. ${label}</b></div>
      <div class="tiny muted">${desc}</div></a>`)}</div></div>`;
}

function card(p) {
  const s = p.stats;
  return html`
    <div class="card project-card" data-pid="${p.id}" tabindex="0" role="link">
      <div class="row">
        <span class="name">${p.name}</span>
        ${p.is_demo ? html`<span class="badge info">데모</span>` : ""}
        ${p.job ? html`<span class="badge info">처리 중</span>` : ""}
      </div>
      ${p.description ? html`<p class="muted small">${p.description}</p>` : ""}
      <div class="row small">
        <span>문서 <b>${fmtNum(s.documents)}</b></span><span class="faint">·</span>
        <span>청크 <b>${fmtNum(s.chunks)}</b></span><span class="faint">·</span>
        <span>벡터 <b>${fmtNum(s.vectors)}</b></span><span class="faint">·</span>
        <span>개인정보 <b>${fmtNum(s.pii)}</b>건</span>
      </div>
      <div class="tiny faint">만든 날 ${fmtDate(p.created_at)}</div>
    </div>`;
}

function createDialog() {
  modal("새 프로젝트", (body, close) => {
    mount(body, html`
      <form id="np-form" class="stack">
        <div class="field"><label for="np-name">이름</label>
          <input class="input" id="np-name" required maxlength="200" placeholder="예: 2026 디지털교육 업무 인수인계"></div>
        <div class="field"><label for="np-desc">설명(선택)</label>
          <textarea class="input" id="np-desc" rows="3" placeholder="부서·업무·전임자 등"></textarea></div>
        <div class="foot"><button type="button" class="btn" id="np-cancel">취소</button><button class="btn primary">만들기</button></div>
      </form>`);
    $("#np-cancel", body).onclick = close;
    $("#np-name", body).focus();
    $("#np-form", body).onsubmit = async (e) => {
      e.preventDefault();
      try {
        const p = await api.post("/projects", { name: $("#np-name", body).value, description: $("#np-desc", body).value });
        close();
        location.hash = `#/p/${p.id}`;
      } catch (err) {
        toast(err.message, true);
      }
    };
  });
}
