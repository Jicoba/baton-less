// 프로젝트 목록 · 새 프로젝트
import { api } from "../api.js";
import { capabilities } from "../ai.js";
import { nextAction } from "../rail.js";
import { $, fmtDate, fmtNum, html, icon, modal, mount, toast } from "../ui.js";
import { go } from "../nav.js";

const STAGES = [["none", "자료"], ["draft", "초안"], ["approved", "승인"], ["published", "게시"], ["acknowledged", "인수 확인"]];

export async function render(main) {
  const projects = await api.get("/projects");  // AI 확인(서버 응답 기다림)은 목록을 그린 뒤에 채운다
  const demo = projects.find((p) => p.is_demo && p.handover);
  mount(main, html`
    <section class="bento" style="margin-bottom:24px">
      <div class="tile dark span-8 hero-card">
        <div class="small muted">업무 인수인계 도우미</div>
        <h1>인수인계, 출처와 함께.</h1>
        <p class="lead muted">전임자의 업무 폴더를 통째로 올리면 모든 항목에 출처가 붙은 인수인계서 초안이 나옵니다.
          전임자가 확인·승인하고, 후임자는 달력·질의응답·매뉴얼로 이어받습니다.</p>
        <div class="hero-actions">
          <button class="btn primary lg" id="new-project" data-result="이름을 정하는 창이 열리고, 만들면 업무 폴더를 올리는 [자료] 화면으로 갑니다">새 프로젝트</button>
          <button class="btn lg on-tile" id="open-pkg" data-result="받은 .baton.zip 을 고르면 원본 · 인수인계서 · 질의응답이 든 프로젝트로 열립니다">전임자에게 받은 파일 열기</button>
          ${demo ? html`<a class="btn lg on-tile" href="/p/${demo.id}/handover">데모 인수인계서 보기</a>` : ""}
        </div>
      </div>
      <div class="card span-4 cap-card">
        ${[["doc", "폴더째 투입", "한글·PDF·엑셀·워드·메일 — HWP 는 HWPX 로 바꿔 처리"], ["check", "항목마다 출처", "누르면 원문 위치로, 근거에 없는 값은 '검증 필요'"],
           ["shield", "개인정보 보호", "15종 탐지·비식별, 외부 AI 로는 가명으로만"]].map(capTile)}
        <div id="ai-cap">${capTile(aiTile(null))}</div>
      </div>
    </section>
    <div class="row" style="align-items:baseline"><h2 class="section-title">프로젝트</h2><span class="small muted">업무 폴더 하나 = 프로젝트 하나</span><span class="spacer"></span>
      <button class="btn sm" id="import-pkg" title="받은 파일 이름이 .baton.zip 으로 끝나면 이 버튼입니다 — 원본·인수인계서(버전 기록)·질의응답·질문함을 그대로 가져옵니다">전임자에게 받은 파일 열기</button>
      <input type="file" id="import-file" accept=".zip" hidden></div>
    <div id="import-job"></div>
    <div class="home-split">
      <div class="project-grid" style="margin-bottom:24px">${projects.map(card)}
        <button class="card new-card" id="new-project2"><span class="plus">+</span><b>새 프로젝트</b><span class="small muted">업무 폴더 하나 = 프로젝트 하나</span></button></div>
      ${roles()}
    </div>
    ${demo ? tour(demo) : ""}
    <p class="tiny faint" style="margin-top:20px">본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.</p>
  `);
  main.querySelectorAll("[data-pid]").forEach((el) => {
    const p = projects.find((x) => String(x.id) === el.dataset.pid);
    el.onclick = () => go(p?.handover?.published_version ? `/p/${p.id}/home` : p?.handover ? `/p/${p.id}/handover` : `/p/${el.dataset.pid}`);  // 게시했으면 후임자 홈, 초안이 있으면 인수인계서부터
    el.onkeydown = (e) => { if (e.key === "Enter" && e.target === el) el.click(); };
  });
  // 카드의 휴지통: 카드를 여는 클릭과 나눈다. 처리 중인 작업이 있으면 서버가 409 로 알려 준다
  main.querySelectorAll("[data-del]").forEach((b) => {
    b.onclick = async (e) => {
      e.stopPropagation();
      const p = projects.find((x) => String(x.id) === b.dataset.del);
      if (!p || !confirm(`'${p.name}' 프로젝트와 올린 자료·인수인계서·질의응답 기록을 모두 지웁니다. 되돌릴 수 없습니다. 계속할까요?`)) return;
      try {
        await api.del(`/projects/${p.id}`);
        toast(`'${p.name}' 프로젝트를 지웠습니다.`);
        await render(main);
      } catch (err) { toast(err.message, true); }
    };
  });
  $("#new-project").onclick = () => createDialog();
  $("#new-project2").onclick = () => createDialog();
  $("#role-new").onclick = () => createDialog();
  // 옮기기 파일(.baton.zip) 열기 → 새 프로젝트. 검색 모델이 다르면 자료 화면에서 검색 준비가 이어진다
  for (const id of ["#import-pkg", "#open-pkg", "#role-open"]) $(id).onclick = () => $("#import-file").click();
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
      const published = r.project.handover?.published_version;
      toast(`가져왔습니다 — 문서 ${s.documents}개${s.needs_embedding ? " · 검색 준비를 이 PC 에서 다시 합니다" : ""}`);
      go(published ? `/p/${r.project.id}/home` : r.project.handover ? `/p/${r.project.id}/handover` : `/p/${r.project.id}`);
    } catch (err) {
      mount(box, "");
      toast(err.message, true);
    }
  };
  capabilities().then((caps) => { const box = $("#ai-cap"); if (box) mount(box, capTile(aiTile(caps))); }).catch(() => {});
}

const capTile = ([ic, t, d]) => html`<div class="cap-row"><span class="cap-ico">${icon(ic)}</span><div><b>${t}</b><span>${d}</span></div></div>`;
const aiTile = (caps) => (caps?.any ? ["spark", "AI 연결됨", "이 PC 또는 LLM 서버에서 도는 오픈모델"]
  : ["lock", "AI 없이도 동작", "초안·검색·달력은 그대로 — AI 기능은 연결하면 열립니다"]);

// 처음 받은 사람에게: 전임자·후임자가 각각 무엇을 하는지
const steps = (list) => html`<ol class="small" style="margin:0 0 14px;padding-left:20px;display:grid;gap:6px">${list.map((x) => html`<li>${x}</li>`)}</ol>`;
function roles() {
  return html`<section class="grid-2" style="margin-bottom:24px">
    <div class="card"><div class="card-head"><h2>넘겨주는 분(전임자)</h2></div>
      ${steps(["[새 프로젝트]에 이름을 적고 업무 폴더를 올립니다", "[개인정보]에서 잘못 찾은 값이 있는지 살펴봅니다", "[인수인계서]에서 초안을 만들고 출처를 눌러 확인·수정합니다",
        "[질문함]에서 자료에 없는 내용을 답합니다", "승인하고 후임자에게 게시한 뒤, 안내에 따라 넘겨 줍니다"])}
      <button class="btn primary" id="role-new">새 프로젝트로 시작</button></div>
    <div class="card"><div class="card-head"><h2>이어받는 분(후임자)</h2></div>
      ${steps(["받은 파일(.baton.zip)을 열거나, 같은 PC 면 프로젝트를 엽니다", "[후임자 홈]에서 기한 지난 일과 30일 안 할 일을 봅니다", "[내 달력에 넣기]·[연락망(엑셀)]을 받아 둡니다",
        "모르는 것은 [질의응답]으로 찾고, 없으면 전임자에게 묻습니다", "섹션을 읽고 인수 확인을 마친 뒤 완료 보고를 올립니다"])}
      <div class="row" style="gap:12px"><button class="btn" id="role-open">받은 파일 열기</button><a class="small" href="/guide" target="_blank" rel="noopener">자세한 사용 안내 →</a></div></div>
  </section>`;
}

// 데모를 처음 보는 사람을 위한 순서(눌러서 바로 그 화면으로)
function tour(p) {
  const steps = [
    [`/p/${p.id}/handover`, "인수인계서 초안", "섹션마다 항목과 출처 — 칩을 누르면 원문 위치"],
    [`/p/${p.id}/calendar`, "업무 달력", "시기별 할 일을 월 격자·연간 보기로"],
    [`/p/${p.id}/home`, "후임자 홈", "30일 안 마감 D-day · 현안 · 관계자"],
    [`/p/${p.id}/questions`, "전임자 질문함", "자료에 없는 것을 전임자에게 묻고 반영"],
    [`/p/${p.id}/qa`, "질의응답", "답의 [E1] → 근거, 자료에 없으면 '없음'"],
    [`/p/${p.id}/lab`, "기능 시험실", "규칙 · 이 PC 모델 · LLM 서버 비교"],
  ];
  return html`<section class="tile light" style="margin-bottom:8px">
    <div class="row" style="margin-bottom:18px"><h2>데모 3분 둘러보기</h2><span class="small muted">합성 모의데이터 · 모델·키·GPU 없이도</span></div>
    <div class="tour">${steps.map(([href, label, desc], i) => html`<a href="${href}"><span class="n">${i + 1}</span><span><b>${label}</b><div class="d">${desc}</div></span></a>`)}</div></section>`;
}

function stageOf(p) {
  const st = p.handover?.status;
  if (!st) return "none";
  return st === "in_review" ? "draft" : st;
}

function card(p) {
  const s = p.stats;
  const stage = stageOf(p);
  const cur = stage === "acknowledged" ? STAGES.length : Math.max(0, STAGES.findIndex(([k]) => k === stage));
  const nowLabel = stage === "acknowledged" ? "인수 확인까지 마침" : STAGES[cur][1];
  return html`
    <div class="card project-card" data-pid="${p.id}" tabindex="0" role="link" aria-label="${p.name} 열기">
      <div class="row">${p.is_demo ? html`<span class="badge dark">데모</span>` : ""}${p.job ? html`<span class="badge info">처리 중</span>` : ""}
        ${p.questions_open ? html`<span class="badge warn">질문 ${p.questions_open}</span>` : ""}
        <span class="spacer"></span><span class="tiny faint">${fmtDate(p.created_at).slice(0, 10)}</span>
        <button type="button" class="icon-btn card-del" data-del="${p.id}" title="프로젝트 삭제" aria-label="${p.name} 삭제">${icon("trash")}</button></div>
      <div class="name">${p.name}</div>
      ${p.description ? html`<p class="small muted clamp-2">${p.description}</p>` : ""}
      <div class="facts"><div>문서<b>${fmtNum(s.documents)}</b></div><div>읽은 문서<b>${fmtNum(s.done)}</b></div><div>개인정보<b>${fmtNum(s.pii)}</b></div></div>
      <div class="project-progress">
        <div class="seg-progress" role="img" aria-label="진행 단계: ${nowLabel}">${STAGES.map(([, label], i) => html`<span class="${i < cur ? "done" : i === cur ? "now" : ""}" title="${label}"></span>`)}</div>
        <div class="next-line"><span class="flag ok">${nowLabel}</span><b>${nextAction(p).title}</b></div>
      </div>
    </div>`;
}

function createDialog() {
  modal("새 프로젝트", (body, close) => {
    mount(body, html`
      <form id="np-form" class="stack">
        <div class="small muted">전임자에게 파일을 받으셨다면 [취소] 후 [전임자에게 받은 파일 열기]를 누르세요.</div>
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
        go(`/p/${p.id}`);
      } catch (err) {
        toast(err.message, true);
      }
    };
  });
}
