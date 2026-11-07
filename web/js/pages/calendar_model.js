// 업무 달력 계산(DOM 없음 — tests/calendar_check.mjs 가 node 로 돌린다): 다음 마감 · 며칠 남았는지 · 거르기.

export const REC = { yearly: "매년", monthly: "매월", quarterly: "분기마다", half: "반기마다", weekly: "매주" };
export const FLAG = {
  conflict: ["warn", "충돌", "문서마다 날짜가 다릅니다 — 원문을 대조하세요."],
  unverified: ["fail", "검증 필요", "근거 원문에 없는 날짜·숫자가 있습니다."],
  uncertain: ["warn", "불확실", "'미정·예정·것 같음' 같은 표현이 있습니다."],
  memo_only: ["ready", "개인메모", "공식문서가 아니라 개인 메모에서만 나온 일정입니다."],
};
export const DOW = ["일", "월", "화", "수", "목", "금", "토"];
export const FILTERS = [["all", "전체"], ["deadline", "마감"], ["check", "확인 필요"], ["repeat", "반복"]];
const DAY_MS = 86400000;

export function parseToday(iso) {
  return new Date(`${iso}T00:00:00`);
}

/** API 의 달별 목록을 한 줄로: 항목마다 달을 붙인다(분기마다 같은 일은 달마다 한 줄). */
export function entriesOf(cal) {
  const out = [];
  for (let m = 1; m <= 12; m++) for (const e of cal.months[m] || []) out.push({ ...e, month: m });
  return out;
}

export function isFlagged(e) {
  return e.flags.some((f) => f !== "memo_only" && FLAG[f]);
}

export function isRepeat(e) {
  return Boolean(REC[e.recurrence]);
}

export function matches(e, filter) {
  if (filter === "deadline") return Boolean(e.deadline);
  if (filter === "check") return isFlagged(e);
  if (filter === "repeat") return isRepeat(e);
  return true;
}

/** 그 해에 나오는 항목인가: 연도가 적힌 항목은 그해에만, 없으면 해마다. */
export function inYear(e, year) {
  return !e.year || Number(e.year) === year;
}

/** 그 달의 실제 날짜: 여러 달에 걸친 일의 '31일'은 6월이면 30일, 2월이면 28·29일(달 끝). */
export function dayIn(e, year) {
  return e.day ? Math.min(Number(e.day), new Date(year, e.month, 0).getDate()) : 0;
}

export function dateIn(e, year) {
  return e.day ? new Date(year, e.month - 1, dayIn(e, year)) : null;
}

export function daysFrom(date, today) {
  return Math.round((date - today) / DAY_MS);
}

/** 앞으로 돌아오는 날짜. 연도 없는 일은 올해가 지났으면 내년, 연도가 적힌 일이 지났으면 없음. */
export function nextDate(e, today) {
  if (!e.day) return null;
  if (e.year) {
    const d = dateIn(e, Number(e.year));
    return d < today ? null : d;
  }
  const d = dateIn(e, today.getFullYear());
  return d >= today ? d : dateIn(e, today.getFullYear() + 1);
}

export function ddayLabel(days) {
  if (days === 0) return "오늘";
  return days > 0 ? `D-${days}` : `${-days}일 지남`;
}

/** 앞으로의 일정을 가까운 순으로: [{ e, date, days }] */
export function upcoming(entries, today, { within = Infinity, filter = "all" } = {}) {
  return entries
    .filter((e) => matches(e, filter))
    .map((e) => {
      const date = nextDate(e, today);
      return date && { e, date, days: daysFrom(date, today) };
    })
    .filter((x) => x && x.days <= within)
    .sort((a, b) => a.days - b.days || Number(b.e.deadline) - Number(a.e.deadline));
}

/** 머리 칸: 다음 마감 · 30일 안 건수 · 거르기별 건수(같은 일이 여러 달에 나와도 한 건). */
export function summarize(entries, recurring, today) {
  const seen = new Map();
  for (const e of [...entries, ...recurring]) if (!seen.has(e.id)) seen.set(e.id, e);
  const unique = [...seen.values()];
  const counts = {};
  for (const [key] of FILTERS) counts[key] = unique.filter((e) => matches(e, key)).length;
  const soon = upcoming(entries, today, { within: 30 });
  return {
    counts,
    soon: new Set(soon.map((x) => x.e.id)).size,
    nextDeadline: upcoming(entries, today, { filter: "deadline" })[0] || null,
    next: soon[0] || upcoming(entries, today)[0] || null,
  };
}

/** 그 달의 항목(날짜순, 날짜 미정은 뒤로). */
export function monthItems(entries, year, month, filter = "all") {
  return entries
    .filter((e) => e.month === month && inYear(e, year) && matches(e, filter))
    .sort((a, b) => (a.day || 40) - (b.day || 40));
}

/** 다음(step=1)·이전(-1) 달 중 일정이 있는 달 — 빈 달에서 바로 건너가는 단추용. 없으면 null. */
export function nearbyMonth(entries, year, month, filter = "all", step = 1) {
  let y = year;
  let m = month;
  for (let i = 0; i < 24; i++) {
    m += step;
    if (m > 12) { m = 1; y += 1; }
    if (m < 1) { m = 12; y -= 1; }
    if (monthItems(entries, y, m, filter).length) return { year: y, month: m };
  }
  return null;
}
