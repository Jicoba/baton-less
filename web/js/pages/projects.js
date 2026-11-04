// 프로젝트 목록 · 새 프로젝트
import { api } from "../api.js";
import { capabilities } from "../ai.js";
import { $, fmtDate, fmtNum, html, icon, modal, mount, stepper, toast } from "../ui.js";

const STAGES = [["none", "자료"], ["draft", "초안"], ["approved", "승인"], ["published", "게시"], ["acknowledged", "인수 확인"]];

export async function render(main) {
  const projects = await api.get("/projects");  // AI 확인(서버 응답 기다림)은 목록을 그린 뒤에 채운다
  const demo = projects.find((p) => p.is_demo && p.handover);
  mount(main, html`
    <section class="tile dark hero-tile" style="margin-bottom:24px">
      <div>
        <div class="small muted" style="margin-bottom:10px">2026 공공 AI 대전환 챌린지 · 업무바통(인수인계)</div>
        <h1>인수인계, 출처와 함께.</h1>
        <p class="lead muted">전임자의 업무 폴더를 통째로 올리면 모든 항목에 출처가 붙은 인수인계서 초안이 나옵니다.
          전임자가 확인·승인하고, 후임자는 달력·질의응답·매뉴얼로 이어받습니다.</p>
        <div class="hero-actions">
          <button class="btn primary lg" id="new-project">새 프로젝트</button>
          ${demo ? html`<a class="btn lg" style="background:#333336;color:#fff" href="#/p/${demo.id}/handover">데모 인수인계서 보기</a>` : ""}
        </div>
      </div>
      <div class="stack" style="gap:10px">
        ${[["doc", "폴더째 투입", "한글·PDF·엑셀·워드·메일 — HWP 는 HWPX 로 바꿔 처리"], ["check", "항목마다 출처", "누르면 원문 위치로, 근거에 없는 값은 '검증 필요'"],
           ["shield", "개인정보 보호", "14종 탐지·비식별, 외부 AI 로는 가명으로만"]].map(capTile)}
        <div id="ai-cap">${capTile(aiTile(null))}</div>
      </div>
    </section>
    ${demo ? tour(demo) : ""}
    <div class="row" style="align-items:baseline"><h2 class="section-title">프로젝트</h2><span class="spacer"></span>
      <button class="btn sm" id="import-pkg" title="전임자 PC 에서 내보낸 프로젝트 꾸러미(.baton.zip) — 원본·인수인계서(판 기록)·질의응답·질문함을 그대로 가져옵니다">다른 PC 에서 가져오기</button>
      <input type="file" id="import-file" accept=".zip" hidden></div>
    <div id="import-job"></div>
    <div class="project-grid">${projects.map(card)}
      <button class="card new-card" id="new-project2"><span class="plus">+</span><b>새 프로젝트</b><span class="small muted">업무 폴더 하나 = 프로젝트 하나</span></button></div>
  `);
  main.querySelectorAll("[data-pid]").forEach((el) => {
    const p = projects.find((x) => String(x.id) === el.dataset.pid);
    el.onclick = () => (location.hash = p?.handover ? `#/p/${p.id}/handover` : `#/p/${el.dataset.pid}`);  // 초안이 있으면 인수인계서부터
    el.onkeydown = (e) => { if (e.key === "Enter") el.click(); };
  });
  $("#new-project").onclick = () => createDialog();
  $("#new-project2").onclick = () => createDialog();
  // 프로젝트 꾸러미(.baton.zip) 가져오기 → 새 프로젝트. 검색 모델이 다르면 자료 화면에서 벡터 계산이 이어진다
  $("#import-pkg").onclick = () => $("#import-file").click();
  $("#import-file").onchange = async (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    const form = new FormData();
    form.append("file", file, file.name);
    const box = $("#import-job");
    try {
      mount(box, html`<div class="notice small" style="margin-bottom:16px">'${file.name}' 가져오는 중…</div>`);
      const r = await api.upload("/projects/import-package", form, (p) => mount(box, html`<div class="notice small" style="margin-bottom:16px">'${file.name}' 올리는 중 ${Math.round(p * 100)}%</div>`));
      const s = r.summary;
      toast(`'${r.project.name}' — 문서 ${s.documents}개 · 개인정보 ${s.pii}건${s.needs_embedding ? " · 검색 벡터는 이 PC 모델로 다시 계산합니다" : ""}`);
      location.hash = r.project.handover ? `#/p/${r.project.id}/handover` : `#/p/${r.project.id}`;
    } catch (err) {
      mount(box, "");
      toast(err.message, true);
    }
  };
  capabilities().then((caps) => { const box = $("#ai-cap"); if (box) mount(box, capTile(aiTile(caps))); }).catch(() => {});
}

const capTile = ([ic, t, d]) => html`<div class="cap-tile">${icon(ic)}<div><b>${t}</b><span>${d}</span></div></div>`;
const aiTile = (caps) => (caps?.any ? ["spark", "AI 연결됨", "외부 LLM API · LLM 서버 중 고른 AI"]
  : ["lock", "AI 없이도 동작", "규칙 기능은 그대로 — AI 기능은 연결하면 열립니다"]);

// 데모를 처음 보는 사람을 위한 순서(눌러서 바로 그 화면으로)
function tour(p) {
  const steps = [
    [`/p/${p.id}/handover`, "인수인계서 초안", "섹션마다 항목과 출처 — 칩을 누르면 원문 위치"],
    [`/p/${p.id}/calendar`, "업무 달력", "시기별 할 일을 월 격자·연간 보기로"],
    [`/p/${p.id}/home`, "후임자 홈", "30일 안 마감 D-day · 현안 · 관계자"],
    [`/p/${p.id}/questions`, "전임자 질문함", "자료에 없는 것을 전임자에게 묻고 반영"],
    [`/p/${p.id}/qa`, "질의응답", "답의 [E1] → 근거, 자료에 없으면 '없음'"],
    [`/p/${p.id}/lab`, "기능 시험실", "규칙 · LLM 서버 · 외부 API 비교"],
  ];
  return html`<section class="tile light" style="padding:32px;margin-bottom:8px">
    <div class="row" style="margin-bottom:18px"><h2>데모 3분 둘러보기</h2><span class="small muted">합성 모의데이터 · 모델·키·GPU 없이도</span></div>
    <div class="tour">${steps.map(([href, label, desc], i) => html`<a href="#${href}"><span class="n">${i + 1}</span><span><b>${label}</b><div class="d">${desc}</div></span></a>`)}</div></section>`;
}

function stageOf(p) {
  const st = p.handover?.status;
  if (!st) return "none";
  return st === "in_review" ? "draft" : st;
}

function card(p) {
  const s = p.stats;
  return html`
    <div class="card project-card" data-pid="${p.id}" tabindex="0" role="link" aria-label="${p.name} 열기">
      <div class="row">${p.is_demo ? html`<span class="badge dark">데모</span>` : ""}${p.job ? html`<span class="badge info">처리 중</span>` : ""}
        ${p.questions_open ? html`<span class="badge warn">질문 ${p.questions_open}</span>` : ""}
        <span class="spacer"></span><span class="tiny faint">${fmtDate(p.created_at).slice(0, 10)}</span></div>
      <div class="name">${p.name}</div>
      ${p.description ? html`<p class="small muted" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${p.description}</p>` : ""}
      <div class="facts"><div>문서<b>${fmtNum(s.documents)}</b></div><div>검색 단위<b>${fmtNum(s.chunks)}</b></div><div>개인정보<b>${fmtNum(s.pii)}</b></div></div>
      ${stepper(STAGES, stageOf(p), { compact: true })}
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
