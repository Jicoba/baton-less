// 화면 밝기(차콜 다크 기본 / 밝은 회백색)를 첫 그림 전에 맞춘다. 모듈이 아니라 바로 실행한다(깜빡임 방지).
// 위쪽 바의 밝기 단추로 밝은 화면을 고르면 그 브라우저에 기억한다(baton.theme = light).
(function () {
  var light = false;
  try { light = localStorage.getItem("baton.theme") === "light"; } catch (e) { /* 저장을 못 쓰면 어두운 화면 */ }
  if (!light) document.documentElement.dataset.theme = "dark";
})();
