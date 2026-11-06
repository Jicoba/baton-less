// 화면 밝기(밝은 회백색 / 차콜 다크)를 첫 그림 전에 맞춘다. 모듈이 아니라 바로 실행한다(깜빡임 방지).
(function () {
  try {
    if (localStorage.getItem("baton.theme") === "dark") document.documentElement.dataset.theme = "dark";
  } catch (e) { /* 저장을 못 쓰면 밝은 화면 */ }
})();
