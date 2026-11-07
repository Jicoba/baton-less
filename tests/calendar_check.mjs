// 업무 달력 계산 시험(tests/test_calendar.py 가 node 로 돌린다).
import assert from "node:assert/strict";
import { dateIn, dayIn, ddayLabel, entriesOf, monthItems, nearbyMonth, nextDate, parseToday, summarize, upcoming } from "../web/js/pages/calendar_model.js";

const ev = (id, day, extra = {}) => ({ id, day, title: id, text: id, year: null, recurrence: "once", deadline: false, flags: [], citations: [], ...extra });
const cal = {
  today: "2026-11-06",
  months: {
    1: [ev("신년", 5, { deadline: true })],                       // 올해 지남 → 내년
    3: [ev("분기보고", 31, { recurrence: "quarterly" })],
    6: [ev("분기보고", 30, { recurrence: "quarterly" })],
    9: [ev("작년일", 1, { year: 2025 })],                          // 연도가 적혀 지난 일 → 앞으로 없음
    11: [ev("오늘일", 6), ev("검토", 12, { deadline: true, flags: ["conflict"] }), ev("메모", 20, { flags: ["memo_only"] }), ev("미정", null)],
    12: [ev("연말", 15, { deadline: true, recurrence: "yearly" })],
  },
  recurring: [ev("주간회의", null, { recurrence: "weekly" })],
};
const today = parseToday(cal.today);
const entries = entriesOf(cal);

// 다음 날짜: 지난 일은 내년, 연도가 적혀 지난 일은 없음
assert.equal(nextDate(entries.find((e) => e.id === "신년"), today).getFullYear(), 2027);
assert.equal(nextDate(entries.find((e) => e.id === "작년일"), today), null);
assert.equal(nextDate(entries.find((e) => e.id === "미정"), today), null);
assert.equal(nextDate(entries.find((e) => e.id === "오늘일"), today).getDate(), 6);

// 달 길이에 맞춘다: 분기마다 '31일'인 일은 6월이면 30일, 2월은 28·29일(다음 달로 넘어가지 않는다)
const end = ev("말일", 31);
assert.equal(dayIn({ ...end, month: 6 }, 2026), 30);
assert.equal(dateIn({ ...end, month: 6 }, 2026).getMonth(), 5);
assert.equal(dayIn({ ...end, month: 2 }, 2026), 28);
assert.equal(dayIn({ ...end, month: 2 }, 2028), 29);
assert.equal(dayIn({ ...end, month: 3 }, 2026), 31);
assert.equal(dayIn(ev("미정", null), 2026), 0);

// 가까운 순 · 같은 날은 마감 먼저
const list = upcoming(entries, today);
assert.deepEqual(list.slice(0, 3).map((x) => x.e.id), ["오늘일", "검토", "메모"]);
assert.equal(list[0].days, 0);

// 머리 칸: 다음 마감 · 30일 안 · 같은 일은 한 건으로
const s = summarize(entries, cal.recurring, today);
assert.equal(s.nextDeadline.e.id, "검토");
assert.equal(s.nextDeadline.days, 6);
assert.equal(s.soon, 3);
assert.equal(s.counts.all, 9, "분기보고가 두 달에 있어도 한 건");
assert.equal(s.counts.deadline, 3);
assert.equal(s.counts.check, 1, "개인메모는 확인 필요로 세지 않는다");
assert.equal(s.counts.repeat, 3);

// 달별: 날짜순, 미정은 뒤로 · 연도가 적힌 일은 그해에만 · 거르기
assert.deepEqual(monthItems(entries, 2026, 11).map((e) => e.id), ["오늘일", "검토", "메모", "미정"]);
assert.deepEqual(monthItems(entries, 2026, 11, "deadline").map((e) => e.id), ["검토"]);
assert.equal(monthItems(entries, 2026, 9).length, 0);
assert.equal(monthItems(entries, 2025, 9).length, 1);

// 빈 달에서 가까운 일정으로
assert.deepEqual(nearbyMonth(entries, 2026, 7), { year: 2026, month: 11 });
assert.deepEqual(nearbyMonth(entries, 2026, 12), { year: 2027, month: 1 });
assert.deepEqual(nearbyMonth(entries, 2026, 7, "all", -1), { year: 2026, month: 6 });

assert.equal(ddayLabel(0), "오늘");
assert.equal(ddayLabel(6), "D-6");
assert.equal(ddayLabel(-2), "2일 지남");

// 일정이 하나도 없으면
const none = summarize([], [], today);
assert.equal(none.nextDeadline, null);
assert.equal(none.next, null);
assert.equal(none.counts.all, 0);

console.log("calendar ok");
