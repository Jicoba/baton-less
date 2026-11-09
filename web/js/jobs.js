// 작업 현황: 서버에서 도는 작업(자료 처리·초안·매뉴얼·질의응답·요약 등)을 한곳에서 지켜본다.
// 작업은 화면을 떠나도 서버에서 계속 돈다. 화면은 다시 열 때 activeOf() 로 진행 중인 작업을 찾아 이어 보여 주고,
// 도우미(assistant.js)는 목록 전체와 끝난 알림을 보여 준다. 어느 화면이든 작업을 시작하면 api.js 가 JOB_STARTED 를 알린다.
import { api, JOB_STARTED } from "./api.js";

export { JOB_STARTED };
export const JOBS_EVENT = "baton:jobs";      // 목록이 바뀜(detail: 작업 목록)
export const JOB_ENDED = "baton:job-ended";  // 지켜보던 작업이 끝남(detail: 작업)

const ACTIVE = new Set(["queued", "running"]);
export const isActive = (j) => ACTIVE.has(j?.status);

const base = (j) => `/p/${j.project_id}`;
// 작업 종류 → [이름, 결과를 볼 화면 주소]
const KINDS = {
  ingest: ["자료 처리", (j) => base(j)],
  handover: ["인수인계서 초안", (j) => `${base(j)}/handover`],
  review: ["초안 검토", (j) => `${base(j)}/handover?review=${j.id}`],
  manual: ["업무매뉴얼", (j) => `${base(j)}/manual${j.version_no ? `?v=${j.version_no}` : ""}`],
  qa: ["질의응답", (j) => `${base(j)}/qa`],
  classify: ["AI 분류", (j) => base(j)],
  summary: ["문서 요약", (j) => (j.meta?.document_id ? `${base(j)}/doc/${j.meta.document_id}` : base(j))],
  lab: ["기능 시험", (j) => `${base(j)}/lab?job=${j.id}`],
  embed: ["검색 준비", () => null],
  llm_download: ["모델 내려받기", () => "/settings"],
};

/** 작업 이름(무엇을 하는지까지): '질의응답 · 강사료 단가는?' */
export function jobTitle(j) {
  const name = KINDS[j.kind]?.[0] || j.kind;
  const m = j.meta || {};
  const what = j.kind === "qa" ? m.question : j.kind === "summary" ? m.filename : j.kind === "lab" ? m.title : "";
  return what ? `${name} · ${what}` : name;
}

/** 결과를 볼 화면 주소(없으면 null). */
export function jobHref(j) {
  if (j.project_id == null && j.kind !== "llm_download") return null;
  return KINDS[j.kind]?.[1](j) || null;
}

let jobs = [];
let prepare = null;
let timer = null;
let started = false;
const watching = new Map();  // 이 탭에서 진행 중으로 본 작업(번호 → 마지막 모습) — 끝나면 JOB_ENDED 를 한 번 알린다

let loadedOnce = false;

export const list = () => jobs;
/** 서버에서 목록을 한 번이라도 받았는가. */
export const loaded = () => loadedOnce;
export const prepareState = () => prepare;
/** 이 프로젝트에서 진행 중인 그 종류의 작업(새것부터). */
export const activeOf = (pid, kind) => jobs.filter((j) => j.project_id === pid && j.kind === kind && isActive(j));

function emit(name, detail) { window.dispatchEvent(new CustomEvent(name, { detail })); }

/** 목록을 새로 받는다. 진행 중이면 자주, 아니면 드물게(다른 탭·같은 망의 다른 PC 에서 시작한 작업도 보인다). */
export async function refresh() {
  clearTimeout(timer);
  try {
    const r = await api.get("/jobs");
    jobs = r.jobs || [];
    prepare = r.prepare || null;
    loadedOnce = true;
    for (const j of jobs) {
      if (isActive(j)) watching.set(j.id, j);
      else if (watching.delete(j.id)) emit(JOB_ENDED, j);
    }
    // 지켜보던 작업이 목록에서 빠졌으면(끝난 작업 수 상한 · 프로젝트를 지움) 하나씩 확인해 끝을 알린다
    const shown = new Set(jobs.map((j) => j.id));
    for (const [id, last] of watching) {
      if (shown.has(id)) continue;
      api.get(`/jobs/${id}`).then((j) => { if (!isActive(j) && watching.delete(id)) emit(JOB_ENDED, j); })
        .catch((err) => {
          if (err.status === 404 && watching.delete(id)) emit(JOB_ENDED, { ...last, status: "failed", message: "작업 기록이 없습니다(프로젝트를 지웠을 수 있음)." });
        });
    }
    emit(JOBS_EVENT, jobs);
  } catch { /* 연결이 잠깐 끊겨도 다음에 다시 본다 */ }
  const busy = jobs.some(isActive) || prepare?.running;
  timer = setTimeout(refresh, document.hidden ? 30000 : busy ? 1500 : 20000);
}

/** 화면이 막 찾은 작업 목록(필요할 때 바로 새로 받는다 — 예: 화면을 다시 열 때). */
export async function fresh() {
  await refresh();
  return jobs;
}

/** 끝난 작업을 작업 현황에서 지운다(목록에서만 — 결과 화면은 그대로 열린다). */
export async function hide(ids) {
  const gone = new Set(ids);
  jobs = jobs.filter((j) => isActive(j) || !gone.has(j.id));  // 바로 빠지게(서버가 확인하면 목록을 다시 받는다)
  emit(JOBS_EVENT, jobs);
  try {
    await api.post("/jobs/hide", { ids });
  } finally {
    refresh();
  }
}

/** 앱이 접근 확인을 마친 뒤 한 번 부른다(그 전에는 401 로 접근 코드 화면을 다시 띄우게 된다). */
export function startWatching() {
  if (started) return;
  started = true;
  window.addEventListener(JOB_STARTED, (e) => {
    const j = e.detail;
    if (!j?.id) return;
    watching.set(j.id, j);
    if (!jobs.some((x) => x.id === j.id)) jobs = [j, ...jobs];
    emit(JOBS_EVENT, jobs);
    clearTimeout(timer);
    timer = setTimeout(refresh, 400);
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  refresh();
}
