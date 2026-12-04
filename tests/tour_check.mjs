// 따라 하기 안내의 내용(web/js/tours.js)을 node 로 읽어 모양을 확인한다: 과정 · 장 · 단계 · 화면 주소(app.js 의 ROUTES).
// tests/test_guide.py 가 부른다. 끝에 'tour ok' 를 찍는다.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const { CHAPTERS, ROLES, SCREEN_CHAPTER, chaptersOf, chapterById } = await import(pathToFileURL(join(root, "web/js/tours.js")).href);
const fail = (msg) => { console.error(msg); process.exit(1); };
const check = (ok, msg) => { if (!ok) fail(msg); };

// app.js 의 화면 주소 규칙: [/^\/p\/(\d+)\/handover$/, handoverPage, "handover"]
const app = readFileSync(join(root, "web/js/app.js"), "utf8");
const routes = [...app.matchAll(/\[\/(\^[^,]*?\$)\/,\s*\w+,\s*"(\w+)"\]/g)].map((m) => new RegExp(m[1]));
check(routes.length > 10, `app.js 의 ROUTES 를 읽지 못했습니다(${routes.length})`);
const isScreen = (path) => routes.some((re) => re.test(path.replaceAll("{pid}", "1")));

const roleIds = new Set(ROLES.map((r) => r.id));
check(roleIds.size === ROLES.length, "과정 id 가 겹칩니다");
for (const r of ROLES) check(chaptersOf(r.id).length > 0, `과정 ${r.id} 에 장이 없습니다`);

const ids = new Set();
let steps = 0;
for (const ch of CHAPTERS) {
  check(!ids.has(ch.id), `장 id 가 겹칩니다: ${ch.id}`);
  ids.add(ch.id);
  check(roleIds.has(ch.role), `${ch.id}: 없는 과정 ${ch.role}`);
  check(ch.title && ch.learn && ch.screen, `${ch.id}: 제목 · 배울 것 · 화면 키가 필요합니다`);
  check(isScreen(ch.route), `${ch.id}: 화면 주소가 아닙니다 ${ch.route}`);
  check(ch.steps.length >= 2 && ch.steps.length <= 7, `${ch.id}: 단계는 2~7개로(지금 ${ch.steps.length})`);
  ch.steps.forEach((s, i) => {
    const where = `${ch.id} #${i + 1}`;
    steps++;
    check(s.title && s.body, `${where}: 제목과 글이 필요합니다`);
    check(s.body.length <= 240, `${where}: 글이 깁니다(${s.body.length}자) — 카드는 짧게`);
    if (s.route) check(isScreen(s.route), `${where}: 화면 주소가 아닙니다 ${s.route}`);
    if (s.do) check(s.do === "click" && s.t, `${where}: 'do' 는 click 이고 강조할 요소(t)가 있어야 합니다`);
    if (s.optional) check(s.t, `${where}: optional 은 강조할 요소(t)가 있을 때만`);
    if (s.list) check(s.list.every((x) => Array.isArray(x) && x.length === 2), `${where}: list 는 [제목, 설명] 목록`);
    for (const sel of [s.t, s.prep, s.leave].flat().filter(Boolean)) check(typeof sel === "string" && !/["`]/.test(sel), `${where}: 선택자 ${sel}`);
  });
  // 장의 첫 단계는 건너뛰지 않는다(장을 열면 늘 무언가 보이게)
  check(!ch.steps[0].optional, `${ch.id}: 첫 단계는 optional 이 아니어야 합니다`);
}
for (const [screen, id] of Object.entries(SCREEN_CHAPTER)) check(chapterById(id), `SCREEN_CHAPTER.${screen}: 없는 장 ${id}`);

console.log(`tour ok — 과정 ${ROLES.length} · 장 ${CHAPTERS.length} · 단계 ${steps}`);
