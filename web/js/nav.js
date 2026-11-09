// 화면 주소: 실제 경로(/p/1/handover)를 쓴다. 다른 화면으로 옮기는 일은 모두 여기를 거친다(app.js 가 이 신호를 받아 그린다).
//
// 뒤로·앞으로: 방문 기록 항목마다 번호(k)를 두고, 화면을 떠날 때 스크롤 위치와 화면이 알려 준 보기 상태(섹션·탭·달 등)를
// 그 번호로 적어 둔다. 뒤로 가면 같은 번호의 상태로 되살린다. 메뉴·링크로 새로 옮긴 화면은 늘 처음 상태로 연다(브라우저의 관례).
// 화면을 통째로 남겨 두지 않는 까닭: 다시 열 때 서버의 최신 내용(새 버전·끝난 작업)을 보여야 하고, 화면마다 붙인 동작이 겹치지 않게.
export const NAV_EVENT = "baton:route";

const STORE = "baton.views";
const KEEP = 60;  // 기억할 방문 기록 수(오래된 것부터 버린다)

try { history.scrollRestoration = "manual"; } catch { /* 브라우저가 스스로 스크롤을 되돌린다 */ }

let memo = {};
try { memo = JSON.parse(sessionStorage.getItem(STORE) || "{}") || {}; } catch { memo = {}; }

function persist() {
  const keys = Object.keys(memo);
  if (keys.length > KEEP) keys.sort((a, b) => (memo[a].at || 0) - (memo[b].at || 0)).slice(0, keys.length - KEEP).forEach((k) => delete memo[k]);
  try { sessionStorage.setItem(STORE, JSON.stringify(memo)); } catch { /* 기억하지 못해도 화면은 그대로 쓴다 */ }
}

const newKey = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

/** 지금 방문 기록 항목의 번호(처음 연 주소처럼 없으면 붙인다). */
function entryKey() {
  let k = history.state?.k;
  if (!k) {
    k = newKey();
    history.replaceState({ ...(history.state || {}), k }, "");
  }
  return k;
}

/** 다른 화면으로 옮긴다(방문 기록에 남는다). 지금 주소와 같으면 아무 일도 하지 않는다. */
export function go(path) {
  if (path === location.pathname + location.search) return;
  history.pushState({ k: newKey() }, "", path);
  window.dispatchEvent(new Event(NAV_EVENT));
}

/** 화면을 다시 그리지 않고 주소만 지금 상태에 맞춘다(탭·필터). 방문 기록을 늘리지 않고 항목 번호는 그대로 둔다. */
export function setUrl(path) {
  history.replaceState(history.state, "", path);
}

// 지금 보이는 화면: 항목 번호 · 다 그렸는지 · 보기 상태를 알려 주는 함수
let shown = null;
let ready = false;
let getter = null;

function record() {
  if (!shown || !ready) return;  // 다 그리기 전에 떠나면 앞 화면의 스크롤을 잘못 적게 된다
  let view = memo[shown]?.view ?? null;
  try { if (getter) view = getter() ?? null; } catch { /* 앞서 적은 상태를 둔다 */ }
  memo[shown] = { y: Math.round(window.scrollY), view, at: Date.now() };
  persist();
}

/** 화면을 떠난다(app.js 의 route 시작): 그 화면의 스크롤·보기 상태를 적어 둔다. */
export function leaving() {
  record();
  shown = null;
  ready = false;
  getter = null;
}

/**
 * 새 화면을 그리기 시작한다. saved: 이 항목에 적어 둔 상태(뒤로·앞으로 왔거나 새로 고침 — 없으면 null).
 * keep(fn): 화면이 자기 보기 상태를 돌려줄 함수를 건다(늦게 끝난 앞 화면이 걸어도 이 항목에만 붙는다).
 */
export function arriving() {
  const k = entryKey();
  shown = k;
  ready = false;
  getter = null;
  return { saved: memo[k] || null, keep: (fn) => { if (shown === k) getter = fn; }, drawn: () => { if (shown === k) ready = true; } };
}

window.addEventListener("pagehide", record);  // 새로 고침·창 닫기 뒤 다시 열어도 같은 자리로

/** 적어 둔 스크롤 위치로 간다. 목록이 늦게 채워지는 화면이 있어 잠깐 기다리고, 사람이 먼저 움직이면 그만둔다. */
export function restoreScroll(y, stillHere = () => true) {
  if (!y) return window.scrollTo(0, 0);
  const until = Date.now() + 2500;
  let stop = false;
  const cancel = () => { stop = true; };
  const evs = ["wheel", "touchstart", "keydown", "pointerdown"];
  evs.forEach((ev) => window.addEventListener(ev, cancel, { passive: true, once: true }));
  const done = () => evs.forEach((ev) => window.removeEventListener(ev, cancel));
  const step = () => {
    if (stop || !stillHere()) return done();
    const max = document.documentElement.scrollHeight - window.innerHeight;
    window.scrollTo(0, Math.min(y, Math.max(0, max)));
    if (max >= y - 2 || Date.now() > until) return done();
    setTimeout(step, 80);
  };
  step();
}
