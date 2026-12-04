// 따라 하기 안내: 실제 화면 위에 '여기를 보세요' 빛을 비추고, 카드로 한 단계씩 설명하며 화면을 옮겨 다닌다(내용은 tours.js).
//  - 장 하나 = 화면 하나의 몇 단계. 과정(전임자 · 후임자 · 둘러보기)은 장을 차례로 잇고, 장이 끝나면 다음 장을 권한다
//  - 'do: click' 단계는 사람이 강조한 곳을 직접 누르면 넘어간다(그동안 그곳만 누를 수 있다). 나머지 단계는 화면을 누르지 못하게 막아
//    연습 중에 자료가 바뀌지 않는다
//  - 사람이 다른 화면으로 옮기면 멈추고 왼쪽 아래 알약으로 '이어서'를 권한다. 마친 장은 이 브라우저에 기억한다(사용 안내 화면에 표시)
//  - 움직임 줄이기 설정이면 미끄러지는 움직임 없이 바로 옮긴다
import { api } from "./api.js";
import { closeExplain, featurePreview } from "./explain.js";
import { NAV_EVENT, go } from "./nav.js";
import { ROLES, chapterById, chaptersOf } from "./tours.js";
import { $, closeDrawer, esc, html, icon, mount, raw, toast } from "./ui.js";

export const GUIDE_EVENT = "baton:guide";  // 마친 장이 바뀌면(사용 안내 화면이 다시 그린다)
export const TOUR_EVENT = "baton:tour";    // 다른 모듈이 장을 시작해 달라고 할 때 { chapter, role, pid }

const DONE_KEY = "baton.guide.done";
const RUN_KEY = "baton.guide.run";
const PID_KEY = "baton.guide.pid";

const pref = (store, k) => { try { return store.getItem(k); } catch { return null; } };
const setPref = (store, k, v) => { try { if (v === null) store.removeItem(k); else store.setItem(k, v); } catch { /* 기억 못 해도 안내는 그대로 */ } };
const reduced = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// ── 마친 장 ──
export function doneSet() {
  return new Set((pref(localStorage, DONE_KEY) || "").split(",").filter((id) => chapterById(id)));
}
function markDone(id) {
  const s = doneSet();
  if (s.has(id)) return;
  s.add(id);
  setPref(localStorage, DONE_KEY, [...s].join(","));
  window.dispatchEvent(new Event(GUIDE_EVENT));
}
export function resetProgress() {
  setPref(localStorage, DONE_KEY, null);
  window.dispatchEvent(new Event(GUIDE_EVENT));
}
/** 과정에서 아직 마치지 않은 첫 장(다 마쳤으면 첫 장) */
export function nextChapterOf(role) {
  const done = doneSet();
  const list = chaptersOf(role);
  return (list.find((c) => !done.has(c.id)) || list[0])?.id;
}

// ── 연습할 프로젝트: 고른 것 → 지금 연 프로젝트 → 데모 → 맨 앞 ──
export const chosenPid = () => Number(pref(localStorage, PID_KEY)) || null;
export const choosePid = (pid) => setPref(localStorage, PID_KEY, pid ? String(pid) : null);
async function practicePid(want) {
  const here = Number(location.pathname.match(/^\/p\/(\d+)/)?.[1]) || null;
  let list = [];
  try { list = await api.get("/projects"); } catch { /* 목록을 못 읽으면 지금 프로젝트로 */ }
  const ok = (id) => id && list.some((p) => p.id === id);
  for (const id of [want, here, chosenPid()]) if (ok(id)) return id;
  return (list.find((p) => p.is_demo) || list[0])?.id || here || null;
}
const needsPid = (ch) => JSON.stringify(ch).includes("{pid}");

// ── 상태 ──
let run = null;      // { ids, ci, si, pid, chain, role, dir }
let ui = null;       // { veil, spot, card }
let pill = null;
let target = null;   // 지금 강조한 요소
let targetSel = [];  // 다시 찾을 때(화면이 다시 그려 요소가 바뀐 경우)
let lastRect = null;
let frame = 0;
let seq = 0;         // 단계를 바꿀 때마다 — 늦게 끝난 앞 단계의 기다림을 버린다
let navByTour = false;
let clickOff = null;

export const tourActive = () => Boolean(run);
const chapter = () => chapterById(run.ids[run.ci]);
const fill = (s) => String(s).replaceAll("{pid}", run?.pid ?? "");
const saveRun = () => setPref(sessionStorage, RUN_KEY, run ? JSON.stringify({ ...run, paused: Boolean(pill) }) : null);

/**
 * 안내를 시작한다. role 만 주면 그 과정의 아직 마치지 않은 장부터 끝까지, chapter 를 주면 그 장부터(chain 이면 과정 끝까지).
 */
export async function startTour({ role = "", chapter: chId = "", pid = null, chain = true } = {}) {
  const first = chapterById(chId) || chapterById(nextChapterOf(role || "giver"));
  if (!first) return;
  const ids = chain ? chaptersOf(first.role).map((c) => c.id) : [first.id];
  const usePid = await practicePid(pid);
  if (!usePid && ids.some((id) => needsPid(chapterById(id)))) {
    toast("연습할 프로젝트가 없습니다 — [새 프로젝트]로 하나 만든 뒤 다시 시작하세요.", true);
    return;
  }
  endTour({ quiet: true });
  closeExplain();
  run = { ids, ci: Math.max(0, ids.indexOf(first.id)), si: 0, pid: usePid, chain, role: first.role, dir: 1 };
  document.body.classList.add("touring");
  build();
  show();
}

export function endTour({ quiet = false } = {}) {
  const was = run;
  run = null;
  seq++;
  cancelAnimationFrame(frame);
  clickOff?.();
  clickOff = null;
  target = null;
  lastRect = null;
  document.body.classList.remove("touring");
  if (ui) {
    const { veil, spot, card } = ui;
    ui = null;
    if (reduced()) [veil, spot, card].forEach((el) => el.remove());
    else {
      [veil, spot, card].forEach((el) => el.classList.add("out"));
      setTimeout(() => [veil, spot, card].forEach((el) => el.remove()), 220);
    }
  }
  pill?.remove();
  pill = null;
  saveRun();
  if (was && !quiet) toast("따라 하기를 마쳤습니다 — 왼쪽 아래 [사용 안내]에서 언제든 이어서 할 수 있습니다.");
}

// ── 그리기 틀: 막는 막(누를 수 있는 구멍) · 빛 · 카드 ──
function build() {
  if (ui) return;
  const veil = document.createElement("div");
  veil.className = "tour-veil";
  const spot = document.createElement("div");
  spot.className = "tour-spot hidden";
  spot.setAttribute("aria-hidden", "true");
  const card = document.createElement("section");
  card.className = "tour-card";
  card.setAttribute("role", "dialog");
  card.setAttribute("aria-live", "polite");
  card.setAttribute("aria-labelledby", "tour-title");
  // 막을 누르면 카드를 살짝 흔들어 알린다(뒤의 서랍·패널이 '바깥을 눌렀다'며 닫히지 않게 여기서 멈춘다)
  veil.addEventListener("click", (e) => {
    e.stopPropagation();
    card.classList.remove("nudge");
    void card.offsetWidth;
    card.classList.add("nudge");
  });
  veil.addEventListener("pointerdown", (e) => e.stopPropagation());
  document.body.append(veil, spot, card);
  ui = { veil, spot, card };
  loop();
}

// 화면이 움직여도(스크롤 · 크기 · 다시 그리기) 빛과 카드가 따라간다
function loop() {
  cancelAnimationFrame(frame);
  const tick = () => {
    if (!ui) return;
    if (target && !target.isConnected) target = findNow(targetSel) || null;
    const r = target ? visibleRect(target) : null;
    const key = r ? `${Math.round(r.left)},${Math.round(r.top)},${Math.round(r.width)},${Math.round(r.height)}` : "";
    const size = `${window.innerWidth}x${window.innerHeight}`;
    if (key !== lastRect?.key || size !== lastRect?.size) {
      lastRect = { key, size };
      place(r);
    }
    frame = requestAnimationFrame(tick);
  };
  frame = requestAnimationFrame(tick);
}

const PAD = 6;
function visibleRect(el) {
  const r = el.getBoundingClientRect();
  if (!r.width || !r.height) return null;
  const top = Math.max(r.top - PAD, 0), left = Math.max(r.left - PAD, 0);
  const bottom = Math.min(r.bottom + PAD, window.innerHeight), right = Math.min(r.right + PAD, window.innerWidth);
  if (bottom - top < 8 || right - left < 8) return null;  // 화면 밖(접힌 메뉴 등)
  return { top, left, width: right - left, height: bottom - top };
}

function isShown(el) {
  if (!el?.isConnected || el.closest("[hidden], .hidden")) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && r.right > 0 && r.left < window.innerWidth;
}
function findNow(sels) {
  for (const s of sels) {
    try { const hit = [...document.querySelectorAll(s)].find(isShown); if (hit) return hit; } catch { /* 잘못된 선택자는 건너뛴다 */ }
  }
  return null;
}
async function find(sels, ms, mine) {
  const until = Date.now() + ms;
  for (;;) {
    const hit = findNow(sels);
    if (hit || Date.now() > until || mine !== seq) return hit;
    await wait(90);
  }
}

// 화면이 다 그려졌는지: 주소가 맞고, 불러오는 중 표시·뼈대가 걷혔는지
async function settled(path, mine) {
  const until = Date.now() + 9000;
  while (Date.now() < until && mine === seq) {
    const main = $("#main");
    if (location.pathname === path && main && !main.classList.contains("pending") && !main.querySelector(".skel-page") && main.childElementCount) break;
    await wait(80);
  }
  await wait(reduced() ? 60 : 260);  // 들어오는 움직임이 자리를 잡을 때까지
}

// ── 단계 보이기 ──
async function show() {
  if (!run) return;
  const mine = ++seq;
  const ch = chapter();
  const step = ch.steps[run.si];
  saveRun();
  clickOff?.();
  clickOff = null;
  const path = fill(step.route || ch.route);
  ui.card.classList.add("busy");  // 찾는 동안 두 번 누르지 않게(옅은 표시는 조금 뒤에 — 바로 찾으면 깜빡이지 않는다)
  if (location.pathname !== path) {
    navByTour = true;
    go(path);
    navByTour = false;
    await settled(path, mine);
    if (mine !== seq) return;
  }
  if (step.closeDrawer) closeDrawer();
  if (step.prep) {
    const p = await find([fill(step.prep)], 1500, mine);
    if (mine !== seq) return;
    if (p && !p.classList.contains("on") && p.getAttribute("aria-pressed") !== "true") { p.click(); await wait(140); }
  }
  targetSel = [step.t || []].flat().map(fill);
  const el = targetSel.length ? await find(targetSel, step.optional ? 1200 : 2500, mine) : null;
  if (mine !== seq || !run) return;
  if (!el && step.optional) return move(run.dir || 1);
  target = el;
  if (el) await reveal(el, mine);
  if (mine !== seq || !run) return;
  ui.card.classList.remove("busy");
  ui.veil.classList.toggle("open", Boolean(el && step.do));
  drawCard(ch, step, Boolean(el));
  place(el ? visibleRect(el) : null);
  lastRect = null;  // 다음 틀에서도 자리를 다시 잡는다
  ui.spot.classList.add("moving");
  setTimeout(() => ui?.spot.classList.remove("moving"), 420);
  if (el && step.do === "click") waitClick(el, mine);
}

// 강조할 곳이 화면 안에 들어오게(큰 덩어리는 위쪽부터)
async function reveal(el, mine) {
  const r = el.getBoundingClientRect();
  const topbar = $("#topbar")?.getBoundingClientRect().bottom || 0;
  const room = window.innerHeight - (window.innerWidth < 640 ? 260 : 24);
  if (getComputedStyle(el).position === "fixed" || (r.top >= topbar + 8 && r.bottom <= room)) return;
  el.scrollIntoView({ block: r.height > window.innerHeight * 0.55 ? "start" : "center", behavior: reduced() ? "auto" : "smooth" });
  await wait(reduced() ? 40 : 380);
  if (mine !== seq) return;
}

// 'do: click': 그 요소를 누르면 다음 단계로(화면이 먼저 반응하게 조금 뒤에)
function waitClick(el, mine) {
  const sels = targetSel;
  const onClick = (e) => {
    const now = target?.isConnected ? target : findNow(sels);
    if (!now || !(now === e.target || now.contains(e.target))) return;
    clickOff?.();
    clickOff = null;
    setTimeout(() => { if (mine === seq && run) move(1); }, 420);
  };
  document.addEventListener("click", onClick, true);
  clickOff = () => document.removeEventListener("click", onClick, true);
}

function move(dir) {
  if (!run) return;
  const ch = chapter();
  const step = ch.steps[run.si];
  if (step?.leave) findNow([fill(step.leave)])?.click();
  run.dir = dir;
  const si = run.si + dir;
  if (si < 0) {
    if (run.ci === 0) { run.dir = 1; return; }
    run.ci -= 1;
    run.si = chapter().steps.length - 1;
    return show();
  }
  if (si >= ch.steps.length) return chapterDone();
  run.si = si;
  show();
}

// ── 장을 마치면: 다음 장을 권하거나 과정 끝 ──
function chapterDone() {
  const ch = chapter();
  markDone(ch.id);
  seq++;
  clickOff?.();
  clickOff = null;
  target = null;
  targetSel = [];
  lastRect = null;
  ui.veil.classList.remove("open");
  const nextId = run.ids[run.ci + 1];
  const nextCh = nextId && chapterById(nextId);
  const role = ROLES.find((r) => r.id === ch.role);
  const all = chaptersOf(ch.role);
  const doneN = all.filter((c) => doneSet().has(c.id)).length;
  const finished = !nextCh;
  mount(ui.card, html`
    <div class="tour-bar"><i style="width:${Math.round((doneN / all.length) * 100)}%"></i></div>
    <div class="tour-done">
      <svg class="tour-tick" viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r="23"/><path d="m15 27 7 7 15-16"/></svg>
      <div class="tour-burst" aria-hidden="true">${Array.from({ length: 8 }, (_, i) => html`<i style="--k:${i}"></i>`)}</div>
      <span class="tour-kicker">${role?.who || ""} · ${doneN}/${all.length} 마침</span>
      <h2 id="tour-title">${finished && run.chain ? `${role?.name || ""} 과정을 모두 마쳤습니다` : `'${ch.title}' 마침`}</h2>
      ${nextCh ? html`<p class="tour-body">다음은 <b>${nextCh.title}</b> — ${nextCh.learn}.</p>`
        : html`<p class="tour-body">${run.chain ? "실제 업무 폴더로 같은 순서를 해 보세요. 화면마다 위쪽의 [화면 안내]에서 다시 볼 수 있습니다." : "다른 화면의 안내와 전체 과정은 [사용 안내]에 있습니다."}</p>`}
    </div>
    <div class="tour-foot">
      <button type="button" class="btn sm ghost" data-tour="${nextCh ? "end" : "close"}">${nextCh ? "여기서 그만" : "닫기"}</button>
      <span class="spacer"></span>
      ${nextCh ? html`<button type="button" class="btn sm primary" data-tour="chapter">다음 장으로 ${icon("check")}</button>`
        : html`<a class="btn sm primary" href="/guide" data-tour="guide">사용 안내로</a>`}
    </div>`);
  ui.card.className = "tour-card center celebrate";
  bindCard();
  place(null);
  ui.card.querySelector(".btn.primary")?.focus({ preventScroll: true });
  if (!nextCh) setPref(sessionStorage, RUN_KEY, null);
}

// [이름] → 단추 이름 표시, [이름1] 처럼 숫자로 끝나면 가명 예시
function fmt(text) {
  return raw(esc(text || "").replace(/\[([^\]]+)\]/g, (m, n) => (/\d$/.test(n) ? `<span class="tr-tok">[${n}]</span>` : `<b class="tr-key">${n}</b>`)));
}

function drawCard(ch, step, hasTarget) {
  const role = ROLES.find((r) => r.id === ch.role);
  const all = chaptersOf(ch.role);
  const chNo = all.indexOf(ch) + 1;
  const total = run.ids.length > 1 ? run.ids.reduce((n, id) => n + chapterById(id).steps.length, 0) : ch.steps.length;
  const before = run.ids.slice(0, run.ci).reduce((n, id) => n + chapterById(id).steps.length, 0);
  const pct = Math.round(((before + run.si + 1) / total) * 100);
  const last = run.si === ch.steps.length - 1;
  const first = run.ci === 0 && run.si === 0;
  const hint = !hasTarget && step.t ? html`<p class="tour-note">${icon("spark")}<span>지금 화면에는 이 부분이 보이지 않습니다 — 자료나 진행 단계에 따라 나타납니다.</span></p>` : "";
  mount(ui.card, html`
    <div class="tour-bar"><i style="width:${pct}%"></i></div>
    <div class="tour-head">
      <span class="tour-role tone-${role?.tone || 1}">${icon(role?.icon || "spark")}${role?.who || ""}</span>
      <span class="tour-ch">${chNo}장 · ${ch.title}</span>
      <button type="button" class="close-btn tour-x" data-tour="end" aria-label="따라 하기 끝내기" title="끝내기(Esc)">✕</button>
    </div>
    <h2 id="tour-title" class="tour-title">${step.title}</h2>
    <p class="tour-body">${fmt(step.body)}</p>
    ${step.list ? html`<ul class="tour-list">${step.list.map(([t, d]) => html`<li><b>${t}</b><span>${fmt(d)}</span></li>`)}</ul>` : ""}
    ${step.result ? html`<div class="tour-result">${icon("spark")}<span><b>누르면</b> ${fmt(step.result)}</span></div>` : ""}
    ${step.preview && (!hasTarget || window.innerHeight > 760) ? featurePreview(step.preview, { caption: false }) : ""}
    ${step.note ? html`<p class="tour-note">${icon("check")}<span>${fmt(step.note)}</span></p>` : ""}
    ${hint}
    ${step.do === "click" && hasTarget ? html`<div class="tour-do"><span class="tour-tap" aria-hidden="true"></span>빛나는 곳을 직접 눌러 보세요</div>` : ""}
    <div class="tour-foot">
      <span class="tour-dots" aria-label="${run.si + 1} / ${ch.steps.length} 단계">${ch.steps.map((_, i) => html`<i class="${i < run.si ? "on" : i === run.si ? "now" : ""}"></i>`)}</span>
      <span class="spacer"></span>
      ${first ? "" : html`<button type="button" class="btn sm ghost" data-tour="prev">이전</button>`}
      <button type="button" class="btn sm ${step.do === "click" && hasTarget ? "" : "primary"}" data-tour="next">${step.do === "click" && hasTarget ? "건너뛰기" : last ? "이 장 마치기" : "다음"}</button>
    </div>`);
  ui.card.className = `tour-card ${hasTarget ? "" : "center"}`;
  void ui.card.offsetWidth;
  ui.card.classList.add("enter");
  bindCard();
  ui.card.querySelector("[data-tour='next']")?.focus({ preventScroll: true });
}

function bindCard() {
  ui.card.querySelectorAll("[data-tour]").forEach((b) => {
    b.onclick = (e) => {
      const act = b.dataset.tour;
      if (act === "next") move(1);
      else if (act === "prev") move(-1);
      else if (act === "end") endTour();
      else if (act === "close") endTour({ quiet: true });
      else if (act === "chapter") { run.ci += 1; run.si = 0; run.dir = 1; show(); }
      else if (act === "guide") { e.preventDefault(); endTour({ quiet: true }); go("/guide"); }
    };
  });
}

// ── 자리 잡기: 빛은 강조할 곳에, 카드는 그 옆의 빈 쪽에(좁은 화면이면 아래에 붙인다) ──
function place(r) {
  if (!ui) return;
  const { veil, spot, card } = ui;
  const W = window.innerWidth, H = window.innerHeight;
  if (!r) {
    spot.classList.add("hidden");
    veil.classList.add("dim");  // 가운데 카드: 빛 대신 막이 화면을 흐린다
    veil.style.clipPath = "";
    card.style.left = card.style.top = card.style.maxHeight = "";
    card.classList.remove("at-top", "at-bottom", "at-left", "at-right");
    card.classList.add("center");
    return;
  }
  spot.classList.remove("hidden");
  veil.classList.remove("dim");
  spot.style.transform = `translate(${r.left}px, ${r.top}px)`;
  spot.style.width = `${r.width}px`;
  spot.style.height = `${r.height}px`;
  // 막의 구멍: 'do' 단계에서만 그곳을 누를 수 있다
  veil.style.clipPath = veil.classList.contains("open")
    ? `path(evenodd, "M0 0H${W}V${H}H0Z M${r.left} ${r.top}h${r.width}v${r.height}h${-r.width}Z")` : "";
  if (card.classList.contains("celebrate")) return;
  card.classList.remove("center");
  if (W < 640) {  // 좁은 화면: 아래쪽 판(강조한 곳이 아래에 붙어 가려지면 위쪽 판)
    const below = H - (r.top + r.height), above = r.top;
    const up = r.top + r.height > H - card.scrollHeight - 8 && above > below;
    card.classList.remove("at-top", "at-bottom", "at-left", "at-right");
    card.classList.add(up ? "at-top" : "at-bottom", "docked");
    card.style.left = card.style.top = "";
    card.style.maxHeight = `${Math.round(Math.max(180, Math.min(H * 0.58, (up ? above : below) - 16)))}px`;  // 넘치면 카드 안에서 굴린다
    return;
  }
  card.classList.remove("docked");
  card.style.maxHeight = "";
  const cw = card.offsetWidth, ch = card.offsetHeight, gap = 14, m = 12;
  const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
  const clampX = (x) => Math.max(m, Math.min(x, W - cw - m));
  const clampY = (y) => Math.max(m + 52, Math.min(y, H - ch - m));
  const sides = [
    ["at-bottom", H - (r.top + r.height) - gap >= ch + m, () => [clampX(cx - cw / 2), r.top + r.height + gap]],
    ["at-top", r.top - gap >= ch + m + 52, () => [clampX(cx - cw / 2), r.top - gap - ch]],
    ["at-right", W - (r.left + r.width) - gap >= cw + m, () => [r.left + r.width + gap, clampY(cy - ch / 2)]],
    ["at-left", r.left - gap >= cw + m, () => [r.left - gap - cw, clampY(cy - ch / 2)]],
  ];
  const pick = sides.find(([, fits]) => fits);
  card.classList.remove("at-top", "at-bottom", "at-left", "at-right");
  let x, y;
  if (pick) {
    [x, y] = pick[2]();
    card.classList.add(pick[0]);
    // 꼬리: 카드 가장자리에서 강조한 곳을 가리킨다
    const ax = Math.max(18, Math.min(cw - 18, cx - x)), ay = Math.max(18, Math.min(ch - 18, cy - y));
    card.style.setProperty("--ax", `${ax}px`);
    card.style.setProperty("--ay", `${ay}px`);
  } else {  // 둘레에 자리가 없으면(큰 덩어리) 오른쪽 아래 모서리에 얹는다
    x = W - cw - 20;
    y = H - ch - 20;
  }
  card.style.left = `${Math.round(x)}px`;
  card.style.top = `${Math.round(y)}px`;
}

// ── 멈춤 · 이어서 ──
function pause() {
  if (!run || pill) return;
  seq++;
  clickOff?.();
  clickOff = null;
  if (ui) {
    [ui.veil, ui.spot, ui.card].forEach((el) => el.remove());
    ui = null;
  }
  cancelAnimationFrame(frame);
  target = null;
  document.body.classList.remove("touring");
  const ch = chapter();
  pill = document.createElement("div");
  pill.className = "tour-pill";
  pill.setAttribute("role", "status");
  mount(pill, html`<span class="tour-pill-ico">${icon("guide")}</span>
    <span class="tour-pill-t"><b>따라 하기 멈춤</b><span>${ch.title} · ${run.si + 1}/${ch.steps.length}</span></span>
    <button type="button" class="btn sm primary" data-pill="go">이어서</button>
    <button type="button" class="close-btn" data-pill="end" aria-label="따라 하기 끝내기">✕</button>`);
  pill.querySelector("[data-pill='go']").onclick = () => resume();
  pill.querySelector("[data-pill='end']").onclick = () => endTour();
  document.body.append(pill);
  saveRun();
}
function resume() {
  if (!run) return;
  pill?.remove();
  pill = null;
  document.body.classList.add("touring");
  build();
  show();
}

function onNav() {
  if (!run || navByTour || pill) return;
  const ch = chapter();
  const step = ch.steps[run.si];
  if (location.pathname !== fill(step?.route || ch.route)) pause();
}

function onKey(e) {
  if (!run || pill) return;
  if (e.key === "Escape") {
    const panel = $("#as-panel");
    if (document.querySelector(".modal-back, .drawer, .fx-sheet") || (panel && !panel.classList.contains("hidden"))) return;  // 위에 연 창부터 닫는다
    e.preventDefault();
    endTour();
    return;
  }
  if (!ui?.card.contains(document.activeElement)) return;  // 화살표는 카드에 있을 때만(달력의 ← → 와 겹치지 않게)
  if (e.key === "ArrowRight") { e.preventDefault(); ui.card.querySelector("[data-tour='next'], [data-tour='chapter']")?.click(); }
  if (e.key === "ArrowLeft") { e.preventDefault(); ui.card.querySelector("[data-tour='prev']")?.click(); }
}

/** 앱을 켤 때 한 번: 다른 모듈의 시작 요청 · 화면 옮김 · 키 · 새로 고침 전에 하던 안내 */
export function initTour() {
  window.addEventListener(TOUR_EVENT, (e) => startTour({ chain: false, ...(e.detail || {}) }));
  window.addEventListener(NAV_EVENT, onNav);
  window.addEventListener("popstate", onNav);
  document.addEventListener("keydown", onKey, true);
  // 화면을 새로 고쳤으면 하던 곳을 알약으로 남긴다(바로 덮지 않는다)
  try {
    const saved = JSON.parse(pref(sessionStorage, RUN_KEY) || "null");
    if (saved?.ids?.every((id) => chapterById(id)) && chapterById(saved.ids[saved.ci])?.steps[saved.si]) {
      run = { ...saved, dir: 1 };
      pause();
    }
  } catch { setPref(sessionStorage, RUN_KEY, null); }
}

