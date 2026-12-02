// 후임자에게 넘기기: 넘기는 방법 네 가지 안내 · 옮기기 파일(.baton.zip) 받기 전 확인 — 인수인계서·자료 화면이 함께 쓴다
import { $, fmtNum, html, modal, mount } from "./ui.js";

/** 옮기기 파일에는 원본과 개인정보가 그대로 들어 있어 받기 전에 알린다 */
export function packageDialog(pid, pii = 0) {
  modal("옮기기 파일 받기", (body, close) => {
    mount(body, html`<div class="stack" style="gap:12px">
      <div class="notice warn small"><b>이 파일에는 올린 원본 전체${pii ? `와 개인정보 ${fmtNum(pii)}건` : ""}이 가려지지 않은 채 들어 있습니다.</b>
        메일·메신저로 보내지 말고 기관에서 허용한 방법(보안 USB, 내부 저장소 등)으로 전달하세요.</div>
      <div class="small">후임자 PC 에도 Baton-less 가 있어야 합니다. 후임자는 첫 화면의 <b>[전임자에게 받은 파일 열기]</b>로 엽니다.
        옮긴 뒤에 고친 내용과 질문은 서로 자동으로 맞춰지지 않습니다.</div>
      <div class="foot"><button type="button" class="btn" id="pk-cancel">취소</button>
        <a class="btn primary" id="pk-ok" href="/api/projects/${pid}/package">이해했습니다, 내려받기</a></div></div>`);
    $("#pk-cancel", body).onclick = close;
    $("#pk-ok", body).onclick = () => setTimeout(close, 300);
  });
}

const way = (title, desc, actions = "") => html`<div class="card" style="padding:14px 16px">
  <div class="small"><b>${title}</b></div><div class="small muted" style="margin:4px 0 ${actions ? "10px" : "0"}">${desc}</div>
  ${actions ? html`<div class="row" style="gap:8px">${actions}</div>` : ""}</div>`;

export function handoffDialog(pid, pii = 0) {
  modal("후임자에게 넘기는 방법", (body, close) => {
    const base = `/api/projects/${pid}`;
    mount(body, html`<div class="stack" style="gap:10px">
      <div class="small muted">게시만으로는 후임자에게 알림이 가지 않습니다. 상황에 맞는 방법을 하나 고르세요.</div>
      ${way("같은 PC 를 함께 쓸 때", "후임자가 이 프로젝트의 [후임자 홈]을 엽니다.", html`<a class="btn sm" id="hf-home" href="/p/${pid}/home">후임자 홈 열기</a>`)}
      ${way("후임자 PC 로 옮길 때", "옮기기 파일(.baton.zip) 하나에 원본과 인수인계서가 모두 담깁니다. 후임자 PC 에도 Baton-less 가 있어야 합니다.",
        html`<button type="button" class="btn sm" id="hf-pkg">옮기기 파일 받기</button>`)}
      ${way("같은 사무실 망에서 접속하게 할 때", "이 프로그램을 끄고 명령 창에서 run.bat lan(실행 파일 하나로 쓰면 Baton-less.exe lan)으로 다시 켜면 검은 창에 접속 주소와 접근 코드가 나옵니다. 쓰는 동안 이 PC 를 켜 두어야 합니다. 어렵다면 전산 담당자에게 부탁하세요.")}
      ${way("문서만 넘길 때", "프로그램 없이 읽을 수 있지만 출처 누르기·질의응답·인수 확인은 쓸 수 없습니다.",
        html`<a class="btn sm" href="${base}/handover/export?format=hwpx&published=true">한글 문서 받기</a><a class="btn sm" href="${base}/handover/package">결과물 묶음(ZIP) 받기</a>`)}
      <div class="foot"><button type="button" class="btn" id="hf-close">닫기</button></div></div>`);
    $("#hf-close", body).onclick = close;
    $("#hf-home", body).onclick = close;
    $("#hf-pkg", body).onclick = () => { close(); packageDialog(pid, pii); };
  });
}
