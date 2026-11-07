// 화면 주소: 실제 경로(/p/1/handover)를 쓴다. 다른 화면으로 옮기는 일은 모두 여기를 거친다(app.js 가 이 신호를 받아 그린다).
export const NAV_EVENT = "baton:route";

/** 다른 화면으로 옮긴다(방문 기록에 남는다). 지금 주소와 같으면 아무 일도 하지 않는다. */
export function go(path) {
  if (path === location.pathname + location.search) return;
  history.pushState(null, "", path);
  window.dispatchEvent(new Event(NAV_EVENT));
}

/** 화면을 다시 그리지 않고 주소만 지금 상태에 맞춘다(탭·필터). 방문 기록을 늘리지 않는다. */
export function setUrl(path) {
  history.replaceState(null, "", path);
}
