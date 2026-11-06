// 오른쪽 정보 패널: 이 프로젝트의 인수인계가 어디까지 왔고 다음에 무엇을 할지. 프로젝트 정보(GET /projects/{id})만 읽는다.
import { fmtNum, html, icon, mount, stepper } from "./ui.js";

const STEPS = [["docs", "자료 올리기"], ["draft", "초안 만들기"], ["approved", "검토·승인"], ["published", "후임자에게 게시"], ["acknowledged", "인수 확인"]];

/** 지금 단계: 끝낸 단계 다음 */
function currentStep(p) {
  const st = p.handover?.status;
  if (st === "acknowledged") return null; // 모두 끝남
  if (st === "published") return "acknowledged";
  if (st === "approved") return "published";
  if (st === "draft" || st === "in_review") return "approved";
  return p.stats.done ? "draft" : "docs";
}

export function nextAction(p) {
  const base = `#/p/${p.id}`;
  const s = p.stats;
  const st = p.handover?.status;
  if (p.job) return { title: "자료를 처리하는 중입니다", desc: "끝나면 다음 할 일을 알려 드립니다.", href: base, label: "진행 보기" };
  if (!s.documents) return { title: "업무 폴더를 올리세요", desc: "폴더째 올리면 한글·PDF·엑셀·메일을 함께 읽습니다.", href: base, label: "자료 올리기" };
  if (!s.done) return { title: "자료 처리를 시작하세요", desc: "올린 파일을 읽어야 초안을 만들 수 있습니다.", href: base, label: "자료 화면으로" };
  if (!st) return { title: "인수인계서 초안을 만드세요", desc: `문서 ${fmtNum(s.done)}개를 읽었습니다. 초안은 AI 없이 몇 초면 됩니다.`, href: `${base}/handover`, label: "인수인계서로" };
  if (st === "draft" || st === "in_review") {
    return p.questions_open
      ? { title: "검토하고 승인하세요", desc: `답을 기다리는 질문이 ${fmtNum(p.questions_open)}개 있습니다. 답하면 인수인계서에 반영됩니다.`, href: `${base}/questions`, label: "질문함 열기", more: [`${base}/handover`, "인수인계서"] }
      : { title: "검토하고 승인하세요", desc: "항목의 출처를 눌러 확인하고 고친 뒤 승인합니다.", href: `${base}/handover`, label: "인수인계서로" };
  }
  if (st === "approved") return { title: "후임자에게 게시하세요", desc: "게시한 판을 후임자가 읽고 인수 확인합니다.", href: `${base}/handover`, label: "인수인계서로" };
  if (st === "published") return { title: "후임자의 인수 확인 차례입니다", desc: "기한 지난 일과 30일 안 할 일부터 살펴봅니다.", href: `${base}/home`, label: "후임자 홈" };
  return { title: "인수인계를 마쳤습니다", desc: "후임자 홈에서 완료 보고를 받을 수 있습니다.", href: `${base}/home`, label: "후임자 홈" };
}

export function renderRail(box, p) {
  const now = currentStep(p);
  const act = nextAction(p);
  const s = p.stats;
  const h = p.handover;
  mount(box, html`<div class="rail-in">
    <h2 class="rail-title">인수인계 현황</h2>
    ${stepper(STEPS, now, { compact: true, vertical: true, complete: now === null })}
    <section class="rail-next">
      <b>${act.title}</b>
      <p>${act.desc}</p>
      <div class="row">
        <a class="btn sm primary" href="${act.href}">${act.label}</a>
        ${act.more ? html`<a class="btn sm" href="${act.more[0]}">${act.more[1]}</a>` : ""}
      </div>
    </section>
    <div class="rail-bento">
      <a href="#/p/${p.id}"><b>${fmtNum(s.done)}</b><span>읽은 문서</span></a>
      <a href="#/p/${p.id}/pii"><b>${fmtNum(s.pii)}</b><span>개인정보</span></a>
      <a href="#/p/${p.id}/questions"><b>${fmtNum(p.questions_open || 0)}</b><span>답 기다리는 질문</span></a>
      <a href="#/p/${p.id}/handover"><b>${h ? `${fmtNum(h.version_no)}판` : "없음"}</b><span>인수인계서</span></a>
    </div>
    <section class="rail-links">
      <h3>자료 탐색</h3>
      <a href="#/p/${p.id}/search">${icon("search")}<span>검색 — 뜻과 낱말로 찾기</span></a>
      <a href="#/p/${p.id}/brain">${icon("graph")}<span>Brain — 연결 따라가기</span></a>
    </section>
  </div>`);
}
