// 앱 창(Baton-less.exe — Microsoft Edge WebView2)에서 열렸을 때만 쓰는 연결. 브라우저로 열면 아무 일도 하지 않는다.
//   · 화면 밝기 → 창 제목 줄 색(어두운 화면이면 제목 줄도 어둡게)
//   · 창 닫기 → 진행 중인 작업이 있으면 먼저 묻는다(끄면 중단되므로)
//   · 내려받기 → 실행기가 [다른 이름으로 저장]으로 받은 뒤 알려 주면 [폴더에서 보기]
//   · 설정 → 앱의 [지금 다시 시작](같은 망 공유를 바꾼 뒤 서버만 다시 켬)
// 실행기 쪽은 packaging/desktop/Web.cs(AppWindow.OnMessage).
import { list, isActive, jobTitle, refresh } from "./jobs.js";
import { html, modal, mount, toast } from "./ui.js";

const host = window.chrome?.webview;
let info = null;  // 실행기가 알려 준 것(자료 폴더 · 기록 폴더)

/** 앱 창 안인가. */
export const isDesktop = () => Boolean(host);
/** 실행기 정보({ home, logs, exe }) — 앱 창이 아니면 null. */
export const desktopInfo = () => info;

export function send(cmd, data = {}) {
  try { host?.postMessage({ cmd, ...data }); } catch { /* 창이 닫히는 중 */ }
}

/** 서버만 다시 켜기(설정 → 앱). 앱 창이 아니면 false. */
export function restartServer() {
  if (!host) return false;
  send("restart", { next: location.pathname + location.search });  // 다시 켠 뒤 이 화면으로 돌아온다
  return true;
}

function sendTheme() {
  const dark = document.documentElement.dataset.theme === "dark";
  send("theme", { dark, bg: getComputedStyle(document.body).backgroundColor });
}

async function onClosing() {
  try { await Promise.race([refresh(), new Promise((r) => setTimeout(r, 800))]); } catch { /* 지금 목록으로 */ }
  const busy = list().filter(isActive);
  if (!busy.length) return send("close", { ok: true });
  send("close-wait");  // 실행기가 답을 기다리게(묻는 동안 저절로 닫히지 않게)
  let answered = false;
  const answer = (ok) => { if (!answered) { answered = true; send("close", { ok }); } };
  const close = modal("Baton-less 를 끌까요?", (body, done) => {
    mount(body, html`<p class="small" style="margin-bottom:10px">진행 중인 작업 ${busy.length}개는 끄면 중단됩니다. 다음에 켠 뒤 다시 실행하면 됩니다. 올린 자료와 끝난 결과는 그대로 남습니다.</p>
      <ul class="small muted" style="margin:0 0 16px 18px">${busy.slice(0, 5).map((j) => html`<li>${jobTitle(j)}</li>`)}</ul>
      <div class="row" style="justify-content:flex-end"><button class="btn" data-keep>계속 쓰기</button><button class="btn primary" data-quit>끄기</button></div>`);
    body.querySelector("[data-keep]").onclick = () => { answer(false); done(); };
    body.querySelector("[data-quit]").onclick = () => { answer(true); done(); };
    body.querySelector("[data-keep]").focus();
  });
  // Esc·바깥 누름으로 닫으면 '계속 쓰기'
  const watch = new MutationObserver(() => { if (!document.querySelector(".modal-back")) { watch.disconnect(); answer(false); } });
  watch.observe(document.body, { childList: true });
  return close;
}

function onMessage(e) {
  const m = e.data || {};
  if (m.type === "desktop") info = m;
  else if (m.type === "closing") onClosing();
  else if (m.type === "saved") toast(`저장했습니다 · ${m.name}`, false, { label: "폴더에서 보기", run: () => send("reveal", { path: m.path }) });
  else if (m.type === "save-failed") toast(`저장하지 못했습니다 · ${m.name}`, true);
}

/** 앱 시작 때 한 번(app.js). */
export function initDesktop() {
  if (!host) return;
  document.documentElement.classList.add("desktop");
  host.addEventListener("message", onMessage);
  send("hello");
  sendTheme();
  new MutationObserver(sendTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
}
