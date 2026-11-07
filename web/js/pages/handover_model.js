// 인수인계서 화면의 계산(DOM 없음): 섹션 묶기 · 항목 글을 표·카드 값으로 풀기 · 달별 묶기. 시험은 tests/handover_check.mjs.
// 항목의 원문(it.text)은 그대로 두고 보여 주는 모양만 바꾼다 — 풀지 못하면 null 을 돌려 글 그대로 보이게 한다.

export const GROUP_ORDER = ["업무 파악", "챙길 일", "예산·계약", "사람·협업", "자료·시스템", "경험·기타", "직접 추가"];
const FALLBACK_GROUP = "경험·기타";

/** 섹션을 화면 묶음으로: [{ name, rows: [{ sec, si }] }] (si 는 원래 순서 — 항목 주소에 쓴다) */
export function groupSections(sections, info = {}) {
  const groups = new Map(GROUP_ORDER.map((g) => [g, []]));
  sections.forEach((sec, si) => {
    const name = info[sec.key]?.group || FALLBACK_GROUP;
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push({ sec, si });
  });
  return [...groups.entries()].filter(([, rows]) => rows.length).map(([name, rows]) => ({ name, rows }));
}

const toNumber = (v) => {
  const m = /-?\d[\d,]*(?:\.\d+)?/.exec(v || "");
  return m ? Number(m[0].replace(/,/g, "")) : null;
};

/** '강사료 — 예산(원) 18,000,000 · 집행(원) 7,200,000 · 잔액(원) 10,800,000 · 비고 …' → 값 칸. 풀지 못하면 null */
export function parseBudget(text) {
  const m = /^(.+?)\s+—\s+(.+)$/s.exec(text || "");
  if (!m) return null;
  const row = { name: m[1].trim(), budget: null, spent: null, rest: null, note: "" };
  const notes = [];
  for (const part of m[2].split(/\s+·\s+/)) {
    const sp = part.indexOf(" ");
    const key = sp < 0 ? part : part.slice(0, sp);
    const val = sp < 0 ? "" : part.slice(sp + 1);
    const num = /^[\d,.\s]+(?:원|천원|만원|백만원|억원)?$/.test(val) ? toNumber(val) : null;
    if (num !== null && /예산|배정|계획|사업비/.test(key)) row.budget = num;
    else if (num !== null && /집행|지출|사용/.test(key)) row.spent = num;
    else if (num !== null && /잔액|남은/.test(key)) row.rest = num;
    else notes.push(/비고|내용|설명/.test(key) ? val : part);
  }
  row.note = notes.filter(Boolean).join(" · ");
  return row.budget === null && row.spent === null ? null : row;
}

export const spendRate = (row) => (row?.budget && row.spent !== null ? row.spent / row.budget : null);  // 100% 를 넘으면 넘은 값 그대로

/** 합계 줄이 자료에 있을 때만 전체 집행률을 보인다(더해 쓰면 소계가 겹칠 수 있다) */
export function budgetTotal(rows) {
  return rows.find((r) => /^(합계|총계|총액|계|소계 합계)$/.test(r.name.replace(/\s/g, ""))) || null;
}

/** '업무명: 공무원 교육 운영 — 주요 추진 사항' → 굵은 머리말 + 본문. 머리말이 없으면 null */
export function leadOf(text) {
  const m = /^([^:：\n]{2,24})\s*[:：]\s*(.+)$/s.exec(text || "");
  if (!m || /\d{1,2}$/.test(m[1]) || m[2].startsWith("//")) return null;  // '시간 10:30' 같은 시각 · 'https://…' 주소는 머리말이 아니다
  return { lead: m[1].trim(), body: m[2].trim() };
}

const monthsOf = (d) => {
  const list = (d?.months || []).map(Number).filter(Boolean);
  return list.length ? list : [Number(d?.month) || 0];
};

/** 일정 항목을 달별로: [{ month(없으면 0), rows: [[항목, 원래 번호]] }]. 여러 달에 걸친 일(분기 보고)은 첫 달에만, expand 면 그 달마다 */
export function monthGroups(items, expand = false) {
  const groups = new Map();
  items.forEach(([it, ii]) => {
    const months = monthsOf(it.data);
    (expand ? months : months.slice(0, 1)).forEach((month) => {
      if (!groups.has(month)) groups.set(month, []);
      groups.get(month).push([it, ii]);
    });
  });
  return [...groups.entries()].sort(([a], [b]) => (a || 99) - (b || 99)).map(([month, rows]) => ({ month, rows }));
}

/** 날짜 칸에 보일 글: 큰 글자(일 · 16~27 · 말 · 중) + 작은 글자 */
export function dateTile(it) {
  const d = it.data || {};
  if (d.months?.length > 1) return { big: "여러 달", small: d.display || "" };
  if (!d.month) return d.recurrence && d.recurrence !== "once" ? { big: "↻", small: d.display || "수시" } : { big: "미정", small: "시기" };
  if (d.day && d.end_day) {
    const sameMonth = !d.end_month || d.end_month === d.month;
    return { big: sameMonth ? `${d.day}~${d.end_day}` : `${d.day}~`, small: sameMonth ? `${d.month}월` : `${d.month}월 → ${d.end_month}월 ${d.end_day}일` };
  }
  if (d.day) return { big: String(d.day), small: `${d.month}월` };
  return { big: d.part || "중", small: `${d.month}월` };
}

const ISSUE_RULES = [
  [/회신|대기|결정\s*(전|필요|예정)|승인\s*(전|필요)/, "wait", "답을 기다리는 일", "warn"],
  [/조치\s*필요|보완|수정\s*(필요|요청)|미완료|미처리|미제출|미정산|미확정/, "action", "조치할 일", "fail"],
  [/지연|차질|민원|우려|위험|누락|초과|부족/, "risk", "쟁점·위험", "fail"],
  [/확인\s*필요|검토\s*필요|확인\s*요망/, "check", "확인할 일", "warn"],
  [/진행\s*중|추진\s*중|검토\s*중|섭외\s*중|작성\s*중|준비\s*중/, "ongoing", "진행 중", "ready"],
  [/예정|계획/, "plan", "예정된 일", "muted"],
];
const ISSUE_ORDER = ["action", "wait", "risk", "check", "ongoing", "plan", "other"];
const ISSUE_BY_CATEGORY = { WAIT: "wait", ACTION: "action", RISK: "risk", CHECK: "check", ONGOING: "ongoing", PLAN: "plan" };

export function issueCategory(it) {
  const byData = ISSUE_BY_CATEGORY[it.data?.category];
  const rule = ISSUE_RULES.find(([, k]) => k === byData) || ISSUE_RULES.find(([rx]) => rx.test(it.text || ""));
  return rule ? { key: rule[1], label: rule[2], cls: rule[3] } : { key: "other", label: "그 밖의 현안", cls: "muted" };
}

/** 현안을 급한 묶음부터: [{ key, label, cls, rows }] */
export function issueGroups(items) {
  const groups = new Map();
  items.forEach(([it, ii]) => {
    const c = issueCategory(it);
    if (!groups.has(c.key)) groups.set(c.key, { ...c, rows: [] });
    groups.get(c.key).rows.push([it, ii]);
  });
  return [...groups.values()].sort((a, b) => ISSUE_ORDER.indexOf(a.key) - ISSUE_ORDER.indexOf(b.key));
}

/** '현재 상태: A → B' 를 지금 상태 · 다음 조치로 */
export function issueParts(text) {
  const clean = (text || "").replace(/^(?:현재\s*상태|할\s*일\(미완료\))\s*[:：]\s*/, "");  // 묶음 제목과 겹치는 머리말은 뺀다
  const at = clean.indexOf("→");
  if (at < 0) return { now: clean, next: "" };
  return { now: clean.slice(0, at).trim(), next: clean.slice(at + 1).replace(/^\s*다음\s*조치\s*[:：]?\s*/, "").trim() };
}

/** '제목 — 경로 (성격)' → { title, path } */
export function parseDocRow(it) {
  const m = /^(.+?)\s+—\s+(.+?)(?:\s+\([^()]*\))?$/s.exec(it.text || "");
  const path = it.data?.rel_path || m?.[2] || "";
  return { title: m?.[1] || it.text || "", path, ext: (path.split(".").pop() || "").toLowerCase(), kind: it.data?.kind || "unknown" };
}

/** '폴더 — 파일 3개 (pdf 2, hwp 1) · 주요 파일: a, b' → { path, files, exts, names } */
export function parseFolder(it) {
  const m = /^(.+?)\s+—\s+파일\s+(\d+)개\s+\(([^)]*)\)(?:\s+·\s+주요 파일:\s+(.+))?$/s.exec(it.text || "");
  if (!m) return null;
  return { path: m[1], files: Number(m[2]), exts: m[3].split(/,\s*/).filter(Boolean), names: m[4] || "" };
}

/** 사람 항목에서 보일 값(규칙 항목은 data 에 나뉘어 있다) */
export function personOf(it) {
  const d = it.data || {};
  if (!d.name) return null;
  return { name: d.name, title: d.title || "", org: d.org || "", phones: d.phones || [], emails: d.emails || [], role: (d.roles || [])[0] || "" };
}

/** '주체: 역할' */
export function roleOf(it) {
  const parts = leadOf(it.text);
  return parts ? { org: parts.lead, duty: parts.body } : null;
}

const NEAR_DAYS = 92;  // app/handover/dates.py 와 같은 값: 연도 없는 날짜가 이만큼 안쪽이면 해를 넘겨 본다
const DAY = 86400000;

/** 오늘부터 처음 오는 날(없으면 null). app/handover/dates.py 의 upcoming 과 같은 규칙 — 지난 한 번뿐인 일을 내년으로 넘기지 않는다 */
function nextDate(month, day, recurrence, year, today) {
  const y = today.getFullYear();
  const at = (yy) => new Date(yy, month - 1, day || 1).getTime();
  const base = new Date(y, today.getMonth(), today.getDate()).getTime();
  if (!day && (year || y) === y && month === today.getMonth() + 1) return base;  // 이번 달 중
  if ((recurrence || "once") !== "once") return at(y) >= base ? at(y) : at(y + 1);
  if (year) return at(year) >= base ? at(year) : null;
  let when = at(y);
  if (when < base && (at(y + 1) - base) / DAY <= NEAR_DAYS) when = at(y + 1);
  else if (when > base && (base - at(y - 1)) / DAY <= NEAR_DAYS) when = at(y - 1);
  return when >= base ? when : null;
}

/** 오늘부터 가까운 일정 n 개(한눈에 보기). 끝난 일('(완료) …')은 뺀다 */
export function upcomingItems(items, today, n = 3) {
  return items.map((it) => {
    if ((it.text || "").trimStart().startsWith("(완료)")) return null;
    const d = it.data || {};
    const dates = monthsOf(d).filter(Boolean).map((m) => nextDate(m, Number(d.day) || 0, d.recurrence, Number(d.year) || 0, today)).filter((x) => x !== null);
    return dates.length ? { it, at: Math.min(...dates) } : null;
  }).filter(Boolean).sort((a, b) => a.at - b.at).slice(0, n).map((x) => x.it);
}
