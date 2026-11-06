// 문서 미리보기 창(개인정보를 가린 글). 자료·검색·출처·Brain 이 함께 쓴다. 기존 API 를 sandbox iframe 으로 띄운다.
import { $, $$, html, modal, mount } from "./ui.js";

/** doc: { id, ext, name, pid } */
export function openPreview(doc) {
  const pdf = doc.ext === "pdf";
  const src = pdf ? `/api/documents/${doc.id}/deidentified?inline=true` : `/api/documents/${doc.id}/preview?deid=true`;
  modal(doc.name, (body, close) => {
    mount(body, html`<p class="small muted" style="margin-bottom:10px">개인정보를 가린 미리보기입니다. 위치 이동·원본 비교는 <a href="#/p/${doc.pid}/doc/${doc.id}">원문 보기</a> 에서 합니다.</p>
      ${pdf ? html`<iframe class="preview-frame" src="${src}" title="문서 미리보기"></iframe>`
        : html`<iframe class="preview-frame" src="${src}" title="문서 미리보기" sandbox referrerpolicy="no-referrer"></iframe>`}
      <div class="foot"><a class="btn" href="#/p/${doc.pid}/brain?node=d%3A${doc.id}">관계 보기</a><button class="btn" id="preview-close">닫기</button></div>`);
    $("#preview-close", body).onclick = close;
    $$("a", body).forEach((a) => a.addEventListener("click", close));
  }, { wide: true });
}
