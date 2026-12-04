// 사용 안내의 내용(web/js/tours.js)을 node 로 읽어 모양을 확인한다: 과정 · 장 · 단계 종류 · 화면 주소(app.js 의 ROUTES) ·
// 모든 화면(explain.js 의 FEATURES)에 [이 화면 익히기]가 있는지. tests/test_guide.py 가 부른다. 끝에 'tour ok' 를 찍는다.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const { CHAPTERS, FRAME, KINDS, ROLES, SCREEN_TOUR, chaptersOf, chapterById } = await import(pathToFileURL(join(root, "web/js/tours.js")).href);
const fail = (msg) => { console.error(msg); process.exit(1); };
const check = (ok, msg) => { if (!ok) fail(msg); };

// app.js 의 화면 주소 규칙: [/^\/p\/(\d+)\/handover$/, handoverPage, "handover"]
const app = readFileSync(join(root, "web/js/app.js"), "utf8");
const routes = [...app.matchAll(/\[\/(\^[^,]*?\$)\/,\s*\w+,\s*"(\w+)"\]/g)].map((m) => new RegExp(m[1]));
check(routes.length > 10, `app.js 의 ROUTES 를 읽지 못했습니다(${routes.length})`);
const isScreen = (path) => routes.some((re) => re.test(path.replaceAll("{pid}", "1")));

// explain.js 의 화면 안내 키: '  projects: { name: "프로젝트", …'
const explain = readFileSync(join(root, "web/js/explain.js"), "utf8");
const features = [...explain.matchAll(/^ {2}(\w+): \{ name: "/gm)].map((m) => m[1]);
check(features.length > 10, `explain.js 의 FEATURES 를 읽지 못했습니다(${features.length})`);

const roleIds = new Set(ROLES.map((r) => r.id));
check(roleIds.size === ROLES.length, "과정 id 가 겹칩니다");
for (const r of ROLES) check(chaptersOf(r.id).length > 0, `과정 ${r.id} 에 장이 없습니다`);

const ids = new Set();
let steps = 0;
for (const ch of CHAPTERS) {
  check(!ids.has(ch.id), `장 id 가 겹칩니다: ${ch.id}`);
  ids.add(ch.id);
  check(ch.role === "" || roleIds.has(ch.role), `${ch.id}: 없는 과정 ${ch.role}`);
  check(ch.title, `${ch.id}: 제목이 필요합니다`);
  // 과정의 장은 옮겨 갈 화면이 있어야 하고, 화면 익히기에만 쓰는 장은 지금 화면에 머문다
  if (ch.role) check(ch.route && isScreen(ch.route) && features.includes(ch.screen), `${ch.id}: 과정의 장에는 화면 키와 화면 주소가 필요합니다 ${ch.route}`);
  else check(!ch.route, `${ch.id}: 화면 익히기 장에는 route 를 두지 않습니다(지금 화면에서 돈다)`);
  check(ch.steps.length >= 2 && ch.steps.length <= 9, `${ch.id}: 단계는 2~9개로(지금 ${ch.steps.length})`);
  ch.steps.forEach((s, i) => {
    const where = `${ch.id} #${i + 1}`;
    steps++;
    check(KINDS[s.k], `${where}: 종류(k)는 ${Object.keys(KINDS).join(" · ")} 중 하나`);
    check(s.title && s.body, `${where}: 제목과 글이 필요합니다`);
    check(s.body.length <= 240, `${where}: 글이 깁니다(${s.body.length}자) — 카드는 짧게`);
    if (s.route) check(isScreen(s.route), `${where}: 화면 주소가 아닙니다 ${s.route}`);
    if (s.do) check(s.do === "click" && s.t, `${where}: 'do' 는 click 이고 비출 요소(t)가 있어야 합니다`);
    if (s.optional) check(s.t, `${where}: optional 은 비출 요소(t)가 있을 때만`);
    if (s.list) check(s.list.every((x) => Array.isArray(x) && x.length === 2), `${where}: list 는 [제목, 설명] 목록`);
    for (const sel of [s.t, s.prep, s.leave].flat().filter(Boolean)) check(typeof sel === "string" && !/["`]/.test(sel), `${where}: 선택자 ${sel}`);
  });
  check(!ch.steps[0].optional, `${ch.id}: 첫 단계는 optional 이 아니어야 합니다(장을 열면 늘 무언가 보이게)`);
}

check(chapterById(FRAME) && chapterById(FRAME).role === "", `앱 화면 틀 장(${FRAME})이 없습니다`);
for (const [screen, list] of Object.entries(SCREEN_TOUR)) {
  check(features.includes(screen), `SCREEN_TOUR.${screen}: explain.js 에 없는 화면`);
  for (const id of list) check(chapterById(id)?.screen === screen, `SCREEN_TOUR.${screen}: 장 ${id} 가 없거나 다른 화면의 장입니다`);
}
// 새 화면을 만들면 그 화면의 안내도 쓴다
const missing = features.filter((k) => !SCREEN_TOUR[k]);
check(!missing.length, `[이 화면 익히기]가 없는 화면: ${missing.join(", ")}`);

console.log(`tour ok — 과정 ${ROLES.length} · 장 ${CHAPTERS.length} · 단계 ${steps} · 화면 ${Object.keys(SCREEN_TOUR).length}`);
