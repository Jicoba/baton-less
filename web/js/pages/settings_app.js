// 설정 → 앱: 버전 · 실행 방식 · 지금 실행 상태 · 같은 망 공유 · 자료 폴더 · 화면 밝기.
//   같은 망 공유는 .env 의 APP_HOST 로 남고 다시 켤 때 적용된다 — 앱 창(Baton-less.exe)은 [지금 다시 시작]으로 서버만 다시 켠다.
import { api } from "../api.js";
import { isDesktop, restartServer } from "../desktop.js";
import { $, html, mount, toast } from "../ui.js";

const FOLDERS = [
  ["home", "자료 폴더", "설정(.env) · 자료 · 모델이 모두 이 안에 있습니다."],
  ["data", "내장 DB · 올린 자료", "지우면 처음 상태로 돌아갑니다(데모는 다시 불러옴)."],
  ["models", "모델 파일", "검색 · OCR · 이 PC 바로 실행 모델."],
  ["logs", "실행 기록", "켜지 않거나 오류가 날 때 이 기록을 보면 까닭을 알 수 있습니다."],
];

export async function renderApp(box) {
  let st = await api.get("/settings/app");
  let stopped = false;

  function how() {
    if (st.desktop) return `앱 창 — ${st.launcher}`;
    if (st.frozen) return `${st.launcher} serve(브라우저)`;
    return st.launcher === "run.bat" ? "브라우저 — run.bat · run.sh 또는 uv run baton" : `브라우저 — ${st.launcher}`;
  }

  function draw() {
    const lan = st.lan;
    const pending = lan.saved !== lan.on && !lan.forced;
    const dark = document.documentElement.dataset.theme === "dark";
    mount(box, html`
      <div class="card">
        <div class="card-head"><h2>Baton-less</h2><span class="badge outline">버전 ${st.version}</span><span class="spacer"></span><span class="small muted">${how()}</span></div>
        <div class="run-status" aria-label="지금 실행 상태">
          ${st.run.map((r) => html`<div class="run-row"><span class="dot ${r.ok ? "ok" : "warn"}"></span><b>${r.label}</b><span>${r.text}</span></div>`)}
        </div>
      </div>

      <div class="card" style="margin-top:20px">
        <div class="card-head"><h2>같은 망 공유</h2>${lan.on ? html`<span class="flag ready">켜짐</span>` : html`<span class="flag muted">꺼짐</span>`}</div>
        <label class="switch-row"><input type="checkbox" id="app-lan" ${lan.saved || lan.forced ? "checked" : ""} ${st.can_edit && !lan.forced ? "" : "disabled"}>
          <span><b>같은 망의 다른 PC 도 이 앱에 들어오게</b>
            <span class="small muted" style="display:block;margin-top:2px">전임자·후임자가 각자 PC 의 브라우저로 이 PC 의 프로젝트를 함께 봅니다. 처음 켤 때 접근 코드를 만들고, 코드를 아는 사람만 들어옵니다.
              Windows 방화벽 창이 뜨면 '개인 네트워크'를 허용하세요.${lan.forced ? ` 지금은 켤 때 lan 옵션으로 켰습니다.` : ""}</span></span></label>
        ${pending ? html`<div class="notice warn small row" style="margin-top:12px"><span>다시 시작하면 적용됩니다.</span><span class="spacer"></span>
          ${isDesktop() ? html`<button class="btn sm primary" id="app-restart">지금 다시 시작</button>` : html`<span>${st.launcher} 를 끄고 다시 켜세요.</span>`}</div>` : ""}
        ${lan.on ? html`<div class="kv small" style="margin-top:14px">
            <dt>다른 PC 주소</dt><dd>${lan.urls.length ? lan.urls.map((u) => html`<code>${u}</code> `) : html`<span class="muted">이 PC 의 내부망 주소를 찾지 못했습니다.</span>`}</dd>
            <dt>접근 코드</dt><dd>${lan.code ? html`<code id="app-code">${lan.code}</code> <button class="btn ghost sm" id="app-copy">복사</button>`
              : lan.has_code ? html`<span class="muted">설정됨(이 PC 화면에서만 보입니다)</span>` : html`<span class="muted">없음 — 같은 망의 누구나 들어올 수 있습니다</span>`}</dd>
          </div><p class="tiny muted" style="margin-top:6px">코드는 .env 의 APP_ACCESS_CODE 입니다. 이 PC 의 앱 창은 코드를 묻지 않습니다.</p>` : ""}
      </div>

      ${st.paths ? html`<div class="card" style="margin-top:20px">
        <div class="card-head"><h2>폴더</h2></div>
        <div class="app-rows">${FOLDERS.filter(([k]) => st.paths[k]).map(([k, label, note]) => html`<div class="app-row">
          <span class="k">${label}</span><span class="v"><code>${st.paths[k]}</code><span class="tiny faint" style="display:block">${note}</span></span>
          ${st.same_pc ? html`<span class="acts"><button class="btn sm" data-open="${k}">열기</button></span>` : ""}</div>`)}</div>
        <p class="tiny muted" style="margin-top:8px">${st.frozen ? `${st.launcher} 와 자료 폴더를 함께 옮기면 다른 PC 에서도 그대로 켜집니다(받아 둔 모델 포함).` : "폴더째 옮기면 다른 PC 에서도 그대로 켜집니다(받아 둔 모델 포함)."}</p>
      </div>` : ""}

      <div class="card" style="margin-top:20px">
        <div class="card-head"><h2>화면</h2></div>
        <div class="row"><span class="small muted" style="flex:1;min-width:200px">밝기는 위쪽 바의 단추로도 바꿉니다. 글자 크기는 Ctrl + 마우스 휠(또는 Ctrl + / Ctrl −).</span>
          <div class="tabs" role="tablist"><button role="tab" data-theme="dark" class="${dark ? "on" : ""}" aria-selected="${dark}">어둡게</button>
            <button role="tab" data-theme="light" class="${dark ? "" : "on"}" aria-selected="${!dark}">밝게</button></div></div>
      </div>`);
    bind();
  }

  function bind() {
    const lan = $("#app-lan", box);
    if (lan) lan.onchange = async () => {
      try {
        st = await api.put("/settings/app", { lan: lan.checked });
        toast(lan.checked ? "같은 망 공유를 켰습니다. 다시 시작하면 적용됩니다." : "같은 망 공유를 껐습니다. 다시 시작하면 적용됩니다.");
      } catch (err) { toast(err.message, true); }
      if (!stopped) draw();
    };
    const re = $("#app-restart", box);
    if (re) re.onclick = () => { re.disabled = true; restartServer(); };
    const copy = $("#app-copy", box);
    if (copy) copy.onclick = () => navigator.clipboard?.writeText($("#app-code", box).textContent).then(() => toast("접근 코드를 복사했습니다."), () => toast("복사하지 못했습니다.", true));
    box.querySelectorAll("[data-open]").forEach((b) => (b.onclick = async () => {
      try { await api.post(`/settings/app/open/${b.dataset.open}`); } catch (err) { toast(err.message, true); }
    }));
    box.querySelectorAll("[data-theme]").forEach((b) => (b.onclick = () => {
      const want = b.dataset.theme;
      if ((document.documentElement.dataset.theme === "dark") !== (want === "dark")) document.getElementById("theme-btn")?.click();
      draw();
    }));
  }

  draw();
  return () => { stopped = true; };
}
