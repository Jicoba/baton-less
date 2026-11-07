// 인수인계서 화면 계산 시험(node). tests/test_design.py 가 돌린다.
import assert from "node:assert/strict";
import { budgetTotal, dateTile, groupSections, issueCategory, issueGroups, issueParts, leadOf, monthGroups, parseBudget, parseDocRow, parseFolder, spendRate, upcomingItems } from "../web/js/pages/handover_model.js";

const b = parseBudget("강사료 — 예산(원) 18,000,000 · 집행(원) 7,200,000 · 잔액(원) 10,800,000 · 비고 시간당 200,000원 기준");
assert.deepEqual([b.name, b.budget, b.spent, b.rest, b.note], ["강사료", 18000000, 7200000, 10800000, "시간당 200,000원 기준"]);
assert.equal(spendRate(b), 0.4);
assert.equal(spendRate({ budget: 1000000, spent: 1200000 }), 1.2);  // 초과를 숨기지 않는다
assert.equal(parseBudget("총 예산 48,000,000원 (강사료 18,000,000원)"), null);  // 풀지 못하면 글 그대로
assert.equal(budgetTotal([b, { name: "합계", budget: 1, spent: 1 }]).name, "합계");
assert.equal(budgetTotal([b]), null);  // 합계 줄이 없으면 더해 쓰지 않는다

assert.deepEqual(leadOf("업무명: 교육 운영"), { lead: "업무명", body: "교육 운영" });
assert.equal(leadOf("시간 10:30 회의"), null);
assert.equal(leadOf("머리말 없는 문장"), null);
assert.equal(leadOf("https://intra.go.kr 접속"), null);

const groups = monthGroups([[{ data: { month: 3 } }, 0], [{ data: {} }, 1], [{ data: { month: 1 } }, 2], [{ data: { months: [3, 6], month: 3 } }, 3]]);
assert.deepEqual(groups.map((g) => [g.month, g.rows.length]), [[1, 1], [3, 2], [0, 1]]);
const quarter = [[{ data: { month: 3, months: [3, null, 6, 9, 12] } }, 0]];
assert.deepEqual(monthGroups(quarter).map((g) => g.month), [3]);
assert.deepEqual(monthGroups(quarter, true).map((g) => g.month), [3, 6, 9, 12]);  // 칩은 달마다 센다

assert.deepEqual(dateTile({ data: { month: 2, day: 2, end_day: 13 } }), { big: "2~13", small: "2월" });
assert.equal(dateTile({ data: { month: 2, day: 5 } }).big, "5");
assert.equal(dateTile({ data: { month: 3, part: "말" } }).big, "말");
assert.equal(dateTile({ data: { recurrence: "monthly" } }).big, "↻");
assert.equal(dateTile({ data: {} }).big, "미정");  // 시기를 모르는 일을 반복으로 보이지 않는다

assert.equal(issueCategory({ text: "x", data: { category: "WAIT" } }).key, "wait");
assert.equal(issueCategory({ text: "보완 요청 중", data: {} }).key, "action");
assert.equal(issueCategory({ text: "무관한 문장", data: {} }).key, "other");
assert.deepEqual(issueGroups([[{ text: "추진 중", data: {} }, 0], [{ text: "조치 필요", data: {} }, 1]]).map((g) => g.key), ["action", "ongoing"]);
assert.deepEqual(issueParts("현재 상태: 협의 중 → 다음 조치: 회신"), { now: "협의 중", next: "회신" });

const doc = parseDocRow({ text: "제목 — 01_계획/a.hwpx (공식 문서)", data: { kind: "official", rel_path: "01_계획/a.hwpx" } });
assert.deepEqual([doc.title, doc.path, doc.ext, doc.kind], ["제목", "01_계획/a.hwpx", "hwpx", "official"]);
const fo = parseFolder({ text: "01_계획 — 파일 4개 (hwpx 3, xlsx 1) · 주요 파일: a.hwpx, b.xlsx 외" });
assert.deepEqual([fo.path, fo.files, fo.exts.length], ["01_계획", 4, 2]);
assert.equal(parseFolder({ text: "그냥 글" }), null);

const grouped = groupSections([{ key: "a" }, { key: "b" }, { key: "c" }], { a: { group: "챙길 일" }, b: { group: "업무 파악" } });
assert.deepEqual(grouped.map((g) => [g.name, g.rows.map((r) => [r.sec.key, r.si])]), [["업무 파악", [["b", 1]]], ["챙길 일", [["a", 0]]], ["경험·기타", [["c", 2]]]]);

const today = new Date(2026, 10, 7);
const next = upcomingItems([{ data: { month: 1, day: 5 } }, { data: { month: 11, day: 16 } }, { data: { month: 11, day: 1, year: 2026 } }, { data: {} }], today, 2);
assert.deepEqual(next.map((x) => x.data.month), [11, 1]);  // 지난 '올해' 일은 빼고, 연도 없는 지난 달은 내년으로
const texts = (list) => upcomingItems(list, today, 9).map((x) => x.text);
assert.deepEqual(texts([{ text: "다음 달", data: { month: 12, day: 1 } }, { text: "이번 달 중", data: { month: 11 } }]), ["이번 달 중", "다음 달"]);
assert.deepEqual(texts([{ text: "지난봄", data: { month: 3, day: 15 } }]), []);  // 먼 지난 일을 내년으로 넘기지 않는다
assert.deepEqual(texts([{ text: "(완료) 끝난 일", data: { month: 12, day: 1 } }]), []);
assert.deepEqual(texts([{ text: "매년", data: { month: 3, day: 15, recurrence: "yearly" } }]), ["매년"]);  // 해마다 하는 일은 다음 차례
const quarterly = upcomingItems([{ text: "분기", data: { month: 3, months: [3, 6, 9, 12], recurrence: "quarterly" } }, { text: "내년 2월", data: { month: 2, day: 1, recurrence: "yearly" } }], today, 2);
assert.equal(quarterly[0].text, "분기");  // 다음 차례는 12월
console.log("OK");
