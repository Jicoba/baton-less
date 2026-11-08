// 화면 밝기(차콜 다크 기본 / 밝은 회백색)를 첫 그림 전에 맞춘다. Baton-less 화면과 같은 규칙(baton.theme = light 일 때만 밝게).
(function () {
  var light = false;
  try { light = localStorage.getItem("baton.theme") === "light"; } catch (e) { /* 저장을 못 쓰면 어두운 화면 */ }
  if (!light) document.documentElement.dataset.theme = "dark";
})();
